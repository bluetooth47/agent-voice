import QtQuick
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
// Typed text is never dropped, and never becomes another note's. What the box
// shows is one draft of NoteDrafts.js (`doc`), which knows its note, what is
// typed, what is on disk and what was sent; everything below is read from it.
// Choosing another agent, opening another page or a refused save leaves the
// draft there, and opening the note again brings it back.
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

  // The draft in the box (NoteDrafts.js), or null. Its fields say nothing when
  // they change: touch() after changing one.
  property var doc: null
  property int tick: 0
  // Bumped when the list of drafts changes, for the lists that show them.
  property int draftTick: 0

  readonly property bool isOpen: doc !== null
  readonly property bool creating: tick >= 0 && doc !== null && doc.creating
  // Which folder's ("communal" covers both), and its name once it has one.
  readonly property string noteHome: tick >= 0 && doc !== null ? doc.home : ""
  readonly property string noteName: tick >= 0 && doc !== null && !doc.creating ? doc.name : ""
  readonly property int noteRev: tick >= 0 && doc !== null && doc.disk !== null ? doc.disk.rev : -1
  readonly property var noteReaders: tick >= 0 && doc !== null && doc.disk !== null ? doc.disk.readers : null
  // The note typed into is not there any more.
  readonly property bool noteGone: tick >= 0 && doc !== null && doc.gone
  // What is on disk is not what was seen: its rev, or -1.
  readonly property int conflictRev: tick >= 0 && doc !== null && doc.theirs !== null ? doc.theirs.rev : -1
  // Something in the box that is not on disk.
  readonly property bool unsaved: tick >= 0 && doc !== null && Drafts.unsaved(doc)
  // The same, and a save of it was asked for: refused, or an earlier page's.
  readonly property bool holding: tick >= 0 && unsaved && doc.tried === doc.text
  // The same, and none was asked for yet.
  readonly property bool untried: tick >= 0 && doc !== null && Drafts.untried(doc)
  readonly property bool saving: tick >= 0 && doc !== null && (doc.sent !== null || doc.again)

  // Read since it was opened here.
  property bool noteLoaded: false
  property string noteNote: ""
  property bool justSaved: false
  property bool showHistory: false
  property var versions: []
  property string viewing: ""
  property string viewingText: ""
  property bool historyFailed: false
  property string viewFailed: ""
  // The box and the name are being filled from the draft, not typed in.
  property bool resetting: false
  // What the box was last given to compare with: the text sent or on disk.
  property string compared: ""

  readonly property var entry: reading && !creating && noteName !== "" ? reading.find(noteHome, noteName) : null
  readonly property var nameInput: nameLoader.item
  readonly property string newName: nameInput ? String(nameInput.text).trim() : ""
  readonly property bool validName: /^[a-z0-9][a-z0-9-]{0,47}$/.test(newName)
  // The screen is changing notes itself: readings and saves wait for it.
  property bool paused: false
  // Where to go once the save under way has landed.
  property var afterSave: null
  // A save was just refused (by this very click): Close does not discard yet.
  property bool justRefused: false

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

  function touch() { tick++ }
  function relist() { draftTick++; tick++ }
  function drafts() { return draftTick >= 0 ? Drafts.list.slice() : [] }
  // Typed in the box, or in the name field of a new note.
  function typed() {
    if (resetting || doc === null) return
    doc.text = box.text
    if ((Drafts.unsaved(doc) || doc.again) && overtaken()) doc.stale = true
    if (Drafts.calledOff(doc)) { relist(); Qt.callLater(ed.moveOn) }
    if (unsaved || Drafts.unsaved(doc)) justSaved = false
    if (Drafts.keep(doc)) draftTick++
    touch()
  }
  function named(t) {
    if (resetting || doc === null || !doc.creating) return
    // Keep mine and Reload were about a note of the name it had.
    Drafts.rename(doc, String(t).trim())
    if (Drafts.keep(doc)) draftTick++
    touch()
  }
  // The box shows the draft. Its text is left alone where it already does, so
  // the cursor stays.
  function paint() {
    resetting = true
    compared = doc === null ? "" : doc.sent !== null ? doc.sent.text : doc.disk !== null ? doc.disk.text : ""
    var t = doc === null ? "" : doc.text
    if (!Drafts.same(box.text, t)) box.reset(t)
    resetting = false
    touch()
  }
  function fillName(field) { field.text = doc.name }
  // Another draft in the box, or none. The one that was there keeps itself.
  function display(d) {
    resetting = true
    ed.forceActiveFocus()                // out of the box, so a read can land
    doc = null                           // the Loader makes a fresh name field
    noteLoaded = false; noteNote = ""; justSaved = false; afterSave = null
    showHistory = false; versions = []; viewing = ""; viewingText = ""
    if (d !== null) d.tried = Drafts.unsaved(d) ? d.text : null
    doc = d
    paint()
    draftTick++
  }

  // Focus left the box, or Ctrl+S.
  function commit() { if (!resetting && untried) save() }
  // Unsaved text goes first: false when the box cannot be left yet, and says why.
  // With a save in the air, `then` is done once it has landed.
  function mayLeave(then) {
    if (!isOpen) return true
    commit()
    if (saving) { afterSave = then || null; noteNote = "Saving first…"; return false }
    // A note that is gone cannot be saved; its text stays in the drafts.
    // One never read cannot be saved yet either.
    if (justRefused) return noteGone || !noteLoaded          // it has just said why
    if (holding && !noteGone && noteLoaded) { noteNote = "Save this note, or discard what you typed, first."; return false }
    return true
  }
  // The screen is now about something else (another agent): save what can be
  // saved and empty the box. What cannot be stays in the drafts.
  function leave() {
    commit()
    display(null)
  }
  // `id`: which draft, where text is kept for two notes that came to one name.
  function openNote(home, name, id) {
    var here = isOpen && !creating && noteHome === home && noteName === name
    if (here && Drafts.find(home, name, doc) === null) {
      if (!noteLoaded) read()
      return true
    }
    if (!mayLeave(function() { ed.openNote(home, name, id) })) return false
    var d = Drafts.find(home, name, here ? doc : null, id) || Drafts.make(home, name, false, reader)
    if (reader !== "") d.via = reader
    display(d)
    if (unsaved) noteNote = (d.why !== "" ? d.why + " " : "") + "What you typed was not saved; it is kept here."
    read()
    return true
  }
  function startNew(home) {
    if (!mayLeave(function() { ed.startNew(home) })) return false
    var d = Drafts.findNew(home) || Drafts.make(home, "", true, reader)
    display(d)
    noteLoaded = true
    if (d.text.trim() !== "") noteNote = (d.why !== "" ? d.why + " " : "") + "What you typed was not saved; it is kept here."
    sync()
    Qt.callLater(function() { if (ed.nameInput) ed.nameInput.forceActiveFocus() })
    return true
  }
  function focusFirst() { closeButton.forceActiveFocus() }
  // Its name (a new one's box for it): the top of it, where nothing is pressed
  // by a second Enter.
  function focusTitle() {
    if (creating) nameLoader.forceActiveFocus(Qt.TabFocusReason)
    else title.forceActiveFocus(Qt.TabFocusReason)
  }
  function close() {
    // Closing over unsaved text discards it, and the button says so; text no
    // save was asked for yet is saved first, however Close was pressed. Not
    // over anything typed after it was.
    commit()
    if (saving) { afterSave = function() { if (!ed.unsaved) ed.close() }; noteNote = "Saving first…"; return }
    if (justRefused) return
    if (isOpen) Drafts.discard(doc)
    display(null)
  }
  // Who reads the open note was changed here, and it is kept in `home` now. The
  // box goes with it; what is there is read before anything is written to it.
  function follow(home) {
    if (!isOpen || creating || typeof home !== "string" || home === "") return
    if (home !== noteHome) { Drafts.moved(doc, home); relist() }
    read()
  }
  // Every note of this name the last reading lists, wherever it is kept.
  function namesakes(name) { return reading.notes.filter(function(n) { return n.name === name }) }
  // The agent this screen is about no longer reads the note: it goes off the
  // screen at once. What was typed and not saved stays in the drafts, which
  // Communal's Notes tab lists.
  // `to`: where the note is kept now, when it was this screen that changed it.
  function withdraw(to) {
    if (!isOpen || creating) return
    var left = noteName, kept = unsaved
    if (typeof to === "string" && to !== "" && to !== noteHome) Drafts.moved(doc, to)
    display(null)
    gone(left + " is no longer here for this agent, so it is not shown." +
         (kept ? " What you typed was not saved: it is kept on the Communal page's Notes tab." : ""))
  }
  // The last reading says it is not the note that was seen.
  function overtaken() {
    if (creating || doc.sent !== null || doc.disk === null || !reading || !reading.current || entry === null) return false
    return entry.rev !== noteRev || reading.readersArg(entry.readers) !== reading.readersArg(noteReaders)
  }
  // After each new reading of the notes, and when the box is left. Where the
  // note is not where it was, nothing else of its name is taken for it.
  function sync() {
    if (!isOpen || paused || !reading || !reading.current || reading.got === null) return
    if (creating) {
      if (doc.lost !== null && !saving) peek(doc.lost.name)
      return
    }
    var e = reading.find(noteHome, noteName)
    // A folder that cannot be read lists nothing: that is not a note gone.
    var lane = e === null ? reading.lane(noteHome) : null
    if (lane !== null && lane.problem) return
    if (reader !== "" && noteHome !== reader && (e === null || !reading.reads(e, reader))) { withdraw(); return }
    if (saving) return
    if (e === null) {
      if (unsaved) {
        doc.gone = true
        noteNote = noteName + " is no longer where it was; what you typed is kept."
        touch()
      } else if (!box.editing) {
        var left = noteName
        close()
        gone(left + " is no longer here: it was moved, combined or deleted.")
      }
      return
    }
    // Back again, never read (it was not there, or the read failed), or a
    // save nobody knows the end of.
    if (noteGone || !noteLoaded || doc.lost !== null) { if (!loader.running) read(); return }
    if (!overtaken()) return
    if (unsaved) { doc.stale = true; touch() }     // told when it is saved
    else if (!box.editing) read()
  }
  function read() {
    if (noteName === "" || noteHome === "") return
    if (loader.running) { loader.again = true; return }
    loader.tag = { doc: doc, turn: doc.turn }
    loader.command = cli(noteHome, ["show", noteName, "--json"])
    loader.start()
  }
  function answered(tag, out, err) {
    if (tag.doc !== doc) return
    // A save began or ended meanwhile: this may be from before it.
    if (tag.turn !== doc.turn) { if (!saving) read(); return }
    var d = null
    try { d = JSON.parse(out) } catch (e) { d = null }
    if (d !== null) shown(d)
    else if (!noteLoaded) noteNote = "The note could not be read: " + why(err)
  }
  function shown(d) {
    if (d.error) {
      // Gone only when the daemon says so: busy or damaged may pass.
      doc.gone = unsaved && d.error.code === "not-found"
      noteNote = String(d.error.message) + (unsaved ? ". What you typed is kept." : "")
      touch()
      return
    }
    if (typeof d.text !== "string") return
    var got = { name: noteName, text: d.text, rev: d.rev, readers: d.readers === undefined ? null : d.readers }
    if (reader !== "" && noteHome !== reader && !reading.reads(got, reader)) { withdraw(); return }
    // Not under the cursor: sync() reads it again once the box is left.
    if (box.editing && !unsaved && !Drafts.sameNote(doc.disk, got)) return
    noteLoaded = true
    var before = unsaved
    var what = Drafts.learn(doc, got)
    if (what === "theirs") noteNote = ""
    paint()
    draftTick++
    if (before && !unsaved) noteNote = ""
    if (what === "show" && showHistory) loadHistory()
  }
  // Who would get it is said for as long as Keep mine can be pressed.
  readonly property string conflictText: tick >= 0 && conflictRev >= 0 ? clash() : ""
  function clash() {
    var by = reading.who(doc.theirs.readers)
    return doc.creating
           ? "A note called " + doc.theirs.name + " already exists, so yours was not saved. It is read by " + by +
             ". Keep mine replaces it with yours; Reload shows it and drops yours."
           : "Not saved: the note, or who reads it, changed since you opened it. It is now read by " + by +
             ". Keep mine replaces it with yours; Reload shows theirs and drops yours."
  }
  function refuse(why) {
    noteNote = doc.theirs !== null ? "" : why
    doc.why = why
    justRefused = true
    touch()
    Qt.callLater(function() { ed.justRefused = false })
  }
  // What was typed for a note that is gone, as a new one.
  function asNew() {
    if (Drafts.findNew(newHome) !== null) {
      noteNote = "There is already a new note here that is not saved: save or discard it first."
      return
    }
    Drafts.asNew(doc, newHome)
    display(doc)
    noteLoaded = true
    noteNote = "Give it a name, then Save."
  }
  // Refused before anything is sent, or sent when its turn comes. Either way
  // the text stays in the draft until the disk is known to hold it.
  function save() {
    if (!isOpen) return
    doc.tried = doc.text
    var why = Drafts.refusal(doc)
    if (why === "" && doc.creating && doc.sent === null) why = taken(doc.name)
    if (why === "" && doc.theirs !== null) why = clash()
    if (why === "" && !doc.creating && !noteLoaded) {
      if (!noteGone) read()
      why = "Still reading the note; save again in a moment."
    }
    if (noteGone) why = noteName + " is not there any more. What you typed is kept: Save as a new note."
    if (why !== "") { refuse(why); return }
    noteNote = ""; justSaved = false
    doc.again = true
    if (Drafts.list.indexOf(doc) < 0) Drafts.list.push(doc)
    relist()
    pump()
  }
  // One write at a time, for whichever draft waits: the open one, or one left
  // behind when the screen went to another agent.
  function pump() {
    if (writer.running || paused) return
    var d = Drafts.list.filter(function(x) { return x.again })[0]
    if (d === undefined) return
    var why = Drafts.refusal(d)
    if (why !== "" || d.theirs !== null) {
      d.again = false
      if (d === doc) { refuse(why !== "" ? why : clash()); moveOn() }
      else { d.why = why; Drafts.keep(d); relist() }
      pump()
      return
    }
    var args = ["write", d.name, "--line", "--json"]
    // A new Communal note is read by no agent unless the screen says; one in
    // an agent's own folder has no list of readers. A new note has no rev: the
    // daemon then refuses if one of that name exists.
    if (d.creating) {
      if (d.home === "communal") args = args.concat(["--readers", newReaders || "@none"])
    } else {
      args = args.concat(["--base", String(d.disk.rev)])
      var was = reading.readersArg(d.disk.readers)
      if (was !== "") args = args.concat(["--was", was])
    }
    Drafts.send(d, d.home !== "communal" ? [d.home] : (newReaders || "@none") === "@none" ? [] : null)
    writer.tag = d
    writer.input = JSON.stringify(d.sent.text) + "\n"
    writer.command = cli(d.home, args)
    writer.start()
    if (d === doc) paint(); else touch()
  }
  // A save has ended: judged once, on both streams, for the draft it was of.
  function saved(w, out, err) {
    var d = null
    try { d = JSON.parse(out) } catch (e) { d = null }
    var open = w === doc
    if (d !== null && typeof d.rev === "number") {
      Drafts.landed(w, d.rev, d.readers)
      if (open) {
        noteLoaded = true
        justSaved = !Drafts.unsaved(w)
        // A refusal of what was typed meanwhile stays said.
        if (justSaved || w.again || w.tried !== w.text) noteNote = ""
        paint()
        if (showHistory) loadHistory()
      }
    } else {
      var code = d !== null && d.error ? d.error.code : ""
      var changedSince = code === "changed" || err.indexOf("conflict:") === 0 || (w.creating && code === "name-taken")
      var noAnswer = code === "" && !/^(agentvoice|conflict:)/.test(err)
      Drafts.failed(w, noAnswer || (changedSince && !w.creating),
                    changedSince && w.creating ? "A note called " + w.name + " already exists, so yours was not saved."
                    : changedSince ? "Not saved: it changed since you opened it."
                    : "Not saved: " + (code !== "" ? String(d.error.message) : why(err)))
      if (open) {
        paint()
        noteNote = w.why
        // Who reads it now, and its rev.
        if (changedSince && w.creating) peek(w.name)
        else if (changedSince) read()
      }
    }
    relist()
    changed()
    pump()
    moveOn()
  }
  // Where the person was going, once nothing waits to be saved. Cleared with
  // the editor, so it is always the open note's.
  function moveOn() {
    if (saving) return
    var then = afterSave
    afterSave = null
    if (then === null) return
    if (noteNote === "Saving first…") noteNote = ""
    if (!unsaved) then()
  }
  // The note a new one's name belongs to already.
  function peek(name) {
    if (!creating) return
    if (peeker.running) { peeker.next = name; return }
    peeker.tag = { doc: doc, name: name, turn: doc.turn }
    peeker.command = cli(noteHome, ["show", name, "--json"])
    peeker.start()
  }
  function peeked(tag, out) {
    if (tag.doc !== doc || tag.turn !== doc.turn || !creating) return
    var d = null
    try { d = JSON.parse(out) } catch (e) { d = null }
    if (d === null) return
    if (d.error) {
      if (d.error.code === "not-found") { doc.lost = null; relist() }
      return
    }
    if (typeof d.rev !== "number" || typeof d.text !== "string") return
    var what = Drafts.learn(doc, { name: tag.name, text: d.text, rev: d.rev,
                                   readers: d.readers === undefined ? null : d.readers })
    if (what === "theirs" || !doc.creating) noteNote = ""
    paint()
    draftTick++
  }
  function keepMine() {
    if (conflictRev < 0) return
    Drafts.takeOver(doc)
    noteLoaded = true
    paint()
    save()
  }
  function reloadTheirs() {
    if (conflictRev < 0) return
    Drafts.giveUp(doc)                   // it is in hand: no read can fail in between
    noteLoaded = true; noteNote = ""
    paint()
    draftTick++
    read()
  }
  function setLock(on) {
    if (locker.running || noteName === "") return
    locker.tag = doc
    locker.command = cli(noteHome, [on ? "lock" : "unlock", noteName])
    locker.start()
  }
  function loadHistory() {
    if (noteName === "") return
    if (historian.running) { historian.again = true; return }
    historyFailed = false
    historian.tag = doc
    historian.command = cli(noteHome, ["history", noteName, "--json"])
    historian.start()
  }
  function view(version) {
    viewing = version
    viewingText = ""
    viewFailed = ""
    if (versioner.running) { versioner.again = true; return }
    versioner.tag = doc
    versioner.version = version
    versioner.command = cli(noteHome, ["version", noteName, version, "--json"])
    versioner.start()
  }
  function restore(version) {
    if (restorer.running || noteRev < 0) return
    if (unsaved || saving) { noteNote = "Save this note, or discard what you typed, before restoring."; return }
    restorer.tag = doc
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
      ed.answered(tag, out, err)
    }
  }
  NoteRun {
    id: writer
    onEnded: function(out, err) { ed.saved(tag, out, err) }
  }
  // What a command that gave no answer is said to have done.
  function why(err) { return err !== "" ? reading.err(err) : "the agentvoice command could not be run." }
  NoteRun {
    id: locker
    onEnded: function(out, err) {
      if (tag === ed.doc && (out === "" || err !== "")) ed.noteNote = "Not changed: " + ed.why(err)
      ed.changed()
    }
  }
  NoteRun {
    id: historian
    property bool again: false
    onEnded: function(out, err) {
      if (again) { again = false; Qt.callLater(ed.loadHistory); return }
      if (tag !== ed.doc) return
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
      if (tag !== ed.doc || version !== ed.viewing) return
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
      if (tag !== ed.doc) return
      var d = null
      try { d = JSON.parse(out) } catch (e) { d = null }
      if (d !== null && typeof d.rev === "number") { ed.viewing = ""; ed.noteNote = "Restored."; ed.read() }
      else if (err.indexOf("conflict:") === 0) ed.noteNote = "Not restored: it changed since it was read. Try again."
      else ed.noteNote = "Not restored: " + (d !== null && d.error ? String(d.error.message) : ed.why(err))
    }
  }
  NoteRun {
    id: peeker
    property string next: ""
    onEnded: function(out, err) {
      ed.peeked(tag, out)
      var name = next
      next = ""
      if (name !== "" && ed.creating && ed.doc.name === name) ed.peek(name)
    }
  }
  onPausedChanged: if (!paused) Qt.callLater(ed.pump)
  // A write dies with its page: nobody then knows whether it landed.
  Component.onDestruction: Drafts.abandon()

  // --- what it draws --------------------------------------------------------------
  Text {
    id: title
    width: parent.width
    visible: !ed.creating
    // Tab goes on from here, and never stops here by itself.
    activeFocusOnTab: activeFocus
    Accessible.role: Accessible.Heading
    Accessible.name: ed.noteName
    Rectangle {
      x: -Style.space(4)
      y: -Style.space(3)
      width: Math.min(title.paintedWidth, title.width) + Style.space(8)
      height: parent.height + Style.space(6)
      visible: title.activeFocus
      color: "transparent"
      radius: Style.cornerRadius
      border.width: 1
      border.color: Commons.Color.accent
    }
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
    onLoaded: ed.fillName(item)
    onActiveFocusChanged: {
      var box = [item][0]              // untyped: qmllint sees only a QObject
      if (activeFocus && box) box.forceActiveFocus(Qt.TabFocusReason)
    }
    sourceComponent: TextField {
      placeholderText: "name, like shopping-list"
      foreground: ed.foreground
      font.family: ed.fontFamily
      Accessible.name: "Name of the new note"
      enabled: !ed.saving               // a first save under way is of this name
      onTextChanged: ed.named(text)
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
    visible: ed.creating && ed.newHint !== "" && ed.conflictRev < 0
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
    enabled: ed.creating || ed.noteLoaded || ed.unsaved
    value: ed.compared
    maxLength: 20000
    cutOff: false
    minHeight: Style.space(140)
    editingHint: "Ctrl+S or click away saves"
    placeholder: ed.creating ? "What the note says" : ""
    foreground: ed.foreground
    fontFamily: ed.fontFamily
    Accessible.name: "Text of " + (ed.creating ? "the new note" : ed.noteName)
    onCommitted: ed.commit()
    onTextChanged: ed.typed()
    onEditingChanged: {
      if (editing) { ed.justSaved = false; return }
      ed.commit()
      Qt.callLater(ed.sync)              // a change that waited for the box
    }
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
    objectName: "conflictText"
    width: parent.width
    visible: ed.conflictText !== ""
    text: ed.conflictText
    textFormat: Text.PlainText
    wrapMode: Text.WordWrap
    color: Commons.Color.urgent
    font.family: ed.fontFamily
    font.pixelSize: Style.font.bodySmall
  }
  Text {
    objectName: "noteNote"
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
      onClicked: if (!ed.saving) ed.save()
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
      text: ed.unsaved && !ed.untried && !ed.saving ? "Discard and close" : "Close"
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
