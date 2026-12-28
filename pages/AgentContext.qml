import QtQuick

// One agent, as the Agents page's tabs, its roster cards and the Crew map
// read it: which entry it is, what is saved for it, what the daemon says of
// it. Read only: a tab writes with a literal key (`s.put`, `s.putMap`) or a
// literal field (`s.updateAgent(a.index, "field", value)`), so
// test_settings_pages.py's FIELD_HOMES sees who writes what.
//
// The main agent's settings are top-level keys, three of them maps by
// program; an extra agent's are fields of its entry in `voiceAgents`. That
// difference is settled here and nowhere else when reading.
//
//   AgentContext { s: page.s; agentId: "main" }
QtObject {
  id: ctx

  property var s
  // "main", or an extra agent's id as Settings.agentId gives it.
  property string agentId: "main"
  // Where the caller found it in `voiceAgents`, when it knows. Two entries
  // can claim one id (only a hand edit makes that): this tells them apart.
  property int at: -1

  readonly property bool isMain: agentId === "main"
  readonly property int index: {
    if (isMain) return -1
    if (at >= 0 && at < s.voiceAgents.length && s.agentId(s.voiceAgents[at] || {}) === agentId) return at
    for (var i = 0; i < s.voiceAgents.length; i++)
      if (s.agentId(s.voiceAgents[i] || {}) === agentId) return i
    return -1
  }
  // An entry above it has the same id: the daemon keeps the first and drops
  // this one (runtime.Config), so it never runs.
  readonly property bool shadowed: {
    if (isMain) return false
    for (var i = 0; i < index; i++)
      if (s.agentId(s.voiceAgents[i] || {}) === agentId) return true
    return false
  }
  // Another entry claims this id too.
  readonly property bool sharesId: {
    // Counted, never by `index`: while a list that moved is taken in, that is
    // still the old place, and the agent itself would be the other entry.
    if (isMain) return false
    var n = 0
    for (var i = 0; i < s.voiceAgents.length; i++)
      if (s.agentId(s.voiceAgents[i] || {}) === agentId) n++
    return n > 1
  }
  readonly property var entry: index >= 0 ? (s.voiceAgents[index] || {}) : ({})

  // --- who it is ------------------------------------------------------------------
  readonly property string label: isMain ? s.mainLabel : (s.agentLabel(entry) || agentId || "New agent")
  readonly property string wake: isMain ? s.activePhrase : String(entry.name || "")
  // Missing means on, so lists from before the switch keep every agent.
  readonly property bool on: isMain || entry.enabled !== false
  // G1 item 24: missing is on, and only an explicit true is on
  // (runtime.listen_choice). Main is always listened for.
  readonly property bool listen: isMain || (entry.listen === undefined || entry.listen === true)
  readonly property var info: isMain ? ({}) : s.crewInfo(agentId)
  readonly property string status: s.agentStatus(isMain ? "" : agentId)

  // --- what it runs on ------------------------------------------------------------
  // `program` is what it is set to run, which for the main agent the daemon
  // may not have caught up with (Settings.mainKey). `endpoint` is what is
  // chosen, which can be ahead of that: a half-filled endpoint is chosen on
  // Setup and not in use yet, so its program still answers.
  readonly property string program: isMain ? (s.usingEndpoint ? "endpoint" : s.mainProgram)
                                           : String(entry.agent || "claude")
  readonly property bool endpoint: isMain ? s.mainOnEndpoint : program === "endpoint"
  // What the "Runs on" list shows: the main agent has Omarchy's default as
  // a choice of its own.
  readonly property string runsOn: isMain ? (endpoint ? "endpoint" : (String(s.setting("mainProgram", "")) || "omarchy"))
                                          : program
  readonly property string endpointUrl: isMain ? String(s.setting("endpointUrl", "")) : String(entry.endpointUrl || "")
  readonly property string endpointHost: endpointUrl.replace(/^[a-z]+:\/\//i, "").split("/")[0]
  readonly property string endpointModel: isMain ? String(s.setting("endpointModel", "")) : String(entry.endpointModel || "")
  readonly property string model: isMain ? s.mapValue("agentModels", s.mainKey) : String(entry.model || "")
  readonly property string effort: isMain ? s.mapValue("agentEfforts", s.mainKey) : String(entry.effort || "")
  // What is saved for this agent and its program; nothing saved is "ask", as
  // the daemon reads it (runtime.Config.level_for).
  readonly property string level: isMain ? (["ask", "edits", "trusted"].indexOf(s.mapValue("permissions", s.mainKey)) >= 0
                                            ? s.mapValue("permissions", s.mainKey) : "ask")
                                         : String(entry.level || "ask")
  readonly property var levels: isMain ? (s.mainLive ? s.agentLevels : ["ask", "edits", "trusted"])
                                       : (Array.isArray(info.levels) ? info.levels : ["ask", "edits", "trusted"])
  readonly property string posture: isMain ? (s.mainLive || s.usingEndpoint ? s.vPosture : "") : String(info.posture || "")
  readonly property string projectDir: isMain ? s.projectDir : String(entry.projectDir || "")

  // --- how it sounds --------------------------------------------------------------
  // "" for an extra agent is "same as the main agent"; so is a speed of 0.
  readonly property string voice: isMain ? s.mainVoice : String(entry.voice || "")
  readonly property string voiceHeard: voice !== "" ? voice : s.mainVoice
  readonly property int speed: isMain ? s.mainSpeed : Number(entry.speed || 0)
  readonly property int speedHeard: speed > 0 ? speed : s.mainSpeed

  // --- what it may do --------------------------------------------------------------
  // One of the main agent's settings as it is saved: `fallback` only for one
  // that is not there. An explicit null is a value the daemon refuses, which
  // is not the same as the default (`s.setting` reads them alike).
  function saved(key, fallback) {
    var v = s.cfg[key]
    return v === undefined ? fallback : v
  }
  readonly property var tools: isMain ? s.setting("mainTools", {}) : (entry.tools || ({}))
  // Exactly "allow" is allow; anything else is what the daemon reads as
  // deny (runtime.notes_choice), so the switch never says more. A missing
  // field on an extra agent is "allow".
  readonly property string notesWrite: isMain
      ? (saved("mainNotesWrite", "allow") === "allow" ? "allow" : "deny")
      : (entry.notesWrite === undefined || entry.notesWrite === "allow" ? "allow" : "deny")
  readonly property string collaboration: isMain ? String(saved("mainCollaboration", "announce"))
      : (entry.collaboration === undefined ? "announce" : String(entry.collaboration))
  readonly property bool acceptsWork: isMain ? saved("mainAcceptsWork", true) !== false
                                             : entry.acceptsWork !== false
  // Master plan M20: missing is "own" (runtime.chat_search_choice).
  readonly property string chatSearch: isMain ? String(saved("mainChatSearch", "own"))
      : (entry.chatSearch === undefined ? "own" : String(entry.chatSearch))

  // --- its folder ------------------------------------------------------------------
  // An agent whose id is `communal` (only a hand edit can make one): that
  // name is the shared folder's, so it has no folder of its own, and every
  // folder action here would reach the communal folder instead. An entry
  // with no wake phrase and no id has none either.
  readonly property bool reserved: agentId === "communal" || agentId === ""
  // What the editors and folder actions work on: nothing, for that agent.
  readonly property string folderTarget: reserved ? "" : agentId
  readonly property string folderPath: s.dataHome + "/agentvoice/agents/" + agentId
  // The folder as `agents list` saw it; undefined until read, or if absent.
  readonly property var folder: reserved ? undefined : s.folders.folders[agentId]
  readonly property bool folderMissing: reserved || (s.folders.foldersRead && folder === undefined)
  // Its text in one line, by size; the daemon's own count while it runs.
  readonly property string folderSummary: {
    var f = (s.serviceActive ? s.vAgentFiles[agentId] : undefined) || folder
    if (reserved) return ""
    if (!f) return s.folders.foldersRead ? "No folder yet." : ""
    var files = f.files || {}
    var legacy = String((isMain ? s.setting("agentInstructions", "") : entry.instructions) || "").trim()
    function size(name, word) {
      var x = files[name] || {}
      if (name === "instructions.md" && x.exists !== true && legacy !== "")
        return word + ": the old setting, " + legacy.length + " characters"
      return word + ": " + ((x.chars || 0) > 0 ? x.chars + " characters" : "none")
    }
    var out = [size("role.md", "Role"), size("personality.md", "personality"), size("instructions.md", "instructions")]
    var outside = f.changed_outside || []
    var skills = outside.filter(function(n) { return n.indexOf("skills/") === 0 })
    if (outside.length > skills.length) out.push("changed outside Settings")
    if (skills.length > 0)
      out.push((skills.length === 1 ? "a skill" : skills.length + " skills") +
               " added or changed outside Settings (Tools & skills)")
    if ((f.problems || []).length > 0) out.push(String(f.problems[0]))
    return out.join(" · ")
  }
  // How many tools found on this machine are switched on for it, by the
  // settings alone: its own "on:…" entries, and the ones for every agent it
  // does not switch off. Whether each still matches what was approved, and
  // whether its program can use it, is on Tools & skills.
  readonly property int foundOn: {
    var own = (tools && typeof tools === "object") ? tools : {}
    var shared = s.setting("sharedTools", {})
    var all = (shared && typeof shared === "object") ? shared : {}
    var n = 0, seen = {}
    var keys = Object.keys(own).concat(Object.keys(all))
    for (var i = 0; i < keys.length; i++) {
      var k = keys[i]
      if (seen[k] || !/^(mcp|cli):/.test(k)) continue
      seen[k] = true
      var v = own[k] !== undefined ? own[k] : all[k]
      if (/^on:[0-9a-f]{32}$/.test(String(v))) n++
    }
    return n
  }
  // Changes when the folder changes on disk: the daemon's sizes while it
  // runs, the overlay's own read otherwise, and every folder operation.
  readonly property string watch: JSON.stringify(s.vAgentFiles[agentId] || {}) +
                                  JSON.stringify(folder || {}) + s.folders.epoch

  // --- what is wrong -----------------------------------------------------------------
  // Why it would not answer now, or "".
  readonly property string problem: {
    if (!on) return ""
    if (isMain) {
      if (!endpoint && s.mainProgram === "")
        return "No default agent is set. Choose one with `omarchy default agent`."
      if (s.serviceActive && s.vMainProblem !== "") return s.vMainProblem
      if (s.projectDir.trim() === "" && level === "edits" && !endpoint)
        return "No project folder, so “edits are fine” has nothing to be inside: every change is asked about."
      return s.nameProblem("main")
    }
    if (String(info.problem || "") !== "") return String(info.problem)
    if (wake !== "" && !/^[a-z]+( [a-z]+){0,2}$/.test(wake))
      return "A wake phrase is one to three plain words, letters only."
    // Multi-agent M7b: a name measured to be misheard in a window.
    return s.nameProblem(agentId)
  }
  // The Rule of Two (merged plan, Phase 13): reading web pages, acting
  // without asking, and being able to change what the other agents are
  // told, all in one agent. A warning, not a block. Denying notes writes
  // (Phase 14) does not lift it: at Trust everything a Claude agent can
  // still rewrite the communal rules and skills with a shell command
  // (Phase 13 review).
  // Since M10 an MCP server found on this machine and switched on counts as
  // outside content too: what it returns is text nobody here wrote.
  readonly property string ruleOfTwo: on && !endpoint ? riskOf(program, level, tools) : ""
  function riskOf(program, level, choices) {
    var own = (choices && typeof choices === "object") ? choices : {}
    var c = own.browser
    var browser = program === "claude" && (c === "on" || (c !== "off" && s.setting("browserTools", false) === true))
    var sharedTools = s.setting("sharedTools", {})
    var shared = (sharedTools && typeof sharedTools === "object") ? sharedTools : {}
    var server = false
    var keys = Object.keys(own).concat(Object.keys(shared))
    for (var i = 0; i < keys.length; i++) {
      if (keys[i].indexOf("mcp:") !== 0) continue
      var v = own[keys[i]] !== undefined ? own[keys[i]] : shared[keys[i]]
      if (/^on:[0-9a-f]{32}$/.test(String(v))) server = true
    }
    server = server && (program === "claude" || program === "codex")
    if ((!browser && !server) || level !== "trusted") return ""
    var what = browser && server ? "web pages and a tool server's output" : browser ? "web pages" : "a tool server's output"
    return "It reads " + what + ", acts without asking, and can change what the other agents are " +
           "told (the communal rules, skills and notes). Outside text could steer it into doing that. " +
           "Turning " + (browser ? "its browser" : "the server") + " off, or asking first, takes the risk away."
  }

  // Its settings as pills, for a roster card and the All view.
  // A HeldLine, on a page that has one: a level nobody confirmed is not shown
  // as if it counted.
  property var held: null
  readonly property string levelWaits: held !== null ? held.waits([isMain ? "level:main:" + s.mainKey : "level:" + agentId]) : ""
  readonly property var chips: {
    var out = []
    var runs = endpoint ? "Endpoint" : (s.programLabel(program) || "no agent")
    var m = endpoint ? endpointModel : model
    out.push({ text: runs + (m !== "" ? " · " + m : ""),
               tooltip: isMain && runsOn === "omarchy" ? "Omarchy's default coding agent" : "What it runs on" })
    if (!endpoint && effort !== "")
      out.push({ text: s.effortNames[effort] || effort, tooltip: "Effort" })
    out.push({ text: s.mainSpeaks ? s.voiceName(voiceHeard) + " · " + speedHeard + "%" : "silent",
               tooltip: !s.mainSpeaks ? "Replies are not spoken."
                        : "Voice and speaking speed" +
                          (!isMain && voice === "" ? "; the voice follows the main agent" : "") +
                          (!isMain && speed === 0 ? "; the speed follows the main agent" : "") })
    if (!endpoint)
      out.push({ text: s.levelLabel(level, levels).toLowerCase() + (levelWaits !== "" ? ", not confirmed" : ""),
                 tone: levelWaits !== "" ? "idle" : level === "trusted" ? "alert" : level === "edits" ? "busy" : "idle",
                 tooltip: levelWaits !== "" ? levelWaits : "Permission: " + s.levelLabel(level, levels) + (posture !== "" ? " (in force: " + posture + ")" : "") })
    return out
  }
}
