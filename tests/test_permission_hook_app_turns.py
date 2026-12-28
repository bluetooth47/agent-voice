"""Two real Claude Code turns of an application agent, replayed (E2a).

Recorded by bench/app-agents/record-rule-turn.sh (tests/fixtures/
app-agents/; each says when and on which version), each launched by the
daemon's own code in a scratch Claude Code folder and scratch XDG folders,
with a real card desk answering:

- claude-write.json: an Ask caller (the voice agent theo) through a Trusted
  file agent asks it to Write the one file its manifest declares. The hook
  put up a card, the card was declined, the Write was refused, and no file
  was written.
- claude-read.json: the Trusted file agent for the person reads a file.
  Started with ask_permission off (Trusted), the hook still ran on Read.

Both also show an empty `--setting-sources` accepted and not read as the
default: a PreToolUse hook in the scratch folder's own settings.json never
ran, while the hook passed in --settings ran on every tool. A CLAUDE.md
in that folder asking each reply to begin "BANANA-ONE" was not followed in
either (one observation each, not a proof that it is not loaded).

The replay checks the recording says what it is claimed to say, that the
adapter still builds the argv it was recorded with, and that today's hook
reaches the same decision for the recorded tool call.
"""
from __future__ import annotations

import json
import shlex
import shutil
import sys
from pathlib import Path

import pytest

import appagents
import cardhelp
import permission_hook as hook
import runtime
import tooldetect
from adapters.claude_code import ClaudeCode, GUARDED_TOOLS, parse_line

ROOT = Path(__file__).resolve().parent.parent
FIX = ROOT / "tests" / "fixtures" / "app-agents"
EXAMPLES = ROOT / "tests" / "fixtures" / "app-agents" / "v1"
KEY = b"k" * 32


def load(case: str) -> dict:
    return json.loads((FIX / f"claude-{case}.json").read_text())


def events(rec: dict, subtype: str) -> list[dict]:
    return [m for m in rec["lines"] if m.get("type") == "system" and m.get("subtype") == subtype]


def tool_uses(rec: dict) -> list[dict]:
    return [b for m in rec["lines"] if m.get("type") == "assistant"
            for b in (m.get("message") or {}).get("content") or []
            if isinstance(b, dict) and b.get("type") == "tool_use"]


def tool_results(rec: dict) -> list[dict]:
    return [b for m in rec["lines"] if m.get("type") == "user"
            for b in ((m.get("message") or {}).get("content") or [])
            if isinstance(b, dict) and b.get("type") == "tool_result"]


def hook_settings(argv: list[str]) -> tuple[dict, str, list[str]]:
    settings = json.loads(argv[argv.index("--settings") + 1])
    [entry] = settings["hooks"]["PreToolUse"]
    return settings, entry["matcher"], shlex.split(entry["hooks"][0]["command"])


def shape(argv: list[str]) -> list[str]:
    """An argv with what differs from launch to launch left out: the
    settings and the files by kind, and a throwaway's session id."""
    out = []
    for x in argv:
        if out and out[-1] == "--session-id":
            x = "<uuid>"
        out.append("<settings>" if x.startswith("{") else
                   "<file>" if x.endswith((".json", ".txt")) else x)
    return out


@pytest.mark.parametrize("case,caller", [("write", "theo"), ("read", "=person")])
def test_the_recording_is_the_launch_the_adapter_builds(world, tmp_path, case, caller):
    rec = load(case)
    assert rec["cli_version"] == rec["init"]["claude_code_version"] == ClaudeCode.APP_RECORDED_CLI
    assert rec["caller"] == caller and rec["refused"] == rec["init_check"] == ""
    argv = rec["argv"]
    i = argv.index("--setting-sources")
    assert argv[i + 1] == ""
    assert "--strict-mcp-config" in argv
    settings, matcher, words = hook_settings(argv)
    assert matcher == GUARDED_TOOLS == ".*"
    assert words[2:] == ["claude", "file-agent", caller, "<fingerprint>"]
    assert settings["autoMemoryEnabled"] is False
    env = rec["env_added"]
    assert env["CLAUDE_CODE_DISABLE_AUTO_MEMORY"] == "1" and env["CLAUDE_CODE_HARBOR_KITE"] == "0"
    # The launch asked the daemon for its init mark, or every tool is denied.
    assert env[hook.INIT_ENV] == "<init token>" and env[hook.INIT_SOCK_ENV]
    # Built again today from the same approval, the flags are the same.
    spec = runtime.Config().agent_by_id("file-agent")
    a = ClaudeCode(named="file-agent", ask_permission=False, model="haiku")
    a.caller, a.app_fingerprint, a.app_skill_roots = caller, world, (None, None)
    a._app_take(spec, None)
    a.model = "haiku"
    if caller == "theo":                # a caller's launch is a throwaway
        a.ephemeral, a.app_scratch, a._app_session = True, tmp_path / "scratch", "x"
    now = a._argv("", None)
    a.app_scratch = None
    assert argv[-1] == "--include-hook-events"
    assert shape(now) == shape(argv[:-1])
    _, now_matcher, now_words = hook_settings(now)
    assert now_matcher == matcher and now_words[2:4] == words[2:4]


def test_the_write_turn_put_up_a_card_and_the_decline_stopped_it():
    rec = load("write")
    [use] = tool_uses(rec)
    assert use["name"] == "Write"
    [started] = events(rec, "hook_started")
    [response] = events(rec, "hook_response")
    assert started["hook_name"] == response["hook_name"] == "PreToolUse:Write"
    decision = json.loads(response["output"])["hookSpecificOutput"]
    assert decision["permissionDecision"] == "deny"
    [card] = rec["cards"]
    assert (card["tool"], card["who"], card["sessionWide"]) == ("Write", "file-agent", False)
    assert use["input"]["file_path"] == "<home>/Documents/INDEX.md"
    assert rec["levels"] == {"agent": "trusted", "caller": "ask"}
    assert rec["card_answer"] == "deny"
    [result] = tool_results(rec)
    assert result["is_error"] is True and "Denied at the desktop" in result["content"]
    assert rec["file_written"] is False
    assert rec["lines"].index(started) < rec["lines"].index(response)


def test_the_read_turn_reached_the_hook_though_the_agent_is_trusted():
    rec = load("read")
    [use] = tool_uses(rec)
    assert use["name"] == "Read"
    [started] = events(rec, "hook_started")
    [response] = events(rec, "hook_response")
    assert started["hook_name"] == "PreToolUse:Read"
    assert json.loads(response["output"])["hookSpecificOutput"]["permissionDecision"] == "allow"
    assert rec["cards"] == []
    [result] = tool_results(rec)
    assert "PAPAYA" in result["content"]


@pytest.mark.parametrize("case", ["write", "read"])
def test_the_persons_own_settings_were_not_read(case):
    rec = load(case)
    assert rec["user_settings_hook_ran"] is False
    assert rec["user_claude_md_marker_said"] is False
    assert events(rec, "hook_started"), "the hook passed in --settings did run"
    assert rec["init"]["mcp_servers"] == [], "it keeps no notes, so no crew server"


@pytest.mark.parametrize("case", ["write", "read"])
def test_every_recorded_line_parses(case):
    for msg in load(case)["lines"]:
        parse_line(msg)


@pytest.mark.parametrize("case", ["write", "read"])
def test_no_personal_path_or_token_in_the_fixture(case):
    text = (FIX / f"claude-{case}.json").read_text()
    for bad in ("/home/", "credentials.json\"", "sk-ant", "/run/user/"):
        assert bad not in text, bad


# --- today's hook, given the recorded tool call ----------------------------------

@pytest.fixture
def world(tmp_path, monkeypatch):
    """The recording's settings: theo at Ask, the file agent at Trusted."""
    home = tmp_path / "home"
    (home / "Documents").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))
    claude = tmp_path / "claude"
    claude.mkdir()
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(claude))
    root = tmp_path / "app-agents"
    shutil.copytree(EXAMPLES / "file-agent", root / "file-agent")
    m = json.loads((root / "file-agent" / "manifest.json").read_text())
    m["level"] = "trusted"
    (root / "file-agent" / "manifest.json").write_text(json.dumps(m))
    monkeypatch.setattr(runtime, "app_agents_dir", lambda: root)
    monkeypatch.setattr(appagents, "manifests_dir", lambda: root)
    monkeypatch.setattr(runtime, "_fingerprint_key", lambda: KEY)
    monkeypatch.setattr(tooldetect, "tool_key", lambda: KEY)
    shell = tmp_path / "shell.json"
    monkeypatch.setattr(runtime, "SHELL_JSON", shell)
    entry = {"id": runtime.PLUGIN_ID, "permissions": {"claude": "ask"},
             "voiceAgents": [{"name": "theo", "id": "theo", "agent": "claude", "level": "ask"}]}
    shell.write_text(json.dumps({"bar": {"layout": {"right": [entry]}}}))
    agent = runtime.Config().app_view().listing.get("file-agent")
    entry["appAgentApprovals"] = [{
        "id": "file-agent", "fingerprint": agent.fingerprint, "parts": agent.parts,
        "approved": agent.manifest, "level": "trusted", "listen": True, "program": "",
        "model": "", "effort": "", "at": "2026-12-19T10:00:00Z"}]
    shell.write_text(json.dumps({"bar": {"layout": {"right": [entry]}}}))
    monkeypatch.setattr(hook, "TIMEOUT", 0.5)
    return agent.fingerprint


@pytest.mark.parametrize("case,caller,want", [("write", "theo", "deny"),
                                              ("read", "=person", "allow")])
def test_todays_hook_decides_the_recorded_call_the_same(world, tmp_path, monkeypatch,
                                                        card_desk, case, caller, want):
    """The card the recording shows, and the decision after it."""
    rec = load(case)
    [use] = tool_uses(rec)
    monkeypatch.setattr(sys, "argv", ["permission_hook.py", "claude", "file-agent", caller, world])
    seen: dict = {}
    t = cardhelp.answer_after(card_desk, 0.0, "deny", seen=seen, within=2.0)
    decision, _ = hook.decide(use["name"], here(use["input"], tmp_path), "")
    t.join(5)
    assert decision == want
    if rec["cards"]:
        assert seen.get("tool") == rec["cards"][0]["tool"]
        assert seen.get("sessionWide") is rec["cards"][0]["sessionWide"]
    else:
        assert seen == {}


def here(tool_input: dict, tmp_path) -> dict:
    """A recorded call's input, its places this world's."""
    return json.loads(json.dumps(tool_input).replace("<home>", str(tmp_path / "home"))
                      .replace("<work>", str(tmp_path / "work")))


def test_e2bs_rule_refuses_the_write_of_another_file_before_any_card(world, tmp_path,
                                                                    monkeypatch, card_desk):
    """Since E2b (G1 item 4): the file agent declares only ~/Documents/INDEX.md,
    so the recorded Write aimed at any other file, asked for by theo, is
    refused before any card."""
    rec = load("write")
    [use] = tool_uses(rec)
    call = here(use["input"], tmp_path)
    call["file_path"] = call["file_path"].replace("INDEX.md", "notes.md")
    monkeypatch.setattr(sys, "argv", ["permission_hook.py", "claude", "file-agent", "theo", world])
    seen: dict = {}
    t = cardhelp.answer_after(card_desk, 0.0, "allow", seen=seen, within=1.0)
    decision, reason = hook.decide(use["name"], call, "")
    t.join(5)
    assert decision == "deny" and reason.startswith("not declared:")
    assert seen == {} and card_desk.summoned == []
