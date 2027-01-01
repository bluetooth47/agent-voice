import QtQuick
import Quickshell.Io
import qs.Commons
import qs.Ui

// The one list of what waits for the person ("hold and show", daemon/hold.py):
// approvals, levels, links, switches and rules nobody confirmed on these pages.
// Also the first list there is, after an upgrade or when the record of what
// they confirmed is gone (`held.state` first, lost): then it says so, and that
// nothing is lost.
//
// One group for each agent, the riskiest line first (the report's order), with
// its links and its switches gathered into a line each: a list nobody can take
// in protects nothing. Every word is the daemon's. An id stands beside a name,
// so an entry made to look like a familiar agent shows what it is.
//
// What the person confirms is what is drawn: each id goes with the digest its
// row carried, and one that changed meanwhile is refused as a whole.
//
//   HeldList { s: page.s; held: page.report.hold; onSettled: page.refresh() }
Rectangle {
  id: box

  required property var s
  // The report's `hold`: { state, why, limit, changes }.
  property var held: null
  signal settled()
  // As the Application Agents page draws its boxes; off, as setup always had it.
  property bool raised: false
  component Words: AppText {
    s: box.s
    font.pixelSize: box.raised ? Style.font.bodySmall : Style.font.caption
    lineHeight: box.raised ? 1.12 : 1
    dimness: box.raised ? 0.72 : 0.6
  }

  readonly property var rows: held && Array.isArray(held.changes) ? held.changes : []
  readonly property bool first: held !== null && (held.state === "first" || held.state === "lost")
  // A new install, with nothing on it but the main agent: one line, one button.
  readonly property bool fresh: held !== null && held.state === "new"
  readonly property var groups: fresh ? [] : grouped(rows)
  property string trouble: ""
  property string done: ""
  readonly property bool busy: asker.running

  function plain(v) { return typeof v === "string" ? v : "" }

  // Whether the id is only the name again: then it tells nothing more.
  function sameWord(g) { return g.who === "*" || g.who === g.name.toLowerCase().split(" ").join("-") }
  // [{ who, name, stops, trusted, lines: [{ label, was, now }], ids }]
  function grouped(list) {
    var out = [], at = {}
    list.forEach(function(r) {
      if (!r || typeof r !== "object") return
      if (at[r.who] === undefined) { at[r.who] = out.length; out.push({ who: r.who, name: plain(r.name) || r.who, stops: false, trusted: false, app: r.app === true, rows: [] }) }
      var g = out[at[r.who]]
      g.rows.push(r)
      g.stops = g.stops || r.stops === true
      g.trusted = g.trusted || plain(r.now).indexOf("Trusted") === 0
    })
    out.forEach(function(g) { g.lines = linesOf(g.rows) })
    return out
  }
  // Links that allow the same, and switches that moved the same way, on one line.
  function linesOf(list) {
    var out = [], seen = {}
    list.forEach(function(r) {
      var key = r.kind === "link" || r.kind === "tool" || r.kind === "skill" ? r.kind + "|" + r.was + "|" + r.now : ""
      var what = r.kind === "link" ? plain(r.toName) : plain(r.label)
      if (key !== "" && seen[key] !== undefined) { seen[key].many.push(what); return }
      var line = { kind: r.kind, label: plain(r.label), was: plain(r.was), now: plain(r.now), many: key !== "" ? [what] : [] }
      if (key !== "") seen[key] = line
      out.push(line)
    })
    return out
  }
  function lineLabel(l) {
    var n = l.many.length
    if (n === 0) return l.label
    if (n === 1) return l.kind === "link" ? "Link to " + l.many[0] : l.many[0]
    return (l.kind === "link" ? "Links to " + n + " agents" : n + (l.kind === "tool" ? " tools" : " skills"))
           + " (" + l.many.join(", ") + ")"
  }
  function lineText(l) {
    // With nothing recorded there is no "before" to show.
    return box.first || l.was === "" ? l.now : l.was + " → " + l.now
  }
  // Each id once, those the list can confirm (`confirm`: "Let my agents ask it
  // anyway" is confirmed by its own switch, beside its warning).
  function grantsOf(list, confirming) {
    var out = [], seen = {}
    list.forEach(function(r) {
      if (seen[r.id] === true || (confirming && !list.some(function(o) { return o.id === r.id && o.confirm === true }))) return
      seen[r.id] = true
      out.push({ id: r.id, digest: r.digest })
    })
    return out
  }

  function send(op, list) {
    var grants = grantsOf(list, op === "confirm")
    if (asker.running || grants.length === 0) return
    trouble = ""
    done = ""
    asker.line = JSON.stringify({ op: op, grants: grants }) + "\n"
    asker.out = ""
    asker.running = true
    limit.restart()
  }
  function answered() {
    limit.stop()
    var d = null
    try { d = JSON.parse(String(asker.out).trim().split("\n").pop()) } catch (e) { d = null }
    if (d && d.ok === true) {
      var write = d.write && typeof d.write === "object" ? d.write : {}
      for (var key in write) if (s.store.guarded.indexOf(key) >= 0) s.putFromFile(key, write[key])
      done = plain(d.said)
    } else {
      trouble = d && plain(d.why) !== "" ? d.why : "No clear answer came back. What is waiting is read again now."
    }
    settled()
  }
  Timer { id: limit; interval: 15000; onTriggered: asker.running = false }
  Process {
    id: asker
    property string line: ""
    property string out: ""
    command: ["agentvoice", "app", "confirm"]
    // Held open while the daemon checks it is this shell's own.
    stdinEnabled: true
    onStarted: { write(asker.line); asker.line = "" }
    onRunningChanged: if (!running) Qt.callLater(box.answered)
    stdout: StdioCollector { onStreamFinished: asker.out = String(text) }
  }

  objectName: "heldList"
  width: parent ? parent.width : 0
  // Whether there is something to answer; `visible` is also the parent's word.
  readonly property bool wanted: rows.length > 0 || trouble !== "" || (held !== null && held.state === "lost" && plain(held.why) !== "")
  visible: wanted
  height: wanted ? inside.implicitHeight + inside.y * 2 : 0
  radius: Style.cornerRadius
  color: Qt.rgba(s.accent.r, s.accent.g, s.accent.b, raised ? 0.05 : 0.06)
  border.width: 1
  border.color: Qt.rgba(s.accent.r, s.accent.g, s.accent.b, raised ? 0.4 : 0.55)

  Column {
    id: inside
    x: Style.space(box.raised ? 15 : 14)
    y: Style.space(box.raised ? 15 : 12)
    width: parent.width - x * 2
    spacing: Style.space(10)

    Words {
      font.pixelSize: box.raised ? Style.font.subtitle : Style.font.body
      font.bold: true
      text: box.fresh ? "" : box.first ? "Is this what you allow your agents?"
            : box.groups.length === 1 ? "A change to " + box.groups[0].name + " is waiting for you"
            : "Changes to " + box.groups.length + " agents are waiting for you"
      Accessible.role: Accessible.Heading
      Accessible.name: text
    }
    Words {
      text: !box.held ? "" : box.fresh ? "Only the main agent, with the usual settings." : box.held.state === "first"
            ? "Agent Voice now keeps its own record of what you allowed. Until you confirm this list, your agents ask before everything, without links or added tools, and application agents don't start. Nothing is lost."
            : box.held.state === "lost"
            ? "Agent Voice lost its record of what you allowed. Until you confirm this list, your agents ask before everything, without links or added tools, and application agents don't start. Until then, agents on Claude Code can't open files or run commands either. Your settings are still there."
            : "These were not made on Agent Voice's own pages, so they don't count yet."
    }
    Words { tone: "dim"; text: box.first ? box.plain(box.held.why) : "" }

    Grid {
      id: grid
      width: parent.width
      readonly property int across: Math.max(1, Math.min(box.groups.length, Math.floor((width + columnSpacing) / (Style.space(300) + columnSpacing))))
      columns: across
      columnSpacing: Style.space(20)
      rowSpacing: Style.space(14)
      Repeater {
        id: groupList
        model: box.groups.length
        delegate: Column {
          id: group
          required property int index
          readonly property var g: box.groups[index] || ({ who: "", name: "", rows: [], lines: [] })
          objectName: "held:" + g.who
          width: (grid.width - grid.columnSpacing * (grid.across - 1)) / grid.across
          spacing: Style.space(3)
          Flow {
            width: parent.width
            spacing: Style.space(6)
            Words { width: Math.min(implicitWidth, group.width); font.bold: true; text: group.g.name }
            Words { tone: "dim"; width: Math.min(implicitWidth, group.width); text: box.sameWord(group.g) ? "" : group.g.who }
            Pill {
              text: group.g.stops ? "Not started" : group.g.trusted ? "Trusted" : ""
              tone: "alert"
              foreground: box.s.foreground
              accent: box.s.accent
              urgent: box.s.urgent
              fontFamily: box.s.fontFamily
            }
          }
          Repeater {
            model: group.g.lines.length
            delegate: Words {
              required property int index
              readonly property var l: group.g.lines[index] || ({ kind: "", label: "", was: "", now: "", many: [] })
              s: box.s
              text: box.lineLabel(l) + ": " + box.lineText(l)
            }
          }
          Flow {
            width: parent.width
            spacing: Style.space(14)
            TextLink {
              font.pixelSize: box.raised ? Style.font.bodySmall : Style.font.caption
              objectName: "heldConfirm:" + group.g.who
              visible: box.groups.length > 1 && box.grantsOf(group.g.rows, true).length > 0
              text: "Confirm only this"
              accessibleName: "Confirm only what is listed for " + group.g.name
              color: enabled ? box.s.accent : dim
              enabled: !box.busy && box.s.serviceActive
              foreground: box.s.foreground
              accent: box.s.accent
              onActivated: box.send("confirm", group.g.rows)
            }
            // Confirmed by its own switch, beside the whole warning.
            TextLink {
              font.pixelSize: box.raised ? Style.font.bodySmall : Style.font.caption
              objectName: "heldSwitch:" + group.g.who
              visible: group.g.rows.some(function(r) { return r.confirm !== true && r.kind !== "files" })
              text: "Read its warning first"
              accessibleName: "Open the switch that lets your agents ask " + group.g.name + ", and its warning"
              color: box.s.accent
              foreground: box.s.foreground
              accent: box.s.accent
              onActivated: box.s.goTo("appagents", group.g.who, "access")
            }
            // Approved for other files than there are now: only its card can.
            TextLink {
              font.pixelSize: box.raised ? Style.font.bodySmall : Style.font.caption
              objectName: "heldCard:" + group.g.who
              visible: group.g.rows.some(function(r) { return r.kind === "files" })
              text: "Open its card"
              accessibleName: "Open the card of " + group.g.name + ", where it is approved"
              color: box.s.accent
              foreground: box.s.foreground
              accent: box.s.accent
              onActivated: box.s.goTo("appagents", group.g.who, "")
            }
            TextLink {
              font.pixelSize: box.raised ? Style.font.bodySmall : Style.font.caption
              objectName: "heldUndo:" + group.g.who
              // An agent's own limits are nothing to put back.
              visible: group.g.rows.some(function(r) { return r.kind !== "agent" })
              text: box.first ? "Take these away" : "Put it back"
              accessibleName: text + ": " + group.g.name
              color: enabled ? box.s.accent : dim
              enabled: !box.busy && box.s.serviceActive
              foreground: box.s.foreground
              accent: box.s.accent
              onActivated: box.send("undo", group.g.rows)
            }
          }
        }
      }
    }

    Words { tone: "alert"; text: box.trouble; Accessible.role: Accessible.AlertMessage; Accessible.name: text }
    Flow {
      width: parent.width
      spacing: Style.space(12)
      visible: box.rows.length > 0
      AppButton {
        id: all
        primary: box.raised
        dressed: box.raised
        selected: !box.raised
        objectName: "heldConfirmAll"
        visible: box.grantsOf(box.rows, true).length > 0
        width: Math.min(implicitWidth, parent.width)
        text: box.busy ? "Saving…" : box.fresh ? "Confirm" : box.rows.length === 1 ? "Confirm" : "Confirm everything listed"
        accessibleName: box.fresh ? "Confirm: only the main agent, with the usual settings" : text
        enabled: !box.busy && box.s.serviceActive
        opacity: enabled ? 1 : 0.5
        ink: box.s.foreground
        accent: box.s.accent
        fontFamily: box.s.fontFamily
        onClicked: box.send("confirm", box.rows)
      }
      Words {
        width: Math.min(implicitWidth, parent.width)
        height: Math.max(implicitHeight, all.visible ? all.height : 0)
        verticalAlignment: Text.AlignVCenter
        text: box.s.serviceActive ? "" : "Turn Agent Voice on first: only it can save this."
      }
    }
    Words { tone: "dim"; text: box.held && !box.fresh ? box.plain(box.held.limit) : "" }
  }
}
