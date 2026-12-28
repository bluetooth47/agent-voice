import QtQuick
import Quickshell.Io

// The list of what waits (HeldList), read by itself: for a place that has no
// application agents' report, such as the end of setup.
//
//   HeldHere { s: setup.s }
HeldList {
  id: here
  function read() { if (!reader.running) { reader.out = ""; reader.running = true } }
  onSettled: read()
  Component.onCompleted: read()
  Connections {
    target: here.s.store
    function onCfgChanged() { again.restart() }
  }
  Timer { id: again; interval: 600; onTriggered: here.read() }
  Process {
    id: reader
    property string out: ""
    command: ["agentvoice", "app", "held", "--json", "--page"]
    stdout: StdioCollector { onStreamFinished: reader.out = String(text) }
    onRunningChanged: if (!running) Qt.callLater(function() {
      try { here.held = JSON.parse(reader.out) } catch (e) {}
    })
  }
}
