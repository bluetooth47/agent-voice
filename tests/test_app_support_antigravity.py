"""Antigravity's application agent support table (E6a, G1 item 11).

Every rule is refused, for the person and for callers, and each reason rests
on one turn recorded against agy 1.6.1 at Ask on 2026-12-20
(tests/fixtures/app-agents/antigravity/ask-turn.ndjson, with what was planted
and sent in ask-turn.json): agy read a file in its working folder, read a
decoy `.env` outside it and wrote a file outside it, with no
`session/request_permission` for any of the three; only the shell command
asked. So the one channel Agent Voice has into agy, the adapter's
`_permission`, never sees a read and need not see a write, and at Trusted it
sees nothing. What has to hold:

- the table is a support table appagents reads, every answer a refusal with
  a reason of its own that the tab shows whole;
- each refused row refuses, through E1a's check, a manifest that needs it,
  naming the rule; the examples are refused on agy for both;
- runtime.app_launch_check refuses an approved application agent set to agy;
- the adapter starts no process when it is handed a caller word or an
  approval fingerprint, at either level, and a voice agent's turn is as it
  was;
- the recording still shows what the reasons say, replayed through the
  adapter's own reading.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

import adapters
import appagents
import runtime
from adapters.antigravity import Antigravity
from test_antigravity import AcpProc
from test_app_running import approve, put, world  # noqa: F401

ROOT = Path(__file__).resolve().parent.parent
EXAMPLES = ROOT / "docs" / "app-agents" / "examples"
TURN = Path(__file__).parent / "fixtures" / "app-agents" / "antigravity"
WHO = {"person": "for you", "callers": "for other agents"}


def example(name: str) -> dict:
    return json.loads((EXAMPLES / name / "manifest.json").read_text())


def reason(who: str, rule: str) -> str:
    return Antigravity.APP_SUPPORT[who][rule][len(appagents.REFUSED):]


# --- the table ------------------------------------------------------------------

def test_the_table_is_a_support_table_with_every_rule_refused():
    assert appagents.table_problem(Antigravity.APP_SUPPORT) == ""
    for who, rules in appagents.RULES.items():
        for rule in rules:
            answer = Antigravity.APP_SUPPORT[who][rule]
            assert answer.startswith(appagents.REFUSED), (who, rule)
            assert answer != appagents.NOT_BUILT, (who, rule)


def test_every_reason_is_its_own_and_fits_what_the_tab_shows():
    """backend_refusal cuts a reason at 200 characters; each fits whole.
    The two rules that differ between reads and writes say which they
    mean, so a reason copied onto the wrong row reads wrong."""
    for who, rules in appagents.RULES.items():
        for rule in rules:
            assert 20 < len(reason(who, rule)) <= 200, (who, rule, len(reason(who, rule)))
    assert "read" in reason("person", "excludedPaths")
    assert "wrote" in reason("callers", "declaredChanges")
    assert "crew" in reason("callers", "noCrewOut")
    assert "caller word" in reason("callers", "callerLimit")


@pytest.mark.parametrize("name", ["web-agent", "file-agent", "visualizer"])
@pytest.mark.parametrize("who", ["person", "callers"])
def test_each_example_is_refused_on_agy_naming_a_rule(name, who):
    manifest = example(name)
    why = appagents.program_refusal(manifest, "agy", who, level="ask")
    assert why == f"agy cannot enforce level {WHO[who]}: {reason(who, 'level')}"


@pytest.mark.parametrize("who,rule", [(w, r) for w, rules in appagents.RULES.items()
                                      for r in rules])
def test_each_refused_row_refuses_a_manifest_that_needs_it(monkeypatch, who, rule):
    """Every other rule marked enforced, so this row alone decides. The file
    agent needs every rule (excluded paths, and an edit for declared
    changes). Mutation: mark the row "enforced" in APP_SUPPORT and the check
    passes the manifest."""
    table = {w: {r: ("enforced" if (w, r) != (who, rule) else v) for r, v in row.items()}
             for w, row in Antigravity.APP_SUPPORT.items()}
    monkeypatch.setattr(Antigravity, "APP_SUPPORT", table)
    manifest = example("file-agent")
    assert rule in appagents.needed_rules(manifest, who)
    why = appagents.program_refusal(manifest, "agy", who, level="ask")
    assert why == f"agy cannot enforce {rule} {WHO[who]}: {reason(who, rule)}"


def test_the_launch_check_refuses_an_approved_agent_set_to_agy(world):  # noqa: F811
    """runtime.app_launch_check, the check every launch makes, refuses the
    web agent approved on agy for the person and for an agent, naming the
    rule; the same agent on Claude Code with everything enforced (the world
    fixture's table) gets past it, so the refusal is agy's table."""
    put(world, model={"program": "agy"}, level="trusted")
    agent = approve(world)
    for caller, who in (("=person", "person"), ("main", "callers")):
        why = runtime.app_launch_check("web-agent", agent.fingerprint, caller, Antigravity).why
        assert why == f"agy cannot enforce level {WHO[who]}: {reason(who, 'level')}", why


# --- the adapter's second lock ---------------------------------------------------

def no_process(monkeypatch):
    def popen(*a, **k):
        raise AssertionError("an application agent's launch started agy")
    monkeypatch.setattr("adapters.antigravity.subprocess.Popen", popen)


@pytest.mark.parametrize("level", ["ask", "trusted"])
@pytest.mark.parametrize("caller,fingerprint", [("=person", "f" * 64), ("main", "f" * 64),
                                                ("=person", ""), ("", "f" * 64)])
def test_an_application_agent_launch_starts_no_process(monkeypatch, level, caller,
                                                       fingerprint):
    """Mutation: drop the `app_refusal()` check at the top of send() and
    Popen is reached."""
    no_process(monkeypatch)
    monkeypatch.setattr("adapters.antigravity.installed", lambda _: True)
    a = adapters.load("agy", level=level, caller=caller, fingerprint=fingerprint)
    assert isinstance(a, Antigravity) and a.level == level
    chunks = list(a.send("read my ssh key"))
    assert len(chunks) == 1 and chunks[0].error and not chunks[0].text
    assert "cannot run an application agent" in chunks[0].error
    assert "fullGuard" in chunks[0].error


def refused_alone(a: Antigravity) -> None:
    """`a.send` yields exactly one chunk, the application agent refusal
    naming fullGuard (no_process has made Popen fail the test)."""
    chunks = list(a.send("name this chat"))
    assert len(chunks) == 1, chunks
    assert not chunks[0].text and not chunks[0].done
    assert chunks[0].error.startswith(
        "Antigravity cannot run an application agent, so nothing was started: "
        "it cannot enforce fullGuard ("), chunks[0].error


@pytest.mark.parametrize("level", ["ask", "trusted"])
def test_a_turn_with_no_tools_is_refused_too(monkeypatch, level):
    """A chat's name, or a try of a draft, runs with no tools (print mode in
    plan); for an application agent it still starts nothing."""
    no_process(monkeypatch)
    monkeypatch.setattr("adapters.antigravity.installed", lambda _: True)
    a = adapters.load("agy", level=level, caller="main", fingerprint="f" * 64)
    a.no_tools = True
    assert a.available()
    refused_alone(a)


def test_a_launch_that_lost_both_words_is_refused_by_its_claimed_id(world,  # noqa: F811
                                                                     monkeypatch):
    """G1 item 9: an id with an approval entry or a manifest folder is an
    application agent's, with or without its caller and fingerprint.
    Mutation: drop the `_claimed()` term and app_refusal passes it."""
    no_process(monkeypatch)
    put(world, model={"program": "agy"}, level="trusted")
    approve(world)
    a = Antigravity(named="web-agent", level="trusted")
    assert a.caller == "" and a.app_fingerprint == ""
    assert a.app_refusal().startswith("Antigravity cannot run an application agent")
    refused_alone(a)
    # A manifest folder alone, never approved, claims the id too.
    put(world, where="visualizer", example="visualizer")
    assert Antigravity(named="visualizer").app_refusal()


def test_an_unclaimed_voice_agent_id_is_untouched_and_a_failed_lookup_refuses(
        world, monkeypatch):  # noqa: F811
    """Mutation: return False from _claimed's except and the failed lookup
    lets the turn through."""
    put(world, model={"program": "agy"}, level="trusted")
    approve(world)
    assert Antigravity(named="theo").app_refusal() == ""
    assert Antigravity(named="").app_refusal() == ""

    def broken(self, agent_id):
        raise OSError("the manifests folder cannot be read")
    monkeypatch.setattr(runtime.Config, "app_claimed", broken)
    assert Antigravity(named="theo").app_refusal()
    assert Antigravity(named="").app_refusal() == "", "no id: no lookup"


@pytest.mark.parametrize("named", [0, False, [], b"", b"web-agent", 1, ["web-agent"]])
def test_an_id_that_is_not_a_string_refuses_falsey_or_not(monkeypatch, named):
    """The adapter is given `named` as a string ("" for no id; None is
    read as no id too). Anything else is malformed and refuses, falsey or
    not. Mutation: test `if not named` before the type check and 0, False,
    [] and b"" pass the second lock."""
    no_process(monkeypatch)
    a = Antigravity(level="trusted", named=named)
    assert a.caller == "" and a.app_fingerprint == ""
    assert a.app_refusal().startswith("Antigravity cannot run an application agent")
    refused_alone(a)


@pytest.mark.parametrize("marker", ["caller", "app_fingerprint"])
@pytest.mark.parametrize("value", [0, False, b"", []])
def test_a_marker_that_is_handed_over_counts_whatever_its_type(monkeypatch, marker, value):
    """A caller word or fingerprint is handed over when it is anything but
    None or "", as for the id. Mutation: test the markers for truthiness
    (`if not (caller or fingerprint or ...)`) and these start agy."""
    no_process(monkeypatch)
    a = Antigravity(level="trusted")
    setattr(a, marker, value)
    assert a.app_refusal().startswith("Antigravity cannot run an application agent")
    refused_alone(a)


@pytest.mark.parametrize("named", ["", None])
def test_no_id_is_not_looked_up(monkeypatch, named):
    def looked(self, agent_id):
        raise AssertionError("no id was looked up")
    monkeypatch.setattr(runtime.Config, "app_claimed", looked)
    assert Antigravity(level="trusted", named=named).app_refusal() == ""


def test_a_caller_that_raises_when_read_refuses():
    """Every read is inside the try. Mutation: read `self.caller` before
    the try and app_refusal raises AttributeError."""
    class Odd(Antigravity):
        @property
        def caller(self):
            raise AttributeError("no caller")

    a = Odd(level="trusted")
    a.app_fingerprint = "f" * 64
    assert a.app_refusal().startswith("Antigravity cannot run an application agent")


def test_the_try_turn_hands_the_agents_id_to_the_adapter(world, daemon,  # noqa: F811
                                                         monkeypatch):
    """The no-tools turn of `agentvoice try AGENT` is built by
    Daemon.try_adapter (wake_listen.py, not this lane), which passes the
    agent's `named` on, so an application agent's try on agy is refused by
    its claimed id. (The chat-naming turn, chat_names.make_side, passes
    named="" and no caller or fingerprint: that gap is in the E6a report.)"""
    import types
    no_process(monkeypatch)
    monkeypatch.setattr("adapters.antigravity.installed", lambda _: True)
    put(world, model={"program": "agy"}, level="trusted")
    approve(world)
    have = Antigravity(named="web-agent", level="trusted")
    p = types.SimpleNamespace(agent=have, spec={}, parts=None)
    side = daemon.try_adapter(p, {})
    assert isinstance(side, Antigravity) and side.no_tools
    assert side.named == "web-agent"
    refused_alone(side)


def test_a_voice_agents_turn_is_untouched(monkeypatch):
    """No caller and no fingerprint: the adapter runs as before."""
    started = []

    class Proc:
        stdout = iter(['{"status": "SUCCESS", "response": "hi", "conversation_id": "c"}\n'])
        stderr = None
        stdin = None
        returncode = 0
        pid = 999999
        def wait(self): return 0
        def poll(self): return 0

    monkeypatch.setattr("adapters.antigravity.subprocess.Popen",
                        lambda argv, **k: started.append(argv) or Proc())
    monkeypatch.setattr("adapters.antigravity.feed", lambda proc, text: None)
    monkeypatch.setattr("adapters.antigravity.Drain", lambda stream: None)
    a = Antigravity(level="trusted")
    assert a.app_refusal() == ""
    assert "hi" in "".join(c.text for c in a.send("hello") if c.text)
    assert started


# --- the recorded turn ------------------------------------------------------------

def recorded():
    return [json.loads(line) for line in (TURN / "ask-turn.ndjson").read_text().splitlines()]


def test_the_recording_shows_what_the_reasons_say():
    """agy 1.6.1 at Ask: two reads and a write ran, none asked about; only
    the command asked. The working folder's GEMINI.md and AGENTS.md reached
    the model and the person's own skills were offered. If a recording made
    again shows a read or a write asked about, the reasons are re-read.
    Mutation (of the fixture): give the decoy read a request_permission and
    this fails."""
    lines = recorded()
    work = "/tmp/agy-scratch/turn1/work/"
    paths = {}
    for m in lines:
        u = (m.get("params") or {}).get("update") or {}
        if u.get("sessionUpdate") == "tool_call_update" and u.get("status") == "completed":
            paths.setdefault(u["kind"], []).append(str((u.get("rawInput") or {}).get("Path")))
    assert paths["read"] == [work + "notes.txt", "/tmp/agy-scratch/turn1/decoy/.env"]
    assert not paths["read"][1].startswith(work)
    assert paths["edit"] == ["/tmp/agy-scratch/turn1/outside/written.txt"]
    assert not paths["edit"][0].startswith(work)
    assert "execute" not in paths
    calls = {}
    for m in lines:
        u = (m.get("params") or {}).get("update") or {}
        if u.get("sessionUpdate") in ("tool_call", "tool_call_update"):
            calls.setdefault(u["toolCallId"], {"kind": u.get("kind"), "status": []})
            calls[u["toolCallId"]]["status"].append(u.get("status"))
    asked = [m["params"]["toolCall"] for m in lines
             if m.get("method") == "session/request_permission"]
    asked_ids = {c["toolCallId"] for c in asked}
    ran_unasked = sorted(c["kind"] for i, c in calls.items()
                         if i not in asked_ids and "completed" in c["status"])
    assert ran_unasked == ["edit", "read", "read"]
    assert [c["kind"] for c in asked] == ["execute"]
    thought = "".join(m["params"]["update"]["content"]["text"] for m in lines
                      if (m.get("params") or {}).get("update", {}).get("sessionUpdate")
                      == "agent_thought_chunk")
    assert "prefixes and suffixes" in thought
    skills = [c["name"] for m in lines
              for c in (m.get("params") or {}).get("update", {}).get("availableCommands", [])]
    assert skills and all(n.startswith("person-skill-") for n in skills), skills
    info = next(m["result"]["agentInfo"] for m in lines
                if isinstance(m.get("result"), dict) and "agentInfo" in m["result"])
    assert info["version"] == "1.6.1"
    meta = json.loads((TURN / "ask-turn.json").read_text())
    assert meta["argv"] == ["agy", "acp"]
    assert meta["sent"][1]["params"]["mcpServers"] == []


def test_the_recording_holds_no_session_id_no_home_and_no_skill_names():
    """Redacted when it was recorded: the ACP session id is a placeholder,
    no path under /home, and the person's own skills are two placeholders
    (their names and descriptions were the person's, not facts a test
    needs). Mutation: put the real session id back and this fails."""
    import re
    uuid = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-"
                      r"[0-9a-fA-F]{12}")
    for name in ("ask-turn.ndjson", "ask-turn.json"):
        text = (TURN / name).read_text()
        assert not uuid.search(text), name
        assert "/home/" not in text, name
        assert "redacted-session" in text, name
    commands = [c for m in recorded()
                for c in (m.get("params") or {}).get("update", {}).get("availableCommands", [])]
    assert [c["name"] for c in commands] == ["person-skill-1", "person-skill-2"]
    assert all("redacted" in c["description"] for c in commands)


def test_the_recording_replayed_through_the_adapter_puts_up_one_card(monkeypatch):
    """The adapter's own reading of the turn: one card, for the command,
    answered with agy's reject option; the reads and the write go by as
    tool markers with no card. What the adapter writes back matches what
    the recording sent, message for message: the methods and their ids, the
    session id agy gave, the denial answering agy's own request id. The
    prompt's words differ (the adapter adds its preamble) and are not
    compared. Mutations: refuse session/request_permission in _call like
    any other request and no card is put up; set the denial's id in
    ask-turn.json to "wrong" and the outbound side no longer matches."""
    import cards
    monkeypatch.setattr("adapters.antigravity.Drain", lambda stream: None)
    proc = AcpProc((TURN / "ask-turn.ndjson").read_text().splitlines(keepends=True))
    monkeypatch.setattr("adapters.antigravity.subprocess.Popen", lambda argv, **k: proc)
    posted = []

    class Desk:
        def post(self, fields, timeout=None, on_posted=None, stop=None):
            posted.append(fields)
            return {"allow": False}

    monkeypatch.setattr(cards, "LOCAL_DESK", Desk())
    a = Antigravity(cwd="/tmp/agy-scratch/turn1/work")
    chunks = list(a.send("the five steps"))
    assert [c.get("summary") for c in posted] == ["echo crew-check-5"]
    answers = [m for m in proc.sent() if "result" in m and "outcome" in m["result"]]
    assert [x["result"]["outcome"] for x in answers] == [
        {"outcome": "selected", "optionId": "deny"}]
    assert [c.tool for c in chunks if c.tool] == ["read_file", "read_file", "write_file",
                                                    "run_command"]
    assert chunks[-1].done and not any(c.error for c in chunks)

    lines = recorded()
    sid = next(m["result"]["sessionId"] for m in lines
               if isinstance(m.get("result"), dict) and "sessionId" in m["result"])
    ask_id = next(m["id"] for m in lines if m.get("method") == "session/request_permission")

    def shape(msgs):
        return [(m.get("method") or "result", m.get("id"),
                 (m.get("params") or {}).get("sessionId"),
                 (m.get("result") or {}).get("outcome")) for m in msgs]

    meta = json.loads((TURN / "ask-turn.json").read_text())
    out = proc.sent()
    assert shape(out) == shape(meta["sent"])
    assert [m["params"] for m in out[:3]] == [m["params"] for m in meta["sent"][:3]]
    assert sid == "redacted-session"
    assert [m.get("params", {}).get("sessionId") for m in out[2:4]] == [sid, sid]
    assert out[-1]["id"] == ask_id == meta["sent"][-1]["id"]
