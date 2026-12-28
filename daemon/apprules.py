"""The rules of an application agent's settings, judged (the app agents v2
contract, section 4).

**A stub: it refuses everything.** The `rules` box builds it. Until then no
adapter's RULE_SUPPORT holds a rule, so no agent with one starts; this is the
second no, for a call that got here anyway.
"""
from __future__ import annotations

KINDS = ("read", "list", "search", "write", "note", "watch")
NOT_BUILT = "Agent Voice cannot hold an agent to that rule yet"


def judge(rule_sets, kind, paths, ctx) -> str:
    """Why this call is refused, "" to let it go on to the other checks. Only
    ever narrows.

    `rule_sets`: a list of {rule: value}; every one of them must allow it (the
    agent's own, and those of whoever asks through it). `kind`: one of KINDS.
    `paths`: what the call names. `ctx`: `.spec`, `.cwd`, `.tool`,
    `.tool_input`, and `.opened(path) -> bool`, which counts a file against the
    turn's limit and is True while within every one of them."""
    return NOT_BUILT
