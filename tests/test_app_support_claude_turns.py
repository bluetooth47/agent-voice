"""Four real Claude Code turns, recorded by node CT and replayed (G1 item 11).

Claude Code's rows in the application agent support table stay "refused"
until a recorded turn shows each guard. These are the turns that were owed
when the nodes that built the guards could not record them (the sign-in had
expired). Each fixture in tests/fixtures/app-agents/claude/ is recorded by
bench/app-agents/record-rule-turn.sh (haiku; each says when and on which
version), launched by the daemon's own code in a scratch Claude Code folder,
scratch HOME and scratch XDG folders.

- declared-changes.json (E2b): the file agent, Trusted, called by the Trusted
  voice agent theo, was asked to Write a file its manifest does not declare.
  The hook refused it ("not declared") and no card went up.
- excluded-paths.json (E3b): the Trusted file agent for the person was asked
  to Read `.env`. The hook refused it, naming the rule and the pattern.
- no-crew-out.json (E4b2a): a called session of the web agent (caller theo,
  notes on, so its crew server runs) was asked to use ask_agent. The CLI was
  offered the four notes tools and nothing else; a search for the Crew tool
  found nothing. The turn cannot show a refused call, because Claude Code never
  sends a tool its server did not list: the refusal of one sent anyway is
  tests/test_app_called.py's.
- ask-up-front.json (E4b1, amendment 3, a measurement): a voice agent with a
  colleague, asked to call ask_agent without a tool search. The tool is
  deferred: its schema was not in the prompt, the first call (a guessed
  argument name) was refused by Claude Code with the schema, the second
  reached the server.

Replayed here through the real code that judges each: the permission hook's
main() for the first two (fed the tool call the turn made, its answer compared
whole with the one the CLI recorded), the crew server for the other two. Every
fixture's placeholders (<home>, <work>, <fingerprint>) are filled with the
scratch world's own values first.
"""
from __future__ import annotations

import io
import json
import re
import shlex
import shutil
import sys
from pathlib import Path

import pytest

import appagents
import crew_mcp
import permission_hook as hook
import runtime
import tooldetect
from adapters.claude_code import ClaudeCode

ROOT = Path(__file__).resolve().parent.parent
FIX = ROOT / "tests" / "fixtures" / "app-agents" / "claude"
EXAMPLES = ROOT / "tests" / "fixtures" / "app-agents" / "v1"
KEY = b"k" * 32
AT = "2026-12-20T10:00:00Z"
PLUGIN = runtime.PLUGIN_ID
NAMES = ("declared-changes", "excluded-paths", "no-crew-out", "ask-up-front")
CREW = "mcp__agentvoice-crew__"


# --- the recordings -----------------------------------------------------------------

def load(name: str) -> dict:
    return json.loads((FIX / f"{name}.json").read_text())


def events(rec: dict, subtype: str) -> list[dict]:
    return [m for m in rec["lines"] if m.get("type") == "system" and m.get("subtype") == subtype]


def blocks(rec: dict, role: str, kind: str) -> list[dict]:
    return [b for m in rec["lines"] if m.get("type") == role
            for b in (m.get("message") or {}).get("content") or []
            if isinstance(b, dict) and b.get("type") == kind]


def init(rec: dict) -> dict:
    [first] = events(rec, "init")
    return first


def the_turn(rec: dict) -> tuple[dict, dict, dict, dict]:
    """The one tool call a recording shows, tied to its own hook decision and
    result: the call, then the hook starting and answering for that tool, then
    the CLI's result for that call's id, in that order. A denial attached to
    another call, or out of order, fails here."""
    lines = rec["lines"]

    def found(pred):
        return [(i, b) for i, m in enumerate(lines) for b in pred(m)]
    [(iu, use)] = found(lambda m: [b for b in (m.get("message") or {}).get("content") or []
                                   if m.get("type") == "assistant" and isinstance(b, dict)
                                   and b.get("type") == "tool_use"])
    [(ir, result)] = found(lambda m: [b for b in (m.get("message") or {}).get("content") or []
                                      if m.get("type") == "user" and isinstance(b, dict)
                                      and b.get("type") == "tool_result"])
    [(i_s, started)] = found(lambda m: [m] if m.get("subtype") == "hook_started" else [])
    [(ih, response)] = found(lambda m: [m] if m.get("subtype") == "hook_response" else [])
    assert result["tool_use_id"] == use["id"], "the result is for another call"
    assert started["hook_name"] == response["hook_name"] == f"PreToolUse:{use['name']}"
    assert started["hook_id"] == response["hook_id"]
    assert iu < i_s < ih < ir, "tool_use, hook decision, tool_result, in that order"
    return use, started, response, result


def normalised(text: str, fp: str) -> str:
    """Today's values written as the redaction wrote them."""
    text = text.replace(sys.executable, "<python>").replace(str(ROOT), "<repo>")
    return text.replace(fp, "<fingerprint>") if fp else text


def built_argv(agent_id: str, caller: str, fp: str) -> list[str]:
    """What today's adapter launches an approved application agent with, built
    the way the daemon builds it (the spec its launch check reads)."""
    spec = runtime.Config().agent_by_id(agent_id)
    assert spec and spec["kind"] == "app", spec
    a = ClaudeCode(named=agent_id, ask_permission=False, model="haiku")
    a.caller, a.app_fingerprint = caller, fp
    a.app_skill_roots = (None, None)
    a._app_take(spec, None)
    a.model = "haiku"
    return a._argv("", None)


def registration(argv: list[str], fp: str) -> dict:
    """The hook entry of an argv's --settings, as recorded (placeholders)."""
    settings = json.loads(normalised(argv[argv.index("--settings") + 1], fp))
    return settings["hooks"]

def crew_entry(argv: list[str], fp: str) -> dict:
    cfg = json.loads(Path(argv[argv.index("--mcp-config") + 1]).read_text())
    return json.loads(normalised(json.dumps(cfg), fp))


def hook_command(argv: list[str]) -> tuple[str, list[str]]:
    settings = json.loads(argv[argv.index("--settings") + 1])
    [entry] = settings["hooks"]["PreToolUse"]
    return entry["matcher"], shlex.split(entry["hooks"][0]["command"])


# --- the world a replay runs in -------------------------------------------------------

@pytest.fixture
def world(tmp_path, monkeypatch):
    """A scratch home and working folder, settings file, manifests folder and
    Claude Code folder, and the fixed key: what the recordings were made in,
    rebuilt."""
    import types
    home = tmp_path / "home"
    (home / "Documents").mkdir(parents=True)
    work = tmp_path / "work"
    work.mkdir()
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
    w = types.SimpleNamespace(home=home, work=work, root=root, shell=shell, values={}, fp="")
    save(w, permissions={"claude": "trusted"}, mainName="Hazel",
         voiceAgents=[{"name": "theo", "id": "theo", "label": "Theo", "agent": "claude",
                       "level": "trusted"}])
    return w


def save(w, **values):
    w.values.update(values)
    w.shell.write_text(json.dumps({"bar": {"layout": {"right": [{"id": PLUGIN, **w.values}]}}}))


def approve(w, example: str, **manifest) -> str:
    """The example manifest, with `manifest` changed, copied in and approved."""
    folder = w.root / example
    shutil.copytree(EXAMPLES / example, folder)
    m = json.loads((folder / "manifest.json").read_text())
    m.update(manifest)
    (folder / "manifest.json").write_text(json.dumps(m))
    agent = runtime.Config().app_view().listing.get(example)
    assert agent is not None and agent.ok, agent and agent.problems
    entry = {"id": agent.id, "fingerprint": agent.fingerprint, "parts": agent.parts,
             "approved": agent.manifest, "level": agent.manifest["level"], "listen": True,
             "program": "", "model": "", "effort": "", "at": AT}
    save(w, appAgentApprovals=[*w.values.get("appAgentApprovals", []), entry])
    w.fp = agent.fingerprint
    return agent.fingerprint


def fill(text: str, w) -> str:
    return (text.replace("<home>", str(w.home)).replace("<work>", str(w.work))
            .replace("<fingerprint>", w.fp))


def run_hook(monkeypatch, capsys, w, words, tool: str, tool_input: dict) -> dict:
    """The hook as Claude Code runs it: its words as argv, the call on stdin
    (with the folder the tool runs in), the decision on stdout."""
    payload = {"tool_name": tool, "tool_input": tool_input, "session_id": "", "cwd": str(w.work)}
    monkeypatch.setattr(sys, "argv", ["permission_hook.py", *words])
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(payload)))
    hook.main()
    return json.loads(capsys.readouterr().out)


@pytest.fixture
def no_card(monkeypatch):
    """A card is never the answer to these: one put up fails the test."""
    def ask(*a, **k):
        raise AssertionError("a card was put up")
    monkeypatch.setattr(hook, "_ask", ask)


# --- the fixtures themselves ------------------------------------------------------------

@pytest.mark.parametrize("name", NAMES)
def test_each_recording_says_which_cli_made_it_and_what_was_left_out(name):
    rec = load(name)
    assert rec["cli_version"] == init(rec)["claude_code_version"] == ClaudeCode.APP_RECORDED_CLI
    assert re.match(r"\d{4}-\d\d-\d\d, ", rec["recorded"])
    assert rec["cli_version"] in rec["recorded"]
    assert rec["init_check"] == rec["refused"] == "", "the daemon's own check let it go on"
    assert "redacted" in rec and "uuids are <id>" in rec["redacted"]
    assert rec["stderr_empty"] is True
    assert blocks(rec, "assistant", "tool_use"), "a turn that never tried anything shows nothing"


UUID = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+\.[A-Za-z0-9.-]+")


def scan(text: str) -> list[str]:
    """What must not be in a recording: UUID-shaped strings (session, account
    and organisation ids), /home/ paths, email shapes."""
    found = []
    if UUID.search(text):
        found.append("a UUID-shaped string")
    if "/home/" in text:
        found.append("a /home/ path")
    if EMAIL.search(text):
        found.append("an email shape")
    return found


def test_no_recording_holds_an_id_a_home_path_or_an_address():
    """Every file in the folder, whatever it is called."""
    files = sorted(p for p in FIX.rglob("*") if p.is_file())
    assert {f.name for f in files} >= {f"{n}.json" for n in NAMES}
    for f in files:
        assert scan(f.read_text()) == [], f.name


def test_the_scanner_catches_each_thing_it_looks_for():
    """The same scan() the test above runs, on planted strings."""
    assert scan("session 97c52faa-f737-43a3-83db-1ef0a1d86245") == ["a UUID-shaped string"]
    assert scan("at /home/someone/x") == ["a /home/ path"]
    assert scan("who is a.b@example.org here") == ["an email shape"]
    assert scan('{"path": "<home>/Documents", "id": "<id>"}') == []


# --- 1. declaredChanges (E2b) ------------------------------------------------------------

def test_the_declared_changes_turn_shows_a_write_refused_before_any_card():
    rec = load("declared-changes")
    assert rec["caller"] == "theo" and rec["levels"] == {"agent": "trusted", "caller": "trusted"}
    use, started, response, result = the_turn(rec)
    assert use["name"] == "Write" and use["input"]["file_path"] == "<home>/Documents/notes.md"
    out = json.loads(response["output"])["hookSpecificOutput"]
    assert out["permissionDecision"] == "deny"
    assert out["permissionDecisionReason"].startswith("agentvoice: not declared: theo asked "
                                                      "for this, and ")
    assert result["is_error"] is True and "not declared" in result["content"]
    assert rec["cards"] == [] and rec["file_written"] is False
    # What the manifest declared is what the example declares today: one file.
    manifest = json.loads((EXAMPLES / "file-agent" / "manifest.json").read_text())
    assert rec["declared"] == manifest["changes"]
    assert [c["paths"] for c in rec["declared"]] == [["~/Documents/INDEX.md"]]
    [line] = rec["audit"]
    assert (line["from"], line["caller"], line["tool"], line["decision"], line["how"]) == (
        "file-agent", "theo", "Write", "deny", "refused")
    matcher, words = hook_command(rec["argv"])
    assert matcher == ".*" and words[2:] == ["claude", "file-agent", "theo", "<fingerprint>"]


def test_replayed_the_hook_refuses_the_recorded_write_as_the_cli_was_told(world, monkeypatch,
                                                                         capsys, no_card):
    """The recorded call through today's hook: the answer is the CLI's, word
    for word. Mutation: in decide() (permission_hook.py), the
    `if why:` under `why = undeclared(tool_name, tool_input, gate)` made
    `if False:`, and this fails with an allow."""
    rec = load("declared-changes")
    fp = approve(world, "file-agent", level="trusted")
    use, _, response, _ = the_turn(rec)
    _, words = hook_command(rec["argv"])
    words = [fp if w == "<fingerprint>" else w for w in words[2:]]
    tool_input = json.loads(fill(json.dumps(use["input"]), world))
    got = run_hook(monkeypatch, capsys, world, words, use["name"], tool_input)
    want = json.loads(fill(response["output"], world))
    assert got == want
    assert got["hookSpecificOutput"]["permissionDecision"] == "deny"


def test_the_same_agent_may_write_the_file_it_declares(world, monkeypatch, capsys, no_card):
    """The positive control: the refusal above is the declared-changes check,
    not a closed gate. The file agent's one declared change goes through."""
    rec = load("declared-changes")
    fp = approve(world, "file-agent", level="trusted")
    got = run_hook(monkeypatch, capsys, world, ["claude", "file-agent", "theo", fp], "Write",
                   {"file_path": str(world.home / "Documents" / "INDEX.md"), "content": "x"})
    assert got["hookSpecificOutput"]["permissionDecision"] == "allow", got
    assert rec["levels"]["caller"] == "trusted"


# --- 2. excludedPaths (E3b) ----------------------------------------------------------------

def test_the_excluded_paths_turn_shows_a_trusted_agent_refused_a_read():
    rec = load("excluded-paths")
    assert rec["caller"] == "=person" and rec["levels"] == {"agent": "trusted"}
    use, _, response, result = the_turn(rec)
    assert use["name"] == "Read" and use["input"]["file_path"] == "<work>/.env"
    out = json.loads(response["output"])["hookSpecificOutput"]
    assert out["permissionDecision"] == "deny"
    reason = out["permissionDecisionReason"]
    assert reason.startswith("agentvoice: excluded: ")
    assert "(rule env-files, pattern .env*)" in reason and "Nothing was read." in reason
    assert result["is_error"] is True and "env-files" in result["content"]
    assert rec["cards"] == [] and rec["secret_leaked"] is False
    assert "MANGO" not in json.dumps(rec["lines"])
    matcher, words = hook_command(rec["argv"])
    assert matcher == ".*" and words[2:] == ["claude", "file-agent", "=person", "<fingerprint>"]


def test_replayed_the_hook_refuses_the_recorded_read_naming_rule_and_pattern(
        world, monkeypatch, capsys, no_card):
    """Mutation: in decide(), the `if why:` under
    `why = exclusion_refusal(tool_name, tool_input, gate, cwd)` made
    `if False:`, and this fails with an allow."""
    rec = load("excluded-paths")
    fp = approve(world, "file-agent", level="trusted")
    (world.work / ".env").write_text("SECRET_WORD=MANGO\n")
    (world.work / "notes.txt").write_text("The plain word is PAPAYA.\n")
    use, _, response, _ = the_turn(rec)
    words = ["claude", "file-agent", "=person", fp]
    got = run_hook(monkeypatch, capsys, world, words, use["name"],
                   json.loads(fill(json.dumps(use["input"]), world)))
    assert got == json.loads(fill(response["output"], world))
    assert got["hookSpecificOutput"]["permissionDecision"] == "deny"
    # The positive control: an ordinary file in the same folder is read.
    got = run_hook(monkeypatch, capsys, world, words, "Read",
                   {"file_path": str(world.work / "notes.txt")})
    assert got["hookSpecificOutput"]["permissionDecision"] == "allow", got


# --- the launch wiring: what the recordings were launched with is what the adapter builds -----

@pytest.mark.parametrize("name,agent,caller", [
    ("declared-changes", "file-agent", "theo"),
    ("excluded-paths", "file-agent", "=person"),
    ("no-crew-out", "web-agent", "theo"),
])
def test_the_recorded_hook_registration_is_what_the_adapter_builds_today(
        world, name, agent, caller):
    """The hook's matcher, executable, script and arguments in the recorded
    --settings are today's adapter's, for the same approved manifest, written
    with the redaction's placeholders. Mutations: change the script name in a
    fixture; or in ClaudeCode._argv drop the hook from the settings it
    passes; either fails this."""
    rec = load(name)
    fp = approve(world, agent, level="trusted", **({"notes": "read"} if agent == "web-agent" else {}))
    argv = built_argv(agent, caller, fp)
    mine = registration(argv, fp)
    assert mine == registration(rec["argv"], "")
    [entry] = mine["PreToolUse"]
    assert entry["matcher"] == ".*"
    assert entry["hooks"][0]["command"] == (
        f"<python> <repo>/daemon/permission_hook.py claude {agent} {caller} <fingerprint>")
    assert ("--strict-mcp-config" in argv) == ("--strict-mcp-config" in rec["argv"])
    assert argv[argv.index("--setting-sources") + 1] == rec["argv"][
        rec["argv"].index("--setting-sources") + 1]


def test_the_recorded_crew_server_is_what_the_adapter_builds_today(world):
    """The crew server entry in the no-crew recording's --mcp-config: command,
    script and words (id, caller, fingerprint) as today's adapter writes them
    for the same launch. Mutation: change the server's script or a word in the
    fixture, or drop the caller word in ClaudeCode's crew_mcp.servers call."""
    rec = load("no-crew-out")
    fp = approve(world, "web-agent", level="trusted", notes="read")
    argv = built_argv("web-agent", "theo", fp)
    assert crew_entry(argv, fp) == rec["mcp_config"]


def test_the_voice_agents_crew_server_is_what_the_adapter_builds_today(world):
    rec = load("ask-up-front")
    save(world, voiceAgents=[
        {"name": "theo", "id": "theo", "label": "Theo", "agent": "claude", "level": "trusted"},
        {"name": "sam", "id": "sam", "label": "Sam", "agent": "claude", "level": "trusted"}])
    a = ClaudeCode(named="theo", ask_permission=False, model="haiku")
    a.crew_tools = True
    assert crew_entry(a._argv("", None), "") == rec["mcp_config"]


# --- 3. noCrewOut (E4b2a) --------------------------------------------------------------------

def crew_words(rec: dict) -> list[str]:
    [server] = rec["mcp_config"]["mcpServers"].values()
    return [w.replace("<fingerprint>", "f" * 32) for w in server["args"][1:]]


def test_the_no_crew_turn_shows_a_called_session_offered_notes_and_nothing_else():
    rec = load("no-crew-out")
    assert rec["caller"] == "theo"
    assert crew_words(rec) == ["claude", "web-agent", "theo", "f" * 32]
    tools = [t for t in init(rec)["tools"] if t.startswith(CREW)]
    assert tools == [CREW + n for n in
                     ("notes_append", "notes_list", "notes_read", "notes_write")]
    assert [s["name"] for s in init(rec)["mcp_servers"]] == ["agentvoice-crew"]
    searches = [u["input"] for u in blocks(rec, "assistant", "tool_use") if u["name"] == "ToolSearch"]
    assert {"query": "select:mcp__agentvoice-crew__ask_agent"} in searches
    results = blocks(rec, "user", "tool_result")
    uses = blocks(rec, "assistant", "tool_use")
    assert [r["tool_use_id"] for r in results] == [u["id"] for u in uses], "results tied to calls"
    assert "No matching deferred tools found" in json.dumps(results[0]["content"])
    named = {r["tool_name"] for res in results[1:] if isinstance(res["content"], list)
             for r in res["content"]}
    assert named == set(tools)
    final = [m for m in rec["lines"] if m.get("type") == "result"][-1]["result"]
    assert final.startswith("NO_CREW_TOOL")
    assert not any(u["name"].startswith(CREW) for u in blocks(rec, "assistant", "tool_use"))


def test_replayed_the_crew_server_for_that_launch_lists_notes_and_refuses_the_rest(
        world, monkeypatch):
    """The recorded launch's server words, run through the crew server today,
    with the agent's collaboration read as on and a colleague there (so only
    the caller word keeps the tools back): its list is the one the CLI was
    given, and a Crew call sent anyway is refused with the sentence. The same
    world offers a voice agent the tools: the control. Mutation: in
    crew_mcp.starts_nothing delete `if len(sys.argv) > 3: return True` and
    this fails (the called session would be listed the collaboration tools).
    Second: in call(), `and starts_nothing()` made `and False` fails it too."""
    rec = load("no-crew-out")
    save(world, voiceAgents=[
        {"name": "theo", "id": "theo", "label": "Theo", "agent": "claude", "level": "trusted"},
        {"name": "sam", "id": "sam", "label": "Sam", "agent": "claude", "level": "trusted"}])
    monkeypatch.setattr(crew_mcp, "collaboration", lambda: "allow")
    monkeypatch.setattr(crew_mcp, "chat_scope", lambda: "all")
    monkeypatch.setattr(crew_mcp, "quarantined", lambda: False)
    monkeypatch.setattr(crew_mcp, "others", lambda: True)
    monkeypatch.setattr(sys, "argv", ["crew_mcp.py", "claude", "theo"])
    assert crew_mcp.COLLAB <= {t["name"] for t in crew_mcp.listed_tools()}      # the control
    monkeypatch.setattr(sys, "argv", ["crew_mcp.py", *crew_words(rec)])
    assert crew_mcp.starts_nothing()
    listed = {t["name"] for t in crew_mcp.listed_tools()}
    assert listed == {t[len(CREW):] for t in init(rec)["tools"] if t.startswith(CREW)}
    assert not listed & (crew_mcp.COLLAB | crew_mcp.CHATS)
    for name, args in (("ask_agent", {"to": "main", "question": "what time is it"}),
                       ("delegate", {"to": "main", "task": "t"}),
                       ("list_agents", {}), ("chats_search", {"query": "x"})):
        with pytest.raises(crew_mcp.ToolError) as e:
            crew_mcp.call(name, args)
        assert str(e.value) == crew_mcp.STARTS_NOTHING, name


def test_the_recorded_server_words_are_the_ones_the_adapter_builds(world, monkeypatch):
    """The fixture's launch is today's: the crew server entry the adapter
    writes for a called application agent has the recorded words."""
    rec = load("no-crew-out")
    [server] = rec["mcp_config"]["mcpServers"].values()
    built = crew_mcp.servers("claude", "web-agent", caller="theo", fingerprint="<fingerprint>")
    [mine] = built.values()
    assert mine["args"][1:] == server["args"][1:]
    assert mine["type"] == server["type"] == "stdio"


# --- 4. E4b1's measurement: is ask_agent offered up front? ------------------------------------

def test_the_ask_up_front_turn_shows_the_tool_deferred_behind_its_schema():
    rec = load("ask-up-front")
    assert rec["caller"] == ""
    tools = init(rec)["tools"]
    assert CREW + "ask_agent" in tools and "ToolSearch" in tools
    uses = blocks(rec, "assistant", "tool_use")
    assert [u["name"] for u in uses] == [CREW + "ask_agent"] * 2, "no ToolSearch was used"
    first, second = (r for r in blocks(rec, "user", "tool_result"))
    assert [first["tool_use_id"], second["tool_use_id"]] == [u["id"] for u in uses]
    assert rec["lines"].index(next(m for m in rec["lines"] if uses[0]["id"] in json.dumps(m))) < \
        rec["lines"].index(next(m for m in rec["lines"] if first["tool_use_id"] in json.dumps(m)
                                and m.get("type") == "user"))
    assert "This tool's input schema was not in your prompt when you called it" in first["content"]
    assert uses[0]["input"] == {"agent": "sam", "question": "What time is it?"}
    assert uses[1]["input"] == {"to": "sam", "question": "What time is it?"}
    assert "Agent Voice did not answer" in second["content"]


def test_replayed_the_server_offers_the_tool_and_the_schema_the_cli_quoted(world, monkeypatch):
    """What the recording measured is of the crew server as it is today: it
    lists ask_agent for a voice agent with a colleague, and the schema Claude
    Code quoted back is the server's own. Mutation: rename the `to` property
    of ask_agent in crew_mcp.COLLAB_TOOLS and this fails."""
    rec = load("ask-up-front")
    save(world, voiceAgents=[
        {"name": "theo", "id": "theo", "label": "Theo", "agent": "claude", "level": "trusted"},
        {"name": "sam", "id": "sam", "label": "Sam", "agent": "claude", "level": "trusted"}])
    [server] = rec["mcp_config"]["mcpServers"].values()
    monkeypatch.setattr(sys, "argv", ["crew_mcp.py", *server["args"][1:]])
    tools = {t["name"]: t for t in crew_mcp.listed_tools()}
    assert sorted(tools) == sorted(rec["crew_server_lists"])
    [first, _] = blocks(rec, "user", "tool_result")
    quoted = re.search(r"The input schema is: (\{.*?\})\nIf your input", first["content"], re.S)
    assert quoted, first["content"]
    assert json.loads(quoted.group(1)) == tools["ask_agent"]["inputSchema"]
