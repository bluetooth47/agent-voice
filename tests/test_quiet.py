"""Multi-agent M10: quiet is not hung.

The silence watchdog killed a Codex turn while it generated images, and the
task came back "hung". The policy since: two limits, `idleTimeoutS` with
nothing in flight and max(idleTimeoutS, workTimeoutS) with something in
flight; "in flight" is a tool the adapter saw start and not finish, for
Codex any `item.started` without its `item.completed`, a pending crew call
(the keepalive), and for a delegated task the whole turn; never a child
process or CPU time; always a finite number of seconds; and the card says
"quiet for N min", elapsed silence, nothing more.

Everything here replays on a fake clock. The recordings in
tests/fixtures/quiet/ are real turns (each file says how it was made):

- codex-sleep-150.json: `item.started` for the command, then 149.9 s of
  nothing, then `item.completed`. Rule 3b is what keeps it alive.
- codex-image.json: the image call is not in the stream at all -- 23 s of
  nothing with no item open. Only rule 3d (a delegated task) covers it; a
  conversation turn keeps the idle limit, and that is said, not hidden.
- claude-quiet-150.json: not quiet. Claude Code writes a `tool_progress`
  heartbeat every 30 s while a foreground command runs.

The Codex cases go through `Codex.send()` itself, with the stream timed by
the fake clock and the watchdog checked every half second of it, as its
thread does; Claude's warm process is read by a pump thread, so its case
replays through `parse_line` and `watched`, the two calls send() makes, and
a separate test drives send() to show the calls are made.
"""
from __future__ import annotations

import io
import json
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

import failure
from adapters import base
from adapters.base import Chunk, Watchdog, watched

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "quiet"

#: A pid above any pid_max: stop_tree on it touches nothing real.
NO_PID = 4194304 + 4243


def recording(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text())


class Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


# --- replaying a Codex stream through Codex.send() ---------------------------------------------

class TimedStdout:
    """A child's stdout on the fake clock: each line arrives at its recorded
    time, and between lines the watchdog is checked every half second, as
    its own thread does. A kill closes the pipe: the iteration ends.
    `tail` seconds of silence follow the last line, for a stream that never
    finishes."""

    def __init__(self, lines, clock: Clock, dogs: list, tail: float = 0.0, probe=None):
        self.lines, self.clock, self.dogs, self.tail = lines, clock, dogs, tail
        self.probe = probe
        self.killed_at = None

    def _pass_to(self, t: float) -> bool:
        while self.clock.now + 0.5 <= t:
            self.clock.now += 0.5
            if self.probe:
                self.probe(self.clock.now)
            if self.dogs and self.dogs[-1].check():
                self.killed_at = self.clock.now
                return False
        self.clock.now = max(self.clock.now, t)
        return True

    def __iter__(self):
        for t, raw in self.lines:
            if not self._pass_to(t):
                return
            yield raw + "\n"
        if self.tail:
            self._pass_to(self.clock.now + self.tail)

    def close(self) -> None:
        pass


class FakeProc:
    def __init__(self, stdout) -> None:
        self.pid = NO_PID
        self.stdin = io.StringIO()
        self.stdout = stdout
        self.stderr = io.StringIO("")

    def poll(self):
        return None

    def wait(self, timeout=None):
        return 0

    def kill(self):
        pass

    def terminate(self):
        pass


@pytest.fixture
def codex_home(tmp_path, monkeypatch):
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "codex"))
    (tmp_path / "codex").mkdir()
    return tmp_path / "codex"


def drive_codex(monkeypatch, lines, *, idle=90.0, work=900.0, unattended=False,
                tail=0.0, ignore_begin=False, probe=None):
    """`lines` (time, dict) through a real Codex.send() on the fake clock.
    Returns (chunks, stdout, adapter)."""
    import adapters.codex as cx
    clock, dogs = Clock(), []

    class ClockDog(Watchdog):
        def __init__(self, proc, idle_s, **kw):
            super().__init__(proc, idle_s, clock=clock, start=False, **kw)
            dogs.append(self)

        if ignore_begin:
            def begin(self, key):           # the mutation the plan names
                pass

    stdout = TimedStdout([(t, json.dumps(line)) for t, line in lines], clock, dogs,
                         tail=tail, probe=probe)
    monkeypatch.setattr(cx, "Watchdog", ClockDog)
    monkeypatch.setattr(cx.subprocess, "Popen", lambda argv, **kw: FakeProc(stdout))
    a = cx.Codex()
    a.idle_timeout_s, a.work_timeout_s, a.unattended = idle, work, unattended
    chunks = list(a.send("hi", None))
    return chunks, stdout, a


def recorded(name: str) -> list:
    return [(row["t"], row["line"]) for row in recording(name)["lines"]
            if isinstance(row["line"], dict)]


def errors(chunks) -> list[str]:
    return [c.error for c in chunks if c.error]


def spoken_text(chunks) -> str:
    return "".join(c.text for c in chunks if c.text)


# --- the recordings say what they say -----------------------------------------------------------

def test_the_codex_command_is_one_open_item_across_the_whole_silence():
    lines = recorded("codex-sleep-150.json")
    started = [(t, m) for t, m in lines if m["type"] == "item.started"]
    assert [m["item"]["type"] for _, m in started] == ["command_execution"]
    t0, = (t for t, _ in started)
    t1, = (t for t, m in lines if m["type"] == "item.completed"
           and m["item"]["id"] == started[0][1]["item"]["id"])
    assert t1 - t0 > 140                # longer than the 90 s default
    assert not any(t0 < t < t1 for t, _ in lines), "nothing is written in between"


def test_the_image_call_is_not_in_the_codex_stream():
    """What decides 3b versus 3d: no item is open during the image's silence."""
    lines = recorded("codex-image.json")
    gaps = [(b[0] - a[0], a[1]) for a, b in zip(lines, lines[1:])]
    longest, before = max(gaps, key=lambda g: g[0])
    assert longest > 20
    open_items = set()
    for t, m in lines:
        if m is before:
            break
        item = m.get("item") or {}
        if m["type"] == "item.started":
            open_items.add(item.get("id"))
        elif m["type"] == "item.completed":
            open_items.discard(item.get("id"))
    if before["type"] == "item.completed":
        open_items.discard((before.get("item") or {}).get("id"))
    assert open_items == set()


def test_claude_code_heartbeats_while_its_command_runs():
    lines = recording("claude-quiet-150.json")["lines"]
    ts = [row["t"] for row in lines]
    assert max(b - a for a, b in zip(ts, ts[1:])) <= 30.5
    beats = [row["line"] for row in lines if isinstance(row["line"], dict)
             and row["line"].get("type") == "tool_progress"]
    assert len(beats) >= 4 and all(b.get("heartbeat") for b in beats)


# --- rule 3b: an open Codex item, replayed through send() ---------------------------------------

def test_a_recorded_150_s_command_is_not_killed_at_90(monkeypatch, codex_home):
    chunks, out, _ = drive_codex(monkeypatch, recorded("codex-sleep-150.json"))
    assert out.killed_at is None and errors(chunks) == []
    assert "DONE" in spoken_text(chunks)


def test_without_the_open_item_the_same_turn_dies_at_90(monkeypatch, codex_home):
    """The mutation: ignore begin(). It is the old watchdog, which is how
    Hazel's task came back "hung"."""
    chunks, out, _ = drive_codex(monkeypatch, recorded("codex-sleep-150.json"),
                                 ignore_begin=True)
    assert out.killed_at == pytest.approx(5.82 + 90, abs=0.5)
    assert errors(chunks) == ["codex stopped responding after 90s"]


# --- a quiet remote call: the recorded image turn ------------------------------------------------

def _stretched_image(seconds: float) -> list:
    """The recorded image turn with its silence (the invisible image call)
    stretched to `seconds`, as Hazel's several images were."""
    lines = recorded("codex-image.json")
    at = max(range(1, len(lines)), key=lambda i: lines[i][0] - lines[i - 1][0])
    shift = seconds - (lines[at][0] - lines[at - 1][0])
    return [(t + (shift if i >= at else 0), m) for i, (t, m) in enumerate(lines)]


def test_the_recorded_image_turn_finishes(monkeypatch, codex_home):
    chunks, out, _ = drive_codex(monkeypatch, recorded("codex-image.json"))
    assert out.killed_at is None and errors(chunks) == []
    assert "ready" in spoken_text(chunks)


def test_a_quiet_image_task_lives_and_its_silence_is_counted(monkeypatch, codex_home):
    """Rule 3d: as a delegated task the image turn runs under the working
    limit from its first line, finishes, and quiet_for() grows meanwhile."""
    seen = []
    holder = {}

    def probe(now):
        if "a" in holder:
            seen.append((now, holder["a"].quiet_for()))

    import adapters.codex as cx
    real = cx.Codex.__init__

    def keep(self, *a, **kw):
        real(self, *a, **kw)
        holder["a"] = self
    monkeypatch.setattr(cx.Codex, "__init__", keep)
    lines = _stretched_image(600)
    chunks, out, a = drive_codex(monkeypatch, lines, unattended=True, probe=probe)
    assert out.killed_at is None and errors(chunks) == []
    assert "ready" in spoken_text(chunks)
    at = max(range(1, len(lines)), key=lambda i: lines[i][0] - lines[i - 1][0])
    during = [q for now, q in seen if lines[at - 1][0] < now < lines[at][0]]
    assert during == sorted(during) and len(set(during)) == len(during), "it only grows"
    assert during[0] <= 0.5 and during[-1] >= 599
    assert a.quiet_for() is None, "a finished turn is not quiet"


def test_the_same_quiet_call_in_a_conversation_keeps_the_idle_limit(monkeypatch, codex_home):
    """Nothing in the stream says the image call is running, so a
    conversation turn is judged as today -- and says which limit it hit."""
    chunks, out, _ = drive_codex(monkeypatch, _stretched_image(600))
    assert out.killed_at == pytest.approx(5.39 + 90, abs=0.5)
    err, = errors(chunks)
    assert failure.classify(err) == "hung"
    assert failure.spoken("hung", "codex", err) == "Codex said nothing for 90 seconds, so I stopped it."


# --- a stuck helper: a start and never a finish ---------------------------------------------------

STUCK = [(1.0, {"type": "thread.started", "thread_id": "t"}),
         (1.1, {"type": "turn.started"}),
         (2.0, {"type": "item.started",
                "item": {"id": "item_0", "type": "command_execution", "status": "in_progress"}})]


def test_a_stuck_helper_is_killed_at_the_working_limit(monkeypatch, codex_home):
    """Not before and not never: rule 5."""
    chunks, out, _ = drive_codex(monkeypatch, STUCK, tail=10_000)
    assert out.killed_at == pytest.approx(2.0 + 900, abs=0.5)
    err, = errors(chunks)
    assert err == "codex stopped responding after 900s (the working limit)"
    assert failure.classify(err) == "hung_work"
    assert failure.spoken("hung_work", "codex", err) == \
        "Codex was quiet for 15 minutes with something it started unfinished, so I stopped it."


def test_a_stuck_helper_without_begin_dies_at_the_idle_limit(monkeypatch, codex_home):
    """The mutation: ignore begin()."""
    _, out, _ = drive_codex(monkeypatch, STUCK, tail=10_000, ignore_begin=True)
    assert out.killed_at == pytest.approx(2.0 + 90, abs=0.5)


# --- 600 and 120: starting work never shortens a deadline ----------------------------------------

def test_an_idle_limit_of_600_outlasts_a_working_limit_of_120(monkeypatch, codex_home):
    seen = {}

    def probe(now):
        seen[now] = True

    _, out, _ = drive_codex(monkeypatch, STUCK, idle=600, work=120, tail=10_000, probe=probe)
    assert 2.0 + 599 in seen, "still alive at 599 seconds"
    assert out.killed_at == pytest.approx(2.0 + 600, abs=0.5)


def test_the_limit_is_the_larger_of_the_two():
    dog = Watchdog(None, 600, work_s=120, clock=Clock(), start=False)
    dog.begin("x")
    assert dog.limit() == 600       # the mutation, work_s alone, gives 120
    dog = Watchdog(None, 90, work_s=900, clock=Clock(), start=False)
    assert dog.limit() == 90
    dog.begin("x")
    assert dog.limit() == 900


# --- no signal at all -----------------------------------------------------------------------------

QUIET = [(1.0, {"type": "thread.started", "thread_id": "t"}),
         (1.1, {"type": "turn.started"})]


def test_no_signal_in_a_conversation_is_the_idle_limit(monkeypatch, codex_home):
    _, out, _ = drive_codex(monkeypatch, QUIET, tail=10_000)
    assert out.killed_at == pytest.approx(1.1 + 90, abs=0.5)


def test_no_signal_in_a_delegated_task_is_the_working_limit(monkeypatch, codex_home):
    """Rule 3d, and rule 6: nothing was seen in flight, so the sentence
    claims no step, only the task."""
    chunks, out, _ = drive_codex(monkeypatch, QUIET, tail=10_000, unattended=True)
    assert out.killed_at == pytest.approx(1.1 + 900, abs=0.5)
    err, = errors(chunks)
    assert err == "codex stopped responding after 900s (the working limit, on a task)"
    assert failure.classify(err) == "hung_task"
    assert failure.spoken("hung_task", "codex", err) == \
        "Codex was quiet for 15 minutes on a task, so I stopped it."


def test_a_delegated_task_with_a_step_open_names_the_step(monkeypatch, codex_home):
    """What is known wins: a task stopped with an item still open says so."""
    chunks, _, _ = drive_codex(monkeypatch, STUCK, tail=10_000, unattended=True)
    err, = errors(chunks)
    assert err == "codex stopped responding after 900s (the working limit)"
    assert failure.classify(err) == "hung_work"


def test_a_program_with_one_limit_ignores_the_task_flag():
    """Rule 3d is a Watchdog argument only Codex and Claude Code pass; with
    no working limit it changes nothing."""
    clock = Clock()
    dog = Watchdog(None, 90, unattended=True, clock=clock, start=False)
    clock.now = 90
    assert dog.check() and dog.fired_after == 90 and not dog.fired_working


# --- a turn asked to make a plan -----------------------------------------------------------------

def test_a_codex_turn_asked_to_plan_writes_no_todo_list():
    """Review round 1 asked whether `todo_list` stays open for a whole turn.
    Recorded: `codex exec` offers no plan tool, so no todo_list item comes,
    every item is started and completed together, and nothing is in flight
    between them or at the end. Rule 3b is unchanged ("whatever its type"):
    if a later Codex does open a todo_list for a whole turn, a hang inside
    it is stopped at workTimeoutS -- bounded, as the next test holds."""
    lines = recorded("codex-plan.json")
    types = {(m.get("item") or {}).get("type") for _, m in lines}
    assert "todo_list" not in types and "plan" not in types
    clock = Clock()
    dog = Watchdog(None, 90, work_s=900, clock=clock, start=False)
    import adapters.codex as cx
    open_at = []
    for t, m in lines:
        if m["type"].startswith("item."):
            cx.watch_item(dog, m["type"], m["item"])
        open_at.append(dog.in_flight())
    assert open_at[-1] is False and not dog.in_flight()
    assert sum(open_at) == 3, "only each command, for the instant it ran"


def test_a_todo_list_open_all_turn_is_still_bounded(monkeypatch, codex_home):
    plan = STUCK[:2] + [(2.0, {"type": "item.started",
                               "item": {"id": "item_0", "type": "todo_list", "items": []}})]
    chunks, out, _ = drive_codex(monkeypatch, plan, tail=10_000)
    assert out.killed_at == pytest.approx(2.0 + 900, abs=0.5)


# --- an unbalanced stream -------------------------------------------------------------------------

def test_an_unbalanced_stream_never_leaves_work_in_flight():
    clock = Clock()
    dog = Watchdog(None, 90, work_s=900, clock=clock, start=False)
    dog.end("never-started")
    assert not dog.in_flight()
    dog.begin("a")
    dog.begin("a")                  # two starts for one id
    dog.end("a")
    assert not dog.in_flight() and dog.limit() == 90
    dog.begin("")                   # no id: nothing to match, nothing held
    dog.begin(None)
    assert not dog.in_flight()
    list(watched(dog, [Chunk(tool_done="ghost"),
                       Chunk(activity={"name": "Bash", "id": "b1"}),
                       Chunk(activity={"name": "Bash", "id": "b1"}),
                       Chunk(tool_done="b1")]))
    assert not dog.in_flight()


def test_an_open_set_still_ends_in_seconds():
    """Rule 5: however many are open, the limit is a number."""
    clock = Clock()
    dog = Watchdog(None, 90, work_s=3600, clock=clock, start=False)
    for i in range(1000):
        dog.begin(f"i{i}")
    clock.now = 3599.9
    assert not dog.check()
    clock.now = 3600
    assert dog.check()


# --- Claude Code: what send() does with each line ------------------------------------------------

def _claude_replay(lines, *, idle=90.0, work=900.0, tail=0.0, ignore_begin=False):
    from adapters.claude_code import parse_line
    clock = Clock()
    dog = Watchdog(None, idle, work_s=work, clock=clock, start=False)
    if ignore_begin:
        dog.begin = lambda key: None
    for t, msg in lines:
        while clock.now + 0.5 <= t:
            clock.now += 0.5
            if dog.check():
                return clock.now, dog
        clock.now = t
        dog.poke()
        if msg.get("type") != "result":
            list(watched(dog, parse_line(msg)))
    end = clock.now + tail
    while clock.now + 0.5 <= end:
        clock.now += 0.5
        if dog.check():
            return clock.now, dog
    return None, dog


def test_claude_code_keeps_a_150_s_command_alive_even_at_30():
    """Its heartbeats poke the watchdog every 30 s; the open tool lifts the
    limit too, so even the 30 s minimum does not stop it."""
    killed, dog = _claude_replay(recorded("claude-quiet-150.json"), idle=30)
    assert killed is None and not dog.in_flight()


def test_a_claude_tool_that_stops_heartbeating_gets_the_working_limit():
    """The recorded turn cut off after its tool_use and first heartbeat."""
    lines = recorded("claude-quiet-150.json")
    cut = next(i for i, (_, m) in enumerate(lines) if m.get("type") == "tool_progress")
    killed, _ = _claude_replay(lines[:cut + 1], tail=10_000)
    assert killed == pytest.approx(lines[cut][0] + 900, abs=0.5)
    killed, _ = _claude_replay(lines[:cut + 1], tail=10_000, ignore_begin=True)
    assert killed == pytest.approx(lines[cut][0] + 90, abs=0.5)


class ClaudeProc(FakeProc):
    def __init__(self, lines):
        super().__init__(io.StringIO("".join(json.dumps(m) + "\n" for m in lines)))


def test_claude_send_tells_its_watchdog_each_tool(monkeypatch):
    """The calls themselves: send() hands the working limit and the task
    flag to its watchdog, and begin/end with each tool's id."""
    import adapters.claude_code as cc
    calls, made = [], []

    class Spy(Watchdog):
        def __init__(self, proc, idle_s, **kw):
            super().__init__(proc, idle_s, start=False, **kw)
            made.append(kw)

        def begin(self, key):
            calls.append(("begin", key))
            super().begin(key)

        def end(self, key):
            calls.append(("end", key))
            super().end(key)

    lines = [m for _, m in recorded("claude-quiet-150.json")]
    monkeypatch.setattr(cc, "Watchdog", Spy)
    monkeypatch.setattr(cc.subprocess, "Popen", lambda argv, **kw: ClaudeProc(lines))
    a = cc.ClaudeCode()
    a.keep_warm_s = 0
    a.idle_timeout_s, a.work_timeout_s, a.unattended = 60.0, 1200.0, True
    chunks = list(a.send("hi", None))
    assert any(c.done for c in chunks)
    assert made == [{"work_s": 1200.0, "unattended": True}]
    tool_id = next(m["message"]["content"][0]["id"] for m in lines
                   if m.get("type") == "assistant"
                   and m["message"]["content"][0].get("type") == "tool_use")
    assert ("begin", tool_id) in calls and ("end", tool_id) in calls


# --- a pending crew call: the keepalive -----------------------------------------------------------

def test_a_pending_crew_call_longer_than_idle_does_not_trip_it(monkeypatch):
    """The existing keepalive in collab._run_call pokes the caller's
    watchdog every five seconds while the call waits. Five seconds pass on
    the fake clock each time it waits, and the watchdog is checked then."""
    import collab
    clock = Clock()
    dog = Watchdog(None, 90, work_s=900, clock=clock, start=False)
    fired = []

    class Tick(threading.Event):
        def wait(self, timeout=None):
            if timeout is None:
                return super().wait()
            clock.now += timeout
            fired.append(dog.check())
            return super().wait(0.001)

    class Threading:
        Event = Tick

        def __getattr__(self, name):
            return getattr(threading, name)

    monkeypatch.setattr(collab, "threading", Threading())
    p = SimpleNamespace(id="sora", agent=SimpleNamespace(watchdog=dog), turn_id=7,
                        answering=True, interrupt=threading.Event())
    rt = collab.Runtime.__new__(collab.Runtime)
    rt._crew = lambda: SimpleNamespace(quarantined=set(), ok=True)

    def slow_answer(p, crew):
        deadline = threading.Event()
        while clock.now < 300 and not deadline.wait(0.001):
            pass
        return "Theo, Hazel"
    rt._list_agents = slow_answer
    got = []
    rt._run_call({"tool": "list_agents", "args": {}}, p, 7, got.append)
    assert got == [{"ok": True, "text": "Theo, Hazel"}]
    assert clock.now >= 300 > 90 and not any(fired) and not dog.fired


# --- the card's mark and the daemon's side --------------------------------------------------------

class Busy:
    def __init__(self, quiet, busy=True):
        self.busy = busy
        self.agent = SimpleNamespace(quiet_for=lambda: quiet)


@pytest.mark.parametrize("quiet,busy,want", [
    (None, True, ()), (59.9, True, ()), (60.0, True, ({"kind": "quiet", "minutes": 1},)),
    (185.0, True, ({"kind": "quiet", "minutes": 3},)), (600.0, False, ())])
def test_the_card_says_how_long_it_has_been_quiet(quiet, busy, want):
    from wake_listen import Daemon
    d = Daemon.__new__(Daemon)
    assert d._quiet_marks(Busy(quiet, busy)) == want


def test_the_mark_reads_elapsed_silence_and_nothing_else():
    import hud_cards
    src = (Path(__file__).resolve().parent.parent / "ui" / "HudCard.qml").read_text()
    assert '"Quiet for " + (m.minutes || 1) + " min"' in src
    assert "quiet" in hud_cards.MARK_KINDS


def test_quiet_for_is_none_without_a_turn_or_with_nothing_in_flight():
    clock = Clock()
    from adapters.codex import Codex
    a = Codex()
    assert a.quiet_for() is None
    a.watchdog = Watchdog(None, 90, work_s=900, clock=clock, start=False)
    clock.now = 70
    assert a.quiet_for() is None            # nothing in flight: no mark
    a.watchdog.begin("x")
    assert a.quiet_for() == 70
    a.watchdog.stop()
    assert a.quiet_for() is None            # the turn is over


def test_a_running_agent_takes_a_new_working_limit_without_a_new_process(cfg_factory):
    from adapters.codex import Codex
    from wake_listen import Daemon
    d = Daemon.__new__(Daemon)
    d.cfg, d._said = cfg_factory(mainWorkTimeoutS=1200), {}
    a = Codex()
    p = SimpleNamespace(main=True, id="", label="main", name="main")
    d.apply_launch(a, p)
    assert a.work_timeout_s == 1200.0
    d.cfg = cfg_factory(mainWorkTimeoutS=300)
    assert d.apply_launch(a, p) is False, "a plain attribute: the process stays"
    assert a.work_timeout_s == 300.0


def test_a_new_working_limit_does_not_rebuild_the_agent(cfg_factory, monkeypatch):
    from wake_listen import Daemon, Persona
    d = Daemon.__new__(Daemon)
    built = []
    monkeypatch.setattr(Daemon, "_build_persona", lambda self, p, spec: built.append(spec))
    spec = cfg_factory(voiceAgents=[{"name": "sora", "id": "sora"}]).agents()[0]
    p = Persona("sora", spec)
    p.spec, p.agent, p.id, p.label = spec, object(), "sora", "Sora"
    new = cfg_factory(voiceAgents=[{"name": "sora", "id": "sora",
                                    "workTimeoutS": 1800}]).agents()[0]
    d._rebuild_persona(p, new)
    assert built == [] and p.spec == new


@pytest.mark.parametrize("raw,want", [(5, 120), (9000, 3600), (900.7, 900), (True, 900),
                                      ("900", 900), (None, 900), (float("inf"), 900),
                                      (1800, 1800)])
def test_the_working_limit_is_held_in_bounds(raw, want):
    from runtime import work_timeout_choice
    assert work_timeout_choice(raw) == want


def test_runinfo_says_which_programs_have_two_limits():
    import runinfo
    from adapters.codex import Codex
    from adapters.gemini import Gemini
    c = Codex()
    c.idle_timeout_s, c.work_timeout_s = 600.0, 120.0
    assert runinfo.record_for(c)["timeouts"] == {"idle_s": 600.0, "work_s": 600.0}
    g = Gemini()
    assert "work_s" not in runinfo.record_for(g)["timeouts"]


def test_only_programs_with_a_recording_have_two_limits():
    from adapters import antigravity, claude_code, cli_agent, codex, gemini
    assert claude_code.ClaudeCode.watches_work and codex.Codex.watches_work
    for module in (gemini, antigravity, cli_agent):
        for name in dir(module):
            cls = getattr(module, name)
            if isinstance(cls, type) and issubclass(cls, base.Adapter) \
                    and cls.__module__ == module.__name__:
                assert cls.watches_work is False, cls


@pytest.mark.parametrize("task", [None, SimpleNamespace(frm="sora", to="main", id="t1",
                                                         kind="delegate", report_back=False)])
def test_a_delegated_turn_reaches_the_watchdog_as_unattended(daemon, monkeypatch, codex_home,
                                                              task):
    """Rule 3d through the real path: Daemon.answer() on a Codex adapter,
    with the persona's task set and not, and what its Watchdog was built
    with."""
    import adapters.codex as cx
    built = []

    class Spy(Watchdog):
        def __init__(self, proc, idle_s, **kw):
            super().__init__(proc, idle_s, start=False, **kw)
            built.append(kw.get("unattended"))

    lines = [{"type": "thread.started", "thread_id": "t"},
             {"type": "item.completed", "item": {"id": "item_0", "type": "agent_message",
                                                 "text": "OK."}},
             {"type": "turn.completed"}]
    monkeypatch.setattr(cx, "Watchdog", Spy)
    monkeypatch.setattr(cx.subprocess, "Popen", lambda argv, **kw: FakeProc(
        io.StringIO("".join(json.dumps(m) + "\n" for m in lines))))
    daemon.agent = cx.Codex()
    daemon._main.task = task
    daemon.answer("do the thing", {"transcript": "do the thing"})
    assert built == [task is not None]


def test_the_flag_does_not_outlive_its_turn(daemon, monkeypatch, codex_home):
    """The same adapter, a task's turn and then the person's own."""
    import adapters.codex as cx
    built = []

    class Spy(Watchdog):
        def __init__(self, proc, idle_s, **kw):
            super().__init__(proc, idle_s, start=False, **kw)
            built.append(kw.get("unattended"))
    lines = [{"type": "thread.started", "thread_id": "t"},
             {"type": "item.completed", "item": {"id": "item_0", "type": "agent_message",
                                                 "text": "OK."}},
             {"type": "turn.completed"}]
    monkeypatch.setattr(cx, "Watchdog", Spy)
    monkeypatch.setattr(cx.subprocess, "Popen", lambda argv, **kw: FakeProc(
        io.StringIO("".join(json.dumps(m) + "\n" for m in lines))))
    daemon.agent = cx.Codex()
    for task in (SimpleNamespace(frm="sora", to="main", id="t1", kind="delegate",
                                 report_back=False), None):
        daemon._main.task = task
        daemon.answer("do the thing", {"transcript": "do the thing"})
    assert built == [True, False]


@pytest.mark.parametrize("unattended, opened, want", [
    (True, False, "on a task"), (True, True, "limit)"), (False, False, "limit)"),
    (False, True, "limit)")])
def test_only_a_task_is_called_one(unattended, opened, want):
    """A step that ends as the limit fires leaves none open; the person's
    own turn was then said to be "on a task"."""
    dog = SimpleNamespace(fired_after=600.0, idle_s=90, fired_working=True,
                          fired_open=opened, unattended=unattended)
    text = base.hung_error("Codex", dog)
    assert want in text and ("on a task" in text) == (want == "on a task")
