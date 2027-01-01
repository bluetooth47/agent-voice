"""What an application agent did, a line a turn, for its settings page (the app
agents v2 contract, section 6): `DATA/app-agents/<id>/activity.json`, the
newest 40. Written by the daemon. Never evidence for a decision, so it is not
sealed; read as text from outside and shown plain."""
from __future__ import annotations

import re
import time

import appsettings

KEEP = 40
HOWS = ("done", "stopped", "failed", "refused")
_SENTENCE = re.compile(r"(.+?[.!?])(?:\s|$)")


def title_of(reply: str, saving: bool) -> str:
    """The first sentence of a reply, cut to 80, while chats are saved."""
    if not saving:
        return "Answered"
    text = " ".join(str(reply or "").split())
    m = _SENTENCE.match(text)
    return appsettings.plain_label(m.group(1) if m else text) or "Answered"


def _clean(e) -> dict | None:
    if not isinstance(e, dict) or type(e.get("at")) is not int or e.get("how") not in HOWS \
            or not isinstance(e.get("title"), str) or not isinstance(e.get("facts"), list) \
            or not isinstance(e.get("for"), str) or not appsettings._BY.fullmatch(e["for"]):
        return None
    return {"at": e["at"], "title": appsettings.plain_label(e["title"]),
            "facts": [appsettings.plain_label(f) for f in e["facts"][:8] if isinstance(f, str)],
            "for": e["for"], "how": e["how"]}


def record(agent_id, title, facts, who, how, *, watching=False) -> bool:
    """Add one entry. Never raises: a log costs no turn."""
    try:
        new = _clean({"at": int(time.time()), "title": title, "facts": list(facts or ()),
                      "for": who, "how": how})
        if new is None:
            return False
        with appsettings._locked():
            if watching and appsettings._read_saved(agent_id, "watches.json") is None:
                return False
            kept = [new, *read(agent_id)][:KEEP]
            appsettings._write_saved(agent_id, "activity.json", {"version": 1, "items": kept})
        return True
    except Exception:  # noqa: BLE001
        return False


def read(agent_id) -> list[dict]:
    """Newest first; [] for none, or a file that is not ours."""
    try:
        import json
        raw = appsettings._read_saved(agent_id, "activity.json")
        got = json.loads(raw)["items"] if raw else []
        return [e for e in map(_clean, got[:KEEP]) if e is not None]
    except Exception:  # noqa: BLE001
        return []


def add_fact(agent_id, fact: str) -> None:
    """Add a service's result to the turn just recorded on this thread."""
    try:
        with appsettings._locked():
            kept = read(agent_id)
            if kept:
                kept[0]["facts"] = kept[0]["facts"][:7] + [appsettings.plain_label(fact)]
                appsettings._write_saved(agent_id, "activity.json", {"version": 1, "items": kept})
    except Exception:  # noqa: BLE001 -- a log costs no turn
        pass


def forget(agent_id) -> None:
    try:
        import os
        fd = appsettings._folder(agent_id)
        try:
            os.unlink("activity.json", dir_fd=fd)
        finally:
            os.close(fd)
    except Exception:  # noqa: BLE001 -- nothing there
        pass
