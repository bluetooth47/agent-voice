"""Lending the microphone to whatever else is recording.

Measured before it was built: dictating into the editor and saying the wake
phrase made the agent answer out loud *into the dictation* -- a wake at
17:34:05 against a capture stream that opened at 17:33:57. PipeWire does not
arbitrate, so both streams run side by side quite happily; this is a courtesy,
not a fix for contention. The eight seconds between the two is also why the
existing 2s poll is fast enough to have prevented it.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "daemon"))
DAEMON = (ROOT / "daemon" / "wake_listen.py").read_text()


def _graph(objs):
    """A pw-dump reply, as the real one is shaped."""
    return json.dumps(objs)


def _client(cid, pid):
    return {"id": cid, "type": "PipeWire:Interface:Client",
            "info": {"props": {"application.process.id": pid}}}


def _stream(cid, name, state="running"):
    return {"id": cid + 100, "type": "PipeWire:Interface:Node",
            "info": {"state": state,
                     "props": {"media.class": "Stream/Input/Audio",
                               "client.id": cid,
                               "application.name": name}}}


class TestDetection:
    @staticmethod
    def _run(monkeypatch, payload, rc=0):
        import wake_listen

        class Done:
            stdout = payload
            returncode = rc

        monkeypatch.setattr(wake_listen.subprocess, "run",
                            lambda *a, **k: Done())
        return wake_listen.other_recorders(4242)

    def test_our_own_stream_is_not_another_app(self, monkeypatch):
        """The pid is the only reliable way to tell: `agentvoice monitor`
        opens a stream with exactly the same application.name as the daemon."""
        assert self._run(monkeypatch, _graph(
            [_client(1, 4242), _stream(1, "PipeWire ALSA [python3.13]")])) == []

    def test_someone_else_recording_is_reported_by_name(self, monkeypatch):
        got = self._run(monkeypatch, _graph(
            [_client(1, 4242), _stream(1, "PipeWire ALSA [python3.13]"),
             _client(2, 4930), _stream(2, "PipeWire ALSA [code]")]))
        assert got == ["PipeWire ALSA [code]"]

    def test_a_client_declared_after_its_node_still_resolves(self, monkeypatch):
        """pw-dump does not order the graph for us."""
        assert self._run(monkeypatch, _graph(
            [_stream(2, "recorder"), _client(2, 9999),
             _stream(1, "ours"), _client(1, 4242)])) == ["recorder"]

    def test_an_idle_capture_node_does_not_count(self, monkeypatch):
        """A browser with a tab open keeps idle capture nodes around. Treating
        those as recording would mute the wake word permanently."""
        assert self._run(monkeypatch, _graph(
            [_client(2, 9999), _stream(2, "firefox", state="idle")]) ) == []

    def test_playback_is_not_recording(self, monkeypatch):
        import wake_listen

        class Done:
            stdout = json.dumps([
                {"id": 7, "type": "PipeWire:Interface:Node",
                 "info": {"state": "running",
                          "props": {"media.class": "Stream/Output/Audio",
                                    "client.id": 7}}}])
            returncode = 0

        monkeypatch.setattr(wake_listen.subprocess, "run", lambda *a, **k: Done())
        assert wake_listen.other_recorders(4242) == []

    @pytest.mark.parametrize("payload", ["", "not json", "{}", "[1, 2, 3]"])
    def test_nonsense_is_undetermined_rather_than_nobody(self, monkeypatch, payload):
        """None, not []. Answering "nobody" would reopen the microphone over
        somebody else's recording."""
        assert self._run(monkeypatch, payload) is None

    def test_a_missing_pw_dump_is_undetermined(self, monkeypatch):
        import wake_listen
        monkeypatch.setattr(wake_listen.subprocess, "run",
                            lambda *a, **k: (_ for _ in ()).throw(FileNotFoundError))
        assert wake_listen.other_recorders(4242) is None

    def test_a_hang_is_undetermined(self, monkeypatch):
        import wake_listen

        def boom(*a, **k):
            raise subprocess.TimeoutExpired("pw-dump", 5)

        monkeypatch.setattr(wake_listen.subprocess, "run", boom)
        assert wake_listen.other_recorders(4242) is None

    def test_it_asks_with_a_timeout(self):
        """A pw-dump that never returns must not stop the audio loop."""
        body = DAEMON[DAEMON.index("def other_recorders"):]
        body = body[:body.index("\ndef ")]
        assert "timeout=" in body


class TestTheFlag:
    def test_listening_needs_all_three(self, daemon):
        for enabled in (True, False):
            for locked in (True, False):
                for yielded in (True, False):
                    daemon.enabled, daemon.locked, daemon.yielded = (
                        enabled, locked, yielded)
                    assert daemon.listening is (
                        enabled and not locked and not yielded)

    def test_it_never_writes_what_the_user_asked_for(self, daemon):
        """The same rule as the lock, for the same reason: writing `enabled`
        here would turn the microphone back *on*, when the other app stopped,
        for somebody who had deliberately muted it."""
        body = DAEMON[DAEMON.index("def reconcile_yield"):]
        body = body[:body.index("\n    def ")]
        assert "self.enabled = " not in body

    def test_a_lock_outranks_a_borrowed_microphone(self, daemon):
        """Both true is possible -- a recorder can be running when the screen
        locks -- and the lock is the one that matters."""
        daemon.enabled = True
        daemon.locked = True
        daemon.yielded = True
        daemon._publish()
        assert json.loads(daemon.state.path.read_text())["state"] == "locked"

    def test_it_is_its_own_published_state(self, daemon):
        daemon.enabled, daemon.locked, daemon.yielded = True, False, True
        daemon._publish()
        assert json.loads(daemon.state.path.read_text())["state"] == "yielded"

    def test_a_released_microphone_is_not_reported_as_borrowed(self, daemon):
        """Muted beats borrowed in the other direction: the user turned it off,
        and saying "another app is recording" would misattribute that."""
        daemon.enabled, daemon.locked, daemon.yielded = False, False, True
        daemon._publish()
        assert json.loads(daemon.state.path.read_text())["state"] == "off"


class TestTheLoop:
    def test_the_poll_is_above_the_gate(self):
        """The exact bug the lock gate shipped: once the microphone is lent
        out the loop stops at the `listening` gate, so a check placed after it
        never runs again and the microphone stays lent forever."""
        run = DAEMON[DAEMON.index("    def run("):]
        assert run.index("self.reconcile_yield()") < run.index("if not self.listening:")

    def test_it_stops_a_reply_in_progress(self):
        """That audio is what lands in somebody's dictation, so it is the
        whole point rather than a nicety. Multi-agent M9 (D13): it stops the
        voice and never the work -- `yield_voices()`, not `silence()`, which
        cancelled every ordinary turn. The behaviour is driven below
        (TestLendingStopsNoTurn)."""
        body = DAEMON[DAEMON.index("def reconcile_yield"):]
        body = body[:body.index("\n    def ")]
        assert "self.yield_voices()" in body
        assert "self.silence()" not in body

    def test_not_being_able_to_tell_is_said_out_loud(self, daemon, monkeypatch,
                                                    capsys):
        import wake_listen
        monkeypatch.setattr(wake_listen, "other_recorders", lambda _p: None)
        daemon.enabled, daemon.locked = True, False
        daemon.reconcile_yield()
        said = capsys.readouterr().out
        assert "cannot tell" in said
        assert daemon.yielded is False, "it must not guess either way"

    def test_it_says_so_once_rather_than_every_poll(self, daemon, monkeypatch,
                                                   capsys):
        import wake_listen
        monkeypatch.setattr(wake_listen, "other_recorders", lambda _p: None)
        daemon.enabled, daemon.locked = True, False
        for _ in range(5):
            daemon.reconcile_yield()
        assert capsys.readouterr().out.count("cannot tell") == 1

    def test_turning_the_setting_off_hands_the_microphone_back(self, daemon,
                                                               monkeypatch):
        """Otherwise it would stay lent out until the other app happened to
        stop, with the setting that caused it already switched off."""
        daemon.enabled, daemon.yielded = True, True
        monkeypatch.setitem(daemon.cfg._values, "yieldToRecorders", False)
        daemon.reconcile_yield()
        assert daemon.yielded is False


class TestTheSetting:
    def test_it_exists_in_all_three_places(self):
        manifest = json.loads((ROOT / "manifest.json").read_text())
        declared = {k["key"] for k in manifest["barWidget"]["schema"]}
        assert "yieldToRecorders" in declared
        assert "yieldToRecorders" in manifest["barWidget"]["defaults"]

        import runtime
        assert "yieldToRecorders" in runtime.DEFAULTS
        from qml_sources import overlay
        assert '"yieldToRecorders"' in overlay()

    def test_the_panel_says_it_comes_back_on_its_own(self):
        """Unlike a mute, there is nothing to click: telling someone to click
        the microphone here would be advice that does nothing."""
        panel = (ROOT / "Panel.qml").read_text()
        assert "ANOTHER APP IS RECORDING" in panel
        assert "Listening again as soon as it stops." in panel


class TestAnotherAppStartingMidReply:
    """The case the setting was asked for: "I was about to talk to you and I
    have to remember to mute the agent voice first, otherwise it might
    respond." If the other application starts recording while a reply is
    already being read out, stepping aside after the reply has finished is
    too late -- it talked over them for the whole of it.

    `reconcile_yield()` was only called from the run loop, which `answer()`
    blocks for the whole turn.
    """

    def test_the_reply_stops_when_another_app_starts_recording(self, daemon,
                                                               monkeypatch):
        import time as _time

        import wake_listen

        t0 = _time.perf_counter()
        # Another application appears a quarter of a second in.
        monkeypatch.setattr(
            wake_listen, "other_recorders",
            lambda pid: ["Zoom"] if _time.perf_counter() - t0 > 0.25 else [])
        monkeypatch.setattr(wake_listen, "session_locked", lambda: False)
        daemon.cfg._values["yieldToRecorders"] = True
        daemon.enabled, daemon.locked, daemon.yielded = True, False, False

        spoken = []

        class Speaker:
            name = "stub"
            cancelled = 0

            def say(self, text, watch=None):
                for _ in range(40):              # 2s of audio, in slices
                    if watch is not None and watch():
                        return
                    spoken.append(1)
                    _time.sleep(0.05)

            def cancel(self):
                pass

        daemon.speaker = Speaker()
        daemon.agent = None                      # echo path: straight to speech
        daemon.answer("read this back to me at length", {"transcript": "x"})

        assert daemon.yielded, "it never noticed the other application"
        assert len(spoken) < 40, \
            f"it talked over the other application for the whole reply: {len(spoken)}"


# --- multi-agent M9: a lent microphone silences and never cancels --------------
#
# D13, F25, review finding 7. Two ways in: the recorder appearing
# (reconcile_yield, from the run loop's poll or the reply's own watcher),
# and a sentence becoming ready while the microphone is already lent. Both
# stop the voice and no turn; what was not said is held and said exactly
# once when the microphone is back (collab.hold -> release_held, from the
# run loop's tick). The same two cases with a lock are in test_lock.py.

import threading  # noqa: E402

SENTENCES = ["The build is green.", "Two tests were slow.", "Nothing else changed."]


class Talker:
    """A CLI that thinks, writes its sentences, and records how it ended."""

    name = "stub"

    def __init__(self, before=None, wait=None, after=None):
        self.before, self.wait, self.after = before, wait, after
        self.cancelled = 0
        self.finished = False

    def send(self, text, session_id=None):
        from adapters.base import Chunk
        if self.wait is not None:
            self.wait.wait(5)
        if self.before is not None:
            self.before()
        for s in SENTENCES:
            yield Chunk(text=s + " ", session_id="s-1")
        self.finished = True
        if self.after is not None:
            self.after()

    def cancel(self):
        self.cancelled += 1

    def prepare(self, *a, **k):
        pass


class Chunked:
    """A speaker that calls the watch between its chunks and reports how
    each line ended, as runtime.Speaker does. `cue(text, i)` runs before
    chunk i: where a test starts the dictation."""

    name = "stub"
    chunks = 5

    def __init__(self, cue=None):
        self.said: list[str] = []
        self.cancelled = 0
        self.cue = cue
        self.last_outcome = "nothing"

    def say(self, text, watch=None):
        self.said.append(text)
        for i in range(self.chunks):
            if self.cue is not None:
                self.cue(text, i)
            if watch is not None and watch():
                self.last_outcome = "stopped"
                return 0.0
        self.last_outcome = "completed"
        return 0.0

    def cancel(self):
        self.cancelled += 1


@pytest.fixture
def lent(daemon, monkeypatch, tmp_path):
    """The microphone lent by the real reconcile_yield, to a recorder this
    test starts and stops."""
    import collab
    import wake_listen
    recorders: list[str] = []
    monkeypatch.setattr(wake_listen, "other_recorders", lambda pid: list(recorders))
    monkeypatch.setattr(wake_listen, "session_locked", lambda: False)
    daemon.cfg._values["yieldToRecorders"] = True
    daemon.enabled, daemon.locked, daemon.yielded = True, False, False
    daemon.collab = collab.Runtime(daemon, root=tmp_path / "crew")
    daemon.pipe = type("P", (), {"conversation": True})()

    def dictation(on: bool):
        recorders[:] = ["Dictation"] if on else []
        daemon.reconcile_yield()
    daemon.dictation = dictation
    return daemon


def _held_words(d):
    return [t for _p, t in d.collab.held]


def _comes_back_and_says_it_once(d, speaker):
    """The recorder stops; the run loop's tick says what was held, once."""
    before = len(speaker.said)
    d.dictation(False)
    assert not d.yielded
    d.collab.tick()
    d.collab.tick()                         # and not again
    new = speaker.said[before:]
    assert len(new) == 1, f"said {len(new)} times: {new}"
    for s in SENTENCES:
        assert s in new[0]
    assert d.collab.held == []


def test_dictation_starting_mid_sentence_stops_the_voice_not_the_turn(lent, monkeypatch):
    """Case 1: the recorder appears two chunks into the first sentence.
    Mutation, seen red: `silence()` back in reconcile_yield."""
    d = lent
    monkeypatch.setattr(d, "poll_session", lambda: None)

    once = []

    def cue(text, i):
        if i == 2 and not once:
            once.append(text)
            d.dictation(True)               # once: not in the held reply
    d.speaker = Chunked(cue)
    d.agent = Talker()
    d.answer("how is the build", {"transcript": "how is the build"})

    assert d.yielded
    assert d.agent.finished and d.agent.cancelled == 0, "the turn was stopped"
    assert not d._interrupt.is_set()
    assert len(d.speaker.said) == 1 and d.speaker.said[0].startswith("The build"), \
        f"it kept talking over the dictation: {d.speaker.said}"
    assert d.speaker.cancelled >= 1, "the voice was not stopped"
    # The sentence cut off is held whole, with the rest, in order.
    assert _held_words(d) == [" ".join(SENTENCES)]
    assert not d.arm_follow_up(), "a lent microphone opens no window"
    _comes_back_and_says_it_once(d, d.speaker)


def test_a_turn_thinking_when_dictation_begins_is_not_killed_by_its_first_sentence(
        lent, monkeypatch):
    """Case 2, finding 7's path: thinking when the recorder appears, its
    first sentence ready while the microphone is lent. Not stopped; the
    result waits on its card and is said exactly once when the microphone
    comes back. Mutation, seen red: the reply loop's old check (`not
    may_speak and task is None` -> silence, break)."""
    d = lent
    monkeypatch.setattr(d, "poll_session", lambda: None)
    d.speaker = Chunked()
    d.agent = Talker(before=lambda: d.dictation(True))
    d.answer("how is the build", {"transcript": "how is the build"})

    assert d.agent.finished and d.agent.cancelled == 0
    assert not d._interrupt.is_set()
    assert d.speaker.said == []
    assert _held_words(d) == [" ".join(SENTENCES)]
    cards = {c["id"]: c for c in d._compose("yielded", {})[1]["cards"]}
    assert {"kind": "result"} in cards["main"]["marks"]
    _comes_back_and_says_it_once(d, d.speaker)
    cards = {c["id"]: c for c in d._compose("listening", {})[1].get("cards", [])}
    assert "main" not in cards or {"kind": "result"} not in cards["main"]["marks"]


def test_a_sentence_handed_to_speak_as_the_recorder_appears_is_held(lent, monkeypatch):
    """Case 2, the other half: the recorder appears between the reply
    loop's look and speak()'s own (its second poll of the session), so it
    is speak() that finds the microphone lent. Mutation, seen red:
    speak()'s yield branch removed, so speak() calls silence() as before
    M9 and the turn is cancelled."""
    d = lent
    main = threading.current_thread()
    polls = []

    def poll():
        if threading.current_thread() is main:
            polls.append(1)
            if len(polls) == 2:             # speak()'s, for the first sentence
                d.dictation(True)
    monkeypatch.setattr(d, "poll_session", poll)
    d.speaker = Chunked()
    d.agent = Talker()
    d.answer("how is the build", {"transcript": "how is the build"})

    assert d.agent.finished and d.agent.cancelled == 0
    assert not d._interrupt.is_set()
    assert d.speaker.said == []
    assert _held_words(d) == [" ".join(SENTENCES)]
    _comes_back_and_says_it_once(d, d.speaker)


def test_beside_the_run_loop_too(lent):
    """With a crew, the turn runs on its own thread and the run loop's poll
    lends the microphone. The same outcome, in the agent's own voice."""
    from crew import Persona
    d = lent
    go = threading.Event()
    sora = d.crew["sora"] = Persona("sora", {"name": "sora", "id": "sora",
                                             "label": "Sora"})
    sora.agent, sora.speaker = Talker(wait=go), Chunked()
    d.catch_up_flags = lambda p: True
    d.catch_up_one = lambda p: None
    assert d.dispatch(sora, "how is the build", {"transcript": "how is the build"})
    d.dictation(True)                       # as the run loop's 2 s poll does
    go.set()
    sora.thread.join(5)
    assert sora.agent.finished and sora.agent.cancelled == 0
    assert not sora.interrupt.is_set()
    assert sora.speaker.said == []
    assert [(p.id, t) for p, t in d.collab.held] == [("sora", " ".join(SENTENCES))]
    _comes_back_and_says_it_once(d, sora.speaker)


def test_a_stop_while_lent_holds_nothing(lent, monkeypatch):
    """The microphone coming back clears no interrupt: a stop given while
    it was lent is still a stop when the turn ends, and a stopped turn's
    words are not said later. Mutation, seen red: `_clear_interrupts()`
    back on the way out of a yield."""
    d = lent
    monkeypatch.setattr(d, "poll_session", lambda: None)

    def after():
        d._interrupt.set()                  # the stop key, while lent
        d.dictation(False)                  # and then the recorder stops
    d.speaker = Chunked()
    d.agent = Talker(before=lambda: d.dictation(True), after=after)
    d.answer("how is the build", {"transcript": "how is the build"})
    d.collab.tick()
    assert d.collab.held == [] and d.speaker.said == []


# --- M9 review: held words and a lock; said exactly once ------------------------

def _sora(d, wait, task=False):
    import collab
    from crew import Persona
    sora = d.crew["sora"] = Persona("sora", {"name": "sora", "id": "sora",
                                             "label": "Sora"})
    sora.agent, sora.speaker = Talker(wait=wait), Chunked()
    if task:
        t = collab.Task(id=collab.new_id(), kind="delegate", frm="main", to="sora",
                        entry="agent", frm_label="Theo", to_label="Sora", level="ask")
        d.collab.board.add(t)
        assert d.collab.board.move(t.id, "active")
        sora.task = t
    d.catch_up_flags = lambda p: True
    d.catch_up_one = lambda p: None
    return sora


@pytest.mark.parametrize("how", ["command", "poll"])
@pytest.mark.parametrize("task", [False, True], ids=["ordinary", "task"])
def test_a_lock_drops_what_an_ordinary_turn_held_for_a_lent_microphone(
        lent, monkeypatch, task, how):
    """M9 review, finding 1: Sora is thinking when a dictation starts; her
    whole reply is held and her turn ends. Then the screen locks with the
    microphone still lent, unlocks, and the recorder stops: nothing of it
    is said and no result mark is left -- a lock keeps no stored copy for
    the unlock to replay. A task's held reply is said, as it always was.
    Mutation, seen red: the lock transition's `drop_ordinary_held()`."""
    d = lent
    go = threading.Event()
    sora = _sora(d, go, task=task)
    assert d.dispatch(sora, "how is the build", {"transcript": "how is the build"})
    d.dictation(True)
    go.set()
    sora.thread.join(5)
    assert sora.task is None
    assert [(p.id, t) for p, t in d.collab.held] == [("sora", " ".join(SENTENCES))]
    if how == "command":
        d.apply_lock_command("lock")
        d.apply_lock_command("unlock")
    else:                                   # the 2 s poll finding it
        import wake_listen
        monkeypatch.setattr(wake_listen, "session_locked", lambda: True)
        d.reconcile_lock()
        monkeypatch.setattr(wake_listen, "session_locked", lambda: False)
        d._lock_hold_until = 0.0
        d.reconcile_lock()
    assert d.locked is False
    d.dictation(False)
    d.collab.tick()
    d.collab.tick()
    cards = {c["id"]: c for c in d._compose("listening", {})[1].get("cards", [])}
    marks = cards.get("sora", {}).get("marks", [])
    if task:
        assert len(sora.speaker.said) == 1, "a task's held reply was not said once"
        return
    assert sora.speaker.said == [], "words held before the lock were said after it"
    assert d.collab.held == []
    assert {"kind": "result"} not in marks


def test_a_lock_landing_just_before_the_hold_keeps_nothing(lent, monkeypatch):
    """M9 review: the lock lands between answer()'s last look (`if unsaid
    and not interrupt`) and `collab.hold`. The lock's drop has already run,
    so hold itself refuses an ordinary turn's words once locked. Mutation,
    seen red: hold's `if ordinary and locked` refusal removed."""
    d = lent
    monkeypatch.setattr(d, "poll_session", lambda: None)
    real = d.collab.hold

    def hold(p, text, ordinary=False):
        d.apply_lock_command("lock")        # the lock, just before the line
        return real(p, text, ordinary=ordinary)
    monkeypatch.setattr(d.collab, "hold", hold)
    d.speaker = Chunked()
    d.agent = Talker(before=lambda: d.dictation(True))
    d.answer("how is the build", {"transcript": "how is the build"})
    assert d.collab.held == []
    d.apply_lock_command("unlock")
    d.dictation(False)
    d.collab.tick()
    assert d.speaker.said == []


def test_a_held_reply_cut_by_the_microphone_lent_again_goes_back(lent):
    """M9 review, finding 3: "said exactly once", not at most once. The
    first held line is being said when the microphone is lent again: it and
    the line after it go back on the list, in order, with their mark, and
    are each said once when it is back. Mutation, seen red: release_held's
    put-back removed."""
    d = lent
    once = []

    def cue(text, i):
        if text.startswith("First") and i == 2 and not once:
            once.append(text)
            d.dictation(True)
    d.speaker = Chunked(cue)
    assert d.collab.hold(d._main, "First held line.", ordinary=True)
    assert d.collab.hold(d._main, "Second held line.", ordinary=True)
    d.collab.tick()
    assert d.yielded and len(d.speaker.said) == 1
    assert [t for _p, t in d.collab.held] == ["First held line.", "Second held line."]
    cards = {c["id"]: c for c in d._compose("yielded", {})[1]["cards"]}
    assert {"kind": "result"} in cards["main"]["marks"]
    d.dictation(False)
    d.collab.tick()
    d.collab.tick()
    assert d.speaker.said[1:] == ["First held line.", "Second held line."]
    assert d.collab.held == []


def test_the_rest_of_a_held_reply_is_held_in_order(lent, monkeypatch):
    """The microphone is lent during the first sentence and back before the
    second: the second and third are held behind the first, not said
    ahead of it, and the reply is said once, in order. Mutation, seen red:
    `held_rest or` taken out of the reply loop's hold branch."""
    d = lent
    cut = []

    def poll():
        if cut and d.yielded:
            d.dictation(False)              # back before the next sentence
    monkeypatch.setattr(d, "poll_session", poll)

    def cue(text, i):
        if i == 2 and not cut:
            cut.append(text)
            d.dictation(True)
    d.speaker = Chunked(cue)
    d.agent = Talker()
    d.answer("how is the build", {"transcript": "how is the build"})
    assert not d.yielded
    assert len(d.speaker.said) == 1, f"said ahead of what was held: {d.speaker.said}"
    assert _held_words(d) == [" ".join(SENTENCES)]
    d.collab.tick()
    assert d.speaker.said[1:] == [" ".join(SENTENCES)]


# --- M9 review round 2: stops reach a held reply; once means once ---------------

class Ending(Chunked):
    """Chunked, with `at_end` run after the last chunk has played and before
    say() reports it completed."""

    def __init__(self, cue=None, at_end=None):
        super().__init__(cue)
        self.at_end = at_end
        self.outcomes: list[str] = []

    def say(self, text, watch=None):
        out = super().say(text, watch)
        if self.last_outcome == "completed" and self.at_end is not None:
            self.at_end(text)
        self.outcomes.append(self.last_outcome)
        return out


def test_the_stop_key_cuts_a_held_reply_and_drops_the_rest(lent):
    """M9 review round 2: the key pressed in the middle of the first of two
    held lines, with no turn busy. The line is cut and the next one, in
    another agent's voice, is not said. Mutations, seen red: the handler's
    cut of `collab.releasing` removed (the line plays to its end), and
    release_held's `if self._stop_requested: return` removed (Sora's line
    is said)."""
    d = lent
    sora = _sora(d, threading.Event())

    def cue(text, i):
        if text.startswith("First") and i == 2:
            d._on_interrupt()
    d.speaker = Ending(cue)
    sora.speaker = Ending()
    d.collab.hold(d._main, "First held line.", ordinary=True)
    d.collab.hold(sora, "Sora's line.", ordinary=True)
    d.collab.tick()
    assert d.speaker.outcomes == ["stopped"], d.speaker.outcomes
    assert sora.speaker.said == []
    d.collab.tick()
    assert d.collab.held == [] and sora.speaker.said == []


def test_an_agents_stop_cuts_its_held_lines_and_no_others(lent, monkeypatch):
    """M9 review round 2: the Stop on the main agent's card pressed while
    its held line is being said. The command file is read by the session
    poll between two chunks (the run loop is saying the line); it reaches
    stop_agent(), which cuts that line, and the agent's next held line is
    not said. Sora's is. Mutations, seen red: the poll's
    `apply_stop_agent_command` removed (the command is dropped), and
    stop_agent's `or p is collab.releasing` removed."""
    import frame_loop
    d = lent
    sora = _sora(d, threading.Event())

    def cue(text, i):
        if text.startswith("First") and i == 2:
            frame_loop.command("stop-agent main")()
            d._last_session_poll = 0.0
            t = threading.Thread(target=d.poll_session)    # as the watcher does
            t.start()
            t.join(5)
    d.speaker = Ending(cue)
    sora.speaker = Ending()
    for p, text in ((d._main, "First held line."), (d._main, "Second held line."),
                    (sora, "Sora's line.")):
        d.collab.hold(p, text, ordinary=True)
    d.collab.tick()
    assert d.speaker.outcomes == ["stopped"], d.speaker.said
    assert sora.speaker.said == ["Sora's line."]
    assert d.collab.held == []


def test_a_line_that_played_to_its_end_is_not_said_again(lent):
    """M9 review round 2: the line plays to its last sample and the
    microphone is lent before _say_for reads the flags. speak() said it, so
    it does not go back. Mutation, seen red: `_lent_again`'s `if heard ==
    "said": return False` removed."""
    d = lent
    d.speaker = Ending(at_end=lambda text: d.yielded or d.dictation(True))
    d.collab.hold(d._main, "Only line.", ordinary=True)
    d.collab.tick()
    assert d.yielded and d.collab.held == []
    d.dictation(False)
    d.collab.tick()
    assert d.speaker.said == ["Only line."]


def test_a_put_back_after_the_screen_locked_keeps_no_ordinary_words(lent, monkeypatch):
    """M9 review round 2: the lock lands after release_held decided to put
    a line back and before it does. The lock's drop has run, so the
    put-back leaves out an ordinary turn's words, as hold() does. Mutation,
    seen red: the put-back's lock filter removed."""
    d = lent
    real = d.collab._lent_again

    def lent_again(p, heard):
        yes = real(p, heard)
        d.apply_lock_command("lock")
        return yes
    monkeypatch.setattr(d.collab, "_lent_again", lent_again)
    d.speaker = Ending(lambda text, i: i == 2 and not d.yielded and d.dictation(True))
    d.collab.hold(d._main, "First held line.", ordinary=True)
    d.collab.tick()
    assert d.collab.held == []
    d.apply_lock_command("unlock")
    d.dictation(False)
    d.collab.tick()
    assert len(d.speaker.said) == 1


@pytest.mark.parametrize("stop", ["its own", "the key's flag"])
def test_a_stop_while_lent_again_puts_nothing_back(lent, stop):
    """`_lent_again`'s two stop conditions, each alone: the line is cut by
    the microphone being lent again and, at the same moment, the agent is
    stopped (its flag) or the stop key's flag is up. Nothing goes back.
    Mutations, seen red: `if p.interrupt.is_set(): return False` and `if
    self._stop_requested: return False` removed, each failing its case."""
    d = lent

    def cue(text, i):
        if i == 2 and not d.yielded:
            d.dictation(True)
            if stop == "its own":
                d._main.interrupt.set()
            else:
                d.collab._stop_requested = True
    d.speaker = Ending(cue)
    d.collab.hold(d._main, "First held line.", ordinary=True)
    d.collab.release_held()
    assert d.collab.held == []


def test_an_idle_agent_stopped_while_a_held_line_is_said_can_speak_after(lent):
    """The Stop's flag had no turn to clear it: every line after it was
    silenced until that agent's next turn."""
    d = lent

    def cue(text, i):
        if text.startswith("First") and i == 2:
            d.stop_agent(d._main)
    d.speaker = Ending(cue)
    d.collab.hold(d._main, "First held line.", ordinary=True)
    d.collab.hold(d._main, "Second held line.", ordinary=True)
    d.collab.tick()
    assert d.speaker.outcomes == ["stopped"], "its next line was said after a stop"
    assert not d._main.interrupt.is_set()
    d.collab.hold(d._main, "A later line.", ordinary=True)
    d.collab.tick()
    assert d.speaker.said[-1] == "A later line."
