#!/usr/bin/python3 -IB
"""Try the settings pages and the application agents on copies.

    bench/try/try.py          open a window with this branch running in it
    bench/try/try.py --agent FOLDER    the same, with your draft of an agent waiting there too
    bench/try/try.py stop     stop it from another terminal and clear up
    echo "file-agent where is the lease" | bench/try/try.py ask     (for tests)

Closing the window or Ctrl+C stops it too. bench/try/README.md says what is
sealed off, what is made up and what is not.

How it is built: a sway of its own draws into one window on the desktop, and
everything else (the Omarchy shell, this branch's daemon, the agents) runs in a
bubblewrap box that is given sway's socket and nothing of the person's: their
home folder, runtime folder, session bus, systemd and network are not in it. Its
one way out is to Claude's own address (way_out.py). Nothing in
Agent Voice is changed or switched off for this.
"""

import argparse
import glob
import json
import os
import re
import resource
import shutil
import signal
import stat
import subprocess
import sys
import time
import tomllib
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
sys.path.insert(0, str(REPO / "bench"))
sys.path.insert(0, str(HERE))
import scratch_pin      # noqa: E402
import tree             # noqa: E402
import way_out          # noqa: E402

PREFIX = "voice-try."
#: One drawn on no screen is a test: a kind apart, so that a test neither
#: keeps the person from starting theirs nor stops it.
TEST_PREFIX = "voice-try-test."
#: The home folder inside the box. A path the real machine does not have, so
#: nothing written down in there can name a real place.
HOME = "/home/try"
SIGN_IN_MIN = 60
#: The agents that wait there for approval.
AGENTS = ("file-agent", "watcher", "notes-helper", "visualizer", "web-agent")
ETC = ("ca-certificates", "ssl", "fonts", "hosts", "nsswitch.conf", "localtime", "locale.conf",
       "ld.so.cache", "ld.so.conf", "ld.so.conf.d", "xdg", "mime.types", "pki")


def say(msg):
    print(f"try: {msg}", flush=True)


def started(pid):
    """When a process began, in ticks: with its number, what names it. 0 when
    it is gone, or has ended and only waits to be collected."""
    try:
        rest = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
        return 0 if rest[0] in "ZX" else int(rest[19])
    except (OSError, ValueError, IndexError):
        return 0


def end(pid, since, grace=8.0):
    """Stop one process this script started, by number and start time."""
    for sig, wait in ((signal.SIGTERM, grace), (signal.SIGKILL, 5.0)):
        if not since or started(pid) != since:
            return
        try:
            os.kill(pid, sig)
        except ProcessLookupError:
            return
        until = time.monotonic() + wait
        while started(pid) == since and time.monotonic() < until:
            time.sleep(0.05)


# --- clearing up ---------------------------------------------------------------

def programs(path):
    """The windows and boxes running on this folder: (pid, start)."""
    for pid in filter(str.isdigit, os.listdir("/proc")):
        try:
            who = Path(f"/proc/{pid}/status").read_text().split("\nUid:\t")[1].split()[0]
            if int(who) != os.getuid():
                continue
            argv = Path(f"/proc/{pid}/cmdline").read_bytes().split(b"\0")
        except (OSError, IndexError):
            continue
        if argv[0] in (b"/usr/bin/sway", b"/usr/bin/bwrap") \
                and any(a.startswith(path.encode() + b"/") for a in argv):
            yield int(pid), started(int(pid))


def clear(dev, ino, path):
    """End what runs on the folder, then remove it: only the very folder that
    was made, whatever its name leads to now. True once it is gone."""
    for _ in range(20):
        for pid, since in list(programs(path)):
            end(pid, since)
        try:
            open_up(dev, ino, path)
            if scratch_pin.remove(dev, ino, path) == 0 and not os.path.lexists(path) \
                    and not list(programs(path)):
                return True
        except OSError:
            pass
        time.sleep(0.25)
    return False


def open_up(dev, ino, path):
    """Give every folder in it its owner's rights back, so that one the box
    made unwritable can be removed. Follows no link."""
    fd = scratch_pin._pinned(dev, ino, path)
    if fd is None:
        return
    os.fchmod(fd, 0o700)
    open_, left = [fd], [os.listdir(fd)]        # one descriptor for each level down
    try:
        while open_:
            if not left[-1]:
                os.close(open_.pop())
                left.pop()
                continue
            name = left[-1].pop()
            if not stat.S_ISDIR(os.stat(name, dir_fd=open_[-1], follow_symlinks=False).st_mode):
                continue
            at = os.open(name, os.O_PATH | os.O_NOFOLLOW | os.O_DIRECTORY, dir_fd=open_[-1])
            try:
                os.chmod(f"/proc/self/fd/{at}", 0o700)
                open_.append(os.open(f"/proc/self/fd/{at}", os.O_RDONLY | os.O_DIRECTORY))
            finally:
                os.close(at)
            left.append(os.listdir(open_[-1]))
    finally:
        for fd in open_:
            os.close(fd)


def janitor():
    """A process that outlives this one just long enough to clear up, however
    this one ends (kill -9 included). Told the folder over a pipe; the pipe
    closing is the signal. Returns (the pipe, its pid)."""
    r, w = os.pipe()
    pid = os.fork()
    if pid:
        os.close(r)
        return w, pid
    try:
        os.close(w)
        os.setsid()
        for s in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
            signal.signal(s, signal.SIG_IGN)
        told = b""
        while chunk := os.read(r, 4096):
            told += chunk
        if told.endswith(b"\n"):
            dev, ino, path = told.decode().strip().split(" ", 2)
            clear(int(dev), int(ino), path)
    finally:
        os._exit(0)


def make_folder(pipe):
    """A new folder in /tmp, by scratch_pin, the janitor told: its path."""
    out = subprocess.run([sys.executable, "-I", "-B", str(REPO / "bench/scratch_pin.py"), "make",
                          "/tmp", PREFIX], check=True, capture_output=True, text=True).stdout
    os.write(pipe, out.encode())
    return Path(out.strip().split(" ", 2)[2])


def others():
    """Try-outs of this account already there: (path, pid, start, dev, ino).
    Only a folder named as scratch_pin names one, with its `owner` in it."""
    for path in glob.glob(f"/tmp/{PREFIX}????????"):
        try:
            st = os.stat(path, follow_symlinks=False)
            if st.st_uid != os.getuid() or not stat.S_ISDIR(st.st_mode):
                continue
        except OSError:
            continue
        try:
            pid, since = map(int, Path(path, "owner").read_text().split())
        except (OSError, ValueError):
            # Killed in the instant after it was made: it is empty then, and
            # rmdir takes nothing else.
            if time.time() - st.st_mtime > 60:
                try:
                    os.rmdir(path)
                except OSError:
                    pass
            continue
        yield path, pid, since if launcher(pid) else 0, st.st_dev, st.st_ino


def launcher(pid):
    """Whether a process is this script, from whichever checkout: a number written
    down in /tmp is not enough to stop one by."""
    try:
        argv = Path(f"/proc/{pid}/cmdline").read_bytes().split(b"\0")
    except OSError:
        return False
    script = next((a for a in argv[1:] if not a.startswith(b"-")), b"")
    return os.path.basename(argv[0]).startswith(b"python") and os.path.basename(script) == b"try.py"


def stop():
    found = failed = False
    for path, pid, since, dev, ino in list(others()):
        found = True
        if since and started(pid) == since:
            os.kill(pid, signal.SIGTERM)
        for _ in range(400):        # its janitor clears up
            if not os.path.exists(path):
                break
            time.sleep(0.1)
        alive = since and started(pid) == since
        if os.path.exists(path) and (alive or not clear(dev, ino, path)):
            failed = True
            say(f"could not clear {path}")
        else:
            say("stopped, and its copies are gone")
    if not found:
        test = PREFIX != TEST_PREFIX and glob.glob(f"/tmp/{TEST_PREFIX}????????")
        say("nothing is running" + (", but a test is: add --headless to stop that" if test else ""))
    return 1 if failed else 0


def keep_logs(root, folder):
    """The logs, by name. The box can write in its folder, so a link or
    anything else there in place of a log is left out."""
    folder.mkdir(parents=True, exist_ok=True)
    for name, called in (("box.log", "box.log"), ("sway/log", "sway.log"),
                         ("box/daemon.log", "daemon.log"), ("box/shell.log", "shell.log"),
                         ("box/notices.log", "notices.log"), ("box/play.log", "play.log")):
        try:
            fd = os.open(root / name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        except OSError:
            continue
        with open(fd, "rb") as src:
            if stat.S_ISREG(os.fstat(fd).st_mode) and os.fstat(fd).st_nlink == 1:
                (folder / called).unlink(missing_ok=True)       # an earlier run's, and nothing it leads to
                to = os.open(folder / called, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                with open(to, "wb") as out:
                    shutil.copyfileobj(src, out)


def ask():
    """Type to an agent in the one running, for tests: "AGENT the question" on
    stdin. Through a folder the box can only read, so nothing in it can."""
    for path, pid, since, *_ in others():
        if since and started(pid) == since:
            tmp = Path(path, "host/.typed")
            tmp.write_text(sys.stdin.read())
            tmp.replace(Path(path, f"host/typed-{time.time_ns()}"))
            return 0
    say("nothing is running")
    return 1


# --- the sign-in ---------------------------------------------------------------

def sign_in():
    """(a sign-in file for the box, how long it lasts), or (None, why not).
    Only Claude's short-lived access token: without the one that renews it,
    the box can neither renew the person's sign-in nor end it. The person's
    own file is only read, and the copy is never written to a disk."""
    try:
        have = json.loads((Path.home() / ".claude/.credentials.json").read_bytes())["claudeAiOauth"]
        left = (have["expiresAt"] / 1000 - time.time()) / 60
        keep = {k: have[k] for k in ("accessToken", "expiresAt", "scopes", "subscriptionType",
                                     "rateLimitTier") if k in have}
        keep["accessToken"]
    except (OSError, ValueError, KeyError, TypeError):
        return None, "Claude's sign-in could not be read"
    if left < SIGN_IN_MIN:
        return None, (f"Claude's sign-in has {max(0, int(left))} minutes left and this needs "
                      f"{SIGN_IN_MIN}. Claude Code renews it only near its end: wait until those "
                      "minutes are over, use Claude Code once, then start again")
    return json.dumps({"claudeAiOauth": keep}).encode(), f"{int(left)} minutes"


def in_memory(data):
    """An unnamed file in memory holding `data`, for bwrap to read."""
    fd = os.memfd_create("try")
    os.write(fd, data)
    os.lseek(fd, 0, os.SEEK_SET)
    return fd


# --- the copies ----------------------------------------------------------------

def copy_code(app):
    """This checkout's files as git lists them, edits included."""
    names = subprocess.run(["git", "-C", str(REPO), "ls-files", "-z", "--cached", "--others",
                            "--exclude-standard"],
                           check=True, capture_output=True).stdout.decode().split("\0")
    for name in filter(None, names):
        if name.startswith(("tests/", "bench/")) or not (REPO / name).is_file():
            continue
        (app / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(REPO / name, app / name, follow_symlinks=False)


def lay_out(root, draft=None, mine=False):
    home = root / "home"
    data = home / ".local/share/agentvoice"
    app = data / "app"
    copy_code(app)
    for p in (".local/share/agentvoice/venv/bin", ".local/bin", ".config/omarchy/plugins",
              ".config/agentvoice/app-agents", ".local/state/agentvoice",
              ".local/state/omarchy/current", ".claude",
              ".local/share/agentvoice/models/vosk-model-none"):
        (home / p).mkdir(parents=True, exist_ok=True)
    (data / "venv/bin/python").symlink_to("/usr/bin/python3")
    inside = f"{HOME}/.local/share/agentvoice/app"
    (home / ".local/bin/agentvoice").symlink_to(f"{inside}/bin/agentvoice")
    # The program itself: /usr/bin/claude is a script around it, which Agent Voice
    # does not know and will not start an application agent with.
    (home / ".local/bin/claude").symlink_to("/usr/lib/claude-code/claude")
    (home / ".config/omarchy/plugins/duaneoca.agentvoice").symlink_to(inside)
    for name in AGENTS:
        shutil.copytree(app / "docs/app-agents/examples" / name, home / ".config/agentvoice/app-agents" / name)
    # Visualizer names a skill that is a placeholder, and is refused without one:
    # a made-up one, where a program's own skills are looked for.
    shutil.copytree(HERE / "skills", home / ".agents/skills", symlinks=True)
    if draft is not None:
        # In place of the example when it is a new version of it. A link is copied
        # as one, and Agent Voice refuses it there.
        to = home / ".config/agentvoice/app-agents" / draft.name
        shutil.rmtree(to, ignore_errors=True)
        shutil.copytree(draft, to, symlinks=True)
    shutil.copy(HERE / "shell.json", home / ".config/omarchy/shell.json")
    look(home, mine)
    # First-run setup and the tour have been seen, or they would cover the page.
    for name, seen in (("setup", "done"), ("tour", "done")):
        (home / f".local/state/agentvoice/{name}.json").write_text(json.dumps({"status": seen}))
    # Claude Code's own first-run questions, answered as on any machine in use.
    (home / ".claude.json").write_text(json.dumps({
        "hasCompletedOnboarding": True,
        "projects": {f"{HOME}/Projects/garden": {"hasTrustDialogAccepted": True}}}))
    tree.make(home)
    for d in ("host", "box"):
        (root / d).mkdir()
    for d in (home / ".config/agentvoice", data, home / ".local/state/agentvoice", home / ".claude"):
        d.chmod(0o700)


# --- how it looks ---------------------------------------------------------------

LOOK_MAX = 256 * 1024
PICTURES = (".png", ".jpg", ".jpeg", ".webp")


def look(home, mine):
    """Dress the copy as the person's own shell is: their theme's colours and its
    picture, the shell's text size, and the settings window's size and text
    size. Only read, and only that: sizes are taken as numbers, never as the file
    they stand in. What can't be read stays as Omarchy ships it."""
    to = home / ".local/state/omarchy/current"
    stock = Path("/usr/share/omarchy/themes/tokyo-night")
    if not mine:
        (to / "theme").symlink_to(stock)
        return
    state = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state")
    config = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")

    def text(path):
        try:
            with open(path, "rb") as f:
                raw = f.read(LOOK_MAX + 1)
            return raw.decode() if len(raw) <= LOOK_MAX else ""
        except (OSError, ValueError):
            return ""

    theme = state / "omarchy/current/theme"
    if text(theme / "colors.toml"):
        (to / "theme").mkdir()
        for name in ("colors.toml", "shell.toml"):
            if text(theme / name):
                (to / "theme" / name).write_text(text(theme / name))
        try:
            # The theme's own picture. One chosen from anywhere else is the
            # person's, and stays out.
            picture = (state / "omarchy/current/background").resolve(strict=True)
            if picture.is_relative_to(theme.resolve()) and picture.suffix.lower() in PICTURES:
                shutil.copyfile(picture, to / ("background" + picture.suffix.lower()))
                (to / "background").symlink_to("background" + picture.suffix.lower())
        except (OSError, RuntimeError):
            pass
    else:
        (to / "theme").symlink_to(stock)
    try:
        size = tomllib.loads(text(config / "omarchy/shell.toml")).get("font", {}).get("base-size")
        if type(size) is int and 1 <= size <= 99:
            (home / ".config/omarchy/shell.toml").write_text(f"[font]\nbase-size = {size}\n")
    except (ValueError, AttributeError):
        pass
    try:
        kept = json.loads(text(state / "agentvoice/window.json"))
        kept = {k: kept[k] for k in ("version", "width", "height", "text")}
        if all(type(v) is int and 0 <= v <= 99999 for v in kept.values()):
            (home / ".local/state/agentvoice/window.json").write_text(json.dumps(kept))
    except (ValueError, KeyError, TypeError):
        pass


# --- the window and the box ----------------------------------------------------

def screen_locked():
    """Whether the real screen is locked, from Omarchy's own detector: "yes",
    "no" or "unknown". The box is told this and can ask nothing else."""
    try:
        got = subprocess.run(["/usr/share/omarchy/bin/omarchy-hyprland-session-locked"],
                             capture_output=True, timeout=5).returncode
    except (OSError, subprocess.SubprocessError):
        return "unknown"
    return {0: "yes", 1: "no"}.get(got, "unknown")


def tell_lock(root, was):
    now = screen_locked()
    if now != was:
        tmp = root / "host/.locked"
        tmp.write_text(now)
        tmp.replace(root / "host/locked")
    os.utime(root / "host/locked")      # bin/hyprctl takes an old answer for none
    return now


def window(root, size):
    """sway: one window on the desktop, or none at all with `size`."""
    rt = root / "sway"
    rt.mkdir(mode=0o700)
    lines = ["xwayland disable", "swaybg_command -", "swaynag_command -", "default_border none",
             'for_window [app_id="try-claude"] floating enable, resize set width 70 ppt height 50 ppt, '
             "move position 8 ppt 5 ppt",
             'for_window [app_id="try-render"] floating enable, resize set width 42 ppt height 20 ppt, '
             "move position 36 ppt 57 ppt"]
    env = {"PATH": "/usr/bin", "HOME": str(rt), "XDG_RUNTIME_DIR": str(rt), "LANG": "C.UTF-8",
           "SWAYSOCK": str(rt / "sway.sock")}
    if size:
        lines.append(f"output HEADLESS-1 mode --custom {size} position 0 0 scale 1")
        env |= {"WLR_BACKENDS": "headless", "WLR_LIBINPUT_NO_DEVICES": "1"}
    else:
        runtime = os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
        env |= {"WLR_BACKENDS": "wayland", "WAYLAND_DISPLAY":
                os.path.join(runtime, os.environ.get("WAYLAND_DISPLAY", "wayland-1"))}
    (rt / "conf").write_text("\n".join(lines) + "\n")
    with open(rt / "log", "wb") as log:
        proc = subprocess.Popen(["/usr/bin/sway", "-c", str(rt / "conf")], env=env, stdout=log,
                                stderr=log, stdin=subprocess.DEVNULL, start_new_session=True)
    until = time.monotonic() + 10
    while time.monotonic() < until and proc.poll() is None:
        found = [p for p in rt.glob("wayland-*") if p.is_socket()]
        if found and (rt / "sway.sock").is_socket() and window_open(root):
            return proc, found[0]
        time.sleep(0.05)
    raise SystemExit("try: the window did not open:\n" + (rt / "log").read_text()[-2000:])


def window_open(root):
    """Whether sway still has its window (closing it leaves sway running)."""
    try:
        got = subprocess.run(["/usr/bin/swaymsg", "-s", str(root / "sway/sway.sock"), "-t",
                              "get_outputs", "-r"], capture_output=True, timeout=5, text=True)
        return any(o.get("active") for o in json.loads(got.stdout))
    except (OSError, ValueError, subprocess.SubprocessError):
        return False


def inner_pid(pid):
    """A process's number as the box sees it; None when it isn't in one."""
    try:
        found = re.search(r"^NSpid:\t(.*)$", Path(f"/proc/{int(pid)}/status").read_text(), re.M)
        numbers = found[1].split()
        return int(numbers[-1]) if len(numbers) > 1 else None
    except (OSError, ValueError, TypeError):
        return None


def windows_of(tree):
    """The windows in sway's tree, in the words of `hyprctl clients`."""
    todo, found = [tree], []
    while todo:
        node = todo.pop()
        todo += [*node.get("nodes", ()), *node.get("floating_nodes", ())]
        full = node.get("foreign_toplevel_identifier")
        pid = inner_pid(node.get("pid")) if full else None
        if pid:
            found.append({"address": hex(node["id"]), "class": node.get("app_id") or "",
                          "title": node.get("name") or "", "pid": pid,
                          "stableId": full[-16:], "full": full})
    return found


def tell_windows(root):
    """Which windows are open, for the box to read. It is not given sway's own
    socket: that would run programs outside it for whoever asks."""
    try:
        got = subprocess.run(["/usr/bin/swaymsg", "-s", str(root / "sway/sway.sock"), "-t",
                              "get_tree", "-r"], capture_output=True, timeout=5)
        said = json.dumps(windows_of(json.loads(got.stdout)))
    except (OSError, ValueError, KeyError, TypeError, AttributeError, subprocess.SubprocessError):
        return                          # the file grows old, which reads as no answer
    tmp = root / "host/.windows"
    tmp.write_text(said)
    tmp.replace(root / "host/windows")


def box_command(root, display, token):
    """(the bwrap command, the descriptors it is handed)."""
    uid, gid = os.getuid(), os.getgid()
    run = f"/run/user/{uid}"
    fds = []

    def data(raw):
        fds.append(in_memory(raw))
        return str(fds[-1])

    cmd = ["/usr/bin/bwrap", "--unshare-user", "--unshare-pid", "--unshare-ipc", "--unshare-uts",
           "--unshare-net", "--unshare-cgroup", "--hostname", "try", "--die-with-parent",
           "--new-session", "--clearenv", "--proc", "/proc", "--dev", "/dev", "--dev-bind-try", "/dev/dri", "/dev/dri",
           "--ro-bind", "/usr", "/usr", "--tmpfs", "/tmp",
           "--ro-bind", "/sys/dev/char", "/sys/dev/char", "--ro-bind", "/sys/devices", "/sys/devices"]
    for name in ("bin", "lib", "lib64", "sbin"):
        cmd += ["--symlink", os.readlink(f"/{name}").lstrip("/"), f"/{name}"]
    for name in ETC:
        cmd += ["--ro-bind-try", f"/etc/{name}", f"/etc/{name}"]
    cmd += ["--ro-bind-data", data(f"try:x:{uid}:{gid}:Try:{HOME}:/usr/bin/bash\n".encode()),
            "/etc/passwd",
            "--ro-bind-data", data(f"try:x:{gid}:\n".encode()), "/etc/group",
            "--perms", "0700", "--tmpfs", run,
            "--ro-bind", str(display), f"{run}/wayland-1",
            "--bind", str(root / "home"), HOME,
            "--ro-bind", str(root / "host"), "/run/try-host",
            "--bind", str(root / "box"), "/run/try-box",
            "--ro-bind", str(HERE), "/opt/try"]
    # Claude Code's folder is in memory, so the token is never on a disk.
    cmd += ["--perms", "0700", "--tmpfs", f"{HOME}/.claude"]
    if token is not None:
        cmd += ["--perms", "0600", "--file", data(token), f"{HOME}/.claude/.credentials.json"]
    env = {"HOME": HOME, "USER": "try", "LOGNAME": "try", "SHELL": "/usr/bin/bash",
           "LANG": "C.UTF-8", "XDG_RUNTIME_DIR": run, "WAYLAND_DISPLAY": "wayland-1",
           "XDG_SESSION_TYPE": "wayland", "QT_QPA_PLATFORM": "wayland",
           "HTTPS_PROXY": "http://127.0.0.1:3128", "DISABLE_UPDATES": "1",
           "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1", "OMARCHY_PATH": "/usr/share/omarchy",
           "PYTHONDONTWRITEBYTECODE": "1",
           "PATH": f"/opt/try/bin:{HOME}/.local/bin:/usr/share/omarchy/bin:/usr/bin"}
    for k, v in env.items():
        cmd += ["--setenv", k, v]
    return cmd + ["--chdir", HOME, "/usr/bin/python3", "-I", "-B", "/opt/try/inside.py"], fds


def start(args):
    if any(since and started(pid) == since for _, pid, since, *_ in others()):
        say("one is running already. Stop it first: bench/try/try.py stop")
        return 1
    for tool in ("bin/bwrap", "bin/sway", "bin/swaymsg", "bin/quickshell", "bin/git",
                 "bin/dbus-daemon", "bin/socat", "bin/jq",
                 "lib/claude-code/claude"):
        if not os.path.exists(f"/usr/{tool}"):
            say(f"{tool} is not installed")
            return 1
    token = None
    if not args.no_sign_in:
        token, said = sign_in()
        if token is None:
            say(f"not started: {said}")
            return 3
        say(f"Claude's sign-in is good for {said}; after that the agents stop answering")

    def leave(signum, _frame):
        raise SystemExit(0)
    for s in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(s, signal.SIG_IGN)        # until the janitor is there
    root = None
    pipe, cleaner = janitor()
    rc = 0
    try:
        root = make_folder(pipe)
        for s in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
            signal.signal(s, leave)
        (root / "owner").write_text(f"{os.getpid()} {started(os.getpid())}\n")
        lay_out(root, args.agent, args.look == "mine")
        locked = tell_lock(root, None)
        sway, display = window(root, args.headless)
        way_out.open_at(str(root / "host/way-out"))
        cmd, fds = box_command(root, display, token)
        token = None
        with open(root / "box.log", "wb") as log:
            box = subprocess.Popen(cmd, pass_fds=fds, stdin=subprocess.DEVNULL, stdout=log,
                                   stderr=log, start_new_session=True)
        for fd in fds:
            os.close(fd)
        ready = False
        while True:
            time.sleep(0.5)
            locked = tell_lock(root, locked)
            tell_windows(root)
            if not ready and (root / "box/ready").exists():
                ready = True
                say("ready. Close the window, press Ctrl+C here, or run: bench/try/try.py stop"
                    + (" --headless" if args.headless else ""))
                if args.headless:
                    say(f"folder {root}")
            if box.poll() is not None:
                say("it ended by itself; the last of its log:")
                print((root / "box.log").read_text(errors="replace")[-3000:])
                rc = 1
                break
            if sway.poll() is not None or not window_open(root):
                say("the window was closed")
                break
    except SystemExit as e:
        if e.code not in (0, None):
            print(e.code, file=sys.stderr)
            rc = 1
    finally:
        for s in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
            signal.signal(s, signal.SIG_IGN)
        try:
            if args.keep_logs and root is not None:
                keep_logs(root, Path(args.keep_logs))
        except OSError as e:
            say(f"the logs were not kept ({e.strerror})")
        os.close(pipe)
        os.waitpid(cleaner, 0)
    if root is not None and root.exists():
        say(f"could not clear {root}. Try: bench/try/try.py stop")
        return 1
    say("stopped, and its copies are gone")
    return rc


def main():
    most = resource.getrlimit(resource.RLIMIT_NOFILE)[1]
    resource.setrlimit(resource.RLIMIT_NOFILE, (most, most))    # a deep tree to clear
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("what", nargs="?", choices=("start", "stop", "ask"), default="start")
    ap.add_argument("--no-sign-in", action="store_true",
                    help="leave Claude signed out: every page works, no agent answers")
    ap.add_argument("--headless", metavar="WxH", nargs="?", const="1600x1000",
                    help="draw on no screen at all: a test, which stop and ask reach only with this")
    ap.add_argument("--keep-logs", metavar="FOLDER", help="copy the logs there at the end")
    ap.add_argument("--agent", metavar="FOLDER", type=Path,
                    help="a draft of an application agent, to wait for approval in the copy")
    ap.add_argument("--look", choices=("mine", "plain"),
                    help="your theme and text sizes, or Omarchy's own (the usual for --headless)")
    args = ap.parse_args()
    args.look = args.look or ("plain" if args.headless else "mine")
    if args.agent is not None:
        args.agent = Path(os.path.abspath(args.agent.expanduser()))
        if args.agent.is_symlink() or not (args.agent / "manifest.json").is_file():
            ap.error("--agent takes a folder with a manifest.json in it, not a link to one")
    if args.headless and not re.fullmatch(r"\d+x\d+", args.headless):
        ap.error("--headless takes WxH")
    if args.headless:
        global PREFIX
        PREFIX = TEST_PREFIX
    return {"start": lambda: start(args), "stop": stop, "ask": ask}[args.what]()


if __name__ == "__main__":
    raise SystemExit(main())
