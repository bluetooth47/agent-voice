"""The parts of an application agent's settings page (ui/parts): that every
part the contract has is drawn, that what cannot be is said, and what happens
to a choice between the click and the answer.

The functions are taken out of the QML as written and run in node. The parts
themselves are worked by bench/preview/targets/appparts.qml.
"""
from __future__ import annotations

import json
import re

import pytest

import appsettings
from qml_scan import ROOT, scan
from test_agents_page import function_source, needs_node, run_js

PARTS = ROOT / "ui" / "parts"
BOARD = PARTS / "SettingsSections.qml"
VALUES = (PARTS / "values.js").read_text().replace(".pragma library\n", "")
FIX = ROOT / "tests" / "fixtures" / "app-agents" / "v2"
GOOD = {p.parent.name: json.loads(p.read_text()) for p in sorted((FIX / "good").glob("*/settings.json"))}
REPORT = json.loads((FIX / "report.json").read_text())


def values_js(expr: str):
    return run_js(f"{VALUES}\nconsole.log(JSON.stringify({expr}));")


# --- which parts there are ------------------------------------------------------------------

@needs_node
def test_every_part_agent_voice_knows_is_drawn_by_a_file_of_its_own():
    kinds = values_js("KINDS")
    assert sorted(kinds) == sorted(appsettings.KNOWN_PARTS)
    slot = (PARTS / "PartSlot.qml").read_text()
    table = dict(re.findall(r'"([a-z-]+)": (\w+)Part[,} ]', slot))
    assert sorted(table) == sorted(kinds)
    for kind, name in table.items():
        file = name[0].upper() + name[1:] + "Part"
        assert (PARTS / f"{file}.qml").exists(), kind
        assert f"Component {{ id: {name}Part; {file} {{ slot: row }} }}" in slot, kind
    assert sorted(values_js("BARE")) == sorted(set(appsettings.KNOWN_PARTS) - set(appsettings.VALUE_PARTS))


@needs_node
def test_the_five_good_files_have_nothing_that_cannot_be_drawn():
    assert len(GOOD) == 5
    for name, page in GOOD.items():
        parts = [p for s in page["sections"] for p in s["parts"]]
        got = values_js(f"{json.dumps(parts)}.map(function(p) {{ return drawable(p) && (bare(p) || fits(p, p['default'])) }})")
        assert got == [True] * len(parts), name


@needs_node
@pytest.mark.parametrize("part", [
    {"part": "dial"}, {"part": "constructor"}, {"part": "__proto__"}, {"part": None}, {}, None,
    {"part": "choice"}, {"part": "choice", "options": [{"id": 1, "label": "x"}]}, {"part": "menu", "from": "files"},
    {"part": "slider", "min": 5, "max": 1}, {"part": "number", "min": "1", "max": 9}, {"part": "table"}])
def test_a_part_this_page_does_not_know_is_not_drawable(part):
    assert values_js(f"drawable({json.dumps(part)})") is False


def _parts() -> list[dict]:
    ab = [{"id": "a", "label": "A"}, {"id": "b", "label": "B"}]
    return [{"part": "switch"}, {"part": "choice", "options": ab}, {"part": "menu", "options": ab},
            {"part": "menu", "from": "monitors"}, {"part": "slider", "min": 1, "max": 9}, {"part": "number", "min": 1, "max": 9},
            {"part": "path-list"}, {"part": "folder"}, {"part": "text"}, {"part": "text-list"}, {"part": "note-list"},
            {"part": "time-range"}, {"part": "schedule"}, {"part": "table", "columns": ab}]


@needs_node
def test_a_value_agent_voice_takes_can_be_drawn_and_one_of_another_kind_cannot():
    """What the page calls "can't be shown" is never a good value, and never a
    control quietly showing something else."""
    tries = [True, False, "a", "b", "main", 1, 9, 5, 0, 10, 2.5, None, [], ["~/x"], ["a@0"], "~/x", "", ["23:00", "07:00"],
             ["23:00"], ["25:00", "07:00"], {"days": ["mon"], "at": "09:00"}, {"days": ["foo"], "at": "09:00"}, {"days": []},
             [["x", "y"]], [["x"]], [[1, 2]], {"level": 3}, [None], [1]]
    seen = 0
    for part in _parts():
        got = values_js(f"{json.dumps(tries)}.map(function(v) {{ return fits({json.dumps(part)}, v) }})")
        for value, drawn in zip(tries, got):
            if appsettings.misfit(part, value) == "":
                assert drawn, (part, value)
                seen += 1
            if drawn:       # of the right kind at least: what is shown is what is there
                assert type(value) in ((bool,) if part["part"] == "switch" else (str,) if part["part"] in ("choice", "menu", "folder", "text")
                                       else (int,) if part["part"] in ("slider", "number") else (dict,) if part["part"] == "schedule" else (list,)), (part, value)
    assert seen > 20


# --- what is typed ------------------------------------------------------------------------------

@needs_node
def test_a_typed_path_is_tidied_into_one_agent_voice_takes_or_refused():
    good = {"~/Documents/": "~/Documents", " /srv//data/./x ": "/srv/data/x", "~": "~", "~/": "~", "~/a b/c.txt": "~/a b/c.txt",
            "~/*.txt": "~/*.txt", "/srv/.": "/srv", "~/a/././b": "~/a/b"}
    bad = ["", "Documents", "~theo/x", "~/a/../b", "..", "/", "//", "/" + "x" * 600]
    got = values_js(f"{json.dumps(list(good) + bad)}.map(tidyPath)")
    assert [g.get("value") for g in got[:len(good)]] == list(good.values())
    for value in good.values():
        assert appsettings.misfit({"part": "folder"}, value) == "", value
    assert all("why" in g and "value" not in g for g in got[len(good):])


@needs_node
def test_a_typed_time_and_number():
    times = {"7": "07:00", "07:05": "07:05", "705": "07:05", "0705": "07:05", "24:00": None, "23.59": "23:59", "": None, "x": None, "7:5": None}
    assert [g.get("value") for g in values_js(f"{json.dumps(list(times))}.map(tidyTime)")] == list(times.values())
    assert values_js('["5", " 9 ", "10", "0", "4.5", "", "1e1"].map(function(t) { return tidyNumber(t, 1, 9).value || null })') == [5, 9, None, None, None, None, None]


@needs_node
def test_slider_maximum_is_the_last_step_the_daemon_accepts():
    control = (PARTS / "SliderPart.qml").read_text()
    maximum = re.search(r"^    maximum: (.*)$", control, re.M).group(1)
    from_pos = function_source(ROOT / "ui" / "VoiceSlider.qml", "snap")
    got = run_js(f"""
var part = {{def: {{min: 0, max: 10}}, step: 4}};
var minimum = part.def.min, stepSize = part.step, maximum = {maximum};
{from_pos}
console.log(JSON.stringify([maximum, snap(10), snap(4), snap(0)]));
""")
    assert got == [8, 8, 4, 0]
    assert all(appsettings.misfit({"part": "slider", "min": 0, "max": 10, "step": 4}, value) == "" for value in got)
    assert "tidyNumber(text, slider.minimum, slider.maximum)" in control


@needs_node
def test_up_to_date_never_stands_while_it_is_not():
    now = [{"label": "Still building", "busy": True, "problem": ""}, {"label": "", "busy": True, "problem": ""},
           {"label": "", "busy": False, "problem": "It stopped."}, {"label": "", "busy": False, "problem": ""}]
    assert values_js(f"{json.dumps(now)}.map(function(n) {{ return statusLabel(n, 'Up to date') }})") == [
        "Still building", "Working on it", "Needs a look", "Up to date"]


@needs_node
def test_a_picture_is_a_named_file_and_never_a_drawing():
    assert values_js('fileUrl("/home/a b/50%#1?.png")') == "file:///home/a%20b/50%25%231%3F.png"
    names = ["/x/a.png", "/x/a.JPG", "/x/a.webp", "/x/a.svg", "http://x/a.png", "a.png", "/x/png"]
    assert values_js(f"{json.dumps(names)}.map(drawableFile)") == [True, True, True, False, False, False, False]


# --- between the click and the answer --------------------------------------------------------------

FNS = ("itemRow", "revOf", "savedValue", "pickOf", "shown", "begin", "dropPick", "choose", "next", "act", "stop", "undo", "answer", "about", "drop", "settle", "revNow", "stands")


def board_js(body: str, agent: str = "file-agent"):
    row = next(a for a in REPORT["agents"] if a["id"] == agent)
    fns = "\n".join(function_source(BOARD, n) for n in FNS)
    return run_js(f"""
var Values = (function() {{ {VALUES}
  return {{ same: same, plain: plain }} }})();
var agent = {json.dumps(row)}, agentId = agent.id, starting = false, preview = null, canChange = true, live = true, canAct = true;
var jobs = {{ list: agent.items ? agent.items.watches.list : [] }};
var picks = {{}}, queue = [], out = null, note = null, steps = {{}}, item = "", own = agent.settings.page.sections.filter(function(s) {{ return !s["for"] }}), perItem = agent.settings.page.sections.filter(function(s) {{ return s["for"] }}), trouble = "", unsure = false, done = "", question = null, doneAbout = null, sent = [];
function derive(name, get) {{ Object.defineProperty(globalThis, name, {{ get: get }}) }}
derive("asked", function() {{ return question !== null && question.about ? question.about : null }});
derive("saved", function() {{ return done !== "" && doneAbout ? {{ item: doneAbout.item, key: doneAbout.key, bad: false, why: done }} : null }});
derive("saysQuestion", function() {{ return question !== null && asked !== null && stands(asked.item, asked.key) }});
var patience = {{ restart: function() {{}}, stop: function() {{}} }};
// As the frame does: what it said last is gone once a change goes out.
function changed(v, item, rev) {{ sent.push([v, item, rev]); done = ""; doneAbout = about(); trouble = "" }}
var losses = [];
function lost(id, labels) {{ losses.push([id, labels]) }}
function acted(does, item) {{ sent.push([does, item]) }}
function stopped(item, rev) {{ sent.push(["stop", item, rev]) }}
function questionConfirmed() {{ sent.push(["yes"]); doneAbout = about(); question = null }}
function questionCancelled() {{ sent.push(["no"]); question = null }}
function undoWanted() {{ sent.push(["undo"]); done = ""; doneAbout = about() }}
{fns}
var LIMIT = {{ key: "limit" }}, ANSWERS = {{ key: "answers" }};
// The frame saved what was sent last, and the report shows it.
function save() {{
  var s = sent[sent.length - 1], row = s[1] === "" ? agent.choices : itemRow(s[1]);
  row.values = Object.assign({{}}, row.values, s[0]); row.rev++; done = "Saved.";
}}
{body}
""")


@needs_node
def test_a_pick_shows_at_once_and_stays_when_it_is_saved():
    assert board_js("""
      choose(agentId, "", LIMIT, 3, null);
      var a = [shown("", LIMIT), savedValue("", "limit"), sent.length];
      done = "Saved."; save(); settle();
      console.log(JSON.stringify([a, shown("", LIMIT), Object.keys(picks).length, saved.key, sent]));
    """) == [[3, 5, 1], 3, 0, "limit", [[{"limit": 3}, "", 7]]]


@needs_node
def test_a_save_and_its_undo_are_said_beside_the_setting_all_the_way_so_nothing_above_it_moves():
    """The page's own line comes and goes above the settings, and moved every
    control for as long as it stood: `saysDone` keeps it away from the click
    until the next change."""
    saysdone = re.search(r"property bool saysDone: (.*)", BOARD.read_text()).group(1)
    assert board_js(f"""
      function says() {{ return {saysdone} }}
      var a = [says()];
      choose(agentId, "", LIMIT, 3, null); a.push(says());
      save(); a.push(says()); settle(); a.push(says());
      // Not by a link left behind at another setting.
      undo("", "answers"); a.push(sent.length);
      undo("", "limit"); a.push(says(), sent.length); undo("", "limit"); a.push(sent.length);
      done = "Saved."; settle(); a.push(says(), saved.key);
      // One that is not on the page has no place for it: the page says it.
      doneAbout = {{ item: "", key: "gone" }}; a.push(says());
      doneAbout = null; a.push(says());
      console.log(JSON.stringify(a));
    """) == [False, True, True, True, 1, True, 2, 2, True, "limit", False, False]
    page = (BOARD.parents[2] / "pages/ApplicationAgentsPage.qml").read_text()
    assert "&& !sections.saysDone ? page.shownDone.said" in page
    # And in the head it takes no room: it is laid over it, not in its column.
    head = (BOARD.parent / "PartHead.qml").read_text()
    column = head[head.index("Column {"):head.index("Row {\n    id: mark")]
    assert "slot.note" not in column and "implicitHeight: stack.implicitHeight" in head


@needs_node
def test_a_second_question_stands_under_the_setting_it_is_about_and_its_answer_is_said_there():
    assert board_js("""
      var a = [];
      choose(agentId, "", LIMIT, 9, null);
      question = { words: "More?", about: about() }; settle();
      a.push(asked, saysQuestion, shown("", LIMIT), out);
      // An answer from any other setting is none.
      answer("", "answers", true); answer("w", "limit", true); a.push(sent.length);
      answer("", "limit", false); a.push(sent[sent.length - 1], out); answer("", "limit", true); a.push(sent.length);
      choose(agentId, "", LIMIT, 9, null);
      question = { words: "More?", about: about() }; settle(); answer("", "limit", true);
      a.push(sent[sent.length - 1], out.key); done = "Saved."; settle(); a.push(saved.key, note);
      // One the frame asks by itself (Approve, Start again) is about no setting.
      done = ""; question = { words: "All of it?", about: null }; settle(); a.push(saysQuestion);
      console.log(JSON.stringify(a));
    """) == [{"item": "", "key": "limit"}, True, 5, None, 1, ["no"], None, 2, ["yes"], "limit", "limit", None, False]


def test_undo_waits_for_the_save_to_settle_before_enabling():
    head = (PARTS / "PartHead.qml").read_text().split("id: undo", 1)[1]
    assert "enabled: head.slot.board.canAct" in head
    assert '"Undo (waiting…)"' in head
    link = (ROOT / "ui" / "TextLink.qml").read_text()
    assert "Keys.enabled: visible && enabled" in link
    assert "Accessible.onPressAction: if (link.visible && link.enabled) link.activated()" in link
    page = (BOARD.parents[2] / "pages/ApplicationAgentsPage.qml").read_text()
    notice = page.split('objectName: "appSaved"', 1)[1].split("onActed:", 1)[0]
    assert "actionReason: page.changeRefusal() || (sections.out !== null" in notice


@needs_node
def test_an_answer_that_never_came_is_not_worded_as_a_refusal():
    assert board_js("""
      choose(agentId, "", LIMIT, 9, null); trouble = "No clear answer came back."; unsure = true; settle();
      console.log(JSON.stringify([note.bad, note.unsure]));
    """) == [True, True]
    slot = (PARTS / "PartSlot.qml").read_text()
    assert '(row.note.unsure === true ? "" : "Not changed. ") + row.note.why' in slot


@needs_node
def test_a_refused_or_asked_about_pick_goes_back_and_drops_what_waited():
    assert board_js("""
      choose(agentId, "", LIMIT, 9, null); choose(agentId, "", ANSWERS, 1, null);
      var waited = queue.length; trouble = "It changed."; settle();
      console.log(JSON.stringify([waited, shown("", LIMIT), shown("", ANSWERS), note, sent.length, queue.length]));
    """) == [1, 5, 5, {"item": "", "key": "limit", "bad": True, "unsure": False, "why": "It changed."}, 1, 0]
    # A second question is no refusal: the old value stands and nothing is said here.
    assert board_js("""
      choose(agentId, "", LIMIT, 9, null); settle();
      console.log(JSON.stringify([shown("", LIMIT), note]));
    """) == [5, None]


@needs_node
def test_a_report_on_its_own_never_says_saved():
    assert board_js("""
      settle(); console.log(JSON.stringify([note, picks, sent]));
    """) == [None, {}, []]
    # The same value saved by somebody else at the same rev is no answer either.
    assert board_js("""
      choose(agentId, "", LIMIT, 3, null); done = "Saved."; agent.choices.values.limit = 3; settle();
      console.log(JSON.stringify([note]));
    """) == [None]


@needs_node
def test_one_change_is_out_at_a_time_and_the_next_goes_with_the_new_rev():
    assert board_js("""
      choose(agentId, "", LIMIT, 3, null); choose(agentId, "", ANSWERS, 1, null); choose(agentId, "", LIMIT, 4, null);
      var n = sent.length, held = [shown("", LIMIT), shown("", ANSWERS)];
      save(); settle(); var mid = shown("", LIMIT); save(); settle(); save(); settle();
      console.log(JSON.stringify([n, held, mid, sent, shown("", LIMIT), Object.keys(picks).length]));
    """) == [1, [4, 1], 4, [[{"limit": 3}, "", 7], [{"answers": 1}, "", 8], [{"limit": 4}, "", 9]], 4, 0]


@needs_node
def test_a_choice_goes_with_the_rev_it_was_begun_on_and_on_from_its_own_saves_only():
    """Begun at 7, and somebody else's change made it 12: 7 goes along and the
    daemon refuses it, whichever setting it was. A save of its own is no
    reason to."""
    assert board_js("""
      var b = begin("", LIMIT);
      agent.choices.rev = 12; choose(agentId, "", LIMIT, 3, b); drop();
      agent.choices.rev = 7; b = begin("", LIMIT);
      choose(agentId, "", ANSWERS, 1, null); save(); settle(); choose(agentId, "", LIMIT, 3, b);
      drop(); agent.choices.rev = 20; choose(agentId, "", LIMIT, 2, b);
      console.log(JSON.stringify(sent.map(function(s) { return s[2] })));
    """) == [7, 7, 8, 8]


@needs_node
def test_somebody_elses_same_value_is_not_taken_for_a_save_of_its_own():
    """Refused, while another writer saved just that value: no step of ours, so
    what was begun before it still goes with the old rev."""
    assert board_js("""
      var b = begin("", LIMIT);
      choose(agentId, "", LIMIT, 4, null); choose(agentId, "", ANSWERS, 1, null); save(); settle();
      agent.choices.values.answers = 1; agent.choices.rev = 9; trouble = "It changed."; settle();
      var said = note; choose(agentId, "", { key: "depth" }, "names", b);
      console.log(JSON.stringify([said, sent.map(function(s) { return s[2] })]));
    """) == [{"item": "", "key": "answers", "bad": True, "unsure": False, "why": "It changed."}, [7, 8, 8]]


@needs_node
def test_the_last_of_three_quick_picks_is_the_one_saved():
    assert board_js("""
      [4, 3, 2].forEach(function(n) { choose(agentId, "", LIMIT, n, null) });
      save(); settle(); save(); settle();
      console.log(JSON.stringify([sent, shown("", LIMIT), queue.length]));
    """) == [[[{"limit": 4}, "", 7], [{"limit": 2}, "", 8]], 2, 0]


@needs_node
def test_a_refusal_is_the_frames_to_say_when_its_setting_is_not_on_the_page():
    assert board_js("""
      item = "w1a2b3c4d";
      var a = [stands("", "watches"), stands(item, "finished"), stands(item, "stuckAfter"), stands(item, "quiet"), stands(item, "nosuch"),
               stands("w5e6f7a8b", "finished")];
      jobs.list = []; a.push(stands(item, "finished"));
      console.log(JSON.stringify(a));
    """, "watcher") == [True, True, True, False, False, False, False]


@needs_node
def test_a_refused_row_is_never_put_over_another_row():
    table = PARTS / "TablePart.qml"
    fns = "\n".join(function_source(table, n) for n in ("edit", "stop", "send", "again"))
    out = run_js(f"""
var Values = (function() {{ {VALUES}
  return {{ fits: fits, list: list, oneLine: oneLine }} }})();
var rows = [["Theo"], ["Ana"]], rev = 7, stamp, editing = -1, began = null, last = null, why = "", draft = null, sent = [];
var slot = {{ def: {{ part: "table", columns: [{{ id: "n", label: "N" }}] }}, begin: function() {{ return {{ value: rows, rev: rev }} }},
             commit: function(v, b) {{ sent.push([b.rev, v]) }} }};
var box = {{ text: "", forceActiveFocus: function() {{}} }}, boxes = {{ count: 1 }}, part = {{ cellAt: function() {{ return {{ box: box }} }} }}, Qt = {{ callLater: function() {{}} }};
{fns}
function now(r) {{ rows = r; stamp = JSON.stringify(r) }}
now(rows);
edit(0, rows[0]); box.text = "Theo B";
now([["Sora"], ["Theo"], ["Ana"]]); rev = 8;
send(); again();
var waits = [editing, draft];
edit(1, rows[1]); send();
edit(0, rows[0]); box.text = "Sora B"; send(); again();
console.log(JSON.stringify([waits, sent, editing, box.text]));
""")
    assert out[0] == [-1, ["Theo B"]]
    assert out[1] == [[7, [["Theo B"], ["Ana"]]], [8, [["Sora"], ["Theo B"], ["Ana"]]], [8, [["Sora B"], ["Theo"], ["Ana"]]]]
    assert out[2:] == [0, "Sora B"]         # the same table: straight back to where it was


@needs_node
def test_nothing_is_sent_from_another_agent_an_ended_watch_or_while_off():
    assert board_js("""
      choose("web-agent", "", LIMIT, 3, null); live = false; choose(agentId, "", LIMIT, 3, null); live = true;
      choose(agentId, "", LIMIT, 5, null); canAct = false; act("", { key: "index", does: "index.rebuild" });
      console.log(JSON.stringify([sent, picks]));
    """) == [[], {}]
    assert board_js("""
      choose(agentId, "gone", { key: "phone" }, false, null);
      console.log(JSON.stringify([sent, picks, queue]));
    """, "watcher") == [[], {}, []]


@needs_node
def test_a_watchs_choice_carries_its_own_rev_and_leaves_the_others():
    assert board_js("""
      var P = { key: "quietOn" };
      choose(agentId, "w1a2b3c4d", P, true, null);
      console.log(JSON.stringify([sent, shown("w1a2b3c4d", P), shown("w5e6f7a8b", P)]));
    """, "watcher") == [[[{"quietOn": True}, "w1a2b3c4d", 3]], True, False]


@needs_node
def test_a_value_that_could_not_be_read_is_never_shown_as_the_default():
    ask = 'console.log(JSON.stringify([shown("", { key: "mayChange", "default": [] }) === undefined]))'
    assert board_js(ask, "notes-helper") == [True]
    # Before it is approved nothing is saved, and the start values are said to be that.
    assert board_js('starting = true; console.log(JSON.stringify(shown("", { key: "depth", "default": "quick" })))', "web-agent") == "quick"


@needs_node
def test_a_choice_that_comes_after_another_agent_was_picked_is_said_and_not_sent():
    assert board_js("""
      choose("web-agent", "", { key: "depth", label: "How far it goes" }, "thorough", null);
      console.log(JSON.stringify([losses, sent, picks]));
    """) == [[["web-agent", ["How far it goes"]]], [], {}]
    src = BOARD.read_text()
    handler = src[src.index("onAgentIdChanged: {"):]
    assert handler.index("queue.map(") < handler.index("drop()") < handler.index("lost(before, waiting,")


# --- what the files may do --------------------------------------------------------------------------

@needs_node
def test_a_watch_pages_closing_notes_stand_below_the_chosen_watch():
    src = (PARTS / "SettingsSections.qml").read_text()
    body = src.split("readonly property var afterItems: {", 1)[1].split("\n  }\n", 1)[0]
    page = json.loads((ROOT / "docs/app-agents/examples/watcher/settings.json").read_text())["sections"]
    got = run_js(f"""
var drawn = {json.dumps(page)};
function after() {{{body}}}
var first = after().map(function(b) {{ return b.title }});
drawn = drawn.filter(function(b) {{ return b["for"] === undefined }});
console.log(JSON.stringify([first, after().length]));
""")
    assert got == [["Privacy"], 0]


def test_enforced_is_said_in_one_place_and_only_when_the_report_says_so():
    said = {p.name: re.findall(r'"(?:enforced|not held)"', scan(p).nocomment) for p in PARTS.glob("*.qml")}
    assert {k for k, v in said.items() if v} == {"PartSlot.qml", "PathListPart.qml"}
    slot = (PARTS / "PartSlot.qml").read_text()
    assert 'readonly property bool held: !resting && row.rule !== null && row.rule.held === "enforced"' in slot
    assert 'row.rule === null ? "" : held ? "enforced"' in slot
    assert slot.count('"enforced"') == 4        # those two, the stopped one and the not-held one
    assert 'agent.held.shared === "enforced" ? "every agent" : "every agent, only told"' in (PARTS / "PathListPart.qml").read_text()


def test_the_parts_start_nothing_write_nothing_and_open_nothing():
    for p in sorted(PARTS.glob("*.qml")):
        sc = scan(p)
        for word in ("Process", "execDetached", "openUrlExternally", "XMLHttpRequest", "FileView", "createQmlObject", "eval(",
                     "setSource", "WebSocket", "mapToGlobal", "Screen.", "layer.enabled"):
            assert word not in sc.clean, (p.name, word)
        # The only thing loaded by address is a picture, named by the report.
        assert ("source:" in sc.clean) == (p.name == "PicturePart.qml"), p.name
        assert not re.search(r"#[0-9a-fA-F]{6}", sc.nocomment), p.name


def test_the_controls_are_told_whose_they_are_when_they_are_built():
    """Two watches with the same settings must not share one set of controls:
    a Repeater keeps its rows when the new list equals the old one."""
    boxes = (PARTS / "SectionBoxes.qml").read_text()
    assert "item: box.modelData.item" in boxes and "forAgent: box.modelData.agent" in boxes
    assert "Object.assign({ agent: agentId, item: id }, b)" in BOARD.read_text()
