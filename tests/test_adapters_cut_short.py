"""HPB round 2, S1 for every adapter: a turn killed by a signal nobody here
sent (the out-of-memory killer, a kill from outside) ends with an error and
no `done`, so collab hands on no half answer (it says ERROR_SAID); a turn we
stopped with cancel() stays quiet and ends with `done`, as before.

Mutations, each shown RED in a scratch copy (per adapter module):
  - `if False:` for `if code in KILL_CODES and not self._we_stopped(proc):`
    turns test_a_turn_killed_from_outside_says_it_did_not_finish red;
  - `pass` for `self._stopped_proc = proc` in cancel() turns
    test_a_turn_we_stopped_stays_quiet red.
"""
from __future__ import annotations

import json

import pytest

import adapters.cli_agent as cli_agent
import adapters.codex as codex
import adapters.gemini as gemini

HALF = "Half of an answer that"


class Proc:
    """Writes `lines`, then exits `code`, unless terminated or killed first."""

    def __init__(self, lines, code):
        self.lines, self.end_code = list(lines), code
        self.code = None
        self.pid = 2 ** 22 + 11             # leads no group: stop_tree uses terminate()
        self.stdout, self.stderr, self.stdin = self, None, None

    def __iter__(self):
        for line in self.lines:
            if self.code is not None:
                return
            yield line
        if self.code is None:
            self.code = self.end_code

    def poll(self):
        return self.code

    def wait(self, timeout=None):
        return self.code

    def terminate(self):
        self.code = -15

    def kill(self):
        self.code = -9

    def close(self):
        pass


class _NoErrors:
    def __init__(self, *a, **k):
        pass

    def text(self):
        return ""


def _codex(monkeypatch):
    a = codex.Codex()
    monkeypatch.setattr(a, "_app_check", lambda: None)
    monkeypatch.setattr(a, "_argv", lambda *x: ["codex", "exec"])
    monkeypatch.setattr(a, "_popen_env", lambda: {})
    line = json.dumps({"type": "item.completed",
                       "item": {"type": "agent_message", "text": HALF}}) + "\n"
    return a, [line, line]


def _copilot(monkeypatch):
    a = cli_agent.CliAgent("copilot")
    monkeypatch.setattr(a, "app_refusal", lambda: "")
    monkeypatch.setattr(a, "_argv", lambda *x: ["copilot"])
    return a, [HALF + "\n", "and more\n"]


def _gemini(monkeypatch):
    a = gemini.Gemini()
    monkeypatch.setattr(a, "_app_refusal", lambda: "")
    monkeypatch.setattr(a, "_argv", lambda *x: ["gemini"])
    return a, [HALF + "\n", "and more\n"]


ADAPTERS = [(codex, _codex, "codex"), (cli_agent, _copilot, "copilot"),
            (gemini, _gemini, "gemini")]


def _wire(monkeypatch, mod, proc):
    monkeypatch.setattr(mod.subprocess, "Popen", lambda argv, **kw: proc)
    monkeypatch.setattr(mod, "Drain", _NoErrors)
    if hasattr(mod, "feed"):
        monkeypatch.setattr(mod, "feed", lambda *a, **k: None)


@pytest.mark.parametrize("code", [-9, -15, 137, 143])
@pytest.mark.parametrize("mod,make,program", ADAPTERS, ids=[x[2] for x in ADAPTERS])
def test_a_turn_killed_from_outside_says_it_did_not_finish(monkeypatch, mod, make, program,
                                                          code):
    a, lines = make(monkeypatch)
    _wire(monkeypatch, mod, Proc(lines, code))
    chunks = list(a.send("hello", None))
    assert any(HALF in (c.text or "") for c in chunks)
    errors = [c.error for c in chunks if c.error]
    assert errors == [f"{program} was stopped before it finished (exit {code})"], errors
    assert not any(c.done for c in chunks), "a turn cut short ended as a finished one"


@pytest.mark.parametrize("mod,make,program", ADAPTERS, ids=[x[2] for x in ADAPTERS])
def test_a_turn_we_stopped_stays_quiet(monkeypatch, mod, make, program):
    a, lines = make(monkeypatch)
    proc = Proc(lines, 0)
    _wire(monkeypatch, mod, proc)
    chunks = []
    for c in a.send("hello", None):
        chunks.append(c)
        if c.text and proc.code is None:
            a.cancel()                      # our stop, mid-answer
    assert proc.code == -15
    assert [c.error for c in chunks if c.error] == []
    assert chunks[-1].done


@pytest.mark.parametrize("mod,make,program", ADAPTERS, ids=[x[2] for x in ADAPTERS])
def test_an_earlier_stop_does_not_cover_a_later_turns_kill(monkeypatch, mod, make, program):
    """The mark is the process cancel() stopped, so a stop of one turn is
    never read as ours for the next turn's process."""
    a, lines = make(monkeypatch)
    first = Proc(lines, 0)
    _wire(monkeypatch, mod, first)
    for c in a.send("hello", None):
        if c.text and first.code is None:
            a.cancel()
    _wire(monkeypatch, mod, Proc(lines, -9))
    chunks = list(a.send("again", None))
    assert [c.error for c in chunks if c.error] == [
        f"{program} was stopped before it finished (exit -9)"]


@pytest.mark.parametrize("mod,make,program", ADAPTERS, ids=[x[2] for x in ADAPTERS])
def test_a_finished_turn_still_ends_with_done(monkeypatch, mod, make, program):
    a, lines = make(monkeypatch)
    _wire(monkeypatch, mod, Proc(lines, 0))
    chunks = list(a.send("hello", None))
    assert [c.error for c in chunks if c.error] == [] and chunks[-1].done
