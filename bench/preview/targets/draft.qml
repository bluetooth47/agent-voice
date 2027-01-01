// A draft of an application agent, its page as it will be (bench/preview/draft.py,
// `agentvoice app draw`). The agents come from a report (PREVIEW_APPS), and the one
// drawn is PREVIEW_AGENT. A line above the window says what it is.
import QtQuick
import Quickshell
import Quickshell.Wayland
import "plugin"
import qs.Commons
import qs.Commons as Commons

ShellRoot {
  Backdrop { }

  Settings {
    id: overlay
    Component.onCompleted: overlay.open(JSON.stringify({ page: "appagents", agent: Quickshell.env("PREVIEW_AGENT") || "" }))
    // In a window somebody is reading, the page stays where they put it.
    Loader { active: Quickshell.env("HEADLESS_WINDOW") !== "1"; sourceComponent: Component { Scroller { target: overlay } } }
    // How many pictures the page takes, for draft.py: a later one that differs
    // is only something blinking.
    Timer {
      interval: 4000; running: true
      onTriggered: {
        var f = overlay.pageScroll, more = Math.max(0, f.contentHeight - f.height)
        console.warn("DRAFT SCREENS " + (1 + Math.ceil(more / (f.height * 0.9))))
      }
    }
  }

  PanelWindow {
    color: "transparent"
    WlrLayershell.namespace: "agentvoice-preview-draft"
    WlrLayershell.layer: WlrLayer.Overlay
    WlrLayershell.keyboardFocus: WlrKeyboardFocus.None
    exclusionMode: ExclusionMode.Ignore
    anchors { top: true; left: true; right: true }
    implicitHeight: 38
    Text {
      anchors.centerIn: parent
      textFormat: Text.PlainText
      text: parent.width > 800 ? "A draft. Nothing here is real or saved, and the sample lines are made up."
                               : "A draft. Nothing here is real or saved."
      color: Commons.Color.foreground
      font.family: Style.font.family
      font.pixelSize: 14
    }
  }
}
