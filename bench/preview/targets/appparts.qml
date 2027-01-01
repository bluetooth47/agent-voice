// Every part of an application agent's settings page (ui/parts), worked.
//
//   PREVIEW_APPS=tests/fixtures/app-agents/v2/report.json#parts PREVIEW_AGENT=file-agent \
//     bench/preview/headless.sh --config bench/preview/configs/crew3.json \
//     --state bench/preview/states/apps3.json --scratch-data --size 1100x1000 \
//     --wait 100 --arg pointer --out /tmp/me/p appparts
//   grep PREVIEW /tmp/me/p.log; cat /tmp/me/p.changes
//
// PREVIEW_ARG:
//   pointer  each part changed with synthetic clicks and typing, and what was
//            saved read back from the report.
//   keyboard the same with keys alone, once the part has the focus.
//   back     with PREVIEW_APPCHANGE=stale (or locked): each refused, seen to
//            go back to what is saved, with why beside it. "back:keyboard" too.
//   quick    two changes one after the other, while the first is still being
//            saved (PREVIEW_APPCHANGE_DELAY=1), a loosening answered with
//            Cancel, and a watch's settings kept to that watch (FILE#five).
//   anyway   "Let my agents ask it anyway" (FILE#anyway, PREVIEW_AGENT=visualizer):
//            the whole warning, Cancel, a yes, and off again. "anyway:ask"
//            stops at the warning, for a picture.
//   held     what waits for a yes (FILE#anyway, PREVIEW_HOLD=marks,
//            PREVIEW_APPCHANGE_DELAY=1): "Read its warning first" opens Access
//            on that agent, and a change left behind by picking another agent
//            is said.
import QtQuick
import QtTest
import Quickshell
import Quickshell.Io
import "plugin"

ShellRoot {
  Backdrop { }

  Settings {
    id: overlay
    readonly property var arg: (Quickshell.env("PREVIEW_ARG") || "pointer").split(":")
    readonly property bool refusing: arg[0] === "back"
    readonly property bool keysOnly: arg[0] === "keyboard" || arg[1] === "keyboard"
    Component.onCompleted: overlay.open(JSON.stringify({ page: "appagents", agent: Quickshell.env("PREVIEW_AGENT") || "" }))

    property int passed: 0
    property int failed: 0
    property bool done: false
    function check(ok, what) {
      if (ok) passed++; else failed++
      console.warn("PREVIEW " + (ok ? "PASS " : "FAIL ") + what)
    }
    function finishAll() {
      done = true
      console.warn("PREVIEW DONE " + passed + " passed, " + failed + " failed")
    }
    function windowRoot() { var i = overlay.pageScroll; while (i && i.parent) i = i.parent; return i }
    function findIn(item, test) {
      if (!item || item.visible === false) return null
      if (test(item)) return item
      var kids = item.children || []
      for (var i = 0; i < kids.length; i++) { var hit = findIn(kids[i], test); if (hit) return hit }
      return null
    }
    function named(name) { return findIn(overlay.windowRoot(), function(i) { return i.objectName === name }) }
    function focused() { return overlay.pageScroll.Window.activeFocusItem }
    function reveal(item) {
      var f = overlay.pageScroll, y = item.mapToItem(f.contentItem, 0, 0).y
      f.contentY = Math.max(0, Math.min(y - 200, f.contentHeight - f.height))
    }
    TestEvent { id: mouse }
    property var keys: null
    function key(k, mod) {
      if (!overlay.keys) overlay.keys = Qt.createQmlObject("import QtTest; TestEvent {}", overlay.pageScroll.contentItem)
      overlay.keys.keyClick(k, mod === undefined ? Qt.NoModifier : mod, -1)
    }
    function type(text) {
      overlay.key(Qt.Key_A, Qt.ControlModifier)
      overlay.key(Qt.Key_Delete)
      for (var i = 0; i < text.length; i++) overlay.keys.keyClickChar(text[i], Qt.NoModifier, -1)
    }
    function click(item, x) {
      if (!item) { overlay.check(false, "there is something to click"); return }
      if (overlay.inPage(item)) overlay.reveal(item)
      mouse.mouseClick(item, x === undefined ? item.width / 2 : x, item.height / 2, Qt.LeftButton, Qt.NoModifier, -1)
    }
    function inPage(item) { for (var a = item; a; a = a.parent) if (a === overlay.pageScroll.contentItem) return true; return false }
    // A press of a button or a switch: a click, or the focus and Space.
    function press(name) {
      var it = overlay.named(name)
      if (!it) { overlay.check(false, name + " is there"); return }
      if (!overlay.keysOnly) { overlay.click(it); return }
      overlay.check(it.activeFocusOnTab === true, name + " takes Tab")
      it.forceActiveFocus()
      overlay.key(Qt.Key_Space)
    }
    function withText(inside, text) {
      return findIn(inside, function(i) { return i.text === text && i.clicked !== undefined })
             || findIn(inside, function(i) { return i.text === text })
    }
    // Into a line, and Enter.
    function fill(name, text) {
      var it = overlay.named(name)
      if (!it) { overlay.check(false, name + " is there"); return }
      if (overlay.keysOnly) it.forceActiveFocus(); else overlay.click(it)
      overlay.type(text)
    }
    function line(name, text) { overlay.fill(name, text); overlay.key(Qt.Key_Return) }
    // What takes Tab in it.
    function stops(name) { return findIn(overlay.named(name), function(i) { return i.activeFocusOnTab === true }) }

    readonly property var sec: overlay.named("appSections")
    // What each part is changed to, in the order they stand on the page.
    readonly property var steps: [
      { key: "neverTouch", want: ["~/Documents/taxes", "~/Documents/new one"], act: function() { overlay.press("add:neverTouch"); overlay.line("typed:neverTouch", "~/Documents//new one/") } },
      { key: "lookIn", want: [], act: function() { overlay.pressIn("entry:lookIn:0", "Remove") } },
      { key: "sites", want: ["wiki.archlinux.org", "example.org"], act: function() { overlay.press("add:sites"); overlay.line("typed:sites", "example.org") } },
      { key: "notes", want: ["old-one@4"], act: function() { overlay.press("note:notes:crew-demo@0") } },
      { key: "people", want: [["Theo", "theo@example.org"], ["Ana", ""], ["Sora", "s@example.org"]], act: function() {
          overlay.press("add:people"); overlay.fill("cell:people:0", "Sora"); overlay.line("cell:people:1", "s@example.org") } },
      { key: "on", want: false, act: function() { overlay.press("switch:on") } },
      { key: "depth", want: "names", act: function() {
          if (overlay.keysOnly) { overlay.stops("choice:depth").forceActiveFocus(); overlay.key(Qt.Key_Left); overlay.key(Qt.Key_Return) }
          else overlay.click(overlay.withText(overlay.named("choice:depth"), "Names only")) } },
      { key: "recent", want: "year", act: function() {
          overlay.press("menu:recent") }, then: function() {
          if (overlay.keysOnly) { overlay.key(Qt.Key_Down); overlay.key(Qt.Key_Return) }
          else overlay.click(overlay.withText(overlay.windowRoot(), "The past year")) } },
      { key: "limit", want: 4, act: function() {
          var sl = overlay.named("slider:limit")
          if (overlay.keysOnly) { sl.forceActiveFocus(); overlay.key(Qt.Key_Left) }
          else overlay.click(sl, sl.knobSize / 2 + (sl.width - sl.knobSize) * 3 / 19) } },
      { key: "most", want: 25, act: function() { overlay.line("field:most", "25") } },
      { key: "saveTo", want: "~/Pictures/agent-visuals/a", act: function() { overlay.pressIn("folder:saveTo", "Change"); overlay.line("typed:saveTo", "~/Pictures/agent-visuals/a") } },
      { key: "tone", want: "dry", act: function() { overlay.line("field:tone", "dry") } },
      { key: "quiet", want: ["22:30", "07:00"], act: function() { overlay.line("field:quiet", "2230") } },
      { key: "days", want: { days: ["mon", "tue", "thu"], at: "09:00" }, act: function() {
          var d = overlay.named("days:days")
          if (overlay.keysOnly) { d.forceActiveFocus(); overlay.key(Qt.Key_Right); overlay.key(Qt.Key_Space) }
          else overlay.click(overlay.withText(d, "Tue")) } },
      { key: "test", does: true, act: function() { overlay.press("act:test") } }
    ]
    function pressIn(box, text) {
      var b = overlay.withText(overlay.named(box), text)
      if (!b) { overlay.check(false, text + " is there in " + box); return }
      if (!overlay.keysOnly) { overlay.click(b); return }
      overlay.check(b.activeFocusOnTab === true, text + " in " + box + " takes Tab")
      b.forceActiveFocus()
      overlay.key(Qt.Key_Space)
    }
    function same(a, b) { return JSON.stringify(a) === JSON.stringify(b) }

    property int at: 0
    property int phase: 0
    property var before: undefined
    Timer {
      interval: 900
      repeat: true
      running: ["pointer", "keyboard", "back"].indexOf(overlay.arg[0]) >= 0 && overlay.store.loaded && !overlay.done
      onTriggered: {
        if (!overlay.sec || overlay.sec.drawn.length === 0 || !overlay.sec.canChange) return
        var st = overlay.steps[overlay.at]
        if (!st) { overlay.last(); return }
        if (overlay.phase === 0) {
          overlay.before = overlay.sec.savedValue("", st.key)
          st.act()
        } else if (overlay.phase === 1) {
          if (st.then) st.then()
          else { overlay.phase = 2; return }
        } else if (overlay.phase === 4) {
          overlay.judge(st)
          overlay.at++
          overlay.phase = -1
        }
        overlay.phase++
      }
    }
    function judge(st) {
      var note = overlay.named("note:" + st.key), said = note ? note.text : ""
      if (overlay.refusing) {
        overlay.check(overlay.same(overlay.sec.savedValue("", st.key), overlay.before)
                      && (st.does || overlay.same(overlay.sec.shown("", { key: st.key }), overlay.before)), st.key + ": refused, it shows what is saved: " + JSON.stringify(overlay.sec.savedValue("", st.key)))
        overlay.check(said.indexOf("Not changed. ") === 0 && said.length > 25, st.key + ": and says why beside it: " + said)
        var typed = overlay.named("typed:" + st.key)
        if (["neverTouch", "sites", "saveTo"].indexOf(st.key) >= 0) overlay.check(typed !== null && typed.text !== "", st.key + ": what was typed is there to put right: " + (typed ? typed.text : ""))
        var top = overlay.named("appTrouble")
        overlay.check(top === null, st.key + ": and the page does not say it twice")
        return
      }
      if (st.does) { var mark = overlay.named("saved:" + st.key); said = mark ? mark.said : ""; overlay.check(said !== "" && said.indexOf("Not") !== 0, st.key + ": done, and said: " + said); return }
      overlay.check(overlay.same(overlay.sec.savedValue("", st.key), st.want), st.key + " is saved: " + JSON.stringify(overlay.sec.savedValue("", st.key)))
      if (st.key === "on") overlay.check(overlay.named("part:screen") === null, "on: what needs it is gone from the page")
      if (st.key === "lookIn") overlay.check(overlay.focused() !== null && overlay.focused().activeFocusOnTab === true, "lookIn: the keyboard stays in the list: " + overlay.focused())
    }
    function last() {
      var d = overlay.named("cannot:dial"), o = overlay.named("cannot:odd")
      overlay.check(d !== null && d.text.indexOf("can't draw") > 0, "a part nobody knows says so")
      overlay.check(o !== null && o.text.indexOf("can't be shown") > 0, "a value nobody knows says so")
      overlay.finishAll()
    }

    // --- quick -----------------------------------------------------------------------
    property int q: 0
    property int waitFor: 0
    function job(id) { return overlay.sec.itemRow(id) }
    function page() { return overlay.findIn(overlay.pageScroll, function(i) { return i.approveRefusal !== undefined && i.writeApprovals !== undefined }) }
    Timer {
      interval: 300
      repeat: true
      running: overlay.arg[0] === "quick" && overlay.store.loaded && !overlay.done
      onTriggered: {
        if (!overlay.sec || overlay.sec.drawn.length === 0) return
        if (overlay.waitFor > 0) { overlay.waitFor--; return }
        var pg = overlay.page(), sec = overlay.sec, next = 1
        if (overlay.q === 0) {
          pg.pick("watcher"); next = 5
        } else if (overlay.q === 1) {
          if (!sec.canChange) return
          overlay.check(sec.item === "w1a2b3c4d" && overlay.named("settingsFor").text.indexOf("Agents page build") > 0, "the first watch's settings show under its name")
          overlay.press("switch:finished")
          overlay.press("switch:error")
          overlay.check(sec.shown(sec.item, { key: "finished" }) === false && sec.shown(sec.item, { key: "error" }) === false && overlay.job("w1a2b3c4d").values.error === true,
                        "two switches one after the other both show what was picked, before either is saved")
          next = 16
        } else if (overlay.q === 2) {
          var v = overlay.job("w1a2b3c4d")
          overlay.check(v.values.finished === false && v.values.error === false && v.rev === 5, "both are saved, one after the other: rev " + v.rev)
          overlay.check(overlay.job("w5e6f7a8b").values.finished === true, "and the other watch is as it was")
          overlay.press("job:w5e6f7a8b")
        } else if (overlay.q === 3) {
          overlay.check(sec.item === "w5e6f7a8b" && overlay.named("switch:finished").checked === true, "picking another watch shows that one's")
          overlay.check(overlay.named("switch:error") === null && overlay.named("cannot:error") !== null, "what it can't tell has why in place of its switch: " + overlay.named("cannot:error").text)
          overlay.named("slider:stuckAfter").forceActiveFocus()
          overlay.key(Qt.Key_Right)
          overlay.press("job:w1a2b3c4d")
          next = 16
        } else if (overlay.q === 4) {
          overlay.check(overlay.job("w1a2b3c4d").values.stuckAfter === 10, "a key pressed on one watch's slider never lands on another: " + overlay.job("w1a2b3c4d").values.stuckAfter)
          overlay.check(overlay.job("w5e6f7a8b").values.stuckAfter === 15, "and is saved for its own though another was picked at once: " + overlay.job("w5e6f7a8b").values.stuckAfter)
          overlay.press("stop:w5e6f7a8b"); next = 14
        } else if (overlay.q === 5) {
          overlay.check(sec.jobs.list.length === 1 && overlay.focused().objectName.indexOf("job:") === 0, "stopped, and the keyboard is on the one that is left: " + overlay.focused().objectName)
          overlay.press("add:watches"); overlay.line("typed:watches", "the download in Firefox"); next = 8
        } else if (overlay.q === 6) {
          overlay.check(pg.heard !== null, "Watch something is asked: " + (pg.heard ? pg.heard.said : ""))
          pg.pick("file-agent"); next = 5
        } else if (overlay.q === 7) {
          overlay.pressIn("entry:neverTouch:0", "Remove"); next = 14
        } else if (overlay.q === 8) {
          overlay.check(sec.savedValue("", "neverTouch").length === 2 && sec.shown("", { key: "neverTouch" }).length === 2, "a loosening shows the old list while it asks")
          overlay.check(pg.asking !== null && overlay.focused().objectName === "appConfirmCancel", "and the question has the keyboard")
          overlay.key(Qt.Key_Return)
        } else if (overlay.q === 9) {
          overlay.check(pg.asking === null && sec.savedValue("", "neverTouch").length === 2, "Cancel changes nothing")
          overlay.pressIn("entry:neverTouch:0", "Remove"); next = 14
        } else if (overlay.q === 10) {
          overlay.press("appConfirmGo"); next = 14
        } else if (overlay.q === 11) {
          overlay.check(overlay.same(sec.savedValue("", "neverTouch"), ["~/Projects/old-client"]), "said yes, it is gone: " + JSON.stringify(sec.savedValue("", "neverTouch")))
          overlay.press("add:neverTouch"); overlay.line("typed:neverTouch", "Documents")
        } else if (overlay.q === 12) {
          overlay.check(overlay.named("why:neverTouch") !== null, "a path that can't be one is said before it is sent: " + overlay.named("why:neverTouch").text)
          overlay.finishAll()
        }
        overlay.q++
        overlay.waitFor = next
      }
    }

    // --- held ------------------------------------------------------------------------
    property int h: 0
    Timer {
      interval: 1500
      repeat: true
      running: overlay.arg[0] === "held" && overlay.store.loaded && !overlay.done
      onTriggered: {
        var pg = overlay.page()
        if (!pg || pg.report === null) return
        if (overlay.h === 0) pg.pick("file-agent")
        else if (overlay.h === 1) overlay.press("heldSwitch:visualizer")
        else if (overlay.h === 2) {
          overlay.check(pg.chosen === "visualizer" && pg.accessOpen && overlay.named("askAnyway:visualizer") !== null, "the way to its warning opens Access on that agent")
          overlay.check(overlay.appAccessWanted === "", "once")
          pg.accessOpen = false
          pg.pick("file-agent")
        } else if (overlay.h === 3) {
          overlay.check(pg.accessOpen === false, "and picking an agent by hand opens nothing")
          overlay.press("switch:folderMap")
          overlay.press("add:neverTouch"); overlay.line("typed:neverTouch", "~/x")
          pg.pick("watcher")
        } else if (overlay.h === 5) {
          overlay.check(overlay.folders.appWarning.indexOf("Not saved for File agent: Never touch") === 0, "a change left waiting is said: " + overlay.folders.appWarning)
          overlay.check(pg.rowOf("file-agent").choices.values.folderMap === false, "and the one already on its way is saved")
          overlay.finishAll()
        }
        overlay.h++
      }
    }

    // --- anyway ----------------------------------------------------------------------
    property int w: 0
    function saved() { return overlay.store.cfg.appAgentApprovals.filter(function(e) { return e.id === "visualizer" })[0] }
    Timer {
      interval: 1500
      repeat: true
      running: overlay.arg[0] === "anyway" && overlay.store.loaded && !overlay.done
      onTriggered: {
        var pg = overlay.page(), sw = overlay.named("askAnyway:visualizer"), box = overlay.named("askAnywayConfirm")
        if (!pg || pg.report === null) return
        if (overlay.w === 0) { pg.accessOpen = true }
        else if (overlay.w === 1) {
          overlay.check(sw !== null && sw.checked === false && box === null, "the switch is in Access, off, and nothing is asked")
          if (Quickshell.env("PREVIEW_ANYWAY") === "shut") {
            overlay.check(overlay.withText(sw, "Not available yet.") !== null, "greyed, and it says why")
            var it = overlay.findIn(sw, function(i) { return i.toggled !== undefined && i.checked !== undefined && i !== sw })
            overlay.check(it !== null && !it.enabled && !it.activeFocusOnTab, "and it cannot be worked")
            overlay.reveal(sw)
            overlay.finishAll()
            return
          }
          overlay.flip()
        } else if (overlay.w === 2) {
          overlay.check(box !== null && overlay.findIn(box, function(i) { return i.objectName === "appConfirmWhole" }).text === pg.agent.held.disclosure, "the whole warning shows")
          overlay.check(overlay.focused().objectName === "appConfirmCancel" && !overlay.saved().askAnyway, "Cancel has the keyboard and nothing is saved")
          if (overlay.arg[1] === "ask") { overlay.reveal(sw); overlay.finishAll(); return }
          overlay.key(Qt.Key_Return)
        } else if (overlay.w === 3) {
          overlay.check(box === null && !overlay.saved().askAnyway, "Cancel saves nothing")
          overlay.flip()
        } else if (overlay.w === 4) {
          overlay.click(overlay.findIn(box, function(i) { return i.objectName === "appConfirmGo" }))
        } else if (overlay.w === 6) {
          overlay.check(overlay.saved().askAnyway && overlay.saved().askAnyway.digest === pg.agent.askAnyway.digest && sw.checked, "a yes is saved and the switch is on: " + JSON.stringify(overlay.saved().askAnyway))
          overlay.flip()
        } else if (overlay.w === 8) {
          overlay.check(!("askAnyway" in overlay.saved()) && !sw.checked, "off again at once, and the key is gone")
          overlay.finishAll()
        }
        overlay.w++
      }
    }
    function flip() {
      var sw = overlay.findIn(overlay.named("askAnyway:visualizer"), function(i) { return i.activeFocusOnTab === true })
      overlay.reveal(sw); sw.forceActiveFocus(); overlay.key(Qt.Key_Space)
    }

    // Any other: scrolled down by tenths ("at:5"), for pictures.
    Timer {
      interval: 5000
      running: overlay.arg[0] === "at"
      onTriggered: overlay.pageScroll.contentY = Number(overlay.arg[1] || 0) / 10 * Math.max(0, overlay.pageScroll.contentHeight - overlay.pageScroll.height)
    }
  }
}
