// The settings window's own size and text size: PASS/FAIL lines for the card,
// a slider, a Crew map drag, a tooltip, a drop-down (also at the bottom edge),
// a lifted card, the corner, the keys, the reset, a smaller screen, and the
// file they are kept in.
//
//   headless.sh --state bench/preview/states/showcase.json --scratch-data \
//     --config bench/preview/configs/crew3.json --wait 22 --size 1100x760 \
//     --arg '{"text":150,"width":733,"height":583}' --out "$MYTMP/shot" size
//
// "look": true only opens "page" ("agent", "tab") at that size, for pictures;
// "drawer": true unfolds the sidebar, "tour": a stop's id lights it, "search": a word
// is typed into the search box, "send": true opens the send sheet.
import QtQuick
import QtQuick.Controls as QQC
import QtTest
import Quickshell
import Quickshell.Io
import qs.Commons
import "plugin"
import "plugin/ui" as AvUi

ShellRoot {
  Backdrop { }

  Settings {
    id: overlay
    readonly property var want: {
      try { return JSON.parse(Quickshell.env("PREVIEW_ARG") || "{}") } catch (e) { return ({}) }
    }
    Component.onCompleted: overlay.open(JSON.stringify({ page: want.look ? want.page || "overview" : "other",
                                                         agent: want.agent || "", tab: want.tab || "" }))
    TestEvent { id: input }
    FileView { id: kept; path: Quickshell.env("XDG_STATE_HOME") + "/agentvoice/window.json"; blockLoading: true; printErrors: false }
    function onDisk() { kept.reload(); kept.waitForJob(); try { return JSON.parse(kept.text()) } catch (e) { return {} } }

    // Keys go to the window this one sits in; `input` has none of its own.
    property var keys: null
    function key(k, mods) {
      if (!keys) keys = Qt.createQmlObject("import QtTest; TestEvent {}", pageScroll.contentItem)
      keys.keyClick(k, mods, -1)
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
    function win() { return pageScroll.Window.contentItem }
    function part(name) { return seek(win(), function(i) { return i.objectName === name }) }
    function box(item) { return item.mapToItem(win(), 0, 0, item.width, item.height) }
    function toView(item, low) {
      var f = pageScroll, y = item.mapToItem(f.contentItem, 0, 0).y
      f.contentY = Math.max(0, Math.min(low ? y + item.height - f.height : y - 40, f.contentHeight - f.height))
    }
    // In window pixels, where a real pointer is.
    function press(p) { input.mousePress(win(), p.x, p.y, Qt.LeftButton, Qt.NoModifier, -1) }
    function moveTo(a, b) {
      for (var i = 1; i <= 10; i++)
        input.mouseMove(win(), a.x + (b.x - a.x) * i / 10, a.y + (b.y - a.y) * i / 10, -1, Qt.LeftButton, Qt.NoModifier)
    }
    function release(p) { input.mouseRelease(win(), p.x, p.y, Qt.LeftButton, Qt.NoModifier, -1) }
    function inside(a, b, slack) {
      return a.x >= b.x - slack && a.y >= b.y - slack && a.x + a.width <= b.x + b.width + slack
             && a.y + a.height <= b.y + b.height + slack
    }
    function setSize(width, height) { overlay["windowWidth"] = Math.round(width); overlay["windowHeight"] = Math.round(height) }
    // How often the open list was moved: placing it must settle.
    property int moves: 0
    property var watched: null
    Connections {
      target: overlay.watched
      function onYChanged() { overlay.moves++ }
      function onXChanged() { overlay.moves++ }
    }
    property var crew: null
    property var choice: null
    property var addButton: null
    property var lifted: null
    property int at: 0
    property var seen: null
    Component { id: liftable; AvUi.DraggableCard { title: "Lifted"; width: 200; lanes: [] } }

    Timer {
      interval: 700; running: true; repeat: true
      onTriggered: {
        overlay.at += 1
        if (overlay.want.look) { overlay.lookStep(overlay.at); return }
        try { overlay.runStep(overlay.at) }
        catch (e) { overlay.check(false, "step " + overlay.at + " " + e) }
        if (overlay.at >= 33) stop()
      }
    }
    function caretShows(when) {
      var it = win().Window.activeFocusItem
      seen = it
      var r = it && it.cursorRectangle !== undefined ? it.mapToItem(win(), it.cursorRectangle) : null
      check(r && inside(r, box(part("settingsCard")), -10), "the caret shows " + when + ": " + r)
    }
    function lookStep(n) {
      if (n === 2 && want.drawer) overlay["navCompact"] = false
      if (n === 2 && want.tour) startTour(String(want.tour))
      if (n === 3 && want.search) { part("settingsCard").forceActiveFocus(); key(Qt.Key_F, Qt.ControlModifier) }
      if (n === 4 && want.search) for (var k of String(want.search).toUpperCase()) key(k.charCodeAt(0), Qt.NoModifier)
      if (n === 2 && want.send) openSendSheet("main", "")
      if (n === 3 && want.send) {
        // Tab to Cancel, the last thing on it: the sheet scrolls to it.
        for (var tabs = 0; tabs < 60; tabs++) {
          key(Qt.Key_Tab, Qt.NoModifier)
          if (win().Window.activeFocusItem && win().Window.activeFocusItem.text === "Cancel") break
        }
      }
      if (n === 5 && want.send) {
        var last = win().Window.activeFocusItem
        check(last && last.text === "Cancel" && inside(box(last), box(part("settingsCard")), 0), "Tab reaches Cancel, in the window: " + (last ? box(last) : ""))
      }
      if (n === 6 && want.send) {
        // Back to the brief, longer than its box: the caret has to show,
        // on returning to it, after typing, and at the other end of it.
        key(Qt.Key_Tab, Qt.ShiftModifier)
        for (var back = 0; back < 12 && !("cursorRectangle" in win().Window.activeFocusItem); back++) key(Qt.Key_Tab, Qt.ShiftModifier)
        for (var ln = 0; ln < 30; ln++) { key(Qt.Key_A, Qt.NoModifier); key(Qt.Key_Return, Qt.NoModifier) }
      }
      if (n === 7 && want.send) { caretShows("after thirty lines"); key(Qt.Key_Home, Qt.ControlModifier) }
      if (n === 8 && want.send) {
        caretShows("at the start again")
        key(Qt.Key_End, Qt.ControlModifier)
        part("settingsCard").forceActiveFocus()
      }
      if (n === 9 && want.send) { seen.forceActiveFocus() }
      if (n === 10 && want.send) {
        caretShows("on coming back to its end")
        sendSheetView.note = "Not sent: a note from the preview."
      }
      if (n === 11 && want.send) {
        var said = seek(sendSheetView, function(i) { return i.text === sendSheetView.note })
        check(said && inside(box(said), box(part("settingsCard")), 0), "what became of Send is in view, with the caret in the brief")
      }
      if (n === 5 && want.search) {
        for (var d = 0; d < 7; d++) key(Qt.Key_Down, Qt.NoModifier)
      }
      if (n === 6 && want.search) {
        var drop = box(part("settingsSearchResults")), row7 = part("searchResult-7")
        check(inside(drop, box(part("settingsCard")), 0), "the results are in the window: " + drop)
        check(!row7 || inside(box(row7), drop, 0), "the marked result is in view" + (row7 ? "" : " (fewer than eight)"))
      }
      if (n === 2 && want.scroll) pageScroll.contentY = want.scroll
      if (n === 4) {
        var page = pageScroll, wide = ""
        // Anything drawn past the page's right edge, outside its own scroller.
        var walk = function(item) {
          if (!item.visible || item.width <= 0) return
          var r = item.mapToItem(page, 0, 0, item.width, item.height)
          if (item.text !== undefined && item.paintedWidth !== undefined && r.x + Math.min(item.width, item.paintedWidth) > page.width + 2)
            wide = wide || (item.text + " by " + Math.round(r.x + item.width - page.width))
          if (item.clip) return
          for (var i = 0; i < item.children.length; i++) walk(item.children[i])
        }
        walk(page.contentItem)
        var b = box(part("settingsCard"))
        check(wide === "", "nothing past the page's edge" + (wide ? ": " + wide : ""))
        console.warn("PREVIEW NOTE card " + b + " layout " + Math.round(part("settingsCard").width) + " page " + Math.round(page.width) + "x" + Math.round(page.height))
      }
    }
    function runStep(n) {
      var w = win(), popups = pageScroll.QQC.Overlay.overlay, z = windowText / 100
      var card = part("settingsCard"), b = card ? box(card) : null
      var a, c
      if (n === 2) {
        check(Math.abs(b.width / card.width - z) < 0.01 && windowText === (want.text || 100),
              "text " + windowText + "%: card " + b + " layout " + Math.round(card.width) + " page " + Math.round(pageScroll.width))
        if (want.width) check(Math.abs(b.width - Math.min(want.width, w.width - Style.gapsOut * 2)) < 1
                              && Math.abs(b.height - Math.min(want.height, w.height - Style.gapsOut * 2)) < 1, "it is the size kept")
        check(Math.abs(b.x * 2 + b.width - w.width) <= 2, "centred")
        for (var name of ["textSmaller", "textLarger", "sidebarToggle", "windowGrip"])
          check(part(name) && inside(box(part(name)), b, 1), name + " is in the card")
        var foot = part("sidebar")
        check(inside(box(foot), b, 1), "the page list is in the card, " + Math.round(foot.height) + " of " + Math.round(foot.implicitHeight))
        var row = part("set-hudLingerMs")
        a = seek(row, function(i) { return i.knobSize !== undefined && i.shown !== undefined })
        toView(a)
        var h = a.knobSize / 2, p0 = a.mapToItem(w, h, a.height / 2), p1 = a.mapToItem(w, h + (a.width - 2 * h) * 0.7, a.height / 2)
        press(p0); moveTo(p0, p1); release(p1)
        check(!a.dragging && Math.abs(a.shown - 7000) <= 500, "slider at 70% = " + a.shown)
      } else if (n === 3) goTo("crew", "")
      else if (n === 5) {
        crew = seek(pageScroll, function(i) { return i.linksQuarantining !== undefined })
        var map = seek(crew, function(i) { return i.objectName === "crewMap" })
        var agent = seek(map, function(i) { return i.objectName === "agent:" + crew.ids[0] })
        toView(map)
        var from = agent.mapToItem(w, 12, 10)
        var end = map.mapToItem(w, map.width / 2 - agent.width / 2 + 12, Math.min((map.height - map.zoneH) * 0.4, pageScroll.height - 70))
        press(from); moveTo(from, end)
        var got = agent.mapToItem(w, 12, 10)
        release(end)
        check(Math.hypot(got.x - end.x, got.y - end.y) <= 2 * Math.max(1, z), "Crew map: grabbed at " + got + ", pointer " + end
              + " (map " + Math.round(map.width) + " box " + Math.round(agent.width) + ")")
      } else if (n === 6) crew.select({ kind: "agent", id: crew.ids[0] })
      else if (n === 7) {
        choice = seek(crew, function(i) { return typeof i.currentLabel === "function" && i.currentLabel().startsWith("Link to ") })
        addButton = seek(crew, function(i) { return i.text === "Add link" && i.tooltipText !== undefined })
        toView(choice)
        input.mouseMove(addButton, addButton.width / 2, addButton.height / 2, -1, Qt.NoButton, Qt.NoModifier)
      } else if (n === 9) {
        a = seek(popups, function(i) { return i.text === addButton.tooltipText })
        a = a && box(a); c = box(addButton)
        check(a && a.x < c.x + c.width && a.x + a.width > c.x && Math.abs(a.y - c.y) < a.height + c.height + 30 * z,
              "tooltip " + a + " by its button " + c)
        // The tooltip goes first: it would take the click.
        input.mouseMove(w, 1, 1, -1, Qt.NoButton, Qt.NoModifier)
      } else if (n === 10) {
        input.mouseClick(choice, choice.width / 2, choice.height / 2, Qt.LeftButton, Qt.NoModifier, -1)
      } else if (n === 11) {
        a = seek(popups, function(i) { return i instanceof ListView && i.indexOfValue !== undefined })
        a = a && box(a.parent); c = choice.mapToItem(w, 0, choice.height + Style.spacing.xxs, choice.width, 1)
        check(a && Math.abs(a.x - c.x) < 2 && Math.abs(a.width - c.width) < 2 && Math.abs(a.y - c.y) < 2, "drop-down " + a + " under " + c)
        key(Qt.Key_Escape, Qt.NoModifier)
        // As tall as the screen allows, with the drop-down at the very bottom.
        setSize(b.width, w.height)
      } else if (n === 12) {
        toView(choice, true)
        c = box(choice)
        input.mouseClick(choice, choice.width / 2, choice.height / 2, Qt.LeftButton, Qt.NoModifier, -1)
        a = seek(popups, function(i) { return i instanceof ListView && i.indexOfValue !== undefined })
        moves = 0
        watched = a ? a.parent : null
      } else if (n === 13) {
        a = seek(popups, function(i) { return i instanceof ListView && i.indexOfValue !== undefined })
        check(watched && moves < 20, "and is not fought over: moved " + moves + " times")
        a = a && box(a.parent)
        check(a && a.x >= -1 && a.y >= -1 && a.x + a.width <= w.width + 1 && a.y + a.height <= w.height + 1,
              "drop-down at the bottom stays on the screen: " + a + " trigger " + box(choice) + " of " + w.height)
        key(Qt.Key_Escape, Qt.NoModifier)
        setSize(want.width || 880, want.height || 700)
      } else if (n === 14) {
        // The corner: pressed, moved, and still under the pointer.
        a = part("windowGrip")
        from = a.mapToItem(w, a.width / 2, a.height / 2)
        end = { x: from.x + 40, y: from.y + 30 }
        seen = b
        press(from); moveTo(from, end)
        got = a.mapToItem(w, a.width / 2, a.height / 2)
        c = box(card)
        release(end)
        var full = [seen.width + 80 <= card.roomWidth, seen.height + 60 <= card.roomHeight]
        check(Math.abs(c.width - (full[0] ? seen.width + 80 : card.roomWidth)) <= 1
              && Math.abs(c.height - (full[1] ? seen.height + 60 : card.roomHeight)) <= 1
              && (!full[0] || Math.abs(got.x - end.x) <= 1.5) && (!full[1] || Math.abs(got.y - end.y) <= 1.5), "corner: " + seen + " to " + c + ", grip " + got + " pointer " + Qt.point(end.x, end.y))
      } else if (n === 15) {
        c = onDisk()
        check(c.width === windowWidth && c.height === windowHeight && c.text === windowText, "kept: " + JSON.stringify(c))
        a = part("windowGrip"); a.forceActiveFocus()
        seen = b
        key(Qt.Key_Left, Qt.NoModifier); key(Qt.Key_Down, Qt.ShiftModifier)
        c = box(card)
        check(Math.abs(seen.width - c.width - 50) <= 1 && Math.abs(c.height - Math.min(seen.height + 10, card.roomHeight)) <= 1, "arrow keys on the corner: " + c)
        seen = windowText
        key(Qt.Key_Minus, Qt.ControlModifier); key(Qt.Key_Minus, Qt.ControlModifier)
        key(Qt.Key_Plus, Qt.ControlModifier)
        check(windowText === Math.max(80, Math.max(80, seen - 20) + 10), "ctrl and - and +: " + seen + " to " + windowText)
      } else if (n === 16) {
        // A lifted card's ghost, in the scaled scene. Qt starts a drag a
        // move or two late, so it trails by the first of these big steps.
        lifted = liftable.createObject(pageScroll.contentItem, { x: 5, y: pageScroll.contentY + 10, z: 99 })
      } else if (n === 17) {
        from = lifted.mapToItem(w, 20, 12); end = { x: from.x + 90, y: from.y + 60 }
        press(from); input.mouseMove(w, from.x + 3, from.y + 3, -1, Qt.LeftButton, Qt.NoModifier); moveTo(from, end)
        a = seek(w, function(i) { return i.objectName === "" && i.laneId !== undefined && i.payload !== undefined && i.copying !== undefined && i !== lifted })
        got = a && a.mapToItem(w, 20, 12)
        check(a && Math.abs(box(a).width / lifted.width - z) < 0.01 && Math.hypot(got.x - end.x, got.y - end.y) <= 25,
              "lifted card: grabbed at " + got + ", pointer " + Qt.point(end.x, end.y))
        release(end)
        lifted.destroy()
      } else if (n === 18) {
        // The monitor changes to a smaller one, and back.
        setSize(900, 800)
        seen = [windowWidth, windowHeight, w.width, w.height]
        w.QsWindow.window.margins.right = w.width - 700
        w.QsWindow.window.margins.bottom = w.height - 500
      } else if (n === 20) {
        check(w.width === 700 && b.width <= 700 && b.height <= 500 && b.x >= 0 && b.y >= 0 && windowWidth === seen[0] && windowHeight === seen[1],
              "a " + w.width + "x" + w.height + " screen: card " + b + ", still kept as " + windowWidth + "x" + windowHeight)
        check(inside(box(part("windowGrip")), Qt.rect(0, 0, w.width, w.height), 0), "the corner is on it")
        part("windowGrip").forceActiveFocus()
        key(Qt.Key_Up, Qt.ShiftModifier)
        check(windowWidth === 900 && windowHeight === 480, "Up on the corner there changes the height only: " + windowWidth + "x" + windowHeight)
        overlay["windowHeight"] = 800
        w.QsWindow.window.margins.right = 0
        w.QsWindow.window.margins.bottom = 0
      } else if (n === 21) {
        check(Math.abs(b.width - seen[0]) <= 1 && Math.abs(b.height - Math.min(seen[1], card.roomHeight)) <= 1, "and back: card " + b)
        setWindowText(want.text === 100 || !want.text ? 120 : want.text)
      } else if (n === 22) {
        a = part("windowReset")
        check(!!a && inside(box(a), b, 1), "the way back is shown")
        a.forceActiveFocus()
        key(Qt.Key_Return, Qt.NoModifier)
      } else if (n === 24) {
        c = onDisk()
        check(b.width === Math.min(Style.space(980), w.width - Style.gapsOut * 2) || b.width === Math.min(Style.space(880), w.width - Style.gapsOut * 2),
              "reset: card " + b)
        check(windowText === 100 && c.text === 100 && c.width === undefined && !part("windowReset"), "and kept: " + JSON.stringify(c))
        check(card.activeFocus, "the keyboard is on the window")
        // Narrow: the sidebar folds by itself, and unfolds as a drawer.
        setSize(700, 500); setWindowText(180)
      } else if (n === 25) {
        check(navCompact && !part("settingsSearchField"), "a narrow window has the rail")
        key(Qt.Key_F, Qt.ControlModifier)
      } else if (n === 26) {
        a = part("settingsSearchField")
        check(!!part("navDrawer") && a && seek(a, function(i) { return i.activeFocus }) !== null, "ctrl+f opens the drawer, in the search box")
        key(Qt.Key_Escape, Qt.NoModifier)
      } else if (n === 27) {
        check(opened && !part("navDrawer") && card.activeFocus, "Escape folds it, and the window has the keyboard")
        input.mouseClick(part("sidebarToggle"), 5, 5, Qt.LeftButton, Qt.NoModifier, -1)
      } else if (n === 28) {
        check(!!part("navDrawer"), "the button opens it")
        c = box(part("navDrawer"))
        input.mouseClick(w, b.x + b.width - 60, c.y + c.height / 2, Qt.LeftButton, Qt.NoModifier, -1)
      } else if (n === 29) {
        check(opened && !part("navDrawer"), "a click beside it folds it")
        overlay["navCompact"] = false
      } else if (n === 30) {
        a = part("nav-communal")
        input.mouseClick(a, 20, 5, Qt.LeftButton, Qt.NoModifier, -1)
      } else if (n === 31) {
        check(page === "communal" && !part("navDrawer"), "picking a page folds it")
        overlay["searchNote"] = "x"
        check(!!part("railProblem"), "a search that could not show its result says so on the rail")
        overlay["searchNote"] = ""
        setWindowText(100); setSize(1000, 700)
      } else if (n === 32) {
        check(!navCompact && !!part("settingsSearchField"), "with room again the sidebar is back")
        key(Qt.Key_Escape, Qt.NoModifier)
      } else if (n === 33) {
        check(!opened, "and Escape closes the window")
        c = onDisk()
        check(c.text === 100, "saved on closing: " + JSON.stringify(c))
      }
    }
  }
}
