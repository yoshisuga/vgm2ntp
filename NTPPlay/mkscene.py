#!/usr/bin/env python3
"""Generate App.Scene.s: the driving scene NTPPlay shows while a song plays.

The top SCENE_LINES lines of the super hi-res screen get a sunset sky with hills (palette 9)
and a pseudo-3D road. The road is drawn once with three colours (1 grass, 2 road, 3 rumble
strip) and moves by palette cycling: each road line belongs to one of 4 depth bands, and
band b's lines use palette 10 + b (RoadSCB). Rotating which bands are light and which dark
(RoadPals: palettes 10-13 for each of 4 steps) makes the stripes rush toward the viewer.
RoadPals holds that set once per light level (LIGHTS), and RoadLight gives the level for
each sky step, so the ground darkens with the sky. The car keeps its colours.
Colours 4-15 are the same in all four palettes and belong to the car, a masked sprite
drawn over the stored scene, so moving it needs no other buffer.

All the art here is original. Run: python3 mkscene.py > App.Scene.s
"""

SCENE_LINES = 108
SKY_LINES = 36
ROAD_LINES = SCENE_LINES - SKY_LINES
DEPTH_K = 800.0          # band = int(DEPTH_K / (line + 8)) & 3 (bigger: longer stripes)

# road palettes (10-13): 0 black, 1 grass, 2 road, 3 rumble strip, 4-15 the car
GRASS = ((1, 11, 2), (0, 8, 1))
ROAD = ((8, 8, 9), (6, 6, 7))
RUMBLE = ((14, 14, 14), (13, 1, 1))

# sky palette (9): 1-9 gradient top to horizon, 10 sun (or moon), 11-12 hills, 13-15 stars
# in the top three gradient bands. The time of day turns: SkyPals holds SKY_STEPS palettes,
# blended between these key times, and NTPPlay moves to the next every SKY_FRAMES frames.
# Each key time: (9 gradient colours top to horizon, sun, (far hills, near hills), stars)
TIMES = [
    ('day', [(2, 5, 12), (3, 6, 13), (4, 7, 13), (5, 8, 14), (6, 9, 14), (7, 10, 15),
             (8, 11, 15), (9, 12, 15), (11, 13, 15)], (15, 15, 12), ((5, 8, 10), (3, 6, 7)), None),
    ('afternoon', [(2, 4, 11), (3, 5, 12), (4, 6, 12), (5, 7, 12), (7, 8, 12), (9, 9, 12),
                   (11, 10, 11), (13, 11, 10), (15, 12, 9)], (15, 14, 8), ((6, 5, 8), (4, 3, 6)), None),
    ('sunset', [(1, 0, 5), (2, 0, 6), (4, 0, 7), (6, 1, 7), (9, 2, 7), (12, 3, 6), (14, 5, 5),
                (15, 8, 4), (15, 11, 5)], (15, 14, 6), ((4, 1, 6), (2, 0, 4)), None),
    ('dusk', [(0, 0, 2), (1, 0, 3), (1, 0, 4), (2, 0, 5), (3, 1, 5), (5, 1, 5), (7, 2, 5),
              (9, 3, 5), (11, 4, 5)], (14, 7, 3), ((2, 0, 3), (1, 0, 2)), (6, 6, 8)),
    ('night', [(0, 0, 1), (0, 0, 1), (0, 0, 2), (0, 1, 2), (0, 1, 3), (1, 1, 3), (1, 2, 4),
               (1, 2, 4), (2, 3, 5)], (12, 12, 11), ((1, 1, 3), (0, 0, 1)), (15, 15, 15)),
    ('dawn', [(1, 1, 5), (2, 2, 6), (3, 3, 7), (5, 4, 8), (7, 5, 8), (10, 6, 8), (12, 8, 8),
              (14, 10, 8), (15, 12, 9)], (15, 13, 9), ((4, 3, 6), (2, 2, 4)), (4, 4, 7)),
]
STEPS_BETWEEN = 16       # palettes from one key time to the next
LIGHTS = (1.0, 0.85, 0.7, 0.55, 0.42, 0.3)                # road light levels
TIME_LIGHT = {'day': 1.0, 'afternoon': 0.9, 'sunset': 0.72, 'dusk': 0.5, 'night': 0.3,
              'dawn': 0.6}
SKY_STEPS = STEPS_BETWEEN * len(TIMES)

# the car: a wide 80s sports car from behind, left half (mirrored for the right)
CAR_COLOURS = {          # letter: (palette index, 4-bit RGB); '.' is clear
    'K': (0, None),          # black
    'R': (4, (13, 1, 1)),    # body red
    'H': (5, (15, 6, 6)),    # highlight
    'D': (6, (8, 0, 0)),     # shade
    'M': (7, (5, 0, 1)),     # deep shade
    'A': (8, (15, 9, 1)),    # amber light
    'L': (9, (15, 2, 2)),    # tail light
    'G': (10, (9, 9, 9)),    # plate edge, exhaust
    'W': (11, (14, 14, 14)), # plate
    'S': (12, (4, 4, 4)),    # tyre
    'T': (13, (11, 10, 8)),  # glass reflection
    'B': (14, (2, 2, 4)),    # glass
}
CAR_HALF = [
    "...............KKKKKKKKKKKKK",
    "..............KRHHHHHHHHHHHH",
    ".............KRDBBBBBBBBBBBB",
    ".............KRDBTTTBBBBBBBB",
    "KKKK.........KRDBBBBBBBBBBBB",
    "KRRDK.......KRRDDDDDDDDDDDDD",
    ".KDDKK....KKRRRRRRRRRRRRRRRR",
    "...KKKKKKKRHHHHHHHHHHHHHHHHH",
    "..KRRRRRRRRRRRRRRRRRRRRRRRRR",
    ".KRDDDDDDDDDDDDDDDDDDDDDDDDD",
    ".KKKKKKKKKKKKKKKKKKKKKKKKKKK",
    ".KAAAALLLLLLKKKKKKKKKKKKKKKK",
    ".KAAAALLLLLLKKKKKKKKKKKKKKKK",
    ".KKKKKKKKKKKKKKKKKKKKKKKKKKK",
    ".KRRRRRRRRRRRRRRRRRRRRRRRRRR",
    ".KDRRRRRRRRRRRRRRRRRKGGGGGGG",
    ".KDRRRRRRRRRRRRRRRRRKGWWWWWW",
    ".KDDDDDDDDDDDDDDDDDDKGGGGGGG",
    ".KMMMMMMMMMMMMMMMMMMMMMMMMMM",
    "..KKKKKKKKKKKKKKKKKKKKKKKKKK",
    "..KSSSSSSSKKKKKKKGGKKKKKKKKK",
    "..KSGSGSGSKKKKKKKKKKKKKKKKKK",
    "..KSSSSSSSK.................",
    "...KKKKKKK..................",
]
CAR_TOP = SCENE_LINES - len(CAR_HALF) - 2


def rgb(c):
    r, g, b = c
    return (r << 8) | (g << 4) | b


def road_band(i):
    return int(DEPTH_K / (i + 8)) & 3


def road_line(i):
    """Colour indices for road line i (0 = horizon) across 320 pixels."""
    half = 4 + i * 2.1
    rumble = max(1.0, half / 10)
    out = []
    for x in range(320):
        d = abs(x + 0.5 - 160)
        if d < half - rumble:
            out.append(2)
        elif d < half:
            out.append(3)
        else:
            out.append(1)
    return out


def sky_line(y):
    import math
    g = min(8, y * 9 // SKY_LINES)
    out = []
    for x in range(320):
        c = 1 + g
        # sun: a disc sitting on the horizon, a little right of centre
        if (x - 200) ** 2 + ((y - SKY_LINES) * 1.2) ** 2 < 22 ** 2 and y < SKY_LINES:
            c = 10
        far = SKY_LINES - 9 + 4 * math.sin(x / 23.0) + 2 * math.sin(x / 9.0 + 1)
        near = SKY_LINES - 5 + 3 * math.sin(x / 31.0 + 2) + 1.5 * math.sin(x / 7.0)
        if y >= near:
            c = 12
        elif y >= far:
            c = 11
        elif g < 3 and ((x * 7919 + y * 104729) % 1009) < 9:
            c = 13 + g           # a star: the sky's own colour by day
        out.append(c)
    return out


def sky_palettes():
    """SKY_STEPS palettes for palette 9, going round the day."""
    def key(t):
        grad, sun, hills, stars = t
        stars = [stars or grad[i] for i in range(3)]
        return [(0, 0, 0)] + list(grad) + [sun] + list(hills) + stars
    keys = [key(t[1:]) for t in TIMES]
    pals = []
    for k in range(len(keys)):
        a, b = keys[k], keys[(k + 1) % len(keys)]
        for i in range(STEPS_BETWEEN):
            f = i / STEPS_BETWEEN
            pals.append([rgb(tuple(round(ca + (cb - ca) * f) for ca, cb in zip(pa, pb)))
                         for pa, pb in zip(a, b)])
    return pals


def pack(line):
    return bytes((line[x] << 4) | line[x + 1] for x in range(0, 320, 2))


def hexlines(label, data, per=32):
    out = [label]
    for i in range(0, len(data), per):
        out.append('            hex   ' + data[i:i + per].hex().upper())
    return out


def main():
    scene = b''.join(pack(sky_line(y)) for y in range(SKY_LINES))
    scene += b''.join(pack(road_line(i)) for i in range(ROAD_LINES))
    assert len(scene) == SCENE_LINES * 160

    sky_pals = sky_palettes()
    car_pal = {i: rgb(c) for i, c in CAR_COLOURS.values() if c}
    dim = lambda c, f: rgb(tuple(round(v * f) for v in c))
    road_pals = []         # for each light level, each step: palettes 10-13, one per band
    for f in LIGHTS:
        for t in range(4):
            for b in range(4):
                pal = [0] * 16
                light = ((b + t) & 3) < 2
                pal[1] = dim(GRASS[0 if light else 1], f)
                pal[2] = dim(ROAD[0 if light else 1], f)
                pal[3] = dim(RUMBLE[0 if light else 1], f)
                for k, c in car_pal.items():
                    pal[k] = c
                road_pals.append(pal)
    road_light = bytearray()       # light level for each sky step
    names = [t[0] for t in TIMES]
    for k in range(len(names)):
        a, b = TIME_LIGHT[names[k]], TIME_LIGHT[names[(k + 1) % len(names)]]
        for i in range(STEPS_BETWEEN):
            f = a + (b - a) * i / STEPS_BETWEEN
            road_light.append(min(range(len(LIGHTS)), key=lambda j: abs(LIGHTS[j] - f)))
    road_scb = bytes(10 + road_band(i) for i in range(ROAD_LINES))

    rows = [h + h[::-1] for h in CAR_HALF]
    w = len(rows[0])
    assert w % 2 == 0 and all(len(r) == w for r in rows)
    spr, mask = bytearray(), bytearray()
    for r in rows:
        for x in range(0, w, 2):
            b = m = 0
            for k, ch in enumerate(r[x:x + 2]):
                shift = 4 if k == 0 else 0
                c = None if ch == '.' else CAR_COLOURS[ch][0]
                if c is None:
                    m |= 0xF << shift
                else:
                    b |= c << shift
            spr.append(b)
            mask.append(m)

    words = lambda ws: bytes(sum(([v & 0xFF, v >> 8] for v in ws), []))
    out = ['; App.Scene.s - generated by mkscene.py: do not edit', '',
           'SCENE_LINES equ   %d' % SCENE_LINES,
           'SKY_LINES   equ   %d' % SKY_LINES,
           'SKY_STEPS   equ   %d                   ; sky palettes round the day' % SKY_STEPS,
           'CAR_TOP     equ   %d' % CAR_TOP,
           'CAR_H       equ   %d' % len(rows),
           'CAR_W       equ   %d                   ; bytes (2 pixels each)' % (w // 2), '']
    out += hexlines('SkyPals', b''.join(words(p) for p in sky_pals))
    out += hexlines('RoadPals', b''.join(words(p) for p in road_pals))
    out += hexlines('RoadSCB', road_scb, 24)
    out += hexlines('RoadLight', bytes(road_light) + b'\0', 24)
    out += hexlines('CarSpr', bytes(spr), w // 2)
    out += hexlines('CarMask', bytes(mask), w // 2)
    out += hexlines('SceneData', scene)
    print('\n'.join(out))


if __name__ == '__main__':
    main()
