import QtQuick
import qs.Commons
import ".."

// One entry of a list in its own frame: the words, whole however long, and on
// the right a button or a dim word. `fixed` is one this page does not change.
Rectangle {
  id: entry

  required property var slot
  property string words: ""
  property string aside: ""
  property string action: ""
  property string actionName: action + " " + words
  property bool fixed: false
  readonly property Item button: act
  signal acted()
  signal focusTaken()

  width: parent ? parent.width : 0
  height: Math.max(text.implicitHeight, right.height) + Style.space(8)
  radius: Style.cornerRadius
  color: "transparent"
  border.width: 1
  border.color: Qt.rgba(slot.s.foreground.r, slot.s.foreground.g, slot.s.foreground.b, fixed ? 0.1 : 0.2)

  AppText {
    id: text
    s: entry.slot.s
    tone: entry.fixed ? "dim" : ""
    x: Style.space(8)
    anchors.verticalCenter: parent.verticalCenter
    width: right.x - x - Style.space(8)
    font.pixelSize: Style.font.bodySmall
    wrapMode: Text.WrapAnywhere
    text: entry.words
  }
  Item {
    id: right
    width: Math.max(act.visible ? act.width : 0, side.visible ? side.width : 0)
    height: Math.max(act.visible ? act.height : 0, side.visible ? side.implicitHeight : 0)
    x: parent.width - width - Style.space(entry.fixed ? 8 : 4)
    anchors.verticalCenter: parent.verticalCenter
    AppText { id: side; s: entry.slot.s; tone: "dim"; width: Math.min(implicitWidth, entry.width * 0.45); text: entry.aside }
    ActionButton {
      id: act
      visible: entry.action !== "" && !entry.slot.board.faded
      enabled: entry.slot.live
      text: entry.action
      accessibleName: entry.actionName
      bordered: true
      fontSize: Style.font.caption
      verticalPadding: Style.space(3)
      horizontalPadding: Style.space(7)
      foreground: entry.slot.s.foreground
      accent: entry.slot.s.accent
      fontFamily: entry.slot.s.fontFamily
      onActiveFocusChanged: if (activeFocus) entry.focusTaken()
      onClicked: entry.acted()
    }
  }
}
