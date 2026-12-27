"""The two Notes screens: an agent's Notes tab (ui/NotesPanel.qml) and
Communal's grid of who gets each note (ui/NoteGrid.qml).

The daemon decides who reads a note and what must be confirmed
(test_note_readers.py, test_notemoves.py). This holds the other half: the
screens change readers only through one mover (ui/NoteMover.qml), which says
what was on screen (`--was`, `--rev`) and adds `--confirm` only from its own
question; a tick is what the daemon last said and nothing else; a list that
cannot be read is drawn as nobody; note names and text are plain text; and
text typed and not saved is kept. The mouse and keyboard walk of both is
bench/preview/targets/notemoves.qml.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess

import pytest

from qml_scan import ROOT, overlay_qml, scan
from test_tool_controls import function_source
from test_transfer_ui import calls_of

MOVER = ROOT / "ui" / "NoteMover.qml"
PANEL = ROOT / "ui" / "NotesPanel.qml"
GRID = ROOT / "ui" / "NoteGrid.qml"
EDITOR = ROOT / "ui" / "NoteEditor.qml"
READING = ROOT / "ui" / "NoteReading.qml"
SCREENS = sorted((ROOT / "ui").glob("Note*.qml")) + [ROOT / "pages" / "AgentNotesTab.qml"]
NODE = shutil.which("node")
node = pytest.mark.skipif(NODE is None, reason="node is not installed")


def run_js(path, names, script):
    body = "\n".join(function_source(path, n) for n in names) + "\n" + script
    out = subprocess.run([NODE, "-e", body], capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def test_the_confirmed_move_and_combine_are_reached_only_from_their_confirms():
    for path in overlay_qml():
        for name in ("transferNote", "combineNotes"):
            got = calls_of(path, name)
            if path == MOVER:
                assert got == [("onConfirmed", "ToolConfirm")], (name, got)
            else:
                assert got == [], (path.name, name, got)


def test_a_question_is_put_only_when_the_daemon_asks_for_it():
    s = scan(MOVER)
    calls = calls_of(MOVER, "question")
    assert [h for h, _ in calls] == ["function finish"], calls
    assert 'if (d.error.code === "needs-confirm") pending = question(job, d.error)' in s.nocomment
    fn = function_source(MOVER, "run")
    assert "--confirm" not in fn


def test_note_commands_are_built_only_in_the_mover():
    built = (r'\["readers",', r'\["copy",', r'"notes",\s*"combine"', r'"notes",\s*"undo"')
    for path in overlay_qml():
        src = scan(path).nocomment
        hits = [p for p in built if re.search(p, src)]
        if path == MOVER:
            assert hits == list(built), hits
        else:
            assert hits == [], (path.name, hits)
        for verb in ("move", "readers", "copy"):
            assert f'"notes", "{verb}"' not in src, (path.name, verb)


def test_a_change_of_readers_says_what_was_shown():
    fn = function_source(MOVER, "change")
    assert '"--was"' in fn and '"--rev"' in fn
    assert '"--rev"' in function_source(MOVER, "makeCopy")
    # And so do a save and a restore from a box left open.
    assert '"--was"' in function_source(EDITOR, "save") and '"--base"' in function_source(EDITOR, "save")
    assert '"--was"' in function_source(EDITOR, "restore")


def test_no_screen_moves_or_drags_a_note():
    """Sharing replaced moving (the person, 2026-12-26)."""
    for path in SCREENS:
        src = scan(path).nocomment
        for word in ("DropLane", "draggable", "Move to", "onMoveRequested", '"move"'):
            assert word not in src, (path.name, word)


@pytest.mark.parametrize("path", SCREENS, ids=lambda p: p.name)
def test_note_text_is_plain(path):
    s = scan(path)
    for m in re.finditer(r"\bText \{", s.clean):
        brace = m.end() - 1
        assert "textFormat: Text.PlainText" in s.nocomment[brace:s.closes[brace]], (path.name, s.lineno(brace))


def test_a_tick_is_only_ever_what_the_daemon_said():
    s = scan(GRID)
    assert not re.search(r"\bchecked\s*=(?!=)", s.nocomment)
    assert "checked: line.n !== null && agent !== null && reading.reads(line.n, agent.id)" in s.nocomment
    assert 'checked: line.n !== null && line.n.readers === "all"' in s.nocomment
    # A reading that failed is dropped, not left up.
    assert "reading.got = null" in scan(READING).nocomment


def test_the_screens_name_no_setting_and_read_the_lanes():
    for path in (PANEL, GRID, MOVER, EDITOR, READING):
        src = scan(path).nocomment
        assert "s.setting(" not in src and "crewQuarantine" not in src, path.name
    assert '["agentvoice", "notes", "lanes", "--json"]' in scan(READING).nocomment


def test_the_grid_opens_an_agents_own_notes_tab():
    src = (ROOT / "pages" / "CommunalPage.qml").read_text()
    assert 'onOpenElsewhere: function(id)' in src and 'goTo("agents", id, "notes")' in src
    assert "ng.openElsewhere(id)" in GRID.read_text()


READERS = ["isList", "ids", "who", "readersArg", "reads", "onlyReader", "name", "join"]
JS_HEAD = ('var names = {main: "Theo", sora: "Sora"};\n'
           'var reading = {name: function(i) { return name(i) }};\n')


@node
@pytest.mark.parametrize("readers, words, arg, theo, only", [
    ("all", "every agent", "@all", True, False),
    ([], "no agent", "@none", False, False),
    (None, "no agent", "", False, False),
    (["main"], "Theo", "main", True, True),
    (["main", "sora"], "Theo and Sora", "main,sora", True, False),
    ({"0": "main", "length": 1}, "Theo", "main", True, True)])    # Qt's sequence
def test_who_reads_it_in_words_and_on_the_command_line(readers, words, arg, theo, only):
    got = run_js(READING, READERS, JS_HEAD + f"""
var r = {json.dumps(readers)};
console.log(JSON.stringify([who(r), readersArg(r), reads({{readers: r}}, "main"),
                            onlyReader({{readers: r}}, "main")]));""")
    assert got == [words, arg, theo, only]


@node
@pytest.mark.parametrize("note, agent, why", [
    ({"name": "x", "readers": None}, {"id": "sora", "label": "Sora"}, "closed"),
    ({"name": "x", "readers": None}, None, "closed"),
    ({"name": "x", "readers": ["main"], "path": "/a", "problem": "Two of this name"},
     {"id": "sora", "label": "Sora"}, "Two of this name"),
    ({"name": "x", "readers": "all"}, {"id": "sora", "label": "Sora"}, "Clear Every agent"),
    ({"name": "x", "readers": "all"}, None, ""),
    ({"name": "x", "readers": []}, {"id": "n", "label": "New", "kind": "voice", "folder": False}, "no folder"),
    ({"name": "x", "readers": []}, {"id": "sora", "label": "Sora", "folder": True}, "")])
def test_why_a_box_of_the_grid_cannot_be_changed(note, agent, why):
    got = run_js(GRID, ["reasonFor"], f"""
var reading = {{ reads: function(n, i) {{ return n.readers === "all" || (n.readers || []).indexOf(i) >= 0 }} }};
console.log(JSON.stringify(reasonFor({json.dumps(note)}, {json.dumps(agent)})));""")
    assert (why in got) if why else got == ""


def test_typed_text_is_kept_before_a_save_can_be_refused():
    fn = function_source(EDITOR, "save")
    assert 0 <= fn.index("stash()") < fn.index('refuse("Give the note a name')
    assert "if (isOpen && box.dirty) box.commit()" in function_source(EDITOR, "leave")
    panel = scan(PANEL).nocomment
    assert "editor.leave()" in panel
    # A draft goes only when it has landed, was typed back out, or is discarded.
    drops = {h for h, _ in calls_of(EDITOR, "drop")}
    assert drops == {"function stash", "function discardDraft", "function shown", "function saved",
                     "function reloadTheirs", "function close",
                     "function follow", "function asNew",
                     "function keepMine", "function rehome", "function withdraw"}, drops


def test_the_grid_is_not_rebuilt_under_the_keyboard():
    """A Repeater over the rows themselves would drop the focus on every
    tick that came back."""
    src = scan(GRID).nocomment
    assert "model: ng.rows.length" in src and "model: ng.agents.length" in src


def test_a_change_is_busy_until_its_answer_is_judged():
    """The answer is judged a moment after the command stops; another one
    started in that gap would take its place and lose it."""
    mover = scan(MOVER).nocomment
    assert "!runner.done || !combiner.done || !undoer.done" in mover
    assert "readonly property bool saving: writer.running || !writer.done" in scan(EDITOR).nocomment
    assert "paused: mover.busy" in scan(GRID).nocomment and "paused: mover.busy" in scan(PANEL).nocomment


def test_a_new_communal_note_is_never_made_for_every_agent_by_default():
    assert 'newReaders || "@none"' in function_source(EDITOR, "save")


def test_only_an_agent_that_needs_a_folder_is_refused_for_having_none():
    for path in (PANEL, GRID):
        src = scan(path).nocomment
        assert src.count('.kind === "voice" &&') >= 1, path.name


# The editor's state as plain variables, so its functions run in node.
EDITOR_STATE = """
var drafts = {}, said = [];
var Drafts = {get: function(k) { return drafts[k] || null }, put: function(k, v) { drafts[k] = v },
              drop: function(k) { delete drafts[k] }};
var resetting = false, isOpen = true, creating = false, saving = false, paused = false, holding = false;
var noteLoaded = true, noteGone = false, noteHome = "communal", noteName = "plans", noteText = "old words";
var noteRev = 3, noteReaders = ["main", "sora"], noteNote = "", newName = "", held = "", draftTick = 0, reader = "";
var box = {text: "old words", editing: false};
function key() { return noteHome + "/" + noteName }
function clearEditor() { holding = false; held = ""; box.text = ""; noteText = "" }
function gone(m) { said.push(m) }
function read() {}
function close() { noteName = "" }
function follow(home) { noteHome = home }
function ids(r) { return Array.isArray(r) ? r : [] }
var reading = {current: true, got: {}, readersArg: String,
               reads: function(n, i) { return n.readers === "all" || ids(n.readers).indexOf(i) >= 0 },
               find: function(h, n) { return reading.notes.filter(function(x) {
                 return x.home === h && x.name === n })[0] || null },
               lane: function() { return null }, notes: []};
Drafts.keys = function() { return Object.keys(drafts) };
var loader = {running: false};
"""


@node
def test_text_typed_into_a_note_that_is_gone_is_still_kept():
    """Opened from a kept draft, so never read: what is typed after that must
    still be stashed."""
    got = run_js(EDITOR, ["stash"], EDITOR_STATE + """
noteLoaded = false; noteGone = true; holding = true; noteText = ""; box.text = "kept, then more";
drafts["communal/plans"] = {text: "kept"};
stash();
console.log(JSON.stringify(drafts["communal/plans"].text));""")
    assert got == "kept, then more"


@node
@pytest.mark.parametrize("typed", [False, True], ids=["untouched", "typed"])
def test_an_agents_tab_stops_showing_a_note_the_agent_no_longer_reads(typed):
    got = run_js(EDITOR, ["namesakes", "sync", "withdraw"], EDITOR_STATE + f"""
reader = "sora"; reading.notes = [{{home: "communal", name: "plans", rev: 3, readers: ["main"]}}];
if ({json.dumps(typed)}) {{ box.text = "my own words"; holding = true }}
sync();
console.log(JSON.stringify([noteName, box.text, drafts["communal/plans"] ? drafts["communal/plans"].text : null,
                            said]));""")
    name, shown, draft, said = got
    assert name == "" and shown == ""
    assert draft == ("my own words" if typed else None)
    assert len(said) == 1 and ("Communal" in said[0]) == typed
    assert "reader: np.target" in scan(PANEL).nocomment
    assert "reader:" not in scan(GRID).nocomment


@node
def test_a_note_moved_into_another_agents_folder_leaves_the_tab():
    got = run_js(EDITOR, ["namesakes", "sync", "withdraw"], EDITOR_STATE + """
reader = "sora"; box.text = "my own words"; holding = true;
reading.notes = [{home: "main", name: "plans", rev: 3, readers: ["main"]}];
sync();
console.log(JSON.stringify([noteName, Object.keys(drafts), drafts["main/plans"].rev, said.length]));""")
    assert got == ["", ["main/plans"], 0, 1]


@node
@pytest.mark.parametrize("homes, keys", [(["communal"], ["communal/plans"]), ([], ["sora/plans"]),
                                         (["main", "theo"], ["sora/plans"])])
def test_a_kept_draft_follows_the_one_note_of_its_name(homes, keys):
    got = run_js(EDITOR, ["namesakes", "rehome"], EDITOR_STATE + f"""
isOpen = false;
drafts["sora/plans"] = {{home: "sora", name: "plans", text: "t", rev: 3}};
reading.notes = {json.dumps([{"home": h, "name": "plans"} for h in homes])};
rehome();
console.log(JSON.stringify(Object.keys(drafts)));""")
    assert got == keys


def test_a_read_error_is_not_a_gone_note():
    assert 'd.error.code === "not-found"' in function_source(EDITOR, "shown")
