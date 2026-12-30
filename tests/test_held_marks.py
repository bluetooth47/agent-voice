"""The marks on a control whose setting waits for the person ("hold and show"):
ui/HeldLine.qml's words, the Crew map's links, and that each page that can hold
one has the line. What is held is daemon/hold.py's to say (test_hold.py)."""
from __future__ import annotations

import json
import re

import held_report
import held_settings
from qml_scan import ROOT
from test_agents_page import function_source, needs_node, run_js

LINE = ROOT / "ui" / "HeldLine.qml"
CREW = ROOT / "pages" / "CrewMapPage.qml"
CASES = json.loads((ROOT / "tests" / "fixtures" / "app-agents" / "v2" / "hold.json").read_text())
CASES = CASES.get("cases", CASES)


def waits_js(held, ids):
    return run_js(f"var held = {json.dumps(held)};\n{function_source(LINE, 'waits')}\n{function_source(LINE, 'first')}\n"
                  f"console.log(JSON.stringify({json.dumps(ids)}.map(waits).concat([first({json.dumps(ids[0])}, 'Its hint.')])));")


@needs_node
def test_a_control_says_what_counts_until_it_is_confirmed_and_no_other_does():
    got = waits_js(CASES["burst"], [["level:wren"], ["field:wren:projectDir"], ["level:wr"], ["level:sora"], ["field:wren"]])
    assert got[0] == "⚠  This doesn't count yet. Until you confirm it: Ask first on Claude Code."
    assert got[1].endswith("Until you confirm it: none.")
    assert got[2:5] == ["", "", ""]
    assert got[5] == got[0] + "\nIts hint."
    # The same before anything is confirmed: no control reads as if it counted.
    assert waits_js(CASES["first"], [["level:juno"]])[0].endswith("Until you confirm it: Ask first on Codex.")
    # The main agent's level on another program is not this one's.
    main = {"state": "ok", "changes": [{"id": "level:main:codex", "was": "Ask first on Codex"}]}
    assert waits_js(main, [["level:main:claude"]]) == ["", "Its hint."]
    assert waits_js(main, [["level:main:codex"]])[0].endswith("Ask first on Codex.")
    assert run_js(f"var held = {json.dumps(main)};\n{function_source(LINE, 'waits')}\n{function_source(LINE, 'first')}\n"
                  "console.log(JSON.stringify(first(['level:main:codex'], 'Nothing is asked.', true)))").endswith(".\nOnce you do: Nothing is asked.")


@needs_node
def test_a_held_link_carries_only_what_was_confirmed():
    words = json.loads(run_js_words())
    assert words == held_report._ABILITY           # the report's words are read back here
    link = {"from": "a", "to": "b", "allow": ["ask", "delegate", "message"], "askFirst": False}
    was = held_report._link({"allow": ["ask", "message"], "askFirst": True})
    got = run_js(f"""
var page = {{ heldLinks: {{}}, abilityWords: {json.dumps(words)} }}, L = {json.dumps(link)};
{function_source(CREW, "countingLink")}
var out = [countingLink(L), countingLink(null)];
["a>b", "b>a"].forEach(function(k) {{ [{json.dumps(was)}, "none", "nothing"].forEach(function(w) {{
  page.heldLinks = {{}}; page.heldLinks[k] = w; out.push(countingLink(L).allow) }}) }});
page.heldLinks = {{ "a>b": {json.dumps(was)} }}; out.push([countingLink(L).askFirst, L.askFirst, L.allow.length]);
console.log(JSON.stringify(out));
""")
    whole = link["allow"]
    assert got == [link, None, ["ask", "message"], [], [], whole, whole, whole, [True, False, 3]]
    src = CREW.read_text()
    # What it can do now goes by that everywhere it is worked out.
    assert "allowOn(countingLink(linkOf(from, to)), from, to, page.quarantine.concat(page.heldApart)" in src


@needs_node
def test_an_agents_field_counts_as_the_report_says_and_an_unconfirmed_agent_as_the_least():
    src = CREW.read_text()
    words = run_js("console.log(JSON.stringify(" + re.search(r"fieldWords: \((\{.*?\})\)\n  readonly", src, re.S).group(1) + "))")
    for field in ("collaboration", "chatSearch"):
        assert words[field] == {said: value for value, said in held_report._FIELD_VALUE[field].items()}, field
    assert words["acceptsWork"] == {held_report.OFF: False, held_report.ON: True}
    got = run_js(f"""
var page = {{ fieldWords: {json.dumps(words)}, leastOf: {{ collaboration: "off", chatSearch: "off", acceptsWork: false }},
  heldFields: {{ "sora:collaboration": "asks you first", "sora:chatSearch": "a word from later", "kit": "", "kit:chatSearch": "its own" }} }};
{function_source(CREW, "countsAs")}
console.log(JSON.stringify([countsAs("sora", "collaboration", "allow"), countsAs("sora", "chatSearch", "all"), countsAs("sora", "acceptsWork", true),
  countsAs("kit", "collaboration", "allow"), countsAs("kit", "acceptsWork", true), countsAs("theo", "chatSearch", "all"), countsAs("kit", "chatSearch", "all")]));
""")
    assert got == ["ask", "off", True, "off", False, "all", "off"]
    # The glance, the words of a link and who can reach whom all go by it.
    for fn in ("levelOf", "handsOn", "takesWork", "carriedNow", "searches"):
        assert "countsAs(" in function_source(CREW, fn), fn


def run_js_words() -> str:
    m = re.search(r"abilityWords: \((\{[^}]*\})\)", CREW.read_text())
    return json.dumps(run_js(f"console.log(JSON.stringify({m.group(1)}))"))


def test_every_page_with_a_setting_that_can_be_held_has_the_line():
    """Each kind the daemon holds is named by a line on the page that sets it;
    the approvals have the list itself, on their own page."""
    named = set()
    for p in sorted((ROOT / "pages").glob("*.qml")):
        for m in re.finditer(r"(?<!App)HeldLine \{\n(.*?)\n\s*\}", p.read_text(), re.S):
            named |= set(re.findall(r'"([a-zA-Z]+)"', re.search(r"kinds: \[([^\]]*)\]", m.group(1)).group(1)))
    fields = set(held_settings._FIELD)
    assert {"level", "link", "quarantine", "tool", "skill", "never", "communal"} <= named
    assert "HeldLine { s: page.s; overall: true }" in (ROOT / "pages" / "OverviewPage.qml").read_text()
    assert fields - named == set(), fields - named


@needs_node
def test_an_approval_of_other_files_leads_to_its_card_and_not_to_a_warning():
    """held_report's `files` row cannot be confirmed either, but it has no
    warning to read: only the card can approve the files there are now."""
    text = (ROOT / "ui" / "HeldList.qml").read_text()

    def shown(name, row):
        rule = re.search(rf'objectName: "{name}:" \+ group\.g\.who\n\s*(?://.*\n\s*)?visible: (.*)', text).group(1)
        return run_js(f"var group = {{ g: {{ rows: [{json.dumps(row)}] }} }};\nconsole.log(JSON.stringify({rule}));")
    other = {"id": "app:x", "kind": "files", "confirm": False}
    anyway = {"id": "app:x", "kind": "app", "confirm": False}
    level = {"id": "level:x", "kind": "level", "confirm": True}
    assert [shown("heldSwitch", r) for r in (other, anyway, level)] == [False, True, False]
    assert [shown("heldCard", r) for r in (other, anyway, level)] == [True, False, False]
    assert shown("heldUndo", other) is True


def test_lost_record_explains_that_claude_code_file_tools_stay_closed():
    text = (ROOT / "ui" / "HeldList.qml").read_text()
    lost = re.search(r'box\.held\.state === "lost"\s*\? "([^"]+)"', text).group(1)
    assert "Until you confirm this list" in lost
    assert "agents on Claude Code can't open files or run commands" in lost
