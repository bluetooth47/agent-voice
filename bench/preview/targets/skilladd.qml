// "Add a skill" on Sora's Tools & skills tab, driven through the real
// `agentvoice skills` on the synthetic machine preview.sh makes:
//
//   preview.sh --config bench/preview/configs/skills3.json --scratch-data \
//     --wait 40 --out /tmp/a skilladd
//
// With PREVIEW_ARG=shots it opens the picker and stops, for a screenshot.
import QtQuick
import QtTest
import Quickshell
import "plugin"

ShellRoot {
  Backdrop { }

  Settings {
    id: overlay
    // "shots", "shots-communal", either with ":WIDTH" to draw the card that
    // wide (narrow 520 shows the window the user called cramped).
    readonly property string mode: String(Quickshell.env("PREVIEW_ARG") || "").split(":")[0]
    readonly property int cardWidth: Number(String(Quickshell.env("PREVIEW_ARG") || "").split(":")[1] || 0)
    readonly property bool shotsOnly: false
    readonly property bool pickerOnly: mode === "shots"
    Component.onCompleted: overlay.open(mode === "shots-communal"
                                        ? '{"page":"communal","tab":"skills"}'
                                        : '{"page":"agentdetails","agent":"sora","tab":"tools"}')

    Loader {
      active: overlay.shotsOnly
      sourceComponent: Component { Scroller { target: overlay } }
    }
    // Shots: the card drawn at the asked width, and the page started at the
    // skills (they sit under the tools on Agent details), once they are read.
    property bool placed: false
    Timer {
      interval: 300
      repeat: true
      running: overlay.shotsOnly && !overlay.placed
      onTriggered: {
        var w = overlay.pageScroll ? overlay.pageScroll.Window.window : null
        var cardItem = w ? overlay.find(w.contentItem, function(i) { return i.objectName === "settingsCard" }) : null
        if (cardItem && overlay.cardWidth > 0) cardItem.width = overlay.cardWidth
        var at = overlay.named(overlay.mode === "shots" ? "skillsHeading"
                               : overlay.mode === "shots-tools" ? "toolsTab" : "communalSkills")
        var ready = overlay.mode === "shots-communal" ? overlay.named("communalList") !== null
                                                      : overlay.named("fromCommunal") !== null
        if (!at || !ready || !overlay.content()) return
        var f = overlay.pageScroll
        f.contentY = Math.max(0, Math.min(at.mapToItem(overlay.content(), 0, 0).y - 8, f.contentHeight - f.height))
        overlay.placed = true
      }
    }
    TestEvent { id: input }

    property int passed: 0
    property int failed: 0
    function check(ok, what) {
      if (ok) passed++; else failed++
      console.warn("PREVIEW " + (ok ? "PASS " : "FAIL ") + what)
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
    function content() { return overlay.pageScroll ? overlay.pageScroll.contentItem : null }
    function click(item, label) {
      if (!item) { check(false, "found " + label); return }
      var flick = overlay.pageScroll
      if (flick && content()) {
        var y = item.mapToItem(content(), 0, 0).y
        flick.contentY = Math.max(0, Math.min(y - 120, flick.contentHeight - flick.height))
      }
      console.warn("PREVIEW click " + label)
      input.mouseClick(item, item.width / 2, item.height / 2, Qt.LeftButton, Qt.NoModifier, -1)
    }
    function named(name) { return find(content(), function(i) { return i.objectName === name }) }
    function details() { return find(content(), function(i) { return i.switchSkill !== undefined && i.communalStatus !== undefined }) }
    function communal() { return find(content(), function(i) { return i.setCommunal !== undefined && i.communalRows !== undefined }) }
    function card(within, name) {
      return find(within, function(i) { return i.switchable !== undefined && i.details !== undefined && String(i.title) === name })
    }
    function toggleOf(c) { return c ? find(c, function(i) { return i.trackWidth !== undefined && i.toggled !== undefined }) : null }
    function button(within, text) { return find(within, function(i) { return i.clicked !== undefined && String(i.text) === text }) }
    function confirmBox() { return find(content(), function(i) { return i.confirmText !== undefined && i.lines !== undefined }) }
    function search() { return find(content(), function(i) { return i.searched !== undefined && i.placeholder !== undefined }) }
    // Key events never reach the preview window, so the text is set and the
    // field's own signal sent, as typing then a pause would.
    function type(t) { var f = search(); if (!f) { check(false, "found the search"); return } f.text = t; f.searched(t) }
    function soraOff() {
      for (var i = 0; i < overlay.voiceAgents.length; i++)
        if (overlay.agentId(overlay.voiceAgents[i]) === "sora") return overlay.voiceAgents[i].skillsOff || []
      return []
    }
    function grouping() { return JSON.stringify(overlay.setting("communalSkills", {})) }
    function cards(section) {
      var d = details()
      var all = d && d.catalog && d.catalog.agent === "sora" ? d.catalog.skill_cards || [] : []
      return all.filter(function(x) { return x.section === section }).map(function(x) { return x.name }).sort().join()
    }
    function rowNames(list) { return (list || []).map(function(r) { return r.name }).sort().join() }

    property int step: 0
    property int warm: 0

    Timer {
      interval: 2000
      repeat: true
      running: !overlay.shotsOnly
      onTriggered: {
        if (!overlay.store.loaded || ++overlay.warm < 3) return
        overlay.step++
        var c, box, d, row
        var text = ""
        var picker = overlay.named("skillPicker")
        switch (overlay.step) {
        case 1:
          c = overlay.named("addSkill")
          overlay.pageScroll.contentY = Math.max(0, c.mapToItem(overlay.content(), 0, 0).y - 120)
          break
        case 2:
          overlay.click(overlay.named("addSkill"), "Add a skill")
          break
        case 3:
          break
        case 4:
          overlay.check(picker !== null, "the picker opened")
          if (overlay.pickerOnly) { running = false; break }
          overlay.type("deploy")
          break
        case 5:
          row = overlay.find(picker, function(i) { return i.accessibleName === "Add deploy-site" })
          overlay.check(row !== null, "deploy-site, Codex's, is offered to Sora")
          overlay.click(row, "Add deploy-site")
          break
        case 6:
          break
        case 7:
          c = overlay.find(overlay.content(), function(i) { return i.agentName !== undefined && i.offered !== undefined })
          overlay.check(overlay.cards("own").indexOf("deploy-site") >= 0, "it is hers now (" + overlay.cards("own") + ")")
          c = overlay.named("skillAdded")
          overlay.check(c !== null, "it says so")
          overlay.click(overlay.button(c, "Undo"), "Undo")
          break
        case 8:
          break
        case 9:
          overlay.check(overlay.cards("own").indexOf("deploy-site") < 0, "Undo took it back (" + overlay.cards("own") + ")")
          console.warn("PREVIEW DONE " + overlay.passed + " passed, " + overlay.failed + " failed")
          Qt.quit()
          break
        }
      }
    }
  }
}
