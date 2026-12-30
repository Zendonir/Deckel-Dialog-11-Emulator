"""One 68000/68020 board on the native core: memory map, registers, debugging."""
import collections
import ctypes

from .native import declare, lib

CPU_68000, CPU_68020 = 1, 4
REG = {n: i for i, n in enumerate(
    'D0 D1 D2 D3 D4 D5 D6 D7 A0 A1 A2 A3 A4 A5 A6 A7 PC SR SP USP ISP MSP SFC DFC VBR CACR CAAR '
    'PREF_ADDR PREF_DATA PPC IR CPU_TYPE'.split())}
AUTOVECTOR = -1

_u, _i, _p = ctypes.c_uint32, ctypes.c_int, ctypes.c_void_p
_Read = ctypes.CFUNCTYPE(_u, _i, _u, _i)
_Write = ctypes.CFUNCTYPE(None, _i, _u, _i, _u)
_Ack = ctypes.CFUNCTYPE(_i, _i, _i)
declare({
    'd11_new_board': (_i, [ctypes.c_uint, _Read, _Write, _Ack]),
    'd11_free_board': (None, [_i]),
    'd11_map': (_i, [_i, _u, _u, _p, _i]),
    'd11_reset': (None, [_i]),
    'd11_run': (_i, [_i, _i]),
    'd11_stop': (None, []),
    'd11_get_reg': (_u, [_i, _i]),
    'd11_set_reg': (None, [_i, _i, _u]),
    'd11_set_irq': (None, [_i, _i]),
    'd11_instructions': (ctypes.c_uint64, [_i]),
    'd11_set_breakpoints': (_i, [_i, ctypes.POINTER(_u), _i]),
    'd11_bp_pc': (_u, [_i]),
    'd11_set_read_faults': (_i, [_i, ctypes.POINTER(_u), _i]),
    'd11_set_watch': (None, [_i, _i, _u, _u]),
    'd11_watch_addr': (_u, [_i]),
    'd11_watch_pc': (_u, [_i]),
    'd11_history': (_i, [_i, ctypes.POINTER(_u), _i]),
    'd11_peek': (_u, [_i, _u, _i]),
    'd11_read': (_u, [_i, _u, _i]),
    'd11_write': (None, [_i, _u, _i, _u]),
    'd11_disasm': (_i, [_i, _u, ctypes.c_char_p]),
})


class Board:
    """CPU board. Memory is mapped directly; every other access goes to the
    attached devices. An access without a device reads all ones (open bus) and
    is noted once per address in `unknown`."""

    def __init__(self, name, cpu):
        self.name = name
        self.error = None
        self.devices = []                            # (first, last, device)
        self.unknown = collections.OrderedDict()     # (kind, address, size) -> PC or (PC, value)
        self.no_ram = (0, 0)                         # address space without RAM on the card
        self._keep = []
        self._callbacks = _Read(self._io_read), _Write(self._io_write), _Ack(self._ack)
        self.id = lib.d11_new_board(cpu, *self._callbacks)
        if self.id < 0:
            raise RuntimeError('no free board slot')

    def close(self):
        if self.id >= 0:
            lib.d11_free_board(self.id)
            self.id = -1

    # -- memory --
    def map(self, start, size, data=None, writable=True):
        """New memory at start; returns the ctypes buffer behind it."""
        buf = (ctypes.c_uint8 * size)()
        if data is not None:
            ctypes.memmove(buf, bytes(data), min(len(data), size))
        self.map_buffer(start, buf, writable)
        return buf

    def map_buffer(self, start, buf, writable=True):
        """Existing buffer at start (memory shared between boards)."""
        self._keep.append(buf)
        if lib.d11_map(self.id, start, ctypes.sizeof(buf), buf, int(writable)):
            raise ValueError('mapping must be 4 KiB aligned and inside the address space')

    def unmap(self, start, size):
        if lib.d11_map(self.id, start, size, None, 0):
            raise ValueError('mapping must be 4 KiB aligned and inside the address space')

    def attach(self, first, last, device):
        """device.read(offset, size) and device.write(offset, size, value)."""
        self.devices.append((first, last, device))

    def peek(self, a, size=1):
        """Memory without side effects (devices read 0)."""
        return lib.d11_peek(self.id, a & 0xffffffff, size)

    def peek_bytes(self, a, n):
        return bytes(self.peek(a + i) for i in range(n))

    def read(self, a, size=1):
        return lib.d11_read(self.id, a & 0xffffffff, size)

    def write(self, a, size, v):
        lib.d11_write(self.id, a & 0xffffffff, size, v & 0xffffffff)

    # -- CPU --
    def reset(self):
        lib.d11_reset(self.id)

    def run(self, cycles):
        """'slice' (done), 'breakpoint', 'watch' or 'error' (see .error)."""
        r = lib.d11_run(self.id, cycles)
        return 'error' if self.error else ('slice', 'breakpoint', 'watch')[r]

    def reg(self, name):
        return lib.d11_get_reg(self.id, REG[name])

    def set_reg(self, name, value):
        lib.d11_set_reg(self.id, REG[name], value & 0xffffffff)

    def regs(self):
        return {k: self.reg(k) for k in list(REG)[:18] + ['USP', 'ISP', 'VBR']}

    @property
    def pc(self):
        return self.reg('PC')

    @property
    def instructions(self):
        return lib.d11_instructions(self.id)

    def set_irq(self, level):
        lib.d11_set_irq(self.id, level)

    # -- debugging --
    def breakpoints(self, pcs):
        if lib.d11_set_breakpoints(self.id, (_u * len(pcs))(*pcs), len(pcs)):
            raise ValueError('too many breakpoints')

    def watch(self, first=None, last=None):
        """Stops when the CPU writes into first..last; see watch_hit."""
        lib.d11_set_watch(self.id, int(first is not None), first or 0, (first if last is None else last) or 0)

    def watch_hit(self):
        return dict(address=lib.d11_watch_addr(self.id), pc=lib.d11_watch_pc(self.id))

    def history(self, n=64):
        """The last n executed PCs."""
        arr = (_u * n)()
        return list(arr[:lib.d11_history(self.id, arr, n)])

    def disasm(self, pc, n=1):
        out, buf = [], ctypes.create_string_buffer(256)
        for _ in range(n):
            size = lib.d11_disasm(self.id, pc, buf)
            out.append((pc, buf.value.decode()))
            pc += size
        return out

    def set_read_faults(self, addresses):
        """Word reads there end in a bus error, like an empty slot (68000)."""
        if lib.d11_set_read_faults(self.id, (_u * len(addresses))(*addresses), len(addresses)):
            raise ValueError('invalid read faults')

    def beyond_ram(self):
        """Accesses where the card has no RAM. The original firmware makes none;
        a changed firmware that does will not run on the real card."""
        lo, hi = self.no_ram
        return sorted({f'{k} {a:06x}' for k, a, _ in self.unknown if lo <= a < hi})

    # -- callbacks; exceptions must not reach the native code --
    def ack(self, level):
        """Interrupt vector for level, None = autovector."""
        return None

    def _device(self, a):
        for lo, hi, d in self.devices:
            if lo <= a <= hi:
                return a - lo, d
        return 0, None

    def _io_read(self, _, a, s):
        try:
            off, d = self._device(a)
            if d is not None:
                return d.read(off, s) & ((1 << 8 * s) - 1)
            self.unknown.setdefault(('R', a, s), self.reg('PPC'))
        except Exception as e:
            self._fail(e)
        return (1 << 8 * s) - 1

    def _io_write(self, _, a, s, v):
        try:
            off, d = self._device(a)
            if d is not None:
                d.write(off, s, v)
            else:
                self.unknown.setdefault(('W', a, s), (self.reg('PPC'), v))
        except Exception as e:
            self._fail(e)

    def _ack(self, _, level):
        try:
            v = self.ack(level)
            return AUTOVECTOR if v is None else v
        except Exception as e:
            self._fail(e)
            return AUTOVECTOR

    def _fail(self, e):
        self.error = self.error or f'{self.name}: {type(e).__name__}: {e}'
        lib.d11_stop()


class Registers:
    """Plain read/write register bytes."""

    def __init__(self, size, fill=0):
        self.data = bytearray([fill]) * size

    def read(self, off, s):
        return int.from_bytes(self.data[off:off + s], 'big')

    def write(self, off, s, v):
        self.data[off:off + s] = (v & ((1 << 8 * s) - 1)).to_bytes(s, 'big')
