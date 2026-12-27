// The two Notes screens in their other shapes: the "may write notes" switch
// of the main agent and of Sora, an agent whose program has no notes tools,
// and the grid with eight agents and many notes, its boxes walked by the
// arrows until the columns scroll.
//
//   headless.sh --state bench/preview/states/agents.json \
//     --config bench/preview/configs/agents8.json --scratch-data \
//     --wait 40 --out /tmp/me/n notes
//
// --arg grid stops on the grid, --arg endpoint on an endpoint agent's tab,
// for screenshots at another --size or --theme.
import QtQuick
import QtTest
import Quickshell
import Quickshell.Io
import "plugin"

ShellRoot {
  Backdrop { }

  Settings {
    id: overlay
    readonly property string arg: Quickshell.env("PREVIEW_ARG") || ""
    Component.onCompleted: seed.running = true
    TestEvent { id: input }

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
    function content() { return overlay.pageScroll ? overlay.pageScroll.contentItem : null }
    function grid() { return find(content(), function(i) { return i.footnotes !== undefined && i.rows !== undefined }) }
    function panel() { return find(content(), function(i) { return i.mine !== undefined && i.others !== undefined }) }
    function named(name) { return find(content(), function(i) { return i.accessibleName === name }) }
    function click(item, label) {
      if (!item) { check(false, "found " + label); return }
      var flick = overlay.pageScroll
      var y = item.mapToItem(content(), 0, 0).y
      flick.contentY = Math.max(0, Math.min(y - 120, flick.contentHeight - flick.height))
      input.mouseClick(item, item.width / 2, item.height / 2, Qt.LeftButton, Qt.NoModifier, -1)
    }
    property var keys: null
    function key(k) {
      if (!keys) keys = Qt.createQmlObject("import QtTest; TestEvent {}", overlay.pageScroll.contentItem)
      keys.keyClick(k, Qt.NoModifier, -1)
    }

    Process {
      id: seed
      command: ["agentvoice", "agents", "migrate"]
      onRunningChanged: if (!running) {
        overlay.open(overlay.arg === "grid" ? '{"page":"communal","tab":"notes"}'
                     : overlay.arg === "endpoint" ? '{"page":"agents","agent":"echo-local","tab":"notes"}'
                     : '{"page":"agents","agent":"main","tab":"notes"}')
        if (overlay.arg === "") runner.start()
      }
    }

    property int step: 0
    Timer {
      id: runner
      interval: 2500
      repeat: true
      onTriggered: {
        var p = overlay.panel(), g = overlay.grid(), r, c, e
        switch (++overlay.step) {
        case 1:
          overlay.check(p !== null && p.mine.length === 2 && p.shared.length === 14, "Theo's tab: two of its own, fourteen shared")
          overlay.click(overlay.named("Theo may write notes"), "Theo's switch")
          break
        case 2:
          overlay.check(overlay.setting("mainNotesWrite", "allow") === "deny", "off writes mainNotesWrite = deny")
          overlay.click(overlay.named("Theo may write notes"), "Theo's switch")
          break
        case 3:
          overlay.check(overlay.setting("mainNotesWrite", "?") === "allow", "on puts it back")
          overlay.goTo("agents", "sora", "notes")
          break
        case 4:
          overlay.click(overlay.named("Sora may write notes"), "Sora's switch")
          break
        case 5:
          e = overlay.voiceAgents.filter(function(a) { return a.id === "sora" })[0]
          overlay.check(e !== undefined, "Sora's entry is there (" + JSON.stringify(e ? e.notesWrite : null) + ")")
          overlay.goTo("communal", "", "notes")
          break
        case 6:
          break
        case 7:
          overlay.check(g !== null && g.agents.length >= 8 && g.rows.length === 16,
                        "the grid has every agent and note (" + (g ? g.agents.length + " x " + g.rows.length : "none") + ")")
          c = overlay.named("Theo reads todo")
          overlay.check(c !== null && c.checked, "Theo reads todo")
          if (c) c.forceActiveFocus()
          for (var i = 0; i < 12; i++) overlay.key(Qt.Key_Right)
          break
        case 8:
          c = overlay.named("Every agent reads todo")
          overlay.check(c !== null && c.activeFocus, "the arrows reach Every agent")
          r = c ? c.mapToItem(g, 0, 0).x : -1
          overlay.check(c !== null && r >= 0 && r + c.width <= g.width + 1, "and it is scrolled into view (" + Math.round(r) + " of " + Math.round(g.width) + ")")
          console.warn("PREVIEW DONE passed " + overlay.passed + " failed " + overlay.failed)
          running = false
          break
        }
      }
    }
  }
}
