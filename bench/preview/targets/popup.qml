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
// unfolded, by a synthetic click on its control), "keys-review" and
// "keys-stop" or "keys-chat" (multi-agent M5: keyboard only, the cursor walked down with
// the Down key one press per tick to Hazel's chip and on to her Review
// request, her Stop or her Open chat, then Enter; every step and what the cursor is on
// is logged, and what Enter ran lands in <out>.writes). Use the
// cards-two-approvals fixture as --state.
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
      // Keyboard only (M5). TestEvent sends keys to the focus window, else to
      // its parent item's window, so it is made inside the popup's content,
      // which is given the focus the compositor never gives a preview.
      property var keyInput: null
      property int keyStep: 0
      property int held: 0
      readonly property string goal: voice.arg === "keys-stop" ? "agent-stop"
                                     : voice.arg === "keys-chat" ? "agent-chat" : "agent-review"
      function here() { return String(voice.targets[voice.cursor] || "") + (voice.cursorActive ? "" : " (cursor off)") }
      Timer {
        id: keyWalk
        interval: 250
        repeat: true
        running: voice.arg === "keys-review" || voice.arg === "keys-stop" || voice.arg === "keys-chat"
        onTriggered: {
          var content = voice.popupContent()
          if (!content || !voice.opened) return
          if (!voice.keyInput) {
            voice.keyInput = Qt.createQmlObject("import QtTest; TestEvent {}", content)
            content.forceActiveFocus()
            console.warn("PREVIEW keys: focus on the popup's key catcher " + content.activeFocus)
            return
          }
          voice.keyStep++
          var name = voice.targets[voice.cursor]
          // Hazel's control only: Sora has a request waiting too, and the
          // walk goes past hers.
          if (voice.cursorActive && name === voice.goal && voice.actionAgentId === "hazel") {
            // Held there a moment first, so a screenshot shows the cursor on it.
            if (voice.held++ < 8) return
            console.warn("PREVIEW key Return on " + voice.here() + " for " + voice.actionAgentId
                         + (voice.goal === "agent-review" ? " card " + voice.actionCard : ""))
            voice.keyInput.keyClick(Qt.Key_Return, Qt.NoModifier, -1)
            stop()
            return
          }
          if (voice.keyStep > 40) { console.warn("PREVIEW FAIL keys: never reached " + voice.goal); stop(); return }
          voice.keyInput.keyClick(Qt.Key_Down, Qt.NoModifier, -1)
          Qt.callLater(function() { console.warn("PREVIEW key Down -> " + voice.here()
                                                 + " | buttons for " + voice.actionLabel) })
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
