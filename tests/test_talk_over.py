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

    def say(self, text, watch=None):
        self.said.append(text)
        self.last_outcome = "nothing"
        self.last_played_share = 0.0
        for i in range(self.chunks):
            self.first_audio_at = time.time()
            if watch is not None and watch():
                self.last_outcome = "stopped"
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


def talk_over_theo(d):
    """Theo starts his answer; the person talks over its first sentence.
    Returns once Theo is still working after saying (showing) the rest."""
    theo = d._main
    d._frames = queue.Queue()
    d._frames.put(frame_loop.LOUD)          # what the person said over him
    d._barge = StubBarge(fire_on=1)
    assert d.real_dispatch(theo, "how is the rollout", {"transcript": "how is the rollout"})
    assert theo.agent.working.wait(5), "Theo's turn never got past its sentences"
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
    assert {"kind": "cut"} in cards["main"]["marks"]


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
        def new_utterance(self):
            self.said = texts.pop(0) if len(texts) > 1 else texts[0]
            return super().new_utterance()
    pipe = Pipe()
    pipe.names, pipe.conversation, pipe.heard_phrase = ("theo", "sora", "hazel"), False, "theo"
    items = ([frame_loop.LOUD] * 3 + [frame_loop.QUIET] * 6
             + [frame_loop.QUIET] * 2 + [frame_loop.LOUD] * 3 + [frame_loop.QUIET] * 6
             + [frame_loop.stop()])
    frame_loop.drive(d, monkeypatch, items, pipe=pipe)
    assert d.sent == [("Sora", "and check the build too"), ("Sora", "and the docs")], d.sent
    assert theo.busy and theo.agent.cancelled == 0


def test_our_own_voice_heard_back_is_not_sent(talk, monkeypatch, capsys):
    """Echo that slipped past the detector: the transcript is what Theo was
    saying. Dropped, as M3 drops a name heard back."""
    d = talk
    d.start_open_mic(d.crew["sora"], say=False)
    talk_over_theo(d)
    record_dispatches(d, monkeypatch)
    drive_capture(d, monkeypatch, "the rollout is on track")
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

def test_the_rest_is_shown_not_said_and_the_mark_lasts_the_turn(talk):
    d = talk
    d.pipe.conversation = True      # follow-up windows on: none opens for him
    theo = talk_over_theo(d)
    assert theo.speaker.said == [THEO_SAYS[0]]
    assert theo.last["reply"] == " ".join(THEO_SAYS)
    _, extra = d._compose("listening", {})
    main = next(c for c in extra["cards"] if c["id"] == "main")
    assert {"kind": "cut"} in main["marks"]
    assert main["state"] in ("thinking", "working")
    assert "Both tonight." in main["reply"]
    theo.agent.gate.set()
    theo.thread.join(5)
    assert not theo.voice_cut
    assert not theo.follow_up, "a reply talked over opened a window for itself"
    _, extra = d._compose("listening", {})
    assert all({"kind": "cut"} not in c["marks"] for c in extra["cards"])


def test_a_new_turn_has_its_voice_back(talk):
    d = talk
    theo = talk_over_theo(d)
    theo.agent.gate.set()
    theo.thread.join(5)
    theo.agent = GatedAgent(["Fresh answer."])
    theo.agent.gate.set()
    d._frames = queue.Queue()
    assert d.real_dispatch(theo, "again", {})
    theo.thread.join(5)
    assert theo.speaker.said[-1] == "Fresh answer."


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


def test_the_page_draws_every_why_and_the_line_after_a_pass():
    page = (ROOT / "pages" / "ConversationPage.qml").read_text()
    from wake_listen import TALK_OVER_WHYS
    for why in TALK_OVER_WHYS:
        assert f'case "{why}":' in page, why
    assert "s.vTalkOver" in page and 'objectName: "talkOverAfter"' in page
    assert "onClicked: page.s.checkMicrophone()" in page
