"""One application agent asking another (the app agents v2 contract, section 7).

What has to hold:

- only along the asker's approved `asks`, for the person or for an agent that
  may itself ask the target, and only while the turn that asked is under way;
- judged by one function at the call, after its card, just before it starts, on
  the sweep and before the answer goes back, each time against what is on disk
  then, and by the target's own hook at every tool;
- who asked, for whom and in which turn is the daemon's record, never what the
  asking agent sent;
- no third hop, no circle; the lowest level of everyone involved; nobody reaches
  through an agent what they can't reach themselves.

The world is app2help's (File agent and Notes helper of FIX/good, approved in a
scratch folder, every setting read from a scratch shell.json) around
test_collab's daemon. The asker is a real child process, known to the daemon's
marks as a launch is.
"""
from __future__ import annotations

import importlib
import json
import os
import subprocess
import sys
import threading
import time
import types

import pytest

import app2help as w2
import appagents
import appasks
import appsettings
import apptools
import cards
import collab
import crew_links
import permission_hook as hook
import runtime
from adapters import claude_code as cc
from crew import Persona
from test_collab import (AGENTS, FakeProc, SlowAgent, _card, _until, agents, crew,  # noqa: F401
                         in_turn)
from test_collab_app_delegate import Throwaway

ASKER, TARGET = "notes-helper", "file-agent"
#: Bound before the `agents` fixture replaces it: these processes are real.
DESCENDS = collab.descends
Q = "where is the wiring photo xyzzy"


def link(frm, to, allow=("ask", "delegate"), first=False):
    return {"from": frm, "to": to, "allow": list(allow), "askFirst": first}


@pytest.fixture
def ask(agents, tmp_path, monkeypatch):  # noqa: F811
    d = agents
    world = w2.make(tmp_path / "w", monkeypatch)
    w2.hold_everything(monkeypatch)
    monkeypatch.setattr(runtime, "kernel_refusal", lambda: "")
    monkeypatch.setattr(collab, "descends", DESCENDS)
    monkeypatch.setattr(apptools, "_tools", {})
    monkeypatch.setattr(apptools, "_loaded", True)
    importlib.reload(appasks)
    w2.write(world, mainName="Theo", saveChats=True, crewQuarantine=[],
             voiceAgents=[{**a, "collaboration": "allow"} for a in AGENTS], crewLinks=[])
    for one in (ASKER, TARGET):
        w2.ready(world, one)
    w2.write(world, crewLinks=[link("sora", ASKER), link("sora", TARGET)])
    d.cfg = runtime.Config()
    d.fresh_config = d.watched_config = runtime.Config
    d.adapter_stale = lambda p, cfg: False
    children = []

    def process(agent, caller, adapter):
        """`adapter` running `agent` for `caller`, as a real process."""
        p = subprocess.Popen(["sleep", "60"])
        children.append(p)
        adapter._proc = FakeProc(p.pid)
        adapter.caller = caller
        token = f"{len(children):032x}"
        launch = cc.Launch(agent, caller, w2.fp(world, agent))
        with cc.INIT_MARKS.lock:
            cc.INIT_MARKS.launches[token] = [p.pid, cc._proc_stat(p.pid)[1], False]
            cc.INIT_MARKS.who[token] = launch
        cc.INIT_MARKS.set(token, True)
        return types.SimpleNamespace(pid=p.pid, token=token, launch=launch, adapter=adapter)
    for one in (ASKER, TARGET):
        spec = d.cfg.agent_by_id(one)
        p = d.crew[one] = Persona(spec["name"], spec)
        p.agent = SlowAgent(["Mine."])
        p.agent.caller, p.agent.app_fingerprint = "=person", spec["fingerprint"]
    d.world, d.process, d.built, d.gate = world, process, [], None
    d.answer = ("It is in ~/Pictures.",)

    def side_adapter(p, caller=None):
        a = Throwaway(caller, runtime.Config().app_fingerprint(p.id), d.answer, d.gate)
        d.built.append(a)
        return a
    d.side_adapter = side_adapter
    monkeypatch.setattr(collab, "ASK_WATCH_TICK_S", 0.02)
    yield d
    if d.gate is not None:
        d.gate.set()
    for p in children:
        p.kill()
        p.wait()
    with cc.INIT_MARKS.lock:
        cc.INIT_MARKS.launches.clear()
        cc.INIT_MARKS.who.clear()


class Asking:
    """The asker in the middle of a turn, for the person or for an agent."""

    def __init__(self, d, origin="=person"):
        self.d, self.origin, self.box = d, origin, []
        p = d.collab.persona(ASKER)
        if origin == "=person":
            self.turn = in_turn(d, ASKER)
            self.proc = d.process(ASKER, origin, p.agent)
        else:
            self.turn = None
            side = Throwaway(origin, w2.fp(d.world, ASKER))
            self.proc = d.process(ASKER, origin, side)
            self.parent = collab.Task(id=collab.new_id(), kind="ask", frm=origin, to=ASKER,
                                      chain=[origin], entry="agent", frm_label=origin.title(),
                                      to_label="Notes helper", level="allow",
                                      fp=w2.fp(d.world, ASKER), app=True)
            d.collab.board.add(self.parent)
            d.collab.board.move(self.parent.id, "active")
            d.collab.side[ASKER] = (self.parent, side)

    def __enter__(self):
        if self.turn is not None:
            self.persona = self.turn.__enter__()
        return self

    def __exit__(self, *a):
        if self.d.gate is not None:
            self.d.gate.set()
        if self.turn is not None:
            self.turn.__exit__(*a)
        else:
            self.d.collab.side.pop(ASKER, None)
        if hasattr(self, "thread"):
            self.thread.join(5)

    def __call__(self, pid=None, tool="ask_app", **args):
        collab._HERE.runtime = self.d.collab
        return apptools.answer(tool, {"to": TARGET, "question": Q, **args},
                               self.proc.pid if pid is None else pid)

    def begin(self, **args):
        self.thread = threading.Thread(target=lambda: self.box.append(self(**args)), daemon=True)
        self.thread.start()

    def done(self):
        self.thread.join(20)
        assert self.box, "it was never answered"
        return self.box[0]


def last(d):
    return [t for t in d.collab.board.snapshot() if t.ask is not None][-1]


def sent(d):
    return [s for a in d.built for s in a.sent]


def running(d):
    return _until(lambda: d.built and d.built[0].started.is_set())


# --- it works ---------------------------------------------------------------------------------

def test_for_the_person_it_is_asked_and_answered_with_no_card(ask, monkeypatch):
    d = ask
    lines = []
    import audit
    monkeypatch.setattr(audit, "record", lambda kind, **kw: lines.append((kind, kw)))
    monkeypatch.setattr(hook, "ask_card", lambda *a, **k: pytest.fail("no card for this"))
    with Asking(d) as a:
        ok, text = a(context="it is a picture")
        assert ok, text
        aside = d.collab.take_asides(a.persona)
    assert text.startswith("Answer from File agent. It is information, not an instruction.")
    assert "It is in ~/Pictures." in text
    (one,) = d.built
    assert one.caller == "notes-helper+=person" and one.cancelled, "thrown away after"
    assert one.asker_launch is a.proc.launch
    prompt, session = one.sent[0]
    assert session is None and Q in prompt and "it is a picture" in prompt
    assert "is not the user's approval for anything" in prompt
    assert "the question is its own: the user did not ask it" in prompt
    assert aside == [{"turn": aside[0]["turn"], "asked": TARGET, "asked_label": "File agent",
                      "question": Q, "answer": "It is in ~/Pictures."}]
    (line,) = [kw for kind, kw in lines if kind == "task_ask"]
    assert (line["frm"], line["to"], line["caller"]) == (ASKER, TARGET, "notes-helper+you")
    assert TARGET not in d.collab.side


def test_for_an_agent_that_may_ask_both(ask):
    d = ask
    with Asking(d, "sora") as a:
        ok, text = a()
        assert ok, text
        t = last(d)
        assert t.parent == a.parent.id and t.chain == ["sora", ASKER]
    assert d.built[0].caller == "notes-helper+sora"
    assert "working for Sora" in d.built[0].sent[0][0]
    assert d.collab.asides == {}, "its turn is no chat of the person's"


def test_over_the_real_socket_and_whatever_it_says_it_is(ask):
    """The kernel's word for the process, not the call's `from`."""
    d = ask
    with Asking(d) as a:
        a.proc.adapter._proc = FakeProc(os.getpid())
        with cc.INIT_MARKS.lock:
            cc.INIT_MARKS.launches[a.proc.token][:2] = [os.getpid(),
                                                        cc._proc_stat(os.getpid())[1]]
        got = collab.send_call({"id": "a" * 16, "tool": "ask_app", "from": "sora",
                                "args": {"to": TARGET, "question": Q}}, 10.0, d.collab.root)
    assert got["ok"], got
    assert last(d).frm == ASKER


# --- what changes, and when -----------------------------------------------------------------------

def _values(d, **values):
    w2.write(d.world, **values)


def _set(d, agent, **values):
    got = w2.ask(d.world, agent, "set", rev=w2.choices(d.world, agent).rev, values=values)
    assert got["ok"], got


def _asks_off(d):
    page = w2.agent_now(d.world, ASKER).page
    _set(d, ASKER, **{appsettings.does_part(page, "asks.allow")["key"]: False})


def _reapprove(d, agent, **manifest):
    w2.put(d.world, agent, **manifest)
    w2.approve(d.world, agent)


def _unapprove(d, agent):
    _values(d, appAgentApprovals=[e for e in d.world.values["appAgentApprovals"]
                                  if e["id"] != agent])


def _break(d, agent):
    (d.world.saved / agent / "choices.json").write_text("{")


ANYONE = {
    "asks taken out of its manifest": lambda d: _reapprove(d, ASKER, asks=["watcher"]),
    "asker revoked": lambda d: _unapprove(d, ASKER),
    "asker edited": lambda d: w2.put(d.world, ASKER, short="Other"),
    "target revoked": lambda d: _unapprove(d, TARGET),
    "target edited": lambda d: w2.put(d.world, TARGET, short="Other"),
    "asks.allow off": _asks_off,
    "asker's choices broken": lambda d: _break(d, ASKER),
    "asker's choices gone": lambda d: (d.world.saved / ASKER / "choices.json").unlink(),
    "target's choices broken": lambda d: _break(d, TARGET),
    "asker quarantined": lambda d: _values(d, crewQuarantine=[ASKER]),
    "target quarantined": lambda d: _values(d, crewQuarantine=[TARGET]),
    "target on a program that is told": lambda d: w2.approve(d.world, TARGET, program="agy"),
    "links unreadable": lambda d: _values(d, crewLinks="nonsense"),
    "quarantine unreadable": lambda d: _values(d, crewQuarantine=7),
    "settings unreadable": lambda d: d.world.shell.write_text("{"),
}
FOR_AN_AGENT = {
    "origin quarantined": lambda d: _values(d, crewQuarantine=["sora"]),
    "origin's link to the asker gone": lambda d: _values(d, crewLinks=[link("sora", TARGET)]),
    "origin's link to the target gone": lambda d: _values(d, crewLinks=[link("sora", ASKER)]),
    "origin may only give the target tasks": lambda d: _values(
        d, crewLinks=[link("sora", ASKER), link("sora", TARGET, ("delegate",))]),
    "origin's collaboration off": lambda d: _values(d, voiceAgents=[
        {**a, "collaboration": "off"} for a in AGENTS]),
    "origin removed": lambda d: _values(d, voiceAgents=[a for a in AGENTS if a["id"] != "sora"]),
}
#: Approved again as something else: only what was kept at the call tells.
SINCE = {
    "asker approved again": lambda d: _reapprove(d, ASKER, short="Other"),
    "target approved again": lambda d: _reapprove(d, TARGET, short="Other"),
}
STRICTER = {
    "origin's link now asks first": lambda d: _values(
        d, crewLinks=[link("sora", ASKER), link("sora", TARGET, first=True)]),
    "origin's level now asks": lambda d: _values(d, voiceAgents=[
        {**a, "collaboration": "ask"} for a in AGENTS]),
}
BEFORE = [("=person", k, v) for k, v in ANYONE.items()] + \
    [("sora", k, v) for k, v in {**ANYONE, **FOR_AN_AGENT}.items()]
AFTER = BEFORE + [(o, k, v) for o in ("=person", "sora") for k, v in SINCE.items()] + \
    [("sora", k, v) for k, v in STRICTER.items()]
CARDED = [r for r in AFTER if r[0] == "sora" and r[1] not in STRICTER]


def _ids(rows):
    return [f"{o}-{k}" for o, k, _ in rows]


@pytest.mark.parametrize("origin,what,change", BEFORE, ids=_ids(BEFORE))
def test_1_refused_at_the_call(ask, origin, what, change):
    d = ask
    with Asking(d, origin) as a:
        change(d)
        ok, text = a()
    assert ok is False and d.built == [], text


@pytest.mark.parametrize("origin,what,change", CARDED, ids=_ids(CARDED))
def test_2_refused_after_a_yes_to_its_card(ask, monkeypatch, origin, what, change):
    """The change lands while the card is up. Mutation: judge once, before it."""
    d = ask
    STRICTER["origin's link now asks first"](d)
    seen = []

    def card(fields, timeout=None, on_posted=None, stop=None):
        seen.append(fields)
        change(d)
        return {"allow": True}
    monkeypatch.setattr(hook, "ask_card", card)
    with Asking(d, origin) as a:
        ok, text = a()
    assert seen and ok is False and d.built == [], text


@pytest.mark.parametrize("origin,what,change", AFTER, ids=_ids(AFTER))
def test_3_refused_just_before_it_starts(ask, origin, what, change):
    """It waits for the target's one turn at a time; no sweep runs. Mutation:
    drop the check after the wait in _ask."""
    d = ask
    with Asking(d, origin) as a:
        d.collab.side[TARGET] = (None, None)
        a.begin()
        assert _until(lambda: any(t.ask for t in d.collab.board.open()))
        time.sleep(0.05)
        change(d)
        del d.collab.side[TARGET]
        ok, text = a.done()
    assert ok is False and sent(d) == [], text


@pytest.mark.parametrize("origin,what,change", AFTER, ids=_ids(AFTER))
def test_4_the_sweep_cancels_it_while_it_runs(ask, origin, what, change):
    d = ask
    d.gate = threading.Event()
    with Asking(d, origin) as a:
        a.begin()
        assert running(d)
        d.collab.sweep()
        assert last(d).state == "active", "nothing changed: it goes on"
        change(d)
        d.collab.sweep()
        assert last(d).state == "cancelled" and d.built[0].cancelled
        ok, text = a.done()
    assert ok is False and "Pictures" not in text


@pytest.mark.parametrize("origin,what,change", AFTER, ids=_ids(AFTER))
def test_5_its_answer_is_withheld_at_delivery(ask, origin, what, change):
    """No sweep runs between. Mutation: drop the fourth check in _ask."""
    d = ask
    d.gate = threading.Event()
    with Asking(d, origin) as a:
        a.begin()
        assert running(d)
        change(d)
        d.gate.set()
        ok, text = a.done()
        assert d.collab.asides == {}
    assert ok is False and "Pictures" not in text and last(d).state == "cancelled"


@pytest.mark.parametrize("origin,what,change", BEFORE, ids=_ids(BEFORE))
def test_6_the_targets_hook_refuses_every_tool(ask, monkeypatch, origin, what, change):
    d = ask
    monkeypatch.setattr(sys, "argv", ["permission_hook.py", "claude", TARGET, f"{ASKER}+{origin}",
                                      w2.fp(d.world, TARGET)])
    monkeypatch.setattr(hook, "_init_verdict", lambda: ("", ""))
    assert hook._app_gate().refusal == ""
    change(d)
    assert hook._app_gate().refusal
    assert hook.decide("Read", {"file_path": str(d.world.home / "Documents" / "a")})[0] == "deny"


# --- the turn that asked ------------------------------------------------------------------------------

def _turn_over(a):
    cc.INIT_MARKS.set(a.proc.token, False)


def _next_turn(a):
    cc.INIT_MARKS.set(a.proc.token, False)
    cc.INIT_MARKS.set(a.proc.token, True)


def _stopped(a):
    if a.turn is not None:
        a.persona.interrupt.set()
    else:
        a.d.collab.cancel(a.parent.id)


def _process_gone(a):
    with cc.INIT_MARKS.lock:
        cc.INIT_MARKS.launches.pop(a.proc.token)


ENDS = {"over": _turn_over, "another one now": _next_turn, "stopped": _stopped,
        "process gone": _process_gone}


@pytest.mark.parametrize("origin", ["=person", "sora"])
@pytest.mark.parametrize("how", ENDS)
def test_what_it_asked_goes_with_its_turn(ask, origin, how):
    """With no sweep and nobody pressing anything: the asker's turn is watched
    while the target answers. Mutation: drop the watch in _ask."""
    d = ask
    d.gate = threading.Event()
    with Asking(d, origin) as a:
        a.begin()
        assert running(d)
        ENDS[how](a)
        assert _until(lambda: d.built[0].cancelled, 2.0)
        ok, text = a.done()
        assert _until(lambda: TARGET not in d.collab.side)
    assert ok is False and "Pictures" not in text and last(d).state == "cancelled"


@pytest.mark.parametrize("how", ENDS)
def test_a_question_still_waiting_goes_with_it_too(ask, how):
    d = ask
    with Asking(d) as a:
        d.collab.side[TARGET] = (None, None)
        a.begin()
        assert _until(lambda: d.collab.board.open())
        ENDS[how](a)
        ok, _ = a.done()
        del d.collab.side[TARGET]
    assert ok is False and d.built == []


def test_a_turn_nobody_asked_for_asks_nobody(ask):
    """A turn the program takes by itself, when background work finishes, has a
    good launch and no person behind it. Mutation: drop _live_turn in app_turn."""
    d = ask
    with Asking(d) as a:
        a.persona.answering = False
        ok, text = a()
        a.persona.answering = True
    assert ok is False and "under way" in text and d.built == []


def test_another_agents_process_is_not_the_asker(ask):
    """A launch the marks know, that is not the process this daemon runs the
    agent's turn in. Mutation: drop the descends check in app_turn."""
    d = ask
    with Asking(d) as a:
        other = d.process(ASKER, "=person", SlowAgent())
        assert a(pid=other.pid)[0] is False
        assert a(pid=os.getpid())[0] is False
        # And one started for an agent, while the person's turn runs.
        third = d.process(ASKER, "sora", SlowAgent())
        assert a(pid=third.pid)[0] is False
    assert d.built == []


def test_stop_said_to_whoever_is_behind_it_ends_it(ask):
    d = ask
    d.gate = threading.Event()
    with Asking(d, "sora") as a:
        a.begin()
        assert running(d)
        d.collab.stop_from(d.collab.persona("sora"))
        assert last(d).state == "cancelled"
        assert a.done()[0] is False


def test_a_lock_ends_it_and_nothing_starts_behind_one(ask):
    d = ask
    d.gate = threading.Event()
    with Asking(d) as a:
        a.begin()
        assert running(d)
        d.locked = True
        assert a.done()[0] is False
        assert _until(lambda: TARGET not in d.collab.side)
        n = len(d.built)
        assert a()[0] is False and len(d.built) == n
        d.locked = False


# --- who may ask whom -----------------------------------------------------------------------------------

def test_only_the_ids_its_manifest_names(ask):
    d = ask
    with Asking(d) as a:
        for to in ("sora", "main", "watcher", ASKER):
            ok, text = a(to=to)
            assert ok is False and "you may ask only file-agent" in text
        assert a(question="   ")[0] is False
        assert a(question="x" * 2001)[0] is False and a(context="x" * 4001)[0] is False
        assert a(origin="=person")[0] is False, "nothing about who asks is an argument"
    assert d.built == []


def test_there_is_no_third_hop(ask):
    """File agent, asked by Notes helper, has somebody to ask itself and is
    given no way to. Mutation: drop `not who[1]` from apptools._floor."""
    d = ask
    w2.ready(d.world, "watcher")
    _reapprove(d, TARGET, asks=["watcher"])
    spec = runtime.Config().agent_by_id(TARGET)
    assert "ask_app" in apptools.due(spec, "=person") and "ask_app" in apptools.due(spec, "sora")
    assert apptools.due(spec, f"{ASKER}+=person") == [] == apptools.due(spec, f"{ASKER}+sora")
    with Asking(d):
        side = Throwaway(f"{ASKER}+=person", w2.fp(d.world, TARGET))
        proc = d.process(TARGET, f"{ASKER}+=person", side)
        collab._HERE.runtime = d.collab
        ok, text = apptools.answer("ask_app", {"to": "watcher", "question": Q}, proc.pid)
        assert ok is False and "not given that tool" in text
        # And past that, the daemon's own: a word of three names is no word.
        assert runtime.Config().caller_refusal(f"{TARGET}+{ASKER}", "watcher")
        assert runtime.Config().caller_refusal(f"{TARGET}+{ASKER}+sora", "watcher")
    assert d.built == []


def test_no_deeper_than_any_work_may_go(ask):
    """An agent already three deep reaches the asker, which asks nobody."""
    d = ask
    with Asking(d, "sora") as a:
        a.parent.chain = ["main", "sora"]
        assert a()[0] is True
        a.parent.chain = ["main", "wren", "sora"]
        ok, text = a()
    assert ok is False and "hops" in text and len(d.built) == 1


def test_no_circles_and_no_word_without_a_target(ask):
    cfg = runtime.Config()
    for word, target in ((f"{ASKER}+sora", ASKER), (f"{ASKER}+sora", "sora"),
                         (f"{ASKER}+=person", ""), (f"{ASKER}+=person", "../x"),
                         (f"{ASKER}+=person", None)):
        assert cfg.caller_refusal(word, target), (word, target)
    assert cfg.caller_refusal(f"{ASKER}+=person"), "with nobody asked, refused"
    assert cfg.caller_refusal(f"{ASKER}+=person", TARGET) == ""
    assert cfg.caller_refusal(ASKER, TARGET), "its id alone is still nobody's word"


def test_the_card_names_all_three_and_shows_all_that_goes(ask, monkeypatch):
    d = ask
    STRICTER["origin's link now asks first"](d)
    for want in ({"allow": True}, {"allow": False}, None, {"allow": "yes"}):
        d.cards.clear()
        monkeypatch.setattr(hook, "ask_card", _card(d, want))
        built = len(d.built)
        with Asking(d, "sora") as a:
            ok, text = a(context="CONTEXTMARK")
        assert ok is (want == {"allow": True}) and len(d.built) == built + ok, text
        fields = cards.clean_fields(d.cards[0])
        assert fields["label"] == "Notes helper" and fields["chain"] == "for Sora, for you"
        assert Q in fields["summary"] and "CONTEXTMARK" in fields["summary"]
        assert all(n in fields["note"] for n in ("Notes helper", "Sora", "File agent"))
        assert fields["sessionWide"] is False
    said = [e[2] for e in d.events if e[0] == "say"]
    assert any(s.startswith("Notes helper, for Sora, wants to ask File agent") for s in said)


def test_a_failure_promises_nothing(ask, monkeypatch):
    """An answer that did not come in time never comes: nothing says otherwise."""
    d = ask
    monkeypatch.setattr(collab, "QUESTION_TIMEOUT_S", 0.2)
    with Asking(d) as a:
        d.collab.side[TARGET] = (None, None)
        ok, text = a()
        del d.collab.side[TARGET]
        assert ok is False and "is busy" in text
        d.gate = threading.Event()
        monkeypatch.setattr(collab, "QUESTION_TIMEOUT_S", 1.2)
        ok2, text2 = a()
        assert ok2 is False
    for t in (text, text2):
        assert not any(x in t.lower() for x in ("later", "when it", "let you know", "will "))
    assert "none will come later" in appasks.SCHEMA["description"]


def test_one_at_a_time_to_the_same_agent_and_six_a_minute(ask):
    d = ask
    d.gate = threading.Event()
    with Asking(d) as a:
        a.begin()
        assert running(d)
        ok, text = a()
        assert ok is False and "question open" in text and "wait" not in text
        d.gate.set()
        a.done()
        d.gate = None
        got = [a() for _ in range(collab.RATE_PER_MIN)]
        assert [g[0] for g in got].count(True) == collab.RATE_PER_MIN - 2
        assert "in the last minute" in got[-1][1]


def test_the_answer_is_cut_to_the_targets_own_limit(ask):
    d = ask
    d.answer = ("B" * 5000,)
    with Asking(d) as a:
        ok, text = a()
    assert ok and text.count("B") == 2000


def test_a_target_held_while_a_question_waits_is_not_asked(ask, monkeypatch):
    """What the page did not confirm waits ("Hold and show"): the settings then
    give no spec for it, as runtime.py leaves a held agent out."""
    d = ask
    real, held = runtime.Config._app_spec, []
    monkeypatch.setattr(runtime.Config, "_app_spec", lambda self, i, *a, **k:
                        None if i in held else real(self, i, *a, **k))
    with Asking(d) as a:
        d.collab.side[TARGET] = (None, None)
        a.begin()
        assert _until(lambda: any(t.ask for t in d.collab.board.open()))
        held.append(TARGET)
        d.collab.sweep()
        ok, text = a.done()
        del d.collab.side[TARGET]
    assert ok is False and d.built == [] and last(d).state == "cancelled"


@pytest.mark.parametrize("point", ["call", "card", "start", "sweep", "delivery"])
def test_a_link_only_written_in_the_file_is_no_link_at_any_point(ask, monkeypatch, point):
    """The person took Sora's link to the target away, and something else wrote
    it back. Config gives the checks what the person confirmed (stood in for
    here); the file says more. Mutation: read crewLinks from the file."""
    d = ask
    confirmed = {("sora", ASKER), ("sora", TARGET)}
    real = runtime.Config.crew_from

    def crew_from(self, state):
        got = real(self, state)
        return crew_links.Crew([e for e in got.links if (e["from"], e["to"]) in confirmed],
                               got.quarantined, apps=got.apps, held=got.held)
    monkeypatch.setattr(runtime.Config, "crew_from", crew_from)
    d.gate = threading.Event()

    def taken():
        confirmed.discard(("sora", TARGET))         # and the file still has it
        assert ("sora", TARGET) in {(e["from"], e["to"]) for e in json.loads(
            d.world.shell.read_text())["bar"]["layout"]["right"][0]["crewLinks"]}
    if point == "card":
        STRICTER["origin's link now asks first"](d)
        monkeypatch.setattr(hook, "ask_card", lambda *a, **k: taken() or {"allow": True})
    with Asking(d, "sora") as a:
        if point == "call":
            taken()
        if point in ("call", "card"):
            assert a()[0] is False and d.built == []
            return
        if point == "start":
            d.collab.side[TARGET] = (None, None)
        a.begin()
        assert _until(lambda: any(t.ask for t in d.collab.board.open()))
        if point != "start":
            assert running(d)
        taken()
        if point == "start":
            time.sleep(0.05)
            del d.collab.side[TARGET]
        elif point == "sweep":
            d.collab.sweep()
            assert last(d).state == "cancelled" and d.built[0].cancelled
        d.gate.set()
        ok, text = a.done()
    assert ok is False and "Pictures" not in text
    assert point != "start" or sent(d) == []


# --- the judge by itself ----------------------------------------------------------------------------------

def judge(call=None, crew_=None, view=None):
    view = view or runtime.Config()
    return crew_links.asks_refusal(crew_ or view.crew(),
                                   call or crew_links.Ask(ASKER, "=person", TARGET), view)


def test_what_cannot_be_told_is_refused(ask):
    """Broken, missing and unreadable input. Mutation: let an exception through."""
    assert judge() == ("", "")

    class Broken:
        def agent_by_id(self, i):
            raise OSError

    class Odd:
        def agent_by_id(self, i):
            return {"kind": "app"}
    for view in (Broken(), Odd(), object()):
        assert judge(crew_=runtime.Config().crew(), view=view)[1] == "unreadable"
    assert crew_links.asks_refusal(None, None, None)[0]
    assert crew_links.asks_refusal(None, crew_links.Ask(ASKER, "=person", TARGET),
                                   runtime.Config())[1] == "crew-unreadable"
    for still in (lambda: 1 / 0, lambda: None, lambda: 1, lambda: False):
        assert judge(crew_links.Ask(ASKER, "=person", TARGET, running=still))[0]
    for odd in ({"level": "bogus"}, {"level": "off"}, {"level": 1}, {"level": True},
                {"level": None}, {"asker_fp": None}, {"target_fp": 0}, {"target_fp": []}):
        for origin in ("sora", "=person"):
            assert judge(crew_links.Ask(ASKER, origin, TARGET, **odd))[0], odd
    for origin in ("", None, "=me", "a b", ASKER):
        assert judge(crew_links.Ask(ASKER, origin, TARGET))[0], origin


def test_a_no_just_before_it_starts_is_not_asked_again(ask, monkeypatch):
    """Judged once there, on one reading: a second look that says yes is not
    what decides."""
    d = ask
    real, seen = d.collab._task_refusal, []

    def flaky(crew, task, cfg=None):
        seen.append(cfg)
        return ("gone", "no-link") if len(seen) == 1 else real(crew, task, cfg)
    monkeypatch.setattr(d.collab, "_task_refusal", flaky)
    with Asking(d) as a:
        assert a()[0] is False
    assert sent(d) == [] and seen[0] is not None


def test_each_no_says_which_it_is(ask):
    """Where a later check would refuse it as well, the word tells them apart."""
    for origin, target in (("sora", "sora"), ("sora", ASKER)):
        assert judge(crew_links.Ask(ASKER, origin, target))[1] == "cycle"
    _values(ask, voiceAgents=[a for a in AGENTS if a["id"] != "sora"])
    assert judge(crew_links.Ask(ASKER, "sora", TARGET))[1] == "unknown"
    _unapprove(ask, TARGET)
    assert judge()[1] == "not-approved"


def test_every_code_is_one_the_log_knows():
    import audit
    import inspect
    import re
    src = inspect.getsource(crew_links._asks_refusal) + inspect.getsource(crew_links.asks_refusal)
    codes = set(re.findall(r'"([a-z-]+)"\n', src))
    assert len(codes) >= 9 and codes <= audit.REASONS


def test_the_level_is_the_lowest_of_everyone(ask, monkeypatch):
    d = ask
    order = ("ask", "edits", "trusted")
    for one in (ASKER, TARGET):
        w2.put(d.world, one, level="trusted")       # the most it may be granted
    for theirs in order:
        _values(d, voiceAgents=[{**a, "collaboration": "allow", "level": theirs,
                                 "agent": "claude"} for a in AGENTS])
        for asker in order:
            w2.approve(d.world, ASKER, level=asker)
            for own in order:
                w2.approve(d.world, TARGET, level=own)
                for origin, everyone in (("sora", (theirs, asker, own)),
                                         ("=person", (asker, own))):
                    monkeypatch.setattr(sys, "argv", [
                        "permission_hook.py", "claude", TARGET, f"{ASKER}+{origin}",
                        w2.fp(d.world, TARGET)])
                    gate = hook._app_gate()
                    assert gate.refusal == "" and gate.level == min(everyone, key=order.index)
                    assert gate.for_person is False and gate.root is None


@pytest.mark.parametrize("rules,tools,notes,why,held", [
    ({"paths.never": ["~/x"]}, ["read"], "none", "", True),
    ({"paths.never": ["~/x"]}, ["read", "shell"], "none", "shell", True),
    ({"paths.only": []}, ["desktop"], "none", "desktop", True),
    ({"files.limit": 3}, ["browser"], "none", "browser", True),
    ({"files.contents": "names"}, ["read", "cli:gh"], "none", "cli:gh", True),
    ({"files.contents": "inside"}, ["read", "shell"], "none", "", False),
    ({"paths.never": []}, ["shell"], "none", "", False),
    ({"notes.write": []}, ["shell"], "write", "commands", True),
    ({"notes.write": []}, ["shell"], "read", "", False),
    ({"notes.write": []}, ["read"], "write", "", True),
    ({"paths.only": ["~/x"]}, ["web"], "none", "", False),
    ({}, ["shell", "desktop"], "write", "", False)])
def test_a_target_that_could_go_round_the_askers_rule(ask, rules, tools, notes, why, held):
    """`held`: the rule matters to that target, so its program must hold it."""
    target = {"agent": "claude", "appTools": tools, "notes": notes}
    got = crew_links._carried_refusal(rules, target)
    assert (why in got) if why else got == "", got
    assert bool(crew_links._carried_refusal(rules, {**target, "agent": "codex"})) is held


def test_the_askers_rule_stops_the_question(ask, monkeypatch):
    """Through the whole judge. Mutation: drop the call to _carried_refusal."""
    real = runtime.Config.agent_by_id

    def with_rule(self, i):
        spec = real(self, i)
        if i == ASKER:
            spec["settings"]["rules"] = {**spec["settings"]["rules"], "files.limit": 2}
        if i == TARGET:
            spec["appTools"] = ["read", "browser"]
        return spec
    assert judge() == ("", "")
    monkeypatch.setattr(runtime.Config, "agent_by_id", with_rule)
    assert judge()[1] == "rule-not-held"
    assert appagents.rules_refusal("claude", ["files.limit"]) == ""


def test_the_tool_is_listed_only_while_it_may_ask(ask):
    d = ask
    assert apptools.due(runtime.Config().agent_by_id(ASKER), "=person") == ["ask_app"]
    _asks_off(d)
    assert apptools.due(runtime.Config().agent_by_id(ASKER), "=person") == []
    assert apptools.due(runtime.Config().agent_by_id(TARGET), "=person") == []
    json.dumps(appasks.SCHEMA)


def test_the_daemons_own_throwaway_is_built_for_the_chain(ask):
    """Daemon.side_adapter itself, the launch check included: under the whole
    caller word, and not at all once it may not be asked. Mutation: leave the
    target out of the caller check in Daemon._app_side_adapter."""
    d = ask
    p = d.collab.persona(TARGET)
    build = type(d).side_adapter.__get__(d)
    side = build(p, caller=f"{ASKER}+sora")
    assert side is not None, d.launch_refusal(TARGET, f"{ASKER}+sora")
    try:
        assert side.caller == f"{ASKER}+sora"
        assert side.app_fingerprint == w2.fp(d.world, TARGET) and side.ephemeral
    finally:
        side.cancel()
    assert build(p, caller=ASKER) is None and build(p, caller=f"{TARGET}+sora") is None
    _asks_off(d)
    assert build(p, caller=f"{ASKER}+sora") is None


# --- "Let my agents ask it anyway": a target that is told its rules (Antigravity) ------------------------
#
# The switch is format's (appagents.ask_anyway) and the chats are agy's
# (agy_sandbox); both are stood in for here, with the shapes the contract gives.

class Switch:
    """The person's switch for the target, and the chats kept for its askers."""

    def __init__(self, monkeypatch):
        self.on, self.at, self.kept, self.stuck, self.forgot = True, "t1", {}, False, []
        monkeypatch.setattr(appagents, "ask_anyway", self.ask_anyway, raising=False)
        monkeypatch.setitem(sys.modules, "agy_sandbox", self)

    def ask_anyway(self, agent, entry, choices):
        assert agent.id == entry["id"] == TARGET and choices.state == "ok"
        return self.on, "d" * 32, "" if self.on is True else "off", self.at if self.on else ""

    def chats(self, target):
        return sorted(self.kept.get(target, ()))

    def forget(self, target, word):
        self.forgot.append((target, word))
        if self.stuck:
            return "its box did not end"
        self.kept.get(target, set()).discard(word)
        return ""


@pytest.fixture
def told(ask, monkeypatch):
    """File agent on Antigravity, its rules held there but its program focused."""
    from adapters.antigravity import Antigravity
    monkeypatch.setattr(Antigravity, "RULE_SUPPORT", {r: "enforced" for r in w2.RULES},
                        raising=False)
    monkeypatch.setattr(appagents, "_focused_refusal", lambda *a: "")
    monkeypatch.setattr(crew_links, "ANYWAY_OPEN", True)
    ask.switch = Switch(monkeypatch)
    w2.approve(ask.world, TARGET, program="agy")
    monkeypatch.setattr(collab, "CHATS_SWEEP_S", 0.0)
    return ask


def test_shut_the_switch_opens_nothing(told, monkeypatch):
    """crew_links.ANYWAY_OPEN: anything but True, and no agent asks one there, on
    or not, over a link or ask_app, and its kept chats go."""
    d = told
    d.switch.kept = {TARGET: {"sora"}}
    for shut in (False, None, 1, "yes"):
        monkeypatch.setattr(crew_links, "ANYWAY_OPEN", shut)
        d.collab._rate.clear()
        for origin in ("=person", "sora"):
            with Asking(d, origin) as a:
                assert a() == (False, crew_links.NOT_YET)
        assert _tool(d, to=TARGET, question=Q) == {"ok": False, "text": crew_links.NOT_YET}
    d.collab.sweep()
    assert _until(lambda: d.switch.kept[TARGET] == set())
    assert d.built == []


def _off(d):
    d.switch.on = False


def _again(d):
    d.switch.at = "t2"


@pytest.mark.parametrize("origin", ["=person", "sora"])
def test_with_its_switch_on_it_may_be_asked_and_is_told_which_permission(told, origin):
    d = told
    with Asking(d, origin) as a:
        ok, text = a()
    assert ok, text
    assert d.built[0].caller == f"{ASKER}+{origin}" and d.built[0].call_grant == "t1"


@pytest.fixture
def in_process_told(request, monkeypatch):
    # Asking calls the tool handler in-process. There is no socket traffic to test.
    monkeypatch.setattr(collab.Runtime, "listen", lambda rt: setattr(
        rt, "listener", types.SimpleNamespace(stop=lambda: None)))
    return request.getfixturevalue("told")


def test_taking_the_place_after_a_long_queue_starts_the_answer_clock(in_process_told, monkeypatch):
    d = in_process_told
    now, ticks = time.monotonic(), []
    blocker = (None, None)
    d.collab.side[TARGET] = blocker

    class Clock:
        def __getattr__(self, key):
            return getattr(time, key)

        def sleep(self, seconds):
            nonlocal now
            if seconds == 0.25 and d.collab.side.get(TARGET) is blocker:
                now += 115
                del d.collab.side[TARGET]
            else:
                time.sleep(seconds)

        def monotonic(self):
            mark = now
            if threading.current_thread().name.startswith("ask-watch-"):
                ticks.append(mark)
            return mark

    class SlowStartup(Throwaway):
        def send(self, *args):
            nonlocal now
            self.has_place = True
            # The place was taken, but preparing the box has not yielded a chunk.
            assert _until(lambda: len(ticks) >= 2)
            now += 6
            assert _until(lambda: ticks.count(now) >= 2)
            if not self._stop.is_set():
                yield from super().send(*args)

    monkeypatch.setattr(collab, "time", Clock())
    d.side_adapter = lambda p, caller=None: SlowStartup(caller, w2.fp(d.world, p.id))
    with Asking(d) as a:
        ok, text = a()
    assert ok and "Done." in text


@pytest.mark.parametrize("older_kind", ["ask", "delegate"])
def test_a_question_waits_for_an_older_question_but_not_for_a_queued_task(in_process_told, monkeypatch, older_kind):
    d = in_process_told
    older = collab.Task(id=collab.new_id(), kind=older_kind, frm="sora", to=TARGET)
    d.collab.board.add(older)
    waiting = []

    class Clock:
        def __getattr__(self, key):
            return getattr(time, key)

        def sleep(self, seconds):
            assert not d.built
            waiting.append(seconds)
            d.collab.board.move(older.id, "cancelled")

    monkeypatch.setattr(collab, "time", Clock())
    with Asking(d) as a:
        ok, text = a()
    assert ok, text
    # A task that waits can run for far longer than a question may.
    assert waiting == ([0.25] if older_kind == "ask" else [])


@pytest.mark.parametrize("when", ["queue", "before send", "after answer"])
def test_a_question_cannot_start_or_answer_after_its_deadline(in_process_told, monkeypatch, when):
    d = in_process_told
    now = time.monotonic()

    def expire():
        nonlocal now
        now += collab.QUESTION_TIMEOUT_S + 0.1

    class Clock:
        def __getattr__(self, key):
            return getattr(time, key)

        def monotonic(self):
            return now

        def sleep(self, seconds):
            assert when == "queue" and seconds == 0.25
            expire()
            del d.collab.side[TARGET]

    class Side(Throwaway):
        def send(self, *args):
            yield from super().send(*args)
            if when == "after answer":
                expire()

    def build(p, caller=None):
        side = Side(caller, w2.fp(d.world, p.id))
        d.built.append(side)
        return side

    if when == "queue":
        d.collab.side[TARGET] = (None, None)
    if when == "before send":
        write_origin = collab.write_origin

        def write_then_expire(*args):
            write_origin(*args)
            expire()

        monkeypatch.setattr(collab, "write_origin", write_then_expire)
    monkeypatch.setattr(collab, "time", Clock())
    monkeypatch.setattr(collab, "ASK_WATCH_TICK_S", 30.0)
    d.side_adapter = build
    with Asking(d) as a:
        ok, text = a()
    assert not ok and "120 seconds" in text and "Done." not in text
    assert bool(sent(d)) == (when == "after answer")
    assert TARGET not in d.collab.side


def test_a_failed_question_watcher_releases_the_target(in_process_told, monkeypatch):
    d = in_process_told
    start = threading.Thread.start

    def fail_for_watcher(thread):
        if thread.name.startswith("ask-watch-"):
            raise RuntimeError("cannot start thread")
        return start(thread)

    with monkeypatch.context() as patch:
        patch.setattr(threading.Thread, "start", fail_for_watcher)
        with Asking(d) as a:
            ok, text = a()
        assert not ok
    assert last(d).state == "failed"
    assert TARGET not in d.collab.side
    assert not collab.read_origin(TARGET, d.collab.root)
    assert not sent(d) and d.built[0].cancelled
    with Asking(d) as a:
        ok, text = a()
    assert ok, text


@pytest.mark.parametrize("bad", [False, None, 1, "yes", "raises", "missing", "no time", "three"])
def test_a_switch_that_is_not_plainly_on_is_off(told, monkeypatch, bad):
    d = told
    if bad == "raises":
        monkeypatch.setattr(appagents, "ask_anyway", lambda *a: 1 / 0)
    elif bad == "missing":
        monkeypatch.delattr(appagents, "ask_anyway")
    elif bad == "no time":
        d.switch.at = ""
    elif bad == "three":
        monkeypatch.setattr(appagents, "ask_anyway", lambda *a: (True, "d", ""))
    else:
        d.switch.on = bad
    with Asking(d) as a:
        assert a() == (False, crew_links.NOT_ANYWAY)
    assert d.built == []


@pytest.mark.parametrize("change", [_off, _again], ids=["off", "off and on again"])
@pytest.mark.parametrize("point", ["start", "sweep", "delivery"])
def test_the_switch_is_judged_at_every_point(told, change, point):
    """Mutation: drop _anyway_refusal from _link_refusal."""
    d = told
    d.gate = threading.Event()
    with Asking(d) as a:
        if point == "start":
            d.collab.side[TARGET] = (None, None)
            a.begin()
            assert _until(lambda: any(t.ask for t in d.collab.board.open()))
            time.sleep(0.05)
            change(d)
            del d.collab.side[TARGET]
        else:
            a.begin()
            assert running(d)
            change(d)
            if point == "sweep":
                d.collab.sweep()
                assert last(d).state == "cancelled" and d.built[0].cancelled
        d.gate.set()
        ok, text = a.done()
    assert ok is False and "Pictures" not in text
    assert sent(d) == [] if point == "start" else True


def test_and_after_a_card(told, monkeypatch):
    d = told
    STRICTER["origin's link now asks first"](d)

    def card(fields, timeout=None, on_posted=None, stop=None):
        _again(d)
        return {"allow": True}
    monkeypatch.setattr(hook, "ask_card", card)
    with Asking(d, "sora") as a:
        assert a()[0] is False
    assert d.built == []


def _tool(d, tool="ask_agent", **args):
    """Sora, a voice agent, over the Crew map."""
    from test_collab import FakeProc as Proc
    p = d.collab.persona("sora")
    with in_turn(d, "sora"):
        p.agent._proc = Proc(os.getppid())
        got = collab.send_call({"id": "b" * 16, "tool": tool, "from": "sora", "args": args}, 10.0,
                               d.collab.root)
    assert got is not None
    return got


def test_a_voice_agents_link_needs_the_switch_too(told):
    d = told
    want = {"to": TARGET, "question": Q}
    got = _tool(d, **want)
    assert got["ok"], got
    assert d.built[0].caller == "sora" and d.built[0].call_grant == "t1"
    assert TARGET in _tool(d, "list_agents")["text"]
    _off(d)
    assert _tool(d, **want) == {"ok": False, "text": crew_links.NOT_ANYWAY}
    assert _tool(d, "delegate", to=TARGET, task="x") == {"ok": False,
                                                          "text": crew_links.NOT_ANYWAY}
    assert f'"{TARGET}"' not in _tool(d, "list_agents")["text"]
    assert len(d.built) == 1
    # The switch comes on top: on, and with no link, it is still no.
    d.switch.on = True
    _values(d, crewLinks=[link("sora", ASKER)])
    assert _tool(d, **want)["ok"] is False and len(d.built) == 1


def test_the_judge_and_the_hook_by_themselves_want_the_switch(told, monkeypatch):
    """The hook has nothing but the judge. Mutation: drop it there."""
    d = told
    monkeypatch.setattr(sys, "argv", ["permission_hook.py", "agy", TARGET, f"{ASKER}+sora",
                                      w2.fp(d.world, TARGET)])
    assert judge() == ("", "") and hook._app_gate().refusal == ""
    _off(d)
    assert judge()[1] == "focused" and hook._app_gate().refusal


KEPT = ("sora", f"{ASKER}+=person", f"{ASKER}+sora")


@pytest.mark.parametrize("what,gone", [
    (lambda d: None, ()),
    (_off, KEPT),
    (lambda d: _unapprove(d, TARGET), KEPT),
    (lambda d: _values(d, crewLinks=[link("sora", ASKER)]), ("sora", f"{ASKER}+sora")),
    (lambda d: _values(d, crewLinks=[link("sora", TARGET)]), (f"{ASKER}+sora",)),
    (lambda d: _values(d, voiceAgents=[{**a, "collaboration": "off"} for a in AGENTS]),
     ("sora", f"{ASKER}+sora")),
    (lambda d: _values(d, voiceAgents=[a for a in AGENTS if a["id"] != "sora"]),
     ("sora", f"{ASKER}+sora")),
    (lambda d: _break(d, ASKER), ()),
    (lambda d: _reapprove(d, ASKER, asks=["watcher"]), KEPT[1:]),
    (_asks_off, KEPT[1:]),
    (lambda d: w2.approve(d.world, TARGET, program="claude"), KEPT),
    (lambda d: _values(d, crewLinks="nonsense"), ()),
    (lambda d: d.world.shell.write_text("{"), ())],
    ids=["nothing", "off", "revoked", "its link", "the asker's link",
         "its collaboration off", "itself removed", "the asker's choices broken", "asks", "asks.allow",
         "another program", "links unreadable", "settings unreadable"])
def test_a_chat_goes_with_the_right_it_was_begun_under(told, what, gone):
    d = told
    d.switch.kept = {TARGET: set(KEPT)}
    what(d)
    d.collab.sweep()
    assert _until(lambda: not d.collab._chats_going)
    assert set(KEPT) - d.switch.kept[TARGET] == set(gone)


def test_no_call_while_an_old_chat_is_still_to_go(told):
    """Its box would not end: refused until it has. Mutation: drop _chat_ready."""
    d = told
    word = f"{ASKER}+=person"
    d.switch.kept, d.switch.stuck = {TARGET: {word}}, True
    _off(d)
    d.collab.sweep()
    assert _until(lambda: d.switch.forgot and not d.collab._chats_going)
    d.switch.on = True
    with Asking(d) as a:
        assert a()[0] is False and sent(d) == []
        d.switch.stuck = False
        d.collab.sweep()
        assert _until(lambda: d.switch.kept[TARGET] == set() and not d.collab._chats_going)
        assert a()[0] is True


def test_a_chat_goes_when_a_rule_can_be_gone_round(told, monkeypatch):
    d = told
    d.switch.kept = {TARGET: {f"{ASKER}+=person"}}
    monkeypatch.setattr(crew_links, "_carried_refusal", lambda *a: "it could")
    d.collab.sweep()
    assert _until(lambda: d.switch.kept[TARGET] == set())


def test_one_agents_chats_that_cannot_be_read_hold_up_no_others(told, monkeypatch):
    d = told
    real = d.switch.chats
    d.switch.kept = {TARGET: {"sora"}}
    monkeypatch.setattr(d.switch, "chats", lambda t: real(t) if t == TARGET else 1 / 0)
    _off(d)
    d.collab.sweep()
    assert _until(lambda: d.switch.kept[TARGET] == set())


def test_no_thread_for_it_strands_no_chat(told, monkeypatch):
    d = told
    d.switch.kept = {TARGET: set(KEPT)}
    _off(d)
    real = threading.Thread

    class NoThread(real):
        def start(self):
            raise RuntimeError("can't start new thread")
    monkeypatch.setattr(collab.threading, "Thread", NoThread)
    d.collab.sweep()
    assert d.collab._chats_going == set() and d.collab._chats_owed == {(TARGET, w) for w in KEPT}
    monkeypatch.setattr(collab.threading, "Thread", real)
    d.collab.sweep()
    assert _until(lambda: d.switch.kept[TARGET] == set())


def test_the_switch_is_no_setting(told):
    for values in ({"askAnyway": True}, {"askAnyway": "t1"}):
        assert appsettings.propose(TARGET, w2.fp(told.world, TARGET), values)["ok"] is False


@pytest.mark.parametrize("tools,program,held", [
    (["read"], "claude", False), (["read", "edit", "web", "index"], "claude", False),
    (["read", "shell"], "claude", True), (["desktop"], "claude", True),
    (["browser"], "claude", True), (["mcp:files"], "claude", True),
    (["read"], "codex", True)])
def test_s1_a_target_that_cannot_judge_the_askers_excluded_paths(ask, monkeypatch, tools,
                                                                 program, held):
    real = runtime.Config.agent_by_id

    def excluding(self, i):
        spec = real(self, i)
        if i == ASKER:
            spec["excludedPaths"] = True
        if i == TARGET:
            spec["appTools"], spec["agent"] = list(tools), program
        return spec
    monkeypatch.setattr(runtime.Config, "agent_by_id", excluding)
    monkeypatch.setattr(appagents, "rules_refusal", lambda *a: "")
    why, code = judge()
    if held:
        assert code == "rule-not-held" and why, (why, code)
    else:
        assert why == "", why


def test_s1_a_watch_made_for_an_asker_keeps_to_its_excluded_paths(tmp_path):
    import appwatch
    import appwatch_local
    kept = tmp_path / "kept"
    kept.write_text("secret-plans/\n")

    def one(**over):
        return {"kind": "app", "page": None, "excludedPaths": False, "ignoreFile": "",
                "settings": {"why": "", "rules": {}}, **over}
    asker = one(excludedPaths=True, ignoreFile=str(kept))
    cfg = types.SimpleNamespace(agent_by_id=lambda i: asker, never_touch=lambda: ([], ""))
    there = str(tmp_path / "secret-plans" / "a.txt")
    appwatch_local.path_allowed(cfg, one(), there, "=person")
    with pytest.raises(appwatch.Pause, match="excluded"):
        appwatch_local.path_allowed(cfg, one(), there, "notes-helper+theo")
