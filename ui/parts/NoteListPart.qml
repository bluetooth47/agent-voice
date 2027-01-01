import QtQuick
import qs.Commons
import ".."
import "values.js" as Values

// `note-list`: ticking notes. A tick is for that one note: its id carries when
// it was made, so one deleted and made again starts unticked.
Column {
  id: part

  required property var slot
  readonly property var ticked: slot.fits ? Values.list(slot.value) : []
  readonly property var notes: slot.board.sourceOf(slot.key)
  // Ticked before and not there now: shown, so it can be taken off.
  readonly property var gone: ticked.filter(function(id) { return !notes.some(function(n) { return n.id === id }) })
  readonly property var ids: notes.map(function(n) { return n.id }).concat(gone)
  property bool all: false
  readonly property int few: 8
  // The first ones and the ticked ones; one unticked here stays in sight.
  property var seen: ({})
  readonly property var shown: ids.filter(function(id, i) { return all || i < few || ticked.indexOf(id) >= 0 || seen[id] === true })
  // By text, so a report that says the same builds no row again.
  readonly property string stamp: JSON.stringify(shown)

  function flip(id) {
    var kept = Object.assign({}, seen)
    kept[id] = true
    seen = kept
    slot.commit(ticked.indexOf(id) >= 0 ? ticked.filter(function(x) { return x !== id }) : ticked.concat([id]), null)
  }

  width: parent ? parent.width : 0
  spacing: Style.space(6)

  PartHead { slot: part.slot; aside: (part.ticked.length - part.gone.length) + " of " + part.notes.length }
  AppText { s: part.slot.s; tone: "dim"; text: part.ids.length > 0 ? "" : part.slot.board.starting ? "Your notes show here to be ticked once it is approved." : "There are no communal notes yet." }
  Column {
    width: parent.width
    spacing: Style.space(4)
    Repeater {
      model: JSON.parse(part.stamp)
      delegate: Rectangle {
        id: tick
        required property string modelData
        readonly property var about: part.notes.filter(function(n) { return n.id === modelData })[0] || null
        readonly property bool on: part.ticked.indexOf(modelData) >= 0
        readonly property string name: about !== null ? about.label : modelData.split("@")[0]
        readonly property string more: about !== null ? Values.plain(about.note) : "not there now"
        objectName: "note:" + part.slot.key + ":" + modelData
        width: parent.width
        height: Math.max(words.height, mark.height) + Style.space(8)
        radius: Style.cornerRadius
        enabled: part.slot.live
        opacity: part.slot.strength
        color: "transparent"
        border.width: 1
        border.color: activeFocus ? part.slot.s.accent : Qt.rgba(part.slot.s.foreground.r, part.slot.s.foreground.g, part.slot.s.foreground.b, 0.13)
        activeFocusOnTab: visible && enabled
        Accessible.role: Accessible.CheckBox
        Accessible.name: part.slot.label + ": " + name
        Accessible.description: more
        Accessible.checkable: true
        Accessible.checked: on
        Accessible.focusable: true
        Accessible.onToggleAction: part.flip(modelData)
        Accessible.onPressAction: part.flip(modelData)
        Keys.onSpacePressed: function(e) { if (!e.isAutoRepeat) part.flip(modelData) }
        Keys.onReturnPressed: function(e) { if (!e.isAutoRepeat) part.flip(modelData) }
        Keys.onEnterPressed: function(e) { if (!e.isAutoRepeat) part.flip(modelData) }
        Rectangle {
          id: mark
          x: Style.space(8)
          anchors.verticalCenter: parent.verticalCenter
          width: Style.space(16)
          height: width
          radius: Style.cornerRadius > 0 ? Style.space(3) : 0
          color: tick.on ? Qt.rgba(part.slot.s.accent.r, part.slot.s.accent.g, part.slot.s.accent.b, 0.13) : "transparent"
          border.width: 1
          border.color: tick.on ? part.slot.s.accent : part.slot.s.dim
          AppText { s: part.slot.s; anchors.centerIn: parent; width: implicitWidth; color: part.slot.s.accent; font.bold: true; text: tick.on ? "✓" : "" }
        }
        Flow {
          id: words
          x: mark.x + mark.width + Style.space(8)
          width: parent.width - x - Style.space(8)
          anchors.verticalCenter: parent.verticalCenter
          spacing: Style.space(8)
          AppText { id: called; s: part.slot.s; width: Math.min(implicitWidth, parent.width); font.pixelSize: Style.font.body; wrapMode: Text.WrapAnywhere; text: tick.name }
          AppText { s: part.slot.s; tone: "dim"; width: Math.min(implicitWidth, parent.width); height: called.lineCount === 1 ? called.implicitHeight : implicitHeight; verticalAlignment: Text.AlignVCenter; text: tick.more }
        }
        MouseArea {
          anchors.fill: parent
          cursorShape: Qt.PointingHandCursor
          onClicked: { tick.forceActiveFocus(); part.flip(tick.modelData) }
        }
      }
    }
  }
  TextLink {
    visible: part.all ? part.ids.length > part.few : part.shown.length < part.ids.length
    text: part.all ? "Show fewer" : "Show all " + part.ids.length
    accessibleName: text + " notes"
    foreground: part.slot.s.foreground
    accent: part.slot.s.accent
    onActivated: part.all = !part.all
  }
}
