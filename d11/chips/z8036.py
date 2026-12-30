"""Zilog Z8036 CIO: the functions the PLC processor board uses.

After the Zilog Z8036/Z8536 technical manual (PS011201). Modelled: independent
timers with internal clock, interrupts with vectors, simple and level pattern
bit ports with ones catchers, a 4-bit port C. Not modelled: linked timers,
handshake, timer pins, transition patterns. Timer mode DCS = 3 is reserved in
the manual; it counts down like the others here.
"""
from dataclasses import dataclass

IUS, IE, IP, ERR = 0x80, 0x40, 0x20, 0x10
PRIORITY = (0x0c, 0x08, 0x0b, 0x09, 0x0a)
ENABLE = (0x40, 0x20, 0x10)


def byte(v):
    if type(v) is not int or not 0 <= v <= 255:
        raise ValueError('expected unsigned byte')
    return v


class BitPort:
    def __init__(self, mode, direction, polarity, special, pp, transition, mask,
                 output, pins, caught):
        self.mode,self.direction,self.polarity,self.special,self.pp,self.transition,self.mask = [
            byte(v) for v in (mode,direction,polarity,special,pp,transition,mask)]
        if mode not in (0,6) or transition:
            raise NotImplementedError('only simple and level pattern bit ports')
        self.output=byte(output)&~direction&255
        self.pins=byte(pins)
        self.caught=byte(caught)
        if self.caught & ~self.catch_mask:
            raise ValueError('initial catcher bits outside configured inputs')
        self.frozen=None
        self._capture()

    @property
    def catch_mask(self):
        return self.direction & self.special

    def _capture(self):
        self.caught |= (self.pins ^ self.polarity) & self.catch_mask

    def drive(self, pins):
        self.pins=byte(pins)
        self._capture()

    def write(self, value):
        value=byte(value)
        self.output=value & ~self.direction & 255
        # A zero clears a catcher, but a still-active level sets it again.
        self.caught &= value
        self._capture()

    def read(self):
        direct=(self.pins^self.polarity)&self.direction&~self.catch_mask
        return direct|self.caught|self.output

    def driven_outputs(self):
        """Return (driven mask, physical levels). Released open drain is not high."""
        outputs=~self.direction&255
        levels=(self.output^self.polarity)&outputs
        driven=outputs&~(self.special&levels)
        return driven,levels&driven

    def matches(self):
        return (~(self.read()^self.pp)&self.mask&255) if self.mode==6 else 0

    def vector(self, base):
        if self.mode!=6:
            raise NotImplementedError('non-PEV port status encoding')
        if self.frozen is not None:
            return self.frozen
        highest=max(0,self.matches().bit_length()-1)
        return (byte(base)&~0x0e)|(highest<<1)


@dataclass
class Timer:
    count: int = 0
    running: bool = False
    gate: bool = False
    latch: int | None = None
    missed: bool = False


class Z8036:
    def __init__(self):
        self.reset()

    def reset(self):
        # Time constants are not affected by reset; deterministic cold start.
        old = getattr(self, 'regs', bytearray(48))
        self.regs = bytearray(48)
        self.regs[0x16:0x1c] = old[0x16:0x1c]
        self.regs[0] = 1
        self.timers = [Timer() for _ in range(3)]
        self.status = {i: 0 for i in PRIORITY}
        self.bitports = {}
        self.port_c = None

    def attach_port_c(self, *, pins, caught=0):
        """Explicit independent 4-bit GPIO, not handshake or timer pins."""
        if self.port_c is not None or self.regs[0]&1 or not self.regs[1]&0x10:
            raise ValueError('Port C unavailable')
        if any(self.regs[i]&0xc0 for i in (0x20,0x28)) or any(self.regs[i]&0x78 for i in (0x1c,0x1d,0x1e)):
            raise NotImplementedError('Port C alternate pin functions unsupported')
        if any(type(x) is not int or not 0<=x<=15 for x in (pins,caught)):
            raise ValueError('Port C levels must be nibbles')
        self.port_c=BitPort(0,0xf0|(self.regs[6]&15),self.regs[5]&15,self.regs[7]&15,
                            0,0,0,self.regs[15]&15,pins,caught)

    def attach_bitport(self, port, *, pins, caught):
        """Attach explicit physical levels after configuration, never default pins."""
        if port not in ('A','B'):
            raise ValueError('only ports A/B')
        reg=8 if port=='A' else 9
        base=0x20 if port=='A' else 0x28
        enable=4 if port=='A' else 0x80
        if self.regs[0]&1 or not self.regs[1]&enable or self.regs[1]&8:
            raise NotImplementedError('port must be enabled and independent')
        if reg in self.bitports or self.status[reg]&IUS:
            raise ValueError('port already attached or under service')
        obj=BitPort(self.regs[base], self.regs[base+3], self.regs[base+2],
                    self.regs[base+4], self.regs[base+5], self.regs[base+6],
                    self.regs[base+7], self.regs[reg+5], pins, caught)
        self.bitports[reg]=obj
        self._sync_bitport(reg)

    def _sync_bitport(self, reg):
        if self.bitports[reg].matches():
            self.status[reg] |= IP

    def drive_bitport(self, port, pins):
        reg={'A':8,'B':9}.get(port)
        if reg not in self.bitports:
            raise ValueError('port has no explicit pin source')
        self.bitports[reg].drive(pins)
        self._sync_bitport(reg)

    def enabled(self, i):
        return bool(self.regs[1] & ENABLE[i])

    def reload(self, i):
        p = 0x16 + 2*i
        return int.from_bytes(self.regs[p:p+2], 'big') or 65536

    def pending(self):
        if not self.regs[0] & 0x80:
            return None
        for reg in PRIORITY:
            st = self.status[reg]
            if st & IUS:
                break
            if st & (IE | IP) == IE | IP:
                return reg
        return None

    @property
    def irq(self):
        return self.pending() is not None

    def _vector(self, reg):
        if reg is None:
            return 0xff
        vis = 0x10 if reg == 8 else 0x08 if reg == 9 else 0x04
        base = self.regs[2 if reg == 8 else 3 if reg == 9 else 4]
        if not self.regs[0] & vis:
            return base
        if reg in (8, 9):
            if reg in self.bitports:
                return self.bitports[reg].vector(base)
            raise NotImplementedError('CIO port status vector')
        # Zilog manual table 5-1: bits 2:1, CT3=00, CT2=01,
        # CT1=10, error=11; all other base vector bits preserved.
        code = 3 if self.status[reg] & ERR else 12-reg
        return (base & ~0x06) | (code << 1)

    def acknowledge(self):
        reg = self.pending()
        if reg is None:
            return None
        v = None if self.regs[0] & 0x20 else self._vector(reg)
        if reg in self.bitports:
            self.bitports[reg].frozen = v
        self.status[reg] |= IUS
        return v

    def _command(self, reg, v):
        st = self.status[reg]
        op = v >> 5
        if op == 1:
            st &= ~(IP | IUS | ERR)
        elif op == 2:
            st |= IUS
        elif op == 3:
            st &= ~IUS
        elif op == 4:
            st |= IP
        elif op == 5:
            st &= ~(IP | ERR)
        elif op == 6:
            st |= IE
        elif op == 7:
            st &= ~IE
        if reg >= 10:
            i = reg - 10
            t = self.timers[i]
            if op in (1, 5) and t.missed:
                st |= IP | ERR
                t.missed = False
            t.gate = bool(v & 4)
            if self.enabled(i):
                if v & 8 and t.latch is None:
                    t.latch = t.count
                if v & 2 and (not t.running or self.regs[0x1c+i] & 4):
                    t.count = self.reload(i)
                    t.running = True
        self.status[reg] = st
        if reg in self.bitports:
            if not st&IUS:
                self.bitports[reg].frozen=None
            self._sync_bitport(reg)

    def write(self, reg, value):
        if not 0 <= reg < 48:
            raise ValueError('reserved CIO register')
        v = value & 255
        if reg == 0:
            if v & 1:
                self.reset()
            elif self.regs[0] & 1:
                self.regs[0] = 0
            else:
                self.regs[0] = v
            return
        if self.regs[0] & 1:
            return
        if self.port_c is not None:
            if ((reg in (5,6,7) and (v^self.regs[reg])&15)
                    or (reg==1 and (v^self.regs[1])&0x10)
                    or (reg in (0x20,0x28) and v&0xc0)
                    or (reg in (0x1c,0x1d,0x1e) and v&0x78)):
                raise NotImplementedError('attached Port C reconfiguration unsupported')
        if reg==15:
            mask=(~(v>>4))&15
            self.regs[15]=(self.regs[15]&~mask)|(v&mask)
            if self.port_c is not None:
                # Protected catcher bits must not be cleared.
                self.port_c.write((v&mask)|((~mask)&(self.port_c.output|self.port_c.caught)))
            return
        for port, obj in self.bitports.items():
            base=0x20 if port==8 else 0x28
            enable=4 if port==8 else 0x80
            if ((base<=reg<base+8 and self.regs[reg]!=v)
                    or (reg==1 and (v^self.regs[1])&(enable|8))
                    or (reg==port and v&1)):
                raise NotImplementedError('attached bit-port reconfiguration or IOE unsupported')
        if reg-5 in self.bitports and reg in (0x0d,0x0e):
            self.bitports[reg-5].write(v)
            self.regs[reg]=v
            self._sync_bitport(reg-5)
        elif reg in self.status:
            self._command(reg, v)
        elif reg in range(0x10, 0x16) or reg == 0x1f:
            return
        else:
            self.regs[reg] = v
            if reg == 1:
                for i, t in enumerate(self.timers):
                    if not self.enabled(i):
                        t.running = False
                        t.latch = None
                        t.count = 0

    def read(self, reg):
        if not 0 <= reg < 48:
            raise ValueError('reserved CIO register')
        if self.regs[0] & 1:
            return 1 if reg == 0 else 0
        if reg == 0x1f:
            return self._vector(self.pending())
        if reg==15 and self.port_c is not None:
            return 0xf0|(self.port_c.read()&15)
        if reg in (2, 3, 4) and self.regs[0] & 0x80:
            raise NotImplementedError('CIO base vector status read with MIE')
        if reg in (0x0d,0x0e) and reg-5 in self.bitports:
            return self.bitports[reg-5].read()
        if reg in self.status:
            st = self.status[reg]
            if reg in self.bitports:
                port=self.bitports[reg]
                st |= (2 if port.matches() else 0) | (8 if port.mode==0 else 0)
            if reg >= 10:
                t = self.timers[reg-10]
                st |= (8 if t.latch is not None else 0) | (4 if t.gate else 0) | int(t.running)
            return st
        if 0x10 <= reg <= 0x15:
            t = self.timers[(reg-0x10)//2]
            n = t.count if t.latch is None else t.latch
            if reg & 1:
                t.latch = None
                return n & 255
            return (n >> 8) & 255
        return self.regs[reg]

    def tick_counts(self, n):
        """Advance integer PCLK/2 ticks, not CPU cycles. No board clock assumed."""
        if not isinstance(n, int) or n < 0:
            raise ValueError('nonnegative integer count ticks required')
        if n == 0:
            return
        # Validate all active channels before changing any of them.
        for i, t in enumerate(self.timers):
            if not (self.enabled(i) and t.running and t.gate):
                continue
            mode = self.regs[0x1c+i]
            dcs = mode & 3
            if mode & 0x78 or dcs == 2 or (i == 1 and self.regs[1] & 3):
                raise NotImplementedError('CIO external/linked/square-wave timing')
        for i, t in enumerate(self.timers):
            if not (self.enabled(i) and t.running and t.gate):
                continue
            mode = self.regs[0x1c+i]
            if n < t.count:
                t.count -= n
                continue
            st = self.status[10+i]
            periods = 1
            if mode & 0x80:
                extra, rem = divmod(n-t.count, self.reload(i))
                periods += extra
                t.count = self.reload(i)-rem
            else:
                t.count = 0
                t.running = False
            if st & IP or periods > 1:
                t.missed = True
            self.status[10+i] = st | IP


class Z8036Bus:
    """Multiplexed address/data bus: AD0-AD7 select the register (bit RJA)."""

    def __init__(self, chip):
        self.chip = chip
        self.reg = None                      # register of the last access

    def _select(self, ad):
        reg = (ad if self.chip.read(0) & 2 else ad >> 1) & 0x3f
        if reg >= 0x30:
            raise NotImplementedError(f'undocumented CIO register {reg:02x}')
        self.reg = reg
        return reg

    def read(self, ad):
        return self.chip.read(self._select(ad))

    def write(self, ad, value):
        self.chip.write(self._select(ad), byte(value))


class CIOClock:
    """Nominal CPU cycles to timer ticks (PCLK / 2, PCLK = CPU clock)."""

    def __init__(self, chip):
        self.chip = chip
        self.odd = 0

    def advance(self, cycles):
        ticks, self.odd = divmod(self.odd + cycles, 2)
        if ticks:
            self.chip.tick_counts(ticks)
