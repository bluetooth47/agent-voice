"""The tour (walkthrough plan, part 1, milestone W1).

ui/TourSteps.js lists the eighteen stops; each surface draws the ones it
owns with ui/TourMark.qml, and the settings overlay draws its own. These
hold the parts a screenshot cannot: that every stop lights a control that
exists, that the marker is read the way a damaged file deserves, that the
cards can be driven from the keyboard, that the practice permission card
is a drawing and nothing more, and that nothing starts the tour but a
click. `bench/preview/targets/tour.qml` drives the real overlay for the
rest (CLAUDE.md: the QML's behaviour is exercised there, its structure
here).
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from qml_scan import ROOT, scan

STEPS_JS = ROOT / "ui" / "TourSteps.js"
MARK = ROOT / "ui" / "TourMark.qml"
PRACTICE = ROOT / "ui" / "PracticeCard.qml"
SETTINGS = ROOT / "Settings.qml"

NODE = shutil.which("node")
needs_node = pytest.mark.skipif(NODE is None, reason="node is not installed, so TourSteps.js cannot be run")


def steps() -> list[dict]:
    text = STEPS_JS.read_text()
    body = text.split("// BEGIN STEPS", 1)[1].split("// END STEPS", 1)[0]
    body = body.strip()
    assert body.startswith("var STEPS = ") and body.endswith(";"), "keep the list plain JSON"
    return json.loads(body[len("var STEPS = "):-1])


def run_js(calls: str):
    """TourSteps.js as Quickshell loads it, minus the `.pragma library` line
    node does not know, then `calls`, which must print one JSON value."""
    src = STEPS_JS.read_text().replace(".pragma library", "", 1)
    out = subprocess.run([NODE], input=src + "\n" + calls, capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


# --- the list -------------------------------------------------------------------------

# The plan's table: who draws each stop, in order.
PLAN_SURFACES = ["overlay", "bar", "popup", "popup", "popup", "hud", "hud"] + ["overlay"] * 11


def test_eighteen_stops_in_the_plans_order():
    s = steps()
    assert [x["surface"] for x in s] == PLAN_SURFACES
    ids = [x["id"] for x in s]
    assert len(set(ids)) == len(ids), "a stop's id is what the marker records: no two alike"
    assert all(re.fullmatch(r"[a-z][a-z-]*", i) for i in ids)
    assert s[0]["advance"] == "start" and s[-1]["advance"] == "finish"
    assert {x["advance"] for x in s} <= {"next", "click", "event", "start", "finish"}
    for x in s:
        assert x.get("title") and x.get("kicker"), x["id"]
        assert isinstance(x["targets"], list) and all(isinstance(t, list) and t for t in x["targets"]), x["id"]


def test_three_stops_on_the_agents_page_and_add_one_now_names_the_new_agent():
    on_agents = [x for x in steps() if x.get("page") == "agents"]
    assert [x["id"] for x in on_agents] == ["your-agent", "permissions", "add-agent"]
    naming = on_agents[-1]["naming"]
    # The naming half lights the *new* agent's card, not the main one's.
    assert naming["scope"] == "agent-{agent}" and naming["targets"] == [["agentIdentity"]]


def test_the_settings_are_walked_a_page_at_a_time():
    walked = [x["page"] for x in steps()[8:16]]
    assert walked == ["agents", "agents", "agents", "agentdetails", "listening", "conversation", "voice", "chats"]


def _object_names(paths) -> set[str]:
    names = set()
    for p in paths:
        names.update(re.findall(r'\bobjectName:\s*"([^"]+)"', p.read_text()))
    return names


# Where each overlay page's controls are written: the page's own file, plus
# what it is built from. The sidebar is on every page.
PAGE_FILES = {
    "overview": ["pages/OverviewPage.qml"],
    "agents": ["pages/AgentsPage.qml"],
    "agentdetails": ["pages/AgentDetailsPage.qml"],
    "listening": ["pages/ListeningPage.qml"],
    "conversation": ["pages/ConversationPage.qml"],
    "voice": ["pages/VoicePage.qml"],
    "chats": ["pages/ChatsPage.qml", "Chats.qml"],
}
# Which file draws each surface's stops, and the list it draws by.
SURFACE_DRAWERS = {"overlay": SETTINGS}


def _drawn_by(path: Path) -> list[str]:
    m = re.search(r"readonly property var tourDrawn:\s*(\[[^\]]*\])", path.read_text())
    assert m, f"{path.name} says which surfaces it draws"
    return json.loads(m.group(1))


def test_every_stop_the_overlay_draws_lights_a_control_that_exists():
    """A stop whose control was renamed would light nothing and say so; this
    makes it fail here first. Every alternative counts, since the wake
    threshold is a different control for each engine."""
    assert _drawn_by(SETTINGS) == ["overlay"]
    pages = re.findall(r'\{ id: "(\w+)",\s+label:', SETTINGS.read_text())
    sidebar = scan(ROOT / "ui" / "SidebarNav.qml").src
    assert 'objectName: "nav-" + modelData.id' in sidebar
    agent_strip = (ROOT / "pages" / "AgentsPage.qml").read_text()
    assert 'objectName: "agent-" + agentId' in agent_strip
    checked = 0
    for st in steps():
        if st["surface"] != "overlay":
            continue
        assert st["page"] in pages, st["id"]
        names = _object_names(ROOT / f for f in PAGE_FILES[st["page"]])
        views = [st] + ([dict(st["naming"], page=st["page"])] if "naming" in st else [])
        for v in views:
            for alternatives in v["targets"]:
                for name in alternatives:
                    if name.startswith("nav-"):
                        assert name[4:] in pages, (st["id"], name)
                    elif name == "practiceCard":
                        assert 'objectName: "practiceCard"' in PRACTICE.read_text()
                    else:
                        assert name in names, f"stop {st['id']}: no objectName {name!r} on {st['page']}"
                    checked += 1
            if "scope" in v:
                assert v["scope"] == "agent-{agent}" and st["page"] == "agents", st["id"]
    assert checked >= 14


def test_nothing_on_a_permission_card_is_a_tour_target():
    """A tour that could light Allow would be a way to steer a click on a
    real card. The practice card is lit as a whole, and is a drawing."""
    real_card = scan(SETTINGS)
    start = real_card.src.index("// --- permission prompt")
    end = real_card.src.index("// --- settings: the sidebar and the page beside it")
    on_card = set(re.findall(r'\bobjectName:\s*"([^"]+)"', real_card.src[start:end]))
    targets = {n for st in steps() for alt in st["targets"] for n in alt}
    assert not on_card & targets
    assert "practiceDeny" not in targets


# --- the marker -------------------------------------------------------------------------

@needs_node
def test_marker_parsing():
    got = run_js("""
var cases = [
  '{"version":1,"status":"open","step":"listening","at":"x"}',
  '{"status":"ended","step":"later"}',
  '{"status":"done","step":"finished"}',
  '{"status":"skipped","step":"later"}',
  '{"status":"ended","step":"no-such-stop"}',
  '{"status":"ended","step":"__proto__"}',
  '{"status":"ended","step":7}',
  '{"status":["ended"],"step":"later"}',
  '[1,2]', 'null', '"ended"', '', 'not json {', '{}'
];
console.log(JSON.stringify(cases.map(parseMarker)))
""")
    first = "welcome"
    assert got == [
        {"status": "open", "step": "listening"},
        {"status": "ended", "step": "later"},
        {"status": "done", "step": "finished"},
        {"status": "", "step": "later"},
        {"status": "ended", "step": first},
        {"status": "ended", "step": first},
        {"status": "ended", "step": first},
        {"status": "", "step": "later"},
        {"status": "", "step": first},
        {"status": "", "step": first},
        {"status": "", "step": first},
        {"status": "", "step": first},
        {"status": "", "step": first},
        {"status": "", "step": first},
    ]


@needs_node
def test_marker_round_trip_and_resume():
    got = run_js("""
var m = marker("ended", "voice", "2026-12-06T10:00:00Z");
console.log(JSON.stringify({
  text: m,
  back: parseMarker(m),
  resume: [
    resumable({status: "ended", step: "voice"}),
    resumable({status: "open", step: "practice-card"}),
    resumable({status: "ended", step: "welcome"}),
    resumable({status: "ended", step: "finished"}),
    resumable({status: "done", step: "voice"}),
    resumable({status: "", step: "voice"}),
    resumable(null)
  ]
}))
""")
    assert json.loads(got["text"]) == {"version": 1, "status": "ended", "step": "voice", "at": "2026-12-06T10:00:00Z"}
    assert got["text"].endswith("\n")
    assert got["back"] == {"status": "ended", "step": "voice"}
    assert got["resume"] == [True, True, False, False, False, False, False]


@needs_node
def test_stepping_passes_over_surfaces_that_do_not_draw_yet():
    got = run_js("""
console.log(JSON.stringify([
  step(0, 1, ["overlay"]), step(7, -1, ["overlay"]), step(17, 1, ["overlay"]),
  step(0, -1, ["overlay"]), step(0, 1, ["overlay", "bar", "popup", "hud"])
]))
""")
    assert got == [7, 0, -1, -1, 1]


@needs_node
def test_recap_lists_what_was_shown_once_and_the_wake_only_when_heard():
    got = run_js("""
var all = {}; STEPS.forEach(function(s) { all[s.id] = true });
var vars = {name: "Claude", phrase: "hey claude"};
console.log(JSON.stringify({
  heard: recap(all, true, vars), unheard: recap(all, false, vars),
  some: recap({"your-agent": true, "permissions": true, "voice": true}, false, vars),
  none: recap({}, true, vars),
  fill: fill("{name} {phrase} {agent} {constructor} {__proto__}", vars)
}))
""")
    assert "You said “hey claude” and it heard" in got["heard"]
    assert not any("it heard" in line for line in got["unheard"])
    assert got["some"] == ["Your agent, and adding another", "Listening, Conversation, Voice, Chats"]
    assert got["none"] == []
    assert len(got["heard"]) == len(set(got["heard"]))
    assert got["fill"] == "Claude hey claude {agent} {constructor} {__proto__}"


# --- the keyboard and a screen reader (M29) ------------------------------------------

def test_the_card_takes_the_keyboard_and_says_what_it_is():
    sc = scan(MARK)
    src = sc.src
    for key in ("Qt.Key_Return", "Qt.Key_Enter", "Qt.Key_Right", "Qt.Key_Left", "Qt.Key_Escape"):
        assert key in src, key
    assert "coach.forceActiveFocus()" in src
    assert "onViewChanged:" in src and "takeFocus" in src
    card = src[src.index("  Card {\n    id: coach"):]
    assert "Accessible.name: mark.view ? String(mark.view.title" in card
    assert "Accessible.description: mark.view ? String(mark.view.body" in card
    # End tour on every stop but the last, whose button finishes it.
    end = card[card.index('objectName: "tourEnd"'):]
    assert 'visible: mark.advance !== "finish"' in end[:200]


def test_escape_anywhere_on_the_overlay_ends_the_tour_not_the_overlay():
    dismiss = scan(SETTINGS)
    src = dismiss.src
    body = src[src.index("  function dismiss() {"):src.index("  function hideCard() {")]
    assert body.index('mode === "permission"') < body.index("tourActive") < body.index("hideCard()")
    assert "tourEnd()" in body


def test_tour_texts_are_plain_text():
    """{name} is whatever the person typed as the agent's name."""
    for p in (MARK, PRACTICE):
        sc = scan(p)
        for m in re.finditer(r"(?<![\w.])Text\s*\{", sc.clean):
            body = sc.nocomment[m.end():sc.closes[m.end() - 1]]
            if re.search(r"\btext:\s*\"\\u\{", body):
                continue
            assert "textFormat: Text.PlainText" in body, f"{p.name}:{sc.lineno(m.start())}"


# --- the practice card is a drawing ---------------------------------------------------

def test_the_practice_card_reaches_nothing():
    """It never goes through cards.py or Desk.answer, has no nonce and runs
    no process: its buttons only move the tour on."""
    sc = scan(PRACTICE)
    for banned in ("Process", "agentvoice", "answer(", "permit", "nonce", "Desk", "request", "put("):
        assert banned not in sc.clean, banned
    handlers = re.findall(r"\bonClicked:\s*([^\n]+)", sc.nocomment)
    assert handlers and all(h.strip() == "practice.advance()" for h in handlers), handlers
    # In the mark, advancing is all it does.
    assert "onAdvance: mark.next()" in MARK.read_text()


def test_the_practice_card_says_practice_and_lights_deny():
    src = PRACTICE.read_text()
    buttons = re.findall(r"ActionButton \{(.*?)\n        \}", src, re.S)
    selected = [b for b in buttons if "selected: true" in b]
    assert len(selected) == 1 and 'text: "Deny"' in selected[0]
    practice = next(x for x in steps() if x["id"] == "practice-card")["practice"]
    assert practice["label"].startswith("Practice") and "not a real" in practice["label"]
    assert "Read the command" in next(x for x in steps() if x["id"] == "practice-card")["more"]


# --- nothing starts it but a click -----------------------------------------------------

def _qml_files():
    return [SETTINGS, ROOT / "Setup.qml", ROOT / "Chats.qml", ROOT / "Panel.qml", ROOT / "Hud.qml"] \
        + list((ROOT / "pages").glob("*.qml")) + list((ROOT / "ui").glob("*.qml"))


def test_the_tour_starts_only_from_a_click():
    """Setup's Done page offers it and starts nothing (decided 2026-12-06);
    About offers it and Resume. No timer, no load, no state change does."""
    callers = []
    for p in _qml_files():
        sc = scan(p)
        for m in re.finditer(r"\bstartTour\(", sc.clean):
            line = sc.nocomment[sc.nocomment.rfind("\n", 0, m.start()) + 1:m.start()]
            if p == SETTINGS and line.strip().startswith("function"):
                continue
            handler = None
            for brace in sc.enclosing(m.start()):
                h = sc.header(brace)
                if h.startswith("on"):
                    handler = h
                    break
            handler = handler or line.strip()
            callers.append((p.name, handler.split(":")[0].strip()))
    assert sorted(callers) == [("AboutPage.qml", "onClicked"), ("AboutPage.qml", "onClicked"),
                               ("Setup.qml", "onClicked")], callers


def test_the_tour_writes_no_setting_of_its_own():
    """Add one now is the Agents page's own addAgent(); everything else the
    tour does is look and light."""
    src = SETTINGS.read_text()
    section = src[src.index("// --- the tour (walkthrough plan, part 1)"):src.index("// --- settings search (master plan M28)")]
    assert "put(" not in section and "resetKey(" not in section
    assert "tourAddAgent()" in section
    assert "function onTourAddAgent() { page.addAgent() }" in (ROOT / "pages" / "AgentsPage.qml").read_text()
    for p in (MARK, PRACTICE, STEPS_JS):
        assert "put(" not in scan(p).clean if p.suffix == ".qml" else "put(" not in p.read_text()


def test_setup_done_page_offers_the_tour_and_keeps_explore():
    sc = scan(ROOT / "Setup.qml")
    src = sc.src
    done = src[src.index('objectName: "setupDone"'):src.index("// --- the way through, and the way out")]
    assert "Show me around" in done and "I'll explore" in done
    assert 'objectName: "setupTour"' in done and 'objectName: "setupExplore"' in done
    tour = done[done.index('objectName: "setupTour"'):]
    assert re.search(r'onClicked:\s*\{\s*setup\.s\.leaveSetup\("done"\)\s*setup\.s\.startTour\("welcome"\)', tour)


def test_about_offers_the_tour_and_resume():
    src = (ROOT / "pages" / "AboutPage.qml").read_text()
    assert 'objectName: "takeTour"' in src and 'objectName: "resumeTour"' in src
    assert "visible: page.s.tourResumable" in src


# --- where the keyboard goes (found in review of W1) ------------------------------------

def test_the_keyboard_comes_back_when_the_tour_hides():
    """Hidden with the keyboard on its card, the tour left nothing holding
    it: a second Esc did nothing, and a real permission card arriving
    mid-tour could not be denied with Esc."""
    src = SETTINGS.read_text()
    mark = src[src.index("    TourMark {"):]
    assert "onVisibleChanged: if (!visible && root.opened) card.forceActiveFocus()" in mark


def test_a_real_card_pauses_the_tour_and_a_lock_still_ends_it():
    src = SETTINGS.read_text()
    hide = src[src.index("  function hideCard() {"):]
    hide = hide[:hide.index("\n  }\n")]
    assert 'mode === "permission" && tourActive && opened && vState !== "locked"' in hide
    assert hide.index("tourShow(tourIndex)") < hide.index("shell.hide")


def test_the_card_keys_reach_from_the_practice_card_and_focus_returns_to_the_card():
    src = MARK.read_text()
    assert src.count("Keys.onPressed: function(e) { mark.cardKey(e) }") == 2
    keep = src[src.index("  function keepFocus() {"):]
    keep = keep[:keep.index("\n  }\n")]
    # Back to the card, where Enter is Next -- not to End tour.
    assert "coach.forceActiveFocus()" in keep and "chain[0]" not in keep


def test_saving_a_lit_field_does_not_take_its_focus():
    """The card's text holds the agent's name, so saving the Name field
    rebuilds `view`; only a new stop takes the keyboard."""
    src = MARK.read_text()
    assert "onViewChanged: Qt.callLater(place)" in src
    assert re.search(r"onStopKeyChanged:[^\n]*takeFocus", src)
    assert "stopKey: root.tourActive ? root.tourIndex" in SETTINGS.read_text()


def test_add_one_now_missing_says_why():
    src = SETTINGS.read_text()
    assert 'st.id === "add-agent" && !tourCanAdd' in src and "the most there can be" in src
