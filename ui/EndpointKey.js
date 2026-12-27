.pragma library

// Saving or clearing an endpoint's API key (EndpointEditor's two buttons),
// as a process that goes on when the editor does not: choosing another agent
// destroys the editor, and an object made from its own file would stop
// answering with it, so the key would never be written. A .pragma library
// has no page of its own, so what it makes belongs to the engine.
//
// Here too, for the same reason: one at a time, because each rewrites the
// one key file whole and two at once can drop a key; and what went wrong,
// by host, until an editor for that host has said it.
//
// The key goes over stdin, never argv: /proc/<pid>/cmdline is readable by
// every account on the machine.
var line = []          // made and not finished, the first one running
var failures = {}      // host: words

function run(keeper, verb, url, key, host) {
  var p = Qt.createQmlObject(
    'import Quickshell.Io\n' +
    'Process {\n' +
    '  id: run\n' +
    '  property string pending: ""\n' +
    '  property string verb: ""\n' +
    '  property string host: ""\n' +
    '  property string failure: ""\n' +
    '  property bool began: false\n' +
    '  property bool ok: false\n' +
    '  property bool over: false\n' +
    '  signal finished()\n' +
    '  stdinEnabled: true\n' +
    '  onStarted: { began = true; if (pending !== "") write(pending + "\\n"); pending = "" }\n' +
    '  onExited: function(code, status) { ok = code === 0 }\n' +
    // Not onExited alone: a command that never started emits no exit.
    '  onRunningChanged: if (!running) Qt.callLater(run.end)\n' +
    '  function end() { if (over) return; pending = ""; over = true; finished(); run.destroy() }\n' +
    '}', keeper, "endpointKey")
  p.pending = key
  p.verb = verb
  p.host = host
  p.command = ["agentvoice", "endpoint", "key", verb, url]
  // First, so the editor's own handler finds it recorded.
  p.finished.connect(function() { done(p) })
  delete failures[host]
  line.push(p)
  if (line.length === 1) p.running = true
  return p
}

function done(p) {
  if (!p.ok) {
    p.failure = !p.began ? "Nothing changed for " + p.host + ": agentvoice could not be run."
              : p.verb === "set" ? "Not saved for " + p.host + ": that does not look like a key or an address, or the key file could not be written."
              : "Not cleared for " + p.host + ": the key file could not be written."
    failures[p.host] = p.failure
  }
  line = line.filter(function(x) { return x !== p })
  if (line.length > 0) line[0].running = true
}

// The last one for `host` still to finish, or null.
function pendingFor(host) {
  for (var i = line.length - 1; i >= 0; i--) if (line[i].host === host) return line[i]
  return null
}
// What went wrong for `host` and has not been said, once.
function takeFailure(host) {
  var why = failures[host] || ""
  delete failures[host]
  return why
}
