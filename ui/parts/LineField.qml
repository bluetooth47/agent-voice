import QtQuick
import qs.Commons
import qs.Ui
import ".."

// One line to type in, for a setting that is saved as it stands: Enter or
// leaving it sends it, Escape puts back what is saved. `check` answers
// { value } or { why }.
Column {
  id: field

  required property var slot
  property string saved: ""
  property string hint: ""
  property string accessibleName: slot.label
  property real fieldWidth: width
  property var check: function(t) { return { value: t } }
  property bool touched: false
  property var began: null
  property string why: ""
  readonly property bool typing: box.activeFocus
  // Under the box, or drawn by the part when it has more than one.
  property bool saysWhy: true
  signal sent(var value, var began)

  spacing: Style.space(4)
  onSavedChanged: if (!touched) box.text = saved
  Component.onCompleted: box.text = saved

  function back() { touched = false; why = ""; box.text = saved }
  function send() {
    if (!touched) return
    var got = check(box.text)
    if (got.why !== undefined) { why = got.why; return }
    var b = began
    touched = false
    why = ""
    began = null
    sent(got.value, b)
    box.text = saved
  }
  function step(by) { box.text = String(by); touched = true }

  TextField {
    id: box
    objectName: "field:" + field.slot.key
    width: field.fieldWidth
    enabled: field.slot.live
    opacity: field.slot.strength
    placeholderText: field.hint
    maximumLength: 512
    foreground: field.slot.s.foreground
    accent: field.slot.s.accent
    font.family: field.slot.s.fontFamily
    font.pixelSize: Style.font.bodySmall
    Accessible.name: field.accessibleName
    Accessible.description: field.why !== "" ? field.why : field.slot.spoken
    onTextEdited: { if (!field.touched) field.began = field.slot.begin(); field.touched = true; field.why = "" }
    onAccepted: field.send()
    onActiveFocusChanged: if (!activeFocus) field.send()
    Keys.onEscapePressed: function(e) { if (!field.touched) { e.accepted = false; return } field.back() }
  }
  AppText { s: field.slot.s; tone: "alert"; text: field.saysWhy ? field.why : "" }
}
