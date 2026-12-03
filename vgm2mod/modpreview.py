#!/usr/bin/env python3
"""Render a MOD written by vgm2mod to a WAV for a quick listen.

Plays notes, instruments, finetune, sample loops and the effects vgm2mod emits
(Cxx volume, 3xx tone portamento, Fxx speed/BPM). Other effects are ignored.

Usage: python3 modpreview.py song.mod [-o song.wav] [--rate 32000] [--seconds N]
"""
import argparse
import struct
import wave

import numpy as np

PAL_CLOCK = 3546895.0


def load_mod(path):
    d = open(path, 'rb').read()
    mid = d[1080:1084]
    if mid in (b'M.K.', b'FLT4', b'M!K!'):
        nch = 4
    elif mid[1:4] == b'CHN':
        nch = int(mid[:1])
    elif mid[2:4] in (b'CH', b'CN'):
        nch = int(mid[:2])
    else:
        raise SystemExit('unsupported MOD id %r' % mid)
    samples = []
    for i in range(31):
        o = 20 + i * 30
        length, ft, vol, ls, ll = struct.unpack_from('>HBBHH', d, o + 22)
        ft = ft & 15
        samples.append(dict(len=length * 2, ft=ft - 16 if ft > 7 else ft, vol=vol,
                            ls=ls * 2, ll=ll * 2 if ll > 1 else 0))
    song_len = d[950]
    order = list(d[952:952 + song_len])
    npat = max(d[952:952 + 128]) + 1
    pat_size = 64 * nch * 4
    pats = [d[1084 + p * pat_size:1084 + (p + 1) * pat_size] for p in range(npat)]
    pos = 1084 + npat * pat_size
    for s in samples:
        s['data'] = np.frombuffer(d[pos:pos + s['len']], dtype=np.int8).astype(np.float32) / 128.0
        pos += s['len']
    return nch, samples, order, pats


def render(path, rate, max_seconds=None, only=None):
    nch, samples, order, pats = load_mod(path)
    speed, bpm = 6, 125
    ch = [dict(s=None, pos=0.0, period=0, vol=0) for _ in range(nch)]
    out = []
    total = 0
    clock = 0.0
    for p in order:
        pat = pats[p]
        brk = False
        for row in range(64):
            if brk:
                break
            for c in range(nch):
                b0, b1, b2, b3 = pat[(row * nch + c) * 4:(row * nch + c) * 4 + 4]
                inst = (b0 & 0xF0) | (b2 >> 4)
                period = ((b0 & 15) << 8) | b1
                eff, par = b2 & 15, b3
                st = ch[c]
                if inst:
                    st['s'] = samples[inst - 1]
                    st['vol'] = st['s']['vol']
                if period:
                    st['period'] = period
                    if eff != 3:
                        st['pos'] = 0.0
                if eff == 0xC:
                    st['vol'] = min(64, par)
                elif eff in (0xB, 0xD):
                    brk = True          # vgm2mod only uses these to end the song
                elif eff == 0xF and par:
                    if par < 32:
                        speed = par
                    else:
                        bpm = par
            clock += speed * rate * 2.5 / bpm
            n = int(round(clock)) - total
            mix = np.zeros(n, dtype=np.float32)
            for ci, st in enumerate(ch):
                if only is not None and ci not in only:
                    continue
                s = st['s']
                if s is None or not st['period'] or st['vol'] == 0 or s['len'] == 0:
                    continue
                step = PAL_CLOCK / st['period'] * 2 ** (s['ft'] / 96.0) / rate
                pos = st['pos'] + step * np.arange(n)
                if s['ll']:
                    end = s['ls'] + s['ll']
                    over = pos >= end
                    pos[over] = s['ls'] + (pos[over] - s['ls']) % s['ll']
                    valid = np.ones(n, bool)
                else:
                    valid = pos < s['len'] - 1
                idx = np.minimum(pos.astype(int), s['len'] - 2)
                fr = pos - np.floor(pos)
                data = s['data']
                v = data[idx] * (1 - fr) + data[np.minimum(idx + 1, s['len'] - 1)] * fr
                mix += np.where(valid, v, 0) * (st['vol'] / 64.0)
                st['pos'] = float(pos[-1] + step) if n else st['pos']
            out.append(mix)
            total += n
            if max_seconds and total >= max_seconds * rate:
                return np.concatenate(out)
    return np.concatenate(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('mod')
    ap.add_argument('-o', '--output')
    ap.add_argument('--rate', type=int, default=32000)
    ap.add_argument('--seconds', type=float)
    ap.add_argument('--only', help='comma-separated track numbers (from 1) to play, e.g. 6,10')
    a = ap.parse_args()
    only = {int(v) - 1 for v in a.only.split(',')} if a.only else None
    x = render(a.mod, a.rate, a.seconds, only)
    x = x / max(1e-9, np.abs(x).max()) * 0.9
    outp = a.output or a.mod.rsplit('.', 1)[0] + '.preview.wav'
    with wave.open(outp, 'wb') as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(a.rate)
        w.writeframes((x * 32767).astype('<i2').tobytes())
    print('wrote %s (%.1f s)' % (outp, len(x) / a.rate))


if __name__ == '__main__':
    main()
