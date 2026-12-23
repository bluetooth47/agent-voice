"""HPC, the adapter's half: when an application agent's init mark is set
and cleared, asked from where the real hook asks it.

The CLI here is a real process (the stand-in below) started with the
environment _spawn builds, so the token travels the way it does in a real
launch; it reads nothing of the turn (the scripted lines go to the pump
through Proc's queue, as in test_app_launch) and, asked, runs the hook's
own init_refusal() in a child of its own, as Claude Code runs the hook. So
every answer below crosses a real socket, the kernel's peer credentials and
a real ancestor walk from the hook to the launched process.

What has to hold:

- the mark is set only once a turn's init was checked and passed, and
  cleared at that turn's result, so a tool before the next turn's init is
  denied again -- each as the pump reads the line, not when the turn's
  reader gets to it (which, while a long reply is spoken, may be long
  after): a turn the CLI takes by itself after its result is judged at
  once, its tools denied or allowed by its own init;
- it is cleared whenever the adapter lets the process go: a stop
  (cancel), a reload, a refusal (between turns or in a turn), and dropped
  when the process's stream ends;
- only an application agent's launch carries a token: a voice agent's and
  the main agent's environment have none.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import types
from pathlib import Path

import pytest

import adapters.claude_code as cc
import audit
import permission_hook as hook
from adapters.claude_code import Between, ClaudeCode, Pump, Refusal
from test_app_launch import (  # noqa: F401 -- fixtures
    BAD_INIT, ECHO, RESULT, Proc, adapter, approve, put, running, said, turn, until, web_init,
    world)

ROOT = Path(__file__).resolve().parent.parent
#: Captured at import, before the world fixture replaces it.
_POPEN = subprocess.Popen

#: The hook's question, as the hook asks it, from a child of the CLI.
ASK = f"""
import sys
sys.path.insert(0, {str(ROOT / "daemon")!r})
import permission_hook as h
h.INIT_WAIT_S = float(sys.argv[1])
print("allow" if h.init_refusal() == "" else "deny")
"""
#: The stand-in CLI: for each line (a wait in seconds, and "trimmed" to
#: run the hook without the launch token in its own environment), one hook
#: question.
CLI = r"""
import os, subprocess, sys
for line in sys.stdin:
    wait, *how = line.split()
    env = dict(os.environ)
    if how == ["trimmed"]:
        env.pop("AGENTVOICE_APP_LAUNCH", None)
    r = subprocess.run([sys.executable, "-B", "-c", sys.argv[1], wait],
                       capture_output=True, text=True, env=env)
    out = r.stdout.strip() or ("error " + r.stderr.strip()[-300:])
    print(out.replace("\n", " "), flush=True)
"""


@pytest.fixture
def marks(monkeypatch):
    m = cc.InitMarks()
    path = hook.init_socket()
    monkeypatch.setattr(cc, "INIT_MARKS", m)
    yield m
    m.close()
    try:
        path.unlink()
    except OSError:
        pass


class Cli:
    """The launched CLI, real; `proc` is what the adapter holds (Proc's
    scripted stdout, the real pid). Started without a session of its own,
    so a stop signals Proc, never this process: it stays to be asked."""

    def __init__(self, env):
        self.env = env
        self.p = _POPEN([sys.executable, "-B", "-c", CLI, ASK], stdin=subprocess.PIPE,
                        stdout=subprocess.PIPE, text=True, env=env)
        self.proc = Proc({})
        self.proc.pid = self.p.pid

    def ask(self, wait: float = 0.3, how: str = "") -> str:
        self.p.stdin.write(f"{wait} {how}\n")
        self.p.stdin.flush()
        return self.p.stdout.readline().strip()

    def push(self, *lines):
        self.proc.stdout.push(lines)

    def end(self):
        try:
            self.p.stdin.close()
        except OSError:
            pass
        try:
            self.p.wait(5)
        except subprocess.TimeoutExpired:
            self.p.kill()
            self.p.wait(5)


@pytest.fixture
def launch(world, monkeypatch, marks):
    """The person's web agent; each launch starts a real stand-in CLI."""
    a = running(world, monkeypatch)
    clis: list[Cli] = []

    def start(argv, **kw):
        world.argvs.append(list(argv))
        c = Cli(kw["env"])
        clis.append(c)
        return c.proc
    monkeypatch.setattr(cc.subprocess, "Popen", start)
    yield types.SimpleNamespace(a=a, clis=clis, marks=marks, a_argvs=world.argvs)
    for c in clis:
        c.proc.stdout.q.put(None)           # the stream ends: the pump stops reading
        c.end()


class Turn:
    """One turn, read on a thread of its own, as the daemon reads it."""

    def __init__(self, a, session=None):
        self.out = None
        self.t = threading.Thread(target=self._run, args=(a, session), daemon=True)
        self.t.start()

    def _run(self, a, session):
        self.out = said(a, session)

    def join(self):
        self.t.join(10)
        assert not self.t.is_alive(), "the turn never ended"
        return self.out


def started(launch) -> Cli:
    assert until(lambda: launch.clis, 5), "no process was started"
    return launch.clis[-1]


# --- the token: an application agent's launch only ----------------------------------------------

def test_an_application_agents_launch_carries_a_token_and_is_registered(launch):
    t = Turn(launch.a)
    cli = started(launch)
    token = cli.env.get(hook.INIT_ENV)
    assert token and hook._FP_WORD.fullmatch(token)
    # Registered by _new_pump once Popen has returned, so after the stand-in
    # CLI is listed: waited for, not read at once (G1 round 1: read at once,
    # a slow thread between the two failed this about 1 run in 12 under the
    # full suite's load).
    assert until(lambda: token in launch.marks.launches, 5), "never registered"
    with launch.marks.lock:
        entry = launch.marks.launches.get(token)
    assert entry is not None and entry[0] == cli.p.pid and entry[2] is False
    # Beside it, where the daemon serves the question (the hook asks there).
    assert cli.env.get(hook.INIT_SOCK_ENV) == launch.marks.where != ""
    cli.push(web_init(), ECHO, RESULT)
    assert t.join() == ([], True)


def test_each_launch_gets_its_own_token(world, monkeypatch, marks):
    put(world)
    agent = approve(world)
    tokens = []
    for _ in range(2):
        turn(adapter(world, agent))
        tokens.append(world.started[-1][1]["env"][hook.INIT_ENV])
    assert tokens[0] != tokens[1]


@pytest.mark.parametrize("named", ["", "sora"], ids=["main", "voice"])
def test_a_voice_agents_and_the_main_agents_launch_carry_none(world, named):
    """Mutation: in _spawn, `if self._is_app():` made `if True:`, and these
    carry one."""
    a = ClaudeCode(named=named, ask_permission=False, cwd=str(world.work))
    turn(a)
    [(_argv, kw)] = world.started
    env = kw.get("env") or {}
    assert hook.INIT_ENV not in env
    assert hook.INIT_ENV not in os.environ


# --- set at a checked init, cleared at the result -------------------------------------------------

def test_the_mark_follows_the_turn(launch):
    """(1) denied before the init is read and checked, (2) allowed once it
    passed, (3) denied again after the turn's result, and the same for the
    next turn on the warm process. Mutations: in Pump._judge,
    `self.publish()` dropped (2 fails); in Pump.init_ok's setter,
    `self._mark(False)` dropped (3 fails)."""
    t = Turn(launch.a)
    cli = started(launch)
    assert cli.ask() == "deny"                              # (1)
    cli.push(web_init(), ECHO)
    assert cli.ask(2.0) == "allow"                          # (2)
    cli.push(RESULT)
    assert t.join() == ([], True)
    assert cli.ask() == "deny"                              # (3)
    # The next turn, on the same process: denied until its own init.
    t = Turn(launch.a, "s1")
    assert until(lambda: launch.a._busy, 5)
    assert launch.clis == [cli], "the warm process was not kept"
    assert cli.ask() == "deny"
    cli.push(web_init(), ECHO)
    assert cli.ask(2.0) == "allow"
    cli.push(RESULT)
    assert t.join() == ([], True)
    assert cli.ask() == "deny"


def test_a_hook_run_with_a_trimmed_environment_is_still_checked(launch):
    """Should the CLI ever run its hooks without its own environment, the
    token is read from the CLI's as it was started (/proc/PID/environ),
    so the check is not switched off: its question is still put, and
    still to the CLI's launcher. Mutation: in permission_hook._started_env,
    the /proc/PID/environ read replaced by `return {}`, and no question is
    ever allowed."""
    assert hook.INIT_ENV == "AGENTVOICE_APP_LAUNCH"     # the stand-in's spelling
    t = Turn(launch.a)
    cli = started(launch)
    assert cli.ask(0.3, "trimmed") == "deny"
    cli.push(web_init(), ECHO)
    assert cli.ask(2.0, "trimmed") == "allow"
    cli.push(RESULT)
    assert t.join() == ([], True)
    assert cli.ask(0.3, "trimmed") == "deny"


def test_a_failed_init_is_never_marked(launch):
    t = Turn(launch.a)
    cli = started(launch)
    cli.push(BAD_INIT, ECHO)
    out = t.join()
    assert out[0] and "stopped it" in out[0][0]
    assert cli.ask() == "deny"


def test_a_refused_init_after_a_passing_one_clears_it(launch):
    """A second init in the turn that fails takes the first one's mark with
    it (gate: `self.init_ok = not why`)."""
    t = Turn(launch.a)
    cli = started(launch)
    cli.push(web_init(), ECHO)
    assert cli.ask(2.0) == "allow"
    cli.push(BAD_INIT)
    out = t.join()
    assert out[0] and "stopped it" in out[0][0]
    assert cli.ask() == "deny"


# --- judged as read, while the reply is still being spoken (round 1, B1) -------------------------

def paused(launch):
    """A turn whose reader took its first chunk and then reads nothing more,
    as the voice reader does while it speaks a sentence. Returns (cli, the
    turn's generator, for the reader to catch up with later)."""
    gen = launch.a.send("hello")
    got = {}
    t = threading.Thread(target=lambda: got.setdefault("first", next(gen)), daemon=True)
    t.start()
    cli = started(launch)
    cli.push(web_init(), ECHO)
    t.join(5)
    assert "first" in got, "the turn never yielded its init"
    assert cli.ask(2.0) == "allow"
    return cli, gen


def read(cli) -> None:
    assert until(lambda: cli.proc.stdout.q.empty(), 3), "the pump did not read the lines"


def test_the_result_clears_the_mark_as_it_is_read_while_the_reply_is_spoken(launch):
    """Mutation: in Pump._in_turn, a `result` queued unjudged (`if
    msg.get("type") == "result": return raw, "", False` first, left for the
    reader as in round 0), and the tool is allowed until the reader
    catches up."""
    cli, gen = paused(launch)
    cli.push(RESULT)
    read(cli)
    assert cli.ask() == "deny"
    assert any(c.done for c in gen)


def test_an_unprompted_turn_after_a_long_spoken_reply_passes_without_waiting(launch):
    """A legitimate turn the CLI takes by itself (its background work
    finished) right after its result, while the person still hears the
    reply: its init is checked as read, so its tools are allowed now, not
    after the speech; the reply then ends as done and the process is kept.
    Mutation: in Pump._in_turn, an init after the turn's result queued
    unjudged (`if self._after_result and is_init(msg): return raw, "",
    False`, left for end() once the reader is done), and this is denied."""
    cli, gen = paused(launch)
    cli.push(RESULT, web_init())
    read(cli)
    assert cli.ask(2.0) == "allow"
    rest = list(gen)
    assert any(c.done for c in rest) and not any(c.error for c in rest)
    assert launch.a._proc is cli.proc and not cli.proc.stopped
    cli.push(RESULT)
    assert until(lambda: cli.ask() == "deny", 3)


def test_a_refusal_read_while_the_reply_is_spoken_stops_it_now_and_is_written_once(
        launch, world, monkeypatch):
    """The init the CLI's own turn reports fails: the process is stopped as
    the line is read, the reply already finished still ends as done (the
    refusal is not the reply's), and one audit line says why. Mutation: in
    Pump._in_turn, `self.let_go(why, note=False)` dropped, and the process
    runs on until the reader catches up."""
    import paths
    monkeypatch.setattr(paths, "DATA_DIR", world.tmp / "audit-data")
    monkeypatch.setattr(audit, "log_path", lambda: world.tmp / "audit-data" / "audit.log")
    cli, gen = paused(launch)
    cli.push(RESULT, BAD_INIT)
    read(cli)
    assert until(lambda: cli.proc.stopped, 3), "not stopped until the reader catches up"
    assert cli.ask() == "deny"
    rest = list(gen)
    assert any(c.done for c in rest)

    def reasons():
        try:
            text = (world.tmp / "audit-data" / "audit.log").read_text()
        except OSError:
            return []
        return [x["reason"] for x in map(json.loads, text.splitlines())
                if x.get("kind") == "app_refused"]
    assert until(lambda: reasons() != [], 3)
    assert until(lambda: launch.a._proc is None, 3)
    assert reasons() == ["init-tool"]


# --- a socket place that moved (round 2) ------------------------------------------------------------

def test_a_warm_process_asking_a_place_nobody_serves_is_replaced(launch):
    """Its place is fixed in its environment; once the socket was replaced
    by something planted (here a folder) and is served elsewhere, the next
    turn does not keep it -- every tool it tried would be denied for good
    -- but starts a fresh process, handed the new place, resuming the
    conversation. Mutation: in ClaudeCode._init_moved, `return
    INIT_MARKS.where != where` made `return False`, and the tool is
    denied."""
    t = Turn(launch.a)
    cli = started(launch)
    cli.push(web_init(), ECHO, RESULT)
    assert t.join() == ([], True)
    old = launch.marks.where
    assert cli.env[hook.INIT_SOCK_ENV] == old
    os.unlink(old)
    os.mkdir(old)
    try:
        t = Turn(launch.a, "s1")
        assert until(lambda: len(launch.a_argvs) == 2, 5)
        argv = launch.a_argvs[-1]
        assert argv[argv.index("--resume") + 1] == "s1"     # the conversation goes on
        assert until(lambda: len(launch.clis) == 2, 5), "the warm process was kept"
        cur = launch.clis[-1]
        assert cur.env[hook.INIT_SOCK_ENV] == launch.marks.where != old
        cur.push(web_init(), ECHO)
        assert cur.ask(2.0) == "allow"
        cur.push(RESULT)
        assert t.join() == ([], True)
        assert cli.proc.stopped
    finally:
        os.rmdir(old)


# --- cleared when it is let go --------------------------------------------------------------------

def test_a_stop_clears_it(launch):
    """Mutation: in _forget, `pump.release()` dropped, and the stopped
    process is still allowed until it dies."""
    t = Turn(launch.a)
    cli = started(launch)
    cli.push(web_init(), ECHO)
    assert cli.ask(2.0) == "allow"
    launch.a.cancel()
    assert cli.ask() == "deny"
    cli.proc.stdout.q.put(None)
    t.join()


def test_a_reload_clears_it_between_turns(launch):
    t = Turn(launch.a)
    cli = started(launch)
    cli.push(web_init(), ECHO, RESULT)
    assert t.join() == ([], True)
    # An unprompted turn's init (background work finished), checked by the
    # pump between turns: marked.
    cli.push(web_init())
    assert cli.ask(2.0) == "allow"
    launch.a.reload_settings()
    assert cli.ask() == "deny"


def test_a_line_before_an_init_between_turns_lets_it_go_and_denies(launch):
    """The pump's own refusal between turns (no init), after a turn the CLI
    took by itself had been marked."""
    t = Turn(launch.a)
    cli = started(launch)
    cli.push(web_init(), ECHO, RESULT)
    assert t.join() == ([], True)
    cli.push(web_init())
    assert cli.ask(2.0) == "allow"
    cli.push(RESULT)                        # that turn ends: cleared
    assert cli.ask() == "deny"
    cli.push({"type": "assistant", "message": {"content": [
        {"type": "tool_use", "name": "Bash", "id": "t9", "input": {"command": "id"}}]}})
    assert until(lambda: launch.a._proc is None, 5), "not let go"
    assert cli.ask() == "deny"


def test_the_token_goes_when_the_stream_ends(launch):
    t = Turn(launch.a)
    cli = started(launch)
    token = cli.env[hook.INIT_ENV]
    cli.push(web_init(), ECHO, RESULT)
    assert t.join() == ([], True)
    cli.proc.stdout.q.put(None)
    assert until(lambda: token not in launch.marks.launches, 5)
    assert cli.ask() == "deny"


# --- the pump on its own: every clear clears at once ------------------------------------------------

@pytest.fixture
def pump(marks):
    """A pump for a real live process, registered and marked as after a
    checked init; never read from (lines are handed to gate() directly)."""
    p = _POPEN([sys.executable, "-c", "import sys; sys.stdin.read()"], stdin=subprocess.PIPE)
    proc = Proc({})
    proc.pid = p.pid
    token = "d" * 32
    assert marks.add(token, proc)
    checks = {"why": ""}
    pu = Pump(proc, Between(), lambda u: None, check=lambda m: checks["why"], token=token,
              marks=marks)
    pu.checks = checks
    with pu.lock:
        assert pu.gate(web_init()) == ""
        assert not marks.marked(token), "marked before publish()"
        pu.publish()
    assert marks.marked(token)
    yield pu
    p.stdin.close()
    p.wait(5)


def test_the_result_clears_the_mark_as_it_is_judged(pump, marks):
    """Cleared inside gate() itself, not at some later publish. Mutation: in
    Pump.init_ok's setter, `self._mark(False)` dropped, and this stays
    marked."""
    with pump.lock:
        assert pump.gate(RESULT) == ""
        assert not marks.marked(pump.token)


def test_a_failing_init_clears_an_earlier_pass_as_it_is_judged(pump, marks):
    """Mutation: in Pump.gate, `self.init_ok = not why` made
    `if not why: self.init_ok = True` (as before HPC), and this stays
    marked."""
    pump.checks["why"] = Refusal("init-tool", "a tool nobody approved")
    with pump.lock:
        assert pump.gate(web_init())
        assert not marks.marked(pump.token)


def test_a_refusal_clears_a_published_mark(marks):
    """let_go clears the mark through `refused` itself, whatever init_ok
    says. Mutation: in Pump.refused's setter, `self._mark(False)` dropped,
    and this stays marked."""
    p = _POPEN([sys.executable, "-c", "import sys; sys.stdin.read()"], stdin=subprocess.PIPE)
    try:
        proc = Proc({})
        proc.pid = p.pid
        token = "c" * 32
        assert marks.add(token, proc)
        pump = Pump(proc, Between(), lambda u: None, check=lambda m: "", token=token,
                    marks=marks)
        with pump.lock:
            assert pump.gate(web_init()) == ""
            assert not marks.marked(token), "marked before publish()"
            pump.publish()
        assert marks.marked(token)
        with pump.lock:
            pump.let_go(Refusal("not-current", "a test"))
        assert pump.init_ok and not marks.marked(token)
        with pump.lock:
            pump.publish()
        assert not marks.marked(token), "a refused process marked again"
        pump.release()
        assert token not in marks.launches
        pump._mark(True)
        assert token not in marks.launches
    finally:
        p.stdin.close()
        p.wait(5)
