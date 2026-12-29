#!/bin/bash
set -u
place=/home/root/babel-library
units=/usr/lib/systemd/system
names="babel-send.service babel-send.timer babel-send.path babel-search.service"
links="timers.target.wants/babel-send.timer multi-user.target.wants/babel-send.path multi-user.target.wants/babel-search.service"

lock() { sync; mount -o remount,ro /; }
remove() { for name in $links $names; do rm -f "$units/$name"; done; }

case "${1:-}" in install|remove) ;; *) echo "install or remove"; exit 64 ;; esac
[ "$(cat /sys/devices/soc0/machine)" = "reMarkable Ferrari" ] || { echo "another model"; exit 1; }
if [ "$1" = install ]; then
  for name in $names send-when-still.sh search-start.sh; do [ -s "$place/$name" ] || { echo "$name is not there"; exit 1; }; done
  [ "$(df -k / | awk 'NR == 2 { print $4 }')" -gt 5000 ] || { echo "no room"; exit 1; }
fi
mount -o remount,rw / || exit 1
trap lock EXIT
systemctl stop babel-send.path babel-send.timer babel-send.service 2>/dev/null
if [ "$1" = install ]; then
  for name in $names; do
    cp "$place/$name" "$units/$name" && chmod 644 "$units/$name" && cmp -s "$place/$name" "$units/$name" || { remove; echo "not written"; exit 1; }
  done
  for link in $links; do ln -sf "../${link##*/}" "$units/$link" || { remove; exit 1; }; done
else
  remove
fi
systemctl daemon-reload
[ "$1" = remove ] || systemctl start babel-send.timer babel-send.path
