.pragma library
// What the parts of an application agent's settings page know about values:
// which ones can be drawn, and how a typed one is tidied before it is sent.
// Agent Voice judges every value again (daemon/appsettings.py); this only
// decides what to draw and says early what cannot be right.

// Every part this page draws. daemon/appsettings.py KNOWN_PARTS is the same
// list (tests/test_app_parts.py).
var KINDS = ["switch", "choice", "menu", "slider", "number", "path-list", "folder", "text", "text-list", "note-list",
             "time-range", "schedule", "table", "status", "button", "job-list", "info", "picture"]
// The ones with nothing saved.
var BARE = ["status", "button", "job-list", "info", "picture"]
var DAYS = [["mon", "Mon"], ["tue", "Tue"], ["wed", "Wed"], ["thu", "Thu"], ["fri", "Fri"], ["sat", "Sat"], ["sun", "Sun"]]

function isList(v) { return v !== null && typeof v === "object" && typeof v.length === "number" }
function list(v) { return Array.isArray(v) ? v : (isList(v) ? Array.prototype.slice.call(v) : []) }
function plain(v) { return typeof v === "string" ? v : "" }
function whole(v) { return typeof v === "number" && isFinite(v) && Math.floor(v) === v }
function texts(v) { return isList(v) && list(v).every(function(x) { return typeof x === "string" }) }
function same(a, b) { return JSON.stringify(a) === JSON.stringify(b) }
function time(v) { return typeof v === "string" && /^([01][0-9]|2[0-3]):[0-5][0-9]$/.test(v) }

function bare(def) { return BARE.indexOf(def.part) >= 0 }

function named(v) {
  return list(v).length > 0 && list(v).every(function(o) { return o && typeof o === "object" && typeof o.id === "string" && typeof o.label === "string" })
}
// Whether this page can draw the part at all.
function drawable(def) {
  if (!def || typeof def !== "object" || KINDS.indexOf(def.part) < 0) return false
  if (def.part === "choice") return named(def.options)
  if (def.part === "menu") return def.from !== undefined ? ["monitors", "note-places"].indexOf(def.from) >= 0 : named(def.options)
  if (def.part === "slider" || def.part === "number") return whole(def.min) && whole(def.max) && def.min < def.max
  if (def.part === "table") return named(def.columns)
  return true
}
// Whether a value is of the kind its part shows.
function fits(def, v) {
  switch (def.part) {
  case "switch": return typeof v === "boolean"
  case "choice": return list(def.options).some(function(o) { return o.id === v })
  case "menu": return def.from !== undefined ? typeof v === "string" && v !== "" : list(def.options).some(function(o) { return o.id === v })
  case "slider": case "number": return whole(v) && v >= def.min && v <= def.max
  case "path-list": case "text-list": case "note-list": return texts(v)
  case "folder": case "text": return typeof v === "string"
  case "time-range": return isList(v) && v.length === 2 && time(v[0]) && time(v[1])
  case "schedule": return v !== null && typeof v === "object" && texts(v.days) && time(v.at)
                          && list(v.days).every(function(d) { return DAYS.some(function(x) { return x[0] === d }) })
  case "table": return isList(v) && list(v).every(function(r) { return texts(r) && r.length === list(def.columns).length })
  }
  return false
}
// What a value that cannot be drawn says, short.
function raw(v) {
  var t = v === undefined ? "nothing" : JSON.stringify(v)
  return t.length > 120 ? t.slice(0, 119) + "…" : t
}

// Typed text, tidied: { value } or { why }.
function oneLine(text, max) {
  var t = String(text).replace(/[\u0000-\u001f\u007f-\u009f\u2028\u2029]+/g, " ").trim()
  if (t.length > max) return { why: "That is too long: at most " + max + " characters." }
  return { value: t }
}
function tidyPath(text) {
  var t = String(text).replace(/[\u0000-\u001f\u007f-\u009f\u2028\u2029]+/g, " ").trim()
  if (t === "") return { why: "Type a file or folder, such as ~/Documents." }
  if (t !== "~" && t.indexOf("~/") !== 0 && t[0] !== "/") return { why: "Start it with ~/ or /, such as ~/Documents." }
  if (t.split("/").indexOf("..") >= 0) return { why: "Write out where it is, without .." }
  t = t.replace(/\/(\.?\/)+/g, "/").replace(/\/\.$/, "").replace(/\/+$/, "")
  if (t === "") return { why: "Pick a folder; the whole disk can't be named here." }
  if (t.length > 512) return { why: "That is too long: at most 512 characters." }
  return { value: t }
}
// "7", "7:05", "0705" and "07:05".
function tidyTime(text) {
  var m = /^\s*([0-9]{1,2})(?:[:. ]?([0-9]{2}))?\s*$/.exec(String(text))
  var v = m ? ("0" + m[1]).slice(-2) + ":" + (m[2] || "00") : ""
  return time(v) ? { value: v } : { why: "Type a time from 00:00 to 23:59, such as 07:30." }
}
function tidyNumber(text, min, max) {
  var t = String(text).trim()
  var v = /^-?[0-9]{1,7}$/.test(t) ? parseInt(t, 10) : NaN
  return v >= min && v <= max ? { value: v } : { why: "Type a whole number from " + min + " to " + max + "." }
}

// The file's own words are for when all is well. While it is busy or in trouble
// they could be untrue ("Up to date"), so they never stand then.
function statusLabel(now, label) {
  return now.label !== "" ? now.label : now.busy ? "Working on it" : now.problem !== "" ? "Needs a look" : label
}

// A file as an address for an Image: every other character in it stays a name.
function fileUrl(path) { return "file://" + String(path).split("/").map(encodeURIComponent).join("/") }
function drawableFile(path) { return /^\/.*\.(png|jpe?g|webp)$/i.test(String(path)) }

// "2 h 10 min"
function span(seconds) {
  var m = Math.floor(seconds / 60)
  if (!(m >= 1)) return "less than a minute"
  if (m < 60) return m + " min"
  var h = Math.floor(m / 60)
  if (h < 24) return h + " h" + (m % 60 > 0 ? " " + (m % 60) + " min" : "")
  var d = Math.floor(h / 24)
  return d + (d === 1 ? " day" : " days") + (h % 24 > 0 ? " " + (h % 24) + " h" : "")
}
