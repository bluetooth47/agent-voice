.pragma library

// Settings search (master plan M28): where every setting lives.
//
// One entry per setting, from its label, its key and the words somebody
// might look for it by ("where is the pause setting?") to the page, the agent,
// the tab and the control. The control is an `objectName` on that page
// (`anchor`); Settings.qml's reveal() finds it, unfolds whatever holds it,
// scrolls to it, outlines it and gives it the keyboard.
//
// An entry is one of:
//   key           a setting: a manifest key or a defaults-only key;
//   key + field   the main agent's key and the same field of every other
//                 agent's entry in voiceAgents: one result per agent;
//   field         a voiceAgents field with no main twin on that page;
//   action        something that is not a setting (Mute mic, Run setup).
// `when` says when the control is on screen at all, for one that is hidden
// unless something else is chosen; a search for it still lands, and says so.
// A `page` of "window" is no page of the sidebar: the control is part of the
// window round the pages.
// `advanced` marks one folded under an Advanced section, for the result's
// path.
//
// The list between BEGIN and END is plain JSON, so tests/test_settings_search
// can read it: every manifest key and every defaults-only key must have an
// entry, on the page that writes it, with an anchor that page really has.
// Keep it JSON: double quotes, no trailing commas, no comments inside.

// BEGIN ENTRIES
var ENTRIES = [
{"key": "micThresholdDb", "label": "Microphone gate", "page": "listening", "anchor": "set-micThresholdDb", "words": "gate threshold sensitivity loud quiet level volume noise mic cut off"},
{"key": "adaptiveGate", "label": "Gate follows the room", "page": "listening", "anchor": "set-adaptiveGate", "words": "adaptive dynamic automatic fixed gate noise floor room"},
{"key": "gateMarginDb", "label": "Margin above the room", "page": "listening", "anchor": "set-gateMarginDb", "advanced": true, "words": "gate margin adaptive noise floor", "when": "the gate follows the room"},
{"key": "gateRiseTenths", "label": "Gate rises at most", "page": "listening", "anchor": "gateRiseKnob", "advanced": true, "words": "how fast adapt adapts speed gate rise slow fast", "when": "the gate follows the room"},
{"key": "gateFallTenths", "label": "Gate falls at most", "page": "listening", "anchor": "gateFallKnob", "advanced": true, "words": "how fast adapt adapts speed gate fall slow fast", "when": "the gate follows the room"},
{"key": "engine", "label": "Wake word engine", "page": "listening", "anchor": "set-engine", "words": "vosk openwakeword sherpa onnx listener hotword detector"},
{"key": "owwThresholdPct", "label": "openWakeWord detection threshold", "page": "listening", "anchor": "set-owwThresholdPct", "when": "openWakeWord is chosen and installed", "words": "sensitivity false wakes wake word"},
{"key": "sherpaThresholdPct", "label": "sherpa-onnx detection threshold", "page": "listening", "anchor": "set-sherpaThresholdPct", "when": "sherpa-onnx is chosen and installed", "words": "sensitivity false wakes wake word"},
{"key": "shortNameBoostPct", "label": "Short-name boost", "page": "listening", "anchor": "set-shortNameBoostPct", "when": "sherpa-onnx is chosen and installed", "words": "short names boost sherpa wake word"},
{"key": "wakeAlsoSounds", "label": "Also sounds like", "page": "listening", "anchor": "alsoSoundsSection", "when": "sherpa-onnx is chosen and installed", "words": "also wake on words that sounds like sound-alike alternative spelling misheard"},
{"key": "useVerifier", "label": "Only wake for my voice", "page": "listening", "anchor": "set-useVerifier", "when": "openWakeWord is chosen and installed", "words": "verifier speaker my voice personal train"},
{"key": "wakeCrossCheck", "label": "Second check for short names", "page": "listening", "anchor": "set-wakeDecision", "words": "cross check whisper second look verify decision either", "when": "sherpa-onnx is chosen and installed"},
{"key": "wakeBothAgree", "label": "Both stages must agree", "page": "listening", "anchor": "set-wakeDecision", "words": "decision both agree strict false wakes stages", "when": "sherpa-onnx is chosen and installed"},
{"key": "crossCheckEngines", "label": "Second check: who votes", "page": "listening", "anchor": "secondCheckVotes", "words": "cross check vosk whisper votes", "when": "sherpa-onnx is chosen and installed"},
{"key": "crossCheckMinMs", "label": "Second check: shortest burst", "page": "listening", "anchor": "set-crossCheckMinMs", "advanced": true, "words": "cross check burst minimum", "when": "sherpa-onnx is chosen and installed, with a second check on"},
{"key": "crossCheckMaxMs", "label": "Second check: longest burst", "page": "listening", "anchor": "set-crossCheckMaxMs", "advanced": true, "words": "cross check burst maximum", "when": "sherpa-onnx is chosen and installed, with a second check on"},
{"key": "crossCheckTrailingWords", "label": "Second check: words allowed after the name", "page": "listening", "anchor": "set-crossCheckTrailingWords", "advanced": true, "words": "cross check trailing words", "when": "sherpa-onnx is the engine, a second check is on and Whisper has a vote"},
{"key": "crossCheckWhisperHint", "label": "Second check: tell Whisper the names", "page": "listening", "anchor": "set-crossCheckWhisperHint", "advanced": true, "words": "cross check whisper hint prompt names", "when": "sherpa-onnx is the engine, a second check is on and Whisper has a vote"},
{"key": "wakeConfidencePct", "label": "Grammar confidence", "page": "listening", "anchor": "set-wakeConfidencePct", "when": "Vosk is the engine", "words": "wake word confidence sensitivity false wakes threshold accuracy vosk"},
{"action": "wakeTest", "label": "Test my wake word", "page": "listening", "anchor": "wakeTestGroup", "words": "wake test try count calibrate"},

{"key": "trailingSilenceMs", "label": "Pause that ends a turn", "page": "conversation", "anchor": "pauseKnob", "advanced": true, "words": "pause silence end of turn stop listening wait endpoint finished"},
{"key": "leadInMs", "label": "Time to start speaking", "page": "conversation", "anchor": "leadInKnob", "advanced": true, "words": "lead in wait start delay begin"},
{"key": "quickEndMs", "label": "Shorter pause when you sound finished", "page": "conversation", "anchor": "quickKnob", "advanced": true, "words": "pause quick end finished sentence"},
{"key": "minUtteranceMs", "label": "Ignore a turn shorter than", "page": "conversation", "anchor": "minKnob", "advanced": true, "words": "discard shortest turn minimum cough noise"},
{"key": "maxUtteranceMs", "label": "Longest a turn can be", "page": "conversation", "anchor": "maxKnob", "advanced": true, "words": "longest turn hard ceiling limit maximum cut off long 30 seconds 90"},
{"key": "echoTailMs", "label": "Deaf period after speaking", "page": "conversation", "anchor": "echoKnob", "advanced": true, "words": "echo tail deaf after reply"},
{"action": "pace", "label": "Pace", "page": "conversation", "anchor": "set-pace", "words": "patient balanced snappy timings preset speed"},
{"key": "conversationMode", "label": "Brief follow-up after replies", "page": "conversation", "anchor": "set-conversationMode", "words": "follow up followup conversation without wake word"},
{"key": "followUpMs", "label": "Follow-up window", "page": "conversation", "anchor": "set-followUpMs", "words": "follow up followup window how long listening after"},
{"key": "openMicIdleMin", "label": "Open mic closes after", "page": "conversation", "anchor": "set-openMicIdleMin", "words": "open mic idle minutes timeout"},
{"key": "openMicAddressedOnly", "label": "Only answer if it's meant for you", "page": "conversation", "anchor": "set-openMicAddressedOnly", "words": "open mic addressed meant for you ignore other people"},
{"key": "openMicAuto", "label": "Open the mic after every wake", "page": "conversation", "anchor": "set-openMicAuto", "words": "open mic automatic always"},
{"key": "narrationSilenceS", "label": "Quiet before it says anything", "page": "conversation", "anchor": "set-narrationSilenceS", "words": "doing narration silence seconds progress"},
{"key": "fullStopAnytime", "label": "Stop everything by voice, without the wake word", "page": "conversation", "anchor": "set-fullStopAnytime", "words": "full stop emergency stop halt cancel"},
{"key": "bargeOnHeadset", "label": "Interrupt by talking, on a headset", "page": "conversation", "anchor": "set-bargeOnHeadset", "words": "let me interrupt barge in talk over headset headphones"},
{"key": "bargeIn", "label": "Interrupt by talking, on speakers too", "page": "conversation", "anchor": "set-bargeIn", "words": "let me interrupt barge in talk over speakers"},
{"key": "bargeFactor", "label": "How much louder you must be", "page": "conversation", "anchor": "set-bargeFactor", "advanced": true, "words": "interrupt barge in sensitivity louder"},
{"key": "commandsInSentences", "label": "Commands inside a sentence", "page": "conversation", "anchor": "commandsRow", "words": "voice commands sentence edges clause alone stop listening"},
{"action": "commandList", "label": "Voice commands", "page": "conversation", "anchor": "commandList", "words": "commands list what can I say spoken"},

{"key": "speakReplies", "label": "Speak replies aloud", "page": "voice", "anchor": "set-speakReplies", "words": "speak voice silent text only tts mute replies"},
{"key": "chimes", "label": "Sounds for listening, heard and done", "page": "voice", "anchor": "set-chimes", "words": "chime chimes beep sound effects ding"},
{"key": "model", "label": "Transcription model", "page": "listening", "anchor": "set-model", "advanced": true, "words": "whisper speech to text stt accuracy tiny base small"},
{"key": "livePartials", "label": "Live transcript while you speak", "page": "listening", "anchor": "set-livePartials", "advanced": true, "words": "partial live transcript words as you speak"},
{"action": "voiceLibrary", "label": "Voice library", "page": "voice", "anchor": "voiceLibrary", "words": "voices download piper remove sample listen"},

{"key": "saveChats", "label": "Save conversations", "page": "chats", "anchor": "set-saveChats", "words": "save chats history keep conversations disk"},
{"key": "chatRetention", "label": "Keep saved chats", "page": "chats", "anchor": "set-chatRetention", "words": "retention delete after days week month forever", "when": "conversations are saved"},
{"key": "chatSummaries", "label": "Names and summaries", "page": "chats", "anchor": "set-chatSummaries", "words": "chat titles names summaries", "when": "conversations are saved"},
{"key": "keepHistory", "label": "Keep this session's conversation", "page": "chats", "anchor": "set-keepHistory", "words": "history session conversation memory"},
{"action": "deleteAllChats", "label": "Delete all saved chats", "page": "chats", "anchor": "deleteAllChats", "words": "delete purge erase chats"},

{"key": "hud", "label": "Show what it heard and what it answered", "page": "other", "anchor": "set-hud", "words": "readout show while working hud readout overlay on screen text display"},
{"key": "hudLingerMs", "label": "How long the readout stays afterwards", "page": "other", "anchor": "set-hudLingerMs", "words": "hud readout linger stay time"},
{"key": "hudSize", "label": "Readout size", "page": "other", "anchor": "set-hudSize", "words": "hud readout size locked dynamic"},
{"key": "hudKeepReply", "label": "Keep the last answer on screen while I talk", "page": "other", "anchor": "set-hudKeepReply", "words": "hud readout keep reply answer"},
{"key": "hudPosition", "label": "Readout position", "page": "other", "anchor": "set-hudPosition", "words": "hud readout top bottom position"},
{"key": "hudMonitor", "label": "Readout monitor", "page": "other", "anchor": "set-hudMonitor", "words": "hud readout monitor screen display which output"},
{"key": "hudTextSize", "label": "Readout text size", "page": "other", "anchor": "set-hudTextSize", "words": "hud readout font text size small large"},
{"key": "hudLayout", "label": "Readout layout", "page": "other", "anchor": "set-hudLayout", "words": "hud readout layout cards stacked single one agents floor"},
{"action": "hudPreview", "label": "Preview the readout", "page": "other", "anchor": "hudPreview", "words": "hud readout preview test"},
{"key": "agentsPanel", "label": "Show each voice agent in Omarchy's Agents panel", "page": "other", "anchor": "set-agentsPanel", "words": "agents panel omarchy"},
{"key": "yieldToRecorders", "label": "Step aside when another app records", "page": "other", "anchor": "set-yieldToRecorders", "words": "yield recorders zoom meeting other app microphone"},
{"key": "logSpeech", "label": "Write what is said to the system log", "page": "other", "anchor": "set-logSpeech", "words": "log journal privacy transcript speech logging"},
{"key": "keepStats", "label": "Keep usage numbers for the Overview", "page": "other", "anchor": "set-keepStats", "words": "stats statistics usage numbers privacy"},
{"action": "clearStats", "label": "Clear stats", "page": "other", "anchor": "clearStats", "words": "stats statistics delete clear usage"},
{"action": "keys", "label": "Keys", "page": "other", "anchor": "keysGroup", "words": "keyboard shortcuts keybindings bindings hotkeys push to talk"},
{"action": "repair", "label": "Repair", "page": "other", "anchor": "repair", "words": "repair reinstall install fix broken"},
{"action": "remove", "label": "Remove Agent Voice", "page": "other", "anchor": "removeEverything", "words": "remove uninstall delete everything"},

{"key": "mainName", "field": "label", "label": "Name", "page": "agents", "tab": "setup", "anchor": "agent-label", "words": "agent name label display called"},
{"key": "phrase", "field": "name", "label": "Wake phrase", "page": "agents", "tab": "setup", "anchor": "agent-name", "words": "wake word phrase hotword trigger name call hey computer"},
{"key": "mainProgram", "field": "agent", "label": "Runs on", "page": "agents", "tab": "setup", "anchor": "agent-program", "words": "program backend cli claude code codex gemini antigravity copilot default agent"},
{"key": "agentModels", "field": "model", "label": "Model", "page": "agents", "tab": "setup", "anchor": "agent-model", "words": "model opus sonnet haiku fable gpt llm"},
{"key": "agentEfforts", "field": "effort", "label": "Effort", "page": "agents", "tab": "setup", "anchor": "agent-effort", "words": "effort thinking reasoning how hard low medium high"},
{"key": "permissions", "field": "level", "label": "Permission level", "page": "agents", "tab": "setup", "anchor": "agent-level", "words": "permission level trust trusted ask edits allow approve safety"},
{"key": "projectDir", "field": "projectDir", "label": "Project folder", "page": "agents", "tab": "setup", "anchor": "agent-projectDir", "words": "project folder directory workspace repo working"},
{"key": "voice", "field": "voice", "label": "Voice", "page": "agents", "tab": "setup", "anchor": "agent-voice", "words": "voice piper tts speaker sounds like accent"},
{"key": "voiceSpeed", "field": "speed", "label": "Speaking speed", "page": "agents", "tab": "setup", "anchor": "agent-speed", "words": "speed rate pace fast slow talk"},
{"key": "mainSpeakWhenDone", "field": "speakWhenDone", "label": "Speak up when work finishes", "page": "agents", "tab": "setup", "anchor": "agent-speakWhenDone", "words": "announce background task done finished notification"},
{"key": "mainNotesWrite", "field": "notesWrite", "label": "May write notes", "page": "agents", "tab": "notes", "anchor": "agent-notesWrite", "words": "notes write memory"},
{"key": "mainCollaboration", "field": "collaboration", "label": "Hands work to other agents", "page": "crew", "anchor": "crew-collaboration", "words": "starts collaboration crew delegate ask other agents pass message"},
{"key": "mainAcceptsWork", "field": "acceptsWork", "label": "Takes work from agents", "page": "crew", "anchor": "crew-acceptsWork", "words": "accepts work delegate tasks crew questions only"},
{"key": "mainChatSearch", "field": "chatSearch", "label": "May search saved chats", "page": "crew", "anchor": "crew-chatSearch", "words": "searches chat search saved chats own all off every"},
{"key": "endpointUrl", "field": "endpointUrl", "label": "Endpoint URL", "page": "agents", "tab": "setup", "anchor": "endpoint-url", "when": "the agent runs on an endpoint", "words": "endpoint url openai ollama lm studio vllm local server api"},
{"key": "endpointModel", "field": "endpointModel", "label": "Endpoint model", "page": "agents", "tab": "setup", "anchor": "endpoint-model", "when": "the agent runs on an endpoint", "words": "endpoint model ollama local"},
{"key": "endpointIsAgent", "field": "endpointIsAgent", "label": "This endpoint is an agent", "page": "agents", "tab": "setup", "anchor": "endpoint-isAgent", "when": "the agent runs on an endpoint", "words": "endpoint agent hermes"},
{"key": "endpointTimeoutS", "field": "endpointTimeoutS", "label": "Endpoint timeout", "page": "agents", "tab": "setup", "anchor": "endpoint-timeout", "when": "the agent runs on an endpoint", "words": "endpoint timeout seconds"},
{"key": "endpointHistoryTurns", "field": "endpointHistoryTurns", "label": "Endpoint turns remembered", "page": "agents", "tab": "setup", "anchor": "endpoint-history", "when": "the agent runs on an endpoint", "words": "endpoint history turns memory"},
{"key": "owwModel", "label": "Wake model", "page": "agents", "tab": "setup", "agent": "main", "anchor": "set-owwModel", "when": "openWakeWord is chosen and installed", "words": "openwakeword phrase wake word jarvis alexa mycroft marvin"},
{"key": "narration", "field": "narration", "label": "Talk while it works", "page": "agents", "tab": "setup", "anchor": "agent-narration", "words": "narration progress updates tell me what it is doing brief detailed"},
{"field": "enabled", "label": "On", "page": "agents", "anchor": "agent-enabled", "words": "switch off disable enable agent"},
{"field": "listen", "label": "Listen for its wake phrase", "page": "agents", "tab": "setup", "anchor": "agent-listen", "words": "listen wake phrase voice silent mute agent"},
{"key": "voiceAgents", "label": "Add an agent", "page": "agents", "anchor": "addAgent", "words": "new agent add more agents another"},

{"key": "appAgentApprovals", "label": "Application agents", "page": "appagents", "anchor": "appAgentApprovals", "words": "application agents approve approval listen wake model permission access revoke remove"},
{"action": "appAgentMake", "label": "Make an application agent", "page": "appagents", "anchor": "makeOne", "words": "new add create make one application agent skill"},
{"action": "appHeld", "label": "Changes waiting for your yes", "page": "appagents", "anchor": "heldList", "when": "something was changed that you haven't confirmed", "words": "held confirm put it back waiting application agents"},
{"action": "appWakeCheck", "label": "Check the wake phrases", "page": "appagents", "anchor": "wakeCheckButton", "when": "there are application agents", "words": "wake phrase sound alike test check application agents"},

{"key": "mainTools", "field": "tools", "label": "Tools", "page": "agents", "tab": "tools", "anchor": "toolsTab", "words": "tools mcp servers desktop browser cli switches"},
{"key": "mainSkillsOff", "field": "skillsOff", "label": "Skills", "page": "agents", "tab": "tools", "anchor": "skillsHeading", "words": "skills switch off unused"},
{"key": "mainResume", "field": "resume", "label": "Resume its conversation", "page": "agents", "tab": "advanced", "anchor": "set-resume", "words": "resume session continue conversation fresh"},
{"key": "mainIdleTimeoutS", "field": "idleTimeoutS", "label": "Stop a turn after", "page": "agents", "tab": "advanced", "anchor": "set-idleTimeoutS", "words": "hung-turn limit timeout hung stuck 90 seconds watchdog"},
{"key": "mainWorkTimeoutS", "field": "workTimeoutS", "label": "While a step is unfinished", "page": "agents", "tab": "advanced", "anchor": "set-workTimeoutS", "when": "its program is Claude Code or Codex", "words": "working limit timeout quiet long command image task delegated 900 seconds 15 minutes watchdog"},
{"key": "mainExtraArgs", "field": "extraArgs", "label": "Extra flags", "page": "agents", "tab": "advanced", "anchor": "set-extraArgs", "words": "flags arguments command line options args"},
{"action": "agentEnv", "label": "Environment variables", "page": "agents", "tab": "advanced", "anchor": "agentEnv", "words": "environment variables env api key"},
{"action": "builtInTools", "label": "Built-in tools", "page": "agents", "tab": "tools", "anchor": "builtIn", "words": "built in tools desktop browser omarchy notes and other agents"},
{"action": "foundTools", "label": "Found on this machine", "page": "agents", "tab": "tools", "anchor": "foundTools", "words": "mcp servers command line tools cli detected rescan turn on"},
{"action": "communalSkillsHere", "label": "Skills from communal", "page": "agents", "tab": "tools", "anchor": "fromCommunal", "words": "shared communal skills exclude include"},
{"action": "ownSkills", "label": "Its own skills", "page": "agents", "tab": "tools", "anchor": "ownSkills", "words": "own skills add a skill folder rescan"},
{"action": "howToSkill", "label": "How to write a skill", "page": "agents", "tab": "tools", "anchor": "howToSkill", "words": "write make a new skill SKILL.md"},
{"action": "role", "label": "Role", "page": "agents", "tab": "personality", "anchor": "personaRole", "words": "role what it is for job purpose other agents see"},
{"action": "personality", "label": "Personality", "page": "agents", "tab": "personality", "anchor": "personaText", "words": "personality tone manner character traits warm dry brief formal examples history"},
{"action": "instructions", "label": "Standing instructions", "page": "agents", "tab": "personality", "anchor": "personaInstructions", "words": "instructions rules system prompt always tell it history"},
{"action": "tryIt", "label": "Try it", "page": "agents", "tab": "personality", "anchor": "personaTry", "words": "try it hear a sentence preview voice personality"},
{"action": "toldPreview", "label": "What it is told", "page": "agents", "tab": "personality", "anchor": "personaTold", "words": "what it is told prompt preview refresh read only"},
{"action": "agentNotes", "label": "An agent's notes", "page": "agents", "tab": "notes", "anchor": "agentNotes", "words": "notes memory what it can look up new note share take away history restore"},
{"action": "commandLine", "label": "Command line", "page": "agents", "tab": "advanced", "anchor": "launchCommand", "words": "command line launch how it starts process what is running", "when": "the service is running"},
{"action": "startFresh", "label": "Start fresh", "page": "agents", "tab": "advanced", "anchor": "startFresh", "words": "start fresh new conversation end session forget"},
{"action": "mcpServers", "label": "MCP servers", "page": "agents", "tab": "advanced", "anchor": "mcpServers", "words": "mcp servers connected running tools"},
{"action": "promptSent", "label": "What it is sent", "page": "agents", "tab": "advanced", "anchor": "promptSent", "words": "prompt system prompt what it is told sent characters tokens"},
{"action": "recentLog", "label": "Recent log", "page": "agents", "tab": "advanced", "anchor": "recentLog", "words": "log journal errors turns full log"},
{"action": "recentDecisions", "label": "Recent permission decisions", "page": "agents", "tab": "advanced", "anchor": "recentDecisions", "words": "permission decisions allowed refused audit history"},
{"action": "openFolder", "label": "Open its folder", "page": "agents", "tab": "advanced", "anchor": "openFolder", "words": "folder files id where on disk"},
{"action": "exportAgent", "label": "Export an agent", "page": "agents", "tab": "advanced", "anchor": "exportAgent", "words": "export copy save downloads backup"},
{"action": "duplicateAgent", "label": "Duplicate an agent", "page": "agents", "tab": "advanced", "anchor": "duplicateAgent", "words": "duplicate clone copy agent"},
{"action": "resetAgent", "label": "Reset to defaults", "page": "agents", "tab": "advanced", "anchor": "resetAgent", "words": "reset defaults start over", "when": "it is not the main agent"},
{"action": "removeAgent", "label": "Remove an agent", "page": "agents", "tab": "advanced", "anchor": "removeAgent", "words": "remove delete agent trash", "when": "it is not the main agent"},
{"action": "allAgents", "label": "All agents", "page": "agents", "tab": "all", "anchor": "allAgents", "words": "all agents overview list every agent order reorder"},
{"action": "trashedAgents", "label": "Removed agents (trash)", "page": "agents", "tab": "all", "anchor": "agentTrash", "words": "trash restore removed deleted agents undo"},
{"action": "strayFolders", "label": "Folders with no agent", "page": "agents", "tab": "all", "anchor": "strayFolders", "words": "orphan stray leftover folders", "when": "there is such a folder"},

{"key": "desktopTools", "label": "Desktop tools", "page": "communal", "tab": "tools", "anchor": "set-desktopTools", "words": "desktop tools windows screenshot hyprland every agent"},
{"key": "browserTools", "label": "Browser", "page": "communal", "tab": "tools", "anchor": "set-browserTools", "words": "browser chrome web every agent"},
{"key": "omarchySkill", "label": "Omarchy skill", "page": "communal", "tab": "tools", "anchor": "set-omarchySkill", "words": "omarchy skill every agent"},
{"key": "agentvoiceSkill", "label": "Agent Voice skills", "page": "communal", "tab": "tools", "anchor": "set-agentvoiceSkill", "words": "agent voice skill guide help every agent"},
{"key": "sharedTools", "label": "Tools found on this machine", "page": "communal", "tab": "tools", "anchor": "sharedToolsList", "words": "mcp servers detected found shared tools cli"},
{"key": "communalOff", "label": "Who gets Communal", "page": "communal", "tab": "who", "anchor": "communalWho", "words": "communal opt out who gets rules shared"},
{"key": "neverTouch", "label": "Never touch", "page": "communal", "tab": "rules", "anchor": "communalNever", "words": "never touch private files folders paths off limits forbidden list every agent"},
{"key": "communalSkills", "label": "Communal skills", "page": "communal", "tab": "skills", "anchor": "communalList", "words": "communal skills shared group every agent remove add search", "when": "the skills have been read"},

{"action": "noteReaders", "label": "Who gets each note", "page": "communal", "tab": "notes", "anchor": "noteGrid", "words": "notes readers share private every agent grid lock who reads"},
{"key": "crewLinks", "label": "Crew links", "page": "crew", "anchor": "crewMap", "words": "crew map links who may reach collaboration delegate"},
{"key": "crewQuarantine", "label": "Quarantine", "page": "crew", "anchor": "quarantineZone", "words": "quarantine isolate untrusted crew"},
{"key": "crewTeams", "label": "Teams", "page": "crew", "anchor": "crewTeams", "words": "crew teams group map outline"},

{"action": "textSize", "label": "Text size", "page": "window", "anchor": "textSize", "words": "font bigger smaller larger zoom scale settings window readability"},
{"action": "windowSize", "label": "Window size", "page": "window", "anchor": "windowGrip", "words": "resize drag corner bigger smaller settings window width height"},

{"action": "service", "label": "Voice service on or off", "page": "overview", "anchor": "serviceSwitch", "words": "service start stop turn off on power enable disable"},
{"action": "mute", "label": "Mute mic", "page": "overview", "anchor": "muteButton", "words": "mute unmute pause listening microphone deafen privacy"},

{"action": "diagnostics", "label": "Copy diagnostics", "page": "about", "anchor": "copyDiagnostics", "words": "diagnostics bug report help logs support"},
{"action": "updates", "label": "Check for updates", "page": "about", "anchor": "checkUpdates", "words": "update upgrade version new release"},
{"action": "setup", "label": "Run setup again", "page": "about", "anchor": "runSetup", "words": "setup first run wizard onboarding walk through start again"},
{"action": "tour", "label": "Take the tour", "page": "about", "anchor": "takeTour", "words": "tour walkthrough show me around guide help where is introduction"}
];
// END ENTRIES

// Lower case, letters and digits only, single spaces.
function norm(s) {
  return String(s || "").toLowerCase().replace(/[^a-z0-9]+/g, " ").trim()
}

function wordsOf(s) {
  var n = norm(s)
  return n === "" ? [] : n.split(" ")
}

// How well one query word fits one candidate, 0 for not at all. A word of the
// label counts most, then a synonym, then the key, then the agent and page.
function tokenScore(t, c) {
  var best = 0
  for (var i = 0; i < c.labelWords.length; i++) {
    var w = c.labelWords[i]
    if (w === t) best = Math.max(best, 12)
    else if (w.indexOf(t) === 0) best = Math.max(best, 10)
    else if (t.length >= 3 && w.indexOf(t) > 0) best = Math.max(best, 5)
  }
  for (var j = 0; j < c.synonyms.length; j++) {
    var s = c.synonyms[j]
    if (s === t) best = Math.max(best, 8)
    else if (s.indexOf(t) === 0) best = Math.max(best, 6)
  }
  if (t.length >= 3 && c.keyNorm.indexOf(t) >= 0) best = Math.max(best, 4)
  for (var k = 0; k < c.agentWords.length; k++)
    if (c.agentWords[k].indexOf(t) === 0) best = Math.max(best, 4)
  for (var m = 0; m < c.pageWords.length; m++)
    if (c.pageWords[m].indexOf(t) === 0) best = Math.max(best, 2)
  return best
}

// "window" is not a page: its two controls, the text size in the title row
// and the resize corner, are on every one.
function pageLabel(pages, id) {
  if (id === "window") return "Settings window"
  for (var i = 0; i < pages.length; i++) if (pages[i].id === id) return String(pages[i].label)
  return id
}

var TAB_LABELS = { "all": "All", "tools": "Tools & skills", "advanced": "Advanced", "who": "Who gets it",
                   "setup": "Setup", "personality": "Personality", "notes": "Notes", "chats": "Chats",
                   "rules": "Rules", "skills": "Skills", "preview": "Preview" }

// The application agents' own results, from the list the page itself reads
// (`agentvoice app list --json --page`): each agent, what its Access holds,
// and every part its settings file draws. All its words are a manifest's:
// they are matched and drawn as plain text and go nowhere else.
var APP_ACCESS = [
{"label": "Listen for its wake phrase", "anchor": "applisten:", "words": "listen wake phrase voice silent"},
{"label": "Runs on, model and effort", "anchor": "appmodel:", "words": "program backend model effort thinking"},
{"label": "Permission", "anchor": "applevel:", "words": "permission level trust ask edits trusted"},
{"label": "Who may ask it", "anchor": "applinks:", "words": "links crew map who can use it"},
{"label": "Revoke its approval", "anchor": "revoke:", "words": "revoke approval take back stop"},
{"label": "Remove it", "anchor": "remove:", "words": "remove delete uninstall"}
]

function appEntries(rows) {
  var out = []
  var list = rows || []
  for (var i = 0; i < list.length; i++) {
    var a = list[i] || {}
    var id = String(a.id || "")
    if (!/^[a-z0-9][a-z0-9-]{0,47}$/.test(id)) continue
    var name = plainWords(a.name) || id
    out.push({ id: id, name: name, label: name, anchor: "app:" + id, tab: "", section: "",
               when: "", words: "application agent approve approval about " + plainWords(a.wakePhrase) })
    if (a.state === "refused") continue
    for (var k = 0; k < APP_ACCESS.length; k++) {
      var f = APP_ACCESS[k]
      out.push({ id: id, name: name, label: f.label, anchor: f.anchor + id, tab: "access", section: "Access",
                 when: a.state === "approved" ? "" : "it is approved", words: f.words })
    }
    // Only on a program that can't hold it to everything.
    if (a.askAnyway && typeof a.askAnyway === "object")
      out.push({ id: id, name: name, label: "Let my agents ask it anyway", anchor: "askAnyway:" + id, tab: "access",
                 section: "Access", when: a.state === "approved" ? "" : "it is approved", words: "other agents ask antigravity switch" })
    var sections = a.settings && a.settings.page ? a.settings.page.sections : []
    // A part may need a switch that stands in another box.
    var labels = {}
    for (var u = 0; sections && u < sections.length; u++) {
      var every = (sections[u] || {}).parts || []
      for (var v = 0; v < every.length; v++) labels[every[v].key] = plainWords(every[v].label)
    }
    for (var n = 0; sections && n < sections.length; n++) {
      var box = sections[n] || {}
      var parts = box.parts || []
      // A box that is for one watch shows once a watch is picked.
      var perItem = box["for"] !== undefined
      for (var m = 0; m < parts.length; m++) {
        var p = parts[m] || {}
        var label = plainWords(p.label) || plainWords(box.title)
        if (typeof p.key !== "string" || p.key === "" || label === "") continue
        var needs = typeof p.needs === "string" && labels[p.needs] ? labels[p.needs] : ""
        var when = []
        if (perItem) when.push("one of its watches is picked")
        if (needs !== "") when.push("“" + needs + "” is on")
        out.push({ id: id, name: name, label: label, anchor: "part:" + p.key, tab: "", section: plainWords(box.title),
                   when: when.join(" and "),
                   words: plainWords(box.title) + " " + plainWords(p.help) + " " + plainWords(p.action) + " " + plainWords(p.stop) })
      }
    }
  }
  return out
}

function plainWords(v) { return typeof v === "string" ? v.replace(/[\u0000-\u001f]+/g, " ").trim().slice(0, 120) : "" }

// Every result there could be: an entry per setting, the agent ones once per
// agent, and each page by its own name. `pages` is Settings.pages
// ([{id, label}]); `agents` is [{id, label}], the main agent first as "main".
function candidates(pages, agents, apps) {
  var out = []
  function add(e, agent, agentLabel, order, at) {
    var page = String(e.page)
    var path = [pageLabel(pages, page)]
    if (agentLabel) path.push(agentLabel)
    if (e.tab) path.push(TAB_LABELS[e.tab] || e.tab)
    if (e.advanced) path.push("Advanced")
    var keyText = e.key || e.field || e.action || ""
    out.push({
      label: String(e.label), page: page, agent: agent || "", tab: String(e.tab || ""),
      anchor: String(e.anchor || ""), when: String(e.when || ""), key: keyText, at: at,
      kind: e.action ? "action" : "setting", path: path.join(" › "), order: order,
      labelWords: wordsOf(e.label), synonyms: wordsOf(e.words), keyNorm: norm(keyText).replace(/ /g, ""),
      agentWords: wordsOf(agentLabel), pageWords: wordsOf(pageLabel(pages, page))
    })
  }
  for (var i = 0; i < ENTRIES.length; i++) {
    var e = ENTRIES[i]
    if (e.field !== undefined) {
      for (var a = 0; a < agents.length; a++) {
        var ag = agents[a]
        if (ag.id === "main" && e.key === undefined) continue
        add(e, ag.id, ag.label, i, ag.at)
      }
    } else {
      add(e, e.agent || "", e.agent === "main" && agents.length > 0 ? agents[0].label : "", i)
    }
  }
  var mine = appEntries(apps)
  for (var x = 0; x < mine.length; x++) {
    var m = mine[x]
    var where = [pageLabel(pages, "appagents"), m.name]
    if (m.section) where.push(m.section)
    out.push({ label: m.label, page: "appagents", agent: m.id, tab: m.tab, anchor: m.anchor, when: m.when,
               key: "", kind: "setting", path: where.join(" › "), order: ENTRIES.length + x,
               labelWords: wordsOf(m.label), synonyms: wordsOf(m.words), keyNorm: "",
               agentWords: wordsOf(m.name), pageWords: wordsOf(pageLabel(pages, "appagents")) })
  }
  for (var p = 0; p < pages.length; p++) {
    out.push({ label: String(pages[p].label), page: String(pages[p].id), agent: "", tab: "",
               anchor: "", when: "", key: "", kind: "page", path: "Page", order: -1,
               labelWords: wordsOf(pages[p].label), synonyms: [], keyNorm: "",
               agentWords: [], pageWords: [] })
  }
  return out
}

// The best `limit` results for `query`, best first. Every word of the query
// must fit somewhere; a label that starts with the whole query comes first.
function search(query, pages, agents, limit, apps) {
  var q = wordsOf(query)
  if (q.length === 0) return []
  var whole = norm(query)
  var all = candidates(pages || [], agents || [], apps || [])
  var scored = []
  for (var i = 0; i < all.length; i++) {
    var c = all[i]
    var total = 0
    var fits = true
    for (var t = 0; t < q.length && fits; t++) {
      var s = tokenScore(q[t], c)
      if (s === 0) fits = false
      total += s
    }
    if (!fits) continue
    var label = norm(c.label)
    if (label === whole) total += 30
    else if (label.indexOf(whole) === 0) total += 20
    if (c.kind === "page") total += 1
    scored.push({ c: c, score: total })
  }
  scored.sort(function(x, y) {
    if (y.score !== x.score) return y.score - x.score
    return x.c.order - y.c.order
  })
  var out = []
  for (var j = 0; j < scored.length && out.length < (limit || 12); j++) {
    var r = scored[j].c
    out.push({ label: r.label, page: r.page, agent: r.agent, tab: r.tab, anchor: r.anchor,
               when: r.when, key: r.key, kind: r.kind, path: r.path, at: r.at })
  }
  return out
}
