"""NPC board: PLC processor Z8002 with the user program module NPM.

The board is modelled from the behaviour of the firmware, without schematics;
items marked (assumed) are not confirmed by hardware.

- Program = system EPROMs. References in normal mode and special I/O read the
  user program EPROMs (assumed: the board decodes the N/S pin).
- Data/stack = 64 KiB RAM. Data 0x7000-0x7FFF is a window into the global RAM;
  port B of the third CIO (data 0x7D1D) selects the page (bits 7-3).
- Page 24 (and 27, key switch): 0x7000-0x71FF is the bus of the I/O cards.
- Data 0x8000-0xEFFF is a bit view of the RAM below: address 1aaa bbbb yyyy yyyy
  is bit b of the word 0aaa 0000 yyyy yyy0; the odd byte is the complement.
- CIO 1 and 2 at I/O 0xC000/0xC080 on NVI, CIO 3 at data 0x7D00 on VI.
"""
import ctypes as C
from collections import Counter

from .chips.z8036 import IP, IUS, BitPort, CIOClock, Z8036, Z8036Bus
from .native import declare, lib

PROGRAM, DATA, STACK, IO, SPECIAL_IO, NORMAL_PROGRAM = range(6)
CIO1, CIO2, CIO3 = 0xc000, 0xc080, 0x7d00
IO_PAGES = (24, 27)
READY_PC = {'4.274B': 0x356, '7.07': 0x502}      # scan loop of the system program
CONFIGURATION = 9                                # code on CIO 2 port A bits 5-2 (assumed)
RAM_IN, RAM_OUT, RAM_M = 0x6000, 0x6080, 0x3000  # images of inputs, outputs, flags


class _State(C.Structure):
    _fields_ = [('pc', C.c_uint32), ('fcw', C.c_uint16), ('reg', C.c_uint16 * 16),
                ('cycles', C.c_uint64), ('halted', C.c_int), ('fault', C.c_int)]


_Read = C.CFUNCTYPE(C.c_int32, C.c_void_p, C.c_int, C.c_uint32, C.c_int)
_Write = C.CFUNCTYPE(C.c_int, C.c_void_p, C.c_int, C.c_uint32, C.c_int, C.c_uint16, C.c_uint16)
_Ack = C.CFUNCTYPE(C.c_int32, C.c_void_p, C.c_int)
_h = C.c_void_p
declare({
    'npc_create': (_h, [_h, _Read, _Write]),
    'npc_destroy': (None, [_h]),
    'npc_reset': (C.c_int, [_h]),
    'npc_step': (C.c_int, [_h]),
    'npc_run': (C.c_int, [_h, C.c_int]),
    'npc_get_state': (C.c_int, [_h, C.POINTER(_State)]),
    'npc_irq': (C.c_int, [_h, C.c_int, C.c_int, C.c_uint16]),
    'npc_set_irq_ack': (C.c_int, [_h, _Ack]),
    'npc_map': (C.c_int, [_h, C.c_int, C.c_uint32, C.c_uint32, _h, C.c_int]),
    'npc_split_normal_program': (C.c_int, [_h, C.c_int]),
    'npc_disasm': (C.c_int, [C.c_char_p, C.c_uint32, C.c_uint32, C.c_char_p, C.c_uint32]),
})


def disasm(image, pc):
    """(text, length) of the Z8002 instruction at pc."""
    buf = C.create_string_buffer(256)
    n = lib.npc_disasm(bytes(image), len(image), pc, buf, 256)
    return buf.value.decode(), n


class Chain:
    """Interrupt priority chain of the CIOs on one CPU line."""

    def __init__(self, *chips):
        self.chips = chips

    def selected(self):
        for c in self.chips:
            if c.irq:
                return c
            if self.in_service(c):
                break
        return None

    @staticmethod
    def in_service(chip):
        return any(s & IUS for s in chip.status.values())

    def acknowledge(self):
        c = self.selected()
        tag = c and c.acknowledge()
        if tag is None:
            raise RuntimeError('unexpected interrupt acknowledge')
        return tag


class NPC:
    name = 'NPC'

    def __init__(self, rom, user_program, global_ram, version):
        self.version = version
        self.g = global_ram
        self.rom = (C.c_uint8 * len(rom)).from_buffer_copy(rom)
        self.npm = (C.c_uint8 * 0x10000).from_buffer_copy(user_program)
        self.ram = (C.c_uint8 * 0x10000)()
        self.io_mem = (C.c_uint8 * 0x200)()      # what the I/O cards show, word n at 2 * n
        self.page = 0
        self.cio1, self.cio2, self.cio3 = chips = Z8036(), Z8036(), Z8036()
        self.bus = {CIO1: Z8036Bus(self.cio1), CIO2: Z8036Bus(self.cio2), CIO3: Z8036Bus(self.cio3)}
        self.clocks = [CIOClock(c) for c in chips]
        self.nvi, self.vi = Chain(self.cio1, self.cio2), Chain(self.cio3)
        self.lines = {'A': 0xff, 'B': 0xff}      # last level of the CIO 3 inputs
        self.hold_off = 0
        self.unknown = Counter()
        self.error = None
        self.started = False
        self._fault = None
        self._callbacks = _Read(self._on_read), _Write(self._on_write), _Ack(self._on_ack)
        self.cpu = lib.npc_create(None, *self._callbacks[:2])
        if not self.cpu:
            raise RuntimeError('no memory for the Z8002')
        self._map(PROGRAM, 0, len(rom), self.rom, 0)
        for space in (DATA, STACK):
            self._map(space, 0, 0x8000, self.ram)
            self._map(space, 0xf000, 0x1000, C.addressof(self.ram) + 0xf000)
        lib.npc_split_normal_program(self.cpu, 1)
        self._map(NORMAL_PROGRAM, 0, 0x10000, self.npm, 0)
        self.ram[0] = 0x80                       # PLC was in RUN at power-off (assumed: retained)
        self._set_page(0)
        lib.npc_set_irq_ack(self.cpu, self._callbacks[2])
        lib.npc_reset(self.cpu)

    def close(self):
        if self.cpu:
            lib.npc_destroy(self.cpu)
            self.cpu = None

    # -- PLC values --
    def word(self, base, n):
        """Word n of an image in the RAM: RAM_IN, RAM_OUT, RAM_M."""
        a = base + 2 * n
        return self.ram[a] << 8 | self.ram[a + 1]

    def get_input(self, n):
        return self.io_mem[2 * n] << 8 | self.io_mem[2 * n + 1]

    def set_input(self, n, value):
        """Input word n as shown by the I/O cards."""
        self.io_mem[2 * n], self.io_mem[2 * n + 1] = value >> 8 & 255, value & 255

    # -- CPU --
    def _map(self, space, start, size, buf, writable=1):
        if lib.npc_map(self.cpu, space, start, size, C.cast(buf, _h) if buf is not None else None, writable):
            raise RuntimeError('npc_map failed')

    def _set_page(self, page):
        self.page = page
        base = C.addressof(self.g) + page * 0x1000
        self._map(DATA, 0x7000, 0xd00, base)
        self._map(DATA, 0x7d00, 0x100, None)     # CIO 3
        self._map(DATA, 0x7e00, 0x200, base + 0xe00)
        if page in IO_PAGES:
            self._map(DATA, 0x7000, 0x200, None)

    def state(self):
        s = _State()
        lib.npc_get_state(self.cpu, C.byref(s))
        return dict(pc=s.pc, fcw=s.fcw, registers=list(s.reg), cycles=s.cycles, halted=bool(s.halted))

    @property
    def pc(self):
        return self.state()['pc']

    def _irq(self):
        lib.npc_irq(self.cpu, 0, int(self.nvi.selected() is not None), 0)
        lib.npc_irq(self.cpu, 1, int(self.vi.selected() is not None), 0)

    def run(self, cycles):
        """About `cycles` clock cycles. 'slice', or 'error' (see .error)."""
        if self.error:
            return 'error'
        self._poll_lines()
        done = 0
        while done < cycles:
            if not self.started:
                if self.pc == READY_PC[self.version]:
                    self.started = True
                    continue
                n = lib.npc_step(self.cpu)
            else:
                if self.hold_off:
                    if not any(Chain.in_service(c) for c in self.nvi.chips):
                        self.hold_off -= 1
                else:
                    self._cio3_to_cio1()
                self._irq()
                n = lib.npc_run(self.cpu, min(64, cycles - done))
            if n <= 0:
                self.error = f'NPC: {self._fault or ("CPU halted" if n == 0 else "CPU fault")} at {self.pc:04x}'
                return 'error'
            for c in self.clocks:
                c.advance(n)
            done += n
        self._poll_lines()                       # a mailbox cleared by the NPC itself counts as idle again
        return 'slice'

    # -- attention lines: a CIO 3 input is 0 while its mailbox holds a value (assumed) --
    def _pins(self, port):
        bit, base = (0, 0xffe0) if port == 'A' else (1, 0xffa0)
        return 0xff & ~(1 << bit) if any(self.g[base:base + 16]) else 0xff

    def _poll_lines(self):
        c = self.cio3
        for port, reg, base in (('A', 8, 0x20), ('B', 9, 0x28)):
            level = self._pins(port)
            fall = self.lines[port] & ~level
            self.lines[port] = level
            if not c.regs[0] & 1 and c.regs[base] == 6 and (
                    fall & c.regs[base + 7] & c.regs[base + 6] & ~c.regs[base + 5] & c.regs[base + 3]):
                c.status[reg] |= IP

    def _cio3_to_cio1(self):
        """The interrupt output of CIO 3 also feeds port B bit 5 of CIO 1 (assumed)."""
        c, r = self.cio1, self.cio1.regs
        if 9 not in c.bitports:
            if r[0] & 1 or r[0x28] != 6 or not r[1] & 0x80 or c.status[9] & IUS:
                return
            if r[0x2e] & r[0x2f] or r[0x2e] & ~0x80:
                raise NotImplementedError('CIO 1 port B: unexpected transition pattern')
            c.bitports[9] = BitPort(6, r[0x2b], r[0x2a], r[0x2c], r[0x2d], 0, r[0x2f], r[0x0e], 0xff, 0)
        pins = 0xdf if self.cio3.pending() is not None else 0xff
        if c.bitports[9].pins != pins:
            c.drive_bitport('B', pins)

    def _no_card(self):
        """Access to an empty slot: bus timeout, seen by CIO 1 port A bit 6.
        The firmware asks right after the access which interrupt came, so the
        CIO 3 line is held back until the timeout handler is done."""
        c, r = self.cio1, self.cio1.regs
        if 8 not in c.bitports:
            if r[0] & 1 or r[0x20] != 6 or not r[0x23] & r[0x24] & 0x40 or r[0x26] & 0x40:
                raise NotImplementedError('CIO 1 port A is not set up for the bus timeout')
            c.attach_bitport('A', pins=0, caught=0)
        c.drive_bitport('A', 0x40)
        c.drive_bitport('A', 0)
        self.hold_off = 2
        self._irq()

    def _slot(self, space, a):
        low = 0x4000 if self.version == '4.274B' else 0x7000
        return space == IO and (0x7000 <= a <= 0x7fff or low <= a <= 0x4fff)

    def _cio(self, space, a):
        """Base of the CIO behind this address, or None."""
        base = a & ~0x7f
        return base if base in (CIO1, CIO2) and space == IO or base == CIO3 and space == DATA else None

    def _bits(self, space, a, width):
        return space in (DATA, STACK) and 0x8000 <= a <= 0xf000 - width

    def _bits_on(self):
        return not self.cio1.regs[0x0e] & 8      # port B bit 3 = 1: plain RAM (assumed)

    # -- bus --
    def read(self, space, a, width):
        if self._bits(space, a, width):
            if not self._bits_on():
                return int.from_bytes(self.ram[a:a + width], 'big')
            w = a & 0x70fe
            bit = (self.ram[w] << 8 | self.ram[w + 1]) >> (a >> 8 & 15) & 1
            return bit << 8 | bit ^ 1 if width == 2 else bit ^ a & 1
        base = self._cio(space, a)
        if base is not None:
            if width != 1 or not a & 1:
                raise RuntimeError(f'CIO read {a:04x}/{width}')
            return self._read_cio(base, a - base)
        if space == DATA and 0x7000 <= a <= 0x7200 - width:
            return int.from_bytes(self.io_mem[a - 0x7000:a - 0x7000 + width], 'big')
        if space == DATA and 0x7d80 <= a <= 0x7e00 - width:
            o = self.page * 0x1000 + a - 0x7000
            return int.from_bytes(self.g[o:o + width], 'big')
        if space == SPECIAL_IO and a + width <= 0x10000:
            return int.from_bytes(self.npm[a:a + width], 'big')
        if self._slot(space, a):
            self._no_card()
            return (1 << 8 * width) - 1
        raise RuntimeError(f'no device: read {("program", "data", "stack", "I/O", "special I/O", "program")[space]} {a:04x}')

    def _read_cio(self, base, off):
        bus = self.bus[base]
        c = bus.chip
        reg = off & 0x3f if c.read(0) & 2 else off >> 1
        if base == CIO3:
            v = bus.read(off)
            if reg in (0x0d, 0x0e) and not c.regs[0] & 1:
                inputs = c.regs[0x23 if reg == 0x0d else 0x2b]
                v = v & ~inputs | self._pins('A' if reg == 0x0d else 'B') & inputs
            return v
        # the pins get their levels when the firmware reads the port the first time
        if base == CIO2 and reg == 0x0e and 9 not in c.bitports:
            c.attach_bitport('B', pins=0xee, caught=0)
        elif base == CIO2 and reg == 0x0d and 8 not in c.bitports:
            c.attach_bitport('A', pins=0x43 | CONFIGURATION << 2, caught=0)
        elif base == CIO1 and reg == 0x0f and c.port_c is None:
            c.attach_port_c(pins=15, caught=0)
        return bus.read(off)

    def write(self, space, a, width, value, mask):
        if self._bits(space, a, width) and self._bits_on():
            low = mask & 0xff
            data = (value & 0xff) ^ 1 if low else value >> 8 & 0xff
            if (low or mask >> 8) & 1:
                w, bit = a & 0x70fe, 1 << (a >> 8 & 15)
                v = self.ram[w] << 8 | self.ram[w + 1]
                v = v | bit if data & 1 else v & ~bit
                self.ram[w], self.ram[w + 1] = v >> 8, v & 0xff
            return
        if self._bits(space, a, width):
            return self._store(self.ram, a, width, value, mask)
        base = self._cio(space, a)
        if base is not None:
            if width == 2 and not a & 1 and (mask == 0xff or mask == 0xffff and not value >> 8):
                a += 1                           # byte writes arrive as masked words
            elif width != 1 or not a & 1:
                raise RuntimeError(f'CIO write {a:04x}/{width}')
            self.bus[base].write(a - base, value & 0xff)
            c = self.cio3
            if base == CIO3 and not c.regs[0x2b] & 0xf8 and c.regs[0x0e] >> 3 != self.page:
                self._set_page(c.regs[0x0e] >> 3)
            return self._irq()
        if space == DATA and 0x7000 <= a <= 0x7200 - width:
            return self._store(self.io_mem, a - 0x7000, width, value, mask)
        if space == DATA and 0x7d80 <= a <= 0x7e00 - width:
            return self._store(self.g, self.page * 0x1000 + a - 0x7000, width, value, mask)
        if self._slot(space, a):
            return self._no_card()
        self.unknown[space, a] += 1
        if space not in (IO, SPECIAL_IO):
            raise RuntimeError(f'no device: write {a:04x}')

    @staticmethod
    def _store(memory, a, width, value, mask):
        old = int.from_bytes(memory[a:a + width], 'big')
        memory[a:a + width] = (old & ~mask | value & mask).to_bytes(width, 'big')

    # -- callbacks; exceptions must not reach the native code --
    def _on_read(self, _, space, a, width):
        try:
            return self.read(space, a, width)
        except Exception as e:
            self._fault = self._fault or str(e) or repr(e)
            return -1

    def _on_write(self, _, space, a, width, value, mask):
        try:
            self.write(space, a, width, value, mask)
            return 0
        except Exception as e:
            self._fault = self._fault or str(e) or repr(e)
            return -1

    def _on_ack(self, _, line):
        try:
            return (self.vi if line == 1 else self.nvi).acknowledge()
        except Exception as e:
            self._fault = self._fault or str(e) or repr(e)
            return -1
