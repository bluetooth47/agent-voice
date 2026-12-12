"""The HUD's card contract, written down once as code (multi-agent plan M0).

The state file gains `cards`, `floor` and `talk_over` (plan section 5, with
its "Amendments after M0's review"). The daemon half (`hud_cards.py`, M1)
and the QML half (`ui/HudCard.qml`, M2) are built in parallel against the
payloads in `tests/fixtures/hud/`, so this file is where the vocabulary
lives: the card states, the mark kinds, the id shapes, which fields carry
words, how long they may be, and what a lock leaves. A payload that breaks
it is a payload one half can produce and the other cannot draw.

Each fixture is a whole state file, the old top-level fields included, so
`bench/preview/preview.sh --state tests/fixtures/hud/cards-01-stacked.json`
draws it. The mock-up fixtures hold the agents, words and marks of the
picture they are named for, in the order the cards arrived (D2), so a
screenshot can be laid beside it; where one differs from its picture its
`_scene` says how. `_scene` is the one key no daemon writes.

Both halves are written down at the end of this file: `hud_cards.CARD_STATES`
and `hud_cards.MARK_KINDS` equal to the sets below (M1, the producer), and
the states and kinds `ui/HudCard.qml` handles, read through
`tests/qml_scan.py`, equal to them too (M2, the consumer).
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
    "approval":   ({"card", "count"}, set()),
    "next":       ({"other"}, set()),
    "result":     (set(), set()),
    "quiet":      ({"minutes"}, set()),
    "unprompted": (set(), set()),
}
MARK_KINDS = frozenset(MARKS)

CARD_KEYS = frozenset({"id", "label", "state", "floor", "transcript", "reply",
                       "kept", "for", "cut", "marks"})
#: The fields that carry words: each is plain text in QML, gone from a locked
#: payload, and empty once the readout has been cleared.
TEXT_FIELDS = ("transcript", "reply", "kept")
CARD_TEXT_MAX = 1200
MESSAGE_TEXT_MAX = 600

FLOOR_KEYS = frozenset({"id", "label", "open", "window"})
#: With open mic off the floor names a holder only while a window is open for
#: it; `open` and `""` exist only with open mic on.
WINDOWS_OPEN_MIC_OFF = frozenset({"capture", "followup", "talk"})
WINDOWS_OPEN_MIC_ON = frozenset({"open", "followup", "capture", "talk", ""})
#: The fixtures' clock (2026-12-08 12:00 UTC). An open floor closes ten
#: minutes after it, so a preview drawn that day reads "closes in 10 min";
#: never compared with the real clock, or the suite would rot on a date.
FIXTURE_NOW = 1796731200
#: Which top-level microphone states a window's floor goes with: while it is
#: capturing or listening for a follow-up, `_compose_line` shows that.
STATE_FOR_WINDOW = {"capture": {"capture", "transcribing"}, "followup": {"followup"}}
TALK_OVER_WHY = frozenset({"calibrated", "headset", "headset-off", "off", "unknown"})

#: Ids, matched whole. A mark's ids are the only thing from a mark that ever
#: reaches a command line. `approval.card` is `cards.CARD_ID`, twelve hex;
#: `message.id` is `collab.new_id()`, `token_hex(8)`.
APPROVAL_ID = re.compile(r"[0-9a-f]{12}")
MESSAGE_ID = re.compile(r"[0-9a-f]{16}")
CARD_ID = re.compile(r"[a-z0-9][a-z0-9-]{0,47}")

#: Every top-level key a locked payload may carry: the daemon's sticky fields
#: (`publish_agent` and `crew_fields`, none of them words anybody said), the
#: microphone's state, `live` with every agent idle, and the empty or absent
#: card fields. An allow-list, so a key nobody thought of fails here.
LOCKED_KEYS = frozenset({
    "_scene", "state", "muted", "live", "open_mic", "talk_over", "cards", "floor",
    "agent", "level", "levels", "posture", "remembers", "overriding", "governed",
    "takes_model", "model", "efforts", "effort", "model_lists", "verifier",
    "crew", "guide", "agent_files", "limit_hits", "service", "wake_decision",
    "name_problems",
})
#: After the unlock, the same plus the old readout's fields, which must be
#: empty or name an agent: nothing from before the lock.
UNLOCKED_KEYS = LOCKED_KEYS | {"level_db", "who", "who_label", "transcript", "reply",
                               "tasks", "collab"}
#: What `Task.public()` puts in the state file: names and ids, never the brief
#: or the request. `reason` (a refusal's sentence) is left out after an unlock.
TASK_KEYS = frozenset({"id", "kind", "from", "to", "from_label", "to_label", "state",
                       "created", "position"})

#: The fixtures M1 and M2 build against, named in M0 of the plan. One per
#: mock-up first, then the scenes with no picture.
REQUIRED = (
    "01-stacked", "02-delegation-before", "02-delegation-after", "03-message",
    "03-message-gone", "04-pass-before", "04-pass-waiting", "04-pass-after",
    "05-open-mic-before", "05-open-mic-after",
    "05-talk-over-1-speaking", "05-talk-over-2-cut", "05-talk-over-3-text",
    "contract-example", "one-agent", "ask", "queued", "two-approvals",
    "floor-speaking", "message-markup", "followup", "result-waiting", "many",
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
    """Every piece of text a payload's cards would put on the screen."""
    out = []
    for c in payload.get("cards") or []:
        for f in TEXT_FIELDS:
            if c.get(f):
                out.append((f"{c['id']}.{f}", c[f]))
        for m in c.get("marks", []):
            if m.get("text"):
                out.append((f"{c['id']}.marks.{m['kind']}", m["text"]))
    return out


def _strings(value) -> list[str]:
    """Every string anywhere in a JSON value, keys included."""
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [s for k, v in value.items() for s in (k, *_strings(v))]
    if isinstance(value, list):
        return [s for v in value for s in _strings(v)]
    return []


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
    if payload["state"] != "locked":
        # Only a locked payload may leave them out (M1 removes them there).
        assert "cards" in payload and "floor" in payload, name
    cards, floor = payload.get("cards", []), payload.get("floor", {})
    talk = payload["talk_over"]
    assert isinstance(cards, list) and isinstance(floor, dict)

    ids = [c["id"] for c in cards]
    assert len(ids) == len(set(ids)), f"{name}: an agent with two cards"
    for c in cards:
        assert set(c) == CARD_KEYS, f"{name}/{c.get('id')}: {sorted(set(c) ^ CARD_KEYS)}"
        assert isinstance(c["id"], str) and CARD_ID.fullmatch(c["id"]), f"{name}: id {c['id']!r}"
        assert c["state"] in CARD_STATES, f"{name}/{c['id']}: state {c['state']!r}"
        assert isinstance(c["floor"], bool)
        assert isinstance(c["label"], str) and c["label"]
        assert isinstance(c["for"], str)
        # Multi-agent M6, review round 2: the exchange was talked over. A
        # flag on the card, not a mark -- it lingers and fades with the
        # reply, where a mark goes with its payload (finding 3) -- and never
        # on a card with no words to have been cut.
        assert type(c["cut"]) is bool
        if c["cut"]:
            assert c["reply"], f"{name}/{c['id']}: cut with no reply"
        assert isinstance(c["marks"], list)

    if floor:
        allowed = FLOOR_KEYS | ({"until"} if floor.get("open") is True else set())
        assert FLOOR_KEYS <= set(floor) <= allowed, f"{name}: floor {sorted(floor)}"
        assert CARD_ID.fullmatch(floor["id"]), f"{name}: floor id {floor['id']!r}"
        assert type(floor["open"]) is bool
        windows = WINDOWS_OPEN_MIC_ON if floor["open"] else WINDOWS_OPEN_MIC_OFF
        assert floor["window"] in windows, f"{name}: open={floor['open']} window={floor['window']!r}"
        if floor["open"]:
            until = floor.get("until")
            assert type(until) is int and FIXTURE_NOW < until <= FIXTURE_NOW + 3600, (
                f"{name}: until {until!r} against the fixtures' clock")
        holders = [c["id"] for c in cards if c["floor"]]
        assert holders == [floor["id"]], f"{name}: floor {floor['id']} vs cards {holders}"
    else:
        assert not any(c["floor"] for c in cards), f"{name}: an outline with no floor"

    assert set(talk) == {"available", "why"}
    assert isinstance(talk["available"], bool)
    assert talk["why"] in TALK_OVER_WHY


@pytest.mark.parametrize("name,payload", _params())
def test_marks_are_the_fixed_vocabulary_and_only_a_message_has_words(name, payload):
    for c in payload.get("cards", []):
        for m in c["marks"]:
            kind = m.get("kind")
            assert kind in MARK_KINDS, f"{name}/{c['id']}: mark {kind!r}"
            need, may = MARKS[kind]
            keys = set(m) - {"kind"}
            assert need <= keys <= need | may, f"{name}/{c['id']}/{kind}: {sorted(keys)}"
            if kind != "message":
                assert "text" not in m, f"{name}/{c['id']}: words on a {kind} mark"
            if kind == "approval":
                assert isinstance(m["card"], str) and APPROVAL_ID.fullmatch(m["card"]), (
                    f"{name}/{c['id']}: approval card {m['card']!r}")
            if kind == "message":
                assert isinstance(m["id"], str) and MESSAGE_ID.fullmatch(m["id"]), (
                    f"{name}/{c['id']}: message id {m['id']!r}")
            if "other" in m:
                assert isinstance(m["other"], str) and m["other"]
            for key in ("place", "count", "minutes"):
                if key in m:
                    assert type(m[key]) is int and m[key] >= 1
            for key in ("tainted", "quarantined"):
                if key in m:
                    assert type(m[key]) is bool


@pytest.mark.parametrize("name,payload", _params())
def test_every_text_field_is_a_string_within_its_cap(name, payload):
    for c in payload.get("cards", []):
        for f in TEXT_FIELDS:
            assert isinstance(c[f], str)
            assert len(c[f]) <= CARD_TEXT_MAX, f"{name}/{c['id']}.{f}: {len(c[f])}"
        for m in c["marks"]:
            if m["kind"] == "message":
                assert isinstance(m["text"], str) and m["text"]
                assert len(m["text"]) <= MESSAGE_TEXT_MAX, f"{name}/{c['id']}: message"


@pytest.mark.parametrize("name,payload", _params())
def test_a_card_on_a_task_shows_no_transcript(name, payload):
    """D15 and the amendment: the `task` mark and `for` say whose task it is;
    no "(task from Theo)" and never the request's words."""
    for c in payload.get("cards", []):
        on_task = any(m["kind"] == "task" for m in c["marks"])
        if on_task:
            assert c["transcript"] == "", f"{name}/{c['id']}: {c['transcript']!r}"
        # Both ways: `for` says whose task it is, and only a task fills it.
        assert bool(c["for"]) == on_task, f"{name}/{c['id']}: for={c['for']!r}"


def test_the_caps_are_exercised_at_the_boundary_not_only_below_it():
    words = [t for _, p in _all() for t in
             (c[f] for c in p.get("cards", []) for f in TEXT_FIELDS)]
    notes = [m["text"] for _, p in _all() for c in p.get("cards", []) for m in c["marks"]
             if m["kind"] == "message"]
    assert CARD_TEXT_MAX in map(len, words)
    assert MESSAGE_TEXT_MAX in map(len, notes)


# --- the vocabulary is drawn, not only declared --------------------------------

def test_every_card_state_mark_kind_and_window_appears_in_some_fixture():
    states = {c["state"] for _, p in _all() for c in p.get("cards", [])}
    kinds = {m["kind"] for _, p in _all() for c in p.get("cards", []) for m in c["marks"]}
    assert states == CARD_STATES, sorted(CARD_STATES - states)
    assert kinds == MARK_KINDS, sorted(MARK_KINDS - kinds)
    windows = {(p["floor"]["open"], p["floor"]["window"]) for _, p in _all() if p.get("floor")}
    assert {(True, "open"), (True, "capture"), (True, ""), (False, "followup")} <= windows


# --- the old fields stay, so the popup and the preview still read them ---------

@pytest.mark.parametrize("name,payload", _params())
def test_the_old_top_level_fields_are_still_there(name, payload):
    import wake_listen
    assert payload["state"] in wake_listen.STATES
    assert isinstance(payload["crew"], list)
    assert isinstance(payload["open_mic"], dict)
    # `live` lists every agent, the main one as "", as _compose_line does.
    crew = {a["id"] for a in payload["crew"]}
    assert set(payload["live"]) == {""} | crew, f"{name}: live {sorted(payload['live'])}"
    live_states = set(wake_listen.STATES) | {"idle"}
    assert set(payload["live"].values()) <= live_states, f"{name}: live {payload['live']}"
    # The old open-mic field and the new floor say the same thing.
    floor = payload.get("floor") or {}
    if floor.get("open"):
        assert payload["open_mic"] == {"who": floor["label"], "id": floor["id"],
                                       "until": floor["until"]}
    else:
        assert payload["open_mic"] == {}
    for c in payload.get("cards", []):
        assert c["id"] == "main" or c["id"] in crew, f"{name}: {c['id']} not in crew"
    # A window's floor and the microphone's own state agree.
    assert set().union(*STATE_FOR_WINDOW.values()) <= set(wake_listen.STATES)
    if floor.get("window") in STATE_FOR_WINDOW:
        assert payload["state"] in STATE_FOR_WINDOW[floor["window"]], (
            f"{name}: window {floor['window']!r} with state {payload['state']!r}")
    if payload["state"] != "locked":
        for key in ("who", "transcript", "reply"):
            assert isinstance(payload[key], str), f"{name}: {key}"


# --- a lock, and what comes back after it ----------------------------------

def _texts_of_other_fixtures(but: str) -> set[str]:
    return {t for n, p in _all() if n != but for _, t in _words(p)}


def test_the_locked_payload_carries_only_what_a_lock_allows():
    payload = _load("locked")
    assert payload["state"] == "locked"
    extra = set(payload) - LOCKED_KEYS
    assert not extra, f"not allowed on a locked payload: {sorted(extra)}"
    # Removed or empty: a consumer reads absent as empty.
    assert payload.get("cards", []) == [] and payload.get("floor", {}) == {}
    # A lock ends open mic ("the microphone is off"). It stops every turn
    # but not a delegated task (silence()), so `live` may say one is running:
    # a state, never words.
    assert payload["open_mic"] == {}
    import wake_listen
    assert set(payload["live"].values()) <= set(wake_listen.STATES) | {"idle"}


def test_unlocked_with_nothing_new_brings_no_words_back():
    """Finding 4 (F30): a card back after the unlock carries none of the words
    from before it."""
    payload = _load("unlocked")
    assert payload["cards"], "the hard case is a card that is back"
    extra = set(payload) - UNLOCKED_KEYS
    assert not extra, f"not allowed after an unlock with nothing new: {sorted(extra)}"
    assert _words(payload) == []
    assert payload["transcript"] == "" and payload["reply"] == ""
    # The old readout's names and the task line: built from labels only.
    tasks = payload.get("tasks", [])
    for t in tasks:
        assert set(t) <= TASK_KEYS, f"task carries {sorted(set(t) - TASK_KEYS)}"
    labels = {c["label"] for c in payload["cards"]}
    labels |= {t[k] for t in tasks for k in ("from_label", "to_label")}
    fors = {f"{a} (for {b})" for a in labels for b in labels if a != b}
    assert payload["who_label"] in {""} | labels | fors, payload["who_label"]
    lines = {f"{t['to_label']} (for {t['from_label']}): working"
             for t in tasks if t["state"] == "active" and t["kind"] != "ask"}
    assert payload.get("collab", "") in {""} | lines, payload.get("collab")


@pytest.mark.parametrize("name", ["locked", "unlocked"])
def test_no_words_from_any_scene_reach_a_locked_or_unlocked_payload(name):
    strings = _strings(_load(name))
    texts = _texts_of_other_fixtures(name)
    assert texts, "nothing to look for"
    leaked = sorted({t for t in texts for s in strings if t in s})
    assert not leaked, f"{name} carries {leaked}"


def test_the_revoked_message_leaves_nothing_of_itself():
    before, after = _load("03-message"), _load("03-message-gone")
    message = next(m for c in before["cards"] for m in c["marks"] if m["kind"] == "message")
    assert not any(m["kind"] == "message" for c in after["cards"] for m in c["marks"])
    assert message["text"] not in json.dumps(after, ensure_ascii=False)
    # Everything else is the same scene.
    strip = lambda p: [{**c, "marks": [m for m in c["marks"] if m["kind"] != "message"]}
                       for c in p["cards"]]
    assert strip(before) == strip(after)


# --- what the mock-ups and the review decided ---------------------------------

def test_cards_keep_their_places_when_the_floor_moves():
    """D2: the outline moves, the cards do not."""
    order = lambda n: [c["id"] for c in _load(n)["cards"]]
    holder = lambda n: _load(n)["floor"]["id"]
    assert order("04-pass-before") == order("04-pass-waiting") == order("04-pass-after")
    assert holder("04-pass-before") == holder("04-pass-waiting") == "main"
    assert holder("04-pass-after") == "sora"
    assert order("05-open-mic-before") == order("05-open-mic-after")
    assert (holder("05-open-mic-before"), holder("05-open-mic-after")) == ("main", "sora")


def test_naming_another_agent_does_not_stop_the_floor_holder():
    """05: Theo is working before Sora is named and still working after."""
    theo = lambda n: next(c for c in _load(n)["cards"] if c["id"] == "main")
    assert theo("05-open-mic-before")["state"] == "thinking"
    assert theo("05-open-mic-after")["state"] == "thinking"


def test_a_new_card_arrives_at_the_bottom():
    before = [c["id"] for c in _load("02-delegation-before")["cards"]]
    after = [c["id"] for c in _load("02-delegation-after")["cards"]]
    assert after[:-1] == before and after[-1] == "hazel"


def test_the_delegated_card_is_not_worded_like_the_task():
    """D15: "Delegated . for Theo" and Hazel's own progress line. The picture
    quotes the task ("Draft the new voice pop-up."); the fixture's line must
    not read like it, or a preview beside the picture looks like a leak."""
    hazel = next(c for c in _load("02-delegation-after")["cards"] if c["id"] == "hazel")
    assert hazel["for"] == "Theo"
    assert hazel["marks"] == [{"kind": "task", "other": "Theo"}]
    assert "voice pop-up" not in hazel["reply"].lower()


def test_an_ask_gives_its_target_no_card():
    """M4a: an ask's side turn is not a card reason; the asker's mark shows it."""
    payload = _load("ask")
    assert [c["id"] for c in payload["cards"]] == ["main"]
    assert payload["cards"][0]["marks"] == [{"kind": "asked", "other": "Sora"}]
    assert payload["live"]["sora"] == "thinking"


def test_markup_in_a_message_is_kept_as_its_literal_characters():
    m = next(m for c in _load("message-markup")["cards"] for m in c["marks"]
             if m["kind"] == "message")
    assert m["text"] == "<b>bold</b> <img src=x>"


# --- the producer: what the daemon can emit is exactly this (added in M1) ------

def test_the_daemon_composes_from_exactly_this_vocabulary():
    """The other half of "checked against both ends": `hud_cards` is what
    writes cards, so its states, kinds and caps are these, no more and no
    fewer. The consumer half (ui/HudCard.qml, through qml_scan) is below."""
    import hud_cards
    assert hud_cards.CARD_STATES == CARD_STATES
    assert hud_cards.MARK_KINDS == MARK_KINDS
    assert hud_cards.CARD_TEXT_MAX == CARD_TEXT_MAX
    assert hud_cards.MESSAGE_TEXT_MAX == MESSAGE_TEXT_MAX
    assert hud_cards.AGENT_ID.pattern == CARD_ID.pattern


# --- the consumer: what ui/HudCard.qml draws (M2) ------------------------------

def _hudcard_vocabulary() -> tuple[set[str], set[str]]:
    """The states `stateWords` names and the kinds `markWords()` has a case
    for, read structurally: the braces matched by qml_scan, the words read
    from the source at the same offsets."""
    from qml_scan import scan
    sc = scan(ROOT / "ui" / "HudCard.qml")
    at = sc.clean.index("readonly property var stateWords:")
    brace = sc.clean.index("{", at)
    states = set(re.findall(r'"(\w+)"\s*:', sc.src[brace:sc.closes[brace]]))
    at = sc.clean.index("function markWords(")
    brace = sc.clean.index("{", at)
    kinds = set(re.findall(r'\bcase\s+"(\w+)"\s*:', sc.src[brace:sc.closes[brace]]))
    return states, kinds


def test_the_card_draws_exactly_the_contracts_states_and_marks():
    """A state the card has no word for is drawn as nothing; a kind it has no
    case for is not drawn at all. Either way one half could produce what the
    other cannot show, and a word for a state nobody sends is dead code."""
    states, kinds = _hudcard_vocabulary()
    assert states == CARD_STATES, (sorted(CARD_STATES - states), sorted(states - CARD_STATES))
    assert kinds == MARK_KINDS, (sorted(MARK_KINDS - kinds), sorted(kinds - MARK_KINDS))
