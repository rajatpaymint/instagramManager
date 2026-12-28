#!/bin/zsh
# Double-click to start Reel Engine.
cd "$(dirname "$0")" || exit 1
export PATH="/opt/homebrew/bin:$HOME/.local/bin:$PATH"
for need in python3.15 claude; do
  command -v "$need" >/dev/null || { echo "$need is not installed, or this window cannot find it."; read -k1 "?Press any key to close."; exit 1; }
done
exec python3.15 -m app.server --open
