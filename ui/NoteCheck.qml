import QtQuick
import qs.Commons
import qs.Commons as Commons

// One box of the notes grid: whether an agent reads a note, as the daemon
// last said, never as somebody hoped. A box that cannot be changed stays
// reachable and says why when pressed (`reason`); `waiting` shows that a
// change is being made and nothing has answered yet.
Item {
  id: cell

  property bool checked: false
  property bool waiting: false
  property string reason: ""
  property string accessibleName: ""
  property color foreground: Commons.Color.foreground
  property color accent: Commons.Color.accent
  property string fontFamily: Style.font.family

  signal toggled()
  signal refused(string why)
  signal step(int dx, int dy)

  implicitHeight: Style.space(34)

  function press() {
    if (reason !== "") refused(reason)
    else toggled()
  }

  activeFocusOnTab: visible
  Accessible.role: Accessible.CheckBox
  Accessible.name: accessibleName
  Accessible.description: reason
  Accessible.checkable: true
  Accessible.checked: checked
  Accessible.focusable: true
  Accessible.onToggleAction: cell.press()
  Accessible.onPressAction: cell.press()
  Keys.onSpacePressed: cell.press()
  Keys.onReturnPressed: cell.press()
  Keys.onEnterPressed: cell.press()
  Keys.onLeftPressed: cell.step(-1, 0)
  Keys.onRightPressed: cell.step(1, 0)
  Keys.onUpPressed: cell.step(0, -1)
  Keys.onDownPressed: cell.step(0, 1)

  Rectangle {
    anchors.centerIn: parent
    width: Style.space(20)
    height: width
    radius: Style.cornerRadius
    color: cell.checked ? Qt.rgba(cell.accent.r, cell.accent.g, cell.accent.b, 0.18) : "transparent"
    border.width: cell.activeFocus ? 2 : 1
    border.color: cell.activeFocus || cell.checked ? cell.accent
                  : Qt.rgba(cell.foreground.r, cell.foreground.g, cell.foreground.b, 0.35)
    opacity: cell.reason !== "" && !cell.activeFocus ? 0.5 : 1
    Text {
      anchors.centerIn: parent
      text: cell.waiting ? "…" : cell.checked ? "✓" : ""
      textFormat: Text.PlainText
      color: cell.foreground
      font.family: cell.fontFamily
      font.pixelSize: Style.font.body
    }
  }
  MouseArea {
    anchors.fill: parent
    cursorShape: cell.reason !== "" ? Qt.ArrowCursor : Qt.PointingHandCursor
    onClicked: { cell.forceActiveFocus(); cell.press() }
  }
}
