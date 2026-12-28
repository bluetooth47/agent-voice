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
    got = waits_js(CASES["burst"], [["level:wren"], ["field:wren:projectDir"], ["level:wr"], ["level:sora"], ["field:wren:projectDi"]])
    assert got[0] == "⚠  This doesn't count yet. Until you confirm it: Ask first on Claude Code."
    assert got[1].endswith("Until you confirm it: none.")
    assert got[2:5] == ["", "", ""]
    assert got[5] == got[0] + "\nIts hint."
    # Before anything is confirmed the line at the top says it once, for all.
    assert waits_js(CASES["first"], [["level:juno"]]) == ["", "Its hint."]
    main = {"state": "ok", "changes": [{"id": "level:main:codex", "was": "Ask first on Codex"}]}
    assert waits_js(main, [["level:main"]])[0].endswith("Ask first on Codex.")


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


def run_js_words() -> str:
    m = re.search(r"abilityWords: \((\{[^}]*\})\)", CREW.read_text())
    return json.dumps(run_js(f"console.log(JSON.stringify({m.group(1)}))"))


def test_every_page_with_a_setting_that_can_be_held_has_the_line():
    """Each kind the daemon holds is named by a line on the page that sets it.
    Communal's two (`never`, `communal`) and the approvals have their own
    place: the list itself, and Communal's page."""
    named = set()
    for p in sorted((ROOT / "pages").glob("*.qml")):
        for m in re.finditer(r"HeldLine \{(.*?)\n\s*\}", p.read_text(), re.S):
            named |= set(re.findall(r'"([a-zA-Z]+)"', re.search(r"kinds: \[([^\]]*)\]", m.group(1)).group(1)))
    fields = {f for f in held_settings._FIELD if f != "enabled"}      # switching one on is said by its level
    assert {"level", "link", "quarantine", "tool", "skill"} <= named
    assert fields - named == set(), fields - named
