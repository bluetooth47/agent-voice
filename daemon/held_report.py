"""What the pages are told of held changes (the app agents v2 contract,
section 8): each application agent's `hold`, and the one list of everything
that waits, `top`. Reads only.

The words are Agent Voice's own, made from the saved values: a name, a path or
an address is cut to one plain line and always beside the agent's id, so an
entry made to look like a familiar one shows what it is.
"""
from __future__ import annotations

import held_settings
import hold

ON, OFF = "on", "off"
_LEVEL = {"ask": "Ask first", "edits": "Edits", "trusted": "Trusted"}
_TOOL = {"desktop": "Desktop tools", "browser": "Claude in Chrome", "omarchySkill": "Omarchy skill",
         "agentvoiceSkill": "Agent Voice skills"}
_ABILITY = {"ask": "ask", "delegate": "give work", "message": "message", "pass": "pass you on"}
_FIELD = {
    "projectDir": "Project folder", "endpointUrl": "Web address it sends to",
    "endpointIsAgent": "Its endpoint may use tools", "extraArgs": "Extra launch flags",
    "chatSearch": "Chats it may search", "notesWrite": "Writing notes",
    "collaboration": "Giving work to others", "acceptsWork": "Taking work from others",
    "enabled": "Switched"}
_FIELD_VALUE = {
    "chatSearch": {"off": "none", "own": "its own", "all": "every saved chat"},
    "notesWrite": {"deny": OFF, "allow": ON},
    "collaboration": {"off": OFF, "ask": "asks you first", "announce": "says so first",
                      "allow": "without asking"}}
#: What can do most harm comes first.
_ORDER = ("app", "level", "projectDir", "endpointUrl", "extraArgs", "endpointIsAgent", "tool",
          "quarantine", "link", "collaboration", "chatSearch", "notesWrite", "acceptsWork", "enabled",
          "skill", "communal", "agent", "never")
#: Beside why there is no record, while the shared list can't be told without it.
REFUSED_TILL_THEN = ("Until you confirm this list, agents on Claude Code can't open files or run commands either: "
                     "what you listed under Never touch can't be told.")
#: Long enough for whatever is one line of somebody's own; past it the count
#: of what is missing is said first, so a tail cannot be hidden behind filler.
TEXT_MAX = 2000


def plain(value, most: int = TEXT_MAX) -> str:
    """One line with nothing hidden in it. What is cut off is said."""
    import appagents
    text = " ".join("".join(
        c if c.isprintable() and not appagents.ignorable(c) else "\ufffd" for c in str(value)).split())
    return text if len(text) <= most else \
        f"[{len(text)} characters, the first {most} shown] {text[:most]}…"


# --- one application agent --------------------------------------------------------------

def _app_row(row: dict, page) -> dict:
    import appagents
    import appsettings
    what, was, now, label = row["what"], row["was"], row["now"], ""
    if what in ("level", "approval"):
        was, now = (None if v is None else _LEVEL.get(v, "") for v in (was, now))
    elif what == "program":
        was, now = (appagents.PROGRAM_SAID.get(v, plain(v)) if isinstance(v, str) and v
                    else "what it suggests" for v in (was, now))
    elif what == "ask-anyway":
        was, now = OFF, ON
    elif what == "rule":
        part = hold._named(page).get(row["power"])
        label = appsettings.plain_label(part["label"]) if part else row["power"]
        was, now = (None if v is None else _value(part, v) for v in (was, now))
    return {"what": what, "label": label, "was": was, "now": now}


def _value(part, value) -> str:
    import appsettings
    try:
        return plain(appsettings.words(part, value)) if part else plain(value)
    except Exception:  # noqa: BLE001 -- a value of another shape is shown as it is
        return plain(value)


def _loose(agent, may) -> list[dict]:
    """Its rules that let it do more than its settings file does by itself."""
    if not may:
        return []
    import appsettings
    least, named = hold._defaults(agent.page), hold._named(agent.page)
    return [{"key": named[p]["key"], "label": appsettings.plain_label(named[p]["label"]),
             "was": _value(named[p], least[p]), "value": _value(named[p], v)}
            for p, v in may.items() if hold._looser(p, least[p], v)]


def row(agent, entry, choices, judged, page: bool) -> dict:
    """One agent's `hold`. `entry` is its saved approval, `judged` None when
    there is none to hold."""
    out = {"state": "none", "digest": "", "level": "", "rules": [], "changes": []}
    if judged is None:
        return out
    out["state"] = "held" if not judged.ok else "part" if judged.changes else "ok"
    if not page:
        return out
    level = entry.get("level")
    rules = [{k: r[k] for k in ("key", "label", "value")}
             for r in _loose(agent, hold.powers(agent.page, choices))]
    out.update(digest=judged.digest, level=level if level in hold.LEVELS else "ask", rules=rules,
               changes=[_app_row(r, agent.page) for r in judged.changes])
    return out


# --- the one list -------------------------------------------------------------------------

def _with_id(name: str, agent_id: str) -> str:
    """A name, and the id where that is more than the name again: anybody can
    be called Sora."""
    return name if "-".join(name.lower().split()) == agent_id else f"{name} ({agent_id})"


def _names(cfg) -> dict:
    out = {held_settings.MAIN: "", held_settings.ALL: "Every agent"}
    try:
        out[held_settings.MAIN] = plain(cfg.main_label(), 60)
        out.update({a["id"]: plain(a["label"], 60) for a in cfg.all_agents()})
    except Exception:  # noqa: BLE001 -- the ids are there all the same
        pass
    return out


def _item(item: str, saved, was, names: dict) -> dict:
    """The words for one held item: kind, label, was, now."""
    kind, rest = item.split(":", 1)
    if kind == "level":
        import appagents
        program = rest.split(":", 1)[1] if ":" in rest else saved[0]
        level = saved if ":" in rest else saved[1]
        old = was if ":" in rest or was is None else was[1]
        said = appagents.PROGRAM_SAID.get(program, plain(program, 40))
        moved = isinstance(was, list) and was[0] != program
        old_on = appagents.PROGRAM_SAID.get(was[0], plain(was[0], 40)) if moved else said
        return _words("level", "Permission level", f"{_LEVEL[old or 'ask']} on {old_on}",
                      f"{_LEVEL[level]} on {said}")
    if kind == "link":
        to = rest.split(">", 1)[1]
        return {**_words("link", f"Link to {_with_id(names.get(to) or to, to)}", _link(was),
                         _link(saved)),
                "to": to, "toName": _with_id(names.get(to) or to, to)}
    if kind == "quarantine":
        return _words("quarantine", "Quarantine", "held apart", "let out")
    if kind == "communal":
        return _words("communal", "Rules and skills for every agent", ON, OFF)
    key = rest.split(":", 1)[1]
    if kind == "skill":
        return _words("skill", f"Skill {plain(key, 80)}", OFF, ON)
    if kind == "tool":
        label = _tool(key)
        other = isinstance(was, str) and was != saved and was.startswith("on") \
            and isinstance(saved, str)
        return _words("tool", label, "on, as it was then" if other else OFF,
                      "on, changed since" if other else ON if saved else "as for every agent")
    values = _FIELD_VALUE.get(key, {})

    def say(v, missing):
        v = missing if v is None else v
        if isinstance(v, bool):
            return ON if v else OFF
        if isinstance(v, list):
            return plain(" ".join(map(str, v))) or "none"
        return values.get(v) or plain(v) or "none" if isinstance(v, str) else plain(v)
    default = held_settings._FIELD[key][2]
    return _words(key, _FIELD[key], say(was, default), say(saved, default))


def _limits(got: dict) -> str:
    """An agent's limits in a line: what is not said here, it has none of."""
    say = _FIELD_VALUE
    out = [f"notes {say['notesWrite'].get(got['notesWrite'], OFF)}",
           {"own": "searches its own chats", "all": "searches every saved chat"
            }.get(got["chatSearch"], "searches no chats"),
           {"off": "gives no work", "ask": "asks you before giving work",
            "announce": "says so before giving work",
            "allow": "gives work without asking"}.get(got["collaboration"], "gives no work"),
           "takes work" if got["acceptsWork"] else "takes no work"]
    if got["off"]:
        out.append("off for it: " + ", ".join(_tool(k) for k in got["off"]))
    if got["apart"]:
        out.append("in quarantine")
    if not got["enabled"]:
        out.append("switched off")
    return plain("; ".join(out))


def _tool(key: str) -> str:
    return _TOOL.get(key) or (f"Server {plain(key[4:], 80)}" if key.startswith("mcp:")
                              else f"Program {plain(key[4:], 80)}" if key.startswith("cli:")
                              else f"Skill {plain(key, 80)}")


def _unconfirmed_app(agent, entry: dict, may) -> list[tuple]:
    """(label, was, now) of what an approval nobody confirmed would allow, read
    from the agent's own files as they are now."""
    import appagents
    m = (agent.manifest if agent is not None else None) or {}
    program = entry.get("program") or ((m.get("model") or {}).get("program")
                                       if isinstance(m.get("model"), dict) else "")
    out = [("Runs on", "none", appagents.PROGRAM_SAID.get(program, plain(program, 40))
            if isinstance(program, str) and program else "nothing it names"),
           ("May use", "none", plain(", ".join(map(str, m.get("tools") or [])) or "no tools"))]
    where = [str(p) for c in m.get("changes") or [] if isinstance(c, dict)
             for p in (c.get("paths") or [c.get("tool") or "something it doesn't name"])]
    if where:
        out.append(("May change", "none", plain(", ".join(where))))
    pins = entry.get("detected")
    if isinstance(pins, dict) and pins:
        out.append(("Tools found here", "none", plain(", ".join(_tool(str(k)) for k in pins))))
    return out + [(f"Rule: {r['label']}", r["was"], r["value"]) for r in _loose(agent, may)]


def _link(link) -> str:
    if not isinstance(link, dict):
        return "none"
    can = ", ".join(_ABILITY.get(a, a) for a in link["allow"]) or "nothing"
    return can + (", asking you first" if link["askFirst"] else "")


def _words(kind: str, label: str, was: str, now: str) -> dict:
    # `to`, `toName`: whom a link reaches, so a page can gather links into one line.
    return {"kind": kind, "label": label, "was": was, "now": now, "to": "", "toName": ""}


def changes(cfg, now=None) -> list[dict]:
    """Everything held, grouped by agent (whoever has the riskiest first), the
    riskiest first in each."""
    now = now or hold._Now(cfg)
    names, out = _names(cfg), []
    for item, (digest, slot, _, more) in hold._held_now(now, hold._recorded()).items():
        if slot[0] == "agents":
            agent = now.view.listing.get(slot[1])
            who = slot[1]
            name = plain((agent.manifest or {}).get("name") or who, 60) if agent else who
            told = list(more.changes)
            if not more.fits:
                # Nothing read out of the files there are now is what a yes to
                # this entry would record: it is named, and can only be put back
                # or approved again on its card.
                out.append({"id": item, "digest": digest, "who": who, "name": name, "app": True,
                            "stops": True, "confirm": False,
                            **_words("files", "Approval", "", hold.OTHER_FILES)})
                continue
            if any(r["what"] == "approval" and r["was"] is None and r["now"] for r in told):
                for label, was, will in _unconfirmed_app(agent, now.entry(who), now.powers(who)):
                    out.append({"id": item, "digest": digest, "who": who, "name": name, "app": True,
                                "stops": True, "confirm": True, **_words("app", label, was, will)})
            for r in told:
                said = _app_row(r, agent.page if agent else None)
                label = {"approval": "Approval", "level": "Permission level", "files": "Its files",
                         "program": "What it runs on", "tools": "Its tools",
                         "ask-anyway": "Your agents may ask it"}.get(r["what"]) \
                    or f"Rule: {said['label']}"
                out.append({"id": item, "digest": digest, "who": who, "name": name, "app": True,
                            "stops": not more.ok, "kind": "app", "label": label,
                            # Its own switch, with the warning, is the one yes to it.
                            "confirm": r["what"] != "ask-anyway",
                            "was": said["was"] or "none", "now": said["now"] or "changed",
                            "to": "", "toName": ""})
        elif slot[0] == "never":
            for path in more:
                out.append({"id": item, "digest": digest, "who": held_settings.ALL,
                            "name": names[held_settings.ALL], "app": False, "stops": False,
                            "confirm": True,
                            **_words("never", "Never touch", plain(path), "taken off the list")})
        elif item.startswith("agent:"):
            who = item[6:]
            out.append({"id": item, "digest": digest, "who": who, "name": names.get(who) or who,
                        "app": False, "stops": False, "confirm": True,
                        **_words("agent", "Its limits", "", _limits(hold.limits(now.values, who)))})
        else:
            who = held_settings.who(item)
            grants = now.values
            saved = held_settings.items(grants).get(item)
            out.append({"id": item, "digest": digest, "who": who, "name": names.get(who) or who,
                        "app": False, "stops": False, "confirm": True, **_item(item, saved, more[1], names)})
    rank = {k: i for i, k in enumerate(_ORDER)}
    first: dict = {}
    for r in out:
        at = 0 if "Trusted" in r["now"] else 1 + rank.get(r["kind"], len(rank))
        first[r["who"]] = min(first.get(r["who"], 99), at)
    return sorted(out, key=lambda r: (first[r["who"]], r["who"], rank.get(r["kind"], 99),
                                      r["label"]))


def top(cfg, page: bool) -> dict:
    """The report's own `hold`: `state` new (a new install), first (no record,
    on a machine used before), lost (there was one, or it is not to be used) or
    ok; `changes`, the one list."""
    state, why = "ok", ""
    try:
        record = hold.load()
        if held_settings.bare(cfg.saved_values(), record["grants"] if record else {}) \
                and not hold.used_before():
            state = "new"
        elif record is None and hold.confirmed_before():
            state, why = "lost", "You confirmed this before, and something removed the record of it."
        elif record is None:
            state, why = "first", ("There is no record of what you confirmed. That is expected the first "
                                   "time after this update; otherwise something removed it.")
    except hold.Unreadable as e:
        state, why = "lost", f"Agent Voice's record of what you confirmed can't be used: {e}."
    if not page:
        return {"state": state, "why": "", "limit": "", "changes": []}
    if hold.shared([])[0] is None:
        why = f"{why} {REFUSED_TILL_THEN}".strip()
    try:
        got = changes(cfg)
    except Exception as e:  # noqa: BLE001 -- said, never an empty list that reads as "nothing"
        return {"state": "lost", "why": f"What is waiting can't be listed ({type(e).__name__}).",
                "limit": hold.LIMIT, "changes": []}
    return {"state": state, "why": why, "limit": hold.LIMIT, "changes": got}
