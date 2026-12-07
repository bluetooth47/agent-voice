.pragma library
.import "TourSteps.js" as TourSteps
.import "SettingsIndex.js" as SettingsIndex

// What the Guide points at (walkthrough plan W4), as the overlay and the
// widget read it from $XDG_RUNTIME_DIR/agentvoice/guide.json.
//
// The daemon writes that file (daemon/guide_points.py) after judging each
// call. What it says is still read here as data: the target is looked up by
// its id in the tour's stops and the settings index -- the same two lists
// guide_points.catalogue() is built from, kept equal by
// tests/test_tour_mcp.py -- rather than taken from the file, so whatever
// the file says, only a control one of those lists names can be lit, and
// nothing on a real permission card is in either. The note is drawn as
// plain text, at most NOTE_MAX characters.

var NOTE_MAX = 160
var SURFACES = ["bar", "popup", "hud", "overlay"]

function plainTitle(t) {
  return String(t).replace(/\{name\}/g, "your agent").replace(/\{phrase\}/g, "the wake phrase")
                  .replace(/\{agent\}/g, "the agent")
}

// The id's entry, as guide_points.catalogue() gives it, or null.
function resolve(id) {
  id = String(id || "")
  var m = /^(stop|setting|action):([A-Za-z0-9_-]{1,64})$/.exec(id)
  if (!m) return null
  if (m[1] === "stop") {
    var i = TourSteps.indexOf(m[2])
    if (i < 0) return null
    var st = TourSteps.STEPS[i]
    if (!st.targets || st.targets.length === 0 || st.practice) return null
    return { surface: st.surface, page: st.page || "", agent: st.agent || "", tab: st.tab || "",
             scope: st.scope || "", targets: st.targets, label: plainTitle(st.title || st.id) }
  }
  var list = SettingsIndex.ENTRIES
  for (var j = 0; j < list.length; j++) {
    var e = list[j]
    var hit = m[1] === "setting" ? e.key === m[2] : (e.key === undefined && e.action === m[2])
    if (!hit) continue
    var agent = e.field !== undefined ? "main" : ""
    return { surface: "overlay", page: e.page, agent: agent, tab: e.tab || "",
             scope: agent !== "" && e.page === "agents" ? "agent-{agent}" : "",
             targets: [[e.anchor]], label: e.label }
  }
  return null
}

function clean(text, limit) {
  var s = String(text === undefined || text === null ? "" : text)
          .replace(/[\u0000-\u001f\u007f-\u009f]/g, " ").replace(/\s+/g, " ").trim()
  return s.length <= limit ? s : s.slice(0, limit - 1).trim() + "…"
}

// {seq, light, offer, dropped}: seq is "pid:count", light is null or {id, ...entry, note,
// program}, resolved here; anything unreadable is nothing lit.
function parse(text) {
  var none = { seq: "", light: null, offer: null, dropped: "" }
  var d
  try { d = JSON.parse(String(text || "")) } catch (e) { return none }
  if (!d || typeof d !== "object" || Array.isArray(d)) return none
  // The daemon's pid with its count: a restarted daemon counts from 1 again.
  var seq = (typeof d.pid === "number" && isFinite(d.pid) ? d.pid : 0) + ":" +
            (typeof d.seq === "number" && isFinite(d.seq) ? d.seq : 0)
  var light = null
  if (d.light && typeof d.light === "object") {
    var entry = resolve(d.light.id)
    if (entry && SURFACES.indexOf(entry.surface) >= 0) {
      light = { id: String(d.light.id), note: clean(d.light.note, NOTE_MAX),
                program: clean(d.light.program, 40) }
      for (var k in entry) light[k] = entry[k]
    }
  }
  var offer = d.offer && typeof d.offer === "object" ? d.offer : null
  return { seq: seq, light: light, offer: offer,
           dropped: typeof d.dropped === "string" ? d.dropped : "" }
}

// What TourMark draws for it: the Guide's card, never the tour's.
function view(light) {
  if (!light) return null
  var scope = String(light.scope || "").replace("{agent}", String(light.agent || "main"))
  return {
    guide: true, id: light.id,
    kicker: "Guide" + (light.program ? " · " + light.program : "") + " · pointing",
    title: light.label,
    said: light.note,
    targets: light.targets, scope: scope, advance: "guide"
  }
}
