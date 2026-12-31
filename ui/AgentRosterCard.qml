import QtQuick
import qs.Commons
import qs.Commons as Commons
import "AgentTint.js" as AgentTint

// One agent in the roster across the top of the Agents page: a state dot, its
// name and wake phrase, what it is doing, its settings as pills, its On
// switch, and what is wrong with it. A click, Enter or Space opens it.
//
// `slim` is for a short window: two small lines (name over status, or over
// the mark for what is wrong) and the switch. The rest is in the tooltip, on
// hover or keyboard focus, and in the screen reader's description.
//
//   AgentRosterCard {
//     objectName: "roster-sora"
//     name: "Sora"; wake: "sora"; status: "idle"; tone: "active"
//     chips: [{ text: "Codex" }]; chosen: true; switchable: true; on: true
//     onPicked: ...; onSwitched: ...
//   }
Rectangle {
  id: card

  property string name: ""
  property string wake: ""
  property string status: ""
  // One dim line under the name, for what the agent is for.
  property string line: ""
  // Something of the page's own under the pills.
  property Component footer: null
  // "idle", "active" or "busy", as StatusCard.
  property string tone: "idle"
  // [{ text, tone, tooltip }]
  property var chips: []
  property string problem: ""
  property string warning: ""
  property bool main: false
  property bool chosen: false
  // Switched on outside these pages, and not confirmed: what it is until then.
  property string waits: ""
  property bool on: true
  // The main agent cannot be switched off, so it has no switch.
  property bool switchable: false
  // A narrow roster: the name, the state and the switch.
  property bool compact: false
  property bool slim: false
  // Chosen by a line along the top and a thin frame, one step up from the page,
  // not by a fill of the accent: the approved Application Agents page.
  property bool quiet: false
  // Opaque, under a slim card that can stay put over its neighbours.
  property color backing: "transparent"

  property color foreground: Commons.Color.foreground
  property color accent: Commons.Color.accent
  property color urgent: Commons.Color.urgent
  readonly property color dim: Qt.rgba(foreground.r, foreground.g, foreground.b, 0.6)
  property string fontFamily: Style.font.family

  signal picked()
  signal switched()

  readonly property real pad: Style.space(slim ? 6 : quiet ? 11 : 9)
  // What stops it, else what to look out for: said on a slim card in place
  // of its state.
  readonly property string flag: problem !== "" ? "⚠ problem" : warning !== "" ? "⚠ risk" : ""
  // Room is kept for the longest state, so a card does not change shape
  // each time the agent starts or stops thinking.
  readonly property real statusRoom: Math.max(statusMetrics.advanceWidth, longest.advanceWidth)
  TextMetrics { id: statusMetrics; font.family: card.fontFamily; font.pixelSize: Style.font.caption; text: card.status }
  TextMetrics { id: longest; font.family: card.fontFamily; font.pixelSize: Style.font.caption; text: "transcribing" }
  TextMetrics { id: nameMetrics; font: nameText.font; text: card.name }
  implicitWidth: Style.space(220)
  implicitHeight: body.implicitHeight + pad * 2
  radius: Style.cornerRadius
  // The chosen card is the only one filled and framed in the accent, so that
  // nothing else in the row is taken for it: a problem or risk is a bar and
  // a word in the urgent colour, and the keyboard alone a thin frame.
  readonly property color wash: quiet ? Qt.rgba(foreground.r, foreground.g, foreground.b, chosen ? 0.07 : 0.035)
                                : chosen ? Qt.rgba(accent.r, accent.g, accent.b, 0.2)
                                       : Qt.rgba(foreground.r, foreground.g, foreground.b, 0.03)
  color: slim && backing.a > 0 ? Qt.tint(backing, wash) : wash
  readonly property color reasonInk: AgentTint.readable(urgent, Qt.tint(Commons.Color.background, color), foreground)
  border.width: chosen && !quiet ? Math.max(2, Style.space(2)) : 1
  border.color: chosen && quiet && !activeFocus ? Qt.rgba(accent.r, accent.g, accent.b, 0.5) : activeFocus || chosen ? accent
                : Qt.rgba(foreground.r, foreground.g, foreground.b, hover.hovered ? 0.4 : 0.16)

  activeFocusOnTab: true
  Accessible.role: Accessible.PageTab
  Accessible.name: name + (main ? ", main agent" : "") + (chosen ? ", open" : "")
  Accessible.description: slim ? details : (line !== "" ? line + ". " : "") + (problem !== "" ? problem : warning !== "" ? warning : status)
  Accessible.focusable: true
  Accessible.selected: chosen
  Accessible.onPressAction: card.picked()
  Keys.onReturnPressed: { card.clicked = true; card.picked() }
  Keys.onEnterPressed: { card.clicked = true; card.picked() }
  Keys.onSpacePressed: { card.clicked = true; card.picked() }

  // Everything a slim card leaves out.
  readonly property string details: {
    var out = [name + (wake !== "" ? " “" + wake + "”" : "") + (main ? " · main, always on" : "") + " · " + status]
    var pills = (chips || []).map(function(c) { return String(c.text || "") })
    if (pills.length > 0) out.push(pills.join(" · "))
    if (problem !== "") out.push("⚠ " + problem)
    if (warning !== "") out.push("⚠ " + warning)
    return out.join("\n")
  }
  // The focus on the card or on its switch.
  readonly property bool holdsFocus: activeFocus || toggle.activeFocus
  // Picking leaves the focus on the card, and a tooltip raised by that would
  // lie over the tab just opened: only a focus that has not picked raises it.
  property bool clicked: false
  onActiveFocusChanged: if (!activeFocus) clicked = false
  Tip {
    tipText: card.details
    shown: card.slim && !switchHover.hovered && (hover.hovered || (card.activeFocus && !card.clicked))
    fontFamily: card.fontFamily
  }

  HoverHandler { id: hover }
  // Under everything, so the switch and the pills' tooltips keep theirs. The
  // focus moves first: a box being edited saves for the agent it belongs to
  // before another is chosen.
  MouseArea {
    anchors.fill: parent
    cursorShape: Qt.PointingHandCursor
    onClicked: { card.clicked = true; card.forceActiveFocus(); card.picked() }
  }

  Rectangle {
    visible: card.chosen
    width: parent.width
    height: card.quiet ? Math.max(2, Style.space(2)) : Math.max(3, Style.space(4))
    color: card.accent
  }

  // A bar down the side of a slim card with something wrong: the chosen
  // one's mark is along the top, so the two are never taken for each other.
  Rectangle {
    visible: card.slim && card.flag !== ""
    width: Math.max(3, Style.space(3))
    height: parent.height
    color: card.urgent
  }

  // The chosen card is framed already, so the keyboard on it is a second
  // ring inside the frame.
  Rectangle {
    visible: card.chosen && card.activeFocus
    anchors.fill: parent
    anchors.margins: card.border.width + 1
    radius: card.radius
    color: "transparent"
    border.width: 1
    border.color: card.foreground
  }

  Column {
    id: body
    x: card.pad
    y: card.pad
    width: parent.width - card.pad * 2
    spacing: Style.space(6)
    opacity: card.on ? 1 : 0.6

    Item {
      id: head
      width: parent.width
      // The state goes under the name on a slim card, and on a full one too
      // narrow for both: the name is never cut to make room for a state.
      readonly property bool stacked: card.slim || dot.width + Style.space(7) + nameMetrics.advanceWidth
          + Style.space(6) + card.statusRoom + Style.space(6)
          + (card.switchable ? toggle.implicitWidth + Style.space(6) : 0)
          + (mainPill.visible ? mainPill.implicitWidth + Style.space(6) : 0) > width
      readonly property real line: Math.max(nameText.implicitHeight + (stacked && !card.slim ? stateBelow.implicitHeight : 0),
                                            toggle.visible ? toggle.implicitHeight : 0)
      height: card.slim ? Math.max(nameText.implicitHeight + stateBelow.implicitHeight, line) : line

      Rectangle {
        id: dot
        anchors.left: parent.left
        anchors.verticalCenter: nameText.verticalCenter
        width: Style.space(8)
        height: width
        radius: width / 2
        color: !card.on ? "transparent"
               : card.tone === "busy" ? card.accent : card.tone === "active" ? card.foreground : card.dim
        border.width: card.on ? 0 : 1
        border.color: card.dim
      }
      Text {
        id: nameText
        anchors.left: dot.right
        anchors.leftMargin: Style.space(7)
        y: head.stacked ? Math.round((head.height - implicitHeight - stateBelow.implicitHeight) / 2)
                        : Math.round((head.height - implicitHeight) / 2)
        // The name gives way last: only the state and the switch are kept
        // clear of it.
        width: Math.min(implicitWidth, Math.max(0, right.x - x - Style.space(6)))
        text: card.name
        textFormat: Text.PlainText
        elide: Text.ElideRight
        color: card.foreground
        font.family: card.fontFamily
        font.pixelSize: card.quiet ? Style.font.subtitle : Style.font.body
        font.bold: true
      }
      Text {
        id: wakeText
        anchors.left: nameText.right
        anchors.leftMargin: Style.space(6)
        anchors.verticalCenter: nameText.verticalCenter
        width: Math.max(0, Math.min(implicitWidth, right.x - x - Style.space(6)))
        visible: !card.compact && !card.slim && card.wake !== "" && width > Style.space(24)
        text: "“" + card.wake + "”"
        textFormat: Text.PlainText
        elide: Text.ElideRight
        color: card.dim
        font.family: card.fontFamily
        font.pixelSize: Style.font.caption
      }
      Text {
        id: stateBelow
        visible: head.stacked
        anchors.left: nameText.left
        anchors.top: nameText.bottom
        width: Math.max(0, right.x - x - Style.space(4))
        text: card.slim && card.flag !== "" ? card.flag : card.status
        textFormat: Text.PlainText
        elide: Text.ElideRight
        // On the chosen card the red is too faint to read; the bar down the
        // side of a slim card stays red.
        color: card.slim && card.flag !== "" ? (card.chosen ? card.foreground : card.urgent) : card.dim
        font.bold: card.slim && card.flag !== ""
        font.family: card.fontFamily
        font.pixelSize: Style.font.caption
      }
      Row {
        id: right
        anchors.right: parent.right
        anchors.verticalCenter: parent.verticalCenter
        spacing: Style.space(6)
        Pill {
          id: mainPill
          anchors.verticalCenter: parent.verticalCenter
          visible: card.main && !card.compact && !card.slim
          text: "main"
          tone: "busy"
          textColor: card.chosen ? card.foreground : toneColor
          tooltip: "Always on: something has to answer “" + card.wake + "”."
          foreground: card.foreground
          accent: card.accent
          urgent: card.urgent
          fontFamily: card.fontFamily
        }
        Text {
          anchors.verticalCenter: parent.verticalCenter
          visible: !head.stacked
          text: card.status
          textFormat: Text.PlainText
          color: card.dim
          font.family: card.fontFamily
          font.pixelSize: card.quiet ? Style.font.bodySmall : Style.font.caption
        }
        FocusSwitch {
          id: toggle
          objectName: "agent-enabled"
          anchors.verticalCenter: parent.verticalCenter
          visible: card.switchable
          // Smaller than a setting's: one of up to seven in a row of cards.
          trackHeight: Style.space(16)
          cursorPad: Style.space(3)
          checked: card.on
          foreground: card.foreground
          accent: card.accent
          accessibleName: card.name + " on"
          Accessible.description: switchTip.tipText
          onToggled: card.switched()
          HoverHandler { id: switchHover }
          Tip {
            id: switchTip
            tipText: card.waits !== "" ? card.waits : card.on
                     ? "Off keeps every setting here, but its wake phrase stops waking it and it leaves the popup and the Agents panel. A turn it is running is stopped."
                     : "Switched off: saying “" + card.wake + "” does nothing. Every setting is kept."
            shown: switchHover.hovered
            fontFamily: card.fontFamily
          }
        }
      }
    }

    Text {
      width: parent.width
      visible: !card.slim && card.line !== ""
      text: card.line
      textFormat: Text.PlainText
      elide: Text.ElideRight
      color: card.dim
      font.family: card.fontFamily
      font.pixelSize: card.quiet ? Style.font.bodySmall : Style.font.caption
    }
    Flow {
      width: parent.width
      visible: !card.compact && !card.slim && (card.chips || []).length > 0
      spacing: Style.space(4)
      Repeater {
        model: card.chips
        Pill {
          required property var modelData
          width: Math.min(implicitWidth, body.width)
          text: String(modelData.text || "")
          tone: String(modelData.tone || "idle")
          // The chosen card's fill leaves a tone's own colour too faint.
          textColor: card.chosen ? card.foreground : toneColor
          tooltip: String(modelData.tooltip || "")
          foreground: card.foreground
          accent: card.accent
          urgent: card.urgent
          fontFamily: card.fontFamily
        }
      }
    }

    Loader {
      width: parent.width
      visible: !card.slim && item !== null && (item as Item).height > 0
      sourceComponent: card.footer
    }

    // One line each: the whole of it is under the roster while the agent is
    // open, and in the All view.
    Trouble { words: card.problem }
    Trouble { words: card.warning }
  }

  // The words are the text colour on the chosen card,
  // whose fill leaves red too faint.
  component Trouble: Row {
    property string words: ""
    width: parent ? parent.width : 0
    visible: !card.slim && words !== ""
    Text {
      id: mark
      text: "⚠ "
      textFormat: Text.PlainText
      color: card.reasonInk
      font.family: card.fontFamily
      font.pixelSize: Style.font.caption
    }
    Text {
      width: parent.width - mark.width
      text: parent.words
      textFormat: Text.PlainText
      elide: Text.ElideRight
      color: card.chosen ? card.foreground : card.reasonInk
      font.family: card.fontFamily
      font.pixelSize: Style.font.caption
    }
  }
}
