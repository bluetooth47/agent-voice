import QtQuick
import Quickshell.Io
import "PersonalityDrafts.js" as Drafts

// Saves what the Personality tab's editors could not, because the page was
// destroyed under them: a box left with text in it, or a write still running
// (which dies with its editor). Made under the overlay's AgentFolders, so it
// outlives the page. It writes only through `folders.keep`, on the stamp the
// text was typed against, and drops a draft only once the file is seen to
// hold it.
Item {
  id: keeper

  property var folders: null
  property var queue: []
  property var job: null

  Component.onDestruction: Drafts.forget(keeper)

  function same(a, target, file, text) {
    return a !== null && a.target === target && a.file === file && a.text === text
  }
  function waiting(target, file) {
    var all = keeper.job === null ? keeper.queue : keeper.queue.concat([keeper.job])
    for (var i = 0; i < all.length; i++)
      if (all[i].target === target && all[i].file === file) return true
    return false
  }
  function send(target, file, text, base) {
    if (same(keeper.job, target, file, text)) return
    for (var i = 0; i < keeper.queue.length; i++)
      if (same(keeper.queue[i], target, file, text)) return
    keeper.queue = keeper.queue.concat([{ target: target, file: file, text: text,
                                          base: base, sent: false }])
    next()
  }
  function next() {
    if (keeper.job !== null || keeper.queue.length === 0) return
    keeper.job = keeper.queue[0]
    keeper.queue = keeper.queue.slice(1)
    read()
  }
  function read() {
    show.out = ""
    show.command = ["agentvoice", "agents", "show", keeper.job.target, "--json"]
    show.running = true
  }
  // Read first: the write that died may already have landed, and writing
  // again would then report a conflict that is none.
  function judge() {
    var j = keeper.job
    var f = null
    try { f = (JSON.parse(show.out).files || {})[j.file] } catch (e) { }
    if (f && f.exists === true && String(f.full !== undefined ? f.full : f.text).trim() === j.text) {
      var d = Drafts.get(j.target, j.file)
      if (d !== null && d.text === j.text) Drafts.drop(j.target, j.file)
    } else if (!j.sent && keeper.folders && j.base !== "" && wanted(j)) {
      j.sent = true
      keeper.folders.keep(j.target, j.file, j.text, j.base)
      written.restart()
      return
    }
    keeper.job = null
    next()
  }

  // Not discarded, or typed over, since it was handed here.
  function wanted(j) {
    var d = Drafts.get(j.target, j.file)
    return d !== null && d.text === j.text
  }

  Process {
    id: show
    property string out: ""
    stdout: StdioCollector { onStreamFinished: show.out = String(text) }
    onRunningChanged: if (!running) settle.restart()
  }
  Timer { id: settle; interval: 200; onTriggered: keeper.judge() }
  Timer {
    id: written
    interval: 200
    onTriggered: if (keeper.folders.busy) written.restart(); else keeper.read()
  }
}
