"""An application agent's session another agent asked for, on the daemon's
real pieces (E4b2a; G1 items 9, 11, 13, 15 and "no chains").

What has to hold:

- the throwaway the daemon builds for a question carries the caller's id as
  its caller word, all the way into its permission hook's argv (`[id,
  caller, fingerprint]` last), keeps no session on disk, and is not built
  at all when its program's support table cannot enforce what its manifest
  needs for callers -- checked before the launch, on any backend;
- a question asked through collab reaches that hook under the caller's id;
- its crew server lists no collaboration and no chat tool and refuses one
  sent anyway, before anything goes to the daemon;
- a spoken browser card from a called application agent names the caller,
  and a card that is not spoken today is still not spoken;
- a turn an application agent's persona took for another agent is not saved
  as a chat.

The world is test_app_running's: scratch manifests, a scratch shell.json, a
fixed key, a support table that enforces everything, and no `claude`.
"""
from __future__ import annotations

import json
import shlex
import sys
import types

import pytest

import appagents
import cards
import collab
import crew_mcp
import runtime
from adapters.base import Chunk
from adapters.claude_code import ClaudeCode
from test_app_running import (LINK, SUPPORTED, Pipe, approve, d, poll, put,  # noqa: F401
                              world, write)

APP = "web-agent"


def hook_words(side) -> list[str]:
    """The permission hook's command, as the adapter would start it."""
    argv = side._argv("", None)
    settings = json.loads(argv[argv.index("--settings") + 1])
    (entry,) = settings["hooks"]["PreToolUse"]
    return shlex.split(entry["hooks"][0]["command"])


@pytest.fixture
def app(d, world):
    put(world)
    agent = approve(world)
    write(world, crewLinks=[LINK], mainCollaboration="allow", mainName="Theo")
    poll(d)
    assert APP in d.crew
    d.app = types.SimpleNamespace(agent=agent, persona=d.crew[APP])
    return d


# --- the throwaway --------------------------------------------------------------------------

def test_the_throwaway_carries_the_callers_id_into_its_hook(app):
    d = app
    side = d.side_adapter(d.app.persona, caller="main")
    try:
        assert side is not None
        words = hook_words(side)
        assert words[-3:] == [APP, "main", d.app.agent.fingerprint]
        assert "--no-session-persistence" in side._argv("", None), "nothing kept on disk"
    finally:
        side.cancel()


def test_no_throwaway_when_the_program_cannot_enforce_the_caller_rules(app, monkeypatch):
    """Before a launch for a caller, the support table for callers (G1 item
    11): a backend that serves the person and not callers still serves the
    person. Mutation: drop app_launch_check from `_app_side_adapter` and a
    throwaway is built."""
    d = app
    monkeypatch.setattr(ClaudeCode, "APP_SUPPORT", {
        "person": SUPPORTED["person"],
        "callers": dict(SUPPORTED["callers"], noCrewOut="refused: not recorded")})
    root = runtime.app_throwaway_root()
    before = set(root.iterdir()) if root.exists() else set()
    assert d.side_adapter(d.app.persona, caller="main") is None
    assert (set(root.iterdir()) if root.exists() else set()) == before, "its folder went"
    assert appagents.backend_refusal(d.app.agent.manifest, ClaudeCode, "person") == ""


def test_a_question_through_collab_reaches_the_hook_under_the_callers_id(app, monkeypatch):
    """Every Crew launch for a caller goes through side_adapter told who
    asked (the node's note (1)). Mutation: call `maker(target)` in
    `_side_for` and no throwaway is built (the real maker refuses one with
    no caller)."""
    d = app
    built = []
    real = d.side_adapter

    def side_adapter(p, caller=None):
        side = real(p, caller=caller)
        if side is not None:
            built.append((caller, hook_words(side)))

            def send(text, session_id=None):
                yield Chunk(text="The answer.")
                yield Chunk(done=True)
            side.send = send
        return side
    d.side_adapter = side_adapter
    p = d._main
    p.agent = types.SimpleNamespace(name="claude", cancel=lambda: None)
    p.answering, p.turn_id = True, 7
    ok, text = d.collab._act("ask_agent", {"to": APP, "question": "what is new"}, p, 7)
    assert ok, text
    assert "The answer." in text
    (caller, words), = built
    assert caller == "main" and words[-3:] == [APP, "main", d.app.agent.fingerprint]


# --- the crew server -------------------------------------------------------------------------

@pytest.fixture
def server(app, monkeypatch):
    def no_daemon(*a, **k):
        pytest.fail("the crew server sent a call to the daemon")
    monkeypatch.setattr(collab, "send_call", no_daemon)
    return app


def names(argv, monkeypatch):
    monkeypatch.setattr(sys, "argv", argv)
    return {t["name"] for t in crew_mcp.listed_tools()}


def rpc(name, args):
    got = crew_mcp.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                           "params": {"name": name, "arguments": args}})
    return got["result"]


@pytest.mark.parametrize("words", [["main", "FP"], ["=person", "FP"], []])
def test_its_crew_server_lists_notes_and_nothing_that_reaches_out(server, monkeypatch, words):
    """A caller word, or an id an application agent claims, starts nothing.
    Mutation: drop `starts_nothing` from `listed_tools` (with the agent's
    collaboration read as on) and the collaboration tools are listed."""
    d = server
    fp = d.app.agent.fingerprint
    argv = ["crew_mcp.py", "claude", APP] + [fp if w == "FP" else w for w in words]
    monkeypatch.setattr(crew_mcp, "collaboration", lambda: "allow")
    monkeypatch.setattr(crew_mcp, "chat_scope", lambda: "all")
    monkeypatch.setattr(crew_mcp, "quarantined", lambda: False)
    monkeypatch.setattr(crew_mcp, "others", lambda: True)
    got = names(argv, monkeypatch)
    assert got == {t["name"] for t in crew_mcp.TOOLS}
    assert not got & (crew_mcp.COLLAB | crew_mcp.CHATS)
    # A voice agent with the same reading is offered them: the control.
    assert crew_mcp.COLLAB <= names(["crew_mcp.py", "claude", "sora"], monkeypatch)


@pytest.mark.parametrize("tool,args", [
    ("ask_agent", {"to": "main", "question": "what time is it"}),
    ("delegate", {"to": "main", "task": "t"}),
    ("list_agents", {}),
    ("chats_search", {"query": "x"}),
])
def test_its_crew_server_refuses_a_call_sent_anyway(server, monkeypatch, tool, args):
    """Mutation: drop the `starts_nothing` refusal in `call` (with the
    agent's collaboration read as on) and the call goes to the daemon."""
    d = server
    monkeypatch.setattr(sys, "argv", ["crew_mcp.py", "claude", APP, "main",
                                      d.app.agent.fingerprint])
    monkeypatch.setattr(crew_mcp, "collaboration", lambda: "allow")
    monkeypatch.setattr(crew_mcp, "chat_scope", lambda: "all")
    monkeypatch.setattr(crew_mcp, "quarantined", lambda: False)
    got = rpc(tool, args)
    assert got["isError"] and got["content"][0]["text"] == crew_mcp.STARTS_NOTHING


def test_a_named_agent_whose_settings_cannot_be_read_starts_nothing(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["crew_mcp.py", "claude", "sora"])

    def boom():
        raise OSError("unreadable")
    monkeypatch.setattr(crew_mcp, "_config", boom)
    assert crew_mcp.starts_nothing()
    monkeypatch.setattr(sys, "argv", ["crew_mcp.py", "claude"])
    assert not crew_mcp.starts_nothing(), "the main agent is no application agent"


# --- the spoken card --------------------------------------------------------------------------

class Desk:
    def __init__(self, *fields):
        self.cards = [{**cards.clean_fields(f), "id": f"c{i}"} for i, f in enumerate(fields)]

    def pending(self):
        return [dict(c) for c in self.cards]


def said_for(d, desk, p):
    said = []
    d.cards = desk
    d.speak = lambda text, tail_ms, cut=None: said.append(text)
    d.__dict__.pop("_announced", None)
    while d.announce_permission(p, 0):
        pass
    return said


BROWSER = "mcp__claude-in-chrome__computer"


def test_a_spoken_card_for_a_called_application_agent_names_the_caller(app):
    """G1 item 13. Mutation: drop the caller branch in `announce_permission`
    and the line names the web agent alone."""
    d = app
    p = d.app.persona
    said = said_for(d, Desk({"tool": BROWSER, "announce": True, "who": APP, "caller": "main",
                             "input": {"action_summary": "Opens the page."}}), p)
    assert said == ["Web agent, for Theo, is asking first: Opens the page. Answer on screen."]
    said = said_for(d, Desk({"tool": BROWSER, "announce": True, "who": APP, "caller": "main",
                             "input": {}}), p)
    assert said == ["Web agent, for Theo, is asking first before it acts in your browser. "
                    "Answer on screen."]


def test_the_persons_own_card_reads_as_before(app):
    d = app
    p = d.app.persona
    said = said_for(d, Desk({"tool": BROWSER, "announce": True, "who": APP,
                             "caller": runtime.PERSON_CALLER,
                             "input": {"action_summary": "Opens the page."}}), p)
    assert said == ["Web agent is asking first: Opens the page. Answer on screen."]


def test_a_card_not_spoken_today_is_still_not_spoken(app):
    """Not marked to be said, or another agent's: nothing, caller or not."""
    d = app
    p = d.app.persona
    said = said_for(d, Desk(
        {"tool": BROWSER, "announce": False, "who": APP, "caller": "main",
         "input": {"action_summary": "Opens the page."}},
        {"tool": "Write", "announce": False, "who": APP, "caller": "main",
         "input": {"file_path": "/x"}},
        {"tool": BROWSER, "announce": True, "who": "sora", "caller": "main",
         "input": {"action_summary": "Opens the page."}}), p)
    assert said == []


# --- no saved chat ---------------------------------------------------------------------------

def test_a_turn_it_took_for_another_agent_is_not_saved(app, tmp_path):
    """Mutation: drop the application agent branch in `save_chat` and the
    chat is saved."""
    from chats import ChatStore
    d = app
    d.chats = ChatStore(tmp_path / "chats")
    write_on = dict(d.cfg._values, saveChats=True)
    d.cfg._values = write_on
    p = d.app.persona
    p.task = collab.Task(id="a" * 16, kind="delegate", frm="main", to=APP, chain=["main"])
    with d._as(p):
        d.save_chat("look this up", "found it", kind="", stopped=False, new=True)
    assert d.chats.list() == [] and p.chat_id is None
    p.task = None
    with d._as(p):
        d.save_chat("look this up", "found it", kind="", stopped=False, new=True)
    assert len(d.chats.list()) == 1, "a conversation with the person keeps its chat"


# --- what the popup is told (G1 item 26 part 4) ------------------------------------------------

def test_the_published_entry_says_its_program_and_what_claude_code_also_loads(
        app, world, monkeypatch):
    """The fields EP's popup already reads are unchanged; `program` and
    `alsoLoads` come beside them, the sentence made fresh for the settings
    folder the approval was made with, and "" when it cannot be made or
    the agent is on another program. Mutation: `"alsoLoads": ""` in
    `app_fields` and the sentence is missing."""
    d = app
    (entry,) = d.app_fields()
    assert {k: entry[k] for k in ("id", "label", "name", "listen")} == {
        "id": APP, "label": "Web agent", "name": "web agent", "listen": True}
    assert entry["program"] == "claude"
    home = runtime._claude_home_now(False)[0]
    assert entry["alsoLoads"] == runtime.also_loads_sentence(home) != ""
    assert entry["alsoLoads"].startswith(runtime.ALSO_LOADS_HEAD) and str(home) in entry["alsoLoads"]

    def boom(home):
        raise OSError("unreadable")
    sentence = runtime.also_loads_sentence
    monkeypatch.setattr(runtime, "also_loads_sentence", boom)
    assert d.app_fields()[0]["alsoLoads"] == ""
    monkeypatch.setattr(runtime, "also_loads_sentence", sentence)
    real = d.app_specs
    monkeypatch.setattr(d, "app_specs", lambda: [dict(s, agent="codex") for s in real()])
    (entry,) = d.app_fields()
    assert entry["program"] == "codex" and entry["alsoLoads"] == ""


def test_the_exit_write_shows_no_application_agent(tmp_path, monkeypatch):
    """Fix round 1, item 6 (EP): the daemon's last write on the way out
    (StateFile.clear) carries no `app_agents` and refuses typing, so the
    popup shows no chips from a run that ended. Mutation: `clear` publishing
    "off" with the context as it stands, and the chips stay."""
    monkeypatch.setattr(runtime, "RUNTIME_DIR", tmp_path / "run")
    state = runtime.StateFile()
    state.describe(agent="claude", app_agents=[{"id": APP, "label": "Web agent"}],
                   app_typing="")
    state.publish("idle")
    assert json.loads(state.path.read_text())["app_agents"]
    state.clear()
    out = json.loads(state.path.read_text())
    assert out["state"] == "off" and out["agent"] == "claude"
    assert "app_agents" not in out
    assert isinstance(out.get("app_typing"), str) and out["app_typing"], "refused"


def test_the_exit_write_never_raises_over_what_is_unwinding(tmp_path, monkeypatch, capsys):
    """Fix round 2: whatever the last write raises is logged, never raised
    over the exception the daemon is exiting with."""
    monkeypatch.setattr(runtime, "RUNTIME_DIR", tmp_path / "run")
    state = runtime.StateFile()

    def broken(state_, extra):
        raise ValueError("overlay broke")
    state.overlay = broken
    state.clear()
    assert "ValueError" in capsys.readouterr().out
