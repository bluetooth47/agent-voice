import QtQuick
import qs.Commons
import qs.Commons as Commons
import qs.Ui
import ".."
import "../ui"

// Setup (one agent, on the Agents page): who it is and what it runs on, its
// endpoint, what it may do, how it sounds, and what it says while it works.
//
// The page builds this again for each agent, with an `a` that stays on that
// agent for good, so nothing here is left over from another one and a write
// always lands where it was typed.
//
// Settings are per agent because each is a judgement about one program: a
// model name means something to one CLI and nothing to the next, and a
// permission level that followed `omarchy default agent` would hand the
// next agent a decision nobody made about it.
Column {
  id: page

  required property var s
  // The chosen agent (AgentContext.qml), read only.
  required property var a
  // On screen now. Every read and timer here waits for it.
  property bool active: false

  width: parent ? parent.width : 0

  // --- the agent, as this tab reads it -------------------------------------------
  readonly property bool isMain: a.isMain
  readonly property var entry: a.entry
  readonly property string label: a.label
  readonly property string wake: a.wake
  readonly property bool on: a.on
  readonly property bool listen: a.listen
  readonly property bool endpoint: a.endpoint
  // The program this tab's rows are about; the main agent's own one, which
  // an endpoint chosen and not yet filled in still leaves in place.
  readonly property string program: endpoint ? "endpoint" : a.program
  readonly property string model: a.model
  readonly property string effort: a.effort
  readonly property var info: a.info
  readonly property var efforts: isMain ? s.vEfforts : (Array.isArray(info.efforts) ? info.efforts : [])
  // Whether `efforts` is the daemon's answer for the model in force. An
  // extra agent the daemon has not built yet is listed with no efforts and
  // no posture, which says nothing about its model (Codex review, M5).
  readonly property bool effortsKnown: isMain ? s.serviceActive && s.vEffortsKnown
                                              : Array.isArray(info.efforts) && String(info.posture || "") !== ""
  readonly property var levels: a.levels
  readonly property string level: a.level
  readonly property string posture: a.posture
  readonly property string voice: a.voice
  readonly property string voiceHeard: a.voiceHeard
  readonly property int speed: a.speed
  // The pace ▶ Test asks for, by playSample's own rule (a speed out of
  // range plays at the main agent's), so its button knows its own sample.
  readonly property int testPace: a.speedHeard >= 50 && a.speedHeard <= 200 ? a.speedHeard : s.mainSpeed
  readonly property string projectDir: a.projectDir
  readonly property string narration: isMain ? String(s.setting("narration", "off")) : String(entry.narration || "")
  // Master plan M27: missing is on, and only a true is on
  // (runtime.speak_when_done_choice), so the switch never says more.
  readonly property bool speakWhenDone: isMain ? s.setting("mainSpeakWhenDone", true) === true
      : (entry.speakWhenDone === undefined || entry.speakWhenDone === true)
  // What it can announce at all, by program: tier 1 needs the crew tools
  // (Claude Code, Codex), tier 2 a process that outlives its turn.
  readonly property string speakWhenDoneHint: {
    if (endpoint) return "Nothing to announce: an endpoint does no work in the background."
    if (program === "claude")
      return "When its own background command or helper finishes, it says one short line without waiting for its name. When a task it gave another agent is done, it tells you what came of it. A notification appears either way. Only the notification while the screen is locked, the microphone is muted or notifications are silenced."
    if (program === "codex")
      return "When a task it gave another agent is done, it tells you what came of it without waiting for its name, and a notification appears. Codex's own background work ends with each turn, so there is none of that to announce."
    return "Nothing to announce for " + (s.programLabel(program) || "this program") + ": only Claude Code and Codex agents start work Agent Voice can see finish."
  }
  function modelProblem() {
    if (isMain && s.mainAgent === "") return "No default agent is set."
    if (isMain) return s.serviceActive && !s.vTakesModel ? s.mainAgent + " does not take a model from here." : ""
    return info.takes_model === false ? s.programLabel(program) + " does not take a model from here." : ""
  }
  readonly property var programChoices: s.programOptions.map(function(o) {
    return o.value === "endpoint" ? { value: "endpoint", label: "OpenAI-compatible endpoint" } : o })

  // --- open questions ----------------------------------------------------------------
  // "Other…" picked in the model list: shows the box to type one in.
  property bool customModel: false
  onProgramChanged: customModel = false
  // A move to "trusted" waits here for a second click.
  property bool trustPending: false

  // --- every write, by field ----------------------------------------------------------
  // Each key and each field is named, so the page that writes it says so in
  // its source (test_settings_pages.py's FIELD_HOMES reads these). Values
  // arrive already cleaned by the control.
  function write(field, value) {
    if (a.isMain) {
      switch (field) {
      case "label": s.put("mainName", value); break
      case "name": s.put("phrase", value); break
      case "agent": runOn(value); break
      case "model": s.putMap("agentModels", s.mainAgent, value); break
      case "effort": s.putMap("agentEfforts", s.mainAgent, value); break
      case "level": s.putMap("permissions", s.mainAgent, value); break
      case "voice": s.put("voice", value); s.chooseVoice(value); break
      case "speed": s.put("voiceSpeed", value); break
      case "narration": s.put("narration", value); break
      case "projectDir": s.put("projectDir", value); break
      case "speakWhenDone": s.put("mainSpeakWhenDone", value); break
      }
      return
    }
    var index = a.index
    if (index < 0) return               // removed while a box here was open
    switch (field) {
    case "label": s.updateAgent(index, "label", value); break
    case "name": s.updateAgent(index, "name", value); break
    case "agent": s.updateAgent(index, "agent", value); break
    case "model": s.updateAgent(index, "model", value); break
    case "effort": s.updateAgent(index, "effort", value); break
    case "level": s.updateAgent(index, "level", value); break
    case "voice": s.updateAgent(index, "voice", value); s.chooseVoice(value); break
    case "speed": s.updateAgent(index, "speed", value); break
    case "narration": s.updateAgent(index, "narration", value); break
    case "projectDir": s.updateAgent(index, "projectDir", value); break
    // On is the default for both, so it is left out; only false is written
    // (anything else the daemon reads as off).
    case "speakWhenDone": s.updateAgent(index, "speakWhenDone", value === true ? undefined : false); break
    case "listen": s.updateAgent(index, "listen", value === true ? undefined : false); break
    }
  }
  // The EndpointEditor's edited(key, value), for the main agent; an extra
  // agent's goes straight to updateAgent with the key it was given.
  function putMainEndpoint(key, value) {
    switch (key) {
    case "endpointUrl": s.put("endpointUrl", value); break
    case "endpointModel": s.put("endpointModel", value); break
    case "endpointIsAgent": s.put("endpointIsAgent", value); break
    case "endpointTimeoutS": s.put("endpointTimeoutS", value); break
    case "endpointHistoryTurns": s.put("endpointHistoryTurns", value); break
    }
  }
  // "Runs on" for the main agent. An endpoint is only chosen, on the
  // overlay, until it has an address: a half-filled one is not in use.
  function runOn(v) {
    if (v === "endpoint") { s.mainEndpointChosen = true; return }
    s.mainEndpointChosen = false
    var program = v === "omarchy" ? "" : v
    if (program !== String(s.setting("mainProgram", ""))) s.put("mainProgram", program)
    // Clearing both is what hands the turn back from an endpoint.
    if (String(s.setting("endpointUrl", "")) !== "") s.put("endpointUrl", "")
    if (String(s.setting("endpointModel", "")) !== "") s.put("endpointModel", "")
  }

  CardGrid {
    width: parent.width

    // --- Identity --------------------------------------------------------------
    Card {
      // Lit by the tour (ui/TourSteps.js), as are the next two.
      objectName: "agentIdentity"
      title: "Identity"
      foreground: page.s.foreground
      fontFamily: page.s.fontFamily

      Text {
        width: parent.width
        visible: page.isMain
        wrapMode: Text.WordWrap
        text: "Always on: something has to answer “" + page.s.activePhrase + "”."
        textFormat: Text.PlainText
        color: page.s.dim
        font.family: page.s.fontFamily
        font.pixelSize: Style.font.caption
      }
      Text {
        width: parent.width
        visible: page.isMain
        wrapMode: Text.WordWrap
        text: "To silence everything, mute the microphone or stop the service."
        textFormat: Text.PlainText
        color: page.s.dim
        font.family: page.s.fontFamily
        font.pixelSize: Style.font.caption
      }

      // Name and wake phrase side by side when the card is wide enough.
      Grid {
        id: names
        width: parent.width
        columns: width >= Style.space(200) ? 2 : 1
        columnSpacing: Style.space(10)
        rowSpacing: Style.space(8)
        readonly property real cell: columns === 2 ? (width - columnSpacing) / 2 : width

        SettingRow {
          objectName: "agent-label"
          width: names.cell
          stacked: true
          label: "Name"
          hint: "Shown on screen."
          help: "What it is called on screen, in saved chats and in the Agents panel. Any text, " +
                "up to 40 characters. Empty uses the wake phrase."
          changed: page.isMain ? page.s.changed("mainName") : page.s.cleanLabel(page.entry.label) !== ""
          foreground: page.s.foreground
          fontFamily: page.s.fontFamily
          onReset: page.isMain ? page.s.resetKey("mainName") : page.write("label", "")
          TextField {
            text: page.isMain ? String(page.s.setting("mainName", "")) : page.s.cleanLabel(page.entry.label)
            placeholderText: page.s.capitalised(page.wake) || "a name to show"
            foreground: page.s.foreground
            font.family: page.s.fontFamily
            onEditingFinished: {
              var v = page.s.cleanLabel(text)
              var was = page.isMain ? String(page.s.setting("mainName", "")) : page.s.cleanLabel(page.entry.label)
              if (v !== was) page.write("label", v)
            }
          }
        }

        SettingRow {
          objectName: "agent-name"
          width: names.cell
          stacked: true
          label: "Wake phrase"
          hint: page.isMain && page.s.owwLive ? "A wake model, below." : "What wakes it."
          help: (page.isMain ? "What you say to start a turn with this agent, such as a name. "
                            : "What you say to wake it. Changing it keeps the conversation. ") +
                "One to three plain words; Enter saves."
          changed: page.isMain && !page.s.owwLive && page.s.changed("phrase")
          foreground: page.s.foreground
          fontFamily: page.s.fontFamily
          onReset: page.s.resetKey("phrase")
          TextField {
            visible: !(page.isMain && page.s.owwLive)
            text: page.isMain ? page.s.setting("phrase", "hey computer") : page.wake
            placeholderText: page.isMain ? "a name or phrase — the words that wake it" : "the word that wakes it"
            foreground: page.s.foreground
            font.family: page.s.fontFamily
            onEditingFinished: {
              var v = text.trim().toLowerCase().replace(/\s+/g, " ")
              if (page.isMain) {
                // The main phrase is checked here; an extra agent's is
                // saved as typed and its header says what is wrong.
                if (!/^[a-z']+( [a-z']+){0,2}$/.test(v)) { text = page.s.setting("phrase", "hey computer"); return }
                if (v !== page.s.setting("phrase", "hey computer")) page.write("name", v)
              } else if (v !== page.wake) page.write("name", v)
            }
          }
          Text {
            visible: page.isMain && page.s.owwLive
            text: page.s.capitalised(page.s.activePhrase)
            textFormat: Text.PlainText
            color: page.s.foreground
            font.family: page.s.fontFamily
            font.pixelSize: Style.font.body
          }
        }
      }

      ToggleRow {
        objectName: "agent-listen"
        width: parent.width
        visible: !page.isMain
        label: "Listen for its wake phrase"
        hint: page.listen
              ? "Off takes “" + page.wake + "” out of the wake engine. Typing, Talk in the popup and linked agents still reach it."
              : "Not listening for “" + page.wake + "”. Typing, Talk in the popup and linked agents still reach it."
        disabledReason: page.on ? "" : "This agent is switched off."
        checked: page.listen
        foreground: page.s.foreground
        fontFamily: page.s.fontFamily
        onToggled: page.write("listen", !page.listen)
      }

      // One dropdown per engine rather than one that swaps its options:
      // swapping left the previous engine's value displayed.
      SettingRow {
        objectName: "set-owwModel"
        width: parent.width
        visible: page.isMain && page.s.owwLive
        stacked: true
        label: "Wake model"
        hint: "Only these ship pretrained. Another phrase means training your own model, on the Listening page."
        changed: page.s.changed("owwModel")
        foreground: page.s.foreground
        fontFamily: page.s.fontFamily
        onReset: page.s.resetKey("owwModel")
        Dropdown {
          showLabel: false
          fontFamily: page.s.fontFamily
          foreground: page.s.foreground
          options: page.s.owwOptions
          value: page.s.setting("owwModel", "hey_mycroft")
          onChanged: function(v) { page.s.put("owwModel", v) }
        }
      }

      SettingRow {
        objectName: "agent-program"
        width: parent.width
        stacked: true
        label: "Runs on"
        hint: page.endpoint ? "Any OpenAI-compatible endpoint: Ollama, LM Studio, vLLM, OpenAI, xAI, Hermes."
              : page.isMain && page.a.runsOn === "omarchy" ? "Omarchy's default, which `omarchy default agent` changes."
              : "Its own program, whatever Omarchy's default agent is."
        changed: page.isMain ? (page.a.runsOn !== "omarchy") : page.program !== "claude"
        foreground: page.s.foreground
        fontFamily: page.s.fontFamily
        onReset: { page.customModel = false; page.write("agent", page.isMain ? "omarchy" : "claude") }
        // A dropdown: seven choices do not fit on one row of chips.
        Dropdown {
          width: parent.width
          showLabel: false
          options: page.isMain
                   ? [{ value: "omarchy", label: "Omarchy's default" +
                        (page.s.defaultAgent ? " (" + page.s.programLabel(page.s.defaultAgent) + ")" : "") }]
                     .concat(page.programChoices)
                   : page.programChoices
          value: page.a.runsOn
          foreground: page.s.foreground
          fontFamily: page.s.fontFamily
          onChanged: function(v) {
            if (v === page.a.runsOn) return
            page.customModel = false
            page.write("agent", v)
          }
        }
      }

      // The model and its effort, joined: effort means nothing without the
      // model it belongs to. Only the levels the model in force takes,
      // which the daemon publishes.
      SettingRow {
        objectName: "agent-model"
        width: parent.width
        visible: !page.endpoint
        stacked: true
        label: "Model"
        // An effort saved that the model in force does not take: the
        // picker shows it as saved, so "Default" clears it, and when the
        // model takes no effort at all the reset link does (Codex review,
        // M5; the old Effort row had a reset of its own).
        readonly property bool staleEffort: page.effort !== "" && page.effortsKnown && page.efforts.indexOf(page.effort) < 0
        hint: staleEffort
              ? (page.efforts.length > 0 ? "⚠  The effort saved is not one this model takes, so the default is in use."
                                        : "⚠  An effort is saved, and this model takes none: reset clears it.")
              : "Only for voice. A new model starts a new conversation; effort keeps it."
        changed: staleEffort
        onReset: page.write("effort", "")
        help: "Your other sessions keep their own model. Effort is how hard it thinks before answering."
        foreground: page.s.foreground
        fontFamily: page.s.fontFamily
        Column {
          width: parent.width
          spacing: Style.space(6)
          ModelPicker {
            // Never wider than the card: a long model name elides, and the
            // effort half stays in reach.
            width: Math.min(implicitWidth, parent.width)
            models: page.s.agentModelChoices(page.program, page.model)
            model: page.customModel ? "__other__" : page.model
            modelReason: page.modelProblem()
            efforts: page.efforts.length > 0 ? page.s.effortChoices(page.efforts) : []
            effort: page.effort
            effortReason: page.efforts.length > 0 ? ""
                          : page.s.serviceActive ? "This model takes no effort level."
                          : "Shown once the service is running, for a model that takes one."
            foreground: page.s.foreground
            accent: page.s.accent
            fontFamily: page.s.fontFamily
            onModelCommitted: function(v) {
              if (v === "__other__") { page.customModel = true; return }
              page.customModel = false
              if (v !== page.model) page.write("model", v)
            }
            onEffortCommitted: function(v) { if (v !== page.effort) page.write("effort", v) }
          }
          TextField {
            width: parent.width
            visible: page.customModel
            text: page.model
            placeholderText: "type a model name or full model id"
            foreground: page.s.foreground
            font.family: page.s.fontFamily
            onEditingFinished: {
              if (text.trim() !== page.model) page.write("model", text.trim())
            }
          }
          Text {
            width: parent.width
            wrapMode: Text.WordWrap
            visible: page.model !== ""
                     && !/^[A-Za-z0-9][A-Za-z0-9._:\/@\[\]-]{0,127}$/.test(page.model)
            text: "⚠  Not accepted as a model name, so the default is in use."
            color: page.s.urgent
            font.family: page.s.fontFamily
            font.pixelSize: Style.font.caption
          }
        }
      }
    }

    // --- Endpoint (endpoint agents only) -----------------------------------------
    // The model, effort, permission and folder rows do not apply to one:
    // agentvoice offers an endpoint no tools.
    Card {
      objectName: "agent-endpoint"
      visible: page.endpoint
      title: "Endpoint"
      foreground: page.s.foreground
      fontFamily: page.s.fontFamily

      EndpointEditor {
        width: parent.width
        url: String(page.isMain ? page.s.setting("endpointUrl", "") : (page.entry.endpointUrl || ""))
        model: String(page.isMain ? page.s.setting("endpointModel", "") : (page.entry.endpointModel || ""))
        isAgent: page.isMain ? page.s.setting("endpointIsAgent", false) === true : page.entry.endpointIsAgent === true
        timeoutS: Number(page.isMain ? page.s.setting("endpointTimeoutS", 0) : (page.entry.endpointTimeoutS || 0))
        historyTurns: page.isMain ? Number(page.s.setting("endpointHistoryTurns", 8))
                      : page.entry.endpointHistoryTurns === undefined ? 8 : Number(page.entry.endpointHistoryTurns)
        foreground: page.s.foreground
        urgent: page.s.urgent
        fontFamily: page.s.fontFamily
        onEdited: function(key, value) { if (page.isMain) page.putMainEndpoint(key, value); else if (page.a.index >= 0) page.s.updateAgent(page.a.index, key, value) }
      }
      // An extra agent's endpoint has no folder of ours (the daemon reports
      // it as not governed), so this always applies to one.
      Text {
        width: parent.width
        wrapMode: Text.WordWrap
        visible: !page.isMain || page.s.vOverriding !== "" || !page.s.vGoverned
        text: (page.isMain && page.s.vOverriding !== ""
               ? "⚠  Answering instead of " + page.s.vOverriding + ", Omarchy's default. " : "⚠  ") +
              "It works on its own machine, in a directory it chooses: the project " +
              "folder and permission level here reach nothing over there. Restrain " +
              "it where it runs."
        textFormat: Text.PlainText
        color: page.s.urgent
        font.family: page.s.fontFamily
        font.pixelSize: Style.font.caption
      }
    }

    // --- Permissions -----------------------------------------------------------
    // The directory and what is allowed in it are one decision, not two: a
    // permission level with no root to apply to means nothing.
    Card {
      objectName: "agentPermissions"
      visible: !page.endpoint
      title: "Permissions"
      foreground: page.s.foreground
      fontFamily: page.s.fontFamily

      SettingRow {
        objectName: "agent-level"
        width: parent.width
        stacked: true
        label: "Level"
        hint: page.level === "trusted"
              ? (page.isMain ? "Nothing is asked. A spoken sentence can edit files and run commands here with nothing able to stop it."
                            : "Nothing is asked. A sentence starting with “" + page.wake + "” can edit files and run commands in its folder.")
              : page.level === "edits"
                ? "Source files in its folder are edited without asking. Commands, the network and anything outside still ask."
                : page.levels.indexOf("edits") < 0 && page.s.serviceActive
                  ? (page.isMain ? page.s.mainAgent : page.s.programLabel(page.program)) +
                    " cannot put a question on screen, so it is held read-only and may refuse work rather than ask."
                  : "Every change is asked about on screen. An unanswered question is denied." +
                    (page.isMain ? "" : " Its own level: what you allow the main agent does not carry over.")
        help: (page.posture !== "" ? "In force: " + page.posture + ".\n\n" : "") +
              "Reading is free except for keys, credentials and shell history. Under " +
              "“edits”, files that make something else run — .git/hooks, .envrc, " +
              ".claude/settings.json — still ask. Your home directory is not accepted " +
              "as a project: it holds the file this level is stored in."
        disabledReason: page.isMain && page.s.mainAgent === "" ? "No default agent is set." : ""
        foreground: page.s.foreground
        fontFamily: page.s.fontFamily
        Column {
          width: parent.width
          spacing: Style.space(6)
          SegmentedChoice {
            wrap: true
            width: parent.width
            options: page.s.levelChoices(page.levels)
            value: page.trustPending ? "trusted" : page.level
            foreground: page.s.foreground
            accent: page.level === "trusted" ? page.s.urgent : page.s.accent
            fontFamily: page.s.fontFamily
            onCommitted: function(v) {
              if (v === "trusted") { page.trustPending = true; return }
              page.trustPending = false
              page.write("level", v)
            }
          }
          Flow {
            width: parent.width
            visible: page.trustPending
            spacing: Style.space(10)
            Text {
              width: Math.min(implicitWidth, parent.width)
              wrapMode: Text.WordWrap
              text: page.isMain ? "Let a spoken sentence run anything here?"
                               : "Let a spoken sentence run anything in its folder?"
              color: page.s.urgent
              font.family: page.s.fontFamily
              font.pixelSize: Style.font.caption
            }
            ActionButton {
              text: "Trust it"
              bordered: true
              foreground: page.s.urgent
              accent: page.s.urgent
              fontFamily: page.s.fontFamily
              onClicked: { page.trustPending = false; page.write("level", "trusted") }
            }
            ActionButton {
              text: "Cancel"
              bordered: true
              foreground: page.s.foreground
              fontFamily: page.s.fontFamily
              onClicked: page.trustPending = false
            }
          }
        }
      }

      SettingRow {
        objectName: "agent-projectDir"
        width: parent.width
        stacked: true
        label: "Project folder"
        hint: "Where it works. A new folder starts a new conversation."
        help: "History is kept per project, so changing the folder starts afresh."
        changed: page.isMain ? page.s.changed("projectDir") : page.projectDir !== ""
        foreground: page.s.foreground
        fontFamily: page.s.fontFamily
        onReset: page.isMain ? page.s.resetKey("projectDir") : page.write("projectDir", "")
        TextField {
          text: page.projectDir
          placeholderText: page.isMain ? "~  (your home directory)" : "its folder  (empty: your home directory)"
          foreground: page.s.foreground
          font.family: page.s.fontFamily
          onEditingFinished: {
            if (text !== page.projectDir) page.write("projectDir", text.trim())
          }
        }
      }
    }

    // --- Voice -----------------------------------------------------------------
    Card {
      title: "Voice"
      foreground: page.s.foreground
      fontFamily: page.s.fontFamily

      SettingRow {
        objectName: "agent-voice"
        width: parent.width
        stacked: true
        label: "Voice"
        // "" (same as the main agent) is never missing: the main voice is
        // what it would download, and that row says so on its own agent.
        hint: page.voice !== "" && page.s.voiceMissing(page.voice) ? "Not on this machine yet — choosing it downloads it (about " + page.s.voiceMb(page.voice) + "MB)."
              : !page.isMain && page.voice === "" ? "Follows the main agent (" + page.s.voiceName(page.s.mainVoice) + ")."
              : "Which voice it speaks in."
        disabledReason: page.s.mainSpeaks ? "" : "Replies are not spoken."
        changed: page.isMain ? page.s.changed("voice") : page.voice !== ""
        foreground: page.s.foreground
        fontFamily: page.s.fontFamily
        onReset: {
          if (page.isMain) { page.s.resetKey("voice"); page.s.chooseVoice(page.s.defaults.voice || "") }
          else page.write("voice", "")
        }
        Row {
          width: parent.width
          spacing: Style.space(8)
          Dropdown {
            width: parent.width - testButton.width - parent.spacing
            showLabel: false
            fontFamily: page.s.fontFamily
            foreground: page.s.foreground
            options: page.isMain ? page.s.voiceOptions
                                : [{ label: "Same as the main agent", value: "" }].concat(page.s.voiceOptions)
            value: page.voice
            onChanged: function(v) { if (v !== page.voice) page.write("voice", v) }
          }
          // About a minute of the voice it would speak in, at its own pace.
          ActionButton {
            id: testButton
            readonly property bool playing: page.s.samplePlaying === page.voiceHeard && page.s.samplePace === page.testPace
            anchors.verticalCenter: parent.verticalCenter
            text: playing ? "■ Stop" : "▶ Test"
            bordered: true
            focusable: true
            enabled: page.s.mainSpeaks && !page.s.voiceMissing(page.voiceHeard)
            tooltipText: !page.s.mainSpeaks ? "Replies are not spoken."
                         : page.s.voiceMissing(page.voiceHeard) ? "Not on this machine yet."
                         : playing ? "Stop the sample" : "Hear about a minute of this voice at its speed"
            foreground: page.s.foreground
            fontFamily: page.s.fontFamily
            onClicked: page.s.playSample(page.voiceHeard, page.testPace)
          }
        }
      }

      // Choosing the voice already starts the download. This is for
      // afterwards: a download declined, a terminal closed, no network at
      // the time. Without it the only way back would be to pick a
      // different voice and pick this one again.
      Column {
        width: parent.width
        spacing: Style.space(6)
        visible: page.voice !== "" && page.s.voiceMissing(page.voice)

        Text {
          width: parent.width
          wrapMode: Text.WordWrap
          text: "“" + page.s.voiceName(page.voice) + "” is not on this machine, so it is " +
                "speaking in one that is."
          textFormat: Text.PlainText
          color: page.s.urgent
          font.family: page.s.fontFamily
          font.pixelSize: Style.font.caption
        }
        ActionButton {
          // Names the voice, as the dropdown does. Passing no name left it
          // to install.sh to read the setting, which is a race the flag
          // exists to avoid.
          text: "Try the download again…"
          bordered: true
          foreground: page.s.foreground
          fontFamily: page.s.fontFamily
          onClicked: page.s.fetchVoice(page.voice)
        }
      }

      SliderRow {
        saveWhenGone: true
        objectName: page.isMain ? "agent-speed" : ""
        width: parent.width
        visible: page.isMain
        foreground: page.s.foreground; fontFamily: page.s.fontFamily
        label: "Speaking speed"
        hint: "Agents set to \"same as the main agent\" follow this one."
        help: "A percent of the voice's natural pace: 100 is as recorded, 150 is half " +
              "again as fast. Piper stretches or squeezes each sound, so it stays the " +
              "same voice rather than going higher. Takes effect from the next reply " +
              "with nothing reloaded. Double-click the slider for 100."
        enabled: page.s.mainSpeaks
        value: page.s.setting("voiceSpeed", 100)
        defaultValue: page.s.defaults.voiceSpeed !== undefined ? page.s.defaults.voiceSpeed : 100
        changed: page.s.changed("voiceSpeed")
        minimum: 50; maximum: 200; stepSize: 5
        unit: "%"
        onCommitted: function(v) { page.write("speed", Math.round(v)) }
        onReset: page.s.resetKey("voiceSpeed")
      }

      SettingRow {
        objectName: page.isMain ? "" : "agent-speed"
        width: parent.width
        visible: !page.isMain
        stacked: true
        label: "Speaking speed"
        hint: page.speed > 0 ? "Its own pace, whatever the main agent's is."
                            : "Follows the main agent (" + page.s.mainSpeed + "%)."
        changed: page.speed > 0
        foreground: page.s.foreground
        fontFamily: page.s.fontFamily
        onReset: page.write("speed", 0)
        Column {
          width: parent.width
          spacing: Style.space(6)
          SegmentedChoice {
            width: parent.width
            wrap: true
            options: [
              { value: "main", label: "Same as the main agent" },
              { value: "own", label: "Its own" }
            ]
            value: page.speed > 0 ? "own" : "main"
            foreground: page.s.foreground
            fontFamily: page.s.fontFamily
            onCommitted: function(v) {
              if (v === "own" && page.speed === 0) page.write("speed", page.s.mainSpeed)
              else if (v === "main" && page.speed > 0) page.write("speed", 0)
            }
          }
          SliderRow {
            saveWhenGone: true
            width: parent.width
            visible: page.speed > 0
            foreground: page.s.foreground; fontFamily: page.s.fontFamily
            label: "Speed"
            value: page.speed > 0 ? page.speed : 100
            defaultValue: 100
            minimum: 50; maximum: 200; stepSize: 5
            unit: "%"
            onCommitted: function(v) {
              if (page.speed > 0 && Math.round(v) !== page.speed) page.write("speed", Math.round(v))
            }
          }
        }
      }

    }

    // --- While it works ----------------------------------------------------------
    Card {
      title: "While it works"
      foreground: page.s.foreground
      fontFamily: page.s.fontFamily

      // What the main agent does here is what the others follow, so it has no
      // "same as main". How long it stays quiet first is on Conversation.
      SettingRow {
        objectName: "agent-narration"
        width: parent.width
        stacked: true
        label: "Talk while it works"
        hint: !page.isMain && page.narration === "" ? "Follows the main agent (" + String(page.s.setting("narration", "off")) + ")."
              : page.narration === "detailed" ? "Names files, searches and pages: \"I'm reading Panel.qml.\""
              : page.narration === "brief" ? "Names the stage only: \"I'm running the tests.\""
              : "Silent between its first sentence and its answer."
        help: "Every sentence comes from a tool the agent really ran, never a guess. " +
              "It waits for a quiet stretch, spaces its sentences further apart as a " +
              "turn goes on, never repeats itself, and stops the moment the agent " +
              "starts talking. Secret files are \"a config file\" and a command line is " +
              "never read out. Claude Code and Codex report their tools; Gemini, " +
              "Antigravity, Copilot and endpoints do not, so they stay quiet. " +
              (page.isMain ? "Each other agent can choose for itself." : "Its own choice beats the main agent's.")
        changed: page.isMain ? page.s.changed("narration") : page.narration !== ""
        foreground: page.s.foreground
        fontFamily: page.s.fontFamily
        onReset: page.isMain ? page.s.resetKey("narration") : page.write("narration", "")
        SegmentedChoice {
          width: parent.width
          wrap: true
          options: (page.isMain ? [] : [{ value: "", label: "Same as main" }]).concat([
            { value: "off", label: "Off" },
            { value: "brief", label: "Brief" },
            { value: "detailed", label: "Detailed" }
          ])
          value: page.narration
          foreground: page.s.foreground
          fontFamily: page.s.fontFamily
          onCommitted: function(v) { if (v !== page.narration) page.write("narration", v) }
        }
      }

      // Master plan M27: speaking up when background work finishes.
      ToggleRow {
        objectName: "agent-speakWhenDone"
        width: parent.width
        label: "Speak up when work finishes"
        hint: page.speakWhenDoneHint
        checked: page.speakWhenDone
        foreground: page.s.foreground
        fontFamily: page.s.fontFamily
        onToggled: page.write("speakWhenDone", !page.speakWhenDone)
      }
    }
  }
}
