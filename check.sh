#!/bin/sh
# Run every automated check without touching the live FrameDock library.
set -eu
cd "$(dirname "$0")"

python3 -m py_compile framedock/*.py run.py
check_home=$(mktemp -d "${TMPDIR:-/tmp}/framedock-check.XXXXXX")
trap 'rm -rf "$check_home"' EXIT
FRAMEDOCK_HOME="$check_home" python3 -m unittest discover -s tests

sh -n setup-g435.sh packaging/build-rpm.sh packaging/framedock-launcher
if command -v desktop-file-validate >/dev/null 2>&1; then
    desktop-file-validate packaging/io.framedock.App.desktop
    desktop="$HOME/.local/share/applications/io.framedock.App.desktop"
    if [ -f "$desktop" ]; then
        desktop-file-validate "$desktop"
    fi
fi
