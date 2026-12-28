import QtQuick

// Keeps the keyboard's place in a list whose rows are built again when it
// changes: the row that had it is gone, so the one now standing there gets it,
// or the button under the list. Rows call `at(index)` when they get the keyboard.
Item {
  id: keeper

  // The list, and what gives a row its keyboard: (index) -> Item or null.
  required property Item list
  property var rowAt: function(i) { return null }
  property Item after: null
  property int place: -1
  readonly property Item focusNow: Window.activeFocusItem

  visible: false
  function at(i) { place = i }
  function inside(item) { for (var i = item; i; i = i.parent) if (i === list) return true; return false }
  // Gone on to something else that takes the keyboard: no longer ours.
  onFocusNowChanged: if (focusNow && focusNow.activeFocusOnTab === true && !inside(focusNow)) place = -1
  function rebuilt() { if (place >= 0) Qt.callLater(keeper.regain) }
  function regain() {
    if (place < 0 || (focusNow && focusNow.activeFocusOnTab === true)) return
    var it = null
    for (var i = place; i >= 0 && it === null; i--) it = rowAt(i)
    if (it === null) it = after
    if (it && it.visible && it.enabled) it.forceActiveFocus()
  }
}
