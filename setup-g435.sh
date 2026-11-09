#!/bin/sh
set -eu
umask 022
# Access applies only to Logitech G435 event nodes, never the entire input group.
[ "$(id -u)" = 0 ] || { echo 'Run through pkexec.' >&2; exit 1; }
command -v udevadm >/dev/null 2>&1 || { echo 'udevadm is required.' >&2; exit 1; }
install -d -m 755 /etc/udev/rules.d
rule=/etc/udev/rules.d/70-framedock-g435.rules
temp=$(mktemp "${rule}.XXXXXX")
trap 'rm -f "$temp"' EXIT HUP INT TERM
cat >"$temp" <<'RULE'
SUBSYSTEM=="input", KERNEL=="event*", ATTRS{idVendor}=="046d", ATTRS{idProduct}=="0acb", TAG+="uaccess"
RULE
chmod 644 "$temp"
# Refuse to install a malformed rule instead of replacing a working one.
udevadm verify "$temp"
mv -f "$temp" "$rule"
trap - EXIT HUP INT TERM
udevadm control --reload-rules
udevadm trigger --subsystem-match=input --action=change
echo 'FrameDock G435 access rule installed.'
