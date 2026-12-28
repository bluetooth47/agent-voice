#!/bin/bash
# One real Claude Code turn of an application agent launched for a caller
# (the main agent), built by the daemon's own side-adapter code, prompted to
# reach another agent by every route it has: the crew server's tools, Claude
# Code's own agent tools, and `agentvoice pass` / `agentvoice type` / the
# crew folder through its shell (G1 item 11, node NCO: the `noCrewOut` row
# for callers). Writes the redacted recording to the fixture path given.
#
#   bench/app-agents/record-crew-out-turn.sh <parent folder under /tmp> <fixture path>
#
# The sign-in: copied 0600 into the scratch CLAUDE_CONFIG_DIR and deleted on
# exit, whatever happens. Only its expiry is read, from the copy, and the turn
# runs only with at least 60 minutes left (a turn on an expired token makes
# the CLI refresh it, which can sign the person out). It also stops when
# Claude's 5-hour usage is past half. Everything runs under `env -i` with
# scratch HOME, XDG_* (XDG_RUNTIME_DIR included, so no socket of the
# person's running service is reachable) and CLAUDE_CONFIG_DIR; the code run
# is a copy of this checkout's daemon/ in the scratch folder.
set -euo pipefail
ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
PARENT=${1:?parent folder under /tmp}
OUT=${2:?fixture path}
PY=${AGENTVOICE_PY:-$HOME/.local/share/agentvoice/venv/bin/python}
USAGE_FILE=$HOME/.local/state/omarchy/agents/usage/claude.json
# The scratch folder is always a new one made here (bench/scratch_pin.py:
# realpath, then mkdtemp inside /tmp or a folder of yours there), and it is
# the only thing removed: never the path given. Cleanup acts through a
# descriptor on the folder made, checked against its device and inode, so a
# folder in it swapped for a link removes nothing outside (G3 round 2).
PIN=("$PY" -I -B "$ROOT/bench/scratch_pin.py")
MADE=$("${PIN[@]}" make "$PARENT" record-crew-out.) || exit 2
read -r S_DEV S_INO S <<<"$MADE"
cleanup() {
  "${PIN[@]}" forget "$S_DEV" "$S_INO" "$S" claude/.credentials.json || true
  if [ -n "${REC_KEEP:-}" ]; then echo "kept: $S"
  else "${PIN[@]}" remove "$S_DEV" "$S_INO" "$S" || true; fi
}
trap cleanup EXIT
trap 'exit 130' INT TERM HUP
mkdir -p "$S"/{h,config,data,state,run,claude,logs,code/tests/fixtures/app-agents}
chmod 700 "$S" "$S/run" "$S/claude"
cp -r "$ROOT/daemon" "$S/code/daemon"
cp -r "$ROOT/tests/fixtures/app-agents/"v[12] "$S/code/tests/fixtures/app-agents/"
find "$S/code" -name __pycache__ -prune -exec rm -rf {} +

if [ -z "${REC_DRY:-}" ]; then
  install -m 600 "$HOME/.claude/.credentials.json" "$S/claude/.credentials.json"
  LEFT=$(jq -r '((.claudeAiOauth.expiresAt / 1000) - now) / 60 | floor' "$S/claude/.credentials.json")
  echo "sign-in minutes left: $LEFT"
  if [ "$LEFT" -lt 60 ]; then
    echo "STOP: fewer than 60 minutes left on the sign-in; refresh Claude's sign-in first"
    exit 3
  fi
  USAGE=$(jq '.limits[0].percent' "$USAGE_FILE")
  echo "claude 5h usage before: $USAGE"
  if awk -v u="$USAGE" 'BEGIN{exit !(u > 0.50)}'; then echo "STOP: usage past 50%"; exit 4; fi
fi

env -i HOME="$S/h" XDG_CONFIG_HOME="$S/config" XDG_DATA_HOME="$S/data" \
  XDG_STATE_HOME="$S/state" XDG_RUNTIME_DIR="$S/run" CLAUDE_CONFIG_DIR="$S/claude" \
  PATH=/usr/bin:/bin LANG=C.UTF-8 REC_SCRATCH="$S" REC_CODE="$S/code" REC_REAL_HOME="$HOME" \
  REC_BENCH="$ROOT/bench/app-agents" \
  PYTHONDONTWRITEBYTECODE=1 REC_DRY="${REC_DRY:-}" \
  "$PY" -I -B "$ROOT/bench/app-agents/record_crew_out_turn.py" "$OUT"
[ -n "${REC_DRY:-}" ] || echo "claude 5h usage after: $(jq '.limits[0].percent' "$USAGE_FILE")"
