#!/usr/bin/env python3
"""Turn a picture into LOGO.PIC, the super hi-res screen NTPPlay shows its song list on.

The picture is scaled to fit the top LOGO_LINES lines of a 320x200 screen (stretched 1.2x
across, since 320-mode pixels are taller than wide), centred, and reduced to 16 colours
with dithering. Each band of BAND lines gets its own palette (1, 2, ...), since a scan line
can pick any of the 16 palettes: that keeps far more of the picture's colours than one
palette would. The lines below are left black on palette 0, which holds the text colours
NTPPlay draws with (0 = background, 15 = text).

With --qr TEXT, a QR code for TEXT goes in the lower right corner (QR_LEFT, QR_TOP to the
corner: black modules of 2x2 pixels on white, with a 2-module margin), and the first spare
byte is set to 'Q'. NTPPlay then leaves that corner alone and writes "Converted by
VGM2NTP" above the code. The code is made by qrmatrix.swift (Core Image, so macOS only).

With --scene, the second spare byte is set to 'S': NTPPlay then shows the driving scene
(App.Scene.s) while a song plays. Without it the logo stays at the top of the playing
screen (a song's own NAME.pic still replaces it).

Output: an unpacked $C1/$0000 picture (32000 bytes of pixels, 200 SCBs, 56 spare bytes,
16 palettes of 16 colours) = 32768 bytes.

Usage: mklogo.py image.png LOGO.PIC [--qr TEXT] [--scene]
"""
import os
import subprocess
import sys
from PIL import Image

LOGO_LINES = 80          # must match LOGOH in App.Main.s
WIDTH = 320
PIXEL_ASPECT = 1.2       # a 320-mode pixel is 1.2 times as tall as it is wide
BAND = 10                # lines per palette (LOGO_LINES / BAND palettes, at most 15)

TEXT_PALETTE = [(0, 0, 0)] * 15 + [(15, 15, 15)]   # 4-bit RGB
QR_LEFT, QR_TOP = 254, 134   # must match QRLEFT / QRTOP in App.Main.s
QR_MODULE = 2                # pixels (and lines) per module
QR_MARGIN = 2                # white modules around the code


def qr_modules(text):
    """The QR code for text as a list of rows of 0/1, without Core Image's border."""
    here = os.path.dirname(os.path.abspath(__file__))
    out = subprocess.run(['swift', os.path.join(here, 'qrmatrix.swift'), text, 'M'],
                         check=True, capture_output=True, text=True).stdout.split()
    rows = [r for r in out if '1' in r]
    left = min(r.index('1') for r in rows)
    right = max(r.rindex('1') for r in rows)
    return [[int(c) for c in r[left:right + 1]] for r in rows]


def put_qr(pixels, text):
    mods = qr_modules(text)
    n = len(mods)
    size = (n + 2 * QR_MARGIN) * QR_MODULE
    if QR_LEFT + size > WIDTH or QR_TOP + size > 200:
        sys.exit('QR code of %d modules does not fit the corner (%d pixels)' % (n, size))
    for y in range(size):
        for x in range(size):
            mx, my = x // QR_MODULE - QR_MARGIN, y // QR_MODULE - QR_MARGIN
            dark = 0 <= mx < n and 0 <= my < n and mods[my][mx]
            px, py = QR_LEFT + x, QR_TOP + y
            o = py * 160 + px // 2
            c = 0 if dark else 15
            pixels[o] = (pixels[o] & 0x0F) | (c << 4) if px % 2 == 0 else (pixels[o] & 0xF0) | c
    return n, size


def main(src, dst, qr=None, scene=False):
    img = Image.open(src).convert('RGB')
    w, h = img.size
    scale = min(LOGO_LINES / h, WIDTH / (w * PIXEL_ASPECT))
    nw, nh = max(1, round(w * scale * PIXEL_ASPECT)), max(1, round(h * scale))
    img = img.resize((nw, nh), Image.LANCZOS)
    # snap to the IIgs's 4 bits per channel before choosing the 16 colours
    img = img.point(lambda v: round(v * 15 / 255) * 17)
    canvas = Image.new('RGB', (WIDTH, LOGO_LINES), (0, 0, 0))
    canvas.paste(img, ((WIDTH - nw) // 2, (LOGO_LINES - nh) // 2))
    pixels = bytearray(32000)
    scbs = bytearray(200)
    logo_pals = []
    for b, y0 in enumerate(range(0, LOGO_LINES, BAND)):
        band = canvas.crop((0, y0, WIDTH, min(LOGO_LINES, y0 + BAND)))
        q = band.quantize(colors=16, dither=Image.Dither.FLOYDSTEINBERG)
        pal = q.getpalette()[:48]
        pal += [0] * (48 - len(pal))
        logo_pals.append([tuple(round(pal[3 * i + c] * 15 / 255) for c in range(3)) for i in range(16)])
        idx = q.load()
        for y in range(band.size[1]):
            scbs[y0 + y] = b + 1
            for x in range(0, WIDTH, 2):
                pixels[(y0 + y) * 160 + x // 2] = (idx[x, y] << 4) | idx[x + 1, y]

    def palette(cols):
        out = bytearray()
        for r, g, b in cols:
            v = (r << 8) | (g << 4) | b
            out += bytes([v & 0xFF, v >> 8])
        return out
    pals = palette(TEXT_PALETTE) + b''.join(palette(p) for p in logo_pals)
    pals += bytes(512 - len(pals))
    spare = bytearray(56)
    if qr:
        n, size = put_qr(pixels, qr)
        spare[0] = ord('Q')
        print('QR code %dx%d modules, %d pixels square: %s' % (n, n, size, qr))
    if scene:
        spare[1] = ord('S')
    data = bytes(pixels) + bytes(scbs) + bytes(spare) + pals
    assert len(data) == 32768
    open(dst, 'wb').write(data)
    print('%s: logo %dx%d, %d palettes -> %s' % (src, nw, nh, len(logo_pals), dst))


if __name__ == '__main__':
    a = sys.argv[1:]
    qr = None
    if '--qr' in a:
        i = a.index('--qr')
        if i + 1 >= len(a):
            sys.exit(__doc__)
        qr = a[i + 1]
        del a[i:i + 2]
    scene = '--scene' in a
    if scene:
        a.remove('--scene')
    if len(a) != 2:
        sys.exit(__doc__)
    main(a[0], a[1], qr, scene)
