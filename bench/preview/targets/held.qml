// The list of what waits for the person (ui/HeldList.qml), on the Application
// Agents page, over saved reports.
//
//   PREVIEW_APPS=tests/fixtures/app-agents/v2/report.json PREVIEW_HOLD=first \
//     bench/preview/headless.sh --config bench/preview/configs/crew3.json \
//       --state bench/preview/states/showcase.json --scratch-data \
//       --size 1100x900 --wait 8 --out DIR/first held
//
// PREVIEW_HOLD: first, lost, burst, one. PREVIEW_ARG:
//   (none)   the page as it opens.
//   keys     Tab to the list's own button and press Enter: the request must
//            name every id once, and the list must go. PASS/FAIL in the log.
//   crew     the Crew map, with its line that leads to the list.
import QtQuick
import QtTest
import Quickshell
import Quickshell.Io
import "plugin"

ShellRoot {
  Backdrop { }
  Settings {
    id: overlay
    readonly property string mode: Quickshell.env("PREVIEW_ARG") || ""
    Component.onCompleted: overlay.open(JSON.stringify({ page: overlay.mode === "crew" ? "crew" : "appagents" }))
    function root() { var i = overlay.pageScroll; while (i && i.parent) i = i.parent; return i }
    function findIn(item, name) {
      if (!item) return null
      if (item.objectName === name && item.visible) return item
      var kids = item.children || []
      for (var i = 0; i < kids.length; i++) { var hit = findIn(kids[i], name); if (hit) return hit }
      return null
    }
    function say(ok, what) { console.warn("PREVIEW " + (ok ? "PASS " : "FAIL ") + what) }
    function focused() { return overlay.pageScroll ? overlay.pageScroll.Window.activeFocusItem : null }
    property var keys: null
    property int step: 0
    property var path: []
    Timer {
      interval: 120
      repeat: true
      running: overlay.mode === "keys" && overlay.step < 200
      onTriggered: {
        overlay.step++
        if (overlay.step < 40) return
        var box = overlay.findIn(overlay.root(), "heldList")
        if (overlay.path === null) {
          if (overlay.step === 199) overlay.say(box === null, "Enter on it confirmed the list, and the list is gone")
          return
        }
        if (!overlay.keys) {
          overlay.keys = Qt.createQmlObject("import QtTest; TestEvent {}", overlay.pageScroll.contentItem)
          overlay.say(box !== null, "the list is there")
        }
        var at = overlay.focused()
        if (at && at.objectName === "heldConfirmAll") {
          overlay.say(true, "Tab reaches the button after: " + overlay.path.join(", "))
          overlay.path = null
          overlay.step = 150
          overlay.keys.keyClick(Qt.Key_Return, Qt.NoModifier, -1)
          return
        }
        if (at && String(at.objectName).indexOf("held") === 0) overlay.path.push(at.objectName)
        if (overlay.step === 149) { overlay.say(false, "Tab never reached the button; got to " + overlay.path.join(", ")); overlay.step = 200; return }
        overlay.keys.keyClick(Qt.Key_Tab, Qt.NoModifier, -1)
      }
    }
  }
}
