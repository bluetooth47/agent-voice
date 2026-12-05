// The bar widget's popup, opened on its own with no bar behind it, so it
// can be looked at without opening the real one (which takes the keyboard).
//
//   bench/preview/preview.sh --state bench/preview/states/showcase.json popup
//
// A PopupWindow needs a window to hang from (Ui/PopupCard reads
// anchorItem.QsWindow.window), so the widget sits in a small window in the
// top-left corner, where a bar icon would be, and the popup opens under it.
//
// PREVIEW_ARG picks a state the state file cannot: "muted" (the microphone
// released), "openmic" (open for a few minutes), "off" (the service shown
// stopped; with --service-off instead of --state), "more" (Last heard
// unfolded, by a synthetic click on its control).
import QtQuick
import QtTest
import Quickshell
import Quickshell.Wayland
import "plugin"

ShellRoot {
  Backdrop { }

  PanelWindow {
    id: holder
    color: "transparent"
    WlrLayershell.namespace: "agentvoice-preview-anchor"
    WlrLayershell.layer: WlrLayer.Overlay
    WlrLayershell.keyboardFocus: WlrKeyboardFocus.None
    exclusionMode: ExclusionMode.Ignore
    anchors { top: true; left: true }
    implicitWidth: 40
    implicitHeight: 30

    Panel {
      id: voice
      TestEvent { id: input }
      readonly property string arg: Quickshell.env("PREVIEW_ARG") || ""
      // The daemon's fields, poked through an untyped handle: qmllint cannot
      // see the widget's own properties from a target.
      readonly property var widget: voice

      function find(item, test) {
        if (!item || item.visible === false) return null
        if (test(item)) return item
        var kids = item.children || []
        for (var i = 0; i < kids.length; i++) {
          var hit = find(kids[i], test)
          if (hit) return hit
        }
        return null
      }

      // A sibling of the panel's own contents, not of ShellRoot: a Timer
      // placed directly under ShellRoot never fires.
      Timer {
        interval: 300
        running: true
        onTriggered: {
          if (voice.arg === "muted") voice.widget.vState = "off"
          if (voice.arg === "openmic")
            voice.widget.openMic = { until: Date.now() / 1000 + 4 * 60, agent: "" }
          voice.open()
        }
      }
      // The state file is re-read on a poll; hold the poked state across it.
      Timer {
        interval: 200
        repeat: true
        running: voice.arg === "muted" || voice.arg === "openmic"
        onTriggered: {
          if (voice.arg === "muted" && voice.widget.vState !== "off") voice.widget.vState = "off"
          if (voice.arg === "openmic" && !voice.openMicOn)
            voice.widget.openMic = { until: Date.now() / 1000 + 4 * 60, agent: "" }
        }
      }
      Timer {
        interval: 1500
        running: voice.arg === "more"
        onTriggered: {
          var root = voice.popupContent()
          var t = root ? voice.find(root, function(i) {
            return i.objectName === "lastHeardMore" }) : null
          if (!t) { console.warn("PREVIEW miss lastHeardMore"); return }
          input.mouseClick(t, t.width / 2, t.height / 2, Qt.LeftButton, Qt.NoModifier, -1)
          console.warn("PREVIEW clicked more expanded=" + voice.lastExpanded)
        }
      }
    }
  }
}
