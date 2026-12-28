"""The caller word: who a process running an application agent was started for.

`=person` is the person; an agent's id is that agent; `ASKER+ORIGIN`
(`notes-helper+=person`, `notes-helper+theo`) is an application agent asking
for someone (the app agents v2 contract, section 7). Neither `=` nor `+` is in
an agent's id, so no id can spell the person or a chain. This is the one place
the word is taken apart: the hook, the adapters, the cards and the audit log
all ask here. It says what a word names, never whether that may be.

Imported by the permission hook on every tool call: standard library only,
and as little of it as there is.
"""
from __future__ import annotations

import re

PERSON = "=person"
_ID = re.compile(r"[a-z0-9][a-z0-9-]{0,47}")


def parse(word) -> tuple[str, str] | None:
    """(asker, origin): ("=person", ""), ("theo", ""), ("notes-helper",
    "theo"); None for anything else."""
    if not isinstance(word, str):
        return None
    if word == PERSON:
        return PERSON, ""
    asker, plus, origin = word.partition("+")
    if not _ID.fullmatch(asker):
        return None
    if not plus:
        return asker, ""
    if origin != PERSON and not _ID.fullmatch(origin) or origin == asker:
        return None
    return asker, origin
