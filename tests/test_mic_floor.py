"""One mic floor (multi-agent plan M3).

With open mic on, every way of addressing an agent moves the floor to it,
and unnamed speech goes to the floor and nowhere else. One utterance has one
recipient, by one rule (`mic_floor.recipient`, M7's five routing rules).

Three layers, as the plan asks:

- the pure module, on a fake clock: who holds the floor after each `how`,
  the Guide's pin, `gone`, expiry, and the routing table;
- the real frame loop (`tests/frame_loop.py`, `Daemon.run` over a scripted
  microphone) for the paths a unit test cannot see: a wake heard while the
  holder works, a bare name, a follow-up window, a held wake;
- the real `bin/agentvoice` for the switch, with the argv each QML switch
  runs read out of the QML, the command file it writes handed to the
  daemon, and the state file read afterwards (finding 11).

Nothing here needs numpy or a microphone.
"""
from __future__ import annotations

import itertools
import json
import os
import re
import subprocess
import threading
from pathlib import Path

import pytest

import mic_floor
from mic_floor import HOWS, MicFloor, pick, recipient

ROOT = Path(__file__).resolve().parent.parent


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def floor(clock=None, idle=60.0):
    return MicFloor(clock=clock or Clock(), idle_s=lambda holder: idle)


A, B, C, GUIDE = "theo", "sora", "hazel", "guide"


# --- the pure module ------------------------------------------------------------

class TestWhoHoldsIt:
    @pytest.mark.parametrize("how", sorted(HOWS))
    def test_every_how_moves_it_while_open(self, how):
        f = floor()
        f.start(A)
        gen = f.gen
        assert f.address(B, how) is True
        assert f.holder is B and f.gen == gen + 1

    @pytest.mark.parametrize("how", sorted(HOWS))
    def test_nothing_moves_while_off(self, how):
        """Nor is anything remembered: an agent addressed while open mic is
        off is the daemon's "last spoken to", never the last holder."""
        f = floor()
        assert f.address(B, how) is False
        assert f.holder is None and not f.open
        assert f.last is None

    def test_the_last_holder_is_one_that_held_it(self):
        f = floor()
        f.start(A)
        f.address(B, "name")
        f.end("turned off")
        f.address(C, "wake")
        assert f.last is B

    def test_the_holder_named_again_starts_the_idle_time_again(self):
        clock = Clock()
        f = floor(clock)
        f.start(A)
        clock.now += 50
        gen = f.gen
        assert f.address(A, "name") is False
        assert f.until == clock.now + 60 and f.gen == gen

    @pytest.mark.parametrize("what", ["reply", "finished", "announcement",
                                      "result", "delegated", "typed", "task", ""])
    def test_nothing_else_is_a_way_of_addressing_an_agent(self, what):
        """A finished reply, an announcement, a delegated result and a typed
        message cannot move the floor: they are not a `how`, and asking with
        one is an error rather than a quiet no."""
        f = floor()
        f.start(A)
        with pytest.raises(ValueError):
            f.address(B, what)
        assert f.holder is A

    def test_the_list_is_the_whole_set(self):
        assert HOWS == {"wake", "name", "bare-name", "talk", "pass", "continue"}

    def test_the_guide_pins_it(self):
        """A named agent takes its turn; the floor stays the Guide's, and
        what was held before the Guide is still what a switch picks."""
        f = floor()
        f.start(A)
        f.start(GUIDE, pin=True)
        for how in sorted(HOWS):
            assert f.address(B, how) is False
            assert f.holder is GUIDE
        assert f.last is A
        f.end("you ended it")
        assert not f.pinned

    def test_a_generation_that_moved_on_moves_nothing(self):
        """M4b's pass: only if nothing moved the floor since it was read."""
        f = floor()
        f.start(A)
        seen = f.gen
        f.address(C, "wake")
        assert f.address(B, "pass", expect=seen) is False
        assert f.holder is C
        assert f.address(B, "pass", expect=f.gen) is True

    def test_gone(self):
        f = floor()
        f.start(B)
        assert f.gone(B) is True
        assert not f.open and f.why == "its agent is gone" and f.last is None
        f.start(A)
        f.address(C, "name")
        assert f.gone(A) is False and f.holder is C

    def test_it_expires_on_the_clock(self):
        clock = Clock()
        f = floor(clock, idle=600)
        f.start(A)
        clock.now += 599
        assert not f.expired()
        f.touch()
        clock.now += 599
        assert not f.expired()
        clock.now += 2
        assert f.expired()

    def test_end_says_why_and_moves_the_generation(self):
        f = floor()
        f.start(A)
        gen = f.gen
        assert f.end("turned off") is A
        assert f.why == "turned off" and f.gen == gen + 1 and f.until == 0.0
        assert f.end("again") is None and f.why == "turned off"

    def test_the_woken_mark_lasts_a_few_seconds(self):
        clock = Clock()
        f = floor(clock)
        f.address(B, "wake")
        assert f.woken() is B
        clock.now += mic_floor.WOKEN_S
        assert f.woken() is None
        assert f.expire_woken() is True and f.expire_woken() is False

    def test_unnamed_speech_goes_to_the_holder(self):
        f = floor()
        assert f.unnamed() is None
        f.start(A)
        f.address(B, "bare-name")
        assert f.unnamed() is B


class TestOneAtATime:
    def test_a_move_racing_a_close_leaves_it_closed(self):
        """The run loop's address() and a lock seen on the speech watcher's
        thread (end()) at once. address() reads the holder and then sets
        it; without the floor's lock a close landing in between was undone
        and the open mic reopened behind the lock."""
        entered, go = threading.Event(), threading.Event()
        blocking = []

        def idle(holder):
            if blocking:
                entered.set()
                go.wait(2.0)
            return 60.0
        f = MicFloor(clock=Clock(), idle_s=idle)
        f.start(A)
        blocking.append(True)
        mover = threading.Thread(target=f.address, args=(B, "name"))
        mover.start()
        assert entered.wait(2.0)
        blocking.clear()
        closer = threading.Thread(target=f.end, args=("the screen locked",))
        closer.start()
        closer.join(0.2)        # with the lock it waits for the move
        go.set()
        mover.join(2.0)
        closer.join(2.0)
        assert not mover.is_alive() and not closer.is_alive()
        assert not f.open and f.holder is None and f.why == "the screen locked"


class TestRoutingTable:
    """Every combination of a name in the transcript, a wake hit, confirmed
    or not, and a holder: the one recipient M7's rules say, or none."""

    @pytest.mark.parametrize("named,woken,confirmed,holder", list(itertools.product(
        [None, A, B, C], [None, A, B, C], [True, False], [None, A, B])))
    def test_every_combination(self, named, woken, confirmed, holder):
        got = recipient(named, woken, confirmed, holder)
        if named is not None:
            want = named                              # rule 2
        elif woken is not None and confirmed:
            want = woken                              # rule 3
        elif woken is not None:
            want = None                               # rule 4
        else:
            want = holder                             # rule 5
        assert got is want

    def test_a_name_beats_a_wake_for_someone_else(self):
        assert recipient(C, B, True, A) is C

    def test_an_unconfirmed_wake_never_falls_through_to_the_holder(self):
        assert recipient(None, B, False, A) is None


class TestWhoTheSwitchPicks:
    def test_asked(self):
        assert pick(B, A, C, "main") is B

    def test_off_wake_sora_type_to_hazel_switch_on_is_hazel(self, crew):
        """The reviewer's case, through the daemon: with open mic off, Sora
        woken and then a message typed to Hazel; the switch with no agent
        opens it for Hazel, the last spoken to, because Sora never held the
        floor. Had Sora held it before, she is the last holder."""
        d = crew
        d.enabled, d.locked, d.yielded = True, False, False
        d.pipe = crew_pipe(heard="sora")
        sora, hazel = d.crew["sora"], d.crew["hazel"]
        d._send(d._woken(), "check the build", {}, {}, kind="wake", woken=sora)
        d._send(hazel, "and the docs", {}, {}, typed=True)
        assert d.sent == [("Sora", "check the build"), ("Hazel", "and the docs")]
        d.apply_open_mic_command("open-mic on")
        assert d.open_mic is hazel
        d.start_open_mic(sora, say=False)
        d.apply_open_mic_command("open-mic off")
        d._send(hazel, "one more", {}, {}, typed=True)
        d.apply_open_mic_command("open-mic on")
        assert d.open_mic is sora

    def test_the_last_holder_then_the_last_spoken_to_then_main(self):
        assert pick(None, A, C, "main") is A
        assert pick(None, None, C, "main") is C
        assert pick(None, None, None, "main") == "main"

    def test_one_that_is_gone_is_passed_over(self):
        assert pick(None, A, C, "main", alive=lambda a: a is not A) is C
        assert pick(None, A, C, "main", alive=lambda a: False) == "main"


# --- the real frame loop ----------------------------------------------------------

@pytest.fixture
def crew(daemon, monkeypatch):
    """Theo (the main agent), Sora and Hazel, crew mode, built by hand; every
    dispatch recorded rather than run, so the routing is what is counted."""
    from crew import Persona
    d = daemon
    d._main.name, d._main.label = "theo", "Theo"
    d.agent.posture = lambda level: f"{level} here"
    for name in ("sora", "hazel"):
        q = d.crew[name] = Persona(name, {"name": name, "id": name, "label": name.title()})
        q.agent = d.agent
    d.sent = []

    def dispatch(p, text, last, clock=None, typed=False, command=None):
        d.sent.append((p.label, text))
        d._last_target = p
        return True
    monkeypatch.setattr(d, "dispatch", dispatch)
    gates = []

    def busy(p):
        gate = threading.Event()
        gates.append(gate)
        p.thread = threading.Thread(target=gate.wait, args=(30,), daemon=True)
        p.thread.start()
        p.state = "thinking"
        return gate
    d.busy = busy
    yield d
    for g in gates:
        g.set()


def crew_pipe(*said, feed_wake=None, heard="sora"):
    """A frame_loop.Pipe for three agents whose utterances say `said` in
    turn, the last one again for any after it: a window may open (and make
    its utterance) before the frames that will be spoken into it."""
    import frame_loop

    class Pipe(frame_loop.Pipe):
        def new_utterance(self, names=()):
            self.said = texts.pop(0) if len(texts) > 1 else texts[0]
            return super().new_utterance(names)
    texts = list(said or ("what time is it",))
    pipe = Pipe(feed_wake=feed_wake)
    pipe.names = ("theo", "sora", "hazel")
    pipe.conversation = False
    pipe.heard_phrase = heard
    return pipe


def utterance(n_loud=4, n_quiet=6):
    import frame_loop
    return [frame_loop.LOUD] * n_loud + [frame_loop.QUIET] * n_quiet


def test_a_wake_for_b_while_a_holds_the_open_mic_moves_it(crew, monkeypatch):
    """F6 as a test. Open mic on Theo, who is busy; the wake engine hears
    Sora; Sora answers. Theo then finishes, and the next unnamed sentence
    is Sora's: the wake moved the floor. Before M3 it went to Theo, because
    only a name found in the transcript moved it. The mutation is removing
    the address() call from _woken()."""
    import frame_loop
    d = crew
    theo = d.busy(d._main)
    pipe = crew_pipe("what time is it", "and tomorrow", feed_wake=frame_loop.wake_on(4))

    def theo_finishes():
        theo.set()
        d._main.thread.join(1)
    items = [lambda: d.start_open_mic(d._main, say=False)]
    items += [frame_loop.QUIET] * 3 + utterance()
    items += [theo_finishes] + [frame_loop.QUIET] * 2 + utterance()
    items += [frame_loop.stop()]
    frame_loop.drive(d, monkeypatch, items, pipe=pipe)
    assert d.sent == [("Sora", "what time is it"), ("Sora", "and tomorrow")], d.sent
    assert d.open_mic is d.crew["sora"]


def test_a_bare_name_in_an_open_window_moves_nothing(crew, monkeypatch):
    """F9 made "Sora." alone move the floor from anywhere. Multi-agent M7b
    took that back inside a window (the person's decision, 2026-12-11):
    told the agents' names, Whisper writes "Sorta." as "Sora." (FINDINGS
    §63), so a bare name in Theo's open-mic window moves nothing and sends
    nothing, and the next unnamed sentence is still Theo's. A bare name as
    a wake word still moves it (the next test, and test_window_names)."""
    import frame_loop
    d = crew
    pipe = crew_pipe("Sora.", "check the build")
    items = [lambda: d.start_open_mic(d._main, say=False)]
    items += [frame_loop.QUIET] * 2 + utterance() + [frame_loop.QUIET] * 2 + utterance()
    items += [frame_loop.stop()]
    frame_loop.drive(d, monkeypatch, items, pipe=pipe)
    assert d.sent == [("Theo", "check the build")], d.sent
    assert d.open_mic is d._main


def test_a_bare_name_with_open_mic_off_opens_that_agents_window(crew, monkeypatch, capsys):
    """With open mic off the floor is only ever a window: the name opens
    Sora's, and the sentence said into it is hers."""
    import frame_loop
    d = crew
    pipe = crew_pipe("Sora.", "check the build", feed_wake=frame_loop.wake_on(3),
                     heard="theo")
    items = [frame_loop.QUIET] * 2 + utterance() + [frame_loop.QUIET] * 2 + utterance()
    items += [frame_loop.stop()]
    payloads, _ = frame_loop.drive(d, monkeypatch, items, pipe=pipe)
    assert d.sent == [("Sora", "check the build")], d.sent
    assert d.open_mic is None
    assert "listening for Sora" in capsys.readouterr().out
    floors = [p.get("floor") for _t, p in payloads if (p.get("floor") or {}).get("id") == "sora"]
    assert floors and all(f["open"] is False for f in floors), floors


@pytest.mark.parametrize("open_mic", [True, False])
def test_a_reply_from_someone_else_opens_no_window_of_its_own(crew, monkeypatch, open_mic):
    """D3: with open mic on, the window after a reply is the holder's, so a
    reply from Sora while Theo holds the floor opens none for Sora. With
    open mic off, Sora's follow-up window opens as it always did."""
    import frame_loop
    d = crew
    d.busy(d._main)
    sora = d.crew["sora"]
    pipe = crew_pipe()
    pipe.conversation = True

    def sora_answered():
        sora.follow_up, sora.finished_at = True, frame_loop._time.time()
    items = ([lambda: d.start_open_mic(d._main, say=False)] if open_mic else [])
    items += [frame_loop.QUIET] * 2
    clock = frame_loop.Clock()
    items += [lambda: setattr(sora, "finished_at", clock.now),
              lambda: setattr(sora, "follow_up", True)]
    items += [frame_loop.QUIET] * 4 + [frame_loop.stop()]
    payloads, _ = frame_loop.drive(d, monkeypatch, items, pipe=pipe, clock=clock)
    sora_windows = [p for _t, p in payloads
                    if p["state"] == "followup" and p.get("who") == "sora"]
    if open_mic:
        assert not sora_windows, sora_windows
        assert not sora.follow_up
        assert d.open_mic is d._main
    else:
        assert sora_windows and sora_windows[0].get("window") == "followup"


def test_a_lock_ends_a_moved_floor_and_nothing_reopens_it(crew, monkeypatch):
    """The floor moved to Sora by a wake, then `agentvoice lock`: the open
    mic is off within one frame and says why, the `woken` mark goes with
    it, and `agentvoice unlock` opens nothing (no floor state is saved and
    restored around a lock). Before M3 the run loop never asked
    open_mic_due() while locked, so the open mic came back at the unlock.
    (The lock's stop drains the echo from the scripted queue, actions and
    all: hence the quiet frames before anything is read back.)"""
    import frame_loop
    d = crew
    d.busy(d._main)
    pipe = crew_pipe(feed_wake=frame_loop.wake_on(3))
    seen = {}
    clock = frame_loop.Clock()
    real_end, real_lock = d._mic_floor.end, d.apply_lock_command
    inside = []

    def end(why):
        seen.setdefault("closed", (bool(inside), d.locked, why))
        return real_end(why)

    def apply_lock_command(cmd):
        inside.append(cmd)
        try:
            return real_lock(cmd)
        finally:
            inside.pop()
    monkeypatch.setattr(d._mic_floor, "end", end)
    monkeypatch.setattr(d, "apply_lock_command", apply_lock_command)
    items = [lambda: d.start_open_mic(d._main, say=False)]
    items += [frame_loop.QUIET] * 2 + [frame_loop.LOUD] * 2
    items += [lambda: seen.setdefault("moved", d.open_mic)]
    items += [frame_loop.command("lock"), lambda: seen.setdefault("lock", clock.now)]
    items += [frame_loop.LOUD] * 4 + [frame_loop.stop()]
    payloads, _ = frame_loop.drive(d, monkeypatch, items, pipe=pipe, clock=clock)
    assert seen["moved"] is d.crew["sora"]
    told, locked, why = seen["closed"]
    assert locked and why == "the screen locked"
    assert told, "not closed by the lock itself, on its own frame"
    assert d._mic_floor._woken is None
    assert d.open_mic is None and d.sent == []
    # The unlock, driven again (the lock's echo drain took the rest).
    unlock_at = clock.now
    items = [frame_loop.command("unlock")] + [frame_loop.QUIET] * 8 + [frame_loop.stop()]
    more, _ = frame_loop.drive(d, monkeypatch, items, pipe=pipe, clock=clock)
    after = [p for t, p in payloads + more if t > seen["lock"]]
    assert after and all(not (p.get("floor") or {}).get("open") for p in after), \
        " ".join(f'{t - seen["lock"]:.1f}:{p["state"]}:{(p.get("floor") or {}).get("id")}'
                 for t, p in payloads + more)
    assert [p for t, p in more if t > unlock_at][-1]["state"] != "locked", "never unlocked"
    assert d.open_mic is None


def test_a_mute_holds_a_moved_floor(crew, monkeypatch):
    import frame_loop
    d = crew
    d.busy(d._main)
    pipe = crew_pipe(feed_wake=frame_loop.wake_on(3))
    items = [lambda: d.start_open_mic(d._main, say=False)]
    items += [frame_loop.QUIET] * 2 + [frame_loop.LOUD] * 2
    items += [lambda: seen.append(d.open_mic)]
    items += [lambda: setattr(d, "enabled", False)] + [frame_loop.QUIET] * 4
    items += [frame_loop.stop()]
    seen = []
    frame_loop.drive(d, monkeypatch, items, pipe=pipe)
    assert seen == [d.crew["sora"]]
    assert d.open_mic is d.crew["sora"]


def test_a_wake_for_b_and_a_name_for_c_is_one_dispatch_to_c(crew, monkeypatch):
    """M7 rule 2: the name in the transcript wins over a wake hit for
    somebody else. Exactly one dispatch, and the floor is C's."""
    import frame_loop
    d = crew
    d.busy(d._main)
    pipe = crew_pipe("Hazel, check the build", feed_wake=frame_loop.wake_on(4))
    items = [lambda: d.start_open_mic(d._main, say=False)]
    items += [frame_loop.QUIET] * 3 + utterance() + [frame_loop.QUIET] * 3
    items += [frame_loop.stop()]
    frame_loop.drive(d, monkeypatch, items, pipe=pipe)
    assert d.sent == [("Hazel", "check the build")], d.sent
    assert d.open_mic is d.crew["hazel"]


def test_a_held_wake_sends_nothing(crew, monkeypatch):
    """M7 rule 4. Open mic on Theo, who is busy; the wake engine hears Sora
    and "both must agree" does not confirm it. Theo finishes while the
    person is still talking, so Theo's window opens on the rest of the
    sentence -- which before M3 went to Theo as unnamed speech. Now: zero
    dispatches, the notice is set, and the floor has not moved. The
    mutation is letting rule 4 fall through to the holder."""
    import frame_loop
    d = crew
    theo = d.busy(d._main)
    fed, held = [0], []

    def feed_wake(pcm, level):
        fed[0] += 1
        if fed[0] == 4:
            held.append("sora")             # what Pipeline._held records
        return False
    pipe = crew_pipe("check the build", feed_wake=feed_wake)
    pipe.take_held = lambda: [held.pop()] if held else []

    def theo_finishes():
        theo.set()
        d._main.thread.join(1)
    items = [lambda: d.start_open_mic(d._main, say=False)]
    items += [frame_loop.QUIET] * 3 + [frame_loop.LOUD] * 3 + [theo_finishes]
    items += utterance() + [frame_loop.stop()]
    payloads, _ = frame_loop.drive(d, monkeypatch, items, pipe=pipe)
    assert pipe.utterances, "Theo's window never opened on the rest of it"
    assert d.sent == [], d.sent
    assert d.open_mic is d._main
    assert "Sora: heard, not confirmed" in (payloads[-1][1].get("notice") or "")


def test_a_held_wake_long_before_does_not_cover_a_later_sentence(crew, monkeypatch):
    """The held name covers the speech it began, not the next thing said
    after a pause."""
    import frame_loop
    d = crew
    theo = d.busy(d._main)
    fed, held = [0], []

    def feed_wake(pcm, level):
        fed[0] += 1
        if fed[0] == 4:
            held.append("sora")
        return False
    pipe = crew_pipe("check the build", feed_wake=feed_wake)
    pipe.take_held = lambda: [held.pop()] if held else []
    items = [lambda: d.start_open_mic(d._main, say=False)]
    items += [frame_loop.QUIET] * 3 + [frame_loop.LOUD] + [frame_loop.QUIET] * 10
    items += [theo.set, lambda: d._main.thread.join(1)]
    items += [frame_loop.QUIET] * 2 + utterance() + [frame_loop.stop()]
    frame_loop.drive(d, monkeypatch, items, pipe=pipe)
    assert d.sent == [("Theo", "check the build")], d.sent


def test_push_to_talk_with_a_name_moves_it_and_the_window_says_talk(crew, monkeypatch):
    import frame_loop
    d = crew
    d.busy(d._main)
    pipe = crew_pipe("Sora, check the build")
    items = [lambda: d.start_open_mic(d._main, say=False)]
    items += [frame_loop.QUIET] * 2 + [frame_loop.command("talk")]
    items += [frame_loop.LOUD] * 4 + [frame_loop.command("talk-end")]
    items += [frame_loop.QUIET] * 3 + [frame_loop.stop()]
    payloads, _ = frame_loop.drive(d, monkeypatch, items, pipe=pipe)
    assert d.sent == [("Sora", "check the build")], d.sent
    assert d.open_mic is d.crew["sora"]
    talk = [p["floor"] for _t, p in payloads if (p.get("floor") or {}).get("window") == "talk"]
    assert talk and talk[0]["id"] == "main" and talk[0]["open"] is True, talk


def test_push_to_talk_with_no_name_goes_to_the_floor(crew, monkeypatch):
    """Unnamed speech goes to the floor and nowhere else: not to whoever
    was spoken to last."""
    import frame_loop
    d = crew
    d.busy(d._main)
    pipe = crew_pipe("check the build")
    items = [lambda: d.start_open_mic(d._main, say=False),
             lambda: setattr(d, "_last_target", d.crew["hazel"])]
    items += [frame_loop.QUIET] * 2 + [frame_loop.command("talk")]
    items += [frame_loop.LOUD] * 4 + [frame_loop.command("talk-end")]
    items += [frame_loop.QUIET] * 3 + [frame_loop.stop()]
    frame_loop.drive(d, monkeypatch, items, pipe=pipe)
    assert d.sent == [("Theo", "check the build")], d.sent


def test_the_woken_mark_is_on_the_card_of_the_one_woken(crew, monkeypatch):
    import frame_loop
    d = crew
    d.busy(d._main)
    pipe = crew_pipe(feed_wake=frame_loop.wake_on(3))
    items = [lambda: d.start_open_mic(d._main, say=False)]
    items += [frame_loop.QUIET] * 2 + [frame_loop.LOUD] * 2 + [frame_loop.stop()]
    payloads, _ = frame_loop.drive(d, monkeypatch, items, pipe=pipe)
    cards = {c["id"]: c for c in payloads[-1][1]["cards"]}
    assert {"kind": "woken"} in cards["sora"]["marks"]
    assert cards["sora"]["floor"] is True and payloads[-1][1]["floor"]["id"] == "sora"
    assert all(m["kind"] != "woken" for m in cards["main"]["marks"])


# --- what does not move it ----------------------------------------------------------

def test_a_typed_name_does_not_move_the_floor(crew):
    """D5: typing is not addressing anybody out loud."""
    d = crew
    d.start_open_mic(d._main, say=False)
    d._send(d._main, "Sora, check the build", {}, {}, typed=True)
    assert d.sent == [("Sora", "check the build")]
    assert d.open_mic is d._main


def test_a_name_the_agent_itself_just_said_does_not_move_it(crew):
    """"I'll ask Sora" in Theo's own voice, heard back over a reply, is not
    the person naming Sora: the _said_lately guard, as for a command."""
    import time
    d = crew
    d.start_open_mic(d._main, say=False)
    now = time.time()
    d.note_said(now - 1.0, "I'll ask Sora about that.")
    d._send(d._main, "Sora, about that", {}, {}, heard_at=now)
    assert d.open_mic is d._main
    d._said_lately.clear()
    d._send(d._main, "Sora, about that", {}, {}, heard_at=now)
    assert d.open_mic is d.crew["sora"]


def _calls_in(path: Path, names: set[str]) -> set[tuple[str, str]]:
    """(enclosing function, called name) for each call of one of `names`."""
    import ast
    tree = ast.parse(path.read_text())
    out = set()

    def walk(node, where):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                walk(child, child.name)
                continue
            if isinstance(child, ast.Call):
                f = child.func
                name = f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", "")
                if name in names:
                    out.add((where, name))
            walk(child, where)
    walk(tree, "<module>")
    return out


#: Every place the floor is moved or opened, and why each is a person's act.
FLOOR_MOVERS = {
    ("_woken", "address_floor"),            # the wake engine heard a name
    ("_send", "address_floor"),             # a name, or push-to-talk with one
    ("_bare_name", "address_floor"),        # only a name
    ("invite", "address_floor"),            # Continue on the Chats page
    ("pass_open_mic", "address_floor"),     # kept for callers that name it
    ("address_floor", "address"),           # the one way through
    ("start_open_mic", "start"),
    # open mic switched on: by voice, from inside a sentence, an undo, the
    # popup and the page (one verb), the Guide, after a wake with openMicAuto
    ("voice_command", "start_open_mic"),
    ("sentence_command", "start_open_mic"),
    ("take_undo", "start_open_mic"),
    ("apply_open_mic_command", "start_open_mic"),
    ("start_guide", "start_open_mic"),
    ("end_guide", "start_open_mic"),
    ("run", "start_open_mic"),
}


def test_only_an_act_of_the_persons_moves_the_floor():
    """Not a finished reply, an announcement, a delegated result or a typed
    turn: none of those paths calls anything that moves the floor. A new
    caller has to be added here with its reason; collab has one (M4b's
    pass), and announce and the adapters have none."""
    names = {"address_floor", "pass_open_mic", "start_open_mic", "address", "start"}
    found = {c for c in _calls_in(ROOT / "daemon" / "wake_listen.py", names)
             if c[1] not in ("address", "start") or c[0] in ("address_floor", "start_open_mic")}
    assert found == FLOOR_MOVERS, found ^ FLOOR_MOVERS
    # Multi-agent M4b: a pass is a person's act too (or an agent's, bounded
    # by the crew link and shown), and moves the floor from one place only:
    # Runtime._pass_floor, once the pass's turn has started.
    assert _calls_in(ROOT / "daemon" / "collab.py",
                     {"address_floor", "pass_open_mic", "start_open_mic"}) == {
        ("_pass_floor", "address_floor")}
    # ...and _pass_floor is reached from one point only, in Runtime.start().
    assert _calls_in(ROOT / "daemon" / "collab.py", {"_pass_floor"}) == {
        ("start", "_pass_floor")}
    for other in ("announce.py", "crew.py", "hud_cards.py", "runtime.py"):
        assert not _calls_in(ROOT / "daemon" / other,
                             {"address_floor", "pass_open_mic", "start_open_mic"}), other


def test_open_mic_is_never_assigned():
    """A read-only property over the floor: an assignment anywhere is a bug
    (and raises)."""
    import ast
    for path in (ROOT / "daemon").glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            targets = (node.targets if isinstance(node, ast.Assign)
                       else [node.target] if isinstance(node, (ast.AugAssign, ast.AnnAssign))
                       else [])
            for t in targets:
                for el in (t.elts if isinstance(t, ast.Tuple) else [t]):
                    assert not (isinstance(el, ast.Attribute) and el.attr in (
                        "open_mic", "_open_mic_gen", "_open_mic_why")), \
                        f"{path.name}:{node.lineno}"


def test_the_property_refuses_assignment(daemon):
    with pytest.raises(AttributeError):
        daemon.open_mic = daemon._main


# --- the Guide's hold ---------------------------------------------------------------

from test_guide import started  # noqa: E402,F401 -- a fixture


def test_the_guide_holds_and_gives_back_another_agents_floor(started):
    """End of the guide restores "as it was" when that was another agent,
    and a name said while it runs takes its turn without the floor."""
    from crew import Persona
    d = started
    sora = d.crew["sora"] = Persona("sora", {"name": "sora", "id": "sora", "label": "Sora"})
    d.start_open_mic(sora, say=False)
    d.start_guide()
    assert d.open_mic is d.guide_persona()
    d.address_floor(sora, "wake")
    d._bare_name(sora, None)
    assert d.open_mic is d.guide_persona()
    d.apply_guide_command("guide end")
    assert d.open_mic is sora


# --- the switch, through the real command (finding 11) ------------------------------

def _argv_for_on(qml: str, function: str) -> list[str]:
    """The argv a QML switch runs to turn open mic on, read out of its
    `function NAME()`: the list literal naming "open-mic", with a ternary
    taken on its off side (the switch is off, so it turns it on)."""
    body = re.search(r"function %s\(\)\s*\{(.*?)\n  \}" % function, qml, re.S).group(1)
    lists = re.findall(r"\[([^\[\]]*\"open-mic\"[^\[\]]*)\]", body)
    argvs = []
    for lst in lists:
        argv = []
        for part in [p.strip() for p in lst.split(",")]:
            tern = re.fullmatch(r'.+\?\s*"([^"]*)"\s*:\s*"([^"]*)"', part)
            argv.append(tern.group(2) if tern else json.loads(part))
        argvs.append(argv)
    on = [a for a in argvs if "on" in a]
    assert len(on) == 1, argvs
    return on[0]


POPUP_ON = _argv_for_on((ROOT / "Panel.qml").read_text(), "toggleOpenMic")
PAGE_ON = _argv_for_on((ROOT / "pages" / "ConversationPage.qml").read_text(), "toggleOpenMic")


def _cli(tmp_path, argv):
    """bin/agentvoice as the switch runs it, with systemd saying the
    service is up; the command file lands in tmp_path/agentvoice."""
    assert argv[0] == "agentvoice"
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    fake = bin_dir / "systemctl"
    fake.write_text("#!/bin/sh\nexit 0\n")
    fake.chmod(0o755)
    env = {**os.environ, "XDG_RUNTIME_DIR": str(tmp_path),
           "PATH": f"{bin_dir}:{os.environ['PATH']}"}
    return subprocess.run(["bash", str(ROOT / "bin" / "agentvoice"), *argv[1:]],
                          capture_output=True, text=True, env=env, timeout=20)


def _switch(d, monkeypatch, tmp_path, argv) -> dict:
    """Run `argv`, hand the command file it wrote to the daemon the way the
    run loop does, and read the state file it leads to."""
    import wake_listen
    out = _cli(tmp_path, argv)
    assert out.returncode == 0, out.stderr
    monkeypatch.setattr(wake_listen, "RUNTIME_DIR", tmp_path / "agentvoice")
    cmd = d.take_command()
    assert d.apply_open_mic_command(cmd), cmd
    d.publish_agent()
    return json.loads(d.state.path.read_text())


@pytest.fixture
def switched(crew):
    crew.enabled, crew.locked, crew.yielded = True, False, False
    return crew


def test_the_switches_send_no_agent():
    assert POPUP_ON == ["agentvoice", "open-mic", "on"]
    assert PAGE_ON == ["agentvoice", "open-mic", "on"]


@pytest.mark.parametrize("argv", [POPUP_ON, PAGE_ON], ids=["popup", "page"])
def test_a_switch_opens_it_for_the_agent_last_spoken_to(switched, monkeypatch, tmp_path, argv):
    d = switched
    d._last_target = d.crew["sora"]
    state = _switch(d, monkeypatch, tmp_path, argv)
    assert state["open_mic"]["id"] == "sora", state["open_mic"]
    assert state["floor"]["id"] == "sora" and state["floor"]["open"] is True


def test_open_mic_on_main_is_the_main_agent(switched, monkeypatch, tmp_path):
    d = switched
    d._last_target = d.crew["sora"]
    state = _switch(d, monkeypatch, tmp_path, ["agentvoice", "open-mic", "on", "main"])
    assert state["open_mic"]["id"] == "main"


def test_nobody_spoken_to_and_no_agent_is_the_main_agent(switched, monkeypatch, tmp_path):
    state = _switch(switched, monkeypatch, tmp_path, POPUP_ON)
    assert state["open_mic"]["id"] == "main"


def test_off_and_on_again_gives_it_back_to_whoever_had_it(switched, monkeypatch, tmp_path):
    """The hand test: open mic on Theo, talk to Sora by name, off from the
    popup, on from the popup: Sora's. Off again, on from the page: Sora's."""
    d = switched
    _switch(d, monkeypatch, tmp_path, ["agentvoice", "open-mic", "on", "main"])
    d._send(d._main, "Sora, check the build", {}, {}, heard_at=None)
    assert d.open_mic is d.crew["sora"]
    d._last_target = d.crew["hazel"]        # a typed turn: not the floor
    for argv in (POPUP_ON, PAGE_ON):
        off = _switch(d, monkeypatch, tmp_path, ["agentvoice", "open-mic", "off"])
        assert off["open_mic"] == {} and d.open_mic is None
        state = _switch(d, monkeypatch, tmp_path, argv)
        assert state["open_mic"]["id"] == "sora", state["open_mic"]


def test_a_holder_since_removed_is_passed_over(switched, monkeypatch, tmp_path):
    d = switched
    d.start_open_mic(d.crew["hazel"], say=False)
    d.end_open_mic("turned off")
    del d.crew["hazel"]
    d._last_target = d.crew["sora"]
    assert _switch(d, monkeypatch, tmp_path, POPUP_ON)["open_mic"]["id"] == "sora"


def test_the_cli_refuses_a_malformed_agent(tmp_path):
    out = _cli(tmp_path, ["agentvoice", "open-mic", "on", "../x"])
    assert out.returncode == 2 and not (tmp_path / "agentvoice" / "command").exists()


def test_one_verb_two_switches_one_door():
    """CLAUDE.md, "one guard, not one each": the two QML switches run one
    CLI verb, the CLI writes it in one place, and the daemon reads it in
    one function called from one place. Dropping or adding an entry point
    makes someone re-read the reasoning."""
    qml = {p.relative_to(ROOT).as_posix(): p.read_text()
           for p in ROOT.rglob("*.qml") if "bench" not in p.parts}
    users = {k for k, v in qml.items() if re.search(r'"agentvoice",\s*"open-mic"', v)}
    assert users == {"Panel.qml", "pages/ConversationPage.qml"}, users
    assert len(re.findall(r"voice\.toggleOpenMic\(\)", qml["Panel.qml"])) == 3
    assert len(re.findall(r"page\.toggleOpenMic\(\)", qml["pages/ConversationPage.qml"])) == 1
    cli = (ROOT / "bin" / "agentvoice").read_text()
    assert len(re.findall(r'send_command "open-mic', cli)) == 2       # on, off
    calls = _calls_in(ROOT / "daemon" / "wake_listen.py", {"apply_open_mic_command"})
    assert calls == {("run", "apply_open_mic_command")}


# --- review round 1: the real session polls, a removed holder, quarantine -----------

def _counted(d, monkeypatch, name):
    """Wrap the daemon's real `name` (a session poll) to count its calls and
    say whether one is under way."""
    real = getattr(d, name)
    calls = {"n": 0, "inside": False}

    def wrapped(*a, **k):
        calls["n"] += 1
        calls["inside"] = True
        try:
            return real(*a, **k)
        finally:
            calls["inside"] = False
    monkeypatch.setattr(d, name, wrapped)
    return calls


def _closes(d, monkeypatch, calls):
    """Record each close of the floor: (polls so far, inside a poll, why)."""
    closed = []
    real_end = d._mic_floor.end

    def end(why):
        if d._mic_floor.holder is not None:
            closed.append((calls["n"], calls["inside"], why))
        return real_end(why)
    monkeypatch.setattr(d._mic_floor, "end", end)
    return closed


def _no_open_floor(payloads):
    return all(not (p.get("floor") or {}).get("open") for _t, p in payloads)


@pytest.mark.parametrize("poll,why", [
    ("reconcile_lock", "the screen locked"),
    ("reconcile_yield", "the microphone was lent to another program"),
])
def test_the_session_poll_closes_the_open_mic(crew, monkeypatch, poll, why):
    """The real 2 s poll, not `agentvoice lock`: the session reports a lock
    (or another program recording), and the open mic closes in the first
    poll that sees it, saying why; when the lock (or the recording) ends,
    nothing reopens it. Driven twice, because the stop that a lock or a
    lent microphone makes drains the rest of the scripted queue as echo."""
    import frame_loop
    import wake_listen
    d = crew
    sora = d.crew["sora"]
    session = {"on": False}
    if poll == "reconcile_lock":
        monkeypatch.setattr(wake_listen, "session_locked", lambda: session["on"])
    else:
        d.cfg._values["yieldToRecorders"] = True
        monkeypatch.setattr(wake_listen, "other_recorders",
                            lambda pid: ["obs"] if session["on"] else [])
    calls = _counted(d, monkeypatch, poll)
    closed = _closes(d, monkeypatch, calls)
    seen = {}

    def flip():
        session["on"] = True
        seen["polls"] = calls["n"]
    items = [lambda: d.start_open_mic(sora, say=False)]
    items += [frame_loop.QUIET] * 12 + [flip] + [frame_loop.QUIET] * 30
    items += [frame_loop.stop()]
    clock = frame_loop.Clock()
    first, _ = frame_loop.drive(d, monkeypatch, items, pipe=crew_pipe(), clock=clock,
                                keep=(poll,))
    assert seen["polls"] >= 1, "the poll never ran before the flip"
    assert closed == [(seen["polls"] + 1, True, why)], closed
    assert d.open_mic is None and d._open_mic_why == why
    # The session comes back: nothing reopens it.
    session["on"] = False
    back = calls["n"]
    items = [frame_loop.QUIET] * 25 + [frame_loop.stop()]
    more, _ = frame_loop.drive(d, monkeypatch, items, pipe=crew_pipe(), clock=clock,
                               keep=(poll,))
    assert calls["n"] > back and not d.locked and not d.yielded, "never came back"
    assert d.open_mic is None and len(closed) == 1
    assert _no_open_floor(more)


def test_the_listening_gate_closes_it_when_nothing_told_it(crew, monkeypatch):
    """The gate is the backstop: a lock that reaches `locked` without the
    lock poll telling the floor (here set straight on the daemon) still
    closes the open mic on the next frame, and the unlock reopens nothing."""
    import frame_loop
    d = crew
    sora = d.crew["sora"]
    clock = frame_loop.Clock()
    closed, seen = [], {}
    real_end = d._mic_floor.end
    monkeypatch.setattr(d._mic_floor, "end",
                        lambda why: closed.append((clock.now, why)) or real_end(why))

    def lock():
        d.locked = True
        seen["lock"] = clock.now
    items = [lambda: d.start_open_mic(sora, say=False)] + [frame_loop.QUIET] * 3
    items += [lock] + [frame_loop.QUIET] * 3 + [lambda: setattr(d, "locked", False)]
    items += [frame_loop.QUIET] * 8 + [frame_loop.stop()]
    payloads, _ = frame_loop.drive(d, monkeypatch, items, pipe=crew_pipe(), clock=clock)
    assert closed and closed[0][1] == "the screen locked", closed
    assert closed[0][0] - seen["lock"] <= frame_loop.FRAME_S + 1e-6
    assert d.open_mic is None
    assert _no_open_floor([(t, p) for t, p in payloads if t > seen["lock"]])


def test_push_to_talk_never_primes_a_removed_holder(crew, monkeypatch):
    """A holder removed by a refresh outside the wake-phase poll is not
    primed by push-to-talk (its old adapter started under its old flags,
    around catch_up_flags): the open mic ends, saying why, and the key goes
    to whoever it would have gone to with no open mic."""
    import frame_loop
    d = crew
    sora = d.crew["sora"]
    primed = []
    monkeypatch.setattr(d, "prime_agent", lambda: primed.append(d._persona().label))
    items = [lambda: d.start_open_mic(sora, say=False), lambda: d.busy(sora)]
    items += [frame_loop.QUIET] * 2
    items += [lambda: d.crew.pop("sora"), frame_loop.command("talk")]
    items += [frame_loop.LOUD] * 4 + [frame_loop.command("talk-end")]
    items += [frame_loop.QUIET] * 3 + [frame_loop.stop()]
    frame_loop.drive(d, monkeypatch, items, pipe=crew_pipe("check the build"))
    assert "Sora" not in primed, primed
    assert d.open_mic is None and d._open_mic_why == "its agent is gone"
    assert d.sent == [("Theo", "check the build")], d.sent


def pipe_window_closed(payloads):
    """The last payload is not an open-mic window."""
    last = payloads[-1][1]
    return not (last["state"] == "followup" and last.get("window") == "open")


def test_a_quarantined_holder_closes_it_and_says_why(crew, monkeypatch):
    """D4: quarantined, read fresh from the settings like every crew check.
    The open mic closes within a poll, its open window with it, saying why;
    a switch with
    no agent passes over the quarantined agent; and push-to-talk does not
    hand it the key as holder."""
    import frame_loop
    d = crew
    sora = d.crew["sora"]
    d.busy(d._main)
    items = [lambda: d.start_open_mic(sora, say=False)] + [frame_loop.QUIET] * 2
    items += [lambda: d.cfg._values.__setitem__("crewQuarantine", ["sora"])]
    items += [frame_loop.QUIET] * 14 + [frame_loop.stop()]
    payloads, _ = frame_loop.drive(d, monkeypatch, items, pipe=crew_pipe())
    assert d.open_mic is None and d._open_mic_why == "its agent is quarantined"
    assert pipe_window_closed(payloads), "its open window stayed up"
    d._last_target = sora
    d.apply_open_mic_command("open-mic on")
    assert d.open_mic is d._main, "a switch handed it to a quarantined agent"
    d.end_open_mic("turned off")
    d.cfg._values["crewQuarantine"] = []
    d.start_open_mic(sora, say=False)
    d.cfg._values["crewQuarantine"] = ["sora"]
    assert d._talk_target() is not sora or d.open_mic is None
    assert d.open_mic is None and d._open_mic_why == "its agent is quarantined"


def test_an_unreadable_quarantine_list_closes_it(crew):
    """A guard that cannot tell closes."""
    d = crew
    d.start_open_mic(d.crew["sora"], say=False)
    d.cfg._values["crewQuarantine"] = "nobody"
    assert d._floor_refusal(d.crew["sora"]) == "the crew settings can't be read"
    assert d._floor_refusal(d.crew["sora"], quarantine=False) == ""


# --- known gaps closed (2026-12-22) -------------------------------------------------

def test_a_window_about_to_open_for_a_quarantined_agent_does_not(crew):
    """Without the two-second poll, which closes it first and hid this."""
    d = crew
    sora = d.crew["sora"]
    d.start_open_mic(sora, say=False)
    assert d.open_mic_due(True) is True
    d.cfg._values["crewQuarantine"] = ["sora"]
    assert d.open_mic_due(True) is False and d.open_mic is None


def test_the_popup_is_told_why_it_closed_by_itself(crew):
    d = crew
    d.start_open_mic(d.crew["sora"], say=False)
    d.end_open_mic("its agent is quarantined")
    assert d.open_mic_field() == {"closed": "its agent is quarantined"}
    d.start_open_mic(d.crew["hazel"], say=False)
    assert "closed" not in d.open_mic_field()
    d.end_open_mic("turned off")
    assert d.open_mic_field() == {}, "the person's own doing needs no reason"


def test_every_reason_the_person_gives_is_one_the_daemon_uses():
    import wake_listen
    src = (ROOT / "daemon" / "wake_listen.py").read_text()
    for why in wake_listen.OPEN_MIC_ASKED:
        assert re.search(rf'end_open_mic\((?:"[^"]*" if [^)]* else )?"{why}"|"{why}" if ', src), why


def test_a_lock_landing_before_a_pass_moves_the_floor_is_seen(crew):
    d = crew
    sora, hazel = d.crew["sora"], d.crew["hazel"]
    d.start_open_mic(sora, say=False)
    assert d.address_floor(hazel, "pass", allowed=lambda: False) is False
    assert d.open_mic is sora and d._mic_floor.last is sora
    assert d.address_floor(hazel, "pass", allowed=lambda: True) is True
