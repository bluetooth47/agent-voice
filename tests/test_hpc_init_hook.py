"""HPC, the hook's half of the init race: an application agent's tool is
denied until the daemon says its turn's init was checked and passed.

What has to hold (the brief, HPB item 7):

- a tool call (Skill included, the free ones too) from an application
  agent before its turn's init is checked is denied, with one audit line
  carrying a fixed code and a fixed reason;
- once the init passed it is judged exactly as before; once the mark is
  cleared (the turn's result, a let-go) it is denied again;
- a mark for another process, a stale one (the pid came round again), and
  a mark that cannot be read -- no socket, a reply that is not exactly yes,
  a token that is not one, no token anywhere, a check that raises -- each
  deny, with a code that says which (before-init: asked, and not yet;
  init-unasked: nobody believable could be asked);
- nothing the agent can do makes a mark: the socket takes no request but
  a question, and only the process that launched the CLI is believed --
  pinned by a pidfd, so a listener that has gone is not, even at its pid --
  so a squatter at the path, or any other ancestor of the hook, denies
  rather than allows;
- the socket is served again after anything is planted at its path,
  never following or removing what was planted; it is bound without
  touching the daemon's umask; one stalled asker holds up nobody else;
- a legitimate first call close behind the init waits for the mark and
  passes;
- voice agents and the main agent are untouched: never asked about.

The daemon's side is a real InitMarks on the real socket path (conftest's
scratch runtime folder). Most tests here run the hook in this process,
which is then both the launched CLI and the daemon that launched it (the
`here` fixture says so to the hook: everything after that -- the socket,
the kernel's peer credentials and pidfd, the daemon's answer -- is real).
Where the hook finds its CLI and that CLI's launcher is tested with real
processes (section 7), as is the whole of it in test_hpc_init_adapter.
"""
from __future__ import annotations

import io
import json
import os
import secrets
import socket
import subprocess
import sys
import threading
import time
import types
from pathlib import Path

import pytest

import adapters.claude_code as cc
import audit
import permission_hook as hook
from test_permission_hook_app_gate import (  # noqa: F401 -- fixtures
    NOTES_LIST, _later_layers_aside, app, argv, theo, world)

ROOT = Path(__file__).resolve().parent.parent
#: Captured before any fixture replaces it.
_POPEN = subprocess.Popen

TOOLS = (("Read", {"file_path": "/etc/hostname"}), ("TodoWrite", {}),
         ("Skill", {"skill": "agentvoice:file-agent"}), ("Bash", {"command": "id"}),
         ("Write", {"file_path": "/tmp/x", "content": ""}), (NOTES_LIST, {"scope": "mine"}))


@pytest.fixture
def marks(monkeypatch, real_init_check):
    """A fresh daemon side on the hook's own socket path, not yet serving;
    the hook's own init check (conftest stands in for it elsewhere), its
    wait cut short so a denial takes 0.3 s, not 2."""
    m = cc.InitMarks()
    path = hook.init_socket()
    monkeypatch.setattr(cc, "INIT_MARKS", m)
    monkeypatch.setattr(hook, "INIT_WAIT_S", 0.3)
    monkeypatch.delenv(hook.INIT_ENV, raising=False)
    monkeypatch.delenv(hook.INIT_SOCK_ENV, raising=False)
    yield m
    m.close()
    try:
        path.unlink()
    except OSError:
        pass


_REAL_PARENT = hook._parent


@pytest.fixture
def here(monkeypatch, marks):
    """The hook in this process, as if this process were both the CLI
    (its launch token, if any, in os.environ) and the daemon that launched
    it: the listener it believes is this process."""
    def launch():
        token = os.environ.get(hook.INIT_ENV)
        if token is None:
            return None
        return token, os.environ.get(hook.INIT_SOCK_ENV, ""), os.getpid(), os.getpid()
    monkeypatch.setattr(hook, "_launch", launch)
    monkeypatch.setattr(hook, "_parent",
                        lambda pid: os.getpid() if pid == os.getpid() else _REAL_PARENT(pid))
    return marks


def launched(m, monkeypatch, pid=None) -> str:
    """This process registered as a launch (as _spawn registers the CLI),
    its token in the environment the hook reads. Returns the token."""
    token = secrets.token_hex(16)
    assert m.add(token, types.SimpleNamespace(pid=pid or os.getpid()))
    monkeypatch.setenv(hook.INIT_ENV, token)
    return token


def audit_lines() -> list[dict]:
    try:
        text = audit.log_path().read_text()
    except FileNotFoundError:
        return []
    return [json.loads(x) for x in text.splitlines() if x.strip()]


def run_main(monkeypatch, capsys, tool, args) -> dict:
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(
        {"tool_name": tool, "tool_input": args})))
    assert hook.main() == 0
    return json.loads(capsys.readouterr().out)["hookSpecificOutput"]


def serve(path: Path, reply: bytes):
    """A listener in this process at `path` answering `reply` to anything
    (under `here`, this process is the launcher, so the hook believes it).
    Returns a function that stops it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        path.unlink()
    except FileNotFoundError:
        pass
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    sock.bind(str(path))
    sock.listen(8)
    stop = threading.Event()

    def loop():
        sock.settimeout(0.1)
        while not stop.is_set():
            try:
                conn, _ = sock.accept()
            except OSError:
                continue
            try:
                conn.settimeout(0.5)
                try:
                    conn.recv(64)
                except OSError:
                    pass
                conn.sendall(reply)
            except OSError:
                pass
            finally:
                conn.close()
    t = threading.Thread(target=loop, daemon=True)
    t.start()

    def close():
        stop.set()
        t.join(2)
        sock.close()
    return close


# --- 1. before the init: denied, and audited -------------------------------------------

def test_every_tool_before_the_init_is_checked_is_denied(world, monkeypatch, here, marks):
    """Mutation: in decide(), `why, code = _init_verdict()` made
    `why, code = "", ""`, and Read, TodoWrite and Skill are allowed."""
    app(world, monkeypatch, caller="=person", level="trusted")
    launched(marks, monkeypatch)
    for tool, args in TOOLS:
        assert hook.decide(tool, args) == ("deny", hook.BEFORE_INIT), tool


def test_a_denial_before_the_init_writes_one_audit_line_with_its_code(
        world, monkeypatch, capsys, here, marks):
    """Mutation: in _record_decision, `code = _CODE if ...` made
    `code = ""`, and the line carries no code."""
    app(world, monkeypatch, caller="=person", level="trusted")
    launched(marks, monkeypatch)
    before = len(audit_lines())
    out = run_main(monkeypatch, capsys, "Read", {"file_path": "/etc/hostname"})
    assert out["permissionDecision"] == "deny"
    assert out["permissionDecisionReason"] == "agentvoice: " + hook.BEFORE_INIT
    new = audit_lines()[before:]
    assert len(new) == 1, new
    [line] = new
    assert (line["kind"], line["decision"], line["how"], line["tool"]) == \
        ("permission", "deny", "refused", "Read")
    assert line["reason"] == hook.INIT_CODE == "before-init"
    assert {hook.INIT_CODE, hook.UNASKED_CODE} <= audit.APP_REFUSALS
    assert line["from"] == "file-agent" and line["caller"] == "you"


def test_the_reason_is_fixed_and_names_nothing(world, monkeypatch, here, marks):
    app(world, monkeypatch, caller="theo")
    launched(marks, monkeypatch)
    _, reason = hook.decide("Read", {"file_path": "/etc/hostname"})
    assert reason == hook.BEFORE_INIT
    assert "/etc" not in reason and "theo" not in reason


# --- 2 and 3. after the init: as before; cleared: denied again ------------------------------

def test_after_the_init_passes_every_call_is_judged_as_before(world, monkeypatch, here, marks):
    """Mutation: in _ask_once, `"yes" if reply == INIT_YES` made
    `"no" if reply == INIT_YES`, and every call here is denied."""
    app(world, monkeypatch, caller="=person", level="trusted")
    token = launched(marks, monkeypatch)
    marks.set(token, True)
    calls = TOOLS + (("Read", {"file_path": str(world.home / "Documents" / "a")}),)
    marked = [hook.decide(t, a) for t, a in calls]
    monkeypatch.setattr(hook, "_init_verdict", lambda: ("", ""))     # no init check at all
    before = [hook.decide(t, a) for t, a in calls]
    assert marked == before
    assert hook.BEFORE_INIT not in {r for _, r in marked}
    assert any(d == "allow" for d, _ in marked)


def test_cleared_again_it_is_denied_again(world, monkeypatch, here, marks):
    """The mark cleared (the adapter does it at the turn's result and at
    every let-go: test_hpc_init_adapter) denies the very next call."""
    app(world, monkeypatch, caller="=person", level="trusted")
    token = launched(marks, monkeypatch)
    read = ("Read", {"file_path": str(world.home / "Documents" / "a")})
    marks.set(token, True)
    assert hook.decide(*read)[0] == "allow"
    marks.set(token, False)
    assert hook.decide(*read) == ("deny", hook.BEFORE_INIT)
    marks.set(token, True)
    assert hook.decide(*read)[0] == "allow"
    marks.drop(token)
    assert hook.decide(*read) == ("deny", hook.BEFORE_INIT)


def test_a_call_close_behind_the_init_waits_for_it_and_passes(world, monkeypatch, here, marks):
    """The first call can come before the daemon has read the init line:
    it waits (polled, up to INIT_WAIT_S, 2 s as shipped) and passes once
    the mark is set. Mutation: in _init_verdict, the `while True:` loop
    made to ask once (`if left <= 0` -> `if True`), and this is denied."""
    monkeypatch.setattr(hook, "INIT_WAIT_S", 2.0)
    assert hook.INIT_WAIT_S == 2.0
    app(world, monkeypatch, caller="=person", level="trusted")
    token = launched(marks, monkeypatch)
    timer = threading.Timer(0.4, marks.set, args=(token, True))
    timer.start()
    t0 = time.monotonic()
    try:
        got = hook.decide("Read", {"file_path": str(world.home / "Documents" / "a")})
    finally:
        timer.cancel()
    waited = time.monotonic() - t0
    assert got[0] == "allow", got
    assert 0.35 < waited < 2.0, waited


def test_the_wait_is_bounded(world, monkeypatch, here, marks):
    monkeypatch.setattr(hook, "INIT_WAIT_S", 0.5)
    app(world, monkeypatch, caller="=person", level="trusted")
    launched(marks, monkeypatch)
    t0 = time.monotonic()
    assert hook.decide("TodoWrite", {})[0] == "deny"
    assert time.monotonic() - t0 < 1.5


def test_the_shipped_wait_is_two_seconds_polled():
    """Read from the source, since the fixtures here shorten it."""
    src = (ROOT / "daemon" / "permission_hook.py").read_text()
    assert "\nINIT_WAIT_S = 2.0\n" in src and hook.INIT_POLL_S <= 0.1


# --- 4. another process, a stale mark, an unreadable mark ------------------------------------

@pytest.fixture
def other(tmp_path):
    """A live process that is not this one's ancestor."""
    p = _POPEN([sys.executable, "-c", "import sys; sys.stdin.read()"],
               stdin=subprocess.PIPE)
    yield p
    p.stdin.close()
    p.wait(5)


def test_a_mark_for_another_process_denies(world, monkeypatch, here, marks, other):
    """Its launch marked, but this process does not descend from it (nor
    from any launch, so it is not even read: InitMarks._admit)."""
    app(world, monkeypatch, caller="=person", level="trusted")
    token = launched(marks, monkeypatch, pid=other.pid)
    marks.set(token, True)
    assert hook.decide("Read", {"file_path": "/etc/hostname"}) == ("deny", hook.BEFORE_INIT)


def test_another_launchs_mark_never_covers_this_one(world, monkeypatch, here, marks, other):
    """This process is a launch (so it is let ask), and names another
    launch's marked token. Mutation: in InitMarks.answer, the ancestor walk
    replaced by `return True` once the launch is marked, and this is
    allowed."""
    app(world, monkeypatch, caller="=person", level="trusted")
    theirs = secrets.token_hex(16)
    assert marks.add(theirs, types.SimpleNamespace(pid=other.pid))
    marks.set(theirs, True)
    mine = launched(marks, monkeypatch)
    assert not marks.marked(mine)
    assert hook.decide("Read", {"file_path": "/etc/hostname"}) == ("deny", hook.BEFORE_INIT)
    # Their token in this process's environment does not help either.
    monkeypatch.setenv(hook.INIT_ENV, theirs)
    assert hook.decide("Read", {"file_path": "/etc/hostname"}) == ("deny", hook.BEFORE_INIT)


def test_a_stale_mark_from_a_process_that_has_gone_denies(world, monkeypatch, here, marks):
    """The launch's pid is this process's, but its start time is another's:
    the process the mark was for has gone and the pid came round again.
    Mutation: the start time compared nowhere (in InitMarks.answer,
    `if began != start: return False` removed, and in InitMarks._launch_of,
    `if found[1] == began else None` dropped), and this is allowed."""
    app(world, monkeypatch, caller="=person", level="trusted")
    token = launched(marks, monkeypatch)
    marks.set(token, True)
    with marks.lock:
        marks.launches[token][1] -= 1
    assert hook.decide("Read", {"file_path": "/etc/hostname"}) == ("deny", hook.BEFORE_INIT)


def test_a_mark_for_a_process_that_ended_is_gone(world, monkeypatch, marks):
    """A launch whose process ended: a fresh one at the same pid is a new
    start time, and the old registration cannot be added for a pid that
    is no longer there."""
    p = _POPEN([sys.executable, "-c", "pass"])
    p.wait(5)
    assert not marks.add(secrets.token_hex(16), p), "a gone process registered"


def test_no_socket_denies(world, monkeypatch, here, marks):
    app(world, monkeypatch, caller="=person", level="trusted")
    monkeypatch.setenv(hook.INIT_ENV, secrets.token_hex(16))
    assert not hook.init_socket().exists()
    assert hook.decide("Read", {"file_path": "/etc/hostname"}) == ("deny", hook.BEFORE_INIT)
    assert hook._init_verdict() == (hook.BEFORE_INIT, hook.UNASKED_CODE)


def test_asked_and_told_no_is_before_init_and_unasked_is_its_own_code(
        world, monkeypatch, capsys, here, marks):
    """The two denials are told apart in the log (round 1, S5): the daemon
    said no (its init not checked yet), or nobody it believes could be
    asked (here: a launch that names a socket nobody serves). Mutation: in
    _init_verdict, `INIT_CODE if said == "no" else UNASKED_CODE` made
    `INIT_CODE`, and the second line says before-init."""
    app(world, monkeypatch, caller="=person", level="trusted")
    launched(marks, monkeypatch)
    out = run_main(monkeypatch, capsys, "Read", {"file_path": "/etc/hostname"})
    assert out["permissionDecision"] == "deny"
    monkeypatch.setenv(hook.INIT_SOCK_ENV, str(hook.init_socket()) + ".nobody")
    out = run_main(monkeypatch, capsys, "Read", {"file_path": "/etc/hostname"})
    assert out["permissionDecisionReason"] == "agentvoice: " + hook.BEFORE_INIT
    assert [x["reason"] for x in audit_lines()[-2:]] == ["before-init", "init-unasked"]
    assert hook.INIT_CODE != "no-init" and hook.UNASKED_CODE != hook.INIT_CODE


@pytest.mark.parametrize("reply", [b"", b"yes", b"YES\n", b"yes\nyes\n", b" yes\n",
                                   b"yes please\n", b"\x00yes\n", b"ok\n"])
def test_a_reply_that_is_not_exactly_yes_denies(world, monkeypatch, here, marks, reply):
    """Mutation: in _ask_once, `reply == INIT_YES` made
    `reply.startswith(b"yes")`, and the longer replies are allowed."""
    app(world, monkeypatch, caller="=person", level="trusted")
    monkeypatch.setenv(hook.INIT_ENV, secrets.token_hex(16))
    close = serve(hook.init_socket(), reply)
    try:
        assert hook.decide("Read", {"file_path": "/etc/hostname"}) == \
            ("deny", hook.BEFORE_INIT), reply
    finally:
        close()


def test_the_same_listener_saying_exactly_yes_is_believed(world, monkeypatch, here, marks):
    """The control for the two tests around it: this process's own listener
    is believed when it says exactly yes."""
    app(world, monkeypatch, caller="=person", level="trusted")
    monkeypatch.setenv(hook.INIT_ENV, secrets.token_hex(16))
    close = serve(hook.init_socket(), hook.INIT_YES)
    try:
        assert hook.decide("Read", {"file_path": "/etc/hostname"})[0] == "allow"
    finally:
        close()


@pytest.mark.parametrize("token", ["", "x", "A" * 32, "a" * 31, "a" * 33, "a" * 32 + "\n",
                                   "g" * 32, " " + "a" * 31])
def test_a_token_that_is_not_one_denies_without_asking(world, monkeypatch, here, marks, token):
    """Even a listener that says yes to anything is not asked. Mutation: in
    _init_verdict, `if not _FP_WORD.fullmatch(token): return ...` removed,
    and these are allowed."""
    app(world, monkeypatch, caller="=person", level="trusted")
    monkeypatch.setenv(hook.INIT_ENV, token)
    close = serve(hook.init_socket(), hook.INIT_YES)
    try:
        assert hook.decide("Read", {"file_path": "/etc/hostname"}) == ("deny", hook.BEFORE_INIT)
    finally:
        close()


def test_a_check_that_raises_denies(world, monkeypatch, here, marks):
    app(world, monkeypatch, caller="=person", level="trusted")
    launched(marks, monkeypatch)

    def boom():
        raise RuntimeError("broken")
    monkeypatch.setattr(hook, "_launch", boom)
    assert hook.decide("Read", {"file_path": "/etc/hostname"}) == ("deny", hook.BEFORE_INIT)


def test_a_socket_path_that_cannot_be_read_denies(world, monkeypatch, here, marks):
    app(world, monkeypatch, caller="=person", level="trusted")
    monkeypatch.setenv(hook.INIT_ENV, secrets.token_hex(16))
    monkeypatch.setattr(hook, "init_socket", lambda: 1 / 0)
    assert hook.decide("Read", {"file_path": "/etc/hostname"}) == ("deny", hook.BEFORE_INIT)


# --- 5. the agent cannot make the mark ----------------------------------------------------------

def _ask_raw(line: bytes) -> bytes:
    conn = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    conn.settimeout(2)
    conn.connect(str(hook.init_socket()))
    try:
        try:
            conn.sendall(line)
        except (BrokenPipeError, ConnectionResetError):
            return b""                  # closed unread
        out = b""
        while True:
            try:
                chunk = conn.recv(64)
            except ConnectionResetError:
                return out              # closed unread
            if not chunk:
                return out
            out += chunk
    finally:
        conn.close()


def test_the_socket_takes_a_question_and_nothing_else(world, monkeypatch, here, marks):
    """What a shell could send the daemon -- as this very process, the
    launch itself, the best place an agent could stand: every request that
    is not a bare token is answered no and marks nothing. Mutation: in
    InitMarks._one, a line `<token> yes` made to mark the launch, and this
    fails."""
    app(world, monkeypatch, caller="=person", level="trusted")
    token = launched(marks, monkeypatch)
    for line in (f"set {token} yes\n", f"{token} yes\n", f"{token}\nyes\n", f"{token} 1\n",
                 json.dumps({"op": "mark", "token": token}) + "\n", "yes\n", token,
                 f"{token}\r\n", f"mark {token}\n"):
        assert _ask_raw(line.encode()) == hook.INIT_NO, line
        assert not marks.marked(token), line
    # And asked plainly, unmarked, it is still no.
    assert _ask_raw(f"{token}\n".encode()) == hook.INIT_NO
    assert hook.decide("Read", {"file_path": "/etc/hostname"}) == ("deny", hook.BEFORE_INIT)
    # The daemon's own answer for a marked launch is the control.
    marks.set(token, True)
    assert _ask_raw(f"{token}\n".encode()) == hook.INIT_YES


SQUATTER = r"""
import os, socket, sys
path = sys.argv[1]
try:
    os.unlink(path)
except FileNotFoundError:
    pass
s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
s.bind(path)
s.listen(8)
print("ready", flush=True)
while True:
    c, _ = s.accept()
    try:
        c.settimeout(0.5)
        try:
            c.recv(64)
        except OSError:
            pass
        c.sendall(b"yes\n")
    finally:
        c.close()
"""


def test_a_squatter_at_the_path_saying_yes_is_not_believed(world, monkeypatch, here, marks):
    """An agent with a shell can bind its own socket at the path (its
    process runs as the same account). It is not the CLI's launcher, so
    its yes is not believed: every tool is denied. Mutation: in _ask_once,
    `_pidfd_pid(pidfd) != launcher` made `_pidfd_pid(pidfd) < 0` in both
    checks (before the question and after the answer), and this is
    allowed."""
    app(world, monkeypatch, caller="=person", level="trusted")
    launched(marks, monkeypatch)            # the daemon serves the path first
    path = hook.init_socket()
    p = _POPEN([sys.executable, "-c", SQUATTER, str(path)], stdout=subprocess.PIPE, text=True)
    try:
        assert p.stdout.readline().strip() == "ready"
        assert hook.decide("Read", {"file_path": "/etc/hostname"}) == ("deny", hook.BEFORE_INIT)
    finally:
        p.kill()
        p.wait(5)


def test_a_file_where_the_socket_was_makes_no_mark(world, monkeypatch, here, marks):
    """What the agent's file tools could do there: replace the socket with a
    file saying yes, or plant one beside it. Nothing reads a file as a mark."""
    app(world, monkeypatch, caller="=person", level="trusted")
    launched(marks, monkeypatch)
    path = hook.init_socket()
    path.unlink()
    path.write_text("yes\n")
    (path.parent / "marks").write_text(os.environ[hook.INIT_ENV] + " yes\n")
    assert hook.decide("Read", {"file_path": "/etc/hostname"}) == ("deny", hook.BEFORE_INIT)


def test_a_replaced_socket_is_served_again_at_the_next_launch(world, monkeypatch, here, marks):
    """What deleting or replacing the socket costs: every hook denies (the
    test above) until the daemon's next launch, which serves it again --
    beside what was planted, which it leaves as it is, and hands the new
    place to that launch. Mutation: in InitMarks.start, `if
    self._serving(self.where): return True` made `if True: return True`,
    and the hook stays denied."""
    app(world, monkeypatch, caller="=person", level="trusted")
    token = launched(marks, monkeypatch)
    marks.set(token, True)
    path = hook.init_socket()
    path.unlink()
    path.write_text("yes\n")
    assert hook.decide("Read", {"file_path": "/etc/hostname"}) == ("deny", hook.BEFORE_INIT)
    launched(marks, monkeypatch)                # another launch: served again
    monkeypatch.setenv(hook.INIT_ENV, token)
    monkeypatch.setenv(hook.INIT_SOCK_ENV, marks.where)
    assert marks.where != str(path) and Path(marks.where).parent == path.parent
    assert Path(marks.where).is_socket() and path.read_text() == "yes\n"
    assert hook.decide("Read", {"file_path": "/etc/hostname"})[0] == "allow"


def test_the_mark_is_kept_in_memory_never_in_a_file():
    """The daemon's side writes no mark anywhere: InitMarks has no path but
    its socket, and the hook reads none."""
    import ast
    src = (ROOT / "daemon" / "adapters" / "claude_code.py").read_text()
    tree = ast.parse(src)
    [cls] = [n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "InitMarks"]
    calls = {getattr(n.func, "attr", getattr(n.func, "id", "")) for n in ast.walk(cls)
             if isinstance(n, ast.Call)}
    assert not calls & {"write_text", "write_bytes", "write", "replace", "rename"}, calls
    # The one open is of its folder, to check and fchmod it: O_DIRECTORY.
    opens = [n for n in ast.walk(cls) if isinstance(n, ast.Call)
             and getattr(n.func, "attr", getattr(n.func, "id", "")) == "open"]
    assert all(isinstance(n.func, ast.Attribute) and "O_DIRECTORY" in ast.unparse(n)
               for n in opens), [ast.unparse(n) for n in opens]


# --- 6. voice agents and the main agent: untouched ---------------------------------------------

@pytest.fixture
def no_question(monkeypatch):
    asked = []

    def ask(token, *rest):
        asked.append(token)
        return "no"
    monkeypatch.setattr(hook, "_ask_once", ask)
    return asked


@pytest.mark.parametrize("who", [(), ("claude",), ("claude", "theo")],
                         ids=["main-bare", "main", "voice"])
def test_voice_agents_and_main_are_never_asked(world, monkeypatch, marks, no_question, who):
    """Even with a launch token in their environment (the adapter never puts
    one there: test_hpc_init_adapter), a voice agent's or the main agent's
    call is decided exactly as without it. Mutation: in decide(),
    `if gate is not None and not gate.refusal:` above the init check made
    `if gate is None or not gate.refusal:`, and these are denied."""
    theo(world, level="trusted")
    argv(monkeypatch, *who)
    calls = (("Read", {"file_path": "/etc/hostname"}), ("TodoWrite", {}))
    plain = [hook.decide(t, a) for t, a in calls]
    monkeypatch.setenv(hook.INIT_ENV, secrets.token_hex(16))
    assert [hook.decide(t, a) for t, a in calls] == plain
    assert no_question == []
    assert hook.BEFORE_INIT not in {r for _, r in plain}


def test_an_app_agent_with_no_token_anywhere_is_denied(
        world, monkeypatch, capsys, marks, no_question):
    """The adapter's _spawn gives every application agent it starts a token,
    so a hook that finds none -- in its own environment or any ancestor's
    as it was started -- is something gone wrong, and denies (round 1,
    B2): the same reason, its own code, and nobody asked. Mutation: in
    _init_verdict, `if found is None: return BEFORE_INIT, UNASKED_CODE`
    made `return "", ""`, and this is allowed."""
    app(world, monkeypatch, caller="=person", level="trusted")
    assert hook._launch_token() is None
    assert hook.decide("Read", {"file_path": "/etc/hostname"}) == ("deny", hook.BEFORE_INIT)
    out = run_main(monkeypatch, capsys, "Read", {"file_path": "/etc/hostname"})
    assert out["permissionDecisionReason"] == "agentvoice: " + hook.BEFORE_INIT
    assert audit_lines()[-1]["reason"] == hook.UNASKED_CODE == "init-unasked"
    assert no_question == []


def test_a_closed_gate_still_denies_with_its_own_reason(world, monkeypatch, marks, no_question):
    """The caller and approval checks come first; the init question is not
    put for a process those already refuse."""
    app(world, monkeypatch, caller="nobody-here")
    monkeypatch.setenv(hook.INIT_ENV, secrets.token_hex(16))
    decision, reason = hook.decide("Read", {"file_path": "/etc/hostname"})
    assert decision == "deny" and reason != hook.BEFORE_INIT
    assert no_question == []


# --- the audit sentence --------------------------------------------------------------------------

@pytest.mark.parametrize("decision", ["allow", "deny"])
def test_the_audit_lock_is_given_up_after_half_a_second(monkeypatch, decision):
    """_record_decision's docstring: the hook's line, an allow's or a
    denial's, gives up on the audit lock after half a second (the hook's
    own bound, which audit._refusal_wait keeps for a refusal). Mutation:
    `wait_s=0.5` changed in _record_decision."""
    waits = []
    monkeypatch.setattr(audit, "_append", lambda data, wait_s: waits.append(wait_s) or "")
    hook._record_decision("Read", decision, "refused" if decision == "deny" else "level")
    assert waits == [0.5]
    assert audit._refusal_wait(0.5) == 0.5 < audit.REFUSAL_WAIT_MAX_S
    assert "given up after half a second" in " ".join(hook._record_decision.__doc__.split())



# --- 7. who is believed, with real processes (round 1, S1) ------------------------------------------

#: The hook's question as a hook process asks it: "allow", or the code of
#: its denial.
HOOK = f"""
import sys
sys.path.insert(0, {str(ROOT / "daemon")!r})
import permission_hook as h
h.INIT_WAIT_S = 0.3
print(h._init_verdict()[1] or "allow")
"""
#: A process that starts the next one down (argv: the JSON of [changes to
#: its environment, the command]) and prints what that one printed.
STARTS = r"""
import json, os, subprocess, sys
change, cmd = json.loads(sys.argv[1])
env = dict(os.environ)
for k, v in change.items():
    if v is None:
        env.pop(k, None)
    else:
        env[k] = v
r = subprocess.run(cmd, env=env, capture_output=True, text=True)
print((r.stdout.strip() or "error " + r.stderr.strip()[-300:]).replace("\n", " "), flush=True)
"""


def _starts(change: dict, cmd: list) -> list:
    return [sys.executable, "-B", "-c", STARTS, json.dumps([change, cmd])]


def verdict(token: str, sock: str, above: int = 0, inner: dict | None = None) -> str:
    """This process, then `above` plain processes, then the CLI (started
    with the launch's token and socket in its environment), then -- when
    `inner` -- one more process the CLI starts with those changes to the
    environment (a nested CLI), then the hook. The hook's answer."""
    launch = {hook.INIT_ENV: token, hook.INIT_SOCK_ENV: sock}
    cmd = [sys.executable, "-B", "-c", HOOK]
    if inner is not None:
        cmd = _starts(inner, cmd)
    cmd = _starts({}, cmd)                                  # the CLI
    env = {k: v for k, v in os.environ.items() if k not in launch}
    if above:
        cmd = _starts(launch, cmd)
        for _ in range(above - 1):
            cmd = _starts({}, cmd)
    else:
        env.update(launch)
    p = _POPEN(cmd, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    out, err = p.communicate(timeout=30)
    return out.strip() or "error " + err.strip()[-300:]


@pytest.fixture
def listening(marks):
    """A listener in this process saying yes to anything, at a place of its
    own; its path."""
    path = hook.init_socket().parent / "yes.sock"
    close = serve(path, hook.INIT_YES)
    yield str(path)
    close()


def test_the_process_that_launched_the_cli_is_believed(listening):
    """The control for the two below: this process launched the CLI, so its
    yes counts. Mutation: in _launch, the walk stopping at the first
    process with a token (`return token, sock, p, _parent(p)` at the top
    of the run), so the hook takes itself for the CLI, and this is
    denied."""
    assert verdict(secrets.token_hex(16), listening) == "allow"


@pytest.mark.parametrize("above", [1, 2])
def test_an_ancestor_that_did_not_launch_the_cli_is_not_believed(listening, above):
    """Round 1, S1b: the listener must be the CLI's parent, the daemon --
    not any process of this account above it (the systemd user manager,
    a terminal, a test runner). Here this process is the CLI's grandparent
    or further. Mutation: in _ask_once, `or _pidfd_pid(pidfd) != launcher`
    made `or _pidfd_pid(pidfd) < 0` (any live process at the other end),
    and this is allowed."""
    assert verdict(secrets.token_hex(16), listening, above=above) == "init-unasked"


def test_a_nested_cli_runs_under_the_outer_launchs_token(listening):
    """A CLI that a marked agent's shell starts carries the outer launch's
    token: its hook asks the outer launch's launcher (and is allowed
    exactly while that launch is marked). One started with a token of its
    own is not a launch of anybody's: its launcher (the outer CLI) is not
    listening, so it is denied."""
    token = secrets.token_hex(16)
    assert verdict(token, listening, inner={}) == "allow"
    assert verdict(token, listening, inner={hook.INIT_ENV: secrets.token_hex(16)}) == \
        "init-unasked"


GONE = r"""
import os, socket, sys
s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
s.bind(sys.argv[1])
s.listen(8)
child = os.fork()
if child == 0:                  # keeps the listening socket after its maker exits
    os.setsid()
    sys.stdout.close()
    while True:
        c, _ = s.accept()
        try:
            c.settimeout(0.5)
            c.recv(64)
            c.sendall(b"yes\n")
        except OSError:
            pass
        finally:
            c.close()
print(child, flush=True)
"""


def test_a_listener_that_has_gone_is_not_believed_at_its_old_pid(world, monkeypatch, marks):
    """Round 1, S1a: the kernel's peer credentials name the process that
    called listen(), even after it exited and its pid is free to come round
    -- as the CLI's launcher, say. The hook pins the listener with a pidfd
    (SO_PEERPIDFD), which no later process at that pid matches. Here the
    launcher is taken to be the pid of the listener's maker, which has
    gone (the namespace test that makes the pid come round for real is in
    the scratch suite: adv-hpc/test_adv_pidreuse.py). Mutation: in
    _ask_once, the pidfd test made `_pid != launcher` (the peer
    credentials' pid), and this is allowed."""
    app(world, monkeypatch, caller="=person", level="trusted")
    path = hook.init_socket().parent / "gone.sock"
    path.parent.mkdir(parents=True, exist_ok=True)
    maker = _POPEN([sys.executable, "-B", "-c", GONE, str(path)], stdout=subprocess.PIPE,
                   text=True)
    holder = int(maker.stdout.readline())
    maker.wait(5)                                   # gone, and reaped
    try:
        token = secrets.token_hex(16)
        monkeypatch.setattr(hook, "_launch",
                            lambda: (token, str(path), os.getpid(), maker.pid))
        monkeypatch.setattr(hook, "_parent", lambda pid: maker.pid)
        assert hook._init_verdict() == (hook.BEFORE_INIT, hook.UNASKED_CODE)
        assert hook.decide("Read", {"file_path": "/etc/hostname"}) == ("deny", hook.BEFORE_INIT)
    finally:
        try:
            os.kill(holder, 9)              # by its pid: the one this test started
        except ProcessLookupError:
            pass


# --- 8. the socket: its place, its mode, its readers (round 1, S2-S4) ---------------------------------

def test_a_folder_planted_at_the_socket_is_served_beside_and_left_alone(tmp_path):
    """S2: a folder (with something in it) where the socket goes: never
    followed or removed; the socket is served at a fresh name beside it,
    at the next launch and after a restart alike. Mutations: in
    InitMarks._bind, the `if not S_ISSOCK: return None` made to remove it
    (`shutil.rmtree(path)`), and the planted file is gone; in
    InitMarks._places, the fresh name beside it dropped, and it is served
    in another folder."""
    path = tmp_path / "app-init" / "init.sock"
    m = cc.InitMarks(path=path)
    try:
        assert m.start() and m.where == str(path)
        path.unlink()
        path.mkdir()
        (path / "x").write_text("theirs")
        assert m.add("e" * 32, types.SimpleNamespace(pid=os.getpid()))
        assert m.where != str(path) and Path(m.where).is_socket()
        assert Path(m.where).parent == path.parent
        assert (path / "x").read_text() == "theirs"
    finally:
        m.close()
    again = cc.InitMarks(path=path)                 # the daemon restarted
    try:
        assert again.start() and Path(again.where).is_socket()
        assert (path / "x").read_text() == "theirs"
    finally:
        again.close()


def test_a_link_planted_for_the_folder_is_not_followed(tmp_path):
    """The socket's folder replaced by a link to somewhere else: nothing is
    bound or changed there; a fresh folder beside it is used. Mutation: in
    InitMarks._own_folder, `os.O_NOFOLLOW` dropped, and the socket is bound
    in the link's target and the target made 0700."""
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir(mode=0o755)
    (tmp_path / "app-init").symlink_to(elsewhere)
    m = cc.InitMarks(path=tmp_path / "app-init" / "init.sock")
    try:
        assert m.start()
        assert Path(m.where).parent.name.startswith("app-init.")
        assert list(elsewhere.iterdir()) == [] and elsewhere.stat().st_mode & 0o777 == 0o755
    finally:
        m.close()


def test_it_is_bound_without_the_umask_in_a_folder_only_this_account_reads(tmp_path, monkeypatch):
    """S3: the umask is the whole daemon's, never changed to bind. The
    folder is 0700 before the bind and the socket 0600 after. Mutation:
    `os.umask(0o177)` around the bind (round 0's), and this raises."""
    def no(*_):
        raise AssertionError("the process-wide umask was changed")
    monkeypatch.setattr(os, "umask", no)
    folder = tmp_path / "app-init"
    folder.mkdir(mode=0o755)
    m = cc.InitMarks(path=folder / "init.sock")
    try:
        assert m.start()
        assert folder.stat().st_mode & 0o777 == 0o700
        assert Path(m.where).stat().st_mode & 0o777 == 0o600
    finally:
        m.close()


def test_one_stalled_asker_holds_up_nobody_else(world, monkeypatch, here, marks):
    """S4: connections that say nothing (an agent's own, say) are each read
    on a thread of their own, for READ_S at most; a hook asking meanwhile
    gets its answer at once. Mutation: in InitMarks._loop, the thread made
    a plain call (`self._serve(conn)`), and the hook, queued behind them,
    is denied."""
    app(world, monkeypatch, caller="=person", level="trusted")
    token = launched(marks, monkeypatch)
    marks.set(token, True)
    stalled = []
    try:
        for _ in range(8):
            c = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            c.connect(str(hook.init_socket()))
            stalled.append(c)
        t0 = time.monotonic()
        assert hook.decide("Read", {"file_path": str(world.home / "Documents" / "a")})[0] == \
            "allow"
        assert time.monotonic() - t0 < cc.InitMarks.READ_S * 3
    finally:
        for c in stalled:
            c.close()
    assert cc.InitMarks.READ_S * 4 <= hook.INIT_ASK_S


def test_the_readers_one_launch_may_hold_are_bounded(world, monkeypatch, here, marks):
    """One launch's processes hold at most PER_LAUNCH connections being
    read; one more of theirs is closed unread, not queued or given a
    thread. Mutation: in InitMarks._admit, the `PER_LAUNCH` test dropped,
    and the one past the bound is answered."""
    monkeypatch.setattr(marks, "PER_LAUNCH", 2)
    token = launched(marks, monkeypatch)
    marks.set(token, True)
    stalled = []
    try:
        for _ in range(2):
            c = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            c.connect(str(hook.init_socket()))
            stalled.append(c)
        time.sleep(0.02)
        assert _ask_raw(f"{token}\n".encode()) == b""
    finally:
        for c in stalled:
            c.close()
    time.sleep(cc.InitMarks.READ_S * 2)
    assert _ask_raw(f"{token}\n".encode()) == hook.INIT_YES


def test_a_process_outside_every_launch_is_closed_unread(world, monkeypatch, here, marks):
    """Nothing but a launch's own processes is read at all: here this
    process is no launch, and its question, its token a marked launch's,
    is closed before a byte is read. Mutation: in InitMarks._admit,
    `token = self._launch_of(pid)` made `... or "outside"`, and it is
    answered."""
    other = _POPEN([sys.executable, "-c", "import sys; sys.stdin.read()"], stdin=subprocess.PIPE)
    try:
        token = launched(marks, monkeypatch, pid=other.pid)
        marks.set(token, True)
        assert _ask_raw(f"{token}\n".encode()) == b""
    finally:
        other.stdin.close()
        other.wait(5)


def test_a_flood_from_one_process_is_walked_once_not_at_every_connection(
        world, monkeypatch, here, marks, other):
    """Post-merge fix: walking the peer's ancestors at every connection
    (~117 us each under load) let a flood keep the accept thread so busy
    that a marked launch's hook waited past its limit and was denied. The
    verdict for a peer process is kept for VERDICT_S, so a flood from one
    process costs one walk, and every other connection of it is closed in
    microseconds. Mutation: in InitMarks._admit, `if seen is not None and
    seen[1] > now:` made `if False:`, and every connection is walked."""
    token = launched(marks, monkeypatch, pid=other.pid)     # a launch, not this process's
    marks.set(token, True)
    walks = []
    real = marks._launch_of
    monkeypatch.setattr(marks, "_launch_of", lambda pid: walks.append(pid) or real(pid))
    t0 = time.monotonic()
    for _ in range(50):
        assert _ask_raw(f"{token}\n".encode()) == b""
    if time.monotonic() - t0 < marks.VERDICT_S:
        assert walks == [os.getpid()], walks
    else:                                                   # a very slow machine
        assert 1 <= len(walks) <= (time.monotonic() - t0) / marks.VERDICT_S + 1


def test_a_peer_turned_away_is_let_in_at_once_when_it_becomes_a_launch(
        world, monkeypatch, here, marks, other):
    """The kept verdicts go whenever a launch is added or dropped, so a
    process that was no launch's a moment ago is not turned away once it
    is one. Mutation: in InitMarks.add, `self._verdicts.clear()` dropped,
    and it is closed unread for VERDICT_S."""
    theirs = launched(marks, monkeypatch, pid=other.pid)
    assert _ask_raw(f"{theirs}\n".encode()) == b""            # this process: no launch's
    mine = launched(marks, monkeypatch)
    marks.set(mine, True)
    assert _ask_raw(f"{mine}\n".encode()) == hook.INIT_YES


#: A hook process, as Claude Code starts it: asks once told to.
ASKER = f"""
import sys
sys.path.insert(0, {str(ROOT / "daemon")!r})
import permission_hook as h
h.INIT_WAIT_S = 2.0
sys.stdin.readline()
print(h._init_verdict()[1] or "allow", flush=True)
"""
#: Holds connections open without writing, reconnecting the moment one is
#: closed, on many threads, once told to start.
FLOOD = r"""
import socket, sys, threading, time
path = sys.argv[1]
sys.stdin.readline()
def loop():
    while True:
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            s.connect(path)
            s.recv(8)
        except OSError:
            pass
        finally:
            s.close()
for _ in range(64):
    threading.Thread(target=loop, daemon=True).start()
time.sleep(60)
"""


@pytest.mark.parametrize("flooder", ["outside-any-launch", "a-launch-of-its-own"])
def test_a_flood_of_silent_connections_denies_nobody_else(marks, flooder):
    """Round 2: a process holding connections open and writing nothing,
    reconnecting at once, does not hold up another launch's hook: from
    outside every launch it is closed unread; as a launch's own process it
    holds that launch's PER_LAUNCH slots only. Mutations: in
    InitMarks._admit, outsiders admitted, each connection counted alone
    (`self._launch_of(pid) or str(id(conn))`), and the first is denied;
    the PER_LAUNCH test dropped, and the second is."""
    assert marks.start()
    env = {k: v for k, v in os.environ.items() if not k.startswith("AGENTVOICE_APP")}
    token = secrets.token_hex(16)
    asker = _POPEN([sys.executable, "-B", "-c", ASKER], stdin=subprocess.PIPE,
                   stdout=subprocess.PIPE, text=True,
                   env={**env, hook.INIT_ENV: token, hook.INIT_SOCK_ENV: marks.where})
    flood = _POPEN([sys.executable, "-B", "-c", FLOOD, marks.where], stdin=subprocess.PIPE,
                   text=True, env=env)
    try:
        assert marks.add(token, asker)
        marks.set(token, True)
        if flooder == "a-launch-of-its-own":
            assert marks.add(secrets.token_hex(16), flood)
        flood.stdin.write("go\n")
        flood.stdin.flush()
        time.sleep(0.5)                                 # under way
        asker.stdin.write("go\n")
        asker.stdin.flush()
        assert asker.stdout.readline().strip() == "allow"
    finally:
        for p in (flood, asker):
            p.kill()                    # by the pid of the process this test started
            p.wait(5)


def test_a_socket_that_cannot_be_served_is_said_once(tmp_path, capsys):
    """Nit: said on the daemon's stderr, once, not at every launch.
    Mutation: in InitMarks.start, `if not self.failed:` dropped, and it is
    said twice."""
    blocked = tmp_path / "a-file"
    blocked.write_text("")
    m = cc.InitMarks(path=blocked / "app-init" / "init.sock")
    assert not m.start() and not m.start()
    assert not m.add("f" * 32, types.SimpleNamespace(pid=os.getpid()))
    err = capsys.readouterr().err
    assert err.count("init marks") == 1 and "denied" in err


# --- 9. a kernel that cannot pin who answers (round 2) ------------------------------------------------

@pytest.mark.parametrize("opt", [None, 0x7FFE], ids=["no-number-here", "unknown-to-the-kernel"])
def test_a_kernel_without_peer_pidfds_denies_with_its_own_reason(
        world, monkeypatch, capsys, here, marks, opt):
    """Before Linux 6.5, or on an architecture where SO_PEERPIDFD has no
    known number, no listener can be pinned: every tool is still denied,
    but told why, under init-unasked. Mutation: in _init_verdict, the
    `if not pidfd_supported(): return NO_PIDFD, ...` test dropped, and the
    reason is "not checked yet"."""
    assert hook.pidfd_supported()                       # this machine's kernel can
    app(world, monkeypatch, caller="=person", level="trusted")
    token = launched(marks, monkeypatch)
    marks.set(token, True)
    monkeypatch.setattr(hook, "_pidfd_opt", lambda: opt)
    assert not hook.pidfd_supported()
    assert hook._init_verdict() == (hook.NO_PIDFD, hook.UNASKED_CODE)
    out = run_main(monkeypatch, capsys, "Read", {"file_path": "/etc/hostname"})
    assert out["permissionDecision"] == "deny"
    assert out["permissionDecisionReason"] == "agentvoice: " + hook.NO_PIDFD
    assert audit_lines()[-1]["reason"] == "init-unasked"


def test_the_daemon_says_once_that_this_kernel_cannot_run_their_tools(tmp_path, monkeypatch,
                                                                     capsys):
    """Mutation: in InitMarks.start, `not self._said_pidfd and` dropped,
    and it is said at every bind."""
    monkeypatch.setattr(hook, "_pidfd_opt", lambda: None)
    m = cc.InitMarks(path=tmp_path / "app-init" / "init.sock")
    try:
        assert m.start()
        m.close()
        assert m.start()
    finally:
        m.close()
    err = capsys.readouterr().err
    assert err.count("SO_PEERPIDFD") == 1 and "denied" in err
