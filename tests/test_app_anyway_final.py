"""An application agent on Antigravity asked by others: what the final rules
review found (2026-12-29, its A1 to A7). Each was red before its fix."""
from __future__ import annotations

import types

import pytest

import adapters.antigravity
import agy_sandbox
import cards
import collab
import focused
import paths
import permission_hook
import runtime
import test_app_anyway
from adapters.antigravity import Antigravity
from adapters.base import Chunk
from test_app_anyway import (ASKER, QS, WEB, _behind_the_person, _no_switch, agy,  # noqa: F401
                             allow, quiet, waiting)
from test_app_asks import Asking, _tool, _values, ask, link  # noqa: F401
from test_collab import _release, _until, agents, crew  # noqa: F401

GONE = {
    "link": lambda d: _values(d, crewLinks=[link("sora", ASKER)]),
    "quarantine": lambda d: _values(d, crewQuarantine=[WEB]),
    "off": _no_switch,
    "off and on": lambda d: allow(d, "2026-12-28T11:00:00.000Z"),
    "links unreadable": lambda d: _values(d, crewLinks="broken"),
}


# --- A1: the right, judged before the box and before anything is saved -----------------------

def _then(monkeypatch, change):
    """Its turn ends well, and `change` is made just before it does."""
    def acp(self, text, session_id):
        yield Chunk(session_id="s1")
        yield Chunk(text="Done.")
        change()
        yield Chunk(done=True)
    monkeypatch.setattr(Antigravity, "_send_acp", acp)


@pytest.mark.parametrize("swept", [False, True])
@pytest.mark.parametrize("what", [None, *GONE])
def test_a1_nothing_is_saved_once_the_right_to_ask_is_gone(agy, monkeypatch, what, swept):
    d = agy

    def change():
        if what:
            GONE[what](d)
        if swept:
            d.collab.sweep()
    _then(monkeypatch, change)
    got = _tool(d, **QS)
    assert got["ok"] is (what is None), got
    assert ("collect" in d.boxes[0].log) is (what is None)


@pytest.mark.parametrize("what", [None, *GONE])
def test_a1_a_task_saves_nothing_either(agy, monkeypatch, what):
    d = agy
    _then(monkeypatch, lambda: GONE[what](d) if what else None)
    assert _tool(d, "delegate", to=WEB, task="x")["ok"]
    _release(d)
    task = next(t for t in d.collab.board.snapshot() if t.kind == "delegate")
    assert _until(lambda: task.state in collab.DONE)
    assert ("collect" in d.boxes[0].log) is (what is None), task.reason
    assert task.state == ("completed" if what is None else "cancelled"), task.reason


@pytest.mark.parametrize("what", GONE)
def test_a1_no_box_is_made_for_one_that_lost_its_right_while_it_waited(agy, what):
    d = agy
    mine = _behind_the_person(d)
    with Asking(d, "sora") as a:
        a.begin(**QS)
        waiting(d)
        GONE[what](d)
        mine.release()
        ok, text = a.done()
    assert ok is False and d.boxes == [] and d.told == {}, text


@pytest.mark.parametrize("judge", [None, lambda: None, lambda: True, lambda: 1 / 0])
def test_a1_what_cannot_be_judged_is_refused(judge):
    a = Antigravity(level="ask", named=WEB)
    a.caller, a.call_judge = "sora", judge
    assert a._call_refusal()
    a.caller = "=person"
    assert a._call_refusal() == ""


# --- A2: what it did, for the page alone -------------------------------------------------------

def test_a2_what_it_did_is_for_the_page_only(agy):
    assert focused.record(WEB, [{"at": 1, "tool": "web", "name": "search_web", "what": "made-up query",
                                 "said": True, "how": "done", "outside": ""}], words=True)

    def did(page):
        return next(a for a in runtime.Config().app_report(page)["agents"] if a["id"] == WEB)["did"]
    assert did(False) == [] and [x["what"] for x in did(True)] == ["made-up query"]


@pytest.mark.parametrize("tool, args", [
    ("Read", {"file_path": "{f}"}), ("Edit", {"file_path": "{f}", "old_string": "a", "new_string": "b"}),
    ("Grep", {"pattern": "x", "path": "{d}"}), ("Bash", {"command": "cat {f}"}),
    ("Bash", {"command": "cd {d} && cat *.json"})])
@pytest.mark.parametrize("level", ["ask", "edits", "trusted"])
def test_a2_a_voice_agent_that_opens_it_puts_up_a_card(agy, monkeypatch, tool, args, level):
    d = agy
    focused.record(WEB, [{"at": 1, "tool": "web", "name": "s", "what": "q", "said": True,
                          "how": "done", "outside": ""}], words=True)
    folder = paths.DATA_DIR / "app-activity"
    monkeypatch.setattr(permission_hook, "DATA_DIR", paths.DATA_DIR)
    args = {k: v.format(f=folder / f"{WEB}.json", d=folder) for k, v in args.items()}
    store, why = permission_hook.private_store_check(tool, args, str(d.world.tmp))
    assert store == "app-activity" and "what your application agents did" in why
    asked = []
    monkeypatch.setattr(permission_hook, "ask_card",
                        lambda card, **k: asked.append(card) or {"allow": False})
    monkeypatch.setattr("sys.argv", ["permission_hook.py", "claude", "sora"])
    monkeypatch.setattr(permission_hook, "_level", lambda *a, **k: level, raising=False)
    got = permission_hook.decide(tool, args)
    assert got[0] == "deny" and (asked or got[1] == permission_hook.SEARCH_SAID), got


# --- A4: a card says who asked, and a yes is judged again ------------------------------------------

CALL = {"options": [{"kind": "allow_once", "optionId": "yes"}, {"kind": "reject_once", "optionId": "no"}],
        "toolCall": {"name": "run_command", "kind": "execute", "rawInput": {"CommandLine": "echo hi"}}}


@pytest.mark.parametrize("what", [None, *GONE])
def test_a4_a_card_names_the_asker_and_its_yes_is_judged_again(agy, monkeypatch, what):
    d, cards_up, said = agy, [], []

    def card(fields, stop=None):
        cards_up.append(cards.clean_fields(fields))
        if what:
            GONE[what](d)
        return {"allow": True}
    monkeypatch.setattr(permission_hook, "ask_card", card)

    def acp(self, text, session_id):
        yield Chunk(session_id="s1")
        said.append(self._permission(CALL, types.SimpleNamespace(poll=lambda: None),
                                     types.SimpleNamespace(poke=lambda: None),
                                     {"denied": [], "heard": True}))
        assert self._focus is not None
        yield Chunk(text="Done.")
        yield Chunk(done=True)
    monkeypatch.setattr(Antigravity, "_send_acp", acp)
    _tool(d, **QS)
    assert cards_up[0]["caller"] == "sora" and "Sora" in cards_up[0]["chain"]
    assert said[0]["outcome"]["optionId"] == ("yes" if what is None else "no")


def test_a4_a_voice_agents_card_names_nobody():
    a = Antigravity(level="ask", named="sora")
    a.caller = "theo"
    assert a._card(CALL["toolCall"])["caller"] == ""


# --- A5: a chat ends with a quarantine, however short ----------------------------------------------------

@pytest.mark.parametrize("who", [WEB, "sora"])
@pytest.mark.parametrize("how", ["set and lifted at once", "the links unreadable", "the chats unlisted"])
def test_a5_no_chat_outlives_a_quarantine(agy, monkeypatch, how, who):
    d = agy
    assert "answer 1" in _tool(d, **QS)["text"]
    quiet(d)
    monkeypatch.setattr(collab, "CHATS_SWEEP_S", 30.0)          # no other look comes in time
    d.collab._chats_next = 0
    d.collab.sweep()
    links, chats = d.world.values["crewLinks"], agy_sandbox.chats
    if how == "the links unreadable":
        _values(d, crewLinks="broken")
    if how == "the chats unlisted":
        monkeypatch.setattr(agy_sandbox, "chats", lambda *_: 1 / 0)
    _values(d, crewQuarantine=[who])
    d.collab.sweep()
    _values(d, crewQuarantine=[], crewLinks=links)

    def again():
        d.cfg = runtime.Config()
        d.collab._rate.clear()
        return _tool(d, **QS)
    if how == "the chats unlisted":
        assert again()["ok"] is False
        monkeypatch.setattr(agy_sandbox, "chats", chats)
    d.collab.sweep()
    assert _until(lambda: agy_sandbox.chats(WEB) == [])
    d.collab.sweep()
    quiet(d)
    assert "answer 1" in again()["text"]


# --- A7: what was not saved, to an agent ------------------------------------------------------------------

def test_a7_an_asker_is_not_told_which_file_was_not_saved_or_why(agy, monkeypatch):
    d = agy
    why = "“/home/x/Pictures/private/a.png”: a file with that name is there already"
    monkeypatch.setattr(test_app_anyway.Box, "collect", lambda self: ([], [why, why], []))
    got = _tool(d, **QS)
    assert got["ok"] and adapters.antigravity.NOT_ALL_SAVED in got["text"], got
    assert "private" not in got["text"] and "already" not in got["text"] and "more" not in got["text"]
    said = "".join(c.text or "" for c in adapters.antigravity._saved(d.boxes[0]))
    assert why in said and "1 more" in said, "the person is told"
