import QtQuick
import qs.Commons
import ".."
import "values.js" as Values

// A list of short texts, each with Remove, and a line to add one: what
// `path-list` and `text-list` share.
Column {
  id: part

  required property var slot
  property string add: ""
  property string hint: ""
  property int most: 64
  property var check: function(t) { return { value: t } }
  // Drawn under the entries and not changed here: [{ words, aside }].
  property var others: []
  property string none: ""

  readonly property var entries: slot.fits ? Values.list(slot.value) : []
  // By text, so a report that says the same builds no row again.
  readonly property string stamp: JSON.stringify(entries)
  readonly property var rows: JSON.parse(stamp)
  onStampChanged: keeper.rebuilt()

  width: parent ? parent.width : 0
  spacing: Style.space(6)

  PartHead { slot: part.slot }
  Column {
    id: listed
    width: parent.width
    spacing: Style.space(4)
    visible: part.rows.length > 0 || part.others.length > 0
    Repeater {
      id: made
      model: part.rows
      delegate: EntryRow {
        id: one
        required property string modelData
        required property int index
        objectName: "entry:" + part.slot.key + ":" + index
        slot: part.slot
        words: modelData
        action: "Remove"
        actionName: "Remove " + modelData + " from " + part.slot.label
        onFocusTaken: keeper.at(index)
        // By what it says, never by its place.
        onActed: {
          var gone = one.modelData
          keeper.at(one.index)
          // A line being typed goes on from the list without this one.
          if (adder.open) Qt.callLater(function() { adder.began = part.slot.begin() })
          part.slot.commit(part.entries.filter(function(x) { return x !== gone }), part.slot.begin())
        }
      }
    }
    Repeater {
      model: part.others
      delegate: EntryRow {
        required property var modelData
        slot: part.slot
        words: modelData.words
        aside: modelData.aside
        fixed: true
      }
    }
  }
  FocusKeeper {
    id: keeper
    list: listed
    rowAt: function(i) { var r = made.itemAt(i) as EntryRow; return r ? r.button : null }
    after: adder.button
  }
  AppText { s: part.slot.s; tone: "dim"; text: part.rows.length === 0 ? part.none : "" }
  Adder {
    id: adder
    slot: part.slot
    label: part.add
    hint: part.hint
    fullWhy: part.entries.length >= part.most ? "This list is full: " + part.most + " at most." : ""
    check: function(t) {
      var got = part.check(t)
      if (got.why === undefined && part.entries.indexOf(got.value) >= 0) return { why: "That is on the list already." }
      return got
    }
    onSent: function(v, began) { part.slot.commit(part.entries.concat([v]), began) }
  }
}
