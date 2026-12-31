"""Agents may ask an application agent on Antigravity ("Let my agents ask it
anyway", the app agents v2 contract, section 7), as it is opened.

test_app_asks.py holds the switch at every point with the switch itself stood in
for. Here everything of Agent Voice's is real: the switch as the page writes it
(appagents.ask_anyway), the launch check, the daemon's own throwaway, the
adapter, its one place and each asker's chat on disk. Only the closed box and agy
in it are stood in for (`Box`): it tells whoever asks what was said in that chat.
"""
from __future__ import annotations

import json
import os
import queue
import threading
import time
import uuid

import pytest

import agy_sandbox
import app2help as w2
import appagents
import collab
import crew_links
import paths
import runtime
from adapters.antigravity import Antigravity, NOT_ALL_SAVED
from adapters.base import Chunk
from test_antigravity import AcpProc
from crew import Persona
from test_app_asks import (ASKER, Asking, _tool, _values, ask, link)  # noqa: F401
from test_collab import SlowAgent, _release, _until, agents, crew  # noqa: F401
from test_focused import FakeBox

WEB = "web-agent"
AT = "2026-12-28T10:00:00.000Z"
QS = {"to": WEB, "question": "what changed in Hyprland"}
SEND_ACP = Antigravity._send_acp


class Box(FakeBox):
    """The box, and agy in it: `told` is every chat by its id."""

    def __init__(self, place, grant):
        super().__init__()
        self.place = place
        if place.asker:
            self.grant, self.chat = grant, agy_sandbox._Chat(place.agent_id, place.asker)
            self.chat_id = self.chat.open(grant)

    def began_chat(self, chat_id):
        if self.chat is not None:
            self.chat.keep(self.grant, chat_id)


@pytest.fixture
def agy(ask, monkeypatch):  # noqa: F811
    d, world = ask, ask.world
    monkeypatch.setattr("adapters.antigravity.installed", lambda _: True)
    monkeypatch.setattr(agy_sandbox, "why_not", lambda: "")
    monkeypatch.setattr(agy_sandbox, "_run", lambda *a, **k: None)
    d.told, d.boxes, d.gate = {}, [], None

    def prepare(spec, agent, sets, place, grant):
        assert place.fd is not None, "it has the agent's one place"
        d.boxes.append(Box(place, grant))
        return d.boxes[-1]
    monkeypatch.setattr(agy_sandbox, "prepare", prepare)
    d.tried, take = [], agy_sandbox.Place.take
    monkeypatch.setattr(agy_sandbox.Place, "take",
                        lambda self: d.tried.append(self.asker) or take(self))

    def acp(self, text, session_id):
        chat = session_id or str(uuid.uuid4())
        yield Chunk(session_id=chat)
        d.told.setdefault(chat, []).append(text)
        n = len(d.told[chat])
        while d.gate is not None and not d.gate.is_set() and not self._cancelled:
            time.sleep(0.01)
        if self._cancelled:
            return
        yield Chunk(text=f"answer {n} in this chat. ")
        yield Chunk(done=True)
    monkeypatch.setattr(Antigravity, "_send_acp", acp)
    _values(d, crewLinks=[])
    w2.ready(world, WEB)
    w2.approve(world, WEB, program="agy", level="ask")
    w2.put(world, ASKER, asks=[WEB])
    w2.approve(world, ASKER)
    _values(d, crewLinks=[link(a, b) for a in ("sora", "hazel") for b in (ASKER, WEB)])
    allow(d)
    d.cfg = runtime.Config()
    spec = d.cfg.agent_by_id(WEB)
    p = d.crew[WEB] = Persona(spec["name"], spec)
    p.agent = SlowAgent()
    p.agent.name, p.agent.level = "agy", "ask"
    p.agent.caller, p.agent.app_fingerprint = "=person", spec["fingerprint"]
    d.side_adapter = type(d).side_adapter.__get__(d)
    monkeypatch.setattr(collab, "CHATS_SWEEP_S", 0.0)
    return d


def entry(d):
    return next(e for e in d.world.values["appAgentApprovals"] if e["id"] == WEB)


def allow(d, at=AT):
    """The person confirms the switch, as the page writes it."""
    w2.approve(d.world, WEB, **{k: v for k, v in entry(d).items()
                                if k in ("program", "level")})
    digest = appagents.ask_anyway(w2.agent_now(d.world, WEB), entry(d),
                                  w2.choices(d.world, WEB))[1]
    assert digest
    w2.approve(d.world, WEB, program="agy", level="ask", askAnyway={"digest": digest, "at": at})


def quiet(d):
    assert _until(lambda: WEB not in d.collab.side and not d.collab.board.open())


def waiting(d):
    """An asker's turn is at the agent's place, and it is taken."""
    assert _until(lambda: d.tried.count("") + 2 <= len(d.tried)), d.tried
    assert d.boxes == []


def ways(d):
    """Every way an agent has to ask it: (name, ok, text)."""
    d.collab._rate.clear()
    d.cfg = runtime.Config()            # as the daemon's poll has it
    got = _tool(d, **QS)
    yield "ask_agent", got["ok"], got["text"]
    got = _tool(d, "delegate", to=WEB, task="look it up")
    yield "delegate", got["ok"], got["text"]
    if not d.cfg.settings_readable():
        return                          # no launch to ask from (test_app_asks.py)
    for origin in ("=person", "sora"):
        with Asking(d, origin) as a:
            yield (f"ask_app for {origin}", *a(**QS))


# --- with the link and the switch -----------------------------------------------------------------

def test_it_opens_as_shipped_and_every_way_in_works(agy):
    d = agy
    assert crew_links.ANYWAY_OPEN is True
    got = _tool(d, **QS)
    assert got["ok"] and "answer 1" in got["text"], got
    for origin in ("=person", "sora"):
        with Asking(d, origin) as a:
            ok, text = a(**QS)
        assert ok and "answer 1" in text, text
    assert [b.place.asker for b in d.boxes] == ["sora", f"{ASKER}+=person", f"{ASKER}+sora"]
    assert all(b.grant.endswith(f'"{AT}"]') for b in d.boxes)
    assert "for anything" in d.told[d.boxes[0].chat_id or list(d.told)[0]][0]


def test_a_question_and_a_task_of_one_asker_are_one_chat(agy):
    d = agy
    assert "answer 1" in _tool(d, **QS)["text"]
    got = _tool(d, "delegate", to=WEB, task="and now the older one")
    assert got["ok"], got
    _release(d)
    task = next(t for t in d.collab.board.snapshot() if t.kind == "delegate")
    assert _until(lambda: task.state == "completed"), (task.state, task.reason)
    assert len(d.told) == 1 and len(next(iter(d.told.values()))) == 2


@pytest.fixture
def direct_agy(request, monkeypatch):
    """Run the real collaboration calls in-process, with no socket transport."""
    monkeypatch.setattr(collab.CallListener, "start", lambda self: True)
    d = request.getfixturevalue("agy")
    monkeypatch.setattr(collab, "descends",
                        lambda pid, ancestor: pid == os.getpid() and ancestor == os.getppid())

    def send_call(call, timeout, root):
        parsed = collab.parse_call(json.dumps(call).encode(), os.getpid())
        assert parsed is not None
        replies = queue.Queue()
        d.collab.accept_call(parsed, replies.put)
        return replies.get(timeout=timeout)

    monkeypatch.setattr(collab, "send_call", send_call)
    return d


@pytest.mark.parametrize("method, error, remaining, saved", [
    ("session/prompt", "maximum context length exceeded", ["session/set_mode", "session/prompt"], ""),
    ("session/prompt", "connection reset", ["session/set_mode", "session/prompt"], "old"),
    ("session/load", "service unavailable", [], "old"),
    ("session/load", "session not found", ["session/new", "session/set_mode", "session/prompt"], "new"),
    ("session/load", "Internal error", ["session/new", "session/set_mode", "session/prompt"], "new"),
])
def test_only_an_unusable_caller_chat_is_forgotten(direct_agy, monkeypatch, method, error,
                                                  remaining, saved):
    d = direct_agy
    assert _tool(d, **QS)["ok"]
    chat = d.boxes[0].chat.folder / "chat.json"
    old = json.loads(chat.read_text())["id"]
    responses = [{"result": {}}]
    if method == "session/prompt":
        responses.extend([{"result": {}}, {"result": {}}])
    responses.extend([{"error": {"code": -32000, "message": error}},
                      {"result": {"sessionId": "replacement"}}, {"result": {}},
                      {"result": {"stopReason": "end_turn"}}])
    proc = AcpProc([json.dumps({"id": i, **r}) + "\n" for i, r in enumerate(responses, 1)])
    with monkeypatch.context() as m:
        m.setattr(Antigravity, "_send_acp", SEND_ACP)
        m.setattr("adapters.antigravity.subprocess.Popen", lambda *a, **kw: proc)
        m.setattr("adapters.antigravity.stop_tree", lambda *a: None)
        m.setattr("adapters.antigravity._box_error", lambda *a: "")
        _tool(d, **QS)
    sent = proc.sent()
    assert [m["method"] for m in sent] == ["initialize", "session/load", *remaining]
    assert sent[1]["params"]["sessionId"] == old
    expected = {"": "", "old": old, "new": "replacement"}[saved]
    assert json.loads(chat.read_text())["id"] == expected
    assert _tool(d, **QS)["ok"]
    assert d.boxes[-1].chat_id == expected


@pytest.mark.parametrize("delegate", [False, True])
@pytest.mark.parametrize("outcome, notice", [
    ("failure", NOT_ALL_SAVED),
    ("renamed", "Agent Voice saved a file under a different name."),
    ("picture", "Agent Voice saved the picture as /p/final.png."),
])
def test_agent_voice_save_notices_survive_the_reply_cap(direct_agy, monkeypatch, delegate, outcome,
                                                       notice):
    d = direct_agy
    def acp(self, text, session_id):
        yield Chunk(session_id="test-chat")
        yield Chunk(text="X" * collab.TURN_TEXT_MAX)
        yield Chunk(done=True)

    def collect(self):
        if outcome == "failure":
            return [], ["disk full"], []
        if outcome == "renamed":
            self.renamed = ["/p/renamed.svg"]
            return self.renamed, [], []
        return ["/p/final.png"], [], ["/p/final.png"]

    monkeypatch.setattr(Antigravity, "_send_acp", acp)
    monkeypatch.setattr(Box, "collect", collect)
    if delegate:
        _finished(d)
        reply = d.collab.deliveries(d.collab.persona("sora"))
    else:
        result = _tool(d, **QS)
        assert result["ok"], result
        reply = result["text"]
    assert notice in reply and "XX" in reply


# --- without one of them ----------------------------------------------------------------------------

def _no_switch(d):
    w2.approve(d.world, WEB, program="agy", level="ask")


def _older_words(d, monkeypatch):
    monkeypatch.setattr(Antigravity, "app_disclosure",
                        classmethod(lambda cls: "Longer than what was read."))


def _changed(d):
    kept = entry(d)["askAnyway"]
    w2.put(d.world, WEB, short="Other")
    w2.approve(d.world, WEB, program="agy", level="ask", askAnyway=kept)


def _saved(value):
    def change(d):
        w2.approve(d.world, WEB, program="agy", level="ask", askAnyway=value)
    return change


NO = {
    "no link": (lambda d: _values(d, crewLinks=[link("sora", ASKER)]), None),
    "no switch": (_no_switch, crew_links.NOT_ANYWAY),
    "confirmed under older words": (_older_words, crew_links.NOT_ANYWAY),
    "the agent changed since": (_changed, crew_links.NOT_ANYWAY),
    "another digest": (_saved({"digest": "0" * 32, "at": AT}), crew_links.NOT_ANYWAY),
    "no time": (_saved({"digest": "0" * 32}), crew_links.NOT_ANYWAY),
    "only yes": (_saved(True), crew_links.NOT_ANYWAY),
    "twice in the list": (lambda d: _values(
        d, appAgentApprovals=d.world.values["appAgentApprovals"] + [entry(d)]), None),
    "settings unreadable": (lambda d: d.world.shell.write_text("{"), None),
    "no key": (lambda d, m: m.setattr("tooldetect.tool_key", lambda: b""), None),
    "shut again": (lambda d, m: m.setattr(crew_links, "ANYWAY_OPEN", False), crew_links.NOT_YET),
}


@pytest.mark.parametrize("what", NO)
def test_refused_without_both(agy, monkeypatch, what):
    """Every way in, and the launch by itself. Mutation: any one of the checks in
    crew_links.anyway, or the one in app_launch_check."""
    d = agy
    change, said = NO[what]
    change(d, monkeypatch) if change.__code__.co_argcount == 2 else change(d)
    for way, ok, text in ways(d):
        if what == "no link" and way == "ask_app for =person":
            assert ok, "the person needs no link"
            continue
        assert ok is False, (way, text)
        if said:
            assert text == said, way
    assert [b.place.asker for b in d.boxes] == (
        [f"{ASKER}+=person"] if what == "no link" else [])
    if said:
        got = runtime.app_launch_check(WEB, w2.fp(d.world, WEB), "sora", Antigravity)
        assert got.why and got.code == "focused"
        assert runtime.app_launch_check(WEB, w2.fp(d.world, WEB), "=person",
                                        Antigravity).why == "", "the person's own goes on"


# --- a chat for each, and one at a time ----------------------------------------------------------------

def test_each_asker_keeps_its_own_chat(agy):
    d = agy
    for n in (1, 2):
        assert f"answer {n} in" in _tool(d, **QS)["text"]
        for origin in ("=person", "sora", "hazel"):
            with Asking(d, origin) as a:
                ok, text = a(**QS)
            assert ok and f"answer {n} in" in text, (origin, text)
    assert len(d.told) == 4 and all(len(v) == 2 for v in d.told.values())
    assert sorted(agy_sandbox.chats(WEB)) == sorted(
        ["sora", f"{ASKER}+=person", f"{ASKER}+sora", f"{ASKER}+hazel"])
    # Off and on again is another yes: a new chat, even with nobody looking.
    allow(d, "2026-12-28T11:00:00.000Z")
    assert "answer 1 in" in _tool(d, **QS)["text"]
    # And a link taken away takes its chat with it, and nobody else's.
    _values(d, crewLinks=[link("hazel", ASKER), link("hazel", WEB)])
    d.collab.sweep()
    assert _until(lambda: sorted(agy_sandbox.chats(WEB)) == [f"{ASKER}+=person", f"{ASKER}+hazel"])


def test_a_second_asker_waits_its_turn(agy):
    d = agy
    d.gate = threading.Event()
    first, second = [], []
    one = threading.Thread(target=lambda: first.append(_tool(d, **QS)), daemon=True)
    one.start()
    assert _until(lambda: d.told)
    with Asking(d) as a:
        two = threading.Thread(target=lambda: second.append(a(**QS)), daemon=True)
        two.start()
        assert _until(lambda: any(t.ask for t in d.collab.board.open()))
        time.sleep(0.3)
        assert len(d.boxes) == 1 and not second, "it waits"
        d.gate.set()
        one.join(5)
        two.join(5)
    assert first[0]["ok"] and second[0][0], (first, second)
    assert len(d.boxes) == 2 and len(d.told) == 2


def _behind_the_person(d):
    """The person's own turn has the agent's one place; an ask is under way."""
    mine = agy_sandbox.Place(WEB)
    assert mine.take()
    return mine


def test_it_waits_behind_the_persons_own_turn(agy):
    d = agy
    mine = _behind_the_person(d)
    with Asking(d) as a:
        a.begin(**QS)
        waiting(d)
        time.sleep(0.3)
        assert d.boxes == [] and not a.box
        mine.release()
        ok, text = a.done()
    assert ok, text


@pytest.mark.parametrize("what", ["no switch", "no link", "the agent changed since"])
def test_it_is_judged_again_as_its_turn_starts(agy, what):
    """Changed while it waited, and no sweep has seen it: nothing is asked.
    Mutation: drop the check at _has_begun in _ask."""
    d = agy
    mine = _behind_the_person(d)
    with Asking(d, "sora") as a:
        a.begin(**QS)
        waiting(d)
        NO[what][0](d)
        mine.release()
        ok, text = a.done()
    assert ok is False and d.told == {}, text


def test_a_task_that_waited_is_judged_again_too(agy):
    d = agy
    mine = _behind_the_person(d)
    assert _tool(d, "delegate", to=WEB, task="x")["ok"]
    _release(d)
    task = next(t for t in d.collab.board.snapshot() if t.kind == "delegate")
    waiting(d)
    _values(d, crewLinks=[link("sora", ASKER)])
    mine.release()
    assert _until(lambda: task.state in collab.DONE)
    assert task.state == "cancelled" and d.told == {}


def test_stop_ends_a_wait_at_once(agy):
    d = agy
    mine = _behind_the_person(d)
    with Asking(d) as a:
        a.begin(**QS)
        waiting(d)
        d.collab.stop_from(d.collab.persona(ASKER))
        ok, _ = a.done()
    mine.release()
    assert ok is False and d.boxes == []
    quiet(d)


def test_too_long_a_wait_is_said_to_be_that_and_the_answer_has_its_own_time(agy, monkeypatch):
    d = agy
    mine = _behind_the_person(d)
    monkeypatch.setattr(collab, "QUESTION_TIMEOUT_S", 1.5)
    with Asking(d) as a:
        ok, text = a(**QS)
        monkeypatch.setattr(collab, "QUESTION_TIMEOUT_S", 6.0)
        assert ok is False and "busy with someone else's request" in text and d.boxes == []
        quiet(d)
        d.tried.clear()
        # Most of the time goes on waiting, and as much again on answering.
        d.gate = threading.Event()
        a.begin(**QS)
        waiting(d)
        time.sleep(2.5)
        mine.release()
        assert _until(lambda: d.told)
        time.sleep(4.5)
        d.gate.set()
        ok, text = a.done()
    assert ok, text


def test_nothing_waits_longer_than_whoever_asked_is_listening():
    """A card, the wait and the answer fit in what the tools' servers wait."""
    import app_mcp
    import crew_mcp
    import permission_hook
    most = permission_hook.TIMEOUT + 2 * collab.QUESTION_TIMEOUT_S
    assert most < app_mcp.WAIT_ASK_S and most < crew_mcp.WAIT_S["ask_agent"]


def test_two_agents_on_antigravity_do_not_wait_for_each_other(agy):
    assert _behind_the_person(agy) and agy_sandbox.Place("another", "sora").take()
    assert paths.APP_AGENTS_DIR.is_relative_to(agy.world.tmp)


@pytest.mark.parametrize("after_a_wait", [False, True])
def test_one_that_could_not_start_is_not_said_to_be_busy(agy, monkeypatch, after_a_wait):
    """Not signed in, say: found by running the real box with a made-up sign-in."""
    d = agy
    monkeypatch.setattr(Antigravity, "_send_acp",
                        lambda self, text, sid: iter([Chunk(error="it is not signed in")]))
    mine = _behind_the_person(d) if after_a_wait else None
    with Asking(d) as a:
        a.begin(**QS)
        if mine:
            waiting(d)
            mine.release()
        ok, text = a.done()
    assert ok is False and "busy" not in text and collab.ERROR_SAID in text, text
    quiet(d)
    d.collab._rate.clear()
    assert _tool(d, "delegate", to=WEB, task="x")["ok"]
    _release(d)
    task = next(t for t in d.collab.board.snapshot() if t.kind == "delegate")
    assert _until(lambda: task.state in collab.DONE)
    assert task.state == "failed" and task.code == "failed" and "busy" not in task.reason


# --- what the review found ----------------------------------------------------------------------------

def _finished(d):
    assert _tool(d, "delegate", to=WEB, task="x")["ok"]
    _release(d)
    task = next(t for t in d.collab.board.snapshot() if t.kind == "delegate")
    assert _until(lambda: task.state in collab.DONE)
    assert task.state == "completed", task.reason


@pytest.mark.parametrize("change, said", [
    (None, "answer 1"),
    (_no_switch, "whether agents may ask it on Antigravity changed"),
    (lambda d: allow(d, "2026-12-28T11:00:00.000Z"),
     "whether agents may ask it on Antigravity changed"),
    (lambda d: _values(d, crewLinks=[link("sora", ASKER)]), "withheld: the Crew map"),
    (lambda d: _values(d, crewQuarantine=[WEB]), "withheld: the Crew map"),
], ids=["nothing", "off", "off and on", "link", "quarantine"])
def test_a_finished_tasks_result_is_judged_as_it_is_handed_over(agy, change, said):
    d = agy
    _finished(d)
    if change is not None:
        change(d)
        d.collab.sweep()
    got = d.collab.deliveries(d.collab.persona("sora"))
    assert said in got and ("answer 1" in got) is (change is None), got


def test_quarantined_nobody_asks_it_and_its_chats_go(agy):
    d = agy
    assert "answer 1" in _tool(d, **QS)["text"]
    assert agy_sandbox.chats(WEB) == ["sora"]
    _values(d, crewQuarantine=[WEB])
    for way, ok, text in ways(d):
        assert ok is False and "quarantined" in text, (way, text)
    d.collab.sweep()
    assert _until(lambda: agy_sandbox.chats(WEB) == [])
    _values(d, crewQuarantine=[])
    d.cfg = runtime.Config()
    d.collab._rate.clear()
    d.collab.sweep()
    got = _tool(d, **QS)
    assert got["ok"] and "answer 1" in got["text"], "a new chat"


@pytest.mark.parametrize("when", ["waits", "runs"])
def test_switched_off_before_a_look_is_said_to_be_that(agy, monkeypatch, when):
    """The adapter's own check sees it first: its reason comes with its code."""
    d = agy
    monkeypatch.setattr(d.collab, "sweep", lambda *a, **k: None)
    mine = _behind_the_person(d) if when == "waits" else None
    d.gate = threading.Event()
    box = []
    one = threading.Thread(target=lambda: box.append(_tool(d, **QS)), daemon=True)
    one.start()
    waiting(d) if mine else _until(lambda: d.told)
    _no_switch(d)
    if mine:
        mine.release()
    d.gate.set()
    one.join(20)
    assert box and box[0]["ok"] is False
    assert "has not let agents ask it on Antigravity" in box[0]["text"], box


def test_slow_to_start_after_its_wait_is_not_busy(agy, monkeypatch):
    d = agy
    monkeypatch.setattr(collab, "QUESTION_TIMEOUT_S", 3.0)

    def slow(self, text, sid):
        while not self._cancelled:
            time.sleep(0.02)
        return
        yield
    monkeypatch.setattr(Antigravity, "_send_acp", slow)
    mine = _behind_the_person(d)
    with Asking(d) as a:
        a.begin(**QS)
        waiting(d)
        mine.release()
        ok, text = a.done()
    assert ok is False and d.boxes and "didn't answer within" in text, text


def test_a_task_is_said_to_go_on_in_the_chat_it_does(agy):
    text = _tool(agy, "delegate", to=WEB, task="x")["text"]
    assert "goes on from what you asked it before" in text and "fresh session" not in text
