"""HD63484 ACRTC (graphics controller): the commands the NGE firmware uses.

Written from the behaviour described in the Hitachi HD63484 user's manual.
4 bits per pixel only. Circles and arcs are rounded points of the exact curve;
the pixels of the real chip may differ by one. The detect/stop behaviour of the
area check is not modelled. Unsupported commands raise Unsupported.
"""
import math
from array import array

WORDS = 0x100000                     # 1 M words of display memory
MAX_AREA = 1 << 20


class Unsupported(Exception):
    pass


def s16(v):
    return ((v + 0x8000) & 0xffff) - 0x8000


def steps(d):
    """(number of points, direction) for a signed extent."""
    return abs(d) + 1, 1 if d >= 0 else -1


class HD63484:
    def __init__(self):
        self.vram = array('H', bytes(2 * WORDS))
        self.address = 0                               # register pointer, 0 = FIFO
        self.reg = {0xec: 0, 0xee: 0}
        self.pr = [0] * 14                             # drawing parameter registers
        self.pr[4] = 0xffff
        self.pattern = [0] * 16
        self.origin = None
        self.pos = (0, 0)
        self.rwp = 0                                   # read/write pointer and its display bank
        self.rwp_bank = 0
        self.rwp_banks = [0] * 4
        self.pending, self.readq = [], []
        self.expansion = lambda: (False, 0, 0, 0)      # board: (on, bit plane, foreground, background)
        # opcode mask, value -> (parameters or function of the pending words, handler)
        self.commands = (
            (0xffff, 0x0400, 2, self._org), (0xffe0, 0x0800, 1, self._wpr), (0xffe0, 0x0c00, 0, self._rpr),
            (0xfff0, 0x1800, self._count_wptn, self._wptn), (0xfff0, 0x1c00, 1, self._rptn),
            (0xffff, 0x4400, 0, self._rd), (0xffff, 0x4800, 1, self._wt),
            (0xffff, 0x5800, 3, self._clr), (0xfffc, 0x5c00, 3, self._sclr), (0xffff, 0x6000, 4, self._cpy),
            (0xffff, 0x8000, 2, self._amove), (0xffff, 0x8400, 2, self._rmove), (0xff00, 0x8800, 2, self._aline),
            (0xfe00, 0x8c00, 2, self._lines), (0xfe00, 0x9000, 2, self._lines), (0xfe00, 0x9400, 2, self._lines),
            (0xfe00, 0x9800, self._count_points, self._lines), (0xfe00, 0x9c00, self._count_points, self._lines),
            (0xfe00, 0xa000, self._count_points, self._lines), (0xfe00, 0xa400, self._count_points, self._lines),
            (0xfe00, 0xa800, 1, self._curve), (0xfe00, 0xac00, 3, self._curve),
            (0xfe00, 0xb000, 4, self._curve), (0xfe00, 0xb400, 4, self._curve),
            (0xfe00, 0xb800, 6, self._curve), (0xfe00, 0xbc00, 6, self._curve),
            (0xfe00, 0xc000, 2, self._fill), (0xff00, 0xc400, 2, self._fill), (0xfe00, 0xc800, 0, self._paint),
            (0xff00, 0xcc00, 0, self._dot_command), (0xf000, 0xd000, 1, self._ptn), (0xe000, 0xe000, 4, self._gcpy),
        )

    # -- bus (RS = 0: status/address, RS = 1: data) --
    def read(self, rs):
        if not rs:
            return (0x03 | (0 if self.pending else 0x20) | (4 if self.readq else 0)
                    | (8 if len(self.readq) >= 8 else 0))
        if not self.address:
            if not self.readq:
                raise Unsupported('read from the empty FIFO')
            return self.readq.pop(0)
        v = self.reg.get(self.address)
        if v is None:
            raise Unsupported(f'read of register {self.address:02x} before it was written')
        self._next()
        return v

    def write(self, rs, v):
        if not rs:
            self.address = v & 255
        elif self.address:
            self.reg[self.address] = v
            if self.address == 2 and v & 0x8000:       # abort
                self.pending, self.readq = [], []
                self.reg[2] = v & 0x7fff
            self._next()
        else:
            self.pending.append(v)
            op = self.pending[0]
            for mask, value, n, handler in self.commands:
                if op & mask == value:
                    break
            else:
                self.pending = []
                raise Unsupported(f'command {op:04x}')
            n = n if type(n) is int else n()
            if n is not None and len(self.pending) > n:
                p, self.pending = self.pending[1:], []
                handler(op, p)

    def _next(self):
        if self.address & 0x80:
            self.address = (self.address + 2) & 255

    def _count_wptn(self):
        if len(self.pending) == 1:
            return None
        if self.pending[1] > 16:
            raise Unsupported('WPTN beyond the pattern RAM')
        return 1 + self.pending[1]

    def _count_points(self):
        return None if len(self.pending) == 1 else 1 + 2 * self.pending[1]

    # -- registers and pointers --
    def _org(self, op, p):
        self.origin, self.pos = p, (0, 0)

    def _wpr(self, op, p):
        i = op & 31
        if i < 12:
            self.pr[i] = p[0]
        elif i == 12:
            self.rwp_banks[self.rwp_bank] = self.rwp
            self.rwp_bank = p[0] >> 14
            self.rwp = self.rwp_banks[self.rwp_bank] & 0xfff | (p[0] & 255) << 12
        elif i == 13:
            self.rwp = self.rwp & 0xff000 | p[0] >> 4

    def _rpr(self, op, p):
        i = op & 31
        if len(self.readq) >= 8:
            raise Unsupported('RPR with a full FIFO')
        if i < 12:
            v = self.pr[i] & (0xf0f0 if i == 6 else 0xffff)
        elif i == 12:
            v = self.rwp_bank << 14 | self.rwp >> 12
        elif i == 13:
            v = (self.rwp & 0xfff) << 4
        elif i in (16, 17):
            v = (self.origin or (0, 0))[i - 16]
        elif i in (18, 19):
            v = self.pos[i - 18] & 0xffff
        else:
            raise Unsupported(f'RPR {i}')
        self.readq.append(v)

    def _wptn(self, op, p):
        for i, v in enumerate(p[1:]):
            self.pattern[(op & 15) + i & 15] = v

    def _rptn(self, op, p):
        self.readq += [self.pattern[(op & 15) + i & 15] for i in range(p[0])]

    def _amove(self, op, p):
        self.pos = s16(p[0]), s16(p[1])

    def _rmove(self, op, p):
        self.pos = s16(self.pos[0] + p[0]), s16(self.pos[1] + p[1])

    # -- word commands at the read/write pointer --
    def _rd(self, op, p):
        self.readq.append(self.vram[self.rwp])
        self.rwp = (self.rwp + 1) % WORDS

    def _wt(self, op, p):
        self.vram[self.rwp] = p[0]
        self.rwp = (self.rwp + 1) % WORDS

    def _block(self, x, y):
        w = self.reg.get(0xc2 + 8 * self.rwp_bank, 0) & 0xfff
        (nx, sx), (ny, sy) = steps(s16(x)), steps(s16(y))
        if not w or nx * ny > MAX_AREA:
            raise Unsupported('block geometry')
        return w, nx, sx, ny, sy

    def _clr(self, op, p):
        self._sclr(op, p, mask=0xffff)

    def _sclr(self, op, p, mask=None):
        value, vram = p[0], self.vram
        mask = self.pr[4] if mask is None else mask
        w, nx, sx, ny, sy = self._block(p[1], p[2])
        for j in range(ny):
            for i in range(nx):
                a = (self.rwp + i * sx - j * sy * w) % WORDS
                old = vram[a]
                v = (value, old | value, old & value, old ^ value)[op & 3]
                vram[a] = old & ~mask | v & mask
        self.rwp = (self.rwp - ny * sy * w) % WORDS

    def _cpy(self, op, p):
        w, nx, sx, ny, sy = self._block(p[2], p[3])
        src, vram = (p[0] & 255) << 12 | p[1] >> 4, self.vram
        on, bit, fg, bg = self.expansion()
        for j in range(ny):
            for i in range(nx):
                v = vram[(src + i * sx - j * sy * w) % WORDS]
                if on:                       # the board turns one bit plane into two colours
                    v = sum((fg if v >> 4 * k + bit & 1 else bg) << 4 * k for k in range(4))
                vram[(self.rwp + i - j * w) % WORDS] = v
        self.rwp = (self.rwp - ny * w) % WORDS

    # -- pixels --
    def location(self, x, y):
        """(word address, bit position) of the pixel x, y."""
        if self.origin is None:
            raise Unsupported('drawing without ORG')
        a, b = self.origin
        pitch = self.reg.get(0xc2 + (a >> 14) * 8, 0) & 0xfff
        if self.reg.get(2, 0) >> 8 & 7 != 2 or not pitch:
            raise Unsupported('only 4 bits per pixel')
        x += (b & 15) // 4
        return ((a & 255) << 12) + (b >> 4) - y * pitch + x // 4 & 0xfffff, 4 * (x % 4)

    def dot(self, x, y, px, py, op):
        """One pixel; px, py = position in the pattern."""
        pr = self.pr
        area = op >> 5 & 7
        if area:
            inside = s16(pr[8]) <= x <= s16(pr[10]) and s16(pr[9]) <= y <= s16(pr[11])
            if inside != (area < 4):
                return
        sx, sy = pr[6] >> 4 & 15, pr[6] >> 12
        ex, ey = pr[7] >> 4 & 15, pr[7] >> 12
        if ex < sx or ey < sy:
            raise Unsupported('reversed pattern')
        row = self.pattern[sy + py // ((pr[7] >> 8 & 15) + 1) % (ey - sy + 1)]
        bit = row >> sx + px // ((pr[7] & 15) + 1) % (ex - sx + 1) & 1
        colour_mode = op >> 3 & 3
        if colour_mode == 3:
            raise Unsupported('indirect colour')
        if colour_mode == 1 and not bit or colour_mode == 2 and bit:
            return
        a, b = self.location(x, y)
        v = self.vram[a]
        old, colour, mode = v >> b & 15, pr[bit] >> 4 * (x % 4) & 15, op & 7
        if mode == 1:
            colour |= old
        elif mode == 2:
            colour &= old
        elif mode == 3:
            colour ^= old
        elif (mode == 4 and old != pr[2] >> b & 15 or mode == 5 and old == pr[2] >> b & 15
              or mode == 6 and old >= pr[0] >> b & 15 or mode == 7 and old <= pr[1] >> b & 15):
            return
        self.vram[a] = v & ~(15 << b) | colour << b

    def _dot_command(self, op, p):
        self.dot(*self.pos, 0, 0, op & 255)

    def line(self, a, b, op):
        (x, y), (u, v) = a, b
        dx, dy = abs(u - x), -abs(v - y)
        sx, sy = 1 if x < u else -1, 1 if y < v else -1
        err, i = dx + dy, 0
        while (x, y) != (u, v):
            self.dot(x, y, i, 0, op)
            e = 2 * err
            if e >= dy:
                err += dy
                x += sx
            if e <= dx:
                err += dx
                y += sy
            i += 1

    def _aline(self, op, p):
        end = s16(p[0]), s16(p[1])
        self.line(self.pos, end, op & 255)
        self.pos = end

    def _lines(self, op, p):
        """RLINE, ARCT/RRCT, APLL/RPLL, APLG/RPLG. Bit 8: rectangle clockwise."""
        kind, (px, py) = op & 0xfc00, self.pos
        p = [s16(v) for v in p]
        if kind in (0x8c00, 0x9000, 0x9400):
            points = [tuple(p)]
        else:
            points = list(zip(p[1::2], p[2::2]))
        if kind in (0x8c00, 0x9400):                   # relative to the pointer
            points = [(px + x, py + y) for x, y in points]
        elif kind in (0x9c00, 0xa400):                 # each relative to the one before
            x, y = px, py
            for i, (dx, dy) in enumerate(points):
                x, y = x + dx, y + dy
                points[i] = x, y
        if kind in (0x9000, 0x9400):
            x, y = points[0]
            points = [(px, y), (x, y), (x, py), (px, py)] if op & 0x100 else [(x, py), (x, y), (px, y), (px, py)]
        elif kind in (0xa000, 0xa400):
            points.append((px, py))
        for b in points:
            self.line(self.pos, b, op & 255)
            self.pos = b

    def _curve(self, op, p):
        """CRCL, ELPS, AARC/RARC, AEARC/REARC. Bit 8: clockwise."""
        kind, (px, py) = op & 0xfc00, self.pos
        p = [s16(v) for v in p]
        ratio, start, end, last = 1.0, 0.0, 2 * math.pi, self.pos
        if kind in (0xac00, 0xb800, 0xbc00) and p[0] and p[1] / p[0] > 0:
            ratio = math.sqrt(p[1] / p[0])
        if kind == 0xa800:
            cx, cy, r = px, py, p[0]
        elif kind == 0xac00:
            cx, cy, r = px, py, abs(p[2])
        else:                                          # centre and end point
            p = p[-4:]
            if kind in (0xb400, 0xbc00):
                p = [px + p[0], py + p[1], px + p[2], py + p[3]]
            cx, cy, *last = p
            last = tuple(last)
            r = math.hypot(px - cx, (py - cy) / ratio)
            start = math.atan2((py - cy) / ratio, px - cx)
            end = math.atan2((last[1] - cy) / ratio, last[0] - cx)
            end = start + ((start - end if op & 0x100 else end - start) % (2 * math.pi) or 2 * math.pi)
        if r * max(1, ratio) > 4096:
            raise Unsupported('figure too large')
        n = max(1, int((end - start) * r * max(1, ratio) * 1.5))
        sign, seen = -1 if op & 0x100 else 1, None
        for i in range(n + 1):
            w = start + sign * (end - start) * i / n
            q = round(cx + r * math.cos(w)), round(cy + r * ratio * math.sin(w))
            if q != seen:
                self.dot(*q, i, 0, op & 255)
                seen = q
        self.pos = last

    def _fill(self, op, p):
        """AFRCT (absolute end point) and RFRCT (relative)."""
        px, py = self.pos
        dx, dy = s16(p[0]), s16(p[1])
        if op & 0xfc00 == 0xc000:
            dx, dy = s16(dx - px), s16(dy - py)
        (nx, sx), (ny, sy) = steps(dx), steps(dy)
        if nx * ny > MAX_AREA:
            raise Unsupported('RFRCT geometry')
        for j in range(ny):
            for i in range(nx):
                self.dot(px + i * sx, py + j * sy, i * sx, j * sy, op & 255)
        self.pos = px, py + ny * sy

    def _paint(self, op, p):
        """Fills up to the edge colour (PR3); bit 8: only what has that colour."""
        start = self.pos
        todo, seen = [start], {start}
        while todo:
            x, y = todo.pop()
            a, b = self.location(x, y)
            if ((self.vram[a] ^ self.pr[3]) >> b & 15 == 0) != bool(op & 0x100):
                continue
            if len(seen) > MAX_AREA:
                raise Unsupported('PAINT without an edge')
            self.dot(x, y, x & 15, y & 15, op & 255)
            for q in ((x + 1, y), (x - 1, y), (x, y + 1), (x, y - 1)):
                if q not in seen and abs(q[0]) < 4096 and abs(q[1]) < 4096:
                    seen.add(q)
                    todo.append(q)

    def _ptn(self, op, p):
        direction = op >> 8 & 15
        if direction not in (0, 4):
            raise Unsupported(f'PTN direction {direction}')
        sign, (x, y) = 1 if direction == 0 else -1, self.pos
        ny = (p[0] >> 8) + 1
        for j in range(ny):
            for i in range((p[0] & 255) + 1):
                self.dot(x + sign * i, y + sign * j, i, j, op & 255)
        self.pos = x, y + sign * ny

    def _gcpy(self, op, p):
        """AGCPY/RGCPY: copies pixels to the pointer."""
        if op & 0x0f00:
            raise Unsupported(f'GCPY mode {op:04x}')
        xs, ys, dx, dy = (s16(v) for v in p)
        px, py = self.pos
        if op & 0x1000:
            xs, ys = px + xs, py + ys
        (nx, sx), (ny, sy) = steps(dx), steps(dy)
        if nx * ny > MAX_AREA:
            raise Unsupported('GCPY geometry')
        vram, mode, source = self.vram, op & 7, []
        for j in range(ny):
            for i in range(nx):
                a, b = self.location(xs + i * sx, ys + j * sy)
                source.append(vram[a] >> b & 15)
        source = iter(source)
        for j in range(ny):
            for i in range(nx):
                a, b = self.location(px + i * sx, py + j * sy)
                v, c = vram[a], next(source)
                old = v >> b & 15
                c = (c, c | old, c & old, c ^ old)[mode] if mode < 4 else c
                vram[a] = v & ~(15 << b) | c << b

    # -- display --
    def plane(self, bank):
        """(start address, words per line) of display plane 0..3."""
        r = 0xc2 + 8 * bank
        pitch, high, low = (self.reg.get(r + i, 0) for i in (0, 2, 4))
        return (high & 15) << 16 | low, 0 if pitch & 0x8000 else pitch & 0xfff
