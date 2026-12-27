import QtQuick
import qs.Commons

// Who may ask an application agent: the Crew map's links to it, in words.
Column {
  id: who

  required property var page
  required property var a
  readonly property bool approved: a.state === "approved"
  readonly property bool focusedOnly: page.focusedOnly(a)
  readonly property var links: page.list(a.links)

  width: parent ? parent.width : 0
  spacing: Style.space(4)

  AppText {
    s: who.page.s
    tone: who.links.length > 0 ? "" : "dim"
    text: who.links.length > 0
          ? (who.focusedOnly && who.approved ? "Linked, but counting for nothing while it is focused, not enforced: "
             : who.approved ? "Linked to it: " : "Linked, but counting for nothing until you approve it again: ") + who.page.linkedWords(who.a) + "."
          : who.focusedOnly ? "Only you can use it: a link counts for nothing while it is focused, not enforced."
          : "No agent is linked to it, so none can ask it anything. Link one on the Crew map."
  }
  TextLink {
    visible: who.approved && !who.focusedOnly
    text: who.links.length === 0 ? "Open the Crew map" : "Change on the Crew map"
    accessibleName: "Open the Crew map to link " + who.a.id
    foreground: who.page.s.foreground
    accent: who.page.s.accent
    onActivated: who.page.s.goTo("crew", "", "")
  }
}
