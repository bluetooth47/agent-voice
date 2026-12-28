import QtQuick
import qs.Commons

// The one line saying whether an application agent is held to its rules or
// only told them, for its card, its approval and the Crew map. Reads
// `agent.held` and nothing else: Agent Voice's word, never the page's guess.
//
// `held.disclosure` is what its program cannot be held to (Antigravity): never
// left out where this says what is held, and shown whole, word for word, with
// `full` (beside Approve, and at the top of its page). Nothing in it is ever
// called enforced.
Column {
  id: line

  required property var s
  required property var agent
  property bool full: false
  readonly property var held: agent && agent.held && typeof agent.held === "object" ? agent.held : null
  readonly property string word: held === null ? "" : String(held.state)
  readonly property string disclosure: held !== null && typeof held.disclosure === "string" ? held.disclosure : ""

  width: parent ? parent.width : 0
  spacing: Style.space(4)
  visible: disclosure !== "" && agent.state !== "refused"

  Row {
    visible: line.visible
    width: parent.width
    spacing: Style.space(6)
    AppText {
      id: mark
      s: line.s
      width: implicitWidth
      tone: "alert"
      text: line.word === "no" && line.agent.state === "approved" ? "✕" : "▲"
    }
    AppText {
      s: line.s
      width: parent.width - mark.width - parent.spacing
      text: line.word === "no" && line.agent.state === "approved" ? "It can't be held now, so it does not start."
            : line.full ? "Held to its folders. The rest is not held:"
            : "Held to its folders only. It can read your Google sign-in and send out what it reads."
    }
  }
  AppText {
    s: line.s
    visible: line.full && text !== ""
    text: line.disclosure
  }
}
