import QtQuick
import qs.Commons
import ".."
import "values.js" as Values

// `time-range`: from one time to another, over midnight too.
Column {
  id: part

  required property var slot
  readonly property var pair: slot.fits ? Values.list(slot.value) : ["", ""]
  property string clash: ""

  function send(at, v, began) {
    var next = part.pair.slice()
    next[at] = v
    if (next[1 - at] === "") next[1 - at] = Values.list(part.slot.def["default"])[1 - at]
    part.clash = next[0] === next[1] ? "It can't start and end at the same time." : ""
    if (part.clash === "") part.slot.commit(next, began)
  }

  width: parent ? parent.width : 0
  spacing: Style.space(6)

  PartHead { slot: part.slot }
  Flow {
    width: parent.width
    spacing: Style.space(8)
    LineField {
      id: from
      slot: part.slot
      width: Style.space(84)
      saved: part.pair[0]
      hint: "23:00"
      accessibleName: part.slot.label + ", start"
      saysWhy: false
      check: Values.tidyTime
      onSent: function(v, began) { part.send(0, v, began) }
    }
    AppText { s: part.slot.s; tone: "dim"; width: implicitWidth; height: from.height; verticalAlignment: Text.AlignVCenter; text: "to" }
    LineField {
      id: to
      slot: part.slot
      width: Style.space(84)
      saved: part.pair[1]
      hint: "07:00"
      accessibleName: part.slot.label + ", end"
      saysWhy: false
      check: Values.tidyTime
      onSent: function(v, began) { part.send(1, v, began) }
    }
  }
  AppText { s: part.slot.s; tone: "alert"; text: from.why || to.why || part.clash }
}
