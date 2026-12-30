#!/bin/bash
# Install the agentvoice daemon.
#
# The bar widget arrives with `omarchy plugin add`, which clones this repo into
# ~/.config/omarchy/plugins/duaneoca.agentvoice/. That gets you the icon and
# the settings screen, but the thing that listens is a Python daemon with a
# few hundred megabytes of models behind it -- so it is a separate, explicit
# step, the way Omarchy installs Voxtype.
#
#   ./install.sh              interactive
#   ./install.sh --yes        no prompts, core engine only
#   ./install.sh --yes --oww  no prompts, plus openWakeWord
#   ./install.sh --sherpa     plus sherpa-onnx keyword spotting
#   ./install.sh --uninstall  take it all back off again
#   ./install.sh --dev        run from this checkout instead of a copy
#
# The daemon installs into ~/.local/share/agentvoice/app rather than running
# from the plugin directory, because `omarchy plugin remove` is an rm -rf and
# would otherwise delete the code a running service is executing -- and this
# script with it, leaving no way to finish the job.
set -euo pipefail

ROOT="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")" && pwd)"
DATA="${XDG_DATA_HOME:-$HOME/.local/share}/agentvoice"
VENV="$DATA/venv"
MODELS="$DATA/models"
APP="$DATA/app"
BINDIR="$HOME/.local/bin"
UNITDIR="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
PYTHON_VERSION=3.13

# True when this script is the installed copy rather than a checkout or the
# plugin directory -- which changes what it is safe to delete. Both sides are
# resolved because either can be a symlink.
#
# A *dev* install is the exception, and the reason for the -L test: --dev
# points $APP at the checkout, so afterwards every path resolves to the same
# place and a plain `./install.sh` from that checkout decided it was already
# installed and left the link in place. There was then no way back to a real
# install short of deleting $APP by hand.
SELF_IS_APP=0
if [[ ! -L $APP ]] \
   && [[ "$(readlink -f "$ROOT")" == "$(readlink -f "$APP")" ]]; then
  SELF_IS_APP=1
fi

ASSUME_YES=0
WANT_OWW=""
WANT_SHERPA=""
UNINSTALL=0
WITH_WIDGET=0
KEYBINDS=""
WANT_VOICE_ARG=""
DEV=0
for arg in "$@"; do
  case "$arg" in
    --yes|-y) ASSUME_YES=1 ;;
    --uninstall|--remove) UNINSTALL=1 ;;
    --with-widget) WITH_WIDGET=1 ;;
    --keybinds) KEYBINDS=1 ;;
    # Named explicitly rather than read from settings, so the widget can ask
    # for a voice the instant it is chosen without waiting for `omarchy bar
    # set` to land -- reading the setting here would race the write.
    --voice=*) WANT_VOICE_ARG="${arg#*=}" ;;
    --no-keybinds) KEYBINDS=0 ;;
    --dev) DEV=1 ;;
    --oww|--openwakeword) WANT_OWW=1 ;;
    --no-oww) WANT_OWW=0 ;;
    --sherpa) WANT_SHERPA=1 ;;
    --no-sherpa) WANT_SHERPA=0 ;;
    *) echo "unknown option: $arg" >&2; exit 2 ;;
  esac
done

have() { command -v "$1" >/dev/null 2>&1; }

# Checked up front rather than discovered at the download step, with the
# environment already built and the models missing. Not for an uninstall:
# removal downloads nothing, and refusing to run because a tool the *install*
# needs has since been removed strands the user with something they cannot
# take off. CI found that one -- its runners have no bsdtar.
if [[ $UNINSTALL == 0 ]]; then
  missing=""
  for tool in curl bsdtar jq; do have "$tool" || missing="$missing $tool"; done
  if [[ -n ${missing// } ]]; then
    echo "  missing required tools:$missing" >&2
    echo "  install them with: omarchy pkg add$missing" >&2
    exit 1
  fi
fi
say()  { if have gum; then gum style --foreground 4 "  $*"; else echo "  $*"; fi; }
ok()   { if have gum; then gum style --foreground 2 "  $*"; else echo "  $*"; fi; }
warn() { if have gum; then gum style --foreground 3 "  $*"; else echo "  $*" >&2; fi; }

ask() {
  local prompt="$1"
  (( ASSUME_YES )) && return 1
  if have gum && [[ -t 0 ]]; then gum confirm "$prompt"; else
    read -r -p "  $prompt [y/N] " a; [[ ${a,,} == y* ]]
  fi
}

# --- keybinds ---------------------------------------------------------------
# The push-to-talk key, the interrupt and the mic release were printed for the
# user to paste, on the grounds that bindings.lua is theirs. Which is true, and
# the result was that they went unbound: a key nobody has bound is a feature
# nobody has. Offered instead, with three rules -- ask first, never overwrite a
# key that is already bound, and put the file back if Hyprland rejects it.
# Markers, not prose. The first version said "remove these if you remove the
# plugin", which is a chore handed to the user by something that could do it
# itself -- and not reliably findable afterwards. Anything written into someone
# else's file has to be removable by the thing that wrote it.
KEYBIND_BEGIN='-- >>> agentvoice keybinds'
KEYBIND_END='-- <<< agentvoice keybinds'
KEYBIND_LINES="
$KEYBIND_BEGIN (added by install.sh, removed by --uninstall)
o.bind(\"F8\", \"Talk to the agent (push-to-talk)\", \"agentvoice talk\")
o.bind(\"F8\", \"End the turn (push-to-talk)\", \"agentvoice talk-end\", { release = true })
o.bind(\"SUPER + ALT + X\", \"Stop the agent talking\", \"agentvoice interrupt\")
o.bind(\"SUPER + ALT + M\", \"Release or re-engage the mic\", \"agentvoice mic\")
$KEYBIND_END"

# Hyprland reloads bindings.lua on save, so a bad edit is live at once and a
# broken one costs the user their keyboard. Shared by both directions: check,
# and put the file back if it is rejected.
reload_hypr_or_restore() {
  local file="$1" backup="$2"
  have hyprctl || return 0
  hyprctl reload >/dev/null 2>&1 || true
  # A healthy `hyprctl configerrors` prints two newlines and nothing else, so
  # blank lines have to be ignored; filtering only "ok" treated that whitespace
  # as an error and undid every good change.
  if [[ -n "$(hyprctl configerrors 2>/dev/null | grep -vE '^(ok)?$' || true)" ]]; then
    mv "$backup" "$file"
    hyprctl reload >/dev/null 2>&1 || true
    return 1
  fi
  return 0
}

# Take out exactly what was put in, and nothing else. Bindings mentioning
# agentvoice outside the markers were written or moved by hand: they are named
# on the way out rather than deleted, because guessing wrong here deletes
# someone's own work.
remove_keybinds() {
  local file="${XDG_CONFIG_HOME:-$HOME/.config}/hypr/bindings.lua"
  [[ -f $file ]] || return 0

  # -e, because the marker starts with "--" and grep parses that as the end of
  # its own options: without it the match silently never happened and the block
  # was left in place while the uninstall reported success.
  if grep -qF -e "$KEYBIND_BEGIN" "$file" \
     && ! grep -qF -e "$KEYBIND_END" "$file"; then
    # Half a marker pair is not something to guess at. The filter below walks
    # forward from the begin marker looking for the end one, so with the end
    # marker gone -- edited out by hand, or lost to a merge -- it would drop
    # every line to the bottom of the file. Hyprland raises no config error
    # about a shorter file, so the rollback would not fire either, and it
    # would print "Removed the keybinds".
    warn "${file/#$HOME/~} has the agentvoice start marker but not the end one,"
    warn "so it was left alone. Delete these lines by hand:"
    grep -nF -e "$KEYBIND_BEGIN" -A6 "$file" | sed 's/^/    /' >&2
  elif grep -qF -e "$KEYBIND_BEGIN" "$file"; then
    local backup="$file.agentvoice-backup.$(date -u +%Y%m%d%H%M%S)"
    cp "$file" "$backup"
    local tmp="$file.agentvoice-tmp.$$"
    # Buffered, so the blank line the block was appended after goes with it.
    # That separator sits outside the markers, so a line-at-a-time filter left
    # it behind and the file grew a blank line on every install-and-remove.
    # These files are a few dozen lines; reading it whole costs nothing.
    awk -v b="$KEYBIND_BEGIN" -v e="$KEYBIND_END" '
      { line[NR] = $0 }
      END {
        for (i = 1; i <= NR; i++) {
          if (line[i] == "" && i < NR && index(line[i + 1], b) == 1) continue
          if (index(line[i], b) == 1) {
            while (i <= NR && index(line[i], e) != 1) i++
            continue
          }
          print line[i]
        }
      }' "$file" >"$tmp" && mv "$tmp" "$file"
    if reload_hypr_or_restore "$file" "$backup"; then
      ok "Removed the keybinds from ${file/#$HOME/~} (backup: ${backup/#$HOME/~})"
    else
      warn "Hyprland rejected the edit, so ${file/#$HOME/~} was put back."
    fi
  fi

  local loose
  loose="$(grep -n 'agentvoice ' "$file" 2>/dev/null || true)"
  if [[ -n $loose ]]; then
    echo
    warn "These mention agentvoice and were not added by this, so they stay:"
    printf '%s\n' "$loose" | sed 's/^/    /' >&2
  fi
}

offer_keybinds() {
  local file="${XDG_CONFIG_HOME:-$HOME/.config}/hypr/bindings.lua"

  show_keybinds() {
    echo
    printf '%s\n' "  Optional keybinds for ~/.config/hypr/bindings.lua:"
    printf '%s\n' "$KEYBIND_LINES" | sed 's/^/    /'
  }

  if [[ ! -f $file ]]; then
    # Not an Omarchy machine, or not one using bindings.lua. Print and leave.
    show_keybinds
    return 0
  fi

  # keybinds.py is standard library only, so any python will do.
  local python="${VENV:-}/bin/python"
  [[ -x $python ]] || python=python3

  if grep -q 'agentvoice talk' "$file"; then
    ok "Keybinds are already in ${file/#$HOME/~}"
    # The keys this used to write were Omarchy's own: opening Apps also muted
    # the microphone. The file is the user's, so it is said and not changed.
    local clashes
    clashes="$("$python" "$ROOT/daemon/keybinds.py" --clashes 2>/dev/null || true)"
    if [[ -n $clashes ]]; then
      warn "These keys also run something else, so one press does both:"
      printf '%s\n' "$clashes" | sed 's/^/    /' >&2
      warn "Change the agentvoice line in ${file/#$HOME/~} to a free key."
    fi
    return 0
  fi

  # Never take a key someone is already using: their own bindings, and
  # Omarchy's, which are in another file and were not looked at once. Hyprland
  # runs every binding on a key, so nothing is even shadowed: both run.
  local taken
  if ! taken="$("$python" "$ROOT/daemon/keybinds.py" --taken \
                "F8" "SUPER + ALT + X" "SUPER + ALT + M" 2>/dev/null)"; then
    warn "Could not check which keys are free, so none were added."
    show_keybinds
    return 0
  fi

  if [[ -n $taken ]]; then
    warn "Not touching your keybinds: these keys are already in use:"
    printf '%s\n' "$taken" | sed 's/^/    /' >&2
    show_keybinds
    return 0
  fi

  # String comparison, not arithmetic: KEYBINDS is empty when neither flag was
  # passed, and (( "" == 0 )) is true -- which would have meant never asking.
  if [[ $KEYBINDS == 0 ]]; then show_keybinds; return 0; fi
  if [[ $KEYBINDS != 1 ]]; then
    show_keybinds
    echo
    ask "Add these to ${file/#$HOME/~}?" || return 0
  fi

  local backup="$file.agentvoice-backup.$(date -u +%Y%m%d%H%M%S)"
  cp "$file" "$backup"
  printf '%s\n' "$KEYBIND_LINES" >>"$file"

  if ! reload_hypr_or_restore "$file" "$backup"; then
    warn "Hyprland rejected the change, so your bindings.lua was put back."
    show_keybinds
    return 0
  fi
  ok "Added the keybinds to ${file/#$HOME/~} (backup: ${backup/#$HOME/~})"
}

# --- taking it off again ---------------------------------------------------
# Written because there was no way to. Something that installs a daemon, a
# systemd unit, two commands on PATH and the better part of a gigabyte should
# be able to remove them, and a project that cannot be uninstalled is a bad
# guest on somebody's machine.
#
# What it deliberately does not touch: your voice. The trained verifiers and
# the clips they were built from are twenty-five recordings each and cannot be
# regenerated by any amount of downloading. Nor the keyring, which holds API
# keys this never created. Both are named on the way out so the choice is
# yours rather than ours.
if [[ $UNINSTALL == 1 ]]; then
  echo
  if ! (( ASSUME_YES )) && ! ask "Remove the agentvoice engine, service and commands?"; then
    echo "  Left alone."
    # Non-zero on purpose. The widget's Remove button chains this with
    # `&& omarchy plugin remove`, so exiting 0 here would decline the engine
    # and delete the user interface anyway -- the opposite of the answer.
    exit 1
  fi
  say "Removing agentvoice."

  if systemctl --user list-unit-files agentvoice.service &>/dev/null; then
    systemctl --user disable --now agentvoice.service 2>/dev/null || true
  fi
  rm -f "$UNITDIR/agentvoice.service"
  systemctl --user daemon-reload 2>/dev/null || true
  ok "Stopped and removed the user service"

  # Only the symlinks this installed. They are created with `ln -sf` pointing
  # into $APP, so anything else of that name belongs to somebody else -- a
  # wrapper script of their own, or a different checkout -- and deleting it
  # would be this script tidying up after a program it did not install.
  REMOVED=0 FOREIGN=""
  for cmd in agentvoice agentvoice-train-verifier; do
    link="$BINDIR/$cmd"
    [[ -e $link || -L $link ]] || continue
    if [[ -L $link && "$(readlink "$link")" == "$APP/bin/$cmd" ]]; then
      rm -f "$link"
      REMOVED=1
    else
      FOREIGN="$FOREIGN\n    $link"
    fi
  done
  (( REMOVED )) && ok "Removed the commands from $BINDIR"
  if [[ -n $FOREIGN ]]; then
    warn "These are not the links this installed, so they stay:"
    printf "%b\n" "$FOREIGN" >&2
  fi

  rm -rf "$VENV" "$MODELS" "$DATA/omarchy-skill"
  ok "Removed the environment, the models and the Omarchy skill"

  # Last, because this script is usually running from inside it. That is
  # safe: bash holds the script's fd open, so the unlinked inode lives
  # until the last line runs. Measured, not assumed -- tests/test_uninstall.py
  # runs the installed copy and checks it reaches the end.
  if [[ -L $APP ]]; then rm -f "$APP"; else rm -rf "$APP"; fi
  ok "Removed the installed daemon"

  rm -rf "${XDG_RUNTIME_DIR:-/run/user/$(id -u)}/agentvoice"

  # The sections in Omarchy's Agents panel. After the service has stopped,
  # because stopping is when the daemon writes them one last time, as Off.
  # Never fatal: under `set -e` a record that could not be removed (a
  # read-only state directory, found by bench/install-in-a-box.sh) ended the
  # uninstall here with exit 1, leaving the voice directories below unchecked
  # and the data directory behind. A stale panel section is worth a warning,
  # not a half-finished uninstall.
  usage_dir="${XDG_STATE_HOME:-$HOME/.local/state}/omarchy/agents/usage"
  if ! rm -f "$usage_dir"/agentvoice-*.json 2>/dev/null; then
    warn "Could not remove agentvoice's sections from $usage_dir; delete agentvoice-*.json there by hand"
  fi

  remove_keybinds

  # Existing and holding something are different questions, and the first one
  # is the wrong one: install.sh creates these directories itself, so asking
  # `-d` meant promising to have kept twenty-five recordings that were never
  # made, and leaving two empty directories and a parent behind to prove it.
  KEPT=""
  for d in verifiers verifier-training wakewords; do
    [[ -d "$DATA/$d" ]] || continue
    if [[ -n "$(ls -A "$DATA/$d" 2>/dev/null)" ]]; then
      KEPT="$KEPT\n    $DATA/$d"
    else
      rmdir "$DATA/$d" 2>/dev/null || true
    fi
  done
  # Saved conversations (saveChats): what you said, kept because you asked
  # for it. Named on the way out rather than left as a reason the data
  # directory survived with nothing said.
  KEPT_CHATS=""
  if [[ -d "$DATA/chats" ]]; then
    if compgen -G "$DATA/chats/[0-9a-f]*.json" >/dev/null; then
      KEPT_CHATS="$DATA/chats"
    else
      rm -f "$DATA/chats/index.json" "$DATA/chats/.lock" 2>/dev/null || true
      rmdir "$DATA/chats" 2>/dev/null || true
    fi
  fi
  # rmdir, not rm -rf: it goes only if something above was genuinely kept.
  rmdir "$DATA" 2>/dev/null || true

  # The key file fallback, for machines with no keyring. The keyring gets
  # named on the way out and this did not, so a key left here survived
  # unmentioned -- and when there was none, an empty directory survived
  # instead. Same question as above, asked of the other parent.
  # Named for what is actually in there. "Non-empty" was close enough while
  # endpoint.key was the only thing this directory ever held; vocab.txt lives
  # here too now, and a removal that announces "an API key you put in a file"
  # about a word list is telling the user something untrue about their own
  # secrets -- which is the worst subject to be loose about.
  CFGDIR="${XDG_CONFIG_HOME:-$HOME/.config}/agentvoice"
  KEPT_KEY=""
  KEPT_CFG=""
  if [[ -d $CFGDIR ]]; then
    [[ -f "$CFGDIR/endpoint.key" ]] && KEPT_KEY="$CFGDIR/endpoint.key"
    # Anything else in there is the user's too, and worth naming without
    # calling it a credential.
    if [[ -n "$(find "$CFGDIR" -maxdepth 1 -type f ! -name endpoint.key -print -quit 2>/dev/null)" ]]; then
      KEPT_CFG="$CFGDIR"
    fi
    [[ -z $KEPT_KEY && -z $KEPT_CFG ]] && rmdir "$CFGDIR" 2>/dev/null || true
  fi

  echo
  ok "Done."
  cat <<NEXT

  The bar widget is Omarchy's to remove:
    omarchy plugin remove duaneoca.agentvoice

  Left alone on purpose, because this did not create them and you may
  want them again:
NEXT
  [[ -n $KEPT ]] && printf "  Your voice — recordings and trained verifiers:%b\n\n" "$KEPT"
  [[ -n $KEPT_CHATS ]] && printf "  Saved conversations (delete the folder to remove them):\n    %s\n\n" "$KEPT_CHATS"
  [[ -n $KEPT_KEY ]] && printf "  An API key you put in a file:\n    %s\n\n" "$KEPT_KEY"
  [[ -n $KEPT_CFG ]] && printf "  Your own settings files:\n    %s\n\n" "$KEPT_CFG"
  cat <<NEXT
  API keys in the login keyring:
    secret-tool search --all service agentvoice
    secret-tool clear service agentvoice endpoint <host>

  Whisper's model cache, shared with anything else using it:
    ~/.cache/huggingface        ($(du -sh ~/.cache/huggingface 2>/dev/null | cut -f1 || echo "not present"))

  Settings in ~/.config/omarchy/shell.json. Keybinds this added to
  ~/.config/hypr/bindings.lua were taken back out, with a backup; any you
  wrote yourself were named above and left alone.
NEXT
  # --- and the widget, if asked -------------------------------------------
  # This used to be chained in the widget's own Remove button:
  #
  #   install.sh --uninstall && omarchy plugin remove duaneoca.agentvoice --yes
  #
  # which worked until it did not. `omarchy plugin remove` disabled the plugin,
  # removed its entry from shell.json, and its `rm -rf` then stopped partway:
  # .git, bin/, Panel.qml and more gone, daemon/, Settings.qml and the rest
  # still there. Nothing held the directory and it had no unusual attributes,
  # so the removal was interrupted rather than refused. The next thing the user
  # saw was `omarchy plugin add` refusing, because the id was still in use, with
  # no hint that a previous removal had not finished.
  #
  # It lives here instead of in a QML string for two reasons: shell logic
  # assembled in QML is exactly how the Remove button once swallowed its own
  # --uninstall flag, and a half-removed widget should be reported by something
  # that can check for it.
  if (( WITH_WIDGET )); then
    echo
    if have omarchy; then
      omarchy plugin remove duaneoca.agentvoice --yes || \
        warn "omarchy could not remove the widget."
    else
      warn "No omarchy command here, so the widget was left alone."
    fi
    WIDGET_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/omarchy/plugins/duaneoca.agentvoice"
    if [[ -e $WIDGET_DIR ]]; then
      echo
      warn "The widget folder is still there, so this did not finish:"
      warn "    $WIDGET_DIR"
      warn "Adding the plugin again will refuse while it exists. Remove it with:"
      warn "    rm -rf \"$WIDGET_DIR\""
    fi
  fi

  exit 0
fi

# --- system packages ------------------------------------------------------
if ! have uv; then
  say "Installing uv (the official 'extra' repo package)…"
  # Each branch may legitimately not apply: no Omarchy helper, no tty to take a
  # password, no pkexec to ask graphically. Tolerate all three and judge by
  # whether uv is there afterwards -- unguarded, the last branch failed with
  # bash's own "pkexec: command not found" and exit 127, which names the wrong
  # problem and is the only thing a non-Omarchy machine would have seen.
  if have omarchy-pkg-add; then omarchy-pkg-add uv || true
  elif [[ -t 0 ]] && have sudo; then sudo pacman -S --needed --noconfirm uv || true
  elif have pkexec; then pkexec pacman -S --needed --noconfirm uv || true
  fi
fi

# uv is not in the dependency check at the top because this tries to install it.
# It still has to be here afterwards, and the message has to say so in the same
# terms as the others rather than as a stack of shell errors.
if ! have uv; then
  echo "  missing required tool: uv, and it could not be installed for you" >&2
  echo "  install it with: sudo pacman -S uv" >&2
  echo "  or see: https://docs.astral.sh/uv/getting-started/installation/" >&2
  exit 1
fi

for package in bubblewrap poppler; do
  tool=bwrap
  [[ $package == poppler ]] && tool=pdftotext
  if ! have "$tool"; then
    say "Installing $package…"
    if have omarchy-pkg-add; then omarchy-pkg-add "$package" || true
    elif [[ -t 0 ]] && have sudo; then sudo pacman -S --needed --noconfirm "$package" || true
    elif have pkexec; then pkexec pacman -S --needed --noconfirm "$package" || true
    fi
    if ! have "$tool"; then
      if [[ $package == poppler ]]; then
        say "Without poppler, file search can't read inside PDF files."
      else
        say "Without bubblewrap, file search and application agents on Antigravity don't work at all."
      fi
    fi
  fi
done

# Said, not installed: only Watcher's window pictures use these two.
if ! have grim || ! have tesseract; then
  say "Without grim and tesseract, Watcher's window pictures don't work."
fi

# --- interpreter and wheels -----------------------------------------------
# Deliberately a uv-managed CPython rather than /usr/bin/python: Arch is
# rolling, and a venv built against the system interpreter stops importing the
# next time Arch bumps it.
say "Creating the environment (CPython $PYTHON_VERSION, managed by uv)…"
mkdir -p "$DATA" "$MODELS" "$DATA/verifiers" "$DATA/wakewords"
# These hold recordings of somebody's voice and a model fitted to it, and a
# plain mkdir takes the user's umask -- 0755 by default on most distributions.
# Creating them loosely here is also what defeated the mode= on the Python
# side, since mkdir ignores it when the directory already exists.
chmod 700 "$DATA/verifiers" "$DATA/wakewords"
[[ -d $VENV ]] || uv venv --python "$PYTHON_VERSION" "$VENV" >/dev/null

say "Installing dependencies…"
VIRTUAL_ENV="$VENV" uv pip install --quiet -r "$ROOT/requirements.txt"

# Settings still override the default: if the wake engine is already set to
# openWakeWord, installing without it produces a daemon configured for an
# engine it cannot start. This used to run ahead of a prompt; it now runs ahead
# of the default being off.
if [[ -z $WANT_OWW ]] && have jq; then
  if [[ "$(jq -r '[.bar.layout[]?[]? | select(.id=="duaneoca.agentvoice")][0].engine // empty' \
        "${XDG_CONFIG_HOME:-$HOME/.config}/omarchy/shell.json" 2>/dev/null)" == "openwakeword" ]]; then
    say "Settings already use openWakeWord; installing it."
    WANT_OWW=1
  fi
fi

# No prompt here any more. openWakeWord is optional -- the default engine is
# Vosk and the daemon falls back to it -- but this asked during every fresh
# install, with gum's affirmative preselected, which is a demand wearing a
# question mark. An optional component belongs where someone goes looking for
# it, so the settings page offers it: the engine dropdown marks it as not
# installed, and choosing it explains and installs.
#
# `--yes` no longer implies it either. That was added because --yes used to
# reach ask(), which declines, so unattended installs silently skipped the
# engine with real rejection -- a sensible fix while this was a prompt. With no
# prompt, "yes to everything" has nothing to answer, and having --yes install a
# component the interactive path does not offer is the same inconsistency from
# the other side. --oww is the way to ask for it.
if [[ -z $WANT_OWW ]]; then
  WANT_OWW=0
  cat <<'WHY'

  Wake word: Vosk, which takes any phrase. It scores phonetic neighbours as
  high as the real one -- measured on a 2014 MacBook Pro, "hey cloud" scores
  1.00 against a "hey claude" grammar, which is how a podcast wakes it.

  openWakeWord has four fixed phrases, real rejection, and can be trained on
  your own voice. It is a further 154MB and is not installed by default.
  Choose it under Engine in the Agent Voice settings, or re-run this with
  --oww.

WHY
fi

if [[ $WANT_OWW == 1 ]]; then
  say "Installing openWakeWord…"
  VIRTUAL_ENV="$VENV" uv pip install --quiet -r "$ROOT/requirements-openwakeword.txt"
fi

# sherpa-onnx follows openWakeWord's rules: optional, never prompted for,
# asked for with --sherpa or by choosing it in the settings, and installed
# without asking when the settings already name it -- the same reason as
# above, a daemon configured for an engine it cannot start. Unlike
# openWakeWord it needs a model as well as a package; that is fetched with
# the others below.
if [[ -z $WANT_SHERPA ]] && have jq; then
  if [[ "$(jq -r '[.bar.layout[]?[]? | select(.id=="duaneoca.agentvoice")][0].engine // empty' \
        "${XDG_CONFIG_HOME:-$HOME/.config}/omarchy/shell.json" 2>/dev/null)" == "sherpa" ]]; then
    say "Settings already use sherpa-onnx; installing it."
    WANT_SHERPA=1
  fi
fi
WANT_SHERPA="${WANT_SHERPA:-0}"

# A Supertonic voice is spoken by sherpa-onnx as well, whatever the wake
# engine is, so one named with --voice or already chosen for any agent needs
# the package (and its own model, fetched with the others below). Without
# this a reinstall would leave a voice the settings ask for with nothing to
# run it, and the daemon speaking in a substitute.
WANT_SUPERTONIC=0
[[ ${WANT_VOICE_ARG:-} == supertonic_* ]] && WANT_SUPERTONIC=1
SHELL_JSON_FILE="${XDG_CONFIG_HOME:-$HOME/.config}/omarchy/shell.json"
if [[ $WANT_SUPERTONIC == 0 && -f $SHELL_JSON_FILE ]] && have jq; then
  if jq -e '[.bar.layout[]?[]? | select(.id=="duaneoca.agentvoice")][0]
            | [.voice, (.voiceAgents[]?.voice)]
            | any(type == "string" and startswith("supertonic_"))' \
       "$SHELL_JSON_FILE" >/dev/null 2>&1; then
    say "Settings already use a Supertonic voice; installing sherpa-onnx for it."
    WANT_SUPERTONIC=1
  fi
fi

if [[ $WANT_SHERPA == 1 || $WANT_SUPERTONIC == 1 ]]; then
  say "Installing sherpa-onnx…"
  VIRTUAL_ENV="$VENV" uv pip install --quiet -r "$ROOT/requirements-sherpa.txt"
fi

# --- models ----------------------------------------------------------------
# models.lock holds the revision to fetch voices from and a sha256 for every
# file either script downloads. See the comments in it.
MODELS_LOCK="$ROOT/models.lock"

# The recorded hash for a file, or nothing.
pinned_sha() {
  [[ -f $MODELS_LOCK ]] || return 0
  awk -v want="$1" '$1=="sha256" && $2==want {print $3; exit}' "$MODELS_LOCK"
}

# The piper-voices revision to fetch from. Falls back to `main` only when the
# lock is missing entirely, which is a development checkout mid-edit rather
# than an install.
PIPER_REV="$(awk '$1=="revision" && $2=="piper" {print $3; exit}' \
             "$MODELS_LOCK" 2>/dev/null || true)"
PIPER_REV="${PIPER_REV:-main}"
PIPER_BASE="https://huggingface.co/rhasspy/piper-voices/resolve/$PIPER_REV/en"

# Downloaded to a temp name, checked, and only then renamed into place.
#
# Two separate failures this closes. Writing straight to the final name meant
# a Ctrl-C, a dropped connection or a full disk left a truncated file -- and
# the "already here" check is by existence, so that file was never fetched
# again; the symptom is a voice that loads and says nothing. And nothing
# checked what arrived: the voices came from a mutable branch over a
# connection whose far end we take on trust.
#
# --proto '=https': these URLs are https, and a redirect to http:// is not
# something to follow quietly.
download() {
  local url="$1" dest="$2" name="${3:-$(basename "$2")}" tmp want got
  want="$(pinned_sha "$name")"
  if [[ -z $want ]]; then
    warn "no hash recorded for $name, so it is not installed."
    warn "Add it to models.lock with: ./bench/pin-models.sh > models.lock"
    return 1
  fi
  tmp="$(mktemp "$(dirname "$dest")/.download.XXXXXX")"
  if ! curl -fL --proto '=https' --progress-bar -o "$tmp" "$url"; then
    rm -f "$tmp"
    return 1
  fi
  got="$(sha256sum "$tmp" | cut -d' ' -f1)"
  if [[ $got != "$want" ]]; then
    rm -f "$tmp"
    warn "$name does not match the hash in models.lock:"
    warn "  expected $want"
    warn "  received $got"
    warn "Nothing was installed. Either the file upstream changed -- refresh"
    warn "the lock with ./bench/pin-models.sh -- or it was not the file."
    return 1
  fi
  mv -f "$tmp" "$dest"
}

fetch_vosk() {
  local dir="$MODELS/vosk-model-small-en-us-0.15"
  [[ -d $dir ]] && return 0
  say "Downloading the Vosk model (40MB)…"
  download https://alphacephei.com/vosk/models/vosk-model-small-en-us-0.15.zip \
    "$MODELS/.vosk.zip" vosk-model-small-en-us-0.15.zip
  bsdtar -xf "$MODELS/.vosk.zip" -C "$MODELS" && rm -f "$MODELS/.vosk.zip"
}

# The release is a 33MB archive holding several builds of one model; only the
# five files the daemon opens are kept (about 17MB). Extracted into a temp
# directory and moved into place whole, so an interrupted run never leaves
# a folder that looks installed -- paths.sherpa_model() checks every file.
SHERPA_MODEL=sherpa-onnx-kws-zipformer-zh-en-3M-2025-12-20
fetch_sherpa() {
  local dir="$MODELS/$SHERPA_MODEL" tmp
  [[ -f "$dir/tokens.txt" && -f "$dir/en.phone" ]] && return 0
  say "Downloading the sherpa-onnx keyword model (33MB)…"
  download "https://github.com/k2-fsa/sherpa-onnx/releases/download/kws-models/$SHERPA_MODEL.tar.bz2" \
    "$MODELS/.sherpa.tar.bz2" "$SHERPA_MODEL.tar.bz2" || return 1
  tmp="$(mktemp -d "$MODELS/.sherpa.XXXXXX")"
  if bsdtar -xf "$MODELS/.sherpa.tar.bz2" -C "$tmp" \
       "$SHERPA_MODEL/tokens.txt" "$SHERPA_MODEL/en.phone" \
       "$SHERPA_MODEL/encoder-epoch-13-avg-2-chunk-16-left-64.onnx" \
       "$SHERPA_MODEL/decoder-epoch-13-avg-2-chunk-16-left-64.onnx" \
       "$SHERPA_MODEL/joiner-epoch-13-avg-2-chunk-16-left-64.onnx"; then
    rm -rf "$dir"
    mv "$tmp/$SHERPA_MODEL" "$dir"
  else
    warn "Could not unpack the sherpa-onnx model; the daemon will use Vosk."
  fi
  rm -rf "$tmp" "$MODELS/.sherpa.tar.bz2"
}

# Ten voices in one 129MB archive; only the seven files the daemon opens are
# kept. The same shape as fetch_sherpa: verified, unpacked into a temporary
# directory and moved into place whole, so paths.supertonic_model(), which
# checks every file, never sees half of one.
SUPERTONIC_MODEL=sherpa-onnx-supertonic-3-tts-int8-2026-05-11
fetch_supertonic() {
  local dir="$MODELS/$SUPERTONIC_MODEL" tmp
  [[ -f "$dir/voice.bin" && -f "$dir/vocoder.int8.onnx" ]] && return 0
  say "Downloading the Supertonic voices (129MB)…"
  download "https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/$SUPERTONIC_MODEL.tar.bz2" \
    "$MODELS/.supertonic.tar.bz2" "$SUPERTONIC_MODEL.tar.bz2" || return 1
  tmp="$(mktemp -d "$MODELS/.supertonic.XXXXXX")"
  if bsdtar -xf "$MODELS/.supertonic.tar.bz2" -C "$tmp" \
       "$SUPERTONIC_MODEL/duration_predictor.int8.onnx" \
       "$SUPERTONIC_MODEL/text_encoder.int8.onnx" \
       "$SUPERTONIC_MODEL/vector_estimator.int8.onnx" \
       "$SUPERTONIC_MODEL/vocoder.int8.onnx" \
       "$SUPERTONIC_MODEL/tts.json" \
       "$SUPERTONIC_MODEL/unicode_indexer.bin" \
       "$SUPERTONIC_MODEL/voice.bin"; then
    rm -rf "$dir"
    mv "$tmp/$SUPERTONIC_MODEL" "$dir"
  else
    warn "Could not unpack the Supertonic voices; another voice will speak."
  fi
  rm -rf "$tmp" "$MODELS/.supertonic.tar.bz2"
}

# Takes a voice as the settings spell it: "ryan-medium" is American, and any
# other locale is written in ("en_GB-alan-medium").
fetch_voice() {
  local v="$1" loc=en_US
  if [[ $v =~ ^([a-z]{2}_[A-Z]{2})-(.*)$ ]]; then
    loc="${BASH_REMATCH[1]}"; v="${BASH_REMATCH[2]}"
  fi
  local name="${v%-*}" quality="${v##*-}"
  local dir="$MODELS/piper" file="$loc-$v.onnx"
  mkdir -p "$dir"
  [[ -f "$dir/$file" ]] && return 0
  local base="$PIPER_BASE/$loc/$name/$quality"
  say "Downloading the voice $file (60MB)…"
  download "$base/$file"      "$dir/$file"
  download "$base/$file.json" "$dir/$file.json"
}

# What the settings already ask for. An uninstall leaves shell.json alone,
# so a reinstall that fetched only the default would leave the voice set to
# something that is not there -- which degrades to silence with the reason in
# a log nobody reads.
configured() {
  local key="$1"
  local file="${XDG_CONFIG_HOME:-$HOME/.config}/omarchy/shell.json"
  have jq || return 0
  # Both guards matter under `set -e`. jq exits 2 on a file that is not there,
  # and this runs inside a command substitution being assigned, so that 2 left
  # the whole installer dead -- after 700MB of downloads, with nothing printed.
  # A machine with no shell.json is not an error: it is every machine where the
  # widget has not been configured yet, which is most of them on a first run.
  # Neither of the two machines this was written on could reproduce it.
  [[ -f $file ]] || return 0
  jq -r --arg k "$key" \
    '[.bar.layout[]?[]? | select(.id=="duaneoca.agentvoice")][0][$k] // empty' \
    "$file" 2>/dev/null || true
}

fetch_vosk
fetch_voice lessac-medium
if [[ $WANT_SHERPA == 1 ]]; then
  fetch_sherpa || warn "The sherpa-onnx model was not installed; the daemon will use Vosk."
fi
if [[ $WANT_SUPERTONIC == 1 ]]; then
  fetch_supertonic || warn "The Supertonic voices were not installed; another voice will speak."
fi

# Whatever was asked for on the command line, then whatever the settings ask
# for. Both, because a --voice run is also an install and the configured voice
# still has to be present afterwards.
# Deduplicated, and silent about the ones already here: fetch_voice announces
# a real download and returns early otherwise, so an extra line of its own said
# "fetching" twice for one voice and once for a voice already on disk.
# A Piper voice name, or nothing. Both sources are untrusted in the same way:
# the flag is built by the settings screen from shell.json, and `configured`
# reads shell.json directly. The name becomes a URL path and a filename, so a
# value of "../../x" or "a b" is not a voice, it is a different request.
#
# Shape only. Whether it is a voice this will actually install is decided by
# models.lock, in download(): a name with no recorded hash is refused there.
voice_name_ok() {
  [[ $1 =~ ^([a-z]{2}_[A-Z]{2}-)?[a-z][a-z0-9_]*-(x_low|low|medium|high)$ ]]
}

fetched=""
for v in "$WANT_VOICE_ARG" "$(configured voice)"; do
  [[ -n $v && $v != lessac-medium ]] || continue
  if ! voice_name_ok "$v"; then
    warn "ignoring \"$v\": that is not the shape of a Piper voice name"
    continue
  fi
  [[ " $fetched " == *" $v "* ]] && continue
  fetched="$fetched $v"
  # A Supertonic voice is not a Piper file: all ten arrived together above.
  [[ $v == supertonic_* ]] && continue
  fetch_voice "$v"
done

# --- the daemon itself -----------------------------------------------------
# Copied out of the plugin directory so removing the bar widget cannot delete
# a running service, and so the uninstaller survives to be run. In a checkout
# --dev links instead, because editing a copy and restarting the original is
# a bad afternoon.
# When $APP *is* where this script lives, `rm -rf "$APP"` deletes the source it
# is about to copy from; the cp then fails and set -e leaves an empty app/ and
# a broken install. That is reachable: the widget's Remove button runs
# $APP/install.sh, and a mis-passed flag once turned that into an install.
if (( SELF_IS_APP )); then
  ok "The daemon in $APP is already the one being installed"
elif [[ $DEV == 1 ]]; then
  rm -rf "$APP"
  ln -s "$ROOT" "$APP"
  ok "Linked $APP -> $ROOT (development)"
else
  # What is being replaced, read before it is deleted. A downgrade is
  # reachable and was silent: the panel's install offer runs install.sh out
  # of the plugin directory, which is a clone of the published repository, so
  # clicking it on a machine whose daemon came from a newer checkout puts the
  # older daemon back. That happened during testing and cost a round of it --
  # four fixes went backwards, including the speech gate, so `logSpeech` was
  # being honoured by code that did not have it and the setting looked broken
  # while behaving exactly as that older build was written to behave.
  #
  # Not refused, because installing over a newer build is legitimate: going
  # back to the published version is how you undo a bad checkout. Reported
  # instead, in both directions, so it cannot happen without being said.
  PREV_BUILD="$(head -1 "$APP/VERSION" 2>/dev/null || true)"
  rm -rf "$APP"
  mkdir -p "$APP"
  cp -r "$ROOT/daemon" "$ROOT/bin" "$ROOT/desktop" "$APP/"
  # The recording of each voice, which the Voice page plays for one that is
  # not downloaded yet. `agentvoice voice sample` runs from $APP, so that is
  # where it looks (voices.CLIPS). A tree without them still installs: the
  # button then says the voice is not downloaded, which is true.
  if [[ -d "$ROOT/samples" ]]; then cp -r "$ROOT/samples" "$APP/"; fi
  # The Guide's route and what it may point at come from the overlay's own
  # files (guide_points.STEPS_JS, INDEX_JS, MANIFEST), read from beside the
  # daemon so the tour and the Guide cannot drift apart. Without them every
  # Start ended in FileNotFoundError and nothing on screen.
  mkdir -p "$APP/ui"
  cp "$ROOT/ui/TourSteps.js" "$ROOT/ui/SettingsIndex.js" "$APP/ui/"
  cp "$ROOT/manifest.json" "$APP/"
  # What the Guide's search reads (guide_search.GUIDE_FILES), beside the
  # daemon for the same reason. A tree without them still installs: a guide
  # that is not there is left out of the search.
  mkdir -p "$APP/docs/app-agents"
  for f in README.md docs/app-agents/running.md; do
    if [[ -f "$ROOT/$f" ]]; then cp "$ROOT/$f" "$APP/$f"; fi
  done
  cp "$ROOT/install.sh" "$ROOT/requirements.txt" \
     "$ROOT/requirements-openwakeword.txt" "$ROOT/requirements-sherpa.txt" \
     "$ROOT/models.lock" "$APP/"

  # The stamp the daemon reads back for its banner, so the journal says which
  # build wrote the lines underneath it.
  NEW_BUILD="$(jq -r '.version // empty' "$ROOT/manifest.json" 2>/dev/null || true)"
  NEW_BUILD="${NEW_BUILD:-unversioned}"
  # Only when $ROOT is a checkout of its own: a copy unpacked inside some
  # other repository would otherwise be stamped with that one's commit.
  ROOT_IS_GIT=0
  [[ "$(git -C "$ROOT" rev-parse --show-toplevel 2>/dev/null || true)" == "$ROOT" ]] && ROOT_IS_GIT=1
  if [[ $ROOT_IS_GIT == 1 ]] && GIT_DESC="$(git -C "$ROOT" describe --always --dirty 2>/dev/null)"; then
    NEW_BUILD="$NEW_BUILD ($GIT_DESC)"
  fi
  # Line one is the build, as every install has written it (build_id and
  # PREV_BUILD above read only that). From master plan M26 the commit, the
  # branch ("detached" for a deploy checkout) and the time follow, for the
  # About page; diagnostics.read_stamp reads an older one-line stamp as
  # "unknown branch". Each line only when git or date gave an answer.
  {
    printf '%s\n' "$NEW_BUILD"
    if [[ $ROOT_IS_GIT == 1 ]] && STAMP_COMMIT="$(git -C "$ROOT" rev-parse HEAD 2>/dev/null)"; then
      printf 'commit=%s\n' "$STAMP_COMMIT"
      STAMP_BRANCH="$(git -C "$ROOT" symbolic-ref --short -q HEAD 2>/dev/null || true)"
      printf 'branch=%s\n' "${STAMP_BRANCH:-detached}"
    fi
    if STAMP_WHEN="$(date --iso-8601=seconds 2>/dev/null)"; then
      printf 'installed=%s\n' "$STAMP_WHEN"
    fi
  } > "$APP/VERSION"

  ok "Installed the daemon into $APP"
  if [[ -n $PREV_BUILD && $PREV_BUILD != "$NEW_BUILD" ]]; then
    ok "Build $NEW_BUILD, replacing $PREV_BUILD"
  else
    ok "Build $NEW_BUILD"
  fi
fi

# --- commands on PATH ------------------------------------------------------
mkdir -p "$BINDIR"
for cmd in agentvoice agentvoice-train-verifier; do
  ln -sf "$APP/bin/$cmd" "$BINDIR/$cmd"
done
ok "Installed agentvoice and agentvoice-train-verifier into $BINDIR"

# --- the Omarchy skill (plan 12b) -------------------------------------------
# Built from the omarchy commands installed here, so it matches this
# Omarchy. Never fatal: a machine without omarchy keeps whatever it had, and
# the daemon rebuilds it when the Omarchy version changes.
if skill_line="$("$VENV/bin/python" "$APP/daemon/omarchy_skill.py" build 2>/dev/null)"; then
  ok "${skill_line/#omarchy skill: /Omarchy skill: }"
else
  warn "Could not build the Omarchy skill; agents will search for commands instead"
fi

# --- service ---------------------------------------------------------------
# Written rather than copied, so the unit carries this checkout's real path.
mkdir -p "$UNITDIR"
sed -e "s|@ROOT@|$APP|g" -e "s|@VENV@|$VENV|g" \
    "$ROOT/desktop/agentvoice.service.in" > "$UNITDIR/agentvoice.service"
# Restart a daemon that is already running, so it picks up the code just
# installed. Without this the old process kept serving and a deployed fix
# could be reported as still broken, because it was. try-restart is a no-op
# when the service is not running, which is every first install.
restart_if_running() {
  systemctl --user try-restart agentvoice.service 2>/dev/null || true
}

# Unguarded, this was the last line of a successful install and could undo it:
# `set -e` turned a machine with no systemd user session -- a container, an ssh
# login without one, a distribution that is not using systemd -- into an exit
# after every file was already in place, with the failure attributed to
# nothing. The uninstall path has always tolerated this; the install path did
# not. Say what happened and carry on, because everything needed to start it by
# hand is installed by this point.
if ! systemctl --user daemon-reload 2>/dev/null; then
  warn "No systemd user session here, so the service was not registered."
  warn "The unit is at $UNITDIR/agentvoice.service; run 'agentvoice start' to"
  warn "run the daemon in the foreground instead."
fi
ok "Installed the user service"
restart_if_running

echo
ok "Done."
cat <<NEXT

  Add the bar widget, if you have not already:
    omarchy plugin add https://github.com/bluetooth47/agent-voice.git --enable

  Start listening:
    agentvoice start

  The Whisper model downloads on first use (~75MB).

NEXT

offer_keybinds
