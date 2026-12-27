// The Agents page in a short and a tall window: the roster full or slim, and
// what must hold while the window changes under it. PASS/FAIL lines.
//
//   PREVIEW_WINDOW='{"version":1,"width":880,"height":1100,"text":100}' \
//   headless.sh --state bench/preview/states/showcase.json --scratch-data \
//     --config bench/preview/configs/agents8.json --size 1100x1200 --wait 10 \
//     --arg '{"checks":true}' --out "$MYTMP/shot" fit
//
// "agent", "tab" choose what is open; "checks": false only draws it, "focus"
// puts the keyboard on an agent's card, "hover" the pointer on a named item.
import QtQuick
import QtTest
import Quickshell
import qs.Commons
import "plugin"

ShellRoot {
  Backdrop { }

  Settings {
    id: overlay
    readonly property var want: {
      try { return JSON.parse(Quickshell.env("PREVIEW_ARG") || "{}") } catch (e) { return ({}) }
    }
    Component.onCompleted: overlay.open(JSON.stringify({ page: want.page || "agents",
                                                         agent: want.agent || "", tab: want.tab || "" }))
    TestEvent { id: input }
    property var keys: null
    function key(k, mods) {
      if (!keys) keys = Qt.createQmlObject("import QtTest; TestEvent {}", pageScroll.contentItem)
      keys.keyClick(k, mods === undefined ? Qt.NoModifier : mods, -1)
    }
    function check(ok, label) { console.warn("PREVIEW " + (ok ? "PASS " : "FAIL ") + label) }
    function seek(item, test) {
      if (!item || item.visible === false) return null
      if (test(item)) return item
      for (var i = 0; i < item.children.length; i++) {
        var hit = seek(item.children[i], test)
        if (hit) return hit
      }
      return null
    }
    function part(name) { return seek(pageScroll.Window.contentItem, function(i) { return i.objectName === name }) }
    function agentsPage() { return seek(pageScroll, function(i) { return i.reslim !== undefined }) }
    function box(item) { return item.mapToItem(pageScroll, 0, 0, item.width, item.height) }
    // Inside the roster's own width, clear of its ends.
    function seen(id) {
      var card = part("roster-" + id), r = part("roster")
      if (!card) return false
      var a = card.mapToItem(r, 0, 0, card.width, card.height)
      return a.x >= -1 && a.x + a.width <= r.width + 1
    }
    function setHeight(h) { overlay["windowWidth"] = Math.round(want.width || 880); overlay["windowHeight"] = h }
    property int at: 0
    property var typed: null
    property int flips: 0
    property var page: null
    Timer {
      interval: 600; running: true; repeat: true
      onTriggered: {
        overlay.at += 1
        try { overlay.step(overlay.at) }
        catch (e) { overlay.check(false, "step " + overlay.at + " " + e) }
        if (overlay.at > 14) stop()
      }
    }
    function step(n) {
      page = agentsPage()
      if (!page) return
      if (n === 1) page.slimChanged.connect(function() { overlay.flips++ })
      var r = part("roster")
      if (n === 2) {
        console.warn("PREVIEW NOTE slim " + page.slim + " view " + Math.round(page.viewHeight) + " room " + Math.round(page.tabRoom)
                     + " roster " + Math.round(r.width) + "x" + Math.round(r.height) + " tab from " + Math.round(box(part("detailsTabs") || r).y))
      }
      if (n === 3 && want.focus) part("roster-" + want.focus).forceActiveFocus()
      if (n === 3 && want.hover) {
        var h = part(want.hover)
        input.mouseMove(h, h.width / 2, h.height / 2, -1, Qt.NoButton, Qt.NoModifier)
      }
      if (!want.checks) return
      var ids = ["main"].concat(voiceAgents.map(function(a) { return agentId(a) }))
      if (n === 2) { setHeight(1100) }
      else if (n === 3) {
        check(!page.slim, "tall: full cards")
        detailsTab = "personality"
      } else if (n === 4) {
        typed = seek(part("agent-main"), function(i) { return i.cursorRectangle !== undefined && i.readOnly !== true })
        typed.forceActiveFocus()
        key(Qt.Key_Q); key(Qt.Key_Z)
        flips = 0
        setHeight(600)
      } else if (n === 5) {
        check(page.slim && flips === 1, "short: slim, one change (" + page.slim + " " + flips + ")")
        check(typed.Window.activeFocusItem === typed && typed.text.indexOf("qz") >= 0, "the box keeps the focus and what was typed")
        var y = box(typed).y
        check(y >= -typed.height && y <= pageScroll.height, "and is in view: " + Math.round(y))
        check(r.height <= Style.space(80), "one slim row: " + Math.round(r.height))
        // Held at the edge, a drag jitters: no flicker.
        var edge = 600
        while (edge < 1100) { setHeight(edge); if (page.tabRoom >= Style.space(360)) break; edge += 4 }
        flips = 0
        for (var j = 0; j < 6; j++) setHeight(edge + (j % 2 ? 6 : -6))
        check(flips <= 1, "jitter at the edge changes the roster " + flips + " times")
        setHeight(600)
        pageScroll.contentY = 0
      } else if (n === 6) {
        var over = part("roster-main")
        input.mouseWheel(over, over.width / 2, over.height / 2, Qt.NoButton, Qt.NoModifier, 0, -120, -1)
      } else if (n === 7) {
        check(pageScroll.contentY > 0, "the wheel over the slim row still scrolls the page: " + Math.round(pageScroll.contentY))
        pageScroll.contentY = 0
        detailsTab = "setup"
        part("roster-main").forceActiveFocus()
        key(Qt.Key_BracketLeft)
      } else if (n === 8) {
        check(seen(ids[ids.length - 1]), "[ to the last agent scrolls it into view")
        check(seen("main") || ids.length > 1, "and All stays")
        check(!!part("roster-all"), "All is there")
        // Every card by Tab.
        part("roster-all").forceActiveFocus()
        var missed = []
        for (var t = 0; t < 40; t++) {
          key(Qt.Key_Tab)
          var it = pageScroll.Window.activeFocusItem
          if (it && String(it.objectName).indexOf("roster-") === 0 && !seen(it.objectName.slice(7))) missed.push(it.objectName)
          if (it && it.objectName === "addAgent") break
        }
        check(missed.length === 0, "Tab keeps each focused card in view " + missed.join(" "))
        // And back again, the switches too.
        missed = []
        for (var u = 0; u < 40; u++) {
          key(Qt.Key_Backtab, Qt.ShiftModifier)
          var on = pageScroll.Window.activeFocusItem
          if (on && on.objectName === "roster-all") break
          var card = on && on.objectName === "agent-enabled" ? on : null
          while (card && String(card.objectName).indexOf("roster-") !== 0) card = card.parent
          if (card && !seen(card.objectName.slice(7))) missed.push(card.objectName + " switch")
        }
        check(missed.length === 0, "Shift+Tab never leaves a focused switch out of sight " + missed.join(" "))
      } else if (n === 9) {
        page.pick(-1)
      } else if (n === 10) {
        var strip = part("roster-main").parent.parent.parent
        strip.contentX = strip.contentWidth - strip.width
      } else if (n === 11) {
        check(seen("main"), "scrolled to the end, the chosen card stays in view")
        var sw = seek(part("roster-" + ids[ids.length - 1]), function(i) { return i.objectName === "agent-enabled" })
        check(!!sw, "a slim card keeps its switch")
        setHeight(1100)
      } else if (n === 12) {
        check(!page.slim, "tall again: full cards")
        // The width dragged through the column edges, held at each.
        flips = 0
        var worst = 0
        for (var wide = 560; wide <= 1600; wide += 20) {
          overlay["windowWidth"] = wide
          overlay["windowHeight"] = 800
          var before = flips
          for (var k = 0; k < 6; k++) overlay["windowWidth"] = wide + (k % 2 ? 4 : -4)
          worst = Math.max(worst, flips - before)
        }
        check(worst <= 1, "a jitter in the width changes the roster at most once: " + worst)
      }
    }
  }
}
