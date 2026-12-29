import QtQuick
import qs.Commons
import ".."

// `switch`: on or off. A saved value that is neither shows both, chosen
// neither, so that "off" is never what an unknown one looks like.
Column {
  id: part

  required property var slot

  width: parent ? parent.width : 0
  spacing: Style.space(6)

  SidePart {
    slot: part.slot
    FocusSwitch {
      objectName: "switch:" + part.slot.key
      visible: part.slot.fits
      enabled: part.slot.live
      opacity: part.slot.strength
      checked: part.slot.value === true
      tinted: true
      trackHeight: Style.space(18)
      cursorPad: Style.space(3)
      foreground: part.slot.s.foreground
      accent: part.slot.s.accent
      accessibleName: part.slot.label
      Accessible.description: part.slot.spoken
      onToggled: part.slot.commit(!checked, null)
    }
  }
  SegmentedChoice {
    visible: !part.slot.fits
    enabled: part.slot.live
    opacity: part.slot.strength
    width: parent.width
    wrap: true
    tinted: true
    options: [{ value: "on", label: "On" }, { value: "off", label: "Off" }]
    value: ""
    accessibleName: part.slot.label
    foreground: part.slot.s.foreground
    accent: part.slot.s.accent
    fontFamily: part.slot.s.fontFamily
    onCommitted: function(v) { part.slot.commit(v === "on", null) }
  }
}
