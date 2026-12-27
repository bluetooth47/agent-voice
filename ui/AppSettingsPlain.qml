import QtQuick
import qs.Commons
import qs.Ui

// An application agent's own settings in words, to read and not to change:
// what stands where ui/parts draws the real ones, for as long as it draws
// nothing.
Column {
  id: plain

  required property var page
  required property var a
  readonly property var s: page.s
  readonly property var sections: a.settings && a.settings.page ? page.list(a.settings.page.sections) : []

  width: parent ? parent.width : 0
  spacing: Style.space(12)

  CardGrid {
    width: parent.width
    Repeater {
      model: plain.sections
      delegate: Card {
        id: box
        required property var modelData
        title: String(modelData.title || "")
        subtitle: modelData["for"] ? "Set for each one by itself." : ""
        foreground: plain.s.foreground
        accent: plain.s.accent
        fontFamily: plain.s.fontFamily
        Repeater {
          model: plain.page.list(box.modelData.parts)
          delegate: Column {
            id: row
            required property var modelData
            readonly property var held: plain.page.ruleOf(plain.a, modelData.key)
            width: parent ? parent.width : 0
            spacing: Style.space(2)
            Flow {
              width: parent.width
              spacing: Style.space(6)
              AppText { s: plain.s; width: Math.min(implicitWidth, parent.width); font.bold: true; text: String(row.modelData.label || "") }
              Pill {
                text: row.held === null ? "" : row.held.held === "enforced" ? "enforced" : "not held"
                tone: row.held !== null && row.held.held === "enforced" ? "busy" : "alert"
                foreground: plain.s.foreground
                accent: plain.s.accent
                urgent: plain.s.urgent
                fontFamily: plain.s.fontFamily
              }
            }
            AppText { s: plain.s; text: plain.page.partWords(plain.a, row.modelData, !!box.modelData["for"]) }
            AppText { s: plain.s; tone: "alert"; text: plain.page.misfitWhy(plain.a, row.modelData.key) }
            AppText { s: plain.s; tone: "alert"; text: row.held !== null && row.held.held !== "enforced" ? "Not held: " + String(row.held.why || "").slice(0, 200) : "" }
          }
        }
      }
    }
  }
}
