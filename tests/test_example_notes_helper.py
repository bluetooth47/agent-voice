"""Notes helper as it is offered (docs/app-agents/examples/notes-helper), made with
the make-app-agent skill and the person's words (2026-12-29). What is held here is
what the person decided, and that its rules refuse: on made-up notes, in the run's
scratch folders."""
from __future__ import annotations

import json
import os
import re
import shutil

import pytest

import agentfs
import app2help as h
import apprules
import appsettings
import apptools
import crew_mcp
import notes
import permission_hook as hook
import runtime
from crew import Persona
from test_app_asks import TARGET, Asking, ask, link  # noqa: F401
from test_app_rules_held import run_as
from test_collab import SlowAgent, agents, crew  # noqa: F401

ID = "notes-helper"
FOLDER = h.ROOT / "docs" / "app-agents" / "examples" / ID
MANIFEST = json.loads((FOLDER / "manifest.json").read_text())
PAGE = json.loads((FOLDER / "settings.json").read_text())
SAYS = " ".join((FOLDER / "instructions.md").read_text().split())
DESIGN = json.loads((h.GOOD / ID / "settings.json").read_text())
PARTS = {p["key"]: p for s in PAGE["sections"] for p in s["parts"]}
WRITE, APPEND = hook.CREW_PREFIX + "notes_write", hook.CREW_PREFIX + "notes_append"


def wipe():
    for d in (agentfs.paths.COMMUNAL_DIR, agentfs.paths.AGENTS_DIR):
        shutil.rmtree(d, ignore_errors=True)


@pytest.fixture
def world(tmp_path, monkeypatch):
    """This folder approved; two made-up notes, of which `list` is ticked."""
    w = h.make(tmp_path, monkeypatch)
    h.hold_everything(monkeypatch)
    monkeypatch.setattr(runtime, "kernel_refusal", lambda: "")
    monkeypatch.setattr(hook, "granted", lambda s: False)
    wipe()
    notes.write("communal", "list", "one", reader=notes.PERSON)
    notes.write("communal", "other", "two", reader=notes.PERSON)
    shutil.copytree(FOLDER, w.root / ID)
    assert h.ask(w, ID, "start")["ok"]
    h.approve(w, ID)
    tick(w, "list")
    monkeypatch.chdir(w.home)
    yield w
    wipe()


def tick(w, *names, **more):
    import appreport
    ids = [i["id"] for i in appreport.notes_now() if i["label"] in names]
    assert len(ids) == len(names)
    got = h.ask(w, ID, "set", confirm=True, rev=h.choices(w, ID).rev,
                values={"mayChange": ids, **more})
    assert got["ok"], got


def add(name, how=notes.append, caller="=person", **more):
    old = {n["name"] for n in notes.list_notes("communal", reader=notes.PERSON)["notes"]}
    if how is notes.write and name in old:
        more["base"] = notes.read_note("communal", name, reader=notes.PERSON)["rev"]
    return how("communal", name, "more", reader=ID, author=ID, allowed=lambda: True,
               caller=caller, **more)


def text(name):
    return notes.read_note("communal", name, reader=notes.PERSON)["text"]


def readers(name):
    return notes.read_note("communal", name, reader=notes.PERSON)["readers"]


@pytest.fixture
def cards(monkeypatch):
    """What a card was put up for; nobody says yes."""
    seen = []

    def card(tool, tool_input, note="", session="", announce=False):
        seen.append((tool, tool_input["name"]))
        return "deny", "you said no"
    monkeypatch.setattr(hook, "_ask", card)
    return seen


def decide(tool, name, **more):
    return hook.decide(tool, {"scope": "communal", "name": name, "text": "x", **more}, "s")


# --- what the person decided ----------------------------------------------------------

def test_the_check_has_no_problem_with_it(world):
    got = runtime._check_manifest(str(world.root / ID), runtime.Config())
    assert got["ok"] and {s["key"]: s["how"] for s in got["settings"]} == {
        "mayChange": "rule", "tidy": "told", "newNotes": "does", "useFiles": "does"}, got
    assert all("installed already" in x or "file-agent" in x for x in got["warnings"]), got


def test_it_asks_before_a_change_and_asks_only_file_agent():
    assert MANIFEST["level"] == "ask" and MANIFEST["tools"] == [] and MANIFEST["notes"] == "write"
    assert MANIFEST["asks"] == ["file-agent"] and [c["tool"] for c in MANIFEST["changes"]] == ["notes"]
    assert "skills" not in MANIFEST and "watches" not in MANIFEST
    assert PARTS["tidy"]["default"] == "ask" and "rule" not in PARTS["tidy"]
    assert PARTS["newNotes"]["default"] == "communal" and PARTS["mayChange"]["default"] == []


def test_its_page_is_the_approved_one():
    design = {p["key"]: p for s in DESIGN["sections"] for p in s["parts"]}
    assert [s["title"] for s in PAGE["sections"]] == [s["title"] for s in DESIGN["sections"]]
    assert set(PARTS) == set(design)
    for key, p in PARTS.items():
        same = ("part", "label", "rule", "does", "default", "from", "options")
        assert {k: p.get(k) for k in same} == {k: design[key].get(k) for k in same}, key


def test_its_instructions_name_only_what_it_has(world):
    named = set(re.findall(r"`([a-z]+_[a-z]+)`", SAYS))
    spec = runtime.Config().agent_by_id(ID)
    given = set(apptools.due(spec, "=person"))
    assert given == {"ask_app", "settings_propose"}
    assert named == given | {"notes_list", "notes_read", "notes_write", "notes_append"}
    quoted = set(re.findall(r'"([A-Z][^"]+)"', SAYS)) - {"Settings the person chose"}
    labels = {p["label"] for p in PARTS.values()}
    options = {o["label"] for o in PARTS["tidy"]["options"]}
    assert quoted <= labels | options, quoted - labels - options
    assert '`to` "file-agent"' in SAYS


# --- a note that is not ticked ----------------------------------------------------------

@pytest.mark.parametrize("how", [notes.write, notes.append])
def test_a_note_not_ticked_is_not_changed(world, how):
    assert add("list", how)["rev"] == 2
    with pytest.raises(notes.NotesError, match="not ticked"):
        add("other", how)
    assert text("other") == "two"


@pytest.mark.parametrize("tool", [WRITE, APPEND])
def test_and_no_card_is_put_up_for_it(world, monkeypatch, cards, tool):
    run_as(world, monkeypatch, ID)
    got = decide(tool, "other")
    assert got[0] == "deny" and "not ticked" in got[1] and not cards, got


# --- a change without a card ------------------------------------------------------------

@pytest.mark.parametrize("caller", ["=person", "theo"])
@pytest.mark.parametrize("tool", [WRITE, APPEND])
@pytest.mark.parametrize("name", ["list", "brand-new"])
def test_every_change_is_a_card(world, monkeypatch, cards, caller, tool, name):
    """Theo is at Trusted: the lower of the two levels counts."""
    run_as(world, monkeypatch, ID, caller)
    got = decide(tool, name)
    assert got[0] == "deny" and cards == [(tool, name)], (got, cards)


def test_with_nobody_to_answer_the_card_it_is_refused(world, monkeypatch):
    run_as(world, monkeypatch, ID)
    assert decide(APPEND, "list")[0] == "deny"


def test_allow_all_in_this_chat_takes_the_card_and_not_the_tick_list(world, monkeypatch, cards):
    """The person's own button, which the page's help names."""
    run_as(world, monkeypatch, ID)
    monkeypatch.setattr(hook, "granted", lambda s: True)
    assert decide(APPEND, "list")[0] == "allow" and decide(APPEND, "other")[0] == "deny"
    assert not cards
    assert "unless you allowed all in this chat" in PARTS["tidy"]["help"]


# --- the choices file ---------------------------------------------------------------------

def damage(w, how):
    f = w.saved / ID / "choices.json"
    if how == "missing":
        f.unlink()
    elif how == "broken":
        f.write_text("{")
    else:
        if os.geteuid() == 0:
            pytest.skip("root reads anything")
        f.chmod(0)


@pytest.mark.parametrize("how", ["missing", "broken", "unreadable"])
def test_without_its_choices_it_changes_nothing(world, monkeypatch, cards, how):
    damage(world, how)
    run_as(world, monkeypatch, ID)
    for name in ("list", "brand-new"):
        with pytest.raises(notes.NotesError, match="choices"):
            add(name)
        got = decide(APPEND, name)
        assert got[0] == "deny" and "choices" in got[1], got
    assert not cards and text("list") == "one"
    assert "brand-new" not in {n["name"] for n in notes.list_notes("communal", reader=notes.PERSON)["notes"]}


# --- who reads a new note ------------------------------------------------------------------

@pytest.mark.parametrize("how", [notes.write, notes.append])
def test_a_new_note_is_read_by_the_person_and_it_alone(world, how):
    assert add("fresh", how)["created"]
    assert readers("fresh") == [ID] and not notes.may_read("communal", "fresh", "theo")
    with pytest.raises(notes.NotesError, match="not ticked"):
        add("fresh", how)


def test_or_by_one_more_the_person_chose(world):
    agentfs.paths.private_dir(agentfs.paths.AGENTS_DIR)
    (agentfs.paths.AGENTS_DIR / "theo").mkdir()           # a folder is what a reader is
    tick(world, "list", newNotes="theo")
    add("fresh")
    assert readers("fresh") == sorted([ID, "theo"])


def test_it_cannot_widen_that_itself(world, monkeypatch):
    with pytest.raises(notes.NotesError, match="only the person"):
        add("fresh", notes.write, readers=["theo"])
    with pytest.raises(notes.NotesError):
        add("fresh", notes.write, readers="all")
    run_as(world, monkeypatch, ID)
    with pytest.raises(crew_mcp.ToolError):
        crew_mcp.call("notes_write", {"scope": "communal", "name": "fresh", "text": "x",
                                      "readers": "all"})
    add("fresh")
    with pytest.raises(notes.NotesError):
        notes.set_readers("communal", "fresh", "add", ["theo"], actor=ID, confirmed=True)
    assert readers("fresh") == [ID]
    got = hook.decide("Bash", {"command": "agentvoice notes readers communal fresh all"}, "s")
    assert got[0] == "deny"


def drop_the_rule(page):
    page["sections"] = [s for s in page["sections"] if s["title"] != "Which notes"]


def test_a_new_notes_menu_with_no_tick_list_is_refused(world):
    """It would do nothing, and everyone would read what it makes."""
    h.put(world, ID, page=drop_the_rule)
    got = runtime._check_manifest(str(world.root / ID), runtime.Config())
    assert not got["ok"] and any("notes.write" in x and "everyone" in x for x in got["problems"]), got
    loaded = h.agent_now(world, ID)
    assert not loaded.ok and runtime.Config().agent_by_id(ID) is None
    with pytest.raises(notes.NotesError):
        add("fresh")


@pytest.mark.parametrize("how", [notes.write, notes.append])
@pytest.mark.parametrize("why", ["no rule applies", "its page can't be read"])
def test_a_readers_choice_that_cannot_be_applied_makes_no_note(world, monkeypatch, how, why):
    if why == "no rule applies":
        monkeypatch.setattr(apprules, "ticked", lambda sets: None)
    else:
        # It can't be read by the time the note is made: the gate before it has passed.
        monkeypatch.setattr(notes, "_reader_refusal", lambda *a: "")
        monkeypatch.setattr(runtime.Config, "agent_by_id", lambda self, aid: None)
    with pytest.raises(notes.NotesError, match="who"):
        add("fresh", how)
    assert "fresh" not in {n["name"] for n in notes.list_notes("communal", reader=notes.PERSON)["notes"]}


# --- whom it may ask ------------------------------------------------------------------------

@pytest.fixture
def mine(tmp_path, monkeypatch):
    """The asking tests' world, with this folder as its Notes helper. Set up before `ask`."""
    good = tmp_path / "good"
    shutil.copytree(h.GOOD, good)
    shutil.rmtree(good / ID)
    shutil.copytree(FOLDER, good / ID)
    monkeypatch.setattr(h, "GOOD", good)


@pytest.mark.parametrize("to", ["watcher", "web-agent"])
def test_it_asks_no_agent_but_file_agent(mine, ask, to):
    """Watcher and Web agent are installed, approved and reachable, so only its own
    list stops it."""
    d = ask
    for one in ("watcher", "web-agent"):
        h.ready(d.world, one)
    d.cfg = runtime.Config()
    for one in ("watcher", "web-agent"):
        spec = d.cfg.agent_by_id(one)
        d.crew[one] = Persona(spec["name"], spec)
        d.crew[one].agent = SlowAgent(["Mine."])
    with Asking(d) as a:
        ok, said = a(to=to)
    # Refused for being off its list, at the call or at the link check behind it.
    assert ok is False and d.built == [], said
    assert "you may ask only file-agent" in said or "not approved to ask" in said, said


def test_and_file_agent_answers_it(mine, ask):
    d = ask
    with Asking(d) as a:
        ok, said = a()
    assert ok and len(d.built) == 1, said


def test_with_the_switch_off_it_asks_nobody(mine, ask):
    d = ask
    got = h.ask(d.world, ID, "set", rev=h.choices(d.world, ID).rev, values={"useFiles": False})
    assert got["ok"], got
    with Asking(d) as a:
        ok, said = a()
    assert ok is False and d.built == [], said
