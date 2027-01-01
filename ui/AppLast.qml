import QtQuick
import qs.Commons
import qs.Ui

// What an application agent did last: one line a turn, written by Agent Voice.
Card {
  id: card

  required property var page
  required property var a
  readonly property var s: page.s
  readonly property var rows: page.list(a.last)
  property bool all: false

  // Agent Voice from before this list sends none.
  visible: a.last !== undefined && a.state !== "refused" && (rows.length > 0 || a.state === "approved")
  title: "What it did last"
  raised: true
  foreground: s.foreground
  accent: s.accent
  fontFamily: s.fontFamily

  AppText { s: card.s; tone: "dim"; text: card.rows.length === 0 ? "Nothing yet. Each time it is used shows here." : "" }
  Repeater {
    model: card.rows.slice(0, card.all ? 40 : 4)
    delegate: Column {
      id: turn
      required property var modelData
      required property int index
      width: parent ? parent.width : 0
      spacing: Style.space(7)
      Rectangle {
        visible: turn.index > 0
        width: parent.width
        height: 1
        color: Qt.rgba(card.s.foreground.r, card.s.foreground.g, card.s.foreground.b, 0.12)
      }
      Flow {
        width: parent.width
        spacing: Style.space(12)
        Column {
          id: what
          spacing: Style.space(1)
          width: when.implicitWidth < parent.width * 0.4 ? parent.width - when.implicitWidth - parent.spacing : parent.width
          AppText { s: card.s; font.pixelSize: Style.font.body; text: String(turn.modelData.title || "").slice(0, 200) }
          AppText { s: card.s; tone: "dim"; text: card.page.factsLine(turn.modelData) }
        }
        AppText { id: when; s: card.s; tone: "dim"; width: Math.min(implicitWidth, parent.width); height: width + what.width < parent.width ? Math.max(implicitHeight, what.height) : implicitHeight; verticalAlignment: Text.AlignVCenter; text: card.page.whenLine(turn.modelData) }
      }
    }
  }
  TextLink {
    font.pixelSize: Style.font.bodySmall
    visible: card.rows.length > 4
    text: card.all ? "Show fewer" : "Show more"
    accessibleName: text + " of what " + card.a.id + " did"
    foreground: card.s.foreground
    accent: card.s.accent
    onActivated: card.all = !card.all
  }
}
