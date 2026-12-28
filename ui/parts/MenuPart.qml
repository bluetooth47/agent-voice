import QtQuick
import qs.Commons
import ".."
import "values.js" as Values

// `menu`: one of many, or one of a list Agent Voice keeps (the screens, where
// a new note may go).
Column {
  id: part

  required property var slot
  readonly property string chosen: Values.plain(slot.value)
  readonly property var known: slot.def.from !== undefined ? slot.board.sourceOf(slot.key) : Values.list(slot.def.options)
  readonly property bool there: known.some(function(o) { return o.id === part.chosen })
  readonly property var entries: {
    var out = known.map(function(o) { return { value: o.id, label: o.label } })
    // Picked before and not there now: named as that, and not to be picked.
    if (!there && chosen !== "" && slot.def.from !== undefined)
      out.push(chosen === "main" ? { value: "main", label: "Main screen" } : chosen === "communal" ? { value: "communal", label: "Communal" }
               : { value: chosen, label: chosen + " (not there now)", enabled: false })
    return out
  }

  width: parent ? parent.width : 0
  spacing: Style.space(6)

  PartHead { slot: part.slot }
  CompactSelector {
    objectName: "menu:" + part.slot.key
    width: Math.min(implicitWidth, parent.width)
    // As tall as the buttons beside it, so it reads as one.
    height: Math.max(implicitHeight, Style.space(26))
    enabled: part.slot.live
    opacity: part.slot.strength
    options: part.entries
    value: part.slot.fits ? part.chosen : ""
    placeholder: "Choose one"
    accessibleName: part.slot.label
    foreground: part.slot.s.foreground
    accent: part.slot.s.accent
    fontFamily: part.slot.s.fontFamily
    onCommitted: function(v) { part.slot.commit(v, null) }
  }
  AppText {
    s: part.slot.s
    tone: "dim"
    text: part.slot.def.from === "monitors" && !part.there && part.known.length > 0 && part.chosen !== "" && part.chosen !== "main" ? "That screen isn't connected, so the main one is used." : ""
  }
}
