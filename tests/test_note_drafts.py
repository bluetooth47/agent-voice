"""Typed text in the note editor: what it is for, and when it may go.

ui/NoteDrafts.js holds one draft per note (typed, on disk, sent); ui/NoteEditor.qml
asks it. Here the editor's own functions run in node against a notes folder
whose reads and writes land when a test says so, because every loss there has
been (2026-12-26) was a question of what happened first.
"""
from __future__ import annotations

import functools
import json
import re
import shutil
import subprocess

import pytest

from qml_scan import ROOT, scan
from test_tool_controls import function_source

EDITOR = ROOT / "ui" / "NoteEditor.qml"
DRAFTS = ROOT / "ui" / "NoteDrafts.js"
NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(NODE is None, reason="node is not installed")

# The daemon's side: `run()` ends the oldest command, `runAll()` every one.
WORLD = r"""
var disk = {}, calls = [], said = [];
function put(home, name, text, readers) {
  var old = disk[home + "/" + name];
  disk[home + "/" + name] = {text: text, rev: old ? old.rev + 1 : 1, readers: readers || (old ? old.readers : [home])};
}
function reply(c) {
  var a = c.command, k = a[3] + "/" + a[5], n = disk[k], opt = function(f) { return a.indexOf(f) < 0 ? null : a[a.indexOf(f) + 1] };
  var no = function(code, m) { return [JSON.stringify({error: {code: code, message: m}}), "agentvoice agents: " + m] };
  if (a[4] === "show") return n ? [JSON.stringify(n), ""] : no("not-found", "there is no note called " + a[5]);
  if (a[4] !== "write") return ["[]", ""];
  if (opt("--readers") !== null && a[3] !== "communal") return no("bad-readers", "not a list of who reads it");
  if (n && opt("--readers") !== null) return no("name-taken", "there is a note called " + a[5] + " already");
  if (n ? opt("--base") !== String(n.rev) : opt("--base") !== null) return ["", "conflict: changed, current rev"];
  if (n && opt("--was") !== arg(n.readers)) return no("changed", "who reads it has changed");
  put(a[3], a[5], JSON.parse(c.input), n ? n.readers : opt("--readers") === "@none" ? [] : [a[3]]);
  n = disk[k];
  return [JSON.stringify({rev: n.rev, readers: n.readers}), ""];
}
function arg(r) { return r === "all" ? "@all" : r.length ? r.join(",") : "@none" }
function runner(ended) {
  return {running: false, again: false, tag: null, start: function() { this.running = true; calls.push(this) },
          end: function(out, err) { calls.splice(calls.indexOf(this), 1); this.running = false; ended.call(this, out, err, this.tag) }};
}
function run() { var c = calls[0], r = reply(c); c.end(r[0], r[1]) }
function later(f) { queue.push(f) }
var queue = [];
function runAll() { for (var i = 0; i < 50 && (calls.length || queue.length); i++) if (queue.length) queue.shift()(); else run() }
var reading = {
  current: true, got: {}, notes: [],
  refresh: function() { this.notes = Object.keys(disk).map(function(k) { return {home: k.split("/")[0], name: k.split("/")[1],
                                                           rev: disk[k].rev, readers: disk[k].readers} }) },
  find: function(h, n) { return this.notes.filter(function(x) { return x.home === h && x.name === n })[0] || null },
  lane: function() { return null }, readersArg: arg, err: String,
  who: function(r) { return r === "all" ? "every agent" : r.join(" and ") || "no agent" },
  reads: function(n, i) { return n.readers === "all" || n.readers.indexOf(i) >= 0 }};
var Qt = {callLater: later};
"""


@functools.lru_cache
def editor_js() -> str:
    """The editor without Qt: its properties, its functions, and the world."""
    s = scan(EDITOR)
    depth = [s.clean[:m.start()].count("{") - s.clean[:m.start()].count("}")
             for m in re.finditer(r"\bfunction (\w+)\(", s.clean)]
    names = [m.group(1) for m, d in zip(re.finditer(r"\bfunction (\w+)\(", s.clean), depth) if d == 1]
    props, reads = [], []
    for line, bare in zip(s.nocomment.splitlines(), s.clean.splitlines()):
        m = re.match(r"  (readonly )?property (?:var|bool|int|string|real|color) (\w+)(?:: (.*))?$", line)
        if m and m.group(2) not in ("nameInput", "newName", "foreground", "dim", "fontFamily", "taken"):
            (reads if m.group(1) else props).append((m.group(2), m.group(3) or '""'))
    ed = ",\n".join([f"{n}: {v}" for n, v in props] + [f"get {n}() {{ with (ed) {{ return {v} }} }}" for n, v in reads])
    functions = "\n".join(function_source(EDITOR, n) + f"\ned.{n} = {n};" for n in names)
    js = DRAFTS.read_text().replace(".pragma library", "")
    exports = ", ".join(sorted(set(re.findall(r"^function (\w+)", js, re.M))) + ["list"])
    return f"""
var Drafts = (function() {{ {js}; return {{ {exports} }} }})();
{WORLD}
var ed = {{ {ed}, taken: function() {{ return "" }}, nameInput: null, forceActiveFocus: function() {{ box.editing = false }},
  changed: function() {{ reading.refresh() }}, gone: function(m) {{ said.push(m) }}, whoReads: function() {{}} }};
ed.reading = reading;
var box = {{text: "", editing: false, reset: function(t) {{ this.text = t; ed.typed() }}}};
with (ed) {{
{functions}
}}
var writer = runner(function(o, e, t) {{ ed.saved(t, o, e) }});
var loader = runner(function(o, e, t) {{ if (this.again) {{ this.again = false; ed.read(); return }}
  ed.answered(t, o, e) }});
var peeker = runner(function(o, e, t) {{ ed.peeked(t, o) }});
var historian = runner(function() {{}});
function type(t) {{ box.editing = true; box.text = t; ed.typed() }}
function blur() {{ box.editing = false; ed.commit(); ed.sync() }}
function poll() {{ reading.refresh(); ed.sync(); runAll() }}
function open(h, n) {{ reading.refresh(); ed.openNote(h, n); runAll() }}
function kept() {{ return ed.drafts().map(function(d) {{ return [d.home, d.name, d.text] }}) }}
"""


def drive(script: str):
    """Run `script` with `ed`, the editor, and `type`, `blur`, `poll`."""
    out = subprocess.run([NODE], input=editor_js() + script, capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr[-3000:]
    return json.loads(out.stdout)


def test_a_draft_does_not_follow_another_note_of_its_name():
    """Serious 1: the private words were saved over the Communal note."""
    got = drive("""
put("sora", "shopping", "private"); put("communal", "shopping", "theirs", ["sora"]);
ed.reader = "sora"; open("sora", "shopping"); type("private, more");
delete disk["sora/shopping"]; poll(); blur(); runAll(); ed.save(); runAll();
console.log(JSON.stringify([disk["communal/shopping"].text, ed.noteHome, ed.noteGone, box.text, kept().length]));""")
    assert got == ["theirs", "sora", True, "private, more", 1]


def test_an_older_save_that_lands_leaves_newer_text_that_was_refused():
    """Serious 2."""
    got = drive("""
put("sora", "n", "one"); open("sora", "n"); type("two"); ed.save();
type("x".repeat(20001)); blur(); runAll();
console.log(JSON.stringify([disk["sora/n"].text, box.text.length, kept().length, ed.holding, ed.noteNote]));""")
    assert got[:4] == ["two", 20001, 1, True] and "at most 20000" in got[4]


@pytest.mark.parametrize("page_goes", [False, True])
def test_a_correction_typed_back_during_a_save_is_not_lost(page_goes):
    """Serious 3: Tuesday, saved, Monday again, left while it was saving."""
    got = drive("""
put("sora", "n", "Monday"); open("sora", "n"); type("Tuesday"); ed.save(); type("Monday"); blur();
""" + ("""reply(calls[0]); calls = []; writer.running = false; Drafts.abandon(); ed.doc = null; ed.noteLoaded = false;
var left = kept(); open("sora", "n"); var shown = [ed.unsaved, ed.conflictRev, box.text]; ed.save(); runAll();
""" if page_goes else """ed.leave(); var left = kept(), shown = null; runAll();
""") + """console.log(JSON.stringify([left, shown, disk["sora/n"].text, disk["sora/n"].rev, kept()]));""")
    assert got == [[["sora", "n", "Monday"]], [True, -1, "Monday"] if page_goes else None, "Monday", 3, []]


def test_an_agents_new_note_opened_from_communal_can_be_saved():
    """Serious 10: `--readers` goes only with a Communal note."""
    got = drive("""
ed.newReaders = "@none"; ed.startNew("sora"); type("body"); ed.named("fresh"); ed.save(); runAll();
ed.close(); ed.startNew("communal"); type("body"); ed.named("other"); ed.save(); runAll();
console.log(JSON.stringify([disk["sora/fresh"], disk["communal/other"], ed.noteNote]));""")
    assert got == [{"text": "body", "rev": 1, "readers": ["sora"]}, {"text": "body", "rev": 1, "readers": []}, ""]


def test_a_note_changed_under_typed_text_is_not_overwritten():
    got = drive("""
put("communal", "n", "one", ["sora"]); open("communal", "n"); type("mine"); put("communal", "n", "theirs", ["sora", "main"]);
blur(); runAll(); ed.save(); runAll();
var before = [disk["communal/n"].text, box.text, ed.conflictText]; ed.keepMine(); runAll();
console.log(JSON.stringify(before.concat([disk["communal/n"].text, kept().length])));""")
    assert got[:2] == ["theirs", "mine"] and "read by sora and main" in got[2]     # who is about to get it
    assert got[3:] == ["mine", 0]


@pytest.mark.parametrize("answer, note", [
    ('["", ""]', "could not be run"), ('["", "agentvoice agents: the disk is full"]', "the disk is full")])
def test_a_save_that_fails_keeps_the_text_and_says_why(answer, note):
    got = drive("""
put("sora", "n", "one"); open("sora", "n"); type("two"); ed.save(); var r = %s; calls[0].end(r[0], r[1]);
var was = [ed.noteNote, kept().length, box.text]; ed.save(); runAll();
console.log(JSON.stringify(was.concat([disk["sora/n"].text, kept().length])));""" % answer)
    assert note in got[0] and got[1:] == [1, "two", "two", 0]


def test_text_left_behind_by_a_switch_is_saved_to_its_own_note():
    got = drive("""
put("sora", "n", "one"); put("main", "n", "other"); open("sora", "n"); type("two"); ed.save(); type("three"); ed.leave();
open("main", "n"); type("mine"); blur(); runAll();
console.log(JSON.stringify([disk["sora/n"].text, disk["main/n"].text, kept()]));""")
    assert got == ["three", "mine", []]


def test_a_read_from_before_a_save_does_not_put_the_old_text_back():
    got = drive("""
put("sora", "n", "one"); open("sora", "n"); ed.read(); var slow = calls.shift(), old = reply(slow); calls.push(slow);
type("two"); ed.save(); var w = calls[1], r = reply(w); w.end(r[0], r[1]); box.editing = false; slow.end(old[0], old[1]); 
var then = [box.text, ed.noteRev]; runAll(); console.log(JSON.stringify([then, box.text, ed.noteRev, kept()]));""")
    assert got == [["two", 2], "two", 2, []]


def test_a_change_of_readers_here_takes_the_draft_and_asks_before_writing():
    """Typed while the note was being shared: the same note, but its new
    readers are named before it goes to them."""
    got = drive("""
put("sora", "n", "one"); open("sora", "n"); ed.paused = true; type("for me only"); blur(); var early = calls.length;
disk["communal/n"] = {text: "one", rev: 1, readers: ["main", "sora"]}; delete disk["sora/n"]; reading.refresh();
ed.follow("communal"); ed.paused = false; ed.pump(); runAll();
console.log(JSON.stringify([disk["communal/n"].text, disk["sora/n"] || null, box.text, ed.noteHome, ed.conflictText, early]));""")
    assert got[:4] == ["one", None, "for me only", "communal"] and "read by main and sora" in got[4]
    assert got[5] == 0


def test_a_missed_change_is_shown_once_the_box_is_left():
    got = drive("""
put("sora", "n", "one"); open("sora", "n"); box.editing = true; put("sora", "n", "outside"); poll();
var during = box.text; blur(); runAll(); console.log(JSON.stringify([during, box.text]));""")
    assert got == ["one", "outside"]


def test_the_name_of_a_new_note_is_fixed_while_it_is_being_made():
    assert "enabled: !ed.saving" in EDITOR.read_text().split("sourceComponent: TextField")[1][:400]
    got = drive("""
ed.startNew("communal"); type("one"); ed.named("first"); ed.save(); type("two"); blur(); runAll();
console.log(JSON.stringify([disk["communal/first"].text, ed.noteName, kept()]));""")
    assert got == ["two", "first", []]


def test_history_is_read_again_after_a_save():
    got = drive("""
put("sora", "n", "one"); open("sora", "n"); ed.showHistory = true; type("two"); ed.save(); run();
console.log(JSON.stringify(calls.map(function(c) { return c.command[4] })));""")
    assert got == ["history"]


def test_a_name_alone_is_discarded_only_by_a_button_that_says_so():
    assert drive('ed.startNew("communal"); ed.named("x"); console.log(JSON.stringify([ed.unsaved, ed.holding, ed.mayLeave()]))') \
        == [True, False, True]
    assert 'text: ed.unsaved && !ed.untried && !ed.saving ? "Discard and close" : "Close"' in EDITOR.read_text()
    # Pressed without the box being left first (a screen reader's press): text
    # nobody asked to save is saved, or kept with the reason.
    got = drive("""
put("sora", "n", "one"); open("sora", "n"); type("two"); ed.close(); runAll(); var a = [disk["sora/n"].text, ed.isOpen];
open("sora", "n"); type("x".repeat(20001)); ed.close(); runAll();
console.log(JSON.stringify(a.concat([ed.isOpen, kept().length, ed.noteNote.indexOf("at most") > 0])));""")
    assert got == ["two", False, True, 1, True]


def test_what_the_box_cannot_show_is_not_typing():
    got = drive(r"""
put("sora", "n", "a\u00a0b\r\nc"); open("sora", "n"); box.text = "a b\nc"; ed.typed();
console.log(JSON.stringify([ed.unsaved, kept().length]));""")
    assert got == [False, 0]


def test_a_new_notes_first_save_cut_off_by_leaving_is_found_again():
    got = drive("""
ed.startNew("communal"); type("one"); ed.named("first"); ed.save(); type("two");
reply(calls[0]); calls = []; writer.running = false; Drafts.abandon(); ed.doc = null;
reading.refresh(); ed.startNew("communal"); runAll();
var back = [ed.noteName, ed.unsaved, box.text]; ed.save(); runAll();
console.log(JSON.stringify([back, disk["communal/first"].text, kept()]));""")
    assert got == [["first", True, "two"], "two", []]


def test_a_renamed_new_note_is_not_taken_for_the_one_its_first_save_made():
    got = drive("""
ed.startNew("communal"); type("one"); ed.named("first"); ed.save(); reply(calls[0]); calls[0].end("", "");
poll = null; reading.refresh(); ed.sync();                       // looks whether `first` was made
ed.named("second"); type("other words"); runAll();
var held = [ed.creating, ed.doc.name]; ed.save(); runAll();
console.log(JSON.stringify([held, disk["communal/first"].text, disk["communal/second"].text]));""")
    assert got == [[True, "second"], "one", "other words"]


def test_typed_back_to_a_text_the_disk_no_longer_holds_is_not_saved():
    got = drive("""
put("sora", "n", "A"); open("sora", "n"); type("B"); ed.save(); type("A"); put("sora", "n", "C"); blur(); runAll();
console.log(JSON.stringify([box.text, kept(), ed.conflictRev, disk["sora/n"].text]));""")
    assert got == ["A", [["sora", "n", "A"]], 2, "C"]
    got = drive("""
put("sora", "n", "A"); open("sora", "n"); type("B"); delete disk["sora/n"]; poll(); type("A"); ed.leave();
console.log(JSON.stringify(kept()));""")
    assert got == [["sora", "n", "A"]]


def test_a_save_that_waited_and_was_typed_back_does_not_wait_for_ever():
    got = drive("""
put("sora", "n", "A"); open("sora", "n"); ed.paused = true; type("B"); ed.save(); type("A"); ed.paused = false; ed.pump(); runAll();
console.log(JSON.stringify([ed.saving, disk["sora/n"].text, kept(), disk["sora/n"].rev]));""")
    assert got == [False, "A", [], 1]              # nothing written: it would drop the web-text mark


def test_two_drafts_that_came_to_one_name_are_both_reached():
    got = drive("""
put("communal", "x", "c", ["sora"]); open("communal", "x"); type("first"); delete disk["communal/x"]; poll(); ed.leave();
put("sora", "x", "s"); open("sora", "x"); ed.paused = true; type("second");
disk["communal/x"] = {text: "s", rev: 1, readers: ["main", "sora"]}; delete disk["sora/x"]; reading.refresh();
ed.follow("communal"); ed.paused = false; ed.pump(); runAll();
var ids = ed.drafts().map(function(d) { return d.id }), seen = [];
ed.leave(); runAll();
ids.forEach(function(i) { ed.openNote("communal", "x", i); seen.push(box.text); ed.display(null) });
console.log(JSON.stringify(seen.sort()));""")
    assert got == ["first", "second"]


def test_why_a_save_failed_is_still_said_after_another_agent_was_chosen():
    got = drive("""
put("sora", "n", "one"); open("sora", "n"); type("two"); ed.save(); ed.leave(); calls[0].end("", "agentvoice agents: the disk is full");
open("sora", "n"); console.log(JSON.stringify([box.text, ed.noteNote]));""")
    assert got[0] == "two" and "the disk is full" in got[1] and "kept here" in got[1]


def test_reload_shows_theirs_at_once():
    got = drive("""
put("sora", "n", "one"); open("sora", "n"); type("mine"); put("sora", "n", "theirs"); blur(); runAll(); calls = [];
ed.reloadTheirs(); console.log(JSON.stringify([box.text, ed.unsaved, kept(), ed.noteRev]));""")
    assert got == ["theirs", False, [], 2]


def test_a_new_name_already_taken_offers_theirs_or_mine():
    got = drive("""
put("communal", "x", "theirs", ["main"]); ed.startNew("communal"); type("mine"); ed.named("x"); ed.save(); runAll();
var a = [ed.conflictRev, ed.conflictText.indexOf("read by main") > 0, disk["communal/x"].text]; ed.keepMine(); runAll();
console.log(JSON.stringify(a.concat([disk["communal/x"].text, disk["communal/x"].readers])));""")
    assert got == [1, True, "theirs", "mine", ["main"]]


def test_a_change_a_listing_told_of_is_not_forgotten_by_typing_back():
    got = drive("""
put("sora", "n", "A"); open("sora", "n"); type("B"); put("sora", "n", "C"); poll(); type("A"); blur(); runAll();
console.log(JSON.stringify([box.text, kept().length, ed.conflictRev, disk["sora/n"].text]));""")
    assert got == ["A", 1, 2, "C"]


def test_a_first_save_found_again_names_readers_it_got_since():
    got = drive("""
ed.startNew("communal"); type("one"); ed.named("first"); ed.save(); reply(calls[0]); calls[0].end("", "");
disk["communal/first"].readers = ["main"]; type("private"); reading.refresh(); ed.sync(); runAll(); blur(); runAll();
console.log(JSON.stringify([disk["communal/first"].text, box.text, ed.conflictText.indexOf("read by main") > 0]));""")
    assert got == ["one", "private", True]


def test_typing_back_to_what_was_sent_leaves_nothing_listed():
    got = drive("""
put("sora", "n", "A"); open("sora", "n"); type("B"); ed.save(); type("C"); ed.save(); type("B"); runAll();
console.log(JSON.stringify([kept(), ed.saving, disk["sora/n"].rev]));""")
    assert got == [[], False, 2]


def test_who_would_get_it_is_said_as_long_as_keep_mine_is_offered():
    got = drive("""
put("communal", "x", "theirs", ["main"]); ed.startNew("communal"); type("mine"); ed.named("x"); ed.save(); runAll();
ed.named("x "); ed.mayLeave(); var a = ed.conflictText; ed.named("y");
console.log(JSON.stringify([a.indexOf("read by main") > 0, ed.conflictText, ed.conflictRev]));""")
    assert got == [True, "", -1]


def test_the_same_words_typed_again_over_a_newer_text_are_an_edit():
    got = drive("""
put("sora", "n", "A"); open("sora", "n"); type("B"); ed.save(); runAll(); blur(); put("sora", "n", "C"); poll();
var shown = box.text; type("B"); blur(); runAll(); console.log(JSON.stringify([shown, disk["sora/n"].text]));""")
    assert got == ["C", "B"]


def test_the_same_words_after_a_save_was_called_off_are_saved():
    got = drive("""
put("sora", "n", "A"); open("sora", "n"); ed.paused = true; type("B"); blur(); type("A"); ed.paused = false; ed.pump(); runAll();
type("B"); blur(); runAll(); console.log(JSON.stringify([disk["sora/n"].text, kept()]));""")
    assert got == ["B", []]


def test_a_change_seen_while_a_save_waits_is_not_forgotten_by_typing_back():
    got = drive("""
put("sora", "n", "A"); open("sora", "n"); ed.paused = true; type("B"); blur(); put("sora", "n", "C"); poll(); type("A");
ed.paused = false; ed.pump(); blur(); runAll(); poll();
console.log(JSON.stringify([box.text, kept().length, disk["sora/n"].text]));""")
    assert got == ["A", 1, "C"]


def test_the_readers_named_beside_keep_mine_are_the_ones_it_would_go_to():
    """Its words are a QML binding: `tick` is what makes it follow doc.theirs
    when readers change and the rev does not."""
    assert "conflictText: tick >= 0 && " in EDITOR.read_text()
    got = drive("""
put("communal", "n", "one", ["main"]); open("communal", "n"); type("secret"); disk["communal/n"].readers = ["main", "sora"];
blur(); runAll(); disk["communal/n"].readers = "all"; ed.leave(); open("communal", "n");
console.log(JSON.stringify([ed.conflictText.indexOf("read by every agent") > 0, disk["communal/n"].text]));""")
    assert got == [True, "one"]


@pytest.mark.parametrize("reader", ["", "sora"])
@pytest.mark.parametrize("typed", ["", "mine"])
def test_a_note_that_goes_is_never_swapped_for_its_namesake(reader, typed):
    """Final notes review: it was, draft and all, whether or not anything was typed."""
    got = drive("""
put("sora", "n", "one"); put("communal", "n", "theirs", ["sora"]); ed.reader = "%s"; open("sora", "n"); %s
delete disk["sora/n"]; poll(); blur(); runAll(); poll(); if (ed.isOpen) ed.save(); runAll();
console.log(JSON.stringify([disk["communal/n"], ed.isOpen, ed.isOpen ? [ed.noteHome, box.text] : null, kept()]));""" % (
        reader, 'type("mine");' if typed else ""))
    theirs = {"text": "theirs", "rev": 1, "readers": ["sora"]}
    assert got == ([theirs, True, ["sora", "mine"], [["sora", "n", "mine"]]] if typed else [theirs, False, None, []])
