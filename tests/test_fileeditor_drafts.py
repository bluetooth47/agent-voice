"""Text typed into Communal's rules or defaults is kept until the file is known
to hold it (ui/FileEditor.qml with keepDrafts, ui/FileDrafts.js): a save that
failed, or one still running, used to be lost when the page was left."""
from __future__ import annotations

import json
import shutil
import subprocess

import pytest

from qml_scan import ROOT
from test_tool_controls import function_source

FE = ROOT / "ui" / "FileEditor.qml"
NODE = shutil.which("node")
node = pytest.mark.skipif(NODE is None, reason="node is not installed")

STATE = """
var drafts = {}, kept = [], saves = [], Qt = {callLater: function(f) { f() }};
var Drafts = {stampOf: function(t) { return "stamp of " + t }, get: function(t, f) { return drafts[t + "/" + f] || null },
              set: function(t, f, x, b, sent) { drafts[t + "/" + f] = {text: x, base: b, sent: sent || ""} },
              drop: function(t, f) { delete drafts[t + "/" + f] },
              pending: function() { return false }, sending: function() {},
              keeper: function() { return {send: function(t, f, x, b) { kept.push(x) }} }};
var box = {text: "my new rule"};
var writer = {running: false};
var fe = {keepDrafts: true, resetting: false, target: "communal", boundTarget: "communal", file: "rules.md",
          keeper: {keep: function(t, f, x, b) { kept.push(x) }}, holding: false, unsaved: "", shown: "old",
          saved: "old", loaded: true, partial: false, busy: false, stamp: "s1", conflictStamp: "", note: "",
          limit: 100, checkDraft: false, draftBase: "", draftSent: "", reloading: false, exists: true, file: "rules.md", save: function(t) { saves.push(t) }, retryAfterRead: false,
          sentChars: function(t) { return t.length }};
with (fe) {}
"""


def run(names, script):
    body = "\n".join(function_source(FE, n) for n in names)
    # The functions say `fe.x` and `x` both, as QML lets them.
    out = subprocess.run([NODE, "-e", STATE + "with (fe) {\n" + body + "\n" + "".join(f"fe.{n} = {n}; " for n in names) + "\n" + script + "\n}"],
                         capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


@node
@pytest.mark.parametrize("state, handed", [
    ("writer.running = true", []),                                   # the write dies with the editor
    ("fe.holding = true; fe.unsaved = 'my new rule'", []),           # already refused once
    ("fe.partial = true", []),                                       # would drop the rest of the file
    ("", ["my new rule"])])                                          # never tried: saved, and kept too
def test_leaving_the_page_keeps_what_the_file_does_not_hold(state, handed):
    got = run(["typed", "track", "handOff"], state + """;
handOff("communal");
console.log(JSON.stringify([kept, drafts["communal/rules.md"] ? drafts["communal/rules.md"].text : null]));""")
    assert got == [handed, "my new rule"]


@node
def test_kept_text_is_not_written_over_a_file_that_changed():
    got = run(["typed", "landed", "settled", "restoreDraft", "checkRestored"], """
drafts["communal/rules.md"] = {text: "mine", base: "s0"};
restoreDraft();
var before = [fe.holding, fe.unsaved, fe.checkDraft];
fe.saved = "theirs"; fe.stamp = "s1"; fe.retryAfterRead = true;
checkRestored();
console.log(JSON.stringify([before, fe.conflictStamp, fe.stamp, fe.retryAfterRead, fe.holding]));""")
    assert got == [[True, "mine", True], "s1", "s0", False, True]


def test_communals_editors_keep_their_text():
    page = (ROOT / "pages" / "CommunalPage.qml").read_text()
    assert page.count("keepDrafts: true") == 2


@node
def test_a_restored_draft_that_only_looks_like_the_file_is_kept():
    """A tab reads back as a space: only the stamp says that it landed."""
    got = run(["typed", "landed", "settled", "restoreDraft", "checkRestored"], """
drafts["communal/rules.md"] = {text: "old", base: "s1"};
restoreDraft();
fe.saved = "old"; fe.stamp = "s1"; fe.retryAfterRead = true;
checkRestored();
console.log(JSON.stringify([fe.conflictStamp, fe.holding, fe.unsaved]));""")
    assert got == ["", True, "old"]


@node
@pytest.mark.parametrize("out, left", [("stamp of mine", None), ("stamp of theirs", "mine")])
def test_the_draft_goes_once_the_file_is_read_back_holding_it(out, left):
    keeper = ROOT / "ui" / "FileKeeper.qml"
    body = function_source(keeper, "landed")
    assert "keeper.landed(keeper.job, f.stamp)" in keeper.read_text()
    script = f"""
var drafts = {{"communal/rules.md": {{text: "mine"}}}};
var Drafts = {{stampOf: function(t) {{ return "stamp of " + t }}, get: function(t, f) {{ return drafts[t + "/" + f] || null }},
              drop: function(t, f) {{ delete drafts[t + "/" + f] }}}};
{body}
landed({{target: "communal", file: "rules.md", text: "mine"}}, {json.dumps(out)});
console.log(JSON.stringify(drafts["communal/rules.md"] ? drafts["communal/rules.md"].text : null));"""
    done = subprocess.run([NODE, "-e", script], capture_output=True, text=True, timeout=30)
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout) == left


@node
@pytest.mark.parametrize("saved, problem, keep, saves, conflict", [
    ("Their old words", "", False, [], "s9"),           # serious 6: never seen, so never written over
    ("Their old words", "", True, [], "s9"),
    ("", "it is not UTF-8 text", False, [], "s9"),
    ("", "", False, [], "s9"),                           # only a comment, which a read hides
    ("", "empty", False, ["my new rule"], "")])         # there, and empty
def test_text_typed_before_the_file_was_read_is_not_saved_over_it(saved, problem, keep, saves, conflict):
    got = run(["typed", "landed", "settled", "checkRestored", "took"], f"""
fe.keepDrafts = {json.dumps(keep)}; fe.loaded = false; fe.stamp = ""; fe.saved = "";
fe.holding = true; fe.unsaved = "my new rule"; fe.retryAfterRead = true;
took({{exists: true, stamp: {json.dumps("stamp of " if problem == "empty" else "s9")}, full: {json.dumps(saved)}, problem: ""}});
console.log(JSON.stringify([saves, fe.conflictStamp, fe.holding, fe.unsaved, fe.note !== ""]));""")
    assert got == [saves, conflict, True, "my new rule", conflict != ""]


@node
@pytest.mark.parametrize("draft", ["<!-- look at this -->\nold", "o\tld"])
def test_an_edit_the_read_hides_is_kept_until_the_file_holds_it(draft):
    """Serious 11: a read drops leading comments and tabs, so a draft that
    differed only by one looked saved when its save had failed."""
    script = f"""
drafts["communal/rules.md"] = {{text: {json.dumps(draft)}, base: "s1", sent: ""}};
restoreDraft();
took({{exists: true, stamp: %s, full: "old"}});
console.log(JSON.stringify([fe.holding, fe.unsaved, fe.conflictStamp, Object.keys(drafts).length]));"""
    names = ["typed", "landed", "settled", "restoreDraft", "checkRestored", "took"]
    assert run(names, script % '"s1"') == [True, draft, "", 1]
    assert run(names, script % f"Drafts.stampOf({json.dumps(draft)})") == [False, "", "", 0]


@node
def test_a_restored_draft_waiting_to_be_saved_is_saved_on_the_file_it_was_typed_on():
    got = run(["typed", "landed", "settled", "restoreDraft", "checkRestored", "took"], """
drafts["communal/rules.md"] = {text: "mine", base: "s1", sent: ""};
restoreDraft(); fe.retryAfterRead = true;
took({exists: true, stamp: "s1", full: "old"});
console.log(JSON.stringify([saves, fe.conflictStamp]));""")
    assert got == [["mine"], ""]


@node
def test_the_stamp_is_the_daemons():
    import agentfs
    texts = ["", "abc", "a" * 55, "b" * 56, "c" * 64, "d" * 119, "é — 🙂\n<!-- x -->\t", "z" * 1500]
    js = (ROOT / "ui" / "FileDrafts.js").read_text().replace(".pragma library", "")
    out = subprocess.run([NODE], input=js + f"\nconsole.log(JSON.stringify({json.dumps(texts)}.map(stampOf)))",
                         capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    assert json.loads(out.stdout) == [agentfs._stamp_from(t.encode()) for t in texts]


@node
def test_reload_lets_go_of_what_was_typed_only_once_theirs_was_read():
    names = ["typed", "landed", "settled", "checkRestored", "took", "unread", "reloadTheirs"]
    start = """
var box = {text: "mine", reset: function(t) { this.text = t }}; function read() {}
fe.holding = true; fe.unsaved = "mine"; fe.conflictStamp = "s9"; drafts["communal/rules.md"] = {text: "mine"};
reloadTheirs(); """
    end = "console.log(JSON.stringify([fe.holding, fe.conflictStamp, Object.keys(drafts).length, fe.note]))"
    got = run(names, start + 'unread("no answer"); ' + end)
    assert got[:3] == [True, "s9", 1] and "kept" in got[3]
    got = run(names, start + 'took({exists: true, stamp: "s9", full: "", problem: "rules.md could not be read: x"}); ' + end)
    assert got[:3] == [True, "s9", 1] and "could not be read" in got[3]
    got = run(names, start + 'took({exists: true, stamp: "s9", full: "the start", partial: true}); ' + end)
    assert got[:3] == [True, "s9", 1] and "too large" in got[3]
    assert run(names, start + 'took({exists: true, stamp: "s9", full: "theirs"}); ' + end) == [False, "", 0, ""]


def test_a_save_that_gave_no_answer_leaves_nothing_queued():
    src = FE.read_text()
    silent = src[src.index("id: silentCheck"):]
    assert "fe.hasQueued = false" in silent[:silent.index("could not be run")]
    save = function_source(FE, "save")
    assert save.index("fe.hasQueued = false") < save.index("writer.running = true")
