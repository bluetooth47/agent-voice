import QtQuick
import qs.Commons
import "values.js" as Values

// `folder`: one folder.
Column {
  id: part

  required property var slot

  width: parent ? parent.width : 0
  spacing: Style.space(6)

  PartHead { slot: part.slot }
  EntryRow {
    id: now
    objectName: "folder:" + part.slot.key
    slot: part.slot
    words: Values.plain(part.slot.value) || "None chosen"
    action: adder.open ? "" : "Change"
    actionName: "Change " + part.slot.label
    onActed: adder.begin(Values.plain(part.slot.value))
  }
  Adder {
    id: adder
    slot: part.slot
    label: part.slot.label
    hint: "~/folder"
    okText: "Use this folder"
    check: Values.tidyPath
    opens: now.button
    onSent: function(v, began) { part.slot.commit(v, began) }
  }
}
