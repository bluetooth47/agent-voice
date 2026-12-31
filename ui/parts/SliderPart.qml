import QtQuick
import qs.Commons
import qs.Commons as Commons
import ".."
import "../AgentTint.js" as AgentTint
import "values.js" as Values

// `slider`: a number in a range. The number can be typed too: click it, or
// Enter on the slider, as on every other page.
Column {
  id: part

  required property var slot
  readonly property var def: slot.def
  readonly property int step: Values.whole(def.step) && def.step > 0 ? def.step : 1
  readonly property string unit: Values.plain(def.unit) !== "" ? " " + def.unit : ""
  readonly property bool number: Values.whole(slot.value)
  // What it showed when the drag or the first key began.
  property var began: null

  width: parent ? parent.width : 0
  spacing: Style.space(4)

  function type() {
    if (!slot.live) return
    entry.text = part.number ? String(slider.shown) : ""
    entry.began = slot.begin()
    entry.why = ""
    entry.visible = true
    entry.forceActiveFocus()
    entry.selectAll()
  }

  PartHead {
    slot: part.slot
    asideItem: Item {
      width: entry.visible ? entry.width : shown.implicitWidth
      height: Math.max(shown.implicitHeight, entry.visible ? entry.implicitHeight : 0)
      AppText {
        id: shown
        s: part.slot.s
        tone: hover.containsMouse ? "" : "dim"
        width: implicitWidth
        visible: !entry.visible
        font.pixelSize: Style.font.bodySmall
        font.underline: hover.containsMouse
        text: !part.number && !slider.holding && !slider.dragging ? "not chosen" : slider.dragging || slider.holding ? slider.shown + part.unit : part.slot.value + part.unit
        MouseArea {
          id: hover
          anchors.fill: parent
          anchors.margins: -Style.space(4)
          hoverEnabled: true
          enabled: part.slot.live
          cursorShape: Qt.IBeamCursor
          onClicked: part.type()
        }
      }
      TextInput {
        id: entry
        property var began: null
        property string why: ""
        visible: false
        width: Style.space(70)
        horizontalAlignment: TextInput.AlignRight
        color: part.slot.s.foreground
        selectionColor: Commons.Color.accent
        selectedTextColor: AgentTint.readableInk(selectionColor, Commons.Color.background)
        font.family: part.slot.s.fontFamily
        font.pixelSize: Style.font.bodySmall
        Accessible.role: Accessible.EditableText
        Accessible.name: part.slot.label + (part.unit !== "" ? ", in" + part.unit : "")
        onAccepted: {
          var got = Values.tidyNumber(text, slider.minimum, slider.maximum)
          if (got.why !== undefined) { why = got.why; return }
          visible = false
          slider.forceActiveFocus()
          part.slot.commit(slider.snap(got.value), began)
        }
        Keys.onEscapePressed: function(e) { visible = false; slider.forceActiveFocus(); e.accepted = true }
        onActiveFocusChanged: if (!activeFocus) visible = false
        onVisibleChanged: if (!visible) why = ""
      }
    }
  }
  AppText { s: part.slot.s; tone: "alert"; text: entry.why }
  VoiceSlider {
    id: slider
    objectName: "slider:" + part.slot.key
    width: parent.width
    enabled: part.slot.live
    opacity: part.slot.strength
    // To the watch it was built for (PartSlot keeps which).
    saveWhenGone: true
    // One that is not a number yet stands a step before the start, so that
    // every place on the slider is a choice.
    value: part.number ? part.slot.value : part.def.min - part.step
    minimum: part.def.min
    maximum: part.def.min + Math.floor((part.def.max - part.def.min) / part.step) * part.step
    stepSize: part.step
    // In the accent; the keyboard's ring is then the text colour.
    foreground: part.slot.s.accent
    accent: part.slot.s.foreground
    notched: false
    accessibleName: part.slot.label
    valueText: shown.text + (part.slot.spoken !== "" ? ". " + part.slot.spoken : "")
    // From the press of a drag, or the first of a run of keys.
    property bool dragged: false
    onDraggingChanged: {
      if (dragging) { part.began = part.slot.begin(); dragged = true }
      else Qt.callLater(function() { slider.dragged = false })
    }
    onHoldingChanged: if (holding && !dragged) part.began = part.slot.begin()
    onCommitted: function(v) { var b = part.began; part.began = null; part.slot.commit(v, b) }
    onTypeWanted: part.type()
  }
}
