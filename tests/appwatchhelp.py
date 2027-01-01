"""Made-up records, stand-in commands and a clock of their own for the watch
engine's tests. Nothing here reaches the desktop, the phone or the person's
sessions: every command the engine would run goes to `Run`."""
from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import time
import types
from pathlib import Path

import appsettings
import appwatch
from app2help import make, ready

SID = "11111111-1111-1111-1111-111111111111"
THREAD = "22222222-2222-2222-2222-222222222222"


class Clock:
    def __init__(self):
        self.t = time.time()

    def __call__(self):
        return self.t


class Run:
    """Stands in for subprocess.run. `clients` is what hyprctl lists,
    `picture` what grim writes, `text` what tesseract reads, `units` what
    systemctl shows; `missing` names commands that are not installed, `failing`
    ones that exit 1."""

    def __init__(self):
        self.calls, self.clients, self.units = [], [], {}
        self.picture, self.text = b"png-one", ""
        self.missing, self.failing = set(), set()

    def __call__(self, argv, **kw):
        argv = list(argv)
        self.calls.append((argv, kw.get("input")))
        name = argv[0]
        if name in self.missing:
            raise FileNotFoundError(name)
        text = bool(kw.get("text") or kw.get("encoding"))
        out = ""
        if name == "hyprctl":
            out = json.dumps(self.clients)
        elif name == "grim":
            out = self.picture
        elif name == "tesseract":
            out = self.text
        elif name == "systemctl":
            got = self.units.get(argv[-1], {"LoadState": "not-found", "ActiveState": "inactive",
                                            "Result": "success", "ExecMainStatus": "0",
                                            "InvocationID": ""})
            out = "".join(f"{k}={v}\n" for k, v in got.items())
        if text and isinstance(out, bytes):
            out = out.decode("utf-8", "replace")
        if not text and isinstance(out, str):
            out = out.encode()
        return subprocess.CompletedProcess(argv, 1 if name in self.failing else 0, out,
                                           "" if text else b"")

    def of(self, name):
        return [c for c in self.calls if c[0][0] == name]

    def sent(self, name):
        """What each message of `name` said."""
        if name == "notify-send":
            return [c[0][-1] for c in self.of(name)]
        return [c[1].decode() if isinstance(c[1], bytes) else c[1] for c in self.of(name)]


def setup(tmp_path, monkeypatch, **manifest):
    """An approved Watcher in a scratch world, and an engine on stand-ins."""
    w = make(tmp_path, monkeypatch)
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "codex"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "home" / ".config"))
    monkeypatch.delenv("HYPRLAND_INSTANCE_SIGNATURE", raising=False)
    ready(w, "watcher", **manifest)
    w.clock, w.run, w.lock, w.exits = Clock(), Run(), [False], []
    w.procs = []
    w.engine = engine(w)
    return w


def engine(w):
    """A new one over the same files: the daemon after a restart."""
    return appwatch.Engine(appwatch.World(
        run=w.run, now=w.clock, mono=w.clock, locked=lambda: w.lock[0],
        which=lambda name: None if name in w.run.missing else "/usr/bin/" + name,
        exit_status=lambda fd: w.exits[0] if w.exits else None))


def look(w, seconds=31):
    """Time passes, and the engine looks."""
    w.clock.t += seconds
    w.engine.poll()


def add(w, kind, which=None, by="=person", **more):
    args = {"kind": kind, **more}
    if which is not None:
        args["which"] = which
    ok, text = w.engine.add("watcher", args, by)
    assert ok, text
    return appsettings.items("watcher").items[-1]["id"]


def items():
    return {i["id"]: i for i in appsettings.items("watcher").items}


def status(item):
    return appwatch.status("watcher")["items"][item]


def cannot(item):
    return {c["key"] for c in status(item)["cannot"]}


def values(w, item, **new):
    from app2help import ask
    got = ask(w, "watcher", "set", item=item, rev=items()[item]["rev"], values=new)
    assert got["ok"], got


# --- processes ---------------------------------------------------------------------------

def sleeper(w):
    p = subprocess.Popen(["sleep", "60"])
    w.procs.append(p)
    return p


def end(p):
    p.kill()
    p.wait()


def cleanup(w):
    for p in w.procs:
        if p.poll() is None:
            end(p)


def start_of(pid):
    return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[19]


# --- Claude's records ----------------------------------------------------------------------

def claude_home():
    return Path(os.environ["CLAUDE_CONFIG_DIR"])


def transcript(sid=SID):
    f = claude_home() / "projects" / "p" / f"{sid}.jsonl"
    f.parent.mkdir(parents=True, exist_ok=True)
    return f


def record(*lines, sid=SID):
    with transcript(sid).open("a") as f:
        for one in lines:
            f.write(json.dumps(one) + "\n")


def here():
    """Where the made-up sessions work: every real record names its folder."""
    return os.path.join(os.environ["HOME"], "Projects")


def user(text="go on"):
    return {"type": "user", "cwd": here(), "message": {"content": text}}


def assistant(stop="end_turn"):
    return {"type": "assistant", "cwd": here(), "message": {"stop_reason": stop, "content": []}}


def turn_over():
    return {"type": "system", "subtype": "turn_duration"}


def api_error(error="rate_limit"):
    return {"type": "assistant", "cwd": here(), "isApiErrorMessage": True, "error": error,
            "message": {"stop_reason": "stop_sequence", "content": []}}


def registry(w, p, status="busy", waiting=None, sid=SID, **more):
    d = claude_home() / "sessions"
    d.mkdir(parents=True, exist_ok=True)
    r = {"pid": p.pid, "procStart": start_of(p.pid), "sessionId": sid, "entrypoint": "cli",
         "cwd": str(w.home / "Projects"), "status": status,
         "statusUpdatedAt": int(w.clock.t * 1000), **more}
    if waiting:
        r["waitingFor"] = waiting
    (d / f"{p.pid}.json").write_text(json.dumps(r))


def claude(w, title="Fix the build", status="busy"):
    """A terminal session at work: its process, record and transcript."""
    p = sleeper(w)
    registry(w, p, status)
    record({"type": "custom-title", "customTitle": title}, user())
    return p


# --- Codex's records -------------------------------------------------------------------------

def codex_home():
    return Path(os.environ["CODEX_HOME"])


def rollout():
    return codex_home() / "sessions" / f"rollout-{THREAD}.jsonl"


def event(kind, **more):
    with rollout().open("a") as f:
        f.write(json.dumps({"type": "event_msg", "payload": {"type": kind, **more}}) + "\n")


def codex(w, title="Fix the login page", first="please look at why nobody can sign in"):
    """`title`: the name it was given. Codex's own title is its first message."""
    rollout().parent.mkdir(parents=True, exist_ok=True)
    # A real one begins with this, and says where.
    rollout().write_text(json.dumps({"type": "session_meta", "payload": {"cwd": here()}}) + "\n")
    db = sqlite3.connect(codex_home() / "state_5.sqlite")
    db.execute("create table threads(id text, rollout_path text, title text, name text, "
               "cwd text, originator text, source text, updated_at_ms integer, archived integer, "
               "first_user_message text, created_at integer)")
    db.execute("insert into threads values(?,?,?,?,?,?,?,?,0,?,?)",
               (THREAD, str(rollout()), first, title, str(w.home), "codex-tui", "cli",
                int(w.clock.t * 1000), first, int(w.clock.t)))
    db.commit()
    db.close()
    event("task_started", turn_id="t1")
    event("user_message", message=first)


def codex_lock():
    """The writer's lock, held by this process until closed."""
    import fcntl
    d = codex_home() / "thread-writer-locks"
    d.mkdir(parents=True, exist_ok=True)
    f = open(d / f"{THREAD}.lock", "w")
    fcntl.flock(f, fcntl.LOCK_EX)
    return f


def window(title="shell", address="0xabc", stable="1800000a", cls="foot", pid=None):
    return {"address": address, "stableId": stable, "title": title, "class": cls,
            "pid": pid or os.getpid()}


__all__ = [n for n in dir() if not n.startswith("_")]
_ = types
