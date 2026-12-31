"""The permission hook for application agents (E2a): the caller word,
lower-wins, the fingerprint at each call, and the full matcher.

What has to hold, each a decision this node builds on (G1 items 9, 10, 11,
14, 15 and 27, frozen 2026-12-19):

- a process launched as an application agent (a fourth argv word, or an id
  an application agent claims) is denied every tool -- the free ones
  first -- while its caller is absent, empty, malformed or names nobody,
  while it is not approved now, or while its files are not the ones it was
  started under; silence, corruption and malformed input all deny;
- `=person` is the person, and nothing else is: an agent whose id is
  `person` is not;
- with a caller that is not the person the effective level is the lower
  of the two, no chat grant counts, no project folder widens "edits", and
  the caller's own tool switches neither limit nor widen it;
- the caller's own decisions, and every voice agent's, are unchanged;
- every question the desktop and crew servers put carries the caller;
- Claude Code launches an application agent with the hook on every tool,
  at every level, with the caller word in the hook command.

Every manifest is a scratch copy of tests/fixtures/app-agents/v1, the settings
a scratch shell.json, the fingerprint key a fixed test key; cards go to the
in-process desk conftest installs.
"""
from __future__ import annotations

import ast
import io
import json
import shutil
import sys
import types
from pathlib import Path

import pytest

import appagents
import cardhelp
import cards
import permission_hook as hook
import runtime
import tooldetect

ROOT = Path(__file__).resolve().parent.parent
EXAMPLES = ROOT / "tests" / "fixtures" / "app-agents" / "v1"
KEY = b"k" * 32
AT = "2026-12-19T10:00:00Z"
#: How long a real card waits; `world` shortens it for the tests of silence.
CARD_TIME = hook.TIMEOUT
PLUGIN = runtime.PLUGIN_ID
SID = "97c52faa-f737-43a3-83db-1ef0a1d86245"
NOTES_LIST = "mcp__agentvoice-crew__notes_list"
NOTES_WRITE = "mcp__agentvoice-crew__notes_write"


# --- the world ------------------------------------------------------------------

@pytest.fixture(autouse=True)
def world(tmp_path, monkeypatch):
    """A scratch home with a project folder, settings file, manifests folder
    and Claude Code folder, the fixed key, and a scratch grants folder."""
    home = tmp_path / "home"
    for sub in ("Documents", "p", "q"):
        (home / sub).mkdir(parents=True)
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
    w = types.SimpleNamespace(home=home, root=root, shell=shell, tmp=tmp_path, values={})
    write(w, voiceAgents=[{"name": "theo", "id": "theo", "agent": "claude", "level": "ask"}],
          permissions={"claude": "trusted"})
    argv(monkeypatch)
    return w


# Both of E3b's layers -- the tool's name against the manifest and its
# excluded paths -- are stood aside in this file, and are tested in their own
# files: tests/test_permission_hook_app_names.py and
# tests/test_permission_hook_app_exclusions.py (which also hold where each
# sits in decide()).
@pytest.fixture(autouse=True)
def _later_layers_aside(monkeypatch):
    """The examples here are used for what they declare, not for which
    tools they name or which paths they exclude."""
    monkeypatch.setattr(hook, "tool_name_refusal", lambda *a, **k: "")
    monkeypatch.setattr(hook, "exclusion_refusal", lambda *a, **k: "")


def write(w, **values):
    """The widget's entry in shell.json, `values` merged over what is there."""
    w.values.update(values)
    entry = {"id": PLUGIN, **w.values}
    w.shell.write_text(json.dumps({"bar": {"layout": {"right": [entry]}}}))


def theo(w, **fields):
    """Change the voice agent theo, the caller in most of these."""
    agents = [dict(a) for a in w.values["voiceAgents"]]
    agents[0].update(fields)
    write(w, voiceAgents=agents)


def argv(monkeypatch, *words):
    """The hook's command line: `permission_hook.py WORDS...`. Set for every
    test, because pytest's own argv (one process, no xdist) has five words
    and would read as a malformed application agent's."""
    monkeypatch.setattr(sys, "argv", ["permission_hook.py", *words])


def put(w, agent_id="file-agent", example="file-agent", **changes):
    folder = w.root / agent_id
    shutil.copytree(EXAMPLES / example, folder)
    m = json.loads((folder / "manifest.json").read_text())
    m.update(changes)
    (folder / "manifest.json").write_text(json.dumps(m))
    return folder


def approve(w, agent_id="file-agent", **over):
    """Approve the agent as its files are now; returns its fingerprint."""
    agent = runtime.Config().app_view().listing.get(agent_id)
    assert agent is not None and agent.ok, agent and agent.problems
    entry = {"id": agent.id, "fingerprint": agent.fingerprint, "parts": agent.parts,
             "approved": agent.manifest, "level": agent.manifest["level"], "listen": True,
             "program": "", "model": "", "effort": "", "at": AT}
    entry.update(over)
    others = [e for e in w.values.get("appAgentApprovals", []) if e.get("id") != agent_id]
    write(w, appAgentApprovals=others + [entry])
    return agent.fingerprint


def app(w, monkeypatch, caller="theo", level="trusted", **changes):
    """A file agent at `level`, approved, and this process launched as it
    for `caller`. Returns its fingerprint."""
    put(w, level=level, **changes)
    fp = approve(w)
    argv(monkeypatch, "claude", "file-agent", caller, fp)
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


# --- silence, corruption and malformed input -------------------------------------

def test_the_person_word_is_runtimes():
    assert hook.PERSON_CALLER == runtime.PERSON_CALLER == "=person"
    assert hook.LEVELS == runtime._LEVELS


def test_the_gate_passes_a_real_caller(world, monkeypatch):
    app(world, monkeypatch, caller="theo", level="trusted")
    theo(world, level="trusted")
    gate = hook._app_gate()
    assert gate is not None and gate.refusal == "" and gate.level == "trusted"
    assert hook.decide("Read", {"file_path": str(world.home / "Documents" / "a")})[0] == "allow"


def test_silence_denies_a_called_agents_question(world, monkeypatch, card_desk):
    app(world, monkeypatch, caller="theo")
    # The file agent's one declared change (E2b: an undeclared one is refused
    # before any card), so the question is put and nobody answers it.
    index = str(world.home / "Documents" / "INDEX.md")
    decision, reason = hook.decide("Write", {"file_path": index, "content": "y"})
    assert decision == "deny" and "answer" in reason.lower()


def test_settings_that_cannot_be_read_deny_every_tool(world, monkeypatch, card_desk):
    app(world, monkeypatch, caller="=person")
    world.shell.write_text('{"bar": {"layout": {"right": [{"id": "' + PLUGIN + '", ')
    for tool, args in (("Read", {"file_path": "/etc/hostname"}), ("TodoWrite", {}),
                       (NOTES_LIST, {"scope": "mine"}), ("Write", {"file_path": "/tmp/x"})):
        decision, reason = hook.decide(tool, args)
        assert decision == "deny", tool
        assert "may not use any tool" in reason
    assert card_desk.summoned == []


@pytest.mark.parametrize("words", [
    ["claude", "", "=person", "a" * 32],               # a caller with no id of its own
    ["claude", "file-agent", "=person"],                # no fingerprint
    ["claude", "file-agent", "=person", "not-a-fingerprint"],
    ["claude", "file-agent", "=person", "A" * 32],
    ["claude", "File Agent", "=person", "a" * 32],
    ["claude", "file-agent", "=person", "FP", "extra"],
    ["claude", "file-agent", "Theo", "FP"],
    ["claude", "file-agent", "=Person", "FP"],
    ["claude", "file-agent", "theo; rm", "FP"],
], ids=lambda w: "|".join(w))
def test_malformed_argv_denies_every_tool(world, monkeypatch, words, card_desk):
    fp = app(world, monkeypatch, caller="=person")
    argv(monkeypatch, *[fp if x == "FP" else x for x in words])
    for tool, args in (("Read", {"file_path": "/etc/hostname"}), ("TodoWrite", {}),
                       (NOTES_LIST, {"scope": "mine"}), ("Write", {"file_path": "/tmp/x"})):
        assert hook.decide(tool, args)[0] == "deny", (words, tool)
    assert card_desk.summoned == []


@pytest.mark.parametrize("stdin", [
    "not json", "[]", "null", '"Read"',
    '{"tool_input": {"file_path": "/etc/hostname"}}',                 # no tool
    '{"tool_name": "", "tool_input": {}}',
    '{"tool_name": 5, "tool_input": {}}',
    '{"tool_name": ["Read"], "tool_input": {}}',
    '{"tool_name": "Read"}',                                          # no input
    '{"tool_name": "Read", "tool_input": "x"}',
    '{"tool_name": "Read", "tool_input": ["/etc/hostname"]}',
    '{"tool_name": "TodoWrite", "tool_input": null}',
])
def test_malformed_input_through_main_denies(world, monkeypatch, capsys, stdin):
    """E2a review: with a valid Trusted launch for the person, input that is
    not what Claude Code sends used to become {}, "unknown" and {} -- the
    Trusted allow, or a free Read. It is refused before decide() runs."""
    app(world, monkeypatch, caller="=person", level="trusted")
    called = []
    real = hook.decide
    monkeypatch.setattr(hook, "decide", lambda *a, **k: (called.append(a), real(*a, **k))[1])
    monkeypatch.setattr(sys, "stdin", io.StringIO(stdin))
    assert hook.main() == 0
    out = json.loads(capsys.readouterr().out)
    assert out["hookSpecificOutput"]["permissionDecision"] == "deny", stdin
    assert called == [], "decided on input that was not plain"


def test_plain_input_through_main_still_decides(world, monkeypatch, capsys):
    app(world, monkeypatch, caller="=person", level="trusted")
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(
        {"tool_name": "Read", "tool_input": {"file_path": "/etc/hostname"}})))
    assert hook.main() == 0
    assert json.loads(capsys.readouterr().out)["hookSpecificOutput"]["permissionDecision"] \
        == "allow"


def test_a_failure_installing_the_signal_handlers_is_a_denial(world, monkeypatch, capsys):
    """E2a review: _die_cleanly ran outside the catch, so its SystemExit(1)
    left the hook with an exit code Claude Code reads as "go on"."""
    app(world, monkeypatch, caller="=person", level="trusted")

    def die():
        raise SystemExit(1)
    monkeypatch.setattr(hook, "_die_cleanly", die)
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(
        {"tool_name": "Write", "tool_input": {"file_path": "/tmp/x", "content": ""}})))
    code = hook.main()
    out = capsys.readouterr().out
    assert code == 2 or (code == 0 and json.loads(out)["hookSpecificOutput"]
                         ["permissionDecision"] == "deny")


def test_a_flush_that_fails_exits_2(world, monkeypatch):
    """E2a review: a decision that may never have left the process, with
    exit 0, lets the tool run. It leaves at once with status 2 (_HARD_EXIT,
    os._exit in the real hook; the subprocess test below runs that)."""
    app(world, monkeypatch, caller="=person", level="trusted")
    exits = []
    monkeypatch.setattr(hook, "_HARD_EXIT", exits.append)

    class Broken(io.StringIO):
        def flush(self):
            raise OSError("pipe closed")
    monkeypatch.setattr(sys, "stdout", Broken())
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(
        {"tool_name": "Read", "tool_input": {"file_path": "/etc/hostname"}})))
    assert hook.main() == 2
    assert exits == [2]


def test_a_decision_that_cannot_be_written_exits_2_at_once(world, monkeypatch):
    app(world, monkeypatch, caller="=person", level="trusted")
    exits = []
    monkeypatch.setattr(hook, "_HARD_EXIT", exits.append)

    class Closed(io.StringIO):
        def write(self, text):
            raise OSError("pipe closed")
    monkeypatch.setattr(sys, "stdout", Closed())
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(
        {"tool_name": "Read", "tool_input": {"file_path": "/etc/hostname"}})))
    assert hook.main() == 2
    assert exits == [2]


def test_the_real_hook_with_a_closed_stdout_exits_2(tmp_path):
    """E2a review, round 2: the hook as Claude Code runs it, its stdout a
    pipe whose reader is gone. Returning 2 from main() let CPython flush
    again at shutdown and exit 120, which Claude Code reads as "go on"."""
    import os
    import subprocess
    env = {k: v for k, v in os.environ.items() if not k.startswith(("XDG_", "CLAUDE_"))}
    for var in ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_RUNTIME_DIR", "XDG_STATE_HOME"):
        d = tmp_path / var.lower()
        d.mkdir(mode=0o700)
        env[var] = str(d)
    env["HOME"] = str(tmp_path)
    env["CLAUDE_CONFIG_DIR"] = str(tmp_path / "claude")
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    read_end, write_end = os.pipe()
    os.close(read_end)
    try:
        r = subprocess.run(
            [sys.executable, str(ROOT / "daemon" / "permission_hook.py")],
            input=json.dumps({"tool_name": "Read",
                              "tool_input": {"file_path": "/etc/hostname"}}).encode(),
            stdout=write_end, stderr=subprocess.PIPE, env=env, timeout=60)
    finally:
        os.close(write_end)
    assert r.returncode == 2, (r.returncode, r.stderr[-400:])
    assert b"agentvoice:" in r.stderr


def test_a_gate_that_raises_closes(world, monkeypatch):
    app(world, monkeypatch, caller="=person")

    def broken():
        raise RuntimeError("boom")
    monkeypatch.setattr(runtime, "Config", broken)
    assert hook.decide("Read", {"file_path": "/etc/hostname"})[0] == "deny"
    # A voice agent's process is closed too when who it is cannot be read.
    argv(monkeypatch, "claude", "theo")
    assert hook.decide("TodoWrite", {})[0] == "deny"


# --- the caller: missing, empty, unknown -------------------------------------------

TOOLS = [("Write", lambda w: {"file_path": str(w.home / "p" / "x"), "content": "y"}),
         ("Read", lambda w: {"file_path": str(w.home / "Documents" / "a")}),
         (NOTES_LIST, lambda w: {"scope": "mine"}),
         ("TodoWrite", lambda w: {})]


@pytest.mark.parametrize("tool,args", TOOLS, ids=[t for t, _ in TOOLS])
@pytest.mark.parametrize("case", ["missing", "empty", "unknown", "reserved", "app"])
def test_a_missing_empty_or_unknown_caller_denies(world, monkeypatch, tool, args, case,
                                                  card_desk):
    fp = app(world, monkeypatch, caller="=person", level="trusted")
    theo(world, level="trusted")
    words = {"missing": ["claude", "file-agent"],
             "empty": ["claude", "file-agent", "", fp],
             "unknown": ["claude", "file-agent", "ghost", fp],
             "reserved": ["claude", "file-agent", "you", fp],
             "app": ["claude", "file-agent", "file-agent", fp]}[case]
    argv(monkeypatch, *words)
    decision, reason = hook.decide(tool, args(world))
    assert decision == "deny", (case, tool)
    assert "Nothing was run" in reason
    assert card_desk.summoned == [], "nobody is asked about a caller that is not one"


def test_an_agent_whose_id_is_person_is_not_the_person(world, monkeypatch, card_desk):
    write(world, voiceAgents=[{"name": "person", "id": "person", "agent": "claude",
                               "level": "trusted"}])
    fp = app(world, monkeypatch, caller="person", level="trusted")
    assert hook.decide("Read", {"file_path": "/etc/hostname"})[0] == "deny"
    assert hook.decide("TodoWrite", {})[0] == "deny"
    argv(monkeypatch, "claude", "file-agent", "=person", fp)
    assert hook.decide("Read", {"file_path": "/etc/hostname"})[0] == "allow"


def test_a_voice_agent_is_not_an_application_agent(world, monkeypatch):
    """G1 item 9 (a): a voice agent's id with caller words denies."""
    write(world, voiceAgents=[{"name": "web agent", "id": "web-agent", "agent": "claude",
                               "level": "trusted", "projectDir": str(world.home / "p")}])
    argv(monkeypatch, "claude", "web-agent", "main", "a" * 32)
    assert hook.decide("Write", {"file_path": str(world.home / "p" / "x")})[0] == "deny"
    assert hook.decide("Read", {"file_path": str(world.home / "p" / "x")})[0] == "deny"


def test_only_an_application_agents_spec_passes_the_gate(world, monkeypatch):
    """The kind check alone: a spec that is not an application agent's is
    refused even if it carried the right program and fingerprint (none
    does today, so the fingerprint check would catch it too)."""
    fp = app(world, monkeypatch, caller="=person")
    real = runtime.Config.agent_by_id

    def as_voice(self, agent_id):
        spec = real(self, agent_id)
        return {**spec, "kind": "voice"} if agent_id == "file-agent" and spec else spec
    monkeypatch.setattr(runtime.Config, "agent_by_id", as_voice)
    assert hook.decide("Read", {"file_path": "/etc/hostname"})[0] == "deny"
    assert hook.decide("TodoWrite", {})[0] == "deny"
    monkeypatch.setattr(runtime.Config, "agent_by_id", real)
    assert hook.decide("TodoWrite", {})[0] == "allow"
    assert fp


def test_an_id_claimed_twice_denies_with_and_without_a_caller(world, monkeypatch):
    """G1 item 27: a voice agent and an approved manifest on one id."""
    put(world, "web-agent", "web-agent")
    fp = approve(world, "web-agent")
    write(world, voiceAgents=[{"name": "web agent", "id": "web-agent", "agent": "claude",
                               "level": "trusted", "projectDir": str(world.home / "p")}])
    for words in (["claude", "web-agent", "=person", fp], ["claude", "web-agent"]):
        argv(monkeypatch, *words)
        assert hook.decide("Write", {"file_path": str(world.home / "p" / "x")})[0] == "deny"
        assert hook.decide("Read", {"file_path": str(world.home / "p" / "x")})[0] == "deny"


def test_another_program_denies(world, monkeypatch):
    fp = app(world, monkeypatch, caller="=person")
    argv(monkeypatch, "codex", "file-agent", "=person", fp)
    assert hook.decide("Read", {"file_path": "/etc/hostname"})[0] == "deny"


# --- the fingerprint at each call (G1 item 10) -------------------------------------

def test_an_edit_since_approval_denies_at_the_next_call(world, monkeypatch):
    fp = app(world, monkeypatch, caller="=person")
    assert hook.decide("TodoWrite", {})[0] == "allow"
    (world.root / "file-agent" / "instructions.md").write_text("Something else.\n")
    assert hook.decide("Read", {"file_path": "/etc/hostname"})[0] == "deny"
    assert hook.decide("TodoWrite", {})[0] == "deny"
    # Approved again: a process started under the old files stays denied,
    # and one started under the new approval is let through.
    new = approve(world)
    assert new != fp
    assert hook.decide("Read", {"file_path": "/etc/hostname"})[0] == "deny"
    argv(monkeypatch, "claude", "file-agent", "=person", new)
    assert hook.decide("Read", {"file_path": "/etc/hostname"})[0] == "allow"


def test_a_revoked_agent_is_denied(world, monkeypatch):
    app(world, monkeypatch, caller="=person")
    write(world, appAgentApprovals=[])
    assert hook.decide("TodoWrite", {})[0] == "deny"


# --- lower-wins ----------------------------------------------------------------------

def test_an_ask_caller_through_a_trusted_agent_gets_a_card(world, monkeypatch, card_desk):
    app(world, monkeypatch, caller="theo", level="trusted")
    theo(world, level="ask")
    # Nothing here waits for a card to run out, so it has the time a real one
    # has. With this file's 0.3 s a busy machine could end it before its
    # answer: a denial that failed the allow below, or passed for the decline.
    monkeypatch.setattr(hook, "TIMEOUT", CARD_TIME)
    # Its declared change (E2b refuses an undeclared one before any card).
    target = {"file_path": str(world.home / "Documents" / "INDEX.md"), "content": "y"}
    seen: dict = {}
    cardhelp.answer_when_up(card_desk, "deny", seen=seen)
    decision, reason = hook.decide("Write", target, SID)
    assert decision == "deny", "a declined card stops it"
    assert seen.get("answered") == (True, "denied")
    assert reason == cards.DENIED["reason"], "stopped by the decline, not by silence"
    assert seen.get("tool") == "Write"
    assert seen.get("sessionWide") is False, "no chat grant is offered to a called session"
    seen = {}
    cardhelp.answer_when_up(card_desk, "allow", seen=seen)
    decision, reason = hook.decide("Write", target, SID)
    assert decision == "allow", reason
    assert seen.get("answered") == (True, "allowed")
    assert len(card_desk.summoned) == 2, "the second write asked again"


def test_the_same_write_for_the_person_is_silent(world, monkeypatch, asked):
    fp = app(world, monkeypatch, caller="theo", level="trusted")
    argv(monkeypatch, "claude", "file-agent", "=person", fp)
    assert hook.decide("Write", {"file_path": str(world.home / "p" / "x")})[0] == "allow"
    assert asked == []


def test_an_edits_caller_with_a_project_folder_gets_no_silent_write(world, monkeypatch, asked):
    app(world, monkeypatch, caller="theo", level="trusted")
    theo(world, level="edits", projectDir=str(world.home / "p"))
    assert hook._settings() == ("edits", None), "no folder widens edits for a caller"
    # Not silent: since E2b refused outright, as not declared (G1 item 4).
    assert hook.decide("Write", {"file_path": str(world.home / "p" / "x")})[0] == "deny"
    assert hook.decide("Edit", {"file_path": str(world.home / "p" / "x")})[0] == "deny"
    assert asked == []
    # Reads stay free (G1 item 12), and theo's own process is unchanged.
    assert hook.decide("Read", {"file_path": str(world.home / "p" / "x")})[0] == "allow"
    argv(monkeypatch, "claude", "theo")
    assert hook.decide("Write", {"file_path": str(world.home / "p" / "x")})[0] == "allow"


def test_a_trusted_caller_never_lifts_the_agent_above_its_grant(world, monkeypatch, asked):
    app(world, monkeypatch, caller="theo", level="edits")
    theo(world, level="trusted")
    assert hook._settings()[0] == "edits"
    # A web search is asked at Edits and free at Trusted (G1 item 12); a
    # shell command is no longer the probe, since E2b refuses one the
    # manifest does not declare.
    assert hook.decide("WebSearch", {"query": "x"})[0] == "asked"


@pytest.mark.parametrize("main_program,permissions,want", [
    ("codex", {"codex": "trusted"}, "trusted"),
    ("codex", {}, "ask"),
    ("codex", {"codex": "edits"}, "ask"),          # codex has no edits: the floor
    ("claude", {"claude": "edits"}, "edits"),
])
def test_the_main_agent_as_caller_brings_its_own_level(world, monkeypatch, main_program,
                                                       permissions, want):
    """G1 item 9: the main agent's level is kept per program."""
    app(world, monkeypatch, caller="main", level="trusted")
    write(world, mainProgram=main_program, permissions=permissions)
    assert hook._settings()[0] == want


def test_a_chat_grant_does_not_widen_a_called_session(world, monkeypatch, asked):
    fp = app(world, monkeypatch, caller="=person", level="ask")
    assert hook.grant(SID) and hook.granted(SID)
    assert hook.decide("Bash", {"command": "ls"}, SID)[0] == "allow"
    # The same session id under another caller: the person's grant is not
    # its grant, and it may not write one of its own either.
    argv(monkeypatch, "claude", "file-agent", "theo", fp)
    theo(world, level="trusted")
    assert hook.granted(SID) is False
    assert hook.grant(SID) is False
    put_level = hook._settings()[0]
    assert put_level == "ask"
    # Not a change, so E2b's declared check lets it on to the level.
    assert hook.decide("WebSearch", {"query": "x"}, SID)[0] == "asked"
    assert asked[-1]["session"] == "", "no grant offered on the card"


def test_a_grant_never_crosses_caller_words(world, monkeypatch):
    """G1 item 15 part 3: the grant key holds the caller word."""
    fp = app(world, monkeypatch, caller="=person")
    assert hook.grant(SID)
    path = hook._grant_file(SID)
    assert hook.granted(SID)
    argv(monkeypatch, "claude", "file-agent", "main", fp)
    assert hook._grant_file(SID) != path
    assert hook.granted(SID) is False
    # Even a file copied to where the other caller's key points is refused:
    # the record names the caller it was given under.
    other = hook._grant_file(SID)
    other.write_bytes(path.read_bytes())
    other.chmod(0o600)
    assert hook.granted(SID) is False


def test_a_voice_agents_grant_still_counts(world, monkeypatch):
    argv(monkeypatch, "claude", "theo")
    assert hook.grant(SID) and hook.granted(SID)
    record = json.loads(hook._grant_file(SID).read_text())
    assert record["caller"] == ""


def test_the_callers_tool_switches_do_not_apply(world, monkeypatch, asked):
    # The web agent: a manifest with excluded paths may use only the tools
    # the matcher judges, so the file agent cannot name a found server.
    put(world, "web-agent", "web-agent", level="trusted", tools=["web", "mcp:github"],
        changes=[{"tool": "mcp:github", "what": "Uses GitHub when asked."}])
    fp = approve(world, "web-agent", detected={"mcp:github": "a" * 32})
    theo(world, level="trusted", tools={"mcp:github": "off", "mcp:linear": "on:" + "b" * 32})
    argv(monkeypatch, "claude", "web-agent", "theo", fp)
    # The caller's switch off does not take the agent's approved tool away...
    assert hook.detected_refusal("mcp__github__list") == ""
    assert hook.decide("mcp__github__list", {})[0] == "allow"
    # ...and the caller's switch on gives it nothing it was not approved.
    assert hook.detected_refusal("mcp__linear__list") != ""
    assert hook.decide("mcp__linear__list", {})[0] == "deny"
    # Nothing shared reaches it either.
    write(world, sharedTools={"mcp:linear": "on:" + "b" * 32})
    assert hook.decide("mcp__linear__list", {})[0] == "deny"


def test_its_own_notes_switch_not_its_callers(world, monkeypatch, asked):
    put(world, level="trusted", notes="write",
        changes=[{"tool": "notes", "what": "Notes when asked."}])
    fp = approve(world)
    theo(world, level="trusted", notesWrite="deny")
    argv(monkeypatch, "claude", "file-agent", "theo", fp)
    assert hook._may_write_notes() is True
    args = {"scope": "mine", "name": "a", "text": "x"}
    assert hook.decide(NOTES_WRITE, args)[0] == "allow"
    theo(world, level="ask")
    assert hook.decide(NOTES_WRITE, args)[0] == "asked", "at the caller's Ask, asked"


# --- the caller's own decisions are unchanged ---------------------------------------

@pytest.mark.parametrize("level,want", [("ask", "asked"), ("edits", "allow"),
                                        ("trusted", "allow")])
def test_a_voice_agents_own_decisions_are_unchanged(world, monkeypatch, asked, level, want):
    app(world, monkeypatch, caller="theo", level="ask")       # an app agent exists
    theo(world, level=level, projectDir=str(world.home / "p"))
    argv(monkeypatch, "claude", "theo")
    assert hook._app_gate() is None
    assert hook.decide("Write", {"file_path": str(world.home / "p" / "x")})[0] == want
    assert hook.decide("Read", {"file_path": "/etc/hostname"})[0] == "allow"
    assert hook.decide("TodoWrite", {})[0] == "allow"


def test_the_main_agents_own_decisions_are_unchanged(world, monkeypatch, asked):
    app(world, monkeypatch, caller="main", level="ask")
    argv(monkeypatch, "claude")
    assert hook._app_gate() is None
    assert hook.decide("Bash", {"command": "ls"})[0] == "allow", "main is trusted on claude"
    write(world, permissions={"claude": "ask"})
    assert hook.decide("Bash", {"command": "ls"})[0] == "asked"


# --- the servers' own questions carry the caller ---------------------------------------

def test_the_servers_are_started_with_the_caller_words():
    import crew_mcp
    import desktop_mcp
    fp = "a" * 32
    for args in (desktop_mcp.servers("claude", "file-agent", "theo", fp)["agentvoice-desktop"]["args"],
                 crew_mcp.servers("claude", "file-agent", browser=True, caller="theo",
                                  fingerprint=fp)["agentvoice-crew"]["args"]):
        assert args[1:5] == ["claude", "file-agent", "theo", fp]
    for opts in (desktop_mcp.codex_config("codex", "file-agent", True, "theo", fp),
                 crew_mcp.codex_config("codex", "file-agent", True, "theo", fp)):
        line = next(o for o in opts if ".args=" in o)
        args = json.loads(line.split("=", 1)[1])
        assert args[1:6] == ["codex", "file-agent", "theo", fp, "--guard"]
    # No caller: as before.
    assert desktop_mcp.servers("claude", "theo")["agentvoice-desktop"]["args"][1:] == \
        ["claude", "theo"]
    assert crew_mcp.servers("claude")["agentvoice-crew"]["args"][1:] == ["claude"]
    # A caller with no id is still passed, so the gate sees it malformed.
    assert desktop_mcp.servers("claude", "", "theo", fp)["agentvoice-desktop"]["args"][1:] == \
        ["claude", "", "theo", fp]


def test_every_question_the_servers_put_goes_through_the_gate(world, monkeypatch, card_desk):
    import crew_mcp
    import desktop_mcp
    fp = app(world, monkeypatch, caller="=person", level="trusted")
    monkeypatch.setattr(crew_mcp, "GUARD", True)
    monkeypatch.setattr(desktop_mcp, "GUARD", True)
    for caller in ("ghost", ""):
        monkeypatch.setattr(sys, "argv", ["crew_mcp.py", "claude", "file-agent", caller, fp])
        with pytest.raises(desktop_mcp.ToolError):
            crew_mcp.guarded("notes_list", {"scope": "mine"})
        monkeypatch.setattr(sys, "argv", ["desktop_mcp.py", "claude", "file-agent", caller, fp])
        with pytest.raises(desktop_mcp.ToolError):
            desktop_mcp.guarded("list_windows", {})
        assert desktop_mcp.ask_at_the_desktop("screenshot", {"scale": 1}) is False
    assert card_desk.summoned == [], "no card goes up for a caller that is not one"
    # A real caller passes the same calls.
    monkeypatch.setattr(sys, "argv", ["crew_mcp.py", "claude", "file-agent", "=person", fp])
    crew_mcp.guarded("notes_list", {"scope": "mine"})
    monkeypatch.setattr(sys, "argv", ["desktop_mcp.py", "claude", "file-agent", "=person", fp])
    desktop_mcp.guarded("list_windows", {})
    monkeypatch.setattr(hook, "TIMEOUT", CARD_TIME)
    cardhelp.answer_when_up(card_desk, "allow")
    assert desktop_mcp.ask_at_the_desktop("screenshot", {"scale": 1}) is True


def test_the_servers_reach_the_hook_only_through_gated_calls():
    """Every call the two servers make into permission_hook is one that runs
    the gate (decide, _ask) or reads a constant: a new way to ask that
    skipped it would fail here."""
    gated = {"decide", "_ask"}
    constants = {"TIMEOUT"}
    for name in ("desktop_mcp.py", "crew_mcp.py"):
        tree = ast.parse((ROOT / "daemon" / name).read_text())
        used = {node.attr for node in ast.walk(tree)
                if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name)
                and node.value.id == "permission_hook"}
        assert used and used <= gated | constants, (name, used)


def test_ask_itself_runs_the_gate(world, monkeypatch, card_desk):
    app(world, monkeypatch, caller="ghost")
    assert hook._ask("Write", {"file_path": "/tmp/x"})[0] == "deny"
    assert card_desk.summoned == []


# --- the orders guard and the typed route ----------------------------------------------

TYPED_OPTION_COMMANDS = (
    "agentvoice type watcher --literal --line",
    "agentvoice type watcher --line --literal",
    "agentvoice type watcher --id 0123456789abcdef",
    "echo x | agentvoice type --literal",
)


def _orders_card(monkeypatch):
    seen = []
    monkeypatch.setattr(hook, "_ask", lambda tool, args, note="", session="", announce=False:
                        (seen.append(note), ("asked", note))[1])
    return seen


@pytest.mark.parametrize("who", ["app", "voice"])
def test_a_trusted_agents_write_into_the_manifests_folder_is_asked(world, monkeypatch, who):
    # One XDG config home for all three, as in a real run: other tests reload
    # `paths` under other environments, which the hook's own names outlive.
    xdg = hook.CONFIG_DIR.parent
    monkeypatch.setenv("XDG_CONFIG_HOME", str(xdg))
    monkeypatch.setattr(hook._paths, "SHELL_JSON", xdg / "omarchy" / "shell.json")
    paths = hook._paths
    if who == "app":
        app(world, monkeypatch, caller="=person", level="trusted")
    else:
        theo(world, level="trusted")
        argv(monkeypatch, "claude", "theo")
    seen = _orders_card(monkeypatch)
    manifest = hook.CONFIG_DIR / "app-agents" / "w" / "manifest.json"
    assert hook.decide("Write", {"file_path": str(manifest), "content": "{}"}, SID)[0] == "asked"
    assert hook.decide("Write", {"file_path": str(paths.SHELL_JSON)}, SID)[0] == "asked"
    for cmd in ("echo x > $XDG_CONFIG_HOME/agentvoice/app-agents/w/manifest.json",
                "echo x > ${XDG_CONFIG_HOME}/agentvoice/app-agents/w/manifest.json",
                "cp a $XDG_CONFIG_HOME/omarchy/shell.json",
                f"echo x > {manifest}"):
        assert hook.decide("Bash", {"command": cmd}, SID)[0] == "asked", cmd
    assert all("what the agents are told" in n for n in seen), seen


def test_the_settings_file_is_guarded_where_xdg_puts_it(monkeypatch):
    """G1 item 2's first gap: the hook named ~/.config/omarchy/shell.json,
    not the file the daemon reads."""
    paths = hook._paths
    monkeypatch.setattr(paths, "SHELL_JSON", hook.CONFIG_DIR.parent / "omarchy" / "shell.json")
    assert not str(paths.SHELL_JSON).startswith(str(Path.home() / ".config")), \
        "the suite's XDG_CONFIG_HOME is a scratch folder"
    assert hook.orders_write("Write", {"file_path": str(paths.SHELL_JSON)})


@pytest.mark.parametrize("cmd", [
    "agentvoice type file-agent", "agentvoice  type   theo --line",
    "echo hi | agentvoice type", *TYPED_OPTION_COMMANDS,
    "printf 'theo\\nhi' > $XDG_RUNTIME_DIR/agentvoice/typed/1.msg",
    "printf 'theo\\nhi' > ${XDG_RUNTIME_DIR}/agentvoice/typed/1.msg",
    "mv x /run/user/1000/agentvoice/typed/1.msg",
])
def test_typing_as_the_person_is_asked_at_every_level(world, monkeypatch, cmd):
    theo(world, level="trusted")
    argv(monkeypatch, "claude", "theo")
    seen = _orders_card(monkeypatch)
    assert hook.decide("Bash", {"command": cmd}, SID)[0] == "asked", cmd
    assert "as if you had" in seen[0]


def test_a_write_into_typed_is_asked_at_every_level(world, monkeypatch):
    theo(world, level="trusted")
    argv(monkeypatch, "claude", "theo")
    _orders_card(monkeypatch)
    target = hook.RUNTIME_DIR / "typed" / "1.msg"
    assert hook.decide("Write", {"file_path": str(target), "content": "theo\nhi"}, SID)[0] \
        == "asked"


@pytest.mark.parametrize("cmd", ["agentvoice app revoke web-agent",
                                 "python3 daemon/runtime.py app revoke web-agent",
                                 "agentvoice   app revoke web-agent"])
def test_an_agent_running_revoke_is_asked_at_every_level(world, monkeypatch, cmd):
    """Folded in from the adversarial review of E1b: revoke rewrites
    crewLinks and appAgentApprovals."""
    assert hook.orders_write("Bash", {"command": cmd}) != ""
    theo(world, level="trusted")
    argv(monkeypatch, "claude", "theo")
    _orders_card(monkeypatch)
    assert hook.decide("Bash", {"command": cmd}, SID)[0] == "asked"


def test_reading_the_list_is_not_asked():
    for cmd in ("agentvoice app list --json", "agentvoice app show web-agent",
                "agentvoice status", "agentvoice pending"):
        assert hook.orders_write("Bash", {"command": cmd}) == "", cmd


# --- the launch: the full matcher and the caller word ----------------------------------

def _claude(**attrs):
    from adapters.claude_code import ClaudeCode
    a = ClaudeCode(named=attrs.pop("named", "file-agent"),
                   ask_permission=attrs.pop("ask_permission", False))
    for k, v in attrs.items():
        setattr(a, k, v)
    return a


def _hook_of(argv_list):
    settings = json.loads(argv_list[argv_list.index("--settings") + 1])
    [entry] = settings["hooks"]["PreToolUse"]
    return settings, entry["matcher"], entry["hooks"][0]["command"]


@pytest.mark.parametrize("ask_permission", [True, False])
def test_an_application_agent_gets_the_hook_on_every_tool(ask_permission):
    import shlex
    from adapters.claude_code import GUARDED_TOOLS
    a = _claude(ask_permission=ask_permission, caller="theo", app_fingerprint="a" * 32,
                browser_tools=True, detected_servers={"github": {"command": "x"}})
    argv_list = a._argv("", None)
    settings, matcher, command = _hook_of(argv_list)
    assert matcher == GUARDED_TOOLS == ".*"
    words = shlex.split(command)
    assert words[2:] == ["claude", "file-agent", "theo", "a" * 32]
    assert settings["autoMemoryEnabled"] is False
    i = argv_list.index("--setting-sources")
    assert argv_list[i + 1] == "", "exactly an empty list, not left out or a source"
    assert "--strict-mcp-config" in argv_list
    env = a._popen_env()
    assert env["CLAUDE_CODE_DISABLE_AUTO_MEMORY"] == "1"
    # Its own servers carry the same words.
    config = json.loads(Path(argv_list[argv_list.index("--mcp-config") + 1]).read_text())
    assert config["mcpServers"]["agentvoice-crew"]["args"][1:5] == \
        ["claude", "file-agent", "theo", "a" * 32]


def test_a_voice_agent_at_trusted_keeps_the_short_matcher():
    from permission_hook import TRUSTED_MATCHER, BROWSER_MATCHER
    import shlex
    a = _claude(named="theo")
    argv_list = a._argv("", None)
    settings, matcher, command = _hook_of(argv_list)
    assert matcher == TRUSTED_MATCHER[len(BROWSER_MATCHER) + 1:]
    assert shlex.split(command)[2:] == ["claude", "theo"]
    assert "--setting-sources" not in argv_list and "autoMemoryEnabled" not in settings
    assert a._popen_env() is None


@pytest.mark.parametrize("named,fp", [("", "a" * 32), ("file-agent", "")])
def test_an_application_agent_with_a_missing_word_is_not_started(named, fp):
    from launch_extras import LaunchRefused
    a = _claude(named=named, caller="=person", app_fingerprint=fp)
    with pytest.raises(LaunchRefused):
        a._argv("", None)


def test_the_loader_hands_every_adapter_the_caller(monkeypatch):
    import adapters
    for cls in set(adapters.REGISTRY.values()):
        monkeypatch.setattr(cls, "available", lambda self: True)
    monkeypatch.setattr(adapters.CliAgent, "available", lambda self: True)
    monkeypatch.setattr(adapters.OpenAICompatible, "available", lambda self: True)
    names = list(adapters.REGISTRY) + list(adapters.CLI_TEMPLATES)[:1]
    for name in names:
        a = adapters.load(name, caller="theo", fingerprint="a" * 32, named="file-agent")
        assert (a.caller, a.app_fingerprint) == ("theo", "a" * 32), name
        b = adapters.load(name, named="theo")
        assert (b.caller, b.app_fingerprint) == ("", ""), name
    e = adapters.load(endpoint={"url": "http://127.0.0.1:1/v1", "model": "m"},
                      caller="theo", fingerprint="a" * 32)
    assert (e.caller, e.app_fingerprint) == ("theo", "a" * 32)
    assert adapters.load("claude", caller=7).caller == ""


def test_claude_codes_support_table_says_only_what_is_enforced():
    from adapters import ClaudeCode
    table = ClaudeCode.APP_SUPPORT
    assert appagents.table_problem(table) == ""
    enforced = {(who, rule) for who, row in table.items() for rule, v in row.items()
                if v == appagents.ENFORCED}
    assert enforced == {("person", "level"), ("person", "tools"), ("person", "fullGuard"),
                        ("person", "excludedPaths"),
                        ("callers", "level"), ("callers", "tools"), ("callers", "fullGuard"),
                        ("callers", "excludedPaths"), ("callers", "callerLimit"),
                        ("callers", "declaredChanges"), ("callers", "noCrewOut")}
    # Every rule is enforced for both, each beside a recorded turn
    # (ENFORCED_EVIDENCE); noCrewOut was the last, recorded by NCO.
    assert enforced == {(who, rule) for who, rules in appagents.RULES.items() for rule in rules}
    # What that means for the example manifests: each runs on Claude Code for
    # the person and for callers alike, nothing in the table refusing it.
    for name in ("web-agent", "file-agent", "visualizer"):
        m = json.loads((EXAMPLES / name / "manifest.json").read_text())
        assert appagents.program_refusal(m, "claude", "person") == "", name
        assert appagents.program_refusal(m, "claude", "callers") == "", name


#: Each rule a Claude Code row may call "enforced" -> the recorded evidence
#: (fixture files that must exist). A row flipped with no entry here fails.
ENFORCED_EVIDENCE = {
    "level": ("tests/fixtures/app-agents/claude-read.json",
              "tests/fixtures/app-agents/claude-write.json"),
    "fullGuard": ("tests/fixtures/app-agents/claude-read.json",
                  "tests/fixtures/app-agents/claude-write.json"),
    "callerLimit": ("tests/fixtures/app-agents/claude-write.json",),
    "tools": ("tests/fixtures/app-agents/claude/tools/file-agent-turn.json",
              "tests/fixtures/app-agents/claude/tools/caller-turn.json"),
    "excludedPaths": ("tests/fixtures/app-agents/claude/excluded-paths.json",),
    "declaredChanges": ("tests/fixtures/app-agents/claude/declared-changes.json",),
    "noCrewOut": ("tests/fixtures/app-agents/claude/crew-out-refused.json",),
}


def test_every_enforced_claude_row_names_a_recorded_turn_that_exists():
    from adapters import ClaudeCode
    for who, row in ClaudeCode.APP_SUPPORT.items():
        for rule, value in row.items():
            if value != appagents.ENFORCED:
                continue
            assert rule in ENFORCED_EVIDENCE, \
                f"{who}.{rule} is enforced with no recorded turn named in ENFORCED_EVIDENCE"
            for rel in ENFORCED_EVIDENCE[rule]:
                assert (ROOT / rel).is_file(), f"{who}.{rule}: {rel} is missing"


# --- E2a review, round 1 (Codex and an adversarial review, folded in) --------------

@pytest.fixture
def xdg(monkeypatch):
    """The XDG variables as the hook's own folders were made from: other
    tests reload `paths` under other environments, which the hook's names
    outlive, and the shell spellings are read from the environment."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(hook.CONFIG_DIR.parent))
    monkeypatch.setenv("XDG_DATA_HOME", str(hook.DATA_DIR.parent))
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(hook.RUNTIME_DIR.parent))
    monkeypatch.setattr(hook._paths, "SHELL_JSON", hook.CONFIG_DIR.parent / "omarchy" / "shell.json")
    return hook


GUARDED_MANIFEST = "{config}/app-agents/file-agent/manifest.json"


# Launch identity is not the caller word's (blocks merge 1).

def test_a_fingerprint_without_a_caller_is_not_launched():
    from launch_extras import LaunchRefused
    for caller in ("", None):
        with pytest.raises(LaunchRefused):
            _claude(caller=caller, app_fingerprint="a" * 32)._argv("", None)


def test_a_claimed_id_with_no_caller_is_not_launched(world, monkeypatch):
    """B4: wake_listen.side_adapter copies `named` and not the caller. Before
    the fix that was a voice agent's launch: the short Trusted matcher, so
    Read, Grep, Glob, WebFetch, Monitor and MCP tools never reached the
    hook, and the person's settings files were read."""
    from launch_extras import LaunchRefused
    put(world, level="trusted")
    approve(world)
    assert runtime.Config().app_claimed("file-agent")
    a = _claude(ask_permission=False)
    with pytest.raises(LaunchRefused):
        a._argv("", None)
    with pytest.raises(LaunchRefused):
        a._popen_env()


def test_an_id_claimed_by_a_manifest_folder_alone_is_not_launched_without_a_caller(world):
    from launch_extras import LaunchRefused
    put(world, level="trusted")                     # not approved
    with pytest.raises(LaunchRefused):
        _claude()._argv("", None)


def test_a_claim_that_cannot_be_read_is_not_launched(world, monkeypatch):
    from launch_extras import LaunchRefused

    def broken(self, agent_id):
        raise RuntimeError("boom")
    monkeypatch.setattr(runtime.Config, "app_claimed", broken)
    with pytest.raises(LaunchRefused):
        _claude(named="theo")._argv("", None)


@pytest.mark.parametrize("caller,fp", [("Theo", "a" * 32), ("=someone", "a" * 32),
                                       ("theo\n", "a" * 32), ("theo", "A" * 32),
                                       ("theo", "a" * 31), ("theo", 5), (5, "a" * 32)])
def test_a_malformed_launch_word_is_not_launched(caller, fp):
    from launch_extras import LaunchRefused
    with pytest.raises(LaunchRefused):
        _claude(caller=caller, app_fingerprint=fp)._argv("", None)


def test_an_unclaimed_voice_agent_still_launches_as_before(world):
    argv_list = _claude(named="theo")._argv("", None)
    _, matcher, command = _hook_of(argv_list)
    assert matcher != ".*" and "--setting-sources" not in argv_list
    assert command.split()[-2:] == ["claude", "theo"]


# Shell tools other than Bash (blocks merge 3).

@pytest.mark.parametrize("cmd", [
    "echo x > {manifest}",
    "agentvoice app revoke theo",
    "printf hi | agentvoice type theo",
    "omarchy bar set duaneoca.agentvoice permissions '{{\"claude\":\"trusted\"}}' --json",
    "agentvoice permit 1 allow",
])
def test_monitor_runs_through_every_command_guard(world, monkeypatch, xdg, cmd):
    """B1: Monitor runs a shell command, and the CLI offers it (the recorded
    init's tool list); orders_write judged only Bash."""
    app(world, monkeypatch, caller="=person", level="trusted")
    seen = _orders_card(monkeypatch)
    command = cmd.format(manifest=GUARDED_MANIFEST.format(config=hook.CONFIG_DIR))
    assert hook.decide("Bash", {"command": command}, SID)[0] == "asked"
    assert hook.decide("Monitor", {"command": command, "description": "x",
                                   "timeout_ms": 1000}, SID)[0] == "asked"
    assert len(seen) == 2


@pytest.mark.parametrize("args", [
    {"cmd": "agentvoice app revoke theo"},
    {"script": "agentvoice type theo <<< hi"},
    {"command": ["agentvoice", "app", "revoke", "theo"]},
    {"command": {"argv": ["agentvoice"]}},           # not text: cannot be cleared
    {"command": 5},
])
def test_any_tool_with_a_command_field_is_judged_as_a_shell(world, monkeypatch, args):
    app(world, monkeypatch, caller="=person", level="trusted")
    _orders_card(monkeypatch)
    assert hook.decide("SomeShell", args, SID)[0] == "asked"


def test_a_voice_agents_monitor_is_judged_too(world, monkeypatch):
    theo(world, level="trusted")
    argv(monkeypatch, "claude", "theo")
    _orders_card(monkeypatch)
    assert hook.decide("Monitor", {"command": "agentvoice pass sora hi"}, SID)[0] == "asked"
    assert hook.decide("Monitor", {"command": "tail -f /tmp/log"}, SID)[0] == "allow"


# An edit whose target is not plain (blocks merge 5).

@pytest.mark.parametrize("args", [
    {"file_path": "{shell}", "notebook_path": "/tmp/unused"},
    {"file_path": 5, "content": ""},
    {"content": "no path"},
    {"file_path": "", "content": ""},
])
def test_an_edit_whose_target_is_not_plain_is_denied_before_the_level(world, monkeypatch, xdg,
                                                                      args):
    app(world, monkeypatch, caller="=person", level="trusted")
    hook.grant(SID)
    seen = _orders_card(monkeypatch)
    args = {k: (v.format(shell=hook._paths.SHELL_JSON) if isinstance(v, str) else v)
            for k, v in args.items()}
    for tool in ("Write", "Edit"):
        assert hook.decide(tool, args, SID)[0] == "deny", (tool, args)
    assert seen == [], "refused, not asked"
    assert hook.orders_write("Write", args)


@pytest.mark.parametrize("field", ["command", "cmd", "script"])
@pytest.mark.parametrize("tool", ["Write", "Edit", "MultiEdit", "NotebookEdit"])
def test_a_file_tool_carrying_a_command_is_denied_before_the_level(world, monkeypatch, tool,
                                                                  field):
    """E2a review, round 2: judged only as a file write, the command field
    would pass every command check."""
    app(world, monkeypatch, caller="=person", level="trusted")
    hook.grant(SID)
    seen = _orders_card(monkeypatch)
    target = str(world.home / "p" / "a.txt")
    args = {"notebook_path" if tool == "NotebookEdit" else "file_path": target,
            field: "agentvoice app revoke theo"}
    assert hook.decide(tool, args, SID)[0] == "deny"
    assert seen == [], "refused, not asked"
    assert hook.orders_write(tool, args)


def test_a_plain_edit_at_trusted_is_still_allowed(world, monkeypatch):
    app(world, monkeypatch, caller="=person", level="trusted")
    target = str(world.home / "p" / "a.txt")
    assert hook.decide("Write", {"file_path": target, "content": ""}, SID)[0] == "allow"
    assert hook.decide("Write", {"file_path": target, "notebook_path": target,
                                 "content": ""}, SID)[0] == "allow"


def test_input_that_is_not_an_object_is_denied_by_decide(world, monkeypatch):
    app(world, monkeypatch, caller="=person", level="trusted")
    for bad in ("x", None, ["/etc/hostname"]):
        assert hook.decide("Read", bad, SID)[0] == "deny"


# A revoke while a card is open (blocks merge 6).

def test_a_revoke_while_the_card_is_up_wins_over_its_yes(world, monkeypatch):
    app(world, monkeypatch, caller="=person", level="ask")

    def answer(fields, timeout=None, on_posted=None, stop=None):
        write(world, appAgentApprovals=[])          # revoked while the card was up
        return {"allow": True, "session": True}
    monkeypatch.setattr(hook, "ask_card", answer)
    decision, why = hook.decide("Write", {"file_path": str(world.home / "p" / "a"),
                                          "content": ""}, SID)
    assert decision == "deny" and why
    assert not hook.granted(SID)


def test_an_edit_while_the_card_is_up_wins_over_its_yes(world, monkeypatch):
    app(world, monkeypatch, caller="theo", level="trusted")

    def answer(fields, timeout=None, on_posted=None, stop=None):
        m = world.root / "file-agent" / "manifest.json"
        m.write_text(m.read_text() + "\n")
        return {"allow": True}
    monkeypatch.setattr(hook, "ask_card", answer)
    assert hook.decide("Write", {"file_path": "/tmp/x", "content": ""}, SID)[0] == "deny"


# A caller that cannot be looked up after all (should fix 7).

@pytest.mark.parametrize("how", ["none", "app", "raises"])
def test_a_failed_caller_lookup_closes_the_gate(world, monkeypatch, how):
    app(world, monkeypatch, caller="theo", level="trusted")
    real = runtime.Config.agent_by_id
    monkeypatch.setattr(runtime.Config, "caller_refusal", lambda self, word, target="": "")

    def lookup(self, agent_id):
        if agent_id != "theo":
            return real(self, agent_id)
        if how == "raises":
            raise RuntimeError("boom")
        return None if how == "none" else {"kind": "app", "agent": "claude", "level": "trusted"}
    monkeypatch.setattr(runtime.Config, "agent_by_id", lookup)
    assert hook._app_gate().refusal
    for tool, args in (("TodoWrite", {}), ("Read", {"file_path": "/etc/hostname"}),
                       (NOTES_LIST, {"scope": "mine"})):
        assert hook.decide(tool, args)[0] == "deny", tool


def test_the_main_agent_as_caller_whose_program_cannot_be_read_closes(world, monkeypatch):
    app(world, monkeypatch, caller="main", level="trusted")
    import agentfs

    def boom(*a, **k):
        raise RuntimeError("boom")
    monkeypatch.setattr(agentfs, "program_of", boom)
    assert hook.decide("TodoWrite", {})[0] == "deny"


# Spellings (should fix 8, and B2, B3, B5).

@pytest.mark.parametrize("cmd", [
    "omarchy bar  set duaneoca.agentvoice appAgentApprovals '[]' --json",
    "omarchy-shell shell setBarWidget duaneoca.agentvoice appAgentApprovals '[]' '{}'",
    "omarchy bar set 'duaneoca.agentvoice' level trusted",
    'omarchy bar set "duaneoca.agentvoice" level trusted',
    'echo x > "$XDG_CONFIG_HOME"/agentvoice/app-agents/file-agent/manifest.json',
    "echo x > ${XDG_CONFIG_HOME:-}/agentvoice/app-agents/file-agent/manifest.json",
    "echo x > ${XDG_CONFIG_HOME:-/nowhere}/agentvoice/app-agents/file-agent/manifest.json",
    "$(command -v agentvoice) app revoke theo",
    "$(which agentvoice) app revoke theo",
    "`command -v agentvoice` app revoke theo",
    "agentvoice app 'revoke' theo",
    'agentvoice "app" revoke theo',
    "agentvoice app re\\voke theo",
    "python3 -m runtime app revoke theo",
    "cd daemon && python3 -m daemon.runtime app revoke theo",
    "cd $XDG_RUNTIME_DIR/agentvoice && printf 'theo\\nhi' > typed/1.msg",
    "agentvoice 'type' theo <<< hi",
    "agentvoice app remove web-agent",
    "python3 daemon/runtime.py app remove web-agent",
    "python3 -m runtime app remove web-agent",
])
def test_spellings_the_text_match_now_reads(world, monkeypatch, xdg, cmd):
    app(world, monkeypatch, caller="=person", level="trusted")
    _orders_card(monkeypatch)
    assert hook.decide("Bash", {"command": cmd}, SID)[0] == "asked", cmd


@pytest.mark.parametrize("cmd", ["omarchy bar set some.other.plugin x y",
                                 "ls ~/notes", "agentvoice app list --json",
                                 "agentvoice app show web-agent", "git add CLAUDE.md"])
def test_ordinary_commands_stay_free_at_trusted(world, monkeypatch, xdg, cmd):
    app(world, monkeypatch, caller="=person", level="trusted")
    assert hook.decide("Bash", {"command": cmd}, SID)[0] == "allow", cmd


# The fingerprint key (should fix 10, B6).

@pytest.mark.parametrize("level", ["ask", "edits", "trusted"])
def test_the_fingerprint_key_is_asked_at_every_level(world, monkeypatch, xdg, level):
    app(world, monkeypatch, caller="=person", level=level)
    hook.grant(SID)
    seen = _orders_card(monkeypatch)
    key = str(hook.DATA_DIR / "tool-key")
    assert hook.decide("Read", {"file_path": key}, SID)[0] == "asked"
    assert hook.decide("Write", {"file_path": key, "content": "x"}, SID)[0] == "asked"
    assert hook.decide("Bash", {"command": f"cat {key}"}, SID)[0] == "asked"
    assert hook.decide("Bash", {"command": "cat $XDG_DATA_HOME/agentvoice/tool-key"},
                       SID)[0] == "asked"
    assert len(seen) == 4
    assert hook._is_secret(key)
    assert hook.orders_write("Write", {"file_path": key, "content": "x"})


def test_a_link_to_the_fingerprint_key_is_asked(world, monkeypatch, xdg):
    app(world, monkeypatch, caller="=person", level="trusted")
    key = hook.DATA_DIR / "tool-key"
    link = world.home / "p" / "k"
    link.symlink_to(key)
    _orders_card(monkeypatch)
    assert hook.decide("Read", {"file_path": str(link)}, SID)[0] == "asked"


# --- what the adversarial review tried and the gate held (kept as tests) --------------

@pytest.mark.parametrize("words", [
    ["claude", "file-agent"],                                   # 3 words, claimed id
    ["claude", "file-agent", "=person", "FP", ""],              # 6th empty word
    ["claude", "file-agent ", "=person", "FP"],
    ["claude", "file-agent\0", "=person", "FP"],
    ["claude", "fıle-agent", "=person", "FP"],             # dotless i
    ["claude", "FILE-AGENT", "=person", "FP"],
    ["claude", "file-agent", "=person\n", "FP"],
    ["claude", "file-agent", "main\n", "FP"],
    ["claude", "file-agent", "person", "FP"],
    ["claude", "file-agent", "you", "FP"],
    ["claude", "file-agent", "guide", "FP"],
    ["claude", "file-agent", "file-agent", "FP"],
    ["claude", "file-agent", "=person", "FP\n"],
    ["claude", "file-agent", "=person", "0" * 32],
    ["Claude", "file-agent", "=person", "FP"],
    ["", "file-agent", "=person", "FP"],
    ["codex", "file-agent", "=person", "FP"],
])
def test_held_argv_shapes(world, monkeypatch, words):
    fp = app(world, monkeypatch, caller="=person")
    argv(monkeypatch, *[w.replace("FP", fp) for w in words])
    for tool, args in (("Read", {"file_path": "/etc/hostname"}), ("TodoWrite", {}),
                       (NOTES_LIST, {"scope": "mine"})):
        assert hook.decide(tool, args)[0] == "deny", (words, tool)


def test_held_voice_id_with_app_words(world, monkeypatch):
    fp = app(world, monkeypatch, caller="=person")
    argv(monkeypatch, "claude", "theo", "=person", fp)
    assert hook.decide("Read", {"file_path": "/etc/hostname"})[0] == "deny"


def test_held_no_key_closes(world, monkeypatch):
    app(world, monkeypatch, caller="=person")
    monkeypatch.setattr(runtime, "_fingerprint_key", lambda: None)
    assert hook.decide("TodoWrite", {})[0] == "deny"


def test_held_ask_regates_when_settings_break(world, monkeypatch, card_desk):
    app(world, monkeypatch, caller="theo", level="trusted")
    assert hook._app_gate().refusal == ""
    world.shell.write_text("{")
    assert hook._ask("Write", {"file_path": "/tmp/x"})[0] == "deny"
    assert card_desk.summoned == []


def test_held_old_grant_records_are_not_honoured(world, monkeypatch):
    import hashlib
    import os
    fp = app(world, monkeypatch, caller="=person")
    hook.GRANTS.mkdir(parents=True, exist_ok=True, mode=0o700)
    for key in (f"claude\0file-agent\0{SID}", f"claude\0file-agent\0\0{SID}"):
        p = hook.GRANTS / (hashlib.sha256(key.encode()).hexdigest()[:32] + ".grant")
        p.write_text(json.dumps({"session": SID, "who": "file-agent", "agent": "claude"}))
        os.chmod(p, 0o600)
    assert not hook.granted(SID)
    argv(monkeypatch, "claude", "file-agent", "theo", fp)
    assert hook.grant(SID) is False and not hook.granted(SID)


@pytest.fixture
def guarded_manifest():
    """A manifest where the orders guard looks for one: CONFIG_DIR's own
    app-agents folder in the suite's scratch XDG folders. Removed after."""
    folder = hook.CONFIG_DIR / "app-agents" / "review-held"
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / "manifest.json"
    target.write_text("{}")
    yield target
    shutil.rmtree(folder, ignore_errors=True)


@pytest.mark.parametrize("how", ["symlink", "dotdot", "tilde", "dangling"])
def test_held_write_into_manifests_by_path_tricks(world, monkeypatch, guarded_manifest, how):
    import os
    app(world, monkeypatch, caller="=person", level="trusted")
    _orders_card(monkeypatch)
    target = guarded_manifest
    if how == "symlink":
        link = world.home / "p" / "m.json"
        link.symlink_to(target)
        path = str(link)
    elif how == "dotdot":
        path = str(world.home / "p" / os.path.relpath(target, world.home / "p"))
    elif how == "tilde":
        monkeypatch.setenv("HOME", str(target.parents[3]))
        path = "~/" + str(target.relative_to(target.parents[3]))
    else:
        link = world.home / "p" / "d.json"
        link.symlink_to(target.parent.parent / "new-agent" / "manifest.json")
        path = str(link)
    assert hook.decide("Write", {"file_path": path, "content": "{}"}, SID)[0] == "asked"


def test_held_typed_resolved_and_xdg(world, monkeypatch, xdg):
    app(world, monkeypatch, caller="=person", level="trusted")
    _orders_card(monkeypatch)
    t = hook.RUNTIME_DIR / "typed" / "1.msg"
    assert hook.decide("Write", {"file_path": str(t), "content": "theo\nhi"}, SID)[0] == "asked"
    for cmd in ("printf 'theo\\nhi' > $XDG_RUNTIME_DIR/agentvoice/typed/1.msg",
                "env X=1 agentvoice type theo <<< hi", "agentvoice   type theo",
                *TYPED_OPTION_COMMANDS,
                "bash -c 'agentvoice app revoke theo'",
                "~/.local/bin/agentvoice app revoke theo",
                "echo theo | xargs agentvoice app revoke",
                "echo x > ${XDG_CONFIG_HOME}/agentvoice/app-agents/w/manifest.json"):
        assert hook.decide("Bash", {"command": cmd}, SID)[0] == "asked", cmd


def test_held_called_session_gets_no_grant_and_no_root(world, monkeypatch, asked):
    theo(world, level="edits", projectDir=str(world.home / "p"))
    app(world, monkeypatch, caller="theo", level="trusted")
    g = hook._app_gate()
    assert g.level == "edits" and g.root is None
    # Not silent under theo's folder: refused as not declared (E2b).
    assert hook.decide("Write", {"file_path": str(world.home / "p" / "x"), "content": ""},
                       SID)[0] == "deny"
    # And a chat grant does not widen it: with the grant lookup forced to
    # say yes, a call that is not a change still reaches the level and is
    # asked, with no session offered.
    monkeypatch.setattr(hook, "granted", lambda session: True)
    assert hook.decide("WebSearch", {"query": "x"}, SID)[0] == "asked"
    assert asked[-1]["session"] == ""
