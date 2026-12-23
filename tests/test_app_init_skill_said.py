"""The sentence a caller is told for `init-skill` is true of each refusal
that carries it (FXB 3).

One code covers four refusals at a turn's init (adapters/claude_code.py,
_init_refusal): its skills could not be given as named, a skill nobody
approved loaded, a skill its manifest names did not load, and one skill
listed twice. The caller used to be told "Claude Code loaded a skill nobody
approved" for all four, which is false for three. Each is driven here
through the real init check, and its code's sentence must claim nothing
that case contradicts.
"""
from __future__ import annotations

import pytest

import collab
# The init check's world (an approved application agent on Claude Code) and
# its helpers, as test_app_launch builds them.
from test_app_launch import _app, _init, world  # noqa: F401 -- world is a fixture

CASES = {
    # Its skills cannot be given as named: a name whose source was not read.
    "undeliverable": (("cite",), {}, ["agentvoice:cite"]),
    "unapproved": (("cite",), {"cite": "own"}, ["agentvoice:cite", "agentvoice:other"]),
    "listed twice": (("cite",), {"cite": "own"}, ["agentvoice:cite", "agentvoice:cite"]),
    "named, not loaded": (("cite",), {"cite": "own"}, []),
}


@pytest.mark.parametrize("case", sorted(CASES))
def test_each_init_skill_refusal_is_told_a_sentence_true_of_it(world, case):
    skills, sources, loaded = CASES[case]
    a = _app(world)
    a.app_skills, a.app_skill_sources = skills, sources
    why = a._init_refusal(_init(skills=loaded))
    assert why and why.code == "init-skill", (case, why)
    said = collab.refusal_sentence(collab.refusal_of(why))
    assert said == collab.refusal_sentence("init-skill")
    # Not "loaded a skill nobody approved": in three of the four nothing
    # unapproved was loaded.
    assert "nobody approved" not in said, case
    assert collab.REFUSAL_SAID["init-skill"] in said
    assert collab.REFUSAL_SAID["init-skill"] == (
        "the skills Claude Code loaded for it could not be shown to be exactly the "
        "approved ones")
