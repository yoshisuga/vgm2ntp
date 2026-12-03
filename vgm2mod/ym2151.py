"""YM2151 (OPM) support: reads OPM patches and pitches into the form ym2203.render uses.

The OPM's operators, envelopes, algorithms and feedback work like the OPN's, so the
YM2203 renderer is reused. The differences handled here:
  - register layout (8 channels, operator slots M1/M2/C1/C2 at +0/+8/+16/+24)
  - pitch from key code (KC) and key fraction (KF) instead of F-number/block
  - DT2 coarse detune, which multiplies an operator's frequency by about
    1, 1.41, 1.57 or 1.73 (0, 600, 781, 950 cents)
  - channel 7's last operator can be a noise generator (register 0x0F)
  - the chip runs at clock / 64 instead of the YM2203's clock / 72
"""
import math

# Register offsets of operators S1..S4 (OP1..OP4). OPM register order is M1, M2, C1, C2,
# and the algorithms number them M1=S1, C1=S2, M2=S3, C2=S4.
OP_OFFSETS = (0, 16, 8, 24)
DT2_CENTS = (0, 600, 781, 950)

# KC note codes 0..15 -> semitone above the octave's C# (3, 7, 11, 15 are unused codes;
# they play like the code after them)
KC_NOTE = (0, 1, 2, 3, 3, 4, 5, 6, 6, 7, 8, 9, 9, 10, 11, 12)


class Patch:
    """OPM channel patch from a 256-byte register image, for channel ch (0-7)."""

    kind = 'opm'

    def __init__(self, regs, ch):
        self.fb = (regs[0x20 + ch] >> 3) & 7
        self.alg = regs[0x20 + ch] & 7
        self.pan = regs[0x20 + ch] >> 6
        self.noise = ch == 7 and bool(regs[0x0F] & 0x80)
        self.nfreq = (regs[0x0F] & 31) ^ 31 if self.noise else 0
        self.ops = []
        for off in OP_OFFSETS:
            r = lambda base: regs[base + off + ch]
            self.ops.append(dict(
                dt=(r(0x40) >> 4) & 7, mul=r(0x40) & 15, tl=r(0x60) & 0x7F,
                ks=r(0x80) >> 6, ar=r(0x80) & 31, d1r=r(0xA0) & 31,
                dt2=r(0xC0) >> 6, d2r=r(0xC0) & 31, sl=r(0xE0) >> 4, rr=r(0xE0) & 15,
            ))

    def key(self):
        return ('opm', self.fb, self.alg, self.noise, self.nfreq,
                tuple(tuple(sorted(o.items())) for o in self.ops))

    def carriers(self):
        return {0: (3,), 1: (3,), 2: (3,), 3: (3,), 4: (1, 3),
                5: (1, 2, 3), 6: (1, 2, 3), 7: (0, 1, 2, 3)}[self.alg]

    def ratio(self, i):
        """Frequency multiplier from DT2 for operator i."""
        return 2.0 ** (DT2_CENTS[self.ops[i]['dt2']] / 1200.0)


def note_freq(kc, kf, clock):
    """Pitch in Hz of key code kc / key fraction kf (0-63). KC octave 4, note A = 440 Hz
    at 3.579545 MHz."""
    semis = (kc >> 4) * 12 + KC_NOTE[kc & 15] + kf / 64.0   # semitones above C#0
    a4 = 4 * 12 + KC_NOTE[10]
    return 440.0 * 2 ** ((semis - a4) / 12.0) * clock / 3579545.0


def renderer_clock(clock):
    """Clock to hand the YM2203 renderer so its native rate (clock / 72) equals the
    OPM's (clock / 64)."""
    return clock * 72.0 / 64.0
