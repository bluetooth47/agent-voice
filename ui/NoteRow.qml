import QtQuick
import qs.Commons
import qs.Commons as Commons
import qs.Ui

// One note in an agent's list: its name, its first line and who else has it.
// Tab reaches it, Enter or Space opens it. Buttons for it are its children,
// drawn under the words.
Rectangle {
  id: row

  property string name: ""
  property string firstLine: ""
  property string sharing: ""             // "" for a note only this agent reads
  property string warning: ""
  property bool current: false
  property color foreground: Commons.Color.foreground
  property color accent: Commons.Color.accent
  property string fontFamily: Style.font.family
  readonly property color dim: Qt.rgba(foreground.r, foreground.g, foreground.b, 0.6)
  default property alias buttons: actions.data

  signal opened()

  implicitHeight: body.implicitHeight + Style.space(10)
  height: implicitHeight
  radius: Style.cornerRadius
  color: current ? Qt.rgba(accent.r, accent.g, accent.b, 0.1) : "transparent"
  border.width: 1
  border.color: current || face.activeFocus ? accent : Qt.rgba(foreground.r, foreground.g, foreground.b, 0.18)

  Column {
    id: body
    x: Style.space(8)
    y: Style.space(5)
    width: parent.width - Style.space(16)
    spacing: Style.space(3)

    Item {
      id: face
      width: parent.width
      height: words.implicitHeight
      activeFocusOnTab: true
      Accessible.role: Accessible.Button
      Accessible.name: "Open " + row.name
      Accessible.description: [row.firstLine, row.sharing, row.warning].filter(function(t) { return t !== "" }).join(". ")
      Accessible.focusable: true
      Accessible.onPressAction: row.opened()
      Keys.onReturnPressed: row.opened()
      Keys.onEnterPressed: row.opened()
      Keys.onSpacePressed: row.opened()

      Column {
        id: words
        width: parent.width
        spacing: Style.space(1)
        Text {
          width: parent.width
          text: row.name
          textFormat: Text.PlainText
          elide: Text.ElideRight
          color: row.foreground
          font.family: row.fontFamily
          font.pixelSize: Style.font.bodySmall
          font.bold: true
          font.underline: face.activeFocus
        }
        Text {
          width: parent.width
          visible: text !== ""
          text: row.firstLine
          textFormat: Text.PlainText
          elide: Text.ElideRight
          color: row.dim
          font.family: row.fontFamily
          font.pixelSize: Style.font.caption
        }
        Text {
          width: parent.width
          visible: text !== ""
          text: row.sharing
          textFormat: Text.PlainText
          wrapMode: Text.Wrap
          color: row.accent
          font.family: row.fontFamily
          font.pixelSize: Style.font.caption
        }
        Text {
          width: parent.width
          visible: text !== ""
          text: row.warning
          textFormat: Text.PlainText
          wrapMode: Text.Wrap
          color: Commons.Color.urgent
          font.family: row.fontFamily
          font.pixelSize: Style.font.caption
        }
      }
      MouseArea {
        anchors.fill: parent
        cursorShape: Qt.PointingHandCursor
        onClicked: row.opened()
      }
    }
    Flow {
      id: actions
      width: parent.width
      spacing: Style.space(6)
    }
  }
}
