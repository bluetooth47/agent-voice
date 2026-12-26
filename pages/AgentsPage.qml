import QtQuick
import qs.Commons
import qs.Commons as Commons
import qs.Ui
import ".."
import "../ui"

// Every agent across the top, and the chosen one below in five tabs
// (agents page merge, 2026-12-26). Agents and Agent details were two pages
// with a card per agent on one and a tab per agent on the other, and every
// question began with which of the two held the answer.
//
// This file holds the roster, the notices about the chosen agent, the tab
// strip and what comes and goes: adding an agent, its On switch, and the
// Undo for a removal or a reset. Each tab is a file of its own, handed the
// overlay (`s`), the chosen agent (`a`, an AgentContext) and whether it is
// on screen (`active`):
//
//   AgentSetupTab        who it is, what it runs on, what it may do, its voice
//   AgentPersonalityTab  role, personality, instructions, what it is told
//   AgentToolsTab        its tools and skills
//   AgentNotesTab        its notes, and whether it may write them
//   AgentAdvancedTab     how it is launched, its log, its folder
//   AgentsAllView        every agent, the trash, folders no agent uses
//
// All five stay built and are shown with `visible`, so text half typed
// survives a tab change. The agent under them changes without a rebuild,
// except Setup's (setupLoader says why).
Column {
  id: page

  required property var s

  spacing: Style.space(12)

  // --- which agent ------------------------------------------------------------
  // Remembered on the overlay (s.detailsAgent, s.detailsTab), so leaving the
  // page and coming back finds the same place. Bound, never assigned: an
  // agent removed, or an id nobody has, falls back to the main one.
  readonly property string target: {
    var at = s.detailsAt
    if (at >= 0 && at < s.voiceAgents.length && s.agentId(s.voiceAgents[at] || {}) === s.detailsAgent)
      return s.detailsAgent
    if (s.detailsAgent !== "")
      for (var i = 0; i < s.voiceAgents.length; i++)
        if (s.agentId(s.voiceAgents[i] || {}) === s.detailsAgent) return s.detailsAgent
    return "main"
  }
  readonly property bool all: s.detailsTab === "all"
  readonly property string tab: s.detailsTab
  // On screen: a tab's reads and timers wait for it.
  readonly property bool onScreen: visible && s.opened === true && s.mode === "settings"
  readonly property var tabs: [
    { id: "setup", label: "Setup" },
    { id: "personality", label: "Personality" },
    { id: "tools", label: "Tools & skills" },
    { id: "notes", label: "Notes" },
    { id: "advanced", label: "Advanced" }
  ]
  function pickTab(id) { s.detailsTab = id }

  AgentContext {
    id: now
    s: page.s
    agentId: page.target
    at: page.s.detailsAt
  }

  // `index` is where it is in voiceAgents, -1 for the main agent.
  function pick(index) {
    var id = index < 0 ? "main" : s.agentId(s.voiceAgents[index] || {})
    // Cleared, so putting this very agent back from the trash later is a
    // change and opens it (onFocusAgentChanged).
    s.focusAgent = ""
    // The id first: the place alone would be read against the old id.
    s.detailsAgent = id
    s.detailsAt = index
    if (all) s.detailsTab = s.detailsLastTab
  }
  // The page's keys, from the overlay's own handler (Settings.pageKey):
  // 1-5 for the tabs, [ and ] for the agent before and after.
  function key(k) {
    if (k >= Qt.Key_1 && k <= Qt.Key_5) {
      if (all) return false
      pickTab(tabs[k - Qt.Key_1].id)
      return true
    }
    if (k !== Qt.Key_BracketLeft && k !== Qt.Key_BracketRight) return false
    var n = s.voiceAgents.length + 1
    var here = all ? (k === Qt.Key_BracketRight ? -1 : 0) : now.index + 1
    pick((here + (k === Qt.Key_BracketRight ? 1 : -1) + n) % n - 1)
    return true
  }

  Connections {
    target: page.s
    // One just added, or put back by an Undo or a Restore. From the All
    // view it is chosen and the view stays, with its trash and its Undo.
    function onFocusAgentChanged() { page.openLinked() }
    // The tour's Add one now (walkthrough plan, stop 11): this page's own
    // button, pressed for the person, who then names the agent.
    function onTourAddAgent() { page.addAgent() }
    // An entry with no wake phrase and no id gets an id with its first
    // phrase: the same agent, still chosen.
    function onVoiceAgentsChanged() {
      // One gone from the list, and another of the same id may stand in its
      // place: Setup was built for the one that went.
      var n = page.s.voiceAgents.length
      if (page.built && n < page.agentCount && page.setupFor.shared) Qt.callLater(page.renewSetup)
      page.agentCount = n
      var at = page.s.detailsAt
      if (page.s.detailsAgent === "" && at >= 0 && at < page.s.voiceAgents.length)
        page.s.detailsAgent = page.s.agentId(page.s.voiceAgents[at] || {})
    }
  }
  function openLinked() {
    if (s.focusAgent === "") return
    s.detailsAt = -1
    s.detailsAgent = s.focusAgent
  }
  // Removing or resetting is pressed far down Advanced, and the way back is
  // up here.
  Connections {
    target: page.s.folders
    function onTrashedChanged() { if (page.s.folders.trashed !== null) page.toTop() }
    function onResetDoneChanged() { if (page.s.folders.resetDone !== null) page.toTop() }
  }
  function toTop() {
    Qt.callLater(function() { if (page.s.pageScroll) page.s.pageScroll.contentY = 0 })
  }
  // A half-chosen endpoint is this visit's only.
  property bool built: false
  property int agentCount: 0
  Component.onCompleted: { s.mainEndpointChosen = false; openLinked(); agentCount = s.voiceAgents.length; built = true; renewSetup() }
  onTargetChanged: if (built) renewSetup()
  // Two entries sharing an id are two agents, and Setup is built for one of
  // them: a pick, a link or a change to the list can swap which is chosen
  // with the id still the same.
  readonly property int chosenAt: now.index
  onChosenAtChanged: if (built && setupFor.id === target && setupFor.at !== chosenAt) renewSetup()

  // --- coming and going ----------------------------------------------------------
  function addAgent() {
    if (s.voiceAgents.length >= s.maxAgents) return
    var taken = {}
    var mine = s.activePhrase.split(" ")
    for (var m = 0; m < mine.length; m++) taken[mine[m]] = true
    for (var i = 0; i < s.voiceAgents.length; i++)
      taken[String((s.voiceAgents[i] || {}).name || "")] = true
    var name = ""
    for (var j = 0; j < s.nameSuggestions.length && name === ""; j++)
      if (!taken[s.nameSuggestions[j]]) name = s.nameSuggestions[j]
    var list = []
    for (var n = 0; n < s.voiceAgents.length; n++) {
      var a = s.voiceAgents[n] || {}
      var copy = s.copyEntry(a)
      copy.id = s.agentId(a)
      list.push(copy)
    }
    var id = s.newAgentId(name)
    // No `instructions`: they live in its folder now (merged plan, Phase 10).
    list.push({ id: id, name: name, label: "", agent: "claude", model: "", effort: "", voice: "",
                speed: 0, narration: "", level: "ask", projectDir: "" })
    s.put("voiceAgents", list)
    s.folders.create(id)
    s.detailsTab = "setup"
    s.focusAgent = id                   // chosen by openLinked; the tour reads it
  }
  function setEnabled(index, value) { s.updateAgent(index, "enabled", value) }

  PageHeader {
    width: parent.width
    title: "Agents"
    subtitle: "Who answers, what each one may do, and what it is told."
    foreground: page.s.foreground
    fontFamily: page.s.fontFamily
  }

  // --- the roster -------------------------------------------------------------------
  // One button at each end of the roster: All, and Add an agent.
  component Tile: Rectangle {
    id: tile
    property string label: ""
    property string note: ""
    property string tip: ""
    property bool lit: false
    property bool dashed: false
    property color foreground: page.s.foreground
    property color accent: page.s.accent
    property string fontFamily: page.s.fontFamily
    signal clicked()

    implicitWidth: Math.max(Style.space(64), words.implicitWidth + Style.space(16))
    implicitHeight: words.implicitHeight + Style.space(10)
    radius: Style.cornerRadius
    opacity: enabled ? 1 : 0.5
    color: Qt.rgba(foreground.r, foreground.g, foreground.b, lit ? 0.08 : dashed ? 0 : 0.03)
    border.width: 1
    border.color: activeFocus ? accent : lit ? Qt.rgba(accent.r, accent.g, accent.b, 0.6)
                  : Qt.rgba(foreground.r, foreground.g, foreground.b, area.containsMouse ? 0.4 : dashed ? 0.3 : 0.16)
    activeFocusOnTab: enabled
    Accessible.role: Accessible.Button
    Accessible.name: tile.label + " " + tile.note
    Accessible.description: tile.tip
    Accessible.focusable: true
    Accessible.onPressAction: tile.clicked()
    Keys.onReturnPressed: tile.clicked()
    Keys.onEnterPressed: tile.clicked()
    Keys.onSpacePressed: tile.clicked()
    Rectangle {
      visible: tile.lit
      width: parent.width
      height: Math.max(2, Style.space(2))
      color: tile.accent
    }
    Column {
      id: words
      anchors.centerIn: parent
      Text {
        anchors.horizontalCenter: parent.horizontalCenter
        text: tile.label
        color: tile.foreground
        font.family: tile.fontFamily
        font.pixelSize: Style.font.body
        font.bold: true
      }
      Text {
        anchors.horizontalCenter: parent.horizontalCenter
        text: tile.note
        color: page.s.dim
        font.family: tile.fontFamily
        font.pixelSize: Style.font.caption
      }
    }
    MouseArea {
      id: area
      anchors.fill: parent
      hoverEnabled: true
      cursorShape: Qt.PointingHandCursor
      onClicked: { tile.forceActiveFocus(); tile.clicked() }
    }
    Tip { tipText: tile.tip; shown: area.containsMouse; fontFamily: tile.fontFamily }
  }

  // All | the cards, as many across as fit | Add. Narrow, the two ends go
  // under the cards and a card keeps to its first line.
  Item {
    id: roster
    objectName: "roster"
    width: parent.width
    readonly property bool narrow: width < Style.space(500)
    readonly property real gap: Style.space(8)
    readonly property real cardsHeight: cards.implicitHeight
    height: narrow ? cardsHeight + gap + allTile.implicitHeight : Math.max(cardsHeight, allTile.implicitHeight)

    Tile {
      id: allTile
      objectName: "roster-all"
      x: 0
      y: roster.narrow ? roster.cardsHeight + roster.gap : 0
      width: roster.narrow ? (roster.width - roster.gap) / 2 : Math.max(implicitWidth, addRow.implicitWidth)
      height: roster.narrow ? implicitHeight : roster.height
      label: "All"
      note: (page.s.voiceAgents.length + 1) + " · trash"
      tip: "Every agent, the removed ones, and folders no agent uses"
      lit: page.all
      onClicked: page.pickTab("all")
    }

    Grid {
      id: cards
      x: roster.narrow ? 0 : allTile.width + roster.gap
      width: roster.narrow ? roster.width : roster.width - (allTile.width + roster.gap) * 2
      columnSpacing: roster.gap
      rowSpacing: roster.gap
      readonly property real least: roster.narrow ? Style.space(150) : Style.space(215)
      columns: Math.max(1, Math.min(cardList.count, Math.floor((width + columnSpacing) / (least + columnSpacing))))
      readonly property real cell: (width - columnSpacing * (columns - 1)) / columns
      // A row is as tall as its tallest card.
      function rowHeight(i) {
        var first = Math.floor(i / columns) * columns, h = 0
        for (var k = first; k < Math.min(first + columns, cardList.count); k++) {
          var it = cardList.itemAt(k)
          if (it) h = Math.max(h, it.implicitHeight)
        }
        return h
      }
      Repeater {
        id: cardList
        // By count, not by the list. `s.voiceAgents` is a new array after
        // every save of any setting, and a Repeater handed a new array
        // rebuilds every delegate, focus and all.
        model: page.s.voiceAgents.length + 1
        delegate: AgentRosterCard {
          id: rosterCard
          required property int index
          readonly property int at: index - 1
          AgentContext {
            id: who
            s: page.s
            agentId: rosterCard.at < 0 ? "main" : page.s.agentId(page.s.voiceAgents[rosterCard.at] || {})
            at: rosterCard.at
          }
          objectName: "roster-" + who.agentId
          width: cards.cell
          height: Math.max(implicitHeight, cards.rowHeight(index))
          compact: roster.narrow
          main: who.isMain
          name: who.label
          wake: who.wake
          status: who.on ? who.status : roster.narrow ? "off" : "switched off"
          tone: who.on ? page.s.statusTone(who.status) : "idle"
          chips: who.chips
          problem: who.problem
          warning: who.ruleOfTwo
          chosen: !page.all && page.target === who.agentId && now.index === rosterCard.at
          switchable: !who.isMain
          on: who.on
          foreground: page.s.foreground
          accent: page.s.accent
          urgent: page.s.urgent
          fontFamily: page.s.fontFamily
          onPicked: page.pick(rosterCard.at)
          onSwitched: page.setEnabled(rosterCard.at, !who.on)
        }
      }
    }

    Item {
      id: addRow
      // Lit by the tour (ui/TourSteps.js).
      objectName: "addAgentRow"
      readonly property bool full: page.s.voiceAgents.length >= page.s.maxAgents
      implicitWidth: addTile.implicitWidth
      width: allTile.width
      x: roster.width - width
      y: allTile.y
      height: allTile.height
      Tile {
        id: addTile
        objectName: "addAgent"
        anchors.fill: parent
        label: addRow.full ? "Full" : "+ Add"
        note: addRow.full ? page.s.maxAgents + " at most" : "agent"
        tip: "Each is woken by its own name and keeps its own conversation. They can work " +
             "at the same time; they speak one at a time, and never over you."
        dashed: true
        enabled: !addRow.full
        onClicked: page.addAgent()
      }
    }
  }

  // --- notices ----------------------------------------------------------------------
  // One bar each, only while there is something to say: `tone` "alert" for
  // what stops something, else plain news with its way back.
  component Notice: Rectangle {
    id: notice
    property string words: ""
    property string tone: ""
    property string action: ""
    property string actionIcon: ""
    property bool ready: true
    readonly property color tint: tone === "alert" ? page.s.urgent : page.s.accent
    signal acted()
    width: parent ? parent.width : 0
    visible: words !== ""
    height: visible ? line.implicitHeight + Style.space(12) : 0
    radius: Style.cornerRadius
    color: Qt.rgba(tint.r, tint.g, tint.b, 0.08)
    border.width: 1
    border.color: Qt.rgba(tint.r, tint.g, tint.b, 0.4)
    // A Flow, so a long name wraps the button under the words rather than
    // pushing it past the page's edge, where it could not be clicked.
    Flow {
      id: line
      x: Style.space(10)
      y: Style.space(6)
      width: parent.width - x * 2
      spacing: Style.space(12)
      Text {
        width: Math.min(implicitWidth, parent.width)
        height: act.visible ? Math.max(implicitHeight, act.height) : implicitHeight
        verticalAlignment: Text.AlignVCenter
        wrapMode: Text.WordWrap
        textFormat: Text.PlainText
        text: notice.words
        color: notice.tone === "alert" ? page.s.urgent : page.s.foreground
        font.family: page.s.fontFamily
        font.pixelSize: Style.font.caption
      }
      ActionButton {
        id: act
        visible: notice.action !== ""
        text: notice.action
        iconText: notice.actionIcon
        bordered: true
        enabled: notice.ready
        foreground: page.s.foreground
        fontFamily: page.s.fontFamily
        onClicked: notice.acted()
      }
    }
  }

  // A removed agent, with the way back (Phase 10). Stays until the next
  // removal or an undo: the trash keeps it either way (`agentvoice agents
  // trash-list`).
  Notice {
    objectName: "undoRemove"
    words: page.s.folders.trashed ? "Moved " + page.s.folders.trashed.label + " to the trash, with its folder and settings." : ""
    action: "Undo"
    actionIcon: "\u{f054c}"
    ready: !page.s.folders.busy
    onActed: page.s.folders.undo()
  }
  // Phase M17: a reset, with the way back.
  Notice {
    objectName: "undoReset"
    words: page.s.folders.resetDone ? "Reset " + page.s.folders.resetDone.label +
                                      " to its defaults; the old folder and settings are in the trash." : ""
    action: "Undo"
    actionIcon: "\u{f054c}"
    ready: !page.s.folders.busy
    onActed: page.s.folders.undoReset()
  }
  // Why the last folder operation failed. Advanced and All say it beside
  // the button that was pressed.
  Notice {
    objectName: "folderNote"
    words: page.tab === "advanced" || page.all ? "" : page.s.folders.note
    tone: "alert"
  }
  Notice {
    words: page.s.usingOww && page.s.voiceAgents.length > 0
           ? "⚠  openWakeWord hears only its own phrase, so the other agents " +
             "cannot be woken. Switch the wake engine to Vosk on the Listening page." : ""
    tone: "alert"
  }

  // --- about the chosen agent ---
  Notice {
    words: page.all ? ""
           : !now.on ? "Switched off: saying “" + now.wake + "” does not wake it. " +
                          "Everything here is kept for when it is switched on."
           : now.problem !== "" ? "⚠  " + now.problem : ""
    tone: "alert"
  }
  Notice {
    words: page.all || now.ruleOfTwo === "" ? "" : "⚠  " + now.ruleOfTwo
  }
  Notice {
    words: page.all || !now.reserved ? ""
           : now.agentId === "" ? "This agent has no wake phrase and no id yet, so it has no folder of its own. " +
                                     "Give it a wake phrase on Setup."
           : "This agent's id is “communal”, which is the shared folder's name, so it has no folder " +
             "of its own and nothing in it can be edited. Give it another id in shell.json."
    tone: "alert"
  }
  // An agent with no folder: its files cannot be saved until it has one.
  // The daemon makes any missing folder when it starts, too.
  Notice {
    objectName: "noFolder"
    words: page.all || !now.folderMissing || now.reserved ? ""
           : now.label + " has no folder yet, so its role, notes and skills have nowhere to live."
    tone: "alert"
    action: "Make its folder"
    ready: !page.s.folders.busy
    onActed: page.s.folders.create(now.agentId)
  }
  Notice {
    words: page.all || !now.sharesId ? ""
           : now.shadowed ? "This entry is not used: an agent above it has the id " + now.agentId + " already, and the " +
                            "folder is that one's. Remove this entry, or give it another id in shell.json."
           : "A second entry has the id " + now.agentId + ", and only this one is used. Remove the other."
    tone: "alert"
  }
  // What an endpoint is sent. Setup says it beside the address.
  Notice {
    words: page.all || page.tab === "setup" || now.program !== "endpoint" || now.endpointHost === "" ? ""
           : "Runs on an endpoint: everything under “What " + now.label + " is told” on Personality is sent to " +
             now.endpointHost + " with each request, the other agents' names and roles included."
  }
  // Which tab has what somebody changed by hand; each file and skill says it
  // again there, with the way to keep it.
  Notice {
    readonly property var folder: (page.s.serviceActive ? page.s.vAgentFiles[now.agentId] : undefined) || now.folder || {}
    readonly property var outside: folder.changed_outside || []
    readonly property var skills: outside.filter(function(n) { return n.indexOf("skills/") === 0 })
    words: {
      if (page.all || now.reserved) return ""
      var out = []
      if (outside.length > skills.length) out.push("Changed outside Settings: see Personality.")
      if (skills.length > 0)
        out.push((skills.length === 1 ? "A skill" : skills.length + " skills") +
                 " added or changed outside Settings: see Tools & skills.")
      if ((folder.problems || []).length > 0) out.push("⚠  " + folder.problems[0])
      return out.join(" ")
    }
  }

  // --- the tabs -----------------------------------------------------------------------
  TabStrip {
    // Lit by the tour (ui/TourSteps.js).
    objectName: "detailsTabs"
    width: parent.width
    visible: !page.all
    lined: true
    numbered: true
    accessibleName: now.label + "'s settings"
    options: page.tabs
    current: page.tab
    foreground: page.s.foreground
    accent: page.s.accent
    fontFamily: page.s.fontFamily
    onPicked: function(id) { page.pickTab(id) }
  }

  // Which agent Setup is built for: a plain object, so nothing bound to it
  // follows a change. renewSetup() fills it and builds the tab again.
  readonly property var setupFor: ({ id: "main", at: -1, shared: false })
  function renewSetup() {
    setupLoader.active = false
    setupFor.id = page.target
    setupFor.at = now.index
    setupFor.shared = now.sharesId
    setupLoader.active = true
  }

  Item {
    // Settings search and the tour find a control inside the chosen agent
    // by this name first, then by the control's own ("agent-model").
    objectName: "agent-" + page.target
    width: parent.width
    visible: !page.all
    height: visible ? tabColumn.implicitHeight : 0

    Column {
      id: tabColumn
      width: parent.width

      // Built again for each agent, and with an AgentContext of its own that
      // never moves to another: a name half typed when the agent changes is
      // saved by the box losing the focus, and must land on the agent it was
      // typed for.
      Loader {
        id: setupLoader
        width: parent.width
        active: false
        visible: page.tab === "setup"
        sourceComponent: AgentSetupTab {
          s: page.s
          a: own
          active: page.onScreen && page.tab === "setup"
          AgentContext {
            id: own
            s: page.s
            agentId: page.setupFor.id
            at: page.setupFor.at
          }
        }
      }
      AgentPersonalityTab {
        s: page.s
        a: now
        visible: page.tab === "personality"
        active: page.onScreen && page.tab === "personality"
      }
      AgentToolsTab {
        s: page.s
        a: now
        visible: page.tab === "tools"
        active: page.onScreen && page.tab === "tools"
      }
      AgentNotesTab {
        s: page.s
        a: now
        visible: page.tab === "notes"
        active: page.onScreen && page.tab === "notes"
      }
      AgentAdvancedTab {
        s: page.s
        a: now
        visible: page.tab === "advanced"
        active: page.onScreen && page.tab === "advanced"
      }
    }
  }

  AgentsAllView {
    s: page.s
    visible: page.all
    active: page.onScreen && page.all
    onOpened: function(index) { page.pick(index) }
  }
}
