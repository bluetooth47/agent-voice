import QtQuick
import Quickshell.Io
import qs.Commons
import qs.Commons as Commons
import qs.Ui

// "Add a skill" for one agent: a button that opens a searchable list of the
// skills on this machine the agent does not have, each with an Add. Adding
// copies the skill into the agent's own folder (`agentvoice skills import`
// or `copy`); nothing leaves where it was. The line that says so carries
// Undo, which is refused once the copy has been changed.
//
// It names no setting. Names and descriptions come out of other people's
// files: plain text, always.
Column {
  id: adder

  required property string agentId
  required property string agentName
  property color foreground: Commons.Color.foreground
  property color urgent: Commons.Color.urgent
  readonly property color dim: Qt.rgba(foreground.r, foreground.g, foreground.b, 0.6)
  property string fontFamily: Style.font.family

  property bool open: false
  property var offered: null
  property string query: ""
  property bool showAll: false
  property string note: ""
  // The last one added, for the line that offers Undo: { name, op }.
  property var last: null
  readonly property bool busy: adding.running || undoing.running
  readonly property int firstFew: 8

  readonly property var matching: {
    var q = query.trim().toLowerCase()
    return ((offered || {}).skills || []).filter(function(x) {
      return q === "" || (x.name + " " + x.description).toLowerCase().indexOf(q) >= 0
    })
  }
  readonly property var shown: showAll ? matching : matching.slice(0, firstFew)

  // The agent's skills changed: the page reads its catalog again.
  signal changed()

  spacing: Style.space(8)
  onAgentIdChanged: { open = false; offered = null; query = ""; showAll = false; note = unsaid[agentId] || ""; last = null; delete unsaid[agentId] }
  // What went wrong for an agent that was left before it did: said on coming
  // back to it.
  readonly property var unsaid: ({})
  function failed(agent, why) {
    if (agent === agentId) note = why
    else unsaid[agent] = why
  }

  function lastLine(text) { return String(text).trim().split("\n").pop().replace(/^agentvoice skills: /, "") }
  function load() {
    if (lister.running) return
    lister.forAgent = agentId
    lister.command = ["agentvoice", "skills", "addable", agentId, "--json"]
    lister.running = true
  }
  function toggle() {
    open = !open
    note = ""
    if (open) load()
  }
  function add(skill) {
    if (busy || skill.blocked !== "") return
    note = ""
    last = null
    adding.skill = skill.name
    adding.forAgent = agentId
    adding.command = skill.via === "import"
                     ? ["agentvoice", "skills", "import", skill.source, agentId]
                     : ["agentvoice", "skills", "copy", skill.source, skill.name, agentId]
    adding.running = true
  }
  function undo() {
    if (busy || last === null || last.op === "") return
    note = ""
    undoing.command = ["agentvoice", "skills", "undo", last.op]
    undoing.forAgent = agentId
    undoing.running = true
  }

  Process {
    id: lister
    property string forAgent: ""
    stdout: StdioCollector { id: listOut }
    stderr: StdioCollector { id: listErr }
    // A command that never started emits no exit.
    property bool began: false
    onStarted: began = true
    onRunningChanged: {
      if (running) began = false
      else if (!began && forAgent === adder.agentId) adder.note = "The list could not be read: the agentvoice command could not be run."
    }
    onExited: function(code) {
      if (lister.forAgent !== adder.agentId) { if (adder.open) adder.load(); return }
      var d = null
      try { d = JSON.parse(String(listOut.text)) } catch (e) { }
      if (code === 0 && d && Array.isArray(d.skills)) { adder.offered = d; return }
      adder.note = "The list could not be read: " + (adder.lastLine(listErr.text) || "agentvoice said nothing.")
    }
  }
  Process {
    id: adding
    property string skill: ""
    property string forAgent: ""
    stdout: StdioCollector { id: addOut }
    stderr: StdioCollector { id: addErr }
    property bool began: false
    onStarted: began = true
    onRunningChanged: {
      if (running) began = false
      else if (!began) adder.failed(forAgent, skill + " was not added: the agentvoice command could not be run.")
    }
    onExited: function(code) {
      if (code === 0) {
        var d = {}
        try { d = JSON.parse(String(addOut.text)) || {} } catch (e) { }
        if (adding.forAgent === adder.agentId) adder.last = { name: adding.skill, op: String(d.op || "") }
      } else adder.failed(adding.forAgent, adding.skill + " was not added: " +
                                           (adder.lastLine(addErr.text) || "agentvoice said nothing."))
      adder.changed()
      if (adder.open) adder.load()
    }
  }
  Process {
    id: undoing
    property string forAgent: ""
    stderr: StdioCollector { id: undoErr }
    property bool began: false
    onStarted: began = true
    onRunningChanged: {
      if (running) began = false
      else if (!began) adder.failed(forAgent, "Not undone: the agentvoice command could not be run.")
    }
    onExited: function(code) {
      if (code !== 0) adder.failed(undoing.forAgent, "Not undone: " + (adder.lastLine(undoErr.text) || "agentvoice said nothing."))
      else if (undoing.forAgent === adder.agentId) adder.last = null
      adder.changed()
      if (adder.open) adder.load()
    }
  }

  ActionButton {
    objectName: "addSkill"
    text: adder.open ? "Close" : "Add a skill"
    iconText: adder.open ? "" : "\u{f0415}"
    bordered: true
    focusable: true
    foreground: adder.foreground
    fontFamily: adder.fontFamily
    onClicked: adder.toggle()
  }

  // What was just done, with the way back. A Flow, so a long name wraps
  // Undo under the words.
  Flow {
    objectName: "skillAdded"
    width: parent.width
    visible: adder.last !== null
    spacing: Style.space(12)
    Text {
      width: Math.min(implicitWidth, parent.width)
      wrapMode: Text.WordWrap
      textFormat: Text.PlainText
      text: adder.last ? "Added " + adder.last.name + " to " + adder.agentName + ", from its next message." : ""
      color: adder.foreground
      font.family: adder.fontFamily
      font.pixelSize: Style.font.body
    }
    ActionButton {
      text: "Undo"
      visible: adder.last !== null && adder.last.op !== ""
      bordered: true
      focusable: true
      enabled: !adder.busy
      foreground: adder.foreground
      fontFamily: adder.fontFamily
      fontSize: Style.font.caption
      onClicked: adder.undo()
    }
  }
  Text {
    width: parent.width
    visible: adder.note !== ""
    wrapMode: Text.WordWrap
    textFormat: Text.PlainText
    text: adder.note
    color: adder.urgent
    font.family: adder.fontFamily
    font.pixelSize: Style.font.caption
  }

  Column {
    objectName: "skillPicker"
    width: parent.width
    visible: adder.open
    spacing: Style.space(10)

    SearchField {
      width: parent.width
      visible: adder.offered !== null && (adder.offered.skills || []).length > 0
      placeholder: "Search the skills on this machine"
      foreground: adder.foreground
      fontFamily: adder.fontFamily
      onSearched: function(t) { adder.query = t; adder.showAll = false }
    }
    Text {
      width: parent.width
      visible: adder.shown.length === 0 && adder.note === ""
      wrapMode: Text.WordWrap
      textFormat: Text.PlainText
      text: adder.offered === null ? "Looking for skills…"
            : adder.query.trim() !== "" ? "No skill matches “" + adder.query.trim() + "”."
            : adder.agentName + " already has every skill found on this machine."
      color: adder.dim
      font.family: adder.fontFamily
      font.pixelSize: Style.font.caption
    }
    Repeater {
      model: adder.shown
      Item {
        id: row
        required property var modelData
        width: parent.width
        height: Math.max(words.implicitHeight, addButton.implicitHeight)
        Column {
          id: words
          anchors.left: parent.left
          anchors.right: addButton.left
          anchors.rightMargin: Style.space(12)
          spacing: Style.space(2)
          Text {
            width: parent.width
            elide: Text.ElideRight
            textFormat: Text.PlainText
            text: row.modelData.name
            color: row.modelData.blocked !== "" ? adder.dim : adder.foreground
            font.family: adder.fontFamily
            font.pixelSize: Style.font.body
            font.bold: true
          }
          Text {
            width: parent.width
            wrapMode: Text.WordWrap
            maximumLineCount: 2
            elide: Text.ElideRight
            textFormat: Text.PlainText
            text: row.modelData.blocked !== "" ? "Cannot be added: " + row.modelData.blocked
                  : (row.modelData.description || "No description.")
            color: adder.dim
            font.family: adder.fontFamily
            font.pixelSize: Style.font.caption
          }
          Text {
            width: parent.width
            elide: Text.ElideRight
            textFormat: Text.PlainText
            text: "From " + row.modelData.where
            color: adder.dim
            font.family: adder.fontFamily
            font.pixelSize: Style.font.caption
          }
        }
        ActionButton {
          id: addButton
          anchors.right: parent.right
          anchors.top: parent.top
          visible: row.modelData.blocked === ""
          enabled: !adder.busy
          text: "Add"
          accessibleName: "Add " + row.modelData.name
          bordered: true
          focusable: true
          foreground: adder.foreground
          fontFamily: adder.fontFamily
          fontSize: Style.font.caption
          onClicked: adder.add(row.modelData)
        }
      }
    }
    ActionButton {
      visible: adder.matching.length > adder.shown.length
      text: "Show all " + adder.matching.length
      focusable: true
      foreground: adder.foreground
      fontFamily: adder.fontFamily
      fontSize: Style.font.caption
      onClicked: adder.showAll = true
    }
  }
}
