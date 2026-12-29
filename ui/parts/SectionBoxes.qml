import QtQuick
import qs.Commons
import ".."

// The boxes of a settings page: two across where there is room, each going to
// the shorter side, a wide one across both. Placed, never moved to another
// parent, so a resize keeps what is typed and the Tab order is the file's.
Item {
  id: grid

  required property var board
  // Sections, each with the agent and the watch it is for.
  property var boxes: []

  readonly property real gap: Style.space(12)
  readonly property bool two: width >= Style.space(520)
  // How tall a box is likely to be: a list counts as four settings. By what
  // is in the file and not by what is saved, so nothing jumps sides.
  readonly property var sides: {
    var tall = [0, 0]
    return boxes.map(function(b) {
      if (b.wide === true) { tall[0] = tall[1] = Math.max(tall[0], tall[1]); return -1 }
      var side = tall[1] < tall[0] ? 1 : 0
      tall[side] += b.parts.reduce(function(n, p) { return n + (/list|table|picture/.test(String(p.part)) ? 4 : 1) }, 1)
      return side
    })
  }
  property var tops: []
  function place() {
    var at = [0, 0], out = []
    for (var i = 0; i < rows.count; i++) {
      var box = rows.itemAt(i), side = two ? sides[i] : -1
      if (!box) return
      var y = side === -1 || side === undefined ? Math.max(at[0], at[1]) : at[side]
      out.push(y)
      var end = y + box.height + gap
      if (side === -1 || side === undefined) at = [end, end]
      else at[side] = end
    }
    tops = out
    implicitHeight = Math.max(0, Math.max(at[0], at[1]) - gap)
  }
  onTwoChanged: place()
  onSidesChanged: place()
  height: implicitHeight
  visible: boxes.length > 0

  Repeater {
    id: rows
    model: grid.boxes
    onCountChanged: grid.place()
    onItemAdded: grid.place()
    delegate: Card {
      id: box
      required property var modelData
      required property int index
      readonly property int side: grid.two && grid.sides[index] !== undefined ? grid.sides[index] : -1
      objectName: "box:" + String(modelData.title)
      x: side === 1 ? (grid.width + grid.gap) / 2 : 0
      y: grid.tops[index] !== undefined ? grid.tops[index] : 0
      width: side === -1 ? grid.width : (grid.width - grid.gap) / 2
      onHeightChanged: grid.place()
      title: String(modelData.title)
      raised: true
      foreground: grid.board.s.foreground
      accent: grid.board.s.accent
      fontFamily: grid.board.s.fontFamily

      // The first one that shows has no line above it.
      readonly property int firstShown: {
        for (var i = 0; i < modelData.parts.length; i++) if (needed(modelData.parts[i])) return i
        return -1
      }
      function needed(def) {
        if (typeof def.needs !== "string") return true
        return grid.board.shown(modelData.item, { key: def.needs, "default": defaultOf(def.needs) }) === true
      }
      function defaultOf(key) {
        for (var i = 0; i < grid.boxes.length; i++)
          for (var j = 0; j < grid.boxes[i].parts.length; j++) if (grid.boxes[i].parts[j].key === key) return grid.boxes[i].parts[j]["default"]
        return undefined
      }
      Repeater {
        model: box.modelData.parts
        delegate: PartSlot {
          required property var modelData
          required property int index
          board: grid.board
          def: modelData
          item: box.modelData.item
          forAgent: box.modelData.agent
          ruled: index !== box.firstShown
          visible: box.needed(modelData)
          width: parent ? parent.width : 0
        }
      }
    }
  }
}
