import QtQuick
import qs.Commons
import qs.Ui

// What Claude Code also reads beside an approved application agent's files,
// not accepted yet: until it is, the agent does not start there, so this is
// on the page and not under Access.
Card {
  id: card

  required property var page
  required property var a
  readonly property var s: page.s
  readonly property var also: page.alsoLoadsOf(a)

  visible: a.state === "approved" && also !== null && !also.accepted
  title: "One more thing to accept"
  highlighted: true
  foreground: s.foreground
  accent: s.accent
  fontFamily: s.fontFamily

  // Whole, never cut: Accept saves the digest of exactly this.
  AppText { s: card.s; text: card.also !== null ? card.also.sentence : "" }
  AppText { s: card.s; tone: "alert"; text: "⚠  Not accepted yet, so it does not start on Claude Code." }
  ActionButton {
    objectName: "acceptalso:" + card.a.id
    text: "Accept these"
    bordered: true
    tooltipText: "Lets it start on Claude Code, which also reads the files named above."
    foreground: card.s.foreground
    accent: card.s.accent
    fontFamily: card.s.fontFamily
    onClicked: card.page.acceptAlsoLoads(card.a)
  }
}
