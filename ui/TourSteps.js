.pragma library

// The tour (walkthrough plan, part 1): every stop, in order, in one place.
//
// Each surface -- the bar, its popup, the readout (HUD) and the settings
// overlay -- draws only the stops it owns, with ui/TourMark.qml. The guide
// (walkthrough plan, part 2) is handed the same list as its route, so the
// two cannot drift apart.
//
// A stop is:
//   id        what the marker records ($XDG_STATE_HOME/agentvoice/tour.json)
//   surface   bar | popup | hud | overlay: who draws it
//   page      the overlay page it opens (overlay stops only), with
//   agent     "main" for the main agent, "new" for one Add one now made
//   tab       the agent's tab, on the Agents page
//   scope     an objectName to look inside first ("agent-{agent}"), so the
//             main agent's Identity is not confused with another's
//   targets   objectNames to light. Each entry is a list of alternatives,
//             the first one shown wins (the wake threshold is a different
//             control for each engine); an empty list is a centred card
//   kicker, title, body, more   what the card says. {name} is the main
//             agent's name and {phrase} its wake phrase
//   legend    rows of [state, words] drawn with the bar icon in that state
//             (off | idle | hearing), stop 2
//   action    a line in bold: what to do now
//   compare   [title, words] boxes side by side; numbered: the holes get
//             1, 2 to match them, stop 3
//   quote     [before, phrase, after], the middle in the accent, stop 6
//   advance   next | click | event | start | finish: what moves it on
//   recap     its line on the last card, if it earns one
//   spoken    what the Guide says instead, field by field, where the card's
//             words only make sense on a card (a key to press); "" drops one
//
// Stop 8's permission card is a drawing (ui/PracticeCard.qml), never a real
// card: its fixed text is `practice` here.
//
// The list between BEGIN and END is plain JSON, so tests/test_tour.py can
// read it: every stop's target must be an objectName on its surface. Keep
// it JSON: double quotes, no trailing commas, no comments inside.

// BEGIN STEPS
var STEPS = [
{"id": "welcome", "surface": "overlay", "page": "overview", "targets": [],
 "kicker": "Tour", "title": "A quick look round",
 "body": "Agent Voice lets you talk to your coding agent: say “{phrase}”, then what you want, and it answers out loud.",
 "more": "Eighteen short stops, about four minutes. Nothing is changed unless you change it, and End tour stops it at any point.",
 "spoken": {"more": "Eighteen short stops, about four minutes, and nothing changes unless you change it. Just ask out loud to skip ahead, go back, hear something again, jump to a topic like permissions, or stop."},
 "advance": "start"},
{"id": "bar-icon", "surface": "bar", "targets": [["barIcon"]],
 "kicker": "Tour · Your bar", "title": "This is Agent Voice",
 "body": "It lives on your bar. Its look tells you what it is doing:",
 "legend": [["off", "dim, crossed out: off or muted"],
            ["idle", "lit: waiting for “{phrase}”"],
            ["hearing", "this colour: hearing you now"]],
 "action": "Click it to open the controls.",
 "more": "Or press Enter. Esc ends the tour.",
 "spoken": {"body": "It lives on your bar, and its look tells you what it is doing.",
            "legend": [["off", "dim and crossed out means off or muted"],
                       ["idle", "lit means waiting for “{phrase}”"],
                       ["hearing", "the accent colour means it is hearing you now"]],
            "more": ""},
 "advance": "click", "recap": "The bar icon and its colours"},
{"id": "mute", "surface": "popup", "targets": [["popupService"], ["popupMute"]], "numbered": true,
 "kicker": "Tour · The controls", "title": "Two ways to stop listening",
 "compare": [["Service", "Turns everything off and unloads it. Takes 3 to 4 seconds to come back."],
             ["Mute mic", "Lets go of the microphone, keeps everything warm. Back at once."]],
 "more": "For a call or a quiet moment, use Mute. Super+Alt+Space does it from anywhere.",
 "spoken": {"more": "For a call or a quiet moment, use Mute. Super, Alt and Space together does it from anywhere."},
 "advance": "next", "recap": "Mute versus the service"},
{"id": "open-mic", "surface": "popup", "targets": [["popupOpenMic"]],
 "kicker": "Tour · The controls", "title": "Open mic",
 "body": "Open mic listens without the wake phrase for a few minutes.",
 "more": "How long it waits for you is on the Conversation page.",
 "advance": "next", "recap": "Open mic"},
{"id": "agents-row", "surface": "popup", "targets": [["popupAgents"], ["popupType"]],
 "kicker": "Tour · The controls", "title": "Who answers",
 "body": "Pick who answers, or type to them when you cannot talk.",
 "advance": "next", "recap": "Picking an agent, typing to one"},
{"id": "try-it", "surface": "hud", "targets": [["hudReadout"]],
 "kicker": "Tour · Try it", "title": "Say it out loud",
 "quote": ["“", "{phrase}", ", what time is it?”"],
 "body": "Listening for the wake phrase… this card shows what it hears.",
 "more": "Nothing yet after 20 seconds? A noisy room is fine to skip: the Listening page can tune it later.",
 "spoken": {"body": "The card in the corner shows what it hears.",
            "more": "If nothing happens after twenty seconds, a noisy room is fine to skip: the Listening page can tune it later."},
 "advance": "event", "recap": "You said “{phrase}” and it heard"},
{"id": "readout", "surface": "hud", "targets": [["hudStop"], ["hudMore"]],
 "kicker": "Tour · The readout", "title": "Stop, and more",
 "body": "Stop cuts this agent's reply off. More shows the whole exchange.",
 "more": "A click anywhere else on it opens that agent's conversation. With more agents, each busy one has a card like this with its own Stop, and “Has the floor” marks who hears you without a name.",
 "advance": "next", "recap": "Stop and More on the readout"},
{"id": "practice-card", "surface": "overlay", "page": "overview", "targets": [["practiceCard"]],
 "kicker": "Tour · Permission cards", "title": "When an agent wants to change something, it asks",
 "body": "This one is a practice card: its buttons only move the tour on. A real one looks the same, minus the label.",
 "more": "Read the command before you allow it. If you would not type it yourself, Deny. Waiting does the same.",
 "practice": {"label": "Practice · not a real request", "title": "Allow {name} to run this shell command?",
              "asks": "The agent “{name}” wants to run Bash.", "command": "mkdir ~/Projects/practice-notes",
              "clock": "denied in 60s",
              "foot": "Doing nothing denies it. Read-only tools are never asked about. “Allow all in this chat” lasts until a new conversation starts or the service restarts.",
              "notes": ["Who is asking, and the clock", "What exactly it would run. Read it.", "Doing nothing is a no"]},
 "advance": "next", "recap": "Reading a permission card"},
{"id": "your-agent", "surface": "overlay", "page": "agents", "agent": "main", "tab": "setup", "scope": "agent-{agent}",
 "targets": [["agentIdentity"]],
 "kicker": "Tour · Agents", "title": "This is your agent",
 "body": "{name} is who answers when you say “{phrase}”. These are the parts you are most likely to change: its name, its wake phrase, and which program answers.",
 "more": "Change the wake phrase here and the Listening page takes care of the rest.",
 "advance": "next", "recap": "Your agent, and adding another"},
{"id": "permissions", "surface": "overlay", "page": "agents", "agent": "main", "tab": "setup", "scope": "agent-{agent}",
 "targets": [["agentPermissions"]],
 "kicker": "Tour · Agents", "title": "What it may do without asking",
 "body": "Ask first means {name} checks with you before it changes anything. Edits are fine lets it change files in its project folder. Trust everything asks about nothing.",
 "more": "You can change this any time. The tour does not set it for you.",
 "advance": "next", "recap": "Your agent, and adding another"},
{"id": "add-agent", "surface": "overlay", "page": "agents", "agent": "main", "targets": [["addAgentRow"]],
 "kicker": "Tour · Agents", "title": "More than one agent",
 "body": "You can add more. Each has its own name, wake phrase, voice and conversation, so “{phrase}” and “hey nova” reach different agents.",
 "more": "Want a second one now? The tour waits while you name it.",
 "naming": {"kicker": "Tour · Agents · your new agent", "title": "Name it, and give it a phrase",
            "body": "Type a name, then a wake phrase. A short, distinct word works best; one that sounds like “{phrase}” will wake the wrong one.",
            "more": "It starts on Claude Code, asks before it changes anything and uses {name}'s voice; you can change that below. Personality is where you tell it what it is for.",
            "scope": "agent-{agent}", "targets": [["agentIdentity"]]},
 "advance": "next", "recap": "Your agent, and adding another"},
{"id": "agent-details", "surface": "overlay", "page": "agents", "agent": "main", "tab": "personality",
 "targets": [["detailsTabs"]],
 "kicker": "Tour · Agents", "title": "Who it is, and what it knows",
 "body": "Each agent has these tabs. Setup is what you just saw. Personality is how it talks. Tools & skills is what it can use. Notes is what it remembers, its own and the shared ones it may read. Its past conversations are on the Chats page.",
 "more": "Advanced holds how it is launched, what it did lately and its folder. You will rarely need it.",
 "advance": "next", "recap": "Your agent, and adding another"},
{"id": "listening", "surface": "overlay", "page": "listening",
 "targets": [["set-owwThresholdPct", "set-sherpaThresholdPct", "set-wakeConfidencePct"]],
 "kicker": "Tour · Listening", "title": "If it mishears you",
 "body": "This page is about the wake phrase. If it wakes when nobody called it, raise the threshold. If it misses you, lower it.",
 "more": "The test further down shows what it hears while you try it.",
 "advance": "next", "recap": "Listening, Conversation, Voice, Chats"},
{"id": "conversation", "surface": "overlay", "page": "conversation", "targets": [["set-openMicIdleMin"]],
 "kicker": "Tour · Conversation", "title": "How long it keeps listening",
 "body": "Open mic listens without the wake phrase. This is how long it waits for you to say something before it goes back to waiting for “{phrase}”.",
 "more": "The rest of the page is about follow-ups, pauses and talking over a reply.",
 "advance": "next", "recap": "Listening, Conversation, Voice, Chats"},
{"id": "voice", "surface": "overlay", "page": "voice", "targets": [["voiceEachAgent"], ["set-chimes"]],
 "kicker": "Tour · Voice and sounds", "title": "How it sounds",
 "body": "Each agent speaks in its own voice, at its own speed; Test plays a sample. The sounds mark listening, heard and done.",
 "more": "How loud it is follows your system volume.",
 "advance": "next", "recap": "Listening, Conversation, Voice, Chats"},
{"id": "chats", "surface": "overlay", "page": "chats", "targets": [["chatsList", "chatsBack"]],
 "kicker": "Tour · Chats", "title": "Every conversation",
 "body": "Your past conversations, newest first. Open one to read it back, or carry on where it left off.",
 "more": "Whether chats are kept, and for how long, is under Saving and privacy on this page.",
 "advance": "next", "recap": "Listening, Conversation, Voice, Chats"},
{"id": "later", "surface": "overlay", "page": "overview", "targets": [["nav-communal"], ["nav-crew"], ["nav-appagents"], ["nav-other"]],
 "kicker": "Tour · Settings", "title": "Four pages you can leave for later",
 "rows": [["Communal", "rules, skills and notes that agents share"],
          ["Crew map", "which agents may help each other, and search saved chats"],
          ["Application Agents", "agents with one job each, under rules you approve"],
          ["Other settings", "the readout, keybinds, logs and repairs"]],
 "more": "Nothing here needs setting up today. Ctrl+F finds any setting by name.",
 "spoken": {"more": "Nothing here needs setting up today. Control and F finds any setting by name."},
 "advance": "next", "recap": "The pages that can wait"},
{"id": "finished", "surface": "overlay", "page": "overview", "targets": [],
 "kicker": "Tour · Done", "title": "That's everything you need to start",
 "more": "The tour is on the About page whenever you want it again.",
 "advance": "finish"}
];
// END STEPS

var STATUSES = ["open", "ended", "done", "dismissed"];

function count() { return STEPS.length }

function indexOf(id) {
  for (var i = 0; i < STEPS.length; i++) if (STEPS[i].id === id) return i
  return -1
}

// The marker, as Settings.qml and the widget read it: {status, step, at,
// seen, heard}. status is "" when there is no marker or nothing readable in
// it, so nothing is offered back; step is always a stop that exists, the
// first when it names none; at is milliseconds (0 when unreadable); seen
// holds only stops that exist, for the last card's recap, and heard is
// whether stop 6 heard a real wake. The last three travel with the tour
// from one surface to the next.
function parseMarker(text) {
  var none = { status: "", step: STEPS[0].id, at: 0, seen: [], heard: false }
  var d
  try { d = JSON.parse(String(text || "")) } catch (e) { return none }
  if (!d || typeof d !== "object" || Array.isArray(d)) return none
  var status = STATUSES.indexOf(d.status) >= 0 ? d.status : ""
  var step = typeof d.step === "string" && indexOf(d.step) >= 0 ? d.step : STEPS[0].id
  var at = typeof d.at === "string" ? Date.parse(d.at) : NaN
  return { status: status, step: step, at: isNaN(at) ? 0 : at,
           seen: seenList(d.seen), heard: d.heard === true }
}

// Only ids of stops that exist, each once.
function seenList(v) {
  var out = []
  if (!Array.isArray(v)) return out
  for (var i = 0; i < v.length; i++)
    if (typeof v[i] === "string" && indexOf(v[i]) >= 0 && out.indexOf(v[i]) < 0) out.push(v[i])
  return out
}
function seenMap(list) {
  var out = {}
  var l = seenList(list)
  for (var i = 0; i < l.length; i++) out[l[i]] = true
  return out
}
function seenIds(map) {
  var out = []
  for (var i = 0; i < STEPS.length; i++) if (map && map[STEPS[i].id] === true) out.push(STEPS[i].id)
  return out
}

function marker(status, step, at, seen, heard) {
  return JSON.stringify({ version: 1, status: status, step: step, at: at,
                          seen: seenList(seen), heard: heard === true }) + "\n"
}

// Whether a surface should take up a stop it finds in the marker: only one
// handed to it just now. A marker left "open" by a shell that stopped
// mid-tour would otherwise draw the tour over the desktop at every login;
// About offers to resume that one instead.
var HANDOFF_MS = 30000
function fresh(m, nowMs) {
  return !!m && m.status === "open" && m.at > 0 && nowMs - m.at < HANDOFF_MS && m.at - nowMs < 5000
}

// Where a tour left off can be picked up: one ended or left open past its
// first stop, and not at its last. The Overview's "Not now" (dismissed)
// stops the reminding, not the resuming: About still offers it.
function resumable(m) {
  if (!m || (m.status !== "open" && m.status !== "ended" && m.status !== "dismissed")) return false
  var i = indexOf(m.step)
  return i > 0 && i < STEPS.length - 1
}

// The Overview's reminder (walkthrough plan W3, the same rule as setup's):
// "start" for a tour never taken, "resume" for one left part way, and
// nothing once it is finished, while a stop is being handed to the widget,
// or after "Not now". It is a card to click; nothing starts by itself.
function reminder(m, nowMs) {
  if (!m) return "start"
  if (m.status === "done" || m.status === "dismissed") return ""
  if (fresh(m, nowMs)) return ""
  if (m.status === "") return "start"
  return resumable(m) ? "resume" : "start"
}

// The next stop from `i` in direction `dir` (+1 or -1) that a surface in
// `drawn` can show, or -1 past either end.
function step(i, dir, drawn) {
  for (var j = i + dir; j >= 0 && j < STEPS.length; j += dir)
    if (drawn.indexOf(STEPS[j].surface) >= 0) return j
  return -1
}

function fill(text, vars) {
  return String(text || "").replace(/\{(name|phrase|agent)\}/g, function(all, k) {
    return vars && vars[k] !== undefined ? String(vars[k]) : all
  })
}

// A stop with every string in it filled in, arrays and objects included
// (the legend, the comparison, the quote): a copy, never the list's own.
function filled(st, vars) {
  if (typeof st === "string") return fill(st, vars)
  if (Array.isArray(st)) return st.map(function(x) { return filled(x, vars) })
  if (st && typeof st === "object") {
    var out = {}
    for (var k in st) out[k] = filled(st[k], vars)
    return out
  }
  return st
}

// Stop 6 waits for a real wake, so it says first whether one can come:
// each line is {ok, text}, and a line that is not ok says what stands in
// the way. Skip is on the card whatever these say. `s` is {service: the
// voice service is running, state: the daemon's state, muted: the
// microphone is released}.
function wakeChecks(s) {
  s = s || {}
  var out = []
  if (s.service !== true) {
    out.push({ ok: false, text: "The voice service is off. Switch it on in the popup, or skip this one." })
    return out
  }
  out.push({ ok: true, text: "Service running" })
  if (s.state === "locked")
    out.push({ ok: false, text: "The screen is locked, so the microphone is closed." })
  else if (s.state === "yielded")
    out.push({ ok: false, text: "Another app has the microphone. It comes back when that app lets go." })
  else if (s.muted === true || s.state === "off")
    out.push({ ok: false, text: "The microphone is muted. Unmute it in the popup, or skip this one." })
  else
    out.push({ ok: true, text: "Microphone open" })
  return out
}
function wakeReady(s) {
  var c = wakeChecks(s)
  for (var i = 0; i < c.length; i++) if (!c[i].ok) return false
  return true
}

// The last card's lines: each stop that was shown and earns one, once, in
// tour order. `seen` is {id: true}; the wake line only when one was heard.
function recap(seen, heard, vars) {
  var out = []
  for (var i = 0; i < STEPS.length; i++) {
    var s = STEPS[i]
    if (!s.recap || seen[s.id] !== true) continue
    if (s.id === "try-it" && heard !== true) continue
    var line = fill(s.recap, vars)
    if (out.indexOf(line) < 0) out.push(line)
  }
  return out
}
