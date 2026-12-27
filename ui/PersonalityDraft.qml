import QtQuick
import qs.Commons
import qs.Commons as Commons
import qs.Ui
import "PersonalityDrafts.js" as Drafts

// Keeps what was typed into one FileEditor that belongs to one folder for
// good (the Personality tab keeps an editor for each agent, so no editor is
// ever moved to another agent's file). While the editor holds text its file
// is not known to have, a copy is in PersonalityDrafts; an editor built
// later for the same file shows it again as unsaved. Nothing here saves by
// itself, except what FileEditor already did when destroyed. Writes go
// through the editor or `keeper`.
//
// Also the editor's `keeper`, and the two ways out of a save that failed.
Column {
  id: guard

  // The FileEditor, and its folder and file, which never change. Kept here
  // too because they are needed while the editor is being destroyed.
  property var editor: null
  property string target: ""
  property string file: ""
  // On screen: nothing is read for a draft otherwise.
  property bool active: false
  // The overlay's AgentFolders.
  property var folders: null
  // What a screen reader calls the box.
  property string boxName: ""
  property color foreground: Commons.Color.foreground
  property string fontFamily: Style.font.family

  // A draft from an earlier editor, not yet put back in the box. The box is
  // off until it is, so nothing typed can be mistaken for it.
  property bool pending: false

  width: parent ? parent.width : 300
  spacing: Style.space(6)

  // The page is going: save what no save has refused.
  function sendUntried() {
    var d = Drafts.get(guard.target, guard.file)
    if (d !== null && d.untried && !guard.pending && Drafts.alive())
      Drafts.saver.send(guard.target, guard.file, d.text, d.base)
  }
  // FileEditor, being destroyed with text and no write running.
  function keep(forTarget, forFile, text, base) {
    var ed = guard.editor
    var untried = ed !== null && !ed.holding && !ed.partial && ed.sentChars(text) <= ed.limit
    Drafts.set(forTarget, forFile, text, base, untried)
    if (untried && Drafts.alive()) Drafts.saver.send(forTarget, forFile, text, base)
  }
  // With a write running FileEditor calls nobody, and the write dies too.
  Component.onDestruction: sendUntried()

  function track() {
    var ed = guard.editor
    if (!ed || guard.pending || guard.target === "") return
    var t = ed.typed()
    if (t === null) {
      // Gone only once the box is seen to hold what the file does.
      if (ed.loaded && !ed.busy) Drafts.drop(guard.target, guard.file)
    } else if (ed.loaded || t !== "") {
      Drafts.set(guard.target, guard.file, t, ed.stamp,
                 !ed.partial && ed.conflictStamp === "" && ed.note === "" &&
                 ed.sentChars(t) <= ed.limit)
    }
  }

  // The keeper is still writing for this file.
  readonly property bool saving: guard.pending && Drafts.alive() &&
                                 Drafts.saver.waiting(guard.target, guard.file)
  // Tries, then less and less often while the file cannot be read.
  property int wait: 300
  function restore() {
    var ed = guard.editor
    if (!ed || ed.busy || (guard.folders && guard.folders.busy) ||
        (Drafts.alive() && Drafts.saver.waiting(guard.target, guard.file))) return
    var d = Drafts.get(guard.target, guard.file)
    if (d === null || (ed.loaded && ed.exists && d.text === ed.saved.trim())) {
      guard.pending = false
      Drafts.drop(guard.target, guard.file)
      return
    }
    if (!ed.loaded) {
      guard.wait = Math.min(10000, guard.wait * 2)
      ed.reload()
      return
    }
    ed.unsaved = d.text
    ed.holding = true
    // Typed before the file was ever read counts as typed against no file.
    var base = d.base !== "" ? d.base : "missing"
    if (base !== ed.stamp) {
      // The stamp goes back to the one the text was typed against, as after
      // a refused save: only Keep mine may write over what is there now.
      ed.conflictStamp = ed.stamp
      ed.stamp = base
      ed.note = "Changed outside Settings since you typed this, so it was not saved."
    } else {
      ed.note = "Not saved yet: this is what you typed earlier."
    }
    guard.pending = false
    // Held now, so it no longer counts as never tried.
    guard.track()
  }
  // The draft's text, while the box cannot show it.
  readonly property string waitingText: {
    if (!guard.pending) return ""
    var d = Drafts.get(guard.target, guard.file)
    return d === null ? "" : d.text
  }

  function nameBox(node) {
    if (!node) return false
    if (node.placeholderText !== undefined && node.textFormat !== undefined) {
      node.Accessible.name = guard.boxName
      return true
    }
    var kids = []
    var list = node.children || []
    for (var i = 0; i < list.length; i++) kids.push(list[i])
    if (node.contentItem) kids.push(node.contentItem)
    for (var k = 0; k < kids.length; k++)
      if (nameBox(kids[k])) return true
    return false
  }
  onBoxNameChanged: nameBox(guard.editor)

  Component.onCompleted: {
    target = editor.target
    file = editor.file
    Drafts.keeper(guard.folders)
    pending = Drafts.get(target, file) !== null
    nameBox(guard.editor)
  }

  Connections {
    target: guard.editor
    function onCurrentChanged() { guard.track() }
    function onHoldingChanged() { guard.track() }
    function onUnsavedChanged() { guard.track() }
    function onSavedChanged() { guard.track() }
    function onStampChanged() { guard.track() }
    function onBusyChanged() { guard.track() }
    // Set after `holding` when a save is refused: without these a refused
    // text would still count as never tried.
    function onNoteChanged() { guard.track() }
    function onConflictStampChanged() { guard.track() }
  }
  Timer {
    interval: guard.wait
    repeat: true
    running: guard.pending && guard.active
    onTriggered: guard.restore()
  }

  Column {
    width: parent.width
    visible: guard.pending
    spacing: Style.space(6)
    Text {
      width: parent.width
      wrapMode: Text.WordWrap
      textFormat: Text.PlainText
      text: "Not saved yet. Your text is kept here, and goes back into the box once the " +
            "file has been read:"
      color: guard.foreground
      font.family: guard.fontFamily
      font.pixelSize: Style.font.bodySmall
    }
    TextEdit {
      width: parent.width
      readOnly: true
      selectByMouse: true
      activeFocusOnTab: true
      wrapMode: TextEdit.Wrap
      textFormat: TextEdit.PlainText
      text: guard.waitingText
      color: guard.foreground
      font.family: guard.fontFamily
      font.pixelSize: Style.font.body
      Accessible.name: "Your unsaved text for " + guard.boxName
    }
    Text {
      width: parent.width
      visible: guard.saving
      wrapMode: Text.WordWrap
      textFormat: Text.PlainText
      text: "It is being saved now, so it cannot be discarded."
      color: guard.foreground
      font.family: guard.fontFamily
      font.pixelSize: Style.font.bodySmall
    }
    DangerButton {
      text: "Discard what I typed"
      question: "Discard what you typed? It is saved nowhere else."
      confirmText: "Discard"
      maxWidth: guard.width
      // A write already on its way cannot be called back.
      enabled: !guard.saving
      foreground: guard.foreground
      fontFamily: guard.fontFamily
      onConfirmed: {
        Drafts.drop(guard.target, guard.file)
        guard.pending = false
      }
    }
  }

  // A save that failed, other than a conflict (FileEditor offers Keep mine
  // and Reload for that): the box alone would not try again.
  Flow {
    width: parent.width
    visible: guard.editor !== null && guard.editor.holding && !guard.editor.busy &&
             guard.editor.conflictStamp === "" && guard.editor.note !== ""
    spacing: Style.space(8)
    ActionButton {
      text: "Save again"
      bordered: true
      focusable: true
      // Saving before the file is read would have no version to check against.
      enabled: guard.editor !== null && guard.editor.loaded
      foreground: guard.foreground
      fontFamily: guard.fontFamily
      onClicked: guard.editor.save(guard.editor.current.trim())
    }
    DangerButton {
      text: "Discard what I typed"
      question: "Discard what you typed? It is saved nowhere else."
      confirmText: "Discard"
      maxWidth: guard.width
      foreground: guard.foreground
      fontFamily: guard.fontFamily
      onConfirmed: guard.editor.showTheirs()
    }
  }
}
