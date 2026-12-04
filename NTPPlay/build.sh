#!/bin/sh
# Build NTPPlay and put it on a ProDOS disk with one or more songs.
#
# Usage: ./build.sh [--start] [disk_image] [song.ntp ...]
#   song.ntp    any number of songs (default ../out/Test.ntp). Each is copied under a
#               ProDOS-safe name (letters/digits, at most 15 characters with .ntp);
#               NTPPlay lists them by the song name stored in the file.
#   disk_image  defaults to ../out/NTPPlay.po (created as an 800K volume /NTPPLAY)
#   --start     install NTPPlay as SYSTEM/Start on a bootable GS/OS image, so the
#               machine boots straight into it; the songs go in SYSTEM next to it
# Any .ntp files already in the target folder are replaced.
set -e
abspath() { case "$1" in /*) echo "$1" ;; *) echo "$(pwd)/$1" ;; esac; }
# paths are taken relative to where the script is run from
ARGS=""
for a in "$@"; do
    case "$a" in --*) ARGS="$ARGS
$a" ;; *) ARGS="$ARGS
$(abspath "$a")" ;; esac
done
cd "$(dirname "$0")"
MERLIN="./Merlin32-1.1"
CADIUS="./cadius"
MACROS="./macros"
APP_NAME="NTPPlay"
APP_PATH="$(pwd)/$APP_NAME"

DISK=""
START=0
SONGS=""
IFS='
'
for a in $ARGS; do
    case "$a" in
        --start) START=1 ;;
        *.ntp|*.NTP) SONGS="$SONGS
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

# remove the songs a previous build left in the folder
$CADIUS CATALOG "$DISK" | awk 'tolower($1) ~ /\.ntp$/ {print $1}' | sort -u | while read -r f; do
    $CADIUS DELETEFILE "$DISK" "$DIR/$f" >/dev/null 2>&1 || true
done

echo "$SONGS" | while read -r song; do
    [ -n "$song" ] || continue
    base=$(basename "$song" | sed 's/\.[nN][tT][pP]$//; s/[^A-Za-z0-9]//g' | cut -c1-11)
    case "$base" in [A-Za-z]*) ;; *) base="S$base" ;; esac
    base=$(echo "$base" | cut -c1-11)
    name="$base"; n=1
    while [ -e "$TMP/$name.ntp#060000" ]; do name="$(echo "$base" | cut -c1-10)$n"; n=$((n + 1)); done
    cp "$song" "$TMP/$name.ntp#060000"
    $CADIUS ADDFILE "$DISK" $DIR "$TMP/$name.ntp#060000" >/dev/null
    echo "    $song -> $DIR/$name.ntp"
done

echo "==> Done."
