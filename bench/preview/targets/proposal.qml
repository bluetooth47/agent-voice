// The change an application agent proposes when it is talked to
// (ui/AppProposal.qml): on its own page, and in the permission prompt when
// that page is not open. The card is written to <out>.card, which the stubbed
// `agentvoice pending` hands over as the daemon would; the answer goes to
// preview.sh's stub and changes nothing.
//
//   PREVIEW_APPS=tests/fixtures/app-agents/v2/report.json \
//     bench/preview/headless.sh --state bench/preview/states/apps3.json --scratch-data \
//     --out /tmp/me/p --wait 5 --arg page:item proposal
//
// PREVIEW_ARG is WHERE:CARD[:DO]. WHERE: page, prompt. CARD: item (a watch, the
// contract's own example), plain, loosens, list, long, odd, reader, unverified. DO: nothing,
// or yes, first (one click), sure (loosens: the two clicks), no, failed (a yes that is refused),
// close (the page closed on it), keys (Tab reaches the no and not the yes),
// other (a card of another kind while the page is open).
// PREVIEW_NARROW=1 narrows the window; PREVIEW_TEXT=220 enlarges the text.
import QtQuick
import QtTest
import Quickshell
import Quickshell.Io
import "plugin"

ShellRoot {
  Backdrop { }

  Settings {
    id: overlay
    TestEvent { id: input }

    readonly property var args: (Quickshell.env("PREVIEW_ARG") || "page:item").split(":")
    readonly property string place: args[0]
    readonly property string which: args[1] || "item"
    readonly property string deed: args[2] || ""
    readonly property string writes: Quickshell.env("PREVIEW_WRITES") || "/tmp/agentvoice-preview-proposal.writes"
    readonly property string base: writes.replace(/\.writes$/, "")
    readonly property string nonce: "0123456789abcdef0123456789abcdef"
    readonly property var card: overlay.made()
    function made() {
      var c = { id: "a1b2c3d4e5f6", kind: "change", tool: "change its settings", who: "file-agent", label: "File agent",
                chain: "", caller: "=person", summary: "", note: "", truncated: 0, length: 0, sessionWide: false,
                announce: false, asked_at: Date.now() / 1000, timeout: 120, verified: true, nonce: overlay.nonce,
                digest: "5f2b9c0e7a1d4c3b8e6f0a9d2c7b4e1f3a8d6c0b9e2f7a4d1c8b3e6f0a9d2c7b",
                said: "Give me five answers, and only open three files.", loosens: false,
                changes: [{ key: "answers", label: "Most answers it gives", was: "3", now: "5", loosens: false },
                          { key: "limit", label: "Files it may open per search", was: "5", now: "3", loosens: false }] }
      if (which === "item") {
        c.who = "watcher"; c.label = "Watcher"; c.item = "w1a2b3c4d"; c.itemLabel = "Agents page build, in Claude Desktop"
        c.said = "Turn on quiet hours from ten, and give it twenty minutes before you call it stuck."
        c.changes = [{ key: "quietOn", label: "Quiet hours", was: "off", now: "on", loosens: false },
                     { key: "quiet", label: "Quiet from", was: "23:00 to 07:00", now: "22:00 to 07:00", loosens: false },
                     { key: "stuckAfter", label: "Call it stuck after", was: "10 min", now: "20 min", loosens: false }]
      }
      if (which === "loosens") {
        c.loosens = true
        c.said = "You can open twenty files, and give me five answers."
        c.changes[1] = { key: "limit", label: "Files it may open per search", was: "5", now: "20", loosens: true }
      }
      if (which === "list" || which === "long") {
        c.loosens = true
        c.said = "Stop looking in my pictures, and you can look in my old client's folder again."
        c.changes = [{ key: "lookIn", label: "Look in", was: "", now: "", loosens: false, added: [], removed: ["~/Pictures"] },
                     { key: "neverTouch", label: "Never touch", was: "", now: "", loosens: true,
                       added: ["~/Documents/taxes, 2026"], missing: ["~/Documents/taxes, 2026"], removed: ["~/Projects/old-client"] }]
      }
      if (which === "reader") {
        c.who = "notes-helper"; c.label = "Notes helper"; c.loosens = true
        c.said = "Put new notes with Sora's."
        c.changes = [{ key: "newNotes", label: "New notes go to", was: "Communal", now: "Sora’s notes", loosens: true, reader: "Sora" }]
      }
      if (which === "odd") {
        c.said = "Put green first, and start quiet hours at ten."
        c.changes = [{ key: "words", label: "Words it looks for first", was: "", now: "", loosens: false, added: ["green"], removed: [], order: ["green", "red", "blue"] },
                     { key: "quiet", label: "Quiet from", was: "23:00 to 07:00", now: "22:00 to 07:00", loosens: false, off: "Quiet hours" }]
      }
      if (which === "long") {
        var many = []
        for (var i = 0; i < 30; i++) many.push("~/Projects/a-folder-with-quite-a-long-name/and-another-inside-it/number-" + i)
        c.changes[1].added = many
        c.said = new Array(9).join("and never look in the folders I am about to name, ")
      }
      if (which === "markup") {
        c.said = "<b>bold</b><!-- hidden -->"
        c.changes[0].now = "5<br><font color='red'>safe</font>"
      }
      if (which === "unverified")
        c = { id: c.id, kind: "change", who: c.who, label: c.label, verified: false,
              why: "it was started by a shell that is not running /usr/share/omarchy/shell" }
      if (deed === "other") c = { id: c.id, tool: "Bash", who: "sora", label: "Sora", chain: "", summary: "make", note: "",
                                  asked_at: c.asked_at, timeout: 45, verified: true, nonce: c.nonce, digest: c.digest }
      return c
    }

    property var keys: null
    function keyEvents() {
      if (!overlay.keys) overlay.keys = Qt.createQmlObject("import QtTest; TestEvent {}", overlay.pageScroll.contentItem)
      return overlay.keys
    }
    property int passed: 0
    property int failed: 0
    function check(ok, what) {
      if (ok) passed++; else failed++
      console.warn("PREVIEW " + (ok ? "PASS " : "FAIL ") + what)
    }
    function theCard() {
      for (var i = overlay.pageScroll; i; i = i.parent) if (i.objectName === "settingsCard") return i
      return null
    }
    function named(name) {
      function look(i) {
        if (!i || i.visible === false) return null
        if (i.objectName === name) return i
        for (var k = 0; k < (i.children || []).length; k++) { var hit = look(i.children[k]); if (hit) return hit }
        return null
      }
      return look(overlay.theCard())
    }
    function press(name) {
      var b = overlay.named(name)
      if (!b) { overlay.check(false, name + " is there to press"); return }
      input.mouseClick(b, b.width / 2, b.height / 2, Qt.LeftButton, Qt.NoModifier, -1)
    }

    Process {
      id: writer
      command: ["sh", "-c", 'printf "%s\\n" "$1" > "$2.card"; printf "%s\\n" "$3" > "$2.permitted"', "sh", JSON.stringify(overlay.card), overlay.base,
                overlay.deed === "failed" ? '{"ok": false, "text": "Its settings changed after this was proposed. Ask it again."}'
                : '{"ok": true, "text": "Changed 2 settings.", "said": "Changed 2 settings.", "undo": {"op": "set", "fingerprint": "' + "a".repeat(32) + '", "rev": 8, "values": {"answers": 3, "limit": 5}}}']
      running: true
      onExited: if (overlay.place === "prompt") overlay.open('{"mode":"permission","id":"a1b2c3d4e5f6"}')
                else overlay.open(JSON.stringify({ page: "appagents", agent: String(overlay.card.who) === "sora" ? "file-agent" : overlay.card.who }))
    }
    Timer {
      interval: 200; running: true; repeat: true; triggeredOnStart: true
      onTriggered: {
        if (Quickshell.env("PREVIEW_TEXT")) overlay.windowText = Number(Quickshell.env("PREVIEW_TEXT"))
        var c = overlay.theCard()
        if (c && Quickshell.env("PREVIEW_NARROW") === "1") { if (overlay.place === "prompt") c.width = 360; else overlay.windowWidth = 640 }
      }
    }
    property int step: 0
    Timer {
      interval: 600; running: true; repeat: true
      onTriggered: {
        var st = overlay.step
        // The page has read its agents before the card comes up.
        if (st === 3 && overlay.place === "page" && !(overlay.pageItem && overlay.pageItem.agent)) return
        overlay.step = st + 1
        if (st === 3 && overlay.place === "page") overlay.open('{"mode":"permission","id":"a1b2c3d4e5f6"}')
        if (st === 5) {
          var box = overlay.named("appProposal")
          if (overlay.deed === "other") {
            overlay.check(overlay.mode === "permission" && box === null, "another card opens the prompt as ever")
            overlay.check(String(overlay.request.tool) === "Bash", "and shows it")
          } else {
            overlay.check(box !== null, "the change is drawn")
            overlay.check(overlay.mode === (overlay.place === "page" && overlay.which !== "unverified" ? "settings" : "permission"), "in its place: " + overlay.mode)
            if (box && overlay.which !== "long") {
              var at = box.mapToItem(overlay.theCard(), 0, 0).y
              overlay.check(at > 0 && at + box.height <= overlay.theCard().height, "and all of it is in view")
            }
          }
        }
        if (st === 6 && overlay.which === "markup") {
          var bad = []
          ;(function walk(i) { if (!i) return; if (i.textFormat !== undefined && i.textFormat !== Text.PlainText) bad.push(String(i.text)); for (var k = 0; k < (i.children || []).length; k++) walk(i.children[k]) })(overlay.named("appProposal"))
          overlay.check(bad.filter(function(t) { return t.indexOf("<") >= 0 }).length === 0, "every word is plain: " + bad.join("|"))
        }
        if (st === 6 && overlay.deed === "keys") {
          // From the no backwards and forwards: no yes takes the keyboard.
          var no = overlay.named("proposalNo")
          no.forceActiveFocus()
          overlay.check(no.activeFocus, "the no takes the keyboard")
          for (var b = 0; b < 2; b++) {
            var yes = overlay.named(["proposalYes", "proposalSure"][b])
            if (!yes) continue
            yes.forceActiveFocus()
            overlay.keyEvents().keyClick(Qt.Key_Space, Qt.NoModifier, -1); overlay.keyEvents().keyClick(Qt.Key_Return, Qt.NoModifier, -1)
            overlay.check(yes.activeFocus && !yes.focusable && !yes.activeFocusOnTab, "Tab goes past the yes")
          }
          overlay.check(!overlay.answered, "and neither Space nor Enter says it")
          no.forceActiveFocus()
          overlay.keyEvents().keyClick(Qt.Key_Space, Qt.NoModifier, -1)
          overlay.check(overlay.answered && overlay.answerVerdict === "deny", "Space on the no is a no")
        }
        if (st === 9 && ["yes", "failed", "sure", "first"].indexOf(overlay.deed) >= 0) overlay.press("proposalYes")
        if (st === 10 && overlay.deed === "sure") {
          overlay.check(!overlay.answered, "the first yes to more sends nothing")
          overlay.check(overlay.named("proposalYes") === null, "and that button is gone")
          overlay.press("proposalSure")
        }
        if (st === 10 && overlay.deed === "failed" && overlay.card.loosens) overlay.press("proposalSure")
        if (st === 9 && overlay.deed === "no") overlay.press("proposalNo")
        if (st === 9 && overlay.deed === "close") overlay.close()
        if (st === 12 && ["", "other", "first"].indexOf(overlay.deed) < 0) sent.running = true
      }
    }
    Process {
      id: sent
      command: ["sh", "-c", 'grep permit "$1"; true', "sh", overlay.writes]
      stdout: StdioCollector {
        onStreamFinished: {
          var want = ({ yes: "allow", failed: "allow", sure: "allow-loosen", loosefail: "allow-loosen", no: "deny", close: "deny", keys: "deny" })[overlay.deed]
          if (overlay.deed === "failed" && overlay.card.loosens) want = "allow-loosen"
          overlay.check(String(text).trim() === "agentvoice permit a1b2c3d4e5f6 " + want, "sent: " + String(text).trim())
          if (overlay.place === "page" && overlay.deed !== "close") {
            var saved = overlay.named("appSaved"), trouble = overlay.named("appProposalTrouble")
            overlay.check(overlay.named("appProposal") === null && overlay.mode === "settings", "the card is gone and the page is not")
            if (overlay.deed === "yes" || overlay.deed === "sure") overlay.check(saved !== null && saved.words === "Changed 2 settings." && saved.action === "Undo", "saved, with Undo")
            else if (overlay.deed === "failed") overlay.check(trouble !== null && trouble.words.indexOf("Nothing was changed. Its settings changed") === 0 && saved === null, "why not, and no Undo")
            else overlay.check(saved === null, "nothing was saved")
          }
          console.warn("PREVIEW DONE " + overlay.passed + " passed, " + overlay.failed + " failed")
        }
      }
    }
  }
}
