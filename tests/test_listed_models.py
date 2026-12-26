"""Model lists read from Antigravity and Gemini (adapters/listed_models.py).

The outputs below were printed by agy 1.6.1 and gemini-cli 0.71.1 on
2026-12-18. What matters: the lines that are not models (a progress line,
an eligibility error, the indented details) never become a choice, a failed
refresh keeps the last good list, and nothing blocks the publish path.
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

import pytest

from adapters import listed_models
from adapters.listed_models import ListedModels, parse_agy, parse_gemini

ROOT = Path(__file__).resolve().parent.parent

AGY_OK = (
    "Fetching available models...\n"
    "gemini-helium-high\tGemini Helium (High)\n"
    "gemini-helium-low\tGemini Helium (Low)\n"
    "gemini-4-hydrogen-medium\tGemini Hydrogen (Medium)\n"
)

AGY_INELIGIBLE = (
    "Fetching available models...\n"
    "Error: Eligibility check failed: Your current account is not eligible "
    "for Antigravity. To use Antigravity you must be 18 years old or older.\n"
)

GEMINI_OK = (
    "Loaded cached credentials.\n"
    "Available Gemini Models:\n"
    "\n"
    "auto (Auto)\n"
    "  Description:   Let Gemini CLI decide the best model for the task: gemini-2.5-pro\n"
    "  Context limit: 1,048,576 input tokens / 65,536 output tokens\n"
    "\n"
    "gemini-2.5-pro (gemini-2.5-pro)\n"
    "  Context limit: 1,048,576 input tokens / 65,536 output tokens\n"
)


def test_agy_lines_with_a_tab_are_models_and_nothing_else_is():
    assert parse_agy(AGY_OK) == [
        {"value": "gemini-helium-high", "label": "Gemini Helium (High)"},
        {"value": "gemini-helium-low", "label": "Gemini Helium (Low)"},
        {"value": "gemini-4-hydrogen-medium", "label": "Gemini Hydrogen (Medium)"},
    ]


def test_agy_eligibility_error_lists_nothing():
    assert parse_agy(AGY_INELIGIBLE) == []


def test_agy_odd_ids_are_refused():
    assert parse_agy("--bare\tx\nGemini Big\ty\nok-1\t\x1b[31mred\n") == [
        {"value": "ok-1", "label": "[31mred"}]


def test_gemini_heads_are_models_and_details_are_not():
    assert parse_gemini(GEMINI_OK) == [
        {"value": "auto", "label": "auto — Auto"},
        {"value": "gemini-2.5-pro", "label": "gemini-2.5-pro"},
    ]


def _lister(tmp_path, monkeypatch, output, name="t"):
    monkeypatch.setattr(listed_models, "cache_dir", lambda: tmp_path)
    lister = ListedModels(name, ["unused"], parse_agy)
    monkeypatch.setattr(lister, "_run", lambda: output)
    return lister


def test_no_file_gives_no_list_and_asks_for_one(tmp_path, monkeypatch):
    lister = _lister(tmp_path, monkeypatch, AGY_OK)
    asked = []
    monkeypatch.setattr(lister, "refresh_soon", lambda: asked.append(1))
    assert lister.get() == []
    assert asked == [1]


def test_a_refresh_writes_the_list_the_next_get_reads(tmp_path, monkeypatch):
    lister = _lister(tmp_path, monkeypatch, AGY_OK)
    lister._refresh()
    assert [m["value"] for m in lister.get()] == [
        "gemini-helium-high", "gemini-helium-low", "gemini-4-hydrogen-medium"]
    assert json.loads(lister.path().read_text())["models"][0]["value"] == "gemini-helium-high"


def test_a_failed_refresh_keeps_the_last_good_list(tmp_path, monkeypatch):
    lister = _lister(tmp_path, monkeypatch, AGY_OK)
    lister._refresh()
    monkeypatch.setattr(lister, "_run", lambda: AGY_INELIGIBLE)
    lister._refresh()
    assert len(lister.get()) == 3

    def boom():
        raise TimeoutError("slow server")
    monkeypatch.setattr(lister, "_run", boom)
    lister._refresh()
    assert len(lister.get()) == 3
    assert lister._refreshing is False


def test_an_old_file_is_still_read_and_refreshed(tmp_path, monkeypatch):
    lister = _lister(tmp_path, monkeypatch, AGY_OK)
    lister._refresh()
    old = time.time() - lister.max_age_s - 60
    os.utime(lister.path(), (old, old))
    asked = []
    monkeypatch.setattr(lister, "refresh_soon", lambda: asked.append(1))
    assert len(lister.get()) == 3
    assert asked == [1]


def test_a_tampered_file_offers_only_well_formed_ids(tmp_path, monkeypatch):
    lister = _lister(tmp_path, monkeypatch, AGY_OK)
    lister.path().parent.mkdir(parents=True, exist_ok=True)
    lister.path().write_text(json.dumps({"models": [
        {"value": "--bare"}, {"value": "fine-1", "label": "Fine"}, "junk"]}))
    assert lister.get() == [{"value": "fine-1", "label": "Fine"}]
    lister.path().write_text("not json")
    assert lister.get() == []


def test_only_one_refresh_runs_at_a_time(tmp_path, monkeypatch):
    lister = _lister(tmp_path, monkeypatch, AGY_OK)
    spawned = []
    monkeypatch.setattr(lister, "_spawn", lambda: spawned.append(1))
    lister.refresh_soon()
    lister.refresh_soon()
    assert spawned == [1]
    lister._refresh()            # what the thread runs; it clears the flag
    lister.refresh_soon()
    assert spawned == [1, 1]


def test_antigravity_offers_its_list_once_installed(tmp_path, monkeypatch):
    from adapters import antigravity
    monkeypatch.setattr(antigravity, "installed", lambda b: True)
    monkeypatch.setattr(antigravity.MODELS, "_run", lambda: AGY_OK)
    antigravity.MODELS._refresh()
    assert [m["value"] for m in antigravity.Antigravity.models()][:1] == ["gemini-helium-high"]
    monkeypatch.setattr(antigravity, "installed", lambda b: False)
    assert antigravity.Antigravity.models() == []


def test_gemini_offers_no_list_on_the_withdrawn_login(tmp_path, monkeypatch):
    from adapters import gemini
    monkeypatch.setattr(gemini, "installed", lambda b: True)
    monkeypatch.setattr(gemini.MODELS, "_run", lambda: GEMINI_OK)
    gemini.MODELS._refresh()
    monkeypatch.setattr(gemini.Gemini, "signed_in", classmethod(lambda cls: False))
    assert gemini.Gemini.models() == []
    monkeypatch.setattr(gemini.Gemini, "signed_in", classmethod(lambda cls: True))
    assert [m["value"] for m in gemini.Gemini.models()] == ["auto", "gemini-2.5-pro"]


def test_model_lists_carries_both_programs(tmp_path, monkeypatch):
    import adapters
    from adapters import antigravity
    monkeypatch.setattr(antigravity, "installed", lambda b: True)
    monkeypatch.setattr(antigravity.MODELS, "_run", lambda: AGY_OK)
    antigravity.MODELS._refresh()
    assert "agy" in adapters.model_lists()


def test_a_program_installed_later_is_noticed_without_a_setting_change(daemon, monkeypatch):
    """Gemini installed while the agent existed still said "not installed"
    until a setting changed (2026-12-18): availability is a fact on disk, so
    reconcile_crew rechecks an agent that could not be built on every poll."""
    import wake_listen
    there = {"now": False}

    def load(program, **kw):
        return object() if there["now"] else None

    def explain(program):
        if there["now"]:
            return ""
        return "gemini is not installed" if not there.get("half") else "gemini is not signed in"

    monkeypatch.setattr(wake_listen, "load_adapter", load)
    monkeypatch.setattr(wake_listen, "explain_agent", explain)
    monkeypatch.setattr(wake_listen, "takes_effort", lambda a: False)
    published = []
    monkeypatch.setattr(daemon, "publish_agent", lambda: published.append(1))
    daemon.pipe = type("P", (), {"phrase": "computer", "names": ["friday"], "unheard": {}})()
    daemon.agent = None
    daemon.cfg._values["speakReplies"] = False
    daemon.cfg._values["voiceAgents"] = [{"id": "fri", "name": "friday", "agent": "gemini"}]
    daemon.reconcile_crew()
    p = daemon.crew["fri"]
    assert p.agent is None and p.problem == "gemini is not installed"
    published.clear()
    daemon.reconcile_crew()
    assert published == []                      # nothing changed, nothing said
    there["half"] = True
    daemon.reconcile_crew()
    assert p.problem == "gemini is not signed in" and published == [1]
    there["now"] = True
    daemon.reconcile_crew()
    assert p.agent is not None and p.problem == "" and published == [1, 1]


@pytest.mark.parametrize("program", ["claude", "codex", "gemini", "agy", "copilot"])
def test_a_missing_program_says_how_to_install_it(program, monkeypatch):
    """Choosing a program that is not there used to end at "is not
    installed", with no way forward."""
    import importlib

    import adapters
    for name in ("claude_code", "codex", "gemini", "antigravity", "cli_agent"):
        monkeypatch.setattr(importlib.import_module(f"adapters.{name}"), "installed", lambda b: False)
    said = adapters.explain(program)
    assert said.startswith(f"{program} is not installed — run: ")
    assert ("gemini-cli" if program == "gemini" else f"omarchy install ai cli {program}") in said


def test_the_main_agent_says_why_it_cannot_answer_and_stops_saying_it(daemon, monkeypatch):
    import wake_listen
    described = []
    monkeypatch.setattr(daemon.state, "describe", lambda **kw: described.append(kw))
    monkeypatch.setattr(wake_listen, "explain_agent", lambda name: "codex is not installed — run: x")
    monkeypatch.setattr(daemon, "main_program", lambda: "codex")
    daemon.agent = None
    daemon.publish_agent()
    assert described[-1]["main_problem"] == "codex is not installed — run: x"
    settings = (ROOT / "Settings.qml").read_text()
    # A field that is not sent clears it, unlike its neighbours.
    assert 'root.vMainProblem = String(d.main_problem || "")' in settings
    assert "s.vMainProblem" in (ROOT / "pages" / "AgentContext.qml").read_text()
