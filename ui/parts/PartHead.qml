import QtQuick
import qs.Commons
import ".."

// What a setting is: its label, whether it is held to it, a short word on the
// right, and the one line that explains it. "Saved" and its Undo stand here
// too, in room that is there anyway: a save moves nothing on the page.
Item {
  id: head

  required property var slot
  property string aside: ""
  property string help: slot.help
  property string label: slot.label
  property alias asideItem: right.data
  readonly property var s: slot.s

  width: parent ? parent.width : 0
  implicitHeight: stack.implicitHeight
  height: implicitHeight

  Column {
    id: stack
    width: parent.width
    spacing: Style.space(3)
    Item {
      id: line
      width: parent.width
      height: Math.max(words.implicitHeight, right.height)
      Flow {
        id: words
        width: parent.width - (right.width > 0 ? right.width + Style.space(8) : 0)
        anchors.verticalCenter: parent.verticalCenter
        spacing: Style.space(8)
        AppText {
          id: named
          s: head.s
          width: Math.min(implicitWidth, parent.width)
          height: Math.max(implicitHeight, tag.visible ? tag.implicitHeight : 0)
          verticalAlignment: Text.AlignVCenter
          font.pixelSize: Style.font.body
          font.bold: true
          text: head.label
          opacity: mark.place === "over" && !helped.visible ? 0 : 1
        }
        RuleTag {
          id: tag
          objectName: "tag:" + head.slot.key
          s: head.s
          text: head.slot.tag
          tone: head.slot.tagTone
          tooltip: head.slot.tagTip
          width: Math.min(implicitWidth, parent.width)
          opacity: mark.place === "tag" ? 0 : 1
        }
      }
      Item {
        id: right
        anchors.right: parent.right
        anchors.verticalCenter: parent.verticalCenter
        width: childrenRect.width
        height: childrenRect.height
        AppText { s: head.s; tone: "dim"; width: implicitWidth; text: head.aside }
      }
    }
    AppText {
      id: helped
      s: head.s
      tone: "dim"
      text: head.help
      opacity: mark.place === "over" ? 0 : 1
    }
  }

  // Over the head and not in it: beside the label where that has room, else
  // at the end of the help, else for as long as it lasts in the place of the
  // tag or, with no tag, of the help (the label, where there is none).
  Row {
    id: mark
    objectName: "saved:" + head.slot.key
    readonly property string said: head.slot.note !== null && !head.slot.note.bad ? head.slot.note.why.split(/\.\s/)[0].replace(/\.$/, "") : ""
    readonly property bool shown: said !== "" || tardy.slow
    readonly property real natural: word.natural + (undo.visible ? undo.implicitWidth + spacing : 0)
    readonly property real wordsEnd: named.implicitWidth + (tag.visible ? tag.implicitWidth + words.spacing : 0) + words.spacing
    readonly property bool oneLine: wordsEnd - words.spacing <= words.width
    readonly property real least: undo.visible ? undo.implicitWidth : Math.min(word.natural, Style.space(60))
    readonly property string place: !shown ? ""
        : head.label !== "" && oneLine && wordsEnd + natural <= words.width ? "words"
        : helped.visible && helped.lineCount === 1 && helped.implicitWidth + Style.space(10) + least <= head.width ? "help"
        : head.label !== "" && oneLine && wordsEnd + least <= words.width ? "words"
        : tag.visible ? "tag" : "over"
    readonly property real room: place === "words" ? words.width - wordsEnd
        : place === "help" ? head.width - helped.implicitWidth - Style.space(10)
        : place === "tag" ? Math.max(least, words.width - tag.x) : head.width
    visible: shown
    spacing: Style.space(8)
    x: place === "words" ? wordsEnd : place === "help" ? helped.implicitWidth + Style.space(10) : place === "tag" ? tag.x : 0
    y: place === "over" && helped.visible ? helped.y : place === "help" ? helped.y + (helped.height - height) / 2
        : line.y + words.y + (place === "tag" ? tag.y + (tag.height - height) / 2 : (named.height - height) / 2)
    AppText {
      id: word
      readonly property real natural: implicitWidth
      s: head.s
      tone: "dim"
      maximumLineCount: 1
      wrapMode: Text.NoWrap
      elide: Text.ElideRight
      readonly property real spare: mark.room - (undo.visible ? undo.implicitWidth + mark.spacing : 0)
      width: Math.max(0, Math.min(implicitWidth, spare))
      visible: text !== "" && spare > Style.space(30)
      text: mark.said !== "" ? "✓ " + mark.said : tardy.slow ? "saving…" : ""
      Accessible.role: Accessible.StaticText
      Accessible.name: mark.said
    }
    TextLink {
      id: undo
      objectName: "undo:" + head.slot.key
      visible: mark.said !== "" && head.slot.board.canUndo
      enabled: head.slot.board.canAct
      opacity: enabled ? 1 : 0.55
      lit: true
      font.pixelSize: Style.font.bodySmall
      font.family: head.s.fontFamily
      color: head.s.accent
      text: head.slot.board.out !== null ? "Undo (waiting…)" : "Undo"
      accessibleName: text + ": " + head.label + ". " + mark.said
      foreground: head.s.foreground
      accent: head.s.accent
      onActivated: head.slot.board.undo(head.slot.item, head.slot.key)
      // Gone with the keyboard on it: back to the setting itself.
      onVisibleChanged: if (!visible && activeFocus) Qt.callLater(head.slot.giveBack)
    }
  }
  // Only when it takes a while: most saves are over before it is read.
  readonly property bool waiting: slot.waiting
  onWaitingChanged: { tardy.slow = false; if (waiting) tardy.restart(); else tardy.stop() }
  Timer { id: tardy; property bool slow: false; interval: 500; onTriggered: slow = true }
}
