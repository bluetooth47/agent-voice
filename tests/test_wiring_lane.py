"""Search, the tour and the links after Agents became one page.

test_settings_search.py holds every entry to the file its page writes from,
and test_tour.py every stop to a control of its page. This holds what the
merge added: a stop's control is on the *tab* it opens, search names a row
by the words on it, Enter takes the marked result, and nothing names a place
that is gone. Both are driven in bench/preview/targets/wiring.qml (every
search result) and tour.qml's "each" (every stop).
"""
from __future__ import annotations

import json
import re

import guide_points

from test_settings_search import ENTRIES, FILES, PIECES, ROOT, _file_of
from test_tour import steps

TAB_FILES = {"setup": "AgentSetupTab.qml", "personality": "AgentPersonalityTab.qml",
             "tools": "AgentToolsTab.qml", "notes": "AgentNotesTab.qml",
             "advanced": "AgentAdvancedTab.qml"}


def _named(path, name) -> bool:
    return f'"{name}"' in path.read_text()


def test_every_search_entry_finds_its_control():
    for e in ENTRIES:
        path = _file_of(e)
        if e.get("field") == "enabled":
            path = ROOT / "ui" / "AgentRosterCard.qml"
        for start, piece in PIECES.items():
            if e["anchor"].startswith(start):
                path = ROOT / "ui" / piece
        assert _named(path, e["anchor"]), (e["label"], e["anchor"], path.name)


def test_every_tour_stop_on_the_agents_page_lights_its_own_tab():
    checked = 0
    for st in steps():
        if st["surface"] != "overlay" or st.get("page") != "agents":
            continue
        files = [FILES["agents"]]
        if "tab" in st:
            files.append(ROOT / "pages" / TAB_FILES[st["tab"]])
        for alternatives in st["targets"]:
            for name in alternatives:
                assert any(re.search(rf'objectName: "{name}"', f.read_text()) for f in files), (st["id"], name)
                checked += 1
    assert checked >= 4


def test_search_names_the_crew_rows_by_the_words_on_them():
    switches = (ROOT / "ui" / "ToolSwitches.qml").read_text()
    crew = [e for e in ENTRIES if e["anchor"].startswith("crew-")]
    assert len(crew) == 3
    for e in crew:
        assert f'objectName: "{e["anchor"]}"' in switches
        row = switches[switches.index(f'objectName: "{e["anchor"]}"'):]
        assert f'label: "{e["label"]}"' in row[:row.index("SegmentedChoice")], e["label"]


def test_enter_in_the_search_box_takes_the_marked_result():
    """Enter says `searched` and then `submitted`; searching the same words
    again would put the mark back on the first result."""
    src = (ROOT / "ui" / "SettingsSearch.qml").read_text()
    searched = src[src.index("onSearched:"):src.index("onStepped:")]
    assert "if (t === search.query) return" in searched
    submitted = searched[searched.index("onSubmitted:"):]
    assert "refresh" not in submitted and "search.choose(search.current)" in submitted


def test_an_arrow_before_the_search_pause_moves_in_the_new_list():
    src = (ROOT / "ui" / "SettingsSearch.qml").read_text()
    stepped = src[src.index("onStepped:"):]
    assert stepped.index("box.text !== search.query") < stepped.index("search.current =")


def test_the_search_box_never_assigns_the_note_it_is_given():
    src = (ROOT / "ui" / "SettingsSearch.qml").read_text()
    assert not re.search(r"search\.note\s*=[^=]", src)
    assert 'onTyped: root.searchNote = ""' in (ROOT / "Settings.qml").read_text()


def test_a_result_left_behind_is_dropped():
    src = (ROOT / "Settings.qml").read_text()
    step = src[src.index("function revealStep()"):src.index("var target = scope ?")]
    assert "if (whereNow() !== revealWhere) { revealing = null; return }" in step
    # Taken when the page is opened, not at the first look: a tab picked in
    # between is a tab picked.
    assert src.index("goTo(String(r.page), String(r.agent") < src.index("revealWhere = whereNow()")
    assert "[detailsTab, detailsAgent, communalTab]" in src


def test_the_guide_opens_the_agent_a_control_is_on():
    named = [e for e in ENTRIES if e.get("agent") and ("key" in e or "action" in e)]
    assert named
    cat = guide_points.catalogue()
    for e in named:
        tid = "setting:" + e["key"] if "key" in e else "action:" + e["action"]
        assert (cat[tid]["agent"], cat[tid]["scope"]) == (e["agent"], "agent-{agent}"), tid
    assert 'String(e.agent || (e.field' in (ROOT / "ui" / "GuideView.js").read_text()


def test_nothing_shown_or_said_names_a_place_that_is_gone():
    gone = re.compile(r"Agent [Dd]etails|Change on Agents|Agents card|main agent's card|Tools & collaboration")
    files = [ROOT / "manifest.json", ROOT / "install.sh", ROOT / "bin" / "agentvoice",
             *ROOT.glob("*.qml"), *(ROOT / "pages").glob("*.qml"), *(ROOT / "ui").glob("*.qml"),
             *(ROOT / "ui").glob("*.js"), *(ROOT / "daemon").rglob("*.py")]
    found = []
    for f in files:
        for n, line in enumerate(f.read_text().splitlines(), 1):
            # A comment may say where something used to be.
            if gone.search(line) and not line.lstrip().startswith(("//", "#")):
                found.append(f"{f.relative_to(ROOT)}:{n}")
    assert found == []
    for page in json.loads((ROOT / "manifest.json").read_text())["barWidget"]["schema"]:
        assert "on its card" not in str(page.get("description", ""))
