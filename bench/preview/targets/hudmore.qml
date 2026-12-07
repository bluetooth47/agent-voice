// The HUD's "more" drop-down: a long question and a long answer, folded to
// the locked size's two lines, then unfolded by a synthetic click on "more"
// to show both in full, then folded again by "less".
//
//   bench/preview/preview.sh --wait 2 --gap 3 --shots 3 hudmore
//   bench/preview/preview.sh --wait 2 --gap 3 --shots 3 --arg open hudmore
//
// No --size: the HUD sits in the top right corner, not the middle the crop
// takes. It logs PREVIEW lines with its height at each step. The readout is
// handed its words directly; nothing reads the real state file.
import QtQuick
import QtTest
import Quickshell
import "plugin"

ShellRoot {
  Backdrop { }

  Hud {
    id: hud
    TestEvent { id: input }

    vState: "speaking"
    stateLabel: "Speaking"
    icon: "󰍬"
    who: "Theo"
    transcript: "Can you go through the deploy log from this morning and tell me which of the "
                + "three commits actually changed the permission card, and whether any of them "
                + "touched the installer as well?"
    reply: "Two of the three did. The first one moved the card's buttons into a row and added "
           + "the character count under the command. The second made the chat-wide allow "
           + "conditional on the hook having a conversation to scope it to. The third only "
           + "changed the README. None of them touched the installer; the last change there "
           + "was the bubblewrap box fix two weeks ago."
    locked: true
    showing: true
    expanded: Quickshell.env("PREVIEW_ARG") === "start-open"

    function find(item, test) {
      if (!item || item.visible === false) return null
      if (test(item)) return item
      var kids = item.children || []
      for (var i = 0; i < kids.length; i++) {
        var hit = find(kids[i], test)
        if (hit) return hit
      }
      return null
    }
    function toggle() {
      return find(hud.contentItem, function(i) {
        return i.text !== undefined && (i.text === "more ▾" || i.text === "less ▴")
      })
    }
    function click(step) {
      var t = toggle()
      if (!t) { console.warn("PREVIEW miss toggle at " + step); return }
      input.mouseClick(t, t.width / 2, t.height / 2, Qt.LeftButton, Qt.NoModifier, -1)
    }
    function report(step) {
      var t = toggle()
      console.warn("PREVIEW " + step + " expanded=" + hud.expanded + " height=" + hud.implicitHeight
                   + " toggle=" + JSON.stringify(t ? t.text : "missing"))
    }

    Timer {
      interval: Number(Quickshell.env("PREVIEW_WAIT") || 2) * 600
      running: true
      onTriggered: hud.report("folded")
    }
    Timer {
      interval: (Number(Quickshell.env("PREVIEW_WAIT") || 2) + Number(Quickshell.env("PREVIEW_GAP") || 1.5) * 0.4) * 1000
      running: true
      onTriggered: { hud.click("unfold"); hud.report("unfolded") }
    }
    Timer {
      interval: (Number(Quickshell.env("PREVIEW_WAIT") || 2) + Number(Quickshell.env("PREVIEW_GAP") || 1.5) * 1.4) * 1000
      // PREVIEW_ARG "open" leaves it unfolded, for a still of that alone.
      running: Quickshell.env("PREVIEW_ARG") !== "open"
      onTriggered: { hud.click("fold"); hud.report("folded-again") }
    }
  }
}
