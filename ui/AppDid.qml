import QtQuick
import qs.Commons
import qs.Ui

// What a focused agent did, by its program's own report: it is not held to its
// job, so each file, search and command it says it used is listed.
Card {
  id: card

  required property var page
  required property var a
  readonly property var s: page.s
  readonly property var rows: page.list(a.did)
  property bool didAll: false

  visible: page.focusedOnly(a) && a.state === "approved"
  title: "What it reported doing"
  raised: true
  foreground: s.foreground
  accent: s.accent
  fontFamily: s.fontFamily

  AppText {
    s: card.s
    tone: "dim"
    text: card.rows.length === 0 ? "Nothing yet. Each file, search and command it reports shows here after a turn." : ""
  }
  Repeater {
    // Newest first.
    model: card.rows.slice(-(card.didAll ? 12 : 4)).reverse()
    delegate: AppText {
      required property var modelData
      s: card.s
      tone: card.page.plain(modelData.outside) !== "" ? "alert" : "dim"
      text: card.page.didLine(modelData)
    }
  }
  TextLink {
    visible: card.rows.length > 4
    text: card.didAll ? "Show fewer" : "Show more"
    accessibleName: text + " of what " + card.a.id + " reported doing"
    foreground: card.s.foreground
    accent: card.s.accent
    onActivated: card.didAll = !card.didAll
  }
}
