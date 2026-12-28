import QtQuick
import qs.Commons

// Words on the Application Agents page, always plain text: most of them come
// out of an agent's own files, and markup there is never rendered.
//
//   AppText { s: page.s; tone: "dim"; text: a.job }
Text {
  // The overlay: theme and font.
  required property var s
  // "" the text colour, "dim" an aside, "alert" something wrong.
  property string tone: ""

  width: parent ? parent.width : 0
  visible: text !== ""
  textFormat: Text.PlainText
  wrapMode: Text.Wrap
  color: tone === "alert" ? s.urgent : tone === "dim" ? s.dim : s.foreground
  font.family: s.fontFamily
  font.pixelSize: Style.font.caption
}
