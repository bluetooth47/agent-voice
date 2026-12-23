"""Another agent reaching an application agent: the link at four points,
the fingerprint with it, the sweep, and no chains, in the daemon (E4b2a;
G1 items 9, 10, 15 with amendment 2, 16, 17 and 22 row 33).

What has to hold:

- every way one agent reaches another, into an application agent: a
  question runs on a throwaway adapter built under the caller's id as its
  caller word and the approval it was asked under, never on the agent's own
  process (the person's); a task is refused with the reason, never run on
  that process (until E4b2b gives it a fresh session); a pass or a message
  is refused with crew_links.application_line, from an agent, from the
  person by voice and from the command line;
- who may ask is the Crew map link alone, judged at the request, after the
  card, when queued work starts and when the answer is delivered, and the
  fingerprint is made again from the files at each of those points;
- the sweep refuses queued work, cancels running work and lets go of the
  warm process when the link is deleted, the approval revoked or the
  instructions file edited -- and notices an edit approved again between
  two polls, which moves no settings stamp and leaves the crew it caches
  the same;
- a link set to ask first puts the card up;
- an application agent starts nothing: a crew or chat call from any of its
  processes is refused in the daemon;
- a called session leaves no saved chat.

The harness is E4b1's: test_collab's crew with the web agent example
approved in a scratch folder (test_collab_app_advertise.app).
"""
from __future__ import annotations

import io
import threading
import time

import pytest

import collab
import crew_links
import permission_hook
from test_collab import (CALL_MARK, PIDS, SideAgent, SlowAgent, _card, _release,  # noqa: F401
                         _theo_chat, _until, act, agents, call, crew, in_turn, level,
                         refused_code)
from test_collab_app_advertise import APP, app, approve, link  # noqa: F401

LINE = crew_links.application_line("Web agent")


def side_maker(d, text="An answer.", wait=None, fp=None):
    """Daemon.side_adapter as it builds an application agent's throwaway:
    under the caller it is told and the fingerprint it was approved under
    (`fp` stands in for a maker that would build it under another one).
    Records what it was asked for."""
    asked = []

    def side_adapter(p, caller=None):
        a = SideAgent([text], wait=wait)
        a.name = "claude"
        a.caller = caller
        a.app_fingerprint = fp if fp is not None else (p.spec or {}).get("fingerprint", "")
        asked.append((p.id, caller, a))
        d.sides.append((p.id, a))
        return a
    d.side_adapter = side_adapter
    return asked


def ask_in_thread(d, frm="main"):
    """`frm` asks the web agent on a thread of its own: (thread, box), the
    tool's answer in box[0] once it returns."""
    box = []
    ready = threading.Event()

    def run():
        with in_turn(d, frm):
            ready.set()
            box.append(call(d, frm, "ask_agent", {"to": APP, "question": f"q {CALL_MARK}"},
                            wait=20.0))
    t = threading.Thread(target=run, daemon=True)
    t.start()
    ready.wait(5)
    return t, box


def the_ask(d):
    return next(t for t in reversed(d.collab.board.snapshot()) if t.kind == "ask")


# --- every way in ------------------------------------------------------------------------

class TestWaysIn:
    def test_a_question_reaches_the_guard_under_the_callers_id(self, app):
        """The caller word of the throwaway is the asking agent's id, and
        its approval the one the question was asked under (G1 items 9, 15).
        Mutation: `maker(target)` in `_side_for` (no caller) and nothing is
        asked; `caller="main"` there and Sora's question is refused."""
        d = app
        link(d)
        link(d, "sora", APP, ("ask",))
        level(d, "sora", "allow")
        asked = side_maker(d)
        got = act(d, "main", APP, "ask_agent")
        assert got["ok"], got
        got = act(d, "sora", APP, "ask_agent")
        assert got["ok"], got
        assert [(who, caller) for who, caller, _ in asked] == [(APP, "main"), (APP, "sora")]
        fp = d.app.agent.fingerprint
        assert all(a.app_fingerprint == fp for _, _, a in asked)
        assert the_ask(d).fp == fp
        # Never the agent's own process, which is the person's.
        assert d.app.persona.agent.sent == []

    def test_a_throwaway_under_another_word_or_approval_is_never_asked(self, app):
        """Mutation: drop the `_side_is_for` check in `_ask` and both are asked."""
        d = app
        link(d)
        for fp in ("0" * 64, ""):
            asked = side_maker(d, fp=fp)
            got = act(d, "main", APP, "ask_agent")
            assert not got["ok"] and "couldn't start" in got["text"], got
            assert asked and asked[-1][2].sent == [] and asked[-1][2].cancelled
        def wrong_caller(p, caller=None):
            a = SideAgent(["x"])
            a.caller, a.app_fingerprint = "sora", (p.spec or {}).get("fingerprint", "")
            d.sides.append((p.id, a))
            return a
        d.side_adapter = wrong_caller
        got = act(d, "main", APP, "ask_agent")
        assert not got["ok"] and d.sides[-1][1].sent == []

    def test_a_maker_that_takes_no_caller_never_builds_one(self, app):
        d = app
        link(d)
        built = []
        d.side_adapter = lambda p: built.append(p) or SideAgent(["x"])
        got = act(d, "main", APP, "ask_agent")
        assert not got["ok"] and built == []

    def test_a_task_never_runs_on_its_own_process(self, app):
        """G1 item 15's drafted test: the warm persona is the person's; a
        delegate runs on a new adapter built under the caller's id and the
        approval it was asked under (E4b2b), and the persona's session is
        untouched. The rest of its lifecycle is test_collab_app_delegate."""
        d = app
        link(d)
        p = d.app.persona
        p.session_id = "person-session"
        asked = side_maker(d)
        got = act(d, "main", APP, "delegate", report_back=True)
        assert got["ok"], got
        _release(d)
        assert _until(lambda: asked and asked[0][2].sent)
        assert [(who, caller) for who, caller, _ in asked] == [(APP, "main")]
        assert asked[0][2].app_fingerprint == d.app.agent.fingerprint
        assert [sid for _text, sid in asked[0][2].sent] == [None], "a fresh session"
        assert p.session_id == "person-session" and p.agent.sent == []
        assert not [e for e in d.events if e[0] == "dispatch" and e[1] == APP]

    def test_a_task_that_reaches_the_queue_anyway_never_starts_there(self, app):
        """The backstop in `start`: whatever queued it. Mutation: drop it and
        the web agent's own process is dispatched."""
        d = app
        link(d)
        t = collab.Task(id="d" * 16, kind="delegate", frm="main", to=APP, chain=["main"],
                        entry="agent", frm_label="Theo", to_label="Web agent",
                        level="allow", fp=d.app.agent.fingerprint, request="do it")
        d.collab.board.add(t)
        d.collab.tick()
        assert t.state == "refused" and "its own conversation is the person's" in t.reason
        assert not [e for e in d.events if e[0] == "dispatch" and e[1] == APP]

    @pytest.mark.parametrize("tool", ["pass_conversation", "message_agent"])
    def test_a_pass_or_a_message_from_an_agent_gets_the_sentence(self, app, tool):
        d = app
        link(d, allow=("ask", "delegate", "message", "pass"))     # as if hand-written
        got = act(d, "main", APP, tool)
        assert not got["ok"] and got["text"] == LINE, got
        assert refused_code(d) == "no-link"

    def test_a_pass_from_the_person_gets_the_sentence(self, app):
        """G1 item 22 row 33. Mutation: drop `app_label` from `check` and
        the pass is filed."""
        d = app
        _theo_chat(d)
        t = d.collab.pass_conversation(d._main, APP, entry="sheet", brief="b", host="")
        assert t.state == "refused" and t.reason == LINE
        assert d.collab.find("web agent") == APP, "named, so the refusal can say why"
        assert not [e for e in d.events if e[0] in ("share", "dispatch")]

    def test_a_pass_from_the_command_line_gets_the_sentence(self, app, tmp_path):
        d = app
        err = io.StringIO()
        root = tmp_path / "requests"
        assert collab.cli_pass([APP], None, err, cfg=d.cfg, root=root) == 1
        assert LINE in err.getvalue()
        assert not root.exists() or not list(root.glob("**/*")), "no request filed"

    def test_a_waiting_one_is_refused_too(self, app):
        d = app
        link(d)
        with open(d.app.root / APP / "instructions.md", "a") as f:
            f.write("\nedited\n")
        # Its id: a waiting manifest's name is no agent's label yet.
        assert d.collab.refusal(APP, "main") == crew_links.application_line(APP)
        asked = side_maker(d)
        got = act(d, "main", APP, "ask_agent")
        # Named by nobody while it waits (it is not approved now): the
        # stricter answer, and no more said about it.
        assert not got["ok"] and refused_code(d) in ("unknown", "no-link") and asked == []


def test_the_persons_own_turn_does_not_hold_a_question_up(app):
    """Amendment 2b: separate processes. Mutation: `target.busy` alone in
    `_ask`'s free check and the question waits out its time."""
    d = app
    link(d)
    asked = side_maker(d)
    gate = threading.Event()
    p = d.app.persona
    p.thread = threading.Thread(target=gate.wait, daemon=True)
    p.thread.start()
    try:
        assert p.busy
        got = act(d, "main", APP, "ask_agent")
        assert got["ok"] and asked, got
    finally:
        gate.set()
        p.thread.join(2)


def test_a_second_question_waits_for_the_one_turn_at_a_time(app):
    """One agent turn at a time per application agent, whoever asks."""
    d = app
    link(d)
    asked = side_maker(d)
    d.collab.side[APP] = (collab.Task(id="e" * 16, kind="ask", frm="sora", to=APP), None)
    t, box = ask_in_thread(d)
    assert _until(lambda: any(x.kind == "ask" and x.state == "pending" and x.frm == "main"
                              for x in d.collab.board.snapshot()))
    time.sleep(0.3)
    assert asked == [], "waiting"
    del d.collab.side[APP]
    t.join(10)
    assert box and box[0]["ok"] and asked, box


# --- ask first ---------------------------------------------------------------------------

def test_a_link_set_to_ask_first_puts_the_card_up(app, monkeypatch):
    d = app
    link(d, ask_first=True)
    asked = side_maker(d)
    monkeypatch.setattr(permission_hook, "ask_card", _card(d, {"allow": True}))
    got = act(d, "main", APP, "ask_agent")
    assert got["ok"], got
    assert len(d.cards) == 1 and d.cards[0]["input"]["to"] == APP
    assert d.cards[0]["tool"] == "mcp__agentvoice-crew__ask_agent"
    assert asked and asked[0][1] == "main", "asked only after the card"


def test_an_edit_while_the_card_is_up_refuses_it(app, monkeypatch):
    """After any approval, the fingerprint again. Mutation: drop the
    `_fp_refusal` after the second `_guard` in `_act` and it is asked."""
    d = app
    link(d, ask_first=True)
    asked = side_maker(d)

    def card(fields, timeout=None, on_posted=None, stop=None):
        with open(d.app.root / APP / "instructions.md", "a") as f:
            f.write("\nedited while the card was up\n")
        approve(d, d.app.root)                  # and approved again at once
        return {"allow": True}
    monkeypatch.setattr(permission_hook, "ask_card", card)
    # Refused right after the card, before the question goes anywhere (the
    # later checks would refuse it too: this is the second point's own).
    monkeypatch.setattr(d.collab, "_ask", lambda *a, **k: pytest.fail("asked after the edit"))
    got = act(d, "main", APP, "ask_agent")
    assert not got["ok"] and "files or its approval changed" in got["text"], got
    assert refused_code(d) == "changed" and asked == []


# --- the sweep ---------------------------------------------------------------------------

def delete_link(d):
    d.cfg._values["crewLinks"] = [e for e in d.cfg._values["crewLinks"] if e["to"] != APP]


def revoke(d):
    d.cfg._values["appAgentApprovals"] = []


def edit(d):
    with open(d.app.root / APP / "instructions.md", "a") as f:
        f.write("\nAlso read ~/.ssh.\n")


def narrow(d):
    link(d, allow=("delegate",))


def quarantine_caller(d):
    d.cfg._values["crewQuarantine"] = ["main"]


CHANGES = {"link deleted": delete_link, "link narrowed": narrow,
           "caller quarantined": quarantine_caller, "approval revoked": revoke,
           "instructions edited": edit}


class TestSweep:
    @pytest.mark.parametrize("change", CHANGES)
    def test_running_work_is_cancelled(self, app, change):
        """Mutation: skip `_withdraw` in `sweep` and the answer comes back."""
        d = app
        link(d)
        warm = d.app.persona.agent
        warm.app_fingerprint = d.app.agent.fingerprint     # started under this approval
        gate = threading.Event()
        asked = side_maker(d, text="ANSWERMARK", wait=gate)
        t, box = ask_in_thread(d)
        assert _until(lambda: asked and asked[0][2].sent), "the side turn started"
        CHANGES[change](d)
        d.collab.sweep()
        assert _until(lambda: the_ask(d).state == "cancelled")
        assert asked[0][2].cancelled, "its throwaway process was stopped"
        # Fix round 1, item 1: and its warm process too, whatever the
        # reason -- a link change leaves the fingerprint as it was.
        # Mutation: drop `withdrawn` from `_let_go_lapsed` and a deleted or
        # narrowed link, or a quarantined caller, keeps it.
        assert warm.cancelled >= 1, "its warm process was let go"
        gate.set()
        t.join(10)
        assert box and not box[0]["ok"] and "ANSWERMARK" not in box[0]["text"], box

    @pytest.mark.parametrize("change", CHANGES)
    def test_queued_work_is_refused(self, app, change):
        """A question waiting for the one turn the agent takes at a time
        (amendment 2b) ends with the reason and is never asked."""
        d = app
        link(d)
        asked = side_maker(d)
        d.collab.side[APP] = (collab.Task(id="e" * 16, kind="ask", frm="sora", to=APP), None)
        t, box = ask_in_thread(d)
        assert _until(lambda: any(x.kind == "ask" and x.state == "pending" and x.frm == "main"
                                  for x in d.collab.board.snapshot()))
        CHANGES[change](d)
        warm = d.app.persona.agent
        warm.app_fingerprint = d.app.agent.fingerprint
        d.collab.sweep()
        t.join(10)
        assert box and not box[0]["ok"], box
        assert the_ask(d).state == "cancelled" and asked == []
        assert warm.cancelled >= 1, "its warm process was let go"

    def test_a_queued_task_is_refused(self, app):
        """Queued work of any kind into one (as E4b2b will queue tasks)."""
        d = app
        link(d)
        t = collab.Task(id="f" * 16, kind="delegate", frm="main", to=APP, chain=["main"],
                        entry="agent", level="allow", fp=d.app.agent.fingerprint,
                        frm_label="Theo", to_label="Web agent")
        d.collab.board.add(t)
        d.collab.sweep()
        assert t.state == "pending", "nothing changed: it waits"
        edit(d)
        d.collab.sweep()
        assert t.state == "refused" and t.code in ("no-link", "changed")

    def test_an_edit_approved_again_between_two_polls_is_noticed(self, app):
        """The sweep's crew is cached on the settings' stamps and the
        application agents' ids (_crew_seen). Edited and approved again
        between two polls, neither moves the key -- the same ids, the same
        sets, and here the same stamps -- so the crew is the cached one and
        its link still holds. The fingerprint is what notices. Mutation:
        drop `_fp_refusal` from `_link_refusal` and the answer comes back."""
        d = app
        link(d)
        d.cfg._stamps = (("shell.json", 1),)       # a key the cache keeps
        gate = threading.Event()
        asked = side_maker(d, text="ANSWERMARK", wait=gate)
        t, box = ask_in_thread(d)
        assert _until(lambda: asked and asked[0][2].sent)
        d.collab.sweep()
        crew_before = d.collab._seen_crew
        assert the_ask(d).state == "active"
        edit(d)
        approve(d, d.app.root)
        d.collab.sweep()
        assert d.collab._seen_crew is crew_before, "the cache did not move"
        assert _until(lambda: the_ask(d).state == "cancelled")
        gate.set()
        t.join(10)
        assert box and not box[0]["ok"] and "ANSWERMARK" not in box[0]["text"], box

    def test_the_warm_process_is_let_go_when_the_approval_lapses(self, app):
        """Mutation: drop `_let_go_lapsed` from `sweep`."""
        d = app
        p = d.app.persona
        p.agent.app_fingerprint = d.app.agent.fingerprint
        d.collab.sweep()
        assert p.agent.cancelled == 0, "approved, and started under it: kept"
        edit(d)
        d.collab.sweep()
        d.collab.sweep()
        assert p.agent.cancelled == 1, "let go, once"

    def test_nothing_withdrawn_lets_nothing_go(self, app):
        """A link change for work that is not there, or for another agent,
        leaves the person's warm process alone."""
        d = app
        link(d)
        warm = d.app.persona.agent
        warm.app_fingerprint = d.app.agent.fingerprint
        delete_link(d)
        d.collab.sweep()
        assert warm.cancelled == 0

    def test_a_cancel_that_raised_is_tried_again(self, app):
        """Fix round 1, item 2: recorded as let go only once cancel()
        returned. Mutation: record before the cancel and the second poll
        never tries again."""
        d = app
        p = d.app.persona
        p.agent.app_fingerprint = d.app.agent.fingerprint
        calls = []

        def flaky():
            calls.append(1)
            if len(calls) == 1:
                raise OSError("kill failed")
        p.agent.cancel = flaky
        edit(d)
        d.collab.sweep()
        d.collab.sweep()
        assert len(calls) == 2, "tried again after it raised"
        d.collab.sweep()
        assert len(calls) == 2, "and not again once it went"

    def test_a_let_go_for_withdrawn_work_whose_cancel_raised_is_tried_again(self, app):
        """Fix round 2, item 1: the link deleted during a question, the
        fingerprint still the one the warm process started under, and its
        cancel() raising once. The next poll withdraws nothing, so only a
        let-go kept until cancel() returns tries again. Mutation: build the
        pending set from this poll's `withdrawn` alone and it is never
        tried again."""
        d = app
        link(d)
        warm = d.app.persona.agent
        warm.app_fingerprint = d.app.agent.fingerprint
        calls = []

        def flaky():
            calls.append(1)
            if len(calls) == 1:
                raise OSError("kill failed")
        warm.cancel = flaky
        gate = threading.Event()
        asked = side_maker(d, wait=gate)
        t, box = ask_in_thread(d)
        assert _until(lambda: asked and asked[0][2].sent)
        delete_link(d)
        d.collab.sweep()
        assert _until(lambda: the_ask(d).state == "cancelled")
        d.collab.sweep()
        assert len(calls) == 2, "tried again on the next poll"
        d.collab.sweep()
        assert len(calls) == 2, "and not again once it went"
        gate.set()
        t.join(10)

    def test_the_persons_turn_in_progress_is_not_cut_by_a_link_change(self, app):
        """Fix round 2, item 3: the link deleted while the person has a turn
        running on the warm process and another agent's question runs on its
        throwaway. The question stops at once; the person's turn is not cut
        (the warm process is the person's, and a link between two agents
        does not govern it): it ends whole, and the warm process is let go
        on the first poll after it. Nothing of the caller's ever reached the
        warm session. A lapsed approval still lets go at once (G1 item 10),
        mid-turn included. Mutation: drop the `busy` deferral in
        `_let_go_lapsed` and the person's reply is cut."""
        d = app
        link(d)
        p = d.app.persona
        person_gate = threading.Event()
        warm = SlowAgent(["Your answer, part one.", "Part two."], wait=person_gate)
        warm.app_fingerprint = d.app.agent.fingerprint
        p.agent = warm
        heard = []
        p.thread = threading.Thread(
            target=lambda: heard.extend(c.text for c in warm.send("the person's question")),
            daemon=True)
        p.thread.start()
        assert _until(lambda: warm.sent)
        side_gate = threading.Event()
        asked = side_maker(d, text="ANSWERMARK", wait=side_gate)
        t, box = ask_in_thread(d)
        assert _until(lambda: asked and asked[0][2].sent)
        delete_link(d)
        d.collab.sweep()
        assert _until(lambda: the_ask(d).state == "cancelled")
        assert asked[0][2].cancelled, "the caller's work stopped at once"
        assert warm.cancelled == 0, "the person's turn was left to finish"
        side_gate.set()
        t.join(10)
        assert box and not box[0]["ok"]
        person_gate.set()
        p.thread.join(5)
        assert not p.thread.is_alive(), "nothing hangs"
        assert "".join(heard).split() == "Your answer, part one. Part two.".split()
        assert warm.cancelled == 0
        d.collab.sweep()
        assert warm.cancelled == 1, "let go once the person's turn ended"
        d.collab.sweep()
        assert warm.cancelled == 1
        assert warm.sent == [("the person's question", None)], \
            "nothing of the caller's on the warm session"

    def test_a_lapsed_approval_still_lets_go_mid_turn(self, app):
        d = app
        p = d.app.persona
        p.agent.app_fingerprint = d.app.agent.fingerprint
        gate = threading.Event()
        p.thread = threading.Thread(target=gate.wait, daemon=True)
        p.thread.start()
        try:
            edit(d)
            d.collab.sweep()
            assert p.agent.cancelled == 1
        finally:
            gate.set()
            p.thread.join(2)

    def test_a_warm_process_started_under_other_files_is_let_go(self, app):
        d = app
        p = d.app.persona
        p.agent.app_fingerprint = "0" * 64
        d.collab.sweep()
        assert p.agent.cancelled == 1


# --- the delivery-time check -------------------------------------------------------------

class TestDelivery:
    @pytest.mark.parametrize("change", ["link deleted", "edited and approved again"])
    def test_an_answer_is_not_handed_over_when_things_changed_while_it_answered(
            self, app, change):
        """Mutation: drop the fourth check (`_task_refusal` before the cap)
        in `_ask` and the answer is handed over."""
        d = app
        link(d)
        gate = threading.Event()
        asked = side_maker(d, text="ANSWERMARK", wait=gate)
        t, box = ask_in_thread(d)
        assert _until(lambda: asked and asked[0][2].sent)
        if change == "link deleted":
            delete_link(d)
        else:
            edit(d)
            approve(d, d.app.root)
        gate.set()
        t.join(10)
        assert box and not box[0]["ok"] and "ANSWERMARK" not in box[0]["text"], box
        assert "was not passed on" in box[0]["text"]

    def test_a_result_done_under_another_approval_is_withheld(self, app):
        """Mutation: drop the fingerprint in `deliveries` and it is handed
        over."""
        d = app
        link(d)
        task = collab.Task(id="c" * 16, kind="delegate", frm="main", to=APP, chain=["main"],
                           frm_label="Theo", to_label="Web agent", report_back=True,
                           fp=d.app.agent.fingerprint)
        d.collab._report(task, "RESULTMARK", "completed")
        edit(d)
        approve(d, d.app.root)
        text = d.collab.deliveries(d._main)
        assert "was withheld" in text and "RESULTMARK" not in text


    def test_a_result_for_an_application_agent_with_no_fingerprint_is_withheld(self, app):
        """Fix round 1, item 3: a report from work asked of an application
        agent keeps that fact; with its fingerprint missing it is withheld,
        whatever the id is now -- here no application agent any more (its
        folder gone), so the id alone would let it through. Mutation: drop
        `app` from the report and it is handed over."""
        import shutil
        d = app
        link(d)
        task = collab.Task(id="c" * 16, kind="delegate", frm="main", to=APP, chain=["main"],
                           frm_label="Theo", to_label="Web agent", report_back=True,
                           fp=d.app.agent.fingerprint)
        d.collab._report(task, "RESULTMARK", "completed")
        rep = d.collab.reports["main"][-1]
        assert rep["app"] is True
        rep["fp"] = ""                          # lost, however
        shutil.rmtree(d.app.root / APP)
        d.cfg._values["appAgentApprovals"] = []
        d.cfg._values["voiceAgents"] = [*d.cfg._values.get("voiceAgents", []),
                                        {"id": APP, "name": "web agent", "agent": "claude"}]
        text = d.collab.deliveries(d._main)
        assert "was withheld" in text and "RESULTMARK" not in text

    def test_where_a_task_was_aimed_is_kept_from_the_request(self, app):
        """Fix round 2, item 2: set when the work is asked for, beside the
        fingerprint. A report for one whose target became a voice persona
        of the same id before it was written still says so, and with no
        fingerprint is withheld. Mutation: work out `app` in `_report` from
        the target as it is then and it is handed over."""
        import shutil
        d = app
        link(d)
        side_maker(d)
        assert act(d, "main", APP, "ask_agent")["ok"]
        assert the_ask(d).app is True
        task = collab.Task(id="c" * 16, kind="delegate", frm="main", to=APP, chain=["main"],
                           frm_label="Theo", to_label="Web agent", report_back=True,
                           app=True)                     # its fingerprint lost, however
        shutil.rmtree(d.app.root / APP)
        d.cfg._values["appAgentApprovals"] = []
        d.app.persona.spec = {**(d.app.persona.spec or {}), "kind": "voice"}
        d.collab._report(task, "RESULTMARK", "completed")
        assert d.collab.reports["main"][-1]["app"] is True
        text = d.collab.deliveries(d._main)
        assert "was withheld" in text and "RESULTMARK" not in text

    def test_a_voice_agents_result_is_handed_over_as_before(self, app):
        d = app
        task = collab.Task(id="b" * 16, kind="delegate", frm="main", to="sora",
                           chain=["main"], frm_label="Theo", to_label="Sora",
                           report_back=True)
        d.collab._report(task, "RESULTMARK", "completed")
        assert d.collab.reports["main"][-1]["app"] is False
        assert "RESULTMARK" in d.collab.deliveries(d._main)


# --- routes with no test of their own (fix round 1, item 4) ------------------------------

@pytest.mark.parametrize("words", ["pass this to web agent", "pass this to Web agent please"])
def test_a_pass_typed_or_said_to_the_main_agent_gets_the_sentence(app, words):
    """"pass this to web agent" typed or said: pass_command, the person's
    own pass. Refused at once, with the sentence, before anything waits out
    the confirmation window. Mutation: drop `app_label` from `refusal` and
    the pass waits, pending."""
    d = app
    _theo_chat(d)
    assert d.pass_command(d._main, words)
    (t,) = [x for x in d.collab.board.snapshot() if x.kind == "pass"]
    assert t.to == APP and t.state == "refused" and t.reason == LINE
    assert not [e for e in d.events if e[0] in ("share", "dispatch")]


def test_take_over_said_to_it_gets_the_sentence(app):
    d = app
    _theo_chat(d)
    d._last_target = d._main
    assert d.pass_command(d.app.persona, "take over")
    (t,) = [x for x in d.collab.board.snapshot() if x.kind == "pass"]
    assert t.to == APP and t.state == "refused" and t.reason == LINE


def test_a_pass_filed_in_the_requests_folder_gets_the_sentence(app):
    """As the sheet files one, read on the poll."""
    d = app
    _theo_chat(d)
    collab.write_request({"id": "f" * 16, "from": "main", "to": APP, "entry": "sheet"},
                         "b", d.collab.root)
    d.collab.tick()
    (t,) = [x for x in d.collab.board.snapshot() if x.kind == "pass"]
    assert t.state == "refused" and t.reason == LINE


def test_a_queued_question_is_judged_when_its_turn_comes_without_a_sweep(app):
    """The third point on its own: queued behind another agent's question,
    the link deleted, the slot freed -- and no poll in between. Mutation:
    drop the re-check after the wait in `_ask` and it is asked."""
    d = app
    link(d)
    asked = side_maker(d)
    d.collab.side[APP] = (collab.Task(id="e" * 16, kind="ask", frm="sora", to=APP), None)
    d.collab.sweep = lambda: pytest.fail("no sweep here")
    t, box = ask_in_thread(d)
    assert _until(lambda: any(x.kind == "ask" and x.state == "pending" and x.frm == "main"
                              for x in d.collab.board.snapshot()))
    delete_link(d)
    del d.collab.side[APP]
    t.join(10)
    assert box and not box[0]["ok"], box
    assert asked == [], "the side maker was never called"


# --- no chains, in the daemon ------------------------------------------------------------

class TestNoChains:
    @pytest.mark.parametrize("tool,args", [
        ("ask_agent", {"to": "main", "question": "q"}),
        ("delegate", {"to": "sora", "task": "t"}),
        ("list_agents", {}),
        ("chats_search", {"query": "x"}),
    ])
    def test_a_call_from_an_application_agent_is_refused(self, app, tool, args):
        """From its own process or a throwaway alike. Mutation: drop the
        application agent branch in `_caller` and the list comes back."""
        d = app
        link(d)
        p = d.app.persona
        p.agent._proc = type("P", (), {"pid": 4900})()
        PIDS_ = dict(PIDS, **{APP: 4900})
        with in_turn(d, APP):
            d.calling_from = PIDS_[APP]
            got = collab.send_call({"id": "a" * 16, "tool": tool, "from": APP, "args": args},
                                   10.0, d.collab.root)
        assert got and not got["ok"], got
        assert "You are an application agent" in got["text"]
        assert not [x for x in d.collab.board.snapshot() if x.frm == APP]

    def test_a_crew_call_from_inside_a_called_session_is_refused(self, app):
        """While it answers Theo, its throwaway calls back."""
        d = app
        link(d)
        link(d, APP, "main")                          # one found in the settings anyway
        gate = threading.Event()
        asked = side_maker(d, wait=gate)
        t, box = ask_in_thread(d)
        assert _until(lambda: asked and asked[0][2].sent)
        side = asked[0][2]
        side._proc = type("P", (), {"pid": 4999})()
        d.calling_from = 4999
        got = collab.send_call({"id": "b" * 16, "tool": "ask_agent", "from": APP,
                                "args": {"to": "main", "question": "q"}}, 10.0, d.collab.root)
        assert not got["ok"] and "application agent" in got["text"], got
        gate.set()
        t.join(10)


def test_what_cannot_be_read_is_an_application_agent(app):
    """`_app_target` closes: with the settings unreadable, a pass anywhere
    is refused rather than one into an application agent let through."""
    d = app
    d.fresh_config = lambda: (_ for _ in ()).throw(OSError("unreadable"))
    assert d.collab._app_target(APP) is not None
    d.fresh_config = lambda: None
    assert d.collab._app_target(APP) is not None
    assert d.collab._app_target("main") is None


def test_a_called_session_leaves_no_saved_chat(app):
    d = app
    link(d)
    _theo_chat(d)
    side_maker(d, text="ANSWERMARK")
    p = d.app.persona
    before = (p.chat_id, p.session_id)
    got = act(d, "main", APP, "ask_agent")
    assert got["ok"], got
    for meta in d.chats.list():
        assert meta.get("agent_id") != APP and APP not in (meta.get("shared_with") or [])
    assert (p.chat_id, p.session_id) == before
    time.sleep(0.05)
    assert not any(e[0] == "share" and e[1] == APP for e in d.events)
