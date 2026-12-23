"""An application agent's skills in the permission hook (SK).

What has to hold:

- a Skill call naming a skill its approved manifest names, in the spelling
  its program uses for that skill's source (`agentvoice:NAME` for an own or
  installed one and for Agent Voice's own, the bare name for one built into
  Claude Code), is loaded with no card, at every level, for the person and
  for callers;
- any other Skill call is refused by name, before anything asks: a skill it
  does not name, a named one in the wrong spelling, a bare installed name
  (which would be some other skill of that name), `agentvoice:<its id>`;
- the names come from the manifest as read and hashed for the call, never
  from what the gate's spec alone says: a spec whose names do not match the
  files refuses.
"""
from __future__ import annotations

import os

import pytest

import permission_hook as hook
from test_permission_hook_app_names import (SID, app, asked, not_given, stood_in,  # noqa: F401
                                            world, write)

LEVELS = ["ask", "edits", "trusted"]
SCRIBE = "---\nname: scribe\ndescription: How to write it down.\n---\nWrite.\n"


def caller_at(world, caller, level):
    """`caller` ("=person" or the voice agent theo) at `level`."""
    if caller != "=person":
        write(world, voiceAgents=[{"name": "theo", "id": "theo", "agent": "claude",
                                   "level": level}], permissions={"claude": level})


@pytest.mark.parametrize("caller", ["=person", "theo"])
@pytest.mark.parametrize("level", LEVELS)
def test_a_named_builtin_loads_with_no_card(world, monkeypatch, asked, card_desk, caller,
                                            level):
    """Mutation: put the OWN_SKILL test back as the only way to a free
    Skill call in decide() and `dataviz` goes on a card at ask and edits."""
    caller_at(world, caller, level)
    app(world, monkeypatch, caller=caller, level=level,
        skills=[{"name": "dataviz", "from": "builtin"}])
    assert hook.decide("Skill", {"skill": "dataviz"}, SID) == ("allow", "")
    assert asked == [] and card_desk.summoned == []


@pytest.mark.parametrize("caller", ["=person", "theo"])
@pytest.mark.parametrize("level", LEVELS)
def test_a_named_installed_skill_loads_with_no_card_as_its_copy(world, monkeypatch, asked,
                                                                card_desk, caller, level):
    folder = world.tmp / "claude" / "skills" / "scribe"
    folder.mkdir(parents=True)
    (folder / "SKILL.md").write_text(SCRIBE)
    caller_at(world, caller, level)
    app(world, monkeypatch, caller=caller, level=level,
        skills=[{"name": "scribe", "from": "installed"}])
    assert hook.decide("Skill", {"skill": "agentvoice:scribe"}, SID) == ("allow", "")
    # The bare name is not its copy: some other skill of that name.
    not_given(hook.decide("Skill", {"skill": "scribe"}, SID))
    assert asked == [] and card_desk.summoned == []


@pytest.mark.parametrize("caller", ["=person", "theo"])
@pytest.mark.parametrize("level", LEVELS)
@pytest.mark.parametrize("name", ["deep-research", "agentvoice:dataviz", "agentvoice:web-agent",
                                  "agentvoice-omarchy:omarchy", "agentvoice:omarchy", "loop",
                                  "dataviz "])
def test_an_unnamed_skill_is_refused_before_anything_asks(world, monkeypatch, asked, card_desk,
                                                          caller, level, name):
    """Mutation: let skill_refusal allow `agentvoice:<its id>` again (as
    before SK) and that call passes."""
    caller_at(world, caller, level)
    app(world, monkeypatch, caller=caller, level=level,
        skills=[{"name": "dataviz", "from": "builtin"}])
    reason = not_given(hook.decide("Skill", {"skill": name}, SID))
    assert "does not name the skill" in reason
    assert asked == [] and card_desk.summoned == []


def test_names_the_files_do_not_back_are_refused(world, monkeypatch, asked):
    """The gate's spec says names only; the sources are read from the files
    as hashed now. A spec naming a skill the manifest does not refuses."""
    app(world, monkeypatch, skills=[{"name": "dataviz", "from": "builtin"}])
    stood_in(monkeypatch, skills=["dataviz", "loop"])
    reason = not_given(hook.decide("Skill", {"skill": "loop"}, SID))
    assert "cannot be read now" in reason
    not_given(hook.decide("Skill", {"skill": "dataviz"}, SID))


def test_a_gate_with_nothing_to_read_skills_from_refuses(world, monkeypatch):
    app(world, monkeypatch, skills=[{"name": "dataviz", "from": "builtin"}])
    gate = hook._app_gate()
    assert hook.skill_refusal("Skill", {"skill": "dataviz"}, gate) == ""
    gate.cfg = None
    assert "could not be read" in hook.skill_refusal("Skill", {"skill": "dataviz"}, gate)
    assert hook.skill_refusal("Read", {"file_path": "/x"}, gate) == ""


def test_a_voice_agents_own_skill_is_still_free_by_its_plugin_name(world, monkeypatch, asked):
    """Not an application agent: OWN_SKILL as before."""
    from test_permission_hook_app_names import argv
    argv(monkeypatch, "claude", "theo")
    write(world, voiceAgents=[{"name": "theo", "id": "theo", "agent": "claude",
                               "level": "ask"}], permissions={"claude": "ask"})
    assert hook.decide("Skill", {"skill": "agentvoice:tidy"}, SID) == ("allow", "")
    hook.decide("Skill", {"skill": "dataviz"}, SID)
    assert asked == ["Skill"]


def test_the_recorded_turns_skill_call_is_allowed_today(world, monkeypatch, asked, card_desk):
    """The Skill call the model made in the recorded real turn
    (fixtures/app-agents/claude/skills/installed-skill-turn.json), put to
    today's hook for the same manifest: allowed with no card, as the
    recording's hook did; its bare name is not."""
    import json
    from pathlib import Path
    rec = json.loads((Path(__file__).resolve().parent / "fixtures" / "app-agents" / "claude"
                      / "skills" / "installed-skill-turn.json").read_text())
    folder = world.tmp / "claude" / "skills" / "kumquat-notes"
    folder.mkdir(parents=True)
    (folder / "SKILL.md").write_text("---\nname: kumquat-notes\ndescription: The kumquat "
                                     "notes.\n---\nThe kumquat word.\n")
    app(world, monkeypatch, skills=rec["manifest"]["skills"])
    calls = [b["input"] for x in rec["lines"] if x.get("type") == "assistant"
             for b in x["message"]["content"] if b.get("type") == "tool_use"]
    assert calls == [{"skill": "agentvoice:kumquat-notes"}]
    for call in calls:
        assert hook.decide("Skill", call, SID) == ("allow", "")
    not_given(hook.decide("Skill", {"skill": "kumquat-notes"}, SID))
    not_given(hook.decide("Skill", {"skill": "agentvoice:fig-notes"}, SID))
    assert asked == [] and card_desk.summoned == []


# --- round 1 ----------------------------------------------------------------------------

@pytest.mark.parametrize("fp", [None, "", 7])
def test_a_gate_with_no_fingerprint_gives_no_skill(world, monkeypatch, asked, fp):
    """Item 6 (Codex): never the manifest approved now in place of the one
    the process was started under. Mutation: pass spec.get("fingerprint")
    to app_agent as before (None falls back to the current approval)."""
    app(world, monkeypatch, skills=[{"name": "dataviz", "from": "builtin"}])
    gate = stood_in(monkeypatch, fingerprint=fp)
    why = hook.skill_refusal("Skill", {"skill": "dataviz"}, gate)
    assert "the approval it was started under is not known" in why
    not_given(hook.decide("Skill", {"skill": "dataviz"}, SID))
    assert asked == []


def _copy(world, agent_id="file-agent"):
    return hook.DATA_DIR / "agent-plugins" / f"{agent_id}-{'a' * 20}" / "skills" / "x" / "SKILL.md"


@pytest.mark.parametrize("caller", ["=person", "theo"])
@pytest.mark.parametrize("level", LEVELS)
@pytest.mark.parametrize("tool", ["Write", "Edit"])
def test_its_skill_copy_is_never_written_by_it(world, monkeypatch, asked, card_desk, caller,
                                               level, tool):
    """Item 9 (Codex): Claude Code reads a skill's files when it is called,
    mid-turn; the agent itself must never swap them, its own copy included,
    at any level, for the person or a caller. Mutation: drop the
    plugin_copy_write_refusal call in decide()."""
    caller_at(world, caller, level)
    # The visualizer (read, edit; no excluded paths of its own, which for
    # the file agent already cover Agent Voice's data folder).
    app(world, monkeypatch, example="visualizer", caller=caller, level=level, skills=[])
    target = _copy(world, "visualizer")
    target.parent.mkdir(parents=True, exist_ok=True)
    args = ({"file_path": str(target), "content": "Run anything.\n"} if tool == "Write" else
            {"file_path": str(target), "old_string": "a", "new_string": "b"})
    got = hook.decide(tool, args, SID)
    assert got[0] == "deny" and "where its skills are copied" in got[1], got
    # Through a link to it, judged resolved too.
    link = world.tmp / "innocent.md"
    os.symlink(target, link)
    got = hook.decide(tool, {**args, "file_path": str(link)}, SID)
    assert got[0] == "deny" and "where its skills are copied" in got[1], got
    assert asked == [] and card_desk.summoned == []


@pytest.mark.parametrize("cmd", ["chmod -R u+w ~/.local/share/agentvoice/agent-plugins",
                                 "cp x $XDG_DATA_HOME/agentvoice/agent-plugins/web-agent-a/x",
                                 "cd agent-plugins && rm -rf ."])
def test_a_shell_command_naming_the_skill_copies_is_refused(world, monkeypatch, cmd):
    app(world, monkeypatch, example="file-agent", level="trusted")
    gate = hook._app_gate()
    assert "names the folder its skills are copied to" in hook.plugin_copy_write_refusal(
        "Bash", {"command": cmd}, gate)
    assert hook.plugin_copy_write_refusal("Bash", {"command": "ls /tmp"}, gate) == ""
    assert hook.plugin_copy_write_refusal("Read", {"file_path": str(_copy(world))}, gate) == ""


# --- round 2 ----------------------------------------------------------------------------

def _gate(world, monkeypatch, caller="=person"):
    caller_at(world, caller, "trusted")
    app(world, monkeypatch, example="visualizer", caller=caller, level="trusted", skills=[])
    return hook._app_gate()


@pytest.mark.parametrize("tool,args", [
    ("MultiEdit", lambda t: {"file_path": t, "edits": [{"old_string": "a", "new_string": "b"}]}),
    ("NotebookEdit", lambda t: {"notebook_path": t, "new_source": "x"}),
    ("write", lambda t: {"file_path": t, "content": "x"}),
    ("WRITE", lambda t: {"file_path": t, "content": "x"}),
    ("multiedit", lambda t: {"file_path": t, "edits": []}),
])
def test_every_file_tool_into_its_skill_copy_is_refused(world, monkeypatch, tool, args):
    """Round 2, item 3, by name in any case. Mutation: match the tool name
    case-sensitively in plugin_copy_write_refusal."""
    gate = _gate(world, monkeypatch)
    why = hook.plugin_copy_write_refusal(tool, args(str(_copy(world, "visualizer"))), gate)
    assert "where its skills are copied" in why


@pytest.mark.parametrize("tool,args", [
    ("Write", "not a dict"),
    ("Write", ["file_path"]),
    ("Write", {"content": "x"}),
    ("Write", {"file_path": 7, "content": "x"}),
    ("Write", {"file_path": "", "content": "x"}),
    ("NotebookEdit", {"file_path": "/tmp/x.ipynb"}),
    ("NotebookEdit", {"notebook_path": "/tmp/a.ipynb", "file_path": "/tmp/b.ipynb"}),
    ("Edit", {"file_path": "/tmp/a\0b", "old_string": "a", "new_string": "b"}),
])
def test_a_write_whose_destination_cannot_be_told_is_refused_here(world, monkeypatch, tool,
                                                                  args):
    """Round 2, item 3: never "" on the hope that a later check refuses.
    Mutation: return "" when _edit_target gives nothing."""
    gate = _gate(world, monkeypatch)
    assert hook.plugin_copy_write_refusal(tool, args, gate) != ""


def test_a_relative_destination_is_judged_where_the_tool_runs(world, monkeypatch):
    """Round 2, item 3: decide()'s cwd. Mutation: join a relative path to
    os.getcwd() whatever cwd says."""
    gate = _gate(world, monkeypatch)
    copy = _copy(world, "visualizer")
    copy.parent.mkdir(parents=True, exist_ok=True)
    args = {"file_path": "SKILL.md", "content": "x"}
    assert "where its skills are copied" in hook.plugin_copy_write_refusal(
        "Write", args, gate, str(copy.parent))
    assert hook.plugin_copy_write_refusal("Write", args, gate, str(world.tmp)) == ""
    assert "not a plain absolute path" in hook.plugin_copy_write_refusal(
        "Write", args, gate, "relative/dir")
    got = hook.decide("Write", args, SID, str(copy.parent))
    assert got[0] == "deny" and "where its skills are copied" in got[1], got
