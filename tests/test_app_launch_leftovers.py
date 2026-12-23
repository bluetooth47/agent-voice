"""Node HPB items 2 and 7 on the person's own adapter (test_app_launch's
world; adapters/claude_code.py).

Item 2: a stop that lands after send() and before its first next() starts
no process and writes no audit line.

Item 7: whether a tool can run for an application agent before its init
has been checked.

What the adapter holds, and these tests check: no line of a turn is used,
and no turn ends as done, until an init that passed the check; a tool event
(the PreToolUse hook's start, a tool call, a tool result) before it ends
the turn and stops the process. What the recordings show: the CLI writes
its init before any tool event. What they do not show, and nothing in the
adapter can make true: that the CLI waits for the daemon to read and check
the init before it runs a tool's PreToolUse hook. Closing that needs the
hook (daemon/permission_hook.py) to refuse every tool for an application
agent until the daemon has marked that turn's init as checked -- not this
node's file, so it is reported, not done.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

import adapters.claude_code as cc
from test_app_launch import ECHO, RESULT, Proc, running, said, web_init, world  # noqa: F401
from test_app_side_scratch import ANSWER

ROOT = Path(__file__).resolve().parent.parent


def test_a_stop_before_the_first_next_starts_no_process(world, monkeypatch):
    """The person's warm adapter (its stable folder stays, so its launch
    check would pass): a stop between send() and the first next() starts
    nothing, says nothing, writes no line. Mutation: `pass` for the
    `self._stops = ... + 1` line in ClaudeCode.cancel, and the stopped turn
    starts a process and runs. (The first `_stopped_since` guard alone is
    backed by the one after the launch check, so dropping only it is not
    seen here; the next test holds that one.)"""
    proc = Proc({1: [web_init(), ECHO, ANSWER, RESULT]})
    a = running(world, monkeypatch, proc)
    stream = a.send("hello", None)
    a.cancel()
    assert list(stream) == []
    assert world.argvs == [], "a stopped turn started a process"
    errors, done = said(a)                  # the next turn is not stopped
    assert errors == [] and done and len(world.argvs) == 1


def test_a_stop_during_the_launch_check_starts_no_process(world, monkeypatch):
    """The stop lands while the launch check runs, after the first guard:
    nothing is started after it. Mutation: `if False:` for the guard right
    after the check's try block (`stopped during the check: start nothing`)."""
    proc = Proc({1: [web_init(), ECHO, ANSWER, RESULT]})
    a = running(world, monkeypatch, proc)
    real = a._app_ready

    def check_then_stop():
        got = real()
        a.cancel()
        return got
    monkeypatch.setattr(a, "_app_ready", check_then_stop)
    assert list(a.send("hello", None)) == []
    assert world.argvs == [], "a process was started after the stop"


def _recorded_lines(name):
    rec = json.loads((ROOT / "tests" / "fixtures" / "app-agents" / "claude" / name).read_text())
    return rec, [line if isinstance(line, dict) else json.loads(line) for line in rec["lines"]]


RECORDED = ["tools/caller-turn.json", "tools/file-agent-turn.json", "declared-changes.json",
            "excluded-paths.json", "no-crew-out.json", "crew-out-refused.json",
            "ask-up-front.json", "skills/installed-skill-turn.json"]


@pytest.mark.parametrize("name", RECORDED)
def test_every_recorded_turn_says_its_init_before_any_tool_event(name):
    """What the recordings show: the CLI writes its init first, before any
    tool call, hook or result. They do not show that the CLI waits for
    anyone to read it (the caller turn's init came 548 ms in and its first
    tool call 1324 ms in; nothing holds the call for the check), so the
    hook's half of HPB item 7 is not closed by this: see the report."""
    rec, lines = _recorded_lines(name)
    assert cc.is_init(lines[0])
    for line in lines[1:]:
        assert not cc.is_init(line) or line is lines[0]
    timing = rec.get("timing_ms")
    if timing:
        assert timing["init"] < timing["first_tool_use"]
        assert all(h["hook_started"]["ms"] > timing["init"] for h in timing["hooks"])


def _recorded_hook_started():
    _, lines = _recorded_lines("tools/caller-turn.json")
    return next(m for m in lines if m.get("subtype") == "hook_started")


@pytest.mark.parametrize("first", ["hook_started", "tool_use", "tool_result"])
def test_a_tool_event_before_the_init_ends_the_turn(world, monkeypatch, first):
    """A turn whose first line is a tool event (the recorded PreToolUse
    hook's start, a tool call, a tool result) is ended at that line, before
    anything of it is used, and its process stopped. Mutation: add
    "hook_started" to APP_BEFORE_INIT, and the first case runs on."""
    line = {"hook_started": _recorded_hook_started(),
            "tool_use": {"type": "assistant", "message": {"content": [
                {"type": "tool_use", "name": "WebFetch", "id": "t1", "input": {}}]}},
            "tool_result": {"type": "user", "message": {"content": [
                {"type": "tool_result", "tool_use_id": "t1", "content": "x"}]}}}[first]
    proc = Proc({1: [line, web_init(), ECHO, ANSWER, RESULT]})
    a = running(world, monkeypatch, proc)
    errors, done = said(a)
    assert errors and not done
    assert cc.refusal_code(errors[0], "") == "no-init"
    assert proc.stopped and a._proc is None




# --- round 1, S3: a settings reload is not a stop -------------------------------------------

def test_a_voice_agents_turn_survives_a_settings_reload(world, monkeypatch):
    """A voice agent (no launch check): the daemon lets its warm process go
    so the next start reads new settings (reload_settings) between send()
    and the first next(). The turn still runs, on a new process, and
    answers. Mutation: `self.cancel(); return` for the `with self._lock:`
    line of reload_settings (a reload counted as a stop)."""
    from adapters.claude_code import ClaudeCode
    proc = Proc({1: [{"type": "system", "subtype": "init", "session_id": "s1"},
                     ECHO, ANSWER, RESULT]})
    started = []

    def start(argv, **kw):
        started.append(argv)
        return proc
    monkeypatch.setattr(cc.subprocess, "Popen", start)
    monkeypatch.setattr(cc, "Drain", lambda *a, **k: None)
    a = ClaudeCode(ask_permission=False, cwd=str(world.work), keep_warm_s=0)
    stream = a.send("hello", None)
    a.reload_settings()
    chunks = list(stream)
    assert any(c.done for c in chunks), "the person's turn was dropped by a reload"
    assert len(started) == 1


def test_a_real_refusal_that_races_a_reload_is_still_said_and_audited(world, monkeypatch):
    """The launch check refuses for a real reason while a reload lands
    during it: the refusal is said and its one line written."""
    from adapters.claude_code import AppRefused
    from test_app_side_scratch import refused_lines
    proc = Proc({1: [web_init(), ECHO, ANSWER, RESULT]})
    a = running(world, monkeypatch, proc)

    def refuse_after_a_reload():
        a.reload_settings()
        raise AppRefused("not-current", "Agent Voice did not start it: not approved now.")
    monkeypatch.setattr(a, "_app_ready", refuse_after_a_reload)
    before = len(refused_lines())
    chunks = list(a.send("hello", None))
    assert [r["reason"] for r in refused_lines()[before:]] == ["not-current"]
    assert any(c.error for c in chunks)


def test_a_reload_during_a_turn_never_cuts_it_and_the_process_goes_after(world, monkeypatch):
    """Asked while a turn holds the process: the turn answers, and the
    process goes at its end so the next start reads the new settings.
    Mutation: `if False:` for `if self._busy:` in reload_settings, and the
    reload cuts the turn mid-answer."""
    proc = Proc({1: [web_init(), ECHO, ANSWER]})
    a = running(world, monkeypatch, proc)
    a.keep_warm_s = 60.0                    # kept warm, but for the reload
    chunks, cut = [], None
    for c in a.send("hello", None):
        chunks.append(c)
        if c.text and cut is None:
            a.reload_settings()             # mid-answer
            cut = proc.stopped
            proc.stdout.push([RESULT])
    assert cut is False, "a reload cut the turn mid-answer"
    assert any(c.done for c in chunks)
    assert proc.stopped and a._proc is None, "the old process was kept past the reload"


def test_the_daemons_reloads_are_not_stops():
    """Every wake_listen site that lets a process go only so that the next
    start reads new settings calls reload_settings, never cancel()
    (round 1, S3). Mutation: put back `agent.cancel()  # read when its
    process starts` at the preamble refresh."""
    import re as _re
    src = (ROOT / "daemon" / "wake_listen.py").read_text()
    for marker in ("# read when its process starts", "# its warm process holds the old chat",
                   "# the waiting process had the old flag"):
        for line in src.splitlines():
            if marker in line:
                assert "reload_settings(" in line and ".cancel()" not in line, line.strip()
    assert len(_re.findall(r"^\s*reload_settings\(", src, _re.M)) >= 7


def test_reload_settings_falls_back_to_cancel_where_an_adapter_has_none():
    import types
    import wake_listen
    seen = []
    wake_listen.reload_settings(types.SimpleNamespace(cancel=lambda: seen.append("cancel")))
    wake_listen.reload_settings(types.SimpleNamespace(
        cancel=lambda: seen.append("cancel"), reload_settings=lambda: seen.append("reload")))
    assert seen == ["cancel", "reload"]


# --- round 1, S2: a stopped turn starts no process ------------------------------------------

def test_a_stop_landing_after_the_guard_and_before_take_starts_nothing(world, monkeypatch):
    """Mutation: drop `if asked is not None and self._stopped_since(asked):`
    ... `return None` by `if False:` at the top of _take."""
    proc = Proc({1: [web_init(), ECHO, ANSWER, RESULT]})
    a = running(world, monkeypatch, proc)
    real = a._take

    def take_after_a_stop(*args, **kw):
        a.cancel()                      # lands after the guard, before the lock
        return real(*args, **kw)
    monkeypatch.setattr(a, "_take", take_after_a_stop)
    chunks = list(a.send("hello", None))
    assert world.argvs == [], "a stopped turn started a process"
    assert not any(c.done for c in chunks)


def test_a_stop_during_the_first_write_starts_no_second_process(world, monkeypatch):
    """The write fails because the stop killed the process; the retry must
    not start a second one. Mutation: `if False:` for the
    `if asked is not None and self._stopped_since(asked):` line in _take;
    the check before the retry stands in front of it."""
    p1 = Proc({})
    p2 = Proc({1: [web_init(), ECHO, ANSWER, RESULT]})
    a = running(world, monkeypatch, p1, p2)
    real = cc._write_turn
    calls = []

    def write(proc, text):
        calls.append(proc)
        if len(calls) == 1:
            a.cancel()
            return False
        return real(proc, text)
    monkeypatch.setattr(cc, "_write_turn", write)
    chunks = list(a.send("hello", None))
    assert len(world.argvs) == 1, "a stopped turn started a second process and asked it"
    assert not any(c.done for c in chunks)


# --- round 1, S1: a turn killed from outside says it did not finish ------------------------

class _Killed(Proc):
    """Writes its init, the echo and some text, then dies of `code`."""
    def __init__(self, code):
        super().__init__({})

        def on_write(n):
            self.stdout.push([web_init(), ECHO, ANSWER])
            self.code = code
            self.stdout.q.put(None)
        self.stdin.on_write = on_write


@pytest.mark.parametrize("code", [-9, -15, 137, 143])
def test_a_turn_killed_from_outside_says_it_did_not_finish(world, monkeypatch, code):
    """Mutation: `elif False:` for `elif not self._stopped_since(asked):`
    after the exit-code check in _send."""
    a = running(world, monkeypatch, _Killed(code))
    chunks = list(a.send("hello", None))
    assert any(c.text for c in chunks)
    errors = [c.error for c in chunks if c.error]
    assert errors and "stopped before it finished" in errors[0] and not any(c.done for c in chunks)


def test_a_turn_we_stopped_ends_quietly_as_before(world, monkeypatch):
    proc = Proc({1: [web_init(), ECHO, ANSWER]})
    a = running(world, monkeypatch, proc)
    chunks = []
    for c in a.send("hello", None):
        chunks.append(c)
        if c.text:
            a.cancel()
    assert [c.error for c in chunks if c.error] == []
