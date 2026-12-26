#!/usr/bin/env bash
# preview.sh on a compositor of its own: a headless sway with its own runtime
# directory, so nothing is drawn on the real screen and several can run at
# once. Takes the same options and target as preview.sh.
#
#   bench/preview/headless.sh --state bench/preview/states/showcase.json \
#     --size 1100x760 --out /tmp/me/shot settings
#
# HEADLESS_SCREEN=WxH sets the pretend monitor (default 3840x2160, scale 1).
# HEADLESS_RENDERER=pixman draws in software (default gles2, on the GPU).
#
# Nothing in the preview's environment leads to the real session: no Hyprland
# signature, no session bus, a private XDG_RUNTIME_DIR, and a `hyprctl` that
# answers from the headless monitor and refuses everything else. That is not a
# sandbox: the preview still runs as you, with your files.
# Give every concurrent run its own --out.
set -euo pipefail

here=$(cd "$(dirname "$0")" && pwd)
screen=${HEADLESS_SCREEN:-3840x2160}
[[ $screen =~ ^[0-9]+x[0-9]+$ ]] || { echo "HEADLESS_SCREEN takes WxH" >&2; exit 2; }
command -v sway >/dev/null || { echo "headless.sh needs sway" >&2; exit 2; }

# Read once from the real Hyprland so corners and gaps look as they do on the
# desktop. Empty when there is none, which leaves the theme's defaults.
options=$(hyprctl -j --batch "getoption decoration:rounding ; getoption general:gaps_out ; getoption animations:enabled" 2>/dev/null || true)

# /tmp, not TMPDIR: socket paths must stay under 108 bytes.
rt=$(mktemp -d /tmp/avhl.XXXXXX)
sway_pid="" child="" watch=""
cleanup() {
  [ -n "$watch" ] && kill "$watch" 2>/dev/null || true
  [ -n "$child" ] && kill -- "-$child" 2>/dev/null && wait "$child" 2>/dev/null || true
  [ -n "$sway_pid" ] && kill "$sway_pid" 2>/dev/null && wait "$sway_pid" 2>/dev/null || true
  rm -rf "$rt"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP

unset HYPRLAND_INSTANCE_SIGNATURE HYPRLAND_CMD DISPLAY WAYLAND_DISPLAY WAYLAND_SOCKET DBUS_SESSION_BUS_ADDRESS SWAYSOCK
export XDG_RUNTIME_DIR="$rt"

mkdir "$rt/bin"
printf '%s' "$options" > "$rt/options.json"
cat > "$rt/bin/hyprctl" <<STUB
#!/usr/bin/env bash
case "\$*" in
  "monitors -j"|"-j monitors")
    echo '[{"name":"HEADLESS-1","x":0,"y":0,"width":${screen%x*},"height":${screen#*x},"scale":1,"transform":0,"focused":true}]' ;;
  *--batch*getoption*) cat '$rt/options.json' ;;
  "binds -j"|"-j binds") echo '[]' ;;
  *) echo "headless preview: hyprctl \$* refused" >&2; exit 1 ;;
esac
STUB
chmod +x "$rt/bin/hyprctl"
export PATH="$rt/bin:$PATH"

cat > "$rt/sway.conf" <<CONF
xwayland disable
swaybg_command -
swaynag_command -
default_border none
output HEADLESS-1 mode --custom $screen position 0 0 scale 1
CONF
WLR_BACKENDS=headless WLR_LIBINPUT_NO_DEVICES=1 WLR_RENDERER="${HEADLESS_RENDERER:-gles2}" \
  SWAYSOCK="$rt/sway.sock" sway -c "$rt/sway.conf" > "$rt/sway.log" 2>&1 &
sway_pid=$!
socket=""
for _ in $(seq 1 100); do
  for s in "$rt"/wayland-*; do [ -S "$s" ] && socket=${s##*/}; done
  [ -n "$socket" ] && [ -S "$rt/sway.sock" ] && break
  kill -0 "$sway_pid" 2>/dev/null || break
  sleep 0.1
done
if [ -z "$socket" ] || [ ! -S "$rt/sway.sock" ]; then
  echo "headless sway did not start:" >&2
  cat "$rt/sway.log" >&2
  exit 1
fi

# A process group of its own, so stopping it takes qs and any sleep with it.
WAYLAND_DISPLAY="$socket" setsid "$here/preview.sh" "$@" &
child=$!
# A SIGKILLed wrapper runs no trap (and sway drops a parent-death signal), so
# something else has to notice and take both down.
( trap - EXIT INT TERM HUP
  while kill -0 $$ 2>/dev/null; do sleep 2; done
  kill -- "-$child" "$sway_pid" 2>/dev/null || true
  rm -rf "$rt" ) >/dev/null 2>&1 &
watch=$!
rc=0
wait "$child" || rc=$?
child=""
exit "$rc"
