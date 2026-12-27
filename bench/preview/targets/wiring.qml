// Every search result there is, chosen one after another: each must open its
// page, tab and agent and land on its own control (or, for a control not on
// screen with these settings, say when it is shown).
//
//   bench/preview/headless.sh --config bench/preview/configs/agents8.json \
//     --state bench/preview/states/agents.json --scratch-data \
//     --size 1100x760 --wait 420 --out "$MYTMP/wiring" wiring
//   grep PREVIEW "$MYTMP/wiring.log"
//
// --arg: a number of agents besides the main one to go through (default 2),
// each with its own result for every per-agent setting.
//
// Nothing is written: choosing a result only looks.
import QtQuick
import Quickshell
import Quickshell.Io
import "plugin"
import "plugin/ui/SettingsIndex.js" as SettingsIndex

ShellRoot {
  Backdrop { }

  Settings {
    id: overlay
    Component.onCompleted: overlay.open("{}")

    property var queue: []
    property int at: -1
    property int waited: 0
    property int settled: 0
    property int passed: 0
    property int failed: 0
    property int hidden: 0
    property int warm: 0

    function check(ok, what) {
      if (ok) passed++
      else { failed++; console.warn("PREVIEW FAIL " + what) }
    }
    function topItem() {
      var i = overlay.pageScroll
      while (i && i.parent) i = i.parent
      return i
    }
    function within(item, name) {
      for (var a = item; a; a = a.parent) if (a.objectName === name) return true
      return false
    }
    function build() {
      var more = Number(Quickshell.env("PREVIEW_ARG") || 2)
      var agents = overlay.searchAgents.slice(0, 1 + more)
      queue = SettingsIndex.candidates(overlay.pages, agents)
      console.warn("PREVIEW " + queue.length + " results, agents " + agents.map(function(a) { return a.id }).join(" "))
    }
    function verify(r) {
      var what = r.path + " › " + r.label
      if (r.kind === "page") { check(overlay.page === r.page, what + ": opened " + overlay.page); return }
      if (r.page === "window") {
        var f = overlay.pageScroll.Window.activeFocusItem
        check(within(f, r.anchor) && overlay.searchNote === "", what + ": the keyboard is not on it")
        return
      }
      check(overlay.page === r.page, what + ": opened " + overlay.page)
      if (r.tab !== "" && r.page === "agents")
        check(overlay.detailsTab === r.tab, what + ": tab " + overlay.detailsTab)
      if (r.tab !== "" && r.page === "communal")
        check(overlay.communalTab === r.tab, what + ": tab " + overlay.communalTab)
      if (r.agent !== "" && r.page === "agents")
        check(overlay.detailsAgent === r.agent, what + ": agent " + overlay.detailsAgent)
      if (overlay.searchNote !== "") {
        // Not on screen with these settings: allowed only for a control
        // that says when it is shown.
        hidden++
        console.warn("PREVIEW HIDDEN " + what + " -- " + overlay.searchNote)
        check((r.when !== "" || overlay.searchNote.indexOf("runs on an endpoint") >= 0)
              && overlay.searchNote.indexOf("Could not find") < 0, what + ": " + overlay.searchNote)
        return
      }
      var it = overlay.flashItem
      check(it !== null && it.objectName === r.anchor,
            what + ": outlined " + (it ? it.objectName || "(unnamed)" : "nothing") + ", wanted " + r.anchor)
      if (!it) return
      if (r.agent !== "" && r.page === "agents")
        check(within(it, "agent-" + r.agent) || within(it, "roster-" + r.agent), what + ": another agent's control")
      if (r.page === "crew" && r.agent !== "")
        check(within(it, "agentCard") && overlay.focusAgent === r.agent, what + ": another agent on the map")
      var view = overlay.pageScroll
      var y = it.mapToItem(view.contentItem, 0, 0).y
      check(y + Math.min(it.height, 20) > view.contentY && y < view.contentY + view.height,
            what + ": scrolled out of sight (" + Math.round(y - view.contentY) + ")")
    }

    Timer {
      interval: 350
      repeat: true
      running: true
      onTriggered: {
        if (!overlay.store.loaded || ++overlay.warm < 8) return
        if (overlay.queue.length === 0) overlay.build()
        if (overlay.at >= 0) {
          // A control built a moment late is still being looked for.
          // And two more, for what the page reads to arrive above it.
          if (overlay.revealing !== null && ++overlay.waited < 12) return
          if (overlay.settled++ < 2) return
          overlay.verify(overlay.queue[overlay.at])
        }
        overlay.at++
        overlay.waited = 0
        overlay.settled = 0
        if (overlay.at >= overlay.queue.length) {
          console.warn("PREVIEW DONE " + overlay.queue.length + " results, " + overlay.passed + " passed, " +
                       overlay.failed + " failed, " + overlay.hidden + " said when they are shown")
          stop()
          return
        }
        overlay.reveal(overlay.queue[overlay.at])
      }
    }
  }
}
