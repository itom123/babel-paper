#!/bin/bash
set -u
umask 077
export LC_ALL=C
place=${BABEL_PLACE:-/home/root/babel-library}
documents=${BABEL_DOCUMENTS:-/home/root/.local/share/remarkable/xochitl}
still=${BABEL_STILL:-60}
mebibyte=1048576
parts=${BABEL_PARTS:-12}
sent="$place/sent"
work="$place/sending"
id='[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}'
page="($id|[0-9]{1,5})"
guard=tablet-$(date +%s)-$$-000000000000

exec 9> "$place/send.lock"
flock -n 9 || exit 0
said() { sed -n "s/.*\"$1\": *\"\\([^\"]*\\)\".*/\\1/p" "$place/connection.json" | sed -n 1p; }
address=$(said address)
key=$(said send)
[[ "$address" =~ ^https://[a-z0-9.-]+$ && "$key" =~ ^bt_[A-Za-z0-9_-]{43}$ ]] || exit 0
[ -f "$sent" ] || exit 0
rm -rf "$work"
mkdir "$work" || exit 1
trap 'rm -rf "$work"' EXIT
cd "$documents" || exit 1

post() {
  openssl base64 -A -in "$2" -out "$work/text" || return 1
  wget -q -T 60 -O - --header "Authorization: Bearer $key" --header "Content-Type: application/octet-stream" --header "Cookie: babel_csrf=$guard" --header "X-CSRF-Token: $guard" \
    --header "X-Encoding: base64" --header "X-Sum: $(sha256sum "$2" | cut -c1-64)" --post-file "$work/text" "$address/api/v2/tablet/inbox/$1"
}
not_in() { awk -v file="$1" 'BEGIN { while ((getline line < file) > 0) known[line] = 1 } !($0 in known)' "$2"; }
of_document() { awk -v id="$1" 'substr($0, 1, 36) == id' "$2"; }
newest() { awk -v most=0 '$3 > most { most = $3 } END { print most }'; }

listing() {
  find . -path "./${1:-}*" -type f ! -name '*.pdf' ! -name '*.epub' -exec stat -c '%n %s %Y' {} + | sed 's|^\./||' |
    grep -E "^$id(\.(metadata|content|pagedata)|/$page(\.rm|-metadata\.json)|/$page/$id\.(png|jpe?g)|\.highlights/$page\.json) " | sort
}
send_file() {
  local name=$1 way=$2 size=$3 sum=$4 at
  : > "$work/part"
  at=$(post "$way/$name/$sum/$size/ask" "$work/part") || return 1
  while [[ "$at" =~ ^[0-9]+$ ]] && [ "$at" -lt "$size" ]; do
    dd if="$name" of="$work/part" bs=$mebibyte skip=$((at / mebibyte)) count="$parts" 2>/dev/null
    at=$(post "$way/$name/$sum/$size/$at" "$work/part") || return 1
  done
}
is_still_so() { listing "$document" | cmp -s - "$work/listed"; }
listing > "$work/now"
not_in "$sent" "$work/now" > "$work/new"
late=$(($(date +%s) - still))
later=0

send_document() {
  local name size changed
  while read -r name size changed; do
    [ "$size" -le $((parts * mebibyte)) ] || continue
    cp "$name" "$work/file" 2>/dev/null || return 2
    is_still_so || return 2
    [ "$(post "notes/$name" "$work/file")" = ok ] || return 1
  done < "$work/rows"
  is_still_so || return 2
}

for document in $(cut -c1-36 "$work/new" | sort -u); do
  of_document "$document" "$work/new" > "$work/changed"
  [ "$(newest < "$work/changed")" -le "$late" ] || { later=75; continue; }
  { grep -v '\.metadata ' "$work/changed"; grep "^$document\.metadata " "$work/now"; } > "$work/rows"
  of_document "$document" "$work/now" > "$work/listed"
  send_document
  case $? in 1) exit 1 ;; 2) later=75; continue ;; esac
  { awk -v id="$document" 'substr($0, 1, 36) != id' "$sent"; cat "$work/listed"; } | sort > "$work/sent" && mv "$work/sent" "$sent"
  [ -f "$document.epub" ] && [ -f "$document.pdf" ] && ls "$document"/*.rm > /dev/null 2>&1 && echo "$document.pdf" >> "$place/renderings.wanted"
done

find . -maxdepth 1 -type f -name '*.metadata' | sed -n -E "s|^\./($id)\.metadata\$|\1|p" | sort > "$work/documents"
if [ -s "$work/documents" ] && ! cmp -s "$work/documents" "$place/documents.sent"; then
  [ "$(post documents "$work/documents")" = ok ] && mv "$work/documents" "$place/documents.sent"
fi

while [ -s "$place/renderings.wanted" ]; do
  read -r name < "$place/renderings.wanted"
  row=$(stat -c '%n %s %Y' "$name" 2>/dev/null)
  if [ -n "$row" ] && ! grep -qxF "$row" "$place/renderings.sent" 2>/dev/null; then
    size=$(stat -c %s "$name")
    [ "$size" -gt $((128 * mebibyte)) ] || send_file "$name" renderings "$size" "$(sha256sum "$name" | cut -c1-64)" || exit 1
    { grep -v "^$name " "$place/renderings.sent" 2>/dev/null; echo "$row"; } > "$work/rendered" && mv "$work/rendered" "$place/renderings.sent"
  fi
  grep -vxF "$name" "$place/renderings.wanted" > "$work/wanted"
  mv "$work/wanted" "$place/renderings.wanted"
done

find . -maxdepth 1 \( -name '*.pdf' -o -name '*.epub' \) -exec stat -c '%n %s %Y' {} + | sort > "$work/books"
if ! cmp -s "$work/books" "$place/books.seen"; then
  /bin/bash "$place/originals.sh" | sort > "$work/originals"
  [ -s "$work/originals" ] || exit "$later"
  if ! cmp -s "$work/originals" "$place/originals.sent"; then
    post originals "$work/originals" > "$work/asked" || exit 1
    grep -E "^$id\.(pdf|epub)\$" "$work/asked" > "$place/originals.asked"
    mv "$work/originals" "$place/originals.sent"
  fi
  if [ "$(newest < "$work/books")" -gt "$late" ]; then later=75; else mv "$work/books" "$place/books.seen"; fi
fi
[ -s "$place/originals.asked" ] || exit "$later"
while read -r name; do
  read -r _ _ size _ sum < <(grep "^${name%.*} ${name##*.} " "$place/originals.sent")
  [ -n "${sum:-}" ] && [ "$(stat -c %s "$name" 2>/dev/null)" = "$size" ] || continue
  send_file "$name" books "$size" "$sum" || exit 1
done < "$place/originals.asked"
rm -f "$place/originals.asked"
exit "$later"
