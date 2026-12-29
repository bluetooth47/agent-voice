import QtQuick
import Quickshell.Io
import qs.Commons

// On a page whose settings can be held (daemon/hold.py): one line, there only
// while something of `kinds` (and of `who`, when given) waits for the person,
// with the way to the list where it is confirmed. What the page's own controls
// show is what is saved, so this says that some of it does not count yet.
//
//   HeldLine { s: page.s; kinds: ["link", "quarantine"] }
AppNotice {
  id: line

  // The held rows' `kind`; empty is every kind.
  property var kinds: []
  // An agent's id ("main" for the main agent); "" is everybody's. What is for
  // every agent ("*") is always shown.
  property string who: ""

  // On the Overview it speaks of everything, not of what stands on that page.
  property bool overall: false

  property var held: null
  readonly property var mine: (held && Array.isArray(held.changes) ? held.changes : []).filter(function(r) {
    // An agent nobody confirmed (`agent`) waits with all that is set for it.
    return (line.kinds.length === 0 || line.kinds.indexOf(r.kind) >= 0 || r.kind === "agent")
           && (line.who === "" || r.who === line.who || r.who === "*"
               // Left out of what every agent gets: one agent's, and set on Communal.
               || (line.who === "*" && r.kind === "communal"))
  })

  // What a control for one of `ids` ("level:sora", "level:main:codex",
  // "tool:main:desktop") really is until it is confirmed; "" when it counts.
  function waits(ids) {
    var hits = (held !== null && Array.isArray(held.changes) ? held.changes : []).filter(function(r) { return r && ids.indexOf(r.id) >= 0 })
    return hits.length === 0 ? "" : "⚠  This doesn't count yet. Until you confirm it: "
           + hits.map(function(r) { return String(r.was || "none") }).join("; ") + "."
  }
  // That before a control's own hint. `means`: the hint tells what the choice
  // shown does, which it does only once confirmed.
  function first(ids, hint, means) {
    var w = waits(ids)
    return w === "" ? hint : hint === "" ? w : w + "\n" + (means === true ? "Once you do: " : "") + hint
  }

  objectName: "heldLine"
  size: Style.font.caption
  words: held === null || mine.length === 0 ? ""
         : ["first", "lost", "new"].indexOf(held.state) >= 0
         ? (overall ? "Your agents are held back until you confirm what they may do." : "What is shown here doesn't count until you have confirmed what your agents may do.")
         : (overall ? "Something your agents may do" : "Some of this") + " was changed outside Agent Voice's own pages. It doesn't count until you confirm it."
  action: "Look at it"
  onActed: s.goTo("appagents", "", "")

  function read() { if (!reader.running) { reader.out = ""; reader.running = true } }
  Component.onCompleted: read()
  Connections {
    target: line.s.store
    function onCfgChanged() { again.restart() }
  }
  // The daemon needs a moment to have seen a change too.
  Timer { id: again; interval: 600; onTriggered: line.read() }
  Process {
    id: reader
    property string out: ""
    command: ["agentvoice", "app", "held", "--json", "--page"]
    stdout: StdioCollector { onStreamFinished: reader.out = String(text) }
    // Nothing readable came back: what was read before stays.
    onRunningChanged: if (!running) Qt.callLater(function() {
      try { line.held = JSON.parse(reader.out) } catch (e) {}
    })
  }
}
