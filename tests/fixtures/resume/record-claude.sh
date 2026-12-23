#!/bin/bash
# Record tests/fixtures/resume/claude-level-and-model.json again: three real
# Claude Code turns, each on a new ClaudeCode object built the way
# tests/test_adapters.py (TestResumeAcrossARebuild) builds it -- Ask/Haiku,
# Trusted/Sonnet resuming, Ask/Haiku resuming -- driven through the
# adapter's own send(). First recorded in M2 and again in M27 with no script
# kept; this is that procedure written down (G3).
#
#   tests/fixtures/resume/record-claude.sh [parent folder under /tmp] [fixture path]
#
# The scratch folder is always a new one this script makes itself with
# `mktemp -d` inside the parent (default /tmp), and it is the only thing it
# ever removes: a path given from outside is never removed (G3 round 1: a
# given `/tmp/` or `/tmp/x/../../home/...` would have been).
#
# The sign-in: copied 0600 into the scratch CLAUDE_CONFIG_DIR and deleted on
# exit, error or interrupt. Only its expiry is read, from the copy, and the
# turns run only with at least 60 minutes left. It stops when Claude's
# 5-hour usage is past half. Everything runs under `env -i` with scratch
# HOME, XDG_* and CLAUDE_CONFIG_DIR, and PATH=/usr/bin:/bin.
set -euo pipefail
ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)
PARENT=${1:-/tmp}
OUT=${2:-$ROOT/tests/fixtures/resume/claude-level-and-model.json}
PY=${AGENTVOICE_PY:-$HOME/.local/share/agentvoice/venv/bin/python}
USAGE_FILE=$HOME/.local/state/omarchy/agents/usage/claude.json
# bench/scratch_pin.py makes it (realpath, then mkdtemp inside /tmp or a
# folder of yours there) and prints its device and inode; every removal goes
# through a descriptor on that folder, checked against them, and never
# follows a link: the credentials copy is unlinked relative to claude/
# opened with O_NOFOLLOW, and the folder is emptied only while it is still
# the one made (G3 round 2: $S/claude swapped for a link to elsewhere would
# have taken `rm -f "$S/claude/..."` out of the scratch folder).
PIN=("$PY" -I -B "$ROOT/bench/scratch_pin.py")
MADE=$("${PIN[@]}" make "$PARENT" record-claude.) || exit 2
read -r S_DEV S_INO S <<<"$MADE"
# The credentials first, then the scratch folder; REC_KEEP=1 keeps the folder.
cleanup() {
  "${PIN[@]}" forget "$S_DEV" "$S_INO" "$S" claude/.credentials.json || true
  if [ -n "${REC_KEEP:-}" ]; then echo "kept: $S"
  else "${PIN[@]}" remove "$S_DEV" "$S_INO" "$S" || true; fi
}
trap cleanup EXIT
trap 'exit 130' INT TERM HUP
mkdir -p "$S"/{h,config,data,state,run,claude,proj,code}
chmod 700 "$S" "$S/run" "$S/claude"
cp -r "$ROOT/daemon" "$S/code/daemon"
find "$S/code" -name __pycache__ -prune -exec rm -rf {} +
install -m 600 "$HOME/.claude/.credentials.json" "$S/claude/.credentials.json"
LEFT=$(jq -r '((.claudeAiOauth.expiresAt / 1000) - now) / 60 | floor' "$S/claude/.credentials.json")
echo "sign-in minutes left: $LEFT"
if [ "$LEFT" -lt 60 ]; then
  echo "STOP: fewer than 60 minutes left on the sign-in; refresh Claude's sign-in first"
  exit 3
fi
USAGE=$(jq '[.limits[] | select(.label == "Session (5-hour)") | .percent][0]' "$USAGE_FILE")
echo "claude 5h usage before: $USAGE"
if ! awk -v u="$USAGE" 'BEGIN{exit !(u != "null" && u <= 0.50)}'; then
  echo "STOP: usage past 50% (or unreadable)"; exit 4
fi

env -i HOME="$S/h" XDG_CONFIG_HOME="$S/config" XDG_DATA_HOME="$S/data" \
  XDG_STATE_HOME="$S/state" XDG_RUNTIME_DIR="$S/run" CLAUDE_CONFIG_DIR="$S/claude" \
  PATH=/usr/bin:/bin LANG=C.UTF-8 REC_SCRATCH="$S" REC_CODE="$S/code" \
  PYTHONDONTWRITEBYTECODE=1 \
  "$PY" -I -B "$ROOT/tests/fixtures/resume/record_claude.py" "$OUT"
echo "claude 5h usage after: $(jq '[.limits[] | select(.label == "Session (5-hour)") | .percent][0]' "$USAGE_FILE")"
