#!/usr/bin/env python3
"""vgm2mod: convert a YM2203 and/or YM2151 (+ SegaPCM) VGM/VGZ into a multi-channel
ProTracker MOD that ntpconverter.php can turn into a NinjaTracker+ (.ntp) song for the
Apple IIgs.

  FM channels   -> one track each, one sampled instrument per FM patch (rendered
                   with the built-in YM2203 model, sustain looped); YM2203 has 3,
                   YM2151 has 8
  SSG channels  -> one track each, a looped square-wave instrument
  SegaPCM       -> the ROM samples themselves, allocated over a few drum tracks

Usage: python3 vgm2mod.py song.vgz [-o song.mod] [options]
"""
import argparse
import bisect
import collections
import gzip
import math
import os
import struct
import subprocess
import sys

import re
import numpy as np

import ssg
import ym2151
import ym2203

PAL_CLOCK = 3546895.0
PERIODS = [
    1712, 1616, 1524, 1440, 1356, 1280, 1208, 1140, 1076, 1016, 960, 906,
    856, 808, 762, 720, 678, 640, 604, 570, 538, 508, 480, 453,
    428, 404, 381, 360, 339, 320, 302, 285, 269, 254, 240, 226,
    214, 202, 190, 180, 170, 160, 151, 143, 135, 127, 120, 113,
    107, 101, 95, 90, 85, 80, 75, 71, 67, 63, 60, 56,
    53, 50, 47, 45, 42, 40, 37, 35, 33, 31, 30, 28,
]
REF_IDX = 36                       # period 214
REF_RATE = PAL_CLOCK / PERIODS[REF_IDX]
PT_LO, PT_HI = 12, 47              # ProTracker's classic range (periods 856..113)
DRUM_IDX = REF_IDX + 7             # SSG drum hits are sampled at about 24.8 kHz and played here
NOTE_NAMES = ['C-', 'C#', 'D-', 'D#', 'E-', 'F-', 'F#', 'G-', 'G#', 'A-', 'A#', 'B-']


def idx_rate(i):
    """Playback rate of a sample at period-table index i (equal tempered)."""
    return REF_RATE * 2.0 ** ((i - REF_IDX) / 12.0)


def hz_to_midi(f):
    return 69 + 12 * math.log2(f / 440.0)


def midi_to_hz(m):
    return 440.0 * 2 ** ((m - 69) / 12.0)


def log(*a):
    print(*a, file=sys.stderr)


# --------------------------------------------------------------------------- VGM parsing

class Vgm:
    def __init__(self, path):
        raw = open(path, 'rb').read()
        if raw[:2] == b'\x1f\x8b':
            raw = gzip.decompress(raw)
        if raw[:4] != b'Vgm ':
            raise SystemExit('%s is not a VGM file' % path)
        d = raw
        u32 = lambda o: struct.unpack_from('<I', d, o)[0] if o + 4 <= len(d) else 0
        self.version = u32(0x08)
        self.total_samples = u32(0x18)
        self.loop_offset = u32(0x1C) + 0x1C if u32(0x1C) else 0
        self.loop_samples = u32(0x20)
        hdr_end = 0x34 + u32(0x34) if self.version >= 0x150 and u32(0x34) else 0x40
        clk = lambda o: u32(o) if o < hdr_end else 0
        self.ym2203_clock = clk(0x44) & 0x3FFFFFFF
        self.ym2151_clock = clk(0x30) & 0x3FFFFFFF
        self.ym2608_clock = clk(0x48) & 0x3FFFFFFF
        self.segapcm_clock = clk(0x38)
        self.segapcm_intf = clk(0x3C)
        others = {0x0C: 'SN76489', 0x10: 'YM2413', 0x2C: 'YM2612',
                  0x4C: 'YM2610', 0x50: 'YM3812', 0x5C: 'YMF262', 0x74: 'AY8910'}
        for o, name in others.items():
            if clk(o):
                log('warning: %s is used by this VGM but is not converted' % name)
        if not (self.ym2203_clock or self.ym2151_clock or self.ym2608_clock):
            raise SystemExit('this VGM has no YM2203, YM2608 or YM2151; only those (+ SegaPCM) are supported')
        if u32(0x48) & 0x40000000 and 0x48 < hdr_end:
            log('warning: dual YM2608 is not supported; only the first chip is converted')
        if u32(0x44) & 0x40000000 and 0x44 < hdr_end:
            log('warning: dual YM2203 is not supported; only the first chip is converted')
        if u32(0x30) & 0x40000000 and 0x30 < hdr_end:
            log('warning: dual YM2151 is not supported; only the first chip is converted')

        self.gd3 = []
        if u32(0x14):
            g = 0x14 + u32(0x14)
            self.gd3 = d[g + 12:g + 12 + u32(g + 8)].decode('utf-16le', 'replace').split('\0')

        self.pcm_rom = bytearray(b'\x80' * 0x10000)
        self.events = []      # (sample_time, 'ym'|'opna'|'opm'|'pcm', reg, value)
        self.loop_time = None
        t, i = 0, hdr_end
        while i < len(d):
            if self.loop_offset and i == self.loop_offset:
                self.loop_time = t
            c = d[i]
            if c == 0x66:
                break
            if c == 0x55:
                self.events.append((t, 'ym', d[i + 1], d[i + 2])); i += 3
            elif c in (0x56, 0x57):                   # YM2608 port 0 / port 1
                self.events.append((t, 'opna', d[i + 1] | (0x100 if c == 0x57 else 0), d[i + 2])); i += 3
            elif c == 0x54:
                self.events.append((t, 'opm', d[i + 1], d[i + 2])); i += 3
            elif c in (0xA4, 0xA5):
                i += 3                                  # second YM2151 / YM2203
            elif c == 0xC0:
                self.events.append((t, 'pcm', struct.unpack_from('<H', d, i + 1)[0], d[i + 3])); i += 4
            elif c == 0x61:
                t += struct.unpack_from('<H', d, i + 1)[0]; i += 3
            elif c == 0x62:
                t += 735; i += 1
            elif c == 0x63:
                t += 882; i += 1
            elif 0x70 <= c <= 0x7F:
                t += (c & 15) + 1; i += 1
            elif c == 0x67:
                btype, size = d[i + 2], u32(i + 3)
                if btype == 0x80:
                    rom_size, start = u32(i + 7), u32(i + 11)
                    if len(self.pcm_rom) < rom_size:
                        self.pcm_rom.extend(b'\x80' * (rom_size - len(self.pcm_rom)))
                    data = d[i + 15:i + 7 + size]
                    self.pcm_rom[start:start + len(data)] = data
                i += 7 + size
            elif c in (0x4F, 0x50) or 0x30 <= c <= 0x3F:
                i += 2
            elif 0x40 <= c <= 0x4E or 0x51 <= c <= 0x5F or 0xA0 <= c <= 0xBF:
                i += 3
            elif 0xC1 <= c <= 0xDF:
                i += 4
            elif c == 0xE0 or 0xE1 <= c <= 0xFF:
                i += 5
            elif 0x80 <= c <= 0x8F:
                t += c & 15; i += 1
            else:
                i += 1
        self.end_time = t


# --------------------------------------------------------------------------- note extraction

class Note:
    __slots__ = ('voice', 't', 't_end', 'midi', 'inst', 'level', 'legato', 'vols', 'cut', 'extra',
                 'chip')

    def __init__(self, voice, t, midi, inst, chip):
        self.voice, self.t, self.midi, self.inst, self.chip = voice, t, midi, inst, chip
        self.t_end = None
        self.level = 1.0
        self.legato = []      # (t, midi) pitch changes without retrigger
        self.vols = []        # (t, level) volume changes during the note
        self.cut = False      # note was explicitly stopped (key-off / channel stop)
        self.extra = None


class OpnaPatch(ym2203.Patch):
    """YM2608 FM patch: same registers as the YM2203 (port 1 holds channels 4-6), plus pan."""
    kind = 'opna'

    def __init__(self, regs, ch):
        super().__init__(regs, ch)
        self.pan = regs[0xB4 + ch] >> 6

    def key(self):
        return ('opna',) + super().key()


# SSG voices -> output route in MAME (YM2203 on Sega Hang-On, YM2608 on the PC-88)
SSG_ROUTE = {3: 0.13, 4: 0.13, 5: 0.13, 46: 0.25, 47: 0.25, 48: 0.25}
SSG_ROUTE.update({v + 10: r for v, r in list(SSG_ROUTE.items())})   # noise voices


def extract(vgm, opts):
    fm_patches = {}                   # patch key -> Patch
    fm_notes = []
    ssg_notes = []
    opn_muted = 0

    class Opn:
        """YM2203 (3 FM channels) or YM2608 (6 FM channels over two ports) plus its SSG.
        clock is the YM2203-equivalent clock: the YM2608 runs its FM and SSG at half its
        input clock compared to the YM2203."""

        def __init__(self, chip, clock, nch, fm_voice, ssg_voice, patch_cls, drum_chs=()):
            self.chip, self.clock, self.nch = chip, clock, nch
            self.fm_voice, self.ssg_voice, self.patch_cls = fm_voice, ssg_voice, patch_cls
            self.regs = [0] * 512
            self.fm_active = [None] * nch
            self.ssg_active = [None] * 3
            self.noise_active = [None] * 3
            self.drum_chs = set(drum_chs)       # SSG channels converted as sampled drum hits
            self.hit = [None] * 3

        def bank(self, ch):
            """(register view, channel within the port) for FM channel ch."""
            if ch < 3:
                return self.regs[:256], ch
            return self.regs[256:], ch - 3

        def fm_pitch(self, ch):
            r, c = self.bank(ch)
            return ym2203.note_freq(((r[0xA4 + c] & 7) << 8) | r[0xA0 + c], (r[0xA4 + c] >> 3) & 7,
                                    self.clock)

        def write(self, t, reg, val):
            nonlocal opn_muted
            self.regs[reg] = val
            if self.chip == 'opna':
                if reg == 0x10 and val & 0x3F and not val & 0x80:
                    warn_once('YM2608 rhythm drums are used but not converted')
                elif reg == 0x100 and val & 0x80:
                    warn_once('YM2608 ADPCM-B samples are used but not converted')
            if reg == 0x28:
                ch = val & 3
                if ch == 3:
                    return
                if val & 4:
                    ch += 3
                if ch >= self.nch:
                    return
                n = self.fm_active[ch]
                if n:
                    n.t_end = t
                    self.fm_active[ch] = None
                if val & 0xF0:
                    p = self.patch_cls(*self.bank(ch))
                    fm_patches.setdefault(p.key(), p)
                    n = Note(self.fm_voice + ch, t, hz_to_midi(self.fm_pitch(ch)), p.key(), self.chip)
                    if p.pan == 0:            # routed to neither speaker: silent
                        n.level = 0.0
                        opn_muted += 1
                    fm_notes.append(n)
                    self.fm_active[ch] = n
                elif n:
                    n.cut = True
            elif (reg & 0xFF) in (0xA0, 0xA1, 0xA2):
                ch = (reg & 0xFF) - 0xA0 + (3 if reg & 0x100 else 0)
                n = self.fm_active[ch] if ch < self.nch else None
                if n:
                    n.legato.append((t, hz_to_midi(self.fm_pitch(ch))))
            elif reg <= 0x0D:
                for ch in range(3):
                    if ch in self.drum_chs:
                        self.drum_update(t, ch, reg)
                    elif reg <= 0x0A:
                        self.ssg_update(t, ch)

        def ssg_update(self, t, ch):
            regs = self.regs
            period = regs[ch * 2] | ((regs[ch * 2 + 1] & 15) << 8)
            vol = regs[8 + ch] & 0x1F
            if vol & 0x10:
                vol = 15                  # hardware envelope: treat as full volume
            tone_on = not (regs[7] >> ch) & 1
            noise_on = not (regs[7] >> (ch + 3)) & 1 and vol > 0
            self.noise_update(t, ch, noise_on, vol)
            # with noise on, the output is noise gated by the tone: treat it as noise only
            on = tone_on and not noise_on and vol > 0 and period > 0
            n = self.ssg_active[ch]
            if not on:
                if n:
                    n.t_end = t
                    self.ssg_active[ch] = None
                return
            m = hz_to_midi(self.clock / (32.0 * period))
            if n and abs(m - n.extra) < 0.6:
                if vol != n.vols[-1][1]:
                    n.vols.append((t, vol))
                return
            if n:
                n.t_end = t
                if t - n.t < 300:          # transient between two register writes: drop it
                    ssg_notes.remove(n)
            n = Note(self.ssg_voice + ch, t, m, 'ssg', 'ssg')
            n.extra = m
            n.vols = [(t, vol)]
            ssg_notes.append(n)
            self.ssg_active[ch] = n

        def drum_update(self, t, ch, reg):
            """Drum channel: record each hit's register changes, to render later as a
            one-shot sample (tone sweeps, noise and the hardware envelope included)."""
            if reg not in (2 * ch, 2 * ch + 1, 6, 7, 8 + ch, 0x0B, 0x0C, 0x0D):
                return
            st = ssg.channel_state(self.regs, ch)
            audible = st['vol'] > 0 and not (st['tone_n'] and st['noise_n'])
            h = self.hit[ch]
            if not audible:
                if h:
                    h.t_end = t
                    h.extra['silenced'] = True
                    self.hit[ch] = None
                return
            fixed = None if st['vol'] & 0x10 else st['vol']
            new = h is None
            if h and t - h.t >= 1300:           # 30 ms into a hit, a re-attack starts a new one
                if reg == 0x0D:
                    new = True
                elif reg == 8 + ch and fixed is not None and h.extra['last'] is not None \
                        and fixed > h.extra['last']:
                    new = True
                elif t - h.t > 0.6 * 44100:
                    new = True
            if new:
                if h:
                    h.t_end = t
                h = Note(self.ssg_voice + ch + 10, t, 0, None, 'drum')
                h.extra = dict(init=st, events=[], last=fixed, clock=self.clock,
                               route=SSG_ROUTE[self.ssg_voice + ch])
                ssg_notes.append(h)
                self.hit[ch] = h
                return
            prev = dict(h.extra['init'])
            for _, f, v in h.extra['events']:
                prev[f] = v
            for f in ssg.FIELDS:
                if st[f] != prev[f] or (f == 'shape' and reg == 0x0D):
                    h.extra['events'].append(((t - h.t) / 44100.0, f, st[f]))
            h.extra['last'] = fixed

        def noise_update(self, t, ch, on, vol):
            """SSG noise (usually drums): a note per noise burst, keyed by the noise period;
            volume steps become Cxx like the tone channels."""
            n = self.noise_active[ch]
            period = max(1, self.regs[6] & 31)
            if not on:
                if n:
                    n.t_end = t
                    self.noise_active[ch] = None
                return
            if n and vol > n.vols[-1][1] and t - n.t < 1400:
                n.vols = [(n.t, vol)]          # attack ramp (~30 ms): the hit's level is its peak
                return
            if n and vol <= n.vols[-1][1]:
                if vol != n.vols[-1][1]:       # the hit decaying (a rate sweep keeps the first rate)
                    n.vols.append((t, vol))
                return
            # noise just turned on, or louder again: a new hit
            if n:
                n.t_end = t
            n = Note(self.ssg_voice + ch + 10, t, 0, ('noise', period, self.clock), 'noise')
            n.vols = [(t, vol)]
            ssg_notes.append(n)
            self.noise_active[ch] = n

    warned = set()

    def warn_once(msg):
        if msg not in warned:
            warned.add(msg)
            log('warning: ' + msg)

    # SSG channels that ever sound noise are drum channels (unless --ssg-drums off)
    drum_chs = collections.defaultdict(set)
    if getattr(opts, 'ssg_drums', 'auto') != 'off':
        scan = collections.defaultdict(lambda: [0] * 16)
        for t, chip, reg, val in vgm.events:
            if chip in ('ym', 'opna') and reg < 16:
                r = scan[chip]
                r[reg] = val
                for ch in range(3):
                    if not (r[7] >> (ch + 3)) & 1 and r[8 + ch] & 0x1F:
                        drum_chs[chip].add(ch)

    opns = {}
    if vgm.ym2203_clock:
        opns['ym'] = Opn('opn', vgm.ym2203_clock, 3, 0, 3, ym2203.Patch, drum_chs['ym'])
    if vgm.ym2608_clock:
        opns['opna'] = Opn('opna', vgm.ym2608_clock / 2.0, 6, 40, 46, OpnaPatch, drum_chs['opna'])

    pcm_ram = [0] * 256
    pcm_active = [None] * 16
    pcm_notes = []
    bank_shift = vgm.segapcm_intf & 0xFF
    bank_mask = (vgm.segapcm_intf >> 16) & 0xFF or 0x70
    pcm_rate_base = (vgm.segapcm_clock or 15800000 / 2) / 128.0

    # YM2151: 8 FM channels, voices 20..27
    opm_regs = [0] * 256
    opm_active = [None] * 8
    opm_clock = vgm.ym2151_clock
    opm_pitch = lambda ch: ym2151.note_freq(opm_regs[0x28 + ch] & 0x7F, opm_regs[0x30 + ch] >> 2,
                                            opm_clock)
    opm_muted = 0

    for t, chip, reg, val in vgm.events:
        if chip == 'opm':
            opm_regs[reg] = val
            if reg == 0x08:
                ch, on = val & 7, (val >> 3) & 15
                n = opm_active[ch]
                if on and n is None:          # key-on (a key-on while held does not retrigger)
                    p = ym2151.Patch(opm_regs, ch)
                    fm_patches.setdefault(p.key(), p)
                    n = Note(20 + ch, t, hz_to_midi(opm_pitch(ch)), p.key(), 'opm')
                    if p.pan == 0:            # routed to neither speaker: silent
                        n.level = 0.0
                        opm_muted += 1
                    fm_notes.append(n)
                    opm_active[ch] = n
                elif not on and n is not None:
                    n.t_end = t
                    n.cut = True
                    opm_active[ch] = None
            elif 0x28 <= reg <= 0x37:
                n = opm_active[reg & 7]
                if n:
                    n.legato.append((t, hz_to_midi(opm_pitch(reg & 7))))
        elif chip in opns:
            opns[chip].write(t, reg, val)
        else:
            pcm_ram[reg & 0xFF] = val
            ch = (reg >> 3) & 15
            if (reg & 0x87) != 0x86:
                continue
            base = ch * 8
            n = pcm_active[ch]
            if val & 1:               # channel stopped
                if n:
                    n.t_end = t
                    n.cut = True
                    pcm_active[ch] = None
                continue
            if n:
                n.t_end = t
            bank = (val & bank_mask) << bank_shift
            start = bank + ((pcm_ram[base + 0x85] << 8) | pcm_ram[base + 0x84])
            end = bank + ((pcm_ram[base + 6] + 1) << 8)
            loops = not (val & 2)
            loop = bank + ((pcm_ram[base + 5] << 8) | pcm_ram[base + 4])
            delta = pcm_ram[base + 7]
            if delta == 0:
                continue
            rate = pcm_rate_base * delta / 256.0
            vol = ((pcm_ram[base + 2] & 0x7F) + (pcm_ram[base + 3] & 0x7F)) / 2.0
            n = Note(10, t, None, ('pcm', start, end, loop if loops else None), 'pcm')
            n.extra = rate
            n.level = vol / 127.0
            if not loops:
                n.t_end = t + int((end - start) / rate * 44100)
            pcm_notes.append(n)
            pcm_active[ch] = n

    for n in opm_active + [n for o in opns.values()
                           for n in o.fm_active + o.ssg_active + o.noise_active + o.hit]:
        if n:
            n.t_end = vgm.end_time
    # a drum hit's sound is the register sequence from its start: that is its instrument key
    for n in ssg_notes:
        if n.chip == 'drum':
            dur = min(n.t_end - n.t, 0.6 * 44100) / 44100.0
            if n.extra.get('silenced'):
                dur = round(dur, 2)
            else:
                # cut off by the next hit, which retriggers the track: any longer length
                # sounds the same, so round up to a few sizes to share samples
                dur = next(b for b in (0.05, 0.1, 0.2, 0.4, 0.6, 9) if b >= dur - 0.001)
                dur = min(dur, 0.6)
            init = dict(n.extra['init'])
            ev = [(round(t, 3), f, v) for t, f, v in n.extra['events'] if t < dur]
            # writes in the hit's first tick are part of its starting state
            for t, f, v in ev:
                if t < 0.005:
                    init[f] = v
            ev = [e for e in ev if e[0] >= 0.005]
            seen = lambda f: [init[f]] + [v for _, g, v in ev if g == f]
            # fields that cannot be heard in this hit do not belong in its signature
            unused = set()
            if all(seen('tone_n')):
                unused.add('tp')
            if all(seen('noise_n')):
                unused.add('np')
            if not any(v & 0x10 for v in seen('vol')):
                unused.update(('ep', 'shape'))
            for f in unused:
                init[f] = 0
            ev = tuple(e for e in ev if e[1] not in unused)
            if n.extra.get('silenced'):
                # the hit ends in silence: the sample's settling tail must not keep sounding
                ev += ((dur, 'vol', 0),)
            n.inst = ('drum', n.extra['clock'], n.extra['route'],
                      tuple(init[f] for f in ssg.FIELDS), ev, dur)
    if opm_muted or opn_muted:
        log('note: %d FM notes were on channels routed to no speaker and are left out'
            % (opm_muted + opn_muted))
        fm_notes = [n for n in fm_notes if n.level > 0]
    for n in pcm_notes:
        if n.t_end is None:
            n.t_end = vgm.end_time
        elif n.cut:
            # a stop that is part of a retrigger is not a real cut
            natural = n.t + int((n.inst[2] - n.inst[1]) / n.extra * 44100)
            n.cut = n.t_end < natural - 400
    # drop stops immediately followed by a retrigger on the same FM channel
    by_ch = collections.defaultdict(list)
    for n in fm_notes:
        by_ch[n.voice].append(n)
    for lst in by_ch.values():
        for a, b in zip(lst, lst[1:]):
            if a.cut and b.t - a.t_end < 400:
                a.cut = False
    return fm_notes, fm_patches, ssg_notes, pcm_notes


# --------------------------------------------------------------------------- timing

def estimate_unit(times_by_voice, min_unit=150.0, max_unit=6000.0):
    """Largest row length (in samples) that the note-on gaps of every voice are multiples of."""
    per_voice = []
    for ts in times_by_voice:
        ts = sorted(ts)
        cl = ts[:1]
        for x in ts[1:]:
            if x - cl[-1] > min_unit * 0.5:
                cl.append(x)
        g = np.diff(cl).astype(float)
        g = g[g < max_unit * 16]
        if len(g) >= 8:
            per_voice.append(g)
    best = None
    for u in np.arange(max_unit, min_unit, -0.25):
        fit = min(np.mean((np.abs(g / u - np.round(g / u)) < 0.12) & (g / u > 0.5)) for g in per_voice)
        if fit >= 0.98:
            return u
        if best is None or fit > best[0]:
            best = (fit, u)
    return best[1]


class RowMap:
    """Snap event times to rows. Rows advance by the rounded gap between successive
    events, so the grid re-syncs when the original driver shifts its phase.

    The grid is built at the driver's tick (unit) and, with merge > 1, every merge ticks
    become one row. The row length reported in .unit is fitted to where the rows actually
    landed over the whole song, so a MOD played at that length stays in step to the end."""

    def __init__(self, times, unit, merge=1):
        ts = sorted(set(times))
        # refine the row length on the gaps between event clusters that fit the grid
        for _ in range(3):
            cl = ts[:1]
            for t in ts[1:]:
                if t - cl[-1] > 0.3 * unit:
                    cl.append(t)
            g = np.diff(cl) / unit
            k = np.round(g)
            ok = (k >= 1) & (np.abs(g - k) < 0.2)
            unit = float(np.sum(np.diff(cl)[ok] * k[ok]) / np.sum(k[ok] ** 2))
        self.tick = unit
        self.merge = merge
        self.anchor_t, self.anchor_r = [], []
        ref_t, ref_r = None, 0         # last event that sat cleanly on the grid
        self.max_err = 0.0
        for t in ts:
            if ref_t is None:
                ref_t = t
                row = 0
            else:
                q = (t - ref_t) / unit
                row = ref_r + int(math.floor(q + 0.5))
                frac = abs(q - round(q))
                self.max_err = max(self.max_err, frac)
                if frac < 0.25:
                    ref_t, ref_r = t, row
            if self.anchor_r and self.anchor_r[-1] == row:
                continue
            self.anchor_t.append(t)
            self.anchor_r.append(row)
        # the tick the rows really advance at, end to end (driver ticks jitter, and the
        # refined value can be off by a fraction of a percent: minutes of song add that up)
        if len(self.anchor_r) > 1 and self.anchor_r[-1] > 0:
            tick = float(np.polyfit(self.anchor_r, self.anchor_t, 1)[0])
            if abs(tick / unit - 1) < 0.05:
                self.tick = tick
        self.unit = self.tick * merge

    def ticks(self, t):
        i = bisect.bisect_right(self.anchor_t, t) - 1
        if i < 0:
            return int(round((t - self.anchor_t[0]) / self.tick))
        return self.anchor_r[i] + int(round((t - self.anchor_t[i]) / self.tick))

    def __call__(self, t):
        r = self.ticks(t)
        return r if self.merge == 1 else int(math.floor(r / self.merge + 0.5))


# --------------------------------------------------------------------------- audio helpers

def resample(x, ratio):
    """Band-limited resample by ratio (out_rate / in_rate) with a windowed sinc."""
    n_out = int(len(x) * ratio)
    if n_out <= 0:
        return np.zeros(0)
    cutoff = min(1.0, ratio) * 0.95
    half = 16
    pos = np.arange(n_out) / ratio
    base = np.floor(pos).astype(int)
    out = np.zeros(n_out)
    xp = np.concatenate([np.zeros(half + 1), x, np.zeros(half + 2)])
    for k in range(-half, half + 1):
        idx = base + k
        d = pos - idx
        w = cutoff * np.sinc(cutoff * d) * (0.5 + 0.5 * np.cos(np.pi * np.clip(d / (half + 1), -1, 1)))
        out += xp[idx + half + 1] * w
    return out


def to_s8(x, peak=None):
    peak = peak or (np.abs(x).max() or 1.0)
    return np.clip(np.round(x / peak * 127), -127, 127).astype(np.int8)


class Instrument:
    def __init__(self, name):
        self.name = name
        self.data = np.zeros(0, dtype=np.int8)
        self.loop_start = 0
        self.loop_len = 0
        self.finetune = 0
        self.transpose = 0           # MOD index = round(midi) - transpose
        self.offset = 0.0            # fractional semitone baked into the sample
        self.peak = 1.0              # linear peak of the source before normalising
        self.number = 0

    def mod_index(self, midi):
        return int(round(midi - self.offset)) - self.transpose


def choose_transpose(midis, ref_index=REF_IDX, extended=False):
    """Transpose so the median note sits near ref_index and all notes fit in range.
    extended: use the whole period table (NinjaTracker+ plays it) rather than trying
    ProTracker's classic three octaves first."""
    lo, hi = min(midis), max(midis)
    med = int(round(float(np.median(midis))))
    tr = med - ref_index
    ranges = ((PT_LO, PT_HI), (0, len(PERIODS) - 1))
    for lo_lim, hi_lim in ranges[1:] if extended else ranges:
        if hi - lo <= hi_lim - lo_lim:
            if lo - tr < lo_lim:
                tr = lo - lo_lim
            if hi - tr > hi_lim:
                tr = hi - hi_lim
            return tr, lo_lim == PT_LO
    return lo, False


def is_chaotic(wave, settle, period, native):
    """True if the rendered note does not repeat at its loop length (noise-like FM)."""
    p = int(round(period))
    start = max(settle, int(0.03 * native))
    m = max(p, int(0.02 * native))
    if p < 2 or start + p + m > len(wave):
        return False
    a, b = wave[start:start + m], wave[start + p:start + p + m]
    den = math.sqrt(float(np.dot(a, a)) * float(np.dot(b, b)))
    return den > 1e-9 and float(np.dot(a, b)) / den < 0.9


def hf_fraction(patch, midi, clock):
    """Share of a patch's energy above 6 kHz in its first 80 ms at the given note."""
    fnum, blk = ym2203.fnum_for(midi_to_hz(midi), clock)
    native = clock / 72.0
    w, _ = ym2203.render(patch, fnum, blk, int(0.08 * native),
                         ratios=[patch.ratio(i) for i in range(4)],
                         noise_freq=patch.nfreq if patch.noise else None)
    sp = np.abs(np.fft.rfft(w * np.hanning(len(w)))) ** 2
    f = np.fft.rfftfreq(len(w), 1 / native)
    return float(sp[f > 6000].sum() / (sp.sum() + 1e-12))


def release_curve(patch, midi, clock, on_s, step_s, seconds=1.0):
    """How an FM note fades after key-off: amplitude every step_s seconds from the key-off,
    relative to the note's loudest point while keyed on (what its sample is scaled to)."""
    fnum, blk = ym2203.fnum_for(midi_to_hz(midi), clock)
    native = clock / 72.0
    on = max(2, int(on_s * native))
    total = on + int(seconds * native)
    w, _ = ym2203.render(patch, fnum, blk, total, key_off_at=on,
                         ratios=[patch.ratio(i) for i in range(4)],
                         noise_freq=patch.nfreq if patch.noise else None)
    win = max(16, int(0.005 * native))
    rms = lambda a: float(np.sqrt(np.mean(a * a))) if len(a) else 0.0
    # loudest point of the sustained sound (the sample is normalised to its peak)
    hold, _ = ym2203.render(patch, fnum, blk, int(0.3 * native),
                            ratios=[patch.ratio(i) for i in range(4)],
                            noise_freq=patch.nfreq if patch.noise else None)
    ref = max(rms(hold[i:i + win]) for i in range(0, len(hold) - win, win)) or 1.0
    out = []
    k = 0
    while True:
        a = on + int(k * step_s * native)
        if a + win > total:
            break
        out.append(rms(w[a:a + win]) / ref)
        k += 1
    return out


def build_fm_instrument(name, patch, midis, tuning, clock, header_seconds, ref_index):
    inst = Instrument(name)
    # bright patches (FM snares, hats, metallic tones) lose their top end at the default
    # rate; sample those at the drum rate instead
    # (over the whole period table, so a wide note range does not pull the rate back down)
    bright = ref_index < DRUM_IDX and hf_fraction(patch, float(np.median(midis)) + tuning, clock) > 0.02
    if bright:
        ref_index = DRUM_IDX
        inst.name += ' bright'
    inst.transpose, _ = choose_transpose(midis, ref_index, extended=bright)
    ref_midi = int(round(float(np.median(midis))))
    ref_idx = ref_midi - inst.transpose
    rate = idx_rate(ref_idx)
    freq = midi_to_hz(ref_midi + tuning)
    # loop length: k cycles that land (almost) on an integer, even sample count. With
    # YM2151 DT2 an operator runs at an irrational multiple (e.g. 1.414x), so k must also
    # hold a near-whole number of that operator's cycles; its ratio is then nudged to fit.
    cyc_mult = 2 if any(o['mul'] == 0 for o in patch.ops) else 1
    ratios = [patch.ratio(i) for i in range(4)]
    best = None
    if patch.noise:
        # noise has no period: loop a long stretch of it
        L = min(4096, int(0.25 * rate)) & ~1
        best = (0.0, 0, L)
    for k in range(cyc_mult, 64 * cyc_mult + 1, cyc_mult) if not patch.noise else ():
        length = k * rate / freq
        if length > 4096:
            break
        L = int(round(length / 2)) * 2
        if L < 32:
            continue
        err = abs(L - length) / length
        err += max(abs(k * r - round(k * r)) / (k * r) for r in ratios)
        if best is None or err < best[0] - 1e-6:
            best = (err, k, L)
        if err < 0.0004:
            break
    _, k, L = best
    if k:
        freq = k * rate / L                   # retune slightly so the loop is exact
        ratios = [round(k * r) / k for r in ratios]
    fnum, blk = ym2203.fnum_for(freq, clock)
    native = clock / 72.0
    n = int((header_seconds + 3.0 * L / rate + 0.02) * native)
    wave, settle = ym2203.render(patch, fnum, blk, n, ratios=ratios,
                                 noise_freq=patch.nfreq if patch.noise else None)
    # High feedback can make the waveform chaotic (noise-like: FM snares and hats).
    # Looping k cycles of that would turn it into a metallic buzz, so loop a long
    # stretch of it instead.
    if not patch.noise and is_chaotic(wave, settle, L / rate * native, native):
        L = int(0.2 * rate) & ~1
        inst.name += ' noisy'
        n = int((header_seconds + 1.5 * L / rate + 0.02) * native)
        wave, settle = ym2203.render(patch, fnum, blk, n, ratios=ratios)
    out = resample(wave, rate / native)
    ls = min(int(math.ceil(settle * rate / native)), int(header_seconds * rate))
    if ls > 0:
        ls = max(ls, L // 2)                  # room for the loop crossfade
    ls += ls & 1
    if ls + L > len(out):
        ls = max(0, len(out) - L) & ~1
    seg = out[:ls + L].copy()
    if ls >= 64 and L >= 64:
        # crossfade the loop end into the audio that precedes the loop start
        c = min(L // 2, ls)
        fade = np.linspace(0, 1, c)
        seg[ls + L - c:ls + L] = seg[ls + L - c:ls + L] * (1 - fade) + out[ls - c:ls] * fade
    inst.peak = float(np.abs(seg).max()) or 1.0
    inst.data = to_s8(seg)
    inst.loop_start, inst.loop_len = ls, L
    return inst


def build_ssg_instrument(midis, tuning):
    """Looped single-cycle square. The cycle length is picked so the notes fit the
    ProTracker period range; the leftover detune goes into the finetune."""
    lo, hi = min(midis), max(midis)
    for L in (64, 32, 16, 8):
        # index of a note: sample of L points plays midi m at rate L * f(m)
        idx = lambda m: REF_IDX + 12 * math.log2(L * midi_to_hz(m + tuning) / REF_RATE)
        if idx(hi) <= PT_HI + 0.5:
            break
    inst = Instrument('SSG square')
    exact = idx(lo) - lo                       # constant: index = midi + exact
    whole = int(round(exact))
    inst.transpose = -whole
    inst.finetune = max(-8, min(7, int(round((exact - whole) * 8))))
    wave = np.where(np.arange(L) < L // 2, 1.0, -1.0)
    inst.data = to_s8(wave, 1.0)
    inst.loop_start, inst.loop_len = 0, L
    inst.peak = 1.0
    return inst


def build_noise_instrument(key):
    """Looped SSG noise for one noise period: the 17-bit LFSR stepped at clock / (32 * NP)
    (YM2203-equivalent clock), sampled down to the reference rate. Played at REF_IDX."""
    _, period, clock = key
    step_rate = clock / (32.0 * period)
    seconds = 0.25
    n_steps = int(step_rate * seconds) + 1
    lfsr, bits = 1, np.empty(n_steps)
    for i in range(n_steps):
        bits[i] = 1.0 if lfsr & 1 else -1.0
        lfsr = (lfsr >> 1) | (((lfsr ^ (lfsr >> 3)) & 1) << 16)
    hi_rate = REF_RATE * 4
    held = bits[(np.arange(int(seconds * hi_rate)) * step_rate / hi_rate).astype(int)]
    data = resample(held, 0.25)
    inst = Instrument('SSG noise %d' % period)
    inst.data = to_s8(data)
    inst.loop_start, inst.loop_len = 0, len(inst.data) & ~1
    inst.data = inst.data[:inst.loop_len]
    inst.peak = 1.0
    return inst


def build_drum_instrument(key):
    """One-shot sample of an SSG drum hit, rendered from its register sequence."""
    _, clock, route, init, events, dur = key
    tail = 0.03                                   # let the output coupling settle
    x, rate = ssg.render(clock, dict(zip(ssg.FIELDS, init)), events, dur + tail)
    x = ssg.highpass(x, rate) * route
    out = resample(x, idx_rate(DRUM_IDX) / rate)
    fade = min(len(out), int(0.005 * idx_rate(DRUM_IDX)))
    if fade:
        out[-fade:] *= np.linspace(1, 0, fade)
    inst = Instrument('SSG drum')
    inst.peak = float(np.abs(out).max() or 1e-9)
    inst.data = to_s8(out)
    return inst


def build_pcm_instrument(vgm, key, notes):
    _, start, end, loop = key
    raw = np.frombuffer(bytes(vgm.pcm_rom[start:end]), dtype=np.uint8).astype(float) - 128.0
    # keep the trailing silence short
    nz = np.nonzero(np.abs(raw) > 2)[0]
    if len(nz):
        raw = raw[:nz[-1] + 1]
    semis = collections.Counter(12 * math.log2(n.extra / REF_RATE) for n in notes)
    best = None
    for c in np.arange(-0.5, 0.5, 0.01):
        err = sum(cnt * abs(s - c - round(s - c)) for s, cnt in semis.items())
        if best is None or err < best[0]:
            best = (err, c)
    c = best[1]
    # resample so that at REF_IDX the sample plays at REF_RATE * 2^(c/12)
    src_rate = REF_RATE * 2 ** (c / 12.0)
    data = resample(raw, REF_RATE / src_rate) if abs(c) > 0.02 else raw
    inst = Instrument('PCM %04X' % start)
    inst.peak = float(np.abs(data).max() or 1.0) / 128.0
    inst.data = to_s8(data)
    inst.offset = c
    if loop is not None and start <= loop < end:
        inst.loop_start = int((loop - start) * REF_RATE / src_rate) & ~1
        inst.loop_len = (len(inst.data) - inst.loop_start) & ~1
    inst.pcm_semis = {}
    for n in notes:
        s = 12 * math.log2(n.extra / REF_RATE)
        n.midi = REF_IDX + s           # lets mod_index() work with transpose 0
    return inst


def note_name(midi):
    return '%s%d' % (NOTE_NAMES[midi % 12], midi // 12 - 1)


def carrier_tl(patch):
    return min(patch.ops[i]['tl'] for i in patch.carriers())


def patch_distance(a, b):
    """Rough difference in sound between two FM patches (inf if structurally different)."""
    if (a.kind, a.alg, a.fb, a.noise, a.nfreq) != (b.kind, b.alg, b.fb, b.noise, b.nfreq):
        return float('inf')
    car = a.carriers()
    ta, tb = carrier_tl(a), carrier_tl(b)
    d = 0.0
    for i, (x, y) in enumerate(zip(a.ops, b.ops)):
        if x['mul'] != y['mul'] or x['dt'] != y['dt'] or x.get('dt2') != y.get('dt2'):
            return float('inf')
        if i in car:   # carrier level only matters relative to the loudest carrier
            d += abs((x['tl'] - ta) - (y['tl'] - tb))
        else:          # modulator level changes the timbre
            d += abs(x['tl'] - y['tl'])
        d += abs(min(x['ar'], 20) - min(y['ar'], 20))
        d += abs(x['d1r'] - y['d1r']) * (x['sl'] > 0 or y['sl'] > 0)
        d += abs(x['sl'] - y['sl']) + abs(x['d2r'] - y['d2r'])
    return d


def merge_patches(fm_notes, patches, limit):
    """Group patch keys whose sounds are close; returns [(representative, set(keys))]."""
    use = collections.Counter(n.inst for n in fm_notes)
    groups = []
    for k, _ in use.most_common():
        for rep, members in groups:
            if patch_distance(patches[k], patches[rep]) <= limit:
                members.add(k)
                break
        else:
            groups.append((k, {k}))
    first = {k: min(n.t for n in fm_notes if n.inst == k) for k in use}
    groups.sort(key=lambda g: min(first[k] for k in g[1]))
    return groups


# --------------------------------------------------------------------------- MOD writing

def mod_id(channels):
    if channels == 4:
        return b'M.K.'
    if channels < 10:
        return b'%dCHN' % channels
    return b'%dCH' % channels


def short_title(gd3, path):
    """A song name for the MOD's 20-character title (NinjaTracker+ keeps it): the track
    title without any "(...)" part, with the game name in front when the title is short."""
    title = gd3[0] if gd3 and gd3[0] else os.path.splitext(os.path.basename(path))[0]
    title = re.sub(r'\s*\([^)]*\)', '', title).strip() or title
    game = gd3[2] if len(gd3) > 2 else ''
    if game and len(title) < 12 and len(game) + 1 + len(title) <= 20:
        title = '%s %s' % (game, title)
    return title[:20]


def write_info(path, gd3):
    """Song.txt next to the MOD: "Music: <composer>" from the GD3 tag, which NTPPlay
    shows while the song plays (build.sh puts it on the disk with the song)."""
    author = gd3[6].strip() if len(gd3) > 6 else ''
    if author:
        with open(path, 'w') as f:
            f.write('Music: %s\n' % author.encode('ascii', 'replace').decode())


def write_mod(path, title, instruments, patterns, order, channels):
    out = bytearray()
    out += title.encode('ascii', 'replace')[:20].ljust(20, b'\0')
    for i in range(31):
        if i < len(instruments):
            ins = instruments[i]
            n = len(ins.data) + (len(ins.data) & 1)
            out += ins.name.encode('ascii', 'replace')[:22].ljust(22, b'\0')
            out += struct.pack('>H', n // 2)
            out += bytes([ins.finetune & 15, 64])
            if ins.loop_len >= 2:
                out += struct.pack('>HH', ins.loop_start // 2, ins.loop_len // 2)
            else:
                out += struct.pack('>HH', 0, 1)
        else:
            out += b'\0' * 22 + struct.pack('>H', 0) + bytes([0, 0]) + struct.pack('>HH', 0, 1)
    order = order[:128]
    out += bytes([len(order), 127])
    out += bytes(order).ljust(128, b'\0')
    out += mod_id(channels)
    for p in patterns:
        out += p
    for ins in instruments:
        d = ins.data.tobytes()
        if len(d) & 1:
            d += b'\0'
        out += d
    with open(path, 'wb') as f:
        f.write(out)


def cell_bytes(cell):
    if cell is None:
        return b'\0\0\0\0'
    idx, inst, eff, par = cell
    period = PERIODS[idx] if idx is not None else 0
    return bytes([(inst & 0xF0) | (period >> 8), period & 0xFF,
                  ((inst & 15) << 4) | (eff & 15), par & 0xFF])


NTP_CONVERTER = os.path.expanduser('~/Code/personal/6502-dev/iigs-music-start/ntpsources/ntpconverter.php')


def patch_ntp_order(path, order):
    """Write the full pattern order into an NTP made from a MOD that held only the first
    128 positions. NTP allows 255, and its order list sits between the instrument
    headers and the pattern data, which the player locates from the counts."""
    d = bytearray(open(path, 'rb').read())
    if d[:4] != b'nfc!':
        raise SystemExit('%s is not an NTP file' % path)
    ver, ntracks, ninst, olen = d[4], d[5], d[6], d[8]
    p = 9
    if ver >= 2:
        p += 1 + d[p]                         # song name
    p += ntracks * (1 + (ver >= 1) + (ver >= 2))
    for _ in range(ninst):
        p += 1 + (9 if ver >= 1 else 2) + 4
        if ver >= 2:
            p += 1 + d[p]                     # instrument name
    if bytes(d[p:p + olen]) != bytes(order[:olen]):
        raise SystemExit('unexpected NTP layout in %s; pattern order not patched' % path)
    d[8] = len(order)
    d[p:p + olen] = bytes(order)
    with open(path, 'wb') as f:
        f.write(d)


def make_ntp(mod_path, order, converter):
    """Run ntpconverter.php on the MOD, then restore positions past 128 in the NTP."""
    mod_dir, mod_name = os.path.split(os.path.abspath(mod_path))
    r = subprocess.run(['php', '-d', 'error_reporting=0', converter, mod_name],
                       cwd=mod_dir, capture_output=True, text=True)
    ntp = os.path.splitext(os.path.abspath(mod_path))[0] + '.ntp'
    if r.returncode or not os.path.exists(ntp):
        log(r.stdout + r.stderr)
        raise SystemExit('ntpconverter failed')
    for line in r.stdout.splitlines():
        if 'rror' in line or 'arning' in line:
            log('ntpconverter: ' + line.strip())
    if len(order) > 128:
        patch_ntp_order(ntp, order)
        log('NTP pattern order extended to all %d positions' % len(order))
    log('wrote %s (%d bytes)' % (ntp, os.path.getsize(ntp)))


# --------------------------------------------------------------------------- main

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('vgm')
    ap.add_argument('-o', '--output', help='output .mod (default: next to the input)')
    ap.add_argument('--row-div', type=int, default=1,
                    help='split each detected row into N rows (finer timing, longer song)')
    ap.add_argument('--pcm-tracks', type=int, default=8, help='max tracks for SegaPCM drums (default 8)')
    ap.add_argument('--fm-gain', type=float, default=2.0,
                    help='FM level relative to the arcade mix (default 2.0)')
    ap.add_argument('--ssg-gain', type=float, default=1.0,
                    help='SSG level relative to the arcade mix (default 1.0)')
    ap.add_argument('--pcm-gain', type=float, default=1.0,
                    help='SegaPCM drum level relative to the arcade mix (default 1.0)')
    ap.add_argument('--compress', type=float, default=0.75,
                    help='volume curve exponent: 1.0 = exact arcade balance, lower lifts quiet '
                         'voices (default 0.75)')
    ap.add_argument('--ceiling', type=float, default=98.0,
                    help='percentile of note levels mapped to full volume 64 (default 98)')
    ap.add_argument('--fm-header', type=float, default=0.3,
                    help='max seconds of FM attack kept before the sustain loop (default 0.3)')
    ap.add_argument('--no-fm-release', dest='fm_release', action='store_false',
                    help='cut FM notes at key-off instead of fading them through their release')
    ap.add_argument('--fm-ref-index', type=int, default=33,
                    help='period-table index the median FM note is sampled at; lower = smaller, '
                         'duller samples (default 33, about 13.9 kHz)')
    ap.add_argument('--merge', type=float, default=4.0,
                    help='merge FM patches whose settings differ by at most this much (0 = never)')
    ap.add_argument('--title', help='song name (20 characters, shown in NTPPlay); default: '
                                     'from the VGM tags')
    ap.add_argument('--ntp', action='store_true',
                    help='also run ntpconverter.php to write the .ntp next to the .mod; needed for '
                         'songs over 128 pattern positions (the NTP holds up to 255)')
    ap.add_argument('--ntpconverter', default=NTP_CONVERTER, help='path to ntpconverter.php')
    ap.add_argument('--ssg-drums', choices=('auto', 'off'), default='auto',
                    help='auto: SSG channels that play noise become sampled drum hits (default); '
                         'off: convert them as square and noise notes')
    ap.add_argument('--no-ssg', action='store_true')
    ap.add_argument('--no-pcm', action='store_true')
    ap.add_argument('--no-fm', action='store_true')
    opts = ap.parse_args()

    vgm = Vgm(opts.vgm)
    title = (vgm.gd3[0] if vgm.gd3 and vgm.gd3[0] else os.path.splitext(os.path.basename(opts.vgm))[0])
    if len(vgm.gd3) > 4 and vgm.gd3[4]:
        title = '%s - %s' % (vgm.gd3[4], title)
    log('song: %s, %.1f s' % (title, vgm.end_time / 44100))
    mod_title = opts.title[:20] if opts.title else short_title(vgm.gd3, opts.vgm)

    fm_notes, fm_patches, ssg_notes, pcm_notes = extract(vgm, opts)
    if opts.no_fm:
        fm_notes = []
    if opts.no_ssg:
        ssg_notes = []
    if opts.no_pcm:
        pcm_notes = []
    log('notes: FM %d (%d patches), SSG %d, PCM %d' % (len(fm_notes), len(set(n.inst for n in fm_notes)),
                                                     len(ssg_notes), len(pcm_notes)))

    # ---- timing grid
    voices = collections.defaultdict(list)
    for n in fm_notes + ssg_notes:
        voices[n.voice].append(n.t)
    voices['pcm'] = [n.t for n in pcm_notes]
    base_unit = estimate_unit(list(voices.values())) / opts.row_div
    all_t = [n.t for n in fm_notes + ssg_notes + pcm_notes]

    def pick_tempo(unit):
        best = None
        for speed in range(1, 16):
            bpm = 2.5 * speed * 44100 / unit
            if 32 <= bpm <= 255:
                err = abs(round(bpm) - bpm) / bpm
                if best is None or err < best[0] - 1e-4:
                    best = (err, speed, int(round(bpm)))
        return best

    # rows faster than BPM 255 at speed 1 allows (about 102 rows/s) are merged in pairs
    # (or more), so the song keeps its timing at a coarser grid
    for merge in range(1, 9):
        row_of = RowMap(all_t, base_unit, merge)
        unit = row_of.unit
        best = pick_tempo(unit)
        # the pattern list holds at most 255 positions of 64 rows (the NTP plays them all,
        # a MOD the first 128); a longer song needs longer rows
        fits = row_of(vgm.end_time) < 255 * 64
        if best and fits:
            break
    if not best:
        raise SystemExit('no MOD tempo fits a row of %.1f samples' % unit)
    if merge > 1:
        log('note: rows merged %d to 1 (%.0f rows/s -> %.0f): %s' % (
            merge, 44100 * merge / unit, 44100 / unit,
            'the song is too long for 255 NTP positions at the finer grid'
            if pick_tempo(base_unit * (merge - 1)) else 'the finer grid is faster than a MOD can play'))
    log('row = %.2f samples (%.2f ms, %.2f rows/s), largest snap %.2f rows'
        % (unit, unit / 44.1, 44100 / unit, row_of.max_err))
    _, speed, bpm = best
    log('MOD speed %d, BPM %d (tempo error %.2f%%)' % (speed, bpm, best[0] * 100))
    # the MOD plays a row in 2.5 * speed / BPM s, which rounding leaves a little off the
    # song's row: place notes by the played length, so the error never adds up (a row is
    # dropped or repeated now and then instead)
    played = 2.5 * speed * 44100 / bpm
    if abs(played / unit - 1) > 1e-5:
        grid_map, scale = row_of, unit / played
        row_of = lambda t: int(math.floor(grid_map(t) * scale + 0.5))

    # ---- tuning: common cents offset of the FM / SSG notes against equal temperament
    def tuning_of(notes):
        if not notes:
            return 0.0
        fr = np.array([n.midi - round(n.midi) for n in notes])
        return float(np.angle(np.exp(2j * np.pi * fr).mean()) / (2 * np.pi))
    tune = {c: tuning_of([n for n in fm_notes + ssg_notes if n.chip == c]) for c in ('opn', 'opna', 'opm', 'ssg')}
    log('tuning offset: %s' % ', '.join('%s %+.0f cents' % (name, tune[c] * 100)
                                        for c, name in (('opn', 'YM2203 FM'), ('opna', 'YM2608 FM'), ('ssg', 'SSG'),
                                                        ('opm', 'YM2151'))
                                        if any(n.chip == c for n in fm_notes + ssg_notes)))
    # YM2151 noise has no pitch: play every noise note at one fixed note
    for n in fm_notes:
        if fm_patches[n.inst].noise:
            n.midi, n.legato = 60 + tune[n.chip], []
    for n in fm_notes + ssg_notes:
        n.midi = {'noise': REF_IDX, 'drum': DRUM_IDX}.get(n.chip) or int(round(n.midi - tune[n.chip]))
    for n in fm_notes:
        lg, cur = [], n.midi
        for t, m in n.legato:
            m = int(round(m - tune[n.chip]))
            if m != cur and row_of(t) > row_of(n.t):
                lg.append((t, m))
                cur = m
        n.legato = lg

    # ---- instruments
    instruments = []
    inst_of = {}
    groups = merge_patches(fm_notes, fm_patches, opts.merge)
    fm_gain_of = {}
    for gi, (rep, members) in enumerate(groups):
        notes = [n for n in fm_notes if n.inst in members]
        midis = [n.midi for n in notes] + [m for n in notes for _, m in n.legato]
        p = fm_patches[rep]
        name = ('FM %d alg%d' % (gi + 1, p.alg)) + (' noise' if p.noise else '')
        clock = {'opn': vgm.ym2203_clock, 'opna': vgm.ym2608_clock / 2.0,
                 'opm': ym2151.renderer_clock(vgm.ym2151_clock)}[p.kind]
        chip = notes[0].chip
        log('rendering %s from %d patch variant(s), %d notes, %s..%s' % (
            name, len(members), len(notes), note_name(min(midis)), note_name(max(midis))))
        ins = build_fm_instrument(name, fm_patches[rep], midis, tune[chip], clock,
                                  opts.fm_header, opts.fm_ref_index)
        instruments.append(ins)
        rep_tl = carrier_tl(fm_patches[rep])
        for k in members:
            inst_of[k] = ins
            fm_gain_of[k] = 2 ** (-(carrier_tl(fm_patches[k]) - rep_tl) / 8.0)
    tone_notes = [n for n in ssg_notes if n.chip == 'ssg']
    if tone_notes:
        ins = build_ssg_instrument([n.midi for n in tone_notes], tune['ssg'])
        instruments.append(ins)
        inst_of['ssg'] = ins
    for key in sorted(set(n.inst for n in ssg_notes if n.chip == 'noise')):
        ins = build_noise_instrument(key)
        instruments.append(ins)
        inst_of[key] = ins
    # SSG drum hits: one sample per distinct hit; if there are too many, the rarest share
    # the sample of the most similar common hit
    drum_notes = [n for n in ssg_notes if n.chip == 'drum']
    pcm_count = len(set(n.inst for n in pcm_notes))
    if drum_notes:
        use = collections.Counter(n.inst for n in drum_notes)
        budget = max(1, 31 - len(instruments) - pcm_count)
        # first merge hits that step through the same states with only tick-timing
        # differences, then map what is left to the nearest kept hit
        coarse = lambda k: (k[3], tuple(e[1:] for e in k[4]))
        if len(use) > budget:
            best = {}
            for k, c in use.most_common():
                best.setdefault(coarse(k), k)
            merged = collections.Counter()
            for k, c in use.items():
                merged[best[coarse(k)]] += c
        else:
            best, merged = None, use
        keep = [k for k, _ in merged.most_common(budget)]
        sim = lambda a, b: (a[3][2:4] != b[3][2:4], abs(a[5] - b[5]), abs(len(a[4]) - len(b[4])))
        alias = {}
        for k in use:
            k2 = best[coarse(k)] if best else k
            alias[k] = k2 if k2 in keep else min(keep, key=lambda c: sim(k2, c))
        use = merged
        if len(alias) > len(keep):
            log('note: %d distinct SSG drum hits share %d samples' % (len(alias), len(keep)))
        for n in drum_notes:
            n.inst = alias[n.inst]
        for i, k in enumerate(sorted(keep, key=lambda k: -use[k])):
            ins = build_drum_instrument(k)
            ins.name = 'SSG drum %d (%dx)' % (i + 1, use[k])
            instruments.append(ins)
            inst_of[k] = ins
        log('SSG drums: %d hits, %d samples' % (len(drum_notes), len(keep)))
    pcm_keys = sorted(set(n.inst for n in pcm_notes), key=lambda k: k[1])
    for key in pcm_keys:
        ins = build_pcm_instrument(vgm, key, [n for n in pcm_notes if n.inst == key])
        instruments.append(ins)
        inst_of[key] = ins
    if len(instruments) > 31:
        raise SystemExit('%d instruments needed; a MOD holds 31' % len(instruments))
    for i, ins in enumerate(instruments):
        ins.number = i + 1
    # FM / SSG instruments were rendered at exact tuning, so note indices use the rounded midi
    for ins in instruments:
        if not ins.name.startswith('PCM'):
            ins.offset = 0.0

    # ---- levels -> MOD volumes
    # Output levels as MAME mixes the Sega Hang-On / Space Harrier board (segahang.cpp):
    # YM2203 FM (14-bit per carrier, /32768) routed at 0.37, each SSG channel routed at
    # 0.13 (ymfm amplitude table, unipolar square), SegaPCM (sample * volume / 32768) at 1.0.
    # YM2151 follows the Out Run board (segaorun.cpp): routed at 0.43, SegaPCM at 1.0.
    # YM2608 follows the PC-88 (pc8801.cpp): FM at 0.75, SSG at 0.25.
    fm_route = {'opn': 0.37, 'opna': 0.75, 'opm': 0.43}
    ssg_table = (0, 32, 78, 141, 178, 222, 262, 306, 369, 441, 509, 585, 701, 836, 965, 1112,
                 1334, 1595, 1853, 2146, 2576, 3081, 3576, 4135, 5000, 6006, 7023, 8155, 9963,
                 11976, 14132, 16382)
    ssg_amp = lambda v, route: 0.0 if v == 0 else ssg_table[min(31, v * 2 + 1)] / 32768.0 / 2 * route

    def level(n, vol=None):
        ins = inst_of[n.inst]
        if n.chip in fm_route:
            return ins.peak * 0.25 * fm_route[n.chip] * opts.fm_gain * fm_gain_of[n.inst]
        if n.chip == 'drum':
            return ins.peak * opts.ssg_gain
        if n.chip in ('ssg', 'noise'):
            return ssg_amp(vol if vol is not None else n.vols[0][1], SSG_ROUTE[n.voice]) * opts.ssg_gain
        return n.level * 127 * ins.peak * 128 / 32768.0 * opts.pcm_gain
    levels = [level(n) for n in fm_notes + ssg_notes + pcm_notes]
    # the loudest few hits may clip to 64 so they don't push everything else down
    top = float(np.percentile(levels, opts.ceiling)) if levels else 1.0
    vol64 = lambda lv: max(1, min(64, int(round(64 * (lv / top) ** opts.compress)))) if lv > 0 else 0

    # ---- track layout
    tracks = []                                   # list of (label, voice ids)
    for ch in range(3):
        if any(n.voice == ch for n in fm_notes):
            tracks.append(('FM %d' % (ch + 1), ch))
    for ch in range(6):
        if any(n.voice == 40 + ch for n in fm_notes):
            tracks.append(('OPNA %d' % (ch + 1), 40 + ch))
    for ch in range(8):
        if any(n.voice == 20 + ch for n in fm_notes):
            tracks.append(('OPM %d' % (ch + 1), 20 + ch))
    for base in (3, 46, 13, 56):
        for ch in range(3):
            if any(n.voice == base + ch for n in ssg_notes):
                kind = ''
                if base in (13, 56):
                    kind = ' drums' if any(n.voice == base + ch and n.chip == 'drum' for n in ssg_notes) else ' noise'
                tracks.append(('SSG %s%s' % ('ABC'[ch], kind), base + ch))
    first_pcm = len(tracks)

    end_row = row_of(vgm.end_time)
    # notes struck as the VGM ends belong to the next time round the loop, which the start
    # of the song already plays; kept, they would get a pattern of their own and ring
    # through it before the song restarts
    late = [n for n in fm_notes + ssg_notes + pcm_notes if row_of(n.t) >= end_row]
    if late:
        log('note: %d note(s) start at the end of the VGM; dropped' % len(late))
        fm_notes = [n for n in fm_notes if row_of(n.t) < end_row]
        ssg_notes = [n for n in ssg_notes if row_of(n.t) < end_row]
        pcm_notes = [n for n in pcm_notes if row_of(n.t) < end_row]
    total_rows = max([row_of(n.t) + 1 for n in fm_notes + ssg_notes + pcm_notes] + [end_row])
    total_rows = (total_rows + 63) // 64 * 64

    # PCM voice allocation. NinjaTracker+ gives a looped or streamed track two of the DOC's
    # 32 oscillators and keeps one for its timer, so an NTP has room for 15 tracks
    pcm_limit = opts.pcm_tracks
    if opts.ntp and len(tracks) + pcm_limit > 15:
        pcm_limit = max(1, 15 - len(tracks))
        log('note: %d PCM tracks so the NTP fits the DOC\'s oscillators (15 tracks in all)' % pcm_limit)
    pcm_sorted = sorted(pcm_notes, key=lambda n: (n.t, -n.level))
    slots = []                                    # per pcm track: [last_note, end_row]
    pcm_track_of = {}
    steals = 0
    for n in pcm_sorted:
        r, e = row_of(n.t), max(row_of(n.t) + 1, row_of(n.t_end))
        same_row = [i for i, s in enumerate(slots) if s[0] and row_of(s[0].t) == r]
        dup = [i for i in same_row if slots[i][0].inst == n.inst]
        if dup:
            continue                              # same sample, same row: keep the louder one
        cand = [i for i, s in enumerate(slots) if s[0].inst == n.inst and i not in same_row]
        if not cand:
            cand = [i for i, s in enumerate(slots) if s[1] <= r and i not in same_row]
        if not cand and len(slots) < pcm_limit:
            slots.append([None, 0])
            cand = [len(slots) - 1]
        if not cand:
            free = [i for i in range(len(slots)) if i not in same_row]
            if not free:
                steals += 1
                continue
            cand = [min(free, key=lambda i: slots[i][1])]
            steals += 1
        i = cand[0]
        slots[i] = [n, e]
        pcm_track_of[id(n)] = i
    for i in range(len(slots)):
        tracks.append(('PCM %d' % (i + 1), 'pcm%d' % i))
    if steals:
        log('note: %d drum hits overlapped and were cut or dropped (raise --pcm-tracks to keep more)' % steals)
    nch = len(tracks)
    nch_mod = nch + (nch & 1) if nch > 8 else nch
    log('tracks: %s' % ', '.join(t[0] for t in tracks))

    grid = [[None] * total_rows for _ in range(nch_mod)]
    collisions = 0

    def put(tr, row, cell, force=False):
        nonlocal collisions
        if row < 0 or row >= total_rows:
            return False
        if grid[tr][row] is not None and not force:
            collisions += 1
            return False
        grid[tr][row] = cell
        return True

    def put_effect(tr, row, eff, par):
        if 0 <= row < total_rows:
            c = grid[tr][row]
            if c is None:
                grid[tr][row] = (None, 0, eff, par)
            elif c[2] == 0 and c[3] == 0:
                grid[tr][row] = (c[0], c[1], eff, par)

    track_index = {v: i for i, (_, v) in enumerate(tracks)}
    out_of_range = 0

    def note_cell(ins, midi, vol):
        nonlocal out_of_range
        idx = ins.mod_index(midi)
        if idx < 0 or idx >= len(PERIODS):
            out_of_range += 1
            log('  out of range: %s midi %s -> index %d' % (ins.name, midi, idx))
            idx = max(0, min(len(PERIODS) - 1, idx))
        return (idx, ins.number, 0xC, vol)

    # FM + SSG: later notes on the same row win (the earlier one would be inaudible)
    for n in sorted(fm_notes + ssg_notes, key=lambda n: n.t):
        tr = track_index[n.voice]
        ins = inst_of[n.inst]
        r = row_of(n.t)
        if n.chip not in ('ssg', 'noise', 'drum'):
            put(tr, r, note_cell(ins, n.midi, vol64(level(n))), force=True)
            for t, m in n.legato:
                rr = row_of(t)
                if rr < row_of(n.t_end):
                    idx = ins.mod_index(m)
                    if 0 <= idx < len(PERIODS):
                        put(tr, rr, (idx, 0, 0x3, 0xFF))
        else:
            put(tr, r, note_cell(ins, n.midi, vol64(level(n))), force=True)
            for t, v in n.vols[1:]:
                rr = row_of(t)
                if rr > r:
                    put_effect(tr, rr, 0xC, vol64(level(n, v)))
    # FM key-off: the note keeps sounding through its release. Patches whose release is
    # over within a row or two are cut; slower ones fade out with a volume per row.
    release_of = {}
    step_s = unit / 44100.0

    def release(n):
        on = max(0.005, round((n.t_end - n.t) / 44100.0, 2))
        key = (n.inst, min(on, 0.3))
        if key not in release_of:
            p = fm_patches[n.inst]
            clock = {'opn': vgm.ym2203_clock, 'opna': vgm.ym2608_clock / 2.0,
                     'opm': ym2151.renderer_clock(vgm.ym2151_clock)}[p.kind]
            midi = float(np.median([m.midi for m in fm_notes if m.inst == n.inst])) + tune[n.chip]
            c = release_curve(p, midi, clock, key[1], step_s)
            release_of[key] = c if len(c) > 2 and c[2] > 0.1 else None
        return release_of[key]

    faded = 0
    # note ends: cut when nothing new starts on that row
    for n in fm_notes + ssg_notes:
        tr = track_index[n.voice]
        r_end = row_of(n.t_end)
        if not ((n.chip in ('ssg', 'noise') or n.cut) and row_of(n.t) < r_end < total_rows
                and grid[tr][r_end] is None):
            continue
        curve = release(n) if n.chip in fm_route and opts.fm_release else None
        if curve is None:
            grid[tr][r_end] = (None, 0, 0xC, 0)
            continue
        faded += 1
        last = None
        for k, ratio in enumerate(curve):
            rr = r_end + k
            if rr >= total_rows or (grid[tr][rr] is not None and grid[tr][rr][0] is not None):
                break                          # the next note takes over
            v = vol64(level(n) * ratio)
            if v != last:
                put_effect(tr, rr, 0xC, v)
                last = v
            if v == 0:
                break
        else:
            if rr + 1 < total_rows and grid[tr][rr + 1] is None:
                grid[tr][rr + 1] = (None, 0, 0xC, 0)
    if faded:
        log('FM release: %d key-offs fade out (%d slow-release patch lengths)' % (
            faded, sum(1 for c in release_of.values() if c)))
    for n in pcm_sorted:
        if id(n) not in pcm_track_of:
            continue
        tr = first_pcm + pcm_track_of[id(n)]
        ins = inst_of[n.inst]
        put(tr, row_of(n.t), note_cell(ins, n.midi, vol64(level(n))), force=True)
    for n in pcm_sorted:
        if id(n) in pcm_track_of and n.cut:
            tr = first_pcm + pcm_track_of[id(n)]
            r_end = row_of(n.t_end)
            if row_of(n.t) < r_end < total_rows and grid[tr][r_end] is None:
                grid[tr][r_end] = (None, 0, 0xC, 0)
    if out_of_range:
        log('warning: %d notes were outside the period table and were clamped' % out_of_range)

    # tempo on row 0
    placed = []
    for eff, par in ((0xF, speed), (0xF, bpm)):
        for tr in range(nch_mod):
            c = grid[tr][0]
            if tr in placed:
                continue
            if c is None or (c[2] == 0 and c[3] == 0):
                grid[tr][0] = (c[0], c[1], eff, par) if c else (None, 0, eff, par)
                placed.append(tr)
                break
        else:
            raise SystemExit('no free effect slot on row 0 for the tempo commands')

    # end the song where the VGM ends instead of at the end of the padded pattern
    last = end_row - 1
    if 0 < last < total_rows - 1:
        for tr in range(nch_mod):
            c = grid[tr][last]
            if c is None or (c[2] == 0 and c[3] == 0):
                grid[tr][last] = (c[0], c[1], 0xD, 0) if c else (None, 0, 0xD, 0)
                break
        else:
            log('note: no free effect slot to end the song exactly; it plays %d rows of padding'
                % (total_rows - end_row))

    # ---- patterns with de-duplication
    patterns, order, seen = [], [], {}
    for p in range(total_rows // 64):
        data = bytearray()
        for row in range(p * 64, p * 64 + 64):
            for tr in range(nch_mod):
                data += cell_bytes(grid[tr][row])
        data = bytes(data)
        if data not in seen:
            seen[data] = len(patterns)
            patterns.append(data)
        order.append(seen[data])
    log('%d rows -> %d positions, %d unique patterns' % (total_rows, len(order), len(patterns)))
    if len(order) > 255 or len(patterns) > 255:
        raise SystemExit('song needs %d positions / %d patterns; an NTP allows 255' % (len(order), len(patterns)))
    if len(order) > 128:
        # The MOD keeps only the first 128 positions. ntpconverter counts patterns from the
        # highest number in those 128, so give the highest number to the pattern at position 0.
        last, first = len(patterns) - 1, order[0]
        swap = {first: last, last: first}
        order = [swap.get(x, x) for x in order]
        patterns[first], patterns[last] = patterns[last], patterns[first]
        log('note: %d positions; the MOD holds the first 128 (%.0f s)%s' % (
            len(order), 128 * 64 * unit / 44100,
            ', the NTP gets all of them' if opts.ntp else '. Add --ntp to get the whole song as an NTP'))

    out = opts.output or os.path.splitext(opts.vgm)[0] + '.mod'
    write_mod(out, mod_title, instruments, patterns, order, nch_mod)
    write_info(os.path.splitext(out)[0] + '.txt', vgm.gd3)
    sample_bytes = sum(len(i.data) for i in instruments)
    log('instruments (%d, %d bytes of sample data):' % (len(instruments), sample_bytes))
    for ins in instruments:
        log('  %2d %-22s %6d bytes, loop %s' % (ins.number, ins.name, len(ins.data),
                                               '%d+%d' % (ins.loop_start, ins.loop_len) if ins.loop_len else 'none'))
    log('note volumes (0-64) by instrument:')
    per = collections.defaultdict(list)
    for n in fm_notes + ssg_notes + pcm_notes:
        per[inst_of[n.inst].number].append(vol64(level(n)))
    for ins in instruments:
        v = sorted(per[ins.number])
        if v:
            log('  %2d %-22s median %2d, range %d-%d' % (ins.number, ins.name, v[len(v) // 2], v[0], v[-1]))
    log('wrote %s (%d channels, %d bytes)' % (out, nch_mod, os.path.getsize(out)))
    if opts.ntp:
        make_ntp(out, order, opts.ntpconverter)


if __name__ == '__main__':
    main()
