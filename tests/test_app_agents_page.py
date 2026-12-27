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

FINGERPRINT_A = "a" * 32
FINGERPRINT_B = "b" * 32


def page_const(name: str) -> int:
    m = re.search(r"readonly property \w+ " + name + r": ([0-9 *]+)\n", SRC)
    assert m, name
    return eval(m.group(1), {"__builtins__": {}})  # digits, spaces and * only


def fns(*names: str) -> str:
    return "\n".join(function_source(PAGE, n) for n in names)


def py_size(value) -> int:
    """How `agentvoice app revoke` measures the list (runtime._revoke_locked)."""
    return len(json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode())


# --- the one writer ----------------------------------------------------------------------------

WRITE_FORM = re.compile(
    r"""(?:\b(?:put|setter|_bar_set|bar_set|set_setting|write\w*)\s*\(\s*["']appAgentApprovals["']"""
    r"""|writes\.append\(\(\s*["']appAgentApprovals["']"""
    r"""|["']set["'][^\n]*["']appAgentApprovals["']"""
    r"""|bar\s+set\s+\S+\s+appAgentApprovals)""")

# The only places in the repo's own code that write the store: the page (in
# writeApprovals, which every approval, switch and model choice ends in), the
# revoke (which only removes an entry, under its lock), and the preview seed
# that fills a scratch copy.
WRITERS = {("pages/ApplicationAgentsPage.qml", "writeApprovals"),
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
    assert callers == {"approve", "setEntry"}, callers


def test_approving_is_done_only_by_the_approve_button():
    s = scan(PAGE)
    calls = [m.start() for m in re.finditer(r"\bpage\.approve\(", s.nocomment)]
    assert len(calls) == 1 and s.handler_of(calls[0]) == "onClicked"
    assert "enabled: card.refusal === \"\"" in SRC


# --- what Approve writes ----------------------------------------------------------------------------

APPROVE_FNS = ("validId", "plain", "levelsUpTo", "grantedLevel", "approvalEntry", "alsoLoadsOf", "acceptAlsoLoads", "nowText", "withEntry",
               "approveRefusal", "setEntry", "setListen", "setLevel", "setChoice", "approve", "byteLength", "listBytes", "capRefusal",
               "growthRefusal", "rowOf", "shownApproved", "entryMatches", "pendingRevokes", "liveList", "writeRefusal", "writeApprovals")


def _granted_row(e: dict, state="approved", **over) -> dict:
    """The row of the listing for the saved entry `e`, as the daemon reports it."""
    row = {"id": e["id"], "state": state, "approvedFingerprint": e["fingerprint"], "asks": {"level": e.get("level", "ask")},
           "granted": {"level": e.get("level", "ask"), "listen": e.get("listen") is not False, "model": e.get("model", "")}}
    row.update(over)
    return row


def approve_js(body: str, approvals=(), report_rows=None, cap=None, attempts=(), serial=10, job=None, poll_why="", reloads=10) -> object:
    """`report_rows` None: the listing shows every saved approval as approved
    (a settled page). A list: exactly those rows are what the latest good
    listing shows."""
    rows = report_rows if report_rows is not None else [_granted_row(e) for e in approvals]
    return run_js(f"""
var puts = [];
var page = {{
  capBytes: {cap if cap is not None else page_const("capBytes")},
  hardBytes: {page_const("hardBytes")},
  levels: ["ask", "edits", "trusted"],
  pollWhy: {json.dumps(poll_why)}, attempts: {json.dumps(list(attempts))}, listingSerial: {serial}, reloads: {reloads},
  job: {json.dumps(job)}, writeNote: "",
  approvals: {json.dumps(list(approvals))},
  rows: {json.dumps(list(rows))},
  s: {{ put: function(k, v) {{ puts.push([k, v]); }} }}
}};
page.reportOk = page.pollWhy === "";
page.entryOf = function(id) {{ for (var i = 0; i < page.approvals.length; i++) if (page.approvals[i].id === id) return page.approvals[i]; return null; }};
{fns(*APPROVE_FNS)}
function validId(v) {{ return /^[a-z0-9][a-z0-9-]{{0,47}}$/.test(v); }}
var entryOf = page.entryOf;
{json.dumps(list(APPROVE_FNS))}.forEach(function(n) {{ page[n] = eval(n); }});
{body}
console.log(JSON.stringify({{ puts: puts, result: typeof result === "undefined" ? null : result, note: page.writeNote }}));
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
  grantedLevel({{level: "trusted"}}, "edits"), grantedLevel({{level: "ask"}}, "edits"), grantedLevel(null, "edits")]));
""")
    assert got == [["ask"], ["ask", "edits"], ["ask", "edits", "trusted"], ["ask"], "edits", "ask", "edits"]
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

REVOKE_FNS = ("validId", "say", "revokeAgent", "removeAgent", "runRevoke", "revokeDone")


def revoke_js(body: str) -> dict:
    return run_js(f"""
var Qt = {{ callLater: function(f) {{ f(); }} }};
var refreshes = 0;
var revoker = {{ running: false, launched: false, command: null, said: "", errText: "" }};
var page = {{ job: null, notes: {{}}, s: {{ folders: {{ appWarning: "" }} }}, attempts: [], listingSerial: 7, reloads: 3, folder: "/home/u/.config/agentvoice/app-agents",
  say: function(id, t) {{ var n = Object.assign({{}}, page.notes); n[id] = t; page.notes = n; }},
  refresh: function() {{ refreshes++; }}, revokeDone: revokeDone }};
{fns(*REVOKE_FNS)}
function validId(v) {{ return typeof v === "string" && /^[a-z0-9][a-z0-9-]{{0,47}}$/.test(v); }}
function say(id, t) {{ page.say(id, t); }}
{body}
console.log(JSON.stringify({{ revoker: revoker.command, job: page.job, notes: page.notes, warning: page.s.folders.appWarning, attempts: page.attempts }}));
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
    assert "Not removed" in failed["notes"]["web-agent"]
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
    assert 'words: page.s.folders.appWarning' in SRC and '.split("\\n").pop().replace(/^agentvoice: /' not in SRC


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
var puts = []; page.s = {{ put: function(k, v) {{ puts.push(v); }} }};
page.entryOf = function(id) {{ return page.approvals.filter(function(e) {{ return e.id === id; }})[0] || null; }};
{fns("revokeDone", "growthRefusal", "capRefusal", "byteLength", "listBytes", "rowOf", "shownApproved", "entryMatches", "pendingRevokes", "liveList", "writeRefusal", "writeApprovals", "withEntry", "setEntry", "levelsUpTo", "grantedLevel")}
page.hardBytes = 120 * 1024; page.capBytes = 112 * 1024; page.levels = ["ask", "edits", "trusted"];
["growthRefusal","capRefusal","listBytes","rowOf","shownApproved","entryMatches","levelsUpTo","grantedLevel","pendingRevokes","liveList","writeRefusal","writeApprovals"].forEach(function(n) {{ page[n] = eval(n); }});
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
        m = re.search(r"DangerButton \{\s*objectName: \"" + name + r":\" \+ card\.aid(.*?)onConfirmed", SRC, re.S)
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
    s = scan(PAGE)
    bad = []
    for m in re.finditer(r"\bText \{", s.clean):
        brace = s.clean.index("{", m.start())
        body = s.src[brace:s.closes[brace] + 1]
        if "textFormat: Text.PlainText" not in body:
            bad.append(s.lineno(m.start()))
    assert bad == [] and "Text.RichText" not in SRC and "Text.MarkdownText" not in SRC and "Text.StyledText" not in SRC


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
var page = {{ report: null, pollWhy: "" }};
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
    assert "enabled: card.refusal === \"\"" in SRC and "readonly property bool reportOk: report !== null && report.readable === true && pollWhy === \"\"" in SRC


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
    hint = re.search(r'label: "Permission it gets"\s*hint: ([^\n]*)', SRC).group(1)
    assert "card.askedLevelLabel" in hint and "card.askedLevel " not in hint and "asks.level" not in hint
    assert "askedLevelLabel: page.levelLabel(card.askedLevel)" in SRC
    assert "label: page.levelLabel(l)" in SRC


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


def test_the_card_draws_the_sentence_as_plain_text_with_accept_on_a_button():
    block = SRC[SRC.index("// --- what Claude Code also reads"):SRC.index("// --- approve ---")]
    # Drawn whole: Approve and Accept save the digest of the full sentence, so
    # no part of it may be cut off the card (Codex on 291ceb5).
    assert 'text: card.also !== null ? card.also.sentence : ""' in block
    assert "slice(" not in block and "elide" not in block and "maximumLineCount" not in block
    assert block.count("wrapMode: Text.WordWrap") == 2
    assert block.count("textFormat: Text.PlainText") == 2
    assert "onClicked: page.acceptAlsoLoads(card.a)" in block and "ActionButton" in block
    assert "Approving also accepts these." in block
