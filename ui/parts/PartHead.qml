import QtQuick
import qs.Commons
import ".."

// What a setting is: its label, whether it is held to it, a short word on the
// right, and the one line that explains it.
Column {
  id: head

  required property var slot
  property string aside: ""
  property string help: slot.help
  property string label: slot.label
  property alias asideItem: right.data
  readonly property var s: slot.s

  width: parent ? parent.width : 0
  spacing: Style.space(3)

  Item {
    width: parent.width
    height: Math.max(words.implicitHeight, right.height)
    Flow {
      id: words
      width: parent.width - (right.width > 0 ? right.width + Style.space(8) : 0)
      anchors.verticalCenter: parent.verticalCenter
      spacing: Style.space(6)
      AppText {
        s: head.s
        width: Math.min(implicitWidth, parent.width)
        height: Math.max(implicitHeight, tag.visible ? tag.implicitHeight : 0)
        verticalAlignment: Text.AlignVCenter
        font.pixelSize: Style.font.bodySmall
        font.bold: true
        text: head.label
      }
      Pill {
        id: tag
        objectName: "tag:" + head.slot.key
        text: head.slot.tag
        tone: head.slot.tagTone
        tooltip: head.slot.tagTip
        width: Math.min(implicitWidth, parent.width)
        foreground: head.s.foreground
        accent: head.s.accent
        urgent: head.s.urgent
        fontFamily: head.s.fontFamily
      }
      // Only when it takes a while: most saves are over before it is read.
      AppText {
        id: saving
        property bool slow: false
        readonly property bool waiting: head.slot.waiting
        onWaitingChanged: { slow = false; if (waiting) tardy.restart(); else tardy.stop() }
        Timer { id: tardy; interval: 500; onTriggered: saving.slow = true }
        s: head.s
        tone: "dim"
        width: implicitWidth
        height: Math.max(implicitHeight, tag.visible ? tag.implicitHeight : 0)
        verticalAlignment: Text.AlignVCenter
        text: slow ? "saving…" : ""
      }
    }
    Item {
      id: right
      anchors.right: parent.right
      anchors.verticalCenter: parent.verticalCenter
      width: childrenRect.width
      height: childrenRect.height
      AppText { s: head.s; tone: "dim"; font.pixelSize: Style.font.bodySmall; width: implicitWidth; text: head.aside }
    }
  }
  AppText { s: head.s; tone: "dim"; text: head.help }
}
