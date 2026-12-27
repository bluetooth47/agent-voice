"""A card per agent (multi-agent plan M1): `daemon/hud_cards.py` and the
daemon's half of it in `Daemon._compose`.

Three layers, each earned separately:

- the pure composer, table-driven over M0's fixtures: the inputs each scene
  implies go in, and the scene's own `cards` and `floor` must come out --
  who gets a card and why, the state word, the floor, and that a stale
  record gives a card with no words;
- the daemon, through the real `_compose` and the real `StateFile`, reading
  the file that was written: one agent alone says what the old single
  readout said with every old field unchanged, two agents give two cards,
  the floor follows today's open mic and capture, and words cleared by a
  lock stay off every card after the unlock;
- "reply waiting", published while `_take_floor` is still blocked -- once
  directly, once through the real frame loop on its fake clock.

Nothing here needs numpy or a microphone.
"""
from __future__ import annotations

import json
import threading
import time
from pathlib import Path

import pytest

import hud_cards
from hud_cards import CARD_TEXT_MAX, MESSAGE_TEXT_MAX, Mic, Record, compose

ROOT = Path(__file__).resolve().parent.parent
HUD = ROOT / "tests" / "fixtures" / "hud"


def _until(cond, timeout=5.0):
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.01)
    return False


# --- the pure composer, over M0's fixtures -------------------------------------

#: What each card state implies about the agent's own turn.
ACTIVITY = {"thinking": "thinking", "working": "thinking", "waiting": "thinking",
            "speaking": "speaking", "hearing": "idle", "listening": "idle",
            "idle": "idle"}


def _scenes() -> list:
    out = []
    for p in sorted(HUD.glob("cards-*.json")):
        payload = json.loads(p.read_text())
        if payload["state"] != "locked":
            out.append(pytest.param(payload, id=p.stem.removeprefix("cards-")))
    return out


def _inputs(payload: dict, *, stale: bool = False, words: str | None = None):
    """The records, microphone and open mic a scene implies. With `words`,
    every text field is replaced by them (for the stale case)."""
    floor = payload["floor"]
    cards = payload["cards"]
    records = []
    for c in cards:
        def text(f):
            return words if (words is not None and c[f]) else c[f]
        records.append(Record(
            id=c["id"], label=c["label"], activity=ACTIVITY[c["state"]],
            transcript=text("transcript"), reply=text("reply"), kept=text("kept"),
            stale=stale, waiting=c["state"] == "waiting", working_for=c["for"],
            tool=c["state"] == "working" and not c["for"], cut=c["cut"],
            marks=tuple(c["marks"])))
    # Agents with no card: idle, and they must stay without one.
    carded = {c["id"] for c in cards}
    for key in payload["live"]:
        ident = key or "main"
        if ident not in carded:
            records.append(Record(id=ident, label=ident.title()))
    mic = Mic(state="listening")
    window = floor.get("window", "")
    if window in ("capture", "talk"):
        mic = Mic(state="capture", target=floor["id"], kind=window)
    elif window in ("open", "followup"):
        mic = Mic(state="followup", target=floor["id"], window=window)
    for c in cards:
        if not c["floor"] and c["state"] == "hearing":
            mic = Mic(state="capture", target=c["id"])
        if not c["floor"] and c["state"] == "listening":
            mic = Mic(state="followup", target=c["id"], window="followup")
    open_mic = ({"id": floor["id"], "label": floor["label"], "until": floor["until"]}
                if floor.get("open") else None)
    return records, mic, open_mic


@pytest.mark.parametrize("payload", _scenes())
def test_each_scene_is_what_its_inputs_compose_to(payload):
    """Who gets a card and why, its state word, its words and marks, and the
    floor, exactly as the fixture both halves build against says."""
    records, mic, open_mic = _inputs(payload)
    assert compose(records, mic, open_mic) == {"cards": payload["cards"],
                                               "floor": payload["floor"]}


@pytest.mark.parametrize("payload", _scenes())
def test_a_stale_record_gives_a_card_with_no_words(payload):
    """Finding 4: the same scene with every agent's words cleared since --
    the cards and floor are the same, and not one text field has anything."""
    records, mic, open_mic = _inputs(payload, stale=True, words="SAID BEFORE THE LOCK")
    out = compose(records, mic, open_mic)
    assert "SAID BEFORE THE LOCK" not in json.dumps(out)
    blank = [{**c, "transcript": "", "reply": "", "kept": "", "cut": False}
             for c in payload["cards"]]
    assert out == {"cards": blank, "floor": payload["floor"]}


def test_text_is_capped_to_its_newest_characters():
    long = "old " * 400 + "the end."
    note = "n" * 50 + "m" * MESSAGE_TEXT_MAX
    card = compose([Record(id="sora", label="Sora", activity="speaking",
                           transcript=long, reply=long, marks=(
                               {"kind": "message", "id": "9f2c41aa07d35e18",
                                "other": "Juno", "text": note},))])["cards"][0]
    for f in ("transcript", "reply"):
        assert len(card[f]) == CARD_TEXT_MAX and card[f].endswith("the end.")
    assert card["marks"][0]["text"] == "m" * MESSAGE_TEXT_MAX


def test_only_a_message_mark_carries_words_and_unknown_kinds_are_dropped():
    card = compose([Record(id="sora", label="Sora", marks=(
        {"kind": "asked", "other": "Theo", "text": "what Theo asked"},
        {"kind": "made-up", "other": "Theo"}, "not a mark"))])["cards"][0]
    assert card["marks"] == [{"kind": "asked", "other": "Theo"}]


def test_a_mark_whose_id_is_not_of_its_shape_is_not_drawn():
    """M4a: a mark's ids are the only thing from it that reaches a command
    line (M5 opens a card by id), so a message or approval mark with an id
    of any other shape -- or no words, or no count -- is left off, whole."""
    good_msg = {"kind": "message", "id": "9f2c41aa07d35e18", "other": "Juno", "text": "hi"}
    good_card = {"kind": "approval", "card": "3b7e10c2f9a4", "count": 1}
    bad = [{**good_msg, "id": "9f2c41aa07d35e18\n"}, {**good_msg, "id": "9F2C41AA07D35E18"},
           {**good_msg, "id": "9f2c41aa07d3"}, {**good_msg, "id": 7}, {**good_msg, "text": ""},
           {**good_card, "card": "3b7e10c2f9a4 --x"}, {**good_card, "card": "3b7e10c2f9a"},
           {**good_card, "count": 0}, {**good_card, "count": True},
           {**good_card, "count": "2"}, {"kind": "approval", "card": "3b7e10c2f9a4"}]
    card = compose([Record(id="sora", label="Sora", marks=(good_msg, good_card, *bad))])
    assert card["cards"][0]["marks"] == [good_msg, good_card]


def test_the_ids_are_the_shapes_their_makers_make():
    import cards
    import collab
    assert hud_cards.APPROVAL_ID.pattern == cards.CARD_ID.pattern
    assert all(hud_cards.MESSAGE_ID.fullmatch(collab.new_id()) for _ in range(50))
    assert hud_cards.MESSAGE_ID.pattern == collab._MESSAGE_ID.pattern
    assert collab.MESSAGE_SHOWN_MAX == MESSAGE_TEXT_MAX


def test_approval_marks_name_each_agents_oldest_card_and_count_them():
    """Read from cards.Desk.pending(), oldest first: per agent its oldest
    card's id (what M5 opens) and how many wait. The main agent's cards
    carry `who` ""; anything of the wrong shape is left out."""
    pending = [
        {"id": "aaaaaaaaaaa1", "who": "sora", "tool": "Bash"},
        {"id": "bbbbbbbbbbb2", "who": "", "tool": "Write"},
        {"id": "ccccccccccc3", "who": "sora", "tool": "Edit"},
        {"id": "not-an-id", "who": "hazel"},
        {"id": "ddddddddddd4", "who": "Not An Id"},
        {"id": "eeeeeeeeeee5", "who": None},
        "not a card",
    ]
    assert hud_cards.approval_marks(pending) == {
        "sora": {"kind": "approval", "card": "aaaaaaaaaaa1", "count": 2},
        "main": {"kind": "approval", "card": "bbbbbbbbbbb2", "count": 1},
    }
    assert hud_cards.approval_marks([]) == {} and hud_cards.approval_marks(None) == {}


def test_a_card_on_a_task_is_working_even_between_its_turns():
    """The amendment after M1's review: a task card is `working`. The task
    has gone active and its turn has not started, or has just ended: the
    `task` mark from the board still says whose it is, with no transcript."""
    out = compose([Record(id="hazel", label="Hazel", transcript="old words",
                          marks=({"kind": "task", "other": "Theo"},))])
    (card,) = out["cards"]
    assert (card["state"], card["for"], card["transcript"]) == ("working", "Theo", "")


@pytest.mark.parametrize("rec,mic,open_mic,state,floor", [
    # No reason: no card.
    (Record(id="sora", label="Sora"), Mic(), None, None, {}),
    (Record(id="sora", label="Sora", activity="thinking"), Mic(), None, "thinking", {}),
    (Record(id="sora", label="Sora", activity="thinking", tool=True), Mic(), None,
     "working", {}),
    (Record(id="sora", label="Sora", activity="thinking", working_for="Theo"), Mic(),
     None, "working", {}),
    (Record(id="sora", label="Sora", activity="thinking", waiting=True), Mic(), None,
     "waiting", {}),
    (Record(id="sora", label="Sora", activity="speaking"), Mic(), None, "speaking", {}),
    (Record(id="sora", label="Sora", marks=({"kind": "result"},)), Mic(), None, "idle", {}),
    # Heard: a card, and with open mic off the floor is that capture's.
    (Record(id="sora", label="Sora"), Mic(state="capture", target="sora"), None,
     "hearing", {"id": "sora", "label": "Sora", "open": False, "window": "capture"}),
    (Record(id="sora", label="Sora"), Mic(state="capture", target="sora", kind="talk"),
     None, "hearing", {"id": "sora", "label": "Sora", "open": False, "window": "talk"}),
    (Record(id="sora", label="Sora"), Mic(state="followup", target="sora",
                                          window="followup"), None,
     "listening", {"id": "sora", "label": "Sora", "open": False, "window": "followup"}),
    # The undo window takes nothing but an undo: nobody's floor, no card.
    (Record(id="sora", label="Sora"), Mic(state="followup", target="sora", window="undo"),
     None, None, {}),
    # An open-mic window with open mic off is closing this frame: nobody's.
    (Record(id="sora", label="Sora"), Mic(state="followup", target="sora", window="open"),
     None, None, {}),
    # Open mic on, the holder idle, no window open: a card for the outline.
    (Record(id="sora", label="Sora"), Mic(), {"id": "sora", "label": "Sora", "until": 9},
     "idle", {"id": "sora", "label": "Sora", "open": True, "window": "", "until": 9}),
    (Record(id="sora", label="Sora"), Mic(state="followup", target="sora", window="open"),
     {"id": "sora", "label": "Sora", "until": 9},
     "listening", {"id": "sora", "label": "Sora", "open": True, "window": "open",
                   "until": 9}),
])
def test_who_gets_a_card_and_why(rec, mic, open_mic, state, floor):
    out = compose([rec], mic, open_mic)
    assert [c["state"] for c in out["cards"]] == ([state] if state else [])
    assert out["floor"] == floor
    assert all(c["floor"] == (c["id"] == floor.get("id")) for c in out["cards"])


def test_a_floor_holder_nobody_has_a_record_for_is_no_floor():
    """The holder must have a card to draw the outline on (contract test)."""
    out = compose([Record(id="main", label="Theo")], Mic(),
                  {"id": "gone", "label": "Gone", "until": 9})
    assert out == {"cards": [], "floor": {}}


def test_cards_keep_the_order_they_arrived_in():
    """D2: a new card goes at the bottom; the others keep their places."""
    theo = Record(id="main", label="Theo", activity="thinking")
    sora = Record(id="sora", label="Sora", activity="thinking")
    hazel = Record(id="hazel", label="Hazel", activity="thinking")
    ids = lambda out: [c["id"] for c in out["cards"]]
    first = compose([Record(id="main", label="Theo"), sora])
    assert ids(first) == ["sora"]
    both = compose([theo, sora], order=ids(first))
    assert ids(both) == ["sora", "main"], "the main agent is listed first only by arriving first"
    later = compose([theo, sora, hazel], order=ids(both))
    assert ids(later) == ["sora", "main", "hazel"]
    gone = compose([theo, Record(id="sora", label="Sora"), hazel], order=ids(later))
    assert ids(gone) == ["main", "hazel"]


def test_a_record_with_an_id_of_the_wrong_shape_gets_no_card():
    out = compose([Record(id="Not An Id", label="x", activity="thinking")])
    assert out["cards"] == []


def test_strip_for_lock_is_an_allow_list():
    kept = hud_cards.strip_for_lock({
        "muted": True, "live": {"": "thinking", "sora": "idle", "BAD ID": "idle",
                                "hazel": "words somebody said"},
        "cards": [{"id": "main"}], "floor": {"id": "main"}, "transcript": "x",
        "window": "open", "level_db": -40, "a_key_from_next_month": "words"})
    assert kept == {"muted": True, "live": {"": "thinking", "sora": "idle"}}


def test_live_states_are_the_daemons_states_and_idle():
    import wake_listen
    assert hud_cards.LIVE_STATES == frozenset(wake_listen.STATES) | {"idle"}


# --- the daemon --------------------------------------------------------------

def written(d) -> dict:
    """The state file as written; {} before a background thread's first
    write lands (the polls below can run first)."""
    try:
        return json.loads(d.state.path.read_text())
    except FileNotFoundError:
        return {}


def card(payload: dict, ident: str) -> dict | None:
    return next((c for c in payload.get("cards", []) if c["id"] == ident), None)


def test_one_agent_alone_is_one_card_and_every_old_field_is_unchanged(daemon, cfg_factory):
    """Extra agents off: the turn the old readout showed is the one card,
    worded the same as the line. Beside a twin with the card fields switched
    off, so it says the cards change none of the old fields; whether the
    code both share still writes what it wrote before M1 is
    test_before_m1's question, against a recording."""
    from runtime import StateFile
    from wake_listen import Daemon
    with_cards = daemon
    # A twin built the same way (the daemon fixture puts the signals back).
    without = Daemon(cfg_factory(echoTailMs=0), pipe=None, state=StateFile(),
                     speaker=type(daemon.speaker)(), agent=type(daemon.agent)())
    without._card_fields = lambda extra: {}
    for d in (with_cards, without):
        d.enabled, d.locked, d.yielded = True, False, False
    turn = {"transcript": "What's on my calendar?", "ms": 210, "audio_s": 1.4,
            "reply": "", "latency_ms": 0}
    steps = [
        ("capture", {**turn, "transcript": "What's on"}),
        ("transcribing", turn),
        ("thinking", turn),
        ("speaking", {**turn, "reply": "Two things."}),
        ("speaking", {**turn, "reply": "Two things. The review at two."}),
        ("listening", {**turn, "reply": "Two things. The review at two."}),
        ("listening", {**turn, "reply": "Two things. The review at two.",
                       "level_db": -41.0}),
        ("capture", {"transcript": "", "ms": 0, "audio_s": 0.0, "reply": "",
                     "latency_ms": 0}),
    ]
    for state, extra in steps:
        with_cards.state.publish(state, **extra)
        new = written(with_cards)
        without.state.publish(state, **extra)
        old = written(without)
        assert {k: v for k, v in new.items() if k not in ("cards", "floor")} == old, state
        # Open mic off: the floor is the capture while there is one.
        assert new["floor"] == ({"id": "main", "label": new["cards"][0]["label"],
                                 "open": False, "window": "capture"}
                                if state in ("capture", "transcribing") else {}), state
        if state == "listening":
            assert new["cards"] == [], "an idle agent with nothing to do has no card"
            continue
        (only,) = new["cards"]
        assert only["id"] == "main" and only["label"]
        assert only["state"] == {"capture": "hearing", "transcribing": "hearing",
                                 "thinking": "thinking", "speaking": "speaking"}[state]
        assert only["transcript"] == old["transcript"]
        assert only["reply"] == old["reply"]
        assert only["kept"] == old.get("last_reply", "")
    assert only["kept"] == "Two things. The review at two.", "the kept answer"


@pytest.fixture
def two(daemon):
    """The main agent, Theo, and Sora: crew mode, built by hand."""
    from crew import Persona
    daemon.enabled, daemon.locked, daemon.yielded = True, False, False
    daemon._main.name, daemon._main.label = "theo", "Theo"
    daemon.crew["sora"] = Persona("sora", {"name": "sora", "id": "sora", "label": "Sora"})
    daemon.agent.posture = lambda level: f"{level} here"
    daemon.pipe = type("P", (), {"conversation": False, "phrase": "theo",
                                 "names": ["theo", "sora"], "unheard": {}})()
    gates = []

    def busy(p, state="thinking"):
        gate = threading.Event()
        gates.append(gate)
        p.thread = threading.Thread(target=gate.wait, args=(10,), daemon=True)
        p.thread.start()
        p.state = state
        return gate
    daemon.busy = busy
    yield daemon
    for g in gates:
        g.set()


def _says(d, p, state, **words):
    """What a turn running for `p` publishes (crew.View)."""
    from crew import View
    View(p, d._recompose).publish(state, **words)


def test_two_agents_at_work_are_two_cards(two):
    d, sora = two, two.crew["sora"]
    d.busy(d._main)
    _says(d, d._main, "thinking", transcript="what's on today")
    d.busy(sora)
    _says(d, sora, "speaking", transcript="check the build", reply="It passed.")
    payload = written(d)
    assert [c["id"] for c in payload["cards"]] == ["main", "sora"]
    theo, sora_card = card(payload, "main"), card(payload, "sora")
    assert (theo["state"], theo["transcript"]) == ("thinking", "what's on today")
    assert (sora_card["state"], sora_card["reply"]) == ("speaking", "It passed.")
    # The old single line still shows one of them, the speaker.
    assert payload["who"] == "sora" and payload["reply"] == "It passed."
    assert payload["live"] == {"": "thinking", "sora": "speaking"}


def test_a_card_keeps_its_place_when_an_earlier_agent_arrives(two):
    d, sora = two, two.crew["sora"]
    gate = d.busy(sora)
    _says(d, sora, "thinking", transcript="a")
    d.busy(d._main)
    _says(d, d._main, "thinking", transcript="b")
    assert [c["id"] for c in written(d)["cards"]] == ["sora", "main"]
    gate.set()
    sora.thread.join(2)
    sora.state = "idle"
    d._recompose()
    assert [c["id"] for c in written(d)["cards"]] == ["main"]
    d.busy(sora)
    _says(d, sora, "thinking", transcript="c")
    assert [c["id"] for c in written(d)["cards"]] == ["main", "sora"]


def test_the_floor_follows_todays_open_mic_and_capture(two):
    """M1 publishes the floor from what holds the microphone today; M3
    changes who holds it."""
    d, sora = two, two.crew["sora"]
    d.start_open_mic(d._main, say=False)
    payload = written(d)
    assert payload["floor"] == {"id": "main", "label": "Theo", "open": True, "window": "",
                                "until": payload["open_mic"]["until"]}
    assert card(payload, "main")["floor"] is True
    assert payload["open_mic"] == {"who": "Theo", "id": "main",
                                   "until": payload["floor"]["until"]}
    # A wake word for Sora while the open mic is Theo's: her card is heard,
    # and the floor stays Theo's, with no window open for him.
    d._capture_for = sora
    d.state.publish("capture", transcript="check the", reply="")
    payload = written(d)
    assert card(payload, "sora")["state"] == "hearing"
    assert card(payload, "sora")["transcript"] == "check the"
    assert payload["floor"]["id"] == "main" and payload["floor"]["window"] == ""
    d.end_open_mic("turned off")
    payload = written(d)
    assert payload["floor"] == {"id": "sora", "label": "Sora", "open": False,
                                "window": "capture"}, "the floor moved with no publish"
    # Her follow-up window after the reply: listening, nothing heard yet.
    d.state.publish("followup", window="followup", transcript="check the build",
                    reply="It passed.")
    payload = written(d)
    assert payload["floor"] == {"id": "sora", "label": "Sora", "open": False,
                                "window": "followup"}
    sora_card = card(payload, "sora")
    assert sora_card["state"] == "listening" and sora_card["transcript"] == ""
    assert sora_card["kept"] == "It passed."
    d._capture_for = None
    d.state.publish("listening")
    assert written(d)["floor"] == {}, "nobody's between windows with open mic off"


def test_a_tool_started_this_turn_makes_the_card_working(two):
    """Published when the tool starts, not at the next sentence."""
    from adapters.base import Chunk
    d, sora = two, two.crew["sora"]
    gate = threading.Event()

    class Tooling:
        name, remembers, levels = "claude", True, ("ask", "edits", "trusted")

        def send(self, text, session_id=None):
            yield Chunk(tool="Read")
            gate.wait(5)
            yield Chunk(text="Done. ")

        def posture(self, level):
            return level

        def cancel(self):
            gate.set()

        def prepare(self, *a, **k):
            pass
    sora.agent = Tooling()
    d.cfg._values["voiceAgents"] = [{"name": "sora"}]
    try:
        assert d.dispatch(sora, "look", {})
        assert _until(lambda: (card(written(d), "sora") or {}).get("state") == "working"), \
            written(d).get("cards")
    finally:
        gate.set()
    assert _until(lambda: not sora.busy)
    assert sora.tool_started, "kept until the next turn starts"
    assert card(written(d), "sora") is None


# --- words cleared by a lock stay off every card -------------------------------

SAID = "ZQX said before the lock"
ANSWERED = "ZQX answered before the lock"


def test_visible_then_locked_then_unlocked_then_an_unrelated_update(two):
    """Finding 4. Through the real _compose and StateFile, reading the file
    each time: the words are on Sora's card; a lock takes them off; after
    the unlock, updates that have nothing to do with her turn and that bring
    her card back -- a level publish, the floor moving onto her -- still
    carry none of them. Only what she says next appears."""
    d, sora = two, two.crew["sora"]
    d.busy(d._main)
    _says(d, d._main, "speaking", transcript="what time is it", reply="Nine.")
    d.busy(sora)          # a delegated task: it keeps running through a lock
    _says(d, sora, "thinking", transcript=SAID, reply=ANSWERED)
    payload = written(d)
    assert payload["who_label"] == "Theo", "Sora's card is not the line on screen"
    assert card(payload, "sora")["transcript"] == SAID
    assert card(payload, "sora")["reply"] == ANSWERED

    d.locked = True
    d._publish()
    text = d.state.path.read_text()
    assert "ZQX" not in text and "Nine." not in text
    assert "cards" not in json.loads(text) and "floor" not in json.loads(text)

    d.locked = False
    files = []
    d._publish()                                 # the first payload after the unlock
    files.append(d.state.path.read_text())
    d._publish(level_db=-41.5)                   # a level publish
    files.append(d.state.path.read_text())
    d.start_open_mic(sora, say=False)            # the floor moves onto her
    files.append(d.state.path.read_text())
    for text in files:
        assert "ZQX" not in text and "Nine." not in text, text
        assert card(json.loads(text), "sora") is not None, "her card is back"
    assert card(json.loads(files[-1]), "sora")["floor"] is True
    assert sora.last["transcript"] == SAID, "kept for a pass's brief, only marked"

    _says(d, sora, "thinking", reply="Still drafting.")
    payload = written(d)
    assert card(payload, "sora")["reply"] == "Still drafting."
    assert "ZQX" not in json.dumps(payload)


@pytest.mark.parametrize("theo_busy", [True, False], ids=["theo speaking", "nobody busy"])
def test_an_idle_agents_card_leaves_and_comes_back_without_its_old_words(two, theo_busy):
    """The idle variant: Sora's turn ends and her card actually leaves; a
    lock and an unlock; a level publish does not bring it back, the floor
    moving onto her does -- with none of her words. With Theo speaking her
    card is built from Persona.last; with nobody busy she is also the line
    (the agent that answered last)."""
    d, sora = two, two.crew["sora"]
    if theo_busy:
        d.busy(d._main)
        _says(d, d._main, "speaking", transcript="what time is it", reply="Nine.")
    gate = d.busy(sora)
    _says(d, sora, "thinking", transcript=SAID, reply=ANSWERED)
    assert card(written(d), "sora")["reply"] == ANSWERED
    gate.set()
    sora.thread.join(2)
    sora.state = "idle"
    d._recent = sora                 # as _turn leaves it
    d._recompose()
    assert card(written(d), "sora") is None, "her turn ended: the card left"
    d.locked = True
    d._publish()
    assert "ZQX" not in d.state.path.read_text()
    d.locked = False
    d._publish()
    d._publish(level_db=-41.5)
    text = d.state.path.read_text()
    assert "ZQX" not in text and card(json.loads(text), "sora") is None
    d.start_open_mic(sora, say=False)
    text = d.state.path.read_text()
    assert "ZQX" not in text, text
    back = card(json.loads(text), "sora")
    assert back is not None and back["floor"] is True and back["state"] == "idle"
    assert sora.last["reply"] == ANSWERED, "kept for a pass's brief, only marked"


def test_a_task_that_ran_through_the_lock_is_shown_again_without_its_old_words(two):
    """The readout's own clearing ends at the first new words on the line,
    so it cannot be what keeps the busy agent's cached turn off the screen
    once another agent has spoken since the unlock: `_is_stale` is, on the
    single line and on the card alike."""
    d, sora = two, two.crew["sora"]
    d.busy(d._main)                  # a task: it keeps running through a lock
    _says(d, d._main, "thinking", transcript=SAID, reply=ANSWERED)
    assert card(written(d), "main")["reply"] == ANSWERED
    d.locked = True
    d._publish()
    d.locked = False
    d._publish()
    gate = d.busy(sora)
    _says(d, sora, "speaking", transcript="what time is it", reply="Fresh words.")
    payload = written(d)
    assert payload["reply"] == "Fresh words." and "ZQX" not in json.dumps(payload)
    gate.set()
    sora.thread.join(2)
    sora.state = "idle"
    d._recompose()                   # as _turn does at its end
    payload = written(d)
    assert payload["who_label"] == "Theo", "the busy agent is the line again"
    assert "ZQX" not in json.dumps(payload), payload
    assert card(payload, "main")["state"] == "thinking"


# --- "reply waiting" ------------------------------------------------------------

def test_reply_waiting_is_published_while_the_floor_is_still_taken(two, monkeypatch):
    """F11: a ready reply looked like one still being thought about. The
    card says "waiting" while _take_floor is blocked, from outside the
    microphone's lock, and stops saying it once the turn is taken."""
    d, sora = two, two.crew["sora"]
    d.busy(sora)
    _says(d, sora, "thinking", transcript="check the build")
    with d._floor:
        d._speaking = True                       # somebody else is speaking
    held_during_publish = []
    real = d._recompose

    def spy():
        held_during_publish.append(d._mic_lock.locked())
        real()
    monkeypatch.setattr(d, "_recompose", spy)
    got = []
    t = threading.Thread(target=lambda: got.append(d._take_floor(sora)), daemon=True)
    t.start()
    assert _until(lambda: (card(written(d), "sora") or {}).get("state") == "waiting")
    assert t.is_alive() and not got, "published before the wait ended"
    assert sora.waiting
    with d._floor:
        d._speaking = False
        d._floor.notify_all()
    t.join(2)
    assert got == [True] and not sora.waiting
    assert card(written(d), "sora")["state"] == "thinking"
    assert held_during_publish and not any(held_during_publish), \
        "published while holding the floor, which is the microphone's lock"


def test_a_state_file_that_cannot_be_written_does_not_stop_the_wait(two, monkeypatch):
    """StateFile lets every write error but a missing folder through. The
    wait goes on and ends as it would, and the flag is not left set (an
    announcement thread has no _turn to clear it)."""
    d, sora = two, two.crew["sora"]
    d.busy(sora)
    with d._floor:
        d._speaking = True

    def broken():
        raise OSError("disk full")
    monkeypatch.setattr(d, "_recompose", broken)
    got = []
    t = threading.Thread(target=lambda: got.append(d._take_floor(sora)), daemon=True)
    t.start()
    assert _until(lambda: sora.waiting)
    with d._floor:
        d._speaking = False
        d._floor.notify_all()
    t.join(2)
    assert got == [True] and not sora.waiting


def test_a_stop_while_waiting_leaves_no_reply_waiting(two):
    d, sora = two, two.crew["sora"]
    d.busy(sora)
    with d._floor:
        d._speaking = True
    got = []
    t = threading.Thread(target=lambda: got.append(d._take_floor(sora)), daemon=True)
    t.start()
    assert _until(lambda: (card(written(d), "sora") or {}).get("state") == "waiting")
    sora.interrupt.set()
    t.join(2)
    assert got == [False] and not sora.waiting
    assert card(written(d), "sora")["state"] == "thinking"


class _Agent:
    """One sentence, after `wait` (an Event) if given."""

    name, remembers, levels = "claude", True, ("ask", "edits", "trusted")

    def __init__(self, sentence, wait=None):
        self.sentence, self.wait = sentence, wait

    def send(self, text, session_id=None):
        from adapters.base import Chunk
        if self.wait is not None:
            self.wait.wait(30)
        yield Chunk(text=self.sentence + " ", session_id=f"s-{id(self)}")

    def posture(self, level):
        return level

    def cancel(self):
        if self.wait is not None:
            self.wait.set()

    def prepare(self, *a, **k):
        pass


class _Voice:
    """Says a sentence in `seconds` of the loop's fake clock. With `hold`, it
    does not finish until `hold()` is true (or five real seconds pass)."""

    def __init__(self, name, clock, log, seconds=1.0, started=None, hold=None):
        # `who` for the log: the frame-loop driver renames the main voice.
        self.name = self.requested = self.who = name
        self.clock, self.log, self.seconds = clock, log, seconds
        self.started, self.hold = started, hold
        self.first_audio_at = None
        self.speed = 100

    def say(self, text, watch=None):
        self.first_audio_at = time.time()
        self.log.append((self.who, "start", self.clock.now))
        if watch is not None:
            watch()                                  # the words go on screen now
        if self.started is not None:
            self.started.set()
        if self.hold is not None:
            _until(self.hold, 30.0)
        self.clock.now += self.seconds
        self.log.append((self.who, "end", self.clock.now))

    def cancel(self):
        pass

    def superseded(self):
        return False


def test_reply_waiting_is_published_before_the_first_speaker_lets_go(daemon, monkeypatch):
    """Driven through the real frame loop: Theo is speaking when Sora's reply
    becomes ready. The payload with Sora waiting is written on the fake
    clock before Theo's speech ends, and is gone once she speaks."""
    import frame_loop
    from crew import Persona

    d = daemon
    clock, log = frame_loop.Clock(), []
    theo_started = threading.Event()
    pipe = frame_loop.Pipe()
    pipe.conversation = False
    pipe.names = ("theo", "sora")
    d._main.name, d._main.label = "theo", "Theo"
    d.cfg._values["voiceAgents"] = [{"name": "sora"}]
    sora = d.crew["sora"] = Persona("sora", {"name": "sora", "id": "sora", "label": "Sora"})

    def sora_waiting_written():
        try:
            return (card(written(d), "sora") or {}).get("state") == "waiting"
        except (OSError, ValueError):
            return False
    d._main.agent = _Agent("Theo speaks first.")
    d._main.speaker = _Voice("theo", clock, log, seconds=2.0, started=theo_started,
                             hold=sora_waiting_written)
    sora.agent = _Agent("Sora is ready.", wait=theo_started)
    sora.speaker = _Voice("sora", clock, log, seconds=1.0)
    monkeypatch.setattr(d, "arm_follow_up", lambda: False)

    # The room first, so the level meter has settled and nothing the loop
    # publishes of its own accord lands during the wait: the publish under
    # test has to be the wait's own.
    items = [frame_loop.QUIET] * 3
    items += [lambda: d.dispatch(d._main, "go", {}), lambda: d.dispatch(sora, "go", {})]
    # Then frames until both turns are over. Never a wait inside one action:
    # the loop runs actions while holding the microphone's lock, which is
    # the floor, so a long one keeps both agents from taking it (that made
    # Sora's turn start on a timeout rather than on Theo's first word).
    def until_both_done():
        if not d._main.busy and not sora.busy and len(log) == 4:
            raise frame_loop.Done("both turns are over")
        time.sleep(0.005)
    items += [until_both_done, frame_loop.QUIET] * 6000
    payloads, _ = frame_loop.drive(d, monkeypatch, items, pipe=pipe, clock=clock)

    theo_end = next(t for who, what, t in log if who == "theo" and what == "end")
    sora_start = next(t for who, what, t in log if who == "sora" and what == "start")
    assert sora_start >= theo_end, log

    def state_of(p, ident):
        return (card(p, ident) or {}).get("state")
    waiting = [(t, p) for t, p in payloads if state_of(p, "sora") == "waiting"]
    assert waiting, "no payload ever said Sora's reply was waiting"
    t, p = waiting[0]
    assert t < theo_end, f"published at {t}, after Theo let go at {theo_end}"
    assert state_of(p, "main") == "speaking", "Theo was still speaking"
    spoke = next(i for i, (_, p) in enumerate(payloads) if state_of(p, "sora") == "speaking")
    assert not [p for _, p in payloads[spoke:] if state_of(p, "sora") == "waiting"]
    assert not sora.waiting


# --- an application agent (E4a) ----------------------------------------------------

@pytest.fixture
def app_world(tmp_path, monkeypatch, daemon):
    """The daemon with one approved application agent, Web agent, from the
    example manifest in a scratch folder, listening off; nothing runs."""
    import shutil
    import subprocess

    import appagents
    import runtime
    import tooldetect
    from adapters.claude_code import ClaudeCode
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    (tmp_path / "home").mkdir()
    (tmp_path / "claude" / "skills").mkdir(parents=True)
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude"))
    root = tmp_path / "app-agents"
    shutil.copytree(ROOT / "tests" / "fixtures" / "app-agents" / "v1" / "web-agent", root / "web-agent")
    monkeypatch.setattr(runtime, "app_agents_dir", lambda: root)
    monkeypatch.setattr(appagents, "manifests_dir", lambda: root)
    monkeypatch.setattr(runtime, "_fingerprint_key", lambda: b"k" * 32)
    monkeypatch.setattr(tooldetect, "tool_key", lambda: b"k" * 32)
    shell = tmp_path / "shell.json"
    monkeypatch.setattr(runtime, "SHELL_JSON", shell)
    monkeypatch.setattr(ClaudeCode, "APP_SUPPORT", {
        w: {r: "enforced" for r in appagents.RULES[w]} for w in ("person", "callers")})
    monkeypatch.setattr(ClaudeCode, "available", lambda self: True)
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: (_ for _ in ()).throw(OSError()))
    runtime.use_app_cache(False)

    def settings(**values):
        shell.write_text(json.dumps({"bar": {"layout": {"right": [
            {"id": runtime.PLUGIN_ID, **values}]}}}))
    settings()
    agent = runtime.Config().app_view().listing.get("web-agent")
    settings(appAgentApprovals=[{
        "id": agent.id, "fingerprint": agent.fingerprint, "parts": agent.parts,
        "approved": agent.manifest, "level": agent.manifest["level"], "listen": False,
        "program": "", "model": "", "effort": "", "at": "2026-12-19T10:00:00Z"}])
    daemon.cfg = runtime.Config()
    daemon.agent.posture = lambda level: f"{level} here"
    daemon.enabled, daemon.locked, daemon.yielded = True, False, False
    daemon._main.name, daemon._main.label = "theo", "Theo"
    daemon.pipe = type("P", (), {"conversation": False, "phrase": "theo",
                                 "names": ["theo"], "unheard": {}})()
    daemon.reconcile_crew()
    return daemon


def test_an_application_agent_has_a_card_while_it_holds_the_floor(app_world):
    """Built by the daemon from its approval (listening off: still built),
    it holds the floor when the person talks to it and has a card then,
    labelled with its name, like any voice agent."""
    d = app_world
    p = d.crew["web-agent"]
    d.start_open_mic(p, say=False)
    payload = written(d)
    c = card(payload, "web-agent")
    assert c is not None and c["floor"] is True and c["label"] == "Web agent"
    assert payload["floor"]["id"] == "web-agent"
    d.end_open_mic("turned off")
    assert card(written(d), "web-agent") is None, "no floor, no turn: no card"


def test_a_card_carries_the_name_it_answers_to_only_when_that_is_not_its_label():
    one = compose([Record(id="sora", label="Research", name="sora", activity="speaking")])["cards"][0]
    assert one["name"] == "sora"
    assert "name" not in compose([Record(id="sora", label="Sora", name="sora",
                                             activity="speaking")])["cards"][0]
    hud = (Path(__file__).resolve().parent.parent / "Hud.qml").read_text()
    assert 'spokenName: String(c.name || "")' in hud and "spokenName: row.model.spokenName" in hud
