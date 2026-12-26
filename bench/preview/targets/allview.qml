// Agents -> All: the order, the trash and the leftover folders, and that a
// question armed for one agent does not outlive it. Driven by synthetic
// events (QtTest) through the real page and the real `agentvoice agents`
// over scratch folders:
//
//   headless.sh --config bench/preview/configs/agents8.json --scratch-data \
//     --state bench/preview/states/agents.json --wait 45 --out /tmp/a allview
//   grep PREVIEW /tmp/a.log
import QtQuick
import QtTest
import Quickshell
import Quickshell.Io
import "plugin"

ShellRoot {
  Backdrop { }

  Settings {
    id: overlay
    Component.onCompleted: overlay.open('{"page":"agents","tab":"all"}')
    TestEvent { id: input }
    // Tall, so nothing that is dragged sits outside the card.
    Timer {
      interval: 300; running: true
      onTriggered: {
        for (var i = overlay.pageScroll; i; i = i.parent)
          if (i.objectName === "settingsCard") { i.width = 880; i.height = 1360; return }
      }
    }

    property int passed: 0
    property int failed: 0
    function check(ok, what) {
      if (ok) passed++; else failed++
      console.warn("PREVIEW " + (ok ? "PASS " : "FAIL ") + what)
    }
    function find(item, test) {
      if (!item || item.visible === false || item.opacity === 0) return null
      if (test(item)) return item
      var kids = item.children || []
      for (var i = 0; i < kids.length; i++) {
        var hit = find(kids[i], test)
        if (hit) return hit
      }
      return null
    }
    function all(item, test, out) {
      out = out || []
      if (!item || item.visible === false || item.opacity === 0) return out
      if (test(item)) out.push(item)
      var kids = item.children || []
      for (var i = 0; i < kids.length; i++) all(kids[i], test, out)
      return out
    }
    function content() { return overlay.pageScroll ? overlay.pageScroll.contentItem : null }
    function click(item, label) {
      if (!item) { check(false, "found " + label); return }
      var flick = overlay.pageScroll
      if (flick && content()) {
        var y = item.mapToItem(content(), 0, 0).y
        flick.contentY = Math.max(0, Math.min(y - 120, flick.contentHeight - flick.height))
      }
      console.warn("PREVIEW click " + label)
      input.mouseClick(item, item.width / 2, item.height / 2, Qt.LeftButton, Qt.NoModifier, -1)
    }
    property var keys: null
    function keyClick(k) {
      // Inside an Item of the overlay's window, so key events find it.
      if (!overlay.keys) overlay.keys = Qt.createQmlObject("import QtTest; TestEvent {}", overlay.pageScroll.contentItem)
      overlay.keys.keyClick(k, Qt.NoModifier, -1)
    }
    // Every visible Text on the page holding `s`.
    function drawn(s) {
      return all(content(), function(i) {
        return i.textFormat !== undefined && i.text !== undefined && String(i.text).indexOf(s) >= 0
      }).length
    }
    function button(text) {
      return find(content(), function(i) { return i.clicked !== undefined && String(i.text) === text })
    }
    function page() { return find(content(), function(i) { return i.placeAt !== undefined }) }
    function grip(name) {
      return find(content(), function(i) {
        return String(i.Accessible.name || "").indexOf("Move " + name + ":") === 0 })
    }
    function order() {
      return overlay.voiceAgents.map(function(a) { return overlay.agentId(a) }).join(" ")
    }
    function armed() { return all(content(), function(i) { return i.armed === true }).length }
    property string writes: ""
    FileView {
      id: writesFile
      path: Quickshell.env("PREVIEW_WRITES") || "/nonexistent"
      printErrors: false
      onLoaded: overlay.writes = text()
    }

    property int step: 0
    property int warm: 0
    Timer {
      interval: 1500
      repeat: true
      running: true
      onTriggered: {
        if (!overlay.store.loaded || ++overlay.warm < 3) return
        overlay.step++
        switch (overlay.step) {
        case 1:
          overlay.check(overlay.order() === "sora hazel echo-local nova atlas max sage", "the order as saved")
          overlay.check(overlay.grip("Theo") === null, "the main agent has no handle")
          overlay.grip("Sora").forceActiveFocus()
          overlay.keyClick(Qt.Key_Down)
          break
        case 2:
          overlay.check(overlay.order() === "hazel sora echo-local nova atlas max sage", "Down moves Sora one down")
          overlay.check(overlay.grip("Sora").activeFocus, "and the focus follows her")
          overlay.keyClick(Qt.Key_Down)
          break
        case 3:
          overlay.check(overlay.order() === "hazel echo-local sora nova atlas max sage", "and again")
          overlay.keyClick(Qt.Key_Up)
          break
        case 4:
          overlay.check(overlay.order() === "hazel sora echo-local nova atlas max sage", "Up moves her back")
          var from = overlay.grip("Atlas"), to = overlay.grip("Hazel")
          var at = to.mapToItem(from, to.width / 2, 2)
          input.mousePress(from, from.width / 2, from.height / 2, Qt.LeftButton, Qt.NoModifier, -1)
          input.mouseMove(from, at.x, at.y + 4, -1, Qt.LeftButton, Qt.NoModifier)
          input.mouseMove(from, at.x, at.y, -1, Qt.LeftButton, Qt.NoModifier)
          input.mouseRelease(from, at.x, at.y, Qt.LeftButton, Qt.NoModifier, -1)
          break
        case 5:
          overlay.check(overlay.order() === "atlas hazel sora echo-local nova max sage", "dragged to the top: " + overlay.order())
          // Down: the one dragged lands on the row it is let go over.
          var h = overlay.grip("Atlas"), low = overlay.grip("Sora")
          var down = low.mapToItem(h, low.width / 2, low.height / 2)
          input.mousePress(h, h.width / 2, h.height / 2, Qt.LeftButton, Qt.NoModifier, -1)
          input.mouseMove(h, down.x, down.y, -1, Qt.LeftButton, Qt.NoModifier)
          input.mouseRelease(h, down.x, down.y, Qt.LeftButton, Qt.NoModifier, -1)
          overlay.check(overlay.order() === "hazel sora atlas echo-local nova max sage", "dragged down: " + overlay.order())
          overlay.folders.move(2, 0)
          writesFile.reload()
          break
        case 6:
          var lines = overlay.writes.split("\n").filter(function(l) {
            return l.indexOf("bar set duaneoca.agentvoice voiceAgents ") === 0 })
          overlay.check(lines.length >= 4, "one write a move: " + lines.length)
          var s = overlay.voiceAgents.filter(function(a) { return a.id === "sora" })[0]
          overlay.check(s && s.futureField !== undefined && s.model === "sonnet", "nothing in an entry changes")
          overlay.folders.create("sora")
          overlay.folders.create("ghost")
          overlay.goTo("agents", "sora", "advanced")
          break
        case 7:
          break
        case 8:
          overlay.click(overlay.button("⚠ Remove"), "Remove Sora")
          break
        case 9:
          overlay.check(overlay.armed() === 1, "Remove asks")
          overlay.goTo("agents", "hazel", "advanced")
          break
        case 10:
          overlay.check(overlay.armed() === 0, "another agent: the question is gone")
          overlay.goTo("agents", "sora", "advanced")
          break
        case 11:
          overlay.click(overlay.button("⚠ Reset to defaults"), "Reset Sora")
          break
        case 12:
          overlay.check(overlay.armed() === 1, "Reset asks")
          overlay.folders.move(2, 0)
          break
        case 13:
          overlay.check(overlay.armed() === 0, "a change of place: the question is gone")
          overlay.click(overlay.button("⚠ Remove"), "Remove Sora")
          break
        case 14:
          overlay.click(overlay.button("Remove"), "confirm Remove")
          break
        case 15:
          break
        case 16:
          overlay.check(overlay.order() === "atlas hazel echo-local nova max sage", "Sora is removed, and only Sora: " + overlay.order())
          overlay.goTo("agents", "", "all")
          break
        case 17:
          break
        case 18:
          overlay.check(overlay.drawn("Sora") >= 1 && overlay.button("Restore") !== null, "the trash has her")
          overlay.check(overlay.drawn("Folders with no agent") === 1 && overlay.drawn("ghost") >= 1, "the leftover folder is listed")
          overlay.click(overlay.button("⚠ Move to trash"), "Move ghost")
          break
        case 19:
          overlay.check(overlay.drawn("Move ghost to the trash?") === 1, "it asks, by name")
          overlay.click(overlay.button("Cancel"), "Cancel")
          break
        case 20:
          overlay.check(overlay.folders.orphans.join() === "ghost", "Cancel moved nothing")
          overlay.click(overlay.button("⚠ Move to trash"), "Move ghost")
          break
        case 21:
          overlay.click(overlay.button("Move"), "confirm Move")
          break
        case 22:
          break
        case 23:
          overlay.check(overlay.folders.orphans.length === 0 && overlay.drawn("ghost  (a folder no agent used)") === 1,
                        "it is in the trash")
          var rb = overlay.find(overlay.content(), function(i) {
            return i.clicked !== undefined && String(i.accessibleName) === "Restore Sora" })
          overlay.click(rb, "Restore Sora")
          break
        case 24:
          break
        case 25:
          break
        case 26:
          writesFile.reload()
          break
        case 27:
          overlay.check(overlay.order().split(" ").indexOf("sora") >= 0, "Restore puts her back: " + overlay.order())
          console.warn("PREVIEW DONE " + overlay.passed + " passed, " + overlay.failed + " failed")
          break
        }
      }
    }
  }
}
