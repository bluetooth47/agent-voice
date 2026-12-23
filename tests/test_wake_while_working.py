"""The wake word stops a turn that is still working.

Reported from use: talking while the agent was thinking or running tools did
nothing until the reply started, and then stopped it. Nothing read the
microphone while the agent worked, so what was said waited in the queue and
the first thing to read it was the barge watch inside the first sentence.

Asked for in this shape: while it works, only the wake word stops it --
ordinary talk does not, since it may be meant for someone else in the room --
and while it is speaking, talking over it on a headset still does.

Nothing here needs numpy or a microphone: the wake word is a stub that fires
on a chosen frame, and the agent is one that works until it is cancelled.
"""
from __future__ import annotations

import queue
import threading
import time
import types

import pytest


def frame(n: int) -> bytes:
    return bytes([n]) * 6400


class StubWake:
    """Pipeline-shaped where the watch touches it: fires on chosen frames."""

    conversation = False

    def __init__(self, fire_on=()):
        self.fire_on = set(fire_on)
        self.fed: list[bytes] = []

    def feed_wake(self, pcm, level):
        self.fed.append(pcm)
        return pcm in self.fire_on


class WorkingAgent:
    """Busy until cancelled, like a turn running a long tool."""

    name = "stub"

    def __init__(self, then=()):
        self.cancelled = False
        self._stop = threading.Event()
        self.then = list(then)

    def send(self, text, session_id=None):
        from adapters.base import Chunk
        for t in self.then:
            yield Chunk(text=t, session_id="s1")
        # Bounded, so a watch that never fires fails the test, not the run.
        self._stop.wait(3.0)
        return

    def cancel(self) -> None:
        self.cancelled = True
        self._stop.set()

    def prepare(self, *a, **k):
        pass


@pytest.fixture
def working(daemon, monkeypatch):
    # The level goes through frame_db, which needs numpy; the bare runner has
    # none, and the watch would stop at the first frame. The stdlib twin is
    # asserted equal to it in test_states wherever numpy exists.
    import wake_listen
    from test_states import _rms_db
    monkeypatch.setattr(wake_listen, "frame_db", _rms_db)
    daemon.enabled, daemon.locked, daemon.yielded = True, False, False
    daemon._frames = queue.Queue()
    daemon.poll_session = lambda: None
    return daemon


def _until(cond, timeout=2.0):
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.01)
    return False


class TestWhileItWorks:
    def test_the_wake_word_stops_it_and_keeps_what_follows(self, working):
        for n in range(1, 6):
            working._frames.put(frame(n))
        working.pipe = StubWake(fire_on={frame(3)})
        working.agent = WorkingAgent()

        t0 = time.time()
        working.answer("refactor the whole thing", {})

        assert time.time() - t0 < 2.0, "the turn ran to its end regardless"
        assert working.agent.cancelled, "the agent went on working"
        assert working.pipe.fed == [frame(1), frame(2), frame(3)]
        assert [working._frames.get_nowait() for _ in range(2)] == \
            [frame(4), frame(5)], "what was said after the wake word was lost"
        assert working.take_wake() is True
        assert working.take_wake() is False, "taken once"
        assert not working.arm_follow_up()

    def test_ordinary_talk_does_not(self, working):
        for n in range(1, 4):
            working._frames.put(frame(n))
        working.pipe = StubWake(fire_on=())
        agent = WorkingAgent()
        working.agent = agent

        done = threading.Thread(target=working.answer, args=("hi", {}))
        done.start()
        assert _until(lambda: len(working.pipe.fed) == 3), \
            "the wake word was not listened for while it worked"
        assert not agent.cancelled
        agent.cancel()
        done.join(2.0)
        assert working.take_wake() is False

    def test_not_while_it_is_speaking(self, working):
        """Then the microphone holds our own voice, and on a headset it is
        barge-in's to read."""
        working.pipe = StubWake(fire_on={frame(9)})
        seen_during: list[int] = []

        class Speaker:
            name = "stub"

            def say(self, text, watch=None):
                working._frames.put(frame(9))
                time.sleep(0.2)                 # four of the watch's polls
                seen_during.append(working._frames.qsize())

            def cancel(self):
                pass

        working.speaker = Speaker()
        working.agent = WorkingAgent(then=["Here is a sentence. "])
        threading.Timer(0.6, working.agent.cancel).start()

        working.answer("talk to me", {})

        assert seen_during == [1], "the wake watch read the speaker's frame"
        assert frame(9) not in working.pipe.fed
        assert working.take_wake() is False

    def test_not_in_the_deaf_tail_after_a_sentence(self, working):
        working._deaf_until = time.time() + 30
        working._frames.put(frame(9))
        working.pipe = StubWake(fire_on={frame(9)})
        working.agent = WorkingAgent()
        threading.Timer(0.3, working.agent.cancel).start()

        working.answer("hi", {})

        assert working.pipe.fed == [], "reverb of our own voice was fed"
        assert working.take_wake() is False

    def test_not_after_barge_in_has_stopped_it(self, working):
        """The rest of what they said over the reply belongs to the run
        loop; the watch must not swallow it."""
        working.pipe = StubWake()
        stop = threading.Event()
        working._interrupt.set()
        working._frames.put(frame(1))
        t = threading.Thread(target=working._wake_watch_until, args=(stop,))
        t.start()
        time.sleep(0.2)
        stop.set()
        t.join(1.0)
        assert working._frames.qsize() == 1
        assert working.pipe.fed == []

    def test_a_lock_drops_it(self, working):
        working._woke = True
        working._frames.put(frame(2))
        working.locked = True
        working.deafen(0)
        assert working._frames.qsize() == 0
        assert working.take_wake() is False, \
            "words from before a lock were carried into a turn after it"

    def test_deafen_keeps_the_queue_after_it(self, working):
        working._woke = True
        working._frames.put(frame(2))
        working.deafen(350)
        assert working._frames.qsize() == 1
        assert working._deaf_until == 0.0

    def test_a_new_turn_forgets_a_stale_one(self, working):
        working._woke = True
        working.agent = None
        working.speaker = None
        working.answer("hello", {})
        assert working._woke is False

    def test_no_microphone_no_thread(self, working):
        working._frames = None
        working.pipe = types.SimpleNamespace(conversation=False)
        before = threading.active_count()
        with working._hearing_wake():
            assert threading.active_count() == before


def test_the_run_loop_opens_the_next_turn(daemon, monkeypatch):
    """Driven through the real frame loop. The fake wake word fires once
    only, so a second turn reaching the agent can only have come from the
    capture the mid-turn wake opened."""
    from test_states import _drive_one_turn

    loud = b"\x00\x40" * 3200

    def on_answer(n, text):
        if n == 1:
            # What the wake watch does when it fires, then what the person
            # says after "computer".
            daemon._woke = True
            daemon._interrupt.set()
            while True:
                try:
                    daemon._frames.get_nowait()
                except queue.Empty:
                    break
            daemon._frames.put(loud)
            daemon._frames.put(loud)
            return False
        return True

    sent = _drive_one_turn(daemon, monkeypatch, "actually make it Tuesday",
                           on_answer=on_answer)
    assert sent == ["actually make it Tuesday"] * 2


# --- multi-agent M9: naming an agent on a task does not stop the task ----------
#
# D11, F23, review finding 8. B (Hazel) is doing a task for A (Theo); the
# wake engine hears Hazel and a request follows. The task runs on, the
# request waits in Hazel's one slot with a "next" mark on her card, and the
# run loop starts it -- on its own thread -- once the task's thread has
# ended, after fresh checks. Driven through the real frame loop
# (tests/frame_loop.py), one spoken turn per capture.

import frame_loop  # noqa: E402


class _Gated:
    """Works until its gate opens (or it is cancelled); records each prompt."""

    name = "claude"
    remembers = True
    levels = ("ask", "edits", "trusted")

    def __init__(self):
        self.sent: list[str] = []
        self.cancelled = 0
        self.gate = threading.Event()
        self.working = threading.Event()

    def send(self, text, session_id=None):
        from adapters.base import Chunk
        self.sent.append(text)
        self.working.set()
        self.gate.wait(10)
        yield Chunk(text="Done. ", session_id="s-1")

    def posture(self, level):
        return level

    def cancel(self):
        self.cancelled += 1
        self.gate.set()

    def prepare(self, *a, **k):
        pass


class _Voice:
    name = "stub"

    def __init__(self):
        self.said: list[str] = []
        self.cancelled = 0

    def say(self, text, watch=None):
        self.said.append(text)
        self.last_outcome = "completed"
        return 0.0

    def cancel(self):
        self.cancelled += 1


@pytest.fixture
def m9(daemon, tmp_path):
    """Theo (main) and Hazel, linked both ways. Every dispatch is recorded
    with the thread it ran on and whether Hazel was busy at that moment."""
    import collab
    import crew_links
    from crew import Persona
    d = daemon
    specs = [{"id": "hazel", "name": "hazel", "label": "Hazel", "agent": "claude",
              "level": "ask"}]
    d.cfg._values.update(voiceAgents=specs, mainName="Theo",
                         crewLinks=crew_links.everyone(["main", "hazel"]))
    d.enabled, d.locked, d.yielded = True, False, False
    d._main.name, d._main.label = "theo", "Theo"
    d._main.agent, d._main.speaker = _Gated(), _Voice()
    hazel = d.crew["hazel"] = Persona("hazel", specs[0])
    hazel.agent, hazel.speaker = _Gated(), _Voice()
    d.catch_up_flags = lambda p: True
    d.catch_up_one = lambda p: None
    d.collab = collab.Runtime(d, root=tmp_path / "crew")
    d.pipe = type("P", (), {"conversation": False})()   # a drive brings its own
    d.real_dispatch = d.dispatch
    d.dispatches = []

    def dispatch(p, text, last, clock=None, typed=False, command=None):
        d.dispatches.append((p.label, text, threading.current_thread(), p.busy))
        return d.real_dispatch(p, text, last, clock, typed=typed, command=command)
    d.dispatch = dispatch
    yield d
    for p in d.personas():
        p.agent.gate.set()
    for p in d.personas():
        if p.thread is not None:
            p.thread.join(5)


def _start_task(d, p, kind="delegate"):
    """`p` on a delegated task for Theo, as collab.start leaves it: the
    task active and bound, its turn running (and held open by the gate)."""
    import collab
    t = collab.Task(id=collab.new_id(), kind=kind, frm="main", to=p.id,
                    entry="agent", frm_label="Theo", to_label=p.label,
                    # Admitted under the strictest level, so the crew sweep
                    # each poll runs finds nothing stricter since.
                    level="ask")
    d.collab.board.add(t)
    assert d.collab.board.move(t.id, "active")
    p.task, p.task_heard = t, "(task from Theo)"
    assert d.real_dispatch(p, "Go ahead.", {"transcript": "", "reply": ""})
    assert p.agent.working.wait(5)
    d.dispatches.clear()
    return t


def _pipe(*said, wakes=(1,)):
    texts = list(said)

    class Pipe(frame_loop.Pipe):
        def new_utterance(self, names=()):
            self.said = texts.pop(0) if len(texts) > 1 else texts[0]
            return super().new_utterance(names)
    pipe = Pipe(feed_wake=frame_loop.wake_on(*wakes))
    pipe.names, pipe.conversation, pipe.heard_phrase = ("theo", "hazel"), False, "hazel"
    return pipe


CAPTURE = [frame_loop.LOUD] * 3 + [frame_loop.QUIET] * 6


def _end_task(d, p, then=()):
    """An action: the task's turn finishes and its thread exits, then each
    of `then` runs -- all before the run loop's next drain. Run between two
    frames, as a real thread ends: a script action runs inside the loop's
    frame read, under the microphone's lock, which the turn's last steps
    (its floor) need, so the lock is let go while the thread finishes."""
    def act():
        p.agent.gate.set()
        d._mic_lock.release()
        try:
            p.thread.join(5)
        finally:
            d._mic_lock.acquire()
        assert not p.busy
        for f in then:
            f()
    return act


def _started(d):
    """The dispatches that started a turn: Hazel was free when it ran."""
    return [(who, text, thread) for who, text, thread, busy in d.dispatches if not busy]


def _marks(payload, agent):
    return [m for c in payload.get("cards", []) if c["id"] == agent for m in c["marks"]]


def test_a_task_runs_on_and_the_request_waits_for_it(m9, monkeypatch):
    """Mutations, each seen red: restore the unconditional `p.stop()` in
    `_woken` (the task is cancelled), and call `dispatch()` from `_turn`'s
    finally instead of the drain (it runs on the task's thread)."""
    d = m9
    hazel = d.crew["hazel"]
    task = _start_task(d, hazel)
    task_thread = hazel.thread
    loop_thread = threading.current_thread()
    seen = {}

    def while_it_works():
        seen["busy"] = hazel.busy
        seen["state"] = task.state
        seen["stopped"] = (hazel.interrupt.is_set(), hazel.agent.cancelled)
        seen["waiting"] = hazel.next_request is not None
    items = (CAPTURE + [while_it_works] + [frame_loop.QUIET] * 2
             + [_end_task(d, hazel)] + [frame_loop.QUIET] * 3 + [frame_loop.stop()])
    payloads, _ = frame_loop.drive(d, monkeypatch, items, pipe=_pipe("what time is it"))
    hazel.thread.join(5)

    assert seen == {"busy": True, "state": "active", "stopped": (False, 0), "waiting": True}
    assert any({"kind": "next", "other": "Theo"} in _marks(p, "hazel") for _, p in payloads), \
        "no next mark was published"
    assert _started(d) == [("Hazel", "what time is it", loop_thread)], d.dispatches
    assert _started(d)[0][2] is not task_thread
    assert task.state == "completed", "the task did not finish as itself"
    assert hazel.agent.sent[-1] == "what time is it"
    assert hazel.next_request is None
    assert not any(m["kind"] == "next" for m in _marks(payloads[-1][1], "hazel"))


def test_its_own_conversation_turn_is_still_replaced(m9, monkeypatch):
    d = m9
    hazel = d.crew["hazel"]
    assert d.real_dispatch(hazel, "her own thing", {"transcript": "her own thing"})
    assert hazel.agent.working.wait(5)
    d.dispatches.clear()
    items = CAPTURE + [frame_loop.QUIET] * 2 + [frame_loop.stop()]
    frame_loop.drive(d, monkeypatch, items, pipe=_pipe("what time is it"))
    hazel.thread.join(5)
    assert hazel.agent.cancelled >= 1, "her own turn was not stopped"
    assert hazel.next_request is None
    assert hazel.agent.sent == ["her own thing", "what time is it"]


def test_two_requests_while_it_works_start_only_the_newer_once(m9, monkeypatch):
    d = m9
    hazel = d.crew["hazel"]
    _start_task(d, hazel)
    loop_thread = threading.current_thread()
    # Wake-phase frames are counted over every frame fed to the engine: the
    # first capture's wake is frame 1, the second's the third fed after it.
    items = (CAPTURE + [frame_loop.QUIET, frame_loop.QUIET] + CAPTURE
             + [frame_loop.QUIET] * 2 + [_end_task(d, hazel)] + [frame_loop.QUIET] * 6
             + [frame_loop.stop()])
    frame_loop.drive(d, monkeypatch, items,
                     pipe=_pipe("what time is it", "the date instead", wakes=(1, 3)))
    hazel.thread.join(5)
    queued = [text for who, text, _t, busy in d.dispatches if busy]
    assert queued == ["what time is it", "the date instead"], d.dispatches
    assert _started(d) == [("Hazel", "the date instead", loop_thread)]
    assert hazel.agent.sent[1:] == ["the date instead"]


LOCK_RACE = [frame_loop.command("lock")]


@pytest.mark.parametrize("race", [
    [frame_loop.command("stop-agent hazel")],
    LOCK_RACE,
], ids=["NAME-stop", "lock"])
def test_a_stop_or_lock_after_the_task_ends_and_before_the_drain_starts_nothing(
        m9, monkeypatch, race):
    """The two races of finding 8: the task's thread has exited, and before
    the run loop drains, "Hazel, stop" (her card's Stop runs the same
    `stop-agent`) or a lock lands. Nothing is started -- and, for the lock,
    nothing on the unlock either. Mutation, seen red: drop the drop in
    `stop_agent` / the lock transition and keep only the drain's checks
    for the stop, which then starts the request."""
    d = m9
    hazel = d.crew["hazel"]
    _start_task(d, hazel)
    items = (CAPTURE + [frame_loop.QUIET] * 2 + [_end_task(d, hazel, then=race)]
             + [frame_loop.QUIET] * 4 + [frame_loop.stop()])
    frame_loop.drive(d, monkeypatch, items, pipe=_pipe("what time is it"))
    assert _started(d) == [], d.dispatches
    # The lock's silence() drains the scripted queue (one spoken turn per
    # drive), so the unlock is given here, after the drive, and the run
    # loop's drain and tick are run as it would run them next.
    if race is LOCK_RACE:
        assert d.locked
        d.apply_lock_command("unlock")
        assert not d.locked
    d.drain_waiting()
    d.collab.tick()
    assert _started(d) == [], d.dispatches
    assert hazel.next_request is None
    assert hazel.agent.sent == ["Go ahead."]
    assert not hazel.busy


def test_the_journal_names_the_agent_and_never_the_request(m9, monkeypatch, capsys):
    d = m9
    hazel = d.crew["hazel"]
    _start_task(d, hazel)
    d.cfg._values["logSpeech"] = False
    secret = "the combination is four four two"
    items = (CAPTURE + [frame_loop.QUIET] * 2 + [_end_task(d, hazel)]
             + [frame_loop.QUIET] * 3 + [frame_loop.stop()])
    frame_loop.drive(d, monkeypatch, items, pipe=_pipe(secret))
    out = capsys.readouterr()
    assert "this waits for it" in out.out and "Hazel" in out.out
    assert "combination" not in out.out + out.err
    assert "combination" not in repr(hazel.next_request)


@pytest.mark.parametrize("unlock_first", [False, True], ids=["ends-locked", "unlocked-first"])
def test_a_request_filed_as_the_screen_locks_never_starts(m9, monkeypatch, unlock_first):
    """M9 review: the session watcher finds the screen locked while the run
    loop is transcribing "Hazel, ...". silence() spares her task, and _send
    files the request after the lock's own drop. It was heard before the
    lock, so it starts neither behind it nor after the unlock -- whether her
    task ends while locked or after. Mutation, seen red: the drain's lock
    check removed (`self.locked or waiting.asked_at <= _locked_at`)."""
    import wake_listen
    d = m9
    hazel = d.crew["hazel"]
    _start_task(d, hazel)
    screen = {"locked": False}
    monkeypatch.setattr(wake_listen, "session_locked", lambda: screen["locked"])

    class Pipe(frame_loop.Pipe):
        def new_utterance(self, names=()):
            u = super().new_utterance(names)
            finish = u.finish

            def locks_while_transcribing():
                screen["locked"] = True
                t = threading.Thread(target=d.reconcile_lock)  # as the watcher does
                t.start()
                t.join(5)
                return finish()
            u.finish = locks_while_transcribing
            return u
    pipe = Pipe("what time is it", feed_wake=frame_loop.wake_on(1))
    pipe.names, pipe.conversation, pipe.heard_phrase = ("theo", "hazel"), False, "hazel"
    filed = []
    real = d.real_dispatch

    def dispatch(p, text, last, clock=None, typed=False, command=None):
        filed.append((d.locked, p.next_request))
        return real(p, text, last, clock, typed=typed, command=command)
    d.real_dispatch = dispatch
    unlock = [lambda: screen.update(locked=False)] + [frame_loop.QUIET] * 12 \
        if unlock_first else []
    items = (CAPTURE + [frame_loop.QUIET] * 2 + unlock + [_end_task(d, hazel)]
             + [frame_loop.QUIET] * 4 + [frame_loop.stop()])
    frame_loop.drive(d, monkeypatch, items, pipe=pipe, keep=("reconcile_lock",))
    assert filed and filed[0][0] is True, "the request was not filed after the lock"
    assert d.locked is (not unlock_first)
    if not unlock_first:
        d.apply_lock_command("unlock")
    d.drain_waiting()
    d.collab.tick()
    assert _started(d) == [], d.dispatches
    assert hazel.next_request is None
    assert hazel.agent.sent == ["Go ahead."]


def test_a_pass_is_replaced_not_waited_behind(m9):
    """M9 review: a conversation the person passed to Hazel is theirs, so
    naming her during its first turn replaces that turn, as for any
    conversation turn. Mutation, seen red: `_on_task` back to any bound
    task (`p.task is not None`)."""
    d = m9
    hazel = d.crew["hazel"]
    _start_task(d, hazel, kind="pass")
    assert d.dispatch(hazel, "what time is it", {"transcript": "what time is it"})
    hazel.thread.join(5)
    assert hazel.next_request is None
    assert hazel.agent.cancelled >= 1, "the passed turn was not replaced"
    assert hazel.agent.sent == ["Go ahead.", "what time is it"]


def test_a_request_after_her_stop_is_a_fresh_one(m9):
    """M9 review: "Hazel, stop" and then "Hazel, ..." while her task's
    thread is still winding down. The new request starts once that turn
    has gone, rather than waiting behind a turn that is ending and being
    dropped with it. Mutation, seen red: `_waits_behind` without its
    interrupt check."""
    d = m9
    hazel = d.crew["hazel"]
    _start_task(d, hazel)
    winding = hazel.agent.gate
    hazel.agent.cancel = lambda: None           # the turn takes a moment to go
    d.stop_agent(hazel)
    assert hazel.busy and hazel.interrupt.is_set()
    threading.Timer(0.2, winding.set).start()
    assert d.dispatch(hazel, "what time is it", {"transcript": "what time is it"})
    assert hazel.next_request is None
    hazel.thread.join(5)
    assert hazel.agent.sent[-1] == "what time is it"


def _waiting_behind_ended_task(d, hazel, text="what time is it", clock=None):
    task = _start_task(d, hazel)
    assert d.real_dispatch(hazel, text, {"transcript": text}, clock)
    assert hazel.next_request is not None
    return task


def test_a_task_cancelled_under_a_waiting_request_says_why(m9):
    """M9 review: a request dropped by something the person did not do --
    here the task cancelled from the Collaboration list, which stops its
    turn -- says so on the HUD in fixed words, never the request's.
    Mutation, seen red: the drain's `_note_request_dropped` removed."""
    d = m9
    hazel = d.crew["hazel"]
    task = _waiting_behind_ended_task(d, hazel, "the combination is four four two")
    assert d.collab.cancel(task.id)
    hazel.thread.join(5)
    d.drain_waiting()
    assert _started(d) == []
    assert hazel.next_request is None
    note = d.wake_note_line()
    assert note == "Hazel's request was dropped — its task was cancelled"


@pytest.mark.parametrize("how", ["stop-agent", "full stop", "lock"])
def test_a_drop_the_person_caused_shows_no_note(m9, how):
    d = m9
    hazel = d.crew["hazel"]
    _waiting_behind_ended_task(d, hazel)
    if how == "stop-agent":
        d.stop_agent(hazel)
    elif how == "full stop":
        d.full_stop()
    else:
        d.apply_lock_command("lock")
    hazel.agent.gate.set()
    hazel.thread.join(5)
    d.drain_waiting()
    assert hazel.next_request is None and _started(d) == []
    assert d.wake_note_line() == ""


def test_a_lent_microphone_keeps_the_request_waiting(m9):
    """M9 review, D13: the microphone lent when the task ends does not drop
    the request. It waits, its mark with it, and starts through the same
    drain once the microphone is back. Mutation, seen red: the drain's
    `if self.yielded and not self.locked: continue` removed."""
    d = m9
    hazel = d.crew["hazel"]
    _waiting_behind_ended_task(d, hazel)
    d.yielded = True
    hazel.agent.gate.set()
    hazel.thread.join(5)
    d.drain_waiting()
    assert hazel.next_request is not None and _started(d) == []
    assert {"kind": "next", "other": "Theo"} in d._wait_marks()[id(hazel)]
    d.yielded = False
    d.drain_waiting()
    assert [(who, text) for who, text, _t in _started(d)] == [("Hazel", "what time is it")]
    hazel.thread.join(5)
    assert hazel.agent.sent[-1] == "what time is it"


def test_a_waiting_request_times_its_turn_from_when_it_starts(m9):
    """M9 review: the wait behind the task is not in the Overview's wake ->
    reply or reply times. Every moment on the clock moves on by the wait;
    durations and the turn's id do not. Mutation, seen red: the clock
    handed on as it was."""
    import wake_listen
    d = m9
    hazel = d.crew["hazel"]
    now = wake_listen.time.time()
    clock = {"woke": now - 3, "voice_end": now - 2, "endpoint": now - 1.5,
             "transcribed": now - 1, "whisper_ms": 12.0, "kind": "wake", "turn": "t-1"}
    _waiting_behind_ended_task(d, hazel, clock=dict(clock))
    hazel.next_request.stored_at = time.monotonic() - 30    # it waited half a minute
    hazel.agent.gate.set()
    hazel.thread.join(5)
    got = {}
    d.dispatch = lambda p, text, last, clock=None, **k: got.update(clock) or True
    d.drain_waiting()
    for k in ("woke", "voice_end", "endpoint", "transcribed"):
        assert abs(got[k] - (clock[k] + 30)) < 1.0, (k, got[k] - clock[k])
    assert got["whisper_ms"] == 12.0 and got["turn"] == "t-1" and got["kind"] == "wake"


def test_the_stop_key_while_a_waiting_request_starts_stops_it(m9):
    """M9 review: the stop key's handler runs on the run loop's thread,
    between any two lines, and stops only turns already busy. Forced here
    inside dispatch(), after the drain's own look and before the turn's
    thread exists: the turn it starts is stopped all the same. Mutation,
    seen red: the drain's check after dispatch() removed."""
    d = m9
    hazel = d.crew["hazel"]
    _waiting_behind_ended_task(d, hazel)
    hazel.agent.gate.set()
    hazel.thread.join(5)
    hazel.agent.gate.clear()
    d.catch_up_one = lambda p: d._on_interrupt()
    d.drain_waiting()
    assert hazel.interrupt.is_set(), "a turn started after the stop key runs on"
    hazel.thread.join(5)
    assert hazel.agent.cancelled >= 1


def test_a_request_starts_during_an_empty_follow_up_window(m9, monkeypatch):
    """The drain before the follow-up branch's tick: Hazel's task ends while
    a follow-up window is open for Theo and nobody speaks into it. Her
    request starts then, not when the window closes. Mutation, seen red:
    that drain removed."""
    d = m9
    hazel = d.crew["hazel"]
    _waiting_behind_ended_task(d, hazel)
    phases = []
    real = d.real_dispatch

    def dispatch(p, text, last, clock=None, typed=False, command=None):
        phases.append(d.state.current)
        return real(p, text, last, clock, typed=typed, command=command)
    d.real_dispatch = dispatch
    items = ([lambda: d.invite(d._main, why="test"), frame_loop.QUIET, frame_loop.QUIET]
             + [_end_task(d, hazel)] + [frame_loop.QUIET] * 3 + [frame_loop.stop()])
    frame_loop.drive(d, monkeypatch, items, pipe=_pipe("unused", wakes=()))
    assert [(who, text) for who, text, _t in _started(d)] == [("Hazel", "what time is it")]
    assert phases == ["followup"], phases


def test_her_stop_then_her_name_sends_the_second_request(m9, monkeypatch):
    """M9 review round 2: "Hazel, stop" and then "Hazel, what time is it",
    through a real capture, with her task's thread still winding down when
    the capture opens and ending two frames into it. The capture cannot
    clear her flag (the task must end stopped), and the request is sent all
    the same, once she has stopped. Mutation, seen red: the discard back to
    `stopped.is_set()` alone, which threw it away as "interrupted before
    sending"."""
    d = m9
    hazel = d.crew["hazel"]
    _start_task(d, hazel)
    hazel.agent.cancel = lambda: None           # the turn takes a moment to go
    d.stop_agent(hazel)
    assert hazel.busy and hazel.interrupt.is_set()
    items = (CAPTURE[:2] + [_end_task(d, hazel)] + CAPTURE[2:]
             + [frame_loop.QUIET] * 3 + [frame_loop.stop()])
    frame_loop.drive(d, monkeypatch, items, pipe=_pipe("what time is it"))
    hazel.thread.join(5)
    assert [(who, text) for who, text, _t in _started(d)] == [("Hazel", "what time is it")]
    assert hazel.agent.sent == ["Go ahead.", "what time is it"]


def test_the_stop_key_during_that_capture_still_discards_it(m9, monkeypatch):
    """The other half: the capture that could not clear her flag still
    takes a stop given while it was made -- the stop key, the one stop that
    can land then. Mutation, seen red: `_stopped_since_capture`'s noted
    branch returning False."""
    d = m9
    hazel = d.crew["hazel"]
    _start_task(d, hazel)
    hazel.agent.cancel = lambda: None
    d.stop_agent(hazel)
    items = (CAPTURE[:2] + [_end_task(d, hazel), d._on_interrupt] + CAPTURE[2:]
             + [frame_loop.QUIET] * 3 + [frame_loop.stop()])
    frame_loop.drive(d, monkeypatch, items, pipe=_pipe("what time is it"))
    assert _started(d) == []
    assert hazel.agent.sent == ["Go ahead."]


def test_a_mute_drops_a_request_waiting_for_a_lent_microphone(m9):
    """M9 review round 2: muted and lent when the task ends. The mute is
    looked at first, so it is dropped, not started on unmute. Mutation,
    seen red: `and (self.enabled or waiting.typed)` taken out of the
    drain's lent test."""
    d = m9
    hazel = d.crew["hazel"]
    _waiting_behind_ended_task(d, hazel)
    d.yielded, d.enabled = True, False
    hazel.agent.gate.set()
    hazel.thread.join(5)
    d.drain_waiting()
    assert hazel.next_request is None
    d.yielded, d.enabled = False, True
    d.drain_waiting()
    assert _started(d) == []


def test_a_request_waits_ten_minutes_for_a_lent_microphone_and_no_longer(m9):
    """M9 review round 2: kept for a lent microphone, but not for ever.
    Ten minutes after its task ended with the microphone lent, it is
    dropped and the HUD says why in fixed words. Mutation, seen red: the
    drain's `too_long` drop removed."""
    import wake_listen
    d = m9
    hazel = d.crew["hazel"]
    _waiting_behind_ended_task(d, hazel, "the combination is four four two")
    d.yielded = True
    hazel.agent.gate.set()
    hazel.thread.join(5)
    d.drain_waiting()
    waiting = hazel.next_request
    assert waiting is not None and waiting.lent_since > 0
    waiting.lent_since = time.monotonic() - wake_listen.LENT_WAIT_MAX_S + 5
    d.drain_waiting()
    assert hazel.next_request is waiting
    waiting.lent_since = time.monotonic() - wake_listen.LENT_WAIT_MAX_S - 1
    d.drain_waiting()
    assert hazel.next_request is None and _started(d) == []
    assert d.wake_note_line() == ("Hazel's request was dropped — the microphone "
                                  "was in use too long")
    assert wake_listen.LENT_WAIT_MAX_S == 600


# --- nothing about the floor or the open mic stops a turn (M9, F23-F26) --------

def _busy(d):
    """Hazel working on a turn of her own, with nothing to say yet."""
    hazel = d.crew["hazel"]
    assert d.real_dispatch(hazel, "keep at it", {"transcript": "keep at it"})
    assert hazel.agent.working.wait(5)
    return hazel


@pytest.mark.parametrize("how", sorted(__import__("mic_floor").HOWS))
def test_every_way_the_floor_moves_stops_no_turn(m9, how):
    d = m9
    hazel = _busy(d)
    d.start_open_mic(hazel, say=False)
    d.address_floor(d._main, how)
    d.address_floor(hazel, how)
    assert not hazel.interrupt.is_set() and hazel.agent.cancelled == 0
    assert hazel.busy


#: Every reason the open mic is ended with. The literal ones are checked
#: against the source below, so a new reason has to be added here.
END_REASONS = ("turned off", "asked to", "undone", "moved to a terminal", "goodbye",
               "the screen locked", "the microphone was lent to another program",
               "the microphone is off", "nothing said for 10 min", "its agent is gone",
               "its agent is quarantined", "the crew settings can't be read",
               "full stop", "you said so")


def test_the_end_reasons_table_is_every_literal_reason():
    import ast
    from pathlib import Path
    src = (Path(__file__).resolve().parent.parent / "daemon" / "wake_listen.py").read_text()
    said = set()
    for node in ast.walk(ast.parse(src)):
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and node.func.attr == "end_open_mic" and node.args
                and isinstance(node.args[0], ast.Constant)):
            said.add(node.args[0].value)
    assert said <= set(END_REASONS), said - set(END_REASONS)


@pytest.mark.parametrize("why", END_REASONS)
def test_every_way_open_mic_ends_stops_no_turn(m9, why):
    """Ending the open mic changes who listens; it stops nobody's turn. (A
    full stop stops turns by its own hand, in full_stop(), not here.)"""
    d = m9
    hazel = _busy(d)
    d.start_open_mic(hazel, say=False)
    d.end_open_mic(why)
    assert d.open_mic is None
    assert not hazel.interrupt.is_set() and hazel.agent.cancelled == 0
    assert hazel.busy


def test_her_cards_stop_during_that_capture_discards_it_too(m9, monkeypatch):
    """The Stop on her card, pressed while a request for her was being
    captured, was not counted: the request went through."""
    d = m9
    hazel = d.crew["hazel"]
    _start_task(d, hazel)
    hazel.agent.cancel = lambda: None
    d.stop_agent(hazel)
    items = (CAPTURE[:2] + [_end_task(d, hazel),
                            lambda: d.apply_stop_agent_command("stop-agent hazel")] + CAPTURE[2:]
             + [frame_loop.QUIET] * 3 + [frame_loop.stop()])
    frame_loop.drive(d, monkeypatch, items, pipe=_pipe("what time is it"))
    assert _started(d) == []


def test_another_agents_stop_during_that_capture_does_not(m9, monkeypatch):
    d = m9
    hazel = d.crew["hazel"]
    _start_task(d, hazel)
    hazel.agent.cancel = lambda: None
    d.stop_agent(hazel)
    items = (CAPTURE[:2] + [_end_task(d, hazel),
                            lambda: d.apply_stop_agent_command("stop-agent main")] + CAPTURE[2:]
             + [frame_loop.QUIET] * 3 + [frame_loop.stop()])
    frame_loop.drive(d, monkeypatch, items, pipe=_pipe("what time is it"))
    hazel.thread.join(5)
    assert [who for who, _text, _t in _started(d)] == ["Hazel"]
