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
// for screenshots at another --size or --theme. --arg "open NAME [TEXT]" opens
// the grid's note NAME from its row with the text at TEXT percent, and checks
// what is in view, that no two headings touch and where the keyboard is;
// "new" for NAME starts a new note; a third word "close" closes it by keys;
// "switch" types in it and clicks the first note, "refuse" the same with more
// text than a note holds; "gone" searches with the note open while it is deleted.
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
                     : overlay.opening ? '{"page":"communal","tab":"notes"}'
                     : overlay.arg === "endpoint" ? '{"page":"agents","agent":"echo-local","tab":"notes"}'
                     : '{"page":"agents","agent":"main","tab":"notes"}')
        if (overlay.arg === "") runner.start()
        if (overlay.opening) opener.start()
      }
    }

    // --- an open note, from its row
    readonly property var words: overlay.arg.split(" ")
    readonly property bool opening: words[0] === "open"
    function span(i) { var y = i.mapToItem(overlay.pageScroll, 0, 0).y; return [Math.round(y), Math.round(y + i.height)] }
    function inView(i) { var s = span(i); return s[0] >= -1 && s[1] <= overlay.pageScroll.height + 1 }
    function editor() { return find(content(), function(i) { return i.noteHome !== undefined && i.isOpen === true }) }
    function focused() { return overlay.pageScroll.Window.activeFocusItem }
    // Every heading over the grid, and whether one runs into the next.
    function headings() {
      var g = grid(), out = []
      var walk = function(i) {
        if (!i || i.visible === false) return
        if (i.text !== undefined && i.paintedWidth !== undefined && i.text !== "") {
          var x = i.mapToItem(g, (i.width - i.paintedWidth) / 2, 0).x
          out.push([i.text, x, x + i.paintedWidth])
        }
        for (var k = 0; k < i.children.length; k++) walk(i.children[k])
      }
      var every = find(g, function(i) { return i.text === "Every agent" && i.accessibleName === undefined })
      walk(every.parent)
      var row = find(g, function(i) { return i.contentX !== undefined && i.flickableDirection !== undefined && i.snap !== undefined })
      var last = [], left = row.mapToItem(g, 0, 0).x
      for (var c = 0; c < g.agents.length; c++) {
        var link = find(row, function(i) { return i.accessibleName === "Open " + g.agents[c].label + "'s notes" })
        var x = link.mapToItem(g, (link.width - link.paintedWidth) / 2, 0).x
        if (x >= left - 1 && x < left + row.width) last.push([link.text, x, x + link.paintedWidth])
      }
      var all = last.concat(out.slice(0, 1)), near = 1e9
      for (var n = 1; n < all.length; n++) near = Math.min(near, all[n][1] - all[n - 1][2])
      return { shown: last.length, near: Math.round(near), cut: last.some(function(l) { return l[2] > left + row.width + 1 }) }
    }
    Process { id: remover }
    property int turn: 0
    property int tabs: 0
    Timer {
      id: opener
      interval: 1500
      repeat: true
      onTriggered: {
        var name = overlay.words[1], g = overlay.grid(), e = overlay.editor(), row, h
        switch (++overlay.turn) {
        case 1: if (overlay.words[2]) overlay.setWindowText(Number(overlay.words[2])); break
        case 2:
          if (name === "new") overlay.click(overlay.find(g, function(i) { return i.text === "New note" }), "New note")
          else overlay.click(overlay.named("Open " + name), name)
          break
        case 4:
          h = overlay.headings()
          overlay.check(h.near >= 5 && !h.cut, "headings apart: nearest " + h.near + ", " + h.shown + " of " + g.agents.length + " agents shown whole")
          overlay.check(e !== null, "it opened")
          if (!e) break
          overlay.check(overlay.span(e)[0] >= -1 && overlay.span(e)[0] < overlay.pageScroll.height / 2 || overlay.inView(e),
                        "the note is in view: " + overlay.span(e) + " of " + Math.round(overlay.pageScroll.height))
          if (name !== "new") {
            row = overlay.named("Open " + name)
            console.warn("PREVIEW NOTE its row is " + (overlay.inView(row) ? "in view" : "out of view") + " " + overlay.span(row) +
                         (e.x > 0 ? ", beside" : ", under the grid"))
          }
          overlay.check(overlay.focused() !== null && overlay.inView(overlay.focused()), "the focus is in view, on " + (overlay.focused().accessibleName || overlay.focused().Accessible.name))
          if (overlay.words[3] === "close" && name !== "new") overlay.click(overlay.named("Open " + name), name)   // again
          if (!overlay.words[3]) console.warn("PREVIEW DONE failed " + overlay.failed)
          break
        case 5:
          if (!overlay.words[3]) { running = false; break }
          if (overlay.words[3] === "gone") {
            var field = overlay.find(g, function(i) { return i.placeholderText === "Search every note" })
            field.forceActiveFocus()
            remover.command = ["bash", "-c", 'find "${PREVIEW_DATA:?}" -name "$1.md" -delete', "remove", name]   // the scratch data only
            remover.running = true
            overlay.turn = 20
            break
          }
          if (overlay.words[3] !== "close") {
            var area = overlay.find(e, function(i) { return i.placeholderText !== undefined && i.textFormat !== undefined })
            area.forceActiveFocus()
            area.text = overlay.words[3] === "switch" ? "Typed in the preview." : "x".repeat(20001)
            overlay.click(overlay.find(g, function(i) { return i.accessibleName !== undefined && i.accessibleName.indexOf("Open how-i-like") === 0 }), "the first note")
            overlay.turn = 10
            break
          }
          if (overlay.tabs === 0) overlay.check(overlay.inView(overlay.focused()) && overlay.focused().text === (name === "new" ? "" : name),
                                                "clicked again, it is shown again")
          // One Tab a tick: the page follows the focus after each.
          var close = overlay.find(e, function(i) { return i.text === "Close" && i.clicked !== undefined })
          if (close && !close.activeFocus && overlay.tabs++ < 8) { overlay.key(Qt.Key_Tab); overlay.turn--; break }
          overlay.check(close !== null && close.activeFocus, "Tab reaches Close, after " + overlay.tabs)
          break
        case 6:
          overlay.check(overlay.inView(overlay.focused()), "and it is in view")
          overlay.key(Qt.Key_Return)
          break
        case 7:
          overlay.check(e === null, "Enter closes it")
          var f = overlay.focused()
          overlay.check(f !== null && (name === "new" ? f.text === "New note" : f.accessibleName === "Open " + name) && overlay.inView(f), "the keyboard is back on its row, in view")
          console.warn("PREVIEW DONE failed " + overlay.failed)
          running = false
          break
        case 26:
          overlay.check(e === null, "a note that went is closed")
          var where = overlay.focused()
          overlay.check(where === null || where.text !== "New note", "and the keyboard was not taken to New note")
          console.warn("PREVIEW DONE failed " + overlay.failed)
          running = false
          break
        case 13:
          var at = overlay.focused(), told = overlay.find(e, function(i) { return i.objectName === "noteNote" })
          if (overlay.words[3] === "switch") {
            overlay.check(e !== null && e.noteName.indexOf("how-i-like") === 0, "after its save the clicked note is open")
            overlay.check(at !== null && at.text === e.noteName && overlay.inView(at), "with the keyboard on its name, in view")
          } else {
            overlay.check(e !== null && e.noteName === name, "the first note stays")
            overlay.check(told !== null && overlay.inView(told), "and why is in view: " + (told ? told.text : "nothing"))
          }
          console.warn("PREVIEW DONE failed " + overlay.failed)
          running = false
        }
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
