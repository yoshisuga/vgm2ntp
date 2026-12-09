# vgm2mod

Converts a YM2203, YM2608 and/or YM2151 (+ SegaPCM) VGM/VGZ into a multi-channel ProTracker MOD.
NinjaForce's `ntpconverter.php` then turns the MOD into a NinjaTracker+ `.ntp` file for the
Apple IIgs; `--ntp` runs that step for you.

```
python3 vgm2mod/vgm2mod.py Song.vgz -o out/Song.mod --ntp   # writes out/Song.mod and out/Song.ntp
python3 vgm2mod/modpreview.py out/Song.mod                   # optional: Song.preview.wav to listen to
```

Requires Python 3 with numpy, plus PHP for the NTP step. PHP 8 prints "Deprecated"
notices from the converter; they are harmless (add `-d error_reporting=0` to hide them).

## What it does

| Source | Becomes |
|---|---|
| YM2203 FM channels 1–3 | one track each. Each FM patch is rendered once by a built-in YM2203 model (`ym2203.py`), with up to 0.3 s of attack followed by a single-cycle sustain loop. Near-identical patch variants are merged, and their level differences become note volumes. |
| YM2608 FM channels 1–6 | one track each, rendered like the YM2203 (the YM2608's FM is a YM2203 at half its clock, with a second register port). Channels panned to no speaker are dropped. |
| SSG A–C (YM2203 and YM2608) | one track each, using a looped square wave with Cxx volume changes. |
| SSG drum channels | an SSG channel that ever plays noise is treated as drums. Each hit (from the channel sounding until it goes quiet or re-attacks) is replayed through a built-in SSG emulator (`ssg.py`): tone sweeps, noise, tone+noise mixing and the hardware envelope included. It becomes a one-shot sample at ~24.8 kHz. Identical hits share a sample; if there are more than the free instrument slots, near-identical hits are merged. `--ssg-drums off` converts these channels as plain square and noise notes instead. |
| YM2151 FM channels 1–8 | one track each, rendered the same way (the YM2151's operators match the YM2203's). DT2 coarse detune is kept; channels routed to no speaker are dropped; channel 8 noise becomes a looped noise sample at a fixed pitch. |
| SegaPCM | the ROM samples themselves, unchanged apart from tuning, spread over up to 8 drum tracks (`--pcm-tracks`). The pitch (delta) of each hit becomes the note. |

Timing: the row length is found from the note-on gaps, and each note is snapped to the
nearest row, re-syncing to the grid as it goes. The row length is then fitted over the whole
song, and notes are placed by the length the MOD actually plays (speed and BPM round it), so the
song stays in step to the end: a row is dropped or repeated now and then instead of drifting.
Speed and BPM are set on row 0, and the song ends with a pattern break where the VGM ends.

Rows faster than a MOD can play (about 102 rows/s, BPM 255 at speed 1) are merged two (or more)
to one. Rows are also merged when the song would need more than 255 positions.
The converter logs the merge.

## Options

- `--title NAME`: the song name (20 characters) instead of the one made from the VGM tags.

When the VGM's GD3 tag names a composer, `Song.txt` is written next to the MOD with
`Music: <composer>`; NTPPlay shows it while the song plays.
- `--ntp`: also run `ntpconverter.php` (path set with `--ntpconverter`). Required for songs
  longer than 128 pattern positions: the MOD keeps the first 128, and the full order (up to 255)
  is written into the NTP.
- `--fm-gain / --ssg-gain / --pcm-gain`: scale a chip relative to the arcade mix (defaults 2.0 / 1.0 / 1.0).
  The base levels follow MAME's Sega drivers: YM2203 FM at 0.37 and each SSG channel at 0.13 (Hang-On),
  YM2151 at 0.43 (Out Run), YM2608 FM at 0.75 and SSG at 0.25 (PC-88), SegaPCM at 1.0.
- `--compress X`: volume curve. 1.0 keeps the exact arcade balance; lower values lift quiet voices
  (default 0.75). The converter prints each instrument's resulting note volumes.
- `--ceiling P`: percentile of note levels that maps to full volume 64 (default 98), so a few loud
  hits don't push everything else down.
- `--fm-header SEC`: how much FM attack to keep before the loop. Longer sounds better but uses more DOC RAM.
- `--no-fm-release`: cut FM notes at key-off. By default a note keeps sounding through its
  release: the converter measures each slow-release patch's fade with its FM model and writes it
  as per-row volume changes until the sound dies or the next note starts (fast releases are cut).
- `--fm-ref-index N`: sample rate the FM notes are rendered at (period-table index; 36 ≈ 16.6 kHz,
  33 ≈ 13.9 kHz default). Lower values make smaller, duller samples. Bright patches (more than 2% of
  their energy above 6 kHz: FM snares, hats, metallic leads) are sampled at ~24.8 kHz instead, using
  NinjaTracker+'s full period table, and show as `bright` in the instrument list.
- `--merge D`: how different two FM patches can be and still share one sample (0 = never merge).
- `--pcm-tracks N`: maximum number of drum tracks.
- `--row-div N`: split each row into N rows for finer timing (makes the song longer).
- `--ssg-drums auto|off`: sample SSG drum channels as one-shot hits (default) or convert them as notes.
- `--no-fm / --no-ssg / --no-pcm`: leave a chip out.

## Limits

- One sample per FM patch: key scaling, slow envelope changes after the loop point, and
  vibrato (pitch changes under ~50 cents) are lost. Larger pitch changes within a note become `3FF`.
- A MOD holds at most 31 instruments and 128 positions (about 4.4 minutes at 31 rows/s).
  With `--ntp` the NTP can hold 255 positions; the `.mod` itself then stops at position 128.
- An NTP plays at most 15 tracks: the DOC has 32 oscillators, the player keeps one, and each
  looped track takes two. With `--ntp`, the PCM drum tracks are cut down to fit (After Burner
  II's 8 FM channels leave 7), and overlapping drum hits beyond that are cut or dropped.
- YM2151 LFO (vibrato/tremolo) is not converted.
- YM2608 rhythm drums (internal ROM) and ADPCM-B samples are not converted; the converter warns when a song uses them.
- SSG drum samples can fill the 64 KB of sound RAM; ntpconverter then streams the largest samples from main memory.
- Playing on the IIgs: the NTP is about 240 KB, mostly pattern data, so load it into a
  single block of memory. Then call `NTPprepare` with X/Y pointing at it, then `NTPplay`
  (see the header of `ninjatrackerplus.s`).
