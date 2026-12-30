"""MC68901 MFP, functional subset (Motorola Jan 1984, sections 2-5).

Register indices are RS5..RS1 values, NOT Dialog 11 memory addresses.
Timer input clocks are explicit; no guessed board clock or interrupt level.
USART, pulse-width mode, daisy chaining and bus-cycle timing are not modeled.
"""
from dataclasses import dataclass

DIV = (0, 4, 10, 16, 50, 64, 100, 200)
TIMER_IRQ = (13, 8, 5, 4)
PIN_IRQ = (0, 1, 2, 3, 6, 7, 14, 15)


@dataclass
class Timer:
    reload: int = 256
    count: int = 256
    mode: int = 0
    phase: int = 0
    output: bool = False

    def advance(self, n):
        if n < self.count:
            self.count -= n
            return 0
        periods, rem = divmod(n - self.count, self.reload)
        periods += 1
        self.count = self.reload - rem
        self.output ^= bool(periods & 1)
        return periods


class MC68901:
    def __init__(self):
        self.pins = 0
        self.aux = [False, False]
        self.reset()

    def reset(self):
        old = getattr(self, 'timers', [Timer() for _ in range(4)])
        self.timers = [Timer(reload=t.reload, count=t.count) for t in old]
        self.gpip = self.aer = self.ddr = 0
        self.enable = self.pending = self.mask = self.service = self.vector = 0

    @property
    def channel(self):
        ready = self.pending & self.mask & self.enable
        n = ready.bit_length() - 1
        return n if n >= self.service.bit_length() and n >= 0 else None

    @property
    def irq(self):
        return self.channel is not None

    def request(self, n):
        if not 0 <= n < 16:
            raise ValueError('interrupt channel')
        self.pending |= self.enable & (1 << n)

    def acknowledge(self):
        n = self.channel
        if n is None:
            return None
        self.pending &= ~(1 << n)
        if self.vector & 8:
            self.service |= 1 << n
        return (self.vector & 0xf0) | n

    def _edge(self, old, new, eligible):
        # The XOR edge detector responds to a falling transition.
        hits = old & ~new & eligible
        for bit, n in enumerate(PIN_IRQ):
            if hits & (1 << bit):
                self.request(n)

    def _effective_inputs(self):
        pins = self.pins
        for i, bit in enumerate((4, 3)):
            if self.timers[i].mode >= 8:
                pins = (pins & ~(1 << bit)) | (int(self.aux[i]) << bit)
        return pins

    def _eligible(self):
        mask = ~self.ddr & 255
        for i, bit in enumerate((4, 3)):
            if self.timers[i].mode >= 8:
                mask |= 1 << bit
        return mask

    def set_pins(self, value):
        old = self._effective_inputs() ^ self.aer
        self.pins = value & 255
        self._edge(old, self._effective_inputs() ^ self.aer, self._eligible())

    def _count(self, i, n):
        if self.timers[i].advance(n):
            self.request(TIMER_IRQ[i])

    def set_aux(self, i, level):
        if i not in (0, 1):
            raise ValueError('only TAI/TBI exist')
        old = self._effective_inputs() ^ self.aer
        self.aux[i] = bool(level)
        new = self._effective_inputs() ^ self.aer
        self._edge(old, new, self._eligible())
        bit = 1 << (4-i)
        if self.timers[i].mode == 8 and old & ~new & bit:
            self._count(i, 1)

    def tick(self, clocks):
        if not isinstance(clocks, int) or clocks < 0:
            raise ValueError('nonnegative integer timer clocks required')
        if any(t.mode > 8 for t in self.timers):
            raise NotImplementedError('MFP pulse-width mode')
        for i, t in enumerate(self.timers):
            if not 1 <= t.mode <= 7:
                continue
            n, t.phase = divmod(t.phase + clocks, DIV[t.mode])
            self._count(i, n)

    def _mode(self, i, mode):
        t = self.timers[i]
        if mode != t.mode:
            # First period after live prescaler changes is indeterminate.
            # Deterministic approximation: restart the prescaler.
            t.phase = 0
        t.mode = mode

    def read(self, reg):
        if reg == 0:
            return (self.gpip & self.ddr) | (self.pins & ~self.ddr)
        if reg == 1:
            return self.aer
        if reg == 2:
            return self.ddr
        if 3 <= reg <= 10:
            value = (self.enable, self.pending, self.service, self.mask)[(reg-3)//2]
            return (value >> (8 if reg & 1 else 0)) & 255
        if reg == 11:
            return self.vector
        if reg in (12, 13):
            return self.timers[reg-12].mode
        if reg == 14:
            return self.timers[2].mode << 4 | self.timers[3].mode
        if 15 <= reg <= 18:
            return self.timers[reg-15].count & 255
        raise NotImplementedError(f'MFP register {reg:02x}')

    def write(self, reg, value):
        v = value & 255
        if reg == 0:
            self.gpip = v
        elif reg == 1:
            old = self._effective_inputs() ^ self.aer
            self.aer = v
            new = self._effective_inputs() ^ v
            self._edge(old, new, self._eligible())
            for i, bit in enumerate((4, 3)):
                if self.timers[i].mode == 8 and old & ~new & (1 << bit):
                    self._count(i, 1)
        elif reg == 2:
            self.ddr = v
        elif 3 <= reg <= 10:
            field = ('enable', 'pending', 'service', 'mask')[(reg-3)//2]
            shift = 8 if reg & 1 else 0
            before = getattr(self, field)
            if field in ('pending', 'service'):
                after = before & ((v << shift) | (255 << (8-shift)))
            else:
                after = (before & ~(255 << shift)) | (v << shift)
            setattr(self, field, after)
            if field == 'enable':
                self.pending &= self.enable
        elif reg == 11:
            self.vector = v & 0xf8
            if not self.vector & 8:
                self.service = 0
        elif reg in (12, 13):
            i = reg - 12
            if v & 16:
                self.timers[i].output = False
            self._mode(i, v & 15)
        elif reg == 14:
            self._mode(2, (v >> 4) & 7)
            self._mode(3, v & 7)
        elif 15 <= reg <= 18:
            t = self.timers[reg-15]
            t.reload = v or 256
            if not t.mode:
                t.count = t.reload
        else:
            raise NotImplementedError(f'MFP register {reg:02x}')
