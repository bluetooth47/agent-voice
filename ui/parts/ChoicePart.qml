import QtQuick
import qs.Commons
import ".."
import "values.js" as Values

// `choice`: one of a few, all on screen. Chips; where the longest would be cut
// off, a list with every word of it, because one of these can be a rule.
Column {
  id: part

  required property var slot
  readonly property var options: Values.list(slot.def.options)
  readonly property string chosen: Values.plain(slot.value)
  readonly property bool tight: longest.width + Style.spacing.controlPaddingX * 2 + Style.space(6) > width

  width: parent ? parent.width : 0
  spacing: Style.space(6)

  PartHead { slot: part.slot }
  TextMetrics {
    id: longest
    font.family: part.slot.s.fontFamily
    font.pixelSize: Style.font.body
    font.bold: true
    text: part.options.reduce(function(a, o) { return o.label.length > a.length ? o.label : a }, "")
  }
  SegmentedChoice {
    id: chips
    objectName: "choice:" + part.slot.key
    visible: !part.tight
    width: parent.width
    wrap: true
    tinted: true
    enabled: part.slot.live
    opacity: part.slot.strength
    options: part.options.map(function(o) { return { value: o.id, label: o.label } })
    value: part.chosen
    accessibleName: part.slot.label
    foreground: part.slot.s.foreground
    accent: part.slot.s.accent
    fontFamily: part.slot.s.fontFamily
    // Its own hold is over at once: the value it is given is what was picked.
    onCommitted: function(v) { part.slot.commit(v, null) }
  }
  Column {
    id: rows
    objectName: "rows:" + part.slot.key
    visible: part.tight
    enabled: part.slot.live
    opacity: part.slot.strength
    width: parent.width
    spacing: Style.space(4)
    property int cursor: 0
    activeFocusOnTab: visible && enabled
    Accessible.role: Accessible.Grouping
    Accessible.name: part.slot.label
    Accessible.description: (activeFocus && part.options[cursor] ? part.options[cursor].label + (part.options[cursor].id === part.chosen ? ", chosen. " : ", not chosen. ") : "") + "Chosen: " + (part.options.filter(function(o) { return o.id === part.chosen }).map(function(o) { return o.label })[0] || "nothing")
    Accessible.focusable: true
    onActiveFocusChanged: if (activeFocus) cursor = Math.max(0, part.options.findIndex(function(o) { return o.id === part.chosen }))
    Keys.onUpPressed: cursor = Math.max(0, cursor - 1)
    Keys.onDownPressed: cursor = Math.min(part.options.length - 1, cursor + 1)
    Keys.onSpacePressed: part.slot.commit(part.options[cursor].id, null)
    Keys.onReturnPressed: part.slot.commit(part.options[cursor].id, null)
    Keys.onEnterPressed: part.slot.commit(part.options[cursor].id, null)
    Repeater {
      model: part.options
      delegate: Rectangle {
        id: one
        required property var modelData
        required property int index
        readonly property bool on: modelData.id === part.chosen
        width: rows.width
        height: words.implicitHeight + Style.space(10)
        radius: Style.cornerRadius
        color: on ? Qt.rgba(part.slot.s.accent.r, part.slot.s.accent.g, part.slot.s.accent.b, 0.16) : "transparent"
        border.width: 1
        border.color: rows.activeFocus && rows.cursor === index ? part.slot.s.accent
                      : Qt.rgba(part.slot.s.foreground.r, part.slot.s.foreground.g, part.slot.s.foreground.b, on ? 0.45 : 0.18)
        AppText {
          id: words
          s: part.slot.s
          x: Style.space(8)
          y: Style.space(5)
          width: parent.width - x * 2
          font.bold: one.on
          text: (one.on ? "● " : "○ ") + one.modelData.label
        }
        MouseArea {
          anchors.fill: parent
          cursorShape: Qt.PointingHandCursor
          onClicked: { rows.forceActiveFocus(); rows.cursor = one.index; part.slot.commit(one.modelData.id, null) }
        }
      }
    }
  }
}
