"""`ask_app`: one application agent asking another for help, along its approved
manifest's `asks` (the app agents v2 contract, section 7).

This is only the tool. Who is asking, for whom and in which turn is the
daemon's own record, and whether it may is crew_links.asks_refusal, asked again
at every point (collab.Runtime.ask_app).
"""
from __future__ import annotations

import appsettings
import apptools

SCHEMA = {
    "description": (
        "Ask another application agent one question and wait for its answer, up to two minutes. "
        "Only the agents your instructions say you may ask. It gets the question and the context "
        "you give and nothing else, works at the lowest permission of everyone involved, and "
        "can't ask anyone itself. If no answer comes back now, none will come later."),
    "inputSchema": {
        "type": "object", "additionalProperties": False, "required": ["to", "question"],
        "properties": {
            "to": {"type": "string", "pattern": "^[a-z0-9][a-z0-9-]{0,47}$",
                   "description": "the id of the agent to ask"},
            "question": {"type": "string", "minLength": 1, "maxLength": 2000},
            "context": {"type": "string", "maxLength": 4000,
                        "description": "what it needs to know to answer"}}}}


def due(spec: dict, word: str) -> bool:
    """Its manifest names somebody, and the person has not switched it off."""
    page = spec["page"]
    part = None if page is None else appsettings.does_part(page, "asks.allow")
    return bool(spec["asks"]) and (
        part is None or spec["settings"]["values"].get(part["key"]) is True)


def handle(call, args: dict) -> tuple[bool, str]:
    import collab
    daemon = collab.serving()
    if daemon is None:
        return False, "Not asked: Agent Voice is not running."
    return daemon.ask_app(call, args)


apptools.register("ask_app", due, SCHEMA, handle)
