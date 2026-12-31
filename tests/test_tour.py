"""The tour (walkthrough plan, part 1, milestones W1 and W2).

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
from test_agents_page import function_source, run_js as run_qml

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


def test_four_stops_on_the_agents_page_and_add_one_now_names_the_new_agent():
    on_agents = [x for x in steps() if x.get("page") == "agents"]
    assert [x["id"] for x in on_agents] == ["your-agent", "permissions", "add-agent", "agent-details"]
    # Setup, then (after the new agent is named) who it is.
    assert [x.get("tab") for x in on_agents] == ["setup", "setup", None, "personality"]
    naming = on_agents[2]["naming"]
    # The naming half lights the *new* agent's card, not the main one's.
    assert naming["scope"] == "agent-{agent}" and naming["targets"] == [["agentIdentity"]]


def test_the_settings_are_walked_a_page_at_a_time():
    walked = [x["page"] for x in steps()[8:16]]
    assert walked == ["agents", "agents", "agents", "agents", "listening", "conversation", "voice", "chats"]


def _object_names(paths) -> set[str]:
    names = set()
    for p in paths:
        # `objectName: designated ? "hudStop" : ""` too: a readout card
        # answers to the tour's names only when it is the one they mean.
        names.update(re.findall(r'\bobjectName:\s*(?:[\w.]+\s*\?\s*)?"([^"]+)"', p.read_text()))
    return names


# Where each overlay page's controls are written: the page's own file, plus
# what it is built from. The sidebar is on every page.
PAGE_FILES = {
    "overview": ["pages/OverviewPage.qml"],
    "agents": ["pages/AgentsPage.qml", "pages/AgentSetupTab.qml"],
    "listening": ["pages/ListeningPage.qml"],
    "conversation": ["pages/ConversationPage.qml"],
    "voice": ["pages/VoicePage.qml"],
    "chats": ["pages/ChatsPage.qml", "Chats.qml"],
}
PANEL = ROOT / "Panel.qml"
HUD = ROOT / "Hud.qml"
CARD = ROOT / "ui" / "HudCard.qml"
LAYER = ROOT / "ui" / "TourLayer.qml"
# Where the widget's surfaces have their controls: the bar icon and the
# popup are Panel.qml, the readout is Hud.qml.
WIDGET_FILES = {"bar": [PANEL], "popup": [PANEL], "hud": [HUD, CARD]}


def test_the_overlay_hands_the_widgets_stops_over_only_when_the_widget_is_on_a_bar():
    """With the widget on no bar nothing would take stops 2 to 7 up, and
    the tour would close the overlay and vanish."""
    src = SETTINGS.read_text()
    assert 'property var tourDrawn: store.onBar ? ["overlay", "bar", "popup", "hud"] : ["overlay"]' in src
    store = (ROOT / "ui" / "SettingsStore.qml").read_text()
    assert "readonly property bool onBar: loaded && !!cfg && cfg.id === widgetId" in store


def test_every_stop_the_widget_draws_lights_a_control_that_exists():
    checked = 0
    for st in steps():
        if st["surface"] == "overlay":
            continue
        names = _object_names(WIDGET_FILES[st["surface"]])
        for alternatives in st["targets"]:
            for name in alternatives:
                assert name in names, f"stop {st['id']}: no objectName {name!r} on the {st['surface']}"
                checked += 1
    assert checked == 9
    # The readout is in a window of its own: the layer finds each lit part
    # through Hud.tourItem, which has to know every name a stop uses.
    hud_names = {n for st in steps() if st["surface"] == "hud" for alt in st["targets"] for n in alt}
    item = scan(HUD).src
    item = item[item.index("  function tourItem(name) {"):]
    item = item[:item.index("\n  }\n")]
    for n in hud_names:
        assert f'name === "{n}"' in item, n


def test_every_stop_the_overlay_draws_lights_a_control_that_exists():
    """A stop whose control was renamed would light nothing and say so; this
    makes it fail here first. Every alternative counts, since the wake
    threshold is a different control for each engine."""
    pages = re.findall(r'\{ id: "(\w+)",\s+label:', SETTINGS.read_text())
    sidebar = scan(ROOT / "ui" / "SidebarNav.qml").src
    assert 'objectName: "nav-" + modelData.id' in sidebar
    agent_strip = (ROOT / "pages" / "AgentsPage.qml").read_text()
    assert 'objectName: "agent-" + page.target' in agent_strip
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
console.log(JSON.stringify(cases.map(function(c) {
  var m = parseMarker(c); return {status: m.status, step: m.step} })))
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
    assert json.loads(got["text"]) == {"version": 1, "status": "ended", "step": "voice",
                                       "at": "2026-12-06T10:00:00Z", "seen": [], "heard": False}
    assert got["text"].endswith("\n")
    assert got["back"] == {"status": "ended", "step": "voice", "at": 1796551200000, "seen": [], "heard": False}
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
    assert 'Accessible.name: !mark.view ? "" : String(mark.view.title' in card
    assert "Accessible.description: mark.spoken" in card
    spoken = src[src.index("readonly property string spoken:"):]
    spoken = spoken[:spoken.index("\n  }\n")]
    for part in ("view.body", "view.legend", "view.compare", "view.quote", "checks", "view.action"):
        assert part in spoken, part
    # End tour on every stop but the last, whose button finishes it.
    end = card[card.index('objectName: "tourEnd"'):]
    assert 'visible: mark.advance !== "finish"' in end[:200]


def test_escape_anywhere_on_the_overlay_ends_the_tour_not_the_overlay():
    dismiss = scan(SETTINGS)
    src = dismiss.src
    body = src[src.index("  function dismiss() {"):src.index("  function hideCard() {")]
    assert body.index('mode === "permission"') < body.index("tourActive") < body.index("hideCard()")
    assert "tourEnd()" in body


@needs_node
def test_escape_in_the_tour_and_on_a_failed_card_over_it():
    """Driven: on the tour's page Esc ends the tour alone; on a card whose
    answer failed it closes the card, which brings the tour back."""
    body = function_source(SETTINGS, "dismiss")
    got = run_qml(f"""
var mode = "settings", tourActive = true, answered = false, request = {{}}, cardExpired = false,
    answerFailed = false, answerFor = "a", calls = [];
function tourEnd() {{ calls.push("tourEnd") }} function hideCard() {{ calls.push("hideCard") }}
function nextCard(id) {{ calls.push("next " + id) }} function answer() {{}} function closeExpired() {{}}
{body}
dismiss();
var onPage = calls.splice(0);
mode = "permission"; answered = true; request = {{id: "a"}}; answerFailed = true;
dismiss();
console.log(JSON.stringify([onPage, calls]));
""")
    assert got == [["tourEnd"], ["hideCard", "next a"]]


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
    About offers it and Resume; so does the Overview's reminder (W3), one
    card that either starts or resumes. No timer, no load, no state change does.
    Saying "show me around" (W3) is the one other way in, and it comes
    through tourTakeBack as a summons, not through startTour
    (test_tour_command.py)."""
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
                               ("OverviewPage.qml", "onClicked"), ("OverviewPage.qml", "onClicked"),
                               ("Settings.qml", "onTour"),
                               ("Setup.qml", "onClicked")], callers
    # Settings' onTour is the Guide's summary card (W5): its "Take the
    # click-through tour" link, a TextLink the person activates.
    assert "onActivated: summary.tour()" in (ROOT / "ui" / "GuideSummary.qml").read_text()


def test_the_tour_writes_no_setting_of_its_own():
    """Add one now is the Agents page's own addAgent(); everything else the
    tour does is look and light."""
    src = SETTINGS.read_text()
    section = src[src.index("// --- the tour (walkthrough plan, part 1)"):src.index("// --- settings search (master plan M28)")]
    # The one write in it is the Guide's Apply on an offer (W5), held by
    # test_tour_mcp: checked again, and only on the person's click.
    apply = section[section.index("  function guideApply() {"):section.index("  function guideDismiss() {")]
    section = section.replace(apply, "")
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


# --- W2: the bar, the popup and the readout ------------------------------------------

def _section(path: Path, start: str, end: str) -> str:
    src = path.read_text()
    return src[src.index(start):src.index(end)]


PANEL_TOUR = ("// --- the tour's stops on the bar, the popup and the readout (W2)",
              "// --- what the popup adds")


def test_each_surface_draws_only_its_own_stops():
    """Two surfaces drawing one stop would put two cards up and race on the
    marker; a stop drawn by none would strand the tour with every window
    shut."""
    panel = _section(PANEL, *PANEL_TOUR)
    assert 'readonly property var tourSurfaces: ["bar", "popup", "hud"]' in panel
    # The popup's mark only on popup stops, the layer only on the bar's and
    # the readout's, the readout held up only on its own.
    assert 'visible: voice.tourSurface === "popup" && voice.opened' in panel
    assert 'shown: voice.tourSurface === "bar" || voice.tourSurface === "hud"' in panel
    assert 'tour: voice.tourSurface === "hud" ? voice.tourStep.id : ""' in PANEL.read_text()
    # An overlay stop is handed back, never drawn here.
    go = panel[panel.index("  function tourGo(j) {"):]
    go = go[:go.index("\n  }\n")]
    assert 'if (st.surface !== "overlay") { voice.tourShow(j); return }' in go
    assert "voice.summon(" in go and go.index("voice.tourIndex = -1") < go.index("voice.summon(")
    # And the overlay hands the widget's over, and takes back only its own.
    settings = SETTINGS.read_text()
    show = settings[settings.index("  function tourShow(i) {"):]
    show = show[:show.index("\n  }\n")]
    assert 'if (st.surface !== "overlay") { tourHandOff(st.id); return }' in show
    back = settings[settings.index("  function tourTakeBack(id, seen, heard) {"):]
    back = back[:back.index("\n  }\n")]
    assert 'TourSteps.STEPS[i].surface !== "overlay") return false' in back
    # Handing over is not ending: the overlay closing after it must not
    # write "ended" over the stop it just handed on.
    off = settings[settings.index("  function tourHandOff(id) {"):]
    off = off[:off.index("\n  }\n")]
    assert off.index('saveTour("open", id)') < off.index("tourActive = false") < off.index("hideCard()")
    assert "onOpenedChanged: if (!opened) { tourEnd(); guideHide() }" in settings
    assert "if (!tourActive) return" in settings[settings.index("  function tourEnd() {"):][:200]


def test_the_widget_takes_up_only_a_stop_handed_to_it_just_now():
    """A shell restarted mid-tour leaves the marker "open"; at the next
    login the tour must not draw itself over the desktop."""
    panel = _section(PANEL, *PANEL_TOUR)
    read = panel[panel.index("  function tourRead(m) {"):]
    read = read[:read.index("\n  }\n")]
    assert "TourSteps.fresh(m, Date.now())" in read
    # Only the widget readouts go to, with several bars.
    assert "voice.readoutScreen()" in read
    # Nothing else starts it: the marker, and its own stepping.
    callers = []
    for m in re.finditer(r"voice\.tourShow\(", panel):
        fn = panel[:m.start()].rindex("  function ")
        callers.append(panel[fn:panel.index("(", fn)].split()[-1])
    assert sorted(callers) == ["tourGo", "tourRead"], callers
    assert "startTour" not in panel


@needs_node
def test_a_marker_is_fresh_only_just_after_it_was_written():
    got = run_js("""
var now = Date.parse("2026-12-06T10:00:00Z");
function at(ms, status) {
  return parseMarker(marker(status || "open", "bar-icon", new Date(now + ms).toISOString(), [], false));
}
console.log(JSON.stringify([
  fresh(at(-1000), now), fresh(at(-29000), now), fresh(at(-31000), now),
  fresh(at(-1000, "ended"), now), fresh(at(-1000, "done"), now),
  fresh(at(60000), now), fresh(parseMarker('{"status":"open","step":"mute"}'), now),
  fresh(parseMarker('{"status":"open","step":"mute","at":"nonsense"}'), now),
  fresh(null, now)
]))
""")
    assert got == [True, True, False, False, False, False, False, False, False]


@needs_node
def test_what_was_seen_travels_with_the_tour_and_nothing_else_does():
    got = run_js("""
var m = parseMarker(marker("open", "practice-card", "2026-12-06T10:00:00Z",
                           ["welcome", "bar-icon", "bar-icon", "nope", 7, "__proto__", "mute"], true));
var odd = parseMarker('{"status":"open","step":"mute","seen":"welcome","heard":"yes"}');
console.log(JSON.stringify({ m: m, odd: odd,
  ids: seenIds(seenMap(["mute", "welcome", "nope"])),
  proto: seenIds({"__proto__": true, "constructor": true}) }))
""")
    assert got["m"]["seen"] == ["welcome", "bar-icon", "mute"] and got["m"]["heard"] is True
    assert got["odd"]["seen"] == [] and got["odd"]["heard"] is False
    assert got["ids"] == ["welcome", "mute"]
    assert got["proto"] == []


@needs_node
def test_filling_a_stop_fills_its_lists_and_leaves_the_list_alone():
    got = run_js("""
var vars = {name: "Claude", phrase: "hey claude"};
var st = STEPS[indexOf("try-it")];
var two = STEPS[indexOf("bar-icon")];
var f = filled(st, vars), g = filled(two, vars);
console.log(JSON.stringify({ quote: f.quote, legend: g.legend, after: STEPS[indexOf("try-it")].quote }))
""")
    assert got["quote"] == ["“", "hey claude", ", what time is it?”"]
    assert "lit: waiting for “hey claude”" in [row[1] for row in got["legend"]]
    assert got["after"] == ["“", "{phrase}", ", what time is it?”"]


@needs_node
def test_the_wake_step_says_why_a_wake_cannot_come():
    """Stop 6 waits for a real wake. A service that is off, a microphone
    that is muted or lent, or a locked screen would leave it waiting for
    good: each says which, and Skip is on the card from the start."""
    got = run_js("""
var cases = [
  {service: true, state: "listening", muted: false},
  {service: false, state: "listening", muted: false},
  {service: true, state: "off", muted: false},
  {service: true, state: "listening", muted: true},
  {service: true, state: "yielded", muted: false},
  {service: true, state: "locked", muted: false},
  {}, null
];
console.log(JSON.stringify(cases.map(function(c) { return {checks: wakeChecks(c), ready: wakeReady(c)} })))
""")
    ok, off, released, muted, lent, locked, empty, none = got
    assert ok["ready"] and [c["text"] for c in ok["checks"]] == ["Service running", "Microphone open"]
    assert not off["ready"] and "service is off" in off["checks"][0]["text"] and len(off["checks"]) == 1
    assert not released["ready"] and "muted" in released["checks"][1]["text"]
    assert not muted["ready"] and "muted" in muted["checks"][1]["text"]
    assert not lent["ready"] and "Another app" in lent["checks"][1]["text"]
    assert not locked["ready"] and "locked" in locked["checks"][1]["text"]
    assert not empty["ready"] and not none["ready"]
    # Skip, whatever the checks say: the card's main button on a stop that
    # waits for something is Skip, and it is never hidden.
    st = next(x for x in steps() if x["id"] == "try-it")
    assert st["advance"] == "event"
    mark = MARK.read_text()
    assert ': advance === "event" ? "Skip this one"' in mark
    nxt = mark[mark.index('objectName: "tourNext"'):][:400]
    assert 'visible: !mark.guide && mark.advance !== "click"' in nxt
    # The widget feeds it the live state, and moves on by itself on a wake.
    panel = _section(PANEL, *PANEL_TOUR)
    assert "TourSteps.wakeChecks({ service: voice.serviceActive, state: voice.vState, muted: voice.micOff })" in panel
    changed = panel[panel.index("  onVStateChanged: {"):]
    changed = changed[:changed.index("\n  }\n")]
    assert 'voice.vState === "locked") voice.tourEnd()' in changed
    assert 'voice.vState === "capture" && voice.tourStep.id === "try-it"' in changed
    assert changed.index("voice.tourHeard = true") < changed.index("voice.tourNext()")


def test_stop_two_moves_on_when_the_icon_opens_the_popup():
    """"Click it" is done for real: the hole is cut out of the layer's
    input region, so the click lands on the bar. Enter does what the click
    does."""
    panel = _section(PANEL, *PANEL_TOUR)
    assert 'if (voice.tourStep && voice.tourStep.advance === "click") voice.open()' in panel
    opened = panel[panel.index("  function tourOpened() {"):]
    opened = opened[:opened.index("\n  }\n")]
    assert 'voice.opened && voice.tourStep.id === "bar-icon") voice.tourNext()' in opened
    # The popup shut during its own stops is the person leaving.
    assert '!voice.opened && voice.tourSurface === "popup") voice.tourEnd()' in opened
    assert "voice.tourOpened()" in PANEL.read_text()
    layer = LAYER.read_text()
    assert "intersection: Intersection.Subtract" in layer
    assert "WlrKeyboardFocus.Exclusive" in layer and "WlrKeyboardFocus.OnDemand" in layer
    assert "WlrKeyboardFocus.None" in layer


def test_the_widgets_stops_write_no_setting():
    """The bar icon, Mute, the switch and Stop are lit; whether to touch
    them is the person's. The tour itself switches nothing."""
    panel = _section(PANEL, *PANEL_TOUR)
    for banned in ("store.set(", "toggleService(", "toggleMic(", "toggleOpenMic(", "stopTurn(",
                   "sendTyped(", '"bar", "set"', "interrupt"):
        assert banned not in panel, banned
    # Its one process makes the state folder; the summons carries stop ids
    # and nothing a person typed (argv is readable by every local account).
    # Since W5 a second runs `agentvoice guide end`, fixed words, from End guide.
    assert panel.count("Process {") == 2 and '"mkdir", "-p"' in panel
    assert 'Process { id: guideEnder; command: ["agentvoice", "guide", "end"] }' in panel
    summon = panel[panel.index("voice.summon({"):]
    summon = summon[:summon.index("\n")]
    assert summon == ('voice.summon({ page: String(st.page || "overview"), tour: st.id, '
                      'seen: seen, heard: voice.tourHeard })')


def test_the_readouts_stop_only_stops_and_never_takes_the_keyboard():
    hud = scan(HUD).src
    card = scan(CARD).src
    stop = card[card.index('objectName: card.designated ? "hudStop" : ""'):]
    stop = stop[:stop.index("\n          }\n")]
    assert "onClicked: card.pressStop()" in stop
    # Stop stops: the one readout's turn, or (multi-agent M5) that card's
    # agent alone -- and only while there is something to stop.
    press = card[card.index("function pressStop()"):]
    press = press[:press.index("\n  }")]
    assert "if (!card.stoppable) return" in press
    assert "card.stopAgent(card.agentId)" in press and "card.stopTurn()" in press
    assert "signal stopTurn()" in hud and "signal stopTurn()" in card
    assert hud.count("onStopTurn: hud.stopTurn()") == 1, "the one readout"
    assert hud.count("onStopAgent: function(agentId) { hud.stopAgent(agentId) }") == 1, "each card"
    assert "WlrLayershell.keyboardFocus: WlrKeyboardFocus.None" in hud
    assert "onStopTurn: voice.stopTurn()" in PANEL.read_text()
    assert "stoppable: voice.vTurnRunning" in PANEL.read_text()


def test_a_preview_never_summons_the_real_overlay():
    """The widget hands stops back through omarchy-shell; a preview of the
    popup's tour would otherwise open the real overlay over the desktop."""
    sh = (ROOT / "bench" / "preview" / "preview.sh").read_text()
    stub = sh[sh.index('cat > "$tmp/bin/omarchy-shell" <<STUB'):][:200]
    assert "omarchy-shell %s" in stub and "exit 0" in stub
