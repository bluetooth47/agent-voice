"""A second Agent Voice daemon in a scratch folder, beside the real one.

This is the route the application agent bench (run.py) takes for every arm,
and the one the X nodes reuse: Crew lives inside the daemon, so a turn where
one agent asks another needs a daemon, and the person's own daemon (the
`agentvoice` user service) must not be touched.

What keeps the real one untouched. The first item is a guard -- the kernel
refuses -- and covers everything the daemon and its agents run, Bash
included; the rest narrow what the daemon even tries:

- **A sandbox (bubblewrap), the guard.** The daemon runs under `bwrap`: the
  whole filesystem read-only, the person's home folder replaced by an empty
  in-memory one with only ~/Documents and ~/Projects (read-only folders,
  mounted at their real paths, not links), the
  Agent Voice venv and the Python it runs on, the Whisper model's cache
  (used offline, so nothing is downloaded) and this checkout put back,
  `/tmp` and the person's runtime folder (`/run/user/<uid>`: the Wayland,
  PipeWire, Hyprland and session-bus sockets) replaced by empty ones, the
  system bus hidden, a minimal /dev (no sound devices), and the scratch
  folder the one writable place that lasts. It has PID and IPC namespaces
  of its own (`--unshare-pid`, `--unshare-ipc`): it sees and can signal
  only its own processes, not the person's daemon, shell or compositor, and
  shares no System V IPC or POSIX message queues with them. It dies with
  the bench (`--die-with-parent`). Common secret files and folders under
  Documents and Projects (`.env`, keys, `.ssh`, `.aws`, ... : SECRET_FILES,
  SECRET_DIRS) show as empty inside, rescanned at every start; a secret
  name that is a link makes the bench refuse to start (Refused). A secret
  file created while a daemon runs is not masked.

  **Not isolated:** the network namespace is the host's, because the CLI
  needs the network: anything listening on loopback, and abstract Unix
  sockets, are as reachable from inside as from the person's own shell.
  Everything else under Documents and Projects -- secrets the patterns miss,
  and anything under PRUNE folders such as .git or node_modules -- is
  readable by every arm. Documents and Projects are read-only inside: an
  agent that must write (a visualizer saving a chart, a file agent editing
  an index) must write under the scratch `work/` folder.
- **The sign-in, never on disk here.** CLAUDE_CONFIG_DIR is an in-memory
  folder inside the sandbox holding one file, `.credentials.json`, mounted
  read-only from the real one through a file descriptor (`--ro-bind-data`).
  No copy is written to the scratch folder, so none can outlive a crash or a
  kill; nothing else from ~/.claude is there (no settings, hooks, skills,
  plugins or history). It is refused when the access token expires within
  three hours, so the CLI has no reason to refresh it (a refresh could
  rotate the token the real folder holds; read-only, it cannot be written).
- **Its own folders.** XDG_CONFIG_HOME, XDG_DATA_HOME, XDG_STATE_HOME,
  XDG_CACHE_HOME, XDG_RUNTIME_DIR, TMPDIR and CLAUDE_CONFIG_DIR all point
  inside the scratch folder, and every path the daemon writes is derived
  from them (daemon/paths.py): settings (`config/omarchy/shell.json`,
  written by this module, never by `omarchy bar set`), agent folders,
  chats, cards, the crew socket, the state file, the Agents panel's
  records. **HOME is the real home's path**, which inside the sandbox is
  the empty in-memory home (anything written there is gone with the
  daemon), so `~` means the same to the model and to the permission hook
  that expands a manifest's `~/...`. Documents and Projects are the real
  folders, bound read-only at their real paths, so they are directories
  inside (a link there made `agentvoice app check` refuse `~/Documents/...`
  as "leads outside your home folder"); every secret mask is applied at
  those same paths, after the binds, since bwrap does not carry a mask over
  to a second bind of the same tree.
- **No microphone, no speaker.** It runs under daemon_shim.py, which puts a
  stand-in `sounddevice` in sys.modules (nomic/sounddevice.py), so PortAudio
  is never loaded in that process: input streams refuse to open, which the
  daemon answers by running on silence ("typed messages still work"), and
  output streams drop what they get. It is also started with `--no-speak`.
  Turns arrive the way `agentvoice type` sends them: a file in the scratch
  `$XDG_RUNTIME_DIR/agentvoice/typed/`.
- **Nothing on screen.** Commands that reach the desktop or the person
  (STUBS: `omarchy`, `omarchy-shell`, `notify-send`, `hyprctl`, the
  launchers, `xdg-open`, the clipboard, volume and media, `systemctl`,
  `loginctl`, `busctl`, `quickshell`, ...) are stubs first on PATH that log
  their name and do nothing; the session's bus, Wayland, Hyprland and
  Omarchy variables are dropped from the environment. A command named by
  its absolute path gets past a stub, but not past the sandbox: its sockets
  are not there.
- **A wrapper for `claude`.** First on PATH, it execs the real CLI with its
  stdout through stamp.py, so each stream-json line is logged with the time
  it reached the daemon (per process: `logs/<agent>-<pid>.jsonl`). For a
  specialist it also narrows the CLI to the specialist's own built-in tools
  (`--tools`) and drops Agent Voice's MCP config and plugin folder, because
  today's settings have no per-agent list of built-in tools (a recipe gap,
  written in FINDINGS). The process stays the daemon's direct child
  (`exec`), so the crew server's caller check (SO_PEERCRED ancestry) holds.

- **The scratch root is read-only inside**, except the folders the daemon
  writes (WRITABLE: run, state, data, cache, logs, work, tmp). A tool in
  there cannot plant a link in bin/, config/ or at the top of the root. In
  the folders it may write it can, so every write, delete, rename and
  append the bench itself makes under the root (outside the sandbox, with
  the person's rights) goes through `confined()`, which refuses a link on
  the way, and files are created with O_NOFOLLOW. Every open
  under the root, reads included, goes through `open_regular()`: no link
  (O_NOFOLLOW), no FIFO or device (refused, never blocked on or read), so a
  planted `logs/daemon.log` link or `/dev/zero` does nothing. Between tasks,
  with the daemon confirmed gone (stop() says so; run_one stops the run if
  it cannot), `sweep()` removes every link and non-regular file from the
  folders the daemon may write. A file mask binds
  /dev/null, not a file in the root that a link could stand in for. The home folder the account
  database names is hidden too when it is not $HOME.

The scratch folder carries a marker file; `build()` refuses a folder that
is not empty and has none, and `wipe()` deletes only a folder that has one.

Usage, from Python:

    with Scratch(root, settings, agents, wrap) as s:
        s.start(); s.wait_ready()
        sent = s.type("main", "where is ...")
        ...                      # read s.logs
"""
from __future__ import annotations

import errno
import json
import os
import pwd
import re
import shutil
import signal
import stat
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
PLUGIN_ID = "duaneoca.agentvoice"
VENV_PY = Path.home() / ".local/share/agentvoice/venv/bin/python"
REAL_MODELS = Path.home() / ".local/share/agentvoice/models"
VOSK = "vosk-model-small-en-us-0.15"
DISPATCHERS = str(Path.home() / ".local/state/omarchy/agent-accounts/bin")
#: Where the daemon's Whisper model is cached (faster-whisper, through
#: huggingface_hub). Shown read-only and used offline: nothing is downloaded.
HF_HUB = Path.home() / ".cache/huggingface/hub"
#: The desktop- and person-facing commands the bench daemon must not reach.
STUBS = ("notify-send", "omarchy", "omarchy-shell", "omarchy-launch-browser",
         "omarchy-launch-editor", "omarchy-launch-tui",
         "omarchy-launch-floating-terminal-with-presentation", "omarchy-system-lock",
         "omarchy-audio-output-volume", "omarchy-hyprland-session-locked", "omarchy-version",
         "omarchy-agent-usage-update", "hyprctl", "uwsm-app", "wl-copy", "wl-paste", "wpctl",
         "pactl", "pw-dump", "playerctl", "systemctl", "loginctl", "busctl", "xdg-open",
         "quickshell")
#: Environment variables that must not reach the scratch daemon: a Claude
#: Code session's own (the CLI would think it is nested in that one), the
#: person's folders, and the ways into the desktop session.
_DROP_PREFIXES = ("CLAUDE", "ANTHROPIC_", "OMARCHY_", "XDG_", "AGENTVOICE_", "DBUS_",
                  "WAYLAND_", "HYPRLAND_")
_DROP = {"DISPLAY", "XAUTHORITY", "SSH_AUTH_SOCK", "SWAYSOCK", "PULSE_SERVER",
         "PIPEWIRE_REMOTE", "GNUPGHOME", "GPG_AGENT_INFO", "KRB5CCNAME"}
#: Secret files and folders masked inside the sandbox when found under
#: ~/Documents or ~/Projects (Scratch.secrets).
SECRET_FILES = re.compile(r"^(?:\.env(?:\..+)?|\.netrc|\.pgpass|\.npmrc|\.pypirc|\.git-credentials|"
                          r"id_(?:rsa|dsa|ecdsa|ed25519)(?:\.pub)?|.*\.(?:pem|key|p12|pfx|kdbx|ovpn|"
                          r"keystore|jks|tfvars)|\.?credentials(?:\.json)?|secrets?\.(?:json|ya?ml|toml|env)|"
                          r"\.envrc|\.mcp\.json|client_secret.*\.json)$",
                          re.I)
#: Secret files known by the folder they sit in: (parent folder name, file name).
SECRET_IN = {(".claude", "settings.local.json")}
SAFE_NAMES = re.compile(r"\.(?:example|sample|template|dist)$", re.I)
SECRET_DIRS = {".ssh", ".gnupg", ".aws", ".docker", ".kube", ".password-store"}
#: Not searched for secrets: large, and not where a person keeps them.
PRUNE = {"node_modules", ".git", ".venv", "venv", "__pycache__", ".cache", ".tox", "site-packages"}
#: The file that marks a folder as a bench scratch folder.
MARKER = ".agentvoice-appbench"


class Refused(RuntimeError):
    """The bench will not start a daemon as things are (a secret-named link
    under Documents or Projects): the run stops, naming what to fix."""


class BenchError(RuntimeError):
    pass


def real_claude() -> str:
    """The real `claude` binary: whatever PATH finds past Omarchy's account
    dispatchers (which would pick a home folder of their own)."""
    for d in os.environ.get("PATH", "").split(os.pathsep):
        if not d or d == DISPATCHERS or "/omarchy/agent-accounts/" in d:
            continue
        cand = Path(d) / "claude"
        if cand.is_file() and os.access(cand, os.X_OK):
            return str(cand)
    raise BenchError("no claude binary on PATH (outside Omarchy's account dispatchers)")


def credentials_source() -> Path:
    home = os.environ.get("CLAUDE_CONFIG_DIR") or ""
    if not home:
        try:
            home = subprocess.run(["omarchy-agent-account-home", "claude"], capture_output=True,
                                  text=True, timeout=5).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            home = ""
    return Path(home or Path.home() / ".claude") / ".credentials.json"


def check_credentials(path: Path, now_ms: float | None = None, hours: float = 3.0) -> None:
    """Refuse a credentials file that is missing, or whose access token
    expires within `hours` (longer than a whole bench run). Reads one field;
    prints nothing of the file."""
    try:
        data = json.loads(path.read_text())
        expires = float(data["claudeAiOauth"]["expiresAt"])
    except (OSError, ValueError, KeyError, TypeError):
        raise BenchError(f"cannot read the expiry in {path}; sign in to Claude Code first")
    now_ms = time.time() * 1000 if now_ms is None else now_ms
    if expires - now_ms < hours * 3600 * 1000:
        raise BenchError(f"the Claude sign-in's access token expires within {hours:g} hours; run "
                         "any `claude` turn in your own folder first so it refreshes there, not "
                         "in the bench's copy")


#: The one stub that must not answer like the others: the daemon reads this
#: command's exit status as 0 locked, 1 unlocked, 2 undetermined
#: (wake_listen.session_locked), and a lock stops every turn under way.
LOCK_STUB = "omarchy-hyprland-session-locked"


def wrapper_script(real: str, logs: Path, narrow: dict[str, str]) -> str:
    """The `claude` wrapper. `narrow` maps a hand-made specialist's agent id
    (a voice agent) to the built-in tools it may have ("" for none).

    An application agent is found by the shape of its hook command, which
    ends `<id> CALLER FINGERPRINT` (a voice agent's ends at its id, the main
    agent's at `claude`). Its processes are filed under its id, and it is
    never narrowed: what it may use is Agent Voice's to enforce, from its
    manifest, and that is what a bench of it measures.

    `claude --version`, and only exactly that, is passed on and filed nowhere:
    `agentvoice app list` asks it, and that is no process of any agent."""
    cases = "".join(
        f"  *'permission_hook.py claude {aid}\"'*) who={aid}; tools='{tools}' ;;\n"
        for aid, tools in sorted(narrow.items()))
    return f"""#!/bin/bash
# Written by bench/app-agents/scratch.py for one bench run. See its docstring.
set -u
real='{real}'
logs='{logs}'
# The application agents' report asks which version this is: nobody's turn.
if [[ $# -eq 1 && $1 == --version ]]; then
  exec "$real" --version
fi
who=main
tools=
app=0
case "$*" in
{cases}esac
app_hook='permission_hook\\.py claude ([A-Za-z0-9._-]+) [^ "]+ [^ "]+"'
known_hook='permission_hook\\.py claude( [A-Za-z0-9._-]+)?"'
if [[ $who == main && $* =~ $app_hook ]]; then
  who=${{BASH_REMATCH[1]}}
  app=1
elif [[ $who == main && $* == *permission_hook.py* && ! $* =~ $known_hook ]]; then
  echo "bench: UNKNOWN HOOK SHAPE: a claude process whose hook command matches no known shape is filed as main; fix scratch.wrapper_script" >&2
  touch "$logs/unknown-hook-shape"
fi
args=("$@")
if [[ $who != main && $app == 0 ]]; then
  out=()
  skip=0
  for a in "${{args[@]}}"; do
    if (( skip )); then skip=0; continue; fi
    case $a in --mcp-config|--plugin-dir) skip=1; continue ;; esac
    out+=("$a")
  done
  args=("${{out[@]}}" --tools "$tools")
fi
exec > >(exec /usr/bin/python3 -I '{HERE / "stamp.py"}' "$logs/$who-$$.jsonl")
exec "$real" "${{args[@]}}"
"""


def stub_script(name: str, log: Path) -> str:
    """A stub that logs its name and exits 0, as every desktop command's
    does; except the lock detector, which exits 1: unlocked."""
    status = 1 if name == LOCK_STUB else 0
    return f"""#!/bin/bash
# A bench stub: the scratch daemon must not reach the desktop. Logs its name only.
umask 077
echo "$(date +%s) {name}" >> '{log}'
exit {status}
"""


def shell_json(settings: dict) -> dict:
    return {"bar": {"layout": {"right": [{"id": PLUGIN_ID, **settings}]}}}


def bwrap() -> str:
    found = shutil.which("bwrap")
    if not found:
        raise BenchError("the bench runs its daemon inside bubblewrap; install it "
                         "(`sudo pacman -S bubblewrap`)")
    return found


def group(pgid: int) -> list[int]:
    """The live processes in process group `pgid`, from /proc."""
    out = []
    for d in Path("/proc").iterdir():
        if not d.name.isdigit():
            continue
        try:
            fields = (d / "stat").read_text().rsplit(")", 1)[1].split()
        except (OSError, IndexError):
            continue
        if len(fields) > 2 and fields[2] == str(pgid) and fields[0] != "Z":
            out.append(int(d.name))
    return out


def _stat(pid: int) -> tuple[str, int, int] | None:
    """(state, process group, start time) of `pid`, from /proc."""
    try:
        f = (Path("/proc") / str(pid) / "stat").read_text().rsplit(")", 1)[1].split()
        return f[0], int(f[2]), int(f[19])
    except (OSError, IndexError, ValueError):
        return None


def member(pid: int, pgid: int) -> tuple[int, int] | None:
    """A pidfd for `pid`, and its start time, when the process it holds is a
    live member of group `pgid`; else None. The pidfd is opened first, then
    /proc read, then the pidfd checked still alive: so what /proc said is
    about the process the pidfd holds, never a later one given the same
    number. A signal sent through the pidfd reaches that process or none."""
    try:
        fd = os.pidfd_open(pid)
    except OSError:
        return None
    st = _stat(pid)
    try:
        signal.pidfd_send_signal(fd, 0)
    except OSError:
        os.close(fd)
        return None
    if st is None or st[0] == "Z" or st[1] != pgid:
        os.close(fd)
        return None
    return fd, st[2]


def confined(root: Path, path: Path) -> Path:
    """`path`, when it is `root` or lies under it with no link on any
    component below `root` and its real path inside `root`'s real path; else
    BenchError. Everything the bench does outside the sandbox under `root`
    (a write, a delete, a rename, a copy) asks this first: the sandboxed
    daemon and its agents can plant a link anywhere in the folders it may
    write, and the bench itself runs with the person's rights."""
    root, path = Path(root), Path(path)
    try:
        rel = path.relative_to(root)
    except ValueError:
        raise BenchError(f"{path} is not under the scratch folder {root}")
    cur = root
    for part in rel.parts:
        cur = cur / part
        if cur.is_symlink():
            raise BenchError(f"{cur} is a link, and the bench writes through none")
    real_root = os.path.realpath(root)
    if os.path.realpath(path) != os.path.join(real_root, *rel.parts).rstrip("/"):
        raise BenchError(f"{path} does not lead where it says, inside {root}")
    return path


def open_regular(root: Path, path: Path, flags: int, mode: int = 0o600) -> int:
    """An open descriptor of the regular file `path` under `root`: confined,
    never through a link (O_NOFOLLOW), never blocking on a FIFO (O_NONBLOCK
    for the open, cleared after), and BenchError when it is not a regular
    file (a FIFO, a device such as /dev/zero, a link, a folder). Every open
    the bench makes under the root, reads included, goes through here: the
    sandboxed daemon can plant any of those in the folders it writes."""
    confined(root, path)
    try:
        fd = os.open(path, flags | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC, mode)
    except OSError as e:
        if e.errno in (errno.ELOOP, errno.ENXIO, errno.EISDIR, errno.ENODEV):
            raise BenchError(f"{path} is not a plain file ({e.strerror}); something in the "
                             "sandbox planted it")
        raise
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise BenchError(f"{path} is not a regular file; something in the sandbox planted it")
        os.set_blocking(fd, True)
    except BaseException:
        os.close(fd)
        raise
    return fd


def foreign(root: Path) -> bool:
    """Whether `root` is a folder with something in it and no bench marker:
    somebody else's, not to be built in or deleted."""
    root = Path(root)
    try:
        return any(root.iterdir()) and not (root / MARKER).is_file()
    except FileNotFoundError:
        return False
    except NotADirectoryError:
        return True


#: The folders of the scratch root the sandboxed daemon may write; the rest of
#: the root (bin, config, the bench's own files) is read-only in there.
WRITABLE = ("run", "state", "data", "cache", "logs", "work", "tmp")


class Scratch:
    """One scratch daemon. `settings` is the widget's entry in shell.json;
    `folders` maps an agent id to {"role.md": ..., "instructions.md": ...}
    written into its agent folder before the daemon starts; `narrow` is the
    wrapper's specialist tool map."""

    def __init__(self, root: Path, settings: dict, folders: dict | None = None,
                 narrow: dict | None = None):
        self.root = Path(root)
        self.settings = settings
        self.folders = folders or {}
        self.narrow = narrow or {}
        self.proc: subprocess.Popen | None = None
        self.sandboxed = False
        #: The CLI the wrapper runs; the real one unless a test names a fake.
        self.claude_binary: str | None = None
        d = self.root
        self.config, self.data, self.state = d / "config", d / "data", d / "state"
        self.run, self.claude, self.bin = d / "run", d / "claude", d / "bin"
        self.work, self.logs = d / "work", d / "logs"
        self.cache, self.tmp = d / "cache", d / "tmp"
        self.rundir = self.run / "agentvoice"

    # --- building ---------------------------------------------------------

    def build(self) -> None:
        if foreign(self.root):
            raise BenchError(f"{self.root} is not empty and is not a bench scratch folder "
                             f"(no {MARKER}); name a new or empty folder")
        self.root.mkdir(parents=True, exist_ok=True)
        (self.root / MARKER).touch()
        for p in (self.config / "omarchy", self.data / "agentvoice/models", self.state, self.run,
                  self.claude, self.bin, self.work, self.logs, self.cache, self.tmp):
            confined(self.root, p).mkdir(parents=True, exist_ok=True)
        for p in (self.root, self.run, self.claude, self.logs, self.cache, self.tmp):
            confined(self.root, p).chmod(0o700)
        check_credentials(credentials_source())
        vosk = confined(self.root, self.data / "agentvoice/models" / VOSK)
        if not vosk.exists():
            # A copy (a reflink where the filesystem has them), never a link:
            # nothing the scratch daemon does can reach the real model.
            subprocess.run(["cp", "-r", "--reflink=auto", str(REAL_MODELS / VOSK), str(vosk)],
                           check=True)
        self._write(self.bin / "claude",
                    wrapper_script(self.claude_path(), self.logs, self.narrow), exe=True)
        for name in STUBS:
            self._write(self.bin / name, stub_script(name, self.logs / "stubs.log"), exe=True)
        self._write(self.config / "omarchy/shell.json",
                    json.dumps(shell_json(self.settings), indent=2))
        for aid, files in self.folders.items():
            folder = confined(self.root, self.data / "agentvoice/agents" / aid)
            folder.mkdir(parents=True, exist_ok=True)
            for name, text in files.items():
                self._write(folder / name, text)
        self._confirm()

    def _confirm(self) -> None:
        """What is in the made-up settings counts as confirmed (hold.py)."""
        done = subprocess.run([sys.executable, "-B", str(Path(__file__).with_name("confirmed.py"))],
                              env=self.env(), capture_output=True, text=True, timeout=60)
        if done.returncode:
            raise BenchError(f"the scratch settings could not be confirmed: {done.stderr[-400:]}")

    def claude_path(self) -> str:
        return self.claude_binary or real_claude()

    def _write(self, path: Path, text: str, exe: bool = False) -> None:
        """Write `path` under the root: refused through a link, created
        without following one, mode set on the open file."""
        confined(self.root, path.parent).mkdir(parents=True, exist_ok=True)
        fd = open_regular(self.root, path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC)
        with os.fdopen(fd, "w") as f:
            os.fchmod(f.fileno(), 0o700 if exe else 0o600)
            f.write(text)

    def rmtree(self, path: Path) -> None:
        """Delete a folder or file under the root, never through a link."""
        confined(self.root, path)
        if Path(path).is_dir():
            shutil.rmtree(path, ignore_errors=True)
        else:
            Path(path).unlink(missing_ok=True)

    def rename(self, src: Path, dst: Path) -> None:
        confined(self.root, src)
        confined(self.root, dst.parent).mkdir(parents=True, exist_ok=True)
        confined(self.root, dst)
        os.rename(src, dst)

    def append(self, path: Path, text: str) -> None:
        """Append a line to a file of the root, made without following a link."""
        fd = open_regular(self.root, path, os.O_WRONLY | os.O_CREAT | os.O_APPEND)
        with os.fdopen(fd, "a") as f:
            f.write(text)

    def read(self, path: Path) -> str:
        """The text of a regular file under the root (see open_regular)."""
        with os.fdopen(open_regular(self.root, path, os.O_RDONLY), "r", errors="replace") as f:
            return f.read()

    def read_logs(self) -> list[tuple[str, str, float, dict]]:
        """measure.read_logs(self.logs), reading through `read`: every parsed
        line of every `<agent>-<pid>.jsonl`, as (agent, process, time, event),
        in time order. A planted link or FIFO named like one is BenchError."""
        out = []
        for path in sorted(self.logs.glob("*-*.jsonl")):
            who = path.name.rsplit("-", 1)[0]
            for raw in self.read(path).splitlines():
                stamp, _, body = raw.partition("\t")
                try:
                    when, ev = float(stamp), json.loads(body)
                except ValueError:
                    continue
                if isinstance(ev, dict):
                    out.append((who, path.stem, when, ev))
        out.sort(key=lambda x: x[2])
        return out

    def sweep(self) -> None:
        """Remove every link and every file that is not a regular file (a
        FIFO, a socket, a device) from the folders the daemon may write,
        never following one. Run between tasks, with the daemon confirmed
        gone: what the last task planted must not reach the next."""
        for name in WRITABLE:
            top = confined(self.root, self.root / name)
            if not top.is_symlink() and not top.exists():
                continue
            if top.is_symlink() or not top.is_dir():
                raise BenchError(f"{top} should be a folder of the scratch root")
            for here, dirs, files in os.walk(top, followlinks=False):
                for entry in [*dirs, *files]:
                    path = Path(here) / entry
                    mode = os.lstat(path).st_mode
                    if stat.S_ISLNK(mode) or not (stat.S_ISREG(mode) or stat.S_ISDIR(mode)):
                        os.unlink(path)
                        if entry in dirs:
                            dirs.remove(entry)

    def unknown_hook_shape(self) -> bool:
        """Whether the wrapper saw a hook command of no known shape this task."""
        try:
            return stat.S_ISREG(os.lstat(self.logs / "unknown-hook-shape").st_mode)
        except OSError:
            return False

    def env(self) -> dict:
        env = {k: v for k, v in os.environ.items()
               if not k.startswith(_DROP_PREFIXES) and k not in _DROP}
        path = [p for p in env.get("PATH", "").split(os.pathsep)
                if p and p != DISPATCHERS and "/omarchy/agent-accounts/" not in p]
        env.update({
            "PATH": os.pathsep.join([str(self.bin), *path]),
            # The real home's path: inside the sandbox it is the empty
            # in-memory home, so `~` is the same place to the model and to
            # the permission hook. Everything that lasts is under XDG_*.
            "HOME": str(Path.home()), "TMPDIR": str(self.tmp),
            "XDG_CONFIG_HOME": str(self.config), "XDG_DATA_HOME": str(self.data),
            "XDG_STATE_HOME": str(self.state), "XDG_CACHE_HOME": str(self.cache),
            "XDG_RUNTIME_DIR": str(self.run),
            "CLAUDE_CONFIG_DIR": str(self.claude),
            "PYTHONDONTWRITEBYTECODE": "1",
            "HF_HUB_CACHE": str(HF_HUB), "HF_HUB_OFFLINE": "1", "HF_HUB_DISABLE_TELEMETRY": "1",
        })
        env.pop("PYTHONPATH", None)
        return env

    @staticmethod
    def homes() -> list[Path]:
        """The home folders hidden inside: $HOME's, and the one the account
        database names, which differ when HOME is set to something else
        (otherwise `--ro-bind / /` would show the real one whole)."""
        out = [Path.home()]
        try:
            real = Path(pwd.getpwuid(os.getuid()).pw_dir)
        except (KeyError, OSError):
            return out
        if real.is_absolute() and real not in out:
            out.append(real)
        return out

    def visible(self) -> list[Path]:
        """What of the person's home folder the sandbox shows, read-only."""
        real = Path.home()
        shown = [real / "Documents", real / "Projects", VENV_PY.parent.parent,
                 Path(os.path.realpath(VENV_PY)).parent.parent, REPO, HF_HUB]
        out = []
        for p in shown:
            if p.exists() and p not in out:
                out.append(p)
        return out

    @staticmethod
    def links() -> list[tuple[str, Path]]:
        """Links on the way from the venv's python to the interpreter it runs
        (uv keeps `cpython-3.13-...` as a link to `cpython-3.13.18-...`), as
        (target, link), made again inside the sandbox."""
        out = []
        try:
            raw = Path(os.readlink(VENV_PY))
        except OSError:
            return out
        raw = raw if raw.is_absolute() else VENV_PY.parent / raw
        for a in reversed(raw.parents):
            if a.is_symlink() and any(a.is_relative_to(h) for h in Scratch.homes()):
                out.append((os.readlink(a), a))
        return out

    def sandbox(self, cred_fd: int) -> list[str]:
        """The bwrap command line the daemon runs under (see the module
        docstring); `cred_fd` is an open descriptor of the real sign-in. A file
        mask is a bind of /dev/null (a source outside the scratch root, which
        nothing inside can replace by a link; bwrap's own `--ro-bind-data`
        refuses empty data).

        The scratch root is read-only in there; only WRITABLE folders of it
        are writable, so nothing inside can plant a link at the top of it,
        in bin/ or in config/."""
        runtime = os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
        argv = [bwrap(), "--die-with-parent", "--unshare-pid", "--unshare-ipc",
                "--ro-bind", "/", "/", "--dev", "/dev",
                "--proc", "/proc", "--tmpfs", "/tmp", "--tmpfs", runtime, "--tmpfs", "/run/dbus"]
        for h in self.homes():
            argv += ["--tmpfs", str(h)]
        for p in self.visible():
            argv += ["--ro-bind", str(p), str(p)]
        for target, link in self.links():
            argv += ["--symlink", target, str(link)]
        for path, is_dir in self.secrets():
            argv += (["--tmpfs", str(path), "--remount-ro", str(path)] if is_dir
                     else ["--dev-bind", "/dev/null", str(path)])
        argv += ["--ro-bind", str(self.root), str(self.root)]
        for name in WRITABLE:
            argv += ["--bind", str(self.root / name), str(self.root / name)]
        argv += ["--tmpfs", str(self.claude), "--chmod", "0700", str(self.claude),
                 "--ro-bind-data", str(cred_fd), str(self.claude / ".credentials.json"),
                 "--chdir", str(self.work)]
        return argv

    def secrets(self) -> list[tuple[Path, bool]]:
        """Common secret files and folders under ~/Documents and ~/Projects,
        as (path, is a folder), masked inside the sandbox: an empty file (the
        scratch folder's `empty`) or an empty folder stands where each was.
        An entry counts by its name, file names and folder names alike, and
        is masked as what it is (a folder named `.env` is hidden whole).
        Scanned again at every spawn, so a secret made between tasks is
        masked from the next one; one made while a daemon runs is not
        (the trees are bound live). Folders in PRUNE are not searched, and
        not masked.

        A secret-named entry that is a link is refused (Refused), never
        masked through: a mount would land on whatever the link points to at
        that moment, which may be anything (a system binary) and may change
        before bwrap mounts it. The check is made at spawn: a link swapped
        in after it and before bwrap mounts would not be caught. The
        sandboxed daemon cannot do that (Documents and Projects are
        read-only inside), so only a process outside the sandbox could,
        which is outside what the bench guards against.

        What the scan does not cover: a secret under a name the patterns do
        not know (a token in `notes.txt`), a secret inside the text of an
        ordinary file, anything under a PRUNE folder, and a secret made while
        a daemon runs. Everything else under Documents and Projects is
        readable by every arm."""
        found: list[tuple[Path, bool]] = []
        links: list[str] = []
        for top in ("Documents", "Projects"):
            for root, dirs, files in os.walk(Path.home() / top):
                for name in list(dirs) + files:
                    full = Path(root) / name
                    secret = (name in SECRET_DIRS or (Path(root).name, name) in SECRET_IN
                              or (SECRET_FILES.match(name) and not SAFE_NAMES.search(name)))
                    if name in dirs and (secret or name in PRUNE):
                        dirs.remove(name)
                    if not secret:
                        continue
                    if full.is_symlink():
                        links.append(str(full))
                    else:
                        found.append((full, full.is_dir()))
        if links:
            raise Refused("the bench will not start: these secret-named entries under Documents "
                          "or Projects are links, which it cannot mask safely: "
                          + ", ".join(links) + ". Remove the links.")
        return found

    def spawn(self, argv: list[str], log) -> subprocess.Popen:
        """Run `argv` inside the sandbox, in a session of its own, with the
        scratch environment and the sign-in mounted."""
        src = credentials_source()
        check_credentials(src)
        fd = os.open(src, os.O_RDONLY | os.O_CLOEXEC)
        self.sandboxed = True
        try:
            return subprocess.Popen(
                [*self.sandbox(fd), *argv], cwd=str(self.work), env=self.env(),
                stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                start_new_session=True, pass_fds=(fd,))
        finally:
            os.close(fd)

    # --- running ----------------------------------------------------------

    def cli(self, args: list[str], name: str, timeout: float = 120.0) -> tuple[int, str]:
        """`agentvoice ARGS` (this checkout's daemon/runtime.py, the way
        bin/agentvoice runs it) inside the sandbox, with the scratch
        environment: what the model or the person would see from there.
        Returns (exit status, its output); the output is also kept as
        logs/NAME.out."""
        out = self.logs / f"{name}.out"
        fd = open_regular(self.root, out, os.O_WRONLY | os.O_CREAT | os.O_TRUNC)
        with os.fdopen(fd, "wb") as log:
            p = self.spawn([str(VENV_PY), "-B", str(REPO / "daemon/runtime.py"), *args], log)
            try:
                code = p.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(p.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                p.wait()
                raise BenchError(f"agentvoice {' '.join(args[:2])} did not end in {timeout:g}s")
        return code, self.read(out)

    def start(self) -> None:
        if not VENV_PY.exists():
            raise BenchError(f"no Agent Voice venv at {VENV_PY}; run install.sh")
        log = os.fdopen(open_regular(self.root, self.logs / "daemon.log",
                                     os.O_WRONLY | os.O_CREAT | os.O_APPEND), "ab")
        try:
            self.proc = self.spawn([str(VENV_PY), "-I", "-B", str(HERE / "daemon_shim.py"),
                                    "--no-speak"], log)
        finally:
            log.close()

    def daemon_log(self) -> str:
        try:
            return self.read(self.logs / "daemon.log")
        except (OSError, BenchError):
            return ""

    def wait_ready(self, timeout: float = 90.0, agents: tuple = ()) -> None:
        """Until the crew socket and the state file exist, and every agent in
        `agents` is published with no problem: a voice agent in the state's
        `crew`, an application agent in its `app_agents`."""
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if self.exited():
                raise BenchError("the scratch daemon exited while starting:\n"
                                 + self.daemon_log()[-3000:])
            try:
                st = json.loads(self.read(self.rundir / "state"))
            except (OSError, ValueError):
                st = None
            if st and (self.rundir / "crew/calls.sock").exists():
                seen = {}
                for key in ("app_agents", "crew"):
                    for c in st.get(key) or []:
                        if isinstance(c, dict):
                            seen[c.get("id")] = c
                if all(a in seen and not seen[a].get("problem") for a in agents):
                    return
            time.sleep(0.2)
        raise BenchError("the scratch daemon was not ready in time:\n" + self.daemon_log()[-3000:])

    def type(self, agent_id: str, text: str) -> float:
        """Send a typed turn, as `agentvoice type` does. Returns the time it
        was put in place (the clock the bench measures from)."""
        folder = confined(self.root, self.rundir / "typed")
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        name = f"{time.time_ns()}-{os.getpid()}"
        tmp = folder / f"{name}.tmp"
        fd = open_regular(self.root, tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL)
        with os.fdopen(fd, "w") as f:
            f.write(f"{agent_id}\n{text}")
        sent = time.time()
        os.rename(tmp, confined(self.root, folder / f"{name}.msg"))
        return sent

    def leader(self) -> str:
        """The daemon (the group's leader): "running", "exited" (ended but
        unreaped: its number, which is the group's, cannot pass to anyone
        else, so the group may still be signalled) or "reaped" (by stop(),
        or by someone else -- ECHILD -- after which its number may already
        be another process's, and nothing may be signalled by it). Nothing
        here reaps it: only stop() does, last."""
        if self.proc is None or self.proc.returncode is not None:
            return "reaped"
        try:
            got = os.waitid(os.P_PID, self.proc.pid, os.WEXITED | os.WNOHANG | os.WNOWAIT)
        except ChildProcessError:
            return "reaped"
        return "running" if got is None else "exited"

    def exited(self) -> bool:
        """Whether the daemon has ended (reaping nothing)."""
        return self.leader() != "running"

    def stop(self, timeout: float = 20.0, grace: float = 5.0) -> bool:
        """SIGTERM to every process in the daemon's group, then SIGKILL to
        whatever is left of it: any CLI, hook, crew server or stamp still
        running. bwrap itself is spared the SIGTERM: it does not pass
        signals on, and its death would SIGKILL the daemon
        (`--die-with-parent`) before it could stop cleanly; it exits when
        the daemon does.

        Each SIGTERM goes through a pidfd taken while the process is checked
        to be in the group (member()), so a member that ended and whose
        number went to someone else is not signalled. The leader is reaped
        last: the SIGKILL to the group goes while it is unreaped, so the
        group's number cannot belong to anyone else yet. Whenever the leader
        turns out reaped by someone else (ECHILD), nothing more is signalled,
        not even the group SIGKILL, and that is logged.

        After the SIGKILL, one deadline (`grace` seconds) covers both the
        group emptying and the leader's reaping. A leader still not ended
        then (it cannot ignore SIGKILL, so only a process stuck in the
        kernel) is logged and left: stop() does not hang on it, and the
        Popen reaps it whenever it is next polled.

        One window is left: between leader() saying "exited" and the
        killpg, a reap by anyone else would free the number. Inside the
        bench nobody else reaps: there is no SIGCHLD handler and no
        waitpid(-1), self.proc stays referenced (so subprocess's own clean-up
        never takes it), and every other check goes through leader(). That,
        not the timing, is why the window is safe.

        Returns whether every process of the daemon's group is confirmed
        gone. False when the leader was reaped by someone else, or something
        was still alive after the SIGKILL grace: the caller must not go on
        to touch the scratch folder then (run_one raises)."""
        if self.proc is None:
            return True
        if self.proc.returncode is not None:
            return not group(self.proc.pid)
        pgid = self.proc.pid
        # Until it ends or time runs out, every member of the group gets one
        # SIGTERM, including any that start meanwhile (a sandbox still being
        # set up when the stop came).
        told: set[tuple[int, int]] = set()
        end = time.monotonic() + timeout
        while self.leader() == "running" and time.monotonic() < end:
            for pid in group(pgid):
                if pid == pgid and self.sandboxed:
                    continue
                held = member(pid, pgid)
                if held is None:
                    continue
                fd, start = held
                try:
                    if (pid, start) not in told:
                        told.add((pid, start))
                        signal.pidfd_send_signal(fd, signal.SIGTERM)
                except OSError:
                    pass
                finally:
                    os.close(fd)
            time.sleep(0.1)
        if self.leader() == "reaped":
            self._note(f"stop: the daemon {pgid} was reaped by someone else; its group was "
                       "not signalled again (its number may be another process's now)")
            return not group(pgid)
        try:
            os.killpg(pgid, signal.SIGKILL)       # the leader is unreaped: still ours
        except (ProcessLookupError, PermissionError):
            pass
        end = time.monotonic() + grace
        while group(pgid) and time.monotonic() < end:
            time.sleep(0.05)
        try:
            self.proc.wait(timeout=max(0.0, end - time.monotonic()))
        except subprocess.TimeoutExpired:
            self._note(f"stop: the daemon {pgid} had not ended {grace:.0f}s after SIGKILL; "
                       "left unreaped")
        return self.proc.returncode is not None and not group(pgid)

    def _note(self, text: str) -> None:
        """A line for the daemon log and stderr."""
        print(f"bench: {text}", file=sys.stderr, flush=True)
        try:
            self.append(self.logs / "daemon.log", f"bench: {text}\n")
        except (OSError, BenchError):
            pass

    def proof(self) -> dict:
        """What the daemon log says about the microphone and the stubs."""
        log = self.daemon_log()
        try:
            stubs = sorted({ln.split(" ", 1)[1].strip() for ln in
                            self.read(self.logs / "stubs.log").splitlines() if " " in ln})
        except (OSError, BenchError):
            stubs = []
        return {"no_microphone": "no microphone (PortAudioError: bench:" in log,
                "fake_sounddevice": "stand-in sounddevice: yes" in log,
                "stubs_called": stubs}

    def __enter__(self):
        self.build()
        return self

    def __exit__(self, *_exc):
        self.stop()
        return False


def wipe(root: Path) -> None:
    """Delete a scratch folder, only if it carries the bench's marker. Links
    in it are removed, never followed."""
    root = Path(root)
    if not (root / MARKER).is_file():
        if root.exists():
            raise BenchError(f"not deleting {root}: it has no {MARKER}")
        return
    shutil.rmtree(root, ignore_errors=True)
