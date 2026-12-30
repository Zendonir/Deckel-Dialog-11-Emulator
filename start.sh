#!/bin/sh
# Dialog-11-Emulator starten / start the emulator (Linux, macOS)
cd "$(dirname "$0")" || exit 1
command -v python3 >/dev/null || { echo "Python 3.9+ fehlt / missing"; exit 1; }
exec python3 -m d11 "$@"
