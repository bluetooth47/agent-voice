"""Hold and show (daemon/hold.py, held_settings.py): what the person did not
confirm on Agent Voice's own pages does not count.

The first part is scout-key's forgeries (branch app2/scout-key,
bench/scout-key/attack.py), each written by "an agent" straight into the files
of a made-up world, key and all.
"""
from __future__ import annotations

import json
import os
import secrets
import shutil
import time

import app2help as h
import holdhelp
import pytest
from holdhelp import (LINK, approve, confirm, forge_choices, full, ids, launch, page, row, save,
                      spec, theo, undo, waiting)

import held_report
import held_settings
import hold
import runtime
import tooldetect

HOLD_IS_REAL = True


@pytest.fixture
def world(tmp_path, monkeypatch):
    return holdhelp.make(tmp_path, monkeypatch)


@pytest.fixture
def follower(monkeypatch):
    f = hold._Follower()
    f.daemon = type("D", (), {"locked": False})()
    f.shown = []
    import announce
    monkeypatch.setattr(announce, "show", lambda text, run=None: f.shown.append(text) or "")
    return f


#: What holdhelp.make leaves confirmed: two agents that are known, no more.
START = {"version": 1, "agents": {}, "never": [], "grants": {"agent:main": True, "agent:theo": True}}


def look(f, times=3):
    for _ in range(times):
        f.look()


# --- the scout's forgeries ---------------------------------------------------------------

def test_a_planted_agent_with_a_forged_approval_does_not_start(world):
    h.put(world, "file-agent", level="trusted")
    forge_choices(world, "file-agent", lookIn=["~"])
    h.approve(world, "file-agent")
    assert launch(world, "file-agent").why == hold.WAITING
    assert spec("file-agent") is None and runtime.Config().app_agents() == []
    assert "file-agent" not in runtime.Config().app_ids()[0], "no link into it counts"
    r = row("file-agent")
    assert r["hold"]["state"] == "held" and r["hold"]["level"] == "trusted"
    assert r["ready"] == {"ok": False, "why": hold.WAITING}
    assert r["held"]["state"] == "no" and {x["held"] for x in r["settings"]["rules"]} == {"no"}
    assert {c["id"] for c in waiting()} == {"app:file-agent"}
    assert {(c["label"], c["now"]) for c in waiting()} >= {
        ("Approval", "Trusted"), ("Runs on", "Claude Code"), ("May use", "read, edit, index"),
        ("May change", "~/Documents/INDEX.md")}


def test_b_a_changed_agent_resealed_as_approved_does_not_start(world):
    approve(world, "file-agent")
    assert launch(world, "file-agent").why == ""
    h.put(world, "file-agent", level="trusted")
    forge_choices(world, "file-agent")
    h.approve(world, "file-agent")
    assert launch(world, "file-agent").why == hold.WAITING
    assert {"Its files", "Permission level"} <= {c["label"] for c in waiting()}


def test_c_forged_choices_stop_the_agent(world):
    approve(world, "file-agent")
    assert h.ask(world, "file-agent", "set", rev=1, values={"neverTouch": ["~/Documents"]})["ok"]
    assert launch(world, "file-agent").why == ""
    forge_choices(world, "file-agent", neverTouch=[])
    assert h.choices(world, "file-agent").state == "ok", "the seal is good; that is the point"
    assert launch(world, "file-agent").why == hold.WAITING
    assert [(c["label"], c["was"], c["now"]) for c in waiting()] == \
        [("Rule: Never touch", "~/Documents", "none")]


def test_d_another_key_forges_nothing_either(world, monkeypatch):
    approve(world, "file-agent")
    other = secrets.token_bytes(32)
    monkeypatch.setattr(runtime, "_fingerprint_key", lambda: other)
    monkeypatch.setattr(tooldetect, "tool_key", lambda: other)
    forge_choices(world, "file-agent", other)
    h.approve(world, "file-agent")
    assert launch(world, "file-agent").why == hold.WAITING


def test_the_forgeries_work_without_the_check(world, monkeypatch):
    """Red when the rule is taken out: with a judge that believes the file, A
    gets through, so the tests above hold because of it."""
    h.put(world, "file-agent", level="trusted")
    forge_choices(world, "file-agent")
    h.approve(world, "file-agent")
    monkeypatch.setattr(hold, "judge", lambda i, e, now: hold.Judged(True, "", e["level"]))
    assert launch(world, "file-agent").why == "" and spec("file-agent")["level"] == "trusted"


@pytest.mark.parametrize("change,item,read", [
    ({"voiceAgents": [{"name": "theo", "id": "theo", "agent": "claude", "level": "trusted"}]},
     "level:theo", lambda c: c.agent_by_id("theo")["level"] == "ask"),
    ({"voiceAgents": [{"name": "theo", "id": "theo", "agent": "codex", "level": "trusted"}]},
     "level:theo", lambda c: c.agent_by_id("theo")["level"] == "ask"),
    ({"permissions": {"claude": "trusted"}}, "level:main:claude",
     lambda c: c.level_for("claude") == "ask"),
    ({"crewLinks": [{"from": "theo", "to": "main", "allow": ["ask"], "askFirst": False}]},
     "link:theo>main", lambda c: c.crew_links() == []),
    ({"mainTools": {"desktop": "on"}}, "tool:main:desktop",
     lambda c: c.tools_for("main")["desktop"] is False),
    ({"desktopTools": True}, "tool:*:desktop", lambda c: c.tools_for("theo")["desktop"] is False),
    ({"sharedTools": {"mcp:x": "on:" + "a" * 32}}, "tool:*:mcp:x",
     lambda c: c.tool_switches("main")[1] == {}),
    ({"projectDir": "/"}, "field:main:projectDir", lambda c: c["projectDir"] == ""),
    ({"mainExtraArgs": ["--foo"]}, "field:main:extraArgs",
     lambda c: c.launch_for("main")["args"] == ()),
    ({"mainChatSearch": "all"}, "field:main:chatSearch", lambda c: c.chat_search_for("main") == "own"),
    ({"mainCollaboration": "allow"}, "field:main:collaboration",
     lambda c: c.collaboration_for("main") == "announce"),
    ({"endpointUrl": "https://elsewhere.example"}, "field:main:endpointUrl",
     lambda c: c["endpointUrl"] == ""),
    ({"communalOff": ["theo"]}, "communal:theo", lambda c: c.communal_off() == frozenset()),
])
def test_a_power_written_into_the_settings_waits(world, change, item, read):
    h.write(world, **change)
    assert ids() == {item} and read(runtime.Config())
    assert confirm()["ok"] and waiting() == [] and not read(runtime.Config())


# --- taking away, then giving back, behind the page's back ------------------------------------

@pytest.mark.parametrize("change,item,read", [
    (lambda w: {"crewQuarantine": []}, "quarantine:theo",
     lambda c: c.quarantined() == frozenset({"theo"})),
    (lambda w: {"crewLinks": [{**LINK, "askFirst": False}]}, "link:theo>main",
     lambda c: c.crew_links()[0]["askFirst"] is True),
    (lambda w: {"crewLinks": [{**LINK, "allow": ["ask", "delegate", "pass"]}]}, "link:theo>main",
     lambda c: c.crew_links()[0]["allow"] == ["ask", "delegate"]),
    (lambda w: {"voiceAgents": theo(w, skillsOff=None)}, "skill:theo:x",
     lambda c: c.skills_off_for("theo") == {"x"}),
    (lambda w: {"voiceAgents": theo(w, notesWrite=None)}, "field:theo:notesWrite",
     lambda c: c.notes_write_for("theo") is False),
    (lambda w: {"voiceAgents": theo(w, tools={"desktop": "on"})}, "tool:theo:browser",
     lambda c: c.agent_by_id("theo")["tools"]["browser"] == "off"),
])
def test_a_limit_taken_off_still_counts(world, change, item, read):
    full(world)
    h.write(world, **change(world))
    assert ids() == {item} and read(runtime.Config())
    write = undo()["write"]
    h.write(world, **write)
    assert waiting() == [] and read(runtime.Config())


def test_taking_away_counts_at_once_and_does_not_come_back_by_itself(world, follower):
    full(world)
    look(follower, 1)
    h.write(world, voiceAgents=theo(world, level="ask", tools={"desktop": "off", "browser": "off"}),
            crewLinks=[])
    c = runtime.Config()
    assert waiting() == [] and c.agent_by_id("theo")["level"] == "ask" and c.crew_links() == []
    look(follower, 2)
    h.write(world, voiceAgents=theo(world, level="trusted",
                                    tools={"desktop": "on", "browser": "off"}), crewLinks=[LINK])
    assert ids() == {"level:theo", "tool:theo:desktop", "link:theo>main"}
    assert runtime.Config().agent_by_id("theo")["level"] == "ask"


def test_one_look_alone_lowers_nothing(world, follower):
    full(world)
    before, good = hold.load(), dict(world.values)
    h.write(world, voiceAgents=[], crewLinks=[])
    look(follower, 1)
    assert hold.load() == before, "a file caught between two writes"
    h.write(world, **good)
    look(follower)
    assert hold.load() == before


def test_settings_that_cannot_be_read_lower_nothing(world, follower):
    full(world)
    before = hold.load()
    for text in ("{", "", json.dumps({"bar": {"layout": {"right": []}}})):
        world.shell.write_text(text)
        look(follower)
        assert hold.load() == before, text
    h.write(world, crewLinks="nonsense")
    look(follower)
    assert hold.load() == before


def test_a_held_program_swap_can_still_be_undone(world, follower):
    full(world)
    h.write(world, voiceAgents=theo(world, agent="codex"))
    look(follower)
    assert ids() == {"level:theo"} and hold.load()["grants"]["level:theo"] == ["claude", "trusted"]


# --- the page's own changes ---------------------------------------------------------------------

def test_saving_one_thing_confirms_nothing_else_in_the_same_list(world):
    """Every page writes the whole list, a forged level in it included."""
    save(world, voiceAgents=[{"name": "theo", "id": "theo", "level": "ask"},
                             {"name": "sora", "id": "sora", "level": "ask"}])
    forged = [{"name": "theo", "id": "theo", "level": "trusted"},
              {"name": "sora", "id": "sora", "level": "ask"}]
    h.write(world, voiceAgents=forged)
    save(world, voiceAgents=[forged[0], {**forged[1], "label": "Sora", "level": "edits"}])
    assert ids() == {"level:theo"}
    assert runtime.Config().agent_by_id("theo")["level"] == "ask"
    assert runtime.Config().agent_by_id("sora")["level"] == "edits"


def test_an_approval_on_the_page_holds_nothing_in_between(world):
    approve(world, "file-agent")
    assert waiting() == [] and launch(world, "file-agent").why == ""


def test_one_agents_switch_does_not_confirm_anothers_forged_approval(world):
    approve(world, "file-agent")
    h.put(world, "notes-helper")
    assert h.ask(world, "notes-helper", "start")["ok"]
    h.approve(world, "notes-helper")
    both = world.values["appAgentApprovals"]
    save(world, appAgentApprovals=[{**e, "level": "ask"} if e["id"] == "file-agent" else e
                                   for e in both])
    assert ids() == {"app:notes-helper"} and spec("file-agent")["level"] == "ask"


def test_a_raised_level_alone_leaves_the_agent_running_at_the_old_one(world):
    e = approve(world, "file-agent", level="ask")
    h.write(world, appAgentApprovals=[{**e, "level": "edits"}])
    assert launch(world, "file-agent").why == "" and spec("file-agent")["level"] == "ask"
    r = row("file-agent")
    assert r["hold"]["state"] == "part" and r["granted"]["level"] == "ask" and r["ready"]["ok"]
    assert confirm()["ok"] and spec("file-agent")["level"] == "edits"


YES = {"digest": "a" * 32, "at": "2026-12-27T10:00:00.000Z"}


def test_a_forged_yes_to_agents_asking_it_is_never_confirmed_from_the_list(world):
    """Its own switch shows the warning; the list does not. Not the first time
    either, when everything is confirmed at once."""
    h.put(world, "file-agent")
    forge_choices(world, "file-agent")
    h.approve(world, "file-agent", askAnyway=YES)
    assert confirm()["ok"] and launch(world, "file-agent").why == ""
    got = hold.judge("file-agent", world.values["appAgentApprovals"][0], {})
    assert not got.ask_anyway and "askAnyway" not in hold.recorded_entry("file-agent")
    left = waiting()
    assert [(r["label"], r["confirm"]) for r in left] == [("Your agents may ask it", False)]
    assert confirm()["ok"] and waiting() == left, "asked again, it is still off"
    write = undo()["write"]["appAgentApprovals"]
    assert "askAnyway" not in write[0]


def test_the_switch_itself_confirms_it_and_a_changed_rule_takes_it_back(world):
    e = approve(world, "file-agent")
    save(world, appAgentApprovals=[{**e, "askAnyway": YES}])
    assert waiting() == [] and hold.recorded_entry("file-agent")["askAnyway"] == YES
    assert h.ask(world, "file-agent", "set", rev=1, values={"neverTouch": ["~/Documents"]})["ok"]
    assert "askAnyway" not in hold.recorded_entry("file-agent")
    assert h.ask(world, "file-agent", "set", rev=2, confirm=True, values={"neverTouch": []})["ok"]
    assert [r["label"] for r in waiting()] == ["Your agents may ask it"], "changed back: still off"


def test_an_ordinary_start_does_not_bless_a_forged_file(world):
    approve(world, "file-agent")
    assert h.ask(world, "file-agent", "set", rev=1, values={"neverTouch": ["~/Documents"]})["ok"]
    forge_choices(world, "file-agent", neverTouch=[])
    assert h.ask(world, "file-agent", "set", rev=99, values={"answers": 4})["code"] == "not-approved"
    got = h.ask(world, "file-agent", "start")
    assert got["code"] == "loosens" and got["loosens"][0]["was"] == ["~/Documents"]
    assert not page("about-to", key="appAgentApprovals", was=[], approve=["file-agent"],
                    now=world.values["appAgentApprovals"])["ok"], "nor an Approve"
    assert launch(world, "file-agent").why == hold.WAITING


def test_mending_a_misfit_does_not_confirm_a_forged_rule_beside_it(world):
    """Found by format's lead: with one value that does not fit, no rule could
    be compared, and mending it recorded them all."""
    approve(world, "file-agent")
    assert h.ask(world, "file-agent", "set", rev=1, values={"neverTouch": ["~/Documents"]})["ok"]
    forge_choices(world, "file-agent", neverTouch=[], answers=99)
    assert h.choices(world, "file-agent").state == "misfit"
    got = h.ask(world, "file-agent", "set", rev=99, values={"answers": 4})
    assert got["code"] == "loosens"
    assert [(r["key"], r["was"], r["now"]) for r in got["loosens"]] == [("neverTouch", ["~/Documents"], [])]
    assert hold.load()["agents"]["file-agent"]["powers"]["paths.never"] == ["~/Documents"]


def test_mending_one_of_two_misfits_records_nothing_yet(world):
    approve(world, "file-agent")
    forge_choices(world, "file-agent", answers=99, limit=99)
    before = hold.load()
    assert h.ask(world, "file-agent", "set", rev=99, values={"answers": 4})["ok"]
    assert hold.load() == before


def test_an_undo_of_a_rule_puts_the_confirmed_one_back(world):
    approve(world, "file-agent")
    assert h.ask(world, "file-agent", "set", rev=1, values={"neverTouch": ["~/Documents"]})["ok"]
    forge_choices(world, "file-agent", neverTouch=[])
    got = undo()
    assert got["ok"] and got["write"] == {} and waiting() == []
    assert h.choices(world, "file-agent").rules["paths.never"] == ["~/Documents"]
    assert launch(world, "file-agent").why == ""


def test_an_undo_of_an_approval_nobody_gave_takes_it_away(world):
    h.put(world, "file-agent")
    forge_choices(world, "file-agent")
    h.approve(world, "file-agent")
    assert undo()["write"] == {"appAgentApprovals": []}


def test_a_loosening_whose_record_was_never_written_is_held(world, monkeypatch):
    """A stop between the two writes of `set`."""
    approve(world, "file-agent")
    assert h.ask(world, "file-agent", "set", rev=1, values={"neverTouch": ["~/Documents"]})["ok"]

    def full_disk(record):
        raise OSError
    with monkeypatch.context() as m:
        m.setattr(hold, "_save", full_disk)
        got = h.ask(world, "file-agent", "set", confirm=True, rev=2, values={"neverTouch": []})
    assert got["code"] == "failed" and launch(world, "file-agent").why == hold.WAITING


def test_only_the_page_is_heard(world):
    h.write(world, desktopTools=True)
    d = waiting()[0]["digest"]
    for actor in ("card", "", None, "Page"):
        got = hold.request({"op": "confirm", "grants": [{"id": "tool:*:desktop", "digest": d}]}, actor)
        assert got["code"] == "not-page"
    assert hold.load() == START


def test_a_yes_to_something_else_than_was_drawn_is_stale(world):
    h.write(world, permissions={"claude": "edits"}, desktopTools=True)
    grants = [{"id": r["id"], "digest": r["digest"]} for r in waiting()]
    h.write(world, permissions={"claude": "trusted"})
    assert page("confirm", grants=grants)["code"] == "stale" and hold.load() == START
    assert page("undo", grants=grants)["code"] == "stale"


@pytest.mark.parametrize("bad", [
    b"", b"[]", b"{", b'{"op": "confirm"}', b'{"op": "confirm", "grants": []}',
    b'{"op": ["confirm"], "grants": []}', b'{"op": "confirm", "grants": [{"id": 1, "digest": "x"}]}',
    b'{"op": "about-to", "key": "hud", "was": null, "now": true}',
    b'{"op": "about-to", "key": "neverTouch", "was": [], "now": "x"}', b"\xff",
    b'{"op": "undo", "op": "confirm", "grants": []}'])
def test_a_request_that_cannot_be_read_does_nothing(world, bad):
    assert hold.request(bad, "page")["code"] == "bad-value" and hold.load() == START


# --- a write that was announced -------------------------------------------------------------------

def test_an_announced_write_is_not_lowered_before_it_arrives(world, follower):
    full(world)
    now = theo(world, tools={"desktop": "on", "browser": "on"})
    assert page("about-to", key="voiceAgents", was=world.values["voiceAgents"], now=now)["ok"]
    look(follower)
    h.write(world, voiceAgents=now)
    assert waiting() == [] and follower.shown == []


def test_one_that_never_arrives_goes_back(world, follower):
    h.write(world, desktopTools=False)
    assert page("about-to", key="desktopTools", was=False, now=True)["ok"]
    hold._arriving["desktopTools"]["until"] = time.monotonic() - 1
    look(follower, 2)
    h.write(world, desktopTools=True)
    assert ids() == {"tool:*:desktop"}


def test_an_approval_whose_write_never_came_leaves_the_old_one_standing(world, follower):
    e = approve(world, "file-agent")
    look(follower, 1)
    assert page("about-to", key="appAgentApprovals", was=[e], approve=["file-agent"],
                now=[{**e, "at": "2027-01-01T00:00:00Z"}])["ok"]
    assert launch(world, "file-agent").why == hold.WAITING
    hold._arriving["appAgentApprovals"]["until"] = time.monotonic() - 1
    look(follower)
    assert launch(world, "file-agent").why == "" and hold._arriving == {}


def test_a_lowering_that_never_arrives_does_not_give_back(world, follower):
    full(world)
    now = theo(world, level="ask")
    assert page("about-to", key="voiceAgents", was=world.values["voiceAgents"], now=now)["ok"]
    hold._arriving["voiceAgents"]["until"] = time.monotonic() - 1
    look(follower, 2)
    assert ids() == {"level:theo"}


# --- the record itself ------------------------------------------------------------------------------

def _break(how):
    p = hold.folder() / "record.json"
    if how == "gone":
        p.unlink()
    elif how == "folder gone":
        shutil.rmtree(hold.folder())
    elif how == "broken":
        p.write_text("{")
    elif how == "empty":
        p.write_text("")
    elif how == "open to others":
        p.chmod(0o644)
    elif how == "folder open to others":
        hold.folder().chmod(0o755)
    elif how == "two names":
        os.link(p, p.with_name("other"))
    elif how == "a link":
        p.rename(p.with_name("real"))
        p.symlink_to("real")
    elif how == "a pipe":
        p.unlink()
        os.mkfifo(p, 0o600)
    elif how == "a folder":
        p.unlink()
        p.mkdir()
    elif how == "too big":
        p.write_bytes(b" " * (hold.BYTES_MAX + 1))
    elif how == "a key twice":
        p.write_text('{"version": 1,' + p.read_text()[1:])
    elif how == "another shape":
        p.write_text(json.dumps({**json.loads(p.read_text()), "agents": []}))
    elif how == "unreadable":
        p.chmod(0)
    elif how == "names nobody":
        p.write_text(json.dumps({"version": 1, "agents": {}, "never": [], "grants": {}}))


@pytest.mark.parametrize("how", [
    "gone", "folder gone", "broken", "empty", "open to others", "folder open to others", "two names",
    "a link", "a pipe", "a folder", "too big", "a key twice", "another shape", "unreadable",
    "names nobody"])
def test_a_record_that_cannot_be_used_holds_everything(world, how):
    save(world, voiceAgents=[{"name": "theo", "id": "theo", "agent": "claude", "level": "trusted"}],
         permissions={"claude": "trusted"}, crewLinks=[LINK], desktopTools=True)
    approve(world, "file-agent")
    assert waiting() == [] and launch(world, "file-agent").why == ""
    _break(how)
    began = time.monotonic()
    c = runtime.Config()
    assert launch(world, "file-agent").why == hold.WAITING
    assert c.agent_by_id("theo")["level"] == "ask" and c.level_for("claude") == "ask"
    assert c.crew_links() == [] and c.tools_for("main")["desktop"] is False
    assert time.monotonic() - began < 2
    assert ids() == {"app:file-agent", "agent:theo", "agent:main", "level:theo",
                     "level:main:claude", "link:theo>main", "tool:*:desktop"}
    assert confirm()["ok"] and waiting() == [] and launch(world, "file-agent").why == ""


def test_a_fault_in_the_check_closes(world, monkeypatch):
    full(world)
    approve(world, "file-agent")

    def broken(*a):
        raise RuntimeError
    monkeypatch.setattr(held_settings, "count", broken)
    monkeypatch.setattr(hold, "_compare", broken)
    c = runtime.Config()
    # Off: it may have been switched off, and that can't be told now.
    assert c.agent_by_id("theo") is None and c.crew_links() is None
    assert [(a["level"], a["tools"]["browser"]) for a in c.all_agents()] == [("ask", "off")]
    assert launch(world, "file-agent").why != ""


def test_a_later_kind_of_grant_is_kept_and_grants_nothing(world):
    save(world, desktopTools=True)
    p = hold.folder() / "record.json"
    p.write_text(json.dumps({**json.loads(p.read_text()), "later": {"a": 1},
                             "grants": {**hold.load()["grants"], "new:x": 1}}))
    save(world, browserTools=True)
    assert hold.load()["later"] == {"a": 1} and hold.load()["grants"]["new:x"] == 1
    assert waiting() == []


def test_two_entries_for_one_id_have_no_power(world):
    full(world)
    e = world.values["voiceAgents"][0]
    h.write(world, voiceAgents=[{**e, "name": "!!", "level": "ask"}, {**e, "level": "trusted"}])
    assert runtime.Config().agent_by_id("theo") is None
    got, = runtime.Config().all_agents()
    assert got["level"] == "ask" and got["tools"]["desktop"] == "off"


def test_the_toml_file_is_no_way_round(world, monkeypatch, tmp_path):
    toml = tmp_path / "agentvoice.toml"
    toml.write_text('[agent]\n[agent.permissions]\nclaude = "trusted"\n')
    monkeypatch.setattr(runtime, "config_toml", lambda: toml)
    world.values.pop("permissions")
    h.write(world)
    c = runtime.Config()
    assert c.saved("permissions") == {"claude": "trusted"} and c.level_for("claude") == "ask"


# --- other readers of the settings ---------------------------------------------------------------------

def test_crew_check_compares_with_the_file_itself():
    """Mutation: compare with cfg["crewLinks"]."""
    import io
    import sys

    import collab

    def link(frm, to):
        return {"from": frm, "to": to, "allow": ["ask"], "askFirst": False}
    raw = [link("main", "sora")]

    class Cfg(dict):
        def settings_readable(self): return True
        def all_agents(self): return [{"id": "sora"}]
        def saved(self, key): return {"crewLinks": raw, "crewQuarantine": []}[key]
    for claimed, ok in ((raw, True), ([], False)):
        out = io.StringIO()
        body = {"crewLinks": raw, "crewQuarantine": [],
                "saved": {"crewLinks": claimed, "crewQuarantine": []}}
        rc = collab.cli_crew(["check"], io.StringIO(json.dumps(body) + "\n"), out, sys.stderr,
                             Cfg(crewLinks=[], crewQuarantine=[]))
        assert (rc == 0) is ok and json.loads(out.getvalue())["ok"] is ok


# --- the first time ------------------------------------------------------------------------------------

def test_an_upgrade_shows_everything_once_and_one_yes_brings_it_back(world):
    for a in ("file-agent", "notes-helper"):
        h.put(world, a)
        forge_choices(world, a)
        h.approve(world, a)
    h.write(world, voiceAgents=[{"name": "theo", "id": "theo", "agent": "claude",
                                 "level": "trusted", "tools": {"desktop": "on"}}],
            permissions={"claude": "edits"}, crewLinks=[LINK])
    _break("gone")
    (world.data / "audit.log").unlink()
    top = held_report.top(runtime.Config(), True)
    assert top["state"] == "first" and top["limit"] == hold.LIMIT
    assert ids() == {"agent:theo", "agent:main", "app:file-agent", "app:notes-helper", "level:theo", "tool:theo:desktop",
                     "level:main:claude", "link:theo>main"}
    assert runtime.Config().app_agents() == []
    assert confirm()["ok"]
    top = held_report.top(runtime.Config(), True)
    assert top["state"] == "ok" and top["changes"] == []
    assert len(runtime.Config().app_agents()) == 2


def state():
    return held_report.top(runtime.Config(), True)["state"]


def test_a_new_install_is_asked_in_one_line_and_nothing_counts_until_then(world):
    """As the daemon's first start leaves it, its folders and templates too."""
    import agentfs
    _break("folder gone")
    (world.data / "audit.log").unlink()
    world.values.clear()
    h.write(world)
    agentfs.migrate(runtime.Config())
    agentfs.ensure_communal()
    (world.data / "tool-key").write_bytes(b"k" * 32)
    (world.data / "stats").mkdir()
    (world.data / "stats" / "2026-12-28.json").write_text("{}")
    assert state() == "new" and ids() == {"agent:main"} and limited("main")
    save(world, projectDir="~/Projects")            # chosen in setup
    assert state() == "new" and ids() == {"agent:main"} and limited("main")
    assert confirm()["ok"]
    c = runtime.Config()
    assert state() == "ok" and c.notes_write_for("main") and c["projectDir"] == "~/Projects"


@pytest.mark.parametrize("sign", ["chats/c1.json", "communal/shared-notes/a.md", "agents/theo/role.md",
                                  "agents/main/notes/a.md", "app-agents/x/choices.json",
                                  "stats/2026-12-01.json", "tool-key", "audit.log", "unreadable"])
def test_a_machine_used_before_is_no_new_install(world, sign):
    _break("folder gone")
    (world.data / "audit.log").unlink()
    world.values.clear()
    h.write(world)
    assert state() == "new"
    p = world.data / ("chats" if sign == "unreadable" else sign)
    if sign == "unreadable":
        p.mkdir(mode=0)
    else:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text('{"kind":"confirm"}\n' if sign == "audit.log" else "x")
        if sign == "tool-key" or sign.startswith("stats"):
            os.utime(p, (time.time() - 3 * 86400,) * 2)
    try:
        assert state() == ("lost" if sign == "audit.log" else "first")
    finally:
        if sign == "unreadable":
            p.chmod(0o700)          # or pytest cannot remove it


def test_putting_everything_back_to_the_defaults_gains_nothing(world):
    """The person's limits were tighter than the defaults; the record deleted
    and the defaults put back loosen none of them, and it is not taken for a
    new install. Mutation: let held_settings.bare make anything count."""
    save(world, voiceAgents=theo(world, level="trusted"), permissions={"claude": "trusted"},
         crewLinks=[LINK], mainNotesWrite="deny", mainChatSearch="off", mainCollaboration="off",
         mainAcceptsWork=False, mainTools={"omarchySkill": "off", "desktop": "off"})
    before = dict(world.values)
    _break("folder gone")
    world.values.clear()
    h.write(world)
    assert state() == "lost" and ids() == {"agent:main"}
    c = runtime.Config()
    assert limited("main") and c["mainAcceptsWork"] is False and c.level_for("claude") == "ask"
    assert c.tools_for("main")["omarchySkill"] is False
    (world.data / "audit.log").unlink()             # the log deleted too
    assert limited("main")
    h.write(world, **before)
    assert {"agent:main", "agent:theo", "level:theo", "link:theo>main"} <= ids()


def test_default_settings_give_the_main_agent_nothing_unconfirmed(world):
    assert set(held_settings.held(dict(runtime.DEFAULTS), {})) == {"agent:main"}


# --- the review of 2026-12-27: each of these got through the first version --------------------------------

def agents(**theo_has):
    return [{"name": "theo", "id": "theo", "agent": "claude", "level": "ask", **theo_has},
            {"name": "sora", "id": "sora", "agent": "claude", "level": "ask"}]


def powerless(agent):
    c = runtime.Config()
    a = c.agent_by_id(agent)
    return a["level"] == "ask" and a["projectDir"] == "" and c.chat_search_for(agent) != "all" \
        and c.tools_for(agent)["browser"] is False


POWER = {"level": "trusted", "projectDir": "/", "chatSearch": "all", "tools": {"browser": "on"}}


@pytest.mark.parametrize("odd", ["zz\u001c", " theo", "theo\u2003", "THEO", 7])
def test_1_an_id_two_programs_read_differently_has_no_power(world, odd):
    save(world, voiceAgents=agents())
    forged = agents(**POWER)
    forged[0]["id"] = odd
    h.write(world, voiceAgents=forged)
    c = runtime.Config()
    assert all(a["level"] == "ask" and a["projectDir"] == "" for a in c.all_agents())
    # The page writes its own reading of the id when Sora's voice is changed.
    save(world, voiceAgents=[{**forged[0], "id": "theo"}, {**forged[1], "voice": "x"}])
    assert powerless("theo")


def test_2_putting_one_agent_back_confirms_no_other(world):
    save(world, voiceAgents=agents())
    honest = world.values["voiceAgents"]
    forged = agents(**POWER)
    forged[1]["level"] = "trusted"
    h.write(world, voiceAgents=forged)
    write = undo("level:sora")["write"]["voiceAgents"]
    assert write[1]["level"] == "ask"
    for now_saved in (forged, honest):          # not read again by the page yet; or turned back
        h.write(world, voiceAgents=now_saved)
        assert page("about-to", key="voiceAgents", was=honest, now=write, file=True)["ok"]
        h.write(world, voiceAgents=write)
        assert powerless("theo") and "level:theo" in ids()


def test_3_an_agent_out_of_the_trash_waits_with_all_it_can_do(world):
    save(world, voiceAgents=agents(notesWrite="deny"))
    full_list = world.values["voiceAgents"]
    save(world, voiceAgents=full_list[1:])
    assert not any("theo" in i for i in hold.load()["grants"])
    back = [agents(**POWER)[0], full_list[1]]       # edited in the trash; the limit is gone too
    assert page("about-to", key="voiceAgents", was=full_list[1:], now=back, file=True)["ok"]
    h.write(world, voiceAgents=back)
    assert powerless("theo") and runtime.Config().notes_write_for("theo") is False
    assert "agent:theo" in ids() and "level:theo" in ids()
    assert confirm()["ok"] and runtime.Config().agent_by_id("theo")["level"] == "trusted"


def test_3_a_new_agent_made_on_a_page_starts_with_no_more_than_a_new_one(world):
    save(world, voiceAgents=[*world.values["voiceAgents"], {"name": "kit", "id": "kit"}])
    assert waiting() == [] and runtime.Config().notes_write_for("kit") is True
    save(world, voiceAgents=[*world.values["voiceAgents"], {"name": "ada", "id": "ada", **POWER}])
    assert powerless("ada") and "level:ada" in ids()


def test_4_approving_changed_files_takes_over_no_forged_level_or_program(world):
    e = approve(world, "file-agent", level="ask")
    h.write(world, appAgentApprovals=[{**e, "level": "edits", "program": "codex"}])
    f = world.root / "file-agent" / "instructions.md"
    f.write_text(f.read_text() + "\n")
    raw = world.values["appAgentApprovals"][0]
    # As a page that starts from the saved entry would.
    assert h.ask(world, "file-agent", "start", confirm=True)["ok"]
    a = h.agent_now(world, "file-agent")
    now = [{**raw, "fingerprint": a.fingerprint, "parts": a.parts}]
    assert page("about-to", key="appAgentApprovals", was=[raw], now=now)["ok"]
    h.write(world, appAgentApprovals=now)
    kept = hold.recorded_entry("file-agent")
    assert kept["level"] == "ask" and kept["program"] == "claude"
    assert launch(world, "file-agent").why != ""


def test_5_a_change_beside_a_held_one_does_not_take_it_along(world):
    save(world, crewLinks=[{**LINK, "allow": ["ask"]}])
    forged = [{**world.values["voiceAgents"][0], "level": "trusted"}]
    more = [{**LINK, "allow": ["ask", "delegate", "message", "pass"]}]
    h.write(world, voiceAgents=forged, crewLinks=more)
    save(world, voiceAgents=[{**forged[0], "agent": "codex"}], crewLinks=[{**more[0], "askFirst": False}])
    c = runtime.Config()
    assert c.agent_by_id("theo")["level"] == "ask"
    assert c.crew_links() == [{**LINK, "allow": ["ask"], "askFirst": False}], "that was their click"
    assert ids() == {"level:theo", "link:theo>main"}
    assert hold.load()["grants"]["level:theo"] == ["codex", "ask"]


def test_5_the_same_with_the_honest_file_put_back_just_before(world):
    """The second look: held while the page read it, gone from the file when
    the daemon looks. What the page showed is what is judged."""
    save(world, crewLinks=[{**LINK, "allow": ["ask"]}])
    honest = dict(world.values)
    forged = [{**honest["voiceAgents"][0], "level": "trusted"}]
    more = [{**LINK, "allow": ["ask", "delegate", "message", "pass"]}]
    now = {"voiceAgents": [{**forged[0], "agent": "codex"}], "crewLinks": [{**more[0], "askFirst": False}]}
    for key, was in (("voiceAgents", forged), ("crewLinks", more)):
        assert world.values == honest       # the file at this moment
        assert page("about-to", key=key, was=was, now=now[key])["ok"]
    h.write(world, **now)
    c = runtime.Config()
    assert c.agent_by_id("theo")["level"] == "ask" and c.crew_links()[0]["allow"] == ["ask"]
    assert ids() == {"level:theo", "link:theo>main"}


def test_5_what_the_person_picks_on_a_held_control_is_theirs(world):
    forged = theo(world, level="trusted")
    h.write(world, voiceAgents=forged)
    save(world, voiceAgents=[{**forged[0], "level": "edits"}])
    assert waiting() == [] and runtime.Config().agent_by_id("theo")["level"] == "edits"


def test_4_approving_with_the_honest_entry_put_back_just_before(world):
    e = approve(world, "file-agent", level="ask")
    raw = {**e, "level": "edits", "program": "codex"}       # what the page had read
    f = world.root / "file-agent" / "instructions.md"
    f.write_text(f.read_text() + "\n")
    assert h.ask(world, "file-agent", "start", confirm=True)["ok"]
    a = h.agent_now(world, "file-agent")
    now = [{**raw, "fingerprint": a.fingerprint, "parts": a.parts}]
    assert page("about-to", key="appAgentApprovals", was=[raw], now=now)["ok"]
    kept = hold.recorded_entry("file-agent")
    assert (kept["level"], kept["program"]) == ("ask", "claude")


def test_4_an_approval_is_only_taken_for_the_files_as_they_are(world):
    e = approve(world, "file-agent")
    before = hold.load()
    for lie in ({"approved": {**e["approved"], "job": "Reads the news."}},
                {"parts": {**e["parts"], "instructions": "0" * 32}}, {"fingerprint": "0" * 32}):
        got = page("about-to", key="appAgentApprovals", was=[e], now=[{**e, **lie}],
                   approve=["file-agent"])
        assert got["code"] == "stale" and hold.load() == before
        # Without Approve pressed it is no approval at all: nothing is recorded.
        assert page("about-to", key="appAgentApprovals", was=[e], now=[{**e, **lie}])["ok"]
        assert hold.load() == before


def test_2_undoing_one_application_agent_approves_no_other(world):
    e = approve(world, "file-agent", level="ask")
    h.put(world, "notes-helper")
    assert h.ask(world, "notes-helper", "start")["ok"]
    raised = {**e, "level": "edits"}
    h.write(world, appAgentApprovals=[raised])              # what the page has read
    h.approve(world, "notes-helper")                        # and one more, behind it
    write = undo("app:file-agent")["write"]["appAgentApprovals"]
    assert [x["id"] for x in write] == ["file-agent", "notes-helper"]
    assert page("about-to", key="appAgentApprovals", was=[raised], now=write, file=True)["ok"]
    h.write(world, appAgentApprovals=write)
    assert ids() == {"app:notes-helper"} and spec("notes-helper") is None


LIMITED = {"notesWrite": "deny", "collaboration": "off", "chatSearch": "off", "acceptsWork": False,
           "tools": {"desktop": "off"}}


def limited(agent):
    c = runtime.Config()
    return not c.notes_write_for(agent) and c.collaboration_for(agent) == "off" \
        and c.chat_search_for(agent) == "off" and not c.tools_for(agent)["desktop"]


@pytest.mark.parametrize("looks", [0, 3])
def test_7_no_save_makes_an_agent_new_that_was_there(world, follower, looks):
    save(world, desktopTools=True, voiceAgents=agents(**LIMITED))
    look(follower)
    # Under an odd id for a while; the page puts its own reading of it back.
    odd = agents()
    odd[0]["id"] = "zz\u001c"
    h.write(world, voiceAgents=odd)
    look(follower, looks)
    save(world, voiceAgents=[{**odd[0], "id": "theo"}, {**odd[1], "voice": "x"}])
    assert limited("theo")
    # Taken out, and back while the page still shows a list without it.
    h.write(world, voiceAgents=agents()[1:])
    look(follower, looks)
    h.write(world, voiceAgents=agents())
    assert page("about-to", key="voiceAgents", was=agents()[1:], now=agents(), file=True)["ok"]
    assert limited("theo")
    # In another's place.
    assert page("about-to", key="voiceAgents", was=[{"name": "eve", "id": "eve"}, agents()[1]],
                now=agents())["ok"]
    assert looks == 0 or limited("theo")


def test_6_a_limit_turned_back_at_once_does_not_run_out(world, follower):
    limits = {"mainNotesWrite": "deny", "mainCollaboration": "off", "mainChatSearch": "off",
              "mainAcceptsWork": False}
    before = dict(world.values)
    save(world, **limits)
    world.values.clear()
    h.write(world, **before)
    look(follower)
    for got in hold._arriving.values():
        got["until"] = time.monotonic() - 1
    look(follower)
    c = runtime.Config()
    assert len(ids()) == 4 and c.notes_write_for("main") is False
    assert c.collaboration_for("main") == "off" and c.chat_search_for("main") == "off"


def test_7_an_agent_taken_out_and_put_back_comes_back_with_nothing(world, follower):
    save(world, desktopTools=True, crewLinks=[LINK], voiceAgents=theo(
        world, notesWrite="deny", collaboration="off", chatSearch="off", acceptsWork=False,
        skillsOff=["x"], tools={"desktop": "off"}))
    look(follower)
    h.write(world, voiceAgents=[])
    look(follower)
    h.write(world, voiceAgents=[{"name": "theo", "id": "theo", "agent": "claude", "level": "ask"}])
    c = runtime.Config()
    assert c.notes_write_for("theo") is False and c.collaboration_for("theo") == "off"
    assert c.chat_search_for("theo") == "off" and c.tools_for("theo")["desktop"] is False
    assert c.skills_off_for("theo") is None and c.crew_links() == []
    assert ids() == {"agent:theo", "link:theo>main"}


def test_8_somebody_keeping_the_lock_keeps_no_approval(world, monkeypatch):
    import fcntl
    monkeypatch.setattr(hold, "LOCK_WAIT_S", 0.1)
    e = approve(world, "file-agent")
    with open(hold.folder() / ".lock") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        assert hold.forget("file-agent") == ""
        h.write(world, appAgentApprovals=[e])
        assert launch(world, "file-agent").why == hold.WAITING
        save(world, permissions={"claude": "edits"})
    assert runtime.Config().level_for("claude") == "edits"


@pytest.mark.parametrize("what", ["folder", "link", "pipe", "no access"])
def test_8_nothing_in_the_locks_place_keeps_an_approval(world, what):
    e = approve(world, "file-agent")
    lock = hold.folder() / ".lock"
    lock.unlink()
    if what == "folder":
        lock.mkdir()
    elif what == "link":
        lock.symlink_to("/dev/null")
    elif what == "pipe":
        os.mkfifo(lock)
    else:
        lock.touch(0)
    assert hold.forget("file-agent") == "" and hold.recorded_entry("file-agent") is None
    h.write(world, appAgentApprovals=[e])
    assert launch(world, "file-agent").why == hold.WAITING
    save(world, permissions={"claude": "edits"})
    assert runtime.Config().level_for("claude") == "edits"


def test_8_a_revoke_holds_against_a_record_that_becomes_usable_again(world):
    e = approve(world, "file-agent")
    (hold.folder() / "record.json").chmod(0o644)
    assert hold.forget("file-agent") == ""
    (hold.folder() / "record.json").chmod(0o600)
    h.write(world, appAgentApprovals=[e])
    assert launch(world, "file-agent").why == hold.WAITING


def h_top():
    return held_report.top(runtime.Config(), True)


def test_8_a_write_over_somebody_elses_is_not_made(world, monkeypatch):
    """With the lock passed by, a revoke in one process and a save in another."""
    approve(world, "file-agent")
    real, was = hold._for_a_yes, hold.load()

    times = [1]

    def meanwhile():
        got = real()
        if times[0]:
            times[0] -= 1
            begun = hold._begun[:]
            hold._begun.clear()
            hold._save({**was, "agents": {}})           # the revoke
            hold._begun[:] = begun
        return got
    monkeypatch.setattr(hold, "_for_a_yes", meanwhile)
    # Not written over the revoke: read again, and made on top of it.
    assert page("about-to", key="desktopTools", was=False, now=True)["ok"]
    assert hold.load()["agents"] == {} and hold.load()["grants"]["tool:*:desktop"] == "on"
    # Somebody writing it every time: it is set aside, and nothing counts.
    times[0] = 99
    assert page("about-to", key="browserTools", was=False, now=True)["ok"]
    assert hold.load() is None and h_top()["state"] == "lost"
    assert hold.recorded_entry("file-agent") is None


def test_a_small_change_before_the_first_yes_confirms_nothing_beside_it(world):
    """The page leaves the rest of a saved entry as it is there, forged or not,
    so all of it rests on the changed field alone being the person's."""
    pins = {"mcp:forged": "on:" + "a" * 32}
    h.put(world, "file-agent")
    forge_choices(world, "file-agent")
    h.approve(world, "file-agent", detected=pins)
    h.write(world, voiceAgents=theo(world, level="trusted", tools={"browser": "on"}))
    _break("gone")
    for change in ({"listen": False}, {"model": "opus"}, {"level": "ask"}):
        e = world.values["appAgentApprovals"][0]
        save(world, appAgentApprovals=[{**e, **change}])
        assert launch(world, "file-agent").why == hold.WAITING
        said = {r["label"]: r["now"] for r in waiting() if r["app"]}
        assert said["Tools found here"] == "Server forged"
        assert said["Approval"] == ("Ask first" if "level" in change else "Edits")
        assert hold.recorded_entry("file-agent") is None, "there is no approval for it to be part of"
    # A voice agent the same way: the level picked is recorded, its tool is not.
    save(world, voiceAgents=[{**theo(world)[0], "voice": "x"}])
    assert not any("theo" in i for i in hold.load()["grants"])
    save(world, voiceAgents=[{**theo(world)[0], "level": "edits"}])
    got = {i: v for i, v in hold.load()["grants"].items() if "theo" in i}
    assert got == {"level:theo": ["claude", "edits"]}
    assert {"agent:theo", "tool:theo:browser"} <= ids() and "level:theo" not in ids()


def test_9_a_deleted_record_takes_no_limit_with_it(world):
    save(world, voiceAgents=theo(world, notesWrite="deny", chatSearch="off"), crewQuarantine=["theo"],
         mainNotesWrite="deny")
    _break("gone")
    h.write(world, voiceAgents=[{"name": "theo", "id": "theo", "agent": "claude", "level": "ask"}],
            crewQuarantine=[], mainNotesWrite="allow")
    c = runtime.Config()
    assert c.notes_write_for("theo") is False and c.chat_search_for("theo") == "off"
    assert c.notes_write_for("main") is False
    said = {r["who"]: r["now"] for r in waiting()}
    assert set(said) == {"main", "theo"} and "notes on" in said["theo"]
    assert "quarantine" not in said["theo"]


def test_10_what_is_taken_away_while_agent_voice_is_off_does_not_come_back(world):
    save(world, voiceAgents=theo(world, level="trusted"))
    was = world.values["voiceAgents"]
    lower = theo(world, level="ask", notesWrite="deny", tools={"desktop": "on"})
    hold.narrowed(json.dumps({"op": "about-to", "key": "voiceAgents", "was": was, "now": lower}).encode())
    h.write(world, voiceAgents=was)
    assert ids() == {"level:theo", "field:theo:notesWrite"}
    assert "tool:theo:desktop" not in hold.load()["grants"], "and nothing is given that way"
    before = hold.load()
    for bad in (b"", b"{", b'{"op": "confirm", "grants": []}', b"[]"):
        hold.narrowed(bad)
    assert hold.load() == before


def test_11_an_approval_nobody_confirmed_shows_what_it_would_allow(world):
    h.put(world, "file-agent")
    forge_choices(world, "file-agent")
    h.approve(world, "file-agent", program="codex", detected={"mcp:notes": "on:" + "a" * 32})
    got = {r["label"]: r["now"] for r in waiting()}
    assert got["Runs on"] == "Codex" and got["Tools found here"] == "Server notes"


def test_12_a_link_shows_whose_id_it_reaches(world):
    save(world, voiceAgents=[*world.values["voiceAgents"],
                             {"name": "eve", "id": "evil-1", "label": "Sora"}])
    h.write(world, crewLinks=[{**LINK, "to": "evil-1"}])
    assert waiting()[0]["label"] == "Link to Sora (evil-1)"


def test_13_everything_a_setting_can_do_is_held_or_named_powerless():
    import re
    from pathlib import Path
    src = Path(held_settings.__file__).with_name("appsettings.py").read_text()
    need = src.split("    need = {", 1)[1].split("}", 1)[0]
    does = set(re.findall(r'"([a-z]+\.[a-z]+)":', need))
    assert {"index.rebuild", "files.open", "notes.place"} <= does, "the reading works"
    assert does == set(hold.GATES) | set(hold.NO_POWER)
    assert hold._looser("files.open", False, True) and not hold._looser("files.open", True, False)
    assert hold._looser("notes.place", "communal", "theo") and not hold._looser("notes.place", "theo", "communal")


def test_14_an_agent_switched_off_is_not_switched_on_again(world):
    save(world, voiceAgents=theo(world, enabled=False))
    h.write(world, voiceAgents=theo(world, enabled=None))
    assert ids() == {"field:theo:enabled"} and runtime.Config().agent_by_id("theo") is None


def test_15_nothing_hides_behind_a_long_value(world):
    h.write(world, mainExtraArgs=["--x"] * 60 + ["--the-one-that-matters"])
    assert waiting()[0]["now"].endswith("--the-one-that-matters")
    h.write(world, mainExtraArgs=["--" + "x" * 3000, "--the-one-that-matters"])
    assert waiting()[0]["now"].startswith("[")


# --- the shared list -----------------------------------------------------------------------------------

def test_an_entry_taken_off_the_shared_list_still_counts(world, follower):
    save(world, neverTouch=["~/Documents", "~/Pictures"])
    h.write(world, neverTouch=["~/Documents"])
    assert hold.shared(["~/Documents"]) == (["~/Documents", "~/Pictures"], ["~/Pictures"])
    look(follower)
    assert ids() == {"never"} and hold.shared(["~/Documents"])[1] == ["~/Pictures"]
    assert undo()["write"] == {"neverTouch": ["~/Documents", "~/Pictures"]}
    assert confirm()["ok"] and hold.shared(["~/Documents"]) == (["~/Documents"], [])
    assert hold.shared("x") == (None, [])


# --- the notice ---------------------------------------------------------------------------------------

def test_one_notice_for_a_burst_in_fixed_words_and_not_over_a_lock_screen(world, follower):
    follower.daemon.locked = True
    h.write(world, desktopTools=True, browserTools=True, permissions={"claude": "trusted"})
    look(follower)
    assert follower.shown == []
    follower.daemon.locked = False
    look(follower)
    assert follower.shown == [hold.NOTICE]
    h.write(world, crewLinks=[LINK])
    look(follower)
    assert follower.shown == [hold.NOTICE] * 2


def test_a_lock_state_nobody_knows_is_a_locked_screen(world, follower):
    follower.daemon = object()
    h.write(world, desktopTools=True)
    look(follower)
    assert follower.shown == []


def test_a_revoked_approval_does_not_come_back_with_its_entry(world):
    e = approve(world, "file-agent")
    assert hold.forget("file-agent") == ""
    h.write(world, appAgentApprovals=[e])
    assert launch(world, "file-agent").why == hold.WAITING


# --- what is covered -----------------------------------------------------------------------------------

#: Settings that give no agent any power, and why. A new setting belongs here
#: or in held_settings; this list is not where to put one to make a test pass.
HARMLESS = {
    "how it listens and hears": """phrase engine owwModel owwThresholdPct sherpaThresholdPct
        wakeCrossCheck wakeBothAgree shortNameBoostPct crossCheckMinMs crossCheckMaxMs
        wakeAlsoSounds crossCheckEngines crossCheckTrailingWords crossCheckWhisperHint
        fullStopAnytime leadInMs trailingSilenceMs quickEndMs minUtteranceMs maxUtteranceMs
        micThresholdDb adaptiveGate gateMarginDb gateRiseTenths gateFallTenths echoTailMs
        refractoryMs wakeConfidence wakeConfidencePct model livePartials bargeIn bargeOnHeadset
        bargeFactor useVerifier conversationMode yieldToRecorders followUpMs openMicIdleMin
        openMicAddressedOnly openMicAuto commandsInSentences""",
    "what is shown and said": """speakReplies chimes hud hudLingerMs hudSize hudKeepReply
        hudPosition hudMonitor hudTextSize hudLayout narration narrationSilenceS voice voiceSpeed
        agentsPanel mainName mainSpeakWhenDone crewTeams""",
    "what Agent Voice keeps, not what an agent may read of it": """keepHistory saveChats
        chatRetention chatSummaries logSpeech keepStats""",
    "which model, and how long it may take": """agentModels agentEfforts endpointModel
        endpointTimeoutS endpointHistoryTurns mainResume mainIdleTimeoutS mainWorkTimeoutS""",
    "words an agent is told, as its own folder's are": "agentInstructions",
    "a grouping that gives and denies nothing": "communalSkills",
    "which program answers; the level is kept for each program": "mainProgram",
}
HARMLESS_FIELDS = {
    "who it is": "id name label listen",
    "how it sounds": "voice speed narration speakWhenDone",
    "which model, and how long it may take": """model effort endpointModel endpointTimeoutS
        endpointHistoryTurns resume idleTimeoutS workTimeoutS""",
    "words an agent is told, as its own folder's are": "instructions",
}


def _all(table):
    return {k for v in table.values() for k in v.split()}


def test_every_setting_is_held_or_named_harmless():
    harmless = _all(HARMLESS)
    assert not harmless & held_settings.GUARDED
    assert set(runtime.DEFAULTS) - harmless - held_settings.GUARDED == set(), \
        "does it let an agent do more? then held_settings, with a test; else HARMLESS, with why"
    assert harmless | held_settings.GUARDED <= set(runtime.DEFAULTS), "gone, or misspelt"


def test_every_field_of_an_agent_is_held_or_named_harmless():
    """Read out of the code that cleans an entry, so a field added there
    cannot be missed."""
    import ast
    import inspect
    import textwrap
    tree = ast.parse(textwrap.dedent(inspect.getsource(runtime.Config._agents)))
    read = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Call):
            f, args = n.func, n.args
            if isinstance(f, ast.Attribute) and f.attr == "get" and isinstance(f.value, ast.Name) \
                    and f.value.id == "entry" and isinstance(args[0], ast.Constant):
                read.add(args[0].value)
            elif isinstance(f, ast.Name) and len(args) == 2 and isinstance(args[0], ast.Name) \
                    and args[0].id == "entry" and isinstance(args[1], ast.Constant):
                read.add(args[1].value)
    assert {"level", "tools", "projectDir", "collaboration"} <= read, "the reading works"
    harmless = _all(HARMLESS_FIELDS)
    assert not harmless & held_settings.GUARDED_FIELDS
    assert read - harmless - held_settings.GUARDED_FIELDS == set()


def test_the_store_announces_exactly_what_is_held():
    import re
    from pathlib import Path
    src = (Path(__file__).resolve().parent.parent / "ui" / "SettingsStore.qml").read_text()
    names = re.search(r"readonly property var guarded: \[(.*?)\]", src, re.S).group(1)
    assert set(re.findall(r'"(\w+)"', names)) == held_settings.GUARDED
