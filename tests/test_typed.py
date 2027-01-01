"""Typing to an agent: for no microphone, a wake word that will not fire, or a
room where talking is not an option.

`agentvoice type` takes the text on stdin -- argv is readable by every
account through /proc -- and leaves it in a private folder the run loop
reads between captures. A typed turn is answered with the microphone
switched off, and never with the screen locked.
"""
from __future__ import annotations

import os
import stat
import subprocess
import time
from pathlib import Path

import pytest

from announce import FINISH_PROMPT
from test_agents_page import function_source, needs_node, run_js

ROOT = Path(__file__).resolve().parent.parent
CLI = ROOT / "bin/agentvoice"


def _cli(tmp_path, *args, stdin=""):
    """The CLI, with systemd answering that the service is running."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    fake = bin_dir / "systemctl"
    fake.write_text("#!/bin/sh\nexit 0\n")
    fake.chmod(0o755)
    env = {**os.environ, "XDG_RUNTIME_DIR": str(tmp_path),
           "PATH": f"{bin_dir}:{os.environ['PATH']}"}
    return subprocess.run(["bash", str(CLI), "type", *args], input=stdin,
                          capture_output=True, text=True, env=env, timeout=20)


def _take(daemon, monkeypatch, tmp_path):
    import wake_listen
    monkeypatch.setattr(wake_listen, "RUNTIME_DIR", tmp_path / "agentvoice")
    daemon._typed_polled = 0.0
    return daemon.take_typed()


def test_a_message_goes_from_stdin_to_the_daemon(daemon, monkeypatch, tmp_path):
    out = _cli(tmp_path, "sora", stdin="what is on my calendar\ntomorrow")
    assert out.returncode == 0, out.stderr
    folder = tmp_path / "agentvoice/typed"
    (msg,) = folder.iterdir()
    # Private: it holds what somebody typed to their agent.
    assert stat.S_IMODE(msg.stat().st_mode) == 0o600
    assert _take(daemon, monkeypatch, tmp_path) == ("sora", "what is on my calendar tomorrow", "")
    assert list(folder.iterdir()) == [], "a message read is a message gone"


def test_the_panel_sends_one_line(daemon, monkeypatch, tmp_path):
    out = _cli(tmp_path, "main", "--line", stdin="hello there\nnot this\n")
    assert out.returncode == 0, out.stderr
    assert _take(daemon, monkeypatch, tmp_path) == ("main", "hello there", "")


def test_nothing_and_a_bad_agent_are_refused(tmp_path):
    assert _cli(tmp_path, stdin="   \n").returncode == 2
    assert _cli(tmp_path, "../x", stdin="hi").returncode == 2
    assert not (tmp_path / "agentvoice/typed").exists() or \
        list((tmp_path / "agentvoice/typed").iterdir()) == []


def test_a_file_naming_an_odd_agent_is_skipped(daemon, monkeypatch, tmp_path):
    folder = tmp_path / "agentvoice/typed"
    folder.mkdir(parents=True)
    (folder / "1.msg").write_text("../../etc\nhello")
    (folder / "2.msg").write_text("main\nhello")
    assert _take(daemon, monkeypatch, tmp_path) == ("main", "hello", "")


def test_a_typed_turn_is_answered_with_the_microphone_off(daemon):
    daemon.enabled = False
    assert not daemon.listening
    daemon._here.typed = True
    try:
        assert daemon.listening
        daemon.locked = True
        assert not daemon.listening, "never to a locked screen"
    finally:
        daemon._here.typed = False
        daemon.locked = False


def test_a_typed_message_reaches_the_agent_and_is_answered(daemon):
    from adapters.base import Chunk

    sent = []

    class Agent:
        name = "stub"

        def send(self, text, session_id=None):
            sent.append(text)
            yield Chunk(text="Here you go. ")

        def cancel(self):
            pass

    daemon.agent = Agent()
    daemon.enabled = False                  # the microphone switched off
    daemon.handle_typed("", "what time is it", crew=False)
    assert sent and sent[0].endswith("what time is it")
    assert daemon.speaker.said == ["Here you go."], "the answer was not spoken"


def test_a_typed_message_is_dropped_when_locked(daemon):
    sent = []
    daemon.agent.send = lambda text, session_id=None: sent.append(text) or iter(())
    daemon.locked = True
    try:
        daemon.handle_typed("", "anything", crew=False)
    finally:
        daemon.locked = False
    assert sent == []


def test_no_microphone_runs_on_silence(daemon):
    """No input device used to end the daemon, taking typed messages and
    spoken replies with it."""
    import types

    def broken(**kw):
        raise OSError("no default input device")

    sd = types.SimpleNamespace(RawInputStream=broken)
    frames = []
    with daemon._microphone(sd, None, lambda data, *a: frames.append(data)):
        end = time.time() + 1.0
        while not frames and time.time() < end:
            time.sleep(0.01)
    assert frames and set(frames[0]) == {0}, "no silent frames came"


# --- the readout while muted (phase M2, testresults #10) ---------------------------

class _Talker:
    name = "stub"

    def __init__(self):
        self.sent = []

    def send(self, text, session_id=None):
        from adapters.base import Chunk
        self.sent.append(text)
        yield Chunk(text="Here you go. ")

    def cancel(self):
        pass

    def posture(self, level):
        return level


def _record(daemon, monkeypatch):
    import json
    seen = []
    real = daemon.state._write

    def write(state, extra):
        real(state, extra)
        seen.append(json.loads(json.dumps(daemon.state._last, default=str)))
    monkeypatch.setattr(daemon.state, "_write", write)
    monkeypatch.setattr(daemon, "publish_agent", lambda: None)
    return seen


def test_a_muted_typed_turn_is_shown_with_several_agents(daemon, monkeypatch):
    """Reported live: muted, a typed turn was answered aloud, but the HUD
    never appeared, the last thing heard stayed on the turn before, and the
    agent's chip still read "speaking" afterwards. With several agents the
    microphone's "off" was put on screen over the agent's own state."""
    from conftest import FakeAgent
    from crew import Persona

    sora = Persona("sora", {"id": "sora", "name": "sora", "label": "Sora"})
    sora.agent = FakeAgent()
    daemon.crew = {"sora": sora}
    daemon.agent = _Talker()
    seen = _record(daemon, monkeypatch)
    daemon.enabled = False
    daemon._publish()
    daemon.handle_typed("", "what time is it", crew=True)
    daemon._main.thread.join(timeout=5)
    states = [d["state"] for d in seen]
    assert "thinking" in states and "speaking" in states, states
    speaking = next(d for d in seen if d["state"] == "speaking")
    assert speaking["who"] == "" and speaking["transcript"] == "what time is it"
    assert speaking["reply"] == "Here you go."
    assert speaking.get("muted") is True, "the popup would offer Mute while muted"
    last = seen[-1]
    assert last["state"] == "off" and "muted" not in last
    assert last["live"][""] == "idle", "still shown speaking after it finished"
    assert last["transcript"] == "what time is it", "the last thing heard went stale"


def test_a_muted_typed_turn_with_one_agent_does_not_stay_speaking(daemon, monkeypatch):
    """With one agent the turn ran on the loop's thread and published its
    own states -- and nothing published "off" after it while muted."""
    daemon.agent = _Talker()
    seen = _record(daemon, monkeypatch)
    daemon.enabled = False
    daemon.handle_typed("", "what time is it", crew=False)
    assert seen[-1]["state"] == "off", [d["state"] for d in seen]
    assert seen[-1]["reply"] == "Here you go."
    assert any(d["state"] == "speaking" and d.get("muted") for d in seen)


def test_nothing_of_it_is_shown_over_a_lock(daemon, monkeypatch):
    """A lock still wins over everything, muted or not."""
    from crew import Persona

    sora = Persona("sora", {"id": "sora", "name": "sora", "label": "Sora"})
    daemon.crew = {"sora": sora}
    import threading
    gate = threading.Event()
    sora.thread = threading.Thread(target=gate.wait, args=(5,), daemon=True)
    sora.thread.start()
    try:
        sora.state, sora.last = "speaking", {"transcript": "secret", "reply": "secret"}
        daemon.enabled, daemon.locked = False, True
        state, extra = daemon._compose("off", {})
    finally:
        gate.set()
        daemon.locked = False
    assert state == "locked"
    assert "secret" not in str(extra)


def test_the_composer_names_its_chat(daemon, monkeypatch, tmp_path):
    """--chat (the Chats page): the chat id rides on the first line, after
    the agent id, and only a chat id's shape is accepted."""
    out = _cli(tmp_path, "sora", "--line", "--chat", "0123456789abcdef", stdin="and taller\n")
    assert out.returncode == 0, out.stderr
    assert _take(daemon, monkeypatch, tmp_path) == ("sora", "and taller", "0123456789abcdef")
    for bad in (["--chat", "../x"], ["--chat"], ["--bogus"]):
        assert _cli(tmp_path, "sora", "--line", *bad, stdin="hi\n").returncode == 2, bad
    folder = tmp_path / "agentvoice/typed"
    assert list(folder.iterdir()) == []
    (folder / "1.msg").write_text("main nothex\nhello")
    (folder / "2.msg").write_text("main\nhello")
    assert _take(daemon, monkeypatch, tmp_path) == ("main", "hello", "")


@pytest.mark.parametrize("args, header", [
    (["--literal"], "main literal"),
    (["watcher", "--literal", "--line"], "watcher literal"),
    (["watcher", "--line", "--literal"], "watcher literal"),
    (["watcher", "--id", "0123456789abcdef"], "watcher id=0123456789abcdef"),
    (["watcher", "--id", "0123456789AbCdEf", "--literal", "--chat", "fedcba9876543210"],
     "watcher fedcba9876543210 literal id=0123456789AbCdEf"),
])
def test_the_cli_queues_literal_and_message_id_in_the_header(tmp_path, args, header):
    out = _cli(tmp_path, *args, stdin="Sage build in the terminal\n")
    assert out.returncode == 0, out.stderr
    (msg,) = (tmp_path / "agentvoice/typed").glob("*.msg")
    assert msg.read_text().splitlines() == [header, "Sage build in the terminal"]


@pytest.mark.parametrize("args", [
    ["--id"], ["--id", "../x"], ["--id", "a" * 15], ["--id", "a" * 17],
    ["--id", "0123456789abcdef\nmain"], ["--literal=yes"],
])
def test_the_cli_rejects_invalid_typed_options(tmp_path, args):
    out = _cli(tmp_path, "watcher", *args, stdin="hello\n")
    assert out.returncode == 2 and "usage:" in out.stderr
    assert not (tmp_path / "agentvoice/typed").exists()


@pytest.mark.parametrize("header", [
    "main literal literal", "main literal unknown", "main id=",
    "main id=0123456789abcdef id=0123456789abcdef", "main 0123456789abcdeg literal",
])
def test_a_message_with_a_malformed_header_is_dropped(daemon, monkeypatch, tmp_path, header):
    folder = tmp_path / "agentvoice/typed"
    folder.mkdir(parents=True)
    (folder / "1.msg").write_text(header + "\nfull stop")
    (folder / "2.msg").write_text("main\nhello")
    assert _take(daemon, monkeypatch, tmp_path) == ("main", "hello", "")
    assert list(folder.iterdir()) == []


def _watcher(daemon, monkeypatch):
    from crew import Persona

    watcher = Persona("watcher", {"id": "watcher", "label": "Watcher", "kind": "app"})
    sage = Persona("sage", {"id": "sage", "name": "sage", "label": "Sage", "listen": True})
    watcher.agent, sage.agent = _Talker(), _Talker()
    daemon.crew = {"watcher": watcher, "sage": sage}
    monkeypatch.setattr(daemon, "app_typing_refusal", lambda target="": "")
    return watcher, sage


@pytest.mark.parametrize("crew", [False, True])
@pytest.mark.parametrize("line", ["Sage build in the terminal", "Sage", "stop", "full stop",
                                  "end the tour", "stop listening", "new chat",
                                  pytest.param(FINISH_PROMPT, id="finish-prompt")])
def test_literal_words_reach_only_the_named_agent(daemon, monkeypatch, tmp_path, crew, line):
    watcher, sage = _watcher(daemon, monkeypatch)
    monkeypatch.setattr(daemon, "guide_persona", lambda: sage)
    monkeypatch.setattr(daemon, "end_guide", lambda why: pytest.fail(why))
    out = _cli(tmp_path, "watcher", "--literal", "--line", stdin=line + "\n")
    assert out.returncode == 0, out.stderr
    agent_id, text, chat_id = _take(daemon, monkeypatch, tmp_path)
    daemon.handle_typed(agent_id, text, crew, chat_id)
    if crew:
        assert watcher.thread is not None
        watcher.thread.join(timeout=5)
    assert watcher.agent.sent == [line]
    assert sage.agent.sent == []
    assert watcher.unasked == 0


def test_a_literal_chat_command_stays_literal_in_the_queue(daemon, monkeypatch, tmp_path):
    watcher, _ = _watcher(daemon, monkeypatch)
    monkeypatch.setattr(daemon, "_waits_behind", lambda p: True)
    out = _cli(tmp_path, "watcher", "--literal", stdin="new chat")
    assert out.returncode == 0, out.stderr
    agent_id, text, chat_id = _take(daemon, monkeypatch, tmp_path)
    daemon.handle_typed(agent_id, text, crew=True, chat_id=chat_id)
    assert watcher.agent.sent == [] and watcher.next_request is not None
    monkeypatch.setattr(daemon, "_waits_behind", lambda p: False)
    daemon.drain_waiting()
    watcher.thread.join(timeout=5)
    assert watcher.agent.sent == ["new chat"]


def test_a_literal_line_still_checks_the_saved_chat(daemon, monkeypatch, tmp_path):
    watcher, _ = _watcher(daemon, monkeypatch)
    attempts = []
    monkeypatch.setattr(daemon, "typed_into_chat", lambda p, cid: attempts.append((p.id, cid)) or False)
    chat_id = "fedcba9876543210"
    out = _cli(tmp_path, "watcher", "--literal", "--chat", chat_id, stdin="new chat")
    assert out.returncode == 0, out.stderr
    agent_id, text, chat = _take(daemon, monkeypatch, tmp_path)
    daemon.handle_typed(agent_id, text, crew=False, chat_id=chat)
    assert attempts == [("watcher", chat_id)]
    assert watcher.agent.sent == []


@pytest.mark.parametrize("target, line, literal", [
    ("watcher", "full stop", True), ("watcher", "hello", False), ("main", "Watcher, hello", False),
])
def test_a_typing_refusal_carries_the_message_id(daemon, monkeypatch, tmp_path, target, line, literal):
    watcher, _ = _watcher(daemon, monkeypatch)
    watcher.spec = {**watcher.spec, "name": "watcher", "listen": True}
    monkeypatch.setattr(daemon, "app_typing_refusal", lambda target="": "the guard says why")
    message_id = "0123456789abcdef"
    args = ["--literal"] if literal else []
    out = _cli(tmp_path, target, "--id", message_id, *args, stdin=line)
    assert out.returncode == 0, out.stderr
    agent_id, text, chat_id = _take(daemon, monkeypatch, tmp_path)
    seen = _record(daemon, monkeypatch)
    daemon.handle_typed(agent_id, text, crew=True, chat_id=chat_id)
    assert seen[-1]["typed_refused"]["id"] == message_id
    assert watcher.agent.sent == []

    daemon.handle_typed("watcher", "hello", crew=True)
    assert "id" not in seen[-1]["typed_refused"]
    stops = []
    monkeypatch.setattr(daemon, "full_stop", lambda: stops.append(True))
    daemon.handle_typed("main", "full stop", crew=True)
    assert stops == [True]


def test_a_named_app_refusal_is_printed_before_the_cli_queues(tmp_path):
    import json
    state = tmp_path / "agentvoice" / "state"
    state.parent.mkdir()
    refusal = {"app_agents": [{"id": "files"}], "app_typing": "a reason", "app_typing_ok": []}
    state.write_text(json.dumps(refusal))
    got = _cli(tmp_path, "files", "--line", stdin="private words\n")
    assert got.returncode == 1 and got.stderr.strip() == "a reason"
    assert not (state.parent / "typed").exists()
    assert _cli(tmp_path, "main", stdin="Files, hello").returncode == 0
    state.write_text(json.dumps({**refusal, "app_typing_ok": ["files"]}))
    assert _cli(tmp_path, "files", stdin="hello").returncode == 0
    state.write_text("{")
    assert _cli(tmp_path, "files", stdin="hello").returncode == 0


def test_a_routed_typing_refusal_is_published_while_muted_then_clears(daemon, monkeypatch):
    from crew import Persona

    daemon.enabled = False
    daemon.crew["files"] = Persona("files", {"id": "files", "kind": "app",
                                            "label": "File agent", "listen": True})
    monkeypatch.setattr(daemon, "app_typing_refusal", lambda target="": "the guard says why")
    seen = _record(daemon, monkeypatch)
    daemon.handle_typed("main", "Files, private words", crew=True)
    refused = seen[-1]["typed_refused"]
    assert refused["text"] == "File agent: not sent — the guard says why"
    assert refused["text"] in seen[-1]["notice"]
    assert "private words" not in str(seen)
    daemon.locked = True
    daemon._recompose()
    assert "typed_refused" not in seen[-1]
    daemon.locked = False
    # No later line is needed for the idle poll to remove the field.
    with monkeypatch.context() as clock:
        clock.setattr(time, "time", lambda: refused["at"] + 61)
        assert daemon.expire_typed_refusal()
        daemon._recompose()
    assert "typed_refused" not in seen[-1]
    daemon.handle_typed("files", "more private words", crew=True)
    assert "typed_refused" in seen[-1]
    daemon.handle_typed("main", "hello", crew=False)
    assert "typed_refused" not in seen[-1]


@needs_node
def test_the_composer_restores_the_draft_only_for_its_own_refusal():
    got = run_js("""
var view = {
  sendState: "sent", sendNote: "Sent", pendingId: "0123456789abcdef",
  pendingText: "Files, please check",
  s: {typedRefused: null}, sendFailed: function(why) { this.sendState = "failed"; this.sendNote = why }
}
var composerField = {text: "new draft", draft: function() { return this.text }, setDraft: function(t) { this.text = t }}
""" + function_source(ROOT / "Chats.qml", "typingRefused") + """
function state() { return [view.sendState, view.sendNote, composerField.text] }
view.s.typedRefused = {at: 101, text: "Unidentified refusal"}
typingRefused()
var unidentified = state()
view.s.typedRefused = {at: 102, id: "fedcba9876543210", text: "Another line's refusal"}
typingRefused()
var unrelated = state()
view.s.typedRefused = {at: 103, id: view.pendingId, text: "File agent: not sent — blocked"}
typingRefused()
console.log(JSON.stringify([unidentified, unrelated, state()]))
""")
    assert got == [["sent", "Sent", "new draft"], ["sent", "Sent", "new draft"],
                   ["failed", "File agent: not sent — blocked", "Files, please check\nnew draft"]]


@needs_node
def test_the_composer_queues_its_pending_id_on_every_send():
    got = run_js("""
var view = {to: "watcher", sendBlocked: "", chat: {id: "fedcba9876543210"}, currentOf: function() { return "" }}
var composerField = {draft: function() { return "hello" }}
var queued = []
var sender = {running: false, queue: function(steps) { queued.push([view.pendingId, steps]) }}
""" + function_source(ROOT / "Chats.qml", "send") + """
Math.random = function() { return (i + 1) / 16 }
for (var i = 0; i < 3; i++) {
  view.newOpen = i === 1
  view.savedChatOpen = i === 2
  send()
}
console.log(JSON.stringify(queued))
""")
    assert got == [
        ["1" * 16, [["agentvoice", "type", "watcher", "--line", "--id", "1" * 16]]],
        ["2" * 16, [["agentvoice", "chats", "new", "watcher"],
                    ["agentvoice", "type", "watcher", "--line", "--id", "2" * 16]]],
        ["3" * 16, [["agentvoice", "type", "watcher", "--line", "--id", "3" * 16,
                     "--chat", "fedcba9876543210"]]],
    ]
