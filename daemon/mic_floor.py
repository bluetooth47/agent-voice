"""Who unnamed speech goes to: the mic floor (multi-agent plan M3).

Not the *speaking turn*. `Daemon._floor` is who may talk out loud right now;
this is who the person's next words go to when they name nobody, and what
the HUD's bright outline shows (plan section 1). Nobody renames `_floor`.

Until M3 the open microphone was a Persona and a time on the daemon, moved
by one of the four ways a person names an agent and not by the others: a
name found in the transcript moved it, a name the wake engine heard gave
that agent one turn and left the open mic where it was, a bare name was
dropped before anything looked at it, and the popup's switch always opened
it for the main agent. Which of those a name took depended on whether a
window happened to be open, which nobody can see (F6, F9, F5).

The rules a reader needs:

- **Open mic is one switch, for the room.** `start` turns it on for a first
  holder, `end` turns it off and says why. With it off the floor is
  whichever window is open, and nobody's between windows; nothing here
  holds it then.
- **Every way of addressing an agent moves it, and nothing else does.**
  `address(agent, how)` with `how` in `HOWS`: the wake engine, a name at the
  start of the transcript, a bare name, push-to-talk with a name, a pass,
  Continue on the Chats page. A finished reply, an announcement, a
  delegated result and a typed message are not a `how`, and asking with one
  raises: the list is the whole set, so the person's words never go to an
  agent they did not pick.
- **The Guide pins it.** While the holder was started with `pin`, a named
  agent takes its turn and the floor stays where it is.
- **One utterance has one recipient**, by `recipient()`: M7's five routing
  rules in one function, which returns one agent or None and never two.

Pure on purpose, like `readout.py`: an injectable clock, agents as opaque
objects compared by identity, and no import of the daemon. The daemon
prints, publishes and decides what "gone" means; this decides who.
"""
from __future__ import annotations

import functools
import threading
import time

#: Every way a person addresses an agent. Nothing outside this set moves
#: the floor (plan M3, "Risks": the pure module's list is the whole set).
HOWS = frozenset({"wake", "name", "bare-name", "talk", "pass", "continue"})

#: How long an agent's card says "Wake phrase detected" after the wake
#: engine heard its name (the `woken` mark, `05-shared-open-mic.png`).
WOKEN_S = 4.0


def recipient(named, woken, confirmed: bool, holder):
    """Who one utterance goes to, or None for nobody (plan M7, the routing
    rule, for M3 and M7b alike):

    1. one utterance has one recipient: this returns one agent or None;
    2. an agent's name at the start of the transcript (`named`) wins over
       everything else, a wake-engine hit for a different agent included;
    3. a wake hit the wake decision accepted (`woken`, `confirmed`), with no
       name in the transcript, goes to that agent;
    4. a name heard and not confirmed (`woken`, not `confirmed`) sends
       nothing: dropped, not handed to the floor holder;
    5. with no name from either, the floor holder (`holder`: the open mic's
       holder, or the agent whose window is open) gets it.
    """
    if named is not None:
        return named
    if woken is not None:
        return woken if confirmed else None
    return holder


def pick(asked, last_holder, last_spoken, main, alive=lambda agent: True):
    """Who `open-mic on` opens it for, in the plan's order (M3, D10): the
    agent asked for; with none asked, the floor's last holder -- an agent
    that actually held the floor while open mic was on (`MicFloor.last`) --
    else the agent last spoken to -- the one the person last addressed by
    any means, a typed message included (the daemon's `_last_target`) --
    else the main agent. A wake or a name while open mic is off makes an
    agent the last spoken to, never the last holder. `alive` says whether a
    remembered agent may still hold it (deleted, switched off, quarantined,
    handed to a terminal and the Guide's ended session may not)."""
    if asked is not None:
        return asked
    for agent in (last_holder, last_spoken):
        if agent is not None and alive(agent):
            return agent
    return main


def _locked(method):
    """Run `method` under the floor's own lock: the run loop addresses it
    while the speech watcher's lock poll may be ending it (M3 review)."""
    @functools.wraps(method)
    def run(self, *a, **k):
        with self._lock:
            return method(self, *a, **k)
    return run


class MicFloor:
    """The open microphone's holder, until when, and what it was last.

    `idle_s(holder)` is how long it stays open with nothing said, read each
    time it is started or touched so a changed setting applies at once.
    Every method that reads and then changes it holds one re-entrant lock:
    the run loop moves it while another thread (a lock seen mid-reply) may
    be closing it, and a move must not reopen a floor that was just closed.
    """

    def __init__(self, clock=time.time, idle_s=None) -> None:
        self._lock = threading.RLock()
        self._clock = clock
        self._idle_s = idle_s or (lambda holder: 600.0)
        #: The agent unnamed speech goes to while open mic is on; None off.
        self.holder = None
        #: When it closes with nothing said (the clock's time); 0 when off.
        self.until = 0.0
        #: The holder is the Guide's (W5): a named agent takes its turn and
        #: the floor stays.
        self.pinned = False
        #: Moved on by every change of holder, on or off: an undo puts back
        #: only the switch it was armed for, and a pass (M4b) moves the floor
        #: only if nothing moved it since (`address(..., expect=gen)`).
        self.gen = 0
        #: Why it last closed, for the Guide's summary.
        self.why = ""
        #: The last agent that held it while open mic was on (not the Guide),
        #: kept while it is off: what `open-mic on` with no agent prefers.
        self.last = None
        self._woken = None          # (agent, until)

    @property
    def open(self) -> bool:
        return self.holder is not None

    def _idle(self, agent) -> float:
        return float(self._idle_s(agent))

    @_locked
    def start(self, agent, pin: bool = False) -> tuple[bool, bool]:
        """Turn it on for `agent`, or hand it over if it is on. Returns
        (fresh, moved): whether it was off, whether the holder changed."""
        fresh = self.holder is None
        moved = self.holder is not agent
        until = self._clock() + self._idle(agent)
        if moved:
            self.gen += 1
        self.holder, self.pinned, self.until = agent, bool(pin), until
        if not pin:
            self.last = agent
        return fresh, moved

    @_locked
    def touch(self) -> None:
        """Something was said: the idle time starts again."""
        if self.holder is not None:
            self.until = self._clock() + self._idle(self.holder)

    @_locked
    def end(self, why: str):
        """Turn it off. Returns the holder it had, or None if it was off."""
        prev = self.holder
        if prev is None:
            return None
        self.gen += 1
        self.holder, self.until, self.pinned, self.why = None, 0.0, False, why
        return prev

    @_locked
    def expired(self) -> bool:
        return self.holder is not None and self._clock() >= self.until

    @_locked
    def address(self, agent, how: str, expect: int | None = None,
                allowed=None) -> bool:
        """The person addressed `agent` by `how`. True when the floor moved
        to it. With open mic off nothing moves and nothing is remembered
        (the daemon's "last spoken to" covers that). Pinned, nothing moves.
        `expect`, a generation: move only if the floor has not changed since
        it was read (M4b's pass). `allowed`, asked under this floor's own lock:
        a screen lock marks the daemon before it ends the floor, so one that
        landed since the caller looked is seen here."""
        if how not in HOWS:
            raise ValueError(f"not a way of addressing an agent: {how!r}")
        if agent is None:
            return False
        if how == "wake":
            self._woken = (agent, self._clock() + WOKEN_S)
        if expect is not None and expect != self.gen:
            return False
        if allowed is not None and not allowed():
            return False
        if self.pinned or self.holder is None:
            return False
        if self.holder is agent:
            self.touch()
            return False
        until = self._clock() + self._idle(agent)
        self.gen += 1
        self.holder, self.until, self.last = agent, until, agent
        return True

    @_locked
    def gone(self, agent, why: str = "its agent is gone") -> bool:
        """`agent` was deleted, switched off or ended: it holds nothing and
        is remembered for nothing. True if it held the open mic, which is
        then off with `why`."""
        if self.last is agent:
            self.last = None
        if self._woken is not None and self._woken[0] is agent:
            self._woken = None
        if self.holder is agent:
            self.end(why)
            return True
        return False

    def unnamed(self):
        """Who unnamed speech goes to now: the holder while open mic is on.
        With it off, whoever the open window is for, which the daemon
        knows and this does not, so None."""
        return self.holder

    @_locked
    def woken(self):
        """The agent whose name the wake engine heard in the last WOKEN_S,
        or None."""
        w = self._woken
        if w is None or self._clock() >= w[1]:
            return None
        return w[0]

    @_locked
    def expire_woken(self) -> bool:
        """Drop a `woken` mark whose time is up. True if one went, so the
        caller redraws."""
        w = self._woken
        if w is not None and self._clock() >= w[1]:
            self._woken = None
            return True
        return False

    @_locked
    def forget_woken(self) -> None:
        """A lock: nothing about who was just heard stays."""
        self._woken = None
