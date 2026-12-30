#!/bin/bash
set -u
umask 077
export LC_ALL=C
place=${BABEL_PLACE:-/home/root/babel-library}
documents=${BABEL_DOCUMENTS:-/home/root/.local/share/remarkable/xochitl}
still=${BABEL_STILL:-60}
sums="$place/sums"

exec 8> "$place/originals.lock"
flock -n 8 || exit 75
cd "$documents" || exit 1
touch "$sums"

state() {
  find . -maxdepth 1 -name '*.epub' | sed 's|^\./|e |;s|\.epub$||'
  find . -maxdepth 1 -name '*.metadata' -exec grep -lE '"(deleted": *true|parent": *"trash")' {} + | sed 's|^\./|g |;s|\.metadata$||'
  sed 's/^/s /' "$sums"
  find . -maxdepth 1 \( -name '*.pdf' -o -name '*.epub' \) -exec stat -c 'f %n %s %Y' {} + | sed 's|^f \./|f |'
}
choose() {
  awk -v now="$(date +%s)" -v still="$still" '
    $1 == "g" { gone[$2] = 1 }
    $1 == "e" { typeset[$2] = 1 }
    $1 == "s" { sum[$2 " " $3 " " $4 " " $5] = $6 }
    $1 == "f" {
      split($2, part, ".")
      if (length(part[1]) != 36 || part[2] == "pdf" && part[1] in typeset || part[1] in gone || now - $4 < still) next
      row = part[1] " " part[2] " " $3 " " $4
      print (row in sum) ? row " " sum[row] : row
    }'
}
is_whole() {
  case "$2" in
    pdf) tail -c 4096 "$1.pdf" | grep -aq '%%EOF' ;;
    *) tail -c 65557 "$1.epub" | grep -aq $'PK\005\006' ;;
  esac
}
rows=$(state | choose)
while read -r id kind size changed sum; do
  [ -n "$id" ] || continue
  if [ -z "$sum" ]; then
    grep -qE "\"fileType\": *\"$kind\"" "$id.content" 2>/dev/null || continue
    is_whole "$id" "$kind" || continue
    sum=$(sha256sum "$id.$kind" | cut -c1-64)
    [ "$(stat -c '%s %Y' "$id.$kind" 2>/dev/null)" = "$size $changed" ] || continue
    echo "$id $kind $size $changed $sum" >> "$sums"
  fi
  echo "$id $kind $size $changed $sum"
done <<< "$rows" | tee "$place/sums.new"
mv "$place/sums.new" "$sums"
