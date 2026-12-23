// The bar popup's application agents (EP), opened as targets/popup.qml opens
// the popup, with no bar behind it and nothing real behind the chips:
//
//   preview.sh --config bench/preview/configs/crew3.json \
//     --state bench/preview/states/apps20.json --corner top-left \
//     --size 460x900 --arg keys --wait 12 --out /tmp/appkeys appchips
//   grep PREVIEW /tmp/appkeys.log; cat /tmp/appkeys.writes /tmp/appkeys.typed
//
// PREVIEW_ARG:
//   ""       opened, nothing picked: the group folded to its one chip
//   pick     Visualizer picked (by its chip's click, the group unfolded for
//            it and folded again), so the Type line names it and its chip
//            stays beside the fold chip
//   hover    the pointer on Visualizer's chip: its tooltip says it is not
//            listened for (a synthetic move, the real pointer never moves)
//   unfold   the "more" chip clicked: every application agent shown
//   keys     keyboard only, one key per 100 ms tick: Down to the "more" chip
//            and Enter (it unfolds, the cursor on the first chip it brought),
//            Down to Backups and Enter (picked), Down to the Type field and
//            Enter, the line typed into it, Return. About nine seconds in
//            all, so it ends inside --wait 12. Then it reads back what the
//            preview's stub recorded and says PREVIEW PASS or PREVIEW FAIL:
//            the one command run must be exactly `agentvoice type backups
//            --line` (<out>.writes) and the words must be the typed line, on
//            stdin (<out>.typed), never in argv. Every step is logged.
//   refused  File agent picked with states/apps3-refused.json: the Type line
//            says why typing to it is off instead of offering the field.
import QtQuick
import QtTest
import Quickshell
import Quickshell.Io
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
      function chipFor(key) {
        var root = voice.popupContent()
        return root ? voice.find(root, function(i) { return i.agentKey === key && i.stopRoom !== undefined }) : null
      }

      Timer {
        interval: 300
        running: true
        onTriggered: voice.open()
      }
      // Once the state file is read and the chips are drawn: the pointer
      // cases, by synthetic clicks on the real controls.
      Timer {
        interval: 1500
        running: ["pick", "hover", "unfold", "refused"].indexOf(voice.arg) >= 0
        onTriggered: {
          console.warn("PREVIEW application agents published and drawn: " + JSON.stringify(voice.widget.appKeys))
          if (voice.arg === "unfold") {
            var root = voice.popupContent()
            var more = root ? voice.find(root, function(i) { return i.objectName === "popupAppAgentsMore" }) : null
            if (!more) { console.warn("PREVIEW FAIL no more chip"); return }
            input.mouseClick(more, more.width / 2, more.height / 2, Qt.LeftButton, Qt.NoModifier, -1)
            console.warn("PREVIEW clicked more, shown " + voice.widget.appShown.length + " of " + voice.widget.appKeys.length)
            return
          }
          // The group is folded to one line: unfold it so the chip is drawn.
          if (!voice.appsUnfolded) voice.toggleAppsFold()
          chipStep.start()
        }
      }
      // A tick later, once the unfolded chips are laid out. A pick or a
      // refusal folds the group again afterwards, so the shot shows the
      // picked chip kept in sight beside the fold chip.
      Timer {
        id: chipStep
        interval: 300
        onTriggered: {
          var key = voice.arg === "refused" ? "file-agent" : "visualizer"
          var chip = voice.chipFor(key)
          if (!chip) { console.warn("PREVIEW FAIL no chip for " + key); return }
          if (voice.arg === "hover") {
            input.mouseMove(chip, chip.width / 2, chip.height / 2, -1, Qt.NoButton, Qt.NoModifier)
            console.warn("PREVIEW hover on " + key)
            return
          }
          input.mouseClick(chip, chip.width / 2, chip.height / 2, Qt.LeftButton, Qt.NoModifier, -1)
          voice.toggleAppsFold()
          console.warn("PREVIEW clicked " + key + ": Type line for " + voice.typeTargetLabel
                       + (voice.widget.typingRefused ? " (refused: " + voice.widget.appTyping + ")" : "")
                       + ", folded with " + JSON.stringify(voice.widget.appShown) + " in sight")
        }
      }

      // keys: the cursor walked with Down one press per tick, Enter where
      // the plan says, then the line typed into the field and the result
      // read back from the stub's logs.
      property var keyInput: null
      property int keyStep: 0
      property int held: 0
      property int phase: 0          // 0 to "more", 1 to the chip, 2 to the field, 3 typing, 4 done
      readonly property string line: "where is the capstone rubric"
      property int typed: 0
      // What the preview's `agentvoice` stub recorded: the argv of every
      // command (<out>.writes) and the line `type` was handed on stdin
      // (<out>.typed, beside it).
      Process {
        id: recorded
        command: ["sh", "-c", "cat \"$PREVIEW_WRITES\"; printf '\\036'; cat \"${PREVIEW_WRITES%.writes}.typed\" 2>/dev/null"]
        stdout: StdioCollector {
          onStreamFinished: {
            var parts = String(text).split("\u001e")
            var writes = parts[0].split("\n").filter(function(l) { return l !== "" })
            var typed = (parts[1] || "").split("\n").filter(function(l) { return l !== "" })
            var want = "agentvoice type backups --line"
            var ok = writes.length === 1 && writes[0] === want
                     && typed.length === 1 && typed[0] === voice.line
            console.warn("PREVIEW " + (ok ? "PASS" : "FAIL") + " keys: ran " + JSON.stringify(writes)
                         + " (want [" + JSON.stringify(want) + "]), stdin " + JSON.stringify(typed)
                         + " (want [" + JSON.stringify(voice.line) + "])")
          }
        }
      }
      Timer { id: readBack; interval: 600; onTriggered: recorded.running = true }
      function here() { return String(voice.targets[voice.cursor] || "") + (voice.cursorActive ? "" : " (cursor off)") }
      Timer {
        interval: 100
        repeat: true
        running: voice.arg === "keys"
        onTriggered: {
          var content = voice.popupContent()
          if (!content || !voice.opened) return
          if (!voice.keyInput) {
            voice.keyInput = Qt.createQmlObject("import QtTest; TestEvent {}", content)
            content.forceActiveFocus()
            console.warn("PREVIEW keys: focus on the popup's key catcher " + content.activeFocus)
            return
          }
          if (++voice.keyStep > 120) { console.warn("PREVIEW FAIL keys: stuck in phase " + voice.phase + " at " + voice.here()); stop(); return }
          if (voice.phase === 3) {
            if (voice.typed < voice.line.length) {
              // Key by key, four to a tick.
              for (var n = 0; n < 4 && voice.typed < voice.line.length; n++)
                voice.keyInput.keyClickChar(voice.line.charAt(voice.typed++), Qt.NoModifier, -1)
              return
            }
            if (voice.held++ < 3) return        // a moment to see the line typed
            console.warn("PREVIEW key Return in the Type field, to " + voice.widget.targetId)
            voice.keyInput.keyClick(Qt.Key_Return, Qt.NoModifier, -1)
            voice.phase = 4
            stop()
            readBack.start()
            return
          }
          var goal = voice.phase === 0 ? "apps-more" : voice.phase === 1 ? "agent:backups" : "type"
          if (voice.cursorActive && voice.targets[voice.cursor] === goal) {
            if (voice.held++ < 3) return
            voice.held = 0
            console.warn("PREVIEW key Return on " + voice.here())
            voice.keyInput.keyClick(Qt.Key_Return, Qt.NoModifier, -1)
            voice.phase++
            Qt.callLater(function() {
              console.warn("PREVIEW after Return: cursor on " + voice.here() + " | shown "
                           + voice.widget.appShown.length + " of " + voice.widget.appKeys.length
                           + " | Type line for " + voice.typeTargetLabel)
            })
            return
          }
          voice.keyInput.keyClick(Qt.Key_Down, Qt.NoModifier, -1)
          Qt.callLater(function() { console.warn("PREVIEW key Down -> " + voice.here()) })
        }
      }
    }
  }
}
