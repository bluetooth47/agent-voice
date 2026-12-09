"""The HUD's card contract, written down once as code (multi-agent plan M0).

The state file gains `cards`, `floor` and `talk_over` (plan section 5). The
daemon half (`hud_cards.py`, M1) and the QML half (`ui/HudCard.qml`, M2) are
built in parallel against the payloads in `tests/fixtures/hud/`, so this file
is where the vocabulary lives: the card states, the mark kinds, which fields
carry words, how long they may be, and what a lock leaves. A payload that
breaks it is a payload one half can produce and the other cannot draw.

Each fixture is a whole state file, the old top-level fields included, so
`bench/preview/preview.sh --state tests/fixtures/hud/cards-01-stacked.json`
draws it. The mock-up fixtures hold exactly the agents, words and marks of
the picture they are named for, in the order the cards arrived (D2), so a
screenshot can be laid beside it. `_scene` is the one key no daemon writes:
it says what the fixture is of.

Two more assertions belong here and are added by the milestones that make
them possible, failing until then: `hud_cards.CARD_STATES` and
`hud_cards.MARK_KINDS` equal to the sets below (M1, the producer), and the
states and kinds `ui/HudCard.qml` handles, read through `tests/qml_scan.py`,
equal to them too (M2, the consumer).
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
HUD = ROOT / "tests" / "fixtures" / "hud"
sys.path.insert(0, str(ROOT / "daemon"))

# --- the contract (plan section 5) -------------------------------------------

#: What an agent's card says it is doing. A card vocabulary, not
#: `wake_listen.STATES`: the top-level `state` keeps its own values.
CARD_STATES = frozenset({"hearing", "listening", "thinking", "working",
                         "speaking", "waiting", "idle"})

#: Every mark, with the keys it must carry and the ones it may. QML draws a
#: mark from its kind and a name; only `message` carries words.
MARKS = {
    "asked":      ({"other"}, set()),
    "queued":     ({"other"}, {"place"}),
    "passing":    ({"other"}, set()),
    "message":    ({"id", "other", "text"}, {"tainted", "quarantined"}),
    "passed":     ({"other"}, set()),
    "handed":     ({"other"}, set()),
    "task":       ({"other"}, set()),
    "woken":      (set(), set()),
    "approval":   ({"card"}, {"count"}),
    "cut":        (set(), set()),
    "next":       ({"other"}, set()),
    "result":     (set(), set()),
    "quiet":      ({"minutes"}, set()),
    "unprompted": (set(), set()),
}
MARK_KINDS = frozenset(MARKS)

CARD_KEYS = frozenset({"id", "label", "state", "floor", "transcript", "reply",
                       "kept", "for", "marks"})
#: The fields that carry words: each is plain text in QML, gone from a locked
#: payload, and empty once the readout has been cleared.
TEXT_FIELDS = ("transcript", "reply", "kept")
CARD_TEXT_MAX = 1200
MESSAGE_TEXT_MAX = 600

FLOOR_KEYS = frozenset({"id", "label", "open", "window"})
FLOOR_WINDOWS = frozenset({"open", "followup", "capture", "talk", ""})
TALK_OVER_WHY = frozenset({"calibrated", "headset", "headset-off", "off", "unknown"})

#: A mark's id is a short hex id the daemon made. It is the only thing from a
#: mark that ever reaches a command line.
MARK_ID = re.compile(r"^[0-9a-f]{8,32}$")

#: What `_compose()` strips from a locked payload today (wake_listen.py, the
#: `if self.locked:` branch); cards and floor go with them.
LOCK_STRIPPED = ("transcript", "reply", "partial", "thinking", "who", "who_label",
                 "collab", "tasks", "last_reply", "preview", "unprompted")

#: The fixtures M1 and M2 build against, named in M0 of the plan. One per
#: mock-up first, then the scenes with no picture.
REQUIRED = (
    "01-stacked", "02-delegation-before", "02-delegation-after", "03-message",
    "03-message-gone", "04-pass-before", "04-pass-waiting", "04-pass-after",
    "05-open-mic-before", "05-open-mic-after",
    "05-talk-over-1-speaking", "05-talk-over-2-cut", "05-talk-over-3-text",
    "contract-example", "one-agent", "ask", "queued", "two-approvals",
    "floor-speaking", "message-markup", "result-waiting", "many",
    "locked", "unlocked",
)


def _fixtures() -> list[Path]:
    return sorted(HUD.glob("cards-*.json"))


def _load(name: str) -> dict:
    return json.loads((HUD / f"cards-{name}.json").read_text())


def _all() -> list[tuple[str, dict]]:
    return [(p.stem.removeprefix("cards-"), json.loads(p.read_text()))
            for p in _fixtures()]


def _params() -> list:
    return [pytest.param(n, p, id=n) for n, p in _all()]


def _words(payload: dict) -> list[tuple[str, str]]:
    """Every piece of text a fixture would put on the screen, with where."""
    out = []
    for c in payload.get("cards", []):
        for f in TEXT_FIELDS:
            if c.get(f):
                out.append((f"{c['id']}.{f}", c[f]))
        for m in c.get("marks", []):
            if m.get("text"):
                out.append((f"{c['id']}.marks.{m['kind']}", m["text"]))
    return out


# --- the files --------------------------------------------------------------

def test_every_named_fixture_exists_and_nothing_else_hides_there():
    names = {p.stem.removeprefix("cards-") for p in _fixtures()}
    assert set(REQUIRED) <= names, sorted(set(REQUIRED) - names)
    assert names <= set(REQUIRED), (
        f"unlisted fixtures {sorted(names - set(REQUIRED))}: add them to REQUIRED")
    assert not [p.name for p in HUD.iterdir() if not p.name.startswith("cards-")]


@pytest.mark.parametrize("path", _fixtures(), ids=lambda p: p.stem)
def test_fixture_parses_as_a_state_file_object(path):
    payload = json.loads(path.read_text())
    assert isinstance(payload, dict)
    assert isinstance(payload.get("_scene"), str) and payload["_scene"]


# --- the shape of each payload ----------------------------------------------

@pytest.mark.parametrize("name,payload", _params())
def test_cards_floor_and_talk_over_keep_to_the_contract(name, payload):
    cards, floor, talk = payload["cards"], payload["floor"], payload["talk_over"]
    assert isinstance(cards, list) and isinstance(floor, dict)

    ids = [c["id"] for c in cards]
    assert len(ids) == len(set(ids)), f"{name}: an agent with two cards"
    for c in cards:
        assert set(c) == CARD_KEYS, f"{name}/{c.get('id')}: {sorted(set(c) ^ CARD_KEYS)}"
        assert c["state"] in CARD_STATES, f"{name}/{c['id']}: state {c['state']!r}"
        assert isinstance(c["floor"], bool)
        assert isinstance(c["id"], str) and c["id"]
        assert isinstance(c["label"], str) and c["label"]
        assert isinstance(c["for"], str)
        assert isinstance(c["marks"], list)

    if floor:
        allowed = FLOOR_KEYS | ({"until"} if floor.get("open") else set())
        assert FLOOR_KEYS <= set(floor) <= allowed, f"{name}: floor {sorted(floor)}"
        assert isinstance(floor["open"], bool)
        assert floor["window"] in FLOOR_WINDOWS
        if floor["open"]:
            assert isinstance(floor.get("until"), int)
        holders = [c["id"] for c in cards if c["floor"]]
        assert holders in ([], [floor["id"]]), f"{name}: floor {floor['id']} vs {holders}"
        assert holders, f"{name}: the floor's holder has no card"
    else:
        assert not any(c["floor"] for c in cards), f"{name}: a card holds no floor"

    assert set(talk) == {"available", "why"}
    assert isinstance(talk["available"], bool)
    assert talk["why"] in TALK_OVER_WHY


@pytest.mark.parametrize("name,payload", _params())
def test_marks_are_the_fixed_vocabulary_and_only_a_message_has_words(name, payload):
    for c in payload["cards"]:
        for m in c["marks"]:
            kind = m.get("kind")
            assert kind in MARK_KINDS, f"{name}/{c['id']}: mark {kind!r}"
            need, may = MARKS[kind]
            keys = set(m) - {"kind"}
            assert need <= keys <= need | may, f"{name}/{c['id']}/{kind}: {sorted(keys)}"
            if kind != "message":
                assert "text" not in m, f"{name}/{c['id']}: words on a {kind} mark"
            for key in ("id", "card"):
                if key in m:
                    assert MARK_ID.match(m[key]), f"{name}/{c['id']}/{kind}.{key}"
            for key in ("other",):
                if key in m:
                    assert isinstance(m[key], str) and m[key]
            for key in ("place", "count", "minutes"):
                if key in m:
                    assert type(m[key]) is int and m[key] >= 1
            for key in ("tainted", "quarantined"):
                if key in m:
                    assert type(m[key]) is bool


@pytest.mark.parametrize("name,payload", _params())
def test_every_text_field_is_a_string_within_its_cap(name, payload):
    for c in payload["cards"]:
        for f in TEXT_FIELDS:
            assert isinstance(c[f], str)
            assert len(c[f]) <= CARD_TEXT_MAX, f"{name}/{c['id']}.{f}: {len(c[f])}"
        for m in c["marks"]:
            if m["kind"] == "message":
                assert isinstance(m["text"], str) and m["text"]
                assert len(m["text"]) <= MESSAGE_TEXT_MAX, f"{name}/{c['id']}: message"


def test_the_caps_are_exercised_at_the_boundary_not_only_below_it():
    words = [t for _, p in _all() for t in (c[f] for c in p["cards"] for f in TEXT_FIELDS)]
    notes = [m["text"] for _, p in _all() for c in p["cards"] for m in c["marks"]
             if m["kind"] == "message"]
    assert CARD_TEXT_MAX in map(len, words)
    assert MESSAGE_TEXT_MAX in map(len, notes)


# --- the vocabulary is drawn, not only declared --------------------------------

def test_every_card_state_and_mark_kind_appears_in_some_fixture():
    states = {c["state"] for _, p in _all() for c in p["cards"]}
    kinds = {m["kind"] for _, p in _all() for c in p["cards"] for m in c["marks"]}
    assert states == CARD_STATES, sorted(CARD_STATES - states)
    assert kinds == MARK_KINDS, sorted(MARK_KINDS - kinds)
    windows = {p["floor"]["window"] for _, p in _all() if p["floor"]}
    assert {"open", "capture", ""} <= windows


# --- the old fields stay, so the popup and the preview still read them ---------

@pytest.mark.parametrize("name,payload", _params())
def test_the_old_top_level_fields_are_still_there(name, payload):
    import wake_listen
    assert payload["state"] in wake_listen.STATES
    assert isinstance(payload["live"], dict)
    assert isinstance(payload["crew"], list)
    assert isinstance(payload["open_mic"], dict)
    # The old open-mic field and the new floor say the same thing.
    floor = payload["floor"]
    if floor.get("open"):
        assert payload["open_mic"] == {"who": floor["label"], "id": floor["id"],
                                       "until": floor["until"]}
    else:
        assert payload["open_mic"] == {}
    crew = {a["id"] for a in payload["crew"]}
    for c in payload["cards"]:
        assert c["id"] == "main" or c["id"] in crew, f"{name}: {c['id']} not in crew"
    if payload["state"] != "locked":
        for key in ("who", "transcript", "reply"):
            assert isinstance(payload[key], str), f"{name}: {key}"


# --- a lock, and what comes back after it ----------------------------------

def test_the_locked_fixture_holds_no_text_field_at_all():
    payload = _load("locked")
    assert payload["state"] == "locked"
    assert payload["cards"] == [] and payload["floor"] == {}
    present = [k for k in LOCK_STRIPPED if k in payload]
    assert not present, f"stripped by a lock but present: {present}"
    assert payload["open_mic"] == {}


def test_unlocked_with_nothing_new_brings_no_words_back():
    """Finding 4 (F30): a card back after the unlock carries none of the words
    from before it."""
    payload = _load("unlocked")
    assert payload["cards"], "the hard case is a card that is back"
    assert _words(payload) == []
    assert payload["transcript"] == "" and payload["reply"] == ""


def test_the_revoked_message_leaves_nothing_of_itself():
    before, after = _load("03-message"), _load("03-message-gone")
    message = next(m for c in before["cards"] for m in c["marks"] if m["kind"] == "message")
    assert not any(m["kind"] == "message" for c in after["cards"] for m in c["marks"])
    assert message["text"] not in json.dumps(after, ensure_ascii=False)
    # Everything else is the same scene.
    strip = lambda p: [{**c, "marks": [m for m in c["marks"] if m["kind"] != "message"]}
                       for c in p["cards"]]
    assert strip(before) == strip(after)


# --- what the mock-ups decided ---------------------------------------------

def test_cards_keep_their_places_when_the_floor_moves():
    """D2: the outline moves, the cards do not."""
    order = lambda n: [c["id"] for c in _load(n)["cards"]]
    holder = lambda n: _load(n)["floor"]["id"]
    assert order("04-pass-before") == order("04-pass-waiting") == order("04-pass-after")
    assert holder("04-pass-before") == holder("04-pass-waiting") == "main"
    assert holder("04-pass-after") == "sora"
    assert order("05-open-mic-before") == order("05-open-mic-after")
    assert (holder("05-open-mic-before"), holder("05-open-mic-after")) == ("main", "sora")


def test_a_new_card_arrives_at_the_bottom():
    before = [c["id"] for c in _load("02-delegation-before")["cards"]]
    after = [c["id"] for c in _load("02-delegation-after")["cards"]]
    assert after[:-1] == before and after[-1] == "hazel"


def test_the_delegated_card_shows_no_task_wording():
    """D15: "Delegated . for Theo" and Hazel's own progress line, never the
    request's words."""
    hazel = next(c for c in _load("02-delegation-after")["cards"] if c["id"] == "hazel")
    assert hazel["for"] == "Theo"
    assert hazel["marks"] == [{"kind": "task", "other": "Theo"}]
    assert hazel["transcript"] == ""


def test_markup_in_a_message_is_kept_as_its_literal_characters():
    m = next(m for c in _load("message-markup")["cards"] for m in c["marks"]
             if m["kind"] == "message")
    assert m["text"] == "<b>bold</b> <img src=x>"
