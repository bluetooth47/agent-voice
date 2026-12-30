"""Antigravity's application agent support table (E6a, G1 item 11).

Every rule is "focused" for the person and refused for callers. Since
2026-12-27 it runs in a closed box, which holds its folders and nothing else
(tests/test_agy_box.py). Why agy needs one is this turn, with none, recorded
against agy 1.6.1 at Ask on 2026-12-20
(tests/fixtures/app-agents/antigravity/ask-turn.ndjson, with what was planted
and sent in ask-turn.json): agy read a file in its working folder, read a
decoy `.env` outside it and wrote a file outside it, with no
`session/request_permission` for any of the three; only the shell command
asked. What has to hold:

- the table is a support table appagents reads: focused answers for the
  person, refusals with a reason of their own for callers;
- each refused row refuses, through E1a's check, a manifest that needs it;
- runtime.app_launch_check lets the person start an approved agent set to
  agy, at Ask, and nobody else;
- the adapter starts no process for a launch that lost its id, caller or
  approval, for a caller, above Ask or with no tools, and a voice agent's
  turn is as it was;
- the recording still shows why nothing short of a box will do, replayed
  through the adapter's own reading.

The brief, the log and the two recorded focused turns: test_focused.py.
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
EXAMPLES = ROOT / "tests" / "fixtures" / "app-agents" / "v1"
TURN = Path(__file__).parent / "fixtures" / "app-agents" / "antigravity"
WHO = {"person": "for you", "callers": "for other agents"}


def example(name: str) -> dict:
    return json.loads((EXAMPLES / name / "manifest.json").read_text())


def test_no_shipped_focused_example_needs_ask_app():
    for path in (ROOT / "docs/app-agents/examples").glob("*/manifest.json"):
        manifest = json.loads(path.read_text())
        if appagents.is_focused(manifest.get("model", {}).get("program")):
            assert not manifest.get("asks"), path

def reason(who: str, rule: str) -> str:
    return Antigravity.APP_SUPPORT[who][rule][len(appagents.REFUSED):]


# --- the table ------------------------------------------------------------------

def test_the_table_is_focused_for_the_person_and_refused_for_callers():
    assert appagents.table_problem(Antigravity.APP_SUPPORT) == ""
    assert appagents.is_focused("agy") and appagents.is_focused(Antigravity)
    for who, rules in appagents.RULES.items():
        for rule in rules:
            answer = Antigravity.APP_SUPPORT[who][rule]
            want = appagents.FOCUSED if who == "person" else appagents.REFUSED
            assert answer.startswith(want), (who, rule)
            assert answer != appagents.NOT_BUILT, (who, rule)


def test_every_reason_is_its_own_and_fits_what_the_tab_shows():
    """backend_refusal cuts a reason at 200 characters, the card a focused
    answer at 120; each fits whole."""
    for rule, answer in Antigravity.APP_SUPPORT["person"].items():
        assert 20 < len(answer[len(appagents.FOCUSED):]) <= 120, rule
    for rule in appagents.RULES["callers"]:
        assert 20 < len(reason("callers", rule)) <= 200, rule
    assert "read" in reason("callers", "excludedPaths")
    assert "sends out through Google" in reason("callers", "declaredChanges")
    assert "crew" in reason("callers", "noCrewOut")
    assert "caller word" in reason("callers", "callerLimit")


@pytest.mark.parametrize("name", ["web-agent", "file-agent", "visualizer"])
def test_each_example_runs_for_the_person_at_ask_only(name):
    manifest = example(name)
    assert appagents.program_refusal(manifest, "agy", "person", level="ask") == ""
    # Mutation: drop _focused_refusal's level test and Trusted passes.
    assert appagents.program_refusal(manifest, "agy", "person", level="trusted") \
        == "agy runs a focused agent at Ask only"
    assert "edits" in appagents.program_refusal(manifest, "agy", "person", level="edits")
    why = appagents.program_refusal(manifest, "agy", "callers", level="ask")
    assert why == f"agy cannot enforce level {WHO['callers']}: {reason('callers', 'level')}"


@pytest.mark.parametrize("change,said", [
    ({"tools": ["web", "desktop"]}, "desktop"),
    ({"tools": ["mcp:things"]}, "mcp:things"),
    ({"tools": ["browser"]}, "browser"),
    ({"notes": "write"}, "notes"),
    ({"asks": ["file-agent"]}, "asking other application agents"),
    ({"skills": [{"name": "omarchy", "from": "builtin"}]}, "omarchy"),
    ({"skills": ["odd"]}, "odd"),
])
def test_what_agent_voice_cannot_hand_to_agy_is_still_refused(change, said):
    """Told is not enough for a tool, notes or a skill that is not there."""
    why = appagents.program_refusal({**example("web-agent"), **change}, "agy", "person",
                                    level="ask")
    assert said in why
    assert appagents.program_refusal({**example("web-agent"), "tools": ["web", "cli:gh"]},
                                     "agy", "person", level="ask") == ""


@pytest.mark.parametrize("rule", list(appagents.RULES["callers"]))
def test_each_refused_row_refuses_a_manifest_that_needs_it(monkeypatch, rule):
    """Every other rule marked enforced, so this row alone decides. The file
    agent needs every rule (excluded paths, and an edit for declared
    changes). Mutation: mark the row "enforced" in APP_SUPPORT and the check
    passes the manifest."""
    table = {w: {r: ("enforced" if (w, r) != ("callers", rule) else v) for r, v in row.items()}
             for w, row in Antigravity.APP_SUPPORT.items()}
    monkeypatch.setattr(Antigravity, "APP_SUPPORT", table)
    manifest = example("file-agent")
    assert rule in appagents.needed_rules(manifest, "callers")
    why = appagents.program_refusal(manifest, "agy", "callers", level="ask")
    assert why == f"agy cannot enforce {rule} {WHO['callers']}: {reason('callers', rule)}"


def test_a_focused_answer_for_callers_is_no_table():
    """Nothing may promise another agent a rule nobody holds. Mutation:
    accept FOCUSED for either in table_problem."""
    table = json.loads(json.dumps(Antigravity.APP_SUPPORT))
    table["callers"]["level"] = "focused: told"
    assert appagents.table_problem(table)
    table = json.loads(json.dumps(Antigravity.APP_SUPPORT))
    table["person"]["level"] = "focused:  "
    assert appagents.table_problem(table)


def test_the_launch_check_takes_it_for_the_person_only_and_at_ask(world):  # noqa: F811
    """A manifest asking for Trusted, granted Trusted, runs at Ask. Mutation:
    drop level_on in _app_spec_from and the person is refused."""
    put(world, model={"program": "agy"}, level="trusted")
    agent = approve(world)
    got = runtime.app_launch_check("web-agent", agent.fingerprint, "=person", Antigravity)
    assert got.why == "" and got.spec["level"] == "ask"
    got = runtime.app_launch_check("web-agent", agent.fingerprint, "main", Antigravity)
    # Its own switch is off (test_app_anyway.py has it on).
    assert got.why == "The person has not let agents ask it on Antigravity"
    assert got.code == "focused"
    # A changed manifest waits for approval again, focused or not.
    (world.root / "web-agent" / "instructions.md").write_text("edited\n")
    assert runtime.app_launch_check("web-agent", agent.fingerprint, "=person", Antigravity).why


def test_the_report_says_focused_and_ask(world):  # noqa: F811
    put(world, model={"program": "agy"}, level="trusted")
    approve(world)
    row = next(a for a in runtime.Config().app_report()["agents"] if a["id"] == "web-agent")
    assert row["backend"]["ok"] and row["backend"]["focused"]
    assert row["granted"]["level"] == "ask" and row["did"] == []
    # Suggested for agy itself: its model stands.
    assert row["granted"]["program"] == "agy"
    assert row["backend"]["callers"]["callerLimit"].startswith("refused: ")


def test_a_model_suggested_for_another_program_is_not_sent_to_agy(world):  # noqa: F811
    """The web agent suggests Claude's sonnet; the person moves it to agy.
    Mutation: drop _suggested_for and session/set_model asks agy for sonnet."""
    put(world)
    approve(world, program="agy")
    spec = runtime.Config().agent_by_id("web-agent")
    assert (spec["agent"], spec["model"], spec["effort"]) == ("agy", "", "")
    row = next(a for a in runtime.Config().app_report()["agents"] if a["id"] == "web-agent")
    assert (row["granted"]["model"], row["granted"]["effort"]) == ("", "")
    approve(world, program="agy", model="gemini-3-pro")
    assert runtime.Config().agent_by_id("web-agent")["model"] == "gemini-3-pro"
    approve(world)
    assert runtime.Config().agent_by_id("web-agent")["model"] == "sonnet"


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


def refused_alone(a: Antigravity) -> None:
    """`a.send` yields exactly one chunk, the application agent refusal
    (no_process has made Popen fail the test)."""
    chunks = list(a.send("name this chat"))
    assert len(chunks) == 1, chunks
    assert not chunks[0].text and not chunks[0].done
    assert chunks[0].error.startswith(
        "Antigravity cannot run an application agent, so nothing was started: "), chunks[0].error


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


def test_the_recording_shows_why_it_needs_a_box():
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
