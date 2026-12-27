.pragma library

// Text typed in a FileEditor with keepDrafts that its file is not known to
// hold, by folder and file, with the stamp it was typed against. A library, so
// it outlives the page. In memory only; a restart of the shell empties it.
var drafts = {}

function key(target, file) { return target + "\n" + file }
function get(target, file) { return drafts[key(target, file)] || null }
function set(target, file, text, base) { drafts[key(target, file)] = { text: text, base: base } }
function drop(target, file) { delete drafts[key(target, file)] }
