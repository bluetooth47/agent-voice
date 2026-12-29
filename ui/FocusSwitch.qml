import QtQuick
import qs.Commons
import qs.Commons as Commons
import qs.Ui

// Omarchy's ToggleSwitch, reachable from the keyboard (master plan M29).
//
// ToggleSwitch has no focus of its own: it is built to sit in a row whose
// panel keeps a keyboard cursor (`hasCursor`). The settings pages keep no
// such cursor, so every switch on them could be flipped only with a pointer,
// and settings search landing on one could only outline it (M28's open
// issue 2). This one takes Tab focus while shown, draws the switch's own
// cursor ring while it has it, flips on Space or Enter, and is a named check
// box to a screen reader. Every switch in pages/ and ui/ is one of these
// (tests/test_keyboard.py); ToggleRow names it after its label.
ToggleSwitch {
  id: sw

  property string accessibleName: ""
  // On in the accent, over Omarchy's own, whose "on" is the text colour.
  property bool tinted: false

  // Out of sight it keeps the keyboard, and must not work.
  function flip() { if (sw.visible && sw.enabled && !sw.busy) sw.toggled() }

  // Scrolled out of its view it keeps the keyboard too: the first press brings
  // it back (or does nothing), and only one in sight is worked.
  Keys.enabled: visible
  // A key held down is one press.
  function press(repeated) {
    if (repeated) return
    for (var view = sw.parent; view; view = view.parent) {
      if (!view.clip) continue
      var at = sw.mapToItem(view, sw.width / 2, sw.height / 2)
      if (at.x >= 0 && at.x <= view.width && at.y >= 0 && at.y <= view.height) continue
      if (typeof view.followFocus === "function") view.followFocus()
      return
    }
    sw.flip()
  }

  activeFocusOnTab: visible && enabled
  hasCursor: activeFocus
  Keys.onSpacePressed: function(e) { sw.press(e.isAutoRepeat) }
  Keys.onReturnPressed: function(e) { sw.press(e.isAutoRepeat) }
  Keys.onEnterPressed: function(e) { sw.press(e.isAutoRepeat) }

  Accessible.role: Accessible.CheckBox
  Accessible.name: accessibleName
  Accessible.checkable: true
  Accessible.checked: checked
  Accessible.focusable: true
  Accessible.onToggleAction: sw.flip()
  Accessible.onPressAction: sw.flip()

  Rectangle {
    visible: sw.tinted && sw.checked
    anchors.centerIn: parent
    width: sw.trackWidth
    height: sw.trackHeight
    radius: sw.rounded ? height / 2 : 0
    color: Qt.tint(Commons.Color.background, Qt.rgba(sw.accent.r, sw.accent.g, sw.accent.b, 0.2))
    border.width: 1
    border.color: Qt.rgba(sw.accent.r, sw.accent.g, sw.accent.b, 0.65)
    Rectangle {
      width: sw.knobSize
      height: sw.knobSize
      radius: sw.rounded ? height / 2 : 0
      x: sw.mirrored ? sw.knobInset : parent.width - width - sw.knobInset
      y: sw.knobInset
      color: sw.accent
    }
  }

  // The accent outline every focusable piece here draws (TextLink, the
  // slider, a card's head): the switch's own cursor ring alone was faint on
  // both a dark and a light theme.
  Rectangle {
    anchors.fill: parent
    visible: sw.activeFocus
    color: "transparent"
    radius: Style.cornerRadius
    border.width: 1
    border.color: sw.accent
  }
}
