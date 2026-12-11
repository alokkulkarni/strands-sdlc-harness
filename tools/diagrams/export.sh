#!/usr/bin/env bash
# Export every <dir>/drawio/*.drawio to <dir>/png/*.png (2x) and <dir>/pdf/*.pdf (cropped).
# Needs the draw.io desktop CLI: set DRAWIO=/path/to/drawio, or install it where this script looks.
# On Linux without a display it runs under xvfb-run.
# Usage: tools/diagrams/export.sh docs/architecture
set -euo pipefail
dir="${1:?usage: export.sh <dir containing drawio/>}"
bin="${DRAWIO:-}"
for c in drawio /opt/drawio/drawio /Applications/draw.io.app/Contents/MacOS/draw.io; do
  [ -n "$bin" ] && break
  command -v "$c" >/dev/null 2>&1 && bin="$(command -v "$c")"
  [ -z "$bin" ] && [ -x "$c" ] && bin="$c"
done
[ -n "$bin" ] || { echo "draw.io CLI not found: set DRAWIO" >&2; exit 2; }
run=("$bin")
if [ "$(uname)" = "Linux" ] && [ -z "${DISPLAY:-}" ]; then run=(xvfb-run -a "$bin"); fi
mkdir -p "$dir/png" "$dir/pdf"
for src in "$dir"/drawio/*.drawio; do
  name="$(basename "$src" .drawio)"
  "${run[@]}" --no-sandbox --disable-dev-shm-usage -x -f png --scale 2 -o "$dir/png/$name.png" "$src" >/dev/null 2>&1
  "${run[@]}" --no-sandbox --disable-dev-shm-usage -x -f pdf --crop -o "$dir/pdf/$name.pdf" "$src" >/dev/null 2>&1
  echo "$name"
done
