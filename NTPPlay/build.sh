#!/bin/sh
# Build NTPPlay and make a ProDOS disk with the app and the song.
#
# Usage: ./build.sh [song.ntp] [disk_image]
#   song.ntp    defaults to ../out/Test.ntp (copied onto the disk as Test.ntp)
#   disk_image  defaults to ../out/NTPPlay.po (an 800K volume named /NTPPLAY)
set -e
cd "$(dirname "$0")"
SONG="${1:-../out/Test.ntp}"
DISK="${2:-../out/NTPPlay.po}"
MERLIN="./Merlin32-1.1"
CADIUS="./cadius"
MACROS="./macros"
APP_NAME="NTPPlay"
APP_PATH="$(pwd)/$APP_NAME"

echo "==> Assembling..."
$MERLIN -V $MACROS App.s

if [ ! -f "$DISK" ]; then
    echo "==> Creating $DISK"
    $CADIUS CREATEVOLUME "$DISK" NTPPLAY 800KB >/dev/null
fi
VOL=$($CADIUS CATALOG "$DISK" | sed -n 's|^/\([^/]*\)/.*|\1|p' | head -1)

echo "==> Updating /$VOL on $DISK"
$CADIUS DELETEFILE "$DISK" /$VOL/$APP_NAME >/dev/null 2>&1 || true
$CADIUS ADDFILE    "$DISK" /$VOL "$APP_PATH" >/dev/null
TMP=$(mktemp -d)
cp "$SONG" "$TMP/Test.ntp#060000"
$CADIUS DELETEFILE "$DISK" /$VOL/Test.ntp >/dev/null 2>&1 || true
$CADIUS ADDFILE    "$DISK" /$VOL "$TMP/Test.ntp#060000" >/dev/null
rm -rf "$TMP"

$CADIUS CATALOG "$DISK" | sed -n '3,20p'
echo "==> Done."
