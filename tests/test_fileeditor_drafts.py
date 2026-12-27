"""Text typed into Communal's rules or defaults is kept until the file is seen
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
var drafts = {}, kept = [];
var Drafts = {get: function(t, f) { return drafts[t + "/" + f] || null },
              set: function(t, f, x, b) { drafts[t + "/" + f] = {text: x, base: b} },
              drop: function(t, f) { delete drafts[t + "/" + f] },
              pending: function() { return false },
              keeper: function() { return {send: function(t, f, x, b) { kept.push(x) }} }};
var box = {text: "my new rule"};
var writer = {running: false};
var fe = {keepDrafts: true, resetting: false, target: "communal", boundTarget: "communal", file: "rules.md",
          keeper: {keep: function(t, f, x, b) { kept.push(x) }}, holding: false, unsaved: "", shown: "old",
          saved: "old", loaded: true, partial: false, busy: false, stamp: "s1", conflictStamp: "", note: "",
          limit: 100, checkDraft: false, draftBase: "", retryAfterRead: false,
          sentChars: function(t) { return t.length }};
with (fe) {}
"""


def run(names, script):
    body = "\n".join(function_source(FE, n) for n in names)
    # The functions say `fe.x` and `x` both, as QML lets them.
    out = subprocess.run([NODE, "-e", STATE + "with (fe) {\n" + body + "\nfe.typed = typed; if (typeof same === 'function') fe.same = same;\n" + script + "\n}"],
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
    got = run(["typed", "same", "restoreDraft", "checkRestored"], """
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
def test_a_restored_draft_typed_back_to_the_file_saves_nothing():
    """It used to leave retryAfterRead set, so the reader saved the emptied text."""
    got = run(["typed", "same", "restoreDraft", "checkRestored"], """
drafts["communal/rules.md"] = {text: "old", base: "s1"};
restoreDraft();
fe.saved = "old"; fe.stamp = "s1"; fe.retryAfterRead = true;
checkRestored();
console.log(JSON.stringify([fe.retryAfterRead, fe.holding]));""")
    assert got == [False, False]


@node
@pytest.mark.parametrize("out, left", [("mine\n", None), ("theirs", "mine")])
def test_the_draft_goes_once_the_file_is_read_back_holding_it(out, left):
    keeper = ROOT / "ui" / "FileKeeper.qml"
    body = function_source(keeper, "landed")
    script = f"""
var drafts = {{"communal/rules.md": {{text: "mine"}}}};
var Drafts = {{get: function(t, f) {{ return drafts[t + "/" + f] || null }},
              drop: function(t, f) {{ delete drafts[t + "/" + f] }}}};
{body}
landed({{target: "communal", file: "rules.md", text: "mine"}}, {json.dumps(out)});
console.log(JSON.stringify(drafts["communal/rules.md"] ? drafts["communal/rules.md"].text : null));"""
    done = subprocess.run([NODE, "-e", script], capture_output=True, text=True, timeout=30)
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout) == left
