"""The screen: 640 x 400 pixels with 16 colours from the HD63484 memory."""
import struct
import zlib

WIDTH, HEIGHT = 640, 400
# The firmware sets the start of the three split screens 4 words (16 pixels) before the
# first line, the start of the window not: the chip shows these words outside the picture.
LEAD = 4
# Colours after photos of a real screen; bit 0 = red (looks orange), 1 = green,
# 2 = blue, 3 = lighter (assumed).
PALETTE = [(0, 0, 0), (255, 128, 0), (0, 230, 0), (255, 230, 0),
           (0, 32, 255), (230, 0, 230), (0, 230, 230), (255, 255, 255)]
PALETTE += [tuple(min(255, c + 96) for c in rgb) for rgb in PALETTE]


def _row(vram, start, words):
    """One raster line as pixel values, four per word."""
    out = bytearray(4 * words)
    for i in range(words):
        v = vram[(start + i) & 0xfffff]
        if v:
            o = 4 * i
            out[o], out[o + 1], out[o + 2], out[o + 3] = v & 15, v >> 4 & 15, v >> 8 & 15, v >> 12
    return out


def compose(system):
    """Pixel values (one byte each) of the visible screen."""
    g = system.nge.graphics
    r = lambda n: g.reg.get(n, 0)
    pixels = bytearray(WIDTH * HEIGHT)
    display = r(6)
    if not r(4) & 0x4000 or r(2) >> 8 & 7 != 2:
        return pixels
    y = 0
    for bank, on, visible, lines in ((0, display & 0x2000, display & 0x1000, 0x8c),
                                     (1, True, display & 0x4000, 0x8a),
                                     (2, display & 0x800, display & 0x400, 0x8e)):
        if not on:
            continue
        n = min(HEIGHT - y, r(lines) & 0xfff)
        if visible:
            start, pitch = g.plane(bank)
            start += LEAD
            for i in range(n):
                pixels[(y + i) * WIDTH:(y + i + 1) * WIDTH] = _row(g.vram, start + i * pitch, WIDTH // 4)
        y += max(0, n)
    if display & 0x300 == 0x300:                 # window on top
        start, pitch = g.plane(3)
        x0 = max(0, ((r(0x92) >> 8) - (r(0x84) >> 8)) * 8)
        x1 = min(WIDTH, x0 + ((r(0x92) & 255) + 1) * 8)
        y0 = max(0, r(0x94) - (r(0x88) >> 8))
        for i in range(max(0, min(HEIGHT - y0, r(0x96) & 0xfff))):
            pixels[(y0 + i) * WIDTH + x0:(y0 + i) * WIDTH + x1] = _row(g.vram, start + i * pitch, (x1 - x0) // 4)
    return pixels


def png(pixels, palette=PALETTE, width=WIDTH):
    """PNG file (bytes) with one palette index per pixel."""
    def chunk(kind, data):
        return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data))
    height = len(pixels) // width
    raw = b''.join(b'\0' + bytes(pixels[y * width:(y + 1) * width]) for y in range(height))
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', width, height, 8, 3, 0, 0, 0))
            + chunk(b'PLTE', bytes(c for rgb in palette for c in rgb))
            + chunk(b'IDAT', zlib.compress(raw, 6)) + chunk(b'IEND', b''))


def save(system, path):
    with open(path, 'wb') as f:
        f.write(png(compose(system)))
