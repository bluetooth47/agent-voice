import QtQuick
import qs.Commons
import qs.Commons as Commons
import qs.Ui

// The Guide's summary card (walkthrough plan W5, mockup A5): every stop of
// the tour, ticked where the Guide covered it; what Apply changed; the open
// microphone put back; where the chat is. Nothing on it changes anything.
Item {
  id: summary

  property string program: ""
  property int minutes: 0
  // [{id, label, covered}], in tour order (GuideView.summary).
  property var rows: []
  property var lines: []
  property bool chatSaved: false
  property color foreground: Commons.Color.foreground
  property color background: Commons.Color.background
  property color accent: Commons.Color.accent
  property string fontFamily: Style.font.family
  readonly property color dim: Qt.rgba(foreground.r, foreground.g, foreground.b, 0.6)
  readonly property int skipped: rows.filter(function(r) { return !r.covered }).length

  signal tour()
  signal openChat()
  signal done()

  onVisibleChanged: if (visible) Qt.callLater(function() { doneButton.forceActiveFocus() })

  Rectangle {
    anchors.fill: parent
    color: Qt.rgba(summary.background.r, summary.background.g, summary.background.b, 0.74)
    MouseArea { anchors.fill: parent }
  }

  Card {
    id: box
    objectName: "guideSummaryCard"
    width: Math.min(Style.space(460), summary.width - Style.space(40))
    x: Math.round((summary.width - width) / 2)
    y: Math.round((summary.height - height) / 2)
    color: summary.background
    highlighted: true
    foreground: summary.foreground
    accent: summary.accent
    fontFamily: summary.fontFamily
    Accessible.role: Accessible.Dialog
    Accessible.name: "That's the tour"
    Accessible.description: summary.rows.filter(function(r) { return r.covered }).length + " of "
                            + summary.rows.length + " stops covered. " + summary.lines.join(" ")
    Keys.onPressed: function(e) { summary.key(e) }

    Text {
      width: parent.width
      text: "\u{f06a9}  Guide" + (summary.program ? " · " + summary.program : "")
            + " · finished after " + Math.max(1, summary.minutes) + " min"
      textFormat: Text.PlainText
      color: summary.accent
      font.family: summary.fontFamily
      font.pixelSize: Style.font.caption
    }
    Text {
      width: parent.width
      text: summary.skipped === summary.rows.length ? "The guide ended early" : "That's the tour"
      textFormat: Text.PlainText
      color: summary.foreground
      font.family: summary.fontFamily
      font.pixelSize: Style.font.title
      font.bold: true
    }
    Text {
      width: parent.width
      wrapMode: Text.WordWrap
      text: summary.skipped === 0 ? "Every stop of the tour, said out loud:"
            : "The stops of the tour, and the " + (summary.skipped === 1 ? "one" : summary.skipped)
              + " it did not reach:"
      textFormat: Text.PlainText
      color: summary.dim
      font.family: summary.fontFamily
      font.pixelSize: Style.font.caption
    }
    Grid {
      objectName: "guideSummaryRows"
      width: parent.width
      columns: 2
      columnSpacing: Style.space(12)
      rowSpacing: Style.space(3)
      Repeater {
        model: summary.rows
        Row {
          required property var modelData
          width: (box.width - box.pad * 2 - Style.space(12)) / 2
          spacing: Style.space(6)
          Text {
            text: modelData.covered ? "✓" : "–"
            color: modelData.covered ? summary.accent : summary.dim
            font.family: summary.fontFamily
            font.pixelSize: Style.font.caption
          }
          Text {
            width: parent.width - Style.space(16)
            elide: Text.ElideRight
            text: modelData.label + (modelData.covered ? "" : "  · skipped")
            textFormat: Text.PlainText
            color: modelData.covered ? summary.foreground : summary.dim
            font.family: summary.fontFamily
            font.pixelSize: Style.font.caption
          }
        }
      }
    }
    Repeater {
      model: summary.lines
      Rectangle {
        required property var modelData
        width: parent.width
        height: line.implicitHeight + Style.space(6)
        color: "transparent"
        Rectangle { width: 2; height: parent.height; color: summary.dim }
        Text {
          id: line
          x: Style.space(10)
          y: Style.space(3)
          width: parent.width - Style.space(10)
          wrapMode: Text.WordWrap
          text: modelData
          textFormat: Text.PlainText
          color: summary.foreground
          font.family: summary.fontFamily
          font.pixelSize: Style.font.caption
        }
      }
    }
    PanelSeparator { width: parent.width; foreground: summary.foreground }
    Item {
      width: parent.width
      height: doneButton.height
      TextLink {
        id: tourLink
        objectName: "guideSummaryTour"
        anchors.verticalCenter: parent.verticalCenter
        text: "Take the click-through tour"
        foreground: summary.foreground
        accent: summary.accent
        onActivated: summary.tour()
      }
      Row {
        anchors.right: parent.right
        spacing: Style.space(6)
        ActionButton {
          id: chatButton
          objectName: "guideSummaryChat"
          visible: summary.chatSaved
          text: "Open this chat"
          bordered: true
          foreground: summary.foreground
          fontFamily: summary.fontFamily
          onClicked: summary.openChat()
          Keys.onPressed: function(e) { summary.key(e) }
        }
        ActionButton {
          id: doneButton
          objectName: "guideSummaryDone"
          text: "Done"
          bordered: true
          selected: true
          foreground: summary.foreground
          fontFamily: summary.fontFamily
          onClicked: summary.done()
          Keys.onPressed: function(e) { summary.key(e) }
        }
      }
    }
  }

  function key(e) {
    if (e.key === Qt.Key_Escape) { done(); e.accepted = true }
    else if (e.key === Qt.Key_Tab || e.key === Qt.Key_Backtab) {
      var chain = [doneButton].concat(chatButton.visible ? [chatButton] : []).concat([tourLink])
      var at = -1
      for (var i = 0; i < chain.length; i++) if (chain[i].activeFocus) at = i
      var step = e.key === Qt.Key_Backtab || (e.modifiers & Qt.ShiftModifier) ? -1 : 1
      chain[(at + step + chain.length) % chain.length].forceActiveFocus()
      e.accepted = true
    }
  }
}
