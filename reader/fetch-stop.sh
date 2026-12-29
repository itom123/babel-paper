#!/bin/bash
systemctl stop babel-fetch.path babel-fetch.service 2>/dev/null
rm -f /home/root/babel-library/wanted
