#!/bin/zsh
# Run this once to put the giveaway sender on Cloudflare, and again after changing the Instagram key.
cd "$(dirname "$0")" || exit 1
export PATH="/opt/homebrew/opt/node@22/bin:/opt/homebrew/bin:$PATH"
exec python3.15 cloud/setup.py
