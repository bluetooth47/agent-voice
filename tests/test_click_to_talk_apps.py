"""Click to talk (ET), fix round 1: an application agent's Talk, on
test_app_running's world (scratch manifests and approvals, a fixed key, no
`claude`). A Talk reaches one only while its approval holds now (the same
reading the launch check makes, through the stamp-keyed cache) and while
the crew does not quarantine it; and the turn it starts launches under the
person's caller word, `=person`.
"""
from __future__ import annotations

import pytest

from test_app_running import approve as _approve, put as _put, write as _write
from test_app_running import d, poll as _poll, world  # noqa: F401
from test_click_to_talk import _pipe, _utterance



@pytest.fixture
def resident(d, world, monkeypatch):
    _put(world)
    agent = _approve(world)
    _poll(d)
    assert "web-agent" in d.crew
    d.enabled, d.locked, d.yielded = True, False, False
    d.app_agent = agent
    # test_app_running stands the settings in with its one Config; a Talk
    # reads them as on disk now, as the daemon does.
    import runtime
    d.fresh_config = lambda: runtime.Config()
    return d


def test_round1_2_a_revoked_application_agent_is_refused_and_the_floor_stays(resident, world):
    """Revoked on disk while its persona is resident: refused when asked,
    and a Talk queued before the revocation is not taken -- the floor never
    moves to it. Mutation: drop the approval check from talk_refusal."""
    d = resident
    assert d.request_talk("web-agent")[0] is True
    _write(world, appAgentApprovals=[])             # revoked; no poll yet
    assert "web-agent" in d.crew, "still resident"
    assert d.take_talk() is None
    ok, code, _ = d.request_talk("web-agent")
    assert (ok, code) == (False, "not-approved")
    assert d._floor_owner is None or d._floor_owner.id != "web-agent"


def test_round1_2_an_edited_application_agent_is_refused(resident, world):
    (world.root / "web-agent" / "instructions.md").write_text("edited\n")
    assert resident.request_talk("web-agent")[:2] == (False, "not-approved")


def test_round1_2_a_quarantined_application_agent_is_refused_a_voice_agent_is_not(resident,
                                                                                  monkeypatch):
    """The crew's quarantine list: an application agent on it is refused;
    a voice agent on it is treated as a spoken wake treats it (taken)."""
    import collab as collab_mod
    d = resident
    monkeypatch.setattr(d.collab, "_quarantine", lambda: {collab_mod.external("web-agent")})
    assert d.request_talk("web-agent")[:2] == (False, "quarantined")
    monkeypatch.setattr(d.collab, "_quarantine", lambda: None)
    assert d.request_talk("web-agent")[:2] == (False, "quarantined"), "unreadable closes"
    from crew import Persona
    d.crew["hazel"] = Persona("hazel", {"name": "hazel", "id": "hazel", "label": "Hazel"})
    monkeypatch.setattr(d.collab, "_quarantine", lambda: {collab_mod.external("hazel")})
    assert d.request_talk("hazel")[0] is True


def test_round1_a_talk_turn_launches_under_the_persons_caller_word(resident, monkeypatch):
    """Codex: the application-turn test never saw the caller word. Through
    the frame loop, the turn a Talk starts goes to the warm persona, whose
    launch carries `=person` into its permission hook's argv."""
    import frame_loop
    import runtime
    from test_app_called import hook_words
    d = resident
    sent = []
    monkeypatch.setattr(d, "dispatch",
                        lambda p, text, last, clock=None, typed=False, command=None:
                        sent.append((p, text, typed)) or True)
    items = [frame_loop.QUIET, lambda: d.request_talk("web-agent"), frame_loop.QUIET]
    items += _utterance() + [frame_loop.stop()]
    frame_loop.drive(d, monkeypatch, items, pipe=_pipe("find the rubric"))
    assert [(p.id, text, typed) for p, text, typed in sent] == [("web-agent", "find the rubric", False)]
    agent = sent[0][0].agent
    assert agent.caller == runtime.PERSON_CALLER == "=person"
    assert hook_words(agent)[-3:] == ["web-agent", "=person", d.app_agent.fingerprint]
