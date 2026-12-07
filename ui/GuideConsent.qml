import QtQuick
import qs.Commons
import qs.Commons as Commons
import qs.Ui

// The Guide's consent card (walkthrough plan W5, mockup A1): before
// anything runs, what it uses, that it listens the whole time, that it
// only points, and that its chat is kept like any other. Start and Not
// now; Enter and Esc do the same. Nothing starts until Start.
Item {
  id: consent

  property string program: ""
  property color foreground: Commons.Color.foreground
  property color background: Commons.Color.background
  property color accent: Commons.Color.accent
  property string fontFamily: Style.font.family
  readonly property color dim: Qt.rgba(foreground.r, foreground.g, foreground.b, 0.6)

  // The four things it tells you first: [icon, line, detail].
  readonly property var points: [
    ["\u{f06a9}", "It uses " + (consent.program || "the main agent's program") + ", on your account.",
     "About as much as a short chat."],
    ["\u{f036c}", "It listens the whole time, with no wake phrase.",
     "Until you say “that's all”, or press End guide. Three quiet minutes end it too."],
    ["\u{f0208}", "It can point at things on screen.",
     "It never changes a setting. You do the clicking, or press Apply on a change it offers."],
    ["\u{f0193}", "Its chat is saved with your others, under Guide.", ""]
  ]

  signal start()
  signal cancel()

  onVisibleChanged: if (visible) Qt.callLater(function() { startButton.forceActiveFocus() })

  // The page behind, dimmed and not clickable.
  Rectangle {
    anchors.fill: parent
    color: Qt.rgba(consent.background.r, consent.background.g, consent.background.b, 0.74)
    MouseArea { anchors.fill: parent }
  }

  Card {
    id: box
    objectName: "guideConsentCard"
    width: Math.min(Style.space(400), consent.width - Style.space(40))
    x: Math.round((consent.width - width) / 2)
    y: Math.round((consent.height - height) / 2)
    color: consent.background
    highlighted: true
    foreground: consent.foreground
    accent: consent.accent
    fontFamily: consent.fontFamily
    Accessible.role: Accessible.Dialog
    Accessible.name: "Talk me through it"
    Accessible.description: "A short spoken tour you can interrupt with any question. "
                            + consent.points.map(function(p) { return p[1] + (p[2] ? " " + p[2] : "") }).join(" ")
                            + " Enter starts it, Escape is not now."
    Keys.onPressed: function(e) { consent.key(e) }

    Text {
      width: parent.width
      text: "\u{f06a9}  Guide" + (consent.program ? " · " + consent.program : "")
      textFormat: Text.PlainText
      color: consent.accent
      font.family: consent.fontFamily
      font.pixelSize: Style.font.caption
    }
    Text {
      width: parent.width
      text: "Talk me through it"
      textFormat: Text.PlainText
      color: consent.foreground
      font.family: consent.fontFamily
      font.pixelSize: Style.font.title
      font.bold: true
    }
    Text {
      width: parent.width
      wrapMode: Text.WordWrap
      text: "A short spoken tour you can interrupt with any question. Before it starts:"
      textFormat: Text.PlainText
      color: consent.dim
      font.family: consent.fontFamily
      font.pixelSize: Style.font.caption
    }
    Repeater {
      model: consent.points
      Row {
        required property var modelData
        width: parent.width
        spacing: Style.space(10)
        Text {
          text: modelData[0]
          color: consent.accent
          font.family: consent.fontFamily
          font.pixelSize: Style.font.body
        }
        Column {
          width: parent.width - Style.space(24)
          Text {
            width: parent.width
            wrapMode: Text.WordWrap
            text: modelData[1]
            textFormat: Text.PlainText
            color: consent.foreground
            font.family: consent.fontFamily
            font.pixelSize: Style.font.body
          }
          Text {
            width: parent.width
            visible: text !== ""
            wrapMode: Text.WordWrap
            text: modelData[2]
            textFormat: Text.PlainText
            color: consent.dim
            font.family: consent.fontFamily
            font.pixelSize: Style.font.caption
          }
        }
      }
    }
    PanelSeparator { width: parent.width; foreground: consent.foreground }
    Item {
      width: parent.width
      height: startButton.height
      Text {
        anchors.verticalCenter: parent.verticalCenter
        text: "Enter start · Esc not now"
        textFormat: Text.PlainText
        color: consent.dim
        font.family: consent.fontFamily
        font.pixelSize: Style.font.caption
      }
      Row {
        anchors.right: parent.right
        spacing: Style.space(6)
        ActionButton {
          id: notNow
          objectName: "guideNotNow"
          text: "Not now"
          bordered: true
          foreground: consent.foreground
          fontFamily: consent.fontFamily
          onClicked: consent.cancel()
          Keys.onPressed: function(e) { consent.key(e) }
        }
        ActionButton {
          id: startButton
          objectName: "guideStart"
          text: "Start the guide"
          bordered: true
          selected: true
          foreground: consent.foreground
          fontFamily: consent.fontFamily
          onClicked: consent.start()
          Keys.onPressed: function(e) { consent.key(e) }
        }
      }
    }
  }

  function key(e) {
    if (e.key === Qt.Key_Escape) { cancel(); e.accepted = true }
    else if ((e.key === Qt.Key_Return || e.key === Qt.Key_Enter) && !notNow.activeFocus) { start(); e.accepted = true }
    else if (e.key === Qt.Key_Tab || e.key === Qt.Key_Backtab) {
      (startButton.activeFocus ? notNow : startButton).forceActiveFocus()
      e.accepted = true
    }
  }
}
