import QtQuick
import qs.Commons
import qs.Commons as Commons
import "WindowSize.js" as WindowSize

// The settings window's text size, in its title row: smaller, what it is,
// larger. `compact` drops the words, for a narrow window. It only asks;
// Settings.qml changes and keeps it.
Row {
  id: control

  property int percent: 100
  property bool compact: false
  property color foreground: Commons.Color.foreground
  readonly property color dim: Qt.rgba(foreground.r, foreground.g, foreground.b, 0.6)
  property string fontFamily: Style.font.family

  signal stepped(int by)

  spacing: Style.space(compact ? 2 : 6)

  Text {
    visible: !control.compact
    anchors.verticalCenter: parent.verticalCenter
    text: "Text size"
    color: control.dim
    font.family: control.fontFamily
    font.pixelSize: Style.font.caption
  }
  // At either end the button stays, and keeps the focus, and says why it
  // does nothing.
  ActionButton {
    objectName: "textSmaller"
    readonly property bool atEnd: control.percent <= WindowSize.TEXT_MIN
    anchors.verticalCenter: parent.verticalCenter
    text: "A−"
    accessibleName: "Smaller text, now " + control.percent + "%"
    tooltipText: atEnd ? "This is the smallest" : "Smaller text (Ctrl and −)"
    opacity: atEnd ? 0.45 : 1
    bordered: true
    foreground: control.foreground
    fontFamily: control.fontFamily
    onClicked: control.stepped(-1)
  }
  Text {
    objectName: "textPercent"
    anchors.verticalCenter: parent.verticalCenter
    width: Style.space(36)
    horizontalAlignment: Text.AlignHCenter
    text: control.percent + "%"
    color: control.foreground
    font.family: control.fontFamily
    font.pixelSize: Style.font.caption
    Accessible.role: Accessible.StaticText
    Accessible.name: "Text size " + control.percent + "%"
  }
  ActionButton {
    objectName: "textLarger"
    readonly property bool atEnd: control.percent >= WindowSize.TEXT_MAX
    anchors.verticalCenter: parent.verticalCenter
    text: "A+"
    accessibleName: "Larger text, now " + control.percent + "%"
    tooltipText: atEnd ? "This is the largest" : "Larger text (Ctrl and +)"
    opacity: atEnd ? 0.45 : 1
    bordered: true
    foreground: control.foreground
    fontFamily: control.fontFamily
    onClicked: control.stepped(1)
  }
}
