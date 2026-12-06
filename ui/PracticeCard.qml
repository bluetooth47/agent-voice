import QtQuick
import qs.Commons
import qs.Commons as Commons
import qs.Ui

// The tour's practice permission card (walkthrough plan, stop 8). A
// drawing, not a card: it never goes through cards.py or Desk.answer, has
// no nonce and starts no process, and its buttons do nothing but move the
// tour on (`advance`). Its text is fixed, from ui/TourSteps.js. It is
// labelled Practice, and the lit button is Deny: a tour that taught people
// to click Allow on something that looked like a real card would train the
// reflex the real one exists to interrupt. tests/test_tour.py holds all of
// that.
Item {
  id: practice

  // The step's `practice` text, with {name} already filled in.
  property var text: ({})
  property color foreground: Commons.Color.foreground
  property color accent: Commons.Color.accent
  property color urgent: Commons.Color.urgent
  property color background: Commons.Color.background
  property var borderSpec: null
  property string fontFamily: Style.font.family
  readonly property color dim: Qt.rgba(foreground.r, foreground.g, foreground.b, 0.6)
  // Where the side notes start, right of the card: wide enough for them,
  // or none at all on a narrow screen.
  property real notesWidth: 0

  signal advance()
  // Tab on Deny: the tour card keeps the keyboard on the stop.
  signal tabbed(int dir)
  // For the tour card's Tab order.
  readonly property Item denyButton: deny

  objectName: "practiceCard"
  implicitWidth: Style.space(470)
  implicitHeight: frame.height + label.height / 2
  Accessible.role: Accessible.Grouping
  Accessible.name: "Practice permission card, not a real request"

  // Opaque under the themed border: the menu colour may be translucent,
  // and this sits on the tour's scrim.
  Rectangle {
    y: frame.y
    width: frame.width
    height: frame.height
    radius: Style.cornerRadius
    color: Qt.rgba(practice.background.r, practice.background.g, practice.background.b, 1)
  }
  BorderSurface {
    id: frame
    y: label.height / 2
    width: parent.width
    height: body.implicitHeight + Style.space(20) * 2
    radius: Style.cornerRadius
    color: practice.background
    borderSpec: practice.borderSpec

    Column {
      id: body
      x: Style.space(16)
      y: Style.space(20)
      width: parent.width - Style.space(32)
      spacing: Style.space(10)

      Item {
        width: parent.width
        height: Math.max(question.implicitHeight, clock.implicitHeight)
        Text {
          id: question
          objectName: "practiceTitle"
          anchors.left: parent.left
          anchors.right: clock.left
          anchors.rightMargin: Style.space(12)
          wrapMode: Text.WordWrap
          text: String(practice.text.title || "")
          textFormat: Text.PlainText
          color: practice.urgent
          font.family: practice.fontFamily
          font.pixelSize: Style.font.title
          font.bold: true
        }
        // Still: a drawing has no countdown to run.
        Text {
          id: clock
          anchors.right: parent.right
          anchors.top: parent.top
          text: String(practice.text.clock || "")
          textFormat: Text.PlainText
          color: practice.dim
          font.family: practice.fontFamily
          font.pixelSize: Style.font.caption
        }
      }

      PanelSeparator { width: parent.width; foreground: practice.foreground }

      Text {
        width: parent.width
        wrapMode: Text.WordWrap
        text: String(practice.text.asks || "")
        textFormat: Text.PlainText
        color: practice.foreground
        font.family: practice.fontFamily
        font.pixelSize: Style.font.body
      }

      Rectangle {
        id: commandBox
        width: parent.width
        height: command.implicitHeight + Style.space(16)
        radius: Style.cornerRadius
        color: Qt.rgba(practice.foreground.r, practice.foreground.g, practice.foreground.b, 0.06)
        border.width: 1
        border.color: Qt.rgba(practice.foreground.r, practice.foreground.g, practice.foreground.b, 0.3)
        Text {
          id: command
          x: Style.space(8)
          y: Style.space(8)
          width: parent.width - Style.space(16)
          wrapMode: Text.WrapAnywhere
          text: String(practice.text.command || "")
          textFormat: Text.PlainText
          color: practice.foreground
          font.family: "monospace"
          font.pixelSize: Style.font.caption
        }
      }

      Text {
        width: parent.width
        text: String(practice.text.command || "").length + " characters"
        textFormat: Text.PlainText
        color: practice.dim
        font.family: practice.fontFamily
        font.pixelSize: Style.font.caption
      }

      Flow {
        id: buttons
        width: parent.width
        spacing: Style.spacing.md
        ActionButton {
          id: deny
          objectName: "practiceDeny"
          Keys.onTabPressed: practice.tabbed(1)
          Keys.onBacktabPressed: practice.tabbed(-1)
          text: "Deny"
          accessibleName: "Deny, on the practice card: moves the tour on"
          bordered: true
          selected: true
          foreground: practice.foreground
          fontFamily: practice.fontFamily
          onClicked: practice.advance()
        }
        ActionButton {
          text: "Allow once"
          accessibleName: "Allow once, on the practice card: moves the tour on and allows nothing"
          bordered: true
          foreground: practice.foreground
          fontFamily: practice.fontFamily
          onClicked: practice.advance()
        }
        ActionButton {
          text: "Allow all in this chat"
          accessibleName: "Allow all in this chat, on the practice card: moves the tour on and allows nothing"
          bordered: true
          foreground: practice.foreground
          fontFamily: practice.fontFamily
          onClicked: practice.advance()
        }
      }

      Text {
        width: parent.width
        wrapMode: Text.WordWrap
        text: String(practice.text.foot || "")
        textFormat: Text.PlainText
        color: practice.dim
        font.family: practice.fontFamily
        font.pixelSize: Style.font.caption
      }
    }
  }

  // The label that says what this is, across the top edge.
  Rectangle {
    id: label
    x: Style.space(14)
    width: labelText.implicitWidth + Style.space(14)
    height: labelText.implicitHeight + Style.space(6)
    color: practice.accent
    Text {
      id: labelText
      anchors.centerIn: parent
      text: String(practice.text.label || "Practice")
      textFormat: Text.PlainText
      color: practice.background
      font.family: practice.fontFamily
      font.pixelSize: Style.font.caption
      font.capitalization: Font.AllUppercase
    }
  }

  // What to read on it, beside the parts they are about.
  Repeater {
    model: practice.notesWidth > 0 ? (practice.text.notes || []) : []
    Row {
      required property int index
      required property string modelData
      x: practice.width + Style.space(12)
      y: frame.y + [question, commandBox, buttons][Math.min(index, 2)].mapToItem(frame, 0, 0).y
         + Style.space(6)
      spacing: Style.space(6)
      Rectangle {
        anchors.verticalCenter: parent.verticalCenter
        width: Style.space(30)
        height: 1
        color: practice.accent
      }
      Text {
        anchors.verticalCenter: parent.verticalCenter
        width: practice.notesWidth - Style.space(48)
        wrapMode: Text.WordWrap
        text: modelData
        textFormat: Text.PlainText
        color: practice.foreground
        font.family: practice.fontFamily
        font.pixelSize: Style.font.caption
      }
    }
  }
}
