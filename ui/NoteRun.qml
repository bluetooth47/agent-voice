import QtQuick
import Quickshell.Io

// One `agentvoice` command whose end is always reported: ended(out, err) fires
// once, also for a program that never started, which emits no exit and writes
// nothing. A notes screen says why from the two, never stays silent.
Item {
  id: run

  property alias command: program.command
  readonly property bool running: program.running || !done
  // What it was asked for, for whoever judges the end.
  property var tag: null
  property string input: ""               // written to stdin once it starts
  property bool done: true
  property string out: ""
  property string err: ""

  signal ended(string out, string err)

  visible: false

  // Nothing while one is under way: a caller looks at `running` first, and
  // sets command and tag only then.
  function start() {
    if (running) return
    out = ""; err = ""; done = false
    program.stdinEnabled = input !== ""
    program.running = true
  }

  Process {
    id: program
    onStarted: if (run.input !== "") { write(run.input); run.input = "" }
    onRunningChanged: if (!running) check.restart()
    stdout: StdioCollector { onStreamFinished: run.out = String(text).trim() }
    stderr: StdioCollector { onStreamFinished: run.err = String(text).trim() }
  }
  // Both streams have ended a moment after it stops.
  Timer {
    id: check
    interval: 200
    onTriggered: {
      if (program.running || run.done) return
      run.done = true
      run.ended(run.out, run.err)
    }
  }
}
