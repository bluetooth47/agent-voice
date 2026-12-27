// The tour (walkthrough plan, part 1), on the settings overlay.
//
// A stop, for a screenshot (any id from ui/TourSteps.js):
//   preview.sh --config bench/preview/configs/tour.json --state \
//     bench/preview/states/showcase.json --scratch-data --size 1280x720 \
//     --wait 8 --arg your-agent --out /tmp/tour tour
// The whole tour with the keyboard alone, from About's Take the tour, and
// Resume after Esc ("keys"); Add one now and its naming ("addone"); the
// practice card's buttons ("practice"):
//   preview.sh --config bench/preview/configs/tour.json --state \
//     bench/preview/states/showcase.json --scratch-data --size 1280x720 \
//     --wait 60 --arg keys --out /tmp/tour tour
//   grep PREVIEW /tmp/tour.log; cat /tmp/tour.writes /tmp/tour.tour.json
// "each" opens every overlay stop in turn and checks what it lights and that
// its card covers none of it -- also with PREVIEW_WINDOW set to a small
// window and large text, where "keys" cannot click About's button.
// "naming" stops after Add one now, for a screenshot of the new agent's
// name and phrase lit. "handoff" (W2) checks the overlay hands the
// widget's stops over through the marker and takes back only its own.
// Every other drive walks the overlay's own stops alone: there is no
// widget here to take the bar's, the popup's and the readout's up.
//
// Nothing real is touched: settings go to the scratch shell.json, the
// marker to the scratch XDG_STATE_HOME, an added agent's folder to the
// scratch data folder.
import QtQuick
import QtTest
import Quickshell
import Quickshell.Io
import "plugin"
import "plugin/ui/TourSteps.js" as TourSteps

ShellRoot {
  Backdrop { }

  Settings {
    id: overlay
    readonly property string want: Quickshell.env("PREVIEW_ARG") || "welcome"
    readonly property bool driven: ["keys", "addone", "practice", "focus", "handoff"].indexOf(want) >= 0
    tourDrawn: want === "handoff" ? ["overlay", "bar", "popup", "hud"] : ["overlay"]
    Component.onCompleted: overlay.open('{"page":"' + (driven ? "about" : "overview") + '"}')

    property var keys: null
    function keyEvents() {
      if (!overlay.keys) overlay.keys = Qt.createQmlObject("import QtTest; TestEvent {}", overlay.pageScroll.contentItem)
      return overlay.keys
    }
    function key(k) { keyEvents().keyClick(k, Qt.NoModifier, -1) }
    TestEvent { id: input }

    property int passed: 0
    property int failed: 0
    function check(ok, what) {
      if (ok) passed++; else failed++
      console.warn("PREVIEW " + (ok ? "PASS " : "FAIL ") + what)
    }
    function done() { console.warn("PREVIEW DONE " + passed + " passed, " + failed + " failed") }
    function findIn(item, test) {
      if (!item || item.visible === false) return null
      if (test(item)) return item
      var kids = item.children || []
      for (var i = 0; i < kids.length; i++) {
        var hit = findIn(kids[i], test)
        if (hit) return hit
      }
      return null
    }
    function windowRoot() {
      var i = overlay.pageScroll
      while (i && i.parent) i = i.parent
      return i
    }
    function byName(name) { return findIn(windowRoot(), function(i) { return i.objectName === name }) }
    function click(item, label) {
      if (!item) { check(false, "found " + label); return }
      console.warn("PREVIEW click " + label)
      input.mouseClick(item, item.width / 2, item.height / 2, Qt.LeftButton, Qt.NoModifier, -1)
    }
    function focusName() {
      var f = overlay.pageScroll ? overlay.pageScroll.Window.activeFocusItem : null
      return f ? String(f.objectName || "") : ""
    }
    function stopId() { return overlay.tourActive ? TourSteps.STEPS[overlay.tourIndex].id : "" }

    property string writes: ""
    property string marker: ""
    Process {
      id: reader
      command: ["sh", "-c", "cat \"$PREVIEW_WRITES\" 2>/dev/null; echo '---MARKER---'; " +
                "cat \"$XDG_STATE_HOME/agentvoice/tour.json\" 2>/dev/null"]
      stdout: StdioCollector {
        onStreamFinished: {
          var parts = String(text).split("---MARKER---")
          overlay.writes = parts[0].trim()
          overlay.marker = (parts[1] || "").trim()
        }
      }
    }
    function readBack() { reader.running = true }
    function markerSays(status, step) {
      try { var d = JSON.parse(overlay.marker); return d.status === status && d.step === step }
      catch (e) { return false }
    }

    // The overlay's stops, in order, as the keyboard walk should meet them.
    readonly property var route: TourSteps.STEPS.filter(function(s) { return s.surface === "overlay" })
                                                 .map(function(s) { return s.id })
    property int at: 0
    property int step: 0
    property int warm: 0
    Timer {
      interval: 900
      repeat: true
      running: true
      onTriggered: {
        if (!overlay.store.loaded || ++overlay.warm < 4) return
        overlay.step++
        if (overlay.want === "keys") overlay.walkKeys()
        else if (overlay.want === "addone") overlay.addOne()
        else if (overlay.want === "practice") overlay.practiceButtons()
        else if (overlay.want === "focus") overlay.focusRules()
        else if (overlay.want === "handoff") overlay.handoff()
        else if (overlay.want === "each") overlay.eachStop()
        // Add one now pressed, for a screenshot of the naming.
        else if (overlay.want === "naming") {
          if (overlay.step === 1) overlay.startTour("add-agent")
          else if (overlay.step === 3) overlay.tourAddOne()
        }
        else if (overlay.step === 1) {
          overlay.startTour(overlay.want)
          // The last card as at the end of a whole tour of this overlay.
          if (overlay.want === "finished") {
            var seen = {}
            for (var i = 0; i < overlay.route.length; i++) seen[overlay.route[i]] = true
            overlay.tourSeen = seen
          }
        }
        else if (overlay.step === 4) overlay.shown()
      }
    }

    function shown() {
      check(stopId() === want, "showing " + want)
      var v = overlay.tourView
      check(v && (v.targets.length === 0 || v.practice || overlay.tourItems.length === v.targets.length),
            "lights " + (v ? v.targets.length : 0) + " control(s), found " + overlay.tourItems.length)
      check(overlay.tourNote === "", "and says nothing is missing (" + overlay.tourNote + ")")
      clearOfEachOther()
      done()
    }

    // The stop's card is inside the window and covers nothing it is about:
    // neither a lit control nor stop 8's practice card.
    function clearOfEachOther() {
      var card = byName("tourCard"), mark = byName("tourMark")
      if (!card || !mark || overlay.tourView.targets.length === 0 && !overlay.tourView.practice) return
      var c = card.mapToItem(mark, 0, 0, card.width, card.height)
      check(c.x >= 0 && c.y >= 0 && c.x + c.width <= mark.width && c.y + c.height <= mark.height,
            "the card is inside the window (" + Math.round(c.x) + "," + Math.round(c.y) + " " + Math.round(c.width) +
            "x" + Math.round(c.height) + " in " + Math.round(mark.width) + "x" + Math.round(mark.height) + ")")
      var others = overlay.tourView.practice ? [byName("practiceCard")] : overlay.tourItems
      for (var i = 0; i < others.length; i++) {
        var o = others[i].mapToItem(mark, 0, 0, others[i].width, others[i].height)
        check(c.x >= o.x + o.width || o.x >= c.x + c.width || c.y >= o.y + o.height || o.y >= c.y + c.height,
              "and not over " + others[i].objectName + " (" + Math.round(o.x) + "," + Math.round(o.y) + " " +
              Math.round(o.width) + "x" + Math.round(o.height) + ")")
        if (overlay.tourView.practice)
          check(o.x >= 0 && o.y >= 0 && o.x + o.width <= mark.width && o.y + o.height <= mark.height,
                "which is inside the window too")
      }
    }

    function eachStop() {
      // A lit control is looked for for about two seconds.
      if (step % 3 !== 0) return
      if (at > 0 && at <= route.length) {
        var v = overlay.tourView
        check(stopId() === route[at - 1], "at " + route[at - 1] + " (" + stopId() + ")")
        check(v && (v.practice || overlay.tourItems.length === v.targets.length) && overlay.tourNote === "",
              route[at - 1] + " lights " + (v ? v.targets.length : 0) + ", found " + overlay.tourItems.length +
              " " + overlay.tourNote)
        clearOfEachOther()
      }
      if (at < route.length) { startTour(route[at]); at++; return }
      if (at === route.length) { done(); at++ }
    }

    function walkKeys() {
      if (step === 1) {
        check(byName("takeTour") !== null, "About has Take the tour")
        click(byName("takeTour"), "Take the tour")
        return
      }
      if (step === 2) {
        check(stopId() === "welcome", "it starts at the welcome (" + stopId() + ")")
        check(focusName() === "tourCard", "and the card has the keyboard (" + focusName() + ")")
        key(Qt.Key_Return)
        at = 1
        return
      }
      // One stop per tick: check it, then Enter (Right on odd stops).
      if (at < route.length) {
        var id = route[at]
        if (id === "finished") {
          check(stopId() === "finished", "Enter walked every overlay stop to the end")
          var lines = overlay.tourRecap
          check(lines.indexOf("Reading a permission card") >= 0 && lines.indexOf("The pages that can wait") >= 0,
                "the recap lists what was shown (" + lines.join(" | ") + ")")
          check(lines.indexOf("The bar icon and its colours") < 0, "and not what was not")
          key(Qt.Key_Left)
          at = 100
          return
        }
        check(stopId() === id, "at " + id + " (" + stopId() + ")")
        var v = overlay.tourView
        check(v.practice || overlay.tourItems.length === v.targets.length,
              id + " lights " + v.targets.length + ", found " + overlay.tourItems.length)
        check(focusName() === "tourCard", id + ": the card has the keyboard (" + focusName() + ")")
        clearOfEachOther()
        key(at % 2 === 0 ? Qt.Key_Return : Qt.Key_Right)
        at++
        return
      }
      if (at === 100) {
        check(stopId() === "later", "Left goes back a stop (" + stopId() + ")")
        key(Qt.Key_Escape)
        at = 101
        return
      }
      if (at === 101) {
        check(!overlay.tourActive && overlay.opened, "Esc ends the tour and leaves the overlay open")
        readBack()
        at = 102
        return
      }
      if (at === 102) {
        check(markerSays("ended", "later"), "the marker says ended, at that stop (" + marker + ")")
        goTo("about", "")
        at = 103
        return
      }
      if (at === 103) {
        check(byName("resumeTour") !== null, "About offers Resume tour")
        click(byName("resumeTour"), "Resume tour")
        at = 104
        return
      }
      if (at === 104) {
        check(stopId() === "later", "and it picks up there (" + stopId() + ")")
        key(Qt.Key_Return)
        at = 105
        return
      }
      if (at === 105) {
        key(Qt.Key_Return)
        at = 106
        return
      }
      if (at === 106) {
        check(!overlay.tourActive && page === "overview", "Finish ends it on the Overview")
        readBack()
        at = 107
        return
      }
      if (at === 107) {
        check(markerSays("done", "finished"), "the marker says done (" + marker + ")")
        check(writes.indexOf("bar set") < 0, "the whole walk wrote no setting (" + writes + ")")
        done()
        at = 200
      }
    }

    function addOne() {
      switch (step) {
      case 1: startTour("add-agent"); break
      case 3:
        check(page === "agents" && overlay.tourItems.length === 1, "Add an agent is lit")
        click(byName("tourAddOne"), "Add one now")
        break
      case 6:
        check(overlay.tourNaming && overlay.tourNewAgent !== "", "the tour waits while it is named (" + overlay.tourNewAgent + ")")
        check(overlay.tourView.title === "Name it, and give it a phrase", "and says so")
        check(overlay.tourItems.length === 1 && overlay.tourItems[0].objectName === "agentIdentity",
              "lighting the new agent's identity")
        var strip = byName("agent-" + overlay.tourNewAgent)
        var inStrip = false
        for (var a = overlay.tourItems[0]; a; a = a.parent) if (a === strip) inStrip = true
        check(inStrip, "the new one's, not the main agent's")
        check(byName("tourNext") && byName("tourNext").text === "Done naming ›", "with Done naming")
        readBack()
        break
      case 7:
        check(writes.split("\n").filter(function(l) { return l.indexOf("bar set") >= 0 && l.indexOf("voiceAgents") >= 0 }).length === 1,
              "Add one now saved one agent, the way the page's own button does (" + writes + ")")
        click(byName("tourNext"), "Done naming")
        break
      case 9:
        check(stopId() === "agent-details", "Done naming goes on to who the agent is (" + stopId() + ")")
        done()
        break
      }
    }

    // Where the keyboard goes: Esc from the practice card's Deny, a lit
    // field saved, a real card arriving and answered, the tour ending.
    function focusRules() {
      switch (step) {
      case 1: startTour("practice-card"); break
      case 3:
        byName("practiceDeny").forceActiveFocus()
        key(Qt.Key_Escape)
        break
      case 4:
        check(!overlay.tourActive, "Esc with the practice card's Deny focused ends the tour")
        check(focusName() === "settingsCard", "and the keyboard goes back to the overlay (" + focusName() + ")")
        startTour("your-agent")
        break
      case 6:
        var field = findIn(overlay.tourItems[0], function(i) { return i.placeholderText !== undefined && i.activeFocusOnTab === true })
        check(field !== null, "the lit Identity has a name field")
        field.forceActiveFocus()
        overlay.put("mainName", "Claudia")
        break
      case 8:
        var f = overlay.pageScroll.Window.activeFocusItem
        check(f && overlay.tourItems[0] && (function() { for (var a = f; a; a = a.parent) if (a === overlay.tourItems[0]) return true; return false })(),
              "saving a lit field leaves the keyboard in it (" + focusName() + ")")
        // A real card arriving: the overlay switches to it.
        overlay.mode = "permission"
        break
      case 9:
        check(byName("tourCard") === null, "a real card hides the tour")
        check(focusName() === "settingsCard", "and the real card has the keyboard, so Esc is Deny (" + focusName() + ")")
        overlay.hideCard()
        break
      case 11:
        check(overlay.mode === "settings" && overlay.tourActive && stopId() === "your-agent",
              "answered, the tour comes back at the same stop (" + overlay.mode + ", " + stopId() + ")")
        check(focusName() === "tourCard", "with its card holding the keyboard (" + focusName() + ")")
        overlay.goTo("voice", "")
        break
      case 12:
        check(!overlay.tourActive, "a page reached some other way ends the tour there")
        done()
        break
      }
    }

    function markerJson() {
      try { return JSON.parse(overlay.marker) } catch (e) { return {} }
    }
    function handoff() {
      switch (step) {
      case 1: startTour("welcome"); break
      case 2:
        check(stopId() === "welcome", "the tour starts at the welcome")
        overlay.tourNext()
        break
      case 3:
        check(!overlay.tourActive && !overlay.opened, "Next hands stop 2 to the widget and closes the overlay")
        readBack()
        break
      case 4:
        var m = markerJson()
        check(m.status === "open" && m.step === "bar-icon", "the marker says bar-icon, open (" + overlay.marker + ")")
        check(Date.now() - Date.parse(m.at) < 10000, "written just now, so the widget takes it up")
        check(JSON.stringify(m.seen) === '["welcome","bar-icon"]', "with what was seen (" + JSON.stringify(m.seen) + ")")
        check(overlay.writes.indexOf("bar set") < 0, "and nothing was written to the settings")
        overlay.open('{"page":"overview","tour":"practice-card","seen":["welcome","bar-icon","mute","nope"],"heard":true}')
        break
      case 6:
        check(overlay.opened && stopId() === "practice-card", "the widget hands stop 8 back (" + stopId() + ")")
        check(overlay.tourSeen["mute"] === true && overlay.tourSeen["nope"] === undefined && overlay.tourHeard,
              "with what it had seen and heard")
        check(byName("practiceCard") !== null, "and the practice card is drawn")
        overlay.tourBack()
        break
      case 7:
        check(!overlay.tourActive && !overlay.opened, "Back from 8 hands stop 7 to the readout")
        readBack()
        break
      case 8:
        check(markerSays("open", "readout"), "the marker says readout, open (" + overlay.marker + ")")
        overlay.open('{"page":"overview","tour":"mute"}')
        break
      case 10:
        check(overlay.opened && !overlay.tourActive, "a summons naming a widget stop does not start the tour here")
        done()
        break
      }
    }

    function practiceButtons() {
      switch (step) {
      case 1: startTour("practice-card"); break
      case 3:
        check(byName("practiceCard") !== null, "the practice card is drawn")
        check(byName("practiceDeny") && byName("practiceDeny").selected === true, "with Deny the lit button")
        check(mode === "settings" && !overlay.request.id, "and no real card is up")
        var allow = findIn(byName("practiceCard"), function(i) { return i.text === "Allow once" && i.clicked !== undefined })
        click(allow, "Allow once on the practice card")
        break
      case 5:
        check(stopId() === "your-agent", "its Allow once only moved the tour on (" + stopId() + ")")
        readBack()
        break
      case 6:
        check(writes.indexOf("permit") < 0 && writes.indexOf("bar set") < 0,
              "and sent nothing, wrote nothing (" + writes + ")")
        done()
        break
      }
    }
  }
}
