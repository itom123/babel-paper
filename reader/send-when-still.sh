#!/bin/bash
set -u
place=${BABEL_PLACE:-/home/root/babel-library}
documents=${BABEL_DOCUMENTS:-/home/root/.local/share/remarkable/xochitl}
export BABEL_STILL=${BABEL_STILL:-60}
is_online() { ip route 2>/dev/null | grep -q '^default'; }
changed() { stat -c %Y "$documents"; }

while :; do
  while left=$((BABEL_STILL - $(date +%s) + $(changed))) && [ "$left" -gt 0 ] && [ "$left" -le "$BABEL_STILL" ]; do sleep "$left"; done
  before=$(changed)
  ${BABEL_ONLINE:-is_online} || exit 0
  /bin/bash "$place/send-changes.sh"
  case $? in
    0) [ "$(changed)" = "$before" ] && exit 0 ;;
    75) sleep "$BABEL_STILL" ;;
    *) exit 1 ;;
  esac
done
