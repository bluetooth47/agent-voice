"""Walkthrough plan W3: the main agent named after its program, the wake
phrase following only where it was measured, and the Overview's reminder
to take the tour.

ui/DefaultName.js decides what finishing setup writes, and
Settings.nameMainAgent() is the one place that writes it. TourSteps.js
decides what the Overview's tour reminder says.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
NAMING_JS = ROOT / "ui" / "DefaultName.js"
STEPS_JS = ROOT / "ui" / "TourSteps.js"
SETTINGS = ROOT / "Settings.qml"
SETUP = ROOT / "Setup.qml"
OVERVIEW = ROOT / "pages" / "OverviewPage.qml"
FINDINGS = ROOT / "bench" / "FINDINGS.md"

NODE = shutil.which("node")
needs_node = pytest.mark.skipif(NODE is None, reason="node is not installed, so the .js cannot be run")


def run_js(path: Path, calls: str):
    src = path.read_text().replace(".pragma library", "", 1)
    out = subprocess.run([NODE], input=src + "\n" + calls, capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def phrase_follows() -> list[str]:
    body = NAMING_JS.read_text().split("// BEGIN PHRASE_FOLLOWS", 1)[1].split("// END PHRASE_FOLLOWS", 1)[0]
    body = body.strip()
    assert body.startswith("var PHRASE_FOLLOWS = ") and body.endswith(";")
    return json.loads(body[len("var PHRASE_FOLLOWS = "):-1])


# --- the name -------------------------------------------------------------------------

@needs_node
def test_each_program_gives_the_plans_name():
    got = run_js(NAMING_JS, """
var out = {}
for (var p of ["claude", "codex", "gemini", "copilot", "agy"]) out[p] = defaults({program: p}).mainName
console.log(JSON.stringify(out))
""")
    assert got == {"claude": "Claude", "codex": "Codex", "gemini": "Gemini",
                   "copilot": "Copilot", "agy": "Antigravity"}


@needs_node
def test_omarchys_default_agent_when_no_program_is_chosen():
    got = run_js(NAMING_JS, """
console.log(JSON.stringify([
  defaults({program: "", defaultAgent: "codex"}).mainName,
  defaults({program: "gemini", defaultAgent: "codex"}).mainName,
  defaults({program: "", defaultAgent: ""}),
  defaults({program: "", defaultAgent: "opencode"}),
  defaults({program: "endpoint"}),
  defaults({program: "claude", endpoint: true})
]))
""")
    assert got == ["Codex", "Gemini", {}, {}, {}, {}]


@needs_node
def test_a_typed_name_is_never_replaced_and_takes_the_phrase_with_it():
    """A person who named the agent named it: neither the name nor the phrase
    follows the program after that."""
    got = run_js(NAMING_JS, """
PHRASE_FOLLOWS = ["claude"]
console.log(JSON.stringify([
  defaults({program: "claude", nameSet: true}),
  defaults({program: "claude", nameSet: true, phraseSet: false})
]))
""")
    assert got == [{}, {}]


@needs_node
def test_the_phrase_follows_only_where_measured_and_only_from_the_default():
    got = run_js(NAMING_JS, """
PHRASE_FOLLOWS = ["claude"]
console.log(JSON.stringify([
  defaults({program: "claude"}),
  defaults({program: "claude", phraseSet: true}),
  defaults({program: "codex"}),
  defaults({program: "agy"})
]))
""")
    assert got == [{"mainName": "Claude", "phrase": "hey claude"},
                   {"mainName": "Claude"},
                   {"mainName": "Codex"},
                   {"mainName": "Antigravity"}]


def test_the_phrase_list_is_what_findings_measured():
    """FINDINGS §61 is the measurement; its verdict table decides. A name
    that is not written down there as passing keeps "hey computer"."""
    text = FINDINGS.read_text()
    assert "## 61. " in text, "the measurement is written in FINDINGS"
    section = text.split("## 61. ", 1)[1].split("\n## ", 1)[0]
    rows = re.findall(r"^\| (\w+)\s+\|.*\|\s+([^|]+?)\s+\|$", section, re.M)
    assert {n for n, _ in rows} >= {"claude", "codex", "gemini", "copilot", "antigravity"}
    passed = {n for n, phrase in rows if phrase == f"**hey {n}**"}
    program = {"claude": "claude", "codex": "codex", "gemini": "gemini", "copilot": "copilot"}
    assert {program[n] for n in passed} == set(phrase_follows())
    assert "agy" not in phrase_follows(), "antigravity is in neither engine's lexicon"


def test_written_only_as_setup_finishes():
    """Reaching Done, or leaving from it, and nowhere else: so changing the
    program later never renames anybody."""
    src = SETTINGS.read_text()
    calls = [m.start() for m in re.finditer(r"\bnameMainAgent\(\)", src)]
    assert len(calls) == 3                          # the function and its two callers
    go = src[src.index("  function setupGo(step) {"):src.index("  function leaveSetup(status) {")]
    assert 'if (step === "done") nameMainAgent()' in go
    leave = src[src.index("  function leaveSetup(status) {"):src.index("  function nameMainAgent() {")]
    assert 'if (status === "done") nameMainAgent()' in leave
    for p in [SETUP, *(ROOT / "pages").glob("*.qml"), ROOT / "Panel.qml"]:
        assert "nameMainAgent" not in p.read_text(), p.name
    fn = src[src.index("  function nameMainAgent() {"):]
    fn = fn[:fn.index("\n  }\n")]
    assert fn.count("put(") == 2 and "mainDefaults" in fn
    defaults = src[src.index("  readonly property var mainDefaults:"):src.index("  function nameMainAgent() {")]
    assert 'nameSet: changed("mainName")' in defaults and 'phraseSet: changed("phrase")' in defaults
    assert "endpoint: usingEndpoint" in defaults


def test_setups_name_field_says_what_is_coming():
    src = SETUP.read_text()
    assert "setup.s.mainDefaults.mainName ||" in src
    assert "it is named \" + setup.s.mainDefaults.mainName + \" when setup finishes." in src


# --- the Overview's reminder ----------------------------------------------------------

@needs_node
def test_the_reminder_says_start_resume_or_nothing():
    got = run_js(STEPS_JS, """
var now = Date.parse("2026-12-06T10:00:00Z")
var old = now - 600000
console.log(JSON.stringify([
  reminder(parseMarker(""), now),
  reminder({status: "ended", step: "voice", at: old}, now),
  reminder({status: "ended", step: "welcome", at: old}, now),
  reminder({status: "open", step: "listening", at: old}, now),
  reminder({status: "open", step: "mute", at: now - 1000}, now),
  reminder({status: "done", step: "finished", at: old}, now),
  reminder({status: "dismissed", step: "voice", at: old}, now),
  reminder({status: "dismissed", step: "welcome", at: old}, now),
  reminder(null, now)
]))
""")
    assert got == ["start", "resume", "start", "resume", "", "", "", "", "start"]


@needs_node
def test_not_now_ends_the_reminding_and_keeps_the_resume():
    got = run_js(STEPS_JS, """
var m = parseMarker(marker("dismissed", "voice", "2026-12-06T10:00:00Z"))
console.log(JSON.stringify({status: m.status, resume: resumable(m), remind: reminder(m, Date.now())}))
""")
    assert got == {"status": "dismissed", "resume": True, "remind": ""}


def test_the_reminder_waits_for_setup_and_for_the_marker():
    src = SETTINGS.read_text()
    rule = src[src.index("  readonly property string tourReminder:"):src.index("  function dismissTour()")]
    for cond in ("tourMarkerRead", "setupMarkerRead", "!tourActive", "!setupUnfinished", "!setupFresh",
                 "TourSteps.reminder(tourMarker, Date.now())"):
        assert cond in rule, cond
    assert 'function dismissTour() { saveTour("dismissed", tourMarker.step) }' in src
    assert src.count("root.tourMarkerRead = true") == 2


def test_the_overview_card_starts_only_on_a_click():
    src = OVERVIEW.read_text()
    row = src[src.index('objectName: "tourReminder"'):]
    row = row[:row.index("\n  }\n")]
    assert 'visible: page.s.tourReminder !== ""' in row
    assert 'onClicked: page.s.dismissTour()' in row
    assert row.count("startTour(") == 2 and row.count("onClicked:") == 2
    assert "Not now" in row


def test_overview_service_labels_do_not_take_the_width_they_measure():
    src = OVERVIEW.read_text()
    for label in ("serviceName", "serviceState"):
        block = src.split(f"id: {label}\n", 1)[1].split("\n        }", 1)[0]
        assert "width: parent.width" not in block
        assert "x: head.side ? serviceWords.width - width : 0" in block
