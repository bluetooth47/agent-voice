import QtQuick
import qs.Commons

// One of the four under Access: its name, its control, and a line about it.
Column {
  id: field

  required property var s
  property string label: ""
  property string note: ""
  // What is so until the person confirms a change made elsewhere.
  property string warning: ""
  default property alias control: place.data

  spacing: Style.space(6)

  AppText { s: field.s; font.pixelSize: Style.font.body; font.bold: true; text: field.label }
  Column { id: place; width: parent.width; spacing: Style.space(6) }
  AppText { s: field.s; tone: "alert"; text: field.warning }
  AppText { s: field.s; tone: "dim"; text: field.note }
}
