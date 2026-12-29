"""File agent as it is offered (docs/app-agents/examples/file-agent): the first
real agent on format 2. The other tests use the contract's copy of its manifest
and page (FIX/good/file-agent), so the two are held together here, and what its
instructions say is held to what it is given."""
from __future__ import annotations

import json
import re
import shutil
import sys
import types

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
    assert 'never tell it which places are on "Never touch"' in SAYS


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


def test_two_real_turns_show_what_the_mark_does(world, tmp_path, monkeypatch):
    """The same launch and the same question twice. Marked, and with
    ENABLE_TOOL_SEARCH=true in its environment: it searches at once. Unmarked:
    it goes through ToolSearch, is refused, and never searches. The init lists
    exactly the same tools and servers either way, and is judged good."""
    turns = json.loads((h.FIX / "claude" / "tools" / "up-front.json").read_text())
    marked, bare = turns["as_launched"], turns["unmarked"]
    own = "mcp__agentvoice-app__"
    assert marked["servers"] == {"agentvoice-app": {"alwaysLoad": True}}
    assert bare["servers"] == {"agentvoice-app": {"alwaysLoad": None}}
    assert marked["ENABLE_TOOL_SEARCH"] == "true"
    assert [c["name"] for c in marked["calls"]] == [own + "index_search"] * 2
    assert not any(r["is_error"] for r in marked["results"])
    assert "lab-07-report.md" in marked["results"][0]["text"]
    assert [c["name"] for c in bare["calls"]] == ["ToolSearch", "Read"]
    assert "cannot be checked against excluded paths" in bare["results"][0]["text"]
    for key in ("tools", "mcp_servers", "agents", "plugins", "skills", "slash_commands"):
        assert marked["init"][key] == bare["init"][key], key
    assert marked["tools_flag"] == bare["tools_flag"] and marked["strict"] and bare["strict"]
    given = set(marked["init"]["tools"])
    assert given - {own + t for t in ("index_search", "folder_list", "settings_propose")} \
        <= set(marked["tools_flag"].split(","))
    h.hold_everything(monkeypatch)
    assert h.ask(world, "file-agent", "start")["ok"]
    h.approve(world, "file-agent")
    a = cc.ClaudeCode(cwd=str(tmp_path))
    a.named, a.caller, a.app_fingerprint = "file-agent", "=person", h.fp(world, "file-agent")
    a.app_skill_roots = (None, None)
    a._app_take(runtime.Config().agent_by_id("file-agent"), None)
    assert marked["init"]["claude_code_version"] == cc.ClaudeCode.APP_RECORDED_CLI
    assert a._init_judged(marked["init"]) == ""


def test_a_place_that_is_not_there_is_said_when_it_is_added(world, monkeypatch):
    """Typed as /Documents/house, "Never touch" said enforced and Saved, and the
    lease in ~/Documents/house was found all the same (the try-out)."""
    h.hold_everything(monkeypatch)
    assert h.ask(world, "file-agent", "start")["ok"]
    h.approve(world, "file-agent")

    def add(*places):
        got = h.ask(world, "file-agent", "set", values={"neverTouch": list(places)},
                    rev=h.choices(world, "file-agent").rev)
        assert got["ok"], got
        return got["said"]
    assert add("~/Documents") == "Saved."
    assert "nothing at /Documents/house now" in add("~/Documents", "/Documents/house")
    assert add("~/Documents", "/Documents/house", "~/Pictures") == "Saved.", "said once, when added"
    assert "(and 1 more)" in add("~/Documents", "/Documents/house", "~/Pictures", "~/a", "~/b")


# --- a private place is answered like one that is not there -----------------------------------------

LIST, SEARCH = "mcp__agentvoice-app__folder_list", "mcp__agentvoice-app__index_search"


@pytest.fixture
def running(world, monkeypatch):
    """The hook of the approved agent, for the person."""
    h.hold_everything(monkeypatch)
    (world.home / "Documents" / "private").mkdir()
    (world.home / "Documents" / "house").mkdir()
    (world.home / "Documents" / "link").symlink_to(world.home / "Documents" / "private")
    (world.home / ".ssh").mkdir()
    assert h.ask(world, "file-agent", "start")["ok"]
    h.approve(world, "file-agent")
    assert h.ask(world, "file-agent", "set", rev=1,
                 values={"neverTouch": ["~/Documents/house"]})["ok"]
    monkeypatch.setattr("sys.argv", ["permission_hook.py", "claude", "file-agent", "=person",
                                     h.fp(world, "file-agent")])
    monkeypatch.chdir(world.tmp)
    return world


PRIVATE = ("~/Documents/private", "~/Documents/private/", "~/Documents/private/deep",
           "~/Documents/link", "~/Documents/house/../private", "~/.ssh", "~/Documents/a.kdbx",
           "~/Documents/.env")


def daemon_says(w, tool, args):
    """The daemon's own words, from the same settings."""
    import appindex
    idx = appindex.Index(root=w.home, where=w.data / "app-index")
    spec = runtime.Config().agent_by_id("file-agent")
    call = types.SimpleNamespace(agent="file-agent", caller="=person", origin="", spec=spec,
                                 rule_sets=[spec["settings"]["rules"]], take_lines=lambda n: n)
    assert tool == LIST
    ok, text = idx.folder_list(call, args)
    assert ok is False
    return text


@pytest.mark.parametrize("place", PRIVATE)
def test_a_private_folder_is_answered_in_the_daemons_words_for_a_missing_one(running, place):
    """A real turn: File agent told the person "the private folder is excluded by
    this agent's ignore file", pattern and all, and of the others that there is
    no such folder. Mutation: leave _looked_denial out of the excluded paths."""
    decision, why = hook.decide(LIST, {"path": place})
    assert decision == "deny" and hook._CODE == "private-place"
    missing = daemon_says(running, LIST, {"path": "~/Documents/nowhere"})
    assert why == missing.replace("~/Documents/nowhere", place)
    assert daemon_says(running, LIST, {"path": place}) == why, "the daemon refuses it as well"
    decision, why = hook.decide(SEARCH, {"words": "walrus", "inside": place})
    assert (decision, why) == ("deny", "No file matches “walrus”.")
    for word in ("excluded", "ignore", "pattern", "rule", "private-paths"):
        assert word not in why


@pytest.mark.parametrize("place", ["~/Documents/nowhere", "~/Documents/house", "~/Documents", "~"])
def test_any_other_place_goes_on_to_the_daemon(running, place):
    assert hook.decide(LIST, {"path": place})[0] == "allow"
    assert hook.decide(SEARCH, {"words": "x", "inside": place})[0] == "allow"


def test_a_check_that_cannot_judge_says_so_and_still_refuses(running, monkeypatch):
    """Broken lists are no missing folder: the person has to hear of them."""
    import exclusions
    for rule in ("too-slow", "error", exclusions.REGISTRY, exclusions.HOMES, exclusions.SIGN_INS, ""):
        monkeypatch.setattr(exclusions, "judge_path", lambda *a, r=rule: exclusions.Verdict(
            False, rule=r, reason="It took too long."))
        decision, why = hook.decide(LIST, {"path": "~/Documents"})
        assert decision == "deny" and "no such folder" not in why, rule
    monkeypatch.setattr(exclusions, "judge_path", lambda *a: 1 / 0)
    decision, why = hook.decide(LIST, {"path": "~/Documents"})
    assert decision == "deny" and "failed" in why


def test_out_of_reach_is_a_place_and_a_broken_check_is_not(running, monkeypatch):
    """For another agent. Found in review: a check that failed was told as "no
    such folder" too, and written down as a private place."""
    h.write(running, crewLinks=[{"from": "theo", "to": "file-agent", "allow": ["ask"],
                                 "askFirst": False}])
    monkeypatch.setattr("sys.argv", [*sys.argv[:3], "theo", sys.argv[4]])
    monkeypatch.setattr(hook, "_reach_kind", lambda form: "a saved chat" if "chats" in str(form) else "")
    gate = hook._app_gate()
    assert not gate.refusal, gate.refusal
    assert hook._is_place(hook.reach_refusal(LIST, {"path": "~/Documents/chats"}, gate))
    decision, why = hook.decide(LIST, {"path": "~/Documents/chats"})
    assert decision == "deny" and "no such folder" in why
    monkeypatch.setattr(hook, "_reach_kind", lambda form: hook.REACH_UNSURE)
    decision, why = hook.decide(LIST, {"path": "~/Documents"})
    assert decision == "deny" and "cannot be told apart" in why
    monkeypatch.setattr(hook, "_reach_kind", lambda form: 1 / 0)
    decision, why = hook.decide(LIST, {"path": "~/Documents"})
    assert decision == "deny" and "could not be checked" in why and hook._CODE != "private-place"


def test_chat_records_that_cannot_be_listed_are_no_missing_folder(running, monkeypatch):
    """Found in review: _transcript says yes when unsure, so this was told as "no
    such folder" and written down as a private place. Refused either way."""
    monkeypatch.setattr("sys.argv", [*sys.argv[:3], "theo", sys.argv[4]])
    h.write(running, crewLinks=[{"from": "theo", "to": "file-agent", "allow": ["ask"],
                                 "askFirst": False}])
    record = running.home / "Documents" / "records"
    monkeypatch.setattr(hook, "_transcript_stores", lambda: [record])
    assert not hook._app_gate().refusal
    assert hook._reach_kind(str(record / "a")) == hook.TRANSCRIPTS_SAID
    decision, why = hook.decide(LIST, {"path": "~/Documents/records"})
    assert decision == "deny" and "no such folder" in why
    assert hook.decide(LIST, {"path": "~/Documents"})[0] == "allow"

    def fails():
        raise PermissionError
    monkeypatch.setattr(hook, "_transcript_stores", fails)
    for path in ("~/Documents", "~/Documents/records"):
        decision, why = hook.decide(LIST, {"path": path})
        assert decision == "deny" and "can't be listed now" in why, why
        assert "no such folder" not in why and hook._CODE != "private-place"


def test_the_words_change_and_no_decision_does(running, monkeypatch):
    """Every place, with each check in turn made to say why: refused before,
    refused still. The checks themselves are untouched, so it is enough that
    whatever one of them refuses is denied."""
    from pathlib import Path
    data = str(Path(running.data))
    places = [*PRIVATE, "~/Documents/nowhere", "~/Documents", "~", "/etc", "/", "", " ", "\n",
              "~root", "file:///etc/passwd", data, data + "/app-index", data + "/app-agents",
              data + "/confirmed", "x" * 5000, "~/Documents/\x1b[31m"]
    gate = hook._app_gate()
    refused = 0
    for tool, key in ((LIST, "path"), (SEARCH, "inside")):
        for p in places:
            args = {key: p, **({"words": "x"} if tool == SEARCH else {})}
            before = (hook.trash_check(tool, args, None)[0]
                      or hook.private_store_check(tool, args, None)[1]
                      or hook.exclusion_refusal(tool, args, gate, None)
                      or hook.rules_refusal(tool, args, gate, None)
                      or hook.reach_refusal(tool, args, gate, None))
            got = hook.decide(tool, args)[0]
            assert got == ("deny" if before else "allow"), (tool, p, before)
            refused += bool(before)
    assert refused > 20
    # Read keeps the words it had.
    assert "no file there" in hook.decide("Read", {"file_path": str(
        running.home / "Documents" / "private" / "x")})[1]


def test_what_the_index_says_is_not_cut_in_the_middle():
    """"It can miss files until this is d": the page drew the first 80 characters."""
    import appreport
    long = "Still building: 12,000 of about 49,000 files so far. It can miss files until this is done."
    page, _, _ = appsettings.load_page((FOLDER / "settings.json").read_bytes(), MANIFEST)
    got = appreport._status(page, {"index.rebuild": {"text": long, "problem": long}})
    assert got["index"]["text"] == long == got["index"]["problem"]
