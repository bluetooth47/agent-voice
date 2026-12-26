.pragma library

// The settings window's size and text size, as numbers: what may be stored,
// and what a stored size comes to on the screen there is. Settings.qml keeps
// them (window.json) and draws with them; nothing else reads or writes them.
//
// Sizes are window pixels, the way they are dragged, never multiplied by the
// text size. 0 by 0 is "never resized": the page's own size.

var TEXT_MIN = 80, TEXT_MAX = 220, TEXT_STEP = 10, TEXT_NORMAL = 100
// The smallest window that can be dragged. A smaller screen still wins.
var MIN_WIDTH = 560, MIN_HEIGHT = 420

function number(v) { return typeof v === "number" && isFinite(v) }

function text(percent) {
  if (!number(percent)) return TEXT_NORMAL
  return Math.max(TEXT_MIN, Math.min(TEXT_MAX, Math.round(percent / TEXT_STEP) * TEXT_STEP))
}

// `want` between the floor and the room there is; the room wins.
function fit(want, floor, room) { return Math.max(0, Math.min(Math.max(want, floor), room)) }

// One side after it is moved `by` from what is drawn. `kept` is what is stored
// for it (0: nothing yet), which may be more than this screen has room for: a
// side that was not moved, or only pushed against the screen, keeps it, so a
// small screen never costs the large one its size.
function side(kept, drawn, by, floor, room) {
  if (by === 0) return kept > 0 ? kept : Math.round(drawn)
  var next = Math.round(fit(drawn + by, floor, room))
  return next >= Math.round(room) && kept > next ? kept : next
}

// The file, or what is usable of it: a damaged size is no size, a damaged
// text size is the normal one, and neither takes the other with it.
function parse(raw) {
  var out = { width: 0, height: 0, text: TEXT_NORMAL }
  if (typeof raw !== "string" || raw.length > 4096) return out
  var d
  try { d = JSON.parse(raw) } catch (e) { return out }
  if (!d || typeof d !== "object" || Array.isArray(d)) return out
  out.text = text(d.text)
  function sound(v) { return number(v) && v >= 1 && v <= 100000 }
  if (sound(d.width) && sound(d.height)) {
    out.width = Math.round(d.width)
    out.height = Math.round(d.height)
  }
  return out
}

function stringify(width, height, percent) {
  var d = { version: 1 }
  if (width > 0 && height > 0) { d.width = width; d.height = height }
  d.text = percent
  return JSON.stringify(d) + "\n"
}
