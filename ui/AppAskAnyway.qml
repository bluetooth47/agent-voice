import QtQuick
import qs.Commons

// "Let my agents ask it anyway": for an agent on a program that can't hold it
// to everything, where otherwise only the person may use it. On takes a yes to
// the whole of what it can't be held to, for this agent alone; off takes none.
Column {
  id: anyway

  required property var page
  required property var a
  readonly property var s: page.s
  readonly property var now: page.askAnywayOf(a)
  readonly property string program: s.programLabel(a.backend ? page.plain(a.backend.program) : "") || "its program"
  readonly property var entry: page.shownEntry(a.id)
  // Chosen, and Agent Voice has not said it took it yet.
  readonly property bool saving: now !== null && now.why === "" && entry !== null && !!entry.askAnyway !== now.on
  // The question as it was drawn when the switch was pressed.
  property var question: null
  property string said: ""

  width: parent ? parent.width : 0
  visible: now !== null
  spacing: Style.space(6)

  function flip() {
    said = ""
    if (now.on) { question = null; page.stopAskAnyway(a); return }
    var q = page.askAnywayQuestion(a)
    if (q === null) return
    if (q.why !== "") { said = q.why; return }
    question = q
    confirm.takeFocus()
  }
  // It asks about what stands on the page now, or not at all.
  readonly property bool stale: question !== null && !page.sameQuestion(question)
  onStaleChanged: if (stale) { question = null; said = "It changed since this was asked, so nothing was done. Look again." }

  ToggleRow {
    objectName: "askAnyway:" + anyway.a.id
    width: parent.width
    label: "Let my agents ask it anyway"
    hint: anyway.now === null ? "" : anyway.saving ? "Saving…"
          : anyway.now.on ? "Agents linked to it on the Crew map can ask it, one at a time. Each has a chat of its own with it. Yours sees the files it made for them, never what they said."
          : "Off: on " + anyway.program + " only you can use it."
    disabledReason: anyway.now !== null && !anyway.now.open ? "Not available yet." : ""
    checked: anyway.now !== null && anyway.now.on
    foreground: anyway.s.foreground
    accent: anyway.s.accent
    fontFamily: anyway.s.fontFamily
    onToggled: anyway.flip()
  }
  AppText { s: anyway.s; tone: "alert"; text: anyway.now !== null && anyway.now.open ? anyway.now.why : "" }
  AppText { objectName: "askAnywaySaid"; s: anyway.s; tone: "alert"; text: anyway.said }
  AppConfirm {
    id: confirm
    objectName: "askAnywayConfirm"
    s: anyway.s
    visible: anyway.question !== null
    words: "Let your agents ask " + (anyway.a.name || anyway.a.id) + " on " + anyway.program + "?"
    whole: anyway.question !== null ? anyway.question.text : ""
    confirmText: "Let them ask it"
    onConfirmed: { var q = anyway.question; anyway.question = null; anyway.said = anyway.page.allowAskAnyway(q) }
    onCancelled: anyway.question = null
    onClosed: anyway.page.focusCard()
  }
}
