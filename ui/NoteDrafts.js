.pragma library
// Note text typed and not yet saved, kept for as long as the shell runs. A
// page is destroyed when another is opened and a tab follows whichever agent
// is chosen, so the editor's own box is not a place unsaved text can stay
// (ui/NoteEditor.qml). Keyed "home/name", or "new:home" before it has one.
var drafts = {}

function get(key) { return drafts[key] || null }
function put(key, draft) { drafts[key] = draft }
function drop(key) { delete drafts[key] }
function keys() { return Object.keys(drafts) }
