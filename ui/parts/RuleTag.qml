import QtQuick
import qs.Commons
import qs.Commons as Commons
import ".."
import "../AgentTint.js" as AgentTint

// Beside a setting that is a rule: whether the agent is held to it. A small
// square box in the theme's yellow, so that it is not taken for a button or for
// something chosen; red where it is not held.
Rectangle {
  id: tag

  required property var s
  property string text: ""
  // "held", "alert" or "idle".
  property string tone: "idle"
  property string tooltip: ""
  readonly property color plain: tone === "alert" ? s.urgent : tone === "held" ? Commons.Color.warning : s.dim
  // A light theme's yellow is too pale for words this small: as much of the
  // text colour goes in as it takes.
  readonly property color ink: AgentTint.readable(plain, Commons.Color.background, s.foreground)

  visible: text !== ""
  implicitWidth: label.implicitWidth + Style.space(12)
  implicitHeight: label.implicitHeight + Style.space(3)
  radius: Style.cornerRadius > 0 ? Style.space(3) : 0
  color: "transparent"
  border.width: 1
  border.color: Qt.rgba(ink.r, ink.g, ink.b, ink.a * 0.45)

  Text {
    id: label
    anchors.centerIn: parent
    width: Math.min(implicitWidth, tag.width - Style.space(6))
    text: tag.text
    textFormat: Text.PlainText
    elide: Text.ElideRight
    color: tag.ink
    font.family: tag.s.fontFamily
    font.pixelSize: Style.font.caption
  }
  MouseArea { id: area; anchors.fill: parent; enabled: tag.tooltip !== ""; hoverEnabled: true; acceptedButtons: Qt.NoButton }
  Tip { tipText: tag.tooltip; shown: area.containsMouse; fontFamily: tag.s.fontFamily }
}
