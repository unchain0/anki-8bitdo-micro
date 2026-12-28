#!/bin/sh
set -eu

ROOT=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
ADDON="$ROOT/anki_8bitdo_micro"
VERSION=$(sed -n 's/.*"human_version": *"\([^"]*\)".*/\1/p' "$ADDON/manifest.json")
if [ -z "$VERSION" ]; then
    echo "Could not read human_version from manifest.json" >&2
    exit 1
fi

STAGE=$(mktemp -d)
trap 'rm -rf "$STAGE"' EXIT
cp -a "$ADDON/." "$STAGE/"
rm -rf "$STAGE/__pycache__" "$STAGE/meta.json"
find "$STAGE" -type d -name __pycache__ -prune -exec rm -rf {} +
find "$STAGE" -type f \( -name '*.pyc' -o -name '*.pyo' \) -delete
cp "$ROOT/LICENSE" "$STAGE/LICENSE"

mkdir -p "$ROOT/dist"
OUT="$ROOT/dist/anki_8bitdo_micro-$VERSION.ankiaddon"
rm -f "$OUT"
(
    cd "$STAGE"
    zip -qr "$OUT" .
)
echo "$OUT"
