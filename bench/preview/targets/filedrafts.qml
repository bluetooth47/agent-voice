// Communal's rules box keeps what was typed until the file holds it: a refused
// save, a save cut off by leaving the page and a file changed meanwhile, each
// across leaving the page and coming back. Real page, real `agentvoice
// agents`, scratch folders.
//
//   headless.sh --state bench/preview/states/agents.json \
//     --config bench/preview/configs/transfer3.json --scratch-data \
//     --wait 40 --out /tmp/me/fd filedrafts
//   grep PREVIEW /tmp/me/fd.log
import QtQuick
import Quickshell
import Quickshell.Io
import "plugin"

ShellRoot {
  Backdrop { }

  Settings {
    id: overlay
    Component.onCompleted: seed.running = true

    property int passed: 0
    property int failed: 0
    function check(ok, what) {
      if (ok) passed++; else failed++
      console.warn("PREVIEW " + (ok ? "PASS " : "FAIL ") + what)
    }
    function find(item, test) {
      if (!item) return null
      if (test(item)) return item
      var kids = item.children || []
      for (var i = 0; i < kids.length; i++) {
        var hit = find(kids[i], test)
        if (hit) return hit
      }
      return null
    }
    function rules() {
      return find(overlay.pageScroll ? overlay.pageScroll.contentItem : null,
                  function(i) { return i.keepDrafts === true && i.file === "rules.md" })
    }
    function go(page) { overlay.goTo(page, "", page === "communal" ? "rules" : "") }

    Process {
      id: seed
      command: ["agentvoice", "agents", "migrate"]
      onRunningChanged: if (!running) { overlay.open('{"page":"communal","tab":"rules"}'); runner.start() }
    }
    Process { id: shell }
    function sh(line) { shell.command = ["bash", "-c", line]; shell.running = true }

    property var long: new Array(1600).join("x")
    property int step: 0
    Timer {
      id: runner
      interval: 2500
      repeat: true
      onTriggered: {
        var e = overlay.rules()
        switch (++overlay.step) {
        case 1:
          overlay.check(e !== null && e.loaded, "the rules box is up")
          e.fill(overlay.long)
          break
        case 2:
          overlay.check(e.holding && e.note.indexOf("Not saved") === 0, "over the budget is refused")
          overlay.go("about")
          break
        case 3:
          overlay.check(e === null, "the page is gone")
          overlay.go("communal")
          break
        case 4:
          overlay.check(e !== null && e.holding && e.current === overlay.long, "the refused text is back")
          e.showTheirs()
          break
        case 5:
          overlay.check(!e.holding && e.current !== overlay.long, "discarded")
          e.fill("Cut off by leaving.")
          overlay.go("about")
          break
        case 6:
          overlay.go("communal")
          break
        case 7:
          overlay.check(e !== null && e.current === "Cut off by leaving.", "a save cut off is not lost")
          if (e.holding) e.save(e.current)
          break
        case 8:
          overlay.check(!e.holding && e.saved === "Cut off by leaving.", "and is in the file")
          overlay.sh("printf '%s\\n' '\"Theirs.\"' | agentvoice agents write communal rules.md --line >/dev/null")
          break
        case 9:
          e.fill(overlay.long + "y")
          break
        case 10:
          overlay.go("about")
          overlay.sh("printf '%s\\n' '\"Theirs again.\"' | agentvoice agents write communal rules.md --line >/dev/null")
          break
        case 11:
          overlay.go("communal")
          break
        case 12:
          overlay.check(e !== null && e.holding && e.current === overlay.long + "y" && e.conflictStamp !== "" &&
                        e.saved === "Theirs again.", "a file changed meanwhile is a conflict, not overwritten")
          console.warn("PREVIEW DONE passed " + overlay.passed + " failed " + overlay.failed)
          running = false
          break
        }
      }
    }
  }
}
