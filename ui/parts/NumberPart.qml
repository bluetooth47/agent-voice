import QtQuick
import qs.Commons
import ".."
import "values.js" as Values

// `number`: a whole number, typed.
Column {
  id: part

  required property var slot
  readonly property var def: slot.def

  width: parent ? parent.width : 0
  spacing: Style.space(6)

  PartHead { slot: part.slot; aside: part.def.min + " to " + part.def.max }
  Row {
    width: parent.width
    spacing: Style.space(8)
    LineField {
      id: line
      slot: part.slot
      width: Math.min(Style.space(110), parent.width * 0.6)
      saved: Values.whole(part.slot.value) ? String(part.slot.value) : ""
      hint: String(part.def["default"])
      saysWhy: false
      check: function(t) { return Values.tidyNumber(t, part.def.min, part.def.max) }
      onSent: function(v, began) { part.slot.commit(v, began) }
    }
    AppText {
      s: part.slot.s
      tone: "dim"
      width: Math.min(implicitWidth, parent.width - line.width - parent.spacing)
      height: line.height
      verticalAlignment: Text.AlignVCenter
      text: Values.plain(part.def.unit)
    }
  }
  AppText { s: part.slot.s; tone: "alert"; text: line.why }
}
