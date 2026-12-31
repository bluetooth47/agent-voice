"""The closed box an application agent runs in on Antigravity.

agy cannot be held from inside: it lets a tool through when its hook fails,
and it reads and writes wherever the account may. So `agy acp` is started in a
small world (bubblewrap) where the rest simply is not there, and **if that
world cannot be made, agy is not started**. There is no other way to run one.

In the box: /usr read-only; its own chats with agy; a scratch folder in memory
that is gone after each answer; its skills; agy's Google sign-in, read-only;
the folders its approved manifest and the person's choices let it write, and
the ones they let it read. In those folders every file is judged before the
box is made (`_Judge`: exclusions, the rules through `apprules.judge`, and the
hook's declared changes) and one it may not have is masked by name, so it is
not there even if it is made or replaced later.

**Nothing it writes reaches the disk while it runs.** A folder it may write is
an overlay: its writes land in a layer of our own, and `Box.collect` copies
what may be saved, judged again file by file, no link followed, once the box
has ended. A stop while copying discards the batch. Once publication starts,
a stop leaves the files already saved and stops before the next one.

**Nothing of one asker reaches another.** Each caller word (`asker`) has a chat
of its own with the agent, kept in `calls/<word>/` and mounted in that asker's
boxes alone, so a follow-up works and nobody else's does. In the folders it may
write, an asker's box shows copies of the files saved for that asker and nothing
else (`_Made`). The person's box shows their folder as it is, files made for
askers included (the person's choice, 2026-12-27): the files, never the chats. `forget` ends a chat, and one begun under another `grant` is never
gone on with. Nothing is kept warm: every turn is a new agy in a new box.
**One box at a time for each agent** (`Place`), since two up at once can signal
through the machine (locks on /dev/null: shown, some 25 KB a second). Not
closed: by way of Google, which no box here can see; and two different agents
at the same moment.

Its only way out is a relay that passes HOSTS and nothing else (`run_job`). That
relay cannot see inside the connection. **Not held**, and said to the person
in focused.DISCLOSURE: the agent can read the sign-in agy runs on, and what it
can read it can send out through Google.

Ending it (CLAUDE.md, "Three things have to happen on the way in"): `systemd-run
--pipe` gives the pipes to a unit of the user's manager, which outlives the
client, so killing our child ends nothing. Two things do. `Box.stop` stops the
unit by name. And the unit's first program, which runs outside the box where
the agent cannot reach it, ends everything the moment the daemon's end of its
stdin closes: a crash, a kill -9 and a restart close it too.

Run by the daemon as a module, and as `agy_sandbox.py run JOB` inside the unit
(standard library only on that path: nothing of Agent Voice is imported at the
top).
"""
from __future__ import annotations

import errno
import fcntl
import json
import os
import re
import secrets
import select
import shutil
import signal
import socket
import stat
import struct
import subprocess
import sys
import threading
import time
from contextlib import ExitStack
from pathlib import Path

#: The one address agy needs (recorded on 1.6.2: sign-in, answers, web search
#: and pictures all worked with every other one refused).
HOSTS = ("daily-cloudcode-pa.googleapis.com",)
#: The agy these walls were tried on. Another one starts no application agent
#: until the recorded turns are made again (tests/fixtures/app-agents/
#: antigravity/tools/record_box.py).
TESTED = "1.6.2"
SIGN_IN = ("antigravity-oauth-token-unified", "antigravity-oauth-token-unified-session")
#: Where agy reads settings, hooks, skills and rules in a working folder:
#: the first holds our hooks file, the others are empty; all read-only.
OWN_FOLDERS = (".agents", ".agent", "_agents")
INSIDE = "/run/agentvoice"
#: Its working folder in every box, in memory. One path for all, since agy goes
#: on with a chat only from the folder it was begun in.
WORK = "/run/agentvoice-work"
#: Folders of a machine no agent's own folder may be.
SYSTEM = {"usr", "etc", "proc", "dev", "sys", "bin", "sbin", "lib", "lib64", "boot", "root", "nix"}

ENTRIES_MAX = 20_000        # files and folders looked at before a start
SURVEY_S = 10.0
SAVE_FILES = 200            # copied out after one turn
SAVE_BYTES = 200 * 1024 * 1024
PICTURE_MAX = 20 * 1024 * 1024
SCRATCH_BYTES = 256 * 1024 * 1024
RUNTIME_MAX_S = 3600
ASKED_MAX_S = 900           # a turn for another agent: the person may be waiting
GRACE_S = 60.0              # after a box has ended, before its place is taken back
#: How long a turn waits for the place: the person longer than an asker's turn
#: can last.
WAIT_S = {"person": ASKED_MAX_S + GRACE_S + 60, "asker": 600.0}
STOP_S = 5.0

#: Which of agy's tools each tool of a manifest is (its names in 1.6.2). A
#: name not here is refused, so a tool a later agy adds is refused too.
TOOLS = {
    "read": ("read_file", "view_file", "list_dir", "grep_search", "find_by_name"),
    "edit": ("write_file", "edit_file", "write_to_file", "replace_file_content",
             # Its picture maker is a helper agent; what a helper does passes
             # the guard as well, and is in the same box.
             "generate_image", "invoke_subagent", "send_message"),
    "web": ("search_web", "read_url_content"),
    "shell": ("run_command",),
}

CLOSED_SH = """#!/bin/sh
# agy lets a tool run when its hook crashes, is slow or talks nonsense, so
# this always answers, and answers no unless the guard said exactly yes.
out=$(timeout -k 1 5 /usr/bin/python3 -I "$@" 2>/dev/null) || out=
case "$out" in
  '{"decision": "allow"}') printf '%s' "$out" ;;
  *) printf '{"decision":"deny","reason":"Not one of the tools this agent was approved for."}' ;;
esac
"""


class Refused(Exception):
    """Why no box was made: a sentence for the person."""


#: Why a turn that only ever waited for its agent's place was not run
#: (collab.py tells that from a turn that went wrong).
STILL_BUSY = "it is still busy with someone else's request"


# --- whether a box can be made here ------------------------------------------------------

def _run(argv, timeout=10.0, **kw):
    return subprocess.run(argv, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                          timeout=timeout, **kw)


def agy_path() -> str:
    """The agy that is run, which the box can only have from /usr."""
    exe = shutil.which("agy")
    real = os.path.realpath(exe) if exe else ""
    if not real.startswith("/usr/"):
        raise Refused("Antigravity has to be installed with the system (under /usr) for an "
                      "application agent to run on it")
    return real


_VERSIONS: dict = {}


def agy_version(exe: str) -> str:
    """What this very file says its version is, asked once for each file."""
    st = os.stat(exe)
    mark = (exe, st.st_ino, st.st_size, st.st_mtime_ns)
    if mark not in _VERSIONS:
        said = _run([exe, "--version"])
        got = re.match(r"(\d+\.\d+\.\d+)\s*$", said.stdout)
        if said.returncode != 0 or not got:
            return ""
        _VERSIONS[mark] = got.group(1)
    return _VERSIONS[mark]


def check() -> str:
    """The agy to run, or Refused: every program the box is made of is here,
    and agy is the one that was tested."""
    for need, what in (("/usr/bin/bwrap", "bubblewrap"), ("/usr/bin/systemd-run", "systemd"),
                       ("/usr/bin/python3", "Python")):
        if not os.access(need, os.X_OK):
            raise Refused(f"its closed box needs {what} ({need}), which is not installed")
    exe = agy_path()
    try:
        got = agy_version(exe)
    except (OSError, subprocess.SubprocessError):
        got = ""
    if got != TESTED:
        raise Refused(f"Antigravity is {got or 'a version that can’t be told'}, and its closed "
                      f"box was tested on {TESTED}")
    return exe


def _marks(exe: str) -> list:
    """This boot and these very programs: what a kept yes was said about."""
    out = [Path("/proc/sys/kernel/random/boot_id").read_text().strip()]
    for f in (exe, "/usr/bin/bwrap", "/usr/bin/systemd-run", os.path.realpath(__file__)):
        st = os.stat(f)
        out += [f, st.st_ino, st.st_size, st.st_mtime_ns]
    return out


def why_not() -> str:
    """Why no application agent can run on Antigravity here, "" when one can:
    `check`, and a small box really made, once for each boot and set of
    programs. For the page; a launch makes its own and finds out itself."""
    try:
        exe = check()
        import paths
        marks = _marks(exe)
        keep = paths.RUNTIME_DIR / "agy-box" / "works.json"
        try:
            if json.loads(keep.read_text()) == marks:
                return ""
        except (OSError, ValueError):
            pass
        _private(keep.parent)
        room = keep.parent / f"try-{secrets.token_hex(6)}"
        _private(room)
        try:
            for d in ("low", "up", "work"):
                os.mkdir(room / d)
            done = _run(_unit_argv(f"agentvoice-agy-try-{secrets.token_hex(6)}", 20)
                        + _bwrap_base() + ["--overlay-src", str(room / "low"), "--overlay",
                                           str(room / "up"), str(room / "work"), "/tmp/x",
                                           "--", "/usr/bin/true"], timeout=20)
        finally:
            _remove(room)
        if done.returncode != 0:
            return "its closed box could not be made on this computer"
        tmp = keep.with_name(f".works-{os.getpid()}")
        tmp.write_text(json.dumps(marks))
        os.replace(tmp, keep)
        return ""
    except Refused as e:
        return str(e)
    except Exception as e:      # noqa: BLE001 -- what cannot be tried does not work
        return f"its closed box could not be tried ({type(e).__name__})"


def known_to_work() -> bool:
    """Whether `why_not` said yes of this boot and these very programs. Only
    reads, so it can be asked all the time. Unsure is no: `try_soon` finds out."""
    try:
        import paths
        keep = paths.RUNTIME_DIR / "agy-box" / "works.json"
        return json.loads(keep.read_text()) == _marks(agy_path())
    except Exception:           # noqa: BLE001 -- not known to
        return False


_trying = threading.Lock()
_tried_at = [float("-inf")]


def try_soon(every_s: float = 60.0) -> None:
    """Have `why_not` asked off this thread, once every `every_s` at most."""
    with _trying:
        if time.monotonic() - _tried_at[0] < every_s:
            return
        _tried_at[0] = time.monotonic()
    threading.Thread(target=why_not, name="agy-box-try", daemon=True).start()


# --- the pieces of the command line ------------------------------------------------------

def _unit_argv(unit: str, seconds: int) -> list[str]:
    return ["/usr/bin/systemd-run", "--user", "--quiet", "--pipe", "--wait", "--collect",
            f"--unit={unit}", "-p", "MemoryMax=2G", "-p", "MemorySwapMax=0", "-p", "TasksMax=512", "-p", "LimitFSIZE=1G",
            "-p", f"RuntimeMaxSec={seconds}", "-p", "TimeoutStopSec=2",
            "-p", "KillMode=control-group", "-p", "NoNewPrivileges=yes",
            # What no namespace of bubblewrap's divides. The kernel's keyrings
            # hold text for as long as the login lasts and are one for every
            # box; a vsock reaches any box, and any virtual machine, here.
            "-p", "KeyringMode=private", "-p", "SystemCallFilter=~@keyring",
            "-p", "SystemCallErrorNumber=EPERM", "-p", "SystemCallArchitectures=native",
            "-p", "RestrictAddressFamilies=AF_UNIX AF_INET AF_INET6 AF_NETLINK", "--"]


def _bwrap_base() -> list[str]:
    out = ["/usr/bin/bwrap", "--unshare-user", "--unshare-pid", "--unshare-ipc", "--unshare-uts",
           "--unshare-cgroup-try", "--unshare-net", "--disable-userns", "--cap-drop", "ALL",
           "--die-with-parent", "--new-session", "--clearenv",
           "--ro-bind", "/usr", "/usr", "--symlink", "usr/bin", "/bin",
           "--symlink", "usr/lib", "/lib", "--symlink", "usr/lib", "/lib64",
           "--proc", "/proc", "--ro-bind", "/dev/null", "/proc/keys", "--dev", "/dev"]
    for where in ("/tmp", "/run"):
        out += ["--size", str(SCRATCH_BYTES), "--tmpfs", where]
    return out


def _private(folder: Path) -> Path:
    """`folder`, ours alone, a real folder and never a link."""
    folder = Path(folder)
    folder.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        os.mkdir(folder, 0o700)
    except FileExistsError:
        pass
    st = os.lstat(folder)
    if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid():
        raise OSError(errno.ENOTDIR, "not a folder of ours", str(folder))
    os.chmod(folder, 0o700)
    return folder


def _remove(folder) -> None:
    """Delete a folder we made. The kernel leaves an overlay's work folder
    with no permissions, so each folder is opened up on the way down."""
    for top, dirs, _ in os.walk(folder):
        for d in dirs:
            if not os.path.islink(os.path.join(top, d)):
                os.chmod(os.path.join(top, d), 0o700)
    shutil.rmtree(folder, ignore_errors=True)


def _write(path: Path, text: str, mode: int = 0o400) -> None:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, mode)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text)


# --- which files may be in it -------------------------------------------------------------

class _Ctx:
    """What apprules.judge is told of a call beside its paths."""
    boxed = True                # its save folder is a place of its own (apprules)

    def __init__(self, spec, cwd, kind, path):
        self.spec, self.cwd = spec, cwd
        self.tool = "Write" if kind == "write" else "Read"
        self.tool_input = {"file_path": path}

    @staticmethod
    def opened(path) -> bool:
        return False            # a limit on files is not held here, so never "within" it


class _Judge:
    """Whether one path may be in the box, or saved from it. Every question is
    another module's to answer: the built-in secrets and the private-paths
    list (`exclusions`, always, whether or not its manifest asks for them:
    the box has a way out to Google), the rules (`apprules`), the declared
    changes (`permission_hook`). What cannot be judged may not."""

    def __init__(self, spec: dict, rule_sets: list, cwd: str = WORK, asked_by=()):
        import exclusions
        self.spec, self.sets, self.cwd, self.ex = spec, rule_sets, cwd, exclusions
        self.judges: dict = {}
        import apprules
        # Its own private paths, and those of the application agent asking.
        self.matchers = []
        for one in (spec, *asked_by):
            matcher = exclusions._matcher_or_refusal(
                apprules.ignore_of(one), time.monotonic() + exclusions.PATH_BUDGET_S)
            if isinstance(matcher, exclusions.Verdict):
                raise Refused(matcher.reason.removeprefix("Refused: "))
            self.matchers.append(matcher)

    def rules(self, kind: str, path: str) -> str:
        if not self.sets:
            return ""
        import apprules
        ctx = _Ctx(self.spec, self.cwd, kind, path)
        # `Judge` is the same judge for many paths, its rules read once.
        many = getattr(apprules, "Judge", None)
        if many is None:
            got = apprules.judge(self.sets, kind, [path], ctx)
        else:
            tool = "Write" if kind == "write" else "Read"
            if tool not in self.judges:
                self.judges[tool] = many(self.sets, ctx)
            got = self.judges[tool](kind, [path])
        return got if isinstance(got, str) else "its rules could not be checked"

    def read(self, path: str, folder: bool = False) -> str:
        for matcher in self.matchers:
            matcher.deadline = time.monotonic() + self.ex.PATH_BUDGET_S
            if not self.ex._guarded(lambda: self.ex._judge_one(matcher, path, self.cwd,
                                                               named=False)).allowed:
                return "it is a private file"
        return self.rules("list" if folder else "read", path)

    def write(self, path: str) -> str:
        return self.read(path) or self.change(path)

    def change(self, path: str) -> str:
        """`write`, of a path `read` was already asked about."""
        import permission_hook
        return self.rules("write", path) or permission_hook.declared_edit(self.spec, path)


def _plain(path) -> str:
    """`path` as one absolute spelling with no `.` or `..`."""
    full = os.path.expanduser(path) if isinstance(path, str) else ""
    if not full.startswith("/") or "\0" in full:
        raise Refused("one of its folders is not a plain path")
    return os.path.normpath("/" + full.lstrip("/"))


def _root(path) -> str:
    """A folder that may be put in the box at its own path, or Refused."""
    full, home = _plain(path), str(Path.home())
    for spelled in (full, os.path.realpath(full)):
        if spelled == "/" or (home + "/").startswith(spelled + "/"):
            raise Refused(f"{full} is too much to put in its closed box; pick a folder inside it")
        if any(_under(spelled, o) or _under(o, spelled) for o in _ours()):
            raise Refused(f"{full} holds Agent Voice's own files, so it can't be in its closed box")
        if spelled.split("/")[1] in SYSTEM or _under(spelled, INSIDE) or _under(spelled, WORK):
            raise Refused(f"{full} is a folder of the system's, so it can't be in its closed box")
    return full


def _ours() -> set[str]:
    """Agent Voice's own folders: the typed folder and the daemon's sockets
    are in the first. And the login's runtime folder, for the desktop's."""
    import paths
    got = {str(paths.RUNTIME_DIR), str(paths.DATA_DIR), str(paths.CONFIG_DIR),
           os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"}
    return {os.path.normpath(x) for x in got} | {os.path.realpath(x) for x in got}


def _under(path: str, folder: str) -> bool:
    return path == folder or path.startswith(folder.rstrip("/") + "/")


def _outermost(folders) -> list[str]:
    out: list[str] = []
    for f in sorted(set(folders), key=len):
        if not any(_under(f, o) for o in out):
            out.append(f)
    return out


def writes_to(spec: dict, rules: dict) -> list[str]:
    """The folders it may write in: the one the person picked, or else where
    each path its manifest declares begins. None without the edit tool."""
    if "edit" not in (spec.get("appTools") or ()):
        return []
    if "paths.write" in rules:
        return [_root(rules["paths.write"])]
    out = []
    for change in spec.get("changes") or ():
        if change.get("tool") != "edit":
            continue
        for pattern in change["paths"]:
            segs = pattern.split("/")
            fixed = next((i for i, s in enumerate(segs) if re.search(r"[*?\[\]{}!\\]", s)),
                         len(segs) - 1)
            out.append(_root("/".join(segs[:fixed]) or "/"))
    return _outermost(out)


def reads_from(spec: dict, rules: dict, writes: list[str]) -> list[str]:
    """The folders it may also read: those the person limited it to. With no
    such limit it reads none, which is less than its manifest asks for and is
    what the page says."""
    if "read" not in (spec.get("appTools") or ()):
        return []
    return [f for f in _outermost(_root(p) for p in rules.get("paths.only") or ())
            if not any(_under(f, w) or _under(os.path.realpath(f), os.path.realpath(w))
                       for w in writes)]


def named_in(rule_sets, folder: str) -> list[str]:
    """Every place the rules name inside `folder`, there or not: one that is
    made while the agent works must not appear either."""
    return [rel for rules in rule_sets for value in rules.get("paths.never") or ()
            for rel in inside(_plain(value), folder)]


def inside(path: str, folder: str) -> list[str]:
    """`path` as names under `folder`: as both are written, and as where their
    links lead now, since either may be a link to the other's place. The last
    name of `path` is taken as it is: a link there is marked, not followed."""
    real = os.path.join(os.path.realpath(os.path.dirname(path)), os.path.basename(path))
    return list(dict.fromkeys(
        os.path.relpath(p, f) for p, f in ((path, folder), (real, os.path.realpath(folder)),
                                           (os.path.realpath(path), os.path.realpath(folder)))
        if p != f and _under(p, f)))


def _stamp(st) -> tuple:
    return st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns


def survey(folder: str, refused, clock, before=None) -> list[str]:
    """What must not be seen in `folder`, as paths under it: each file and
    folder `refused(path, is_folder)` says no to. Links are judged and never
    followed. Refused when it cannot all be looked at."""
    hidden, todo = [], [""]
    while todo:
        here = todo.pop()
        try:
            with os.scandir(os.path.join(folder, here)) as it:
                entries = list(it)
        except FileNotFoundError:
            continue
        except OSError:
            if not here:
                raise Refused(f"{folder} could not be read, so it can't be in its closed "
                              "box") from None
            hidden.append(here)
            continue
        for e in entries:
            clock.one_more(folder)
            rel = os.path.join(here, e.name)
            is_folder = e.is_dir(follow_symlinks=False)
            plain = is_folder or e.is_symlink() or e.is_file(follow_symlinks=False)
            if not plain or refused(os.path.join(folder, rel), is_folder):
                hidden.append(rel)
            elif is_folder:
                todo.append(rel)
            elif before is not None and e.is_file(follow_symlinks=False):
                try:
                    before[os.path.join(folder, rel)] = _stamp(e.stat(follow_symlinks=False))
                except OSError:
                    pass            # without a starting stamp, never replace it
    return hidden


class _Clock:
    """The one limit every folder of a start shares."""

    def __init__(self):
        self.left, self.until = ENTRIES_MAX, time.monotonic() + SURVEY_S

    def one_more(self, folder) -> None:
        self.left -= 1
        if self.left < 0 or time.monotonic() > self.until:
            raise Refused(f"{folder} holds too much to check before each answer (over "
                          f"{ENTRIES_MAX:,} files or {SURVEY_S:g} seconds); pick a smaller folder")


def first_missing(folder: str, rel: str) -> str:
    """`rel`, or the first folder on its way that `folder` does not have. A
    mark hides a name only in a folder that is there underneath; in one made
    for the mark alone it would be listed, and tell the name instead."""
    parts = rel.split("/")
    for i in range(1, len(parts)):
        try:
            if stat.S_ISDIR(os.lstat(os.path.join(folder, *parts[:i])).st_mode):
                continue
        except OSError:
            pass
        return "/".join(parts[:i])
    return rel


def mask(layer: Path, hidden) -> None:
    """Make `layer`, laid over a folder, hide each of `hidden` by name: an
    overlay's "deleted" mark (a 0:0 character device), which stands whatever
    is put at that name underneath."""
    for rel in sorted(hidden, key=len):
        at = layer
        parts = rel.split("/")
        for p in parts[:-1]:
            at = at / p
            try:
                os.mkdir(at, 0o755)
            except FileExistsError:
                pass
            if not stat.S_ISDIR(os.lstat(at).st_mode):
                break
        if not stat.S_ISDIR(os.lstat(at).st_mode):
            continue            # a folder above it is hidden already
        try:
            os.mknod(at / parts[-1], stat.S_IFCHR, os.makedev(0, 0))
        except FileExistsError:
            if stat.S_ISDIR(os.lstat(at / parts[-1]).st_mode):
                raise Refused("a folder in its closed box could not be masked") from None


# --- one box ---------------------------------------------------------------------------------

class Box:
    """One turn's box: `argv` for Popen, `stop()`, `collect()`, `close()`."""

    def __init__(self, unit, argv, room, stage, saves, judge, brain, made, held, chat, chat_id,
                 grant, place, before=None):
        self.unit, self.argv = unit, argv
        self.room, self.stage = room, stage
        self.saves, self.judge, self.brain, self.made = saves, judge, brain, made
        #: An asker's `_Chat` and its id, "" for a new one; None for the person,
        #: whose chat id the daemon keeps.
        self.chat, self.chat_id, self.grant = chat, chat_id, grant
        self.held = held                # an asker's chat's lock
        self.place = place
        self._released = self._closed = False
        self._using = threading.Lock()
        self.began = time.time()
        self._over = False          # seen to have ended
        self.before, self.renamed = before, []
        self.cancelled = lambda: False

    def began_chat(self, chat_id: str) -> None:
        """Keep the chat agy started or loaded. An empty id forgets that chat."""
        if self.chat is not None and chat_id != self.chat_id:
            self.chat.keep(self.grant, chat_id)
            self.chat_id = chat_id

    def stop(self) -> None:
        """End the unit, and so everything in it. Returns at once."""
        if self._over:
            return
        try:
            subprocess.Popen(["/usr/bin/systemctl", "--user", "--no-block", "stop",
                              self.unit + ".service"], stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             start_new_session=True)
        except OSError:
            pass                # its stdin closing ends it as well

    def ended(self, wait_s: float = STOP_S) -> bool:
        """Whether nothing of it is left running, waiting up to `wait_s`."""
        until = time.monotonic() + wait_s
        while not self._over:
            try:
                got = _run(["/usr/bin/systemctl", "--user", "show", "-p", "ActiveState",
                            "--value", self.unit + ".service"], timeout=5)
                if got.returncode == 0 and got.stdout.strip() in ("inactive", "failed"):
                    self._over = True
                    break
            except (OSError, subprocess.SubprocessError):
                pass
            if time.monotonic() > until:
                return False
            time.sleep(0.05)
        return True

    def judge_again(self, spec: dict, rule_sets: list, asked_by=()) -> None:
        """What it wrote is judged by what holds now, not when it began."""
        self.judge = _Judge(spec, rule_sets, asked_by=asked_by)

    def collect(self) -> tuple[list[str], list[str], list[str]]:
        """(the files saved, why each other one was not, which of the saved
        ones its picture maker made): what it wrote, copied to the real folders.
        Only for a turn that finished, once `ended()`. No link is followed on
        either side."""
        with self._using:
            if self.cancelled():
                return [], [], []
            if self._closed:
                return [], ["what it made: the answer was taken up too late"], []
            return self._collect()

    def _collect(self) -> tuple[list[str], list[str], list[str]]:
        word = self.chat.word if self.chat is not None else ""
        out = _Saver(self.judge, self.made, word, self.before, self.cancelled)
        held = None
        if word and self.saves:
            try:
                held = self.made.lock()
            except OSError:
                return [], ["what it made: it was busy saving for others"], []
        try:
            with out.staged:
                for written, upper in self.saves:
                    out.folder(upper, written)
                if self.saves:
                    out.pictures(self.brain, self.saves[0][0], self.began)
                out.finish()
        except _Stopped:
            pass
        finally:
            if held is not None:
                os.close(held)
        self.renamed = out.renamed
        return out.saved, out.not_saved, out.made_pictures

    def launched(self) -> None:
        """From here on the box is closed however its turn goes: also when
        whoever reads the turn hangs, or lets it lie."""
        threading.Thread(target=self._watch, daemon=True).start()

    def _watch(self, every=5.0, soon=0.2) -> None:
        over_at = None
        while not self._closed:
            time.sleep(soon if self._released else every)
            if self.ended(0):
                over_at = over_at or time.monotonic()
                if self._released or time.monotonic() - over_at > GRACE_S:
                    self.close()
            elif self._released:
                self.stop()

    def release(self) -> None:
        """The turn is done with it: end it, and free its place as soon as it
        is seen to have ended."""
        self._released = True
        self.stop()
        if self.ended():
            self.close()

    def close(self) -> None:
        """Remove what is left of it, then let the next one in."""
        with self._using:
            if self._closed:
                return
            self._closed = True
            _remove(self.room)
            _remove(self.stage)
            if self.held is not None:
                os.close(self.held)
            self.place.release()


_PICTURES = {b"\x89PNG\r\n\x1a\n": ".png", b"\xff\xd8\xff": ".jpg", b"RIFF": ".webp"}


class _Stopped(Exception):
    pass


class _Saver:
    def __init__(self, judge, made, word="", before=None, cancelled=lambda: False):
        self.judge, self.saved, self.not_saved = judge, [], []
        self.made, self.word = made, word       # "" is the person
        self.before, self.cancelled = before or {}, cancelled
        self.staged, self.pending = ExitStack(), []
        self.renamed, self.made_pictures = [], []
        self.bytes = 0

    def _check(self) -> None:
        if self.cancelled():
            raise _Stopped()

    def folder(self, upper: Path, written: str) -> None:
        todo = [""]
        while todo:
            self._check()
            here = todo.pop()
            try:
                with os.scandir(upper / here) as it:
                    entries = sorted(it, key=lambda e: e.name)
            except OSError:         # it took its own folder's permissions away
                self._no(os.path.join(written, here), "it could not be read")
                continue
            for e in entries:
                self._check()
                rel = os.path.join(here, e.name)
                st = e.stat(follow_symlinks=False)
                if stat.S_ISCHR(st.st_mode):
                    continue        # masked, or deleted in the box: ours stays
                elif not e.name.isprintable():
                    self._no(os.path.join(written, rel), "its name can't be shown as it is")
                elif stat.S_ISDIR(st.st_mode):
                    todo.append(rel)
                elif not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
                    self._no(os.path.join(written, rel), "it is not a plain file")
                else:
                    self.one(e.path, written, rel)

    def pictures(self, brain: Path, folder: str, began: float) -> None:
        """agy keeps a picture it made with its chats, not where it was asked
        to; one made this turn is saved in the folder."""
        found = []
        for top, dirs, names in os.walk(brain):
            if top.count("/") - str(brain).count("/") >= 4:
                dirs.clear()
            for n in names:
                self._check()
                at = os.path.join(top, n)
                try:
                    with _open_plain(at) as f:
                        st, head = os.fstat(f.fileno()), f.read(12)
                except OSError:
                    continue
                ext = next((x for m, x in _PICTURES.items() if head.startswith(m)), "")
                if ext and (ext != ".webp" or head[8:12] == b"WEBP") \
                        and st.st_mtime >= began:
                    found.append((st.st_mtime, at, ext, st.st_size))
        for _, at, ext, size in sorted(found):
            stem = re.sub(r"[^A-Za-z0-9_-]+", "-", os.path.splitext(os.path.basename(at))[0])[:60]
            stem = f"{time.strftime('%Y-%m-%d')}-{stem.strip('-') or 'picture'}"
            if size > PICTURE_MAX:
                self._no(os.path.join(folder, stem + ext), "the picture is too large to save")
                continue
            name = next((x for x in (stem + (f"-{n}" if n > 1 else "") + ext
                                     for n in range(1, 100))
                         if not os.path.lexists(os.path.join(folder, x))
                         and x not in [p[2] for p in self.pending if p[0] == folder]), "")
            if name:
                self.one(at, folder, name, picture=True)
            else:
                self._no(os.path.join(folder, stem + ext), "too many have that name")

    def _no(self, path: str, why: str) -> None:
        shown = "".join(c if c.isprintable() else "?" for c in path[-300:])
        self.not_saved.append(f"“{shown}”: {why}")

    def _why(self, folder: str, real: str, rel: str) -> str:
        to = os.path.join(folder, rel)
        return self.judge.write(to) or (
            self.judge.read(os.path.join(real, rel)) if real != folder else "")

    def one(self, source: str, folder: str, rel: str, picture=False) -> None:
        """Stage a copy beside its destination. Publish only after all copies."""
        self._check()
        to = os.path.join(folder, rel)
        try:
            real = os.path.realpath(folder)
            if os.path.realpath(os.path.dirname(to)) != \
                    os.path.normpath(os.path.join(real, os.path.dirname(rel))):
                return self._no(to, "there is a link on the way to it")
            why = self._why(folder, real, rel)
            if why:
                return self._no(to, why)
            with ExitStack() as staged, _open_plain(source) as f:
                size = os.fstat(f.fileno()).st_size
                if len(self.pending) >= SAVE_FILES or self.bytes + size > SAVE_BYTES:
                    return self._no(to, "it wrote too much in one answer")
                self.bytes += size
                at = self._parent(real, rel, create=True)
                staged.callback(os.close, at)
                tmp = f".agentvoice-{secrets.token_hex(8)}"
                fd = os.open(tmp, os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
                             | os.O_CLOEXEC, 0o644, dir_fd=at)
                staged.callback(self._discard, at, tmp)
                with os.fdopen(fd, "w+b") as o:
                    self._copy(f, o)
                    o.flush()
                    os.utime(fd, ns=(os.fstat(fd).st_atime_ns, os.fstat(f.fileno()).st_mtime_ns))
                    o.seek(0)
                    digest = _digest(o) if self.word else ""
                self.pending.append((folder, real, rel, at, tmp, digest, picture))
                self.staged.callback(staged.pop_all().close)
        except OSError as e:
            self._no(to, e.strerror or "it could not be written")

    def _copy(self, f, o) -> None:
        while True:
            self._check()
            data = f.read(256 * 1024)
            if not data:
                return
            o.write(data)

    @staticmethod
    def _discard(at, tmp) -> None:
        try:
            os.unlink(tmp, dir_fd=at)
        except FileNotFoundError:
            pass

    def _parent(self, real: str, rel: str, create=False) -> int:
        """Open each folder from the one above, following no link."""
        at = os.open("/", os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
        try:
            for name in [p for p in (real + "/" + os.path.dirname(rel)).split("/") if p]:
                made = False
                if create:
                    try:
                        os.mkdir(name, 0o755, dir_fd=at)
                    except OSError as e:
                        if e.errno not in (errno.EEXIST, errno.EACCES, errno.EROFS, errno.EPERM):
                            raise
                    else:
                        made = True
                deeper = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
                                 | os.O_CLOEXEC, dir_fd=at)
                if made:
                    self.staged.callback(self._empty_folder, os.dup(at), name, os.fstat(deeper))
                os.close(at)
                at = deeper
            return at
        except BaseException:
            os.close(at)
            raise

    @staticmethod
    def _empty_folder(parent, name, made) -> None:
        try:
            if os.path.samestat(made, os.stat(name, dir_fd=parent, follow_symlinks=False)):
                os.rmdir(name, dir_fd=parent)
        except OSError:
            pass
        finally:
            os.close(parent)

    @staticmethod
    def _destination(at, name):
        try:
            st = os.stat(name, dir_fd=at, follow_symlinks=False)
        except FileNotFoundError:
            return None
        if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
            raise OSError(errno.EEXIST, "something else has that name")
        return _stamp(st)

    def finish(self) -> None:
        for folder, real, rel, at, tmp, digest, picture in self.pending:
            self._check()
            to = os.path.join(folder, rel)
            try:
                name = self._commit(folder, real, rel, at, tmp, digest, picture)
                if name is not None:
                    self.saved.append(name)
                    if picture:
                        self.made_pictures.append(name)
                    if name != to:
                        self.renamed.append(name)
            except OSError as e:
                self._no(to, e.strerror or "it could not be written")

    def _commit(self, folder, real, rel, at, tmp, digest, picture):
        to = os.path.join(folder, rel)
        name = os.path.basename(rel)
        old = self._destination(at, name)
        if old is None or (not picture and old == self.before.get(to)):
            if self._publish(folder, real, rel, at, tmp, digest, old):
                return to
            self._destination(at, name)     # still never replace a link or special file
        stem, ext = os.path.splitext(name)
        for n in range(2, 100):
            self._check()
            other = os.path.join(os.path.dirname(rel), f"{stem}-{n}{ext}")
            if os.path.lexists(os.path.join(real, other)):
                continue
            if self._why(folder, real, other):
                continue
            if self._publish(folder, real, other, at, tmp, digest, None):
                return os.path.join(folder, other)
        self._no(to, "no free name it could save beside it")

    def _publish(self, folder, real, rel, at, tmp, digest, old) -> bool:
        self._check()
        if self.word:
            new = _stamp(os.stat(tmp, dir_fd=at, follow_symlinks=False))[:-1]
            self.made.put({os.path.join(p, rel) for p in (folder, real)},
                          self.word, digest, new, old)
        if real != os.path.realpath(folder):
            raise OSError(errno.ESTALE, "its folder moved")
        here = self._parent(real, rel)
        try:
            if not os.path.samestat(os.fstat(at), os.fstat(here)):
                raise OSError(errno.ESTALE, "its folder moved")
        finally:
            os.close(here)
        name = os.path.basename(rel)
        if old is not None and self._destination(at, name) != old:
            return False
        self._check()
        if old is not None:
            os.rename(tmp, name, src_dir_fd=at, dst_dir_fd=at)
        else:
            try:
                _rename_new(at, tmp, name)
            except FileExistsError:
                return False
        return True


def _rename_new(at: int, before: str, after: str) -> None:
    """Linux renameat2 with RENAME_NOREPLACE."""
    import ctypes
    rename = getattr(ctypes.CDLL(None, use_errno=True), "renameat2", None)
    if rename is None:
        raise OSError(errno.ENOSYS, "a free name could not be reserved")
    if rename(at, os.fsencode(before), at, os.fsencode(after), 1) != 0:
        error = ctypes.get_errno()
        if error not in (errno.EINVAL, errno.ENOSYS, errno.ENOTSUP):
            raise OSError(error, os.strerror(error))
        # A folder on a disk without it: a second name also never replaces.
        os.link(before, after, src_dir_fd=at, dst_dir_fd=at, follow_symlinks=False)
        os.unlink(before, dir_fd=at)


def _guard_files(room: Path, spec: dict, skills) -> None:
    """What the box is given of ours, read-only: the guard, its list of
    tools, the hooks file agy reads, and the skills as they were hashed."""
    tools = spec.get("appTools") or ()
    names = [n for t in ("read", "edit", "web") if t in tools for n in TOOLS[t]]
    if skills and "read" not in tools:
        names += TOOLS["read"]      # each skill is a file it is told to read
    if any(t == "shell" or str(t).startswith("cli:") for t in tools):
        names += TOOLS["shell"]
    ours = _private(room / "ours")
    _write(ours / "policy.json", json.dumps({"tools": names}))
    _write(ours / "closed.sh", CLOSED_SH)
    shutil.copyfile(Path(__file__).resolve().parent / "agy_guard.py", ours / "agy_guard.py")
    command = f"/bin/sh {INSIDE}/ours/closed.sh {INSIDE}/ours/agy_guard.py hook {INSIDE}/ours/policy.json"
    for name in OWN_FOLDERS:
        _private(room / name)
    _write(room / ".agents" / "hooks.json", json.dumps({"agentvoice": {"PreToolUse": [
        {"matcher": "*", "hooks": [{"type": "command", "command": command, "timeout": 10}]}]}}))
    _private(room / "skills")
    for skill in skills:
        folder = _private(room / "skills" / skill.name.replace("/", "-").replace(":", "-"))
        for rel, data in skill.buffers.items():
            to = folder / rel
            to.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            to.write_bytes(data)


def skill_folder(name: str) -> str:
    """Where a skill is, in the box."""
    return f"{INSIDE}/skills/{name.replace('/', '-').replace(':', '-')}"


def home_of(agent_id: str) -> Path:
    """What Agent Voice keeps on disk for the agent's boxes: its chats with
    agy (`state`) and, while one runs, what it wrote. In its folder of
    DATA/app-agents, which no agent may open and Remove takes away."""
    import paths
    return paths.APP_AGENTS_DIR / agent_id / "agy"


def _unit_prefix(agent_id: str) -> str:
    """The start of every unit name of this agent, for this Agent Voice's data
    folder: another one here (a test) never stops these."""
    import hashlib
    import paths
    here = hashlib.sha256(str(paths.DATA_DIR).encode()).hexdigest()[:8]
    return f"agentvoice-agy-{here}-{agent_id}"


def _sweep(agent_id: str, home: Path) -> None:
    """End and remove whatever is left of this agent's earlier boxes, whoever
    they were for. Its `Place` is held, so none of them is anybody's now."""
    got = _run(["/usr/bin/systemctl", "--user", "stop", _unit_prefix(agent_id) + ".*.service"])
    if got.returncode != 0:
        raise Refused("what was left of its last closed box could not be ended")
    import paths
    for old in (*home.glob("stage-*"), *(paths.RUNTIME_DIR / "agy-box").glob(f"{agent_id}.*")):
        _remove(old)


class Place:
    """The one place an agent has for a box: two of its boxes at once could
    signal to each other through the machine itself (a lock on /dev/null, how
    busy it is), and each is somebody's chat. The person counts too.

    A lock on a file, so it is free the moment whoever holds it dies. The
    person goes first: while they wait they hold a second one, and an asker
    takes the place only when that is free."""

    def __init__(self, agent_id: str, asker: str = ""):
        import paths
        _private(paths.APP_AGENTS_DIR)
        _private(paths.APP_AGENTS_DIR / agent_id)
        home = _private(home_of(agent_id))
        self.agent_id, self.asker = agent_id, asker
        self.turn, self.first = home / ".turn", home / ".person-waits"
        self.fd = self.waits = None

    @staticmethod
    def _try(path: Path, how: int):
        fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
        try:
            fcntl.flock(fd, how | fcntl.LOCK_NB)
            return fd
        except BlockingIOError:
            os.close(fd)
            return None

    def take(self) -> bool:
        """Take it if it is free now. Never waits."""
        if self.fd is not None:
            return True
        if self.asker:
            clear = self._try(self.first, fcntl.LOCK_SH)
            if clear is None:
                return False
            try:
                self.fd = self._try(self.turn, fcntl.LOCK_EX)
            finally:
                os.close(clear)
        else:
            self.fd = self._try(self.turn, fcntl.LOCK_EX)
            if self.fd is not None:
                self._stop_waiting()
            elif self.waits is None:
                self.waits = self._try(self.first, fcntl.LOCK_EX)
        return self.fd is not None

    def _stop_waiting(self) -> None:
        if self.waits is not None:
            os.close(self.waits)
            self.waits = None

    def release(self) -> None:
        self._stop_waiting()
        if self.fd is not None:
            os.close(self.fd)
            self.fd = None


def _locked(path: Path, wait_s: float) -> int:
    """A lock on `path`, as an open file that lets it go when closed (or when
    this process dies). Raises BlockingIOError when it is not to be had."""
    fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    until = time.monotonic() + wait_s
    while True:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return fd
        except BlockingIOError:
            if time.monotonic() > until:
                os.close(fd)
                raise
            time.sleep(0.05)


def _digest(f) -> str:
    import hashlib
    return hashlib.file_digest(f, "sha256").hexdigest()


def _open_plain(path):
    """`path` open for reading, only if it is a file with one name and no link."""
    f = open(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC), "rb")
    st = os.fstat(f.fileno())
    if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
        f.close()
        raise OSError(errno.EINVAL, "it is not a plain file")
    return f


class _Made:
    """The files saved for an agent that asked: {path: [its caller word, or ""
    once that chat is gone, sha256 as saved]}. Kept from every other asker: what
    is in one could say what was asked. One changed since, by the person or in
    their chat, is no longer shown to the asker either: the change is not its
    to see. New entries also carry the identity of the staged file and, until
    publication, the previous file's digest and stamp. A list that cannot be
    read refuses the start. Changed only under `lock`."""
    MAX = 5000
    WAIT_S = 20.0

    def __init__(self, home: Path):
        self.at, self.lock_at = home / "made-for-others.json", home / ".saving"

    def lock(self) -> int:
        return _locked(self.lock_at, self.WAIT_S)

    def read(self) -> dict:
        try:
            fd = os.open(self.at, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
        except FileNotFoundError:
            return {}
        with os.fdopen(fd, encoding="utf-8") as f:
            got = json.load(f)
        if not isinstance(got, dict) or not all(self._entry(v) for v in got.values()):
            raise ValueError("not a list of files")
        return got

    @staticmethod
    def _entry(v) -> bool:
        def stamp(value, size):
            return isinstance(value, list) and len(value) == size and all(
                type(n) is int for n in value)
        return (isinstance(v, list) and len(v) in (2, 5)
                and all(isinstance(x, str) for x in v[:2])
                and (len(v) == 2 or (stamp(v[2], 4) and isinstance(v[3], str)
                     and (stamp(v[4], 5) if v[3] else v[4] is None))))

    @staticmethod
    def _expected(entry, st) -> str:
        if len(entry) == 2 or list(st[:-1]) == entry[2]:
            return entry[1]
        return entry[3] if list(st) == entry[4] else ""

    def _write(self, now: dict) -> None:
        if len(now) > self.MAX:
            raise OSError(errno.ENOSPC, "too many files were saved for other agents")
        tmp = self.at.with_name(f".made-{secrets.token_hex(6)}")
        _write(tmp, json.dumps(now), 0o600)
        os.replace(tmp, self.at)

    def put(self, names, word: str, digest: str, new, old) -> None:
        """Record the intent before publishing. Both outcomes can be read
        after a failure or interruption, by matching the file on disk."""
        now = self.read()
        previous = ""
        if old is not None:
            for path in names:
                entry = now.get(path)
                if entry and entry[0] == word:
                    previous = self._expected(entry, old)
                    if previous:
                        break
            if not previous:
                raise OSError(errno.ESTALE, "its previous saved file could not be checked")
        self._write({p: v for p, v in now.items() if os.path.lexists(p)}
                    | {p: [word, digest, new, previous, old] for p in names})

    def nobodys(self, word: str) -> None:
        """The chat with `word` is gone: a new one is shown none of its files."""
        now = self.read()
        if any(v[0] == word for v in now.values()):
            self._write({p: ["" if v[0] == word else v[0], *v[1:]] for p, v in now.items()})

    def is_of(self, path: str, word: str) -> bool:
        """Whether what is at `path` now is what was saved there for `word`."""
        got = self.read().get(path)
        if got is None or got[0] != word:
            return False
        with _open_plain(path) as f:
            expected = self._expected(got, _stamp(os.fstat(f.fileno())))
            return bool(expected) and _digest(f) == expected

    def copies(self, word: str, folder: str, into: Path, judge, clock, before) -> None:
        """The files saved for `word` in `folder`, copied into `into`."""
        for path, entry in self.read().items():
            if entry[0] != word or not _under(path, folder) or path == folder:
                continue
            clock.one_more(folder)
            if judge.write(path):
                continue
            try:
                f = _open_plain(path)
            except OSError:
                continue
            with f:
                start = _stamp(os.fstat(f.fileno()))
                digest = self._expected(entry, start)
                if not digest:
                    continue
                to = into / os.path.relpath(path, folder)
                to.parent.mkdir(parents=True, exist_ok=True)
                with open(to, "xb") as o:
                    shutil.copyfileobj(f, o)
                stable = start == _stamp(os.fstat(f.fileno()))
            with open(to, "rb") as o:
                same = _digest(o) == digest     # of the copy: nothing changes it now
            if not same:
                to.unlink()
            elif stable:
                before[path] = start


class _Chat:
    """One asker's chat with the agent, in `calls/<word>/`: agy's own files of
    it (`state`), its id, and the `grant` it was begun under. One turn at a
    time (`lock`)."""

    def __init__(self, agent_id: str, word: str):
        import callerword
        import paths
        # The word is the folder's name, so only one the parser knows, and
        # never the person's.
        who = callerword.parse(word)
        if who is None or who[0] == callerword.PERSON or not _WORD.fullmatch(word):
            raise Refused("who is asking can't be told")
        _private(paths.APP_AGENTS_DIR)
        _private(paths.APP_AGENTS_DIR / agent_id)
        self.calls = _private(paths.APP_AGENTS_DIR / agent_id / "calls")
        self.agent_id, self.word = agent_id, word
        self.folder = self.calls / word

    def lock(self, wait_s: float) -> int:
        try:
            return _locked(self.calls / f".lock-{self.word}", wait_s)
        except BlockingIOError:
            raise Refused("it is still working on what this agent asked before") from None

    def delete(self) -> None:
        """Under its lock. What it saved is nobody's from now on. Raises when
        any of it is left."""
        home = _private(home_of(self.agent_id))
        made = _Made(home)
        held = made.lock() if made.at.exists() else None
        try:
            if held is not None:
                made.nobodys(self.word)
            if os.path.lexists(self.folder):
                # Out of the way in one step, so half of it is never found.
                old = self.calls / f".gone-{secrets.token_hex(6)}"
                os.rename(self.folder, old)
                _remove(old)
                if os.path.lexists(old):
                    raise OSError(errno.ENOTEMPTY, "its chat could not be deleted")
        finally:
            if held is not None:
                os.close(held)

    def open(self, grant: str) -> str:
        """Its chat id to go on with, "" for a new chat: one begun under any
        other `grant`, or that cannot be read, is deleted first. Under its lock."""
        for old in self.calls.glob(".gone-*"):
            _remove(old)
        try:
            with _open_plain(self.folder / "chat.json") as f:
                got = json.load(f)
            if got["grant"] == grant and isinstance(got["id"], str):
                return got["id"]
        except (OSError, ValueError, KeyError, TypeError):
            pass
        self.delete()
        _private(self.folder)
        self.keep(grant, "")
        return ""

    def keep(self, grant: str, chat_id: str) -> None:
        tmp = self.folder / f".chat-{secrets.token_hex(6)}"
        _write(tmp, json.dumps({"grant": grant, "id": chat_id}), 0o600)
        os.replace(tmp, self.folder / "chat.json")


_WORD = re.compile(r"[a-z0-9][a-z0-9-]{0,63}(?:\+=?[a-z0-9][a-z0-9-]{0,63})?")


def forget(agent_id: str, word: str) -> str:
    """End the chat `word` has with the agent and delete it: the switch went
    off, the agent was approved again or revoked, or the link is gone. Its box
    is ended first. "" when none of it is left, else why: then a later call
    must be refused, which one under another `grant` is by itself."""
    try:
        chat = _Chat(agent_id, word)
        _run(["/usr/bin/systemctl", "--user", "stop", f"{_unit_of(agent_id, word)}.*.service"])
        held = chat.lock(10)
        try:
            chat.delete()
        finally:
            os.close(held)
        return ""
    except Refused as e:
        return str(e)
    except Exception as e:      # noqa: BLE001 -- said, so the call is refused
        return f"its chat for {word} could not be deleted ({type(e).__name__})"


def chats(agent_id: str) -> list[str]:
    """The caller words the agent has a chat for now."""
    import paths
    try:
        return sorted(n for n in os.listdir(paths.APP_AGENTS_DIR / agent_id / "calls")
                      if _WORD.fullmatch(n))
    except FileNotFoundError:
        return []


def _unit_of(agent_id: str, asker: str) -> str:
    """The start of the name of one chat's units. A caller word holds
    characters a unit's name does not, so it goes in as a digest."""
    import hashlib
    who = "asked-" + hashlib.sha256(asker.encode()).hexdigest()[:12] if asker else "you"
    return f"{_unit_prefix(agent_id)}.{who}"


def prepare(spec: dict, agent, rule_sets: list, place: Place, grant: str = "",
            asked_by=()) -> Box:
    """Everything one turn's box needs, made and judged now; or Refused, and
    then nothing may run. `agent`: the appagents.AppAgent this launch's check
    read, with its skills' bytes. `rule_sets`: every set of rules it is held to.
    `place`: the agent's, held, for `place.asker`: the caller word this turn is
    for, "" for the person. It is the box's from here on. `grant`: what
    allows it now (the approval, the switch, the link), whose change ends the
    chat it has had."""
    try:
        return _prepare(spec, agent, rule_sets, place, grant, asked_by)
    except Refused:
        raise
    except Exception as e:          # noqa: BLE001 -- no box, no agent
        raise Refused(f"its closed box could not be made ({type(e).__name__})") from None


def _prepare(spec, agent, sets, place, grant="", asked_by=()) -> Box:
    import paths
    if place.fd is None or place.agent_id != spec["id"]:
        raise Refused("another of its boxes may be up")
    asker = place.asker
    exe = check()
    agent_id, person = spec["id"], str(Path.home())
    source = f"{person}/.gemini/antigravity-cli"
    if not os.path.isfile(f"{source}/{SIGN_IN[0]}") or not os.path.getsize(f"{source}/{SIGN_IN[0]}"):
        raise Refused("Antigravity is not signed in; run agy once in a terminal")
    rules = dict(spec["settings"]["rules"])
    judge = _Judge(spec, sets, asked_by=asked_by)
    writes = writes_to(spec, rules)
    reads = reads_from(spec, rules, writes)

    home = _private(home_of(agent_id))
    _sweep(agent_id, home)
    made = _Made(home)
    tag = secrets.token_hex(6)
    _private(paths.RUNTIME_DIR)
    _private(paths.RUNTIME_DIR / "agy-box")
    room = _private(paths.RUNTIME_DIR / "agy-box" / f"{agent_id}.{tag}")
    stage = _private(home / f"stage-{tag}")
    held, chat, chat_id = None, None, ""
    try:
        if asker:
            chat = _Chat(agent_id, asker)
            held = chat.lock(5)
            chat_id = chat.open(grant)
        others = [p for p, v in made.read().items() if v[0] != asker] if asker else []
        _guard_files(room, spec, agent.skills)
        state = _private((chat.folder if asker else home) / "state")
        b = _bwrap_base() + ["--size", str(SCRATCH_BYTES), "--tmpfs", person]
        for var, value in (("HOME", person), ("PATH", "/usr/bin"), ("LANG", "C.UTF-8"),
                           ("TERM", "dumb"), ("HTTPS_PROXY", "http://127.0.0.1:3128"),
                           ("HTTP_PROXY", "http://127.0.0.1:3128")):
            b += ["--setenv", var, value]
        for f in ("/etc/ssl", "/etc/ca-certificates", "/etc/hosts", "/etc/nsswitch.conf",
                  "/etc/passwd", "/etc/localtime"):
            b += ["--ro-bind-try", f, f]
        b += ["--ro-bind", os.path.realpath("/etc/resolv.conf"), "/etc/resolv.conf"]
        # Only its chats are kept from turn to turn. The rest of agy's folder
        # (settings, programs, plug-ins) is new each time, so nothing the
        # agent changes there outlives the answer.
        b += ["--size", str(SCRATCH_BYTES), "--tmpfs", source]
        for kept in ("conversations", "brain"):
            b += ["--bind", str(_private(state / kept)), f"{source}/{kept}"]
        for f in SIGN_IN:
            b += ["--ro-bind-try", f"{source}/{f}", f"{source}/{f}"]
        b += ["--size", str(SCRATCH_BYTES), "--tmpfs", WORK]
        for name in OWN_FOLDERS:
            b += ["--ro-bind", str(room / name), f"{WORK}/{name}"]
        for name in ("ours", "skills", "net"):
            b += ["--ro-bind", str(_private(room / name)), f"{INSIDE}/{name}"]

        clock, saves, before = _Clock(), [], {}
        for i, folder in enumerate(reads + writes):
            write = i >= len(reads)
            if judge.read(folder, True):
                raise Refused(f"{folder} can't be in its closed box: {judge.read(folder, True)}")
            real = os.path.realpath(folder)
            if not write and not os.path.isdir(real):
                continue            # nothing there to read
            up, work, low = (_private(stage / f"{n}{i}") for n in ("up", "work", "low"))

            def refused(path, is_folder, write=write):
                return judge.read(path, is_folder) or (
                    write and not is_folder and judge.change(path))
            hidden = survey(folder, refused, clock, before if write else None) \
                if os.path.isdir(real) and not (write and asker) else []
            empty = not os.path.isdir(real) or (write and asker)
            if write and asker:
                made.copies(asker, folder, low, judge, clock, before)
            named = [rel for rel in named_in(sets, folder)
                     if judge.read(os.path.join(folder, rel))]
            if not write:       # its own view of where it writes holds only copies
                named += [rel for p in others for rel in inside(p, folder)]
                if asker:       # nor, by another way to it, what the person has there
                    named += [rel for w in writes for rel in inside(w, folder)]
                # What it may write there has a layer, and marks, of its own.
                named = [rel for rel in named
                         if not any(_under(os.path.join(folder, rel), w) for w in writes)]
            mask(up, hidden + [first_missing(str(low) if empty else real, rel)
                               for rel in named])
            for inner in (writes if not write else ()):
                if _under(inner, folder):
                    (up / os.path.relpath(inner, folder)).mkdir(parents=True, exist_ok=True)
            b += ["--overlay-src", str(low) if empty else real]
            if write:
                b += ["--overlay", str(up), str(work), folder]
                saves.append((folder, up))
            else:
                b += ["--overlay-src", str(up), "--ro-overlay", folder]
        b += ["--remount-ro", person, "--chdir", WORK, "--", "/usr/bin/python3", "-I",
              f"{INSIDE}/ours/agy_guard.py", "inner", f"{INSIDE}/ours/policy.json",
              f"{INSIDE}/net/s", f"{WORK}/.agents/hooks.json", "--", exe, "acp"]
        _write(room / "job.json", json.dumps({"argv": b, "net": str(room / "net"),
                                              "hosts": list(HOSTS)}))
        unit = f"{_unit_of(agent_id, asker)}.{tag}"
        argv = _unit_argv(unit, ASKED_MAX_S if asker else RUNTIME_MAX_S) + [
            "/usr/bin/python3", "-I", os.path.realpath(__file__), "run", str(room / "job.json")]
        return Box(unit, argv, room, stage, saves, judge, state / "brain",
                   made, held, chat, chat_id, grant, place, before)
    except BaseException:
        if held is not None:
            os.close(held)
        _remove(room)
        _remove(stage)
        raise


# --- the unit's first program: outside the box, beside it ----------------------------------

def _hello_names(d: bytes) -> str:
    """The host a TLS hello asks for, "" for none or not a hello."""
    try:
        i = 43
        i += 1 + d[i]
        i += 2 + struct.unpack(">H", d[i:i + 2])[0]
        i += 1 + d[i]
        end = i + 2 + struct.unpack(">H", d[i:i + 2])[0]
        i += 2
        while i < end:
            kind, n = struct.unpack(">HH", d[i:i + 4])
            if kind == 0:
                return d[i + 9:i + 4 + n].decode("ascii")
            i += 4 + n
    except (IndexError, struct.error, UnicodeDecodeError):
        pass
    return ""


def _pass_on(a, b) -> None:
    try:
        while True:
            got = a.recv(65536)
            if not got:
                break
            b.sendall(got)
    except OSError:
        pass
    for s in (a, b):
        try:
            s.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass


def relay_one(c, hosts, connect=socket.create_connection) -> None:
    """One connection out of the box: CONNECT to exactly a host of `hosts` on
    443, whose TLS hello then names that same host; anything else is closed."""
    try:
        c.settimeout(20)
        asked = b""
        while b"\r\n\r\n" not in asked:
            got = c.recv(4096)
            if not got or len(asked) > 8192:
                return
            asked += got
        line = asked.split(b"\r\n")[0].decode("latin-1").split(" ")
        host, _, port = (line[1] if len(line) > 1 else "").rpartition(":")
        if line[0] != "CONNECT" or port != "443" or host not in hosts:
            c.sendall(b"HTTP/1.1 403 Forbidden\r\n\r\n")
            return
        c.sendall(b"HTTP/1.1 200 OK\r\n\r\n")
        hello = b""
        while len(hello) < 5 or len(hello) < 5 + struct.unpack(">H", hello[3:5])[0]:
            got = c.recv(65536)
            if not got:
                return
            hello += got
        if hello[0] != 22 or _hello_names(hello) != host:
            return
        u = connect((host, 443), 10)
        for s in (c, u):
            s.settimeout(None)
        u.sendall(hello)
        threading.Thread(target=_pass_on, args=(u, c), daemon=True).start()
        _pass_on(c, u)
    except OSError:
        pass
    finally:
        c.close()


def run_job(path: str) -> int:
    """Serve the relay, start the box, and end it when it ends or when the
    daemon's end of stdin closes, whichever is first."""
    with open(path, encoding="utf-8") as f:
        job = json.load(f)
    os.chdir(job["net"])            # a short name: a socket's path has a limit
    s = socket.socket(socket.AF_UNIX)
    s.bind("s")
    s.listen(64)

    def serve():
        while True:
            threading.Thread(target=relay_one, args=(s.accept()[0], job["hosts"]),
                             daemon=True).start()
    threading.Thread(target=serve, daemon=True).start()
    box = subprocess.Popen(job["argv"], cwd="/")
    done = os.pidfd_open(box.pid)
    wait = select.poll()
    wait.register(0, 0)             # nothing is read: only "the other end is gone"
    wait.register(done, select.POLLIN)
    wait.poll()
    if box.poll() is None:
        box.send_signal(signal.SIGKILL)
        box.wait()
        return 95
    return box.returncode if 0 <= box.returncode < 256 else 1


if __name__ == "__main__":
    if sys.argv[1:2] == ["run"] and len(sys.argv) == 3:
        code = run_job(sys.argv[2])
        sys.stderr.flush()
        os._exit(code)
    sys.exit(2)
