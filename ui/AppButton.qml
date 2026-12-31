import QtQuick
import qs.Commons
import qs.Commons as Commons
import "AgentTint.js" as AgentTint

// A button on the Application Agents page. `primary` is the one thing to do in
// its box, filled with the theme's accent; the others stand on the page's own
// ground, one step below the box they are in.
ActionButton {
  id: button

  property bool primary: false
  // Off: Omarchy's own button, for a piece that is drawn on other pages too.
  property bool dressed: true
  bordered: !dressed
  property color ink: Commons.Color.foreground

  foreground: primary ? AgentTint.readableInk(button.accent, Commons.Color.background) : ink
  Rectangle {
    z: -1
    visible: button.dressed
    anchors.fill: parent
    radius: Style.cornerRadius
    color: button.primary ? button.accent : Commons.Color.background
    border.width: button.primary ? 0 : 1
    border.color: Qt.rgba(button.ink.r, button.ink.g, button.ink.b, 0.25)
  }
  // The keyboard's place: the button's own ring can't be seen on the fill.
  Rectangle {
    anchors.fill: parent
    anchors.margins: -Style.space(3)
    visible: button.primary && button.activeFocus
    radius: Style.cornerRadius
    color: "transparent"
    border.width: Math.max(1, Style.space(1))
    border.color: button.ink
  }
}
