"""Small things the final review found in the daemon's handling of
application agents (FXB 5). On test_app_running's world (scratch manifests,
no `claude`)."""
from __future__ import annotations

import types

import collab
import wake_listen
from test_app_called import APP, app  # noqa: F401
from test_app_running import d, world  # noqa: F401


def test_one_reading_of_is_app_and_it_never_raises():
    """wake_listen's own read `(spec or {}).get(...)` and raised on a truthy
    spec that is not a dict. Mutation: put that definition back in
    wake_listen and the second assertion raises."""
    assert wake_listen.is_app is collab.is_app
    for spec in (["kind", "app"], "app", 1, object()):
        assert wake_listen.is_app(types.SimpleNamespace(spec=spec)) is False
    assert wake_listen.is_app(types.SimpleNamespace(spec={"kind": "app"})) is True
    assert wake_listen.is_app(types.SimpleNamespace()) is False


def test_an_application_agents_launch_settings_are_not_read_again_by_the_poll(app):
    """What its launch sets from the check's own reading (ClaudeCode.
    _app_take: the desktop and browser tools, found servers and CLIs) is
    left alone by apply_extras; else each launch put back what the next idle
    poll took for a change, and every poll let its process go. Mutation:
    `taken = frozenset()` for an application agent too, and the second
    apply_extras reports a change and reloads."""
    d = app
    p = d.app.persona
    agent = p.agent
    d.apply_extras(agent, p)                    # settle everything else first
    reloads = []
    agent.reload_settings = lambda: reloads.append(1)
    # As _app_take leaves them, from the manifest and its pins: not what the
    # person's switches for this id would say.
    want = d.tools_for(p)
    agent.desktop_tools = not want["desktop"]
    agent.browser_tools = not want["browser"]
    agent.detected_servers = {"pinned": {"command": "x"}}
    agent.clis_on = ("gh",)
    assert d.apply_extras(agent, p) is False
    assert d.apply_extras(agent, p) is False
    assert reloads == []
    assert (agent.desktop_tools, agent.browser_tools) == (not want["desktop"], not want["browser"])
    assert agent.detected_servers == {"pinned": {"command": "x"}} and agent.clis_on == ("gh",)


def test_a_voice_agents_launch_settings_are_still_reconciled(d):
    """The skip is the application agent's alone: the main agent's adapter
    still follows its switches."""
    class Adapter:
        name = "claude"
        desktop_tools = None
        browser_tools = None
        detected_servers = {"stale": {}}

        def reload_settings(self):
            pass
    a = Adapter()
    assert d.apply_extras(a, d._main) is True
    assert a.desktop_tools is not None and a.detected_servers != {"stale": {}}


def test_typing_to_an_application_agent_is_refused_when_it_cannot_be_checked(d):
    """A cfg with no app_typing_refusal reading is a guard that cannot be
    asked: it closes. Mutation: `return ""` there again."""
    d.cfg = types.SimpleNamespace()
    assert d.app_typing_refusal()

    def broken():
        raise OSError("no")
    d.cfg = types.SimpleNamespace(app_typing_refusal=broken)
    assert "could not be checked" in d.app_typing_refusal()
    d.cfg = types.SimpleNamespace(app_typing_refusal=lambda: "")
    assert d.app_typing_refusal() == ""
