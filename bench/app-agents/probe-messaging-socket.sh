#!/bin/bash
# Does a Claude Code process bind its cross-session messaging socket, and
# does CLAUDE_CODE_HARBOR_KITE=0 stop it? (G1 item 26, T26 round 2, C1)
#
#   bench/app-agents/probe-messaging-socket.sh <parent folder under /tmp>
#
# No sign-in is used and no turn is taken: each process gets an empty scratch
# HOME, XDG_* and CLAUDE_CONFIG_DIR under `env -i`, is left idle for a few
# seconds with its stdin open, and its --debug-file and $XDG_RUNTIME_DIR/
# cc-socks are read. Claude Code 2.1.337 prints "[uds-messaging] Listening"
# and binds <pid>.sock by default; with the setting it prints "Skipped:
# cross-session messaging gate off" and binds nothing.
set -u
ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
PY=${AGENTVOICE_PY:-$HOME/.local/share/agentvoice/venv/bin/python}
# A new scratch folder made here inside the parent (bench/scratch_pin.py),
# the only thing removed, and only while it is still the folder made: never
# the path given (G3 round 2). REC_KEEP=1 keeps it.
PIN=("$PY" -I -B "$ROOT/bench/scratch_pin.py")
MADE=$("${PIN[@]}" make "${1:?parent folder under /tmp}" probe-messaging.) || exit 2
read -r S_DEV S_INO S <<<"$MADE"
cleanup() {
  if [ -n "${REC_KEEP:-}" ]; then echo "kept: $S"
  else "${PIN[@]}" remove "$S_DEV" "$S_INO" "$S" || true; fi
}
trap cleanup EXIT
trap 'exit 130' INT TERM HUP
run() {
  local tag=$1; shift
  local R=$S/$tag
  mkdir "$R" && mkdir "$R"/{home,cfg,run,cfgh,data,cache,state} || { echo "$tag: could not make $R"; return 1; }
  chmod 700 "$R/run" "$R/cfg"
  ( sleep 9 ) | env -i PATH=/usr/bin:/bin HOME="$R/home" XDG_CONFIG_HOME="$R/cfgh" \
    XDG_DATA_HOME="$R/data" XDG_CACHE_HOME="$R/cache" XDG_STATE_HOME="$R/state" \
    XDG_RUNTIME_DIR="$R/run" CLAUDE_CONFIG_DIR="$R/cfg" "$@" \
    claude -p --input-format stream-json --output-format stream-json --verbose \
    --setting-sources "" --strict-mcp-config --debug-file "$R/debug.log" \
    >"$R/out.txt" 2>"$R/err.txt" &
  local pid=$!
  sleep 6
  echo "$tag: sockets bound: $(find "$R/run" -name '*.sock' 2>/dev/null | wc -l)"
  wait "$pid" 2>/dev/null
  grep -h -o '\[uds-messaging\] \(Listening\|Skipped\)[^:]*:\?[^/]*' "$R/debug.log" 2>/dev/null \
    | head -2 | sed "s/^/  $tag: /"
}
run default
run harbor-kite-0 CLAUDE_CODE_HARBOR_KITE=0
