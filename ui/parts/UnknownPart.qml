import QtQuick
import qs.Commons
import ".."
import "values.js" as Values

// What stands where a setting cannot be drawn, and why: a part or a value this
// page does not know, a choice that is lost, or something this one watch
// can't tell. Never a gap.
Column {
  id: part

  required property var slot
  readonly property string kind: slot.instead
  readonly property bool wrong: kind === "unknown" || kind === "odd"

  width: parent ? parent.width : 0
  spacing: Style.space(4)

  PartHead { slot: part.slot; help: part.kind === "cannot" || part.kind === "unknown" ? "" : part.slot.help }
  AppText {
    objectName: "cannot:" + part.slot.key
    s: part.slot.s
    tone: part.wrong ? "alert" : "dim"
    text: part.kind === "cannot" ? part.slot.cannot
          : part.kind === "lost" ? "Not known: its saved choices can't be used."
          : part.kind === "odd" ? "What is saved here can't be shown: " + Values.raw(part.slot.value) + ". Agent Voice may be newer than this page."
          : "This Agent Voice can't draw this setting (“" + String(part.slot.def.part).slice(0, 40) + "”), so it can't be seen or changed here."
            + (part.slot.def.rule !== undefined ? " It is a rule, and a rule nobody can see is not held: don't use this agent until Agent Voice can draw it." : "")
  }
}
