.pragma library

// Text typed on the Personality tab that its file is not known to hold,
// by folder and file. A library, so it outlives the page: leaving the page,
// or closing the settings window, destroys the editors but not this. In
// memory only; a restart of the shell empties it.
//
// `untried`: no save of this text has been refused, so it may still be
// saved when its editor goes (ui/PersonalityKeeper.qml).
var drafts = {}
// The one PersonalityKeeper, made under the overlay's AgentFolders.
var saver = null

function key(target, file) { return target + "\n" + file }
function get(target, file) { return drafts[key(target, file)] || null }
function set(target, file, text, base, untried) {
  drafts[key(target, file)] = { text: text, base: base, untried: untried }
}
function drop(target, file) { delete drafts[key(target, file)] }

// It is destroyed with the overlay while this library may stay.
function alive() { return !!saver && typeof saver.send === "function" }
function forget(dead) { if (saver === dead) saver = null }

// Made here, in a library, and not by the page: an object the page made would
// stop working with the page.
function keeper(folders) {
  if (!alive() && folders) {
    var made = Qt.createComponent("PersonalityKeeper.qml")
    saver = made.createObject(folders, { folders: folders })
  }
  return saver
}
