import QtQuick
import qs.Commons
import qs.Commons as Commons

// One agent in the roster across the top of the Agents page: a state dot, its
// name and wake phrase, what it is doing, its settings as pills, its On
// switch, and what is wrong with it. A click, Enter or Space opens it.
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
  // "idle", "active" or "busy", as StatusCard.
  property string tone: "idle"
  // [{ text, tone, tooltip }]
  property var chips: []
  property string problem: ""
  property string warning: ""
  property bool main: false
  property bool chosen: false
  property bool on: true
  // The main agent cannot be switched off, so it has no switch.
  property bool switchable: false
  // A narrow roster: the name, the state and the switch.
  property bool compact: false

  property color foreground: Commons.Color.foreground
  property color accent: Commons.Color.accent
  property color urgent: Commons.Color.urgent
  readonly property color dim: Qt.rgba(foreground.r, foreground.g, foreground.b, 0.6)
  property string fontFamily: Style.font.family

  signal picked()
  signal switched()

  readonly property real pad: Style.space(9)

  implicitWidth: Style.space(220)
  implicitHeight: body.implicitHeight + pad * 2
  radius: Style.cornerRadius
  color: Qt.rgba(foreground.r, foreground.g, foreground.b, chosen ? 0.08 : 0.03)
  border.width: 1
  border.color: activeFocus ? accent
                : chosen ? Qt.rgba(accent.r, accent.g, accent.b, 0.6)
                : Qt.rgba(foreground.r, foreground.g, foreground.b, hover.hovered ? 0.4 : 0.16)

  activeFocusOnTab: true
  Accessible.role: Accessible.PageTab
  Accessible.name: name + (main ? ", main agent" : "") + (chosen ? ", open" : "")
  Accessible.description: problem !== "" ? problem : warning !== "" ? warning : status
  Accessible.focusable: true
  Accessible.selected: chosen
  Accessible.onPressAction: card.picked()
  Keys.onReturnPressed: card.picked()
  Keys.onEnterPressed: card.picked()
  Keys.onSpacePressed: card.picked()

  HoverHandler { id: hover }
  // Under everything, so the switch and the pills' tooltips keep theirs. The
  // focus moves first: a box being edited saves for the agent it belongs to
  // before another is chosen.
  MouseArea {
    anchors.fill: parent
    cursorShape: Qt.PointingHandCursor
    onClicked: { card.forceActiveFocus(); card.picked() }
  }

  Rectangle {
    visible: card.chosen
    width: parent.width
    height: Math.max(2, Style.space(2))
    color: card.accent
  }

  Column {
    id: body
    x: card.pad
    y: card.pad
    width: parent.width - card.pad * 2
    spacing: Style.space(6)
    opacity: card.on ? 1 : 0.6

    Item {
      width: parent.width
      height: Math.max(nameText.implicitHeight, toggle.implicitHeight)

      Rectangle {
        id: dot
        anchors.left: parent.left
        anchors.verticalCenter: parent.verticalCenter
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
        anchors.verticalCenter: parent.verticalCenter
        // The name gives way last: only the state and the switch are kept
        // clear of it.
        width: Math.min(implicitWidth, Math.max(0, right.x - x - Style.space(6)))
        text: card.name
        textFormat: Text.PlainText
        elide: Text.ElideRight
        color: card.foreground
        font.family: card.fontFamily
        font.pixelSize: Style.font.body
        font.bold: true
      }
      Text {
        id: wakeText
        anchors.left: nameText.right
        anchors.leftMargin: Style.space(6)
        anchors.verticalCenter: parent.verticalCenter
        width: Math.max(0, Math.min(implicitWidth, right.x - x - Style.space(6)))
        visible: !card.compact && card.wake !== "" && width > Style.space(24)
        text: "“" + card.wake + "”"
        textFormat: Text.PlainText
        elide: Text.ElideRight
        color: card.dim
        font.family: card.fontFamily
        font.pixelSize: Style.font.caption
      }
      Row {
        id: right
        anchors.right: parent.right
        anchors.verticalCenter: parent.verticalCenter
        spacing: Style.space(6)
        Pill {
          anchors.verticalCenter: parent.verticalCenter
          visible: card.main && !card.compact
          text: "main"
          tone: "busy"
          tooltip: "Always on: something has to answer “" + card.wake + "”."
          foreground: card.foreground
          accent: card.accent
          urgent: card.urgent
          fontFamily: card.fontFamily
        }
        Text {
          anchors.verticalCenter: parent.verticalCenter
          text: card.status
          textFormat: Text.PlainText
          color: card.dim
          font.family: card.fontFamily
          font.pixelSize: Style.font.caption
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
            tipText: card.on
                     ? "Off keeps every setting here, but its wake phrase stops waking it and it leaves the popup and the Agents panel. A turn it is running is stopped."
                     : "Switched off: saying “" + card.wake + "” does nothing. Every setting is kept."
            shown: switchHover.hovered
            fontFamily: card.fontFamily
          }
        }
      }
    }

    Flow {
      width: parent.width
      visible: !card.compact
      spacing: Style.space(4)
      Repeater {
        model: card.chips
        Pill {
          required property var modelData
          width: Math.min(implicitWidth, body.width)
          text: String(modelData.text || "")
          tone: String(modelData.tone || "idle")
          tooltip: String(modelData.tooltip || "")
          foreground: card.foreground
          accent: card.accent
          urgent: card.urgent
          fontFamily: card.fontFamily
        }
      }
    }

    // One line each: the whole of it is under the roster while the agent is
    // open, and in the All view.
    Text {
      width: parent.width
      visible: card.problem !== ""
      text: "⚠ " + card.problem
      textFormat: Text.PlainText
      elide: Text.ElideRight
      color: card.urgent
      font.family: card.fontFamily
      font.pixelSize: Style.font.caption
    }
    Text {
      width: parent.width
      visible: card.warning !== ""
      text: "⚠ " + card.warning
      textFormat: Text.PlainText
      elide: Text.ElideRight
      color: card.accent
      font.family: card.fontFamily
      font.pixelSize: Style.font.caption
    }
  }
}
