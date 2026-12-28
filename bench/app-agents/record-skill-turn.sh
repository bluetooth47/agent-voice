#!/bin/bash
# An `installed` skill reaching a Claude Code application agent (SK): one
# real turn of an application agent whose manifest names a scratch skill
# planted in a scratch CLAUDE_CONFIG_DIR's skills folder (never the
# person's), launched for the person by the daemon's own code. Writes the
# redacted recording to the fixture path given.
#
#   bench/app-agents/record-skill-turn.sh <parent folder under /tmp> <fixture path>
#   bench/app-agents/record-skill-turn.sh --probe <parent folder under /tmp> <fixture path>
#
# REC_PY=record_own_tools_turn.py records Agent Voice's own tool server
# (app_mcp.py) instead, the same way: see that file.
#
# --probe: no sign-in at all and no model turn. Claude Code still prints its
# init (what it loaded) before it finds it is not signed in, so the probe
# shows the skill reaching the agent as `agentvoice:NAME` and nothing else
# loading, but not the model calling it.
#
# A turn: the sign-in is copied 0600 into the scratch CLAUDE_CONFIG_DIR with
# `install -m 600` and deleted on exit, whatever happens. Only its expiry
# (claudeAiOauth.expiresAt) is read, from the copy, and the turn runs only
# with at least 60 minutes left (a turn on an expired token makes the CLI
# refresh it, which can sign the person out). It stops when Claude's
# "Session (5-hour)" usage is past half (or cannot be read); every limit is
# printed before and after. Everything runs under `env -i` with scratch
# HOME, XDG_* and CLAUDE_CONFIG_DIR, and CLAUDE_CODE_HARBOR_KITE=0 as the
# adapter sets it.
set -euo pipefail
ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
PROBE=""
if [ "${1:-}" = "--probe" ]; then PROBE=1; shift; fi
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
MADE=$("${PIN[@]}" make "$PARENT" record-skill.) || exit 2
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

if [ -z "$PROBE" ]; then
  echo "claude usage before: $(jq -c '[.limits[] | {label, percent}]' "$USAGE_FILE")"
  USAGE=$(jq -r '[.limits[] | select(.label == "Session (5-hour)") | .percent][0] // "none"' \
    "$USAGE_FILE")
  echo "claude 5-hour usage: $USAGE"
  if [ "$USAGE" = "none" ] || awk -v u="$USAGE" 'BEGIN{exit !(u > 0.50)}'; then
    echo "STOP: Claude's 5-hour usage is past 50% or cannot be read"; exit 4
  fi
  install -m 600 "$HOME/.claude/.credentials.json" "$S/claude/.credentials.json"
  LEFT=$(jq -r '((.claudeAiOauth.expiresAt / 1000) - now) / 60 | floor' \
    "$S/claude/.credentials.json")
  echo "sign-in minutes left: $LEFT"
  if [ "$LEFT" -lt 60 ]; then
    echo "STOP: fewer than 60 minutes left on the sign-in; refresh Claude's sign-in first"
    exit 3
  fi
fi

env -i HOME="$S/h" XDG_CONFIG_HOME="$S/config" XDG_DATA_HOME="$S/data" \
  XDG_STATE_HOME="$S/state" XDG_RUNTIME_DIR="$S/run" CLAUDE_CONFIG_DIR="$S/claude" \
  PATH=/usr/bin:/bin LANG=C.UTF-8 REC_SCRATCH="$S" REC_CODE="$S/code" REC_REAL_HOME="$HOME" \
  REC_BENCH="$ROOT/bench/app-agents" \
  PYTHONDONTWRITEBYTECODE=1 REC_PROBE="$PROBE" REC_DRY="${REC_DRY:-}" \
  REC_RULES="${REC_RULES:-}" \
  "$PY" -I -B "$ROOT/bench/app-agents/${REC_PY:-record_skill_turn.py}" "$OUT"
if [ -z "$PROBE" ]; then
  echo "claude usage after: $(jq -c '[.limits[] | {label, percent}]' "$USAGE_FILE")"
fi
