import QtQuick
import qs.Commons

// Something that goes away once it was answered, without the page moving up
// under the pointer: while the pointer is on it, its room is kept and `words`
// say what came of it. It closes when the pointer leaves, or at once when the
// pointer was not there (the keyboard).
//
//   StayPut { s: page.s; showing: waits; words: "Approved."; Card { ... } }
Item {
  id: stay

  required property var s
  // Whether there is still something to answer.
  property bool showing: false
  property string words: ""
  default property alias content: held.data

  readonly property bool lingering: !showing && kept > 0 && words !== ""
  property real kept: 0

  width: parent ? parent.width : 0
  height: showing ? natural : lingering ? kept : 0
  visible: showing || lingering
  readonly property real natural: held.childrenRect.height
  onNaturalChanged: if (showing && natural > 0) kept = natural
  onShowingChanged: if (!showing && !hover.hovered) kept = 0

  HoverHandler { id: hover; onHoveredChanged: if (!hovered && !stay.showing) stay.kept = 0 }

  Item { id: held; width: parent.width; visible: stay.showing }
  Rectangle {
    anchors.fill: parent
    visible: stay.lingering
    radius: Style.cornerRadius
    color: Qt.rgba(stay.s.foreground.r, stay.s.foreground.g, stay.s.foreground.b, 0.035)
    border.width: 1
    border.color: Qt.rgba(stay.s.foreground.r, stay.s.foreground.g, stay.s.foreground.b, 0.11)
    // Nothing under it is reached by a second press.
    MouseArea { anchors.fill: parent }
    AppText {
      s: stay.s
      anchors.centerIn: parent
      width: Math.min(implicitWidth, parent.width - Style.space(30))
      horizontalAlignment: Text.AlignHCenter
      font.pixelSize: Style.font.body
      text: stay.words
      Accessible.role: Accessible.StaticText
      Accessible.name: text
    }
  }
}
