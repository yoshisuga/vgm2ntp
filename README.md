# vgm2ntp

Turns arcade and computer FM chip music (VGM/VGZ) into NinjaTracker+ songs that play on the
Apple IIgs's Ensoniq DOC.

- **[vgm2mod/](vgm2mod/)**: a Python converter from VGM to a multi-channel ProTracker MOD and
  then to a NinjaTracker+ `.ntp`. It supports the YM2203, YM2608 and YM2151 (FM, SSG, sampled SSG drums)
  and SegaPCM. Each FM patch is rendered once with a built-in OPN/OPM model and played back as a
  looped sample.
- **[NTPPlay/](NTPPlay/)**: a small GS/OS app that loads `Test.ntp` from its folder and plays it
  with the NinjaTracker+ player, for testing songs on a IIgs or in MAME.

```bash
python3 vgm2mod/vgm2mod.py Song.vgz -o out/Song.mod --ntp
```

See [vgm2mod/README.md](vgm2mod/README.md) for options and limits.

## Building NTPPlay

`NTPPlay/build.sh [song.ntp] [disk.po]` assembles the app and writes an 800K ProDOS disk with
the song on it. It expects these next to it (not included in this repository):

- `Merlin32-1.1`: the Merlin32 assembler
- `cadius`: Brutal Deluxe's ProDOS disk image tool
- `macros/`: `Util.Macs.s`, `Misc.Macs.s`, `EDS.GSOS.Macs.s` and `Mem.Macs.s` (GS/OS and tool call macros)

## Credits

- NinjaTracker+ player and `ntpconverter.php` are by NinjaForce. `NTPPlay/NTP.Player.s` is their
  player source, changed only to link as a relocatable segment (and padded so its self-modified
  operands stay out of direct-page addressing).
- The FM envelope, detune and noise behaviour follow MAME's ymfm and fm.cpp cores.
