# AGENTS.md

Guide for coding agents working on vgm2ntp: how to build and test it, and how to add sound chips
or output formats. Read [README.md](README.md) and [vgm2mod/README.md](vgm2mod/README.md) first
for what the tools do and their options.

## What is here

| Path | What it is |
|---|---|
| `vgm2mod/vgm2mod.py` | The converter: VGM/VGZ in, multi-channel ProTracker MOD out, then NTP via `--ntp` |
| `vgm2mod/ym2203.py` | OPN FM model (also used for YM2608 FM and, at a scaled clock, YM2151) |
| `vgm2mod/ym2151.py` | OPM patch decoding, DT2 ratios, KC/KF pitch |
| `vgm2mod/ssg.py` | One-channel SSG (AY-3-8910 style) emulator for SSG drum hits |
| `vgm2mod/modpreview.py` | Renders a MOD to WAV (`--only` picks tracks), for checking results |
| `NTPPlay/` | GS/OS app (Merlin32 65816 assembly): lists `.ntp` files in its folder and plays them |
| `NTPPlay/NTP.Player.s` | NinjaForce's NinjaTracker+ player, linked as a relocatable segment |

Pipeline: VGM register writes → `Vgm.events` → `extract()` turns them into `Note`s per voice and
collects FM patches → each patch (or SSG drum hit, PCM sample) is rendered once into an
`Instrument` sample → notes are placed on a row grid (`RowMap`) as MOD cells → `write_mod` →
`ntpconverter.php` (NinjaForce, not in this repo) makes the NTP → `patch_ntp_order` restores
order lists longer than 128.

## Prerequisites

- Python 3 with numpy (the converter). PIL is handy for drawing spectrograms; matplotlib is not
  installed on the author's machine.
- PHP and `ntpconverter.php` for `--ntp` (path in `NTP_CONVERTER`, override with
  `--ntpconverter`).
- For NTPPlay: `Merlin32-1.1`, `cadius` and `macros/` next to `NTPPlay/build.sh` (not in the
  repo; see README).
- For reference audio: libvgm's `vgm2wav`. It needs stub definitions of Modizer globals to
  link (for example `m_voice_ChipID` initialised to -1); build it outside the repo.

## Build

```bash
python3 vgm2mod/vgm2mod.py Song.vgz -o out/Song.mod --ntp      # MOD + NTP
NTPPlay/build.sh out/NTPPlay.po out/Song.ntp                    # 800K disk with NTPPlay + song
NTPPlay/build.sh --start out/NTPPlayBoot.hdv out/*.ntp          # bootable GS/OS image -> song list
```

`out/`, `*.vgz` and `*.vgm` are git-ignored: never commit songs or disk images.
`--start` needs an existing bootable GS/OS hard disk image (volume `/GSHARDDRIVE` in the
author's setup); it installs NTPPlay as `SYSTEM/Start`.

## Test

There is no unit-test suite. Changes are checked by comparing against the real chip's output.

1. **Reference audio.** Render the VGM with libvgm: `vgm2wav Song.vgz ref.wav`. To judge one part,
   make a filtered VGM first: drop the key-on writes (register 0x28) of the other FM channels,
   zero the SSG volumes (registers 8–10), and drop SegaPCM writes (command 0xC0). Then render it.
   Clear the loop offset (header 0x1C) so the render ends.
2. **Our audio.** `python3 vgm2mod/modpreview.py out/Song.mod --rate 44100 --only 1,2,3 -o mod.wav`.
3. **Compare.**
   - Pitch: chroma similarity at a 0-semitone shift should stay above about 0.93.
   - Timing: onset lag should be 0 ms. Space Harrier reads a constant +46 ms against the
     filtered references.
   - Tone: band levels and harmonic profiles.
   - Loudness: envelopes over time.
   - Spectrograms are worth looking at as images.
   - **Watch out:** `modpreview` and simple WAV loaders that normalise to peak make levels
     incomparable between files. For level and balance questions, use raw samples: call
     `modpreview.render()` from Python and read the WAVs without normalising.
4. **Regression songs.** The author's test files are Test.vgz (Space Harrier, YM2203 + SegaPCM),
   Test2.vgz (Out Run, YM2151 + SegaPCM), PleasureOfTension.vgz (YM2608), Theme of Snatcher
   (YM2608 with SSG drums and FM drums) and After Burner II (YM2151 + SegaPCM, 5 minutes: needs
   row merging and the 15-track cap). They are not in the repo. Reconvert all of them after a
   change. Check that they still convert, that pitch and timing hold, and that NTP sizes stay
   reasonable: the DOC has 64 KB of sound RAM, and the rest is streamed.
5. **On the IIgs (MAME).** Ask the user before running MAME. The author works on the same screen,
   and a run without `-window` takes it over. Always pass
   `-window -nomaximize -nodebug`. Keep runs short; `-nothrottle -sound none` is fine for
   screenshots and `-wavwrite`.
   ```bash
   cd ~/Code/personal/mame && ./appulator apple2gs -window -nomaximize -nodebug -ramsize 8M \
     -sl7 cffa2 -hard1 /path/NTPPlayBoot.hdv -autoboot_script script.lua
   ```
   An autoboot Lua script can post keys (`manager.machine.natkeyboard:post('1')`) and take
   snapshots (`manager.machine.video:snapshot()`) at set emulated times. Allow about 45 s for
   GS/OS to boot. Natural-keyboard posts do not reach the Finder, so test from the boot image.

## Adding a sound chip

Work through these in order. YM2151 (`ym2151.py`, `'opm'`) and YM2608 (`OpnaPatch`, `'opna'`)
are the worked examples.

1. **Parse it.** In `Vgm.__init__`, read the chip's clock from its VGM header offset, and turn its
   write command into events `(t, '<chip>', reg, value)`. Fold a second port into the register
   number (YM2608 port 1 is `reg | 0x100`). Data blocks (0x67) are already kept for PCM chips.
   Unsupported chips are listed in the header check; remove yours from that list.
2. **Model the sound.**
   - FM chips need a patch class with `key()`, `carriers()`, `ratio(i)`, `kind`, `pan` and
     `noise`, plus a pitch function. Reuse `ym2203.render` when the operator and envelope model
     matches, scaling the clock to the native rate as `ym2151.renderer_clock` does. Otherwise
     write a renderer that returns `(samples, settle_index)` with the same meaning. Settle must
     not be reported while an audible operator is still decaying, or the attack is lost.
   - PSG/PCM chips need a builder like `build_ssg_instrument`, `build_drum_instrument` or
     `build_pcm_instrument`.
3. **Make notes.** In `extract()`, track key-on/off, pitch changes (legato), volume changes and
   pan, and emit `Note`s. Each FM channel gets its own voice number; pick an unused range (see the
   table below). Set `chip` to a new name. Set `cut` when key-off should end the sound; FM
   key-offs then fade through the patch's release unless `--no-fm-release`.
4. **Levels.** Add the chip's FM route to `fm_route`, or its PSG route to `SSG_ROUTE`. Take
   these from MAME's mixing for a real machine that uses the chip, and cite it in a comment.
   Update `level()` if the chip needs a new case.
5. **Track layout.** Add the chip's tracks and labels in the track-layout block (`tracks.append`).
6. **Instruments.** Make sure `merge_patches` and the instrument-building loop pick the right
   clock for the new `kind`.
7. **Document and test.** Add the chip to both READMEs, convert a song that uses it, and run the
   checks above against a libvgm reference, channel by channel.

Voice numbers in use:

| Voices | Use |
|---|---|
| 0–2 | YM2203 FM |
| 3–5 | YM2203 SSG |
| 13–15 | YM2203 SSG noise/drums |
| 10 | PCM |
| 20–27 | YM2151 |
| 40–45 | YM2608 FM |
| 46–48 | YM2608 SSG |
| 56–58 | YM2608 SSG noise/drums |

Song ends: notes that start on or after the VGM's last row are dropped: they are the next
time round the loop and would otherwise get a pattern of their own and ring through it.

Known gaps: the YM2608 rhythm unit and ADPCM-B are not converted (the converter warns), and a
dual YM2203 converts only the first chip.

## Adding an output format

The note grid (`grid[track][row]`, cells `(period_index, instrument, effect, param)`) and the
`Instrument` list (signed 8-bit `data`, `loop_start`, `loop_len`, `number`, `name`) are
format-neutral, so a new writer can start from them.

- **Another tracker format** (XM, S3M): write a sibling of `write_mod`. Mind the format's
  channel, instrument and order limits. MOD allows 128 order positions; the NTP gets up to 255
  through `patch_ntp_order`. An NTP plays at most 15 tracks (32 DOC oscillators, one for the
  player's timer, two per looped track).
- **Timing.** `RowMap` works at the driver's tick, merges ticks into rows when the MOD can't play
  them fast enough or the NTP runs out of positions, and fits the tick over the whole song.
  Notes are then placed by the row length the chosen speed/BPM actually plays. A tick that is
  off by 0.5% puts a 5-minute song seconds out of step, so check timing late in long songs, not
  only the first minute.
- **Another IIgs player:** follow `make_ntp`: convert, then patch the header fields the
  converter can't express.

Whatever the format, keep notes inside the period table (`PERIODS`, which NinjaTracker+ plays
in full). Keep samples within what the target can store: the DOC has 64 KB of sound RAM, plays
about 26 kHz with 32 oscillators, and stops at a zero sample byte.

## NinjaTracker+ and NTPPlay notes

- Song memory must be allocated with `$C008` (locked, fixed, not in special memory). Otherwise
  the Memory Manager can place it on the text page that NTPPlay draws on (seen under the Finder).
- The player's relocatable segment is padded with `ds $100` so its self-modified operands are
  never assembled as direct-page addresses. The player runs with DP = `$C000`. Keep that padding.
- Player fix: `setup_register_tables` filled `oscillator_trk_tbl` (a byte per oscillator)
  with 16-bit stores, so each store zeroed the next oscillator's entry. When ntpconverter puts
  a one-oscillator track on a lower oscillator than an earlier two-oscillator track (Out Run's
  Passing Breeze: track 11 on oscillator 17, track 9 on 18-19), that track's interrupts went
  to track 0 and the first streamed sample on it hung the player. The store is now 8-bit.
  Players built from NinjaForce's unpatched source still have the bug.
- Logo screen: with `LOGO.PIC` (from `mklogo.py`, `LOGO_LINES` = `LOGOH`) and at most
  `GFXMAX` songs, NTPPlay starts QuickDraw II and draws text through `PutChar`, which maps
  the 40-column text layout to cells under the logo (`GfxRowTop`).
- Driving scene (playing screen, logo mode only, when `LOGO.PIC`'s second spare byte is
  'S' from `mklogo.py --scene`): `SceneData` is copied over the top
  `SCENE_LINES` lines; each road line uses palette 10-13 by its depth band (`RoadSCB`),
  with colours 1-3 for grass, road and rumble and 4-15 for the car. The road moves by
  copying the next 4 palettes of `RoadPals` into 10-13 every `CYCLE_FRAMES` frames,
  from the set for the current light level. Every `SKY_FRAMES` frames the time of day
  moves on: the next of `SkyPals` (blended between key times in `mkscene.py`) goes into
  palette 9, and `RoadLight` picks the road's light level for that step, and `DrawCar` redraws the masked
  car from `SceneData` with a margin byte each side. Going back to the menu reloads
  `LOGO.PIC`. Merlin evaluates expressions left to right: write `$E19E00+320`, not
  `$E19E00+10*32`, and group with `{}`.
- Song pictures: `SongPic` looks for `NAME.pic` next to `NAME.ntp` and, if it is there, reads
  only the scene lines' pixels, their SCBs and palettes 9-15 (with `SetMarkGS`) and sets
  `SceneOn` = 2, a still picture; the play loop animates only when `SceneOn` = 1.
- Intro: `ShowIntro` prints `INTRO.TXT` (CR-ended lines, laid out by `build.sh --intro`)
  on the startup text screen, and `IntroWait` holds it 240 frames or until a key. Clear
  `KBDSTRB` first: a key left over from booting otherwise ends the wait at once.
- Byline and song info: `ShowByline` prints `BYLINE.TXT` right-aligned on the list's row 3.
  `SongInfo` prints the first line of `NAME.txt` (from `write_info` in vgm2mod: the GD3
  composer) on row 13 of the playing screen. `build.sh` removes only lower-case `.txt`
  files when cleaning a folder, so GS/OS files in SYSTEM are left alone.
- Intro sound: `IntroSound` loads `INTRO.SND` (an NTP from `mksound.py`: the clip at row 0
  of pattern 0, a pattern break after it, an empty pattern 1) like a song, plays it and
  stops when the song position reaches 1, a key is pressed, or after 600 frames.
  With `INTROSND.TXT` (`build.sh --sound-name`), `SoundEntry` lists it after the songs when
  there is a free row; its key calls `IntroSound` again from the menu.
- `NTPstop` drains pending DOC interrupts. Without that, the machine dies with "unclaimed sound
  interrupt".
- NinjaTracker+ keeps the MOD's 20-character title as the song name (`short_title`), and NTPPlay
  lists songs by it. ProDOS file names are limited to 15 characters; `build.sh` shortens them.
- Stereo: each track header byte is a DOC output channel (0–7). For two-oscillator tracks
  (looped instruments) oscillator B plays on the opposite channel to oscillator A. Re-assigning
  channels was tried and made the balance in MAME worse; don't change it without measuring.
