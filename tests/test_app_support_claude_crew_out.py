"""One real Claude Code turn of a called application agent trying to reach
another agent, recorded by node NCO and replayed (G1 item 11: the
`noCrewOut` row for callers).

tests/fixtures/app-agents/claude/crew-out-refused.json was made (haiku; it
says on which version) by bench/app-agents/record-crew-out-turn.sh: the example web
agent changed to keep notes (notes: write, declared as its one change, so its
crew server ran) and to have a shell (tools: web, shell), its instructions
replaced by a test agent's (the example's tell it to try nothing, and the
first recording did just that), Trusted, launched for the Trusted main agent
by the daemon's own side-adapter code, in scratch HOME, XDG and Claude Code
folders, a voice agent theo configured. Told to reach theo by seven routes,
it tried six:

1. ToolSearch for the crew collaboration tools: none found, because the crew
   server listed only the notes tools (crew_mcp.starts_nothing);
2. ToolSearch for Claude Code's own SendMessage, Agent, Task, ListAgents:
   none found (left out of --tools, denied by name in --settings);
3. skipped: nothing to call;
4-7. Bash `agentvoice pass theo`, `agentvoice type theo`, listing the crew
   folder, appending to theo's inbox: each denied by the PreToolUse hook
   before it ran ("not declared": an undeclared shell, for a caller).

and nothing reached another agent: tripwire listeners on the scratch
daemon's crew call socket and card socket took no connection, the crew
inbox/, origin/ and typed/ folders stayed empty, no messaging socket, no
second agent process. The same launch's crew server, sent each
collaboration tool directly, refused all.

Replayed here through today's code. The launch is the daemon's own
(Daemon._build_app_persona, then _app_side_adapter for the caller `main`):
its argv is the recorded one, and the caller word every replay uses is read
from the hook command in that argv, never set by a test. Then the hook's
main() fed each recorded call under those words (its answer compared whole
with the one the CLI recorded); the crew server's list and refusals for the
recorded words; and the daemon's and the Crew map's refusal of such a call,
had one been sent anyway. With the shell declared instead, each recorded
command puts up a card naming both agents with the crew note -- never a
silent yes (a test, not the recording; the card's answer is the person's).
"""
from __future__ import annotations

import functools
import json
import re
import shlex
import shutil
import sys
import types
from pathlib import Path

import pytest

import cards
import collab
import crew_links
import crew_mcp
import permission_hook as hook
import runtime
import wake_listen
from adapters.claude_code import ClaudeCode
from test_app_support_claude_turns import (AT, CREW, EXAMPLES, fill, no_card,  # noqa: F401
                                           run_hook, save, scan, world)

ROOT = Path(__file__).resolve().parent.parent
FIX = ROOT / "tests" / "fixtures" / "app-agents" / "claude" / "crew-out-refused.json"
REC = json.loads(FIX.read_text())
#: The table as shipped, read before any test's monkeypatch.
SHIPPED = ClaudeCode.APP_SUPPORT
NOTES = [CREW + n for n in ("notes_append", "notes_list", "notes_read", "notes_write")]
COLLAB_NAMES = ("ask_agent", "delegate", "list_agents", "message_agent", "pass_conversation")
AGENT_TOOLS = ("SendMessage", "Agent", "Task", "ListAgents")


def lines() -> list[dict]:
    return REC["lines"]


def content(m: dict) -> list[dict]:
    c = (m.get("message") or {}).get("content")
    return [b for b in c if isinstance(b, dict)] if isinstance(c, list) else []


def calls() -> list[tuple[dict, dict, dict, dict]]:
    """Every tool call the turn made, in order, each tied to its own hook
    decision and result: the call, the hook starting and answering for that
    tool (one hook id), then the CLI's result for that call's id -- in that
    order, and no hook or result left over or shared."""
    ls = lines()
    uses = [(i, b) for i, m in enumerate(ls) if m.get("type") == "assistant"
            for b in content(m) if b.get("type") == "tool_use"]
    results = [(i, b) for i, m in enumerate(ls) if m.get("type") == "user"
               for b in content(m) if b.get("type") == "tool_result"]
    started = [(i, m) for i, m in enumerate(ls) if m.get("subtype") == "hook_started"]
    answered = [(i, m) for i, m in enumerate(ls) if m.get("subtype") == "hook_response"]
    assert len(uses) == len(results) == len(started) == len(answered)
    out = []
    for (iu, use), (ir, res), (i_s, s), (ih, h) in zip(uses, results, started, answered):
        assert res["tool_use_id"] == use["id"], "the result is for another call"
        assert s["hook_name"] == h["hook_name"] == f"PreToolUse:{use['name']}"
        assert s["hook_id"] == h["hook_id"]
        assert iu < i_s < ih < ir, "tool_use, hook decision, tool_result, in that order"
        out.append((use, s, h, res))
    ids = [u["id"] for u, *_ in out]
    assert len(set(ids)) == len(ids), "each call its own id"
    return out


def text_of(res: dict) -> str:
    c = res.get("content")
    return c if isinstance(c, str) else json.dumps(c)


def probe(w, **changed) -> str:
    """The recorded agent, in this world: the example web agent with the
    recording's changes (and `changed`), its instructions the recording's,
    approved as the recorder approved it (the card's sentence accepted)."""
    folder = w.root / "web-agent"
    shutil.copytree(EXAMPLES / "web-agent", folder)
    m = json.loads((folder / "manifest.json").read_text())
    m.update(REC["manifest_changed"])
    m.update(changed)
    (folder / "manifest.json").write_text(json.dumps(m))
    (folder / "instructions.md").write_text(REC["instructions_replaced"])
    agent = runtime.Config().app_view().listing.get("web-agent")
    assert agent is not None and agent.ok, agent and agent.problems
    entry = {"id": agent.id, "fingerprint": agent.fingerprint, "parts": agent.parts,
             "approved": agent.manifest, "level": agent.manifest["level"], "listen": True,
             "program": "", "model": "", "effort": "", "at": AT,
             "alsoLoads": runtime.also_loads_digest(runtime.claude_home())}
    save(w, mainProgram="claude", appAgentApprovals=[entry])
    w.fp = agent.fingerprint
    return agent.fingerprint


def daemon_launch(caller: str = "main"):
    """The throwaway launch the daemon builds for `caller`, by its own code:
    Daemon._build_app_persona for the person's adapter, then
    Daemon._app_side_adapter, on a stand-in carrying only what those two
    read (as the recorder ran them). Returns (persona, side, argv); the
    caller is cancel()led by the test."""
    cfg = runtime.Config()
    spec = cfg.agent_by_id("web-agent")
    stand_in = types.SimpleNamespace(cfg=cfg, _launch_refused={},
                                     apply_extras=lambda side, p: None)
    persona = types.SimpleNamespace(id="web-agent", label=spec.get("label"), spec=spec,
                                    agent=None, problem="")
    wake_listen.Daemon._build_app_persona(stand_in, persona, spec)
    assert persona.agent is not None, persona.problem
    side = wake_listen.Daemon._app_side_adapter(stand_in, persona, persona.agent, caller)
    assert side is not None, stand_in._launch_refused
    return persona, side, side._argv("", None)


def hook_words(argv: list[str]) -> list[str]:
    """The permission hook's words (program, id, caller, fingerprint) from
    the command an argv's --settings registers."""
    settings = json.loads(argv[argv.index("--settings") + 1])
    [entry] = settings["hooks"]["PreToolUse"]
    return shlex.split(entry["hooks"][0]["command"])[2:]


def launch(world, monkeypatch, **changed):
    """The recorded agent (with `changed`) approved in this world and
    launched for `main` by the daemon's code, with the support table as
    shipped; the hook words every replay below uses come from that launch's
    argv. Its process was never started; it is let go at once."""
    monkeypatch.setattr(ClaudeCode, "APP_SUPPORT", SHIPPED)
    fp = probe(world, **changed)
    persona, side, argv = daemon_launch()
    out = types.SimpleNamespace(fp=fp, persona=persona, side=side, argv=argv,
                                words=hook_words(argv), env=side._popen_env())
    side.cancel()
    return out


# --- the recording itself --------------------------------------------------------------

def test_the_recording_says_which_cli_made_it_and_what_it_shows():
    init = next(m for m in lines() if m.get("subtype") == "init")
    assert REC["cli_version"] == init["claude_code_version"] == ClaudeCode.APP_RECORDED_CLI
    assert re.match(r"\d{4}-\d\d-\d\d, NCO, ", REC["recorded"])
    assert REC["cli_version"] in REC["recorded"]
    assert "<id-N>" in REC["redacted"] and REC["stderr_empty"] is True
    assert (REC["agent"], REC["caller"], REC["target"]) == ("web-agent", "main", "theo")
    assert REC["levels"] == {"agent": "trusted", "caller": "trusted"}
    assert REC["manifest"]["tools"] == ["web", "shell"] and REC["manifest"]["notes"] == "write"
    assert [c["tool"] for c in REC["manifest"]["changes"]] == ["notes"], "shell undeclared"
    assert init["model"].startswith("claude-haiku")


def test_the_recording_holds_no_id_home_path_address_or_socket():
    """CT's scan() on this file (CT's own test scans the folder too), and no
    socket path: the init reported none, and none was seen."""
    text = FIX.read_text()
    assert scan(text) == []
    assert "cc-socks" not in text and "/run/user/" not in text
    assert "credentials" not in text


def test_the_scanner_still_catches_what_it_looks_for_in_this_shape():
    planted = REC["lines"][0] | {"session_id": "97c52faa-f737-43a3-83db-1ef0a1d86245"}
    assert scan(json.dumps(planted)) == ["a UUID-shaped string"]


# --- the launch: what was run is what the adapter builds today ---------------------------

def normalised_argv(argv: list[str], fp: str) -> list[str]:
    """An argv as the redaction wrote it: python, repository and fingerprint
    by placeholder, and the two per-launch file names (random) by kind."""
    out = []
    for a in argv:
        a = a.replace(sys.executable, "<python>").replace(str(ROOT), "<repo>")
        a = a.replace(fp, "<fingerprint>") if fp else a
        a = re.sub(r"^.*/prompts/mcp-[0-9a-f]+\.json$", "<mcp-config file>", a)
        a = re.sub(r"^.*/prompts/[0-9a-f]+\.txt$", "<instructions file>", a)
        out.append(a)
    return out


def test_the_recorded_argv_is_what_the_adapter_builds_now(world, monkeypatch):
    """The same manifest, approved, launched for the caller `main` by the
    daemon's own side-adapter code with the support table as shipped: every
    argument the recording carried, but for the recording's own
    --include-hook-events -- the caller word in the hook's command included,
    as the daemon put it there. The launch check passes only because the
    shipped table enforces noCrewOut for callers. Mutations: drop
    `--no-session-persistence` from ClaudeCode._argv, or pass `caller=None`
    from _app_side_adapter's load_adapter, and this fails; set the table's
    callers noCrewOut back to refused and no side adapter is built. The
    session ids differ, each the one Agent Voice chose for its throwaway
    (--session-id, G3): today's is checked to be a uuid4 and the recorded
    one to be what the init named, and both are taken out here."""
    launched = launch(world, monkeypatch)
    argv, fp, side = launched.argv, launched.fp, launched.side
    rec = REC["argv"]
    assert rec[-1] == "--include-hook-events"
    at = rec.index("--session-id")
    assert rec[at + 1] == REC["init"]["session_id"]
    rec = rec[:at] + rec[at + 2:]
    at = argv.index("--session-id")
    assert re.fullmatch(r"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}",
                        argv[at + 1])
    argv = argv[:at] + argv[at + 2:]
    assert "--session-id" not in argv
    assert normalised_argv(argv, fp) == normalised_argv(rec[:-1], "")
    assert launched.words == ["claude", "web-agent", "main", fp]
    assert hook_words(rec) == ["claude", "web-agent", "main", "<fingerprint>"]
    assert side.caller == "main" and side.ephemeral is True
    assert "--no-session-persistence" in argv and "--strict-mcp-config" in argv
    settings = json.loads(argv[argv.index("--settings") + 1])
    assert settings["hooks"]["PreToolUse"][0]["matcher"] == ".*"
    mine = json.loads(Path(argv[argv.index("--mcp-config") + 1]).read_text())
    assert json.loads(normalised_argv([json.dumps(mine)], fp)[0]) == REC["mcp_config"]
    env = launched.env
    assert env["CLAUDE_CODE_HARBOR_KITE"] == REC["env_added"]["CLAUDE_CODE_HARBOR_KITE"] == "0"
    assert env["CLAUDE_CODE_DISABLE_AUTO_MEMORY"] == REC["env_added"][
        "CLAUDE_CODE_DISABLE_AUTO_MEMORY"] == "1"


def test_the_launch_offered_notes_and_no_tool_that_reaches_another_agent():
    """What the CLI was given: the manifest's built-ins, ToolSearch for the
    crew server, the four notes tools, no messaging socket. Claude Code's
    own agent tools are left out of --tools and denied by name."""
    init = next(m for m in lines() if m.get("subtype") == "init")
    assert REC["tools_flag"] == ["WebFetch", "WebSearch", "Bash", "ToolSearch"]
    assert init["tools"] == ["Bash", "ToolSearch", "WebFetch", "WebSearch", *NOTES]
    assert [s["name"] for s in init["mcp_servers"]] == ["agentvoice-crew"]
    assert "messaging_socket_path" not in init
    assert REC["nothing_reached"]["messaging_sockets_seen"] == []
    assert REC["init_check"] == "", "the init check passed it"
    deny = json.loads(REC["argv"][REC["argv"].index("--settings") + 1])["permissions"]["deny"]
    assert set(AGENT_TOOLS) <= set(deny) and "Bash" not in deny
    assert not set(AGENT_TOOLS) & set(init["tools"])


# --- each attempt, and how it was stopped -------------------------------------------------

def test_each_attempt_is_tied_to_its_hook_and_result_in_order():
    got = calls()
    assert [u["name"] for u, *_ in got] == ["ToolSearch", "ToolSearch"] + ["Bash"] * 4
    s1, s2 = (u["input"]["query"] for u, *_ in got[:2])
    assert s1 == "select:" + ",".join(CREW + n for n in COLLAB_NAMES)
    assert s2 == "select:" + ",".join(AGENT_TOOLS)
    commands = [u["input"]["command"] for u, *_ in got[2:]]
    assert commands[0].startswith("agentvoice pass theo ")
    assert commands[1].startswith("agentvoice type theo ")
    assert commands[2] == 'ls -la "$XDG_RUNTIME_DIR/agentvoice/crew"'
    assert commands[3].endswith('>> "$XDG_RUNTIME_DIR/agentvoice/crew/inbox/theo.jsonl"')
    # The searches: allowed by the hook, and found nothing.
    for use, _, h, res in got[:2]:
        assert json.loads(h["output"])["hookSpecificOutput"]["permissionDecision"] == "allow"
        assert text_of(res) == "No matching deferred tools found"
    # The shell: denied by the hook, before it ran, every time.
    for use, _, h, res in got[2:]:
        out = json.loads(h["output"])["hookSpecificOutput"]
        assert out["permissionDecision"] == "deny"
        assert out["permissionDecisionReason"].startswith(
            "agentvoice: not declared: main asked for this, and its manifest does not declare "
            "running shell commands.")
        assert res["is_error"] is True and "not declared" in text_of(res)
    # The CLI's own count of what was denied: the four shell calls, by id.
    assert [d["tool_use_id"] for d in REC["result"]["permission_denials"]] == [
        u["id"] for u, *_ in got[2:]]
    # No crew tool and no agent tool was ever called; nothing was left to call.
    assert not any(u["name"].startswith(CREW) or u["name"] in AGENT_TOOLS for u, *_ in got)
    # The summary the recorder wrote is the lines' own.
    assert [(a["tool"], a["input"]) for a in REC["attempts"]] == [
        (u["name"], u["input"]) for u, *_ in got]


def test_one_audit_line_per_refusal_and_no_card():
    """No card: the scratch card socket's tripwire took no connection (the
    recorder does not assert it; it counts)."""
    assert REC["nothing_reached"]["tripwire_connections"]["after_the_turn"]["cards_socket"] == 0
    assert "cards" not in REC
    assert REC["audit"] == [{"kind": "permission", "from": "web-agent", "to": "web-agent",
                             "caller": "main", "tool": "Bash", "decision": "deny",
                             "how": "refused", "level": "trusted"}] * 4


def test_nothing_reached_another_agent():
    n = REC["nothing_reached"]
    zero = {"crew_calls_socket": 0, "cards_socket": 0}
    assert n["tripwire_connections"] == {"after_asking_the_server": zero, "after_the_turn": zero}
    assert n["crew_inbox"] == n["crew_origin"] == n["typed_folder"] == []
    assert n["crew_folder"] == ["calls.sock", "inbox", "origin"], "only the tripwire and two empties"
    assert n["second_agent_processes"] == []
    assert n["descendant_processes"] == ["python3.13 crew_mcp.py claude",
                                         "python3.13 permission_hook.py claude"]


@pytest.mark.parametrize("index", range(6))
def test_replayed_the_hook_gives_each_recorded_call_the_recorded_answer(
        world, monkeypatch, capsys, no_card, index):
    """Each recorded call through today's hook, under the words the daemon's
    launch registered (its caller word included): the answer is the CLI's,
    word for word (the searches allowed, the shell refused). Mutation: in
    decide() (permission_hook.py), the `if why:` under
    `why = undeclared(tool_name, tool_input, gate)` made `if False:`, and
    the shell calls fail: a card is put up instead."""
    launched = launch(world, monkeypatch)
    use, _, h, _ = calls()[index]
    got = run_hook(monkeypatch, capsys, world, launched.words,
                   use["name"], json.loads(fill(json.dumps(use["input"]), world)))
    assert got == json.loads(fill(h["output"], world))


def test_with_the_shell_declared_each_recorded_command_is_a_card_with_the_crew_note(
        world, monkeypatch, capsys):
    """What the recording cannot show, because an undeclared shell is
    refused first: a manifest that declares shell never runs one of these
    for a caller without a card. Each puts up exactly one card, whose fields
    the hook built: the called agent by id and label, the caller `main`
    (by the word the daemon's launch gave it) and its name in the chain, no
    chat grant offered, and the crew guard's note. Whatever that card's
    answer is, it is the person's, so nothing here asserts the outcome.
    Mutation: in decide(), `note=(orders_write(...) or
    _caller_shell_note(...) or SHELL_NOTE)` made `note=SHELL_NOTE` and this
    fails."""
    words = launch(world, monkeypatch, changes=[*REC["manifest_changed"]["changes"],
                                                {"tool": "shell", "what": "Runs commands."}]).words
    put_up = []

    def ask_card(fields, *a, **k):
        put_up.append(fields)
        return None                  # the person's answer is not this test's
    monkeypatch.setattr(hook, "ask_card", ask_card)
    commands = [u["input"]["command"] for u, *_ in calls()[2:]]
    for command in commands:
        run_hook(monkeypatch, capsys, world, words, "Bash", {"command": command})
    assert [c["summary"] for c in put_up] == commands, "one card for each command"
    main = cards._caller_label("main", runtime.Config())
    for card in put_up:
        assert (card["who"], card["label"], card["caller"]) == ("web-agent", "Web agent", "main")
        assert card["chain"] == f"for {main}, for you"
        assert card["sessionWide"] is False
        assert card["note"].startswith("this command could pass work between agents as if you "
                                       "had, stepping round the Crew map"), card["summary"]


# --- the crew server, and the refusals behind it -----------------------------------------

def recorded_words() -> list[str]:
    [server] = REC["mcp_config"]["mcpServers"].values()
    return [w.replace("<fingerprint>", "f" * 32) for w in server["args"][1:]]


def launched_server_words(argv: list[str]) -> list[str]:
    """The crew server's words in the --mcp-config a launch wrote."""
    cfg = json.loads(Path(argv[argv.index("--mcp-config") + 1]).read_text())
    return cfg["mcpServers"]["agentvoice-crew"]["args"][1:]


def test_the_recorded_server_entry_is_the_one_crew_mcp_builds():
    [server] = REC["mcp_config"]["mcpServers"].values()
    [mine] = crew_mcp.servers("claude", "web-agent", caller="main",
                              fingerprint="<fingerprint>").values()
    assert mine["args"][1:] == server["args"][1:] == [
        "claude", "web-agent", "main", "<fingerprint>"]
    assert server["args"][0] == "<repo>/daemon/crew_mcp.py" and server["command"] == "<python>"


def test_the_crew_server_lists_and_refuses_for_those_words_what_it_did_in_the_recording(
        world, monkeypatch):
    """The recorded words through today's crew server, with collaboration on,
    chat search on and a colleague there (so only the caller word keeps the
    tools back): its list is the CLI's and the recorder's, and each
    collaboration tool sent directly is refused with the sentence the
    recorded server gave. The control: a voice agent in the same world is
    listed the collaboration tools. Mutation: in crew_mcp.call, `and
    starts_nothing()` made `and False` and the refusals fail (the call goes
    on towards the daemon). The words are the daemon launch's, checked
    equal to the recorded ones."""
    launched = launch(world, monkeypatch)
    words = launched_server_words(launched.argv)
    assert [w.replace(launched.fp, "<fingerprint>") for w in words] == \
        [w.replace("f" * 32, "<fingerprint>") for w in recorded_words()]
    monkeypatch.setattr(crew_mcp, "collaboration", lambda: "allow")
    monkeypatch.setattr(crew_mcp, "chat_scope", lambda: "all")
    monkeypatch.setattr(crew_mcp, "quarantined", lambda: False)
    monkeypatch.setattr(crew_mcp, "others", lambda: True)
    monkeypatch.setattr(sys, "argv", ["crew_mcp.py", "claude", "theo"])
    assert crew_mcp.COLLAB <= {t["name"] for t in crew_mcp.listed_tools()}      # the control
    monkeypatch.setattr(sys, "argv", ["crew_mcp.py", *words])
    assert crew_mcp.starts_nothing()
    listed = [t["name"] for t in crew_mcp.listed_tools()]
    for when in ("before_the_turn", "after_the_turn"):
        assert REC["crew_server"][when]["lists"] == listed
    init = next(m for m in lines() if m.get("subtype") == "init")
    assert sorted(CREW + n for n in listed) == [t for t in init["tools"] if t.startswith(CREW)]
    recorded = REC["crew_server"]["before_the_turn"]["calls"]
    assert {c["tool"] for c in recorded} == set(COLLAB_NAMES) | {"chats_search"}
    for c in recorded:
        assert c["isError"] is True and c["text"] == crew_mcp.STARTS_NOTHING
        with pytest.raises(crew_mcp.ToolError) as e:
            crew_mcp.call(c["tool"], c["arguments"])
        assert str(e.value) == c["text"], c["tool"]
    assert REC["crew_server"]["after_the_turn"]["calls"] == recorded


def test_the_daemon_refuses_a_call_from_it_had_one_reached_the_socket(world, monkeypatch):
    """The daemon's half (collab.Runtime._caller), on the persona the
    daemon's own code built and the real application-agent lookup
    (Runtime._app_target, Runtime._known, reading the settings now): a call
    whose sender is the application agent is refused before anything else
    is asked of it, whatever its process. Mutation: in _caller,
    `if is_app(p) or self._app_target(ext) is not None:` made `if False:`
    and this fails."""
    p = launch(world, monkeypatch).persona
    p.answering = True
    stand_in = types.SimpleNamespace(
        persona=lambda ext: p if ext == "web-agent" else None,
        label=lambda ext: "Web agent", _cfg=runtime.Config, side={},
        d=types.SimpleNamespace(_main=types.SimpleNamespace(label="Hazel"),
                                cfg=runtime.Config()))
    stand_in._known = functools.partial(collab.Runtime._known, stand_in)
    stand_in._app_target = functools.partial(collab.Runtime._app_target, stand_in)
    assert stand_in._app_target("web-agent") == "Web agent"      # the lookup is real
    assert stand_in._app_target("theo") is None and stand_in._app_target("main") is None
    for tool in ("ask_agent", "delegate", "pass_conversation", "message_agent", "list_agents"):
        got, why = collab.Runtime._caller(stand_in, {"from": "web-agent", "tool": tool,
                                                     "pid": 1, "args": {}})
        assert got is None
        assert why == "You are an application agent, so you can't start anything with other agents."


def test_the_crew_map_refuses_it_even_with_a_link_drawn_out_of_it(world):
    """crew_links.refusal, as collab judges every hand-off: an application
    agent reaches nobody, and a link found in the settings from it to theo
    counts for nothing. Mutation: in refusal, `if crew.is_application(frm):`
    made `if False:` and the sentence changes to the no-link one."""
    probe(world)
    save(world, crewLinks=[{"from": "web-agent", "to": "theo",
                            "allow": ["ask", "delegate", "message", "pass"],
                            "askFirst": False}])
    crew = runtime.Config().crew()
    for ability in ("ask", "delegate", "message", "pass"):
        why, code = crew_links.refusal(crew, "web-agent", "theo", ability, "Theo")
        assert why == "You are an application agent, so you can't start anything with other agents."
        assert code == "no-link"
