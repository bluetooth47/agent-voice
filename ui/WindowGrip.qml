import QtQuick
import qs.Commons
import qs.Commons as Commons

// The corner the settings window is resized by: dragged, or focused with Tab
// and moved with the arrow keys (Shift for small steps).
//
// It changes nothing itself. A drag says how far the pointer has gone from
// where it was pressed, in the pixels of `frame` -- the window, not the
// scaled-up scene this is drawn in -- and the overlay works out the size.
Item {
  id: grip

  property Item frame: null
  // What is said beside it while it moves: "1100 × 760".
  property string sizeText: ""
  property color foreground: Commons.Color.foreground
  property color accent: Commons.Color.accent
  property color background: Commons.Color.popups.background
  property string fontFamily: Style.font.family
  readonly property alias dragging: area.pressed

  signal started()
  signal moved(real dx, real dy)
  signal ended()
  signal nudged(int dx, int dy)

  implicitWidth: Style.space(20)
  implicitHeight: Style.space(20)
  activeFocusOnTab: true
  Accessible.role: Accessible.Grip
  Accessible.name: "Window size, " + sizeText
  Accessible.description: "Drag, or use the arrow keys, to resize the settings window. Shift makes smaller steps."
  Accessible.focusable: true

  Keys.onPressed: function(e) {
    if (e.modifiers & (Qt.ControlModifier | Qt.AltModifier | Qt.MetaModifier)) return
    var by = (e.modifiers & Qt.ShiftModifier) ? 10 : 50
    if (e.key === Qt.Key_Right) nudged(by, 0)
    else if (e.key === Qt.Key_Left) nudged(-by, 0)
    else if (e.key === Qt.Key_Down) nudged(0, by)
    else if (e.key === Qt.Key_Up) nudged(0, -by)
    else return
    e.accepted = true
  }

  Item {
    anchors.fill: parent
    clip: true
    Repeater {
      model: 3
      Rectangle {
        required property int index
        readonly property real off: Style.space(6) * (index + 1)
        // A line across the corner, `off` in from it.
        width: off * 1.5
        height: Math.max(1, Style.space(2))
        x: grip.width - off / 2 - width / 2
        y: grip.height - off / 2 - height / 2
        rotation: -45
        antialiasing: true
        color: grip.accent
        opacity: area.containsMouse || area.pressed || grip.activeFocus ? 1 : 0.55
      }
    }
  }
  Rectangle {
    anchors.fill: parent
    visible: grip.activeFocus
    color: "transparent"
    radius: Style.cornerRadius
    border.width: 1
    border.color: grip.accent
  }
  Rectangle {
    visible: area.pressed || grip.activeFocus
    anchors.right: parent.left
    anchors.bottom: parent.bottom
    width: said.implicitWidth + Style.space(12)
    height: said.implicitHeight + Style.space(6)
    radius: Style.cornerRadius
    color: Commons.Color.tooltip.background
    border.width: 1
    border.color: Commons.Color.tooltip.border
    Text {
      id: said
      anchors.centerIn: parent
      text: grip.sizeText
      textFormat: Text.PlainText
      color: Commons.Color.tooltip.text
      font.family: grip.fontFamily
      font.pixelSize: Style.font.caption
    }
  }

  MouseArea {
    id: area
    property point from: Qt.point(0, 0)
    anchors.fill: parent
    hoverEnabled: true
    preventStealing: true
    cursorShape: Qt.SizeFDiagCursor
    onPressed: function(mouse) {
      area.from = area.mapToItem(grip.frame, mouse.x, mouse.y)
      grip.started()
    }
    onPositionChanged: function(mouse) {
      if (!pressed) return
      var p = area.mapToItem(grip.frame, mouse.x, mouse.y)
      grip.moved(p.x - area.from.x, p.y - area.from.y)
    }
    onReleased: grip.ended()
    onCanceled: grip.ended()
  }
  Tip {
    tipText: "Drag to resize"
    shown: area.containsMouse && !area.pressed
    fontFamily: grip.fontFamily
  }
}
