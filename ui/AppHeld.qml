import QtQuick
import qs.Commons

// Whether an application agent is held to its rules or only told them, in one
// line: the report's word and never the page's guess. Why it is not stands
// below it on the page, with what to do. AppHeldLine takes its place once that
// has something to draw.
Column {
  id: held

  required property var s
  // { state: "enforced" | "told" | "no", why, shared }
  property var state_: ({ state: "no", why: "", shared: "" })
  property bool sharedList: false
  // It is not approved, so there is nothing yet to hold: no fault of its own.
  property bool waits: false
  property bool stopped: false
  property bool heldForChange: false
  readonly property string word: stopped ? "stopped" : waits && state_.state === "no" ? "waits" : state_.state

  width: parent ? parent.width : 0
  spacing: Style.space(2)

  Row {
    width: parent.width
    spacing: Style.space(6)
    AppText {
      id: mark
      s: held.s
      width: implicitWidth
      tone: held.word === "enforced" || held.word === "waits" ? "" : "alert"
      color: held.word === "enforced" ? held.s.accent : held.word === "waits" ? held.s.dim : held.s.urgent
      text: held.word === "enforced" ? "●" : held.word === "waits" ? "○" : held.word === "told" ? "▲" : "✕"
    }
    AppText {
      s: held.s
      width: parent.width - mark.width - parent.spacing
      text: held.stopped ? (held.heldForChange ? "It waits for you to confirm the change above" : "It can't start now")
            : held.word === "enforced" ? "Its rules are enforced"
            : held.word === "told" ? "Focused, not enforced: it is told to keep to this job, but nothing makes it."
            : held.word === "waits" ? "It does nothing until you approve it"
            : "Its rules are not held now"
    }
  }
  AppText {
    s: held.s
    tone: "dim"
    text: !held.stopped && held.sharedList && held.state_.shared === "told"
          ? "It is told your list of what no agent may touch, but its program can't be held to it." : ""
  }
}
