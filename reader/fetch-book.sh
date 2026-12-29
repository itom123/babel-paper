#!/bin/bash
set -u
umask 077
export LC_ALL=C.UTF-8
place=${BABEL_PLACE:-/home/root/babel-library}
documents=${BABEL_DOCUMENTS:-/home/root/.local/share/remarkable/xochitl}
broker=${BABEL_BROKER:-/run/xovi-mb}
folder="Library of Babel"
uuid='[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}'

tell() { printf '%s\n' "$*" > "$place/status.new" && mv "$place/status.new" "$place/status"; }
said() { sed -n "s/.*\"$1\": *\"\\([^\"]*\\)\".*/\\1/p" "$place/connection.json" | sed -n 1p; }
is_here() { [ -f "$documents/$1.metadata" ] && ! grep -qE '"(deleted": *true|parent": *"trash")' "$documents/$1.metadata"; }
sum_of() { sha256sum "$1" | cut -c1-64; }
remember() { grep -v "^$1 " "$place/links" 2>/dev/null > "$place/links.new"; printf '%s %s\n' "$1" "$2" >> "$place/links.new"; mv "$place/links.new" "$place/links"; }

ask() {
  printf '>e%s:%s\n' "$1" "$2" > "$broker"
  timeout 60 cat "$broker-out" | tr -d '\0\r\n'
}

known_link() {
  local held
  held=$(sed -n "s/^$1 //p" "$place/links" 2>/dev/null | tail -n 1)
  [[ "$held" =~ ^$uuid$ ]] && is_here "$held" && printf '%s' "$held"
}

same_file() {
  local size other name
  size=$(stat -c %s "$1")
  find "$documents" -maxdepth 1 -type f -name "*.$3" -size "${size}c" | while read -r other; do
    name=$(basename "$other" ".$3")
    if [ "$(sum_of "$other")" = "$2" ] && is_here "$name"; then printf '%s' "$name"; break; fi
  done
}

fetch() {
  local item=$1 title=$2 address key sum kind file got
  [[ "$item" =~ ^$uuid$ ]] || return 1
  got=$(known_link "$item") && [ -n "$got" ] && { tell done "$item" "$got"; return 0; }
  address=$(said address); key=$(said key)
  [[ "$address" =~ ^https://[a-z0-9.-]+$ && "$key" =~ ^bt_[A-Za-z0-9_-]{43}$ ]] || { tell failed "$item" account; return 1; }
  tell getting "$item"
  sum=$(wget -q -T 20 -O - --header "Authorization: Bearer $key" "$address/api/v2/tablet/items/$item/sum")
  [[ "$sum" =~ ^([0-9a-f]{64})\ (pdf|epub)$ ]] || { tell failed "$item" connection; return 1; }
  sum=${BASH_REMATCH[1]}; kind=${BASH_REMATCH[2]}
  title=$(printf '%s' "$title" | tr -d '\000-\037\177' | tr '/' ' ' | sed 's/^[. ]*//;s/ *$//')
  while [ "$(printf '%s' "$title" | wc -c)" -gt 180 ]; do title=${title%?}; done
  rm -rf "$place/arriving"; mkdir "$place/arriving"
  file="$place/arriving/${title:-Untitled}.$kind"
  wget -q -T 30 -O "$file" --header "Authorization: Bearer $key" "$address/api/v2/tablet/items/$item/file" || { rm -rf "$place/arriving"; tell failed "$item" connection; return 1; }
  [ "$(sum_of "$file")" = "$sum" ] || { rm -rf "$place/arriving"; tell failed "$item" damaged; return 1; }
  got=$(same_file "$file" "$sum" "$kind")
  if [ -z "$got" ]; then
    got=$(ask ensureFolder "$folder")
    [[ "$got" =~ ^$uuid$ ]] || { rm -rf "$place/arriving"; tell failed "$item" tablet; return 1; }
    got=$(ask importDocument "$file,$got")
  fi
  rm -rf "$place/arriving"
  [[ "$got" =~ ^$uuid$ ]] || { tell failed "$item" tablet; return 1; }
  remember "$item" "$got"
  tell done "$item" "$got"
}

last=
while [ -f "$place/wanted" ]; do
  now=$(cat "$place/wanted")
  [ "$now" = "$last" ] && break
  last=$now
  fetch "$(printf '%s\n' "$now" | sed -n 1p)" "$(printf '%s\n' "$now" | sed -n 2p)"
done
rm -f "$place/wanted"
