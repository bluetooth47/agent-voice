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
  // How strong an aside is: more on a raised box than the pages' own 0.6.
  property real dimness: 0.72

  width: parent ? parent.width : 0
  visible: text !== ""
  textFormat: Text.PlainText
  wrapMode: Text.Wrap
  color: tone === "alert" ? s.urgent : tone === "dim" ? Qt.rgba(s.foreground.r, s.foreground.g, s.foreground.b, dimness) : s.foreground
  font.family: s.fontFamily
  // The smallest text these pages use, with room between its lines.
  font.pixelSize: Style.font.bodySmall
  lineHeight: 1.12
}
