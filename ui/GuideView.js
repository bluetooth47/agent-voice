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
    if (!st.targets || st.targets.length === 0) return null
    return { surface: st.surface, page: st.page || "", agent: st.agent || "", tab: st.tab || "",
             scope: st.scope || "", targets: st.targets, label: plainTitle(st.title || st.id) }
  }
  var list = SettingsIndex.ENTRIES
  for (var j = 0; j < list.length; j++) {
    var e = list[j]
    var hit = m[1] === "setting" ? e.key === m[2] : (e.key === undefined && e.action === m[2])
    if (!hit) continue
    // An entry that names its agent, else a main-agent field's.
    var agent = String(e.agent || (e.field !== undefined ? "main" : ""))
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
  var none = { seq: "", light: null, offer: null, session: null, dropped: "" }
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
  var offer = null
  if (d.offer && typeof d.offer === "object" && typeof d.offer.key === "string") {
    offer = { key: d.offer.key, value: d.offer.value, current: d.offer.current,
              label: clean(d.offer.label, 60), why: clean(d.offer.why, NOTE_MAX),
              target: "setting:" + d.offer.key }
    if (!resolve(offer.target)) offer = null
  }
  return { seq: seq, light: light, offer: offer, session: session(d.session),
           dropped: typeof d.dropped === "string" ? d.dropped : "" }
}

// The preferences an offer may change: guide_points.GUIDE_OFFERABLE, kept
// equal by tests/test_guide_ui.py. The overlay checks an offer against this
// and the manifest's schema again before Apply writes it.
var OFFERABLE = ["adaptiveGate", "bargeIn", "bargeOnHeadset", "chimes", "conversationMode",
                 "followUpMs", "hud", "hudKeepReply", "hudLingerMs", "hudPosition", "hudSize",
                 "hudTextSize", "leadInMs", "mainName", "micThresholdDb", "narration",
                 "narrationSilenceS", "openMicAddressedOnly", "openMicAuto", "openMicIdleMin",
                 "phrase", "quickEndMs", "speakReplies", "trailingSilenceMs", "voice", "voiceSpeed"]
// What the Guide lights and explains but never offers (mockup A7): the
// settings that decide what an agent may do. A card lit on one of these
// says so beside the Guide's words.
var YOURS = ["permissions", "voiceAgents", "mainProgram", "projectDir", "desktopTools",
             "browserTools", "omarchySkill", "agentvoiceSkill", "crewLinks"]

// {ok, value, why}: the offer's value as Apply would write it, checked
// against the schema list from manifest.json, as guide_points.check_offer
// checks it in the daemon. Anything odd is no.
function checkOffer(offer, schema) {
  var no = function(why) { return { ok: false, value: null, why: why } }
  if (!offer || typeof offer !== "object") return no("no offer")
  var key = String(offer.key || "")
  if (OFFERABLE.indexOf(key) < 0) return no(key + " cannot be offered")
  var spec = null
  for (var i = 0; i < (schema || []).length; i++) if (schema[i] && schema[i].key === key) spec = schema[i]
  if (!spec) return no(key + " is not a setting here")
  var v = offer.value
  var kind = spec.type
  if (kind === "bool" || kind === "boolean")
    return typeof v === "boolean" ? { ok: true, value: v, why: "" } : no(key + " takes true or false")
  if (kind === "integer") {
    if (typeof v !== "number" || !isFinite(v) || Math.floor(v) !== v) return no(key + " takes a whole number")
    if ((spec.min !== undefined && v < spec.min) || (spec.max !== undefined && v > spec.max))
      return no(key + " is out of range")
    var step = spec.step || 1
    if (spec.min !== undefined && (v - spec.min) % step !== 0) return no(key + " moves in steps of " + step)
    return { ok: true, value: v, why: "" }
  }
  if (kind === "enum") {
    var opts = (spec.options || []).map(function(o) { return o && typeof o === "object" ? o.value : o })
    return opts.indexOf(v) >= 0 ? { ok: true, value: v, why: "" } : no(key + " is not one of its options")
  }
  if (kind === "string" && typeof v === "string") {
    if (key === "phrase") {
      var ph = v.trim().toLowerCase().replace(/\s+/g, " ")
      return /^[a-z']+( [a-z']+){0,2}$/.test(ph) && ph.length <= 40 && ph === v
             ? { ok: true, value: ph, why: "" } : no("a wake phrase is one to three plain words")
    }
    if (key === "mainName") {
      var nm = clean(v, 40)
      return nm !== "" && nm === v ? { ok: true, value: nm, why: "" } : no("a name needs a letter")
    }
  }
  return no(key + " cannot be offered")
}

// A value as the offer card shows it.
function shown(v, spec) {
  if (typeof v === "boolean") return v ? "On" : "Off"
  if (v === null || v === undefined || v === "") return "—"
  if (spec && spec.type === "enum") {
    var opts = spec.options || []
    for (var i = 0; i < opts.length; i++)
      if (opts[i] && typeof opts[i] === "object" && opts[i].value === v) return clean(opts[i].label || v, 40)
  }
  var unit = spec && spec.unit ? " " + spec.unit : ""
  return clean(String(v), 40) + unit
}

// What TourMark draws for it: the Guide's card, never the tour's. `extra`:
// {running, offer (checked), schema, practice, vars}.
function view(light, extra) {
  extra = extra || {}
  var offer = extra.offer || null
  if (!light && !offer) return null
  var base = light || resolve(offer ? offer.target : "")
  if (!base) return null
  var scope = String(base.scope || "").replace("{agent}", String(base.agent || "main"))
  var program = light ? light.program : String(extra.program || "")
  var v = {
    guide: true, id: light ? light.id : String(offer.target),
    running: !!extra.running,
    kicker: "Guide" + (program ? " · " + program : "") + (offer ? " · offering" : " · pointing"),
    title: offer ? "" : base.label,
    said: offer ? clean(offer.why, NOTE_MAX) : (light ? light.note : ""),
    targets: base.targets, scope: scope, advance: "guide",
    aside: "", offer: null
  }
  var key = /^setting:/.test(v.id) ? v.id.slice(8) : ""
  if (!offer && YOURS.indexOf(key) >= 0)
    v.aside = "Permission levels, tools, crew links and project folders are always yours to set. " +
              "The guide explains them but never offers them."
  if (offer) {
    var spec = null
    for (var i = 0; i < (extra.schema || []).length; i++) if (extra.schema[i].key === offer.key) spec = extra.schema[i]
    v.offer = { key: offer.key, value: offer.value, page: pageName(base.page),
                label: clean(offer.label || offer.key, 60),
                from: shown(offer.current, spec), to: shown(offer.value, spec) }
  }
  if (light && light.id === "stop:practice-card" && extra.practice) v.practice = extra.practice
  return v
}

var PAGES = { overview: "Overview", agents: "Agents", communal: "Communal", crew: "Crew map",
              chats: "Chats", listening: "Listening", conversation: "Conversation", voice: "Voice and sounds", other: "Other settings",
              about: "About", display: "Readout",
              appagents: "Application Agents", window: "Settings window" }
function pageName(page) { return PAGES[String(page || "")] || String(page || "") }

// Each stop as the summary card lists it (mockup A5), in tour order.
var SHORT = { "bar-icon": "The bar icon", "mute": "Mute versus the service", "open-mic": "Open mic",
              "agents-row": "Picking an agent, typing", "try-it": "Saying “{phrase}”",
              "readout": "Stop and More", "practice-card": "A permission card",
              "your-agent": "Your agent's name and phrase", "permissions": "What it may do",
              "add-agent": "Adding another agent", "agent-details": "Who it is, and what it knows",
              "listening": "Listening", "conversation": "Conversation", "voice": "Voice and sounds",
              "chats": "Chats", "later": "The pages that can wait" }

// The summary card's rows: [{id, label, covered}] for every stop with a
// short name, ticked where the session says it was covered.
function summary(session, phrase) {
  var covered = session && Array.isArray(session.covered) ? session.covered : []
  var out = []
  for (var i = 0; i < TourSteps.STEPS.length; i++) {
    var id = TourSteps.STEPS[i].id
    if (SHORT[id] === undefined) continue
    out.push({ id: id, label: SHORT[id].replace("{phrase}", String(phrase || "the wake phrase")),
               covered: covered.indexOf(id) >= 0 })
  }
  return out
}

// The session as the overlay keeps it: {active, program, covered, ended,
// minutes, restored, chat_saved}, or null when the file has none.
function session(d) {
  if (!d || typeof d !== "object" || Array.isArray(d)) return null
  return {
    active: d.active === true, program: clean(d.program, 40),
    covered: Array.isArray(d.covered) ? d.covered.filter(function(x) { return typeof x === "string" }) : [],
    ended: clean(d.ended, 80), minutes: typeof d.minutes === "number" && isFinite(d.minutes) ? Math.max(1, Math.round(d.minutes)) : 1,
    restored: clean(d.restored, 120), chat_saved: d.chat_saved === true
  }
}
