.pragma library
// What is known about each note being written: one object per note, a draft,
// which outlives the box it is typed in. A page is destroyed when another is
// opened and a tab follows whichever agent is chosen, so the box is not a
// place unsaved text can stay (ui/NoteEditor.qml).
//
// Every rule about typed text is here, and is a comparison of these fields
// rather than a flag somebody has to remember to set:
//
//   home, name, creating   the one note it is for. Only an answer about this
//                          very note changes them, never a name that matches.
//   text                   what is in the box now
//   disk                   {text, rev, readers}: the note as this person last
//                          saw it, or null. Every write is based on it.
//   sent                   {name, text, readers} of a write whose answer is awaited
//   lost                   the same, of a write after which nobody knows what
//                          the disk holds: no answer, or refused as changed
//   again                  save once more when that answer is in
//   tried                  the text the last save was asked for
//   theirs                 {name, text, rev, readers} on disk, not what was
//                          seen: only Keep mine writes over it
//   gone                   the note is not where it was
//   stale                  a listing said it changed since it was seen
//   why                    what the last refusal said
//   id                     its own number: two may be for one name
//   via                    the agent whose tab it was typed on
//   turn                   how many writes began or ended: a read that began
//                          under another turn says nothing about this one
//
// A draft is listed while it is unsaved or being written, and no longer.
// Memory only: a restart of the shell empties it.
var list = []
var LIMIT = 20000
var made = 0

function make(home, name, creating, via) {
  return { home: home, name: name, creating: creating, text: "", disk: null, sent: null, lost: null,
           again: false, tried: null, theirs: null, gone: false, stale: false, why: "", id: ++made, via: via, turn: 0 }
}
// Two texts the box cannot tell apart: it reads a no-break space back as a
// space and every kind of line end as one.
function same(a, b) {
  var plain = function(t) {
    return String(t).replace(/\r\n?|[\u2028\u2029]/g, "\n").replace(/\u00a0/g, " ")
  }
  return plain(a) === plain(b)
}
function sameNote(a, b) {
  return a.rev === b.rev && same(a.text, b.text) && JSON.stringify(a.readers) === JSON.stringify(b.readers)
}
// Typed, and not known to be on disk or on its way there. Typing back to what was
// seen is no change only while that is still what the disk holds.
function unsaved(d) {
  if (d.sent !== null) return !same(d.text, d.sent.text)
  if (d.lost !== null || d.theirs !== null || d.gone || d.stale) return true
  if (d.creating) return d.text.trim() !== "" || d.name !== ""
  return d.disk === null ? d.text !== "" : !same(d.text, d.disk.text)
}
// A new note with only a name has nothing to save yet.
function untried(d) { return unsaved(d) && d.tried !== d.text && !(d.creating && d.text.trim() === "") }
// List it or let it go. True when that changed the list.
function keep(d) {
  var at = list.indexOf(d), wanted = unsaved(d) || d.sent !== null || d.again
  if (!wanted) d.tried = null            // the same words typed again are a new edit
  if (wanted === (at >= 0)) return false
  if (wanted) list.push(d); else list.splice(at, 1)
  return true
}
function discard(d) {
  var at = list.indexOf(d)
  if (at >= 0) list.splice(at, 1)
}
// `other`: not this one. `id`: that one, where it is still for this note.
function find(home, name, other, id) {
  var all = list.filter(function(d) { return !d.creating && d.home === home && d.name === name && d !== other })
  return all.filter(function(d) { return d.id === id })[0] || all[0] || null
}
function findNew(home) { return list.filter(function(d) { return d.creating && d.home === home })[0] || null }
// The new note's name was typed over. A note made under the old one, if one
// was, is not this one.
function rename(d, name) {
  if (d.name === name) return
  d.name = name
  d.tried = null; d.theirs = null; d.lost = null
  d.turn++
}

// "" or why it cannot be sent as it is.
function refusal(d) {
  if (d.name === "") return "Give the note a name first, then Save."
  if (!/^[a-z0-9][a-z0-9-]{0,47}$/.test(d.name))
    return "A note's name is 1 to 48 characters of a–z, 0–9 and -, starting with a letter or digit."
  var n = Array.from(d.text).length
  if (n > LIMIT) return "Not saved: " + n + " characters, and a note holds at most " + LIMIT + "."
  return ""
}
// Typed back to what is on disk before the save that waited was sent: there is
// nothing left to write, and writing it would mark the text as the person's.
function calledOff(d) {
  if (!d.again || d.sent !== null || unsaved(d)) return false
  d.again = false
  keep(d)
  return true
}
// `readers`: who a new note is made for, or null.
function send(d, readers) {
  d.again = false; d.why = ""
  d.tried = d.text
  d.sent = { name: d.name, text: d.text, readers: readers }
  d.turn++
  keep(d)
}
// The disk holds what was sent, whatever has been typed since.
function landed(d, rev, readers) {
  var was = d.disk
  if (d.creating) { d.creating = false; d.name = d.sent.name }
  d.disk = { text: d.sent.text, rev: rev, readers: readers !== undefined ? readers : was ? was.readers : null }
  d.sent = null; d.lost = null; d.theirs = null; d.gone = false; d.stale = false
  d.turn++
  if (!unsaved(d)) d.again = false       // typed back to what was sent
  keep(d)
}
// `unknown`: no answer, so it may have landed all the same; or the note is not
// what was seen any more.
function failed(d, unknown, why) {
  if (unknown) d.lost = d.sent
  d.why = why
  d.sent = null; d.again = false
  d.turn++
  keep(d)
}
// A read of its note (or, for a new one, of a note of the name it was given).
// Says what to do: "" nothing, "show" the box takes it, "theirs" it is not
// what was seen and there is typed text, so the person has to choose.
function learn(d, got) {
  if (d.sent !== null) return ""         // the answer to the write says more
  var lost = d.lost, dirty = unsaved(d)
  d.gone = false; d.stale = false
  if (d.creating) {
    if (lost !== null && lost.name === got.name && d.name === got.name && same(lost.text, got.text)) {
      // It was made. Typed on since, for the readers it was made for: any
      // others are told of before they are sent it.
      var known = same(d.text, got.text) || JSON.stringify(lost.readers) === JSON.stringify(got.readers)
      d.creating = false; d.lost = null
      d.disk = known ? got : { text: lost.text, rev: got.rev, readers: lost.readers }
      d.theirs = known ? null : got
      keep(d)
      return known ? "" : "theirs"
    }
    d.theirs = got
    return "theirs"
  }
  if (d.disk !== null && sameNote(d.disk, got)) {
    d.theirs = null; d.lost = null
    keep(d)
    return ""
  }
  var ours = lost !== null && d.disk !== null && got.rev === d.disk.rev + 1 && same(lost.text, got.text) &&
             JSON.stringify(d.disk.readers) === JSON.stringify(got.readers)
  if (ours || (d.disk !== null && same(d.text, got.text))) {
    d.disk = got; d.lost = null; d.theirs = null
    keep(d)
    return ""
  }
  if (!dirty) {
    d.disk = got; d.text = got.text; d.theirs = null; d.tried = null
    return "show"
  }
  d.theirs = got; d.lost = null
  return "theirs"
}
// Keep mine: theirs has been told of, so it is what the next write is based on.
function takeOver(d) {
  d.creating = false; d.name = d.theirs.name
  d.disk = d.theirs; d.theirs = null; d.lost = null; d.gone = false; d.stale = false
  d.turn++
}
// Theirs instead: what was typed goes.
function giveUp(d) {
  takeOver(d)
  d.text = d.disk.text; d.tried = null; d.why = ""
  keep(d)
}
// Its note is gone: the text becomes a new note's.
function asNew(d, home) {
  d.home = home; d.name = ""; d.creating = true
  d.disk = null; d.theirs = null; d.lost = null; d.gone = false; d.stale = false
  d.turn++
  keep(d)
}
// Changed here, by the person, to be kept in another folder: this very note.
function moved(d, home) { d.home = home; d.turn++ }
// The editor is going, and a write under way with it.
function abandon() { list.slice().forEach(function(d) { d.again = false; if (d.sent !== null) failed(d, true, ""); else keep(d) }) }
