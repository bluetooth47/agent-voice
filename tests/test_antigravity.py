"""The Antigravity envelope, a hung backend, and saying why one is missing.

Recorded from agy 1.2.8 answering live on 2026-09-23, not from --help. The
envelope is the whole contract here: one JSON object, emitted on failure as
well as success, from a process that exits 0 either way.
"""
from __future__ import annotations

import json
import subprocess
import time

import pytest

from adapters import explain
from adapters.antigravity import Antigravity
from adapters.base import Watchdog


def replay(lines, monkeypatch, **kw):
    class FakeProc:
        stdout = iter([ln + "\n" for ln in lines])
        stderr = None
        returncode = 0
        def wait(self): return 0
        def poll(self): return 0

    monkeypatch.setattr("adapters.antigravity.subprocess.Popen",
                        lambda argv, **k: FakeProc())
    # Print mode: "trusted", or a turn with no tools. "ask" is `agy acp`,
    # replayed in TestAskThroughAcp.
    kw.setdefault("level", "trusted")
    return list(Antigravity(**kw).send("hi"))


SUCCESS = json.dumps({
    "conversation_id": "a653d848-5c83-42f9-b963-b895deaa76f4",
    "status": "SUCCESS",
    "response": "A wake word is a spoken phrase that activates a device.\n",
    "duration_seconds": 3.4, "num_turns": 1,
    "usage": {"input_tokens": 11810, "output_tokens": 27},
})
# Observed verbatim when unauthenticated -- note the process still exits 0.
FAILURE = json.dumps({
    "conversation_id": "", "status": "ERROR", "response": "",
    "error": "authentication failed or timed out",
    "duration_seconds": 0, "num_turns": 0, "usage": {},
})


class TestEnvelope:
    def test_the_answer_is_spoken(self, monkeypatch):
        text = "".join(c.text for c in replay([SUCCESS], monkeypatch) if c.text)
        assert "A wake word is a spoken phrase" in text

    def test_the_conversation_id_becomes_the_session(self, monkeypatch):
        chunks = replay([SUCCESS], monkeypatch)
        assert any(c.session_id == "a653d848-5c83-42f9-b963-b895deaa76f4"
                   for c in chunks)

    def test_failure_is_an_error_not_an_empty_answer(self, monkeypatch):
        """agy exits 0 when authentication fails. Trusting the exit code
        would turn that into a successful silent reply -- which in a voice
        interface is indistinguishable from the assistant ignoring you."""
        chunks = replay([FAILURE], monkeypatch)
        assert any(c.error == "authentication failed or timed out" for c in chunks)
        assert not any(c.text for c in chunks)

    def test_diagnostics_sharing_stdout_are_stepped_over(self, monkeypatch):
        noisy = ["Warning: something", "not json", "", SUCCESS]
        text = "".join(c.text for c in replay(noisy, monkeypatch) if c.text)
        assert "A wake word is a spoken phrase" in text

    def test_an_envelope_that_never_arrives_is_reported(self, monkeypatch):
        chunks = replay(["just chatter"], monkeypatch)
        assert any(c.error for c in chunks)


class TestLevelsBecomeFlags:
    """The level is declared as a flag before the turn rather than asked
    during it -- which is why a backend that cannot prompt can still have
    more than one honest posture."""

    def test_trusted_skips_permissions(self):
        argv = Antigravity(level="trusted", cwd="/tmp")._argv("hi", None)
        assert "--dangerously-skip-permissions" in argv

    @pytest.mark.parametrize("level", ["ask", "trusted"])
    def test_a_turn_with_no_tools_is_held_in_plan_mode_at_any_level(self, level):
        """A chat's name: nothing it is asked may run, trusted agent or not."""
        a = Antigravity(level=level, cwd="/tmp")
        a.no_tools = True
        argv = a._argv("hi", None)
        assert argv[argv.index("--mode") + 1] == "plan"
        assert "--dangerously-skip-permissions" not in argv

    def test_edits_is_not_offered(self):
        """Measured, not assumed: asked to write outside the project at
        --mode accept-edits --add-dir <project>, agy did it and reported
        SUCCESS -- with default settings and with allowNonWorkspaceAccess
        off. Our "edits" means confined to the project, so offering it here
        would import a guarantee from the Claude Code row of the same screen.
        """
        assert "edits" not in Antigravity().levels

    def test_a_stale_stored_edits_cannot_reach_the_flag(self):
        """Someone who chose edits before it was withdrawn must not keep
        getting accept-edits."""
        from adapters import load
        a = load("agy", level="edits", cwd="/tmp")
        assert a is None or a.level == "ask"
        argv = Antigravity(cwd="/tmp")
        argv.level = "edits"          # forced past every constructor guard
        assert "accept-edits" not in argv._argv("hi", None)
        argv.no_tools = True
        assert "accept-edits" not in argv._argv("hi", None)

    def test_the_posture_does_not_claim_confinement(self):
        assert "not confined" in Antigravity().posture("trusted")

    def test_the_project_is_the_workspace(self):
        argv = Antigravity(cwd="/tmp/project", level="trusted")._argv("hi", None)
        assert argv[argv.index("--add-dir") + 1] == "/tmp/project"

    def test_a_session_resumes(self):
        argv = Antigravity(level="trusted")._argv("hi", "abc-123")
        assert argv[argv.index("--conversation") + 1] == "abc-123"


class TestWatchdog:
    def test_silence_is_killed(self):
        proc = subprocess.Popen(["sleep", "30"], stdout=subprocess.PIPE, text=True)
        dog = Watchdog(proc, 1.0)
        start = time.monotonic()
        for _ in proc.stdout:
            dog.poke()
        proc.wait(); dog.stop()
        assert dog.fired
        assert time.monotonic() - start < 10

    def test_a_backend_that_keeps_talking_is_left_alone(self):
        """Idle, not total: a long task that streams is still working."""
        proc = subprocess.Popen(
            ["bash", "-c", "for i in 1 2 3 4; do echo tick; sleep 0.5; done"],
            stdout=subprocess.PIPE, text=True)
        dog = Watchdog(proc, 1.2)
        for _ in proc.stdout:
            dog.poke()
        proc.wait(); dog.stop()
        assert not dog.fired


class TestExplain:
    def test_an_unknown_agent(self):
        assert "not an agent" in explain("nonsuch")

    def test_nothing_chosen(self, monkeypatch):
        """Must not depend on which agent this machine happens to have set."""
        import adapters
        monkeypatch.setattr(adapters, "omarchy_default", lambda: None)
        assert "omarchy default agent" in explain("")

    def test_a_healthy_agent_is_not_slandered(self, monkeypatch):
        """explain() is also used to check, so it must not invent a fault."""
        monkeypatch.setattr("adapters.antigravity.installed", lambda _: True)
        assert explain("agy") == ""


# --- "ask" through `agy acp`: a tool is a card -----------------------------------

FIXTURES = __import__("pathlib").Path(__file__).parent / "fixtures" / "acp"
#: The command both recordings asked about (agy 1.6.1, 2026-12-18).
ASKED = "ls -a /tmp/agyprobe"


class AcpProc:
    """A recorded `agy acp` run played back: its stdout line by line, what
    the adapter writes kept for the assertions."""

    def __init__(self, lines):
        self._lines = list(lines)
        self.written = []
        self.pid = 999999
        proc = self

        class Out:
            def readline(self):
                return proc._lines.pop(0) if proc._lines else ""
            def close(self): pass

        class In:
            def write(self, text): proc.written.append(text)
            def flush(self): pass
            def close(self): pass

        self.stdout, self.stdin, self.stderr = Out(), In(), None

    def poll(self):
        return None if self._lines else 0

    def wait(self, timeout=None):
        return 0

    def sent(self):
        return [json.loads(t) for t in self.written]


def acp(monkeypatch, fixture, answer, lines=None, **kw):
    """Replay `fixture` with the desk answering `answer` (a dict, None, or
    an exception to raise). Returns (chunks, proc, cards posted)."""
    import cards
    monkeypatch.setattr("adapters.antigravity.Drain", lambda stream: None)
    if lines is None:
        lines = (FIXTURES / fixture).read_text().splitlines(keepends=True)
    proc = AcpProc(lines)
    argvs = []
    monkeypatch.setattr("adapters.antigravity.subprocess.Popen",
                        lambda argv, **k: argvs.append(argv) or proc)
    posted = []

    class Desk:
        def post(self, fields, timeout=None, on_posted=None, stop=None):
            posted.append(fields)
            if isinstance(answer, BaseException):
                raise answer
            return answer

    monkeypatch.setattr(cards, "LOCAL_DESK", Desk())
    kw.setdefault("model", "gemini-4-neon-low")
    a = Antigravity(cwd="/tmp/agyprobe", **kw)
    chunks = list(a.send("say what ls prints"))
    proc.argv = argvs[0]
    return chunks, proc, posted


def picked(proc):
    """The option the adapter answered agy's permission request with."""
    answers = [m for m in proc.sent() if "result" in m and "outcome" in m["result"]]
    assert len(answers) == 1
    return answers[0]["result"]["outcome"]


def spoken(chunks):
    return "".join(c.text for c in chunks if c.text)


class TestAskThroughAcp:
    """agy asks its ACP client before a command or an edit and waits; that
    question is a card, and only a checked yes runs the tool. Replayed from
    tests/fixtures/acp/, recorded from agy 1.6.1 answering each way."""

    def test_ask_starts_agy_acp_and_keeps_the_prompt_out_of_argv(self, monkeypatch):
        chunks, proc, _ = acp(monkeypatch, "allow.ndjson", {"allow": True})
        assert proc.argv == ["agy", "acp"]
        prompt = [m for m in proc.sent() if m.get("method") == "session/prompt"]
        assert "say what ls prints" in prompt[0]["params"]["prompt"][0]["text"]

    def test_a_yes_runs_the_tool(self, monkeypatch):
        chunks, proc, posted = acp(monkeypatch, "allow.ndjson", {"allow": True})
        assert posted and posted[0]["summary"] == ASKED
        assert posted[0]["tool"] == "run_command"
        assert picked(proc) == {"outcome": "selected", "optionId": "allow"}
        assert "empty" in spoken(chunks)
        assert chunks[-1].done

    def test_a_no_is_the_reject_option_and_is_said(self, monkeypatch):
        chunks, proc, _ = acp(monkeypatch, "deny.ndjson",
                              {"allow": False, "reason": "Denied at the desktop."})
        assert picked(proc) == {"outcome": "selected", "optionId": "deny"}
        assert "did not get it" in spoken(chunks)

    @pytest.mark.parametrize("answer", [
        None,                                   # nobody answered in time
        {"allow": "yes"},                       # truthy is not True
        {"allow": 1},
        {},
        "allow",                                # not even a dict
        RuntimeError("desk broke"),             # the asking itself raised
    ], ids=["silence", "string", "one", "empty", "bare", "raises"])
    def test_anything_but_a_literal_yes_refuses(self, monkeypatch, answer):
        """Silence, corruption and malformed answers all deny: a client that
        could not answer must not have permitted."""
        chunks, proc, _ = acp(monkeypatch, "allow.ndjson", answer)
        assert picked(proc)["optionId"] == "deny"

    def test_allow_always_is_never_picked(self, monkeypatch):
        """"Always" would be saved in agy's own settings, out of reach."""
        lines = (FIXTURES / "allow.ndjson").read_text().splitlines(keepends=True)
        lines = [ln.replace('"kind":"allow_once"', '"kind":"allow_always"')
                 .replace('"kind": "allow_once"', '"kind": "allow_always"') for ln in lines]
        assert any("allow_always" in ln for ln in lines)
        chunks, proc, posted = acp(monkeypatch, "", {"allow": True}, lines=lines)
        assert picked(proc)["optionId"] == "deny"
        assert posted == []                     # nothing to say yes to: not asked

    def test_a_malformed_request_refuses_without_a_card(self, monkeypatch):
        lines = (FIXTURES / "allow.ndjson").read_text().splitlines(keepends=True)
        lines = [json.dumps({**json.loads(ln), "params": "garbage"}) + "\n"
                 if "request_permission" in ln else ln for ln in lines]
        chunks, proc, posted = acp(monkeypatch, "", {"allow": True}, lines=lines)
        assert posted == []
        assert picked(proc) == {"outcome": "cancelled"}

    def test_a_call_with_nothing_to_show_refuses_without_a_card(self, monkeypatch):
        """A yes to a card with no detail approves a call nobody saw."""
        lines = (FIXTURES / "allow.ndjson").read_text().splitlines(keepends=True)
        out = []
        for ln in lines:
            msg = json.loads(ln)
            if msg.get("method") == "session/request_permission":
                msg["params"]["toolCall"] = {"name": "run_command"}
                ln = json.dumps(msg) + "\n"
            out.append(ln)
        chunks, proc, posted = acp(monkeypatch, "", {"allow": True}, lines=out)
        assert posted == []
        assert picked(proc)["optionId"] == "deny"

    def test_the_mode_is_set_to_asking_before_the_prompt(self, monkeypatch):
        """A saved agentMode of "auto" approves commands without asking."""
        _, proc, _ = acp(monkeypatch, "allow.ndjson", {"allow": True})
        methods = [m.get("method") for m in proc.sent() if "method" in m]
        mode = methods.index("session/set_mode")
        assert mode < methods.index("session/prompt")
        sent = [m for m in proc.sent() if m.get("method") == "session/set_mode"]
        assert sent[0]["params"]["modeId"] == "default"

    def test_a_refused_mode_sends_no_prompt(self, monkeypatch):
        lines = (FIXTURES / "allow.ndjson").read_text().splitlines(keepends=True)
        out = []
        for ln in lines:
            msg = json.loads(ln)
            if msg.get("id") == 4 and "result" in msg:      # set_mode's answer
                ln = json.dumps({"jsonrpc": "2.0", "id": 4,
                                 "error": {"code": -32602, "message": "no such mode"}}) + "\n"
            out.append(ln)
        chunks, proc, _ = acp(monkeypatch, "", {"allow": True}, lines=out)
        assert not any(m.get("method") == "session/prompt" for m in proc.sent())
        assert any(c.error == "no such mode" for c in chunks)

    def test_a_request_it_does_not_serve_is_refused_not_left_waiting(self, monkeypatch):
        lines = (FIXTURES / "allow.ndjson").read_text().splitlines(keepends=True)
        ask = json.dumps({"jsonrpc": "2.0", "id": 77, "method": "fs/read_text_file",
                          "params": {"path": "/etc/passwd"}}) + "\n"
        chunks, proc, _ = acp(monkeypatch, "", {"allow": True}, lines=[ask] + lines)
        refused = [m for m in proc.sent() if m.get("id") == 77]
        assert refused and "error" in refused[0]

    def test_a_turn_with_no_tools_never_asks(self, monkeypatch):
        """A chat's name or Try it must never put a card up."""
        a = Antigravity(cwd="/tmp")
        a.no_tools = True
        assert a._argv("hi", None)[:1] == ["agy"] and "acp" not in a._argv("hi", None)
        assert "--mode" in a._argv("hi", None)

    def test_it_says_it_asks(self):
        assert Antigravity().guards_permissions is True
        assert "asks" in Antigravity().posture("ask")


class TestPrintModeRefusals:
    REFUSED = json.dumps({
        "conversation_id": "018a8bea-fd57-421e-b0b0-fd1cd1b94370", "status": "SUCCESS",
        "response": "", "num_turns": 1,
        "denied_actions": [{"action": "read_file", "display_name": "ReadFile"}]})

    def test_a_refused_tool_is_said_not_silent(self, monkeypatch):
        """Recorded 2026-12-18: an empty reply, the refusal only in
        `denied_actions`. Heard as nothing, it sounded like a hang-up."""
        text = spoken(replay([self.REFUSED], monkeypatch))
        assert "not allowed to read a file" in text

    def test_a_turn_with_no_tools_stays_quiet(self, monkeypatch):
        class FakeProc:
            stdout = iter([self.REFUSED + "\n"])
            stderr = None
            def wait(self): return 0
            def poll(self): return 0
        monkeypatch.setattr("adapters.antigravity.subprocess.Popen",
                            lambda argv, **k: FakeProc())
        a = Antigravity(level="ask")
        a.no_tools = True
        assert spoken(list(a.send("hi"))) == ""
