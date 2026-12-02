#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."
uuid='footy-widget@local'
version="$(gnome-shell --version)"
if [[ ! "$version" =~ ^GNOME\ Shell\ 46\. ]]; then
    printf 'This integration spike targets GNOME 46 only. Detected: %s\n' "$version" >&2
    exit 1
fi
destination="${XDG_DATA_HOME:-$HOME/.local/share}/gnome-shell/extensions/$uuid"
mkdir -p -- "$destination"
install -m 644 extension/*.js extension/metadata.json extension/stylesheet.css "$destination/"
printf 'Installed %s\nLog out and back in if this is the first installation, then run:\n  gnome-extensions enable %s\n' "$uuid" "$uuid"
mkdir -p -- "$destination/assets"
install -m 644 extension/assets/*.svg "$destination/assets/"
printf 'Background tracking is controlled in Settings. Disable with:\n  gnome-extensions disable %s\n' "$uuid"
