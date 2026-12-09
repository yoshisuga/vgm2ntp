#!/bin/sh
# Build NTPPlay and put it on a ProDOS disk with one or more songs.
#
# Usage: ./build.sh [--start] [--logo picture [--qr text] [--scene]] [disk_image] [song.ntp ...]
#   song.ntp    any number of songs (default ../out/Test.ntp). Each is copied under a
#               ProDOS-safe name (letters/digits, at most 15 characters with .ntp);
#               NTPPlay lists them by the song name stored in the file. A song.txt next
#               to the song (vgm2mod writes one with the composer) goes on the disk with
#               it, and its first line shows while the song plays.
#   song.ntp=picture.pic
#               with --logo: while this song plays, show the top of picture.pic (a $C1
#               screen, e.g. from mkpalms.py; palettes 9-15) instead of the driving
#               scene. It goes on the disk next to the song, with the same name.
#   disk_image  defaults to ../out/NTPPlay.po (created as an 800K volume /NTPPLAY)
#   --start     install NTPPlay as SYSTEM/Start on a bootable GS/OS image, so the
#               machine boots straight into it; the songs go in SYSTEM next to it
#   --logo P    show picture P (PNG, JPEG, ...) above the song list: it is converted
#               by mklogo.py to LOGO.PIC, a super hi-res screen, next to the songs
#   --intro T   show text T on the startup screen for a few seconds (word-wrapped and
#               centred; '|' starts a new paragraph); written to the disk as INTRO.TXT
#   --byline T  a line of at most 22 characters at the right of "Choose a song:",
#               e.g. a copyright; written to the disk as BYLINE.TXT
#   --sound F   play sound clip F (any format ffmpeg/afconvert reads, at most 7 s) once
#               before the song list; mksound.py makes it an NTP, put on the disk as INTRO.SND
#   --sound-name T
#               with --sound: also list the clip after the songs as T (at most 27
#               characters), to play it again from the list; written as INTROSND.TXT
#   --scene     with --logo: show the driving scene (App.Scene.s) while songs play;
#               otherwise the logo stays at the top
#   --qr T      with --logo: put a QR code for T (a URL) in the corner of that screen,
#               under "Converted by VGM2NTP" (needs macOS: made with Core Image)
# Any .ntp files (and LOGO.PIC) already in the target folder are replaced.
set -e
abspath() { case "$1" in /*) echo "$1" ;; *) echo "$(pwd)/$1" ;; esac; }
# paths are taken relative to where the script is run from
ARGS=""
PREV=""
for a in "$@"; do
    if [ "$PREV" = --qr ] || [ "$PREV" = --intro ] || [ "$PREV" = --byline ] || [ "$PREV" = --sound-name ]; then ARGS="$ARGS
$a"                                     # a URL, not a path
    else case "$a" in --*) ARGS="$ARGS
$a" ;; *=*) ARGS="$ARGS
$(abspath "${a%%=*}")=$(abspath "${a#*=}")" ;; *) ARGS="$ARGS
$(abspath "$a")" ;; esac
    fi
    PREV="$a"
done
cd "$(dirname "$0")"
MERLIN="./Merlin32-1.1"
CADIUS="./cadius"
MACROS="./macros"
APP_NAME="NTPPlay"
APP_PATH="$(pwd)/$APP_NAME"

DISK=""
START=0
SCENE=""
SOUND=""
SOUNDNAME=""
SONGS=""
LOGO=""
QR=""
INTRO=""
BYLINE=""
NEXT=""
IFS='
'
for a in $ARGS; do
    if [ "$NEXT" = logo ]; then LOGO="$a"; NEXT=""; continue; fi
    if [ "$NEXT" = qr ]; then QR="$a"; NEXT=""; continue; fi
    if [ "$NEXT" = intro ]; then INTRO="$a"; NEXT=""; continue; fi
    if [ "$NEXT" = sound ]; then SOUND="$a"; NEXT=""; continue; fi
    if [ "$NEXT" = soundname ]; then SOUNDNAME="$a"; NEXT=""; continue; fi
    if [ "$NEXT" = byline ]; then BYLINE="$a"; NEXT=""; continue; fi
    case "$a" in
        --start) START=1 ;;
        --scene) SCENE=--scene ;;
        --logo) NEXT=logo ;;
        --qr) NEXT=qr ;;
        --intro) NEXT=intro ;;
        --sound) NEXT=sound ;;
        --sound-name) NEXT=soundname ;;
        --byline) NEXT=byline ;;
        *.ntp|*.NTP|*.ntp=*|*.NTP=*) SONGS="$SONGS
$a" ;;
        *) DISK="$a" ;;
    esac
done
unset IFS
[ -n "$DISK" ] || DISK="../out/NTPPlay.po"
[ -n "$SONGS" ] || SONGS="../out/Test.ntp"

echo "==> Assembling..."
$MERLIN -V $MACROS App.s >/dev/null
rm -f error_output.txt

if [ ! -f "$DISK" ]; then
    echo "==> Creating $DISK"
    $CADIUS CREATEVOLUME "$DISK" NTPPLAY 800KB >/dev/null
fi
VOL=$($CADIUS CATALOG "$DISK" | sed -n 's|^/\([^/]*\)/.*|\1|p' | head -1)
if [ $START = 1 ]; then
    DIR=/$VOL/SYSTEM
    TARGET=Start
else
    DIR=/$VOL
    TARGET=$APP_NAME
fi

TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT

echo "==> Installing $DIR/$TARGET on $DISK"
cp "$APP_PATH" "$TMP/$TARGET#B30000"
$CADIUS DELETEFILE "$DISK" $DIR/$TARGET >/dev/null 2>&1 || true
$CADIUS ADDFILE    "$DISK" $DIR "$TMP/$TARGET#B30000" >/dev/null

# remove the songs (with their pictures and lower-case .txt info) a previous build left
$CADIUS CATALOG "$DISK" | awk 'tolower($1) ~ /\.(ntp|pic)$/ || $1 ~ /\.txt$/ {print $1}' | sort -u | while read -r f; do
    $CADIUS DELETEFILE "$DISK" "$DIR/$f" >/dev/null 2>&1 || true
done

$CADIUS DELETEFILE "$DISK" "$DIR/INTRO.TXT" >/dev/null 2>&1 || true
if [ -n "$INTRO" ]; then
    # lines of at most 36 characters, centred on the 40-column screen and in its 24 rows
    INTRO="$INTRO" OUT="$TMP/INTRO.TXT#040000" python3 -c '
import os, textwrap
lines = []
for p in os.environ["INTRO"].split("|"):
    if lines:
        lines.append("")
    p = p.strip()
    n = len(textwrap.wrap(p, 36))
    w = next(w for w in range(-(-len(p) // n), 37) if len(textwrap.wrap(p, w)) == n)
    lines += [l.center(40).rstrip() for l in textwrap.wrap(p, w)]   # even lines
lines = [""] * max(0, (22 - len(lines)) // 2) + lines
open(os.environ["OUT"], "w").write("\r".join(lines[:24]) + "\r")
'
    $CADIUS ADDFILE "$DISK" $DIR "$TMP/INTRO.TXT#040000" >/dev/null
    echo "    intro -> $DIR/INTRO.TXT"
fi

$CADIUS DELETEFILE "$DISK" "$DIR/CREDITS.TXT" >/dev/null 2>&1 || true
$CADIUS DELETEFILE "$DISK" "$DIR/INTRO.SND" >/dev/null 2>&1 || true
if [ -n "$SOUND" ]; then
    python3 mksound.py "$SOUND" "$TMP/INTRO.SND#060000"
    $CADIUS ADDFILE "$DISK" $DIR "$TMP/INTRO.SND#060000" >/dev/null
    echo "    $SOUND -> $DIR/INTRO.SND"
fi
$CADIUS DELETEFILE "$DISK" "$DIR/INTROSND.TXT" >/dev/null 2>&1 || true
if [ -n "$SOUND" ] && [ -n "$SOUNDNAME" ]; then
    [ ${#SOUNDNAME} -le 27 ] || echo "warning: sound name cut to 27 characters: $SOUNDNAME" >&2
    printf '%s\r' "$(printf '%s' "$SOUNDNAME" | cut -c1-27)" > "$TMP/INTROSND.TXT#040000"
    $CADIUS ADDFILE "$DISK" $DIR "$TMP/INTROSND.TXT#040000" >/dev/null
    echo "    sound name -> $DIR/INTROSND.TXT"
fi

$CADIUS DELETEFILE "$DISK" "$DIR/BYLINE.TXT" >/dev/null 2>&1 || true
if [ -n "$BYLINE" ]; then
    [ ${#BYLINE} -le 22 ] || echo "warning: byline cut to 22 characters: $BYLINE" >&2
    printf '%s\r' "$(printf '%s' "$BYLINE" | cut -c1-22)" > "$TMP/BYLINE.TXT#040000"
    $CADIUS ADDFILE "$DISK" $DIR "$TMP/BYLINE.TXT#040000" >/dev/null
    echo "    byline -> $DIR/BYLINE.TXT"
fi

$CADIUS DELETEFILE "$DISK" "$DIR/LOGO.PIC" >/dev/null 2>&1 || true
if [ -n "$LOGO" ]; then
    if [ -n "$QR" ]; then
        python3 mklogo.py "$LOGO" "$TMP/LOGO.PIC#C10000" --qr "$QR" $SCENE
    else
        python3 mklogo.py "$LOGO" "$TMP/LOGO.PIC#C10000" $SCENE
    fi
    $CADIUS ADDFILE "$DISK" $DIR "$TMP/LOGO.PIC#C10000" >/dev/null
    echo "    $LOGO -> $DIR/LOGO.PIC"
fi

echo "$SONGS" | while read -r song; do
    [ -n "$song" ] || continue
    pic=""
    case "$song" in *=*) pic="${song#*=}"; song="${song%%=*}" ;; esac
    base=$(basename "$song" | sed 's/\.[nN][tT][pP]$//; s/[^A-Za-z0-9]//g' | cut -c1-11)
    case "$base" in [A-Za-z]*) ;; *) base="S$base" ;; esac
    base=$(echo "$base" | cut -c1-11)
    name="$base"; n=1
    while [ -e "$TMP/$name.ntp#060000" ]; do name="$(echo "$base" | cut -c1-10)$n"; n=$((n + 1)); done
    cp "$song" "$TMP/$name.ntp#060000"
    $CADIUS ADDFILE "$DISK" $DIR "$TMP/$name.ntp#060000" >/dev/null
    echo "    $song -> $DIR/$name.ntp"
    txt="${song%.*}.txt"
    if [ -f "$txt" ]; then
        tr '\n' '\r' < "$txt" > "$TMP/$name.txt#040000"
        $CADIUS ADDFILE "$DISK" $DIR "$TMP/$name.txt#040000" >/dev/null
        echo "    $txt -> $DIR/$name.txt"
    fi
    if [ -n "$pic" ]; then
        cp "$pic" "$TMP/$name.pic#C10000"
        $CADIUS ADDFILE "$DISK" $DIR "$TMP/$name.pic#C10000" >/dev/null
        echo "    $pic -> $DIR/$name.pic"
    fi
done

echo "==> Done."
