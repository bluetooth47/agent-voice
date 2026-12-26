// One tab of one agent, whole: the card drawn tall enough to hold the page
// without scrolling, for looking at every tab for every kind of agent.
//
//   headless.sh --config bench/preview/configs/agents8.json --scratch-data \
//     --state bench/preview/states/agents.json --size 1100x2000 --wait 6 \
//     --arg '{"agent":"echo-local","tab":"setup","width":900}' --out /tmp/t agenttabs
//
// "width" is the card's (880 unless given); "page" opens another page.
import QtQuick
import Quickshell
import "plugin"

ShellRoot {
  Backdrop { }

  Settings {
    id: overlay
    readonly property var want: {
      try { return JSON.parse(Quickshell.env("PREVIEW_ARG") || "{}") } catch (e) { return ({}) }
    }
    Component.onCompleted: overlay.open(JSON.stringify({ page: want.page || "agents",
                                                         agent: want.agent || "", tab: want.tab || "" }))
    Timer {
      interval: 300; running: true
      onTriggered: {
        for (var i = overlay.pageScroll; i; i = i.parent)
          if (i.objectName === "settingsCard") {
            i.width = Number(overlay.want.width) || 880
            i.height = Number(overlay.want.height) || 1960
            return
          }
      }
    }
  }
}
