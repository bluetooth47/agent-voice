.pragma library

// Text typed in a FileEditor with keepDrafts that its file is not known to
// hold, by folder and file, with the stamp it was typed against. A library, so
// it outlives the page. In memory only; a restart of the shell empties it.
var drafts = {}

function key(target, file) { return target + "\n" + file }
function get(target, file) { return drafts[key(target, file)] || null }
function set(target, file, text, base) { drafts[key(target, file)] = { text: text, base: base } }
function drop(target, file) { delete drafts[key(target, file)] }

// The one FileKeeper, made under `owner` (the overlay's AgentFolders), here in
// a library so it does not stop working with the page that asked for it.
var saver = null
function alive() { return !!saver && typeof saver.send === "function" }
function forget(dead) { if (saver === dead) saver = null }
function keeper(owner) {
  if (!alive() && owner)
    saver = Qt.createComponent("FileKeeper.qml").createObject(owner, { folders: owner })
  return saver
}
function pending(target, file) { return alive() && saver.waiting(target, file) }
