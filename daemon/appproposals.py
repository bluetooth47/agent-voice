"""`settings_propose`: "Change it by talking" (the app agents v2 contract,
section 5). The person tells an application agent what to change about its
settings; the agent proposes values; a card shows each setting before and after,
and only the person's yes to that card writes anything.

The agent chooses keys and values and nothing else. What the card says is made
from its approved settings file, its saved choices (appsettings.propose) and
what the person was heard to say in that turn; no field of it is the agent's
own words. The yes is taken by cards.Desk.answer, from the settings page's own
process, and the values are written as they were shown or not at all
(appsettings.accept).
"""
from __future__ import annotations

import threading

import apptools
import callerword

SCHEMA = {
    "description": (
        "Propose a change to your own settings, when the person has just asked you for one. "
        "They see each setting before and after and say yes or no on screen; nothing changes "
        "until they do. A key that isn't one is answered with the keys there are and what each "
        "takes, so try the likeliest. Give `item`, its id, to change the settings of one watch."),
    "inputSchema": {
        "type": "object", "additionalProperties": False, "required": ["values"],
        "properties": {
            "values": {"type": "object", "description": "setting key to new value"},
            "item": {"type": "string", "pattern": "^w[0-9a-f]{8}$"}}}}

#: How long the card waits. Longer than an ordinary one: it is read, and maybe
#: compared with the page behind it, and nothing is held up meanwhile but the
#: agent that asked.
CARD_S = 120.0
SAID_MAX = 400
#: Cards one turn may put up; and a no is the turn's last.
A_TURN = 3

_lock = threading.Lock()
#: The turn each agent last proposed in, and how many cards it has left there:
#: {agent: [launch, turn, left]}. A launch is held, so its place in memory is
#: never another's.
_turns: dict[str, list] = {}
#: The agents with a card up now: one each, so none hides another's.
_up: set[str] = set()


def due(spec: dict, word: str) -> bool:
    return word == callerword.PERSON and spec["page"] is not None


def _take(call, running) -> bool | None:
    """Use up one of this turn's cards and mark one as up. False when there is
    none left or the turn is over, None when one is up already."""
    if not call.live():
        return False
    with _lock:
        if not running(checked=True):
            return False
        if call.agent in _up:
            return None
        got = _turns.get(call.agent)
        same = got is not None and got[0] is call.launch
        if same and got[1] > call.turn:
            return False                # a later turn has its own by now
        if not same or got[1] != call.turn:
            got = _turns[call.agent] = [call.launch, call.turn, A_TURN]
        if got[2] <= 0:
            return False
        got[2] -= 1
        _up.add(call.agent)
        return True


def _down(call, last: bool) -> None:
    """The card is gone; `last`: and with it the turn's others. In one step, so
    nothing waiting for this one gets in between."""
    with _lock:
        _up.discard(call.agent)
        got = _turns.get(call.agent)
        if last and got is not None and got[0] is call.launch and got[1] == call.turn:
            got[2] = 0


def heard(persona) -> str:
    """What the person said or typed to start the turn under way, by the
    daemon's own record; "" when nobody did."""
    last = getattr(persona, "last", None)
    said = last.get("transcript") if isinstance(last, dict) else ""
    if not isinstance(said, str):
        return ""
    said = " ".join("".join(c if c.isprintable() else " " for c in said).split())
    return said if len(said) <= SAID_MAX else said[:SAID_MAX - 1] + "…"


def handle(call, args: dict) -> tuple[bool, str]:
    import appsettings
    import cards
    import collab
    if call.caller != callerword.PERSON:
        return False, "Not proposed: only the person can have your settings changed."
    daemon, desk = collab.serving(), cards.LOCAL_DESK
    turn = daemon.app_turn(call) if daemon is not None else None
    if turn is None or turn[1] is None:
        return False, "Not proposed: that did not come from a turn the person started."
    agent, persona, _task, running = turn
    said = heard(persona)
    if not said:
        return False, "Not proposed: the person said nothing in this turn."
    if desk is None:
        return False, "Not proposed: nobody can be asked now."
    got = appsettings.propose(call.agent, call.spec["fingerprint"], args["values"],
                              args.get("item"))
    if not got["ok"]:
        return False, f"Not proposed: {got['why']}"
    mine = _take(call, running)
    if mine is None:
        return False, "Not proposed: the person has not answered your last one yet."
    if not mine:
        if not running():
            return False, "Not proposed: the turn that asked is over."
        return False, ("Not proposed: you have asked enough in this turn. Tell the person they "
                       "can change it on your settings page.")

    def write(loosen: bool) -> dict:
        if not running():
            return appsettings.no("stale", "The turn that proposed it is over, so nothing was "
                                           "changed.")
        return appsettings.accept(call.agent, got, loosen)
    fields = {"said": said, "changes": got["rows"], "loosens": got["loosens"]}
    if "item" in got["request"]:
        fields.update(item=got["request"]["item"], itemLabel=got["itemLabel"])
    rest, last = None, True
    try:
        rest = daemon.keep_alive(agent, running)
        answer = desk.post(
            {"tool": "change its settings", "who": call.agent, "label": got["name"],
             "caller": call.caller}, CARD_S, stop=lambda: not running(),
            change=cards.Change(fields, write))
        last = answer is None or "saved" not in answer      # a no, or nobody
    finally:
        if rest is not None:
            rest()
        _down(call, last)
    if answer is None:
        return False, "Nobody answered on screen, so nothing was changed. Don't propose it again."
    if answer.get("allow") is True and answer.get("saved", {}).get("ok") is True:
        return True, f"The person said yes. {answer['saved']['said']}"
    if "saved" in answer:
        # The page showed them why. It can be about a place, which is not the agent's to know.
        return False, "The person said yes, but nothing was changed. Their page says why."
    return False, "The person did not say yes, so nothing was changed. Don't propose it again."


apptools.register("settings_propose", due, SCHEMA, handle)
