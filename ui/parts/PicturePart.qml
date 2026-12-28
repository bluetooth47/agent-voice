import QtQuick
import qs.Commons
import ".."
import "values.js" as Values

// `picture`: the newest picture in its save folder, by the path the report
// gives. Never a drawing with code in it (SVG).
Column {
  id: part

  required property var slot
  readonly property var file: slot.board.sourceOf(slot.key)[0] || null
  readonly property string path: file !== null ? file.id : ""
  readonly property string called: file !== null ? file.label : ""
  readonly property string more: file !== null ? Values.plain(file.note) : ""
  readonly property bool good: Values.drawableFile(path)
  // The same name with something new in it is read again.
  onMoreChanged: { picture.off = true; picture.off = false }

  width: parent ? parent.width : 0
  spacing: Style.space(6)

  PartHead { slot: part.slot }
  Image {
    id: picture
    objectName: "picture:" + part.slot.key
    property bool off: false
    visible: part.good && status !== Image.Error
    width: Math.min(parent.width, implicitWidth > 0 ? implicitWidth : parent.width)
    height: implicitWidth > 0 ? width * implicitHeight / implicitWidth : Style.space(120)
    source: part.good && !off ? Values.fileUrl(part.path) : ""
    // Read at most this large, whatever the file says it is.
    sourceSize.width: 1024
    sourceSize.height: 1024
    fillMode: Image.PreserveAspectFit
    asynchronous: true
    cache: false
    Accessible.role: Accessible.Graphic
    Accessible.name: part.slot.label + (part.called !== "" ? ": " + part.called : "")
  }
  AppText {
    s: part.slot.s
    tone: "dim"
    text: part.file === null ? "No picture yet." : picture.status === Image.Error || !part.good ? "This picture can't be shown: " + part.called
          : [part.called, part.more].filter(function(x) { return x !== "" }).join(" · ")
  }
}
