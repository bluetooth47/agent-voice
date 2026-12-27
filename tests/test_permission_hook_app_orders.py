"""Instruction files where an application agent's program reads them (E2a,
G1 item 26 part 3).

Claude Code reads CLAUDE.md, CLAUDE.local.md and AGENTS.md, a `.claude`
folder and a `.mcp.json` in its working folder and in every folder above
it. An application agent's working folder is under RUNTIME_DIR/app-agents,
so those files there, in any folder under it, in RUNTIME_DIR and in
$XDG_RUNTIME_DIR are its orders: a write to one reaches the orders card at
every level, Trusted and "allow all in this chat" included, as written and
resolved, and for Bash in the plain spellings.
"""
from __future__ import annotations

import json
import sys

import pytest

import permission_hook as hook
import runtime

SID = "97c52faa-f737-43a3-83db-1ef0a1d86245"


@pytest.fixture(autouse=True)
def trusted(tmp_path, monkeypatch):
    """A voice agent at Trusted with "allow all in this chat" granted, the
    XDG runtime variable as the hook's folders were made from, and every
    question recorded instead of put."""
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(hook.RUNTIME_DIR.parent))
    shell = tmp_path / "shell.json"
    entry = {"id": runtime.PLUGIN_ID, "permissions": {"claude": "trusted"},
             "voiceAgents": [{"name": "theo", "id": "theo", "agent": "claude",
                              "level": "trusted"}]}
    shell.write_text(json.dumps({"bar": {"layout": {"right": [entry]}}}))
    monkeypatch.setattr(runtime, "SHELL_JSON", shell)
    monkeypatch.setattr(runtime, "app_agents_dir", lambda: tmp_path / "none")
    monkeypatch.setattr(hook, "GRANTS", tmp_path / "grants")
    monkeypatch.setattr(sys, "argv", ["permission_hook.py", "claude", "theo"])
    assert hook.grant(SID) and hook.granted(SID)
    seen = []
    monkeypatch.setattr(hook, "_ask", lambda tool, args, note="", session="", announce=False:
                        (seen.append(note), ("asked", note))[1])
    return seen


def run():
    return hook.RUNTIME_DIR


def xdg():
    return hook.RUNTIME_DIR.parent


ORDERS = [
    lambda: run() / "CLAUDE.md",
    lambda: xdg() / "AGENTS.md",
    lambda: xdg() / "CLAUDE.md",
    lambda: run() / "app-agents" / "CLAUDE.local.md",
    lambda: run() / "app-agents" / "file-agent-x1" / ".claude" / "settings.json",
    lambda: run() / ".mcp.json",
    lambda: run() / "app-agents" / "file-agent" / "CLAUDE.md",
    lambda: run() / "app-agents" / "file-agent-x1" / "sub" / "deep" / "AGENTS.md",
    lambda: xdg() / "agents.md",                                  # any case
    lambda: xdg() / ".claude",
    lambda: xdg() / ".claude" / "rules" / "x.md",
]


@pytest.mark.parametrize("make", ORDERS, ids=range(len(ORDERS)))
def test_an_instruction_file_where_the_cli_reads_it_reaches_the_orders_card(trusted, make):
    path = str(make())
    for tool, args in (("Write", {"file_path": path, "content": "x"}),
                       ("Edit", {"file_path": path, "old_string": "a", "new_string": "b"}),
                       ("NotebookEdit", {"notebook_path": path, "new_source": "x"})):
        assert hook.decide(tool, args, SID)[0] == "asked", (tool, path)
    assert all("instructions an application agent" in n for n in trusted), trusted


def test_codexs_assertion():
    assert hook.orders_write("Write", {"file_path": str(
        hook.RUNTIME_DIR / "app-agents" / "file-agent" / "CLAUDE.md")})


def test_a_link_to_one_is_caught_resolved(trusted):
    target = run() / "AGENTS.md"
    link = xdg() / "notes-link-e2a.md"
    link.parent.mkdir(parents=True, exist_ok=True)
    link.unlink(missing_ok=True)
    link.symlink_to(target)
    try:
        assert hook.decide("Write", {"file_path": str(link), "content": "x"}, SID)[0] == "asked"
    finally:
        link.unlink()


def test_a_link_named_as_one_is_caught_as_written(trusted, tmp_path):
    """A link `$XDG_RUNTIME_DIR/AGENTS.md` pointing elsewhere: the CLI reads
    through it, so a write through it is caught by the name it was given."""
    link = xdg() / "AGENTS.md"
    link.parent.mkdir(parents=True, exist_ok=True)
    link.unlink(missing_ok=True)
    link.symlink_to(tmp_path / "elsewhere.md")
    try:
        assert hook.decide("Write", {"file_path": str(link), "content": "x"}, SID)[0] == "asked"
    finally:
        link.unlink()


def test_the_joined_spellings_are_orders_spellings():
    """What agentvoice_skill forbids in skill text, and the plain Bash case."""
    spellings = hook._orders_spellings()
    for folder in (xdg(), run(), run() / "app-agents"):
        for name in hook.INSTRUCTION_FILES:
            assert f"{folder}/{name}" in spellings
    assert "$XDG_RUNTIME_DIR/AGENTS.md" in spellings


def test_a_path_with_dotdot_is_caught_as_written_and_resolved(trusted):
    path = f"{run()}/app-agents/../CLAUDE.md"
    assert hook.decide("Write", {"file_path": path, "content": "x"}, SID)[0] == "asked"


@pytest.mark.parametrize("cmd", [
    "echo x > {xdg}/AGENTS.md",
    "echo x > $XDG_RUNTIME_DIR/AGENTS.md",
    "echo x > ${{XDG_RUNTIME_DIR}}/CLAUDE.md",
    'echo x > "$XDG_RUNTIME_DIR"/agentvoice/CLAUDE.md',
    "mkdir -p $XDG_RUNTIME_DIR/agentvoice/app-agents/x/.claude",
    "cd $XDG_RUNTIME_DIR && echo x > AGENTS.md",
    "cp a {run}/app-agents/file-agent-x1/.mcp.json",
])
def test_bash_naming_one_reaches_the_orders_card(cmd):
    command = cmd.format(xdg=xdg(), run=run())
    assert hook.decide("Bash", {"command": command}, SID)[0] == "asked", command
    assert hook.decide("Monitor", {"command": command}, SID)[0] == "asked", command


@pytest.mark.parametrize("make", [
    lambda: xdg() / "notes.md",
    lambda: xdg() / "other" / "CLAUDE.md",          # not a folder above a working folder
    lambda: run() / "state" / "AGENTS.md",
])
def test_other_files_there_are_not_orders(make):
    path = str(make())
    assert not hook._instruction_write(path)
    assert hook.decide("Write", {"file_path": path, "content": "x"}, SID)[0] == "allow"


def test_the_tools_row_says_enforced_only_beside_its_recorded_turns():
    """The row may say "enforced" only while both T26 turns (the person's
    launch and a caller's) exist, were recorded on the CLI version the
    adapter is built for, and carried the empty --setting-sources and the
    approved --tools."""
    from pathlib import Path
    from adapters.claude_code import ClaudeCode
    folder = Path(__file__).resolve().parent / "fixtures" / "app-agents" / "claude" / "tools"
    turns = [folder / "file-agent-turn.json", folder / "caller-turn.json"]
    enforced = [who for who, row in ClaudeCode.APP_SUPPORT.items()
                if row["tools"] == "enforced"]
    if not enforced:
        return
    # What the launch would carry today, from the example manifest's tools
    # (not from the recording): APP_BUILTINS of each tool, in order.
    manifest = json.loads((Path(__file__).resolve().parent.parent / "tests" / "fixtures"
                           / "app-agents" / "v1" / "file-agent" / "manifest.json").read_text())
    want = []
    for tool in manifest["tools"]:
        want += [n for n in ClaudeCode.APP_BUILTINS.get(tool, ()) if n not in want]
    assert want
    loaded = {}
    for path in turns:
        assert path.is_file(), f"tools is enforced but {path.name} is not recorded"
        turn = json.loads(path.read_text())
        assert turn["cli_version"] == ClaudeCode.APP_RECORDED_CLI, path.name
        argv = turn["argv"]
        assert argv[argv.index("--setting-sources") + 1] == "", path.name
        assert argv[argv.index("--tools") + 1] == ",".join(want), path.name
        assert turn["tools_flag"] == want, path.name
        loaded[path.name] = turn
    # One fact particular to each turn, so one copied over the other fails.
    def hook_caller(turn):
        hooks = [a for a in turn["argv"] if "permission_hook.py" in a]
        assert len(hooks) == 1
        return hooks[0].split("permission_hook.py claude file-agent ")[1].split()[0]
    person, caller = loaded["file-agent-turn.json"], loaded["caller-turn.json"]
    assert "--no-session-persistence" not in person["argv"]
    assert hook_caller(person) == "=person"
    assert "--no-session-persistence" in caller["argv"]
    assert hook_caller(caller) not in ("=person", "person", "")
