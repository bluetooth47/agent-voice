// Other settings' jump links (UI plan), driven from the keyboard: each link
// is given the focus, Enter is pressed, and the page must scroll its group
// into view and put the keyboard inside that group.
//
//   preview.sh --config bench/preview/configs/voice.json --state \
//     bench/preview/states/showcase.json --scratch-data --size 1100x700 \
//     --wait 20 --out /tmp/jumps otherjumps
//   grep PREVIEW /tmp/jumps.log
//
// --arg narrow  the same at the overlay's narrow width
import QtQuick
import Quickshell
import qs.Commons
import "plugin"

ShellRoot {
  Backdrop { }

  Settings {
    id: overlay
    readonly property string arg: Quickshell.env("PREVIEW_ARG") || ""
    Component.onCompleted: overlay.open('{"page":"other"}')
    // As settings.qml draws it narrow: the card itself 500px wide.
    Timer {
      interval: 300; running: overlay.arg === "narrow"
      onTriggered: {
        for (var i = overlay.pageScroll; i; i = i.parent)
          if (i.objectName === "settingsCard") { i.width = 500; return }
      }
    }

    // Created inside the overlay's window, as keys.qml does: a TestEvent
    // outside it sends its keys to no window.
    property var keys: null
    function keyEvents() {
      if (!overlay.keys) overlay.keys = Qt.createQmlObject("import QtTest; TestEvent {}", overlay.pageScroll.contentItem)
      return overlay.keys
    }

    function check(ok, what) { console.warn("PREVIEW " + (ok ? "PASS " : "FAIL ") + what) }
    function findAny(item, test) {
      if (!item) return null
      if (test(item)) return item
      var kids = item.children || []
      for (var i = 0; i < kids.length; i++) {
        var hit = findAny(kids[i], test)
        if (hit) return hit
      }
      return null
    }
    function content() { return overlay.pageScroll ? overlay.pageScroll.contentItem : null }
    function link(label) {
      return findAny(content(), function(i) { return i.activated !== undefined && i.text === label })
    }
    function inside(item, anc) {
      for (var a = item; a; a = a.parent) if (a === anc) return true
      return false
    }
    // The item holding the keyboard, found from the overlay's window.
    function focused() { return overlay.pageScroll ? overlay.pageScroll.Window.activeFocusItem : null }

    readonly property var jumps: [
      { label: "Readout", anchor: "readoutGroup" },
      { label: "Privacy", anchor: "privacyGroup" },
      { label: "Keys", anchor: "keysGroup" },
      { label: "Maintenance", anchor: "maintenanceGroup" }
    ]
    property int step: 0

    Timer {
      interval: 1600
      repeat: true
      running: true
      onTriggered: {
        var n = overlay.step++
        if (n === 0) return
        var j = overlay.jumps[Math.floor((n - 1) / 2)]
        if (!j) { stop(); console.warn("PREVIEW done"); return }
        if ((n - 1) % 2 === 0) {
          // Back to the top, the link focused, Enter.
          overlay.pageScroll.contentY = 0
          var l = overlay.link(j.label)
          if (!l) { overlay.check(false, "found the " + j.label + " link"); return }
          overlay.check(l.activeFocusOnTab === true, j.label + " is a Tab stop")
          l.forceActiveFocus()
          overlay.check(l.activeFocus === true, j.label + " takes the focus")
          overlay.keyEvents().keyClick(Qt.Key_Return, Qt.NoModifier, -1)
          return
        }
        var group = overlay.findAny(overlay.content(), function(i) { return i.objectName === j.anchor })
        var f = overlay.focused()
        var flick = overlay.pageScroll
        var y = group ? group.mapToItem(flick.contentItem, 0, 0).y : -1
        overlay.check(group !== null && y + Style.space(20) >= flick.contentY && y < flick.contentY + flick.height,
                      j.label + ": its group is in view (y " + Math.round(y) + ", view " + Math.round(flick.contentY) + "–"
                      + Math.round(flick.contentY + flick.height) + ")")
        overlay.check(f !== null && overlay.inside(f, group),
                      j.label + ": the keyboard is inside it (" + (f ? (f.objectName || f.text || f.label || String(f)) : "nothing") + ")")
      }
    }
  }
}
