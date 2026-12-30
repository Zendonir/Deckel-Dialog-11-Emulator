"""NBP operator panel: MC6809, MC6850 serial interface, key matrix.

Memory: 0x0000 RAM, 0x2000 MC6850, 0x6000 latches and key inputs, 0xC000 ROM.
"""
import collections
import ctypes

from .chips.serial_tx import advance, enqueue
from .native import declare, lib

_i, _u8, _u16, _u32 = ctypes.c_int, ctypes.c_uint8, ctypes.c_uint16, ctypes.c_uint32
_Read = ctypes.CFUNCTYPE(_u8, _i, _u16)
_Write = ctypes.CFUNCTYPE(None, _i, _u16, _u8)
declare({
    'm6809_new': (_i, [_Read, _Write]),
    'm6809_free': (None, [_i]),
    'm6809_map': (_i, [_i, _u16, _u32, ctypes.c_void_p, _i]),
    'm6809_reset': (None, [_i]),
    'm6809_run': (_i, [_i, _i]),
    'm6809_set_irq': (None, [_i, _i, _i]),
    'm6809_get_regs': (_i, [_i, ctypes.POINTER(_u32)]),
    'm6809_instructions': (ctypes.c_uint64, [_i]),
    'm6809_history': (_i, [_i, ctypes.POINTER(_u32), _i]),
})


class MC6850:
    """Serial interface at byte level."""
    CHAR_TIME = 10 / 62500                       # assumed: 1 MHz / 16

    def __init__(self):
        self.rx = collections.deque()
        self.sink = None                         # callable(byte): sent character
        self.irq = None                          # callable(active)
        self.control = 0
        self.tx_busy = 0.0
        self.txq = []

    def irq_active(self):
        return bool(self.control & 0x80 and self.rx or self.control & 0x60 == 0x20 and not self.tx_busy)

    def read(self, off):
        if not off & 1:
            return (0 if self.tx_busy else 2) | (1 if self.rx else 0) | (0x80 if self.irq_active() else 0)
        v = self.rx.popleft() if self.rx else 0
        self._irq()
        return v

    def write(self, off, v):
        if off & 1:
            self.tx_busy = enqueue(self.txq, self.tx_busy, v, self.CHAR_TIME)
        else:
            self.control = v
            if v & 3 == 3:                       # master reset
                self.rx.clear()
                self.txq.clear()
                self.tx_busy = 0.0
        self._irq()

    def tick(self, seconds):
        was_busy = self.tx_busy
        self.tx_busy, done = advance(self.txq, self.tx_busy, seconds, self.CHAR_TIME)
        if self.sink:
            for b in done:
                self.sink(b)
        if was_busy and (done or not self.tx_busy):
            self._irq()

    def receive(self, b):
        self.rx.append(b & 0xff)
        self._irq()

    def _irq(self):
        if self.irq:
            self.irq(self.irq_active())


class NBP:
    """Key matrix: 14 columns (walking one in the latches 0x6007 and 0x6006),
    three return bytes per column; a pressed key pulls its bit low."""
    name = 'NBP'
    KEY_LINES = (0x6002, 0x6003, 0x600a)

    def __init__(self, rom):
        self._callbacks = _Read(self._read), _Write(self._write)
        self.id = lib.m6809_new(*self._callbacks)
        if self.id < 0:
            raise RuntimeError('no free 6809 slot')
        self.ram = (_u8 * 0x2000)()
        self.rom = (_u8 * 0x4000).from_buffer_copy(rom)
        lib.m6809_map(self.id, 0, 0x2000, self.ram, 1)
        lib.m6809_map(self.id, 0xc000, 0x4000, self.rom, 0)
        self.acia = MC6850()
        self.acia.irq = lambda on: lib.m6809_set_irq(self.id, 0, int(on))
        self.io = {}                             # latches
        self.unknown = collections.OrderedDict()
        self.pressed = set()                     # (column 0..13, line 0..2, bit 0..7)
        self.error = None

    def close(self):
        if self.id >= 0:
            lib.m6809_free(self.id)
            self.id = -1

    def _read(self, _, a):
        try:
            if a & 0xfffe == 0x2000:
                return self.acia.read(a & 1)
            if a in self.KEY_LINES:
                return self._keys(self.KEY_LINES.index(a))
            if a not in self.io:
                self.unknown.setdefault(('R', a), self.pc)
            return self.io.get(a, 0xff)
        except Exception as e:                   # must not reach the native code
            self.error = f'NBP: {e!r}'
            return 0xff

    def _write(self, _, a, v):
        try:
            if a & 0xfffe == 0x2000:
                self.acia.write(a & 1, v)
            else:
                self.io[a] = v
        except Exception as e:
            self.error = f'NBP: {e!r}'

    def column(self):
        for latch, first in ((self.io.get(0x6007, 0), 0), (self.io.get(0x6006, 0) & 0x3f, 8)):
            if latch and not latch & (latch - 1):
                return first + latch.bit_length() - 1
        return None

    def _keys(self, line):
        column, v = self.column(), 0xff
        for c, l, b in self.pressed:
            if c == column and l == line:
                v &= ~(1 << b)
        return v

    def press(self, column, line, bit):
        self.pressed.add((column, line, bit))

    def release(self, column=None, line=None, bit=None):
        """One key, or all without arguments."""
        if column is None:
            self.pressed.clear()
        else:
            self.pressed.discard((column, line, bit))

    def reset(self):
        lib.m6809_reset(self.id)

    def run(self, cycles):
        if lib.m6809_run(self.id, cycles):
            self.error = f'NBP: illegal opcode at {self.regs()["illegal_pc"]:04x}'
            return 'error'
        return 'slice'

    def regs(self):
        out = (_u32 * 10)()
        lib.m6809_get_regs(self.id, out)
        return dict(zip('a b dp cc x y u s pc illegal_pc'.split(), out))

    @property
    def pc(self):
        return self.regs()['pc']

    @property
    def instructions(self):
        return lib.m6809_instructions(self.id)

    def history(self, n=64):
        arr = (_u32 * n)()
        return list(arr[:lib.m6809_history(self.id, arr, n)])
