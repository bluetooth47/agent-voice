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
    return (line.kinds.length === 0 || line.kinds.indexOf(r.kind) >= 0)
           && (line.who === "" || r.who === line.who || r.who === "*"
               // Left out of what every agent gets: one agent's, and set on Communal.
               || (line.who === "*" && r.kind === "communal"))
  })

  // What a control for one of `ids` ("level:sora", "tool:main:desktop") really is
  // until it is confirmed, for its own hint; "" when nothing of it waits. An id
  // stands for the ones under it too ("level:main" for each program's). While
  // nothing at all is confirmed yet, the line above says so once.
  function waits(ids) {
    if (held === null || ["first", "lost", "new"].indexOf(held.state) >= 0) return ""
    var hits = (Array.isArray(held.changes) ? held.changes : []).filter(function(r) {
      return r && typeof r.id === "string" && ids.some(function(id) { return r.id === id || r.id.indexOf(id + ":") === 0 })
    })
    return hits.length === 0 ? "" : "⚠  This doesn't count yet. Until you confirm it: "
           + hits.map(function(r) { return String(r.was || "none") }).join("; ") + "."
  }
  // The same before what a control says anyway.
  function first(ids, hint) { return [waits(ids), hint].filter(function(x) { return x }).join("\n") }

  objectName: "heldLine"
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
