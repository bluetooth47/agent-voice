import QtQuick
import Quickshell.Io
import qs.Commons
import qs.Commons as Commons
import qs.Ui
import ".."
import "../ui"

// Personality (one agent, on the Agents page): its role, its personality with
// the trait chips and Try it, its standing instructions, and what it is told.
// Each file has one editor, here. Writes no setting.
Column {
  id: page

  required property var s
  // The chosen agent (AgentContext.qml), read only.
  required property var a
  // On screen now. Every read and timer here waits for it.
  property bool active: false

  width: parent ? parent.width : 0
  spacing: Style.space(16)

  // The agent, by the names this file uses.
  readonly property string target: a.agentId
  readonly property string name: a.label
  readonly property bool isMain: a.isMain
  readonly property bool reserved: a.reserved
  readonly property var entry: a.entry
  readonly property string program: a.program
  readonly property string watch: a.watch
  // Nothing is read until the tab has been opened once; after that its boxes
  // follow the chosen agent, on screen or not, so typed text is never lost.
  property bool seen: false
  readonly property string folderTarget: seen ? a.folderTarget : ""

  Text {
    width: parent.width
    visible: page.program === "endpoint" && page.a.endpointHost !== ""
    wrapMode: Text.WordWrap
    textFormat: Text.PlainText
    text: "Runs on an endpoint: everything under “What " + page.name + " is told” is sent to " +
          page.a.endpointHost + " with each request, the other agents' names and roles included."
    color: page.s.dim
    font.family: page.s.fontFamily
    font.pixelSize: Style.font.caption
  }

  // Each box: a name, one line on what it is for (the rest on hover),
  // starters while it is empty, the editor and its meter (phase M6).
  Column {
    width: parent.width
    spacing: Style.space(4)
    Text {
      text: "Role"
      textFormat: Text.PlainText
      color: page.s.foreground
      font.family: page.s.fontFamily
      font.pixelSize: Style.font.body
      font.bold: true
    }
    Hint {
      width: parent.width
      text: "What " + page.name + " is for. The other agents see it; " + page.name + " does not."
      detail: "One or two lines, such as “Quick answers and lookups; hand anything that needs " +
              "code to Theo.” Every other agent sees it in its list of agents here, as " +
              "information about " + page.name + ", never as instructions to follow."
      foreground: page.s.foreground
      fontFamily: page.s.fontFamily
    }
    StarterChips {
      width: parent.width
      visible: page.offerStarters(roleEditor)
      starters: page.starters.role || []
      foreground: page.s.foreground
      fontFamily: page.s.fontFamily
      onPicked: function(t) { roleEditor.fill(t) }
    }
    FileEditor {
      id: roleEditor
      target: page.folderTarget
      keeper: page.s.folders
      file: "role.md"
      limit: 300
      minHeight: Style.space(48)
      watch: page.watch
      placeholder: "e.g. Quick answers and lookups."
      foreground: page.s.foreground
      fontFamily: page.s.fontFamily
    }
  }

  Column {
    width: parent.width
    spacing: Style.space(4)
    Text {
      text: "Personality"
      textFormat: Text.PlainText
      color: page.s.foreground
      font.family: page.s.fontFamily
      font.pixelSize: Style.font.body
      font.bold: true
    }
    Hint {
      width: parent.width
      text: "Who " + page.name + " is: manner and tone. Told to it on every turn."
      detail: "Up to 1500 characters, told to " + page.name + " under “About you”. For what " +
              "it should do or remember, use its instructions below; for how it sounds, its " +
              "voice is on Setup.\n\nA change is told to it from its next turn, but " +
              "a conversation already under way keeps its history, and it may go on answering " +
              "as it has been. A new conversation starts with the change."
      foreground: page.s.foreground
      fontFamily: page.s.fontFamily
    }
    // The trait chips: one managed line at the top of personality.md,
    // rewritten by `agents traits apply` and saved by the editor below,
    // so typed text is never touched and the save keeps its stamp check.
    Repeater {
      model: page.traitRows
      Row {
        required property var modelData
        spacing: Style.space(8)
        Text {
          width: Style.space(76)
          height: Style.spacing.controlHeight
          verticalAlignment: Text.AlignVCenter
          text: modelData.label
          textFormat: Text.PlainText
          color: page.s.dim
          font.family: page.s.fontFamily
          font.pixelSize: Style.font.caption
        }
        ToggleChips {
          width: Math.max(implicitWidth, Style.space(200))
          accessibleName: modelData.label
          options: modelData.values.map(function(v) {
            return { value: v, label: v.charAt(0).toUpperCase() + v.slice(1),
                     disabledReason: page.traitsWhyNot }
          })
          chipStates: page.chipStates(modelData.id)
          foreground: page.s.foreground
          accent: page.s.accent
          urgent: page.s.urgent
          fontFamily: page.s.fontFamily
          onToggled: function(value, state) {
            page.setTrait(modelData.id, state === "on" ? value : null)
          }
        }
      }
    }
    Hint {
      width: parent.width
      text: page.traitsNote !== "" ? page.traitsNote
            : "The chips write one line at the top: “Traits: warm, brief, casual.”"
      tone: page.traitsNote !== "" ? "warn" : ""
      detail: "Only that line changes; everything you type below it is kept as it is. A " +
              "value you typed into the line yourself is kept too."
      foreground: page.s.foreground
      fontFamily: page.s.fontFamily
    }
    StarterChips {
      width: parent.width
      visible: page.offerStarters(personalityEditor)
      starters: page.starters.personality || []
      foreground: page.s.foreground
      fontFamily: page.s.fontFamily
      onPicked: function(t) { personalityEditor.fill(t) }
    }
    FileEditor {
      id: personalityEditor
      target: page.folderTarget
      keeper: page.s.folders
      file: "personality.md"
      limit: 1500
      watch: page.watch
      placeholder: "e.g. Warm and a little dry. Speaks plainly, never gushes."
      foreground: page.s.foreground
      fontFamily: page.s.fontFamily
    }
    // Try it: one sentence in its voice from what is in the boxes now.
    Flow {
      width: parent.width
      spacing: Style.space(10)
      ActionButton {
        id: tryButton
        text: tryer.running ? "Trying…" : "▶ Try it"
        bordered: true
        focusable: true
        enabled: !tryer.running && !tryCooldown.running && !page.reserved && page.tryWhyNot === ""
        tooltipText: "Runs one short turn on " + page.name + "'s program, with no tools, and " +
                     "says its first sentence aloud. Uses what is in the boxes now, saved or " +
                     "not. Never saved to a chat. One try every 10 seconds."
        foreground: page.s.foreground
        fontFamily: page.s.fontFamily
        onClicked: page.tryIt()
      }
      Hint {
        width: Math.min(implicitWidth, parent.width)
        height: tryButton.height
        verticalAlignment: Text.AlignVCenter
        text: page.tryWhyNot !== "" ? page.tryWhyNot
              : tryCooldown.running && !tryer.running ? "One try every 10 seconds."
              : "Hear one sentence in " + page.name + "'s voice. Costs a short turn."
        tone: page.tryWhyNot !== "" ? "warn" : ""
        foreground: page.s.foreground
        fontFamily: page.s.fontFamily
      }
    }
    Text {
      width: parent.width
      visible: page.tryNote !== "" && page.tryFor === page.target
      wrapMode: Text.WordWrap
      textFormat: Text.PlainText
      text: page.tryNote
      color: page.trySaid ? page.s.foreground : page.s.urgent
      font.family: page.s.fontFamily
      font.pixelSize: Style.font.caption
    }
  }

  Column {
    width: parent.width
    spacing: Style.space(4)
    Text {
      text: "Standing instructions"
      textFormat: Text.PlainText
      color: page.s.foreground
      font.family: page.s.fontFamily
      font.pixelSize: Style.font.body
      font.bold: true
    }
    Hint {
      width: parent.width
      text: "What " + page.name + " should always do or keep in mind."
      detail: "How to address you, what to keep in mind, how long to talk. They sit after " +
              "the rule that replies are spoken, so asking for lists or code blocks will still " +
              "be read out as speech. Up to 2000 characters. Changing them keeps the conversation."
      foreground: page.s.foreground
      fontFamily: page.s.fontFamily
    }
    StarterChips {
      width: parent.width
      visible: page.offerStarters(instructionsEditor)
      starters: page.starters.instructions || []
      foreground: page.s.foreground
      fontFamily: page.s.fontFamily
      onPicked: function(t) { instructionsEditor.fill(t) }
    }
    // The old setting (`agentInstructions`, or the entry's `instructions`)
    // only until instructions.md exists (Phase 10).
    FileEditor {
      id: instructionsEditor
      target: page.folderTarget
      keeper: page.s.folders
      file: "instructions.md"
      limit: 2000
      fallback: page.isMain ? String(page.s.setting("agentInstructions", ""))
                            : String(page.entry.instructions || "")
      watch: page.watch
      placeholder: "e.g. Call me Sam. Keep answers to one sentence unless I ask for more."
      foreground: page.s.foreground
      fontFamily: page.s.fontFamily
    }
  }

  // What the agent is told, built by the same code the daemon builds it
  // with (`agents preview`), after every save here and every change on disk.
  Column {
    width: parent.width
    spacing: Style.space(8)

    Item {
      width: parent.width
      height: Math.max(previewTitle.implicitHeight, refreshLink.height)
      Text {
        id: previewTitle
        anchors.left: parent.left
        anchors.verticalCenter: parent.verticalCenter
        text: "What " + page.name + " is told"
        textFormat: Text.PlainText
        color: page.s.foreground
        font.family: page.s.fontFamily
        font.pixelSize: Style.font.body
        font.bold: true
      }
      ActionButton {
        id: refreshLink
        anchors.right: parent.right
        anchors.verticalCenter: parent.verticalCenter
        text: previewer.running ? "Reading…" : "Refresh"
        focusable: true
        foreground: page.s.foreground
        fontFamily: page.s.fontFamily
        fontSize: Style.font.caption
        onClicked: page.loadPreview()
      }
    }
    Text {
      width: parent.width
      wrapMode: Text.WordWrap
      text: "In this order, with every request it is sent; the request itself comes after."
      color: page.s.dim
      font.family: page.s.fontFamily
      font.pixelSize: Style.font.caption
    }
    PromptPreview {
      width: parent.width
      parts: page.previewParts
      foreground: page.s.foreground
      fontFamily: page.s.fontFamily
    }
    Text {
      width: parent.width
      visible: page.previewError !== ""
      wrapMode: Text.WordWrap
      textFormat: Text.PlainText
      text: "Could not show it: " + page.previewError
      color: page.s.urgent
      font.family: page.s.fontFamily
      font.pixelSize: Style.font.caption
    }
  }

  // Opened, or back on screen: what waited for it.
  onActiveChanged: wake()
  Component.onCompleted: { loadPreview(); wake() }
  function wake() {
    if (!active) return
    if (!seen) { seen = true; starterReader.running = true }
    if (previewWaits) loadPreview()
    if (traitsWait) traitDelay.restart()
  }

  // --- starters, trait chips and Try it (phase M6, item 10) -------------------
  // The starters, read once: they ship with the plugin.
  property var starters: ({})
  Process {
    id: starterReader
    command: ["agentvoice", "agents", "templates", "--json"]
    stdout: StdioCollector {
      onStreamFinished: {
        try {
          var d = JSON.parse(String(text))
          if (d && typeof d === "object") page.starters = d
        } catch (e) { }
      }
    }
  }
  // Offered only for a box that is read, empty and not being typed in.
  function offerStarters(ed) {
    return !page.reserved && ed.loaded && !ed.holding && !ed.editing && ed.current.trim() === ""
  }

  // The chips' rows, in the order traits.py writes them.
  readonly property var traitRows: [
    { id: "tone", label: "Tone", values: ["warm", "dry", "playful"] },
    { id: "length", label: "Length", values: ["brief", "detailed"] },
    { id: "formality", label: "Formality", values: ["casual", "formal"] }
  ]
  // What the managed line in the personality box says now, from `agents
  // traits apply` on the box's text: {traits: {tone, length, formality}, ...}.
  property var traitsNow: null
  property string traitsFor: ""
  property string traitsNote: ""
  readonly property string traitsWhyNot: page.reserved ? "this agent has no folder"
                                         : !personalityEditor.loaded ? "reading its personality first"
                                         : traitWriter.running ? "saving the last choice"
                                         : ""
  function chipStates(category) {
    var out = {}
    var now = page.traitsNow && page.traitsFor === page.target ? page.traitsNow.traits || {} : {}
    for (var r of page.traitRows)
      if (r.id === category)
        for (var v of r.values) out[v] = now[category] === v ? "on" : "off"
    return out
  }
  property bool traitsWait: false
  function readTraits() {
    if (!page.active) { traitsWait = true; return }
    traitsWait = false
    if (page.reserved || !personalityEditor.loaded) return
    if (traitReader.running) { traitDelay.restart(); return }
    traitReader.forTarget = page.target
    traitReader.baseText = personalityEditor.current
    traitReader.pending = JSON.stringify({ text: personalityEditor.current }) + "\n"
    traitReader.running = true
  }
  // One choice: the box's text with its line rewritten, then saved by the
  // editor on its own stamp, exactly as if it had been typed.
  function setTrait(category, value) {
    if (page.traitsWhyNot !== "" || traitWriter.running) return
    var change = {}
    change[category] = value
    page.traitsNote = ""
    traitWriter.forTarget = page.target
    // What the choice was made on: a result for older text is dropped.
    traitWriter.baseText = personalityEditor.current
    traitWriter.baseStamp = personalityEditor.stamp
    traitWriter.pending = JSON.stringify({ text: personalityEditor.current, traits: change }) + "\n"
    traitWriter.running = true
  }
  Timer { id: traitDelay; interval: 300; onTriggered: page.readTraits() }
  Connections {
    target: personalityEditor
    function onCurrentChanged() { traitDelay.restart() }
    function onLoadedChanged() { traitDelay.restart() }
  }
  Process {
    id: traitReader
    property string forTarget: ""
    property string baseText: ""
    property string pending: ""
    command: ["agentvoice", "agents", "traits", "apply"]
    stdinEnabled: true
    onStarted: { write(traitReader.pending); traitReader.pending = "" }
    stdout: StdioCollector {
      onStreamFinished: {
        if (traitReader.forTarget !== page.target) return
        // Typed on since: the next read (already scheduled) says it.
        if (personalityEditor.current !== traitReader.baseText) return
        try {
          var d = JSON.parse(String(text))
          if (d && d.traits) { page.traitsNow = d; page.traitsFor = traitReader.forTarget }
        } catch (e) { }
      }
    }
  }
  Process {
    id: traitWriter
    property string forTarget: ""
    property string baseText: ""
    property string baseStamp: ""
    property string pending: ""
    property string err: ""
    command: ["agentvoice", "agents", "traits", "apply"]
    stdinEnabled: true
    onStarted: { traitWriter.err = ""; write(traitWriter.pending); traitWriter.pending = "" }
    stdout: StdioCollector {
      onStreamFinished: {
        if (traitWriter.forTarget !== page.target) return
        var d
        try { d = JSON.parse(String(text)) } catch (e) { return }
        if (!d || typeof d.text !== "string") return
        // The box was typed in, or reloaded from a newer file, while this
        // ran: saving it would put the older text back over the newer, on
        // a stamp that may be the new one (Codex review of M6).
        if (personalityEditor.current !== traitWriter.baseText ||
            personalityEditor.stamp !== traitWriter.baseStamp) {
          page.traitsNote = "Not changed: the personality changed while that was chosen. Choose again."
          page.readTraits()
          return
        }
        page.traitsNow = d
        page.traitsFor = traitWriter.forTarget
        personalityEditor.fill(d.text)
      }
    }
    stderr: StdioCollector {
      onStreamFinished: {
        var t = String(text).trim()
        if (t !== "" && traitWriter.forTarget === page.target)
          page.traitsNote = "Not changed: " + t.replace(/^agentvoice agents: /, "").split("\n").pop()
      }
    }
  }

  // Try it. The draft goes on stdin as one JSON line; the sentence comes
  // back on stdout, or why not on stderr (the service off, the screen
  // locked, an agent busy, the 10 s limit -- the daemon decides).
  // Where Try it cannot run, said before the press (try_it.backend_refusal
  // decides; the daemon asks it again).
  readonly property string tryWhyNot: {
    if (page.program === "claude") return ""
    if (page.program === "endpoint")
      return (page.isMain ? page.s.setting("endpointIsAgent", false) === true
                          : page.entry.endpointIsAgent === true)
             ? "Try it is off for an agent endpoint: its own tools cannot be switched off from here." : ""
    return "Try it runs only where a turn can start with no tools at all: Claude Code and plain " +
           "endpoints so far, not " + (page.s.programLabel(page.program) || page.program) + "."
  }
  property string tryNote: ""
  property string tryFor: ""
  property bool trySaid: false
  function tryIt() {
    if (tryer.running || page.reserved) return
    page.tryNote = ""
    page.trySaid = false
    tryer.forTarget = page.target
    tryer.launched = false
    tryer.answered = false
    tryer.command = ["agentvoice", "try", page.target]
    tryer.pending = JSON.stringify({ personality: personalityEditor.current,
                                     instructions: instructionsEditor.current }) + "\n"
    tryer.running = true
    tryCooldown.restart()
  }
  Timer { id: tryCooldown; interval: 10000 }
  Process {
    id: tryer
    property string forTarget: ""
    property string pending: ""
    property bool launched: false
    property bool answered: false
    stdinEnabled: true
    onStarted: { tryer.launched = true; write(tryer.pending); tryer.pending = "" }
    // `running` going false, not onExited: a spawn that never started emits
    // no exit, and a press that did nothing must say so.
    onRunningChanged: if (!running && !launched) {
      page.tryFor = tryer.forTarget
      page.trySaid = false
      page.tryNote = "Not tried: the agentvoice command could not be run."
    }
    stdout: StdioCollector {
      onStreamFinished: {
        var t = String(text).trim()
        if (t === "") return
        tryer.answered = true
        page.tryFor = tryer.forTarget
        page.trySaid = true
        page.tryNote = "Said: “" + t + "”"
      }
    }
    stderr: StdioCollector {
      onStreamFinished: {
        var t = String(text).trim()
        if (t === "" || tryer.answered) return
        page.tryFor = tryer.forTarget
        page.trySaid = false
        page.tryNote = "Not tried: " + t.split("\n").pop()
      }
    }
  }

  property var previewParts: []
  property string previewError: ""
  // Everything the preview is built from: every folder (the other agents'
  // roles are in the roster), the agent list (names, wake phrases, who is
  // switched on) and who the daemon can reach.
  readonly property string previewWatch: page.watch + roleEditor.stamp + personalityEditor.stamp +
                                         instructionsEditor.stamp +
                                         JSON.stringify(s.vAgentFiles) + JSON.stringify(s.folders.folders) +
                                         JSON.stringify(s.voiceAgents) + JSON.stringify(s.vCrew) +
                                         s.mainLabel + s.activePhrase +
                                         // What it is given (Phase 13): the switches, its
                                         // program and level.
                                         JSON.stringify([s.setting("mainTools", {}),
                                                         s.setting("desktopTools", false),
                                                         s.setting("browserTools", false),
                                                         s.setting("omarchySkill", true),
                                                         s.setting("agentvoiceSkill", true),
                                                         s.setting("permissions", {}),
                                                         s.setting("mainProgram", ""),
                                                         s.mainAgent, s.usingEndpoint])
  onPreviewWatchChanged: previewDelay.restart()
  onTargetChanged: {
    previewParts = []; previewError = ""; loadPreview()
    traitsNow = null; traitsNote = ""; traitDelay.restart()
  }
  // The commands read shell.json from disk, which the store writes after
  // the page already shows a change: read again once a save has landed.
  Connections {
    target: page.s.store
    function onSaved(key) { previewDelay.restart() }
  }
  Timer { id: previewDelay; interval: 250; onTriggered: page.loadPreview() }

  // A source path, in words.
  function fromWords(source) {
    var src = String(source || "")
    if (src === "built in") return "Built in"
    if (src === "communal/rules.md") return "From Communal · rules"
    if (src === "communal/defaults.md") return "From Communal · defaults"
    if (src === "each agent's role.md") return "From each other agent's role"
    if (src === "skills folders") return "From " + page.name + "'s and the communal skills"
    var m = src.match(/^agents\/[^\/]+\/(personality|instructions)\.md$/)
    if (m) return "From " + page.name + "'s " + m[1]
    return src
  }
  property bool previewWaits: false
  function loadPreview() {
    if (page.reserved) { previewParts = []; return }
    if (!page.active) { previewWaits = true; return }
    previewWaits = false
    if (previewer.running) { previewDelay.restart(); return }
    previewer.forTarget = page.target
    previewer.command = ["agentvoice", "agents", "preview", page.target, "--json"]
    previewer.running = true
  }
  Process {
    id: previewer
    property string forTarget: ""
    stdout: StdioCollector {
      onStreamFinished: {
        if (previewer.forTarget !== page.target) return
        var d
        try { d = JSON.parse(String(text)) } catch (e) { return }
        if (!Array.isArray(d)) return
        page.previewError = ""
        page.previewParts = d.map(function(x) {
          var label = String((x || {}).label || "")
          return {
            label: label,
            from: page.fromWords(x.source),
            text: String(x.text || ""),
            note: String((x || {}).note || "") !== "" ? String(x.note)
                  : label.indexOf("Omarchy commands") === 0
                  ? (page.program === "claude"
                     ? "Loaded by Claude Code as a skill, when a request needs one."
                     : "A list of this machine's omarchy commands, given in full.")
                  : label === "How Agent Voice works"
                  ? (page.program === "claude"
                     ? "Loaded by Claude Code as a skill, when a request needs one."
                     : "One line saying where to read it; it reads the file when asked.")
                  : ""
          }
        })
      }
    }
    stderr: StdioCollector {
      onStreamFinished: {
        var t = String(text).trim()
        if (t !== "" && previewer.forTarget === page.target)
          page.previewError = t.replace(/^agentvoice agents: /, "").split("\n").pop()
      }
    }
  }
}
