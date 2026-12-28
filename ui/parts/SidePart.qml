import QtQuick
import qs.Commons

// A setting with its control on the right, and under it where the words would
// be squeezed.
Item {
  id: side

  required property var slot
  property alias help: head.help
  property alias label: head.label
  default property alias control: place.data
  readonly property bool under: place.width > width * 0.4 && width < Style.space(360)

  width: parent ? parent.width : 0
  implicitHeight: under ? head.implicitHeight + Style.space(6) + place.height : Math.max(head.implicitHeight, place.height)
  height: implicitHeight

  PartHead {
    id: head
    slot: side.slot
    width: side.under ? side.width : side.width - place.width - Style.space(12)
    y: side.under ? 0 : (side.height - height) / 2
  }
  Item {
    id: place
    width: childrenRect.width
    height: childrenRect.height
    x: side.under ? 0 : side.width - width
    y: side.under ? head.implicitHeight + Style.space(6) : (side.height - height) / 2
  }
}
