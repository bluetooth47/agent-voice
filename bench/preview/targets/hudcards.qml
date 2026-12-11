// The readout's cards (multi-agent M2), drawn by the real widget -- Panel,
// its state-file parse and its Hud -- from the M0 fixtures in
// tests/fixtures/hud/, and the transitions a still picture cannot show.
//
//   bench/preview/preview.sh --state tests/fixtures/hud/cards-01-stacked.json \
//     --size 640x1000 --corner top-right hudcards
//
// draws one scene as the daemon would leave it. With --arg SCRIPT it plays a
// script instead: step N runs PREVIEW_GAP * N seconds after the first, which
// runs 0.8 s before the first shot, so `--shots` one more than the steps
// catches each step's result. Each step writes a fixture into the scratch
// state file (--state is what gives it one; any fixture will do), moves the
// synthetic pointer (QtTest's TestEvent: nobody's real pointer moves) or
// clicks "more", and logs PREVIEW lines: the rows, and PASS/FAIL checks of
// what is visible on the readout's window.
//
//   erase-rest   03-message, then the same scene with the message gone
//   erase-hover  ... with the pointer held on Sora's card throughout
//   erase-unfold ... with Sora's card unfolded by "more"
//   erase-leave  03-message, pointer on Sora, then Sora's whole card leaves:
//                her own exchange lingers, the message does not
//   markup       a message whose text is markup, at rest, hovered, unfolded
//   fade         Hazel's card leaves and fades; Juno's waiting reply stays
//   cut-fade     05-talk-over-3-text, then Theo's turn ends and his card
//                leaves: "Voice cut" lingers with his reply, then fades
//                with it (multi-agent M6, review round 2)
//   result       a result waiting on an idle card, held for a long while
//   order-02     02-delegation before, after: the new card joins the bottom
//   order-04     04-pass before, waiting, after: the outline moves, no card
//   order-05     05-open-mic before, after
//   lock         01-stacked, locked (nothing at once), unlocked
//   controls     two-approvals (M5): Stop on Sora's card, Hazel's approval
//                mark, a click on Hazel's card; each logs what it ran (the
//                stubs put it in <out>.writes) -- an agent id or a card id
//
// The erase checks are "watch" checks: from the write they poll every 10 ms
// and fail if the text is ever on screen after the widget has parsed the
// payload that dropped it -- the claim is the same pass, not "soon".
import QtQuick
import QtTest
import Quickshell
import Quickshell.Io
import "plugin"

ShellRoot {
  // Under everything: a press that reaches it went through the readout.
  // How the gaps between cards are checked, with a pointer from outside.
  Backdrop {
    MouseArea {
      anchors.fill: parent
      onPressed: function(m) { console.warn("PREVIEW under pressed at " + Math.round(m.x) + "," + Math.round(m.y)) }
    }
  }

  Panel {
    id: voice

    TestEvent { id: input }

    readonly property string script: Quickshell.env("PREVIEW_ARG") || ""
    readonly property string fixtures: (Quickshell.env("PREVIEW_FIXTURES") || "/nonexistent") + "/hud/"
    readonly property string message: "The rollout notes are ready to review."
    readonly property string markup: "<b>bold</b> <img src=x>"
    readonly property var scripts: ({
      "erase-rest": [["write 03-message"], ["write 03-message-gone", "watch-gone message"]],
      "erase-hover": [["write 03-message"], ["hover sora"],
                      ["write 03-message-gone", "watch-gone message"]],
      "erase-unfold": [["write 03-message"], ["hover sora"], ["unfold sora", "present message"],
                       ["write 03-message-gone", "watch-gone message"]],
      "erase-leave": [["write 03-message"], ["hover sora"],
                      ["write-without 03-message sora", "watch-gone message",
                       "present Checking the rollout notes."],
                      ["log"], ["unhover"], ["log"], ["log"]],
      "markup": [["write message-markup"], ["hover sora", "present markup"],
                 ["unfold sora", "present markup"]],
      "fade": [["write 02-delegation-after"], ["write 02-delegation-before"], ["log"], ["log"],
               ["log", "present The implementation plan is ready."]],
      "cut-fade": [["write 05-talk-over-3-text", "present Voice cut: text only"],
                   ["write-without 05-talk-over-3-text main", "present Voice cut: text only",
                    "present dashboard shows no errors"],
                   ["log", "present Voice cut: text only"], ["log"], ["log"],
                   ["log", "absent Voice cut: text only", "absent dashboard shows no errors"]],
      "result": [["write result-waiting"], ["log"], ["log"], ["log"],
                 ["present The implementation plan is ready."]],
      "order-02": [["write 02-delegation-before"], ["write 02-delegation-after"]],
      "order-04": [["write 04-pass-before"], ["write 04-pass-waiting"], ["write 04-pass-after"]],
      "order-05": [["write 05-open-mic-before"], ["write 05-open-mic-after"]],
      "tints": [["write-steps 01-stacked"], ["log"]],
      "geometry": [["geometry"], ["log"], ["log"], ["log"]],
      "dead": [["write 03-message"], ["write-garbage"], ["no-cards unparseable"], ["write 03-message"],
               ["service off", "no-cards service-off"], ["service on", "no-cards service-back"]],
      // Checked a step after the write: a refold runs on the next tick.
      "fold": [["write many"], ["write-asks many sora"], ["unfolded sora"], ["write-asks many all"], ["folded-asks"]],
      "guide": [["write one-agent"], ["write-guide one-agent", "stacked"], ["write one-agent"]],
      "lock": [["write 01-stacked"], ["write locked", "nothing"], ["write unlocked"]],
      "controls": [["write two-approvals", "visible-stops"], ["click-stop sora"], ["click-review hazel"],
                   ["click-card hazel"], ["log"]]
    })
    property int step: -1
    property var last: ({})

    // One FileView per fixture, each loaded once: changing one FileView's
    // path read back the previous file's text.
    readonly property var fixtureNames: ["01-stacked", "02-delegation-before", "02-delegation-after",
      "03-message", "03-message-gone", "04-pass-before", "04-pass-waiting", "04-pass-after",
      "05-open-mic-before", "05-open-mic-after", "05-talk-over-3-text", "message-markup", "result-waiting", "locked", "unlocked",
      "one-agent", "many", "two-approvals"]
    Instantiator {
      id: fixtureFiles
      model: voice.fixtureNames
      delegate: FileView {
        required property string modelData
        path: voice.fixtures + "cards-" + modelData + ".json"
        blockLoading: true
        printErrors: true
      }
    }
    // Written in place and at once: an atomic write renames a new file over
    // the old, and the widget's watch stays on the old one (found here).
    FileView {
      id: stateOut
      path: (Quickshell.env("XDG_RUNTIME_DIR") || "/nonexistent") + "/agentvoice/state"
      printErrors: true
      blockWrites: true
      atomicWrites: false
    }

    function hudWindow() {
      for (var i = 0; i < voice.data.length; i++) {
        var o = voice.data[i]
        if (o && o.cardRegions !== undefined) return o
      }
      return null
    }
    // Every item under `item`, depth first.
    function walk(item, fn) {
      if (!item) return
      fn(item)
      var kids = item.children || []
      for (var i = 0; i < kids.length; i++) walk(kids[i], fn)
    }
    function shown(item) {
      for (var p = item; p; p = p.parent)
        if (p.visible === false || p.opacity === 0) return false
      return true
    }
    // The text on the readout's window right now: every visible Text.
    function onScreen() {
      var hud = hudWindow()
      var out = []
      if (!hud || !hud.visible) return out
      walk(hud.contentItem, function(it) {
        if (it.textFormat !== undefined && typeof it.text === "string" && it.text !== "" && shown(it))
          out.push(it.text)
      })
      return out
    }
    function cardFor(id) {
      var hud = hudWindow()
      var found = null
      if (hud) walk(hud.contentItem, function(it) {
        if (!found && it.stacked === true && it.agentId === id && it.marksJson !== undefined) found = it
      })
      return found
    }
    function check(ok, what) {
      console.warn("PREVIEW " + (ok ? "PASS " : "FAIL ") + what)
    }
    function words(name) {
      return name === "message" ? voice.message : name === "markup" ? voice.markup : name
    }
    function rows() {
      var hud = hudWindow()
      var out = []
      if (!hud) return "no hud"
      for (var i = 0; i < 20; i++) {
        var c = null
        walk(hud.contentItem, function(it) {
          if (!c && it.stacked === true && it.marksJson !== undefined && it.index === i) c = it
        })
        if (!c) break
        out.push(c.agentId + "(" + c.cardState + (c.floor ? ",floor" : "") + (c.leaving ? ",leaving" : "")
                 + ",marks " + JSON.parse(c.marksJson).length + ",op " + c.opacity.toFixed(2)
                 + (c.visible ? "" : ",folded") + ")")
      }
      return out.join(" ") + " | floorRow=" + hud.floorOpen + " visible=" + hud.visible
             + " single=" + hud.showSingle
    }
    function load(name) {
      var at = voice.fixtureNames.indexOf(name)
      var f = at >= 0 ? fixtureFiles.objectAt(at) : null
      if (!f) { console.warn("PREVIEW FAIL no fixture " + name); return {} }
      return JSON.parse((f as FileView).text())
    }
    function put(payload) {
      var copy = {}
      for (var k in payload) if (k !== "_scene") copy[k] = payload[k]
      var json = JSON.stringify(copy)
      // The state's own key first, as the daemon writes it.
      putText("{" + JSON.stringify("state") + ": " + JSON.stringify(copy.state) + ", " + json.slice(1))
      voice.last = copy
    }
    function putText(text) {
      stateOut.setText(text)
      // And read now, as the widget's watch would: its file watch is slow to
      // fire for a write from inside the same process.
      for (var i = 0; i < voice.data.length; i++) {
        var o = voice.data[i]
        if (o && o !== stateOut && o.watchChanges === true && String(o.path) === String(stateOut.path)) o.reload()
      }
    }
    // From the write, every 10 ms: the text must never be on screen once
    // the widget has parsed the payload without it.
    property string watching: ""
    property real watchStart: 0
    Timer {
      id: watcher
      interval: 10
      repeat: true
      onTriggered: {
        var parsed = JSON.stringify(voice.hudCards).indexOf(voice.watching) < 0
        var visible = voice.onScreen().some(function(t) { return t.indexOf(voice.watching) >= 0 })
        var ms = Date.now() - voice.watchStart
        if (parsed && visible) { voice.check(false, "erase: on screen after the parse (" + ms + " ms)"); stop() }
        else if (parsed) { voice.check(true, "erase: gone with the parse that dropped it (" + ms + " ms from the write)"); stop() }
        else if (ms > 3000) { voice.check(false, "erase: never parsed"); stop() }
      }
    }

    // From the write of a locked payload: the first time the widget has it,
    // nothing may be left on the readout -- no linger, not one frame.
    property real lockStart: 0
    Timer {
      id: lockWatcher
      interval: 10
      repeat: true
      onTriggered: {
        var ms = Date.now() - voice.lockStart
        if (voice.vState === "locked") {
          var h = voice.hudWindow()
          voice.check(!h.visible, "locked: the readout is hidden with the parse (" + ms + " ms from the write)")
          voice.check(voice.onScreen().length === 0, "locked: no text on it")
          voice.check(voice.hudCards.length === 0 && h.stackActive === false, "locked: no card is left to linger")
          stop()
        } else if (ms > 3000) { voice.check(false, "locked: never parsed"); stop() }
      }
    }

    function run(action) {
      var sp = action.indexOf(" ")
      var verb = sp < 0 ? action : action.slice(0, sp)
      var arg = sp < 0 ? "" : action.slice(sp + 1)
      if (verb === "write") {
        put(load(arg))
      } else if (verb === "write-without") {
        var parts = arg.split(" ")
        var p = load(parts[0])
        p.cards = p.cards.filter(function(c) { return c.id !== parts[1] })
        put(p)
      } else if (verb === "write-guide") {
        // The Guide beside a lone main agent: a card with no crew entry.
        var g = load(arg)
        g.cards = g.cards.concat([{ "id": "guide", "label": "Guide", "state": "speaking", "floor": false,
          "transcript": "", "reply": "Next, the bar icon: click it for the popup.", "kept": "", "for": "", "marks": [] }])
        put(g)
      } else if (verb === "write-steps") {
        // One agent on each of AgentTint's hue steps (main, then 1..7, as
        // tests/test_agent_tint.py finds them), each with a caption in its
        // colour: the light theme's contrast, seen.
        var st = load(arg)
        st.floor = {}
        st.cards = ["main", "juno", "sora", "nova", "luna", "piper", "sage", "hazel"].map(function(id, n) {
          return { "id": id, "label": id.charAt(0).toUpperCase() + id.slice(1), "state": n === 0 ? "speaking" : "working",
                   "floor": false, "transcript": "", "reply": "Step " + n + " of the wheel.", "kept": "", "for": "",
                   "marks": [{ "kind": "task", "other": "Theo" }] }
        })
        put(st)
      } else if (verb === "geometry") {
        // Where each card and the gaps are, in the window, and where a press
        // on the readout lands: a card's tap opens the conversation.
        var gw = hudWindow()
        gw.openConversation.connect(function() { console.warn("PREVIEW readout pressed") })
        walk(gw.contentItem, function(it) {
          if (it.stacked === true && it.marksJson !== undefined && it.visible) {
            var p = it.mapToItem(null, 0, 0)
            console.warn("PREVIEW card " + it.agentId + " y " + Math.round(p.y) + ".." + Math.round(p.y + it.height)
                         + " x " + Math.round(p.x) + ".." + Math.round(p.x + it.width))
          }
        })
        console.warn("PREVIEW window " + gw.width + "x" + gw.height)
      } else if (verb === "write-garbage") {
        // A daemon killed mid-write: the file no longer parses.
        putText("{\"state\": \"thinking\", \"cards\": [")
      } else if (verb === "service") {
        voice.serviceActive = arg === "on"
      } else if (verb === "no-cards") {
        var hn = hudWindow()
        check(voice.hudCards.length === 0 && JSON.stringify(voice.hudFloor) === "{}", "dead: no cards kept (" + arg + ")")
        check(!onScreen().some(function(x) { return x.indexOf(voice.message) >= 0 }), "dead: no message on screen (" + arg + ")")
        check(!hn.stackActive, "dead: no column (" + arg + ")")
      } else if (verb === "write-asks") {
        // An approval on the named cards ("all": every card off the floor).
        var ap = arg.split(" ")
        var pa = load(ap[0])
        pa.cards.forEach(function(c, n) {
          if (ap[1] === "all" ? !c.floor : ap[1].split(",").indexOf(c.id) >= 0)
            c.marks = c.marks.concat([{ "kind": "approval", "card": ("00000000000" + n).slice(-12), "count": 1 }])
        })
        put(pa)
      } else if (verb === "unfolded" || verb === "folded-asks") {
        var hw = hudWindow()
        if (verb === "unfolded") {
          check(hw.foldedIds.length > 0, "fold: something is folded (" + hw.foldedIds.join(",") + ")")
          check(hw.foldedIds.indexOf(arg) < 0, "fold: " + arg + " (asking) stays out of it")
        } else {
          var t = onScreen().filter(function(x) { return x.indexOf(" more") >= 0 })
          check(t.length === 1 && t[0].indexOf("needs your approval") >= 0, "fold row says: " + t.join(" | "))
        }
      } else if (verb === "stacked") {
        // Once the delegates exist: after this step's bindings settle.
        Qt.callLater(function() {
          var hw = voice.hudWindow()
          var g = voice.cardFor("guide")
          voice.check(hw.stacked && !hw.showSingle, "stacked: the column is drawn")
          voice.check(g !== null && g.label === "Guide" && g.visible, "stacked: the Guide's card, labelled from itself")
        })
      } else if (verb === "hover" || verb === "unfold") {
        var c = cardFor(arg)
        if (!c) { check(false, verb + ": no card " + arg); return }
        if (verb === "hover") {
          input.mouseMove(c, c.width / 2, c.height / 2, -1, Qt.NoButton, Qt.NoModifier)
        } else {
          var m = c.moreItem
          input.mouseClick(m, m.width / 2, m.height / 2, Qt.LeftButton, Qt.NoModifier, -1)
          check(c.expanded, "unfold: " + arg + " expanded")
        }
      } else if (verb === "visible-stops") {
        // Stop on every busy card (M5), after this step's bindings settle.
        Qt.callLater(function() {
          ["main", "sora", "hazel"].forEach(function(id) {
            var vc = voice.cardFor(id)
            voice.check(vc !== null && vc.stopItem.visible, "controls: Stop on " + id + "'s card")
          })
        })
      } else if (verb === "click-stop" || verb === "click-review" || verb === "click-card") {
        // A real synthetic click on the control, and what the widget heard.
        var cc = cardFor(arg)
        if (!cc) { check(false, verb + ": no card " + arg); return }
        var target = cc
        if (verb === "click-stop") target = cc.stopItem
        if (verb === "click-review") {
          walk(cc, function(it) { if (it.objectName === "hudReview" && shown(it)) target = it })
          if (target === cc) { check(false, "click-review: no review mark on " + arg); return }
        }
        var y = verb === "click-card" ? target.height - 8 : target.height / 2
        input.mouseClick(target, target.width / 2, y, Qt.LeftButton, Qt.NoModifier, -1)
        console.warn("PREVIEW clicked " + verb + " on " + arg)
      } else if (verb === "unhover") {
        var hud = hudWindow()
        // Off every card: to the window's top left corner, then out.
        input.mouseMove(hud.contentItem, -40, -40, -1, Qt.NoButton, Qt.NoModifier)
      } else if (verb === "watch-gone") {
        voice.watching = words(arg)
        voice.watchStart = Date.now()
        watcher.restart()
      } else if (verb === "present") {
        var t = words(arg)
        check(onScreen().some(function(s) { return s.indexOf(t) >= 0 }), "on screen: " + t)
      } else if (verb === "absent") {
        var ta = words(arg)
        check(!onScreen().some(function(s) { return s.indexOf(ta) >= 0 }), "off screen: " + ta)
      } else if (verb === "nothing") {
        voice.lockStart = Date.now()
        lockWatcher.restart()
      }
    }

    function stepOnce() {
      var list = voice.scripts[voice.script] || []
      voice.step++
      if (voice.step >= list.length) return false
      var actions = list[voice.step]
      for (var i = 0; i < actions.length; i++) run(actions[i])
      Qt.callLater(function() { console.warn("PREVIEW step " + voice.step + " " + JSON.stringify(actions) + ": " + voice.rows()) })
      return true
    }

    // Children of the panel, not of ShellRoot: a Timer placed directly under
    // ShellRoot never fires.
    Timer {
      interval: Math.max(200, (Number(Quickshell.env("PREVIEW_WAIT") || 3) - 0.8) * 1000)
      running: true
      onTriggered: {
        if (voice.script === "") { console.warn("PREVIEW scene: " + voice.rows()); return }
        if (voice.scripts[voice.script] === undefined) { voice.check(false, "no script " + voice.script); return }
        if (voice.stepOnce()) steps.start()
      }
    }
    Timer {
      id: steps
      interval: Number(Quickshell.env("PREVIEW_GAP") || 1.5) * 1000
      repeat: true
      onTriggered: if (!voice.stepOnce()) stop()
    }
  }
}
