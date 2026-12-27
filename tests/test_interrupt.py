"""Stopping a reply that is already underway.

Barge-in is not available on this hardware -- a microphone beside a speaker
hears 8/20 of its wake words against our own playback -- so the interrupt is
an explicit signal rather than something the detector notices. That makes the
rules worth pinning down: it must stop the *whole* remaining reply rather than
one sentence, it must not announce the cancelled agent as a failure, and it
must do nothing at all when the daemon is idle.
"""
from __future__ import annotations

import signal

import pytest

from adapters.base import Chunk
from runtime import StateFile
from wake_listen import Daemon


class FakeSpeaker:
    """Records what was said, and whether it was told to stop."""

    def __init__(self):
        self.name = "test"
        self.said: list[str] = []
        self.cancelled = False
        self.watched = False
        self.interrupted_by_watch = False

    def say(self, text: str, watch=None) -> float:
        """Signature follows the real Speaker, including the barge-in hook.

        It drifted once: `watch` was added to Speaker.say and this fake was
        not updated, so five tests failed with a TypeError that said nothing
        about barge-in.
        """
        self.said.append(text)
        # How the line ended, as runtime.Speaker reports it (multi-agent M12).
        self.last_outcome = "completed"
        if watch is not None:
            self.watched = True
            if watch():
                self.interrupted_by_watch = True
                self.last_outcome = "stopped"
        return 0.0

    def cancel(self) -> None:
        self.cancelled = True


class FakeAgent:
    """Streams sentences, optionally interrupting partway through."""

    def __init__(self, texts, on_chunk=None, fail_after=None):
        self.texts = texts
        self.on_chunk = on_chunk
        self.fail_after = fail_after
        self.cancelled = False

    def send(self, text, session_id=None):
        for i, t in enumerate(self.texts):
            if self.fail_after is not None and i == self.fail_after:
                raise RuntimeError("agent died")
            yield Chunk(text=t, session_id="s1")
            if self.on_chunk:
                self.on_chunk(i)

    def cancel(self) -> None:
        self.cancelled = True


@pytest.fixture
def daemon(cfg_factory):
    """A Daemon with fake audio and no agent, ready to have one attached."""
    saved = (signal.getsignal(signal.SIGUSR1), signal.getsignal(signal.SIGUSR2))
    cfg = cfg_factory(echoTailMs=0, speakReplies=True)
    d = Daemon(cfg, pipe=None, state=StateFile(), speaker=FakeSpeaker(), agent=None)
    yield d
    signal.signal(signal.SIGUSR1, saved[0])
    signal.signal(signal.SIGUSR2, saved[1])


def test_idle_interrupt_is_a_no_op(daemon):
    """A stray keypress must not disturb a daemon that is only listening."""
    daemon.state.publish("listening")
    daemon._on_interrupt()
    assert not daemon._interrupt.is_set()
    assert not daemon.speaker.cancelled


@pytest.mark.parametrize("state", ["thinking", "speaking"])
def test_interrupt_mid_turn_cancels_both_ends(daemon, state):
    """Speaking and thinking are both mid-turn; both must stop."""
    daemon.agent = FakeAgent([])
    daemon.state.publish(state)
    daemon._on_interrupt()
    assert daemon._interrupt.is_set()
    assert daemon.speaker.cancelled
    assert daemon.agent.cancelled


# Long enough that iter_sentences emits one per chunk: it merges fragments
# too short to be worth speaking, so "One. Two." would arrive as a single
# utterance and the test would prove nothing.
REPLY = [
    "The retry loop spins forever when the socket fails. ",
    "The token refresh path repeats that same mistake. ",
    "The pagination cursor never advances past the first page. ",
]


def test_interrupt_stops_the_rest_of_the_reply(daemon):
    """The bug worth guarding: cancelling one sentence, then speaking the next.

    Speaker.cancel() only ends the utterance in flight, so without a flag the
    loop would cheerfully start the sentence after it.
    """
    daemon.agent = FakeAgent(
        REPLY, on_chunk=lambda i: daemon._on_interrupt() if i == 0 else None
    )
    daemon.state.publish("speaking")
    daemon.answer("hello", {})
    assert daemon.speaker.said == [REPLY[0].strip()]


def test_interrupt_does_not_announce_a_failure(daemon):
    """Killing the agent surfaces as an error. Saying so talks over the user."""
    # The interrupt arrives mid-stream, the way a keypress would; answer()
    # clears the flag on entry, so setting it beforehand would prove nothing.
    daemon.agent = FakeAgent(
        REPLY, fail_after=2,
        on_chunk=lambda i: daemon._on_interrupt() if i == 0 else None,
    )
    daemon.state.publish("speaking")
    daemon.answer("hello", {})
    assert "Sorry, the agent failed." not in daemon.speaker.said


def test_a_real_failure_is_still_announced(daemon):
    """The suppression above must not swallow genuine breakage."""
    daemon.agent = FakeAgent(REPLY, fail_after=0)
    daemon.state.publish("thinking")
    daemon.answer("hello", {})
    assert "Sorry, the agent failed." in daemon.speaker.said


def test_a_new_turn_clears_a_stale_interrupt(daemon):
    """Otherwise one interrupt would mute every reply that followed it.
    Cleared by what starts the turn, never by answer(), which wiped a stop
    given as the turn started (test_stop_at_start.py)."""
    daemon.agent = FakeAgent(REPLY[:1])
    daemon.pipe, daemon.locked, daemon.yielded = None, False, False
    daemon._interrupt.set()
    daemon.handle_typed("main", "hello", crew=False)
    assert daemon.speaker.said == [REPLY[0].strip()]


def test_transcript_records_only_what_was_spoken(daemon):
    """The panel shows the last exchange; it should not show unsaid text.

    The agent keeps generating for a moment after it is told to stop, so a
    sentence can arrive between the interrupt and the break.
    """
    daemon.agent = FakeAgent(
        REPLY, on_chunk=lambda i: daemon._on_interrupt() if i == 0 else None
    )
    daemon.state.publish("speaking")
    last = {}
    daemon.answer("hello", last)
    assert last["reply"] == REPLY[0].strip()


class TestCommandChannel:
    """Push-to-talk arrives as a file, because a signal cannot carry two edges.

    The run loop reads this every frame, so a malformed or half-written file
    has to be survivable: returning None and leaving the loop alone is always
    better than raising inside the audio path.
    """

    def test_absent_command_is_none(self, daemon):
        assert daemon.take_command() is None

    def test_command_is_read_once(self, daemon):
        from runtime import RUNTIME_DIR
        (RUNTIME_DIR / "command").write_text("talk")
        assert daemon.take_command() == "talk"
        # Consumed: a command left in place would re-fire every 100ms.
        assert daemon.take_command() is None

    def test_whitespace_is_tolerated(self, daemon):
        from runtime import RUNTIME_DIR
        (RUNTIME_DIR / "command").write_text("  talk-end \n")
        assert daemon.take_command() == "talk-end"

    def test_a_directory_in_the_way_does_not_raise(self, daemon):
        """Anything unreadable must be swallowed, not thrown into the loop."""
        from runtime import RUNTIME_DIR
        d = RUNTIME_DIR / "command"
        if d.exists():
            d.unlink()
        d.mkdir()
        try:
            assert daemon.take_command() is None
        finally:
            d.rmdir()


def test_the_turn_after_a_stop_is_not_thrown_away(daemon, monkeypatch):
    """Driven through the real frame loop. A stop left `_interrupt` set after
    the turn it stopped; answer() clears it, but the check for a stop pressed
    during transcription runs before answer(), so the next request -- wake
    word and all -- was discarded as "interrupted before sending" and had to
    be said a second time."""
    from test_states import _drive_one_turn

    loud = b"\x00\x40" * 3200

    def on_answer(n, text):
        if n == 1:
            daemon._interrupt.set()          # F8 while it was answering
            daemon.pipe.woke = False         # the next wake word
            for _ in range(2):
                daemon._frames.put(loud)
            return False
        return True

    daemon.agent = FakeAgent([])
    sent = _drive_one_turn(daemon, monkeypatch, "what time is it",
                           on_answer=on_answer)
    assert sent == ["what time is it"] * 2, "the request after a stop was dropped"


# --- "cancel that" after a command inside a sentence (phase M4) ---------------

def test_cancel_that_undoes_the_open_mic_and_is_still_a_stop(daemon, monkeypatch):
    """Straight after "take notes, and keep listening", "cancel that" puts
    the microphone back and then goes on to the run loop's stop branch, so
    the turn it was carrying stops too."""
    import time

    from speech_text import is_stop_command
    monkeypatch.setattr(daemon, "publish_agent", lambda: None)
    daemon.agent = FakeAgent([])        # an agent to send the rest to
    found = daemon.sentence_command(daemon._main, "Take notes, and keep listening.", {},
                                    heard_at=time.time())
    daemon.undo_clock(found)
    assert daemon.open_mic is daemon._main
    assert daemon.take_undo("Cancel that.", time.time()) is False
    assert daemon.open_mic is None
    assert is_stop_command("Cancel that.")
    src = open(wake_listen_path()).read()
    chain = src[src.index("elif text and self.take_undo(text, spoke_at, capture_for):"):]
    assert chain.index("is_full_stop(text)") < chain.index("is_stop_command(text)"), \
        "the undo comes first, the stop after it"


def wake_listen_path():
    import wake_listen
    return wake_listen.__file__


# --- required speech says whether it was heard (multi-agent M12) --------------
#
# A pass's or a delegation's disclosure is a condition: collab refuses the
# work when `_say_for()` is false. It used to be inferred after speak()
# returned -- "listening and the interrupt clear" -- which held only while
# every way of cutting a line also set the interrupt. These cut the line
# half-way and leave every flag as it was, and drive the real Speaker.say().

def _cut_by_watch(daemon, monkeypatch, sp):
    """The daemon's own watch, plus one more reason to stop at half-way that
    touches no flag -- the shape of M6's cut and of the progress-talk `cut`."""
    real = daemon._watch

    def watch(barge, cut=None, on_start=None):
        inner = real(barge, cut, on_start)
        return lambda: inner() or sp.line_writes >= sp.slices // 2
    monkeypatch.setattr(daemon, "_watch", watch)


@pytest.mark.parametrize("how", ["watch", "cancel"])
def test_a_line_cut_half_way_with_the_interrupt_clear_is_not_heard(daemon, monkeypatch, how):
    from cut_speaker import cut_speaker
    sp = cut_speaker(monkeypatch, cut_at=0.5 if how == "cancel" else None)
    if how == "watch":
        _cut_by_watch(daemon, monkeypatch, sp)
    daemon.speaker = sp
    assert daemon.speaker is sp and daemon.listening and daemon.may_speak

    said = daemon._say_for(daemon._main, "Passing this chat to Sora.")

    assert 0 < sp.line_writes < sp.slices, "the line was not cut half-way"
    assert sp.streams[-1].aborted == 1
    # Every flag the old inference read still says "heard".
    assert not daemon._interrupt.is_set() and daemon.listening and daemon.may_speak
    assert sp.last_outcome == "stopped"
    assert said is False, "a disclosure cut half-way was reported heard"


def test_speak_says_cut_for_a_line_that_began_and_was_stopped(daemon, monkeypatch):
    from cut_speaker import cut_speaker
    daemon.speaker = cut_speaker(monkeypatch, cut_at=0.5)
    assert daemon.speak("Passing this chat to Sora.", 0) == "cut"


def test_a_line_said_to_its_last_sample_is_heard(daemon, monkeypatch):
    from cut_speaker import cut_speaker
    sp = daemon.speaker = cut_speaker(monkeypatch, cut_at=None)
    assert daemon.speak("Passing this chat to Sora.", 0) == "said"
    assert sp.line_writes == sp.slices and sp.streams[-1].aborted == 0
    assert sp.last_outcome == "completed"
    assert daemon._say_for(daemon._main, "Passing this chat to Sora.") is True


def test_a_line_with_no_audio_is_not_heard(daemon, monkeypatch):
    """Nothing came out -- no sentence to render -- so nothing was heard,
    even though nothing stopped it."""
    from cut_speaker import cut_speaker
    sp = daemon.speaker = cut_speaker(monkeypatch, cut_at=None)
    assert daemon.speak("", 0) == "unsaid"
    assert sp.last_outcome == "nothing"
    assert daemon._say_for(daemon._main, "") is False


def test_no_voice_is_still_not_heard(daemon, monkeypatch):
    daemon.speaker = None
    assert daemon.speak("Passing this chat to Sora.", 0) == "unsaid"
    assert daemon._say_for(daemon._main, "Passing this chat to Sora.") is False


def test_the_interrupt_set_before_the_line_is_unsaid(daemon, monkeypatch):
    from cut_speaker import cut_speaker
    sp = daemon.speaker = cut_speaker(monkeypatch, cut_at=None)
    daemon._interrupt.set()
    assert daemon.speak("Passing this chat to Sora.", 0) == "unsaid"
    assert sp.lines == 0


def test_a_speaker_that_does_not_report_counts_as_unheard(daemon, monkeypatch):
    """Failing closed: a speaker with no `last_outcome` (an old fake, or one
    whose say() raised before it set one) is not taken as a yes."""
    class Mute:
        name = requested = "mute"

        def say(self, text, watch=None):
            return 1.0

        def cancel(self):
            pass
    daemon.speaker = Mute()
    assert daemon.speak("Passing this chat to Sora.", 0) == "unsaid"
    assert daemon._say_for(daemon._main, "Passing this chat to Sora.") is False


def _gated_render(monkeypatch, sp, gate, error=False):
    """Every piece after the first waits for `gate` before rendering; one
    dropped meanwhile ends done and empty, as the real _render's does. With
    `error`, the second piece fails to render instead."""
    from cut_speaker import CutSpeaker
    real = CutSpeaker._render
    first = []

    def render(self, job):
        if not first:
            first.append(job.text)
            return real(self, job)
        if error:
            with self._ahead():
                job.error = RuntimeError("piper fell over")
                job.done = True
                self._cond.notify_all()
            return
        gate.wait(5)
        if job.dropped:
            with self._ahead():
                job.done = True
                self._cond.notify_all()
            return
        real(self, job)
    monkeypatch.setattr(CutSpeaker, "_render", render)


LINE = "I'll get Sora to do that. Sora will see this chat. It goes to llm.example.net."


def test_a_piece_dropped_mid_line_is_cut_not_said(daemon, monkeypatch):
    """forget() (or a cancel's flush) between two pieces marks the queued
    ones dropped and done, and sets no stop. The loop takes done-and-empty
    as finished, so without looking at `dropped` the line read as completed
    with its last sentence -- the endpoint's host -- never played."""
    import threading

    from cut_speaker import cut_speaker
    sp = daemon.speaker = cut_speaker(monkeypatch, cut_at=None, seconds=0.5)
    pieces = sp.pieces(LINE)
    assert len(pieces) >= 3
    gate = threading.Event()
    _gated_render(monkeypatch, sp, gate)
    real = sp._wrote

    def wrote():
        real()
        if sp.line_writes == 2 and not gate.is_set():
            sp.forget()             # e.g. a reply starting on this speaker
            gate.set()
    sp._wrote = wrote

    assert daemon.speak(LINE, 0) == "cut"
    assert 0 < sp.line_writes < sp.slices * len(pieces), "nothing was lost"
    assert sp.last_outcome == "stopped"
    assert not daemon._interrupt.is_set() and daemon.listening and daemon.may_speak


def test_a_render_error_mid_line_is_not_heard(daemon, monkeypatch):
    """The error is raised out of say() and speak(); _say_for catches it."""
    import threading

    from cut_speaker import cut_speaker
    sp = daemon.speaker = cut_speaker(monkeypatch, cut_at=None, seconds=0.5)
    _gated_render(monkeypatch, sp, threading.Event(), error=True)
    with pytest.raises(RuntimeError):
        daemon.speak(LINE, 0)
    assert sp.last_outcome == "stopped"
    assert daemon._say_for(daemon._main, LINE) is False
