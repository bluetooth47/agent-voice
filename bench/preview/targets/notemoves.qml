// Who reads each note, driven by synthetic mouse and key events (QtTest's
// TestEvent: the real pointer never moves) through the real Communal grid and
// the real Notes tab, the real `agentvoice notes readers|copy|combine|undo|
// lanes|search` and `agentvoice agents notes`, on the scratch folders
// notemoves.seed.py writes. Hazel is quarantined in the config.
//
//   headless.sh --state bench/preview/states/agents.json \
//     --config bench/preview/configs/transfer3.json --scratch-data \
//     --wait 380 --out /tmp/me/nm notemoves
//   grep PREVIEW /tmp/me/nm.log
//
// Every check reads what the daemon says now, not what was clicked. DONE
// with the counts ends the run.
import QtQuick
import QtTest
import Quickshell
import Quickshell.Io
import "plugin"

ShellRoot {
  Backdrop { }

  Settings {
    id: overlay
    Component.onCompleted: seed.running = true
    TestEvent { id: input }

    property int passed: 0
    property int failed: 0
    function check(ok, what) {
      if (ok) passed++; else failed++
      console.warn("PREVIEW " + (ok ? "PASS " : "FAIL ") + what)
    }

    // --- finding and pressing ---------------------------------------------------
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
    function screen() { return grid() || panel() }
    function named(name) { return find(content(), function(i) { return i.accessibleName === name }) }
    function button(text) {
      return find(content(), function(i) { return i.clicked !== undefined && i.text === text })
    }
    function link(text) { return find(content(), function(i) { return i.activated !== undefined && i.text === text }) }
    function mover() { return find(content(), function(i) { return i.pending !== undefined && i.undoLast !== undefined }) }
    function editor() { return find(content(), function(i) { return i.noteName !== undefined && i.openNote !== undefined }) }
    function box() { return find(editor(), function(i) { return i.committed !== undefined && i.reset !== undefined }) }
    function row(name) {
      return find(content(), function(i) { return i.current !== undefined && i.firstLine !== undefined && i.name === name })
    }
    function rowFace(name) {
      return find(row(name), function(i) { return i.activeFocusOnTab === true && i.width > 0 })
    }
    function says(word) {
      return find(content(), function(i) { return i.textFormat !== undefined && String(i.text).indexOf(word) >= 0 }) !== null
    }
    function click(item, label) {
      if (!item) { check(false, "found " + label); return }
      var flick = overlay.pageScroll
      if (flick && content()) {
        var y = item.mapToItem(content(), 0, 0).y
        flick.contentY = Math.max(0, Math.min(y - 120, flick.contentHeight - flick.height))
      }
      input.mouseClick(item, item.width / 2, item.height / 2, Qt.LeftButton, Qt.NoModifier, -1)
    }
    // Keys go through a TestEvent inside the window (as in keys.qml).
    property var keys: null
    function key(k) {
      if (!keys) keys = Qt.createQmlObject("import QtTest; TestEvent {}", overlay.pageScroll.contentItem)
      keys.keyClick(k, Qt.NoModifier, -1)
    }

    // --- what the daemon says ---------------------------------------------------
    property var lanes: null
    function note(home, name) {
      var l = lanes ? lanes.lanes : []
      for (var i = 0; i < l.length; i++)
        if (l[i].id === home)
          for (var j = 0; j < l[i].notes.length; j++)
            if (l[i].notes[j].name === name) return l[i].notes[j]
      return null
    }
    function readers(home, name) { var n = note(home, name); return n === null ? "none-such" : JSON.stringify(n.readers) }
    Process {
      id: asker
      command: ["agentvoice", "notes", "lanes", "--json"]
      stdout: StdioCollector { onStreamFinished: { try { overlay.lanes = JSON.parse(String(text)) } catch (e) {} } }
    }
    Timer { interval: 700; repeat: true; running: true; onTriggered: if (!asker.running) asker.running = true }

    // A shell command, as another screen or an agent's write would be.
    property var after: null
    Process {
      id: shell
      onRunningChanged: if (!running && overlay.after) { var f = overlay.after; overlay.after = null; f() }
    }
    // `then` runs the moment the command ends, before any poll has seen it.
    function sh(line, then) { after = then || null; shell.command = ["bash", "-c", line]; shell.running = true }

    Process {
      id: seed
      command: ["bash", "-c", 'agentvoice agents migrate >/dev/null; ' +
        'agentvoice notes readers sora garden add main --confirm >/dev/null; ' +
        'agentvoice notes readers communal house-rules set main,sora >/dev/null']
      stderr: StdioCollector { onStreamFinished: if (String(text).trim() !== "") console.warn("PREVIEW seed " + text) }
      onRunningChanged: if (!running) { overlay.open('{"page":"communal","tab":"notes"}'); runner.running = true }
    }

    // --- the steps --------------------------------------------------------------
    // Each is [what, act, until]: act once, then wait for `until` (20 s).
    property var steps: []
    property int rev: 0
    property int at: 0
    property bool acted: false
    property real since: 0
    Timer {
      id: runner
      interval: 600
      repeat: true
      onTriggered: {
        if (overlay.steps.length === 0) overlay.steps = overlay.plan()
        if (overlay.at >= overlay.steps.length) {
          console.warn("PREVIEW DONE passed " + overlay.passed + " failed " + overlay.failed)
          running = false
          return
        }
        var s = overlay.steps[overlay.at]
        if (!overlay.acted) {
          if (!overlay.screen() || shell.running) return
          overlay.since = Date.now()
          overlay.acted = true
          s[1]()
          return
        }
        var ok = false
        try { ok = s[2]() === true } catch (e) { console.warn("PREVIEW threw " + e) }
        if (ok || Date.now() - overlay.since > 20000) {
          overlay.check(ok, s[0])
          if (!ok) {
            var mv = overlay.mover()
            console.warn("PREVIEW   mover: " + (mv ? mv.note + " | " + mv.said + " | pending " + JSON.stringify(mv.pending) : "none"))
            var pn = overlay.panel()
            if (pn) console.warn("PREVIEW   panel " + pn.target + " mine " + pn.mine.map(function(n) { return n.name }) + " shared " +
                                 pn.shared.map(function(n) { return n.name }) + " others " + pn.others.length)
            var ed = overlay.editor()
            if (ed) console.warn("PREVIEW   editor: " + [ed.noteHome, ed.noteName, ed.noteRev, ed.conflictRev, ed.holding,
                                 ed.noteNote, overlay.box().text].join(" | "))
          }
          overlay.at++
          overlay.acted = false
        }
      }
    }

    function plan() {
      var P = []
      function step(what, act, until) { P.push([what, act, until]) }
      function idle() { var m = mover(), g = screen(); return m !== null && !m.busy && g !== null }
      function cell(name) { return named(name) }
      function ticked(name) { var c = cell(name); return c !== null && c.checked }

      step("the grid shows who reads each note, as the daemon says", function() {},
           function() { return ticked("Theo reads garden") && ticked("Sora reads garden") && !ticked("Hazel reads garden") &&
                               ticked("Sora reads compost") && !ticked("Theo reads compost") &&
                               !ticked("Every agent reads garden") })
      step("ticking an agent shares the note, and the tick is the daemon's",
           function() { click(cell("Theo reads compost"), "Theo/compost") },
           function() { return ticked("Theo reads compost") && readers("communal", "compost") === '["main","sora"]' })
      step("Undo puts it back", function() { click(button("Undo"), "Undo") },
           function() { return readers("sora", "compost") === '["sora"]' && !ticked("Theo reads compost") })
      step("Every agent asks first", function() { click(cell("Every agent reads garden"), "every/garden") },
           function() { var m = mover(); return m !== null && m.pending !== null && !ticked("Every agent reads garden") })
      step("Cancel changes nothing", function() { click(button("Cancel"), "Cancel") },
           function() { return mover().pending === null && readers("communal", "garden") === '["main","sora"]' })
      step("and again", function() { click(cell("Every agent reads garden"), "every/garden") },
           function() { return mover().pending !== null })
      step("confirmed, every agent reads it", function() { click(button("Share"), "Share") },
           function() { return readers("communal", "garden") === '"all"' && ticked("Every agent reads garden") &&
                               ticked("Hazel reads garden") })
      step("an agent's box under Every agent says why it cannot change",
           function() { click(cell("Sora reads garden"), "Sora/garden") },
           function() { return mover().note.indexOf("Clear Every agent") >= 0 && readers("communal", "garden") === '"all"' })
      step("clearing Every agent leaves a list of the agents there are",
           function() { click(cell("Every agent reads garden"), "every/garden") },
           function() { return readers("communal", "garden") === '["hazel","main","sora"]' && ticked("Hazel reads garden") &&
                               !ticked("Every agent reads garden") })
      step("web text asks before it is shared", function() { click(cell("Theo reads recipes"), "Theo/recipes") },
           function() { var m = mover(); return m.pending !== null && m.pending.warning.indexOf("web pages") >= 0 &&
                                               m.pending.lines.some(function(l) { return l.label === "Will also be read by" && l.value === "Theo" }) &&
                                               !ticked("Theo reads recipes") })
      step("cancelled", function() { click(button("Cancel"), "Cancel") },
           function() { return mover().pending === null && readers("sora", "recipes") === '["sora"]' })
      step("the keyboard: the arrows walk and Space ticks",
           function() { var c = cell("Theo reads seeds"); c.forceActiveFocus(); key(Qt.Key_Right); key(Qt.Key_Left); key(Qt.Key_Space) },
           function() { return readers("communal", "seeds") === '["main","sora"]' && ticked("Theo reads seeds") })
      step("a change made elsewhere is refused and the grid goes back",
           function() { sh("agentvoice notes readers communal house-rules remove sora >/dev/null",
                           function() { click(cell("Hazel reads house-rules"), "Hazel/house-rules") }) },
           function() { return !shell.running && !ticked("Hazel reads house-rules") && !ticked("Sora reads house-rules") &&
                               ticked("Theo reads house-rules") && mover().note.indexOf("Not changed") === 0 })
      step("lock from the grid", function() { click(named("Lock house-rules"), "Lock house-rules") },
           function() { var n = note("communal", "house-rules"); return n !== null && n.locked === true })
      step("New note opens a name field", function() { click(button("New note"), "New note") },
           function() { return editor() !== null && editor().creating && editor().nameInput !== null })
      step("a new Communal note is read by no agent",
           function() { editor().nameInput.text = "gifts"; box().reset("Ideas for gifts."); editor().save("Ideas for gifts.") },
           function() { return readers("communal", "gifts") === "[]" && named("Theo reads gifts") !== null &&
                               !ticked("Theo reads gifts") && !ticked("Sora reads gifts") && !ticked("Every agent reads gifts") })
      step("search finds a note by its text", function() {
             var f = find(content(), function(i) { return i.placeholder === "Search every note" })
             f.text = "heap"; f.searched("heap") },
           function() { return grid().rows.length === 1 && grid().rows[0].name === "compost" })
      step("cleared", function() {
             var f = find(content(), function(i) { return i.placeholder === "Search every note" })
             f.clear() },
           function() { return grid().rows.length >= 7 })

      // --- Sora's Notes tab ------------------------------------------------------
      step("Sora's tab lists her own and the shared ones only",
           function() { overlay.goTo("agents", "sora", "notes") },
           function() { var p = panel(); return p !== null && p.mine.map(function(n) { return n.name }).join() === "compost,recipes" &&
                               p.shared.map(function(n) { return n.name }).sort().join() === "garden,seeds" &&
                               row("packing") === null && row("birds") === null })
      step("Share an existing note lists the rest, another agent's private ones too",
           function() { click(button("Share an existing note with Sora"), "Share") },
           function() { return named("Give packing to Sora") !== null && named("Give birds to Sora") !== null })
      step("a quarantined agent's note asks first", function() { click(named("Give birds to Sora"), "Give birds") },
           function() { var m = mover(); return m.pending !== null && m.pending.warning.indexOf("quarantined") >= 0 })
      step("confirmed, Sora reads birds", function() { click(button("Share"), "Share") },
           function() { return readers("communal", "birds") === '["hazel","sora"]' && row("birds") !== null })
      step("Take away changes Sora only", function() { click(named("Take garden away from Sora"), "Take garden") },
           function() { return readers("communal", "garden") === '["hazel","main"]' && row("garden") === null })
      step("Undo gives it back", function() { click(button("Undo"), "Undo") },
           function() { return readers("communal", "garden") === '["hazel","main","sora"]' && row("garden") !== null })
      step("a note opens in the editor", function() { click(rowFace("compost"), "compost") },
           function() { return editor() !== null && editor().noteName === "compost" && box().text === "Turn the heap weekly." })
      step("saving writes the next rev", function() {
             rev = note("sora", "compost").rev; box().reset("Turn it twice a week."); editor().save("Turn it twice a week.") },
           function() { return note("sora", "compost").rev === rev + 1 && editor().justSaved })
      step("a save over a newer text is refused and keeps what was typed",
           function() {
             rev = note("sora", "compost").rev
             sh("printf '%s\\n' '\"Someone else wrote.\"' | agentvoice agents notes sora write compost --line --base " + rev + " >/dev/null",
                function() { box().reset("My own words."); editor().save("My own words.") }) },
           function() { return editor().conflictRev === rev + 1 && box().text === "My own words." })
      step("Keep mine replaces it", function() { click(button("Keep mine"), "Keep mine") },
           function() { return note("sora", "compost").rev === rev + 2 && !editor().holding })
      step("a save refused stays typed",
           function() {
             rev = note("sora", "compost").rev
             sh("printf '%s\\n' '\"Theirs again.\"' | agentvoice agents notes sora write compost --line --base " + rev + " >/dev/null",
                function() { box().reset("Keep me safe."); editor().save("Keep me safe.") }) },
           function() { return editor().conflictRev === rev + 1 })
      step("on Theo's tab her text is not shown",
           function() { overlay.goTo("agents", "main", "notes") },
           function() { return panel() !== null && panel().target === "main" && !editor() })
      step("back on Sora it is offered again", function() { overlay.goTo("agents", "sora", "notes") },
           function() { return panel() !== null && panel().keptDrafts.length === 1 })
      step("and opens with what was typed", function() { click(button("Open it"), "Open it") },
           function() { return editor() !== null && box().text === "Keep me safe." && editor().conflictRev > 0 })
      step("closing discards it", function() { click(button("Discard and close"), "Discard") },
           function() { return !editor() && panel().keptDrafts.length === 0 })
      step("a save the daemon refuses says why", function() { click(rowFace("seeds"), "seeds") },
           function() { return editor() !== null && editor().noteLoaded })
      step("too long is kept, not sent", function() { var t = new Array(20002).join("a"); box().reset(t); editor().save(t) },
           function() { return editor().noteNote.indexOf("at most 20000") >= 0 && editor().holding })
      step("discarded", function() { click(button("Discard and close"), "Discard") },
           function() { return !editor() })
      step("History, View and Restore", function() { click(rowFace("compost"), "compost") },
           function() { return editor() !== null && editor().noteLoaded })
      step("versions listed", function() { click(button("History"), "History") },
           function() { return editor().versions.length >= 3 })
      step("viewed", function() { click(button("View"), "View") },
           function() { return editor().viewingText !== "" })
      step("restored", function() { click(button("Restore"), "Restore") },
           function() { return note("sora", "compost").rev > rev + 1 })
      step("Lock is offered for her own note", function() { click(named("Lock compost"), "Lock compost") },
           function() { return note("sora", "compost").locked === true })
      step("and not for a shared one", function() { click(rowFace("seeds"), "seeds") },
           function() { return editor().noteName === "seeds" && named("Lock seeds") === null })
      step("Read only writes her entry",
           function() { click(find(content(), function(i) { return i.accessibleName === "Sora may write notes" }), "may write") },
           function() { return says("Notes need") === false })
      step("More, Combine her own notes", function() { click(named("More about notes"), "More") },
           function() { return button("Combine notes…") !== null })
      step("picking", function() { click(button("Combine notes…"), "Combine") },
           function() { return named("Pick recipes for combining") !== null })
      step("two picked", function() {
             click(named("Pick recipes for combining"), "pick recipes")
             click(named("Pick compost for combining"), "pick compost") },
           function() { return panel().picked.length === 2 })
      step("asked", function() { click(button("Combine 2 notes…"), "Combine 2") },
           function() { return mover().pendingCombine !== null })
      step("refused where a note is not as it was shown, and asked again with what changed", function() {
             mover().pendingCombine.parts[1].rev--        // as if compost had been written since
             click(button("Combine"), "Combine") },
           function() { return mover().pendingCombine !== null && mover().pendingCombine.changes.join() === "compost has new text" &&
                               says("compost has new text") && note("sora", "compost") !== null })
      step("combined, the other under Earlier notes", function() { click(button("Combine"), "Combine") },
           function() { return note("sora", "compost") === null && panel().goneList.length === 1 })
      step("put back", function() { click(button("Earlier notes (1)"), "Earlier") },
           function() { return named("Put back compost") !== null })
      step("(it returns)", function() { click(named("Put back compost"), "Put back") },
           function() { return note("sora", "compost") !== null })
      step("the row is back", function() {}, function() { return rowFace("compost") !== null })
      step("Make a copy for Theo", function() { click(rowFace("compost"), "compost") },
           function() { return editor() !== null && editor().noteName === "compost" && editor().noteLoaded })
      step("chips", function() { click(button("Make a copy for…"), "copy") },
           function() { return named("Copy compost to Theo") !== null })
      step("copied", function() { click(named("Copy compost to Theo"), "copy Theo") },
           function() { return note("main", "compost") !== null || mover().pending !== null })
      step("Change who reads it goes to the grid",
           function() { click(rowFace("seeds"), "seeds") },
           function() { return editor().noteName === "seeds" && editor().noteLoaded })
      step("(the link)", function() { click(named("Change who reads seeds"), "who") },
           function() { return grid() !== null && editor() !== null && editor().noteName === "seeds" &&
                               overlay.noteLink === null && grid().rows.length === 1 })

      step("a tick while searching leaves the note in the list", function() {
             var f = find(content(), function(i) { return i.placeholder === "Search every note" })
             f.text = "compost"; f.searched("compost") },
           function() { return grid().hits !== null && named("Theo reads compost") !== null })
      step("(ticked, though it moves to the shared folder)",
           function() { click(cell("Sora reads compost"), "Sora/compost"); },
           function() { return !mover().busy })
      step("still listed after Hazel is ticked", function() { click(cell("Hazel reads compost"), "Hazel/compost") },
           function() { var m = mover(); if (m.pending !== null) { m.pending = null; return false }
                        return !m.busy && named("Theo reads compost") !== null })
      step("Close over a new note with no name keeps what was typed",
           function() { click(button("New note"), "New note") },
           function() { return editor() !== null && editor().creating && box() !== null })
      step("(typed, then Close)", function() { box().reset("Not to be lost."); editor().save("Not to be lost."); editor().close() },
           function() { return editor() !== null && box().text === "Not to be lost." && editor().noteNote !== "" })
      step("and Discard and close then discards it", function() { click(button("Discard and close"), "Discard") },
           function() { return editor() === null })

      step("a note of Sora's to lose",
           function() { sh("printf '%s\\n' '\"Short lived.\"' | agentvoice agents notes sora write short-lived --line >/dev/null") },
           function() { return note("sora", "short-lived") !== null && row("short-lived") === null })
      step("opened from the grid", function() {
             var f = find(content(), function(i) { return i.placeholder === "Search every note" })
             f.clear(); grid().openNote("sora", "short-lived") },
           function() { return editor() !== null && editor().noteName === "short-lived" && editor().noteLoaded })
      step("a refused save, then the file goes",
           function() {
             sh("printf '%s\\n' '\"Changed.\"' | agentvoice agents notes sora write short-lived --line --base 1 >/dev/null",
                function() { box().reset("Words to keep."); editor().save("Words to keep.") }) },
           function() { return editor().conflictRev === 2 })
      step("(removed)", function() { sh('rm "$(agentvoice agents notes sora folder)/short-lived.md"') },
           function() { return editor().noteGone && button("Save as a new note") !== null })
      step("Save as a new note keeps the text, in Communal from the grid",
           function() { click(button("Save as a new note"), "as new") },
           function() { return editor().creating && editor().noteHome === "communal" && box().text === "Words to keep." &&
                               editor().nameInput !== null })
      step("and saves it, read by no agent",
           function() { editor().nameInput.text = "rescued"; editor().save(box().text) },
           function() { return readers("communal", "rescued") === "[]" })

      // --- changed elsewhere, on an agent's tab ----------------------------------
      step("a note Sora reads, open on her tab",
           function() { sh("printf '%s\\n' '\"Shared words.\"' | agentvoice agents notes communal write watched --line --readers main,sora >/dev/null",
                           function() { overlay.goTo("agents", "sora", "notes") }) },
           function() { return panel() !== null && row("watched") !== null })
      step("(opened)", function() { click(rowFace("watched"), "watched") },
           function() { return editor() !== null && editor().noteName === "watched" && editor().noteLoaded })
      step("its readers change elsewhere: it goes, what was typed is kept and said",
           function() {
             box().reset("Half typed.")
             sh("agentvoice notes readers communal watched remove sora >/dev/null") },
           function() { return editor() === null && row("watched") === null && panel().keptDrafts.length === 1 &&
                               says("does not read that note") && !says("Shared words.") && !says("Half typed.") })
      step("and the way there is offered, not the text", function() { click(button("Go to it there"), "go") },
           function() { return grid() !== null })
      step("where it is open with what was typed", function() {},
           function() { return editor() !== null && box().text === "Half typed." })
      step("discarded", function() { editor().close() },
           function() { return editor() === null })
      step("a note gone under a kept draft keeps what is typed after",
           function() {
             grid().openNote("communal", "watched") },
           function() { return editor() !== null && editor().noteLoaded })
      step("(typed, then removed)", function() {
             box().reset("One.")
             sh('rm "$(agentvoice agents notes communal folder)/watched.md" || rm "$XDG_DATA_HOME/agentvoice/communal/shared-notes/watched.md"') },
           function() { return editor().noteGone })
      step("left and reopened, then typed more", function() {
             editor().leave(); grid().openNote("communal", "watched") },
           function() { return editor() !== null && box().text === "One." && editor().noteGone })
      step("the new words are kept too", function() { box().reset("One and two."); editor().leave()
             grid().openNote("communal", "watched") },
           function() { return editor() !== null && box().text === "One and two." })
      step("thrown away", function() { editor().close() }, function() { return editor() === null })
      step("search that works says nothing", function() {
             var f = find(content(), function(i) { return i.placeholder === "Search every note" })
             f.text = "heap"; f.searched("heap") },
           function() { return grid().hits !== null && grid().searchNote === "" })

      step("a note moved into another agent's folder, open on Sora's tab",
           function() { sh("printf '%s\\n' '\"Theirs soon.\"' | agentvoice agents notes communal write wandering --line --readers main,sora >/dev/null",
                           function() { overlay.goTo("agents", "sora", "notes") }) },
           function() { return panel() !== null && row("wandering") !== null })
      step("(opened and typed)", function() { click(rowFace("wandering"), "wandering") },
           function() { if (editor() === null || !editor().noteLoaded) return false
                        box().reset("Mine, unsaved.")
                        return true })
      step("it goes off her tab and the draft goes with the note",
           function() { sh("agentvoice notes move communal wandering main --confirm >/dev/null") },
           function() { return editor() === null && row("wandering") === null && panel().keptDrafts.length === 1 &&
                               !says("Theirs soon.") && !says("Mine, unsaved.") })
      step("there Communal lists the typed text", function() { click(button("Go to it there"), "go") },
           function() { return grid() !== null && button("Open it") !== null })
      step("and opens it, to save anew", function() { click(button("Open it"), "Open it") },
           function() { return editor() !== null && box().text === "Mine, unsaved." && editor().noteGone })
      step("closed", function() { editor().close() }, function() { return editor() === null })

      // --- typed text and which note it is for ------------------------------------
      step("a new note begun on Sora's tab, with no name yet", function() { overlay.goTo("agents", "sora", "notes") },
           function() { return panel() !== null && button("New note") !== null })
      step("(typed)", function() { panel().startNew(); box().reset("Begun on her tab.") },
           function() { return editor() !== null && editor().creating && panel().keptDrafts.length === 0 })
      step("is opened from Communal", function() { overlay.goTo("communal", "", "notes") },
           function() { return grid() !== null && button("Open it") !== null })
      step("still as hers", function() { click(button("Open it"), "Open it") },
           function() { return editor() !== null && editor().creating && box().text === "Begun on her tab." &&
                               says("only Sora will read it") })
      step("and saved into her folder", function() { editor().nameInput.text = "begun"; editor().save() },
           function() { return readers("sora", "begun") === '["sora"]' && readers("communal", "begun") === "none-such" &&
                               editor().justSaved })
      step("too much typed while a save is under way is kept and refused", function() {
             box().reset("Second words."); editor().save(); box().reset(new Array(20002).join("b")); editor().save() },
           function() { return note("sora", "begun").rev === 2 && !editor().saving && box().text.length === 20001 &&
                               editor().holding && editor().noteNote.indexOf("at most 20000") >= 0 })
      step("typed back while a save is under way, then left: the last words win", function() {
             box().reset("Third."); editor().save(); box().reset("Second words."); editor().leave() },
           function() { var n = note("sora", "begun"); return n.rev === 4 && n.first_line === "Second words." &&
                               grid().keptDrafts.length === 0 })
      step("two notes of one name", function() {
             sh("printf '%s\\n' '\"Hers.\"' | agentvoice agents notes sora write twin --line >/dev/null; " +
                "printf '%s\\n' '\"Everyone else has this.\"' | agentvoice agents notes communal write twin --line --readers sora >/dev/null") },
           function() { return note("sora", "twin") !== null && note("communal", "twin") !== null })
      step("hers is open on her tab", function() { overlay.goTo("agents", "sora", "notes") },
           function() { return panel() !== null && row("twin") !== null })
      step("(typed in)", function() { panel().openNote("sora", "twin") },
           function() { if (editor() === null || !editor().noteLoaded) return false
                        box().reset("Hers, and more."); return true })
      step("its file goes: the other one is not taken for it", function() {
             sh('rm "$(agentvoice agents notes sora folder)/twin.md"') },
           function() { return editor().noteGone && editor().noteHome === "sora" && box().text === "Hers, and more." })
      step("Save says so and writes nowhere", function() { editor().save() },
           function() { return editor().noteNote.indexOf("not there any more") >= 0 && !editor().saving &&
                               note("communal", "twin").rev === 1 && note("sora", "twin") === null })
      step("let go", function() { editor().justRefused = false; editor().close() },
           function() { return editor() === null && panel().keptDrafts.length === 0 })
      step("back on Communal", function() { overlay.goTo("communal", "", "notes") }, function() { return grid() !== null })

      // --- an agent's own notes, combined from here ---------------------------------
      step("two of hers", function() {
             sh("for n in soup-a soup-b; do printf '%s\\n' '\"Soup.\"' | agentvoice agents notes sora write $n --line >/dev/null; done") },
           function() { return note("sora", "soup-b") !== null && named("Open soup-b") !== null })
      step("asked, it says whose tab puts one back", function() {
             mover().askCombine(grid().all.filter(function(n) { return n.home === "sora" && n.name.indexOf("soup-") === 0 })) },
           function() { return says("put back on Sora's Notes tab, under More, Earlier notes") })
      step("combined, it says so again, with the way there", function() { click(button("Combine"), "Combine") },
           function() { return says("soup-b can be put back on Sora's Notes tab") && link("Open Sora's Notes tab ›") !== null })
      step("the link opens it", function() { click(link("Open Sora's Notes tab ›"), "the link") },
           function() { return panel() !== null && panel().target === "sora" &&
                               panel().goneList.some(function(r) { return r.g.name === "soup-b" }) })
      step("and Communal again", function() { overlay.goTo("communal", "", "notes") }, function() { return grid() !== null })

      // --- a damaged record ------------------------------------------------------
      step("a damaged shared record is drawn closed",
           function() {
             var f = find(content(), function(i) { return i.placeholder === "Search every note" })
             f.clear()
             sh('printf "{broken" > "$XDG_DATA_HOME/agentvoice/communal/shared-notes/.meta.json"') },
           function() { return note("communal", "seeds") !== null && note("communal", "seeds").readers === null &&
                               !ticked("Theo reads seeds") && !ticked("Sora reads seeds") && says("cannot be read") })
      step("and pressing a box says why, changing nothing",
           function() { click(cell("Theo reads seeds"), "closed box") },
           function() { return mover().note.indexOf("closed") >= 0 })
      return P
    }
  }
}
