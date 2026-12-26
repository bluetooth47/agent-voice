.pragma library

// Text typed on the Personality tab that its file is not known to hold,
// by folder and file. A library, so it outlives the page: leaving the page,
// or closing the settings window, destroys the editors but not this. In
// memory only; a restart of the shell empties it.
var drafts = {}

function key(target, file) { return target + "\n" + file }
function get(target, file) { return drafts[key(target, file)] || null }
function set(target, file, text, base) { drafts[key(target, file)] = { text: text, base: base } }
function drop(target, file) { delete drafts[key(target, file)] }
