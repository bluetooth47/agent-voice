"""More than one agent, each woken by its own name, working at the same time.

The main agent is the one configured everywhere else in the settings: the
wake phrase, Omarchy's default agent, the model, effort, voice, permission
level and folder chosen for it. Each extra agent in `voiceAgents` brings its
own of all of those, and its own conversation.

With only the main agent, nothing here is used and a turn runs exactly as it
always has: in the run loop, which listens again once the reply is over. With
any extra agent, every turn runs on a thread of its own instead, so the
microphone keeps listening while agents work, and somebody can give a second
agent something to do while the first is still busy.

Two things are still one at a time, because there is one room:

- speaking. One microphone beside one speaker cannot hear its own voice
  apart from yours, so nothing is listened to while any agent talks (the
  headset barge-in excepted, as before), and agents take turns: whichever
  started a reply keeps the floor until it goes quiet for a moment, so two
  replies are never interleaved sentence by sentence.
- listening. Nobody is talked over: once someone is speaking to an agent, or
  has just said a name, every reply waits until they have finished.
"""
from __future__ import annotations

import re
import threading
from dataclasses import dataclass, field

#: How long an agent keeps the floor after a sentence, waiting for its next
#: one, before another agent may start. Long enough to cover the gap between
#: two sentences of one reply, short enough that a reply that has gone off to
#: run tools does not keep everyone else waiting.
FLOOR_LEASE_S = 1.5

#: How long after a reply its follow-up window may still open. A window is
#: only opened from the idle loop, and if somebody was talking to another
#: agent by then, this one's moment has passed.
FOLLOW_UP_STALE_S = 2.0

#: Said before a name and not part of it: "hey otto, ..." is for otto.
_GREETINGS = ("hey", "okay", "ok", "hi")

_EDGE = re.compile(r"^[^\w']+|[^\w']+$")


@dataclass
class Waiting:
    """A request the person gave an agent while it was busy on a task for
    another agent (multi-agent M9, D11): kept, one per agent, until that
    task's thread has ended, then started by the run loop
    (`Daemon.drain_waiting`). The person's own words, in memory only: never
    in argv, the state file or the journal, so none of them is in the repr.
    `behind` is the label of the agent the task is for, for the card's
    "next" mark; `typed` whether it was typed rather than said.

    `asked_at` (M9 review): when the request was heard (its capture's
    endpoint) or typed, by `time.monotonic()`; a lock at or after it drops
    the request, so nothing recorded before a lock starts after the
    unlock. `stored_at`: when it began to wait, monotonic too, so the
    turn's timings can leave the wait out when it starts. `lent_since`:
    when its task had ended and it was first kept waiting for a lent
    microphone (0 while not), for the limit on that wait."""

    text: str = field(repr=False)
    last: dict = field(repr=False)
    clock: dict | None = field(default=None, repr=False)
    typed: bool = False
    command: object = field(default=None, repr=False)
    behind: str = ""
    asked_at: float = 0.0
    stored_at: float = 0.0
    lent_since: float = 0.0


class Persona:
    """One agent the person can talk to, and everything that is its own.

    The main agent is a Persona too, with `spec` None, so the code that runs
    a turn never needs to know which kind it is serving.
    """

    def __init__(self, name: str = "", spec: dict | None = None) -> None:
        #: The word that wakes it. The main agent's is the wake phrase.
        self.name = name
        #: Its settings as Config.agents() cleaned them, or None for the main
        #: agent, whose settings are the ordinary ones.
        self.spec = spec
        #: What grants, the permission hook, saved chats and the Agents panel
        #: know it by. Stays put when its name or wake phrase changes. ""
        #: for the main agent, which the hook knows by having no id.
        self.id = (spec or {}).get("id", "")
        #: What it is called on screen and out loud. Any text.
        self.label = (spec or {}).get("label", "") or name
        self.agent = None
        #: Its own conversation: agents never share one.
        self.session_id: str | None = None
        self.speaker = None
        #: Set to stop this agent's turn, and only this one's.
        self.interrupt = threading.Event()
        self.thread: threading.Thread | None = None
        #: "idle", "thinking" or "speaking", for the readout.
        self.state = "idle"
        #: Its turn as the readout shows it: transcript, reply, timings.
        self.last: dict = {}
        #: Whether its last turn ended in a way that opens a follow-up window.
        self.follow_up = False
        self.finished_at = 0.0
        #: Why this agent cannot answer, when it cannot, for the settings.
        self.problem = ""
        #: The saved chat its turns go into (chats.py), when chats are saved.
        self.chat_id: str | None = None
        #: Set by Continue: the next turn belongs to `chat_id` even though it
        #: starts a new session, because the chat is being replayed.
        self.chat_continued = False
        #: The chat as text, put ahead of the next request once, for a
        #: backend that cannot resume a session natively.
        self.replay = ""
        #: The next turn was heard on the open microphone, without a name.
        self.open_turn = False
        #: Phase M4: "…, goodbye" was said while this turn worked, so it
        #: opens no follow-up window when it ends.
        self.ends_pending = False
        #: The session handed to a terminal, while that terminal may still
        #: hold it: voice does not touch it until it is closed.
        self.terminal: str | None = None
        #: The collaboration task this agent's turn is doing for another
        #: agent (collab.Task), or None for its own conversation (Phase 15).
        self.task = None
        #: What that turn records as said: the user's request, not the
        #: transcript and brief put ahead of it.
        self.task_heard = ""
        #: Its own (session, chat, continued, replay), kept across a
        #: delegated task and put back after it.
        self.saved_conversation = None
        #: The failure kind of its last turn, "" when it answered.
        self.turn_error = ""
        #: Its turns, counted, and whether one is under way: a collaboration
        #: call is taken only from the turn it was made in (Phase 16).
        self.turn_id = 0
        self.answering = False
        self.turn_new_chat = False
        #: Multi-agent M1: a sentence of its reply is ready and waiting for
        #: the speaking turn (`Daemon._take_floor`), so its card says "reply
        #: waiting" rather than "thinking". Set and cleared under the floor
        #: by `_take_floor`; also cleared, outside the floor, when the turn
        #: ends (`_turn`'s finally), so a turn that dies waiting leaves no
        #: card saying so.
        self.waiting = False
        #: Multi-agent M1: it has started a tool this turn, which its card
        #: shows as "working". Cleared when a turn starts.
        self.tool_started = False
        #: Multi-agent M6: the person talked over its reply, so the rest of
        #: this turn is shown and not said (`Daemon.speak` returns "cut" for
        #: it). Its work goes on: talking over an agent cuts its voice and
        #: never its turn. Cleared when a turn starts and when one ends, and
        #: by the run loop for an agent with no turn under way (a line the
        #: loop said in its voice, an announcement).
        self.voice_cut = False
        #: Multi-agent M6: its card carries `cut` while the exchange it was
        #: talked over in is still the one shown -- after the turn has ended
        #: too, which `voice_cut` does not outlast. Never a reason to list a
        #: card: a finished one leaves the list and lingers with it, fading
        #: with the reply. Cleared by the next dispatch to it, a lock or a
        #: lent microphone, and when the readout clears; never on an
        #: exchange gone stale.
        self.cut_shown = False
        #: Multi-agent M9 (D11): what the person asked it while it was busy on
        #: a task for another agent, a `Waiting`, or None. One slot: a newer
        #: request replaces an older one. Its card shows "next" while set.
        #: Dropped, never started, by a stop of any kind, a lock, and the
        #: run loop's fresh checks; started only through `Daemon.dispatch`.
        self.next_request: Waiting | None = None
        #: Turns it has taken by itself, about results it was given, since
        #: the person last asked it something (announce.UNASKED_MAX).
        self.unasked = 0
        #: Times its card's Stop was pressed (wake_listen._capture_opens).
        self.card_stops = 0

    @property
    def main(self) -> bool:
        return self.spec is None

    @property
    def busy(self) -> bool:
        return self.thread is not None and self.thread.is_alive()

    def stop(self) -> None:
        """Stop whatever this agent is doing: thinking, running, speaking."""
        self.interrupt.set()
        for part in (self.speaker, self.agent):
            if part is not None:
                try:
                    part.cancel()
                except Exception:
                    pass

    def __repr__(self) -> str:      # pragma: no cover - debugging aid
        return f"Persona({self.name!r}, {'main' if self.main else 'extra'})"


class View:
    """What a turn running for one agent publishes to, instead of the state
    file itself. It records the agent's own state; the daemon then decides
    what the shared readout shows, so two agents and the microphone do not
    overwrite one another's line on screen."""

    def __init__(self, persona: Persona, recompose) -> None:
        self.persona = persona
        self._recompose = recompose

    def publish(self, state: str, **extra) -> None:
        self.persona.state = state
        self.persona.last = dict(extra)
        self._recompose()

    @property
    def current(self) -> str:
        return self.persona.state


def route(text: str, names) -> tuple[str, str]:
    """Who `text` is addressed to, and what is left of it once the name is off.

    ("", text) when it does not open with one of `names`. A name counts only
    at the very start -- "ask otto about it" is not for otto -- and may
    follow a greeting: "Hey Otto, what time is it?" is ("otto", "what
    time is it?"). Matched on whole words, longest name first, ignoring case
    and the punctuation Whisper puts around them.
    """
    words = text.split()
    plain = [_EDGE.sub("", w).lower() for w in words]
    # A greeting may be part of the name itself: "hey computer".
    starts = (0, 1) if plain and plain[0] in _GREETINGS else (0,)
    for name in sorted({n for n in names if n}, key=len, reverse=True):
        parts = name.split()
        for start in starts:
            end = start + len(parts)
            if plain[start:end] == parts:
                return name, " ".join(words[end:]).lstrip(",.:;!?-—– ")
    return "", text


#: Names measured to be missed inside an open window even with the agents'
#: names leading Whisper's prompt there (multi-agent M7b; bench/FINDINGS.md
#: §63 and its M7b follow-up: synthetic Piper speech, base.en, two draws).
#: A miss goes to whoever the window was for -- the sentence's wrong agent,
#: name-shaped word and all; in those draws none of 1,440 named clips went
#: to a different agent, which is a measurement, not a guarantee. Only
#: names that were measured are judged: theo, sora, hazel and sage passed,
#: and a name nobody has measured is not called either. Matched on the
#: name as the settings hold it (lower case, single spaces).
#:
#: What the prompt costs, measured in the same section: told the names,
#: Whisper also writes a name for things that only sound like one -- "Sorta."
#: as "Sora." in 75 of 96 window clips, "Hey, so what now?" as "Hazel, what
#: now?", "Say." as "Sage." -- 117 of 1,152 sound-alike clips routed to an
#: agent with the prompt, 0 of the same clips without it. 100 of them were
#: a bare name, which inside a window now moves nothing (`_bare_name`, the
#: person's decision); the other 17, a name with words after it, still send
#: those words to that agent.
WINDOW_MISHEARD = frozenset({"juno"})

#: What the agent's card says about such a name: fixed words, nothing heard.
WINDOW_MISHEARD_PROBLEM = (
    "Its name is often misheard inside an open window, so what follows "
    "goes to whoever has the floor. Say it as a wake word with no window open, "
    "or pick another name.")


def window_name_problem(name: str) -> str:
    """The card's warning for a name measured to be misheard inside an open
    window (`WINDOW_MISHEARD`), or "" for any other name."""
    return (WINDOW_MISHEARD_PROBLEM
            if " ".join(str(name or "").lower().split()) in WINDOW_MISHEARD else "")
