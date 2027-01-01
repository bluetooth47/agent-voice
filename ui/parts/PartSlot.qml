import QtQuick
import qs.Commons
import ".."
import "values.js" as Values

// One setting's place in its box: the line above it, the part that draws it,
// and under it whatever there is to say about it. Which file draws which part
// is the table here; the file's own word picks from it and names nothing else.
Column {
  id: row

  required property var board
  // The part as the settings file has it.
  required property var def
  property string item: ""
  // The agent this was built for.
  property string forAgent: ""
  property bool ruled: false

  readonly property var s: board.s
  readonly property string key: String(def.key)
  readonly property string label: Values.plain(def.label)
  readonly property string help: Values.plain(def.help)
  readonly property var value: board.shown(item, def)
  readonly property string misfit: item === "" && board.preview === null ? board.misfitOf(key) : ""
  readonly property string cannot: board.cannotOf(item, key)
  readonly property bool settable: !Values.bare(def)
  readonly property bool fits: !settable || Values.fits(def, value)
  readonly property var rule: board.ruleOf(key)
  readonly property bool live: board.live
  // For every control, in place of its own: off is quieter and still read,
  // since this is what the person approves.
  readonly property real strength: board.faded ? 0.7 : 1
  readonly property bool canAct: board.canAct
  readonly property bool waiting: settable && board.pickOf(item, key) !== null && (board.starting || !Values.same(board.savedValue(item, key), value))
  readonly property var note: board.note !== null && board.note.item === item && board.note.key === key ? board.note
                              : board.saved !== null && board.saved.item === item && board.saved.key === key ? board.saved : null
  // Refused: what was typed for it comes back to be put right.
  readonly property bool refused: note !== null && note.bad

  // It asks a second time before this one is changed.
  readonly property bool questioned: board.saysQuestion && board.asked.item === item && board.asked.key === key
  readonly property bool sent: board.out !== null && board.out.item === item && board.out.key === key
  // Answered: the keyboard goes back to the setting, unless it has gone on.
  onQuestionedChanged: if (!questioned) Qt.callLater(row.giveBack)
  function giveBack() {
    var now = row.Window.activeFocusItem
    if (now && now.visible && now.activeFocusOnTab === true) return
    var it = firstStop(drawing)
    if (it) it.forceActiveFocus()
  }
  function firstStop(item) {
    if (!item || item.visible === false || item.enabled === false) return null
    if (item.activeFocusOnTab === true) return item
    var kids = item.children || []
    for (var i = 0; i < kids.length; i++) { var hit = firstStop(kids[i]); if (hit) return hit }
    return null
  }

  // "" draws the part.
  readonly property string instead: !Values.drawable(def) ? "unknown" : cannot !== "" ? "cannot"
                                    : settable && value === undefined ? "lost" : !fits && misfit === "" ? "odd" : ""

  function begin() { return board.begin(item, def) }
  function commit(value, began) { board.choose(forAgent, item, def, value, began) }
  function act() { board.act(item, def) }
  // Whether it is a rule and held: the report's word, never the file's.
  // A stopped agent is held to nothing now, and nothing is wrong with a rule
  // that would be: it is named a rule, not said to be loose.
  readonly property bool resting: !board.approved || (row.rule !== null && row.rule.held === "enforced"
      && !!((board.agent.hold && board.agent.hold.state === "held") || (board.agent.ready && board.agent.ready.ok === false)))
  readonly property bool held: !resting && row.rule !== null && row.rule.held === "enforced"
  readonly property string tag: row.rule === null ? "" : held ? "enforced" : resting ? "a rule" : "not held"
  readonly property string tagTone: held ? "held" : resting ? "idle" : "alert"
  readonly property string tagTip: held ? "Agent Voice blocks this. The agent can't get round it by itself."
                                   : !row.board.approved ? "Agent Voice holds it to this once you approve it, if its program can be held."
                                   : resting ? "Agent Voice holds it to this when it runs." : ""
  // For a screen reader, beside the control's name.
  readonly property string spoken: [help, tag].filter(function(x) { return x !== "" }).join(" ")

  objectName: "part:" + key
  spacing: Style.space(7)
  topPadding: ruled ? Style.space(4) : 0
  bottomPadding: Style.space(4)

  Rectangle {
    visible: row.ruled
    width: parent.width
    height: Style.space(7)
    color: "transparent"
    Rectangle { width: parent.width; height: 1; color: Qt.rgba(row.s.foreground.r, row.s.foreground.g, row.s.foreground.b, 0.12) }
  }
  Loader {
    id: drawing
    width: parent.width
    sourceComponent: row.instead !== "" ? noPart
                     : ({ "switch": switchPart, "choice": choicePart, "menu": menuPart, "slider": sliderPart, "number": numberPart,
                          "path-list": pathListPart, "folder": folderPart, "text": textPart, "text-list": textListPart,
                          "note-list": noteListPart, "time-range": timeRangePart, "schedule": schedulePart, "table": tablePart,
                          "status": statusPart, "button": buttonPart, "job-list": jobListPart, "info": infoPart, "picture": picturePart })[row.def.part]
  }
  Component { id: noPart; UnknownPart { slot: row } }
  Component { id: switchPart; SwitchPart { slot: row } }
  Component { id: choicePart; ChoicePart { slot: row } }
  Component { id: menuPart; MenuPart { slot: row } }
  Component { id: sliderPart; SliderPart { slot: row } }
  Component { id: numberPart; NumberPart { slot: row } }
  Component { id: pathListPart; PathListPart { slot: row } }
  Component { id: folderPart; FolderPart { slot: row } }
  Component { id: textPart; TextPart { slot: row } }
  Component { id: textListPart; TextListPart { slot: row } }
  Component { id: noteListPart; NoteListPart { slot: row } }
  Component { id: timeRangePart; TimeRangePart { slot: row } }
  Component { id: schedulePart; SchedulePart { slot: row } }
  Component { id: tablePart; TablePart { slot: row } }
  Component { id: statusPart; StatusPart { slot: row } }
  Component { id: buttonPart; ButtonPart { slot: row } }
  Component { id: jobListPart; JobListPart { slot: row } }
  Component { id: infoPart; InfoPart { slot: row } }
  Component { id: picturePart; PicturePart { slot: row } }

  // A rule that is not held, in the report's words. Before approval the card
  // above says what its program can hold; and where the choices are what is
  // wrong, the page says that once, for all of them.
  AppText {
    s: row.s
    tone: "alert"
    text: row.rule !== null && row.rule.held !== "enforced" && row.board.approved && row.board.choiceState === "ok" ? "Not held: " + (Values.plain(row.rule.why).slice(0, 300) || "Agent Voice did not say why") + "." : ""
  }
  // What was saved no longer fits. Its own start is always one press away,
  // for a value no control can put right.
  AppText { s: row.s; tone: "alert"; text: row.misfit !== "" && row.instead === "" ? "Choose this again: " + row.misfit + "." : "" }
  AppButton {
    objectName: "again:" + row.key
    visible: row.misfit !== "" && row.def["default"] !== undefined && row.instead === ""
    width: Math.min(implicitWidth, parent.width)
    text: "Use what it starts with"
    accessibleName: text + " for " + row.label
    enabled: row.live
    fontSize: Style.font.caption
    ink: row.s.foreground
    accent: row.s.accent
    fontFamily: row.s.fontFamily
    onClicked: row.commit(row.def["default"], row.begin())
  }
  AppText {
    objectName: "note:" + row.key
    s: row.s
    tone: row.refused ? "alert" : ""
    // Saved is said in the setting's own head (PartHead), where it moves nothing.
    // All there is to say after that, such as a path that is not there, is here.
    text: row.note === null ? "" : row.refused ? (row.note.unsure === true ? "" : "Not changed. ") + row.note.why : more(row.note.why)
    function more(why) { var end = why.search(/\.\s/); return end < 0 ? "" : why.slice(end + 1).trim() }
    Accessible.role: row.refused ? Accessible.AlertMessage : Accessible.StaticText
    Accessible.name: text
  }
  StayPut {
    id: room
    property bool yes: false
    s: row.s
    showing: row.questioned
    // Only what Agent Voice has answered: while it is out, that it is.
    words: !yes ? "Nothing was changed." : row.sent ? "Saving…" : row.refused ? row.note.unsure === true ? "What came of it is above." : "That was refused. Why is above." : row.note !== null ? "Changed." : "No answer came back. What shows here is what is saved."
    Loader {
      width: parent.width
      active: row.questioned
      // Cancel has the keyboard, once there is a place for it on the page.
      onLoaded: Qt.callLater(function() { if (item) (item as AppConfirm).takeFocus() })
      sourceComponent: AppConfirm {
        objectName: "appConfirm"
        s: row.s
        words: row.board.question !== null ? row.board.question.words : ""
        rows: row.board.question !== null ? row.board.question.rows : []
        confirmText: row.board.question !== null ? row.board.question.confirmText : ""
        onConfirmed: { room.yes = true; row.board.answer(row.item, row.key, true) }
        onCancelled: { room.yes = false; row.board.answer(row.item, row.key, false) }
      }
    }
  }
}
