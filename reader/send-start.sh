#!/bin/bash
place=/home/root/babel-library
systemctl is-active --quiet babel-send.timer && exit 0
systemctl reset-failed babel-send.timer babel-send.service 2>/dev/null
[ -f /usr/lib/systemd/system/babel-send.timer ] && exec systemctl start babel-send.timer
systemd-run --quiet --unit=babel-send --on-active=60 --on-unit-inactive=300 --property=RuntimeMaxSec=1800 --property=Nice=15 --property=IOSchedulingClass=idle /bin/bash "$place/send-changes.sh"
