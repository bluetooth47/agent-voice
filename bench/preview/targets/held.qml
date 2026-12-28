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
//   store    a guarded setting saved twice quickly, and one that is not: what
//            was announced and written is in <out>.confirms and <out>.writes.
//            With PREVIEW_HOLDANSWER, how a refusal, "off" and silence end.
//   files    PREVIEW_HOLD=files: which links stand beside an approval of other
//            files, and that its own opens its card. PASS/FAIL in the log.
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
    // PREVIEW_TEXT=220: the window's text size.
    property int text: Number(Quickshell.env("PREVIEW_TEXT") || 0)
    Timer { interval: 1500; running: overlay.text > 0; onTriggered: overlay.setWindowText(overlay.text) }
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
    property int stored: 0
    property string failure: ""
    Connections { target: overlay.store; function onFailed(key, why) { overlay.failure += key + ": " + why + " " } }
    Timer {
      interval: 1000
      repeat: true
      running: overlay.mode === "store" && overlay.stored < 14
      onTriggered: {
        overlay.stored++
        if (overlay.stored === 3) {
          overlay.put("mainTools", { desktop: "on" })
          overlay.put("mainTools", { desktop: "on", browser: "on" })
          overlay.put("hud", false)
          overlay.say(overlay.store.busy && overlay.store.get("hud", true) === false, "shown at once, and still unsent")
        }
        if (overlay.stored === 14) console.warn("PREVIEW   busy " + overlay.store.busy + ", mainTools "
          + JSON.stringify(overlay.store.cfg.mainTools) + ", hud " + overlay.store.cfg.hud + ", said: " + overlay.failure)
      }
    }
    Timer {
      interval: 5000
      running: overlay.mode === "files"
      onTriggered: {
        function there(name) { return overlay.findIn(overlay.root(), name) !== null }
        overlay.say(there("heldCard:file-agent") && !there("heldSwitch:file-agent") && !there("heldConfirm:file-agent") && there("heldUndo:file-agent"),
                    "other files: its card and Put it back, no warning to read and nothing to confirm")
        overlay.say(there("heldSwitch:visualizer") && !there("heldCard:visualizer"), "the ask-anyway switch keeps its own link")
        overlay.say(there("heldConfirm:sora") && !there("heldCard:sora") && !there("heldSwitch:sora"), "an ordinary change has neither")
        var link = overlay.findIn(overlay.root(), "heldCard:file-agent")
        if (link) link.activated()
        overlay.say(overlay.page === "appagents" && overlay.appAgent === "file-agent" && overlay.appAccessWanted === "", "the link opens its card")
      }
    }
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
          overlay.findIn(overlay.root(), "settingsCard").forceActiveFocus()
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
