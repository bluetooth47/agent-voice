"""Declared changes and the card that names both (E2b, G1 items 4, 12, 13, 15).

What has to hold (frozen 2026-12-19):

- with a caller that is not the person, a change the manifest does not
  declare is refused at every level, before the grant, the orders guard and
  the level -- so Trusted through Trusted does not allow it first, and it is
  never put on a card;
- a declared change goes on to the level: a card naming both at an
  effective Ask, silent at Edits and Trusted (item 12's tables);
- a declared edit path must match as written and resolved, `*` and `**`
  never match a dot name, and a match that makes something run is never
  silent (the person is asked, a caller refused);
- a shell command with a caller is a card every time if the manifest
  declares `shell`, and refused if it does not;
- notes writes, the acting desktop and browser tools and a found server's
  calls are changes; reads, the web, a clipboard read and loading a skill
  are not; any tool not sorted is refused for a called agent;
- the card's chain comes from the caller word ("for Theo, for you"), never
  from an origin file, and the audit line names the caller ("you" for the
  person).

Every manifest is a scratch copy of tests/fixtures/app-agents/v1, the settings
a scratch shell.json, the key a fixed test key; cards go to the in-process
desk conftest installs.
"""
from __future__ import annotations

import io
import json
import os
import shutil
import sys
import types
from pathlib import Path

import pytest

import appagents
import audit
import cardhelp
import cards
import collab
import permission_hook as hook
import runtime
import tooldetect


#: What is behind the refusal of both tools by name.
pytestmark = pytest.mark.usefixtures("searches_judged")

ROOT = Path(__file__).resolve().parent.parent
EXAMPLES = ROOT / "tests" / "fixtures" / "app-agents" / "v1"
KEY = b"k" * 32
AT = "2026-12-19T10:00:00Z"
PLUGIN = runtime.PLUGIN_ID
SID = "97c52faa-f737-43a3-83db-1ef0a1d86245"
CREW = "mcp__agentvoice-crew__"
DESKTOP = "mcp__agentvoice-desktop__"
BROWSER = "mcp__claude-in-chrome__"
LEVELS = ("ask", "edits", "trusted")


# --- the world ------------------------------------------------------------------

@pytest.fixture(autouse=True)
def world(tmp_path, monkeypatch):
    """A scratch home, settings file, manifests folder and Claude Code
    folder, the fixed key, a scratch grants folder; the voice agent theo
    ("Theo") is the caller in most of these."""
    home = tmp_path / "home"
    for sub in ("Documents", "Pictures/agent-visuals", "p"):
        (home / sub).mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))
    claude = tmp_path / "claude"
    (claude / "skills" / "sample-design").mkdir(parents=True)
    (claude / "skills" / "sample-design" / "SKILL.md").write_text("---\nname: d\n---\n")
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(claude))
    root = tmp_path / "config" / "agentvoice" / "app-agents"
    root.mkdir(parents=True)
    monkeypatch.setattr(runtime, "app_agents_dir", lambda: root)
    monkeypatch.setattr(appagents, "manifests_dir", lambda: root)
    monkeypatch.setattr(runtime, "_fingerprint_key", lambda: KEY)
    monkeypatch.setattr(tooldetect, "tool_key", lambda: KEY)
    shell = tmp_path / "shell.json"
    monkeypatch.setattr(runtime, "SHELL_JSON", shell)
    monkeypatch.setattr(hook, "GRANTS", tmp_path / "grants")
    monkeypatch.setattr(hook, "TIMEOUT", 0.3)
    w = types.SimpleNamespace(home=home, root=root, shell=shell, tmp=tmp_path, values={})
    write(w, voiceAgents=[{"name": "theo", "id": "theo", "label": "Theo", "agent": "claude",
                           "level": "ask"}],
          permissions={"claude": "trusted"}, mainName="Hazel")
    argv(monkeypatch)
    return w


# Both of E3b's layers -- the tool's name against the manifest and its
# excluded paths -- are stood aside in this file, and are tested in their own
# files: tests/test_permission_hook_app_names.py and
# tests/test_permission_hook_app_exclusions.py (which also hold where each
# sits in decide()). So is the skill check (SK: which skills a manifest
# names), tested in tests/test_permission_hook_app_skills.py.
@pytest.fixture(autouse=True)
def _later_layers_aside(monkeypatch):
    """The examples here are used for what they declare, not for which
    tools or skills they name or which paths they exclude."""
    monkeypatch.setattr(hook, "tool_name_refusal", lambda *a, **k: "")
    monkeypatch.setattr(hook, "skill_refusal", lambda *a, **k: "")
    monkeypatch.setattr(hook, "exclusion_refusal", lambda *a, **k: "")


def write(w, **values):
    w.values.update(values)
    entry = {"id": PLUGIN, **w.values}
    w.shell.write_text(json.dumps({"bar": {"layout": {"right": [entry]}}}))


def theo(w, **fields):
    agents = [dict(a) for a in w.values["voiceAgents"]]
    agents[0].update(fields)
    write(w, voiceAgents=agents)


def argv(monkeypatch, *words):
    monkeypatch.setattr(sys, "argv", ["permission_hook.py", *words])


def put(w, agent_id, example, **changes):
    folder = w.root / agent_id
    shutil.copytree(EXAMPLES / example, folder)
    m = json.loads((folder / "manifest.json").read_text())
    m.update(changes)
    (folder / "manifest.json").write_text(json.dumps(m))
    return folder


def approve(w, agent_id):
    agent = runtime.Config().app_view().listing.get(agent_id)
    assert agent is not None and agent.ok, agent and agent.problems
    entry = {"id": agent.id, "fingerprint": agent.fingerprint, "parts": agent.parts,
             "approved": agent.manifest, "level": agent.manifest["level"], "listen": True,
             "program": "", "model": "", "effort": "", "at": AT}
    others = [e for e in w.values.get("appAgentApprovals", []) if e.get("id") != agent_id]
    write(w, appAgentApprovals=others + [entry])
    return agent.fingerprint


def file_agent(w, monkeypatch, caller="theo", level="edits"):
    """The file agent (declares editing ~/Documents/INDEX.md), approved at
    `level`, and this process launched as it for `caller`."""
    put(w, "file-agent", "file-agent", level=level)
    fp = approve(w, "file-agent")
    argv(monkeypatch, "claude", "file-agent", caller, fp)
    return fp


def visualizer(w, monkeypatch, caller="theo", level="edits", tools=("read", "edit"),
               changes=(), **more):
    """The visualizer (declares writing in ~/Pictures/agent-visuals/), with
    more tools and declared changes when given."""
    base = [{"tool": "edit", "paths": ["~/Pictures/agent-visuals/**"],
             "what": "Writes picture files in ~/Pictures/agent-visuals."}]
    put(w, "visualizer", "visualizer", level=level, tools=list(tools),
        changes=base + list(changes), **more)
    fp = approve(w, "visualizer")
    argv(monkeypatch, "claude", "visualizer", caller, fp)
    return fp


@pytest.fixture
def asked(monkeypatch):
    """Every question the hook would put, recorded and answered "asked"."""
    seen = []

    def ask(tool, tool_input, note="", session="", announce=False):
        seen.append({"tool": tool, "note": note, "session": session})
        return "asked", note
    monkeypatch.setattr(hook, "_ask", ask)
    return seen


def index(w) -> str:
    return str(w.home / "Documents" / "INDEX.md")


def other(w) -> str:
    return str(w.home / "Documents" / "other.md")


# --- declared and undeclared, at every level --------------------------------------

@pytest.mark.parametrize("mine", LEVELS)
@pytest.mark.parametrize("theirs", LEVELS)
@pytest.mark.parametrize("tool", ["Write", "Edit", "MultiEdit"])
def test_a_declared_change_is_allowed_and_an_undeclared_one_refused(world, monkeypatch, asked,
                                                                    mine, theirs, tool):
    """Every pair of levels, Trusted through Trusted included (G1 items 4
    and 12): the declared INDEX.md edit goes on to the effective level, a
    card at Ask and silent above; any other write is refused, never asked."""
    file_agent(world, monkeypatch, level=mine)
    theo(world, level=theirs)
    effective = LEVELS[min(LEVELS.index(mine), LEVELS.index(theirs))]
    assert hook._settings()[0] == effective
    decision, _ = hook.decide(tool, {"file_path": index(world)}, SID)
    assert decision == ("asked" if effective == "ask" else "allow")
    before = len(asked)
    decision, reason = hook.decide(tool, {"file_path": other(world)}, SID)
    assert decision == "deny"
    assert reason.startswith("not declared:") and "theo asked for this" in reason
    assert len(asked) == before, "an undeclared change is never put on a card"


@pytest.mark.parametrize("caller", ["main", "theo"])
def test_the_main_agent_as_caller_is_held_the_same(world, monkeypatch, asked, caller):
    file_agent(world, monkeypatch, caller=caller, level="trusted")
    theo(world, level="trusted")
    write(world, permissions={"claude": "trusted"}, mainProgram="claude")
    assert hook.decide("Write", {"file_path": other(world)})[0] == "deny"
    assert hook.decide("Write", {"file_path": index(world)})[0] == "allow"
    assert asked == []


@pytest.mark.parametrize("level,declared,undeclared", [
    ("ask", "asked", "asked"),
    ("edits", "allow", "asked"),        # its declared paths are its "edits" scope
    ("trusted", "allow", "allow"),      # the person's Trusted agent, as any
])
def test_for_the_person_the_level_decides(world, monkeypatch, asked, level, declared,
                                          undeclared):
    """G1 item 4: no declared check without a caller; at Edits a declared
    path is silent for the person too, anything else is asked."""
    file_agent(world, monkeypatch, caller="=person", level=level)
    assert hook.decide("Write", {"file_path": index(world)})[0] == declared
    assert hook.decide("Write", {"file_path": other(world)})[0] == undeclared


def test_an_undeclared_write_into_the_orders_is_refused_not_asked(world, monkeypatch, asked):
    """Before the orders guard (G1 item 4): a called agent's write into the
    manifests folder or another agent's folder is refused outright. Since NCO
    another agent's folder is refused earlier still, as out of reach for any
    called agent, declared or not."""
    file_agent(world, monkeypatch, level="trusted")
    theo(world, level="trusted")
    for target, start in ((hook.CONFIG_DIR / "app-agents" / "file-agent" / "manifest.json",
                           "not declared:"),
                          (hook.AGENTS_DIR / "theo" / "instructions.md", "out of reach:"),
                          (hook._paths.SHELL_JSON, "not declared:")):
        decision, reason = hook.decide("Write", {"file_path": str(target)})
        assert decision == "deny" and reason.startswith(start), target
    assert asked == []


def test_a_closed_gate_is_a_refusal_here_too(world, monkeypatch):
    gate = hook.AppGate(refusal="closed for a test")
    assert hook.undeclared("Read", {"file_path": "/etc/hostname"}, gate) == "closed for a test"
    gate = hook.AppGate(spec=None, caller="theo", level="trusted")
    assert hook.undeclared("Read", {"file_path": "/etc/hostname"}, gate) != ""


def test_a_spec_whose_changes_cannot_be_read_refuses_every_change(world, monkeypatch):
    for changes in (None, "edit", {"tool": "edit"}, [["edit"]]):
        gate = hook.AppGate(spec={"changes": changes}, caller="theo", level="trusted")
        assert hook.undeclared("Write", {"file_path": index(world)}, gate) != "", changes
        assert hook.undeclared("Bash", {"command": "ls"}, gate) != "", changes
    # Reads are not changes, whatever the list says.
    gate = hook.AppGate(spec={"changes": None}, caller="theo", level="trusted")
    assert hook.undeclared("Read", {"file_path": index(world)}, gate) == ""


def test_a_check_that_raises_refuses(world, monkeypatch):
    file_agent(world, monkeypatch, level="trusted")
    theo(world, level="trusted")
    monkeypatch.setattr(hook, "change_kind", lambda *a: 1 / 0)
    decision, reason = hook.decide("Write", {"file_path": index(world)})
    assert decision == "deny" and "could not be checked" in reason


# --- what a declared edit path matches (G1 item 4) --------------------------------

def _past_the_check(monkeypatch, paths, caller="theo", level="edits"):
    """An application agent whose manifest declares `paths`, written past
    the check (E1a would refuse most of these): its gate is stood in."""
    spec = {"kind": "app", "id": "file-agent", "label": "File agent", "agent": "claude",
            "level": level, "notesWrite": "deny", "detected": {},
            "settings": {"why": "", "rev": 0, "values": {}, "rules": {}},
            "changes": [{"tool": "edit", "paths": list(paths), "what": "x"}]}
    gate = hook.AppGate(spec=spec, caller=caller, level=level, root=None,
                        cfg=runtime.Config())
    monkeypatch.setattr(hook, "_app_gate", lambda: gate)
    argv(monkeypatch, "claude", "file-agent", caller, "f" * 32)
    return gate


def test_a_declared_bashrc_is_asked_for_the_person_and_refused_for_a_caller(world, monkeypatch,
                                                                             asked):
    target = str(world.home / ".bashrc")
    _past_the_check(monkeypatch, ["~/.bashrc"], caller="=person")
    assert hook.decide("Write", {"file_path": target})[0] == "asked"
    _past_the_check(monkeypatch, ["~/.bashrc"], caller="theo")
    assert hook.decide("Write", {"file_path": target})[0] == "deny"


@pytest.mark.parametrize("pattern,rel", [
    ("~/bin/**", "bin/x"),                                  # on PATH: RUNS_CODE
    ("~/Projects/**", "Projects/site.git/hooks/pre-commit"),  # a bare repository
    ("~/config/**", "config/agentvoice/app-agents/x/manifest.json"),
])
def test_a_declared_path_that_runs_code_is_never_silent(world, monkeypatch, asked, pattern, rel,
                                                        tmp_path):
    """The rule by meaning again at the call, whatever the pattern said."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(world.home / "config"))
    target = str(world.home / rel)
    _past_the_check(monkeypatch, [pattern], caller="=person", level="edits")
    assert hook.decide("Write", {"file_path": target})[0] == "asked"
    _past_the_check(monkeypatch, [pattern], caller="theo", level="trusted")
    assert hook.decide("Write", {"file_path": target})[0] == "deny"
    assert hook.declared_edit({"changes": [{"tool": "edit", "paths": [pattern]}]}, target) != ""


def test_neither_wildcard_matches_a_dot_name(world, monkeypatch):
    spec = {"changes": [{"tool": "edit", "paths": ["~/Pictures/out/**", "~/Pictures/one/*"]}]}
    out = world.home / "Pictures" / "out"
    one = world.home / "Pictures" / "one"
    assert hook.declared_edit(spec, str(out / "a" / "b.png")) == ""
    assert hook.declared_edit(spec, str(one / "a.png")) == ""
    for bad in (out / ".envrc", out / ".git" / "hooks" / "pre-commit", out / "a" / ".x",
                one / ".hidden", one / "a" / "b.png"):
        assert hook.declared_edit(spec, str(bad)) != "", bad


def test_a_link_out_of_a_declared_folder_is_not_declared(world, monkeypatch, asked):
    out = world.home / "Pictures" / "out"
    out.mkdir(parents=True)
    (world.home / ".profile").write_text("")
    (out / "x").symlink_to(world.home / ".profile")
    (out / "y").symlink_to(world.home / ".config" / "systemd" / "user" / "evil.service")
    (out / "z").symlink_to(world.home / "Documents" / "INDEX.md")
    spec = {"changes": [{"tool": "edit", "paths": ["~/Pictures/out/**"]}]}
    for link in ("x", "y", "z"):
        assert hook.declared_edit(spec, str(out / link)) != "", link
    _past_the_check(monkeypatch, ["~/Pictures/out/**"], caller="theo", level="trusted")
    assert hook.decide("Write", {"file_path": str(out / "x")})[0] == "deny"
    assert hook.decide("Write", {"file_path": str(out / "plain.png")})[0] == "allow"


def test_a_hard_link_or_a_folder_is_not_a_declared_file(world):
    out = world.home / "Pictures" / "out"
    out.mkdir(parents=True)
    (world.home / ".profile").write_text("")
    os.link(world.home / ".profile", out / "twin")
    (out / "sub").mkdir()
    (out / "plain").write_text("")
    spec = {"changes": [{"tool": "edit", "paths": ["~/Pictures/out/**"]}]}
    assert hook.declared_edit(spec, str(out / "twin")) != ""
    assert hook.declared_edit(spec, str(out / "sub")) != ""
    assert hook.declared_edit(spec, str(out / "plain")) == ""


@pytest.mark.parametrize("target", [
    "", None, 7, "Documents/INDEX.md", "~/Documents/../Documents/INDEX.md",
    "{home}/Documents/../Documents/INDEX.md", "{home}/Documents/INDEX.md\0x",
    "~root/Documents/INDEX.md",
])
def test_a_target_that_is_not_plain_is_not_declared(world, target):
    spec = {"changes": [{"tool": "edit", "paths": ["~/Documents/INDEX.md"]}]}
    if isinstance(target, str):
        target = target.replace("{home}", str(world.home))
    assert hook.declared_edit(spec, target) != ""


def test_tilde_and_home_both_name_the_declared_file(world):
    spec = {"changes": [{"tool": "edit", "paths": ["~/Documents/INDEX.md"]}]}
    assert hook.declared_edit(spec, "~/Documents/INDEX.md") == ""
    assert hook.declared_edit(spec, index(world)) == ""


def test_a_write_with_no_target_from_a_called_agent_is_refused(world, monkeypatch, asked):
    file_agent(world, monkeypatch, level="trusted")
    theo(world, level="trusted")
    gate = hook._app_gate()
    for args in ({}, {"file_path": ""}, {"file_path": 3},
                 {"file_path": index(world), "notebook_path": other(world)}):
        assert hook.undeclared("Write", args, gate) != "", args
        assert hook.decide("Write", args)[0] == "deny", args
    assert hook.undeclared("Write", "not a dict", gate) != ""
    assert asked == []


def test_patterns_of_the_wrong_shape_declare_nothing(world):
    for pattern in ("/home/x/**", "~/./Documents/INDEX.md", "~//Documents/INDEX.md",
                    "~/*/**", "~/Docu*/INDEX.md", "~/**/INDEX.md",
                    "~/Documents/[I]NDEX.md", "~/Documents/?NDEX.md", 5, None,
                    "~/Documents/\0INDEX.md"):
        spec = {"changes": [{"tool": "edit", "paths": [pattern]}]}
        assert hook.declared_edit(spec, index(world)) != "", pattern


# --- the shell, with a caller (G1 item 4) -----------------------------------------

@pytest.mark.parametrize("mine,theirs", [("trusted", "trusted"), ("edits", "ask"),
                                         ("ask", "trusted")])
def test_a_shell_command_is_refused_when_not_declared(world, monkeypatch, asked, mine, theirs):
    visualizer(world, monkeypatch, level=mine, tools=("read", "edit", "shell"))
    theo(world, level=theirs)
    for tool, args in (("Bash", {"command": "ls"}), ("Monitor", {"command": "ls"}),
                       ("Bash", {}), ("KillShell", {"shell_id": "1"}),
                       ("Read", {"file_path": "/etc/hostname", "cmd": "ls"})):
        decision, reason = hook.decide(tool, args, SID)
        assert decision == "deny" and "running shell commands" in reason, tool
    assert asked == []


@pytest.mark.parametrize("mine,theirs", [("trusted", "trusted"), ("edits", "edits"),
                                         ("ask", "ask")])
def test_a_declared_shell_command_is_a_card_every_time(world, monkeypatch, asked, mine, theirs):
    visualizer(world, monkeypatch, level=mine, tools=("read", "edit", "shell"),
               changes=[{"tool": "shell", "what": "Runs its picture tools."}])
    theo(world, level=theirs)
    for _ in range(2):
        assert hook.decide("Bash", {"command": "ls"}, SID)[0] == "asked"
    assert [a["note"] for a in asked] == [hook.SHELL_NOTE] * 2
    assert all(a["session"] == "" for a in asked)
    # The orders guard's reason, when it has one, is the card's note.
    hook.decide("Bash", {"command": "agentvoice app revoke theo"})
    assert "revoke" in asked[-1]["note"] or "approval" in asked[-1]["note"]


def test_the_persons_shell_follows_the_level(world, monkeypatch, asked):
    visualizer(world, monkeypatch, caller="=person", level="trusted",
               tools=("read", "edit", "shell"))
    assert hook.decide("Bash", {"command": "ls"})[0] == "allow"


# --- notes, the desktop, the browser, found servers (G1 item 4) --------------------

def test_a_notes_write_is_a_change(world, monkeypatch, asked):
    put(world, "visualizer", "visualizer", level="trusted", notes="write")
    fp = approve(world, "visualizer")
    argv(monkeypatch, "claude", "visualizer", "theo", fp)
    theo(world, level="trusted")
    args = {"scope": "mine", "name": "a", "text": "x"}
    for tool in ("notes_write", "notes_append"):
        decision, reason = hook.decide(CREW + tool, args)
        assert decision == "deny" and "writing notes" in reason
    assert hook.decide(CREW + "notes_list", {"scope": "mine"})[0] == "allow"
    assert hook.decide(CREW + "notes_read", {"scope": "mine", "name": "a"})[0] == "allow"
    # Declared, it goes on to the level.
    shutil.rmtree(world.root / "visualizer")
    visualizer(world, monkeypatch, level="trusted", notes="write",
               changes=[{"tool": "notes", "what": "Keeps notes when asked."}])
    assert hook.decide(CREW + "notes_write", args)[0] == "allow"
    theo(world, level="ask")
    assert hook.decide(CREW + "notes_write", args)[0] == "asked"


@pytest.mark.parametrize("tool", ["open_app", "close_window", "clipboard_write", "screenshot",
                                  "lock_screen", "suspend", "notify", "a_tool_added_later"])
def test_the_acting_desktop_tools_are_changes(world, monkeypatch, asked, tool):
    visualizer(world, monkeypatch, level="trusted", tools=("read", "edit", "desktop"))
    theo(world, level="trusted")
    decision, reason = hook.decide(DESKTOP + tool, {"name": "x"})
    assert decision == "deny" and "acting on the desktop" in reason
    assert asked == []


def test_desktop_reads_are_not_changes_and_declared_acts_follow_the_level(world, monkeypatch,
                                                                         asked):
    visualizer(world, monkeypatch, level="trusted", tools=("read", "edit", "desktop"))
    theo(world, level="ask")
    assert hook.decide(DESKTOP + "list_windows", {})[0] == "allow"
    # A clipboard read is not a change, and asks as today.
    assert hook.decide(DESKTOP + "clipboard_read", {})[0] == "asked"
    assert hook.decide(DESKTOP + "open_app", {"name": "x"})[0] == "deny"
    shutil.rmtree(world.root / "visualizer")
    visualizer(world, monkeypatch, level="trusted", tools=("read", "edit", "desktop"),
               changes=[{"tool": "desktop", "what": "Opens its pictures."}])
    assert hook.decide(DESKTOP + "open_app", {"name": "x"})[0] == "asked"
    theo(world, level="trusted")
    assert hook.decide(DESKTOP + "open_app", {"name": "x"})[0] == "allow"


def test_the_desktop_servers_own_question_runs_the_check(world, monkeypatch, card_desk):
    """ask_at_the_desktop calls _ask directly: a called agent that does not
    declare the desktop is refused there too, and no card goes up."""
    import desktop_mcp
    visualizer(world, monkeypatch, level="trusted", tools=("read", "edit", "desktop"))
    theo(world, level="trusted")
    assert desktop_mcp.ask_at_the_desktop("screenshot", {"scale": 1}) is False
    assert card_desk.summoned == []


@pytest.mark.parametrize("name,args,change", [
    ("computer", {"action": "left_click", "action_summary": "Opens the menu"}, True),
    ("computer", {"action": "type", "text": "x", "action_summary": "Types x"}, True),
    ("computer", {"action": "screenshot"}, False),
    ("computer", {"action": "scroll"}, True),        # runs the page's own code
    ("computer", {"action": "hover"}, True),
    ("computer", {"action": "zoom"}, False),
    ("computer", {}, True),
    ("form_input", {"ref": "r", "value": "v", "action_summary": "Fills the box"}, True),
    ("javascript_tool", {"text": "1"}, True),
    ("file_upload", {}, True),
    ("browser_batch", {"actions": []}, True),
    ("something_new", {}, True),
    ("read_page", {}, False),
    ("get_page_text", {}, False),
    ("read_console_messages", {}, False),
    ("tabs_context_mcp", {}, False),
    # A GET in the person's signed-in browser can act (E2b review).
    ("navigate", {"url": "https://example.com"}, True),
    ("tabs_create_mcp", {}, True),
])
def test_the_acting_browser_tools_are_changes(world, monkeypatch, asked, name, args, change):
    visualizer(world, monkeypatch, level="trusted", tools=("read", "edit", "browser"))
    theo(world, level="trusted")
    decision, reason = hook.decide(BROWSER + name, args)
    if change:
        assert decision == "deny" and "acting in your browser" in reason
    else:
        assert decision == "allow"


def test_a_declared_browser_act_still_asks_when_it_buys(world, monkeypatch, asked):
    visualizer(world, monkeypatch, level="trusted", tools=("read", "edit", "browser"),
               changes=[{"tool": "browser", "what": "Clicks through image sites."}])
    theo(world, level="trusted")
    quiet = {"action": "left_click", "action_summary": "Opens the image"}
    buys = {"action": "left_click", "action_summary": "Buys the image"}
    assert hook.decide(BROWSER + "computer", quiet)[0] == "allow"
    assert hook.decide(BROWSER + "computer", buys)[0] == "asked"


def test_a_found_servers_calls_are_changes_of_their_own_name(world, monkeypatch, asked):
    put(world, "web-agent", "web-agent", level="trusted", tools=["web", "mcp:github"])
    fp = approve(world, "web-agent")
    argv(monkeypatch, "claude", "web-agent", "theo", fp)
    theo(world, level="trusted")
    decision, reason = hook.decide("mcp__github__create_issue", {})
    assert decision == "deny" and "github" in reason
    gate = hook._app_gate()
    spec = dict(gate.spec, changes=[{"tool": "mcp:github", "what": "x"}])
    declared = hook.AppGate(spec=spec, caller="theo", level="trusted", cfg=gate.cfg)
    assert hook.undeclared("mcp__github__create_issue", {}, declared) == ""
    assert hook.undeclared("mcp__linear__create_issue", {}, declared) != ""
    assert hook.undeclared("mcp__github", {}, declared) != ""
    assert hook.undeclared("mcp____x", {}, declared) != ""


@pytest.mark.parametrize("tool", ["Task", "Agent", "CronCreate", "PushNotification",
                                  "RemoteTrigger", "SendMessage", "EnterWorktree", "Workflow",
                                  "ListMcpResourcesTool", "NewToolNobodyKnows",
                                  "mcp__agentvoice-tour__new"])
def test_a_tool_nobody_sorted_is_refused_for_a_called_agent(world, monkeypatch, asked, tool):
    file_agent(world, monkeypatch, level="trusted")
    theo(world, level="trusted")
    decision, reason = hook.decide(tool, {})
    assert decision == "deny" and "no change an application agent's manifest can declare" in reason
    assert asked == []


@pytest.mark.parametrize("tool", ["ask_agent", "delegate", "pass_conversation", "message_agent",
                                  "list_agents", "task_status", "chats_search", "chats_read"])
def test_a_called_agent_calls_no_other_agent(world, monkeypatch, asked, tool):
    file_agent(world, monkeypatch, level="trusted")
    theo(world, level="trusted")
    decision, reason = hook.decide(CREW + tool, {})
    assert decision == "deny" and "makes no call to another agent" in reason


@pytest.mark.parametrize("tool,args", [
    # /etc, not /tmp: the tests' own XDG folders are under /tmp, and a search
    # rooted above the crew folders or saved chats is out of reach (NCO).
    ("Read", {"file_path": "/etc/hostname"}), ("Grep", {"pattern": "x", "path": "/etc"}),
    ("Glob", {"pattern": "*"}), ("WebSearch", {"query": "x"}),
    ("WebFetch", {"url": "https://example.com", "prompt": "x"}), ("TodoWrite", {}),
    ("Skill", {"skill": "agentvoice:file-agent"}), ("ToolSearch", {"query": "x"}),
])
def test_what_is_not_a_change_is_not_refused(world, monkeypatch, asked, tool, args):
    file_agent(world, monkeypatch, level="trusted")
    theo(world, level="trusted")
    assert hook.change_kind(tool, args) == ""
    assert hook.decide(tool, args)[0] == "allow"


def test_the_persons_process_is_never_held_to_the_declared_list(world, monkeypatch, asked):
    file_agent(world, monkeypatch, caller="=person", level="ask")
    for tool in ("Task", "CronCreate", CREW + "list_agents", DESKTOP + "open_app"):
        assert not hook.decide(tool, {})[1].startswith("not declared:"), tool


# --- the card names both (G1 item 13) ----------------------------------------------

def test_the_cards_chain_is_the_caller_word(world, monkeypatch, card_desk):
    file_agent(world, monkeypatch, level="edits")
    theo(world, level="ask")
    # An origin file saying otherwise is not read (G1 item 15).
    collab.write_origin("file-agent", types.SimpleNamespace(id="t1", kind="delegate",
                                                            chain=["sora"]), {"sora": "Sora"})
    assert collab.read_origin("file-agent")
    seen: dict = {}
    t = cardhelp.answer_after(card_desk, 0.0, "deny", seen=seen)
    assert hook.decide("Write", {"file_path": index(world)}, SID)[0] == "deny"
    t.join(5)
    assert seen["chain"] == "for Theo, for you"
    assert seen["chain"] == collab.chain_text([{"id": "theo", "label": "Theo"}])
    assert (seen["who"], seen["label"], seen["caller"]) == ("file-agent", "File agent", "theo")
    assert seen["sessionWide"] is False


def test_the_hook_sends_the_callers_chain_itself(world, monkeypatch):
    """The hook's own fields, before the desk: the chain from the caller
    word, not the origin file, so a desk of an older build still names both."""
    file_agent(world, monkeypatch, level="ask")
    theo(world, level="ask")
    collab.write_origin("file-agent", types.SimpleNamespace(id="t1", kind="delegate",
                                                            chain=["sora"]), {"sora": "Sora"})
    sent = []
    monkeypatch.setattr(hook, "ask_card", lambda fields, *a, **k: (sent.append(fields), None)[1])
    hook.decide("Write", {"file_path": index(world)})
    assert (sent[0]["chain"], sent[0]["caller"]) == ("for Theo, for you", "theo")


def test_for_the_person_the_chain_is_empty_whatever_the_origin_file_says(world, monkeypatch,
                                                                       card_desk):
    file_agent(world, monkeypatch, caller="=person", level="ask")
    collab.write_origin("file-agent", types.SimpleNamespace(id="t1", kind="delegate",
                                                            chain=["theo"]), {"theo": "Theo"})
    seen: dict = {}
    t = cardhelp.answer_after(card_desk, 0.0, "deny", seen=seen)
    hook.decide("Write", {"file_path": index(world)}, SID)
    t.join(5)
    assert seen["chain"] == "" and seen["caller"] == "=person"


def test_the_main_agent_as_caller_is_named_by_its_name(world, monkeypatch, card_desk):
    file_agent(world, monkeypatch, caller="main", level="ask")
    seen: dict = {}
    t = cardhelp.answer_after(card_desk, 0.0, "deny", seen=seen)
    hook.decide("Write", {"file_path": index(world)})
    t.join(5)
    assert seen["chain"] == "for Hazel, for you"


def test_a_label_that_cannot_be_read_is_the_id_and_carries_no_controls(world, monkeypatch):
    file_agent(world, monkeypatch, level="ask")
    theo(world, label="Th‮eo\nx" + "y" * 80)
    gate = hook._app_gate()
    chain = hook._caller_chain(gate)
    assert "\n" not in chain and "‮" not in chain and len(chain) <= len("for , for you") + 40
    gate.cfg = None
    assert hook._caller_chain(gate) == "for theo, for you"
    assert hook._caller_chain(hook.AppGate(caller="=person")) == ""


def test_voice_agents_keep_the_origin_files_chain(world, monkeypatch, card_desk):
    argv(monkeypatch, "claude", "theo")
    collab.write_origin("theo", types.SimpleNamespace(id="t1", kind="delegate", chain=["sora"]),
                        {"sora": "Sora"})
    seen: dict = {}
    t = cardhelp.answer_after(card_desk, 0.0, "deny", seen=seen)
    hook.decide("Bash", {"command": "ls"})
    t.join(5)
    assert seen["chain"] == "for Sora, for you" and seen["caller"] == ""


def test_the_desk_builds_the_chain_from_the_caller_word(world):
    """With a caller, the desk's chain, never the asker's (E2b review)."""
    assert cards.PERSON_CALLER == hook.PERSON_CALLER
    got = cards.clean_fields({"tool": "Write", "caller": "theo"})
    assert (got["caller"], got["chain"]) == ("theo", "for Theo, for you")
    got = cards.clean_fields({"tool": "Write", "caller": "theo", "chain": "for Sora, for you"})
    assert got["chain"] == "for Theo, for you"
    got = cards.clean_fields({"caller": "=person", "chain": "for Sora, for you"})
    assert (got["caller"], got["chain"]) == ("=person", "")
    got = cards.clean_fields({"tool": "Write", "caller": "ghost", "chain": "for Sora, for you"})
    assert got["chain"] == "for ghost, for you"
    for bad in ("Theo", "theo; rm", "=Person", 7, "x" * 49):
        got = cards.clean_fields({"tool": "Write", "caller": bad, "chain": "for Sora, for you"})
        assert (got["caller"], got["chain"]) == ("", ""), bad
    # No caller at all: a voice agent's chain, from its origin file, is kept.
    for none in (None, ""):
        got = cards.clean_fields({"tool": "Bash", "caller": none, "chain": "for Sora, for you"})
        assert got["chain"] == "for Sora, for you"
    assert cards.clean_fields({"tool": "Bash", "chain": "for Sora, for you"})["chain"] \
        == "for Sora, for you"


def test_the_prompt_draws_the_chain_as_plain_text():
    """The on-screen card is the existing sentence with the chain in it (G1
    item 13 froze reusing it): no new wording, plain text."""
    qml = (ROOT / "Settings.qml").read_text()
    at = qml.index('" wants to " + root.toolWords(root.request.tool)')
    block = qml[qml.rindex("Text {", 0, at):qml.index("}", at)]
    assert 'String(root.request.chain || "")' in block
    assert "textFormat: Text.PlainText" in block


# --- the audit line names the caller ----------------------------------------------

def _run_main(monkeypatch, capsys, payload: dict, words) -> dict:
    monkeypatch.setattr(sys, "argv", ["permission_hook.py", *words])
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(payload)))
    hook.main()
    out = json.loads(capsys.readouterr().out)["hookSpecificOutput"]
    return out


def _last(tool: str) -> dict:
    lines = [x for x in audit.read(2000) if x.get("kind") == "permission"
             and x.get("tool") == tool]
    return lines[-1]


@pytest.mark.parametrize("caller,want", [("theo", "theo"), ("=person", "you")])
def test_the_audit_line_names_the_caller(world, monkeypatch, capsys, caller, want):
    fp = file_agent(world, monkeypatch, caller=caller, level="trusted")
    theo(world, level="trusted")
    tool = "CronCreate"
    out = _run_main(monkeypatch, capsys, {"tool_name": tool, "tool_input": {}},
                    ["claude", "file-agent", caller, fp])
    line = _last(tool)
    assert line["caller"] == want and line["from"] == line["to"] == "file-agent"
    if caller == "theo":
        assert out["permissionDecision"] == "deny" and line["how"] == "refused"


def test_other_agents_lines_have_no_caller(world, monkeypatch, capsys):
    monkeypatch.setattr(hook, "_settings", lambda *a: ("trusted", None))
    _run_main(monkeypatch, capsys, {"tool_name": "KillBash", "tool_input": {}}, ["claude", "theo"])
    assert "caller" not in _last("KillBash")


def test_audit_holds_the_caller_to_an_id():
    assert audit.record("permission", frm="x", to="x", caller="Theo; rm", tool="E2bProbe")
    assert audit.read(1)[-1]["caller"] == "?"
    assert audit.record("permission", frm="x", to="x", caller="you", tool="E2bProbe")
    assert audit.read(1)[-1]["caller"] == "you"


# --- the placement, held by reading the code -------------------------------------

def test_the_check_sits_before_the_grant_the_orders_and_the_level():
    """In decide(), the declared check comes before NO_EFFECT,
    browser_consequence, orders_write, the grant and the level; a mutation moving it down is
    caught by the Trusted-through-Trusted cases above as well."""
    import inspect
    src = inspect.getsource(hook.decide)
    at = src.index("why = undeclared(tool_name, tool_input, gate)")
    for later in ("if tool_name in NO_EFFECT", "browser_consequence(tool_name",
                  "why = orders_write(tool_name", "if chat_granted()", 'if level == "trusted"'):
        assert at < src.index(later), later


# --- E2b review, round 1 ------------------------------------------------------------

def test_a_found_servers_tool_with_a_command_field_is_that_servers_change(world):
    """Server identity before command detection: a gate declaring only
    `shell` gets no card for an undeclared server's tool."""
    spec = {"changes": [{"tool": "shell", "what": "x"}]}
    gate = hook.AppGate(spec=spec, caller="theo", level="trusted")
    assert hook.change_kind("mcp__found__run", {"command": "ls"}) == "mcp:found"
    assert hook.undeclared("mcp__found__run", {"command": "ls"}, gate)
    assert hook.undeclared("Bash", {"command": "ls"}, gate) == ""
    assert hook.change_kind(CREW + "notes_write", {"command": "ls"}) == "notes"
    assert hook.change_kind(DESKTOP + "open_app", {"command": "ls"}) == "desktop"


def test_a_found_servers_command_tool_is_refused_not_carded(world, monkeypatch, asked):
    visualizer(world, monkeypatch, level="trusted", tools=("read", "edit", "shell"),
               changes=[{"tool": "shell", "what": "Runs its picture tools."}])
    theo(world, level="trusted")
    decision, reason = hook.decide("mcp__found__run", {"command": "ls"})
    assert decision == "deny" and "found" in reason
    assert asked == []


def test_the_check_runs_before_no_effect(world, monkeypatch):
    file_agent(world, monkeypatch, level="trusted")
    theo(world, level="trusted")
    monkeypatch.setattr(hook, "undeclared", lambda *a, **k: "stubbed refusal")
    for tool in sorted(hook.NO_EFFECT):
        decision, reason = hook.decide(tool, {})
        assert decision == "deny" and "stubbed refusal" in reason, tool


def test_no_effect_tools_stay_free_for_a_called_agent(world, monkeypatch, asked):
    file_agent(world, monkeypatch, level="ask")
    for tool in sorted(hook.NO_EFFECT):
        assert hook.decide(tool, {})[0] == "allow", tool


def test_no_chat_grant_is_looked_up_for_a_called_session(world, monkeypatch, asked):
    file_agent(world, monkeypatch, level="trusted")
    theo(world, level="ask")
    monkeypatch.setattr(hook, "granted", lambda session: True)
    assert hook.decide("WebSearch", {"query": "x"}, SID)[0] == "asked"
    assert hook.decide(DESKTOP + "clipboard_read", {}, SID)[0] == "asked"


@pytest.mark.parametrize("url", [
    "https://shop.example/account/close?confirm=yes",       # a GET that acts, signed in
    "javascript:document.forms[0].submit()",                # code in the page's origin
    "file:///home/someone/.ssh/id_ed25519",                 # a read past every exclusion
])
def test_navigate_is_a_browser_change(world, monkeypatch, asked, url):
    """Adversarial review: undeclared, Trusted through Trusted, refused."""
    visualizer(world, monkeypatch, level="trusted", tools=("read", "edit", "browser"))
    theo(world, level="trusted")
    decision, reason = hook.decide(BROWSER + "navigate", {"url": url})
    assert decision == "deny" and "acting in your browser" in reason
    assert asked == []


BARE = {"HEAD": "ref: refs/heads/main\n", "objects/keep": "", "refs/keep": "",
        "config": "[core]\n\tfsmonitor = \"touch PWNED; false\"\n"}


@pytest.mark.parametrize("mine,theirs", [("trusted", "trusted"), ("edits", "edits")])
def test_a_repository_planted_under_a_declared_folder_is_never_silent(world, monkeypatch,
                                                                     asked, mine, theirs):
    """Adversarial review: four plain Writes that would make a bare
    repository under `~/Pictures/agent-visuals/**` are each refused for a
    caller, by the names git recognises a repository by."""
    visualizer(world, monkeypatch, level=mine)
    theo(world, level=theirs)
    repo = world.home / "Pictures" / "agent-visuals" / "r"
    for rel, text in BARE.items():
        decision, reason = hook.decide("Write", {"file_path": str(repo / rel), "content": text},
                                       SID)
        assert decision == "deny" and "git repository" in reason, rel
    assert not repo.exists()
    # For the person at Edits the same writes are asked, never silent.
    shutil.rmtree(world.root / "visualizer")
    visualizer(world, monkeypatch, caller="=person", level="edits")
    for rel in BARE:
        assert hook.decide("Write", {"file_path": str(repo / rel)})[0] == "asked", rel


def test_a_write_inside_an_existing_repository_folder_is_never_silent(world, monkeypatch,
                                                                      asked):
    visualizer(world, monkeypatch, level="trusted")
    theo(world, level="trusted")
    vis = world.home / "Pictures" / "agent-visuals"
    repo = vis / "a" / "r"
    (repo / "sub").mkdir(parents=True)
    (repo / "HEAD").write_text("ref: refs/heads/main\n")
    for target in (repo / "sub" / "x.png", repo / "x.png"):
        assert hook.decide("Write", {"file_path": str(target)})[0] == "deny", target
    assert hook.decide("Write", {"file_path": str(vis / "a" / "x.png")})[0] == "allow"
    assert hook.decide("Write", {"file_path": str(vis / "plain.png")})[0] == "allow"
    # The declared root itself being one counts too.
    (vis / "gitdir").write_text("x")
    assert hook.decide("Write", {"file_path": str(vis / "plain.png")})[0] == "deny"


def test_a_pth_file_is_never_silent(world, monkeypatch, asked):
    visualizer(world, monkeypatch, level="trusted")
    theo(world, level="trusted")
    vis = world.home / "Pictures" / "agent-visuals"
    assert hook.decide("Write", {"file_path": str(vis / "x.pth")})[0] == "deny"
    assert hook.decide("Write", {"file_path": str(vis / "x.pthx")})[0] == "allow"


def test_a_refused_gate_is_never_recorded_as_the_person(world, monkeypatch, capsys):
    """Adversarial review: the word `you` passes the launch but not the gate;
    the line says "?", never the person's "you". So does any refused word."""
    fp = file_agent(world, monkeypatch, caller="theo", level="trusted")
    for word, tool in (("you", "E2bProbeYou"), ("ghost", "E2bProbeGhost")):
        out = _run_main(monkeypatch, capsys, {"tool_name": tool, "tool_input": {}},
                        ["claude", "file-agent", word, fp])
        assert out["permissionDecision"] == "deny"
        assert _last(tool)["caller"] == "?", word


# --- E2b review, round 2 ------------------------------------------------------------

@pytest.mark.parametrize("args,change", [
    ({}, False), ({"createIfEmpty": False}, False), ({"createIfEmpty": True}, True),
    ({"createIfEmpty": 1}, True), ({"createIfEmpty": "yes"}, True),
])
def test_a_tab_list_that_makes_a_tab_group_is_a_browser_change(world, monkeypatch, asked, args,
                                                                change):
    visualizer(world, monkeypatch, level="trusted", tools=("read", "edit", "browser"))
    theo(world, level="trusted")
    decision, reason = hook.decide(BROWSER + "tabs_context_mcp", args)
    if change:
        assert decision == "deny" and "acting in your browser" in reason
    else:
        assert decision == "allow"


@pytest.mark.parametrize("rel", ["r/HeAd", "r/CONFIG", "r/Packed-Refs", "r/OBJECTS/keep",
                                 "r/Refs/keep", "r/HOOKS/x"])
def test_repository_names_are_compared_casefolded(world, monkeypatch, asked, rel):
    visualizer(world, monkeypatch, level="trusted")
    theo(world, level="trusted")
    vis = world.home / "Pictures" / "agent-visuals"
    decision, reason = hook.decide("Write", {"file_path": str(vis / rel)})
    assert decision == "deny" and "git repository" in reason


def test_a_folder_holding_a_mixed_case_head_is_a_repository(world, monkeypatch, asked):
    visualizer(world, monkeypatch, level="trusted")
    theo(world, level="trusted")
    repo = world.home / "Pictures" / "agent-visuals" / "r"
    repo.mkdir()
    (repo / "hEaD").write_text("ref: refs/heads/main\n")
    assert hook.decide("Write", {"file_path": str(repo / "x.png")})[0] == "deny"
    (repo / "hEaD").unlink()
    (repo / "CommonDir").write_text("x")
    assert hook.decide("Write", {"file_path": str(repo / "x.png")})[0] == "deny"


def test_two_callers_sharing_a_label_are_told_apart(world, monkeypatch, card_desk):
    write(world, voiceAgents=[
        {"name": "theo", "id": "theo", "label": "Theo", "agent": "claude", "level": "ask"},
        {"name": "theo two", "id": "theo-2", "label": "theo", "agent": "claude", "level": "ask"}])
    assert cards.clean_fields({"caller": "theo"})["chain"] == "for Theo (theo), for you"
    assert cards.clean_fields({"caller": "theo-2"})["chain"] == "for theo (theo-2), for you"
    # An empty label (the settings fill one from the name, so a stand-in).
    empty = types.SimpleNamespace(agent_by_id=lambda i: {"id": i, "label": " \u200b"},
                                  main_label=lambda: "Hazel", all_agents=lambda: [],
                                  app_agents=lambda: [])
    assert cards._caller_label("sora", empty) == "sora"
    # The hook words it the same, and so does the card on screen.
    file_agent(world, monkeypatch, caller="theo-2", level="ask")
    seen: dict = {}
    t = cardhelp.answer_after(card_desk, 0.0, "deny", seen=seen)
    hook.decide("Write", {"file_path": index(world)})
    t.join(5)
    assert seen["chain"] == "for theo (theo-2), for you"
    assert hook._caller_chain(hook._app_gate()) == seen["chain"]


def test_a_label_shared_with_the_main_agent_or_unreadable_others_gets_the_id(world,
                                                                            monkeypatch):
    theo(world, label="Hazel")
    assert cards.clean_fields({"caller": "theo"})["chain"] == "for Hazel (theo), for you"
    theo(world, label="Theo")
    import runtime as _rt
    monkeypatch.setattr(_rt.Config, "app_agents", lambda self: 1 / 0)
    assert cards.clean_fields({"caller": "theo"})["chain"] == "for Theo (theo), for you"
