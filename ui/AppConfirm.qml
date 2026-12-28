import QtQuick
import qs.Commons

// The second question before an application agent is let do more, or its
// choices are thrown away: what it can do now beside what it could then.
// Cancel has the keyboard, so an Enter meant for something else changes
// nothing. The words and the token are the daemon's; nothing goes on without
// onConfirmed.
Rectangle {
  id: ask

  required property var s
  property string words: ""
  // [{ label, was, now }], already in words.
  property var rows: []
  // Text the person is agreeing to: all of it, never cut.
  property string whole: ""
  property string confirmText: "Change it anyway"
  signal confirmed()
  signal cancelled()
  // It went away with the keyboard on it.
  signal closed()

  function takeFocus() { cancel.forceActiveFocus() }
  onVisibleChanged: if (!visible && (cancel.activeFocus || go.activeFocus)) closed()

  width: parent ? parent.width : 0
  height: visible ? inside.implicitHeight + Style.space(20) : 0
  radius: Style.cornerRadius
  color: Qt.rgba(s.urgent.r, s.urgent.g, s.urgent.b, 0.08)
  border.width: 1
  border.color: Qt.rgba(s.urgent.r, s.urgent.g, s.urgent.b, 0.5)
  Accessible.role: Accessible.AlertMessage
  Accessible.name: words
  Keys.onEscapePressed: ask.cancelled()

  Column {
    id: inside
    x: Style.space(12)
    y: Style.space(10)
    width: parent.width - x * 2
    spacing: Style.space(6)
    AppText { s: ask.s; font.pixelSize: Style.font.body; font.bold: true; text: ask.words }
    AppText { objectName: "appConfirmWhole"; s: ask.s; text: ask.whole }
    Repeater {
      model: ask.rows
      // One entry a line, so two paths never read as one.
      delegate: Column {
        id: row
        required property var modelData
        width: inside.width
        AppText { s: ask.s; font.bold: true; text: row.modelData.label }
        AppText { s: ask.s; text: "Now:\n" + row.modelData.was.replace(/^/gm, "   ") }
        AppText { s: ask.s; text: "Then:\n" + row.modelData.now.replace(/^/gm, "   ") }
      }
    }
    Flow {
      width: parent.width
      spacing: Style.space(8)
      ActionButton {
        id: cancel
        objectName: "appConfirmCancel"
        text: "Cancel"
        bordered: true
        foreground: ask.s.foreground
        accent: ask.s.accent
        fontFamily: ask.s.fontFamily
        onClicked: ask.cancelled()
        KeyNavigation.right: go
      }
      ActionButton {
        id: go
        objectName: "appConfirmGo"
        text: ask.confirmText
        accessibleName: ask.confirmText + ": " + ask.words
        bordered: true
        foreground: ask.s.urgent
        accent: ask.s.urgent
        fontFamily: ask.s.fontFamily
        onClicked: ask.confirmed()
        KeyNavigation.left: cancel
      }
    }
  }
}
