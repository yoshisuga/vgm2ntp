#!/usr/bin/env python3
"""Draw a still sunset scene with palm silhouettes as a song picture for NTPPlay.

NTPPlay shows SONG.pic (next to SONG.ntp) in place of the driving scene while that song
plays. Only the top SCENE_LINES lines of the picture are used, with palettes 9-15: this
script makes a $C1 picture whose scene lines are a dark-red-to-gold sunset with rows of
palm trees in black on both sides, receding to the horizon, and dark ground.

All of it is drawn here (original art). Usage: mkpalms.py OUT.pic [preview.png]
"""
import math
import random
import sys
from PIL import Image, ImageDraw

SCENE_LINES = 108        # App.Scene.s
WIDTH = 320
PIXEL_ASPECT = 1.2       # 320-mode pixels are taller than wide
SS = 4                   # supersampling for the silhouettes
FIRST_PALETTE = 9        # palettes 9-15
BAND = 16                # lines per palette: ceil(108 / 7)
HORIZON = 0.86           # where the ground starts, as a fraction of the scene height

# sunset gradient: (position 0 = top .. 1 = horizon, RGB 0-255)
SKY = [(0.0, (30, 0, 6)), (0.25, (110, 6, 10)), (0.5, (205, 40, 18)), (0.72, (240, 110, 25)),
       (0.88, (252, 190, 50)), (1.0, (255, 235, 120))]


def sky_colour(f):
    for (fa, ca), (fb, cb) in zip(SKY, SKY[1:]):
        if f <= fb:
            t = (f - fa) / (fb - fa)
            return tuple(round(a + (b - a) * t) for a, b in zip(ca, cb))
    return SKY[-1][1]


def palm(d, base, height, lean, scale, rng):
    """A palm in black: a curved, tapering trunk and drooping fronds (in supersampled units)."""
    bx, by = base
    tx, ty = bx + lean * height, by - height
    steps = 40
    pts = []
    for i in range(steps + 1):
        t = i / steps
        x = bx + lean * height * (t ** 1.6)          # the trunk curves into its lean
        y = by - height * t
        pts.append((x, y))
        r = (5.0 - 2.4 * t) * scale
        d.ellipse((x - r, y - r, x + r, y + r), fill=255)
    tx, ty = pts[-1]
    n = rng.randint(7, 9)
    for k in range(n):
        ang = -math.pi / 2 + (k - (n - 1) / 2) * (2.6 / (n - 1)) + rng.uniform(-0.15, 0.15)
        length = rng.uniform(34, 48) * scale
        droop = rng.uniform(0.9, 1.4)
        prev = (tx, ty)
        for i in range(1, 21):
            t = i / 20
            x = tx + math.cos(ang) * length * t
            y = ty + math.sin(ang) * length * t + droop * length * t * t * 0.9
            w = max(1.0, (3.2 - 2.6 * t) * scale)
            d.line([prev, (x, y)], fill=255, width=int(w * 2))
            # leaflets hanging off the frond
            if i % 2 == 0 and t > 0.15:
                ll = (10 - 6 * t) * scale
                d.line([(x, y), (x + math.cos(ang) * ll * 0.3, y + ll)], fill=255,
                       width=max(1, int(scale * 1.5)))
            prev = (x, y)
    for k in range(3):                               # coconuts
        cx, cy = tx + (k - 1) * 3 * scale, ty + 3 * scale
        r = 2.2 * scale
        d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=255)


def silhouettes():
    """A mask (0-255) of everything black, at the scene's size."""
    w, h = WIDTH * SS, round(SCENE_LINES * PIXEL_ASPECT) * SS
    im = Image.new('L', (w, h), 0)
    d = ImageDraw.Draw(im)
    rng = random.Random(7)
    hz = h * HORIZON
    # ground with a gentle roll, and low bushes along the horizon
    pts = [(0, h)]
    for x in range(0, w + 1, SS * 4):
        pts.append((x, hz + 2 * SS * math.sin(x / (SS * 37.0)) + SS * math.sin(x / (SS * 11.0))))
    pts.append((w, h))
    d.polygon(pts, fill=255)
    for i in range(26):
        x = rng.uniform(0, w)
        r = rng.uniform(2, 5) * SS
        d.ellipse((x - r * 1.6, hz - r, x + r * 1.6, hz + r), fill=255)
    # two rows of palms receding toward the middle: near ones big at the edges
    for side in (-1, 1):
        for i in range(7):
            t = i / 6                                  # 0 near .. 1 far
            scale = SS * (1.0 - 0.72 * t)
            x = w / 2 + side * w * (0.47 - 0.33 * t) + rng.uniform(-4, 4) * SS
            height = (h * 0.95) * (1.0 - 0.7 * t)
            lean = -side * rng.uniform(0.12, 0.3)      # lean in toward the road
            palm(d, (x, hz + 6 * SS * (1 - t)), height, lean, scale, rng)
    return im.resize((WIDTH, SCENE_LINES), Image.LANCZOS)


def main(out, preview=None):
    mask = silhouettes()
    img = Image.new('RGB', (WIDTH, SCENE_LINES))
    px = img.load()
    m = mask.load()
    for y in range(SCENE_LINES):
        c = sky_colour(min(1.0, y / (SCENE_LINES * HORIZON)))
        for x in range(WIDTH):
            a = m[x, y] / 255.0
            px[x, y] = tuple(round(v * (1 - a)) for v in c)
    img = img.point(lambda v: round(v * 15 / 255) * 17)

    pixels = bytearray(32000)
    scbs = bytearray(200)
    pals = bytearray(512)
    for b, y0 in enumerate(range(0, SCENE_LINES, BAND)):
        band = img.crop((0, y0, WIDTH, min(SCENE_LINES, y0 + BAND)))
        q = band.quantize(colors=16, dither=Image.Dither.FLOYDSTEINBERG)
        pal = q.getpalette()[:48]
        pal += [0] * (48 - len(pal))
        p = FIRST_PALETTE + b
        for i in range(16):
            r, g, bl = (round(pal[3 * i + c] * 15 / 255) for c in range(3))
            v = (r << 8) | (g << 4) | bl
            pals[p * 32 + 2 * i] = v & 0xFF
            pals[p * 32 + 2 * i + 1] = v >> 8
        idx = q.load()
        for y in range(band.size[1]):
            scbs[y0 + y] = p
            for x in range(0, WIDTH, 2):
                pixels[(y0 + y) * 160 + x // 2] = (idx[x, y] << 4) | idx[x + 1, y]
    assert FIRST_PALETTE + b <= 15
    open(out, 'wb').write(bytes(pixels) + bytes(scbs) + bytes(56) + bytes(pals))
    if preview:
        img.resize((WIDTH * 3, round(SCENE_LINES * 3 * PIXEL_ASPECT)), Image.NEAREST).save(preview)
    print('%s: sunset palms, %d palettes' % (out, b + 1))


if __name__ == '__main__':
    if len(sys.argv) not in (2, 3):
        sys.exit(__doc__)
    main(*sys.argv[1:])
