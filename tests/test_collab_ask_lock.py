"""A lock ends a question's side turn (E4b2b, approved by the manager).

A question runs on a throwaway of its own (`Runtime._ask`), not on any of
the turns silence() decides about, so before this a screen lock left its
process running until it answered or its 120 s were up (CLAUDE.md: "nothing
else may keep a process alive through a lock"). Now its watcher cuts it the
moment the screen is locked, whoever it was asked of, and what it had
written is not handed back.
"""
from __future__ import annotations

import threading

import pytest

from test_collab import (CALL_MARK, SideAgent, _until, agents, call, crew,  # noqa: F401
                         in_turn, level)
from test_collab_app_advertise import APP, app, link  # noqa: F401


def waiting_side(d, gate, text):
    """A side adapter for any target that holds its turn until `gate` (or a
    cancel), under the caller it is told and the agent's approval."""
    built = []

    def side_adapter(p, caller=None):
        a = SideAgent([text], wait=gate)
        a.name = "claude"
        a.caller = caller
        a.app_fingerprint = (p.spec or {}).get("fingerprint", "")
        built.append(a)
        return a
    d.side_adapter = side_adapter
    return built


@pytest.mark.parametrize("target", [APP, "sora"])
def test_a_lock_ends_a_question_being_answered(app, target):
    """Mutation: drop `or getattr(d, "locked", False)` from `_ask`'s watcher
    and the side turn runs on behind the lock until its gate."""
    d = app
    link(d)
    gate = threading.Event()
    built = waiting_side(d, gate, "LOCKMARK answer")
    box = []
    ready = threading.Event()

    def run():
        with in_turn(d, "main"):
            ready.set()
            box.append(call(d, "main", "ask_agent",
                            {"to": target, "question": f"q {CALL_MARK}"}, wait=20.0))
    t = threading.Thread(target=run, daemon=True)
    t.start()
    ready.wait(5)
    assert _until(lambda: built and built[0].sent), "the side turn started"
    try:
        d.locked = True
        assert _until(lambda: built[0].cancelled, 2.0), "cut at the lock, not at its end"
        t.join(10)
        assert box and not box[0]["ok"], box
        assert "LOCKMARK" not in box[0]["text"] and "locked" in box[0]["text"]
        ask = next(x for x in reversed(d.collab.board.snapshot()) if x.kind == "ask")
        assert ask.state == "cancelled" and ask.code == "locked"
        assert target not in d.collab.side
    finally:
        d.locked = False
        gate.set()


# --- fix round 2: the same atomic checks on the question path -----------------------------

def _ask_now(d, target=APP):
    box = []

    def run():
        with in_turn(d, "main"):
            box.append(call(d, "main", "ask_agent",
                            {"to": target, "question": f"q {CALL_MARK}"}, wait=20.0))
    t = threading.Thread(target=run, daemon=True)
    t.start()
    t.join(15)
    return box[0]


def test_a_lock_while_the_origin_is_written_asks_nothing(app, monkeypatch):
    """Item 4, Codex's case: the lock lands as the origin is written and
    the side would answer at once; the watcher is asleep. Mutation: drop
    the check before the send."""
    import collab
    d = app
    link(d)
    monkeypatch.setattr(collab, "ASK_WATCH_TICK_S", 30.0)
    gate = threading.Event()
    gate.set()
    built = waiting_side(d, gate, "LOCKMARK answer")
    real = collab.write_origin

    def wrapped(*a, **k):
        real(*a, **k)
        d.locked = True
    monkeypatch.setattr(collab, "write_origin", wrapped)
    try:
        got = _ask_now(d)
    finally:
        d.locked = False
    assert not got["ok"] and "LOCKMARK" not in got["text"] and "locked" in got["text"], got
    assert built and built[0].sent == [], "nothing was asked"
    ask = next(x for x in reversed(d.collab.board.snapshot()) if x.kind == "ask")
    assert ask.state == "cancelled" and ask.code == "locked"


@pytest.mark.parametrize("how", ["lock", "signal stop"])
def test_a_lock_as_the_answer_ends_keeps_no_answer(app, monkeypatch, how):
    """Item 4, before the answer is kept. Mutation: drop the check before
    the answer is recorded."""
    import collab
    d = app
    link(d)
    monkeypatch.setattr(collab, "ASK_WATCH_TICK_S", 30.0)

    class LocksAtTheEnd(SideAgent):
        def send(self, text, session_id=None):
            yield from super().send(text, session_id)
            if how == "lock":
                d.locked = True
            else:
                d.collab._stop_requested = True

    def side_adapter(p, caller=None):
        a = LocksAtTheEnd(["LOCKMARK answer"])
        a.name, a.caller = "claude", caller
        a.app_fingerprint = (p.spec or {}).get("fingerprint", "")
        return a
    d.side_adapter = side_adapter
    try:
        got = _ask_now(d)
    finally:
        d.locked = False
        d.collab._stop_requested = False
    assert not got["ok"] and "LOCKMARK" not in got["text"], got
    ask = next(x for x in reversed(d.collab.board.snapshot()) if x.kind == "ask")
    assert ask.state == "cancelled", ask.state


def test_a_questions_cleanup_leaves_another_tasks_origin(app):
    """Item 5. Mutation: clear the origin whoever it names."""
    import collab
    d = app
    link(d)
    gate = threading.Event()
    built = waiting_side(d, gate, "answer")
    box = []

    def run():
        with in_turn(d, "main"):
            box.append(call(d, "main", "ask_agent", {"to": APP, "question": "q"}, wait=20.0))
    th = threading.Thread(target=run, daemon=True)
    th.start()
    assert _until(lambda: built and built[0].sent)
    other = collab.Task(id="e" * 16, kind="delegate", frm="sora", to=APP, chain=["sora"])
    collab.write_origin(APP, other, {"sora": "Sora"}, d.collab.root)
    gate.set()
    th.join(10)
    assert box and box[0]["ok"], box
    assert (collab.read_origin(APP, d.collab.root) or [{}])[0].get("id") == "sora"


def test_a_question_frees_its_turn_after_clearing_its_origin(app, monkeypatch):
    """Freeing the turn waits until the origin is cleared."""
    import collab
    d = app
    link(d)
    gate = threading.Event()
    gate.set()
    waiting_side(d, gate, "answer")
    held = []
    real = collab.clear_origin

    def clear(agent, root=None):
        held.append(APP in d.collab.side)
        return real(agent, root)
    monkeypatch.setattr(collab, "clear_origin", clear)
    assert _ask_now(d)["ok"]
    assert held == [True], held
    assert APP not in d.collab.side


@pytest.mark.parametrize("quiet", ["locked", "yielded"])
def test_a_queued_question_is_refused_as_soon_as_speech_is_blocked(crew, monkeypatch, quiet):
    import collab

    d = crew
    rt = d.collab
    rt.board.add(collab.Task(id="a" * 16, kind="ask", frm="hazel", to="sora"))
    task, _ = rt.board.add(collab.Task(id="b" * 16, kind="ask", frm="main", to="sora",
                                      frm_label="Theo", to_label="Sora"))
    now = collab.time.monotonic()
    sleeps = []

    def wait(seconds):
        nonlocal now
        sleeps.append(seconds)
        setattr(d, quiet, True)
        now += collab.QUESTION_TIMEOUT_S + 1

    monkeypatch.setattr(collab.time, "monotonic", lambda: now)
    monkeypatch.setattr(collab.time, "sleep", wait)
    with in_turn(d, "main") as p:
        ok, text = rt._ask(p, task, "question", "", p.turn_id)
    assert not ok and "locked" in text
    assert task.code == "locked" and task.state == "refused"
    assert sleeps == [0.25] and "sora" not in rt.side


@pytest.mark.parametrize("stuck", [False, True])
def test_a_failed_origin_write_cleans_up_the_question(crew, monkeypatch, stuck):
    import collab

    d = crew
    d.fresh_config = lambda: d.cfg
    d.adapter_stale = lambda p, cfg: False
    level(d, "main", "allow")
    built = waiting_side(d, threading.Event(), "answer")
    real = collab.write_origin

    def broken_cancel():
        raise RuntimeError("broken cancel")

    def fail(agent, task, labels, root):
        real(agent, task, labels, root)
        if stuck:
            monkeypatch.setattr(built[0], "cancel", broken_cancel)
        raise OSError("disk full")

    monkeypatch.setattr(collab, "write_origin", fail)
    with in_turn(d, "main") as p:
        ok, text = d.collab._act("ask_agent", {"to": "sora", "question": "x"}, p, p.turn_id)
    assert not ok and "couldn't start" in text
    task, = d.collab.board.snapshot()
    assert task.state == "failed" and task.code == "failed"
    assert not built[0].sent
    assert collab.read_origin("sora", d.collab.root) is None
    if stuck:
        assert d.collab.side["sora"] == (task, built[0])
        assert not d.collab._stuck["sora"]["owner"]
    else:
        assert built[0]._stop.is_set() and "sora" not in d.collab.side


def test_a_questions_text_is_bounded_before_it_is_cut(app, monkeypatch):
    """Item 7, the question path. Mutation: keep every line whole."""
    import collab
    d = app
    link(d)
    monkeypatch.setattr(collab, "TURN_TEXT_MAX", 30)
    gate = threading.Event()
    gate.set()
    waiting_side(d, gate, "Q" * 100)
    got = _ask_now(d)
    assert got["ok"] and 0 < got["text"].count("Q") <= 30, got
