import QtQuick
import qs.Commons
import qs.Commons as Commons
import qs.Ui

// One stop of the tour, drawn over the surface that owns it (walkthrough
// plan, part 1): a scrim with a hole cut round each lit control, outlined
// in the theme's accent, and a card beside them saying what they are.
//
// The lit controls stay live inside their holes, so a stop that says
// "click it" or "name it" can be done for real; a press anywhere else is
// swallowed, so the page behind cannot be wandered off by accident. A stop
// with nothing to light draws its card in the middle.
//
// The card takes the keyboard when it appears: Enter or Right is the main
// button, Left is Back, Escape ends the tour. Everything it says is plain
// text: {name} and {phrase} come from settings a person typed.
Item {
  id: mark

  // The stop: a TourSteps entry with its text filled in (Settings.qml's
  // tourView), or null.
  property var view: null
  // Which stop, and which half of it: the card takes the keyboard when this
  // changes, not when `view` is rebuilt because a lit field was saved (the
  // name on stop 9 is in the card's own text).
  property string stopKey: ""
  // The controls to light, found by the surface that owns them.
  property var targets: []
  property int index: 0
  property int total: 0
  // Add one now (stop 11): only where another agent can still be added.
  property bool canAddOne: false
  // The last card's lines.
  property var recapLines: []
  // The surface's own panel (the settings card): the card goes beside it
  // where there is room, so it covers none of the page it is about.
  property Item lane: null
  // Why a stop lights nothing it should have: a control that is not on
  // screen says so rather than leaving an empty card.
  property string note: ""
  // What is lit, when it is in another window (the bar icon, the readout:
  // the widget's own surfaces, drawn on a layer of the tour's): a function
  // returning [{x, y, width, height}] in this item's coordinates. An item
  // cannot be mapped across windows, so the surface works these out.
  property var locate: null
  // The card under what is lit rather than beside it: the bar and the
  // readout sit along the screen's edge.
  property bool preferBelow: false
  // A function returning a rectangle the card must stay below, or null:
  // stop 7 lights Stop and more in the readout's top row, and the card
  // under them would cover the readout they are on.
  property var clearOf: null
  // Stop 2's legend: function(state) -> {text, color}, the bar icon as the
  // widget draws it in that state.
  property var glyphFor: null
  // Stop 6: [{ok, text}], whether a wake can come (TourSteps.wakeChecks).
  property var checks: []

  property color foreground: Commons.Color.foreground
  property color background: Commons.Color.background
  property color accent: Commons.Color.accent
  property color urgent: Commons.Color.urgent
  property var borderSpec: null
  property string fontFamily: Style.font.family
  readonly property color dim: Qt.rgba(foreground.r, foreground.g, foreground.b, 0.6)
  readonly property color faint: Qt.rgba(foreground.r, foreground.g, foreground.b, 0.18)

  signal next()
  signal back()
  signal end()
  signal addOne()
  // The Guide (W5): End guide, and an offer card's Apply and Not now.
  signal endGuide()
  signal offerApply()
  signal offerDismiss()
  // A lit control went away under the mark (a page rebuilt): look again.
  signal lost()

  readonly property bool practice: !!(view && view.practice)
  // The Guide pointing (walkthrough plan W4): its card, not the tour's --
  // its name and program at the top, its words in quotes, no stops to step
  // through, and Hide in place of End tour.
  readonly property bool guide: !!(view && view.guide)
  // While the Guide runs: it is listening, and End guide ends it (A2, A7).
  readonly property bool guideRunning: guide && view.running === true
  // A preference it proposes (A6): only Apply on this card changes it.
  readonly property var offer: guide && view.offer ? view.offer : null
  // Everything the card says, for a screen reader: its body, the boxes and
  // lines drawn beside it, and what to do.
  readonly property string spoken: {
    if (!view) return ""
    var parts = []
    function add(t) { if (t !== undefined && String(t) !== "") parts.push(String(t)) }
    if (Array.isArray(view.quote)) add("Say: " + view.quote.join(""))
    if (view.guide) add(view.kicker)
    add(view.body)
    add(view.said)
    add(view.aside)
    if (view.offer) add("Set it for me: " + view.offer.label + ", from " + view.offer.from + " to "
                        + view.offer.to + ". Nothing changes until you press Apply")
    var lists = [view.legend, view.compare]
    for (var l = 0; l < lists.length; l++)
      if (Array.isArray(lists[l])) for (var i = 0; i < lists[l].length; i++) add((lists[l][i] || []).join(": "))
    for (var c = 0; c < checks.length; c++) add(checks[c].text)
    add(view.action)
    return parts.join(". ")
  }
  readonly property bool centred: !practice && targets.length === 0 && typeof locate !== "function"
  readonly property string advance: view ? String(view.advance || "next") : "next"
  readonly property string primaryText: advance === "start" ? "Start"
                                        : advance === "finish" ? "Finish"
                                        : advance === "event" ? "Skip this one"
                                        : view && view.naming === true ? "Done naming ›" : "Next ›"

  // The holes, in this item's coordinates: [{x, y, width, height}].
  property var holes: []
  readonly property real pad: Style.space(6)
  readonly property real gap: Style.space(16)
  readonly property real margin: Style.space(12)

  // Only the part its page shows: a control taller than the page (a small
  // window, large text) is cut off by the scroller it is in, and its outline
  // must not run on out of the window. One scrolled away is a line at the
  // edge it went past.
  function rectOf(it) {
    var p = it.mapToItem(mark, 0, 0)
    var l = p.x, t = p.y, r = l + it.width, b = t + it.height
    for (var a = it.parent; a && a !== mark.parent; a = a.parent) {
      if (a.clip !== true) continue
      var c = a.mapToItem(mark, 0, 0)
      l = Math.max(c.x, Math.min(l, c.x + a.width))
      r = Math.max(c.x, Math.min(r, c.x + a.width))
      t = Math.max(c.y, Math.min(t, c.y + a.height))
      b = Math.max(c.y, Math.min(b, c.y + a.height))
    }
    return { x: l - pad, y: t - pad, width: r - l + pad * 2, height: b - t + pad * 2 }
  }
  function visibleItem(it) {
    for (var a = it; a; a = a.parent) if (a.visible === false) return false
    return true
  }
  function place() {
    if (!visible || !view) return
    var out = []
    if (typeof locate === "function") {
      var found = locate() || []
      for (var r = 0; r < found.length; r++) {
        var f = found[r]
        if (f) out.push({ x: Math.round(f.x - pad), y: Math.round(f.y - pad),
                          width: Math.round(f.width + pad * 2), height: Math.round(f.height + pad * 2) })
      }
    }
    for (var i = 0; i < targets.length; i++) {
      var it = targets[i]
      if (!it || !visibleItem(it)) { mark.lost(); continue }
      out.push(rectOf(it))
    }
    var same = out.length === holes.length
    for (var j = 0; same && j < out.length; j++)
      same = out[j].x === holes[j].x && out[j].y === holes[j].y
             && out[j].width === holes[j].width && out[j].height === holes[j].height
    if (!same) { holes = out; scrim.requestPaint() }
    placeCard()
  }
  function union() {
    // The practice card is drawn above the scrim, so it needs no hole; the
    // card still goes beside it.
    if (practice) return rectOf(practiceCard)
    if (holes.length === 0) return null
    var l = holes[0].x, t = holes[0].y, r = l + holes[0].width, b = t + holes[0].height
    for (var i = 1; i < holes.length; i++) {
      l = Math.min(l, holes[i].x); t = Math.min(t, holes[i].y)
      r = Math.max(r, holes[i].x + holes[i].width); b = Math.max(b, holes[i].y + holes[i].height)
    }
    return { x: l, y: t, width: r - l, height: b - t }
  }
  // Beside what it is about: to the right, else the left, else below or
  // above; the practice card's goes below it, as its notes take the right.
  // The caret points at the middle of the lit controls.
  property string side: "none"
  // Stop 8 in a short window with large text: the drawing and the card do not
  // fit one above the other, so they stand side by side, both narrower. Once
  // so for this stop and size, so that the two widths cannot take turns.
  property bool beside: false
  function placeCard() {
    var w = coach.width, h = coach.height
    if (practice && width > 0 && height > 0) {
      if (!beside && practiceCard.height + pad * 2 + gap + h + margin * 2 > height
          && width - margin * 2 - gap - Style.space(254) >= Style.space(260))
        beside = true
      if (beside) {
        side = "right"
        coach.x = practiceCard.x + practiceCard.width + gap
        coach.y = Math.max(margin, Math.min(practiceCard.y, height - h - margin))
        caret.at = Math.max(Style.space(14), Math.min(practiceCard.y + practiceCard.height / 2 - coach.y,
                                                      h - Style.space(14)))
        return
      }
    }
    var u = union()
    if (!u || centred) {
      side = "none"
      coach.x = Math.round((width - w) / 2)
      coach.y = Math.round((height - h) / 2)
      return
    }
    function clampY(y) { return Math.max(margin, Math.min(y, height - h - margin)) }
    function clampX(x) { return Math.max(margin, Math.min(x, width - w - margin)) }
    var l = lane && lane.visible ? lane.mapToItem(mark, 0, 0) : null
    var near = Style.space(8)
    // Beside the panel for something on its right half (the page), beside
    // the lit thing itself for something on its left (the sidebar).
    var rightHalf = l && u.x + u.width > l.x + lane.width / 2
    var floor = u.y + u.height
    var clear = typeof clearOf === "function" ? clearOf() : null
    if (clear) floor = Math.max(floor, clear.y + clear.height)
    if (preferBelow && floor + gap + h <= height - margin) {
      // Right-aligned with what is lit when that is near the right edge,
      // as the bar's own popups are.
      side = "below"; coach.y = floor + gap
      coach.x = clampX(u.x + u.width / 2 > width / 2 ? u.x + u.width - w + Style.space(20) : u.x - Style.space(20))
    } else if (!practice && l && rightHalf && l.x + lane.width + near + w <= width - margin
        && u.x + u.width <= l.x + lane.width + near) {
      side = "right"; coach.x = l.x + lane.width + near; coach.y = clampY(u.y)
    } else if (!practice && l && rightHalf && l.x - near - w >= margin && u.x >= l.x - near) {
      side = "left"; coach.x = l.x - near - w; coach.y = clampY(u.y)
    } else if (!practice && u.x + u.width + gap + w <= width - margin) {
      side = "right"; coach.x = u.x + u.width + gap; coach.y = clampY(u.y)
    } else if (!practice && u.x - gap - w >= margin) {
      side = "left"; coach.x = u.x - gap - w; coach.y = clampY(u.y)
    } else if (u.y + u.height + gap + h <= height - margin) {
      side = "below"; coach.x = clampX(u.x); coach.y = u.y + u.height + gap
    } else {
      side = "above"; coach.x = clampX(u.x); coach.y = Math.max(margin, u.y - gap - h)
    }
    caret.at = side === "right" || side === "left"
               ? Math.max(Style.space(14), Math.min(u.y + u.height / 2 - coach.y, h - Style.space(14)))
               : Math.max(Style.space(14), Math.min(u.x + Math.min(u.width / 2, Style.space(28)) - coach.x,
                                                     w - Style.space(14)))
  }
  onPracticeChanged: scrim.requestPaint()
  onViewChanged: Qt.callLater(place)
  onStopKeyChanged: { beside = false; holes = []; scrim.requestPaint(); Qt.callLater(place); Qt.callLater(takeFocus) }
  onTargetsChanged: Qt.callLater(place)
  onVisibleChanged: if (visible) { Qt.callLater(place); Qt.callLater(takeFocus) }
  onWidthChanged: { beside = false; Qt.callLater(place) }
  onHeightChanged: { beside = false; Qt.callLater(place) }
  // Pages lay out, fold and scroll under the mark: follow them.
  Timer {
    interval: 150
    repeat: true
    running: mark.visible
    onTriggered: mark.place()
  }
  function takeFocus() { if (visible) coach.forceActiveFocus() }
  // The card's keys, also from the practice card's Deny (a sibling of the
  // card, whose keys would otherwise never reach it).
  function cardKey(e) {
    if (guide && e.key !== Qt.Key_Escape && e.key !== Qt.Key_Tab && e.key !== Qt.Key_Backtab) {
      // Nothing to step through: Esc hides it, Tab moves round.
      return
    }
    if (guide && e.key === Qt.Key_Escape) {
      // An offer goes unapplied; then the running Guide ends; a light
      // left after it is only hidden.
      if (offer) offerDismiss()
      else if (guideRunning) endGuide()
      else end()
      e.accepted = true
      return
    }
    if (e.key === Qt.Key_Return || e.key === Qt.Key_Enter || e.key === Qt.Key_Right) {
      next(); e.accepted = true
    } else if (e.key === Qt.Key_Left) {
      if (index > 0) back()
      e.accepted = true
    } else if (e.key === Qt.Key_Escape) {
      end(); e.accepted = true
    } else if (e.key === Qt.Key_Tab || e.key === Qt.Key_Backtab) {
      tab(e.key === Qt.Key_Backtab || (e.modifiers & Qt.ShiftModifier) ? -1 : 1)
      e.accepted = true
    }
  }

  // Tab and Shift+Tab stay on the stop, like a dialog's: the card's buttons
  // in the order they are drawn, then into what is lit (so a name can be
  // typed with no pointer), and round. A lit control moves the focus on by
  // itself, so where Tab carries it out of the lit controls onto the dimmed
  // page behind -- somewhere nobody can see -- the card takes it back.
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
  // Every control in `item` that takes Tab, in tree order: the Name field
  // and the Wake phrase both, not only the first.
  function focusables(item, out) {
    if (!item || item.visible === false || item.enabled === false) return out
    if (item.activeFocusOnTab === true) out.push(item)
    var kids = item.children || []
    for (var i = 0; i < kids.length; i++) focusables(kids[i], out)
    return out
  }
  function focusChain() {
    var out = []
    var buttons = [endButton, addButton, backButton, nextButton, offerNo, offerApplyButton]
    for (var b = 0; b < buttons.length; b++) if (buttons[b].visible) out.push(buttons[b])
    if (practice) out.push(practiceDeny)
    for (var i = 0; i < targets.length; i++) focusables(targets[i], out)
    return out
  }
  function within(item, box) {
    for (var a = item; a; a = a.parent) if (a === box) return true
    return false
  }
  function onStop(item) {
    if (within(item, coach) || within(item, practiceCard)) return true
    for (var i = 0; i < targets.length; i++) if (targets[i] && within(item, targets[i])) return true
    return false
  }
  readonly property Item focusNow: coach.Window.activeFocusItem
  onFocusNowChanged: Qt.callLater(keepFocus)
  // Only from the surface's own panel: a drop-down a lit control opens is
  // drawn outside it, and keeps the keyboard while it is open.
  function keepFocus() {
    var f = coach.Window.activeFocusItem
    if (!visible || !f || onStop(f) || !lane || !within(f, lane)) return
    coach.forceActiveFocus()
  }
  function tab(dir) {
    var chain = focusChain()
    if (chain.length === 0) return
    var now = coach.Window.activeFocusItem
    var at = -1
    for (var i = 0; i < chain.length && at < 0; i++) if (chain[i] === now) at = i
    for (var j = 0; j < chain.length && at < 0; j++) if (within(now, chain[j])) at = j
    var next = at < 0 ? (dir > 0 ? 0 : chain.length - 1) : (at + dir + chain.length) % chain.length
    chain[next].forceActiveFocus()
  }

  // A press inside a hole goes through to the control; anywhere else on
  // the scrim it is swallowed.
  function passThrough(mouse) {
    for (var i = 0; i < holes.length; i++) {
      var h = holes[i]
      if (mouse.x >= h.x && mouse.x <= h.x + h.width && mouse.y >= h.y && mouse.y <= h.y + h.height) {
        mouse.accepted = false
        return
      }
    }
    mouse.accepted = true
  }

  Canvas {
    id: scrim
    anchors.fill: parent
    onPaint: {
      var ctx = getContext("2d")
      ctx.reset()
      // Darker behind the practice card, whose notes sit on the page.
      ctx.fillStyle = Qt.rgba(mark.background.r, mark.background.g, mark.background.b, mark.practice ? 0.9 : 0.74)
      ctx.fillRect(0, 0, width, height)
      for (var i = 0; i < mark.holes.length; i++) {
        var h = mark.holes[i]
        ctx.clearRect(h.x, h.y, h.width, h.height)
      }
    }
  }
  MouseArea {
    anchors.fill: parent
    onPressed: function(mouse) { mark.passThrough(mouse) }
  }

  Repeater {
    model: mark.holes
    Rectangle {
      required property var modelData
      required property int index
      x: modelData.x
      y: modelData.y
      width: modelData.width
      height: modelData.height
      color: "transparent"
      radius: Style.cornerRadius
      border.width: Math.max(1, Style.space(2))
      border.color: mark.accent
      // Stop 3: "1" and "2", matching the boxes on the card.
      Rectangle {
        visible: !!(mark.view && mark.view.numbered === true)
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.verticalCenter: parent.top
        width: Math.max(height, badge.implicitWidth + Style.space(8))
        height: badge.implicitHeight + Style.space(2)
        color: mark.accent
        Text {
          id: badge
          anchors.centerIn: parent
          text: String(index + 1)
          textFormat: Text.PlainText
          color: mark.background
          font.family: mark.fontFamily
          font.pixelSize: Style.font.caption
        }
      }
    }
  }

  // Stop 8: a drawing of a permission card, above the scrim.
  readonly property Item practiceDeny: practiceCard.denyButton
  PracticeCard {
    id: practiceCard
    visible: mark.practice
    width: mark.beside ? Math.min(Style.space(470), mark.width - mark.margin * 2 - mark.gap - coach.width)
                       : Math.min(Style.space(470), mark.width - Style.space(40))
    x: mark.beside ? Math.round((mark.width - width - mark.gap - coach.width) / 2)
                   : Math.round((mark.width - width) / 2)
    // The drawing and the card under it, centred as a pair.
    y: Math.max(mark.margin, Math.round((mark.height - height - (mark.beside ? 0 : mark.gap + coach.height)) / 2))
    notesWidth: mark.beside ? 0 : Math.max(0, Math.min(Style.space(260), mark.width - x - width - Style.space(24)))
    text: mark.practice ? mark.view.practice : ({})
    foreground: mark.foreground
    background: mark.background
    accent: mark.accent
    urgent: mark.urgent
    borderSpec: mark.borderSpec
    fontFamily: mark.fontFamily
    onAdvance: mark.next()
    onTabbed: function(dir) { mark.tab(dir) }
    Keys.onPressed: function(e) { mark.cardKey(e) }
  }

  // --- the card ----------------------------------------------------------------
  Card {
    id: coach
    objectName: "tourCard"
    z: 2
    width: Math.min(mark.centred ? Style.space(500)
                    : mark.practice ? (mark.beside ? Style.space(254) : practiceCard.width)
                    : mark.view && (Array.isArray(mark.view.rows) || Array.isArray(mark.view.compare)
                                    || Array.isArray(mark.view.legend) || Array.isArray(mark.view.quote)
                                    || mark.guide)
                      ? Style.space(320)
                    : Style.space(254),
                    mark.width - mark.margin * 2)
    color: mark.background
    highlighted: true
    foreground: mark.foreground
    accent: mark.accent
    fontFamily: mark.fontFamily
    onHeightChanged: mark.placeCard()
    onWidthChanged: mark.placeCard()

    Accessible.role: Accessible.Dialog
    // An offer has no title drawn (mockup A6); a screen reader still needs
    // the card named (W6).
    Accessible.name: !mark.view ? "" : String(mark.view.title
                       || (mark.view.offer ? "Set it for me: " + mark.view.offer.label : mark.view.kicker || ""))
    Accessible.description: mark.spoken

    Keys.onPressed: function(e) { mark.cardKey(e) }

    Text {
      objectName: "tourKicker"
      width: parent.width
      wrapMode: Text.WordWrap
      text: (mark.guide ? "\u{f06a9}  " : "") + (mark.view ? String(mark.view.kicker || "") : "")
      textFormat: Text.PlainText
      color: mark.accent
      font.family: mark.fontFamily
      font.pixelSize: Style.font.caption
      font.capitalization: mark.guide ? Font.MixedCase : Font.AllUppercase
    }
    Text {
      objectName: "tourTitle"
      width: parent.width
      visible: text !== ""
      wrapMode: Text.WordWrap
      text: mark.view ? String(mark.view.title || "") : ""
      textFormat: Text.PlainText
      color: mark.foreground
      font.family: mark.fontFamily
      font.pixelSize: Style.font.title
      font.bold: true
    }
    Text {
      width: parent.width
      visible: text !== ""
      wrapMode: Text.WordWrap
      text: mark.view ? String(mark.view.body || "") : ""
      textFormat: Text.PlainText
      color: mark.foreground
      font.family: mark.fontFamily
      font.pixelSize: Style.font.body
    }
    // What the Guide said about it, in its own words: plain text, quoted.
    Text {
      objectName: "guideSaid"
      width: parent.width
      visible: mark.guide && text !== ""
      wrapMode: Text.WordWrap
      text: mark.guide && mark.view && String(mark.view.said || "") !== ""
            ? "\u201c" + String(mark.view.said) + "\u201d" : ""
      textFormat: Text.PlainText
      color: mark.foreground
      font.family: mark.fontFamily
      font.pixelSize: Style.font.body
    }
    // Where offers stop (A7): lit and explained, never offered.
    Text {
      objectName: "guideAside"
      width: parent.width
      visible: mark.guide && text !== ""
      wrapMode: Text.WordWrap
      text: mark.guide && mark.view ? String(mark.view.aside || "") : ""
      textFormat: Text.PlainText
      color: mark.dim
      font.family: mark.fontFamily
      font.pixelSize: Style.font.caption
    }
    // An offer (A6): the setting, its value now struck through, the
    // proposed one, and that nothing changes until Apply.
    Rectangle {
      objectName: "guideOffer"
      visible: mark.offer !== null
      width: parent.width
      implicitHeight: offerCol.implicitHeight + Style.space(16)
      height: visible ? implicitHeight : 0
      color: "transparent"
      border.width: 1
      border.color: mark.faint
      Column {
        id: offerCol
        x: Style.space(8)
        y: Style.space(8)
        width: parent.width - Style.space(16)
        spacing: Style.space(4)
        Text {
          width: parent.width
          text: mark.offer ? "Set it for me · " + mark.offer.page : ""
          textFormat: Text.PlainText
          color: mark.dim
          font.family: mark.fontFamily
          font.pixelSize: Style.font.caption
          font.capitalization: Font.AllUppercase
        }
        Item {
          width: parent.width
          implicitHeight: Math.max(offerLabel.implicitHeight, offerValues.implicitHeight)
          Text {
            id: offerLabel
            width: parent.width - offerValues.implicitWidth - Style.space(8)
            elide: Text.ElideRight
            text: mark.offer ? mark.offer.label : ""
            textFormat: Text.PlainText
            color: mark.foreground
            font.family: mark.fontFamily
            font.pixelSize: Style.font.body
          }
          Row {
            id: offerValues
            anchors.right: parent.right
            spacing: Style.space(6)
            Text {
              objectName: "guideOfferFrom"
              text: mark.offer ? mark.offer.from : ""
              textFormat: Text.PlainText
              color: mark.dim
              font.strikeout: true
              font.family: mark.fontFamily
              font.pixelSize: Style.font.body
            }
            Text {
              text: "→"
              textFormat: Text.PlainText
              color: mark.accent
              font.family: mark.fontFamily
              font.pixelSize: Style.font.body
            }
            Text {
              objectName: "guideOfferTo"
              text: mark.offer ? mark.offer.to : ""
              textFormat: Text.PlainText
              color: mark.foreground
              font.family: mark.fontFamily
              font.pixelSize: Style.font.body
            }
          }
        }
        Text {
          width: parent.width
          wrapMode: Text.WordWrap
          text: "Nothing changes until you press Apply."
          textFormat: Text.PlainText
          color: mark.dim
          font.family: mark.fontFamily
          font.pixelSize: Style.font.caption
        }
      }
    }
    // Stop 2: the bar icon in each state, beside what that state means.
    Column {
      width: parent.width
      visible: legendRepeater.count > 0
      spacing: Style.space(4)
      Repeater {
        id: legendRepeater
        model: mark.view && Array.isArray(mark.view.legend) ? mark.view.legend : []
        Row {
          required property var modelData
          readonly property var glyph: typeof mark.glyphFor === "function"
                                       ? (mark.glyphFor(String(modelData[0])) || ({})) : ({})
          spacing: Style.space(10)
          Text {
            width: Style.space(18)
            text: String(parent.glyph.text || "•")
            textFormat: Text.PlainText
            color: parent.glyph.color !== undefined ? parent.glyph.color : mark.foreground
            font.family: mark.fontFamily
            font.pixelSize: Style.font.body
          }
          Text {
            width: coach.width - Style.space(24) - Style.space(28)
            wrapMode: Text.WordWrap
            text: String(modelData[1] || "")
            textFormat: Text.PlainText
            color: mark.foreground
            font.family: mark.fontFamily
            font.pixelSize: Style.font.caption
          }
        }
      }
    }
    // Stop 3: two things side by side, numbered to match their holes.
    Row {
      width: parent.width
      visible: compareRepeater.count > 0
      spacing: Style.space(8)
      Repeater {
        id: compareRepeater
        model: mark.view && Array.isArray(mark.view.compare) ? mark.view.compare : []
        Rectangle {
          required property var modelData
          required property int index
          width: (coach.width - Style.space(24) - Style.space(8) * (compareRepeater.count - 1))
                 / Math.max(1, compareRepeater.count)
          height: compareText.implicitHeight + Style.space(16)
          color: "transparent"
          border.width: 1
          border.color: mark.faint
          Column {
            id: compareText
            x: Style.space(8)
            y: Style.space(8)
            width: parent.width - Style.space(16)
            spacing: Style.space(4)
            Text {
              width: parent.width
              wrapMode: Text.WordWrap
              text: (mark.view && mark.view.numbered === true ? (index + 1) + "  " : "") + String(modelData[0] || "")
              textFormat: Text.PlainText
              color: mark.foreground
              font.family: mark.fontFamily
              font.pixelSize: Style.font.body
              font.bold: true
            }
            Text {
              width: parent.width
              wrapMode: Text.WordWrap
              text: String(modelData[1] || "")
              textFormat: Text.PlainText
              color: mark.foreground
              font.family: mark.fontFamily
              font.pixelSize: Style.font.caption
            }
          }
        }
      }
    }
    // Stop 6: what to say, the wake phrase in the accent.
    Rectangle {
      width: parent.width
      visible: !!(mark.view && Array.isArray(mark.view.quote))
      height: quoteRow.implicitHeight + Style.space(18)
      color: "transparent"
      border.width: 1
      border.color: mark.faint
      Row {
        id: quoteRow
        anchors.centerIn: parent
        Repeater {
          model: mark.view && Array.isArray(mark.view.quote) ? mark.view.quote : []
          Text {
            required property string modelData
            required property int index
            text: modelData
            textFormat: Text.PlainText
            color: index === 1 ? mark.accent : mark.foreground
            font.family: mark.fontFamily
            font.pixelSize: Style.font.title
            font.bold: index === 1
          }
        }
      }
    }
    // Stop 6: whether a wake can come, and what is in the way if not.
    Column {
      objectName: "tourChecks"
      width: parent.width
      visible: mark.checks.length > 0
      spacing: Style.space(2)
      Repeater {
        model: mark.checks
        Text {
          required property var modelData
          width: coach.width - Style.space(24)
          wrapMode: Text.WordWrap
          text: (modelData.ok ? "✓ " : "✗ ") + String(modelData.text || "")
          textFormat: Text.PlainText
          color: modelData.ok ? mark.foreground : mark.urgent
          font.family: mark.fontFamily
          font.pixelSize: Style.font.caption
        }
      }
    }
    Text {
      width: parent.width
      visible: text !== ""
      wrapMode: Text.WordWrap
      text: mark.view ? String(mark.view.action || "") : ""
      textFormat: Text.PlainText
      color: mark.foreground
      font.family: mark.fontFamily
      font.pixelSize: Style.font.body
      font.bold: true
    }
    // Stop 17: what each of the pages left for later is.
    Grid {
      width: parent.width
      visible: rowsRepeater.count > 0
      columns: 2
      columnSpacing: Style.space(10)
      rowSpacing: Style.space(4)
      Repeater {
        id: rowsRepeater
        model: mark.view && Array.isArray(mark.view.rows) ? mark.view.rows.length * 2 : 0
        Text {
          required property int index
          readonly property var row: mark.view && Array.isArray(mark.view.rows)
                                     ? (mark.view.rows[Math.floor(index / 2)] || []) : []
          width: index % 2 === 0 ? Style.space(110) : coach.width - Style.space(24) - Style.space(120)
          wrapMode: Text.WordWrap
          text: String(row[index % 2] || "")
          textFormat: Text.PlainText
          color: index % 2 === 0 ? mark.foreground : mark.dim
          font.family: mark.fontFamily
          font.pixelSize: Style.font.body
          font.bold: index % 2 === 0
        }
      }
    }
    // The last stop: what was shown.
    Grid {
      objectName: "tourRecap"
      width: parent.width
      visible: mark.recapLines.length > 0
      columns: 2
      columnSpacing: Style.space(12)
      rowSpacing: Style.space(4)
      Repeater {
        model: mark.recapLines
        Text {
          required property string modelData
          width: (coach.width - Style.space(24) - Style.space(12)) / 2
          wrapMode: Text.WordWrap
          text: "✓ " + modelData
          textFormat: Text.PlainText
          color: mark.foreground
          font.family: mark.fontFamily
          font.pixelSize: Style.font.body
        }
      }
    }
    Text {
      width: parent.width
      visible: text !== ""
      wrapMode: Text.WordWrap
      text: mark.view ? String(mark.view.more || "") : ""
      textFormat: Text.PlainText
      color: mark.dim
      font.family: mark.fontFamily
      font.pixelSize: Style.font.caption
    }
    Text {
      objectName: "tourNote"
      width: parent.width
      visible: mark.note !== ""
      wrapMode: Text.WordWrap
      text: mark.note
      textFormat: Text.PlainText
      color: mark.urgent
      font.family: mark.fontFamily
      font.pixelSize: Style.font.caption
    }

    PanelSeparator { width: parent.width; foreground: mark.foreground }

    // Where in the tour: a dot a stop, and "9 of 18".
    Row {
      visible: !mark.guide
      spacing: Style.space(8)
      Row {
        anchors.verticalCenter: parent.verticalCenter
        spacing: Style.space(3)
        Repeater {
          model: mark.total
          Rectangle {
            required property int index
            anchors.verticalCenter: parent.verticalCenter
            width: index === mark.index ? Style.space(12) : Style.space(5)
            height: Style.space(5)
            color: index === mark.index ? mark.accent
                   : index < mark.index ? Qt.rgba(mark.foreground.r, mark.foreground.g, mark.foreground.b, 0.7)
                   : mark.faint
          }
        }
      }
      Text {
        anchors.verticalCenter: parent.verticalCenter
        text: (mark.index + 1) + " of " + mark.total
        textFormat: Text.PlainText
        color: mark.dim
        font.family: mark.fontFamily
        font.pixelSize: Style.font.caption
      }
    }

    Flow {
      width: parent.width
      spacing: Style.space(6)
      layoutDirection: Qt.RightToLeft
      ActionButton {
        id: nextButton
        Keys.onTabPressed: mark.tab(1)
        Keys.onBacktabPressed: mark.tab(-1)
        objectName: "tourNext"
        // A "click it" stop moves on when the thing is clicked; Enter on
        // the card does the same, so it needs no button of its own.
        visible: !mark.guide && mark.advance !== "click"
        text: mark.primaryText
        bordered: true
        selected: true
        foreground: mark.foreground
        fontFamily: mark.fontFamily
        onClicked: mark.next()
      }
      ActionButton {
        id: backButton
        Keys.onTabPressed: mark.tab(1)
        Keys.onBacktabPressed: mark.tab(-1)
        objectName: "tourBack"
        visible: !mark.guide && mark.index > 0
        text: "Back"
        foreground: mark.foreground
        fontFamily: mark.fontFamily
        onClicked: mark.back()
      }
      ActionButton {
        id: addButton
        Keys.onTabPressed: mark.tab(1)
        Keys.onBacktabPressed: mark.tab(-1)
        objectName: "tourAddOne"
        visible: mark.canAddOne && mark.view !== null && mark.view.id === "add-agent" && mark.view.naming !== true
        text: "Add one now"
        tooltipText: "Adds an agent and waits while you name it"
        bordered: true
        foreground: mark.foreground
        fontFamily: mark.fontFamily
        onClicked: mark.addOne()
      }
      ActionButton {
        id: offerApplyButton
        Keys.onTabPressed: mark.tab(1)
        Keys.onBacktabPressed: mark.tab(-1)
        objectName: "guideOfferApply"
        visible: mark.offer !== null
        text: "Apply"
        tooltipText: "Sets it now. You can change it back on its page."
        bordered: true
        selected: true
        foreground: mark.foreground
        fontFamily: mark.fontFamily
        onClicked: mark.offerApply()
      }
      ActionButton {
        id: offerNo
        Keys.onTabPressed: mark.tab(1)
        Keys.onBacktabPressed: mark.tab(-1)
        objectName: "guideOfferNo"
        visible: mark.offer !== null
        text: "Not now"
        tooltipText: "Leaves it as it is"
        foreground: mark.foreground
        fontFamily: mark.fontFamily
        onClicked: mark.offerDismiss()
      }
      ActionButton {
        id: endButton
        Keys.onTabPressed: mark.tab(1)
        Keys.onBacktabPressed: mark.tab(-1)
        objectName: "tourEnd"
        visible: mark.advance !== "finish" && mark.offer === null
        text: mark.guideRunning ? "End guide" : mark.guide ? "Hide" : "End tour"
        tooltipText: mark.guideRunning ? "Ends the guide. Nothing was changed but what you clicked."
                     : mark.guide ? "Takes the light away. Nothing was changed."
                     : "Stops here. Resume it from the About page."
        bordered: mark.guideRunning
        foreground: mark.guideRunning ? mark.foreground : mark.dim
        fontFamily: mark.fontFamily
        onClicked: mark.guideRunning ? mark.endGuide() : mark.end()
      }
      // While the Guide runs: it is listening, no wake phrase needed.
      Text {
        objectName: "guideListening"
        visible: mark.guideRunning
        height: endButton.visible ? endButton.height : offerNo.height
        verticalAlignment: Text.AlignVCenter
        rightPadding: Style.space(12)
        text: "\u{f0f2f}  listening"
        textFormat: Text.PlainText
        color: mark.accent
        font.family: mark.fontFamily
        font.pixelSize: Style.font.caption
      }

    }
  }

  // The caret on the card's edge, toward what it is about.
  Rectangle {
    id: caret
    property real at: 0
    visible: mark.side !== "none"
    width: Style.space(10)
    height: Style.space(10)
    rotation: 45
    color: mark.background
    border.width: 1
    border.color: Qt.rgba(mark.accent.r, mark.accent.g, mark.accent.b, 0.7)
    z: 1
    x: mark.side === "right" ? coach.x - width / 2
       : mark.side === "left" ? coach.x + coach.width - width / 2
       : coach.x + at - width / 2
    y: mark.side === "below" ? coach.y - height / 2
       : mark.side === "above" ? coach.y + coach.height - height / 2
       : coach.y + at - height / 2
  }
}
