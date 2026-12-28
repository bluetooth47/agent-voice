import QtQuick
import qs.Commons
import ".."
import "values.js" as Values

// `button`: one of the things Agent Voice itself does. The file says which by
// name (`does`); there is no command in it.
SidePart {
  id: part
  ActionButton {
    objectName: "act:" + part.slot.key
    width: Math.min(implicitWidth, part.width)
    text: Values.plain(part.slot.def.action)
    accessibleName: text + ": " + part.slot.label
    enabled: part.slot.canAct
    opacity: part.slot.strength
    bordered: true
    foreground: part.slot.s.foreground
    accent: part.slot.s.accent
    fontFamily: part.slot.s.fontFamily
    onClicked: part.slot.act()
  }
}
