import QtQuick
import qs.Commons
import ".."
import "values.js" as Values

// `schedule`: which days, and when. No day means never.
Column {
  id: part

  required property var slot
  readonly property var plan: slot.fits ? slot.value : { days: [], at: "" }
  readonly property var days: Values.list(plan.days)
  readonly property string start: plan.at !== "" ? plan.at : Values.plain((slot.def["default"] || {}).at)

  width: parent ? parent.width : 0
  spacing: Style.space(6)

  PartHead { slot: part.slot }
  ToggleChips {
    objectName: "days:" + part.slot.key
    enabled: part.slot.live
    opacity: part.slot.strength
    accessibleName: part.slot.label + ", days"
    options: Values.DAYS.map(function(d) { return { value: d[0], label: d[1] } })
    chipStates: part.days.reduce(function(o, d) { o[d] = "on"; return o }, {})
    foreground: part.slot.s.foreground
    accent: part.slot.s.accent
    urgent: part.slot.s.urgent
    fontFamily: part.slot.s.fontFamily
    onToggled: function(day, state) {
      part.slot.commit({ days: Values.DAYS.map(function(d) { return d[0] }).filter(function(d) { return d === day ? state === "on" : part.days.indexOf(d) >= 0 }),
                         at: part.start }, null)
    }
  }
  Flow {
    width: parent.width
    spacing: Style.space(8)
    AppText { s: part.slot.s; tone: "dim"; width: implicitWidth; height: at.height; verticalAlignment: Text.AlignVCenter; text: "at" }
    LineField {
      id: at
      slot: part.slot
      width: Style.space(84)
      saved: part.plan.at
      hint: "09:00"
      accessibleName: part.slot.label + ", time"
      saysWhy: false
      check: Values.tidyTime
      onSent: function(v, began) { part.slot.commit({ days: part.days, at: v }, began) }
    }
  }
  AppText { s: part.slot.s; tone: at.why !== "" ? "alert" : "dim"; text: at.why !== "" ? at.why : part.days.length === 0 ? "No day is picked, so never." : "" }
}
