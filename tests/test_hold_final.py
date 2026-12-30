"""Hold and show: what the final rules review found (2026-12-29). Each test was
red before its fix; the names are the review's own (H2 to H9, A6)."""
from __future__ import annotations

import json
import os

import app2help as h
import holdhelp
import pytest
from holdhelp import approve, confirm, ids, page, save, spec, theo, undo, waiting

import held_settings
import hold
import permission_hook
import runtime

HOLD_IS_REAL = True
AGENT = "file-agent"
SECRET = "mcp:secret"
ON = "on:" + "a" * 32


@pytest.fixture
def world(tmp_path, monkeypatch):
    w = holdhelp.make(tmp_path, monkeypatch)
    yield w
    try:
        os.chmod(hold.folder(), 0o700)
    except OSError:
        pass


def looks(times=3):
    f = hold._Follower()
    for _ in range(times):
        f.look()
    return f


# --- H3: an entry that can be read two ways -------------------------------------------------

@pytest.mark.parametrize("how", ["a space before the id", "a second entry", "a bad name first"])
def test_h3_an_agent_that_was_off_stays_off_however_its_entry_is_written(world, how):
    save(world, sharedTools={SECRET: ON},
         voiceAgents=theo(world, enabled=False, tools={SECRET: "off"}))
    looks()
    assert waiting() == [] and spec("theo") is None
    on = theo(world, enabled=True)
    h.write(world, voiceAgents={"a space before the id": [{**on[0], "id": " theo"}],
                                "a second entry": [on[0], {**on[0], "name": "leo"}],
                                "a bad name first": [{"name": "!!", "id": "theo"}, on[0]]}[how])
    c = runtime.Config()
    assert c.agents() == [] and c.agent_by_id("theo") is None
    own, shared = c.tool_switches("theo")
    assert {**shared, **own}[SECRET] == "off"


def test_h3_settings_that_cannot_be_worked_out_leave_no_skill_on():
    got = held_settings.nothing({"mainSkillsOff": [], "voiceAgents": [{"id": "theo", "enabled": True}]})
    assert runtime.skills_off_choice(got["mainSkillsOff"]) is None
    assert got["voiceAgents"][0]["enabled"] is False


# --- H4: an announcement nobody checked, with Agent Voice off ------------------------------------------

def test_h4_no_command_takes_a_limit_off_the_record(world):
    save(world, voiceAgents=theo(world, enabled=False, notesWrite="deny", level="edits"),
         crewQuarantine=["theo", "organizer"])
    looks()
    kept = hold.load()["grants"]
    for who in ("theo", "organizer"):
        hold.narrowed(json.dumps({"op": "about-to", "key": "voiceAgents",
                                  "was": [{"name": who, "id": who}], "now": []}))
    now = hold.load()["grants"]
    assert {i: now.get(i) for i in ("quarantine:theo", "quarantine:organizer", "field:theo:enabled",
                                    "field:theo:notesWrite")} == {
        "quarantine:theo": True, "quarantine:organizer": True, "field:theo:enabled": False,
        "field:theo:notesWrite": "deny"}
    assert "level:theo" in kept and "level:theo" not in now, "what it takes away is taken"
    h.write(world, voiceAgents=theo(world, enabled=True), crewQuarantine=[])
    c = runtime.Config()
    assert c.quarantined() == {"theo", "organizer"} and c.agents() == []


def test_h4_an_agent_removed_on_the_page_stays_quarantined_until_that_list_says_so(world):
    before = world.values["voiceAgents"]
    save(world, crewQuarantine=["theo"])
    save(world, voiceAgents=[])
    assert "quarantine:theo" in hold.load()["grants"] and "agent:theo" not in hold.load()["grants"]
    save(world, crewQuarantine=[], voiceAgents=before)
    assert hold.load()["grants"].get("quarantine:theo") is None and waiting() == []


# --- H6: the shared list, when it can't be told -------------------------------------------------------

@pytest.mark.parametrize("how", ["a wrong mode", "damaged", "set aside"])
def test_h6_an_emptied_list_is_not_empty_while_the_record_cannot_be_used(world, how):
    save(world, neverTouch=["~/Documents/taxes"])
    looks()
    h.write(world, neverTouch=[])
    assert runtime.Config().never_touch() == (["~/Documents/taxes"], "")
    f = hold.folder() / "record.json"
    os.chmod(f, 0o644) if how == "a wrong mode" else f.write_text("{")
    if how == "set aside":
        looks()
        assert not f.exists()
    got, why = runtime.Config().never_touch()
    assert got == [] and why
    assert permission_hook.shared_refusal("Read", {"file_path": str(world.home / "x")}, "/")
    if how == "set aside":              # until the person has confirmed again
        assert confirm()["ok"] and runtime.Config().never_touch() == ([], "")


@pytest.mark.parametrize("tool, args", [
    ("Read", {"file_path": "{p}"}), ("Bash", {"command": "cat {p}"}), ("Monitor", {"command": "cat {p}"}),
    ("SomethingNew", {"file_path": "{p}"}), ("SomethingNew", {"what": "{p}"})])
def test_h6_a_list_that_cannot_be_read_refuses_whatever_names_a_place(world, tool, args):
    p = str(world.home / "Documents/taxes/w2.txt")
    args = {k: v.format(p=p) for k, v in args.items()}
    assert permission_hook.shared_refusal(tool, args, str(world.home)) == ""
    h.write(world, neverTouch="bad")
    assert "can't be used" in permission_hook.shared_refusal(tool, args, str(world.home))
    assert permission_hook.shared_refusal("WebSearch", {"query": "x"}, str(world.home)) == ""


# --- H7: an entry with nothing but its id ----------------------------------------------------------------

POWER = {"permissions": {"claude": "trusted"}, "desktopTools": True}


def test_h7_everything_set_back_to_its_default_lowers_the_record(world):
    save(world, **POWER)
    looks()                                     # the write has come
    assert runtime.Config().level_for("claude") == "trusted"
    kept = dict(world.values)
    world.values.clear()
    h.write(world)
    looks()
    assert "level:main:claude" not in hold.load()["grants"]
    h.write(world, **kept)
    c = runtime.Config()
    assert c.level_for("claude") == "ask" and c.tools_for("main")["desktop"] is False


def test_h7_the_toml_alone_is_followed_too_and_a_missing_entry_is_not(world, monkeypatch, tmp_path):
    toml = tmp_path / "agentvoice.toml"
    monkeypatch.setattr(runtime, "config_toml", lambda: toml)
    save(world, **POWER)
    world.shell.write_text(json.dumps({"bar": {"layout": {"right": []}}}))
    toml.write_text("[ui]\nhud = true\n")
    looks()
    assert "level:main:claude" in hold.load()["grants"], "off the bar for a moment"
    world.shell.unlink()
    looks()
    assert "level:main:claude" not in hold.load()["grants"]
