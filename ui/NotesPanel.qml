import QtQuick
import Quickshell.Io
import qs.Commons
import qs.Commons as Commons
import qs.Ui

// One agent's notes, on its Notes tab: the ones it alone reads and the ones
// shared with it, never another agent's private ones except inside "Share an
// existing note". Everything here changes this agent only: give it a note,
// take one away (both with Undo), write one, lock one that is only its own.
// Changing several agents at once is Communal's grid (ui/NoteGrid.qml).
//
// Which notes these are is read from `agentvoice notes lanes`, never worked
// out from a choice made here: after every change the screen shows what the
// daemon says, and a refused one says why (ui/NoteMover.qml).
//
//   NotesPanel {
//     target: "sora"             // "main" or an agent's id
//     owner: "Sora"
//     whyNot: ""                 // why its program cannot use them, or ""
//   }
Column {
  id: np

  property string target: ""
  property string owner: ""
  property string whyNot: ""
  property bool active: false
  property color foreground: Commons.Color.foreground
  property color dim: Qt.rgba(foreground.r, foreground.g, foreground.b, 0.6)
  property string fontFamily: Style.font.family

  property bool sharing: false
  property bool more: false
  property bool combining: false
  // Names picked for Combine, in the order picked: the first is kept.
  property var picked: []
  property bool copying: false
  property bool showGone: false
  property bool showFiles: false
  property string actionNote: ""

  signal whoReads(string home, string name)
  signal everyNote()

  width: parent ? parent.width : 0
  spacing: Style.space(10)

  readonly property var me: {
    var all = reading.agents
    for (var i = 0; i < all.length; i++) if (all[i].id === target) return all[i]
    return null
  }
  // "" or why nothing can be shared with it here.
  readonly property string noFolder: me !== null && me.kind === "voice" && me.folder === false
                                     ? owner + " has no folder yet, so nothing can be shared with it until it does."
                                     : ""
  readonly property var visibleNotes: reading.notes.filter(function(n) {
    return n.home === np.target || reading.reads(n, np.target)
  })
  readonly property var mine: visibleNotes.filter(function(n) {
    return n.readers === null ? n.home === np.target : reading.onlyReader(n, np.target)
  })
  readonly property var shared: visibleNotes.filter(function(n) { return np.mine.indexOf(n) < 0 })
  readonly property var others: reading.notes.filter(function(n) {
    return np.visibleNotes.indexOf(n) < 0
  })
  readonly property var goneList: {
    var out = []
    var own = reading.own && Array.isArray(reading.own.gone) ? reading.own.gone : []
    var com = reading.shared && Array.isArray(reading.shared.gone) ? reading.shared.gone : []
    own.forEach(function(g) { out.push({ home: np.target, g: g }) })
    // A shared one only when it was this agent's alone: putting back another
    // would change what others read.
    com.forEach(function(g) { if (reading.onlyReader(g, np.target)) out.push({ home: "communal", g: g }) })
    return out
  }
  readonly property var otherFiles: reading.own && Array.isArray(reading.own.files) ? reading.own.files : []
  // Records that cannot be read, said plainly: what is closed stays closed.
  readonly property string problems: {
    var out = []
    var a = reading.lane(np.target), c = reading.lane("communal")
    if (a !== null && a.problem) out.push(String(a.problem))
    if (c !== null && c.problem) out.push(String(c.problem))
    return out.join(" ")
  }
  readonly property var keptDrafts: {
    var open = editor.isOpen ? editor.key() : ""
    return editor.drafts().filter(function(d) {
      if ((d.creating ? "new:" + d.home : d.home + "/" + d.name) === open) return false
      if (d.home === np.target || d.via === np.target) return true
      var n = d.creating ? null : reading.find(d.home, d.name)
      return n !== null && reading.reads(n, np.target)
    })
  }

  // Text kept for a note this agent no longer reads is not opened here.
  function withheld(d) {
    if (d.creating || reading.got === null) return false
    var mine = function(n) { return n.home === np.target || reading.reads(n, np.target) }
    var n = reading.find(d.home, d.name)
    if (n !== null) return !mine(n)
    // Not there any more: a note of that name this agent does not read may be
    // where it went.
    var same = editor.namesakes(d.name)
    if (same.some(mine)) return false
    return same.length > 0 || d.home !== np.target
  }
  function sharingWords(n) {
    if (n.readers === "all") return "Every agent has this"
    if (!reading.isList(n.readers) || reading.onlyReader(n, np.target)) return ""
    return "Also " + reading.join(reading.ids(n.readers).filter(function(i) { return i !== np.target })
                                  .map(function(i) { return reading.name(i) }))
  }
  function warningOf(n) {
    var out = []
    if (n.problem) out.push(String(n.problem))
    if (n.readers === null) out.push("Closed: no agent reads it.")
    if (n.tainted) out.push("May contain text from web pages")
    if (n.locked) out.push("Locked")
    return out.join(" · ")
  }
  function openNote(home, name) {
    actionNote = ""
    editor.openNote(home, name)
  }
  function startNew() { actionNote = ""; editor.startNew(np.target) }
  // A change to the note in the box waits for what was typed in it.
  function ready(n) {
    if (editor.isOpen && editor.noteHome === n.home && editor.noteName === n.name) {
      if (editor.holding || editor.saving) {
        mover.note = "Save " + n.name + ", or discard what you typed in it, first."
        return false
      }
    }
    return true
  }
  function give(n) {
    if (ready(n)) mover.change(n, "add", [np.target], np.owner + " can now read " + n.name + ".")
  }
  function takeAway(n) {
    if (ready(n)) mover.change(n, "remove", [np.target],
                               np.owner + " can no longer read " + n.name + ". The others keep it.")
  }
  function copyFor(id) {
    var n = editor.entry
    if (n === null || !ready(n)) return
    mover.makeCopy(n, id)
    copying = false
  }
  function pickable(n) {
    if (!reading.onlyReader(n, np.target) || n.problem) return false
    if (picked.length === 0) return true
    var first = reading.find(pickedHome, picked[0])
    return first === null || n.home === first.home
  }
  property string pickedHome: ""
  function togglePick(n) {
    var c = picked.slice()
    var i = c.indexOf(n.name)
    if (i >= 0 && n.home === pickedHome) c.splice(i, 1)
    else if (i < 0) { if (c.length === 0) pickedHome = n.home; c.push(n.name) }
    picked = c
  }
  function askCombine() {
    var parts = []
    picked.forEach(function(name) {
      var n = reading.find(pickedHome, name)
      if (n !== null) parts.push(n)
    })
    if (parts.some(function(n) { return !np.ready(n) })) return
    mover.askCombine(parts)
  }
  function restoreGone(row) {
    if (goneRestorer.running) return
    actionNote = ""
    var args = ["agentvoice", "agents", "notes", row.home, "restore", row.g.name, row.g.latest, "--json"]
    var was = reading.readersArg(row.g.readers)
    if (was !== "") args = args.concat(["--was", was])
    goneRestorer.tag = target
    goneRestorer.command = args
    goneRestorer.start()
  }
  function openFolder() {
    if (folderer.running) return
    folderer.tag = np.target
    folderer.command = ["agentvoice", "agents", "notes", np.target, "folder"]
    folderer.start()
  }
  function openFile(name) {
    if (!reading.own) return
    opener.command = ["xdg-open", reading.own.folder + "/" + name]
    opener.running = true
  }
  onTargetChanged: {
    // What was typed for the last agent's note is saved or kept, never moved.
    editor.leave()
    mover.clear()
    sharing = false; more = false; combining = false; picked = []; copying = false
    showGone = false; showFiles = false; actionNote = ""
  }
  NoteReading {
    id: reading
    home: np.target
    active: np.active && np.target !== ""
    // Later, not here: what is read out of `got` is not yet the new reading.
    onGotChanged: Qt.callLater(function() { editor.rehome(); editor.sync() })
    onAppliedChanged: Qt.callLater(editor.sync)
  }

  function why(err) { return err !== "" ? reading.err(err) : "the agentvoice command could not be run." }
  NoteRun {
    id: goneRestorer
    onEnded: function(out, err) {
      reading.refresh()
      if (tag !== np.target) return
      var d = null
      try { d = JSON.parse(out) } catch (e) { d = null }
      if (d !== null && typeof d.rev === "number") np.actionNote = "Put back: " + d.name + "."
      else if (err.indexOf("conflict:") === 0) np.actionNote = "Not put back: the notes changed since they were read. Try again."
      else np.actionNote = "Not put back: " + (d !== null && d.error ? String(d.error.message) : np.why(err))
    }
  }
  NoteRun {
    id: folderer
    onEnded: function(out, err) {
      if (tag !== np.target) return
      if (out === "") { np.actionNote = "Folder not opened: " + np.why(err); return }
      opener.command = ["xdg-open", out]
      opener.running = true
    }
  }
  Process { id: opener }

  // --- what it draws --------------------------------------------------------------
  Card {
    width: parent.width
    title: "What " + np.owner + " can look up"
    foreground: np.foreground
    fontFamily: np.fontFamily

    Text {
      width: parent.width
      text: "Notes " + np.owner + " keeps, and notes you share with it. Sharing or taking away here changes " +
            np.owner + " only."
      textFormat: Text.PlainText
      wrapMode: Text.WordWrap
      color: np.dim
      font.family: np.fontFamily
      font.pixelSize: Style.font.caption
    }
    Text {
      width: parent.width
      visible: np.whyNot !== ""
      text: np.whyNot + " " + np.owner + " cannot read or write these; you still can, here."
      textFormat: Text.PlainText
      wrapMode: Text.WordWrap
      color: Commons.Color.urgent
      font.family: np.fontFamily
      font.pixelSize: Style.font.bodySmall
    }
    Text {
      width: parent.width
      visible: text !== ""
      text: reading.error !== "" ? "Could not read the notes: " + reading.error
            : np.problems !== "" ? np.problems : np.noFolder
      textFormat: Text.PlainText
      wrapMode: Text.WordWrap
      color: Commons.Color.urgent
      font.family: np.fontFamily
      font.pixelSize: Style.font.bodySmall
    }
    Flow {
      width: parent.width
      spacing: Style.space(8)
      ActionButton {
        text: np.sharing ? "Close the list" : "Share an existing note with " + np.owner
        bordered: true
        foreground: np.foreground
        fontFamily: np.fontFamily
        onClicked: np.sharing = !np.sharing
      }
      ActionButton {
        text: "New note"
        iconText: "\u{f0415}"
        bordered: true
        foreground: Commons.Color.accent
        fontFamily: np.fontFamily
        onClicked: np.startNew()
      }
    }
    NoteMover {
      id: mover
      width: parent.width
      reading: reading
      scope: np.target
      foreground: np.foreground
      fontFamily: np.fontFamily
      onChanged: reading.refresh()
      onDone: function(d) {
        if (d.action !== "copy" && editor.noteName === d.name &&
            (editor.noteHome === d.from || editor.noteHome === d.home)) {
          var lost = d.readers !== "all" && d.readers !== undefined && d.readers.indexOf(np.target) < 0
          if (lost) editor.withdraw(d.home)
          else editor.follow(d.home, d.rev)
        }
      }
      onCombined: function(home, into) {
        np.combining = false; np.picked = []
        if (editor.noteHome === home && editor.noteName === into) editor.read()
      }
    }
    Repeater {
      model: np.keptDrafts
      Flow {
        required property var modelData
        width: parent.width
        spacing: Style.space(8)
        Text {
          width: Math.min(implicitWidth, parent.width)
          text: "Text you typed for " + (modelData.creating ? "a new note" : modelData.name) + " is not saved." +
                (np.withheld(modelData) ? " " + np.owner + " does not read that note, so it is kept on the " +
                                          "Communal page's Notes tab." : "")
          textFormat: Text.PlainText
          wrapMode: Text.WordWrap
          color: Commons.Color.urgent
          font.family: np.fontFamily
          font.pixelSize: Style.font.bodySmall
        }
        ActionButton {
          text: np.withheld(modelData) ? "Go to it there" : "Open it"
          bordered: true
          foreground: np.foreground
          fontFamily: np.fontFamily
          onClicked: {
            if (np.withheld(modelData)) {
              var home = modelData.home, name = modelData.name
              if (editor.mayLeave(function() { np.whoReads(home, name) })) np.whoReads(home, name)
            }
            else if (modelData.creating) editor.startNew(modelData.home)
            else editor.openNote(modelData.home, modelData.name)
          }
        }
      }
    }

    // Notes it does not have, for Share: the one place another agent's own
    // notes are named here.
    Column {
      width: parent.width
      spacing: Style.space(6)
      visible: np.sharing
      Text {
        width: parent.width
        text: "Notes " + np.owner + " does not have"
        textFormat: Text.PlainText
        color: np.foreground
        font.family: np.fontFamily
        font.pixelSize: Style.font.bodySmall
        font.bold: true
      }
      Text {
        width: parent.width
        visible: np.others.length === 0 && reading.got !== null
        text: np.owner + " already has every note."
        textFormat: Text.PlainText
        color: np.dim
        font.family: np.fontFamily
        font.pixelSize: Style.font.caption
      }
      Repeater {
        model: np.sharing ? np.others : []
        Flow {
          required property var modelData
          width: parent.width
          spacing: Style.space(8)
          Text {
            width: parent.width >= Style.space(420) ? parent.width - giveButton.width - Style.space(8) : parent.width
            text: modelData.name + (modelData.first_line ? " · " + modelData.first_line : "") + "\nRead by " +
                  reading.who(modelData.readers) +
                  (modelData.home !== "communal" ? ", who keeps it" : "") +
                  (modelData.problem ? " · " + modelData.problem : "")
            textFormat: Text.PlainText
            wrapMode: Text.Wrap
            color: np.foreground
            font.family: np.fontFamily
            font.pixelSize: Style.font.bodySmall
          }
          ActionButton {
            id: giveButton
            text: "Give to " + np.owner
            accessibleName: "Give " + modelData.name + " to " + np.owner
            tooltipText: np.noFolder !== "" ? np.noFolder : modelData.readers === null
                         ? "Closed: who reads it cannot be read" : ""
            bordered: true
            enabled: np.noFolder === "" && modelData.readers !== null && !mover.busy
            foreground: np.foreground
            fontFamily: np.fontFamily
            onClicked: np.give(modelData)
          }
        }
      }
    }

    // The list and the open note, side by side where there is room.
    Flow {
      id: split
      width: parent.width
      spacing: Style.space(12)
      readonly property bool wide: width >= Style.space(560)
      readonly property real listWidth: wide ? Math.round(width * 0.34) : width

      Column {
        width: split.listWidth
        spacing: Style.space(6)
        Text {
          width: parent.width
          visible: reading.got === null && reading.error === ""
          text: "Reading…"
          textFormat: Text.PlainText
          color: np.dim
          font.family: np.fontFamily
          font.pixelSize: Style.font.bodySmall
        }
        Repeater {
          model: [{ title: "Only " + np.owner, notes: np.mine, empty: "None yet." },
                  { title: "Shared with " + np.owner, notes: np.shared, empty: "None." }]
          Column {
            required property var modelData
            width: parent.width
            spacing: Style.space(6)
            visible: reading.got !== null
            Text {
              width: parent.width
              text: modelData.title
              textFormat: Text.PlainText
              elide: Text.ElideRight
              color: np.dim
              font.family: np.fontFamily
              font.pixelSize: Style.font.caption
              font.bold: true
            }
            Text {
              width: parent.width
              visible: modelData.notes.length === 0
              text: modelData.empty
              textFormat: Text.PlainText
              color: np.dim
              font.family: np.fontFamily
              font.pixelSize: Style.font.caption
            }
            Repeater {
              model: modelData.notes
              NoteRow {
                id: noteRow
                required property var modelData
                width: parent.width
                name: modelData.name
                firstLine: modelData.first_line || ""
                sharing: np.sharingWords(modelData)
                warning: np.warningOf(modelData)
                current: editor.noteHome === modelData.home && editor.noteName === modelData.name
                foreground: np.foreground
                fontFamily: np.fontFamily
                onOpened: np.openNote(modelData.home, modelData.name)
                ActionButton {
                  visible: !reading.onlyReader(noteRow.modelData, np.target) && noteRow.modelData.readers !== null
                  text: "Take away"
                  accessibleName: "Take " + noteRow.name + " away from " + np.owner
                  tooltipText: np.owner + " stops reading it. The others keep it."
                  enabled: !mover.busy
                  bordered: true
                  fontSize: Style.font.caption
                  foreground: np.foreground
                  fontFamily: np.fontFamily
                  onClicked: np.takeAway(noteRow.modelData)
                }
                ActionButton {
                  visible: np.combining && np.pickable(noteRow.modelData)
                  readonly property int at: noteRow.modelData.home === np.pickedHome ? np.picked.indexOf(noteRow.name) : -1
                  text: at === 0 ? "Kept ✓" : at > 0 ? "Picked ✓" : "Pick"
                  accessibleName: text + " " + noteRow.name + " for combining"
                  bordered: at >= 0
                  fontSize: Style.font.caption
                  foreground: np.foreground
                  fontFamily: np.fontFamily
                  onClicked: np.togglePick(noteRow.modelData)
                }
              }
            }
          }
        }
      }
      Column {
        width: split.wide ? split.width - split.listWidth - split.spacing : split.width
        spacing: Style.space(6)
        Text {
          width: parent.width
          visible: !editor.isOpen && reading.got !== null
          text: np.visibleNotes.length === 0
                ? np.owner + " has no notes yet. Start one with New note, or give it one that exists."
                : "Choose a note to read or change it."
          textFormat: Text.PlainText
          wrapMode: Text.WordWrap
          color: np.dim
          font.family: np.fontFamily
          font.pixelSize: Style.font.bodySmall
        }
        Text {
          width: parent.width
          visible: editor.entry !== null && !reading.onlyReader(editor.entry, np.target)
          text: "Others read this note too: saving changes it for them."
          textFormat: Text.PlainText
          wrapMode: Text.WordWrap
          color: Commons.Color.accent
          font.family: np.fontFamily
          font.pixelSize: Style.font.caption
        }
        NoteEditor {
          paused: mover.busy
          id: editor
          width: parent.width
          reading: reading
          lockable: entry !== null && reading.onlyReader(entry, np.target)
          showWhoLink: true
          newHome: np.target
          reader: np.target
          newHint: "Only " + np.owner + " will read it."
          taken: function(name) {
            return np.visibleNotes.some(function(n) { return n.name === name })
                   ? np.owner + " already has a note called " + name + "." : ""
          }
          foreground: np.foreground
          fontFamily: np.fontFamily
          onChanged: reading.refresh()
          onGone: function(message) { np.actionNote = message }
          onWhoReads: function(home, name) { np.whoReads(home, name) }
        }
      }
    }
    Text {
      width: parent.width
      visible: np.actionNote !== ""
      text: np.actionNote
      textFormat: Text.PlainText
      wrapMode: Text.WordWrap
      color: Commons.Color.urgent
      font.family: np.fontFamily
      font.pixelSize: Style.font.bodySmall
    }

    Flow {
      width: parent.width
      spacing: Style.space(10)
      ActionButton {
        text: (np.more ? "▾ " : "▸ ") + "More"
        accessibleName: np.more ? "Hide more about notes" : "More about notes"
        foreground: np.foreground
        fontFamily: np.fontFamily
        onClicked: np.more = !np.more
      }
      TextLink {
        text: "See every note and who gets it ›"
        foreground: np.foreground
        font.family: np.fontFamily
        onActivated: if (editor.mayLeave(function() { np.everyNote() })) np.everyNote()
      }
    }
    Column {
      width: parent.width
      spacing: Style.space(6)
      visible: np.more
      Flow {
        width: parent.width
        spacing: Style.space(8)
        ActionButton {
          text: np.combining ? "Stop combining" : "Combine notes…"
          tooltipText: "Merge several of " + np.owner + "'s own notes into one"
          bordered: true
          enabled: np.combining || np.mine.length >= 2
          foreground: np.foreground
          fontFamily: np.fontFamily
          onClicked: { np.combining = !np.combining; np.picked = [] }
        }
        ActionButton {
          text: "Make a copy for…"
          tooltipText: editor.entry === null ? "Open a note first"
                       : "A second note of " + editor.noteName + " for another agent, with its history"
          bordered: true
          enabled: editor.entry !== null
          foreground: np.foreground
          fontFamily: np.fontFamily
          onClicked: np.copying = !np.copying
        }
        ActionButton {
          text: "Earlier notes (" + np.goneList.length + ")"
          bordered: true
          enabled: np.goneList.length > 0
          foreground: np.foreground
          fontFamily: np.fontFamily
          onClicked: np.showGone = !np.showGone
        }
        ActionButton {
          text: "Other files (" + np.otherFiles.length + ")"
          bordered: true
          enabled: np.otherFiles.length > 0
          foreground: np.foreground
          fontFamily: np.fontFamily
          onClicked: np.showFiles = !np.showFiles
        }
        ActionButton {
          text: "Open folder"
          bordered: true
          foreground: np.foreground
          fontFamily: np.fontFamily
          onClicked: np.openFolder()
        }
      }
      Text {
        width: parent.width
        visible: editor.entry === null
        text: "To copy a note, open it first."
        textFormat: Text.PlainText
        wrapMode: Text.WordWrap
        color: np.dim
        font.family: np.fontFamily
        font.pixelSize: Style.font.caption
      }
      Text {
        width: parent.width
        visible: np.combining
        text: np.picked.length === 0
              ? "Pick the notes to combine. The first you pick is kept; the others are added under it, each with its name as a heading."
              : "Kept: " + np.picked[0] + (np.picked.length > 1 ? ". Added under it: " + np.picked.slice(1).join(", ") + "."
                                                                 : ". Pick at least one more.")
        textFormat: Text.PlainText
        wrapMode: Text.WordWrap
        color: np.dim
        font.family: np.fontFamily
        font.pixelSize: Style.font.caption
      }
      ActionButton {
        visible: np.combining
        text: "Combine " + np.picked.length + " notes…"
        bordered: true
        enabled: np.picked.length >= 2 && !mover.busy
        foreground: np.foreground
        fontFamily: np.fontFamily
        onClicked: np.askCombine()
      }
      Flow {
        width: parent.width
        spacing: Style.space(8)
        visible: np.copying && editor.entry !== null
        Text {
          text: "Copy " + editor.noteName + " for"
          textFormat: Text.PlainText
          color: np.foreground
          font.family: np.fontFamily
          font.pixelSize: Style.font.bodySmall
        }
        Repeater {
          model: np.copying ? reading.agents.filter(function(a) { return a.id !== np.target }) : []
          ActionButton {
            required property var modelData
            text: modelData.label
            accessibleName: "Copy " + editor.noteName + " to " + modelData.label
            bordered: true
            enabled: !mover.busy && modelData.folder !== false
            foreground: np.foreground
            fontFamily: np.fontFamily
            onClicked: np.copyFor(modelData.id)
          }
        }
        ActionButton {
          text: "Every agent"
          accessibleName: "Copy " + editor.noteName + " for every agent"
          bordered: true
          enabled: !mover.busy && editor.noteHome !== "communal"
          tooltipText: editor.noteHome === "communal" ? "It is already a Communal note" : "Asks first"
          foreground: np.foreground
          fontFamily: np.fontFamily
          onClicked: np.copyFor("communal")
        }
      }
      Repeater {
        model: np.showGone ? np.goneList : []
        Flow {
          required property var modelData
          width: parent.width
          spacing: Style.space(8)
          Text {
            text: modelData.g.name + " · " + modelData.g.versions +
                  (modelData.g.versions === 1 ? " saved version" : " saved versions")
            textFormat: Text.PlainText
            color: np.foreground
            font.family: np.fontFamily
            font.pixelSize: Style.font.bodySmall
          }
          ActionButton {
            text: "Put back"
            accessibleName: "Put back " + modelData.g.name
            tooltipText: "Make it a note again from its newest saved version"
            bordered: true
            enabled: !goneRestorer.running
            fontSize: Style.font.caption
            foreground: np.foreground
            fontFamily: np.fontFamily
            onClicked: np.restoreGone(modelData)
          }
        }
      }
      Text {
        width: parent.width
        visible: np.showFiles && np.otherFiles.length > 0
        text: "Other files in this folder. Agents do not see them; click one to open it."
        textFormat: Text.PlainText
        wrapMode: Text.WordWrap
        color: np.dim
        font.family: np.fontFamily
        font.pixelSize: Style.font.caption
      }
      Repeater {
        model: np.showFiles ? np.otherFiles : []
        ActionButton {
          required property var modelData
          text: modelData.name + (modelData.kind !== "file" ? "  (" + modelData.kind + ")" : "")
          foreground: np.foreground
          fontFamily: np.fontFamily
          onClicked: np.openFile(modelData.name)
        }
      }
    }
    Text {
      width: parent.width
      text: "These choices hold in the notes tools. An agent that can run commands on this computer can still " +
            "open the note files; one at “Trust everything” has a shell and can change them."
      textFormat: Text.PlainText
      wrapMode: Text.WordWrap
      color: np.dim
      font.family: np.fontFamily
      font.pixelSize: Style.font.caption
    }
  }
}
