"""The Agents page fitting its window (Agents page plan, Fit lane).

The rules that have no picture: which height the settings open at, when the
roster goes slim and back, which cards a scroll puts in the row, and what a
Crew map box says of an agent that starts no work. Each function is taken from
the QML as it is and run in node. How it looks, and focus and typing across
the change, are bench/preview/targets/fit.qml.
"""
import json
from pathlib import Path

from test_agents_page import function_source, needs_node, run_js

ROOT = Path(__file__).resolve().parents[1]
PAGE = ROOT / "pages" / "AgentsPage.qml"
CREW = ROOT / "pages" / "CrewMapPage.qml"
SETTINGS = (ROOT / "Settings.qml").read_text()


def test_the_settings_open_taller_and_setup_and_the_prompt_do_not():
    assert 'Math.min(Style.space(root.mode === "settings" ? 1300 : 700), roomHeight)' in SETTINGS


def test_a_size_somebody_chose_still_wins():
    taller = SETTINGS.index('root.mode === "settings" ? 1300 : 700')
    kept = SETTINGS.rindex('WindowSize.fit(root.windowHeight', 0, taller)
    assert taller - kept < 200, "the kept height is tried before the default"


@needs_node
def test_the_roster_goes_slim_early_and_comes_back_late():
    got = run_js(f"""
var viewHeight = 1, width = 1, slim = false, tabRoom = 0, tabRoomAround = 0;
var Style = {{ space: function(n) {{ return n }} }};
var refocus = {{ restart: function() {{}} }};
{function_source(PAGE, "reslim")}
var out = [500, 359, 361, 375, 389, 390, 375, 361, 359].map(function(room) {{ tabRoom = tabRoomAround = room; reslim(); return slim }});
console.log(JSON.stringify(out));
""")
    assert got == [False, True, True, True, True, False, False, False, True]


@needs_node
def test_a_width_held_at_a_column_edge_does_not_flip_the_roster():
    got = run_js(f"""
var viewHeight = 1, width = 1, slim = false, tabRoom = 0, tabRoomAround = 0;
var Style = {{ space: function(n) {{ return n }} }}, refocus = {{ restart: function() {{}} }};
{function_source(PAGE, "reslim")}
// Wider by a pixel the full cards need a row less; narrower, a row more.
console.log(JSON.stringify([[300, 300], [412, 300], [300, 300], [412, 300], [412, 412], [412, 300]].map(function(r) {{
    tabRoom = r[0]; tabRoomAround = r[1]; reslim(); return slim }})));
""")
    assert got == [True, True, True, True, False, False]


@needs_node
def test_no_width_has_the_two_rules_disagreeing():
    """Past the narrow layout the full roster is taller, not shorter. At one
    size, asked twice, the shape must not change."""
    text = PAGE.read_text()
    around = text[text.index("readonly property real tabRoomAround:"):text.index("property bool slim: false")]
    around = around.split("tabRoomAround:", 1)[1]
    got = run_js(f"""
var Style = {{ space: function(n) {{ return n }} }}, refocus = {{ restart: function() {{}} }};
var s = {{ voiceAgents: [] }}, viewHeight = 0, width = 0, slim = false, tabRoom = 0, tabRoomAround = 0;
{function_source(PAGE, "fullRosterHeight")}
{function_source(PAGE, "reslim")}
var bad = [];
for (var n = 0; n < 8; n++) {{
  s.voiceAgents = new Array(n);
  for (viewHeight = 300; viewHeight <= 1500; viewHeight += 37)
    for (width = 150; width <= 1400; width += 7) for (var from of [false, true]) {{
      tabRoom = viewHeight - 120 - fullRosterHeight(width);
      tabRoomAround = {around.strip()};
      slim = from; reslim(); var first = slim; reslim();
      if (slim !== first) bad.push([n, viewHeight, width]);
    }}
}}
console.log(JSON.stringify(bad.slice(0, 5)));
""")
    assert got == []


def test_the_roster_is_measured_from_the_window_not_from_what_it_drew():
    text = PAGE.read_text()
    body = text[text.index("function fullRosterHeight"):text.index("property bool slim: false")]
    assert "cards." not in body and "roster." not in body and "page.slim" not in body


def reveal(count, shown, chosen, first, asked):
    """Which card is at the left of the slim row after `reveal(asked)`."""
    return run_js(f"""
var page = {{ slim: true }}, roster = {{ count: {count}, shown: {shown}, held: {shown} >= 2 }};
var chosenIndex = {chosen}, step = 10, contentX = {first} * 10;
{function_source(PAGE, "first")}
{function_source(PAGE, "scrollTo")}
{function_source(PAGE, "reveal")}
reveal({asked});
console.log(JSON.stringify(contentX / 10));
""")


@needs_node
def test_a_card_asked_for_is_brought_into_the_row_clear_of_the_chosen_one():
    assert reveal(8, 3, chosen=0, first=0, asked=1) == 0
    # The chosen one lies over the first slot, so the asked one goes after it.
    assert reveal(8, 3, chosen=0, first=0, asked=5) == 3
    assert reveal(8, 3, chosen=0, first=4, asked=3) == 2
    # ... and over the last slot when it is further along.
    assert reveal(8, 3, chosen=7, first=5, asked=2) == 2
    assert reveal(8, 3, chosen=7, first=0, asked=5) == 4
    # Room for one only: the one asked for has it.
    assert reveal(8, 1, chosen=0, first=0, asked=5) == 5
    assert reveal(8, 3, chosen=7, first=0, asked=7) == 5


@needs_node
def test_a_crew_box_says_why_an_agent_starts_nothing():
    got = run_js(f"""
var page = {{ countsAs: function(id, field, saved) {{ return saved }} }};
var off = {{ nova: true }}, hands = {{ nova: "cannot", echo: "cannot", atlas: "cannot", theo: "announce", none: "cannot" }};
function isOff(id) {{ return !!off[id] }}
function handsOn(a) {{ return hands[a.agentId] }}
{function_source(CREW, "handsWords")}
console.log(JSON.stringify([["nova", "gemini", true], ["echo", "endpoint", true], ["atlas", "agy", false],
    ["theo", "claude", true], ["none", "", true]].map(function(r) {{
    return handsWords({{ agentId: r[0], program: r[1], acceptsWork: r[2] }}) }})));
""")
    assert got == ["switched off", "takes work", "answers only", "announce", "no program"]
    assert "cannot start" not in CREW.read_text()


def test_a_new_agent_is_not_told_it_has_no_folder_while_one_is_made():
    text = PAGE.read_text()
    add = function_source(PAGE, "addAgent")
    assert "making = id" in add
    assert "now.agentId === page.making" in text
    # It ends: the folder read, the making refused, or too long.
    assert text.count('page.making = ""') == 3
