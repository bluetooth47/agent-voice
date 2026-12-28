import QtQuick
import qs.Commons
import qs.Ui
import ".."
import "values.js" as Values

// `table`: rows of short texts. A row is typed whole, a box for each column,
// so it is saved once and never half typed.
Column {
  id: part

  required property var slot
  readonly property var columns: Values.list(slot.def.columns)
  readonly property var saved: slot.fits ? Values.list(slot.value).map(Values.list) : []
  readonly property string stamp: JSON.stringify(saved)
  readonly property var rows: JSON.parse(stamp)
  readonly property int most: 20
  // Which row is being typed: -1 none, rows.length a new one.
  property int editing: -1
  property var began: null
  property var last: null
  property string why: ""
  // Typed for a row of a table that has changed since: put in once the person
  // says which row it is for.
  property var draft: null
  property var cellAt: function(i) { return boxes.itemAt(i) }
  property var lineAt: function(i) { return made.itemAt(i) }
  onStampChanged: keeper.rebuilt()

  function edit(i, cells) {
    began = slot.begin()
    editing = i
    if (draft !== null) { cells = draft; draft = null }
    why = ""
    for (var c = 0; c < boxes.count; c++) part.cellAt(c).box.text = cells[c] || ""
    part.cellAt(0).box.forceActiveFocus()
  }
  function stop() {
    editing = -1
    why = ""
    Qt.callLater(function() { opener.forceActiveFocus() })
  }
  function send() {
    var cells = []
    for (var c = 0; c < boxes.count; c++) {
      var got = Values.oneLine(part.cellAt(c).box.text, 80)
      if (got.why !== undefined) { why = part.cellAt(c).name + ": " + got.why; part.cellAt(c).box.forceActiveFocus(); return }
      cells.push(got.value)
    }
    if (cells.every(function(x) { return x === "" })) { why = "Type something first."; part.cellAt(0).box.forceActiveFocus(); return }
    // The table as it was when this row was opened: the same place in another
    // one would be another row.
    var from = began, next = Values.fits(slot.def, from.value) ? Values.list(from.value).map(Values.list) : []
    last = { at: editing, cells: cells, added: editing >= next.length, table: JSON.stringify(next) }
    next[Math.min(editing, next.length)] = cells
    stop()
    slot.commit(next, from)
  }
  readonly property bool refused: slot.refused
  onRefusedChanged: if (refused) again()
  function again() {
    if (last === null || editing >= 0) return
    var l = last
    last = null
    if (l.added) edit(rows.length, l.cells)
    else if (l.table === stamp) edit(l.at, l.cells)
    else draft = l.cells
  }

  width: parent ? parent.width : 0
  spacing: Style.space(6)

  PartHead { slot: part.slot }
  Column {
    id: listed
    width: parent.width
    spacing: Style.space(4)
    visible: part.rows.length > 0
    Repeater {
      id: made
      model: part.rows
      delegate: Rectangle {
        id: line
        required property var modelData
        required property int index
        readonly property Item button: change
        objectName: "row:" + part.slot.key + ":" + index
        width: parent.width
        height: inside.implicitHeight + Style.space(10)
        radius: Style.cornerRadius
        color: "transparent"
        border.width: 1
        border.color: Qt.rgba(part.slot.s.foreground.r, part.slot.s.foreground.g, part.slot.s.foreground.b, 0.2)
        Column {
          id: inside
          x: Style.space(8)
          y: Style.space(5)
          width: parent.width - x * 2
          spacing: Style.space(4)
          Repeater {
            model: part.columns
            delegate: AppText {
              required property var modelData
              required property int index
              s: part.slot.s
              text: modelData.label + ": " + (String(line.modelData[index] || "") || "nothing")
            }
          }
          Flow {
            visible: !part.slot.board.faded
            width: parent.width
            spacing: Style.space(6)
            ActionButton {
              id: change
              text: "Change"
              accessibleName: "Change row " + (line.index + 1) + " of " + part.slot.label
              enabled: part.slot.live && part.editing < 0
              bordered: true
              fontSize: Style.font.caption
              verticalPadding: Style.space(3)
              foreground: part.slot.s.foreground
              accent: part.slot.s.accent
              fontFamily: part.slot.s.fontFamily
              onActiveFocusChanged: if (activeFocus) keeper.at(line.index)
              onClicked: part.edit(line.index, line.modelData)
            }
            ActionButton {
              objectName: "drop:" + part.slot.key + ":" + line.index
              text: "Remove"
              accessibleName: "Remove row " + (line.index + 1) + " of " + part.slot.label
              enabled: part.slot.live && part.editing < 0
              bordered: true
              fontSize: Style.font.caption
              verticalPadding: Style.space(3)
              foreground: part.slot.s.foreground
              accent: part.slot.s.accent
              fontFamily: part.slot.s.fontFamily
              onActiveFocusChanged: if (activeFocus) keeper.at(line.index)
              onClicked: { part.last = null; part.slot.commit(part.saved.filter(function(r, i) { return i !== line.index }), null) }
            }
          }
        }
      }
    }
  }
  FocusKeeper {
    id: keeper
    list: listed
    rowAt: function(i) { var r = part.lineAt(i); return r ? r.button : null }
    after: opener
  }
  AppText { s: part.slot.s; tone: "dim"; text: part.rows.length === 0 && part.editing < 0 ? "Nothing yet." : part.rows.length >= part.most ? "This table is full: " + part.most + " rows at most." : "" }
  AppText {
    objectName: "draft:" + part.slot.key
    s: part.slot.s
    text: part.draft !== null ? "The table changed meanwhile. Press Change on the row you meant, and what you typed is put in: " + part.draft.join(" · ") : ""
  }
  ActionButton {
    id: opener
    objectName: "add:" + part.slot.key
    visible: part.editing < 0 && part.rows.length < part.most && !part.slot.board.faded
    enabled: part.slot.live
    text: "+ Add a row"
    accessibleName: "Add a row: " + part.slot.label
    bordered: true
    foreground: part.slot.s.foreground
    accent: part.slot.s.accent
    fontFamily: part.slot.s.fontFamily
    onClicked: part.edit(part.rows.length, [])
  }
  Column {
    visible: part.editing >= 0
    width: parent.width
    spacing: Style.space(6)
    AppText { s: part.slot.s; tone: "dim"; text: part.editing < part.rows.length ? "Row " + (part.editing + 1) : "A new row" }
    Repeater {
      id: boxes
      model: part.columns
      delegate: Column {
        id: cell
        required property var modelData
        required property int index
        readonly property Item box: typed
        readonly property string name: modelData.label
        width: parent.width
        spacing: Style.space(2)
        AppText { s: part.slot.s; text: cell.name }
        TextField {
          id: typed
          objectName: "cell:" + part.slot.key + ":" + cell.index
          width: parent.width
          enabled: part.slot.live
          maximumLength: 512
          foreground: part.slot.s.foreground
          accent: part.slot.s.accent
          font.family: part.slot.s.fontFamily
          font.pixelSize: Style.font.bodySmall
          Accessible.name: part.slot.label + ", " + cell.name
          onTextEdited: part.why = ""
          onAccepted: part.send()
          Keys.onEscapePressed: function(e) { part.stop(); e.accepted = true }
        }
      }
    }
    AppText { s: part.slot.s; tone: "alert"; text: part.why }
    Flow {
      width: parent.width
      spacing: Style.space(6)
      ActionButton {
        objectName: "ok:" + part.slot.key
        text: "Save this row"
        accessibleName: text + ": " + part.slot.label
        bordered: true
        selected: true
        enabled: part.slot.live
        foreground: part.slot.s.foreground
        accent: part.slot.s.accent
        fontFamily: part.slot.s.fontFamily
        onClicked: part.send()
      }
      ActionButton {
        text: "Cancel"
        accessibleName: "Cancel: " + part.slot.label
        bordered: true
        foreground: part.slot.s.foreground
        accent: part.slot.s.accent
        fontFamily: part.slot.s.fontFamily
        onClicked: part.stop()
      }
    }
  }
}
