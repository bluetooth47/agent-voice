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
from test_note_drafts import drive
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
    assert '"--was"' in function_source(EDITOR, "pump") and '"--base"' in function_source(EDITOR, "pump")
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


def test_a_draft_is_let_go_in_two_places_only():
    """It leaves the list when the disk holds it (NoteDrafts.keep); or the
    person discards it, or asks for theirs instead. test_note_drafts.py drives
    the rest."""
    assert {h for h, _ in calls_of(EDITOR, "discard")} == {"function close"}
    assert {h for h, _ in calls_of(EDITOR, "giveUp")} == {"function reloadTheirs"}
    assert "splice" not in EDITOR.read_text()
    assert "commit()" in function_source(EDITOR, "leave")
    assert "editor.leave()" in scan(PANEL).nocomment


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
    assert "(doc.sent !== null || doc.again)" in scan(EDITOR).nocomment
    assert "paused: mover.busy" in scan(GRID).nocomment and "paused: mover.busy" in scan(PANEL).nocomment


def test_a_new_communal_note_is_never_made_for_every_agent_by_default():
    assert 'newReaders || "@none"' in function_source(EDITOR, "pump")


def test_only_an_agent_that_needs_a_folder_is_refused_for_having_none():
    for path in (PANEL, GRID):
        src = scan(path).nocomment
        assert src.count('.kind === "voice" &&') >= 1, path.name


def test_text_typed_into_a_note_that_is_gone_is_still_kept():
    got = drive("""
put("communal", "plans", "old words", ["main"]); open("communal", "plans"); type("kept"); delete disk["communal/plans"]; poll();
ed.leave(); open("communal", "plans"); type("kept, then more"); ed.leave();
console.log(JSON.stringify(kept()));""")
    assert got == [["communal", "plans", "kept, then more"]]


@node
@pytest.mark.parametrize("typed", [False, True], ids=["untouched", "typed"])
def test_an_agents_tab_stops_showing_a_note_the_agent_no_longer_reads(typed):
    got = drive(f"""
put("communal", "plans", "old words", ["main", "sora"]); ed.reader = "sora"; open("communal", "plans");
if ({json.dumps(typed)}) type("my own words");
disk["communal/plans"].readers = ["main"]; poll();
console.log(JSON.stringify([ed.noteName, box.text, kept(), said]));""")
    name, shown, draft, told = got
    assert name == "" and shown == ""
    assert draft == ([["communal", "plans", "my own words"]] if typed else [])
    assert len(told) == 1 and ("Communal" in told[0]) == typed
    assert "reader: np.target" in scan(PANEL).nocomment
    assert "reader:" not in scan(GRID).nocomment


@node
def test_a_note_moved_into_another_agents_folder_leaves_the_tab():
    got = drive("""
put("communal", "plans", "old words", ["main", "sora"]); ed.reader = "sora"; open("communal", "plans"); type("my own words");
put("main", "plans", "old words"); delete disk["communal/plans"]; poll();
console.log(JSON.stringify([ed.noteName, kept(), said.length]));""")
    assert got == ["", [["communal", "plans", "my own words"]], 1]


def test_a_note_is_followed_only_after_a_change_made_to_it_here():
    """Another agent's note of the same name is not the one that was typed in."""
    assert calls_of(EDITOR, "follow") == [] and calls_of(EDITOR, "namesakes") == []
    assert {h for h, _ in calls_of(EDITOR, "moved")} == {"function follow", "function withdraw"}
    assert "editor.noteHome === d.from) editor.follow(d.home)" in scan(GRID).nocomment


@node
def test_a_question_names_who_is_about_to_get_the_note():
    """Serious 12: it said "Share x?" and never to whom."""
    got = run_js(MOVER, ["label", "question"], """
var names = {main: "Theo", sora: "Sora"};
var reading = {name: function(i) { return names[i] || i }, who: function(r) { return r.map(reading.name).join() },
               reads: function(n, i) { return n.readers.indexOf(i) >= 0 }, join: function(l) { return l.join(" and ") }};
var mover = {label: label}, n = {name: "x", readers: ["main"], versions: 0};
function to(kind, change, ids) {
  var q = question({kind: kind, change: change, ids: ids, note: n}, {message: "m"});
  return q.lines.filter(function(l) { return /read by$/.test(l.label) })[0].value;
}
console.log(JSON.stringify([to("readers", "add", ["sora", "main"]), to("readers", "all", []), to("copy", "sora"),
                            to("copy", "communal"), to("copy", "all")]));""")
    # An agent's id can be "all": a copy to it is not one for every agent.
    assert got == ["Sora", "every agent, new ones too", "Sora", "every agent, new ones too", "all"]
    assert "ids: ids || []" in function_source(MOVER, "change")


COMBINE = """
var at = {a: {name: "a", home: "main", rev: 1, readers: ["main"]}, b: {name: "b", home: "main", rev: 2, readers: ["main"], tainted: true}};
var note = "", said = "", scope = "", last = null, pending = null, pendingCombine = null, refused = null, landed = [];
var combiner = {running: false, done: true, scope: ""};
var reading = {got: {}, current: true, readersArg: function(r) { return r.join(",") }, who: function(r) { return r.join(" and ") },
               agents: [{id: "main", kind: "main"}, {id: "game", kind: "app"}],
               onlyReader: function(n, i) { return n.readers.length === 1 && n.readers[0] === i }, err: String, find: function(h, n) { return h === "main" && at[n] || null }};
var saidOf = null, label = function(i) { return {main: "Theo", game: "Game"}[i] || i };
Object.defineProperty(globalThis, "busy", {get: function() { return combiner.running || !combiner.done }});
function changed() { reading.current = false }          // the page reads the notes again
function read() { reading.current = true; recheck() }
function combined(home, into) { landed.push(home + "/" + into) }
function answer(d) { combiner.out = JSON.stringify(d); combiner.running = false; combineDone() }
askCombine([at.a, at.b]);
"""
COMBINERS = ["askCombine", "changesSince", "recheck", "combineNotes", "shownAs", "combineDone", "putBackAt", "afterwards"]


@node
def test_combine_sends_each_note_as_the_question_had_it():
    """Final notes review, serious 6: an agent's web text went into a locked
    note while the question was up. The daemon refuses what is not as shown,
    so what is sent is the question's, never a later reading's."""
    got = run_js(MOVER, COMBINERS, COMBINE + """
var c = pendingCombine; at.a = {name: "a", rev: 9, readers: ["main", "sora"], locked: true};
combineNotes(c); console.log(JSON.stringify([combiner.command, pendingCombine]));""")
    assert got == [["agentvoice", "notes", "combine", "main", "a", "a", "b",
                    "--rev", "1", "--was", "main", "--rev", "2", "--was", "main", "--json"], None]


@node
def test_a_combine_refused_as_changed_says_what_and_asks_again():
    got = run_js(MOVER, COMBINERS, COMBINE + """
combineNotes(pendingCombine); at.b = {name: "b", home: "main", rev: 3, readers: ["main"], tainted: true, locked: true};
answer({error: {code: "changed", message: "b has changed"}}); recheck();
var out = [pendingCombine, note]; read(); out.push(pendingCombine.changes, pendingCombine.locked, combiner.running, note);
combineNotes(pendingCombine); out.push(combiner.command.slice(11)); answer({action: "combine"}); read();
console.log(JSON.stringify(out.concat([landed, pendingCombine])));""")
    assert got == [None, "Not combined: b has changed",        # not on the old reading
                   ["b has new text", "b is now locked"], True, False, "",
                   ["--rev", "3", "--was", "main", "--json"], ["main/a"], None]


@node
@pytest.mark.parametrize("after, why", [
    ('delete at.b; read();', "Not combined: b is no longer there."),
    ('reading.got = null; read();', "Not combined: b has changed"),
    ('at.b = {name: "b", rev: 2, readers: ["main", "sora"], tainted: true}; read();',
     "Not combined: b is now read by main and sora. Only notes with the same readers can be combined."),
])
def test_a_refused_combine_is_not_asked_again_when_it_cannot_be_done(after, why):
    got = run_js(MOVER, COMBINERS, COMBINE + """
combineNotes(pendingCombine); answer({error: {code: "changed", message: "b has changed"}}); """ + after + """
console.log(JSON.stringify([pendingCombine === null ? null : pendingCombine.changes, note, combiner.running]));""")
    assert got == [None, why, False]


@node
@pytest.mark.parametrize("home, readers, screen, before, after, link", [
    ("main", ["main"], "", "it can be put back on Theo's Notes tab, under More, Earlier notes.",
     "Combined into a. b can be put back on Theo's Notes tab, under More, Earlier notes.", "main"),
    ("main", ["main"], "main", "stay, and Earlier notes can put it back.", "Combined into a.", ""),
    ("communal", ["main", "sora"], "", "stay, and Earlier notes can put it back.", "Combined into a.", ""),
    ("communal", ["main"], "main", "stay, and Earlier notes can put it back.", "Combined into a.", ""),
    ("communal", ["main", "sora"], "main", "put back on the Communal page's Notes tab, under More, Earlier notes.",
     "Combined into a. b can be put back on the Communal page's Notes tab, under More, Earlier notes.", ""),
    ("game", ["game"], "", "stay in Game's folder, but no page can put it back.", "Combined into a.", ""),
])
def test_combine_says_where_the_others_can_be_put_back(home, readers, screen, before, after, link):
    """Tried on Communal with an agent's own notes, it promised its Earlier notes, which showed (0)."""
    got = run_js(MOVER, COMBINERS, COMBINE + """
scope = "%s"; var r = %s; askCombine([{home: "%s", name: "a", rev: 1, readers: r}, {home: "%s", name: "b", rev: 1, readers: r}]);
var before = afterwards(pendingCombine); combineNotes(pendingCombine); answer({action: "combine"});
console.log(JSON.stringify([before, said, saidOf.agent, saidOf.text === said]));""" % (screen, json.dumps(readers), home, home))
    assert got[0].endswith(before) and got[1:] == [after, link, True]


@node
def test_an_undo_after_a_refused_combine_keeps_its_own_answer():
    """Review: the question put again cleared why the undo was refused."""
    got = run_js(MOVER, COMBINERS + ["undoLast", "undone"], "var undoer = {running: false, done: true};" + COMBINE + """
last = {op: "x"}; combineNotes(pendingCombine); last = {op: "x"}; answer({error: {code: "changed", message: "b has changed"}});
undoLast(); undoer.running = false; undoer.out = JSON.stringify({error: {message: "it has changed"}}); undone(); read();
console.log(JSON.stringify([pendingCombine, note]));""")
    assert got == [None, "Not undone: it has changed"]


@node
@pytest.mark.parametrize("left, said", [
    (["b", "gone"], "Undone. Not listed, being gone or having no folder: B, gone."), ([], "Undone."), (None, "Undone.")])
def test_an_undo_names_who_it_could_not_list(left, said):
    got = run_js(MOVER, ["undone", "leftOut"], """
var mover = {label: function(i) { return i === "b" ? "B" : i }}, scope = "", said = "", note = "", undoer = {done: false, running: false, scope: ""};
function done(d) {}  function changed() {}
undoer.out = JSON.stringify({name: "n", left_out: """ + json.dumps(left) + """}); undone(); console.log(JSON.stringify([said, note]));""")
    assert got == [said, ""]


@node
def test_a_combine_question_about_changed_notes_is_taken_back():
    got = run_js(MOVER, COMBINERS, COMBINE + """
recheck(); var out = [pendingCombine !== null]; at.b = {name: "b", rev: 3, readers: ["main"], tainted: true}; recheck();
console.log(JSON.stringify(out.concat([pendingCombine, note])));""")
    assert got == [True, None, "Not combined: b has new text, since you were asked. Look again, then combine."]


def test_a_read_error_is_not_a_gone_note():
    assert 'd.error.code === "not-found"' in function_source(EDITOR, "shown")
