"""Small SSG (AY-3-8910 style, as in the YM2203/YM2608) emulator for one channel.

Used to turn SSG drum hits (tone sweeps, noise, hardware envelope, written by the
sound driver tick by tick) into one-shot samples. Follows MAME's ymfm ssg_engine:
the engine ticks at clock / 16 (YM2203-equivalent clock); a tone flips every TP
ticks, the noise LFSR steps every 2 * NP ticks, the envelope steps every EP ticks
through 32 levels.
"""
import numpy as np

AMPLITUDES = (0, 32, 78, 141, 178, 222, 262, 306, 369, 441, 509, 585, 701, 836, 965, 1112,
              1334, 1595, 1853, 2146, 2576, 3081, 3576, 4135, 5000, 6006, 7023, 8155, 9963,
              11976, 14132, 16382)

FIELDS = ('tp', 'np', 'tone_n', 'noise_n', 'vol', 'ep', 'shape')


def channel_state(regs, ch):
    """The registers that shape channel ch's sound, as a dict of FIELDS."""
    return dict(tp=regs[2 * ch] | ((regs[2 * ch + 1] & 15) << 8), np=regs[6] & 31,
                tone_n=(regs[7] >> ch) & 1, noise_n=(regs[7] >> (ch + 3)) & 1,
                vol=regs[8 + ch] & 0x1F, ep=regs[0x0B] | (regs[0x0C] << 8), shape=regs[0x0D] & 15)


def render(clock, init, events, seconds):
    """Render one channel. init: dict of FIELDS at the start (envelope restarted);
    events: [(seconds, field, value)] in time order ('shape' restarts the envelope).
    Returns (samples, rate) with samples as linear amplitude (0..0.5 = full scale)."""
    rate = clock / 16.0
    n = int(seconds * rate)
    s = dict(init)
    tone_cnt = noise_cnt = env_cnt = 0
    tone_state, noise_lfsr, env_state = 0, 1, 0
    out = np.zeros(n)
    ev = [(int(t * rate), f, v) for t, f, v in events]
    ei = 0
    for i in range(n):
        while ei < len(ev) and ev[ei][0] <= i:
            _, f, v = ev[ei]
            s[f] = v
            if f == 'shape':
                env_state = 0
            ei += 1
        tone_cnt += 1
        if tone_cnt >= s['tp']:
            tone_state ^= 1
            tone_cnt = 0
        noise_cnt += 1
        if (noise_cnt >> 1) >= s['np'] and noise_cnt != 1:
            noise_lfsr ^= ((noise_lfsr ^ (noise_lfsr >> 3)) & 1) << 17
            noise_lfsr >>= 1
            noise_cnt = 0
        env_cnt += 1
        if env_cnt >= s['ep']:
            env_state += 1
            env_cnt = 0
        noise_on = s['noise_n'] | (noise_lfsr & 1)
        tone_on = s['tone_n'] | tone_state
        if not (noise_on & tone_on):
            continue
        vol = s['vol']
        if vol & 0x10:
            shape = s['shape']
            cont, attack, alt, hold = (shape >> 3) & 1, (shape >> 2) & 1, (shape >> 1) & 1, shape & 1
            if (hold | (cont ^ 1)) and env_state >= 32:
                env_state = 32
                level = 31 if ((attack ^ alt) & cont) else 0
            else:
                a = attack ^ ((env_state >> 5) & 1) if alt else attack
                level = (env_state & 31) ^ (0 if a else 31)
        else:
            level = (vol & 15) * 2
            if level:
                level |= 1
        out[i] = AMPLITUDES[level] / 32768.0
    return out, rate


def highpass(x, rate, cutoff=20.0):
    """Remove the SSG's DC offset the way the output coupling would (one-pole high-pass)."""
    a = 1.0 / (1.0 + 2 * np.pi * cutoff / rate)
    y = np.empty_like(x)
    prev_x = prev_y = 0.0
    for i, v in enumerate(x):
        prev_y = a * (prev_y + v - prev_x)
        prev_x = v
        y[i] = prev_y
    return y
