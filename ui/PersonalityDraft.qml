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

  // The FileEditor. Its folder and file never change.
  property var editor: null
  readonly property string target: editor ? editor.target : ""
  readonly property string file: editor ? editor.file : ""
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

  // FileEditor, being destroyed with text it has not saved.
  function keep(forTarget, forFile, text, base) {
    Drafts.set(forTarget, forFile, text, base)
    // Text never tried is saved as before. Text a save already refused stays
    // here, and a file only partly read is never written.
    if (guard.editor && !guard.editor.holding && !guard.editor.partial && guard.folders)
      guard.folders.keep(forTarget, forFile, text, base)
  }

  function track() {
    var ed = guard.editor
    if (!ed || guard.pending || guard.target === "") return
    var t = ed.typed()
    if (t === null) {
      // Gone only once the box is seen to hold what the file does.
      if (ed.loaded && !ed.busy) Drafts.drop(guard.target, guard.file)
    } else if (ed.loaded || t !== "") {
      Drafts.set(guard.target, guard.file, t, ed.stamp)
    }
  }

  function restore() {
    var ed = guard.editor
    if (!ed || ed.busy || (guard.folders && guard.folders.busy)) return
    if (!ed.loaded) { ed.reload(); return }
    var d = Drafts.get(guard.target, guard.file)
    if (d === null || (ed.exists && d.text === ed.saved.trim())) {
      guard.pending = false
      Drafts.drop(guard.target, guard.file)
      return
    }
    ed.unsaved = d.text
    ed.holding = true
    if (d.base !== "" && d.base !== ed.stamp) {
      ed.conflictStamp = ed.stamp
      ed.note = "Changed outside Settings since you typed this, so it was not saved."
    } else {
      ed.note = "Not saved yet: this is what you typed earlier."
    }
    guard.pending = false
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
  }
  Timer {
    interval: 300
    repeat: true
    running: guard.pending
    onTriggered: guard.restore()
  }

  Text {
    width: parent.width
    visible: guard.pending
    wrapMode: Text.WordWrap
    textFormat: Text.PlainText
    text: "Your unsaved text is kept. It is put back once the file has been read."
    color: guard.foreground
    font.family: guard.fontFamily
    font.pixelSize: Style.font.bodySmall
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
