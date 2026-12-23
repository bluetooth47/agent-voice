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
// unfolded, by a synthetic click on its control), "chips" (Sora picked,
// so the Type line shows her request icon beside her chat icon),
// "bgconfirm" (Hazel's background Stop pressed: the confirm under the
// chips, armed), and the keyboard walks "keys-stop", "keys-bgstop",
// "keys-bgconfirm" (that, then Tab and Enter in the confirm),
// "keys-chat", "keys-settings" (the header's gear: Overview, not the
// picked agent) and "keys-review" (keyboard only, the cursor walked down
// with the Down key one press per tick to Sora's chip Stop, Hazel's
// background Stop, or -- with Sora picked -- the chat or request icon on
// the Type line, then Enter; every step and what the cursor is on is
// logged, and what Enter ran lands in <out>.writes). Use
// bench/preview/states/chip-stops.json as --state.
//
// Click to talk (ET), with bench/preview/states/chip-talk.json: no arg
// shows Sora's chip with its Stop and Theo's and Hazel's with Talk in the
// same place; "keys-talk" walks the cursor to Hazel's Talk and presses
// Enter (the stub logs `agentvoice talk-to hazel` and the line on stdin in
// <out>.talk); "talk-muted", with chip-talk-muted.json (the daemon saying
// it is muted), presses Hazel's Talk: nothing is started, and the note
// under the chips says why.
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
          if (["chips", "keys-chat", "keys-review"].indexOf(voice.arg) >= 0) voice.widget.typeTarget = "sora"
          if (voice.arg === "muted") voice.widget.vState = "off"
          if (voice.arg === "openmic")
            voice.widget.openMic = { until: Date.now() / 1000 + 4 * 60, agent: "" }
          voice.open()
          if (voice.arg === "bgconfirm")
            Qt.callLater(function() { voice.pressChipStop("hazel") })
          if (voice.arg === "talk-muted")
            Qt.callLater(function() {
              voice.talkTo("hazel")
              console.warn("PREVIEW talk-muted: refused " + voice.widget.talkRefused + ": " + voice.widget.talkNote)
            })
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
      readonly property string goal: voice.arg === "keys-stop" ? "agent-stop:sora"
                                     : voice.arg === "keys-bgstop" || voice.arg === "keys-bgconfirm" ? "agent-bgstop:hazel"
                                     : voice.arg === "keys-chat" ? "agent-chat"
                                     : voice.arg === "keys-settings" ? "agent-settings"
                                     : voice.arg === "keys-talk" ? "agent-talk:hazel" : "agent-review"
      function here() { return String(voice.targets[voice.cursor] || "") + (voice.cursorActive ? "" : " (cursor off)") }
      Timer {
        id: keyWalk
        interval: 250
        repeat: true
        running: ["keys-review", "keys-stop", "keys-bgstop", "keys-bgconfirm", "keys-chat", "keys-settings",
                  "keys-talk"].indexOf(voice.arg) >= 0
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
          if (voice.cursorActive && name === voice.goal) {
            // Held there a moment first, so a screenshot shows the cursor on it.
            if (voice.held++ < 8) return
            console.warn("PREVIEW key Return on " + voice.here() + " for " + voice.targetId
                         + (voice.goal === "agent-review" ? " card " + voice.targetCard : ""))
            voice.keyInput.keyClick(Qt.Key_Return, Qt.NoModifier, -1)
            stop()
            if (voice.arg === "keys-bgconfirm") confirmByKeys.start()
            return
          }
          if (voice.keyStep > 40) { console.warn("PREVIEW FAIL keys: never reached " + voice.goal); stop(); return }
          voice.keyInput.keyClick(Qt.Key_Down, Qt.NoModifier, -1)
          Qt.callLater(function() { console.warn("PREVIEW key Down -> " + voice.here()
                                                 + " | Type line for " + voice.typeTargetLabel) })
        }
      }
      // keys-bgconfirm: the confirm armed by Enter has Cancel focused; Tab
      // to its action and Enter, all from the keyboard. <out>.writes then
      // holds the background stop, and the cursor has the keys back.
      Timer {
        id: confirmByKeys
        interval: 700
        property int step: 0
        repeat: true
        onTriggered: {
          step++
          if (step === 1) { voice.keyInput.keyClick(Qt.Key_Tab, Qt.NoModifier, -1); console.warn("PREVIEW key Tab in the confirm") }
          else if (step === 2) { voice.keyInput.keyClick(Qt.Key_Return, Qt.NoModifier, -1); console.warn("PREVIEW key Return in the confirm") }
          else {
            stop()
            voice.keyInput.keyClick(Qt.Key_Down, Qt.NoModifier, -1)
            Qt.callLater(function() { console.warn("PREVIEW after the confirm, Down -> " + voice.here()) })
          }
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
