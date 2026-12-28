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
    assert [(c["id"], c["stops"], c["now"]) for c in waiting()] == \
        [("app:file-agent", True, "Trusted")]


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
    assert not page("about-to", key="appAgentApprovals", was=[],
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
    assert hold.load() is None


def test_a_yes_to_something_else_than_was_drawn_is_stale(world):
    h.write(world, permissions={"claude": "edits"}, desktopTools=True)
    grants = [{"id": r["id"], "digest": r["digest"]} for r in waiting()]
    h.write(world, permissions={"claude": "trusted"})
    assert page("confirm", grants=grants)["code"] == "stale" and hold.load() is None
    assert page("undo", grants=grants)["code"] == "stale"


@pytest.mark.parametrize("bad", [
    b"", b"[]", b"{", b'{"op": "confirm"}', b'{"op": "confirm", "grants": []}',
    b'{"op": ["confirm"], "grants": []}', b'{"op": "confirm", "grants": [{"id": 1, "digest": "x"}]}',
    b'{"op": "about-to", "key": "hud", "was": null, "now": true}',
    b'{"op": "about-to", "key": "neverTouch", "was": [], "now": "x"}', b"\xff",
    b'{"op": "undo", "op": "confirm", "grants": []}'])
def test_a_request_that_cannot_be_read_does_nothing(world, bad):
    assert hold.request(bad, "page")["code"] == "bad-value" and hold.load() is None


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
    assert page("about-to", key="appAgentApprovals", was=[e], now=[{**e, "at": "2027-01-01T00:00:00Z"}])["ok"]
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
    assert ids() == {"app:file-agent", "level:theo", "level:main:claude", "link:theo>main",
                     "tool:*:desktop"}
    assert confirm()["ok"] and waiting() == [] and launch(world, "file-agent").why == ""


def test_a_fault_in_the_check_closes(world, monkeypatch):
    full(world)
    approve(world, "file-agent")

    def broken(*a):
        raise RuntimeError
    monkeypatch.setattr(held_settings, "count", broken)
    monkeypatch.setattr(hold, "_compare", broken)
    c = runtime.Config()
    assert c.agent_by_id("theo")["level"] == "ask" and c.crew_links() is None
    assert c.agent_by_id("theo")["tools"]["browser"] == "off"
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
    got = runtime.Config().agent_by_id("theo")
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
    top = held_report.top(runtime.Config(), True)
    assert top["state"] == "first" and top["limit"] == hold.LIMIT
    assert ids() == {"app:file-agent", "app:notes-helper", "level:theo", "tool:theo:desktop",
                     "level:main:claude", "link:theo>main"}
    assert runtime.Config().app_agents() == []
    assert confirm()["ok"]
    top = held_report.top(runtime.Config(), True)
    assert top["state"] == "ok" and top["changes"] == []
    assert len(runtime.Config().app_agents()) == 2


def test_default_settings_hold_nothing(world):
    assert held_settings.held(dict(runtime.DEFAULTS), {}) == {}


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
    "who it is": "id name label enabled listen",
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
