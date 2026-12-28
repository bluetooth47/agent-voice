import QtQuick
import qs.Commons
import ".."
import "values.js" as Values

// `status`: how something stands now, in the report's words, and one thing to
// do about it.
Column {
  id: part

  required property var slot
  readonly property var now: slot.board.statusOf(slot.key)

  width: parent ? parent.width : 0
  spacing: Style.space(3)

  SidePart {
    slot: part.slot
    label: Values.statusLabel(part.now, part.slot.label)
    help: [part.now.text, part.slot.help].filter(function(x) { return x !== "" }).join("\n")
    ActionButton {
      objectName: "act:" + part.slot.key
      width: Math.min(implicitWidth, part.width)
      text: Values.plain(part.slot.def.action)
      accessibleName: text + ": " + part.slot.label
      tooltipText: part.now.busy ? "It is at it already." : ""
      enabled: part.slot.canAct && !part.now.busy
      opacity: part.now.busy ? 0.5 : part.slot.strength
      bordered: true
      foreground: part.slot.s.foreground
      accent: part.slot.s.accent
      fontFamily: part.slot.s.fontFamily
      onClicked: part.slot.act()
    }
  }
  AppText { s: part.slot.s; tone: "alert"; text: part.now.problem }
}
