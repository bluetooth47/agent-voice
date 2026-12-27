import QtQuick

// An application agent's own settings, drawn from its settings file: the one
// place the page's frame and its parts meet. A stub until the parts exist.
// It starts nothing and saves nothing: every change goes up as a signal, and
// the frame runs `agentvoice app change` with it.
Column {
  id: sections

  // The overlay: theme, fonts, monitors.
  required property var s
  // One row of `agentvoice app list --json --page`, whole.
  required property var agent
  // The report's `shared`: { neverTouch, state, why }.
  property var shared: ({ neverTouch: [], state: "ok", why: "" })
  // Approved, choices ok or misfit, a good listing, nothing running.
  property bool canChange: false
  // The watch whose settings show, by id; "" for none.
  property string item: ""
  // Goes up by one when a change was refused or a report arrived: a control
  // then drops what was picked and shows the report's value.
  property int settled: 0

  // rev: of the values the control was showing when the person began.
  // item "" is the agent itself.
  signal changed(var values, string item, int rev)
  signal acted(string does, string item)
  signal stopped(string item, int rev)
  signal added(string words)
  signal itemPicked(string item)
}
