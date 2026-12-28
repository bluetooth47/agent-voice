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
is recorded, and `lay` writes values for some of them back into settings. A
list in here that cannot be read is made unreadable for everybody: whoever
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
)
_FIELD = {f: (main, kind, default) for f, main, kind, default in FIELDS}
_BUILTIN = {"desktop": "desktopTools", "browser": "browserTools",
            "omarchySkill": "omarchySkill", "agentvoiceSkill": "agentvoiceSkill"}
#: On when nobody ever touched them.
_ON_BY_DEFAULT = ("omarchySkill", "agentvoiceSkill")

#: Every setting whose change can wait: the page announces a write to one.
GUARDED = frozenset({"voiceAgents", "permissions", "crewLinks", "crewQuarantine", "mainTools",
                     "sharedTools", "mainSkillsOff", "communalOff", "appAgentApprovals",
                     "neverTouch", *_BUILTIN.values(), *(main for _, main, _, _ in FIELDS)})
#: The fields of a voice agent's entry an item is made of.
GUARDED_FIELDS = frozenset({"level", "agent", "tools", "skillsOff", *_FIELD})
KINDS = ("level", "link", "quarantine", "tool", "skill", "field", "communal")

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


def _twice(values: dict) -> set[str]:
    """Ids more than one entry claims. Which of them is used depends on more
    than the id, so none of them has any power (only a hand edit makes one)."""
    ids = [i for i, _ in _entries(values)]
    return {i for i in ids if ids.count(i) > 1}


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
    out: dict = {}
    twice = _twice(values)
    for agent_id, e in _entries(values):
        if agent_id in twice:
            continue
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


def lowered(values: dict, recorded: dict) -> dict:
    """The record after these settings: down with whatever is tighter there,
    and as it was for what is held."""
    now, here, out = items(values), there(values), {}
    twice = _twice(values)
    for item in set(now) | set(recorded):
        if item.split(":", 1)[0] not in KINDS or who(item) in twice:
            out[item] = recorded.get(item, now.get(item))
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


def _plain(item: str, value) -> bool:
    """Whether this is what it is with nobody having touched it: nothing to
    write down."""
    kind, rest = item.split(":", 1)
    if kind == "field":
        return value == _FIELD[rest.split(":", 1)[1]][2]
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
        waiting, twice = held(values, recorded), _twice(values)
        out = lay(values, {i: counts for i, (_, counts, _) in waiting.items()})
        if twice:
            out["voiceAgents"] = [_powerless(e) if isinstance(e, dict) and _ident(e) in twice else e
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


def _least(kind, default):
    return kind[0] if isinstance(kind, tuple) else default


def _powerless(entry: dict) -> dict:
    off = {k: "off" for k in _BUILTIN}
    return {**entry, "level": "ask", "tools": off,
            **{f: _least(kind, default) for f, _, kind, default in FIELDS}}


def nothing(values: dict) -> dict:
    """These settings with every power taken out."""
    out = {**values, "permissions": {}, "crewLinks": UNREADABLE, "crewQuarantine": UNREADABLE,
           "mainTools": {}, "sharedTools": {}, "communalOff": []}
    out.update(dict.fromkeys(_BUILTIN.values(), False))
    out.update({main: _least(kind, default) for _, main, kind, default in FIELDS})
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
