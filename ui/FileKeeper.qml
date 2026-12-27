import QtQuick
import "FileDrafts.js" as Drafts

// Saves what a FileEditor with keepDrafts could not before the page went.
// Made under the overlay's AgentFolders, so it outlives the page. It writes
// only through `folders.keep`, on the stamp the text was typed against, and
// lets the draft go only once the file is read back and holds it.
Item {
  id: keeper

  property var folders: null
  property var queue: []
  property var job: null

  Component.onDestruction: Drafts.forget(keeper)

  function waiting(target, file) {
    var all = keeper.job === null ? keeper.queue : keeper.queue.concat([keeper.job])
    return all.some(function(j) { return j.target === target && j.file === file })
  }
  function send(target, file, text, base) {
    if (base === "" || !keeper.folders) return
    keeper.queue = keeper.queue.concat([{ target: target, file: file, text: text, base: base }])
    next()
  }
  function next() {
    if (keeper.job !== null || keeper.queue.length === 0) return
    keeper.job = keeper.queue[0]
    keeper.queue = keeper.queue.slice(1)
    keeper.folders.keep(keeper.job.target, keeper.job.file, keeper.job.text, keeper.job.base)
    written.restart()
  }
  // `now` is the file's text as read after the write.
  function landed(job, now) {
    if (String(now).trim() !== job.text.trim()) return
    var d = Drafts.get(job.target, job.file)
    if (d !== null && d.text === job.text) Drafts.drop(job.target, job.file)
  }

  Timer {
    id: written
    interval: 200
    onTriggered: {
      if (keeper.folders.busy) { written.restart(); return }
      read.command = ["agentvoice", "agents", "show", keeper.job.target, "--json"]
      read.start()
    }
  }
  NoteRun {
    id: read
    onEnded: function(out, err) {
      var f = null
      try { f = (JSON.parse(out).files || {})[keeper.job.file] } catch (e) { f = null }
      if (f && f.exists === true) keeper.landed(keeper.job, f.full !== undefined ? f.full : f.text)
      keeper.job = null
      keeper.next()
    }
  }
}
