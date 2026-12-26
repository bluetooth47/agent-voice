.pragma library

// Saving or clearing an endpoint's API key (EndpointEditor's two buttons),
// as a process that goes on when the editor does not: choosing another agent
// destroys the editor, and an object made from its own file would stop
// answering with it, so the key would never be written. A .pragma library
// has no page of its own, so what it makes belongs to the engine.
//
// The key goes over stdin, never argv: /proc/<pid>/cmdline is readable by
// every account on the machine.
function run(keeper, verb, url, key) {
  var p = Qt.createQmlObject(
    'import Quickshell.Io\n' +
    'Process {\n' +
    '  id: run\n' +
    '  property string pending: ""\n' +
    '  property bool began: false\n' +
    '  property bool ok: false\n' +
    '  signal finished()\n' +
    '  stdinEnabled: true\n' +
    '  onStarted: { began = true; if (pending !== "") write(pending + "\\n"); pending = "" }\n' +
    '  onExited: function(code, status) { pending = ""; ok = code === 0; finished() }\n' +
    '  onRunningChanged: if (!running) Qt.callLater(run.destroy)\n' +
    '}', keeper, "endpointKey")
  p.pending = key
  p.command = ["agentvoice", "endpoint", "key", verb, url]
  p.running = true
  return p
}
