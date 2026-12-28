import QtQuick
import Quickshell.Io
import qs.Commons
import qs.Commons as Commons
import qs.Ui
import ".."
import "../ui"

// Advanced (one agent, on the Agents page): how it is launched and what it
// did lately, its conversation and time limits, and its folder with the
// copies, the reset and the removal. The trash is in the All view.
Column {
  id: page

  required property var s
  // The chosen agent (AgentContext.qml), read only.
  required property var a
  // On screen now. Every read and timer here waits for it.
  property bool active: false

  width: parent ? parent.width : 0
  spacing: Style.space(12)

  // The agent, by the names this file uses.
  readonly property string target: a.agentId
  readonly property string name: a.label
  readonly property bool isMain: a.isMain
  readonly property bool reserved: a.reserved
  readonly property var entry: a.entry
  readonly property int index: a.index
  readonly property string program: a.program
  readonly property string watch: a.watch
  readonly property string folderPath: a.folderPath
  readonly property bool folderMissing: a.folderMissing

  Process { id: opener }
  function openFolder(path) {
    opener.command = ["xdg-open", path]
    opener.running = true
  }
  function when(at) {
    return at > 0 ? Qt.formatDateTime(new Date(at * 1000), "MMM d, h:mm AP") : ""
  }
  function clock(at) {
    return at > 0 ? Qt.formatDateTime(new Date(at * 1000), "h:mm:ss AP") : ""
  }

  // What is running (phase M16): read only. `agentvoice agents runinfo` puts
  // together what the daemon published from the live adapter (its own next
  // command line and its last real one, redacted; session; timeouts; the
  // servers it is given), what the program said it started, the agent's
  // structural log ring, and the hook's permission decisions. The prompt is
  // `agents prompt`, the adapter's own builder (M15). Nothing here writes.
  property var run: null
  property string runError: ""
  property var told: null
  property string toldError: ""
  property bool revealPrompt: false
  // Only while somebody can see it (`active`): each read starts a Python
  // process (~0.2 s of CPU, FINDINGS §50), so nothing polls behind a closed
  // overlay or another tab.
  onTargetChanged: { disarmAll(); resetRun() }
  // Another entry of the same id: looked at once the id has settled, so an
  // ordinary change of agent is one reset.
  onIndexChanged: Qt.callLater(page.entryMoved)
  property int resetAt: -2
  // An id of its own that only moved in the list is the same agent: what is
  // half typed here stays.
  property bool resetShared: a.sharesId
  // The other entry of its id gone, or this one, with that one in its place.
  readonly property bool shares: a.sharesId
  onSharesChanged: {
    if (page.shares) page.resetShared = true
    else if (page.resetShared) Qt.callLater(function() { page.disarmAll(); page.resetRun() })
  }
  function entryMoved() {
    if (page.resetAt === page.index) return
    disarmAll()
    if (!page.resetShared && !page.a.sharesId) { page.resetAt = page.index; return }
    resetRun()
  }
  // A question armed for one agent is not a question about the next.
  function disarmAll() {
    removeButton.disarm(); resetButton.disarm(); freshButton.disarm()
    addFlagButton.disarm(); clearEnvButton.disarm()
  }
  Component.onCompleted: if (active) wake()
  onActiveChanged: if (active) wake()
  function wake() { loadRun(); loadTold(); loadEnv(); checkFlags() }
  // Phase M17: what was typed for the agent shown before.
  function clearDrafts() {
    page.flagDraft = ""; page.draftVerdict = null; page.flagError = ""
    page.draftChecked = ""
    page.envNote = ""; page.freshNote = ""
    flagField.text = ""; envNameField.text = ""; envValueField.text = ""
  }
  function resetRun() {
    page.resetAt = page.index
    page.resetShared = page.a.sharesId
    page.runRead = false
    page.run = null; page.told = null; page.revealPrompt = false; page.flagVerdicts = []
    page.runError = ""; page.toldError = ""
    page.envNames = []; page.envRefused = ({}); page.envProblem = ""
    clearDrafts()
    if (page.active) page.wake()
  }
  // The folders and settings an agent is told from, every one of them: a
  // change re-reads the prompt.
  readonly property string toldWatch: page.watch + JSON.stringify(s.vAgentFiles) + JSON.stringify(s.folders.folders) +
                                      JSON.stringify(s.cfg) + s.mainKey
  onToldWatchChanged: if (page.active) toldDelay.restart()
  Connections {
    target: page.s.store
    function onSaved(key) { if (page.active) { toldDelay.restart(); page.loadRun() } }
  }
  Timer { id: toldDelay; interval: 300; onTriggered: page.loadTold() }
  // The daemon republishes when a turn starts or ends; five seconds keeps
  // the "still running" and the log current while the tab is open.
  Timer { interval: 5000; repeat: true; running: page.active; onTriggered: page.loadRun() }
  function loadRun() {
    if (runner.running || page.reserved) return
    runner.forAgent = page.target
    runner.answered = false; runner.err = ""
    runner.command = ["agentvoice", "agents", "runinfo", page.target, "--json"]
    runner.running = true
  }
  function loadTold() {
    if (teller.running) { toldDelay.restart(); return }
    if (page.reserved) return
    teller.forAgent = page.target
    teller.answered = false; teller.err = ""
    teller.command = ["agentvoice", "agents", "prompt", page.target, "--json"]
    teller.running = true
  }
  Process {
    id: runner
    property string forAgent: ""
    property bool answered: false
    property string err: ""
    // The agent changed while this ran: its answer was dropped.
    onRunningChanged: if (!running) {
      if (forAgent !== page.target) { if (page.active) page.loadRun() }
      else runEnd.restart()
    }
    stdout: StdioCollector {
      onStreamFinished: {
        var d
        try { d = JSON.parse(String(text)) } catch (e) { return }
        if (!d || runner.forAgent !== page.target) return
        runner.answered = true
        page.runError = ""
        page.run = d
        page.runRead = true
      }
    }
    stderr: StdioCollector { onStreamFinished: runner.err = String(text).trim() }
  }
  // Why a command that ended with no answer had none.
  function noAnswer(err) {
    return err !== "" ? err.replace(/^agentvoice agents: /, "").split("\n").pop() : "the agentvoice command could not be run"
  }
  // Read, or known not to be readable: settings search waits for the first
  // (Settings.revealStep).
  property bool runRead: false
  readonly property bool reading: !reserved && !runRead
  Timer {
    id: runEnd
    interval: 100
    onTriggered: if (!runner.running && !runner.answered && runner.forAgent === page.target) {
      page.runError = page.noAnswer(runner.err)
      page.runRead = true
    }
  }
  Process {
    id: teller
    property string forAgent: ""
    stdout: StdioCollector {
      onStreamFinished: {
        var d
        try { d = JSON.parse(String(text)) } catch (e) { return }
        if (!d || !Array.isArray(d.pieces) || teller.forAgent !== page.target) return
        teller.answered = true
        page.toldError = ""
        page.told = d
      }
    }
    property bool answered: false
    property string err: ""
    stderr: StdioCollector { onStreamFinished: teller.err = String(text).trim() }
    onRunningChanged: if (!running) toldEnd.restart()
  }
  Timer {
    id: toldEnd
    interval: 100
    onTriggered: if (!teller.running && !teller.answered && teller.forAgent === page.target)
                   page.toldError = page.noAnswer(teller.err)
  }
  // The whole journal, in a terminal: a constant command, nothing read from
  // settings in it. What was said is in there only with speech logging on.
  Process { id: logOpener }
  function openLog() {
    logOpener.command = ["omarchy-launch-floating-terminal-with-presentation",
                         "journalctl --user -u agentvoice -n 300 -f"]
    logOpener.running = true
  }
  readonly property var runSession: page.run && page.run.session ? page.run.session : null
  readonly property var runTimeouts: page.run && page.run.timeouts ? page.run.timeouts : null
  readonly property var runLast: page.run && page.run.last ? page.run.last : null
  readonly property string runNote: {
    if (page.runError !== "") return "Could not read it: " + page.runError
    if (page.run === null) return runner.running ? "Reading…" : ""
    if (!page.run.daemon)
      return page.run.service ? "The running service has not said what it launches: it is starting, " +
                                "or it is an older build than this page."
                              : "Agent Voice is not running, so nothing is launched."
    return ""
  }
  function serverSource(src) {
    return src === "agentvoice" ? "Agent Voice's own"
         : src === "found" ? "found on this machine"
         : src === "browser" ? "Claude in Chrome"
         : src === "seen" ? "its program's own" : src
  }
  function serverLine(x) {
    var given = x.given === "on" ? "given"
              : x.given === "off" ? "switched off: started with it off"
              : x.given === "not now" ? "not given now"
              : "given: unknown"
    var seen = String(x.seen || "") !== "" ? "said it started: " + x.seen
             : (page.run && page.run.reports_seen && page.runLast) ? "not in its last start" : ""
    return [String(x.name), page.serverSource(String(x.source || "")), given, seen]
        .filter(function(t) { return t !== "" }).join("  ·  ")
  }

  // --- How it is launched (phase M17): the controls ----------------------------------
  // Resume, the hung-turn limit and extra flags are settings with this tab as
  // their one home: the main agent's twins are put here directly, an extra
  // agent's go through the overlay's setAgentField. Extra flags are judged by
  // `agentvoice agents flags check`, the very judge the adapter runs at
  // launch (launch_extras.py), so the page never holds a second copy of the
  // list. Environment variables live in a 0600 file, never in the settings:
  // `agents env` takes a value on stdin and never prints one back.
  readonly property bool flagsOffered: page.program === "claude" || page.program === "codex"
  readonly property bool endpointAgent: page.program === "endpoint"
  function launchValue(mainKey, field, fallback) {
    if (page.isMain) return s.setting(mainKey, fallback)
    var v = page.entry[field]
    return v === undefined ? fallback : v
  }
  readonly property bool launchResume: {
    var v = page.launchValue("mainResume", "resume", true)
    if (v === false) return false
    return !(typeof v === "string" && ["false", "0", "no", "off"].indexOf(v.trim().toLowerCase()) >= 0)
  }
  // Held to the bounds the daemon holds it to.
  function limitOf(saved, fallback, least, most) {
    if (typeof saved !== "number" || !isFinite(saved)) return fallback
    return Math.max(least, Math.min(most, Math.round(saved)))
  }
  // Only Claude Code and Codex say when a step starts and ends
  // (adapters' watches_work); every other program keeps the one limit.
  readonly property bool workLimitOffered: page.program === "claude" || page.program === "codex"
  readonly property var launchArgsRaw: page.launchValue("mainExtraArgs", "extraArgs", [])
  // As launch_extras.args_choice: a list of strings, or unreadable (none passed).
  readonly property bool launchArgsReadable: {
    var v = page.launchArgsRaw
    if (v === undefined || v === null) return true
    if (!Array.isArray(v) || v.length > 64) return false
    for (var i = 0; i < v.length; i++) if (typeof v[i] !== "string") return false
    return true
  }
  readonly property var launchArgs: page.launchArgsReadable && Array.isArray(page.launchArgsRaw)
                                    ? page.launchArgsRaw : []
  // `who`: { id, index, shared }, for a write that can come after the agent
  // changed. `shared`: two entries had that id, so the place alone told them
  // apart, and the one left may be the other.
  function putLaunch(field, value, who) {
    if (who === undefined) who = { id: page.target, index: page.index }
    if (who.id === "main") {
      if (field === "resume") s.put("mainResume", value)
      else if (field === "idleTimeoutS") s.put("mainIdleTimeoutS", value)
      else if (field === "workTimeoutS") s.put("mainWorkTimeoutS", value)
      else if (field === "extraArgs") s.put("mainExtraArgs", value)
      return true
    }
    // Its place; if the list moved since, wherever the only one of that id is.
    var at = who.index
    if (s.agentId(s.voiceAgents[at] || {}) !== who.id) {
      var places = []
      for (var i = 0; i < s.voiceAgents.length; i++) if (s.agentId(s.voiceAgents[i] || {}) === who.id) places.push(i)
      if (places.length !== 1 || who.shared === true) {
        s.folders.note = "Not saved: the agent it was for has gone from the list."
        return false
      }
      at = places[0]
    }
    return s.setAgentField(who.id, field, value, at)
  }

  // Each saved flag's verdict, and the one being typed: one call for both.
  property var flagVerdicts: []
  property var draftVerdict: null
  // The exact text draftVerdict judged: a verdict for what was typed before
  // an edit never approves what is there now.
  property string draftChecked: ""
  property string flagDraft: ""
  property string flagError: ""
  readonly property string flagWatch: page.program + "|" + JSON.stringify(page.launchArgs) + "|" + page.flagDraft
  onFlagWatchChanged: if (page.active) flagDelay.restart()
  // A verdict is one program's: the next one's list is its own.
  onProgramChanged: { page.flagVerdicts = []; page.draftVerdict = null; page.draftChecked = ""; addFlagButton.disarm() }
  Timer { id: flagDelay; interval: 250; onTriggered: page.checkFlags() }
  function checkFlags() {
    if (flagChecker.running) { flagDelay.restart(); return }
    page.flagError = ""
    if (!page.flagsOffered || page.reserved) { page.flagVerdicts = []; page.draftVerdict = null; return }
    var draft = page.flagDraft.trim()
    var list = page.launchArgs.slice(0, 16)
    if (draft !== "") list = list.concat([draft])
    if (list.length === 0) { page.flagVerdicts = []; page.draftVerdict = null; return }
    flagChecker.answered = false; flagChecker.err = ""
    flagChecker.saved = page.launchArgs.slice(0, 16).length
    flagChecker.draft = draft
    flagChecker.forKey = page.flagWatch
    flagChecker.pending = JSON.stringify(list) + "\n"
    flagChecker.command = ["agentvoice", "agents", "flags", "check", page.program]
    flagChecker.running = true
  }
  Process {
    id: flagChecker
    property string forKey: ""
    property string pending: ""
    property int saved: 0
    property string draft: ""
    stdinEnabled: true
    onStarted: if (flagChecker.pending !== "") { write(flagChecker.pending); flagChecker.pending = "" }
    stdout: StdioCollector {
      onStreamFinished: {
        var d
        try { d = JSON.parse(String(text)) } catch (e) { return }
        if (!d || !Array.isArray(d.flags)) return
        flagChecker.answered = true
        if (flagChecker.forKey !== page.flagWatch) return
        page.flagVerdicts = d.flags.slice(0, flagChecker.saved)
        page.draftVerdict = flagChecker.draft !== "" ? (d.flags[flagChecker.saved] || null) : null
        page.draftChecked = flagChecker.draft
      }
    }
    property bool answered: false
    property string err: ""
    stderr: StdioCollector { onStreamFinished: flagChecker.err = String(text).trim() }
    onRunningChanged: if (!running) flagEnd.restart()
  }
  Timer {
    id: flagEnd
    interval: 100
    onTriggered: if (!flagChecker.running && !flagChecker.answered && flagChecker.forKey === page.flagWatch)
                   page.flagError = page.noAnswer(flagChecker.err)
  }
  function verdictOf(i) {
    var v = page.flagVerdicts[i]
    return v ? v : null
  }
  readonly property bool flagsRefused: {
    for (var i = 0; i < page.flagVerdicts.length; i++)
      if (page.flagVerdicts[i] && page.flagVerdicts[i].ok === false) return true
    return page.launchArgs.length > 16
  }
  function addFlag() {
    var draft = page.flagDraft.trim()
    if (draft === "" || !page.draftVerdict || page.draftVerdict.ok !== true ||
        page.draftChecked !== draft || page.launchArgs.length >= 16)
      return false
    return page.putLaunch("extraArgs", page.launchArgs.concat([draft])) === true
  }
  function confirmFlag() {
    if (page.addFlag()) flagField.text = ""
  }
  // The value leaves the field as it is handed over, set or not: a secret is
  // not kept on screen, nor in this page, longer than that.
  function submitEnv() {
    if (page.setEnv(envNameField.text.trim(), envValueField.text)) envNameField.text = ""
    envValueField.text = ""
  }
  function removeFlag(i) {
    var list = page.launchArgs.slice()
    list.splice(i, 1)
    page.flagError = page.putLaunch("extraArgs", list) ? "" : "Not removed: the agents changed meanwhile. Try again."
  }
  // The newest turn in its log, for "the last turn failed" beside the flags.
  readonly property var lastTurn: {
    var log = page.run ? (page.run.log || []) : []
    for (var i = log.length - 1; i >= 0; i--) if (log[i].kind === "turn") return log[i]
    return null
  }

  // Environment variables: names only, from `agents env ID list --json`.
  property var envNames: []
  property string envProblem: ""
  property string envNote: ""
  // Names a launch would refuse, with why: only a hand edit of the file
  // makes one, and it stops the program from starting.
  property var envRefused: ({})
  function envWhy(name) {
    return Object.prototype.hasOwnProperty.call(page.envRefused, name) ? String(page.envRefused[name]) : ""
  }
  readonly property bool anyEnvRefused: page.envNames.some(function(n) { return page.envWhy(String(n)) !== "" })
  function loadEnv() {
    if (envLister.running || page.reserved) return
    envLister.forAgent = page.target
    envLister.answered = false; envLister.err = ""
    envLister.command = ["agentvoice", "agents", "env", page.target, "list", "--json"]
    envLister.running = true
  }
  Process {
    id: envLister
    property string forAgent: ""
    // The agent changed while this ran: its answer was dropped.
    onRunningChanged: if (!running) {
      if (forAgent !== page.target) page.loadEnv()
      else envEnd.restart()
    }
    property bool answered: false
    property string err: ""
    stderr: StdioCollector { onStreamFinished: envLister.err = String(text).trim() }
    stdout: StdioCollector {
      onStreamFinished: {
        var d
        try { d = JSON.parse(String(text)) } catch (e) { return }
        if (!d || !Array.isArray(d.names) || envLister.forAgent !== page.target) return
        envLister.answered = true
        if (page.envNote.indexOf("Not read") === 0) page.envNote = ""
        page.envRefused = d.refused || ({})
        // Its question counts these names, so it is not left standing over others.
        if (JSON.stringify(d.names) !== JSON.stringify(page.envNames)) {
          clearEnvButton.disarm()
          page.envNames = d.names
        }
        page.envProblem = String(d.problem || "")
      }
    }
  }
  Timer {
    id: envEnd
    interval: 100
    onTriggered: if (!envLister.running && !envLister.answered && envLister.forAgent === page.target) {
      page.envNote = "Not read: " + page.noAnswer(envLister.err) + "."
    }
  }
  // One change at a time: set (the value on stdin, as one JSON line, then
  // forgotten here) or unset. The command is built only in the functions
  // below; the two that lose a value run only from a confirmation.
  Process {
    id: envChanger
    property string forAgent: ""
    property string pending: ""
    property string err: ""
    property string done: ""
    property bool started: false
    property int code: -1
    stdinEnabled: true
    onExited: function(exitCode, exitStatus) { envChanger.code = exitCode }
    onStarted: {
      envChanger.started = true
      if (envChanger.pending !== "") { write(envChanger.pending); envChanger.pending = "" }
    }
    stderr: StdioCollector { onStreamFinished: envChanger.err = String(text).trim() }
    onRunningChanged: if (!running) { envChanger.pending = ""; envChanged.restart() }
  }
  Timer {
    id: envChanged
    interval: 100
    onTriggered: {
      var ok = envChanger.code === 0
      // "Remove all" goes on with the names its question counted.
      if (ok && page.envLeft.length > 0) { page.removeNextEnv(); return }
      page.envLeft = []
      if (envChanger.forAgent === page.target)
        page.envNote = !envChanger.started ? "Not changed: the agentvoice command could not be run."
                     : ok ? envChanger.done
                     : "Not changed: " + (envChanger.err !== "" ? page.noAnswer(envChanger.err)
                                                                : "agentvoice did not say why") + "."
      page.loadEnv()
    }
  }
  readonly property bool envBusy: envChanger.running || envChanged.running
  function changeEnv(args, input, done) {
    if (page.envBusy || page.reserved || page.a.shadowed) return false
    return page.runEnv(page.target, args, input, done)
  }
  function runEnv(agent, args, input, done) {
    envChanger.forAgent = agent
    envChanger.err = ""
    envChanger.code = -1
    envChanger.started = false
    envChanger.done = done
    envChanger.pending = input
    envChanger.command = args
    envChanger.running = true
    return true
  }
  function setEnv(name, value) {
    return page.changeEnv(["agentvoice", "agents", "env", page.target, "set", name, "--line"],
                          JSON.stringify(value) + "\n",
                          name + " is set; " + page.name + "'s next process starts with it.")
  }
  function removeEnv(name) { page.unsetEnv([name], name + " is removed.") }
  // Those names and no others: `env clear` would take one added since by the
  // command line, which the question never counted.
  function clearEnv(names) {
    page.unsetEnv(names, "The environment variables of " + page.name + " listed here are removed.")
  }
  property var envLeft: []
  function unsetEnv(names, done) {
    if (page.envBusy || page.reserved || page.a.shadowed || names.length === 0) return
    page.envLeft = names.slice()
    envChanger.forAgent = page.target
    envChanger.done = done
    page.removeNextEnv()
  }
  function removeNextEnv() {
    var left = page.envLeft.slice()
    var name = String(left.shift())
    page.envLeft = left
    page.runEnv(envChanger.forAgent, ["agentvoice", "agents", "env", envChanger.forAgent, "unset", name], "",
                envChanger.done)
  }

  // Start fresh: this agent's conversation only (`chats new ID`).
  property string freshNote: ""
  Process {
    id: freshStarter
    property string forAgent: ""
    property string err: ""
    property bool started: false
    property int code: -1
    onStarted: started = true
    onExited: function(exitCode, exitStatus) { freshStarter.code = exitCode }
    stderr: StdioCollector { onStreamFinished: freshStarter.err = String(text).trim() }
    onRunningChanged: if (!running) freshEnd.restart()
  }
  Timer {
    id: freshEnd
    interval: 100
    onTriggered: if (freshStarter.forAgent === page.target) {
      page.freshNote = !freshStarter.started ? "Not started: the agentvoice command could not be run."
                     : freshStarter.code !== 0 ? "Not started: " + (freshStarter.err.split("\n").pop() || "agentvoice did not say why") + "."
                     : page.name + "'s next turn starts a new conversation. The last one stays in Chats."
      page.loadRun()
    }
  }
  function startFresh() {
    if (freshStarter.running || freshEnd.running || page.reserved || page.a.shadowed) return
    freshStarter.code = -1
    page.freshNote = ""
    freshStarter.forAgent = page.target
    freshStarter.err = ""
    freshStarter.started = false
    freshStarter.command = ["agentvoice", "chats", "new", page.target]
    freshStarter.running = true
  }

  Column {
    width: parent.width
    spacing: Style.space(12)

    Text {
      width: parent.width
      wrapMode: Text.WordWrap
      textFormat: Text.PlainText
      text: "How " + page.name + " runs, what it is connected to and what it did lately, and how " +
            "it is launched. A change applies from its next turn; the risky ones ask first."
      color: page.s.dim
      font.family: page.s.fontFamily
      font.pixelSize: Style.font.caption
    }
    Text {
      width: parent.width
      visible: text !== ""
      wrapMode: Text.WordWrap
      textFormat: Text.PlainText
      text: page.runNote
      color: page.runError !== "" ? page.s.urgent : page.s.dim
      font.family: page.s.fontFamily
      font.pixelSize: Style.font.caption
    }

    HeldLine {
      id: waiting
      s: page.s
      who: page.a.agentId
      kinds: ["extraArgs"]
    }

    // Two across when there is room for two, as the mock-up lays them out.
    CardGrid {
      width: parent.width
      wideAt: Style.space(700)

      Card {
        title: "How it starts"
        foreground: page.s.foreground
        accent: page.s.accent
        fontFamily: page.s.fontFamily
        Column {
          width: parent.width
          spacing: Style.space(12)

          SettingRow {
            id: commandRow
            objectName: "launchCommand"
            width: parent.width
            stacked: true
            visible: page.run !== null && page.run.daemon === true
            label: "Command line"
            hint: "What its next turn starts, built by the same code that starts it."
            foreground: page.s.foreground
            fontFamily: page.s.fontFamily
            Column {
              width: parent.width
              spacing: Style.space(6)
              Rectangle {
                width: parent.width
                visible: commandLine.text !== ""
                height: visible ? commandLine.implicitHeight + Style.space(12) : 0
                radius: Style.cornerRadius
                color: Qt.rgba(page.s.foreground.r, page.s.foreground.g, page.s.foreground.b, 0.04)
                border.width: 1
                border.color: Qt.rgba(page.s.foreground.r, page.s.foreground.g, page.s.foreground.b, 0.16)
                Text {
                  id: commandLine
                  x: Style.space(6)
                  y: Style.space(6)
                  width: parent.width - x * 2
                  wrapMode: Text.WrapAnywhere
                  textFormat: Text.PlainText
                  text: page.run === null ? "" :
                        String(page.run.error || "") !== "" ? String(page.run.error) :
                        String(page.run.line || "") !== "" ? String(page.run.line) :
                        page.run.endpoint ? "No process: each turn is an HTTPS request to " +
                                            String(page.run.endpoint.host || "its endpoint") +
                                            (String(page.run.endpoint.model || "") !== "" ? ", model " + page.run.endpoint.model : "") + "."
                                          : (page.run.program ? "" : "No program is chosen for it, so nothing starts.")
                  color: page.run && String(page.run.error || "") !== "" ? page.s.urgent : page.s.foreground
                  font.family: String(page.run && page.run.line || "") !== "" ? "monospace" : page.s.fontFamily
                  font.pixelSize: Style.font.caption
                }
              }
              Text {
                width: parent.width
                visible: page.run !== null && String(page.run.line || "") !== ""
                wrapMode: Text.WordWrap
                textFormat: Text.PlainText
                text: "The request goes " + String(page.run && page.run.prompt_channel || "on stdin") +
                      ": nothing said is ever in a command line, which every account on this computer " +
                      "can read. Its instructions travel in a private file, named here by its path. " +
                      "Anything that looks like a key is shown as •••."
                color: page.s.dim
                font.family: page.s.fontFamily
                font.pixelSize: Style.font.caption
              }
              Text {
                width: parent.width
                visible: page.runLast !== null
                wrapMode: Text.WordWrap
                textFormat: Text.PlainText
                text: page.runLast === null ? "" :
                      "Last started " + page.when(Number(page.runLast.at || 0)) +
                      (page.runLast.pid ? ", process " + page.runLast.pid : "") +
                      (page.runLast.running ? ", still running" : ", ended") +
                      (page.run.last_same ? ", with the same line." : ", with this line:")
                color: page.s.foreground
                font.family: page.s.fontFamily
                font.pixelSize: Style.font.caption
              }
              Text {
                width: parent.width
                visible: page.runLast !== null && page.run.last_same !== true
                wrapMode: Text.WrapAnywhere
                textFormat: Text.PlainText
                text: page.runLast === null ? "" : String(page.runLast.line || "")
                color: page.s.dim
                font.family: "monospace"
                font.pixelSize: Style.font.caption
              }
            }
          }

          // An endpoint has no program: say why the controls below are not here.
          Text {
            width: parent.width
            visible: !page.reserved && page.endpointAgent
            wrapMode: Text.WordWrap
            textFormat: Text.PlainText
            text: "Extra flags and environment variables are set for a program, and " + page.name +
                  " runs on an endpoint, so there are none here."
            color: page.s.dim
            font.family: page.s.fontFamily
            font.pixelSize: Style.font.caption
          }

          // Phase M17: extra flags. Each judged by the same code the adapter runs
          // at launch; one refused is never saved, and one saved past the page
          // stops its program from starting, with the reason, until removed.
          SettingRow {
            objectName: "set-extraArgs"
            id: flagsRow
            width: parent.width
            stacked: true
            visible: !page.reserved && !page.endpointAgent
            label: "Extra flags"
            hint: waiting.first(["field:" + page.a.agentId + ":extraArgs"], page.flagsOffered
                  ? "Added to the end of its command line, every turn, after Agent Voice's own. A flag that " +
                    "changes its permissions, settings, hooks, MCP servers, plugins, tools, folders, prompt, " +
                    "session or output is refused, here and again when it starts."
                  : "Passed to Claude Code and Codex only: no list of what must be refused has been written " +
                    "for " + (page.s.programLabel(page.program) || "its program") + ", so it is passed none.")
            help: "Every account on this computer can read a command line, through /proc, for as long as " +
                  "the program runs. A key or a password never belongs in a flag: set it as an environment " +
                  "variable below, which is kept in a file only you can read."
            foreground: page.s.foreground
            fontFamily: page.s.fontFamily
            Column {
              width: parent.width
              spacing: Style.space(6)
              Text {
                width: parent.width
                visible: !page.launchArgsReadable
                wrapMode: Text.WordWrap
                textFormat: Text.PlainText
                text: "The saved flags cannot be read, so none are passed. Clear them to start again."
                color: page.s.urgent
                font.family: page.s.fontFamily
                font.pixelSize: Style.font.caption
              }
              Repeater {
                model: page.launchArgs
                Item {
                  id: flagRow
                  required property var modelData
                  required property int index
                  readonly property var verdict: page.verdictOf(index)
                  readonly property bool refused: index >= 16 || (verdict !== null && verdict.ok === false)
                  width: parent.width
                  height: Math.max(flagText.implicitHeight, flagRemove.height)
                  Text {
                    id: flagText
                    anchors.left: parent.left
                    anchors.right: flagRemove.left
                    anchors.rightMargin: Style.space(8)
                    anchors.verticalCenter: parent.verticalCenter
                    wrapMode: Text.WrapAnywhere
                    textFormat: Text.PlainText
                    text: String(flagRow.modelData) +
                          (!page.flagsOffered ? "   · not passed" :
                           flagRow.index >= 16 ? "   · refused: more than 16 extra flags" :
                           flagRow.verdict === null ? "" :
                           flagRow.verdict.ok ? "   ⚠ passed" : "   · refused: " + flagRow.verdict.why)
                    color: flagRow.refused ? page.s.urgent : page.s.foreground
                    font.family: "monospace"
                    font.pixelSize: Style.font.caption
                  }
                  ActionButton {
                    id: flagRemove
                    anchors.right: parent.right
                    anchors.verticalCenter: parent.verticalCenter
                    text: "Remove"
                    bordered: true
                    focusable: true
                    foreground: page.s.foreground
                    fontFamily: page.s.fontFamily
                    fontSize: Style.font.caption
                    onClicked: page.removeFlag(flagRow.index)
                  }
                }
              }
              Text {
                width: parent.width
                visible: page.flagsOffered && page.flagsRefused
                wrapMode: Text.WordWrap
                textFormat: Text.PlainText
                text: "While a refused flag is here its program is not started at all: every turn says why. " +
                      "Remove it, or clear them all."
                color: page.s.urgent
                font.family: page.s.fontFamily
                font.pixelSize: Style.font.caption
              }
              Text {
                width: parent.width
                visible: page.launchArgs.length > 0 && page.lastTurn !== null &&
                         String(page.lastTurn.error || "") !== ""
                wrapMode: Text.WordWrap
                textFormat: Text.PlainText
                text: page.lastTurn === null ? "" :
                      "Its last turn failed (" + String(page.lastTurn.error) + "). If that began when a flag " +
                      "was added, clear them and try again."
                color: page.s.urgent
                font.family: page.s.fontFamily
                font.pixelSize: Style.font.caption
              }
              Flow {
                width: parent.width
                spacing: Style.space(8)
                visible: page.flagsOffered && page.launchArgsReadable
                TextField {
                  id: flagField
                  width: Math.min(parent.width, Style.space(260))
                  placeholderText: "--flag or --flag=value"
                  enabled: page.launchArgs.length < 16
                  foreground: page.s.foreground
                  font.family: "monospace"
                  onTextChanged: page.flagDraft = text
                }
                DangerButton {
                  id: addFlagButton
                  text: "Add"
                  question: "Pass " + page.flagDraft.trim() + " to " + page.name + "'s program on every turn?"
                  confirmText: "Add"
                  maxWidth: flagsRow.width
                  enabled: page.draftVerdict !== null && page.draftVerdict.ok === true &&
                           page.draftChecked === page.flagDraft.trim() && page.launchArgs.length < 16
                  foreground: page.s.foreground
                  urgent: page.s.urgent
                  fontFamily: page.s.fontFamily
                  onConfirmed: page.confirmFlag()
                }
                ActionButton {
                  visible: page.launchArgs.length > 0 || !page.launchArgsReadable
                  text: "Clear all"
                  bordered: true
                  focusable: true
                  tooltipText: "Pass no extra flag. Nothing is lost that cannot be typed again."
                  foreground: page.s.foreground
                  fontFamily: page.s.fontFamily
                  onClicked: page.putLaunch("extraArgs", [])
                }
              }
              ActionButton {
                visible: !page.launchArgsReadable
                text: "Clear them"
                bordered: true
                focusable: true
                foreground: page.s.foreground
                fontFamily: page.s.fontFamily
                onClicked: page.putLaunch("extraArgs", [])
              }
              Text {
                width: parent.width
                visible: page.flagsOffered && page.flagDraft.trim() !== ""
                wrapMode: Text.WordWrap
                textFormat: Text.PlainText
                text: page.draftVerdict === null || page.draftChecked !== page.flagDraft.trim() ? "Checking…" :
                      page.draftVerdict.ok
                        ? "⚠ Not one Agent Voice knows to be a way round its settings. It is passed as you " +
                          "typed it, after you confirm; a flag its program does not know stops every turn " +
                          "until it is removed."
                        : "Refused, and not saved: " + page.draftVerdict.why + "."
                color: page.draftVerdict !== null && page.draftVerdict.ok === false &&
                       page.draftChecked === page.flagDraft.trim() ? page.s.urgent : page.s.dim
                font.family: page.s.fontFamily
                font.pixelSize: Style.font.caption
              }
              Text {
                width: parent.width
                visible: page.flagError !== ""
                wrapMode: Text.WordWrap
                textFormat: Text.PlainText
                text: page.flagError.indexOf("Not ") === 0 ? page.flagError : "Could not check them: " + page.flagError
                color: page.s.urgent
                font.family: page.s.fontFamily
                font.pixelSize: Style.font.caption
              }
            }
          }

          // Phase M17: environment variables, in a 0600 file. Names only are shown.
          SettingRow {
            objectName: "agentEnv"
            id: envRow
            width: parent.width
            stacked: true
            visible: !page.reserved && !page.endpointAgent
            label: "Environment variables"
            hint: page.flagsOffered
                  ? "Set for its program's process, and kept in a file only you can read " +
                    "(~/.config/agentvoice/agent-env.json), never in the settings. A value is never shown " +
                    "again, logged or sent anywhere: to change one, set it again."
                  : "Set for Claude Code and Codex only, so " + page.name + " is given none."
            help: "A name that changes which code runs, where files are found, where its traffic goes, or " +
                  "how its program or Agent Voice works is refused: PATH, HOME, LD_*, PYTHON*, NODE_*, " +
                  "XDG_*, the proxies, *_BASE_URL and the other addresses, CLAUDE_*, CODEX_*, AGENTVOICE_* " +
                  "and others. API keys such as ANTHROPIC_API_KEY or OPENAI_API_KEY are what this is for."
            foreground: page.s.foreground
            fontFamily: page.s.fontFamily
            Column {
              width: parent.width
              spacing: Style.space(6)
              Text {
                width: parent.width
                visible: page.envProblem !== ""
                wrapMode: Text.WordWrap
                textFormat: Text.PlainText
                text: "Its environment file cannot be used (" + page.envProblem + "), so no agent is given " +
                      "any of these until it is put right."
                color: page.s.urgent
                font.family: page.s.fontFamily
                font.pixelSize: Style.font.caption
              }
              Repeater {
                model: page.envNames
                Item {
                  id: envItem
                  required property var modelData
                  readonly property string why: page.flagsOffered ? page.envWhy(String(modelData)) : ""
                  width: parent.width
                  height: envRemove.armed ? envRemove.height : Math.max(envText.implicitHeight, envRemove.height)
                  Text {
                    id: envText
                    // The question under Remove takes the row, and names the variable.
                    visible: !envRemove.armed
                    anchors.left: parent.left
                    anchors.right: envRemove.left
                    anchors.rightMargin: Style.space(8)
                    anchors.verticalCenter: parent.verticalCenter
                    wrapMode: Text.Wrap
                    textFormat: Text.PlainText
                    text: String(envItem.modelData) + (envItem.why !== "" ? "   · refused: " + envItem.why
                          : "   · set" + (page.flagsOffered ? "" : ", not passed"))
                    color: envItem.why !== "" ? page.s.urgent : page.s.foreground
                    font.family: "monospace"
                    font.pixelSize: Style.font.caption
                  }
                  DangerButton {
                    id: envRemove
                    anchors.right: parent.right
                    anchors.verticalCenter: parent.verticalCenter
                    text: "Remove"
                    question: "Remove " + String(envItem.modelData) + "? Its value is kept nowhere else."
                    confirmText: "Remove"
                    maxWidth: envRow.width
                    enabled: !page.envBusy && !page.a.shadowed
                    foreground: page.s.foreground
                    urgent: page.s.urgent
                    fontFamily: page.s.fontFamily
                    onConfirmed: page.removeEnv(String(envItem.modelData))
                  }
                }
              }
              Text {
                width: parent.width
                visible: page.flagsOffered && page.anyEnvRefused
                wrapMode: Text.WordWrap
                textFormat: Text.PlainText
                text: "While a refused variable is here its program is not started at all: every turn says why. " +
                      "Remove it."
                color: page.s.urgent
                font.family: page.s.fontFamily
                font.pixelSize: Style.font.caption
              }
              Flow {
                width: parent.width
                spacing: Style.space(8)
                visible: page.flagsOffered
                TextField {
                  id: envNameField
                  width: Math.min(parent.width, Style.space(180))
                  placeholderText: "NAME"
                  foreground: page.s.foreground
                  font.family: "monospace"
                }
                TextField {
                  id: envValueField
                  width: Math.min(parent.width, Style.space(220))
                  placeholderText: "value"
                  password: true
                  foreground: page.s.foreground
                  font.family: "monospace"
                }
                ActionButton {
                  text: "Set"
                  bordered: true
                  focusable: true
                  enabled: !page.envBusy && !page.a.shadowed && /^[A-Za-z_][A-Za-z0-9_]{0,63}$/.test(envNameField.text.trim())
                  // No tooltip: the row's hint says it, and a tooltip here was
                  // drawn over the Remove button of the variable just above.
                  foreground: page.s.foreground
                  fontFamily: page.s.fontFamily
                  onClicked: page.submitEnv()
                }
                DangerButton {
                  id: clearEnvButton
                  visible: page.envNames.length > 1
                  text: "Remove all"
                  question: "Remove all " + page.envNames.length + " of " + page.name + "'s environment " +
                            "variables? Their values are kept nowhere else."
                  confirmText: "Remove all"
                  maxWidth: envRow.width
                  enabled: !page.envBusy && !page.a.shadowed
                  foreground: page.s.foreground
                  urgent: page.s.urgent
                  fontFamily: page.s.fontFamily
                  onConfirmed: page.clearEnv(page.envNames)
                }
              }
              Text {
                width: parent.width
                visible: page.envNote !== ""
                wrapMode: Text.WordWrap
                textFormat: Text.PlainText
                text: page.envNote
                color: page.envNote.indexOf("Not ") === 0 ? page.s.urgent : page.s.foreground
                font.family: page.s.fontFamily
                font.pixelSize: Style.font.caption
              }
            }
          }

          SettingRow {
            width: parent.width
            stacked: true
            visible: page.run !== null && String(page.run.cwd || "") !== ""
            label: "Working directory"
            hint: "Where its program runs, and what “inside the project” means for Can edit files."
            foreground: page.s.foreground
            fontFamily: page.s.fontFamily
            Flow {
              width: parent.width
              spacing: Style.space(10)
              Text {
                width: Math.min(implicitWidth, parent.width)
                wrapMode: Text.WrapAnywhere
                textFormat: Text.PlainText
                text: String(page.run && page.run.cwd || "")
                color: page.s.foreground
                font.family: "monospace"
                font.pixelSize: Style.font.caption
                height: Math.max(implicitHeight, cwdLink.height)
                verticalAlignment: Text.AlignVCenter
              }
              ActionButton {
                id: cwdLink
                text: "Project folder: Setup →"
                focusable: true
                foreground: page.s.foreground
                fontFamily: page.s.fontFamily
                fontSize: Style.font.caption
                onClicked: page.s.goTo("agents", "", "setup")
              }
            }
          }
        }
      }

      Card {
        title: "Conversation"
        foreground: page.s.foreground
        accent: page.s.accent
        fontFamily: page.s.fontFamily
        Column {
          width: parent.width
          spacing: Style.space(12)

          SettingRow {
            width: parent.width
            stacked: true
            visible: page.runSession !== null
            label: "Session"
            foreground: page.s.foreground
            fontFamily: page.s.fontFamily
            Column {
              width: parent.width
              spacing: Style.space(6)
              Text {
                width: parent.width
                wrapMode: Text.WrapAnywhere
                textFormat: Text.PlainText
                text: {
                  var x = page.runSession
                  if (!x) return ""
                  if (!x.remembers) return "Starts fresh every turn: its program keeps no conversation here."
                  if (x.resume === false) return "Resume is off: every turn starts fresh."
                  if (!x.id) return page.run.endpoint ? "Keeps the last " + page.run.endpoint.history_turns +
                                                        " turns and sends them with each request."
                                                      : "No conversation yet: its next turn starts one."
                  return "Session " + x.id + " · its next turn resumes it · " + Number(x.turns || 0) +
                         (Number(x.turns || 0) === 1 ? " turn" : " turns") + " in it since Agent Voice started"
                }
                color: page.s.foreground
                font.family: page.s.fontFamily
                font.pixelSize: Style.font.caption
              }
            }
          }

          // Phase M17: resume, and Start fresh. Resume off sends every turn with no
          // session (the daemon decides, turn by turn); Start fresh ends this
          // agent's conversation only, and its "allow all in this chat" with it.
          ToggleRow {
            objectName: "set-resume"
            width: parent.width
            visible: !page.reserved && !page.endpointAgent
            label: "Resume its conversation"
            hint: page.launchResume ? "Each turn carries on from the last."
                                    : "Every turn starts fresh: it remembers nothing between them."
            help: "Off, it is sent each request with no conversation behind it, as if just started, and a " +
                  "saved chat continued with it is read back to it instead. Its process is started again " +
                  "for every turn, which costs about a second."
            disabledReason: ["claude", "codex", "agy"].indexOf(page.program) >= 0 ? ""
                            : (page.s.programLabel(page.program) || "Its program") + " keeps no conversation here, " +
                              "so every turn starts fresh anyway."
            checked: page.launchResume
            changed: !page.launchResume
            foreground: page.s.foreground
            fontFamily: page.s.fontFamily
            onToggled: page.putLaunch("resume", !checked)
            onReset: page.putLaunch("resume", true)
          }
          Text {
            width: parent.width
            visible: !page.reserved && page.endpointAgent
            wrapMode: Text.WordWrap
            textFormat: Text.PlainText
            text: "Resume and the program's time limits are not used on an endpoint. Its own time limit " +
                  "and the turns it keeps are on Setup."
            color: page.s.dim
            font.family: page.s.fontFamily
            font.pixelSize: Style.font.caption
          }
          Flow {
            width: parent.width
            visible: !page.reserved
            spacing: Style.space(10)
            Text {
              width: Math.min(implicitWidth, parent.width)
              wrapMode: Text.WordWrap
              textFormat: Text.PlainText
              text: "End " + page.name + "'s conversation now; its next turn starts a new one."
              color: page.s.dim
              font.family: page.s.fontFamily
              font.pixelSize: Style.font.caption
              height: Math.max(implicitHeight, freshButton.height)
              verticalAlignment: Text.AlignVCenter
            }
            DangerButton {
              id: freshButton
              objectName: "startFresh"
              text: "Start fresh"
              question: "End " + page.name + "'s conversation? This one stays in Chats."
              confirmText: "Start fresh"
              maxWidth: parent.width
              enabled: !freshStarter.running && !page.a.shadowed
              foreground: page.s.foreground
              urgent: page.s.urgent
              fontFamily: page.s.fontFamily
              onConfirmed: page.startFresh()
            }
          }
          Text {
            width: parent.width
            visible: page.freshNote !== ""
            wrapMode: Text.WordWrap
            textFormat: Text.PlainText
            text: page.freshNote
            color: page.freshNote.indexOf("Not ") === 0 ? page.s.urgent : page.s.foreground
            font.family: page.s.fontFamily
            font.pixelSize: Style.font.caption
          }

          // Made again for each agent: a slider moved with the arrow keys saves half
          // a second later, or as it goes (VoiceSlider), and on the agent it was
          // moved for.
          Repeater {
            model: [{ id: page.target, index: page.index, shared: page.a.sharesId }]
            Column {
              id: limits
              required property var modelData
              width: parent.width
              spacing: Style.space(12)

              // Read from the agent they were built for as well, so the next one's
              // value never passes for this one's.
              AgentContext { id: whose; s: page.s; agentId: limits.modelData.id; at: limits.modelData.index }
              readonly property int idle: page.limitOf(
                  whose.isMain ? s.setting("mainIdleTimeoutS", 90) : whose.entry.idleTimeoutS, 90, 30, 600)
              // Multi-agent M10: the limit while a step it started is unfinished,
              // as runtime.work_timeout_choice holds it.
              readonly property int work: page.limitOf(
                  whose.isMain ? s.setting("mainWorkTimeoutS", 900) : whose.entry.workTimeoutS, 900, 120, 3600)

              // Phase M17: the hung-turn limit, per agent (an endpoint's is on
              // Setup, with the rest of its endpoint).
              SliderRow {
                objectName: "set-idleTimeoutS"
                saveWhenGone: true
                width: parent.width
                visible: !page.reserved && !page.endpointAgent
                foreground: page.s.foreground
                fontFamily: page.s.fontFamily
                label: "Stop a turn after"
                hint: "Seconds with nothing at all from its program. A turn that is still producing " +
                             "output is never stopped." +
                             (page.program === "agy" ? " Antigravity counts it from the start of the turn." : "")
                value: limits.idle
                defaultValue: 90
                changed: limits.idle !== 90
                minimum: 30; maximum: 600; stepSize: 10
                unit: " s"
                onCommitted: function(v) { page.putLaunch("idleTimeoutS", Math.round(v), limits.modelData) }
                onReset: page.putLaunch("idleTimeoutS", 90, limits.modelData)
              }

              // Multi-agent M10: the limit while a step it started is unfinished --
              // a long command, or a delegated task whose program says nothing.
              SliderRow {
                objectName: "set-workTimeoutS"
                saveWhenGone: true
                width: parent.width
                visible: !page.reserved && !page.endpointAgent && page.workLimitOffered
                foreground: page.s.foreground
                fontFamily: page.s.fontFamily
                label: "While a step is unfinished"
                hint: "Seconds with nothing from its program while something it started has not " +
                      "finished, and for a task another agent gave it. Never shorter than the limit above" +
                      (limits.work < limits.idle
                       ? ": this is shorter, so " + limits.idle + " s applies." : ".")
                value: limits.work
                defaultValue: 900
                changed: limits.work !== 900
                minimum: 120; maximum: 3600; stepSize: 60
                unit: " s"
                onCommitted: function(v) { page.putLaunch("workTimeoutS", Math.round(v), limits.modelData) }
                onReset: page.putLaunch("workTimeoutS", 900, limits.modelData)
              }
            }
          }

          SettingRow {
            width: parent.width
            stacked: true
            visible: page.runTimeouts !== null
            label: "Timeouts"
            foreground: page.s.foreground
            fontFamily: page.s.fontFamily
            Flow {
              width: parent.width
              spacing: Style.space(10)
              Text {
                width: Math.min(implicitWidth, parent.width)
                wrapMode: Text.WordWrap
                textFormat: Text.PlainText
                text: {
                  var t = page.runTimeouts
                  if (!t) return ""
                  var parts = ["Stopped after " + Math.round(Number(t.idle_s || 0)) + " seconds with nothing from it"]
                  if (t.work_s !== undefined)
                    parts.push("after " + Math.round(Number(t.work_s)) + " seconds while a step it started is unfinished")
                  if (t.keep_warm_s !== undefined)
                    parts.push("between turns its process waits " + Math.round(Number(t.keep_warm_s) / 60) +
                               " minutes for the next one, then is let go (fixed in this version)")
                  return parts.join("; ") + "."
                }
                color: page.s.foreground
                font.family: page.s.fontFamily
                font.pixelSize: Style.font.caption
                height: Math.max(implicitHeight, timeoutLink.visible ? timeoutLink.height : 0)
                verticalAlignment: Text.AlignVCenter
              }
              ActionButton {
                id: timeoutLink
                visible: page.run !== null && page.run.endpoint !== undefined && page.run.endpoint !== null
                text: "Change on Setup →"
                focusable: true
                foreground: page.s.foreground
                fontFamily: page.s.fontFamily
                fontSize: Style.font.caption
                onClicked: page.s.goTo("agents", "", "setup")
              }
            }
          }
        }
      }
    }

    // Full width: what it is sent has lines too long for half of one.
    Card {
      width: parent.width
      objectName: "mcpServers"
      title: "MCP servers"
      foreground: page.s.foreground
      accent: page.s.accent
      fontFamily: page.s.fontFamily
      Column {
        width: parent.width
        spacing: Style.space(12)

        Text {
          width: parent.width
          wrapMode: Text.WordWrap
          textFormat: Text.PlainText
          text: "What it is given comes from Agent Voice. What it said it started comes from the " +
              "program itself, when its last process began; only Claude Code says."
          color: page.s.dim
          font.family: page.s.fontFamily
          font.pixelSize: Style.font.caption
        }
        Column {
          width: parent.width
          spacing: Style.space(3)
          Text {
            width: parent.width
            visible: page.run === null || (page.run.servers || []).length === 0
            wrapMode: Text.WordWrap
            textFormat: Text.PlainText
            text: page.run !== null && page.run.daemon === true
                  ? "It is given no MCP server."
                  : "Nothing to show until Agent Voice has said what it launches."
            color: page.s.dim
            font.family: page.s.fontFamily
            font.pixelSize: Style.font.caption
          }
          Repeater {
            model: page.run ? (page.run.servers || []) : []
            Text {
              required property var modelData
              width: parent.width
              wrapMode: Text.WordWrap
              textFormat: Text.PlainText
              text: page.serverLine(modelData)
              color: String(modelData.seen || "") === "failed" ? page.s.urgent : page.s.foreground
              font.family: page.s.fontFamily
              font.pixelSize: Style.font.caption
            }
          }
          ActionButton {
            text: "Tools & skills →"
            focusable: true
            foreground: page.s.foreground
            fontFamily: page.s.fontFamily
            fontSize: Style.font.caption
            onClicked: page.s.goTo("agents", "", "tools")
          }
        }
      }
    }

    Card {
      width: parent.width
      title: "Activity"
      foreground: page.s.foreground
      accent: page.s.accent
      fontFamily: page.s.fontFamily
      Column {
        width: parent.width
        spacing: Style.space(12)

        SettingRow {
          width: parent.width
          stacked: true
          objectName: "promptSent"
          label: "What it is sent"
          hint: "Everything ahead of each request, in the order it is sent, built the way its " +
                "program builds it. Each piece shows its text only when you ask."
          foreground: page.s.foreground
          fontFamily: page.s.fontFamily
          Column {
            width: parent.width
            spacing: Style.space(8)
            Flow {
              width: parent.width
              spacing: Style.space(10)
              Text {
                width: Math.min(implicitWidth, parent.width)
                wrapMode: Text.WordWrap
                textFormat: Text.PlainText
                text: page.toldError !== "" ? "Could not show it: " + page.toldError :
                      page.told === null ? (teller.running ? "Reading…" : "") :
                      page.told.total + " characters in " + page.told.pieces.length +
                      (page.told.pieces.length === 1 ? " piece" : " pieces") + " (about " +
                      Math.round(page.told.total / 4) + " tokens)" +
                      (page.told.runs ? "" : " · Agent Voice cannot run this program, so it is sent nothing")
                color: page.toldError !== "" ? page.s.urgent : page.s.foreground
                font.family: page.s.fontFamily
                font.pixelSize: Style.font.caption
                height: Math.max(implicitHeight, revealButton.height)
                verticalAlignment: Text.AlignVCenter
              }
              ActionButton {
                id: revealButton
                visible: page.told !== null && page.told.pieces.length > 0
                text: page.revealPrompt ? "Hide all" : "Show all"
                bordered: true
                focusable: true
                foreground: page.s.foreground
                fontFamily: page.s.fontFamily
                fontSize: Style.font.caption
                onClicked: page.revealPrompt = !page.revealPrompt
              }
            }
            PromptPreview {
              id: advancedPrompt
              width: parent.width
              concealed: true
              revealAll: page.revealPrompt
              parts: page.told === null ? [] :
                     page.told.pieces.map(function(x) {
                       return { label: x.label, from: x.source, text: x.text, how: x.precedence, chars: x.chars }
                     }).concat((page.told.beside || []).map(function(x) {
                       return { label: x.label, from: x.source, text: "", note: x.note }
                     }))
              foreground: page.s.foreground
              fontFamily: page.s.fontFamily
            }
          }
        }

        SettingRow {
          width: parent.width
          stacked: true
          visible: page.run !== null
          objectName: "recentLog"
          label: "Recent log"
          hint: "Structural lines only: how long each turn took, tools by name, failures by kind. " +
                "Never anything said, even with speech logging on."
          foreground: page.s.foreground
          fontFamily: page.s.fontFamily
          Column {
            width: parent.width
            spacing: Style.space(3)
            Text {
              visible: page.run !== null && (page.run.log || []).length === 0
              text: page.run && page.run.daemon ? "Nothing yet since Agent Voice started." : "Nothing to show."
              textFormat: Text.PlainText
              color: page.s.dim
              font.family: page.s.fontFamily
              font.pixelSize: Style.font.caption
            }
            Repeater {
              // Newest first, at most twelve: the full ring is in the journal too.
              model: page.run ? (page.run.log || []).slice(-12).reverse() : []
              Text {
                required property var modelData
                width: parent.width
                wrapMode: Text.WordWrap
                textFormat: Text.PlainText
                text: page.clock(Number(modelData.at || 0)) + "   " + String(modelData.text || "")
                color: String(modelData.error || "") !== "" ? page.s.urgent : page.s.foreground
                font.family: "monospace"
                font.pixelSize: Style.font.caption
              }
            }
            ActionButton {
              text: "Open full log"
              iconText: "\u{f0219}"
              bordered: true
              focusable: true
              tooltipText: "Agent Voice's whole journal in a terminal, for every agent"
              foreground: page.s.foreground
              fontFamily: page.s.fontFamily
              onClicked: page.openLog()
            }
          }
        }

        SettingRow {
          width: parent.width
          stacked: true
          visible: page.run !== null
          objectName: "recentDecisions"
          label: "Recent permission decisions"
          hint: "Recorded by the permission hook, which Claude Code agents run: the tool's name and " +
                "what was decided, never what it was asked to do."
          foreground: page.s.foreground
          fontFamily: page.s.fontFamily
          Column {
            width: parent.width
            spacing: Style.space(3)
            Text {
              visible: page.run !== null && (page.run.decisions || []).length === 0
              text: "None recorded."
              textFormat: Text.PlainText
              color: page.s.dim
              font.family: page.s.fontFamily
              font.pixelSize: Style.font.caption
            }
            Repeater {
              model: page.run ? (page.run.decisions || []) : []
              Text {
                required property var modelData
                width: parent.width
                wrapMode: Text.WordWrap
                textFormat: Text.PlainText
                text: page.when(Number(modelData.at || 0)) + "   " + String(modelData.tool || "?") + "   " +
                      (modelData.decision === "allow" ? "allowed" : "refused") +
                      (String(modelData.how_words || "") !== "" ? " · " + modelData.how_words : "") +
                      (String(modelData.level || "") !== "" ? " · at " + page.s.levelLabel(String(modelData.level)) : "")
                color: modelData.decision === "allow" ? page.s.foreground : page.s.urgent
                font.family: page.s.fontFamily
                font.pixelSize: Style.font.caption
              }
            }
          }
        }
      }
    }

    Card {
      width: parent.width
      title: "This agent"
      foreground: page.s.foreground
      accent: page.s.accent
      fontFamily: page.s.fontFamily
      Column {
        width: parent.width
        spacing: Style.space(12)

        SettingRow {
          width: parent.width
          label: "Id"
          hint: "What its folder, saved chats and permissions know it by. It never changes, not even on a rename."
          foreground: page.s.foreground
          fontFamily: page.s.fontFamily
          Text {
            text: page.target
            textFormat: Text.PlainText
            color: page.s.foreground
            font.family: "monospace"
            font.pixelSize: Style.font.caption
          }
        }

        SettingRow {
          width: parent.width
          stacked: true
          label: "Folder"
          hint: "Its files can be edited here or by hand; a hand edit applies on its next turn."
          foreground: page.s.foreground
          fontFamily: page.s.fontFamily
          Column {
            width: parent.width
            spacing: Style.space(6)
            Text {
              width: parent.width
              wrapMode: Text.WrapAnywhere
              textFormat: Text.PlainText
              text: page.folderPath
              color: page.s.dim
              font.family: "monospace"
              font.pixelSize: Style.font.caption
            }
            Flow {
              width: parent.width
              spacing: Style.space(8)
              ActionButton {
                objectName: "openFolder"
                text: "Open folder"
                iconText: "\u{f0770}"
                bordered: true
                focusable: true
                enabled: !page.folderMissing
                foreground: page.s.foreground
                fontFamily: page.s.fontFamily
                onClicked: page.openFolder(page.folderPath)
              }
              ActionButton {
                objectName: "exportAgent"
                text: "Export"
                iconText: "\u{f0207}"
                tooltipText: "Copy its role, personality, instructions and skills to a new folder in Downloads"
                bordered: true
                focusable: true
                enabled: !page.folderMissing && !page.s.folders.busy
                foreground: page.s.foreground
                fontFamily: page.s.fontFamily
                onClicked: page.s.folders.exportFolder(page.target)
              }
              // Phase M17: a new agent from this one. What the copy holds is the
              // daemon's decision (agent_manage.py); it is made switched off.
              ActionButton {
                objectName: "duplicateAgent"
                text: "Duplicate"
                iconText: "\u{f018f}"
                tooltipText: page.s.voiceAgents.length >= page.s.maxAgents
                             ? "There are already " + page.s.maxAgents + " agents; remove one first"
                             : "A new agent, switched off, with a copy of its role, personality, " +
                               "instructions and skills, and none of its permissions"
                bordered: true
                focusable: true
                enabled: !page.folderMissing && !page.s.folders.busy && !page.a.shadowed &&
                         page.s.voiceAgents.length < page.s.maxAgents
                foreground: page.s.foreground
                fontFamily: page.s.fontFamily
                onClicked: page.s.folders.duplicate(page.target)
              }
              // Phase M17: the folder and the settings entry go to the trash
              // first (agent_manage.reset), so Undo or Restore gives it back.
              DangerButton {
                id: resetButton
                objectName: "resetAgent"
                visible: !page.isMain && page.index >= 0
                text: "Reset to defaults"
                question: "Reset " + page.name + " to a new agent's settings and folder? Restore undoes it."
                confirmText: "Reset"
                maxWidth: parent.width
                enabled: !page.s.folders.busy
                foreground: page.s.foreground
                urgent: page.s.urgent
                fontFamily: page.s.fontFamily
                onConfirmed: page.s.folders.resetAgent(page.index)
              }
              // Moves the folder and the settings entry to the trash; Undo, at
              // the top of the page, and the All view's trash give it back.
              DangerButton {
                id: removeButton
                objectName: "removeAgent"
                visible: !page.isMain && page.index >= 0
                text: "Remove"
                question: "Really remove " + page.name + "?"
                confirmText: "Remove"
                maxWidth: parent.width
                enabled: !page.s.folders.busy
                foreground: page.s.foreground
                urgent: page.s.urgent
                fontFamily: page.s.fontFamily
                onConfirmed: page.s.folders.remove(page.index)
              }
            }
            Text {
              width: parent.width
              wrapMode: Text.WordWrap
              textFormat: Text.PlainText
              text: "Duplicate makes a new agent, switched off until you give it a wake phrase of its own: " +
                    "a copy of " + page.name + "'s role, personality, instructions and skills, its program, " +
                    "model, voice and folder. Nothing it was allowed comes with it: it starts at Ask, with " +
                    "no tool switched on, no crew link, no chat, note, session, extra flag or environment " +
                    "variable; anything switched off for " + page.name + " stays off."
              color: page.s.dim
              font.family: page.s.fontFamily
              font.pixelSize: Style.font.caption
            }
            Text {
              width: parent.width
              wrapMode: Text.WordWrap
              textFormat: Text.PlainText
              text: page.isMain
                    ? "The main agent cannot be reset or removed: it cannot go to the trash, so nothing could undo it."
                    : "Reset to defaults puts back its role, personality, instructions, skills and notes as a " +
                      "new agent's (the starting templates), and its program (Claude Code), model, effort, " +
                      "voice, permission level (Ask), tools, skills switched off, notes and collaboration " +
                      "switches, project folder, resume, hung-turn limit and extra flags. Kept: its name, " +
                      "wake phrase, switch, chats, crew links and environment variables. Its conversation " +
                      "ends. Its folder and settings go to the trash first, so Restore puts it back as it was."
              color: page.s.dim
              font.family: page.s.fontFamily
              font.pixelSize: Style.font.caption
            }
          }
        }

        // What the last folder operation did, or why it failed. The Undo for a
        // removal or a reset is at the top of the page.
        Text {
          width: parent.width
          visible: page.s.folders.done !== ""
          wrapMode: Text.WrapAnywhere
          textFormat: Text.PlainText
          text: page.s.folders.done
          color: page.s.foreground
          font.family: page.s.fontFamily
          font.pixelSize: Style.font.caption
        }
        Text {
          width: parent.width
          visible: page.s.folders.note !== ""
          wrapMode: Text.WordWrap
          textFormat: Text.PlainText
          text: page.s.folders.note
          color: page.s.urgent
          font.family: page.s.fontFamily
          font.pixelSize: Style.font.caption
        }
      }
    }

  }
}
