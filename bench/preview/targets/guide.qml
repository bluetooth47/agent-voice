// The Guide pointing (walkthrough plan W4), on the settings overlay: what
// the daemon writes to guide.json after judging a show(), drawn.
//
// One light held for a screenshot (mockup A2: open mic on Conversation):
//   preview.sh --config bench/preview/configs/tour.json --state \
//     bench/preview/states/showcase.json --size 1080x720 --wait 8 \
//     --arg point --out /tmp/guide guide
// What it refuses and how it goes ("walk"): a real permission card takes
// it down, a file naming something off the catalogue lights nothing, a
// target on the popup makes the overlay step aside, Hide and the file
// clearing take it away, and nothing is written:
//   preview.sh ... --wait 30 --arg walk --out /tmp/guide guide
//   grep PREVIEW /tmp/guide.log; cat /tmp/guide.writes
//
// guide.json is written into the scratch XDG_RUNTIME_DIR by the target
// itself, as the daemon would; nothing real is read or touched.
import QtQuick
import QtTest
import Quickshell
import Quickshell.Io
import "plugin"

ShellRoot {
  Backdrop { }

  Settings {
    id: overlay
    readonly property string want: Quickshell.env("PREVIEW_ARG") || "point"
    Component.onCompleted: overlay.open('{"page":"overview"}')

    property int passed: 0
    property int failed: 0
    function check(ok, what) {
      if (ok) passed++; else failed++
      console.warn("PREVIEW " + (ok ? "PASS " : "FAIL ") + what)
    }
    function done() { console.warn("PREVIEW DONE " + passed + " passed, " + failed + " failed") }
    function findIn(item, test) {
      if (!item || item.visible === false) return null
      if (test(item)) return item
      var kids = item.children || []
      for (var i = 0; i < kids.length; i++) {
        var hit = findIn(kids[i], test)
        if (hit) return hit
      }
      return null
    }
    function windowRoot() {
      var it = overlay.pageScroll
      while (it && it.parent) it = it.parent
      return it
    }
    function byName(name) { return findIn(windowRoot(), function(i) { return i.objectName === name }) }

    // guide.json, as the daemon writes it.
    property int count: 0
    Process { id: writer }
    function point(light) {
      overlay.count++
      var body = JSON.stringify({ seq: overlay.count, pid: 4242, light: light, offer: null, dropped: "" })
      writer.command = ["sh", "-c", 'mkdir -p "$XDG_RUNTIME_DIR/agentvoice" && printf %s "$1" > "$XDG_RUNTIME_DIR/agentvoice/guide.json"',
                        "sh", body]
      writer.running = true
    }
    property string writes: ""
    Process {
      id: reader
      command: ["sh", "-c", "cat \"$PREVIEW_WRITES\" 2>/dev/null"]
      stdout: StdioCollector { onStreamFinished: overlay.writes = String(text).trim() }
    }
    readonly property var openMic: ({ id: "setting:openMicIdleMin", program: "Claude Code",
                                      note: "This is open mic. Switch it on and it listens without the wake phrase for a few minutes, so a back-and-forth doesn't need ‘hey claude’ every time." })

    property int step: 0
    Timer {
      interval: 900
      repeat: true
      running: true
      onTriggered: {
        overlay.step++
        if (overlay.want === "walk") overlay.walk()
        else overlay.show()
      }
    }

    function show() {
      if (step === 2) point(openMic)
      if (step === 5) {
        check(guideShown && page === "conversation", "the overlay opened Conversation (" + page + ")")
        check(guideItems.length === 1 && guideItems[0].objectName === "set-openMicIdleMin", "open mic is lit")
        check(byName("guideSaid") !== null, "with the Guide's words")
        done()
      }
    }

    function walk() {
      switch (step) {
      case 2: point(openMic); break
      case 5:
        check(guideShown && guideItems.length === 1, "lit")
        var said = byName("guideSaid")
        check(said !== null && said.text.indexOf("“This is open mic.") === 0, "quoted, as its own words")
        check(byName("tourNext") === null && byName("tourBack") === null, "no stops to step through")
        // A real permission card: nothing of the Guide's stays up.
        mode = "permission"
        break
      case 6:
        check(!guideShown && byName("guideMark") === null, "a real card takes it down")
        mode = "settings"
        point({ id: "setting:voice", note: "Hi", targets: [["allowButton"]], page: "overview" })
        break
      case 8:
        // setting:voice lives on the Agents page (SettingsIndex.js); the
        // file said "overview".
        check(guideShown && page === "agents", "the id is looked up here: the file's page and targets are not used (" + page + ")")
        check(guideItems.length === 1 && guideItems[0].objectName !== "allowButton", "and only the catalogue's control is lit")
        point({ id: "allowButton", note: "click it" })
        break
      case 10:
        check(!guideShown, "an id off the catalogue lights nothing")
        point(openMic)
        break
      case 12:
        check(guideShown, "lit again")
        // Hide, the card's own button.
        var hide = byName("tourEnd")
        check(hide !== null && hide.text === "Hide", "the card says Hide, not End tour")
        byName("guideMark").end()
        break
      case 13:
        check(!guideShown && opened, "Hide takes the light away and leaves the settings open")
        point(openMic)
        break
      case 15:
        check(guideShown, "lit again")
        point(null)
        break
      case 17:
        check(!guideShown, "cleared by the daemon")
        point({ id: "stop:mute", note: "Mute keeps it all loaded." })
        break
      case 19:
        check(!opened, "a light on the popup: the overlay steps aside for the widget")
        reader.running = true
        break
      case 20:
        check(writes.indexOf("bar set") < 0, "nothing was written to the settings (" + writes + ")")
        done()
        break
      }
    }
  }
}
