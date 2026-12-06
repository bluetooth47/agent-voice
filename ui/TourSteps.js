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
//   tab       an Agent details tab
//   scope     an objectName to look inside first ("agent-{agent}"), so the
//             main agent's Identity is not confused with another's
//   targets   objectNames to light. Each entry is a list of alternatives,
//             the first one shown wins (the wake threshold is a different
//             control for each engine); an empty list is a centred card
//   kicker, title, body, more   what the card says. {name} is the main
//             agent's name and {phrase} its wake phrase
//   advance   next | click | event | start | finish: what moves it on
//   recap     its line on the last card, if it earns one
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
 "advance": "start"},
{"id": "bar-icon", "surface": "bar", "targets": [["barIcon"]],
 "kicker": "Tour · The bar", "title": "This is Agent Voice",
 "body": "Its colour says what it is doing: dim is off, white is listening for the wake phrase, accent is hearing you. Click it.",
 "advance": "click", "recap": "The bar icon and its colours"},
{"id": "mute", "surface": "popup", "targets": [["popupService"], ["popupMute"]],
 "kicker": "Tour · The popup", "title": "Mute, or switch it off",
 "body": "Mute lets go of the microphone and keeps everything warm. The switch turns the whole service off and takes a few seconds to come back.",
 "advance": "next", "recap": "Mute versus the service"},
{"id": "open-mic", "surface": "popup", "targets": [["popupOpenMic"]],
 "kicker": "Tour · The popup", "title": "Open mic",
 "body": "Open mic listens without the wake phrase for a few minutes.",
 "advance": "next", "recap": "Open mic"},
{"id": "agents-row", "surface": "popup", "targets": [["popupAgents"], ["popupType"]],
 "kicker": "Tour · The popup", "title": "Who answers",
 "body": "Pick who answers, or type to them when you cannot talk.",
 "advance": "next", "recap": "Picking an agent, typing to one"},
{"id": "try-it", "surface": "hud", "targets": [["hudReadout"]],
 "kicker": "Tour · Try it", "title": "Say it out loud",
 "body": "Try it: say “{phrase}, what time is it”.",
 "advance": "event", "recap": "You said “{phrase}” and it heard"},
{"id": "readout", "surface": "hud", "targets": [["hudStop"], ["hudMore"]],
 "kicker": "Tour · The readout", "title": "Stop, and more",
 "body": "Stop cuts a reply off. More shows the whole exchange.",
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
{"id": "your-agent", "surface": "overlay", "page": "agents", "agent": "main", "scope": "agent-{agent}",
 "targets": [["agentIdentity"]],
 "kicker": "Tour · Agents", "title": "This is your agent",
 "body": "{name} is who answers when you say “{phrase}”. These are the parts you are most likely to change: its name, its wake phrase, and which program answers.",
 "more": "Change the wake phrase here and the Listening page takes care of the rest.",
 "advance": "next", "recap": "Your agent, and adding another"},
{"id": "permissions", "surface": "overlay", "page": "agents", "agent": "main", "scope": "agent-{agent}",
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
            "more": "Everything else starts the same as {name}, and you can change it below. Agent details is where you tell it what it is for.",
            "scope": "agent-{agent}", "targets": [["agentIdentity"]]},
 "advance": "next", "recap": "Your agent, and adding another"},
{"id": "agent-details", "surface": "overlay", "page": "agentdetails", "agent": "main", "tab": "prompt",
 "targets": [["detailsTabs"]],
 "kicker": "Tour · Agent details", "title": "Who it is, and what it knows",
 "body": "Each agent has a page like this. Personality is how it talks. Tools and skills are what it can use. Notes are what it remembers. Chats are your past conversations with it.",
 "more": "Advanced holds launch options. You will rarely need it.",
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
{"id": "chats", "surface": "overlay", "page": "chats", "targets": [["chatsList"]],
 "kicker": "Tour · Chats", "title": "Every conversation",
 "body": "Your past conversations, newest first. Open one to read it back, or carry on where it left off.",
 "more": "Whether chats are kept, and for how long, is under Saving and privacy on this page.",
 "advance": "next", "recap": "Listening, Conversation, Voice, Chats"},
{"id": "later", "surface": "overlay", "page": "overview", "targets": [["nav-communal"], ["nav-crew"], ["nav-other"]],
 "kicker": "Tour · Settings", "title": "Three pages you can leave for later",
 "rows": [["Communal", "rules, skills and notes every agent shares"],
          ["Crew map", "which agents may ask each other for help"],
          ["Other settings", "the readout, keybinds, logs and repairs"]],
 "more": "Nothing here needs setting up today. Ctrl+F finds any setting by name.",
 "advance": "next", "recap": "The pages that can wait"},
{"id": "finished", "surface": "overlay", "page": "overview", "targets": [],
 "kicker": "Tour · Done", "title": "That's everything you need to start",
 "more": "The tour is on the About page whenever you want it again.",
 "advance": "finish"}
];
// END STEPS

var STATUSES = ["open", "ended", "done"];

function count() { return STEPS.length }

function indexOf(id) {
  for (var i = 0; i < STEPS.length; i++) if (STEPS[i].id === id) return i
  return -1
}

// The marker, as Settings.qml reads it: {status, step}. status is "" when
// there is no marker or nothing readable in it, so nothing is offered back;
// step is always a stop that exists, the first when it names none.
function parseMarker(text) {
  var d
  try { d = JSON.parse(String(text || "")) } catch (e) { return { status: "", step: STEPS[0].id } }
  if (!d || typeof d !== "object" || Array.isArray(d)) return { status: "", step: STEPS[0].id }
  var status = STATUSES.indexOf(d.status) >= 0 ? d.status : ""
  var step = typeof d.step === "string" && indexOf(d.step) >= 0 ? d.step : STEPS[0].id
  return { status: status, step: step }
}

function marker(status, step, at) {
  return JSON.stringify({ version: 1, status: status, step: step, at: at }) + "\n"
}

// Where a tour left off can be picked up: one ended or left open past its
// first stop, and not at its last.
function resumable(m) {
  if (!m || (m.status !== "open" && m.status !== "ended")) return false
  var i = indexOf(m.step)
  return i > 0 && i < STEPS.length - 1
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
