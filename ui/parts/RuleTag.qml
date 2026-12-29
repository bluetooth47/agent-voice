import QtQuick
import qs.Commons
import qs.Commons as Commons
import ".."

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
  readonly property color ink: readable(plain)
  function light(c) {
    function part(v) { return v <= 0.04045 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4) }
    return 0.2126 * part(c.r) + 0.7152 * part(c.g) + 0.0722 * part(c.b)
  }
  function readable(c) {
    var ground = light(Commons.Color.background), to = s.foreground
    if (c.a < 1) return c
    for (var k = 0; k <= 1; k += 0.2) {
      var got = Qt.rgba(c.r + (to.r - c.r) * k, c.g + (to.g - c.g) * k, c.b + (to.b - c.b) * k, 1)
      var a = light(got), ratio = (Math.max(a, ground) + 0.05) / (Math.min(a, ground) + 0.05)
      if (ratio >= 5) return got
    }
    return to
  }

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
