import QtQuick
import Quickshell.Io
import qs.Commons
import qs.Commons as Commons
import qs.Ui

// The one place a notes screen changes who reads a note, copies one or
// combines several, asks what must be asked first, and offers Undo. It knows
// no setting.
//
// Who is asked is the daemon's to decide: a command goes without --confirm,
// and one that needs it comes back `needs-confirm` with its reasons (every
// agent, a quarantined agent, web text). Only then is the question put, and
// --confirm is added in transferNote() alone, called only from the
// ToolConfirm's onConfirmed (tests/test_notemoves_ui.py). Every command says
// who was shown as reading the note (--was) and its rev, so one that changed
// meanwhile is refused and nothing is done on a stale screen.
//
// Combine removes notes from the list, so it is always asked: which note is
// kept, which are added under it, and that each one's past versions stay.
// combineNotes() is called only from that confirm's onConfirmed, and says each
// note's rev and readers as the question had them. Refused as changed, it is
// asked again, with what changed first.
//
// A change of readers or a copy returns an op; Undo runs `agentvoice notes
// undo OP`, which the daemon refuses if either side has changed since. A
// refusal or a failure is said, never silent.
Column {
  id: mover

  // NoteReading: names, who(), readersArg().
  property var reading: null
  // Whose screen this is. What was asked for one agent is not answered,
  // asked about or offered an Undo under the next.
  property string scope: ""
  property color foreground: Commons.Color.foreground
  property color accent: Commons.Color.accent
  property color urgent: Commons.Color.urgent
  property string fontFamily: Style.font.family

  // The question up: { job, title, lines, warning, confirmText }.
  property var pending: null
  property var pendingCombine: null
  // A combine refused because a note had changed: { asked, why }, until the
  // notes are read again and the question can be put again.
  property var refused: null
  property var last: null                 // { op, text }
  property string said: ""
  property var saidOf: null               // { text, agent }: a link goes with that `said`
  property string note: ""
  // Until the answer has been judged, a moment after its command stops.
  readonly property bool busy: runner.running || combiner.running || undoer.running ||
                               !runner.done || !combiner.done || !undoer.done

  signal changed()
  // A change landed, as the daemon answered it.
  signal done(var result)
  signal combined(string home, string into)
  // The link after a combine: the Notes tab of the agent who keeps the notes.
  signal visit(string agentId)

  width: parent ? parent.width : 0
  spacing: Style.space(6)

  function label(id) { return id === "communal" ? "Communal" : reading ? reading.name(id) : String(id) }
  function clear() { pending = null; pendingCombine = null; refused = null; last = null; said = ""; note = "" }

  // Change who reads `n` (a note of the reading: home, name, readers, rev).
  // `change` is add, remove, all or each; `ids` for the first two.
  function change(n, change, ids, sentence) {
    var args = ["readers", n.home, n.name, change]
    if (ids && ids.length > 0) args.push(ids.join(","))
    var was = reading.readersArg(n.readers)
    if (was !== "") args = args.concat(["--was", was])
    args = args.concat(["--rev", String(n.rev)])
    run({ argv: args, kind: "readers", note: n, change: change, ids: ids || [], sentence: sentence || "" })
  }
  // A second note of its own, with the history, for `to` (an agent's id, or
  // communal for every agent).
  function makeCopy(n, to) {
    run({ argv: ["copy", n.home, n.name, to, "--rev", String(n.rev)], kind: "copy", note: n,
          change: to, sentence: "Copied " + n.name + " to " + label(to) + "." })
  }
  function run(job) {
    if (busy) { note = "Still doing the last change; try again in a moment."; return }
    pending = null; pendingCombine = null; refused = null
    note = ""
    launch(job, ["agentvoice", "notes"].concat(job.argv, ["--json"]))
  }
  function launch(job, command) {
    job.scope = scope
    runner.job = job
    runner.out = ""; runner.errText = ""; runner.done = false
    runner.command = command
    runner.running = true
  }
  // The confirmed one: only ever from the ToolConfirm below.
  function transferNote(p) {
    if (p === null) return
    if (busy) { note = "Still doing the last change; press it again in a moment."; return }
    pending = null
    launch(p.job, ["agentvoice", "notes"].concat(p.job.argv, ["--json", "--confirm"]))
  }
  function question(job, error) {
    var n = job.note
    var every = job.change === (job.kind === "copy" ? "communal" : "all")     // an agent's id can be "all"
    // Who is about to get it, by name.
    var to = every ? "every agent, new ones too"
             : job.kind === "copy" ? label(job.change)
             : reading.join(job.ids.filter(function(i) { return !reading.reads(n, i) }).map(function(i) { return mover.label(i) }))
    var why = String(error.message).replace(/: run it again with --confirm once you are sure$/, "")
    var lines = [{ label: "Note", value: n.name },
                 { label: "Read now by", value: reading.who(n.readers) },
                 { label: job.kind === "copy" ? "The copy is read by" : "Will also be read by", value: to || "no one new" },
                 { label: "Past versions", value: (n.versions > 0 ? n.versions + " saved" : "Any saved ones") +
                   (job.kind === "copy" ? " are copied too" : " go with it") }]
    return { job: job,
             title: every ? (job.kind === "copy" ? "Copy " + n.name + " for every agent?"
                                                 : "Let every agent read " + n.name + "?")
                          : (job.kind === "copy" ? "Copy " + n.name + " to " + label(job.change) + "?"
                                                 : "Share " + n.name + "?"),
             lines: lines,
             warning: why.charAt(0).toUpperCase() + why.slice(1) +
                      ". Whoever can read it can also read what it said before." +
                      (every ? " Every agent includes ones you add later." : ""),
             confirmText: job.kind === "copy" ? "Copy" : "Share" }
  }
  // Who the daemon could not list, by name.
  function leftOut(d, why) {
    return Array.isArray(d.left_out) && d.left_out.length > 0
           ? " " + why + ": " + d.left_out.map(function(i) { return mover.label(i) }).join(", ") + "." : ""
  }
  function finish() {
    if (runner.done || runner.running) return
    runner.done = true
    var job = runner.job
    if (job.scope !== scope) { changed(); return }
    var d = null
    try { d = JSON.parse(runner.out) } catch (e) { d = null }
    if (d !== null && d.error) {
      if (d.error.code === "needs-confirm") pending = question(job, d.error)
      else note = (job.kind === "copy" ? "Not copied: " : "Not changed: ") + String(d.error.message)
    } else if (d !== null && d.kind === "note") {
      var text = job.sentence !== "" ? job.sentence
                 : d.name + " is now read by " + reading.who(d.readers) + "."
      text += leftOut(d, "Not listed, having no folder yet")
      last = d.op ? { op: String(d.op), text: text } : null
      said = d.op ? "" : "Nothing to change."
      done(d)
    } else {
      note = "Not done: " + (runner.errText !== "" ? reading.err(runner.errText)
                                                   : "the agentvoice command could not be run.")
    }
    changed()
  }
  // Combine: always asked. `parts`: notes of one home, the first kept.
  // `changes`: what changed since it was asked before.
  function askCombine(parts, changes) {
    if (busy) { note = "Still doing the last change; try again in a moment."; return }
    if (!parts || parts.length < 2) { note = "Pick two notes that are still here."; return }
    note = ""
    pending = null; refused = null
    pendingCombine = { home: parts[0].home, into: parts[0].name,
                       names: parts.map(function(x) { return x.name }),
                       parts: parts.map(function(x) { return { name: x.name, rev: x.rev, readers: x.readers,
                                                               locked: x.locked === true, tainted: x.tainted === true } }),
                       changes: changes || [],
                       others: parts.slice(1).map(function(x) { return x.name }),
                       readers: reading.who(parts[0].readers),
                       tainted: parts.some(function(x) { return x.tainted === true }),
                       locked: parts.some(function(x) { return x.locked === true }) }
  }
  // Where the notes combined away can be put back: the screens list different
  // ones. { text: "" for this screen's Earlier notes, agent: whose tab to open }.
  function putBackAt(home, readers) {
    if (home === "communal")
      return { agent: "", text: scope === "" || reading.onlyReader({ readers: readers }, scope) ? ""
                                : "the Communal page's Notes tab, under More, Earlier notes" }
    if (home === scope) return { agent: "", text: "" }
    // An application agent has no Notes tab.
    var app = reading.agents.some(function(a) { return a.id === home && a.kind === "app" })
    return { agent: app ? "" : home, text: app ? null : label(home) + "'s Notes tab, under More, Earlier notes" }
  }
  function afterwards(c) {
    var at = putBackAt(c.home, c.parts[0].readers)
    return "Only " + c.into + " is listed. Each other note's past versions stay" +
           (at.text === null ? " in " + label(c.home) + "'s folder, but no page can put it back."
            : at.text === "" ? ", and Earlier notes can put it back." : ", and it can be put back on " + at.text + ".")
  }
  // What the last reading says of the notes a question was about that the
  // question did not, in words: one entry for each.
  function changesSince(c) {
    var out = []
    c.parts.forEach(function(was) {
      var n = reading.find(c.home, was.name)
      if (n === null) { out.push(was.name + " is no longer there"); return }
      if (n.rev !== was.rev) out.push(was.name + " has new text")
      if (reading.readersArg(n.readers) !== reading.readersArg(was.readers))
        out.push(was.name + " is now read by " + reading.who(n.readers))
      if ((n.locked === true) !== was.locked) out.push(was.name + (was.locked ? " is no longer locked" : " is now locked"))
      if ((n.tainted === true) !== was.tainted)
        out.push(was.name + (was.tainted ? " is no longer marked as web text" : " may now contain text from web pages"))
    })
    return out
  }
  // A question about notes that have changed since is taken back, not
  // answered; one already answered and refused is put again.
  function recheck() {
    if (!reading || reading.got === null) return
    if (refused !== null) {
      if (!reading.current || busy) return
      var r = refused, parts = r.asked.names.map(function(n) { return reading.find(r.asked.home, n) })
      var now = changesSince(r.asked), here = parts.indexOf(null) < 0
      refused = null
      if (here && parts.every(function(n) { return reading.readersArg(n.readers) === reading.readersArg(parts[0].readers) }))
        askCombine(parts, now.length > 0 ? now : [r.why])
      // Asked again it would be refused again.
      else if (now.length > 0) note = "Not combined: " + now.join("; ") + "." + (here ? " Only notes with the same readers can be combined." : "")
      return
    }
    if (pendingCombine === null) return
    var what = changesSince(pendingCombine)
    if (what.length === 0) return
    pendingCombine = null
    note = "Not combined: " + what.join("; ") + ", since you were asked. Look again, then combine."
  }
  Connections {
    target: mover.reading
    function onGotChanged() { Qt.callLater(mover.recheck) }
    function onAppliedChanged() { Qt.callLater(mover.recheck) }
  }
  // The confirmed one: only ever from the Combine ToolConfirm below.
  function combineNotes(c) {
    if (c === null) return
    if (busy) { note = "Still doing the last change; press it again in a moment."; return }
    pendingCombine = null
    note = ""
    combiner.command = ["agentvoice", "notes", "combine", c.home, c.into].concat(c.names, shownAs(c), ["--json"])
    combiner.asked = c
    combiner.scope = scope
    combiner.out = ""; combiner.errText = ""; combiner.done = false
    combiner.running = true
  }
  // Each note as the question had it, in the order of the names.
  function shownAs(c) {
    var out = []
    c.parts.forEach(function(p) {
      out.push("--rev", String(p.rev), "--was", reading.readersArg(p.readers))
    })
    return out
  }
  function combineDone() {
    if (combiner.done || combiner.running) return
    combiner.done = true
    if (combiner.scope !== scope) { changed(); return }
    var d = null
    try { d = JSON.parse(combiner.out) } catch (e) { d = null }
    if (d !== null && d.action === "combine") {
      last = null
      var at = putBackAt(combiner.asked.home, combiner.asked.parts[0].readers)
      said = "Combined into " + combiner.asked.into + "." +
             (at.text ? " " + combiner.asked.others.join(", ") + " can be put back on " + at.text + "." : "")
      saidOf = { text: said, agent: at.agent }
      combined(combiner.asked.home, combiner.asked.into)
    } else {
      note = "Not combined: " + (d !== null && d.error ? String(d.error.message)
             : combiner.errText !== "" ? reading.err(combiner.errText) : "the command could not be run.")
      if (d !== null && d.error && (d.error.code === "changed" || d.error.code === "different-readers"))
        refused = { asked: combiner.asked, why: String(d.error.message) }
    }
    changed()
  }
  function undoLast() {
    if (last === null || busy) return
    note = ""; said = ""; refused = null
    undoer.out = ""; undoer.errText = ""; undoer.done = false
    undoer.scope = scope
    undoer.command = ["agentvoice", "notes", "undo", last.op, "--json"]
    last = null
    undoer.running = true
  }
  function undone() {
    if (undoer.done || undoer.running) return
    undoer.done = true
    if (undoer.scope !== scope) { changed(); return }
    var d = null
    try { d = JSON.parse(undoer.out) } catch (e) { d = null }
    if (d !== null && !d.error && d.name) {
      said = "Undone." + leftOut(d, "Not listed, being gone or having no folder")
      done(d)
    } else {
      note = "Not undone: " + (d !== null && d.error ? String(d.error.message)
             : undoer.errText !== "" ? reading.err(undoer.errText) : "the command could not be run.")
    }
    changed()
  }

  // --- what it draws --------------------------------------------------------------
  Rectangle {
    width: parent.width
    visible: mover.last !== null
    implicitHeight: bar.implicitHeight + Style.space(12)
    height: visible ? implicitHeight : 0
    radius: Style.cornerRadius
    color: Qt.rgba(mover.accent.r, mover.accent.g, mover.accent.b, 0.1)
    border.width: 1
    border.color: Qt.rgba(mover.accent.r, mover.accent.g, mover.accent.b, 0.5)
    Flow {
      id: bar
      x: Style.space(8)
      y: Style.space(6)
      width: parent.width - Style.space(16)
      spacing: Style.space(10)
      Text {
        width: Math.min(implicitWidth, bar.width)
        text: mover.last === null ? "" : mover.last.text
        textFormat: Text.PlainText
        wrapMode: Text.WordWrap
        color: mover.foreground
        font.family: mover.fontFamily
        font.pixelSize: Style.font.body
      }
      ActionButton {
        text: "Undo"
        accessibleName: "Undo the last change to who reads a note"
        bordered: true
        enabled: !mover.busy
        foreground: mover.foreground
        fontFamily: mover.fontFamily
        onClicked: mover.undoLast()
      }
    }
  }
  Text {
    width: parent.width
    visible: mover.said !== ""
    text: mover.said
    textFormat: Text.PlainText
    wrapMode: Text.WordWrap
    color: mover.foreground
    font.family: mover.fontFamily
    font.pixelSize: Style.font.caption
  }
  TextLink {
    readonly property string agent: mover.said !== "" && mover.saidOf !== null && mover.saidOf.text === mover.said
                                    ? mover.saidOf.agent : ""
    visible: agent !== ""
    text: agent === "" ? "" : "Open " + mover.label(agent) + "'s Notes tab ›"
    foreground: mover.foreground
    font.family: mover.fontFamily
    onActivated: mover.visit(agent)
  }
  Text {
    width: parent.width
    visible: mover.note !== ""
    text: mover.note
    textFormat: Text.PlainText
    wrapMode: Text.WordWrap
    color: mover.urgent
    font.family: mover.fontFamily
    font.pixelSize: Style.font.bodySmall
  }
  ToolConfirm {
    visible: mover.pending !== null
    title: mover.pending === null ? "" : mover.pending.title
    lines: mover.pending === null ? [] : mover.pending.lines
    warning: mover.pending === null ? "" : mover.pending.warning
    confirmText: mover.pending === null ? "" : mover.pending.confirmText
    foreground: mover.foreground
    fontFamily: mover.fontFamily
    onConfirmed: mover.transferNote(mover.pending)
    onCancelled: mover.pending = null
  }
  ToolConfirm {
    visible: mover.pendingCombine !== null
    title: mover.pendingCombine === null ? ""
           : "Combine " + mover.pendingCombine.names.length + " notes into " + mover.pendingCombine.into + "?"
    lines: mover.pendingCombine === null ? []
           : mover.pendingCombine.changes.map(function(c) { return { label: "Changed since", value: c } }).concat([
             { label: "Kept", value: mover.pendingCombine.into },
             { label: "Added under it", value: mover.pendingCombine.others.slice(0, 4).join(", ") +
                                               (mover.pendingCombine.others.length > 4 ? "," : ", each under its topic as a heading") }],
             // A few to a line: the card cuts a long value short.
             mover.pendingCombine.others.slice(4).map(function(n, i, all) {
               return i % 4 > 0 ? null : { label: "and", value: all.slice(i, i + 4).join(", ") +
                                                            (i + 4 < all.length ? "," : ", each under its topic as a heading") }
             }).filter(function(x) { return x !== null }), [
             { label: "Read by", value: mover.pendingCombine.readers },
             { label: "Afterwards", value: mover.afterwards(mover.pendingCombine) }])
    warning: mover.pendingCombine === null ? ""
             : (mover.pendingCombine.tainted ? "Part of it may contain text from web pages, so the combined note is marked so too. " : "") +
               (mover.pendingCombine.locked ? "Part of it is locked, so the combined note is locked too. " : "") +
               "This cannot be undone in one step."
    confirmText: "Combine"
    foreground: mover.foreground
    fontFamily: mover.fontFamily
    onConfirmed: mover.combineNotes(mover.pendingCombine)
    onCancelled: mover.pendingCombine = null
  }

  Process {
    id: runner
    property var job: null
    property string out: ""
    property string errText: ""
    property bool done: true
    onRunningChanged: if (!running) runCheck.restart()
    stdout: StdioCollector { onStreamFinished: runner.out = String(text).trim() }
    stderr: StdioCollector { onStreamFinished: runner.errText = String(text).trim() }
  }
  Timer { id: runCheck; interval: 200; onTriggered: mover.finish() }
  Process {
    id: combiner
    property var asked: null
    property string scope: ""
    property string out: ""
    property string errText: ""
    property bool done: true
    onRunningChanged: if (!running) combineCheck.restart()
    stdout: StdioCollector { onStreamFinished: combiner.out = String(text).trim() }
    stderr: StdioCollector { onStreamFinished: combiner.errText = String(text).trim() }
  }
  Timer { id: combineCheck; interval: 200; onTriggered: mover.combineDone() }
  Process {
    id: undoer
    property string scope: ""
    property string out: ""
    property string errText: ""
    property bool done: true
    onRunningChanged: if (!running) undoCheck.restart()
    stdout: StdioCollector { onStreamFinished: undoer.out = String(text).trim() }
    stderr: StdioCollector { onStreamFinished: undoer.errText = String(text).trim() }
  }
  Timer { id: undoCheck; interval: 200; onTriggered: mover.undone() }
}
