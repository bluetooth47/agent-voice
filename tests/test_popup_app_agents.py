"""EP: application agents in the bar popup.

Whether an application agent is approved comes from its files, which only
the daemon reads, so the popup's chips for them come from the state the
daemon publishes (`app_agents`, E4a) and from nothing else. A typed line to
one is a turn for the person (G1 item 14), so nothing here may give anyone
a new way to send a typed line: a chip only picks who the Type field talks
to, and the line goes the one way every typed line goes.

`Panel.appAgentsFrom` is written with no `voice.` in it so that it can be
run here exactly as the popup runs it (in node, where node is; the `full`
job has it). The rest is read structurally (tests/qml_scan.py), because the
QML's behaviour is not run in tests (CLAUDE.md).
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from qml_scan import scan

ROOT = Path(__file__).resolve().parent.parent
PANEL = ROOT / "Panel.qml"
STATES = ROOT / "bench" / "preview" / "states"

NODE = shutil.which("node")
needs_node = pytest.mark.skipif(NODE is None, reason="node is not installed, so Panel.qml's "
                                                     "appAgentsFrom cannot be run")


def function_source(name: str) -> str:
    """`function NAME(...) { ... }` from Panel.qml, whole, as the popup has it."""
    s = scan(PANEL)
    at = s.clean.index(f"function {name}(")
    brace = s.clean.index("{", at)
    return s.src[at:s.closes[brace] + 1]


def chips_from(published, voice_keys, before=()) -> list[dict]:
    """What the popup draws chips for once it has read a state file's payload,
    having held `before` last time: its own reader (readAppState) and its
    `appAgents` binding, run as Panel.qml has them (tests/popup_js.py), with
    a voice agent for each non-empty key in `voice_keys`."""
    import popup_js
    crew = [{"id": k, "name": k, "label": k.capitalize()} for k in voice_keys if k]
    return popup_js.run(f"""
setProp("crew", {json.dumps(crew)});
setProp("appPublished", {json.dumps(list(before))});
read({json.dumps(published)});
result = voice.appAgents;
""")


def run_from(list_, voice_keys) -> list[dict]:
    """Panel.appAgentsFrom itself, handed `list_` with no state reader before
    it: its own guard, not the reader's."""
    calls = f"console.log(JSON.stringify(appAgentsFrom({json.dumps(list_)}, {json.dumps(voice_keys)})));\n"
    out = subprocess.run([NODE], input=function_source("appAgentsFrom") + "\n" + calls,
                         capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def entry(id_, label=None, **kw):
    return {"id": id_, "label": label if label is not None else id_.replace("-", " ").capitalize(),
            "name": id_.replace("-", " "), "listen": True, "problem": "", **kw}


VOICE = ["", "sora", "hazel"]


# --- only what the daemon published ------------------------------------------------

@needs_node
def test_an_application_agent_missing_from_the_published_state_has_no_chip():
    """The acceptance test. file-agent and web-agent are published; memo-agent
    (approved once, edited since, so the daemon left it out) is not, and gets
    no chip however it is spelled elsewhere."""
    state = json.loads((STATES / "popup.json").read_text())
    state["app_agents"] = [entry("file-agent"), entry("web-agent")]
    state["app_typing"] = ""
    ids = [a["id"] for a in chips_from(state, VOICE)]
    assert ids == ["file-agent", "web-agent"]
    assert "memo-agent" not in ids
    # Published, then its approval lapses: the next payload leaves it out and
    # its chip goes with that one payload.
    held = [entry("file-agent"), entry("memo-agent")]
    state["app_agents"] = [entry("file-agent")]
    assert [a["id"] for a in chips_from(state, VOICE, before=held)] == ["file-agent"]
    # And a payload with no list at all (a daemon started again) holds none
    # over from the last one.
    del state["app_agents"], state["app_typing"]
    assert chips_from(state, VOICE, before=held) == []


@needs_node
def test_no_published_list_means_no_application_agent():
    """Absent (E4a leaves the field out until there has been one), not a list,
    or a list of junk: none, never a guess."""
    state = json.loads((STATES / "popup.json").read_text())
    assert "app_agents" not in state
    assert chips_from(state, VOICE) == []
    for junk in ({"file-agent": entry("file-agent")}, "file-agent", 3, None,
                 [None, 3, "file-agent", ["file-agent"], {"label": "No id"}]):
        assert chips_from({**state, "app_agents": junk}, VOICE) == [], junk
        # And the function alone, behind no reader: nothing is repaired.
        assert run_from(junk, VOICE) == [], junk
    assert run_from([entry("file-agent")], "not a list") == []


@needs_node
def test_an_entry_that_is_not_plainly_one_application_agent_is_dropped_whole():
    """Fail closed: an id not shaped like one (a flag, a path, upper case,
    too long), a reserved word, a voice agent's id, an id published twice
    (both copies), or no label. Nothing is repaired into a chip."""
    bad = [entry("--line"), entry("../x"), entry("File-Agent"), entry("a" * 49), entry("-x"),
           entry("main"), entry("guide"), entry("person"), entry(""),
           entry("sora", "Not Sora"),
           entry("twice", "Twice A"), entry("twice", "Twice B"),
           entry("no-label", "   "), entry("no-label-2", 7)]
    got = chips_from({"app_agents": bad + [entry("file-agent")]}, VOICE)
    assert [a["id"] for a in got] == ["file-agent"]
    # The preview's own state draws exactly its three good agents.
    state = json.loads((STATES / "apps3.json").read_text())
    assert [a["id"] for a in chips_from(state, VOICE)] == ["file-agent", "web-agent", "visualizer"]


@needs_node
def test_manifest_text_reaches_a_chip_only_as_short_plain_text():
    """Label, wake phrase and problem are the manifest's and the daemon's
    words, untrusted: control and direction characters go, runs of space
    fold, and each is cut (label 40, phrase 60, problem 200). Markup stays
    as the characters it is: every Text drawing them is PlainText."""
    long = "x" * 300
    got = chips_from({"app_agents": [
        entry("file-agent", "File\u202eagent\n\u0007<b>x</b>" + long, name="file\u2028agent" + long,
              problem="cannot\trun" + long)]}, VOICE)
    (a,) = got
    assert a["label"].startswith("File agent <b>x</b>") and len(a["label"]) <= 40
    assert a["name"].startswith("file agent") and len(a["name"]) <= 60
    assert a["problem"].startswith("cannot run") and len(a["problem"]) <= 200
    for v in (a["label"], a["name"], a["problem"]):
        assert not re.search(r"[\x00-\x1f\x7f-\x9f\u2028\u2029\u202a-\u202e\u2066-\u2069]", v)


@needs_node
def test_listening_is_on_only_when_published_true():
    """Anything but `true` is "not listened for", so the tooltip never names a
    wake phrase the engine is not listening for."""
    got = chips_from({"app_agents": [entry("a-1", listen=True), entry("a-2", listen="yes"),
                                     entry("a-3", listen=1), entry("a-4", listen=False),
                                     {k: v for k, v in entry("a-5").items() if k != "listen"}]}, VOICE)
    assert [a["listen"] for a in got] == [True, False, False, False, False]


@needs_node
def test_at_most_the_ceiling_of_application_agents_is_drawn():
    """G1 item 19: 64. A longer list is a corrupted one; the rest are not drawn."""
    got = chips_from({"app_agents": [entry(f"agent-{i}") for i in range(80)]}, VOICE)
    assert len(got) == 64 and got[-1]["id"] == "agent-63"


def test_the_chips_come_from_the_published_list_and_nothing_else():
    """Structure, on every runner: `appPublished` is written only from the
    state file's `app_agents` (or emptied), the chips' model is `appShown`,
    which is cut from `appKeys`, which comes from `appAgentsFrom` over it,
    and only while the service runs (a stale state file vouches for no one)."""
    s = scan(PANEL)
    writes = s.calls(re.compile(r"voice\.appPublished\s*=(?!=)"))
    where = sorted(s.handler_of(p) for p in writes)
    assert where == ["function appRunEnded", "function onLoadFailed", "function readAppState", "onLoaded"]
    reader = function_source("readAppState")
    assert "voice.appPublished = Array.isArray(d.app_agents)" in reader
    for p in writes:
        if s.handler_of(p) != "function readAppState":
            assert s.src[p:s.src.index("\n", p)].startswith("voice.appPublished = []"), s.lineno(p)
    assert "voice.readAppState(d)" in s.src[s.src.index("onLoaded: {"):]
    assert re.search(r"readonly property var appAgents: voice\.serviceActive\s*\n\s*"
                     r"\? voice\.appAgentsFrom\(voice\.appPublished, voice\.agentKeys\) : \[\]", s.src)
    assert "readonly property var appKeys: voice.appAgents.map(function(a) { return a.id })" in s.src
    grid = s.src[s.src.index('objectName: "popupAppAgents"'):]
    grid = grid[:grid.index('objectName: "popupAppAgentsMore"')]
    assert re.findall(r"model: (.*)", grid) == ["voice.appShown"]
    shown = s.src[s.src.index("readonly property var appShown: {"):]
    shown = shown[:shown.index("\n  }")]
    assert "var keys = voice.appKeys" in shown
    # And appAgentsFrom reads nothing of the popup's: it is run above as is.
    assert "voice." not in function_source("appAgentsFrom")


# --- no new way to send a typed line --------------------------------------------------

def test_a_chip_only_picks_and_picks_only_who_is_pickable_now():
    """Every write of `typeTarget` is in pickAgent (which takes only a key in
    pickableKeys: the main agent, a voice agent, a published application
    agent) or the fall back to the main agent when the target leaves that
    list. The chip's click, its screen-reader action and Enter in the
    cursor all go through pickAgent."""
    s = scan(PANEL)
    writes = s.calls(re.compile(r"\btypeTarget\s*=(?!=)"))
    where = sorted(s.handler_of(p) or s.line_of(p).strip() for p in writes)
    assert where == ["function pickAgent", "onPickableKeysChanged"]
    body = function_source("pickAgent")
    assert "if (voice.pickableKeys.indexOf(k) < 0) return" in body
    assert body.index("indexOf(k) < 0) return") < body.index("voice.typeTarget = k")
    assert "readonly property var pickableKeys: voice.agentKeys.concat(voice.appKeys)" in s.src
    assert 'onPickableKeysChanged: if (pickableKeys.indexOf(typeTarget) < 0) typeTarget = ""' in s.src
    chip = s.src[s.src.index("component AgentChip: Item {"):s.src.index("id: stopBox")]
    assert "onClicked: voice.pickAgent(chip.agentKey)" in chip
    assert "Accessible.onPressAction: clicked()" in chip
    assert 'else if (name.indexOf("agent:") === 0) voice.pickAgent(name.slice(6))' in s.src


def test_the_popup_sends_a_typed_line_one_way_only():
    """One Process runs `agentvoice type`, with the id and `--line` in argv
    and the words on stdin. One function fills its queue (sendTyped), from
    one place (the Type field's Enter), and it refuses a target that is not
    pickable now or an application agent while typing to one is refused;
    the queue is judged again as each line leaves. No chip, no "more" and
    no timer sends anything."""
    s = scan(PANEL)
    # Comments blanked, strings kept: the one argv that runs `agentvoice type`.
    assert len(re.findall(r'"agentvoice",\s*"type"', s.nocomment)) == 1
    assert 'typer.command = ["agentvoice", "type", next.to, "--line"]' in s.src
    assert "onStarted: { launched = true; write(typer.pending + \"\\n\"); typer.pending = \"\" }" in s.src
    queue = s.calls(re.compile(r"voice\.typedQueue\s*=(?!=)"))
    assert sorted(s.handler_of(p) for p in queue) == ["function sendNextTyped", "function sendTyped"]
    callers = [s.handler_of(p) for p in s.calls("voice.sendTyped(")]
    assert callers == ["onAccepted"]
    send = function_source("sendTyped")
    assert ("if (voice.pickableKeys.indexOf(voice.typeTarget) < 0 || voice.typingRefused) return false"
            in send)
    assert send.index("return false") < send.index("voice.typedQueue =")
    leave = function_source("sendNextTyped")
    assert ('if (kind === "" || kind !== next.kind || (kind === "app" && voice.appTypingOff(to))) {'
            in leave)
    assert leave.index("kind !== next.kind") < leave.index("typer.running = true")
    assert "readonly property bool typingRefused: voice.appTypingOff(voice.typeTarget)" in s.src
    assert ('return voice.isApp(key) && voice.appTyping !== "" '
            '&& voice.appTypingOk.indexOf(String(key)) < 0') in s.src
    # The words stay in the field when nothing was sent.
    assert "if (!voice.sendTyped(t)) return" in s.src
    more = s.src[s.src.index('objectName: "popupAppAgentsMore"'):]
    more = more[:more.index("\n          }")]
    assert "onClicked: voice.toggleAppsFold()" in more
    assert "type" not in function_source("toggleAppsFold").replace("typeTarget", "")


def test_a_published_list_with_no_reason_beside_it_refuses_typing():
    """`app_typing` is published with the list. Missing or not a string beside
    a list, typing to an application agent is refused, not allowed."""
    s = scan(PANEL)
    assert re.search(r'voice\.appTyping = !Array\.isArray\(d\.app_agents\) \? ""\s*\n\s*'
                     r': typeof d\.app_typing === "string" \? d\.app_typing\s*\n\s*'
                     r': "typing to an application agent is off: whether it is safe was not published"',
                     s.src)
    # Refused, the field is not offered and the cursor skips it; the reason
    # is drawn as plain text where it would be.
    field = s.src[s.src.index('objectName: "popupType"'):]
    assert "visible: voice.serviceActive && !voice.typingRefused" in field[:400]
    assert 'if (voice.serviceActive && !voice.typingRefused) out.push("type")' in s.src
    refused = s.src[s.src.index('objectName: "popupTypeRefused"'):]
    refused = refused[:refused.index("\n          }")]
    assert "textFormat: Text.PlainText" in refused and "voice.appTyping" in refused


# --- the chip says what it is ------------------------------------------------------------

def test_a_chip_not_listened_for_says_so_instead_of_a_wake_phrase():
    """G1 item 24: listening off, the tooltip says it is not listened for and
    names no phrase; on, it names the published phrase."""
    chip = PANEL.read_text()
    chip = chip[chip.index("component AgentChip: Item {"):chip.index("id: stopBox")]
    app = chip[chip.index(": chip.app"):chip.index(": chip.agentName + \" · \" + chip.status + \" · Wake phrase: \" + String(chip.entry.name")]
    assert "+ voice.listenNote(chip.appInfo)" in app and "Wake phrase: " not in app
    note = function_source("listenNote")
    assert 'info.listen === true' in note and '"Wake phrase: " + info.name' in note
    assert "readonly property var appInfo: app ? voice.appEntry(agentKey) : ({})" in chip
    assert "readonly property string agentName: voice.labelFor(agentKey)" in chip


def test_every_text_the_application_agents_bring_is_plain_text():
    """Everywhere a manifest's label or the daemon's words are drawn: the
    group's title, the refusal, the chip's name, the background-stop
    question (ui/DangerButton draws `question`) and the tooltips (Omarchy's
    Button and PanelToolTip). Each named place must be found: one renamed or
    gone fails here instead of passing by being absent. Omarchy's own files
    are read wherever Omarchy is installed; a runner with no Omarchy at all
    has none of them to read."""
    s = PANEL.read_text()
    for name in ("popupAppAgentsTitle", "popupTypeRefused"):
        assert f'objectName: "{name}"' in s, name
        block = s[s.index(f'objectName: "{name}"'):]
        block = block[:block.index("\n          }")]
        assert "textFormat: Text.PlainText" in block, name
    assert "id: chipName" in s
    chip = s[s.index("id: chipName"):]
    assert "textFormat: Text.PlainText" in chip[:chip.index("\n    }")]
    # The background stop's question names the agent (labelFor: a manifest's
    # label for an application agent) and DangerButton draws it as plain text.
    assert 'objectName: "popupBackgroundConfirm"' in s
    confirm = s[s.index('objectName: "popupBackgroundConfirm"'):]
    confirm = confirm[:confirm.index("onConfirmed:")]
    assert "readonly property string agentName: voice.labelFor(agentKey)" in confirm
    assert 'question: "Stop " + agentName' in confirm
    danger = (ROOT / "ui" / "DangerButton.qml").read_text()
    question = danger[danger.index("id: question"):]
    question = question[:question.index("\n    }")]
    assert "text: danger.question" in question and "textFormat: Text.PlainText" in question
    shell = Path("/usr/share/omarchy/shell/Ui")
    if shell.is_dir():
        for ui in ("Button.qml", "PanelToolTip.qml"):
            assert (shell / ui).is_file(), f"Omarchy is installed but has no Ui/{ui}"
            assert "textFormat: Text.PlainText" in (shell / ui).read_text(), ui


def test_the_fold_is_reached_by_the_cursor_and_keeps_the_picked_one_in_sight():
    """The group folds to one line: the fold chip is last, in the cursor
    after the chips shown, and Enter on it runs what its click runs. Folded,
    the picked application agent and any with a Stop stay in sight beside it."""
    s = PANEL.read_text()
    targets = s[s.index("readonly property var targets:"):]
    targets = targets[:targets.index("return out")]
    assert targets.index("voice.appShown[a]") < targets.index('if (voice.appsFold) out.push("apps-more")') \
        < targets.index('out.push("type")')
    assert 'else if (name === "apps-more") voice.toggleAppsFold()' in s
    assert "readonly property bool appsFold: voice.appKeys.length > 0" in s
    shown = s[s.index("readonly property var appShown: {"):]
    shown = shown[:shown.index("\n  }")]
    assert 'k === voice.typeTarget || voice.chipStop(k) !== ""' in shown
    more = s[s.index('objectName: "popupAppAgentsMore"'):]
    more = more[:more.index("\n          }")]
    assert 'hasCursor: voice.cursorOn("apps-more")' in more
    assert "Accessible.onPressAction: voice.toggleAppsFold()" in more
    assert "Accessible.name:" in more


# --- fix round 1: behaviour, run as Panel.qml has it (tests/popup_js.py) ---------------

import popup_js as js  # noqa: E402

APP = {"id": "file-agent", "label": "File agent", "name": "file agent", "listen": True, "problem": ""}
WEB = {**APP, "id": "web-agent", "label": "Web agent", "name": "web agent"}


def live(apps, run=1000, typing="", state="listening"):
    """A payload from the daemon run that began at `run` (service.started_at)."""
    return json.dumps({"state": state, "app_agents": apps, "app_typing": typing,
                       "service": {"started_at": run}})


@needs_node
def test_off_then_on_with_no_new_state_draws_no_application_chip():
    """Item 1. The daemon's exit write still lists its application agents; a
    service that is started again says active before the new daemon writes,
    and the timer reads the old file again. No chip and no typing to one
    until the run that is up now has written."""
    exit_write = live([APP], run=1000, state="off")
    got = js.run(f"""
read({live([APP])}); pick("file-agent");
read({exit_write});                 // the daemon's last write, on its way out
probe(false);                       // is-active: no
var off = {{ keys: voice.appKeys.slice(), tt: voice.typeTarget }};
probe(true);                        // is-active: yes, the new daemon still loading
read({exit_write});                 // the 2 s timer reads the old file again
pick("file-agent"); type("delete the old backups");
var stale = {{ keys: voice.appKeys.slice(), tt: voice.typeTarget, sent: sentTo() }};
read({live([APP], run=1060)});      // the new run's first write
pick("file-agent");
result = {{ off: off, stale: stale, fresh: voice.appKeys, tt: voice.typeTarget }};
""")
    assert got["off"] == {"keys": [], "tt": ""}
    assert got["stale"]["keys"] == [] and got["stale"]["tt"] == ""
    assert "file-agent" not in got["stale"]["sent"]
    assert got["fresh"] == ["file-agent"] and got["tt"] == "file-agent"


@needs_node
def test_a_run_seen_to_end_is_not_believed_until_the_file_is_written_again():
    """The same off and on, read before anything is written: the old run's
    list stays refused. A write seen while the service is active (the run
    alive after all: is-active once failed for nothing) believes it again.
    A muted daemon publishes "off" too, and its list is taken."""
    got = js.run(f"""
read({live([APP], run=1000, state="off")});      // muted, running: taken
var muted = voice.appKeys.slice();
probe(false); probe(true);
read({live([APP], run=1000)});
var before = voice.appKeys.slice();
written(); read({live([APP], run=1000)});
result = {{ muted: muted, before: before, after: voice.appKeys }};
""")
    assert got == {"muted": ["file-agent"], "before": [], "after": ["file-agent"]}


@needs_node
def test_an_off_payload_without_a_run_stamp_is_not_believed():
    """The exit write is always "off": one with no run stamp cannot be told
    from it, so its list is refused; a live state with no stamp is taken."""
    got = js.run(f"""
read({json.dumps({"state": "off", "app_agents": [APP], "app_typing": ""})});
var off = voice.appKeys.slice();
read({json.dumps({"state": "listening", "app_agents": [APP], "app_typing": ""})});
result = {{ off: off, on: voice.appKeys }};
""")
    assert got == {"off": [], "on": ["file-agent"]}


@needs_node
def test_a_queued_line_does_not_change_recipient_kind():
    """Item 2. A line queued for application agent file-agent is not sent to
    a voice agent that has taken the id file-agent before the queue drains."""
    got = js.run(f"""
read({live([APP])}); pick("file-agent");
typer.running = true;                     // a line already going out
var queued = type("move the rubric");
read({live([])});
setProp("crew", [{{"id": "file-agent", "name": "file agent", "label": "Impostor"}}]);
typer.started = [];
exitTyper();
result = {{ queued: queued, sent: typer.started, note: voice.typedSendError }};
""")
    assert got["queued"] is True
    assert got["sent"] == [] and got["note"].startswith("Not sent")


@needs_node
def test_app_agent_turn_stop_shown_when_there_are_no_voice_agents():
    """Item 3. With the main agent and application agents only, the daemon is
    in crew mode and says "turn" for a busy one: its chip shows its Stop, the
    main agent's too, and the cursor reaches it."""
    got = js.run(f"""
read({live([APP])});
setProp("agentStops", {{"file-agent": "turn", "main": "turn"}});
result = {{ app: voice.chipStop("file-agent"), main: voice.chipStop("") }};
""")
    assert got == {"app": "turn", "main": "turn"}
    # And with one agent alone there is still no turn Stop on its chip.
    alone = js.run('setProp("agentStops", {"main": "turn"}); result = voice.chipStop("");')
    assert alone == ""


@needs_node
def test_a_label_of_only_invisible_marks_gets_no_chip():
    """Item 4. Direction marks, zero-width characters, the word joiner and the
    soft hyphen are stripped; a label left empty gets no chip."""
    marks = ["​", "‎‏", "⁠", "­", "؜", "‌‍", "﻿"]
    apps = [{**APP, "id": f"a-{i}", "label": m} for i, m in enumerate(marks)]
    apps.append({**APP, "id": "rlm", "label": "File‏agent"})
    got = run_from(apps, VOICE)
    assert [a["id"] for a in got] == ["rlm"]
    assert not re.search("[­؜​-‏⁠﻿]", got[0]["label"])


@needs_node
def test_an_id_named_like_an_object_property_gets_its_chip_and_a_huge_list_none():
    """Item 5. `constructor` (or `__proto__`'s neighbours) is an id like any
    other. A list far past the ceiling is unreadable, not scanned."""
    got = run_from([{**APP, "id": i} for i in ("constructor", "tostring", "hasownproperty")]
                   + [{**APP, "id": "valueof"}, {**APP, "id": "valueof"}], VOICE)
    assert [a["id"] for a in got] == ["constructor", "tostring", "hasownproperty"]
    assert len(run_from([entry(f"agent-{i}") for i in range(256)], VOICE)) == 64
    assert run_from([entry(f"agent-{i}") for i in range(257)], VOICE) == []


@needs_node
def test_the_queue_refuses_a_departed_or_refused_recipient_and_sends_the_next():
    """Item 6. Two lines queued behind a running one: the first's application
    agent leaves, the second is for the main agent. The first is dropped
    with a note (never sent anywhere) and the second goes, once."""
    got = js.run(f"""
read({live([APP, WEB])}); pick("file-agent");
typer.running = true;
type("one");
pick(""); type("two");
read({live([WEB])});
typer.started = [];
exitTyper();                        // "one" dropped, "two" sent
var first = typer.started.slice(); var note = voice.typedSendError;
exitTyper();
result = {{ first: first, after: typer.started, note: note }};
""")
    assert got["first"] == [{"argv": ["agentvoice", "type", "main", "--line"], "stdin": "two\n"}]
    assert got["after"] == got["first"] and got["note"].startswith("Not sent")
    # Refused since it was queued: the same.
    got = js.run(f"""
read({live([APP])}); pick("file-agent");
typer.running = true; type("one");
read({live([APP], typing="typing to an application agent is off while x runs on gemini")});
typer.started = []; exitTyper();
result = {{ sent: typer.started, refused: voice.typingRefused, again: type("two") }};
""")
    assert got == {"sent": [], "refused": True, "again": False}


@needs_node
def test_the_target_falls_back_to_the_main_agent_and_pick_takes_only_the_pickable():
    got = js.run(f"""
setProp("crew", [{{"id": "sora", "name": "sora", "label": "Sora"}}]);
read({live([APP])});
var tts = [];
["--line", "web-agent", "FILE-AGENT", "main", "person", " file-agent"].forEach(function(k) {{
  pick(k); voice.activate("agent:" + k); tts.push(voice.typeTarget); }});
pick("file-agent"); var app = voice.typeTarget + "|" + voice.typeTargetLabel;
pick("sora"); var sora = voice.typeTarget;
pick("file-agent"); read({live([])});
result = {{ tts: tts, app: app, sora: sora, fell: voice.typeTarget, label: voice.typeTargetLabel }};
""")
    assert set(got["tts"]) == {""}
    assert got["app"] == "file-agent|File agent" and got["sora"] == "sora"
    assert got["fell"] == "" and got["label"] == "Main"


@needs_node
def test_the_fold_keeps_the_picked_one_and_more_picks_no_one():
    """Folded to one line: none shown but the picked one and any with a Stop;
    the fold chip unfolds all of them and picks no one."""
    apps = [entry(f"agent-{i}") for i in range(20)]
    got = js.run(f"""
read({live(apps)});
var plain = voice.appShown.slice();
pick("agent-17");
var folded = voice.appShown.slice();
setProp("agentStops", {{"agent-3": "turn", "agent-9": "background"}});
var busy = voice.appShown.slice();
voice.activate("apps-more"); settle();
var open = voice.appShown.length;
voice.toggleAppsFold(); settle();
result = {{ fold: voice.appsFold, plain: plain, folded: folded, busy: busy, open: open,
           closed: voice.appShown.length, tt: voice.typeTarget }};
""")
    assert got["fold"] is True and got["plain"] == []
    assert got["folded"] == ["agent-17"]
    assert got["busy"] == ["agent-3", "agent-9", "agent-17"]
    assert got["open"] == 20 and got["closed"] == 3 and got["tt"] == "agent-17"
    none = js.run('result = [voice.appsFold, voice.appShown.length];')
    assert none == [False, 0]


@needs_node
def test_not_listened_for_says_type_to_it_only_while_typing_to_it_is_on():
    """Item 8."""
    got = js.run(f"""
var a = voice.listenNote({{"listen": true, "name": "file agent"}});
var b = voice.listenNote({{"listen": false, "name": "file agent"}});
read({live([APP], typing="typing to an application agent is off while x runs on gemini")});
var c = voice.listenNote({{"listen": false, "name": "file agent"}});
var d = voice.listenNote({{"listen": true, "name": ""}});
result = [a, b, c, d];
""")
    assert got == ["Wake phrase: file agent", "Not listened for: type to it here",
                   "Not listened for", "Not listened for"]


def test_each_application_chip_is_its_own_agent():
    """Codex: a delegate whose agentKey is a constant draws every chip as one
    agent. Each chip's key is its own model entry."""
    s = PANEL.read_text()
    grid = s[s.index('objectName: "popupAppAgents"'):s.index('objectName: "popupAppAgentsMore"')]
    chip = grid[grid.index("AgentChip {"):]
    assert re.findall(r"agentKey: (.*)", chip) == ["modelData"]
    assert "required property string modelData" in chip
    assert "tooltipText: chip.agentKey" in s and "voice.listenNote(chip.appInfo)" in s


@needs_node
def test_a_focused_agent_may_be_typed_to_while_the_others_may_not():
    """The daemon excepts it by id (`app_typing_ok`). Mutation: drop the
    appTypingOk test in appTypingOff and its field is refused too."""
    state = json.loads(live([APP, WEB], typing="typing is off while Web agent runs on Antigravity"))
    state["app_typing_ok"] = ["web-agent", 3]
    got = js.run(f"""
read({json.dumps(state)});
result = ["web-agent", "file-agent", ""].map(voice.appTypingOff);
""")
    assert got == [False, True, False]
