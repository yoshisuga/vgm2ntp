"""Small YM2203 (OPN) FM voice renderer, used to turn FM patches into samples.

Models one FM channel: 4 operators, 8 algorithms, operator-1 feedback,
detune/multiple, and the OPN envelope generator (AR/D1R/D2R/SL/RR, key scaling).
Output is a float array at the chip's native rate (clock / 72), scaled so a
single full-level carrier peaks at 1.0.
"""
import math

import numpy as np

# Register slot offsets for operators S1..S4 (OPN register order is S1, S3, S2, S4).
OP_OFFSETS = (0, 8, 4, 12)

FKTABLE = (0, 0, 0, 0, 0, 0, 0, 1, 2, 3, 3, 3, 3, 3, 3, 3)

DT_TAB = (
    (0,) * 32,
    (0, 0, 0, 0, 1, 1, 1, 1, 1, 1, 1, 1, 2, 2, 2, 2,
     2, 3, 3, 3, 4, 4, 4, 5, 5, 6, 6, 7, 8, 8, 8, 8),
    (1, 1, 1, 1, 2, 2, 2, 2, 2, 3, 3, 3, 4, 4, 4, 5,
     5, 6, 6, 7, 8, 8, 9, 10, 11, 12, 13, 14, 16, 16, 16, 16),
    (2, 2, 2, 2, 2, 3, 3, 3, 4, 4, 4, 5, 5, 6, 6, 7,
     8, 8, 9, 10, 11, 12, 13, 14, 16, 17, 19, 20, 22, 22, 22, 22),
)

EG_INC = (
    (0, 1, 0, 1, 0, 1, 0, 1), (0, 1, 0, 1, 1, 1, 0, 1),
    (0, 1, 1, 1, 0, 1, 1, 1), (0, 1, 1, 1, 1, 1, 1, 1),
    (1, 1, 1, 1, 1, 1, 1, 1), (1, 1, 1, 2, 1, 1, 1, 2),
    (1, 2, 1, 2, 1, 2, 1, 2), (1, 2, 2, 2, 1, 2, 2, 2),
    (2, 2, 2, 2, 2, 2, 2, 2), (2, 2, 2, 4, 2, 2, 2, 4),
    (2, 4, 2, 4, 2, 4, 2, 4), (2, 4, 4, 4, 2, 4, 4, 4),
    (4, 4, 4, 4, 4, 4, 4, 4), (4, 4, 4, 8, 4, 4, 4, 8),
    (4, 8, 4, 8, 4, 8, 4, 8), (4, 8, 8, 8, 4, 8, 8, 8),
    (8, 8, 8, 8, 8, 8, 8, 8),
)


def _rate_params(rate):
    """(shift, inc row) for an effective 0..63 envelope rate."""
    if rate < 48:
        return max(0, 11 - rate // 4), EG_INC[rate & 3]
    if rate >= 60:
        return 0, EG_INC[16]
    return 0, EG_INC[4 + (rate - 48)]


SIN_TAB = [math.sin(2 * math.pi * (i + 0.5) / 1024) for i in range(1024)]
# attenuation (0..1023 + TL*8, 0.09375 dB per step) -> linear amplitude
ATT_TAB = [2.0 ** (-a / 64.0) if a < 1023 else 0.0 for a in range(1024 + 1024)]

ATTACK, DECAY, SUSTAIN, RELEASE = range(4)


class Patch:
    """FM channel patch read from a 256-byte register image, for channel ch (0-2)."""

    kind = 'opn'
    pan = 3
    noise = False
    nfreq = 0

    def __init__(self, regs, ch):
        self.fb = (regs[0xB0 + ch] >> 3) & 7
        self.alg = regs[0xB0 + ch] & 7
        self.ops = []
        for off in OP_OFFSETS:
            r = lambda base: regs[base + off + ch]
            self.ops.append(dict(
                dt=(r(0x30) >> 4) & 7, mul=r(0x30) & 15, tl=r(0x40) & 0x7F,
                ks=r(0x50) >> 6, ar=r(0x50) & 31, d1r=r(0x60) & 31,
                d2r=r(0x70) & 31, sl=r(0x80) >> 4, rr=r(0x80) & 15,
            ))

    def key(self):
        return (self.fb, self.alg, tuple(tuple(sorted(o.items())) for o in self.ops))

    def carriers(self):
        return {0: (3,), 1: (3,), 2: (3,), 3: (3,), 4: (1, 3),
                5: (1, 2, 3), 6: (1, 2, 3), 7: (0, 1, 2, 3)}[self.alg]

    def ratio(self, i):
        return 1.0


def render(patch, fnum, block, n_samples, key_off_at=None, ratios=None, noise_freq=None):
    """Render one note. Returns (samples, settle_index).

    ratios: optional per-operator frequency multipliers (the YM2151's DT2).
    noise_freq: if set, operator 4 is the YM2151 noise generator at this rate setting
    (0-31, (reg 0x0F & 31) ^ 31) instead of a sine.

    settle_index is the sample where the last envelope phase change (end of attack,
    or reaching the sustain level) happened, or where an audible operator was last still
    decaying toward its sustain level; after it only slow sustain decay remains.
    """
    kc = (block << 2) | FKTABLE[int(fnum) >> 7]
    ops = []
    for oi, o in enumerate(patch.ops):
        dt = DT_TAB[o['dt'] & 3][kc]
        if o['dt'] & 4:
            dt = -dt
        base = fnum * (1 << block) / 2.0 * (ratios[oi] if ratios else 1.0) + dt
        step = base * (o['mul'] * 2 if o['mul'] else 1) / 2.0  # 20-bit phase units/sample
        ksr = kc >> (3 - o['ks'])

        def eff(r, mult=2, add=0):
            return 0 if r == 0 else min(63, r * mult + add + ksr)

        ops.append(dict(
            step=step, phase=0.0, tl8=o['tl'] * 8,
            ar=eff(o['ar']), d1r=eff(o['d1r']), d2r=eff(o['d2r']),
            rr=min(63, o['rr'] * 4 + 2 + ksr),
            sl=(31 if o['sl'] == 15 else o['sl']) << 5,
            vol=1023, state=ATTACK,
        ))
    for op in ops:
        if op['ar'] >= 62:
            op['vol'] = 0
            op['state'] = DECAY

    fb_shift = 10 - patch.fb if patch.fb else None
    fb1 = fb2 = 0.0
    alg = patch.alg
    out = np.zeros(n_samples)
    eg_cnt = 0
    last_transition = 0
    sin_tab, att_tab = SIN_TAB, ATT_TAB
    lfsr, ncount, nstate = 1, 0, 0

    for i in range(n_samples):
        if key_off_at is not None and i == key_off_at:
            for op in ops:
                op['state'] = RELEASE
        if i % 3 == 0:
            eg_cnt += 1
            for op in ops:
                st = op['state']
                rate = (op['ar'], op['d1r'], op['d2r'], op['rr'])[st]
                if rate == 0:
                    continue
                shift, row = _rate_params(rate)
                if eg_cnt & ((1 << shift) - 1):
                    continue
                inc = row[(eg_cnt >> shift) & 7]
                v = op['vol']
                if st == ATTACK:
                    v += ((-v - 1) * inc) >> 4
                    if v <= 0:
                        v = 0
                        op['state'] = DECAY
                        last_transition = i
                else:
                    nv = min(1023, v + inc)
                    if st == DECAY:
                        if nv >= op['sl']:
                            op['state'] = SUSTAIN
                            last_transition = i
                        elif nv != v and nv + op['tl8'] < 800:
                            # still audibly decaying toward a distant sustain level: the
                            # timbre is still changing, so the sound has not settled
                            last_transition = i
                    v = nv
                op['vol'] = v

        def calc(op, pm):
            a = op['vol'] + op['tl8']
            if a >= 1023:
                return 0.0
            idx = (int(op['phase'] / 1024.0 + pm)) & 1023
            return sin_tab[idx] * att_tab[a] * 8192.0

        if noise_freq is not None:
            for _ in range(2):        # the noise LFSR steps twice per sample (ymfm)
                lfsr = ((lfsr << 1) | (((lfsr >> 17) ^ (lfsr >> 14) ^ 1) & 1)) & 0x3FFFF
                ncount += 1
                if ncount > noise_freq:
                    ncount = 0
                    nstate = (lfsr >> 17) & 1

        o1, o2, o3, o4 = ops
        if noise_freq is None:
            c4 = lambda pm: calc(o4, pm)
        else:
            # noise output is linear in the envelope (no log transform), 11 bits
            c4 = lambda pm: (1023 - min(1023, o4['vol'] + o4['tl8'])) * 2.0 * (-1 if nstate else 1)
        pm1 = ((fb1 + fb2) / (1 << fb_shift)) if fb_shift else 0.0
        s1 = calc(o1, pm1)
        fb2, fb1 = fb1, s1
        m1 = s1 / 2.0
        if alg == 0:
            s2 = calc(o2, m1); s3 = calc(o3, s2 / 2); y = c4(s3 / 2)
        elif alg == 1:
            s2 = calc(o2, 0); s3 = calc(o3, m1 + s2 / 2); y = c4(s3 / 2)
        elif alg == 2:
            s2 = calc(o2, 0); s3 = calc(o3, s2 / 2); y = c4(m1 + s3 / 2)
        elif alg == 3:
            s2 = calc(o2, m1); s3 = calc(o3, 0); y = c4((s2 + s3) / 2)
        elif alg == 4:
            y = calc(o2, m1); s3 = calc(o3, 0); y += c4(s3 / 2)
        elif alg == 5:
            y = calc(o2, m1) + calc(o3, m1) + c4(m1)
        elif alg == 6:
            y = calc(o2, m1) + calc(o3, 0) + c4(0)
        else:
            y = s1 + calc(o2, 0) + calc(o3, 0) + c4(0)
        out[i] = max(-8192.0, min(8192.0, y)) / 8192.0
        for op in ops:
            op['phase'] = (op['phase'] + op['step']) % (1 << 20)

    return out, last_transition


def note_freq(fnum, block, clock):
    """Pitch in Hz of an OPN F-number/block at the given master clock (prescaler /6)."""
    return fnum * (2 ** (block - 1)) * (clock / 72.0) / (1 << 20)


def fnum_for(freq, clock):
    """Best (fnum, block) for a pitch in Hz."""
    for block in range(8):
        fnum = freq * (1 << 20) / ((clock / 72.0) * 2 ** (block - 1))
        if fnum < 2048:
            return fnum, block
    return 2047, 7
