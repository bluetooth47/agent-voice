// The tour's stops on the bar, the popup and the readout (walkthrough plan
// W2, stops 2 to 7), drawn by the real widget with no bar behind it.
//
// The widget sits at the right end of a full-width strip along the top,
// where a bar would put it, and is handed a stop the way the overlay hands
// one over: a marker written just now. A stop, for a screenshot:
//   preview.sh --config bench/preview/configs/tour.json --state \
//     bench/preview/states/showcase.json --size 1280x720 --corner top-right \
//     --wait 6 --arg bar-icon --out /tmp/w tourwidget
// (bar-icon, mute, open-mic, agents-row, try-it, readout). The whole run
// with the clicks and keys that move it ("walk"), and what it refuses
// ("refuse": a stale marker, Esc, the popup closed under it, a lock):
//   preview.sh ... --wait 30 --arg walk --out /tmp/w tourwidget
//   grep PREVIEW /tmp/w.log; cat /tmp/w.writes /tmp/w.tour.json
//
// The Guide pointing at the widget's stops (walkthrough plan W4, "guide"):
// guide.json written as the daemon would, the popup opened and lit with the
// Guide's card, the bar icon on the layer, Hide, and no tour marker:
//   preview.sh ... --wait 20 --arg guide --out /tmp/w tourwidget
// and one held for a screenshot: --arg guide-mute (any widget stop id).
//
// Nothing real is touched: the marker is in the scratch XDG_STATE_HOME,
// guide.json in the scratch XDG_RUNTIME_DIR, and omarchy-shell (the
// summons back to the overlay) is a stub that logs.
import QtQuick
import QtTest
import Quickshell
import Quickshell.Io
import Quickshell.Wayland
import qs.Commons as Commons
import "plugin"
import "plugin/ui/TourSteps.js" as TourSteps

ShellRoot {
  Backdrop { }

  PanelWindow {
    id: holder
    color: "transparent"
    WlrLayershell.namespace: "agentvoice-preview-bar"
    WlrLayershell.layer: WlrLayer.Top
    WlrLayershell.keyboardFocus: WlrKeyboardFocus.None
    exclusionMode: ExclusionMode.Ignore
    anchors { top: true; left: true; right: true }
    implicitHeight: 30

    // The theme's own bar colour, as Omarchy's bar draws it (a fixed
    // near-black hid the lit icon under a light theme; W6).
    Rectangle {
      anchors.fill: parent
      color: Commons.Color.bar.background
    }

    Panel {
      id: voice
      x: holder.width - 140
      y: 0
      height: 30
      TestEvent { id: input }
      readonly property string arg: Quickshell.env("PREVIEW_ARG") || "bar-icon"
      // The widget's own members, through an untyped handle: qmllint cannot
      // see them from a target.
      readonly property var widget: voice

      property int passed: 0
      property int failed: 0
      function check(ok, what) {
        if (ok) passed++; else failed++
        console.warn("PREVIEW " + (ok ? "PASS " : "FAIL ") + what)
      }
      function done() { console.warn("PREVIEW DONE " + passed + " passed, " + failed + " failed") }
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
      function named(root, name) { return find(root, function(i) { return i.objectName === name }) }
      function stopId() { return voice.widget.tourIndex >= 0 ? TourSteps.STEPS[voice.widget.tourIndex].id : "" }

      // A marker, as the overlay writes one handing a stop over.
      Process { id: writer }
      function hand(id, agoMs) {
        var text = TourSteps.marker("open", id, new Date(Date.now() - (agoMs || 0)).toISOString(),
                                    ["welcome"], false)
        writer.command = ["sh", "-c", 'mkdir -p "$XDG_STATE_HOME/agentvoice" && printf %s "$1" > "$XDG_STATE_HOME/agentvoice/tour.json"',
                          "sh", text]
        writer.running = true
      }
      property string writes: ""
      property string marker: ""
      Process {
        id: reader
        command: ["sh", "-c", "cat \"$PREVIEW_WRITES\" 2>/dev/null; echo '---MARKER---'; " +
                  "cat \"$XDG_STATE_HOME/agentvoice/tour.json\" 2>/dev/null"]
        stdout: StdioCollector {
          onStreamFinished: {
            var parts = String(text).split("---MARKER---")
            voice.writes = parts[0].trim()
            voice.marker = (parts[1] || "").trim()
          }
        }
      }
      function markerJson() { try { return JSON.parse(voice.marker) } catch (e) { return {} } }
      function card(root) { return named(root, "tourCard") }
      function popupCardItem() { return card(voice.widget.popupRoot) }
      // `var`: qmllint cannot see a TestEvent's methods through createQmlObject.
      property var keys: null
      function key(item, k) {
        if (!item) { check(false, "a card to press a key on"); return }
        item.forceActiveFocus()
        // Key events go to the window the TestEvent is in: the popup's own.
        voice.keys = Qt.createQmlObject("import QtTest; TestEvent {}", item)
        voice.keys.keyClick(k, Qt.NoModifier, -1)
        voice.keys.destroy()
      }

      property int step: 0
      Timer {
        interval: 900
        repeat: true
        running: true
        onTriggered: {
          voice.step++
          if (voice.arg === "walk") voice.walk()
          else if (voice.arg === "refuse") voice.refuse()
          else if (voice.arg === "guide") voice.guide()
          else if (voice.arg.indexOf("guide-") === 0) {
            // One of the Guide's stops held for a screenshot: guide-mute.
            if (voice.step === 2) voice.point({ id: "stop:" + voice.arg.slice(6), program: "Claude Code",
                                                note: "Mute lets the microphone go and keeps everything loaded; the switch stops the whole service." })
            if (voice.step === 4) { voice.check(voice.widget.guideMode && voice.opened, "held, popup open"); voice.done() }
          }
          else voice.show()
        }
      }

      // One stop, held for a screenshot.
      function show() {
        if (step === 2) {
          // Stop 6 is the readout waiting for a wake: hold the daemon
          // listening, as the state file's poll would otherwise move it.
          hand(arg)
        }
        if (step === 4) {
          check(stopId() === arg, "showing " + arg + " (" + stopId() + ")")
          var st = TourSteps.STEPS[TourSteps.indexOf(arg)]
          if (st.surface === "popup")
            check(voice.widget.tourItems.length === st.targets.length,
                  "lights " + st.targets.length + ", found " + voice.widget.tourItems.length)
          done()
        }
      }

      function walk() {
        var layerCard = null
        switch (step) {
        case 2: hand("bar-icon", 60000); break
        case 4:
          check(stopId() === "", "a marker a minute old is not taken up")
          hand("bar-icon")
          break
        case 6:
          check(stopId() === "bar-icon", "a marker written just now is (" + stopId() + ")")
          check(!voice.opened, "with the popup shut")
          check(voice.widget.tourLocate().length === 1, "and the icon located on the screen")
          input.mouseClick(named(voice, "barIcon"), 10, 10, Qt.LeftButton, Qt.NoModifier, -1)
          break
        case 8:
          check(voice.opened && stopId() === "mute", "clicking the icon opens the popup and moves on (" + stopId() + ")")
          check(voice.widget.tourItems.length === 2, "the switch and Mute are lit (" + voice.widget.tourItems.length + ")")
          check(popupCardItem() !== null, "the card is drawn in the popup's window")
          key(popupCardItem(), Qt.Key_Return)
          break
        case 9:
          check(stopId() === "open-mic" && voice.widget.tourItems.length === 1, "Enter: Open mic, lit")
          key(popupCardItem(), Qt.Key_Return)
          break
        case 10:
          check(stopId() === "agents-row" && voice.widget.tourItems.length === 2, "Enter: the agents and the type box, lit")
          key(popupCardItem(), Qt.Key_Left)
          break
        case 11:
          check(stopId() === "open-mic", "Left goes back")
          key(popupCardItem(), Qt.Key_Return)
          break
        case 12:
          key(popupCardItem(), Qt.Key_Return)
          break
        case 14:
          check(stopId() === "try-it", "on to Try it (" + stopId() + ")")
          check(!voice.opened, "the popup shut")
          check(voice.widget.tourChecks.length === 2 && voice.widget.tourChecks[0].ok,
                "it says whether a wake can come (" + JSON.stringify(voice.widget.tourChecks) + ")")
          check(voice.widget.tourLocate().length === 1, "the readout located on the screen")
          voice.widget.vState = "capture"
          break
        case 15:
          check(stopId() === "readout" && voice.widget.tourHeard, "a wake moves it on by itself, heard")
          check(voice.widget.tourLocate().length === 2, "Stop and more located")
          readBack()
          break
        case 16:
          check(markerJson().step === "readout" && markerJson().heard === true, "the marker carries it (" + voice.marker + ")")
          voice.widget.tourNext()
          break
        case 17:
          check(stopId() === "", "stop 8 is the overlay's: let go here")
          readBack()
          break
        case 18:
          check(voice.writes.indexOf("omarchy-shell shell summon duaneoca.agentvoice") >= 0
                && voice.writes.indexOf('"tour":"practice-card"') >= 0 && voice.writes.indexOf('"heard":true') >= 0,
                "and summoned back with the stop and what was seen (" + voice.writes + ")")
          check(markerJson().step === "practice-card" && markerJson().status === "open", "the marker says stop 8")
          check(voice.writes.indexOf("bar set") < 0, "nothing was written to the settings")
          done()
          break
        }
      }
      function readBack() { reader.running = true }

      // guide.json, as the daemon writes it after judging a show().
      property int gseq: 0
      Process { id: guideWriter }
      function point(light) {
        voice.gseq++
        var body = JSON.stringify({ seq: voice.gseq, pid: 4242, light: light, offer: null, dropped: "" })
        guideWriter.command = ["sh", "-c", 'mkdir -p "$XDG_RUNTIME_DIR/agentvoice" && printf %s "$1" > "$XDG_RUNTIME_DIR/agentvoice/guide.json"',
                               "sh", body]
        guideWriter.running = true
      }
      function guide() {
        switch (step) {
        case 2: point({ id: "stop:mute", program: "Claude Code", note: "Mute lets the microphone go and keeps everything loaded." }); break
        case 4:
          check(voice.widget.guideMode && stopId() === "mute" && voice.opened, "the popup opens on the Guide's stop (" + stopId() + ")")
          check(voice.widget.tourItems.length === 2, "the switch and Mute are lit")
          var said = named(voice.widget.popupRoot, "guideSaid")
          check(said !== null && said.text.indexOf("\u201cMute lets") === 0, "with the Guide's words")
          check(named(voice.widget.popupRoot, "tourNext") === null, "and nothing to step through")
          point(null)
          break
        case 6:
          check(!voice.widget.guideMode && stopId() === "", "cleared by the daemon")
          point({ id: "stop:bar-icon", program: "Claude Code", note: "This is Agent Voice on your bar." })
          break
        case 8:
          check(voice.widget.guideMode && stopId() === "bar-icon" && !voice.opened, "the bar icon, with the popup shut")
          check(voice.widget.tourLocate().length === 1, "located on the screen")
          voice.widget.tourEnd()
          break
        case 9:
          check(!voice.widget.guideMode && stopId() === "", "Hide takes it away")
          voice.widget.vState = "idle"
          point({ id: "stop:open-mic", note: "x" })
          break
        case 11:
          check(voice.widget.guideMode && stopId() === "open-mic", "lit again")
          voice.widget.vState = "locked"
          break
        case 12:
          check(!voice.widget.guideMode, "a lock takes it away")
          readBack()
          break
        case 13:
          check(voice.marker === "", "no tour marker was written (" + voice.marker + ")")
          check(voice.writes.indexOf("bar set") < 0, "nothing was written to the settings")
          done()
          break
        }
      }

      function refuse() {
        switch (step) {
        case 2: hand("mute"); break
        case 4:
          check(stopId() === "mute" && voice.opened, "a popup stop opens the popup")
          key(popupCardItem(), Qt.Key_Escape)
          break
        case 5:
          check(stopId() === "" && voice.opened, "Esc ends the tour and leaves the popup open")
          readBack()
          break
        case 6:
          check(markerJson().status === "ended" && markerJson().step === "mute", "the marker says ended at mute")
          voice.close()
          hand("open-mic")
          break
        case 8:
          check(stopId() === "open-mic", "taken up again")
          voice.close()
          break
        case 9:
          check(stopId() === "", "the popup closed under its stop ends the tour")
          hand("try-it")
          break
        case 11:
          check(stopId() === "try-it", "Try it")
          voice.widget.vState = "locked"
          break
        case 12:
          check(stopId() === "", "a lock ends it")
          readBack()
          break
        case 13:
          check(markerJson().status === "ended", "and says so in the marker")
          done()
          break
        }
      }
    }
  }
}
