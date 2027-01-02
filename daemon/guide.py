"""The Guide (walkthrough plan W5): the tour, talked through.

A temporary agent called Guide, started from a click on its consent card.
It runs on the main agent's program and holds the open microphone for as
long as it runs. It walks the tour's own stops (ui/TourSteps.js, so the two
cannot drift apart), answers questions on the way (looked up with
`guide_search`), and points with the tools in tour_mcp.py. This module is the part with no daemon in it:

- `route()`: the stops in tour order, each with what to light and what the
  tour's card says there;
- `instructions()`: daemon/templates/guide.md with the route filled in;
- `refusal()`: why the Guide cannot be offered on a program, or "";
- `Session`: what one run covered, for the summary card.

What holds the Guide to reading and pointing lives elsewhere and is not
repeated here: the hook refuses everything but reads, its two skills and the
own server's tools for the id "guide" (permission_hook.guide_refusal), no
configured agent may have that id (runtime.RESERVED_IDS), and the daemon
hands it no other server, no CLI and no skill of anyone's own
(guide.equip, called from wake_listen.Daemon.apply_extras).
"""
from __future__ import annotations

import re
import time
from pathlib import Path

import guide_points

GUIDE_ID = guide_points.GUIDE_ID
LABEL = "Guide"
#: Three minutes with nothing said ends it (the plan's ending rules).
IDLE_S = 180.0
#: The programs the Guide is offered on. Each has a real recorded guide turn
#: in tests/fixtures/guide/ (the standing rule: a backend earns its place
#: with one real turn), and a test fails if one is listed without it.
PROGRAMS = ("claude", "codex")
#: What the first turn is asked. A constant, so it is no leak in a saved chat.
KICKOFF = ("The person clicked Start the guide. Say hello in one short sentence, then begin "
           "the tour at its first stop.")

TEMPLATE = Path(__file__).resolve().parent / "templates" / "guide.md"

_TAGS = re.compile(r"[{}]")


def _fill(text: str, name: str, phrase: str) -> str:
    return (str(text).replace("{name}", name).replace("{phrase}", phrase)
            .replace("{agent}", name))


def _sentence(text: str) -> str:
    text = str(text).strip()
    return text[:1].upper() + text[1:] + ("" if text[-1:] in ".?!" else ".") if text else ""


def route(name: str = "your agent", phrase: str = "the wake phrase") -> list[dict]:
    """The tour's stops in order: {id, target, title, says}. `target` is the
    id show() takes for it ("stop:<id>"), or "" for a stop with nothing on
    screen to light (the welcome and the finish). `says` is what the tour's
    card says there, as plain text for the Guide to say in its own words."""
    out = []
    cat = guide_points.catalogue()
    for st in guide_points.steps():
        target = "stop:" + st["id"]
        # A card's words, with what only makes sense on a card (a key to
        # press, a box "below") replaced by the stop's `spoken` overrides.
        said = {**st, **(st.get("spoken") or {})}
        bits = [said.get("body", "")]
        # The legend, the comparison and the rows are drawn as boxes on the
        # card; spoken, each is its own sentence or they run together.
        for key in ("legend", "compare", "rows"):
            for row in said.get(key) or []:
                if isinstance(row, list) and len(row) == 2:
                    bits.append(_sentence(f"{row[0]}: {row[1]}" if key != "legend" else row[1]))
        bits += [said.get("action", ""), said.get("more", "")]
        says = " ".join(_fill(b, name, phrase) for b in bits if b)
        out.append({"id": st["id"], "target": target if target in cat else "",
                    "title": _fill(st.get("title", st["id"]), name, phrase),
                    "says": _TAGS.sub("", " ".join(says.split()))})
    return out


def route_text(stops: list[dict]) -> str:
    """The route as the instructions carry it: one numbered line per stop."""
    lines = []
    for n, st in enumerate(stops, 1):
        where = f"show {st['target']}" if st["target"] else "nothing to light"
        lines.append(f"{n}. {st['id']} ({where}): {st['title']}. {st['says']}")
    return "\n".join(lines)


def instructions(name: str, phrase: str, program_label: str) -> str:
    """The Guide's instructions: the template with the route filled in."""
    text = TEMPLATE.read_text(encoding="utf-8")
    stops = route(name, phrase)
    return (text.replace("{route}", route_text(stops))
            .replace("{agent_name}", name).replace("{phrase}", phrase)
            .replace("{program}", program_label).replace("{stops}", str(len(stops))))


def refusal(program: str, installed: bool, endpoint: bool = False) -> str:
    """Why the Guide cannot be offered for this main program, or "". Said on
    the Done and About pages, where the tour stays offered either way."""
    if endpoint:
        return "The guide needs Claude Code or Codex; an endpoint cannot point at the screen."
    if program not in PROGRAMS:
        return "The guide needs Claude Code or Codex as the main agent's program."
    if not installed:
        return f"The guide runs on {program}, which is not installed."
    return ""


#: Claude Code's own tools the Guide has: reading, and loading its skills.
#: Everything else of Claude's is absent from its process, and the hook
#: refuses what is left over (permission_hook.guide_refusal). Not Glob or Grep,
#: which no agent has (permission_hook.SEARCH_REFUSED): it looks things up with
#: guide_search, on its own server (tour_mcp.py).
CLAUDE_TOOLS = ("Read", "Skill")


def equip(agent, program: str) -> None:
    """Hand the Guide's adapter what it has, and nothing else: the point-at
    server; no desktop, browser or crew tools, no server or CLI found on the
    machine, no skill of anyone's own; Agent Voice's and Omarchy's skills;
    Claude's tools cut to reading, Codex in its read-only sandbox; and every
    skill its CLI would find by itself switched off. Called when the Guide
    is built and again before each of its turns, so no setting of anybody
    else's ever reaches it."""
    import agentfs
    import agentvoice_skill
    import omarchy_skill
    import skillscan
    agent.guide_tools = True
    for attr, off in (("crew_tools", False), ("desktop_tools", False), ("browser_tools", False),
                      ("detected_servers", {}), ("clis_denied", ()), ("mcp_on", {}),
                      ("clis_on", ()), ("clis_off", ()), ("collab_listed", False),
                      ("chats_listed", False)):
        if hasattr(agent, attr):
            setattr(agent, attr, off)
    if hasattr(agent, "builtin_tools"):
        agent.builtin_tools = CLAUDE_TOOLS
    if hasattr(agent, "read_only"):
        agent.read_only = True
    if hasattr(agent, "skill_dir"):
        agent.skill_dir = agentfs.plugin_dir(GUIDE_ID, omarchy_skill.plugin_dir(), frozenset(),
                                             agentvoice_skill.plugin_dir(), communal_on=False)
    if getattr(agent, "takes_skill_text", False):
        agent.skill_text = "\n\n".join(t for t in (omarchy_skill.instructions(),
                                                    agentvoice_skill.instructions()) if t)
    if hasattr(agent, "skills_off"):
        try:
            names = set(skillscan.native_names(program)) | {"omarchy", *agentvoice_skill.NAMES}
            agent.skills_off = tuple(sorted(n for n in names if skillscan.SKILL_REF.fullmatch(n)))
            agent.skills_unknown = ""
        except Exception as e:          # noqa: BLE001 -- no turn rather than a guess
            agent.skills_off = ()
            agent.skills_unknown = ("The skills its program finds by itself could not be listed "
                                    f"({type(e).__name__}), so the guide was not started.")


def build_adapter(program: str, cwd: str, name: str, phrase: str, label: str):
    """The Guide's adapter, as the daemon and bench/record_guide_turn.py both
    build it: Ask (the hook on every tool, which refuses rather than asks
    for this id), its own folder, its instructions, equipped. None when the
    program cannot be loaded."""
    from adapters import load
    agent = load(program, level="ask", ask_permission=True, cwd=cwd,
                 instructions=instructions(name, phrase, label), named=GUIDE_ID)
    if agent is None:
        return None
    equip(agent, program)
    return agent


class Session:
    """One run of the Guide: when it began, what it covered, how it ended.
    Published in guide.json (guide_points.Pointer) for the summary card."""

    def __init__(self, program: str, label: str, before: str | None,
                 clock=time.time) -> None:
        self.program = program
        #: What the card's header says: the program's own name.
        self.label = label
        #: The open microphone's owner before the Guide took it ("main", an
        #: agent's id) or None: put back as it was when the Guide ends.
        self.before = before
        self.clock = clock
        self.started = clock()
        self.covered: list[str] = []
        self.ended = ""
        self.ended_at = 0.0
        self.restored = ""
        self.chat_saved = False

    def cover(self, stop) -> tuple[bool, str]:
        ids = [st["id"] for st in route()]
        if not isinstance(stop, str) or stop not in ids:
            return False, "That is not one of the tour's stops."
        if stop not in self.covered:
            self.covered.append(stop)
        left = [i for i in ids if i not in self.covered]
        return True, (f"Covered {len(self.covered)} of {len(ids)}."
                      + (f" Not yet: {', '.join(left)}." if left else " That is every stop."))

    def end(self, why: str, restored: str = "", chat_saved: bool = False) -> None:
        if not self.ended:
            self.ended, self.ended_at = why, self.clock()
            self.restored, self.chat_saved = restored, chat_saved

    def to_json(self) -> dict:
        ids = [st["id"] for st in route()]
        return {"active": not self.ended, "program": self.label,
                "started": round(self.started),
                "covered": [i for i in ids if i in self.covered],
                "ended": self.ended, "minutes": max(1, round(
                    ((self.ended_at or self.clock()) - self.started) / 60)),
                "restored": self.restored, "chat_saved": self.chat_saved}
