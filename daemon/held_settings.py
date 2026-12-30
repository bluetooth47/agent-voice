"""Which settings give an agent power, and what of them counts ("hold and show",
hold.py; the app agents v2 contract, section 5).

Everything here is worked out from two readings: the settings as saved, and
the record of what the person confirmed. Each power is one *item* with an id
of its own and a plain value:

    level:ID            [program, level]    level:main:PROGRAM  level
    link:FROM>TO        {"allow": [...], "askFirst": bool}
    quarantine:ID       true: held apart
    tool:ID:KEY         "on", "off" or "on:<fingerprint>"   (ID `*`: every agent)
    skill:ID:NAME       "off"
    field:ID:FIELD      the value (FIELDS)
    communal:ID         true: takes nothing from Communal

`items` reads them from settings, `count` says what one counts for beside what
is recorded, and `lay` writes values for some of them back into settings.

    agent:ID            true: an agent the person knows, with the limits it has

An agent the record does not name has the narrowest of everything: a limit that
is gone from the settings cannot be seen there, so an agent taken out and put
back, or a record deleted, must not read as "no limits were set". A list in here that cannot be read is made unreadable for everybody: whoever
reads it then closes, as before.

Application agents and the shared "never touch" list are hold.py's own.
"""
from __future__ import annotations

import json
import re

LEVELS = ("ask", "edits", "trusted")
MAIN, ALL = "main", "*"             # no agent's id can be *

#: (field of a voice agent's entry, the main agent's key, kind, default). A
#: tuple: later is looser. `value`: "" takes the power away, anything else is
#: a new one. `exact`: no value is known to be less than another.
FIELDS = (
    ("projectDir", "projectDir", "value", ""),
    ("endpointUrl", "endpointUrl", "value", ""),
    ("endpointIsAgent", "endpointIsAgent", (False, True), False),
    ("extraArgs", "mainExtraArgs", "exact", []),
    ("chatSearch", "mainChatSearch", ("off", "own", "all"), "own"),
    ("notesWrite", "mainNotesWrite", ("deny", "allow"), "allow"),
    ("collaboration", "mainCollaboration", ("off", "ask", "announce", "allow"), "announce"),
    ("acceptsWork", "mainAcceptsWork", (False, True), True),
    ("enabled", None, (False, True), True),
)
#: What an agent the record does not know has least of. Not `enabled`: it
#: still answers, at Ask.
NARROWEST = ("chatSearch", "notesWrite", "collaboration", "acceptsWork")
_FIELD = {f: (main, kind, default) for f, main, kind, default in FIELDS}
_BUILTIN = {"desktop": "desktopTools", "browser": "browserTools",
            "omarchySkill": "omarchySkill", "agentvoiceSkill": "agentvoiceSkill"}
#: On when nobody ever touched them.
_ON_BY_DEFAULT = ("omarchySkill", "agentvoiceSkill")

#: Every setting whose change can wait: the page announces a write to one.
GUARDED = frozenset({"voiceAgents", "permissions", "crewLinks", "crewQuarantine", "mainTools",
                     "sharedTools", "mainSkillsOff", "communalOff", "appAgentApprovals",
                     "neverTouch", *_BUILTIN.values(), *(main for _, main, _, _ in FIELDS if main)})
#: The fields of a voice agent's entry an item is made of.
GUARDED_FIELDS = frozenset({"level", "agent", "tools", "skillsOff", *_FIELD})
KINDS = ("agent", "level", "link", "quarantine", "tool", "skill", "field", "communal")

_ID = re.compile(r"[a-z0-9][a-z0-9-]{0,47}")
#: In place of a list that cannot be read: no reader takes it for one.
UNREADABLE = "unreadable"
_MANY = 1 << 20


def _program(entry: dict) -> str:
    return str(entry.get("agent") or "claude").strip().lower()


def _ident(entry: dict) -> str:
    """The id runtime._agents gives this entry."""
    import runtime
    raw = entry.get("id")
    raw = raw.strip() if isinstance(raw, str) else ""
    if _ID.fullmatch(raw) and raw not in runtime.RESERVED_IDS:
        return raw
    return runtime.agent_id_for(" ".join(str(entry.get("name") or "").lower().split()))


def _entries(values: dict) -> list[tuple[str, dict]]:
    raw = values.get("voiceAgents")
    return [(_ident(e), e) for e in raw if isinstance(e, dict)] if isinstance(raw, list) else []


def _plain_words(entry: dict) -> bool:
    """Whether everybody reads the same id out of this entry. The page and the
    daemon each work it out, and trim and split odd spaces differently."""
    raw, name = entry.get("id"), entry.get("name")
    if raw not in (None, "") and not (isinstance(raw, str) and _ID.fullmatch(raw)):
        return False
    return bool(raw) or (isinstance(name, str) and name.isascii() and name.isprintable())


def _unsure(values: dict) -> set[str]:
    """Ids that name no one agent for certain: more than one entry claims it,
    or an entry's own words can be read as another. None of them has any power
    (only a hand edit makes one)."""
    got = _entries(values)
    ids = [i for i, _ in got]
    return {i for i, e in got if ids.count(i) > 1 or not _plain_words(e)}


def _field_now(holder: dict, key: str, field: str):
    """A field as its own reader takes it."""
    import runtime
    if field == "collaboration":
        return runtime.collab_choice(holder, key)
    if field == "chatSearch":
        return runtime.chat_search_choice(holder, key)
    if field == "notesWrite":
        return runtime.notes_choice(holder, key)
    if field == "acceptsWork":
        return runtime.accepts_choice(holder, key)
    raw = holder.get(key)
    if field == "enabled":
        return raw is not False
    if field == "endpointIsAgent":
        return raw not in (None, False)     # only a plain false is surely less
    if field == "extraArgs":
        return [] if raw is None else raw
    return "" if raw is None else raw.strip() if isinstance(raw, str) else raw


def _tools(raw, agent_id: str, out: dict) -> None:
    import runtime
    for key, value in raw.items() if isinstance(raw, dict) else ():
        if key in _BUILTIN:
            if value in ("on", "off"):
                out[f"tool:{agent_id}:{key}"] = value
        elif isinstance(key, str) and runtime.DETECTED_KEY.fullmatch(key):
            good = isinstance(value, str) and runtime.APPROVAL.fullmatch(value)
            out[f"tool:{agent_id}:{key}"] = value if good else "off"


def _skills(raw, agent_id: str, out: dict) -> None:
    import runtime
    for name in runtime.skills_off_choice(raw) or ():
        out[f"skill:{agent_id}:{name}"] = "off"


def _truth(value) -> bool:
    """Config.get_bool's reading."""
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "on")
    return bool(value)


def items(values: dict) -> dict:
    """{id: value} of every item these settings hold."""
    import crew_links
    out: dict = {f"agent:{MAIN}": True}
    unsure = _unsure(values)
    for agent_id, e in _entries(values):
        if agent_id in unsure:
            continue
        out[f"agent:{agent_id}"] = True
        level = e.get("level")
        out[f"level:{agent_id}"] = [_program(e), level if level in LEVELS else "ask"]
        _tools(e.get("tools"), agent_id, out)
        _skills(e.get("skillsOff"), agent_id, out)
        for field in _FIELD:
            out[f"field:{agent_id}:{field}"] = _field_now(e, field, field)
    levels = values.get("permissions")
    for program, level in levels.items() if isinstance(levels, dict) else ():
        out[f"level:{MAIN}:{program}"] = level if level in LEVELS else "ask"
    _tools(values.get("mainTools"), MAIN, out)
    shared = values.get("sharedTools")
    if isinstance(shared, dict):
        _tools({k: v for k, v in shared.items() if k not in _BUILTIN}, ALL, out)
    for tool, key in _BUILTIN.items():
        if values.get(key) is not None:
            out[f"tool:{ALL}:{tool}"] = "on" if _truth(values[key]) else "off"
    _skills(values.get("mainSkillsOff"), MAIN, out)
    for field, (main, _, _) in _FIELD.items():
        if main:
            out[f"field:{MAIN}:{field}"] = _field_now(values, main, field)
    for link in crew_links.parse_links(values.get("crewLinks", []), _MANY)[0] or ():
        out[f"link:{link['from']}>{link['to']}"] = {"allow": link["allow"],
                                                    "askFirst": link["askFirst"]}
    for agent_id in crew_links.parse_quarantine(values.get("crewQuarantine", []))[0] or ():
        out[f"quarantine:{agent_id}"] = True
    off = values.get("communalOff")
    for agent_id in off if isinstance(off, list) else ():
        if isinstance(agent_id, str) and _ID.fullmatch(agent_id):
            out[f"communal:{agent_id}"] = True
    return out


def who(item: str) -> str:
    """The agent that gains by an item."""
    kind, rest = item.split(":", 1)
    return rest.split(">")[0] if kind == "link" else rest.split(":", 1)[0]


# --- what one counts for ----------------------------------------------------------------

def _rank(level) -> int:
    return LEVELS.index(level) if level in LEVELS else 0


def count(item: str, now, was):
    """(what the item counts for, whether something of it is held). `now` is
    None when the settings do not have it, `was` when the record does not."""
    kind, rest = item.split(":", 1)
    if kind == "agent":
        return (True, False) if now and was else (None, bool(now))
    if kind == "level":
        if ":" in rest:                             # the main agent's, by program
            level = LEVELS[min(_rank(now), _rank(was))]
            return (None if now is None else level), _rank(now) > _rank(was)
        if now is None:
            return None, False
        same = isinstance(was, list) and len(was) == 2 and was[0] == now[0]
        level = LEVELS[min(_rank(now[1]), _rank(was[1]) if same else 0)]
        return [now[0], level], _rank(now[1]) > _rank(level)
    if kind == "link":
        return _link(now, was)
    if kind == "quarantine":
        return (True, True) if was and not now else (now, False)
    if kind == "communal":
        return (None, True) if now and not was else (now, False)
    if kind == "skill":
        return ("off", True) if was == "off" and now != "off" else (now, False)
    if kind == "tool":
        if now == was or now == "off":
            return now, False
        if now is None:
            # Follows what every agent has, which is confirmed by itself. Not
            # when it was off here: that is switching it on.
            return ("off", True) if was == "off" else (None, False)
        if was is None and now == "on" and rest in {f"{ALL}:{t}" for t in _ON_BY_DEFAULT}:
            return now, False
        return was, True
    if kind == "field":
        return _field(rest.split(":", 1)[1], now, was)
    raise ValueError(item[:20])


def chosen(item: str, had, shown, now):
    """The item after the person's change: `had` (what it counted for), with
    only what differs between what the page showed them and what it saves.
    So a value beside the one they changed never comes along."""
    kind = item.split(":", 1)[0]
    if shown is None or now is None or had is None and kind != "link":
        return now
    if kind == "level" and isinstance(now, list):
        return [n if n != s else h for h, s, n in zip(had, shown, now)]
    if kind == "link":
        had = had or {"allow": [], "askFirst": True}
        import crew_links
        allow = [a for a in crew_links.ABILITIES
                 if (a in now["allow"] if (a in now["allow"]) != (a in shown["allow"])
                     else a in had["allow"])]
        ask = now if now["askFirst"] != shown["askFirst"] else had
        return {"allow": allow, "askFirst": ask["askFirst"]}
    if kind == "field" and isinstance(now, list) and isinstance(shown, list) \
            and isinstance(had, list) and shown != had:
        # Launch flags, while some of what is saved waits: each flag taken out
        # goes, each one put in comes, and one that was only standing beside
        # them stays as it was confirmed. The order may then not be what is
        # saved; it waits in the list, at what was confirmed.
        out, gone = list(had), list(shown)
        for flag in now:
            if flag in gone:
                gone.remove(flag)
            else:
                out.append(flag)
        for flag in gone:
            if flag in out:
                out.remove(flag)
        return out
    return now


def _link(now, was):
    if now is None:
        return None, False
    if was is None:
        return None, True
    allow = [a for a in now["allow"] if a in was["allow"]]
    ask = now["askFirst"] or was["askFirst"]
    held = allow != now["allow"] or ask != now["askFirst"]
    return {"allow": allow, "askFirst": ask}, held


def _field(field: str, now, was):
    _, order, default = _FIELD[field]
    limit = default if was is None else was
    if now is None or (type(now) is type(limit) and now == limit):
        return now, False
    if order == "value":
        return (now, False) if now == "" else (limit, True)
    if order == "exact":
        return limit, True
    if now in order and limit in order and order.index(now) <= order.index(limit):
        return now, False
    return (limit if limit in order else order[0]), True


def _alive(item: str, now: dict, here: set) -> bool:
    """Whether an item is about anybody still: what is recorded of an agent
    that is gone holds nothing. A quarantine stays: links may still name it."""
    return item in now or item.startswith("quarantine:") or who(item) in here


def made(was: dict, now: dict) -> set[str]:
    """The agents a save adds: ids that are new while every agent there was
    is still there. One that takes another's place in the list, or was there
    under an id that can be read two ways, was not made here."""
    if _unsure(was) or _unsure(now):
        return set()
    before, after = ({i for i, _ in _entries(v)} for v in (was, now))
    return after - before if before <= after else set()


def there(values: dict) -> set[str]:
    return {MAIN, ALL, *(i for i, _ in _entries(values))}


def held(values: dict, recorded: dict) -> dict:
    """{id: (what is saved, what it counts for, what is recorded)} of every
    item that is held."""
    now, here, out = items(values), there(values), {}
    for item in sorted(set(now) | set(recorded)):
        if item.split(":", 1)[0] not in KINDS or not _alive(item, now, here):
            continue
        counts, wait = count(item, now.get(item), recorded.get(item))
        if wait:
            out[item] = (now.get(item), counts, recorded.get(item))
    return out


def bare(values: dict, recorded: dict) -> bool:
    """Whether these settings are what a new install has: no agent but the main
    one, nothing that waits but that agent, and with no record nothing but what
    everybody starts with. It makes nothing count: a limit the person had set
    is gone from such settings too. It only says how the page asks."""
    return not _entries(values) and not values.get("appAgentApprovals") \
        and set(held(values, recorded)) == {f"agent:{MAIN}"} \
        and (bool(recorded) or all(_plain(i, v) for i, v in items(values).items()
                                   if not i.startswith("agent:")))


def unknown(values: dict, recorded: dict) -> set[str]:
    """The agents nobody confirmed that they are there."""
    return {i for i in {MAIN, *(i for i, _ in _entries(values))}
            if recorded.get(f"agent:{i}") is not True}


def lowered(values: dict, recorded: dict) -> dict:
    """The record after these settings: down with whatever is tighter there,
    and as it was for what is held."""
    now, here, out = items(values), there(values), {}
    unsure = _unsure(values)
    raw = values.get("appAgentApprovals")
    apps = {e.get("id") for e in raw if isinstance(e, dict)} if isinstance(raw, list) else set()
    for item in set(now) | set(recorded):
        if item.startswith("link:"):
            frm, to = item[5:].split(">", 1)
            if frm not in here or not (to in here or to in apps):
                continue            # one end is gone: a link to whoever takes its id is a new one
        if item.split(":", 1)[0] not in KINDS or who(item) in unsure:
            # As it was recorded, and nothing new: what the settings say of an
            # agent whose id is there twice is nobody's yes.
            if item in recorded:
                out[item] = recorded[item]
            continue
        if not _alive(item, now, here):
            continue
        counts, wait = count(item, now.get(item), recorded.get(item))
        # What is held is left as it was confirmed, for an undo to go back to. A
        # link both widened and narrowed keeps what is in both.
        got = recorded.get(item) if wait and not item.startswith("link:") else counts
        if got is not None and not (item not in recorded and _plain(item, got)):
            out[item] = got
    return {k: v for k, v in out.items() if v is not None}


def unset(item: str, value):
    """What an item with nothing recorded is, in place of `value`: a field has
    its default; everything else is not there."""
    kind, rest = item.split(":", 1)
    return _FIELD[rest.split(":", 1)[1]][2] if kind == "field" else None


def _plain(item: str, value) -> bool:
    """Whether this is what it is with nobody having touched it: nothing to
    write down."""
    kind, rest = item.split(":", 1)
    if kind == "field":
        return type(value) is type(_FIELD[rest.split(":", 1)[1]][2]) and value == _FIELD[rest.split(":", 1)[1]][2]
    if kind == "level":
        return value == "ask" or (isinstance(value, list) and value[1] == "ask")
    if kind == "tool" and rest.startswith(f"{ALL}:") and rest[len(ALL) + 1:] in _BUILTIN:
        return value == ("on" if rest[len(ALL) + 1:] in _ON_BY_DEFAULT else "off")
    return False


# --- writing some of them back ------------------------------------------------------------

def counting(values: dict, recorded: dict) -> dict:
    """The settings as far as they count. Never raises: what cannot be worked
    out gives nobody anything."""
    try:
        waiting, unsure = held(values, recorded), _unsure(values)
        out = lay(values, {i: counts for i, (_, counts, _) in waiting.items()})
        new = unknown(values, recorded)
        if new:
            out = _narrowed(out, new)
        if unsure:
            out["voiceAgents"] = [_powerless(e, out.get("sharedTools"))
                                  if isinstance(e, dict) and _ident(e) in unsure else e
                                  for e in out["voiceAgents"]]
        return _closed_lists(out, values)
    except Exception:  # noqa: BLE001 -- closed
        return nothing(values)


def _closed_lists(out: dict, values: dict) -> dict:
    # A list that cannot be read has no items, so nothing in it could be held:
    # nobody else may make sense of it either.
    import crew_links
    if crew_links.parse_links(values.get("crewLinks", []), _MANY)[0] is None:
        out["crewLinks"] = UNREADABLE
    if crew_links.parse_quarantine(values.get("crewQuarantine", []))[0] is None:
        out["crewQuarantine"] = UNREADABLE
    return out


def _narrowed(out: dict, new: set) -> dict:
    """The settings with every agent in `new` at the narrowest: what a limit
    that is no longer there might have been."""
    out = dict(out)
    shared = out.get("sharedTools")
    keys = [*_BUILTIN, *(shared if isinstance(shared, dict) else ())]

    def off(tools) -> dict:
        return dict.fromkeys([*keys, *(tools if isinstance(tools, dict) else ())], "off")
    least = {f: _FIELD[f][1][0] for f in NARROWEST}
    if MAIN in new:
        out.update({_FIELD[f][0]: v for f, v in least.items()}, mainTools=off(out.get("mainTools")),
                   mainSkillsOff=UNREADABLE)
    if isinstance(out.get("voiceAgents"), list):
        out["voiceAgents"] = [
            {**e, **least, "tools": off(e.get("tools")), "skillsOff": UNREADABLE}
            if isinstance(e, dict) and _ident(e) in new else e for e in out["voiceAgents"]]
    return out


def _least(kind, default):
    return kind[0] if isinstance(kind, tuple) else default


def _powerless(entry: dict, shared=None) -> dict:
    """An entry that names no one agent for certain: off, so one that was
    switched off does not come back by being written oddly. Every tool there
    is stays off by name, as one it does not name follows what all have."""
    keys = [*_BUILTIN, *(k for t in (shared, entry.get("tools")) if isinstance(t, dict) for k in t)]
    return {**entry, "level": "ask", "tools": dict.fromkeys(keys, "off"), "skillsOff": UNREADABLE,
            **{f: _least(kind, default) for f, _, kind, default in FIELDS}}


def nothing(values: dict) -> dict:
    """These settings with every power taken out."""
    out = {**values, "permissions": {}, "crewLinks": UNREADABLE, "crewQuarantine": UNREADABLE,
           "mainTools": {}, "sharedTools": {}, "mainSkillsOff": UNREADABLE, "communalOff": []}
    out.update(dict.fromkeys(_BUILTIN.values(), False))
    out.update({main: _least(kind, default) for _, main, kind, default in FIELDS if main})
    raw = values.get("voiceAgents")
    if isinstance(raw, list):
        out["voiceAgents"] = [_powerless(e) for e in raw if isinstance(e, dict)]
    return out


def lay(values: dict, wanted: dict) -> dict:
    """A copy of the settings with each of `wanted` ({id: value, None for not
    there}) written in. Nothing else in them changes."""
    out, made = dict(values), set()

    def own(key, kind):
        if key not in made:
            got = values.get(key)
            out[key] = json.loads(json.dumps(got)) if isinstance(got, kind) else kind()
            made.add(key)
        return out[key]

    for item, value in wanted.items():
        kind, rest = item.split(":", 1)
        if kind == "agent":
            continue                    # nothing in the settings says so
        if kind == "link":
            frm, to = rest.split(">", 1)
            links = own("crewLinks", list)
            at = next((i for i, ln in enumerate(links)
                       if ln["from"] == frm and ln["to"] == to), None)
            if value is None:
                if at is not None:
                    del links[at]
            elif at is None:
                links.append({"from": frm, "to": to, **value})
            else:
                links[at] = {**links[at], **value}
        elif kind in ("quarantine", "communal"):
            ids = own("crewQuarantine" if kind == "quarantine" else "communalOff", list)
            ids[:] = [i for i in ids if i != rest] + ([] if value is None else [rest])
        elif kind == "level" and ":" in rest:
            _set(own("permissions", dict), rest.split(":", 1)[1], value)
        else:
            agent_id, _, key = rest.partition(":")
            if agent_id == ALL:                     # tools only
                if key in _BUILTIN:
                    out[_BUILTIN[key]] = key in _ON_BY_DEFAULT if value is None else value == "on"
                else:
                    _set(own("sharedTools", dict), key, value)
            elif agent_id == MAIN:
                if kind == "tool":
                    _set(own("mainTools", dict), key, value)
                elif kind == "skill":
                    _skill(out, "mainSkillsOff", key, value)
                else:
                    out[_FIELD[key][0]] = value
            else:
                for e in own("voiceAgents", list):
                    if isinstance(e, dict) and _ident(e) == agent_id:
                        _lay_entry(e, kind, key, value)
    return out


def _lay_entry(e: dict, kind: str, key: str, value) -> None:
    if kind == "level":
        e["level"] = "ask" if value is None else value[1]
    elif kind == "tool":
        e["tools"] = dict(e["tools"]) if isinstance(e.get("tools"), dict) else {}
        _set(e["tools"], key, value)
    elif kind == "skill":
        _skill(e, "skillsOff", key, value)
    elif value is None:
        e.pop(key, None)
    else:
        e[key] = value


def _set(where: dict, key: str, value) -> None:
    if value is None:
        where.pop(key, None)
    else:
        where[key] = value


def _skill(where: dict, key: str, name: str, value) -> None:
    raw = where.get(key)
    if raw is not None and not isinstance(raw, list):
        return                          # unreadable: every skill is off already
    where[key] = [n for n in raw or [] if n != name] + ([name] if value == "off" else [])
