import QtQuick
import "values.js" as Values

// `text-list`: short entries, such as sites.
EntryList {
  id: part

  add: Values.plain(slot.def.add) || "Add one"
  hint: Values.plain(slot.def.hint)
  most: 32
  none: slot.board.defaultsOnly ? "" : "Nothing yet."
  check: function(t) {
    var got = Values.oneLine(t, 80)
    return got.value === "" ? { why: "Type something first." } : got
  }
}
