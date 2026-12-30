"""An application agent on Antigravity asked by others: what the final rules
review found (2026-12-29, its A1 to A7). Each was red before its fix."""
from __future__ import annotations

import json
import time

import pytest

import agy_sandbox
import collab
import paths
import runtime
from adapters.antigravity import Antigravity
from adapters.base import Chunk
from test_app_anyway import (ASKER, QS, WEB, _behind_the_person, _no_switch, agy,  # noqa: F401
                             allow, quiet, waiting)
from test_app_asks import Asking, _tool, _values, ask, link  # noqa: F401
from test_collab import _release, _until, agents, crew  # noqa: F401

GONE = {
    "link": lambda d: _values(d, crewLinks=[link("sora", ASKER)]),
    "quarantine": lambda d: _values(d, crewQuarantine=[WEB]),
    "off": _no_switch,
    "off and on": lambda d: allow(d, "2026-12-28T11:00:00.000Z"),
    "links unreadable": lambda d: _values(d, crewLinks="broken"),
}


# --- A1: the right, judged before the box and before anything is saved -----------------------

def _then(monkeypatch, change):
    """Its turn ends well, and `change` is made just before it does."""
    def acp(self, text, session_id):
        yield Chunk(session_id="s1")
        yield Chunk(text="Done.")
        change()
        yield Chunk(done=True)
    monkeypatch.setattr(Antigravity, "_send_acp", acp)


@pytest.mark.parametrize("swept", [False, True])
@pytest.mark.parametrize("what", [None, *GONE])
def test_a1_nothing_is_saved_once_the_right_to_ask_is_gone(agy, monkeypatch, what, swept):
    d = agy

    def change():
        if what:
            GONE[what](d)
        if swept:
            d.collab.sweep()
    _then(monkeypatch, change)
    got = _tool(d, **QS)
    assert got["ok"] is (what is None), got
    assert ("collect" in d.boxes[0].log) is (what is None)


@pytest.mark.parametrize("what", [None, *GONE])
def test_a1_a_task_saves_nothing_either(agy, monkeypatch, what):
    d = agy
    _then(monkeypatch, lambda: GONE[what](d) if what else None)
    assert _tool(d, "delegate", to=WEB, task="x")["ok"]
    _release(d)
    task = next(t for t in d.collab.board.snapshot() if t.kind == "delegate")
    assert _until(lambda: task.state in collab.DONE)
    assert ("collect" in d.boxes[0].log) is (what is None), task.reason
    assert task.state == ("completed" if what is None else "cancelled"), task.reason


@pytest.mark.parametrize("what", GONE)
def test_a1_no_box_is_made_for_one_that_lost_its_right_while_it_waited(agy, what):
    d = agy
    mine = _behind_the_person(d)
    with Asking(d, "sora") as a:
        a.begin(**QS)
        waiting(d)
        GONE[what](d)
        mine.release()
        ok, text = a.done()
    assert ok is False and d.boxes == [] and d.told == {}, text


@pytest.mark.parametrize("judge", [None, lambda: None, lambda: True, lambda: 1 / 0])
def test_a1_what_cannot_be_judged_is_refused(judge):
    a = Antigravity(level="ask", named=WEB)
    a.caller, a.call_judge = "sora", judge
    assert a._call_refusal()
    a.caller = "=person"
    assert a._call_refusal() == ""
