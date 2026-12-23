"""Card controls (multi-agent plan M5): stop one agent, open its chat, open
the request it is waiting on.

Three layers, as the plan asks:

- the real `bin/agentvoice stop-agent`, with systemd faked to say the
  service is up: what it refuses, and the one line it writes;
- the daemon reading that line the way the run loop does
  (`take_command` -> `apply_stop_agent_command`), and the state file
  afterwards: Sora stops and Theo and Hazel carry on;
- the QML read as source (CLAUDE.md: its behaviour is looked at in the
  preview, its structure is tested here): every way in to "stop this
  agent" reaches one function, every summons for a request carries its id,
  and nothing on the readout or the popup answers a request.

Nothing here needs numpy or a microphone.
"""
from __future__ import annotations

import ast
import json
import os
import re
import subprocess
import threading
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
CLI = ROOT / "bin" / "agentvoice"


def _cli(tmp_path, *args, up=True):
    """bin/agentvoice with systemd saying the service is up (or not); the
    command file lands in tmp_path/agentvoice."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    fake = bin_dir / "systemctl"
    fake.write_text(f"#!/bin/sh\nexit {0 if up else 3}\n")
    fake.chmod(0o755)
    env = {**os.environ, "XDG_RUNTIME_DIR": str(tmp_path),
           "PATH": f"{bin_dir}:{os.environ['PATH']}"}
    return subprocess.run(["bash", str(CLI), *args], capture_output=True,
                          text=True, env=env, timeout=20, cwd=tmp_path)


def _command(tmp_path) -> Path:
    return tmp_path / "agentvoice" / "command"


# --- the CLI ---------------------------------------------------------------------

def test_the_cli_writes_one_line_naming_the_agent(tmp_path):
    out = _cli(tmp_path, "stop-agent", "sora")
    assert out.returncode == 0, out.stderr
    assert _command(tmp_path).read_text() == "stop-agent sora"


@pytest.mark.parametrize("bad", [
    "", "Sora", "../x", "-sora", "sora hazel", "sora\n", "sora;touch pwned",
    "$(touch pwned)", "`touch pwned`", "a" * 49, "so ra", "sörа",
])
def test_the_cli_refuses_a_malformed_id_and_writes_nothing(tmp_path, bad):
    out = _cli(tmp_path, "stop-agent", bad)
    assert out.returncode == 2, (bad, out.stdout, out.stderr)
    assert "usage: agentvoice stop-agent" in out.stderr
    assert not _command(tmp_path).exists()
    assert not (tmp_path / "pwned").exists()


@pytest.mark.parametrize("argv", [(), ("sora", "hazel"), ("sora", "--force"),
                                  ("--background", "sora"), ("sora", "--background", "x"),
                                  ("sora", "--Background"), ("sora", "--background=1")])
def test_the_cli_takes_exactly_one_id(tmp_path, argv):
    out = _cli(tmp_path, "stop-agent", *argv)
    assert out.returncode == 2 and not _command(tmp_path).exists()


def test_the_cli_writes_the_background_stop_as_one_line(tmp_path):
    """`stop-agent ID --background`, from the chip's background Stop once it
    is confirmed: the same one line, with the flag after the id."""
    out = _cli(tmp_path, "stop-agent", "sora", "--background")
    assert out.returncode == 0, out.stderr
    assert _command(tmp_path).read_text() == "stop-agent sora --background"


def test_the_cli_says_when_the_service_is_not_running(tmp_path):
    out = _cli(tmp_path, "stop-agent", "sora", up=False)
    assert out.returncode == 1 and "not running" in out.stderr
    assert not _command(tmp_path).exists()


def test_the_cli_hands_the_id_to_nothing_but_the_command_file():
    """Never text to a shell: the block checks the id whole, then writes it
    with send_command, and runs nothing with it."""
    block = re.search(r"^  stop-agent\)\n(.*?)\n    ;;", CLI.read_text(), re.M | re.S).group(1)
    code = [ln.strip() for ln in block.splitlines() if ln.strip() and not ln.strip().startswith("#")]
    assert any("^[a-z0-9][a-z0-9-]{0,47}$" in ln and "$# -eq 2" in ln for ln in code), code
    # The flag is matched as one literal word, and only the literal is sent.
    assert any("$# -eq 3 && $3 == --background" in ln for ln in code), code
    assert [ln for ln in code if "$2" in ln and "=~" not in ln] == [
        'send_command "stop-agent $2${3:+ --background}"']
    assert not re.search(r"\b(eval|exec|bash -c|sh -c)\b", "\n".join(code))


# --- the daemon, through the real CLI ----------------------------------------------

@pytest.fixture
def crew(daemon, monkeypatch):
    """Theo (the main agent), Sora and Hazel, each with its own agent, all
    three busy on a turn that ends when that agent is stopped."""
    from conftest import FakeAgent
    from crew import Persona
    d = daemon
    d._main.name, d._main.label = "theo", "Theo"
    d.agent.posture = lambda level: f"{level} here"
    d._main.agent = d.agent
    for name in ("sora", "hazel"):
        q = d.crew[name] = Persona(name, {"name": name, "id": name, "label": name.title()})
        q.agent = FakeAgent()
    d.enabled, d.locked, d.yielded = True, False, False
    d.stops_from = []
    monkeypatch.setattr(d.collab, "stop_from", lambda p: d.stops_from.append(p.label))

    def busy(p):
        p.interrupt.clear()
        p.thread = threading.Thread(target=p.interrupt.wait, args=(30,), daemon=True)
        p.thread.start()
        p.state = "thinking"
    d.make_busy = busy
    for p in d.personas():
        busy(p)
    yield d
    for p in d.personas():
        p.interrupt.set()


def _drive(d, monkeypatch, tmp_path, *argv) -> dict:
    """Run the CLI, hand the command file to the daemon as the run loop does,
    let any stopped turn end, and read the state file it leads to."""
    import wake_listen
    out = _cli(tmp_path, *argv)
    assert out.returncode == 0, out.stderr
    monkeypatch.setattr(wake_listen, "RUNTIME_DIR", tmp_path / "agentvoice")
    cmd = d.take_command()
    assert d.apply_stop_agent_command(cmd), cmd
    for p in d.personas():
        if p.interrupt.is_set() and p.thread is not None:
            p.thread.join(5)
    d.publish_agent()
    d._publish()
    return json.loads(d.state.path.read_text())


def _stopped(d) -> set[str]:
    return {p.label for p in d.personas() if p.interrupt.is_set()}


def test_stop_on_soras_card_stops_sora_alone(crew, monkeypatch, tmp_path):
    """The acceptance line: three agents working, Stop on Sora's card (what
    it runs: `agentvoice stop-agent sora`) stops Sora and nobody else."""
    d = crew
    state = _drive(d, monkeypatch, tmp_path, "stop-agent", "sora")
    assert _stopped(d) == {"Sora"}
    assert d.crew["sora"].agent.cancelled == 1
    assert d._main.agent.cancelled == 0 and d.crew["hazel"].agent.cancelled == 0
    assert d.stops_from == ["Sora"]         # and every task she started
    assert state["live"] == {"": "thinking", "sora": "idle", "hazel": "thinking"}, state["live"]


def test_stop_agent_main_is_the_main_agent(crew, monkeypatch, tmp_path):
    d = crew
    _drive(d, monkeypatch, tmp_path, "stop-agent", "main")
    assert _stopped(d) == {"Theo"} and d.stops_from == ["Theo"]


def test_an_idle_agent_still_has_its_tasks_cancelled(crew, monkeypatch, tmp_path):
    """Idle but with work it started queued: the tasks go, as for "Sora,
    stop"; there is no turn to cut."""
    d = crew
    d.crew["hazel"].interrupt.set()
    d.crew["hazel"].thread.join(5)
    d.crew["hazel"].interrupt.clear()
    _drive(d, monkeypatch, tmp_path, "stop-agent", "hazel")
    assert d.stops_from == ["Hazel"] and _stopped(d) == set()


def _from_file(d, monkeypatch, tmp_path, line: str) -> bool:
    """`line` written straight into the command file -- anything running as
    the user can -- and read as the run loop reads it."""
    import wake_listen
    (tmp_path / "agentvoice").mkdir(exist_ok=True)
    (tmp_path / "agentvoice" / "command").write_text(line)
    monkeypatch.setattr(wake_listen, "RUNTIME_DIR", tmp_path / "agentvoice")
    return d.apply_stop_agent_command(d.take_command())


@pytest.mark.parametrize("line", [
    "stop-agent",                   # no id
    "stop-agent ../x",              # anything can write the command file
    "stop-agent Sora",
    "stop-agent  sora",
    "stop-agent sora hazel",
    "stop-agent -sora",
    "stop-agent " + "a" * 49,
])
def test_the_daemon_checks_the_ids_shape_itself(crew, monkeypatch, tmp_path, line, capsys):
    """The CLI's check is not the daemon's: a malformed id written into the
    command file is refused by the daemon's own whole match, before any
    lookup -- "not an agent id", not "no such agent"."""
    d = crew
    assert _from_file(d, monkeypatch, tmp_path, line) is True
    assert _stopped(d) == set() and d.stops_from == []
    out = capsys.readouterr().out
    assert "stop-agent: not an agent id" in out and "no such agent" not in out, out


def test_the_daemon_ignores_an_id_it_does_not_have(crew, monkeypatch, tmp_path, capsys):
    """Well formed, but nobody: never the main agent, never everyone."""
    d = crew
    assert _from_file(d, monkeypatch, tmp_path, "stop-agent juno") is True
    assert _stopped(d) == set() and d.stops_from == []
    assert "stop-agent: no such agent" in capsys.readouterr().out


def test_stop_cuts_an_announcement_and_leaves_its_agent_running(crew, monkeypatch, tmp_path):
    """Master plan M27: Sora saying a background-finished line in crew mode
    is drawn speaking, with Stop, though she has no turn: the line runs on
    an announce thread, not her own, so p.busy is False. Stop on her card
    cuts the line and nothing else -- her adapter is never cancelled, and
    Theo and Hazel carry on."""
    from conftest import FakeSpeaker
    d = crew
    sora = d.crew["sora"]
    sora.interrupt.set()                    # her turn ends: idle, not busy
    sora.thread.join(5)
    sora.interrupt.clear()
    sora.speaker = FakeSpeaker()
    line = threading.Thread(target=sora.interrupt.wait, args=(30,),
                            name="announce-sora", daemon=True)
    d._announcing = sora                    # as deliver_announcements sets it
    sora.state = "speaking"
    line.start()
    assert not sora.busy
    _drive(d, monkeypatch, tmp_path, "stop-agent", "sora")
    line.join(5)
    assert not line.is_alive(), "the line is still being said"
    assert sora.speaker.cancelled == 1
    assert sora.agent.cancelled == 0, "announcing never stops the agent"
    assert _stopped(d) == {"Sora"} and d.stops_from == ["Sora"]
    assert d._main.agent.cancelled == 0 and d.crew["hazel"].agent.cancelled == 0


class _Background:
    """An agent whose process is still running background work it started:
    background_running() says so until cancel() ends the process."""

    def __init__(self, running=True):
        self.running = running
        self.cancelled = 0

    def background_running(self):
        return self.running

    def cancel(self):
        self.cancelled += 1
        self.running = False


def _idle(p):
    p.interrupt.set()
    p.thread.join(5)
    p.interrupt.clear()
    p.state = "idle"


def test_the_state_file_says_which_stop_each_chip_offers(crew, monkeypatch, tmp_path):
    """`stops`: "turn" while an agent has a turn (stop-agent ends it),
    "background" for one whose turn is over and whose process still runs
    background work, and nothing for an idle one."""
    d = crew
    _idle(d.crew["sora"])
    d.crew["sora"].agent = _Background()
    _idle(d.crew["hazel"])
    d.publish_agent()
    d._publish()
    state = json.loads(d.state.path.read_text())
    assert state["stops"] == {"main": "turn", "sora": "background"}, state.get("stops")


def test_queued_work_is_a_turn_stop(crew):
    """Idle, but with work stop-agent would cancel: what it queued counts as
    busy, by the same predicate stop_from() uses."""
    import collab
    d = crew
    _idle(d.crew["hazel"])
    assert "hazel" not in d.stops_field()
    t = collab.Task(id="t1", frm="hazel", to="sora", kind="delegate", state="pending")
    d.collab.board._tasks[t.id] = t
    assert d.stops_field()["hazel"] == "turn"


def test_with_no_stop_the_state_file_reads_as_before(crew):
    d = crew
    for p in d.personas():
        _idle(p)
    d.publish_agent()
    d._publish()
    assert "stops" not in json.loads(d.state.path.read_text())


def test_a_locked_payload_carries_no_stops(crew):
    d = crew
    d.locked = True
    d.publish_agent()
    d._publish()
    assert "stops" not in json.loads(d.state.path.read_text())


def test_stopping_background_work_ends_that_agents_process_alone(crew, monkeypatch, tmp_path):
    """`stop-agent sora --background`: Sora's process is stopped (cancel),
    which ends the work it left running; no turn is cut, no task cancelled,
    and Theo and Hazel carry on."""
    d = crew
    _idle(d.crew["sora"])
    sora = d.crew["sora"].agent = _Background()
    _drive(d, monkeypatch, tmp_path, "stop-agent", "sora", "--background")
    assert sora.cancelled == 1 and not sora.running
    assert d.stops_from == [] and _stopped(d) == set()
    assert d._main.agent.cancelled == 0 and d.crew["hazel"].agent.cancelled == 0


def test_the_background_stop_never_cuts_a_turn(crew, monkeypatch, tmp_path, capsys):
    """Confirmed for background work, but the agent has a turn again by the
    time it lands: said, and nothing is ended -- the turn's Stop is the
    other control."""
    d = crew
    busy = d.crew["sora"].agent = _Background()
    assert d.apply_stop_agent_command("stop-agent sora --background") is True
    assert busy.cancelled == 0 and _stopped(d) == set() and d.stops_from == []
    assert "no background work" in capsys.readouterr().out


@pytest.mark.parametrize("line", [
    "stop-agent ../x --background", "stop-agent Sora --background",
    "stop-agent  sora --background", "stop-agent sora --background --background",
    "stop-agent --background", "stop-agent sora  --background",
])
def test_the_daemon_checks_the_background_lines_id_itself(crew, monkeypatch, tmp_path, line, capsys):
    d = crew
    _idle(d.crew["sora"])
    bg = d.crew["sora"].agent = _Background()
    assert _from_file(d, monkeypatch, tmp_path, line) is True
    assert bg.cancelled == 0 and _stopped(d) == set()
    assert "stop-agent: not an agent id" in capsys.readouterr().out


def test_other_commands_are_not_taken_for_it(crew):
    for line in (None, "", "stop", "stop-agents sora", "open-mic off", "interrupt"):
        assert crew.apply_stop_agent_command(line) is False


def test_saying_sora_stop_reaches_the_same_function(crew, monkeypatch):
    d = crew
    seen = []
    real = d.stop_agent
    monkeypatch.setattr(d, "stop_agent", lambda p: (seen.append(p.label), real(p)))
    d._send(d._main, "Sora, stop", {}, {}, heard_at=None)
    assert seen == ["Sora"] and _stopped(d) == {"Sora"}


# --- one guard, not one each ---------------------------------------------------------

def _calls_in(path: Path, names: set[str]) -> list[tuple[str, str]]:
    """(enclosing function, called name) for each call of one of `names`, one
    entry per call site."""
    tree = ast.parse(path.read_text())
    out = []

    def walk(node, where):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                walk(child, child.name)
                continue
            if isinstance(child, ast.Call):
                f = child.func
                name = f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", "")
                if name in names:
                    out.append((where, name))
            walk(child, where)
    walk(tree, "<module>")
    return sorted(out)


def test_every_way_in_to_stop_this_agent_reaches_one_function():
    """CLAUDE.md, "one guard, not one each". Three ways in: a voice ("Sora,
    stop"), the Stop on her card, the Stop on her chip in the popup. The two controls
    call the widget's one stopAgent(), which runs the one CLI verb; the
    daemon reads it in one function, which calls the same stop_agent() the
    spoken stop does. Each count is exact, so adding or dropping a way in
    makes someone re-read this."""
    src = ROOT / "daemon" / "wake_listen.py"
    assert _calls_in(src, {"stop_agent"}) == [("_send", "stop_agent"),
                                             ("apply_stop_agent_command", "stop_agent"),
                                             # M6: a bare stop said over a reply is
                                             # for the voice that was cut off.
                                             ("run", "stop_agent")]
    # Multi-agent M9 review: and the session poll, which takes the command
    # file between two chunks while the run loop says held words -- the one
    # time the loop cannot read it, and the Stop must cut the line now.
    assert _calls_in(src, {"apply_stop_agent_command"}) == [
        ("poll_session", "apply_stop_agent_command"), ("run", "apply_stop_agent_command")]
    # stop_from is reached for one agent only through stop_agent, besides the
    # bare "stop" in a pass's cancel window (which stops no turn).
    assert _calls_in(src, {"stop_from"}) == [("run", "stop_from"), ("stop_agent", "stop_from")]
    # The background stop has one way in on the daemon's side.
    assert _calls_in(src, {"stop_agent_background"}) == [
        ("apply_stop_agent_command", "stop_agent_background")]

    qml = {p.relative_to(ROOT).as_posix(): p.read_text()
           for p in ROOT.rglob("*.qml") if "bench" not in p.parts}
    runs = {k for k, v in qml.items() if re.search(r'"agentvoice",\s*"stop-agent"', v)}
    assert runs == {"Panel.qml"}, runs
    panel = qml["Panel.qml"]
    body = re.search(r"function stopAgent\(agentId\)\s*\{(.*?)\n  \}", panel, re.S).group(1)
    assert '"stop-agent"' in body
    # The widget's callers: the readout's signal and the chip Stop's one
    # press, pressChipStop(), which only a turn's Stop sends here.
    assert len(re.findall(r"voice\.stopAgent\(", panel)) == 2
    assert "onStopAgent: function(agentId) { voice.stopAgent(agentId) }" in panel
    press = re.search(r"function pressChipStop\(agentKey\)\s*\{(.*?)\n  \}", panel, re.S).group(1)
    assert 'if (kind === "turn") voice.stopAgent(' in press
    assert 'else if (kind === "background") voice.askStopBackground(agentKey)' in press
    # And its callers: the chip Stop's click, its screen reader action, and
    # Enter on it in the cursor (its turn and its background targets).
    assert len(re.findall(r"voice\.pressChipStop\(", panel)) == 4
    assert 'name.indexOf("agent-stop:") === 0) voice.pressChipStop(name.slice(11))' in panel
    assert 'name.indexOf("agent-bgstop:") === 0) voice.pressChipStop(name.slice(13))' in panel
    # The readout passes its card's press up, and a card has one press.
    assert len(re.findall(r"hud\.stopAgent\(", qml["Hud.qml"])) == 1
    assert len(re.findall(r"card\.stopAgent\(", qml["ui/HudCard.qml"])) == 1
    assert len(re.findall(r"card\.pressStop\(\)", qml["ui/HudCard.qml"])) == 1
    cli = CLI.read_text()
    assert len(re.findall(r'send_command "stop-agent', cli)) == 1
    # The background stop runs only from its confirm (tests/test_confirms.py).
    assert len(re.findall(r"voice\.stopAgentBackground\(", panel)) == 1
    assert len(re.findall(r"voice\.askStopBackground\(", panel)) == 1


def test_the_guard_is_in_the_function_not_a_caller():
    """The engine check, the service check and the id's shape sit in
    stopAgent() and stopAgentBackground() themselves, before the command is
    built."""
    panel = (ROOT / "Panel.qml").read_text()
    for fn, built in (("stopAgent", "agentStopper.command"),
                      ("stopAgentBackground", "backgroundStopper.command")):
        body = re.search(r"function " + fn + r"\(agentId\)\s*\{(.*?)\n  \}", panel, re.S).group(1)
        at = body.index(built)
        for guard in ("voice.engineInstalled", "voice.serviceActive", "^[a-z0-9][a-z0-9-]{0,47}$"):
            assert -1 < body.index(guard) < at, (fn, guard)


# --- opening a request: always by its id, and never answering it ------------------------

FILES = ("Hud.qml", "ui/HudCard.qml", "Panel.qml")


def _code(name: str) -> str:
    """The file with its comments blanked, strings kept."""
    from qml_scan import blank
    return blank((ROOT / name).read_text(), strings=False)


def test_nothing_on_the_readout_or_the_popup_answers_a_request():
    """No permit command anywhere in the three files: the new controls open
    the overlay, and Desk.answer is reached from the overlay alone."""
    for name in FILES:
        text = _code(name)
        assert not re.search(r'"permit"|agentvoice permit|\bpermit\b', text), name
        assert "allow-session" not in text and '"allow"' not in text, name


def test_every_summons_for_a_request_carries_its_id():
    """Without an id the desk shows the newest (finding 12): each object
    literal asking for the permission mode names `id`, and that id is a card
    id checked whole."""
    for name in FILES:
        text = _code(name)
        for m in re.finditer(r'"permission"', text):
            line = text[text.rfind("\n", 0, m.start()) + 1:text.find("\n", m.end())]
            assert re.search(r'\{\s*mode:\s*"permission",\s*id:\s*\w+\s*\}', line), (name, line)
    panel = (ROOT / "Panel.qml").read_text()
    body = re.search(r"function reviewRequest\(cardId\)\s*\{(.*?)\n  \}", panel, re.S).group(1)
    assert body.index("^[0-9a-f]{12}$") < body.index("voice.summon(")
    # One summons for a request, and two ways to it: the card's mark and the
    # popup's icon (its click, its screen reader action, Enter on it).
    assert len(re.findall(r'mode:\s*"permission"', panel)) == 1
    assert len(re.findall(r"voice\.reviewRequest\(", panel)) == 4
    card = (ROOT / "ui" / "HudCard.qml").read_text()
    assert "^[0-9a-f]{12}$" in card and "card.reviewRequest(card.approvalId(markItem.modelData))" in card


def test_the_popups_review_opens_the_agents_oldest_card():
    """Read from that agent's own `approval` mark in the newest payload --
    its oldest card (Desk.pending order, M4a) -- never kept in a property.
    The agent is the one the Type field beside the icon names."""
    panel = (ROOT / "Panel.qml").read_text()
    body = re.search(r"function approvalCard\(agentId\)\s*\{(.*?)\n  \}", panel, re.S).group(1)
    assert "voice.hudCards" in body and 'm.kind === "approval"' in body and "m.card" in body
    assert "readonly property string targetCard: voice.approvalCard(voice.typeTarget)" in panel


# --- where talking over a reply is not available ------------------------------------

def test_a_speaking_card_suggests_a_name_only_when_talking_over_works():
    """A speaking card always offers Stop (it is busy); the line that says
    to speak its name is drawn only when `talk_over.available` is true, and
    an absent `talk_over` (a daemon from before M6) reads as not."""
    hud = (ROOT / "Hud.qml").read_text()
    card = (ROOT / "ui" / "HudCard.qml").read_text()
    panel = (ROOT / "Panel.qml").read_text()
    assert '"speaking"' in re.search(r"busyStates: \[([^\]]*)\]", hud).group(1)
    assert "readonly property bool talkOverAvailable: !!talkOver && talkOver.available === true" in hud
    assert "talkOver: hud.talkOverAvailable" in hud
    hint = card[card.index('text: "Say “" + (card.spokenName || card.label)'):]
    vis = card[:card.index('text: "Say “" + (card.spokenName')].rsplit("visible:", 1)[1]
    assert 'card.cardState === "speaking" && card.talkOver' in vis
    # The only place a card says to speak a name.
    assert card.count("“ + card.label") == 0 and card.count("Say “") == 1, hint[:40]
    assert "voice.hudTalkOver = (d.talk_over && typeof d.talk_over === \"object\"" in panel


def test_stop_on_a_card_is_for_its_own_agent_while_it_is_busy():
    hud = (ROOT / "Hud.qml").read_text()
    assert ("stoppable: !row.model.leaving && hud.busyStates.indexOf(row.model.cardState) >= 0"
            in hud)
    assert set(re.findall(r'"(\w+)"', re.search(r"busyStates: \[([^\]]*)\]", hud).group(1))) == {
        "thinking", "working", "speaking", "waiting"}


# --- the popup around the new buttons (review round 1) -----------------------------

def test_with_a_crew_the_big_stop_says_it_stops_everyone():
    """STOP runs `interrupt`, which stops every busy agent; drawn beside
    each chip's own stop it must not read as the same thing. With one agent
    it is plain "Stop".

    ET: "every agent" counts the application agents too (pickableKeys, the
    main agent, the voice agents and the application agents published now).
    They are personas of the crew, so `interrupt` stops their turns as well
    (`_on_interrupt` stops every busy persona), and with the main agent and
    one application agent the button read "Stop the reply" while it stopped
    both."""
    panel = (ROOT / "Panel.qml").read_text()
    at = panel.index('objectName: "popupStop"')
    block = panel[panel.rindex("Button {", 0, at):panel.index("\n          }", at)]
    assert "readonly property bool everyone: voice.pickableKeys.length > 1" in block
    assert 'text: everyone ? "Stop all" : "Stop"' in block
    assert re.search(r'Accessible\.name: .*\n\s*: everyone \? "Stop every agent"', block)
    assert "onClicked: voice.stopTurn()" in block

def test_the_cursor_forgets_a_control_that_went():
    """When the control the cursor was on goes (Stop, as the agent finishes),
    the cursor is on what is there now by name as well, so Stop coming back
    does not take the cursor back to it under a waiting Enter."""
    panel = (ROOT / "Panel.qml").read_text()
    body = panel[panel.index("onTargetsChanged: {"):]
    body = body[:body.index("\n  }")]
    assert "if (at >= 0) {" in body
    rest = body[body.index("} else {"):]
    assert 'cursorName = String(targets[cursor] || "")' in rest


def test_a_transcription_with_no_turn_is_not_an_agent_to_stop():
    panel = (ROOT / "Panel.qml").read_text()
    body = re.search(r"function agentBusy\(agentKey\)\s*\{(.*?)\n  \}", panel, re.S).group(1)
    assert 'st !== "transcribing"' in body


def test_with_one_agent_the_popup_offers_no_turn_stop_on_its_chip():
    """Round 2: with no crew the main turn runs on the run loop, where
    `stop-agent main` is never read and the turn is not p.busy, so a chip's
    turn Stop would do nothing beside the big STOP. chipStop() gives "turn"
    only with a crew (more than one chip: agentKeys is the main agent plus
    each enabled crew member), and the daemon says "turn" only in crew mode;
    its cursor target and its drawn Stop both come from chipStop()."""
    panel = (ROOT / "Panel.qml").read_text()
    body = re.search(r"function chipStop\(agentKey\)\s*\{(.*?)\n  \}", panel, re.S).group(1)
    assert 'if (!voice.serviceActive) return ""' in body
    assert 'if (v === "turn" && voice.agentKeys.length > 1) return "turn"' in body
    assert 'readonly property var agentKeys: [""].concat(voice.crew.map(' in panel
    targets = panel[panel.index("readonly property var targets:"):]
    targets = targets[:targets.index("return out")]
    assert 'var stop = voice.chipStop(key)' in targets
    assert 'if (stop === "turn") out.push("agent-stop:" + key)' in targets
    assert 'else if (stop === "background") out.push("agent-bgstop:" + key)' in targets
    assert "readonly property string stopKind: voice.chipStop(agentKey)" in panel
    assert 'visible: chip.stopKind !== ""' in panel
    # The big STOP stays for one agent: it is the stop there.
    assert 'if (voice.serviceActive && voice.vTurnRunning) out.push("stop")' in targets
    src = (ROOT / "daemon" / "wake_listen.py").read_text()
    field = src[src.index("    def stops_field(self)"):src.index("    def stops_poll(self)")]
    assert "if self.crew_mode and (" in field


def test_cutting_an_announcement_reaches_only_the_agent_named(crew, monkeypatch, tmp_path):
    """Round 2: Sora is saying a background-finished line; Stop on Hazel's
    card stops Hazel. Sora's speaker is not cancelled and her line runs on."""
    from conftest import FakeSpeaker
    d = crew
    sora = d.crew["sora"]
    sora.interrupt.set()
    sora.thread.join(5)
    sora.interrupt.clear()
    sora.speaker = FakeSpeaker()
    line = threading.Thread(target=sora.interrupt.wait, args=(30,),
                            name="announce-sora", daemon=True)
    d._announcing = sora
    sora.state = "speaking"
    line.start()
    try:
        _drive(d, monkeypatch, tmp_path, "stop-agent", "hazel")
        assert _stopped(d) == {"Hazel"}
        assert sora.speaker.cancelled == 0 and not sora.interrupt.is_set()
        assert line.is_alive(), "Sora's line was cut by a stop for Hazel"
    finally:
        sora.interrupt.set()
