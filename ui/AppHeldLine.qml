import QtQuick
import qs.Commons

// What holds an application agent whose program can't hold it to everything
// (Antigravity), for its card, its approval and the Crew map: the top line,
// and one short line that opens the whole text. Reads `agent.held` and nothing
// else: Agent Voice's own words, never the page's. Draws nothing for any other
// agent, and never says "enforced".
//
// `full`: the whole text at once, with nothing to open, where the person is
// about to accept it.
Column {
  id: line

  required property var s
  required property var agent
  property bool full: false
  property bool showStatus: true
  property int size: Style.font.caption
  readonly property real leading: size === Style.font.caption ? 1 : 1.12
  property bool open: false
  readonly property var held: agent && agent.held && typeof agent.held === "object" ? agent.held : ({})
  function words(v) { return typeof v === "string" ? v : "" }
  readonly property string brief: words(held.brief)
  readonly property string disclosure: words(held.disclosure)
  readonly property bool cannot: words(held.state) === "no" && !!agent && agent.state === "approved"
  readonly property string topLine: cannot ? "It can't be held to its folders now, so it does not start" : words(held.line)

  width: parent ? parent.width : 0
  spacing: Style.space(4)
  visible: disclosure !== "" && agent.state !== "refused"
  // Another agent's row in the same place starts closed.
  readonly property string aid: agent && typeof agent.id === "string" ? agent.id : ""
  onAidChanged: open = false

  Row {
    visible: line.visible && line.showStatus && line.topLine !== ""
    width: parent.width
    spacing: Style.space(6)
    AppText {
      id: mark
      s: line.s
      font.pixelSize: line.size
      lineHeight: line.leading
      width: implicitWidth
      tone: "alert"
      text: line.cannot ? "✕" : "▲"
    }
    AppText {
      s: line.s
      font.pixelSize: line.size
      lineHeight: line.leading
      width: parent.width - mark.width - parent.spacing
      text: line.topLine
    }
  }
  TextLink {
    visible: line.visible && !line.full
    width: parent.width
    wrapMode: Text.Wrap
    font.pixelSize: line.size
    text: (line.open ? "▾ " : "▸ ") + (line.brief || "What Antigravity can't be held to")
    accessibleName: text.slice(2) + (line.open ? " Hide the whole text" : " Show the whole text")
    color: line.s.accent
    foreground: line.s.foreground
    accent: line.s.accent
    onActivated: line.open = !line.open
  }
  AppText {
    s: line.s
    font.pixelSize: line.size
    lineHeight: line.leading
    visible: (line.full || line.open) && text !== ""
    text: line.disclosure
  }
}
