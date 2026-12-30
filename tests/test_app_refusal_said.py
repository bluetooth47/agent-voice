"""What the person hears when Agent Voice refuses an application agent (FXB 1).

Every refusal of an application agent's launch or turn is Agent Voice's own
sentence -- "Agent Voice did not start it: ..." or "Agent Voice stopped it:
..." (adapters/claude_code.py, codex.py, gemini.py, cli_agent.py), or
Antigravity's "... cannot run an application agent" -- and the reason after
the head can carry what the CLI reported: its version, a server's name. So
failure.classify() used to hear the voice agents' extra-flags sentence
("... Agents, Advanced tab, says which.") in the head, or, for the
stopped ones, the general patterns in the reason: a version 2.1.429 was a
usage limit, a server named oauth-... an expired login. These pin the kind
of its own, ahead of all of those, and a sentence that names the agent and
says only what is true.
"""
from __future__ import annotations

import json

import pytest

import failure
from adapters.base import Chunk
from adapters.claude_code import AppRefused, Refusal, refused_error
from crew import Persona

#: Shaped like each place that writes one (the reason after the head is
#: what a CLI reported or a check found), with numbers and names that the
#: general patterns would take for something else.
APP = [
    # claude_code: the launch check, a version the CLI reported.
    "Agent Voice did not start it: Claude Code changed since its guard was "
    "recorded (it reports 2.1.429; recorded 2.1.337).",
    # claude_code: a turn's init, a server the CLI reported.
    "Agent Voice stopped it: Claude Code started a tool server nobody approved (oauth-proxy).",
    "Agent Voice stopped it: Claude Code loaded a plugin nobody approved (http-401-retry).",
    "Agent Voice did not start it: Claude Code loaded a skill nobody approved (pay-402).",
    "Agent Voice stopped it: Claude Code said nothing it could be checked by.",
    # codex: the launch check's reason after the head.
    "Agent Voice did not start it: it is set to run on claude now, not codex.",
    # gemini's own head, and its table.
    "Agent Voice did not start it on gemini: gemini has no support table, so it "
    "cannot run an application agent.",
    "Agent Voice did not start it: gemini cannot enforce fullGuard for you: no hook.",
    # The template adapters' and Antigravity's.
    "Agent Voice did not start it: copilot cannot run an application agent: it "
    "cannot enforce fullGuard for other agents (rate limit unknown)",
    "Antigravity cannot run an application agent, so nothing was started: it "
    "cannot enforce fullGuard (no hook)",
    # Raised rather than yielded, as the turn's catch writes it.
    "AppRefused: Agent Voice did not start it: an application agent is started only "
    "for someone, the person or an agent, and this launch did not say who.",
]

#: The voice agents' extra flags and variables, exactly as launch_extras
#: writes them: still "refused", and only these.
EXTRAS = [
    "Agent Voice did not start it: its extra flag --bare is never passed: it starts "
    "Claude Code with no hooks. Clear it on Agents, Advanced.",
    "Agent Voice did not start it: its environment variables cannot be read. Clear "
    "them on Agents, Advanced.",
    "Agent Voice did not start it: ANTHROPIC_BASE_URL is never set for an agent: it "
    "sends the key elsewhere. Remove it on Agents, Advanced.",
    "Agent Voice did not start it: FOO has a value that cannot be passed. Remove it "
    "on Agents, Advanced.",
]


@pytest.mark.parametrize("text", APP)
def test_an_application_agent_refusal_is_its_own_kind(text):
    assert failure.classify(text) == "app_refused"


@pytest.mark.parametrize("text", EXTRAS)
def test_the_extras_sentence_is_still_the_extras_kind(text):
    assert failure.classify(text) == "refused"


@pytest.mark.parametrize("number, general", [("429", "limit"), ("401", "auth"),
                                             ("402", "credit"), ("oauth-x", "auth")])
def test_what_the_cli_reported_is_not_read_as_a_general_failure(number, general):
    """Each number or name alone is the general kind; behind the head it is
    the refusal's."""
    assert failure.classify(f"API Error: {number}") == general
    for head in ("Agent Voice stopped it", "Agent Voice did not start it"):
        assert failure.classify(f"{head}: Claude Code reported {number}.") == "app_refused"


def test_the_words_quoted_inside_another_error_are_not_a_refusal():
    """A CLI's error can quote the prompt; only an error that begins with
    the head is one of ours."""
    said = "HTTP 429: Too Many Requests (prompt: why did agent voice stopped it)"
    assert failure.classify(said) == "limit"
    assert failure.classify("you asked: Agent Voice did not start it: x. Clear it on "
                            "Agents, Advanced.") == "unknown"


def test_the_sentence_names_the_agent_and_never_the_reason():
    text = APP[1]
    said = failure.spoken(failure.classify(text), "claude", text, label="File agent", app=True)
    assert said == "Agent Voice stopped File agent: it is not running as you approved it."
    assert "oauth" not in said and "sign in" not in said
    text = APP[0]
    said = failure.spoken(failure.classify(text), "claude", text, label="File agent", app=True)
    assert said == "Agent Voice did not start File agent: it would not run as you approved it."
    assert "2.1" not in said and "usage limit" not in said


def test_the_audit_log_is_named_only_when_the_caller_says_a_line_was_written():
    """The caller knows (an application agent on Claude Code, whose adapter
    writes one for each refusal); an error's code alone is not that."""
    stopped = Refusal("init-server", APP[1])
    assert failure.spoken("app_refused", "claude", stopped, label="File agent", app=True,
                          audited=True) == (
        "Agent Voice stopped File agent: it is not running as you approved it. "
        "The audit log says why.")
    started = refused_error(AppRefused("cli-changed", APP[0]))
    assert failure.spoken(failure.classify(started), "claude", started, label="File agent",
                          app=True, audited=True).endswith(" The audit log says why.")
    assert "audit" not in failure.spoken("app_refused", "claude", started, label="File agent",
                                         app=True)
    assert "audit" not in failure.spoken("app_refused", "agy", APP[-2], label="Web agent",
                                         app=True)
    # Never for anyone but an application agent, whatever it is handed.
    assert "audit" not in failure.spoken("app_refused", "claude", started, audited=True)


def test_without_its_name_it_is_named_by_its_program():
    assert failure.spoken("app_refused", "agy", APP[-2], app=True) == (
        "Agent Voice did not start Antigravity: it would not run as you approved it.")


@pytest.mark.parametrize("name", ["", "\x01", "\x1b[2J"])
def test_an_unshowable_variable_name_is_still_the_extras_kind(name):
    """FXB round 1: launch_extras strips control characters from the name it
    shows, so an empty or control-character name gives "did not start it:
    is never set ...", which must not read as an application agent's.
    Mutation: `{0,64}` back to `{1,64}` in _EXTRAS."""
    import launch_extras
    with pytest.raises(launch_extras.LaunchRefused) as got:
        launch_extras.checked_env("claude", {name: "x"})
    text = str(got.value)
    if name in ("", "\x01"):
        assert "it:  is never set for an agent" in text, text   # nothing of the name shown
    assert failure.classify(text) == "refused"
    assert failure.classify(refused_error(got.value)) == "refused"


def test_someone_elses_error_of_that_shape_claims_no_approval():
    """A voice agent whose id an application agent claims is refused with an
    application agent's sentence by its adapter; it is told only that Agent
    Voice did not start it, never "as you approved it" or the audit log."""
    text = refused_error(AppRefused("no-words", "Agent Voice did not start it: an application "
                                    "agent needs its own id and the approval it is started under."))
    assert failure.spoken(failure.classify(text), "claude", text) == \
        "Agent Voice did not start Claude."
    assert failure.spoken("app_refused", "claude", APP[1]) == "Agent Voice stopped Claude."


# --- in a turn ----------------------------------------------------------------

class Refusing:
    name = "claude"

    def __init__(self, error):
        self.error = error

    def send(self, text, session_id=None):
        yield Chunk(session_id=session_id)
        yield Chunk(error=self.error)

    def cancel(self):
        pass


@pytest.mark.parametrize("why, said", [
    (Refusal("cli-changed", APP[0]),
     "Agent Voice did not start File agent: it would not run as you approved it. "
     "The audit log says why."),
    (Refusal("init-server", APP[1]),
     "Agent Voice stopped File agent: it is not running as you approved it. "
     "The audit log says why."),
])
def test_the_person_hears_the_agent_named_in_a_refused_turn(daemon, capsys, why, said):
    app = Persona("files", {"id": "files", "label": "File agent", "kind": "app"})
    app.agent = Refusing(why)
    app.speaker = daemon.speaker
    last = {"transcript": "x"}
    with daemon._as(app):
        daemon.answer("where is my rubric", last)
    assert daemon.speaker.said == [said]
    assert "agent error: app_refused" in capsys.readouterr().out


def test_a_voice_agent_refused_extra_flag_is_said_as_before(daemon):
    daemon.agent = Refusing(Refusal("launch-refused", EXTRAS[0]))
    daemon.answer("hello", {"transcript": "x"})
    assert daemon.speaker.said == [
        "Claude was not started: one of its launch settings is never passed. "
        "Agents, Advanced tab, says which."]


def test_an_application_agents_own_it_has_is_not_the_extras():
    """The launch check's "it has no application agent id" opens like the
    extras' "it has more than N extra flags": only the latter is theirs."""
    assert failure.classify("Agent Voice did not start it: it has no application agent "
                            "id.") == "app_refused"
    assert failure.classify("Agent Voice did not start it: it has more than 16 extra flags. "
                            "Clear it on Agents, Advanced.") == "refused"


def test_a_voice_agent_whose_id_is_claimed_is_not_told_as_you_approved_it(daemon):
    """In a turn: a voice agent (its spec has no kind "app") on Claude Code
    whose turn comes back with Agent Voice's application-agent refusal."""
    voice = Persona("helper", {"id": "helper", "label": "Helper"})
    voice.agent = Refusing(refused_error(AppRefused(
        "no-words", "Agent Voice did not start it: an application agent needs its own id "
        "and the approval it is started under.")))
    voice.speaker = daemon.speaker
    with daemon._as(voice):
        daemon.answer("hello", {"transcript": "x"})
    assert daemon.speaker.said == ["Agent Voice did not start Claude."]


def test_an_application_agent_off_claude_is_not_pointed_at_the_audit_log(daemon):
    """Only Claude Code's adapter writes a line for a refusal."""
    class Codex(Refusing):
        name = "codex"
    app = Persona("files", {"id": "files", "label": "File agent", "kind": "app"})
    app.agent = Codex("Agent Voice did not start it: it is not approved now.")
    app.speaker = daemon.speaker
    with daemon._as(app):
        daemon.answer("hello", {"transcript": "x"})
    assert daemon.speaker.said == [
        "Agent Voice did not start File agent: it would not run as you approved it."]


@pytest.mark.parametrize("speech, partial", [(False, ""), (False, "I found one file."), (True, "")])
def test_a_failed_turn_publishes_its_reason(daemon, monkeypatch, speech, partial):
    from test_typed import _record
    app = Persona("files", {"id": "files", "label": "File agent", "kind": "app"})
    app.agent = Refusing(APP[0])
    app.speaker = daemon.speaker if speech else None
    if partial:
        app.agent.send = lambda *args: iter([Chunk(text=partial), Chunk(error=APP[0])])
    seen = _record(daemon, monkeypatch)
    why = failure.spoken("app_refused", "claude", APP[0], label="File agent", app=True,
                         audited=True)
    with daemon._as(app):
        daemon.answer("find a file", {"transcript": "find a file"})
    assert any(s.get("reply") == " ".join(filter(None, (partial, why))) for s in seen), seen


def test_text_either_side_of_a_tool_call_does_not_run_together(daemon, monkeypatch):
    from test_typed import _record

    p = Persona("files", {"id": "files", "label": "File agent", "kind": "app"})
    p.agent = Refusing(None)
    p.agent.send = lambda *args: iter([Chunk(text="Let me look for that file."), Chunk(tool="Read"),
                                       Chunk(text="It is in the second folder.")])
    p.speaker = None
    seen = _record(daemon, monkeypatch)
    with daemon._as(p):
        daemon.answer("where", {"transcript": "where"})
    assert seen[-1]["reply"] == "Let me look for that file. It is in the second folder."


@pytest.mark.parametrize("app_agent", [True, False])
def test_the_joined_app_reply_is_flattened_for_state_history_and_chats(daemon, monkeypatch, app_agent):
    from test_typed import _record

    p = Persona("files", {"id": "files", "label": "File agent",
                          "kind": "app" if app_agent else "voice"})
    p.agent = Refusing(None)
    p.agent.send = lambda *args: iter([
        Chunk(text="**Here is a long first sentence.\n"),
        Chunk(text="Here is the second sentence.**\n\n# Where\n~/Pictures/**"),
    ])
    p.speaker = None
    seen = _record(daemon, monkeypatch)
    chats = []
    monkeypatch.setattr(daemon, "save_chat", lambda heard, reply, **kw: chats.append(reply))
    expected = ("Here is a long first sentence.\nHere is the second sentence.\n\nWhere\n~/Pictures/**"
                if app_agent else
                "**Here is a long first sentence. Here is the second sentence.**\n\n# Where\n~/Pictures/**")
    with daemon._as(p):
        daemon.answer("where", {"transcript": "where"})
    assert seen[-1]["reply"] == expected
    assert json.loads(daemon.history.path.read_text().splitlines()[-1])["reply"] == expected
    assert chats == [expected]
