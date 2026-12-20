#!/usr/bin/env bash
# Builds out/ror-phone-music-<version>.zip for Decky's "Install Plugin from URL".
set -euo pipefail
cd "$(dirname "$0")"
VERSION="$(python3 -c 'import json; print(json.load(open("package.json"))["version"])')"
STAGE="$(mktemp -d)"
trap 'rm -rf "$STAGE"' EXIT
DIR="$STAGE/ror-phone-music"
mkdir -p "$DIR" out
cp -r main.py plugin.json package.json backend dist LICENSE LICENSES THIRD_PARTY_NOTICES.md README.md "$DIR/"
find "$DIR" -name __pycache__ -prune -exec rm -rf {} +
rm -f "out/ror-phone-music-$VERSION.zip"
(cd "$STAGE" && zip -qr - ror-phone-music) > "out/ror-phone-music-$VERSION.zip"
echo "out/ror-phone-music-$VERSION.zip"
