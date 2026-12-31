import QtQuick
import QtQuick.Controls as QQC
import Quickshell
import Quickshell.Io
import qs.Commons
import qs.Commons as Commons
import qs.Ui
import "ui"

// Saved conversations (saveChats), beside this session's: a list on the
// left, grouped Pinned / Today / This week / Older, searchable and filtered
// by agent; the open chat on the right, drawn as a messaging app draws one,
// with continuation, sharing and conversation management controls.
//
// One component, two places (phase M18): the Chats page (every chat, this
// session first; an agent's Open chat sets its filter to that agent), and
// Communal → Chats (`scope: "multi"`, those more than one agent spoke in).
//
// Read straight from ~/.local/share/agentvoice/chats/, the way the state
// file is: index.json for the list, one <id>.json for the open chat. Every
// change goes through `agentvoice chats`, which takes the same lock the
// daemon does, so a turn ending while a chat is renamed loses neither. The
// search box asks `agentvoice chats search` with the words on stdin, never
// argv (/proc/PID/cmdline is readable by every local account), and so does
// a rename.
Item {
  id: view

  property var s

  // "all": every chat; "agent": those `scopeAgent` (external id) owns, has
  // spoken in or may carry on; "multi": those more than one agent spoke in.
  property string scope: "all"
  property string scopeAgent: ""
  // The "This session" entry at the top of the list.
  property bool showSession: true
  // Follows the summon payload's chat ({"page":"chats","chat":ID}) and
  // keeps the open chat in s.openChat, so leaving the page and coming back
  // finds it open. Only the Chats page does: an embedded browser opening a
  // chat must not move the page's.
  property bool followSummon: false

  // "session", "" (nothing open), or the id of a saved chat.
  property string selected: showSession ? "session" : ""
  property string query: ""
  // What `chats search` answered for `query`: {id: score}, or null while it
  // has not (the list then filters on the words it already holds).
  property var results: null
  property string searchNote: ""
  // "all", "multi", or an agent's external id ("main" for the main agent).
  property string agentFilter: "all"
  property var index: ({ chats: [], current: {} })
  property var chat: ({})
  property string note: ""
  property bool renaming: false

  readonly property string dir: s.dataHome + "/agentvoice/chats"
  readonly property bool sessionOpen: showSession && selected === "session"
  readonly property bool savedChatOpen: view.validId(selected) && chat.id === selected
  readonly property bool narrow: width < Style.space(560)
  readonly property string ownerId: view.ownerOf(chat)
  readonly property var sharedAgents: Array.isArray(chat.shared_with) ? chat.shared_with : []
  readonly property var continueAgents: {
    var entry = view.index.chats.find(function(c) { return c && c.id === view.chat.id })
    // The index lists who can continue. The full chat can arrive ahead of it.
    var ids = entry && Array.isArray(entry.agents) ? entry.agents
              : view.sharedAgents.concat(Object.keys(view.chat.sessions || {}))
    return ids.filter(function(id) { return id !== view.ownerId })
  }

  function validId(id) { return /^[0-9a-f]{16}$/.test(String(id || "")) }

  // The open chat's entry in the index: its title as shown (phase M19: a
  // rename, else the name its agent wrote, else the first sentence -- the
  // daemon decides, chats.display_title) and its summary. The chat file
  // can arrive ahead of the index; its own title stands in until then.
  readonly property var openMeta: {
    var all = Array.isArray(view.index.chats) ? view.index.chats : []
    for (var i = 0; i < all.length; i++) if (all[i] && all[i].id === view.chat.id) return all[i]
    return ({})
  }
  readonly property string openTitle: String(view.openMeta.title || view.chat.title || "")
  readonly property string openSummary: String(view.openMeta.summary || view.chat.summary || "")

  // How long a chat ran, first word to last: "12 min", "2 h", "over 3 days".
  function durationOf(c) {
    var a = Number(c.started) || 0, b = Number(c.updated) || 0
    var secs = b - a
    if (!(a > 0) || !(secs >= 60)) return ""
    if (secs < 3600) return Math.round(secs / 60) + " min"
    if (secs < 86400) return Math.round(secs / 3600) + " h"
    var days = Math.round(secs / 86400)
    return "over " + days + (days === 1 ? " day" : " days")
  }

  // The words of a search, filters (agent:, before:, after:) left out, for
  // matching on what the list already holds before the search answers.
  function plainWords(q) {
    return String(q || "").replace(/(^|\s)(agent|before|after):("[^"]*"|\S*)/gi, " ")
                          .replace(/\s+/g, " ").trim()
  }

  function ownerOf(c) { return String(c.owner || c.agent_id || "main") }

  // A Repeater's modelData, or JSON from a FileView, can hand over a list
  // Array.isArray does not recognise; membership is checked by hand.
  function has(list, id) {
    if (!list || list.length === undefined) return false
    for (var i = 0; i < list.length; i++) if (list[i] === id) return true
    return false
  }

  function currentAgentName(id) {
    if (id === "main") return s.mainLabel
    for (var i = 0; i < s.voiceAgents.length; i++) {
      var agent = s.voiceAgents[i]
      if (s.agentId(agent) === id) return s.agentLabel(agent)
    }
    return ""
  }

  // The owner's current name, or the saved label for a removed agent.
  function agentName(c) {
    return view.currentAgentName(view.ownerOf(c)) || String(c.agent_label || "a removed agent")
  }

  // Everyone who spoke, owner first: "Theo + Sora".
  function peopleOf(c) {
    var ids = [view.ownerOf(c)]
    var said = c.participants || []
    for (var i = 0; i < said.length; i++) if (!view.has(ids, said[i])) ids.push(String(said[i]))
    return ids.map(function(id, n) {
      return n === 0 ? view.agentName(c) : (view.currentAgentName(id) || id)
    }).join(" + ")
  }

  // Some agent's current chat: a shared chat can be Sora's while its
  // owner has moved on. For the label; Continue asks about the owner alone.
  function currentOf(agent) {
    var cur = view.index.current || {}
    var id = cur[agent === "main" ? "" : agent]
    return view.validId(id) ? id : ""
  }
  function inUseByAnyone(c) {
    var cur = view.index.current || {}
    for (var k in cur) if (cur[k] === c.id) return true
    return false
  }
  function inUse(c) {
    var cur = view.index.current || {}
    var id = view.ownerOf(c)
    return cur[id === "main" ? "" : id] === c.id
  }

  function lastSpeaker() {
    var exchanges = view.chat.exchanges
    var last = Array.isArray(exchanges) && exchanges.length > 0 ? exchanges[exchanges.length - 1] : null
    return String((last && last.agent_id) || view.ownerId)
  }

  function sessionSpeaker() {
    // Whoever spoke last. A message receipt is not an exchange: its agent
    // left somebody a note and may have no chat of its own.
    var rows = view.s.historyRows
    for (var i = rows.count - 1; i >= 0; i--)
      if (!rows.get(i).receipt) return String(rows.get(i).agentId || "main")
    return "main"
  }

  function exchangeSpeaker(id, label, kind, passedFrom) {
    var name = label || view.currentAgentName(id) || view.agentName(view.chat)
    if (kind === "brief") {
      var source = view.currentAgentName(passedFrom) || passedFrom || "another agent"
      return name + " (passed from " + source + ")"
    }
    // Master plan M27: said by itself when background work finished.
    if (kind === "unprompted") return name + " (unprompted)"
    return name
  }

  function groupOf(c) {
    if (c.pinned === true) return "Pinned"
    var now = new Date()
    var start = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime() / 1000
    var at = Number(c.updated) || 0
    if (at >= start) return "Today"
    if (at >= start - 6 * 86400) return "This week"
    return "Older"
  }

  function inScope(c) {
    if (view.scope === "multi")
      return c.participants !== undefined && c.participants.length > 1
    if (view.scope === "agent")
      return view.ownerOf(c) === view.scopeAgent || view.has(c.agents, view.scopeAgent)
             || view.has(c.participants, view.scopeAgent)
    return true
  }
  function passesFilter(c) {
    if (view.agentFilter === "all") return true
    if (view.agentFilter === "multi") return c.participants !== undefined && c.participants.length > 1
    return view.ownerOf(c) === view.agentFilter || view.has(c.participants, view.agentFilter)
  }
  // Until the search answers (or if it cannot run), the words the list
  // already holds: title, summary (M19), the last thing said, who. Filters
  // are left to the search.
  function localMatch(c, q) {
    var words = view.plainWords(q)
    if (words === "") return true
    var hay = (String(c.title || "") + " " + String(c.summary || "") + " " + String(c.preview || "")
               + " " + view.peopleOf(c)).toLowerCase()
    return hay.indexOf(words) >= 0
  }

  // Header rows and chat rows in one list, so the groups scroll with it.
  // With a search: one group, best match first.
  readonly property var rows: {
    var q = view.query.trim().toLowerCase()
    var groups = { "Pinned": [], "Today": [], "This week": [], "Older": [] }
    var found = []
    var all = Array.isArray(view.index.chats) ? view.index.chats : []
    for (var i = 0; i < all.length; i++) {
      var c = all[i] || {}
      if (!view.validId(c.id) || !view.inScope(c) || !view.passesFilter(c)) continue
      if (q !== "") {
        if (view.results !== null) {
          if (view.results[c.id] === undefined) continue
        } else if (!view.localMatch(c, q)) continue
        found.push(c)
        continue
      }
      groups[view.groupOf(c)].push(c)
    }
    var out = []
    if (q !== "") {
      if (view.results !== null)
        found.sort(function(a, b) {
          return (view.results[b.id] - view.results[a.id]) || ((Number(b.updated) || 0) - (Number(a.updated) || 0))
        })
      if (found.length > 0) out.push({ header: view.results !== null ? "Best matches" : "Matches" })
      for (var f = 0; f < found.length; f++) out.push({ chat: found[f] })
      return out
    }
    var order = ["Pinned", "Today", "This week", "Older"]
    for (var g = 0; g < order.length; g++) {
      if (groups[order[g]].length === 0) continue
      out.push({ header: order[g] })
      for (var j = 0; j < groups[order[g]].length; j++) out.push({ chat: groups[order[g]][j] })
    }
    return out
  }
  // Every saved chat in the index, whatever is filtered: the Chats page
  // reads the folder's size again when it moves.
  readonly property int savedCount: Array.isArray(view.index.chats) ? view.index.chats.length : 0
  readonly property int chatRowCount: {
    var n = 0
    for (var i = 0; i < view.rows.length; i++) if (view.rows[i].chat !== undefined) n++
    return n
  }

  readonly property var agents: {
    var out = [{ label: s.mainLabel, value: "main" }]
    for (var i = 0; i < s.voiceAgents.length; i++)
      out.push({ label: s.agentLabel(s.voiceAgents[i]), value: s.agentId(s.voiceAgents[i]) })
    return out
  }
  // The filter chips: only on the Chats page, where every chat is listed.
  readonly property var filterChips: view.scope !== "all" ? []
    : [{ id: "multi", label: "Agent conversations",
         tooltip: "Chats more than one agent has spoken in" }]
      .concat(view.agents.map(function(agent) {
        return { id: agent.value, label: agent.label, tooltip: "Chats " + agent.label + " has spoken in" }
      }))
  readonly property var shareOptions: view.agents.filter(function(agent) {
    return agent.value !== view.ownerId && view.sharedAgents.indexOf(agent.value) === -1
  })
  readonly property var unshareOptions: view.sharedAgents.map(function(id) {
    return { label: "Stop sharing with " + (view.currentAgentName(id) || id), value: id }
  })

  function whenOf(at) {
    if (!(at > 0)) return ""
    var d = new Date(at * 1000)
    var today = new Date()
    if (d.toDateString() === today.toDateString()) return Qt.formatTime(d, "h:mm AP")
    return Qt.formatDateTime(d, "MMM d, h:mm AP")
  }
  // On one agent's list, how a chat it does not own came
  // to be there, as the list said before M18.
  function relationOf(c) {
    if (view.scope !== "agent" || view.ownerOf(c) === view.scopeAgent) return ""
    if (view.has(c.participants, view.scopeAgent)) return " · passed to it"
    if (view.has(c.shared_with, view.scopeAgent)) return " · shared"
    return ""
  }
  function turnsOf(c) {
    var n = Number(c.count) || 0
    return n + (n === 1 ? " turn" : " turns")
  }

  // Asked for by the summon payload: {"page":"chats","chat":ID}, and
  // {"page":"chats","agent":ID} (an agent's Open chat), which sets the
  // filter to that agent -- only if the filter lists it; an id it does not
  // list leaves the filter as it was.
  Connections {
    target: view.s
    enabled: view.followSummon
    function onOpenChatChanged() {
      if (view.s.openChat !== "" && view.s.openChat !== view.selected) view.open(view.s.openChat)
    }
    function onChatsAgentChanged() { view.filterToAgent(view.s.chatsAgent) }
  }
  function filterToAgent(id) {
    if (id === "" || view.scope !== "all") return
    if (view.filterChips.some(function(c) { return c.id === id && c.id !== "multi" })) view.agentFilter = id
  }
  Component.onCompleted: {
    view.adoptPane()
    if (view.followSummon && view.s.openChat !== "") view.open(view.s.openChat)
    if (view.followSummon) view.filterToAgent(view.s.chatsAgent)
  }

  function open(id) {
    // The draft stays with the chat it was written in (UI plan): opening
    // another and coming back finds it, and so does a search.
    var kept = Object.assign({}, view.drafts)
    kept[view.selected] = composerField.draft()
    view.drafts = kept
    view.selected = id
    view.settingsOpen = false
    view.findOpen = false
    view.renaming = false
    view.menuOpen = false
    view.sessionMenuOpen = false
    view.addOpen = false
    deleteButton.disarm()
    view.note = ""
    view.find = ""
    findField.clearFind()
    view.resumeState = ""
    view.resumeNote = ""
    resumeWatch.stop()
    if (!sender.running) { view.sendState = ""; view.sendNote = ""; view.pendingText = "" }
    if (view.followSummon && view.validId(id)) view.s.openChat = id
    if (view.validId(id)) chatFile.reload()
    composerField.setDraft(String(view.drafts[id] || ""))
    view.pickRecipient()
  }

  // A new conversation, from the list's New chat (UI plan): the composer
  // with nobody's chat open; the first message starts it.
  function startNew() {
    view.open("new")
    Qt.callLater(composerField.focusDraft)
  }

  // --- search -----------------------------------------------------------------
  function search(text) {
    view.query = String(text || "")
    view.results = null
    view.searchNote = ""
    if (view.query.trim() === "") return
    if (searcher.running) { searcher.again = true; return }
    searcher.start(view.query)
  }
  Process {
    id: searcher
    property string asked: ""
    property bool again: false
    property bool launched: false
    property string pending: ""
    function start(q) {
      asked = q
      pending = q.replace(/[\r\n]+/g, " ") + "\n"
      launched = false
      command = ["agentvoice", "chats", "search", "--json"]
      running = true
    }
    stdinEnabled: true
    onStarted: { launched = true; write(pending); pending = "" }
    // A filter it could not read (phase M19): said, since leaving it out
    // widens the list.
    stderr: StdioCollector {
      onStreamFinished: if (searcher.asked === view.query && text.trim() !== "")
        view.searchNote = text.trim().replace(/^left out: /, "Left out: ")
    }
    stdout: StdioCollector {
      onStreamFinished: {
        if (searcher.asked !== view.query) return
        try {
          var hits = JSON.parse(text)
          var map = {}
          for (var i = 0; i < hits.length; i++)
            if (hits[i] && view.validId(hits[i].id)) map[hits[i].id] = Number(hits[i].score) || 0
          view.results = map
        } catch (e) {
          view.searchNote = "The search could not be read, so only titles and last lines are matched."
        }
      }
    }
    onRunningChanged: if (!running) {
      if (!launched)
        view.searchNote = "agentvoice could not be started, so only titles and last lines are matched."
      if (again) { again = false; if (view.query.trim() !== "") start(view.query) }
    }
  }

  // --- files ------------------------------------------------------------------
  FileView {
    id: indexFile
    path: view.dir + "/index.json"
    watchChanges: true
    printErrors: false
    onFileChanged: indexFile.reload()
    onLoaded: {
      try {
        var d = JSON.parse(indexFile.text())
        if (d && Array.isArray(d.chats))
          view.index = { chats: d.chats, current: (d.current && typeof d.current === "object") ? d.current : {} }
      } catch (e) {}
    }
    onLoadFailed: view.index = ({ chats: [], current: {} })
  }
  // The index may not exist when the watch is set (nothing saved yet), and
  // a file created later is never watched: read again while shown.
  Timer {
    interval: 2000
    running: view.visible
    repeat: true
    triggeredOnStart: true
    onTriggered: indexFile.reload()
  }

  ListModel { id: chatModel }
  FileView {
    id: chatFile
    path: view.validId(view.selected) ? view.dir + "/" + view.selected + ".json" : ""
    watchChanges: true
    printErrors: false
    onFileChanged: chatFile.reload()
    onLoaded: {
      var d = {}
      try { d = JSON.parse(chatFile.text()) } catch (e) { return }
      if (!d || d.id !== view.selected) return
      view.chat = d
      var ex = Array.isArray(d.exchanges) ? d.exchanges : []
      // Append in place to preserve scroll, unless the daemon dropped old turns.
      var firstChanged = chatModel.count > 0 && ex.length > 0 &&
                         chatModel.get(0).at !== (Number((ex[0] || {}).at) || 0)
      if (chatModel.count > ex.length || chatList.chatId !== d.id || firstChanged) {
        chatModel.clear()
        chatList.chatId = d.id
      }
      for (var i = chatModel.count; i < ex.length; i++) {
        var e = ex[i] || {}
        chatModel.append({
          at: Number(e.at) || 0,
          speakerId: String(e.agent_id || ""),
          speakerLabel: String(e.agent_label || ""),
          kind: String(e.kind || ""),
          passedFrom: String(e["for"] || ""),
          asked: String(e.asked || ""),
          askedLabel: String(e.asked_label || ""),
          transcript: String(e.transcript || ""),
          reply: String(e.reply || ""),
          thought: String(e.thinking || ""),
          failed: String(e.error || ""),
          stopped: e.stopped === true
        })
      }
      view.replyArrived(chatModel.count)
    }
    onLoadFailed: {
      view.chat = ({})
      chatModel.clear()
    }
  }

  // --- actions ----------------------------------------------------------------
  property string pendingVerb: ""
  Process {
    id: action
    property string input: ""
    stdinEnabled: true
    onStarted: { launched = true; if (input !== "") { write(input); input = "" } }
    stdout: StdioCollector {
      onStreamFinished: {
        if (view.pendingVerb === "export" && text.trim() !== "")
          view.note = "Saved to " + text.trim()
      }
    }
    stderr: StdioCollector {
      onStreamFinished: if (text.trim() !== "") {
        if (view.pendingVerb === "continue") view.resumeFailed(text.trim())
        else view.note = text.trim()
      }
    }
    property bool launched: false
    onExited: function(code, status) {
      if (code !== 0 && view.pendingVerb === "continue" && view.resumeState === "resuming")
        Qt.callLater(function() {
          if (view.resumeState === "resuming") view.resumeFailed("It could not be continued.")
        })
    }
    onRunningChanged: if (!running) {
      if (!launched && view.pendingVerb === "continue")
        view.resumeFailed("agentvoice could not be started, so nothing was continued.")
      launched = false
      indexFile.reload()
      chatFile.reload()
    }
  }
  function run(verb, args, input) {
    if (action.running) return false
    view.note = ""
    view.pendingVerb = verb
    action.input = input || ""
    action.command = ["agentvoice", "chats", verb].concat(args)
    action.running = true
    return true
  }
  // The new title on stdin, one line (phase M18): what was typed is not put
  // in a command line every account can read.
  function rename(id, title) {
    return view.run("rename", [id], String(title).replace(/[\r\n]+/g, " ") + "\n")
  }

  // --- talking from here (UI plan) -------------------------------------------
  // The composer sends with `agentvoice type`, the text on stdin. Into a
  // saved chat it adds --chat, so the message lands in the chat on screen
  // whatever the agent's current one is: the daemon continues it first, by
  // the rules Continue follows, or refuses and says why on the readout.

  // Who the composer sends to: an external id ("main" for the main agent).
  property string to: ""
  // Unsent text per open item ("session", "new", a chat id).
  property var drafts: ({})
  // "", "sending", "sent" (waiting for the reply) or "failed".
  property string sendState: ""
  property string sendNote: ""
  property string pendingText: ""
  property string pendingId: ""
  property string pendingTo: ""
  property int pendingBase: -1
  // After a new chat's first message: whose new chat to open once saved.
  property string newFor: ""
  property string newBefore: ""
  // Continue: "", "resuming", "ready" or "failed".
  property string resumeState: ""
  property string resumeNote: ""
  property string resumeFor: ""
  property bool menuOpen: false
  // This session's ⋯ menu, as menuOpen is the saved chat's.
  property bool sessionMenuOpen: false
  property bool addOpen: false
  // Find in conversation is behind its button in the title row, and its
  // box under that row only while it is open.
  property bool findOpen: false
  // The Chats page's Saving and privacy. It was a card above the list and
  // the chat, and with the page's title took a quarter of the window from
  // them (half, opened). Now `settingsLabel` says its state in one line
  // under the list, and that line opens `settingsPane` -- the page's own
  // rows, handed over -- where the chat is. `settingsDetail` is what is
  // saved, for the pane's heading. Empty label: no line, no pane (Agent
  // details and Communal, whose lists have no settings of their own).
  property string settingsLabel: ""
  property string settingsDetail: ""
  property Item settingsPane: null
  property bool settingsOpen: false
  // The height the pane wants. A page gives the browser at least this, so
  // a pane taller than the window scrolls with the page, where a search
  // result can be scrolled to, rather than inside a box of its own.
  readonly property real settingsNeeded: view.settingsOpen && view.settingsPane
                                         ? settingsHost.y + view.settingsPane.height : 0
  // The page writes the setting: a setting is written by a page, and this
  // list is drawn on three of them.
  signal saveChatsWanted()
  function adoptPane() {
    if (!view.settingsPane) return
    view.settingsPane.parent = settingsHost
    view.settingsPane.visible = true
  }
  onSettingsPaneChanged: view.adoptPane()
  function closeSettings() {
    view.settingsOpen = false
    if (savingDoor.visible) savingDoor.forceActiveFocus()
  }
  // Find in conversation: the words, matched against the open chat only.
  property string find: ""

  readonly property bool newOpen: view.selected === "new"
  // What an overlay inside the page is filled with: the theme's background
  // without its transparency, so nothing behind reads through it.
  readonly property color solid: Qt.rgba(view.s.background.r, view.s.background.g, view.s.background.b, 1)
  function matchesFind(text) {
    return view.find === "" || String(text || "").toLowerCase().indexOf(view.find) >= 0
  }
  readonly property int findHits: {
    if (view.find === "") return chatModel.count
    var n = 0
    for (var i = 0; i < chatModel.count; i++) {
      var e = chatModel.get(i)
      if (view.matchesFind(e.transcript + " " + e.reply)) n++
    }
    return n
  }
  readonly property bool micListening: view.s.vState !== "off" && view.s.vState !== "locked"

  // Who can be written to from here. A saved chat: its owner and whoever it
  // was shared or passed to (the index's `agents`, the same list Continue
  // with offered), each only while it still exists. Anywhere else: everyone.
  readonly property var recipients: {
    if (view.savedChatOpen) {
      var ids = [view.ownerId].concat(view.continueAgents)
      var out = []
      for (var i = 0; i < ids.length; i++) {
        var name = view.currentAgentName(ids[i])
        if (name !== "" && !out.some(function(o) { return o.value === ids[i] }))
          out.push({ value: ids[i], label: name })
      }
      return out
    }
    return view.agents
  }
  readonly property string toName: view.currentAgentName(view.to) || "the agent"
  onRecipientsChanged: if (!view.recipients.some(function(r) { return r.value === view.to })) view.pickRecipient()

  function pickRecipient() {
    var list = view.recipients
    var want = view.savedChatOpen ? view.lastSpeaker()
             : view.sessionOpen ? view.sessionSpeaker()
             : view.scope === "agent" && view.scopeAgent !== "" ? view.scopeAgent : "main"
    for (var i = 0; i < list.length; i++) if (list[i].value === want) { view.to = want; return }
    view.to = list.length > 0 ? list[0].value : ""
  }

  // Everyone in the open chat, owner first, then who spoke, then who it is
  // shared with: [{ id, name, shared }].
  readonly property var members: {
    if (!view.savedChatOpen) return []
    var ids = [view.ownerId]
    var said = view.chat.participants || []
    for (var i = 0; i < said.length; i++) if (!view.has(ids, said[i])) ids.push(String(said[i]))
    for (var j = 0; j < view.sharedAgents.length; j++)
      if (!view.has(ids, view.sharedAgents[j])) ids.push(String(view.sharedAgents[j]))
    return ids.map(function(id, n) {
      return { id: id, name: n === 0 ? view.agentName(view.chat) : (view.currentAgentName(id) || id),
               shared: view.has(view.sharedAgents, id) }
    })
  }

  // Why the composer cannot send right now, or "".
  readonly property string sendBlocked:
    !view.s.serviceActive ? "The voice service is off. Turn it on (Overview) to send."
    : view.to === "" ? (view.savedChatOpen ? "Nobody who can carry this chat on is still set up."
                                           : "There is no agent to send to.")
    : ""

  function send() {
    var t = composerField.draft().trim()
    if (t === "" || sender.running || view.sendBlocked !== "") return
    view.sendState = "sending"
    view.sendNote = ""
    view.pendingText = t
    view.pendingTo = view.to
    var id = ""
    for (var i = 0; i < 16; i++) id += "0123456789abcdef"[Math.floor(Math.random() * 16)]
    view.pendingId = id
    var command = ["agentvoice", "type", view.to, "--line", "--id", id]
    if (view.newOpen) {
      view.newFor = view.to
      view.newBefore = view.currentOf(view.to)
      sender.queue([["agentvoice", "chats", "new", view.to], command])
    } else if (view.savedChatOpen) {
      sender.queue([command.concat(["--chat", view.chat.id])])
    } else {
      sender.queue([command])
    }
  }
  function sent() {
    view.pendingBase = view.savedChatOpen ? chatModel.count : view.s.historyExchanges
    view.sendState = "sent"
    view.sendNote = "Sent to " + (view.currentAgentName(view.pendingTo) || "the agent")
                    + ". The reply appears here when it is done."
    composerField.setDraft("")
    var kept = Object.assign({}, view.drafts)
    kept[view.selected] = ""
    view.drafts = kept
    view.typingRefused()
  }
  function typingRefused() {
    var r = view.s.typedRefused
    if (view.sendState !== "sent" || !r || view.pendingId === "" || r.id !== view.pendingId
        || typeof r.text !== "string" || r.text === "") return
    var draft = composerField.draft()
    composerField.setDraft(view.pendingText + (draft === "" ? "" : "\n" + draft))
    view.sendFailed(r.text)
  }
  function sendFailed(why) {
    view.sendState = "failed"
    view.pendingText = ""
    view.newFor = ""
    view.sendNote = why + " Your message is still here: press Send to try again."
  }
  // The reply has landed: the pending line gives way to the real exchange.
  function replyArrived(count) {
    if (view.sendState === "sent" && view.pendingBase >= 0 && count > view.pendingBase) {
      view.sendState = ""
      view.sendNote = ""
      view.pendingText = ""
      view.pendingBase = -1
    }
  }
  // Exchanges, not rows: a receipt arriving is not the reply (M4a).
  Connections {
    target: view.s
    function onTypedRefusedChanged() { view.typingRefused() }
    function onHistoryExchangesChanged() { if (view.sessionOpen) view.replyArrived(view.s.historyExchanges) }
  }
  // A new chat is saved when its first turn ends: open it then.
  onIndexChanged: {
    if (view.newOpen && view.newFor !== "") {
      var id = view.currentOf(view.newFor)
      if (id !== "" && id !== view.newBefore) {
        var who = view.newFor
        view.newFor = ""
        view.sendState = ""
        view.sendNote = ""
        view.pendingText = ""
        view.open(id)
        view.to = who
      }
    }
  }

  Process {
    id: sender
    property var steps: []
    property string pending: ""
    property bool launched: false
    property string err: ""
    stdinEnabled: true
    function queue(list) { sender.steps = list; sender.next() }
    function next() {
      var step = sender.steps[0]
      sender.steps = sender.steps.slice(1)
      sender.launched = false
      sender.err = ""
      sender.pending = step[1] === "type" ? view.pendingText.replace(/[\r\n]+/g, " ") + "\n" : ""
      sender.command = step
      sender.running = true
    }
    onStarted: { launched = true; if (pending !== "") { write(pending); pending = "" } }
    stderr: StdioCollector { onStreamFinished: sender.err = text.trim() }
    // Decided a moment later, so stderr has been read by then.
    onExited: function(code, status) { Qt.callLater(sender.settle, code) }
    function settle(code) {
      if (code !== 0) view.sendFailed(sender.err !== "" ? "Not sent: " + sender.err + "." : "It was not sent.")
      else if (sender.steps.length > 0) sender.next()
      else view.sent()
    }
    onRunningChanged: if (!running && !launched) view.sendFailed("agentvoice could not be started, so nothing was sent.")
  }

  // Continue: the chosen agent takes this chat up. "Resuming…" until the
  // index says it is that agent's current chat -- the daemon's own word --
  // and only then "ready"; anything else is a failure with a way to retry.
  function continueChat() {
    var c = view.chat
    var who = view.to !== "" ? view.to : view.ownerId
    if (!view.run("continue", who === view.ownerId ? [c.id] : [c.id, who])) return
    view.resumeFor = who
    view.resumeState = "resuming"
    view.resumeNote = ""
    resumeWatch.ticks = 0
    resumeWatch.restart()
  }
  function resumeFailed(why) {
    resumeWatch.stop()
    view.resumeState = "failed"
    view.resumeNote = why
  }
  Timer {
    id: resumeWatch
    property int ticks: 0
    interval: 250
    repeat: true
    onTriggered: {
      ticks++
      indexFile.reload()
      if (action.running) return
      if (view.currentOf(view.resumeFor) === view.chat.id) {
        stop()
        view.resumeState = "ready"
        composerField.focusDraft()
      } else if (ticks > 32) {
        view.resumeFailed((view.currentAgentName(view.resumeFor) || "The agent") + " did not pick this chat up. "
                          + "If it is answering something, try again when it has finished.")
      }
    }
  }
  readonly property string resumeText: {
    var name = view.currentAgentName(view.resumeFor) || "The agent"
    if (view.resumeState === "resuming") return "Resuming…"
    if (view.resumeState === "failed") return view.resumeNote
    if (view.resumeState === "ready")
      return view.micListening
        ? name + " is ready: speak now, no wake phrase needed for a few seconds, or type below."
        : name + " is ready: type below. (The microphone is " + (view.s.vState === "locked" ? "closed while locked" : "muted") + ".)"
    return ""
  }

  component SendButton: ActionButton {
    text: "Send to another agent"
    bordered: true
    focusable: true
    enabled: view.s.serviceActive
    tooltipText: view.s.serviceActive ? "" : "The service is not running"
    fontFamily: view.s.fontFamily
    foreground: enabled ? view.s.foreground : view.s.dim
    width: Math.min(implicitWidth, parent.width)
  }

  // --- the list ---------------------------------------------------------------
  Column {
    id: side
    // Lit by the tour (ui/TourSteps.js).
    objectName: "chatsList"
    // Narrow: the list alone until a chat is opened, then the chat alone
    // with a way back, rather than two columns too thin to read.
    visible: !view.narrow || !(view.sessionOpen || view.savedChatOpen || view.newOpen || view.settingsOpen)
    width: view.narrow ? view.width : Math.min(Style.space(280), view.width * 0.34)
    height: parent.height
    spacing: Style.space(8)

    // New chat beside the list it adds to (UI plan).
    Item {
      width: parent.width
      height: newChatButton.implicitHeight
      Text {
        anchors.left: parent.left
        anchors.right: newChatButton.left
        anchors.rightMargin: Style.space(8)
        anchors.verticalCenter: parent.verticalCenter
        elide: Text.ElideRight
        text: view.scope === "agent" ? "Chats with " + (view.currentAgentName(view.scopeAgent) || "this agent")
              : view.scope === "multi" ? "Agent conversations" : "Chats"
        color: view.s.foreground
        font.family: view.s.fontFamily
        // The page's title on the Chats page, which has no header above it.
        font.pixelSize: view.scope === "all" ? Style.font.title : Style.font.body
        font.bold: true
      }
      ActionButton {
        id: newChatButton
        objectName: "newChat"
        anchors.right: parent.right
        anchors.verticalCenter: parent.verticalCenter
        text: "New chat"
        bordered: true
        tooltipText: "Start a new conversation; every saved chat stays here"
        fontFamily: view.s.fontFamily
        foreground: view.s.foreground
        onClicked: view.startNew()
      }
    }

    // The search, and whose chats are listed, on one line: the agent filter
    // was a row or two of chips under the box.
    Item {
      width: parent.width
      height: searchBox.height
      SearchField {
        id: searchBox
        width: parent.width - (agentPicker.visible ? agentPicker.width + Style.space(6) : 0)
        // Two searches, said apart (UI plan): this one looks through every
        // chat; "Find in this conversation" looks inside the open one.
        placeholder: view.scope === "agent" ? "Search these chats" : "Search chats"
        tooltip: "Words from any chat. Narrow it with agent:Theo, after:7d or before:2026-11-30."
        foreground: view.s.foreground
        accent: view.s.accent
        fontFamily: view.s.fontFamily
        onSearched: function(t) { view.search(t) }
      }
      CompactSelector {
        id: agentPicker
        objectName: "chatFilter"
        visible: view.scope === "all"
        anchors.right: parent.right
        width: Math.min(implicitWidth, parent.width * 0.45)
        height: searchBox.height
        accessibleName: "Whose chats are listed"
        tooltip: "List every chat, one agent's, or those more than one agent spoke in"
        value: view.agentFilter
        options: [{ value: "all", label: "All chats" }].concat(view.filterChips.map(function(c) {
          return { value: c.id, label: c.label }
        }))
        holdMs: 0
        foreground: view.s.foreground
        accent: view.s.accent
        fontFamily: view.s.fontFamily
        onCommitted: function(v) { view.agentFilter = v }
      }
    }
    Text {
      visible: view.searchNote !== ""
      width: parent.width
      wrapMode: Text.WordWrap
      text: view.searchNote
      textFormat: Text.PlainText
      color: view.s.dim
      font.family: view.s.fontFamily
      font.pixelSize: Style.font.caption
    }

    Rectangle {
      visible: view.showSession
      width: parent.width
      height: sessionName.implicitHeight + Style.space(12)
      radius: Style.cornerRadius
      color: view.sessionOpen ? Qt.rgba(view.s.foreground.r, view.s.foreground.g, view.s.foreground.b, 0.12)
                              : "transparent"
      border.width: activeFocus ? 1 : 0
      border.color: view.s.accent
      activeFocusOnTab: true
      Accessible.role: Accessible.Button
      Accessible.name: "This session, " + view.s.historyExchanges + " exchanges"
      Accessible.focusable: true
      Accessible.onPressAction: view.open("session")
      Keys.onReturnPressed: view.open("session")
      Keys.onSpacePressed: view.open("session")
      Text {
        id: sessionName
        x: Style.space(8)
        anchors.verticalCenter: parent.verticalCenter
        text: "This session"
        color: view.s.foreground
        font.family: view.s.fontFamily
        font.pixelSize: Style.font.body
        font.bold: true
      }
      Text {
        anchors.right: parent.right
        anchors.rightMargin: Style.space(8)
        anchors.baseline: sessionName.baseline
        width: Math.min(implicitWidth, parent.width - sessionName.width - Style.space(24))
        elide: Text.ElideRight
        text: view.s.historyExchanges + (view.s.historyExchanges === 1 ? " exchange" : " exchanges")
        color: view.s.dim
        font.family: view.s.fontFamily
        font.pixelSize: Style.font.caption
      }
      MouseArea { anchors.fill: parent; cursorShape: Qt.PointingHandCursor; onClicked: view.open("session") }
    }

    ListView {
      id: list
      visible: view.rows.length > 0
      width: parent.width
      height: parent.height - y - (savingDoor.visible ? savingDoor.height + Style.space(8) : 0)
      clip: true
      spacing: Style.space(2)
      model: view.rows
      boundsBehavior: Flickable.StopAtBounds
      QQC.ScrollBar.vertical: QQC.ScrollBar { policy: QQC.ScrollBar.AsNeeded }

      delegate: Item {
        id: row
        required property var modelData
        readonly property bool isHeader: modelData.header !== undefined
        readonly property var c: modelData.chat || ({})
        width: ListView.view ? ListView.view.width - Style.space(8) : 0
        height: isHeader ? headerText.implicitHeight + Style.space(10) : chatRow.implicitHeight + Style.space(12)

        Text {
          id: headerText
          visible: row.isHeader
          anchors.bottom: parent.bottom
          anchors.bottomMargin: Style.space(2)
          x: Style.space(8)
          text: row.isHeader ? String(row.modelData.header).toUpperCase() : ""
          color: view.s.dim
          font.family: view.s.fontFamily
          font.pixelSize: Style.font.caption
          font.bold: true
        }

        Rectangle {
          id: chatCell
          visible: !row.isHeader
          anchors.fill: parent
          radius: Style.cornerRadius
          color: view.selected === row.c.id
                 ? Qt.rgba(view.s.foreground.r, view.s.foreground.g, view.s.foreground.b, 0.12)
                 : rowMouse.containsMouse
                   ? Qt.rgba(view.s.foreground.r, view.s.foreground.g, view.s.foreground.b, 0.05)
                   : "transparent"
          border.width: chatCell.activeFocus ? 1 : 0
          border.color: view.s.accent
          activeFocusOnTab: !row.isHeader
          Accessible.role: row.isHeader ? Accessible.Heading : Accessible.ListItem
          Accessible.name: row.isHeader ? "" : String(row.c.title || "untitled chat")
          Accessible.focusable: !row.isHeader
          Accessible.onPressAction: if (!row.isHeader) view.open(row.c.id)
          Keys.onReturnPressed: view.open(row.c.id)
          Keys.onSpacePressed: view.open(row.c.id)
          // The owner's colour, down the left edge, as in the chat itself.
          Rectangle {
            x: Style.space(2)
            anchors.verticalCenter: parent.verticalCenter
            width: Style.space(3)
            height: parent.height - Style.space(12)
            radius: width / 2
            color: view.s.agentTint(view.ownerOf(row.c))
          }
          Column {
            id: chatRow
            anchors.verticalCenter: parent.verticalCenter
            x: Style.space(10)
            width: parent.width - Style.space(18)
            spacing: Style.space(1)
            Text {
              width: parent.width
              elide: Text.ElideRight
              text: (row.c.pinned === true ? "\u{f0403} " : "") + String(row.c.title || "Untitled chat")
              textFormat: Text.PlainText
              color: view.s.foreground
              font.family: view.s.fontFamily
              font.pixelSize: Style.font.body
              font.bold: view.selected === row.c.id
            }
            Text {
              width: parent.width
              elide: Text.ElideRight
              text: view.peopleOf(row.c) + view.relationOf(row.c) + " · " + view.whenOf(row.c.updated)
                    + " · " + view.turnsOf(row.c)
                    + (view.durationOf(row.c) !== "" ? " · " + view.durationOf(row.c) : "")
                    + (view.inUseByAnyone(row.c) ? " · in use" : "")
              textFormat: Text.PlainText
              color: view.inUseByAnyone(row.c) ? view.s.accent : view.s.dim
              font.family: view.s.fontFamily
              font.pixelSize: Style.font.caption
            }
            // Its summary (phase M19), written by its own agent once it
            // went quiet; until then, the last thing said.
            Text {
              width: parent.width
              visible: text !== ""
              elide: Text.ElideRight
              text: String(row.c.summary || row.c.preview || "").replace(/\s+/g, " ")
              textFormat: Text.PlainText
              color: Qt.rgba(view.s.foreground.r, view.s.foreground.g, view.s.foreground.b, 0.45)
              font.family: view.s.fontFamily
              font.pixelSize: Style.font.caption
            }
          }
          MouseArea {
            id: rowMouse
            anchors.fill: parent
            hoverEnabled: true
            cursorShape: Qt.PointingHandCursor
            onClicked: view.open(row.c.id)
          }
        }
      }
    }

    Text {
      visible: view.rows.length === 0
      width: parent.width
      wrapMode: Text.WordWrap
      text: !view.s.saveChats && (view.index.chats || []).length === 0
            ? "Saving chats is off, so nothing is kept once a conversation ends."
            : view.query.trim() !== "" ? "No saved chat matches “" + view.query.trim() + "”."
            : view.agentFilter !== "all" ? "No saved chat matches this filter."
            : view.scope === "multi" || view.agentFilter === "multi"
              ? "No conversations with more than one agent yet. Pass a chat to another agent, or share it."
            : view.scope === "agent" ? "No saved chats with " + (view.currentAgentName(view.scopeAgent) || "this agent") + " yet."
            : "No saved chats yet. Each conversation is saved here as it happens."
      textFormat: Text.PlainText
      color: view.s.dim
      font.family: view.s.fontFamily
      font.pixelSize: Style.font.caption
    }
    ActionButton {
      objectName: "turnOnSaving"
      // Only where the page can switch it on (the Chats page).
      visible: view.settingsLabel !== "" && view.rows.length === 0
               && !view.s.saveChats && (view.index.chats || []).length === 0
      text: "Turn on saving"
      tooltipText: "Keep chats on disk so they can be browsed and continued later. Readable by you alone."
      bordered: true
      fontFamily: view.s.fontFamily
      foreground: view.s.foreground
      onClicked: view.saveChatsWanted()
    }
  }

  // Saving and privacy: its state in one line under the list, and the way in.
  ActionButton {
    id: savingDoor
    objectName: "savingDoor"
    visible: side.visible && view.settingsLabel !== ""
    x: side.x
    y: side.y + side.height - height
    width: side.width
    leftAlign: true
    iconText: "\u{f0493}"
    text: view.settingsLabel
    fontSize: Style.font.caption
    selected: view.settingsOpen
    tooltipText: "Saving and privacy: what is kept, for how long, and Delete all"
    accessibleName: "Saving and privacy. " + view.settingsLabel
    fontFamily: view.s.fontFamily
    foreground: view.s.foreground
    onClicked: view.settingsOpen = !view.settingsOpen
  }
  Item {
    id: settingsMain
    objectName: "savingPane"
    visible: view.settingsOpen
    anchors.left: view.narrow ? parent.left : side.right
    anchors.leftMargin: view.narrow ? 0 : Style.space(16)
    anchors.right: parent.right
    height: parent.height
    // What settings search unfolds on its way to a control (Settings.qml's
    // revealStep): a result inside the pane opens it.
    readonly property bool expanded: view.settingsOpen
    function flip() { view.settingsOpen = !view.settingsOpen }
    Keys.onEscapePressed: view.closeSettings()
    Item {
      id: settingsHead
      width: parent.width
      height: Math.max(settingsTitle.implicitHeight, settingsDone.implicitHeight)
      Text {
        id: settingsTitle
        anchors.left: parent.left
        anchors.right: settingsDone.left
        anchors.rightMargin: Style.space(10)
        anchors.verticalCenter: parent.verticalCenter
        elide: Text.ElideRight
        text: "Saving and privacy"
        color: view.s.foreground
        font.family: view.s.fontFamily
        font.pixelSize: Style.font.subtitle
        font.bold: true
      }
      ActionButton {
        id: settingsDone
        objectName: "savingDone"
        anchors.right: parent.right
        anchors.verticalCenter: parent.verticalCenter
        text: view.narrow ? "← All chats" : "Done"
        accessibleName: "Close Saving and privacy"
        bordered: true
        fontFamily: view.s.fontFamily
        foreground: view.s.foreground
        onClicked: view.closeSettings()
      }
    }
    Text {
      id: settingsSub
      anchors.top: settingsHead.bottom
      anchors.topMargin: Style.space(4)
      width: parent.width
      wrapMode: Text.WordWrap
      text: view.settingsLabel + (view.settingsDetail !== "" ? " · " + view.settingsDetail : "")
      textFormat: Text.PlainText
      color: view.s.dim
      font.family: view.s.fontFamily
      font.pixelSize: Style.font.caption
    }
    // The page's rows (adoptPane): as tall as they are, the page scrolling
    // when that is more than the window (settingsNeeded).
    Item {
      id: settingsHost
      anchors.top: settingsSub.bottom
      anchors.topMargin: Style.space(12)
      anchors.left: parent.left
      anchors.right: parent.right
      anchors.rightMargin: Style.space(10)
      height: view.settingsPane ? view.settingsPane.height : 0
    }
  }

  // --- the open chat ----------------------------------------------------------
  Item {
    id: main
    visible: (!view.narrow || view.sessionOpen || view.savedChatOpen || view.newOpen) && !view.settingsOpen
    anchors.left: view.narrow ? parent.left : side.right
    anchors.leftMargin: view.narrow ? 0 : Style.space(16)
    anchors.right: parent.right
    height: parent.height

    ActionButton {
      id: back
      // Lit by the tour where the list is folded away behind it.
      objectName: "chatsBack"
      visible: view.narrow
      text: "← All chats"
      bordered: true
      focusable: true
      fontFamily: view.s.fontFamily
      foreground: view.s.foreground
      onClicked: view.selected = ""
    }

    Text {
      visible: !view.sessionOpen && !view.savedChatOpen && !view.newOpen
      anchors.centerIn: parent
      width: Math.min(parent.width, Style.space(320))
      horizontalAlignment: Text.AlignHCenter
      wrapMode: Text.WordWrap
      text: view.chatRowCount > 0 ? "Pick a chat on the left to read it." : ""
      color: view.s.dim
      font.family: view.s.fontFamily
      font.pixelSize: Style.font.body
    }

    // This session: the same rows the plain view shows.
    ListView {
      id: sessionList
      objectName: "sessionList"
      visible: view.sessionOpen
      anchors.top: sessionHead.bottom
      anchors.topMargin: Style.spacing.md
      anchors.left: parent.left
      anchors.right: parent.right
      anchors.bottom: composer.top
      anchors.bottomMargin: Style.spacing.md
      clip: true
      spacing: Style.spacing.xl
      model: view.showSession ? view.s.historyRows : null
      boundsBehavior: Flickable.StopAtBounds
      QQC.ScrollBar.vertical: QQC.ScrollBar { policy: QQC.ScrollBar.AsNeeded }
      // At the end while you are at the end, so a turn taken with the page
      // open appears without scrolling; left alone once you have scrolled
      // back to read.
      property bool following: true
      onMovementEnded: following = atYEnd
      onCountChanged: if (following) Qt.callLater(sessionList.positionViewAtEnd)
      onVisibleChanged: if (visible) { following = true; Qt.callLater(sessionList.positionViewAtEnd) }
      // The page opens on this view and settles shorter a moment later: the
      // end stays in sight then too, as the saved chat's does.
      onHeightChanged: if (following) Qt.callLater(sessionList.positionViewAtEnd)
      delegate: ExchangeItem {
        required property int index
        required property real at
        required property string agent
        required property string agentId
        required property string transcript
        required property string reply
        required property string thought
        required property string failed
        required property bool stopped
        required property bool fresh
        required property int latency
        required property bool unprompted
        required property bool receipt
        width: ListView.view ? ListView.view.width - Style.space(10) : 0
        when: view.s.timeOf(at)
        // Master plan M27: a line said with nobody asking is marked so.
        who: agent + (unprompted ? " (unprompted)" : "")
        tint: view.s.agentTint(agentId)
        latencyMs: latency
        heard: transcript
        // M4a: a receipt is a crew line, not a bubble from its sender.
        answer: receipt ? "" : reply
        note: receipt ? reply : ""
        thinking: thought
        failure: failed
        wasStopped: stopped
        startsNew: fresh && index > 0
        foreground: view.s.foreground
        background: view.s.background
        accent: view.s.accent
        urgent: view.s.urgent
        fontFamily: view.s.fontFamily
      }
    }
    Text {
      visible: view.sessionOpen && view.s.historyExchanges === 0
      anchors.centerIn: sessionList
      width: Math.min(parent.width, Style.space(380))
      horizontalAlignment: Text.AlignHCenter
      wrapMode: Text.WordWrap
      text: view.s.keepHistory ? "Nothing yet this session. Each exchange appears here as it ends."
                               : "Keeping this session's conversation is off (Saving and privacy, under the chat list)."
      color: view.s.dim
      font.family: view.s.fontFamily
      font.pixelSize: Style.font.body
    }
    // What it is and what is done to it, in one row above it: this was two
    // lines of text and a row of buttons under the conversation.
    Column {
      id: sessionHead
      visible: view.sessionOpen
      anchors.top: view.narrow ? back.bottom : parent.top
      anchors.topMargin: view.narrow ? Style.spacing.md : 0
      width: parent.width
      spacing: Style.space(4)
      Item {
        width: parent.width
        height: Math.max(sessionTitle.implicitHeight, sessionActions.height, newChatButton.height)
        Text {
          id: sessionTitle
          anchors.left: parent.left
          anchors.right: sessionActions.left
          anchors.rightMargin: Style.space(10)
          anchors.verticalCenter: parent.verticalCenter
          elide: Text.ElideRight
          text: "This session"
          color: view.s.foreground
          font.family: view.s.fontFamily
          font.pixelSize: Style.font.subtitle
          font.bold: true
        }
        Row {
          id: sessionActions
          anchors.right: parent.right
          anchors.verticalCenter: parent.verticalCenter
          spacing: Style.space(6)
          SendButton {
            visible: view.s.historyExchanges > 0
            width: implicitWidth
            // The chat the daemon would pass (the source's current one), so
            // the sheet previews what goes, not this session's memory.
            onClicked: view.s.openSendSheet(view.sessionSpeaker(), view.currentOf(view.sessionSpeaker()))
          }
          DangerButton {
            visible: view.s.historyRows.count > 0
            text: "Clear"
            question: "Clear this session's conversation?"
            confirmText: "Clear"
            maxWidth: sessionHead.width * 0.6
            foreground: view.s.foreground
            urgent: view.s.urgent
            fontFamily: view.s.fontFamily
            onConfirmed: view.s.clearSession()
          }
          // This session's actions, the saved chat's way: everything that
          // can be done to it, in one menu under this button.
          ActionButton {
            id: sessionActionsButton
            objectName: "sessionActions"
            iconText: "\u{f01d8}"
            tooltipText: "Session actions: send, start a new chat, saving and privacy, or clear"
            accessibleName: "Session actions"
            bordered: true
            selected: view.sessionMenuOpen
            fontFamily: view.s.fontFamily
            foreground: view.s.foreground
            onClicked: {
              view.sessionMenuOpen = !view.sessionMenuOpen
              if (view.sessionMenuOpen) Qt.callLater(sessionSendAction.forceActiveFocus)
            }
          }
        }
      }
      Text {
        width: parent.width
        elide: Text.ElideRight
        text: "In memory only, gone at logout. Saved chats are kept separately."
        color: view.s.dim
        font.family: view.s.fontFamily
        font.pixelSize: Style.font.caption
      }
    }

    // A new chat, before its first message (UI plan).
    Column {
      id: newHead
      visible: view.newOpen
      anchors.top: view.narrow ? back.bottom : parent.top
      anchors.topMargin: view.narrow ? Style.spacing.md : 0
      width: parent.width
      spacing: Style.space(6)
      Text {
        width: parent.width
        wrapMode: Text.WordWrap
        height: Math.max(implicitHeight, newChatButton.height)
        verticalAlignment: Text.AlignVCenter
        text: "New chat"
        color: view.s.foreground
        font.family: view.s.fontFamily
        font.pixelSize: Style.font.subtitle
        font.bold: true
      }
      Text {
        width: parent.width
        wrapMode: Text.WordWrap
        text: "Pick who to talk to and write the first message. It starts a fresh conversation for that agent; "
              + "its current chat stays saved in the list."
        color: view.s.dim
        font.family: view.s.fontFamily
        font.pixelSize: Style.font.caption
      }
    }

    // A saved chat.
    Column {
      id: chatHead
      visible: view.savedChatOpen
      anchors.top: view.narrow ? back.bottom : parent.top
      anchors.topMargin: view.narrow ? Style.spacing.md : 0
      width: parent.width
      spacing: Style.space(8)

      // The title, and one menu for what is done to the chat itself.
      Item {
        width: parent.width
        height: Math.max(view.renaming ? renameField.implicitHeight : titleText.implicitHeight,
                         actionsButton.implicitHeight)
        Text {
          id: titleText
          visible: !view.renaming
          anchors.left: parent.left
          anchors.right: findButton.left
          anchors.rightMargin: Style.space(10)
          anchors.verticalCenter: parent.verticalCenter
          // One line: the whole title is in the list, and under the pointer.
          elide: Text.ElideRight
          text: view.openTitle
          textFormat: Text.PlainText
          color: view.s.foreground
          font.family: view.s.fontFamily
          font.pixelSize: Style.font.subtitle
          font.bold: true
          MouseArea {
            id: titleHover
            anchors.fill: parent
            hoverEnabled: true
            acceptedButtons: Qt.NoButton
          }
          Tip { tipText: view.openTitle; shown: titleHover.containsMouse && titleText.truncated; fontFamily: view.s.fontFamily }
        }
        TextField {
          id: renameField
          visible: view.renaming
          anchors.left: parent.left
          anchors.right: findButton.left
          anchors.rightMargin: Style.space(10)
          anchors.verticalCenter: parent.verticalCenter
          foreground: view.s.foreground
          font.family: view.s.fontFamily
          Accessible.name: "New name for this chat"
          onAccepted: {
            var t = text.trim()
            if (t !== "" && t !== view.openTitle) view.rename(view.chat.id, t)
            view.renaming = false
          }
          Keys.onEscapePressed: view.renaming = false
          // Inside the field: qmllint cannot see the base type's `text` from
          // outside it (Omarchy's TextField wraps QtQuick.Controls').
          function begin(title) {
            text = title
            forceActiveFocus()
            selectAll()
          }
        }
        // Find in conversation: one button here, the box under the row
        // only while it is in use.
        ActionButton {
          id: findButton
          objectName: "findToggle"
          anchors.right: actionsButton.left
          anchors.rightMargin: Style.space(6)
          anchors.verticalCenter: parent.verticalCenter
          iconText: "\u{f0349}"
          tooltipText: "Find in this conversation"
          bordered: true
          selected: view.findOpen
          fontFamily: view.s.fontFamily
          foreground: view.s.foreground
          onClicked: {
            view.findOpen = !view.findOpen
            if (view.findOpen) Qt.callLater(findField.forceActiveFocus)
            else findField.clearFind()
          }
        }
        ActionButton {
          id: actionsButton
          objectName: "chatActions"
          anchors.right: parent.right
          anchors.verticalCenter: parent.verticalCenter
          iconText: "\u{f01d8}"
          tooltipText: "Chat actions: rename, pin, export, find, pass, add an agent or delete"
          bordered: true
          selected: view.menuOpen
          fontFamily: view.s.fontFamily
          foreground: view.s.foreground
          onClicked: {
            view.addOpen = false
            view.menuOpen = !view.menuOpen
            if (view.menuOpen) Qt.callLater(renameAction.forceActiveFocus)
          }
        }
      }

      // Continue, who is in the chat, and the way to add someone, on one
      // line (it wraps when there is no room): these were three rows.
      Flow {
        id: membersRow
        objectName: "chatMembers"
        width: parent.width
        spacing: Style.space(6)
        ActionButton {
          id: continueButton
          objectName: "continueChat"
          text: view.resumeState === "failed" ? "Try again" : "Continue with " + view.toName
          iconText: "\u{f040a}"
          bordered: true
          enabled: view.s.serviceActive && view.to !== "" && view.resumeState !== "resuming"
          tooltipText: !view.s.serviceActive ? "The voice service is off"
                       : "Make this " + view.toName + "'s current chat, ready to talk"
          fontFamily: view.s.fontFamily
          foreground: enabled ? view.s.foreground : view.s.dim
          width: Math.min(implicitWidth, parent.width)
          onClicked: view.continueChat()
        }
        Text {
          leftPadding: Style.space(6)
          height: addAgentButton.height
          verticalAlignment: Text.AlignVCenter
          text: "\u{f0849}"
          color: view.s.dim
          font.family: view.s.fontFamily
          font.pixelSize: Style.font.body
          Accessible.role: Accessible.StaticText
          Accessible.name: "Agents in this conversation"
        }
        Repeater {
          model: view.members
          Item {
            id: member
            required property var modelData
            width: memberPill.implicitWidth
            height: addAgentButton.height
            Pill {
              id: memberPill
              anchors.verticalCenter: parent.verticalCenter
              text: member.modelData.name + (member.modelData.shared ? " · shared" : "")
              tooltip: member.modelData.shared ? member.modelData.name + " can read this chat and carry it on"
                       : member.modelData.id === view.ownerId ? "The chat is " + member.modelData.name + "'s"
                       : member.modelData.name + " has spoken in it"
              foreground: view.s.foreground
              accent: view.s.accent
              fontFamily: view.s.fontFamily
            }
          }
        }
        ActionButton {
          id: addAgentButton
          objectName: "addAgent"
          text: view.addOpen ? "Done" : "Add agent"
          accessibleName: view.addOpen ? "Close adding agents" : "Add an agent to this conversation"
          bordered: true
          fontFamily: view.s.fontFamily
          foreground: view.s.foreground
          onClicked: {
            view.addOpen = !view.addOpen
            view.menuOpen = false
          }
        }
      }

      // Find in conversation: inside this chat only, said apart from the
      // list's search over every chat (UI plan).
      Item {
        id: findBox
        visible: view.findOpen
        width: parent.width
        height: findField.implicitHeight
        TextField {
          id: findField
          objectName: "findInChat"
          anchors.left: parent.left
          anchors.right: findCount.left
          anchors.rightMargin: findCount.text !== "" ? Style.space(8) : 0
          placeholderText: "Find in this conversation"
          foreground: view.s.foreground
          font.family: view.s.fontFamily
          Accessible.name: "Find in this conversation"
          onTextChanged: view.find = text.trim().toLowerCase()
          Keys.onEscapePressed: function(e) {
            if (text !== "") text = ""
            else { view.findOpen = false; findButton.forceActiveFocus() }
            e.accepted = true
          }
          function clearFind() { text = "" }
        }
        Text {
          id: findCount
          anchors.right: parent.right
          anchors.verticalCenter: parent.verticalCenter
          text: view.find === "" ? "" : view.findHits + " of " + chatModel.count
          color: view.findHits === 0 && view.find !== "" ? view.s.urgent : view.s.dim
          font.family: view.s.fontFamily
          font.pixelSize: Style.font.caption
        }
      }

      // What became of Continue: only while there is something to say.
      Text {
        objectName: "resumeStatus"
        visible: text !== ""
        width: parent.width
        wrapMode: Text.WordWrap
        text: view.resumeText
        textFormat: Text.PlainText
        color: view.resumeState === "failed" ? view.s.urgent
               : view.resumeState === "ready" ? view.s.accent : view.s.dim
        font.family: view.s.fontFamily
        font.pixelSize: Style.font.caption
      }

      Text {
        visible: view.note !== ""
        width: parent.width
        wrapMode: Text.WordWrap
        text: view.note
        textFormat: Text.PlainText
        color: view.s.dim
        font.family: view.s.fontFamily
        font.pixelSize: Style.font.caption
      }

    }

    // Adding someone, and what it does: the existing share and handoff,
    // with their access rules (`chats share`, the send sheet).
    Rectangle {
      objectName: "addAgentPanel"
      visible: view.addOpen && view.savedChatOpen
      z: 20
      // Under the row it was opened from, over the thread, as the chat
      // actions are: opened in the header, it pushed the composer away.
      y: chatHead.y + chatHead.height + Style.space(4)
      width: parent.width
      height: addColumn.implicitHeight + Style.space(20)
      radius: Style.cornerRadius
      color: view.solid
      Keys.onEscapePressed: { view.addOpen = false; addAgentButton.forceActiveFocus() }
      border.width: 1
      border.color: Qt.rgba(view.s.foreground.r, view.s.foreground.g, view.s.foreground.b, 0.25)
      Column {
        id: addColumn
        x: Style.space(10)
        y: Style.space(10)
        width: parent.width - Style.space(20)
        spacing: Style.space(8)
        Text {
          width: parent.width
          wrapMode: Text.WordWrap
          text: view.shareOptions.length > 0
                ? "Adding an agent shares this chat with it: it can read it, and carry it on when you send to it here or press Continue. Nothing is sent to it until you do."
                : "Every agent already has this chat."
          color: view.s.foreground
          font.family: view.s.fontFamily
          font.pixelSize: Style.font.caption
        }
        Flow {
          width: parent.width
          spacing: Style.space(6)
          Repeater {
            model: view.shareOptions
            ActionButton {
              required property var modelData
              text: "Add " + modelData.label
              accessibleName: "Share this chat with " + modelData.label
              bordered: true
              fontFamily: view.s.fontFamily
              foreground: view.s.foreground
              onClicked: view.run("share", [view.chat.id, modelData.value])
            }
          }
        }
        Text {
          width: parent.width
          wrapMode: Text.WordWrap
          text: "Or hand the conversation over: another agent gets a summary and takes the next turn."
          color: view.s.dim
          font.family: view.s.fontFamily
          font.pixelSize: Style.font.caption
        }
        SendButton {
          text: "Pass to another agent…"
          onClicked: view.s.openSendSheet(view.lastSpeaker(), view.chat.id)
        }
        // Managing access: whoever it is shared with can be taken off.
        Text {
          visible: view.sharedAgents.length > 0
          width: parent.width
          wrapMode: Text.WordWrap
          text: "Shared with " + view.sharedAgents.map(function(id) {
            return view.currentAgentName(id) || id
          }).join(", ") + ". Stopping a share takes the chat back; what it already read stays with it."
          textFormat: Text.PlainText
          color: view.s.dim
          font.family: view.s.fontFamily
          font.pixelSize: Style.font.caption
        }
        Flow {
          visible: view.sharedAgents.length > 0
          width: parent.width
          spacing: Style.space(6)
          Repeater {
            model: view.unshareOptions
            ActionButton {
              required property var modelData
              text: modelData.label
              bordered: true
              fontFamily: view.s.fontFamily
              foreground: view.s.foreground
              onClicked: view.run("unshare", [view.chat.id, modelData.value])
            }
          }
        }
      }
    }

    // This session's actions, over the thread under their button.
    Rectangle {
      id: sessionMenu
      objectName: "sessionActionsMenu"
      visible: view.sessionMenuOpen && view.sessionOpen
      z: 20
      anchors.right: parent.right
      y: sessionHead.y + sessionActionsButton.height + Style.space(4)
      width: Math.min(parent.width, Style.space(260))
      height: sessionColumn.implicitHeight + Style.space(16)
      radius: Style.cornerRadius
      color: view.solid
      border.width: 1
      border.color: Qt.rgba(view.s.foreground.r, view.s.foreground.g, view.s.foreground.b, 0.3)
      Keys.onEscapePressed: { view.sessionMenuOpen = false; sessionActionsButton.forceActiveFocus() }
      Column {
        id: sessionColumn
        x: Style.space(8)
        y: Style.space(8)
        width: parent.width - Style.space(16)
        spacing: Style.space(4)
        ActionButton {
          id: sessionSendAction
          width: parent.width
          enabled: view.s.historyExchanges > 0
          text: "Send to another agent…"
          tooltipText: enabled ? "" : "Nothing said yet this session"
          fontFamily: view.s.fontFamily
          foreground: view.s.foreground
          Keys.onEscapePressed: { view.sessionMenuOpen = false; sessionActionsButton.forceActiveFocus() }
          onClicked: {
            view.sessionMenuOpen = false
            view.s.openSendSheet(view.sessionSpeaker(), view.currentOf(view.sessionSpeaker()))
          }
        }
        ActionButton {
          width: parent.width
          text: "Start a new chat"
          tooltipText: "Start a new conversation; every saved chat stays here"
          fontFamily: view.s.fontFamily
          foreground: view.s.foreground
          Keys.onEscapePressed: { view.sessionMenuOpen = false; sessionActionsButton.forceActiveFocus() }
          onClicked: {
            view.sessionMenuOpen = false
            view.startNew()
          }
        }
        ActionButton {
          width: parent.width
          text: "Saving and privacy…"
          tooltipText: "What is kept, for how long, and Delete all"
          fontFamily: view.s.fontFamily
          foreground: view.s.foreground
          Keys.onEscapePressed: { view.sessionMenuOpen = false; sessionActionsButton.forceActiveFocus() }
          onClicked: {
            view.sessionMenuOpen = false
            view.settingsOpen = true
          }
        }
        Rectangle {
          width: parent.width
          height: 1
          color: Qt.rgba(view.s.foreground.r, view.s.foreground.g, view.s.foreground.b, 0.2)
        }
        DangerButton {
          enabled: view.s.historyRows.count > 0
          text: "Clear this session"
          tooltipText: enabled ? "" : "Nothing to clear yet"
          question: "Clear this session's conversation?"
          confirmText: "Clear"
          maxWidth: sessionColumn.width
          foreground: view.s.foreground
          urgent: view.s.urgent
          fontFamily: view.s.fontFamily
          onConfirmed: {
            view.sessionMenuOpen = false
            view.s.clearSession()
          }
        }
      }
    }

    // The chat actions, over the thread under their button.
    Rectangle {
      id: actionsMenu
      objectName: "chatActionsMenu"
      visible: view.menuOpen && view.savedChatOpen
      z: 20
      anchors.right: parent.right
      y: chatHead.y + actionsButton.height + Style.space(4)
      width: Math.min(parent.width, Math.max(Style.space(220), deleteButton.implicitWidth + Style.space(20)))
      height: actionsColumn.implicitHeight + Style.space(16)
      radius: Style.cornerRadius
      // The page's own background made opaque: the theme's colours can be
      // translucent, and the thread showed through the menu.
      color: view.solid
      border.width: 1
      border.color: Qt.rgba(view.s.foreground.r, view.s.foreground.g, view.s.foreground.b, 0.3)
      Keys.onEscapePressed: { view.menuOpen = false; actionsButton.forceActiveFocus() }
      Column {
        id: actionsColumn
        x: Style.space(8)
        y: Style.space(8)
        width: parent.width - Style.space(16)
        spacing: Style.space(4)
        ActionButton {
          id: renameAction
          width: parent.width
          text: "Rename"
          fontFamily: view.s.fontFamily
          foreground: view.s.foreground
          Keys.onEscapePressed: { view.menuOpen = false; actionsButton.forceActiveFocus() }
          onClicked: {
            view.menuOpen = false
            view.renaming = true
            renameField.begin(view.openTitle)
          }
        }
        ActionButton {
          width: parent.width
          text: view.chat.pinned === true ? "Unpin" : "Pin to the top"
          fontFamily: view.s.fontFamily
          foreground: view.s.foreground
          Keys.onEscapePressed: { view.menuOpen = false; actionsButton.forceActiveFocus() }
          onClicked: {
            view.menuOpen = false
            view.run(view.chat.pinned === true ? "unpin" : "pin", [view.chat.id])
          }
        }
        ActionButton {
          width: parent.width
          text: "Export as Markdown"
          tooltipText: "Write it into Documents"
          fontFamily: view.s.fontFamily
          foreground: view.s.foreground
          Keys.onEscapePressed: { view.menuOpen = false; actionsButton.forceActiveFocus() }
          onClicked: {
            view.menuOpen = false
            view.run("export", [view.chat.id])
          }
        }
        // The same as the buttons over the thread, here too: one place that
        // holds everything that can be done to this chat.
        ActionButton {
          width: parent.width
          text: "Find in this conversation"
          fontFamily: view.s.fontFamily
          foreground: view.s.foreground
          Keys.onEscapePressed: { view.menuOpen = false; actionsButton.forceActiveFocus() }
          onClicked: {
            view.menuOpen = false
            view.findOpen = true
            Qt.callLater(findField.forceActiveFocus)
          }
        }
        ActionButton {
          width: parent.width
          text: "Pass to another agent…"
          fontFamily: view.s.fontFamily
          foreground: view.s.foreground
          Keys.onEscapePressed: { view.menuOpen = false; actionsButton.forceActiveFocus() }
          onClicked: {
            view.menuOpen = false
            view.s.openSendSheet(view.lastSpeaker(), view.chat.id)
          }
        }
        ActionButton {
          width: parent.width
          text: "Add an agent to this chat"
          fontFamily: view.s.fontFamily
          foreground: view.s.foreground
          Keys.onEscapePressed: { view.menuOpen = false; actionsButton.forceActiveFocus() }
          onClicked: {
            view.menuOpen = false
            view.addOpen = true
          }
        }
        Rectangle {
          width: parent.width
          height: 1
          color: Qt.rgba(view.s.foreground.r, view.s.foreground.g, view.s.foreground.b, 0.2)
        }
        DangerButton {
          id: deleteButton
          text: "Delete chat"
          question: "Really delete this chat?"
          confirmText: "Delete"
          maxWidth: actionsColumn.width
          foreground: view.s.foreground
          urgent: view.s.urgent
          fontFamily: view.s.fontFamily
          onConfirmed: {
            view.menuOpen = false
            view.run("delete", [view.chat.id])
            view.open(view.showSession ? "session" : "")
          }
        }
      }
    }

    ListView {
      id: chatList
      property string chatId: ""
      visible: view.savedChatOpen
      anchors.top: chatHead.bottom
      anchors.topMargin: Style.spacing.md
      anchors.left: parent.left
      anchors.right: parent.right
      anchors.bottom: composer.top
      anchors.bottomMargin: Style.spacing.md
      clip: true
      spacing: 0
      model: chatModel
      boundsBehavior: Flickable.StopAtBounds
      QQC.ScrollBar.vertical: QQC.ScrollBar { policy: QQC.ScrollBar.AsNeeded }
      // At the end while you are at the end, as the session view does, so a
      // reply to something sent from here appears without scrolling.
      property bool following: true
      onMovementEnded: following = atYEnd
      onCountChanged: if (following) Qt.callLater(chatList.positionViewAtEnd)
      // The composer grows while a message waits: keep the end in sight.
      onHeightChanged: if (following) Qt.callLater(chatList.positionViewAtEnd)
      // What the chat is about and the facts of it, at the head of the
      // conversation: they scroll with it instead of standing over it.
      header: Column {
        width: chatList.width - Style.space(10)
        spacing: Style.space(3)
        bottomPadding: Style.spacing.xl
        Text {
          visible: text !== ""
          width: parent.width
          wrapMode: Text.WordWrap
          text: view.openSummary
          textFormat: Text.PlainText
          color: view.s.foreground
          font.family: view.s.fontFamily
          font.pixelSize: Style.font.caption
        }
        Text {
          width: parent.width
          wrapMode: Text.WordWrap
          text: (view.chat.backend ? view.s.programLabel(view.chat.backend) : "agent")
                + " · started " + view.whenOf(view.chat.started)
                + " · " + view.turnsOf({ count: (view.chat.exchanges || []).length })
                + (view.durationOf(view.chat) !== "" ? " · " + view.durationOf(view.chat) : "")
                + (view.openMeta.auto === true ? " · named by " + view.agentName(view.chat) : "")
                + (view.inUseByAnyone(view.chat) ? " · in use now" : "")
                // What was typed there is in the agent's own session, not here.
                + (Number(view.chat.terminal || 0) > 0
                   ? " · went on in a terminal " + view.whenOf(view.chat.terminal) : "")
          textFormat: Text.PlainText
          color: view.s.dim
          font.family: view.s.fontFamily
          font.pixelSize: Style.font.caption
        }
      }
      // Find in conversation hides what does not match; a wrapper rather
      // than the item, so a hidden exchange takes no room.
      delegate: Item {
        id: exchangeRow
        required property real at
        required property string speakerId
        required property string speakerLabel
        required property string kind
        required property string passedFrom
        required property string asked
        required property string askedLabel
        required property string transcript
        required property string reply
        required property string thought
        required property string failed
        required property bool stopped
        readonly property string speaker: speakerId || view.ownerId
        readonly property bool shown: view.matchesFind(transcript + " " + reply)
        width: ListView.view ? ListView.view.width - Style.space(10) : 0
        height: shown ? exchange.implicitHeight + Style.spacing.xl : 0
        visible: shown
        ExchangeItem {
          id: exchange
          width: parent.width
          when: view.whenOf(exchangeRow.at)
          who: view.exchangeSpeaker(exchangeRow.speakerId, exchangeRow.speakerLabel, exchangeRow.kind, exchangeRow.passedFrom)
          tint: view.s.agentTint(exchangeRow.speaker)
          // A question one agent asked another (Phase 16): folded to one line.
          aside: exchangeRow.kind === "aside"
                 ? view.exchangeSpeaker(exchangeRow.speakerId, exchangeRow.speakerLabel, "", "") + " asked "
                   + (exchangeRow.askedLabel || view.currentAgentName(exchangeRow.asked) || exchangeRow.asked || "another agent")
                 : ""
          askedName: exchangeRow.askedLabel || view.currentAgentName(exchangeRow.asked) || exchangeRow.asked
          askedTint: view.s.agentTint(exchangeRow.asked)
          heard: exchangeRow.transcript
          answer: exchangeRow.reply
          thinking: exchangeRow.thought
          failure: exchangeRow.failed
          wasStopped: exchangeRow.stopped
          foreground: view.s.foreground
          background: view.s.background
          accent: view.s.accent
          urgent: view.s.urgent
          fontFamily: view.s.fontFamily
        }
      }
    }
    Text {
      visible: view.savedChatOpen && view.find !== "" && view.findHits === 0
      anchors.centerIn: chatList
      width: Math.min(parent.width, Style.space(380))
      horizontalAlignment: Text.AlignHCenter
      wrapMode: Text.WordWrap
      text: "Nothing in this conversation matches “" + view.find + "”. "
            + "To look through every chat, use Search all chats."
      textFormat: Text.PlainText
      color: view.s.dim
      font.family: view.s.fontFamily
      font.pixelSize: Style.font.body
    }

    // --- the composer (UI plan) -------------------------------------------
    // At the foot of whatever is open: a saved chat, this session or a new
    // chat. Who it goes to is in sight before Send.
    Column {
      id: composer
      objectName: "composer"
      visible: view.sessionOpen || view.savedChatOpen || view.newOpen
      anchors.left: parent.left
      anchors.right: parent.right
      anchors.bottom: parent.bottom
      spacing: Style.space(6)

      // What was just sent, until its reply is in the thread.
      Rectangle {
        objectName: "pendingMessage"
        visible: view.pendingText !== ""
        width: parent.width
        height: pendingColumn.implicitHeight + Style.space(12)
        radius: Style.cornerRadius
        color: Qt.rgba(view.s.foreground.r, view.s.foreground.g, view.s.foreground.b, 0.06)
        Column {
          id: pendingColumn
          x: Style.space(10)
          y: Style.space(6)
          width: parent.width - Style.space(20)
          Text {
            width: parent.width
            text: "You → " + (view.currentAgentName(view.pendingTo) || "the agent")
                  + (view.sendState === "sending" ? " · sending…" : " · waiting for the reply")
            color: view.s.dim
            font.family: view.s.fontFamily
            font.pixelSize: Style.font.caption
          }
          Text {
            width: parent.width
            wrapMode: Text.WordWrap
            maximumLineCount: 3
            elide: Text.ElideRight
            text: view.pendingText
            textFormat: Text.PlainText
            color: view.s.foreground
            font.family: view.s.fontFamily
            font.pixelSize: Style.font.body
          }
        }
      }

      Text {
        objectName: "sendNote"
        visible: text !== ""
        width: parent.width
        wrapMode: Text.WordWrap
        text: view.sendBlocked !== "" ? view.sendBlocked
              : view.sendState === "sent" ? "" : view.sendNote
        textFormat: Text.PlainText
        color: view.sendState === "failed" || view.sendBlocked !== "" ? view.s.urgent : view.s.dim
        font.family: view.s.fontFamily
        font.pixelSize: Style.font.caption
      }

      Rectangle {
        width: parent.width
        height: composerRow.height + Style.space(12)
        radius: Style.cornerRadius
        color: "transparent"
        border.width: 1
        border.color: Qt.rgba(view.s.foreground.r, view.s.foreground.g, view.s.foreground.b, 0.3)
        Flow {
          id: composerRow
          x: Style.space(6)
          y: Style.space(6)
          width: parent.width - Style.space(12)
          spacing: Style.space(6)
          readonly property bool stacked: width < Style.space(420)

          CompactSelector {
            id: toPicker
            // Alone on its line when narrow: a Flow puts the field after it.
            width: composerRow.stacked ? composerRow.width : implicitWidth
            objectName: "composerTo"
            label: "To"
            accessibleName: "Send to"
            value: view.to
            options: view.recipients
            holdMs: 0
            disabledReason: view.recipients.length === 0 ? view.sendBlocked : ""
            foreground: view.s.foreground
            accent: view.s.accent
            fontFamily: view.s.fontFamily
            onCommitted: function(v) { view.to = v }
          }
          TextField {
            id: composerField
            objectName: "composerField"
            // Narrow: the picker on its own line, the field and Send under it.
            width: composerRow.width - sendButton.width - composerRow.spacing
                   - (composerRow.stacked ? 0 : toPicker.width + composerRow.spacing)
            placeholderText: "Message " + view.toName
            foreground: view.s.foreground
            font.family: view.s.fontFamily
            Accessible.name: "Message to " + view.toName
            onAccepted: view.send()
            // Inside the field, as renameField's: qmllint cannot see `text`.
            function draft() { return text }
            function setDraft(t) { text = t }
            function focusDraft() { forceActiveFocus() }
          }
          ActionButton {
            id: sendButton
            objectName: "sendMessage"
            text: view.sendState === "sending" ? "Sending…" : "Send"
            accessibleName: "Send to " + view.toName
            bordered: true
            enabled: view.sendBlocked === "" && view.sendState !== "sending"
            tooltipText: view.sendBlocked
            fontFamily: view.s.fontFamily
            foreground: enabled ? view.s.foreground : view.s.dim
            onClicked: view.send()
          }
        }
      }
    }
  }
}
