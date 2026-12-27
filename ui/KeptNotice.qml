import QtQuick
import qs.Commons
import qs.Commons as Commons

// What an action that worked still has to tell: a warning that nothing else
// repeats, so it stays until the person says they have seen it.
//
//   KeptNotice { words: s.folders.warning; onSeen: s.folders.warning = "" }
Rectangle {
  id: kept
  property string words: ""
  property color foreground: Commons.Color.foreground
  property color tint: Commons.Color.urgent
  property string fontFamily: Style.font.family
  signal seen()

  width: parent ? parent.width : 0
  visible: words !== ""
  height: visible ? inside.implicitHeight + Style.space(12) : 0
  radius: Style.cornerRadius
  color: Qt.rgba(tint.r, tint.g, tint.b, 0.08)
  border.width: 1
  border.color: Qt.rgba(tint.r, tint.g, tint.b, 0.4)
  Accessible.role: Accessible.AlertMessage
  Accessible.name: words

  Column {
    id: inside
    x: Style.space(10)
    y: Style.space(6)
    width: parent.width - x * 2
    spacing: Style.space(6)
    Text {
      width: parent.width
      wrapMode: Text.Wrap
      textFormat: Text.PlainText
      text: kept.words
      color: kept.foreground
      font.family: kept.fontFamily
      font.pixelSize: Style.font.caption
    }
    ActionButton {
      id: ok
      objectName: "noticeSeen"
      text: "Got it"
      // Tab reaches the button, not the words: it says them.
      accessibleName: "Got it: " + kept.words
      bordered: true
      foreground: kept.foreground
      fontFamily: kept.fontFamily
      onClicked: {
        // About to be hidden: a focus left on it would go nowhere.
        var next = ok.nextItemInFocusChain(true)
        if (ok.activeFocus && next && next !== ok) next.forceActiveFocus()
        kept.seen()
      }
    }
  }
}
