#!/usr/bin/env bash
# Render one of the plugin's QML surfaces in a throwaway Quickshell, beside
# the live shell, and screenshot it with grim.
#
#   bench/preview/preview.sh [options] TARGET
#
# TARGET is a file in bench/preview/targets/ without the .qml: it becomes the
# throwaway shell's shell.qml, with Omarchy's Commons and Ui copied next to it
# (copies -- Quickshell does not resolve the singletons through a symlink) and
# this plugin's QML under plugin/.
#
# What it guards against, because the copy runs on the machine you are using:
#   - keyboard focus: every WlrKeyboardFocus.Exclusive in the copies becomes
#     None, so a preview never takes the keyboard from whoever is typing;
#   - settings: `omarchy` on PATH is a stub that logs `omarchy bar set ...` to
#     <out>.writes instead of writing shell.json, so clicking around a preview
#     changes nothing real. Everything else passes through to the real one;
#   - installers: the floating-terminal launcher is a stub that logs what it
#     was handed to <out>.writes, so Repair, Install and Remove Agent Voice
#     run nothing from a preview; so are the editor and pager launchers
#     (Open bindings file, Changelog, License, README);
#   - agent folders: `agentvoice agents ...` runs this checkout's agentfs.py
#     with XDG_DATA_HOME in the scratch directory, so an instructions box
#     saved in a preview writes nothing any real agent reads. A target finds
#     that folder in PREVIEW_DATA, and an export lands in the scratch
#     directory, never in ~/Downloads.
#
# Options:
#   --theme NAME   a theme from /usr/share/omarchy/themes (default: current)
#   --out PATH     screenshot path; with --shots N, PATH-1.png ... PATH-N.png
#   --size WxH    crop to a box that size in the middle of the screen
#   --screen WxH  draw the settings overlay as if the screen were that size
#                  (margins on its layer surface in the copy), centred on the
#                  focused monitor and no larger than it; --size defaults to
#                  the same box. For a small screen on a big monitor (W6)
#   --corner C     with --size, take the box from a corner instead:
#                  top-right or top-left (the bar's icon, its popup and the
#                  readout are drawn there, not in the middle)
#   --wait S       seconds before the first shot (default 3)
#   --shots N      how many screenshots (default 1)
#   --gap S        seconds between shots (default 1.5)
#   --arg STRING   handed to the target as PREVIEW_ARG
#   --state FILE   show the daemon as running with this state file: it is
#                  copied into a scratch runtime directory, and `agentvoice`
#                  on PATH becomes a stub that answers is-active with yes and
#                  does nothing else, so no real service is started or
#                  stopped. For screenshots of states the machine is not in.
#   --service-off  show the daemon as never started (M28: a fresh install,
#                  for first-run setup): a scratch runtime directory with no
#                  state file, and an `agentvoice` stub that answers
#                  is-active with no. Starting the service is logged.
#   --live-config  give it a scratch copy of shell.json (XDG_CONFIG_HOME points
#                  at it) and make the stub *apply* each `bar set` there with
#                  jq, so a write comes back through the store's reload the
#                  way it does on the real shell. The round trip is where
#                  rebuild bugs live (a card shutting on every save); the
#                  real shell.json is still never touched.
#   --config FILE  --live-config, starting from FILE instead of a copy of the
#                  real shell.json (bench/preview/configs/ holds synthetic
#                  ones), so a screenshot or a clicks log holds no real
#                  agent, folder or setting and is the same on any machine
#   --scratch-data the overlay reads a scratch data folder (saved chats,
#                  agent folders) seeded by targets/TARGET.seed.py when there
#                  is one, so a screenshot holds no real conversation
#   --keep         leave it running until Ctrl+C instead of exiting after the
#                  last shot (for poking at it by hand)
set -euo pipefail

here=$(cd "$(dirname "$0")" && pwd)
repo=$(cd "$here/../.." && pwd)
shell_src="${OMARCHY_PATH:-/usr/share/omarchy}/shell"
themes="${OMARCHY_PATH:-/usr/share/omarchy}/themes"

screen="" corner="" theme="" out="" size="" wait=3 shots=1 gap=1.5 arg="" keep=0 state="" live=0 scratch=0 cfgfile="" off=0
while [ $# -gt 0 ]; do
  case "$1" in
    --theme) theme=$2; shift 2 ;;
    --out) out=$2; shift 2 ;;
    --size) size=$2; shift 2 ;;
    --screen) screen=$2; shift 2 ;;
    --corner) corner=$2; shift 2 ;;
    --wait) wait=$2; shift 2 ;;
    --shots) shots=$2; shift 2 ;;
    --gap) gap=$2; shift 2 ;;
    --arg) arg=$2; shift 2 ;;
    --state) state=$(realpath "$2"); shift 2 ;;
    --service-off) off=1; shift ;;
    --keep) keep=1; shift ;;
    --live-config) live=1; shift ;;
    --config) cfgfile=$(realpath "$2"); live=1; shift 2 ;;
    --scratch-data) scratch=1; shift ;;
    -h|--help) sed -n '2,42p' "$0"; exit 0 ;;
    -*) echo "unknown option: $1" >&2; exit 2 ;;
    *) break ;;
  esac
done
target=${1:-}
if [ -z "$target" ] || [ ! -f "$here/targets/$target.qml" ]; then
  echo "usage: $0 [options] TARGET   (one of: $(cd "$here/targets" && ls *.qml | sed 's/\.qml$//' | tr '\n' ' '))" >&2
  exit 2
fi
[ -n "$out" ] || out="${TMPDIR:-/tmp}/agentvoice-preview-$target"
out=${out%.png}

tmp=$(mktemp -d "${TMPDIR:-/tmp}/agentvoice-preview.XXXXXX")
pid=""
cleanup() {
  [ -n "$pid" ] && kill "$pid" 2>/dev/null || true
  rm -rf "$tmp"
}
trap cleanup EXIT INT TERM

cp -r "$shell_src/Commons" "$shell_src/Ui" "$tmp/"
mkdir -p "$tmp/plugin" "$tmp/bin"
cp "$repo"/*.qml "$tmp/plugin/"
cp "$repo/manifest.json" "$tmp/plugin/"
# What About reads beside its QML (M26).
for f in CHANGELOG.md LICENSE README.md; do [ -f "$repo/$f" ] && cp "$repo/$f" "$tmp/plugin/"; done
[ -d "$repo/ui" ] && cp -r "$repo/ui" "$tmp/plugin/ui"
[ -d "$repo/pages" ] && cp -r "$repo/pages" "$tmp/plugin/pages"
# Under qs -p a directory without a qmldir does not see its own siblings as
# types ("Setup is not a type" from inside Settings.qml), so give it one.
for f in "$tmp"/plugin/*.qml; do
  n=$(basename "$f" .qml); echo "$n 1.0 $n.qml"
done > "$tmp/plugin/qmldir"
# (In a window of its own, headless.sh's HEADLESS_WINDOW, there is nobody else's
# keyboard to take, and typing in it has to work.)
[ "${HEADLESS_WINDOW:-}" = 1 ] || sed -i 's/WlrKeyboardFocus\.Exclusive/WlrKeyboardFocus.None/g' \
  $(find "$tmp/plugin" "$tmp/Ui" -name '*.qml')
if [ -n "$screen" ]; then
  read -r smw smh < <(hyprctl monitors -j | jq -r '.[] | select(.focused)
     | (if (.transform % 2) == 1 then [.height, .width] else [.width, .height] end) as $wh
     | "\(($wh[0] / .scale) | floor) \(($wh[1] / .scale) | floor)"')
  sw=${screen%x*} sh=${screen#*x}
  [ "$sw" -gt "$smw" ] && { echo "--screen: $sw is wider than this monitor ($smw); drawing $smw" >&2; sw=$smw; }
  [ "$sh" -gt "$smh" ] && { echo "--screen: $sh is taller than this monitor ($smh); drawing $smh" >&2; sh=$smh; }
  ml=$(( (smw - sw) / 2 )) mt=$(( (smh - sh) / 2 ))
  anchors='    anchors { top: true; bottom: true; left: true; right: true }'
  grep -qF "$anchors" "$tmp/plugin/Settings.qml" || { echo "--screen: the overlay's anchors line moved" >&2; exit 2; }
  sed -i "s|^$anchors\$|&\n    margins { left: $ml; right: $(( smw - sw - ml )); top: $mt; bottom: $(( smh - sh - mt )) }|" \
    "$tmp/plugin/Settings.qml"
  [ -n "$size" ] || size="${sw}x${sh}"
fi
cp "$here/targets/$target.qml" "$tmp/shell.qml"
# Helpers the targets share (anything in targets/ starting with a capital).
for f in "$here"/targets/[A-Z]*.qml; do cp "$f" "$tmp/"; done

if [ -n "$theme" ]; then
  [ -d "$themes/$theme" ] || { echo "no theme: $themes/$theme" >&2; exit 2; }
  mkdir -p "$tmp/state/omarchy/current"
  ln -s "$themes/$theme" "$tmp/state/omarchy/current/theme"
  # Color.qml builds the theme path from $HOME rather than XDG_STATE_HOME.
  sed -i "s|home + \"/.local/state\"|\"$tmp/state\"|" "$tmp/Commons/Color.qml"
fi

real_omarchy=$(command -v omarchy || true)
: > "$out.writes"
# A card left by an earlier run is not this run's question (M7).
rm -f "$out.card" "$out.permitted" "$out.permit" "$out.talk" "$out.changes"
: > "$out.chats"
config_env=()
apply=""
if [ "$live" -eq 1 ]; then
  real_cfg="${XDG_CONFIG_HOME:-$HOME/.config}"
  mkdir -p "$tmp/config/omarchy"
  # Everything else under ~/.config/omarchy is read-only to a preview, so
  # linked; shell.json is the one file it writes, so copied.
  for f in "$real_cfg"/omarchy/*; do
    [ "$(basename "$f")" = shell.json ] || ln -s "$f" "$tmp/config/omarchy/"
  done
  cp "${cfgfile:-$real_cfg/omarchy/shell.json}" "$tmp/config/omarchy/shell.json"
  cp "$tmp/config/omarchy/shell.json" "$out.shell.json.before"
  config_env=(XDG_CONFIG_HOME="$tmp/config")
  # `omarchy bar set ID KEY VALUE --json`: VALUE is JSON.
  apply="f='$tmp/config/omarchy/shell.json'
  jq --arg id \"\$3\" --arg k \"\$4\" --argjson v \"\$5\" \\
    '(.bar.layout[]?[]? | select(.id==\$id))[\$k] = \$v' \"\$f\" > \"\$f.new\" && mv \"\$f.new\" \"\$f\""
fi
cat > "$tmp/bin/omarchy" <<EOF
#!/usr/bin/env bash
if [ "\${1:-}" = bar ] && [ "\${2:-}" = set ]; then
  # PREVIEW_SET_DELAY: seconds a write takes, to imitate the real one.
  sleep "\${PREVIEW_SET_DELAY:-0}"
  printf '%s\n' "\$*" >> '$out.writes'
  $apply
  exit 0
fi
exec ${real_omarchy:-false} "\$@"
EOF
chmod +x "$tmp/bin/omarchy"

runtime_env=()
if [ "$off" -eq 1 ] && [ -n "$state" ]; then echo "--service-off and --state contradict each other" >&2; exit 2; fi
if [ "$off" -eq 1 ]; then
  mkdir -p "$tmp/run/agentvoice"
  chmod 700 "$tmp/run"
  printf '#!/usr/bin/env bash\n[ "${1:-}" = is-active ] && echo no\nexit 0\n' > "$tmp/bin/agentvoice.rest"
  chmod +x "$tmp/bin/agentvoice.rest"
  runtime_env=(XDG_RUNTIME_DIR="$tmp/run"
               WAYLAND_DISPLAY="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}/${WAYLAND_DISPLAY:-wayland-0}")
fi
if [ -n "$state" ]; then
  mkdir -p "$tmp/run/agentvoice"
  chmod 700 "$tmp/run"
  cp "$state" "$tmp/run/agentvoice/state"
  # Quickshell then cannot find Hyprland's socket and says so once; the
  # surfaces previewed here do not use it.
  printf '#!/usr/bin/env bash\n[ "${1:-}" = is-active ] && echo yes\nexit 0\n' > "$tmp/bin/agentvoice.rest"
  chmod +x "$tmp/bin/agentvoice.rest"
  # The Wayland socket lives in the real runtime directory, so it is named
  # by its full path once XDG_RUNTIME_DIR points elsewhere.
  runtime_env=(XDG_RUNTIME_DIR="$tmp/run"
               WAYLAND_DISPLAY="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}/${WAYLAND_DISPLAY:-wayland-0}")
fi

# The floating terminal runs installers: Repair, Install, the verifier
# trainer, and Remove Agent Voice (`install.sh --uninstall`). A preview that
# clicks one of those -- the confirms target confirms the removal on purpose
# -- must never run it, so in every mode the launcher only logs what it was
# handed (M1).
cat > "$tmp/bin/omarchy-launch-floating-terminal-with-presentation" <<STUB
#!/usr/bin/env bash
printf 'floating-terminal %s\n' "\$*" >> '$out.writes'
exit 0
STUB
chmod +x "$tmp/bin/omarchy-launch-floating-terminal-with-presentation"
# The widget summons the overlay through omarchy-shell (the tour hands its
# stops on this way, W2). In a preview that would open the real shell's
# overlay over whatever the person is doing: logged, never run.
cat > "$tmp/bin/omarchy-shell" <<STUB
#!/usr/bin/env bash
printf 'omarchy-shell %s\n' "\$*" >> '$out.writes'
exit 0
STUB
chmod +x "$tmp/bin/omarchy-shell"
# Other settings' Open bindings file and About's Changelog, License and
# README (M26) open an editor and a pager: logged, never opened.
# and so are a browser and whatever opens a file or a folder.
for launcher in omarchy-launch-editor omarchy-launch-tui omarchy-launch-browser xdg-open; do
  printf '#!/usr/bin/env bash\nprintf "%%s %%s\\n" %q "$*" >> %q\nexit 0\n' "$launcher" "$out.writes" \
    > "$tmp/bin/$launcher"
  chmod +x "$tmp/bin/$launcher"
done

# `agentvoice agents ...` writes the agent folders, which hold what every
# agent is told (merged plan, Phase 10). In a preview it always runs this
# checkout's agentfs.py against a scratch data folder, whatever the mode, so
# saving an instructions box in a preview never reaches a real agent. The
# rest goes to the stub above (--state) or to the real command.
mkdir -p "$tmp/data"
real_agentvoice=$(command -v agentvoice || true)
if [ ! -x "$tmp/bin/agentvoice.rest" ]; then
  printf '#!/usr/bin/env bash\nexec %q "$@"\n' "${real_agentvoice:-false}" > "$tmp/bin/agentvoice.rest"
  chmod +x "$tmp/bin/agentvoice.rest"
fi
# The tools found on this machine (M10) are read from Claude Code's and
# Codex's own settings and PATH. A preview never reads the real ones (a
# screenshot would show the person's own servers): `agentvoice agents` and
# `agentvoice tools` see a synthetic machine instead -- three Claude Code
# servers (one with a made-up key in its environment, which must never be
# drawn), one Codex server, and a PATH holding only two fake CLIs and what
# bin/agentvoice itself needs.
mkdir -p "$tmp/claude" "$tmp/codex" "$tmp/toolpath" "$tmp/run"
cat > "$tmp/claude/.claude.json" <<'JSON'
{"mcpServers": {
  "github": {"type": "stdio", "command": "npx", "args": ["-y", "@modelcontextprotocol/server-github"],
             "env": {"GITHUB_PERSONAL_ACCESS_TOKEN": "ghp_PREVIEWFAKE0000000000"}},
  "linear": {"type": "http", "url": "https://mcp.linear.app/mcp", "headers": {"Authorization": "Bearer PREVIEWFAKE"}},
  "desktop-control": {"type": "stdio", "command": "python3", "args": ["-I", "/opt/desktop-control/server.py"]}},
 "projects": {}}
JSON
printf '[mcp_servers.filesystem]\ncommand = "npx"\nargs = ["-y", "@modelcontextprotocol/server-filesystem", "/srv"]\n' > "$tmp/codex/config.toml"
for c in gh stripe; do printf '#!/bin/sh\nexit 0\n' > "$tmp/toolpath/$c"; chmod +x "$tmp/toolpath/$c"; done
for c in bash dirname readlink python3; do
  w=$(command -v "$c" || true); [ -n "$w" ] && ln -sf "$w" "$tmp/toolpath/$c"
done
# And the skills those CLIs find by themselves (M11): two of Claude Code's
# (one over the size a skill may be copied at), a claude.ai synced one, one
# of Codex's and one in ~/.agents/skills (and, since M31, one in both) -- whose home is a scratch one, so
# the person's own ~/.agents/skills is never read either.
mkskill() {  # folder name description [extra-bytes]
  mkdir -p "$1"
  printf -- '---\nname: %s\ndescription: %s\n---\n\nSteps for the preview.\n' "$2" "$3" > "$1/SKILL.md"
  [ -n "${4:-}" ] && head -c "$4" /dev/zero | tr '\0' 'x' >> "$1/SKILL.md"
  return 0
}
mkskill "$tmp/claude/skills/weekly-report" weekly-report "Write the weekly report from the week's notes. Use when asked for the weekly report."
printf '#!/bin/sh\necho report\n' > "$tmp/claude/skills/weekly-report/make.sh"; chmod +x "$tmp/claude/skills/weekly-report/make.sh"
mkskill "$tmp/claude/skills/big-guide" big-guide "A long style guide." 21000
mkskill "$tmp/claude/skills/synced/bucket/docx" docx "Make and edit Word documents."
mkskill "$tmp/codex/skills/deploy-site" deploy-site "Deploy the website. Use when asked to ship it."
mkskill "$tmp/home/.agents/skills/crash-notes" crash-notes "Read a core dump and say why a program crashed."
# M31: one both programs have, so it is communal by itself (every agent has it).
mkskill "$tmp/claude/skills/screen-notes" screen-notes "Take notes from a screenshot. Use when asked what is on screen."
mkskill "$tmp/codex/skills/screen-notes" screen-notes "Take notes from a screenshot. Use when asked what is on screen."
real_python="${AGENTVOICE_PYTHON:-$HOME/.local/share/agentvoice/venv/bin/python}"
[ -x "$real_python" ] || real_python=python3
real_config="${XDG_CONFIG_HOME:-$HOME/.config}"
# PYTHONDONTWRITEBYTECODE: this checkout's daemon runs from the clone, and a
# preview run beside the check must not leave __pycache__ in it (found in M15).
tools_env="PYTHONDONTWRITEBYTECODE=1 CLAUDE_CONFIG_DIR='$tmp/claude' CODEX_HOME='$tmp/codex' XDG_RUNTIME_DIR='$tmp/run' XDG_STATE_HOME='$tmp/xdgstate' PATH='$tmp/toolpath' HOME='$tmp/home' AGENTVOICE_PYTHON='$real_python'"

# About and Other settings (M26) read the install, the journal, the keys and
# what is on PATH. A preview shows none of the machine's own: a synthetic
# bindings.lua and a fake hyprctl that has loaded all but one of its lines; a
# synthetic journal (a fake journalctl, holding a transcript line the report
# must leave out); a stamp from a made-up install; fake claude and codex on a
# PATH of their own; a day of usage numbers saying claude has answered. Copy,
# Check for updates and the local-server probe reach the clipboard or the
# network, so the stub only logs them and answers with fixed text.
mkdir -p "$tmp/about/hypr" "$tmp/about/bin" "$tmp/data/agentvoice/app" "$tmp/data/agentvoice/stats"
cat > "$tmp/about/hypr/bindings.lua" <<'LUA'
-- >>> agentvoice keybinds (added by install.sh, removed by --uninstall)
o.bind("F8", "Talk to the agent (push-to-talk)", "agentvoice talk")
o.bind("F8", "End the turn (push-to-talk)", "agentvoice talk-end", { release = true })
o.bind("SUPER + ALT + X", "Stop the agent talking", "agentvoice interrupt")
o.bind("SUPER + ALT + M", "Release or re-engage the mic", "agentvoice mic")
-- <<< agentvoice keybinds
LUA
cat > "$tmp/about/bin/hyprctl" <<'SH'
#!/bin/sh
cat <<'JSON'
[{"modmask": 0, "key": "F8", "description": "Talk to the agent (push-to-talk)", "has_description": true, "dispatcher": "__lua", "arg": "40", "release": false},
 {"modmask": 0, "key": "F8", "description": "End the turn (push-to-talk)", "has_description": true, "dispatcher": "__lua", "arg": "41", "release": true},
 {"modmask": 72, "key": "X", "description": "Stop the agent talking", "has_description": true, "dispatcher": "__lua", "arg": "42", "release": false}]
JSON
SH
cat > "$tmp/about/bin/journalctl" <<'SH'
#!/bin/sh
t=1795000000000000
for m in "  knobs: shell.json[duaneoca.agentvoice] · build 0.2.0 (abc1234)" \
         "  wake: sherpa-onnx @ 0.20 (theo, sora, full stop) + second check" \
         "  ● wake Theo  go ahead (1.2s to start)" "  4.1s audio, whisper 512ms, 0ms waited" \
         "  PREVIEW-TRANSCRIPT the launch code is walrus" "  [Read]" "  agent 6.3s, first token 410ms" \
         "  heard → spoke in 2.4s  (pause 1.3s · whisper 0.5s · claude warm 0.4s · first sentence 0.1s · voice 0.1s)"; do
  t=$((t + 1000000))
  printf '{"MESSAGE": "%s", "SYSLOG_IDENTIFIER": "python", "__REALTIME_TIMESTAMP": "%s"}\n' "$m" "$t"
done
SH
printf '#!/bin/sh\necho 4.5.0-3\n' > "$tmp/about/bin/omarchy-version"
for c in claude codex; do printf '#!/bin/sh\nexit 0\n' > "$tmp/about/bin/$c"; done
chmod +x "$tmp/about/bin/"*
for c in bash sh cat dirname readlink python3 git systemctl; do
  w=$(command -v "$c" || true); [ -n "$w" ] && ln -sf "$w" "$tmp/about/bin/$c"
done
printf '0.2.0 (abc1234)\ncommit=abc1234def5678abc1234def5678abc1234def56\nbranch=detached\ninstalled=2026-11-23T09:30:00-07:00\n' \
  > "$tmp/data/agentvoice/app/VERSION"
# Not for a target that seeds its own numbers (overview.seed.py): its 9
# turns landed in the same day's file as these 12, and the Overview target
# read 21 (found in M29; failing since M26 added this).
if [ ! -f "$here/targets/$target.seed.py" ]; then
  printf '{"v": 1, "day": "%s", "answered": {"claude": 12}, "turns": {"main": {"wake": 12}}}' "$(date +%F)" \
    > "$tmp/data/agentvoice/stats/$(date +%F).json"
fi
about_env="PYTHONDONTWRITEBYTECODE=1 XDG_DATA_HOME='$tmp/data' XDG_RUNTIME_DIR='$tmp/run' PATH='$tmp/about/bin' AGENTVOICE_PYTHON='$real_python'"

# Starting, stopping or toggling the real service, typing to a real agent or
# answering its permission question is never what a preview means, and since
# Phase 10 a start also migrates the real agent folders: those are logged and
# do nothing, in every mode.
cat > "$tmp/bin/agentvoice" <<STUB
#!/usr/bin/env bash
# Every branch below that runs this checkout's CLI runs it from the clone.
export PYTHONDONTWRITEBYTECODE=1
case "\${1:-}" in
  agents)
    # PREVIEW_AGENTS_DELAY: seconds each call takes, to draw "Reading…".
    sleep "\${PREVIEW_AGENTS_DELAY:-0}"
    # An export with no folder named would land in the real ~/Downloads.
    if [ "\${2:-}" = export ] && [ \$# -eq 3 ]; then
      mkdir -p '$tmp/exports'; set -- "\$@" '$tmp/exports'
    fi
    # An agent's environment variables (M17) live under XDG_CONFIG_HOME, which
    # is the real one unless --live-config: always a scratch folder here, so a
    # preview never writes, or reads back, a real key.
    if [ "\${2:-}" = env ]; then
      mkdir -p '$tmp/envconfig'
      env XDG_CONFIG_HOME='$tmp/envconfig' XDG_DATA_HOME='$tmp/data' $tools_env '$repo/bin/agentvoice' "\$@"; exit \$?
    fi
    env XDG_CONFIG_HOME="\${XDG_CONFIG_HOME:-$real_config}" XDG_DATA_HOME='$tmp/data' $tools_env '$repo/bin/agentvoice' "\$@"; exit \$? ;;
  skills)
    # Skills on this machine (M11): the synthetic one above, and a copy
    # given from Unused lands in the scratch data folder.
    env XDG_CONFIG_HOME="\${XDG_CONFIG_HOME:-$real_config}" XDG_DATA_HOME='$tmp/data' $tools_env '$repo/bin/agentvoice' "\$@"; exit \$? ;;
  notes)
    # Moving, copying and combining notes (M13): in the scratch data folder
    # only. Passed on to the real command, it would move a real note.
    env XDG_CONFIG_HOME="\${XDG_CONFIG_HOME:-$real_config}" XDG_DATA_HOME='$tmp/data' $tools_env '$repo/bin/agentvoice' "\$@"; exit \$? ;;
  tools)
    # The tools found on this machine (M10): the synthetic one above.
    env XDG_CONFIG_HOME="\${XDG_CONFIG_HOME:-$real_config}" XDG_DATA_HOME='$tmp/data' $tools_env '$repo/bin/agentvoice' "\$@"; exit \$? ;;
  chats)
    # Every chats call's argv, for a target to check that what was typed
    # (a search, a new title) went on stdin and never on the command line
    # (M18). Only the argv: stdin is not read here.
    printf '%s\n' "\$*" >> '$out.chats'
    # Start fresh (M15) and Continue end or change a real agent's
    # conversation through the real daemon's socket, whatever the data
    # folder: a preview only logs them.
    # Under --scratch-data a Continue the stub "accepts" marks the chat
    # current in the scratch index, as the daemon would, so the Chats page
    # can show it ready; PREVIEW_CONTINUE=refuse answers as a refusal does.
    if [ "\${2:-}" = continue ]; then
      printf 'agentvoice %s\n' "\$*" >> '$out.writes'
      sleep "\${PREVIEW_CONTINUE_DELAY:-0}"
      if [ "\${PREVIEW_CONTINUE:-}" = refuse ]; then echo "agent “Sora” is quarantined: it carries on only its own chats" >&2; exit 1; fi
      if [ '$scratch' = 1 ] && [ "\${PREVIEW_CONTINUE:-}" != ignore ]; then
        PYTHONPATH='$repo/daemon' XDG_DATA_HOME='$tmp/data' '$real_python' -c 'import sys
from pathlib import Path
import os
from chats import ChatStore, owner_of
store = ChatStore(Path(os.environ["XDG_DATA_HOME"]) / "agentvoice/chats")
chat = store.load(sys.argv[1])
who = sys.argv[2] if len(sys.argv) > 2 and sys.argv[2] else owner_of(chat)
store.set_current("" if who == "main" else who, sys.argv[1])' "\${3:-}" "\${4:-}"
      fi
      exit 0
    fi
    case "\${2:-}" in new) printf 'agentvoice %s\n' "\$*" >> '$out.writes'; exit 0 ;; esac
    # Saved chats: from the scratch data folder under --scratch-data, so
    # sharing a chat in a preview touches no real one; else as before.
    if [ '$scratch' = 1 ]; then XDG_DATA_HOME='$tmp/data' exec '$repo/bin/agentvoice' "\$@"; fi
    # Without it, anything that writes would write a real chat (a Delete, a
    # Delete all, a rename, a pin, a share) or a real file (an export): only
    # logged. Reading (list, show, stats, search) passes through.
    case "\${2:-}" in
      delete|rename|pin|unpin|share|unshare|export|prune)
        printf 'agentvoice %s\n' "\$*" >> '$out.writes'; exit 0 ;;
    esac ;;
  stats)
    # The Overview's numbers (M21): always the scratch data folder -- seeded
    # by targets/overview.seed.py under --scratch-data, else empty -- so a
    # screenshot never shows real usage, and Clear stats (logged too) clears
    # only the scratch copy.
    if [ "\${2:-}" = clear ]; then printf 'agentvoice %s\n' "\$*" >> '$out.writes'; fi
    env XDG_DATA_HOME='$tmp/data' '$repo/bin/agentvoice' "\$@"; exit \$? ;;
  history)
    # Clearing this session's conversation is real and has no undo; a
    # preview's Clear button only logs it (M1). Reading passes through.
    if [ "\${2:-}" = clear ]; then printf 'agentvoice %s\n' "\$*" >> '$out.writes'; exit 0; fi ;;
  try)
    # Try it (M6) runs a real turn on a real agent and speaks: a preview
    # logs it, keeps the draft it was handed in <out>.try for a target to
    # check, and answers with a fixed line -- or refuses, under
    # PREVIEW_TRY=refuse -- having run nothing.
    IFS= read -r draft || true
    printf 'agentvoice %s\n' "\$*" >> '$out.writes'
    printf '%s\n' "\$draft" >> '$out.try'
    sleep "\${PREVIEW_TRY_DELAY:-0}"
    if [ "\${PREVIEW_TRY:-}" = refuse ]; then echo "another agent is answering; try again when it has finished" >&2; exit 1; fi
    echo "Hello from the preview: nothing was run."; exit 0 ;;
  pending)
    # The permission card (M7): what the daemon would hand the overlay, from
    # <out>.card when a target wrote one; else the real command as before.
    if [ -f '$out.card' ]; then cat '$out.card'; exit 0; fi ;;
  permit)
    # Answering a real agent's question is never what a preview means. The
    # verdict (argv) goes to <out>.writes and what came on stdin -- the
    # nonce and digest, never argv (M7) -- to <out>.permit; the answer is
    # the daemon's "allowed", or its refusal under PREVIEW_PERMIT=refuse.
    IFS= read -r line || true
    printf 'agentvoice %s\n' "\$*" >> '$out.writes'
    printf '%s\n' "\$line" >> '$out.permit'
    sleep "\${PREVIEW_PERMIT_DELAY:-0}"
    if [ "\${PREVIEW_PERMIT:-}" = refuse ]; then
      echo '{"ok": false, "text": "refused, and the question was denied: it was not started by the Omarchy shell"}'
      echo "agentvoice: refused" >&2; exit 1
    fi
    # A change that was saved (proposal.qml): what the daemon says of it.
    if [ -f '$out.permitted' ]; then cat '$out.permitted'; exit 0; fi
    echo '{"ok": true, "text": "allowed"}'; exit 0 ;;
  commands)
    # The command table (M24): this checkout's, never the installed build's,
    # reading the scratch shell.json under --config. It only reads, and the
    # page draws none of the agents' wake phrases, so nothing real is shown.
    env XDG_CONFIG_HOME="\${XDG_CONFIG_HOME:-$real_config}" XDG_DATA_HOME='$tmp/data' $tools_env '$repo/bin/agentvoice' "\$@"; exit \$? ;;
  voice)
    # Fetching, removing and sampling a voice (M25) change the real library
    # and play through the real speakers: a preview only logs them. The
    # end-to-end target voices needs the real command and says so with
    # PREVIEW_REAL_VOICE=1.
    if [ "\${PREVIEW_REAL_VOICE:-}" != 1 ]; then printf 'agentvoice %s\n' "\$*" >> '$out.writes'; exit 0; fi ;;
  crew)
    # The Crew map's validator (M9): this checkout's, against the scratch
    # shell.json under --config, so a preview checks what it saves with the
    # rules the daemon it ships with uses. It writes nothing. Run with the
    # scratch data and Claude Code folders the "app" case below uses (E5): an
    # application agent's approval is a fingerprint that covers both, so with
    # the real ones every approval in a seeded preview reads as stale.
    env XDG_CONFIG_HOME="\${XDG_CONFIG_HOME:-$real_config}" XDG_DATA_HOME='$tmp/data' $tools_env '$repo/bin/agentvoice' "\$@"; exit \$? ;;
  app)
    # Application agents (E1b). list, show and check only read: this
    # checkout's, against the scratch shell.json under --config, with the
    # synthetic CLI folders and a scratch data folder (the fingerprint key),
    # so nothing of the person's is approved or shown by accident. revoke
    # writes the settings: logged with a fixed answer, never run. Anything
    # else (there is no approve verb) gets the real usage line.
    case "\${2:-}" in
      revoke|remove)
        # Both only logged: remove would move a folder, and with no --config
        # that folder is the person's own.
        printf 'agentvoice %s\n' "\$*" >> '$out.writes'
        echo "\${2}d \${3:-}: its approval removed, 0 links removed"; exit 0 ;;
      confirm)
        # What the pages announce and confirm: kept in <out>.confirms, taken at
        # its word. Nothing real is asked.
        IFS= read -r line || true
        printf '%s\n' "\$line" >> '$out.confirms'
        printf '%s\n' "\$line" | python3 '$here/app_stub.py' - '$tmp/apps.json' '$tmp/config/omarchy/shell.json' confirm
        exit \$? ;;
      held)
        python3 '$here/app_stub.py' - '$tmp/apps.json' '$tmp/config/omarchy/shell.json' held; exit \$? ;;
      change)
        # An agent's own settings: only ever a file's (PREVIEW_APPS below), with
        # what the page sent kept in <out>.changes. Nothing real is changed.
        printf 'agentvoice %s\n' "\$*" >> '$out.writes'
        IFS= read -r line || true
        printf '%s\n' "\$line" >> '$out.changes'
        if [ -z "\${PREVIEW_APPS:-}" ]; then
          echo '{"ok": false, "code": "off", "why": "This preview has no settings engine."}'; exit 1
        fi
        printf '%s\n' "\$line" | python3 '$here/app_stub.py' "\$PREVIEW_APPS" '$tmp/apps.json' '$tmp/config/omarchy/shell.json' change "\${3:-}"
        exit \$? ;;
    esac
    # PREVIEW_APPS=FILE[#CASE]: the agents come from a saved report.
    if [ -n "\${PREVIEW_APPS:-}" ] && [ "\${2:-}" = list ]; then
      python3 '$here/app_stub.py' "\$PREVIEW_APPS" '$tmp/apps.json' '$tmp/config/omarchy/shell.json' list; exit \$?
    fi
    env XDG_CONFIG_HOME="\${XDG_CONFIG_HOME:-$real_config}" XDG_DATA_HOME='$tmp/data' $tools_env '$repo/bin/agentvoice' "\$@"; exit \$? ;;
  keys)
    # Other settings → Keys (M26): this checkout's reader over the synthetic
    # bindings.lua and fake hyprctl above. Reads only.
    env XDG_CONFIG_HOME='$tmp/about' $about_env '$repo/bin/agentvoice' "\$@"; exit \$? ;;
  about|diagnostics)
    # About (M26). The update check and Copy reach out (a remote, the
    # clipboard): logged, with a fixed answer. The rest is this checkout's
    # code over the synthetic install, journal and PATH above.
    if [ "\${2:-}" = updates ]; then
      printf 'agentvoice %s\n' "\$*" >> '$out.writes'
      echo '{"status": "current", "remote": "origin", "url": "https://github.com/example/agent-voice.git", "ref": "HEAD", "local": "abc1234", "remote_commit": "abc1234", "message": "Up to date with origin."}'
      exit 0
    fi
    if [ "\$1" = diagnostics ] && [ "\${2:-}" = copy ]; then
      printf 'agentvoice %s\n' "\$*" >> '$out.writes'
      echo '{"copied": true, "lines": 31, "chars": 1400}'
      exit 0
    fi
    env XDG_CONFIG_HOME="\${XDG_CONFIG_HOME:-$real_config}" $about_env '$repo/bin/agentvoice' "\$@"; exit \$? ;;
  endpoint)
    if [ "\${2:-}" = probe-local ]; then
      printf 'agentvoice %s\n' "\$*" >> '$out.writes'
      echo '[{"id": "ollama", "label": "Ollama", "port": 11434, "status": "answering", "models": 3}, {"id": "llamacpp", "label": "llama.cpp server", "port": 8080, "status": "nothing", "models": 0}]'
      exit 0
    fi ;;
  type)
    # Typing to a real agent (the popup, the Chats composer): logged with
    # the line it was handed in <out>.typed -- the words never in argv --
    # and answered as sent, or refused under PREVIEW_TYPE=refuse.
    IFS= read -r line || true
    printf 'agentvoice %s\n' "\$*" >> '$out.writes'
    printf '%s\n' "\$line" >> '$out.typed'
    sleep "\${PREVIEW_TYPE_DELAY:-0}"
    if [ "\${PREVIEW_TYPE:-}" = refuse ]; then echo "agentvoice is not running" >&2; exit 1; fi
    exit 0 ;;
  talk-to)
    # A chip's Talk (ET) opens the real microphone for a real agent: never
    # from a preview. Logged with the line the popup wrote on stdin in
    # <out>.talk, and answered as taken -- or refused as the daemon would,
    # under PREVIEW_TALK=muted|locked|not-panel.
    IFS= read -r line || true
    printf 'agentvoice %s\n' "\$*" >> '$out.writes'
    printf '%s\n' "\$line" >> '$out.talk'
    case "\${PREVIEW_TALK:-}" in
      muted|locked) echo "{\"ok\": false, \"code\": \"\$PREVIEW_TALK\", \"text\": \"refused\"}"; exit 1 ;;
      not-panel) echo '{"ok": false, "code": "not-panel", "text": "Talk is taken only from the Agent Voice popup (it was not started by the Omarchy shell)"}'; exit 1 ;;
    esac
    echo '{"ok": true, "code": "", "text": "Listening."}'; exit 0 ;;
  stop-agent)
    # A chip's Stop, and its background Stop once confirmed ("stop-agent ID
    # --background", which ends a real process): never the real daemon.
    # Logged as given, and the background stop on a line of its own in
    # <out>.writes too, so a target can tell which of the two a click ran.
    printf 'agentvoice %s\n' "\$*" >> '$out.writes'
    if [ "\${3:-}" = --background ]; then printf 'background stop %s\n' "\$2" >> '$out.writes'; fi
    exit 0 ;;
  start|stop|restart|toggle|enable|disable|mic|open-mic|interrupt|lock|unlock|talk|talk-end|wake-test|calibrate|pass|tasks|hud-preview|guide)
    printf 'agentvoice %s\n' "\$*" >> '$out.writes'; exit 0 ;;
esac
exec '$tmp/bin/agentvoice.rest' "\$@"
STUB
chmod +x "$tmp/bin/agentvoice"

# --scratch-data: the overlay reads the scratch data folder too (saved
# chats, agent folders), so a screenshot holds no real conversation. A
# target's own synthetic content, targets/TARGET.seed.py, is written there
# first.
data_env=()
if [ "$scratch" -eq 1 ]; then
  data_env=(XDG_DATA_HOME="$tmp/data")
  if [ -f "$here/targets/$target.seed.py" ]; then
    # PREVIEW_RUN: the scratch runtime folder (with --state), where a seed
    # may write this session's history.jsonl -- never the real one.
    PYTHONDONTWRITEBYTECODE=1 PREVIEW_DATA="$tmp/data/agentvoice" PREVIEW_ARG="$arg" \
      PREVIEW_RUN="$([ -n "$state" ] && echo "$tmp/run/agentvoice")" \
      python3 "$here/targets/$target.seed.py" "$repo/daemon"
  fi
fi

# What the daemon publishes about what each agent runs (M16): a target's
# targets/TARGET.run.json becomes the scratch runtime folder's runinfo.json,
# as if a daemon -- this script, whose pid it names -- had written it, and
# its "_live" part the init events' tools/live.json. The real daemon's file
# is never read: `agentvoice agents` runs with XDG_RUNTIME_DIR in $tmp/run.
if [ -f "$here/targets/$target.run.json" ]; then
  mkdir -p "$tmp/run/agentvoice/tools"
  chmod 700 "$tmp/run" "$tmp/run/agentvoice"
  jq --argjson pid "$$" '{daemon_pid: $pid, at: now, agents: .agents}' \
    "$here/targets/$target.run.json" > "$tmp/run/agentvoice/runinfo.json"
  jq '._live // {}' "$here/targets/$target.run.json" > "$tmp/run/agentvoice/tools/live.json"
  echo "$$" > "$tmp/run/agentvoice/pid"
fi

# The Crew map's layout file (M9) lives under XDG_STATE_HOME: a preview
# drags boxes into a scratch one, never the real one. Commons' theme path
# is built from $HOME (patched above), so this moves nothing else.
mkdir -p "$tmp/xdgstate/agentvoice"
# The settings window's size and text size: PREVIEW_WINDOW, the text of a
# window.json, draws any target in that window.
if [ -n "${PREVIEW_WINDOW:-}" ]; then printf '%s\n' "$PREVIEW_WINDOW" > "$tmp/xdgstate/agentvoice/window.json"; fi
state_env=(XDG_STATE_HOME="$tmp/xdgstate")

env "${runtime_env[@]}" "${config_env[@]}" "${data_env[@]+"${data_env[@]}"}" "${state_env[@]}" \
PATH="$tmp/bin:$PATH" PREVIEW_ARG="$arg" PREVIEW_WRITES="$out.writes" \
  PREVIEW_DATA="$tmp/data/agentvoice" PREVIEW_AGENTS_DELAY="${PREVIEW_AGENTS_DELAY:-0}" \
  PREVIEW_WAIT="$wait" PREVIEW_GAP="$gap" PREVIEW_FIXTURES="$repo/tests/fixtures" \
  qs -p "$tmp" > "$out.log" 2>&1 &
pid=$!

sleep "$wait"
if ! kill -0 "$pid" 2>/dev/null; then
  echo "quickshell exited early; log follows" >&2
  cat "$out.log" >&2
  exit 1
fi

# --size WxH crops to that box in the middle of the focused monitor, which is
# where the overlays centre themselves.
region=()
if [ -n "$size" ]; then
  # A monitor turned on its side (an odd transform) is as wide as it is
  # tall unturned: without the swap the box ran off its edge (found in W2).
  read -r mx my mw mh < <(hyprctl monitors -j | jq -r \
    '.[] | select(.focused)
     | (if (.transform % 2) == 1 then [.height, .width] else [.width, .height] end) as $wh
     | "\(.x) \(.y) \(($wh[0] / .scale) | floor) \(($wh[1] / .scale) | floor)"')
  w=${size%x*} h=${size#*x}
  [ "$w" -gt "$mw" ] && w=$mw
  [ "$h" -gt "$mh" ] && h=$mh
  case "$corner" in
    "") region=(-g "$((mx + (mw - w) / 2)),$((my + (mh - h) / 2)) ${w}x${h}") ;;
    top-right) region=(-g "$((mx + mw - w)),$my ${w}x${h}") ;;
    top-left) region=(-g "$mx,$my ${w}x${h}") ;;
    *) echo "--corner takes top-right or top-left" >&2; exit 2 ;;
  esac
elif [ -n "$corner" ]; then
  echo "--corner needs --size" >&2; exit 2
fi

if [ "$shots" -eq 1 ]; then
  grim "${region[@]}" "$out.png"
  echo "$out.png"
else
  for i in $(seq 1 "$shots"); do
    grim "${region[@]}" "$out-$i.png"
    echo "$out-$i.png"
    [ "$i" -lt "$shots" ] && sleep "$gap"
  done
fi

[ "$live" -eq 1 ] && cp "$tmp/config/omarchy/shell.json" "$out.shell.json.after"
# First-run setup's marker (M28), if a preview wrote one.
if [ -f "$tmp/xdgstate/agentvoice/setup.json" ]; then cp "$tmp/xdgstate/agentvoice/setup.json" "$out.setup.json"; else rm -f "$out.setup.json"; fi
# The tour's marker (walkthrough plan), if a preview wrote one.
if [ -f "$tmp/xdgstate/agentvoice/tour.json" ]; then cp "$tmp/xdgstate/agentvoice/tour.json" "$out.tour.json"; else rm -f "$out.tour.json"; fi
# The Crew map's layout, if a preview saved one.
if [ -f "$tmp/xdgstate/agentvoice/crew-layout.json" ]; then cp "$tmp/xdgstate/agentvoice/crew-layout.json" "$out.layout.json"; else rm -f "$out.layout.json"; fi

if [ "$keep" -eq 1 ]; then
  echo "running; Ctrl+C to stop (log: $out.log, writes: $out.writes)" >&2
  wait "$pid"
fi
