// The Application Agents tab (E5) and the Crew map's sidebar for them.
//
//   preview.sh --config bench/preview/configs/crew3.json \
//     --state bench/preview/states/showcase.json --scratch-data --size 900x1400 \
//     --wait 8 --theme NAME --out /tmp/aa appagents
//   preview.sh ... --arg crew ... appagents       # the Crew map, one linked
//   preview.sh ... --arg keys --wait 120 ... appagents
//   grep PREVIEW /tmp/aa.log; cat /tmp/aa.writes
//
// PREVIEW_ARG: MODE
//   tab    the tab as it opens (default).
//   crew   the Crew map, application agent file-agent selected.
//   unaccepted  the tab, file-agent approved without what Claude Code also
//          reads accepted: its card shows the sentence and Accept these.
//   focused  web-agent approved on Antigravity with a log, memo-agent waiting
//          to be; focusedmap: the Crew map with that web-agent selected.
//   clicks Approve on memo-agent with a real click (the approvals list must
//          then hold the fingerprint the card showed), then Remove on it
//          (armed, confirmed): `agentvoice app remove memo-agent` is logged
//          by the stub, which never acts (the daemon moves the folder).
//   plain  a seeded agent named with entities ("&lt;b&gt;Example&lt;/b&gt;"): every
//          Text that shows it, on the tab (its card, an armed Remove) and on
//          the Crew map (the dropdown opened), must be Text.PlainText.
//   confirm, saved   the second question, and Saved with its Undo.
//   change, refused  an agent's own settings, over PREVIEW_APPS (see there).
//   still  File agent approved: what a save moves on the page. Every control's
//          place is read every 30 ms while a switch, a choice, a slider and an Undo
//          are saved; the most any of them moved is printed, and must be 0. With
//          "still:answer" the first list is confirmed and the agent approved, with
//          the pointer on the button: what stands under it must not become another.
//   wake   the "Check the wake phrases" button clicked once: the stub runs
//          this checkout's `agentvoice app wake-check`. Without
//          PREVIEW_WAKE_CLIPS it cannot run in the scratch data (no models),
//          and the tab shows why; with it set to a folder of clips made
//          before (wake_crowd's manifest.json and wavs) it scores them.
//   map9, map9sel, map20, map20sel   the Crew map's drawing (node EM): nine
//          agents (the main one and eight) with eight application agents,
//          or twenty (the sidebar scrolls); "sel" selects Hazel. Run each
//          dark and light, at the narrow and the wide overlay:
//            preview.sh --config bench/preview/configs/agents8.json \
//              --state bench/preview/states/showcase.json --scratch-data \
//              --screen 640x800 --wait 10 --theme NAME --out /tmp/m --arg map9 appagents
//          (--screen 1280x900 for the wide one).
//   teamkeys  with no link and no team saved, from the keyboard alone: put
//          Sora with Hazel (Team up), open the team, link all of it to an
//          application agent (one link per member, saved through the check),
//          Tab through the outline and its dot, and select an agent so only
//          what applies to it stays bright. Every step is a PASS/FAIL line.
//   keys   Tab walks the tab and then the Crew map (every control reached,
//          each with a name, nothing written), then draws a link from a
//          voice agent to an application agent with the keyboard alone:
//          the agent's box, Enter, the Link to dropdown, Down, Enter, Add
//          link. The link must be saved and must carry only ask.
//
// The seed (appagents.seed.py, with --scratch-data) writes three manifests
// and their approvals into the scratch config; the `agentvoice app` stub
// runs this checkout's list against them and only logs a revoke.
import QtQuick
import QtTest
import Quickshell
import Quickshell.Io
import "plugin"

ShellRoot {
  Backdrop { }

  Settings {
    id: overlay
    readonly property string mode: (Quickshell.env("PREVIEW_ARG") || "tab").split(":")[0]
    readonly property bool onMap: overlay.mode === "crew" || overlay.mode === "focusedmap" || overlay.mode.indexOf("map") === 0 || overlay.mode === "teamkeys"
    // PREVIEW_AGENT: the application agent the page opens on. PREVIEW_WINDOW,
    // "WIDTHxHEIGHT@TEXT": the window as a person dragged it, with their text size.
    readonly property var sized: /^(\d+)x(\d+)@(\d+)$/.exec(Quickshell.env("PREVIEW_WINDOW") || "")
    Timer {
      interval: 700
      running: overlay.sized !== null
      onTriggered: { overlay.windowWidth = Number(overlay.sized[1]); overlay.windowHeight = Number(overlay.sized[2]); overlay.windowText = Number(overlay.sized[3]) }
    }
    // PREVIEW_ACCESS: with Access open. PREVIEW_SCROLL: scrolled down so far.
    Timer {
      interval: 2500
      running: overlay.mode === "tab"
      onTriggered: {
        var pg = overlay.appPage()
        if (pg && Quickshell.env("PREVIEW_ACCESS")) pg.accessOpen = true
        overlay.pageScroll.contentY = Number(Quickshell.env("PREVIEW_SCROLL") || 0)
      }
    }
    Component.onCompleted: overlay.open(overlay.onMap ? '{"page":"crew"}'
      : JSON.stringify({ page: "appagents", agent: Quickshell.env("PREVIEW_AGENT") || "" }))

    property int passed: 0
    property int failed: 0
    function check(ok, what) {
      if (ok) passed++; else failed++
      console.warn("PREVIEW " + (ok ? "PASS " : "FAIL ") + what)
    }
    function windowRoot() {
      var i = overlay.pageScroll
      while (i && i.parent) i = i.parent
      return i
    }
    function findIn(item, test) {
      if (!item) return null
      if (test(item)) return item
      var kids = item.children || []
      for (var i = 0; i < kids.length; i++) {
        var hit = findIn(kids[i], test)
        if (hit) return hit
      }
      return null
    }
    // The one on screen first: Approve, Revoke and Remove are built both for an
    // agent that waits and under Access for one that is approved.
    function shown(i) { for (var a = i; a; a = a.parent) if (a.visible === false) return false; return true }
    function named(name) {
      return findIn(overlay.windowRoot(), function(i) { return i.objectName === name && overlay.shown(i) })
             || findIn(overlay.windowRoot(), function(i) { return i.objectName === name })
    }
    function focused() { return overlay.pageScroll ? overlay.pageScroll.Window.activeFocusItem : null }
    function inside(item, box) {
      for (var a = item; a; a = a.parent) if (a === box) return true
      return false
    }
    function candidates(item, out) {
      if (!item || item.visible === false || item.enabled === false) return out
      if (item.activeFocusOnTab === true) out.push(item)
      var kids = item.children || []
      for (var i = 0; i < kids.length; i++) candidates(kids[i], out)
      return out
    }
    function nameOf(item) {
      var n = ""
      try { n = String(item.Accessible.name || "") } catch (e) { n = "" }
      if (n === "" && item.placeholderText !== undefined) n = String(item.placeholderText || "")
      return n
    }
    function describe(item) {
      var t = String(item).split("(")[0]
      return t + (item.objectName ? "#" + item.objectName : "") + " " + overlay.nameOf(item)
    }
    TestEvent { id: input }
    property string writes: ""
    Process {
      id: writesReader
      command: ["sh", "-c", "cat \"$PREVIEW_WRITES\" 2>/dev/null"]
      stdout: StdioCollector { onStreamFinished: overlay.writes = text }
    }
    property string confirms: ""
    Process {
      id: confirmsReader
      command: ["sh", "-c", "cat \"${PREVIEW_WRITES%.writes}.confirms\" 2>/dev/null"]
      stdout: StdioCollector { onStreamFinished: overlay.confirms = text }
    }
    property var keys: null
    function key(k) {
      if (!overlay.keys) overlay.keys = Qt.createQmlObject("import QtTest; TestEvent {}", overlay.pageScroll.contentItem)
      overlay.keys.keyClick(k, Qt.NoModifier, -1)
    }
    function saved(k) { var v = overlay.cfg[k]; return v === undefined ? [] : v }

    // --- the walk -----------------------------------------------------------
    property var plan: Quickshell.env("PREVIEW_APPS") ? ["appagents"] : ["appagents", "crew"]
    property int idx: -1
    property int warm: 0
    property var seen: []
    property var first: null
    property int presses: 0
    property bool walking: false
    property bool done: false
    property int phase: 0       // 0 walk, 1 draw a link from the keyboard
    property int step: 0

    function finishPage() {
      overlay.walking = false
      var label = overlay.plan[overlay.idx]
      var cand = overlay.candidates(overlay.pageScroll.contentItem, [])
      var missing = cand.filter(function(c) { return overlay.seen.indexOf(c) < 0 }).map(overlay.describe)
      var unnamed = overlay.seen.filter(function(s) { return overlay.nameOf(s) === "" }).map(overlay.describe)
      console.warn("PREVIEW " + label + ": " + overlay.seen.length + " stops, " + overlay.presses + " presses")
      overlay.check(overlay.presses < 400, label + ": Tab comes back round to where it started")
      overlay.check(missing.length === 0, label + ": every focusable control is reached by Tab"
                    + (missing.length ? " (missed " + missing.length + ": " + missing.slice(0, 6).join("; ") + ")" : ""))
      overlay.check(unnamed.length === 0, label + ": everything reached has a name"
                    + (unnamed.length ? " (" + unnamed.slice(0, 6).join("; ") + ")" : ""))
    }

    Timer {
      id: tick
      interval: 40
      repeat: true
      running: overlay.mode === "keys"
      onTriggered: {
        if (overlay.done || !overlay.store.loaded) return
        if (overlay.phase === 1) { overlay.drawStep(); return }
        if (overlay.idx < 0) { overlay.idx = 0; overlay.goTo(overlay.plan[0], Quickshell.env("PREVIEW_AGENT") || "", "")
          var ap = overlay.appPage()
          if (ap && Quickshell.env("PREVIEW_ACCESS")) ap.accessOpen = true
          overlay.warm = 0; return }
        if (!overlay.walking) {
          if (++overlay.warm < 100) return          // the lister and the crew's own readings
          overlay.seen = []; overlay.first = null; overlay.presses = 0
          overlay.named("settingsCard").forceActiveFocus()
          overlay.walking = true
          overlay.key(Qt.Key_Tab)
          return
        }
        var f = overlay.focused()
        if (f && overlay.first === null) overlay.first = f
        else if (f && f === overlay.first) { overlay.finishPage(); overlay.next(); return }
        if (f) {
          console.warn("PREVIEW   stop " + overlay.presses + ": " + overlay.describe(f))
          if (overlay.seen.indexOf(f) < 0) overlay.seen.push(f)
        }
        if (++overlay.presses >= 400) { overlay.finishPage(); overlay.next(); return }
        overlay.key(Qt.Key_Tab)
      }
    }
    function next() {
      overlay.idx++
      if (overlay.idx >= overlay.plan.length && overlay.plan.length === 1) { overlay.finishAll(); return }
      if (overlay.idx < overlay.plan.length) { overlay.goTo(overlay.plan[overlay.idx], "", ""); overlay.warm = 0; return }
      overlay.phase = 1
      overlay.step = 0
      overlay.goTo("crew", "", "")
      overlay.warm = 0
    }

    // --- a link drawn with the keyboard alone ---------------------------------
    property string from: ""
    function drawStep() {
      if (overlay.step === 0) {
        if (++overlay.warm < 100) return
        var page = overlay.findIn(overlay.pageScroll, function(i) { return i.commit !== undefined && i.linksQuarantining !== undefined })
        // A voice agent not yet linked to the last application agent (the
        // dropdown's last option, which Down reaches).
        var want = page && page.appIds.length > 0 ? page.appIds[page.appIds.length - 1] : ""
        overlay.from = ""
        for (var k = 0; page && k < page.ids.length; k++)
          if (overlay.from === "" && page.ids[k] !== want && page.linkOf(page.ids[k], want) === null) overlay.from = page.ids[k]
        overlay.check(overlay.from !== "" && page.appIds.length > 0,
                      "the Crew map has a voice agent and an application agent to link")
        var box = overlay.named("agent:" + overlay.from)
        if (box) box.forceActiveFocus()
        overlay.key(Qt.Key_Return)
        overlay.step = 1
        overlay.warm = 0
        return
      }
      if (overlay.step === 1) {
        if (++overlay.warm < 10) return
        var dd = overlay.findIn(overlay.pageScroll, function(i) {
          return i.options !== undefined && i.currentLabel !== undefined && i.options.length > 0 && String(i.options[0].label).indexOf("Link to") === 0 })
        overlay.check(dd !== null, "the agent's inspector has the Link to dropdown")
        if (!dd) { overlay.finishAll(); return }
        var tr = overlay.findIn(dd, function(i) { return i.activeFocusOnTab === true })
        tr.forceActiveFocus()
        overlay.dd = dd
        overlay.key(Qt.Key_Return)           // open
        overlay.step = 2
        overlay.warm = 0
        return
      }
      if (overlay.step === 2) {
        if (++overlay.warm < 6) return
        // Down to the end of the list, where the application agents are.
        for (var i = 0; i < overlay.dd.options.length; i++) overlay.key(Qt.Key_Down)
        overlay.key(Qt.Key_Return)
        overlay.step = 3
        overlay.warm = 0
        return
      }
      if (overlay.step === 3) {
        if (++overlay.warm < 8) return
        var v = overlay.dd.value
        var page2 = overlay.findIn(overlay.pageScroll, function(i) { return i.commit !== undefined && i.linksQuarantining !== undefined })
        overlay.check(page2.appIds.indexOf(v) >= 0, "the dropdown chose an application agent from the keyboard: " + v)
        overlay.target = v
        var add = overlay.findIn(overlay.pageScroll, function(i) { return i.clicked !== undefined && i.text === "Add link" && i.visible })
        overlay.check(add !== null && add.activeFocusOnTab === true, "Add link is a Tab stop")
        if (add) add.forceActiveFocus()
        overlay.key(Qt.Key_Space)
        overlay.step = 4
        overlay.warm = 0
        return
      }
      if (overlay.step === 4) {
        if (++overlay.warm < 150) return
        var pg = overlay.findIn(overlay.pageScroll, function(i) { return i.commit !== undefined && i.linksQuarantining !== undefined })
        console.warn("PREVIEW note=" + pg.saveNote + " sel=" + JSON.stringify(pg.selected) + " from=" + overlay.from + " target=" + overlay.target + " links=" + JSON.stringify(overlay.saved("crewLinks")))
        var links = overlay.saved("crewLinks").filter(function(l) { return l.from === overlay.from && l.to === overlay.target })
        overlay.check(links.length === 1 && links[0].allow.join() === "ask", "the link into the application agent saved, carrying only ask: " + JSON.stringify(links))
        overlay.finishAll()
      }
    }
    property var dd: null
    property string target: ""
    function finishAll() {
      overlay.done = true
      console.warn("PREVIEW DONE " + overlay.passed + " passed, " + overlay.failed + " failed")
    }

    // --- clicks ---------------------------------------------------------------
    property int cstep: 0
    property string shownPrint: ""
    function appPage() { return overlay.findIn(overlay.pageScroll, function(i) { return i.approveRefusal !== undefined && i.writeApprovals !== undefined }) }
    function reveal(item) {
      var f = overlay.pageScroll
      var y = item.mapToItem(f.contentItem, 0, 0).y
      f.contentY = Math.max(0, Math.min(y - 120, f.contentHeight - f.height))
    }
    Timer {
      interval: 1500
      repeat: true
      running: overlay.mode === "clicks" && overlay.store.loaded
      onTriggered: {
        var pg = overlay.appPage()
        if (overlay.done || ((!pg || pg.report === null) && overlay.cstep < 13)) return
        if (overlay.cstep === 0) {
          if (pg.chosen !== "memo-agent") { pg.pick("memo-agent"); return }
          var row = pg.rows.filter(function(r) { return r.id === "memo-agent" })[0]
          overlay.check(row !== undefined && row.state === "unapproved", "memo-agent waits for approval")
          overlay.shownPrint = row ? row.fingerprint : ""
          var b = overlay.named("approve:memo-agent")
          overlay.check(b !== null && b.enabled, "its Approve button is on")
          overlay.reveal(b)
          input.mouseClick(b, b.width / 2, b.height / 2, Qt.LeftButton, Qt.NoModifier, -1)
        } else if (overlay.cstep === 1) {
          var got = overlay.saved("appAgentApprovals").filter(function(e) { return e.id === "memo-agent" })
          overlay.check(got.length === 1 && got[0].fingerprint === overlay.shownPrint && /^[0-9a-f]{32}$/.test(got[0].fingerprint),
                        "Approve saved the fingerprint the card showed: " + (got[0] ? got[0].fingerprint : "nothing"))
          overlay.check(got.length === 1 && got[0].listen === true && got[0].level === "edits", "with listening on and the level it asked for")
        } else if (overlay.cstep === 2) {
          // Three choices at once: each saved in turn, the last of a kind wins.
          pg.setListen("memo-agent", false)
          pg.setLevel("memo-agent", "edits", "ask")
          pg.setChoice("memo-agent", "effort", "high")
          pg.setListen("memo-agent", true)
          overlay.check(pg.shownEntry("memo-agent").level === "ask" && pg.shownEntry("memo-agent").listen === true, "choices still being saved are shown as chosen")
        } else if (overlay.cstep < 8) {
          if (pg.edits.length > 0 && overlay.cstep === 7) overlay.cstep--
        } else if (overlay.cstep === 8) {
          var end = overlay.saved("appAgentApprovals").filter(function(e) { return e.id === "memo-agent" })[0]
          overlay.check(end && end.level === "ask" && end.listen === true && end.effort === "high" && pg.writeNote === "",
                        "and all of them were saved: " + JSON.stringify(end ? [end.level, end.listen, end.effort] : null) + pg.writeNote)
          pg.accessOpen = true
          var rm = overlay.named("remove:memo-agent")
          overlay.check(rm !== null, "memo-agent has a Remove button")
          overlay.reveal(rm)
          rm.arm()
        } else if (overlay.cstep === 9) {
          overlay.named("remove:memo-agent").confirm()
        } else if (overlay.cstep === 10) {
          writesReader.running = true
          confirmsReader.running = true
        } else if (overlay.cstep === 11) {
          // What the daemon was told: the Approve is said to be one, the choices after it are not.
          var said = overlay.confirms.trim().split("\n").map(function(l) { return JSON.parse(l) }).filter(function(r) { return r.key === "appAgentApprovals" })
          overlay.check(said.length >= 2 && JSON.stringify(said[0].approve) === '["memo-agent"]', "Approve is announced as an approval of memo-agent: " + JSON.stringify(said.map(function(r) { return r.approve || null })))
          overlay.check(said.slice(1).every(function(r) { return !("approve" in r) }), "and no choice made after it is")
          overlay.check(overlay.writes.indexOf("agentvoice app remove memo-agent") >= 0, "Remove ran agentvoice app remove memo-agent")
          overlay.check(overlay.named("appcard:memo-agent") !== null, "and the preview's stub moved no folder (it only logs)")
        } else if (overlay.cstep === 12) {
          // Left with the second of two choices still waiting its turn.
          if (pg.waitWhy() !== "" || pg.pendingRevokes().length > 0) { overlay.cstep-- } else {
            var here = pg.savedNow()
            overlay.check(here !== null && here.some(function(e) { return e.id === "memo-agent" }), "the page can read the saved approvals at once")
            pg.setLevel("memo-agent", "edits", "edits")
            pg.setLevel("memo-agent", "edits", "ask")
            overlay.goTo("overview", "", "")
          }
        } else if (overlay.cstep === 14) {
          var kept = overlay.store.cfg.appAgentApprovals.filter(function(e) { return e.id === "memo-agent" })[0]
          overlay.check(kept && kept.level === "ask" && overlay.folders.appWarning === "", "the last choice is saved though the page was left: " + (kept ? kept.level : "gone") + overlay.folders.appWarning)
          overlay.finishAll()
        }
        overlay.cstep++
      }
    }

    // confirm, saved: one change sent, for a picture of what the page says next.
    Timer {
      interval: 5000
      running: overlay.mode === "confirm" || overlay.mode === "saved"
      onTriggered: {
        var sec = overlay.named("appSections")
        sec.changed(overlay.mode === "confirm" ? { neverTouch: [] } : { limit: 3 }, "", sec.agent.choices.rev)
      }
    }

    // --- still: nothing moves because of a save ---------------------------------------------
    property var places: ({})
    property real moved: 0
    property string mover: ""
    property int stillStep: 0
    property int stillWait: 0
    readonly property bool answering: (Quickshell.env("PREVIEW_ARG") || "") === "still:answer"
    function controls() {
      var out = {}
      function walk(i) {
        if (!i || i.visible === false) return
        if (i.objectName && /^(part|switch|choice|slider|entry|add|act|box|talk|access|appcard|approve|remove|makeOne)/.test(i.objectName))
          out[i.objectName] = i.mapToItem(null, 0, 0).y
        var kids = i.children || []
        for (var k = 0; k < kids.length; k++) walk(kids[k])
      }
      walk(overlay.pageScroll)
      return out
    }
    function begin() { overlay.places = overlay.controls(); overlay.moved = 0; overlay.mover = "" }
    function watchThem() {
      var now = overlay.controls()
      for (var n in overlay.places) if (now[n] !== undefined && !overlay.below(n) && Math.abs(now[n] - overlay.places[n]) > overlay.moved) {
        overlay.moved = Math.abs(now[n] - overlay.places[n])
        overlay.mover = n
      }
    }
    property int revBefore: 0
    function revNow() { var c = overlay.appPage().agent.choices; return c ? c.rev : -1 }
    // A question opens under its setting: what is below it in that column makes room.
    property var asker: null
    function below(n) {
      if (overlay.asker === null) return false
      var it = overlay.named(n)
      return it !== null && it.mapToItem(null, 0, 0).x >= overlay.asker.x - 60 && overlay.places[n] > overlay.asker.y
    }
    function still(what) {
      if (what.indexOf(":asks") > 0) overlay.check(overlay.named("appConfirm") !== null && overlay.named("appConfirm").visible, what + ": asks a second time")
      else overlay.check(overlay.revNow() > overlay.revBefore, what + ": was saved, " + overlay.revBefore + " to " + overlay.revNow())
      overlay.check(overlay.moved < 0.5, what + ": the most anything moved is " + overlay.moved.toFixed(1) + " px" + (overlay.mover !== "" ? " (" + overlay.mover + ")" : "")
                    + ", " + Object.keys(overlay.places).length + " places watched")
    }
    // What a press where `was` stood would reach now.
    function under(point) {
      var hit = ""
      function walk(i) {
        if (!i || i.visible === false) return
        var p = i.mapToItem(null, 0, 0)
        if (i.objectName && /^(switch|choice|slider|add|act|talk|access|appcard|approve|remove|makeOne|wakeCheck|heldConfirm)/.test(i.objectName)
            && point.x >= p.x && point.x <= p.x + i.width && point.y >= p.y && point.y <= p.y + i.height) hit = i.objectName
        var kids = i.children || []
        for (var k = 0; k < kids.length; k++) walk(kids[k])
      }
      walk(overlay.pageScroll)
      return hit
    }
    property var spot: null
    Timer {
      interval: 30
      repeat: true
      running: overlay.mode === "still" && overlay.store.loaded && !overlay.done
      onTriggered: {
        var pg = overlay.appPage()
        if (!pg || pg.report === null || pg.agent === null) return
        overlay.watchThem()
        if (++overlay.stillWait < 150) return
        overlay.stillWait = 0
        var steps = overlay.answering ? ["", "heldConfirmAll", "approve:" + pg.chosen]
                                      : ["", "switch:folderMap", "choice:depth", "slider:answers", "slider:limit", "switch:folderMap", "undo", "choice:depth:asks", "appConfirmGo"]
        if (overlay.stillStep > 0) {
          if (overlay.answering) {
            var now = overlay.under(overlay.spot)
            overlay.check(overlay.stillStep === 1 ? !pg.report.hold || pg.report.hold.changes.length === 0 : pg.agent.state === "approved", steps[overlay.stillStep] + ": was taken")
            overlay.check(now === "" || now === steps[overlay.stillStep], steps[overlay.stillStep] + ": a second press there would reach " + (now || "nothing"))
          } else {
            overlay.still(steps[overlay.stillStep])
            if (steps[overlay.stillStep] === "appConfirmGo") {
              var next = overlay.under(overlay.spot)
              overlay.check(next === "", "a second press on Change it anyway would reach " + (next || "nothing"))
            }
          }
        }
        if (++overlay.stillStep >= steps.length) { overlay.finishAll(); return }
        var name = steps[overlay.stillStep]
        var b = name === "undo" ? (overlay.named("undo:folderMap") || overlay.buttonIn("appSaved")) : overlay.named(name.replace(":asks", ""))
        if (!b) { overlay.check(false, name + " is there"); return }
        if (name !== "undo") overlay.reveal(b)
        overlay.begin()
        overlay.revBefore = overlay.revNow()
        if (name === "choice:depth:asks") { var second = overlay.findIn(b, function(i) { return i.text === "Names, then inside files" && i.clicked !== undefined && i.visible }); if (second) b = second }
        var to = name === "choice:depth" ? { x: 12, y: b.height / 2 } : name.indexOf("slider") === 0 ? { x: b.width * (name === "slider:limit" ? 0.1 : 0.7), y: b.height / 2 } : { x: b.width / 2, y: b.height / 2 }
        overlay.asker = name === "choice:depth:asks" || name === "appConfirmGo" ? overlay.named("part:depth").mapToItem(null, 0, 0) : null
        overlay.spot = b.mapToItem(null, to.x, to.y)
        input.mouseMove(b, to.x - 2, to.y, -1, Qt.NoButton, Qt.NoModifier)
        input.mouseMove(b, to.x, to.y, -1, Qt.NoButton, Qt.NoModifier)
        input.mouseClick(b, to.x, to.y, Qt.LeftButton, Qt.NoModifier, -1)
      }
    }

    // --- plain: markup-looking names are never rendered ---------------------------
    property int pstep: 0
    function shownTexts(needle) {
      var out = []
      function walk(i) {
        if (!i) return
        if (typeof i.text === "string" && i.text.indexOf(needle) >= 0 && i.textFormat !== undefined) out.push(i)
        var kids = i.children || []
        for (var k = 0; k < kids.length; k++) walk(kids[k])
      }
      walk(overlay.windowRoot())
      return out
    }
    function allPlain(label, min) {
      var hits = overlay.shownTexts("&lt;b&gt;Example")
      var bad = hits.filter(function(h) { return h.textFormat !== Text.PlainText })
      overlay.check(hits.length >= min && bad.length === 0, label + ": " + hits.length + " Text items show the name, " + bad.length + " not plain")
    }
    Timer {
      interval: 2500
      repeat: true
      running: overlay.mode === "plain" && overlay.store.loaded
      onTriggered: {
        var pg = overlay.appPage()
        if (overlay.pstep === 0) {
          if (!pg || pg.report === null) return
          pg.pick("entity-agent")
          overlay.allPlain("its card and its box", 2)
          pg.accessOpen = true
          var rm = overlay.named("remove:entity-agent")
          overlay.check(rm !== null, "the entity agent has a Remove button")
          if (rm) { overlay.reveal(rm); rm.arm() }
        } else if (overlay.pstep === 1) {
          overlay.allPlain("the armed Remove's question", 2)
          overlay.goTo("crew", "", "")
        } else if (overlay.pstep === 2) {
          var page = overlay.findIn(overlay.pageScroll, function(i) { return i.commit !== undefined && i.linksQuarantining !== undefined })
          var box = overlay.named("agent:" + (page && page.ids.length > 1 ? page.ids[1] : "main"))
          if (box) { box.forceActiveFocus(); overlay.key(Qt.Key_Return) }
        } else if (overlay.pstep === 3) {
          var dd = overlay.findIn(overlay.pageScroll, function(i) {
            return i.options !== undefined && i.currentLabel !== undefined && i.options.length > 0 && String(i.options[0].label).indexOf("Link to") === 0 })
          overlay.check(dd !== null, "the Link to dropdown is there")
          if (dd) overlay.findIn(dd, function(i) { return i.activeFocusOnTab === true }).forceActiveFocus()
          overlay.key(Qt.Key_Return)
        } else if (overlay.pstep === 4) {
          overlay.allPlain("the Crew map's Link to list", 1)
          overlay.finishAll()
        }
        overlay.pstep++
      }
    }

    Timer {
      interval: 4000
      running: overlay.mode === "wake" && overlay.store.loaded
      onTriggered: {
        var b = overlay.named("wakeCheckButton")
        overlay.check(b !== null, "the Check the wake phrases button is there")
        if (b) { overlay.reveal(b); input.mouseClick(b, b.width / 2, b.height / 2, Qt.LeftButton, Qt.NoModifier, -1) }
      }
    }

    // --- change: an agent's own settings, over a saved report (PREVIEW_APPS) -------------
    // Every request is what ui/parts would send up, by its signals; what the
    // page did with it is read back from the page and from <out>.changes.
    //   change     a save and its Undo, a loosening asked twice (Cancel has the
    //              keyboard), Start again, a talk, then a web-agent approved: its
    //              settings are made first and the entry written has its rules
    //   refused    with PREVIEW_APPCHANGE=stale, silent or moved: nothing saved, and why
    property int chstep: 0
    property int settledBefore: 0
    property var armed: null
    property string sent: ""
    Process {
      id: sentReader
      command: ["sh", "-c", "cat \"${PREVIEW_WRITES%.writes}.changes\" 2>/dev/null"]
      stdout: StdioCollector { onStreamFinished: overlay.sent = text }
    }
    function click(name) {
      var b = overlay.named(name)
      if (!b || !b.visible) { overlay.check(false, name + " is there to click"); return }
      overlay.reveal(b)
      input.mouseClick(b, b.width / 2, b.height / 2, Qt.LeftButton, Qt.NoModifier, -1)
    }
    function wordsOf(name) { var n = overlay.named(name); return n && n.visible ? String(n.words) : "" }
    function buttonIn(name) { return overlay.findIn(overlay.named(name), function(i) { return i.clicked !== undefined && i.accessibleName !== undefined && i.visible }) }
    function press(b) { if (b) { overlay.reveal(b); input.mouseClick(b, b.width / 2, b.height / 2, Qt.LeftButton, Qt.NoModifier, -1) } }
    Timer {
      interval: 1600
      repeat: true
      running: (overlay.mode === "change" || overlay.mode === "refused") && overlay.store.loaded && !overlay.done
      onTriggered: {
        var pg = overlay.appPage()
        if (!pg || pg.report === null) return
        var sec = overlay.named("appSections")
        var row = pg.agent
        if (overlay.mode === "refused") {
          var how = Quickshell.env("PREVIEW_APPCHANGE")
          if (overlay.chstep === 0) {
            overlay.settledBefore = pg.settled
            if (how === "moved") { pg.pick("web-agent"); overlay.chstep = 1; return }
            sec.changed({ limit: 9 }, "", row.choices.rev)
          } else if (overlay.chstep === 1 && how === "moved") overlay.click("approve:web-agent")
          else if (overlay.chstep === 3) {
            overlay.check(overlay.wordsOf("appTrouble") !== "", how + ": the page says why: " + overlay.wordsOf("appTrouble"))
            overlay.check(overlay.wordsOf("appSaved") === "", how + ": and does not say saved")
            overlay.check(pg.settled > overlay.settledBefore, how + ": the parts are told to go back")
            if (how === "moved")
              overlay.check(overlay.saved("appAgentApprovals").every(function(e) { return e.id !== "web-agent" }), "moved: nothing was approved")
            overlay.finishAll()
          }
          overlay.chstep++
          return
        }
        if (overlay.chstep === 0) {
          overlay.check(sec.canChange === true, "file-agent's settings can be changed")
          sec.changed({ answers: 3 }, "", row.choices.rev)
        } else if (overlay.chstep === 1) {
          overlay.check(row.choices.values.answers === 3 && overlay.wordsOf("appSaved") === "Saved.", "a change is saved, and said")
          overlay.press(overlay.buttonIn("appSaved"))
        } else if (overlay.chstep === 2) {
          overlay.check(row.choices.values.answers === 5, "Undo puts it back: " + row.choices.values.answers)
          sec.changed({ neverTouch: [] }, "", row.choices.rev)
        } else if (overlay.chstep === 3) {
          var box = overlay.named("appConfirm")
          overlay.check(box.visible && row.choices.values.neverTouch.length === 1, "loosening asks a second time and has saved nothing")
          overlay.check(box.rows.length === 1 && box.rows[0].was === "~/Documents/taxes" && box.rows[0].now === "None", "with what it was and would be: " + JSON.stringify(box.rows))
          var at = overlay.focused()
          overlay.check(at !== null && at.objectName === "appConfirmCancel", "and Cancel has the keyboard")
          overlay.key(Qt.Key_Return)
        } else if (overlay.chstep === 4) {
          var back = overlay.focused()
          overlay.check(back !== null && back.objectName === "appcard:file-agent", "and the keyboard goes to its card: " + (back ? back.objectName : "nowhere"))
          overlay.check(!overlay.named("appConfirm").visible && row.choices.values.neverTouch.length === 1, "Enter cancels")
          sec.changed({ neverTouch: [] }, "", row.choices.rev)
        } else if (overlay.chstep === 5) {
          overlay.click("appConfirmGo")
        } else if (overlay.chstep === 6) {
          overlay.check(row.choices.values.neverTouch.length === 0, "said yes, it is saved")
          pg.pick("notes-helper")
        } else if (overlay.chstep === 7) {
          overlay.check(overlay.wordsOf("appChoices").indexOf("can't start") >= 0, "choices that can't be read stop it, with why: " + overlay.wordsOf("appChoices"))
          overlay.check(sec.canChange === false, "and nothing of it can be changed")
          overlay.press(overlay.buttonIn("appChoices"))
        } else if (overlay.chstep === 8) {
          overlay.check(overlay.named("appConfirm").visible && overlay.named("appConfirm").confirmText === "Start again", "Start again asks first")
          overlay.click("appConfirmGo")
        } else if (overlay.chstep === 9) {
          overlay.check(row.choices.state === "ok" && overlay.wordsOf("appChoices") === "", "and then it can be used")
          pg.pick("watcher")
        } else if (overlay.chstep === 10) {
          overlay.check(sec.item === "w1a2b3c4d", "the first watch's settings show")
          sec.itemPicked("w5e6f7a8b")
        } else if (overlay.chstep === 11) {
          overlay.check(sec.item === "w5e6f7a8b", "and another's when it is picked")
          sec.stopped("w5e6f7a8b", 1)
        } else if (overlay.chstep === 12) {
          overlay.check(sec.item === "w1a2b3c4d", "stopped, the first one's show again")
          sec.added("the download; in\nFirefox")
        } else if (overlay.chstep === 13) {
          overlay.check(overlay.wordsOf("appHeard") !== "" && overlay.wordsOf("appSaved") !== "", "asking for a watch says so and keeps the Undo of the last stop")
          overlay.press(overlay.buttonIn("appSaved"))
        } else if (overlay.chstep === 14) {
          overlay.check(pg.itemList(row).some(function(i) { return i.id === "w5e6f7a8b" }), "Undo brings the watch back")
          overlay.click("talk:watcher")
        } else if (overlay.chstep === 15) {
          overlay.check(overlay.wordsOf("appHeard").indexOf("Listening") === 0, "Change it by talking listens")
          pg.accessOpen = true
        } else if (overlay.chstep === 16) {
          var acc = overlay.named("applisten:watcher")
          overlay.check(acc !== null && acc.visible && acc.checked === true, "Access is this agent's: its wake phrase is listened for")
          overlay.armed = overlay.named("remove:watcher")
          overlay.reveal(overlay.armed)
          overlay.armed.arm()
        } else if (overlay.chstep === 17) {
          overlay.check(overlay.armed.armed, "Remove asks")
          overlay.key(Qt.Key_BracketRight)
        } else if (overlay.chstep === 18) {
          overlay.check(pg.chosen === "web-agent" && !overlay.armed.armed, "] goes to the next agent and the question about this one is dropped")
          var on = overlay.focused()
          overlay.check(on !== null && on.objectName === "appcard:web-agent", "with the keyboard on its card")
          pg.accessOpen = false
        } else if (overlay.chstep === 19) {
          overlay.click("approve:web-agent")
        } else if (overlay.chstep === 21) {
          var got = overlay.saved("appAgentApprovals").filter(function(e) { return e.id === "web-agent" })
          overlay.check(got.length === 1 && got[0].fingerprint === "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa" && Array.isArray(got[0].rules), "approved after its settings were made: " + JSON.stringify(got[0] ? got[0].rules : null))
          overlay.check(pg.agent.state === "approved", "and it shows as approved")
          sentReader.running = true
          writesReader.running = true
        } else if (overlay.chstep === 22) {
          overlay.check(/"op":"start"/.test(overlay.sent), "`start` was sent before the approval")
          overlay.check(overlay.writes.indexOf("Firefox") < 0 && overlay.writes.indexOf("agentvoice type watcher --line") >= 0, "the words for Watcher are never in argv")
          overlay.finishAll()
        }
        overlay.chstep++
      }
    }

    // "tab:3" scrolls to 3 tenths of the way down, for the shots below the fold
    // ("unaccepted:3" and "focused:3" the same).
    Timer {
      interval: 5000
      running: overlay.mode === "tab" || overlay.mode === "unaccepted" || overlay.mode === "focused"
      onTriggered: {
        var f = Number((Quickshell.env("PREVIEW_ARG") || "").split(":")[1] || 0) / 10
        var sc = overlay.pageScroll
        // PREVIEW_ACCESS=1: with Access open.
        var pg = overlay.appPage()
        if (pg && Quickshell.env("PREVIEW_ACCESS")) pg.accessOpen = true
        if (f > 0 && sc) sc.contentY = f * Math.max(0, sc.contentHeight - sc.height)
      }
    }

    // The crew mode: select the application agent so its inspector is drawn.
    Timer {
      interval: 3500
      running: overlay.mode === "crew" || overlay.mode === "focusedmap"
      onTriggered: {
        var page = overlay.findIn(overlay.pageScroll, function(i) { return i.commit !== undefined && i.linksQuarantining !== undefined })
        if (page) page.select({ kind: "agent", id: (overlay.mode === "focusedmap" ? "web-agent" : "file-agent") })
      }
    }

    // --- the Crew map's drawing: a map with one agent selected ----------------------
    Timer {
      interval: 4500
      running: overlay.mode === "map9sel" || overlay.mode === "map20sel"
      onTriggered: {
        var page = overlay.findIn(overlay.pageScroll, function(i) { return i.commit !== undefined && i.linksQuarantining !== undefined })
        if (page) page.select({ kind: "agent", id: "hazel" })
      }
    }

    // --- teamkeys: a team made, linked and an agent selected from the keyboard -----
    property int tk: 0
    property int tkWait: 0
    property string tkTeam: ""
    function crewPage() { return overlay.findIn(overlay.pageScroll, function(i) { return i.commit !== undefined && i.linksQuarantining !== undefined }) }
    function focusItem(item) { if (item) item.forceActiveFocus() }
    function dropdownIn(prefix) {
      return overlay.findIn(overlay.pageScroll, function(i) {
        return i.options !== undefined && i.currentLabel !== undefined && i.options.length > 0 && i.visible && String(i.options[0].label).indexOf(prefix) === 0 })
    }
    function chooseIn(dd, wanted) {
      // Open it from its own Tab stop, then Down to the option and Enter.
      var tr = overlay.findIn(dd, function(i) { return i.activeFocusOnTab === true })
      tr.forceActiveFocus()
      overlay.key(Qt.Key_Return)
      var at = 0
      for (var i = 0; i < dd.options.length; i++) if (dd.options[i].value === wanted) at = i
      var from = 0
      for (var j = 0; j < dd.options.length; j++) if (dd.options[j].value === dd.value) from = j
      for (var k = from; k < at; k++) overlay.key(Qt.Key_Down)
      for (var m = from; m > at; m--) overlay.key(Qt.Key_Up)
      overlay.key(Qt.Key_Return)
    }
    Timer {
      interval: 400
      repeat: true
      running: overlay.mode === "teamkeys" && overlay.store.loaded
      onTriggered: {
        if (overlay.done) return
        var page = overlay.crewPage()
        if (!page) return
        if (overlay.tkWait > 0) { overlay.tkWait--; return }
        var wait = 4
        if (overlay.tk === 0) {
          if (page.appIds.length === 0 || page.ids.length < 3) return
          overlay.check(page.plan.teams.length === 0 && overlay.saved("crewLinks").length === 0 && overlay.saved("crewTeams").length === 0,
                        "teamkeys: it starts with no team and no link")
          overlay.focusItem(overlay.named("agent:sora"))
          overlay.key(Qt.Key_Return)                    // select Sora from the keyboard
        } else if (overlay.tk === 1) {
          overlay.check(page.isSelectedAgent("sora"), "Enter on Sora's box selects it")
          var dd = overlay.dropdownIn("Team up with")
          overlay.check(dd !== null, "its inspector has the Team up choice")
          if (!dd) { overlay.finishAll(); return }
          overlay.chooseIn(dd, "hazel")
        } else if (overlay.tk === 2) {
          var up = overlay.named("teamUp")
          overlay.check(up !== null && up.activeFocusOnTab === true, "Team up is a Tab stop")
          overlay.focusItem(up)
          overlay.key(Qt.Key_Space)
          wait = 10
        } else if (overlay.tk === 3) {
          var teams = overlay.saved("crewTeams")
          overlay.check(teams.length === 1 && teams[0].members.slice().sort().join() === "hazel,sora",
                        "Team up saved one team of Sora and Hazel: " + JSON.stringify(teams))
          overlay.check(overlay.saved("crewLinks").length === 0, "and no link: a team grants nothing")
          overlay.tkTeam = teams.length ? teams[0].name : ""
          overlay.check(page.plan.teams.length === 1 && overlay.named("team:" + overlay.tkTeam) !== null, "the map draws its outline")
          var o = overlay.named("team:" + overlay.tkTeam)
          overlay.check(o !== null && o.activeFocusOnTab === true && overlay.nameOf(o) !== "", "the outline takes Tab and has a name: " + (o ? overlay.nameOf(o) : ""))
          var h = overlay.named("dot:team:" + overlay.tkTeam)
          overlay.check(h !== null && h.activeFocusOnTab === true && overlay.nameOf(h) !== "", "its dot takes Tab and has a name: " + (h ? overlay.nameOf(h) : ""))
          overlay.focusItem(o)
          overlay.key(Qt.Key_Return)                     // open the team
        } else if (overlay.tk === 4) {
          overlay.check(page.selectedTeam() !== null, "Enter on the outline opens the team")
          var tl = overlay.dropdownIn("Link all to")
          overlay.check(tl !== null, "the team's inspector has Link all to")
          if (!tl) { overlay.finishAll(); return }
          overlay.chooseIn(tl, page.appIds[0])
        } else if (overlay.tk === 5) {
          var add = overlay.named("teamAddLinks")
          overlay.check(add !== null && add.enabled && add.text === "Add 2 links", "the button says it writes 2 links: " + (add ? add.text : "missing"))
          overlay.focusItem(add)
          overlay.key(Qt.Key_Space)
          wait = 30
        } else if (overlay.tk === 6) {
          var links = overlay.saved("crewLinks")
          var want = page.appIds[0]
          var got = links.filter(function(l) { return l.to === want }).map(function(l) { return l.from }).sort().join()
          overlay.check(links.length === 2 && got === "hazel,sora" && links.every(function(l) { return l.allow.join() === "ask" }),
                        "one link per member saved, each carrying only ask: " + JSON.stringify(links))
          overlay.check(page.plan.lines.length === 1 && page.plan.lines[0].key.indexOf("team:" + overlay.tkTeam + ">") === 0,
                        "and drawn as one line from the outline: " + JSON.stringify(page.plan.lines.map(function(L) { return L.key })))
          // Tab from the outline reaches its dot.
          overlay.focusItem(overlay.named("team:" + overlay.tkTeam))
          var reached = false
          for (var n = 0; n < 60 && !reached; n++) {
            overlay.key(Qt.Key_Tab)
            var f = overlay.focused()
            reached = f !== null && f.objectName === "dot:team:" + overlay.tkTeam
          }
          overlay.check(reached, "Tab from the outline reaches the outline's dot")
          overlay.focusItem(overlay.named("agent:hazel"))
          overlay.key(Qt.Key_Return)                    // select a member from the keyboard
        } else if (overlay.tk === 7) {
          overlay.check(page.isSelectedAgent("hazel"), "Enter on Hazel's box selects it")
          var sp = page.spotlight
          overlay.check(sp !== null && sp.lines.length === 1 && sp.lines[0].indexOf("team:" + overlay.tkTeam + ">") === 0 && sp.teams[0] === overlay.tkTeam,
                        "only what applies to it stays bright, the team's line included: " + JSON.stringify(sp))
          var box = overlay.named("agent:main")
          overlay.check(box !== null && box.dim === true, "an agent it has nothing to do with is faded")
          overlay.finishAll()
          return
        }
        overlay.tk++
        overlay.tkWait = wait
      }
    }
  }
}
