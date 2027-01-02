import QtQuick
import Quickshell.Io
import qs.Commons
import qs.Commons as Commons
import qs.Ui
import ".."
import "../ui"

// Tools & skills (one agent, on the Agents page): what it can be given, and
// its own switches for it, written through the overlay's setAgentTool and
// setAgentSkill, whose one caller this is.
Column {
  id: page

  required property var s
  // The chosen agent (AgentContext.qml), read only.
  required property var a
  // On screen now. Every read and timer here waits for it.
  property bool active: false

  width: parent ? parent.width : 0
  spacing: Style.space(10)

  // The agent, by the names this file uses.
  readonly property string target: a.agentId
  readonly property string name: a.label
  readonly property bool isMain: a.isMain
  readonly property bool reserved: a.reserved

  // --- Tools & skills -------------------------------------------------------------
  // Everything this agent can be given (merged plan, Phase 13), from `agents
  // catalog`, the daemon's own resolution: each tool switched on or off (its
  // own switch, or the setting for every agent), whether its program can use
  // it and why not, and whether it asks first at its level; then its skills.
  // Since M10 this is the home of an agent's own tool switches, written
  // through `s.setAgentTool` (the agent's Setup tab shows a summary), and of the
  // tools found on this machine (tooldetect.py).
  property var catalog: null
  property string catalogError: ""
  // Read while on screen; a change meanwhile is read on coming back.
  property bool catalogWaits: false
  onActiveChanged: {
    if (active && catalogWaits) loadCatalog()
    else if (!active) asked = null
  }
  // Nothing to draw yet: settings search waits for it (Settings.revealStep).
  readonly property bool reading: !reserved && catalog === null && catalogError === ""
  Component.onCompleted: loadCatalog()
  onTargetChanged: {
    catalog = null; catalogError = ""; skillNote = ""; toolNote = ""; howOpen = false
    // A question open for one agent is not a question about the next.
    confirming = ""; confirmValue = ""; asked = null
    loadCatalog()
  }
  // Nor for another entry of the same id.
  readonly property int index: a.index
  onIndexChanged: { confirming = ""; confirmValue = ""; asked = null; skillNote = "" }
  // Everything the reading is built from: its folder and the communal one,
  // who the daemon can reach, and the settings, all of them. A list of the
  // ones that matter left out `sharedTools` for months, so a row said a tool
  // was off for every agent after it had been turned on.
  readonly property string catalogWatch: a.watch + JSON.stringify(s.vAgentFiles) + JSON.stringify(s.folders.folders) +
                                         JSON.stringify(s.vCrew) + JSON.stringify(s.cfg) + s.mainKey
  onCatalogWatchChanged: catalogDelay.restart()
  function loadCatalog() {
    if (page.reserved) { catalog = null; return }
    if (!page.active) { catalogWaits = true; return }
    catalogWaits = false
    if (cataloger.running) { catalogDelay.restart(); return }
    cataloger.forTarget = page.target
    cataloger.answered = false
    cataloger.err = ""
    if (page.asked !== null) page.asked.read = true
    cataloger.command = ["agentvoice", "agents", "catalog", page.target, "--json"]
    cataloger.running = true
  }
  Timer { id: catalogDelay; interval: 250; onTriggered: page.loadCatalog() }

  // A found tool's switch (M10). Off, and back to every agent when that is
  // off, are written at once; anything that turns it on -- On, or following
  // every agent while that is on -- first shows what it runs and asks
  // (ToolConfirm), and is written only from its onConfirmed.
  property string confirming: ""
  property string confirmValue: ""
  // "As every agent" picked, and waiting for a reading begun after the click:
  // { id, read }. What that turns on was decided somewhere else, perhaps a
  // moment ago, so it is never judged by the row on screen.
  property var asked: null
  property string toolNote: ""
  function toolRow(id) {
    var rows = toolsTab.c ? toolsTab.c.detected || [] : []
    for (var i = 0; i < rows.length; i++) if (rows[i].id === id) return rows[i]
    return null
  }
  function askTool(id, v) {
    page.toolNote = ""
    page.asked = null
    if (v !== "inherit") { page.judgeTool(id, v); return }
    page.confirming = ""
    page.asked = { id: id, read: false }
    page.loadCatalog()
  }
  // The reading asked for ended, with a new catalog or without one.
  function readingDone(answered) {
    if (page.asked === null || page.asked.read !== true) return
    var id = page.asked.id
    page.asked = null
    if (answered && page.toolRow(id) !== null) page.judgeTool(id, "inherit")
    else page.toolNote = "Not changed: what every agent has could not be read just now. Try again."
  }
  // The switch for every agent as it is this moment, which can be newer than
  // the row.
  function sharedNow(id) {
    var all = page.s.setting("sharedTools", {})
    var v = all && typeof all === "object" ? all[id] : undefined
    return typeof v === "string" ? v : ""
  }
  function judgeTool(id, v) {
    var row = page.toolRow(id)
    if (row === null) return
    var turnsOn = v === "on" || (v === "inherit" && ((row.shared === "on" && !row.shared_changed) ||
                                                     (row.fp !== "" && page.sharedNow(id) === "on:" + row.fp)))
    if (turnsOn && row.can && row.fp !== "") {
      if (v === row.choice && !row.changed && row.on) return
      page.confirmValue = v
      page.confirming = id
      return
    }
    page.confirming = ""
    if (v === "on") return            // cannot be used, or nothing to approve
    if (v !== row.choice || row.changed) page.s.setAgentTool(page.target, id, v, page.a.index)
  }
  // The one line under a found tool, when there is something to read: why
  // it cannot be used, a change since it was turned on, or a ⚠ warning.
  function toolAlert(r) {
    if (!r.can) return r.why_not
    if (r.changed) return "Changed since you turned it on, so it is off until you turn it on again."
    if (r.shared_changed && r.choice === "inherit") return "Off: changed since it was turned on for every agent."
    return String(r.asks || "").indexOf("⚠") === 0 ? r.asks : ""
  }
  // Behind the row's "?": the status in words, what it asks, and the rest.
  function toolHelp(r) {
    if (!r.can) return ""
    return [page.toolStatus(r) + ".", String(r.asks || "").indexOf("⚠") === 0 ? "" : r.asks,
            r.kind === "cli" ? "Told, not enforced: a shell can still run it." : "",
            String(r.note || "")].filter(Boolean).join(" ")
  }
  // One line: what it has, and where that comes from.
  function toolStatus(r) {
    if (!r.can) return r.why_not
    if (r.changed)
      return "Changed since you turned it on, so it is off until you turn it on again."
    if (r.on) {
      var live = r.live === "connected" ? " · running in its last session"
                 : r.live !== "" ? " · " + r.live + " in its last session" : ""
      return "On" + (r.choice === "inherit" ? ", as for every agent" : ", " + page.name + "'s own") + live
    }
    if (r.choice === "off") return "Off, " + page.name + "'s own switch"
    if (r.shared_changed) return "Off: changed since it was turned on for every agent"
    return "Off, as for every agent"
  }
  // Runs a command and says when it did not work: `ended` once it has, with
  // why, or "". Its exit and its words are in a moment after it stops, and a
  // command that never started has neither.
  component Runner: Process {
    id: job
    property int code: -1
    property string err: ""
    signal ended(string why)
    function begin(argv) {
      if (running || settle.running) return false
      code = -1; err = ""
      command = argv
      running = true
      return true
    }
    onExited: function(exitCode, exitStatus) { job.code = exitCode }
    stderr: StdioCollector { onStreamFinished: job.err = String(text).trim() }
    readonly property Timer settle: Timer {
      interval: 100
      onTriggered: job.ended(job.code === 0 ? "" : job.err !== "" ? job.err.split("\n").pop().replace(/^agentvoice [a-z]+: /, "")
                             : job.code === -1 ? "the agentvoice command could not be run" : "agentvoice did not say why")
    }
    onRunningChanged: if (!running) settle.restart()
  }
  Runner {
    id: rescanner
    onEnded: function(why) {
      page.toolNote = why === "" ? "" : "Not scanned: " + why + "."
      page.loadCatalog()
    }
  }
  Runner {
    id: dismisser
    onEnded: function(why) {
      page.toolNote = why === "" ? "" : "Not dismissed: " + why + "."
      page.loadCatalog()
    }
  }
  // The commands read shell.json from disk, which the store writes after
  // the page already shows a change: read again once a save has landed
  // (Phase 13 review: a switch could show its old value after saving).
  Connections {
    target: page.s.store
    function onSaved(key) { catalogDelay.restart() }
  }
  Process {
    id: cataloger
    property string forTarget: ""
    stdout: StdioCollector {
      onStreamFinished: {
        if (cataloger.forTarget !== page.target) return
        var d
        try { d = JSON.parse(String(text)) } catch (e) { return }
        if (!d || !Array.isArray(d.tools)) return
        cataloger.answered = true
        page.catalogError = ""
        page.catalog = d
        page.readingDone(true)
      }
    }
    property bool answered: false
    property string err: ""
    stderr: StdioCollector { onStreamFinished: cataloger.err = String(text).trim() }
    onRunningChanged: if (!running) catalogEnd.restart()
  }
  // It ended with nothing to show: said, rather than "Reading…" for good.
  Timer {
    id: catalogEnd
    interval: 100
    onTriggered: {
      if (cataloger.running || cataloger.answered) return
      if (cataloger.forTarget !== page.target) return
      page.catalogError = cataloger.err !== "" ? cataloger.err.replace(/^agentvoice agents: /, "").split("\n").pop()
                                               : "the agentvoice command could not be run"
      page.readingDone(false)
    }
  }
  Process { id: opener }
  function openFolder(path) {
    opener.command = ["xdg-open", path]
    opener.running = true
  }
  Runner {
    id: skillsFolder
    stdout: StdioCollector {
      onStreamFinished: {
        var path = String(text).trim()
        if (path !== "") page.openFolder(path)
      }
    }
    onEnded: function(why) { if (why !== "") page.skillNote = "The folder could not be opened: " + why + "." }
  }
  // Keep a skill made or changed by hand: `agents ack`, on the stamp shown.
  property string skillNote: ""
  Runner {
    id: skillKeeper
    property string forTarget: ""
    onEnded: function(why) {
      if (skillKeeper.forTarget === page.target) page.skillNote = why === "" ? "" : "Not kept: " + why
      page.s.folders.refresh()
      page.loadCatalog()
    }
  }
  function keepSkill(source, name, stamp) {
    if (skillKeeper.running) return
    skillNote = ""
    skillKeeper.forTarget = page.target
    skillKeeper.begin(["agentvoice", "agents", "ack", source, "skills/" + name + "/SKILL.md"]
                      .concat(stamp ? ["--base", stamp] : []))
  }
  function openSkills() {
    skillsFolder.begin(["agentvoice", "agents", "skills-folder", page.target])
  }

  // Phase M11: a skill's switch for this agent, through the one overlay
  // function that writes skillsOff (FIELD_HOMES). Read again once saved.
  function switchSkill(name, on) {
    skillNote = ""
    if (!page.s.setAgentSkill(page.target, name, on, page.a.index))
      skillNote = "Not changed: " + page.name + "'s skill switches cannot be read or written."
  }
  // One line under a card: why it is not given, or nothing.
  function skillStatus(x) {
    if (x.problem !== "") return "Not given to any agent: " + x.problem
    if (x.delivered) return ""
    return "Not given: " + (x.why || "not given to " + page.name)
  }
  function sizeText(x) {
    if (!x.size) return x.files ? x.files + " files" : "unknown"
    var kb = Math.max(1, Math.round(x.size / 1024))
    return kb + " KB in " + x.files + (x.files === 1 ? " file" : " files")
  }
  // The details drop-down: description, where it is, size, problems, and
  // the other copies of that name it has, with why each is not the one
  // given (M31: one card per name).
  function skillDetails(x) {
    var out = []
    if (x.description) out.push({ label: "What it is for", value: x.description })
    out.push({ label: "Source", value: (x.native === true || x.source_label ? x.source_label + " · " : "") + x.path })
    if (x.linked === true) out.push({ label: "Note", value: "its folder is a link, which the CLI follows" })
    if (x.size || x.files) out.push({ label: "Size", value: page.sizeText(x) })
    if (x.problem) out.push({ label: "Problem", value: x.problem, urgent: true })
    var also = x.also || []
    for (var i = 0; i < also.length; i++)
      out.push({ label: "Also in", value: also[i].where + (also[i].why ? ": " + also[i].why : "") })
    return out
  }
  // Where a skill comes from, as a card's badge.
  function skillWhere(x) {
    if (x.native === true) return x.source_label || ""
    return x.source === "communal" ? "communal folder" : page.name + "'s folder"
  }
  // One line under a communal card: excluded, not given and why, or nothing.
  function communalStatus(x) {
    if (x.problem !== "") return "Not given to any agent: " + x.problem
    if (x.on !== true) return "Excluded for " + page.name + ". The other agents that have it keep it."
    if (!x.delivered) return "Not given: " + (x.why || "not given to " + page.name)
    return ""
  }
  // "How to write a skill", folded until asked for.
  property bool howOpen: false

  // SettingRow moves a control under its label when the row is narrow and
  // leaves it the row's width when it moves back beside the label (as it
  // does on the first layout, and when the window grows). Its own width again.
  function refit(row, control) {
    Qt.callLater(function() {
      control.width = Qt.binding(function() { return row.stacked ? row.width : control.implicitWidth })
    })
  }

  Column {
    objectName: "toolsTab"
    // What is read here is the entry in use, so nothing is written for one
    // that is not; the page says why above the tabs.
    enabled: !page.a.shadowed
    opacity: enabled ? 1 : 0.5
    id: toolsTab
    width: parent.width
    spacing: Style.space(10)

    readonly property var c: page.catalog && page.catalog.agent === page.target ? page.catalog : null
    // Phase M31: one card per skill name, in two sections: the communal
    // ones it has (each with an Exclude, its skillsOff) and its own (each
    // with a switch). No other agent's skills, and no Unused: those are on
    // Communal → Skills.
    readonly property var cards: c && Array.isArray(c.skill_cards) ? c.skill_cards : []
    readonly property var builtinSkills: c && Array.isArray(c.builtin_skills) ? c.builtin_skills : []
    readonly property var fromCommunal: cards.filter(function(x) { return x.section === "communal" })
    readonly property var ownCards: cards.filter(function(x) { return x.section !== "communal" })
    readonly property int nativeCount: cards.filter(function(x) { return x.native === true }).length
    // A switch where it would change something: a skill its program can be
    // given (an endpoint takes none), and a list that can be read.
    function canSwitch(x) {
      if (!c || c.skills_readable === false) return false
      return x.native === true || c.delivery !== "none"
    }

    HeldLine {
      id: waiting
      s: page.s
      who: page.target
      kinds: ["tool", "skill"]
    }
    // One it follows from every agent's switches waits with those.
    function toolIds(key, choice) { return ["tool:" + page.target + ":" + key].concat(choice === "inherit" ? ["tool:*:" + key] : []) }

    Text {
      width: parent.width
      visible: toolsTab.c === null || page.catalogError !== ""
      wrapMode: Text.WordWrap
      textFormat: Text.PlainText
      // Shown over an older reading too, which then may be out of date.
      text: page.catalogError !== "" ? "Could not read what it is given" +
                                       (toolsTab.c !== null ? " now; this may be out of date" : "") +
                                       ": " + page.catalogError : "Reading…"
      color: page.catalogError !== "" ? page.s.urgent : page.s.dim
      font.family: page.s.fontFamily
      font.pixelSize: Style.font.caption
    }

    // --- off since this version (M10) ---------------------------------------------
    // Before M10 Claude Code also loaded every MCP server in the person's own
    // settings, Codex every server in its config.toml, and a shell could run
    // any CLI unasked. Now an agent starts with only what is switched on for
    // it. Listed once, each with Turn on; Dismiss hides the list (a state
    // file, never shell.json).
    Rectangle {
      width: parent.width
      visible: toolsTab.c !== null && (toolsTab.c.notice || []).length > 0
      implicitHeight: noticeBody.implicitHeight + Style.space(16)
      height: visible ? implicitHeight : 0
      radius: Style.cornerRadius
      color: Qt.rgba(page.s.accent.r, page.s.accent.g, page.s.accent.b, 0.08)
      border.width: 1
      border.color: Qt.rgba(page.s.accent.r, page.s.accent.g, page.s.accent.b, 0.4)
      Column {
        id: noticeBody
        x: Style.space(8)
        y: Style.space(8)
        width: parent.width - Style.space(16)
        spacing: Style.space(6)
        Text {
          width: parent.width
          text: "Off since this version"
          color: page.s.foreground
          font.family: page.s.fontFamily
          font.pixelSize: Style.font.body
          font.bold: true
        }
        Text {
          width: parent.width
          wrapMode: Text.WordWrap
          textFormat: Text.PlainText
          text: page.name + " now starts with only the tools switched on for it. Before this " +
                "version " + (toolsTab.c && toolsTab.c.program === "codex"
                              ? "Codex also started every MCP server in its config.toml"
                              : "Claude Code also loaded every MCP server in your own settings") +
                ", and could run any command-line tool unasked. These are off for " + page.name +
                " until you turn them on:"
          color: page.s.dim
          font.family: page.s.fontFamily
          font.pixelSize: Style.font.caption
        }
        Repeater {
          model: toolsTab.c ? toolsTab.c.notice || [] : []
          Flow {
            required property var modelData
            width: noticeBody.width
            spacing: Style.space(8)
            Text {
              width: Math.min(implicitWidth, parent.width)
              height: Math.max(implicitHeight, turnOn.implicitHeight)
              verticalAlignment: Text.AlignVCenter
              wrapMode: Text.Wrap
              text: modelData.name + (modelData.kind === "cli" ? " (command-line tool)" : " (MCP server)")
              textFormat: Text.PlainText
              color: page.s.foreground
              font.family: page.s.fontFamily
              font.pixelSize: Style.font.caption
            }
            ActionButton {
              id: turnOn
              text: "Turn on for " + page.name
              accessibleName: "Turn " + modelData.name + " on for " + page.name
              bordered: true
              focusable: true
              foreground: page.s.foreground
              fontFamily: page.s.fontFamily
              fontSize: Style.font.caption
              tooltipText: "Shows what it runs and asks first. It is listed under Found on this machine."
              onClicked: page.askTool(modelData.id, "on")
            }
          }
        }
        ActionButton {
          text: "Dismiss"
          bordered: true
          focusable: true
          enabled: !dismisser.running
          foreground: page.s.foreground
          fontFamily: page.s.fontFamily
          fontSize: Style.font.caption
          tooltipText: "Hide this list. Each tool stays off, and stays under Found on this machine."
          onClicked: dismisser.begin(["agentvoice", "tools", "dismiss", page.target])
        }
      }
    }

    // Two cards side by side where there is room, as the two skill cards
    // below; one above the other where there is not. Both grids stay when
    // nothing could be read, for the links, the folder and Rescan in them.
    CardGrid {
      width: parent.width
      wideAt: Style.space(660)

      // --- built in -------------------------------------------------------------
      Card {
        objectName: "builtIn"
        title: "Built in"
        foreground: page.s.foreground
        fontFamily: page.s.fontFamily

        Repeater {
          model: toolsTab.c ? toolsTab.c.tools : []
          // One line each (M31, the user's ask): the name, and the buttons on
          // its right, which already say what it is set to. Under it only why
          // it cannot be used; what it asks and how it is given fold behind "?".
          // Too narrow for one line, the buttons go underneath.
          SettingRow {
            id: builtRow
            required property var modelData
            width: parent.width
            stacked: width > 0 && width < Style.space(440)
            onStackedChanged: page.refit(builtRow, builtChoice)
            label: modelData.label
            hint: waiting.first(toolsTab.toolIds(modelData.key, modelData.choice), !modelData.can ? modelData.why_not : "")
            help: !modelData.can ? "" : [modelData.choice === "inherit" ? "Follows the switch for every agent (Communal → Tools)."
                                                                        : page.name + "'s own switch.",
                                         modelData.asks, modelData.how].filter(Boolean).join(" ")
            foreground: page.s.foreground
            fontFamily: page.s.fontFamily
            SegmentedChoice {
              id: builtChoice
              width: builtRow.stacked ? builtRow.width : implicitWidth
              wrap: builtRow.stacked
              enabled: modelData.can
              accessibleName: modelData.label + " for " + page.name
              options: [
                { value: "inherit", label: "As every agent (" + (modelData.global ? "on" : "off") + ")" },
                { value: "on", label: "On" },
                { value: "off", label: "Off" }
              ]
              value: modelData.choice
              foreground: page.s.foreground
              fontFamily: page.s.fontFamily
              onCommitted: function(v) { if (v !== modelData.choice) page.s.setAgentTool(page.target, modelData.key, v, page.a.index) }
            }
          }
        }
        SettingRow {
          readonly property var collab: toolsTab.c ? toolsTab.c.collab : undefined
          readonly property var notes: toolsTab.c ? toolsTab.c.notes : undefined

          width: parent.width
          visible: !!collab
          label: "Notes and other agents"
          hint: {
            if (!collab) return ""
            var levelWords = { off: "Off", ask: "Ask me first", announce: "Announce", allow: "Quietly" }
            var status = collab.can_start
                         ? page.name + " can start collaboration: " + (levelWords[collab.level] || levelWords.ask)
                         : page.name + " can be asked; " + page.name + " can't ask others."
            return [notes && notes.can ? (notes.write === "allow" ? "Notes: may write." : "Notes: read only.") : "",
                    status, collab.can_start ? collab.says : collab.why_not, collab.receives]
                   .filter(Boolean).join("\n")
          }
          foreground: page.s.foreground
          fontFamily: page.s.fontFamily
        }
        ActionButton {
          text: "Collaboration on the Crew map →"
          accessibleName: "Collaboration: " + page.name + " on the Crew map"
          focusable: true
          foreground: page.s.foreground
          fontFamily: page.s.fontFamily
          fontSize: Style.font.caption
          onClicked: page.s.goTo("crew", page.target)
        }
        // Where the switches for every agent went (bug E).
        ActionButton {
          text: "Tools for every agent: Communal → Tools ›"
          focusable: true
          foreground: page.s.foreground
          fontFamily: page.s.fontFamily
          fontSize: Style.font.caption
          onClicked: page.s.goTo("communal", "", "tools")
        }
      }

      // --- found on this machine (M10) ------------------------------------------
      Card {
        objectName: "foundTools"
        visible: toolsTab.c !== null
        title: "Found on this machine"
        foreground: page.s.foreground
        fontFamily: page.s.fontFamily

        Text {
          width: parent.width
          visible: toolsTab.c !== null
          wrapMode: Text.WordWrap
          textFormat: Text.PlainText
          text: "Each is off until you switch it on. An MCP server is enforced: Claude Code starts with " +
                "only the ones switched on, and Codex with the rest switched off. A command-line tool is " +
                "told, not enforced: " + page.name + " is told whether it may use it, but a shell can " +
                "still run anything installed." +
                (toolsTab.c && String(toolsTab.c.detected_note || "") !== "" ? " " + toolsTab.c.detected_note : "")
          color: page.s.dim
          font.family: page.s.fontFamily
          font.pixelSize: Style.font.caption
        }
        Text {
          width: parent.width
          readonly property var scan: toolsTab.c ? toolsTab.c.scan || {} : {}
          visible: toolsTab.c !== null && (String(scan.error || "") !== "" || (scan.problems || []).length > 0 ||
                                           scan.keyed === false || (toolsTab.c.detected || []).length === 0)
          wrapMode: Text.WordWrap
          textFormat: Text.PlainText
          text: String(scan.error || "") !== "" ? "Could not look: " + scan.error + ". Nothing found is on."
                : scan.keyed === false ? "The key that approvals are checked with cannot be read, so nothing found can be on."
                : (toolsTab.c && (toolsTab.c.detected || []).length === 0 ? "Nothing found: no MCP server in Claude Code's or Codex's settings, and none of the command-line tools Agent Voice looks for." : "") +
                  ((scan.problems || []).length > 0 ? " Not read: " + scan.problems.join("; ") + "." : "")
          color: String(scan.error || "") !== "" || scan.keyed === false ? page.s.urgent : page.s.dim
          font.family: page.s.fontFamily
          font.pixelSize: Style.font.caption
        }
        Repeater {
          model: toolsTab.c ? toolsTab.c.detected || [] : []
          Column {
            id: found
            required property var modelData
            width: parent.width
            spacing: Style.space(4)
            readonly property bool trusted: toolsTab.c && toolsTab.c.level === "trusted"

            // One line (M31, the user's ask): name and kind, the buttons on
            // the right. Under it only what needs reading: why it cannot be
            // used, a change since it was turned on, or a ⚠ warning. The rest
            // (what it asks, "told, not enforced", its last session) folds
            // behind "?"; where it is defined is in the confirm before it is
            // turned on, not on every row.
            SettingRow {
              id: foundRow
              width: parent.width
              stacked: width > 0 && width < Style.space(440)
              onStackedChanged: page.refit(foundRow, foundChoice)
              label: found.modelData.name + (found.modelData.kind === "cli" ? " · command-line tool" : " · MCP server")
              hint: page.asked !== null && page.asked.id === found.modelData.id ? "Looking at what every agent has…"
                    : waiting.first(toolsTab.toolIds(found.modelData.id, found.modelData.choice), page.toolAlert(found.modelData))
              help: page.toolHelp(found.modelData)
              foreground: page.s.foreground
              fontFamily: page.s.fontFamily
              SegmentedChoice {
                id: foundChoice
                accessibleName: found.modelData.name + " for " + page.name
                width: foundRow.stacked ? foundRow.width : implicitWidth
                wrap: foundRow.stacked
                holdMs: 400
                enabled: found.modelData.can || found.modelData.choice !== "inherit"
                options: [
                  { value: "inherit", label: "As every agent (" +
                      (found.modelData.shared_changed ? "off" : found.modelData.shared) + ")" },
                  { value: "on", label: "On" },
                  { value: "off", label: "Off" }
                ]
                value: found.modelData.changed ? "" : found.modelData.choice
                foreground: page.s.foreground
                fontFamily: page.s.fontFamily
                onCommitted: function(v) { page.askTool(found.modelData.id, v) }
              }
            }
            ToolConfirm {
              width: parent.width
              visible: page.confirming === found.modelData.id
              title: (page.confirmValue === "inherit" ? "Follow every agent, which turns " : "Turn ") +
                     found.modelData.name + " on for " + page.name + "?"
              lines: [
                { label: found.modelData.kind === "cli" ? "Command" : "Runs",
                  value: found.modelData.defs.map(function(d) { return d.command }).join("\n") },
                { label: "Defined in", value: found.modelData.defs.map(function(d) {
                    return d.source !== "" ? d.source + " (" + d.where + ")" : d.where }).join("\n") },
                { label: "Who gets it",
                  value: page.confirmValue === "inherit"
                         ? page.name + ", from the switch for every agent (Communal → Tools)"
                         : page.name + " only. Other agents keep their own switches." }
              ]
              warning: (found.trusted ? page.name + " is at Trusted, so it " +
                                        (found.modelData.kind === "cli" ? "runs it" : "calls its tools") +
                                        " without asking. " : "") +
                       (found.modelData.kind === "mcp" ? "What a tool server returns is outside text: " +
                        page.name + "'s notes and answers are marked so." : "")
              confirmText: "Turn on"
              foreground: page.s.foreground
              accent: page.s.accent
              urgent: page.s.urgent
              fontFamily: page.s.fontFamily
              onConfirmed: {
                // Every agent's switch moved while this was asked: asked again.
                if (page.confirmValue === "inherit" && page.sharedNow(found.modelData.id) !== "on:" + found.modelData.fp) {
                  page.askTool(found.modelData.id, "inherit")
                  return
                }
                page.s.setAgentTool(page.target, found.modelData.id,
                                    page.confirmValue === "inherit" ? "inherit" : "on:" + found.modelData.fp, page.a.index)
                page.confirming = ""
              }
              onCancelled: page.confirming = ""
              // Turn on from the notice opens this further down: bring it up.
              onShown: Qt.callLater(function() {
                var f = page.s.pageScroll
                if (!f || !f.contentItem) return
                var y = mapToItem(f.contentItem, 0, 0).y
                if (y < f.contentY || y + height > f.contentY + f.height)
                  f.contentY = Math.max(0, Math.min(y - Style.space(80), f.contentHeight - f.height))
              })
            }
          }
        }
        Text {
          width: parent.width
          visible: page.toolNote !== ""
          wrapMode: Text.WordWrap
          textFormat: Text.PlainText
          text: page.toolNote
          color: page.s.urgent
          font.family: page.s.fontFamily
          font.pixelSize: Style.font.caption
        }
        ActionButton {
          text: rescanner.running ? "Scanning…" : "Rescan"
          accessibleName: "Rescan for tools"
          bordered: true
          focusable: true
          enabled: !rescanner.running
          foreground: page.s.foreground
          fontFamily: page.s.fontFamily
          fontSize: Style.font.caption
          tooltipText: "Read the MCP servers in Claude Code's and Codex's settings, and look for the " +
                       "command-line tools, again. Reads files only; starts nothing."
          onClicked: rescanner.begin(["agentvoice", "tools", "scan", "--rescan", "--json"])
        }
      }
    }

    Text {
      objectName: "skillsHeading"
      width: parent.width
      topPadding: Style.space(8)
      text: "Skills"
      color: page.s.foreground
      font.family: page.s.fontFamily
      font.pixelSize: Style.font.body
      font.bold: true
    }
    Text {
      width: parent.width
      visible: toolsTab.c !== null
      wrapMode: Text.WordWrap
      textFormat: Text.PlainText
      text: toolsTab.c ? toolsTab.c.delivery_how +
                         (toolsTab.c.skills_asks !== "" ? " A skill's scripts, at its level: " +
                          toolsTab.c.skills_asks.charAt(0).toLowerCase() + toolsTab.c.skills_asks.slice(1) : "")
                       : ""
      color: page.s.dim
      font.family: page.s.fontFamily
      font.pixelSize: Style.font.caption
    }
    // Phase M11: what a switch does, and what Agent Voice does not switch.
    // Wrapped, not a one-line Hint: the second half is the honest part.
    Text {
      width: parent.width
      visible: toolsTab.c !== null && (toolsTab.nativeCount > 0 || toolsTab.c.skills_note !== "")
      wrapMode: Text.WordWrap
      textFormat: Text.PlainText
      text: (toolsTab.nativeCount > 0
             ? "Off takes a skill out of what " + (toolsTab.c ? toolsTab.c.program_label : "") +
               " offers " + page.name + ", wherever it comes from. The file stays where it is, " +
               "and an agent that reads files can still open it. "
             : "") + (toolsTab.c ? toolsTab.c.skills_note : "")
      color: page.s.dim
      font.family: page.s.fontFamily
      font.pixelSize: Style.font.caption
    }
    Text {
      width: parent.width
      visible: toolsTab.c !== null && toolsTab.c.skills_readable === false
      wrapMode: Text.WordWrap
      textFormat: Text.PlainText
      text: page.name + "'s skill switches cannot be read, so every communal skill and every " +
            "one its program finds by itself is off for it until they are fixed (its own folder's " +
            "skills are still given). Fix or remove its skillsOff in shell.json."
      color: page.s.urgent
      font.family: page.s.fontFamily
      font.pixelSize: Style.font.caption
    }
    Text {
      width: parent.width
      visible: toolsTab.c !== null && (toolsTab.c.skills_error !== "" ||
                                       (toolsTab.c.skills_problems || []).length > 0)
      wrapMode: Text.WordWrap
      textFormat: Text.PlainText
      text: toolsTab.c ? [toolsTab.c.skills_error].concat(toolsTab.c.skills_problems || [])
                           .filter(function(x) { return x !== "" }).join(" · ") : ""
      color: page.s.urgent
      font.family: page.s.fontFamily
      font.pixelSize: Style.font.caption
    }

    // Phase M31: only this agent. First the communal skills it has, each
    // with an Exclude (its skillsOff, the same switch as below); then its
    // own, each with a switch. Communal is a grouping chosen on Communal →
    // Skills: it gives and withholds nothing by itself.
    Text {
      width: parent.width
      visible: toolsTab.c !== null && toolsTab.c.communal_readable === false
      wrapMode: Text.WordWrap
      textFormat: Text.PlainText
      text: "Which skills are communal cannot be read (communalSkills in shell.json), so only " +
            "the ones every agent has are shown as communal. Nothing is given or withheld because of it."
      color: page.s.urgent
      font.family: page.s.fontFamily
      font.pixelSize: Style.font.caption
    }
    CardGrid {
      width: parent.width
      wideAt: Style.space(660)
      Card {
        objectName: "fromCommunal"
        title: "From communal" + (toolsTab.fromCommunal.length > 0 ? " · " + toolsTab.fromCommunal.length : "")
        subtitle: toolsTab.c === null ? ""
                  : toolsTab.c.takes_communal === false
                  ? page.name + " takes nothing from Communal (Communal → Who gets it), so every skill it has is listed as its own."
                  : "Exclude takes one out for " + page.name + " alone."
        foreground: page.s.foreground
        fontFamily: page.s.fontFamily
        Text {
          width: parent.width
          visible: toolsTab.fromCommunal.length === 0 && toolsTab.c !== null && toolsTab.c.takes_communal !== false
          wrapMode: Text.WordWrap
          textFormat: Text.PlainText
          text: "None that " + page.name + " has. Communal → Skills chooses which skills are communal."
          color: page.s.dim
          font.family: page.s.fontFamily
          font.pixelSize: Style.font.caption
        }
        Repeater {
          model: toolsTab.fromCommunal
          SkillCard {
            required property var modelData
            width: parent.width
            title: modelData.name
            subtitle: modelData.description
            badge: page.skillWhere(modelData)
            status: waiting.first(["skill:" + page.target + ":" + modelData.name], page.communalStatus(modelData))
            statusUrgent: modelData.problem !== "" || waiting.waits(["skill:" + page.target + ":" + modelData.name]) !== ""
            fix: page.s.skillFix(modelData.problem)
            dimmed: !modelData.delivered
            details: page.skillDetails(modelData)
            foreground: page.s.foreground
            fontFamily: page.s.fontFamily
            ActionButton {
              visible: toolsTab.canSwitch(modelData)
              text: modelData.on === true ? "Exclude" : "Include again"
              bordered: true
              focusable: true
              foreground: page.s.foreground
              fontFamily: page.s.fontFamily
              fontSize: Style.font.caption
              tooltipText: modelData.on === true
                           ? "Stop giving it to " + page.name + ". The other agents that have it keep it."
                           : "Give it to " + page.name + " again."
              onClicked: page.switchSkill(modelData.name, modelData.on !== true)
            }
            ActionButton {
              visible: modelData.changed_outside === true
              text: "Accept file change"
              focusable: true
              enabled: !skillKeeper.running
              foreground: page.s.foreground
              fontFamily: page.s.fontFamily
              fontSize: Style.font.caption
              tooltipText: "Added or changed outside Settings. It applies already; accepting saves " +
                           "this version as the one Settings knows, so the notice goes."
              onClicked: page.keepSkill(modelData.source, modelData.name, modelData.stamp)
            }
          }
        }
        ActionButton {
          text: "Communal skills →"
          focusable: true
          foreground: page.s.foreground
          fontFamily: page.s.fontFamily
          fontSize: Style.font.caption
          onClicked: page.s.goTo("communal", "", "skills")
        }
      }
      // The ones Agent Voice writes itself (skillscan.builtin): what each is
      // and whether it has it. Their switches are the tool rows above.
      Card {
        objectName: "builtinSkills"
        visible: toolsTab.builtinSkills.length > 0
        title: "Agent Voice's own · " + toolsTab.builtinSkills.length
        subtitle: "Written by Agent Voice. Their switches are under Built in, above."
        foreground: page.s.foreground
        fontFamily: page.s.fontFamily
        Repeater {
          model: toolsTab.builtinSkills
          SkillCard {
            required property var modelData
            width: parent.width
            title: modelData.name
            subtitle: modelData.description
            badge: "Agent Voice"
            status: page.skillStatus(modelData)
            statusUrgent: modelData.problem !== ""
            dimmed: !modelData.delivered
            details: page.skillDetails(modelData)
            foreground: page.s.foreground
            fontFamily: page.s.fontFamily
          }
        }
      }
      Card {
        objectName: "ownSkills"
        title: page.name + "'s own skills" + (toolsTab.ownCards.length > 0 ? " · " + toolsTab.ownCards.length : "")
        subtitle: toolsTab.c === null ? ""
                  : toolsTab.nativeCount > 0
                  ? "In its folder, and those " + toolsTab.c.program_label + " finds by itself."
                  : "In its own skills folder."
        foreground: page.s.foreground
        fontFamily: page.s.fontFamily
        Text {
          width: parent.width
          visible: toolsTab.c !== null && toolsTab.ownCards.length === 0
          wrapMode: Text.WordWrap
          textFormat: Text.PlainText
          text: "None in " + page.name + "'s folder" +
                (toolsTab.c && toolsTab.c.skills_note !== "" && toolsTab.nativeCount === 0
                 ? ", and none found for its program." : ".")
          color: page.s.dim
          font.family: page.s.fontFamily
          font.pixelSize: Style.font.caption
        }
        // Above the list, so a new agent's empty page starts with the way to
        // fill it. A program that takes no skills says so above instead.
        SkillAdder {
          width: parent.width
          visible: toolsTab.c !== null && toolsTab.c.delivery !== "none"
          agentId: page.target
          agentName: page.name
          foreground: page.s.foreground
          urgent: page.s.urgent
          fontFamily: page.s.fontFamily
          onChanged: { page.s.folders.refresh(); page.loadCatalog() }
        }
        Repeater {
          model: toolsTab.ownCards
          SkillCard {
            required property var modelData
            width: parent.width
            title: modelData.name
            subtitle: modelData.description
            badge: page.skillWhere(modelData)
            status: waiting.first(["skill:" + page.target + ":" + modelData.name], page.skillStatus(modelData))
            statusUrgent: modelData.problem !== "" || waiting.waits(["skill:" + page.target + ":" + modelData.name]) !== ""
            fix: page.s.skillFix(modelData.problem)
            dimmed: !modelData.delivered
            details: page.skillDetails(modelData)
            switchable: toolsTab.canSwitch(modelData)
            checked: modelData.on === true
            foreground: page.s.foreground
            fontFamily: page.s.fontFamily
            onToggled: function(on) { page.switchSkill(modelData.name, on) }
            ActionButton {
              visible: modelData.changed_outside === true
              text: "Accept file change"
              focusable: true
              enabled: !skillKeeper.running
              foreground: page.s.foreground
              fontFamily: page.s.fontFamily
              fontSize: Style.font.caption
              tooltipText: "Added or changed outside Settings. It applies already; accepting saves " +
                           "this version as the one Settings knows, so the notice goes."
              onClicked: page.keepSkill(modelData.source, modelData.name, modelData.stamp)
            }
          }
        }
        Flow {
          width: parent.width
          spacing: Style.space(8)
          ActionButton {
            text: "Open its skills folder"
            accessibleName: "Open " + page.name + "'s skills folder"
            bordered: true
            focusable: true
            foreground: page.s.foreground
            fontFamily: page.s.fontFamily
            fontSize: Style.font.caption
            onClicked: page.openSkills()
          }
          ActionButton {
            text: "Rescan"
            accessibleName: "Rescan for skills"
            bordered: true
            focusable: true
            foreground: page.s.foreground
            fontFamily: page.s.fontFamily
            fontSize: Style.font.caption
            tooltipText: "Look again for skills outside Agent Voice"
            onClicked: page.loadCatalog()
          }
        }
        ActionButton {
          objectName: "howToSkill"
          text: (page.howOpen ? "▾" : "▸") + " How to write a skill"
          accessibleName: page.howOpen ? "Hide how to write a skill" : "Show how to write a skill"
          focusable: true
          foreground: page.s.foreground
          fontFamily: page.s.fontFamily
          fontSize: Style.font.caption
          onClicked: page.howOpen = !page.howOpen
        }
        Text {
          width: parent.width
          visible: page.howOpen
          wrapMode: Text.WordWrap
          text: "A skill is a folder holding SKILL.md, which starts with a line of ---, then " +
                "“name:” (the folder's name) and “description:” (one line on when to use it, at most " +
                "300 characters), then ---, then the instructions. Scripts beside it are run by the " +
                "agent, never by Agent Voice. One in " + page.name + "'s folder beats a communal one " +
                "of the same name, and an Agent Voice skill beats one its program finds by itself."
          textFormat: Text.PlainText
          color: page.s.dim
          font.family: page.s.fontFamily
          font.pixelSize: Style.font.caption
        }
      }
    }
    Text {
      width: parent.width
      visible: page.skillNote !== ""
      wrapMode: Text.WordWrap
      textFormat: Text.PlainText
      text: page.skillNote
      color: page.s.urgent
      font.family: page.s.fontFamily
      font.pixelSize: Style.font.caption
    }
  }
}
