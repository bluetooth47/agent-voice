"""'show me around' (walkthrough plan W3): the tour, by voice.

It joins the spoken command table in speech_text.py, so the Agent Voice
skill learns it with the rest, and it opens the settings overlay on the
tour's first stop. The guide is deliberately not a spoken command: it runs
an agent, which costs tokens, so it starts from a click.
"""
from __future__ import annotations

import time

import pytest

import speech_text
from speech_text import COMMANDS, command, find_command, is_tour


@pytest.mark.parametrize("said", [
    "Show me around.", "show me around", "Give me the tour!", "give me a tour",
    "Can you show me around?", "Please give me the tour.", "Show me around, please.",
    "OK, take the tour.", "Start the tour", "Show me how it works.",
])
def test_the_ways_it_is_said(said):
    assert is_tour(said)
    found = find_command(said)
    assert found is not None and found.command.id == "tour" and found.exact and found.rest == ""


@pytest.mark.parametrize("said", [
    "Show me around the code base.", "Can you show me around the repo?",
    "Give me the tour schedule for Friday.", "Did you take the tour?",
    "Talk me through it", "Start the guide", "show me",
])
def test_an_ordinary_request_is_not_it(said):
    """Whole transcript only: someone asking an agent to show them round a
    repository is asking the agent."""
    assert not is_tour(said)
    found = find_command(said, "clause")
    assert found is None or found.command.id != "tour"


def test_it_is_in_the_table_alone_and_the_guide_is_not():
    c = command("tour")
    assert set(c.where) == {"alone"} and not c.in_sentence and not c.said
    assert c.phrases == speech_text._TOUR
    assert not any("guide" in p or "talk me through" in p for x in COMMANDS for p in x.phrases)
    assert c.id in [x["id"] for x in speech_text.table()["commands"]]


def _wait_for(seen, n=1):
    end = time.time() + 2
    while len(seen) < n and time.time() < end:
        time.sleep(0.01)


def test_said_it_opens_the_tour(daemon, tour_summons):
    assert daemon.voice_command(daemon._main, "Show me around.")
    _wait_for(tour_summons)
    assert tour_summons == ["tour"]
    assert daemon.speaker.said[-1] == "Opening the tour."


def test_not_over_a_permission_card(daemon, tour_summons, card_desk):
    """Summoning the overlay would put the settings where the card is."""
    daemon.cards = card_desk
    card_desk.pending = lambda: [{"id": "abc"}]
    assert daemon.voice_command(daemon._main, "Give me the tour.")
    time.sleep(0.05)
    assert tour_summons == []
    assert "permission card is waiting" in daemon.speaker.said[-1]


def test_the_summons_is_fixed_text():
    """What goes into omarchy-shell's argv is the same whatever was said:
    argv is readable by every local account, and the overlay takes only an
    overlay stop from it (Settings.tourTakeBack)."""
    from pathlib import Path
    src = (Path(speech_text.__file__).parent / "wake_listen.py").read_text()
    body = src[src.index("def summon_tour() -> None:"):src.index("def _empty_turn()")]
    code = body.split('"""')[2]
    assert '["omarchy-shell", "shell", "summon", "duaneoca.agentvoice",' in code
    assert 'json.dumps({"page": "overview", "tour": "welcome"})' in code
    assert "(" not in code.split("json.dumps(", 1)[0].split("[", 1)[0].replace("subprocess.run(", "")
