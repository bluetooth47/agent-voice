import QtQuick
import Quickshell.Io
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
  onIndexChanged: notesChoice.holding = false      // another entry of the same id
  onTargetChanged: { catalog = null; notesChoice.holding = false; loadCatalog() }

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
    cataloger.forTarget = page.target
    cataloger.command = ["agentvoice", "agents", "catalog", page.target, "--json"]
    cataloger.running = true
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
  Process {
    id: cataloger
    property string forTarget: ""
    stdout: StdioCollector {
      onStreamFinished: {
        if (cataloger.forTarget !== page.target) return
        var d
        try { d = JSON.parse(String(text)) } catch (e) { return }
        if (d && Array.isArray(d.tools)) page.catalog = d
      }
    }
  }

  NotesPanel {
    width: parent.width
    visible: !page.reserved
    active: page.active && !page.reserved
    target: page.seen ? page.a.folderTarget : ""
    owner: page.name
    whyNot: page.notes ? page.notes.why_not : ""
    foreground: page.s.foreground
    fontFamily: page.s.fontFamily
    // Phase M13: a card in another lane opens on its owner's own Notes.
    onOpenElsewhere: function(id) {
      if (id === "communal") page.s.goTo("communal", "", "notes")
      else page.s.goTo("agents", id, "notes")
    }
  }

  SettingRow {
    objectName: "agent-notesWrite"
    width: parent.width
    stacked: page.notesWhyNot === ""
    label: "Notes"
    hint: page.notesWhyNot !== "" ? page.notesWhyNot
          : page.notesDenied
            ? "Reads its own and the communal notes, and cannot write them. Held by the notes tools at every level."
            : "Reads and writes its own and the communal notes. At “ask first” it asks before each write."
    changed: page.notesWhyNot === "" && page.notesDenied
    foreground: page.s.foreground
    fontFamily: page.s.fontFamily
    onReset: page.write("notesWrite", "allow")
    SegmentedChoice {
      id: notesChoice
      width: parent.width
      wrap: true
      visible: page.notesWhyNot === ""
      options: [
        { value: "allow", label: "May write" },
        { value: "deny", label: "Read only" }
      ]
      value: page.notesDenied ? "deny" : "allow"
      foreground: page.s.foreground
      fontFamily: page.s.fontFamily
      onCommitted: function(v) { if (v !== (page.notesDenied ? "deny" : "allow")) page.write("notesWrite", v) }
    }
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
