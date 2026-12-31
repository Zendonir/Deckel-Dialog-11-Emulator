"""The 680x0 boards: NPP main processor, NGE graphics, NSI interfaces, NRP axis control.

Memory maps are derived from the behaviour of the firmware, without schematics.
"""
from .chips.hd63484 import HD63484
from .chips.mc146818 import MC146818
from .chips.mc6840 import MC6840
from .chips.mc68681 import MC68681
from .chips.mc68901 import MC68901
from .cpu68k import CPU_68000, CPU_68020, Board, Registers

GLOBAL_020 = 0xfffe0000                          # global RAM as seen by the 68020
GLOBAL_000 = 0xfe0000                            # and by the 68000 boards
CMOS = 0x800000


class NPP(Board):
    """68020 with MC68901 (timers, interrupts), MC146818 (clock), 512 KiB RAM."""

    def __init__(self, rom, global_ram, cmos, clock):
        super().__init__('NPP', CPU_68020)
        self.rom = self.map(0, len(rom), rom, writable=False)
        self.ram = self.map(0x400000, 0x80000)
        self.map_buffer(CMOS, cmos)
        self.map_buffer(GLOBAL_020, global_ram)
        self.map_buffer(GLOBAL_000, global_ram)  # the NGE hands over 24-bit addresses
        self.g = global_ram
        self.attach(0x620000, 0x620003, Registers(4, 0xff))      # watchdog
        self.rtc = MC146818(32768, start=clock)
        self.rtc_index = 0
        self.attach(0x610000, 0x610001, _RTC(self))
        self.mfp = MC68901()
        self.attach(0x608000, 0x60802f, _MFP(self))
        self.power_fail = False                  # input of the power supply, level 6 autovector
        self._rtc_phase = self._square_wave = 0.0

    def update_irq(self):
        self.set_irq(6 if self.power_fail or self.mfp.irq else 0)

    def pins(self):
        """Mailboxes of the board: inputs 5 and 6 of the MC68901."""
        g = self.g
        return (0x20 if g[0xff88] | g[0xff89] else 0) | (0x40 if any(g[0xffc0:0xffd0]) else 0)

    def tick(self, seconds):
        self._rtc_phase += seconds * 32768
        n = int(self._rtc_phase)
        self._rtc_phase -= n
        self.rtc.tick(n)
        self.mfp.set_pins(self.pins())
        self._square_wave += seconds * 1024      # clock output of the MC146818 at timer B
        while self._square_wave >= 1:
            self._square_wave -= 1
            self.mfp.set_aux(1, True)
            self.mfp.set_aux(1, False)
        if not any(t.mode > 8 for t in self.mfp.timers):
            self.mfp.tick(int(seconds * 3686400))
        self.update_irq()

    def ack(self, level):
        if self.power_fail or level != 6:
            return None
        v = self.mfp.acknowledge()
        self.update_irq()
        return v


class _RTC:
    def __init__(self, npp):
        self.npp = npp

    def read(self, off, s):
        return self.npp.rtc.read(self.npp.rtc_index) if off else self.npp.rtc_index

    def write(self, off, s, v):
        if off:
            self.npp.rtc.write(self.npp.rtc_index, v)
        else:
            self.npp.rtc_index = v & 63


class _MFP:
    def __init__(self, npp):
        self.npp = npp

    def read(self, off, s):
        v = 0
        for i in range(s):
            self.npp.mfp.set_pins(self.npp.pins())
            v = v << 8 | self.npp.mfp.read(off + i)
        return v

    def write(self, off, s, v):
        for i in range(s):
            self.npp.mfp.write(off + i, v >> 8 * (s - 1 - i) & 0xff)
        self.npp.update_irq()


class NGE(Board):
    """68000 with the graphics controller HD63484."""
    FATAL = bytes.fromhex('4e72250060fa')        # STOP #$2500 / BRA back: end of a failed self-test

    def __init__(self, image, global_ram, cmos):
        super().__init__('NGE', CPU_68000)
        self.ram = self.map(0, 0x10000)
        self.no_ram = (0x10000, 0x40000)
        self.rom = self.map(0xa0000, len(image) - 0xa0000, image[0xa0000:], writable=False)
        self.map_buffer(CMOS, cmos)
        self.map_buffer(GLOBAL_000, global_ram)
        self.latches = _Latches(self)
        self.attach(0x400000, 0x400003, _Graphics(self))
        self.attach(0x400100, 0x4001ff, self.latches)
        self.attach(0x40800, 0x408ff, Registers(0x100))
        self.graphics = HD63484()
        self.graphics.expansion = self._expansion
        self.fatal_pc = image.find(self.FATAL, 0xa0000)
        if self.fatal_pc >= 0:
            self.breakpoints([self.fatal_pc])

    def _expansion(self):
        """Latch 0x400111: bit 3 = expand one bit plane of the source to the two
        colours in 0x400113, bits 5-4 = plane."""
        control, colour = self.latches.data[0x11], self.latches.data[0x13]
        return bool(control & 8), (3, 2, 0, 1)[control >> 4 & 3], colour >> 4, colour & 15

    def ack(self, level):
        return 0x86 if level == 2 else None

    def reset(self):
        super().reset()
        self.set_reg('A7', self.peek(0xa0000, 4))
        self.set_reg('PC', self.peek(0xa0004, 4))


class _Latches(Registers):
    """Control latches; the timer routine ends with a write of 8 to 0x40011b,
    which takes its interrupt back."""

    def __init__(self, nge):
        super().__init__(0x100)
        self.nge = nge

    def write(self, off, s, v):
        super().write(off, s, v)
        if off <= 0x1b < off + s and self.data[0x1b] & 8:
            self.nge.set_irq(0)


class _Graphics:
    def __init__(self, nge):
        self.nge = nge

    def read(self, off, s):
        g = self.nge.graphics
        if s == 4:
            return g.read(0) << 16 | g.read(1)
        v = g.read(off >> 1)
        return v if s == 2 else v & 255 if off & 1 else v >> 8

    def write(self, off, s, v):
        if s == 4:
            self.nge.graphics.write(0, v >> 16)
            self.nge.graphics.write(1, v & 0xffff)
        elif s == 2:
            self.nge.graphics.write(off >> 1, v)
        else:
            raise ValueError('byte write to the HD63484')


class Card(Board):
    """68000 card with a mailbox in the global RAM and interrupt lines."""

    def __init__(self, name, banks, ram_size, global_ram, cmos, start, mailbox):
        super().__init__(name, CPU_68000)
        self.ram = self.map(0, ram_size)
        for base, data in banks.items():
            self.map(base, len(data), data, writable=False)
        self.map_buffer(GLOBAL_000, global_ram)
        self.map_buffer(CMOS, cmos)
        self.g = global_ram
        self.start = start
        self.mailbox, self.mailbox_level = mailbox
        self._mailbox_busy = False
        self.lines = {}                          # name -> [active, level, vector, edge]
        self.ticking = []                        # everything with tick(seconds)

    def line(self, name, active, level, vector=None, edge=False):
        self.lines[name] = [active, level, vector, edge]
        self._update_irq()

    def _update_irq(self):
        self.set_irq(max([n[1] for n in self.lines.values() if n[0]] or [0]))

    def ack(self, level):
        for n in self.lines.values():
            if n[0] and n[1] == level:
                if n[3]:
                    n[0] = False
                    self._update_irq()
                return n[2]
        return None

    def poll_mailbox(self):
        busy = any(self.g[self.mailbox:self.mailbox + 16])
        if busy and not self._mailbox_busy:
            self.line('mailbox', True, self.mailbox_level, edge=True)
        self._mailbox_busy = busy

    def tick(self, seconds):
        for d in self.ticking:
            d.tick(seconds)

    def reset(self):
        super().reset()
        self.set_reg('A7', self.peek(self.start, 4))
        self.set_reg('PC', self.peek(self.start + 4, 4))


class NSI(Card):
    """Interfaces: duart1 = external serial ports (channel A: device 1),
    duart2 channel A = bus to the operator panel."""

    def __init__(self, banks, global_ram, cmos):
        super().__init__('NSI', banks, 0x10000, global_ram, cmos, 0x80000, (0xffb0, 2))
        self.no_ram = (0x10000, 0x40000)
        self.map_buffer(0x100000, global_ram)
        self.duart1 = self._duart('duart1', 0x180000, 4)
        self.duart2 = self._duart('duart2', 0x1c0000, 5)

    def _duart(self, name, base, level):
        d = MC68681(name)
        d.irq = lambda active, vector: self.line(name, active, level, vector)
        self.attach(base, base + 0x1f, d)
        self.ticking.append(d)
        return d


class NRP(Card):
    """Axis control. The top 4 KiB of the address space hold its own devices:
    MC6840 timer, setpoint D/A converter with one sample/hold per axis."""
    PAGE = 0xfff000
    TIMER = 0xfff780
    DAC, STROBE = 0xfff700, 0xfff710
    CLOCK = 800_000
    ERROR_ENTRIES = (0xe5c0a, 0xe5c0e)           # V7.07

    def __init__(self, banks, global_ram, cmos):
        super().__init__('NRP', banks, 0x40000, global_ram, cmos, 0xe0000, (0xff90, 3))
        self.unmap(self.PAGE, 0x1000)
        self.attach(self.PAGE, 0xffffff, _NRPPage(self))
        self.timer = MC6840()
        for i in range(3):
            self.timer.set_gate(i, False)
        self.dac = 0
        self.setpoints = [0] * 16                # D/A value per axis channel
        self._phase = 0.0
        self.axes = AxisCards(self.setpoints)
        self.ticking += [self._Clock(self), self.axes]
        self.attach(0xe00000, 0xe03fff, self.axes)
        # one axis card in the rack: its slot answers, the others end in a bus error
        self.attach(0xe04c00, 0xe04c01, Registers(2))
        self.set_read_faults((0xe04800, 0xe04400, 0xfff982, 0xfff902, 0xfff882))

    class _Clock:
        def __init__(self, nrp):
            self.nrp = nrp

        def tick(self, seconds):
            n = self.nrp
            n._phase += seconds * n.CLOCK
            count = int(n._phase)
            n._phase -= count
            n.timer.tick(count)
            n.line('timer', n.timer.irq, 6)


class _NRPPage:
    def __init__(self, nrp):
        self.nrp = nrp

    def read(self, off, s):
        a = NRP.PAGE + off
        if NRP.TIMER <= a < NRP.TIMER + 16:
            return self.nrp.timer.read((a - NRP.TIMER - 1) // 2) if a & 1 else 0xff
        o = a - GLOBAL_000
        return int.from_bytes(self.nrp.g[o:o + s], 'big')

    def write(self, off, s, v):
        n, a = self.nrp, NRP.PAGE + off
        if NRP.TIMER <= a < NRP.TIMER + 16:
            if a & 1:
                n.timer.write((a - NRP.TIMER - 1) // 2, v)
            return
        if a == NRP.DAC and s == 2:
            n.dac = v - 0x10000 if v & 0x8000 else v
        elif a == NRP.STROBE and s == 2:
            for b in range(16):
                if not v >> b & 1:
                    n.setpoints[b] = n.dac
        o = a - GLOBAL_000
        n.g[o:o + s] = v.to_bytes(s, 'big')


class AxisCards:
    """Counters of the measuring systems and the axis drives (simplified model).

    Channel k has its registers at 0xC00 + 0x40 * k. A drive turns the setpoint
    into speed: counts/s = gain * D/A value, with a first-order lag tau.
    A write to 0x2000 latches all counters; +2 is the way since the last latch.
    Reference marks: +0x15 bit 0 = mark passed, +4 = way up to the mark.
    """
    CHANNELS = 4

    def __init__(self, setpoints):
        n = self.CHANNELS
        self.setpoints = setpoints
        self.gain = [1.0] * n
        self.tau = 0.0
        self.marks = {}                          # channel -> counts of the reference marks
        self.pos = [0.0] * n                     # position in counts
        self.speed = [0.0] * n
        self.latched, self.delta = [0] * n, [0] * n
        self.mark, self.mark_way = [None] * n, [0] * n
        self.control = [0] * n                   # +0x11, bit 0 = look for a mark

    def tick(self, seconds):
        for k in range(self.CHANNELS):
            target = self.gain[k] * self.setpoints[k]
            self.speed[k] += (target - self.speed[k]) * (min(1.0, seconds / self.tau) if self.tau > 0 else 1)
            self.move(k, self.speed[k] * seconds)

    def move(self, k, counts):
        """Moves channel k by hand."""
        old = self.pos[k]
        self.pos[k] = new = old + counts
        if self.control[k] & 1:
            for m in self.marks.get(k, ()):
                if min(old, new) < m <= max(old, new) or min(old, new) <= m < max(old, new):
                    self.mark[k] = m
                    self.mark_way[k] = self._word(int(m) - self.latched[k])

    @staticmethod
    def _word(v):
        return max(-0x8000, min(0x7fff, v))

    def read(self, off, s):
        k, reg = divmod(off - 0xc00, 0x40)
        if not 0 <= k < self.CHANNELS:
            return 0
        if reg == 2 and s == 2:
            return self.delta[k] & 0xffff
        if reg == 4 and s == 2:
            self.mark[k] = None
            return self.mark_way[k] & 0xffff
        if reg == 0x11 and s == 1:
            return self.control[k]
        if reg == 0x15 and s == 1:
            return int(self.mark[k] is not None)
        return 0

    def write(self, off, s, v):
        k, reg = divmod(off - 0xc00, 0x40)
        if 0 <= k < self.CHANNELS and reg == 0x11 and s == 1:
            self.control[k] = v & 0xff
            if not v & 1:
                self.mark[k] = None
        if off == 0x2000:
            for k in range(self.CHANNELS):
                before = self.latched[k]
                self.delta[k] = self._word(int(self.pos[k]) - before)
                self.latched[k] += self.delta[k]
                if self.mark[k] is not None:
                    self.mark_way[k] = self._word(int(self.mark[k]) - before)
