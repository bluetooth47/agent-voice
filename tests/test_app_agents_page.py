"""The Application Agents tab (node E5, G1 items 2, 7, 25): what Approve
writes, how big the saved list may grow, what Revoke and Remove put in argv,
the wake-phrase warning, and that nothing else writes the approvals store.

The page's functions are taken out of pages/ApplicationAgentsPage.qml as
written and run in node, against Python where the two must agree.
"""
from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

import pytest

import runtime
from qml_scan import scan
from test_agents_page import NODE, function_source, needs_node, run_js
from test_runtime_app_agents import (KEY, approve, cfg, put, run_app, world, write)  # noqa: F401

ROOT = Path(__file__).resolve().parent.parent
PAGE = ROOT / "pages" / "ApplicationAgentsPage.qml"
SRC = PAGE.read_text()
# The page's own pieces: what an agent's card is drawn with.
PIECES = sorted((ROOT / "ui").glob("App*.qml")) + sorted((ROOT / "ui" / "parts").glob("*.qml"))
UI = {p.name: p.read_text() for p in PIECES}
APPROVAL = UI["AppApproval.qml"]

FINGERPRINT_A = "a" * 32
FINGERPRINT_B = "b" * 32


def page_const(name: str) -> int:
    m = re.search(r"readonly property \w+ " + name + r": ([0-9 *]+)\n", SRC)
    assert m, name
    return eval(m.group(1), {"__builtins__": {}})  # digits, spaces and * only


def fns(*names: str) -> str:
    return "\n".join(function_source(PAGE, n) for n in names)


@needs_node
def test_the_settings_talk_button_requires_a_backend_with_agent_voice_tools():
    hero = scan(ROOT / "ui" / "AppHero.qml")
    [label] = hero.literals("Change it by talking")
    assert hero.element_of(label) == "AppButton"
    button = hero.enclosing(label)[0]
    visible = re.search(r"^\s*visible: (.+)$", hero.nocomment[button:hero.closes[button]], re.M)
    focused = re.search(r"^\s*readonly property bool focused: (.+)$", hero.nocomment, re.M)
    assert visible and focused
    assert 'objectName: "app:" + a.id' in hero.nocomment
    assert run_js(f"""
{fns("focusedOnly", "talkRefusal")}
const page = {{ focusedOnly, s: {{ serviceActive: true }} }};
function readyOf() {{ return {{ ok: true }}; }}
console.log(JSON.stringify([true, false].map(function(focused) {{
    const a = {{ id: "visualizer", backend: {{ focused }}, state: "approved", settings: {{}} }};
    const hero = {{ a, approved: a.state === "approved", focused: {focused[1]} }};
    return [{visible[1]}, talkRefusal(a)];
}})));
""") == [[False, "Change its settings here on the page."], [True, ""]]


def py_size(value) -> int:
    """How `agentvoice app revoke` measures the list (runtime._revoke_locked)."""
    return len(json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode())


# --- the one writer ----------------------------------------------------------------------------

WRITE_FORM = re.compile(
    r"""(?:\b(?:put|setter|_bar_set|bar_set|set_setting|write\w*)\s*\(\s*["']appAgentApprovals["']"""
    r"""|\bset\(\s*["']appAgentApprovals["']"""
    r"""|writes\.append\(\(\s*["']appAgentApprovals["']"""
    r"""|["']set["'][^\n]*["']appAgentApprovals["']"""
    r"""|bar\s+set\s+\S+\s+appAgentApprovals)""")

# The only places in the repo's own code that write the store: the page (in
# writeApprovals, which every approval, switch and model choice ends in), the
# revoke (which only removes an entry, under its lock), and the preview seed
# that fills a scratch copy.
WRITERS = {("pages/ApplicationAgentsPage.qml", "writeApprovals"),
           ("Settings.qml", "putApproval"),         # the same write, said to be an approval
           ("daemon/runtime.py", "_revoke_locked"),
           ("bench/preview/targets/appagents.seed.py", "entry_of")}   # its module-level code, after entry_of


def _tracked_code():
    out = subprocess.run(["git", "ls-files", "--cached", "--others", "--exclude-standard"], cwd=ROOT, capture_output=True, text=True, check=True).stdout
    for rel in out.split("\n"):
        if not rel or rel.startswith(("tests/", "docs/")):
            continue
        p = ROOT / rel
        if p.suffix in (".py", ".qml", ".js", ".sh") or rel.startswith("bin/"):
            if p.is_file():
                yield rel, p


def _enclosing(rel: str, text: str, pos: int) -> str:
    if rel.endswith(".qml"):
        s = scan(ROOT / rel)
        return s.handler_of(pos).replace("function ", "")
    if rel.endswith(".py"):
        names = list(re.finditer(r"^(?:\s*)def (\w+)", text[:pos], re.M))
        return names[-1].group(1) if names else ""
    return ""


def test_nothing_else_in_the_repo_writes_the_approvals_store():
    found = set()
    for rel, p in _tracked_code():
        text = p.read_text(errors="replace")
        for m in WRITE_FORM.finditer(text):
            found.add((rel, _enclosing(rel, text, m.start())))
    assert found == WRITERS, sorted(found ^ WRITERS)


def test_the_page_writes_the_store_in_one_place_and_every_change_goes_through_it():
    s = scan(PAGE)
    puts = [m.start() for m in re.finditer(r"\.put\(", s.nocomment)]
    assert [s.handler_of(p) for p in puts] == ["function writeApprovals"]
    # Approve, the switch and the model choice end in writeApprovals; nothing
    # else in the page calls it.
    callers = {s.handler_of(m.start()).replace("function ", "")
               for m in re.finditer(r"(?<!function )\bwriteApprovals\(", s.nocomment)}
    assert callers == {"approve", "finishApproval", "setEntry", "leave"}, callers
    for p in PIECES:
        assert "writeApprovals" not in p.read_text() and ".put(" not in p.read_text(), p.name


def test_only_an_approve_is_said_to_be_one():
    """The daemon takes a write for an approval only when it is said to be
    (ui/SettingsStore.qml `approve`): one call, in writeApprovals, and only for
    the id both Approve paths hand it."""
    s = scan(PAGE)
    said = [m.start() for m in re.finditer(r"putApproval\(", s.nocomment)]
    assert [s.handler_of(p) for p in said] == ["function writeApprovals"]
    body = function_source(PAGE, "writeApprovals")
    assert body.index("if (keepId !== undefined) {") < body.index("putApproval(live, keepId)") < body.index('} else page.s.put("appAgentApprovals", live)')
    keeps = re.findall(r"writeApprovals\(withEntry\(page\.approvals, [\w.]+\), (\S+), \S+\)", s.nocomment)
    assert keeps == ["a.id", "id"]
    elsewhere = {str(p.relative_to(ROOT)): len(re.findall(r"putApproval\(|, false, \[", p.read_text()))
                 for p in [*ROOT.glob("*.qml"), *(ROOT / "pages").glob("*.qml"), *(ROOT / "ui").rglob("*.qml")]}
    assert {k: n for k, n in elsewhere.items() if n} == {"pages/ApplicationAgentsPage.qml": 1, "Settings.qml": 2}


@needs_node
def test_an_approve_carries_the_agents_id_and_a_choice_carries_none():
    a = _agent()
    assert approve_js("approve(page.rows[0]);", [], [a])["approved"] == [a["id"]]
    e = _entry(1, 1)
    row = _granted_row(e, asks={"level": "edits"})
    for act in ("setLevel(page.approvals[0].id, 'edits', 'edits')", "setListen(page.approvals[0].id, false)",
                "setChoice(page.approvals[0].id, 'program', 'codex')",
                "page.savedNow = function() { return page.approvals; }; page.edits = [{ id: page.approvals[0].id, key: 'listen', value: false,"
                " fingerprint: page.approvals[0].fingerprint, at: 0 }]; leave()"):
        got = approve_js(act + ";", [{**e, "level": "ask"}], [{**row, "granted": {**row["granted"], "level": "ask"}}])
        assert len(got["puts"]) == 1 and got["approved"] == [], act


def test_approving_is_done_only_by_the_approve_button():
    calls = [(p.name, scan(p).handler_of(m.start())) for p in [PAGE, *PIECES]
             for m in re.finditer(r"\bpage\.approve\(", scan(p).nocomment)]
    assert calls == [("AppApproval.qml", "onClicked")]
    assert "enabled: card.refusal === \"\"" in APPROVAL


# --- what Approve writes ----------------------------------------------------------------------------

APPROVE_FNS = ("validId", "plain", "levelsUpTo", "grantedLevel", "approvalEntry", "alsoLoadsOf", "acceptAlsoLoads", "nowText", "withEntry",
               "approveRefusal", "needsStart", "finishApproval", "isList", "list", "setEntry", "setListen", "setLevel", "setChoice", "approve", "byteLength", "listBytes", "capRefusal",
               "growthRefusal", "rowOf", "shownApproved", "entryMatches", "pendingRevokes", "liveList", "writeRefusal", "writeApprovals",
               "unsent", "sending", "settleApproval", "focusedOnly", "disagreeing", "waitWhy", "shownEntry", "nextEdit",
               "dropEdits", "keepWords", "oddKey", "notSaved", "names", "leave", "watchDisagreement",
               "askAnywayOf", "askAnywayQuestion", "sameQuestion", "allowAskAnyway", "stopAskAnyway", "withValue", "outdated", "holdState", "waitsFor", "counted", "changeable", "holdOver", "nameOf")


def _granted_row(e: dict, state="approved", **over) -> dict:
    """The row of the listing for the saved entry `e`, as the daemon reports it."""
    row = {"id": e["id"], "state": state, "approvedFingerprint": e["fingerprint"], "asks": {"level": e.get("level", "ask")},
           "granted": {"level": e.get("level", "ask"), "listen": e.get("listen") is not False, "model": e.get("model", "")}}
    row.update(over)
    return row


def approve_js(body: str, approvals=(), report_rows=None, cap=None, attempts=(), serial=10, job=None, poll_why="", reloads=10,
               service=True) -> object:
    """`report_rows` None: the listing shows every saved approval as approved
    (a settled page). A list: exactly those rows are what the latest good
    listing shows."""
    rows = report_rows if report_rows is not None else [_granted_row(e) for e in approvals]
    return run_js(f"""
var puts = [], approvedIds = [], changes = [], soon = {{ restart: function() {{}} }};
var page = {{
  capBytes: {cap if cap is not None else page_const("capBytes")},
  hardBytes: {page_const("hardBytes")},
  levels: ["ask", "edits", "trusted"],
  pollWhy: {json.dumps(poll_why)}, attempts: {json.dumps(list(attempts))}, listingSerial: {serial}, reloads: {reloads},
  job: {json.dumps(job)}, writeNote: "",
  approvals: {json.dumps(list(approvals))},
  rows: {json.dumps(list(rows))},
  changing: null, finishing: null, settling: null, edits: [], settingsWaiting: null, agreed: {{}}, editLimitMs: 20000, oddSince: null, change: function(id, request, approval) {{ changes.push({{ id: id, request: request, approval: approval }}); }},
  s: {{ serviceActive: {json.dumps(service)}, folders: {{ appWarning: "" }}, store: {{ pending: {{}}, reload: function() {{}} }}, put: function(k, v) {{ puts.push([k, v]); }},
        putApproval: function(v, id) {{ puts.push(["appAgentApprovals", v]); approvedIds.push(id); }} }}
}};
page.reportOk = page.pollWhy === "";
page.entryOf = function(id) {{ for (var i = 0; i < page.approvals.length; i++) if (page.approvals[i].id === id) return page.approvals[i]; return null; }};
{fns(*APPROVE_FNS)}
function validId(v) {{ return /^[a-z0-9][a-z0-9-]{{0,47}}$/.test(v); }}
var entryOf = page.entryOf;
{json.dumps(list(APPROVE_FNS))}.forEach(function(n) {{ page[n] = eval(n); }});
{body}
console.log(JSON.stringify({{ puts: puts, approved: approvedIds, changes: changes, result: typeof result === "undefined" ? null : result, note: page.writeNote, warning: page.s.folders.appWarning }}));
""")


MANIFEST = {"manifest": 1, "id": "web-agent", "name": "Web agent", "wakePhrase": "web agent",
            "job": "Looks things up.", "level": "edits", "tools": ["web", "mcp:github"], "skills": [],
            "changes": [], "excludedPaths": {"ignoreFile": "private-paths"}, "notes": "none",
            "reply": {"shape": ["text"], "maxChars": 500}, "model": {"program": "claude"}}
PARTS = {"manifest": "1" * 32, "instructions": "2" * 32}
PINS = {"mcp:github": "3" * 32}


def _agent(**over):
    a = {"id": "web-agent", "name": "Web agent", "wakePhrase": "web agent", "job": "Looks things up.",
         "state": "unapproved", "why": "", "changed": [], "fingerprint": FINGERPRINT_A,
         "approvedFingerprint": "", "approved": None,
         "asks": {"level": "edits", "tools": ["web", "mcp:github"], "skills": [], "changes": [], "excludedPaths": True,
                  "notes": "none", "reply": {"shape": ["text"], "maxChars": 500}, "model": {"program": "claude"}},
         "manifest": MANIFEST, "parts": PARTS, "detected": PINS,
         "granted": None, "links": [], "backend": None}
    a.update(over)
    return a


@needs_node
def test_approve_writes_the_fingerprint_the_card_was_showing_not_one_read_at_the_click():
    # The files changed after the card was drawn: the report now says B.
    # Approving the card as drawn writes A, so the approval never covers
    # files the person did not see.
    got = approve_js("approve(" + json.dumps(_agent()) + ");",
                     report_rows=[_agent(fingerprint=FINGERPRINT_B)])
    assert len(got["puts"]) == 1
    key, entries = got["puts"][0]
    assert key == "appAgentApprovals"
    assert [e["fingerprint"] for e in entries] == [FINGERPRINT_A]


@needs_node
def test_the_entry_has_the_g1_shape_and_keeps_the_persons_own_choices():
    old = {"id": "web-agent", "fingerprint": "c" * 32, "level": "ask", "listen": False, "program": "codex",
           "model": "gpt-x", "effort": "high", "at": "2026-12-01T10:00:00Z"}
    got = approve_js("approve(" + json.dumps(_agent(state="changed")) + ");", approvals=[old])
    (entry,) = got["puts"][0][1]
    assert set(entry) == {"id", "fingerprint", "parts", "approved", "detected", "level", "listen", "program",
                          "model", "effort", "alsoLoads", "at"}
    assert (entry["listen"], entry["program"], entry["model"], entry["effort"]) == (False, "codex", "gpt-x", "high")
    assert entry["at"] == "2026-12-01T10:00:00Z" and entry["level"] == "ask", "a lower level it was given stays"
    fresh = approve_js("approve(" + json.dumps(_agent()) + ");")["puts"][0][1][0]
    assert fresh["listen"] is True and re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", fresh["at"])
    assert fresh["level"] == "edits", "what it asked for, until the person gives it less"


@needs_node
def test_approve_writes_the_manifest_the_parts_and_the_pins_exactly_as_the_report_showed_them():
    entry = approve_js("approve(" + json.dumps(_agent()) + ");")["puts"][0][1][0]
    assert entry["approved"] == MANIFEST and entry["parts"] == PARTS and entry["detected"] == PINS
    # Not rebuilt: an excludedPaths object stays an object, key order and all.
    assert json.dumps(entry["approved"]) == json.dumps(MANIFEST)


@needs_node
def test_a_card_that_cannot_be_approved_writes_nothing():
    no_manifest = _agent()
    del no_manifest["manifest"]
    for bad in (_agent(state="refused"), _agent(state="approved"), _agent(fingerprint="xyz"),
                _agent(id="../etc"), _agent(id="-rf"), no_manifest, _agent(parts=None), _agent(detected=None)):
        assert approve_js("approve(" + json.dumps(bad) + ");")["puts"] == [], (bad["id"], bad.get("parts"))


@needs_node
def test_the_entry_the_page_builds_is_one_the_daemon_approves_and_its_pin_turns_the_tool_on(world, monkeypatch):
    import tooldetect
    put(world, tools=["read", "mcp:github"], notes="none")
    fp = "d" * 32
    monkeypatch.setattr(tooldetect, "scan_cached", lambda cfg, *a, **k: {"tools": [
        {"id": "mcp:github", "found": True, "fp": fp}, {"id": "mcp:other", "found": True, "fp": "e" * 32}]})
    code, out, _ = run_app("list", "--json")
    assert code == 0
    agent = json.loads(out)["agents"][0]
    assert agent["state"] == "unapproved" and agent["detected"] == {"mcp:github": fp}
    entry = approve_js("var result = approvalEntry(" + json.dumps(agent) + ", null, '2026-12-19T10:00:00Z');")["result"]
    # What was approved is the parsed manifest and its parts, as the daemon read them.
    assert entry["approved"] == cfg().app_view().listing.get("web-agent").manifest
    assert entry["parts"] == cfg().app_view().listing.get("web-agent").parts
    assert entry["detected"] == {"mcp:github": fp}
    write(world, appAgentApprovals=[entry])
    assert cfg().agent_by_id("web-agent") is not None
    code, out, _ = run_app("list", "--json")
    assert json.loads(out)["agents"][0]["state"] == "approved"
    assert runtime._app_pins(entry, ["read", "mcp:github"]) == {"mcp:github": "on:" + fp}
    assert cfg().agent_by_id("web-agent")["detected"] == {"mcp:github": "on:" + fp}


@needs_node
def test_the_level_offered_is_what_it_asks_or_lower_and_never_higher():
    got = run_js(f"""
var page = {{ levels: ["ask", "edits", "trusted"] }};
{fns("levelsUpTo", "grantedLevel")}
page.levelsUpTo = levelsUpTo;
console.log(JSON.stringify([levelsUpTo("ask"), levelsUpTo("edits"), levelsUpTo("trusted"), levelsUpTo("root"),
  grantedLevel({{level: "trusted"}}, "edits"), grantedLevel({{level: "ask"}}, "edits"), grantedLevel(null, "edits"),
  grantedLevel({{id: "a", level: "root"}}, "trusted"), grantedLevel({{id: "a"}}, "trusted"), grantedLevel({{}}, "trusted")]));
""")
    assert got == [["ask"], ["ask", "edits"], ["ask", "edits", "trusted"], ["ask"], "edits", "ask", "edits",
                   "ask", "ask", "trusted"], "a saved level that is not one is Ask, as the daemon reads it"
    assert runtime._granted_level({"level": "root"}, "trusted") == "ask"
    # And setLevel never writes a higher one.
    old = {"id": "web-agent", "fingerprint": "c" * 32, "level": "ask", "listen": True, "at": "t"}
    up = approve_js("setLevel('web-agent', 'edits', 'trusted');", approvals=[old])
    assert up["puts"] == []
    down = approve_js("setLevel('web-agent', 'edits', 'edits');", approvals=[old])
    assert down["puts"][0][1][0]["level"] == "edits"
    # The daemon holds a granted level above the asked one down as well.
    assert runtime._granted_level({"level": "trusted"}, "edits") == "edits"


# --- how big the list may get -------------------------------------------------------------------------

def _entry(i: int, pad: int) -> dict:
    return {"id": f"agent-{i}", "fingerprint": "%032x" % i, "parts": {}, "approved": {"job": "é€😀" * pad},
            "detected": {}, "level": "ask", "listen": True, "program": "", "model": "", "effort": "",
            "at": "2026-12-19T10:00:00Z"}


def _list_at(target: int) -> list:
    """The longest list of such entries that is no longer than `target`
    bytes, grown by one character of padding at a time."""
    items = [_entry(i, 40) for i in range(20)]
    pad = 0
    while True:
        trial = [dict(items[0], approved={"job": "x" * (pad + 1) + "é€😀"})] + items[1:]
        if py_size(trial) > target:
            break
        items = trial
        pad += 1
    while py_size(items) < target:           # fill to the byte with ASCII
        items[1] = dict(items[1], approved={"job": items[1]["approved"]["job"] + "z"})
    assert py_size(items) == target
    return items


@needs_node
def test_the_pages_byte_count_is_the_pythons_for_every_kind_of_character():
    lists = [[], [{"a": "x"}], [{"t": "é€😀\u2028\x7f\"\\\n"}], [_entry(1, 3)], [{"k": "\U0001f600" * 5}]]
    got = run_js(f"""
{fns("byteLength", "listBytes")}
var lists = {json.dumps(lists)};
console.log(JSON.stringify(lists.map(listBytes)));
""")
    assert got == [py_size(x) for x in lists]


@needs_node
def test_a_list_at_the_cap_is_taken_by_the_page_and_by_revoke_and_one_more_approval_is_refused(world, monkeypatch):
    cap = page_const("capBytes")
    assert cap == 112 * 1024 and cap < runtime.BAR_SET_MAX
    at_cap = _list_at(cap)
    assert py_size(at_cap) == cap
    # The page takes a list at the cap.
    ok = approve_js("var result = capRefusal(" + json.dumps(at_cap) + ");")["result"]
    assert ok == ""
    # Revoke measures the list the way py_size does, to the byte: it takes the
    # list left after removing an entry when BAR_SET_MAX is exactly its size,
    # and refuses it one byte under.
    put(world)
    approve(world)
    saved = at_cap + list(world.values["appAgentApprovals"])
    left = py_size(at_cap)
    write(world, appAgentApprovals=saved)
    wrote = {}

    def setter(key, value):
        wrote[key] = value
        write(world, **{key: value})
        return ""

    monkeypatch.setattr(runtime, "BAR_SET_MAX", left - 1)
    code, _, err = run_app("revoke", "web-agent", setter=setter)
    assert code == 1 and wrote == {} and "one argument" in err
    monkeypatch.setattr(runtime, "BAR_SET_MAX", left)
    code, _, err = run_app("revoke", "web-agent", setter=setter)
    assert code == 0, err
    assert py_size(wrote["appAgentApprovals"]) == left
    # One more approval is refused by the page, with the reason and what to do.
    new = _entry(99, 1)
    refused = approve_js("var result = capRefusal(page.approvals.concat([" + json.dumps(new) + "]));",
                         approvals=at_cap)["result"]
    assert refused != "" and "Revoke an approval" in refused and "112 KiB" in refused


@needs_node
def test_every_write_that_grows_the_list_past_the_cap_is_refused_and_shrinking_ones_are_not():
    full = _list_at(page_const("capBytes"))
    agent = _agent(id="new-agent", fingerprint=FINGERPRINT_B)
    got = approve_js("approve(" + json.dumps(agent) + "); var result = approveRefusal(" + json.dumps(agent) + ");",
                     approvals=full)
    assert got["puts"] == [] and "Revoke an approval you no longer need" in got["result"]
    # A switch turned the long way ("true" -> "false") is one byte more: refused at the cap.
    got = approve_js("setEntry('agent-1', 'listen', false);", approvals=full)
    assert got["puts"] == [] and "Revoke an approval" in got["note"]
    # A longer model name: refused.
    got = approve_js("setEntry('agent-1', 'model', 'm'.repeat(50));", approvals=full)
    assert got["puts"] == []
    # Turned back (one byte fewer), or the same size, or an entry dropped: allowed.
    smaller = [dict(e) for e in full]
    smaller[1]["listen"] = False
    got = approve_js("setEntry('agent-1', 'listen', true);", approvals=smaller)
    assert len(got["puts"]) == 1
    got = approve_js("setEntry('agent-1', 'listen', true);", approvals=full)      # no change in size
    assert len(got["puts"]) == 1
    # Under the cap an edit is fine.
    got = approve_js("setEntry('agent-1', 'model', 'm'.repeat(50));", approvals=full[:5])
    assert len(got["puts"]) == 1


# --- revoke and remove ----------------------------------------------------------------------------------

REVOKE_FNS = ("validId", "say", "revokeAgent", "removeAgent", "runRevoke", "startRevoke", "revokeDone", "unsent", "sending")


def revoke_js(body: str) -> dict:
    return run_js(f"""
var Qt = {{ callLater: function(f) {{ f(); }} }};
var refreshes = 0, reloads = 0;
var revoker = {{ running: false, launched: false, command: null, said: "", errText: "" }};
var page = {{ job: null, jobStarted: false, changing: null, finishing: null, asking: null, done: null, notes: {{}}, s: {{ folders: {{ appWarning: "" }}, store: {{ pending: {{}}, reload: function() {{ reloads++; }} }} }}, attempts: [], listingSerial: 7, reloads: 3, folder: "/home/u/.config/agentvoice/app-agents",
  say: function(id, t) {{ var n = Object.assign({{}}, page.notes); n[id] = t; page.notes = n; }},
  refresh: function() {{ refreshes++; }}, revokeDone: revokeDone }};
{fns(*REVOKE_FNS)}
page.startRevoke = startRevoke; page.unsent = unsent; page.sending = sending;
function validId(v) {{ return typeof v === "string" && /^[a-z0-9][a-z0-9-]{{0,47}}$/.test(v); }}
function say(id, t) {{ page.say(id, t); }}
{body}
console.log(JSON.stringify({{ revoker: revoker.command, job: page.job, notes: page.notes, warning: page.s.folders.appWarning, attempts: page.attempts, running: revoker.running, reloads: reloads }}));
""")


@needs_node
def test_revoke_and_remove_run_agentvoice_app_revoke_or_remove_with_the_id_alone():
    got = revoke_js("revokeAgent('web-agent');")
    assert got["revoker"] == ["agentvoice", "app", "revoke", "web-agent"]
    got = revoke_js("removeAgent('web-agent');")
    assert got["revoker"] == ["agentvoice", "app", "remove", "web-agent"] and got["job"]["remove"] is True
    for bad in ("--all", "../x", "A b", "", "web agent;rm", "x" * 49):
        got = revoke_js(f"revokeAgent({json.dumps(bad)}); removeAgent({json.dumps(bad)});")
        assert got["revoker"] is None, bad


def test_the_page_runs_no_shell_and_moves_no_folder_itself():
    assert "mv --" not in SRC and "mkdir" not in SRC and '"sh"' not in SRC and ".trash/" not in SRC.replace("app-agents/.trash/ (the daemon", "")
    assert not re.search(r"command: \[\s*\"(sh|bash|mv|rm)\"", SRC)


@needs_node
def test_a_failed_revoke_or_remove_says_so_and_still_guards_the_writes():
    failed = revoke_js("removeAgent('web-agent'); revoker.launched = true; revoker.errText = 'no'; revokeDone(1);")
    # Kept at the top, not on a card that goes with the page: part may be done.
    assert failed["warning"] == "Not removed (web-agent): no." and failed["notes"]["web-agent"] == ""
    assert failed["reloads"] == 1, "the settings are read again, or the guard would never let go"
    assert failed["attempts"] == [{"id": "web-agent", "serial": 7, "reload": 3}], "guarded after a failure too"
    worked = revoke_js("removeAgent('web-agent'); revoker.launched = true; revokeDone(0);")
    assert worked["attempts"] == [{"id": "web-agent", "serial": 7, "reload": 3}] and worked["job"] is None


@needs_node
def test_what_was_not_done_after_a_revoke_is_said_and_kept():
    for code in (0, 1):
        got = revoke_js("revokeAgent('web-agent'); revoker.launched = true; revoker.said = 'revoked web-agent: x'; "
                        f"revoker.errText = 'its own folder was not moved'; revokeDone({code});")
        assert got["warning"] == "revoked web-agent: x. its own folder was not moved"
        assert "Not revoked" not in got["notes"]["web-agent"]
    got = revoke_js("removeAgent('web-agent'); revoker.launched = true; revoker.said = 'revoked web-agent: x'; "
                    "revoker.errText = 'still on a list'; revokeDone(1);")
    assert got["warning"] == "Not removed: revoked web-agent: x. still on a list"
    # Kept in the overlay: this page is gone when another is shown.
    assert 'words: page.s.folders.appWarning' in SRC


@needs_node
def test_a_stale_list_cannot_bring_a_revoked_approval_back():
    """A is revoked; before the settings reload, B is edited. Written from
    the cached list it would put A back with a fingerprint that still matches."""
    A = _entry(1, 1); A["id"] = "agent-a"
    B = _entry(2, 1); B["id"] = "agent-b"
    attempt = [{"id": "agent-a", "serial": 10}]
    rows_a_gone = [{"id": "agent-a", "state": "unapproved", "approvedFingerprint": ""},
                   {"id": "agent-b", "state": "approved", "approvedFingerprint": B["fingerprint"]}]
    # 1. The revoke has worked, the store still shows A: nothing is written, by any edit.
    for edit in ("setListen('agent-b', false);", "setEntry('agent-b', 'model', 'm');", "setLevel('agent-b', 'trusted', 'edits');"):
        got = approve_js(edit, approvals=[A, B], attempts=attempt, serial=12, report_rows=rows_a_gone)
        assert got["puts"] == [] and "agent-a" in got["note"], edit
    # 2. The store has caught up and the listing is a fresh one: B's write is the list without A.
    got = approve_js("setListen('agent-b', false);", approvals=[B], attempts=attempt, serial=12, report_rows=rows_a_gone)
    assert [e["id"] for e in got["puts"][0][1]] == ["agent-b"] and got["puts"][0][1][0]["listen"] is False
    # 2b. A listing that may have been under way when the revoke ended (one since) can still show A
    #     approved, and the store the same: they agree, but neither has seen the revoke yet.
    shows_a = [_granted_row(A), _granted_row(B)]
    got = approve_js("setListen('agent-b', false);", approvals=[A, B], attempts=attempt, serial=11, report_rows=shows_a)
    assert got["puts"] == [] and "agent-a" in got["note"]
    got = approve_js("setListen('agent-b', false);", approvals=[A, B], attempts=attempt, serial=12, report_rows=shows_a)
    assert len(got["puts"]) == 1, "a second listing since, both still showing it: the revoke did not happen"
    # 3. While the revoke is running, nothing is written either.
    got = approve_js("setListen('agent-b', false);", approvals=[A, B], job={"id": "agent-a"}, report_rows=rows_a_gone)
    assert got["puts"] == []


@needs_node
def test_a_cached_entry_the_listing_does_not_show_is_never_written_back_by_an_ordinary_edit():
    """A and B cached, only B listed (A's folder is gone, or A was revoked
    from another window): editing B must not write A."""
    A = _entry(1, 1); A["id"] = "agent-a"
    B = _entry(2, 1); B["id"] = "agent-b"
    only_b = [{"id": "agent-b", "state": "approved", "approvedFingerprint": B["fingerprint"]}]
    for edit in ("setListen('agent-b', false);", "setEntry('agent-b', 'model', 'gpt-x');", "setLevel('agent-b', 'trusted', 'edits');"):
        got = approve_js(edit, approvals=[A, B], report_rows=only_b)
        (key, written), = got["puts"]
        assert [e["id"] for e in written] == ["agent-b"], edit
    # An entry shown unapproved, refused or changed: only approved and changed stay.
    for state, kept in (("approved", True), ("changed", True), ("unapproved", False), ("refused", False)):
        rows = only_b + [{"id": "agent-a", "state": state, "approvedFingerprint": A["fingerprint"]}]
        got = approve_js("setListen('agent-b', false);", approvals=[A, B], report_rows=rows)
        assert ("agent-a" in [e["id"] for e in got["puts"][0][1]]) is kept, state
    # Approving C writes C, the approved ones the listing shows, and nothing else.
    rows = only_b + [{"id": "agent-c", "state": "unapproved", "approvedFingerprint": ""}]
    got = approve_js("approve(" + json.dumps(_agent(id="agent-c")) + ");", approvals=[A, B], report_rows=rows)
    assert sorted(e["id"] for e in got["puts"][0][1]) == ["agent-b", "agent-c"]
    # An agent that is not shown approved cannot have its entry edited into the list.
    got = approve_js("setListen('agent-a', false);", approvals=[A, B], report_rows=only_b)
    assert got["puts"] == []


@needs_node
def test_a_partial_remove_keeps_the_guard_the_move_failed_after_the_revoke_worked():
    """The page's own revoke job: exit 1 from `app remove` after the revoke
    (the folder did not move). The guard stays until a listing after it and the
    store both show the result; an edit of B writes nothing meanwhile."""
    got = run_js(f"""
var Qt = {{ callLater: function(f) {{ f(); }} }};
var revoker = {{ running: false, launched: true, command: null, said: "", errText: "agentvoice: web-agent was revoked, but its folder was not moved" }};
var page = {{ job: {{ id: "agent-a", remove: true }}, notes: {{}}, attempts: [], listingSerial: 7, reloads: 3,
  rows: [{{ id: "agent-a", state: "approved", approvedFingerprint: "x" }}, {{ id: "agent-b", state: "approved", approvedFingerprint: "y" }}],
  approvals: [{{ id: "agent-a" }}, {{ id: "agent-b", listen: true }}], pollWhy: "", reportOk: true, writeNote: "",
  say: function() {{}}, refresh: function() {{}} }};
var puts = []; page.settling = null; page.edits = []; page.oddSince = null; page.s = {{ put: function(k, v) {{ puts.push(v); }}, folders: {{ appWarning: "" }}, store: {{ pending: {{}}, reload: function() {{}} }} }};
page.entryOf = function(id) {{ return page.approvals.filter(function(e) {{ return e.id === id; }})[0] || null; }};
{fns("revokeDone", "growthRefusal", "capRefusal", "byteLength", "listBytes", "rowOf", "shownApproved", "entryMatches", "pendingRevokes", "liveList", "writeRefusal", "writeApprovals", "withEntry", "setEntry", "levelsUpTo", "grantedLevel", "focusedOnly", "unsent", "sending", "disagreeing", "waitWhy", "oddKey", "withValue", "outdated", "holdState", "waitsFor", "counted", "changeable")}
page.hardBytes = 120 * 1024; page.capBytes = 112 * 1024; page.levels = ["ask", "edits", "trusted"];
["growthRefusal","capRefusal","listBytes","rowOf","shownApproved","entryMatches","levelsUpTo","grantedLevel","focusedOnly","unsent","sending","disagreeing","waitWhy","oddKey","withValue","outdated","holdState","waitsFor","counted","changeable","pendingRevokes","liveList","writeRefusal","writeApprovals"].forEach(function(n) {{ page[n] = eval(n); }});
function validId(v) {{ return true; }}
var entryOf = page.entryOf;
revokeDone(1);
var out = {{ attempts: page.attempts }};
// The revoke had worked: the listing (a stale-started one, serial 8) shows A unapproved, the store has A still.
page.listingSerial = 8; page.rows[0] = {{ id: "agent-a", state: "unapproved", approvedFingerprint: "" }};
setEntry("agent-b", "listen", false); out.stale = puts.length;
page.listingSerial = 9; page.reloads = 4; setEntry("agent-b", "listen", false); out.fresh_but_store_stale = puts.length;
page.approvals = [{{ id: "agent-b", listen: true }}];                       // the store reloaded
setEntry("agent-b", "listen", false); out.settled = puts.map(function(l) {{ return l.map(function(e) {{ return e.id; }}); }});
console.log(JSON.stringify(out));
""")
    assert got == {"attempts": [{"id": "agent-a", "serial": 7, "reload": 3}], "stale": 0, "fresh_but_store_stale": 0,
                   "settled": [["agent-b"]]}


@needs_node
def test_nothing_is_written_while_the_report_is_not_good_whatever_the_edit():
    B = _entry(2, 1); B["id"] = "agent-b"
    for edit in ("setListen('agent-b', false);", "setLevel('agent-b', 'trusted', 'edits');", "setChoice('agent-b', 'model', 'gpt-x');"):
        got = approve_js(edit, approvals=[B], poll_why="agentvoice gave no answer")
        assert got["puts"] == [] and "nothing is written" in got["note"], edit


@needs_node
def test_a_list_over_120_kib_is_never_written_even_to_shrink_it():
    hard = page_const("hardBytes")
    assert hard == 120 * 1024 == runtime.BAR_SET_MAX
    big = _list_at(hard + 2000)
    assert py_size(big) > hard
    got = approve_js("setEntry('agent-1', 'listen', true);", approvals=big)
    assert got["puts"] == [] and "edited by hand" in got["note"]
    # Dropping an entry brings it under: that shrinking write is made.
    ok = approve_js("setEntry('agent-1', 'listen', true);", approvals=big,
                    report_rows=[{"id": e["id"], "state": "approved"} for e in big[:-8]])
    assert len(ok["puts"]) == 1 and py_size(ok["puts"][0][1]) <= hard


def test_revoke_and_remove_are_danger_buttons_that_say_the_links_go_with_it():
    for name in ("revoke", "remove"):
        m = re.search(r"DangerButton \{\s*id: \w+\s*questionLines: 8\s*objectName: \"" + name + r":\" \+ card\.aid(.*?)onConfirmed", APPROVAL, re.S)
        assert m, name
        assert "Crew map links go with it" in m.group(1), name


# --- the wake phrases -------------------------------------------------------------------------------------

PHRASE_FNS = ("words", "editDistance", "soundAlike", "alikePairs")


def alike(pairs) -> list:
    return run_js(f"""
{fns(*PHRASE_FNS)}
var pairs = {json.dumps(pairs)};
console.log(JSON.stringify(pairs.map(function(p) {{ return soundAlike(p[0], p[1]); }})));
""")


@needs_node
@pytest.mark.parametrize("a, b, expected", [
    ("hey sora", "hey sora please", True),            # one is the other plus words
    ("turn on lights", "lights turn on", True),       # the same words in another order
    ("hey sora", "hey sorah", True),                  # within edit distance 2
    ("hey sora", "hey soda", True),
    ("hey sora", "hay sorah", True),                  # exactly two apart
    ("hey sora", "hey sorrow", False),                # three apart
    ("web agent", "file agent", False),
    ("", "hey", False),
])
def test_two_wake_phrases_sound_alike_by_the_three_rules(a, b, expected):
    assert alike([[a, b]]) == [expected]


@needs_node
def test_the_warning_is_worked_out_from_the_phrases_so_it_goes_when_its_cause_goes():
    got = run_js(f"""
{fns(*PHRASE_FNS)}
var one = alikePairs([{{phrase: "hey sora", who: "A"}}, {{phrase: "hey sorah", who: "B"}}, {{phrase: "web agent", who: "C"}}]);
var gone = alikePairs([{{phrase: "hey sora", who: "A"}}, {{phrase: "web agent", who: "C"}}]);
console.log(JSON.stringify([one.length, gone.length]));
""")
    assert got == [1, 0]
    assert re.search(r"readonly property var alikes: alikePairs\(phrases\)", SRC)
    assert re.search(r"readonly property var phrases: phraseList\(\)", SRC)
    assert page_const("manyPhrases") == 10 and "page.phrases.length > page.manyPhrases" in SRC


# --- the text ----------------------------------------------------------------------------------------------

def test_every_text_the_page_draws_is_plain_text():
    bad = []
    for p in [PAGE, *PIECES]:
        s = scan(p)
        for m in re.finditer(r"\bText \{", s.clean):
            brace = s.clean.index("{", m.start())
            body = s.src[brace:s.closes[brace] + 1]
            if "textFormat: Text.PlainText" not in body:
                bad.append((p.name, s.lineno(m.start())))
        for rich in ("RichText", "MarkdownText", "StyledText", "AutoText"):
            assert rich not in s.src, (p.name, rich)
        # AppText says plain once for all of them, and nothing may say otherwise.
        assert s.src.count("textFormat:") == len(re.findall(r"textFormat: Text\.PlainText", s.src)), p.name
    assert bad == []


def test_the_page_keeps_the_object_name_the_index_registers():
    assert 'objectName: "appAgentApprovals"' in SRC
    assert '"anchor": "appAgentApprovals"' in (ROOT / "ui" / "SettingsIndex.js").read_text()


# --- the Crew map's "switched off" -------------------------------------------------------------------------

@needs_node
def test_the_crew_map_never_calls_an_application_agent_switched_off():
    """isOff() is true for an id with no voice-agent entry or a disabled one;
    an application agent has no entry and no switch, so it was read as off
    (found in the preview: "File agent · switched off")."""
    crew = ROOT / "pages" / "CrewMapPage.qml"
    got = run_js(f"""
var page = {{ appIds: ["file-agent"] }};
function entryOf(id) {{ return id === "sora" ? {{ enabled: false }} : id === "hazel" ? {{ enabled: true }} : null; }}
{function_source(crew, "isOff")}
console.log(JSON.stringify(["main", "file-agent", "sora", "hazel", "gone"].map(isOff)));
""")
    assert got == [False, False, True, False, True]


# --- a failed poll makes the report unreadable ---------------------------------------------------------------

def poll_js(texts) -> dict:
    return run_js(f"""
var page = {{ dropStaleQuestion: function() {{}}, report: null, pollWhy: "" }};
{fns("takeListing")}
var GOOD = JSON.stringify({{ version: 1, readable: true, why: "", folder: "/x", agents: [], refused: [] }});
var seen = [];
{json.dumps(texts)}.forEach(function(t) {{
  takeListing(t === "GOOD" ? GOOD : t);
  seen.push({{ ok: page.report !== null && page.report.readable === true && page.pollWhy === "", why: page.pollWhy,
              keeps: page.report !== null && page.report.folder === "/x" }});
}});
console.log(JSON.stringify(seen));
""")


@needs_node
def test_after_one_good_listing_an_empty_or_malformed_one_makes_the_report_unreadable():
    seen = poll_js(["GOOD", "", "GOOD", "not json at all", "GOOD", "{\"agents\": 3}", "GOOD", "[]", "GOOD"])
    assert [s["ok"] for s in seen] == [True, False, True, False, True, False, True, False, True]
    assert all(s["why"] != "" for s in seen if not s["ok"])
    assert all(s["keeps"] for s in seen), "the last good rows stay on screen to read"


@needs_node
def test_nothing_is_approvable_while_the_last_poll_failed_and_the_card_says_why():
    got = approve_js("var result = approveRefusal(" + json.dumps(_agent()) + "); approve(" + json.dumps(_agent()) + ");",
                     poll_why="agentvoice gave no answer")
    assert got["puts"] == [] and "agentvoice gave no answer" in got["result"]
    assert "enabled: card.refusal === \"\"" in APPROVAL and "readonly property bool reportOk: report !== null && report.readable === true && pollWhy === \"\"" in SRC


# --- the measured wake check on the tab ------------------------------------------------------------------------

@needs_node
def test_the_wake_check_runs_only_on_demand_and_its_result_goes_when_the_phrases_change():
    # Never started by the draw: the one place it runs from is the button's handler.
    s = scan(PAGE)
    starts = [m.start() for m in re.finditer(r"\bwaker\.running\s*=\s*true", s.nocomment)]
    assert [s.handler_of(p) for p in starts] == ["function runWakeCheck"]
    callers = [s.handler_of(m.start()) for m in re.finditer(r"(?<!function )\brunWakeCheck\(", s.nocomment)]
    assert callers == ["onClicked"]
    assert '"agentvoice", "app", "wake-check", "--json"' in SRC
    expr = re.search(r"readonly property var wakeShown: (.*)", SRC).group(1).replace("wakeResult", "page.wakeResult").replace("wakeKey", "page.wakeKey").replace("phraseKey", "page.phraseKey")
    SHOWN_EXPR = expr
    got = run_js(f"""
var page = {{ phraseKey: JSON.stringify(["theo", "hazel"]), wakeResult: null, wakeKey: "" }};
var waker = {{ asked: JSON.stringify(["theo", "hazel"]), out: "" }};
{fns("takeWake", "wakeFindings", "list", "isList")}
page.list = list;
function shown() {{ return {SHOWN_EXPR}; }}
takeWake(JSON.stringify({{ ok: true, why: "", caveat: "c", negatives: 480, baseline: 18, false: 90,
  phrases: [{{ phrase: "hazel", who: "Hazel", heard: true, fired: 72, share: 0.8, large: true }},
            {{ phrase: "juno", who: "Juno", heard: true, fired: 3, share: 0.03, large: false }}] }}));
var out = {{ shown: shown() !== null, findings: wakeFindings(shown()).map(function(p) {{ return p.phrase; }}) }};
page.phraseKey = JSON.stringify(["theo", "hazel", "sage"]);          // a phrase was added
out.afterChange = shown() !== null;
page.phraseKey = JSON.stringify(["theo", "hazel"]);                  // and taken away again
out.afterBack = shown() !== null;
takeWake("garbage");
out.refusal = page.wakeResult.ok === false && page.wakeResult.why !== "";
console.log(JSON.stringify(out));
""")
    assert got == {"shown": True, "findings": ["hazel"], "afterChange": False, "afterBack": True, "refusal": True}
    # The tab says what the numbers are, in the amendment's words, and keeps the count a secondary note.
    assert "page.wakeShown.caveat" in SRC
    assert "page.phrases.length > page.manyPhrases" in SRC


# --- shared renderers ------------------------------------------------------------------------------------------

def _block_with(path: Path, needle: str) -> str:
    """The source of the innermost element block of `path` holding `needle`."""
    s = scan(path)
    pos = s.src.index(needle)
    best = None
    for open_, close in s.closes.items():
        if open_ < pos < close and (best is None or open_ > best[0]):
            best = (open_, close)
    assert best, needle
    return s.src[best[0]:best[1] + 1]


@pytest.mark.parametrize("path, needle", [
    ("ui/Card.qml", "text: card.title"),                  # the card's title
    ("ui/Hint.qml", "textFormat: Text.PlainText"),        # drawn for the card's subtitle
    ("ui/DangerButton.qml", "text: danger.question"),     # the confirmation question
    ("ui/Pill.qml", "text: pill.text"),
    ("ui/SettingRow.qml", "text: row.label"),
])
def test_the_shared_components_manifest_text_reaches_draw_it_as_plain_text(path, needle):
    block = _block_with(ROOT / path, needle)
    assert "textFormat: Text.PlainText" in block, (path, needle)


def test_the_card_subtitle_goes_through_the_plain_hint_and_the_page_header_is_given_no_manifest_text():
    assert re.search(r"Hint \{[^}]*text: card\.subtitle", (ROOT / "ui/Card.qml").read_text(), re.S)
    # ui/PageHeader.qml does not set a text format (AutoText): the page gives it only its own words.
    header = re.search(r"PageHeader \{(.*?)\n  \}", SRC, re.S).group(1)
    assert "modelData" not in header and "page.folder" not in header and "a.name" not in header
    omarchy = Path("/usr/share/omarchy/shell/Ui/Dropdown.qml")
    if omarchy.exists():           # the Crew map's Link to list draws its labels with Text.PlainText
        assert "textFormat: Text.PlainText" in _block_with(omarchy, "text: root.optionLabel(modelData)")


@needs_node
def test_the_level_the_manifest_asks_reaches_the_screen_only_as_agent_voices_own_word():
    got = run_js(f"""
{fns("levelLabel")}
console.log(JSON.stringify(["ask", "edits", "trusted", "<b>Example</b>", "", "ROOT"].map(levelLabel)));
""")
    assert got == ["ask first", "edits", "trusted", "unknown", "unknown", "unknown"]
    # The hint and the dropdown labels are built from the label, never from the raw asked level.
    hint = re.search(r'label: "Permission"\s*note: ([^\n]*)', UI["AppAccess.qml"]).group(1)
    assert "card.askedLevelLabel" in hint and "card.askedLevel " not in hint and "asks.level" not in hint
    assert "askedLevelLabel: page.levelLabel(card.askedLevel)" in UI["AppAccess.qml"]
    assert "card.page.levelsUpTo(card.askedLevel)).map(function(l) { return { value: l, label: card.s.levelLabel(l) } })" in UI["AppAccess.qml"]
    assert "card.askedLevel)" not in hint


def test_the_wake_result_says_what_was_counted_and_the_rule_for_naming_a_phrase():
    assert "woke \" + modelData.fired" in SRC and "modelData.alone" in SRC and "no other phrase you listen for waking" in SRC
    assert "String(page.wakeShown.rule)" in SRC
    assert "baseline" not in SRC
    assert "page.measuredOthers(page.wakeShown) > 0" in SRC, "a result that measured no phrase is not shown as clean"


@needs_node
def test_the_guard_is_released_by_the_value_the_store_holds_not_by_its_being_there():
    """A partly removed, then approved again elsewhere with listening off. Two fresh
    listings show A so (listen off); the store this page holds still has A
    with listening on. Editing B writes nothing until the store matches."""
    A = _entry(1, 1); A["id"] = "agent-a"; A["listen"] = True
    B = _entry(2, 1); B["id"] = "agent-b"
    attempt = [{"id": "agent-a", "serial": 10, "reload": 5}]
    reapproved = dict(A, listen=False)
    rows = [_granted_row(reapproved), _granted_row(B)]
    got = approve_js("setListen('agent-b', false);", approvals=[A, B], attempts=attempt, serial=12, reloads=6, report_rows=rows)
    assert got["puts"] == [] and "agent-a" in got["note"]
    # Same fingerprint and the other fields too: a level, a model.
    for field, a_value, shown in (("level", "edits", "ask"), ("model", "gpt-x", "gpt-y"), ("fingerprint", "%032x" % 99, None)):
        stale = dict(A, **{field: a_value})
        shown_row = _granted_row(A) if field == "fingerprint" else _granted_row(dict(A, **{field: shown}), asks={"level": "trusted"})
        if field == "fingerprint":
            shown_row["approvedFingerprint"] = A["fingerprint"]
        got = approve_js("setListen('agent-b', false);", approvals=[stale, B], attempts=attempt, serial=12, reloads=6,
                         report_rows=[shown_row, _granted_row(B)])
        assert got["puts"] == [], field
    # The store has reloaded to what the listing shows: released.
    got = approve_js("setListen('agent-b', false);", approvals=[reapproved, B], attempts=attempt, serial=12, reloads=6, report_rows=rows)
    assert [e["id"] for e in got["puts"][0][1]] == ["agent-a", "agent-b"]
    # No reload of the settings since the attempt: still held, however the listing reads.
    got = approve_js("setListen('agent-b', false);", approvals=[reapproved, B], attempts=attempt, serial=12, reloads=5, report_rows=rows)
    assert got["puts"] == []


def test_the_page_counts_the_stores_own_change_signal_as_a_reload():
    assert re.search(r"function onCfgChanged\(\) \{ page\.reloads = page\.reloads \+ 1 \}", SRC)
    assert "reload: page.reloads" in SRC


@needs_node
def test_the_none_woke_sentence_speaks_of_the_other_phrases_only_and_needs_one_measured():
    got = run_js(f"""
var page = {{}};
{fns("measuredOthers", "list", "isList")}
page.list = list;
console.log(JSON.stringify([
  measuredOthers({{ ok: true, measured: 1, phrases: [] }}),
  measuredOthers({{ ok: true, measured: 3, phrases: [{{heard: true}}, {{heard: false}}] }}),
  measuredOthers({{ ok: false, phrases: [{{heard: true}}] }})]));
""")
    assert got == [0, 1, 0]
    assert "page.measuredOthers(page.wakeShown) > 0" in SRC and "main_fired" not in SRC


# --- what Claude Code also reads, accepted with the approval (G1 item 26 part 4, T26) ----------

ALSO = {"sentence": "Approval does not cover these files, which Claude Code also reads: x.",
        "digest": "f" * 32, "accepted": False}


@needs_node
def test_approving_on_claude_code_accepts_the_sentence_the_card_showed():
    """Approve writes the digest the report gave with the sentence it drew;
    a card with no sentence (another program) writes "". Mutation: write
    `alsoLoads: ""` in approvalEntry and the first entry fails."""
    entry = approve_js("approve(" + json.dumps(_agent(alsoLoads=ALSO)) + ");")["puts"][0][1][0]
    assert entry["alsoLoads"] == "f" * 32
    other = approve_js("approve(" + json.dumps(_agent(alsoLoads=None)) + ");")["puts"][0][1][0]
    assert other["alsoLoads"] == ""


@needs_node
@pytest.mark.parametrize("bad", [None, "x", {"sentence": "", "digest": "f" * 32},
                                 {"sentence": "s", "digest": "F" * 32},
                                 {"sentence": "s", "digest": "f" * 31},
                                 {"sentence": 3, "digest": "f" * 32}, {"digest": "f" * 32}])
def test_a_sentence_part_the_page_cannot_read_accepts_nothing(bad):
    got = approve_js("var result = alsoLoadsOf(" + json.dumps({"alsoLoads": bad}) + ");")
    assert got["result"] is None
    entry = approve_js("approve(" + json.dumps(_agent(alsoLoads=bad)) + ");")["puts"][0][1][0]
    assert entry["alsoLoads"] == ""


@needs_node
def test_accept_writes_the_digest_into_an_approved_entry_and_nothing_else():
    old = {"id": "web-agent", "fingerprint": FINGERPRINT_A, "level": "edits", "listen": True,
           "program": "claude", "model": "", "effort": "", "alsoLoads": "", "at": "2026-12-01T10:00:00Z"}
    a = _agent(state="approved", approvedFingerprint=FINGERPRINT_A, alsoLoads=ALSO)
    got = approve_js("acceptAlsoLoads(" + json.dumps(a) + ");", approvals=[old])
    (entry,) = got["puts"][0][1]
    assert entry == {**old, "alsoLoads": "f" * 32}
    for no in (_agent(state="unapproved", alsoLoads=ALSO),
               _agent(state="approved", alsoLoads={**ALSO, "accepted": True}),
               _agent(state="approved", alsoLoads=None)):
        assert approve_js("acceptAlsoLoads(" + json.dumps(no) + ");", approvals=[old])["puts"] == []


def test_the_sentence_is_drawn_whole_with_accept_on_a_button():
    # Drawn whole: Approve and Accept save the digest of the full sentence, so
    # no part of it may be cut off (Codex on 291ceb5).
    also = UI["AppAlso.qml"]
    waiting = APPROVAL[APPROVAL.index("// --- what Claude Code also reads"):APPROVAL.index("AppLinks {")]
    for block in (also, waiting):
        assert 'text: card.also !== null ? card.also.sentence : ""' in block
        assert "slice(" not in block and "elide" not in block and "maximumLineCount" not in block
    assert "wrapMode: Text.Wrap" in UI["AppText.qml"] and "elide" not in UI["AppText.qml"]
    assert "onClicked: card.page.acceptAlsoLoads(card.a)" in also and "AppButton {" in also
    # The one button there is a real one: a keyboard stop with a name.
    assert re.search(r"^ActionButton \{", scan(ROOT / "ui" / "AppButton.qml").clean, re.M)
    assert "Approving also accepts these." in waiting


# --- a version 2 agent: its settings first, then the approval -----------------------------------

V2 = json.loads((ROOT / "tests/fixtures/app-agents/v2/report.json").read_text())
FAILURES = json.loads((ROOT / "tests/fixtures/app-agents/v2/report-failures.json").read_text())["cases"]
CHANGE = json.loads((ROOT / "tests/fixtures/app-agents/v2/change.json").read_text())["cases"]


def _v2(agent_id: str) -> dict:
    return next(dict(a) for a in V2["agents"] if a["id"] == agent_id)


@needs_node
def test_a_version_2_agent_is_not_approved_until_its_settings_are_made():
    a = _v2("web-agent")
    got = approve_js("approve(" + json.dumps(a) + ");", report_rows=[a])
    assert got["puts"] == []
    (sent,) = got["changes"]
    assert sent["request"] == {"op": "start", "fingerprint": a["fingerprint"]}
    assert sent["approval"]["entry"]["fingerprint"] == a["fingerprint"] and sent["approval"]["before"] == "null"
    # The entry is a version 2 one: it names its rules, even when it has none.
    assert sent["approval"]["entry"]["rules"] == []
    file_agent = FAILURES["changed"]["agents"][0]
    rules = approve_js("var result = approvalEntry(" + json.dumps(file_agent) + ", null, 't').rules;")["result"]
    assert rules == file_agent["approvedRules"]
    # A version 1 entry has no such key: that is how the daemon tells them apart.
    assert "rules" not in approve_js("approve(" + json.dumps(_agent()) + ");")["puts"][0][1][0]


@needs_node
def test_an_agent_that_goes_back_to_version_1_and_drops_its_rules_still_asks_the_daemon():
    a = _agent(state="changed", format=1, approvedRules=[{"key": "k", "rule": "paths.never", "label": "Never touch"}])
    got = approve_js("approve(" + json.dumps(a) + ");", report_rows=[a])
    assert got["puts"] == [] and got["changes"][0]["request"]["op"] == "start"


@needs_node
@pytest.mark.parametrize("now, why", [
    ({}, ""),
    ({"fingerprint": "d" * 32}, "It changed while"),
    ({"state": "refused"}, "It changed while"),
    ({"state": "approved"}, "It changed while"),
    ({"approvedFingerprint": "b" * 32}, "It changed while"),
    ({"granted": {"level": "ask", "listen": False}}, "It changed while"),
    (None, "It changed while"),
])
def test_the_frozen_approval_is_written_only_while_the_row_is_still_the_one_approved(now, why):
    a = _v2("web-agent")
    rows = [] if now is None else [{**a, **now}]
    frozen = approve_js("approve(" + json.dumps(a) + ");", report_rows=[a])["changes"][0]["approval"]
    got = approve_js("var result = finishApproval('web-agent', " + json.dumps(frozen) + ");", report_rows=rows)
    if why == "":
        assert got["result"] == "" and got["puts"][0][1] == [frozen["entry"]]
    else:
        assert got["result"].startswith(why) and got["puts"] == []


@needs_node
def test_the_frozen_approval_gives_way_to_an_entry_saved_meanwhile_and_to_every_other_refusal():
    a = _v2("web-agent")
    frozen = approve_js("approve(" + json.dumps(a) + ");", report_rows=[a])["changes"][0]["approval"]
    call = "var result = finishApproval('web-agent', " + json.dumps(frozen) + ");"
    other = {"id": "web-agent", "fingerprint": "e" * 32, "level": "ask", "listen": False}
    got = approve_js(call, approvals=[other], report_rows=[a])
    assert got["puts"] == [] and "saved approval changed" in got["result"]
    for blocked in ({"job": {"id": "x"}}, {"poll_why": "no answer"}):
        got = approve_js(call, report_rows=[a], **blocked)
        assert got["puts"] == [] and got["result"] != "", blocked


@needs_node
def test_with_agent_voice_off_a_version_2_agent_cannot_be_approved_and_the_card_says_so():
    a = _v2("web-agent")
    got = approve_js("var result = approveRefusal(" + json.dumps(a) + "); approve(" + json.dumps(a) + ");",
                     report_rows=[a], service=False)
    assert got["changes"] == [] and got["puts"] == [] and "Turn Agent Voice on" in got["result"]
    # A version 1 one still can, as it always could.
    assert len(approve_js("approve(" + json.dumps(_agent()) + ");", service=False)["puts"]) == 1


# --- changing its settings ------------------------------------------------------------------------

CHANGE_FNS = ("dropStaleQuestion", "changeRefusal", "unclear", "ruleSense", "isList", "list", "plain", "validId", "valueWords", "partOf", "loosenRows", "refuseChange", "change",
              "changeReplied", "showSaved", "confirmAsked", "undoDone", "nameOf")


def change_js(body: str, rows=None, service=True, **page) -> dict:
    return run_js(f"""
var Qt = {{ callLater: function(f) {{}} }};
var confirmBox = {{ visible: false, takeFocus: null }}, changeLimit = {{ restart: function() {{}}, stop: function() {{}} }};
var runs = [], refreshes = 0;
var changer = {{ command: null, line: "", out: "", get running() {{ return false }}, set running(v) {{ if (v) runs.push([changer.command, changer.line]); }} }};
var page = {{ changing: null, finishing: null, asking: null, done: null, trouble: null, settled: 0, changesDone: 0, offWords: "Turn it on.", heard: null,
  reportOk: true, job: null, pendingRevokes: function() {{ return []; }}, kept: [], keepWords: function(t) {{ page.kept.push(t) }},
  rows: {json.dumps(rows if rows is not None else V2["agents"])}, s: {{ serviceActive: {json.dumps(service)} }},
  rowOf: function(id) {{ return page.rows.filter(function(r) {{ return r.id === id }})[0] || null }},
  refresh: function() {{ refreshes++ }} }};
{fns(*CHANGE_FNS)}
{json.dumps(list(CHANGE_FNS))}.forEach(function(n) {{ page[n] = eval(n); }});
Object.assign(page, {json.dumps(page)});
Object.defineProperty(page, "shownDone", {{get: function() {{
  return page.proposalResult ? (page.proposalResult.ok ? page.proposalResult : null) : page.done;
}} }});
function reply(text, code) {{ changeReplied(text, code, page.changing); }}
{body}
console.log(JSON.stringify({{ runs: runs, asking: page.asking, done: page.done, trouble: page.trouble, settled: page.settled,
  kept: page.kept, changing: page.changing, changes: page.changesDone, refreshes: refreshes, finished: page.finishing ? [page.finishing.id] : [] }}));
""")


def _reply(name: str) -> str:
    return "reply(" + json.dumps(json.dumps(CHANGE[name]["out"])) + f", {CHANGE[name]['exit']});"


def _send(name: str, approval="null") -> str:
    return f"change({json.dumps(CHANGE[name]['id'])}, {json.dumps(CHANGE[name]['in'])}, {approval});"


@needs_node
@pytest.mark.parametrize("name", sorted(CHANGE))
def test_every_answer_in_the_contract_is_told_to_the_person(name):
    got = change_js(_send(name) + _reply(name))
    (argv, line), = got["runs"]
    assert argv == ["agentvoice", "app", "change", CHANGE[name]["id"]] and json.loads(line) == CHANGE[name]["in"]
    assert line.endswith("\n") and line.count("\n") == 1
    out = CHANGE[name]["out"]
    assert got["changing"] is None and got["refreshes"] == 1 and got["changes"] == 1
    if out["ok"]:
        assert got["done"]["said"] == (out["said"] or "Saved.") and got["done"]["undo"] == out["undo"]
        assert got["trouble"] is None and got["asking"] is None
    elif out["code"] == "loosens":
        assert got["asking"]["why"] == out["why"] and got["asking"]["confirm"] == out["confirm"] and got["done"] is None
        assert got["settled"] == 1
    else:
        assert got["trouble"]["why"] == out["why"] and got["done"] is None and got["settled"] == 1


@needs_node
def test_an_answer_for_an_agent_that_is_not_shown_any_more_is_said_at_the_top():
    for name, words in (("stale", "Not saved for File agent: It changed since"), ("set-loosens", "Not saved yet for File agent: it asks you")):
        away = change_js(_send(name) + _reply(name), chosen="watcher")["kept"]
        assert len(away) == 1 and away[0].startswith(words), away
        assert change_js(_send(name) + _reply(name), chosen=CHANGE[name]["id"])["kept"] == []


@needs_node
def test_an_answer_comes_back_with_the_setting_it_is_of():
    """So a question or an Undo stands by its setting though another agent was
    looked at meanwhile (ui/parts/SettingsSections)."""
    about = {"item": "", "key": "limit"}
    send = f"change('file-agent', {json.dumps(CHANGE['set']['in'])}, null, {json.dumps(about)});"
    away = {"chosen": "watcher"}
    assert change_js(send + _reply("set"), **away)["done"]["about"] == about
    asked = change_js(send + _reply("set-loosens"), **away)
    assert asked["asking"]["about"] == about
    got = change_js(send + _reply("set-loosens") + "confirmAsked();" + _reply("set"))
    assert got["done"]["about"] == about and got["asking"] is None
    got = change_js(send + _reply("set") + "undoDone();", chosen="file-agent")
    assert got["changing"]["about"] == about
    # One of no setting (Start again, Approve) carries none.
    assert change_js(_send("reset") + _reply("reset"))["asking"]["about"] is None


@needs_node
def test_a_question_goes_with_the_state_it_was_asked_of():
    ask = _send("set") + _reply("set-loosens")
    assert change_js(ask + "dropStaleQuestion();")["asking"] is not None
    for then in ('fingerprint: "e"', 'state: "changed"'):
        # Back as it was, it is not asked again.
        got = change_js(ask + "var was = page.rows; page.rows = was.map(function(r) { return Object.assign({}, r, { " + then
                        + " }) }); dropStaleQuestion(); page.rows = was; dropStaleQuestion();")
        assert got["asking"] is None and got["trouble"]["code"] == "stale" and len(got["runs"]) == 1, then
    # A listing that failed says nothing of it.
    assert change_js(ask + "page.reportOk = false; page.rows = []; dropStaleQuestion();")["asking"] is not None


@needs_node
def test_a_question_is_not_lost_to_another_agents_revoke():
    reply, other, same = _reply("set-loosens"), 'page.job = { id: "watcher" };', 'page.job = { id: "file-agent" };'
    assert change_js(_send("set") + other + reply)["asking"] is not None
    assert change_js(_send("set") + same + reply)["asking"] is None
    # Pressed meanwhile, nothing is sent, why is said, and it is still there after.
    got = change_js(_send("set") + reply + other + "confirmAsked();")
    assert got["asking"] is not None and len(got["runs"]) == 1 and "revoke" in got["trouble"]["why"]
    got = change_js(_send("set") + reply + other + "confirmAsked(); page.job = null; confirmAsked();")
    assert got["asking"] is None and len(got["runs"]) == 2


@needs_node
def test_what_is_not_known_is_never_called_not_saved():
    away = change_js(_send("set") + "reply('', -1);", chosen="watcher")["kept"]
    assert len(away) == 1 and away[0].startswith("For File agent: No clear answer") and "Not saved" not in away[0]
    # Nor where the daemon says so itself, or that it was saved after all.
    for why in ("No answer came back, so it may or may not be saved. Look again.", "It was saved, but it needs a look. Confirm it on this page."):
        lost = change_js(_send("set") + "reply(" + json.dumps(json.dumps({"ok": False, "code": "failed", "why": why})) + ", 1);", chosen="watcher")
        assert lost["kept"] == ["For File agent: " + why]
        bare = change_js(_send("set") + "reply(" + json.dumps(json.dumps({"ok": False, "why": why})) + ", 1);")
        assert bare["trouble"] == {"id": "file-agent", "why": why, "code": "unknown"}
    assert "page.unclear(page.trouble.code)" in SRC
    # A refusal without its reason is no clear answer either.
    assert change_js(_send("set") + "reply('{\"ok\": false}', 1);")["trouble"]["code"] == "unknown"


@needs_node
def test_a_good_listing_after_a_failed_one_drops_a_question_that_is_out_of_date():
    row = {"id": "file-agent", "state": "approved", "fingerprint": "b"}
    good = json.dumps(json.dumps({"agents": [row], "refused": []}))
    got = run_js(f"""
var page = {{ reportText: "", report: null, pollWhy: "it failed", settled: 0, listingSerial: 0, reportOk: false,
  asking: {{ id: "file-agent", state: "approved", request: {{ fingerprint: "a" }} }}, refused: [],
  rowOf: function() {{ return page.report.agents[0] }} }};
function refuseChange(id, why, code) {{ page.refused.push([id, code]) }}
{fns("takeListing", "dropStaleQuestion")}
page.dropStaleQuestion = function() {{ page.reportOk = page.report !== null && page.pollWhy === ""; dropStaleQuestion() }};
takeListing({good});
console.log(JSON.stringify([page.asking, page.refused]));
""")
    assert got == [None, [["file-agent", "stale"]]]


def test_the_card_says_what_approving_switches_on_and_whose_it_is():
    """An example to say can differ from the wake phrase, and approving listens
    for that one by default: both, and the id, are on the card."""
    assert "Once approved, saying “" in APPROVAL and "card.a.wakePhrase" in APPROVAL and "card.page.wakesThen(card.a)" in APPROVAL
    assert function_source(PAGE, "wakesThen").count("approvalEntry(a, counted(a.id)") == 1
    assert '{ label: "ID", asks: aid' in APPROVAL
    # Folded away only once it is approved.
    assert "readonly property bool whole: !approved || recordOpen" in APPROVAL and "visible: card.whole" in APPROVAL


@needs_node
def test_the_card_names_an_ignore_file_only_where_there_is_one():
    # `asks.excludedPaths` is only yes or no; the manifest says which.
    got = state_js("fmtExcluded(a.v)", [{"v": v} for v in ({}, {"ignoreFile": "private-paths"}, True, None, False)])
    assert ["ignore file" in g for g in got] == [False, True, False, False, False]
    assert ["built-in list" in g for g in got] == [True, True, True, False, False]
    assert "page.fmtExcluded(a.manifest && a.manifest.excludedPaths ?" in SRC


@needs_node
def test_a_loosening_goes_through_only_with_the_token_and_its_words_are_whole():
    long = "This throws it all away. " * 30 + "Its list of watches can't be read either, so those watches will stop."
    out = {**CHANGE["reset"]["out"], "why": long, "loosens": [
        {"key": "neverTouch", "label": "Never touch", "was": ["~/a", "~/b"], "now": []},
        {"key": "folderMap", "label": "Keep your folder map current", "was": False, "now": None},
        {"key": "limit", "label": "Files", "was": None, "now": 5}]}
    got = change_js(_send("set") + "reply(" + json.dumps(json.dumps(out)) + ", 1); confirmAsked();")
    assert json.loads(got["runs"][1][1]) == {**CHANGE["set"]["in"], "confirm": "c" * 32}
    got = change_js(_send("set") + "reply(" + json.dumps(json.dumps(out)) + ", 1);")
    assert got["asking"]["why"] == long and len(got["runs"]) == 1
    assert [(r["was"], r["now"]) for r in got["asking"]["rows"]] == [
        ("~/a\n~/b", "None"), ("Off", "gone, it no longer has this setting"), ("not known", "5")]
    confirm = UI["AppConfirm.qml"]
    assert "slice(" not in confirm and "elide" not in confirm and "maximumLineCount" not in confirm
    # A token that is not one is a refusal, not a question.
    bad = {**out, "confirm": "yes"}
    got = change_js(_send("set") + "reply(" + json.dumps(json.dumps(bad)) + ", 1);")
    assert got["asking"] is None and got["trouble"] is not None


@needs_node
def test_no_answer_is_never_said_as_saved_and_one_request_runs_at_a_time():
    good = json.dumps(CHANGE["set"]["out"])
    for reply, code in (("", 1), ("not json", 0), ("[]", 0), ('{"ok": "true"}', 0), ('{"ok": true}', 0),
                        ('{"ok": true, "rev": "8", "said": "Saved.", "undo": null}', 0), ('{"ok": true, "rev": 8, "said": "Saved."}', 0),
                        ('{"ok": true, "rev": 8, "said": "", "undo": "invalid"}', 0), ('{"ok": true, "rev": 8, "said": "", "undo": {"op": "invalid"}}', 0), ('{"ok": true, "rev": 8, "said": "", "undo": []}', 0), (good, 1), (good, -1)):
        got = change_js(_send("set") + f"reply({json.dumps(reply)}, {code});")
        assert got["done"] is None and "not known" in got["trouble"]["why"] and got["settled"] == 1, reply
        assert got["trouble"]["code"] == "unknown"      # never worded as refused
    got = change_js(_send("set") + _send("stop"))
    assert len(got["runs"]) == 1 and got["settled"] == 1 and "Still saving" in got["trouble"]["why"]
    got = change_js(_send("set"), service=False)
    assert got["runs"] == [] and got["trouble"]["code"] == "off"
    for held in ({"reportOk": False}, {"job": {"id": "x"}}, {"finishing": {"id": "x"}}):
        got = change_js(_send("set"), **held)
        assert got["runs"] == [] and got["trouble"]["why"] != "" and got["settled"] == 1, held
        # A question left open, and an Undo, are held by the same guard.
        got = change_js("page.asking = " + json.dumps({"id": "file-agent", "request": CHANGE["set"]["in"], "confirm": "c" * 32,
                                                       "state": "approved", "approval": None}) + "; confirmAsked();", **held)
        assert got["runs"] == [], held
        got = change_js("page.done = " + json.dumps({"id": "file-agent", "undo": CHANGE["set"]["out"]["undo"]}) + "; undoDone();",
                        chosen="file-agent", **held)
        assert got["runs"] == [] and got["trouble"] is not None, held
    # Under an approval that has gone, or for files that changed since.
    for now in ({"state": "unapproved"}, {"fingerprint": "e" * 32}):
        got = change_js("page.asking = " + json.dumps({"id": "file-agent", "request": CHANGE["set"]["in"], "confirm": "c" * 32,
                                                       "state": "approved", "approval": None}) + "; confirmAsked();", rows=[{**_v2("file-agent"), **now}])
        assert got["runs"] == [] and got["trouble"] is not None, now
        # And the question is spent: a refusal never leaves it there to press again.
        assert got["asking"] is None, now
    # An answer to a change given up on is not the next one's.
    late = change_js(_send("set") + "var old = page.changing; reply('', -1);" + _send("set")
                     + f"changeReplied({json.dumps(good)}, 0, old);")
    assert late["done"] is None and late["changing"] is not None
    for bad in ("--all", "../x", "", "a b"):
        assert change_js(f"change({json.dumps(bad)}, {{}}, null);")["runs"] == []


@needs_node
def test_the_approval_is_finished_only_by_a_start_that_worked():
    frozen = json.dumps({"entry": {}, "before": "null"})
    assert change_js(_send("start", frozen) + _reply("start"))["finished"] == ["web-agent"]
    # And while it waits for its listing nothing else is sent.
    assert len(change_js(_send("start", frozen) + _reply("start") + _send("set"))["runs"]) == 1
    asked = change_js(_send("start", frozen) + _reply("reset"))
    assert asked["finished"] == [] and asked["asking"]["approval"] is not None
    assert change_js(_send("start", frozen) + _reply("stale"))["finished"] == []
    done = change_js(_send("start", frozen) + _reply("reset") + "confirmAsked();" + _reply("start"))
    assert done["finished"] == ["web-agent"]


def test_the_second_question_is_answered_only_on_its_own_card():
    """`confirm` is sent by confirmAsked() and by nothing else, and only the
    confirm card's own button reaches that."""
    s = scan(PAGE)
    assert [s.handler_of(m.start()) for m in re.finditer(r"confirm: q\.confirm", s.nocomment)] == ["function confirmAsked"]
    calls = [s.handler_of(m.start()) for m in re.finditer(r"(?<!function )\bconfirmAsked\(", s.nocomment)]
    # At the top of the box, or under the setting it is about (ui/parts/PartSlot).
    assert calls == ["onConfirmed", "onQuestionConfirmed"]
    slot = scan(ROOT / "ui/parts/PartSlot.qml")
    assert [slot.handler_of(m.start()) for m in re.finditer(r"\banswer\([^)]*true\)", slot.nocomment)] == ["onConfirmed"]
    board = scan(ROOT / "ui/parts/SettingsSections.qml")
    assert [board.handler_of(m.start()) for m in re.finditer(r"(?<!signal )\bquestionConfirmed\(", board.nocomment)] == ["function answer"]
    undos = [s.handler_of(m.start()) for m in re.finditer(r"(?<!function )\bundoDone\(", s.nocomment)]
    # The page's own line, or the setting it was about (ui/parts/PartHead).
    assert undos == ["onActed", "onUndoWanted"]
    c = scan(ROOT / "ui" / "AppConfirm.qml")
    emits = [c.handler_of(m.start()) for m in re.finditer(r"ask\.confirmed\(\)", c.nocomment)]
    assert emits == ["onClicked"]


@needs_node
def test_proposal_results_and_undo_survive_replacing_the_settings_page():
    settings = ROOT / "Settings.qml"
    names = ["permitReplied", "rememberProposal"]
    methods = "\n".join(function_source(settings, n) for n in names)
    got = run_js(f"""
var appProposalResults = {{}}, pageItem = null, answerFor = "a", answerVerdict = "allow",
    answerNote = "", answerFailed = false, noteRequest = false, opened = true, mode = "settings";
var proposal = {{kind: "change", who: "file-agent"}}, request = proposal;
function nextCard() {{}} function hideCard() {{}} function showWaiting() {{}}
{methods}
var undo = {{op: "set", rev: 3, values: {{answers: 5}}}};
permitReplied("a", JSON.stringify({{ok: true, said: "Saved first.", undo: undo}}), proposal);
answerFor = "b"; mode = "permission"; request = {{kind: "change", who: "watcher"}};
permitReplied("b", JSON.stringify({{ok: true, said: "Saved second.", undo: undo}}), request);
answerFor = "c"; request = {{kind: "change", who: "web-agent"}};
permitReplied("c", JSON.stringify({{ok: false, text: "The choices changed."}}), request);
answerFor = "d"; mode = "settings"; proposal = {{kind: "change", who: "notes-helper"}}; request = proposal;
permitReplied("d", "", proposal);
// Another card took the screen before this yes was answered.
answerFor = ""; request = {{}};
permitReplied("e", JSON.stringify({{ok: true, said: "Saved late.", undo: undo}}), {{kind: "change", who: "late-one"}});
console.log(JSON.stringify(appProposalResults));
""")
    assert got[":file-agent"]["said"] == "Saved first."
    assert got[":watcher"]["said"] == "Saved second."
    assert got[":watcher"]["undo"] == got[":file-agent"]["undo"] == {"op": "set", "rev": 3, "values": {"answers": 5}}
    assert "The choices changed." in got[":web-agent"]["why"]
    assert got[":notes-helper"]["why"].startswith("No answer came back")
    assert got[":late-one"]["said"] == "Saved late."
    restored = {**got[":file-agent"], "undo": CHANGE["set"]["out"]["undo"], "about": None}
    assert change_js("undoDone();", chosen="file-agent", proposalResult=restored)["changing"]["request"] == restored["undo"]


@needs_node
def test_dismissing_a_failed_proposal_looks_up_the_older_pending_card():
    methods = "\n".join(function_source(ROOT / "Settings.qml", n) for n in ("dismiss", "nextCard", "probeReplied"))
    got = run_js(f"""
var mode = "permission", answered = true, request = {{id: "b", kind: "change"}},
    answerFor = "b", answerFailed = true, cardExpired = false, cardWaits = false,
    vState = "listening", opened = true, probeSeq = 4, root = {{}};
var calls = [];
function hideCard() {{ calls.push("hide"); opened = false; }}
function open(payload) {{ calls.push(JSON.parse(payload)); }}
var probeProc = {{createObject: function(parent, args) {{ calls.push(args.command); return args; }}}};
{methods}
dismiss();
if (probeSeq > 4) probeReplied(probeSeq, JSON.stringify({{id: "a"}}), "b", false);
request = {{id: "t", kind: "tool"}}; answerFor = "t"; answerFailed = true; mode = "permission"; opened = true;
var seqBefore = probeSeq;
dismiss();
if (probeSeq > seqBefore) probeReplied(probeSeq, JSON.stringify({{id: "a"}}), "t", false);
console.log(JSON.stringify(calls));
""")
    assert got == ["hide", ["agentvoice", "pending"], {"mode": "permission", "id": "a"},
                   "hide", ["agentvoice", "pending"], {"mode": "permission", "id": "a"}]


@needs_node
def test_a_card_the_daemon_took_down_leaves_without_an_answer():
    methods = "\n".join(function_source(ROOT / "Settings.qml", n) for n in ("goneReplied", "expireCard"))
    got = run_js(f"""
var cardUp = true, answered = false, cardExpired = false, cardWithdrawn = false, answerFor = "",
    secondsLeft = 60, appProposalResults = {{}}, withdrawnWords = "Withdrawn.", sent = 0;
var request = {{id: "a", kind: "change", who: "watcher", timeout: 120}}, proposal = request;
function answer() {{ sent++; }}
{methods}
var seen = [];
["", "not json", "[]", JSON.stringify({{id: "a"}})].forEach(function(t) {{ goneReplied("a", t); seen.push(proposal !== null); }});
goneReplied("b", "{{}}"); seen.push(proposal !== null);
secondsLeft = 1; goneReplied("a", "{{}}"); seen.push(proposal !== null);
secondsLeft = 60; answered = false; cardUp = false; goneReplied("a", "{{}}"); seen.push(proposal !== null);
cardUp = true; goneReplied("a", "{{}}");
var page = [proposal, appProposalResults[":watcher"].why];
request = {{id: "t", kind: "tool", timeout: 120}}; goneReplied("t", "{{}}");
console.log(JSON.stringify([seen, page, cardExpired, cardWithdrawn, answered, sent]));
""")
    assert got == [[True] * 7, [None, "Withdrawn."], True, True, True, 0]


@needs_node
def test_a_failed_second_confirmation_shows_the_daemon_error():
    proposal = scan(ROOT / "ui" / "AppProposal.qml")
    start = proposal.src.rindex("AppText {", 0, proposal.src.index('objectName: "proposalWhy"'))
    reason = proposal.src[start:proposal.closes[start + len("AppText ")]].split("text:", 1)[1].strip()
    got = run_js(f"""
var card = {{shown: true, sure: true, who: "Watcher", reader: "", request: {{}},
             s: {{mayAllow: false, answered: true, answerFailed: true, answerNote: "The choices changed."}}}};
console.log(JSON.stringify({reason}));
""")
    assert got == "The choices changed."


def test_a_long_proposal_scrolls_its_details_with_the_actions_outside():
    proposal = scan(ROOT / "ui" / "AppProposal.qml")
    start = proposal.clean.index("{", proposal.clean.index("Flickable {"))
    detail = proposal.src[start:proposal.closes[start]]
    for name in ("proposalSaid", "proposalTitle", "proposalLoosens", "proposalWhy"):
        assert f'objectName: "{name}"' in detail
    assert 'objectName: "proposalSure"' not in detail
    assert 'objectName: "proposalNo"' not in detail
    assert "activeFocusOnTab: interactive" in detail and "Accessible.name:" in detail
    assert "actions.height" in detail and "clock.height" in detail
    assert "onSureChanged: if (sure) scroll.showReason()" in proposal.src
    assert detail.index('objectName: "proposalWhy"') > detail.index("model: card.rows")


def test_unreadable_watches_expose_the_existing_confirmed_reset():
    recovery = SRC.split('objectName: "appChoices"', 1)[1].split("StayPut {", 1)[0]
    assert 'lostWatches: agentBox.approved && sections.jobs.state === "unreadable"' in recovery
    assert "resetNeeded: lost || lostWaiting || lostWatches" in recovery
    assert 'action: resetNeeded ? "Start again"' in recovery
    assert 'choicesNotice.resetNeeded ? "reset" : "start"' in recovery
    assert "replaces all its saved choices and rules" in recovery
    adder = UI["JobListPart.qml"].split("Adder {", 1)[1]
    assert 'visible: part.jobs.state === "ok"' in adder


@needs_node
def test_a_watch_request_is_refused_before_queueing_when_the_mic_is_lent():
    got = run_js(f"""
var queued = [], notices = [];
var page = {{s: {{vState: "yielded", serviceActive: true}}}};
var teller = {{running: false, start: function(id, argv, line, notice) {{ queued.push([id, argv, line, notice]); }}}};
function refuseChange(id, why) {{ notices.push([id, why]); }}
{fns("validId", "tellRefusal", "tell")}
tell("watcher", "a sample download");
var whileLent = queued.length;
page.s.vState = "listening";
tell("watcher", "a sample download");
console.log(JSON.stringify({{whileLent: whileLent, queued: queued, notices: notices}}));
""")
    assert got["whileLent"] == 0
    assert "microphone" in got["notices"][0][1]
    assert got["queued"] == [["watcher", ["agentvoice", "type", "watcher", "--line", "--literal"],
                              "a sample download\n", "Watch request queued."]]
    # Validate before Adder.send() closes the field and emits the request.
    assert "if (part.board.tellWhy !== \"\") return { why: part.board.tellWhy }" in UI["JobListPart.qml"]


# --- what the page says about it -------------------------------------------------------------------

@needs_node
def test_talk_notice_stops_after_capture_and_shows_a_matching_drop():
    got = run_js(f"""
var idle = {{state: "listening", who: "", dropped: null}};
var page = {{s: {{talkStatus: idle}}, heard: null}};
var talkNoticeLimit = {{restart: function() {{}}, stop: function() {{}}}};
{fns("plain", "told", "updateTalkNotice")}
var job = {{id: "watcher", launched: true, talk: true, at: 5, ok: "Listening. Say what to change."}};
told(job, 0, "", "");
var waiting = page.heard.said;
updateTalkNotice({{state: "capture", who: "file-agent"}});
var otherCapture = page.heard.said;
updateTalkNotice({{state: "capture", who: "watcher"}});
var listening = page.heard.said;
updateTalkNotice(idle);
var finished = page.heard;
told(job, 0, "", "");
updateTalkNotice({{state: "listening", who: "", dropped: {{id: "watcher", at: 4, text: "Old drop."}}}});
var oldDrop = page.heard.said;
updateTalkNotice({{state: "yielded", who: "", dropped: {{id: "watcher", at: 6, text: "The microphone was lent out."}}}});
console.log(JSON.stringify([waiting, otherCapture, listening, finished, oldDrop, page.heard.said]));
""")
    assert got == ["Waiting for the microphone…", "Waiting for the microphone…",
                   "Listening. Say what to change.", None, "Waiting for the microphone…",
                   "The microphone was lent out."]


STATE_FNS = ("fmtExcluded", "isList", "list", "plain", "validId", "focusedOnly", "heldOf", "readyOf", "alsoLoadsOf", "choiceState",
             "itemList", "cardState", "valueWords", "personOnly", "heldLine", "holdState")


def state_js(expr: str, rows) -> list:
    return run_js(f"""
var page = {{ settled: 0 }};
{fns(*STATE_FNS)}
{json.dumps(list(STATE_FNS))}.forEach(function(n) {{ page[n] = eval(n); }});
console.log(JSON.stringify({json.dumps(rows)}.map(function(a) {{ return {expr}; }})));
""")


@needs_node
def test_enforced_is_said_only_when_the_report_says_so():
    every = V2["agents"] + [a for c in FAILURES.values() for a in c["agents"]]
    assert state_js("heldOf(a).state", every) == [a["held"]["state"] for a in every]
    odd = [{**V2["agents"][0], "held": {"state": s}} for s in ("Enforced", "", None, "yes", True)]
    assert state_js("heldOf(a).state", odd) == ["no"] * 5
    # From an Agent Voice with no `held`: its support table, every rule of it.
    old = {k: v for k, v in _v2("old-agent").items() if k not in ("held", "format")}
    holes = {**old, "backend": {**old["backend"], "person": {**old["backend"]["person"], "tools": "refused: x"}}}
    empty = {**old, "backend": {**old["backend"], "person": {"tools": "enforced"}}}
    silent = {**old, "format": 2}
    focused = {**old, "backend": {**old["backend"], "focused": True}}
    waiting = {**old, "state": "unapproved"}
    assert state_js("heldOf(a).state", [old, holes, empty, focused, waiting, silent]) == ["enforced", "no", "no", "told", "no", "no"]
    for name, text in UI.items():
        if '"Its rules are enforced"' in text:
            assert name == "AppHeld.qml"


@needs_node
def test_a_link_counts_for_nothing_on_a_focused_program_unless_the_report_says_the_switch_is_on():
    a = {**_v2("visualizer")}
    assert a["backend"]["focused"]
    rows = [a, {**a, "askAnyway": None}] + [{**a, "askAnyway": {"open": True, "on": on, "digest": "d" * 32, "why": ""}} for on in (False, "true", 1, True)]
    assert state_js("personOnly(a)", rows) == [True] * 5 + [False]
    # Shut, or a report that does not say: whatever is saved, nobody else may.
    shut = [{**a, "askAnyway": {"on": True, "digest": "d" * 32, "why": "", **o}} for o in ({}, {"open": False}, {"open": 1})]
    assert state_js("personOnly(a)", shut) == [True] * 3
    assert state_js("personOnly(a)", [{**_v2("file-agent"), "askAnyway": None}]) == [False]
    assert state_js("heldLine(a)", [a, {**a, "held": {**a["held"], "line": "Held to its folders only"}}, {**a, "held": None}]) == [
        "", "Held to its folders only", ""]


def test_the_whole_warning_is_beside_approve_and_the_top_link_starts_folded():
    assert "AppHeldLine { id: heldWhole; visible: card.canApprove; s: card.s; agent: card.a; full: true;" in APPROVAL
    # And drawn here where that line draws nothing.
    assert "heldWhole.implicitHeight === 0 && card.a.held ? card.page.plain(card.a.held.disclosure)" in APPROVAL
    assert "full:" not in UI["AppHero.qml"].split("AppHeldLine {", 1)[1].split("}", 1)[0]
    assert "full" not in SRC[SRC.index("AppHeldLine {"):].split("}")[0]
    # Approving never carries the switch over from the entry before it.
    assert "askAnyway" not in function_source(PAGE, "approvalEntry")


@needs_node
def test_a_card_says_when_it_waits_or_cannot_start():
    rows = V2["agents"] + [FAILURES[k]["agents"][0] for k in ("refused", "changed", "misfit", "missing")]
    words = dict(zip([a["id"] + a["state"] + a["choices"]["state"] for a in rows],
                     state_js("[cardState(a).word, cardState(a).problem !== '']", rows)))
    assert words == {"file-agentapprovedok": ["ready", False], "notes-helperapprovedunreadable": ["can't start", True],
                     "old-agentapprovednone": ["ready", False], "visualizerapprovedok": ["can't start", True],
                     "watcherapprovedok": ["2 watches", False], "web-agentunapprovedmissing": ["waits for you", True],
                     "web-agentrefusednone": ["refused", True], "file-agentchangedold": ["changed, waits for you", True],
                     "file-agentapprovedmisfit": ["can't start", True], "file-agentapprovedmissing": ["can't start", True]}


@needs_node
def test_a_saved_watch_is_counted_without_claiming_it_is_running():
    watcher = _v2("watcher")
    item = {"id": "sample", "state": "not being watched now", "tone": "active"}
    done = {"id": "done", "state": "finished 2 min ago", "tone": "active"}
    assert state_js("cardState(a).word", [{**watcher, "items": {"watch": {"list": [item, done]}}}]) == ["1 watch"]


@needs_node
def test_one_listing_failing_for_want_of_page_falls_back_and_a_stale_one_is_read_again():
    got = run_js(f"""
var lister = {{ out: "", code: 0, since: 0, busy: true }}, took = [], again = 0, wrote = [];
var page = {{ readAgain: false, attempts: [], pendingRevokes: function() {{ return [] }}, watchDisagreement: function() {{}}, settleApproval: function() {{}}, askPage: true, changing: null, finishing: null, changesDone: 0, refuseChange: function() {{}}, finishApproval: function(id) {{ wrote.push([id, took.length]); return "" }}, refresh: function() {{ again++ }}, takeListing: function(t) {{ took.push(t) }} }};
{fns("listed", "listingEnded")}
page.listingEnded = listingEnded;
var out = [];
function go(o) {{ Object.assign(lister, {{ out: "x", code: 0, since: page.changesDone }}, o); listed(); out.push([took.length, again, page.askPage]); }}
go({{}});
go({{ code: 2, out: "" }});
go({{ code: 2, out: "" }});
page.finishing = {{ id: "web-agent", approval: {{}} }};
page.changesDone = 1; go({{ since: 0 }});
page.changing = {{}}; go({{}});
var early = wrote.length;
page.changing = null; go({{}}); go({{}});
console.log(JSON.stringify([out, early, wrote]));
""")
    got, early, wrote = got
    # An approval waits for a listing begun after its settings were made, and is written once.
    assert early == 0 and wrote == [["web-agent", 3]]
    # taken; asked again without --page; a second failure is a failure; one begun before a change ended
    # is read again; one that ended during a change waits for its answer.
    assert got == [[1, 0, True], [1, 1, False], [2, 1, False], [2, 2, False], [2, 2, False],
                   [3, 2, False], [4, 2, False]]


@needs_node
def test_a_new_listing_never_starts_over_the_answer_of_the_last_one():
    """The answer is taken a moment after the process stops. A refresh in
    between (a change ended) waits, or the old answer would be read as begun
    after that change and an approval written from it."""
    got = run_js(f"""
var lister = {{ out: "", code: 0, since: 0, busy: false, starts: 0, set running(v) {{ if (v) lister.starts++; }} }}, took = [];
var page = {{ readAgain: false, askPage: true, changing: null, finishing: null, changesDone: 0,
  settleApproval: function() {{}}, takeListing: function(t) {{ took.push(t); }} }};
{fns("refresh", "listed", "listingEnded")}
page.refresh = refresh; page.listingEnded = listingEnded;
refresh();                                   // an old poll
lister.out = "old"; page.changesDone = 1;    // it stopped; a change ended before its answer was taken
refresh();
var since = lister.since;
listed();
console.log(JSON.stringify({{ starts: lister.starts, since: since, took: took, now: lister.since }}));
""")
    assert got == {"starts": 2, "since": 0, "took": [], "now": 1}


@needs_node
def test_a_revoke_waits_for_an_approvals_write_still_on_its_way():
    """Sent after the revoke, a queued list written before it would put the
    approval back."""
    for key in ("appAgentApprovals", "crewLinks"):
        got = revoke_js(f"page.s.store.pending = {{ {key}: [] }}; revokeAgent('web-agent');")
        assert got["job"] == {"id": "web-agent", "remove": False} and got["running"] is False, key
        got = revoke_js(f"page.s.store.pending = {{ {key}: [] }}; revokeAgent('web-agent'); page.s.store.pending = {{}}; startRevoke();")
        assert got["running"] is True
    # Changed and changed back, the store forgets the value and still sends the write.
    for where in ("queue: [{ key: 'appAgentApprovals' }]", "inFlight: { key: 'crewLinks' }"):
        got = revoke_js(f"Object.assign(page.s.store, {{ {where} }}); revokeAgent('web-agent');")
        assert got["running"] is False, where
    # Started once: not again between its end and its answer being read.
    got = revoke_js("revokeAgent('web-agent'); revoker.running = false; startRevoke();")
    assert got["running"] is False
    assert "running: page.job !== null && !page.jobStarted" in SRC
    # Nothing but a confirmed revoke makes a job, and without one nothing starts.
    s = scan(PAGE)
    jobs = [s.handler_of(m.start()) for m in re.finditer(r"page\.job = (?!null)", s.nocomment)]
    assert jobs == ["function runRevoke"]
    assert revoke_js("startRevoke();")["running"] is False
    # And no list is written while it waits: writeRefusal reads the same job.
    assert approve_js("setListen('agent-b', false);", approvals=[dict(_entry(2, 1), id="agent-b")], job={"id": "x"})["puts"] == []


@needs_node
def test_nothing_else_is_written_until_an_approval_just_given_is_shown():
    a, B = _agent(), dict(_entry(2, 1), id="agent-b")
    rows = [a, _granted_row(B)]
    got = approve_js("approve(" + json.dumps(a) + "); setListen('agent-b', false); approve(" + json.dumps(a) + ");"
                     " var result = [approveRefusal(" + json.dumps(a) + "), page.edits.length];",
                     approvals=[B], report_rows=rows)
    assert len(got["puts"]) == 1 and "Saving the approval of web-agent" in got["result"][0] and got["result"][1] == 1
    shown = [_granted_row({"id": "web-agent", "fingerprint": FINGERPRINT_A}), _granted_row(B)]
    after = "approve(" + json.dumps(a) + "); page.rows = " + json.dumps(shown) + "; settleApproval(); setListen('agent-b', false);"
    assert len(approve_js(after, approvals=[B], report_rows=rows)["puts"]) == 2
    # One that never took lets go after three listings, once the store has nothing to send.
    never = "approve(" + json.dumps(a) + "); page.listingSerial += 3; settleApproval(); var result = page.settling === null;"
    assert approve_js(never, approvals=[B], report_rows=rows)["result"] is True
    assert approve_js(never.replace("; page.listing", "; page.s.store.pending = { appAgentApprovals: [] }; page.listing"), approvals=[B], report_rows=rows)["result"] is False
    # Listings read before the store sent it do not count.
    late = ("approve(" + json.dumps(a) + "); page.s.store.queue = [{ key: 'appAgentApprovals' }]; page.listingSerial += 3; settleApproval();"
            " page.s.store.queue = []; settleApproval(); var result = page.settling !== null;")
    assert approve_js(late, approvals=[B], report_rows=rows)["result"] is True
    assert 'if (key === "appAgentApprovals" && !page.unsent(key)) page.settling = null' in SRC


@needs_node
def test_a_revoke_that_failed_lets_go_of_a_focused_agent_and_of_one_with_no_folder():
    attempt = [{"id": "agent-a", "serial": 10, "reload": 5}]
    A, B = dict(_entry(1, 1), id="agent-a", level="trusted"), dict(_entry(2, 1), id="agent-b")
    row = _granted_row(A, backend={"focused": True})
    row["granted"]["level"] = "ask"
    for rows in ([row, _granted_row(B)], [_granted_row(B)]):
        got = approve_js("setListen('agent-b', false);", approvals=[A, B], attempts=attempt, serial=12, reloads=6, report_rows=rows)
        assert len(got["puts"]) == 1, rows
    assert [e["id"] for e in got["puts"][0][1]] == ["agent-b"], "and the one with no folder is not written back"


@needs_node
def test_a_version_2_agent_that_loses_its_settings_file_or_goes_back_to_version_1_asks_first():
    a = _agent(state="changed", format=1, approvedRules=[], approved={"manifest": 2, "settings": "settings.json"})
    got = approve_js("approve(" + json.dumps(a) + ");", report_rows=[a])
    assert got["puts"] == [] and got["changes"][0]["request"]["op"] == "start"


@needs_node
def test_a_revoke_elsewhere_while_it_is_approved_is_not_written_over():
    a = FAILURES["changed"]["agents"][0]
    old = {"id": "file-agent", "fingerprint": "a" * 32, "level": "edits", "listen": True}
    frozen = approve_js("approve(" + json.dumps(a) + ");", approvals=[old], report_rows=[a])["changes"][0]["approval"]
    call = "var result = finishApproval('file-agent', " + json.dumps(frozen) + ");"
    assert approve_js(call, approvals=[old], report_rows=[a])["result"] == ""
    gone = {**a, "state": "unapproved", "approvedFingerprint": ""}
    got = approve_js(call, approvals=[old], report_rows=[gone])          # the store has not reloaded yet
    assert got["puts"] == [] and got["result"].startswith("It changed while")


@needs_node
def test_rules_are_told_apart_whatever_their_labels_say():
    got = run_js(f"""
var page = {{}};
{fns("fmtRules", "ruleSense", "list", "isList", "valueWords", "plain")}
page.ruleSense = ruleSense;
var part = {{ rule: "files.contents", options: [{{ id: "names", label: "Safe" }}, {{ id: "inside", label: "Safe" }}] }};
console.log(JSON.stringify([fmtRules([{{ rule: "paths.never", label: "Folders" }}]), fmtRules([{{ rule: "paths.only", label: "Folders" }}]),
  valueWords({{}}, part, "names"), valueWords({{}}, part, "inside"), fmtRules([])]));
""")
    assert got[0] != got[1] and got[2] != got[3] and got[4] == "none"


# --- what nobody confirmed here waits, and is not carried on -------------------------------------------------

def _waiting(state="part", saved="edits", counts="ask", **over):
    e = dict(_entry(1, 1), id="file-agent", level=saved)
    row = _granted_row(e, fingerprint=e["fingerprint"], hold={"state": state, "digest": "d" * 32, "level": saved, "rules": [],
                                                              "changes": [{"what": "level", "label": "Permission level", "was": "Ask first", "now": "Edits"}]})
    row["asks"]["level"] = "edits"
    row["granted"].update(level=counts, program="claude", effort="")
    e["program"] = "claude"
    return e, {**row, **over}


@needs_node
def test_a_level_nobody_confirmed_is_not_carried_on_by_a_small_change_nor_by_approve():
    e, row = _waiting()
    got = approve_js("setListen('file-agent', false);", [e], [row])
    assert [(x["level"], x["listen"]) for x in got["puts"][0][1]] == [("ask", False)]
    # Nor by leaving the page with a choice still waiting its turn.
    got = approve_js("page.finishing = null; page.savedNow = function() { return page.approvals; };"
                     "page.edits = [{ id: 'file-agent', key: 'listen', value: false, fingerprint: page.approvals[0].fingerprint, at: 0 }]; leave();",
                     [e], [row])
    assert [(x["level"], x["listen"]) for x in got["puts"][0][1]] == [("ask", False)]
    # What the person picks here is theirs.
    got = approve_js("setLevel('file-agent', 'edits', 'edits');", [e], [row])
    assert got["puts"][0][1][0]["level"] == "edits"
    # Approve: the level that counts, not the one that stands in the file.
    a = {**row, "state": "changed", "fingerprint": "b" * 32, "manifest": {**MANIFEST, "id": "file-agent"}, "parts": PARTS, "detected": {}}
    got = approve_js("var result = approvalEntry(page.rows[0], counted('file-agent'), 'now').level;", [e], [a])
    assert got["result"] == "ask"


@needs_node
def test_a_program_or_a_switch_nobody_confirmed_is_not_carried_on():
    e, row = _waiting()
    row["granted"]["program"], e["askAnyway"] = "agy", {"digest": "d" * 32, "at": "x"}
    got = approve_js("setListen('file-agent', false);", [e], [row])["puts"][0][1][0]
    assert got["program"] == "agy" and "askAnyway" not in got
    # An Agent Voice from before `hold` counts all that is saved.
    e, row = _waiting()
    del row["hold"]
    row["granted"]["level"] = "edits"
    assert approve_js("setListen('file-agent', false);", [e], [row])["puts"][0][1][0]["level"] == "edits"


@needs_node
def test_a_refused_save_names_every_queued_choice_that_is_discarded():
    board = ROOT / "ui/parts/SettingsSections.qml"
    got = run_js(f"""
var agentId = "web-agent", reports = [], note = null;
var out = {{ set: true, item: "", key: "sites" }};
var queue = [{{label: "Show its sources"}}, {{label: "Check several sources"}}], picks = {{}};
var trouble = "The site is invalid.", question = null, unsure = false;
var patience = {{ stop: function() {{}} }};
function lost(id, labels, why) {{ reports.push({{id: id, labels: labels, why: why}}); }}
{function_source(board, "drop")}
{function_source(board, "settle")}
settle();
console.log(JSON.stringify({{reports: reports, note: note, queue: queue}}));
""")
    assert got["reports"] == [{"id": "web-agent", "labels": ["Show its sources", "Check several sources"],
                               "why": "The previous change did not finish."}]
    assert got["note"]["why"] == "The site is invalid."
    assert got["queue"] == []


@needs_node
def test_leaving_names_unsent_settings_and_warns_about_an_unanswered_save():
    got = approve_js("""
page.settingsWaiting = {id: "web-agent", labels: ["Check several sources", "Look here first"]};
page.changing = {id: "web-agent"};
leave();
""", report_rows=[_agent()])
    assert "Not saved for Web agent: Check several sources, Look here first." in got["warning"]
    assert "A save for Web agent was still in progress" in got["warning"]
    assert got["changes"] == []
    assert "onQueueChanged: page.settingsWaiting = sections.queue.length === 0 ? null" in SRC


@needs_node
def test_leaving_keeps_the_latest_saved_model_and_listening_choice():
    e, row = _waiting()
    e.update(model="sonnet", listen=False)
    row["granted"].update(model="haiku", listen=True)
    queued = [{"id": e["id"], "key": "effort", "value": "high", "fingerprint": e["fingerprint"], "at": 0}]
    got = approve_js(f"page.savedNow = function() {{ return page.approvals; }}; page.edits = {json.dumps(queued)}; leave();", [e], [row])
    assert got["puts"][0][1][0] == {**e, "level": "ask", "effort": "high"}
    assert got["warning"] == ""


@needs_node
def test_two_choices_for_one_agent_are_both_sent_when_the_page_is_left():
    e, row = _waiting()
    f = e["fingerprint"]
    e["id"] = row["id"] = "constructor"         # a name every plain object answers to
    for edits, want in (([["level", "edits"], ["listen", False]], {"level": "edits", "listen": False}),
                        ([["listen", False], ["model", "sonnet"]], {"level": "ask", "listen": False, "model": "sonnet"})):
        queued = [{"id": e["id"], "key": k, "value": v, "fingerprint": f, "at": 0} for k, v in edits]
        got = approve_js(f"page.savedNow = function() {{ return page.approvals; }}; page.edits = {json.dumps(queued)}; leave();", [e], [row])
        assert {k: got["puts"][0][1][0][k] for k in want} == want and got["warning"] == ""


@needs_node
def test_an_approval_nobody_confirmed_keeps_no_level_on_a_program_that_only_gives_ask():
    e, row = _waiting("held", backend={"focused": True, "program": "claude"})
    for what, level in (("approval", "ask"), ("level", "ask"), ("files", "edits")):
        row["hold"]["changes"] = [{"what": what, "label": "", "was": None, "now": "Edits"}]
        assert approve_js("setListen('file-agent', false);", [e], [row])["puts"][0][1][0]["level"] == level, what


@needs_node
def test_before_the_first_list_is_confirmed_a_small_change_throws_no_level_away_and_approve_still_starts_low():
    e, row = _waiting("held")
    for state, level in (("first", "edits"), ("lost", "edits"), ("ok", "ask"), ("new", "ask")):
        got = approve_js(f"page.report = {{ hold: {{ state: '{state}' }} }}; setListen('file-agent', false);"
                         "var result = counted('file-agent').level;", [e], [row])
        assert (got["puts"][0][1][0]["level"], got["result"]) == (level, "ask"), state


@needs_node
def test_what_agent_voice_holds_back_is_no_reason_to_wait():
    """Saved and counted differ until the person answers; the page must not
    refuse every write meanwhile. Without the hold they are a list out of date."""
    e, row = _waiting()
    assert approve_js("var result = waitWhy();", [e], [row])["result"] == ""
    del row["hold"]
    assert "Waiting for the saved approval" in approve_js("var result = waitWhy();", [e], [row])["result"]


# --- "Let my agents ask it anyway" ---------------------------------------------------------------------

def _anyway(on=False, digest="d" * 32, text="It can read your Google sign-in.", **over):
    e = dict(_entry(1, 1), id="visualizer", level="ask")
    row = _granted_row(e, fingerprint=e["fingerprint"], backend={"focused": True, "program": "agy"},
                       held={"state": "told", "disclosure": text}, askAnyway={"open": True, "on": on, "digest": digest, "why": ""})
    return e, {**row, **over}


@needs_node
def test_the_yes_writes_what_the_warning_was_drawn_from_and_when_to_the_millisecond():
    e, row = _anyway()
    other = dict(_entry(2, 1), id="web-agent")
    got = approve_js("var result = allowAskAnyway(askAnywayQuestion(page.rows[0]));", [e, other], [row, _granted_row(other)])
    assert got["result"] == "" and len(got["puts"]) == 1
    key, wrote = got["puts"][0]
    assert key == "appAgentApprovals" and wrote[1] == other          # one agent's yes says nothing of another
    at = wrote[0].pop("askAnyway")
    assert wrote[0] == e and at["digest"] == "d" * 32 and set(at) == {"digest", "at"}
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z", at["at"])


@needs_node
@pytest.mark.parametrize("change", [
    "page.rows[0].fingerprint = 'x'", "page.rows[0].state = 'changed'", "page.rows[0].askAnyway.digest = 'e'.repeat(32)",
    "page.rows[0].held.disclosure += ' And more.'", "page.rows[0].askAnyway = null", "page.rows = []", "page.reportOk = false"])
def test_nothing_is_written_when_the_row_is_not_the_one_the_warning_was_drawn_from(change):
    e, row = _anyway()
    got = approve_js(f"var q = askAnywayQuestion(page.rows[0]); {change}; var result = allowAskAnyway(q);", [e], [row])
    assert got["puts"] == [] and "changed since" in got["result"]


@needs_node
def test_a_yes_that_has_to_wait_is_dropped_when_what_was_agreed_to_changes():
    e, row = _anyway()
    body = """
page.s.store.pending = { appAgentApprovals: 1 };
allowAskAnyway(askAnywayQuestion(page.rows[0])); var waits = page.edits.length;
page.s.store.pending = {}; %s
nextEdit(); var result = [waits, page.edits.length];"""
    assert len(approve_js(body % "", [e], [row])["puts"]) == 1
    got = approve_js(body % "page.rows[0].askAnyway.digest = 'e'.repeat(32);", [e], [row])
    assert got["result"] == [1, 0] and got["puts"] == [] and "Not saved" in got["warning"]
    # All of what was asked is asked again, not only the digest.
    for change in ("state = 'changed'", "held.disclosure = 'Other words.'", "fingerprint = 'x'"):
        assert approve_js(body % f"page.rows[0].{change};", [e], [row])["puts"] == [], change


@needs_node
def test_without_a_whole_warning_or_a_digest_it_cannot_be_asked_and_off_asks_nothing():
    ask = "var q = askAnywayQuestion(page.rows[0]); var result = q && q.why;"
    for over in ({"text": ""}, {"digest": ""}, {"digest": "short"}, {"held": None}):
        e, row = _anyway(**over)
        assert "stays off" in approve_js(ask, [e], [row])["result"], over
    e, row = _anyway(state="changed")
    assert approve_js(ask, [e], [row])["result"] == "Approve it first."
    e, row = _anyway(on=True)
    e["askAnyway"] = {"digest": "d" * 32, "at": "2026-12-27T21:00:00.123Z"}
    got = approve_js("stopAskAnyway(page.rows[0]); " + ask, [e], [row])
    assert got["result"] is None and "askAnyway" not in got["puts"][0][1][0]


@needs_node
def test_another_program_or_level_takes_the_switch_with_it_and_nothing_else_does():
    e, row = _anyway(on=True)
    e["askAnyway"] = {"digest": "d" * 32, "at": "2026-12-27T21:00:00.123Z"}
    row["asks"] = {"level": "edits"}
    for act, kept in (("setChoice('visualizer', 'program', 'claude')", False), ("setLevel('visualizer', 'edits', 'edits')", False),
                      ("setListen('visualizer', false)", True), ("setChoice('visualizer', 'effort', 'high')", True),
                      ("setLevel('visualizer', 'edits', 'ask')", True)):
        got = approve_js(f"page.efforts = ['high']; {act};", [e], [row])
        assert ("askAnyway" in got["puts"][0][1][0]) is kept, act


@needs_node
def test_while_it_is_shut_the_switch_cannot_be_asked_for_nor_left_on_the_page_as_on():
    for shut in ({}, {"open": False}, {"open": "true"}):
        e, row = _anyway(on=True)
        row["askAnyway"] = {"on": True, "digest": "d" * 32, "why": "", **shut}
        got = approve_js("var q = askAnywayQuestion(page.rows[0]); var result = [askAnywayOf(page.rows[0]).on, q.why, allowAskAnyway(q) !== ''];", [e], [row])
        assert got["result"] == [False, "Not available yet.", True] and got["puts"] == [], shut
    ui = UI["AppAskAnyway.qml"]
    assert 'disabledReason: anyway.now !== null && !anyway.now.open ? "Not available yet." : ""' in ui
    assert "ANYWAY_OPEN" not in SRC and "ANYWAY_OPEN" not in ui


def test_the_switch_is_turned_on_only_by_the_confirm_that_shows_the_whole_warning():
    ui = UI["AppAskAnyway.qml"]
    assert SRC.count("allowAskAnyway(") == 1 and ui.count("allowAskAnyway(") == 1
    assert re.search(r"onConfirmed: \{[^\n]*allowAskAnyway\(q\)", ui)
    assert 'whole: anyway.question !== null ? anyway.question.text : ""' in ui
    assert "text: ask.whole }" in UI["AppConfirm.qml"] and "slice" not in ui
    assert "visible: now !== null" in ui


def test_an_armed_question_is_dropped_when_another_agent_is_shown():
    assert re.search(r"onAidChanged: \{ revoke\.disarm\(\); remove\.disarm\(\)", APPROVAL)


def test_a_failed_listing_calls_no_approval_orphaned():
    assert "return page.reportOk && !page.rows.some" in SRC


@needs_node
def test_one_list_is_written_at_a_time_and_a_choice_made_meanwhile_waits_its_turn():
    A, B = dict(_entry(1, 1), id="agent-a", level="ask"), dict(_entry(2, 1), id="agent-b")
    rows = [_granted_row(A, asks={"level": "edits"}), _granted_row(B)]
    body = """
setLevel('agent-a', 'edits', 'edits');
page.s.store.pending = { appAgentApprovals: puts[0][1] }; page.approvals = puts[0][1];
setLevel('agent-a', 'edits', 'ask'); setListen('agent-b', false); nextEdit();
var during = puts.length, shown = [shownEntry('agent-a').level, shownEntry('agent-b').listen];
page.s.store.pending = {}; nextEdit();
var behind = puts.length;                                        // the listing still shows Ask
page.rows[0].granted.level = 'edits'; nextEdit();
page.approvals = puts[1][1]; page.rows[0].granted.level = 'ask'; nextEdit();
var result = { during: during, shown: shown, behind: behind, left: page.edits.length };"""
    got = approve_js(body, approvals=[A, B], report_rows=rows)
    assert got["result"] == {"during": 1, "shown": ["ask", False], "behind": 1, "left": 0}
    assert [[(e["level"], e["listen"]) for e in p[1]] for p in got["puts"]] == [
        [("edits", True), ("ask", True)], [("ask", True), ("ask", True)], [("ask", True), ("ask", False)]]


@needs_node
def test_a_permission_lowered_elsewhere_is_not_written_back_with_another_agents_approval():
    a, B = _agent(), dict(_entry(2, 1), id="agent-b", level="edits")
    lowered = _granted_row(dict(B, level="ask", listen=False), asks={"level": "edits"})
    got = approve_js("approve(" + json.dumps(a) + ");", approvals=[B], report_rows=[a, lowered])
    assert got["puts"] == []
    # Nor is an approval the store has and the listing has not reached yet left out.
    fresh = {"id": "web-agent", "fingerprint": FINGERPRINT_A, "level": "edits", "listen": True}
    got = approve_js("setListen('agent-b', false);", approvals=[B, fresh], report_rows=[a, _granted_row(B)])
    assert got["puts"] == []


@needs_node
def test_a_choice_that_cannot_be_saved_in_time_is_dropped_and_said():
    A = dict(_entry(1, 1), id="agent-a")
    for how in ("page.edits[0].at = 0;", "page.edits[0].at = 0; page.job = { id: 'x' };",
                "page.edits[0].at = 0; page.reportOk = false; page.pollWhy = 'x';", "page.approvals[0].fingerprint = 'other';",
                "page.approvals = [];"):
        got = approve_js("page.s.store.pending = { appAgentApprovals: [] }; setListen('agent-a', false);" + how
                         + " nextEdit(); var result = page.edits.length;", approvals=[A])
        assert got["puts"] == [] and got["result"] == 0 and got["warning"].startswith("Not saved"), how


@needs_node
def test_a_question_does_not_outlive_the_state_it_was_asked_of():
    ask = _send("reset") + _reply("reset")
    assert len(change_js(ask + "confirmAsked();")["runs"]) == 2
    revoked = "page.rowOf('notes-helper').state = 'unapproved'; confirmAsked();"
    got = change_js(ask + revoked)
    assert len(got["runs"]) == 1 and got["asking"] is None and got["trouble"] is not None
    # A revoke asked for before the question arrived: it is never put.
    got = change_js(_send("reset") + "page.job = { id: 'notes-helper' };" + _reply("reset"))
    assert got["asking"] is None and "revoke" in got["trouble"]["why"]
    waits = revoke_js("page.changing = {}; revokeAgent('web-agent');")
    assert waits["running"] is False and waits["job"] is not None


def test_the_store_reads_one_writes_result_before_it_starts_the_next():
    store = (ROOT / "ui" / "SettingsStore.qml").read_text()
    assert ("if (writer.running || announcer.running || ending || inFlight !== null || "
            "queue.length === 0) return") in store
    end = store[store.index("store.inFlight = null"):store.index("store.reload()\n        store.pump()")]
    assert end.index("store.ending = true") < end.index("Qt.callLater") < end.index("store.ending = false")


@needs_node
def test_every_choice_that_is_dropped_is_named_and_one_agents_trouble_drops_no_other():
    A, B = dict(_entry(1, 1), id="agent-a"), dict(_entry(2, 1), id="agent-b")
    start = "page.s.store.pending = { appAgentApprovals: [] }; setListen('agent-a', false); setListen('agent-b', false);"
    late = approve_js(start + "page.edits.forEach(function(x) { x.at = 0 }); nextEdit();", approvals=[A, B])
    assert "agent-a and agent-b" in late["warning"]
    # A given again for other files: its choice goes, and B's is still saved.
    one = approve_js(start + "page.approvals[0].fingerprint = 'f2'; page.rows[0].approvedFingerprint = 'f2'; page.s.store.pending = {}; nextEdit();",
                     approvals=[A, B])
    assert "agent-a." in one["warning"] and one["note"] == "", "kept, though the next write went well"
    assert [e["listen"] for e in one["puts"][0][1]] == [True, False]


@needs_node
def test_leaving_the_page_sends_what_was_chosen_and_says_what_is_not_certain():
    a = _agent()
    A = dict(_entry(1, 1), id="agent-a", level="edits")
    rows = [_granted_row(dict(A, level="ask"), asks={"level": "edits"})]           # Edits is on its way, the listing behind
    got = approve_js("page.s.store.queue = [{ key: 'appAgentApprovals' }]; setLevel('agent-a', 'edits', 'ask'); leave();", approvals=[A], report_rows=rows)
    assert [e["level"] for e in got["puts"][-1][1]] == ["ask"] and got["warning"] == ""
    for state, words in (("page.job = { id: 'agent-a', remove: false }; page.jobStarted = false;", "was not revoked"),
                         ("page.job = { id: 'agent-a', remove: true }; page.jobStarted = true;", "look whether"),
                         ("page.finishing = { id: 'agent-a' };", "was not approved")):
        assert words in approve_js(state + " leave();", approvals=[A])["warning"], state
    assert "Component.onDestruction: page.leave()" in SRC
    # An approval still being saved goes with the list, and the next page holds it.
    a, B = _agent(), dict(_entry(2, 1), id="agent-b")
    got = approve_js("approve(" + json.dumps(a) + "); page.approvals = puts[0][1]; page.s.store.queue = [{ key: 'appAgentApprovals' }];"
                     " setListen('agent-b', false); leave(); var result = page.s.appSettling.id;", approvals=[B], report_rows=[a, _granted_row(B)])
    assert got["result"] == "web-agent" and [(e["id"], e["listen"]) for e in got["puts"][-1][1]] == [("agent-b", False), ("web-agent", True)]
    # Written already, not read back or not listed yet: built on the file as it is now.
    # Revoked elsewhere since, Web stays gone; still there, it stays; File's change is saved either way.
    for pending in ("{}", "{ appAgentApprovals: puts[0][1] }"):
        for file, ids in (("[puts[0][1][0]]", ["agent-b"]), ("puts[0][1]", ["agent-b", "web-agent"])):
            got = approve_js("approve(" + json.dumps(a) + "); page.approvals = puts[0][1]; page.s.store.pending = " + pending + ";"
                             " page.savedNow = function() { return " + file + "; }; setListen('agent-b', false); leave();",
                             approvals=[B], report_rows=[a, _granted_row(B)])
            last = got["puts"][-1][1]
            assert [e["id"] for e in last] == ids and last[0]["listen"] is False and got["warning"] == "", (pending, file)
    # Raised, written, lowered at once, left: the lower one is what is saved.
    got = approve_js("page.s.store.pending = { appAgentApprovals: [] }; page.savedNow = function() { return page.approvals; };"
                     " setLevel('agent-a', 'edits', 'ask'); leave();", approvals=[A], report_rows=rows)
    assert [e["level"] for e in got["puts"][-1][1]] == ["ask"] and got["warning"] == ""
    # Approved elsewhere and not listed yet: never left out of the list for it.
    c = {"id": "web-agent", "fingerprint": FINGERPRINT_A, "level": "ask", "listen": True}
    got = approve_js("page.s.store.pending = { appAgentApprovals: [] }; page.savedNow = function() { return page.approvals.concat([" + json.dumps(c) + "]); };"
                     " setLevel('agent-a', 'edits', 'ask'); leave();", approvals=[A], report_rows=rows + [a])
    assert got["puts"] == [] and "Not saved" in got["warning"]
    # A file that cannot be read, or an agent revoked while a write is queued: nothing is guessed, and it is said.
    got = approve_js("page.s.store.pending = { appAgentApprovals: [] }; page.savedNow = function() { return null; };"
                     " setLevel('agent-a', 'edits', 'ask'); leave();", approvals=[A], report_rows=rows)
    assert got["puts"] == [] and "could not be read" in got["warning"]
    got = approve_js("page.s.store.queue = [{ key: 'appAgentApprovals' }]; setListen('agent-a', false); page.rows[0].state = 'unapproved';"
                     " leave();", approvals=[A], report_rows=rows)
    assert got["puts"] == [] and "Not saved" in got["warning"]
    # A choice for files that were replaced is said, not moved to the new ones.
    got = approve_js("page.s.store.queue = [{ key: 'appAgentApprovals' }]; setLevel('agent-a', 'edits', 'edits'); page.approvals[0].fingerprint = 'f2';"
                     " setListen('agent-a', false); leave();", approvals=[dict(A, level="ask")], report_rows=rows)
    assert [(e["level"], e["listen"]) for e in got["puts"][-1][1]] == [("ask", False)] and "Not saved" in got["warning"]


@needs_node
def test_a_lasting_difference_does_not_stop_every_write_and_a_change_of_program_counts_as_one():
    bad, B = dict(_entry(1, 1), id="agent-a", model="bad model"), dict(_entry(2, 1), id="agent-b")
    rows = [_granted_row(bad, granted={"level": "ask", "listen": True, "model": ""}), _granted_row(B)]
    body = "watchDisagreement(); setListen('agent-b', false); var first = puts.length;" + \
           "page.listingSerial += 3; watchDisagreement(); nextEdit(); var unread = puts.length;" + \
           "page.reloads += 2; nextEdit(); var result = [first, unread, puts.length];"
    assert approve_js(body, approvals=[bad, B], report_rows=rows)["result"] == [0, 0, 1]
    # Another difference on the same agent starts the wait again.
    fresh = body.replace("page.reloads += 2;", "page.reloads += 2; page.rows[0].granted = { level: 'ask', listen: false, model: '' };")
    assert approve_js(fresh, approvals=[bad, B], report_rows=rows)["result"] == [0, 0, 0]
    # Switched elsewhere from Claude at Edits to a focused program: not the same grant.
    A = dict(_entry(1, 1), id="agent-a", level="edits", program="claude")
    moved = _granted_row(A, asks={"level": "edits"}, backend={"focused": True}, granted={"level": "ask", "listen": True, "model": "", "program": "agy"})
    a = _agent()
    assert approve_js("approve(" + json.dumps(a) + ");", approvals=[A], report_rows=[a, moved])["puts"] == []


@needs_node
def test_a_failed_revoke_of_an_agent_with_a_value_the_daemon_does_not_take_lets_go_in_the_end():
    A, B = dict(_entry(1, 1), id="agent-a", effort="odd"), dict(_entry(2, 1), id="agent-b")
    row = _granted_row(A, granted={"level": "ask", "listen": True, "model": "", "effort": ""})
    ask = "var result = pendingRevokes();"
    attempt = [{"id": "agent-a", "serial": 10, "reload": 5}]
    for serial, reloads, held in ((12, 7, True), (15, 6, True), (15, 7, False)):
        got = approve_js(ask, approvals=[A, B], attempts=attempt, serial=serial, reloads=reloads, report_rows=[row, _granted_row(B)])
        assert (got["result"] == ["agent-a"]) is held, (serial, reloads)


@needs_node
@pytest.mark.parametrize("text, expected", [
    ('{"bar": {"layout": {"left": [], "right": [{"id": "other"}, {"id": "av", "appAgentApprovals": [{"id": "x"}]}]}}}', [{"id": "x"}]),
    ('{"bar": {"layout": {"right": [{"id": "av"}]}}}', []),
    ('{"bar": {"layout": {"right": [{"id": "av", "appAgentApprovals": "x"}]}}}', None),
    ('{"bar": {"layout": {"right": []}}}', None), ("", None), ("{", None), ("null", None)])
def test_what_is_saved_now_is_read_from_the_file_or_not_known(text, expected):
    got = run_js(f"""
var settingsFile = {{ reload: function() {{}}, waitForJob: function() {{}}, text: function() {{ return {json.dumps(text)}; }} }};
var page = {{ s: {{ store: {{ widgetId: "av" }} }} }};
{fns("savedNow", "list", "isList")}
page.list = list;
console.log(JSON.stringify({{ got: savedNow() }}));
""")
    assert got == {"got": expected}


def test_only_the_first_pairs_that_sound_alike_show_until_the_rest_are_asked_for():
    assert page_const("fewAlikes") == 5
    assert "model: alikeMore.all ? page.alikes : page.alikes.slice(0, page.fewAlikes)" in SRC
    link = SRC[SRC.index("id: alikeMore"):]
    link = link[:link.index("onActivated:") + 40]
    assert "visible: page.alikes.length > page.fewAlikes" in link
    assert '"and " + (page.alikes.length - page.fewAlikes) + " more"' in link
    assert "onActivated: all = !all" in link
    # A TextLink is reached by Tab and pressed by key; nothing is cut from the list itself.
    assert "TextLink {\n        id: alikeMore" in SRC


def test_the_installer_says_what_window_pictures_need_and_installs_neither():
    text = (PAGE.parents[1] / "install.sh").read_text()
    block = text[text.index("# Said, not installed:"):text.index("# --- interpreter and wheels")]
    said = {}
    for missing in ("", "grim", "tesseract"):
        script = f'have() {{ [[ $1 != "{missing}" ]]; }}\nsay() {{ echo "$@"; }}\n{block}'
        said[missing] = subprocess.run(["bash", "-euc", script], capture_output=True, text=True,
                                       check=True).stdout.strip()
    line = "Without grim and tesseract, Watcher's window pictures don't work."
    assert said == {"": "", "grim": line, "tesseract": line}
    assert "pacman" not in block and "pkg-add" not in block
    assert "`grim` and `tesseract`" in (PAGE.parents[1] / "README.md").read_text()
