#!/bin/bash
set -u
place=/home/root/babel-library
units=/usr/lib/systemd/system
wants=$units/timers.target.wants
names="babel-send.service babel-send.timer"

lock() { sync; mount -o remount,ro /; }
remove() { rm -f "$wants/babel-send.timer" "$units/babel-send.service" "$units/babel-send.timer"; }

case "${1:-}" in install|remove) ;; *) echo "install or remove"; exit 64 ;; esac
[ "$(cat /sys/devices/soc0/machine)" = "reMarkable Ferrari" ] || { echo "another model"; exit 1; }
if [ "$1" = install ]; then
  for name in $names; do [ -s "$place/$name" ] || { echo "$name is not there"; exit 1; }; done
  [ "$(df -k / | awk 'NR == 2 { print $4 }')" -gt 5000 ] || { echo "no room"; exit 1; }
fi
mount -o remount,rw / || exit 1
trap lock EXIT
systemctl stop babel-send.timer babel-send.service 2>/dev/null
if [ "$1" = install ]; then
  for name in $names; do
    cp "$place/$name" "$units/$name" && chmod 644 "$units/$name" && cmp -s "$place/$name" "$units/$name" || { remove; echo "not written"; exit 1; }
  done
  ln -sf ../babel-send.timer "$wants/babel-send.timer" || { remove; exit 1; }
else
  remove
fi
systemctl daemon-reload
[ "$1" = remove ] || systemctl start babel-send.timer
