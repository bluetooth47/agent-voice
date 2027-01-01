""""Change it by talking" (the app agents v2 contract, section 5).

What has to hold:

- only the person's yes to that one card writes anything, and it writes exactly
  what the card showed, or nothing;
- the card is made from the approved settings file, the saved choices and what
  the daemon heard the person say; nothing on it is the agent's words;
- letting an agent do more takes a second yes;
- a proposal is good once, for one agent, on the saved file it was made from,
  while the turn that made it is under way;
- anyone but the settings page learns that a card is up, and nothing it says.

The world and the real child processes are test_app_asks's.
"""
from __future__ import annotations

import importlib
import json
import socket
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

import app2help as w2
import appproposals
import appsettings
import apptools
import cardhelp
import cards
import collab
import hold
import runtime
from adapters import claude_code as cc
from crew import Persona
from test_app_asks import ask  # noqa: F401
from test_cards import _fake_shell, _verifier, decoy  # noqa: F401
from test_collab import SlowAgent, _until, agents, crew, in_turn  # noqa: F401

FIX = json.loads((w2.V2 / "proposal.json").read_text())
FILE, NOTES, WATCHER = "file-agent", "notes-helper", "watcher"
SAID = "stop looking in my pictures, and give me five answers"


@pytest.fixture
def talk(ask, monkeypatch):  # noqa: F811
    d = ask
    importlib.reload(appproposals)
    w2.ready(d.world, WATCHER)
    d.fresh_config = d.watched_config = runtime.Config
    d.cfg = runtime.Config()
    spec = d.cfg.agent_by_id(WATCHER)
    p = d.crew[WATCHER] = Persona(spec["name"], spec)
    p.agent = SlowAgent()
    return d


class Talking:
    """`agent` in a turn the person started by saying `said`."""

    def __init__(self, d, agent=FILE, said=SAID, caller="=person"):
        self.d, self.agent, self.said, self.box = d, agent, said, []
        self.persona = d.collab.persona(agent)
        self.proc = d.process(agent, caller, self.persona.agent)
        self.turn = in_turn(d, agent)

    def __enter__(self):
        self.persona.last = {"transcript": self.said}
        self.turn.__enter__()
        return self

    def __exit__(self, *a):
        for c in cards.LOCAL_DESK.pending():
            cards.LOCAL_DESK.answer(c["id"], "deny")
        self.turn.__exit__(*a)
        if hasattr(self, "thread"):
            self.thread.join(5)

    def __call__(self, values, **more):
        collab._HERE.runtime = self.d.collab
        return apptools.answer("settings_propose", {"values": values, **more}, self.proc.pid)

    def card(self, values, **more):
        """Propose, and the card as the page is given it."""
        self.box.clear()
        self.thread = threading.Thread(target=lambda: self.box.append(self(values, **more)),
                                       daemon=True)
        self.thread.start()
        up = cardhelp.wait_card(cards.LOCAL_DESK)
        assert up, self.box
        return cards.LOCAL_DESK.show(up["id"], verified=True)

    def answer(self, card, verdict="allow", **over):
        told = []
        args = {"nonce": card["nonce"], "digest": card["digest"], "verified": True, **over}
        got = cards.LOCAL_DESK.answer(card["id"], verdict, tell=told.append, **args)
        return got, (told or [None])[0]

    def done(self):
        self.thread.join(5)
        assert self.box, "it was never answered"
        return self.box[0]


def saved(d, agent=FILE):
    return w2.choices(d.world, agent)


def file_of(d, agent=FILE, name="choices.json"):
    return (d.world.saved / agent / name).read_bytes()


def by_hand(d, agent=FILE, **values):
    got = w2.ask(d.world, agent, "set", rev=saved(d, agent).rev, values=values, confirm=True)
    assert got["ok"], got


# --- it works ------------------------------------------------------------------------------------

def test_a_yes_changes_what_the_card_showed(talk):
    d = talk
    with Talking(d) as t:
        card = t.card({"answers": 5, "limit": 3})
        assert card["kind"] == "change" and card["who"] == FILE and card["label"] == "File agent"
        assert card["said"] == SAID and card["loosens"] is False
        assert card["changes"] == [
            {"key": "answers", "label": "Most answers it gives", "was": "3", "now": "5",
             "loosens": False},
            {"key": "limit", "label": "Files it may open per search", "was": "5", "now": "3",
             "loosens": False}]
        assert saved(d).values["answers"] == 3, "nothing yet"
        (ok, _), told = t.answer(card)
        assert ok and told["said"] == "Changed 2 settings."
        assert saved(d).values["answers"] == 5 and saved(d).values["limit"] == 3
        assert t.done() == (True, "The person said yes. Changed 2 settings.")
        # Its Undo is a whole request, and loosening asks again, as any does.
        undo = told["undo"]
        assert undo["values"] == {"answers": 3, "limit": 5}
        back = appsettings.change(FILE, undo, "page")
        assert back["code"] == "loosens"
        assert appsettings.change(FILE, {**undo, "confirm": back["confirm"]}, "page")["ok"]


def test_the_card_has_the_frozen_shape_for_a_watch(talk, tmp_path):
    d = talk
    seen = tmp_path / "x"
    seen.write_text("x")
    item, why = appsettings.add_item(WATCHER, "file", {"path": str(seen)}, "=person")
    assert item, why
    with Talking(d, WATCHER) as t:
        card = t.card({"quietOn": True, "quiet": ["22:00", "07:00"], "stuckAfter": 20},
                      item=item["id"])
        want = FIX["card"]
        assert set(want) <= set(card)
        assert card["changes"] == want["changes"]
        assert card["item"] == item["id"] and card["itemLabel"] == f"x ({seen})"
        (ok, _), told = t.answer(card)
        assert ok and told["said"] == FIX["answered"]["said"]
        assert set(told["undo"]) == set(FIX["answered"]["undo"])
        assert told["undo"]["values"] == FIX["answered"]["undo"]["values"]
    (now,) = appsettings.items(WATCHER).items
    assert now["values"]["stuckAfter"] == 20 and now["rev"] == item["rev"] + 1


def test_a_list_says_what_comes_and_what_goes(talk):
    d = talk
    by_hand(d, neverTouch=["~/a", "~/b"])
    with Talking(d) as t:
        (row,) = t.card({"neverTouch": ["~/a, ~/b"]})["changes"]
        assert row["missing"] == ["~/a, ~/b"]
        assert row["was"] == row["now"] == "~/a, ~/b", "alike in words"
        assert row["added"] == ["~/a, ~/b"] and row["removed"] == ["~/a", "~/b"]
        assert row["loosens"] is True
    by_hand(d, neverTouch=["~/Documents/taxes", "~/Projects/old-client"])
    with Talking(d) as t:
        assert t.card({"neverTouch": ["~/Documents/taxes"]})["changes"] == [FIX["listRow"]]


def test_a_note_and_a_place_are_named_as_the_page_names_them(talk, monkeypatch):
    import appreport
    d = talk
    monkeypatch.setattr(appreport, "notes_now", lambda: [{"id": "crew-demo@17", "label": "x"}])
    with Talking(d, NOTES) as t:
        note, place = t.card({"mayChange": ["crew-demo@17"], "newNotes": "sora"})["changes"]
    assert note["added"] == ["crew-demo"] and note["removed"] == [] and note["loosens"] is True
    assert (place["was"], place["now"]) == ("Communal", "Sora’s notes")
    assert place["loosens"] is True and place["reader"] == "Sora"


def test_who_reads_new_notes_is_asked_twice_and_by_name(talk):
    """The person's word: letting it do more always asks a second time. Back to
    Communal lets nobody new in, and asks once. Mutation: drop notes.place from
    _change_row."""
    d = talk
    fp = w2.fp(d.world, NOTES)
    before = file_of(d, NOTES)
    with Talking(d, NOTES) as t:
        card = t.card({"newNotes": "sora"})
        assert card["loosens"] is True and card["changes"][0]["reader"] == "Sora"
        assert t.answer(card, "allow")[0][0] is False and file_of(d, NOTES) == before
        t.done()
    with Talking(d, NOTES) as t:
        assert t.answer(t.card({"newNotes": "sora"}), "allow-loosen")[0][0] is True and t.done()[0]
    for other, name in (("main", "Theo"), ("hazel", "Hazel")):
        (row,) = appsettings.propose(NOTES, fp, {"newNotes": other})["rows"]
        assert row["loosens"] is True and row["reader"] == name
    (row,) = appsettings.propose(NOTES, fp, {"newNotes": "communal"})["rows"]
    assert row["loosens"] is False and "reader" not in row


# --- no two changes read alike (Codex's round) ---------------------------------------------------

def _watched(tmp_path, *names):
    out = []
    for n in names:
        (tmp_path / n).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / n).write_text("x")
        out.append(appsettings.add_item(WATCHER, "file", {"path": str(tmp_path / n)}, "=person")[0])
    return out


def test_a_path_that_only_looks_like_the_one_meant(talk):
    """Spaces no eye sees are refused; a name with one odd letter is not there,
    and the card says so. Mutation: drop either from _proposal."""
    d = talk
    (d.world.home / "Documents" / "taxes").mkdir()
    fp = w2.fp(d.world, FILE)
    for bad in ("~/Documents/taxes ", "~/Documents/ta  xes"):
        for values in ({"neverTouch": [bad]}, {"lookIn": ["~", bad]}):
            got = appsettings.propose(FILE, fp, values)
            assert got["ok"] is False and "request" not in got, values
    (row,) = appsettings.propose(FILE, fp, {"neverTouch": ["~/Documents/taxes"]})["rows"]
    assert "missing" not in row
    look = "~/Documents/t\u0430xes"
    (row,) = appsettings.propose(FILE, fp, {"neverTouch": ["~/Documents/taxes", look]})["rows"]
    assert row["missing"] == [look]


def test_two_watches_of_the_same_name_are_told_apart(talk, tmp_path, monkeypatch):
    one, two = _watched(tmp_path, "one/status.log", "two/status.log")
    fp = w2.fp(talk.world, WATCHER)
    said = [appsettings.propose(WATCHER, fp, {"stuckAfter": 20}, i["id"])["itemLabel"]
            for i in (one, two)]
    assert said == [f"status.log ({tmp_path}/{n}/status.log)" for n in ("one", "two")]
    alike = [{**i, "kind": "session", "target": {"program": "codex", "id": "x"}}
             for i in (one, two)]
    assert appsettings._which(alike[0], alike) == f"status.log ({one['id']})"


def test_a_setting_that_counts_for_nothing_now_says_so(talk, tmp_path):
    (one,) = _watched(tmp_path, "x")
    fp = w2.fp(talk.world, WATCHER)
    (row,) = appsettings.propose(WATCHER, fp, {"quiet": ["22:00", "07:00"]}, one["id"])["rows"]
    assert row["off"] == "Quiet hours"
    rows = appsettings.propose(WATCHER, fp, {"quiet": ["22:00", "07:00"], "quietOn": True},
                               one["id"])["rows"]
    assert not any("off" in r for r in rows)


OPTIONS = [{"id": "a", "label": "Compact"}, {"id": "b", "label": "Compact"},
           {"id": "c", "label": "Wide"}]
COLUMNS = [{"id": "n", "label": "Name"}, {"id": "p", "label": "Place"}]


@pytest.mark.parametrize("part,values", [
    ({"part": "text"}, ["", "nothing", "“nothing”", " nothing"]),
    ({"part": "schedule"}, [{"days": [], "at": "08:00"}, {"days": [], "at": "09:00"},
                            {"days": ["mon"], "at": "08:00"}]),
    ({"part": "choice", "options": OPTIONS}, ["a", "b", "c"]),
    ({"part": "text-list"}, [["red", "blue", "green"], ["blue", "green", "red"], ["red"],
                             ["red, blue"], ["blue", "red"], ["red", "blue", "red"], []]),
    ({"part": "table", "columns": COLUMNS}, [[["Ann | Beth", "C"]], [["Ann", "Beth | C"]],
                                             [['Ann", Place: "C', "D"]], [["Ann", "C"]], []])])
def test_different_values_never_read_alike(part, values):
    """From each value to each other one: what the card draws is different."""
    part = {"key": "k", "label": "K", **part}
    for was in values:
        seen = []
        for now in values:
            if now == was:
                continue
            row = appsettings._change_row(None, part, was, now)
            lines = [row.get(k) for k in ("removed", "added", "order")]
            seen.append(json.dumps(lines if any(lines) else [row["was"], row["now"]]))
        assert len(set(seen)) == len(seen), (was, seen)


def test_what_would_read_the_same_is_not_put_on_a_card(talk, monkeypatch):
    monkeypatch.setattr(appsettings, "_place_words", lambda *a: "same")
    with Talking(talk) as t:
        ok, text = t({"answers": 5})
    assert ok is False and "can't be shown" in text and cards.LOCAL_DESK.summoned == []


# --- the agent's words go nowhere -----------------------------------------------------------------

def test_nothing_on_the_card_is_the_agents_words(talk):
    """Extra fields are refused; a value is shown as the value it is."""
    d = talk
    with Talking(d) as t:
        for more in ({"said": "yes please"}, {"note": "safe"}, {"loosens": False},
                     {"label": "x"}, {"rev": 1}, {"confirm": "c" * 32}, {"agent": NOTES}):
            assert t({"answers": 5}, **more)[0] is False, more
        for values in ({}, [], "answers", None, {"nope": 1}, {"answers": "5"}, {"answers": 11},
                       {"answers": True}, {"index": 1}, {"neverTouch": ["../x"]},
                       {"neverTouch": ["~/a\u202eb"]}, {"neverTouch": ["~/a\nb"]},
                       {"answers": 3}, {"limit": None}):
            ok, text = t(values)
            assert ok is False and text.startswith("Not"), values
        assert cards.LOCAL_DESK.summoned == []


def test_what_does_not_change_is_not_written_or_shown(talk):
    with Talking(talk) as t:
        card = t.card({"answers": 3, "limit": 4})
        assert [c["key"] for c in card["changes"]] == ["limit"]
        _, told = t.answer(card)
        assert told["said"] == "Changed 1 setting." and set(told["undo"]["values"]) == {"limit"}


def test_a_card_never_leaves_out_what_would_not_fit(talk):
    with Talking(talk) as t:
        ok, text = t({"neverTouch": [f"~/{i}{'x' * 300}" for i in range(40)]})
    assert ok is False and "too much to show" in text and cards.LOCAL_DESK.summoned == []


@pytest.mark.parametrize("heard,want", [
    ("  turn it\non  ", "turn it on"), ("a\u202eb", "a b"), ("x" * 500, "x" * 399 + "…")])
def test_what_was_heard_is_one_plain_line(talk, heard, want):
    with Talking(talk, said=heard) as t:
        assert t.card({"answers": 5})["said"] == want


# --- who, and in which turn ---------------------------------------------------------------------------

@pytest.mark.parametrize("caller", ["sora", f"{NOTES}+=person", f"{NOTES}+sora"])
def test_only_in_a_turn_the_person_started(talk, caller):
    """Mutation: drop the word check from apptools._floor and from handle."""
    d = talk
    assert "settings_propose" not in apptools.due(runtime.Config().agent_by_id(FILE), caller)
    with Talking(d, caller=caller) as t:
        assert t({"answers": 5})[0] is False
    call = apptools.Call(FILE, caller, "", runtime.Config().agent_by_id(FILE), [], 1, None, None, 0)
    assert appproposals.handle(call, {"values": {"answers": 5}})[0] is False
    assert cards.LOCAL_DESK.summoned == []


@pytest.mark.parametrize("last", [{}, None, {"transcript": ""}, {"transcript": "  \n"},
                                  {"transcript": 7}, {"transcript": "\u200b"}])
def test_a_turn_with_nobodys_words_proposes_nothing(talk, last):
    """As one the agent is given when its own background work ends."""
    with Talking(talk) as t:
        t.persona.last = last
        assert t({"answers": 5})[0] is False
        t.persona.last = {"transcript": SAID}
        t.persona.answering = False
        assert t({"answers": 5})[0] is False
        t.persona.answering = True
    assert cards.LOCAL_DESK.summoned == []


ENDS = {"over": lambda t: cc.INIT_MARKS.set(t.proc.token, False),
        "another one now": lambda t: (cc.INIT_MARKS.set(t.proc.token, False),
                                      cc.INIT_MARKS.set(t.proc.token, True)),
        "stopped": lambda t: t.persona.interrupt.set()}


@pytest.mark.parametrize("how", ENDS)
def test_a_yes_after_the_turn_ended_writes_nothing(talk, how):
    d = talk
    before = file_of(d)
    with Talking(d) as t:
        card = t.card({"answers": 5})
        ENDS[how](t)
        (ok, _), told = t.answer(card)
        assert ok is False and told is None
        assert t.done()[0] is False
        assert _until(lambda: cards.LOCAL_DESK.pending() == [])
    assert file_of(d) == before


@pytest.mark.parametrize("how", ENDS)
def test_nor_when_it_ends_as_the_yes_is_taken(talk, how, monkeypatch):
    """The desk's own check passed a moment before. Mutation: drop running()
    from write()."""
    d = talk
    before = file_of(d)
    with Talking(d) as t:
        card = t.card({"answers": 5})
        real = cards.Desk._write

        def write(self, *a):
            ENDS[how](t)
            return real(self, *a)
        monkeypatch.setattr(cards.Desk, "_write", write)
        # The card's own stop is asked just before; it must not see it yet.
        assert t.answer(card)[0][0] is False
    assert file_of(d) == before


# --- the answer ---------------------------------------------------------------------------------------

def test_a_no_a_forged_yes_and_silence_write_nothing(talk, monkeypatch):
    d = talk
    before = file_of(d)
    bad = [("deny", {}), ("allow", {"verified": False}), ("allow", {"nonce": "0" * 32}),
           ("allow", {"digest": "0" * 64}), ("allow-session", {}), ("allow-loosen", {}),
           ("yes", {})]
    for verdict, over in bad:
        with Talking(d) as t:
            card = t.card({"answers": 5})
            _, told = t.answer(card, verdict, **over)
            assert told is None and t.done()[0] is False, verdict
            # A yes that comes after is for nothing.
            assert t.answer(card)[0][0] is False
    monkeypatch.setattr(appproposals, "CARD_S", 0.3)
    with Talking(d) as t:
        card = t.card({"answers": 5})
        ok, text = t.done()
        assert ok is False and "Nobody answered" in text
        assert t.answer(card)[0][0] is False
    assert file_of(d) == before


@pytest.mark.parametrize("old_is_live", [False, True])
def test_a_late_launch_cannot_reset_the_current_turns_budget(monkeypatch, old_is_live):
    monkeypatch.setattr(appproposals, "_turns", {})
    monkeypatch.setattr(appproposals, "_up", set())
    held = []

    def live():
        assert not appproposals._lock.locked()
        return True

    def over():
        held.append(appproposals._lock.locked())
        return False

    old = SimpleNamespace(agent=FILE, launch=object(), turn=1, live=lambda: old_is_live and live())
    current = SimpleNamespace(agent=FILE, launch=object(), turn=1, live=live)
    running = collab.Running(current, lambda: True)
    ended = collab.Running(old, over)
    assert appproposals._take(current, running) is True
    assert appproposals._take(old, ended) is False
    appproposals._down(current, True)
    assert appproposals._take(old, ended) is False
    assert appproposals._take(current, running) is False
    assert held == ([True, True] if old_is_live else [])


def test_a_no_is_the_turns_last_and_three_are_the_most(talk):
    d = talk
    with Talking(d) as t:
        t.answer(t.card({"answers": 5}), "deny")
        t.done()
        ok, text = t({"answers": 6})
        assert ok is False and "asked enough" in text
        ENDS["another one now"](t)          # the person speaks again
        for n in (5, 6, 7):
            assert t.answer(t.card({"answers": n}))[0][0]
            assert t.done()[0]
        assert t({"answers": 8})[0] is False
    assert saved(d).values["answers"] == 7


def test_a_card_withdrawn_costs_the_next_turn_nothing(talk):
    with Talking(talk) as t:
        t.card({"answers": 5})
        ENDS["another one now"](t)
        assert t.done()[0] is False
        for n in (5, 6, 7):
            assert t.answer(t.card({"answers": n}))[0][0] and t.done()[0]


def test_nothing_gets_in_between_a_no_and_the_end_of_the_turns_cards(talk, monkeypatch):
    """Freed and used up in one step. Mutation: two steps in _down."""
    with Talking(talk) as t:
        card = t.card({"answers": 5})

        class Seen(set):
            def discard(self, who):
                super().discard(who)
                seen.append(appproposals._lock.locked())
        seen = []
        monkeypatch.setattr(appproposals, "_up", Seen(appproposals._up))
        t.answer(card, "deny")
        t.done()
        assert seen == [True] and "asked enough" in t({"answers": 6})[1]
        assert appproposals._turns[FILE][2] == 0


def test_a_second_call_refused_costs_no_card(talk):
    with Talking(talk) as t:
        card = t.card({"answers": 5})
        for _ in range(5):
            assert "last one" in t({"answers": 6})[1]
        assert t.answer(card)[0][0] and t.done()[0]
        for n in (6, 7):
            assert t.answer(t.card({"answers": n}))[0][0] and t.done()[0]


def test_one_card_at_a_time(talk):
    with Talking(talk) as t:
        card = t.card({"answers": 5})
        ok, text = t({"answers": 6})
        assert ok is False and "not answered your last one" in text
        assert len(cards.LOCAL_DESK.pending()) == 1
        assert t.answer(card)[0][0] and t.done()[0]
        assert t.answer(t.card({"answers": 6}))[0][0]


@pytest.mark.parametrize("agent,values", [
    (FILE, {"limit": 9}), (FILE, {"lookIn": ["~", "/srv"]}), (FILE, {"folderMap": True}),
    (NOTES, {"useFiles": True}), (FILE, {"answers": 5, "depth": "inside"})])
def test_letting_it_do_more_takes_the_second_yes(talk, agent, values):
    """Mutation: hand accept() True whatever the verdict; or count only rules."""
    d = talk
    if agent == FILE:
        by_hand(d, FILE, depth="names", folderMap=False)
    else:
        by_hand(d, NOTES, useFiles=False)
    before = file_of(d, agent)
    with Talking(d, agent) as t:
        card = t.card(values)
        assert card["loosens"] is True and card["changes"][-1]["loosens"] is True
        (ok, text), told = t.answer(card, "allow")
        assert ok is False and told is None and "second yes" in text
        assert file_of(d, agent) == before
        t.done()
    with Talking(d, agent) as t:
        card = t.card(values)
        assert t.answer(card, "allow-loosen")[0][0] is True
        assert t.done()[0]
    assert file_of(d, agent) != before


def test_accept_itself_wants_the_second_yes(talk):
    got = appsettings.propose(FILE, w2.fp(talk.world, FILE), {"limit": 9})
    for loosen in (False, None, 1, "yes"):
        assert appsettings.accept(FILE, got, loosen)["code"] == "loosens"
    assert appsettings.accept(FILE, got, True)["ok"]
    # A switch is no rule, so nothing after this check would ask again.
    by_hand(talk, NOTES, useFiles=False)
    got = appsettings.propose(NOTES, w2.fp(talk.world, NOTES), {"useFiles": True})
    before = file_of(talk, NOTES)
    assert appsettings.accept(NOTES, got, False)["code"] == "loosens"
    assert file_of(talk, NOTES) == before


# --- things that moved -----------------------------------------------------------------------------------

MOVES = {
    "another setting, by hand": lambda d: by_hand(d, limit=4),
    "the same setting, by hand": lambda d: by_hand(d, answers=5),
    "there and back": lambda d: (by_hand(d, answers=9), by_hand(d, answers=3)),
    "its files": lambda d: (w2.put(d.world, FILE, short="Other"), w2.approve(d.world, FILE)),
    "its files, not approved": lambda d: w2.put(d.world, FILE, short="Other"),
    "its level": lambda d: w2.approve(d.world, FILE, level="ask"),
    "its program": lambda d: w2.approve(d.world, FILE, program="agy"),
    "approved again as it is": lambda d: w2.approve(d.world, FILE, at="2026-12-27T11:00:00Z"),
    "its approval": lambda d: w2.write(d.world, appAgentApprovals=[]),
    "its choices broken": lambda d: (d.world.saved / FILE / "choices.json").write_text("{"),
    "its choices gone": lambda d: (d.world.saved / FILE / "choices.json").unlink(),
    "the settings unreadable": lambda d: d.world.shell.write_text("{"),
}


@pytest.mark.parametrize("what", MOVES)
def test_a_yes_to_an_old_card_writes_nothing(talk, what):
    d = talk
    with Talking(d) as t:
        card = t.card({"answers": 5})
        MOVES[what](d)
        path = d.world.saved / FILE / "choices.json"
        before = path.read_bytes() if path.exists() else None
        (ok, text), told = t.answer(card)
        assert ok is False and told is None and text
        assert (path.read_bytes() if path.exists() else None) == before
        ok, text = t.done()
        assert ok is False and "nothing was changed" in text


def test_an_old_sealed_copy_put_back_is_not_what_was_shown(talk):
    """The same rev, another file: the seal is part of what is bound. Mutation:
    drop `mark` from `bound`."""
    d = talk
    at = d.world.saved / FILE / "choices.json"
    old = at.read_bytes()
    by_hand(d, limit=4)
    theirs = at.read_bytes()
    at.write_bytes(old)
    by_hand(d, limit=6)
    assert json.loads(theirs)["rev"] == saved(d).rev
    got = appsettings.propose(FILE, w2.fp(d.world, FILE), {"answers": 5})
    at.write_bytes(theirs)
    assert appsettings.accept(FILE, got, True)["code"] == "stale"


def test_a_watch_that_changed_or_went(talk, tmp_path):
    d = talk
    (tmp_path / "x").write_text("x")
    item, _ = appsettings.add_item(WATCHER, "file", {"path": str(tmp_path / "x")}, "=person")
    fp = w2.fp(d.world, WATCHER)
    got = appsettings.propose(WATCHER, fp, {"stuckAfter": 20}, item["id"])
    assert got["ok"]
    assert appsettings.change(WATCHER, {"op": "set", "fingerprint": fp, "item": item["id"],
                                        "rev": item["rev"], "values": {"phone": False}}, "page")["ok"]
    assert appsettings.accept(WATCHER, got, False)["code"] == "stale"
    got = appsettings.propose(WATCHER, fp, {"stuckAfter": 20}, item["id"])
    assert appsettings.stop_item(WATCHER, item["id"]) == ""
    assert appsettings.accept(WATCHER, got, False)["code"] == "no-item"
    assert appsettings.propose(WATCHER, fp, {"stuckAfter": 20}, item["id"])["code"] == "no-item"


def test_a_proposal_is_good_once_and_for_one_agent(talk):
    d = talk
    got = appsettings.propose(FILE, w2.fp(d.world, FILE), {"answers": 5})
    other = {**got, "request": {**got["request"], "fingerprint": w2.fp(d.world, NOTES)}}
    before = file_of(d, NOTES)
    for used in (got, other):
        assert appsettings.accept(NOTES, used, True)["ok"] is False
    assert file_of(d, NOTES) == before
    assert appsettings.accept(FILE, got, False)["ok"] is True
    assert appsettings.accept(FILE, got, False)["ok"] is False


@pytest.mark.parametrize("change", [
    {"values": {"answers": 9}}, {"values": {"answers": 5, "limit": 1}}, {"rev": 0},
    {"confirm": "c" * 32}])
def test_a_request_that_is_not_the_one_shown(talk, change):
    """Mutation: drop the `bound` comparison from accept()."""
    d = talk
    got = appsettings.propose(FILE, w2.fp(d.world, FILE), {"answers": 5})
    before = file_of(d)
    assert appsettings.accept(FILE, {**got, "request": {**got["request"], **change}},
                              True)["ok"] is False or change == {"rev": 0}
    if change != {"rev": 0}:
        assert file_of(d) == before
    for bound in ("", "0" * 32, None):
        assert appsettings.accept(FILE, {**got, "bound": bound}, True)["ok"] is False


@pytest.mark.parametrize("state", ["missing", "broken", "old", "busy"])
def test_nothing_is_proposed_on_choices_that_are_not_good(talk, monkeypatch, state):
    d = talk
    fp = w2.fp(d.world, FILE)
    at = d.world.saved / FILE / "choices.json"
    if state == "busy":
        monkeypatch.setattr(appsettings, "LOCK_WAIT_S", 0.2)
        ready, go = threading.Event(), threading.Event()

        def hold():
            with appsettings._locked():
                ready.set()
                go.wait(10)
        held = threading.Thread(target=hold)
        held.start()
        ready.wait(5)
        t0 = time.monotonic()
        got = appsettings.propose(FILE, fp, {"answers": 5})
        took = time.monotonic() - t0
        go.set()
        held.join()
        assert got["code"] == "busy" and took < 3
        return
    if state == "missing":
        at.unlink()
    elif state == "broken":
        at.write_text("{")
    else:
        w2.put(d.world, FILE, page=lambda s: s["sections"][0].__setitem__("title", "Other"))
        w2.approve(d.world, FILE)
        fp = w2.fp(d.world, FILE)
    got = appsettings.propose(FILE, fp, {"answers": 5})
    assert got["ok"] is False and "request" not in got


def test_a_write_that_fails_is_not_a_yes(talk, monkeypatch):
    d = talk
    with Talking(d) as t:
        card = t.card({"answers": 5})
        monkeypatch.setattr(appsettings, "_commit", lambda *a: 1 / 0)
        (ok, _), told = t.answer(card)
        assert ok is False and told is None and t.done()[0] is False
    for bad in (lambda loosen: None, lambda loosen: {}, lambda loosen: 1 / 0,
                lambda loosen: {"ok": "yes", "why": "x"}):
        desk = cards.Desk(summon=lambda c: None)
        out = []
        th = threading.Thread(target=lambda: out.append(desk.post(
            {"tool": "x"}, 5, change=cards.Change({"changes": []}, bad))), daemon=True)
        th.start()
        up = desk.show(cardhelp.wait_card(desk)["id"], True)
        assert desk.answer(up["id"], "allow", up["nonce"], up["digest"], True)[0] is False
        th.join(5)
        assert out[0]["allow"] is False


def test_a_yes_taken_in_time_is_written_even_as_the_card_runs_out(talk):
    """The asker waits for what came of it, and nothing else answers it."""
    desk = cards.Desk(summon=lambda c: None)
    out, writing, go = [], threading.Event(), threading.Event()

    def apply(loosen):
        writing.set()
        go.wait(5)
        return {"ok": True, "said": "Changed 1 setting.", "undo": None}
    th = threading.Thread(target=lambda: out.append(desk.post(
        {"tool": "x"}, 0.5, change=cards.Change({"changes": []}, apply))), daemon=True)
    th.start()
    up = desk.show(cardhelp.wait_card(desk)["id"], True)
    yes = threading.Thread(target=lambda: desk.answer(up["id"], "allow", up["nonce"],
                                                      up["digest"], True), daemon=True)
    yes.start()
    assert writing.wait(5)
    time.sleep(0.7)
    assert not out and desk.answer(up["id"], "deny")[0] is False
    go.set()
    th.join(5)
    assert out[0]["allow"] is True and out[0]["saved"]["said"] == "Changed 1 setting."


# --- over the real socket --------------------------------------------------------------------------------

@pytest.fixture
def runtime_dir(short_tmp):
    (short_tmp / "omarchy-shell").mkdir(exist_ok=True)
    return short_tmp


def test_the_page_answers_and_is_given_undo(talk, runtime_dir, decoy, monkeypatch):  # noqa: F811
    d = talk
    with cardhelp.live_desk(runtime_dir, _verifier(runtime_dir, decoy)) as desk:
        monkeypatch.setattr(cards, "LOCAL_DESK", desk)
        with Talking(d) as t:
            card = t.card({"answers": 5})
            # Anyone else: that a card is up, and for whom.
            r = cardhelp.cli(runtime_dir, "pending", card["id"])
            other = json.loads(r.stdout)
            assert {k: other[k] for k in FIX["unverified"]} == {
                "id": card["id"], "kind": "change", "who": FILE, "label": "File agent"}
            assert set(other) == set(FIX["unverified"]) | {"verified", "why"}
            assert other["verified"] is False and SAID not in r.stdout
            assert cardhelp.cli(runtime_dir, "pending").stdout.count("answers") == 0
            got = _fake_shell(runtime_dir, {"id": card["id"], "verdict": "allow"})
            assert got["shown"]["changes"] == card["changes"]
            said = json.loads(got["permit"]["out"])
            assert got["permit"]["rc"] == 0 and said["ok"] is True
            assert said["said"] == "Changed 1 setting." and said["undo"]["values"] == {"answers": 3}
            assert t.done()[0]
        # And one that did not go through offers nothing to undo.
        with Talking(d) as t:
            card = t.card({"answers": 6})
            by_hand(d, limit=4)
            got = _fake_shell(runtime_dir, {"id": card["id"], "verdict": "allow"})
            said = json.loads(got["permit"]["out"])
            assert said["ok"] is False and "undo" not in said and "Ask it again" in said["text"]
    assert saved(d).values["answers"] == 5


def test_an_agent_cannot_put_up_or_answer_a_change_card(talk, runtime_dir, monkeypatch):
    """A card over the socket is an ordinary one whatever it says it is, and a
    yes from an agent's own child is refused."""
    import os
    root = runtime_dir / "agentvoice" / "cards"
    verifier = cards.Verifier(daemon_pid=os.getppid())
    with cardhelp.live_desk(runtime_dir, verifier) as desk:
        conn = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        conn.connect(str(cards.socket_path(root)))
        conn.sendall(json.dumps({"op": "ask", "timeout": 5, "card": {
            "tool": "Read", "who": FILE, "kind": "change", "said": "yes", "item": "w12345678",
            "changes": FIX["card"]["changes"]}}).encode() + b"\n")
        up = cardhelp.wait_card(desk)
        assert up and not set(up) & {"kind", "said", "changes", "item", "itemLabel"}
        desk.answer(up["id"], "deny")
        conn.close()
    before = file_of(talk)
    with cardhelp.live_desk(runtime_dir, _verifier(runtime_dir, os.getpid())) as desk:
        monkeypatch.setattr(cards, "LOCAL_DESK", desk)
        with Talking(talk) as t:
            card = t.card({"answers": 5})
            got = _fake_shell(runtime_dir, {"id": card["id"], "verdict": "allow",
                                            "nonce": card["nonce"], "digest": card["digest"]})
            assert got["permit"]["rc"] == 1 and t.done()[0] is False
    assert file_of(talk) == before


@pytest.mark.parametrize("case", ["page", "agent's child", "locked", "nobody", "breaks", "too big"])
def test_what_the_page_confirms_is_taken_as_a_change_is(runtime_dir, decoy, case):  # noqa: F811
    """`agentvoice app confirm`: the caller, the lock and the size, then the
    answer as it is. Mutation: drop `verified` or the lock from Desk.confirm."""
    import os
    heard, answer = [], {"ok": True, "value": [1], "why": ""}
    line = b'{"op": "undo"}' + b" " * (cards.CHANGE_MAX if case == "too big" else 0)
    (runtime_dir / "line").write_bytes(line + b"\n")
    who = os.getpid() if case == "agent's child" else decoy
    with cardhelp.live_desk(runtime_dir, _verifier(runtime_dir, who),
                            is_locked=lambda: case == "locked") as desk:
        if case != "nobody":
            desk.on_confirm = lambda text: heard.append(text) or (
                1 / 0 if case == "breaks" else answer)
        got = _fake_shell(runtime_dir, {"change": {
            "id": "-", "line_file": str(runtime_dir / "line"),
            "argv": [sys.executable, "-I", "-B", cards.__file__, "confirm"]}})
    out = json.loads(got["out"])
    want = {"page": True, "agent's child": "not-page", "locked": "locked", "nobody": "off",
            "breaks": "failed", "too big": "too-big"}[case]
    assert (out == answer and got["rc"] == 0) if want is True else \
        out["code"] == want and got["rc"] == 1
    assert heard == (['{"op": "undo"}'] if case in ("page", "breaks") else [])


def test_the_daemons_desk_hands_it_to_hold(monkeypatch, tmp_path):
    import types
    seen = []
    monkeypatch.setitem(sys.modules, "hold", types.SimpleNamespace(
        request=lambda raw, actor: seen.append((raw, actor)) or {"ok": True}))
    assert cards._confirmed("{}") == {"ok": True} and seen == [(b"{}", "page")]


def test_with_the_daemon_off_only_what_takes_away_is_kept(monkeypatch, runtime_dir, capsys):
    """`cards.py confirm` answers "off" as ever, and hands hold the bytes; a
    change to settings does not. Nothing hold does changes the answer."""
    import types
    seen = []
    monkeypatch.setattr(cards, "SOCKET_DIR", runtime_dir / "nowhere")
    monkeypatch.setattr(cards, "_request_line", lambda *a: b'{"op": "about-to"}')
    for hold in (types.SimpleNamespace(narrowed=seen.append),
                 types.SimpleNamespace(narrowed=lambda b: 1 / 0), None):
        monkeypatch.setitem(sys.modules, "hold", hold)
        assert cards.main(["confirm"]) == 1
        assert json.loads(capsys.readouterr().out)["code"] == "off"
    assert seen == [b'{"op": "about-to"}']
    monkeypatch.setitem(sys.modules, "hold", types.SimpleNamespace(narrowed=seen.append))
    assert cards.main(["change", FILE]) == 1 and len(seen) == 1


def test_accept_has_one_caller():
    """Only the answer to a card reaches it: no command, no tool, no socket."""
    daemon = Path(__file__).resolve().parent.parent / "daemon"
    found = [p.name for p in sorted(daemon.rglob("*.py"))
             if "appsettings.accept(" in p.read_text() or "import accept" in p.read_text()]
    assert found == ["appproposals.py"]
    assert "accept" not in (daemon.parent / "bin" / "agentvoice").read_text()


def test_an_unknown_key_is_answered_with_the_ones_there_are(talk, tmp_path):
    """The agent is told its settings by their labels only, and those of a watch
    not at all: without this it could never propose one."""
    now = appsettings.read(FILE, w2.agent_now(talk.world, FILE).page,
                           w2.agent_now(talk.world, FILE).parts.get("settings", ""))
    finger = w2.fp(talk.world, FILE)
    why = appsettings.propose(FILE, finger, {"most": 5})["why"]
    assert all(f"{k} = " in why for k in now.values) and "1 to" in why and '"names"' in why
    assert "watch_list" not in why
    finger = w2.fp(talk.world, WATCHER)
    why = appsettings.propose(WATCHER, finger, {"quietHours": True})["why"]
    assert "watch_list" in why and "quietOn" not in why
    item = appsettings.add_item(WATCHER, "file", {"path": str(tmp_path / "a")}, "=person")[0]["id"]
    why = appsettings.propose(WATCHER, finger, {"quietHours": True}, item)["why"]
    assert all(f"{k} = " in why for k, (part, _) in appsettings.WATCH_KEYS.items() if part != "button")
    assert '"that"' in why and "leave item out" not in why
    assert appsettings.propose(WATCHER, finger, {"quietOn": True}, item)["ok"]


# --- what is proposed is text to the hook, so the daemon alone holds it -------------------------------

@pytest.mark.parametrize("agent,values", [
    (FILE, {"nothing": 1}), (FILE, {"answers": 5, "nothing": "x"}), (FILE, {"file_path": "/etc/passwd"}),
    (FILE, {"answers": "5"}), (FILE, {"answers": True}), (FILE, {"answers": 5.5}), (FILE, {"answers": None}),
    (FILE, {"answers": 0}), (FILE, {"answers": 10 ** 9}), (FILE, {"folderMap": "yes"}), (FILE, {"folderMap": 1}),
    (FILE, {"depth": "everything"}), (FILE, {"depth": ["names"]}), (FILE, {"depth": {"id": "names"}}),
    (FILE, {"neverTouch": "~/a"}), (FILE, {"neverTouch": [7]}), (FILE, {"neverTouch": ["a"]}),
    (FILE, {"neverTouch": ["~/a/../b"]}), (FILE, {"neverTouch": ["~/" + "x" * 5000]}),
    (FILE, {"neverTouch": [f"~/{i}" for i in range(5000)]}), (FILE, {"neverTouch": ["~/a\u202eb"]}),
    ("visualizer", {"saveTo": "~/Documents"}), ("visualizer", {"saveTo": "/etc"}), ("visualizer", {"saveTo": ["~/Pictures"]}),
    (FILE, {}), (FILE, [["answers", 5]]), (FILE, "answers"), (FILE, None)], ids=lambda v: str(v)[:40])
def test_what_does_not_fit_is_refused_before_there_is_a_card(talk, agent, values):
    if agent == "visualizer":
        got = appsettings_only(talk, agent, values)
        assert not got["ok"]
        return
    before = file_of(talk, agent)
    with Talking(talk, agent) as t:
        ok, _ = t(values)
    assert ok is False and cards.LOCAL_DESK.summoned == [] and file_of(talk, agent) == before


def appsettings_only(d, agent, values):
    if agent not in d.crew:
        w2.ready(d.world, agent)
    return appsettings.propose(agent, w2.fp(d.world, agent), values)


def places(d, base):
    """One of each under `base`: there, a link to a private place, a link to nothing, missing."""
    top = d.world.home / base
    top.mkdir(parents=True, exist_ok=True)
    (d.world.home / ".ssh").mkdir(exist_ok=True)
    (top / "there").mkdir()
    (top / "link").symlink_to(d.world.home / ".ssh")
    (top / "broken").symlink_to(d.world.home / "gone")
    return [f"~/{base}/{n}" for n in ("there", "link", "broken", "missing")]


@pytest.mark.parametrize("verdict", ["deny", "allow"])
def test_the_agent_learns_nothing_of_a_place_it_proposes(talk, verdict):
    """There, private, a link or missing: a card each time, and the same words back."""
    some = [*places(talk, "Documents/some"), "~/.ssh", "~/.ssh/id_rsa", "/etc/shadow", "/nowhere"]
    said, flags = set(), []
    for one in some:
        with Talking(talk) as t:
            card = t.card({"neverTouch": [one]})
            flags.append("missing" in card["changes"][0])
            t.answer(card, verdict)
            said.add(t.done())
        by_hand(talk, neverTouch=[])
    assert len(said) == 1, said
    assert True in flags and False in flags, "the card is where the person sees it"


def test_nor_where_a_link_in_its_own_folder_leads(talk):
    """The one place it may write: a link out of it brings up a card as any folder does,
    and the person's yes changes nothing."""
    agent = "visualizer"
    w2.ready(talk.world, agent)
    area = appsettings._edit_paths(w2.agent_now(talk.world, agent).manifest)[0][2:-3]
    finger = w2.fp(talk.world, agent)
    before = file_of(talk, agent)
    got = {one: appsettings.propose(agent, finger, {"saveTo": one}) for one in places(talk, area)}
    assert all(g["ok"] for g in got.values()), got
    ends = {one.rsplit("/", 1)[1]: appsettings.accept(agent, g, True)["ok"] for one, g in got.items()
            if one.endswith(("/link", "/broken"))}
    assert ends == {"link": False, "broken": False} and file_of(talk, agent) == before


def test_nor_where_its_own_folder_leads(talk):
    """~/Pictures a link: a guess at the far side reads like any place outside."""
    agent = "visualizer"
    w2.ready(talk.world, agent)
    (talk.world.home / "Pictures").rmdir()
    (talk.world.home / "Hidden/target").mkdir(parents=True)
    (talk.world.home / "Pictures").symlink_to(talk.world.home / "Hidden/target")
    finger = w2.fp(talk.world, agent)
    got = [appsettings.propose(agent, finger, {"saveTo": f"~/Hidden/{one}/agent-visuals/x"}) for one in ("target", "other")]
    assert got[0] == got[1] and not got[0]["ok"]


def test_a_yes_that_could_not_be_kept_says_no_place_to_the_agent(talk, monkeypatch):
    monkeypatch.setattr(appsettings, "accept", lambda *a: appsettings.no("bad-value", "~/secret leads to /etc"))
    with Talking(talk) as t:
        card = t.card({"answers": 5})
        (ok, text), _ = t.answer(card)
        assert ok is False and "~/secret" in text, "the person is told"
        assert "secret" not in t.done()[1]


def test_m6_m8_opening_files_and_what_a_phone_says_are_asked_twice(talk, tmp_path):
    w2.ready(talk.world, "visualizer")
    key = next(p["key"] for p in appsettings.settable(w2.agent_now(talk.world, "visualizer").page)
               .values() if p.get("does") == "files.open")
    by_hand(talk, "visualizer", **{key: False})
    got = appsettings.propose("visualizer", w2.fp(talk.world, "visualizer"), {key: True})
    assert got["loosens"], got
    assert appsettings.accept("visualizer", got, False)["code"] == "loosens"
    (one,) = _watched(tmp_path, "x")
    got = appsettings.propose(WATCHER, w2.fp(talk.world, WATCHER), {"phoneText": "what"}, one["id"])
    assert got["loosens"], got
    assert appsettings.accept(WATCHER, got, False)["code"] == "loosens"


def test_m7_a_folder_swapped_for_a_link_is_marked_and_never_written_along(talk, monkeypatch):
    docs = talk.world.home / "Documents"
    (docs / "secret").mkdir(exist_ok=True)
    (docs / "alias").symlink_to(docs / "secret")
    fp = w2.fp(talk.world, FILE)
    by_hand(talk, neverTouch=["~/Documents/secret"])
    got = appsettings.propose(FILE, fp, {"neverTouch": ["~/Documents/alias"], "limit": 6})
    assert {r["key"]: r["loosens"] for r in got["rows"]}["neverTouch"], got["rows"]
    # A yes for the rows that say so is never passed on to one that doesn't.
    monkeypatch.setattr(hold, "_looser", lambda *a: a[0] == "files.limit")
    monkeypatch.setattr(appsettings, "looser", lambda *a: True)
    got = appsettings.propose(FILE, fp, {"neverTouch": ["~/Documents/alias"], "limit": 6})
    assert appsettings.accept(FILE, got, True)["code"] == "stale"
    assert saved(talk).values["neverTouch"] == ["~/Documents/secret"]


def test_two_settings_of_one_name_are_told_apart_by_their_section(talk):
    def two(s):
        for section, key in ((0, "startTime"), (1, "finishTime")):
            s["sections"][section]["parts"].append(
                {"part": "switch", "key": key, "label": "Show time", "default": False})
    w2.ready(talk.world, FILE, page=two)
    fp = w2.fp(talk.world, FILE)
    said = [appsettings.propose(FILE, fp, {k: True})["rows"][0]["label"]
            for k in ("startTime", "finishTime")]
    assert said[0] != said[1] and all(x.endswith("Show time") for x in said), said


def test_saved_but_not_recorded_is_never_said_to_have_changed_nothing(talk, monkeypatch):
    got = appsettings.propose(FILE, w2.fp(talk.world, FILE), {"limit": 3})
    monkeypatch.setattr(hold, "saved", lambda *a: "the disk is full")
    done = appsettings.accept(FILE, got, False)
    assert done["ok"] and done["said"].startswith("It was saved, but the disk is full"), done
    assert saved(talk).values["limit"] == 3
