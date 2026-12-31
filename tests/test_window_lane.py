"""The settings window's own size and text size (Agents page plan, Window).

What is stored and what it comes to on a screen is ui/WindowSize.js, run here
in node. How it looks and where drags and popups land is checked by hand and
by bench/preview/targets/size.qml.
"""
import json
import re
from pathlib import Path

import pytest

from test_agents_page import needs_node, run_js

ROOT = Path(__file__).resolve().parents[1]
SETTINGS = (ROOT / "Settings.qml").read_text()
JS = (ROOT / "ui" / "WindowSize.js").read_text().replace(".pragma library", "")


def js(expr: str):
    return run_js(f"{JS}\nprocess.stdout.write(JSON.stringify({expr}));")


@needs_node
@pytest.mark.parametrize("raw,want", [
    ('{"version": 1, "width": 1100, "height": 760, "text": 110}', (1100, 760, 110)),
    # Only the text was changed: the window keeps the page's own size.
    ('{"version": 1, "text": 150}', (0, 0, 150)),
    # A damaged half is no size, and does not take the text with it.
    ('{"width": 1100, "text": 150}', (0, 0, 150)),
    ('{"width": "1100", "height": 760, "text": 150}', (0, 0, 150)),
    ('{"width": -4, "height": 760, "text": 90}', (0, 0, 90)),
    ('{"width": 1e99, "height": 760}', (0, 0, 100)),
    ('{"width": 1100, "height": 760, "text": "big"}', (1100, 760, 100)),
    ('{"text": 5000}', (0, 0, 220)),
    ('{"text": 1}', (0, 0, 80)),
    ('{"text": 113}', (0, 0, 110)),
    ("[1, 2]", (0, 0, 100)),
    ("null", (0, 0, 100)),
    ("{not json", (0, 0, 100)),
    ("", (0, 0, 100)),
    ('{"text": 150}' + " " * 5000, (0, 0, 100)),
])
def test_a_damaged_file_is_the_normal_window(raw, want):
    got = js(f"parse({json.dumps(raw)})")
    assert (got["width"], got["height"], got["text"]) == want


@needs_node
def test_what_is_written_is_read_back_and_a_window_never_dragged_says_so():
    assert js("parse(stringify(1100, 760, 110))") == {"width": 1100, "height": 760, "text": 110}
    assert json.loads(js("stringify(1100, 760, 110)")) == {"version": 1, "width": 1100, "height": 760, "text": 110}
    assert json.loads(js("stringify(0, 0, 150)")) == {"version": 1, "text": 150}


@needs_node
@pytest.mark.parametrize("want,room,got", [
    (1100, 3830, 1100),
    (300, 3830, 560),   # never smaller than the floor
    (3000, 1356, 1356),  # a smaller screen
    (3000, 400, 400),   # smaller than the floor: the screen wins
    (3000, 0, 0),       # no screen yet
])
def test_a_size_fits_the_screen_there_is(want, room, got):
    assert js(f"fit({want}, MIN_WIDTH, {room})") == got


@needs_node
@pytest.mark.parametrize("kept,drawn,by,got", [
    (0, 733, 0, 733),        # first resize, this side not moved: what is drawn
    (0, 733, 80, 813),
    (1600, 1300, 0, 1600),   # a smaller screen, only the other side moved
    (1600, 1300, 50, 1600),  # pushed against the screen's edge
    (1600, 1300, -50, 1250),
    (900, 900, 5000, 1300),
    (600, 600, -200, 560),
])
def test_resizing_on_a_smaller_screen_changes_only_the_side_that_moved(kept, drawn, by, got):
    assert js(f"side({kept}, {drawn}, {by}, MIN_WIDTH, 1300)") == got


def test_a_popup_is_moved_by_a_transform_only():
    """Writing its x or y makes Qt put it back, and the two loop on a full
    core for as long as the list is open (found in review, 1.35 million
    moves in five seconds)."""
    scene = SETTINGS[SETTINGS.index("      id: scene\n"):SETTINGS.index("      id: card\n")]
    assert "delegate: Translate {" in scene
    assert not re.search(r"\b(item|modelData)\.[xy] = ", scene)


def _function(name: str) -> str:
    text = SETTINGS[SETTINGS.index(f"  function {name}("):]
    return text[:text.index("\n  }\n")]


def test_a_smaller_screen_does_not_rewrite_what_was_kept():
    """Only a drag, a key or the reset stores a size: the card is drawn from
    it, clamped, and nothing follows the screen back into the file."""
    writers = re.findall(r"^.*\b(?:root\.)?window(?:Width|Height|Text) = .*$", SETTINGS, re.M)
    allowed = _function("resizeBy") + _function("setWindowText") + _function("resetWindow")
    loaded = SETTINGS[SETTINGS.index("id: windowFile"):]
    allowed += loaded[:loaded.index("onSaved")]
    assert len(writers) == 8
    for line in writers:
        assert line in allowed, line


def test_settings_and_permission_scale_while_only_settings_resize():
    """Settings and permission cards follow windowText; first-run setup stays
    at 100%, and only settings use the saved width/height and resize grip."""
    assert 'scale: root.mode === "settings" || root.mode === "permission" ? root.windowText / 100 : 1' in SETTINGS
    card = SETTINGS[SETTINGS.index("      id: card\n"):]
    card = card[:card.index("radius: Style.cornerRadius")]
    assert 'root.mode === "settings" && root.windowWidth > 0' in card
    assert 'root.mode === "settings" && root.windowHeight > 0' in card
    grip = SETTINGS[SETTINGS.index('objectName: "windowGrip"'):]
    assert 'visible: root.mode === "settings"' in grip[:200]
    # Omarchy's Style is the whole shell's.
    for path in [ROOT / "Settings.qml", *(ROOT / "ui").glob("*.qml"), *(ROOT / "pages").glob("*.qml")]:
        assert not re.search(r"^\s*Style\.\w+(\.\w+)* = ", path.read_text(), re.M), path


def test_everything_over_the_backdrop_is_in_the_scaled_scene():
    """One left out would be drawn at another size, and light the wrong place."""
    for name in ("card", "tourMark", "guideMark", "guideConsent", "guideSummary"):
        assert f"      id: {name}\n      parent: scene\n" in SETTINGS, name


def test_nothing_but_the_overlay_keeps_the_window():
    """Not a setting: no manifest key, and the daemon never reads the file."""
    assert '"/agentvoice/window.json"' in SETTINGS and "XDG_STATE_HOME" in SETTINGS
    assert "windowText" not in (ROOT / "manifest.json").read_text()
    names = [*(ROOT / "daemon").rglob("*.py"), *(ROOT / "pages").glob("*.qml"),
             *(ROOT / "ui").glob("*.qml"), *ROOT.glob("*.qml")]
    for path in names:
        if path.name == "Settings.qml":
            continue
        assert "window.json" not in path.read_text(), path


def test_a_lifted_card_stays_in_the_scene():
    drag = (ROOT / "ui" / "DraggableCard.qml").read_text()
    lift = drag[drag.index("onPressed: function(mouse)"):drag.index("onPositionChanged")]
    assert lift.index('a.objectName === "settingsScene"') < lift.index("ghost.parent = top")


def test_text_size_and_corner_work_from_the_keyboard():
    key = _function("windowKey")
    for k in ("Key_Plus", "Key_Equal", "Key_Minus"):
        assert k in key, k
    # Ctrl+0 is the tenth page.
    assert "Key_0" not in key
    grip = (ROOT / "ui" / "WindowGrip.qml").read_text()
    assert "activeFocusOnTab: true" in grip and "Accessible.name" in grip
    for k in ("Key_Left", "Key_Right", "Key_Up", "Key_Down"):
        assert k in grip, k
