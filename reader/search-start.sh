#!/bin/bash
set -u
place=${BABEL_PLACE:-/home/root/babel-library}
start=${BABEL_START:-/home/root/babel-paper/start}
run=${BABEL_RUN:-/run/babel}
real=${BABEL_SYSTEMCTL:-$(command -v systemctl)}
tries="$place/search.tries"
most=3

case "${1:-}" in
  boot)
    count=$(cat "$tries" 2>/dev/null)
    [[ "$count" =~ ^[0-9]+$ ]] || count=0
    if [ "$count" -ge "$most" ]; then
      rm -f "$tries"
      echo "The search stays plain until the next start"
      exit 0
    fi
    echo $((count + 1)) > "$tries"
    sync
    mkdir -p "$run"
    cat > "$run/systemctl" << EOF
#!/bin/bash
[ "\$*" = "restart xochitl.service" ] && exec "$real" kill --kill-whom=main --signal=KILL xochitl.service
exec "$real" "\$@"
EOF
    chmod 700 "$run/systemctl"
    PATH="$run:$PATH" "$start" || { rm -f "$tries"; exit 0; }
    ${BABEL_LATER:-systemd-run --quiet --unit=babel-search-well --on-active=90} /bin/bash "$place/search-start.sh" well
    ;;
  well) "$real" is-active --quiet xochitl.service && rm -f "$tries" ;;
  *) echo "boot or well"; exit 64 ;;
esac
