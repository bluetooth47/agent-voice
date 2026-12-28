// Communal → Rules & defaults, the shared "never touch" list (the app agents
// v2 contract, section 4), driven by synthetic events through the real page:
//
//   headless.sh --config bench/preview/configs/transfer3.json --scratch-data --wait 45 --out /tmp/nv never
//   grep PREVIEW /tmp/nv.log; cat /tmp/nv.writes
//
// Adds a place, refuses three that are not places,
// and takes one off: the first click only asks. --arg broken starts with a
// list that cannot be used, and clears it.
import QtQuick
import QtTest
import Quickshell
import Quickshell.Io
import "plugin"

ShellRoot {
  Backdrop { }

  Settings {
    id: overlay
    readonly property bool broken: (Quickshell.env("PREVIEW_ARG") || "") === "broken"
    Component.onCompleted: overlay.open('{"page":"communal"}')
    TestEvent { id: input }

    function check(ok, what) { console.warn("PREVIEW " + (ok ? "PASS " : "FAIL ") + what) }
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
    function called(name) { return find(content(), function(i) { return i.objectName === name }) }
    function button(within, text) {
      return find(within, function(i) { return i.clicked !== undefined && String(i.text).indexOf(text) >= 0 })
    }
    function click(item, label) {
      if (!item) { check(false, "found " + label); return }
      var flick = overlay.pageScroll
      flick.contentY = Math.max(0, Math.min(item.mapToItem(content(), 0, 0).y - 200, flick.contentHeight - flick.height))
      input.mouseClick(item, item.width / 2, item.height / 2, Qt.LeftButton, Qt.NoModifier, -1)
    }
    function add(text) {
      var f = called("neverField")
      if (!f) { check(false, "found the field"); return }
      f.text = text
      click(called("neverAdd"), "Add")
    }
    function saved() { return JSON.stringify(overlay.setting("neverTouch", [])) }

    property int step: 0
    property int warm: 0
    Timer {
      interval: 1200
      repeat: true
      running: true
      onTriggered: {
        if (!overlay.store.loaded || ++overlay.warm < 3) return
        overlay.step++
        if (overlay.broken) return overlay.mend(overlay.step)
        switch (overlay.step) {
        case 1: overlay.goTo("communal", "", "rules"); break
        case 2:
          overlay.check(overlay.called("communalNever") !== null, "the list is on Rules & defaults")
          overlay.add("~/Documents/taxes/")
          break
        case 3:
          overlay.check(overlay.saved() === '["~/Documents/taxes"]', "it is saved, tidied (" + overlay.saved() + ")")
          overlay.add("taxes")
          break
        case 4:
          overlay.check(overlay.called("neverNote") !== null && overlay.saved() === '["~/Documents/taxes"]', "a name that is not a place is refused, with why")
          overlay.add("~/a/../b")
          break
        case 5:
          overlay.check(overlay.called("neverNote") !== null && overlay.saved() === '["~/Documents/taxes"]', "so is one that climbs")
          overlay.add("~/Documents/taxes")
          break
        case 6:
          overlay.check(overlay.called("neverNote") !== null && overlay.saved() === '["~/Documents/taxes"]', "and one that is there already")
          overlay.add("~/diary.md")
          break
        case 7:
          overlay.check(overlay.saved() === '["~/Documents/taxes","~/diary.md"]' && overlay.called("neverNote") === null, "a second is added after it")
          overlay.click(overlay.button(overlay.called("neverRemove"), "Remove"), "Remove")
          break
        case 8:
          overlay.check(overlay.saved() === '["~/Documents/taxes","~/diary.md"]', "the first click only asks")
          var d = overlay.called("neverRemove")
          overlay.check(d && d.armed, "and says what would happen")
          overlay.click(overlay.find(d, function(i) { return i.clicked !== undefined && i.text === "Remove" }), "the second Remove")
          break
        case 9:
          overlay.check(overlay.saved() === '["~/diary.md"]', "said yes, it is gone (" + overlay.saved() + ")")
          console.warn("PREVIEW DONE")
          break
        }
      }
    }
    function mend(n) {
      switch (n) {
      case 1: overlay.put("neverTouch", ["not a place"]); overlay.goTo("communal", "", "rules"); break
      case 3:
        check(called("neverProblem") !== null, "a list that can't be used says so")
        check(called("neverField") === null, "and nothing can be added to it")
        click(button(called("neverClear"), "Clear"), "Clear the list")
        break
      case 4:
        check(saved() === '["not a place"]', "the first click only asks")
        click(find(called("neverClear"), function(i) { return i.clicked !== undefined && i.text === "Clear" }), "Clear")
        break
      case 5:
        check(saved() === "[]" && called("neverField") !== null, "cleared, and usable again")
        console.warn("PREVIEW DONE")
        break
      }
    }
  }
}
