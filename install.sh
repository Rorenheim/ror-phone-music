#!/usr/bin/env bash
# Copies Phone Music into Decky's plugin folder and restarts Decky.
set -euo pipefail
SRC="$(cd "$(dirname "$0")" && pwd)"
DEST="$HOME/homebrew/plugins/phone-music"
sudo rm -rf "$DEST"
sudo mkdir -p "$DEST"
sudo cp -r "$SRC/main.py" "$SRC/plugin.json" "$SRC/package.json" "$SRC/backend" "$SRC/dist" "$SRC/LICENSE" "$SRC/LICENSES" "$SRC/THIRD_PARTY_NOTICES.md" "$DEST/"
sudo find "$DEST" -name __pycache__ -prune -exec rm -rf {} +
sudo systemctl restart plugin_loader
echo "Installed to $DEST and restarted Decky."
