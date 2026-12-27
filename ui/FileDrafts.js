.pragma library

// Text typed in a FileEditor with keepDrafts that its file is not known to
// hold, by folder and file, with the stamp it was typed against and the one an
// earlier text of it was on its way to (`sent`, or ""). A library, so it
// outlives the page. In memory only; a restart of the shell empties it.
var drafts = {}

function key(target, file) { return target + "\n" + file }
function get(target, file) { return drafts[key(target, file)] || null }
function set(target, file, text, base, sent) { drafts[key(target, file)] = { text: text, base: base, sent: sent || "" } }
function sending(target, file, text) {
  var d = get(target, file)
  if (d !== null) d.sent = stampOf(text)
}
function drop(target, file) { delete drafts[key(target, file)] }

// The stamp a file holding exactly `text` has (agentfs._stamp_from): the only
// way to know that it landed, because a read hands the text back cleaned, its
// leading comments and tabs gone. "" for text that cannot be written.
function stampOf(text) {
  var bytes
  try { bytes = unescape(encodeURIComponent(text)) } catch (e) { return "" }
  return sha256(bytes).slice(0, 16) + "-" + bytes.length
}
function sha256(bytes) {
  var K = [], H = [], n = 2, i, j
  // The first 32 bits of the fractions of the primes' cube and square roots.
  for (; K.length < 64; n++) {
    var prime = true
    for (j = 2; j * j <= n; j++) if (n % j === 0) { prime = false; break }
    if (!prime) continue
    if (H.length < 8) H.push((Math.pow(n, 1 / 2) % 1) * 4294967296 | 0)
    K.push((Math.pow(n, 1 / 3) % 1) * 4294967296 | 0)
  }
  var w = []
  for (i = 0; i < bytes.length; i++) w[i >> 2] |= bytes.charCodeAt(i) << (24 - i % 4 * 8)
  w[i >> 2] |= 128 << (24 - i % 4 * 8)
  var last = ((bytes.length + 8 >> 6) << 4) + 15
  w[last] = bytes.length * 8
  var rot = function(x, r) { return x >>> r | x << (32 - r) }
  for (var at = 0; at <= last; at += 16) {
    var x = [], h = H.slice()
    for (i = 0; i < 64; i++) {
      if (i < 16) x[i] = w[at + i] | 0
      else {
        var a = x[i - 15], b = x[i - 2]
        x[i] = (x[i - 16] + x[i - 7] + (rot(a, 7) ^ rot(a, 18) ^ a >>> 3) + (rot(b, 17) ^ rot(b, 19) ^ b >>> 10)) | 0
      }
      var t = (h[7] + (rot(h[4], 6) ^ rot(h[4], 11) ^ rot(h[4], 25)) + (h[4] & h[5] ^ ~h[4] & h[6]) + K[i] + x[i]) | 0
      var u = ((rot(h[0], 2) ^ rot(h[0], 13) ^ rot(h[0], 22)) + (h[0] & h[1] ^ h[0] & h[2] ^ h[1] & h[2])) | 0
      h = [(t + u) | 0, h[0], h[1], h[2], (h[3] + t) | 0, h[4], h[5], h[6]]
    }
    for (i = 0; i < 8; i++) H[i] = (H[i] + h[i]) | 0
  }
  return H.map(function(v) { return (v >>> 0).toString(16).padStart(8, "0") }).join("")
}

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
