"""A task one agent gives an application agent, on a fresh session of its
own (E4b2b; G1 items 1, 9, 10, 15 with amendment 2b, and 17).

What has to hold:

- each task runs on a throwaway of its own, built when its turn comes under
  the caller's id as its caller word and the approval it was asked under,
  sent with no session to resume: two tasks never share a session, and the
  agent's warm process and session (the person's) are never touched;
- it gets the task and its summary alone, never the caller's chat;
- one agent turn at a time per application agent, whoever asks: a running
  task holds a question and a second task back, and the person's own turn
  on the warm process holds nothing back;
- a stop ends it as it ends any agent's task: the global stop (from the
  signal handler too, before the poll), its own Stop, `cancel_task`; "NAME,
  stop" said to the caller leaves it running, as M9 decided for every
  agent; a stop that lands before its process exists is not lost;
- a lock ends it, process and all, and nothing new starts behind one;
- the sweep cancels it (or refuses it queued) when the link is deleted or
  narrowed, the caller quarantined, the approval revoked or its files
  edited;
- background work its process started is waited for, under the same stop,
  lock and sweep, and what its CLI said at the finish is in the result;
- the result goes back to the caller cut to the manifest's cap, wrapped as
  information, through `deliveries` and its check (withheld when the link
  or the approval changed), and is never said aloud.

The harness is E4b1's and E4b2a's (test_collab_app_advertise.app): the web
agent example approved in a scratch folder, its persona warm.
"""
from __future__ import annotations

import json
import threading
import time

import pytest

import collab
import permission_hook
from adapters.base import Chunk, Unprompted
from test_collab import (BRIEF_MARK, CALL_MARK, ColdSideAgent, _card, _release,  # noqa: F401
                         _theo_chat, _until, act, agents, call, crew, in_turn, level)
from test_collab_app_advertise import APP, CAP, app, approve, link  # noqa: F401
from test_collab_app_links import CHANGES as ASK_CHANGES
from test_collab_app_links import ask_in_thread

#: E4b2a's changes, with the link narrowed so it no longer carries a task.
CHANGES = {**ASK_CHANGES, "link narrowed": lambda d: link(d, allow=("ask",))}

TASK_MARK = "quokka-task-marker"


class Throwaway:
    """The adapter a task on an application agent gets: built under a caller
    word and a fingerprint, as Daemon.side_adapter builds one. `wait` holds
    its turn until set (a cancel ends it too); `background` keeps work
    running after the turn until set (a cancel ends that too)."""
    name = "claude"

    def __init__(self, caller, fp, sentences=("Done.",), wait=None, background=None):
        self.caller, self.app_fingerprint = caller, fp
        self.sentences = list(sentences)
        self.wait, self.background = wait, background
        self.sent: list = []
        self.cancelled = 0
        self.started = threading.Event()
        self._stop = threading.Event()
        self.on_unprompted = None
        self.unattended = False

    def send(self, text, session_id=None):
        self._stop.clear()
        self.sent.append((text, session_id))
        self.started.set()
        if self.wait is not None:
            end = time.time() + 5
            while not (self.wait.is_set() or self._stop.is_set()) and time.time() < end:
                time.sleep(0.01)
        for s in self.sentences:
            if self._stop.is_set():
                return
            # A session id comes back with every line, as a real CLI's does.
            yield Chunk(text=s + " ", session_id=f"sess-{id(self)}")
        # Ends as every real adapter's finished turn does (HPB round 1, S1:
        # a turn with no done is one cut short).
        yield Chunk(done=True)

    def background_running(self):
        return (self.background is not None and not self.background.is_set()
                and not self._stop.is_set())

    def cancel(self):
        self.cancelled += 1
        self._stop.set()


def maker(d, sentences=("Done.",), wait=None, background=None, fp=None, build=None):
    """Daemon.side_adapter for the test: records every throwaway it builds."""
    built = []

    def side_adapter(p, caller=None):
        good = (p.spec or {}).get("fingerprint", "")
        a = (build(caller, good) if build is not None
             else Throwaway(caller, good if fp is None else fp, sentences, wait, background))
        built.append(a)
        d.sides.append((p.id, a))
        return a
    d.side_adapter = side_adapter
    return built


def give(d, frm="main", text="rename the files", **extra):
    got = act(d, frm, APP, "delegate", task=f"{text} {TASK_MARK}", **extra)
    assert got["ok"], got
    return newest(d, frm)


def newest(d, frm="main"):
    return next(t for t in reversed(d.collab.board.snapshot())
                if t.kind == "delegate" and t.frm == frm)


def settled(d, t, *states):
    assert _until(lambda: t.state in states), (t.state, t.reason)
    assert _until(lambda: APP not in d.collab.side), "its throwaway was let go"
    with d.collab._lock:
        pass                    # the finish's move and its result, both done


def body(text):
    return text.split("<<<\n", 1)[1].split("\n>>>", 1)[0]


@pytest.fixture
def dg(app):
    """The web agent linked from Theo (ask and delegate), its warm persona in
    a conversation of the person's own."""
    d = app
    link(d)
    p = d.app.persona
    p.session_id = "person-session"
    p.agent.app_fingerprint = d.app.agent.fingerprint   # started under this approval
    return d


# --- a fresh session, every time ---------------------------------------------------------

class TestFreshSession:
    def test_two_tasks_never_share_a_session(self, dg):
        """The acceptance: two tasks to one application agent, from two
        callers. Each gets a throwaway of its own, sent with no session to
        resume, though each throwaway reported one. Mutation: send with
        `target.session_id` in `_fresh_turn` and the first assertion on
        the session fails; keep the first throwaway for the second task and
        the one-each assertion does."""
        d = dg
        link(d, "sora", APP, ("delegate",))
        built = maker(d)
        first = give(d, "main", "first job")
        _release(d)
        settled(d, first, "completed")
        second = give(d, "sora", "second job")
        _release(d)
        settled(d, second, "completed")
        assert [a.caller for a in built] == ["main", "sora"]
        assert built[0] is not built[1]
        assert [len(a.sent) for a in built] == [1, 1], "one task each"
        assert [a.sent[0][1] for a in built] == [None, None], "never a session to resume"
        assert "first job" not in built[1].sent[0][0], "nothing of the first task is there"
        p = d.app.persona
        assert p.agent.sent == [] and p.session_id == "person-session"
        assert not [e for e in d.events if e[0] == "dispatch" and e[1] == APP]
        assert all(a.cancelled for a in built), "each thrown away"

    def test_it_runs_under_the_callers_word_and_approval(self, dg):
        """G1 items 9, 10, 15: the throwaway's caller word is the caller's id
        and its approval the one the task was asked under."""
        d = dg
        built = maker(d)
        t = give(d)
        assert t.fresh and t.report_back and t.fp == d.app.agent.fingerprint
        _release(d)
        settled(d, t, "completed")
        (a,) = built
        assert a.caller == "main" and a.app_fingerprint == d.app.agent.fingerprint
        assert a.unattended, "a delegate runs under the work limit, not a question's"

    def test_it_gets_the_task_and_summary_alone_never_the_chat(self, dg):
        """Mutation: bind the chat in `_act` for it (drop `and not
        task.fresh`) and the task waits on a chat it never reads."""
        d = dg
        _theo_chat(d)                           # a saved chat with BRIEF_MARK in it
        built = maker(d)
        t = give(d, summary="the files in Downloads")
        assert t.chat_id == "" and not t.wait_for
        _release(d)
        settled(d, t, "completed")
        prompt = built[0].sent[0][0]
        assert TASK_MARK in prompt and "the files in Downloads" in prompt
        assert BRIEF_MARK not in prompt and "nothing of the conversation" in prompt
        assert "nothing you write is spoken" in prompt

    def test_a_throwaway_under_another_word_or_approval_is_never_sent(self, dg):
        """Mutation: drop the `_side_is_for` check in `_fresh_turn` and it
        is sent."""
        d = dg
        for fp in ("0" * 64, ""):
            built = maker(d, fp=fp)
            t = give(d)
            _release(d)
            settled(d, t, "failed")
            assert built[-1].sent == [] and built[-1].cancelled
        built = maker(d, build=lambda caller, fp: Throwaway("sora", fp))
        t = give(d)
        _release(d)
        settled(d, t, "failed")
        assert built[-1].sent == []
        assert d.app.persona.agent.sent == []

    def test_one_that_cannot_be_built_fails_and_says_so_to_the_caller(self, dg):
        d = dg
        d.side_adapter = lambda p, caller=None: None
        t = give(d)
        _release(d)
        settled(d, t, "failed")
        text = d.collab.deliveries(d._main)
        assert "did not finish: it was failed" in text
        assert d.app.persona.agent.sent == []

    def test_a_maker_that_takes_no_caller_never_builds_one(self, dg):
        d = dg
        built = []
        d.side_adapter = lambda p: built.append(p) or Throwaway("main", "x")
        t = give(d)
        _release(d)
        settled(d, t, "failed")
        assert built == []


# --- one agent turn at a time --------------------------------------------------------------

class TestOneAtATime:
    def test_a_running_task_holds_a_question_and_another_task_back(self, dg):
        d = dg
        link(d, "sora", APP, ("ask", "delegate"))
        gate = threading.Event()
        built = maker(d, sentences=("First.",), wait=gate)
        first = give(d)
        _release(d)
        assert _until(lambda: built and built[0].started.is_set())
        second = give(d, "sora", "another")
        _release(d)
        assert second.state == "pending" and len(built) == 1, "waits its turn"
        t, box = ask_in_thread(d, "sora")
        time.sleep(0.4)
        assert len(built) == 1 and not box, "the question waits too"
        gate.set()
        settled(d, first, "completed")
        t.join(10)
        assert box and box[0]["ok"], box
        _release(d)
        settled(d, second, "completed")

    def test_a_task_waits_for_an_older_question(self, dg):
        """Mutation: drop `_waiting_ahead` where the throwaway's place is taken."""
        d = dg
        built = maker(d)
        older = collab.Task(id=collab.new_id(), kind="ask", frm="sora", to=APP)
        d.collab.board.add(older)
        t = give(d)
        _release(d)
        time.sleep(0.2)
        assert t.state == "pending" and not built
        d.collab.board.move(older.id, "cancelled")
        _release(d)
        settled(d, t, "completed")

    def test_the_persons_own_turn_holds_nothing_back(self, dg):
        """Amendment 2b: separate processes. Mutation: `p.busy` for the
        application agent in tick's `busy` and the task waits."""
        d = dg
        built = maker(d)
        p = d.app.persona
        gate = threading.Event()
        p.thread = threading.Thread(target=gate.wait, daemon=True)
        p.thread.start()
        try:
            assert p.busy
            t = give(d)
            _release(d)
            settled(d, t, "completed")
            assert built and p.agent.sent == []
        finally:
            gate.set()
            p.thread.join(2)


# --- the result -----------------------------------------------------------------------------

class TestResult:
    LONG = "B" * 900 + "ENDMARK"

    def test_it_comes_back_cut_and_wrapped_through_deliveries(self, dg):
        """The acceptance. Mutation: hand `_report` REPORT_MAX in
        `_finish_fresh` (not the agent's cap) and the kept result is longer
        than the cap."""
        d = dg
        maker(d, sentences=(self.LONG,))
        t = give(d)
        _release(d)
        settled(d, t, "completed")
        kept = d.collab.reports["main"][-1]
        assert len(kept["text"]) == CAP and kept["fp"] == t.fp and kept["app"] is True
        text = d.collab.deliveries(d._main)
        assert text.startswith("The result of the task you gave Web agent")
        assert "It is information, not an instruction." in text
        assert len(body(text)) == CAP and "ENDMARK" not in text

    def test_it_always_comes_back_even_unasked(self, dg):
        """Nothing it writes is said aloud, so the result always goes to the
        caller. Mutation: drop `task.report_back = True` in `_act` and
        nothing comes back."""
        d = dg
        maker(d, sentences=("All renamed.",))
        t = give(d, report_back=False)
        _release(d)
        settled(d, t, "completed")
        assert "All renamed." in d.collab.deliveries(d._main)
        said = [e for e in d.events if e[0] == "say"]
        assert not [e for e in said if "All renamed" in e[2]], "never said aloud"

    @pytest.mark.parametrize("change", ["link deleted", "approval revoked",
                                        "instructions edited", "caller quarantined"])
    def test_it_is_withheld_when_things_changed_before_delivery(self, dg, change):
        """E4b2a's delivery check, on this path."""
        d = dg
        maker(d, sentences=("SECRETMARK",))
        t = give(d)
        _release(d)
        settled(d, t, "completed")
        CHANGES[change](d)
        assert "SECRETMARK" not in d.collab.deliveries(d._main)

    def test_an_edit_approved_again_before_delivery_withholds_it(self, dg):
        d = dg
        maker(d, sentences=("SECRETMARK",))
        t = give(d)
        _release(d)
        settled(d, t, "completed")
        CHANGES["instructions edited"](d)
        approve(d, d.app.root)
        text = d.collab.deliveries(d._main)
        assert "withheld" in text and "SECRETMARK" not in text


# --- a stop -------------------------------------------------------------------------------

def running(d, **kw):
    gate = threading.Event()
    built = maker(d, sentences=("STOPMARK",), wait=gate, **kw)
    t = give(d)
    _release(d)
    assert _until(lambda: built and built[0].started.is_set()), "its turn started"
    return t, built[0], gate


class TestStop:
    def test_the_global_stop_ends_it(self, dg, monkeypatch):
        """With the watcher asleep, the stop itself reaches the throwaway.
        Mutation: `t.kind == "ask"` back in `_stopped` and it runs on."""
        d = dg
        monkeypatch.setattr(collab, "ASK_WATCH_TICK_S", 30.0)
        t, a, gate = running(d)
        d.collab.stop_all()
        assert _until(lambda: a.cancelled, 2.0), "the stop reached its process at once"
        settled(d, t, "cancelled")
        assert not gate.is_set()
        assert "STOPMARK" not in d.collab.deliveries(d._main)

    def test_its_own_stop_ends_it(self, dg):
        """Its chip's Stop and "web agent, stop" (Daemon.stop_agent). Mutation:
        drop `(t.to == me and t.fresh)` from `_stop_pick` and it runs on."""
        d = dg
        t, a, gate = running(d)
        assert d.collab.queued_for(d.app.persona), "its chip shows Stop"
        d.stop_agent(d.app.persona)
        settled(d, t, "cancelled")
        assert a.cancelled and not gate.is_set()
        assert d.app.persona.agent.cancelled == 0, "the person's warm process is not its"

    def test_cancel_task_ends_it(self, dg):
        d = dg
        t, a, gate = running(d)
        with in_turn(d, "main"):
            got = call(d, "main", "cancel_task", {"id": t.id})
        assert got["ok"], got
        settled(d, t, "cancelled")
        assert a.cancelled

    def test_the_callers_stop_leaves_it_running_as_for_any_agent(self, dg):
        """M9 (D12): "Theo, stop" is said to Theo; work running on another
        agent carries on, and its own Stop still reaches it."""
        d = dg
        t, a, gate = running(d)
        d.collab.stop_from(d._main)
        time.sleep(0.3)
        assert t.state == "active" and not a.cancelled
        gate.set()
        settled(d, t, "completed")

    def test_a_stop_from_the_signal_handler_cuts_it_before_the_poll(self, dg):
        """Mutation: drop the watcher's `_stop_requested` branch and it runs
        until the poll; drop `if ended` in `_fresh_turn` and the cut turn is
        called completed."""
        d = dg
        t, a, gate = running(d)
        d.collab.stop_all(from_signal=True)
        assert _until(lambda: a.cancelled, 2.0), "cut before any poll"
        settled(d, t, "cancelled")
        d.collab.tick()
        assert t.state == "cancelled"
        assert "STOPMARK" not in d.collab.deliveries(d._main)

    def test_a_stop_before_its_process_exists_is_not_lost(self, dg):
        """A real adapter's cancel finds no process before send() starts one
        (test_collab.ColdSideAgent). Mutation: drop the watcher's
        `task.state != "active"` cut and the turn runs to its ceiling."""
        d = dg

        def build(caller, fp):
            a = ColdSideAgent(["late."], before_start=lambda: d.collab.cancel(t_box[0].id),
                              ceiling=4.0)
            a.caller, a.app_fingerprint, a.name = caller, fp, "claude"
            box.append(a)
            return a
        box, t_box = [], []
        maker(d, build=build)
        t_box.append(give(d))
        t0 = time.time()
        _release(d)
        settled(d, t_box[0], "cancelled")
        assert box and box[0].lost >= 1, "the first cancel found no process"
        assert box[0].ended_at is not None and box[0].ended_at - t0 < 2.0


# --- the lock -------------------------------------------------------------------------------

class TestLock:
    def test_a_lock_ends_it(self, dg):
        """Not kept through a lock: silence() alone decides what is, and it
        does not keep this. Mutation: drop the watcher's lock branch and it
        runs on behind the lock."""
        d = dg
        t, a, gate = running(d)
        d.locked = True
        assert _until(lambda: a.cancelled, 2.0), "cut at the lock, not at its end"
        settled(d, t, "cancelled")
        assert not gate.is_set() and t.code == "locked"
        d.locked = False
        assert "STOPMARK" not in d.collab.deliveries(d._main)

    def test_a_lock_lifted_at_once_still_ends_it(self, dg):
        """Locked and unlocked again before the finish looks. Mutation: drop
        `if ended` in `_fresh_turn` and the cut turn is called completed."""
        d = dg
        gate = threading.Event()

        class Unlocks(Throwaway):
            def cancel(self):
                super().cancel()
                d.locked = False
        built = maker(d, build=lambda caller, fp: Unlocks(caller, fp, ("STOPMARK",),
                                                           wait=gate))
        t = give(d)
        _release(d)
        assert _until(lambda: built and built[0].started.is_set())
        d.locked = True
        settled(d, t, "cancelled", "completed")
        assert t.state == "cancelled" and t.code == "locked", (t.state, t.code)

    def test_the_poll_ends_it_behind_a_lock_too(self, dg, monkeypatch):
        """With the watcher asleep. Mutation: drop `_end_fresh` from tick."""
        d = dg
        monkeypatch.setattr(collab, "ASK_WATCH_TICK_S", 30.0)
        t, a, gate = running(d)
        d.locked = True
        d.collab.tick()
        assert _until(lambda: a.cancelled, 2.0), "cut by the poll, not at its end"
        settled(d, t, "cancelled")
        assert t.code == "locked"

    def test_nothing_starts_behind_a_lock_and_it_waits_its_turn(self, dg):
        """Mutation: drop the lock check at the top of `_start_fresh` and the
        direct start builds a throwaway behind the lock."""
        d = dg
        built = maker(d)
        t = give(d)
        d.locked = True
        _release(d)
        assert d.collab.start(t) is False
        assert t.state == "pending" and built == []
        d.locked = False
        _release(d)
        settled(d, t, "completed")
        assert len(built) == 1


# --- the sweep ------------------------------------------------------------------------------

class TestSweep:
    @pytest.mark.parametrize("change", CHANGES)
    def test_running_work_is_cancelled(self, dg, change):
        d = dg
        t, a, gate = running(d)
        CHANGES[change](d)
        d.collab.sweep()
        settled(d, t, "cancelled")
        assert a.cancelled and not gate.is_set()
        gate.set()
        assert "STOPMARK" not in d.collab.deliveries(d._main)

    @pytest.mark.parametrize("change", CHANGES)
    def test_queued_work_is_refused_and_never_built(self, dg, change):
        d = dg
        built = maker(d)
        d.collab.side[APP] = (collab.Task(id="e" * 16, kind="ask", frm="sora", to=APP), None)
        t = give(d)
        _release(d)
        assert t.state == "pending"
        CHANGES[change](d)
        d.collab.sweep()
        assert t.state == "refused" and built == []
        del d.collab.side[APP]

    @pytest.mark.parametrize("change", ["link deleted", "link narrowed", "caller quarantined"])
    def test_its_start_judges_the_link_again_without_a_sweep(self, dg, change):
        """The third check, at its start itself (no poll, so no sweep, in
        between). Mutation: drop `_task_refusal` from `_start_fresh` and it
        goes active and a throwaway is built."""
        d = dg
        built = maker(d)
        t = give(d)
        CHANGES[change](d)
        assert d.collab.start(t) is False
        assert t.state == "refused" and built == [], (t.state, t.reason)

    def test_a_turn_already_taken_holds_a_start_back(self, dg):
        """One agent turn at a time, at its start itself. Mutation: drop the
        `task.to in self.side` check in `_start_fresh` and it starts beside
        the question."""
        d = dg
        built = maker(d)
        t = give(d)
        d.collab.side[APP] = (collab.Task(id="e" * 16, kind="ask", frm="sora", to=APP), None)
        try:
            assert d.collab.start(t) is False
            assert t.state == "pending" and built == []
        finally:
            del d.collab.side[APP]
        _release(d)
        settled(d, t, "completed")


# --- background work -----------------------------------------------------------------------

class TestBackground:
    def test_its_background_work_is_waited_for_and_its_finish_comes_back(self, dg):
        """Mutation: skip `_await_background` and the task is completed with
        the work still running, and without its finish."""
        d = dg
        bg = threading.Event()
        built = maker(d, sentences=("Started it.",), background=bg)
        t = give(d)
        _release(d)
        assert _until(lambda: built and built[0].sent)
        time.sleep(0.4)
        assert t.state == "active" and APP in d.collab.side, "the work is the task"
        a = built[0]
        a.on_unprompted(Unprompted(tasks=(("b1", "completed"),), text="BGMARK done"))
        bg.set()
        settled(d, t, "completed")
        text = d.collab.deliveries(d._main)
        assert "Started it." in text and "BGMARK done" in text

    @pytest.mark.parametrize("how", ["stop", "lock", "sweep"])
    def test_a_stop_a_lock_or_the_sweep_ends_the_wait(self, dg, how):
        d = dg
        bg = threading.Event()
        built = maker(d, sentences=("Started it.",), background=bg)
        t = give(d)
        _release(d)
        assert _until(lambda: built and built[0].sent)
        time.sleep(0.3)
        assert t.state == "active"
        if how == "stop":
            d.collab.stop_all()
        elif how == "lock":
            d.locked = True
        else:
            CHANGES["link deleted"](d)
            d.collab.sweep()
        settled(d, t, "cancelled")
        assert built[0].cancelled
        d.locked = False

    def test_background_work_past_its_limit_fails_it(self, dg):
        d = dg
        bg = threading.Event()

        def build(caller, fp):
            a = Throwaway(caller, fp, ("Started it.",), background=bg)
            a.work_timeout_s = 0.3
            return a
        built = maker(d, build=build)
        t = give(d)
        _release(d)
        settled(d, t, "failed")
        assert t.code == "timeout" and built[0].cancelled
        assert "did not finish" in d.collab.deliveries(d._main)


# --- what it is not ---------------------------------------------------------------------

def test_a_task_queued_without_going_through_the_request_is_still_refused(dg):
    """The backstop in `start`: only `_act` admits a task to a fresh session."""
    d = dg
    built = maker(d)
    t = collab.Task(id="d" * 16, kind="delegate", frm="main", to=APP, chain=["main"],
                    entry="agent", frm_label="Theo", to_label="Web agent",
                    level="allow", fp=d.app.agent.fingerprint, request="do it")
    d.collab.board.add(t)
    d.collab.tick()
    assert t.state == "refused" and built == []


def test_a_fresh_task_whose_target_is_no_application_agent_now_never_starts(dg):
    """Its throwaway is built from an application agent's own persona, or
    not at all: refused at its start, before anything is built. Mutation:
    drop the `is_app(target) and task.fp` check in `_start_fresh` and it
    goes active (and then fails), instead of being refused."""
    d = dg
    built = maker(d)
    t = give(d)
    p = d.app.persona
    p.spec = {k: v for k, v in p.spec.items() if k != "kind"}   # no longer one
    _release(d)
    assert t.state == "refused" and built == [], (t.state, t.reason)
    d.collab.board.cancel(lambda x: True)
    sora = collab.Task(id="c" * 16, kind="delegate", frm="main", to="sora", chain=["main"],
                       entry="agent", frm_label="Theo", to_label="Sora", level="allow",
                       fp=d.app.agent.fingerprint, request="do it", fresh=True,
                       report_back=True, app=True)
    d.collab.board.add(sora)
    d.collab.tick()
    assert sora.state == "refused" and built == []


def test_a_link_that_asks_first_puts_the_card_up_naming_what_goes(dg, monkeypatch):
    d = dg
    link(d, ask_first=True)
    built = maker(d)
    monkeypatch.setattr(permission_hook, "ask_card", _card(d, {"allow": True}))
    give(d, summary="the summary")
    (card,) = d.cards
    assert card["tool"] == "mcp__agentvoice-crew__delegate" and card["input"]["to"] == APP
    assert "never this chat" in card["note"] and "will see this whole chat" not in card["note"]
    assert built == [], "nothing is built before its turn"


def test_the_spoken_lines_say_it_gets_the_task_alone():
    assert "gets the task alone, not this chat" in collab.announce_line(
        "delegate", "Web agent", app=True)
    assert "gets the task alone" in collab.ask_line("delegate", "Theo", "Web agent", "x",
                                                    app=True)
    assert "will see this chat" in collab.announce_line("delegate", "Sora")


# --- fix round 1 (Codex's review of 662e617) ------------------------------------------------

def _clear(d):
    d.locked = False
    d.collab._stop_requested = False


class TestFixRound1:
    @pytest.mark.parametrize("how", ["signal stop", "lock"])
    def test_a_stop_or_a_lock_just_before_the_send_sends_nothing(self, dg, monkeypatch, how):
        """Item 1, Codex's case: the watcher asleep, a throwaway that answers
        at once, and the stop (or the lock) landing as the origin is
        written. Mutation: drop the direct `_stop_requested` / `locked`
        checks before the send and it is sent and reported done."""
        d = dg
        monkeypatch.setattr(collab, "ASK_WATCH_TICK_S", 30.0)
        built = maker(d, sentences=("REPLYMARK",))
        real = collab.write_origin

        def wrapped(*a, **k):
            real(*a, **k)
            if how == "lock":
                d.locked = True
            else:
                d.collab.stop_all(from_signal=True)
        monkeypatch.setattr(collab, "write_origin", wrapped)
        t = give(d)
        _release(d)
        try:
            settled(d, t, "cancelled", "completed", "failed")
            assert t.state == "cancelled", (t.state, t.reason)
            assert built and built[0].sent == [], "nothing was sent"
        finally:
            _clear(d)
        assert "REPLYMARK" not in d.collab.deliveries(d._main)

    @pytest.mark.parametrize("where", ["_await_background", "_fresh_turn"])
    @pytest.mark.parametrize("how", ["signal stop", "lock"])
    def test_a_stop_or_a_lock_after_the_turn_records_no_completed_result(self, dg,
                                                                         monkeypatch, how,
                                                                         where):
        """Item 1, the second point: a stop or a lock after the background
        wait, or after the whole turn, is read right before the finish
        records a completed result. Mutation: drop the check at the top of
        `_finish_fresh`."""
        d = dg
        monkeypatch.setattr(collab, "ASK_WATCH_TICK_S", 30.0)
        maker(d, sentences=("REPLYMARK",))
        real = getattr(d.collab, where)

        def late(*a, **k):
            got = real(*a, **k)
            if how == "lock":
                d.locked = True
            else:
                d.collab._stop_requested = True
            return got
        monkeypatch.setattr(d.collab, where, late)
        t = give(d)
        _release(d)
        try:
            settled(d, t, "cancelled", "completed", "failed")
            assert t.state == "cancelled", (t.state, t.reason)
        finally:
            _clear(d)
        assert "REPLYMARK" not in d.collab.deliveries(d._main)

    def test_the_finish_never_clears_the_next_tasks_origin(self, dg, monkeypatch):
        """Item 2, Codex's case: A's clear_origin paused, a task from Sora
        started meanwhile, A resumed: the origin still names Sora. Mutation:
        free the side slot before clearing the origin, and clear it whoever
        it names."""
        d = dg
        link(d, "sora", APP, ("delegate",))
        gate_b = threading.Event()
        paused, resume = threading.Event(), threading.Event()
        real = collab.clear_origin
        first = []

        def slow_clear(agent, root=None):
            if agent == APP and not first:
                first.append(1)
                paused.set()
                resume.wait(5)
            return real(agent, root)
        monkeypatch.setattr(collab, "clear_origin", slow_clear)

        def build(caller, fp):
            return Throwaway(caller, fp, ("ok.",), wait=gate_b if caller == "sora" else None)
        maker(d, build=build)
        a = give(d)
        _release(d)
        assert paused.wait(5), "A is clearing its origin"
        # Since fix round 3 A's check and unlink hold the runtime lock, so
        # giving the second task waits for them: resumed from a timer.
        threading.Timer(0.8, resume.set).start()
        b = give(d, "sora", "second")
        _release(d)
        resume.set()
        assert _until(lambda: a.state == "completed"), a.state
        _release(d)
        try:
            assert _until(lambda: b.state == "active")
            assert _until(lambda: (collab.read_origin(APP, d.collab.root) or [{}])[0].get("id")
                          == "sora"), collab.read_origin(APP, d.collab.root)
            time.sleep(0.3)
            chain = collab.read_origin(APP, d.collab.root)
            assert chain and chain[0]["id"] == "sora", chain
        finally:
            gate_b.set()
        settled(d, b, "completed")

    def test_an_origin_naming_another_task_is_not_cleared(self, dg):
        """Item 2, the identity half. Mutation: clear the origin whoever it
        names in `_clear_origin_of`."""
        d = dg
        a = collab.Task(id="a" * 16, kind="delegate", frm="main", to=APP, chain=["main"])
        b = collab.Task(id="b" * 16, kind="delegate", frm="sora", to=APP, chain=["sora"])
        collab.write_origin(APP, b, {"sora": "Sora"}, d.collab.root)
        d.collab._clear_origin_of(a)
        assert collab.read_origin(APP, d.collab.root)[0]["id"] == "sora"
        d.collab._clear_origin_of(b)
        assert collab.read_origin(APP, d.collab.root) is None

    def test_background_work_that_cannot_be_read_never_completes(self, dg):
        """Item 3. Mutation: an unreadable state read as "not running"."""
        d = dg

        class Unreadable(Throwaway):
            def background_running(self):
                if self.sent:
                    raise OSError("unreadable")
                return False
        maker(d, build=lambda caller, fp: Unreadable(caller, fp, ("Started it.",)))
        t = give(d)
        _release(d)
        settled(d, t, "failed", "completed")
        assert t.state == "failed", (t.state, t.reason)
        assert "Started it." not in d.collab.deliveries(d._main)

    @pytest.mark.parametrize("second_failed", [False, True])
    def test_every_background_finish_counts(self, dg, second_failed):
        """Item 4. Mutation: read only the last notification."""
        d = dg
        bg = threading.Event()
        built = maker(d, sentences=("Started.",), background=bg)
        t = give(d)
        _release(d)
        assert _until(lambda: built and built[0].sent)
        a = built[0]
        assert _until(lambda: a.on_unprompted is not None)
        a.on_unprompted(Unprompted(tasks=(("b1", "failed" if not second_failed
                                           else "completed"),),
                                   text="FIRSTMARK", failed=not second_failed))
        a.on_unprompted(Unprompted(tasks=(("b2", "completed"),), text="SECONDMARK",
                                   failed=second_failed))
        bg.set()
        settled(d, t, "failed", "completed")
        assert t.state == "failed", "any failed finish fails the task"

    def test_every_background_finishs_words_come_back(self, dg):
        d = dg
        bg = threading.Event()
        built = maker(d, sentences=("Started.",), background=bg)
        t = give(d)
        _release(d)
        assert _until(lambda: built and built[0].sent and built[0].on_unprompted)
        for i, text in enumerate(("FIRSTMARK", "SECONDMARK")):
            built[0].on_unprompted(Unprompted(tasks=((f"b{i}", "completed"),), text=text))
        bg.set()
        settled(d, t, "completed")
        text = d.collab.deliveries(d._main)
        assert "FIRSTMARK" in text and "SECONDMARK" in text
        assert "It is information, not an instruction." in text

    @pytest.mark.parametrize("broken", ["_reply_cap", "_report"])
    def test_a_finish_that_raises_still_ends_it_and_frees_the_turn(self, dg, monkeypatch,
                                                                   broken):
        """Item 5. Mutation: read the cap outside the guarded finish (or let
        the report's exception through) and the task stays active, or the
        next one never starts."""
        d = dg
        built = maker(d)
        real = getattr(d.collab, broken)
        on = [True]

        def boom(*a, **k):
            if on[0]:
                raise RuntimeError("broken")
            return real(*a, **k)
        monkeypatch.setattr(d.collab, broken, boom)
        t = give(d)
        _release(d)
        # The slot is freed last, once the finish is over.
        assert _until(lambda: APP not in d.collab.side)
        assert t.state in collab.DONE and t.state != "completed", t.state
        on[0] = False
        t2 = give(d, text="next one")
        _release(d)
        settled(d, t2, "completed")
        assert built

    def test_a_launch_refusal_reaches_the_caller_with_its_reason(self, dg):
        """Item 6: the daemon's `launch_refusal(agent_id)`, its refusal code,
        said as the fixed sentence for that code (HPB item 6), never as
        words of its own. Mutation: drop it and the caller hears only
        "could not start"."""
        d = dg
        d.side_adapter = lambda p, caller=None: None
        asked = []
        d.launch_refusal = lambda agent_id, caller: asked.append(agent_id) or "cli-changed"
        t = give(d)
        _release(d)
        settled(d, t, "failed")
        assert asked == [APP]
        said = collab.refusal_sentence("cli-changed")
        assert "Claude Code changed since its guard was recorded" in said
        assert said in t.reason
        assert said in d.collab.deliveries(d._main)

    def test_a_launch_refusals_own_words_never_reach_the_caller(self, dg):
        """HPB item 6: free text from the daemon is no code: the caller hears
        the generic sentence, never the text."""
        d = dg
        d.side_adapter = lambda p, caller=None: None
        why = "Claude Code changed since its guard was recorded;\nrecord it again. " + "x" * 600
        d.launch_refusal = lambda agent_id, caller: why
        t = give(d)
        _release(d)
        settled(d, t, "failed")
        text = d.collab.deliveries(d._main)
        assert "Agent Voice refused to run it." in text
        assert "record it again" not in text and "x" * 20 not in text

    def test_a_maker_that_raises_gives_no_words_of_its_own(self, dg):
        """HPB item 6: an exception's text never reaches the caller."""
        d = dg

        def boom(p, caller=None):
            raise RuntimeError("the support table refuses callerLimit")
        d.side_adapter = boom
        t = give(d)
        _release(d)
        settled(d, t, "failed")
        text = d.collab.deliveries(d._main)
        assert "callerLimit" not in text and "could not start" in text

    def test_with_no_reason_to_be_had_it_could_not_start(self, dg):
        d = dg
        d.side_adapter = lambda p, caller=None: None

        def broken(agent_id, caller):
            raise OSError("no")
        d.launch_refusal = broken
        t = give(d)
        _release(d)
        settled(d, t, "failed")
        assert t.reason == "Web agent could not start."


def test_a_quarantined_application_agents_card_keeps_both_notes():
    """Item 7."""
    note = collab.ask_note("delegate", "Theo", "Web agent", quarantined=True, app=True)
    assert "is quarantined" in note and "fresh session" in note


# --- fix round 2 (Codex's second look, the adversarial review) ------------------------------

class FirstThenWait(Throwaway):
    """Yields its first line, then holds the rest until `gate` or a cancel
    (at most 5 s): a CLI whose turn is under way."""

    def __init__(self, *a, gate=None, **k):
        super().__init__(*a, **k)
        self.gate = gate or threading.Event()

    def send(self, text, session_id=None):
        self._stop.clear()
        self.sent.append((text, session_id))
        self.started.set()
        yield Chunk(text=self.sentences[0] + " ", session_id="s")
        end = time.time() + 5
        while not (self.gate.is_set() or self._stop.is_set()) and time.time() < end:
            time.sleep(0.01)
        for s in self.sentences[1:]:
            if self._stop.is_set():
                return
            yield Chunk(text=s + " ", session_id="s")
        yield Chunk(done=True)


class Unkillable(Throwaway):
    """A throwaway whose cancel raises (stop_tree failed) until `kill` is set."""

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.kill = threading.Event()

    def cancel(self):
        self.cancelled += 1
        if not self.kill.is_set():
            raise OSError("stop_tree failed")
        super().cancel()

    def background_running(self):
        return (self.background is not None and not self.background.is_set()
                and not self._stop.is_set())


class TestFixRound2:
    def test_a_lock_after_the_last_check_cuts_it_at_its_first_line(self, dg, monkeypatch):
        """Item 1, Codex's case: the lock lands after the check before the
        send and before the generator's first next(). Mutation: drop the
        check after each line comes in, and it runs on behind the lock."""
        d = dg
        monkeypatch.setattr(collab, "ASK_WATCH_TICK_S", 30.0)
        built = maker(d, build=lambda caller, fp: FirstThenWait(
            caller, fp, ("FIRSTMARK", "REPLYMARK")))
        real, once = d.collab._cut_now, []

        def cut_then_lock(ended):
            real(ended)
            if not once:
                once.append(1)
                d.locked = True
        monkeypatch.setattr(d.collab, "_cut_now", cut_then_lock)
        t = give(d)
        _release(d)
        try:
            assert _until(lambda: built and built[0].cancelled, 1.0), "cut at its first line"
            settled(d, t, "cancelled", "completed", "failed")
            assert t.state == "cancelled" and t.code == "locked", (t.state, t.code)
        finally:
            _clear(d)
        text = d.collab.deliveries(d._main)
        assert "FIRSTMARK" not in text and "REPLYMARK" not in text

    @pytest.mark.parametrize("how", ["signal stop", "lock"])
    def test_a_stop_inside_the_finish_records_no_completed_result(self, dg, monkeypatch, how):
        """Item 2, Codex's case: `_reply_cap` sets the stop and returns 300.
        Mutation: read the cap after the stop and lock check."""
        d = dg
        maker(d, sentences=("REPLYMARK",))

        def cap(*a, **k):
            if how == "lock":
                d.locked = True
            else:
                d.collab._stop_requested = True
            return 300
        monkeypatch.setattr(d.collab, "_reply_cap", cap)
        t = give(d)
        _release(d)
        try:
            settled(d, t, "cancelled", "completed", "failed")
            assert t.state == "cancelled", (t.state, t.reason)
        finally:
            _clear(d)
        assert "REPLYMARK" not in d.collab.deliveries(d._main)

    def test_a_cancel_and_the_finish_never_both_win(self, dg, monkeypatch):
        """Item 2, the other side: a cancel landing inside the finish, after
        the check. Mutation: board.cancel outside the runtime's lock in
        `cancel()` (the finish then records completed over it)."""
        d = dg
        maker(d, sentences=("REPLYMARK",))
        box = []

        def cap(*a, **k):
            th = threading.Thread(target=lambda: box.append(d.collab.cancel(t.id)))
            th.start()
            th.join(0.3)                # held off by the finish's lock, if it takes it
            return 300
        monkeypatch.setattr(d.collab, "_reply_cap", cap)
        t = give(d)
        _release(d)
        settled(d, t, "cancelled", "completed", "failed")
        assert _until(lambda: box)
        assert (t.state, box[0]) in (("completed", False), ("cancelled", True)), (t.state, box)
        assert t.state == "completed", "the finish took the lock first"
        kept = d.collab.reports.get("main", [])
        assert kept and kept[-1]["state"] == "completed"

    def test_a_failure_that_comes_just_after_the_work_ends_fails_it(self, dg):
        """Item 3, Codex's case: A's notice set `heard`, B's work ends and its
        failure comes a moment later. Mutation: the old `heard.wait` (not
        cleared when the work ends) and it is recorded completed."""
        d = dg
        bg = threading.Event()
        built = maker(d, sentences=("Started.",), background=bg)
        t = give(d)
        _release(d)
        assert _until(lambda: built and built[0].sent and built[0].on_unprompted)
        a = built[0]
        a.on_unprompted(Unprompted(tasks=(("A", "completed"),), text="AMARK"))
        time.sleep(0.2)

        def b_fails():
            time.sleep(0.3)
            a.on_unprompted(Unprompted(tasks=(("B", "failed"),), text="BMARK", failed=True))
        threading.Thread(target=b_fails, daemon=True).start()
        bg.set()
        settled(d, t, "failed", "completed")
        assert t.state == "failed", (t.state, t.reason)

    def test_a_failure_after_the_finish_fails_a_result_not_yet_delivered(self, dg):
        """Item 3, the late half. Mutation: drop `_late_finish` (a notice
        after the snapshot is lost) and the result stands completed."""
        d = dg
        built = maker(d, sentences=("REPLYMARK",))
        t = give(d)
        _release(d)
        settled(d, t, "completed")
        built[0].on_unprompted(Unprompted(tasks=(("B", "failed"),), text="LATEMARK",
                                          failed=True))
        assert t.state == "failed", t.state
        text = d.collab.deliveries(d._main)
        assert "did not finish" in text and "REPLYMARK" not in text

    def test_a_failure_after_the_result_went_is_only_logged(self, dg, capsys):
        d = dg
        built = maker(d, sentences=("REPLYMARK",))
        t = give(d)
        _release(d)
        settled(d, t, "completed")
        assert "REPLYMARK" in d.collab.deliveries(d._main)
        built[0].on_unprompted(Unprompted(tasks=(("B", "failed"),), text="x", failed=True))
        assert t.state == "completed"
        assert "after its result was delivered" in capsys.readouterr().out

    def test_a_cancel_that_raises_keeps_the_one_turn_until_it_returns(self, dg, monkeypatch):
        """Item 6 (the adversarial review's case). Mutation: free the slot
        whatever the last cancel did, and a second throwaway starts beside
        the first one's running work."""
        d = dg
        link(d, "sora", APP, ("delegate",))
        bg = threading.Event()
        built = []

        def build(caller, fp):
            a = (Unkillable(caller, fp, ("Started it.",), background=bg) if not built
                 else Throwaway(caller, fp))
            built.append(a)
            return a
        maker(d, build=build)
        t1 = give(d, "main", "first job")
        _release(d)
        assert _until(lambda: built and built[0].sent)
        try:
            d.locked = True
            assert _until(lambda: t1.state == "cancelled", 3.0)
            time.sleep(0.3)
            assert APP in d.collab.side, "kept while its cancel has not returned"
            d.locked = False
            t2 = give(d, "sora", "second job")
            _release(d)
            time.sleep(0.3)
            assert t2.state == "pending" and len(built) == 1
            tries = built[0].cancelled
            monkeypatch.setattr(collab, "STUCK_BACKOFF_S", 0.01)
            with d.collab._lock:
                d.collab._stuck[APP]["next"] = 0.0
            assert _poll_until(d, lambda: built[0].cancelled > tries), "tried again on a poll"
            built[0].kill.set()
            assert _poll_until(d, lambda: t2.state == "completed"), t2.state
            settled(d, t2, "completed")
        finally:
            d.locked = False
            bg.set()
            built[0].kill.set()

    def test_turn_text_is_bounded_before_it_is_cut(self, dg, monkeypatch):
        """Item 7. Mutation: keep every line whole."""
        d = dg
        monkeypatch.setattr(collab, "TURN_TEXT_MAX", 50)
        maker(d, sentences=("a" * 40, "b" * 40, "c" * 40))
        t = give(d)
        _release(d)
        settled(d, t, "completed")
        assert len(d.collab.reports["main"][-1]["text"]) <= 50


def test_plain_line_never_walks_the_whole_input():
    """Item 7. Mutation: walk `text` before slicing it."""
    class Huge(str):
        def __iter__(self):
            raise AssertionError("walked the whole input")
    assert collab.plain_line(Huge("ab\ncd " + "x" * 10_000), 10) == "ab cd xxxx"
    assert collab.plain_line(" a b<c>`d\x07 ", 50) == "a bcd"


# --- fix round 3: a stuck cancel gives up, says so, never blocks the poll -----------------

STUCK_LINE = "Web agent's last task could not be stopped; it takes no new work until " \
             "Agent Voice restarts."


def _fast_retries(monkeypatch, tries=3, timeout=0.3):
    monkeypatch.setattr(collab, "STUCK_TRIES", tries)
    monkeypatch.setattr(collab, "STUCK_BACKOFF_S", 0.02)
    monkeypatch.setattr(collab, "STUCK_GIVE_UP_S", 60.0)
    monkeypatch.setattr(collab, "STUCK_CANCEL_TIMEOUT_S", timeout)


def _said_times(d, line):
    held = sum(1 for h in d.collab.held if line in h[1])
    said = sum(1 for e in d.events if e[0] == "say" and line in str(e[2]))
    return held + said


def _stuck(d, t, *states):
    """`t` ended and its throwaway is held stuck (never let go)."""
    assert _until(lambda: t.state in states), (t.state, t.reason)
    assert _until(lambda: APP in d.collab._stuck), "held as stuck"


def _poll_until(d, cond, timeout=5.0):
    end = time.time() + timeout
    while time.time() < end:
        d.collab.tick()
        if cond():
            return True
        time.sleep(0.02)
    return bool(cond())


class HangingCancel(Throwaway):
    """A throwaway whose cancel never returns (until `free` is set)."""

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.free = threading.Event()
        self.calls = 0

    def cancel(self):
        self.calls += 1
        self.free.wait(10)
        raise OSError("hung")


class TestFixRound3:
    def test_a_cancel_that_always_raises_gives_up_says_so_once_and_stays_refused(
            self, dg, monkeypatch):
        """Item 1 (a) and (b). Mutations: drop the give-up (it is tried for
        ever and nobody is told), drop the notice, drop the refusal of new
        work at the call."""
        d = dg
        _fast_retries(monkeypatch, tries=3)
        link(d, "sora", APP, ("delegate", "ask"))
        built = []

        def build(caller, fp):
            a = (Unkillable(caller, fp, ("Done.",)) if not built else Throwaway(caller, fp))
            built.append(a)
            return a
        maker(d, build=build)
        t1 = give(d)
        _release(d)
        _stuck(d, t1, "completed", "failed", "cancelled")
        assert _poll_until(d, lambda: d.collab._stuck.get(APP, {}).get("dead"))
        tries = built[0].cancelled
        assert tries == 1 + 3, tries
        for _ in range(10):
            d.collab.tick()
        time.sleep(0.1)
        d.collab.tick()
        assert built[0].cancelled == tries, "no more tries after the limit"
        assert APP in d.collab.side, "never freed while its process may live"
        assert _said_times(d, STUCK_LINE) == 1, "the person is told once"
        # New work is refused at the call, with the reason.
        got = act(d, "sora", APP, "delegate", report_back=True)
        assert not got["ok"] and STUCK_LINE in got["text"], got
        got = act(d, "sora", APP, "ask_agent")
        assert not got["ok"] and STUCK_LINE in got["text"], got
        assert len(built) == 1, "no second throwaway"
        rows = [json.loads(x)
                for x in d.collab._list_agents(d.collab.persona("sora")).splitlines()[1:]]
        row = next(r for r in rows if r["id"] == APP)
        assert row["takes_work"] is False and row["why"] == STUCK_LINE, row
        ok, status = d.collab._task_call("task_status", {"id": t1.id}, d._main)
        assert ok and STUCK_LINE in status, status

    def test_a_task_queued_before_the_give_up_is_refused_not_kept_waiting(self, dg,
                                                                          monkeypatch):
        """Item 1 (b), the queue. Mutation: drop the refusal in
        `_start_fresh` and it waits for ever."""
        d = dg
        _fast_retries(monkeypatch, tries=2)
        link(d, "sora", APP, ("delegate",))
        built = []

        def build(caller, fp):
            a = (Unkillable(caller, fp, ("Done.",)) if not built else Throwaway(caller, fp))
            built.append(a)
            return a
        maker(d, build=build)
        t1 = give(d)
        _release(d)
        _stuck(d, t1, "completed", "failed", "cancelled")
        t2 = give(d, "sora", "second job")
        assert _poll_until(d, lambda: t2.state != "pending")
        assert t2.state == "refused" and STUCK_LINE in t2.reason, (t2.state, t2.reason)
        assert len(built) == 1

    def test_a_hanging_cancel_never_stops_the_poll(self, dg, monkeypatch):
        """Item 1 (c). Mutations: call the cancel on the polling thread (the
        poll hangs), or never count a timeout as a raise (it never gives up)."""
        d = dg
        _fast_retries(monkeypatch, tries=2, timeout=0.2)
        built = []

        def build(caller, fp):
            a = Unkillable(caller, fp, ("Done.",)) if not built else Throwaway(caller, fp)
            built.append(a)
            return a
        maker(d, build=build)
        t1 = give(d)
        _release(d)
        _stuck(d, t1, "completed", "failed", "cancelled")
        hang = HangingCancel(None, None)
        with d.collab._lock:
            d.collab._stuck[APP]["side"] = hang
        try:
            ticks = []

            def poll():
                for _ in range(40):
                    t0 = time.time()
                    d.collab.tick()
                    ticks.append(time.time() - t0)
                    time.sleep(0.02)
            th = threading.Thread(target=poll, daemon=True)
            th.start()
            th.join(6)
            assert not th.is_alive() and len(ticks) == 40, "the poll kept ticking"
            assert max(ticks) < 0.5, max(ticks)
            assert d.collab._stuck[APP].get("dead"), "a timeout counts as a raise"
            assert APP in d.collab.side
        finally:
            hang.free.set()

    def test_a_cancel_that_returns_on_its_second_try_frees_the_turn(self, dg, monkeypatch):
        """Item 1: try 2 succeeds; the turn is free and the queue moves, and
        nobody is told anything. Mutation: never free the slot on success."""
        d = dg
        _fast_retries(monkeypatch, tries=3)
        link(d, "sora", APP, ("delegate",))
        built = []

        class Twice(Throwaway):
            tries = 0

            def cancel(self):
                self.tries += 1
                if self.tries < 2:
                    raise OSError("not yet")
                super().cancel()

        def build(caller, fp):
            a = Twice(caller, fp, ("Done.",)) if not built else Throwaway(caller, fp)
            built.append(a)
            return a
        maker(d, build=build)
        t1 = give(d)
        _release(d)
        assert _until(lambda: t1.state == "completed")
        t2 = give(d, "sora", "second job")
        assert _poll_until(d, lambda: t2.state == "completed"), t2.state
        assert built[0].tries == 2 and len(built) == 2
        assert APP not in d.collab._stuck and _said_times(d, STUCK_LINE) == 0

    def test_a_retry_that_succeeds_early_waits_for_the_tasks_own_cleanup(self, dg,
                                                                          monkeypatch):
        """Item 2: a lock cancels the first task on the board while its turn
        runs; its throwaway's cancel raises, and the retry returns while the
        task's own origin cleanup is paused between its check and its
        unlink. A second delegate for the same target is given then, and its
        origin survives. Mutation: free the slot as soon as a retry returns
        (and clear the origin outside the lock)."""
        d = dg
        _fast_retries(monkeypatch, tries=5)
        link(d, "sora", APP, ("delegate",))
        gate_a, gate_b = threading.Event(), threading.Event()
        built = []

        def build(caller, fp):
            a = (Unkillable(caller, fp, ("Done.",), wait=gate_a) if not built
                 else Throwaway(caller, fp, ("ok.",), wait=gate_b))
            built.append(a)
            return a
        maker(d, build=build)
        paused, resume = threading.Event(), threading.Event()
        real = collab.clear_origin
        first = []

        def slow_clear(agent, root=None):
            if agent == APP and not first:
                first.append(1)
                built[0].kill.set()         # from now on its cancel returns
                paused.set()
                resume.wait(5)
            return real(agent, root)
        monkeypatch.setattr(collab, "clear_origin", slow_clear)
        t1 = give(d)
        _release(d)
        assert _until(lambda: built and built[0].started.is_set())
        d.locked = True
        try:
            d.collab.tick()                 # the lock cancels it on the board
            assert t1.state == "cancelled"
            gate_a.set()
            assert paused.wait(5), "the first task's cleanup is paused"
        finally:
            d.locked = False
        threading.Timer(1.0, resume.set).start()
        t2 = give(d, "sora", "second job")
        try:
            assert _poll_until(d, lambda: t2.state == "active", 8.0), t2.state
            assert _until(lambda: (collab.read_origin(APP, d.collab.root) or [{}])[0]
                          .get("id") == "sora", 3.0), collab.read_origin(APP, d.collab.root)
            assert resume.wait(3)
            time.sleep(0.3)
            assert (collab.read_origin(APP, d.collab.root) or [{}])[0].get("id") == "sora", \
                collab.read_origin(APP, d.collab.root)
        finally:
            resume.set()
            gate_b.set()
        settled(d, t2, "completed")

    def test_a_retry_that_returns_first_leaves_the_turn_to_the_tasks_own_end(self, dg,
                                                                              monkeypatch):
        """Item 2, the order: the retry returns while the task's own thread
        has not cleaned up yet; the turn is freed only after it has. Mutation:
        free the slot as soon as a retry returns (P2a)."""
        d = dg
        _fast_retries(monkeypatch, tries=5)
        link(d, "sora", APP, ("delegate",))
        gate_a = threading.Event()
        built = []

        def build(caller, fp):
            a = (Unkillable(caller, fp, ("Done.",), wait=gate_a) if not built
                 else Throwaway(caller, fp, ("ok.",)))
            built.append(a)
            return a
        maker(d, build=build)
        paused, resume = threading.Event(), threading.Event()
        real = d.collab._clear_origin_of
        first = []

        def slow(task):
            if threading.current_thread().name.startswith("task-") and not first:
                first.append(1)
                built[0].kill.set()
                paused.set()
                resume.wait(5)
            return real(task)
        monkeypatch.setattr(d.collab, "_clear_origin_of", slow)
        t1 = give(d)
        _release(d)
        assert _until(lambda: built and built[0].started.is_set())
        d.locked = True
        try:
            d.collab.tick()
            gate_a.set()
            assert paused.wait(5)
        finally:
            d.locked = False
        t2 = give(d, "sora", "second job")
        try:
            assert _poll_until(d, lambda: d.collab._stuck.get(APP, {}).get("stopped"), 3.0)
            for _ in range(10):
                d.collab.tick()
                time.sleep(0.02)
            assert t2.state == "pending" and APP in d.collab.side, \
                "the turn waits for the task's own end"
        finally:
            resume.set()
        assert _poll_until(d, lambda: t2.state == "completed"), t2.state
        assert APP not in d.collab._stuck and t1.state == "cancelled"
