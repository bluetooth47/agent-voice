import QtQuick
import Quickshell.Io
import qs.Commons
import qs.Commons as Commons
import qs.Ui
import "NoteDrafts.js" as Drafts

// One note open, on the Agents page's Notes tab or Communal's: its name (for a
// new one), a plain-text box, Save, History with View and Restore, and the
// person's lock where the screen offers it.
//
// Everything goes through `agentvoice agents notes HOME …`, the text over
// stdin as one JSON line, never argv. A save and a restore say which rev they
// were based on and who was shown as reading the note (`--was`), so a box left
// open neither overwrites a newer text nor puts private words into a note
// that has since been shared.
//
// Typed text is never dropped. Until a save has landed it is also held in
// NoteDrafts.js, under the note's own name rather than whatever is on screen:
// choosing another agent, opening another page or a refused save leaves it
// there, and opening the note again brings it back.
Column {
  id: ed

  property var reading: null
  // The person's lock is offered here (the screen decides for which notes).
  property bool lockable: false
  // "" or why a new note may not have this name.
  property var taken: function(name) { return "" }
  // The one agent this screen is about, or "" (Communal's, about them all).
  // A note it does not read is not shown here.
  property string reader: ""
  // Whose folder a new note made here goes into.
  property string newHome: "communal"
  // What `--readers` a new note is made with; "" for none (an agent's own).
  property string newReaders: ""
  // Said beside a new note before it exists.
  property string newHint: ""
  property color foreground: Commons.Color.foreground
  property color dim: Qt.rgba(foreground.r, foreground.g, foreground.b, 0.6)
  property string fontFamily: Style.font.family

  // The note: which folder's ("communal" covers both), and its name.
  property string noteHome: ""
  property string noteName: ""
  property bool creating: false
  property string noteText: ""
  property int noteRev: -1
  property var noteReaders: null
  property bool noteLoaded: false
  property string noteNote: ""
  property bool justSaved: false
  // A save refused because the note or who reads it moved on: what it is now,
  // so "Keep mine" replaces exactly that. -1 when there is none.
  property int conflictRev: -1
  property var conflictReaders: null
  property string conflictName: ""
  // Typed and not saved; nothing reloads over it.
  property string held: ""
  property bool holding: false
  property bool showHistory: false
  property var versions: []
  property string viewing: ""
  property string viewingText: ""
  // Bumped whenever the box is given another note (or none).
  property int session: 0
  property string queued: ""
  property bool hasQueued: false
  property int queuedSession: -1
  // Bumped when the drafts change, for the lists that show them.
  property int draftTick: 0
  property bool resetting: false

  readonly property bool isOpen: noteName !== "" || creating
  readonly property var entry: reading && !creating && noteName !== "" ? reading.find(noteHome, noteName) : null
  readonly property var nameInput: nameLoader.item
  readonly property string newName: nameInput ? String(nameInput.text).trim() : ""
  readonly property bool validName: /^[a-z0-9][a-z0-9-]{0,47}$/.test(newName)
  // Until the ending save has been judged, a moment after it stops.
  readonly property bool saving: writer.running || !writer.done
  // Something in the box that is not on disk.
  readonly property bool unsaved: holding || (creating ? box.text.trim() !== "" || newName !== ""
                                              : noteLoaded && box.text.trim() !== noteText.trim())
  // The screen is changing notes itself: what a reading says meanwhile waits.
  property bool paused: false
  // Where to go once the save under way has landed.
  property var afterSave: null
  // A save was just refused (by this very click): Close does not discard yet.
  property bool justRefused: false
  // The note typed into is not there any more.
  property bool noteGone: false
  property bool historyFailed: false
  property string viewFailed: ""

  // The note on disk changed (saved, restored or locked): read again.
  signal changed()
  // "Change who reads it" was chosen.
  signal whoReads(string home, string name)
  property bool showWhoLink: false
  // Said when the box closes itself.
  signal gone(string message)

  width: parent ? parent.width : 0
  spacing: Style.space(6)
  visible: isOpen

  function cli(home, args) { return ["agentvoice", "agents", "notes", home].concat(args) }
  function key() { return creating ? "new:" + noteHome : noteHome + "/" + noteName }
  function when(at) { return at > 0 ? Qt.formatDateTime(new Date(at * 1000), "MMM d, h:mm AP") : "" }

  function stash() {
    // `holding` without a read: a kept draft of a note that is gone.
    if (resetting || !isOpen || (!noteLoaded && !holding)) return
    var t = box.text
    if (creating ? t.trim() !== "" || newName !== "" : t.trim() !== noteText.trim()) {
      var old = Drafts.get(key())
      Drafts.put(key(), { home: noteHome, name: creating ? newName : noteName, creating: creating,
                          text: t, rev: noteRev, was: noteReaders,
                          via: reader || (old !== null && old.via) || "" })
      draftTick++
    } else if (Drafts.get(key()) !== null && !saving) {
      Drafts.drop(key())
      holding = false; held = ""
      draftTick++
    }
  }
  function drafts() { return draftTick >= 0 ? Drafts.keys().map(function(k) { return Drafts.get(k) }) : [] }
  function discardDraft(home, name, isNew) {
    Drafts.drop(isNew ? "new:" + home : home + "/" + name)
    draftTick++
  }

  function clearEditor() {
    session++
    resetting = true
    ed.forceActiveFocus()                // out of the box, so a read can land
    noteText = ""; noteRev = -1; noteReaders = null; noteLoaded = false
    holding = false; held = ""; conflictRev = -1; conflictReaders = null; noteNote = ""; justSaved = false
    hasQueued = false; queued = ""; afterSave = null; noteGone = false
    showHistory = false; versions = []; viewing = ""; viewingText = ""
    box.reset("")
    resetting = false
  }
  // Unsaved text goes first: false when the box cannot be left yet, and says why.
  // With a save in the air, `then` is done once it has landed.
  function mayLeave(then) {
    if (!isOpen) return true
    if (box.dirty) box.commit()
    if (saving) { afterSave = then || null; noteNote = "Saving first…"; return false }
    // A note that is gone cannot be saved; its text stays in the drafts.
    if (holding && !noteGone) { noteNote = "Save this note, or discard what you typed, first."; return false }
    return true
  }
  // The screen is now about something else (another agent): save what can be
  // saved and empty the box. What cannot be stays in the drafts.
  function leave() {
    if (isOpen && box.dirty) box.commit()
    clearEditor()
    noteName = ""; creating = false; noteHome = ""
  }
  function openNote(home, name) {
    if (noteHome === home && noteName === name && !creating) return true
    if (!mayLeave(function() { ed.openNote(home, name) })) return false
    clearEditor()
    creating = false
    noteHome = home
    noteName = name
    var d = Drafts.get(key())
    if (d !== null) {
      resetting = true
      held = d.text; holding = true; noteRev = d.rev; noteReaders = d.was
      box.reset(d.text)
      resetting = false
      noteNote = "What you typed was not saved; it is kept here."
    }
    read()
    return true
  }
  function startNew(home) {
    if (!mayLeave(function() { ed.startNew(home) })) return false
    clearEditor()
    noteName = ""
    creating = false                     // the Loader makes a fresh name field
    noteHome = home
    creating = true
    noteLoaded = true
    var d = Drafts.get(key())
    Qt.callLater(function() {
      if (!ed.nameInput) return
      if (d !== null) {
        ed.nameInput.text = d.name
        ed.resetting = true
        ed.held = d.text; ed.holding = true
        box.reset(d.text)
        ed.resetting = false
        ed.noteNote = "What you typed was not saved; it is kept here."
      }
      ed.nameInput.forceActiveFocus()
    })
    return true
  }
  function focusFirst() { closeButton.forceActiveFocus() }
  function close() {
    // Said on the button: closing over unsaved text discards it.
    // Not over anything typed after Close was pressed.
    if (saving) { afterSave = function() { if (!ed.unsaved) ed.close() }; noteNote = "Saving first…"; return }
    if (justRefused) return
    if (isOpen) { Drafts.drop(key()); draftTick++ }
    clearEditor()
    noteName = ""; creating = false; noteHome = ""
  }
  // The note went to the other communal folder or into one (who reads it
  // changed here): the box goes with it and keeps its text.
  function follow(home, rev) {
    if (!isOpen || creating || typeof home !== "string" || home === "") return
    var d = Drafts.get(key())
    if (d !== null) Drafts.drop(key())
    noteHome = home
    if (d !== null) { d.home = home; Drafts.put(key(), d); draftTick++ }
    if (rev !== undefined) noteRev = rev
    read()
  }
  // Every note of this name the last reading lists, wherever it is kept.
  function namesakes(name) { return reading.notes.filter(function(n) { return n.name === name }) }
  // A kept draft whose note is no longer at its home, with exactly one note of
  // that name elsewhere: it was moved there, so the draft goes with it. Its rev
  // is forgotten, so opening it shows both texts and asks.
  function rehome() {
    if (!reading || reading.got === null || !reading.current) return
    Drafts.keys().forEach(function(k) {
      var d = Drafts.get(k)
      if (d.creating || (isOpen && k === key()) || reading.find(d.home, d.name) !== null) return
      var lane = reading.lane(d.home)
      var same = namesakes(d.name)
      // A folder that cannot be read lists nothing: not a move.
      if ((lane !== null && lane.problem) || same.length !== 1) return
      var to = same[0].home
      if (Drafts.get(to + "/" + d.name) !== null) return
      Drafts.drop(k)
      if (d.home !== "communal") d.via = d.via || d.home
      d.home = to; d.rev = 0
      Drafts.put(to + "/" + d.name, d)
      draftTick++
    })
  }
  // The agent this screen is about no longer reads the note: it goes off the
  // screen at once. What was typed and not saved stays in the drafts, which
  // Communal's Notes tab lists.
  // `to`: where the note is kept now, when that is known to be elsewhere.
  function withdraw(to) {
    if (!isOpen || creating) return
    var left = noteName, typed = box.text
    var kept = holding || (noteLoaded && typed.trim() !== noteText.trim())
    if (kept) {
      var there = typeof to === "string" && to !== "" && to !== noteHome &&
                  Drafts.get(to + "/" + noteName) === null
      if (there) Drafts.drop(key())
      Drafts.put((there ? to : noteHome) + "/" + noteName,
                 { home: there ? to : noteHome, name: noteName, creating: false, text: typed,
                   rev: there ? 0 : noteRev, was: noteReaders, via: reader })
      draftTick++
    }
    clearEditor()
    noteName = ""; creating = false; noteHome = ""
    gone(left + " is no longer read by this agent, so it is not shown here." +
         (kept ? " What you typed was not saved: it is kept on the Communal page's Notes tab." : ""))
  }
  // After each new reading of the notes.
  function sync() {
    if (!isOpen || creating || paused || !reading || !reading.current) return
    var e = reading.find(noteHome, noteName)
    if (reader !== "" && reading.got !== null) {
      if (e === null) {
        // Moved by a change made elsewhere: followed where this agent still
        // reads it, taken off the screen where it does not.
        var same = namesakes(noteName)
        var mine = same.filter(function(n) { return n.home === reader || reading.reads(n, reader) })
        if (mine.length > 0) { follow(mine[0].home); return }
        if (same.length > 0) { withdraw(same.length === 1 ? same[0].home : ""); return }
      } else if (e.home !== reader && !reading.reads(e, reader)) {
        withdraw()
        return
      }
    }
    // Found, but never read (it was not there, or the read failed): read again.
    if (e !== null && !noteLoaded && !loader.running) { read(); return }
    if (!noteLoaded || saving) return
    var busy = box.editing || holding
    if (e !== null) noteGone = false
    if (e === null) {
      if (reading.got === null) return
      if (busy) { noteGone = true; noteNote = noteName + " is no longer where it was; what you typed is kept."; return }
      var left = noteName
      close()
      gone(left + " is no longer here: it was moved, combined or deleted.")
      return
    }
    if (!busy && (e.rev !== noteRev || reading.readersArg(e.readers) !== reading.readersArg(noteReaders)))
      read()
  }
  function read() {
    if (noteName === "" || noteHome === "") return
    if (loader.running) { loader.again = true; return }
    loader.tag = session
    loader.command = cli(noteHome, ["show", noteName, "--json"])
    loader.start()
  }
  function shown(d) {
    if (reader !== "" && noteHome !== reader && typeof d.text === "string" &&
        !reading.reads({ readers: d.readers === undefined ? null : d.readers }, reader)) {
      withdraw()
      return
    }
    if (d.error) {
      // Gone only when the daemon says so: busy or damaged may pass.
      noteGone = holding && d.error.code === "not-found"
      noteNote = String(d.error.message) + (holding ? ". What you typed is kept." : "")
      return
    }
    if (typeof d.text !== "string") return
    noteGone = false
    var readers = d.readers === undefined ? null : d.readers
    if (holding) {
      var moved = d.rev !== noteRev || reading.readersArg(readers) !== reading.readersArg(noteReaders)
      noteText = d.text; noteLoaded = true
      if (d.text.trim() === held.trim()) {             // it did land
        Drafts.drop(key()); draftTick++
        holding = false; held = ""; noteNote = ""; conflictRev = -1
        noteRev = d.rev; noteReaders = readers
      } else if (moved) {
        conflictRev = d.rev; conflictReaders = readers; conflictName = noteName
        noteNote = "Not saved: the note, or who reads it, changed since you opened it. It is now read by " +
                   reading.who(readers) + ". Keep mine replaces it with yours; Reload shows theirs."
      }
      return
    }
    if (box.editing) return
    resetting = true
    noteText = d.text
    noteRev = d.rev
    noteReaders = readers
    noteLoaded = true
    box.reset(d.text)
    resetting = false
    if (showHistory) loadHistory()
  }
  function refuse(why) {
    noteNote = why
    justRefused = true
    Qt.callLater(function() { ed.justRefused = false })
  }
  // What was typed for a note that is gone, as a new one.
  function asNew() {
    var home = newHome, t = box.text, old = key()
    if (Drafts.get("new:" + home) !== null) {
      noteNote = "There is already a new note here that is not saved: save or discard it first."
      return
    }
    clearEditor()
    noteName = ""; noteHome = home; creating = true; noteLoaded = true
    resetting = true
    held = t; holding = true
    box.reset(t)
    resetting = false
    stash()                              // kept under its new key before the old one goes
    Drafts.drop(old); draftTick++
    noteNote = "Give it a name, then Save."
  }
  function save(t) {
    if (!isOpen) return
    var name = creating ? newName : noteName
    // Refusals before anything is sent: the same text is saved by the next
    // Ctrl+S or Save once fixed.
    held = t; holding = true
    stash()
    if (name === "") { refuse("Give the note a name first, then Save."); return }
    if (!/^[a-z0-9][a-z0-9-]{0,47}$/.test(name)) {
      refuse("A note's name is 1 to 48 characters of a–z, 0–9 and -, starting with a letter or digit.")
      return
    }
    if (creating && taken(name) !== "") { refuse(taken(name)); return }
    if (!creating && !noteLoaded) {
      refuse(noteGone ? noteName + " is not there any more. What you typed is kept: Save as a new note."
                      : "Still reading the note; save again in a moment.")
      return
    }
    if (Array.from(t).length > 20000) {
      refuse("Not saved: " + Array.from(t).length + " characters, and a note holds at most 20000.")
      return
    }
    if (saving) { queued = t; hasQueued = true; queuedSession = session; return }
    noteNote = ""; justSaved = false
    var args = ["write", name, "--line", "--json"]
    // A new Communal note is read by no agent unless the screen says.
    if (creating && noteHome === "communal") args = args.concat(["--readers", newReaders || "@none"])
    else if (creating && newReaders !== "") args = args.concat(["--readers", newReaders])
    // A new note has no rev: the daemon then refuses if one of that name exists.
    if (!creating && noteRev >= 0) args = args.concat(["--base", String(noteRev)])
    var was = creating ? "" : reading.readersArg(noteReaders)
    if (was !== "") args = args.concat(["--was", was])
    writer.forHome = noteHome
    writer.forName = name
    writer.forKey = key()
    writer.session = session
    writer.creating = creating
    writer.text = t
    writer.out = ""; writer.errText = ""; writer.done = false
    writer.pending = JSON.stringify(t) + "\n"
    writer.command = cli(noteHome, args)
    writer.running = true
  }
  // A save has ended: judged once, on both streams.
  function saved() {
    if (writer.done || writer.running) return
    writer.done = true
    var d = null
    try { d = JSON.parse(writer.out) } catch (e) { d = null }
    var mine = writer.session === session
    var draft = Drafts.get(writer.forKey)
    if (d !== null && typeof d.rev === "number") {
      if (draft !== null && draft.text.trim() === writer.text.trim()) Drafts.drop(writer.forKey)
      else if (draft !== null && !mine) { draft.rev = d.rev; draft.name = writer.forName }
      draftTick++
      if (mine) {
        noteRev = d.rev
        noteText = writer.text
        noteLoaded = true
        if (d.readers !== undefined) noteReaders = d.readers
        if (writer.creating) {
          Drafts.drop(writer.forKey)
          noteName = writer.forName; creating = false
        }
        conflictRev = -1; noteNote = ""
        if (!hasQueued) {
          holding = false; held = ""; justSaved = true
          stash()                      // typed on while it was saving
        }
      }
    } else if (mine) {
      if (hasQueued) { held = queued; hasQueued = false; queued = "" }
      var why = d !== null && d.error ? String(d.error.message)
                : writer.errText !== "" ? reading.err(writer.errText) : "the agentvoice command could not be run."
      var changedSince = (d !== null && d.error && d.error.code === "changed") ||
                         writer.errText.indexOf("conflict:") === 0
      if (changedSince && writer.creating) {
        conflictName = writer.forName
        conflictRev = -1
        noteNote = "A note called " + writer.forName + " already exists, so yours was not saved."
        peek()
      } else if (changedSince) {
        noteNote = "Not saved: it changed since you opened it."
        read()                         // who reads it now, and its rev
      } else {
        noteNote = "Not saved: " + why
      }
    }
    changed()
    // Cleared with the editor, so it is always the open note's. A queued save
    // runs first.
    var then = afterSave
    if (!hasQueued) {
      afterSave = null
      if (then && !holding) {
        if (noteNote === "Saving first…") noteNote = ""
        then()
      }
    }
    if (hasQueued && !saving) {
      var next = queued
      var go = queuedSession === session && conflictRev < 0
      hasQueued = false; queued = ""
      if (go) save(next)
    }
  }
  function peek() {
    if (peeker.running || !creating || conflictName === "") return
    peeker.tag = { session: session, name: conflictName }
    peeker.command = cli(noteHome, ["show", conflictName, "--json"])
    peeker.start()
  }
  function keepMine() {
    if (conflictRev < 0) return
    // It becomes that note's text: the new note's draft goes, save() keeps it
    // under the note's name.
    if (creating) { Drafts.drop(key()); draftTick++ }
    noteName = conflictName
    creating = false
    noteRev = conflictRev
    noteReaders = conflictReaders
    noteLoaded = true
    conflictRev = -1
    save(box.text)
  }
  function reloadTheirs() {
    var home = noteHome, name = conflictRev >= 0 ? conflictName : (creating ? newName : noteName)
    Drafts.drop(key()); draftTick++
    clearEditor()
    noteName = ""; creating = false
    openNote(home, name)
  }
  function setLock(on) {
    if (locker.running || noteName === "") return
    locker.tag = session
    locker.command = cli(noteHome, [on ? "lock" : "unlock", noteName])
    locker.start()
  }
  function loadHistory() {
    if (noteName === "") return
    if (historian.running) { historian.again = true; return }
    historyFailed = false
    historian.tag = session
    historian.command = cli(noteHome, ["history", noteName, "--json"])
    historian.start()
  }
  function view(version) {
    viewing = version
    viewingText = ""
    viewFailed = ""
    if (versioner.running) { versioner.again = true; return }
    versioner.tag = session
    versioner.version = version
    versioner.command = cli(noteHome, ["version", noteName, version, "--json"])
    versioner.start()
  }
  function restore(version) {
    if (restorer.running || noteRev < 0) return
    if (holding || box.dirty) { noteNote = "Save this note, or discard what you typed, before restoring."; return }
    restorer.tag = session
    var args = ["restore", noteName, version, "--base", String(noteRev), "--json"]
    var was = reading.readersArg(noteReaders)
    if (was !== "") args = args.concat(["--was", was])
    restorer.command = cli(noteHome, args)
    restorer.start()
  }

  NoteRun {
    id: loader
    property bool again: false
    onEnded: function(out, err) {
      if (again) { again = false; Qt.callLater(ed.read); return }
      if (tag !== ed.session) return
      var d = null
      try { d = JSON.parse(out) } catch (e) { d = null }
      if (d !== null) ed.shown(d)
      else ed.noteNote = "The note could not be read: " + ed.why(err)
    }
  }
  Process {
    id: writer
    property string pending: ""
    property string forHome: ""
    property string forName: ""
    property string forKey: ""
    property string text: ""
    property string out: ""
    property string errText: ""
    property bool done: true
    property int session: 0
    property bool creating: false
    stdinEnabled: true
    onStarted: { write(writer.pending); writer.pending = "" }
    // `running` going false, not onExited: a spawn that never started emits
    // no exit, and a save that did nothing must say so.
    onRunningChanged: if (!running) writeCheck.restart()
    stdout: StdioCollector { onStreamFinished: writer.out = String(text).trim() }
    stderr: StdioCollector { onStreamFinished: writer.errText = String(text).trim() }
  }
  Timer { id: writeCheck; interval: 250; onTriggered: ed.saved() }
  // What a command that gave no answer is said to have done.
  function why(err) { return err !== "" ? reading.err(err) : "the agentvoice command could not be run." }
  NoteRun {
    id: locker
    onEnded: function(out, err) {
      if (tag === ed.session && (out === "" || err !== "")) ed.noteNote = "Not changed: " + ed.why(err)
      ed.changed()
    }
  }
  NoteRun {
    id: historian
    property bool again: false
    onEnded: function(out, err) {
      if (again) { again = false; Qt.callLater(ed.loadHistory); return }
      if (tag !== ed.session) return
      var d = null
      try { d = JSON.parse(out) } catch (e) { d = null }
      if (Array.isArray(d)) ed.versions = d
      else ed.historyFailed = true
    }
  }
  NoteRun {
    id: versioner
    property string version: ""
    property bool again: false
    onEnded: function(out, err) {
      if (again) { again = false; Qt.callLater(function() { ed.view(ed.viewing) }); return }
      if (tag !== ed.session || version !== ed.viewing) return
      var d = null
      try { d = JSON.parse(out) } catch (e) { d = null }
      if (d !== null && typeof d.text === "string") ed.viewingText = d.text
      else ed.viewFailed = "That version could not be read: " + ed.why(err)
    }
  }
  NoteRun {
    id: restorer
    onEnded: function(out, err) {
      ed.changed()
      if (tag !== ed.session) return
      var d = null
      try { d = JSON.parse(out) } catch (e) { d = null }
      if (d !== null && typeof d.rev === "number") { ed.viewing = ""; ed.noteNote = "Restored."; ed.read() }
      else if (err.indexOf("conflict:") === 0) ed.noteNote = "Not restored: it changed since it was read. Try again."
      else ed.noteNote = "Not restored: " + (d !== null && d.error ? String(d.error.message) : ed.why(err))
    }
  }
  NoteRun {
    id: peeker
    onEnded: function(out, err) {
      if (tag.session !== ed.session || tag.name !== ed.conflictName) { ed.peek(); return }
      if (!ed.creating) return
      var d = null
      try { d = JSON.parse(out) } catch (e) { d = null }
      if (d === null || typeof d.rev !== "number") return
      ed.conflictReaders = d.readers === undefined ? null : d.readers
      ed.conflictRev = d.rev
      ed.noteNote = "A note called " + ed.conflictName + " already exists, so yours was not saved. It is read by " +
                    ed.reading.who(ed.conflictReaders) + ". Keep mine replaces it with yours; Reload shows it."
    }
  }

  // --- what it draws --------------------------------------------------------------
  Text {
    width: parent.width
    visible: !ed.creating
    text: ed.noteName
    textFormat: Text.PlainText
    wrapMode: Text.WrapAnywhere
    color: ed.foreground
    font.family: ed.fontFamily
    font.pixelSize: Style.font.body
    font.bold: true
  }
  Text {
    width: parent.width
    visible: !ed.creating && ed.noteLoaded
    text: "Read by " + (ed.reading ? ed.reading.who(ed.noteReaders) : "") +
          (ed.entry && ed.entry.tainted ? " · may contain text from web pages" : "")
    textFormat: Text.PlainText
    wrapMode: Text.WordWrap
    color: ed.dim
    font.family: ed.fontFamily
    font.pixelSize: Style.font.caption
  }
  Flow {
    width: parent.width
    spacing: Style.space(10)
    visible: !ed.creating && (ed.showWhoLink || ed.lockable)
    TextLink {
      visible: ed.showWhoLink
      text: "Change who reads it ›"
      accessibleName: "Change who reads " + ed.noteName
      foreground: ed.foreground
      font.family: ed.fontFamily
      // Not with a save in the air: opening another page drops it.
      onActivated: {
        var home = ed.noteHome, name = ed.noteName
        if (ed.mayLeave(function() { ed.whoReads(home, name) })) ed.whoReads(home, name)
      }
    }
    ActionButton {
      visible: ed.lockable
      text: ed.entry && ed.entry.locked ? "Unlock" : "Lock"
      accessibleName: (ed.entry && ed.entry.locked ? "Unlock " : "Lock ") + ed.noteName
      tooltipText: "A locked note is read-only for every agent"
      bordered: true
      enabled: !locker.running
      fontSize: Style.font.caption
      foreground: ed.foreground
      fontFamily: ed.fontFamily
      onClicked: ed.setLock(!(ed.entry && ed.entry.locked))
    }
  }
  // Made afresh for every New note, so it always starts empty.
  Loader {
    id: nameLoader
    active: ed.creating
    visible: active
    width: Math.min(parent.width, Style.space(320))
    sourceComponent: TextField {
      placeholderText: "name, like shopping-list"
      foreground: ed.foreground
      font.family: ed.fontFamily
      Accessible.name: "Name of the new note"
      onTextEdited: ed.stash()
    }
  }
  Text {
    width: parent.width
    visible: ed.creating && ed.newName !== "" && (!ed.validName || ed.taken(ed.newName) !== "")
    text: ed.validName ? ed.taken(ed.newName)
          : "Lowercase letters, digits and -, up to 48, starting with a letter or digit."
    textFormat: Text.PlainText
    wrapMode: Text.WordWrap
    color: Commons.Color.urgent
    font.family: ed.fontFamily
    font.pixelSize: Style.font.caption
  }
  Text {
    width: parent.width
    visible: ed.creating && ed.newHint !== ""
    text: ed.newHint
    textFormat: Text.PlainText
    wrapMode: Text.WordWrap
    color: ed.dim
    font.family: ed.fontFamily
    font.pixelSize: Style.font.caption
  }
  InstructionsBox {
    id: box
    width: parent.width
    // Not typed in before the note has been read: an edit begun on the empty
    // box would hold off the read, and the save would have no rev.
    enabled: ed.creating || ed.noteLoaded || ed.holding
    value: ed.holding ? ed.held : ed.noteText
    maxLength: 20000
    cutOff: false
    minHeight: Style.space(140)
    editingHint: "Ctrl+S or click away saves"
    placeholder: ed.creating ? "What the note says" : ""
    foreground: ed.foreground
    fontFamily: ed.fontFamily
    Accessible.name: "Text of " + (ed.creating ? "the new note" : ed.noteName)
    onCommitted: function(t) { if (!ed.resetting) ed.save(t) }
    onTextChanged: ed.stash()
    onEditingChanged: if (editing) ed.justSaved = false
  }
  Text {
    width: parent.width
    visible: text !== ""
    text: ed.saving ? "Saving…"
          : loader.running && !ed.noteLoaded ? "Reading…"
          : ed.holding && ed.noteNote === "" ? "Unsaved"
          : ed.justSaved ? "Saved · agents read it from their next look"
          : ""
    textFormat: Text.PlainText
    wrapMode: Text.WordWrap
    color: ed.dim
    font.family: ed.fontFamily
    font.pixelSize: Style.font.bodySmall
  }
  Text {
    width: parent.width
    visible: ed.noteNote !== ""
    text: ed.noteNote
    textFormat: Text.PlainText
    wrapMode: Text.WordWrap
    color: Commons.Color.urgent
    font.family: ed.fontFamily
    font.pixelSize: Style.font.bodySmall
  }
  Flow {
    width: parent.width
    spacing: Style.space(8)
    ActionButton {
      text: "Save"
      bordered: true
      enabled: !ed.saving
      foreground: ed.foreground
      fontFamily: ed.fontFamily
      // The click's blur has already started this save when there was
      // anything to save; a second one would be the same text again.
      onClicked: if (!ed.saving) ed.save(box.text.trim())
    }
    ActionButton {
      visible: ed.conflictRev >= 0
      text: "Keep mine"
      bordered: true
      foreground: ed.foreground
      fontFamily: ed.fontFamily
      onClicked: ed.keepMine()
    }
    ActionButton {
      visible: ed.conflictRev >= 0
      text: "Reload"
      bordered: true
      foreground: ed.foreground
      fontFamily: ed.fontFamily
      onClicked: ed.reloadTheirs()
    }
    ActionButton {
      visible: ed.noteGone && !ed.creating
      text: "Save as a new note"
      bordered: true
      foreground: ed.foreground
      fontFamily: ed.fontFamily
      onClicked: ed.asNew()
    }
    ActionButton {
      visible: !ed.creating
      text: ed.showHistory ? "Hide history" : "History"
      bordered: true
      foreground: ed.foreground
      fontFamily: ed.fontFamily
      onClicked: { ed.showHistory = !ed.showHistory; if (ed.showHistory) ed.loadHistory() }
    }
    ActionButton {
      id: closeButton
      // What it does to unsaved text, said on the button.
      text: ed.holding && !box.dirty ? "Discard and close" : "Close"
      bordered: true
      foreground: ed.foreground
      fontFamily: ed.fontFamily
      onClicked: ed.close()
    }
  }
  Text {
    width: parent.width
    visible: ed.entry !== null
    text: ed.entry === null ? ""
          : ed.entry.locked ? "Locked: agents can read it but not change it."
          : "Last changed by " + (ed.entry.author_label || ed.entry.author) +
            (ed.when(ed.entry.at) !== "" ? ", " + ed.when(ed.entry.at) : "") + " · " + ed.entry.chars + " characters"
    textFormat: Text.PlainText
    wrapMode: Text.WordWrap
    color: ed.dim
    font.family: ed.fontFamily
    font.pixelSize: Style.font.caption
  }
  Column {
    width: parent.width
    spacing: Style.space(4)
    visible: ed.showHistory && !ed.creating
    Text {
      width: parent.width
      visible: ed.versions.length === 0
      text: historian.running ? "Reading…" : ed.historyFailed ? "The history could not be read." : "No earlier versions."
      textFormat: Text.PlainText
      color: ed.dim
      font.family: ed.fontFamily
      font.pixelSize: Style.font.bodySmall
    }
    Repeater {
      model: ed.versions
      Flow {
        required property var modelData
        width: ed.width
        spacing: Style.space(8)
        Text {
          text: ed.when(modelData.at) + " · " + modelData.who + " · " + modelData.chars + " characters"
          textFormat: Text.PlainText
          color: ed.foreground
          font.family: ed.fontFamily
          font.pixelSize: Style.font.bodySmall
        }
        ActionButton {
          text: ed.viewing === modelData.version ? "Viewing" : "View"
          foreground: ed.foreground
          fontFamily: ed.fontFamily
          onClicked: ed.view(modelData.version)
        }
        ActionButton {
          text: "Restore"
          enabled: !restorer.running
          foreground: ed.foreground
          fontFamily: ed.fontFamily
          onClicked: ed.restore(modelData.version)
        }
      }
    }
    Text {
      width: parent.width
      visible: ed.viewing !== ""
      text: ed.viewFailed !== "" ? ed.viewFailed : versioner.running ? "Reading…" : ed.viewingText
      textFormat: Text.PlainText
      wrapMode: Text.Wrap
      color: ed.dim
      font.family: ed.fontFamily
      font.pixelSize: Style.font.bodySmall
    }
    Text {
      width: parent.width
      text: "Restoring saves the text it replaces as a version too. An older version may have been " +
            "read by fewer: today it is read by " + (ed.reading ? ed.reading.who(ed.noteReaders) : "") + "."
      textFormat: Text.PlainText
      wrapMode: Text.WordWrap
      color: ed.dim
      font.family: ed.fontFamily
      font.pixelSize: Style.font.caption
    }
  }
}
