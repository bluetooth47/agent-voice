import QtQuick
import Quickshell.Io
import qs.Commons
import qs.Commons as Commons
import qs.Ui
import ".."
import "../ui"

// Application Agents (G1 items 2, 3, 6, 7, 8, 11, 17, 24, 25, 27; node E5).
//
// One card per manifest in ~/.config/agentvoice/app-agents/: its job, what it
// asks for against what was approved, the backend support table, and why one
// is refused. This is the one home of `appAgentApprovals` and the only place
// anything is approved: Approve writes the entry from the card as it was
// drawn (its fingerprint included, never one read again at the click), by
// writeApprovals() and nowhere else. The list is what `agentvoice app list
// --json` reports; the files are never read here. Revoke and Remove are
// `agentvoice app revoke` (Remove: `agentvoice app remove`, which also moves the folder to the trash).
//
// Everything a manifest says is untrusted text: plain text only, never an
// instruction, never argv. The one thing the page puts in argv is an id, and
// only after it matches the agent id pattern.
Column {
  id: page

  required property var s

  spacing: Style.space(16)

  // --- what is saved -------------------------------------------------------------
  readonly property var approvals: {
    var v = page.s.setting("appAgentApprovals", [])
    return Array.isArray(v) ? v : []
  }
  function entryOf(id) {
    for (var i = 0; i < page.approvals.length; i++)
      if (page.approvals[i] && typeof page.approvals[i] === "object" && page.approvals[i].id === id) return page.approvals[i]
    return null
  }
  // runtime.listen_choice: a missing key is on, anything but true is off.
  function listenOf(id) {
    var e = entryOf(id)
    return e === null || e.listen === undefined || e.listen === true
  }
  // A list from a model row is not always a real Array (Qt hands a nested
  // JSON array through a Repeater as a list-like), so ask by shape.
  function isList(v) { return v !== null && typeof v === "object" && typeof v.length === "number" && typeof v !== "string" }
  function list(v) { return Array.isArray(v) ? v : (isList(v) ? Array.prototype.slice.call(v) : []) }
  function validId(v) { return typeof v === "string" && /^[a-z0-9][a-z0-9-]{0,47}$/.test(v) }

  // --- how much the list may hold -----------------------------------------------------
  // `agentvoice app revoke` writes the list through `omarchy bar set`, which
  // takes the value as one argument of at most 120 KiB (runtime.BAR_SET_MAX),
  // measured as compact UTF-8 JSON. A list past that could never have an
  // approval taken out of it again. The page stops 8 KiB short, so a
  // difference between JavaScript's JSON and Python's cannot push it over.
  readonly property int capBytes: 112 * 1024
  function byteLength(text) {
    var n = 0
    for (var i = 0; i < text.length; i++) {
      var c = text.charCodeAt(i)
      if (c < 0x80) n += 1
      else if (c < 0x800) n += 2
      else if (c >= 0xd800 && c < 0xdc00) { n += 4; i++ }
      else n += 3
    }
    return n
  }
  function listBytes(list) { return byteLength(JSON.stringify(list)) }
  // "" when `list` may be written, else why not. A write that makes the
  // list longer than it is now must stay within the cap (an approval, but
  // also a longer model name or a switch turned the long way); one that
  // does not grow it, a revoke included, is always allowed.
  function capRefusal(list) {
    var size = listBytes(list)
    if (size <= page.capBytes) return ""
    return "That would make the saved approvals " + Math.ceil(size / 1024) + " KiB, more than the " +
           (page.capBytes / 1024) + " KiB that can be written back when one is revoked. Revoke an approval " +
           "you no longer need, then try again."
  }
  function growthRefusal(list) {
    return listBytes(list) <= listBytes(page.approvals) ? "" : capRefusal(list)
  }

  // --- the one write -----------------------------------------------------------------
  // Approve, the listening switch, the model and the level all end here: the
  // whole list, through the same s.put the other switches use. One rule for
  // every write, so a stale copy of the list can never bring back what was
  // revoked:
  //  - there must be a good, current listing (reportOk);
  //  - the list written holds only the entries whose id the latest listing
  //    shows as approved or changed, plus the entry being approved right now
  //    (the card's own agent, which approveRefusal has checked), and
  //    everything else is dropped;
  //  - after any revoke or remove, whatever its exit (a revoke can have worked
  //    and the move after it failed), nothing is written until a listing
  //    taken after it and a reload of the settings both show the result;
  //  - a list that grows past the cap is refused, and so is one past what
  //    `omarchy bar set` can take, even to shrink it.
  // runtime.BAR_SET_MAX
  readonly property int hardBytes: 120 * 1024
  property var attempts: []         // [{ id, serial }]: a revoke or remove ended when `serial` listings had been read
  property int listingSerial: 0
  property string writeNote: ""
  function rowOf(id) { return page.rows.filter(function(r) { return r.id === id })[0] || null }
  function shownApproved(id) {
    var r = page.rowOf(id)
    return r !== null && (r.state === "approved" || r.state === "changed")
  }
  // The ids a revoke or remove was tried on that the page cannot yet vouch for: no good
  // listing started after it (two have arrived since, the first may have been
  // under way), or the settings it holds disagree with that listing.
  // `reloads` counts the times the settings were read again (the store's own
  // change signal); an attempt waits for one after it.
  property int reloads: 0
  // The saved entry is what the listing shows for it: the same fingerprint and
  // the same level, listening switch and model choice the listing reports as granted.
  function entryMatches(e, r) {
    if (!r.granted || typeof r.granted !== "object") return false
    var asked = r.asks && typeof r.asks.level === "string" ? r.asks.level : "ask"
    if (e.fingerprint !== r.approvedFingerprint) return false
    if (r.granted.level !== page.grantedLevel(e, asked)) return false
    if (r.granted.listen !== (e.listen !== false)) return false
    if (typeof e.model === "string" && e.model !== "" && r.granted.model !== e.model) return false
    return true
  }
  function pendingRevokes() {
    return page.attempts.filter(function(at) {
      if (page.listingSerial < at.serial + 2 || page.reloads <= at.reload) return true
      var e = page.entryOf(at.id)
      if (!page.shownApproved(at.id)) return e !== null
      return e === null || !page.entryMatches(e, page.rowOf(at.id))
    }).map(function(at) { return at.id })
  }
  function liveList(list, keepId) {
    return list.filter(function(e) {
      if (!e || typeof e !== "object" || typeof e.id !== "string") return false
      return e.id === keepId || page.shownApproved(e.id)
    })
  }
  function writeRefusal(list, target) {
    if (!page.reportOk) return "The list of application agents could not be read just now, so nothing is written."
    if (page.job !== null) return "A revoke is running; try again when it has finished."
    var pending = pendingRevokes()
    if (pending.length > 0)
      return "Waiting to see the result of the revoke or remove of " + pending.join(", ") + "; try again in a moment."
    if (target !== undefined && !list.some(function(e) { return e.id === target }))
      return "That agent is not shown as approved right now, so nothing is written."
    if (listBytes(list) > page.hardBytes)
      return "The saved approvals are longer than " + (page.hardBytes / 1024) + " KiB, which can be written back; " +
             "the list was edited by hand past what can be written. Fix it in the settings file."
    return growthRefusal(list)
  }
  function writeApprovals(list, keepId, target) {
    var live = liveList(list, keepId)
    var why = writeRefusal(live, target)
    page.writeNote = why
    if (why !== "") return false
    page.s.put("appAgentApprovals", live)
    return true
  }

  function plain(v) { return typeof v === "string" ? v : "" }
  readonly property var levels: ["ask", "edits", "trusted"]
  // The levels the person may give an agent that asks for `asked`: that one
  // or a lower one (G1 item 2).
  function levelsUpTo(asked) {
    var i = page.levels.indexOf(asked)
    return i < 0 ? ["ask"] : page.levels.slice(0, i + 1)
  }
  function levelLabel(v) {
    return v === "ask" ? "ask first" : v === "edits" ? "edits" : v === "trusted" ? "trusted" : "unknown"
  }
  function grantedLevel(old, asked) {
    return old && page.levelsUpTo(asked).indexOf(old.level) >= 0 ? old.level : asked
  }
  // The approvals entry for the agent `a` exactly as the card drew it (G1
  // item 2): the fingerprint, the manifest, its per-file parts and the pins
  // of the tools it names are all the report's, which the card showed;
  // nothing here reads the files, the settings or the clock for them. The
  // person's earlier choices (listening, program, model, effort, a level not
  // above what it now asks) and the time of the first approval carry over.
  // On Claude Code, approving also accepts the sentence the card shows of
  // what the program reads beside the approved files (G1 item 26 part 4): its
  // digest, as the report gave it, goes into the entry as `alsoLoads`.
  function approvalEntry(a, old, at) {
    old = old || {}
    var asked = a.manifest && typeof a.manifest.level === "string" ? a.manifest.level : "ask"
    var also = page.alsoLoadsOf(a)
    return { id: a.id, fingerprint: a.fingerprint,
             parts: a.parts,
             approved: a.manifest,
             detected: a.detected,
             level: grantedLevel(old, asked),
             listen: old.listen === undefined || old.listen === true,
             program: plain(old.program), model: plain(old.model), effort: plain(old.effort),
             alsoLoads: also !== null ? also.digest : "",
             at: typeof old.at === "string" && old.at !== "" ? old.at : at }
  }
  // What the report says Claude Code also reads for the agent `a`: { sentence,
  // digest, accepted }, or null when it does not run on Claude Code or the
  // report's part is not one this page can read (then nothing is accepted).
  function alsoLoadsOf(a) {
    var v = a ? a.alsoLoads : null
    if (!v || typeof v !== "object" || typeof v.sentence !== "string" || v.sentence === "") return null
    if (typeof v.digest !== "string" || !/^[0-9a-f]{32}$/.test(v.digest)) return null
    return { sentence: v.sentence, digest: v.digest, accepted: v.accepted === true }
  }
  // An approved agent switched to Claude Code, or whose sentence changed
  // since: accepting writes the digest the card showed into its entry.
  function acceptAlsoLoads(a) {
    var also = page.alsoLoadsOf(a)
    if (also === null || also.accepted || !validId(a.id) || a.state !== "approved") return
    setEntry(a.id, "alsoLoads", also.digest)
  }
  function nowText() { return new Date().toISOString().replace(/\.\d+Z$/, "Z") }
  function withEntry(list, entry) {
    var out = [], placed = false
    for (var i = 0; i < list.length; i++) {
      if (list[i] && typeof list[i] === "object" && list[i].id === entry.id) {
        if (!placed) out.push(entry)
        placed = true
      } else out.push(list[i])
    }
    if (!placed) out.push(entry)
    return out
  }
  // "" when the card's agent can be approved now, else why not: a sentence
  // for the card.
  function approveRefusal(a) {
    if (a.state !== "unapproved" && a.state !== "changed") return ""
    if (!page.reportOk) return page.pollWhy !== "" ? "The list of application agents could not be read just now (" + page.pollWhy + "), so nothing can be approved."
                                                   : "The application agents could not be read, so nothing can be approved."
    if (!/^[0-9a-f]{32}$/.test(String(a.fingerprint || ""))) return a.why || "It has no fingerprint, so it cannot be approved."
    if (!a.manifest || typeof a.manifest !== "object" || !a.parts || typeof a.parts !== "object" || !a.detected || typeof a.detected !== "object")
      return "The report did not carry its manifest, so what you would approve cannot be written down. Update Agent Voice."
    return writeRefusal(liveList(withEntry(page.approvals, approvalEntry(a, entryOf(a.id), nowText())), a.id), a.id)
  }
  function approve(a) {
    if (!validId(a.id) || (a.state !== "unapproved" && a.state !== "changed") || approveRefusal(a) !== "") return
    writeApprovals(withEntry(page.approvals, approvalEntry(a, entryOf(a.id), nowText())), a.id, a.id)
  }
  function setEntry(id, key, value) {
    var e = entryOf(id)
    if (e === null) return
    var copy = Object.assign({}, e)
    copy[key] = value
    writeApprovals(withEntry(page.approvals, copy), undefined, id)
  }
  function setListen(id, on) { setEntry(id, "listen", on === true) }
  // The level the person grants: what it asks, or lower.
  function setLevel(id, asked, value) {
    if (page.levelsUpTo(asked).indexOf(value) < 0) return
    setEntry(id, "level", value)
  }
  // The person's own choice: empty means the manifest's suggestion.
  function setChoice(id, key, value) {
    var v = String(value || "").trim()
    if (key === "program" && v !== "" && !/^[a-z][a-z0-9-]{0,31}$/.test(v)) return
    if (key === "model" && v !== "" && !/^[A-Za-z0-9][A-Za-z0-9._:\/@\[\]-]{0,127}$/.test(v)) return
    if (key === "effort" && v !== "" && page.efforts.indexOf(v) < 0) return
    setEntry(id, key, v)
  }
  readonly property var efforts: ["low", "medium", "high", "xhigh", "max"]

  // --- the report: `agentvoice app list --json` ---------------------------------------
  property var report: null
  // Why the last poll gave nothing usable ("" when it did). A failed poll
  // leaves the last good rows on screen to read, but nothing is approvable
  // from them.
  property string pollWhy: ""
  readonly property bool reportOk: report !== null && report.readable === true && pollWhy === ""
  readonly property var rows: report && Array.isArray(report.agents) ? report.agents.filter(function(r) { return r && validId(r.id) }) : []
  readonly property var refusedFolders: report && Array.isArray(report.refused) ? report.refused : []
  readonly property string folder: report && typeof report.folder === "string" ? report.folder : ""
  // An approval whose manifest folder has gone: revoked from here too.
  readonly property var orphans: page.approvals.filter(function(e) {
    if (!e || typeof e !== "object" || !validId(e.id)) return false
    return page.report !== null && !page.rows.some(function(r) { return r.id === e.id })
  })
  function refresh() { if (!lister.running) lister.running = true }
  // What one poll printed: the report, or why it is not one.
  function takeListing(text) {
    var d = null
    try { d = JSON.parse(String(text).trim().split("\n").pop()) } catch (e) { d = null }
    if (d && typeof d === "object" && Array.isArray(d.agents) && Array.isArray(d.refused)) {
      page.report = d
      page.pollWhy = ""
      page.listingSerial = page.listingSerial + 1
    } else {
      page.pollWhy = String(text).trim() === "" ? "agentvoice gave no answer" : "agentvoice gave an answer this page cannot read"
      if (page.report === null) page.report = { readable: false, why: page.pollWhy, agents: [], refused: [] }
    }
  }
  Process {
    id: lister
    property string out: ""
    command: ["agentvoice", "app", "list", "--json"]
    stdout: StdioCollector { onStreamFinished: lister.out = text }
    onRunningChanged: {
      if (running) return
      var text = lister.out
      lister.out = ""
      page.takeListing(text)
    }
  }
  Timer {
    interval: 5000
    repeat: true
    running: page.visible
    triggeredOnStart: true
    onTriggered: page.refresh()
  }
  // After a save lands (an approval, a link), read it again.
  Timer { id: soon; interval: 400; onTriggered: page.refresh() }
  Connections {
    target: page.s.store
    function onSaved(key) { if (key === "appAgentApprovals" || key === "crewLinks") soon.restart() }
    function onCfgChanged() { page.reloads = page.reloads + 1 }
  }

  // --- revoke and remove ----------------------------------------------------------------
  // `agentvoice app revoke ID` drops the approval and every Crew map link to
  // or from the agent; `agentvoice app remove ID` does that and then moves
  // the folder to app-agents/.trash/ (the daemon does both under one lock,
  // and refuses links and a revoke that did not work). The page runs one
  // of the two with an id that has matched the agent id pattern, nothing else.
  property var job: null           // { id, remove }
  property var notes: ({})         // id -> what the last Revoke or Remove said
  function say(id, text) {
    var n = Object.assign({}, page.notes)
    n[id] = text
    page.notes = n
  }
  function revokeAgent(id) { runRevoke(id, false) }
  function removeAgent(id) { runRevoke(id, true) }
  function runRevoke(id, thenRemove) {
    if (!validId(id) || revoker.running) return
    page.say(id, "")
    page.job = { id: id, remove: thenRemove }
    revoker.said = ""
    revoker.errText = ""
    revoker.launched = false
    revoker.command = thenRemove ? ["agentvoice", "app", "remove", id] : ["agentvoice", "app", "revoke", id]
    revoker.running = true
  }
  function revokeDone(code) {
    var j = page.job
    if (j === null) return
    page.job = null
    // Whatever the exit: a revoke may have worked and the move after it not.
    // Nothing is written from what this page holds until it has seen the result.
    if (revoker.launched) page.attempts = page.attempts.filter(function(at) { return at.id !== j.id }).concat([{ id: j.id, serial: page.listingSerial, reload: page.reloads }])
    // Revoked, and something after it was not done: both are said, and kept
    // at the top, because the card may go with the agent.
    if (revoker.launched && revoker.said !== "" && revoker.errText !== "") {
      page.say(j.id, "")
      var before = page.s.folders.appWarning
      page.s.folders.appWarning = (before !== "" ? before + "\n" : "") + (j.remove && code !== 0 ? "Not removed: " : "") +
                                  revoker.said + ". " + revoker.errText
      if (page.s.pageScroll) page.s.pageScroll.contentY = 0
    } else if (code !== 0 || !revoker.launched) {
      page.say(j.id, "Not " + (j.remove ? "removed" : "revoked") + ": " + (revoker.errText || "the agentvoice command could not be run") + ".")
    } else {
      page.say(j.id, revoker.said || (j.remove ? "Removed." : "Revoked."))
    }
    page.refresh()
  }
  Process {
    id: revoker
    property string said: ""
    property string errText: ""
    property bool launched: false
    onStarted: launched = true
    onExited: function(code) { Qt.callLater(function() { page.revokeDone(code) }) }
    // One that never started emits no exit.
    onRunningChanged: if (!running && !launched) page.revokeDone(-1)
    stdout: StdioCollector { onStreamFinished: revoker.said = String(text).trim().split("\n").pop() }
    stderr: StdioCollector { onStreamFinished: revoker.errText = String(text).trim().split("\n").map(function(l) { return l.replace(/^agentvoice: /, "") }).join(". ").slice(0, 1500) }
  }

  // --- who is linked, in words -------------------------------------------------------------
  function who(id) {
    if (id === "main") return page.s.mainLabel
    for (var i = 0; i < page.s.voiceAgents.length; i++)
      if (page.s.agentId(page.s.voiceAgents[i]) === id) return page.s.agentLabel(page.s.voiceAgents[i])
    return id
  }
  function linkedWords(a) {
    var links = list(a.links)
    return links.map(function(l) {
      return page.who(l.from) + " (" + (isList(l.allow) ? list(l.allow).join(", ") : "") + (l.askFirst ? "; asks you first" : "") + ")"
    }).join(" · ")
  }

  // --- the wake phrases listened for (G1 item 25) ----------------------------------------------
  // Every phrase the wake engine listens for: the main agent's, each voice
  // agent's that is on and listened for, each approved application agent's
  // that is listened for.
  function phraseList() {
    var out = []
    var main = String(page.s.activePhrase || "").trim()
    if (main !== "") out.push({ phrase: main, who: page.s.mainLabel })
    for (var i = 0; i < page.s.voiceAgents.length; i++) {
      var e = page.s.voiceAgents[i]
      var wake = String(e.name || "").trim()
      if (wake === "" || e.enabled === false || (e.listen !== undefined && e.listen !== true)) continue
      out.push({ phrase: wake, who: page.s.agentLabel(e) })
    }
    for (var j = 0; j < page.rows.length; j++) {
      var r = page.rows[j]
      if (r.state !== "approved" || !listenOf(r.id)) continue
      var w = String(r.wakePhrase || "").trim()
      if (w !== "") out.push({ phrase: w, who: r.name || r.id })
    }
    return out
  }
  function words(p) { return String(p).toLowerCase().replace(/[^a-z' ]/g, " ").split(/\s+/).filter(function(w) { return w !== "" }) }
  function editDistance(a, b) {
    var prev = [], cur = []
    for (var j = 0; j <= b.length; j++) prev.push(j)
    for (var i = 1; i <= a.length; i++) {
      cur = [i]
      for (var k = 1; k <= b.length; k++)
        cur.push(Math.min(prev[k] + 1, cur[k - 1] + 1, prev[k - 1] + (a[i - 1] === b[k - 1] ? 0 : 1)))
      prev = cur
    }
    return prev[b.length]
  }
  // Two phrases that sound alike: one is the other with words added, or the
  // same words in another order, or their letters (spaces dropped) are within
  // an edit distance of 2.
  function soundAlike(p, q) {
    var a = words(p), b = words(q)
    if (a.length === 0 || b.length === 0) return false
    function within(small, big) { return small.every(function(w) { return big.indexOf(w) >= 0 }) }
    if (a.length <= b.length ? within(a, b) : within(b, a)) return true
    if (a.slice().sort().join(" ") === b.slice().sort().join(" ")) return true
    return editDistance(a.join(""), b.join("")) <= 2
  }
  function alikePairs(list) {
    var out = []
    for (var i = 0; i < list.length; i++)
      for (var j = i + 1; j < list.length; j++)
        if (soundAlike(list[i].phrase, list[j].phrase)) out.push([list[i], list[j]])
    return out
  }
  readonly property var phrases: phraseList()
  readonly property var alikes: alikePairs(phrases)
  readonly property int manyPhrases: 10

  // --- the measured check (G1 amendment 4) -----------------------------------------------------
  // On demand only, never on draw: `agentvoice app wake-check --json` scores
  // the phrases listened for on stored clips of ordinary talk, through the
  // wake engine's first stage. Its answer is kept for exactly the list of
  // phrases it was asked about, and is not shown once that list changes.
  property var wakeResult: null
  property string wakeKey: ""
  property bool wakeRunning: false
  property string wakeProgress: ""
  readonly property string phraseKey: JSON.stringify(phrases.map(function(p) { return p.phrase }))
  readonly property var wakeShown: wakeResult !== null && wakeKey === phraseKey ? wakeResult : null
  function runWakeCheck() {
    if (waker.running) return
    waker.asked = page.phraseKey
    waker.out = ""
    page.wakeProgress = ""
    page.wakeRunning = true
    waker.running = true
  }
  function takeWake(text) {
    var d = null
    try { d = JSON.parse(String(text).trim().split("\n").pop()) } catch (e) { d = null }
    if (!(d && typeof d === "object" && typeof d.ok === "boolean" && Array.isArray(d.phrases)))
      d = { ok: false, why: "the check gave no answer", caveat: "", rule: "", phrases: [] }
    page.wakeResult = d
    page.wakeKey = waker.asked
    page.wakeRunning = false
  }
  // What to tell the person: the phrases that alone woke a large share of
  // the clips of ordinary talk.
  // How many of the listened-for phrases other than the main one could be measured.
  function measuredOthers(d) {
    var n = 0, list = d && d.ok ? page.list(d.phrases) : []
    for (var i = 0; i < list.length; i++) if (list[i].heard) n++
    return n
  }
  function wakeFindings(d) {
    var out = []
    var list = d && d.ok ? page.list(d.phrases) : []
    for (var i = 0; i < list.length; i++)
      if (list[i].large) out.push(list[i])
    return out
  }
  Process {
    id: waker
    property string out: ""
    property string asked: ""
    command: ["agentvoice", "app", "wake-check", "--json"]
    stdout: StdioCollector { onStreamFinished: waker.out = text }
    stderr: StdioCollector { onStreamFinished: page.wakeProgress = String(text).trim().split("\n").pop().slice(0, 160) }
    onRunningChanged: if (!running) Qt.callLater(function() { page.takeWake(waker.out) })
  }

  PageHeader {
    width: parent.width
    title: "Application Agents"
    subtitle: "Single-job agents, each with a folder of its own. Approve what each asks for here, then link it on the Crew map."
    foreground: page.s.foreground
    fontFamily: page.s.fontFamily
  }

  Text {
    width: parent.width
    wrapMode: Text.WrapAnywhere
    textFormat: Text.PlainText
    text: "Folder: " + (page.folder !== "" ? page.folder : "~/.config/agentvoice/app-agents")
    color: page.s.dim
    font.family: page.s.fontFamily
    font.pixelSize: Style.font.caption
  }

  KeptNotice {
    objectName: "revokeWarning"
    words: page.s.folders.appWarning
    foreground: page.s.foreground
    tint: page.s.urgent
    fontFamily: page.s.fontFamily
    onSeen: page.s.folders.appWarning = ""
  }

  // --- the tab as a whole: what is approved, and the wake phrases -------------------------------
  Card {
    objectName: "appAgentApprovals"
    width: parent.width
    title: "Approvals"
    subtitle: page.report === null ? "Reading the application agents…"
              : page.rows.length === 0 ? "None yet."
              : page.rows.filter(function(r) { return r.state === "approved" }).length + " of " + page.rows.length +
                " approved. Approving is only ever done here; an edited manifest waits for you again."
    foreground: page.s.foreground
    fontFamily: page.s.fontFamily

    Text {
      width: parent.width
      visible: !page.reportOk && page.report !== null
      wrapMode: Text.WordWrap
      textFormat: Text.PlainText
      text: "They could not be read: " + (page.report && page.report.why ? String(page.report.why).slice(0, 300) : "unknown") + ". Nothing can be approved until they can."
      color: page.s.urgent
      font.family: page.s.fontFamily
      font.pixelSize: Style.font.caption
    }
    Text {
      width: parent.width
      visible: page.report !== null && page.reportOk && page.rows.length === 0 && page.refusedFolders.length === 0
      wrapMode: Text.WordWrap
      textFormat: Text.PlainText
      text: "Make one from the recipe (docs/app-agents/recipe.md): a folder holding manifest.json and its instructions, saved in " +
            (page.folder !== "" ? page.folder : "the folder above") + ". It appears here to be approved."
      color: page.s.dim
      font.family: page.s.fontFamily
      font.pixelSize: Style.font.caption
    }
    Text {
      width: parent.width
      visible: page.listBytes(page.approvals) > page.capBytes * 0.75
      wrapMode: Text.WordWrap
      textFormat: Text.PlainText
      text: "The saved approvals are " + Math.ceil(page.listBytes(page.approvals) / 1024) + " KiB of the " + (page.capBytes / 1024) + " KiB that can be kept. Revoke the ones you no longer need."
      color: page.s.dim
      font.family: page.s.fontFamily
      font.pixelSize: Style.font.caption
    }

    Text {
      width: parent.width
      visible: page.writeNote !== ""
      wrapMode: Text.WordWrap
      textFormat: Text.PlainText
      text: page.writeNote
      color: page.s.urgent
      font.family: page.s.fontFamily
      font.pixelSize: Style.font.caption
    }
    // The wake phrases: shown only while there is something to say, and
    // gone with its cause (a derived list, not a remembered flag).
    Column {
      id: crowd
      objectName: "wakeWarnings"
      width: parent.width
      spacing: Style.space(4)
      visible: page.alikes.length > 0 || page.phrases.length > page.manyPhrases
      Repeater {
        model: page.alikes
        delegate: Text {
          required property var modelData
          width: crowd.width
          wrapMode: Text.WordWrap
          textFormat: Text.PlainText
          text: "⚠  “" + modelData[0].phrase + "” (" + modelData[0].who + ") and “" + modelData[1].phrase + "” (" + modelData[1].who +
                ") sound alike, so saying one can wake the other. Change one, or stop listening for one."
          color: page.s.urgent
          font.family: page.s.fontFamily
          font.pixelSize: Style.font.caption
        }
      }
      Text {
        width: crowd.width
        visible: page.phrases.length > page.manyPhrases
        wrapMode: Text.WordWrap
        textFormat: Text.PlainText
        text: "You're listening for " + page.phrases.length + " wake phrases; more phrases mean more false wakes. Stop listening for the agents you only reach by typing or through other agents."
        color: page.s.dim
        font.family: page.s.fontFamily
        font.pixelSize: Style.font.caption
      }
    }

    // Which phrase is the problem: measured, on demand.
    Column {
      id: measured
      objectName: "wakeCheck"
      width: parent.width
      spacing: Style.space(4)
      ActionButton {
        objectName: "wakeCheckButton"
        text: page.wakeRunning ? "Checking the wake phrases…" : "Check the wake phrases"
        bordered: true
        enabled: !page.wakeRunning
        opacity: enabled ? 1 : 0.5
        tooltipText: "Tries each phrase you listen for on recorded-style speech of ordinary talk and says which ones wake by mistake. Takes a few seconds, and a few minutes the first time."
        foreground: page.s.foreground
        accent: page.s.accent
        fontFamily: page.s.fontFamily
        onClicked: page.runWakeCheck()
      }
      Text {
        width: parent.width
        visible: page.wakeRunning
        wrapMode: Text.WordWrap
        textFormat: Text.PlainText
        text: page.wakeProgress !== "" ? page.wakeProgress : "Running…"
        color: page.s.dim
        font.family: page.s.fontFamily
        font.pixelSize: Style.font.caption
      }
      Text {
        width: parent.width
        visible: page.wakeShown !== null && !page.wakeShown.ok
        wrapMode: Text.WordWrap
        textFormat: Text.PlainText
        text: page.wakeShown !== null ? "The check could not run: " + String(page.wakeShown.why).slice(0, 300) : ""
        color: page.s.urgent
        font.family: page.s.fontFamily
        font.pixelSize: Style.font.caption
      }
      Repeater {
        model: page.wakeFindings(page.wakeShown)
        delegate: Text {
          required property var modelData
          width: measured.width
          wrapMode: Text.WordWrap
          textFormat: Text.PlainText
          text: "\u26a0  “" + modelData.phrase + "” (" + modelData.who + ") woke " + modelData.fired + " of " + page.wakeShown.negatives +
                " clips of ordinary talk, " + modelData.alone + " of them with no other phrase you listen for waking (" +
                Math.round(modelData.share * 100) + "% of all the false wakes). Change it, or stop listening for it."
          color: page.s.urgent
          font.family: page.s.fontFamily
          font.pixelSize: Style.font.caption
        }
      }
      Text {
        width: parent.width
        visible: page.wakeShown !== null && page.wakeShown.ok && page.measuredOthers(page.wakeShown) > 0 && page.wakeFindings(page.wakeShown).length === 0
        wrapMode: Text.WordWrap
        textFormat: Text.PlainText
        text: "None of the other phrases you listen for woke a large share of the false wakes on its own."
        color: page.s.foreground
        font.family: page.s.fontFamily
        font.pixelSize: Style.font.caption
      }
      Text {
        width: parent.width
        visible: page.wakeShown !== null && page.wakeShown.ok && page.list(page.wakeShown.phrases).some(function(p) { return !p.heard })
        wrapMode: Text.WordWrap
        textFormat: Text.PlainText
        text: page.wakeShown !== null && page.wakeShown.ok ? "Not heard at all by the wake engine: " +
              page.list(page.wakeShown.phrases).filter(function(p) { return !p.heard }).map(function(p) { return "“" + p.phrase + "” (" + p.why + ")" }).join("; ") : ""
        color: page.s.dim
        font.family: page.s.fontFamily
        font.pixelSize: Style.font.caption
      }
      Text {
        width: parent.width
        visible: page.wakeShown !== null && page.wakeShown.ok
        wrapMode: Text.WordWrap
        textFormat: Text.PlainText
        text: page.wakeShown !== null ? String(page.wakeShown.rule) + " " + String(page.wakeShown.caveat) : ""
        color: page.s.dim
        font.family: page.s.fontFamily
        font.pixelSize: Style.font.caption
      }
    }
  }

  // --- one card per manifest --------------------------------------------------------------------
  Repeater {
    model: page.rows
    delegate: AgentCard {
      required property var modelData
      a: modelData
      width: page.width
    }
  }

  // --- what cannot be a card -----------------------------------------------------------------------
  Card {
    visible: page.refusedFolders.length > 0
    width: parent.width
    title: "Folders it cannot use"
    subtitle: "Not an agent id, so they cannot be approved or removed here."
    foreground: page.s.foreground
    fontFamily: page.s.fontFamily
    Repeater {
      model: page.refusedFolders
      delegate: Text {
        required property var modelData
        width: parent ? parent.width : 0
        wrapMode: Text.WordWrap
        textFormat: Text.PlainText
        text: String(modelData.folder).slice(0, 60) + ": " + String(modelData.why).slice(0, 200)
        color: page.s.dim
        font.family: page.s.fontFamily
        font.pixelSize: Style.font.caption
      }
    }
  }
  Card {
    visible: page.orphans.length > 0
    width: parent.width
    title: "Approved, but the folder is gone"
    subtitle: "Their approvals and Crew map links are still saved. Revoke them to clear both."
    foreground: page.s.foreground
    fontFamily: page.s.fontFamily
    Repeater {
      model: page.orphans
      delegate: Item {
        id: orphan
        required property var modelData
        width: parent ? parent.width : 0
        height: Math.max(otext.implicitHeight, obutton.implicitHeight)
        Text {
          id: otext
          anchors.left: parent.left
          anchors.right: obutton.left
          anchors.rightMargin: Style.space(8)
          anchors.verticalCenter: parent.verticalCenter
          elide: Text.ElideRight
          textFormat: Text.PlainText
          text: String(orphan.modelData.id) + (page.notes[orphan.modelData.id] ? ": " + page.notes[orphan.modelData.id] : "")
          color: page.s.foreground
          font.family: page.s.fontFamily
          font.pixelSize: Style.font.body
        }
        DangerButton {
          id: obutton
          anchors.right: parent.right
          anchors.verticalCenter: parent.verticalCenter
          text: "Revoke"
          question: "Revoke " + String(orphan.modelData.id) + "? Its Crew map links go with it."
          confirmText: "Revoke"
          maxWidth: orphan.width
          foreground: page.s.foreground
          fontFamily: page.s.fontFamily
          onConfirmed: page.revokeAgent(orphan.modelData.id)
        }
      }
    }
  }

  // --- the card -------------------------------------------------------------------------------------
  component AgentCard: Card {
    id: card

    property var a
    readonly property string aid: a.id
    readonly property bool approved: a.state === "approved"
    readonly property bool hasEntry: page.entryOf(aid) !== null
    readonly property bool listening: page.listenOf(aid)
    readonly property var links: page.list(a.links)
    readonly property string refusal: page.approveRefusal(a)
    readonly property bool canApprove: (a.state === "unapproved" || a.state === "changed")
    readonly property var backend: a.backend && typeof a.backend === "object" ? a.backend : null
    readonly property var also: page.alsoLoadsOf(a)
    // Told to keep to its job, not made to (a program with no guard of ours).
    // Its suggested model and effort, while it runs on the program they are for.
    readonly property var suggested: a.asks && a.asks.model && (!backend || backend.program === a.asks.model.program) ? a.asks.model : ({})
    readonly property bool focusedOnly: backend !== null && backend.focused === true
    readonly property string askedLevel: a.asks && typeof a.asks.level === "string" ? a.asks.level : "ask"
    // Only Agent Voice's own word for it reaches the screen: a level that is not
    // one of ours reads "unknown", whatever the manifest says.
    readonly property string askedLevelLabel: page.levelLabel(card.askedLevel)
    readonly property string stillReach: focusedOnly ? "Typing and Talk in the popup still reach it." : "Typing, Talk in the popup and linked agents still reach it."
    property bool tableOpen: false
    property bool didAll: false

    objectName: "app:" + aid
    title: a.name !== "" ? a.name : aid
    subtitle: aid + (a.wakePhrase ? " · wake phrase “" + a.wakePhrase + "”" : "")
    foreground: page.s.foreground
    accent: page.s.accent
    fontFamily: page.s.fontFamily

    // The state and what to do about it, first: the next step is on the card.
    Row {
      spacing: Style.space(8)
      Pill {
        text: card.approved ? "Approved" : card.a.state === "changed" ? "Changed since approved"
              : card.a.state === "refused" ? "Refused" : "Waiting for approval"
        tone: card.approved ? "active" : card.a.state === "unapproved" ? "busy" : "alert"
        foreground: page.s.foreground
        accent: page.s.accent
        urgent: page.s.urgent
        fontFamily: page.s.fontFamily
      }
      Pill {
        visible: card.approved && card.a.granted && card.a.granted.level
        text: card.a.granted ? "level: " + card.a.granted.level : ""
        tooltip: "What you granted it. An agent never gets more than it asked for."
        foreground: page.s.foreground
        accent: page.s.accent
        urgent: page.s.urgent
        fontFamily: page.s.fontFamily
      }
      Pill {
        objectName: "focused:" + card.aid
        visible: card.focusedOnly && card.a.state !== "refused"
        text: "Focused"
        tone: "busy"
        foreground: page.s.foreground
        accent: page.s.accent
        urgent: page.s.urgent
        fontFamily: page.s.fontFamily
      }
    }
    Text {
      width: parent.width
      visible: card.a.job !== ""
      wrapMode: Text.WordWrap
      textFormat: Text.PlainText
      text: card.a.job
      color: page.s.foreground
      font.family: page.s.fontFamily
      font.pixelSize: Style.font.body
    }
    Text {
      width: parent.width
      visible: card.focusedOnly && card.a.state !== "refused"
      wrapMode: Text.WordWrap
      textFormat: Text.PlainText
      text: "Focused, not enforced: it is told to keep to this job, but nothing makes it."
      color: page.s.foreground
      font.family: page.s.fontFamily
      font.pixelSize: Style.font.caption
    }
    // Why it is refused or not approved (Agent Voice's own sentence).
    Text {
      width: parent.width
      visible: card.a.why !== "" && card.a.state !== "unapproved"
      wrapMode: Text.WordWrap
      textFormat: Text.PlainText
      text: "⚠  " + String(card.a.why).slice(0, 400)
      color: page.s.urgent
      font.family: page.s.fontFamily
      font.pixelSize: Style.font.caption
    }
    // --- what it asks for, against what was approved -----------------------------------
    Text {
      width: parent.width
      visible: card.a.asks !== null
      textFormat: Text.PlainText
      text: card.approved ? "Asks for, as approved" : card.a.state === "changed" ? "Asks for now, against what you approved" : "Asks for"
      color: page.s.foreground
      font.family: page.s.fontFamily
      font.pixelSize: Style.font.caption
      font.bold: true
    }
    Repeater {
      model: card.a.asks ? page.askRows(card.a) : []
      delegate: Column {
        id: arow
        required property var modelData
        width: parent ? parent.width : 0
        spacing: Style.space(1)
        Row {
          width: parent.width
          spacing: Style.space(8)
          Text {
            id: albl
            width: Style.space(96)
            textFormat: Text.PlainText
            text: arow.modelData.label
            color: page.s.dim
            font.family: page.s.fontFamily
            font.pixelSize: Style.font.caption
          }
          Text {
            width: parent.width - albl.width - parent.spacing
            wrapMode: Text.WordWrap
            textFormat: Text.PlainText
            text: arow.modelData.asks
            color: arow.modelData.differs ? page.s.urgent : page.s.foreground
            font.family: page.s.fontFamily
            font.pixelSize: Style.font.caption
          }
        }
        Text {
          x: Style.space(104)
          width: parent.width - Style.space(104)
          visible: arow.modelData.differs
          wrapMode: Text.WordWrap
          textFormat: Text.PlainText
          text: "You approved: " + arow.modelData.was
          color: page.s.dim
          font.family: page.s.fontFamily
          font.pixelSize: Style.font.caption
        }
      }
    }
    Text {
      width: parent.width
      visible: card.a.state === "unapproved" && card.a.asks !== null
      wrapMode: Text.WordWrap
      textFormat: Text.PlainText
      text: "Nothing is granted yet. Approving grants exactly this, for the files as they are now (fingerprint " + String(card.a.fingerprint).slice(0, 8) + "…)."
      color: page.s.dim
      font.family: page.s.fontFamily
      font.pixelSize: Style.font.caption
    }

    // --- the backend support table (G1 item 11) ---------------------------------------------
    Column {
      width: parent.width
      spacing: Style.space(4)
      visible: card.backend !== null && card.a.state !== "refused"
      Text {
        width: parent.width
        wrapMode: Text.WordWrap
        textFormat: Text.PlainText
        text: card.backend === null ? "" : card.backend.ok && card.focusedOnly
              ? "Runs on " + card.backend.program + ", for you only and always at Ask. No other agent can use it there."
              : card.backend.ok
              ? "Runs on " + card.backend.program + ", which can enforce everything it asks for."
              : "⚠  Cannot run on " + (card.backend.program || "its program") + " yet: " + String(card.backend.why || "").slice(0, 300)
        color: card.backend !== null && card.backend.ok ? page.s.dim : page.s.urgent
        font.family: page.s.fontFamily
        font.pixelSize: Style.font.caption
      }
      TextLink {
        text: card.tableOpen ? "Hide what each program enforces" : "Show what each program enforces"
        accessibleName: (card.tableOpen ? "Hide" : "Show") + " the backend table for " + card.aid
        foreground: page.s.foreground
        accent: page.s.accent
        onActivated: card.tableOpen = !card.tableOpen
      }
      Column {
        id: table
        width: parent.width
        visible: card.tableOpen && card.backend !== null
        spacing: Style.space(2)
        readonly property real labelW: width * 0.34
        readonly property real colW: (width - labelW) / 2
        Row {
          Text { width: table.labelW; textFormat: Text.PlainText; text: "Rule"; color: page.s.dim; font.family: page.s.fontFamily; font.pixelSize: Style.font.caption }
          Text { width: table.colW; textFormat: Text.PlainText; text: "For you"; color: page.s.dim; font.family: page.s.fontFamily; font.pixelSize: Style.font.caption }
          Text { width: table.colW; textFormat: Text.PlainText; text: "For other agents"; color: page.s.dim; font.family: page.s.fontFamily; font.pixelSize: Style.font.caption }
        }
        Repeater {
          model: card.backend !== null ? page.ruleOrder : []
          delegate: Row {
            id: rule
            required property var modelData
            Text { width: table.labelW; wrapMode: Text.WordWrap; textFormat: Text.PlainText; text: page.ruleNames[rule.modelData] || rule.modelData; color: page.s.foreground; font.family: page.s.fontFamily; font.pixelSize: Style.font.caption }
            Text { width: table.colW; wrapMode: Text.WordWrap; textFormat: Text.PlainText; text: page.cell(card.backend.person, rule.modelData); color: page.cellOk(card.backend.person, rule.modelData) ? page.s.foreground : page.s.dim; font.family: page.s.fontFamily; font.pixelSize: Style.font.caption }
            Text { width: table.colW; wrapMode: Text.WordWrap; textFormat: Text.PlainText; text: page.cell(card.backend.callers, rule.modelData); color: page.cellOk(card.backend.callers, rule.modelData) ? page.s.foreground : page.s.dim; font.family: page.s.fontFamily; font.pixelSize: Style.font.caption }
          }
        }
      }
    }

    // --- what a focused agent did, by its program's own report ------------------------------
    Column {
      width: parent.width
      spacing: Style.space(2)
      visible: card.focusedOnly && card.approved
      Text {
        width: parent.width
        textFormat: Text.PlainText
        text: "What it reported doing"
        color: page.s.foreground
        font.family: page.s.fontFamily
        font.pixelSize: Style.font.caption
        font.bold: true
      }
      Text {
        width: parent.width
        visible: page.list(card.a.did).length === 0
        wrapMode: Text.WordWrap
        textFormat: Text.PlainText
        text: "Nothing yet. Each file, search and command it reports shows here after a turn."
        color: page.s.dim
        font.family: page.s.fontFamily
        font.pixelSize: Style.font.caption
      }
      Repeater {
        // Newest first.
        model: page.list(card.a.did).slice(-(card.didAll ? 12 : 4)).reverse()
        delegate: Text {
          required property var modelData
          width: parent ? parent.width : 0
          wrapMode: Text.Wrap
          textFormat: Text.PlainText
          text: page.didLine(modelData)
          color: page.plain(modelData.outside) !== "" ? page.s.urgent : page.s.dim
          font.family: page.s.fontFamily
          font.pixelSize: Style.font.caption
        }
      }
      TextLink {
        visible: page.list(card.a.did).length > 4
        text: card.didAll ? "Show fewer" : "Show more"
        accessibleName: text + " of what " + card.aid + " reported doing"
        foreground: page.s.foreground
        accent: page.s.accent
        onActivated: card.didAll = !card.didAll
      }
    }

    // --- what Claude Code also reads (G1 item 26 part 4) --------------------------------------
    // The one sentence naming the files approval does not cover, accepted with
    // the approval (or, once approved, with Accept): until then it does not
    // start on Claude Code.
    Column {
      width: parent.width
      spacing: Style.space(4)
      visible: card.also !== null && card.a.state !== "refused"
      Text {
        width: parent.width
        wrapMode: Text.WordWrap
        textFormat: Text.PlainText
        // Whole, never cut: Approve and Accept save the digest of exactly this.
        text: card.also !== null ? card.also.sentence : ""
        color: page.s.foreground
        font.family: page.s.fontFamily
        font.pixelSize: Style.font.caption
      }
      Text {
        width: parent.width
        wrapMode: Text.WordWrap
        textFormat: Text.PlainText
        text: card.also === null ? ""
              : card.canApprove ? "Approving also accepts these."
              : card.also.accepted ? "You accepted these."
              : "⚠  Not accepted yet, so it does not start on Claude Code."
        color: card.also !== null && !card.canApprove && !card.also.accepted ? page.s.urgent : page.s.dim
        font.family: page.s.fontFamily
        font.pixelSize: Style.font.caption
      }
      ActionButton {
        objectName: "acceptalso:" + card.aid
        visible: card.also !== null && card.approved && !card.also.accepted
        text: "Accept these"
        bordered: true
        tooltipText: "Lets it start on Claude Code, which also reads the files named above."
        foreground: page.s.foreground
        accent: page.s.accent
        fontFamily: page.s.fontFamily
        onClicked: page.acceptAlsoLoads(card.a)
      }
    }

    // --- approve --------------------------------------------------------------------------
    Row {
      visible: card.canApprove
      spacing: Style.space(8)
      ActionButton {
        objectName: "approve:" + card.aid
        text: card.a.state === "changed" ? "Approve the changes" : "Approve"
        bordered: true
        selected: card.refusal === ""
        enabled: card.refusal === ""
        opacity: enabled ? 1 : 0.5
        tooltipText: card.refusal !== "" ? card.refusal
                     : "Grants what is listed above, for these files exactly." + (card.also !== null ? " Also accepts what Claude Code reads beside them, named above." : "")
        foreground: page.s.foreground
        accent: page.s.accent
        fontFamily: page.s.fontFamily
        onClicked: page.approve(card.a)
      }
    }
    Text {
      width: parent.width
      visible: card.canApprove && card.refusal !== ""
      wrapMode: Text.WordWrap
      textFormat: Text.PlainText
      text: card.refusal
      color: page.s.urgent
      font.family: page.s.fontFamily
      font.pixelSize: Style.font.caption
    }

    // --- its model: the person's, not the manifest's (G1 item 8) ------------------------------
    SettingRow {
      objectName: "appmodel:" + card.aid
      visible: card.hasEntry
      width: parent.width
      stacked: true
      label: "Runs on"
      hint: card.hasEntry ? "Empty uses the manifest's suggestion. Changing it needs no new approval; whether the program can run it shows above."
            : "Yours to choose once it is approved."
      disabledReason: card.hasEntry ? "" : "Approve it first."
      foreground: page.s.foreground
      accent: page.s.accent
      fontFamily: page.s.fontFamily
      Flow {
        width: parent.width
        spacing: Style.space(8)
        Dropdown {
          width: Style.space(230)
          showLabel: false
          options: [{ value: "", label: "Its suggestion" + (card.a.asks && card.a.asks.model && card.a.asks.model.program ? " (" + card.a.asks.model.program + ")" : "") }]
                   .concat(page.s.programOptions.filter(function(o) { return o.value !== "omarchy" }))
          value: card.hasEntry ? page.plain(page.entryOf(card.aid).program) : ""
          foreground: page.s.foreground
          fontFamily: page.s.fontFamily
          onChanged: function(v) { page.setChoice(card.aid, "program", v) }
        }
        ModelPicker {
          models: page.s.agentModelChoices(card.hasEntry ? page.plain(page.entryOf(card.aid).program) : "", card.hasEntry ? page.plain(page.entryOf(card.aid).model) : "")
          model: card.hasEntry ? page.plain(page.entryOf(card.aid).model) : ""
          modelPlaceholder: card.suggested.model ? card.suggested.model + " (its suggestion)" : "default model"
          efforts: page.s.effortChoices(page.efforts)
          effort: card.hasEntry ? page.plain(page.entryOf(card.aid).effort) : ""
          effortPlaceholder: card.suggested.effort || "default"
          foreground: page.s.foreground
          accent: page.s.accent
          fontFamily: page.s.fontFamily
          onModelCommitted: function(v) { if (v !== "__other__") page.setChoice(card.aid, "model", v) }
          onEffortCommitted: function(v) { page.setChoice(card.aid, "effort", v) }
        }
      }
    }

    Text {
      width: parent.width
      visible: !card.hasEntry && card.a.state !== "refused"
      wrapMode: Text.WordWrap
      textFormat: Text.PlainText
      text: "Once approved, you choose here what it runs on and whether its wake phrase is listened for."
      color: page.s.dim
      font.family: page.s.fontFamily
      font.pixelSize: Style.font.caption
    }

    SettingRow {
      objectName: "applevel:" + card.aid
      visible: card.hasEntry && card.approved
      width: parent.width
      stacked: true
      label: "Permission it gets"
      hint: "It asks for " + card.askedLevelLabel + (card.focusedOnly ? ". On " + card.backend.program + " it always gets ask first." : ". You can give it that or less; it never gets more.")
      foreground: page.s.foreground
      accent: page.s.accent
      fontFamily: page.s.fontFamily
      Flow {
        width: parent.width
        Dropdown {
          width: Style.space(230)
          showLabel: false
          options: (card.focusedOnly ? ["ask"] : page.levelsUpTo(card.askedLevel)).map(function(l) { return { value: l, label: page.levelLabel(l) } })
          value: card.focusedOnly ? "ask" : card.hasEntry ? page.grantedLevel(page.entryOf(card.aid), card.askedLevel) : card.askedLevel
          foreground: page.s.foreground
          fontFamily: page.s.fontFamily
          onChanged: function(v) { page.setLevel(card.aid, card.askedLevel, v) }
        }
      }
    }

    // --- reached by voice, by link, or only by typing -------------------------------------------
    ToggleRow {
      objectName: "applisten:" + card.aid
      visible: card.hasEntry
      width: parent.width
      label: "Listen for its wake phrase"
      hint: !card.hasEntry ? "Yours to choose once it is approved."
            : card.listening ? "Off takes “" + card.a.wakePhrase + "” out of the wake engine. " + card.stillReach
            : "Not listening for “" + card.a.wakePhrase + "”. " + card.stillReach
      disabledReason: card.hasEntry ? "" : "Approve it first."
      checked: card.listening
      foreground: page.s.foreground
      accent: page.s.accent
      fontFamily: page.s.fontFamily
      onToggled: page.setListen(card.aid, !card.listening)
    }
    Text {
      width: parent.width
      wrapMode: Text.WordWrap
      textFormat: Text.PlainText
      visible: card.approved || card.links.length > 0
      text: card.links.length > 0
            ? (card.focusedOnly && card.approved ? "Linked, but counting for nothing while it is focused, not enforced: "
               : card.approved ? "Linked to it: " : "Linked, but counting for nothing until you approve it again: ") + page.linkedWords(card.a) + "."
            : card.focusedOnly ? "Only you can use it: a link counts for nothing while it is focused, not enforced."
            : "No agent is linked to it, so none can ask it anything. Link one on the Crew map."
      color: card.links.length > 0 ? page.s.foreground : page.s.dim
      font.family: page.s.fontFamily
      font.pixelSize: Style.font.caption
    }
    Text {
      width: parent.width
      wrapMode: Text.WordWrap
      textFormat: Text.PlainText
      visible: card.approved && !card.listening && card.links.length === 0
      text: "Only typing reaches it: nobody listens for its wake phrase and no agent is linked."
      color: page.s.urgent
      font.family: page.s.fontFamily
      font.pixelSize: Style.font.caption
    }
    TextLink {
      visible: card.approved && card.links.length === 0 && !card.focusedOnly
      text: "Open the Crew map"
      accessibleName: "Open the Crew map to link " + card.aid
      foreground: page.s.foreground
      accent: page.s.accent
      onActivated: page.s.goTo("crew", "", "")
    }

    // --- revoke and remove --------------------------------------------------------------------------
    Flow {
      width: parent.width
      spacing: Style.space(8)
      DangerButton {
        objectName: "revoke:" + card.aid
        visible: card.hasEntry
        text: "Revoke"
        question: "Revoke the approval of " + (card.a.name || card.aid) + "? Its Crew map links go with it."
        confirmText: "Revoke"
        maxWidth: card.width - Style.space(24)
        busy: page.job !== null
        foreground: page.s.foreground
        fontFamily: page.s.fontFamily
        onConfirmed: page.revokeAgent(card.aid)
      }
      DangerButton {
        objectName: "remove:" + card.aid
        text: "Remove"
        question: "Remove " + (card.a.name || card.aid) + "? It is revoked, its Crew map links go with it, and its folder moves to the trash."
        confirmText: "Remove"
        maxWidth: card.width - Style.space(24)
        busy: page.job !== null
        foreground: page.s.foreground
        fontFamily: page.s.fontFamily
        onConfirmed: page.removeAgent(card.aid)
      }
    }
    Text {
      width: parent.width
      visible: text !== ""
      wrapMode: Text.WordWrap
      textFormat: Text.PlainText
      text: page.notes[card.aid] || ""
      color: page.s.dim
      font.family: page.s.fontFamily
      font.pixelSize: Style.font.caption
    }
  }

  // --- how the card shows a manifest ---------------------------------------------------------------------
  readonly property var levelWords: ({ ask: "ask (asks before it changes anything)",
                                       edits: "edits (changes files in its own scope without asking)",
                                       trusted: "trusted (runs without asking)" })
  function fmtLevel(v) { return typeof v === "string" ? (page.levelWords[v] || v) : "" }
  function fmtList(v) { return isList(v) ? (v.length ? list(v).map(String).join(", ") : "none") : "" }
  function fmtSkills(v) {
    if (!isList(v)) return ""
    if (!v.length) return "none"
    return list(v).map(function(s) { return s && typeof s === "object" ? String(s.name) + (s.from ? " (" + s.from + ")" : "") : String(s) }).join(", ")
  }
  function fmtChanges(v) {
    if (!isList(v)) return ""
    if (!v.length) return "none"
    return list(v).map(function(c) {
      if (!c || typeof c !== "object") return String(c)
      return String(c.tool) + " " + (isList(c.paths) ? list(c.paths).join(", ") : "") + (c.what ? ": " + c.what : "")
    }).join("\n")
  }
  function fmtExcluded(v) {
    var on = v === true || (v !== null && typeof v === "object")
    return on ? "refuses secret paths (a built-in list, plus its own ignore file)" : "no excluded paths"
  }
  function fmtReply(v) {
    if (!v || typeof v !== "object") return ""
    return (isList(v.shape) ? list(v.shape).join(" · ") : "") + (v.maxChars ? ", at most " + v.maxChars + " characters" : "")
  }
  function fmtModel(v) {
    if (!v || typeof v !== "object") return "none suggested"
    return [v.program, v.model, v.effort].filter(function(x) { return x }).join(" ") || "none suggested"
  }
  // The rows of what it asks for, each with what was approved where that
  // differs. `a.asks` and the approved copy hold the same fields.
  function askRows(a) {
    var k = a.asks || {}, w = a.approved && typeof a.approved === "object" ? a.approved : null
    var defs = [
      ["Level", page.fmtLevel(k.level), w ? page.fmtLevel(w.level) : null],
      ["Tools", page.fmtList(k.tools), w ? page.fmtList(w.tools) : null],
      ["Skills", page.fmtSkills(k.skills), w ? page.fmtSkills(w.skills) : null],
      ["Changes it makes", page.fmtChanges(k.changes), w ? page.fmtChanges(w.changes) : null],
      ["Secrets", page.fmtExcluded(k.excludedPaths), w ? page.fmtExcluded(w.excludedPaths) : null],
      ["Notes", plain(k.notes), w ? plain(w.notes) : null],
      ["Replies", page.fmtReply(k.reply), w ? page.fmtReply(w.reply) : null],
      ["Suggested model", page.fmtModel(k.model), w ? page.fmtModel(w.model) : null]
    ]
    var out = []
    for (var i = 0; i < defs.length; i++) {
      var was = defs[i][2]
      out.push({ label: defs[i][0], asks: defs[i][1], was: was === null ? "" : was,
                 differs: a.state === "changed" && was !== null && was !== defs[i][1] })
    }
    // What the manifest says about itself, only when it changed.
    if (a.state === "changed" && w) {
      var self = [["Name", a.name, w.name], ["Wake phrase", a.wakePhrase, w.wakePhrase], ["Job", a.job, w.job]]
      for (var j = 0; j < self.length; j++)
        if (typeof self[j][2] === "string" && self[j][2] !== self[j][1])
          out.push({ label: self[j][0], asks: String(self[j][1]), was: self[j][2], differs: true })
    }
    return out
  }

  // The backend table's rows, in the order a person asks about them.
  readonly property var ruleOrder: ["level", "tools", "fullGuard", "excludedPaths", "callerLimit", "declaredChanges", "noCrewOut"]
  readonly property var ruleNames: ({ level: "Permission level", tools: "Its tools", fullGuard: "Every call checked",
                                      excludedPaths: "Secret paths refused", callerLimit: "Limited to what both may do",
                                      declaredChanges: "Declared changes", noCrewOut: "No calls to other agents" })
  function cellOk(col, rule) { return col && col[rule] === "enforced" }
  // One line of a focused agent's log (focused.py): when, what, how it went.
  function didLine(d) {
    var verbs = { web: "Web", read: "Read", edit: "Write", shell: "Command", other: "Other" }
    var t = new Date(Number(d.at) * 1000)
    var what = plain(d.what) !== "" ? plain(d.what)
             : d.tool === "web" || d.tool === "shell" ? "(words not kept: chats are not saved)" : plain(d.name)
    return Qt.formatDateTime(t, "d MMM HH:mm") + "  " + (verbs[d.tool] || "Other") + ": " + what
           + (d.how === "failed" ? " · failed" : d.how === "refused" ? " · you did not allow it" : d.how === "started" ? " · not finished" : "")
           + (plain(d.outside) !== "" ? "  ⚠ " + plain(d.outside) : "")
  }
  function cell(col, rule) {
    var v = col ? col[rule] : undefined
    if (typeof v !== "string") return "–"
    if (v === "enforced") return "✓ enforced"
    if (v.indexOf("focused: ") === 0) return "○ " + v.slice(9).slice(0, 120)
    return "✕ " + (v.indexOf("refused: ") === 0 ? v.slice(9) : v).slice(0, 120)
  }
}
