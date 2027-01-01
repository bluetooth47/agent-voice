import QtQuick
import qs.Commons

// Who may ask an application agent: the Crew map's links to it, in words.
Column {
  id: who

  required property var page
  required property var a
  readonly property bool approved: a.state === "approved"
  readonly property bool personOnly: page.personOnly(a)
  readonly property string there: page.heldLine(a) === "" ? "while it is focused, not enforced"
                                  : "while it runs on " + page.s.programLabel(page.plain(a.backend.program))
  readonly property var links: page.list(a.links)

  width: parent ? parent.width : 0
  spacing: Style.space(6)

  // All counting and all allowed the same, as Link does it: names are enough.
  readonly property bool even: approved && !personOnly && links.length > 0
      && links.every(function(l) { return l && l.askFirst !== true && who.page.list(l.allow).slice().sort().join() === "ask,delegate" })

  Flow {
    width: parent.width
    visible: who.even
    spacing: Style.space(5)
    Repeater {
      model: who.even ? who.links : []
      delegate: Pill {
        required property var modelData
        width: Math.min(implicitWidth, who.width)
        text: who.page.who(modelData.from)
        tone: "busy"
        tooltip: "It can ask it, and give it work."
        textColor: who.page.s.foreground
        foreground: who.page.s.foreground
        accent: who.page.s.accent
        fontFamily: who.page.s.fontFamily
      }
    }
  }
  AppText {
    s: who.page.s
    tone: who.links.length > 0 && !who.even ? "" : "dim"
    text: who.even ? "" : who.links.length > 0
          ? (who.personOnly && who.approved ? "Linked, but counting for nothing " + who.there + ": "
             : who.approved ? "Linked to it: " : "Linked, but counting for nothing until you approve it again: ") + who.page.linkedWords(who.a) + "."
          : who.personOnly ? "Only you can use it: a link counts for nothing " + who.there + "."
          : "No agent is linked to it, so none can ask it anything. Link one on the Crew map."
  }
  TextLink {
    visible: who.approved && !who.personOnly
    text: (who.links.length === 0 ? "Open the Crew map" : "Change on the Crew map") + " ›"
    lit: true
    color: who.page.s.accent
    font.pixelSize: Style.font.bodySmall
    accessibleName: "Open the Crew map to link " + who.a.id
    foreground: who.page.s.foreground
    accent: who.page.s.accent
    onActivated: who.page.s.goTo("crew", "", "")
  }
}
