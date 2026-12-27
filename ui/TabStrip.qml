import QtQuick
import qs.Commons
import qs.Commons as Commons
import qs.Ui

// Tabs across the top of a page: `options` is [{ id, label }], `current` an
// id. Wraps onto a second line at a narrow width rather than running off the
// edge, which Omarchy's ButtonGroup (one Row) would.
//
// Keyboard: one Tab stop; Left/Right (or h/l) move and pick, the way the
// sidebar's Up/Down do.
FocusScope {
  id: strip

  property var options: []
  property string current: ""
  // What a screen reader calls it (master plan M29).
  property string accessibleName: ""
  property color foreground: Commons.Color.foreground
  property color accent: Commons.Color.accent
  property string fontFamily: Style.font.family
  // Tabs standing on a line, the chosen one marked under its name, for a
  // page whose body is the tab (the Agents page). Off, they are buttons.
  property bool lined: false
  // The number that opens each, after its name, when the page answers them.
  property bool numbered: false

  signal picked(string id)

  activeFocusOnTab: true
  Accessible.role: Accessible.PageTabList
  Accessible.name: accessibleName !== "" ? accessibleName : "Tabs"
  Accessible.description: {
    for (var i = 0; i < options.length; i++) if (options[i].id === current) return "Open: " + options[i].label
    return ""
  }
  Accessible.focusable: true
  implicitHeight: flow.implicitHeight
  width: parent ? parent.width : 300

  function step(d) {
    if (options.length === 0) return
    var i = 0
    for (var k = 0; k < options.length; k++) if (options[k].id === current) i = k
    i = Math.max(0, Math.min(options.length - 1, i + d))
    picked(options[i].id)
  }
  Keys.onLeftPressed: step(-1)
  Keys.onRightPressed: step(1)
  Keys.onPressed: function(e) {
    if (e.key === Qt.Key_H) { step(-1); e.accepted = true }
    else if (e.key === Qt.Key_L) { step(1); e.accepted = true }
  }

  Rectangle {
    visible: strip.lined
    anchors.bottom: parent.bottom
    width: parent.width
    height: 1
    color: Qt.rgba(strip.foreground.r, strip.foreground.g, strip.foreground.b, 0.18)
  }

  Flow {
    id: flow
    width: parent.width
    spacing: strip.lined ? Style.space(2) : Style.space(6)

    Repeater {
      model: strip.lined ? strip.options : []

      Rectangle {
        id: lineTab
        required property var modelData
        required property int index
        readonly property bool chosen: modelData.id === strip.current
        Accessible.role: Accessible.PageTab
        Accessible.name: modelData.label
        Accessible.selected: chosen
        Accessible.onPressAction: strip.picked(modelData.id)
        width: tabWords.implicitWidth + Style.space(20)
        height: tabWords.implicitHeight + Style.space(12)
        color: chosen ? Qt.rgba(strip.foreground.r, strip.foreground.g, strip.foreground.b, 0.06)
               : tabArea.containsMouse ? Qt.rgba(strip.foreground.r, strip.foreground.g, strip.foreground.b, 0.04)
               : "transparent"
        // The focus ring sits on the chosen tab while the strip has focus.
        border.width: chosen && strip.activeFocus ? 1 : 0
        border.color: strip.accent
        Rectangle {
          visible: lineTab.chosen
          anchors.bottom: parent.bottom
          width: parent.width
          height: Math.max(2, Style.space(2))
          color: strip.accent
        }
        Row {
          id: tabWords
          anchors.centerIn: parent
          spacing: Style.space(6)
          Text {
            text: lineTab.modelData.label
            textFormat: Text.PlainText
            color: strip.foreground
            opacity: lineTab.chosen || tabArea.containsMouse ? 1 : 0.7
            font.family: strip.fontFamily
            font.pixelSize: Style.font.body
          }
          Text {
            visible: strip.numbered
            anchors.verticalCenter: parent.verticalCenter
            text: String(lineTab.index + 1)
            color: strip.foreground
            opacity: 0.5
            font.family: strip.fontFamily
            font.pixelSize: Style.font.caption
          }
        }
        MouseArea {
          id: tabArea
          anchors.fill: parent
          hoverEnabled: true
          cursorShape: Qt.PointingHandCursor
          onClicked: { strip.forceActiveFocus(); strip.picked(lineTab.modelData.id) }
        }
      }
    }

    Repeater {
      model: strip.lined ? [] : strip.options

      Button {
        required property var modelData
        text: modelData.label
        selected: modelData.id === strip.current
        // The focus ring sits on the chosen tab while the strip has focus.
        hasCursor: strip.activeFocus && modelData.id === strip.current
        bordered: true
        foreground: strip.foreground
        fontFamily: strip.fontFamily
        onClicked: { strip.forceActiveFocus(); strip.picked(modelData.id) }
      }
    }
  }
}
