"""MC6840 PTM, continuous 16-bit and dual-8-bit count modes.
Motorola MC6840 User's Manual, sections 3.1-3.7 and 3.11.
Internal register-select indices only; no assumed NRP bus address or clock.
"""
from dataclasses import dataclass


@dataclass
class Timer:
    control: int = 0
    latch: int = 0xffff
    counter: int = 0xffff
    gate: bool = True
    output: bool = False
    prescale: int = 0


class MC6840:
    def __init__(self):
        self.reset()

    def reset(self):
        gates = [t.gate for t in self.timers] if hasattr(self, 'timers') else [True]*3
        self.timers = [Timer(gate=g) for g in gates]
        self.timers[0].control = 1
        self.flags = self.seen = self.msb = self.lsb = 0

    @property
    def held(self):
        return bool(self.timers[0].control & 1)

    @property
    def irq(self):
        return any(self.flags & (1 << i) and t.control & 0x40
                   for i, t in enumerate(self.timers))

    def _clear(self, i):
        self.flags &= ~(1 << i)
        self.seen &= ~(1 << i)

    def _init(self, i):
        t = self.timers[i]
        t.counter = t.latch
        t.output = False
        t.prescale = 0
        self._clear(i)

    def _control(self, i, v):
        t = self.timers[i]
        held = self.held
        if i == 2 and (t.control ^ v) & 1:
            t.prescale = 0
        t.control = v
        if i == 0 and held != self.held:
            for j in range(3):
                self._init(j)

    def write(self, reg, value):
        if not 0 <= reg < 8:
            raise ValueError('PTM register select')
        v = value & 255
        if reg == 0:
            self._control(0 if self.timers[1].control & 1 else 2, v)
        elif reg == 1:
            self._control(1, v)
        elif not reg & 1:
            self.msb = v
        else:
            i = (reg-3)//2
            t = self.timers[i]
            t.latch = self.msb << 8 | v
            if self.held or not t.control & 0x18:
                self._init(i)

    def read(self, reg):
        if not 0 <= reg < 8:
            raise ValueError('PTM register select')
        if reg == 0:
            return 0xff  # no-operation read; open bus approximation
        if reg == 1:
            self.seen = self.flags
            return self.flags | (0x80 if self.irq else 0)
        if reg & 1:
            return self.lsb
        i = (reg-2)//2
        n = self.timers[i].counter
        self.lsb = n & 255
        if self.seen & (1 << i):
            self._clear(i)
        return n >> 8

    def set_gate(self, i, high):
        t = self.timers[i]
        high = bool(high)
        if t.gate and not high and not t.control & 8:
            self._init(i)
        t.gate = high

    def output(self, i):
        t = self.timers[i]
        if t.control & 0x80 and t.control & 0x3c:
            # Mode 2 is continuous too (bit 4); allow its 16-bit output.
            if t.control & 0x2c:
                raise NotImplementedError('PTM output mode')
        return bool(t.control & 0x80 and t.output and not self.held)

    def _advance(self, i, n):
        t = self.timers[i]
        if not n or self.held or t.gate:
            return
        if t.control & 0x28:
            raise NotImplementedError('PTM single-shot/comparison mode')
        if t.control & 4 and t.control & 0x80:
            raise NotImplementedError('PTM dual-8-bit output waveform')
        if i == 2 and t.control & 1:
            n, t.prescale = divmod(n + t.prescale, 8)
        if not n:
            return
        if t.control & 4:
            base = (t.latch & 255) + 1
            remain = (t.counter >> 8)*base + (t.counter & 255)+1
            period = ((t.latch >> 8)+1)*base
            if n < remain:
                left = remain-n-1
                # During the initial low-byte segment, a deferred latch
                # write can leave the live low byte above the new reload.
                if n <= (t.counter & 255):
                    t.counter -= n
                    return
                hi, lo = divmod(left, base)
                t.counter = hi << 8 | lo
                return
            extra, rem = divmod(n-remain, period)
            hi, lo = divmod(period-rem-1, base)
            t.counter = hi << 8 | lo
        else:
            remain = t.counter+1
            if n < remain:
                t.counter -= n
                return
            extra, rem = divmod(n-remain, t.latch+1)
            t.counter = t.latch-rem
            t.output ^= bool((extra+1)&1)
        self.flags |= 1 << i
        # A newer timeout after status read must survive counter read.
        self.seen &= ~(1 << i)

    def tick(self, clocks):
        if not isinstance(clocks, int) or clocks < 0:
            raise ValueError('nonnegative integer clock ticks')
        for i, t in enumerate(self.timers):
            if t.control & 2:
                self._advance(i, clocks)

    def external_ticks(self, i, clocks):
        if not isinstance(clocks, int) or clocks < 0:
            raise ValueError('nonnegative integer clock ticks')
        if not self.timers[i].control & 2:
            self._advance(i, clocks)
