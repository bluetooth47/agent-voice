import QtQuick
import qs.Commons
import "values.js" as Values

// `text`: one line of the person's own words.
Column {
  id: part

  required property var slot

  width: parent ? parent.width : 0
  spacing: Style.space(6)

  PartHead { slot: part.slot }
  LineField {
    slot: part.slot
    width: parent.width
    saved: Values.plain(part.slot.value)
    hint: Values.plain(part.slot.def.hint)
    check: function(t) { return Values.oneLine(t, 200) }
    onSent: function(v, began) { part.slot.commit(v, began) }
  }
}
