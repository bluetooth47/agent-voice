"""What the last correctness review of the Agents page found on its pages
(2026-12-26), one test each. bench/preview/targets/fixpages.qml does the same
with real clicks and keys; these run the QML's own functions in node, or read
what cannot be run."""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pytest

from qml_scan import scan
from test_agents_page import CONTEXT, OVERLAY, PAGE, SETUP, function_source, needs_node, run_js

ROOT = Path(__file__).resolve().parent.parent
TOOLS = ROOT / "pages" / "AgentToolsTab.qml"
ADVANCED = ROOT / "pages" / "AgentAdvancedTab.qml"
FOLDERS = ROOT / "AgentFolders.qml"
STORE = ROOT / "ui" / "SettingsStore.qml"
CREW = ROOT / "pages" / "CrewMapPage.qml"
KEY = ROOT / "ui" / "EndpointKey.js"
FP, OTHER_FP = "a" * 32, "b" * 32


def prop(path: Path, name: str) -> str:
    """`readonly property T name: { ... }` or `: expression` on one line, as
    a JavaScript expression."""
    s = scan(path)
    m = re.search(r"readonly property \w+ " + re.escape(name) + r":\s*", s.clean)
    assert m, f"{path.name} has no property {name}"
    if s.clean[m.end()] == "{":
        return "(function() " + s.src[m.end():s.closes[m.end()] + 1] + ")()"
    return s.src[m.end():s.src.index("\n", m.end())]


# --- which program the main agent's maps are about ---------------------------------

def test_the_overlay_knows_the_names_the_daemon_takes():
    sys.path.insert(0, str(ROOT / "daemon"))
    from adapters import CLI_TEMPLATES, REGISTRY
    names = json.loads(prop(OVERLAY, "programNames"))
    assert set(names) == set(REGISTRY) | set(CLI_TEMPLATES)


@needs_node
@pytest.mark.parametrize("setting,default,key,program", [
    ("codex", "claude", "codex", "codex"),
    ("", "claude", "claude", "claude"),
    (" codex ", "claude", "codex", "codex"),
    # The daemon falls back for a name it does not know, and looks the maps
    # up by the name as it is spelled.
    ("no-such", "claude", "claude", "claude"),
    ("", "antigravity", "antigravity", "agy"),
    ("", "", "", ""),
])
def test_a_choice_for_the_main_agent_is_saved_for_the_program_it_will_run(setting, default, key, program, monkeypatch):
    """Whatever the daemon says is running (Claude here) decides nothing."""
    import adapters
    monkeypatch.setattr(adapters, "omarchy_default", lambda: default or None)
    assert (adapters.main_program(setting) or "") == key
    write = function_source(SETUP, "write")
    got = run_js(f"""
var tomlProgram = "gemini", cfg = {{mainProgram: {json.dumps(setting)}}};
var SETTINGS = {{permissions: {{claude: "ask"}}}}, vAgent = "claude", serviceActive = true;
var defaultAgent = {json.dumps(default)}, puts = [];
function setting(k, d) {{ return SETTINGS[k] === undefined ? d : SETTINGS[k] }}
function put(k, v) {{ puts.push([k, v]) }}
{function_source(OVERLAY, "putMap")}
{function_source(OVERLAY, "programId")}
var programNames = {prop(OVERLAY, "programNames")};
var mainKey = {prop(OVERLAY, "mainKey")};
var mainProgram = {prop(OVERLAY, "mainProgram")};
var s = {{ put: put, putMap: putMap, mainKey: mainKey, mainAgent: vAgent }}, a = {{ isMain: true }};
{write}
write("model", "m"); write("effort", "high"); write("level", "trusted");
console.log(JSON.stringify([mainProgram, puts]))""")
    assert got[0] == program
    if key == "":
        assert got[1] == []
        return
    want = {"claude": "ask", key: "trusted"}
    assert got[1] == [["agentModels", {key: "m"}], ["agentEfforts", {key: "high"}], ["permissions", want]]


@needs_node
def test_the_fallback_file_names_the_program_while_shell_json_has_none():
    toml = '[wake]\nmain_program = "gemini"\n[agent] # x\nother = 1\nmain_program = \'codex\'  # mine\n'
    import tomllib
    assert tomllib.loads(toml)["agent"]["main_program"] == "codex"
    import paths
    here = paths.CONFIG_DIR.name + "/agentvoice.toml"
    assert f'root.configHome + "/{here}"' in scan(OVERLAY).nocomment
    got = run_js(f"""{function_source(OVERLAY, "programIn")}
var programNames = {prop(OVERLAY, "programNames")}, defaultAgent = "claude", cfg = {{}};
var tomlProgram = programIn({json.dumps(toml)}), out = [{prop(OVERLAY, "mainKey")}];
cfg.mainProgram = ""; out.push({prop(OVERLAY, "mainKey")});
console.log(JSON.stringify(out.concat(programIn("[agent]\\nx = 1\\n[[more]]\\nmain_program = 'gemini'"))))""")
    assert got == ["codex", "claude", ""]


def test_a_control_out_of_sight_is_not_worked_by_a_key():
    """Qt leaves the keyboard on an item that is hidden or scrolled away."""
    assert "Keys.enabled: visible" in scan(ROOT / "ui" / "ActionButton.qml").nocomment
    confirm = scan(ROOT / "ui" / "ToolConfirm.qml").nocomment
    assert "onClicked: if (box.visible) box.confirmed()" in confirm
    switch = scan(ROOT / "ui" / "FocusSwitch.qml").nocomment
    assert "Keys.enabled: visible" in switch
    assert switch.count("Pressed: function(e) { sw.press(e.isAutoRepeat) }") == 3


def test_nothing_reads_or_writes_those_maps_by_what_is_running():
    for path in [OVERLAY, ROOT / "Setup.qml", *sorted((ROOT / "pages").glob("*.qml"))]:
        src = scan(path).nocomment
        assert not re.search(r'(mapValue|putMap)\("\w+", (\w+\.)*(mainAgent|vAgent|program)\b', src), path.name
        assert not re.search(r"\[(\w+\.)*mainAgent\]", src), path.name


# --- "As every agent" ---------------------------------------------------------------

def judge(row, shared, v="inherit"):
    return run_js(f"""
var ROW = {json.dumps(row)}, SHARED = {json.dumps(shared)}, wrote = [];
var page = {{ confirming: "", confirmValue: "", target: "sora", a: {{index: 0}},
  toolRow: function() {{ return ROW }},
  s: {{ setting: function(k, d) {{ return k === "sharedTools" ? SHARED : d }},
       setAgentTool: function(a, id, v) {{ wrote.push(v) }} }} }};
{function_source(TOOLS, "sharedNow")} page.sharedNow = sharedNow;
{function_source(TOOLS, "judgeTool")}
judgeTool("mcp:x", {json.dumps(v)});
console.log(JSON.stringify([page.confirming, wrote]))""")


ROW = {"id": "mcp:x", "choice": "off", "shared": "off", "shared_changed": False, "can": True,
       "changed": False, "on": False, "fp": FP}


@needs_node
def test_following_every_agent_into_a_tool_that_is_on_asks_first():
    assert judge(ROW, {}) == ["", ["inherit"]]
    assert judge({**ROW, "shared": "on"}, {"mcp:x": "on:" + FP}) == ["mcp:x", []]
    # The row still says off for every agent, and the settings no longer do.
    assert judge(ROW, {"mcp:x": "on:" + FP}) == ["mcp:x", []]
    # On under another fingerprint is off until somebody approves it again.
    assert judge({**ROW, "shared": "on", "shared_changed": True}, {"mcp:x": "on:" + OTHER_FP}) == ["", ["inherit"]]
    assert judge(ROW, {"mcp:x": "on:" + FP}, "off") == ["", []]


@needs_node
def test_the_row_is_read_again_before_following_every_agent():
    got = run_js(f"""
var log = [], loading = false;
var page = {{ toolNote: "", asked: null, confirming: "",
  judgeTool: function(id, v) {{ log.push("judge " + v) }},
  toolRow: function() {{ return {{}} }},
  loadCatalog: function() {{ log.push("load") }} }};
{function_source(TOOLS, "askTool")}
{function_source(TOOLS, "readingDone")}
askTool("mcp:x", "off"); askTool("mcp:x", "inherit");
readingDone(true);                 // one begun before the click
page.asked.read = true;
readingDone(true);
askTool("mcp:x", "inherit"); page.asked.read = true; readingDone(false);
console.log(JSON.stringify([log, page.toolNote, page.asked]))""")
    assert got[0] == ["judge off", "load", "judge inherit", "load"]
    assert got[1].startswith("Not changed:") and got[2] is None
    load = function_source(TOOLS, "loadCatalog")
    assert "page.asked.read = true" in load and load.index("cataloger.running) {") < load.index("page.asked.read = true")


def test_what_agents_are_told_and_given_follows_every_setting():
    """A list of the settings that matter is one that falls behind."""
    for path, name in ((TOOLS, "catalogWatch"), (ADVANCED, "toldWatch"),
                       (ROOT / "pages" / "AgentPersonalityTab.qml", "previewWatch")):
        s = scan(path).nocomment
        at = s.index("readonly property string " + name)
        text = s[at:s.index("\n  on" + name[0].upper() + name[1:] + "Changed", at)]
        assert "JSON.stringify(s.cfg)" in text and "s.mainKey" in text, path.name


# --- the keyboard stays where it can be seen --------------------------------------------

def focus_after(shown, contentx, chosen, holder, held, count=5):
    return run_js(f"""
var roster = {{ held: {json.dumps(held)}, shown: {shown}, count: {count} }}, page = {{ slim: true }};
var chosenIndex = {chosen}, step = 100, contentX = {contentx} * 100, AgentRosterCard = null;
var cards = [];
for (var i = 0; i < {count}; i++) cards.push({{ n: i, holdsFocus: i === {holder}, clicked: false,
  forceActiveFocus: function() {{ cards.forEach(function(c) {{ c.holdsFocus = false }}); this.holdsFocus = true }} }});
var cardList = {{ count: {count}, itemAt: function(i) {{ return cards[i] }} }};
{function_source(PAGE, "first")}
{function_source(PAGE, "inSight")}
{function_source(PAGE, "keepFocusSeen").replace(" as AgentRosterCard", "")}
keepFocusSeen();
console.log(JSON.stringify(cards.filter(function(c) {{ return c.holdsFocus }}).map(function(c) {{ return c.n }})))""")


@needs_node
@pytest.mark.parametrize("shown,x,chosen,holder,held,want", [
    (1, 2, 2, 1, False, 2),         # one card's room, ] pressed on A's switch
    (1, 3, 1, 1, False, 3),         # the wheel: the chosen one left as well
    (1, 1, 1, 1, False, 1),         # nothing left
    (3, 1, 0, 1, True, 0),          # under the chosen one, lying over the left end
    (3, 0, 4, 1, True, 1),
    (3, 2, -1, 0, True, 2),         # All: none chosen
])
def test_a_card_scrolled_away_gives_the_keyboard_up(shown, x, chosen, holder, held, want):
    assert focus_after(shown, x, chosen, holder, held) == [want]


def test_the_room_for_cards_does_not_depend_on_what_all_says():
    """`more` and `unseen` come from how many fit, so a width from their words loops."""
    src = scan(PAGE).nocomment
    end = src[src.index("readonly property real endWidth"):src.index("readonly property real between")]
    assert "allSize.implicitWidth" in end and "allTile" not in end


def test_a_tab_left_by_a_key_gives_the_keyboard_up():
    src = scan(PAGE).nocomment
    assert "onTabChanged: Qt.callLater(focusSeen)" in src and "onContentXChanged: Qt.callLater(keepFocusSeen)" in src
    assert "if (sw.visible && sw.enabled && !sw.busy) sw.toggled()" in scan(ROOT / "ui" / "FocusSwitch.qml").nocomment


# --- an agent is its id, not its place ------------------------------------------------

@needs_node
def test_an_agent_that_moved_does_not_look_like_two():
    """While a moved list is taken in, `index` is still the old place."""
    got = run_js(f"""
var s = {{ voiceAgents: [{{id: "b"}}, {{id: "a"}}, {{id: "a2"}}], agentId: function(e) {{ return e.id }} }};
var isMain = false, agentId = "a", index = 0;
var one = {prop(CONTEXT, "sharesId")};
s.voiceAgents.push({{id: "a"}});
console.log(JSON.stringify([one, {prop(CONTEXT, "sharesId")}]))""")
    assert got == [False, True]


FOLDER_FNS = ["warn", "entries", "same", "place", "show"]


def finish(verb, before, after, out, there="agents|a|-1|1", err="", note="", more=None):
    """handle() for an operation begun over `before`, ending over `after`."""
    fns = "\n".join(function_source(FOLDERS, n) for n in FOLDER_FNS)
    return run_js(f"""
var saved = null, ops = [], s = {{ voiceAgents: {json.dumps(before)}, page: "agents", detailsAgent: "a", detailsAt: -1,
  visits: 1, focusAgent: "", agentId: function(e) {{ return e.id }}, agentLabel: function(e) {{ return e.id }} }};
var af = {{ note: {json.dumps(note)}, done: "", trashed: null, resetDone: null, rollback: null, awaitingSave: false,
           warning: "", op: function(a) {{ ops.push(a[0]) }} }};
function saveAgents(l) {{ saved = l }} function saveFromTrash(l) {{ saved = l }}
{fns}
var what = {{ verb: {json.dumps(verb)}, id: "a", index: 0, label: "A", name: "a-1234567890123456789",
             entry: entries(-1)[0], from: {json.dumps(there)} }};
Object.assign(what, {json.dumps(more or {})});
s.voiceAgents = {json.dumps(after)};
{function_source(FOLDERS, "handle")}
handle(what, {json.dumps(out)}, {json.dumps(err)});
console.log(JSON.stringify({{ saved: saved, ops: ops, note: af.note, warning: af.warning, focus: s.focusAgent }}))""")


TRASH = "a-1234567890123456789"


@needs_node
@pytest.mark.parametrize("verb,out,undo", [
    # `restore` is refused while the settings have the agent, changed since.
    ("trash", TRASH, "unreset"),
    ("reset", json.dumps({"trash": TRASH, "entry": {"name": "new"}}), "unreset")])
def test_an_edit_made_during_a_removal_or_a_reset_is_never_lost(verb, out, undo):
    a, b = {"id": "a", "name": "a", "tools": {"x": 1, "y": 2}}, {"id": "b"}
    # Moved, and its keys in another order: the same agent.
    moved = finish(verb, [a, b], [b, {"tools": {"y": 2, "x": 1}, "name": "a", "id": "a"}], out)
    assert moved["saved"] is not None and moved["ops"] == []
    assert [e["id"] for e in moved["saved"]] == (["b"] if verb == "trash" else ["b", "a"])
    edited = finish(verb, [a, b], [{**a, "enabled": False}, b], out)
    assert edited["saved"] is None and edited["ops"] == [undo] and "was changed" in edited["note"]


@needs_node
def test_an_agent_put_back_late_takes_nobody_away_from_where_they_went():
    back = json.dumps({"name": "a"})
    assert finish("restore", [{"id": "b"}], [{"id": "b"}], back)["focus"] == "a"
    late = finish("restore", [{"id": "b"}], [{"id": "b"}], back, there="agents|b|0|1")
    assert late["focus"] == "" and late["saved"] is not None


SAID = "a does not read these notes again, because they or their readers changed since: plan. Share them with it again if it should"


@needs_node
def test_what_a_restore_that_worked_still_has_to_tell_is_kept():
    back, err = json.dumps({"name": "a"}), f"agentvoice agents: {SAID}\nsome library: deprecated\n"
    for verb, before in (("restore", [{"id": "b"}]), ("unreset", [{"id": "a"}])):
        got = finish(verb, before, before, back, err=err)
        assert got["warning"] == SAID and got["saved"] is not None and got["note"] == "", verb
    failed = finish("restore", [{"id": "b"}], [{"id": "b"}], "", err="agentvoice agents: no such thing")
    assert failed["warning"] == "" and "no such thing" in failed["note"]


@needs_node
def test_a_move_back_that_worked_with_a_warning_did_not_fail():
    one = [{"id": "b"}]
    warned = finish("rolledback", one, one, json.dumps({"name": "a"}), err="agentvoice agents: " + SAID, note="Nothing was removed.")
    assert warned["note"] == "Nothing was removed." and warned["warning"] == SAID
    failed = finish("rolledback", one, one, "", err="agentvoice agents: disk full", note="Nothing was removed.")
    assert "failed too (disk full)" in failed["note"] and failed["warning"] == ""


@needs_node
def test_a_removal_that_was_not_saved_puts_a_changed_agent_back_too():
    one = [{"id": "a"}]
    again = finish("rolledback", one, one, "", err="agentvoice agents: there is an agent with the id a now", more={"unreset": TRASH})
    assert again["ops"] == ["unreset"] and "failed too" not in again["note"]
    assert finish("rolledback", one, one, "{}", more={"unreset": TRASH})["ops"] == []
    assert '["restore", r.name], "", { verb: "rolledback", unreset: r.name }' in scan(FOLDERS).nocomment


def test_the_warning_stands_on_the_page_until_it_is_seen():
    src = scan(PAGE).nocomment
    at = src.index('objectName: "folderWarning"')
    assert "words: page.s.folders.warning" in src[at:at + 250]
    assert 'onSeen: page.s.folders.warning = ""' in src[at:at + 250]
    # Nothing but the person clears it: the next operation leaves it.
    assert len(re.findall(r'\bwarning = ""', scan(FOLDERS).nocomment)) == 0
    notice = scan(ROOT / "ui" / "KeptNotice.qml").nocomment
    assert "textFormat: Text.PlainText" in notice and "Accessible.AlertMessage" in notice
    assert 'accessibleName: "Got it: " + kept.words' in notice


def test_a_drag_ends_when_the_list_changes_under_it():
    src = scan(ROOT / "pages" / "AgentsAllView.qml").nocomment
    at = src.index("onOrderChanged: if (page.dragFrom >= 0)")
    assert "page.dragFrom = -1" in src[at:at + 200]
    assert "voiceAgents.map" in src[src.index("readonly property string order"):at]


# --- lists and maps are written whole ------------------------------------------------

@needs_node
def test_a_list_or_map_is_never_saved_over_settings_that_were_not_read():
    got = run_js(f"""
var unread = "the settings have not been read yet", error = "", said = [], sent = 0;
var store = {{ failed: function(k) {{ said.push(k) }} }}, Qt = {{ callLater: function(f) {{ f() }} }};
var pending = {{}}, waiting = {{}}, queue = [], view = {{}};
function rebuild() {{}} function pump() {{ sent++ }}
{function_source(STORE, "set")}
set("voiceAgents", [{{id: "x"}}]); set("permissions", {{claude: "ask"}});
var refused = [said.slice(), sent, queue.length];
set("hud", true); unread = ""; set("voiceAgents", []);
console.log(JSON.stringify([refused, sent, queue.length]))""")
    assert got == [[["voiceAgents", "permissions"], 0, 0], 2, 2]
    for path, fn in ((PAGE, "addAgent"), (FOLDERS, "restore"), (FOLDERS, "trashOrphan")):
        assert "store.unread" in function_source(path, fn), fn
    assert "store.unread" in prop(FOLDERS, "orphans")


# --- the rest ----------------------------------------------------------------------------

@needs_node
def test_remove_all_removes_only_the_names_it_asked_about():
    got = run_js(f"""
var sent = [], envChanger = {{}};
var page = {{ envLeft: [], envBusy: false, reserved: false, a: {{shadowed: false}}, target: "sora", name: "Sora",
  runEnv: function(agent, args) {{ sent.push(args.slice(2)) }} }};
{function_source(ADVANCED, "clearEnv")} {function_source(ADVANCED, "unsetEnv")} {function_source(ADVANCED, "removeNextEnv")}
page.unsetEnv = unsetEnv; page.removeNextEnv = removeNextEnv;
clearEnv(["ONE", "TWO"]);
page.target = "hazel";                      // another agent chosen meanwhile
while (page.envLeft.length) removeNextEnv();
page.a.shadowed = true; clearEnv(["THREE"]);
console.log(JSON.stringify(sent))""")
    assert got == [["env", "sora", "unset", "ONE"], ["env", "sora", "unset", "TWO"]]
    assert '"clear"]' not in scan(ADVANCED).nocomment


@needs_node
def test_endpoint_keys_are_saved_one_at_a_time_and_a_failure_waits_to_be_said():
    lib = KEY.read_text().replace(".pragma library", "")
    got = run_js(f"""{lib}
var made = [];
var Qt = {{ createQmlObject: function() {{
  var p = {{ began: true, ok: false, running: false, finished: {{ on: [], connect: function(f) {{ this.on.push(f) }} }} }};
  p.end = function(ok) {{ p.ok = ok; p.running = false; p.finished.on.forEach(function(f) {{ f() }}) }};
  made.push(p); return p }} }};
var out = [];
run(null, "set", "http://a/v1", "k1", "a"); run(null, "set", "http://b/v1", "k2", "b");
out.push(made.map(function(p) {{ return p.running }}));
made[0].end(false);
out.push(made.map(function(p) {{ return p.running }}), pendingFor("a") === null, pendingFor("b") === made[1]);
out.push(takeFailure("a"), takeFailure("a"));
made[1].end(true); out.push(takeFailure("b"), line.length);
console.log(JSON.stringify(out))""")
    assert got[:4] == [[True, False], [False, True], True, True]
    assert got[4].startswith("Not saved for a:") and got[5:] == ["", "", 0]


@needs_node
def test_starting_again_with_no_links_leaves_none():
    got = run_js(f"""
var kept = [];
function commit(links, quarantine) {{ kept.push([links, quarantine]) }}
var page = {{ links: ["a>b"], quarantine: ["c"], readLinks: {{links: ["a>b"]}}, readQuarantine: {{ids: null}} }};
{function_source(CREW, "clearUnreadable")}
clearUnreadable();
page.readLinks.links = null; page.readQuarantine.ids = ["c"]; clearUnreadable();
console.log(JSON.stringify(kept))""")
    assert got == [[[], []], [[], ["c"]]]


@needs_node
def test_an_explicit_null_is_not_the_default():
    """runtime.py tells a missing key from a refused value; so does the page."""
    names = ["notesWrite", "collaboration", "chatSearch"]
    s = scan(CONTEXT).nocomment
    for key in ("mainNotesWrite", "mainCollaboration", "mainAcceptsWork", "mainChatSearch"):
        assert f'saved("{key}"' in s and f's.setting("{key}"' not in s, key
    assert 'a.saved("mainSpeakWhenDone", true) === true' in scan(SETUP).nocomment
    got = run_js(f"""var s = {{cfg: {{x: null}}}}; {function_source(CONTEXT, "saved")}
console.log(JSON.stringify([saved("x", "own"), saved("y", "own")]))""")
    assert got == [None, "own"] and names


@needs_node
def test_a_list_of_too_many_flags_can_be_put_right_one_at_a_time():
    got = run_js(f"""
var puts = 0, root = {{ voiceAgents: [{{id: "a", extraArgs: Array(18).fill("--x")}}],
  agentId: function(e) {{ return e.id }}, put: function() {{ puts++ }} }};
{function_source(OVERLAY, "setAgentField")}
console.log(JSON.stringify([17, 18, 19, 16].map(function(n) {{ return setAgentField("a", "extraArgs", Array(n).fill("--x"), 0) }})))""")
    assert got == [True, False, False, True]


def test_an_extra_agent_is_never_left_with_no_wake_phrase():
    src = scan(SETUP).nocomment
    at = src.index('v === "" && page.wake !== ""')
    assert "wakeRow.refused = true" in src[at:at + 200]


def test_a_brief_stays_as_it_was_sent_until_it_is_answered():
    src = scan(ROOT / "ui" / "SendSheet.qml").nocomment
    assert "readonly property bool locked: sending || sent || !loaded" in src
    assert src.count("enabled: !sheet.locked") == 2
    assert "if (sheet.locked" in function_source(ROOT / "ui" / "SendSheet.qml", "send")
