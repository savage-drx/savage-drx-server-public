#!/usr/bin/env bash
# Savage DRX standard server: install or update one server from a settings file.
#   sudo ./install.sh                      uses ./server.conf
#   sudo ./install.sh --config my.conf     see README.md for every option
set -euo pipefail
here="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
if [[ "$(uname -s)" != Linux || "$(uname -m)" != x86_64 ]]; then
    echo 'The Savage DRX server needs Linux on a 64-bit PC processor (x86-64). It is built and tested on Ubuntu 24.04.' >&2
    exit 1
fi
if ! command -v python3 >/dev/null; then
    echo 'The installer needs python3 (only for installing). On Ubuntu: sudo apt-get install -y python3' >&2
    exit 1
fi
want_root=1
for a in "$@"; do case "$a" in --list|-h|--help) want_root=0 ;; esac; done
if [[ "$want_root" = 1 && "${EUID}" -ne 0 ]]; then
    exec sudo bash "$here/install.sh" "$@"
fi
exec python3 -I -B "$here/tools/drx_install.py" "$@"
