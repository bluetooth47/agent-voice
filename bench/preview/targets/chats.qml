// The Chats page (phase M18), on synthetic chats in a scratch data folder
// and a synthetic shell.json:
//
//   preview.sh --scratch-data --config bench/preview/configs/crew3.json \
//     --state bench/preview/states/showcase.json --out /tmp/c chats
//
// --arg list (the default): the page, the chat passed from Theo to Sora open.
//   empty: nothing saved and saving off (the seed writes nothing).
//   session: "This session" open: 200 synthetic exchanges (with --state the
//     seed writes them into the scratch runtime folder, never the real one).
//   html: the chat whose text looks like HTML, open.
//   details: Sora's chats, the Chats page filtered to her. communal: Communal → Chats.
//   sessionmenu: This session with its ⋯ menu open.
//   drive: clicks and keys, each check a PREVIEW PASS or FAIL line --
//     eleven pages and their shortcuts; HTML-looking text drawn as text;
//     the search box asks `chats search` with the words on stdin (OUT.chats
//     holds each call's argv, and the words must not be in it); the keyboard
//     path search → open → Continue; a rename on stdin; the filter chips;
//     Delete all cancelled (nothing goes), then confirmed (every chat goes).
//     `chats continue` and `chats new` are logged to OUT.writes, never sent.
//   names (M19): two chats that open alike, named apart by their agents;
//     summaries in the rows and under the open chat's title; a renamed
//     chat keeping its own name; `agent:sora after:3d` answered by the
//     search with the filters on stdin; a filter it cannot read said under
//     the box; the Names and summaries switch writing off and back.
//   UI plan, one state each of the open chat: menu, add, ready (Continue
//     reaches ready and focuses the composer), resumefail (with
//     PREVIEW_CONTINUE=refuse), sent, sendfail (PREVIEW_TYPE=refuse), new,
//     find (behind its button), rail (the sidebar folded). PREVIEW_NARROW=1
//     draws any of them with the card 560px wide.
//   Saving and privacy, which opens in the chat's place: saving (from its
//     line under the list, and back with Done), reveal (a settings search
//     result inside it opens it), turnon (nothing saved and saving off:
//     Turn on saving writes saveChats).
//   grep PREVIEW /tmp/c.log; cat /tmp/c.writes /tmp/c.chats
import QtQuick
import QtTest
import Quickshell
import Quickshell.Io
import "plugin"

ShellRoot {
  Backdrop { }

  Settings {
    id: overlay
    readonly property string want: Quickshell.env("PREVIEW_ARG") || "list"
    readonly property string dataDir: Quickshell.env("PREVIEW_DATA") || "/nonexistent"
    Component.onCompleted: overlay.open('{"page":"chats"}')

    TestEvent { id: input }
    property var keys: null
    // Inside an Item of the overlay's window, so key events find it.
    function keyEvents() {
      if (!overlay.keys) overlay.keys = Qt.createQmlObject("import QtTest; TestEvent {}", overlay.pageScroll.contentItem)
      return overlay.keys
    }
    function key(k) { keyEvents().keyClick(k, Qt.NoModifier, -1) }
    function type(text) {
      for (var i = 0; i < text.length; i++) keyEvents().keyClick(text.toUpperCase().charCodeAt(i), Qt.NoModifier, -1)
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
    function findAll(item, test, out) {
      out = out || []
      if (!item || item.visible === false || item.opacity === 0) return out
      if (test(item)) out.push(item)
      var kids = item.children || []
      for (var i = 0; i < kids.length; i++) findAll(kids[i], test, out)
      return out
    }
    function pageRoot() { return overlay.pageScroll ? overlay.pageScroll.contentItem : null }
    // A member of the overlay, set by name: qmllint cannot see them from here.
    function poke(name, value) { overlay[name] = value }
    function named(name) { return find(pageRoot(), function(i) { return i.objectName === name }) }
    // PREVIEW_NARROW=1: the card 560px wide, as on a narrow screen.
    readonly property bool narrow: Quickshell.env("PREVIEW_NARROW") === "1"
    function setNarrow() {
      for (var i = overlay.pageScroll; i; i = i.parent)
        if (i.objectName === "settingsCard") { i.width = 560; return }
    }
    function browser() { return find(pageRoot(), function(i) { return i.followSummon !== undefined && i.scope !== undefined }) }
    // A CompactSelector's MenuList is a Popup: in `data`, not `children`.
    function menuOf(sel) {
      var d = sel ? sel.data : []
      for (var i = 0; i < d.length; i++) if (d[i] && d[i].entries !== undefined && d[i].choose !== undefined) return d[i]
      return null
    }
    // Whose chats are listed, by the real menu beside the search box.
    function chooseFilter(value) {
      var m = menuOf(named("chatFilter"))
      check(m !== null && m.opened, "the chat filter's menu opened")
      if (!m) return
      for (var i = 0; i < m.entries.length; i++)
        if (String(m.entries[i].value) === value) { m.choose(i); return }
      check(false, value + " is offered")
    }
    function button(text) {
      return find(pageRoot(), function(i) { return i.clicked !== undefined && i.text === text })
    }
    function buttonStarting(prefix) {
      return find(pageRoot(), function(i) { return i.clicked !== undefined && typeof i.text === "string" && i.text.indexOf(prefix) === 0 })
    }
    function textItem(sub) {
      return find(pageRoot(), function(i) { return i.textFormat !== undefined && typeof i.text === "string" && i.text.indexOf(sub) >= 0 && i.font !== undefined && i.selectByMouse === undefined })
    }
    function click(item, label) {
      if (!item) { console.warn("PREVIEW FAIL miss " + label); overlay.failed++; return }
      console.warn("PREVIEW click " + label)
      input.mouseClick(item, item.width / 2, item.height / 2, Qt.LeftButton, Qt.NoModifier, -1)
    }
    property int failed: 0
    property int passed: 0
    function check(ok, what) {
      console.warn("PREVIEW " + (ok ? "PASS " : "FAIL ") + what)
      if (ok) passed++; else failed++
    }

    // The files, as the run goes on.
    property var index: ({ chats: [] })
    FileView {
      id: indexFile
      path: overlay.dataDir + "/chats/index.json"
      printErrors: false
      blockLoading: true
      onLoaded: { try { overlay.index = JSON.parse(text()) } catch (e) {} }
      onLoadFailed: overlay.index = ({ chats: [] })
    }
    property string argvLog: ""
    FileView {
      id: chatsLog
      path: (Quickshell.env("PREVIEW_WRITES") || "/nonexistent").replace(/\.writes$/, ".chats")
      printErrors: false
      blockLoading: true
      onLoaded: overlay.argvLog = text()
    }
    property string writesLog: ""
    FileView {
      id: writesFile
      path: Quickshell.env("PREVIEW_WRITES") || "/nonexistent"
      printErrors: false
      blockLoading: true
      onLoaded: overlay.writesLog = text()
    }
    function reread() { indexFile.reload(); chatsLog.reload(); writesFile.reload() }
    function chatTitled(sub) {
      var list = overlay.index.chats || []
      for (var i = 0; i < list.length; i++) if (String(list[i].title).indexOf(sub) >= 0) return list[i]
      return null
    }

    property var steps: {
      // Phase M19: written names and summaries, the switch, and filters.
      if (want === "names") return [
        function() { overlay.put("saveChats", true); overlay.reread() },
        function() {
          var b = overlay.browser()
          overlay.check(b !== null && b.chatRowCount === 9, "nine synthetic chats listed (" + (b ? b.chatRowCount : "") + ")")
          overlay.check(overlay.textItem("Yellowing tomato leaves") !== null && overlay.textItem("Laptop battery drain in suspend") !== null,
                        "two chats that open alike show different written names")
          overlay.check(overlay.textItem("Likely overwatering") !== null, "a row shows its summary instead of the last line")
          overlay.check(overlay.textItem("Release checklist") !== null && overlay.textItem("Twelve-step") === null,
                        "a renamed chat keeps its own name over the written one")
          overlay.check(overlay.textItem("Hey, can you help me") === null, "no row is titled with the shared first words")
          var g = overlay.chatTitled("synthetic garden")
          if (g) overlay.showChat(g.id)
        },
        function() {
          overlay.check(overlay.textItem("named by Theo") !== null, "the open chat says its name was written by its agent")
          overlay.check(overlay.textItem("Sora took over the watering plan") !== null, "and shows the summary at its head")
          var field = overlay.find(overlay.pageRoot(), function(i) { return String(i.placeholderText).indexOf("Search chats") === 0 })
          var box = overlay.find(overlay.pageRoot(), function(i) { return i.searched !== undefined && i.tooltip !== undefined })
          overlay.check(field !== null && box !== null && String(box.tooltip).indexOf("agent:") >= 0, "the search box says its filters under the pointer")
          if (field) field.forceActiveFocus()
          overlay.type("agent:sora after:3d")
          overlay.key(Qt.Key_Return)
        },
        function() { overlay.reread() },
        function() {
          var b = overlay.browser()
          var titles = b ? b.rows.filter(function(r) { return r.chat !== undefined }).map(function(r) { return String(r.chat.title) }) : []
          overlay.check(b !== null && b.results !== null, "the filters were answered by `chats search`")
          overlay.check(titles.indexOf("Laptop battery drain in suspend") >= 0 && titles.indexOf("Yellowing tomato leaves") < 0,
                        "agent:sora keeps Sora's chats and drops Theo's (" + titles.join(" | ") + ")")
          overlay.check(titles.indexOf("The synthetic garden: shady and sunny beds") >= 0
                        && titles.indexOf("Translate “good morning” into Japanese and Greek 🌅") < 0,
                        "after:3d keeps today's and drops Sora's five-day-old chat")
          overlay.check(overlay.argvLog.indexOf("agent:sora") < 0, "the filters are not in any argv")
          var field = overlay.find(overlay.pageRoot(), function(i) { return String(i.placeholderText).indexOf("Search chats") === 0 })
          if (field) { field.forceActiveFocus(); overlay.key(Qt.Key_Escape); overlay.type("garden before:someday"); overlay.key(Qt.Key_Return) }
        },
        function() {},
        function() {
          overlay.check(overlay.textItem("Left out: before:") !== null, "a filter it cannot read is said, not swallowed")
          overlay.click(overlay.named("savingDoor"), "Saving and privacy")
        },
        function() {
          var row = overlay.find(overlay.pageRoot(), function(i) { return i.label === "Names and summaries" })
          overlay.check(row !== null && row.visible, "the switch is on the Chats page, with saving on")
          overlay.check(overlay.textItem("at most ten an hour") !== null, "beside it, the cost and the limit")
          overlay.click(overlay.button("Off"), "Names and summaries: Off")
        },
        function() {
          overlay.check(overlay.setting("chatSummaries", "owner") === "off", "Off writes chatSummaries off")
          overlay.click(overlay.button("By the chat's agent"), "Names and summaries: back on")
        },
        function() {
          overlay.check(overlay.setting("chatSummaries", "off") === "owner", "and back to owner")
          console.warn("PREVIEW done: " + overlay.passed + " passed, " + overlay.failed + " failed")
        }
      ]
      if (want === "drive") return [
        function() { overlay.put("saveChats", true); overlay.reread() },
        function() {
          overlay.check(overlay.pages.length === 11, "eleven pages in the sidebar")
          overlay.check(overlay.pages[overlay.pageForKey(Qt.Key_6)].id === "chats", "Ctrl+6 is Chats")
          overlay.check(overlay.pages[overlay.pageForKey(Qt.Key_0)].id === "other", "Ctrl+0 is the tenth page, Other settings")
          // The old id, kept as an alias (M26).
          overlay.goTo("display", "")
          overlay.check(overlay.page === "other", "the old display link opens Other settings")
          overlay.check(overlay.pages[overlay.pageForKey(Qt.Key_PageDown)].id === "about", "Ctrl+PgDn from Other settings reaches About")
          overlay.check(overlay.button("Conversation") === null, "no Conversation button on the top row")
          overlay.goTo("chats", "")
        },
        function() {
          var b = overlay.browser()
          overlay.check(b !== null && b.chatRowCount === 7, "seven synthetic chats listed (" + (b ? b.chatRowCount : "no browser") + ")")
          var t = overlay.textItem("<b>bold?</b>")
          overlay.check(t !== null && t.textFormat === Text.PlainText, "an HTML-looking title is drawn as plain text")
          overlay.check(overlay.textItem("Hazel") !== null, "a renamed agent's chat shows its current name")
          overlay.check(overlay.textItem("Scout") !== null, "a removed agent's chat shows the name it was saved under")
          // The search box, from the keyboard.
          var field = overlay.find(overlay.pageRoot(), function(i) { return String(i.placeholderText).indexOf("Search chats") === 0 })
          if (field) field.forceActiveFocus()
          overlay.check(field !== null && field.activeFocus, "the search box takes the focus")
          overlay.type("WATERING")
          overlay.key(Qt.Key_Return)
        },
        function() {
          overlay.reread()
          var b = overlay.browser()
          overlay.check(b !== null && b.results !== null, "the search was answered by `chats search`")
          var first = b ? b.rows.filter(function(r) { return r.chat !== undefined })[0] : null
          overlay.check(first && String(first.chat.title).indexOf("synthetic garden") >= 0, "the best match is the garden chat")
        },
        function() {
          overlay.reread()
          overlay.check(overlay.argvLog.indexOf("search --json") >= 0, "the page ran `chats search --json`")
          overlay.check(overlay.argvLog.toLowerCase().indexOf("watering") < 0, "the words are not in any argv")
          // Down to the first result with Tab, open it with Enter.
          var rowCell = overlay.find(overlay.pageRoot(), function(i) { return i.activeFocusOnTab === true && i.border !== undefined && i.radius !== undefined && i.width > 100 && i.parent && i.parent.modelData !== undefined && i.parent.modelData.chat !== undefined })
          if (rowCell) rowCell.forceActiveFocus()
          overlay.key(Qt.Key_Return)
        },
        function() {
          var b = overlay.browser()
          overlay.check(b !== null && b.savedChatOpen && String(b.chat.title).indexOf("garden") >= 0, "Enter on a result opens it")
          var bubbles = overlay.findAll(overlay.pageRoot(), function(i) { return i.mine !== undefined && i.stripe !== undefined })
          var mine = bubbles.filter(function(x) { return x.mine })
          var theirs = bubbles.filter(function(x) { return !x.mine })
          overlay.check(mine.length >= 3 && theirs.length >= 3, "your lines and the agents' in separate bubbles (" + mine.length + " / " + theirs.length + ")")
          var sora = theirs.filter(function(x) { return x.who.indexOf("Sora") === 0 })[0]
          var theo = theirs.filter(function(x) { return x.who === "Theo" })[0]
          overlay.check(sora && theo && String(sora.stripe) !== String(theo.stripe), "Sora's replies and Theo's in different colours")
          overlay.check(overlay.textItem("Sora asked Hazel") !== null, "a question between agents folded to one line")
          var cont = overlay.named("continueChat")
          if (cont) cont.forceActiveFocus()
          overlay.key(Qt.Key_Space)
        },
        function() { overlay.reread() },
        function() {
          overlay.check(/agentvoice chats continue [0-9a-f]{16}\n/.test(overlay.writesLog), "Space on Continue runs `chats continue ID` (logged, not sent)")
          // Rename is in the chat actions menu since the UI plan.
          overlay.click(overlay.named("chatActions"), "Chat actions")
        },
        function() { overlay.click(overlay.button("Rename"), "Rename") },
        function() {
          var f = overlay.find(overlay.pageRoot(), function(i) { return i.begin !== undefined && i.activeFocus })
          overlay.check(f !== null, "Rename opens a focused field")
          if (f) { f.selectAll(); overlay.type("GARDEN PLAN"); overlay.key(Qt.Key_Return) }
        },
        function() {
          overlay.reread()
        },
        function() {
          overlay.check(overlay.chatTitled("garden plan") !== null, "the rename landed in the chat")
          overlay.check(overlay.argvLog.toLowerCase().indexOf("garden plan") < 0, "the new title was not in argv")
          // The filter beside the search box: Hazel's chats only, then all again.
          var field = overlay.find(overlay.pageRoot(), function(i) { return String(i.placeholderText).indexOf("Search chats") === 0 })
          if (field) { field.forceActiveFocus(); overlay.key(Qt.Key_Escape) }
        },
        function() {
          var sel = overlay.named("chatFilter")
          overlay.check(sel !== null && sel.shown === "all", "the filter says All chats")
          overlay.click(sel, "the chat filter")
        },
        function() { overlay.chooseFilter("hazel") },
        function() {
          var b = overlay.browser()
          // One: she spoke in the forecast chat; being asked a question in the
          // garden chat (an aside) does not make her one of its speakers.
          overlay.check(b && b.agentFilter === "hazel" && b.chatRowCount === 1, "Hazel keeps the chat she spoke in (" + (b ? b.chatRowCount : "") + ")")
          overlay.click(overlay.named("chatFilter"), "the chat filter again")
        },
        function() { overlay.chooseFilter("all") },
        function() {
          var b = overlay.browser()
          overlay.check(b && b.agentFilter === "all" && b.chatRowCount === 7, "All chats shows every chat again")
          // Saving and privacy is one line under the list: open it from the keyboard.
          var door = overlay.named("savingDoor")
          overlay.check(door !== null && door.text === "Saving on · kept forever", "under the list, saving's state in one line (" + (door ? door.text : "") + ")")
          overlay.check(overlay.named("savingPane") === null && overlay.named("set-saveChats") === null, "its settings are not drawn until asked for")
          if (door) door.forceActiveFocus()
          overlay.key(Qt.Key_Space)
        },
        function() {
          var t = overlay.find(overlay.pageRoot(), function(i) { return i.label === "Save conversations" })
          overlay.check(overlay.named("savingPane") !== null && t !== null, "Space on it opens Saving and privacy, with Save conversations")
          overlay.check(overlay.named("composer") === null, "in the chat's place: no composer under it")
          overlay.click(overlay.buttonStarting("⚠ Delete all saved chats"), "Delete all: arm")
        },
        function() {
          overlay.check(overlay.buttonStarting("Delete all") !== null && overlay.textItem("Delete all 7 saved chats") !== null,
                        "the confirm states the count and the scope")
          overlay.key(Qt.Key_Return)   // Cancel has the focus: Enter cancels
        },
        function() {
          overlay.reread()
        },
        function() {
          overlay.check((overlay.index.chats || []).length === 7, "a cancelled Delete all deletes nothing")
          overlay.check(overlay.argvLog.indexOf("delete --all") < 0, "and runs nothing")
          overlay.click(overlay.buttonStarting("⚠ Delete all saved chats"), "Delete all: arm again")
        },
        function() { overlay.click(overlay.button("Delete all"), "Delete all: confirm") },
        function() { overlay.reread() },
        function() {
          overlay.check((overlay.index.chats || []).length === 0 && overlay.index.purged > 0, "a confirmed Delete all leaves no chat")
          overlay.check(overlay.textItem("saved chats deleted") !== null, "and says how many went")
        },
        function() { console.warn("PREVIEW done: " + overlay.passed + " passed, " + overlay.failed + " failed") }
      ]
      return [
        function() { overlay.put("saveChats", want !== "empty" && want !== "turnon"); overlay.reread() },
        function() {
          if (overlay.narrow) overlay.setNarrow()
          if (want === "rail") overlay.poke("navCompact", true)
          var c = want === "html" ? overlay.chatTitled("bold?") : overlay.chatTitled("synthetic garden")
          // Sora's chats: the Chats page filtered to her, as her Open chat asks.
          if (want === "details") overlay.goTo("chats", "sora")
          else if (want === "communal") overlay.goTo("communal", "", "chats")
          else if (want === "session" || want === "sessionmenu") overlay.goTo("chats", "")
          else if (c) overlay.showChat(c.id)
          console.warn("PREVIEW showing " + want + " on page " + overlay.page)
        },
        // UI plan: one state of the open chat each.
        function() {
          var b = overlay.browser()
          if (!b) return
          if (want === "menu") overlay.click(overlay.named("chatActions"), "Chat actions")
          else if (want === "sessionmenu") overlay.click(overlay.named("sessionActions"), "Session actions")
          else if (want === "add") overlay.click(overlay.named("addAgent"), "Add agent")
          else if (want === "ready" || want === "resumefail") overlay.click(overlay.named("continueChat"), "Continue")
          else if (want === "sent" || want === "sendfail" || want === "new") {
            if (want === "new") overlay.click(overlay.named("newChat"), "New chat")
            var f = overlay.named("composerField")
            if (f) { f.forceActiveFocus(); overlay.type("WATER THE FERNS TOO") }
            if (want !== "new") overlay.click(overlay.named("sendMessage"), "Send")
          } else if (want === "saving") {
            overlay.click(overlay.named("savingDoor"), "Saving and privacy")
          } else if (want === "reveal") {
            // What settings search hands over for "Keep saved chats".
            overlay.reveal({ kind: "setting", page: "chats", anchor: "set-chatRetention", label: "Keep saved chats" })
          } else if (want === "turnon") {
            overlay.check(overlay.named("savingDoor") !== null && overlay.named("savingDoor").text === "Saving off · nothing is kept",
                          "saving off is said under the list")
            overlay.click(overlay.named("turnOnSaving"), "Turn on saving")
          } else if (want === "find") {
            overlay.check(overlay.named("findInChat") === null, "Find in conversation is not drawn until asked for")
            overlay.click(overlay.named("findToggle"), "Find")
            var g = overlay.named("findInChat")
            if (g) { g.forceActiveFocus(); overlay.type("SUNNY") }
          } else if (want === "session") {
            // The window settles shorter after the page first lays out (seen
            // live: the overlay opens on This session, and its last two
            // exchanges were under the composer). Here, the same by hand.
            var sl = overlay.named("sessionList")
            overlay.check(sl !== null && sl.count > 3 && sl.atYEnd, "This session opens at its latest exchange")
            // M4a: the seed's last row is a message receipt: a row, not an
            // exchange, drawn as a crew line with no bubble.
            overlay.check(overlay.historyRows.count === overlay.historyExchanges + 1,
                          "a receipt is a row and not an exchange (" + overlay.historyRows.count
                          + " rows, " + overlay.historyExchanges + " exchanges)")
            overlay.check(overlay.textItem("Theo left Sora a message") !== null,
                          "the receipt is drawn as a crew line")
            b.height = b.height - 150
          }
        },
        function() { overlay.reread() },
        function() {
          var b = overlay.browser()
          if (!b) return
          if (want === "session") {
            var sl = overlay.named("sessionList")
            overlay.check(sl !== null && sl.atYEnd, "and stays there when the page gets shorter")
          }
          if (want === "ready") {
            overlay.check(b.resumeState === "ready", "Continue reaches ready once the index says so (" + b.resumeState + ")")
            var f = overlay.named("composerField")
            overlay.check(f !== null && f.activeFocus, "and the composer has the keyboard")
            overlay.check(/agentvoice chats continue [0-9a-f]{16}\n/.test(overlay.writesLog), "it ran `chats continue ID`")
          }
          if (want === "resumefail") {
            overlay.check(b.resumeState === "failed", "a refused Continue is a failure (" + b.resumeState + ")")
            overlay.check(overlay.textItem("quarantined") !== null, "with the refusal's own words")
            overlay.check(overlay.named("continueChat") !== null && overlay.named("continueChat").text === "Try again", "and a Try again")
          }
          if (want === "sent" || want === "sendfail") {
            var typed = /agentvoice type (\S+) --line --id [0-9a-f]{16} --chat ([0-9a-f]{16})/.exec(overlay.writesLog)
            overlay.check(typed !== null && typed[2] === b.chat.id, "Send ran `type AGENT --line --chat` with the open chat's id")
            overlay.check(overlay.writesLog.toLowerCase().indexOf("ferns") < 0, "the words are not in argv")
            var field = overlay.named("composerField")
            if (want === "sent") {
              overlay.check(b.sendState === "sent" && field && field.draft() === "", "sent: the draft is cleared and the line waits for its reply")
              overlay.check(overlay.named("pendingMessage") !== null, "the message shows until the reply lands")
            } else {
              overlay.check(b.sendState === "failed" && field && field.draft().toLowerCase() === "water the ferns too",
                            "a failed send keeps the draft (" + b.sendState + ")")
              overlay.check(overlay.textItem("press Send to try again") !== null, "and says how to retry")
            }
          }
          if (want === "menu") {
            var m = overlay.named("chatActionsMenu")
            overlay.check(m !== null, "the chat actions menu is open")
            overlay.check(overlay.button("Rename") !== null && overlay.buttonStarting("⚠ Delete chat") !== null,
                          "with Rename and a Delete that confirms")
          }
          if (want === "add") {
            var panel = overlay.named("addAgentPanel")
            overlay.check(panel !== null, "Add agent opens its panel")
            overlay.check(overlay.button("Add Hazel") !== null && overlay.button("Stop sharing with Sora") !== null,
                          "it offers who is not in the chat yet, and taking Sora's share back")
            var comp = overlay.named("composer")
            overlay.check(comp !== null && comp.visible, "the composer stays in place under it")
          }
          if (want === "find") overlay.check(b.find === "sunny" && b.findHits === 1, "Find in conversation keeps the one exchange that matches (" + b.findHits + ")")
          if (want === "saving" || want === "reveal") {
            var pane = overlay.named("savingPane")
            overlay.check(pane !== null && overlay.named("set-saveChats") !== null && overlay.named("deleteAllChats") !== null,
                          "Saving and privacy is open, with its settings and Delete all")
            overlay.check(overlay.named("composer") === null && overlay.named("chatMembers") === null, "in the chat's place")
            overlay.check(overlay.browser().savedChatOpen, "and the chat is still the one open behind it")
          }
          if (want === "reveal") {
            var row = overlay.named("set-chatRetention")
            overlay.check(row !== null && overlay.searchNote === "", "a search result inside it opened it and found its row (" + overlay.searchNote + ")")
          }
          if (want === "saving") overlay.click(overlay.named("savingDone"), "Done")
          if (want === "turnon") {
            overlay.check(overlay.setting("saveChats", false) === true, "Turn on saving writes saveChats")
            overlay.check(overlay.named("turnOnSaving") === null, "and the button goes")
            overlay.check(overlay.named("savingDoor").text.indexOf("Saving on") === 0, "the line under the list says saving is on")
          }
        },
        function() {
          if (want === "saving") {
            overlay.check(overlay.named("savingPane") === null && overlay.named("composer") !== null, "Done goes back to the chat")
            var door = overlay.named("savingDoor")
            overlay.check(door !== null && door.activeFocus, "and the keyboard is back on the line that opened it")
          }
          console.warn("PREVIEW done: " + overlay.passed + " passed, " + overlay.failed + " failed")
        }
      ]
    }
    property int step: 0
    Timer {
      interval: 900
      repeat: true
      running: true
      onTriggered: {
        if (overlay.step >= 2 && overlay.step - 2 < overlay.steps.length) overlay.steps[overlay.step - 2]()
        overlay.step++
      }
    }
  }
}
