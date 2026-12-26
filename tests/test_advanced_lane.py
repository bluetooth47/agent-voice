"""The Advanced tab and the All view (agents page merge, Advanced lane)."""
from __future__ import annotations

import json
import shutil

import pytest

from qml_scan import ROOT, scan
from test_agents_page import function_source, run_js

FOLDERS = ROOT / "AgentFolders.qml"
ADVANCED = ROOT / "pages" / "AgentAdvancedTab.qml"
ALL = ROOT / "pages" / "AgentsAllView.qml"

needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")


def moved(agents, frm, to, busy=False, max_agents=8):
    """Run AgentFolders.move and return (what it returned, the lists it saved,
    what it said)."""
    script = f"""
var AGENTS = {json.dumps(agents)};
var saved = [];
var s = {{ voiceAgents: AGENTS, maxAgents: {max_agents},
          agentId: function(a) {{ return String(a.id || a.name || "") }} }};
var af = {{ busy: {json.dumps(busy)}, queue: [], note: "" }};
function entries(skip) {{ return AGENTS.map(function(a) {{ return Object.assign({{}}, a) }}) }}
function saveAgents(list) {{ saved.push(list) }}
{function_source(FOLDERS, "move")}
var out = move({frm}, {to});
console.log(JSON.stringify([out, saved, af.note]))
"""
    return run_js(script)


def agent(i, **more):
    return {"id": i, "name": i, **more}


@needs_node
def test_a_move_changes_the_order_and_nothing_else():
    agents = [agent("a", level="trusted", futureField={"kept": [1]}), agent("b"), agent("c")]
    ok, saved, note = moved(agents, 0, 2)
    assert ok and note == ""
    assert saved == [[agents[1], agents[2], agents[0]]]
    ok, saved, _ = moved(agents, 2, 0)
    assert saved == [[agents[2], agents[0], agents[1]]]


@needs_node
@pytest.mark.parametrize("frm,to", [(0, 0), (0, -1), (2, 3), (-1, 0), (3, 0)])
def test_a_move_to_nowhere_saves_nothing(frm, to):
    ok, saved, _ = moved([agent("a"), agent("b"), agent("c")], frm, to)
    assert ok is False and saved == []


@needs_node
def test_a_move_waits_for_a_folder_operation():
    ok, saved, note = moved([agent("a"), agent("b")], 0, 1, busy=True)
    assert ok is False and saved == []
    assert note.startswith("Not moved: ") and "still being saved" in note


@needs_node
@pytest.mark.parametrize("agents,word", [
    ([agent("a"), {"id": "a", "name": "other"}], "the id a"),
    ([agent("a"), {"id": "b", "name": " A "}], "wake phrase"),
    ([agent("a"), agent("b"), agent("c")], "more than 2"),
])
def test_a_move_that_would_change_which_entry_is_used_is_refused_and_says_why(agents, word):
    ok, saved, note = moved(agents, 0, 1, max_agents=2 if "more" in word else 8)
    assert ok is False and saved == []
    assert note.startswith("Not moved: ") and word in note


def test_the_order_is_changed_only_from_the_all_view_through_the_folders():
    callers = [p.name for p in sorted((ROOT / "pages").glob("*.qml"))
               if "s.folders.move(" in scan(p).nocomment]
    assert callers == ["AgentsAllView.qml"]
    view = scan(ALL).nocomment
    # Reachable without a pointer, and named.
    assert "Keys.onUpPressed: page.move(row.at, row.at - 1)" in view
    assert "Keys.onDownPressed: page.move(row.at, row.at + 1)" in view
    assert 'Accessible.name: "Move " + who.label' in view
    assert "preventStealing: true" in view


def test_the_advanced_tab_is_five_cards():
    src = scan(ADVANCED).nocomment
    titles = [t for t in ("How it starts", "Conversation", "MCP servers", "Activity", "This agent")
              if f'title: "{t}"' in src]
    assert len(titles) == 5
    order = [src.index(f'title: "{t}"') for t in titles]
    assert order == sorted(order)


@pytest.mark.parametrize("path", [ADVANCED, ALL])
def test_every_text_is_plain(path):
    """Agent names, flags, variable names and daemon words are drawn here."""
    src = scan(path).nocomment
    assert src.count("Text {") == src.count("textFormat: Text.PlainText")


def test_what_it_is_sent_has_the_whole_width():
    """PromptPreview's header lines neither wrap nor elide: half a card cut
    them off, Show button and all."""
    s = scan(ADVANCED)
    at = s.clean.index("CardGrid {")
    end = s.closes[s.clean.index("{", at)]
    assert "PromptPreview {" not in s.clean[at:end]


def test_every_danger_button_fits_the_card_it_is_in():
    """Its question holds a name; without a width it could run off a narrow card."""
    for path in (ADVANCED, ALL):
        s = scan(path)
        for at in [i for i in range(len(s.clean)) if s.clean.startswith("DangerButton {", i)]:
            brace = s.clean.index("{", at)
            assert "maxWidth:" in s.src[at:s.closes[brace]], f"{path.name}:{s.lineno(at)}"
