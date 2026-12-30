"""MC146818A RTC functional model; internal register indices, not board addresses.
Motorola ADI-1026, tables 4-6 and registers A-D. Offline only.
"""
from datetime import datetime, timedelta

CLOCKS = (4194304, 1048576, 32768)
SET, PIE, AIE, UIE, SQWE, DM, H24, DSE = (128, 64, 32, 16, 8, 4, 2, 1)


class MC146818:
    def __init__(self, oscillator_hz, start=datetime(2000, 1, 1), user_ram=None):
        if oscillator_hz not in CLOCKS:
            raise ValueError('unsupported oscillator frequency')
        self.hz = oscillator_hz
        self.reg = bytearray(64)
        self.reg[10] = CLOCKS.index(self.hz) << 4
        self.reg[11] = H24
        self.phase = self.period_phase = 0
        self.flags = 0
        self.valid = True
        self.power_good = True
        self._store(start, (start.weekday()+1) % 7 + 1)
        if user_ram is not None:
            if len(user_ram) != 50:
                raise ValueError('RTC user RAM must contain 50 bytes')
            self.reg[14:] = user_ram

    def _encode(self, n):
        return n if self.reg[11] & DM else (n//10 << 4) | n%10

    def _decode(self, n):
        if self.reg[11] & DM:
            return n
        if n >> 4 > 9 or n & 15 > 9:
            raise ValueError('invalid BCD calendar')
        return (n >> 4)*10 + (n & 15)

    def _store(self, d, weekday):
        h = self._encode(d.hour) if self.reg[11] & H24 else self._encode(d.hour%12 or 12) | (128 if d.hour >= 12 else 0)
        for i, n in ((0,d.second),(2,d.minute),(6,weekday),(7,d.day),(8,d.month),(9,d.year%100)):
            self.reg[i] = self._encode(n)
        self.reg[4] = h

    def _calendar(self):
        h = self.reg[4]
        if self.reg[11] & H24:
            h = self._decode(h)
        else:
            n = self._decode(h & 127)
            if not 1 <= n <= 12:
                raise ValueError('invalid 12-hour value')
            h = n%12 + (12 if h & 128 else 0)
        s, m, w, day, month, year = (self._decode(self.reg[i]) for i in (0,2,6,7,8,9))
        if not 1 <= w <= 7 or not 0 <= year <= 99:
            raise ValueError('invalid calendar')
        return datetime(2000+year, month, day, h, m, s), w

    @property
    def irq(self):
        return bool(self.flags & self.reg[11] & 0x70)

    @property
    def running(self):
        return (self.reg[10] >> 4) == CLOCKS.index(self.hz)

    @property
    def period(self):
        rate = self.reg[10] & 15
        if not rate:
            return None
        if self.hz == 32768 and rate in (1, 2):
            rate += 7
        return self.hz // (65536 >> rate)

    def reset(self):
        self.reg[11] &= ~(PIE | AIE | UIE | SQWE)
        self.flags = 0

    def set_power_sense(self, good):
        self.power_good = bool(good)
        if not good:
            self.valid = False

    def read(self, index):
        if not 0 <= index < 64:
            raise ValueError('RTC register index')
        if index == 10:
            # Approximate UIP window ending at atomic calendar update.
            width = (self.hz * (2228 if self.hz == 32768 else 492)+999999)//1000000
            return self.reg[10] | (128 if self.running and not self.reg[11] & SET and self.phase >= self.hz-width else 0)
        if index == 12:
            value = self.flags | (128 if self.irq else 0)
            self.flags = 0
            return value
        if index == 13:
            value = 128 if self.valid else 0
            self.valid = self.power_good
            return value
        return self.reg[index]

    def write(self, index, value):
        if not 0 <= index < 64:
            raise ValueError('RTC register index')
        v = value & 255
        if index in (12,13):
            return
        if index == 10:
            old = self.reg[10] >> 4
            v &= 127
            new = v >> 4
            if new in (3,4,5):
                raise NotImplementedError('RTC factory test divider mode')
            if old != new:
                self.phase = self.hz//2 if old in (6,7) and new == CLOCKS.index(self.hz) else 0
            if self.reg[10] != v:
                self.period_phase = 0
        elif index == 11 and v & SET:
            v &= ~UIE
        elif index == 0:
            v &= 127
        self.reg[index] = v

    def tick(self, clocks):
        """Advance explicit integer oscillator ticks, independent of host time."""
        if not isinstance(clocks, int) or clocks < 0:
            raise ValueError('nonnegative integer oscillator ticks required')
        if not self.running or not clocks:
            return
        if self.reg[11] & DSE and not self.reg[11] & SET:
            raise NotImplementedError('RTC historical daylight-saving rule')
        if self.period is not None:
            events, self.period_phase = divmod(self.period_phase+clocks, self.period)
            if events:
                self.flags |= PIE
        seconds, self.phase = divmod(self.phase+clocks, self.hz)
        if self.reg[11] & SET:
            return
        for _ in range(seconds):
            d, w = self._calendar()
            nxt = d + timedelta(seconds=1)
            self._store(nxt, w%7+1 if nxt.day != d.day else w)
            self.flags |= UIE
            if all(self.reg[a] & 0xc0 == 0xc0 or self.reg[a] == self.reg[t] for a,t in ((1,0),(3,2),(5,4))):
                self.flags |= AIE

    def user_ram(self):
        return bytes(self.reg[14:])

    def battery_image(self):
        """64-byte canonical battery image, not a live CPU/RTC snapshot.

        Calendar, alarm, control A/B and all 50 user bytes survive.
        Interrupt flags, divider phase and pin levels are transient.
        D bit 7 records the model's validity latch without a read side effect.
        """
        image = bytearray(self.reg)
        image[10] &= 0x7f
        image[12] = 0
        image[13] = 0x80 if self.valid else 0
        return bytes(image)

    @classmethod
    def from_battery_image(cls, oscillator_hz, image):
        """Restore battery contents, then apply the model's normal reset.

        No host-clock adjustment or elapsed power-off time is inferred.
        Raw calendar bytes are preserved even during unfinished SET writes.
        """
        image = bytes(image)
        if len(image) != 64 or image[10] & 0x80 or image[12] != 0 or image[13] & 0x7f:
            raise ValueError('invalid RTC battery image')
        if (image[10] >> 4) in (3, 4, 5):
            raise ValueError('unsupported RTC factory divider in battery image')
        rtc = cls(oscillator_hz)
        rtc.reg[:] = image
        rtc.valid = bool(image[13] & 0x80)
        rtc.reg[13] = 0
        rtc.reset()
        return rtc
