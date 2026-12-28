import QtQuick
import qs.Commons
import qs.Commons as Commons
import qs.Ui
import ".."
import "../ui"

// Notes (one agent, on the Agents page): its own notes folder, and whether
// it may write notes at all.
Column {
  id: page

  required property var s
  // The chosen agent (AgentContext.qml), read only.
  required property var a
  // On screen now. Every read and timer here waits for it.
  property bool active: false

  width: parent ? parent.width : 0
  spacing: Style.space(12)

  readonly property string target: a.agentId
  readonly property string name: a.label
  readonly property bool reserved: a.reserved
  readonly property string program: a.program
  // Nothing is read until the tab has been opened once.
  property bool seen: false

  onActiveChanged: wake()
  Component.onCompleted: { loadCatalog(); wake() }
  function wake() {
    if (!active) return
    seen = true
    if (catalogWaits) loadCatalog()
  }
  readonly property int index: a.index
  onTargetChanged: { catalog = null; catalogError = ""; loadCatalog() }

  // --- whether it may write them --------------------------------------------------
  function write(field, value) {
    if (field !== "notesWrite") return
    if (a.isMain) { s.put("mainNotesWrite", value); return }
    // "allow" is the default, so it is left out.
    if (a.index >= 0) s.updateAgent(a.index, "notesWrite", value === "allow" ? undefined : "deny")
  }
  // The programs that take Agent Voice's notes tools: agentfs.NOTES_PROGRAMS.
  readonly property var notesPrograms: ["claude", "codex"]
  readonly property bool notesDenied: a.notesWrite !== "allow"
  readonly property string notesWhyNot: {
    if (program === "endpoint") return "An endpoint runs nothing on this machine, so it has no notes tools."
    if (program === "") return "No program is chosen for it."
    if (notesPrograms.indexOf(program) < 0) return "Notes need Claude Code or Codex."
    return ""
  }

  // What `agents catalog` says of its notes: whether its program takes the
  // notes tools at all, and what a write asks at its level.
  property var catalog: null
  readonly property var notes: catalog && catalog.agent === target && catalog.notes ? catalog.notes : null
  property bool catalogWaits: false
  function loadCatalog() {
    if (page.reserved) { catalog = null; return }
    if (!page.active) { catalogWaits = true; return }
    catalogWaits = false
    if (cataloger.running) { catalogDelay.restart(); return }
    cataloger.tag = page.target
    cataloger.command = ["agentvoice", "agents", "catalog", page.target, "--json"]
    cataloger.start()
  }
  Timer { id: catalogDelay; interval: 250; onTriggered: page.loadCatalog() }
  readonly property string catalogWatch: program + a.level + a.notesWrite + a.watch + JSON.stringify(a.info)
  onCatalogWatchChanged: catalogDelay.restart()
  // It reads shell.json from disk, which the store writes after the page
  // already shows a change: read again once a save has landed.
  Connections {
    target: page.s.store
    function onSaved(key) { catalogDelay.restart() }
  }
  // "" or why the line under the switch is missing.
  property string catalogError: ""
  NoteRun {
    id: cataloger
    onEnded: function(out, err) {
      if (tag !== page.target) return
      var d = null
      try { d = JSON.parse(out) } catch (e) { d = null }
      page.catalog = d !== null && Array.isArray(d.tools) ? d : null
      page.catalogError = page.catalog !== null ? "" : err !== "" ? err.split("\n").pop()
                          : "the agentvoice command gave no answer"
    }
  }

  Text {
    width: parent.width
    visible: page.reserved
    text: "Agent Voice keeps the id " + page.target + " for itself, so this agent has no notes. Give it another id."
    textFormat: Text.PlainText
    wrapMode: Text.WordWrap
    color: page.s.urgent
    font.family: page.s.fontFamily
    font.pixelSize: Style.font.bodySmall
  }
  NotesPanel {
    objectName: "agentNotes"
    width: parent.width
    visible: !page.reserved
    active: page.active && !page.reserved
    target: page.seen ? page.a.folderTarget : ""
    owner: page.name
    whyNot: page.notes ? page.notes.why_not : ""
    foreground: page.s.foreground
    fontFamily: page.s.fontFamily
    onWhoReads: function(home, name) {
      page.s.noteLink = { home: home, name: name }
      page.s.goTo("communal", "", "notes")
    }
    onEveryNote: page.s.goTo("communal", "", "notes")
  }

  HeldLine {
    id: waiting
    s: page.s
    who: page.target
    kinds: ["notesWrite"]
  }
  // A switch, on or off, with the reason where there is nothing to switch.
  ToggleRow {
    objectName: "agent-notesWrite"
    width: parent.width
    label: page.name + " may write notes"
    disabledReason: page.notesWhyNot
    hint: waiting.first(["field:" + page.target + ":notesWrite"], page.notesDenied
          ? "Off: " + page.name + " can still read all of these, but cannot change them or add new ones. " +
            "Held by the notes tools at every level."
          : "On: it reads and writes the notes above. At “ask first” it asks before each write.", true)
    changed: page.notesDenied
    checked: page.notesWhyNot === "" && !page.notesDenied
    foreground: page.s.foreground
    fontFamily: page.s.fontFamily
    onToggled: page.write("notesWrite", page.notesDenied ? "allow" : "deny")
    onReset: page.write("notesWrite", "allow")
  }
  Text {
    width: parent.width
    visible: !page.reserved && page.catalogError !== ""
    wrapMode: Text.WordWrap
    textFormat: Text.PlainText
    text: "What it is asked before a write could not be read: " + page.catalogError
    color: page.s.urgent
    font.family: page.s.fontFamily
    font.pixelSize: Style.font.caption
  }
  Text {
    width: parent.width
    visible: page.notes !== null && page.notes.can === true
    wrapMode: Text.WordWrap
    textFormat: Text.PlainText
    text: page.notes ? (page.notes.write === "allow" ? page.name + " may write notes. " : page.name + " may only read notes. ") +
                       page.notes.asks
                     : ""
    color: page.s.dim
    font.family: page.s.fontFamily
    font.pixelSize: Style.font.caption
  }
}
