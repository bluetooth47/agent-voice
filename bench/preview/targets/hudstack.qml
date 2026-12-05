// The HUD as the bar makes it: one per monitor, because there is a widget
// per bar. Before the fix all of them opened on the focused output, stacked,
// and unfolding the top one left the folded ones showing through it. Each
// HUD here is pinned to its own screen and asks the same chooser the widget
// uses, so exactly one should be mapped; it logs how many think they are.
//
//   bench/preview/preview.sh --wait 3 --shots 2 --gap 3 hudstack
//   hyprctl layers -j   # while it runs: one more agentvoice-hud, not four
import QtQuick
import QtTest
import Quickshell
import "plugin"

ShellRoot {
  Backdrop { }

  Variants {
    model: Quickshell.screens
    Hud {
      id: hud
      required property var modelData
      screen: modelData
      TestEvent { id: input }
      // As Panel.readoutScreen with every bar present and nothing focused:
      // the first by name.
      chooseScreen: function() {
        return Quickshell.screens.map(function(s) { return s.name }).sort()[0]
      }
      vState: "speaking"
      stateLabel: "Speaking"
      icon: "󰍬"
      who: "Juno"
      transcript: "Which of the three commits changed the permission card, and did any of them touch the installer?"
      reply: "Two of the three did. The first moved the buttons into a row; the second made the chat-wide allow "
             + "conditional. None touched the installer."
      locked: true
      // Bottom, clear of a live readout in the top corner.
      position: "bottom"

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
      Timer {
        interval: 1500
        running: true
        onTriggered: console.warn("PREVIEW " + hud.screenName + " showing=" + hud.showing
                                  + " here=" + hud.here + " visible=" + hud.visible)
      }
      Timer {
        interval: 3500
        running: hud.visible
        onTriggered: {
          var t = hud.find(hud.contentItem, function(i) { return i.text === "more ▾" })
          if (t) input.mouseClick(t, t.width / 2, t.height / 2, Qt.LeftButton, Qt.NoModifier, -1)
          console.warn("PREVIEW clicked more on " + hud.screenName + " expanded=" + hud.expanded)
        }
      }
    }
  }
}
