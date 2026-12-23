"""Click to talk (ET), the popup's half: the Talk on an agent's chip.

Run as Panel.qml has it (tests/popup_js.py lifts the functions and bindings
out of the file as they stand): its one guard, talkTo(), opens nothing while
the service is off, the screen is locked, the microphone is lent or muted,
and says why under the chips; the note goes when its cause does; it never
unmutes; it hands `agentvoice talk-to` only an id, and the line on stdin is
fixed. The chip's structure (Talk in the Stop's place and at its size, in
the cursor after the chip, three ways in counted) is read from the source.
The daemon's half is tests/test_click_to_talk.py.
"""
from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

import pytest

import popup_js as js

ROOT = Path(__file__).resolve().parent.parent
PANEL = ROOT / "Panel.qml"
needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="no node")

TALK_FUNCS = ["refuseTalk", "talkWords", "talkTo", "talkReplied", "talkCauseChanged",
              "pressChipStop", "toggleMic", "readTalkDrop"]
TALK_BINDINGS = ["micOff", "talkBlock", "talkNote"]


def _run(script: str):
    """popup_js.run with the Talk's functions and bindings added, the
    `talker` Process stubbed to record each start, and every way the popup
    could unmute (`micToggle`, `switcher`) recording that it was used."""
    extra = ["""
Object.assign(voice, { vState: "listening", micMuted: false, talkRefused: "",
                       talkRefusedText: "", talkDropAt: 0,
                       open: function() { voice.opened = true } });
var unmuted = [];
var micToggle = { set running(v) { unmuted.push("mic") } };
var switcher = { command: [], set running(v) { unmuted.push("switch") } };
var stopper = { command: [], set running(v) {} };
var _talking = false;
var talker = { forKey: "", command: [], started: [] };
Object.defineProperty(talker, "running", {
  get: function() { return _talking; },
  set: function(v) { if (v && !_talking) talker.started.push(talker.command.slice()); _talking = v; }
});"""]
    for f in TALK_FUNCS:
        body = js.function(f)
        extra.append(f"voice.{f} = ({body[body.index('function'):]});")
        extra.append(f"function {f}() {{ return voice.{f}.apply(voice, arguments); }}")
    for b in TALK_BINDINGS:
        extra.append(f"Object.defineProperty(voice, {json.dumps(b)}, "
                     f"{{ get: function() {{ with (voice) {{ return {js.binding(b)}; }} }} }});")
    extra.append("""
// QML runs onTalkBlockChanged when talkBlock changes; so does this.
var _block = voice.talkBlock;
function set(k, v) {
  voice[k] = v; settle();
  if (voice.talkBlock !== _block) { _block = voice.talkBlock; with (voice) { %s } }
}
function crew(ids) {
  set("crew", ids.map(function(i) { return { id: i, name: i, label: i.charAt(0).toUpperCase() + i.slice(1) } }));
}
function talks() { return talker.started; }
function finish(out) { _talking = false; voice.talkReplied(talker.forKey, out); }
""" % js.handler("onTalkBlockChanged"))
    return js.run("\n".join(extra) + "\n" + script)


# --- the guard, run --------------------------------------------------------------

@needs_node
def test_talk_starts_agentvoice_talk_to_with_the_id_alone():
    got = _run("""
crew(["hazel", "sora"]);
voice.talkTo("hazel"); finish('{"ok": true, "code": "", "text": "Listening."}');
voice.talkTo(""); finish('{"ok": true, "code": "", "text": "Listening."}');
result = { started: talks(), note: voice.talkNote, picked: voice.typeTarget, unmuted: unmuted };
""")
    assert got["started"] == [["agentvoice", "talk-to", "hazel"], ["agentvoice", "talk-to", "main"]]
    assert got["note"] == "" and got["unmuted"] == []
    assert got["picked"] == ""          # the last Talk picked the main agent


@needs_node
@pytest.mark.parametrize("cause,setup,words", [
    ("off", 'set("serviceActive", false)', "Agent Voice is off"),
    ("locked", 'set("vState", "locked")', "screen is locked"),
    ("muted", 'set("micMuted", true)', "microphone is muted"),
    ("muted", 'set("vState", "off")', "microphone is muted"),
    ("lent", 'set("vState", "yielded")', "Another app is using the microphone"),
])
def test_off_locked_muted_or_lent_starts_nothing_and_says_why(cause, setup, words):
    """The acceptance case. Mutations: drop the `!voice.serviceActive`,
    `"locked"` or `micOff` arm of talkBlock, or the `if (block !== "")`
    refusal in talkTo, and the matching cases go red."""
    got = _run(f"""
crew(["hazel"]);
{setup};
voice.talkTo("hazel");
result = {{ started: talks(), why: voice.talkRefused, note: voice.talkNote, unmuted: unmuted,
            muted: voice.micMuted }};
""")
    assert got["started"] == [], "a refused Talk spawns nothing"
    assert got["why"] == cause
    assert words in got["note"]
    assert got["unmuted"] == [], "never unmutes, never switches the service on"


@needs_node
@pytest.mark.parametrize("setup,undo", [
    ('set("serviceActive", false)', 'set("serviceActive", true)'),
    ('set("vState", "locked")', 'set("vState", "listening")'),
    ('set("micMuted", true)', 'set("micMuted", false)'),
    ('set("vState", "yielded")', 'set("vState", "listening")'),
])
def test_the_note_goes_when_its_cause_does(setup, undo):
    got = _run(f"""
crew(["hazel"]);
{setup}; voice.talkTo("hazel");
var said = voice.talkNote;
{undo};
result = {{ said: said, after: voice.talkNote, started: talks() }};
""")
    assert got["said"] != "" and got["after"] == "" and got["started"] == []


@needs_node
def test_a_note_goes_when_its_cause_changes_to_another_block():
    """Muted, then the screen locks: the mute note was the reason given and
    the mute is still on, but the block is now the lock: the stale note goes
    rather than misleading; pressing Talk again says the lock."""
    got = _run("""
crew(["hazel"]);
set("micMuted", true); voice.talkTo("hazel");
set("vState", "locked");
var after = voice.talkNote;
voice.talkTo("hazel");
result = { after: after, again: voice.talkRefused };
""")
    assert got == {"after": "", "again": "locked"}


@needs_node
@pytest.mark.parametrize("code,words", [
    ("muted", "microphone is muted"),
    ("locked", "screen is locked"),
    ("not-panel", "only from the Agent Voice popup"),
    ("gone", "not running here"),
])
def test_a_refusal_from_the_daemon_is_said(code, words):
    text = {"not-panel": "Talk is taken only from the Agent Voice popup (x)",
            "gone": "That agent is not running here now."}.get(code, "refused")
    # A mute or lock the daemon refused for has reached the popup's state by
    # the time its answer is read (one that never does: round1_4).
    cause = {"muted": 'set("micMuted", true);', "locked": 'set("vState", "locked");'}.get(code, "")
    got = _run(f"""
crew(["hazel"]);
voice.talkTo("hazel");
{cause}
finish({json.dumps(json.dumps({"ok": False, "code": code, "text": text}))});
result = {{ note: voice.talkNote, why: voice.talkRefused }};
""")
    assert words in got["note"], got


@needs_node
def test_a_reply_that_is_not_json_or_carries_markup_is_said_plainly():
    got = _run(r"""
crew(["hazel"]);
voice.talkTo("hazel"); finish("garbage");
var a = voice.talkNote;
voice.talkTo("hazel"); finish('{"ok": false, "code": "x", "text": "<b>bold</b>\u001b[31m' + "y".repeat(400) + '"}');
result = { a: a, b: voice.talkNote };
""")
    assert "no answer came back" in got["a"].lower()
    assert "\x1b" not in got["b"] and len(got["b"]) < 240
    src = PANEL.read_text()
    note = src[src.index('objectName: "popupTalkNote"'):]
    assert "textFormat: Text.PlainText" in note[:note.index("\n        }")]


@needs_node
def test_only_a_pickable_agent_and_only_while_it_has_nothing_to_stop():
    got = _run("""
crew(["hazel"]);
voice.talkTo("nobody"); voice.talkTo("../x"); voice.talkTo(null); voice.talkTo(undefined);
voice.talkTo(0); voice.talkTo(["hazel"]);
set("agentStops", { hazel: "turn" });
voice.talkTo("hazel");
result = { started: talks() };
""")
    assert got["started"] == []


@needs_node
def test_one_at_a_time():
    got = _run("""
crew(["hazel", "sora"]);
voice.talkTo("hazel"); voice.talkTo("sora");
result = { started: talks() };
""")
    assert got["started"] == [["agentvoice", "talk-to", "hazel"]]


@needs_node
def test_the_cursor_reaches_talk_and_enter_presses_it():
    """The keyboard route: Talk is in the cursor right after its chip
    wherever Stop would be, and Enter on it (activate) is a Talk."""
    got = _run("""
crew(["hazel", "sora"]);
set("agentStops", { sora: "turn" });
voice.activate("agent-talk:hazel");
result = { started: talks() };
""")
    assert got["started"] == [["agentvoice", "talk-to", "hazel"]]
    src = PANEL.read_text()
    assert src.count('else out.push("agent-talk:" + key)') == 1
    assert src.count('else out.push("agent-talk:" + akey)') == 1


# --- the structure, read ------------------------------------------------------------

def _chip() -> str:
    src = PANEL.read_text()
    at = src.index("id: talkBox")
    return src[src.rindex("Rectangle {", 0, at):]


def test_talk_takes_the_stops_place_and_size_so_the_chip_never_changes_shape():
    src = PANEL.read_text()
    stop = src[src.index("id: stopBox"):src.index("id: talkBox")]
    talk = _chip()[:_chip().index("Accessible.onPressAction")]
    assert "visible: chip.stopKind === \"\"" in talk
    assert "height: stopBox.height" in talk and "width: stopBox.width" in talk
    for line in ("anchors.right: parent.right", "anchors.rightMargin: Style.space(3)",
                 "anchors.verticalCenter: parent.verticalCenter"):
        assert line in stop and line in talk, line
    assert 'visible: chip.stopKind !== ""' in src


def test_every_way_in_to_talk_reaches_the_one_guard():
    """Its click, its screen reader action, Enter on it in the cursor: three
    calls of talkTo(), and talkTo is the only place `talk-to` is started."""
    src = PANEL.read_text()
    assert src.count("voice.talkTo(") == 3
    assert len(re.findall(r'"agentvoice", "talk-to"', src)) == 1
    guard = js.function("talkTo")
    assert '["agentvoice", "talk-to", id]' in guard
    assert guard.index("voice.talkBlock") < guard.index("talker.running = true")
    assert "micToggle" not in guard and "switcher" not in guard and "toggleMic" not in guard


def test_the_line_on_stdin_is_fixed_and_the_pipe_is_held():
    src = PANEL.read_text()
    proc = src[src.index("id: talker"):]
    proc = proc[:proc.index("\n  }\n")]
    assert "stdinEnabled: true" in proc
    assert 'write("talk\\n")' in proc


def test_every_manifest_string_on_the_chip_is_plain_text():
    talk = _chip()
    talk = talk[:talk.index("Accessible.onPressAction")]
    # Every Text in it is plain; the tooltip is the shell's PanelToolTip,
    # which draws plain text itself (Ui/PanelToolTip.qml).
    assert talk.count("Text {") >= 1
    assert talk.count("Text {") == talk.count("textFormat: Text.PlainText")
    assert "PanelToolTip {" in talk


@needs_node
def test_the_alsoloads_sentence_is_carried_plain_and_cut():
    got = js.run("""
var a = voice.appAgentsFrom([{ id: "file-agent", label: "File agent", name: "file agent",
  listen: true, problem: "", program: "claude",
  alsoLoads: "Approval does not cover these files, which Claude Code also reads: <b>x</b>\\n" + "y".repeat(3000) }], []);
var b = voice.appAgentsFrom([{ id: "web-agent", label: "Web", name: "web agent", listen: true, problem: "" }], []);
result = { a: a[0].alsoLoads, b: b[0].alsoLoads };
""")
    assert got["a"].startswith("Approval does not cover") and len(got["a"]) <= 2000
    assert "\n" not in got["a"]
    assert got["b"] == ""
    src = PANEL.read_text()
    assert ('+ (chip.appInfo.alsoLoads ? "\\n" + voice.alsoLoadsLines(chip.appInfo.alsoLoads) : "")'
            in src)


@needs_node
def test_the_alsoloads_tooltip_is_one_path_a_line_and_bounded():
    """The chip's tooltip never wraps (the shell's Button draws it on one
    line), so the sentence is broken at its paths, each cut, at most 16."""
    body = js.function("alsoLoadsLines")
    got = js.run(f"""
var f = ({body[body.index('function'):]});
result = {{
  two: f("Approval does not cover these files, which Claude Code also reads: /a/CLAUDE.md; /a/settings.json."),
  many: f("Head: " + Array.from({{length: 30}}, function(_, i) {{ return "/p" + i }}).join("; ") + "."),
  long: f("Head: /" + "x".repeat(300) + "."),
}};
""")
    assert got["two"].split("\n") == [
        "Approval does not cover these files, which Claude Code also reads:",
        "  /a/CLAUDE.md", "  /a/settings.json"]
    many = got["many"].split("\n")
    assert len(many) == 18 and many[-1] == "  and 14 more"
    assert max(len(ln) for ln in got["long"].split("\n")) <= 102


# --- fix round 1 -----------------------------------------------------------------------

@needs_node
def test_round1_4_a_late_refusal_whose_cause_has_gone_shows_nothing():
    """Codex's case: muted and unmuted while the request was out; the
    daemon's "muted" answer arrives after the cause cleared."""
    got = _run("""
crew(["hazel"]);
voice.talkTo("hazel");
set("micMuted", true); set("micMuted", false);
finish('{"ok":false,"code":"muted"}');
var a = voice.talkNote;
voice.talkTo("hazel"); set("micMuted", true);
finish('{"ok":false,"code":"muted"}');
result = { gone: a, holds: voice.talkRefused };
""")
    assert got == {"gone": "", "holds": "muted"}


@needs_node
def test_round1_3_a_talk_the_daemon_dropped_is_said_and_goes_with_its_cause():
    """The daemon took the Talk ("Listening."), then a mute dropped it
    before the next frame: the state's talk_dropped says so under the chips,
    and unmuting clears it. A drop for a cause the popup cannot see (the
    wait ran out) shows the daemon's words until the field goes."""
    drop = {"id": "hazel", "code": "muted", "at": 101.5,
            "text": "The microphone is muted. Unmute it to talk."}
    late = {"id": "hazel", "code": "timeout", "at": 202.0,
            "text": "Talk to Hazel timed out — click it again"}
    got = _run(f"""
crew(["hazel"]);
voice.talkTo("hazel"); finish('{{"ok": true, "code": "", "text": "Listening."}}');
set("micMuted", true); voice.readTalkDrop({{ talk_dropped: {json.dumps(drop)} }});
var muted = voice.talkNote;
set("micMuted", false); voice.readTalkDrop({{}});
var cleared = voice.talkNote;
voice.readTalkDrop({{ talk_dropped: {json.dumps(late)} }});
var timeout = voice.talkNote;
voice.readTalkDrop({{ talk_dropped: {json.dumps(late)} }});
var same = voice.talkNote;
voice.readTalkDrop({{}});
result = {{ muted: muted, cleared: cleared, timeout: timeout, same: same, after: voice.talkNote }};
""")
    assert "microphone is muted" in got["muted"] and "Hazel" in got["muted"]
    assert got["cleared"] == ""
    assert "timed out" in got["timeout"] and got["same"] == got["timeout"]
    assert got["after"] == ""
    src = PANEL.read_text()
    reader = src[src.index("voice.micMuted = d.muted === true"):]
    assert reader[:400].count("voice.readTalkDrop(d)") == 1, "read after the mute flag"


@needs_node
def test_round1_3_a_drop_of_markup_or_controls_is_said_plainly():
    got = _run(r"""
crew(["hazel"]);
voice.readTalkDrop({ talk_dropped: { id: "hazel", code: "x", at: 1,
                                     text: "<b>x</b>[31m" + "y".repeat(400) } });
result = { note: voice.talkNote };
""")
    assert "\x1b" not in got["note"] and len(got["note"]) <= 240


def _shell_ui() -> Path:
    import os
    return Path(os.environ.get("OMARCHY_PATH") or "/usr/share/omarchy") / "shell" / "Ui"


def _tooltip_text_block(qml: str, anchor: str) -> str:
    at = qml.index(anchor)
    item = qml[qml.index("contentItem: Text {", at):]
    return item[:item.index("\n  }")]


@pytest.mark.skipif(not (_shell_ui() / "PanelToolTip.qml").exists(), reason="no Omarchy shell")
def test_round1_7_the_tooltip_text_that_draws_names_and_also_loads_is_plain():
    """Codex: the earlier check read the Talk glyph's Text. What draws a
    manifest's words is the tooltip's Text: the Talk's tooltip (the agent's
    name) is the shell's PanelToolTip, and the chip's tooltip (name,
    problem, alsoLoads) is the shell Button's own ToolTip. Both Texts must
    stay PlainText, and Panel.qml must not swap either contentItem out: a
    label "<b>Hazel</b>" is drawn as typed. Mutation: textFormat: Text.AutoText
    in a copy of the shell (OMARCHY_PATH)."""
    ui = _shell_ui()
    tip = _tooltip_text_block((ui / "PanelToolTip.qml").read_text(), "ToolTip {")
    button = _tooltip_text_block((ui / "Button.qml").read_text(), "  ToolTip {")
    for block in (tip, button):
        assert "textFormat: Text.PlainText" in block
        assert "text: root.text" in block or "text: root.tooltipText" in block
    src = PANEL.read_text()
    talk = src[src.index("id: talkBox"):]
    talk = talk[:talk.index("Accessible.role")]
    assert "PanelToolTip {" in talk and "chip.agentName" in talk
    assert "contentItem" not in talk
    chip = src[src.index("component AgentChip: Item {"):src.index("id: stopBox")]
    assert "tooltipText: chip.agentKey" in chip and "contentItem" not in chip
    # The label reaches the tooltip as typed: appAgentsFrom leaves markup be.
    got = js.run("""
result = voice.appAgentsFrom([{ id: "hazel-app", label: "<b>Hazel</b>", name: "hazel",
                                listen: true, problem: "", alsoLoads: "<i>x</i>" }], [])[0];
""")
    assert got["label"] == "<b>Hazel</b>" and got["alsoLoads"] == "<i>x</i>"
