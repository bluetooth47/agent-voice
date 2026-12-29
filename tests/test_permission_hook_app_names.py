"""An application agent's tools judged by name in the permission hook (the
person's addition, 2026-12-20, beyond G1; E3b).

What has to hold:

- for every application agent, excluded paths or not, a call whose tool the
  approved manifest does not give it is refused, naming the tool, first
  after the gate and before anything else is judged -- so a Trusted agent
  for the person, where nothing else would stop a shell, is stopped;
- what it is given is read from the one mapping its launch uses
  (adapters/claude_code.py: APP_BUILTINS through ClaudeCode._app_builtins,
  APP_KNOWN_BUILTINS, handed_servers), never a copy: change the mapping and
  the hook follows;
- Skill only with a skill named, ToolSearch only with a server handed, a
  server's tools only when that server is handed (the crew server with
  notes, the browser's with `browser`), by its exact name;
- an unreadable spec, an unknown tool name, a server not approved and a
  mapping that cannot be loaded all refuse;
- a voice agent and the main agent are not judged by name, and their hook
  does not load the adapter for it (amendment 7).
"""
from __future__ import annotations

import ast
import inspect
import json
import shutil
import sys
import types
from pathlib import Path

import pytest

import appagents
import permission_hook as hook
import runtime
import tooldetect
from adapters.claude_code import ClaudeCode


#: What is behind the refusal of both tools by name.
pytestmark = pytest.mark.usefixtures("searches_judged")

ROOT = Path(__file__).resolve().parent.parent
EXAMPLES = ROOT / "tests" / "fixtures" / "app-agents" / "v1"
KEY = b"k" * 32
AT = "2026-12-20T10:00:00Z"
PLUGIN = runtime.PLUGIN_ID
SID = "97c52faa-f737-43a3-83db-1ef0a1d86245"


@pytest.fixture(autouse=True)
def world(tmp_path, monkeypatch):
    home = tmp_path / "home"
    (home / "Documents").mkdir(parents=True)
    (home / "Documents" / "a.txt").write_text("ordinary\n")
    monkeypatch.setenv("HOME", str(home))
    claude = tmp_path / "claude"
    (claude / "skills").mkdir(parents=True)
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
    monkeypatch.chdir(home / "Documents")
    w = types.SimpleNamespace(home=home, root=root, shell=shell, tmp=tmp_path, values={})
    write(w, voiceAgents=[{"name": "theo", "id": "theo", "agent": "claude",
                           "level": "trusted"}],
          permissions={"claude": "trusted"})
    argv(monkeypatch)
    return w


def write(w, **values):
    w.values.update(values)
    entry = {"id": PLUGIN, **w.values}
    w.shell.write_text(json.dumps({"bar": {"layout": {"right": [entry]}}}))


def argv(monkeypatch, *words):
    monkeypatch.setattr(sys, "argv", ["permission_hook.py", *words])


def app(w, monkeypatch, example="web-agent", caller="=person", level="trusted", **changes):
    """An example at `level`, approved, and this process launched as it."""
    folder = w.root / example
    shutil.copytree(EXAMPLES / example, folder)
    m = json.loads((folder / "manifest.json").read_text())
    m.update(level=level, **changes)
    (folder / "manifest.json").write_text(json.dumps(m))
    agent = runtime.Config().app_view().listing.get(example)
    assert agent is not None and agent.ok, agent and agent.problems
    write(w, appAgentApprovals=[{
        "id": agent.id, "fingerprint": agent.fingerprint, "parts": agent.parts,
        "approved": agent.manifest, "level": level, "listen": True, "program": "",
        "model": "", "effort": "", "at": AT}])
    argv(monkeypatch, "claude", example, caller, agent.fingerprint)
    return agent.fingerprint


def stood_in(monkeypatch, **spec_changes):
    """The passed gate, its spec changed: a manifest the schema might not
    take, as if it had been approved (what the hook must still judge)."""
    gate = hook._app_gate()
    assert gate is not None and not gate.refusal, gate and gate.refusal
    gate.spec = {**gate.spec, **spec_changes}
    monkeypatch.setattr(hook, "_app_gate", lambda: gate)
    return gate


@pytest.fixture
def asked(monkeypatch):
    seen = []

    def ask(tool, tool_input, note="", session="", announce=False):
        seen.append(tool)
        return "asked", note
    monkeypatch.setattr(hook, "_ask", ask)
    return seen


def not_given(result, tool=None):
    decision, reason = result
    assert decision == "deny", result
    assert reason.startswith(f"{hook.NOT_GIVEN}: "), reason
    if tool is not None:
        assert tool[:80] in reason, reason
    return reason


# --- a tool its manifest does not give it ----------------------------------------------

@pytest.mark.parametrize("caller", ["=person", "theo"])
@pytest.mark.parametrize("tool,args", [
    ("Bash", {"command": "ls"}),
    ("Monitor", {"command": "ls"}),
    ("Read", {"file_path": "/etc/hostname"}),
    ("Glob", {"pattern": "*"}),
    ("Write", {"file_path": "/tmp/x", "content": ""}),
    ("Task", {"prompt": "x"}),
    ("Agent", {"prompt": "x"}),
    ("TodoWrite", {"todos": []}),
    ("ToolSearch", {"query": "x"}),
    ("Skill", {"skill": "agentvoice:agentvoice"}),
    ("ExitPlanMode", {}),
    ("SendMessage", {"to": "x"}),
])
def test_a_trusted_web_agent_gets_no_tool_its_manifest_does_not_give(
        world, monkeypatch, asked, card_desk, caller, tool, args):
    """The web agent (tools: web) at Trusted, for the person and for a
    Trusted caller: before this check a Bash or a Read went to the level and
    was allowed."""
    app(world, monkeypatch, caller=caller)
    reason = not_given(hook.decide(tool, args, SID), tool)
    assert "manifest does not give it" in reason
    assert asked == [] and card_desk.summoned == []


@pytest.mark.parametrize("tool,args", [
    ("WebSearch", {"query": "weather"}),
    ("WebFetch", {"url": "https://example.com", "prompt": "x"}),
])
def test_what_its_manifest_gives_it_passes(world, monkeypatch, asked, tool, args):
    app(world, monkeypatch)
    assert hook.tool_name_refusal(tool, hook._app_gate()) == ""
    assert hook.decide(tool, args, SID) == ("allow", "")


@pytest.mark.parametrize("tool", ["Read", "Glob", "Grep", "NotebookRead", "Write", "Edit",
                                  "MultiEdit", "NotebookEdit"])
def test_the_file_agents_read_and_edit_built_ins_pass_by_name(world, monkeypatch, tool):
    app(world, monkeypatch, example="file-agent", level="edits")
    assert hook.tool_name_refusal(tool, hook._app_gate()) == ""


@pytest.mark.parametrize("tool", ["Bash", "WebFetch", "WebSearch", "Skill", "ToolSearch",
                                  "TodoWrite", "mcp__agentvoice-crew__notes_list"])
def test_the_file_agent_is_refused_by_name_before_its_exclusions(world, monkeypatch, asked,
                                                                 tool):
    """Excluded paths or not, the name comes first: the refusal is the name
    check's, and the matcher is never asked."""
    app(world, monkeypatch, example="file-agent", level="trusted")
    import exclusions

    def boom(*a, **k):
        raise AssertionError("the matcher was asked about a tool not given")
    monkeypatch.setattr(exclusions, "judge", boom)
    not_given(hook.decide(tool, {"query": "x", "command": "ls"} if tool != "Skill"
                          else {"skill": "x"}, SID), tool)


@pytest.mark.parametrize("tool", ["NewToolNobodyKnows", "bash", "read", "Read ", "LS",
                                  "mcp_agentvoice-crew__notes_list", "x" * 300])
def test_a_name_agent_voice_does_not_know_is_refused(world, monkeypatch, asked, tool):
    app(world, monkeypatch, example="file-agent")
    reason = not_given(hook.decide(tool, {}, SID), tool)
    assert "not a tool Agent Voice knows" in reason
    assert len(reason) < 400


@pytest.mark.parametrize("tool", ["", None, 5, ["Read"]])
def test_a_call_naming_no_tool_is_refused(world, monkeypatch, tool):
    app(world, monkeypatch)
    assert hook.tool_name_refusal(tool, hook._app_gate()) != ""


# --- skills and servers ----------------------------------------------------------------

def test_skill_only_with_a_skill_named(world, monkeypatch, asked):
    app(world, monkeypatch)
    not_given(hook.decide("Skill", {"skill": "x"}, SID), "Skill")
    stood_in(monkeypatch, skills=["sample-design"])
    assert hook.tool_name_refusal("Skill", hook._app_gate()) == ""


def test_with_notes_the_crew_servers_tools_and_tool_search_are_given(world, monkeypatch,
                                                                      asked):
    app(world, monkeypatch, notes="read")
    gate = hook._app_gate()
    for tool in ("mcp__agentvoice-crew__notes_list", "mcp__agentvoice-crew__notes_read",
                 "ToolSearch"):
        assert hook.tool_name_refusal(tool, gate) == "", tool
    # Another server, and a name that only starts like the crew server's.
    for tool in ("mcp__agentvoice-desktop__screenshot", "mcp__agentvoice-crew2__notes_list",
                 "mcp__agentvoice__crew__notes_list", "mcp____notes_list"):
        not_given(hook.decide(tool, {}, SID), tool)


def test_without_notes_no_crew_tool_and_no_tool_search(world, monkeypatch, asked):
    app(world, monkeypatch)
    for tool in ("mcp__agentvoice-crew__notes_list", "mcp__agentvoice-crew__list_agents",
                 "ToolSearch"):
        not_given(hook.decide(tool, {}, SID), tool)


def test_the_browsers_and_the_desktops_tools_only_when_named(world, monkeypatch, asked):
    app(world, monkeypatch)
    for tool in ("mcp__claude-in-chrome__read_page", "mcp__agentvoice-desktop__list_windows"):
        not_given(hook.decide(tool, {}, SID), tool)
    gate = stood_in(monkeypatch, appTools=["web", "browser", "desktop"])
    assert hook.tool_name_refusal("mcp__claude-in-chrome__read_page", gate) == ""
    assert hook.tool_name_refusal("mcp__agentvoice-desktop__list_windows", gate) == ""
    assert hook.tool_name_refusal("mcp__agentvoice-tour__show", gate) != ""


def test_a_found_server_not_approved_is_refused(world, monkeypatch, asked):
    """`mcp:foo` named but with no pin on (never approved, or changed since):
    the launch hands it nothing, so its tools are refused by name."""
    app(world, monkeypatch)
    stood_in(monkeypatch, appTools=["web", "mcp:foo"], detected={"mcp:foo": "off"})
    reason = not_given(hook.decide("mcp__foo__search", {}, SID), "mcp__foo__search")
    assert "not approved" in reason


def test_a_found_server_the_launch_hands_is_given(world, monkeypatch):
    """What the launch's own derivation hands (runtime.app_detected, stood
    in here) is what the name check allows: the hook asks the launch."""
    import runtime as rt
    app(world, monkeypatch)
    stood_in(monkeypatch, appTools=["web", "mcp:foo"])
    monkeypatch.setattr(rt, "app_detected", lambda spec, cfg=None: ({"foo": {"command": "x"}},
                                                                    []))
    gate = hook._app_gate()
    assert hook.tool_name_refusal("mcp__foo__search", gate) == ""
    assert hook.tool_name_refusal("ToolSearch", gate) == ""
    assert hook.tool_name_refusal("mcp__foobar__search", gate) != ""


# --- the one mapping ----------------------------------------------------------------------

def test_the_hook_follows_the_launchs_mapping(world, monkeypatch):
    """Change APP_BUILTINS and the hook follows: it reads the mapping, it
    does not keep a copy."""
    app(world, monkeypatch)
    gate = hook._app_gate()
    assert hook.tool_name_refusal("Read", gate) != ""
    monkeypatch.setitem(ClaudeCode.APP_BUILTINS, "web", ("WebFetch", "WebSearch", "Read"))
    assert hook.tool_name_refusal("Read", gate) == ""
    monkeypatch.setitem(ClaudeCode.APP_BUILTINS, "web", ("WebFetch",))
    assert "manifest does not give it" in hook.tool_name_refusal("WebSearch", gate)


def test_the_hook_keeps_no_list_of_built_ins():
    """No tuple or set in the hook's source names the mapping's built-ins
    together (a copy would drift from the launch's)."""
    tree = ast.parse(Path(hook.__file__).read_text())
    for node in ast.walk(tree):
        if isinstance(node, (ast.Tuple, ast.Set, ast.List)):
            words = {e.value for e in node.elts if isinstance(e, ast.Constant)}
            assert not {"WebFetch", "WebSearch"} <= words or "Skill" in words, \
                ast.unparse(node)[:120]
            assert not {"Write", "Edit", "MultiEdit", "NotebookEdit", "Bash"} <= words


# --- fails closed ----------------------------------------------------------------------------

@pytest.mark.parametrize("change", [
    {"appTools": None}, {"appTools": "web"}, {"appTools": ["web", 5]},
    {"skills": None}, {"skills": [None]},
])
def test_a_spec_whose_tools_cannot_be_read_refuses(world, monkeypatch, asked, change):
    app(world, monkeypatch)
    stood_in(monkeypatch, **change)
    not_given(hook.decide("WebSearch", {"query": "x"}, SID))


def test_a_gate_with_no_spec_refuses(world, monkeypatch):
    app(world, monkeypatch)
    gate = hook._app_gate()
    gate.spec = None
    assert hook.tool_name_refusal("WebSearch", gate) != ""
    assert hook.tool_name_refusal("WebSearch", hook.AppGate(refusal="closed")) != ""


def test_a_mapping_that_cannot_be_loaded_refuses(world, monkeypatch, asked):
    app(world, monkeypatch)

    def boom(*a, **k):
        raise RuntimeError("adapter on fire")
    monkeypatch.setattr(ClaudeCode, "_app_take", boom)
    reason = not_given(hook.decide("WebSearch", {"query": "x"}, SID))
    assert "RuntimeError" in reason


def test_an_adapter_that_cannot_be_imported_refuses(world, monkeypatch, asked):
    app(world, monkeypatch)
    monkeypatch.setitem(sys.modules, "adapters.claude_code", None)
    not_given(hook.decide("WebSearch", {"query": "x"}, SID))


@pytest.mark.parametrize("answer", [None, "WebSearch", ("WebSearch",), {"WebSearch"}])
def test_built_ins_that_are_not_a_list_give_nothing(world, monkeypatch, asked, answer):
    app(world, monkeypatch)
    monkeypatch.setattr(ClaudeCode, "_app_builtins", lambda self: answer)
    not_given(hook.decide("WebSearch", {"query": "x"}, SID))


def test_the_name_check_comes_first_after_the_gate():
    tree = ast.parse(inspect.getsource(hook.decide))
    fn = tree.body[0]
    calls = [n for n in ast.walk(fn) if isinstance(n, ast.Call)
             and getattr(n.func, "id", "") == "tool_name_refusal"]
    assert len(calls) == 1
    early = [n for n in ast.walk(fn) if isinstance(n, ast.Return) and n.lineno < calls[0].lineno]
    # The agents' trash (G1, 2026-12-21) is refused for every agent between
    # the two, and so are what the person chose and the index: denials, never
    # an allow or a question.
    assert [ast.unparse(r) for r in early] == [
        "return ('deny', SEARCH_SAID)", "return ('deny', odd)", "return ('deny', gate.refusal)",
        "return _looked_denial(tool_name, tool_input)",         # the same two, in other words
        "return _hidden_denial() if hides else _trash_denial(trash_why)",
        "return _looked_denial(tool_name, tool_input)",
        "return _hidden_denial() if hides else _store_denial(store_why)"]


# --- who is not judged by name -----------------------------------------------------------------

@pytest.mark.parametrize("words", [["claude"], ["claude", "theo"]], ids=["main", "voice-agent"])
def test_a_voice_agent_is_not_judged_by_name(world, monkeypatch, asked, words):
    argv(monkeypatch, *words)

    def boom(*a, **k):
        raise AssertionError("judged a voice agent by name")
    monkeypatch.setattr(hook, "tool_name_refusal", boom)
    assert hook.decide("Bash", {"command": "ls"}, SID) == ("allow", "")


def test_the_module_does_not_import_the_adapter_at_the_top():
    tree = ast.parse(Path(hook.__file__).read_text())
    top = [n for n in tree.body if isinstance(n, (ast.Import, ast.ImportFrom))]
    names = {a.name for n in top for a in n.names} | {
        n.module for n in top if isinstance(n, ast.ImportFrom)}
    assert not any(n and n.startswith("adapters") for n in names)



# --- fix round 1 ---------------------------------------------------------------------------

@pytest.mark.parametrize("tool", ["mcp__agentvoice-crew__notes_write",
                                  "mcp__agentvoice-crew__notes_append",
                                  "mcp__agentvoice-crew__list_agents",
                                  "mcp__agentvoice-crew__ask_agent",
                                  "mcp__agentvoice-crew__chats_search",
                                  "mcp__agentvoice-crew__", "mcp__agentvoice-crew"])
def test_notes_read_gives_only_the_read_and_list_tools(world, monkeypatch, tool):
    """The daemon's own crew server is judged by the exact tools this agent
    is handed: notes read gives notes_read and notes_list, nothing else
    under the server, and never the server's name alone (Codex review)."""
    app(world, monkeypatch, notes="read")
    assert hook.tool_name_refusal(tool, hook._app_gate()) != ""


def test_notes_write_gives_the_four_notes_tools(world, monkeypatch):
    app(world, monkeypatch, notes="write", changes=[
        {"tool": "notes", "what": "Keeps its own notes."}])
    gate = hook._app_gate()
    for verb in ("list", "read", "write", "append"):
        assert hook.tool_name_refusal(f"mcp__agentvoice-crew__notes_{verb}", gate) == "", verb
    assert hook.tool_name_refusal("mcp__agentvoice-crew__ask_agent", gate) != ""


@pytest.mark.parametrize("notes", [None, "maybe", 3])
def test_a_notes_setting_that_cannot_be_read_gives_no_crew_tool(world, monkeypatch, notes):
    app(world, monkeypatch, notes="read")
    gate = stood_in(monkeypatch, notes=notes)
    assert hook.tool_name_refusal("mcp__agentvoice-crew__notes_read", gate) != ""


@pytest.mark.parametrize("tool", ["mcp__claude-in-chrome__", "mcp__claude-in-chrome",
                                  "mcp__foo__", "mcp__foo"])
def test_a_server_name_with_no_tool_is_refused_for_every_server(world, monkeypatch, tool):
    import runtime as rt
    app(world, monkeypatch)
    gate = stood_in(monkeypatch, appTools=["web", "browser", "mcp:foo"])
    monkeypatch.setattr(rt, "app_detected", lambda spec, cfg=None: ({"foo": {"command": "x"}},
                                                                    []))
    assert hook.tool_name_refusal(tool, gate) != ""
