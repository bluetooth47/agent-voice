import QtQuick
import QtQuick.Shapes
import qs.Commons

// A thin broken frame around its parent: something that is not one of the
// solid ones beside it (a place to add one, an entry kept somewhere else).
Shape {
  id: frame

  property color tint: "transparent"

  anchors.fill: parent
  ShapePath {
    strokeColor: frame.tint
    strokeWidth: 1
    fillColor: "transparent"
    strokeStyle: ShapePath.DashLine
    dashPattern: [Style.space(2.5), Style.space(2.5)]
    startX: 0.5
    startY: 0.5
    PathLine { x: frame.width - 0.5; y: 0.5 }
    PathLine { x: frame.width - 0.5; y: frame.height - 0.5 }
    PathLine { x: 0.5; y: frame.height - 0.5 }
    PathLine { x: 0.5; y: 0.5 }
  }
}
