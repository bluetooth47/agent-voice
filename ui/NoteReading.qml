import QtQuick
import Quickshell.Io

// What the two notes screens draw, read from the daemon and never worked out
// here: `agentvoice notes lanes` (every note, who reads it, the agents it can
// be shared with) and `agentvoice agents notes HOME list` (other files and
// earlier notes, which lanes does not carry). Nothing is guessed: a reading
// that fails leaves nothing to draw rather than the last one, so no tick on
// screen is ever older than the last thing the daemon said.
//
// refresh() is for after a change. A reading that began before it is thrown
// away when it lands, and `current` is false until a newer one has.
Item {
  id: reading

  // The folder whose files and earlier notes are listed: an agent's id, or
  // "communal". The communal one is listed too when it is another.
  property string home: ""
  property bool active: false

  property var got: null
  property var own: null
  property var shared: null
  property string error: ""
  // Why the files and earlier notes are not listed; "" when they are.
  readonly property string listError: listErrors.own || listErrors.shared || ""
  property var listErrors: ({})
  property int wanted: 0
  property int applied: -1
  readonly property bool current: applied >= wanted

  visible: false
  width: 0
  height: 0

  readonly property var lanes: got && Array.isArray(got.lanes) ? got.lanes : []
  readonly property var agents: got && Array.isArray(got.agents) ? got.agents : []
  readonly property var names: {
    var out = {}
    lanes.forEach(function(l) { if (l.id !== "communal") out[l.id] = String(l.label) })
    agents.forEach(function(a) { out[a.id] = String(a.label) })
    return out
  }
  // Every note once: {home, lane, note fields...}.
  readonly property var notes: {
    var out = []
    lanes.forEach(function(l) {
      ;(Array.isArray(l.notes) ? l.notes : []).forEach(function(n) {
        var row = {}
        for (var k in n) row[k] = n[k]
        row.home = l.id
        out.push(row)
      })
    })
    return out
  }

  function name(id) { return names[id] !== undefined ? names[id] : String(id) }
  function join(list) {
    if (list.length < 2) return list.join("")
    return list.slice(0, -1).join(", ") + " and " + list[list.length - 1]
  }
  // A list of ids. Not Array.isArray: a note that has been through a
  // Repeater's model carries its lists as Qt's own sequence.
  function isList(r) { return r !== null && typeof r === "object" && typeof r.length === "number" }
  function ids(r) { return isList(r) ? Array.prototype.slice.call(r) : [] }
  // Who reads it, in words. null is a record that cannot be read: nobody.
  function who(readers) {
    if (readers === "all") return "every agent"
    if (ids(readers).length === 0) return "no agent"
    return join(ids(readers).map(function(i) { return reading.name(i) }))
  }
  // What `--was` and `--readers` take.
  function readersArg(readers) {
    if (readers === "all") return "@all"
    if (!isList(readers)) return ""
    return readers.length === 0 ? "@none" : ids(readers).join(",")
  }
  function reads(note, id) { return note.readers === "all" || ids(note.readers).indexOf(id) >= 0 }
  function onlyReader(note, id) {
    var r = ids(note.readers)
    return r.length === 1 && r[0] === id
  }
  function find(noteHome, noteName) {
    for (var i = 0; i < notes.length; i++)
      if (notes[i].home === noteHome && notes[i].name === noteName) return notes[i]
    return null
  }
  function lane(id) {
    for (var i = 0; i < lanes.length; i++) if (lanes[i].id === id) return lanes[i]
    return null
  }
  function err(t) {
    return String(t).trim().replace(/^agentvoice (agents|notes): /, "").split("\n").pop()
  }

  function refresh() {
    if (!active) return
    wanted++
    read()
    list()
  }
  function read() {
    if (!active) return
    if (lanesRunner.running) { lanesRunner.again = true; return }
    lanesRunner.gen = wanted
    lanesRunner.answered = false
    lanesRunner.command = ["agentvoice", "notes", "lanes", "--json"]
    lanesRunner.running = true
  }
  function list() {
    if (home === "" || !active) return
    listOne(ownLister, home)
    if (home !== "communal") listOne(sharedLister, "communal")
  }
  function listOne(p, folder) {
    if (p.running) { p.again = true; return }
    p.tag = { folder: folder, gen: wanted }
    p.command = ["agentvoice", "agents", "notes", folder, "list", "--json"]
    p.start()
  }

  onHomeChanged: { own = null; shared = null; listErrors = {}; if (active) refresh() }
  // Off screen nothing is kept: coming back shows a new reading, not old ticks.
  onActiveChanged: { if (active) refresh(); else { got = null; own = null; shared = null; wanted++ } }
  Component.onCompleted: if (active) refresh()

  Timer {
    interval: 4000
    repeat: true
    running: reading.active
    onTriggered: { reading.read(); reading.list() }
  }

  Process {
    id: lanesRunner
    property int gen: 0
    property bool answered: false
    property bool again: false
    stdout: StdioCollector {
      onStreamFinished: {
        var d
        try { d = JSON.parse(String(text)) } catch (e) { return }
        if (!d || !Array.isArray(d.lanes)) return
        lanesRunner.answered = true
        if (lanesRunner.gen !== reading.wanted) return
        reading.error = ""
        // Applied only when it says something new, so what is on screen is
        // not rebuilt under the pointer or the focus.
        if (reading.got === null || JSON.stringify(reading.got) !== JSON.stringify(d)) reading.got = d
        reading.applied = lanesRunner.gen
      }
    }
    stderr: StdioCollector {
      onStreamFinished: {
        var t = String(text).trim()
        if (t !== "" && lanesRunner.gen === reading.wanted) reading.error = reading.err(t)
      }
    }
    // Both streams have ended a moment after running goes false, and a
    // command that never started has neither: it is judged a moment later.
    onRunningChanged: if (!running) lanesCheck.restart()
  }
  Timer {
    id: lanesCheck
    interval: 200
    onTriggered: {
      if (lanesRunner.running) return
      if (!lanesRunner.answered && lanesRunner.gen === reading.wanted) {
        reading.got = null
        if (reading.error === "") reading.error = "the agentvoice command gave no answer"
      }
      if (lanesRunner.again) { lanesRunner.again = false; reading.read() }
    }
  }
  // `d`: what the listing of `folder` said, or null when it said nothing.
  function listed(folder, d, err) {
    var key = folder === home ? "own" : "shared", ok = d !== null && Array.isArray(d.files)
    var why = ok ? "" : err !== "" ? reading.err(err) : "the agentvoice command gave no answer"
    if ((listErrors[key] || "") !== why) {
      var all = { own: listErrors.own, shared: listErrors.shared }
      all[key] = why
      listErrors = all
    }
    if (!ok) reading[key] = null         // never an old list for a failed read
    else if (reading[key] === null || JSON.stringify(reading[key]) !== JSON.stringify(d)) reading[key] = d
  }
  component Lister: NoteRun {
    id: lister
    property bool again: false
    property string folder: ""           // whose it lists now
    onEnded: function(out, err) {
      // Its own list only: asking for both would keep the two at it for ever.
      if (again) {
        again = false
        Qt.callLater(function() { if (reading.active && lister.folder !== "") reading.listOne(lister, lister.folder) })
      }
      if (tag.gen !== reading.wanted || (tag.folder !== reading.home && tag.folder !== "communal")) return
      var d = null
      try { d = JSON.parse(out) } catch (e) { d = null }
      reading.listed(tag.folder, d, err)
    }
  }
  Lister { id: ownLister; folder: reading.home }
  Lister { id: sharedLister; folder: reading.home === "communal" || reading.home === "" ? "" : "communal" }
}
