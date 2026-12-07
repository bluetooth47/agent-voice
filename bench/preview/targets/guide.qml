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
// W5 (walkthrough plan): each Guide card held for a screenshot -- consent
// (A1), running (A2), stepped (A4), summary (A5), offer (A6), aside (A7)
// -- gkeys, the same cards by keyboard alone (W6), and gwalk, which applies one offer, dismisses another, refuses two
// forged ones and presses End guide:
//   preview.sh ... --size 1280x720 --wait 6 --arg offer --out /tmp/g guide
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
    Process {
      id: cardWriter
      onExited: overlay.open('{"mode":"permission","id":"a1b2c3d4e5f6"}')
    }
    function point(light) { overlay.publish({ light: light }) }
    // W5: the whole file, as the daemon writes it with a Guide running.
    readonly property var running: ({ active: true, program: "Claude Code", started: 0, covered: [],
                                      ended: "", minutes: 1, restored: "", chat_saved: false })
    function publish(parts) {
      overlay.count++
      var body = JSON.stringify({ seq: overlay.count, pid: 4242, light: parts.light || null,
                                  offer: parts.offer || null, dropped: parts.dropped || "",
                                  session: parts.session === undefined ? null : parts.session })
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
        else if (overlay.want === "point") overlay.show()
        else overlay.w5()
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

    // Keys, as a person presses them (QtTest's TestEvent: no real keyboard).
    property var keys: null
    function key(k) {
      if (!keys) keys = Qt.createQmlObject("import QtTest; TestEvent {}", overlay.pageScroll.contentItem)
      keys.keyClick(k, Qt.NoModifier, -1)
    }
    function focusedItem() { return overlay.pageScroll.Window.activeFocusItem }
    function inside(item, box) {
      for (var a = item; a; a = a.parent) if (a === box) return true
      return false
    }
    // Press Tab n times from where the focus is, one press a tick (the
    // Guide's card takes a wandered focus back on the next tick, as the
    // tour's does); `tabbed` then holds what it reached by name, where it
    // started, and anything reached outside `box` (for the Guide's card,
    // outside the card and what it lights) after that tick.
    property var tabbed: null
    property string tabBox: ""
    property int tabLeft: 0
    property bool tabJudge: false
    function tabRound(boxName, n) {
      var f0 = focusedItem()
      tabbed = { start: f0 ? String(f0.objectName) : "", names: [], strays: [] }
      tabBox = boxName
      tabLeft = n
      tabJudge = false
      tabber.start()
    }
    Timer {
      id: tabber
      interval: 80
      repeat: true
      onTriggered: {
        if (overlay.tabJudge) {
          var box = overlay.byName(overlay.tabBox)
          var f = overlay.focusedItem()
          var ok = f && (overlay.inside(f, box) || overlay.guideItems.some(function(t) { return overlay.inside(f, t) }))
          if (!ok) overlay.tabbed.strays.push(f ? String(f).split("(")[0] + "#" + f.objectName : "nothing")
          var nm = ""
          try { nm = String(f.Accessible.name || "") } catch (e) { nm = "" }
          if (ok && f !== box && nm === "") overlay.tabbed.strays.push("unnamed " + f.objectName)
          if (ok && f !== box && nm !== "" && overlay.tabbed.names.indexOf(nm) < 0) overlay.tabbed.names.push(nm)
          overlay.tabJudge = false
          if (overlay.tabLeft <= 0) { stop(); return }
        }
        overlay.tabLeft--
        overlay.key(Qt.Key_Tab)
        overlay.tabJudge = true
      }
    }

    readonly property var speedOffer: ({ key: "voiceSpeed", value: 90, current: 100, label: "Speed",
                                         why: "You said replies feel a bit rushed. Want me to slow them down a touch?" })
    readonly property var levelLight: ({ id: "setting:permissions", program: "Claude Code",
                                         note: "That's Claude's permission level. Ask first means it checks with you before it changes anything. This one I can't set for you; click the level you want." })
    // W5's views, each held for a screenshot (mockups A1, A2, A4 to A7),
    // and "gwalk": an offer applied and dismissed, Esc, End guide.
    function w5() {
      if (step === 1) overlay["vGuide"] = { why: "", program: "Claude Code", running: false }
      switch (want) {
      case "consent":
        if (step === 2) talkToGuide()
        if (step === 4) {
          check(byName("guideConsentCard") !== null, "the consent card is up")
          check(byName("guideStart") !== null && byName("guideNotNow") !== null, "Start and Not now")
          reader.running = true
        }
        if (step === 5) { check(writes.indexOf("guide start") < 0, "nothing started before Start"); done() }
        break
      case "running":
        if (step === 2) publish({ session: running })
        if (step === 3) publish({ session: running, light: openMic })
        if (step === 6) {
          check(guideShown && byName("guideListening") !== null, "listening, on the Guide's card")
          var end = byName("tourEnd")
          check(end !== null && end.text === "End guide", "End guide, not Hide")
          done()
        }
        break
      case "offer":
        if (step === 2) publish({ session: running })
        if (step === 3) publish({ session: running, offer: speedOffer })
        if (step === 6) {
          // Speaking speed is set per agent, on the Agents page (SettingsIndex).
          check(guideShown && page === "agents", "the offer opens its page (" + page + ")")
          check(byName("guideOffer") !== null && byName("guideOfferApply") !== null, "Set it for me, with Apply")
          var from = byName("guideOfferFrom"), to = byName("guideOfferTo")
          check(from && to && from.text !== to.text, "old and new: " + (from ? from.text : "") + " -> " + (to ? to.text : ""))
          done()
        }
        break
      case "aside":
        if (step === 2) publish({ session: running })
        if (step === 3) publish({ session: running, light: levelLight })
        if (step === 6) {
          check(guideShown && byName("guideAside") !== null, "lit and explained, never offered")
          check(byName("guideOffer") === null, "and no offer")
          done()
        }
        break
      case "stepped":
        if (step === 2) publish({ session: running })
        if (step === 3) {
          // A real card, as `agentvoice pending` hands it over (card.qml's
          // way): the stub reads <out>.card.
          var c = { id: "a1b2c3d4e5f6", tool: "Bash", who: "hazel", label: "Hazel", chain: "",
                    summary: "git push fork feature-branch", note: "", truncated: 0, length: 28,
                    input: {}, sessionWide: true, announce: false, asked_at: 0, timeout: 45,
                    digest: "5f2b9c0e7a1d4c3b8e6f0a9d2c7b4e1f3a8d6c0b9e2f7a4d1c8b3e6f0a9d2c7b",
                    verified: true, nonce: "0123456789abcdef0123456789abcdef" }
          cardWriter.command = ["sh", "-c", 'printf "%s\\n" "$1" > "$2"', "sh", JSON.stringify(c),
                                (Quickshell.env("PREVIEW_WRITES") || "/tmp/g.writes").replace(/\.writes$/, ".card")]
          cardWriter.running = true
        }
        if (step === 6) { check(mode === "permission" && byName("guideSteppedBack") !== null, "the guide stepped back"); done() }
        break
      case "summary":
        if (step === 2) publish({ session: running })
        if (step === 3) overlay["guideApplied"] = ["Speed 100% \u2192 90%"]
        if (step === 4) publish({ session: { active: false, program: "Claude Code", started: 0, ended: "you said so",
                                             minutes: 9, restored: "Open mic is back to off, as it was.", chat_saved: true,
                                             covered: ["bar-icon", "mute", "open-mic", "agents-row", "try-it", "readout",
                                                       "practice-card", "your-agent", "permissions", "agent-details",
                                                       "listening", "conversation", "voice", "chats", "later"] } })
        if (step === 7) {
          check(byName("guideSummaryCard") !== null, "the summary card")
          check(byName("guideSummaryChat") !== null, "Open this chat, since it was saved")
          done()
        }
        break
      case "gkeys":
        // W6: each Guide card by keyboard alone. The focus starts on the
        // card, Tab goes round its buttons and never leaves it, each has a
        // name, and Esc closes it.
        if (step === 2) talkToGuide()
        if (step === 4) tabRound("guideConsentCard", 4)
        if (step === 5) {
          var c = tabbed
          check(c.start === "guideStart", "consent: the focus starts on Start the guide (" + c.start + ")")
          check(c.names.indexOf("Start the guide") >= 0 && c.names.indexOf("Not now") >= 0,
                "consent: Tab reaches both buttons, named (" + c.names.join(", ") + ")")
          check(c.strays.length === 0, "consent: Tab never leaves the card (" + c.strays.join(", ") + ")")
          check(String(byName("guideConsentCard").Accessible.description).indexOf("Three quiet minutes") >= 0,
                "consent: a screen reader hears all four points")
          key(Qt.Key_Escape)
        }
        if (step === 6) {
          check(!guideConsentShown, "consent: Esc is not now")
          publish({ session: running, offer: speedOffer })
        }
        if (step === 9) { byName("guideOfferApply").forceActiveFocus(); tabRound("guideMark", 6) }
        if (step === 10) {
          var o = tabbed
          check(o.names.indexOf("Apply") >= 0 && o.names.indexOf("Not now") >= 0,
                "offer: Tab reaches Apply and Not now, named (" + o.names.join(", ") + ")")
          check(o.strays.length === 0, "offer: Tab stays on the Guide's card and its light (" + o.strays.join(", ") + ")")
          check(String(byName("tourCard").Accessible.description).indexOf("Nothing changes until you press Apply") >= 0,
                "offer: a screen reader hears the offer")
          key(Qt.Key_Escape)
        }
        if (step === 11) {
          check(byName("guideOffer") === null, "offer: Esc lets it go")
          publish({ session: { active: false, program: "Claude Code", started: 0, ended: "you said so",
                               minutes: 3, restored: "", chat_saved: true, covered: ["bar-icon", "mute"] } })
        }
        if (step === 14) tabRound("guideSummaryCard", 6)
        if (step === 15) {
          var m = tabbed
          check(m.start === "guideSummaryDone", "summary: the focus starts on Done (" + m.start + ")")
          check(m.names.indexOf("Done") >= 0 && m.names.indexOf("Open this chat") >= 0
                && m.names.indexOf("Take the click-through tour") >= 0,
                "summary: Tab reaches Done, Open this chat and the tour, named (" + m.names.join(", ") + ")")
          check(m.strays.length === 0, "summary: Tab never leaves the card (" + m.strays.join(", ") + ")")
          check(String(byName("guideSummaryCard").Accessible.description).indexOf("Not reached: ") >= 0,
                "summary: a screen reader hears what was skipped")
          byName("guideSummaryTour").forceActiveFocus()
          key(Qt.Key_Escape)
        }
        if (step === 16) {
          check(!guideSummaryShown, "summary: Esc closes it, from the link too")
          reader.running = true
        }
        if (step === 17) {
          check(writes.indexOf("guide start") < 0 && writes.indexOf("bar set") < 0,
                "nothing started and nothing was set (" + writes + ")")
          done()
        }
        break
      case "gwalk":
        if (step === 2) publish({ session: running })
        if (step === 3) publish({ session: running, offer: speedOffer })
        if (step === 6) byName("guideOfferApply").clicked()
        if (step === 7) {
          check(!guideShown, "Apply takes the offer away")
          publish({ session: running, offer: { key: "chimes", value: false, current: true, label: "Chimes", why: "Quieter?" } })
        }
        if (step === 9) byName("guideOfferNo").clicked()
        if (step === 10) {
          // A forged offer: a key off the allowlist, and a value out of range.
          publish({ session: running, offer: { key: "permissions", value: "trusted", current: "ask", label: "Permission level" } })
        }
        if (step === 12) {
          check(!guideShown && byName("guideOffer") === null, "an offer of a key off the allowlist draws nothing")
          publish({ session: running, offer: { key: "voiceSpeed", value: 900, current: 100, label: "Speed" } })
        }
        if (step === 14) {
          check(!guideShown, "nor one out of the schema's range")
          publish({ session: running, light: openMic })
        }
        if (step === 16) byName("tourEnd").clicked()
        if (step === 17) reader.running = true
        if (step === 18) {
          check(/bar set .*voiceSpeed.* 90/.test(writes) || writes.indexOf("voiceSpeed") >= 0, "Apply wrote the speed (" + writes + ")")
          check(writes.indexOf("chimes") < 0, "Not now wrote nothing")
          check(writes.indexOf("permissions") < 0, "the forged offer wrote nothing")
          check((writes.match(/agentvoice guide dismiss/g) || []).length === 2, "each offer was let go")
          check(writes.indexOf("agentvoice guide end") >= 0, "End guide ends it")
          done()
        }
        break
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
