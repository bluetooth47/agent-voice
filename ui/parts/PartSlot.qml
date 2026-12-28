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
  readonly property string misfit: item === "" ? board.misfitOf(key) : ""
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
  readonly property var note: board.note !== null && board.note.item === item && board.note.key === key ? board.note : null
  // Refused: what was typed for it comes back to be put right.
  readonly property bool refused: note !== null && note.bad

  // "" draws the part.
  readonly property string instead: !Values.drawable(def) ? "unknown" : cannot !== "" ? "cannot"
                                    : settable && value === undefined ? "lost" : !fits && misfit === "" ? "odd" : ""

  function begin() { return board.begin(item, def) }
  function commit(value, began) { board.choose(forAgent, item, def, value, began) }
  function act() { board.act(item, def) }
  // Whether it is a rule and held: the report's word, never the file's.
  readonly property bool held: row.rule !== null && row.rule.held === "enforced"
  readonly property string tag: row.rule === null ? "" : held ? "enforced" : row.board.approved ? "not held" : "a rule"
  readonly property string tagTone: held ? "busy" : row.board.approved ? "alert" : "idle"
  readonly property string tagTip: held ? "Agent Voice blocks this. The agent can't get round it by itself."
                                   : row.board.approved ? "" : "Agent Voice holds it to this once you approve it, if its program can be held."
  // For a screen reader, beside the control's name.
  readonly property string spoken: [help, tag].filter(function(x) { return x !== "" }).join(" ")

  objectName: "part:" + key
  spacing: Style.space(6)
  topPadding: ruled ? Style.space(2) : 0
  bottomPadding: Style.space(2)

  Rectangle {
    visible: row.ruled
    width: parent.width
    height: Style.space(5)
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
  ActionButton {
    objectName: "again:" + row.key
    visible: row.misfit !== "" && row.def["default"] !== undefined && row.instead === ""
    width: Math.min(implicitWidth, parent.width)
    text: "Use what it starts with"
    accessibleName: text + " for " + row.label
    enabled: row.live
    bordered: true
    fontSize: Style.font.caption
    foreground: row.s.foreground
    accent: row.s.accent
    fontFamily: row.s.fontFamily
    onClicked: row.commit(row.def["default"], row.begin())
  }
  AppText {
    objectName: "note:" + row.key
    s: row.s
    tone: row.refused ? "alert" : "dim"
    text: row.note !== null ? (row.refused ? "Not changed. " : "") + row.note.why : ""
    Accessible.role: row.refused ? Accessible.AlertMessage : Accessible.StaticText
    Accessible.name: text
  }
}
