#!/bin/bash
place=/home/root/babel-library
rm -f "$place/wanted" "$place/status"
systemctl stop babel-fetch.path babel-fetch.service 2>/dev/null
systemctl reset-failed babel-fetch.path babel-fetch.service 2>/dev/null
systemd-run --quiet --unit=babel-fetch --path-property=PathChanged="$place/wanted" --property=RuntimeMaxSec=900 /bin/bash "$place/fetch-book.sh"
