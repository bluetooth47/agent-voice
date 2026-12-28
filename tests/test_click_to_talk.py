"""Click to talk (ET): the Talk on an agent's chip, from the daemon's side.

A Talk gives one agent the floor and the person's next words, as if its
wake phrase had been heard, for an agent whose listening is off as much as
any. It is a new way to open the microphone and to move the floor, so what
has to hold, each tested here:

- it goes through the run loop's wake branch (`_woken()`, handed the clicked agent), not
  beside it: the agent clicked gets the next utterance, and with open mic
  on the floor moves to it, listened for or not;
- it does nothing while the screen is locked, the microphone is muted or
  lent, and says why; a Talk taken before a lock or a mute lands is dropped,
  never kept for the way back; it never unmutes;
- it is the person's: taken by the daemon only from the popup's own
  process, the way a card's allow is (cards.Desk.talk over the real socket,
  real processes), refused and audited from anywhere else, and an agent
  that runs `agentvoice talk-to` is asked first (the crew guard);
- a turn started this way is a spoken turn for the warm persona (the
  person's caller word), not a typed one: G1 item 14's typing rule does not
  touch it;
- one way in on each side, with the callers counted.

The popup's half (its guard, its note, the chip) is tests/test_popup_talk.py.
Nothing here needs numpy or a microphone.
"""
from __future__ import annotations

import ast
import json
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

import cardhelp
import cards
import permission_hook as hook

ROOT = Path(__file__).resolve().parent.parent
CLI = ROOT / "bin" / "agentvoice"
EXE = os.path.basename(os.readlink("/proc/self/exe"))


# --- the real frame loop ------------------------------------------------------------

@pytest.fixture
def crew(daemon, monkeypatch):
    """Theo (the main agent), Sora (listened for) and Hazel, whose listening
    is off (G1 item 24): she is built, and no phrase wakes her. Every
    dispatch is recorded rather than run."""
    from crew import Persona
    d = daemon
    d._main.name, d._main.label = "theo", "Theo"
    d.agent.posture = lambda level: f"{level} here"
    for name, listen in (("sora", True), ("hazel", False)):
        q = d.crew[name] = Persona(name, {"name": name, "id": name, "label": name.title(),
                                          "listen": listen})
        q.agent = d.agent
    d.sent = []

    def dispatch(p, text, last, clock=None, typed=False, command=None):
        d.sent.append((p.label, text, typed, p))
        d._last_target = p
        return True
    monkeypatch.setattr(d, "dispatch", dispatch)
    d.asked = []
    return d


def _pipe(*said):
    import frame_loop

    class Pipe(frame_loop.Pipe):
        def new_utterance(self, names=()):
            self.said = texts.pop(0) if len(texts) > 1 else texts[0]
            return super().new_utterance(names)
    texts = list(said or ("what time is it",))
    pipe = Pipe()
    pipe.names = ("theo", "sora")          # Hazel is in no grammar
    pipe.conversation = False
    pipe.heard_phrase = ""
    return pipe


def _utterance(n_loud=4, n_quiet=6):
    import frame_loop
    return [frame_loop.LOUD] * n_loud + [frame_loop.QUIET] * n_quiet


def _talk(d, agent_id):
    """What the desk does once the popup check has passed."""
    def act():
        d.asked.append(d.request_talk(agent_id))
    return act


def _sent(d):
    return [(label, text) for label, text, _typed, _p in d.sent]


def test_talk_on_an_agent_not_listened_for_makes_the_next_utterance_its_turn(crew, monkeypatch):
    """The acceptance case. Hazel's phrase is in no grammar; Talk on her
    chip, then one sentence with no name in it: it is Hazel's turn. A
    second sentence, with no wake and no Talk, goes nowhere: one turn."""
    import frame_loop
    d = crew
    items = [frame_loop.QUIET] * 2 + [_talk(d, "hazel")] + [frame_loop.QUIET]
    items += _utterance() + [frame_loop.QUIET] * 2 + _utterance() + [frame_loop.stop()]
    payloads, _ = frame_loop.drive(d, monkeypatch, items, pipe=_pipe("check the build", "and tomorrow"))
    assert d.asked == [(True, "", "Listening.")]
    assert _sent(d) == [("Hazel", "check the build")], d.sent
    assert d.sent[0][2] is False, "a Talk is a spoken turn, never a typed one"
    assert d.sent[0][3] is d.crew["hazel"], "the warm persona: the person's caller word"
    capture = [p for _t, p in payloads if p.get("state") == "capture"]
    assert capture and capture[0].get("who") == "hazel", capture[:1]


def test_talk_with_open_mic_on_moves_the_floor_to_it(crew, monkeypatch):
    """Talk is a wake for its agent: with open mic on Theo, it moves the
    floor to Hazel, and the next unnamed sentence after her turn is hers
    too. The mutation is not handing `_woken()` the clicked persona."""
    import frame_loop
    d = crew
    items = [lambda: d.start_open_mic(d._main, say=False)]
    items += [frame_loop.QUIET] * 2 + [_talk(d, "hazel")] + [frame_loop.QUIET]
    items += _utterance() + [frame_loop.QUIET] * 2 + _utterance() + [frame_loop.stop()]
    # (one transcript for every window: the open mic's own window, closed
    # for the Talk, takes a scripted one too)
    frame_loop.drive(d, monkeypatch, items, pipe=_pipe("check the build"))
    assert [label for label, _t in _sent(d)] == ["Hazel", "Hazel"], d.sent
    assert d.open_mic is d.crew["hazel"]


def test_talk_closes_an_empty_window_and_takes_its_place(crew, monkeypatch):
    """Open mic on Theo opens a window every frame; a Talk for Sora is not
    left waiting behind it: the empty window is closed and Sora's opens."""
    import frame_loop
    d = crew
    items = [lambda: d.start_open_mic(d._main, say=False)] + [frame_loop.QUIET] * 3
    items += [_talk(d, "sora"), frame_loop.QUIET] + _utterance() + [frame_loop.stop()]
    frame_loop.drive(d, monkeypatch, items, pipe=_pipe("check the build"))
    assert _sent(d) == [("Sora", "check the build")], d.sent


def test_talk_to_an_application_agent_is_speech_even_while_typing_to_it_is_refused(crew, monkeypatch):
    """G1 item 14 (ii) refuses typed lines to an application agent while a
    hook-less backend is configured; speaking to one still works, and a
    Talk is speaking."""
    import frame_loop
    d = crew
    d.crew["hazel"].spec = {**d.crew["hazel"].spec, "kind": "app", "fingerprint": "f" * 64}
    monkeypatch.setattr(d, "_apps_on_disk", lambda: [dict(d.crew["hazel"].spec)])
    monkeypatch.setattr(d.collab, "_quarantine", lambda: set())
    monkeypatch.setattr(d, "_typing_refused", lambda p: True)
    items = [frame_loop.QUIET, _talk(d, "hazel"), frame_loop.QUIET] + _utterance()
    items += [frame_loop.stop()]
    frame_loop.drive(d, monkeypatch, items, pipe=_pipe("find the rubric"))
    assert _sent(d) == [("Hazel", "find the rubric")], d.sent


def test_talk_to_the_main_agent_with_no_crew(daemon, monkeypatch):
    """With one agent there is no crew: Talk on its chip is its wake."""
    import frame_loop
    d = daemon
    turns = []
    monkeypatch.setattr(d, "answer", lambda text, last, **k: turns.append(text))
    asked = []
    items = [frame_loop.QUIET, lambda: asked.append(d.request_talk("main")), frame_loop.QUIET]
    items += _utterance() + [frame_loop.stop()]
    frame_loop.drive(d, monkeypatch, items, pipe=_pipe("what time is it"))
    assert asked == [(True, "", "Listening.")]
    assert turns == ["what time is it"], turns


@pytest.mark.parametrize("flag,value,code", [
    ("locked", True, "locked"),
    ("enabled", False, "muted"),
    ("yielded", True, "lent"),
])
def test_locked_muted_or_lent_refuses_says_why_and_opens_nothing(crew, monkeypatch, flag, value,
                                                                  code):
    """Refused at once with its reason (the popup shows it), and no capture
    opens: the utterance after it reaches nobody. A mute is never undone by
    it. Mutations: drop the `self.locked`, `not self.enabled` or
    `self.yielded` line from talk_refusal and the matching case goes red."""
    import frame_loop
    d = crew
    items = [frame_loop.QUIET, lambda: setattr(d, flag, value), _talk(d, "hazel"),
             lambda: setattr(d, flag, not value), frame_loop.QUIET] + _utterance()
    items += [frame_loop.stop()]
    payloads, _ = frame_loop.drive(d, monkeypatch, items, pipe=_pipe("check the build"))
    assert len(d.asked) == 1 and d.asked[0][0] is False and d.asked[0][1] == code, d.asked
    assert d.asked[0][2], "it says why"
    assert d.sent == []
    assert not [p for _t, p in payloads if p.get("state") == "capture"]


def test_a_mute_refuses_and_never_unmutes(crew):
    d = crew
    d.enabled = False
    assert d.request_talk("sora")[:2] == (False, "muted")
    assert d.enabled is False and d._talk_to is None


@pytest.mark.parametrize("flag,value", [("locked", True), ("enabled", False), ("yielded", True)])
def test_a_talk_taken_before_a_lock_or_mute_lands_is_dropped_not_kept(crew, monkeypatch, flag, value):
    """Taken while open, then the screen locks (or the mic is muted) before
    the run loop gets to it: the listening gate drops it, so unlocking does
    not open a capture somebody asked for before the lock."""
    import frame_loop
    d = crew

    def taken_then_closed():
        d.asked.append(d.request_talk("hazel"))
        setattr(d, flag, value)
    items = [frame_loop.QUIET, taken_then_closed, frame_loop.QUIET, frame_loop.QUIET,
             lambda: setattr(d, flag, not value), frame_loop.QUIET] + _utterance()
    items += [frame_loop.stop()]
    frame_loop.drive(d, monkeypatch, items, pipe=_pipe("check the build"))
    assert d.asked == [(True, "", "Listening.")]
    assert d.sent == [] and d._talk_to is None


def test_take_talk_judges_it_again(crew):
    """Between the request and the loop: a mute lands, or the agent goes."""
    d = crew
    assert d.request_talk("hazel")[0] is True
    d.enabled = False
    assert d.take_talk() is None and d._talk_to is None
    d.enabled = True
    assert d.request_talk("hazel")[0] is True
    del d.crew["hazel"]
    assert d.take_talk() is None


def test_an_agent_that_is_not_here_is_refused(crew):
    d = crew
    for who in ("nobody", "Theo", "", None, "../x", "a" * 49, 7):
        ok, code, _why = d.request_talk(who)
        assert ok is False and code == "gone", who
    assert d._talk_to is None


def test_the_guide_is_never_talked_to(crew):
    from crew import Persona
    d = crew
    g = d.crew["guide"] = Persona("guide", {"name": "", "id": "guide", "label": "Guide"})
    g.guide = True
    assert d.request_talk("guide")[:2] == (False, "gone")


def test_a_talk_that_waited_too_long_is_dropped_and_says_so(crew):
    import wake_listen
    d = crew
    d._talk_to = ("hazel", time.time() - wake_listen.TALK_WAIT_S - 1, d._talk_epoch)
    assert d.take_talk() is None
    assert "Hazel" in d._wake_note[0] and "click it again" in d._wake_note[0]


def test_the_last_click_wins(crew):
    d = crew
    d.request_talk("sora")
    d.request_talk("hazel")
    assert d.take_talk() is d.crew["hazel"]
    assert d.take_talk() is None


# --- the desk: only the popup, only unlocked ------------------------------------------

def _desk(**kw):
    return cards.Desk(summon=lambda cid: None, **kw)


class TestDeskTalk:
    def test_a_checked_talk_reaches_the_handler(self):
        desk = _desk()
        seen = []
        desk.on_talk = lambda a: seen.append(a) or (True, "", "Listening.")
        assert desk.talk("hazel", True) == (True, "", "Listening.")
        assert seen == ["hazel"]

    def test_one_that_is_not_from_the_popup_never_reaches_it(self):
        desk = _desk()
        desk.on_talk = lambda a: pytest.fail("reached the daemon")
        ok, code, text = desk.talk("hazel", False, "it was not started by the Omarchy shell")
        assert (ok, code) == (False, "not-panel") and "Omarchy shell" in text

    @pytest.mark.parametrize("locked,fresh", [(True, False), (False, True), (False, None),
                                              (False, "raise")])
    def test_locked_by_the_flag_or_asked_afresh_never_reaches_it(self, locked, fresh):
        def now():
            if fresh == "raise":
                raise OSError("no compositor")
            return fresh
        desk = _desk(is_locked=lambda: locked, locked_now=now)
        desk.on_talk = lambda a: pytest.fail("reached the daemon")
        assert desk.talk("hazel", True)[:2] == (False, "locked")

    def test_no_handler_or_one_that_raises_is_a_refusal(self):
        desk = _desk()
        assert desk.talk("hazel", True)[:2] == (False, "off")

        def boom(a):
            raise RuntimeError("x")
        desk.on_talk = boom
        assert desk.talk("hazel", True)[:2] == (False, "failed")


# --- who may send it: real processes over the real socket ------------------------------

FAKE_SHELL = r'''
import json, subprocess, sys
steps = json.loads(sys.argv[3])
if steps.get("stdin_file"):
    with open(steps["stdin_file"], "w") as f:
        f.write("talk\n")
    with open(steps["stdin_file"]) as f:
        r = subprocess.run([steps["agentvoice"], "talk-to", steps["to"]], stdin=f,
                           capture_output=True, text=True, timeout=20)
    print(json.dumps({"rc": r.returncode, "out": r.stdout, "err": r.stderr}))
    sys.exit(0)
# As Quickshell does: a line written at start, the pipe held until it is done.
p = subprocess.Popen([steps["agentvoice"], "talk-to", steps["to"]], stdin=subprocess.PIPE,
                     stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
p.stdin.write("talk\n")
p.stdin.flush()
o, e = p.stdout.read(), p.stderr.read()
p.wait(timeout=20)
p.stdin.close()
print(json.dumps({"rc": p.returncode, "out": o, "err": e}))
'''


@pytest.fixture
def decoy():
    p = subprocess.Popen(["sleep", "60"])
    yield p.pid
    p.kill()
    p.wait()


def _verifier(tmp_path, daemon_pid):
    shell_dir = tmp_path / "omarchy-shell"
    shell_dir.mkdir(exist_ok=True)
    return cards.Verifier(daemon_pid=daemon_pid, shell_dir=shell_dir, shell_exes=(EXE,))


def _shell(tmp_path, **steps) -> dict:
    script = tmp_path / "fake_shell.py"
    script.write_text(FAKE_SHELL)
    env = {**os.environ, "XDG_RUNTIME_DIR": str(tmp_path), "AGENTVOICE_PYTHON": sys.executable}
    steps = {"agentvoice": str(CLI), **steps}
    r = subprocess.run([sys.executable, str(script), "-p", str(tmp_path / "omarchy-shell"),
                        json.dumps(steps)], env=env, capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def _handler(seen):
    def on_talk(agent_id):
        seen.append(agent_id)
        return True, "", "Listening."
    return on_talk


def _last_talk_line() -> dict:
    import audit
    lines = [ln for ln in audit.read(50) if ln.get("kind") == "talk"]
    return lines[-1] if lines else {}


class TestWhoMayTalk:
    def test_the_popup_is_taken(self, tmp_path, decoy):
        seen = []
        with cardhelp.live_desk(tmp_path, _verifier(tmp_path, decoy)) as desk:
            desk.on_talk = _handler(seen)
            got = _shell(tmp_path, to="hazel")
        assert got["rc"] == 0, got["err"]
        assert json.loads(got["out"]) == {"ok": True, "code": "", "text": "Listening."}
        assert seen == ["hazel"]
        line = _last_talk_line()
        assert (line.get("from"), line.get("to"), line.get("reason")) == ("you", "hazel", None)

    def test_any_other_process_is_refused_audited_and_moves_nothing(self, tmp_path, decoy):
        """This test, a plain process, running the real CLI: what an agent's
        shell would be. Refused, the daemon's handler never called, and the
        audit log says a Talk was refused as not from the popup."""
        seen = []
        with cardhelp.live_desk(tmp_path, _verifier(tmp_path, decoy)) as desk:
            desk.on_talk = _handler(seen)
            r = cardhelp.cli(tmp_path, "talk-to", "hazel", stdin="talk\n")
        assert r.returncode == 1
        out = json.loads(r.stdout)
        assert out["ok"] is False and out["code"] == "not-panel", out
        assert seen == []
        line = _last_talk_line()
        assert (line.get("from"), line.get("to"), line.get("reason")) == ("?", "hazel", "not-panel")

    def test_a_shell_an_agent_started_is_refused(self, tmp_path):
        """The fake shell is this test's child and this test stands as the
        daemon: a shell started from inside an agent."""
        seen = []
        with cardhelp.live_desk(tmp_path, _verifier(tmp_path, os.getpid())) as desk:
            desk.on_talk = _handler(seen)
            got = _shell(tmp_path, to="hazel")
        assert got["rc"] == 1 and "inside an agent" in got["err"], got
        assert seen == []

    def test_stdin_from_a_file_is_refused(self, tmp_path, decoy):
        seen = []
        with cardhelp.live_desk(tmp_path, _verifier(tmp_path, decoy)) as desk:
            desk.on_talk = _handler(seen)
            got = _shell(tmp_path, to="hazel", stdin_file=str(tmp_path / "line"))
        assert got["rc"] == 1 and "pipe" in got["err"], got
        assert seen == []

    def test_from_the_popup_while_locked_is_refused(self, tmp_path, decoy):
        seen = []
        with cardhelp.live_desk(tmp_path, _verifier(tmp_path, decoy),
                                is_locked=lambda: True) as desk:
            desk.on_talk = _handler(seen)
            got = _shell(tmp_path, to="hazel")
        assert got["rc"] == 1 and json.loads(got["out"])["code"] == "locked"
        assert seen == []


# --- the CLI ---------------------------------------------------------------------------

@pytest.mark.parametrize("argv", [[], ["Hazel"], ["../x"], ["a" * 49], ["hazel", "extra"],
                                  ["-x"]])
def test_the_cli_takes_exactly_one_id(tmp_path, argv):
    r = cardhelp.cli(tmp_path, "talk-to", *argv)
    assert r.returncode == 2 and "usage" in r.stderr


def test_with_no_daemon_it_says_the_service_is_off(tmp_path):
    r = cardhelp.cli(tmp_path, "talk-to", "main", stdin="talk\n")
    assert r.returncode == 1
    out = json.loads(r.stdout)
    assert out["ok"] is False and out["code"] == "off", out


def test_the_cli_hands_only_the_id_to_cards_py_and_writes_no_command_file():
    """Not the command file any process can write: the card socket, where
    the daemon checks the caller."""
    text = CLI.read_text()
    branch = text[text.index("\n  talk-to)"):]
    branch = branch[:branch.index("\n    ;;")]
    assert 'exec "$PY" -I -B "$REPO/daemon/cards.py" talk "$2"' in branch
    assert "send_command" not in branch and "RUNDIR" not in branch


# --- an agent running it is asked first (the crew guard) --------------------------------

@pytest.mark.parametrize("cmd", [
    "agentvoice talk-to file-agent",
    "agentvoice  'talk-to' sora",
    "python3 -I -B {repo}/daemon/cards.py talk sora",
    "printf 'talk\\n' | agentvoice talk-to main",
])
def test_an_agent_running_it_is_asked_at_trusted_with_no_chat_grant(cmd, monkeypatch):
    cmd = cmd.replace("{repo}", str(ROOT))
    monkeypatch.setattr(hook, "_settings", lambda: ("trusted", None))
    monkeypatch.setattr(hook, "granted", lambda s: True)
    asked = []
    monkeypatch.setattr(hook, "_ask", lambda *a, **k: asked.append((a, k)) or ("deny", "asked"))
    assert hook.decide("Bash", {"command": cmd}, "x")[0] == "deny"
    assert asked and asked[0][1].get("session") == ""
    assert "Crew map" in asked[0][1]["note"]


def test_push_to_talk_is_not_taken_for_it(monkeypatch):
    """`agentvoice talk` (the push-to-talk key) is not a Talk to an agent."""
    monkeypatch.setattr(hook, "_settings", lambda: ("trusted", None))
    monkeypatch.setattr(hook, "_ask", lambda *a, **k: pytest.fail("asked"))
    assert hook.decide("Bash", {"command": "agentvoice talk-end"})[0] == "allow"


# --- one way in, counted ------------------------------------------------------------------

def _calls_in(path: Path, names: set[str]) -> list[tuple[str, str]]:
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


def test_every_way_in_passes_the_one_guard():
    """CLAUDE.md, "one guard, not one each", on the daemon's side. The desk
    hands a checked Talk to request_talk and nothing else; it and the run
    loop's take_talk are the only callers of talk_refusal; the run loop is
    the only taker, and the wake branch its only use: the one _woken() call
    a heard wake makes, with the clicked agent handed over in `_clicked`.
    Each count is exact: a second way in makes someone re-read this."""
    src = ROOT / "daemon" / "wake_listen.py"
    # Round 2: the guard's two halves. talk_refusal (both) is asked on
    # arrival; take_talk asks the agent's half outside the lock and the
    # microphone's under it, last; request_talk asks the microphone's again
    # under the lock, where it queues; drop_talk only for a reason's words.
    assert _calls_in(src, {"talk_refusal"}) == [("request_talk", "talk_refusal")]
    assert _calls_in(src, {"_talk_agent_refusal"}) == [("take_talk", "_talk_agent_refusal"),
                                                      ("talk_refusal", "_talk_agent_refusal")]
    assert _calls_in(src, {"_talk_mic_refusal"}) == [("drop_talk", "_talk_mic_refusal"),
                                                    ("request_talk", "_talk_mic_refusal"),
                                                    ("take_talk", "_talk_mic_refusal"),
                                                    ("talk_refusal", "_talk_mic_refusal")]
    assert _calls_in(src, {"take_talk"}) == [("run", "take_talk")]
    assert _calls_in(src, {"_woken"}) == [("run", "_woken")]
    text = src.read_text()
    assert text.count("daemon.cards.on_talk = daemon.request_talk") == 1
    assert ("self._clicked = clicked     # ET: None for a heard wake\n"
            "                        capture_for = self._woken() if crew else None") in text
    assert _calls_in(src, {"take_talk"}) == [("run", "take_talk")]
    woken = text[text.index("    def _woken(self)"):]
    assert 'clicked, self._clicked = getattr(self, "_clicked", None), None' in woken[:1500]
    # Nothing but request_talk puts a Talk in the slot (and the init).
    writers = re.findall(r"self\._talk_to = \(", text)
    assert len(writers) == 1
    body = text[text.index("    def request_talk("):text.index("    def drop_talk(")]
    assert "self._talk_to = (agent_id, time.time(), epoch)" in body
    assert body.index("epoch = self._talk_epoch") < body.index("self.talk_refusal(agent_id)") \
        < body.index("with self._talk_lock:") < body.index("self._talk_mic_refusal()") \
        < body.index("epoch != self._talk_epoch") < body.index("self._talk_to = (")
    # The desk: the one call into the daemon, after the popup check and the lock.
    desk = (ROOT / "daemon" / "cards.py").read_text()
    talk = desk[desk.index("    def talk("):desk.index("# --- processes")]
    assert talk.index("if not verified") < talk.index("self._locked_fresh()") \
        < talk.index("handler(agent_id)")
    assert desk.count("self.desk.talk(") == 1
    # The same popup check for each way in from the page, and then the lock:
    # permit, talk, app change, app confirm.
    assert desk.count("self.verifier.panel(pid, 0, pidfd)") == 4
    for way, hands_over in (("change", "handler(agent_id, line)"), ("confirm", "handler(line)")):
        body = desk[desk.index(f"    def {way}(self"):]
        body = body[:body.index("\n    def ", 10)]
        assert body.index("if not verified") < body.index("self._locked_fresh()") \
            < body.index(hands_over)
        assert desk.count(f"self.desk.{way}(") == 1


def test_the_listening_gate_drops_a_waiting_talk():
    text = (ROOT / "daemon" / "wake_listen.py").read_text()
    gate = text[text.index("                if not self.listening:\n                    # Master plan M22"):]
    gate = gate[:gate.index("                    continue\n")]
    assert 'self.drop_talk("the microphone closed")' in gate


# --- fix round 1 ------------------------------------------------------------------------

def test_round1_1_a_mute_landing_inside_the_request_never_fires_after_the_unmute(crew):
    """Codex: the request passes its guard, a mute lands and the loop drops
    an empty slot, then the request queues; unmuted before the next frame,
    the click made before the mute fired. Paused right after the guard here.
    Mutation: take talk_refusal out from under _talk_lock in request_talk."""
    d = crew
    real = d.talk_refusal
    paused, go = threading.Event(), threading.Event()
    asker = {}

    def guard(agent_id):
        got = real(agent_id)
        if threading.current_thread() is asker.get("t"):
            paused.set()
            go.wait(5)
        return got
    d.talk_refusal = guard
    t = threading.Thread(target=lambda: asker.setdefault("r", d.request_talk("hazel")))
    asker["t"] = t
    t.start()
    assert paused.wait(5)
    d.enabled = False                                   # the mute lands
    dropper = threading.Thread(target=d.drop_talk, args=("the microphone closed",))
    dropper.start()                                     # the loop's gate
    time.sleep(0.05)
    go.set()
    t.join(5)
    dropper.join(5)
    d.enabled = True                                    # unmuted before the next frame
    assert d.take_talk() is None


@pytest.mark.parametrize("close,open_", [
    ("_on_toggle", "_on_toggle"),
    ("lock", "unlock"),
])
def test_round1_1_a_talk_queued_before_a_mute_or_lock_never_fires_after_it(crew, close, open_):
    """The epoch: a mute or a lock, however briefly, ends every Talk queued
    before it, whether or not the loop saw the microphone closed."""
    d = crew
    d.deafen = lambda *a: None
    assert d.request_talk("hazel")[0] is True
    epoch = d._talk_epoch
    if close == "_on_toggle":
        d._on_toggle()
        d._on_toggle()
    else:
        d.apply_lock_command("lock")
        d.apply_lock_command("unlock")
    assert d.enabled and not d.locked
    assert d._talk_epoch > epoch
    assert d.take_talk() is None


def test_round1_1_a_talk_stamped_with_an_old_epoch_is_refused(crew):
    """take_talk honours only a Talk queued in the current epoch."""
    d = crew
    assert d.request_talk("hazel")[0] is True
    with d._talk_lock:
        d._talk_epoch += 1          # a mute and unmute nobody dropped the slot for
    assert d.take_talk() is None


def test_round1_6_empty_or_none_is_not_the_main_agent(crew):
    d = crew
    for who in ("", None):
        ok, code, _ = d.request_talk(who)
        assert (ok, code) == (False, "gone"), who
    assert d._talk_to is None
    assert d.request_talk("main")[0] is True


def test_round1_3_a_dropped_talk_is_published_and_clears_with_its_cause(crew, monkeypatch):
    """Codex: click, a successful reply, a mute before the next frame, a
    closed frame: no capture, and the state says why the Talk was dropped;
    unmuting clears it."""
    import frame_loop
    d = crew
    d.deafen = lambda *a: None

    def click_then_mute():
        d.asked.append(d.request_talk("hazel"))
        d._on_toggle()
    items = [frame_loop.QUIET, click_then_mute, frame_loop.QUIET, frame_loop.QUIET,
             lambda: d._publish(), lambda: d._on_toggle(), frame_loop.QUIET,
             lambda: d._publish(), frame_loop.stop()]
    payloads, _ = frame_loop.drive(d, monkeypatch, items, pipe=_pipe("check the build"))
    assert d.asked == [(True, "", "Listening.")]
    assert not [p for _t, p in payloads if p.get("state") == "capture"]
    dropped = [p["talk_dropped"] for _t, p in payloads if "talk_dropped" in p]
    assert dropped and dropped[0]["code"] == "muted" and dropped[0]["id"] == "hazel"
    assert "muted" in dropped[0]["text"]
    assert "talk_dropped" not in payloads[-1][1], "unmuted: the reason went"


def test_round1_3_a_new_talk_clears_the_last_drop(crew):
    d = crew
    d.request_talk("hazel")
    d.enabled = False
    d.drop_talk("the microphone closed")
    assert d.talk_dropped_field()["code"] == "muted"
    d.enabled = True
    d.request_talk("sora")
    assert d.talk_dropped_field() == {}


def test_round1_3_a_timed_out_talk_is_published(crew):
    import wake_listen
    d = crew
    d.request_talk("hazel")
    d._talk_to = (d._talk_to[0], time.time() - wake_listen.TALK_WAIT_S - 1, d._talk_to[2])
    assert d.take_talk() is None
    f = d.talk_dropped_field()
    assert f["code"] == "timeout" and "click it again" in f["text"]


def test_round1_5_a_malformed_target_is_audited_without_itself(tmp_path, decoy, monkeypatch):
    import audit
    seen = []
    monkeypatch.setattr(audit, "record", lambda kind, **kw: seen.append((kind, kw)) or True)
    with cardhelp.live_desk(tmp_path, _verifier(tmp_path, decoy)) as desk:
        desk.on_talk = lambda a: pytest.fail("reached the daemon")
        for to in (None, "../Evil\x1b[31m", 7):
            sent, reply = cards._request({"op": "talk", "to": to},
                                         root=tmp_path / "agentvoice" / "cards")
            assert sent and reply["code"] == "bad-id", reply
    talks = [kw for kind, kw in seen if kind == "talk"]
    assert len(talks) == 3
    for kw in talks:
        assert kw["reason"] == "bad-id" and kw["to"] == "?" and kw["frm"] == "?"
    assert "bad-id" in audit.REASONS


# --- fix round 2 ------------------------------------------------------------------------

@pytest.mark.parametrize("nth", [1, 2, 3, 4])
def test_round2_1_a_mute_during_take_talks_lookups_is_never_overtaken(crew, nth):
    """Codex: a mute (the signal handler, on the loop's own thread) landing
    during the persona lookup right after the epoch comparison re-entered
    the lock, advanced the epoch, found the slot empty -- and the
    interrupted take_talk returned Hazel. Here the mute lands on the nth
    lookup take_talk makes, wherever that is: if it landed, None."""
    d = crew
    d.deafen = lambda *a: None
    assert d.request_talk("hazel")[0] is True
    real = d._persona_by_id
    calls = {"n": 0, "muted": False}

    def lookup(key):
        calls["n"] += 1
        if calls["n"] == nth:
            d._on_toggle()                      # the mute's signal handler
            calls["muted"] = True
        return real(key)
    d._persona_by_id = lookup
    got = d.take_talk()
    if calls["muted"]:
        assert got is None and not d.enabled
    else:
        assert got is d.crew["hazel"]


def test_round2_1_a_talk_replaced_during_the_take_is_not_the_one_taken(crew):
    """The slot must still hold this Talk when it is taken: a newer click
    that landed meanwhile is the one the person means."""
    d = crew
    assert d.request_talk("hazel")[0] is True
    real = d._persona_by_id
    done = {}

    def lookup(key):
        if not done:
            done["x"] = d.request_talk("sora")
        return real(key)
    d._persona_by_id = lookup
    assert d.take_talk() is None
    d._persona_by_id = real
    assert d.take_talk() is d.crew["sora"]


def test_round2_2_a_click_after_a_timeout_never_crashes_the_run_loop(crew, monkeypatch):
    """Codex: a new click between take_talk letting go of the lock and the
    timeout's note being read cleared _talk_dropped: TypeError in the run
    loop. The click lands at the timeout's own log line here."""
    import builtins
    import wake_listen
    d = crew
    d.request_talk("hazel")
    d._talk_to = (d._talk_to[0], time.time() - wake_listen.TALK_WAIT_S - 1, d._talk_to[2])

    def said(*a, **k):
        if a and "waited too long" in str(a[0]):
            d.request_talk("sora")              # the socket thread, just then
        return builtins.print(*a, **k)
    monkeypatch.setattr(wake_listen, "print", said, raising=False)
    assert d.take_talk() is None
    assert "Hazel" in d._wake_note[0] and "click it again" in d._wake_note[0]


def test_round2_3_a_mute_never_waits_on_a_talks_disk_reads(crew, monkeypatch):
    """Codex: the socket thread held _talk_lock across talk_refusal's disk
    read, so a mute's handler waited in drop_talk. The read is outside the
    lock: drop_talk finishes while it is still going, and the Talk the read
    was for is refused once it ends (the epoch moved, the mic is muted)."""
    d = crew
    d.crew["hazel"].spec = {**d.crew["hazel"].spec, "kind": "app", "fingerprint": "f" * 64}
    monkeypatch.setattr(d.collab, "_quarantine", lambda: set())
    reading, go = threading.Event(), threading.Event()

    def slow_disk():
        reading.set()
        go.wait(5)
        return [dict(d.crew["hazel"].spec)]
    monkeypatch.setattr(d, "_apps_on_disk", slow_disk)
    out = {}
    asker = threading.Thread(target=lambda: out.setdefault("r", d.request_talk("hazel")))
    asker.start()
    assert reading.wait(5)
    d.enabled = False
    dropper = threading.Thread(target=d.drop_talk, args=("the microphone was muted",))
    dropper.start()
    dropper.join(1.0)
    finished_first = not dropper.is_alive()
    go.set()
    asker.join(5)
    dropper.join(5)
    assert finished_first, "the mute waited on the Talk's disk read"
    assert out["r"][0] is False and out["r"][1] in ("muted", "closed"), out
    assert d._talk_to is None


def test_round2_3_a_mute_closes_the_microphone_before_it_touches_a_talk(crew):
    d = crew
    order = []
    d.deafen = lambda *a: order.append("deafen")
    real = d.drop_talk
    d.drop_talk = lambda why: (order.append("drop"), real(why))
    d._on_toggle()
    assert order == ["deafen", "drop"]


def test_round2_4_a_published_drop_carries_no_bidi_or_format_characters(crew):
    """Codex: a label with U+202E was published raw in talk_dropped.text.
    The same set the popup strips (EP's list), and short."""
    import wake_listen
    d = crew
    d.crew["hazel"].label = "Ha‮zel​⁦­؜\x1b[31m" + "x" * 500
    d.request_talk("hazel")
    d._talk_to = (d._talk_to[0], time.time() - wake_listen.TALK_WAIT_S - 1, d._talk_to[2])
    assert d.take_talk() is None
    text = d.talk_dropped_field()["text"]
    assert not re.search("[\u0000-\u001f\u007f-\u009f­͏؜ᅟᅠ᠎"
                         "​-‏ -‮⁠-⁯ㅤ﻿ﾠ]", text), text
    assert len(text) <= 200 and text.startswith("Talk to Ha zel")
    assert not re.search("[‪-‮⁦-⁩]", d._wake_note[0])


@pytest.mark.parametrize("flag,value", [("locked", True), ("enabled", False), ("yielded", True)])
def test_round2_1_a_flag_that_flips_before_its_drop_still_stops_the_take(crew, flag, value):
    """The lock poll sets `locked` a statement before it calls drop_talk;
    a take in between sees no new epoch. The microphone is judged again
    under the lock, last: nothing is taken."""
    d = crew
    assert d.request_talk("hazel")[0] is True
    real = d._persona_by_id

    def lookup(key):
        setattr(d, flag, value)
        return real(key)
    d._persona_by_id = lookup
    assert d.take_talk() is None
