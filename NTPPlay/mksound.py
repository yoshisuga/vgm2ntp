#!/usr/bin/env python3
"""Turn a sound clip into an NTP that NTPPlay plays once at startup, before the song list.

The clip (any format ffmpeg or afconvert reads) is mixed to mono, resampled to the rate a
MOD note plays at period 214 (vgm2mod's REF_RATE, about 16.6 kHz), and put in a 4-channel
MOD as one sample, struck at row 0 on the left and right tracks. A pattern break after
the clip moves the song to an empty second pattern; NTPPlay stops the sound when the song
reaches position 1. The MOD goes through ntpconverter.php like any song.

build.sh --sound clip.m4a runs this and puts the result on the disk as INTRO.SND (not
.ntp, or NTPPlay would list it as a song).

Usage: mksound.py clip.m4a OUT.ntp [--volume 0-64]
"""
import os
import shutil
import subprocess
import sys
import tempfile
import wave

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'vgm2mod'))
import vgm2mod  # noqa: E402

ROW_SECONDS = 6 / 50.0         # default speed 6 at 125 BPM: 50 ticks a second
MAX_SECONDS = 7.0              # the clip has to fit in one pattern (64 rows)


def decode(src, rate, dst):
    """src -> 16-bit mono WAV at rate."""
    if shutil.which('ffmpeg'):
        cmd = ['ffmpeg', '-v', 'error', '-y', '-i', src, '-ac', '1', '-ar', str(rate),
               '-sample_fmt', 's16', dst]
    elif shutil.which('afconvert'):
        cmd = ['afconvert', '-f', 'WAVE', '-d', 'LEI16@%d' % rate, '-c', '1', src, dst]
    else:
        sys.exit('mksound.py needs ffmpeg or afconvert to read %s' % src)
    subprocess.run(cmd, check=True)
    with wave.open(dst) as w:
        return np.frombuffer(w.readframes(w.getnframes()), dtype='<i2').astype(float)


def main(src, out, volume=48):
    rate = int(round(vgm2mod.REF_RATE))
    tmp = tempfile.mkdtemp()
    try:
        x = decode(src, rate, os.path.join(tmp, 'clip.wav'))
        nz = np.nonzero(np.abs(x) > 64)[0]            # trim silence at both ends
        if len(nz):
            x = x[nz[0]:nz[-1] + 1]
        seconds = len(x) / rate
        if seconds > MAX_SECONDS:
            sys.exit('%s is %.1f s; at most %.0f s fits' % (src, seconds, MAX_SECONDS))
        x = x / (np.abs(x).max() or 1.0) * 127.0
        ins = vgm2mod.Instrument('Intro sound')
        ins.data = vgm2mod.to_s8(x)

        rows = int(np.ceil(seconds / ROW_SECONDS)) + 1  # the row the clip has ended by
        nch = 4
        grid = [[None] * 64 for _ in range(nch)]
        note = (vgm2mod.REF_IDX, 1, 0xC, volume)
        grid[0][0] = note                               # left
        grid[1][0] = note                               # right
        grid[2][rows] = (None, 0, 0xD, 0)               # on to the empty pattern
        pat0 = b''.join(vgm2mod.cell_bytes(grid[c][r]) for r in range(64) for c in range(nch))
        pat1 = b'\0' * (64 * nch * 4)
        name = os.path.splitext(os.path.basename(out))[0]
        mod = os.path.join(tmp, name + '.mod')
        vgm2mod.write_mod(mod, 'Intro sound', [ins], [pat0, pat1], [0, 1], nch)
        vgm2mod.make_ntp(mod, [0, 1], vgm2mod.NTP_CONVERTER)
        shutil.copy(os.path.join(tmp, name + '.ntp'), out)
        print('%s: %.2f s at %d Hz, %d bytes -> %s (%d bytes)' % (
            src, seconds, rate, len(ins.data), out, os.path.getsize(out)))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == '__main__':
    a = sys.argv[1:]
    vol = 48
    if '--volume' in a:
        i = a.index('--volume')
        vol = max(0, min(64, int(a[i + 1])))
        del a[i:i + 2]
    if len(a) != 2:
        sys.exit(__doc__)
    main(a[0], a[1], vol)
