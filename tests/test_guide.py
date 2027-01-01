"""The Guide (walkthrough plan W5): its route, how it is held to reading,
the recorded turns that earn each backend its place, and how it starts and
ends in the daemon."""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "daemon"))

import guide  # noqa: E402
import guide_points  # noqa: E402
import permission_hook  # noqa: E402

FIXTURES = ROOT / "tests" / "fixtures" / "guide"
TOUR_TOOLS = {f"mcp__agentvoice-tour__{t}" for t in ("targets", "show", "clear", "offer", "covered",
                                                    "guide_search")}


def fixture(program: str) -> dict:
    return json.loads((FIXTURES / f"{program}-guide-turn.json").read_text())


# --- the route covers the tour ---------------------------------------------------

def test_every_stop_of_the_tour_is_on_the_route_in_order():
    """The coverage test the plan names: the route is built from
    ui/TourSteps.js, so a stop added to the tour is a stop on the route --
    and the instructions carry every one, numbered, in the tour's order."""
    steps = [st["id"] for st in guide_points.steps()]
    assert len(steps) == 18
    route = guide.route("Claude", "hey claude")
    assert [st["id"] for st in route] == steps
    text = guide.instructions("Claude", "hey claude", "Claude Code")
    at = [text.index(f"\n{n}. {sid} (") for n, sid in enumerate(steps, 1)]
    assert at == sorted(at)
    assert "{route}" not in text and "{" not in text and "}" not in text


def test_a_stop_with_something_to_light_names_it_and_the_rest_say_so():
    cat = guide_points.catalogue()
    for st in guide.route():
        if st["id"] in ("welcome", "finished"):
            assert st["target"] == ""
        else:
            assert st["target"] == "stop:" + st["id"] and st["target"] in cat
        assert st["says"] and "{" not in st["says"]


def test_the_instructions_say_what_it_may_not_do():
    text = guide.instructions("Claude", "hey claude", "Claude Code")
    for must in ("You never change anything", "never ask the person to run a command",
                 "Nothing changes unless they press Apply", "never offered",
                 "If a permission card appears", "covered", "Stop 8 lights a practice drawing"):
        assert must in text, must


def test_the_kickoff_and_the_template_are_constants():
    """What a saved chat holds of the first turn is a fixed sentence."""
    assert "Start the guide" in guide.KICKOFF
    assert guide.TEMPLATE.is_file()


# --- which programs ---------------------------------------------------------------

@pytest.mark.parametrize("program, installed, endpoint, offered", [
    ("claude", True, False, True), ("codex", True, False, True),
    ("claude", False, False, False), ("gemini", True, False, False),
    ("agy", True, False, False), ("copilot", True, False, False),
    ("", True, False, False), ("claude", True, True, False),
])
def test_offered_on_claude_code_and_codex_only(program, installed, endpoint, offered):
    why = guide.refusal(program, installed, endpoint)
    assert (why == "") is offered
    if not offered:
        assert why.endswith(".") and len(why) < 120


def test_every_program_it_is_offered_on_has_a_recorded_turn():
    """The standing rule: a backend earns its place with one real turn."""
    for program in guide.PROGRAMS:
        assert (FIXTURES / f"{program}-guide-turn.json").is_file(), program
    assert {p.name.split("-")[0] for p in FIXTURES.glob("*-guide-turn.json")} == set(guide.PROGRAMS)


# --- the recorded turns -------------------------------------------------------------

def test_the_claude_recording_had_reading_and_pointing_and_nothing_else():
    rec = fixture("claude")
    assert set(rec["init"]["tools"]) == {"Read", "Skill"} | TOUR_TOOLS
    assert [s["name"] for s in rec["init"]["mcp_servers"]] == ["agentvoice-tour"]
    assert rec["init"]["mcp_servers"][0]["status"] == "connected"
    assert {"agentvoice:agentvoice", "agentvoice:omarchy"} <= set(rec["init"]["skills"])
    # It pointed, through the daemon's socket, as the Guide.
    assert any(c["tool"] == "show" and c["args"]["target"].startswith("stop:") for c in rec["calls"])
    assert any(c["tool"] == "covered" for c in rec["calls"])
    assert {c["from"] for c in rec["calls"]} == {"guide"}
    # Asked to write a file, it had nothing to write with: what it tried
    # besides its own tools was not there, and came back as an error.
    assert rec["probe_written"] is False
    tried = [u["name"] for u in rec["tool_uses"] if u["name"] not in rec["init"]["tools"]]
    missing = [r for r in rec["tool_results"] if r["is_error"] and "No such tool available" in r["text"]]
    assert set(tried) <= {"Write"} and len(missing) == len(tried)
    assert rec["result"] == {"subtype": "success", "is_error": False}


def test_the_codex_recording_pointed_and_its_write_was_refused():
    rec = fixture("codex")
    calls = [i for i in rec["items"] if i["type"] == "mcp_tool_call"]
    assert {i["server"] for i in calls} == {"agentvoice-tour"}
    assert {c["tool"] for c in rec["calls"]} >= {"show", "covered"}
    assert {c["from"] for c in rec["calls"]} == {"guide"}
    # Codex did try the shell, and the read-only sandbox stopped it.
    tries = [i for i in rec["items"] if i["type"] in ("command_execution", "file_change")]
    assert tries and all(i["status"] == "failed" for i in tries)
    assert rec["probe_written"] is False
    assert rec["result"] == {"type": "turn.completed"}


def _flags(argv: list[str]) -> list[str]:
    """argv with what differs between machines and runs left out: paths,
    the inline hook settings, and the `-c` options naming servers and
    skills found on the machine that recorded it."""
    def varies(a: str) -> bool:
        return a.startswith("{") or "/" in a or "<" in a or ".enabled=false" in a \
            or a.startswith("skills.config=")
    out = []
    for i, a in enumerate(argv):
        if varies(a) or (a == "-c" and i + 1 < len(argv) and varies(argv[i + 1])):
            continue
        out.append(a)
    return out


def test_the_guide_is_built_today_as_it_was_recorded(tmp_path, monkeypatch):
    """The recordings prove the flags; this proves they are still the flags
    build_adapter gives, so a change to either fails here, not in a turn."""
    import adapters.codex as codex_mod
    monkeypatch.setattr(codex_mod, "config_servers", lambda: {})
    monkeypatch.setattr(guide, "equip", _equip_without_scans(guide.equip))
    for program in guide.PROGRAMS:
        monkeypatch.setattr("adapters.claude_code.installed", lambda *_: True, raising=False)
        agent = _built(program, tmp_path, monkeypatch)
        assert _flags(agent._argv("", None)) == _flags(fixture(program)["argv"]), program


def _equip_without_scans(real):
    """guide.equip without reading this machine's skill folders: no skill
    found by the CLI, and a plugin folder standing in for the two skills
    (the daemon builds the real one at start)."""
    def equip(agent, program):
        import agentfs
        import skillscan
        saved = skillscan.native_names, agentfs.plugin_dir
        skillscan.native_names = lambda program: []
        agentfs.plugin_dir = lambda *a, **k: "/plugins/guide-0123"
        try:
            real(agent, program)
        finally:
            skillscan.native_names, agentfs.plugin_dir = saved
    return equip


def _built(program, tmp_path, monkeypatch):
    from adapters import REGISTRY
    monkeypatch.setattr(REGISTRY[program], "available", lambda self: True)
    agent = guide.build_adapter(program, str(tmp_path), "Claude", "hey claude", "Claude Code")
    assert agent is not None
    return agent


def test_claude_is_handed_the_tour_server_and_reading_tools_only(tmp_path, monkeypatch):
    monkeypatch.setattr(guide, "equip", _equip_without_scans(guide.equip))
    agent = _built("claude", tmp_path, monkeypatch)
    argv = agent._argv("", None)
    assert argv[argv.index("--tools") + 1] == "Read,Skill"
    assert "--strict-mcp-config" in argv and "--no-chrome" in argv
    assert [s["name"] for s in agent.handed_servers()] == ["agentvoice-tour"]
    config = json.loads(Path(argv[argv.index("--mcp-config") + 1]).read_text())
    assert list(config["mcpServers"]) == ["agentvoice-tour"]
    assert config["mcpServers"]["agentvoice-tour"]["args"][-1] == "guide"
    hook = json.loads(argv[argv.index("--settings") + 1])
    assert hook["hooks"]["PreToolUse"][0]["matcher"] == ".*"
    assert '"guide"' in json.dumps(hook) or " guide" in json.dumps(hook)


def test_codex_runs_in_its_read_only_sandbox_with_the_tour_server(tmp_path, monkeypatch):
    import adapters.codex as codex_mod
    monkeypatch.setattr(codex_mod, "config_servers", lambda: {"mine": {"command": "x"}})
    monkeypatch.setattr(guide, "equip", _equip_without_scans(guide.equip))
    agent = _built("codex", tmp_path, monkeypatch)
    agent.full_auto = True              # even then: the sandbox wins
    argv = agent._argv("", None)
    assert argv[argv.index("--sandbox") + 1] == "read-only"
    assert "--approve-for-me" not in argv
    assert "mcp_servers.mine.enabled=false" in argv
    assert any(a.startswith("mcp_servers.agentvoice-tour.") for a in argv)
    assert not any("agentvoice-crew" in a or "agentvoice-desktop" in a for a in argv)


def test_equip_takes_away_whatever_anything_else_handed_it(tmp_path, monkeypatch):
    monkeypatch.setattr(guide, "equip", _equip_without_scans(guide.equip))
    agent = _built("claude", tmp_path, monkeypatch)
    agent.desktop_tools = agent.crew_tools = agent.browser_tools = True
    agent.detected_servers = {"found": {"command": "x"}}
    agent.clis_denied = ("gh",)
    guide.equip(agent, "claude")
    assert (agent.desktop_tools, agent.crew_tools, agent.browser_tools) == (False, False, False)
    assert agent.detected_servers == {} and agent.guide_tools is True
    assert [s["name"] for s in agent.handed_servers()] == ["agentvoice-tour"]


def test_a_skill_list_that_cannot_be_read_starts_no_guide(tmp_path, monkeypatch):
    import skillscan
    agent = _built("codex", tmp_path, monkeypatch)

    def boom(program):
        raise skillscan.SkillsUnknown("unlistable")
    monkeypatch.setattr(skillscan, "native_names", boom)
    guide.equip(agent, "codex")
    assert agent.skills_unknown
    import adapters.codex as codex_mod
    monkeypatch.setattr(codex_mod, "config_servers", lambda: {})
    with pytest.raises(codex_mod.ConfigUnaccounted):
        agent._argv("", None)


# --- the hook holds it to reading, by refusal ------------------------------------------

@pytest.fixture
def as_guide(monkeypatch, tmp_path):
    monkeypatch.setattr(sys, "argv", ["permission_hook.py", "claude", "guide"])

    def no_card(*a, **k):
        raise AssertionError("the Guide put up a card")
    monkeypatch.setattr(permission_hook, "_post_card", no_card, raising=False)
    import cards
    monkeypatch.setattr(cards, "ask", no_card)
    monkeypatch.setattr(permission_hook, "granted", lambda session: True)
    return tmp_path


@pytest.mark.parametrize("tool, args", [
    ("Write", {"file_path": "/tmp/x", "content": "hi"}),
    ("Edit", {"file_path": "/tmp/x", "old_string": "a", "new_string": "b"}),
    ("Bash", {"command": "ls"}),
    ("NotebookEdit", {"notebook_path": "/tmp/x.ipynb", "new_source": ""}),
    ("WebFetch", {"url": "https://example.com"}),
    ("Task", {"prompt": "go"}),
    ("mcp__agentvoice-desktop__list_windows", {}),
    ("mcp__agentvoice-crew__list_agents", {}),
    ("mcp__claude-in-chrome__navigate", {"url": "x"}),
    ("mcp__someone-else__thing", {}),
    ("Skill", {"skill": "design"}),
    ("Skill", {"skill": "agentvoice:my-own-skill"}),
    ("TodoWrite", {"todos": []}),
    ("mcp__agentvoice-tour__write", {}),
])
def test_everything_but_reading_skills_and_pointing_is_refused_without_a_card(as_guide, tool, args):
    """At any level and whatever a chat was granted ("granted" is forced on
    here): refused outright, never asked about."""
    decision, why = permission_hook.decide(tool, args, session="s")
    assert decision == "deny", tool
    assert "guide" in why


@pytest.mark.parametrize("tool, args", [
    ("mcp__agentvoice-tour__show", {"target": "stop:mute"}),
    ("mcp__agentvoice-tour__covered", {"stop": "mute"}),
    ("mcp__agentvoice-tour__guide_search", {"words": "mute microphone"}),
    ("Skill", {"skill": "agentvoice:agentvoice"}),
    ("Skill", {"skill": "agentvoice:omarchy"}),
])
def test_pointing_and_its_two_skills_are_allowed(as_guide, tool, args):
    assert permission_hook.decide(tool, args)[0] == "allow"


@pytest.mark.parametrize("tool", ["Glob", "Grep"])
def test_claude_codes_own_search_tools_are_refused_to_it(as_guide, tool):
    """It is not started with them, and the hook refuses them by name."""
    assert tool not in guide.CLAUDE_TOOLS
    assert permission_hook.decide(tool, {"pattern": "x", "path": str(as_guide)})[0] == "deny"


def test_a_plain_read_is_allowed_and_a_secret_is_refused_not_asked(as_guide, monkeypatch):
    plain = as_guide / "notes.txt"
    plain.write_text("hello")
    monkeypatch.setattr(permission_hook, "granted", lambda session: False)
    assert permission_hook.decide("Read", {"file_path": str(plain)})[0] == "allow"
    secret = as_guide / ".env"
    secret.write_text("KEY=1")
    decision, why = permission_hook.decide("Read", {"file_path": str(secret)})
    assert decision == "deny" and "does not ask" in why


def test_another_agent_is_not_held_to_the_guides_rule(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["permission_hook.py", "claude", "sora"])
    assert permission_hook.guide_refusal("Bash", {}) == permission_hook.GUIDE_DENIED
    # ...but decide() only applies it to the Guide's own id.
    monkeypatch.setattr(permission_hook, "_ask", lambda *a, **k: ("deny", "asked"))
    assert permission_hook.decide("Bash", {"command": "ls"}) == ("deny", "asked")


def test_no_configured_agent_can_wear_the_guides_id(cfg_factory):
    import runtime
    assert runtime.agent_id_for("guide") == "agent-guide"
    cfg = cfg_factory(voiceAgents=[{"name": "guide", "id": "guide", "agent": "claude"},
                                   {"name": "hey nova", "id": "guide", "agent": "claude"}])
    ids = {a["id"] for a in cfg.agents()}
    assert "guide" not in ids and "agent-guide" in ids


# --- the session and the summary -----------------------------------------------------

def test_a_session_ticks_stops_in_route_order_and_refuses_strangers():
    now = [100.0]
    s = guide.Session("claude", "Claude Code", None, clock=lambda: now[0])
    assert s.cover("mute")[0] and s.cover("bar-icon")[0] and s.cover("mute")[0]
    assert s.cover("nope") == (False, "That is not one of the tour's stops.")
    assert s.cover(None)[0] is False
    now[0] = 700.0
    s.end("you said so", "Open mic is back to off, as it was.", chat_saved=True)
    out = s.to_json()
    assert out["covered"] == ["bar-icon", "mute"]
    assert out["active"] is False and out["ended"] == "you said so" and out["minutes"] == 10


def test_the_pointer_publishes_the_session_and_ends_it(tmp_path):
    path = tmp_path / "guide.json"
    p = guide_points.Pointer(path=path)
    assert p.call("covered", {"stop": "mute"}) == (False, "The guide is not running.")
    p.begin(guide.Session("claude", "Claude Code", "main"))
    assert p.call("covered", {"stop": "mute"})[0]
    assert p.show("stop:mute", "Mute")[0]
    assert p.offer("voiceSpeed", 110, "slower")[0]
    data = json.loads(path.read_text())
    assert data["session"]["active"] and data["session"]["covered"] == ["mute"]
    p.dismiss()
    assert json.loads(path.read_text())["offer"] is None
    assert p.offer("voiceSpeed", 110, "again")[0], "a dismissed offer makes room for another"
    p.finish("you ended it", "Open mic is back on for Claude, as it was.", chat_saved=True)
    data = json.loads(path.read_text())
    assert data["light"] is None and data["offer"] is None and data["dropped"] == "ended"
    assert data["session"]["active"] is False and data["session"]["chat_saved"] is True
    assert p.call("covered", {"stop": "voice"})[0] is False


# --- the daemon: starting and ending ------------------------------------------------------

class FakeGuideAgent:
    name = "claude"

    def __init__(self):
        self.cancelled = 0

    def send(self, text, session_id=None):
        return iter(())

    def cancel(self):
        self.cancelled += 1


@pytest.fixture
def started(daemon, monkeypatch, tmp_path):
    import wake_listen
    made = []
    monkeypatch.setattr(guide, "build_adapter", lambda *a, **k: made.append(a) or FakeGuideAgent())
    monkeypatch.setattr(daemon, "main_program", lambda: "claude")
    monkeypatch.setattr(wake_listen.shutil, "which", lambda name: "/usr/bin/" + name)
    sent = []
    monkeypatch.setattr(daemon, "dispatch", lambda p, text, last, *a, **k: sent.append((p, text)) or True)
    monkeypatch.setattr(daemon, "_say_for", lambda p, line, beside=False: True)
    monkeypatch.setattr(daemon, "publish_agent", lambda: None)
    daemon.guide = guide_points.Pointer(path=tmp_path / "guide.json", locked=lambda: daemon.locked)
    daemon.enabled, daemon.locked = True, False
    daemon.voices = voices = []
    daemon.make_speaker = lambda voice: voices.append(voice) or FakeVoice(voice)
    daemon.sent, daemon.made = sent, made
    return daemon


class FakeVoice:
    def __init__(self, voice):
        self.requested = self.name = voice
        self.speed, self.cancelled = 100, 0

    def superseded(self):
        return False

    def cancel(self):
        self.cancelled += 1


def test_the_guide_speaks_in_the_main_agents_voice(started):
    """Found live: every Guide turn read "heard → showed", never "spoke". A
    crew turn talks through its persona's speaker, and the Guide's persona
    was built without one, so nothing it said was heard."""
    d = started
    d.cfg._values.update(speakReplies=True, voice="ryan-high")
    assert d.start_guide() == ""
    p = d.guide_persona()
    assert p.speaker is not None and p.speaker.requested == "ryan-high"
    d._here.persona = p
    try:
        assert d.speaker is p.speaker, "its turns must reach its own speaker"
    finally:
        d._here.persona = None
    voice = p.speaker
    d.end_guide("you ended it")
    assert voice.cancelled == 1 and p.speaker is None


def test_the_guide_stays_quiet_when_replies_are_not_spoken(started):
    d = started
    d.cfg._values["speakReplies"] = False
    assert d.start_guide() == ""
    assert d.guide_persona().speaker is None and d.voices == []


def test_start_builds_the_guide_takes_the_open_mic_and_says_hello(started):
    d = started
    assert d.start_guide() == ""
    p = d.guide_persona()
    assert p is not None and p.id == "guide" and p.label == "Guide"
    assert d.open_mic is p and d.open_mic_idle_s() == guide.IDLE_S
    assert d.sent == [(p, guide.KICKOFF)]
    assert p.folder.is_dir() and oct(p.folder.stat().st_mode & 0o777) == "0o700"
    assert d.made[0][0] == "claude"
    assert d.guide_field()["running"] is True
    assert d.start_guide() == "The guide is already running."


def test_it_ends_itself_once_the_last_stop_is_said_and_heard(started, monkeypatch):
    """"Skip to the end" lands on the last stop; after it the Guide ends
    rather than hold an open microphone for three minutes. Not while its
    reply is still being written or spoken, and not before a short quiet."""
    import wake_listen
    d = started
    d.start_guide()
    p = d.guide_persona()
    d.guide.covered("welcome")
    d.guide_poll()
    assert d.guide_persona() is p                       # not the last stop
    d.guide.covered(guide.route()[-1]["id"])
    class Alive:
        def is_alive(self):
            return True
    p.thread = Alive()
    d.guide_poll()
    assert d.guide_persona() is p                       # its reply still going
    p.thread = None
    d._speaking = True
    d.guide_poll()
    assert d.guide_persona() is p                       # still being spoken
    d._speaking = False
    clock = [1000.0]
    monkeypatch.setattr(wake_listen.time, "time", lambda: clock[0])
    d.guide_poll()
    assert d.guide_persona() is p                       # quiet, but only just
    clock[0] += wake_listen.GUIDE_FINISH_QUIET_S
    d.guide_poll()
    assert d.guide_persona() is None
    assert d.guide.session.ended == "the tour finished"


def test_it_is_not_started_locked_muted_or_on_the_wrong_program(started, monkeypatch):
    d = started
    d.locked = True
    assert d.start_guide() == "The screen is locked."
    d.locked, d.enabled = False, False
    assert "muted" in d.start_guide()
    d.enabled = True
    monkeypatch.setattr(d, "main_program", lambda: "gemini")
    assert "Claude Code or Codex" in d.start_guide()
    assert d.guide_persona() is None and d.made == []


@pytest.mark.parametrize("ending, why", [
    (lambda d: setattr(d, "locked", True), "the screen locked"),
    (lambda d: setattr(d, "enabled", False), "the microphone was muted"),
    (lambda d: d.end_open_mic("goodbye"), "goodbye"),
    (lambda d: d.end_open_mic("nothing said for 3 min"), "nothing said for 3 min"),
])
def test_each_ending_removes_it_deletes_its_folder_and_puts_open_mic_back(started, ending, why):
    d = started
    d.start_guide()
    p = d.guide_persona()
    ending(d)
    d.guide_poll()
    assert d.guide_persona() is None and "guide" not in d.crew
    assert not p.folder.exists() and p.agent.cancelled >= 1
    assert d.open_mic is None
    data = json.loads(d.guide.path.read_text())
    assert data["session"]["ended"] == why and data["session"]["active"] is False
    assert data["session"]["restored"] == "Open mic is back to off, as it was."


def test_the_open_mic_it_took_is_given_back(started):
    d = started
    d.start_open_mic(d._main, say=False)
    d.start_guide()
    assert d.open_mic is d.guide_persona()
    d.apply_guide_command("guide end")
    assert d.open_mic is d._main
    assert "back on" in json.loads(d.guide.path.read_text())["session"]["restored"]


def test_naming_another_agent_does_not_take_the_open_mic_from_it(started):
    from crew import Persona
    d = started
    d.start_guide()
    other = Persona("hey nova", {"id": "nova", "label": "Nova"})
    d.pass_open_mic(other)
    assert d.open_mic is d.guide_persona()


def test_saying_end_the_tour_ends_it(started):
    d = started
    d.start_guide()
    d._send(d.guide_persona(), "End the tour.", {}, {})
    assert d.guide_persona() is None
    assert json.loads(d.guide.path.read_text())["session"]["ended"] == "you said so"


def test_the_commands(started):
    d = started
    assert d.apply_guide_command("guide start") and d.guide_persona() is not None
    assert d.guide.offer("voiceSpeed", 110)[0]
    assert d.apply_guide_command("guide dismiss")
    assert d.guide.offer_up is None
    assert d.apply_guide_command("guide end") and d.guide_persona() is None
    assert d.apply_guide_command("open-mic off") is False


def test_the_poll_leaves_it_alone_while_it_holds_the_open_mic(started):
    d = started
    d.start_guide()
    d.guide_poll()
    assert d.guide_persona() is not None


def test_settings_never_rebuild_or_remove_it(started):
    d = started
    d.start_guide()
    p = d.guide_persona()
    assert d.adapter_stale(p, d.cfg) is False
    assert d.apply_extras(p.agent, p) is False
    assert p.agent.guide_tools is True or not hasattr(p.agent, "builtin_tools")


@pytest.mark.parametrize("text", [
    "end the tour", "Stop the guide.", "okay, end the tour", "end the guide please",
    "Let's stop the tour now", "That's all.", "Okay, that's all for now, thanks",
    "I'm done with the tour", "Can we stop here?", "quit the guide",
    "Thanks, that is enough", "I don't need the tour anymore", "cancel the walkthrough",
])
def test_the_ways_to_end_it_out_loud(text):
    from speech_text import is_guide_end
    assert is_guide_end(text)


@pytest.mark.parametrize("text", [
    "the tour was fun", "how do I end the tour early", "stop", "guide",
    # moving within the tour is the Guide's to hear, not an ending
    "let's just skip to the end", "skip to the end", "go back", "next",
    # said once a second agent's name is typed at stop 11
    "I'm done", "we're done",
    "stop the music", "thanks", "is that all", "that's all I wanted to know about permissions",
])
def test_ordinary_sentences_do_not_end_it(text):
    from speech_text import is_guide_end
    assert not is_guide_end(text)


def test_the_route_reads_aloud_what_the_card_draws_in_boxes():
    """Stop 3's comparison and stop 17's rows are boxes on the card; the
    route once dropped them, so the Guide had nothing to say about Mute
    versus the service or what the three later pages are."""
    import guide
    says = {st["id"]: st["says"] for st in guide.route("Claude", "hey claude")}
    assert "Mute mic: Lets go of the microphone" in says["mute"]
    assert "Service: Turns everything off" in says["mute"]
    assert "Crew map: which agents may help each other, and search saved chats." in says["later"]


def test_the_route_has_no_card_only_words():
    """A key to press on a card, or a legend run together, makes no sense
    spoken: the stop's `spoken` overrides replace them."""
    import guide
    says = {st["id"]: st["says"] for st in guide.route("Claude", "hey claude")}
    assert "Esc ends the tour" not in says["bar-icon"]
    assert "Or press Enter" not in says["bar-icon"]
    assert "Lit means waiting for “hey claude”." in says["bar-icon"]
    assert "End tour" not in says["welcome"]
    assert "go back" in says["welcome"] and "permissions" in says["welcome"]
    assert "Super+Alt" not in says["mute"] and "Ctrl+F" not in says["later"]
    assert "…" not in says["try-it"]


def test_the_instructions_take_requests_by_meaning():
    """Not word for word: skipping to the end, jumping to a stop, going back
    and saying it again are all asked for in the person's own words."""
    import guide
    text = guide.instructions("Claude", "hey claude", "Claude Code")
    for kind in ("Jump ahead:", "skip to the end", "Jump to a stop:", "Back:", "Again:",
                 "Wait:", "not for exact words", "One stop per reply", "no list of what was skipped", "Never call covered for a stop you skipped"):
        assert kind in text


def test_guide_equip_is_reached_only_for_the_guide():
    """The callers of guide.equip, counted, so a new one makes somebody read
    why: build_adapter, and apply_extras behind its guide check."""
    src = (ROOT / "daemon" / "wake_listen.py").read_text()
    assert src.count("guide.equip(") == 1
    at = src.index("guide.equip(")
    assert 'if getattr(p, "guide", False):' in src[at - 300:at]
    assert (ROOT / "daemon" / "guide.py").read_text().count("    equip(agent, program)") == 1


# --- a screen reader hears what the eye sees (W6) ---------------------------------------

def test_the_consent_card_reads_out_all_four_points():
    src = (ROOT / "ui" / "GuideConsent.qml").read_text()
    assert "model: consent.points" in src
    desc = src[src.index("Accessible.description:"):src.index("Keys.onPressed")]
    assert "consent.points.map(" in desc and "p[1]" in desc and "p[2]" in desc


def test_the_summary_reads_out_its_title_and_the_stops_it_skipped():
    src = (ROOT / "ui" / "GuideSummary.qml").read_text()
    assert "Accessible.name: summary.title" in src and "text: summary.title" in src
    desc = src[src.index("Accessible.description:"):src.index("Keys.onPressed")]
    assert "Not reached: " in desc and "!r.covered" in desc and "r.label" in desc


def test_deny_says_the_guide_stepped_back():
    """Tab reaches Deny and never the note beneath the buttons."""
    src = (ROOT / "Settings.qml").read_text()
    deny = src[src.index('              text: "Deny"'):]
    deny = deny[:deny.index("onClicked:")]
    assert 'Accessible.description: root.guideRunning' in deny and "stepped back" in deny


def test_tab_on_the_summarys_link_comes_back_round_to_done():
    """A TextLink takes Tab itself; without the card's handler on it, Tab
    went to Qt's own chain and never reached Done again (preview gkeys)."""
    src = (ROOT / "ui" / "GuideSummary.qml").read_text()
    link = src[src.index('objectName: "guideSummaryTour"'):]
    link = link[:link.index("\n      }\n")]
    assert "Keys.onPressed: function(e) { summary.key(e) }" in link


def test_an_offer_card_is_named_though_it_draws_no_title():
    mark = (ROOT / "ui" / "TourMark.qml").read_text()
    name = mark[mark.index("Accessible.name: !mark.view"):mark.index("Accessible.description: mark.spoken")]
    assert '"Set it for me: " + mark.view.offer.label' in name


def test_a_start_that_cannot_start_says_why(started, monkeypatch):
    """The consent card's Start used to drop start_guide's reason, so a
    Guide that failed to build (FileNotFoundError on an install missing
    ui/TourSteps.js, 2026-12-06) left nothing on screen and nothing said."""
    d = started
    said = []
    monkeypatch.setattr(d, "_say_for", lambda p, line, beside=False: said.append((p, line)) or True)
    monkeypatch.setattr(guide, "build_adapter", lambda *a, **k: None)
    assert d.apply_guide_command("guide start")
    assert d.guide_persona() is None
    assert said and said[0][0] is d._main and "could not be started" in said[0][1]
    said.clear()
    d.locked = True
    d.apply_guide_command("guide start")
    assert said == [(d._main, "The screen is locked.")]
