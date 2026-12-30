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
