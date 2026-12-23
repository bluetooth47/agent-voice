"""One card per agent, and who has the floor: what the HUD is handed
(multi-agent plan M1, contract in section 5).

The daemon already keeps each agent's own state and words (`Persona.state`,
`Persona.last`); until this module the readout picked one agent and showed
it. Here every agent with a reason to be on screen gets a card, and the
microphone's window becomes `floor`. The daemon decides, the HUD draws: QML
renders what it is given and owns only the fade, the same split as
`readout.py`.

Pure on purpose. Nothing here imports `wake_listen`, reads a clock or holds
state between calls: the daemon turns each Persona into a `Record` (plain
values, including whether its words are stale) and the microphone into a
`Mic`, and `compose()` returns the two fields. The order cards arrived in is
handed back in by the caller (`order`), so a card does not move when another
comes or goes (D2).

The rules a reader needs:

- **A card is listed while it has a reason**: its agent is busy, is being
  heard, has a window open for it, holds the floor, is waiting to speak, or
  carries a mark. When the reason ends the card leaves the list and QML
  lingers it.
- **`cut`** (multi-agent M6) says the exchange on the card was shown and
  not said: the person talked over it. It belongs to the exchange, like its
  words, so a lingering row keeps it and it fades with the reply; it is not
  a mark, because a mark is live state that goes the moment its payload
  does (finding 3), and it is never by itself a reason to list a card. False
  on a stale record and on a card with no reply, and absent with every card
  from a locked payload.
- **Stale words stay gone** (finding 4, F30). A record marked `stale` gives a
  card with empty `transcript`, `reply` and `kept`, until that agent
  publishes something new. The daemon decides staleness in one place
  (`Daemon._is_stale`), the same verdict the old single readout uses.
- **Text fields** are exactly `transcript`, `reply`, `kept` and a `message`
  mark's `text`, each its newest `CARD_TEXT_MAX` (600 for a message)
  characters. Nothing else on a card is words anybody said.
- **Marks** (M4a) come from `collab.Runtime.card_marks()` -- `task`,
  `asked`, `queued`, `message` -- and `approval_marks()` over the desk's
  pending cards, handed in on each `Record`. A card on a delegated task
  shows no transcript: the `task` mark and `for` say whose it is, and never
  the request (D15).
- **A lock** keeps only what `strip_for_lock` allows: an allow-list, so the
  next key somebody adds is off the lock screen until it is let in on
  purpose, rather than on it until somebody remembers to take it out.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field, replace

#: What an agent's card says it is doing. A card vocabulary, not
#: `wake_listen.STATES`: the top-level `state` and `live` keep their values.
CARD_STATES = frozenset({"hearing", "listening", "thinking", "working",
                         "speaking", "waiting", "idle"})

#: Every mark the HUD draws, from its kind and a name. Only `message`
#: carries words. M1 makes `task` itself (from `Record.working_for`); the
#: rest arrive in `Record.marks` from the milestones that own them.
MARK_KINDS = frozenset({"asked", "queued", "passing", "message", "passed",
                        "handed", "task", "woken", "approval", "next",
                        "result", "quiet", "unprompted"})

#: The newest characters of each text field a card carries; the whole
#: exchange is one click away in the conversation view.
CARD_TEXT_MAX = 1200
MESSAGE_TEXT_MAX = 600

#: The microphone states in which somebody is being heard.
HEARING = ("capture", "transcribing")

#: `live` values a locked payload may keep: `wake_listen.STATES` and "idle"
#: (test_hud_cards holds the two equal). States, never words.
LIVE_STATES = frozenset({"off", "locked", "yielded", "listening", "capture",
                         "transcribing", "thinking", "speaking", "followup",
                         "idle"})

#: An agent id as the settings make it (`runtime._AGENT_ID`), "main" for the
#: main agent. Matched whole.
AGENT_ID = re.compile(r"[a-z0-9][a-z0-9-]{0,47}")

#: The ids a mark may carry, the only thing from a mark that ever reaches a
#: command line (M5 opens a card by its id), matched whole: an approval
#: card's is `cards.CARD_ID`, a message's `collab.new_id()` (test_hud_cards
#: holds both equal). A mark whose id is any other shape is not drawn.
APPROVAL_ID = re.compile(r"[0-9a-f]{12}")
MESSAGE_ID = re.compile(r"[0-9a-f]{16}")


@dataclass(frozen=True)
class Record:
    """One agent as the daemon knows it, in plain values."""

    #: The external id: "main" for the main agent (`collab.external`).
    id: str
    label: str
    #: The name it answers to, which can differ from its label: what the
    #: card tells the person to say.
    name: str = ""
    #: What its own turn is doing: "idle", "thinking" or "speaking".
    activity: str = "idle"
    transcript: str = ""
    reply: str = ""
    #: The answer before this one, while this exchange has none of its own.
    kept: str = ""
    #: Its words were cleared from the readout and nothing new has come.
    stale: bool = False
    #: A reply is ready and waiting for its turn to be spoken.
    waiting: bool = False
    #: The name of the agent whose task it is doing, "" for its own turn.
    working_for: str = ""
    #: It has started a tool this turn.
    tool: bool = False
    #: Its exchange was talked over: shown, not said (multi-agent M6).
    cut: bool = False
    marks: tuple = field(default=())

    @property
    def busy(self) -> bool:
        return self.activity != "idle"


@dataclass(frozen=True)
class Mic:
    """The microphone, as the run loop last published it."""

    #: Its own state (`wake_listen.STATES`), not the shown agent's.
    state: str = "listening"
    #: The external id of the agent the capture or window is for, "" none.
    target: str = ""
    #: A `followup` payload's `window`: "open", "followup", "undo", ...
    window: str = ""
    #: "talk" while push-to-talk is held, else "capture".
    kind: str = "capture"


def newest(text, limit: int = CARD_TEXT_MAX) -> str:
    """The newest `limit` characters of `text`, which is a string or ""."""
    if not isinstance(text, str):
        return ""
    return text[-limit:] if len(text) > limit else text


def arrange(order, present) -> list[str]:
    """`present` in the order cards arrived: those already listed keep their
    places, new ones go at the bottom in the order given (D2)."""
    present = list(dict.fromkeys(present))
    here = set(present)
    kept = [i for i in dict.fromkeys(order) if i in here]
    seen = set(kept)
    return kept + [i for i in present if i not in seen]


def _count(v) -> bool:
    return type(v) is int and v >= 1


def _marks(rec: Record) -> list[dict]:
    """The record's marks, kept to the vocabulary, a message's words capped,
    each id of its shape, and a `task` mark for a delegated task when none
    was given."""
    out = []
    for m in rec.marks or ():
        if not isinstance(m, dict) or m.get("kind") not in MARK_KINDS:
            continue
        m = dict(m)
        if m["kind"] == "message":
            if not (isinstance(m.get("id"), str) and MESSAGE_ID.fullmatch(m["id"])):
                continue
            m["text"] = newest(m.get("text", ""), MESSAGE_TEXT_MAX)
            if not m["text"]:
                continue
        else:
            m.pop("text", None)
        if m["kind"] == "approval" and not (
                isinstance(m.get("card"), str) and APPROVAL_ID.fullmatch(m["card"])
                and _count(m.get("count"))):
            continue
        out.append(m)
    if rec.working_for and rec.busy and not any(m["kind"] == "task" for m in out):
        out.insert(0, {"kind": "task", "other": rec.working_for})
    return out


def _windows(mic: Mic, open_mic: dict | None) -> tuple[str, str]:
    """Who is being heard, and who has a window open with nothing heard
    yet: ids, "" for nobody. An open-mic window with open mic off is one
    the run loop is closing on this frame (phase M2, bug K), so nobody's."""
    hearing = mic.target if mic.state in HEARING else ""
    listening = ""
    if mic.state == "followup" and (mic.window == "followup"
                                    or (mic.window == "open" and open_mic)):
        listening = mic.target
    return hearing, listening


def _floor(mic: Mic, open_mic: dict | None, labels: dict) -> dict:
    hearing, listening = _windows(mic, open_mic)
    capture = "talk" if mic.kind == "talk" else "capture"
    if open_mic:
        holder = str(open_mic.get("id") or "")
        if holder not in labels:
            return {}
        if hearing and hearing == holder:
            window = capture
        elif listening and listening == holder:
            window = mic.window
        else:
            window = ""            # open mic on, no window open for it now
        return {"id": holder, "label": labels[holder], "open": True,
                "window": window, "until": int(open_mic.get("until") or 0)}
    # Open mic off: the floor is the window that is open, and nobody's
    # between windows (the amendment after M0's review).
    if hearing and hearing in labels:
        return {"id": hearing, "label": labels[hearing], "open": False,
                "window": capture}
    if listening and listening in labels and mic.window == "followup":
        return {"id": listening, "label": labels[listening], "open": False,
                "window": "followup"}
    return {}


def _card(rec: Record, *, hearing: bool, listening: bool, floor: bool) -> dict:
    marks = _marks(rec)
    task = next((m for m in marks if m["kind"] == "task"), None)
    if hearing:
        state = "hearing"
    elif rec.waiting:
        state = "waiting"
    elif rec.activity == "speaking":
        state = "speaking"
    elif rec.busy and (task is not None or rec.tool):
        state = "working"
    elif rec.busy:
        state = "thinking"
    elif task is not None:
        # A delegated task that has gone active and whose turn has not
        # started yet, or has just ended: still the task's (M4a).
        state = "working"
    elif listening:
        state = "listening"
    else:
        state = "idle"
    if rec.stale:
        transcript = reply = kept = ""
    else:
        transcript, reply, kept = rec.transcript, rec.reply, rec.kept
    if state == "hearing":
        # Somebody is speaking: the answer on the card is the one before.
        kept, reply = (reply or kept), ""
    elif state == "listening":
        # Nothing heard yet in this window: the last answer is kept.
        kept, transcript, reply = (reply or kept), "", ""
    if task is not None:
        # The task mark and `for` say whose it is; never the request.
        transcript = ""
    # Only when it answers to something other than its label.
    said_as = {"name": rec.name} if rec.name.lower() not in ("", rec.label.lower()) else {}
    return {"id": rec.id, "label": rec.label, **said_as, "state": state, "floor": floor,
            "transcript": newest(transcript), "reply": newest(reply),
            "kept": newest(kept), "for": task["other"] if task else "",
            # Only on a card with a reply to have been cut: never an empty
            # card saying "voice cut" (M6 review round 3).
            "cut": bool(rec.cut and not rec.stale and reply), "marks": marks}


def compose(records, mic: Mic = Mic(), open_mic: dict | None = None,
            order=()) -> dict:
    """`{"cards": [...], "floor": {...}}` for an unlocked payload.

    `records` in the agents' own order (the main agent first); `open_mic`
    is `{"id", "label", "until"}` while open mic is on, else None; `order`
    the ids of the cards last published, in the order they arrived.
    """
    records = [r for r in records if isinstance(r, Record) and AGENT_ID.fullmatch(r.id)]
    labels = {r.id: (r.label or r.id) for r in records}
    floor = _floor(mic, open_mic, labels)
    hearing, listening = _windows(mic, open_mic)
    holder = floor.get("id", "")
    cards = {}
    for rec in records:
        reason = (rec.busy or rec.waiting or bool(_marks(rec))
                  or rec.id in (hearing, listening, holder))
        if not reason:
            continue
        cards[rec.id] = _card(rec if rec.label else replace(rec, label=labels[rec.id]),
                              hearing=rec.id == hearing,
                              listening=rec.id == listening,
                              floor=rec.id == holder)
    return {"cards": [cards[i] for i in arrange(order, list(cards))], "floor": floor}


def approval_marks(pending) -> dict:
    """An `approval` mark per agent with a card waiting (M4a), from the
    daemon's desk as `cards.Desk.pending()` lists them -- oldest first, read
    only: the oldest card's id, which is the one M5 opens, and how many
    wait. Keyed by external id ("main" for the main agent, whose cards
    carry `who` ""). A card whose `who` or id is of the wrong shape is left
    out; nothing here answers anything."""
    out: dict[str, dict] = {}
    for c in pending or ():
        if not isinstance(c, dict):
            continue
        cid, who = c.get("id"), c.get("who", "")
        if not (isinstance(cid, str) and APPROVAL_ID.fullmatch(cid)):
            continue
        if not isinstance(who, str) or (who and not AGENT_ID.fullmatch(who)):
            continue
        agent = who or "main"
        if agent in out:
            out[agent]["count"] += 1
        else:
            out[agent] = {"kind": "approval", "card": cid, "count": 1}
    return out


def strip_for_lock(extra: dict) -> dict:
    """What a locked payload keeps of what was published: whether the
    microphone is muted, and `live` (an id and a state for each agent: a
    delegated task keeps running behind a lock, so one may say "thinking").
    Nothing else -- no card, no floor, no words, no names -- whoever added
    it. The state file's sticky fields are merged in after this and are
    none of them words anybody said."""
    out: dict = {}
    if extra.get("muted") is True:
        out["muted"] = True
    live = extra.get("live")
    if isinstance(live, dict):
        out["live"] = {k: v for k, v in live.items()
                       if isinstance(k, str) and (k == "" or AGENT_ID.fullmatch(k))
                       and isinstance(v, str) and v in LIVE_STATES}
    return out
