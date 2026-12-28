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

  spacing: Style.space(slim ? 8 : 12)

  // --- full or slim -------------------------------------------------------------
  // In a short window the roster is one slim row, so that the tab has most of
  // it. "Short" is what would be left for the tab under the full cards. It is
  // worked out from the window, the width and the number of agents, never from
  // what is drawn, so the two shapes cannot chase each other; and it takes a
  // little more room to go back to full than it took to leave it, so a drag
  // held at the edge does not flicker.
  readonly property real viewHeight: s.pageScroll ? s.pageScroll.height : 0
  function fullRosterHeight(width) {
    var n = s.voiceAgents.length + 1
    var narrow = width < Style.space(500)
    var across = narrow ? width : width - Style.space(72) * 2
    var columns = Math.max(1, Math.min(n, Math.floor((across + Style.space(8)) / Style.space(narrow ? 158 : 223))))
    var rows = Math.ceil(n / columns)
    return rows * Style.space(narrow ? 40 : 104) + (rows - 1) * Style.space(8) + (narrow ? Style.space(52) : 0)
  }
  // Under the roster: the title, the tab strip and the gaps between them.
  readonly property real tabRoom: viewHeight - Style.space(120) - fullRosterHeight(width)
  // The least there would be a little narrower, here and a little wider. A
  // column more or less changes the full roster by a whole row, and leaving
  // the narrow layout makes it taller, so going back to full asks for all
  // three.
  readonly property real tabRoomAround: Math.min(tabRoom,
      viewHeight - Style.space(120) - fullRosterHeight(width - Style.space(24)),
      viewHeight - Style.space(120) - fullRosterHeight(width + Style.space(24)))
  property bool slim: false
  function reslim() {
    if (viewHeight <= 0 || width <= 0) return
    var next = slim ? tabRoomAround < Style.space(390) : tabRoom < Style.space(360)
    if (next === slim) return
    slim = next
    refocus.restart()
  }
  onTabRoomChanged: reslim()
  onTabRoomAroundChanged: reslim()
  // What was being typed in the tab moved with the roster's height: the page
  // follows it, as it does when the focus moves.
  Timer {
    id: refocus
    interval: 30
    onTriggered: if (page.s.pageScroll && page.s.pageScroll.followFocus) page.s.pageScroll.followFocus()
  }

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

  // The roster card of the agent at that place, for settings search: two can
  // have one id.
  function cardAt(at) { return cardList.itemAt(at + 1) }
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
    function onWarningChanged() { if (page.s.folders.warning !== "") page.toTop() }
  }
  // A tab left by a key, or by a button on it, keeps the keyboard on
  // whatever had it, out of sight and still working: it goes to the strip,
  // or to All.
  onTabChanged: Qt.callLater(focusSeen)
  function focusSeen() {
    var at = page.Window.activeFocusItem
    if (!at || at.visible) return
    for (var up = at; up; up = up.parent)
      if (up === page) { if (page.all) allTile.forceActiveFocus(); else tabStrip.forceActiveFocus(); return }
  }
  function toTop() {
    Qt.callLater(function() { if (page.s.pageScroll) page.s.pageScroll.contentY = 0 })
  }
  // A half-chosen endpoint is this visit's only.
  property bool built: false
  property int agentCount: 0
  Component.onCompleted: { s.mainEndpointChosen = false; openLinked(); agentCount = s.voiceAgents.length; built = true; renewSetup(); reslim() }
  onTargetChanged: if (built) renewSetup()
  // Two entries sharing an id are two agents, and Setup is built for one of
  // them: a pick, a link or a change to the list can swap which is chosen
  // with the id still the same.
  // An id of its own that only moved in the list is the same agent, and
  // what is half typed on Setup stays: its AgentContext finds it by the id.
  readonly property int chosenAt: now.index
  onChosenAtChanged: {
    if (!built || setupFor.id !== target || setupFor.at === chosenAt) return
    if (setupFor.shared || now.sharesId) renewSetup()
  }

  // --- coming and going ----------------------------------------------------------
  function addAgent() {
    if (s.voiceAgents.length >= s.maxAgents) return
    // The list is saved whole: never over one that has not been read.
    if (s.store.unread !== "") { s.folders.note = "Not added: " + s.store.unread + "."; return }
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
    making = id
    makingLimit.restart()
    s.detailsTab = "setup"
    s.focusAgent = id                   // chosen by openLinked; the tour reads it
  }
  // The new agent's folder is on its way: not yet "has no folder". Over once
  // the folder is read, the making failed, or it has taken too long.
  property string making: ""
  Timer { id: makingLimit; interval: 10000; onTriggered: page.making = "" }
  Connections {
    target: page.s.folders
    function onFoldersChanged() { if (page.s.folders.folders[page.making] !== undefined) page.making = "" }
    function onNoteChanged() { if (page.s.folders.note !== "") page.making = "" }
  }
  function setEnabled(index, value) { s.updateAgent(index, "enabled", value) }

  PageHeader {
    width: parent.width
    title: "Agents"
    subtitle: page.slim ? "" : "Who answers, what each one may do, and what it is told."
    foreground: page.s.foreground
    fontFamily: page.s.fontFamily
  }
  // For the switches on the cards; the line itself is on the tabs.
  HeldLine { id: rosterWaits; s: page.s; visible: false; height: 0 }

  // --- the roster -------------------------------------------------------------------
  // One button at each end of the roster: All, and Add an agent.
  component Tile: Rectangle {
    id: tile
    property string label: ""
    property string note: ""
    property string tip: ""
    property bool lit: false
    property bool dashed: false
    // One line, for a tile stacked on another.
    property bool small: false
    // What a screen reader calls it, where the label is a sign.
    property string spoken: ""
    property color noteColor: page.s.dim
    property color foreground: page.s.foreground
    property color accent: page.s.accent
    property string fontFamily: page.s.fontFamily
    signal clicked()

    implicitWidth: Math.max(Style.space(small ? 28 : 56), words.implicitWidth + Style.space(small ? 8 : 16))
    implicitHeight: words.implicitHeight + Style.space(small ? 2 : 10)
    radius: Style.cornerRadius
    opacity: enabled ? 1 : 0.5
    color: Qt.rgba(foreground.r, foreground.g, foreground.b, lit ? 0.08 : dashed ? 0 : 0.03)
    border.width: 1
    border.color: activeFocus ? accent : lit ? Qt.rgba(accent.r, accent.g, accent.b, 0.6)
                  : Qt.rgba(foreground.r, foreground.g, foreground.b, area.containsMouse ? 0.4 : dashed ? 0.3 : 0.16)
    activeFocusOnTab: enabled
    Accessible.role: Accessible.Button
    Accessible.name: tile.spoken !== "" ? tile.spoken : tile.label + " " + tile.note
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
        visible: !tile.small
        text: tile.note
        color: tile.noteColor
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
  // under the cards and a card keeps to its first line. Slim, it is one row
  // at any width: the cards scroll sideways between All and Add, the chosen
  // one stays in sight, and where there is no room beside it All and Add are
  // stacked.
  Item {
    id: roster
    objectName: "roster"
    width: parent.width
    readonly property bool narrow: width < Style.space(500)
    readonly property bool stacked: page.slim && width < Style.space(330)
    readonly property real gap: Style.space(page.slim ? 6 : 8)
    // Slim, the cards are as tall as the roster, so their own height is asked.
    readonly property real cardsHeight: page.slim ? cards.rowHeight(0) : cards.implicitHeight
    // The end tiles' width, and what lies between them.
    readonly property real endWidth: stacked ? Math.max(allSize.implicitWidth, addTile.implicitWidth)
                                             : Math.max(allSize.implicitWidth, addRow.implicitWidth)
    readonly property real between: width - (endWidth + gap) * (stacked ? 1 : 2)
    readonly property int count: page.s.voiceAgents.length + 1
    // Slim cards are all one width, and a whole number of them fills the
    // row, so none is cut in half.
    function across(room) {
      var n = Math.floor((room + gap) / (Style.space(128) + gap))
      return n >= 2 ? n : Math.max(1, Math.min(2, Math.floor((room + gap) / (Style.space(104) + gap))))
    }
    readonly property bool overflowing: page.slim && count > across(between)
    // Arrows where they leave room for two cards; else All says what is out of
    // sight.
    readonly property bool arrows: overflowing && between >= Style.space(330)
    readonly property real arrowWidth: Style.space(34)
    readonly property real stripRoom: Math.max(0, between - (arrows ? (arrowWidth + gap) * 2 : 0))
    readonly property int shown: Math.min(count, across(stripRoom))
    readonly property real slimCell: Math.floor((stripRoom - gap * (shown - 1)) / Math.max(1, shown))
    // With one card's room, the chosen one cannot also stay over the others.
    readonly property bool held: shown >= 2
    // An arrow that goes must not take the keyboard with it, out of sight.
    onArrowsChanged: {
      if (arrows || !(before.activeFocus || after.activeFocus)) return
      var it = cardList.itemAt(Math.max(0, strip.chosenIndex))
      if (it) it.forceActiveFocus()
    }
    height: page.slim ? (stacked ? Math.max(cardsHeight, allTile.implicitHeight + addTile.implicitHeight + Style.space(2))
                                 : Math.max(cardsHeight, allTile.implicitHeight))
            : narrow ? cardsHeight + gap + allTile.implicitHeight : Math.max(cardsHeight, allTile.implicitHeight)

    // The agents with something wrong that are out of sight on one side
    // (-1 before, 1 after): { count, wrong }.
    function hidden(side) {
      var out = { count: 0, wrong: 0 }
      if (!overflowing) return out
      var left = strip.contentX, right = left + strip.width
      // The card the chosen one lies over is out of sight too.
      var over = -1
      if (held && strip.chosenIndex >= 0) {
        var at = strip.first()
        if (strip.chosenIndex < at) over = at
        else if (strip.chosenIndex > at + shown - 1) over = at + shown - 1
      }
      var sel = strip.chosenIndex
      for (var i = 0; i < cardList.count; i++) {
        var it = cardList.itemAt(i) as AgentRosterCard
        if (!it || (held && i === sel)) continue
        var middle = it.x + it.width / 2
        var under = i === over && (over === strip.first() ? side < 0 : side > 0)
        if (!under && (side < 0 ? middle >= left : middle <= right)) continue
        out.count++
        if (it.flag !== "") out.wrong++
      }
      return out
    }
    readonly property var hiddenBefore: hidden(-1)
    readonly property var hiddenAfter: hidden(1)

    // All at its widest. What All says depends on how many cards fit, so the
    // room for the cards cannot depend on what it says.
    Tile {
      id: allSize
      visible: false
      small: roster.stacked
      label: roster.stacked ? "All +9" : "All"
      note: "⚠ 9 unseen"
    }
    Tile {
      id: allTile
      objectName: "roster-all"
      readonly property int unseen: roster.overflowing && !roster.arrows
                                    ? roster.hiddenBefore.wrong + roster.hiddenAfter.wrong : 0
      // With no arrows to say it: how many cards the strip is not showing.
      readonly property int more: roster.overflowing && !roster.arrows
                                  ? roster.hiddenBefore.count + roster.hiddenAfter.count : 0
      x: 0
      y: !page.slim && roster.narrow ? roster.cardsHeight + roster.gap : 0
      width: page.slim ? roster.endWidth : roster.narrow ? (roster.width - roster.gap) / 2 : roster.endWidth
      height: roster.stacked ? (roster.height - Style.space(2)) / 2
              : !page.slim && roster.narrow ? implicitHeight : roster.height
      small: roster.stacked
      label: !roster.stacked ? "All" : unseen > 0 ? "All ⚠" : more > 0 ? "All +" + more : "All"
      note: unseen > 0 ? "⚠ " + unseen + " unseen" : more > 0 ? more + " more" : (page.s.voiceAgents.length + 1) + " · trash"
      noteColor: unseen > 0 ? page.s.urgent : page.s.dim
      tip: "Every agent, the removed ones, and folders no agent uses"
      lit: page.all
      onClicked: page.pickTab("all")
    }

    // How many are out of sight on one side, and a way to them.
    component Arrow: Tile {
      property int side: 1
      readonly property var out: side < 0 ? roster.hiddenBefore : roster.hiddenAfter
      visible: roster.arrows
      width: roster.arrowWidth
      height: roster.height
      // Dimmed, not disabled, at an end: a disabled button would drop the
      // keyboard of whoever had just pressed it for the last time.
      opacity: out.count > 0 ? 1 : 0.5
      label: side < 0 ? "‹" : "›"
      note: out.wrong > 0 ? "⚠ " + out.wrong : out.count > 0 ? String(out.count) : " "
      noteColor: out.wrong > 0 ? page.s.urgent : page.s.dim
      spoken: (side < 0 ? "Earlier agents: " : "Later agents: ") + out.count + " out of sight" +
              (out.wrong > 0 ? ", " + out.wrong + " with a problem or warning" : "")
      tip: spoken
      onClicked: strip.page(side)
    }
    Arrow {
      id: before
      side: -1
      x: strip.x - width - roster.gap
    }
    Arrow {
      id: after
      side: 1
      x: strip.x + strip.width + roster.gap
    }

    Flickable {
      id: strip
      readonly property int chosenIndex: page.all ? -1 : now.index + 1
      x: !page.slim && roster.narrow ? 0
         : roster.endWidth + roster.gap + (roster.arrows ? roster.arrowWidth + roster.gap : 0)
      width: page.slim ? roster.stripRoom : roster.narrow ? roster.width : roster.between
      height: page.slim ? roster.height : roster.cardsHeight
      contentWidth: page.slim ? Math.max(width, cards.implicitWidth) : width
      contentHeight: height
      clip: page.slim
      interactive: page.slim && contentWidth > width + 1
      flickableDirection: Flickable.HorizontalFlick
      boundsBehavior: Flickable.StopAtBounds

      readonly property real step: roster.slimCell + roster.gap
      // Which card is at the left edge, in whole cards.
      function first() { return step > 0 ? Math.round(contentX / step) : 0 }
      function scrollTo(n) { contentX = Math.max(0, Math.min(n, roster.count - roster.shown)) * step }
      // Whether card `i` can be seen: in the row, and not under the chosen
      // one lying over an end.
      function inSight(i) {
        if (!page.slim) return true
        if (roster.held && i === chosenIndex) return true
        var at = first(), last = at + roster.shown - 1
        if (i < at || i > last) return false
        return !(roster.held && chosenIndex >= 0 &&
                 ((chosenIndex < at && i === at) || (chosenIndex > last && i === last)))
      }
      // A card scrolled away must not keep the keyboard: Space would work a
      // switch nobody can see. The chosen card takes it, or the first in the
      // row; the card itself, never its switch.
      function keepFocusSeen() {
        for (var i = 0; i < cardList.count; i++) {
          var it = cardList.itemAt(i) as AgentRosterCard
          if (!it || !it.holdsFocus) continue
          if (inSight(i)) return
          var to = chosenIndex >= 0 && inSight(chosenIndex) ? chosenIndex : first()
          while (to < roster.count - 1 && !inSight(to)) to++
          var next = cardList.itemAt(to) as AgentRosterCard
          if (next) { next.clicked = true; next.forceActiveFocus() }
          return
        }
      }
      onContentXChanged: Qt.callLater(keepFocusSeen)
      // Scrolls so card `i` is in the row and clear of the chosen one, which
      // may be lying over an end.
      function reveal(i) {
        if (!page.slim) { contentX = 0; return }
        var c = roster.held ? chosenIndex : -1
        var lead = c >= 0 && c < i ? 1 : 0
        var trail = c > i ? 1 : 0
        var at = first()
        if (i >= 0 && i - lead < at) at = i - lead
        else if (i >= 0 && i + trail > at + roster.shown - 1) at = i + trail - roster.shown + 1
        scrollTo(at)
      }
      // The card with the keyboard, else the chosen one.
      function show() {
        for (var i = 0; i < cardList.count; i++) {
          var it = cardList.itemAt(i) as AgentRosterCard
          if (it && it.holdsFocus) { reveal(i); return }
        }
        reveal(chosenIndex)
      }
      // A row along, the way the arrow points.
      function page(side) { scrollTo(first() + side * Math.max(1, roster.shown - 1)) }
      // Another agent chosen. Where it can lie over an end it is in sight
      // already, so the card with the keyboard stays; else it takes the row.
      onChosenIndexChanged: Qt.callLater(function() {
        if (roster.held) strip.show()
        else strip.reveal(strip.chosenIndex)
        strip.keepFocusSeen()
      })
      onWidthChanged: Qt.callLater(show)
      onStepChanged: Qt.callLater(show)
      onContentWidthChanged: Qt.callLater(show)
      onMovementEnded: scrollTo(first())
      WheelHandler {
        // A plain mouse wheel, only where there are no arrows to press.
        enabled: roster.overflowing && !roster.arrows
        acceptedDevices: PointerDevice.Mouse
        onWheel: function(e) {
          strip.scrollTo(strip.first() + (e.angleDelta.y < 0 ? 1 : -1))
        }
      }

      Grid {
        id: cards
        width: page.slim ? implicitWidth : strip.width
        columnSpacing: roster.gap
        rowSpacing: roster.gap
        readonly property real least: roster.narrow ? Style.space(150) : Style.space(215)
        columns: page.slim ? Math.max(1, cardList.count)
                 : Math.max(1, Math.min(cardList.count, Math.floor((strip.width + columnSpacing) / (least + columnSpacing))))
        readonly property real cell: page.slim ? 0 : (strip.width - columnSpacing * (columns - 1)) / columns
        // A row is as tall as its tallest card.
        function rowHeight(i) {
          var first = Math.floor(i / columns) * columns, h = 0
          for (var k = first; k < Math.min(first + columns, cardList.count); k++) {
            var it = cardList.itemAt(k)
            if (it) h = Math.max(h, it.implicitHeight)
          }
          return h
        }
        onPositioningComplete: if (page.slim) Qt.callLater(strip.show)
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
              held: rosterWaits
            }
            objectName: "roster-" + who.agentId
            width: page.slim ? roster.slimCell : cards.cell
            height: page.slim ? roster.height : Math.max(implicitHeight, cards.rowHeight(index))
            compact: roster.narrow
            slim: page.slim
            backing: Qt.rgba(page.s.background.r, page.s.background.g, page.s.background.b, 1)
            // The chosen card stays in sight: it lies over its neighbours at
            // whichever edge it would have left by.
            z: chosen ? 1 : 0
            transform: Translate {
              x: page.slim && roster.held && rosterCard.chosen
                 ? Math.max(strip.contentX, Math.min(rosterCard.x, strip.contentX + strip.width - rosterCard.width)) - rosterCard.x : 0
            }
            // Its switch's focus too: never a switch worked out of sight.
            onHoldsFocusChanged: if (holdsFocus) strip.reveal(index)
            main: who.isMain
            name: who.label
            wake: who.wake
            waits: rosterWaits.waits(["field:" + who.agentId + ":enabled"])
            status: waits !== "" ? "waits for you" : who.on ? who.status : roster.narrow || page.slim ? "off" : "switched off"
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
    }

    Item {
      id: addRow
      // Lit by the tour (ui/TourSteps.js).
      objectName: "addAgentRow"
      readonly property bool full: page.s.voiceAgents.length >= page.s.maxAgents
      implicitWidth: addTile.implicitWidth
      width: allTile.width
      x: roster.stacked ? 0 : roster.width - width
      y: roster.stacked ? allTile.height + Style.space(2) : allTile.y
      height: allTile.height
      Tile {
        id: addTile
        objectName: "addAgent"
        anchors.fill: parent
        small: roster.stacked
        label: addRow.full ? "Full" : roster.stacked ? "+" : "+ Add"
        spoken: (addRow.full ? "Full " : "+ Add ") + note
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
  // An agent put back that is not quite as it was, on every tab.
  KeptNotice {
    objectName: "folderWarning"
    words: page.s.folders.warning
    foreground: page.s.foreground
    tint: page.s.urgent
    fontFamily: page.s.fontFamily
    onSeen: page.s.folders.warning = ""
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
    words: page.all || !now.folderMissing || now.reserved || now.agentId === page.making ? ""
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
    // On Tools & skills itself the tab says it.
    readonly property bool skillNews: !page.all && !now.reserved && skills.length > 0 && page.tab !== "tools"
    action: skillNews ? "Open Tools & skills" : ""
    onActed: page.pickTab("tools")
    words: {
      if (page.all || now.reserved) return ""
      var out = []
      if (outside.length > skills.length) out.push("Changed outside Settings: see Personality.")
      if (skillNews)
        out.push((skills.length === 1 ? "A skill" : skills.length + " skills") +
                 " added or changed outside Settings.")
      if ((folder.problems || []).length > 0) out.push("⚠  " + folder.problems[0])
      return out.join(" ")
    }
  }

  // --- the tabs -----------------------------------------------------------------------
  TabStrip {
    id: tabStrip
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
