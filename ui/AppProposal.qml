import QtQuick
import QtQuick.Controls as QQC
import qs.Commons
import qs.Commons as Commons
import qs.Ui
import "AgentTint.js" as AgentTint

// The change an application agent proposes when it is talked to: what the
// person was heard to say, each setting before and after, yes and no. Drawn on
// the agent's own page, or in the permission prompt when that page is not open.
//
// Every word comes from the daemon's card, which made it from the settings
// file, the saved choices and its own transcript; none of it is the agent's.
// Always plain text. Letting it do more takes a second yes, and the button
// that was under the pointer is then the no.
//
// The yes is for the pointer only, as on the permission card (CLAUDE.md, M29):
// the card can come up while somebody is typing, and no stray key may approve
// it. The no is reached by Tab.
Rectangle {
  id: card
  objectName: "appProposal"

  required property var s
  required property var agent
  // The card as `agentvoice pending` gives it, or null for none.
  property var request: null
  // The room in a standalone prompt. The settings page scrolls on its own.
  property real maxHeight: -1
  // A box of its own, on a page; the prompt is one already.
  property bool framed: true
  // "allow", "allow-loosen" (after its second confirm) or "deny".
  signal answered(string verdict)

  readonly property bool shown: request !== null && request.kind === "change" && agent && request.who === agent.id
  readonly property var rows: shown && Array.isArray(request.changes) ? request.changes : []
  readonly property bool loosens: shown && request.loosens === true
  readonly property string who: shown ? String(request.label || request.who) : ""
  readonly property bool one: rows.length === 1
  // The daemon hands the contents only to this overlay; without them there is
  // nothing to say yes to.
  readonly property bool readable: rows.length > 0
  property bool sure: false
  readonly property string mouseOnly: "Saying yes takes the mouse, so that no stray key can do it."
  onRequestChanged: {
    sure = false
    if (scroll) scroll.contentY = 0
  }
  onSureChanged: if (sure) scroll.showReason()

  // Who else will read the notes it makes, when that is what changes.
  readonly property string reader: {
    for (var i = 0; i < rows.length; i++) if (rows[i].reader) return String(rows[i].reader)
    return ""
  }

  readonly property string title: !readable ? who + " wants to change its settings"
    : who + " wants to change " + (one ? "a setting" : (["", "", "two", "three", "four", "five", "six", "seven", "eight", "nine"][rows.length] || rows.length) + " settings")
      + (request.itemLabel ? " for “" + request.itemLabel + "”" : "")

  // One value, or what comes and what goes in a list: names one by one, so a
  // comma in one never makes it two.
  function lines(row) {
    var out = []
    // By its length: a list inside a delegate's own data is no longer an Array.
    function each(verb, list) { for (var i = 0; list && typeof list !== "string" && i < list.length; i++) out.push({ verb: verb, value: String(list[i]) }) }
    each("Remove", row.removed)
    each("Add", row.added)
    // The new order too, when more changes than the ends of the list.
    for (var i = 0; row.order && i < row.order.length; i++) out.push({ verb: "Then " + (i + 1), value: String(row.order[i]) })
    return out
  }

  width: parent ? parent.width : 0
  visible: shown
  implicitHeight: shown ? inside.implicitHeight + inside.y * 2 : 0
  height: implicitHeight
  radius: Style.cornerRadius
  color: framed ? Commons.Util.alpha(s.accent, 0.05) : "transparent"
  border.width: framed ? 1 : 0
  border.color: Commons.Util.alpha(s.accent, 0.5)
  Accessible.role: Accessible.AlertMessage
  Accessible.name: title

  Column {
    id: inside
    x: card.framed ? Style.space(14) : 0
    y: card.framed ? Style.space(12) : 0
    width: parent.width - x * 2
    spacing: Style.space(10)

    Flickable {
      id: scroll
      width: parent.width
      // What the prompt leaves once the buttons and the clock have theirs.
      readonly property real room: card.maxHeight < 0 ? -1
          : Math.max(0, card.maxHeight - inside.y * 2 - actions.height - inside.spacing
                        - (clock.visible ? clock.height + inside.spacing : 0))
      readonly property bool cut: room >= 0 && contentHeight > room
      readonly property bool showMore: cut && room > more.implicitHeight + inside.spacing
      height: cut ? Math.max(0, room - (showMore ? more.implicitHeight + inside.spacing : 0)) : contentHeight
      contentWidth: width
      contentHeight: list.implicitHeight
      clip: true
      boundsBehavior: Flickable.StopAtBounds
      interactive: contentHeight > height
      function showReason() {
        Qt.callLater(function() { scroll.contentY = Math.min(why.y, Math.max(0, scroll.contentHeight - scroll.height)) })
      }
      activeFocusOnTab: interactive
      Accessible.name: "Proposed changes"
      Accessible.description: "Use Up, Down, Page Up, Page Down, Home or End to scroll."
      Keys.onPressed: function(event) {
        var end = Math.max(0, contentHeight - height)
        var y = contentY
        switch (event.key) {
        case Qt.Key_Up: y -= Style.space(24); break
        case Qt.Key_Down: y += Style.space(24); break
        case Qt.Key_PageUp: y -= height; break
        case Qt.Key_PageDown: y += height; break
        case Qt.Key_Home: y = 0; break
        case Qt.Key_End: y = end; break
        default: return
        }
        contentY = Math.max(0, Math.min(y, end))
        event.accepted = true
      }
      QQC.ScrollBar.vertical: QQC.ScrollBar { policy: scroll.interactive ? QQC.ScrollBar.AlwaysOn : QQC.ScrollBar.AsNeeded }
      // Where the keyboard is, when it is on the details.
      Rectangle {
        parent: scroll
        anchors.fill: parent
        visible: scroll.activeFocus
        color: "transparent"
        radius: Style.cornerRadius
        border.width: 1
        border.color: card.s.foreground
      }

      Column {
        id: list
        width: scroll.width - (card.maxHeight >= 0 ? Style.space(12) : 0)
        spacing: Style.space(4)
        AppText {
          objectName: "proposalSaid"
          s: card.s
          tone: "dim"
          text: card.shown && card.request.said ? "You said: " + card.request.said : ""
        }
        AppText { objectName: "proposalTitle"; s: card.s; font.pixelSize: Style.font.body; font.bold: true; text: card.title }
        AppText {
          // The words in the text colour, which every theme keeps readable; the
          // theme's red is too faint on the tint for something this small.
          objectName: "proposalLoosens"
          s: card.s
          font.bold: true
          text: card.loosens ? "⚠ This lets " + card.who + " do more than it can now. You are asked twice." : ""
        }

        Repeater {
          model: card.rows
          delegate: Column {
            id: row
            required property var modelData
            required property int index
            readonly property var parts: card.lines(modelData)
            // Paths that lead nowhere: a name that only looks like the one meant.
            readonly property var gone: { var out = []; for (var i = 0; modelData.missing && i < modelData.missing.length; i++) out.push(String(modelData.missing[i])); return out }
            // Side by side while there is room for both, else one above the other.
            readonly property bool wide: list.width > Style.space(420)
            width: list.width
            topPadding: Style.space(7)
            bottomPadding: Style.space(7)
            spacing: Style.space(3)
            Accessible.role: Accessible.StaticText
            Accessible.name: String(modelData.label) + ": "
              + (parts.length > 0 ? parts.map(function(p) { return p.verb + " " + p.value }).join(", ")
                                  : "now " + modelData.was + ", then " + modelData.now)
              + (modelData.loosens === true ? ". This lets it do more." : "")
              + (gone.length > 0 ? ". Not there now: " + gone.join(", ") : "")
              + (modelData.off ? ". Has no effect while " + modelData.off + " is off." : "")

            Rectangle {
              visible: row.index > 0
              width: parent.width
              height: 1
              y: 0
              color: Commons.Util.alpha(card.s.foreground, 0.12)
            }
            Grid {
              width: parent.width
              columns: row.wide ? 2 : 1
              columnSpacing: Style.space(16)
              rowSpacing: Style.space(2)
              // The mark beside the name, not under a list that may be long.
              Column {
                width: row.wide ? row.width * 0.42 : row.width
                spacing: Style.space(2)
                AppText { s: card.s; text: String(row.modelData.label) }
                AppText { s: card.s; font.bold: true; text: row.modelData.loosens === true ? "⚠ lets it do more" : "" }
                AppText { s: card.s; font.bold: true; text: row.gone.length > 0 ? "⚠ Not there now: " + row.gone.join(", ") : "" }
                AppText { s: card.s; tone: "dim"; text: row.modelData.off ? "Has no effect while “" + row.modelData.off + "” is off" : "" }
              }
              Column {
                id: values
                width: row.wide ? row.width * 0.58 - Style.space(16) : row.width
                spacing: Style.space(2)
                Repeater {
                  model: row.parts
                  delegate: Row {
                    required property var modelData
                    width: values.width
                    spacing: Style.space(8)
                    AppText { id: verb; s: card.s; tone: "dim"; width: implicitWidth; text: parent.modelData.verb }
                    AppText { s: card.s; font.bold: true; wrapMode: Text.WrapAnywhere; width: parent.width - verb.width - parent.spacing; text: parent.modelData.value }
                  }
                }
                // Before and after, each said to be which: a value that holds
                // an arrow of its own changes nothing about them.
                Row {
                  visible: row.parts.length === 0
                  width: values.width
                  spacing: Style.space(8)
                  AppText { id: now; s: card.s; tone: "dim"; width: Math.max(implicitWidth, then.implicitWidth); text: "Now" }
                  AppText { s: card.s; tone: "dim"; wrapMode: Text.WrapAnywhere; width: parent.width - now.width - parent.spacing; text: String(row.modelData.was) }
                }
                Row {
                  visible: row.parts.length === 0
                  width: values.width
                  spacing: Style.space(8)
                  AppText { id: then; s: card.s; tone: "dim"; width: now.width; text: "Then" }
                  AppText { s: card.s; font.bold: true; wrapMode: Text.WrapAnywhere; width: parent.width - then.width - parent.spacing; text: String(row.modelData.now) }
                }
              }
            }
          }
        }
        AppText {
          id: why
          objectName: "proposalWhy"
          s: card.s
          font.bold: true
          text: !card.shown ? ""
                : card.s.answerFailed ? card.s.answerNote
                : card.sure ? "⚠ Really let " + card.who + " do more than it can now?" + (card.reader !== "" ? " " + card.reader + " will be able to read every new note it makes." : "")
                : !card.s.mayAllow && !card.s.answered ? "It can't be changed from here: " + String(card.request.why || "this card was not handed to the Agent Voice panel") + "." : ""
        }
      }
    }
    AppText { id: more; s: card.s; tone: "dim"; visible: scroll.showMore; text: "Scroll to see all of it." }

    Flow {
      id: actions
      width: parent.width
      spacing: Style.space(8)
      Button {
        id: proposalYes
        objectName: "proposalYes"
        visible: card.readable && !card.sure
        text: card.one ? "Change it" : "Change them"
        fontFamily: card.s.fontFamily
        bordered: false
        foreground: AgentTint.readableInk(card.s.accent, Commons.Color.background)
        accent: card.s.accent
        enabled: card.s.mayAllow
        opacity: enabled ? 1 : 0.45
        Rectangle {
          z: -1
          anchors.fill: parent
          radius: Style.cornerRadius
          color: proposalYes.accent
        }
        onClicked: if (card.loosens) card.sure = true; else card.answered("allow")
      }
      ActionButton {
        objectName: "proposalNo"
        text: "Don't"
        accessibleName: "Don't change " + card.who + "'s settings"
        Accessible.description: card.readable ? card.mouseOnly : ""
        fontFamily: card.s.fontFamily
        bordered: true
        foreground: card.s.foreground
        accent: card.s.accent
        enabled: !card.s.answered
        opacity: enabled ? 1 : 0.45
        onClicked: card.answered("deny")
      }
      Button {
        objectName: "proposalSure"
        visible: card.readable && card.sure
        text: card.one ? "Change it anyway" : "Change them anyway"
        fontFamily: card.s.fontFamily
        bordered: true
        foreground: card.s.urgent
        accent: card.s.urgent
        enabled: card.s.mayAllow
        opacity: enabled ? 1 : 0.45
        onClicked: card.answered("allow-loosen")
      }
    }
    AppText {
      id: clock
      objectName: "proposalClock"
      s: card.s
      tone: "dim"
      text: !card.shown ? "" : card.s.answered ? (card.s.answerFailed ? "" : "Saving…")
            : (card.readable ? card.mouseOnly + " " : "") + "Doing nothing changes nothing." + (card.framed ? " This goes away in " + card.s.secondsLeft + " seconds." : "")
    }
  }
  Connections {
    target: card.s
    function onAnswerFailedChanged() {
      if (card.shown && card.s.answerFailed) scroll.showReason()
    }
  }
}
