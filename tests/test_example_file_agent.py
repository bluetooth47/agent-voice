"""File agent as it is offered (docs/app-agents/examples/file-agent): the first
real agent on format 2. The other tests use the contract's copy of its manifest
and page (FIX/good/file-agent), so the two are held together here, and what its
instructions say is held to what it is given."""
from __future__ import annotations

import json
import re
import shutil

import pytest

import app2help as h
import appsettings
import apptools
import permission_hook as hook
import runtime
from adapters import claude_code as cc

FOLDER = h.ROOT / "docs" / "app-agents" / "examples" / "file-agent"
MANIFEST = json.loads((FOLDER / "manifest.json").read_text())
PAGE = json.loads((FOLDER / "settings.json").read_text())
SAYS = " ".join((FOLDER / "instructions.md").read_text().split())


@pytest.fixture
def world(tmp_path, monkeypatch):
    w = h.make(tmp_path, monkeypatch)
    shutil.copytree(FOLDER, w.root / "file-agent")
    return w


def check(w, folder=None):
    return runtime._check_manifest(str(folder or w.root / "file-agent"), runtime.Config())


def test_it_is_the_agent_the_contract_describes():
    good = h.GOOD / "file-agent"
    assert json.loads((good / "manifest.json").read_text()) == MANIFEST
    assert json.loads((good / "settings.json").read_text()) == PAGE


def test_it_asks_for_no_more_than_it_was_approved_for():
    """Its level, the one file it may change and what it never sees are the
    first version's. `index` stands where Glob and Grep, which came with
    `read`, were."""
    old = json.loads((h.FIX / "v1" / "file-agent" / "manifest.json").read_text())
    for key in ("level", "changes", "excludedPaths", "notes", "wakePhrase", "model"):
        assert MANIFEST[key] == old[key], key
    assert set(MANIFEST["tools"]) - set(old["tools"]) == {"index"}
    assert "asks" not in MANIFEST and "skills" not in MANIFEST
    was = (h.FIX / "v1" / "file-agent" / "private-paths").read_text()
    assert (FOLDER / "private-paths").read_text() == was


def test_the_check_passes_it_and_says_what_each_setting_comes_to(world):
    got = check(world)
    assert got["ok"] and not got["warnings"], got
    assert {s["key"]: s["how"] for s in got["settings"]} == {
        "neverTouch": "rule", "lookIn": "rule", "depth": "rule", "limit": "rule",
        "answers": "told", "index": "does", "folderMap": "does"}
    assert "nothing holds it to this" in next(
        s["says"] for s in got["settings"] if s["key"] == "answers")


def test_a_rule_left_off_shows_in_the_check(world):
    """Mutation: a page with its limit's `rule` gone is a good page, so only
    this line tells whoever wrote it."""
    h.put(world, "file-agent", page=lambda s: s["sections"][1]["parts"][2].pop("rule"))
    got = check(world)
    assert got["ok"]
    assert next(s["how"] for s in got["settings"] if s["key"] == "limit") == "told"


def test_a_rule_its_program_cannot_hold_shows_in_the_check(world):
    h.put(world, "file-agent", model={"program": "agy"})
    got = check(world)
    assert any("would not start" in w and "Files it may open" in w for w in got["warnings"])
    limit = next(s for s in got["settings"] if s["key"] == "limit")
    assert "NOT held" in limit["says"] and "would not start" in limit["says"]


def test_a_wrong_shape_names_the_setting(world):
    h.put(world, "file-agent", page=lambda s: s["sections"][1]["parts"][2].update(max=20.0))
    assert check(world)["problems"] == [
        "the settings file: limit: sections[1].parts[2].max: must be a whole number"]


def test_a_shape_error_with_no_usable_key_is_said_as_it_is():
    assert appsettings._name_part("sections[0].parts[0].key: is missing", {"sections": [
        {"parts": [{}]}]}) == "sections[0].parts[0].key: is missing"
    assert appsettings._name_part("sections[9].parts[0].x: no", []).startswith("sections[9]")


def test_its_instructions_name_only_what_it_has(world, monkeypatch):
    named = set(re.findall(r"`([a-z]+_[a-z]+)`", SAYS))
    h.hold_everything(monkeypatch)
    assert h.ask(world, "file-agent", "start")["ok"]
    h.approve(world, "file-agent")
    spec = runtime.Config().agent_by_id("file-agent")
    given = set(apptools.due(spec, "=person"))
    assert named == {"index_search", "folder_list"} == given - {"settings_propose"}
    assert not re.search(r"\b(Glob|Grep|ripgrep)\b", SAYS)
    labels = {p["label"] for s in PAGE["sections"] for p in s["parts"]}
    quoted = set(re.findall(r'"([A-Z][^"]+)"', SAYS)) - {"Settings the person chose"}
    assert quoted <= labels and "Settings the person chose" in SAYS
    assert MANIFEST["changes"][0]["paths"] == ["~/Documents/INDEX.md"]
    assert "~/Documents/INDEX.md" in SAYS


def test_the_agent_is_told_its_settings_in_the_words_the_instructions_use():
    raw = (FOLDER / "settings.json").read_bytes()
    page, problems, _ = appsettings.load_page(raw, MANIFEST)
    assert not problems
    values = {k: p["default"] for k, p in appsettings.settable(page).items()}
    told = appsettings.told(page, appsettings.Choices("ok", values=values))
    assert told.startswith("Settings the person chose:")
    for line in ("Most answers it gives: 3", "Files it may open per search: 5"):
        assert line in told


def test_its_own_tools_are_in_the_prompt_from_the_start(world, tmp_path, monkeypatch):
    """Claude Code holds an MCP server's tools back behind ToolSearch, and
    ToolSearch is refused beside excluded paths: File agent guessed at
    index_search's arguments and never searched (the try-out, 3 of 3). So the
    launch marks this one server `alwaysLoad`, which no ENABLE_TOOL_SEARCH
    undoes. No other server is marked, and nothing else of the launch differs.
    Mutation: leave the mark out."""
    import crew_mcp
    h.hold_everything(monkeypatch)
    monkeypatch.setattr(runtime, "kernel_refusal", lambda: "")
    assert h.ask(world, "file-agent", "start")["ok"]
    h.approve(world, "file-agent")
    a = cc.ClaudeCode(cwd=str(tmp_path))
    a.named, a.caller, a.app_fingerprint = "file-agent", "=person", h.fp(world, "file-agent")
    a.app_skill_roots = (None, None)
    a._app_take(runtime.Config().agent_by_id("file-agent"), None)
    argv = a._argv("", None)
    given = json.load(open(argv[argv.index("--mcp-config") + 1]))["mcpServers"]
    assert list(given) == ["agentvoice-app"]
    assert given["agentvoice-app"].pop("alwaysLoad") is True
    assert set(given["agentvoice-app"]) == {"type", "command", "args"}
    assert argv[argv.index("--tools") + 1] == \
        "Read,NotebookRead,Write,Edit,MultiEdit,NotebookEdit,ToolSearch", "Glob and Grep are not among them"
    assert "--strict-mcp-config" in argv
    assert "alwaysLoad" not in json.dumps(crew_mcp.servers("claude", "file-agent"))
    # What makes it needed: the hook refuses ToolSearch to this agent, still.
    why = hook.exclusion_refusal("ToolSearch", {"query": "select:x"}, hook.AppGate(
        spec=runtime.Config().agent_by_id("file-agent"), caller="=person"))
    assert "cannot be checked against excluded paths" in why
