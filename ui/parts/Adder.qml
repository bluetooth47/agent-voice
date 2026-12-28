import QtQuick
import qs.Commons
import qs.Ui
import ".."

// "+ Add a site", and once pressed a line to type it in. What was typed comes
// back when it was refused, to be put right.
Column {
  id: adder

  required property var slot
  property string label: ""
  property string hint: ""
  property string okText: "Add"
  property bool open: false
  // Why there is nothing to add now, said in the button's place.
  property string fullWhy: ""
  // Typed text to { value } or { why }.
  property var check: function(t) { return { value: t } }
  property var began: null
  property string why: ""
  property string last: ""
  // Another button that opens it, in place of its own.
  property Item opens: null
  readonly property Item button: opens !== null ? opens : opener
  readonly property string about: slot.label !== "" ? ": " + slot.label : ""
  signal sent(var value, var began)

  width: parent ? parent.width : 0
  visible: opens === null || open
  spacing: Style.space(4)

  function begin(text) {
    began = slot.begin()
    box.text = text
    why = ""
    open = true
    box.forceActiveFocus()
  }
  function giveBack() { Qt.callLater(function() { if (adder.button.visible) adder.button.forceActiveFocus() }) }
  function cancel() { open = false; why = ""; last = ""; giveBack() }
  function send() {
    var got = check(box.text)
    if (got.why !== undefined) { why = got.why; box.forceActiveFocus(); return }
    last = box.text
    open = false
    giveBack()
    var b = began
    began = null
    sent(got.value, b)
  }
  readonly property bool refused: slot.refused
  onRefusedChanged: if (refused && last !== "" && !open) { began = slot.begin(); box.text = last; last = ""; open = true }

  ActionButton {
    id: opener
    objectName: "add:" + adder.slot.key
    visible: !adder.open && adder.fullWhy === "" && adder.opens === null && !adder.slot.board.faded
    enabled: adder.slot.live
    width: Math.min(implicitWidth, parent.width)
    text: "+ " + adder.label
    accessibleName: adder.label + adder.about
    bordered: true
    foreground: adder.slot.s.foreground
    accent: adder.slot.s.accent
    fontFamily: adder.slot.s.fontFamily
    onClicked: adder.begin("")
  }
  AppText { s: adder.slot.s; tone: "dim"; text: adder.open ? "" : adder.fullWhy }
  Flow {
    id: line
    visible: adder.open
    width: parent.width
    spacing: Style.space(6)
    TextField {
      id: box
      objectName: "typed:" + adder.slot.key
      width: Math.max(Math.min(Style.space(160), line.width), line.width - ok.width - no.width - line.spacing * 2)
      enabled: adder.slot.live
      placeholderText: adder.hint
      maximumLength: 2000
      foreground: adder.slot.s.foreground
      accent: adder.slot.s.accent
      font.family: adder.slot.s.fontFamily
      font.pixelSize: Style.font.bodySmall
      Accessible.name: adder.label + adder.about
      Accessible.description: adder.why
      onTextEdited: adder.why = ""
      onAccepted: adder.send()
      Keys.onEscapePressed: function(e) { adder.cancel(); e.accepted = true }
    }
    ActionButton {
      id: ok
      objectName: "ok:" + adder.slot.key
      text: adder.okText
      accessibleName: adder.okText + adder.about
      bordered: true
      selected: true
      enabled: adder.slot.live
      foreground: adder.slot.s.foreground
      accent: adder.slot.s.accent
      fontFamily: adder.slot.s.fontFamily
      onClicked: adder.send()
    }
    ActionButton {
      id: no
      text: "Cancel"
      accessibleName: "Cancel" + adder.about
      bordered: true
      foreground: adder.slot.s.foreground
      accent: adder.slot.s.accent
      fontFamily: adder.slot.s.fontFamily
      onClicked: adder.cancel()
    }
  }
  AppText { objectName: "why:" + adder.slot.key; s: adder.slot.s; tone: "alert"; text: adder.open ? adder.why : "" }
}
