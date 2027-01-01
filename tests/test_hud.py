"""The readout that appears while it works.

Asked for as "open the agent voice window on wake, then close it a couple of
seconds later". The widget's own panel cannot do that job: it is a
KeyboardPanel, and its onOpenChanged sets focusPrimed = false and primes
WlrKeyboardFocus.Exclusive, so every open takes the keyboard -- and the flag
cannot be pre-set, because opening clears it. A reply plus its follow-up window
is around 25 seconds of somebody's typing going to a status display.

So the HUD is its own layer-shell surface with focus disabled. That property is
the whole reason it exists as a separate file, which is why it is asserted here:
nothing about it is visible to the test suite, and a later change to a
KeyboardPanel would look like a simplification.
"""
from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def _code(path: Path) -> str:
    """QML with its comments removed.

    Asserting against the raw text keeps matching the prose that explains the
    thing being asserted -- twice now: an `&&` in a comment about removing an
    `&&`, and "KeyboardPanel" in a comment about not being one.
    """
    out = []
    for line in path.read_text().splitlines():
        stripped = line.strip()
        if stripped.startswith("//"):
            continue
        out.append(line.split("//", 1)[0] if "//" in line and "://" not in line
                   else line)
    return "\n".join(out)


HUD = _code(ROOT / "Hud.qml")
# Since multi-agent M2 the readout's body is ui/HudCard.qml: the single
# readout is one card, the stacked layout a column of them.
CARD = _code(ROOT / "ui" / "HudCard.qml")


def test_the_hud_can_never_take_keyboard_focus():
    assert "WlrKeyboardFocus.None" in HUD
    assert "KeyboardPanel" not in HUD, "that is the thing this exists to avoid"
    assert "focusTarget" not in HUD and "forceActiveFocus" not in HUD


def test_it_does_not_move_anything_else_on_screen():
    """An exclusion zone would reserve space and shove windows aside every time
    the wake word fired."""
    assert "ExclusionMode.Ignore" in HUD


def test_it_shows_for_exactly_the_states_the_daemon_publishes():
    """Cross-file drift here is silent: rename a state in the daemon and the
    readout simply never appears, with nothing to explain why."""
    import wake_listen
    published = set(wake_listen.STATES)
    assert {"capture", "transcribing", "thinking", "speaking", "followup",
            "listening"} <= published, \
        f"the daemon's states changed: {sorted(published)}"

    # Only the `busy` expression: vState is also compared elsewhere, to hide
    # the readout the moment the screen locks.
    busy_expr = HUD[HUD.index("readonly property bool busy:"):]
    busy_expr = busy_expr[:busy_expr.index("\n\n")]
    busy = set(re.findall(r'vState === "([a-z]+)"', busy_expr))
    assert busy == set(wake_listen.BUSY_STATES), busy
    assert busy <= published, f"the HUD waits for states nothing publishes: {busy - published}"
    assert "listening" not in busy, "idle is not busy"
    assert "locked" not in busy, "a locked screen is not a turn in progress"


def test_a_lock_hides_the_readout_at_once_without_lingering():
    """The HUD is a layer-shell surface, so it draws over the lock screen.
    Lingering would leave the last thing you said and the last thing the
    agent answered on screen above a locked machine for up to the linger
    setting -- the one place a transcript of the exchange must not be."""
    handler = HUD[HUD.index("onVStateChanged:"):]
    handler = handler[:handler.index("\n")]
    assert '"locked"' in handler
    assert "linger.stop()" in handler, "it would fade out over the lock screen"
    assert "showing = false" in handler


def test_the_widget_passes_the_live_state_rather_than_re_reading_it():
    """Two watchers on one file disagree while it is being written, and the
    widget already has a FileView on it."""
    panel = _code(ROOT / "Panel.qml")
    block = panel[panel.index("  Hud {"):]
    block = block[:block.index("\n  }") + 4]
    for wired in ("vState:", "stateLabel:", "transcript:", "lingerMs:", "enabled:"):
        assert wired in block, f"{wired} not passed to the HUD"
    assert "FileView" not in HUD, "the HUD must not open the state file itself"


def test_the_wake_word_clears_the_previous_exchange():
    """Saying the wake word showed the last question and the last answer while
    it listened for the next one -- the right shape in the wrong tense.

    Fixed in the daemon, not the widget: the capture state carried whatever the
    previous turn left in it, and blanking one field in QML left the other.
    """
    daemon = (ROOT / "daemon" / "wake_listen.py").read_text()
    assert "def _empty_turn()" in daemon
    empty = daemon[daemon.index("def _empty_turn()"):]
    empty = empty[:empty.index("\n\n\n")]
    for field in ('"transcript": ""', '"reply": ""', '"ms": 0', '"audio_s": 0.0'):
        assert field in empty, f"{field} must be cleared, not omitted"

    # Every point a turn *begins* must reset first. A capture publish that
    # passes `**last` alone is a turn start; one that overrides a field is a
    # mid-turn update -- the live partial does that, and inherits the cleared
    # dict rather than rebuilding one.
    starts = daemon.split('self.state.publish("capture", **last)')[:-1]
    assert starts, "no turn-starting capture publish found"
    for chunk in starts:
        tail = chunk[-260:]
        assert "_empty_turn()" in tail, \
            f"a capture publish carries the previous turn:\n{tail}"

    assert '**{**last, "transcript": partial}' in daemon, \
        "the live partial must inherit the cleared turn, not a fresh dict"


def test_the_widget_does_not_second_guess_the_state_file():
    """With the daemon clearing it, a QML guard would be a second version of
    the same rule -- and the one that existed only covered the transcript."""
    panel = _code(ROOT / "Panel.qml")
    block = panel[panel.index("  Hud {"):]
    block = block[:block.index("\n  }") + 4]
    assert 'vState === "capture" ? ""' not in block
    assert "transcript: voice.lastTranscript" in block


def test_both_settings_exist_in_all_three_places():
    """A setting is the manifest, the daemon's defaults, and a real control --
    the check script enforces the last two; this names the first."""
    manifest = json.loads((ROOT / "manifest.json").read_text())
    declared = {k["key"] for k in manifest["barWidget"]["schema"]}
    defaults = manifest["barWidget"]["defaults"]
    from qml_sources import overlay
    settings = overlay()

    for key in ("hud", "hudLingerMs"):
        assert key in declared, f"{key} missing from the manifest schema"
        assert key in defaults, f"{key} missing from the manifest defaults"
        assert f'"{key}"' in settings, f"{key} has no control"


def test_turning_it_off_closes_it_rather_than_freezing_it():
    """Otherwise disabling it mid-exchange leaves the last frame on screen with
    no timer left to take it away."""
    assert "onEnabledChanged" in HUD
    assert re.search(r"onEnabledChanged.*showing = false", HUD, re.S)


# --- the answer, in text ----------------------------------------------------

def test_the_reply_is_published_as_it_is_produced():
    """It used to be written to the state file only after the last word had been
    spoken -- which is the moment the readout starts counting down to close, so
    the answer was on screen for the linger and nothing longer."""
    daemon = (ROOT / "daemon" / "wake_listen.py").read_text()
    loop = daemon[daemon.index("for piece in sentences(tap(stream)"):]
    loop = loop[:loop.index("reply = reply_text()\n        if self._interrupt")]

    assert 'last["reply"]' in loop, "the reply must be updated inside the loop"
    # `out` is the state file, or with extra agents that agent's own line of
    # it (crew.View), which the daemon combines with the others'.
    assert "out = self._out()" in daemon
    assert loop.count("out.publish") >= 2, \
        "published for both the spoken and the silent path"
    # And before speak(), which blocks until the sentence has been said.
    assert loop.index("out.publish") < loop.index("self.speak(sentence")


def test_a_new_turn_clears_the_previous_answer():
    """publish() merges, and the widget only updates a field it is sent, so an
    absent key left the last answer on screen through the whole next turn."""
    daemon = (ROOT / "daemon" / "wake_listen.py").read_text()
    assert '"reply": ""' in daemon, "the per-turn dict must clear it"


def test_the_readout_renders_the_reply():
    assert "hud.reply" in HUD
    panel = _code(ROOT / "Panel.qml")
    block = panel[panel.index("  Hud {"):]
    block = block[:block.index("\n  }") + 4]
    assert "reply: voice.lastReply" in block


def test_the_switch_opens_the_first_group_on_its_page():
    """It began at the end of TALKING TO IT, a section otherwise about keys,
    where the person who asked for it could not find it. Then its own section.
    Then, asked for again, first on the page. The settings are pages now, and
    it opens the first group of Display, the page named for it -- Other
    settings since M26, where it still opens the first group.
    """
    from qml_sources import page
    display = _code(ROOT / "pages" / "OtherSettingsPage.qml")
    toggle = display.index('label: "Show what it heard and what it answered"')
    # Each group is a Card with a title (M29: they were SettingsGroups with
    # capitals); the page's own title is a PageHeader's.
    titles = [m.start() for m in re.finditer(r'\n  Card \{', display)]
    assert len(titles) > 1, "the page should be grouped"
    assert titles[0] < toggle < titles[1], "the switch has fallen below another group"

    # The switch and the one number it governs are a single setting described
    # twice: how long it stays means nothing when it is not shown. One box.
    readout = display.index('title: "On-screen readout"')
    box = display[readout:display.index("Card {", readout)]
    assert "hudLingerMs" in box, "the duration belongs with its switch"
    assert readout < toggle < display.index("hudLingerMs"), \
        "the switch should open the box its duration sits in"

    # And the knob is dimmed rather than the box hidden, or turning the
    # readout off would take away the only way to turn it back on. Dimmed
    # rather than hidden at all, so the page does not jump.
    knob = box[box.index("SliderRow {"):]
    assert 'disabledReason: page.s.setting("hud", true) === true ? ""' in knob
    assert "visible:" not in box[:box.index("SliderRow {")]
    assert page("OtherSettings")


def test_no_dead_flag_is_left_behind():
    """`spoke` existed to publish "speaking" once; publishing every sentence
    made it write-only, and this project has shipped orphaned code before."""
    daemon = (ROOT / "daemon" / "wake_listen.py").read_text()
    assert "spoke = " not in daemon


def test_the_settings_page_scrolls_like_every_other_omarchy_panel():
    """Reported as the pane scrolling slower than the rest of the desktop.

    Nine scrolling panels in Omarchy attach a ScrollBar to their Flickable;
    this one did not. A bare Flickable handles the wheel itself with a short,
    momentum-less step, and with a ScrollBar attached the Controls wheel
    handling applies instead -- which is what those panels feel like.
    """
    settings = _code(ROOT / "Settings.qml")
    flick = settings[settings.index("id: formScroll"):]
    flick = flick[:flick.index("Loader {")]
    assert "ScrollBar.vertical" in flick, "no scrollbar, so no Controls wheel step"
    assert "flickableDirection: Flickable.VerticalFlick" in flick
    assert "interactive: contentHeight > height" in flick


def test_controls_is_imported_under_a_namespace():
    """A plain `import QtQuick.Controls` shadows Omarchy's Button, Toggle and
    Dropdown with the Controls types of the same names. qs.Ui is imported last
    so it wins at runtime, but nothing in the file says so -- and qmllint reads
    it the other way, reporting twelve properties as missing."""
    raw = (ROOT / "Settings.qml").read_text()
    assert "import QtQuick.Controls as QQC" in raw
    assert "\nimport QtQuick.Controls\n" not in raw


# --- phase M3: one size, the kept answer, where and how big ----------------

M3_KEYS = ("hudSize", "hudKeepReply", "hudPosition", "hudTextSize")


def test_the_four_readout_settings_exist_in_all_three_places():
    """Manifest schema and defaults, the daemon's DEFAULTS, and a control
    that writes it on Other settings (Display until M26) (test_settings_pages holds that it is
    the only page)."""
    import runtime
    manifest = json.loads((ROOT / "manifest.json").read_text())["barWidget"]
    schema = {k["key"]: k for k in manifest["schema"]}
    display = _code(ROOT / "pages" / "OtherSettingsPage.qml")
    expected = {"hudSize": "locked", "hudKeepReply": True, "hudPosition": "top",
                "hudTextSize": "medium"}
    for key in M3_KEYS:
        assert key in schema, key
        assert manifest["defaults"][key] == expected[key] == schema[key]["defaultValue"], key
        assert runtime.DEFAULTS[key] == expected[key], key
        assert f'page.s.put("{key}"' in display, f"{key} has no control"
    assert schema["hudSize"]["options"] == ["locked", "dynamic"]
    assert schema["hudPosition"]["options"] == ["top", "bottom"]
    assert schema["hudTextSize"]["options"] == ["small", "medium", "large"]


def test_the_monitor_setting_exists_in_all_three_places():
    import runtime
    manifest = json.loads((ROOT / "manifest.json").read_text())["barWidget"]
    schema = {k["key"]: k for k in manifest["schema"]}
    assert manifest["defaults"]["hudMonitor"] == schema["hudMonitor"]["defaultValue"] == ""
    assert runtime.DEFAULTS["hudMonitor"] == ""
    assert 'page.s.put("hudMonitor"' in _code(ROOT / "pages" / "OtherSettingsPage.qml")


@pytest.mark.skipif(shutil.which("node") is None, reason="no node")
@pytest.mark.parametrize("chosen, bars, focused, want", [
    ("DP-6", ["DP-5", "DP-6", "DP-7"], "DP-5", "DP-6"),   # the one chosen, not the focused
    ("", ["DP-5", "DP-6"], "DP-6", "DP-6"),               # none chosen: follows the focus
    ("HDMI-A-1", ["DP-5", "DP-6"], "DP-6", "DP-6"),       # chosen but unplugged: as if none
    ("DP-6", ["DP-5"], "DP-5", ""),                       # one bar: nothing to choose
])
def test_the_readout_goes_to_the_monitor_chosen(chosen, bars, focused, want):
    """Run readoutScreen() as Panel.qml has it."""
    import popup_js as js
    body = js.function("readoutScreen")
    got = js.run(f"""
voice.pref = function(k, d) {{ return k === "hudMonitor" ? {json.dumps(chosen)} : d; }};
voice.moduleName = "m";
voice.bar = {{
  moduleWidgets: function() {{ return {json.dumps(bars)}.map(function(n) {{ return {{ screenName: n }}; }}); }},
  focusedScreenName: function() {{ return {json.dumps(focused)}; }}
}};
result = ({body[body.index("function"):]})();""")
    assert got == want


def test_an_unreadable_value_falls_back_to_the_steady_one():
    """The plan's "unreadable" column: anything but "dynamic" is locked,
    anything but false keeps the reply, anything but "bottom" is the top,
    anything but small or large is medium."""
    panel = _code(ROOT / "Panel.qml")
    assert 'voice.pref("hudSize", "locked") !== "dynamic"' in panel
    assert 'voice.pref("hudKeepReply", true) !== false' in panel
    assert 'voice.pref("hudPosition", "top") === "bottom" ? "bottom" : "top"' in panel
    scale = panel[panel.index("readonly property real readoutScale"):]
    scale = scale[:scale.index("}")]
    assert '"small" ? 0.85 : v === "large" ? 1.25 : 1.0' in scale
    assert 'position === "bottom" ? "bottom" : "top"' in HUD


def test_locked_draws_the_two_fixed_lines_and_dynamic_the_old_ones():
    assert "ReadoutLines {" in CARD and "ReadoutLines {" not in HUD
    block = CARD[CARD.index("ReadoutLines {"):]
    block = block[:block.index("\n      }")]
    # Locked and not unfolded by "more": the two fixed lines.
    assert "visible: !card.stacked && card.folded" in block
    assert "readonly property bool folded: locked && !expanded" in CARD
    assert 'reply: card.reply !== "" ? card.reply : card.keptReply' in block
    # The dynamic texts are hidden while folded, so nothing comes and goes;
    # the collaboration line stays dynamic-only (locked has it in the header).
    # A stacked card draws them only unfolded.
    assert "readonly property bool showFull: stacked ? expanded : !folded" in CARD
    after = CARD[CARD.index("ReadoutLines {"):]
    after = after[after.index("\n      }") + 1:]
    found = re.findall(r"visible: ([^\n]+)", after)
    assert len(found) == 4, found
    assert found[0].startswith("!card.stacked && !card.locked"), found[0]
    for line in found[1:]:
        assert line.startswith("card.showFull"), line
    # One width in locked mode, never the measured text.
    assert "textWidth: locked ? lockedWidth - pad * 2" in HUD


def test_the_fixed_lines_are_plain_text_and_a_fixed_height():
    lines = _code(ROOT / "ui" / "ReadoutLines.qml")
    assert "textFormat: Text.PlainText" in lines
    assert "AutoText" not in lines and "RichText" not in lines
    # The slot's height comes from the font and the line count alone.
    slot = lines[lines.index("component Slot"):]
    assert "height: root.slotHeight" in slot
    height = lines[lines.index("readonly property int slotHeight"):]
    height = height[:height.index("\n")]
    assert "text" not in height.split(":", 1)[1].lower()
    assert "maximumLineCount: root.linesEach" in slot


def test_the_popup_keeps_its_last_heard_slot_and_its_stop_button():
    """Bug B: the section was `visible: voice.lastTranscript !== ""` and
    the STOP button `visible: voice.vTurnRunning`, so both came and went with
    every turn and the popup bounced. Measured with bench/preview's readout
    target: 428-557 px before, 481 px in every state locked (FINDINGS §42)."""
    panel = _code(ROOT / "Panel.qml")
    last = panel[panel.index("id: lastExchange"):]
    last = last[:last.index("\n        Item {")]
    assert "visible: voice.engineInstalled" in last
    assert "lastTranscript" not in last
    # Since 2026-12-12 the stop is a small button in the agents' header,
    # there the whole time the service runs (not only while the readout is
    # locked), so nothing moves when a turn starts or ends.
    at = panel.index('objectName: "popupStop"')
    stop = panel[at:at + 500]
    assert "visible: voice.serviceActive" in stop
    assert "enabled: voice.vTurnRunning" in stop


def test_a_lock_clears_the_popups_copy_of_both_lines_at_once():
    """A locked payload carries no text, and the widget keeps a field it is
    not sent, so the popup would have kept the last exchange through the
    lock (and shown it after). Cleared in the same parse as the state."""
    panel = _code(ROOT / "Panel.qml")
    parse = panel[panel.index('if (voice.vState === "locked") {'):]
    parse = parse[:parse.index("}")]
    for field in ("lastTranscript", "lastReply", "lastKept"):
        assert f'voice.{field} = ""' in parse, field


def test_the_hud_is_handed_the_new_settings():
    panel = _code(ROOT / "Panel.qml")
    block = panel[panel.index("  Hud {"):]
    block = block[:block.index("\n  }") + 4]
    for wired in ("keptReply:", "locked:", "position:", "textScale:"):
        assert wired in block, wired
    assert 'keptReply: voice.keepReply ? voice.lastKept : ""' in block


def test_more_unfolds_the_locked_readout_and_folds_when_it_goes():
    """The drop-down: "more" shows the question and answer in full, only in
    the locked size, and the next readout starts folded again."""
    assert "property bool expanded: false" in CARD
    assert "property alias expanded: single.expanded" in HUD
    assert "onShowingChanged: if (!showing) expanded = false" in HUD
    toggle = CARD[CARD.index("id: moreToggle"):]
    toggle = toggle[:toggle.index("\n            }\n          }\n")]
    # Locked only -- or on the tour's stop 7, which lights it (W2). A card
    # offers it when its line is cut, or under the pointer.
    assert re.search(r'visible: \(card\.designated && card\.tour === "readout"\)\s*'
                     r'\|\| \(card\.stacked \? card\.hasWords && \(card\.hovered \|\| card\.expanded'
                     r' \|\| card\.bodyCut\)\s*: card\.locked && card\.hasWords\)', toggle), toggle
    assert "onClicked: card.expanded = !card.expanded" in toggle


def test_one_readout_on_one_screen_not_one_per_bar():
    """There is a widget, and so a Hud, on every bar. Unpinned, all of them
    opened on the focused output in the same corner, and unfolding the top
    one left the folded ones showing through its translucent background
    ("More still shows the smaller one behind it"; four agentvoice-hud
    surfaces at one spot in `hyprctl layers`). Each is pinned to its bar's
    screen, and only the one the widget's chooser names is drawn, decided
    when a readout starts. bench/preview's hudstack target shows it."""
    # The tour holds one up with nothing being said (W2), on the one widget
    # that took the tour up: the widget readouts go to (Panel.tourRead).
    assert 'visible: showSingle ? (showing && here) || tour !== "" : stackActive && here' in HUD
    # The cards claim a screen the same way when the first one arrives.
    assert "onStackActiveChanged: if (stackActive && !showSingle) claim()" in HUD
    assert "voice.readoutScreen()" in _code(ROOT / "Panel.qml")[_code(ROOT / "Panel.qml").index("function tourRead(m)"):][:900]
    claim = HUD[HUD.index("function claim()"):]
    claim = claim[:claim.index("\n  }")]
    assert 'target === "" || target === hud.screenName' in claim
    busy = HUD[HUD.index("onBusyChanged: {"):]
    busy = busy[:busy.index("} else if")]
    # A new readout picks; one already up stays where it is.
    assert "if (!showing) claim()" in busy
    panel = _code(ROOT / "Panel.qml")
    block = panel[panel.index("  Hud {"):]
    block = block[:block.index("\n  }") + 4]
    assert "screen: voice.ownWindow ? voice.ownWindow.screen : null" in block
    assert "chooseScreen: voice.readoutScreen" in block
    chooser = panel[panel.index("function readoutScreen()"):]
    chooser = chooser[:chooser.index("\n  }")]
    # Every widget has to pick the same one: the focused output when a bar
    # is on it, else the first by name; nothing to choose with one bar.
    assert "moduleWidgets(voice.moduleName)" in chooser
    assert 'if (names.length < 2) return ""' in chooser
    assert "names.indexOf(focused) >= 0 ? focused : names.sort()[0]" in chooser


def test_the_popup_more_is_one_control_the_keyboard_reaches():
    panel = _code(ROOT / "Panel.qml")
    more = panel[panel.index('objectName: "lastHeardMore"'):]
    more = more[:more.index("\n          }\n        }")]
    # Label and arrow in one Text, inside the one clickable area.
    assert 'text: lastExchange.expanded ? "less ▴" : "more ▾"' in more
    assert more.count("onClicked:") == 1
    assert "Accessible.role: Accessible.Button" in more
    targets = panel[panel.index("readonly property var targets:"):]
    targets = targets[:targets.index("return out")]
    assert 'out.push("more")' in targets
    assert 'name === "more"' in panel


# --- multi-agent M2: a card per agent ---------------------------------------

from qml_scan import scan  # noqa: E402


def _texts(path: Path):
    """Each `Text {` element in a file: (line, its own body with nested
    blocks blanked)."""
    sc = scan(path)
    out = []
    for m in re.finditer(r"(?<![\w.])Text\s*\{", sc.clean):
        brace = m.end() - 1
        end = sc.closes[brace]
        body = list(sc.nocomment[brace + 1:end])
        for o in sc.opens:
            if brace < o < end:
                for i in range(o - brace, sc.closes[o] - brace - 1):
                    if body[i] != "\n":
                        body[i] = " "
        out.append((sc.lineno(m.start()), "".join(body)))
    return out


def test_every_text_on_a_card_or_the_column_is_plain_text():
    """A transcript, a reply, a kept answer, a label and a message's words are
    all text nobody here wrote (CLAUDE.md: untrusted input to the UI). Every
    Text on the card and in the window says so, rather than only the ones
    somebody remembered: `<b>bold</b> <img src=x>` must draw as itself."""
    for path in (ROOT / "ui" / "HudCard.qml", ROOT / "Hud.qml"):
        texts = _texts(path)
        assert texts, path
        for line, body in texts:
            assert re.search(r"\btextFormat:\s*Text\.PlainText\b", body), f"{path.name}:{line}"
        assert "RichText" not in _code(path) and "AutoText" not in _code(path)


def test_no_property_keeps_a_marks_words():
    """Finding 3: a mark that is not in the newest payload is off the screen
    with that payload, lingering, hovered or unfolded alike. That holds only
    while nothing keeps a copy: the card binds to the row's `marksJson`, the
    Repeater reads it, and a mark's text is read in one place -- the `text:`
    binding of the Text that draws it."""
    card = scan(ROOT / "ui" / "HudCard.qml")
    uses = card.calls("marksJson")
    lines = [card.src[card.src.rfind("\n", 0, p) + 1:card.src.find("\n", p)].strip() for p in uses]
    assert lines == ['property string marksJson: "[]"',
                     "model: card.stacked ? card.markRows(card.marksJson) : []"], lines
    # A mark's words: only ever a Text's own `text:`.
    reads = card.calls(re.compile(r"modelData\.text\b"))
    assert len(reads) == 1
    for p in reads:
        assert card.line_of(p).strip().startswith("text:"), card.line_of(p)
        assert card.element_of(p) == "Text"
    # The fixed words never read the mark's text.
    words = card.src[card.src.index("function markWords("):]
    words = words[:words.index("\n  }\n")]
    assert "m.text" not in words
    # No declared property anywhere reads the marks or a mark, beyond the
    # row's own `marksJson` and the mark delegate's `modelData`: the
    # Repeater's binding to its item, destroyed with it when the row changes.
    allowed = {'property string marksJson: "[]"', "required property var modelData"}
    for path in (ROOT / "ui" / "HudCard.qml", ROOT / "Hud.qml"):
        for decl in re.findall(r"^\s*(?:readonly\s+|required\s+)?property\s+[^\n]*", _code(path), re.M):
            if decl.strip() in allowed and path.name == "HudCard.qml":
                continue
            assert not re.search(r"marks|modelData", decl), f"{path.name}: {decl.strip()}"
    model = card.calls("required property var modelData")
    assert len(model) == 1
    assert card.header(card.enclosing(model[0])[1]).strip() == "Repeater"
    # In the window, the payload's marks are read by syncCards and nothing
    # else, and written into the row there and nowhere else.
    hud = scan(ROOT / "Hud.qml")
    for p in hud.calls(re.compile(r"\bc\.marks\b|setProperty\(j, \"marksJson\"")):
        assert hud.handler_of(p) == "function syncCards", hud.line_of(p)
    # Elsewhere the row's marks are read only to be handed to asksForYou(),
    # which reads each mark's kind and nothing else (M2 review, the fold).
    outside = {hud.src[hud.src.rfind("\n", 0, p) + 1:hud.src.find("\n", p)].strip()
               for p in hud.calls("marksJson")
               if hud.handler_of(p) not in ("function syncCards", "function asksForYou")}
    assert outside == {"marksJson: row.model.marksJson", "function asksForYou(marksJson) {",
                       'asks: at >= 0 && hud.asksForYou(cardModel.get(at).marksJson) !== "" })',
                       'var a = at >= 0 ? hud.asksForYou(cardModel.get(at).marksJson) : ""'}, outside
    code = _code(ROOT / "Hud.qml")
    asks = code[code.index("function asksForYou("):]
    asks = asks[:asks.index("\n  }\n")]
    assert "m && m.kind" in asks and ".text" not in asks
    assert 'return kinds.indexOf("approval") >= 0 ? "approval" : kinds.indexOf("result") >= 0 ? "result" : ""' in asks


def test_a_card_that_leaves_loses_its_marks_before_anything_else():
    """The linger keeps a row, never a mark: the leaving branch clears the
    marks first, then either drops a row with no words of its own or lets
    the row linger with only its own exchange."""
    hud = _code(ROOT / "Hud.qml")
    sync = hud[hud.index("function syncCards()"):]
    sync = sync[:sync.index("\n  }\n")]
    leaving = sync[sync.index("if (seen[r.cardId] === true) continue"):]
    first = leaving.index('cardModel.setProperty(j, "marksJson", "[]")')
    assert first < leaving.index("cardModel.remove(j)")
    assert first < leaving.index('cardModel.setProperty(j, "leaving", true)')
    assert 'if (r.transcript === "" && r.reply === "" && r.kept === "")' in leaving


def test_rows_are_keyed_by_id_appended_and_never_moved():
    """D2: a new card joins the bottom and no card changes place. A Repeater
    over the array would rebuild every delegate on every write (no fade, no
    hover); the ListModel is updated in place by id."""
    hud = _code(ROOT / "Hud.qml")
    assert "ListModel { id: cardModel }" in hud
    assert "model: cardModel" in hud
    assert "model: hud.cards" not in hud
    calls = set(re.findall(r"cardModel\.(\w+)\(", hud))
    assert calls == {"get", "append", "setProperty", "remove", "clear"}, calls
    sync = hud[hud.index("function syncCards()"):]
    sync = sync[:sync.index("\n  }\n")]
    assert "if (at < 0) {\n        cardModel.append(row)" in sync
    assert "if (old[k] !== row[k]) cardModel.setProperty(at, k, row[k])" in sync


def test_a_lock_empties_every_card_at_once():
    """No linger over a lock: the whole model goes, so no per-card timer is
    left to bring a card back, and the window hides with it."""
    hud = _code(ROOT / "Hud.qml")
    handler = hud[hud.index("onVStateChanged:"):]
    handler = handler[:handler.index("\n")]
    assert 'if (vState === "locked") { linger.stop(); showing = false; dropAll() }' in handler
    drop = hud[hud.index("function dropAll()"):]
    drop = drop[:drop.index("\n  }\n")]
    assert "cardModel.clear()" in drop
    assert 'if (hud.vState === "locked" || !hud.enabled) { hud.dropAll(); return }' in hud
    assert 'stackActive: enabled && vState !== "locked"' in hud
    # Each card's linger lives in its own delegate, and goes with the row.
    delegate = hud[hud.index("      HudCard {\n        id: row"):]
    assert "id: lingerTimer" in delegate and "id: fade" in delegate


def test_the_panel_clears_the_cards_on_a_lock_and_hands_them_to_the_hud():
    panel = _code(ROOT / "Panel.qml")
    parse = panel[panel.index('if (voice.vState === "locked") {'):]
    parse = parse[:parse.index("voice.hudFloor = ({})") + 30]
    assert 'voice.hudCards = []' in parse
    assert "voice.hudFloor = ({})" in parse
    # Absent reads as empty, every payload (the amendments after M0).
    assert "voice.hudCards = Array.isArray(d.cards) ? d.cards : []" in panel
    block = panel[panel.index("  Hud {"):]
    block = block[:block.index("\n  }") + 4]
    for wired in ("cards: voice.hudCards", "floor: voice.hudFloor", "layout: voice.hudLayout",
                  "crewCount: voice.agentDetails.length", "cardsPublished: voice.hudCardsPublished"):
        assert wired in block, wired


def test_hud_layout_exists_in_all_three_places_and_falls_back_to_cards():
    import runtime
    manifest = json.loads((ROOT / "manifest.json").read_text())["barWidget"]
    schema = {k["key"]: k for k in manifest["schema"]}
    assert schema["hudLayout"]["options"] == ["cards", "single"]
    assert manifest["defaults"]["hudLayout"] == schema["hudLayout"]["defaultValue"] == "cards"
    assert runtime.DEFAULTS["hudLayout"] == "cards"
    other = _code(ROOT / "pages" / "OtherSettingsPage.qml")
    assert 'page.s.put("hudLayout", v)' in other
    assert 'page.s.resetKey("hudLayout")' in other
    # Unreadable is cards, in the widget, the window and the page alike.
    panel = _code(ROOT / "Panel.qml")
    assert 'voice.pref("hudLayout", "cards") === "single" ? "single" : "cards"' in panel
    assert ('readonly property bool stacked: layout !== "single" && cardsPublished\n'
            '                                  && (crewCount > 0 || cardModel.count > 1)') in _code(ROOT / "Hud.qml")
    assert 'value: page.s.setting("hudLayout", "cards") === "single" ? "single" : "cards"' in other
    # hudSize says beside it that the cards keep one size (CLAUDE.md: a
    # control that does nothing must say why).
    size = other[other.index('objectName: "set-hudSize"'):]
    size = size[:size.index("SegmentedChoice {")]
    assert 'page.s.setting("hudLayout", "cards") !== "single"' in size
    assert "each card keeps one size" in size


def test_the_gaps_between_cards_pass_clicks_through():
    """D1: one window, its mask the cards, the floor row and "+N more" and
    nothing between them (proved under a nested compositor in M2). The one
    readout is one box and needs no mask."""
    hud = _code(ROOT / "Hud.qml")
    assert "mask: hud.showSingle ? null : stackMask" in hud
    mask = hud[hud.index("id: stackMask"):]
    mask = mask[:mask.index("\n  }\n")]
    assert "Region { item: floorRow.visible ? floorRow : null }" in mask
    assert "Region { item: moreRow.visible ? moreRow : null }" in mask
    assert "Region { regions: hud.cardRegions }" in mask
    card = _code(ROOT / "ui" / "HudCard.qml")
    assert "readonly property QtObject inputRegion: Region { item: card.visible ? card : null }" in card


def test_the_state_word_and_the_floor_are_both_drawn():
    """Section 5: "Has the floor" does not take the state word's place."""
    card = _code(ROOT / "ui" / "HudCard.qml")
    floor = card[card.index("id: floorMark"):card.index("id: stateText")]
    state = card[card.index("id: stateText"):card.index("id: stopToggle")]
    assert "visible: card.stacked && card.floor" in floor
    assert 'visible: card.stacked && card.stateWord !== ""' in state
    assert "card.floor" not in state


def test_a_card_with_no_crew_entry_still_gets_the_column():
    """After M1's review: the Guide's card (id "guide") is never in `crew`.
    With no crew of its own beside the main agent, a second card still turns
    the one readout into the column, and its label is the card's own."""
    hud = _code(ROOT / "Hud.qml")
    assert "(crewCount > 0 || cardModel.count > 1)" in hud
    sync = hud[hud.index("function syncCards()"):]
    sync = sync[:sync.index("\n  }\n")]
    assert "label: String(c.label || id)" in sync
    assert "crew" not in sync.lower()


# --- M2 review, round 1 ---------------------------------------------------------

def test_the_cards_go_with_the_daemon():
    """A dead daemon's last cards must not come back with the service: an
    unreadable or unparseable state file and the service going off each
    forget them, and drop every row at once, with no linger."""
    panel = _code(ROOT / "Panel.qml")
    forget = panel[panel.index("function forgetCards()"):]
    forget = forget[:forget.index("\n  }\n")]
    for line in ("voice.hudCards = []", "voice.hudFloor = ({})", "readout.dropAll()"):
        assert line in forget, line
    assert "onServiceActiveChanged: if (!serviceActive) forgetCards()" in panel
    assert 'onLoadFailed: { voice.vState = "off"; voice.forgetCards() }' in panel
    catch = panel[panel.index("      } catch (e) {\n        voice.vState = \"off\""):]
    assert catch[:catch.index("\n      }\n")].count("voice.forgetCards()") == 1


def test_a_card_asking_for_the_person_folds_last_and_is_said():
    """An approval or a result never hides behind "+N more" while anything
    else could fold instead, and when one must, the row says so first."""
    hud = _code(ROOT / "Hud.qml")
    fold = hud[hud.index("function refold()"):]
    fold = fold[:fold.index("\n  }\n")]
    order = fold[fold.index("var order ="):fold.index("for (var k = 0")]
    assert order.index("r.idle && !r.keep && !r.asks") < order.index("!r.idle && !r.keep && !r.asks") \
        < order.index("!r.keep && r.asks")
    assert "hud.foldedAsk = asks" in fold
    row = hud[hud.index("id: moreText"):]
    assert 'readonly property string asks: hud.foldedAsk' in row
    assert '" more" + (asks !== "" ? " · " + asks : "")' in row
    asked = hud[hud.index("function foldedAsks("):]
    asked = asked[:asked.index("\n  }\n")]
    assert 'return approval ? "needs your approval" : result ? "result waiting" : ""' in asked


def test_the_tour_finds_a_card_when_every_row_is_lingering():
    hud = _code(ROOT / "Hud.qml")
    pick = hud[hud.index("function designatedCard()"):]
    pick = pick[:pick.index("\n  }\n")]
    assert "if (!first && it.visible) first = it" in pick
    assert "return first" in pick


def test_a_card_with_no_words_has_no_empty_body_line():
    card = _code(ROOT / "ui" / "HudCard.qml")
    line = card[card.index("id: bodyLine"):]
    assert 'visible: card.stacked && !card.expanded && card.bodyKind !== ""' in line[:400]


def test_cut_is_judged_by_length_not_by_an_ellipsis():
    """A reply that contains "…" of its own is not a cut reply."""
    card = _code(ROOT / "ui" / "HudCard.qml")
    cut = card[card.index("readonly property bool bodyCut:"):]
    cut = cut[:cut.index("\n\n")]
    assert '"…"' not in cut and "indexOf" not in cut
    assert 'cuts(reply, bodyText.width, 2)' in cut
    cuts = card[card.index("function cuts("):]
    assert "return card.flat(s).length > card.room(w, lines)" in cuts[:200]
