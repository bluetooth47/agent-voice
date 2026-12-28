import QtQuick
import qs.Commons
import ".."

// `info`: a line to read.
Column {
  id: part
  required property var slot
  width: parent ? parent.width : 0
  spacing: Style.space(3)
  AppText { s: part.slot.s; font.pixelSize: Style.font.bodySmall; text: part.slot.label }
  AppText { s: part.slot.s; tone: "dim"; text: part.slot.help }
}
