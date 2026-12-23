"""G1 item 22 row 5 (ET): the wake phrases the spoken-commands list offers
(`voice_commands.wake_phrases`, which `agentvoice commands` and the agents'
skill text print) are the ones the wake engine listens for: the main agent,
the voice agents switched on with listening on, the application agents
approved now with listening on. One with listening off is left out: saying
its phrase wakes nobody, and a list that offers it is wrong. Talk on its
chip is how it is spoken to (tests/test_click_to_talk.py).
"""
from __future__ import annotations

import voice_commands


def test_only_the_agents_listened_for_are_offered(cfg_factory, monkeypatch):
    cfg = cfg_factory(phrase="theo", mainName="Theo",
                      voiceAgents=[{"name": "sora", "label": "Sora"},
                                   {"name": "hazel", "label": "Hazel", "listen": False},
                                   {"name": "ivy", "label": "Ivy", "enabled": False}])
    apps = [{"id": "file-agent", "name": "file agent", "label": "File agent", "listen": True},
            {"id": "web-agent", "name": "web agent", "label": "Web agent", "listen": False}]
    monkeypatch.setattr(type(cfg), "app_agents", lambda self: apps)
    got = [(w["id"], w["phrase"]) for w in voice_commands.wake_phrases(cfg)]
    assert got == [("main", "theo"), ("sora", "sora"), ("file-agent", "file agent")]


def test_it_is_the_list_the_wake_engine_is_built_from(cfg_factory, monkeypatch):
    """Mutation: back to `cfg.agents()` and Hazel, listening off, is offered
    again (and the application agent is missing)."""
    cfg = cfg_factory(phrase="theo",
                      voiceAgents=[{"name": "hazel", "label": "Hazel", "listen": False}])
    apps = [{"id": "file-agent", "name": "file agent", "label": "File agent", "listen": True}]
    monkeypatch.setattr(type(cfg), "app_agents", lambda self: apps)
    phrases = [w["phrase"] for w in voice_commands.wake_phrases(cfg)][1:]
    assert phrases == [a["name"] for a in cfg.listened_agents()] == ["file agent"]
