import QtQuick
import QtQuick.Controls as QQC
import Quickshell
import Quickshell.Wayland
import qs.Commons
// Namespaced as well: on Qt 6.12 a bare `Color` resolves to QtQuick's own
// value-type helper, not to the theme, and every colour read through it was
// undefined. Omarchy's own QML writes Commons.Color for the same reason.
import qs.Commons as Commons
import qs.Ui
import "ui"

// What it is doing, while it is doing it, without taking the keyboard.
//
// The obvious implementation was to call open() on the widget's own panel when
// the wake word fires. That panel is a KeyboardPanel, and its onOpenChanged
// sets focusPrimed = false and primes WlrKeyboardFocus.Exclusive -- so it takes
// keyboard focus on every open, and the flag cannot be pre-set because opening
// clears it. A reply plus its follow-up window is roughly 25 seconds of
// somebody's typing going to a status readout, which is the opposite of what a
// hands-free interface is for.
//
// So this is a layer-shell surface with keyboardFocus None and the exclusion
// zone ignored, the same shape Omarchy's own notifications use. It can never
// steal focus and never moves anything else on screen.
//
// Two sizes (phase M3, hudSize). Locked, the default: one width and one
// height whatever it shows -- a header and two fixed lines, the agent's last
// answer and what is being said now (ui/ReadoutLines), long text showing its
// newest words -- so nothing on it appears, disappears or moves from one turn
// to the next. Dynamic, the earlier behaviour: it sizes itself to what it is
// showing. That was a fixed 280 wide with the transcript cut at three lines
// and the answer at six, so anything worth reading was an ellipsis --
// reported from use as "if a response or prompt is too long the popup is too
// small" -- and it widens to fit, up to a share of the screen; grows taller,
// up to most of it; and past that it scrolls, following the answer down as
// it is spoken unless you have scrolled back to reread.
//
// Stacked cards (multi-agent M2, hudLayout "cards", the default with more
// than one agent). The daemon publishes a card per agent that has a reason
// to be on screen (`cards`) and who the next words go to (`floor`); this
// draws them as a column of ui/HudCard, in the order they arrived: a new
// card joins the bottom, none ever moves, and when one goes the rest close
// up (D2). The rows live in a ListModel keyed by agent id and are updated in
// place, so a write several times a second neither rebuilds a delegate nor
// flickers. A card that left the list lingers with its own exchange for
// hudLingerMs (hover holds it) and fades; its marks go at once, with the
// payload that dropped them (finding 3). Above the cards, while open mic is
// on, one row says who has the floor. One window, the gaps between its
// cards click-through by the window's mask -- proved under a nested
// compositor before this was built, see the M2 report -- so the column
// never eats a click meant for what is underneath.
PanelWindow {
  id: hud

  // Live state, passed in rather than re-read: the widget already watches the
  // state file, and two watchers on one file would disagree during a write.
  property string vState: "off"
  property string stateLabel: ""
  property string icon: ""
  property string transcript: ""
  property string reply: ""
  // Which agent this is, when there is more than one: the name that wakes
  // it. Empty with a single agent, which then reads exactly as it did.
  property string who: ""
  // Collaboration between agents (Phase 15), one line: "Theo → Sora:
  // passing", "Sora (for Theo): working", "Sora finished". Empty otherwise.
  property string collab: ""
  property color accent: Commons.Color.foreground
  // phase M3. The agent's previous answer, drawn while this turn has none of
  // its own yet; "" when hudKeepReply is off or there is none to keep.
  property string keptReply: ""
  // Locked (one size, two fixed lines) or dynamic (sized to fit).
  property bool locked: true
  // "top" or "bottom": the edge of the screen it sits at, on the right.
  property string position: "top"
  // 0.85, 1 or 1.25: small, medium (the bar's own size) or large.
  property real textScale: 1.0
  // The payload is Other settings' preview (readout.py). Its end closes
  // the readout at once: the linger is for reading a real answer.
  property bool preview: false
  property bool wasPreview: false
  // A real turn taking over mid-preview lingers as a turn does. The widget
  // sets `preview` after the state, so at the end of a preview `busy` has
  // already gone false and this does not fire while busy.
  onPreviewChanged: if (busy) wasPreview = preview
  readonly property real bodySize: Math.round(Style.font.body * textScale)
  readonly property real captionSize: Math.round(Style.font.caption * textScale)
  // The header names the state and, with several agents, whose turn it is;
  // in locked mode it carries the collaboration line too, so that line does
  // not come and go as a row of its own.
  readonly property string headerText: (who !== "" ? who + " · " + stateLabel : stateLabel)
                                       + (locked && collab !== "" ? " · " + collab : "")

  // --- the cards (multi-agent M2) -------------------------------------------
  // The state file's `cards` and `floor`, as the widget parsed them: [] and
  // {} when absent, and both cleared by the widget on a lock.
  property var cards: []
  property var floor: ({})
  // hudLayout: "cards" (default) or "single". Anything else reads as cards.
  property string layout: "cards"
  // Agents beyond the main one. With none, the one readout is drawn as
  // before: one agent is one card, and that card is the readout -- until a
  // second card arrives with no crew entry of its own (the Guide, id
  // "guide", is never in `crew`), and then the column, for as long as two
  // rows are there, a lingering one included.
  property int crewCount: 0
  // The daemon publishes `cards` at all. One that does not (a build from
  // before the cards) gets the one readout rather than an empty column.
  property bool cardsPublished: false
  readonly property bool stacked: layout !== "single" && cardsPublished
                                  && (crewCount > 0 || cardModel.count > 1)
  // The one readout stands in when the cards have nothing to draw but the
  // readout is asked for anyway: the tour holding it up, or the preview.
  readonly property bool showSingle: !stacked || ((tour !== "" || preview) && cardModel.count === 0)
  // The floor row: drawn from `floor` alone, while open mic is on.
  readonly property bool floorOpen: !!floor && floor.open === true && String(floor.label || "") !== ""
  readonly property string floorLine: {
    if (!floorOpen) return ""
    var w = String(floor.window || "")
    var word = w === "open" ? "Listening" : w === "capture" ? "Hearing"
             : w === "talk" ? "Push to talk" : w === "followup" ? "Follow-up"
             : "Paused while busy"
    return word + " · " + String(floor.label) + " has the floor"
  }
  readonly property bool stackActive: enabled && vState !== "locked" && (cardModel.count > 0 || floorOpen)
  onStackActiveChanged: if (stackActive && !showSingle) claim()
  // Which card answers to the tour's names and carries Stop: the floor's,
  // else the only one, else the first busy one, else the first. An id, set
  // in syncCards(); never anything a card says.
  property string designatedId: ""
  // Cards folded into the "+N more" row, oldest idle first. Ids only.
  property var foldedIds: []
  // What the folded cards ask of the person, in fixed words (refold()).
  property string foldedAsk: ""

  ListModel { id: cardModel }

  function rowOf(id) {
    for (var i = 0; i < cardModel.count; i++)
      if (cardModel.get(i).cardId === id) return i
    return -1
  }

  // Every payload, in place. New ids are appended; a row is never moved. A
  // row whose card left the list keeps only its own exchange, to linger:
  // its marks, its outline and its state go now, and a row with no words of
  // its own goes with them. `cut` (multi-agent M6: that exchange was talked
  // over, shown and not said) is part of the exchange, so it stays and
  // fades with the reply.
  function syncCards() {
    if (hud.vState === "locked" || !hud.enabled) { hud.dropAll(); return }
    var list = Array.isArray(hud.cards) ? hud.cards : []
    var seen = ({})
    for (var i = 0; i < list.length; i++) {
      var c = list[i]
      if (!c || typeof c !== "object") continue
      var id = String(c.id || "")
      if (!/^[a-z0-9][a-z0-9-]{0,47}$/.test(id) || seen[id] === true) continue
      seen[id] = true
      var row = {
        cardId: id,
        label: String(c.label || id),
        spokenName: String(c.name || ""),
        cardState: String(c.state || "idle"),
        floor: c.floor === true,
        transcript: String(c.transcript || ""),
        reply: String(c.reply || ""),
        kept: String(c.kept || ""),
        forLabel: String(c["for"] || ""),
        cut: c.cut === true,
        marksJson: JSON.stringify(Array.isArray(c.marks) ? c.marks : []),
        leaving: false
      }
      var at = hud.rowOf(id)
      if (at < 0) {
        cardModel.append(row)
        continue
      }
      var old = cardModel.get(at)
      for (var k in row)
        if (old[k] !== row[k]) cardModel.setProperty(at, k, row[k])
    }
    for (var j = cardModel.count - 1; j >= 0; j--) {
      var r = cardModel.get(j)
      if (seen[r.cardId] === true) continue
      // The marks first, whatever else happens to the row.
      if (r.marksJson !== "[]") cardModel.setProperty(j, "marksJson", "[]")
      if (r.transcript === "" && r.reply === "" && r.kept === "") {
        cardModel.remove(j)
        continue
      }
      if (r.floor) cardModel.setProperty(j, "floor", false)
      if (r.cardState !== "idle") cardModel.setProperty(j, "cardState", "idle")
      if (!r.leaving) cardModel.setProperty(j, "leaving", true)
    }
    hud.designatedId = hud.pickDesignated()
    Qt.callLater(hud.refold)
  }
  onCardsChanged: syncCards()

  function pickDesignated() {
    var live = []
    for (var i = 0; i < cardModel.count; i++) {
      var r = cardModel.get(i)
      if (r.leaving) continue
      if (r.floor) return r.cardId
      live.push(r)
    }
    if (live.length === 0) return ""
    for (var b = 0; live.length > 1 && b < live.length; b++)
      if (live[b].cardState !== "idle") return live[b].cardId
    return live[0].cardId
  }

  // A lingering row's linger is over: it goes, unless it came back.
  function dropRow(id) {
    var at = hud.rowOf(id)
    if (at >= 0 && cardModel.get(at).leaving) cardModel.remove(at)
    hud.designatedId = hud.pickDesignated()
    Qt.callLater(hud.refold)
  }
  // A lock, or the readout switched off: every row at once, no linger.
  function dropAll() {
    cardModel.clear()
    hud.foldedIds = []
    hud.foldedAsk = ""
    hud.designatedId = ""
  }

  // Nine agents cannot be nine cards. Past maxHeight the oldest idle cards
  // (then the oldest others) fold into one "+N more" row; the floor's card,
  // an unfolded one and one under the pointer never do. A constant, not a
  // setting.
  function refold() {
    if (hud.showSingle) {
      if (hud.foldedIds.length > 0) hud.foldedIds = []
      hud.foldedAsk = ""
      return
    }
    var budget = hud.maxHeight - (floorRow.visible ? floorRow.height + stack.spacing : 0)
    var rows = []
    var total = 0
    for (var i = 0; i < stackRepeater.count; i++) {
      var it = stackRepeater.itemAt(i) as HudCard
      if (!it) continue
      total += it.implicitHeight + (rows.length > 0 ? stack.spacing : 0)
      var at = hud.rowOf(it.agentId)
      rows.push({ id: it.agentId, h: it.implicitHeight, keep: it.floor || it.expanded || it.hovered,
                  idle: it.leaving || it.cardState === "idle",
                  asks: at >= 0 && hud.asksForYou(cardModel.get(at).marksJson) !== "" })
    }
    var folded = []
    if (total > budget) {
      var more = moreRow.implicitHeight + stack.spacing
      // Oldest idle first, then the busy, and a card asking for the person
      // (an approval, a result) only when nothing else is left to fold.
      var order = rows.filter(function(r) { return r.idle && !r.keep && !r.asks })
                      .concat(rows.filter(function(r) { return !r.idle && !r.keep && !r.asks }))
                      .concat(rows.filter(function(r) { return !r.keep && r.asks }))
      for (var k = 0; k < order.length && total + more > budget; k++) {
        folded.push(order[k].id)
        total -= order[k].h + stack.spacing
      }
    }
    if (JSON.stringify(folded) !== JSON.stringify(hud.foldedIds)) hud.foldedIds = folded
    // Every refold (each payload has one), so a folded card that starts or
    // stops asking is said at once even when the folded set is the same.
    var asks = hud.foldedAsks(folded)
    if (asks !== hud.foldedAsk) hud.foldedAsk = asks
  }
  onMaxHeightChanged: Qt.callLater(hud.refold)

  // The folded cards' names, for the "+N more" row: labels a person typed.
  function foldedNames(ids) {
    var out = []
    for (var i = 0; i < ids.length; i++) {
      var at = hud.rowOf(ids[i])
      if (at >= 0) out.push(cardModel.get(at).label)
    }
    return out.join(", ")
  }
  // What a card's marks ask of the person, in fixed words, from their kinds
  // alone: "approval", "result" or "". Never a mark's text.
  function asksForYou(marksJson) {
    var kinds = []
    try { kinds = JSON.parse(marksJson).map(function(m) { return m && m.kind }) } catch (e) { return "" }
    return kinds.indexOf("approval") >= 0 ? "approval" : kinds.indexOf("result") >= 0 ? "result" : ""
  }
  // Said in the "+N more" row when a folded card asks for the person.
  function foldedAsks(ids) {
    var approval = false, result = false
    for (var i = 0; i < ids.length; i++) {
      var at = hud.rowOf(ids[i])
      var a = at >= 0 ? hud.asksForYou(cardModel.get(at).marksJson) : ""
      approval = approval || a === "approval"
      result = result || a === "result"
    }
    return approval ? "needs your approval" : result ? "result waiting" : ""
  }

  // `var`, not QtObject: the bar is reached for position and thickness, and
  // a QtObject-typed handle makes those unresolvable to qmllint -- which
  // the check script rejects, for the good reason that it cannot tell a
  // real typo from a duck-typed one.
  property var bar: null
  property string fontFamily: Style.font.family
  property int lingerMs: 2000
  property bool enabled: true

  // A click asks for the whole conversation. A signal, not a Process here:
  // the widget already owns the summon, and this surface stays a readout.
  signal openConversation()
  // Stop, beside "more": the same stopTurn() as the popup's STOP. Shown
  // while the service can be stopped (the widget's vTurnRunning, the
  // popup's own condition), so it does not come and go between turns.
  property bool stoppable: false
  signal stopTurn()

  // A card's own controls (multi-agent M5), each carrying an id and nothing
  // a card says: Stop on that agent alone, a click for that agent's chat,
  // and its approval mark for that card's request, by id. The widget owns
  // all three (Panel.qml: stopAgent, openAgentChat, reviewRequest), the
  // same functions the popup's buttons call, so a guard there covers both.
  // Nothing here answers a card.
  signal stopAgent(string agentId)
  signal openAgentChat(string agentId)
  signal reviewRequest(string cardId)
  // The card states in which there is a turn to stop: the agent is
  // thinking, on a task, speaking, or has a reply waiting to be said.
  readonly property var busyStates: ["thinking", "working", "speaking", "waiting"]
  // The state file's `talk_over` (M6): whether talking over a reply works
  // now. Absent (a daemon from before M6) is "no", so a speaking card
  // offers Stop and never suggests saying a name.
  property var talkOver: ({})
  readonly property bool talkOverAvailable: !!talkOver && talkOver.available === true

  // The tour (walkthrough plan W2): "try-it" or "readout" while one of its
  // stops is about this readout, else "". It holds the readout on screen
  // with nothing being said, and shows Stop and more for stop 7 to light.
  property string tour: ""
  // Where it is on its screen, for the tour's mark: that is drawn on a
  // surface of its own, and cannot map an item across windows.
  readonly property real screenX: screenWidth - (barSide === "right" ? barThickness + Style.space(6) : Style.space(6)) - width
  readonly property real screenY: edge === "top"
                                  ? (barSide === "top" ? barThickness + Style.space(6) : Style.space(6))
                                  : screenHeight - (barSide === "bottom" ? barThickness + Style.space(6) : Style.space(6)) - height
  // An item's rectangle on the screen, for the same reason.
  function screenRect(item) {
    if (!item || !hud.contentItem) return null
    var p = item.mapToItem(hud.contentItem, 0, 0)
    return { x: hud.screenX + p.x, y: hud.screenY + p.y, width: item.width, height: item.height }
  }
  // The tour's names: the one readout's parts, or the designated card's
  // (the floor's card, or the only card).
  // The designated card, else (every row lingering, so none is) the first
  // row still drawn: the tour's names never point at nothing while a card
  // is on screen (M2 review).
  function designatedCard() {
    var first = null
    for (var i = 0; i < stackRepeater.count; i++) {
      var it = stackRepeater.itemAt(i) as HudCard
      if (!it) continue
      if (it.designated) return it
      if (!first && it.visible) first = it
    }
    return first
  }
  function tourItem(name) {
    var c = hud.showSingle ? single : hud.designatedCard()
    if (!c) return null
    return name === "hudReadout" ? c : name === "hudStop" ? c.stopItem
           : name === "hudMore" ? c.moreItem : null
  }

  // The states that mean an exchange is under way. `followup` is included:
  // the window is still open, another sentence may follow, and closing on it
  // would flicker between turns.
  readonly property bool busy: enabled
    && (vState === "capture" || vState === "transcribing"
        || vState === "thinking" || vState === "speaking"
        || vState === "followup"
        // A pass waiting out its cancel window is worth seeing; never over
        // the lock screen.
        || (collab !== "" && vState !== "locked" && vState !== "off"))

  property bool showing: false

  // One readout on one screen. There is a bar, and so a widget and a HUD,
  // on every monitor; unpinned, all four of them opened on the focused
  // output in the same corner, one on top of the other. Unfolding one with
  // "more" left the three folded ones showing through its translucent
  // background -- reported as "opening More still shows the smaller one
  // behind it". So each HUD is pinned to its own bar's screen (`screen`, set
  // by the widget) and only the one `chooseScreen()` names is drawn: the
  // focused output, decided when a readout starts and kept until it closes,
  // the way Omarchy's notifications pick theirs. "" from it, or no chooser
  // at all, means this one: a single bar, or a preview with no bar.
  property var chooseScreen: null
  readonly property string screenName: hud.screen ? String(hud.screen.name || "") : ""
  property bool here: true
  function claim() {
    var target = typeof hud.chooseScreen === "function" ? String(hud.chooseScreen() || "") : ""
    hud.here = target === "" || target === hud.screenName
  }

  // Unfolded by the "more" in its header: the question and the answer in
  // full, wrapped, rather than the two lines of their newest words --
  // reported from use as "just the last two lines of it". Folds again when
  // the readout goes, so the next turn starts as the small corner it is.
  property alias expanded: single.expanded
  onShowingChanged: if (!showing) expanded = false

  onBusyChanged: {
    if (busy) {
      linger.stop()
      // A new readout picks its screen; one already up stays where it is.
      if (!showing) claim()
      showing = true
      wasPreview = preview
    } else if (showing && wasPreview) {
      linger.stop()
      showing = false
      wasPreview = false
    } else if (showing) {
      // Restart, not start: a rapid followup -> capture -> followup bounce
      // would otherwise leave an earlier timer to close it mid-sentence.
      linger.interval = Math.max(0, hud.lingerMs)
      linger.restart()
    }
  }

  onEnabledChanged: if (!enabled) { linger.stop(); showing = false; dropAll() } else syncCards()

  // A lock hides it at once, with no linger. This is a layer-shell surface,
  // so it draws over the lock screen: lingering would leave the last thing
  // you said and the last thing the agent answered on screen above a locked
  // machine, for up to the linger setting. Which is the one place a readout
  // of the exchange must not be. Hovering does not hold it either, and the
  // cards go with it: every row, so no card's own linger brings one back.
  onVStateChanged: if (vState === "locked") { linger.stop(); showing = false; dropAll() } else syncCards()

  Timer {
    id: linger
    repeat: false
    // Not while the pointer is on it: somebody reading a long answer should
    // not have it taken away mid-line. Leaving restarts the countdown.
    onTriggered: if (!single.hovered) hud.showing = false
  }

  // --- size ---------------------------------------------------------------

  readonly property int pad: Style.space(12)
  readonly property real screenWidth: hud.screen ? hud.screen.width : 1920
  readonly property real screenHeight: hud.screen ? hud.screen.height : 1080
  readonly property int minWidth: Style.space(280)
  // Locked: one width, from the text size, bounded like the dynamic one.
  // The cards are always this width.
  readonly property int lockedWidth: Math.round(Math.max(minWidth,
                                                         Math.min(maxWidth, Style.space(440) * textScale)))
  // A share of the screen rather than a number: wide enough that a long
  // answer reads in lines, not a column, and still a corner readout.
  readonly property int maxWidth: Math.max(minWidth,
                                           Math.min(Style.space(560), screenWidth * 0.4))
  readonly property int maxHeight: Math.max(Style.space(120),
                                            (screenHeight - barThickness) * 0.6)
  // An unfolded card's share of that, so one long answer cannot push every
  // other card off the column.
  readonly property int cardMaxHeight: Math.max(Style.space(160), maxHeight * 0.6)

  // The width each line would take unwrapped. Measured, not read from the
  // Texts' implicitWidth, because their width depends on this window's --
  // a binding loop the other way round.
  TextMetrics {
    id: heardWidth
    font.family: hud.fontFamily
    font.pixelSize: hud.bodySize
    text: hud.transcript === "" ? "" : "“" + hud.transcript + "”"
  }
  TextMetrics {
    id: replyWidth
    font.family: hud.fontFamily
    font.pixelSize: hud.bodySize
    text: hud.reply !== "" ? "→ " + hud.reply : hud.keptReply !== "" ? "→ " + hud.keptReply : ""
  }
  TextMetrics {
    id: headerWidth
    font.family: hud.fontFamily
    font.pixelSize: hud.captionSize
    text: hud.headerText
  }
  TextMetrics {
    id: iconWidth
    font.family: hud.fontFamily
    font.pixelSize: hud.bodySize
    text: hud.icon
  }
  readonly property real wanted: Math.max(heardWidth.width, replyWidth.width,
                                          iconWidth.width + Style.space(6) + headerWidth.width)
  readonly property int textWidth: locked ? lockedWidth - pad * 2
                                   : Math.round(Math.min(maxWidth - pad * 2,
                                                         Math.max(minWidth - pad * 2,
                                                                  wanted + Style.space(2))))

  visible: showSingle ? (showing && here) || tour !== "" : stackActive && here
  implicitWidth: showSingle ? textWidth + pad * 2 : lockedWidth
  // Locked: everything in the body is a fixed height, so this is a constant.
  // Unfolded, it grows up to the same bound and scrolls past it. The cards
  // fold into "+N more" before the column reaches it.
  implicitHeight: Math.min(maxHeight, showSingle ? single.implicitHeight : stack.implicitHeight)

  color: "transparent"
  exclusionMode: ExclusionMode.Ignore
  WlrLayershell.namespace: "agentvoice-hud"
  WlrLayershell.layer: WlrLayer.Overlay
  WlrLayershell.keyboardFocus: WlrKeyboardFocus.None

  // A layer-shell surface takes the pointer over its whole rectangle, so
  // the gaps between cards would eat clicks meant for the window under
  // them. The mask is the cards, the floor row and the "+N more" row and
  // nothing else; the one readout is one box and needs none.
  mask: hud.showSingle ? null : stackMask
  property list<QtObject> cardRegions: []
  Region {
    id: stackMask
    Region { item: floorRow.visible ? floorRow : null }
    Region { item: moreRow.visible ? moreRow : null }
    Region { regions: hud.cardRegions }
  }

  // At the edge hudPosition names (phase M3; it used to follow the bar),
  // on the right: below a top bar, above a bottom one, and clear of a
  // vertical one. Falls back to a plain corner offset when the bar does not
  // say where it is.
  readonly property string barSide: bar && bar.position ? bar.position : "top"
  readonly property string edge: position === "bottom" ? "bottom" : "top"
  anchors {
    top: hud.edge === "top"
    bottom: hud.edge === "bottom"
    right: true
  }
  margins {
    top: hud.barSide === "top" ? hud.barThickness + Style.space(6) : Style.space(6)
    bottom: hud.barSide === "bottom" ? hud.barThickness + Style.space(6) : Style.space(6)
    right: hud.barSide === "right" ? hud.barThickness + Style.space(6) : Style.space(6)
  }
  readonly property int barThickness: bar && bar.height > 0 ? bar.height : Style.space(10)

  // The one readout: hudLayout "single", a crew of one, or a stand-in.
  HudCard {
    id: single
    objectName: "hudReadout"
    anchors.fill: parent
    visible: hud.showSingle
    stacked: false
    icon: hud.icon
    headerText: hud.headerText
    collab: hud.collab
    accent: hud.accent
    transcript: hud.transcript
    reply: hud.reply
    keptReply: hud.keptReply
    locked: hud.locked
    maxHeight: hud.maxHeight
    fontFamily: hud.fontFamily
    bodySize: hud.bodySize
    captionSize: hud.captionSize
    pad: hud.pad
    stoppable: hud.stoppable
    tour: hud.tour
    onOpenConversation: hud.openConversation()
    onStopTurn: hud.stopTurn()
    onHoveredChanged: {
      if (hovered) linger.stop()
      else if (hud.showing && !hud.busy) {
        linger.interval = Math.max(0, hud.lingerMs)
        linger.restart()
      }
    }
  }

  // The cards.
  Column {
    id: stack
    width: parent.width
    visible: !hud.showSingle
    spacing: Style.space(8)

    // "Open mic on · Listening · Sora has the floor": who the next unnamed
    // words go to, from `floor` alone. Not a card.
    Rectangle {
      id: floorRow
      width: parent.width
      visible: hud.floorOpen
      implicitHeight: floorText.implicitHeight + hud.pad
      height: implicitHeight
      radius: Style.cornerRadius
      color: Commons.Color.tooltip.background
      border.width: 1
      border.color: Qt.rgba(Commons.Color.tooltip.text.r, Commons.Color.tooltip.text.g,
                            Commons.Color.tooltip.text.b, 0.25)
      Text {
        id: floorIcon
        anchors.left: parent.left
        anchors.leftMargin: hud.pad
        anchors.verticalCenter: parent.verticalCenter
        text: "󰍬"
        textFormat: Text.PlainText
        color: Commons.Color.tooltip.text
        font.family: hud.fontFamily
        font.pixelSize: hud.bodySize
      }
      Column {
        id: floorText
        anchors.left: floorIcon.right
        anchors.leftMargin: Style.space(10)
        anchors.right: parent.right
        anchors.rightMargin: hud.pad
        anchors.verticalCenter: parent.verticalCenter
        Text {
          width: parent.width
          text: "Open mic on"
          textFormat: Text.PlainText
          color: Commons.Color.tooltip.text
          font.family: hud.fontFamily
          font.pixelSize: hud.captionSize
          font.bold: true
        }
        Text {
          width: parent.width
          // The holder's name is text somebody typed.
          text: hud.floorLine
          textFormat: Text.PlainText
          elide: Text.ElideRight
          maximumLineCount: 1
          color: Commons.Color.tooltip.text
          font.family: hud.fontFamily
          font.pixelSize: hud.captionSize
        }
      }
    }

    Repeater {
      id: stackRepeater
      model: cardModel
      onItemAdded: function(index, item) {
        var l = Array.from(hud.cardRegions)
        l.splice(index, 0, (item as HudCard).inputRegion)
        hud.cardRegions = l
        Qt.callLater(hud.refold)
      }
      onItemRemoved: function(index, item) {
        var l = Array.from(hud.cardRegions)
        l.splice(index, 1)
        hud.cardRegions = l
        Qt.callLater(hud.refold)
      }

      // One agent's card, bound to its row: the same delegate at rest,
      // hovered, unfolded and lingering.
      HudCard {
        id: row
        required property var model
        required property int index
        stacked: true
        width: stack.width
        height: implicitHeight
        visible: hud.foldedIds.indexOf(row.model.cardId) < 0
        agentId: row.model.cardId
        label: row.model.label
        cardState: row.model.cardState
        floor: row.model.floor
        transcript: row.model.transcript
        reply: row.model.reply
        keptReply: row.model.kept
        forLabel: row.model.forLabel
        spokenName: row.model.spokenName
        cut: row.model.cut
        marksJson: row.model.marksJson
        leaving: row.model.leaving
        designated: hud.designatedId === row.model.cardId
        objectName: designated ? "hudReadout" : ""
        maxHeight: hud.cardMaxHeight
        fontFamily: hud.fontFamily
        bodySize: hud.bodySize
        captionSize: hud.captionSize
        pad: hud.pad
        // Its own agent, while busy and still in the list (M5).
        stoppable: !row.model.leaving && hud.busyStates.indexOf(row.model.cardState) >= 0
        talkOver: hud.talkOverAvailable
        tour: designated ? hud.tour : ""
        onOpenAgentChat: function(agentId) { hud.openAgentChat(agentId) }
        onStopAgent: function(agentId) { hud.stopAgent(agentId) }
        onReviewRequest: function(cardId) { hud.reviewRequest(cardId) }
        onImplicitHeightChanged: Qt.callLater(hud.refold)
        onExpandedChanged: Qt.callLater(hud.refold)

        // The linger: its own exchange for lingerMs, held while the pointer
        // is on it, then a fade, then the row goes. Never over a lock: the
        // lock empties the model, and these go with their rows.
        onLeavingChanged: {
          fade.stop()
          opacity = 1
          if (leaving) {
            lingerTimer.interval = Math.max(0, hud.lingerMs)
            lingerTimer.restart()
          } else {
            lingerTimer.stop()
          }
        }
        onHoveredChanged: {
          if (hovered) {
            fade.stop()
            opacity = 1
          } else if (leaving && !lingerTimer.running) {
            lingerTimer.interval = Math.max(0, hud.lingerMs)
            lingerTimer.restart()
          }
        }
        Timer {
          id: lingerTimer
          repeat: false
          onTriggered: if (!row.hovered) fade.start()
        }
        NumberAnimation {
          id: fade
          target: row
          property: "opacity"
          to: 0
          duration: 400
          onFinished: if (row.leaving && !row.hovered && row.opacity < 0.05) hud.dropRow(row.model.cardId)
        }
      }
    }

    // The cards folded away for height: their names, nothing they said.
    Rectangle {
      id: moreRow
      width: parent.width
      visible: hud.foldedIds.length > 0
      implicitHeight: moreText.implicitHeight + hud.pad
      height: implicitHeight
      radius: Style.cornerRadius
      color: Commons.Color.tooltip.background
      border.width: 1
      border.color: Qt.rgba(Commons.Color.tooltip.text.r, Commons.Color.tooltip.text.g,
                            Commons.Color.tooltip.text.b, 0.25)
      Text {
        id: moreText
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.margins: hud.pad
        anchors.verticalCenter: parent.verticalCenter
        // What a folded card asks for leads, so the elide never takes it.
        readonly property string asks: hud.foldedAsk
        text: "+" + hud.foldedIds.length + " more" + (asks !== "" ? " · " + asks : "")
              + ": " + hud.foldedNames(hud.foldedIds)
        textFormat: Text.PlainText
        elide: Text.ElideRight
        maximumLineCount: 1
        color: Qt.rgba(Commons.Color.tooltip.text.r, Commons.Color.tooltip.text.g,
                       Commons.Color.tooltip.text.b, asks !== "" ? 1.0 : 0.7)
        font.bold: asks !== ""
        font.family: hud.fontFamily
        font.pixelSize: hud.captionSize
      }
    }
  }
}
