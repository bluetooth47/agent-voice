"""Asking an agent on Antigravity, with "Hold and show" as it really is
(hold.py): the switch counts only when it was turned on at the settings page,
with that agent's own warning, and one agent's says nothing of another's.

The world is test_app_anyway's, with a second agent there (Visualizer). It is
built as any test's is; then hold's own functions are put back, and the person
confirms what there is, which never confirms a switch.
"""
from __future__ import annotations

import json
import os
import secrets
import threading

import pytest

import app2help as w2
import appagents
import collab
import crew_links
import hold
import holdhelp
import runtime
from adapters.antigravity import Antigravity
from crew import Persona
from test_app_anyway import AT, QS, WEB, agy, quiet  # noqa: F401
from test_app_asks import ASKER, Asking, _tool, ask, link  # noqa: F401
from test_collab import (FakeProc, SlowAgent, _release, _until, agents, crew,  # noqa: F401
                         in_turn)

#: Before conftest stands in for them.
REAL = {k: getattr(hold, k) for k in ("counting", "judge", "unconfirmed", "waits")}
DRAW = "visualizer"


@pytest.fixture
def held(agy, monkeypatch):  # noqa: F811
    d, w = agy, agy.world
    w2.ready(w, DRAW)
    w2.approve(w, DRAW, program="agy", level="ask")
    w2.approve(w, WEB, program="agy", level="ask")          # no switch on anything
    monkeypatch.setattr(hold, "_arriving", {})
    monkeypatch.setattr(hold, "_said_yes", {})
    spec = runtime.Config().agent_by_id(DRAW)
    for k, v in REAL.items():
        monkeypatch.setattr(hold, k, v)
    w2.write(w, crewLinks=[link(a, b) for a in ("sora", "hazel") for b in (ASKER, WEB, DRAW)])
    assert holdhelp.confirm()["ok"] and holdhelp.waiting() == []
    p = d.crew[DRAW] = Persona(spec["name"], spec)
    p.agent = SlowAgent()
    p.agent.name, p.agent.level = "agy", "ask"
    p.agent.caller, p.agent.app_fingerprint = "=person", spec["fingerprint"]
    d.cfg = runtime.Config()
    return d


def yes(d, agent, at=AT):
    """What the page would write for a yes to the warning on screen now."""
    e = next(x for x in d.world.values["appAgentApprovals"] if x["id"] == agent)
    digest = appagents.ask_anyway(w2.agent_now(d.world, agent), e,
                                  w2.choices(d.world, agent))[1]
    assert digest
    return {"digest": digest, "at": at}


def with_switch(d, agent, value):
    return [{**e, "askAnyway": value} if e["id"] == agent else e
            for e in d.world.values["appAgentApprovals"]]


def on(d, agent, at=AT):
    """The switch, turned on at the page: announced, then written."""
    holdhelp.save(d.world, appAgentApprovals=with_switch(d, agent, yes(d, agent, at)))
    d.cfg = runtime.Config()            # as the daemon's poll has it


def may(d, agent):
    d.collab._rate.clear()
    d.cfg = runtime.Config()
    got = _tool(d, to=agent, question="hello")
    return got["ok"], got["text"]


def test_turned_on_at_the_page_it_opens_that_agent_and_no_other(held):
    d = held
    assert may(d, WEB) == may(d, DRAW) == (False, crew_links.NOT_ANYWAY)
    on(d, WEB)
    assert may(d, WEB)[0] is True
    assert may(d, DRAW) == (False, crew_links.NOT_ANYWAY)
    # One agent's yes, given for another, is a yes to nothing.
    holdhelp.save(d.world, appAgentApprovals=with_switch(d, DRAW, yes(d, WEB)))
    assert may(d, DRAW) == (False, crew_links.NOT_ANYWAY)
    on(d, DRAW)
    assert may(d, DRAW)[0] is True and may(d, WEB)[0] is True
    assert {b.place.agent_id for b in d.boxes} == {WEB, DRAW}


@pytest.mark.parametrize("asker", ["sora", f"{ASKER}+=person", f"{ASKER}+sora"])
def test_turned_on_anywhere_else_it_waits_for_the_person(held, asker):
    """Written straight into the settings, with the very digest the page would
    write: off, also after everything the list shows was confirmed. Mutation:
    drop _confirmed from ask_anyway."""
    d = held
    w2.write(d.world, appAgentApprovals=with_switch(d, WEB, yes(d, WEB)))
    for _ in range(2):
        d.collab._rate.clear()
        d.cfg = runtime.Config()
        if asker == "sora":
            assert may(d, WEB) == (False, crew_links.NOT_ANYWAY)
        else:
            with Asking(d, asker.partition("+")[2]) as a:
                assert a(**QS) == (False, crew_links.NOT_ANYWAY)
        got = runtime.app_launch_check(WEB, w2.fp(d.world, WEB), asker, Antigravity)
        assert got.why and got.code == ("focused" if asker == "sora" else "not-current")
        assert [r["label"] for r in holdhelp.waiting()] == ["Your agents may ask it"]
        assert holdhelp.confirm()["ok"]
    assert d.boxes == []
    # The person's own turn with it goes on all the while.
    assert runtime.app_launch_check(WEB, w2.fp(d.world, WEB), "=person", Antigravity).why == ""


def test_a_yes_given_again_with_another_time_is_not_the_persons(held):
    """On, and then the time moved by something else: that is another yes."""
    d = held
    on(d, WEB)
    assert may(d, WEB)[0] is True
    w2.write(d.world, appAgentApprovals=with_switch(
        d, WEB, yes(d, WEB, "2026-12-28T11:00:00.000Z")))
    assert may(d, WEB) == (False, crew_links.NOT_ANYWAY)


def test_a_link_written_behind_the_page_opens_nothing_either(held):
    d = held
    holdhelp.save(d.world, crewLinks=[link("hazel", WEB)])
    on(d, WEB)
    w2.write(d.world, crewLinks=[link("hazel", WEB), link("sora", WEB)])
    ok, text = may(d, WEB)
    assert ok is False and text != crew_links.NOT_ANYWAY and d.boxes == []


@pytest.mark.parametrize("how", ["gone", "broken", "another shape", "unreadable"])
def test_with_no_record_to_read_nobody_asks(held, how):
    d = held
    on(d, WEB)
    assert may(d, WEB)[0] is True
    from paths import DATA_DIR
    (at,) = list(DATA_DIR.rglob("record.json"))
    if how == "gone":
        at.unlink()
    elif how == "broken":
        at.write_text("{")
    elif how == "another shape":
        at.write_text(json.dumps({"version": 1, "agents": []}))
    else:
        at.chmod(0)
    try:
        n = len(d.boxes)
        assert may(d, WEB)[0] is False and len(d.boxes) == n
        got = runtime.app_launch_check(WEB, w2.fp(d.world, WEB), "sora", Antigravity)
        assert got.why
    finally:
        if at.exists():
            at.chmod(0o600)


def test_turned_off_by_anyone_it_is_off_at_once(held):
    """Taking away needs nobody's yes: the one that runs is ended, and a second
    asker that waited is refused."""
    d = held
    on(d, WEB)
    d.gate = threading.Event()
    box = []
    one = threading.Thread(target=lambda: box.append(_tool(d, **QS)), daemon=True)
    one.start()
    assert _until(lambda: d.told)
    with Asking(d) as a:
        a.begin(**QS)
        assert _until(lambda: any(t.ask for t in d.collab.board.open()))
        w2.write(d.world, appAgentApprovals=with_switch(d, WEB, None))
        d.collab.sweep()
        ok, text = a.done()
    one.join(5)
    assert ok is False and box[0]["ok"] is False and "answer" not in box[0]["text"]
    assert len(d.boxes) == 1
    quiet(d)


def test_two_askers_two_chats_one_at_a_time_and_two_agents_side_by_side(held):
    d = held
    on(d, WEB)
    on(d, DRAW)
    d.gate = threading.Event()
    got = {}

    def sora(name, tool, args):
        got[name] = collab.send_call({"id": secrets.token_hex(8), "tool": tool, "from": "sora",
                                      "args": args}, 20.0, d.collab.root)
    with in_turn(d, "sora") as p, Asking(d) as a:
        p.agent._proc = FakeProc(os.getppid())
        one = threading.Thread(target=sora, args=("web", "ask_agent", QS), daemon=True)
        one.start()
        assert _until(lambda: len(d.told) == 1)
        a.begin(**QS)
        sora("draw", "delegate", {"to": DRAW, "task": "a chart"})
        _release(d)
        assert _until(lambda: len(d.told) == 2), "the other agent starts beside it"
        assert [b.place.agent_id for b in d.boxes] == [WEB, DRAW], "and this one waits"
        d.gate.set()
        ok, text = a.done()
        assert ok, text
        one.join(20)
    assert got["web"]["ok"] and got["draw"]["ok"], got
    web = [b for b in d.boxes if b.place.agent_id == WEB]
    assert [b.place.asker for b in web] == ["sora", f"{ASKER}+=person"]
    assert web[0].chat.folder != web[1].chat.folder and len(d.told) == 3


def test_a_level_confirmed_from_the_list_leaves_the_switch_off_for_good(held):
    """The final rules review's A6 (2026-12-29). Mutation: "level" out of `stays`
    in hold._held_now, and it is on again once the level goes back."""
    d = held

    def level(value):
        w2.write(d.world, appAgentApprovals=[{**e, "level": value} if e["id"] == WEB else e
                                             for e in d.world.values["appAgentApprovals"]])
    on(d, WEB)
    assert may(d, WEB)[0] is True
    level("trusted")
    assert holdhelp.confirm(f"app:{WEB}")["ok"]
    assert "askAnyway" not in hold.load()["agents"][WEB]["entry"]
    level("ask")
    assert may(d, WEB) == (False, crew_links.NOT_ANYWAY)
    on(d, WEB, "2026-12-29T10:00:00.000Z")
    assert may(d, WEB)[0] is True, "a new yes at the page turns it on"
