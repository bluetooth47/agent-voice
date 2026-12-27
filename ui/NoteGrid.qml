import QtQuick
import QtQuick.Controls as QQC
import Quickshell.Io
import qs.Commons
import qs.Commons as Commons
import qs.Ui

// Communal's Notes tab: every note against every agent, the one place that
// changes several agents at once. A tick is what `agentvoice notes lanes`
// says now; pressing one sends a change and nothing moves until the daemon
// has answered, so a refused or failed change is still shown as it was, with
// why (ui/NoteMover.qml). A record that cannot be read is drawn closed.
//
// "Every agent" means new ones too; clearing it leaves a list of the agents
// there are now. The names column stays put while the agent columns scroll
// sideways, a whole column at a time, in a narrow window; the arrow keys walk
// the boxes.
//
// An open note stands beside the grid, level with its row, where every column
// still fits next to it. Where they do not it is under the grid, and `scroller`
// (the page's Flickable) is moved to it, with its row still in view if both fit.
//
//   NoteGrid { width: parent.width; active: true; scroller: ...; onOpenElsewhere: ... }
Column {
  id: ng

  property bool active: false
  // A note to open, {home, name}, or null. linkUsed() once it has been.
  property var link: null
  property Flickable scroller: null
  property color foreground: Commons.Color.foreground
  property color dim: Qt.rgba(foreground.r, foreground.g, foreground.b, 0.6)
  property string fontFamily: Style.font.family

  signal openElsewhere(string agentId)
  signal linkUsed()

  width: parent ? parent.width : 0
  spacing: Style.space(10)

  property string query: ""
  property var hits: null                 // {home/name: true}, or null: not answered
  property bool moreHits: false
  property string waiting: ""             // the note a change is being made to
  property bool more: false
  property bool combining: false
  property var picked: []                 // [{home, name}], the first kept
  property bool copying: false
  property bool showGone: false
  property bool showFiles: false
  property string actionNote: ""
  property string searchNote: ""

  readonly property var all: reading.notes.slice().sort(function(a, b) {
    return a.name < b.name ? -1 : a.name > b.name ? 1 : a.home < b.home ? -1 : a.home > b.home ? 1 : 0
  })
  readonly property var rows: {
    if (query === "") return all
    var q = query.toLowerCase()
    return all.filter(function(n) {
      return ng.hits !== null ? ng.hits[n.home + "/" + n.name] === true
             : (n.name + " " + (n.first_line || "")).toLowerCase().indexOf(q) >= 0
    })
  }
  readonly property var agents: reading.agents
  readonly property var gone: reading.own && Array.isArray(reading.own.gone) ? reading.own.gone : []
  readonly property var files: reading.own && Array.isArray(reading.own.files) ? reading.own.files : []
  readonly property string sharedFolder: reading.own && reading.own.shared_folder ? reading.own.shared_folder : ""
  readonly property string problems: {
    var out = []
    reading.lanes.forEach(function(l) { if (l.problem) out.push(l.label + ": " + l.problem) })
    if (reading.got !== null && reading.got.quarantine_readable === false)
      out.push("The quarantine list cannot be read, so every agent counts as quarantined.")
    return out.join(" ")
  }
  readonly property string footnotes: {
    var out = [], held = false
    agents.forEach(function(a) {
      if (a.why_not) { held = true; out.push(a.label + ": " + String(a.why_not).replace(/\.+$/, "") + ".") }
      if (a.quarantined) out.push(a.label + " is quarantined: it still reads what it is ticked for, and cannot write " +
                                  "Communal notes.")
    })
    if (held) out.push("A tick is kept for when it can.")
    return out.join("\n")
  }
  readonly property var keptDrafts: {
    return editor.drafts().filter(function(d) { return d !== editor.doc })
  }

  // Readers the grid has no column for (an agent no longer here): said, never
  // hidden.
  function uncolumned(n) {
    var here = agents.map(function(a) { return a.id })
    var extra = reading.ids(n.readers).filter(function(i) { return here.indexOf(i) < 0 })
    return extra.length === 0 ? "" : "Also read by " +
           reading.join(extra.map(function(i) { return reading.name(i) }))
  }
  // "" or why this box cannot be changed. `a` is null for Every agent.
  function reasonFor(n, a) {
    if (n.path !== undefined) return n.problem || "Two notes have this name; rename one of the files."
    if (n.readers === null) return n.name + " is closed: who reads it cannot be read, so no agent does."
    if (a === null) return ""
    if (n.readers === "all") return "Every agent has it. Clear Every agent to choose."
    if (a.kind === "voice" && a.folder === false && !reading.reads(n, a.id))
      return a.label + " has no folder yet, so nothing can be shared with it until it does."
    return ""
  }
  function toggle(n, a) {
    if (mover.busy || !reading.current) { mover.note = "Still reading the notes; try again in a moment."; return }
    if (unfinished(n)) return
    actionNote = ""
    waiting = n.home + "/" + n.name
    if (a === null) mover.change(n, n.readers === "all" ? "each" : "all", [])
    else mover.change(n, reading.reads(n, a.id) ? "remove" : "add", [a.id])
  }
  // Text typed for it, open here or not, waits first: it is for the note as it is.
  function unfinished(n) {
    if (!editor.drafts().some(function(d) { return !d.creating && d.home === n.home && d.name === n.name })) return false
    mover.note = "Save " + n.name + ", or discard what you typed in it, first."
    return true
  }
  function step(row, col, dx, dy) {
    var r = Math.max(0, Math.min(rows.length - 1, row + dy))
    var c = Math.max(0, Math.min(agents.length, col + dx))
    var item = [rowItems.itemAt(r)][0]     // untyped: qmllint sees only an Item
    var box = item ? item.cellAt(c) : null
    if (box) box.forceActiveFocus(Qt.TabFocusReason)
  }
  // The column the keyboard is on is brought into the sideways view.
  function reveal(col) {
    if (col >= ng.agents.length) return
    var x = col * table.colWidth
    if (x < head.contentX) head.contentX = x
    else if (x + table.colWidth > head.contentX + head.width)
      head.contentX = Math.max(0, x + table.colWidth - head.width)
  }
  function openNote(home, name, draft) {
    actionNote = ""
    // Open already: it is shown again.
    if (editor.openNote(home, name, draft)) present(); else refused()
  }
  // --- where an open note is seen
  readonly property int openAt: {
    if (editor.isOpen && !editor.creating)
      for (var i = 0; i < rows.length; i++)
        if (rows[i].home === editor.noteHome && rows[i].name === editor.noteName) return i
    return -1
  }
  property bool settling: false           // opened, its text not read yet
  property real shownAt: -1               // where the page was left by show()
  // Called as it opens, which may be after a save the click had to wait for.
  // The keyboard goes to it and the page shows it; once more when its text
  // has been read, which is when its height is known.
  function present() {
    settling = !editor.creating && !editor.noteLoaded
    Qt.callLater(function() {
      if (!editor.isOpen) return
      stage.place()
      ng.show()
      editor.focusTitle()
    })
  }
  // The open note could not be left: the reason, which it says itself.
  property bool askedToLeave: false       // and a save is under way first
  function refused() {
    askedToLeave = editor.saving
    if (askedToLeave) return              // again when it has ended
    Qt.callLater(function() {
      if (!editor.isOpen || !scroller) return
      stage.place()
      ng.show()
      for (var i = 0; i < editor.children.length; i++) {
        var line = editor.children[i]
        if (["noteNote", "conflictText"].indexOf(line.objectName) < 0 || !line.visible) continue
        var y = line.mapToItem(scroller.contentItem, 0, 0).y, gap = Style.space(8)
        if (y < scroller.contentY) scroller.contentY = Math.max(0, y - gap)
        else if (y + line.height > scroller.contentY + scroller.height)
          scroller.contentY = Math.min(y + line.height + gap, scroller.contentHeight) - scroller.height
      }
    })
  }
  function show() {
    var f = scroller
    if (!f || !editor.isOpen || !visible) return
    var gap = Style.space(8), row = openAt >= 0 ? rowItems.itemAt(openAt) : null
    var top = editor.mapToItem(f.contentItem, 0, 0).y - gap
    var end = Math.min(top + editor.height + gap * 2, top + f.height)
    // Its row too, unless that would leave some of the note out.
    if (row) {
      var at = row.mapToItem(f.contentItem, 0, 0).y - gap
      if (at < top && end - at <= f.height) top = at
    }
    if (f.contentY > top || f.contentY + f.height < end)
      f.contentY = Math.max(0, Math.min(f.contentY > top ? top : end - f.height, f.contentHeight - f.height))
    shownAt = f.contentY
  }
  // Closed with the keyboard in it: back to the name (or New note) it was opened by.
  readonly property Item focusNow: Window.activeFocusItem
  property bool focusInNote: false
  property string shownHome: ""
  property string shownName: ""
  onFocusNowChanged: {
    // It takes the focus itself as it changes notes: that says nothing.
    if (!editor.isOpen || focusNow === editor) return
    var it = focusNow
    while (it && it !== editor) it = it.parent
    focusInNote = it === editor
  }
  function backToRow() {
    if (editor.isOpen) return
    if (shownName === "") { newButton.forceActiveFocus(Qt.TabFocusReason); return }
    for (var i = 0; i < rows.length; i++)
      if (rows[i].home === shownHome && rows[i].name === shownName) {
        var item = [rowItems.itemAt(i)][0]
        if (item) { item.focusName(); return }
      }
    // Not listed now: gone, or the search leaves it out.
    newButton.forceActiveFocus(Qt.TabFocusReason)
  }
  // An agent's own Notes tab, once what is typed here is safe.
  function elsewhere(id) {
    if (editor.mayLeave(function() { ng.openElsewhere(id) })) ng.openElsewhere(id)
  }
  function lock(n) {
    if (locker.running) return
    locker.command = ["agentvoice", "agents", "notes", n.home, n.locked ? "unlock" : "lock", n.name]
    locker.start()
  }
  function startNew(home) {
    actionNote = ""
    if (!editor.startNew(home || "communal")) refused()
  }
  function search(text) {
    query = text.trim()
    hits = null
    moreHits = false
    searchNote = ""
    runSearch()
  }
  // Again on every new reading: a tick can move a note to another folder.
  function runSearch() {
    if (query === "") return
    if (searcher.running) { searcher.again = true; return }
    searcher.tag = query
    searcher.input = JSON.stringify(query) + "\n"
    searcher.command = ["agentvoice", "notes", "search", "--line", "--json"]
    searcher.start()
  }
  function pickable(n) {
    if (n.problem || n.path !== undefined) return false
    if (picked.length === 0) return true
    var first = reading.find(picked[0].home, picked[0].name)
    return first !== null && n.home === first.home && reading.readersArg(n.readers) === reading.readersArg(first.readers)
  }
  function pickedAt(n) {
    for (var i = 0; i < picked.length; i++) if (picked[i].home === n.home && picked[i].name === n.name) return i
    return -1
  }
  function togglePick(n) {
    var c = picked.slice()
    var i = pickedAt(n)
    if (i >= 0) c.splice(i, 1); else c.push({ home: n.home, name: n.name })
    picked = c
  }
  function askCombine() {
    var parts = []
    picked.forEach(function(p) {
      var n = reading.find(p.home, p.name)
      if (n !== null) parts.push(n)
    })
    if (!parts.some(unfinished)) mover.askCombine(parts)
  }
  function copyFor(id) {
    var n = editor.entry
    if (n === null) return
    if (editor.unsaved || editor.saving) { mover.note = "Save " + n.name + ", or discard what you typed in it, first."; return }
    mover.makeCopy(n, id)
    copying = false
  }
  function restoreGone(g) {
    if (goneRestorer.running) return
    actionNote = ""
    var args = ["agentvoice", "agents", "notes", "communal", "restore", g.name, g.latest, "--json"]
    var was = reading.readersArg(g.readers)
    if (was !== "") args = args.concat(["--was", was])
    goneRestorer.command = args
    goneRestorer.start()
  }
  function openFolder() {
    if (folderer.running) return
    folderer.command = ["agentvoice", "agents", "notes", "communal", "folder"]
    folderer.start()
  }
  function openPath(path) {
    opener.command = ["xdg-open", path]
    opener.running = true
  }
  function useLink() {
    if (!active || link === null || reading.got === null) return
    var home = link.home, name = link.name
    linkUsed()
    if (reading.find(home, name) === null) {
      actionNote = "There is no note called " + name + " there any more. Text you typed for it, if any, is listed above."
      return
    }
    searchField.text = name
    search(name)
    openNote(home, name)
  }
  onLinkChanged: useLink()
  onActiveChanged: if (!active) { combining = false; picked = []; copying = false }

  NoteReading {
    id: reading
    home: "communal"
    active: ng.active
    // Later, not here: what is read out of `got` is not yet the new reading.
    onGotChanged: Qt.callLater(function() { ng.useLink(); ng.runSearch(); editor.sync() })
    onAppliedChanged: { if (!mover.busy && mover.pending === null) ng.waiting = ""; Qt.callLater(editor.sync) }
  }

  function why(err) { return err !== "" ? reading.err(err) : "the agentvoice command could not be run." }
  NoteRun {
    id: searcher
    property bool again: false
    onEnded: function(out, err) {
      if (again) { again = false; Qt.callLater(ng.runSearch); return }
      if (tag !== ng.query) return
      var d = null
      try { d = JSON.parse(out) } catch (e) { d = null }
      if (d === null || !Array.isArray(d.hits)) {
        ng.hits = null
        ng.searchNote = "Search did not run (" + ng.why(err) + "). Shown: notes whose name or first line match."
        return
      }
      var found = {}
      d.hits.forEach(function(h) { found[h.home + "/" + h.name] = true })
      ng.hits = found
      ng.moreHits = d.more === true
      ng.searchNote = ""
    }
  }
  NoteRun {
    id: locker
    onEnded: function(out, err) {
      if (out === "" || err !== "") ng.actionNote = "Not changed: " + ng.why(err)
      reading.refresh()
    }
  }
  NoteRun {
    id: goneRestorer
    onEnded: function(out, err) {
      reading.refresh()
      var d = null
      try { d = JSON.parse(out) } catch (e) { d = null }
      if (d !== null && typeof d.rev === "number") ng.actionNote = "Put back: " + d.name + "."
      else if (err.indexOf("conflict:") === 0) ng.actionNote = "Not put back: the notes changed since they were read. Try again."
      else ng.actionNote = "Not put back: " + (d !== null && d.error ? String(d.error.message) : ng.why(err))
    }
  }
  NoteRun {
    id: folderer
    onEnded: function(out, err) {
      if (out === "") ng.actionNote = "Folder not opened: " + ng.why(err)
      else ng.openPath(out)
    }
  }
  Process { id: opener }

  // --- what it draws --------------------------------------------------------------
  Card {
    width: parent.width
    title: "Who gets each note"
    foreground: ng.foreground
    fontFamily: ng.fontFamily

    Text {
      width: parent.width
      text: "Tick the agents that may read a note. To choose agents one by one, clear Every agent first. " +
            "This is the one place that changes several agents at once."
      textFormat: Text.PlainText
      wrapMode: Text.WordWrap
      color: ng.dim
      font.family: ng.fontFamily
      font.pixelSize: Style.font.caption
    }
    Text {
      width: parent.width
      visible: text !== ""
      text: reading.error !== "" ? "Could not read the notes, so none are shown: " + reading.error : ng.problems
      textFormat: Text.PlainText
      wrapMode: Text.WordWrap
      color: Commons.Color.urgent
      font.family: ng.fontFamily
      font.pixelSize: Style.font.bodySmall
    }
    Flow {
      width: parent.width
      spacing: Style.space(10)
      ActionButton {
        id: newButton
        text: "New note"
        iconText: "\u{f0415}"
        bordered: true
        foreground: Commons.Color.accent
        fontFamily: ng.fontFamily
        onClicked: ng.startNew()
      }
      Text {
        width: Math.min(implicitWidth, parent.width)
        text: "A new note is read by no agent until you tick one."
        textFormat: Text.PlainText
        wrapMode: Text.WordWrap
        color: ng.dim
        font.family: ng.fontFamily
        font.pixelSize: Style.font.caption
      }
    }
    NoteMover {
      id: mover
      width: parent.width
      reading: reading
      foreground: ng.foreground
      fontFamily: ng.fontFamily
      onChanged: reading.refresh()
      onPendingChanged: if (pending === null && !busy && reading.current) ng.waiting = ""
      onDone: function(d) {
        if (ng.hits !== null && ng.hits[d.from + "/" + d.name] === true) {
          var h = Object.assign({}, ng.hits)
          h[d.home + "/" + d.name] = true
          ng.hits = h
        }
        // The note this was about, not one of its name in another folder.
        if (d.action !== "copy" && editor.noteName === d.name && editor.noteHome === d.from) editor.follow(d.home)
      }
      onVisit: function(id) { ng.elsewhere(id) }
      onCombined: function(home, into) {
        ng.combining = false; ng.picked = []
        if (editor.noteHome === home && editor.noteName === into) editor.read()
      }
    }
    Repeater {
      model: ng.keptDrafts
      Flow {
        required property var modelData
        width: parent.width
        spacing: Style.space(8)
        Text {
          width: Math.min(implicitWidth, parent.width)
          text: "Text you typed for " + (modelData.creating ? "a new note" : modelData.name) + " is not saved."
          textFormat: Text.PlainText
          wrapMode: Text.WordWrap
          color: Commons.Color.urgent
          font.family: ng.fontFamily
          font.pixelSize: Style.font.bodySmall
        }
        ActionButton {
          text: "Open it"
          bordered: true
          foreground: ng.foreground
          fontFamily: ng.fontFamily
          onClicked: modelData.creating ? ng.startNew(modelData.home)
                                        : ng.openNote(modelData.home, modelData.name, modelData.id)
        }
      }
    }
    SearchField {
      id: searchField
      width: Math.min(parent.width, Style.space(420))
      placeholder: "Search every note"
      foreground: ng.foreground
      fontFamily: ng.fontFamily
      onSearched: function(t) { ng.search(t) }
    }
    Text {
      width: parent.width
      visible: ng.searchNote !== "" && ng.query !== ""
      text: ng.searchNote
      textFormat: Text.PlainText
      wrapMode: Text.WordWrap
      color: Commons.Color.urgent
      font.family: ng.fontFamily
      font.pixelSize: Style.font.bodySmall
    }
    Text {
      width: parent.width
      visible: text !== ""
      text: reading.got === null && reading.error === "" ? "Reading…"
            : reading.got !== null && ng.all.length === 0 ? "No notes yet."
            : ng.query !== "" && ng.rows.length === 0 ? "No note matches."
            : ng.moreHits ? "Only the first matches are shown; type more of the words." : ""
      textFormat: Text.PlainText
      wrapMode: Text.WordWrap
      color: ng.dim
      font.family: ng.fontFamily
      font.pixelSize: Style.font.bodySmall
    }

    Text {
      width: parent.width
      visible: reading.listError !== ""
      text: "Earlier notes and other files could not be read: " + reading.listError
      textFormat: Text.PlainText
      wrapMode: Text.WordWrap
      color: Commons.Color.urgent
      font.family: ng.fontFamily
      font.pixelSize: Style.font.bodySmall
    }

    Item {
      id: stage
      width: parent.width
      height: Math.max(left.height, editor.isOpen ? editor.y + editor.height : 0)
      readonly property real columns: ng.agents.length + 1
      readonly property real gap: Style.space(24)
      readonly property real noteMin: Style.space(300)
      // Names and columns at their narrowest, and beside them a note.
      readonly property bool beside: editor.isOpen && ng.rows.length > 0 &&
                                     width >= Style.space(180) + table.minCol * columns + table.apart + gap + noteMin
      // As wide as it is without the note, if that leaves the note enough.
      readonly property real gridWidth: !beside ? width
                                        : Math.min(width - gap - noteMin, Style.space(240) + Style.space(116) * columns + table.apart)
      // Level with its row, so neither has to be looked for.
      readonly property real rowTop: {
        var row = ng.openAt >= 0 && ng.openAt < rowItems.count ? rowItems.itemAt(ng.openAt) : null
        return row ? table.y + row.y : 0
      }
      // Columns place their children at the next frame; before anything measures them.
      function place() { table.forceLayout(); left.forceLayout(); editor.forceLayout(); ng.forceLayout() }

      Column {
        id: left
        width: stage.gridWidth
        spacing: Style.space(8)
        Column {
          id: table
          width: parent.width
          spacing: 0
          visible: ng.rows.length > 0
          // In a very narrow window the names give way and the columns shrink,
          // so one whole agent column always shows beside Every agent.
          readonly property real minCol: Style.space(68)
          readonly property real apart: Style.space(8)       // before Every agent
          readonly property real nameWidth: Math.round(Math.min(Style.space(240), width * 0.42,
                                            Math.max(Style.space(60), width - Style.space(144)),
                                            Math.max(Style.space(180), width - apart - minCol * stage.columns)))
          readonly property real room: width - nameWidth - apart
          // Whole columns only, so no name is cut at the edge of the view.
          readonly property int shown: Math.max(2, Math.min(stage.columns, Math.floor(room / minCol)))
          readonly property real colWidth: Math.floor(Math.min(room / shown, Style.space(116)))
          // The agents' columns scroll; Every agent stays at their right.
          readonly property real agentsWidth: colWidth * ng.agents.length
          readonly property real view: Math.min(agentsWidth, colWidth * (shown - 1))
          readonly property bool scrolls: agentsWidth > view + 0.5
          readonly property real everyX: nameWidth + view + apart
          onColWidthChanged: Qt.callLater(head.snap)
          readonly property real shift: head.contentX

          Row {
            width: parent.width
            Text {
              width: table.nameWidth
              anchors.bottom: parent.bottom
              text: "Note"
              textFormat: Text.PlainText
              color: ng.dim
              font.family: ng.fontFamily
              font.pixelSize: Style.font.caption
            }
            Flickable {
              id: head
              width: table.view
              height: headRow.implicitHeight + (bar.visible ? bar.implicitHeight : 0)
              contentWidth: table.agentsWidth
              contentHeight: height
              flickableDirection: Flickable.HorizontalFlick
              boundsBehavior: Flickable.StopAtBounds
              clip: true
              // Resting on a whole column.
              function snap() {
                contentX = Math.max(0, Math.min(Math.round(contentX / table.colWidth) * table.colWidth, contentWidth - width))
              }
              onMovementEnded: snap()
              QQC.ScrollBar.horizontal: QQC.ScrollBar {
                id: bar
                visible: table.scrolls
                policy: QQC.ScrollBar.AlwaysOn
                snapMode: QQC.ScrollBar.SnapOnRelease
                stepSize: 1 / Math.max(1, ng.agents.length)
              }
              Row {
                id: headRow
                Repeater {
                  model: ng.agents.length
                  Column {
                    required property int index
                    readonly property var agent: ng.agents[index]
                    width: table.colWidth
                    spacing: Style.space(1)
                    TextLink {
                      id: agentName
                      x: Style.space(3)
                      width: parent.width - Style.space(6)
                      horizontalAlignment: Text.AlignHCenter
                      wrapMode: Text.WrapAtWordBoundaryOrAnywhere
                      maximumLineCount: 2
                      elide: Text.ElideRight
                      HoverHandler { id: agentHover }
                      Tip {
                        tipText: agentName.text
                        shown: agentName.truncated && (agentHover.hovered || agentName.activeFocus)
                        fontFamily: ng.fontFamily
                      }
                      text: agent ? agent.label : ""
                      accessibleName: agent ? "Open " + agent.label + "'s notes" : ""
                      foreground: ng.foreground
                      dim: ng.foreground
                      font.family: ng.fontFamily
                      onActiveFocusChanged: if (activeFocus) ng.reveal(index)
                      onActivated: {
                        var id = agent ? agent.id : ""
                        if (id !== "") ng.elsewhere(id)
                      }
                    }
                    Text {
                      width: parent.width
                      visible: text !== ""
                      horizontalAlignment: Text.AlignHCenter
                      text: !agent ? "" : agent.quarantined ? "quarantined" : agent.why_not ? "no tools"
                            : agent.kind === "app" ? "application" : ""
                      textFormat: Text.PlainText
                      elide: Text.ElideRight
                      color: agent && agent.quarantined ? Commons.Color.urgent : ng.dim
                      font.family: ng.fontFamily
                      font.pixelSize: Style.font.caption
                    }
                  }
                }
              }
            }
            Item {
              width: table.apart
              height: head.height
              Rectangle {
                visible: table.scrolls
                x: Math.round(parent.width / 2)
                width: 1
                height: parent.height
                color: Qt.rgba(ng.foreground.r, ng.foreground.g, ng.foreground.b, 0.3)
              }
            }
            Column {
              id: everyHead
              width: table.colWidth
              Text {
                width: parent.width
                horizontalAlignment: Text.AlignHCenter
                text: "Every agent"
                textFormat: Text.PlainText
                wrapMode: Text.WordWrap
                color: ng.foreground
                font.family: ng.fontFamily
                font.pixelSize: Style.font.caption
                font.bold: true
              }
              Text {
                width: parent.width
                horizontalAlignment: Text.AlignHCenter
                text: "new ones too"
                textFormat: Text.PlainText
                wrapMode: Text.WordWrap
                color: ng.dim
                font.family: ng.fontFamily
                font.pixelSize: Style.font.caption
              }
            }
          }

          Repeater {
            id: rowItems
            // By count, so a tick that comes back keeps the focus where it was.
            model: ng.rows.length
            Item {
              id: line
              required property int index
              readonly property var n: ng.rows[index] !== undefined ? ng.rows[index] : null
              readonly property string key: n === null ? "" : n.home + "/" + n.name
              width: table.width
              height: Math.max(words.implicitHeight + Style.space(10), Style.space(40))
              function cellAt(c) { return c < ng.agents.length ? boxes.itemAt(c) : every }
              function focusName() { nameLink.forceActiveFocus(Qt.TabFocusReason) }

              Rectangle { width: parent.width; height: 1; color: Qt.rgba(ng.foreground.r, ng.foreground.g, ng.foreground.b, 0.14) }
              Rectangle {
                anchors.fill: parent
                visible: line.index === ng.openAt
                color: Qt.rgba(Commons.Color.accent.r, Commons.Color.accent.g, Commons.Color.accent.b, 0.12)
                // The open one, not by its tint alone.
                Rectangle { x: -Style.space(6); width: Style.space(3); height: parent.height; color: Commons.Color.accent }
              }
              Column {
                id: words
                y: Style.space(5)
                width: table.nameWidth - Style.space(8)
                spacing: Style.space(2)
                Item {
                  id: named
                  // Lock goes under a name it would leave no room for.
                  readonly property bool stacked: lockLink.visible && width - lockLink.implicitWidth - Style.space(10)
                                                  < Math.min(nameLink.implicitWidth, Style.space(100))
                  width: parent.width
                  // Apart, so neither's click area reaches into the other's.
                  readonly property real apart: Style.space(12)
                  height: stacked ? nameLink.height + apart + lockLink.height
                                  : Math.max(nameLink.height, lockLink.visible ? lockLink.height : 0)
                  TextLink {
                    id: nameLink
                    y: named.stacked ? 0 : Math.round((named.height - height) / 2)
                    width: Math.min(implicitWidth, parent.width - (lockLink.visible && !named.stacked
                                                                   ? lockLink.width + Style.space(10) : 0))
                    elide: Text.ElideRight
                    text: line.n === null ? "" : line.n.name
                    accessibleName: line.n === null ? "" : "Open " + line.n.name
                    // Who keeps it: the ticks already show who reads it.
                    readonly property string keeper: line.n === null || line.n.home === "communal" ? ""
                                                     : reading.name(line.n.home) + " keeps it"
                    Accessible.description: line.n === null ? "" : "Read by " + reading.who(line.n.readers) +
                                            (keeper !== "" ? " · " + keeper : "")
                    foreground: ng.foreground
                    dim: ng.foreground
                    font.family: ng.fontFamily
                    font.pixelSize: Style.font.bodySmall
                    font.bold: true
                    onActivated: if (line.n !== null) ng.openNote(line.n.home, line.n.name)
                    HoverHandler { id: nameHover }
                    Tip {
                      tipText: nameLink.keeper
                      shown: nameLink.keeper !== "" && (nameHover.hovered || nameLink.activeFocus)
                      fontFamily: ng.fontFamily
                    }
                  }
                  TextLink {
                    id: lockLink
                    x: named.stacked ? 0 : named.width - width
                    y: named.stacked ? nameLink.height + named.apart : Math.round((named.height - height) / 2)
                    height: Math.max(implicitHeight, Style.space(30))
                    verticalAlignment: Text.AlignVCenter
                    text: line.n !== null && line.n.locked ? "Unlock" : "Lock"
                    visible: line.n !== null && line.n.path === undefined
                    accessibleName: line.n === null ? "" : (line.n.locked ? "Unlock " : "Lock ") + line.n.name
                    foreground: ng.foreground
                    font.family: ng.fontFamily
                    onActivated: if (line.n !== null) ng.lock(line.n)
                  }
                }
                Text {
                  width: parent.width
                  visible: text !== ""
                  text: line.n === null ? "" : line.n.first_line || ""
                  textFormat: Text.PlainText
                  elide: Text.ElideRight
                  color: ng.dim
                  font.family: ng.fontFamily
                  font.pixelSize: Style.font.caption
                }
                Text {
                  width: parent.width
                  visible: text !== ""
                  text: line.n === null ? "" : [line.n.problem || "", ng.uncolumned(line.n),
                        line.n.tainted ? "May contain text from web pages" : "", line.n.locked ? "Locked" : ""]
                        .filter(function(t) { return t !== "" }).join(" · ")
                  textFormat: Text.PlainText
                  wrapMode: Text.Wrap
                  color: Commons.Color.urgent
                  font.family: ng.fontFamily
                  font.pixelSize: Style.font.caption
                }
                Flow {
                  width: parent.width
                  spacing: Style.space(8)
                  TextLink {
                    text: "Open folder"
                    visible: line.n !== null && line.n.path !== undefined
                    accessibleName: line.n === null ? "" : "Open the folder of " + line.n.name
                    foreground: ng.foreground
                    font.family: ng.fontFamily
                    onActivated: if (line.n !== null) ng.openPath(String(line.n.path).replace(/\/[^\/]*$/, ""))
                  }
                  TextLink {
                    readonly property int at: line.n === null ? -1 : ng.pickedAt(line.n)
                    visible: ng.combining && line.n !== null && ng.pickable(line.n)
                    text: at === 0 ? "Kept ✓" : at > 0 ? "Picked ✓" : "Pick"
                    lit: at >= 0
                    accessibleName: line.n === null ? "" : text + " " + line.n.name + " for combining"
                    foreground: Commons.Color.accent
                    dim: Commons.Color.accent
                    font.family: ng.fontFamily
                    onActivated: if (line.n !== null) ng.togglePick(line.n)
                  }
                }
              }
              Item {
                x: table.nameWidth
                width: table.view
                height: parent.height
                clip: true
                Row {
                  x: -table.shift
                  height: parent.height
                  Repeater {
                    id: boxes
                    model: ng.agents.length
                    NoteCheck {
                      required property int index
                      readonly property var agent: ng.agents[index] !== undefined ? ng.agents[index] : null
                      width: table.colWidth
                      height: line.height
                      checked: line.n !== null && agent !== null && reading.reads(line.n, agent.id)
                      waiting: ng.waiting === line.key && mover.pending === null
                      reason: line.n === null || agent === null ? "" : ng.reasonFor(line.n, agent)
                      accessibleName: line.n === null || agent === null ? "" : agent.label + " reads " + line.n.name
                      foreground: ng.foreground
                      fontFamily: ng.fontFamily
                      onToggled: if (line.n !== null && agent !== null) ng.toggle(line.n, agent)
                      onRefused: function(why) { mover.note = why }
                      onStep: function(dx, dy) { ng.step(line.index, index, dx, dy) }
                      onActiveFocusChanged: if (activeFocus) ng.reveal(index)
                    }
                  }
                }
              }
              Rectangle {
                visible: table.scrolls
                x: table.nameWidth + table.view + Math.round(table.apart / 2)
                width: 1
                height: parent.height
                color: Qt.rgba(ng.foreground.r, ng.foreground.g, ng.foreground.b, 0.3)
              }
              NoteCheck {
                id: every
                x: table.everyX
                width: table.colWidth
                height: line.height
                checked: line.n !== null && line.n.readers === "all"
                waiting: ng.waiting === line.key && mover.pending === null
                reason: line.n === null ? "" : ng.reasonFor(line.n, null)
                accessibleName: line.n === null ? "" : "Every agent reads " + line.n.name
                foreground: ng.foreground
                fontFamily: ng.fontFamily
                onToggled: if (line.n !== null) ng.toggle(line.n, null)
                onRefused: function(why) { mover.note = why }
                onStep: function(dx, dy) { ng.step(line.index, ng.agents.length, dx, dy) }
                onActiveFocusChanged: if (activeFocus) ng.reveal(ng.agents.length)
              }
            }
          }
        }

        Text {
          width: parent.width
          visible: text !== ""
          text: ng.footnotes
          textFormat: Text.PlainText
          wrapMode: Text.WordWrap
          color: ng.dim
          font.family: ng.fontFamily
          font.pixelSize: Style.font.caption
        }
      }
      Rectangle {
        visible: editor.isOpen
        x: stage.beside ? editor.x - Style.space(12) : 0
        y: stage.beside ? editor.y : editor.y - Style.space(8)
        width: stage.beside ? 1 : parent.width
        height: stage.beside ? editor.height : 1
        color: Qt.rgba(ng.foreground.r, ng.foreground.g, ng.foreground.b, 0.3)
      }
      NoteEditor {
        paused: mover.busy
        id: editor
        x: stage.beside ? stage.gridWidth + stage.gap : 0
        y: stage.beside ? stage.rowTop : left.height + Style.space(14)
        width: stage.beside ? parent.width - x : parent.width
        reading: reading
        lockable: entry !== null && entry.path === undefined
        newReaders: "@none"
        newHome: "communal"
        // One begun on an agent's tab and opened here is still that agent's.
        readonly property string whose: noteHome === "communal" ? "" : reading.name(noteHome)
        newHint: whose === "" ? "No agent reads it until you tick one in the grid."
                 : "It was begun on " + whose + "'s Notes tab: only " + whose + " will read it."
        taken: function(name) {
          return ng.all.some(function(n) { return n.home === editor.noteHome && n.name === name })
                 ? (whose === "" ? "There is already a Communal note called " : whose + " already has a note called ") + name + "." : ""
        }
        foreground: ng.foreground
        fontFamily: ng.fontFamily
        onChanged: reading.refresh()
        onNoteLoadedChanged: if (noteLoaded && ng.settling) {
          ng.settling = false
          // Not if the page was scrolled meanwhile.
          Qt.callLater(function() { if (scroller && scroller.contentY === ng.shownAt) { stage.place(); ng.show() } })
        }
        onNoteNameChanged: if (isOpen && (creating || noteName !== "")) { ng.shownHome = noteHome; ng.shownName = noteName }
        onSavingChanged: if (!saving && ng.askedToLeave) ng.refused()
        onNoteNoteChanged: if (noteNote !== "") ng.settling = false
        onNoteHomeChanged: if (isOpen && noteHome !== "") ng.shownHome = noteHome
        onIsOpenChanged: {
          if (isOpen) { ng.shownHome = noteHome; ng.shownName = noteName; ng.present() }
          else if (ng.focusInNote) { ng.focusInNote = false; Qt.callLater(ng.backToRow) }
        }
        onGone: function(message) { ng.actionNote = message }
      }
    }
    Text {
      width: parent.width
      visible: ng.actionNote !== ""
      text: ng.actionNote
      textFormat: Text.PlainText
      wrapMode: Text.WordWrap
      color: Commons.Color.urgent
      font.family: ng.fontFamily
      font.pixelSize: Style.font.bodySmall
    }

    ActionButton {
      text: (ng.more ? "▾ " : "▸ ") + "More"
      accessibleName: ng.more ? "Hide more about notes" : "More about notes"
      foreground: ng.foreground
      fontFamily: ng.fontFamily
      onClicked: ng.more = !ng.more
    }
    Column {
      width: parent.width
      spacing: Style.space(6)
      visible: ng.more
      Flow {
        width: parent.width
        spacing: Style.space(8)
        ActionButton {
          text: ng.combining ? "Stop combining" : "Combine notes…"
          tooltipText: "Merge notes kept in one place and read by the same agents"
          bordered: true
          enabled: ng.combining || ng.all.length >= 2
          foreground: ng.foreground
          fontFamily: ng.fontFamily
          onClicked: { ng.combining = !ng.combining; ng.picked = [] }
        }
        ActionButton {
          text: "Make a copy for…"
          tooltipText: editor.entry === null ? "Open a note first"
                       : "A second note of " + editor.noteName + " for one agent, with its history"
          bordered: true
          enabled: editor.entry !== null
          foreground: ng.foreground
          fontFamily: ng.fontFamily
          onClicked: ng.copying = !ng.copying
        }
        ActionButton {
          text: "Earlier notes (" + ng.gone.length + ")"
          bordered: true
          enabled: ng.gone.length > 0
          foreground: ng.foreground
          fontFamily: ng.fontFamily
          onClicked: ng.showGone = !ng.showGone
        }
        ActionButton {
          text: "Other files (" + ng.files.length + ")"
          bordered: true
          enabled: ng.files.length > 0
          foreground: ng.foreground
          fontFamily: ng.fontFamily
          onClicked: ng.showFiles = !ng.showFiles
        }
        ActionButton {
          text: "Open folder"
          tooltipText: "The notes every agent reads"
          bordered: true
          foreground: ng.foreground
          fontFamily: ng.fontFamily
          onClicked: ng.openFolder()
        }
        ActionButton {
          visible: ng.sharedFolder !== ""
          text: "Open shared folder"
          tooltipText: "The notes only chosen agents read"
          bordered: true
          foreground: ng.foreground
          fontFamily: ng.fontFamily
          onClicked: ng.openPath(ng.sharedFolder)
        }
      }
      Text {
        width: parent.width
        visible: editor.entry === null
        text: "To copy a note, open it first."
        textFormat: Text.PlainText
        wrapMode: Text.WordWrap
        color: ng.dim
        font.family: ng.fontFamily
        font.pixelSize: Style.font.caption
      }
      Text {
        width: parent.width
        visible: ng.combining
        text: ng.picked.length === 0
              ? "Pick the notes to combine, in the grid. The first you pick is kept; the others must be kept in the same place and read by the same agents."
              : "Kept: " + ng.picked[0].name + (ng.picked.length > 1
                  ? ". Added under it: " + ng.picked.slice(1).map(function(p) { return p.name }).join(", ") + "."
                  : ". Pick at least one more.")
        textFormat: Text.PlainText
        wrapMode: Text.WordWrap
        color: ng.dim
        font.family: ng.fontFamily
        font.pixelSize: Style.font.caption
      }
      ActionButton {
        visible: ng.combining
        text: "Combine " + ng.picked.length + " notes…"
        bordered: true
        enabled: ng.picked.length >= 2 && !mover.busy
        foreground: ng.foreground
        fontFamily: ng.fontFamily
        onClicked: ng.askCombine()
      }
      Flow {
        width: parent.width
        spacing: Style.space(8)
        visible: ng.copying && editor.entry !== null
        Text {
          text: "Copy " + editor.noteName + " for"
          textFormat: Text.PlainText
          color: ng.foreground
          font.family: ng.fontFamily
          font.pixelSize: Style.font.bodySmall
        }
        Repeater {
          model: ng.copying ? ng.agents.filter(function(a) { return a.id !== editor.noteHome }) : []
          ActionButton {
            required property var modelData
            text: modelData.label
            accessibleName: "Copy " + editor.noteName + " to " + modelData.label
            bordered: true
            enabled: !mover.busy && modelData.folder !== false
            foreground: ng.foreground
            fontFamily: ng.fontFamily
            onClicked: ng.copyFor(modelData.id)
          }
        }
        ActionButton {
          text: "Every agent"
          accessibleName: "Copy " + editor.noteName + " for every agent"
          bordered: true
          enabled: !mover.busy && editor.noteHome !== "communal"
          tooltipText: editor.noteHome === "communal" ? "It is already a Communal note" : "Asks first"
          foreground: ng.foreground
          fontFamily: ng.fontFamily
          onClicked: ng.copyFor("communal")
        }
      }
      Repeater {
        model: ng.showGone ? ng.gone : []
        Flow {
          required property var modelData
          width: parent.width
          spacing: Style.space(8)
          Text {
            width: Math.min(implicitWidth, parent.width)
            text: modelData.name + " · " + modelData.versions +
                  (modelData.versions === 1 ? " saved version" : " saved versions") +
                  " · comes back read by " + reading.who(modelData.readers)
            textFormat: Text.PlainText
            wrapMode: Text.WordWrap
            color: ng.foreground
            font.family: ng.fontFamily
            font.pixelSize: Style.font.bodySmall
          }
          ActionButton {
            text: "Put back"
            accessibleName: "Put back " + modelData.name
            tooltipText: "Make it a note again from its newest saved version"
            bordered: true
            enabled: !goneRestorer.running
            fontSize: Style.font.caption
            foreground: ng.foreground
            fontFamily: ng.fontFamily
            onClicked: ng.restoreGone(modelData)
          }
        }
      }
      Text {
        width: parent.width
        visible: ng.showFiles && ng.files.length > 0
        text: "Other files in the communal folders. Agents do not see them; click one to open it."
        textFormat: Text.PlainText
        wrapMode: Text.WordWrap
        color: ng.dim
        font.family: ng.fontFamily
        font.pixelSize: Style.font.caption
      }
      Repeater {
        model: ng.showFiles ? ng.files : []
        ActionButton {
          required property var modelData
          text: modelData.name + (modelData.kind !== "file" ? "  (" + modelData.kind + ")" : "")
          foreground: ng.foreground
          fontFamily: ng.fontFamily
          onClicked: ng.openPath((modelData.folder || reading.own.folder) + "/" + modelData.name)
        }
      }
    }
    Text {
      width: parent.width
      text: "These choices hold in the notes tools. An agent that can run commands on this computer can still " +
            "open the note files; one at “Trust everything” has a shell and can change them."
      textFormat: Text.PlainText
      wrapMode: Text.WordWrap
      color: ng.dim
      font.family: ng.fontFamily
      font.pixelSize: Style.font.caption
    }
  }
}
