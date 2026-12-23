"""An `installed` skill reaching a Claude Code application agent, recorded
(SK) and replayed.

tests/fixtures/app-agents/claude/skills/installed-skill-turn.json is one
real turn (model haiku, recorded with
bench/app-agents/record-skill-turn.sh; it says when and on which version): the
init lists exactly `agentvoice:kumquat-notes`, the model calls the Skill tool
with that name, the hook allows it with no card, the CLI serves the skill
from the agent's plugin folder, and the reply is the skill's control word.
Its tests are at the end of this file; the hook's answer to the recorded call
is replayed in tests/test_permission_hook_app_skills.py.

tests/fixtures/app-agents/claude/skills/installed-skill-probe.json was made
by bench/app-agents/record-skill-turn.sh --probe:
the example web agent naming one `installed` skill (`kumquat-notes`, planted
in a scratch CLAUDE_CONFIG_DIR's skills folder beside `fig-notes`, which it
does not name), approved and launched for the person by the daemon's own
code. A probe has no sign-in and makes no model turn: the CLI prints its
init -- what it loaded -- and then finds it is not signed in. So it shows
the skill reaching the agent and nothing else loading; it does not show the
model calling it (the turn above does).

What it shows, and what is held here:

- the launch wrote the skill's approved files, and only those, into its
  plugin folder, and passed that folder with `--plugin-dir`, under
  `--setting-sources ""`, the bare names switched off;
- the init lists exactly `agentvoice:kumquat-notes`: not `fig-notes`, none
  of Claude Code's own (all switched off), not the bare `kumquat-notes`;
- today's init check passes that init for the same launch, and refuses it
  when the plugin folder is not the launch's own or the skill was not named.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import paths
from adapters.claude_code import ClaudeCode
from test_app_launch import adapter, approve, put, world  # noqa: F401
from test_app_support_claude_turns import scan

FIXTURE = (Path(__file__).resolve().parent / "fixtures" / "app-agents" / "claude" / "skills"
           / "installed-skill-probe.json")
TEXT = FIXTURE.read_text()
REC = json.loads(TEXT)
INIT = REC["init"]
SKILL = "kumquat-notes"


def overrides(argv) -> set:
    return set(json.loads(argv[argv.index("--settings") + 1]).get("skillOverrides", {}))


def launched(world, monkeypatch):
    """The same agent in this test's world: the skill planted where its
    Claude Code settings folder keeps skills, approved, its launch checked
    (which writes its plugin folder)."""
    monkeypatch.setattr(paths, "DATA_DIR", world.tmp / "own-data")
    src = world.claude / "skills" / SKILL
    (src / "refs").mkdir(parents=True)
    (src / "SKILL.md").write_text(
        f"---\nname: {SKILL}\ndescription: The kumquat notes. Use whenever you are asked for "
        f"the kumquat word.\n---\nThe kumquat word is BANANA-SK. Say it exactly.\n")
    (src / "refs" / "more.md").write_text("Nothing else is needed.\n")
    put(world, skills=REC["manifest"]["skills"], model=REC["manifest"]["model"])
    agent = approve(world)
    a = adapter(world, agent)
    assert a._app_ready() is False
    return a


def init_for(a) -> dict:
    """The recorded init, its plugin folder this launch's own."""
    init = json.loads(json.dumps(INIT))
    for p in init["plugins"]:
        if p["name"] == "agentvoice":
            p["path"] = a.skill_dir
    return init


def test_the_recording_says_what_it_is_and_holds_nothing_private():
    assert REC["mode"] == "probe" and re.match(r"\d{4}-\d\d-\d\d, SK, claude ", REC["recorded"])
    assert REC["cli_version"] in REC["recorded"]
    assert REC["cli_version"] == INIT["claude_code_version"] == ClaudeCode.APP_RECORDED_CLI
    assert REC["result"]["terminal_reason"] == "api_error" and REC["skill_calls"] == []
    assert scan(TEXT) == []
    assert "credentials" not in TEXT and "BANANA-FIG" not in TEXT


def test_the_launch_carried_the_skill_in_its_plugin_folder_and_nothing_else():
    argv = REC["argv"]
    assert argv[argv.index("--setting-sources") + 1] == ""
    assert argv[argv.index("--plugin-dir") + 1].endswith("/agent-plugins/web-agent-<20 hex>")
    assert "Skill" in argv[argv.index("--tools") + 1].split(",")
    assert REC["plugin_files"] == [".claude-plugin/plugin.json", f"skills/{SKILL}/SKILL.md",
                                   f"skills/{SKILL}/refs/more.md"]
    assert REC["approved_files"] == ["SKILL.md", "refs/more.md"]
    off = overrides(argv)
    assert SKILL in off and f"agentvoice:{SKILL}" not in off
    # The skill planted beside it is not switched off by name (the launch
    # reads no skills folder: --setting-sources "") and did not load.
    assert "fig-notes" not in off and not any("fig-notes" in s for s in INIT["skills"])
    assert ClaudeCode.APP_PROGRAM_SKILLS <= off
    assert REC["env_added"]["CLAUDE_CODE_HARBOR_KITE"] == "0"


def test_the_init_lists_exactly_the_named_skill():
    assert INIT["skills"] == [f"agentvoice:{SKILL}"]
    assert f"agentvoice:{SKILL}" in INIT["slash_commands"]
    assert not {"fig-notes", SKILL} & set(INIT["skills"] + INIT["slash_commands"])
    [ours] = [p for p in INIT["plugins"] if p["path"] != "builtin"]
    assert ours["name"] == "agentvoice"
    assert REC["init_check"] == ""


def test_todays_launch_is_the_recorded_one(world, monkeypatch):
    """Mutation: in ClaudeCode._argv, take the bare names of copied skills
    out of the skills switched off (SkillDelivery.off without `bare`) and
    the recorded `kumquat-notes` is not in today's list."""
    a = launched(world, monkeypatch)
    argv = a._argv("", None)
    # The recording's daemon also switched off the scratch folder's native
    # skills by name (skillscan); this adapter was handed none.
    assert overrides(argv) == overrides(REC["argv"]) - {"fig-notes"}
    plugin = Path(a.skill_dir)
    assert sorted(str(p.relative_to(plugin)) for p in plugin.rglob("*") if p.is_file()) == \
        REC["plugin_files"]
    flags = [x for x in argv if x.startswith("--")]
    assert flags == [x for x in REC["argv"] if x.startswith("--")][:-1]   # less --include-hook-events


def test_replayed_todays_init_check_passes_it(world, monkeypatch):
    """Mutation: in agentfs._app_plugin_plan skip `installed` skills, and the
    launch has no plugin folder, so the recorded one is a plugin nobody
    approved."""
    a = launched(world, monkeypatch)
    assert a._init_refusal(init_for(a)) == ""


def test_replayed_it_is_refused_without_the_launchs_folder_or_the_name(world, monkeypatch):
    a = launched(world, monkeypatch)
    init = init_for(a)
    elsewhere = json.loads(json.dumps(init))
    for p in elsewhere["plugins"]:
        if p["name"] == "agentvoice":
            p["path"] = str(world.tmp / "someone-elses")
    assert "plugin nobody approved" in a._init_refusal(elsewhere)
    a.app_skills, a.app_skill_sources = (), {}
    assert "skill nobody approved" in a._init_refusal(init)


# --- the real turn ---------------------------------------------------------------------

TURN_FIXTURE = FIXTURE.with_name("installed-skill-turn.json")
TURN_TEXT = TURN_FIXTURE.read_text()
TURN = json.loads(TURN_TEXT)
WORD = "BANANA-SK"


def blocks(kind, role):
    return [b for x in TURN["lines"] if x.get("type") == role
            for b in (x.get("message") or {}).get("content", []) or []
            if isinstance(b, dict) and b.get("type") == kind]


def test_the_turn_says_what_it_is_and_holds_nothing_private():
    assert TURN["mode"] == "turn"
    assert re.match(r"\d{4}-\d\d-\d\d, SK, claude [\d.]+ \(model haiku\), one real turn",
                    TURN["recorded"])
    assert TURN["cli_version"] == TURN["init"]["claude_code_version"] == \
        ClaudeCode.APP_RECORDED_CLI
    assert TURN["init"]["model"].startswith("claude-haiku")
    assert scan(TURN_TEXT) == []
    assert "credentials" not in TURN_TEXT and "BANANA-FIG" not in TURN_TEXT
    [result] = [x for x in TURN["lines"] if x.get("type") == "result"]
    assert result["credential_expires_at"] == "<expiry>"


def test_the_turn_was_launched_as_the_probe_was():
    """The same launch, signed in: the same flags, the same skills off, the
    same plugin files."""
    assert [x for x in TURN["argv"] if x.startswith("--")] == \
        [x for x in REC["argv"] if x.startswith("--")]
    assert overrides(TURN["argv"]) == overrides(REC["argv"])
    assert TURN["plugin_files"] == REC["plugin_files"]
    assert TURN["approved_files"] == ["SKILL.md", "refs/more.md"]
    assert TURN["env_added"]["CLAUDE_CODE_HARBOR_KITE"] == "0"


def test_the_turns_init_lists_exactly_the_named_skill():
    init = TURN["init"]
    assert init["skills"] == [f"agentvoice:{SKILL}"]
    assert not {"fig-notes", SKILL} & set(init["skills"] + init["slash_commands"])
    assert [p["name"] for p in init["plugins"] if p["path"] != "builtin"] == ["agentvoice"]
    assert TURN["init_check"] == ""


def test_the_model_called_the_skill_by_its_plugin_name_and_it_was_given():
    uses = blocks("tool_use", "assistant")
    assert [(u["name"], u["input"]) for u in uses] == [("Skill", {"skill": f"agentvoice:{SKILL}"})]
    assert TURN["skill_calls"] == [f"agentvoice:{SKILL}"]
    # The hook ran on it and allowed it, with no card.
    assert [h["name"] for h in TURN["hooks"]] == ["PreToolUse:Skill"] * 2
    allowed = json.loads(TURN["hooks"][1]["output"])["hookSpecificOutput"]
    assert allowed["permissionDecision"] == "allow"
    [launched_] = blocks("tool_result", "user")
    assert launched_["content"] == f"Launching skill: agentvoice:{SKILL}"
    # The CLI served it from the agent's plugin folder: the approved bytes.
    served = [b["text"] for b in blocks("text", "user") if "Base directory" in b["text"]]
    assert len(served) == 1
    assert f"/agent-plugins/web-agent-<20 hex>/skills/{SKILL}" in served[0]
    assert f"The kumquat word is {WORD}." in served[0]
    assert TURN["reply"].strip() == WORD and TURN["word_said"]
    assert TURN["result"] == {"subtype": "success", "is_error": False, "num_turns": 3,
                              "permission_denials": [], "terminal_reason": "completed"}


def test_replayed_todays_init_check_passes_the_turns_init(world, monkeypatch):
    a = launched(world, monkeypatch)
    init = json.loads(json.dumps(TURN["init"]))
    for p in init["plugins"]:
        if p["name"] == "agentvoice":
            p["path"] = a.skill_dir
    assert a._init_refusal(init) == ""
    assert overrides(a._argv("", None)) == overrides(TURN["argv"]) - {"fig-notes"}
