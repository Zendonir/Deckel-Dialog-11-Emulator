"""MC68681 DUART model (registers on odd byte addresses, stride 2).

Implemented: mode register pointer, channel commands, status, RX FIFO (3 deep),
TX with configurable sink, local/remote/auto-echo loopback (MR2 bits 7:6),
input/output port, counter/timer (ACR bit 6 timer mode, X1 = 3.6864 MHz),
interrupt status/mask and vector register.
Optional (exact_baud=True): character time from CSR (TX nibble), ACR bit 7
(baud set) and MR1/MR2 frame format, per the MC68681 baud table at X1 =
3.6864 MHz. Off by default; then the fixed char_time applies.
Not implemented: physical TX FIFO depth, break, parity/framing errors, RX
pacing (characters arrive when the caller delivers them). Offline model, no
real serial lines.
"""

from .serial_tx import advance, enqueue

X1 = 3686400

# MC68681 baud rate table (X1 = 3.6864 MHz), CSR code -> baud for ACR[7] = 0 / 1.
# Codes 0xD (timer) and 0xE/0xF (external IP clock) are not in the table.
BAUD_SET = (
    (50, 110, 134.5, 200, 300, 600, 1200, 1050, 2400, 4800, 7200, 9600, 38400),
    (75, 110, 134.5, 150, 300, 600, 1200, 2000, 2400, 4800, 1800, 9600, 19200),
)


def baud_rate(csr_code, acr):
    """Baud for a 4-bit CSR code, or None for timer/external clock codes."""
    code = csr_code & 0x0f
    if code >= len(BAUD_SET[0]):
        return None
    return BAUD_SET[(acr >> 7) & 1][code]


def frame_bits(mr1, mr2):
    """Bits per character on the wire: start + data + parity + stop."""
    data = 5 + (mr1 & 3)
    pm = (mr1 >> 3) & 3            # 00 with parity, 01 force parity, 10 none, 11 multidrop
    parity = 0 if pm == 2 else 1
    sl = mr2 & 0x0f                # MR2[3:0] stop bit length
    if sl < 8:
        stop = (1.0625 if data == 5 else 0.5625) + sl * 0.0625
    else:
        stop = 1.5625 + (sl - 8) * 0.0625
    return 1 + data + parity + stop


class Channel:
    def __init__(self, duart, name):
        self.duart = duart
        self.name = name
        self.tx_char_time_override = None   # set by a bridge that times the line itself
        self.reset()
        self.sink = None      # callable(byte) for transmitted characters

    def reset(self):
        self.mr = [0, 0]
        self.mrp = 0
        self.rx = []
        self.rx_en = False
        self.tx_en = False
        self.tx_busy = 0.0       # remaining seconds of the character on the wire
        self.txq = []
        self.csr = 0
        self.overrun = False
        self.rx_ad = []          # multidrop A/D bit per received character

    def status(self):
        s = 0
        if self.rx:
            s |= 0x01
            if self.rx_ad and self.rx_ad[0]:
                s |= 0x20        # multidrop: A/D bit reported as parity error flag
        if len(self.rx) >= 3:
            s |= 0x02
        if self.tx_en and not self.tx_busy:
            s |= 0x04 | 0x08
        if self.overrun:
            s |= 0x10
        return s

    def command(self, v):
        if v & 1:
            self.rx_en = True
        if v & 2:
            self.rx_en = False
        if v & 4:
            self.tx_en = True
        if v & 8:
            self.tx_en = False
        misc = (v >> 4) & 7
        if misc == 1:
            self.mrp = 0
        elif misc == 2:
            self.rx = []
            self.rx_ad = []
            self.rx_en = False
        elif misc == 3:
            self.tx_en = False
            self.tx_busy = 0
            self.txq.clear()
        elif misc == 4:
            self.overrun = False

    def multidrop(self):
        return (self.mr[0] >> 3) & 3 == 3

    def bits(self):
        return 5 + (self.mr[0] & 3)

    def receive(self, b, ad=None):
        """Character from the wire. In multidrop mode b's bit above the data bits is A/D."""
        n = self.bits()
        if self.multidrop() and ad is None:
            ad = (b >> n) & 1
        # Multidrop wake-up: a disabled receiver still accepts address characters (A/D = 1).
        if not self.rx_en and not (self.multidrop() and ad):
            return
        if len(self.rx) >= 3:
            self.overrun = True
            return
        self.rx.append(b & ((1 << n) - 1))
        self.rx_ad.append(ad or 0)

    def pop(self):
        if self.rx_ad:
            self.rx_ad.pop(0)
        return self.rx.pop(0) if self.rx else 0

    def baud(self):
        """Configured TX baud, None if unknown (external clock)."""
        code, d = self.csr & 0x0f, self.duart
        if code == 0x0d:             # timer output = 16 x baud
            src = (d.acr >> 4) & 7
            if not d.acr & 0x40 or src not in (6, 7) or d.ctr_preset < 2:
                return None
            return X1 / (16 if src == 7 else 1) / (2 * d.ctr_preset) / 16
        return baud_rate(code, d.acr)

    @property
    def tx_char_time(self):
        if self.tx_char_time_override is not None:
            return self.tx_char_time_override
        if self.duart.exact_baud:
            b = self.baud()
            if b:
                return frame_bits(*self.mr) / b
        return self.duart.char_time

    def transmit(self, b):
        if not self.tx_en:
            return
        mode = (self.mr[1] >> 6) & 3
        n = self.bits()
        b &= (1 << n) - 1
        if self.multidrop():
            b |= ((self.mr[0] >> 2) & 1) << n      # A/D bit from MR1 bit 2
        # Local loopback arrives at once; only the transmitter is timed.
        self.tx_busy = enqueue(self.txq, self.tx_busy, b if mode == 0 else None,
                               self.tx_char_time)
        if mode == 2:
            self.receive(b)

    def tick(self, seconds):
        self.tx_busy, completed = advance(self.txq, self.tx_busy, seconds,
                                          self.tx_char_time)
        if self.sink:
            for b in completed:
                self.sink(b)


class MC68681:
    def __init__(self, name='DUART'):
        self.name = name
        self.a = Channel(self, 'A')
        self.b = Channel(self, 'B')
        self.acr = 0
        self.imr = 0
        self.isr_extra = 0
        self.ivr = 0x0f
        self.ip = 0x00
        self.opcr = 0
        self.op = 0
        self.ctr_preset = 0
        self.ctr = 0
        self.ctr_running = False
        self.ctr_ready = False
        self.cycle_acc = 0.0
        self.irq = None       # callable(active, vector)
        self.char_time = 10 / 62500  # seconds per character (assumed 1 MHz / 16; CSR uses external clock)
        self.exact_baud = False      # opt-in: char time from CSR/ACR/MR (see module docstring)

    # ---------------------------------------------------------------
    def isr(self):
        s = 0
        if self.a.status() & 0x04:
            s |= 0x01
        if self.a.status() & 0x01:
            s |= 0x02
        if self.ctr_ready:
            s |= 0x08
        if self.b.status() & 0x04:
            s |= 0x10
        if self.b.status() & 0x01:
            s |= 0x20
        return s

    def update_irq(self):
        if self.irq:
            self.irq(bool(self.isr() & self.imr), self.ivr)

    def read(self, off, s):
        if s != 1:
            v = 0
            for i in range(s):
                v = (v << 8) | self.read(off + i, 1)
            return v
        if not off & 1:
            return 0xff
        reg = off >> 1
        if reg > 15:
            return 0xff
        ch = self.a if reg < 8 else self.b
        r = reg & 7
        if reg in (0, 8):
            v = ch.mr[ch.mrp]
            ch.mrp = 1
            return v
        if reg in (1, 9):
            return ch.status()
        if reg in (3, 11):
            v = ch.pop()
            self.update_irq()
            return v
        if reg == 4:
            return 0x0f          # IPCR: no changes
        if reg == 5:
            return self.isr()
        if reg == 6:
            return (self.ctr >> 8) & 0xff
        if reg == 7:
            return self.ctr & 0xff
        if reg == 12:
            return self.ivr
        if reg == 13:
            return self.ip | 0x80
        if reg == 14:            # start counter command
            self.ctr = self.ctr_preset
            self.ctr_running = True
            return 0xff
        if reg == 15:            # stop counter command (clears counter-ready)
            self.ctr_ready = False
            if not self.acr & 0x40:
                self.ctr_running = False
            self.update_irq()
            return 0xff
        return 0xff

    def write(self, off, s, v):
        if s != 1:
            for i in range(s):
                self.write(off + i, 1, (v >> (8 * (s - 1 - i))) & 0xff)
            return
        if not off & 1:
            return
        reg = off >> 1
        if reg > 15:
            return
        ch = self.a if reg < 8 else self.b
        v &= 0xff
        if reg in (0, 8):
            ch.mr[ch.mrp] = v
            ch.mrp = 1
        elif reg in (1, 9):
            ch.csr = v
        elif reg in (2, 10):
            ch.command(v)
        elif reg in (3, 11):
            ch.transmit(v)
        elif reg == 4:
            self.acr = v
        elif reg == 5:
            self.imr = v
        elif reg == 6:
            self.ctr_preset = (v << 8) | (self.ctr_preset & 0xff)
        elif reg == 7:
            self.ctr_preset = (self.ctr_preset & 0xff00) | v
        elif reg == 12:
            self.ivr = v
        elif reg == 13:
            self.opcr = v
        elif reg == 14:
            self.op |= v
        elif reg == 15:
            self.op &= ~v
        self.update_irq()

    # ---------------------------------------------------------------
    def tick(self, seconds):
        """Advance time. Called by the system scheduler."""
        self.a.tick(seconds)
        self.b.tick(seconds)
        if self.ctr_running or self.acr & 0x40:
            src = (self.acr >> 4) & 7
            div = 16 if src in (7, 3) else 1
            clocks = seconds * X1 / div
            preset = self.ctr_preset or 0x10000
            if self.acr & 0x40:          # timer mode: square wave, ready every half period
                self.cycle_acc += clocks
                if self.cycle_acc >= preset:
                    self.cycle_acc %= preset
                    self.ctr_ready = True
            else:                        # counter mode: count down, ready at zero
                n = int(clocks)
                if n >= self.ctr and self.ctr_running:
                    self.ctr_ready = True
                    self.ctr = (self.ctr - n) & 0xffff
                else:
                    self.ctr -= n
        self.update_irq()
