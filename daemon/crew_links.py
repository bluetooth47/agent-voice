"""Crew links and quarantine (master plan, M8): who may do what to whom.

Two settings, both read fresh by whoever decides (runtime.Config.crew_links
and .quarantined), and both lists in shell.json, by stable agent id ("main"
for the main agent):

- `crewLinks`: `[{"from": ID, "to": ID, "allow": [ABILITY, ...],
  "askFirst": BOOL}, ...]`. A link has a direction: Theo → Sora lets Theo
  reach Sora and nothing else. ABILITY is one of ABILITIES, each the right
  to one crew tool (TOOL_ABILITY).
- `crewQuarantine`: `[ID, ...]`, the agents held apart from the others.

What they mean, and this module is the one place it is decided:

- **No link, or a link that does not list the ability, is refused.** A
  missing or empty list is nobody linked: an agent can reach no other until
  the person links them (question 2's default).
- **A list that cannot be read is every agent-started call refused.** Not a
  list, an entry that is not exactly a link, an ability nobody knows, the
  same pair twice, a self-link, too many entries: `parse_links` returns
  None and says why. So does settings that cannot be read at all
  (Config.settings_readable). An unknown id is not malformed -- it is an
  agent that was removed -- and matches nothing.
- **Quarantine.** A quarantined agent starts nothing (its links out count
  for nothing), and a link into it carries only `ask` or `delegate`
  (INTO_QUARANTINE); anything else on it counts for nothing too. What a
  delegation into quarantine may carry, and what comes back, is collab.py's
  business (QUARANTINE_BRIEF_MAX, the "from a quarantined agent" mark).
- **askFirst** puts the approval card up for every call over that link,
  whatever the caller's own collaboration level says, except `off`, which
  still refuses.
- **Application agents** (G1 items 16 to 18). `Crew` is told two sets of
  ids by its caller, as it is told the quarantine: `apps`, the approved
  application agents, and `held`, manifests present but not approved
  (edited, refused, never approved). A link into an id in `apps` carries
  only INTO_APP (ask and delegate); a pass or a message to one is refused
  with application_line, link or no link. A link out of one counts for
  nothing: an application agent starts nothing with another agent. A link
  into or out of an id in `held` counts for nothing while it waits, and
  comes back as it was when the manifest is approved again (revoke and
  remove drop links; that is the revoke verb's job, not this module's). An
  id in neither set is an ordinary id, and an unknown one matches nothing.
  Unreadable settings and a quarantined caller refuse first, exactly as
  without application agents. With both sets empty, every rule here is
  the one before them, which is what keeps the Crew map page's copy in
  step until it mirrors these. There is no other switch: who may use an
  application agent is the link and nothing else. Teams (`crewTeams`)
  grant nothing and are not read here at all.

Links are the rule for calls agents start. They combine with what existed
before them -- the target switched on and taking work, the caller's
collaboration level, depth, cycles, the rate, lock and stop -- and the
stricter always wins. A pass the *person* starts is not governed by links
(they are its approver), but a pass into quarantine is refused.

Pure, standard library only: the daemon, the crew server, the CLI and the
tests read the same rules, and the Crew map page's own copy is checked
against this one in node (tests/test_crew_links.py).
"""
from __future__ import annotations

import re

#: What a link may allow, in the order the page shows them.
ABILITIES = ("ask", "delegate", "message", "pass")
#: Which crew tool each ability is the right to use.
TOOL_ABILITY = {"ask_agent": "ask", "delegate": "delegate",
                "message_agent": "message", "pass_conversation": "pass"}
#: Which ability each collab.Task kind needs.
KIND_ABILITY = {"ask": "ask", "delegate": "delegate", "message": "message", "pass": "pass"}
#: What a link into a quarantined agent may carry: a question, answered in a
#: side conversation of its own, and a task, given the brief only.
INTO_QUARANTINE = ("ask", "delegate")
#: The most of a brief (the task and its summary, or the question and its
#: context, together) that goes into a quarantined agent.
QUARANTINE_BRIEF_MAX = 1000
#: What a link into an application agent may carry (G1 item 17): a question
#: and a task. Not a pass, which would fill a session meant to be fresh,
#: and not a message, which waits for a turn the agent may never take.
INTO_APP = ("ask", "delegate")
#: The link limit, flat (G1 item 18): 128 (nine agents make 72 directed
#: pairs) plus 9 x 64, every voice agent and the main agent linked into every
#: application agent at the ceiling. Past this the list is not one anyone
#: wrote by hand or on the page. Never follows the agents present, so
#: removing one cannot turn a good list into an unreadable one. The Crew map
#: page's copy says 704 and tests/test_crew_links.py checks it.
LINKS_MAX = 704
#: The sanity ceiling on application agents (G1 item 19), and the voice
#: agents and the main agent that may each link into every one of them.
APPS_MAX = 64
VOICE_AND_MAIN_MAX = 9
#: The link limit once application agents are given (G1 item 18): a fixed
#: 704, not one that follows the agents present, so removing an agent never
#: turns a list that was fine into one that cannot be read.
LINKS_WITH_APPS_MAX = LINKS_MAX
QUARANTINE_MAX = 64
#: The keys a link has. Anything else makes the list unreadable: a guard
#: that cannot tell what an entry says closes rather than guesses.
LINK_KEYS = frozenset({"from", "to", "allow", "askFirst"})
_ID = re.compile(r"[a-z0-9][a-z0-9-]{0,47}")

#: The audit codes the refusals below carry (audit.REASONS has them).
CODES = ("no-link", "quarantined", "crew-unreadable")


def valid_id(value) -> bool:
    return isinstance(value, str) and bool(_ID.fullmatch(value))


#: Containers that iterate as letters or bytes, never as ids.
_NOT_A_LIST = (str, bytes, bytearray, memoryview)
#: What _once leaves in place of a collection that failed while being read.
_UNREADABLE_IDS = object()


def _once(value):
    """A caller's `apps` or `held`, read exactly once, for Crew.from_raw,
    which uses each twice (the limit, then the Crew): a generator or a map
    handed in would otherwise be used up by the first, and the second would
    see no application agent at all. Anything that is not a collection is
    left as it is, and one that fails while being read becomes
    _UNREADABLE_IDS, which is not iterable: parse_ids refuses both."""
    try:
        # Only an exact frozenset is already a snapshot: a subclass can
        # change what iterating it gives from one read to the next. Anything
        # else is read once into a plain tuple, which no one can subclass in.
        if value is None or type(value) is frozenset or isinstance(value, _NOT_A_LIST) or \
                not hasattr(value, "__iter__"):
            return value
        return tuple(value)
    except Exception:                   # noqa: BLE001 -- refused by parse_ids
        return _UNREADABLE_IDS


def _both(apps, held):
    """`apps` and `held`, each read once (_once). One object given as both
    is read once and that snapshot used for both, so a one-shot iterator
    cannot hand everything to `apps` and nothing to `held` -- and an id in
    both is waiting, the stricter reading. (everyone and links_max read
    each once and take the union, so they need neither.)"""
    if held is apps:
        snap = _once(apps)
        return snap, snap
    return _once(apps), _once(held)


def parse_ids(value, what: str = "the application agent ids") -> tuple[frozenset | None, str]:
    """A set of agent ids handed in by a caller (`apps`, `held`), checked:
    (ids, "") or (None, why). None is no ids. A string or bytes is refused
    rather than read as its letters, and so is any member that is not
    exactly a str and an agent id (valid_id: a pair, a padded or capitalised
    id, "", a str subclass): an id that matches no link id would quietly
    switch every rule here off for the agent it meant. Never raises. It
    reads `value` once; whoever reads it twice uses _once (or _both) first."""
    if value is None:
        return frozenset(), ""
    try:
        if isinstance(value, _NOT_A_LIST) or not hasattr(value, "__iter__"):
            return None, f"{what} are not a list of agent ids"
        ids = list(value)
        if not all(type(a) is str and valid_id(a) for a in ids):
            return None, f"{what} name something that is not an agent id"
        return frozenset(ids), ""
    except Exception:                   # noqa: BLE001 -- a guard closes
        return None, f"{what} could not be read"


def id_set(value, what: str = "the application agent ids") -> frozenset:
    """parse_ids for a caller with no way to say "unreadable" (everyone,
    links_max): TypeError instead, so a bad classification never passes for
    no application agents."""
    ids, why = parse_ids(value, what)
    if ids is None:
        raise TypeError(why)
    return ids


def links_max(apps=(), held=()) -> int:
    """The link limit: LINKS_MAX, whatever ids are given. The ids are still
    checked (a bad classification is a TypeError, as before)."""
    # Both checked before either is asked whether it is empty.
    apps, held = id_set(apps), id_set(held, "the waiting application agent ids")
    return LINKS_WITH_APPS_MAX if (apps or held) else LINKS_MAX


def parse_links(raw, max_links: int = LINKS_MAX) -> tuple[list[dict] | None, str]:
    """`crewLinks` as written, checked: (links, "") with each link
    normalised -- `allow` in ABILITIES order, `askFirst` a bool -- or (None,
    why) when the list cannot be read. A missing key is the default, [], by
    the time it gets here (runtime.DEFAULTS); a `null` written in its place
    is not a list, and so not readable. `max_links` is links_max(...)."""
    if not isinstance(raw, list):
        return None, "crewLinks is not a list"
    if len(raw) > max_links:
        return None, f"crewLinks has more than {max_links} links"
    out, pairs = [], set()
    for i, e in enumerate(raw, 1):
        if not isinstance(e, dict):
            return None, f"link {i} is not an object"
        extra = set(e) - LINK_KEYS
        if extra:
            return None, f"link {i} has a key no link has ({sorted(extra)[0][:24]})"
        frm, to = e.get("from"), e.get("to")
        if not valid_id(frm) or not valid_id(to):
            return None, f"link {i} does not name two agents by id"
        if frm == to:
            return None, f"link {i} links an agent to itself"
        allow = e.get("allow")
        if not isinstance(allow, list) or not all(isinstance(a, str) for a in allow):
            return None, f"link {i} has no list of what it allows"
        unknown = [a for a in allow if a not in ABILITIES]
        if unknown:
            return None, f"link {i} allows something no link can ({unknown[0][:24]})"
        if len(set(allow)) != len(allow):
            return None, f"link {i} lists an ability twice"
        ask_first = e.get("askFirst", False)
        if not isinstance(ask_first, bool):
            return None, f"link {i}'s askFirst is not true or false"
        if (frm, to) in pairs:
            return None, f"link {i} repeats a link from {frm} to {to}"
        pairs.add((frm, to))
        out.append({"from": frm, "to": to,
                    "allow": [a for a in ABILITIES if a in allow],
                    "askFirst": ask_first})
    return out, ""


def parse_quarantine(raw) -> tuple[frozenset | None, str]:
    """`crewQuarantine` as written: (ids, "") or (None, why). Missing is
    the default, [], nobody quarantined; an id given twice is the same id."""
    if not isinstance(raw, list):
        return None, "crewQuarantine is not a list"
    if len(raw) > QUARANTINE_MAX:
        return None, f"crewQuarantine has more than {QUARANTINE_MAX} entries"
    for i, a in enumerate(raw, 1):
        if not valid_id(a):
            return None, f"quarantine entry {i} is not an agent id"
    return frozenset(raw), ""


class Crew:
    """One reading of the two settings. `ok` False (with `why`) when either
    could not be read: then nothing is allowed and everything says so.

    `apps` and `held` are the application agent ids, approved and waiting
    (G1 item 16), from the manifests the caller read fresh. They are kept
    even when the lists cannot be read: they come from elsewhere, and a
    check that asks whether an id is an application agent (is_application)
    must not hear "no" because the crew lists failed.

    Nothing here raises on what it is given: as a crew list that cannot be
    read is a Crew that allows nothing, so is an `apps` or `held` that is
    not a collection of agent ids (parse_ids). Settings that cannot be read
    still say so first (from_raw), whatever `apps` and `held` are; an
    unreadable `apps` or `held` makes every id an application agent to
    is_application, so a check asking it closes too."""

    def __init__(self, links: list[dict] | None, quarantined: frozenset | None,
                 why: str = "", apps=(), held=()) -> None:
        apps, held = _both(apps, held)
        apps_ids, why_a = parse_ids(apps)
        held_ids, why_h = parse_ids(held, "the waiting application agent ids")
        self.apps_ok = apps_ids is not None and held_ids is not None
        self.ok = links is not None and quarantined is not None and self.apps_ok
        self.why = "" if self.ok else (why or why_a or why_h
                                       or "the crew settings could not be read")
        self.links = list(links or []) if self.ok else []
        self.quarantined = frozenset(quarantined or ()) if self.ok else frozenset()
        self.held = held_ids or frozenset()
        # An id both approved and waiting is waiting: the stricter reading.
        self.apps = (apps_ids or frozenset()) - self.held
        self._by_pair = {(e["from"], e["to"]): e for e in self.links}

    @classmethod
    def from_raw(cls, links_raw, quarantine_raw, readable: bool = True,
                 apps=(), held=()) -> "Crew":
        # One snapshot of each, used for the limit and for the Crew alike.
        apps, held = _both(apps, held)
        if not readable:
            return cls(None, None, "the settings could not be read", apps=apps, held=held)
        apps_ids, why_a = parse_ids(apps)
        held_ids, why_h = parse_ids(held, "the waiting application agent ids")
        ids_ok = apps_ids is not None and held_ids is not None
        # The settings are judged, and their reason given, before the ids';
        # with ids that cannot be read the crew allows nothing anyway, so
        # the wider limit only keeps a false "too many links" from hiding
        # the real reason.
        limit = links_max(apps_ids, held_ids) if ids_ok else LINKS_WITH_APPS_MAX
        links, why_l = parse_links(links_raw, limit)
        quarantined, why_q = parse_quarantine(quarantine_raw)
        return cls(links, quarantined, why_l or why_q or why_a or why_h,
                   apps=apps, held=held)

    def is_application(self, agent: str) -> bool:
        """Whether `agent` is an application agent, approved or waiting: what
        decides that a pass or a message to it is refused (application_line),
        whoever starts it. When `apps` or `held` could not be read, every
        agent is: a guard asking this closes."""
        return (not self.apps_ok) or agent in self.apps or agent in self.held

    def is_quarantined(self, agent: str) -> bool:
        """Whether `agent` is held apart. Unreadable settings hold everyone:
        a guard asking this closes."""
        return (not self.ok) or agent in self.quarantined

    def link(self, frm: str, to: str) -> dict | None:
        return self._by_pair.get((frm, to)) if self.ok else None

    def abilities(self, frm: str, to: str) -> list[str]:
        """What `frm` may do to `to` as things stand: its link's abilities,
        none from a quarantined agent, only INTO_QUARANTINE into one; none
        from an application agent, none into or out of a waiting one, only
        INTO_APP into an approved one."""
        e = self.link(frm, to)
        if e is None or frm == to or frm in self.quarantined:
            return []
        if self.is_application(frm) or to in self.held:
            return []
        allow = list(e["allow"])
        if to in self.quarantined:
            allow = [a for a in allow if a in INTO_QUARANTINE]
        if to in self.apps:
            allow = [a for a in allow if a in INTO_APP]
        return allow

    def allows(self, frm: str, to: str, ability: str) -> bool:
        return ability in self.abilities(frm, to)

    def asks_first(self, frm: str, to: str) -> bool:
        e = self.link(frm, to)
        return bool(e and e["askFirst"])

    def reach(self, frm: str) -> dict[str, list[str]]:
        """Every agent `frm` may do something to, with what."""
        out = {}
        for e in self.links:
            if e["from"] == frm:
                got = self.abilities(frm, e["to"])
                if got:
                    out[e["to"]] = got
        return out

    def reached_by(self, to: str) -> dict[str, list[str]]:
        out = {}
        for e in self.links:
            if e["to"] == to:
                got = self.abilities(e["from"], to)
                if got:
                    out[e["from"]] = got
        return out

    def starts_anything(self, frm: str) -> bool:
        """Whether `frm` has any way to reach anyone: what decides whether
        its crew server lists the collaboration tools at all."""
        return bool(self.reach(frm))


def everyone(ids, apps=(), held=()) -> list[dict]:
    """"Link everyone as before": every ordered pair of `ids`, each allowing
    every ability, none asking first -- what collaboration was before M8.
    Application agents, approved (`apps`) and waiting (`held`), are left
    out at either end, so one is only ever linked on purpose. Either one
    not a collection of agent ids is a TypeError: this has no other way to
    say no."""
    leave_out = id_set(apps) | id_set(held, "the waiting application agent ids")
    ids = [a for a in dict.fromkeys(ids) if valid_id(a) and a not in leave_out]
    return [{"from": a, "to": b, "allow": list(ABILITIES), "askFirst": False}
            for a in ids for b in ids if a != b]


# --- what is said ------------------------------------------------------------

VERBS = {"ask": "ask", "delegate": "give a task to", "message": "leave a message for",
         "pass": "pass this conversation to"}


def refusal(crew: Crew, frm: str, to: str, ability: str, to_label: str) -> tuple[str, str]:
    """Why the crew settings refuse `frm` doing `ability` to `to`, as
    (sentence for the calling agent, audit code); ("", "") when they allow
    it. Run at request, at approval, when queued work starts and when its
    result is delivered (collab.py)."""
    if not crew.ok:
        return (f"The crew links can't be read ({crew.why}), so no agent may start anything "
                f"with another until they are fixed on the Crew map."), "crew-unreadable"
    if frm in crew.quarantined:
        return ("You are quarantined, so you can't start anything with other agents. The "
                "person can release you on the Crew map."), "quarantined"
    if crew.allows(frm, to, ability):
        return "", ""
    if to in crew.quarantined and crew.link(frm, to) and ability not in INTO_QUARANTINE:
        return (f"{to_label} is quarantined, so it can only be asked a question or given a "
                f"task, with the brief alone."), "quarantined"
    # Application agents (G1 items 16, 17), only after everything above,
    # which is exactly today's. Nothing below allows: Crew.abilities already
    # gave nothing for these, and this only picks the sentence. Each is
    # "no-link" in the audit log: the Crew map is what refuses it, and
    # audit.REASONS takes no new word from this module.
    if frm in crew.held:
        return ("You are waiting for the person to approve you on the Application Agents "
                "tab, so you can't start anything with other agents."), "no-link"
    if crew.is_application(frm):
        return ("You are an application agent, so you can't start anything with other "
                "agents."), "no-link"
    if to in crew.held:
        return held_line(to_label), "no-link"
    if crew.is_application(to) and ability not in INTO_APP:
        return application_line(to_label), "no-link"
    return (f"The Crew map has no link from you to {to_label} that lets you "
            f"{VERBS.get(ability, ability)} {to_label}, so nothing was sent."), "no-link"


def application_line(label: str) -> str:
    """What is said when anyone, an agent or the person, would pass a
    conversation to an application agent or leave it a message (G1 item 17,
    and item 22 row 33 for collab.check)."""
    return f"{label} is an application agent: it can only be asked a question or given a task."


def held_line(label: str) -> str:
    """What an agent is told when its link goes to an application agent
    whose manifest waits for the person's approval (G1 item 16)."""
    return (f"{label} is waiting for the person to approve it on the Application Agents "
            f"tab, so no agent can reach it until then, and nothing was sent.")


def search_refusal(crew: Crew, frm: str) -> tuple[str, str]:
    """Why the crew settings refuse `frm` searching or reading saved chats
    (master plan, M20), as (sentence for the calling agent, audit code), or
    ("", ""). Chat search reaches what other agents said, so it is held as
    the crew tools are, by the same reading: crew settings that cannot be
    read refuse it, and a quarantined agent searches nothing (question 11).
    A link grants nothing here -- which chats an agent may see is its own
    `chatSearch` and each chat's own sharing (chat_search.py) -- so there is
    no target and no ability to check. Run when the call is made and again
    before its answer is handed back."""
    if not crew.ok:
        return (f"The crew settings can't be read ({crew.why}), so no agent may search saved "
                f"chats until they are fixed on the Crew map."), "crew-unreadable"
    if frm in crew.quarantined:
        return ("You are quarantined, so you can't search or read saved chats. The person can "
                "release you on the Crew map."), "quarantined"
    return "", ""


def quarantined_line(label: str) -> str:
    """What is said when the person passes a conversation into quarantine."""
    return f"{label} is quarantined. Release it on the Crew map first."


# --- what the Crew map may write (M9) -------------------------------------------

def check_write(links_raw, quarantine_raw, known_ids, saved_links=None,
                saved_quarantine=None, apps=(), held=()) -> tuple[dict | None, str]:
    """Whether the Crew map may save these two lists, as ({"crewLinks":
    normalised, "crewQuarantine": ids}, "") or (None, why). Stricter than
    reading: what the daemon *reads* tolerates an id nobody has (an agent
    removed or renamed since, which matches nothing), but nothing the page
    writes may name one -- unless that very link, or that quarantined id,
    is already saved, so a stale entry the person has not touched does not
    block every other edit. Beyond parse_links and parse_quarantine:

    - every id is a configured agent (`known_ids`), or carried over: a link
      to or from an id nobody has may stay as saved or narrow (fewer
      abilities, ask-first kept), never widen, because the id may come back
      (Codex review of M9);
    - no id is quarantined twice;
    - a quarantined agent has no link out (it starts nothing; quarantining
      on the page drops them), and a link into one allows only
      INTO_QUARANTINE -- a list that says more than will happen is not
      written;
    - application agents (`apps`, approved, and `held`, waiting): an
      approved one is a known id; none has a link out, and a link into one
      allows only INTO_APP. A waiting one is not a known id, so a link to it
      stays only as saved or narrower (its links come back when it is
      approved again), and a new one waits for the approval. The limit is
      links_max(apps, held). With both empty, all of this is as before.

    `agentvoice crew check` runs this with the settings on disk, and the
    page saves nothing it refuses."""
    # `held` names the waiting manifests here; below it is the quarantine,
    # as it always was in this function, so the waiting ones are `waiting`.
    # Either one not a collection of agent ids saves nothing.
    apps, held = _both(apps, held)
    apps, why = parse_ids(apps)
    if apps is None:
        return None, why
    waiting, why = parse_ids(held, "the waiting application agent ids")
    if waiting is None:
        return None, why
    apps = apps - waiting
    links, why = parse_links(links_raw, links_max(apps, waiting))
    if links is None:
        return None, why
    held, why = parse_quarantine(quarantine_raw)
    if held is None:
        return None, why
    # Today's checks see approved application agents as known ids; a waiting
    # one is refused only after them (after the quarantine checks), below,
    # even when a voice agent also claims the id (G1 item 27).
    known = set(known_ids) | apps
    # What was saved, read as the daemon reads it; unreadable carries nothing.
    old_links = parse_links(saved_links, links_max(apps, waiting))[0] or []
    old_pairs = {(e["from"], e["to"]): e for e in old_links}
    old_held = {a for a in (saved_quarantine if isinstance(saved_quarantine, list) else [])
                if valid_id(a)}
    for i, e in enumerate(links, 1):
        was = old_pairs.get((e["from"], e["to"]))
        carried = was is not None and set(e["allow"]) <= set(was["allow"]) and (
            e["askFirst"] or not was["askFirst"])
        for end in (e["from"], e["to"]):
            if end not in known and end not in waiting and not carried:
                return None, (f"link {i} names {end}, which is no agent here now "
                              f"(removed, or renamed)")
        if e["from"] in held:
            return None, (f"link {i} starts at {e['from']}, which is quarantined and so "
                          f"starts nothing")
        if e["to"] in held:
            extra = [a for a in e["allow"] if a not in INTO_QUARANTINE]
            if extra:
                return None, (f"link {i} lets {e['from']} {VERBS.get(extra[0], extra[0])} "
                              f"{e['to']}, which is quarantined: only ask and delegate go in")
        for end in (e["from"], e["to"]):
            if end in waiting and not carried:
                return None, (f"link {i} names {end}, which is waiting for approval on "
                              f"the Application Agents tab")
        if e["from"] in apps or e["from"] in waiting:
            return None, (f"link {i} starts at {e['from']}, which is an application agent "
                          f"and so starts nothing")
        if e["to"] in apps or e["to"] in waiting:
            extra = [a for a in e["allow"] if a not in INTO_APP]
            if extra:
                return None, (f"link {i} lets {e['from']} {VERBS.get(extra[0], extra[0])} "
                              f"{e['to']}, which is an application agent: only ask and "
                              f"delegate go in")
    if len(raw_order(quarantine_raw)) != len(quarantine_raw):
        return None, "the quarantine names an agent twice"
    for a in raw_order(quarantine_raw):
        if a not in known and a not in waiting and a not in old_held:
            return None, f"the quarantine names {a}, which is no agent here now"
        # A waiting manifest is no agent yet, even if a voice agent also
        # claims the id (G1 item 27); one already saved stays, as above.
        if a in waiting and a not in old_held:
            return None, (f"the quarantine names {a}, which is waiting for approval on the "
                          f"Application Agents tab")
    return {"crewLinks": links, "crewQuarantine": raw_order(quarantine_raw)}, ""


def raw_order(quarantine_raw) -> list[str]:
    """A quarantine list as written, each id once, in its first place."""
    return list(dict.fromkeys(quarantine_raw)) if isinstance(quarantine_raw, list) else []


# --- one application agent asking another (the app agents v2 contract, section 7) ----------

#: How strict each collaboration level is; one that is not here is "ask".
STRICTNESS = {"allow": 0, "announce": 1, "ask": 2, "off": 3}


class Ask:
    """One application agent's question to another, as the daemon keeps it from
    its own launch and turn records: never from what the asking agent sent.

    `asker` and `target` are application agents; `origin` is who the asker
    works for, "=person" or an agent's id. The rest is known only where the
    call was made, and left out by the target's hook, which has the caller word
    alone: `asker_fp` and `target_fp`, what each was approved as then; `level`,
    the origin's level it was let through at; `running()`, whether the turn
    that asked is still the one under way."""
    __slots__ = ("asker", "origin", "target", "asker_fp", "target_fp", "level", "running")

    def __init__(self, asker: str, origin: str, target: str, asker_fp: str = "",
                 target_fp: str = "", level: str = "", running=None) -> None:
        self.asker, self.origin, self.target = asker, origin, target
        self.asker_fp, self.target_fp = asker_fp, target_fp
        self.level, self.running = level, running

    @property
    def word(self) -> str:
        """The caller word the target is started under."""
        return f"{self.asker}+{self.origin}"


def ask_level(crew, origin: str, target: str, view) -> str:
    """The level `origin` would ask `target` at by itself: its collaboration
    level, or "ask" when its link asks first. The person's is "allow": what
    they start needs no card from themselves."""
    import callerword
    if origin == callerword.PERSON:
        return "allow"
    level = view.collaboration_for(origin)
    if level not in STRICTNESS:
        return "ask"
    return "ask" if level != "off" and crew.asks_first(origin, target) else level


#: What a caller is told of an agent whose program is told its rules and whose
#: own switch, "Let my agents ask it anyway", is not on.
NOT_ANYWAY = "The person has not let agents ask it on Antigravity."
#: Whether that switch opens anything at all. The person opened it on
#: 2026-12-28: one turn at a time for each agent, and a warning that says what
#: two chats could still pass each other. Anything but True shuts it for every
#: agent, whatever its switch says, and what chats there are go.
ANYWAY_OPEN = True
NOT_YET = "No agent can ask it while it runs on Antigravity; only the person can."


def anyway(view, target: str) -> tuple[bool, str, str]:
    """(needs, at, why) of `target`'s own switch, read now: whether it needs one
    to be asked by an agent at all (it runs focused), when the person confirmed
    it, and why it may not be asked ("" when it may). Only ever one more
    condition: the link, quarantine and the rest are judged as for any other.
    What can't be told is off."""
    import appagents
    needs = True
    try:
        spec = view.agent_by_id(target)
        if not isinstance(spec, dict) or spec.get("kind") != "app":
            return False, "", ""        # no switch: refused, or not, for what it is
        needs = appagents.is_focused(spec["agent"])
        if not needs:
            return False, "", ""
        if ANYWAY_OPEN is not True:
            return True, "", NOT_YET
        import appsettings
        seen = view.app_view()
        agent = seen.listing.get(target)
        on, _digest, _why, at = appagents.ask_anyway(
            agent, seen.entries[target],
            appsettings.read(target, agent.page, (agent.parts or {}).get("settings", "")))
        if on is True and isinstance(at, str) and at:
            return True, at, ""
    except Exception:                   # noqa: BLE001 -- off
        pass
    return needs, "", NOT_ANYWAY


def asks_refusal(crew, call, view) -> tuple[str, str]:
    """(why, code) an application agent's question to another may not go on,
    ("", "") when it may. The one judge, at the call and after its card, just
    before it starts, on the sweep, before the answer goes back, and by the
    target's launch and its hook at every tool. `view` is the settings read for
    this check (runtime.Config). Never raises: what cannot be told is refused."""
    try:
        return _asks_refusal(crew, call, view)
    except Exception as e:              # noqa: BLE001 -- a guard closes
        return (f"Whether one application agent may ask another could not be checked "
                f"({type(e).__name__}), so nothing goes on."), "unreadable"


def watch_refusal(word, target: str, view) -> str:
    """Why a caller may not watch through this agent now, or "" when it may."""
    import callerword
    try:
        who = callerword.parse(word)
        if who is None:
            return "Who asked for this watch can't be checked."
        if word == callerword.PERSON:
            return ""
        crew = view.crew()
        if not crew.ok:
            return "The crew settings can't be read."
        if who[1]:
            # The page has room for the reason, not for what follows from it.
            return asks_refusal(crew, Ask(*who, target), view)[0].partition(", so ")[0]
        why = view.caller_refusal(word)
        if why:
            return why
        if not any(crew.allows(word, target, ability) for ability in INTO_APP):
            if crew.is_quarantined(word):
                return f"{word} is quarantined."
            return f"The Crew map has no link from {word} to {target} for a watch."
        if ask_level(crew, word, target, view) == "off":
            return f"Collaboration is off for {word}."
        return anyway(view, target)[2]
    except Exception:                   # noqa: BLE001 -- a guard closes
        return "Who may use this watch can't be checked."


def _asks_refusal(crew, call, view):
    import hmac

    import appagents
    import appsettings
    import callerword
    if crew is None or crew.ok is not True:
        return ("The crew settings can't be read, so no application agent may ask another until "
                "they are fixed on the Crew map."), "crew-unreadable"
    if callerword.parse(call.word) != (call.asker, call.origin) or not valid_id(call.target):
        return "Who is asking whom can't be told, so nothing goes on.", "unknown"
    if not isinstance(call.asker_fp, str) or not isinstance(call.target_fp, str) \
            or call.level not in ("", "allow", "announce", "ask"):
        return "What was asked, and how, can't be told, so nothing goes on.", "unknown"
    if call.target in (call.asker, call.origin):
        return "That would go round in a circle, so nothing goes on.", "cycle"
    person = call.origin == callerword.PERSON
    for one in (call.asker, call.target) + (() if person else (call.origin,)):
        if crew.is_quarantined(one):
            return f"{one} is quarantined, so nothing goes on.", "quarantined"
    specs = []
    for who, fp in ((call.asker, call.asker_fp), (call.target, call.target_fp)):
        spec = view.agent_by_id(who)
        if not isinstance(spec, dict) or spec.get("kind") != "app":
            return f"{who} is not approved now, so nothing goes on.", "not-approved"
        if fp and not hmac.compare_digest(fp, spec["fingerprint"]):
            return (f"{spec['label']}'s files or its approval changed after this was asked, so it "
                    f"did not go on."), "changed"
        if spec["settings"]["why"] != "":
            return f"The choices you made for {spec['label']} can't be used now.", "choices"
        why = appagents.rules_refusal(spec["agent"], spec["settings"]["rules"])
        if why:
            return f"{spec['label']} can't be held to its rules: {why}.", "rule-not-held"
        specs.append(spec)
    asker, target = specs
    A, T = asker["label"], target["label"]
    if call.target not in asker["asks"]:
        return f"{A} is not approved to ask {T}.", "no-link"
    if asker["page"] is not None:
        part = appsettings.does_part(asker["page"], "asks.allow")
        if part is not None and asker["settings"]["values"].get(part["key"]) is not True:
            return f"“{part['label']}” is off for {A}, so it asks nobody.", "off"
    needs, _at, why = anyway(view, call.target)
    if why:
        return why, "focused"
    from runtime import app_needs
    # With its switch on, its program is judged as for the person, who let them.
    why = appagents.program_refusal(app_needs(target), target["agent"],
                                    "person" if needs else "callers", target["level"])
    if why:
        return f"{T} can't be asked by another agent: {why}.", "rule-not-held"
    why = _carried_refusal(asker["settings"]["rules"], target)
    if why:
        return f"{T} could go round a rule {A} is held to: {why}.", "rule-not-held"
    if asker.get("excludedPaths") is not False:
        other = [t for t in target.get("appTools") or () if t not in appsettings.FILE_RULE_TOOLS]
        why = f"it has the tool {str(other[0])[:40]}, which can't be held to them" if other else \
            appagents.program_refusal({**app_needs(target), "excludedPaths": {}}, target["agent"],
                                      "person" if needs else "callers", target["level"])
        if why:
            return f"{T} can't be held to the paths {A} may never open: {why}.", "rule-not-held"
    if not person:
        why = view.caller_refusal(call.origin)
        if why:
            return f"Who {A} works for can't be used: {why}.", "unknown"
        if not any(crew.allows(call.origin, call.asker, a) for a in INTO_APP):
            return f"The Crew map no longer links {call.origin} to {A}.", "no-link"
        if not crew.allows(call.origin, call.target, "ask"):
            return (f"The Crew map has no link that lets {call.origin} ask {T}, so {A} can't ask "
                    f"it for {call.origin} either."), "no-link"
        now = ask_level(crew, call.origin, call.target, view)
        if now == "off":
            return (f"Collaboration is off for {call.origin}, so {A} can't ask {T} for it."), "off"
        if call.level and STRICTNESS[now] > STRICTNESS[call.level]:
            return (f"{call.origin}'s collaboration setting changed after this was asked (or its "
                    f"link now asks you first), so it did not go on."), "changed"
    if call.running is not None and call.running() is not True:
        return "The turn that asked is over, so nothing goes on.", "stopped"
    return "", ""


def _carried_refusal(rules: dict, target: dict) -> str:
    """Why `target` could do for its asker what a rule of the asker's
    refuses; "" when it is held to every one of them, or can't touch what they
    are about. An empty "never" list and "names or inside" restrict nothing."""
    import appagents
    import appsettings
    tools = list(target.get("appTools") or ())
    for rule, value in rules.items():
        if rule == "paths.never" and value == [] or rule == "files.contents" and value == "inside":
            continue
        if rule == "notes.write":
            if target.get("notes") != "write":
                continue
            if "shell" in tools:
                return "it can run commands that write notes"
        else:
            other = [t for t in tools if t not in appsettings.FILE_RULE_TOOLS]
            if other:
                return f"it has the tool {str(other[0])[:40]}, which no file rule covers"
            if not set(tools) - {"web"}:
                continue                # it opens no file
        why = appagents.rules_refusal(target["agent"], [rule])
        if why:
            return why
    return ""
