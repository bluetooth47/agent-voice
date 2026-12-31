import QtQuick
import qs.Commons
import ".."
import "values.js" as Values

// `job-list`: what it is doing now, each with a stop. The one picked has its
// settings under the list. Labels come from what is watched, states from Agent
// Voice; neither is ever the agent's word.
Column {
  id: part

  required property var slot
  readonly property var board: slot.board
  readonly property var jobs: board.jobs
  readonly property string stamp: JSON.stringify(jobs.list.map(function(j) { return j.id }))
  readonly property var ids: JSON.parse(stamp)
  onStampChanged: keeper.rebuilt()

  function tells(j) {
    var by = Values.list(j.where), v = j.values && typeof j.values === "object" ? j.values : {}
    var to = [by.indexOf("desktop") >= 0 ? "this computer" : "", by.indexOf("phone") >= 0 ? "phone" : ""].filter(function(x) { return x !== "" })
    return (to.length > 0 ? "tells you on " + to.join(" and ") : "tells you nowhere")
           + (v.quietOn === true && Values.isList(v.quiet) ? " · quiet " + v.quiet[0] + " to " + v.quiet[1] : "")
  }

  width: parent ? parent.width : 0
  spacing: Style.space(6)

  // Kept with no label too: "Stopped" and its Undo stand on it.
  PartHead { slot: part.slot; help: part.jobs.list.length > 0 ? part.slot.help : "" }
  AppText {
    objectName: "jobsWhy"
    s: part.slot.s
    tone: "alert"
    text: part.jobs.state === "ok" ? "" : "The list can't be read (" + (part.jobs.why || "Agent Voice did not say why") + "), so nothing on it is being watched."
  }
  AppText { s: part.slot.s; text: part.jobs.state !== "ok" || part.jobs.list.length > 0 ? "" : Values.plain(part.slot.def.empty) }
  AppText {
    s: part.slot.s
    tone: "dim"
    text: part.jobs.state !== "ok" || part.jobs.list.length > 0 || !part.board.approved ? ""
          : Values.plain(part.board.agent.say) !== "" ? "Add one here, or say “" + part.board.agent.say + "”" : "Add one here."
  }
  Column {
    id: listed
    width: parent.width
    spacing: Style.space(4)
    visible: part.ids.length > 0
    Repeater {
      id: made
      model: part.ids
      delegate: Rectangle {
        id: job
        required property string modelData
        required property int index
        readonly property var j: part.board.itemRow(modelData) || ({ label: "", state: "", tone: "idle", rev: -1 })
        readonly property bool on: part.board.item === modelData
        readonly property bool wrong: j.tone === "problem"
        readonly property bool nowhere: Values.list(j.where).length === 0
        readonly property bool narrow: width < Style.space(420)
        // Hardly any room: Stop goes under the words.
        readonly property bool tiny: width < Style.space(240)
        readonly property color fg: part.slot.s.foreground
        objectName: "job:" + modelData
        width: parent.width
        height: (tiny ? left.implicitHeight + Style.space(6) + stop.height : Math.max(left.implicitHeight, stop.height)) + Style.space(12)
        radius: Style.cornerRadius
        color: on ? Qt.rgba(part.slot.s.accent.r, part.slot.s.accent.g, part.slot.s.accent.b, 0.13) : "transparent"
        border.width: activeFocus ? 2 : 1
        border.color: activeFocus ? part.slot.s.accent : on ? Qt.rgba(part.slot.s.accent.r, part.slot.s.accent.g, part.slot.s.accent.b, 0.5) : Qt.rgba(fg.r, fg.g, fg.b, 0.13)

        activeFocusOnTab: true
        onActiveFocusChanged: if (activeFocus) keeper.at(index)
        Accessible.role: Accessible.RadioButton
        Accessible.name: "Settings for " + Values.plain(j.label)
        Accessible.description: [Values.plain(j.state), about.text].join(". ")
        Accessible.checkable: true
        Accessible.checked: on
        Accessible.focusable: true
        Accessible.onPressAction: part.board.itemPicked(modelData)
        Keys.onSpacePressed: part.board.itemPicked(modelData)
        Keys.onReturnPressed: part.board.itemPicked(modelData)
        Keys.onEnterPressed: part.board.itemPicked(modelData)

        MouseArea {
          anchors.fill: parent
          cursorShape: Qt.PointingHandCursor
          onClicked: { job.forceActiveFocus(); part.board.itemPicked(job.modelData) }
        }
        Rectangle {
          id: dot
          x: Style.space(8)
          anchors.verticalCenter: parent.verticalCenter
          width: Style.space(7)
          height: width
          radius: width / 2
          color: job.wrong ? part.slot.s.urgent : job.j.tone === "active" ? part.slot.s.accent : "transparent"
          border.width: 1
          border.color: job.wrong ? part.slot.s.urgent : job.j.tone === "active" ? part.slot.s.accent : part.slot.s.dim
        }
        Column {
          id: left
          x: dot.x + dot.width + Style.space(10)
          width: (job.tiny ? parent.width : job.narrow ? stop.x : right.x) - x - Style.space(10)
          y: job.tiny ? Style.space(6) : (parent.height - height) / 2
          spacing: Style.space(2)
          AppText { s: part.slot.s; font.pixelSize: Style.font.body; text: Values.plain(job.j.label) }
          AppText { s: part.slot.s; tone: job.wrong ? "alert" : ""; text: job.narrow ? Values.plain(job.j.state) : "" }
          AppText {
            id: about
            s: part.slot.s
            tone: job.nowhere ? "alert" : "dim"
            text: [Values.plain(job.j.until), "asked by " + (job.j.by === "you" ? "you" : part.board.who(Values.plain(job.j.by))), part.tells(job.j)].filter(function(x) { return x !== "" }).join(" · ")
          }
          AppText { s: part.slot.s; tone: "dim"; text: job.narrow ? right.since : "" }
        }
        Column {
          id: right
          readonly property string since: job.j.since > 0 ? "watching for " + Values.span(part.board.now - job.j.since) : ""
          visible: !job.narrow
          width: Math.min(Math.max(how.implicitWidth, long.implicitWidth), job.width * 0.35)
          x: stop.x - width - Style.space(10)
          anchors.verticalCenter: parent.verticalCenter
          spacing: Style.space(2)
          AppText { id: how; s: part.slot.s; tone: job.wrong ? "alert" : ""; horizontalAlignment: Text.AlignRight; font.pixelSize: Style.font.body; text: Values.plain(job.j.state) }
          AppText { id: long; s: part.slot.s; tone: "dim"; horizontalAlignment: Text.AlignRight; text: right.since }
        }
        AppButton {
          id: stop
          objectName: "stop:" + job.modelData
          x: job.tiny ? left.x : parent.width - width - Style.space(8)
          y: job.tiny ? parent.height - height - Style.space(6) : (parent.height - height) / 2
          text: Values.plain(part.slot.def.stop) || "Stop"
          accessibleName: text + ": " + Values.plain(job.j.label)
          enabled: part.slot.canAct
          fontSize: Style.font.caption
          verticalPadding: Style.space(3)
          horizontalPadding: Style.space(7)
          ink: part.slot.s.foreground
          accent: part.slot.s.accent
          fontFamily: part.slot.s.fontFamily
          onActiveFocusChanged: if (activeFocus) keeper.at(job.index)
          onClicked: part.board.stop(job.modelData, part.slot.def, job.j.rev)
        }
      }
    }
  }
  FocusKeeper {
    id: keeper
    list: listed
    rowAt: function(i) { return made.itemAt(i) }
    after: adder.button
  }
  Adder {
    id: adder
    slot: part.slot
    visible: part.jobs.state === "ok"
    label: Values.plain(part.slot.def.add) || "Watch something"
    hint: "What to watch, such as the download in Firefox"
    okText: "Start watching"
    check: function(t) {
      if (part.board.tellWhy !== "") return { why: part.board.tellWhy }
      var got = Values.oneLine(t, 500); return got.value === "" ? { why: "Say what to watch first." } : got
    }
    onSent: function(v) { last = ""; part.board.added(v) }
  }
}
