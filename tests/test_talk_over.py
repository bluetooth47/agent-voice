"""Talking over a reply cuts the voice, never the work (multi-agent M6).

With extra agents, the barge watch firing used to cancel the speaking
agent's whole turn and open the capture for it, so "Sora, ..." said over
Theo killed Theo's work, and unnamed words went to Theo while the outline
said Sora was listening. Now a detection stops the audio and marks the
speaker `voice_cut`; who was listening (the mic floor's holder, else the
speaker) gets the capture; `_send` routes it once, a name winning; and the
speaker's later sentences are shown and not said. With one agent nothing
changed (test_headset holds the old behaviour: interrupt set, agent
cancelled).

Layers, as the plan asks:

- the routing table, one case per row, driven through the real speak(),
  the real barge watch (a stub detector: no audio, no numpy), the real
  frame loop (`tests/frame_loop.py`) and the real `_send`;
- the speaker's later sentences and its `cut` mark;
- `talk_over` as a pure table, the payload it reaches, and the idle poll;
- the advice a passing check prints, and the page's button and lines.

The disclosure cut by talking over it is in test_collab (TestHeard), where
the crew a pass needs is built.
"""
from __future__ import annotations

import ast
import queue
import re
import threading
import time
from pathlib import Path

import pytest

import frame_loop

ROOT = Path(__file__).resolve().parent.parent


# --- the pieces ----------------------------------------------------------------

class StubBarge:
    """BargeIn-shaped: fires on the `fire_on`th frame it is fed."""

    def __init__(self, fire_on=1):
        self.fire_on, self.fed, self.factor = fire_on, 0, 1.5

    def reset(self):
        self.fed = 0

    def feed(self, pcm):
        self.fed += 1
        return self.fed == self.fire_on


class GatedAgent:
    """Says its sentences, then keeps working (blocked on `gate`) until
    released or cancelled: a turn that is still busy when the person's
    capture is routed."""

    name = "claude"
    remembers = True
    levels = ("ask", "edits", "trusted")

    def __init__(self, sentences):
        self.sentences = list(sentences)
        self.cancelled = 0
        self.sent: list[str] = []
        self.gate = threading.Event()
        self.working = threading.Event()

    def send(self, text, session_id=None):
        from adapters.base import Chunk
        self.sent.append(text)
        for s in self.sentences:
            yield Chunk(text=s + " ", session_id="s-theo")
        self.working.set()
        self.gate.wait(10)

    def posture(self, level):
        return level

    def cancel(self):
        self.cancelled += 1
        self.gate.set()

    def prepare(self, *a, **k):
        pass


class Voice:
    """A speaker that reports how each line ended and calls the watch
    between chunks, as runtime.Speaker does."""

    chunks = 6

    def __init__(self):
        self.said: list[str] = []
        self.cancelled = 0
        self.last_outcome = "nothing"
        self.first_audio_at = None
        #: Called as (text, chunk) before each chunk's watch: where a test
        #: puts the person's voice into the microphone.
        self.cue = None
        #: The share a cut line reports, when a test needs one to the
        #: character rather than a whole number of chunks.
        self.cut_share = None

    def say(self, text, watch=None):
        self.said.append(text)
        self.last_outcome = "nothing"
        self.last_played_share = 0.0
        for i in range(self.chunks):
            self.first_audio_at = time.time()
            if self.cue is not None:
                self.cue(text, i)
            if watch is not None and watch():
                self.last_outcome = "stopped"
                if self.cut_share is not None:
                    self.last_played_share = self.cut_share
                return 0.0
            self.last_played_share = (i + 1) / self.chunks
        self.last_outcome = "completed"
        return 0.0

    def cancel(self):
        self.cancelled += 1


THEO_SAYS = ["The rollout is on track.", "Two hosts are left.", "Both tonight."]


@pytest.fixture
def talk(daemon, monkeypatch):
    """Theo (main, speaking a long answer on its own thread), Sora and Hazel;
    a headset-like barge-in (bargeIn on, a stub detector that fires on the
    first frame it hears). Every dispatch after the setup is recorded, with
    what Theo's turn looked like at that moment."""
    from crew import Persona
    d = daemon
    d.enabled, d.locked, d.yielded = True, False, False
    d.cfg._values["bargeIn"] = True
    d._main.name, d._main.label = "theo", "Theo"
    d._main.agent = GatedAgent(THEO_SAYS)
    d._main.speaker = Voice()
    for name in ("sora", "hazel"):
        q = d.crew[name] = Persona(name, {"name": name, "id": name, "label": name.title()})
        q.agent = GatedAgent([f"{name} here."])
        q.speaker = Voice()
    d.catch_up_flags = lambda p: True
    d.catch_up_one = lambda p: None
    d.pipe = type("P", (), {"conversation": False, "phrase": "theo",
                            "names": ["sora", "hazel"], "unheard": {}})()
    d.real_dispatch = d.dispatch
    d.sent = []
    yield d
    for p in d.personas():
        gate = getattr(p.agent, "gate", None)
        if gate is not None:
            gate.set()
    for p in d.personas():
        if p.thread is not None:
            p.thread.join(5)


def talk_over_theo(d, at=(0, 0)):
    """Theo starts his answer; the person talks over sentence `at[0]` as
    its chunk `at[1]` (counted from 0, of `Voice.chunks`) is about to play:
    by default the very start of the first, so nothing of it played. A
    sentence the reply loop joins to a short one after it ("Two hosts are
    left. Both tonight.") is one line to the speaker, found by its start.
    Returns once Theo is still working after saying (showing) the rest."""
    theo = d._main
    d._frames = queue.Queue()
    line, chunk = at
    words = theo.agent.sentences[line]

    def cue(text, i):
        if text.startswith(words) and i == chunk:
            d._frames.put(frame_loop.LOUD)  # what the person said over him
    theo.speaker.cue = cue
    d._barge = StubBarge(fire_on=1)
    assert d.real_dispatch(theo, "how is the rollout", {"transcript": "how is the rollout"})
    assert theo.agent.working.wait(5), "Theo's turn never got past its sentences"
    assert theo.voice_cut, f"nobody talked over {words!r}: said {theo.speaker.said}"
    return theo


def record_dispatches(d, monkeypatch, replace_theo=False):
    theo = d._main
    seen = {}

    def dispatch(p, text, last, clock=None, typed=False, command=None):
        d.sent.append((p.label, text))
        seen.setdefault("theo_at_dispatch", (theo.interrupt.is_set(),
                                             theo.agent.cancelled, theo.thread))
        if replace_theo and p is theo:
            return d.real_dispatch(p, text, last, clock, typed=typed, command=command)
        return True
    monkeypatch.setattr(d, "dispatch", dispatch)
    return seen


def crew_pipe(said):
    class Pipe(frame_loop.Pipe):
        pass
    pipe = Pipe(said=said)
    pipe.names = ("theo", "sora", "hazel")
    pipe.conversation = False
    pipe.heard_phrase = "theo"
    return pipe


def drive_capture(d, monkeypatch, said):
    items = [frame_loop.LOUD] * 3 + [frame_loop.QUIET] * 6 + [frame_loop.stop()]
    return frame_loop.drive(d, monkeypatch, items, pipe=crew_pipe(said))


def assert_not_cancelled(theo, thread):
    assert not theo.interrupt.is_set(), "the speaker's turn was interrupted"
    assert theo.agent.cancelled == 0, "the speaker's adapter was cancelled"
    assert theo.thread is thread and theo.busy, "the speaker's turn is not the same one"


# --- the routing table -------------------------------------------------------------
#
# | Speaking | Floor               | Said          | Goes to | The speaker            |
# | Theo     | Sora (open mic on)  | "Hazel, ..."  | Hazel   | voice cut, keeps working |
# | Theo     | Sora (open mic on)  | no name       | Sora    | voice cut, keeps working |
# | Theo     | Sora (open mic on)  | "Theo, ..."   | Theo    | replaced               |
# | Theo     | Theo / open mic off | no name       | Theo    | replaced               |
# | Theo     | anyone              | nothing       | nobody  | voice cut, keeps working |

@pytest.mark.parametrize("said,want", [
    ("Hazel, what time is it", ("Hazel", "what time is it")),
    ("and check the build too", ("Sora", "and check the build too")),
], ids=["named-other", "no-name-goes-to-the-floor"])
def test_another_agent_gets_it_and_the_speaker_keeps_working(talk, monkeypatch, said, want):
    """Rows 1 and 2. Mutations: open the capture for `_barged_by` again and
    row 2 goes to Theo; cancel at detection again and both see the speaker
    cancelled."""
    d = talk
    d.start_open_mic(d.crew["sora"], say=False)
    theo = talk_over_theo(d)
    thread = theo.thread
    assert theo.voice_cut and d._barged is not None
    assert_not_cancelled(theo, thread)
    seen = record_dispatches(d, monkeypatch)
    drive_capture(d, monkeypatch, said)
    assert d.sent == [want], d.sent             # exactly one dispatch
    assert seen["theo_at_dispatch"] == (False, 0, thread)
    assert_not_cancelled(theo, thread)
    # Said: only the sentence talked over; the rest was shown.
    assert theo.speaker.said == [THEO_SAYS[0]], theo.speaker.said
    assert theo.last.get("reply") == " ".join(THEO_SAYS)


@pytest.mark.parametrize("floor_on_theo", [True, False], ids=["floor-theo", "open-mic-off"])
def test_no_name_with_the_floor_on_the_speaker_is_a_new_request_to_it(
        talk, monkeypatch, floor_on_theo):
    """Row 4: the floor is Theo's (or nobody's): unnamed words are his, a
    new request, and the existing dispatch() replaces his turn."""
    d = talk
    if floor_on_theo:
        d.start_open_mic(d._main, say=False)
    theo = talk_over_theo(d)
    thread = theo.thread
    seen = record_dispatches(d, monkeypatch, replace_theo=True)
    drive_capture(d, monkeypatch, "actually make it Tuesday")
    assert d.sent == [("Theo", "actually make it Tuesday")], d.sent
    # Not cancelled by the barge: by the dispatch, which replaced the turn.
    assert seen["theo_at_dispatch"] == (False, 0, thread)
    assert theo.agent.cancelled == 1 and theo.thread is not thread


def test_naming_the_speaker_is_a_new_request_to_it(talk, monkeypatch):
    """Row 3: "Theo, never mind, do X" with the floor on Sora."""
    d = talk
    d.start_open_mic(d.crew["sora"], say=False)
    theo = talk_over_theo(d)
    thread = theo.thread
    seen = record_dispatches(d, monkeypatch, replace_theo=True)
    drive_capture(d, monkeypatch, "Theo, never mind, do X")
    assert d.sent == [("Theo", "never mind, do X")], d.sent
    assert seen["theo_at_dispatch"] == (False, 0, thread)
    assert theo.agent.cancelled == 1 and theo.thread is not thread


def test_nothing_intelligible_goes_to_nobody_and_the_speaker_keeps_working(talk, monkeypatch):
    """Row 5: a cough. Nothing dispatched; the voice stays cut, the work goes
    on. Before M6 the same cough cancelled the whole turn."""
    d = talk
    d.start_open_mic(d.crew["sora"], say=False)
    theo = talk_over_theo(d)
    thread = theo.thread
    record_dispatches(d, monkeypatch)
    drive_capture(d, monkeypatch, "")
    assert d.sent == []
    assert_not_cancelled(theo, thread)
    assert theo.voice_cut


def test_the_capture_is_opened_for_the_listener(talk, monkeypatch):
    """The card that says "hearing" is the one with the outline: Sora's."""
    d = talk
    d.start_open_mic(d.crew["sora"], say=False)
    talk_over_theo(d)
    record_dispatches(d, monkeypatch)
    payloads, _ = drive_capture(d, monkeypatch, "and the build")
    hearing = [p for _, p in payloads if p.get("state") == "capture"]
    assert hearing, "no capture was published"
    cards = {c["id"]: c for c in hearing[0]["cards"]}
    assert cards["sora"]["state"] == "hearing" and cards["sora"]["floor"]
    assert cards["main"]["state"] in ("thinking", "working")
    assert cards["main"]["cut"] is True


def test_the_floor_keeps_listening_while_the_speaker_works(talk, monkeypatch):
    """After the routed sentence, the next one goes to Sora too, by her open
    mic window, while Theo is still working with his voice cut: a speaker
    that says nothing more holds no window shut. Mutation: let a cut owner
    block the window again (`_due_follow_up_blocked`) and the second
    sentence is never heard."""
    d = talk
    d.start_open_mic(d.crew["sora"], say=False)
    theo = talk_over_theo(d)
    record_dispatches(d, monkeypatch)
    texts = ["and check the build too", "and the docs"]

    class Pipe(frame_loop.Pipe):
        def new_utterance(self, names=()):
            self.said = texts.pop(0) if len(texts) > 1 else texts[0]
            return super().new_utterance(names)
    pipe = Pipe()
    pipe.names, pipe.conversation, pipe.heard_phrase = ("theo", "sora", "hazel"), False, "theo"
    items = ([frame_loop.LOUD] * 3 + [frame_loop.QUIET] * 6
             + [frame_loop.QUIET] * 2 + [frame_loop.LOUD] * 3 + [frame_loop.QUIET] * 6
             + [frame_loop.stop()])
    frame_loop.drive(d, monkeypatch, items, pipe=pipe)
    assert d.sent == [("Sora", "and check the build too"), ("Sora", "and the docs")], d.sent
    assert theo.busy and theo.agent.cancelled == 0


@pytest.mark.parametrize("heard", ["the rollout is on track", "two hosts"],
                         ids=["a-whole-line", "the-part-that-played"])
def test_our_own_voice_heard_back_is_not_sent(talk, monkeypatch, capsys, heard):
    """Echo that slipped past the detector: the transcript is what Theo
    actually said -- his first sentence whole, and of his second the
    "Two hosts" that played before he was cut after one chunk of six (a
    sixth of its characters, carried to the end of the word under way).
    Dropped, as M3 drops a name heard back."""
    d = talk
    d.start_open_mic(d.crew["sora"], say=False)
    theo = talk_over_theo(d, at=(1, 1))
    assert theo.speaker.said[0] == THEO_SAYS[0] and len(theo.speaker.said) == 2
    assert [w for _, w in d._played_lately] == [THEO_SAYS[0], "Two hosts"]
    record_dispatches(d, monkeypatch)
    drive_capture(d, monkeypatch, heard)
    assert d.sent == []
    assert "only our own voice" in capsys.readouterr().out


def test_a_bare_stop_said_over_the_reply_stops_the_speaker(talk, monkeypatch):
    """An explicit stop is one of the two things that end a turn; said over
    Theo it is Theo's, not the floor holder's."""
    d = talk
    d.start_open_mic(d.crew["sora"], say=False)
    theo = talk_over_theo(d)
    stopped = []
    monkeypatch.setattr(d.collab, "stop_from", lambda p: stopped.append(p.label))
    record_dispatches(d, monkeypatch)
    drive_capture(d, monkeypatch, "stop")
    assert d.sent == [] and stopped == ["Theo"]
    assert theo.interrupt.is_set() and theo.agent.cancelled == 1


# --- what was said over the reply is the person's, unless it is our echo ---------
#
# The echo filter (`_own_voice_back`) runs after "stop" and "full stop", and
# judges against what actually played (`_played_lately`): a whole line said,
# the part of a cut one that played. A capture of one or two words is an
# echo only when it is exactly the last words that played (`heard_last`).
# Mutations, each seen red once: the filter moved back above the stop
# branches (the two "ends on it" cases); `heard_back` in place of the
# short-word rule (the bare name and the "yes"); the whole text, or a word
# count, stored for a cut line in note_played (words past the part that
# played, and the two long-word sentences).

def theo_will_say(d, sentences):
    d._main.agent = GatedAgent(sentences)


@pytest.mark.parametrize("says,at", [
    (["I can stop the build if you want.", "Two hosts are left tonight."], (1, 2)),
    (["If the tests fail again I will stop.", "Then I report back to you."], (1, 0)),
], ids=["the-reply-holds-stop", "the-reply-ends-on-stop"])
def test_stop_said_over_a_reply_that_said_stop_still_stops(talk, monkeypatch, says, at):
    d = talk
    theo_will_say(d, says)
    d.start_open_mic(d.crew["sora"], say=False)
    theo = talk_over_theo(d, at=at)
    stopped = []
    monkeypatch.setattr(d.collab, "stop_from", lambda p: stopped.append(p.label))
    record_dispatches(d, monkeypatch)
    drive_capture(d, monkeypatch, "stop")
    assert d.sent == [] and stopped == ["Theo"]
    assert theo.interrupt.is_set() and theo.agent.cancelled == 1


@pytest.mark.parametrize("says,at", [
    (["That is a full stop for the deploy.", "Two hosts are left tonight."], (1, 2)),
    (["What this needs is a full stop.", "Then I report back to you."], (1, 0)),
], ids=["the-reply-holds-it", "the-reply-ends-on-it"])
def test_full_stop_said_over_a_reply_that_said_it_still_stops_everyone(
        talk, monkeypatch, says, at):
    d = talk
    theo_will_say(d, says)
    d.start_open_mic(d.crew["sora"], say=False)
    talk_over_theo(d, at=at)
    called = []
    monkeypatch.setattr(d, "full_stop", lambda *a, **k: called.append(1))
    record_dispatches(d, monkeypatch)
    drive_capture(d, monkeypatch, "full stop")
    assert called == [1] and d.sent == []


ASK_HAZEL = ["Ask Hazel about it when she is free.", "Two hosts are left tonight."]
NO_HAZEL = ["The rollout is on track for this evening.", "Two hosts are left tonight."]


@pytest.mark.parametrize("heard,want", [
    ("Hazel, check the docs", [("Hazel", "check the docs")]),
    ("Hazel", []),                              # a bare name sends nothing
], ids=["named-request", "bare-name"])
def test_a_name_the_reply_held_is_routed_and_moves_no_floor(talk, monkeypatch, capsys,
                                                            heard, want):
    """Route, don't move (the person's choice, M6 review round 2). Over a
    reply that said "Ask Hazel about it", the person's "Hazel, ..." is not an
    echo -- the filter judges what played, and a short capture only by the
    last words out -- so it is routed to Hazel. But M3's rule decides the
    floor: a name found in what the agents just said moves nothing, so Sora
    keeps it. Mutations: `heard_back` in place of the short-word rule (the
    bare name is dropped as an echo before it is routed); the round-1
    played-only judgement of the name for the floor (the floor moves)."""
    d = talk
    theo_will_say(d, ASK_HAZEL)
    d.start_open_mic(d.crew["sora"], say=False)
    talk_over_theo(d, at=(1, 2))
    record_dispatches(d, monkeypatch)
    drive_capture(d, monkeypatch, heard)
    out = capsys.readouterr().out
    assert "only our own voice" not in out
    assert "(talked over: for Hazel, by name)" in out
    assert d.sent == want, d.sent
    assert d.open_mic is d.crew["sora"], "the floor moved on a name the reply held"


@pytest.mark.parametrize("heard,want", [
    ("Hazel, check the docs", [("Hazel", "check the docs")]),
    ("Hazel", []),
], ids=["named-request", "bare-name"])
def test_a_name_the_agents_did_not_say_moves_the_floor(talk, monkeypatch, heard, want):
    """The other half of M3's rule, over a reply with no "Hazel" in it.
    Mutation: let every name over a reply leave the floor alone and it
    stays on Sora."""
    d = talk
    theo_will_say(d, NO_HAZEL)
    d.start_open_mic(d.crew["sora"], say=False)
    talk_over_theo(d, at=(1, 2))
    record_dispatches(d, monkeypatch)
    drive_capture(d, monkeypatch, heard)
    assert d.sent == want, d.sent
    assert d.open_mic is d.crew["hazel"]


def test_a_bare_name_that_was_the_last_word_out_is_an_echo(talk, monkeypatch, capsys):
    """The other side of the short-word rule: the reply ended on "Hazel" and
    the microphone caught exactly that."""
    d = talk
    theo_will_say(d, ["That one is for Hazel.", "Then I report back to you."])
    d.start_open_mic(d.crew["sora"], say=False)
    talk_over_theo(d, at=(1, 0))
    record_dispatches(d, monkeypatch)
    drive_capture(d, monkeypatch, "Hazel")
    assert "only our own voice" in capsys.readouterr().out
    assert d.open_mic is d.crew["sora"] and d.sent == []


def test_yes_said_over_yes_or_no_is_an_answer(talk, monkeypatch):
    d = talk
    theo_will_say(d, ["Shall I deploy it tonight, yes or no?", "Then I report back to you."])
    d.start_open_mic(d.crew["sora"], say=False)
    talk_over_theo(d, at=(1, 0))
    record_dispatches(d, monkeypatch)
    drive_capture(d, monkeypatch, "yes")
    assert d.sent == [("Sora", "yes")], d.sent


def test_words_past_the_part_that_played_are_the_persons(talk, monkeypatch):
    """Only "Two hosts" of "Two hosts are left" came out of the speaker, so
    "two hosts are left" heard over it is the person's (mutation: remember
    the whole text of a cut line and it is dropped as an echo)."""
    d = talk
    d.start_open_mic(d.crew["sora"], say=False)
    talk_over_theo(d, at=(1, 1))
    assert [w for _, w in d._played_lately][-1] == "Two hosts"
    record_dispatches(d, monkeypatch)
    drive_capture(d, monkeypatch, "two hosts are left")
    assert d.sent == [("Sora", "two hosts are left")], d.sent


ASK_SORA_LATE = ("Okay so I will ask Sora about it, and then the deployment "
                 "documentation is regenerated.")
ASK_SORA_EARLY = "Unfortunately the comprehensive infrastructure migration means: ask Sora to fix it."


@pytest.mark.parametrize("line,upto,heard,want", [
    # Cut after "it,": a real echo of the part that played is dropped. Counted
    # in words, the share remembered only "Okay so I will ask Sora" and this
    # went to Sora as a request.
    (ASK_SORA_LATE, "Okay so I will ask Sora about it,", "ask Sora about it", []),
    # Cut after "migration": the person's own "ask Sora" is sent. Counted in
    # words, the share remembered "...means: ask Sora" and this was dropped.
    (ASK_SORA_EARLY, "Unfortunately the comprehensive infrastructure migration",
     "ask Sora", [("Sora", "ask Sora")]),
], ids=["long-words-after-the-cut", "long-words-before-it"])
def test_what_played_is_cut_by_characters_not_words(talk, monkeypatch, line, upto, heard, want):
    """The speaker's share is of characters, so the part remembered as
    played is cut in characters and carried to the end of the word under way
    (M6 review round 2). Mutation: count it in words again
    (`words[:math.ceil(part * len(words))]`) and both go the wrong way."""
    d = talk
    theo_will_say(d, ["The rollout is on track for this evening.", line,
                      "Both hosts go tonight after the backups."])
    d._main.speaker.cut_share = len(upto) / len(line)
    d.start_open_mic(d.crew["sora"], say=False)
    talk_over_theo(d, at=(1, 1))
    played = [w for _, w in d._played_lately][-1]
    record_dispatches(d, monkeypatch)
    drive_capture(d, monkeypatch, heard)
    assert d.sent == want, (d.sent, played)
    assert played == upto


def test_the_cut_is_carried_to_the_end_of_the_word_under_way(daemon):
    d = daemon
    d._played_lately.clear()
    d.note_played(ASK_SORA_LATE, "cut", len("Okay so I will ask So") / len(ASK_SORA_LATE))
    d.note_played(ASK_SORA_EARLY, "cut", len("Unfortunately ") / len(ASK_SORA_EARLY))
    d.note_played("one two", "cut", 1.0)
    assert [w for _, w in d._played_lately] == [
        "Okay so I will ask Sora", "Unfortunately", "one two"]


def test_heard_last():
    from speech_text import heard_last
    assert heard_last("two hosts", "Two hosts")
    assert heard_last("Stop.", "If the tests fail again I will stop.")
    assert heard_last("full stop", "What this needs is a full stop.")
    assert not heard_last("hazel", "Ask Hazel about it.")
    assert not heard_last("yes", "Shall I deploy it, yes or no?")
    assert not heard_last("two hosts", "Two hosts are")
    assert not heard_last("a b c", "c")          # longer than what was said
    assert not heard_last("", "anything")
    assert not heard_last("anything", "")


def test_played_share():
    from runtime import _Render, played_share

    def job(text, samples, done=True, dropped=False):
        j = _Render(text, {})
        j.chunks = [[0] * samples] if samples else []
        j.done, j.dropped = done, dropped
        return j
    rate = 100
    # One piece: 10 characters in 2 s, so 1 s is half of it.
    assert played_share([job("a" * 10, 200)], 1.0, rate) == 0.5
    # The second piece not rendered yet: reckoned at the first's rate.
    assert played_share([job("a" * 10, 200), job("b" * 10, 0, done=False)],
                        1.0, rate) == 0.25
    assert played_share([job("a" * 10, 200)], 9.0, rate) == 1.0     # clamped
    # Nothing rendered whole: too little to measure the rest by.
    assert played_share([job("a" * 10, 50, done=False)], 0.5, rate) is None
    assert played_share([job("a" * 10, 200, dropped=True)], 0.5, rate) is None
    assert played_share([], 0.0, rate) is None


@pytest.mark.parametrize("cut_at,want", [(0.5, 0.5), (None, 1.0)], ids=["cut", "whole"])
def test_the_real_speaker_says_how_much_played(monkeypatch, cut_at, want):
    """runtime.Speaker.say, over a fake output stream (no numpy, no audio)."""
    from cut_speaker import cut_speaker
    sp = cut_speaker(monkeypatch, cut_at=cut_at)
    sp.say("The rollout is on track.")
    assert sp.last_outcome == ("stopped" if cut_at else "completed")
    assert sp.last_played_share == pytest.approx(want, abs=1.5 / sp.slices)


def test_what_played_is_remembered_by_outcome(daemon):
    d = daemon
    d._played_lately.clear()
    d.note_played("one two three four", "said")
    d.note_played("five six seven eight", "cut", 0.3)    # "five s" of 20
    d.note_played("nine ten", "cut", None)          # cannot say how far: nothing
    d.note_played("eleven twelve", "unsaid")
    d.note_played("thirteen", "cut", 0.0)
    assert [w for _, w in d._played_lately] == ["one two three four", "five six"]


# --- whoever was listening, and what stands in a barge's way --------------------------

def test_no_name_with_the_floor_holder_busy_goes_to_the_speaker(talk, monkeypatch):
    """Manager's decision (plan row 4): Sora holds the floor and is working
    on a turn of her own, which has no window, so unnamed words said over
    Theo go to Theo -- exactly once -- and Sora keeps the floor and her
    turn. Mutation: drop the `listener.busy` line in `_talk_over_listener`
    and they go to Sora, replacing her turn."""
    d = talk
    sora = d.crew["sora"]
    d.start_open_mic(sora, say=False)
    d._frames, d._barge = queue.Queue(), StubBarge(fire_on=10 ** 6)
    assert d.real_dispatch(sora, "check the build", {"transcript": "check the build"})
    assert sora.agent.working.wait(5)
    sora_thread = sora.thread
    theo = talk_over_theo(d)
    record_dispatches(d, monkeypatch)
    drive_capture(d, monkeypatch, "and the docs")
    assert d.sent == [("Theo", "and the docs")], d.sent
    assert d.open_mic is sora
    assert sora.busy and sora.thread is sora_thread and sora.agent.cancelled == 0
    assert theo.agent.cancelled == 0


@pytest.mark.parametrize("pending", ["invite", "undo"])
def test_a_waiting_window_does_not_run_ahead_of_the_barge(talk, monkeypatch, pending):
    """A Continue window for Sora, or the seconds in which "no" undoes a
    closed open mic, were waiting when the person talked over Theo: the
    capture is the barge's, so the words are Theo's (the floor is nobody's)
    and not swallowed by the other window. Mutation: drop either branch's
    `self._barged is None` and the words go to Sora, or are dropped as not
    an undo."""
    d = talk
    sora = d.crew["sora"]
    theo = talk_over_theo(d)
    if pending == "invite":
        d.invite(sora)
        d._invite = (sora, time.time() + 600)
    else:
        monkeypatch.setattr(d.cfg, "commands_in_sentences", lambda: "anywhere")
        d._undo = {"command": "close_mic", "found": None, "before": sora, "after": None,
                   "persona": sora, "at": time.time(), "gen": d._open_mic_gen,
                   "until": time.time() + 600}
        assert d.undo_due() > 0
    record_dispatches(d, monkeypatch)
    drive_capture(d, monkeypatch, "and the docs")
    assert d.sent == [("Theo", "and the docs")], d.sent
    assert theo.agent.cancelled == 0


def test_a_talk_over_waiting_at_a_lock_does_not_survive_it(talk, monkeypatch):
    """The person talks over Theo; the screen locks before the run loop has
    turned that into a capture. After the unlock no capture opens from audio
    recorded before the lock, and nothing is sent. Driven: the lock reaches
    the loop only as the flag (the poll is stubbed), so it is the run loop's
    not-listening branch that forgets it. Mutation: remove that branch's
    `_forget_talk_over` call and the unlock sends the old words to Sora."""
    d = talk
    d.start_open_mic(d.crew["sora"], say=False)
    theo = talk_over_theo(d)
    assert d._barged is not None and theo.cut_shown
    record_dispatches(d, monkeypatch)
    seen = {}

    def lock():
        d.locked = True

    def unlock():
        seen.update(barged=d._barged, listener=d._barged_listener, mark=theo.cut_shown)
        d.locked = False
    items = ([lock] + [frame_loop.QUIET] * 8 + [unlock]
             + [frame_loop.LOUD] * 3 + [frame_loop.QUIET] * 6 + [frame_loop.stop()])
    payloads, _ = frame_loop.drive(d, monkeypatch, items,
                                   pipe=crew_pipe("and check the build too"))
    assert d.sent == [], d.sent
    assert not [p for _, p in payloads if p.get("state") in ("capture", "transcribing")]
    assert seen == {"barged": None, "listener": None, "mark": False}


@pytest.mark.parametrize("how", ["lock", "lent"])
def test_the_transition_itself_forgets_the_talk_over(talk, monkeypatch, how):
    """Told at the moment (`agentvoice lock`, or another program recording),
    not only when the loop next looks: `_lock_ends_open_mic` forgets the
    waiting barge, who said and who heard it, and the marks. Mutation:
    remove its `_forget_talk_over` call and all four survive."""
    d = talk
    d.start_open_mic(d.crew["sora"], say=False)
    theo = talk_over_theo(d)
    assert d._barged is not None and d._barged_listener is not None
    if how == "lock":
        assert d.apply_lock_command("lock")
    else:
        d.yielded = True
        d._lock_ends_open_mic()
    assert (d._barged, d._barged_by, d._barged_listener, theo.cut_shown) == \
        (None, None, None, False)


def test_a_mute_forgets_the_talk_over_and_keeps_the_mark(talk, monkeypatch):
    """A mute closes the microphone and hides nothing: the waiting barge
    goes, the card keeps its `cut` mark."""
    d = talk
    d.start_open_mic(d.crew["sora"], say=False)
    theo = talk_over_theo(d)
    record_dispatches(d, monkeypatch)
    seen = {}

    def mute():
        d.enabled = False

    def look():
        seen.update(barged=d._barged, mark=theo.cut_shown)
    frame_loop.drive(d, monkeypatch, [mute] + [frame_loop.QUIET] * 8 + [look, frame_loop.stop()],
                     pipe=crew_pipe("and check the build too"))
    assert seen == {"barged": None, "mark": True}
    assert d.sent == []


def test_a_stop_said_over_an_announcement_cuts_it(talk, monkeypatch, capsys):
    """M5's one stop_agent() (review round 4): a bare "stop" said over a
    line Sora is saying unprompted cuts that line -- interrupt and speaker
    -- and never her adapter, as the Stop on her card does. Mutation: put
    back the inline stop_from and stop(), which reach only a busy turn, and
    the announcement plays on."""
    d = talk
    sora = d.crew["sora"]
    monkeypatch.setattr(d, "_announcing", sora)
    d._frames = queue.Queue()
    d._frames.put(frame_loop.LOUD)
    d._barge = StubBarge(fire_on=1)
    with d._as(sora):
        assert d.speak("My background task has finished.", 0) == "cut"
    assert d._barged_by is sora and not sora.busy
    stopped = []
    monkeypatch.setattr(d.collab, "stop_from", lambda p: stopped.append(p.label))
    record_dispatches(d, monkeypatch)
    drive_capture(d, monkeypatch, "stop")
    assert d.sent == [] and stopped == ["Sora"]
    assert sora.interrupt.is_set() and sora.speaker.cancelled == 1
    assert sora.agent.cancelled == 0
    out = capsys.readouterr().out
    assert "(talked over: stop is for Sora)" in out and "cutting Sora's line" in out


def test_the_journal_says_who_it_went_to_and_not_what(talk, monkeypatch, capsys):
    d = talk
    d.start_open_mic(d.crew["sora"], say=False)
    talk_over_theo(d)
    record_dispatches(d, monkeypatch)
    drive_capture(d, monkeypatch, "and check the build too")
    out = capsys.readouterr().out
    assert out.count("heard you over us") == 1
    assert "voice cut, Theo keeps working" in out
    assert out.count("(talked over: for Sora)") == 1
    assert "check the build" not in out         # logSpeech is off


# --- the speaker's later sentences --------------------------------------------------

def cut_cards(d):
    """The ids of the cards listed now whose exchange is marked cut."""
    _, extra = d._compose("listening", {})
    return [c["id"] for c in extra.get("cards", ()) if c["cut"]]


def listed(d):
    _, extra = d._compose("listening", {})
    return [c["id"] for c in extra.get("cards", ())]


def record_cards(d, monkeypatch):
    """Every payload's cards as written to the state file, by id."""
    got = []
    real = d.state._write

    def write(state, extra):
        real(state, extra)
        got.append({c["id"]: c for c in (d.state._last.get("cards") or [])})
    monkeypatch.setattr(d.state, "_write", write)
    return got


def test_the_rest_is_shown_not_said_and_cut_fades_with_the_reply(talk, monkeypatch):
    """The rest of the answer is on the card, not said, flagged `cut`. When
    the turn ends the card leaves the list like any finished reply -- `cut`
    is never by itself a reason to list it -- and its last listing carried
    the whole reply and `cut`, which is what the HUD lingers for hudLingerMs
    and fades (the person's choice in review round 2: fade with the reply;
    `test_a_lingering_row_keeps_cut` holds the QML half). Mutation: make
    `cut` a reason to list a card and Theo stays listed after his turn."""
    d = talk
    d.pipe.conversation = True      # follow-up windows on: none opens for him
    payloads = record_cards(d, monkeypatch)
    theo = talk_over_theo(d)
    assert theo.speaker.said == [THEO_SAYS[0]]
    assert theo.last["reply"] == " ".join(THEO_SAYS)
    _, extra = d._compose("listening", {})
    main = next(c for c in extra["cards"] if c["id"] == "main")
    assert main["cut"] is True and main["marks"] == []
    assert main["state"] in ("thinking", "working")
    assert "Both tonight." in main["reply"]
    theo.agent.gate.set()
    theo.thread.join(5)
    assert not theo.voice_cut
    assert not theo.follow_up, "a reply talked over opened a window for itself"
    # Gone from the list at the turn's end, as any finished reply is ...
    assert "main" not in listed(d), "cut kept a finished card listed"
    assert payloads and "main" not in payloads[-1]
    # ... and the listing it left from carried the whole reply, cut.
    last = [p["main"] for p in payloads if "main" in p][-1]
    assert last["cut"] is True and "Both tonight." in last["reply"]


def test_cut_stays_with_the_exchange_while_it_is_shown(talk):
    """Listed again for another reason -- here the floor -- while that
    exchange is still the one shown, the card still says cut; the next
    request to him is a new exchange, with its voice and no `cut`.
    Mutations: drop the `cut_shown` half of the condition, or its clearing
    in dispatch(), and one of the two asserts goes."""
    d = talk
    theo = talk_over_theo(d)
    theo.agent.gate.set()
    theo.thread.join(5)
    d.start_open_mic(theo, say=False)
    assert cut_cards(d) == ["main"]
    theo.agent = GatedAgent(["Fresh answer."])
    theo.agent.gate.set()
    d._frames = queue.Queue()
    assert d.real_dispatch(theo, "again", {"transcript": "again"})
    assert cut_cards(d) == []
    theo.thread.join(5)
    assert theo.speaker.said[-1] == "Fresh answer."
    assert cut_cards(d) == []


def test_cut_is_not_on_the_lock_screen_nor_after_it(talk):
    d = talk
    theo = talk_over_theo(d)
    assert cut_cards(d) == ["main"]
    assert d.apply_lock_command("lock")
    state, extra = d._compose("listening", {})
    assert state == "locked" and "cards" not in extra
    assert "cut" not in str(extra)
    assert d.apply_lock_command("unlock")
    theo.agent.gate.set()
    theo.thread.join(5)
    d.start_open_mic(theo, say=False)
    assert "main" in listed(d) and cut_cards(d) == []


def test_cut_goes_when_the_readout_clears(talk):
    """An exchange cleared from the readout is stale: `cut` goes with its
    words."""
    d = talk
    theo = talk_over_theo(d)
    theo.agent.gate.set()
    theo.thread.join(5)
    d.start_open_mic(theo, say=False)
    assert cut_cards(d) == ["main"]
    d._readout_cleared()
    assert not theo.cut_shown and cut_cards(d) == []


def test_a_lingering_row_keeps_cut():
    """The QML half of "fade with the reply": syncCards copies the card's
    `cut` into its row, the leaving branch -- which drops marks, outline and
    state at once (finding 3) -- leaves `cut` alone, and the card draws the
    note from its own `cut` in fixed words, not through the marks."""
    hud = (ROOT / "Hud.qml").read_text()
    sync = hud[hud.index("function syncCards()"):]
    sync = sync[:sync.index("\n  }\n")]
    assert "cut: c.cut === true," in sync
    leaving = sync[sync.index("if (seen[r.cardId] === true) continue"):]
    assert "cut" not in leaving
    assert "cut: row.model.cut" in hud
    card = (ROOT / "ui" / "HudCard.qml").read_text()
    assert "property bool cut: false" in card
    note = card[card.index("visible: card.stacked && card.cut"):]
    assert note.index('text: "Voice cut: text only"') < note.index("}")
    assert '"cut"' not in card[card.index("function markWords("):card.index("function markRows(")]


def test_cut_sentences_publish_thinking_not_speaking(talk, monkeypatch):
    """Shown and not said, a sentence after the cut must not tell the
    readout (state, `live`) that Theo is speaking: he is working, silently.
    Mutation: have `_voice_state` give "speaking" again and the cut
    sentences publish it."""
    import crew
    d = talk
    theo = d._main
    published = []
    real = crew.View.publish

    def publish(view, state, **extra):
        if view.persona is theo:
            published.append((state, bool(theo.voice_cut)))
        return real(view, state, **extra)
    monkeypatch.setattr(crew.View, "publish", publish)
    talk_over_theo(d)
    after = [state for state, cut in published if cut]
    assert after and set(after) == {"thinking"}, published
    state, extra = d._compose("listening", {})
    assert state == "thinking", state
    assert extra["live"][theo.id] == "thinking"


def test_a_cut_line_said_by_the_run_loop_lasts_only_that_moment(talk, monkeypatch):
    """A voice cut on an agent with no turn (a line the loop says in its
    voice) is gone by the loop's next look, so its next line is heard."""
    d = talk
    d._frames = None
    sora = d.crew["sora"]
    sora.voice_cut = True
    with d._as(sora):
        assert d.speak("Okay.", 0) == "cut"
    assert sora.speaker.said == []
    # The run loop's next look (frame loop: nothing to hear, then stop).
    record_dispatches(d, monkeypatch)
    frame_loop.drive(d, monkeypatch, [frame_loop.QUIET, frame_loop.stop()],
                     pipe=crew_pipe(""))
    assert not sora.voice_cut
    with d._as(sora):
        assert d.speak("Okay.", 0) == "said"
    assert sora.speaker.said == ["Okay."]


def talk_over_a_loop_line(d, monkeypatch, who):
    """The run loop says a line in `who`'s voice with no turn of its own
    under way (as _say_for says "Passing this chat to Hazel."), the person
    talks over it, and the loop takes its next look."""
    d._frames = queue.Queue()
    d._frames.put(frame_loop.LOUD)
    d._barge = StubBarge(fire_on=1)
    with d._as(who):
        assert d.speak("Passing this chat to Hazel.", 0) == "cut"
    assert who.voice_cut and not who.busy
    # Before the loop's next look too: a voice cut with no turn under way
    # marks no card (mutation: drop `p.busy` from the card's condition).
    if d.open_mic is who:
        assert card_of(d, who.id)["cut"] is False
    record_dispatches(d, monkeypatch)
    frame_loop.drive(d, monkeypatch, [frame_loop.QUIET, frame_loop.stop()],
                     pipe=crew_pipe(""))
    assert not who.voice_cut


def card_of(d, ident):
    _, extra = d._compose("listening", {})
    return next(c for c in extra["cards"] if c["id"] == ident)


def test_a_loop_line_talked_over_does_not_mark_the_last_exchange(talk, monkeypatch):
    """Review round 3: Sora's last exchange was heard in full; a line the loop
    said in her voice afterwards was talked over. That line is cut, her
    exchange is not, and her card (listed for the floor) says no `cut`.
    Mutation: set `cut_shown` for any talk-over again (drop `who.busy and
    self._in_turn()`) and the card says cut."""
    d = talk
    sora = d.crew["sora"]
    d.start_open_mic(sora, say=False)
    sora.last = {"transcript": "is the build green", "reply": "The build is green."}
    talk_over_a_loop_line(d, monkeypatch, sora)
    assert d.open_mic is sora
    card = card_of(d, "sora")
    assert card["reply"] == "The build is green."
    assert card["cut"] is False and not sora.cut_shown


def test_an_empty_card_never_says_cut(talk, monkeypatch):
    """Review round 3: Sora with no exchange, holding the floor, a loop line
    in her voice talked over: her card is idle with no reply, and no `cut`
    -- the HUD would draw "Voice cut: text only" on an empty card."""
    d = talk
    sora = d.crew["sora"]
    d.start_open_mic(sora, say=False)
    talk_over_a_loop_line(d, monkeypatch, sora)
    assert d.open_mic is sora
    card = card_of(d, "sora")
    assert (card["state"], card["reply"], card["cut"]) == ("idle", "", False)


def test_the_composer_gives_cut_only_with_a_reply():
    """The contract's rule, in the composer and not only in the fixtures.
    Mutation: drop the `and reply` and the empty card says cut."""
    from hud_cards import Mic, Record, compose
    open_mic = {"id": "sora", "label": "Sora", "until": 9}
    for reply, want in (("", False), ("The build is green.", True)):
        out = compose([Record(id="main", label="Theo"),
                       Record(id="sora", label="Sora", reply=reply, cut=True)],
                      Mic(), open_mic)
        sora = next(c for c in out["cards"] if c["id"] == "sora")
        assert sora["cut"] is want, (reply, sora)


def test_a_bare_name_the_reply_held_says_why_it_did_nothing(talk, monkeypatch, capsys):
    """Review round 3: "Hazel" over "Ask Hazel about it" moves nothing by
    M3's rule; a control that does nothing must say why. The HUD's note is
    fixed words around her label, and the journal gets no words of it.
    Mutation: drop the `_note_bare_name` call and there is no notice."""
    d = talk
    theo_will_say(d, ASK_HAZEL)
    d.start_open_mic(d.crew["sora"], say=False)
    talk_over_theo(d, at=(1, 2))
    record_dispatches(d, monkeypatch)
    payloads, _ = drive_capture(d, monkeypatch, "Hazel")
    notes = [p.get("notice", "") for _, p in payloads if p.get("notice")]
    assert "heard Hazel — say what it's for" in notes, notes
    assert d.wake_note_line() == "heard Hazel — say what it's for"
    assert d.sent == [] and d.open_mic is d.crew["sora"]
    assert "say what it" not in capsys.readouterr().out


def test_with_one_agent_nothing_changes(daemon):
    """No crew: the barge watch interrupts and cancels as it always did, and
    voice_cut is never set."""
    daemon.cfg._values["bargeIn"] = True
    daemon._frames = queue.Queue()
    daemon._frames.put(frame_loop.LOUD)
    daemon._barge = StubBarge(fire_on=1)
    assert daemon._barge_watch()() is True
    assert daemon._interrupt.is_set() and daemon.agent.cancelled
    assert not daemon._main.voice_cut and daemon._barged_listener is None


# --- talk_over -----------------------------------------------------------------------

@pytest.mark.parametrize("barge_in,on_headset,output,want", [
    (True, True, (False, "Speakers"), (True, "calibrated")),
    (True, False, None, (True, "calibrated")),
    (False, True, (True, "Shokz"), (True, "headset")),
    # Sage's two: a headset with interrupting switched off ...
    (False, False, (True, "Shokz"), (False, "headset-off")),
    # ... and a room that passed the check with bargeIn still off.
    (False, True, (False, "Speakers"), (False, "off")),
    (False, False, (False, "Speakers"), (False, "off")),
    (False, True, None, (False, "unknown")),
    (False, False, None, (False, "unknown")),
])
def test_talk_over_table(barge_in, on_headset, output, want):
    from wake_listen import TALK_OVER_WHYS, talk_over_state
    got = talk_over_state(barge_in, on_headset, output)
    assert (got["available"], got["why"]) == want
    assert set(got) == {"available", "why"} and got["why"] in TALK_OVER_WHYS


def test_talk_over_agrees_with_barge_wanted(daemon, monkeypatch):
    """The table is barge_wanted read the other way round: available exactly
    when a reply would be listened over."""
    import headset
    for barge_in in (True, False):
        for on_headset in (True, False):
            for output in ((True, "Shokz"), (False, "Speakers"), None):
                daemon.cfg._values.update(bargeIn=barge_in, bargeOnHeadset=on_headset)
                monkeypatch.setattr(headset, "default_output", lambda o=output: o)
                daemon._output_at = 0.0
                daemon._output = output
                assert daemon.talk_over()["available"] == daemon.barge_wanted(), \
                    (barge_in, on_headset, output)


def test_composing_never_asks_pactl(daemon, monkeypatch):
    import headset

    def no(*a, **k):
        raise AssertionError("pactl spawned while composing")
    monkeypatch.setattr(headset, "default_output", no)
    daemon._output = (True, "Shokz")
    _, extra = daemon._compose("listening", {})
    assert extra["talk_over"] == {"available": True, "why": "headset"}
    daemon.locked = True
    state, extra = daemon._compose("speaking", {})
    assert state == "locked" and "talk_over" not in extra


def test_the_idle_poll_finds_a_headset_with_interrupting_off(daemon, monkeypatch):
    """With both switches off nothing else asks where the sound goes, so
    "headset-off" was unreachable; the poll asks, and redraws when it moves."""
    import headset
    asked = []
    monkeypatch.setattr(headset, "default_output",
                        lambda: asked.append(1) or (True, "Shokz"))
    daemon.cfg._values.update(bargeIn=False, bargeOnHeadset=False)
    redrawn = []
    monkeypatch.setattr(daemon, "_recompose", lambda: redrawn.append(1))
    daemon.reconcile_talk_over()
    assert asked and daemon.talk_over() == {"available": False, "why": "headset-off"}
    assert redrawn == [1]
    daemon.reconcile_talk_over()            # within the TTL, unchanged
    assert len(asked) == 1 and redrawn == [1]


# --- the advice after a pass, and the page ---------------------------------------------

def _advice():
    """barge.advice_after_pass and its constants, lifted out of barge.py
    without importing it: barge imports numpy at the top, and this has to
    run on the bare runner."""
    tree = ast.parse((ROOT / "daemon" / "barge.py").read_text())
    keep = [n for n in tree.body
            if (isinstance(n, ast.FunctionDef) and n.name == "advice_after_pass")
            or (isinstance(n, ast.Assign) and all(
                isinstance(t, ast.Name) and t.id in ("PAGE_CARD", "SWITCH_LABEL", "FACTOR_LABEL")
                for t in n.targets))]
    ns: dict = {}
    exec(compile(ast.Module(body=keep, type_ignores=[]), "barge.py", "exec"), ns)
    return ns


def test_a_pass_says_where_the_switch_is():
    ns = _advice()
    text = "\n".join(ns["advice_after_pass"](1.8))
    assert "switches nothing on" in text
    assert "Conversation" in text and ns["SWITCH_LABEL"] in text and "180%" in text
    assert "bargeIn true" in text and "bargeFactor 180" in text
    page = (ROOT / "pages" / "ConversationPage.qml").read_text()
    for label in (ns["PAGE_CARD"], ns["SWITCH_LABEL"], ns["FACTOR_LABEL"]):
        assert f'"{label}"' in page, f"the page has no {label!r}"


def _function(src: str, name: str) -> str:
    m = re.search(r"function " + name + r"\(\)\s*\{", src)
    assert m, name
    depth, i = 0, m.end() - 1
    while True:
        depth += {"{": 1, "}": -1}.get(src[i], 0)
        i += 1
        if depth == 0:
            return src[m.start():i]


def test_the_check_runs_a_constant_command_line():
    """The launcher takes shell source (CLAUDE.md): nothing but a literal
    goes into it, and the function writes no setting."""
    body = _function((ROOT / "Settings.qml").read_text(), "checkMicrophone")
    cmd = re.search(r"micChecker\.command\s*=\s*(\[[^\]]*\])", body)
    assert cmd, body
    assert re.fullmatch(r'\[\s*"omarchy-launch-floating-terminal-with-presentation",\s*'
                        r'"agentvoice calibrate"\s*\]', cmd.group(1)), cmd.group(1)
    assert not re.search(r"\b(?:put|set|putMap)\(", body)


def test_the_overlay_closes_only_once_the_check_has_started():
    """Closed at the click, a launcher that never began left its note on an
    overlay nobody could see (M6 review round 1). So the function does not
    dismiss; the Process does, in onStarted, which also clears an old note;
    and `running` going false without a start -- the one signal a spawn that
    never began gives, Quickshell's Process having no exitCode -- sets the
    note at once."""
    src = (ROOT / "Settings.qml").read_text()
    assert "dismiss" not in _function(src, "checkMicrophone")
    m = re.search(r"Process \{\s*id: micChecker\b(.*?)\n  \}", src, re.S)
    assert m, "no micChecker Process"
    proc = m.group(1)
    started = re.search(r"onStarted: \{(.*?)\}", proc, re.S)
    assert started, proc
    assert "began = true" in started.group(1)
    assert 'root.micCheckNote = ""' in started.group(1)
    assert "root.dismiss()" in started.group(1)
    assert re.search(r"onRunningChanged: if \(!running && !began\)\s*\n\s*"
                     r"root\.micCheckNote = \"The check could not be opened", proc), proc
    assert "exitCode" not in proc
    # Declared once: twice is a compile error that leaves the whole overlay
    # unloaded (M6 review round 2).
    assert len(re.findall(r"^\s*property string micCheckNote\b", src, re.M)) == 1


def test_a_second_click_while_the_check_is_open_says_so():
    """With the first launcher still running, `running = true` does nothing
    (no onStarted), and resetting `began` made its later end read as "the
    launcher is missing". So the function says the check is open and
    returns before touching anything; the note goes when the launcher does
    (M6 review round 2)."""
    src = (ROOT / "Settings.qml").read_text()
    body = _function(src, "checkMicrophone")
    guard = re.search(r"if \(micChecker\.running\) \{\s*micCheckNote = micCheckOpenNote\s*"
                      r"return\s*\}", body)
    assert guard, body
    assert guard.end() < body.index("micChecker.began = false")
    assert 'readonly property string micCheckOpenNote: "The check is already open."' in src
    proc = re.search(r"Process \{\s*id: micChecker\b(.*?)\n  \}", src, re.S).group(1)
    assert re.search(r"else if \(!running && root\.micCheckNote === root\.micCheckOpenNote\)"
                     r"\s*root\.micCheckNote = \"\"", proc), proc


def test_the_page_draws_every_why_and_the_line_after_a_pass():
    page = (ROOT / "pages" / "ConversationPage.qml").read_text()
    from wake_listen import TALK_OVER_WHYS
    for why in TALK_OVER_WHYS:
        assert f'case "{why}":' in page, why
    assert "s.vTalkOver" in page and 'objectName: "talkOverAfter"' in page
    assert "onClicked: page.s.checkMicrophone()" in page
