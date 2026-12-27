"""A stop is never lost, whichever side of a turn's start it lands on.

`dispatch()` clears an agent's stop flag and starts its thread; `answer()`,
on that thread, used to clear it again. A stop in between was wiped: the
turn ran on, and a delegated task that had been stopped said "completed".

Nothing here depends on timing: the thread is held at its first line until
the stop has landed (`at_the_start`), or the stop lands from inside a call
the code under test makes.
"""
from __future__ import annotations

import threading

import pytest

from test_announce import bg, deliver, room, said  # noqa: F401
from test_collab import (_idle, _release, _until, agents, call, crew,  # noqa: F401
                         in_turn, last_task, links, m27, quarantine,
                         set_agent)


def at_the_start(d, monkeypatch):
    """Hold every turn's thread before its first line; the returned event
    lets it go."""
    go, real = threading.Event(), d._turn

    def held(*a, **k):
        assert go.wait(10)
        real(*a, **k)
    monkeypatch.setattr(d, "_turn", held)
    return go


def _task_at_the_start(d):
    """Theo's task for Sora, active, its thread not yet running a line."""
    with in_turn(d, "main"):
        assert call(d, "main", "delegate", {"to": "sora", "task": "x",
                                            "report_back": True})["ok"]
        _release(d)
    assert d.crew["sora"].busy and last_task(d).state == "active"


def _stop_key(d):
    d._on_interrupt()


def _own_stop(d):
    d.stop_agent(d.crew["sora"])


def _task_cancelled(d):
    assert d.collab.cancel(last_task(d).id)


def _link_deleted(d):
    links(d, [])
    d.collab.sweep()


def _quarantined(d):
    quarantine(d, ["sora"])
    d.collab.sweep()


def _switched_off(d):
    set_agent(d, "sora", enabled=False)
    d.reconcile_crew()


@pytest.mark.parametrize("stop", [_stop_key, _own_stop, _task_cancelled, _link_deleted,
                                  _quarantined, _switched_off])
def test_a_task_stopped_as_its_turn_starts_is_stopped(m27, monkeypatch, stop):
    d = m27
    go = at_the_start(d, monkeypatch)
    _task_at_the_start(d)
    stop(d)
    go.set()
    _idle(d)
    assert last_task(d).state == "cancelled"
    assert d.crew["sora"].agent.sent == [], "a stopped turn sends nothing"
    assert d.announced == []


def _lock(d):
    d.apply_lock_command("lock")


def _lock_and_unlock(d):
    d.apply_lock_command("lock")
    d.apply_lock_command("unlock")


@pytest.mark.parametrize("stop", [_stop_key, _own_stop, _lock, _lock_and_unlock])
def test_a_persons_turn_stopped_as_it_starts_sends_nothing(crew, monkeypatch, stop):
    go = at_the_start(crew, monkeypatch)
    sora = crew.crew["sora"]
    assert crew.dispatch(sora, "do it", {"transcript": "do it"})
    stop(crew)
    go.set()
    _idle(crew)
    assert sora.agent.sent == [] and not sora.follow_up


def test_a_task_goes_on_through_a_lock_at_its_start(m27, monkeypatch):
    """The lock keeps a task's turn, at its start as later."""
    d = m27
    go = at_the_start(d, monkeypatch)
    _task_at_the_start(d)
    _lock(d)
    go.set()
    _idle(d)
    assert last_task(d).state == "completed"


def test_the_stop_key_inside_dispatch_stops_the_turn_it_starts(crew, monkeypatch):
    """The key's handler runs between two lines of dispatch(), after the
    flag was cleared and before there is a thread to call busy."""
    sora, real = crew.crew["sora"], crew.collab.works_quietly
    go = at_the_start(crew, monkeypatch)

    def pressed(p):
        crew.collab.works_quietly = real
        crew._on_interrupt()
        return real(p)
    crew.collab.works_quietly = pressed
    assert crew.dispatch(sora, "do it", {"transcript": "do it"})
    go.set()
    _idle(crew)
    assert sora.agent.sent == []


def test_a_stop_just_before_the_send_starts_nothing(crew, monkeypatch):
    sora, real = crew.crew["sora"], crew.collab.deliveries

    def stopped(p):
        crew.stop_agent(p)
        return real(p)
    monkeypatch.setattr(crew.collab, "deliveries", stopped)
    crew.dispatch(sora, "do it", {"transcript": "do it"})
    _idle(crew)
    assert sora.agent.sent == []


class Starting:
    """An adapter whose process is being started when the stop lands: its
    cancel() finds nothing to kill then, as a CLI's does."""

    name, remembers, levels = "codex", True, ("ask",)

    def __init__(self, d, p):
        self.d, self.p = d, p
        self.up, self.killed, self.ran_on = False, threading.Event(), False

    def send(self, text, session_id=None):
        self.d.stop_agent(self.p)       # no process yet
        self.up = True
        self.ran_on = not self.killed.wait(5)
        return
        yield

    def cancel(self):
        if self.up:
            self.killed.set()

    def posture(self, level):
        return level

    def prepare(self, *a, **k):
        pass


def test_a_stop_before_the_process_exists_still_ends_it(crew):
    sora = crew.crew["sora"]
    sora.agent = Starting(crew, sora)
    assert crew.dispatch(sora, "do it", {"transcript": "do it"})
    assert _until(lambda: not sora.busy, 8.0)
    assert not sora.agent.ran_on


def test_a_stop_before_a_typed_turn_is_sent_with_one_agent(daemon, monkeypatch):
    """One agent answers on the run loop: a stop after the flag was cleared
    and before answer() was wiped the same way."""
    from test_crew import SlowAgent
    d = daemon
    d.enabled, d.locked, d.yielded, d.pipe = True, False, False, None
    d.agent = SlowAgent(["Hello."])
    d._interrupt.set()                  # left over from the turn before
    monkeypatch.setattr(d, "voice_command", lambda *a, **k: False)
    d.handle_typed("main", "do it", crew=False)
    assert len(d.agent.sent) == 1, "a stop for the last turn is not this one's"
    monkeypatch.setattr(d, "voice_command", lambda *a, **k: d._interrupt.set())
    d.handle_typed("main", "do it", crew=False)
    assert len(d.agent.sent) == 1


# --- a stop for the turn before is not the next one's -------------------------

def test_a_stop_for_the_turn_before_does_not_reach_the_next(crew):
    sora = crew.crew["sora"]
    gate = sora.agent.wait = threading.Event()
    crew.dispatch(sora, "first", {"transcript": "first"})
    assert _until(lambda: sora.agent.sent)
    crew._on_interrupt()
    gate.set()
    _idle(crew)
    sora.agent.wait = None
    crew.dispatch(sora, "second", {"transcript": "second"})
    _idle(crew)
    assert len(sora.agent.sent) == 2 and sora.last["reply"] == "Sora here."


def test_a_cancel_from_another_thread_ends_before_the_next_turn_can_start(m27):
    """An agent's cancel_task runs on the listener's thread. While it stops
    the task's turn, that turn cannot end and make room for the next one,
    which the rest of the stop would then hit."""
    d, sora = m27, m27.crew["sora"]
    gate = sora.agent.wait = threading.Event()
    _task_at_the_start(d)
    assert _until(lambda: sora.agent.sent)
    stopping, finish, real = threading.Event(), threading.Event(), sora.agent.cancel

    def slow_cancel():
        if threading.current_thread() is canceller:
            stopping.set()
            finish.wait(10)
        real()
    sora.agent.cancel = slow_cancel
    canceller = threading.Thread(target=d.collab.cancel, args=(last_task(d).id,), daemon=True)
    canceller.start()
    assert stopping.wait(5)
    gate.set()
    sora.thread.join(1.0)
    still = sora.busy
    finish.set()
    canceller.join(5)
    _idle(d)
    assert still, "the turn ended under a stop still being carried out"
    assert last_task(d).state == "cancelled"


def test_a_capture_opening_leaves_a_stopped_turn_stopped(crew, monkeypatch):
    """Her name said while her stopped turn has not yet run a line: opening
    the capture cleared the flag, and the stopped turn ran."""
    go = at_the_start(crew, monkeypatch)
    sora = crew.crew["sora"]
    crew.dispatch(sora, "do it", {"transcript": "do it"})
    crew.stop_agent(sora)
    with crew._as(sora):
        crew._capture_opens(sora)
    go.set()
    _idle(crew)
    assert sora.agent.sent == []
    # What was said in that capture is a fresh request, not a stopped one,
    # and the old flag silences nothing said about it.
    assert crew._stopped_since_capture(sora, sora.interrupt) is False
    assert not sora.interrupt.is_set()


def test_a_stop_during_that_capture_still_counts(crew, monkeypatch):
    go = at_the_start(crew, monkeypatch)
    sora = crew.crew["sora"]
    crew.dispatch(sora, "do it", {"transcript": "do it"})
    crew.stop_agent(sora)
    with crew._as(sora):
        crew._capture_opens(sora)
    crew._on_interrupt()
    go.set()
    _idle(crew)
    assert crew._stopped_since_capture(sora, sora.interrupt) is True


# --- a line said unprompted ---------------------------------------------------

@pytest.mark.parametrize("stop", [_stop_key, _own_stop])
def test_a_line_stopped_as_it_starts_is_not_said(room, monkeypatch, stop):  # noqa: F811
    d = room
    go, real = threading.Event(), d._announce_beside

    def held(*a):
        assert go.wait(10)
        real(*a)
    monkeypatch.setattr(d, "_announce_beside", held)
    d.announce_event(bg(agent="sora", label="Sora", text="Done."))
    d.deliver_announcements()
    assert d._announcing is d.crew["sora"]
    stop(d)
    go.set()
    assert _until(lambda: d._announcing is None)
    assert said(d) == []


def test_a_held_line_is_said_after_an_unlock_left_the_flag(crew):
    """An unlock leaves a turn still ending its stop; words held for the
    same agent are said all the same once that turn is over."""
    sora = crew.crew["sora"]
    crew.collab.hold(sora, "The build passed.")
    sora.interrupt.set()
    crew.collab.tick()
    assert ("sora", "say", "The build passed.") in crew.log
