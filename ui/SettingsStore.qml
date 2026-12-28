import QtQuick
import Quickshell
import Quickshell.Io

// One copy of this widget's settings, for every control that shows or
// changes one.
//
// Why it exists: every control used to write through `omarchy bar set` and
// then wait for shell.json to come back through jq before it showed the new
// value. In between it showed the *old* one -- a slider released at 10000
// sat at 5000 for the whole round trip (bench/preview `knob` measured it),
// and a toggle flicked back before flicking forward. Here a change shows at
// once (`pending`), the write goes out, and the pending value is dropped only
// when shell.json agrees with it -- or, if it never does, when the write is
// given up on, which puts the real value back and says why in `error`.
//
// Writes go out one at a time, in the order they were made. `omarchy bar set`
// is applied by the shell over IPC, so two at once do not corrupt anything,
// but two writes of the *same* key started together can land in either order
// and leave the older value saved. A queue makes the last change the one
// that sticks. A key changed again before its write has started only sends
// the newest value.
//
// Some settings give an agent power: a level, a link, a tool, an approval.
// Anything can write shell.json, so the daemon counts a change to one of those
// only when it was made here (hold.py, "hold and show"). Each such write is
// announced to it first, by `agentvoice app confirm`, with what the person was
// looking at (`was`) and what will be written: only what differs is theirs. So
// `was` is taken when the change is made, never when its turn comes: the file
// may have been read again in between, with somebody else's change in it.
//
// Approving an application agent is not read out of what differs: it is said.
// The Approve button passes the agent's id as `approve`, and that alone makes
// an approval (hold._approvals_changed). No other write may pass it.
//
// Usage:
//   SettingsStore { id: store; defaults: manifest.barWidget.defaults }
//   Toggle { checked: store.get("hud", true); onClicked: store.set("hud", !checked) }
//
// Bindings that call get() re-evaluate when anything changes, because get()
// reads `view`, which is replaced (not mutated) on every change.
Item {
  id: store
  visible: false

  property string widgetId: "duaneoca.agentvoice"
  // The manifest's barWidget.defaults, for isDefault() and reset(). Optional.
  property var defaults: ({})
  // How long a finished write may go unconfirmed by shell.json before the
  // control is put back. The shell applies a set in well under a second; this
  // is for a write that "succeeded" and changed nothing.
  property int confirmTimeoutMs: 4000

  // What shell.json holds for this widget, as last read.
  property var cfg: ({})
  // key -> value, for changes made here that shell.json has not shown yet.
  property var pending: ({})
  // cfg with pending laid over it. Read through get().
  property var view: ({})
  // The last write that failed, in words; empty when there is nothing to say.
  // Cleared by the next successful write.
  property string error: ""
  readonly property bool busy: writer.running || announcer.running || queue.length > 0
  // What the daemon holds until it is confirmed (held_settings.GUARDED, which a
  // test holds this equal to).
  readonly property var guarded: ["voiceAgents", "permissions", "crewLinks", "crewQuarantine",
      "mainTools", "sharedTools", "mainSkillsOff", "communalOff", "appAgentApprovals", "neverTouch",
      "desktopTools", "browserTools", "omarchySkill", "agentvoiceSkill", "projectDir", "endpointUrl",
      "endpointIsAgent", "mainExtraArgs", "mainChatSearch", "mainNotesWrite", "mainCollaboration",
      "mainAcceptsWork"]
  // How long the daemon may take to answer an announcement. Writes go one at a
  // time, so one that never came would stop every setting from saving.
  property int announceTimeoutMs: 5000
  // A guarded change was saved while Agent Voice was off, so what of it gives
  // an agent more waits to be confirmed. Emitted with its key.
  signal waits(string key)
  property bool loaded: false
  // The last read got nothing out of the file. What was read before stays.
  property bool unreadable: false
  // Why a list or a map cannot be changed now, or "". Both are written whole,
  // from what was read, so one written over a file not read yet, or not
  // readable, would drop everything that was in it.
  readonly property string unread: !loaded ? "the settings have not been read yet"
                                   : unreadable ? "the settings file cannot be read" : ""
  // The widget is on a bar: shell.json lays it out somewhere. The tour
  // hands its bar, popup and readout stops to it only then.
  readonly property bool onBar: loaded && !!cfg && cfg.id === widgetId

  signal saved(string key)
  signal failed(string key, string message)

  readonly property string configPath:
      (Quickshell.env("XDG_CONFIG_HOME") || ((Quickshell.env("HOME") || "") + "/.config"))
      + "/omarchy/shell.json"

  function get(key, fallback) {
    var v = view[key]
    return v === undefined || v === null ? fallback : v
  }

  function isDefault(key) {
    if (!defaults || defaults[key] === undefined) return true
    return same(get(key, defaults[key]), defaults[key])
  }

  function reset(key) {
    if (defaults && defaults[key] !== undefined) set(key, defaults[key])
  }

  // `fromFile`: what is written came out of a file (an agent put back from the
  // trash), which is not the person's own choosing: what gives more waits.
  // `approve`: the ids of the application agents whose Approve button made
  // this write, and nothing else ever.
  function set(key, value, fromFile, approve) {
    if (unread !== "" && value !== null && typeof value === "object") {
      var why = "Could not save " + key + ": " + unread + "."
      error = why
      Qt.callLater(function() { store.failed(key, why) })
      return
    }
    var was = view[key] === undefined ? null : view[key]
    var p = Object.assign({}, pending)
    p[key] = value
    pending = p
    if (waiting[key] !== undefined) {
      var w = Object.assign({}, waiting)
      delete w[key]
      waiting = w
    }
    rebuild()
    // Collapse onto a queued write of the same key that has not started.
    var q = queue.slice()
    for (var i = 0; i < q.length; i++) {
      if (q[i].key === key) {
        q[i] = { key: key, value: value, was: q[i].was, file: q[i].file || fromFile === true,
                 approve: approved(q[i].approve, approve) }
        queue = q
        return
      }
    }
    q.push({ key: key, value: value, was: was, file: fromFile === true, approve: approved([], approve) })
    queue = q
    pump()
  }

  // The ids of two writes joined into one, each once.
  function approved(a, b) {
    var out = []
    ;[a, b].forEach(function(list) {
      (Array.isArray(list) ? list : []).forEach(function(id) {
        if (typeof id === "string" && out.indexOf(id) < 0) out.push(id)
      })
    })
    return out
  }

  // A change while the file is being read is read after it.
  property bool again: false
  function reload() {
    if (reader.running) { again = true; return }
    again = false
    reader.answered = false
    reader.why = ""
    reader.code = -1
    reader.running = true
  }

  // --- internals --------------------------------------------------------------

  property var queue: []
  property var inFlight: null
  // key -> time its write finished, for the confirmation deadline.
  property var waiting: ({})

  function same(a, b) {
    return JSON.stringify(a) === JSON.stringify(b)
  }

  function rebuild() {
    view = Object.assign({}, cfg, pending)
  }

  // A write has stopped and its result is about to be read: the next one would
  // write its own over it, and a value that was saved would be dropped as failed.
  property bool ending: false
  function pump() {
    if (writer.running || announcer.running || ending || inFlight !== null || queue.length === 0) return
    var q = queue.slice()
    inFlight = q.shift()
    queue = q
    if (guarded.indexOf(inFlight.key) >= 0) announce()
    else write()
  }

  // `inFlight` is set from here until the write has ended, so whoever asks
  // whether a change is still unsent is told so while it is announced too.
  function announce() {
    announcer.out = ""
    announcer.code = -1
    announcer.job = inFlight
    var say = { op: "about-to", key: inFlight.key, was: inFlight.was, now: inFlight.value }
    if (inFlight.file) say.file = true
    // Out of a file nothing is approved: the two are never said together. An
    // agent whose entry a later, joined write left out is not named either.
    else if (inFlight.key === "appAgentApprovals" && inFlight.approve.length > 0) {
      var there = (Array.isArray(inFlight.value) ? inFlight.value : []).map(function(e) { return e ? e.id : null })
      var ids = inFlight.approve.filter(function(id) { return there.indexOf(id) >= 0 })
      if (ids.length > 0) say.approve = ids
    }
    announcer.line = JSON.stringify(say) + "\n"
    announcer.running = true
    announceLimit.restart()
  }
  // `j` is the write it answers: a late answer is not the next one's.
  function announced(text, code, j) {
    if (j === null || inFlight !== j || writer.running) return
    announceLimit.stop()
    announcer.job = null
    var d = null
    try { d = JSON.parse(String(text).trim().split("\n").pop()) } catch (e) { d = null }
    // With Agent Voice off nobody can take the announcement. It is saved all the
    // same, or nothing could be renamed then; what gives more waits.
    var off = d !== null && d.ok === false && d.code === "off"
    if (off || (d !== null && d.ok === true && code === 0)) {
      write()
      if (off) waits(j.key)
      return
    }
    inFlight = null
    var why = d !== null && d.ok === false && typeof d.why === "string" && d.why !== "" ? d.why
              : "Agent Voice did not answer."
    var msg = "Could not save " + j.key + ": " + why
    // Only if nothing newer for this key is waiting to go.
    if (!queue.some(function(e) { return e.key === j.key })) drop(j.key)
    error = msg
    failed(j.key, msg)
    reload()
    pump()
  }

  function write() {
    writer.code = -1
    writer.command = ["omarchy", "bar", "set", widgetId, inFlight.key,
                      JSON.stringify(inFlight.value), "--json"]
    writer.running = true
  }

  function drop(key) {
    if (pending[key] === undefined) return
    var p = Object.assign({}, pending)
    delete p[key]
    pending = p
    var w = Object.assign({}, waiting)
    delete w[key]
    waiting = w
    rebuild()
  }

  function settle() {
    // A pending value shell.json now agrees with is done.
    var now = Date.now()
    for (var key in pending) {
      if (same(cfg[key], pending[key])) {
        drop(key)
        saved(key)
      } else if (waiting[key] !== undefined && now - waiting[key] > confirmTimeoutMs) {
        var msg = "Could not save " + key + ": the setting did not change."
        drop(key)
        error = msg
        failed(key, msg)
      }
    }
  }

  Timer {
    id: announceLimit
    interval: store.announceTimeoutMs
    onTriggered: { var j = announcer.job; announcer.running = false; store.announced("", -1, j) }
  }
  Process {
    id: announcer
    property string line: ""
    property string out: ""
    property int code: -1
    property var job: null
    command: ["agentvoice", "app", "confirm"]
    // Held open while the daemon checks it is this shell's own (cards.Verifier).
    stdinEnabled: true
    onStarted: { write(announcer.line); announcer.line = "" }
    onExited: function(code) { announcer.code = code }
    onRunningChanged: if (!running) {
      var j = announcer.job
      Qt.callLater(function() { store.announced(announcer.out, announcer.code, j) })
    }
    stdout: StdioCollector { onStreamFinished: announcer.out = String(text) }
  }

  Process {
    id: writer
    property string errText: ""
    // -1 until it exits; still -1 afterwards means it never started.
    property int code: -1
    onExited: function(exitCode) { writer.code = exitCode }
    stderr: StdioCollector { onStreamFinished: writer.errText = String(text).trim() }
    // `running` going false, not onExited: a write that never started (no
    // `omarchy` on PATH) emits no exit, and would hold the queue for good.
    onRunningChanged: {
      if (running || !store.inFlight) return
      var done = store.inFlight
      store.inFlight = null
      store.ending = true
      Qt.callLater(function() {
        store.ending = false
        if (writer.code !== 0) {
          var msg = "Could not save " + done.key + ": "
                    + (writer.code === -1 ? "omarchy could not be run"
                       : (writer.errText || "omarchy bar set failed"))
          // Only if nothing newer for this key is waiting to go.
          var newer = store.queue.some(function(e) { return e.key === done.key })
          if (!newer) store.drop(done.key)
          store.error = msg
          store.failed(done.key, msg)
        } else {
          store.error = ""
          var w = Object.assign({}, store.waiting)
          w[done.key] = Date.now()
          store.waiting = w
          confirmTimer.restart()
        }
        writer.errText = ""
        store.reload()
        store.pump()
      })
    }
  }

  // Checks unconfirmed writes against their deadline. shell.json changing is
  // what normally settles them; this is the backstop for when it does not.
  Timer {
    id: confirmTimer
    interval: store.confirmTimeoutMs + 100
    onTriggered: { store.reload(); Qt.callLater(store.settle) }
  }

  Process {
    id: reader
    command: ["jq", "-c",
              "[.bar.layout[]?[]? | select(.id==$id)][0] // {}",
              "--arg", "id", store.widgetId, store.configPath]
    stdout: StdioCollector {
      onStreamFinished: {
        // jq prints at least {} for a file it could read, and nothing for
        // one it could not.
        var parsed = null
        try { parsed = JSON.parse(String(text)) } catch (e) { parsed = null }
        if (parsed === null) return
        reader.answered = true
        store.took(parsed)
      }
    }
    property bool answered: false
    property int code: -1
    onExited: function(exitCode) { reader.code = exitCode }
    property string why: ""
    stderr: StdioCollector { onStreamFinished: reader.why = String(text) }
    // Its streams are in a moment after it stops.
    onRunningChanged: if (!running) readEnd.restart()
  }
  Timer {
    id: readEnd
    interval: 200
    onTriggered: {
      if (reader.running) return
      // No file, or an empty one where nothing was read before: nothing in it
      // can be lost. Empty after that may be one being written.
      if (!reader.answered && (reader.why.indexOf("No such file") >= 0 ||
                               (reader.code === 0 && Object.keys(store.cfg).length === 0))) store.took({})
      else if (!reader.answered) { store.unreadable = true; store.loaded = true; store.rebuild(); store.settle() }
      if (store.again) store.reload()
    }
  }
  function took(parsed) {
    store.cfg = parsed
    store.unreadable = false
    store.loaded = true
    store.rebuild()
    store.settle()
  }

  // shell.json changes from more than one place -- this screen, the panel,
  // `omarchy bar set`, an editor -- and every one of them has to show here.
  FileView {
    path: store.configPath
    watchChanges: true
    printErrors: false
    onFileChanged: store.reload()
  }

  Component.onCompleted: reload()
}
