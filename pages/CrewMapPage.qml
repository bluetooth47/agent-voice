import QtQuick
import Quickshell
import Quickshell.Io
import QtQuick.Controls as QQC
import qs.Commons
import qs.Commons as Commons
import qs.Ui
import ".."
import "../ui"

// Crew map (master plan M8, feedback item 16): who may do what to whom.
//
// The saved list is the rule, and the daemon enforces it (crew_links.py,
// collab.py): an agent reaches another only along a link here that allows
// what it is trying to do, a list that cannot be read refuses everything,
// and a quarantined agent starts nothing. This page is only an editor of
// two settings, `crewLinks` and `crewQuarantine`, and every edit, from the
// map or the table, goes through commit(): the page trims the lists to what
// quarantine lets a link carry, `agentvoice crew check` judges them with the
// daemon's own validator (crew_links.check_write), and only what it accepts
// is written, by writeQuarantine() and writeLinks() from applyChecked() and
// nowhere else (tests/test_crew_links.py holds that).
//
// The drawn map (M9): agent boxes that drag, a line per link with an arrow
// at the agent it reaches (ui/CrewEdge.qml), drag from an agent's dot onto
// another to link them, a red zone to quarantine by dragging into, and an
// inspector for whatever was clicked. Where the boxes sit is the page's own
// business, kept in $XDG_STATE_HOME/agentvoice/crew-layout.json, which the
// daemon never reads; with nothing saved they stand in a ring.
//
// Application agents (G1 items 16 to 18) are not on the map: each approved
// one is a box in a sidebar of its own, because it is not a voice agent. A
// link can be drawn into one and carries only ask and delegate; none is
// drawn out of one; "Link everyone" leaves them out. Which agents those are
// comes from `agentvoice app list --json` (the same reading the Application
// Agents tab shows), and the saved links still go through `crew check`.
//
// What the page works out for itself -- whether the list can be read, what
// each link allows once quarantine and application agents are applied, the
// effective line -- mirrors crew_links.py, and tests/test_crew_links.py runs these functions in node
// against the Python over the same cases, so the page cannot promise what
// the daemon will not do.
Column {
  id: page

  required property var s

  spacing: Style.space(16)

  // --- the agents -----------------------------------------------------------
  // Every agent the settings have, switched off ones too: they keep their
  // links, and a link to one is refused while it is off.
  function crewIds() {
    var out = ["main"]
    for (var i = 0; i < page.s.voiceAgents.length; i++) {
      var id = page.s.agentId(page.s.voiceAgents[i])
      // No id yet: it cannot be linked.
      if (id !== "" && out.indexOf(id) < 0) out.push(id)
    }
    return out
  }
  readonly property var ids: crewIds()
  function entryOf(id) {
    for (var i = 0; i < page.s.voiceAgents.length; i++)
      if (page.s.agentId(page.s.voiceAgents[i]) === id) return page.s.voiceAgents[i]
    return null
  }
  function labelOf(id) {
    if (id === "main") return page.s.mainLabel
    var e = entryOf(id)
    if (e) return page.s.agentLabel(e)
    var row = appRowOf(id)
    return row && typeof row.name === "string" && row.name !== "" ? row.name.slice(0, 40) : id
  }

  // A line's end: an agent, or "team:" + a team's name.
  function endLabel(e) { return typeof e === "string" && e.indexOf("team:") === 0 ? e.slice(5) : labelOf(e) }

  // --- application agents ----------------------------------------------------
  // The list as the daemon reads it now. `appReport` null until it answers.
  property var appReport: null
  readonly property var appRows: appReport && Array.isArray(appReport.agents) ? appReport.agents : []
  // runtime.APP_RESERVED_IDS: never an application agent's id.
  readonly property var appReserved: ["main", "guide", "person"]
  function appRowOf(id) {
    for (var i = 0; i < page.appRows.length; i++)
      if (page.appRows[i] && page.appRows[i].id === id) return page.appRows[i]
    return null
  }
  // Approved now, from the report: the boxes in the sidebar.
  readonly property var appIds: page.appRows.filter(function(r) {
    // Approved, but held until the person confirms a change: as a waiting one.
    return r && r.state === "approved" && !(r.hold && r.hold.state === "held") && page.validId(r.id) && page.appReserved.indexOf(r.id) < 0
  }).map(function(r) { return r.id })
  // runtime.Config.app_state: every other id an application agent claims, a
  // folder not approved for any reason or an approval entry nobody backs.
  readonly property var heldIds: {
    var out = []
    function add(id) {
      if (page.validId(id) && page.appReserved.indexOf(id) < 0 && page.appIds.indexOf(id) < 0 && out.indexOf(id) < 0) out.push(id)
    }
    for (var i = 0; i < page.appRows.length; i++) if (page.appRows[i]) add(page.appRows[i].id)
    var approvals = page.s.setting("appAgentApprovals", [])
    if (Array.isArray(approvals))
      for (var j = 0; j < approvals.length; j++) if (approvals[j] && typeof approvals[j] === "object") add(approvals[j].id)
    return out
  }
  // Focused (Antigravity): held to its folders by a closed box and told the
  // rest, so it answers the person only and a link carries nothing.
  // Unless the person turned on "Let my agents ask it anyway" for this one.
  function isFocusedApp(id) {
    var r = page.appRowOf(id)
    return r !== null && r.state === "approved" && !!r.backend && r.backend.focused === true
           && !(r.askAnyway && r.askAnyway.open === true && r.askAnyway.on === true)
  }
  // Whether that switch can be used at all: Agent Voice's word.
  function canOpen(id) { var r = page.appRowOf(id); return r !== null && !!r.askAnyway && r.askAnyway.open === true }
  readonly property bool appsKnown: appReport !== null && appReport.readable === true
  // The ones a link into carries nothing now, so it is drawn dashed: waiting
  // for approval, or only the person may ask it.
  readonly property var inertIds: page.heldIds.concat(page.appIds.filter(function(id) { return page.isFocusedApp(id) }))
  function isAppLike(id) { return page.appIds.indexOf(id) >= 0 || page.heldIds.indexOf(id) >= 0 }
  function applicationLine(label) {
    return label + " is an application agent: it can only be asked a question or given a task."
  }
  function waitingLine(label) {
    return label + " is waiting for approval on the Application Agents tab: its link can only be narrowed until then."
  }
  function appLinkedFrom(id) {
    return reachedBy(id).map(function(r) { return page.labelOf(r.id) })
  }
  Process {
    id: appLister
    property string out: ""
    command: ["agentvoice", "app", "list", "--json"]
    stdout: StdioCollector { onStreamFinished: appLister.out = text }
    onRunningChanged: {
      if (running) return
      var d = null
      try { d = JSON.parse(String(appLister.out).trim().split("\n").pop()) } catch (e) { d = null }
      appLister.out = ""
      if (d && typeof d === "object" && Array.isArray(d.agents)) page.appReport = d
    }
  }
  Timer {
    interval: 5000
    repeat: true
    running: page.visible
    triggeredOnStart: true
    onTriggered: if (!appLister.running) appLister.running = true
  }
  // runtime.collab_choice: missing is "announce", anything else unreadable
  // is "ask".
  function levelOf(id) { return page.countsAs(id, "collaboration", savedLevelOf(id)) }
  function savedLevelOf(id) {
    var holder = id === "main" ? page.s.cfg : entryOf(id)
    var key = id === "main" ? "mainCollaboration" : "collaboration"
    if (!holder || holder[key] === undefined) return "announce"
    var v = holder[key]
    return ["off", "ask", "announce", "allow"].indexOf(v) >= 0 ? v : "ask"
  }
  function trustOf(id) {
    if (id === "main") {
      var v = page.s.mapValue("permissions", page.s.mainKey)
      return ["edits", "trusted"].indexOf(v) >= 0 ? v : "ask"
    }
    var e = entryOf(id)
    return e && ["ask", "edits", "trusted"].indexOf(e.level) >= 0 ? e.level : "ask"
  }
  function isOff(id) {
    var e = entryOf(id)
    if (id === "main" || page.appIds.indexOf(id) >= 0) return false     // an application agent has no switch
    return e === null || e.enabled === false
  }

  // --- reading the two settings, as crew_links.py does ------------------------
  readonly property var abilities: ["ask", "delegate", "message", "pass"]
  readonly property var intoQuarantine: ["ask", "delegate"]
  // crew_links.INTO_APP and LINKS_MAX (G1 items 17 and 18): a link into an
  // application agent carries these and no more; the limit is flat.
  readonly property var intoApp: ["ask", "delegate"]
  readonly property int linksMax: 704
  // The most `omarchy bar set` takes as one value is 120 KiB (runtime.
  // BAR_SET_MAX); the page stops a little short, so JavaScript's JSON and
  // Python's cannot differ across the line. And the most `agentvoice crew
  // check` reads is 64 KiB (collab.CREW_CHECK_MAX), the saved lists included.
  readonly property int writeMax: 112 * 1024
  readonly property int checkMax: 256 * 1024
  readonly property var verbs: ({ ask: "ask", delegate: "give a task", message: "message", pass: "pass the conversation" })

  function validId(v) { return typeof v === "string" && /^[a-z0-9][a-z0-9-]{0,47}$/.test(v) }
  // { links, why }: links null when the list cannot be read.
  function parseLinks(raw) {
    if (!Array.isArray(raw)) return { links: null, why: "crewLinks is not a list" }
    if (raw.length > page.linksMax) return { links: null, why: "crewLinks has more than " + page.linksMax + " links" }
    var out = [], pairs = {}
    for (var i = 0; i < raw.length; i++) {
      var e = raw[i], n = i + 1
      if (!e || typeof e !== "object" || Array.isArray(e)) return { links: null, why: "link " + n + " is not an object" }
      for (var k in e)
        if (["from", "to", "allow", "askFirst"].indexOf(k) < 0) return { links: null, why: "link " + n + " has a key no link has (" + String(k).slice(0, 24) + ")" }
      if (!validId(e.from) || !validId(e.to)) return { links: null, why: "link " + n + " does not name two agents by id" }
      if (e.from === e.to) return { links: null, why: "link " + n + " links an agent to itself" }
      if (!Array.isArray(e.allow) || e.allow.some(function(a) { return typeof a !== "string" }))
        return { links: null, why: "link " + n + " has no list of what it allows" }
      for (var j = 0; j < e.allow.length; j++)
        if (page.abilities.indexOf(e.allow[j]) < 0) return { links: null, why: "link " + n + " allows something no link can (" + e.allow[j].slice(0, 24) + ")" }
      for (var a = 0; a < e.allow.length; a++)
        if (e.allow.indexOf(e.allow[a]) !== a) return { links: null, why: "link " + n + " lists an ability twice" }
      var askFirst = e.askFirst === undefined ? false : e.askFirst
      if (typeof askFirst !== "boolean") return { links: null, why: "link " + n + "'s askFirst is not true or false" }
      var pair = e.from + ">" + e.to
      if (pairs[pair]) return { links: null, why: "link " + n + " repeats a link from " + e.from + " to " + e.to }
      pairs[pair] = true
      out.push({ from: e.from, to: e.to,
                 allow: page.abilities.filter(function(x) { return e.allow.indexOf(x) >= 0 }),
                 askFirst: askFirst })
    }
    return { links: out, why: "" }
  }
  function parseQuarantine(raw) {
    if (!Array.isArray(raw)) return { ids: null, why: "crewQuarantine is not a list" }
    if (raw.length > 64) return { ids: null, why: "crewQuarantine has more than 64 entries" }
    for (var i = 0; i < raw.length; i++)
      if (!page.validId(raw[i])) return { ids: null, why: "quarantine entry " + (i + 1) + " is not an agent id" }
    return { ids: raw.filter(function(v, i) { return raw.indexOf(v) === i }), why: "" }
  }
  // A missing key is the default, []; what the store holds otherwise is
  // what shell.json says.
  function rawOf(key) {
    var c = page.s.cfg
    return c && c[key] !== undefined ? c[key] : []
  }
  readonly property var readLinks: parseLinks(rawOf("crewLinks"))
  readonly property var readQuarantine: parseQuarantine(rawOf("crewQuarantine"))
  readonly property bool readable: readLinks.links !== null && readQuarantine.ids !== null
  readonly property string problem: readLinks.why || readQuarantine.why
  // What is saved, or -- while edits wait for the check -- what the last of
  // them will save, so a second edit builds on the first. A refused check
  // empties the queue and this falls back to what is saved.
  readonly property var links: queue.length ? queue[queue.length - 1].crewLinks : (readLinks.links || [])
  readonly property var quarantine: queue.length ? queue[queue.length - 1].crewQuarantine : (readQuarantine.ids || [])

  function isQuarantined(id) { return page.quarantine.indexOf(id) >= 0 }
  function linkOf(from, to) {
    for (var i = 0; i < page.links.length; i++)
      if (page.links[i].from === from && page.links[i].to === to) return page.links[i]
    return null
  }
  // crew_links.Crew.abilities: none from a quarantined agent, only ask and
  // delegate into one; none out of an application agent or into or out of a
  // waiting one, only ask and delegate into an approved one.
  function effectiveOf(from, to) {
    if (!page.readable) return []
    return allowOn(countingLink(linkOf(from, to)), from, to, page.quarantine.concat(page.heldApart), page.appIds, page.heldIds)
  }
  // A link changed outside these pages carries what the person last confirmed
  // until they answer (daemon/hold.py): FROM>TO -> what that was, in the
  // report's words, which are these.
  readonly property var heldLinks: {
    var out = {}
    waiting.mine.forEach(function(r) { if (r.kind === "link") out[String(r.id).slice(5)] = String(r.was) })
    return out
  }
  readonly property var heldApart: waiting.mine.filter(function(r) { return r.kind === "quarantine" }).map(function(r) { return r.who })
  readonly property var abilityWords: ({ ask: "ask", delegate: "give work", message: "message", pass: "pass you on" })
  // A field of an agent's, as it counts: what the report says it was, in its
  // words, and the least there is for an agent nobody confirmed. What the
  // controls show and save stays `saved`.
  readonly property var fieldWords: ({ collaboration: { "off": "off", "asks you first": "ask", "says so first": "announce", "without asking": "allow" },
                                       chatSearch: { "none": "off", "its own": "own", "every saved chat": "all" },
                                       acceptsWork: { "off": false, "on": true } })
  readonly property var leastOf: ({ collaboration: "off", chatSearch: "off", acceptsWork: false })
  readonly property var heldFields: {
    var out = Object.create(null)      // an agent may be called "constructor"
    waiting.mine.forEach(function(r) {
      if (r.kind === "agent") out[r.who] = ""
      else if (page.fieldWords[r.kind] !== undefined) out[r.who + ":" + r.kind] = String(r.was)
    })
    return out
  }
  function countsAs(id, field, saved) {
    if (page.heldFields[id] !== undefined) return page.leastOf[field]
    var was = page.heldFields[id + ":" + field]
    if (was === undefined) return saved
    var word = page.fieldWords[field][was]
    return word === undefined ? page.leastOf[field] : word
  }
  function countingLink(l) {
    var was = l ? page.heldLinks[l.from + ">" + l.to] : undefined
    if (was === undefined) return l
    var words = was.split(", ")
    return Object.assign({}, l, { stored: l.allow.slice(), allow: l.allow.filter(function(a) { return words.indexOf(page.abilityWords[a]) >= 0 }),
                                  askFirst: l.askFirst || words.indexOf("asking you first") >= 0 })
  }
  // The same rule on lists handed in, so what is drawn can be worked out from
  // the saved lists alone (drawPlan below).
  function allowOn(l, from, to, q, apps, held) {
    if (!l || from === to || q.indexOf(from) >= 0) return []
    if (apps.indexOf(from) >= 0 || held.indexOf(from) >= 0 || held.indexOf(to) >= 0) return []
    var allow = l.allow.slice()
    if (q.indexOf(to) >= 0) allow = allow.filter(function(a) { return page.intoQuarantine.indexOf(a) >= 0 })
    if (apps.indexOf(to) >= 0) allow = allow.filter(function(a) { return page.intoApp.indexOf(a) >= 0 })
    return allow
  }

  // --- what is drawn: one pure function (node EM) ---------------------------------
  // The drawing may never say more than the saved links. Everything on the map
  // -- every line, every team outline, what each one carries -- is worked out
  // here from `crewLinks`, the quarantine and the teams, and from nothing else;
  // tests/test_crew_links.py runs it in node over every shape of list.
  //
  // An endpoint is an agent's id or "team:" + the team's name (an id has no
  // colon). A team is drawn only with two or more members who are not
  // quarantined (a quarantined agent sits in its zone, and the team keeps it
  // saved); an agent is in one team, the first that names it.
  //
  //  - A team's outline is `complete` only while EVERY pair inside is linked
  //    both ways, carrying the same and with the same ask-first; then it
  //    stands for every link between its members and says what they carry.
  //    Otherwise it is only a group and every link inside is drawn as its own.
  //  - A team line stands for a link EVERY member has to the same agent (or
  //    that agent has to every member), with the same abilities and ask-first.
  //    One member lacking it, or carrying something else, means no team line:
  //    each member's own link is drawn from its own box.
  //  - Two lines between the same two ends, one each way, are one line with an
  //    arrowhead at each end when both carry the same; otherwise two lines.
  //  - Two teams are one line when EVERY member of one is linked to EVERY
  //    member of the other, all the same.
  //  - A link that carries nothing now is drawn dashed. The same rules make it
  //    one team line, when every link under it carries nothing now and is saved
  //    the same; `saved` is what each would carry.
  // What a link carries is what it does now (allowOn): never more than saved.
  function sigOf(allow, askFirst) { return allow.join(",") + (askFirst ? "!" : "") }
  function teamEnd(name) { return "team:" + name }
  function isTeamEnd(e) { return typeof e === "string" && e.indexOf("team:") === 0 }
  // The way every member's link to `other` (or from it) reads, or null when
  // any member lacks it or its link reads otherwise. Links that carry nothing
  // now agree only when they are saved the same too.
  function agreedSig(members, other, out, dmap) {
    var first = null
    var all = members.every(function(m) {
      var d = dmap[out ? m + ">" + other : other + ">" + m]
      if (!d || d.consumed) return false
      var sig = d.allow.length ? d.sig : "nothing:" + sigOf(d.saved, d.askFirst)
      if (first === null) first = sig
      return sig === first
    })
    return all ? first : null
  }
  // The same for the pairs inside a team, every ordered pair.
  function outlineSig(members, dmap) {
    var first = null
    var all = members.every(function(a) {
      return members.every(function(b) {
        if (a === b) return true
        var d = dmap[a + ">" + b]
        if (!d || d.allow.length === 0) return false
        if (first === null) first = d.sig
        return d.sig === first
      })
    })
    return all ? first : null
  }
  function drawPlan(links, quarantine, teams, apps, held, ids) {
    var dmap = {}, dl = [], i, j, k
    for (i = 0; i < links.length; i++) {
      var l = links[i]
      if (ids.indexOf(l.from) < 0 || (ids.indexOf(l.to) < 0 && apps.indexOf(l.to) < 0)) continue
      var got = allowOn(l, l.from, l.to, quarantine, apps, held)
      var d = { from: l.from, to: l.to, allow: got, askFirst: l.askFirst === true,
                saved: (l.stored || l.allow).slice().sort(), sig: sigOf(got, l.askFirst === true), consumed: false }
      dmap[d.from + ">" + d.to] = d
      dl.push(d)
    }
    // The teams that can be drawn.
    var owner = Object.create(null), names = Object.create(null), tl = []
    for (i = 0; i < (teams || []).length; i++) {
      var t = teams[i]
      if (!t || typeof t.name !== "string" || !Array.isArray(t.members) || names[t.name]) continue
      names[t.name] = true
      var m = [], whole = t.whole !== false
      for (j = 0; j < t.members.length; j++) {
        var id = t.members[j]
        if (typeof id !== "string") { whole = false; continue }
        if (m.indexOf(id) >= 0) continue
        if (ids.indexOf(id) >= 0 && quarantine.indexOf(id) < 0 && !owner[id]) m.push(id)
        else whole = false
      }
      if (m.length < 2) continue
      for (j = 0; j < m.length; j++) owner[m[j]] = t.name
      // Every saved member must be here to speak for the team. One that is
      // quarantined, in an earlier team, no agent or malformed makes it a group.
      tl.push({ name: t.name, members: m, whole: whole, complete: false, allow: [], askFirst: false })
    }
    var lines = []
    // Inside a team: replaced by the outline only while it is true of every pair.
    for (i = 0; i < tl.length; i++) {
      if (!tl[i].whole) continue
      var inner = outlineSig(tl[i].members, dmap)
      if (inner === null) continue
      var one = dmap[tl[i].members[0] + ">" + tl[i].members[1]]
      tl[i].complete = true
      tl[i].allow = one.allow.slice()
      tl[i].askFirst = one.askFirst
      for (j = 0; j < tl[i].members.length; j++)
        for (k = 0; k < tl[i].members.length; k++)
          if (j !== k) dmap[tl[i].members[j] + ">" + tl[i].members[k]].consumed = true
    }
    // One line for the links in `pairs`, which all read the same.
    function joined(from, to, pairs) {
      pairs.forEach(function(p) { dmap[p.from + ">" + p.to].consumed = true })
      var first = dmap[pairs[0].from + ">" + pairs[0].to], idle = first.allow.length === 0
      lines.push({ from: from, to: to, sig: first.sig, allow: first.allow.slice(), askFirst: first.askFirst, inert: idle,
                   saved: idle ? first.saved.slice() : first.allow.slice(), links: pairs })
    }
    // Outline to outline: every member of one to every member of the other.
    for (i = 0; i < tl.length; i++)
      for (j = 0; j < tl.length; j++) {
        if (i === j || !tl[i].whole || !tl[j].whole) continue
        var sigs = tl[i].members.map(function(a) { return agreedSig(tl[j].members, a, false, dmap) })
        if (sigs[0] === null || !sigs.every(function(g) { return g === sigs[0] })) continue
        var across = []
        tl[i].members.forEach(function(a) { tl[j].members.forEach(function(b) { across.push({ from: a, to: b }) }) })
        joined(teamEnd(tl[i].name), teamEnd(tl[j].name), across)
      }
    // From the outline: a link every member has to one agent, or one agent has to every member.
    var every = ids.concat(apps)
    for (i = 0; i < tl.length; i++) {
      if (!tl[i].whole) continue
      var mem = tl[i].members
      for (j = 0; j < every.length; j++) {
        var x = every[j]
        if (mem.indexOf(x) >= 0) continue
        for (k = 0; k < 2; k++) {
          var out = k === 0
          if (!out && ids.indexOf(x) < 0) continue
          if (agreedSig(mem, x, out, dmap) === null) continue
          joined(out ? teamEnd(tl[i].name) : x, out ? x : teamEnd(tl[i].name),
                 mem.map(function(m) { return out ? { from: m, to: x } : { from: x, to: m } }))
        }
      }
    }
    // Every other link starts at its own agent's box.
    for (i = 0; i < dl.length; i++)
      if (!dl[i].consumed)
        lines.push({ from: dl[i].from, to: dl[i].to, sig: dl[i].sig, allow: dl[i].allow.slice(), askFirst: dl[i].askFirst,
                     inert: dl[i].allow.length === 0, links: [{ from: dl[i].from, to: dl[i].to }] })
    // One line for a two-way link when both ways carry the same.
    var byKey = Object.create(null), out2 = []
    for (i = 0; i < lines.length; i++) byKey[lines[i].from + ">" + lines[i].to] = lines[i]
    for (i = 0; i < lines.length; i++) {
      var L = lines[i]
      if (L.dropped) continue
      var R = byKey[L.to + ">" + L.from]
      L.two = false
      L.opposite = false
      if (R && !R.dropped) {
        if (!L.inert && !R.inert && L.sig === R.sig) { L.two = true; L.links = L.links.concat(R.links); R.dropped = true }
        else L.opposite = true
      }
      L.key = L.from + ">" + L.to
      out2.push(L)
    }
    return { teams: tl, lines: out2, linkCount: dl.length }
  }
  function teamIn(plan, id) {
    for (var i = 0; i < plan.teams.length; i++)
      if (plan.teams[i].members.indexOf(id) >= 0) return plan.teams[i]
    return null
  }
  function teamNamed(plan, name) {
    for (var i = 0; i < plan.teams.length; i++)
      if (plan.teams[i].name === name) return plan.teams[i]
    return null
  }
  // Selecting an agent (or a team) keeps bright what applies to it: its own
  // lines and every team line of a team it is in. { lines, nodes, teams } as
  // lists, or null when nothing is focused (a line, or nothing, is selected).
  function focusOn(plan, sel) {
    if (!sel) return null
    var ids = [], tnames = [], t
    if (sel.kind === "agent") {
      ids = [sel.id]
      t = teamIn(plan, sel.id)
      if (t) tnames = [t.name]
    } else if (sel.kind === "team") {
      t = teamNamed(plan, sel.name)
      if (!t) return null
      ids = t.members.slice()
      tnames = [t.name]
    } else return null
    var lines = [], nodes = ids.slice(), tms = tnames.slice()
    function mine(e) { return isTeamEnd(e) ? tnames.indexOf(e.slice(5)) >= 0 : ids.indexOf(e) >= 0 }
    for (var i = 0; i < plan.lines.length; i++) {
      var L = plan.lines[i]
      if (!mine(L.from) && !mine(L.to)) continue
      lines.push(L.key)
      var ends = [L.from, L.to]
      for (var j = 0; j < 2; j++) {
        if (isTeamEnd(ends[j])) {
          if (tms.indexOf(ends[j].slice(5)) < 0) tms.push(ends[j].slice(5))
        } else if (nodes.indexOf(ends[j]) < 0) nodes.push(ends[j])
      }
    }
    for (var n = 0; n < tms.length; n++) {
      var tt = teamNamed(plan, tms[n])
      for (var q = 0; tt && q < tt.members.length; q++) if (nodes.indexOf(tt.members[q]) < 0) nodes.push(tt.members[q])
    }
    // An outline holding a bright agent is bright, as the container it is in.
    for (var c = 0; c < plan.teams.length; c++) {
      if (tms.indexOf(plan.teams[c].name) >= 0) continue
      if (plan.teams[c].members.some(function(id) { return nodes.indexOf(id) >= 0 })) tms.push(plan.teams[c].name)
    }
    return { lines: lines, nodes: nodes, teams: tms }
  }
  function reachOf(id) {
    var out = []
    for (var i = 0; i < page.links.length; i++) {
      var l = page.links[i]
      if (l.from !== id) continue
      var got = effectiveOf(id, l.to)
      if (got.length) out.push({ id: l.to, allow: got })
    }
    return out
  }
  function reachedBy(id) {
    var out = []
    for (var i = 0; i < page.links.length; i++) {
      var l = page.links[i]
      if (l.to !== id) continue
      var got = effectiveOf(l.from, id)
      if (got.length) out.push({ id: l.from, allow: got })
    }
    return out
  }
  function reachWords(list) {
    if (!list.length) return "nobody"
    return list.map(function(r) { return page.labelOf(r.id) + " (" + r.allow.join(", ") + ")" }).join(" · ")
  }

  // "Theo → Sora: delegate · asks you first (link) · announces (Theo's level)"
  function effectiveLineOn(from, to, links, q) {
    var head = labelOf(from) + " → " + labelOf(to) + ": "
    if (!page.readable) return head + "nothing, the crew links can't be read"
    var l = null
    for (var i = 0; i < links.length; i++) if (links[i].from === from && links[i].to === to) l = links[i]
    if (!l) return head + "no link"
    if (q.indexOf(from) >= 0) return head + "nothing, " + labelOf(from) + " is quarantined"
    if (isAppLike(from)) return head + "nothing, " + labelOf(from) + " is an application agent and starts nothing"
    if (page.heldIds.indexOf(to) >= 0) return head + "nothing, " + labelOf(to) + " is waiting for approval on the Application Agents tab"
    if (page.heldApart.indexOf(from) >= 0) return head + "nothing, " + labelOf(from) + " stays in quarantine until you confirm it was let out"
    var waits = page.heldLinks[from + ">" + to] !== undefined ? " · the rest of this link waits for you to confirm it" : ""
    l = countingLink(l)
    if (waits !== "" && !l.allow.length) return head + "nothing until you confirm it: it was changed outside this page"
    if (page.isFocusedApp(to)) return head + "nothing, " + labelOf(to) + " may be asked only by you" + (page.canOpen(to) ? ": “Let my agents ask it anyway” is off" : "")
    q = q.concat(page.heldApart)
    var got = allowOn(l, from, to, q, page.appIds, page.heldIds)
    if (!got.length) return head + (l.allow.length ? "nothing that may go into quarantine" : "allows nothing")
    // Questions only, said here as in who it reaches.
    var other = contextOf(to), asksOnly = other !== null && !page.countsAs(to, "acceptsWork", other.acceptsWork)
    if (asksOnly) got = got.filter(function(x) { return x !== "delegate" && x !== "pass" })
    if (!got.length) return head + "nothing, " + labelOf(to) + " takes questions only"
    var level = levelOf(from)
    var who = labelOf(from) + "'s level"
    if (level === "off") return head + "nothing, " + labelOf(from) + "'s collaboration is off"
    var bits = [got.join(", ")]
    if (q.indexOf(to) >= 0) bits.push(labelOf(to) + " is quarantined: the brief alone")
    if (page.appIds.indexOf(to) >= 0 && l.allow.length > got.length) bits.push("only ask and delegate go into an application agent")
    if (asksOnly) bits.push(labelOf(to) + " takes questions only")
    if (isOff(to)) bits.push(labelOf(to) + " is switched off")
    if (l.askFirst)
      bits.push("asks you first (link" + (trustOf(from) === "trusted" ? "; advisory, " + labelOf(from) + " is Trusted" : "") + ")")
    bits.push(level === "ask" ? "asks you first (" + who + ")"
              : level === "announce" ? "announces (" + who + ")"
              : "goes quietly (" + who + ")")
    return head + bits.join(" · ") + waits
  }
  function effectiveLine(from, to) { return effectiveLineOn(from, to, page.links, page.quarantine) }

  // --- what a write is ---------------------------------------------------------
  // Each returns the whole new list; nothing here writes.
  // crew_links.everyone: every ordered pair, application agents (approved
  // and waiting) left out at either end, so one is only ever linked on
  // purpose.
  function everyoneLinks(list, apps, held) {
    var skip = (apps || []).concat(held || [])
    var ids = list.filter(function(a, i) { return list.indexOf(a) === i && validId(a) && skip.indexOf(a) < 0 })
    var out = []
    for (var i = 0; i < ids.length; i++)
      for (var j = 0; j < ids.length; j++)
        if (i !== j) out.push({ from: ids[i], to: ids[j], allow: page.abilities.slice(), askFirst: false })
    return out
  }
  function copyLinks() {
    return page.links.map(function(l) { return { from: l.from, to: l.to, allow: l.allow.slice(), askFirst: l.askFirst } })
  }
  function withLink(from, to) {
    var out = copyLinks()
    if (from === to || !validId(from) || !validId(to) || linkOf(from, to)) return out
    // Nothing leaves an application agent, and nothing new goes to a waiting one.
    if (isAppLike(from) || page.heldIds.indexOf(to) >= 0) return out
    // A new line carries `ask`, as a link drawn on the map (M9) will.
    out.push({ from: from, to: to, allow: ["ask"], askFirst: false })
    return out
  }
  function withAbility(from, to, ability, on) {
    return copyLinks().map(function(l) {
      return l.from === from && l.to === to ? abilityTweaked(l, ability, on) : l
    })
  }
  // One copied link with one ability on or off, but never more than a link may
  // carry: nothing but ask and delegate into an application agent, and a saved
  // link into a waiting one is only narrowed (crew_links: it is carried, not new).
  function abilityTweaked(l, ability, on) {
    if (on && isAppLike(l.to) && page.intoApp.indexOf(ability) < 0) return l
    if (on && page.heldIds.indexOf(l.to) >= 0 && l.allow.indexOf(ability) < 0) return l
    var allow = l.allow.filter(function(a) { return a !== ability })
    if (on) allow.push(ability)
    l.allow = page.abilities.filter(function(a) { return allow.indexOf(a) >= 0 })
    return l
  }
  function withAskFirst(from, to, on) {
    return copyLinks().map(function(l) {
      return l.from === from && l.to === to ? askFirstTweaked(l, on) : l
    })
  }
  function askFirstTweaked(l, on) {
    if (!(on !== true && page.heldIds.indexOf(l.to) >= 0)) l.askFirst = on === true
    return l
  }
  function withoutLink(from, to) {
    return copyLinks().filter(function(l) { return !(l.from === from && l.to === to) })
  }
  // Quarantining loses: every link out, and what a link in may not carry.
  // Releasing gives none of it back.
  function quarantineLoses(id) {
    var out = 0, trimmed = 0
    for (var i = 0; i < page.links.length; i++) {
      var l = page.links[i]
      if (l.from === id) out++
      else if (l.to === id && l.allow.some(function(a) { return page.intoQuarantine.indexOf(a) < 0 })) trimmed++
    }
    return { out: out, trimmed: trimmed }
  }
  function linksQuarantining(id) {
    return copyLinks().filter(function(l) { return l.from !== id }).map(function(l) {
      if (l.to === id) l.allow = l.allow.filter(function(a) { return page.intoQuarantine.indexOf(a) >= 0 })
      return l
    })
  }

  // A link the page would write must say no more than will happen: none out
  // of a quarantined agent, only ask and delegate into one. The validator
  // refuses anything else, so the page trims first -- what it drops counts
  // for nothing in the daemon already (crew_links.Crew.abilities), and
  // quarantining from the page always dropped it.
  // The same for application agents: none out of one, approved or waiting,
  // and only ask and delegate into one.
  function trimmed(list, held) {
    return list.filter(function(l) { return held.indexOf(l.from) < 0 && !isAppLike(l.from) }).map(function(l) {
      var c = { from: l.from, to: l.to, allow: l.allow.slice(), askFirst: l.askFirst === true }
      if (held.indexOf(l.to) >= 0) c.allow = c.allow.filter(function(a) { return page.intoQuarantine.indexOf(a) >= 0 })
      if (isAppLike(l.to)) c.allow = c.allow.filter(function(a) { return page.intoApp.indexOf(a) >= 0 })
      return c
    })
  }
  // What trimmed() would also take from a list that a gesture did not name: the
  // links it leaves as they are in the saved list but cannot keep (out of a
  // quarantined or application agent, or carrying more than may go into one).
  // `same(l)` says the entry is as it is now, so it was not named by the write.
  function trimLosses(list, q, same) {
    var out = []
    for (var i = 0; i < list.length; i++) {
      var l = list[i]
      if (!same(l)) continue
      var t = trimmed([l], q)
      if (!t.length) out.push({ from: l.from, to: l.to, why: q.indexOf(l.from) >= 0 ? "quarantined" : "application" })
      else if (t[0].allow.length < l.allow.length) out.push({ from: l.from, to: l.to, why: "narrowed" })
    }
    return out
  }
  function lossWords(losses) {
    var parts = losses.slice(0, 4).map(function(x) {
      var pair = labelOf(x.from) + " → " + labelOf(x.to)
      return x.why === "quarantined" ? pair + ", which can't be saved while " + labelOf(x.from) + " is quarantined"
           : x.why === "application" ? pair + ", which can't be saved because " + labelOf(x.from) + " is an application agent"
           : pair + ", which loses what can't go into " + labelOf(x.to)
    })
    return parts.join("; ") + (losses.length > 4 ? "; and " + (losses.length - 4) + " more" : "")
  }
  // "" when saving `next` takes nothing else with it, else why the gesture is refused.
  function writeLossNote(next) {
    var losses = trimLosses(next, page.quarantine, function(l) {
      var old = linkOf(l.from, l.to)
      return old !== null && JSON.stringify(old) === JSON.stringify(l)
    })
    return losses.length ? "Not saved: this would also drop " + lossWords(losses) + ". Delete or fix those links first." : ""
  }
  // "Also allow the reverse": the same abilities and ask-first, the other way.
  function withReverse(from, to) {
    var l = linkOf(from, to), out = copyLinks()
    if (!l || from === to || linkOf(to, from) || isAppLike(to)) return out
    out.push({ from: to, to: from, allow: l.allow.slice(), askFirst: l.askFirst === true })
    return out
  }


  // --- teams: what a write is -----------------------------------------------------
  // A team grants nothing. These build the list of teams (`crewTeams`, written by
  // writeTeams alone) and, where a gesture on a team means links, the whole new
  // list of links for commit() to check and save: one link per member.
  function validTeamName(n) {
    return typeof n === "string" && n.length >= 1 && n.length <= 40 && n.trim() !== "" && !/[\u0000-\u001f\u007f]/.test(n)
  }
  readonly property int teamsMax: 16
  // What is saved, read as the daemon is told to read it (G1 item 21): at most
  // sixteen teams, a name of 1 to 40 plain characters, members that are ids.
  function parseTeams(raw) {
    if (!Array.isArray(raw)) return []
    var out = [], names = []
    for (var i = 0; i < raw.length && out.length < page.teamsMax; i++) {
      var t = raw[i]
      if (!t || typeof t !== "object" || !validTeamName(t.name) || names.indexOf(t.name) >= 0 || !Array.isArray(t.members)) continue
      var m = t.members.filter(function(id, k) { return validId(id) && t.members.indexOf(id) === k })
      names.push(t.name)
      // `whole` is false when the saved team names something that is no agent id
      // (42, an empty string): the drawing then cannot speak for the team.
      out.push({ name: t.name, members: m, whole: t.members.every(validId) })
    }
    return out
  }
  function teamHolding(list, id) {
    for (var i = 0; i < list.length; i++) if (list[i].members.indexOf(id) >= 0) return list[i]
    return null
  }
  function freshTeamName(list) {
    for (var n = list.length + 1; n < list.length + 40; n++) {
      var name = "Team " + n
      if (!list.some(function(t) { return t.name === name })) return name
    }
    return "Team"
  }
  // A team of one is no team: dropped whenever a list is built.
  function teamsKept(list) {
    return list.filter(function(t) { return t.members.length >= 2 })
  }
  // `a` put with `b` (dragged onto it, or chosen from the keyboard): into b's
  // team, else b into a's, else a new team of the two. `target` is an agent's id
  // or "team:" + a team's name. { teams, name } -- name "" when nothing changed.
  function teamsTogether(list, a, target) {
    var copy = list.map(function(t) { return { name: t.name, members: t.members.slice() } })
    var into = null
    if (isTeamEnd(target)) {
      for (var i = 0; i < copy.length; i++) if (copy[i].name === target.slice(5)) into = copy[i]
      if (!into) return { teams: list, name: "" }
    } else {
      if (target === a) return { teams: list, name: "" }
      into = teamHolding(copy, target)
    }
    var mine = teamHolding(copy, a)
    if (into && mine === into) return { teams: list, name: "" }
    if (!into && mine && !isTeamEnd(target)) {
      mine.members.push(target)
      return { teams: teamsKept(copy), name: mine.name }
    }
    if (into) {
      if (mine) mine.members = mine.members.filter(function(id) { return id !== a })
      into.members.push(a)
      return { teams: teamsKept(copy), name: into.name }
    }
    if (copy.length >= page.teamsMax) return { teams: list, name: "" }
    var name = freshTeamName(copy)
    copy.push({ name: name, members: [target, a] })
    return { teams: copy, name: name }
  }
  function teamsWithout(list, id) {
    return teamsKept(list.map(function(t) { return { name: t.name, members: t.members.filter(function(m) { return m !== id }) } }))
  }
  function teamsRenamed(list, from, to) {
    if (!validTeamName(to) || (to !== from && list.some(function(t) { return t.name === to }))) return list
    return list.map(function(t) { return { name: t.name === from ? to : t.name, members: t.members.slice() } })
  }
  function teamsDisbanded(list, name) {
    return list.filter(function(t) { return t.name !== name }).map(function(t) { return { name: t.name, members: t.members.slice() } })
  }

  // Link the outline: one link from each member (new, carrying ask, as a line
  // drawn from an agent does), none where a member has one already, none from a
  // member that starts nothing. Whatever is left out is not an error: the
  // drawing then shows each member's own line.
  function withTeamLink(members, to) {
    var out = copyLinks()
    if (!validId(to) || page.heldIds.indexOf(to) >= 0) return out
    for (var i = 0; i < members.length; i++) {
      var m = members[i]
      if (m === to || !validId(m) || isAppLike(m) || isQuarantined(m) || linkOf(m, to)) continue
      out.push({ from: m, to: to, allow: ["ask"], askFirst: false })
    }
    return out
  }
  // One link from `from` to each member of a team: the line drawn onto an outline.
  function withLinkIntoTeam(from, members) {
    var out = copyLinks()
    if (!validId(from) || isAppLike(from) || isQuarantined(from)) return out
    for (var i = 0; i < members.length; i++) {
      var m = members[i]
      if (m === from || !validId(m) || page.heldIds.indexOf(m) >= 0 || linkOf(from, m)) continue
      out.push({ from: from, to: m, allow: ["ask"], askFirst: false })
    }
    return out
  }
  // The links a team line stands for, set together (ability, ask first) or taken away.
  function withLineAbility(pairs, ability, on) {
    return copyLinks().map(function(l) {
      return pairs.some(function(p) { return p.from === l.from && p.to === l.to }) ? abilityTweaked(l, ability, on) : l
    })
  }
  function withLineAskFirst(pairs, on) {
    return copyLinks().map(function(l) {
      return pairs.some(function(p) { return p.from === l.from && p.to === l.to }) ? askFirstTweaked(l, on) : l
    })
  }
  function withoutLinks(pairs) {
    return copyLinks().filter(function(l) { return !pairs.some(function(p) { return p.from === l.from && p.to === l.to }) })
  }
  // Putting an agent into a team offers it the team's links: each line that
  // leaves the outline (a link every member has), as the agent's own, where it
  // has none to that agent yet. Worked out from the drawing before it joined.
  function offerFor(plan, links, name, agent, quarantine, apps, held) {
    var out = []
    if (quarantine.indexOf(agent) >= 0 || apps.indexOf(agent) >= 0 || held.indexOf(agent) >= 0) return out
    for (var i = 0; i < plan.lines.length; i++) {
      var L = plan.lines[i]
      if (L.from !== teamEnd(name) || L.allow.length === 0) continue
      // A line to another team is a link to each agent in it.
      var into = isTeamEnd(L.to) ? teamNamed(plan, L.to.slice(5)).members : [L.to]
      into.forEach(function(to) {
        if (to === agent || held.indexOf(to) >= 0 || links.some(function(l) { return l.from === agent && l.to === to })) return
        out.push({ from: agent, to: to, allow: L.allow.slice(), askFirst: L.askFirst })
      })
    }
    return out
  }
  // The offer as the saved lists make it now: the team's drawing without the
  // agent, its links as saved. Worked out when it is shown and again when it is
  // taken, never kept from the moment the agent joined.
  function offerNow(links, quarantine, teams, apps, held, ids, name, agent) {
    var before = drawPlan(links, quarantine, teamsWithout(teams, agent), apps, held, ids)
    if (!teamNamed(before, name)) return []
    return offerFor(before, links, name, agent, quarantine, apps, held)
  }
  function withLinksAdded(adds) {
    var out = copyLinks()
    for (var i = 0; i < adds.length; i++)
      if (!linkOf(adds[i].from, adds[i].to) && !out.some(function(l) { return l.from === adds[i].from && l.to === adds[i].to }))
        out.push({ from: adds[i].from, to: adds[i].to, allow: adds[i].allow.slice(), askFirst: adds[i].askFirst === true })
    return out
  }

  // --- the only way anything is saved ---------------------------------------
  // Every edit: the whole of both lists as they should be, queued; each is
  // checked by `agentvoice crew check` (stdin, one JSON line) and saved only
  // if the daemon's validator takes it. A refusal drops the queue -- every
  // later edit was built on the refused one -- and says why.
  property var queue: []
  property string saveNote: ""
  readonly property bool saving: queue.length > 0
  // What the saved pair was when the queued edits were built on it (canonical
  // JSON). Each edit is applied only while the saved pair is still that:
  // anything written underneath in between -- another window, an agent,
  // `omarchy bar set` -- would otherwise be overwritten by a snapshot taken
  // before it, a release undone by an unrelated edit (Codex review of M9).
  property string expectSaved: ""
  function savedPair() {
    return page.s.crewCanon(rawOf("crewLinks")) + "|" + page.s.crewCanon(rawOf("crewQuarantine"))
  }
  // UTF-8 bytes of a string, as Python's .encode() counts them.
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
  // What `agentvoice crew check` is sent: the new pair and the saved one.
  function checkBody(links, quarantine) {
    return JSON.stringify({ crewLinks: links, crewQuarantine: quarantine,
                            saved: { crewLinks: rawOf("crewLinks"), crewQuarantine: rawOf("crewQuarantine") } }) + "\n"
  }
  // "" when a pair can be checked and written, else why not. With 704 links
  // of 48-character ids and every ability the list alone is 123,905 bytes:
  // past what `omarchy bar set` takes; and the check, which is sent the saved
  // list too, takes half of that.
  function tooLong(links, quarantine) {
    if (checkBody(links, quarantine).length > page.checkMax)
      return "the links are too many to check at once (the check reads at most " + page.checkMax / 1024 + " KiB, the saved links counted too); delete some"
    if (byteLength(JSON.stringify(links)) > page.writeMax)
      return "the links are " + Math.ceil(byteLength(JSON.stringify(links)) / 1024) + " KiB, more than can be saved (" + page.writeMax / 1024 + " KiB); delete some"
    return ""
  }
  function commit(links, quarantine, what) {
    page.lastAction = what
    page.saveNote = ""
    var trimmedLinks = trimmed(links, quarantine)
    var big = tooLong(trimmedLinks, quarantine)
    if (big !== "") { page.saveNote = "Not saved: " + big + "."; return }
    if (!page.queue.length) page.expectSaved = savedPair()
    page.queue = page.queue.concat([{ crewLinks: trimmedLinks, crewQuarantine: quarantine.slice(), what: what }])
    nextCheck()
  }
  // Not while a crew list this page saved is still unconfirmed: the check
  // compares the pair this page believes is saved with the file on disk
  // (Codex review of M9, pass 2), and until the store has read its own
  // write back the file may be behind this page by exactly that save. The
  // store keeps a key in `pending` until shell.json agrees (or the write
  // fails, or its deadline passes); its `busy` drops for a moment between
  // two queued writes, which made the slow-write preview refuse itself.
  function crewSettling() {
    var p = page.s.store.pending || {}
    return p.crewLinks !== undefined || p.crewQuarantine !== undefined
  }
  function nextCheck() {
    if (!page.queue.length || checker.running || checker.head !== null || crewSettling()) return
    var head = page.queue[0]
    checker.head = head
    checker.launched = false
    checker.out = ""
    checker.gotOut = false
    checker.gotExit = false
    checker.code = -1
    checker.pending = checkBody(head.crewLinks, head.crewQuarantine)
    checker.running = true
  }
  // Saved only on exit status 0 *and* {"ok": true, both lists}: a checker
  // that printed yes and then failed has not said yes (Codex review of M9).
  function checked(head, out, code) {
    if (!page.queue.length || head !== page.queue[0]) return
    var d = null
    try { d = JSON.parse(String(out).trim().split("\n").pop()) } catch (e) { d = null }
    if (code !== 0 || !d || d.ok !== true || !Array.isArray(d.crewLinks) || !Array.isArray(d.crewQuarantine)) {
      refused(d && d.ok === false && typeof d.why === "string" && d.why !== "" ? d.why : "the crew links could not be checked")
      return
    }
    if (savedPair() !== page.expectSaved) {
      refused("the crew links changed outside Settings while this was being saved, so it was not; what is shown now is what is saved")
      return
    }
    page.queue = page.queue.slice(1)
    applyChecked(d.crewLinks, d.crewQuarantine)
    page.expectSaved = page.s.crewCanon(d.crewLinks) + "|" + page.s.crewCanon(d.crewQuarantine)
    nextCheck()
  }
  function refused(why) {
    page.saveNote = "Not saved: " + String(why).slice(0, 300) + "."
    page.queue = []
    page.pendingQuarantine = ""
  }
  // What the validator took. Quarantine first, so the daemon holds the
  // agent apart before its links change; a list that did not change is not
  // written at all.
  function applyChecked(links, quarantine) {
    var c = page.s.cfg || {}
    if (page.s.crewCanon(quarantine) !== page.s.crewCanon(c.crewQuarantine === undefined ? [] : c.crewQuarantine))
      writeQuarantine(quarantine)
    if (page.s.crewCanon(links) !== page.s.crewCanon(c.crewLinks === undefined ? [] : c.crewLinks))
      writeLinks(links)
  }
  function writeLinks(list) {
    page.s.crewOwnWrite(list, null)
    page.s.put("crewLinks", list)
  }
  function writeQuarantine(list) {
    page.s.crewOwnWrite(null, list)
    page.s.put("crewQuarantine", list)
  }
  // `crewTeams` (G1 items 20, 21): the person's groups, drawn on the map and
  // granting nothing. This is the only place it is written. What is drawn comes
  // from drawPlan, which draws a team only while its links make it true.
  readonly property var teams: parseTeams(page.s.setting("crewTeams", []))
  function writeTeams(list) {
    page.s.put("crewTeams", list)
  }
  // What the map draws, from the saved lists alone: an edit waiting for the check
  // is not drawn (the page says it is checking), so the map never says more than
  // what is saved.
  readonly property var savedLinks: page.readLinks.links || []
  readonly property var savedQuarantine: page.readQuarantine.ids || []
  // Drawn as what counts: a link that waits is dashed like any that carries
  // nothing now, and one let out of quarantine outside these pages is still in.
  readonly property var countingLinks: page.savedLinks.map(countingLink)
  readonly property var countingQuarantine: page.savedQuarantine.concat(page.heldApart)
  readonly property var plan: drawPlan(page.countingLinks, page.countingQuarantine, page.teams, page.appIds, page.inertIds, page.ids)
  readonly property var spotlight: focusOn(page.plan, page.selected)
  Connections {
    target: page.s.store
    function onPendingChanged() { if (!page.crewSettling()) page.nextCheck() }
  }
  Process {
    id: checker
    property var head: null
    property string pending: ""
    property bool launched: false
    // The answer is judged once both the output and the exit status are in,
    // whichever arrives last.
    property string out: ""
    property bool gotOut: false
    property bool gotExit: false
    property int code: -1
    function settle() {
      if (!checker.gotOut || !checker.gotExit || checker.head === null) return
      var h = checker.head
      checker.head = null
      page.checked(h, checker.out, checker.code)
    }
    command: ["agentvoice", "crew", "check"]
    stdinEnabled: true
    onStarted: { checker.launched = true; write(checker.pending); checker.pending = "" }
    onExited: function(exitCode) { checker.code = exitCode; checker.gotExit = true; checker.settle() }
    // `running` going false, not onExited: a spawn that never started emits
    // no exit, and an edit that saved nothing must say so.
    onRunningChanged: {
      if (running) return
      if (!launched && checker.head !== null) {
        var h = checker.head
        checker.head = null
        if (page.queue.length && h === page.queue[0]) page.refused("the agentvoice command could not be run, so the links could not be checked")
      }
      // The next edit waiting, if any: its turn comes when this process has
      // gone, not when its output ended, while it was still running.
      Qt.callLater(page.nextCheck)
    }
    stdout: StdioCollector {
      onStreamFinished: { checker.out = text; checker.gotOut = true; checker.settle() }
    }
  }

  // The edits. Quarantining and deleting come from a confirmation only
  // (tests/test_confirms.py).
  function quarantineAgent(id) {
    if (!page.readable || isQuarantined(id)) return
    page.pendingQuarantine = ""
    commit(linksQuarantining(id), page.quarantine.concat([id]), "quarantine " + labelOf(id))
  }
  function releaseAgent(id) {
    if (!page.readable || !isQuarantined(id)) return
    commit(copyLinks(), page.quarantine.filter(function(q) { return q !== id }), "release " + labelOf(id))
  }
  function linkEveryone() {
    commit(everyoneLinks(page.ids.concat(page.appIds), page.appIds, page.heldIds), page.quarantine, "link everyone")
  }
  function removeLink(from, to) {
    commit(withoutLink(from, to), page.quarantine, "link delete " + labelOf(from) + " → " + labelOf(to))
  }
  function addLink(from, to) {
    if (!page.readable) return
    if (isQuarantined(from)) { page.saveNote = labelOf(from) + " is quarantined, so it starts nothing: no link from it."; return }
    if (isAppLike(from)) { page.saveNote = labelOf(from) + " is an application agent, so it starts nothing: links only go into one."; return }
    if (page.heldIds.indexOf(to) >= 0) { page.saveNote = labelOf(to) + " is waiting for approval on the Application Agents tab; link it once it is approved."; return }
    if (from === to || linkOf(from, to)) return
    commit(withLink(from, to), page.quarantine, "link add " + labelOf(from) + " → " + labelOf(to))
  }
  function setAbility(from, to, ability, on) {
    commit(withAbility(from, to, ability, on), page.quarantine, "link " + ability + (on ? " on " : " off ") + labelOf(from) + " → " + labelOf(to))
  }
  function setAskFirst(from, to, on) {
    commit(withAskFirst(from, to, on), page.quarantine, "ask first " + (on ? "on " : "off ") + labelOf(from) + " → " + labelOf(to))
  }
  function addReverse(from, to) {
    if (!page.readable || isQuarantined(to) || linkOf(to, from)) return
    commit(withReverse(from, to), page.quarantine, "link reverse " + labelOf(to) + " → " + labelOf(from))
  }
  // The outline linked to an agent: one link per member (withTeamLink).
  function linkTeam(name, to) {
    var t = teamNamed(page.plan, name)
    if (!page.readable || !t || page.heldIds.indexOf(to) >= 0) return
    if (!t.whole) { page.saveNote = name + " is only a group while a member is quarantined or no agent here: link its agents one at a time."; return }
    if (t.members.indexOf(to) >= 0) { page.saveNote = "A team can't be linked to its own member."; return }
    var next = withTeamLink(t.members, to)
    if (next.length === page.links.length) return
    var lost = writeLossNote(next)
    if (lost !== "") { page.saveNote = lost; return }
    commit(next, page.quarantine, "link team " + name + " → " + labelOf(to) + ": " + (next.length - page.links.length) + " links")
  }
  // An agent's line drawn onto an outline: one link to each member.
  function linkIntoTeam(from, name) {
    var t = teamNamed(page.plan, name)
    if (!page.readable || !t) return
    if (isQuarantined(from)) { page.saveNote = labelOf(from) + " is quarantined, so it starts nothing: no link from it."; return }
    if (isAppLike(from)) { page.saveNote = labelOf(from) + " is an application agent, so it starts nothing: links only go into one."; return }
    var next = withLinkIntoTeam(from, t.members)
    if (next.length === page.links.length) return
    var lost = writeLossNote(next)
    if (lost !== "") { page.saveNote = lost; return }
    commit(next, page.quarantine, "link " + labelOf(from) + " → team " + name + ": " + (next.length - page.links.length) + " links")
  }
  function setLineAbility(line, ability, on) {
    var lost = writeLossNote(withLineAbility(line.links, ability, on))
    if (lost !== "") { page.saveNote = lost; return }
    commit(withLineAbility(line.links, ability, on), page.quarantine, "link " + ability + (on ? " on " : " off ") + endLabel(line.from) + " → " + endLabel(line.to))
  }
  function setLineAskFirst(line, on) {
    var lost = writeLossNote(withLineAskFirst(line.links, on))
    if (lost !== "") { page.saveNote = lost; return }
    commit(withLineAskFirst(line.links, on), page.quarantine, "ask first " + (on ? "on " : "off ") + endLabel(line.from) + " → " + endLabel(line.to))
  }
  // What deleting a team line deletes, fixed when the confirmation opens: the
  // exact pairs, and a key of those pairs as they are saved now. The delete
  // runs only if the line still has that key.
  function lineRemoval(line, links, q) {
    if (!line) return null
    var pairs = line.links.map(function(p) { return { from: p.from, to: p.to } })
    var held = pairs.map(function(p) {
      for (var i = 0; i < links.length; i++) if (links[i].from === p.from && links[i].to === p.to) return links[i]
      return null
    })
    // What the trim in commit() would take besides the named pairs, said up front.
    var left = links.filter(function(l) { return !pairs.some(function(p) { return p.from === l.from && p.to === l.to }) })
    var also = trimLosses(left, q, function() { return true })
    return { line: { from: line.from, to: line.to, links: pairs, allow: line.allow.slice(), askFirst: line.askFirst === true },
             pairs: pairs, also: also, key: JSON.stringify(held) + JSON.stringify(also) }
  }
  function removalQuestion(r) {
    if (!r) return ""
    var c = lineCover(r.line)
    return "Delete " + (c ? coverWords(c) : r.pairs.length + (r.pairs.length === 1 ? " link" : " links"))
           + (r.also.length ? ", and also drop " + lossWords(r.also) : "") + "?"
  }
  function removeTeamLine(asked) {
    if (!asked || page.saving) return
    var now = lineRemoval(selectedLine(), page.savedLinks, page.savedQuarantine)
    if (!now || now.key !== asked.key) {
      page.saveNote = "Not deleted: the links under this line changed while you were asked. Look at the line again."
      return
    }
    commit(withoutLinks(asked.pairs), page.quarantine, "team line delete " + endLabel(asked.line.from) + " → " + endLabel(asked.line.to))
  }
  // No links, as the question says, even where only the quarantine list was
  // unreadable: links nobody could use would work again. A quarantine that
  // can be read is kept.
  function clearUnreadable() {
    commit([], page.readQuarantine.ids === null ? [] : page.quarantine, "crew reset")
  }
  property string lastAction: ""

  // --- the map's own state: which view, what is selected, where boxes sit -----
  property string view: "map"
  // { kind: "link", from, to } or { kind: "agent", id }, or null.
  property var selected: null
  function select(sel) { page.selected = sel }
  function isSelectedLink(from, to) { return page.selected !== null && page.selected.kind === "link" && page.selected.from === from && page.selected.to === to }
  function isSelectedAgent(id) { return page.selected !== null && page.selected.kind === "agent" && page.selected.id === id }
  // An agent dropped in the quarantine zone, waiting for the confirm; and
  // where it stood before, to go back to on Cancel.
  property string pendingQuarantine: ""
  property var pendingFrom: null

  // Links whose two ends are both agents here: the ones that can be drawn.
  // The rest name an agent removed or renamed and are listed under the map.
  // Into an approved application agent counts: its box is in the sidebar.
  function drawable() { return page.links.filter(function(l) { return page.ids.indexOf(l.from) >= 0 && (page.ids.indexOf(l.to) >= 0 || page.appIds.indexOf(l.to) >= 0) }) }
  function known(id) { return page.ids.indexOf(id) >= 0 || page.isAppLike(id) }
  function strays() { return page.links.filter(function(l) { return !known(l.from) || !known(l.to) }) }
  // Links that name an application agent waiting for approval, or start at
  // one: kept as saved, counted for nothing.
  function waitingLinks() { return page.links.filter(function(l) { return known(l.from) && known(l.to) && !(drawable().indexOf(l) >= 0) }) }
  // "A D ?": what a line carries now, one letter each, "?" when it asks
  // you first, a dash when it carries nothing.
  readonly property var letters: ({ ask: "A", delegate: "D", message: "M", pass: "P" })
  function chipText(from, to) {
    var got = effectiveOf(from, to), l = linkOf(from, to)
    var t = got.length ? got.map(function(a) { return page.letters[a] }).join(" ") : "–"
    return t + (l && l.askFirst && got.length ? " ?" : "")
  }

  // Where each box sits, as fractions of the map (x across, y down, of its
  // centre). From the layout file; an agent with no spot, or one on the
  // wrong side of the zone for its quarantine, stands where the ring puts it.
  readonly property string layoutPath: (Quickshell.env("XDG_STATE_HOME") || (Quickshell.env("HOME") + "/.local/state")) + "/agentvoice/crew-layout.json"
  property var layout: ({})
  function parseLayout(text) {
    var out = {}
    if (typeof text !== "string" || text.length > 65536) return out
    var d
    try { d = JSON.parse(text) } catch (e) { return out }
    var spots = d && typeof d === "object" && d.spots && typeof d.spots === "object" && !Array.isArray(d.spots) ? d.spots : {}
    for (var k in spots) {
      var v = spots[k]
      if (!validId(k) || !v || typeof v !== "object") continue
      if (typeof v.x !== "number" || typeof v.y !== "number" || !isFinite(v.x) || !isFinite(v.y)) continue
      if (v.x < 0 || v.x > 1 || v.y < 0 || v.y > 1) continue
      out[k] = { x: v.x, y: v.y }
    }
    return out
  }
  // A team's block (its outline and the boxes in it) stands where it was put:
  // kept in the same file, by the team's name.
  property var teamLayout: ({})
  function parseTeamSpots(text) {
    var out = {}
    if (typeof text !== "string" || text.length > 65536) return out
    var d
    try { d = JSON.parse(text) } catch (e) { return out }
    var spots = d && typeof d === "object" && d.teams && typeof d.teams === "object" && !Array.isArray(d.teams) ? d.teams : {}
    for (var k in spots) {
      var v = spots[k]
      if (!validTeamName(k) || !v || typeof v !== "object") continue
      if (typeof v.x !== "number" || typeof v.y !== "number" || !isFinite(v.x) || !isFinite(v.y)) continue
      if (v.x < 0 || v.x > 1 || v.y < 0 || v.y > 1) continue
      out[k] = { x: v.x, y: v.y }
    }
    return out
  }
  function layoutText(spots, teamSpots) { return JSON.stringify({ version: 1, spots: spots, teams: teamSpots || {} }) + "\n" }
  function saveLayout() { layoutFile.setText(layoutText(page.layout, page.teamLayout)) }
  function saveSpot(id, fx, fy) {
    var l = Object.assign({}, page.layout)
    l[id] = { x: Math.round(Math.max(0, Math.min(1, fx)) * 10000) / 10000,
              y: Math.round(Math.max(0, Math.min(1, fy)) * 10000) / 10000 }
    page.layout = l
    saveLayout()
  }
  function forgetSpot(id) {
    var l = Object.assign({}, page.layout)
    delete l[id]
    page.layout = l
    saveLayout()
  }
  function saveTeamSpot(name, fx, fy) {
    var l = Object.assign({}, page.teamLayout)
    l[name] = { x: Math.round(Math.max(0, Math.min(1, fx)) * 10000) / 10000,
                y: Math.round(Math.max(0, Math.min(1, fy)) * 10000) / 10000 }
    page.teamLayout = l
    saveLayout()
  }
  FileView {
    id: layoutFile
    path: page.layoutPath
    printErrors: false
    property bool retried: false
    onLoaded: { page.layout = page.parseLayout(text()); page.teamLayout = page.parseTeamSpots(text()) }
    // The folder may not be there yet on a first save: made, then once more.
    onSaveFailed: if (!retried) { retried = true; mkdirLayout.running = true }
  }
  Process {
    id: mkdirLayout
    command: ["mkdir", "-p", page.layoutPath.replace(/\/[^\/]*$/, "")]
    onExited: page.saveLayout()
  }

  // The ring: agents not quarantined around the middle of the space above
  // the zone, the first at the top; quarantined ones in a row in the zone.
  function ringCentre(id, w, h, zoneH, boxW, boxH) {
    var top = h - zoneH
    if (isQuarantined(id) || id === page.pendingQuarantine) {
      var held = page.ids.filter(function(a) { return page.isQuarantined(a) || a === page.pendingQuarantine })
      var k = Math.max(0, held.indexOf(id))
      return Qt.point(w * (k + 1) / (held.length + 1), top + zoneH / 2 + 8)
    }
    var free = page.ids.filter(function(a) { return !page.isQuarantined(a) && a !== page.pendingQuarantine })
    var n = free.length, i = Math.max(0, free.indexOf(id))
    if (n <= 1) return Qt.point(w / 2, top / 2)
    var rx = Math.max(0, w / 2 - boxW / 2 - 10), ry = Math.max(0, top / 2 - boxH / 2 - 10)
    // Two side by side rather than one above the other; more from the top.
    var a = (n === 2 ? Math.PI : -Math.PI / 2) + 2 * Math.PI * i / n
    return Qt.point(w / 2 + rx * Math.cos(a), top / 2 + ry * Math.sin(a))
  }
  function centreOf(id, w, h, zoneH, boxW, boxH) {
    var held = isQuarantined(id) || id === page.pendingQuarantine
    var team = held ? null : teamIn(page.plan, id)
    if (team) return cellCentre(team, id, w, h, zoneH, boxW, boxH)
    var spot = page.layout[id]
    if (spot) {
      var x = spot.x * w, y = spot.y * h
      var inZone = y > h - zoneH
      if (inZone === held)
        return Qt.point(Math.max(boxW / 2, Math.min(w - boxW / 2, x)), Math.max(boxH / 2, Math.min(h - boxH / 2, y)))
    }
    if (!held && page.plan.teams.length > 0) {
      var at = shelf(w, h, zoneH, boxW, boxH).loose[id]
      if (at) return at
    }
    return ringCentre(id, w, h, zoneH, boxW, boxH)
  }

  // --- teams on the map: a block --------------------------------------------------
  // A team's boxes stand in one block, a grid inside its outline, and the block
  // moves as one: dragging any of them, or the outline itself. Where it stands is
  // kept by the team's name; with nothing kept, blocks and the agents in no team
  // are laid out in rows (the ring is for a map with no team).
  function blockSize(n, w, boxW, boxH) {
    var padX = Style.space(8), gapIn = Style.space(6), head = Style.space(26)
    var fit = Math.max(1, Math.floor((w - padX * 2 + gapIn) / (boxW + gapIn)))
    var cols = Math.max(1, Math.min(n === 4 ? 2 : 3, n, fit))
    var rows = Math.ceil(n / cols)
    return { cols: cols, rows: rows, padX: padX, gapIn: gapIn, head: head,
             w: cols * boxW + (cols - 1) * gapIn + padX * 2, h: head + rows * boxH + (rows - 1) * gapIn + padX }
  }
  function hasSpotAbove(id, h, zoneH) {
    var spot = page.layout[id]
    return !!spot && spot.y * h <= h - zoneH
  }
  // Default places: team blocks in rows from the top, then the agents in no team,
  // all centred in the space above the zone.
  function shelf(w, h, zoneH, boxW, boxH) {
    var top = h - zoneH, margin = Style.space(10), gap = Style.space(14), rowGap = Style.space(12)
    var out = { blocks: Object.create(null), loose: Object.create(null) }
    var rows = [], row = [], rowW = 0, i
    for (i = 0; i < page.plan.teams.length; i++) {
      var t = page.plan.teams[i]
      if (page.teamLayout[t.name] && page.teamLayout[t.name].y * h <= top) continue
      var sz = blockSize(t.members.length, w, boxW, boxH)
      if (row.length && rowW + gap + sz.w > w - margin * 2) { rows.push(row); row = []; rowW = 0 }
      rowW += (row.length ? gap : 0) + sz.w
      row.push({ t: t, sz: sz })
    }
    if (row.length) rows.push(row)
    var loose = page.ids.filter(function(a) {
      return !isQuarantined(a) && a !== page.pendingQuarantine && !teamIn(page.plan, a) && !hasSpotAbove(a, h, zoneH)
    })
    var per = Math.max(1, Math.floor((w - margin * 2 + gap) / (boxW + gap)))
    var lrows = loose.length ? Math.ceil(loose.length / per) : 0
    var inRow = lrows ? Math.ceil(loose.length / lrows) : 0
    var blocksH = 0
    for (i = 0; i < rows.length; i++) blocksH += Math.max.apply(null, rows[i].map(function(r) { return r.sz.h })) + (i ? gap : 0)
    var looseH = lrows ? lrows * boxH + (lrows - 1) * rowGap : 0
    // Blocks from the top, the agents in no team along the bottom, and room
    // between for the lines that run from one to the other.
    var y = rows.length && lrows ? margin : Math.max(margin, (top - blocksH - looseH) / 2)
    for (i = 0; i < rows.length; i++) {
      var rh = Math.max.apply(null, rows[i].map(function(r) { return r.sz.h }))
      var rw = rows[i].reduce(function(acc, r, k) { return acc + (k ? gap : 0) + r.sz.w }, 0)
      var x = (w - rw) / 2
      for (var k = 0; k < rows[i].length; k++) {
        out.blocks[rows[i][k].t.name] = Qt.point(x + rows[i][k].sz.w / 2, y + rh / 2)
        x += rows[i][k].sz.w + gap
      }
      y += rh + gap
    }
    if (rows.length && lrows) y = Math.max(y, top - margin - looseH)
    for (i = 0; i < lrows; i++) {
      var mine = loose.slice(i * inRow, (i + 1) * inRow)
      var lw = mine.length * boxW + (mine.length - 1) * gap
      for (var j = 0; j < mine.length; j++)
        out.loose[mine[j]] = Qt.point((w - lw) / 2 + boxW / 2 + j * (boxW + gap), y + boxH / 2)
      y += boxH + rowGap
    }
    return out
  }
  function blockCentre(t, w, h, zoneH, boxW, boxH) {
    var sz = blockSize(t.members.length, w, boxW, boxH), top = h - zoneH
    var spot = page.teamLayout[t.name]
    var c = spot && spot.y * h <= top ? Qt.point(spot.x * w, spot.y * h) : (shelf(w, h, zoneH, boxW, boxH).blocks[t.name] || Qt.point(w / 2, top / 2))
    return clampBlock(c.x, c.y, sz, w, top)
  }
  function clampBlock(x, y, sz, w, top) {
    return Qt.point(sz.w >= w ? w / 2 : Math.max(sz.w / 2, Math.min(w - sz.w / 2, x)),
                    sz.h >= top ? top / 2 : Math.max(sz.h / 2, Math.min(top - sz.h / 2, y)))
  }
  // The centre of one member's box, given where the block's centre is.
  function cellAt(t, id, bc, w, boxW, boxH) {
    var sz = blockSize(t.members.length, w, boxW, boxH), i = Math.max(0, t.members.indexOf(id))
    var col = i % sz.cols, row = Math.floor(i / sz.cols)
    return Qt.point(bc.x - sz.w / 2 + sz.padX + col * (boxW + sz.gapIn) + boxW / 2,
                    bc.y - sz.h / 2 + sz.head + row * (boxH + sz.gapIn) + boxH / 2)
  }
  function cellCentre(t, id, w, h, zoneH, boxW, boxH) {
    return cellAt(t, id, blockCentre(t, w, h, zoneH, boxW, boxH), w, boxW, boxH)
  }
  // An agent's box let go at (x, y), in map pixels: into the zone asks
  // first, out of it releases, anywhere else only moves it.
  function dropped(id, x, y, w, h, zoneH, before) {
    var inZone = y > h - zoneH
    if (inZone && !isQuarantined(id)) {
      if (!page.readable) return
      page.pendingFrom = before
      page.pendingQuarantine = id
      saveSpot(id, x / w, y / h)
      select({ kind: "agent", id: id })
      return
    }
    saveSpot(id, x / w, y / h)
    if (!inZone && isQuarantined(id)) releaseAgent(id)
  }
  function selectedLink() {
    var sel = page.selected
    return sel && sel.kind === "link" ? page.linkOf(sel.from, sel.to) : null
  }
  function selectedTeam() {
    var sel = page.selected
    return sel && sel.kind === "team" ? teamNamed(page.plan, sel.name) : null
  }
  // A line with an outline at one end is selected as a link between those ends
  // ("team:" + name for the outline).
  function selectedLine() {
    var sel = page.selected
    if (!sel || sel.kind !== "link" || !(isTeamEnd(sel.from) || isTeamEnd(sel.to))) return null
    for (var i = 0; i < page.plan.lines.length; i++) if (page.plan.lines[i].key === sel.from + ">" + sel.to) return page.plan.lines[i]
    return null
  }
  // A drawn line is the selected one when it stands for the selected link
  // (either way, for a line that is two-way) or is the selected team line.
  function isSelectedLine(L) {
    var sel = page.selected
    if (!sel || sel.kind !== "link") return false
    return L.key === sel.from + ">" + sel.to || L.links.some(function(p) { return p.from === sel.from && p.to === sel.to })
  }
  function selectLine(L) {
    page.select({ kind: "link", from: L.from, to: L.to })
  }
  // What a team line stands for, said by direction from the links it covers:
  // { team, other, toOther, fromOther } -- counts of covered links into the other
  // end and out of it. null for a line with no team end.
  function lineCover(L) {
    var team = isTeamEnd(L.from) ? L.from : (isTeamEnd(L.to) ? L.to : "")
    if (team === "") return null
    var other = team === L.from ? L.to : L.from, toOther = 0, fromOther = 0
    // Team to team: a two-way line covers as many links each way.
    if (isTeamEnd(other)) {
      var each = L.links.length / (L.two ? 2 : 1)
      return { team: team.slice(5), other: other, toOther: each, fromOther: L.two ? each : 0 }
    }
    for (var i = 0; i < L.links.length; i++) {
      if (L.links[i].to === other) toOther++
      else if (L.links[i].from === other) fromOther++
    }
    return { team: team.slice(5), other: other, toOther: toOther, fromOther: fromOther }
  }
  function coverWords(c) {
    var parts = []
    if (isTeamEnd(c.other)) {
      var there = c.other.slice(5)
      parts.push(c.toOther + " links from the agents in " + c.team + " to the agents in " + there + ", one for each pair")
      if (c.fromOther) parts.push(c.fromOther + " links from the agents in " + there + " to the agents in " + c.team + ", one for each pair")
      return parts.join(" and ")
    }
    if (c.toOther) parts.push(c.toOther + (c.toOther === 1 ? " link" : " links") + " from the agents in " + c.team + " to " + labelOf(c.other) + ", one each")
    if (c.fromOther) parts.push(c.fromOther + (c.fromOther === 1 ? " link" : " links") + " from " + labelOf(c.other) + " to the agents in " + c.team + ", one each")
    return parts.join(" and ")
  }
  // Why a dashed team line carries nothing: the reason its links share.
  function idleWhy(L) {
    var whys = L.links.map(function(p) {
      return effectiveLineOn(p.from, p.to, page.savedLinks, page.savedQuarantine).slice((labelOf(p.from) + " → " + labelOf(p.to) + ": ").length)
    })
    return whys.every(function(w) { return w === whys[0] }) ? whys[0] : "nothing as things stand"
  }
  // What a screen reader hears for a line, and the words for a team. Built from
  // the plan's own line, each direction said on its own: a two-way line is two
  // sentences, never "the same" with one side's wording for both.
  function lineSentence(L) {
    var c = lineCover(L)
    if (c === null) {
      var one = effectiveLineOn(L.from, L.to, page.savedLinks, page.savedQuarantine)
      return L.two ? one + " · " + effectiveLineOn(L.to, L.from, page.savedLinks, page.savedQuarantine) : one
    }
    var carry = L.inert ? idleWhy(L) : L.allow.join(", ") + (L.askFirst ? " · asks you first (link)" : "")
    return endLabel(L.from) + (L.two ? " ↔ " : " → ") + endLabel(L.to) + ": " + carry + " · " + coverWords(c)
  }
  function teamSentence(t) {
    return "Team " + t.name + ", " + t.members.length + " agents: " + t.members.map(labelOf).join(", ") + ". "
           + (t.complete ? "Every pair is linked both ways with " + (t.allow.join(", ")) + (t.askFirst ? ", asking you first" : "") + "."
              : !t.whole ? "A member is quarantined, in another team or no agent here, so this is only a group: its outline stands for none of the links."
                         : "Not every pair is linked the same way, so its outline stands for none of the links between them.")
           + " Enter selects it; arrow keys move it."
  }
  // "A D ?" for what a line or an outline carries.
  function carryText(allow, askFirst) {
    var t = allow.length ? allow.map(function(a) { return page.letters[a] }).join(" ") : "–"
    return t + (askFirst && allow.length ? " ?" : "")
  }
  function isTwoWay(from, to) {
    return page.plan.lines.some(function(L) {
      return L.two && L.links.some(function(p) { return p.from === from && p.to === to })
    })
  }
  // What an agent may be put with, from the keyboard: each team drawn and each
  // other voice agent that is in none and is not quarantined.
  function teamChoices(id) {
    var out = []
    for (var i = 0; i < page.plan.teams.length; i++)
      out.push({ value: teamEnd(page.plan.teams[i].name), label: "Join " + page.plan.teams[i].name })
    for (var j = 0; j < page.ids.length; j++) {
      var o = page.ids[j]
      if (o !== id && !isQuarantined(o) && !teamIn(page.plan, o)) out.push({ value: o, label: "Team up with " + labelOf(o) })
    }
    return out
  }
  // One agent's own three settings here, by the AgentContext of the agent
  // clicked. The defaults are left out of an entry.
  function writeAgent(a, field, value) {
    if (a.isMain) {
      switch (field) {
      case "collaboration": s.put("mainCollaboration", value); break
      case "acceptsWork": s.put("mainAcceptsWork", value); break
      case "chatSearch": s.put("mainChatSearch", value); break
      }
      return
    }
    if (a.index < 0) return
    switch (field) {
    case "collaboration": s.updateAgent(a.index, "collaboration", value === "announce" ? undefined : value); break
    case "acceptsWork": s.updateAgent(a.index, "acceptsWork", value ? undefined : false); break
    // "all" arrives only from ToolSwitches' question (its onConfirmed).
    case "chatSearch": s.updateAgent(a.index, "chatSearch", value === "own" ? undefined : value); break
    }
  }
  // What an agent can do now, in a word or two: what is saved, unless its
  // program, a quarantine or unreadable lists take it away.
  function handsOn(a) {
    if (!page.readable || page.isQuarantined(a.agentId)) return "nothing"
    if (programs.collabPrograms.indexOf(a.program) < 0) return "cannot"
    var words = { off: "off", ask: "ask me first", announce: "announce", allow: "quietly" }
    var now = page.countsAs(a.agentId, "collaboration", a.collaboration)
    return words.hasOwnProperty(now) ? words[now] : words.ask
  }
  // The same, said: the level is what it may hand on, so one that is switched
  // off, or whose program can only be asked, says that instead.
  function handsWords(a) {
    if (isOff(a.agentId)) return "switched off"
    var h = handsOn(a)
    return h !== "cannot" ? h : a.program === "" ? "no program" : page.countsAs(a.agentId, "acceptsWork", a.acceptsWork) ? "takes work" : "answers only"
  }
  function takesWork(a) {
    if (!page.readable) return "nothing"
    return a.program === "" ? "" : page.countsAs(a.agentId, "acceptsWork", a.acceptsWork) ? "work" : "questions only"
  }
  // Every voice agent as it is now, for who can reach whom.
  Instantiator {
    id: contexts
    model: page.ids
    delegate: AgentContext { required property var modelData; s: page.s; agentId: modelData }
  }
  function contextOf(id) {
    for (var i = 0; i < contexts.count; i++) {
      var c = contexts.objectAt(i)
      if (c && c.agentId === id) return c
    }
    return null
  }
  // Who an agent can reach now, not only along which links: nobody when it
  // starts nothing or is switched off, nobody switched off, no application
  // agent the daemon keeps for the person,
  // and no work to one that takes questions only.
  function startsNothing(id) {
    if (isOff(id)) return true
    var a = contextOf(id)
    return a !== null && ["off", "cannot", "nothing"].indexOf(handsOn(a)) >= 0
  }
  function carriedNow(to, allow) {
    if (isFocusedApp(to) || isOff(to)) return []
    var a = contextOf(to)
    return a === null || page.countsAs(to, "acceptsWork", a.acceptsWork) ? allow : allow.filter(function(x) { return x !== "delegate" && x !== "pass" })
  }
  function reachNow(id) {
    if (startsNothing(id)) return []
    return reachOf(id).map(function(r) { return { id: r.id, allow: carriedNow(r.id, r.allow) } })
                      .filter(function(r) { return r.allow.length > 0 })
  }
  function reachedNow(id) {
    return reachedBy(id).filter(function(r) { return !startsNothing(r.id) })
                        .map(function(r) { return { id: r.id, allow: carriedNow(id, r.allow) } })
                        .filter(function(r) { return r.allow.length > 0 })
  }
  function searches(a) {
    if (!page.readable || page.isQuarantined(a.agentId) || programs.chatsPrograms.indexOf(a.program) < 0) return "none"
    var words = { off: "off", own: "its own and shared", all: "every chat" }
    var now = page.countsAs(a.agentId, "chatSearch", a.chatSearch)
    return words.hasOwnProperty(now) ? words[now] : words.off
  }
  // The agent's card stands beside the map where there is room for both,
  // and under it where there is not.
  readonly property bool beside: page.readable && page.view === "map" && width >= Style.space(760)
  // Picked from the list, or its box clicked (`box`): the agent, and its card
  // brought into view.
  function showAgent(id, box) {
    var f = page.s.pageScroll
    var at = box && f ? { y: box.mapToItem(f.contentItem, 0, 0).y, height: box.height } : null
    page.select({ kind: "agent", id: id })
    Qt.callLater(page.revealAgent, at)
  }
  // The card may have been hidden until now: a Column places it only at the
  // next frame, so it is placed before anything measures it.
  function revealAgent(box) {
    var f = page.s.pageScroll
    if (!f || !agentCard.visible) return
    page.forceLayout()
    var y = agentCard.mapToItem(f.contentItem, 0, 0).y
    var to = y - Style.space(8)
    if (!box) {
      if (y >= f.contentY && y <= f.contentY + f.height / 2) return
    } else {
      // Enough of the card to begin it, and the least that says whose it is.
      var head = Math.min(agentCard.height, Style.space(150))
      var title = Math.min(agentCard.height, Style.space(56))
      if (y >= f.contentY && y + head <= f.contentY + f.height
          && box.y >= f.contentY && box.y + box.height <= f.contentY + f.height) return
      // Where both the clicked box and the card's title are on screen, as near
      // to the card at the top as that allows, with no air round them if that
      // is what it takes. A window too short for both shows the card, whose
      // title names the agent.
      var gap = Style.space(8)
      if (Math.max(box.y + box.height + gap, y + title) - f.height > Math.min(box.y - gap, y)) gap = 0
      var lo = Math.max(box.y + box.height + gap, y + title) - f.height
      var hi = Math.min(box.y - gap, y)
      if (lo <= hi) to = Math.max(lo, Math.min(hi, to))
    }
    f.contentY = Math.max(0, Math.min(to, f.contentHeight - f.height))
  }
  // goTo("crew", id): that agent, clicked.
  function openLinked() {
    if (page.s.focusAgent !== "") page.showAgent(page.s.focusAgent)
  }
  Component.onCompleted: openLinked()
  Connections {
    target: page.s
    function onFocusAgentChanged() { page.openLinked() }
  }
  function selectedAgent() {
    var sel = page.selected
    return sel && sel.kind === "agent" && (page.ids.indexOf(sel.id) >= 0 || page.appIds.indexOf(sel.id) >= 0) ? sel.id : ""
  }
  property bool legendOpen: false
  property bool deleteAsked: false
  function armDelete() { page.deleteAsked = true }
  // A line drawn from one agent onto another: a new link carrying ask, or
  // the one already there, selected either way.
  function drawLink(from, to) {
    if (!from || !to || from === to) return
    if (isTeamEnd(from) && isTeamEnd(to)) { page.saveNote = "Link a team to one agent at a time: draw from its dot onto an agent."; return }
    if (isTeamEnd(from)) {
      // Not onto one of its own members: it would write only some of the team's
      // own links, as the keyboard's picker never offers it.
      var mine = teamNamed(page.plan, from.slice(5))
      if (mine && mine.members.indexOf(to) >= 0) { page.saveNote = "A team can't be linked to its own member."; return }
      linkTeam(from.slice(5), to)
      page.select({ kind: "link", from: from, to: to })
      return
    }
    if (isTeamEnd(to)) {
      var own = teamIn(page.plan, from)
      if (own && teamEnd(own.name) === to) return
      linkIntoTeam(from, to.slice(5)); page.select({ kind: "link", from: from, to: to }); return }
    if (!linkOf(from, to)) addLink(from, to)
    if (linkOf(from, to)) select({ kind: "link", from: from, to: to })
  }

  // --- teams: the gestures ------------------------------------------------------------
  // The links offered to an agent just put in a team: { team, agent, links }.
  property var teamOffer: null
  // `a` put with `target` (an agent, or "team:" + a team): dragged onto it, or
  // chosen from the keyboard. Joining a team that is drawn offers the team's links.
  function teamUp(a, target) {
    if (!page.readable || isQuarantined(a) || isAppLike(a)) return
    var r = teamsTogether(page.teams, a, target)
    if (r.name === "") {
      if (page.teams.length >= page.teamsMax && !teamHolding(page.teams, a) && !teamHolding(page.teams, target)) page.saveNote = "There are already " + page.teamsMax + " teams; disband one first."
      return
    }
    var offer = offerNow(page.savedLinks, page.savedQuarantine, page.teams, page.appIds, page.heldIds, page.ids, r.name, a)
    page.saveNote = ""
    writeTeams(r.teams)
    page.teamOffer = offer.length ? { team: r.name, agent: a } : null
    page.select({ kind: "team", name: r.name })
  }
  // The links the offer would write now, from the saved lists; none once the
  // agent is no longer in that team.
  readonly property var offerLinks: {
    var o = page.teamOffer
    if (!o || !page.readable) return []
    var t = teamNamed(page.plan, o.team)
    if (!t || t.members.indexOf(o.agent) < 0) return []
    return offerNow(page.savedLinks, page.savedQuarantine, page.teams, page.appIds, page.heldIds, page.ids, o.team, o.agent)
  }
  function giveTeamLinks() {
    var o = page.teamOffer
    if (!o || !page.readable || page.saving) return
    var links = page.offerLinks
    page.teamOffer = null
    if (!links.length) { page.saveNote = "Nothing to give now: the team's links have changed."; return }
    var lost = writeLossNote(withLinksAdded(links))
    if (lost !== "") { page.saveNote = lost; return }
    commit(withLinksAdded(links), page.quarantine, "give " + labelOf(o.agent) + " " + o.team + "'s links: " + links.length + " links")
  }
  function leaveTeam(id) {
    writeTeams(teamsWithout(page.teams, id))
    page.teamOffer = null
  }
  function renameTeam(from, to) {
    var name = String(to).trim()
    if (name === from) return
    if (!validTeamName(name) || page.teams.some(function(t) { return t.name === name })) {
      page.saveNote = "Not renamed: a team's name is 1 to 40 characters and no two teams share one."
      return
    }
    page.saveNote = ""
    writeTeams(teamsRenamed(page.teams, from, name))
    if (page.teamLayout[from]) {
      var l = Object.assign({}, page.teamLayout)
      l[name] = l[from]
      delete l[from]
      page.teamLayout = l
      saveLayout()
    }
    page.select({ kind: "team", name: name })
  }
  function disbandTeam(name) {
    writeTeams(teamsDisbanded(page.teams, name))
    page.teamOffer = null
    page.select(null)
  }
  function offerText(o, links) {
    var names = links.map(function(l) { return labelOf(l.to) + " (" + carryText(l.allow, l.askFirst) + ")" })
    var shown = names.slice(0, 3).join(", ") + (names.length > 3 ? " and " + (names.length - 3) + " more" : "")
    return labelOf(o.agent) + " is in " + o.team + " now. Give " + labelOf(o.agent) + " the team's links, to " + shown
           + "? That writes " + links.length + (links.length === 1 ? " link." : " links.")
  }
  function quarantineQuestion(id) {
    var lose = quarantineLoses(id)
    return "Quarantine " + labelOf(id) + "? It loses " + lose.out + " link" + (lose.out === 1 ? "" : "s") +
           " out" + (lose.trimmed ? ", message and pass on " + lose.trimmed + " link" + (lose.trimmed === 1 ? "" : "s") + " in" : "") +
           ", its sessions and its shared chats. Releasing it gives none back."
  }
  // Cancel on the confirm, or it ran out: the box goes back where it was.
  function quarantineCancelled(id) {
    if (page.pendingQuarantine !== id) return
    page.pendingQuarantine = ""
    if (page.pendingFrom) saveSpot(id, page.pendingFrom.x, page.pendingFrom.y)
    else forgetSpot(id)
    page.pendingFrom = null
  }

  PageHeader {
    width: parent.width
    title: "Crew map"
    subtitle: "Who may reach whom, and how each agent works with the others. Agents reach each other only along a link here; a pass you start yourself needs none."
    foreground: page.s.foreground
    fontFamily: page.s.fontFamily
  }
  HeldLine {
    id: waiting
    s: page.s
    kinds: ["link", "quarantine", "collaboration", "chatSearch", "acceptsWork"]
  }

  // --- what needs saying first --------------------------------------------------
  Card {
    width: parent.width
    visible: !page.readable
    title: "The crew links can't be read"
    foreground: page.s.foreground
    fontFamily: page.s.fontFamily
    Text {
      width: parent.width
      wrapMode: Text.WordWrap
      textFormat: Text.PlainText
      text: page.problem.charAt(0).toUpperCase() + page.problem.slice(1) + ". Until they can, no agent can reach another, and nothing goes into or out of quarantine. They were changed outside Settings; fix them there, or start again with nothing linked here."
      color: page.s.urgent
      font.family: page.s.fontFamily
      font.pixelSize: Style.font.caption
    }
    DangerButton {
      text: "Start again with no links"
      question: page.readQuarantine.ids === null
                ? "Replace the crew settings with none, so nobody is linked and nobody is quarantined?"
                : "Replace every link with none, so nobody is linked?"
      confirmText: "Replace"
      maxWidth: parent.width
      foreground: page.s.foreground
      fontFamily: page.s.fontFamily
      onConfirmed: page.clearUnreadable()
    }
  }

  Card {
    width: parent.width
    visible: page.readable && page.links.length === 0
    title: "No links yet, so agents cannot reach each other"
    foreground: page.s.foreground
    fontFamily: page.s.fontFamily
    Text {
      width: parent.width
      wrapMode: Text.WordWrap
      textFormat: Text.PlainText
      text: "Add links below, or put back what there was before crew links: every agent able to ask, give work to, pass to and message every other."
      color: page.s.dim
      font.family: page.s.fontFamily
      font.pixelSize: Style.font.caption
    }
    DangerButton {
      text: "Link everyone as before"
      iconText: "\u{f0337}"
      question: "Let all " + page.ids.length + " agents ask, give work to, pass to and message each other? Application agents are left out: link each one on purpose."
      confirmText: "Link everyone"
      tooltipText: "Writes a link each way between every two voice agents, allowing everything, none asking you first. Application agents are left out."
      maxWidth: parent.width
      enabled: page.ids.length > 1
      foreground: page.s.foreground
      fontFamily: page.s.fontFamily
      onConfirmed: page.linkEveryone()
    }
  }

  Text {
    width: parent.width
    visible: page.s.crewOutsideAt !== ""
    wrapMode: Text.WordWrap
    textFormat: Text.PlainText
    text: "Changed outside Settings at " + page.s.crewOutsideAt + ". What is shown is what is saved now."
    color: page.s.urgent
    font.family: page.s.fontFamily
    font.pixelSize: Style.font.caption
  }

  // --- Map or Table, and whether the last edit was saved ---------------------------
  Item {
    width: parent.width
    visible: page.readable
    height: viewChoice.implicitHeight
    SegmentedChoice {
      id: viewChoice
      accessibleName: "Show the crew as"
      anchors.left: parent.left
      options: [{ value: "map", label: "Map", tooltip: "The crew drawn: drag to link, click to change." },
                { value: "table", label: "Table", tooltip: "Every link in a row, every agent with its quarantine switch." }]
      value: page.view
      foreground: page.s.foreground
      accent: page.s.accent
      fontFamily: page.s.fontFamily
      onCommitted: function(v) { page.view = v }
    }
    Text {
      anchors.right: parent.right
      anchors.verticalCenter: viewChoice.verticalCenter
      visible: page.saving
      textFormat: Text.PlainText
      text: "Checking and saving…"
      color: page.s.dim
      font.family: page.s.fontFamily
      font.pixelSize: Style.font.caption
    }
  }
  Text {
    width: parent.width
    visible: page.saveNote !== ""
    wrapMode: Text.WordWrap
    textFormat: Text.PlainText
    text: page.saveNote
    color: page.s.urgent
    font.family: page.s.fontFamily
    font.pixelSize: Style.font.caption
  }

  // --- the links, drawn -------------------------------------------------------------
  Item {
    id: mapRow
    width: parent.width
    visible: page.readable && page.view === "map"
    height: Math.max(mapCard.height, page.beside ? besideSlot.height : 0)

  Card {
    id: mapCard
    width: page.beside ? parent.width - besideSlot.width - page.spacing : parent.width
    visible: page.readable && page.view === "map"
    title: "Map"
    subtitle: "Drag a dot onto an agent to link; click an agent to change it."
    foreground: page.s.foreground
    fontFamily: page.s.fontFamily

    // The map, and beside it the application agents' sidebar. They share
    // one coordinate frame (the map is at 0, 0), so a line can run from a
    // voice agent's box into an application agent's.
    Item {
      id: stage
      objectName: "crewStage"
      width: parent.width
      height: stacked ? map.height + gap + sideH : map.height
      // Too narrow for both side by side (a small window at a large text
      // size): the sidebar goes under the map, which keeps the whole width.
      readonly property bool none: page.appIds.length === 0
      readonly property bool stacked: none || width < Style.space(250)
      readonly property real sideH: none ? noneNote.implicitHeight + pad * 2
                                         : headH + Math.min(3, page.appIds.length) * rowH + pad
      readonly property real sideX: stacked ? 0 : width - sideW
      readonly property real sideY: stacked ? map.height + gap : 0
      readonly property real pad: Style.space(10)
      readonly property real gap: Style.space(12)
      readonly property real boxW: Math.max(Style.space(64), Math.min(Style.space(116), width / 5.4))
      readonly property real boxH: Style.space(42)
      readonly property real sideW: boxW + pad * 2
      readonly property real headH: Style.space(48)
      readonly property real rowH: boxH + Style.space(24)
      function appCentre(id) {
        return Qt.point(sideX + pad + boxW / 2,
                        sideY + headH + page.appIds.indexOf(id) * rowH + boxH / 2 - sideFlick.contentY)
      }
      // Inside the sidebar's window: a box scrolled out has no line.
      function appVisible(id) {
        var y = appCentre(id).y
        return y - boxH / 2 >= sideY + headH - 1 && y + boxH / 2 <= height - pad + 1
      }
      function appAt(x, y) {
        for (var i = 0; i < page.appIds.length; i++) {
          var c = appCentre(page.appIds[i])
          if (appVisible(page.appIds[i]) && Math.abs(x - c.x) <= boxW / 2 + 4 && Math.abs(y - c.y) <= boxH / 2 + 4) return page.appIds[i]
        }
        return ""
      }
      function targetAt(x, y) {
        var v = map.agentAt(x, y, "")
        if (v !== "") return v
        v = appAt(x, y)
        return v !== "" ? v : map.teamAt(x, y)
      }

      Item {
        id: map
        objectName: "crewMap"
        width: stage.stacked ? stage.width : stage.width - stage.sideW - stage.gap
        readonly property real zoneH: Style.space(78)
        readonly property real boxW: stage.boxW
        readonly property real boxH: stage.boxH
        height: Math.round(Math.max(Style.space(280), Math.min(Style.space(420), width * 0.6))) + zoneH
        // Not clipped: a line into the sidebar leaves the map. A box cannot,
        // its drag is bounded.

        // An agent being dragged: its centre, so the lines follow it.
        property string dragId: ""
        property real dragX: 0
        property real dragY: 0
        // A team's block being moved: where its centre is now.
        property string teamDrag: ""
        property real teamDragX: 0
        property real teamDragY: 0
        // Where a box or block being dragged would be put on drop: an agent's id
        // or "team:" + a team's name, to join it, else "".
        property string dropHint: ""
        // A link being drawn from an agent's (or a team's) dot to the pointer.
        property string linkFrom: ""
        property real linkX: 0
        property real linkY: 0

        function planTeam(name) { return page.teamNamed(page.plan, name) }
        function blockOf(t) {
          if (t.name === teamDrag) return Qt.point(teamDragX, teamDragY)
          return page.blockCentre(t, width, height, zoneH, boxW, boxH)
        }
        function sizeOf(t) { return page.blockSize(t.members.length, width, boxW, boxH) }
        // The outline's box: centre and size, in map pixels.
        function teamRect(name) {
          var t = planTeam(name)
          if (!t) return { cx: 0, cy: 0, w: 0, h: 0 }
          var c = blockOf(t), sz = sizeOf(t)
          return { cx: c.x, cy: c.y, w: sz.w, h: sz.h }
        }
        // The centre of an agent's box where it stands, drag aside.
        function homeOf(id) {
          var t = page.teamIn(page.plan, id)
          if (t && !page.isQuarantined(id) && id !== page.pendingQuarantine) return page.cellAt(t, id, blockOf(t), width, boxW, boxH)
          return page.centreOf(id, width, height, zoneH, boxW, boxH)
        }
        function centreAt(id) {
          if (page.isTeamEnd(id)) { var r = teamRect(id.slice(5)); return Qt.point(r.cx, r.cy) }
          if (id === dragId) return Qt.point(dragX, dragY)
          if (page.appIds.indexOf(id) >= 0) return stage.appCentre(id)
          return homeOf(id)
        }
        // Half the size of the box or outline a line ends at.
        function halfW(e) { return page.isTeamEnd(e) ? teamRect(e.slice(5)).w / 2 : boxW / 2 }
        function halfH(e) { return page.isTeamEnd(e) ? teamRect(e.slice(5)).h / 2 : boxH / 2 }
        function agentAt(x, y, except) {
          for (var i = 0; i < page.ids.length; i++) {
            if (page.ids[i] === except) continue
            var c = centreAt(page.ids[i])
            if (Math.abs(x - c.x) <= boxW / 2 + 4 && Math.abs(y - c.y) <= boxH / 2 + 4) return page.ids[i]
          }
          return ""
        }
        // "team:" + name where (x, y) is inside an outline but on no box.
        function teamAt(x, y) {
          for (var i = 0; i < page.plan.teams.length; i++) {
            var r = teamRect(page.plan.teams[i].name)
            if (Math.abs(x - r.cx) <= r.w / 2 && Math.abs(y - r.cy) <= r.h / 2) return page.teamEnd(page.plan.teams[i].name)
          }
          return ""
        }
        // What dropping a box (or starting a team) at (x, y) would put it with.
        function dropTarget(x, y, except) {
          var a = agentAt(x, y, except)
          if (a !== "") return page.isQuarantined(a) ? "" : a
          return teamAt(x, y)
        }
        // A team's block moved by (dx, dy) from where it stood: its centre kept inside the map above the zone.
        function dragTeam(name, start, dx, dy) {
          var t = planTeam(name)
          if (!t) return
          var c = page.clampBlock(start.x + dx, start.y + dy, sizeOf(t), width, height - zoneH)
          teamDrag = name
          teamDragX = c.x
          teamDragY = c.y
        }
        function dropTeam() {
          if (teamDrag === "") return
          var name = teamDrag
          teamDrag = ""
          page.saveTeamSpot(name, teamDragX / width, teamDragY / height)
        }

        // A click on nothing clears what was selected.
        MouseArea {
          anchors.fill: parent
          onClicked: page.select(null)
        }

        Rectangle {
          id: zone
          objectName: "quarantineZone"
          anchors.left: parent.left
          anchors.right: parent.right
          anchors.bottom: parent.bottom
          height: map.zoneH
          radius: Style.space(8)
          color: Qt.rgba(page.s.urgent.r, page.s.urgent.g, page.s.urgent.b, 0.10)
          border.color: Qt.rgba(page.s.urgent.r, page.s.urgent.g, page.s.urgent.b, 0.55)
          border.width: 1
          Text {
            anchors.left: parent.left
            anchors.top: parent.top
            anchors.margins: Style.space(6)
            textFormat: Text.PlainText
            text: "Quarantine: drag an agent here"
            color: page.s.urgent
            font.family: page.s.fontFamily
            font.pixelSize: Style.font.caption
          }
        }

        // A team: one outline round its boxes. It is only a drawing; its lines
        // (below) say what the saved links say.
        Repeater {
          model: page.plan.teams
          delegate: Rectangle {
            id: outline
            required property var modelData
            readonly property string tname: modelData.name
            readonly property var rect: map.teamRect(tname)
            readonly property bool chosen: page.selected !== null && page.selected.kind === "team" && page.selected.name === tname
            readonly property bool dim: page.spotlight !== null && page.spotlight.teams.indexOf(tname) < 0
            readonly property bool aimed: map.dropHint === page.teamEnd(tname)
            objectName: "team:" + tname
            x: rect.cx - rect.w / 2
            y: rect.cy - rect.h / 2
            width: rect.w
            height: rect.h
            radius: Style.space(10)
            color: Qt.rgba(page.s.accent.r, page.s.accent.g, page.s.accent.b, chosen || aimed ? 0.16 : 0.07)
            border.color: outline.activeFocus || chosen || aimed ? page.s.accent : Qt.rgba(page.s.accent.r, page.s.accent.g, page.s.accent.b, 0.55)
            border.width: outline.activeFocus || aimed ? 2.5 : chosen ? 2 : 1.5
            opacity: outline.dim ? 0.35 : 1
            activeFocusOnTab: true
            Accessible.role: Accessible.Button
            Accessible.name: page.teamSentence(modelData)
            Accessible.description: "Drag to move the team; Enter opens it"
            Keys.onPressed: function(e) {
              var step = (e.modifiers & Qt.ShiftModifier) ? Style.space(48) : Style.space(12)
              if (e.key === Qt.Key_Return || e.key === Qt.Key_Enter || e.key === Qt.Key_Space) {
                page.select({ kind: "team", name: outline.tname }); e.accepted = true
              } else if (e.key === Qt.Key_Left) { outline.nudge(-step, 0); e.accepted = true }
              else if (e.key === Qt.Key_Right) { outline.nudge(step, 0); e.accepted = true }
              else if (e.key === Qt.Key_Up) { outline.nudge(0, -step); e.accepted = true }
              else if (e.key === Qt.Key_Down) { outline.nudge(0, step); e.accepted = true }
            }
            // Moved with the arrow keys: the same as a drag let go there.
            function nudge(dx, dy) {
              map.dragTeam(outline.tname, Qt.point(outline.rect.cx, outline.rect.cy), dx, dy)
              map.dropTeam()
            }
            Row {
              x: Style.space(8)
              y: Style.space(4)
              width: parent.width - Style.space(16) - Style.space(26)
              height: Style.space(20)
              spacing: Style.space(6)
              Text {
                id: teamTitle
                anchors.verticalCenter: parent.verticalCenter
                width: Math.min(implicitWidth, parent.width * 0.55)
                elide: Text.ElideRight
                textFormat: Text.PlainText
                text: outline.tname
                color: page.s.foreground
                font.family: page.s.fontFamily
                font.pixelSize: Style.font.caption
                font.bold: true
              }
              Text {
                anchors.verticalCenter: parent.verticalCenter
                width: Math.max(0, parent.width - teamTitle.width - teamChip.width - parent.spacing * 2)
                elide: Text.ElideRight
                textFormat: Text.PlainText
                text: outline.modelData.complete ? "all reach each other" : "links drawn"
                color: page.s.dim
                font.family: page.s.fontFamily
                font.pixelSize: Style.font.caption
              }
              Rectangle {
                id: teamChip
                visible: outline.modelData.complete
                anchors.verticalCenter: parent.verticalCenter
                width: visible ? teamChipText.implicitWidth + Style.space(10) : 0
                height: teamChipText.implicitHeight + Style.space(4)
                radius: height / 2
                color: page.s.background
                border.color: page.s.faint
                Text {
                  id: teamChipText
                  anchors.centerIn: parent
                  textFormat: Text.PlainText
                  text: page.carryText(outline.modelData.allow, outline.modelData.askFirst)
                  color: page.s.foreground
                  font.family: page.s.fontFamily
                  font.pixelSize: Style.font.caption
                }
              }
            }
            // The whole outline moves its block; a click on it opens the team.
            MouseArea {
              anchors.fill: parent
              preventStealing: true
              cursorShape: pressed ? Qt.ClosedHandCursor : Qt.OpenHandCursor
              property point press
              property point from
              property bool moved: false
              onPressed: function(m) {
                var q = mapToItem(map, m.x, m.y)
                press = Qt.point(q.x, q.y)
                from = Qt.point(outline.rect.cx, outline.rect.cy)
                moved = false
              }
              onPositionChanged: function(m) {
                if (!pressed) return
                var q = mapToItem(map, m.x, m.y)
                if (!moved && Math.abs(q.x - press.x) + Math.abs(q.y - press.y) < 5) return
                moved = true
                map.dragTeam(outline.tname, from, q.x - press.x, q.y - press.y)
              }
              onReleased: if (moved) map.dropTeam(); else page.select({ kind: "team", name: outline.tname })
              onCanceled: map.teamDrag = ""
            }
          }
        }

        // The links: one line each, worked out by drawPlan from the saved ones.
        Repeater {
          model: page.plan.lines
          delegate: Item {
            id: eItem
            required property var modelData
            readonly property var line: modelData
            readonly property string from: modelData.from
            readonly property string to: modelData.to
            readonly property bool chosen: page.isSelectedLine(line)
            readonly property bool inert: line.inert
            readonly property bool lit: page.spotlight !== null && page.spotlight.lines.indexOf(line.key) >= 0
            readonly property bool dim: page.spotlight !== null && !lit
            readonly property bool intoApp: page.appIds.indexOf(to) >= 0
            readonly property bool shown: !intoApp || stage.appVisible(to)
            visible: shown
            width: stage.width
            height: stage.height

            CrewEdge {
              id: edge
              anchors.fill: parent
              x1: map.centreAt(eItem.from).x
              y1: map.centreAt(eItem.from).y
              x2: map.centreAt(eItem.to).x
              y2: map.centreAt(eItem.to).y
              halfW: map.halfW(eItem.to)
              halfH: map.halfH(eItem.to)
              startHalfW: map.halfW(eItem.from)
              startHalfH: map.halfH(eItem.from)
              startGap: page.isTeamEnd(eItem.from) ? 0 : 2
              startDot: page.isTeamEnd(eItem.from)
              bothEnds: eItem.line.two
              bend: eItem.line.opposite ? Style.space(34) : 0
              chipT: eItem.line.opposite ? 0.36 : 0.5
              inert: eItem.inert
              lineWidth: eItem.chosen || eItem.lit ? 2.5 : 1.5
              color: eItem.chosen || eItem.lit ? page.s.accent
                   : eItem.inert ? page.s.dim
                   : Qt.rgba(page.s.foreground.r, page.s.foreground.g, page.s.foreground.b, 0.75)
              opacity: eItem.dim ? 0.18 : 1
            }
            Rectangle {
              id: chip
              objectName: "edge:" + eItem.from + ">" + eItem.to
              x: edge.midX - width / 2
              y: edge.midY - height / 2
              width: chipLabel.implicitWidth + Style.space(10)
              height: chipLabel.implicitHeight + Style.space(4)
              radius: height / 2
              color: eItem.chosen ? page.s.accent : page.s.background
              border.color: chip.activeFocus ? page.s.accent : (eItem.inert ? page.s.dim : page.s.faint)
              border.width: chip.activeFocus ? 2 : 1
              opacity: eItem.dim ? 0.3 : 1
              activeFocusOnTab: true
              Accessible.role: Accessible.Button
              Accessible.name: page.lineSentence(eItem.line)
              Keys.onPressed: function(e) {
                if (e.key === Qt.Key_Return || e.key === Qt.Key_Enter || e.key === Qt.Key_Space) {
                  page.selectLine(eItem.line); e.accepted = true
                } else if ((e.key === Qt.Key_Delete || e.key === Qt.Key_Backspace) && !page.isTeamEnd(eItem.from) && !page.isTeamEnd(eItem.to)) {
                  page.selectLine(eItem.line)
                  page.armDelete()
                  e.accepted = true
                }
              }
              Text {
                id: chipLabel
                anchors.centerIn: parent
                textFormat: Text.PlainText
                text: page.carryText(eItem.line.allow, eItem.line.askFirst)
                color: eItem.chosen ? page.s.background : page.s.foreground
                font.family: page.s.fontFamily
                font.pixelSize: Style.font.caption
              }
              MouseArea {
                anchors.fill: parent
                anchors.margins: -Style.space(4)
                cursorShape: Qt.PointingHandCursor
                onClicked: page.select({ kind: "link", from: eItem.from, to: eItem.to })
              }
            }
          }
        }

        Repeater {
          model: page.ids
          delegate: Rectangle {
            id: node
            required property var modelData
            readonly property string aid: modelData
            readonly property bool held: page.isQuarantined(aid)
            readonly property bool asking: page.pendingQuarantine === aid
            // In a drawn team: its box is a cell of the team's block, which moves as one.
            readonly property var team: held || asking ? null : page.teamIn(page.plan, aid)
            readonly property bool member: team !== null
            readonly property bool dim: page.spotlight !== null && page.spotlight.nodes.indexOf(aid) < 0
            readonly property point home: map.homeOf(aid)
            objectName: "agent:" + aid
            width: map.boxW
            height: map.boxH
            x: home.x - width / 2
            y: home.y - height / 2
            radius: Style.space(6)
            color: page.isSelectedAgent(aid) ? Qt.rgba(page.s.accent.r, page.s.accent.g, page.s.accent.b, 0.22) : page.s.background
            border.color: node.activeFocus || page.isSelectedAgent(aid) || map.dropHint === aid ? page.s.accent : (held || asking ? page.s.urgent : page.s.faint)
            border.width: node.activeFocus || map.dropHint === aid ? 2 : 1
            opacity: page.isOff(aid) ? 0.6 : node.dim ? 0.35 : 1
            activeFocusOnTab: true
            Accessible.role: Accessible.Button
            Accessible.name: page.labelOf(aid) + (held ? ", quarantined" : "") + (member ? ", in team " + team.name : "")
            Accessible.description: node.held ? "Quarantined" : page.handsOn(nodeWho) !== "cannot" && !page.isOff(node.aid)
                                    ? "Hands work on: " + page.handsOn(nodeWho) : page.handsWords(nodeWho)
            AgentContext { id: nodeWho; s: page.s; agentId: node.aid }

            function rebind() {
              node.x = Qt.binding(function() { return node.home.x - node.width / 2 })
              node.y = Qt.binding(function() { return node.home.y - node.height / 2 })
            }
            // Moved with the arrow keys: the same as a drag let go there. In a
            // team it is the whole block that moves.
            function nudge(dx, dy) {
              if (node.member) {
                var r = map.teamRect(node.team.name)
                map.dragTeam(node.team.name, Qt.point(r.cx, r.cy), dx, dy)
                map.dropTeam()
                return
              }
              var c = node.home
              page.dropped(node.aid, Math.max(map.boxW / 2, Math.min(map.width - map.boxW / 2, c.x + dx)),
                           Math.max(map.boxH / 2, Math.min(map.height - map.boxH / 2, c.y + dy)),
                           map.width, map.height, map.zoneH, page.layout[node.aid] || null)
            }
            Keys.onPressed: function(e) {
              var step = (e.modifiers & Qt.ShiftModifier) ? Style.space(48) : Style.space(12)
              if (e.key === Qt.Key_Return || e.key === Qt.Key_Enter || e.key === Qt.Key_Space) {
                page.showAgent(node.aid, node); e.accepted = true
              } else if (e.key === Qt.Key_Left) { node.nudge(-step, 0); e.accepted = true }
              else if (e.key === Qt.Key_Right) { node.nudge(step, 0); e.accepted = true }
              else if (e.key === Qt.Key_Up) { node.nudge(0, -step); e.accepted = true }
              else if (e.key === Qt.Key_Down) { node.nudge(0, step); e.accepted = true }
            }

            Column {
              anchors.left: parent.left
              anchors.right: dot.left
              anchors.leftMargin: Style.space(8)
              anchors.rightMargin: Style.space(4)
              anchors.verticalCenter: parent.verticalCenter
              Text {
                width: parent.width
                elide: Text.ElideRight
                textFormat: Text.PlainText
                text: page.labelOf(node.aid)
                color: node.held || node.asking ? page.s.urgent : page.s.foreground
                font.family: page.s.fontFamily
                font.pixelSize: Style.font.body
              }
              Text {
                width: parent.width
                elide: Text.ElideRight
                textFormat: Text.PlainText
                text: {
                  return node.held ? "quarantined" : page.handsWords(nodeWho)
                }
                color: page.s.dim
                font.family: page.s.fontFamily
                font.pixelSize: Style.font.caption
              }
            }
            MouseArea {
              id: body
              anchors.fill: parent
              preventStealing: true
              cursorShape: pressed ? Qt.ClosedHandCursor : Qt.OpenHandCursor
              // A box of a team moves its whole block, by hand (below); any other
              // is dragged itself.
              drag.target: node.member ? null : node
              // The box stays under the pointer where it was grabbed, rather
              // than trailing it by the drag threshold.
              drag.smoothed: false
              drag.minimumX: 0
              drag.minimumY: 0
              drag.maximumX: map.width - node.width
              drag.maximumY: map.height - node.height
              property var before: null
              property point press
              property point blockFrom
              property bool moved: false
              function begin(m) {
                var q = body.mapToItem(map, m.x, m.y)
                press = Qt.point(q.x, q.y)
                moved = false
                if (node.member) { var r = map.teamRect(node.team.name); blockFrom = Qt.point(r.cx, r.cy) }
              }
              onPressed: function(m) { body.before = page.layout[node.aid] || null; body.begin(m) }
              onPositionChanged: function(m) {
                if (node.member) {
                  if (!pressed) return
                  var q = body.mapToItem(map, m.x, m.y)
                  if (!moved && Math.abs(q.x - press.x) + Math.abs(q.y - press.y) < 5) return
                  moved = true
                  map.dragTeam(node.team.name, blockFrom, q.x - press.x, q.y - press.y)
                  return
                }
                if (!drag.active) return
                map.dragX = node.x + node.width / 2
                map.dragY = node.y + node.height / 2
                map.dragId = node.aid
                map.dropHint = map.dropTarget(map.dragX, map.dragY, node.aid)
              }
              onReleased: {
                if (node.member) {
                  if (moved) map.dropTeam(); else page.showAgent(node.aid, node)
                  return
                }
                if (map.dragId === node.aid) {
                  var cx = node.x + node.width / 2, cy = node.y + node.height / 2
                  var over = cy > map.height - map.zoneH ? "" : map.dropTarget(cx, cy, node.aid)
                  map.dragId = ""
                  map.dropHint = ""
                  // Let go on another box or an outline: put with it.
                  if (over !== "") page.teamUp(node.aid, over)
                  else page.dropped(node.aid, cx, cy, map.width, map.height, map.zoneH, body.before)
                } else {
                  page.showAgent(node.aid, node)
                }
                node.rebind()
              }
              onCanceled: { map.dragId = ""; map.teamDrag = ""; map.dropHint = ""; node.rebind() }
            }
            // The dot a link is drawn from. None on a quarantined agent: it
            // starts nothing.
            Rectangle {
              id: dot
              objectName: "dot:" + node.aid
              visible: !node.held
              anchors.right: parent.right
              anchors.rightMargin: Style.space(5)
              anchors.verticalCenter: parent.verticalCenter
              width: Style.space(12)
              height: width
              radius: width / 2
              color: map.linkFrom === node.aid ? page.s.accent : Qt.rgba(page.s.accent.r, page.s.accent.g, page.s.accent.b, 0.55)
              border.color: page.s.accent
              MouseArea {
                anchors.fill: parent
                anchors.margins: -Style.space(5)
                preventStealing: true
                cursorShape: Qt.CrossCursor
                onPressed: function(m) {
                  var q = mapToItem(stage, m.x, m.y)
                  map.linkX = q.x; map.linkY = q.y
                  map.linkFrom = node.aid
                }
                onPositionChanged: function(m) {
                  var q = mapToItem(stage, m.x, m.y)
                  map.linkX = q.x; map.linkY = q.y
                }
                onReleased: function(m) {
                  var q = mapToItem(stage, m.x, m.y)
                  var target = stage.targetAt(q.x, q.y)
                  var from = map.linkFrom
                  map.linkFrom = ""
                  if (target === "" || target === from) return
                  page.drawLink(from, target)
                }
                onCanceled: map.linkFrom = ""
              }
            }
          }
        }

        // The dot on each outline: draw from it onto an agent to link every
        // member to it, one link each; or onto another outline's agent. It takes
        // Tab: Enter opens the team, whose inspector has the same as a menu.
        Repeater {
          model: page.plan.teams.filter(function(t) { return t.whole })
          delegate: Rectangle {
            id: handle
            required property var modelData
            readonly property string tname: modelData.name
            readonly property var rect: map.teamRect(tname)
            readonly property bool dim: page.spotlight !== null && page.spotlight.teams.indexOf(tname) < 0
            objectName: "dot:team:" + tname
            x: rect.cx + rect.w / 2 - width - Style.space(7)
            y: rect.cy - rect.h / 2 + Style.space(7)
            width: Style.space(14)
            height: width
            radius: width / 2
            color: map.linkFrom === page.teamEnd(tname) || activeFocus ? page.s.accent : Qt.rgba(page.s.accent.r, page.s.accent.g, page.s.accent.b, 0.55)
            border.color: page.s.accent
            border.width: activeFocus ? 2 : 1
            opacity: handle.dim ? 0.35 : 1
            activeFocusOnTab: true
            Accessible.role: Accessible.Button
            Accessible.name: "Link " + tname + " to an agent: one link from each of its " + modelData.members.length + " agents. Draw from here onto an agent, or press Enter to open the team and choose one."
            Keys.onPressed: function(e) {
              if (e.key === Qt.Key_Return || e.key === Qt.Key_Enter || e.key === Qt.Key_Space) {
                page.select({ kind: "team", name: handle.tname }); e.accepted = true
              }
            }
            MouseArea {
              anchors.fill: parent
              anchors.margins: -Style.space(5)
              preventStealing: true
              cursorShape: Qt.CrossCursor
              onPressed: function(m) {
                var q = mapToItem(stage, m.x, m.y)
                map.linkX = q.x; map.linkY = q.y
                map.linkFrom = page.teamEnd(handle.tname)
              }
              onPositionChanged: function(m) {
                var q = mapToItem(stage, m.x, m.y)
                map.linkX = q.x; map.linkY = q.y
              }
              onReleased: function(m) {
                var q = mapToItem(stage, m.x, m.y)
                var target = stage.targetAt(q.x, q.y)
                var from = map.linkFrom
                map.linkFrom = ""
                if (target === "" || target === from) return
                page.drawLink(from, target)
              }
              onCanceled: map.linkFrom = ""
            }
          }
        }
      }

      // --- the application agents' own place, not a voice agent's -----------
      // Links only go in, so a box here has no dot to draw from and cannot be
      // dragged; it is a pill with a diamond where a voice agent is a
      // rounded box with a dot, on a tinted ground of its own.
      Rectangle {
        id: side
        objectName: "applicationAgents"
        x: stage.sideX
        y: stage.sideY
        width: stage.stacked ? stage.width : stage.sideW
        height: stage.stacked ? stage.sideH : stage.height
        radius: Style.space(8)
        color: Qt.rgba(page.s.accent.r, page.s.accent.g, page.s.accent.b, 0.06)
        border.color: Qt.rgba(page.s.accent.r, page.s.accent.g, page.s.accent.b, 0.35)
        border.width: 1

        Column {
          visible: !stage.none
          x: stage.pad
          y: Style.space(8)
          width: parent.width - stage.pad * 2
          spacing: Style.space(2)
          Text {
            width: parent.width
            elide: Text.ElideRight
            textFormat: Text.PlainText
            text: "Application agents"
            color: page.s.foreground
            font.family: page.s.fontFamily
            font.pixelSize: Style.font.caption
            font.bold: true
          }
          Text {
            width: parent.width
            elide: Text.ElideRight
            textFormat: Text.PlainText
            text: "links only go in"
            color: page.s.dim
            font.family: page.s.fontFamily
            font.pixelSize: Style.font.caption
          }
        }
        Text {
          id: noneNote
          x: stage.pad
          y: stage.pad
          width: parent.width - stage.pad * 2
          visible: stage.none
          wrapMode: Text.WordWrap
          textFormat: Text.PlainText
          text: "Application agents (links only go in): " +
                (page.appReport === null ? "reading them…"
                 : !page.appsKnown ? "could not read them" + (page.appReport.why ? ": " + String(page.appReport.why).slice(0, 120) : ".")
                 : "none approved yet. Approve one on the Application Agents tab.")
          color: page.s.dim
          font.family: page.s.fontFamily
          font.pixelSize: Style.font.caption
        }
        Flickable {
          id: sideFlick
          visible: !stage.none
          y: stage.headH
          width: parent.width
          height: Math.max(0, parent.height - stage.headH - stage.pad)
          contentHeight: page.appIds.length * stage.rowH
          clip: true
          boundsBehavior: Flickable.StopAtBounds
          QQC.ScrollBar.vertical: QQC.ScrollBar { policy: QQC.ScrollBar.AsNeeded }
          // Tab to a box scrolled out of the window brings it in.
          function reveal(i) {
            var top = i * stage.rowH, bottom = top + stage.boxH + Style.space(20)
            if (top < contentY) contentY = top
            else if (bottom > contentY + height) contentY = Math.max(0, bottom - height)
          }

          Repeater {
            model: page.appIds
            delegate: Item {
              id: approw
              required property var modelData
              required property int index
              readonly property string aid: modelData
              readonly property var from: page.appLinkedFrom(aid)
              readonly property bool aimed: map.linkFrom !== "" && stage.targetAt(map.linkX, map.linkY) === aid
              y: index * stage.rowH
              width: sideFlick.width
              height: stage.rowH

              Rectangle {
                id: abox
                objectName: "app:" + approw.aid
                x: stage.pad
                width: stage.boxW
                height: stage.boxH
                radius: height / 2
                color: page.isSelectedAgent(approw.aid) ? Qt.rgba(page.s.accent.r, page.s.accent.g, page.s.accent.b, 0.28)
                       : Qt.rgba(page.s.accent.r, page.s.accent.g, page.s.accent.b, 0.12)
                border.color: abox.activeFocus || page.isSelectedAgent(approw.aid) || approw.aimed ? page.s.accent : Qt.rgba(page.s.accent.r, page.s.accent.g, page.s.accent.b, 0.5)
                border.width: abox.activeFocus || approw.aimed ? 2 : 1
                opacity: page.spotlight !== null && page.spotlight.nodes.indexOf(approw.aid) < 0 ? 0.35 : 1
                activeFocusOnTab: true
                Accessible.role: Accessible.Button
                Accessible.name: page.labelOf(approw.aid) + ", application agent, "
                                 + (page.isFocusedApp(approw.aid) ? "only you can ask it, " : "")
                                 + (approw.from.length ? "linked from " + approw.from.join(", ") : "nobody linked yet")
                onActiveFocusChanged: if (activeFocus) sideFlick.reveal(approw.index)
                Keys.onPressed: function(e) {
                  if (e.key === Qt.Key_Return || e.key === Qt.Key_Enter || e.key === Qt.Key_Space) {
                    page.showAgent(approw.aid, abox); e.accepted = true
                  }
                }
                Text {
                  anchors.fill: parent
                  anchors.leftMargin: Style.space(10)
                  anchors.rightMargin: Style.space(10)
                  verticalAlignment: Text.AlignVCenter
                  elide: Text.ElideRight
                  textFormat: Text.PlainText
                  text: "\u25c6 " + page.labelOf(approw.aid)
                  color: page.s.foreground
                  font.family: page.s.fontFamily
                  font.pixelSize: Style.font.body
                }
                MouseArea {
                  anchors.fill: parent
                  cursorShape: Qt.PointingHandCursor
                  onClicked: page.showAgent(approw.aid, abox)
                }
              }
              // Only where no line arrives: a line's arrowhead lands on the
              // box, and a caption under it would be struck through.
              Text {
                visible: approw.from.length === 0 || page.isFocusedApp(approw.aid)
                x: stage.pad + Style.space(6)
                y: stage.boxH + Style.space(2)
                width: stage.boxW - Style.space(6)
                elide: Text.ElideRight
                textFormat: Text.PlainText
                text: page.isFocusedApp(approw.aid) ? "only you" : approw.from.length === 0 ? "nobody linked yet" : approw.from.length === 1 ? "from " + approw.from[0] : "from " + approw.from.length + " agents"
                color: page.s.dim
                font.family: page.s.fontFamily
                font.pixelSize: Style.font.caption
              }
            }
          }
        }
      }

      // The line that follows the pointer while a link is being drawn: over
      // the map and the sidebar both.
      CrewEdge {
        anchors.fill: parent
        visible: map.linkFrom !== ""
        x1: map.linkFrom !== "" ? map.centreAt(map.linkFrom).x : 0
        y1: map.linkFrom !== "" ? map.centreAt(map.linkFrom).y : 0
        x2: map.linkX
        y2: map.linkY
        halfW: map.boxW / 2
        halfH: map.boxH / 2
        startHalfW: map.halfW(map.linkFrom)
        startHalfH: map.halfH(map.linkFrom)
        startGap: page.isTeamEnd(map.linkFrom) ? 0 : 2
        color: page.s.accent
        inert: stage.targetAt(map.linkX, map.linkY) === ""
      }
    }

    Text {
      width: parent.width
      wrapMode: Text.WordWrap
      textFormat: Text.PlainText
      text: "A ask · D give a task · M message · P pass · ? asks you first · dashed: carries nothing as things stand." +
            (page.plan.lines.length ? " " + page.plan.linkCount + (page.plan.linkCount === 1 ? " saved link is" : " saved links are") + " drawn as " + page.plan.lines.length + (page.plan.lines.length === 1 ? " line." : " lines.") : "")
      color: page.s.dim
      font.family: page.s.fontFamily
      font.pixelSize: Style.font.caption
    }
    TextLink {
      objectName: "legendMore"
      text: page.legendOpen ? "What the lines mean ▾" : "What the lines mean ▸"
      accessibleName: "What the lines mean" + (page.legendOpen ? ", open" : ", folded")
      foreground: page.s.foreground
      accent: page.s.accent
      font.family: page.s.fontFamily
      onActivated: page.legendOpen = !page.legendOpen
    }
    Text {
      width: parent.width
      visible: page.legendOpen
      wrapMode: Text.WordWrap
      textFormat: Text.PlainText
      text: "A line goes one way, the arrow at the agent it reaches; arrowheads at both ends are a link that is the same both ways. An outline is a team, only a way to group agents: it replaces the lines between its members while every pair is linked both ways the same way, and a line to or from an outline stands for one saved link per member, drawn once only while every member has it the same way. Two teams share one line while every member of one is linked to every member of the other. An application agent (beside the map, or under it) is only asked a question or given a task, so message and pass never go into one and no line leaves one. Click an agent to keep bright only what applies to it."
      color: page.s.dim
      font.family: page.s.fontFamily
      font.pixelSize: Style.font.caption
    }
    Text {
      width: parent.width
      visible: page.ids.length + page.appIds.length < 2 && page.selectedLink() === null
      wrapMode: Text.WordWrap
      textFormat: Text.PlainText
      text: "There is only one agent, so there is nobody to link it to. Add another on the Agents page."
      color: page.s.dim
      font.family: page.s.fontFamily
      font.pixelSize: Style.font.caption
    }
    Text {
      width: parent.width
      visible: page.strays().length > 0
      wrapMode: Text.WordWrap
      textFormat: Text.PlainText
      text: page.strays().length + (page.strays().length === 1 ? " link names" : " links name") +
            " an agent that is not here now (removed, or renamed), so " + (page.strays().length === 1 ? "it is" : "they are") +
            " not drawn and match nothing. Delete them in the table."
      color: page.s.urgent
      font.family: page.s.fontFamily
      font.pixelSize: Style.font.caption
    }

    Text {
      width: parent.width
      visible: page.waitingLinks().length > 0
      wrapMode: Text.WordWrap
      textFormat: Text.PlainText
      text: page.waitingLinks().length + (page.waitingLinks().length === 1 ? " link names" : " links name") +
            " an application agent that is waiting for approval, so " + (page.waitingLinks().length === 1 ? "it counts" : "they count") +
            " for nothing until it is approved on the Application Agents tab. They come back as they were."
      color: page.s.dim
      font.family: page.s.fontFamily
      font.pixelSize: Style.font.caption
    }

    // An agent put in a team is offered the team's links.
    Rectangle {
      id: offerBar
      objectName: "teamOffer"
      width: parent.width
      visible: page.teamOffer !== null && page.offerLinks.length > 0
      height: offerColumn.implicitHeight + Style.space(16)
      radius: Style.space(8)
      color: Qt.rgba(page.s.accent.r, page.s.accent.g, page.s.accent.b, 0.08)
      border.color: Qt.rgba(page.s.accent.r, page.s.accent.g, page.s.accent.b, 0.5)
      Column {
        id: offerColumn
        x: Style.space(10)
        y: Style.space(8)
        width: parent.width - Style.space(20)
        spacing: Style.space(6)
        Text {
          width: parent.width
          wrapMode: Text.WordWrap
          textFormat: Text.PlainText
          text: page.teamOffer && page.offerLinks.length ? page.offerText(page.teamOffer, page.offerLinks) : ""
          color: page.s.foreground
          font.family: page.s.fontFamily
          font.pixelSize: Style.font.caption
        }
        Flow {
          width: parent.width
          spacing: Style.space(8)
          ActionButton {
            objectName: "giveTeamLinks"
            text: page.offerLinks.length ? "Give " + page.offerLinks.length + (page.offerLinks.length === 1 ? " link" : " links") : "Give links"
            bordered: true
            focusable: true
            enabled: !page.saving
            tooltipText: "Writes each as the agent's own link, with what the team's line carries now."
            fontFamily: page.s.fontFamily
            foreground: page.s.foreground
            onClicked: page.giveTeamLinks()
          }
          ActionButton {
            objectName: "skipTeamLinks"
            text: "Not now"
            bordered: true
            focusable: true
            fontFamily: page.s.fontFamily
            foreground: page.s.foreground
            onClicked: page.teamOffer = null
          }
        }
      }
    }

    // --- the inspector: what was clicked --------------------------------------------
    Text {
      width: parent.width
      visible: page.selectedLink() === null && page.selectedAgent() === "" && page.selectedTeam() === null && page.selectedLine() === null
      wrapMode: Text.WordWrap
      textFormat: Text.PlainText
      text: "Nothing selected. Tab reaches each agent, each team's outline and its dot, and each line's label; Enter opens it, the arrow keys move an agent or a team, Delete on a line's label asks to delete it. To group agents, drag one onto another, or open an agent and use Team with. To link into an application agent, open an agent and use Link to. An agent opens " + (page.beside ? "beside" : "below") + " the map; Every agent at a glance lists them all."
      color: page.s.dim
      font.family: page.s.fontFamily
      font.pixelSize: Style.font.caption
    }

    Column {
      id: linkInspector
      objectName: "linkInspector"
      width: parent.width
      spacing: Style.space(6)
      visible: page.selectedLink() !== null
      readonly property string from: page.selectedLink() ? page.selectedLink().from : ""
      readonly property string to: page.selectedLink() ? page.selectedLink().to : ""
      onFromChanged: deleteLine.disarm()
      onToChanged: deleteLine.disarm()
      Rectangle { width: parent.width; height: 1; color: page.s.faint }
      Text {
        width: parent.width
        elide: Text.ElideRight
        textFormat: Text.PlainText
        text: linkInspector.from !== "" ? page.labelOf(linkInspector.from) + "  →  " + page.labelOf(linkInspector.to) : ""
        color: page.s.foreground
        font.family: page.s.fontFamily
        font.pixelSize: Style.font.body
      }
      Text {
        width: parent.width
        visible: linkInspector.from !== "" && page.isTwoWay(linkInspector.from, linkInspector.to)
        wrapMode: Text.WordWrap
        textFormat: Text.PlainText
        text: "Drawn as one line because " + page.labelOf(linkInspector.to) + " → " + page.labelOf(linkInspector.from) + " carries the same. Change this way alone and it becomes two lines."
        color: page.s.dim
        font.family: page.s.fontFamily
        font.pixelSize: Style.font.caption
      }
      LinkEditor {
        width: parent.width
        visible: linkInspector.from !== ""
        pg: page
        from: linkInspector.from
        to: linkInspector.to
      }
      Flow {
        width: parent.width
        spacing: Style.space(8)
        ActionButton {
          readonly property bool there: linkInspector.from !== "" && page.linkOf(linkInspector.to, linkInspector.from) !== null
          visible: there || (linkInspector.from !== "" && !page.isAppLike(linkInspector.to))
          text: there ? "Go to " + page.labelOf(linkInspector.to) + " → " + page.labelOf(linkInspector.from) : "Also allow the reverse"
          bordered: true
          focusable: true
          enabled: there || (linkInspector.from !== "" && !page.isQuarantined(linkInspector.to))
          tooltipText: there ? "The reverse line is already there."
                       : page.isQuarantined(linkInspector.to) ? page.labelOf(linkInspector.to) + " is quarantined, so it starts nothing."
                       : "Adds " + page.labelOf(linkInspector.to) + " → " + page.labelOf(linkInspector.from) + " with the same abilities."
          fontFamily: page.s.fontFamily
          foreground: page.s.foreground
          onClicked: {
            var f = linkInspector.from, t = linkInspector.to
            if (!there) page.addReverse(f, t)
            page.select({ kind: "link", from: t, to: f })
          }
        }
        DangerButton {
          id: deleteLine
          text: "Delete line"
          question: linkInspector.from !== "" ? "Delete the link from " + page.labelOf(linkInspector.from) + " to " + page.labelOf(linkInspector.to) + "?" : ""
          confirmText: "Delete"
          maxWidth: linkInspector.width
          foreground: page.s.foreground
          fontFamily: page.s.fontFamily
          onConfirmed: {
            page.removeLink(linkInspector.from, linkInspector.to)
            page.select(null)
          }
        }
      }
    }

    // A team's inspector: what it is, its name, linking all of it at once.
    Column {
      id: teamInspector
      objectName: "teamInspector"
      width: parent.width
      spacing: Style.space(6)
      visible: page.selectedTeam() !== null
      readonly property var team: page.selectedTeam()
      readonly property string tname: team ? team.name : ""
      property string linkTo: ""
      Rectangle { width: parent.width; height: 1; color: page.s.faint }
      Text {
        width: parent.width
        elide: Text.ElideRight
        textFormat: Text.PlainText
        text: teamInspector.team ? teamInspector.tname + "  · team of " + teamInspector.team.members.length : ""
        color: page.s.foreground
        font.family: page.s.fontFamily
        font.pixelSize: Style.font.body
      }
      Text {
        width: parent.width
        wrapMode: Text.WordWrap
        textFormat: Text.PlainText
        text: teamInspector.team ? page.teamSentence(teamInspector.team).replace(/ Enter selects it; arrow keys move it\.$/, "") : ""
        color: page.s.dim
        font.family: page.s.fontFamily
        font.pixelSize: Style.font.caption
      }
      Row {
        spacing: Style.space(8)
        TextField {
          id: teamNameField
          objectName: "teamName"
          width: Math.min(Style.space(190), parent.width)
          text: teamInspector.tname
          foreground: page.s.foreground
          font.family: page.s.fontFamily
          Accessible.name: "Team name"
          onEditingFinished: page.renameTeam(teamInspector.tname, text)
        }
        Text {
          anchors.verticalCenter: parent.verticalCenter
          textFormat: Text.PlainText
          text: "name"
          color: page.s.dim
          font.family: page.s.fontFamily
          font.pixelSize: Style.font.caption
        }
      }
      Text {
        width: parent.width
        wrapMode: Text.WordWrap
        textFormat: Text.PlainText
        readonly property var mine: teamInspector.team ? page.plan.lines.filter(function(L) { return !L.inert && L.from === page.teamEnd(teamInspector.tname) }) : []
        text: "Reaches, one link from each member: " + (mine.length ? mine.map(function(L) { return page.endLabel(L.to) + " (" + L.allow.join(", ") + ")" }).join(" · ") : "nobody yet")
        color: page.s.dim
        font.family: page.s.fontFamily
        font.pixelSize: Style.font.caption
      }
      // Linking from the keyboard: the same as drawing from the outline's dot.
      Flow {
        width: parent.width
        spacing: Style.space(8)
        Dropdown {
          id: teamLinkToChoice
          objectName: "teamLinkTo"
          width: Math.min(Style.space(190), parent.width)
          showLabel: false
          readonly property var others: teamInspector.team ? page.ids.concat(page.appIds).filter(function(id) { return teamInspector.team.members.indexOf(id) < 0 }) : []
          options: others.map(function(id) { return { value: id, label: "Link all to " + page.labelOf(id) + (page.appIds.indexOf(id) >= 0 ? " (application agent)" : "") } })
          value: others.indexOf(teamInspector.linkTo) >= 0 ? teamInspector.linkTo : (others.length ? others[0] : "")
          foreground: page.s.foreground
          fontFamily: page.s.fontFamily
          onChanged: function(v) { teamInspector.linkTo = v }
        }
        ActionButton {
          objectName: "teamAddLinks"
          readonly property int adds: teamInspector.team && teamLinkToChoice.value !== "" ? page.withTeamLink(teamInspector.team.members, teamLinkToChoice.value).length - page.links.length : 0
          text: adds > 0 ? "Add " + adds + (adds === 1 ? " link" : " links") : "Add links"
          bordered: true
          focusable: true
          enabled: adds > 0 && teamInspector.team !== null && teamInspector.team.whole
          tooltipText: teamInspector.team && !teamInspector.team.whole ? "This team is only a group while a member is quarantined or no agent here: link its agents one at a time."
                     : adds > 0 ? "Writes one link from each member that has none to " + page.labelOf(teamLinkToChoice.value) + ", each carrying ask; add more in the line's inspector."
                                : "Every member already has a link to that agent."
          fontFamily: page.s.fontFamily
          foreground: page.s.foreground
          onClicked: page.drawLink(page.teamEnd(teamInspector.tname), teamLinkToChoice.value)
        }
        ActionButton {
          objectName: "disbandTeam"
          text: "Disband team"
          bordered: true
          focusable: true
          tooltipText: "Ungroups the agents. No link changes: a team grants nothing."
          fontFamily: page.s.fontFamily
          foreground: page.s.foreground
          onClicked: page.disbandTeam(teamInspector.tname)
        }
      }
    }

    // A team line's inspector: one link from each member, edited together.
    Column {
      id: teamLineInspector
      objectName: "teamLineInspector"
      width: parent.width
      spacing: Style.space(6)
      visible: page.selectedLine() !== null
      readonly property var line: page.selectedLine()
      Rectangle { width: parent.width; height: 1; color: page.s.faint }
      Text {
        width: parent.width
        elide: Text.ElideRight
        textFormat: Text.PlainText
        text: teamLineInspector.line ? page.endLabel(teamLineInspector.line.from) + "  →  " + page.endLabel(teamLineInspector.line.to) + (teamLineInspector.line.two ? "  · the same both ways" : "") : ""
        color: page.s.foreground
        font.family: page.s.fontFamily
        font.pixelSize: Style.font.body
      }
      Text {
        width: parent.width
        wrapMode: Text.WordWrap
        textFormat: Text.PlainText
        text: teamLineInspector.line ? page.lineSentence(teamLineInspector.line) + ". A change here is made on each of those saved links." : ""
        color: page.s.dim
        font.family: page.s.fontFamily
        font.pixelSize: Style.font.caption
      }
      ToggleChips {
        width: parent.width
        visible: teamLineInspector.line !== null
        options: page.abilities.map(function(a) {
          var l = teamLineInspector.line
          var to = l ? (page.isTeamEnd(l.to) ? "" : l.to) : ""
          var why = to !== "" && page.isAppLike(to) && page.intoApp.indexOf(a) < 0 ? page.applicationLine(page.labelOf(to))
                  : to !== "" && page.isQuarantined(to) && page.intoQuarantine.indexOf(a) < 0
                    ? page.labelOf(to) + " is quarantined: a link into it carries only ask and delegate." : ""
          return { value: a, label: a, tooltip: "Lets each member " + page.verbs[a] + " " + (l ? page.endLabel(l.to) : "") + ".", disabledReason: why }
        })
        chipStates: {
          var st = {}, l = teamLineInspector.line
          for (var i = 0; i < page.abilities.length; i++) st[page.abilities[i]] = l && l.saved.indexOf(page.abilities[i]) >= 0 ? "on" : "off"
          return st
        }
        foreground: page.s.foreground
        accent: page.s.accent
        fontFamily: page.s.fontFamily
        onToggled: function(value, state) { page.setLineAbility(teamLineInspector.line, value, state === "on") }
      }
      Row {
        spacing: Style.space(8)
        FocusSwitch {
          objectName: "teamAskFirst"
          accessibleName: "Ask me first"
          checked: teamLineInspector.line !== null && teamLineInspector.line.askFirst === true
          foreground: page.s.foreground
          accent: page.s.accent
          onToggled: page.setLineAskFirst(teamLineInspector.line, !(teamLineInspector.line !== null && teamLineInspector.line.askFirst === true))
        }
        Text {
          anchors.verticalCenter: parent.verticalCenter
          textFormat: Text.PlainText
          text: "Ask me first"
          color: page.s.foreground
          font.family: page.s.fontFamily
          font.pixelSize: Style.font.caption
        }
      }
      DangerButton {
        id: deleteTeamLine
        text: "Delete line"
        // Fixed when it is armed: what the question says is what is deleted.
        property var asked: null
        question: page.removalQuestion(deleteTeamLine.armed ? deleteTeamLine.asked : page.lineRemoval(teamLineInspector.line, page.savedLinks, page.savedQuarantine))
        confirmText: "Delete"
        enabled: !page.saving
        maxWidth: teamLineInspector.width
        foreground: page.s.foreground
        fontFamily: page.s.fontFamily
        onArmedChanged: if (armed) asked = page.lineRemoval(teamLineInspector.line, page.savedLinks, page.savedQuarantine)
        onConfirmed: {
          page.removeTeamLine(deleteTeamLine.asked)
          page.select(null)
        }
      }
    }
    // A drop in the zone arms the confirm; a Delete on a line's label arms
    // the line's.
    Connections {
      target: page
      function onPendingQuarantineChanged() {
        Qt.callLater(function() {
          page.forceLayout()
          if (page.pendingQuarantine !== "" && page.pendingQuarantine === agentInspector.aid) quarantineButton.arm()
        })
      }
      function onDeleteAskedChanged() {
        if (!page.deleteAsked) return
        page.deleteAsked = false
        Qt.callLater(function() { if (linkInspector.visible) deleteLine.arm() })
      }
    }
  }

    // Where the clicked agent's card goes when there is room. It is there
    // before anything is clicked, so a click never moves the map.
    Column {
      id: besideSlot
      visible: page.beside
      anchors.right: parent.right
      width: Math.max(Style.space(290), Math.round((parent.width - page.spacing) * 0.37))
      Card {
        width: parent.width
        visible: !agentCard.wanted
        title: "No agent selected"
        foreground: page.s.foreground
        fontFamily: page.s.fontFamily
        Text {
          width: parent.width
          wrapMode: Text.WordWrap
          textFormat: Text.PlainText
          text: "Click an agent on the map to change it here."
          color: page.s.dim
          font.family: page.s.fontFamily
          font.pixelSize: Style.font.caption
        }
      }
    }
  }

  // --- the links, as a table ------------------------------------------------------
  Card {
    width: parent.width
    visible: page.readable && page.view === "table"
    title: "Links"
    subtitle: (page.links.length === 1 ? "1 link" : page.links.length + " links") + " (at most " + page.linksMax + "). A link goes one way."
    foreground: page.s.foreground
    fontFamily: page.s.fontFamily

    Repeater {
      // Built only while the table is shown: 56 rows of chips for eight
      // agents, rebuilt on every save, behind a hidden map, cost seconds.
      model: page.readable && page.view === "table" ? page.links : []
      delegate: Column {
        id: row
        required property var modelData
        readonly property string from: modelData.from
        readonly property string to: modelData.to
        width: parent ? parent.width : 0
        spacing: Style.space(6)

        Rectangle { width: parent.width; height: 1; color: page.s.faint }

        Item {
          width: parent.width
          height: Math.max(pairText.implicitHeight, del.implicitHeight)
          Text {
            id: pairText
            anchors.left: parent.left
            anchors.right: del.left
            anchors.rightMargin: Style.space(8)
            anchors.verticalCenter: parent.verticalCenter
            elide: Text.ElideRight
            textFormat: Text.PlainText
            text: page.labelOf(row.from) + "  →  " + page.labelOf(row.to)
            color: page.s.foreground
            font.family: page.s.fontFamily
            font.pixelSize: Style.font.body
          }
          DangerButton {
            id: del
            anchors.right: parent.right
            anchors.verticalCenter: parent.verticalCenter
            text: "Delete"
            question: "Delete the link from " + page.labelOf(row.from) + " to " + page.labelOf(row.to) + "?"
            confirmText: "Delete"
            maxWidth: row.width
            foreground: page.s.foreground
            fontFamily: page.s.fontFamily
            onConfirmed: page.removeLink(row.from, row.to)
          }
        }

        LinkEditor {
          width: parent.width
          pg: page
          from: row.from
          to: row.to
        }
      }
    }

    Hint {
      width: parent.width
      text: "“Ask me first” is advisory for Trusted agents."
      detail: "The card is answered only from this screen, but an agent at Trust everything can run commands without asking, and so could set itself up to answer its own card. Below Trusted it would have to ask you first."
      foreground: page.s.foreground
      fontFamily: page.s.fontFamily
    }

    // Adding one: from, to, and a first ability of `ask`.
    Flow {
      width: parent.width
      spacing: Style.space(8)
      property string addFrom: page.ids.length > 0 ? page.ids[0] : ""
      property string addTo: page.ids.length > 1 ? page.ids[1] : ""
      id: adder
      Dropdown {
        width: Math.min(Style.space(150), parent.width)
        showLabel: false
        options: page.ids.map(function(id) { return { value: id, label: "From " + page.labelOf(id) } })
        value: adder.addFrom
        foreground: page.s.foreground
        fontFamily: page.s.fontFamily
        onChanged: function(v) { adder.addFrom = v }
      }
      Dropdown {
        width: Math.min(Style.space(150), parent.width)
        showLabel: false
        options: page.ids.concat(page.appIds).map(function(id) { return { value: id, label: "To " + page.labelOf(id) } })
        value: adder.addTo
        foreground: page.s.foreground
        fontFamily: page.s.fontFamily
        onChanged: function(v) { adder.addTo = v }
      }
      ActionButton {
        text: "Add link"
        bordered: true
        focusable: true
        enabled: adder.addFrom !== adder.addTo && page.linkOf(adder.addFrom, adder.addTo) === null
        tooltipText: adder.addFrom === adder.addTo ? "An agent needs no link to itself."
                     : page.linkOf(adder.addFrom, adder.addTo) !== null ? "That link is already there." : "A new link allows ask; add more on its row."
        fontFamily: page.s.fontFamily
        foreground: page.s.foreground
        onClicked: page.addLink(adder.addFrom, adder.addTo)
      }
    }
  }

  // --- the agents -------------------------------------------------------------------
  Card {
    width: parent.width
    visible: page.readable && page.view === "table"
    title: "Agents"
    subtitle: "Who each can reach, and who can reach it."
    foreground: page.s.foreground
    fontFamily: page.s.fontFamily
    Text {
      width: parent.width
      wrapMode: Text.WordWrap
      textFormat: Text.PlainText
      text: "A quarantined agent starts nothing, is only asked questions and given tasks with the brief alone, writes no communal note, and what it answers comes back marked. Quarantining it also ends its sessions and the chats shared with it; releasing it gives none of that back."
      color: page.s.dim
      font.family: page.s.fontFamily
      font.pixelSize: Style.font.caption
    }

    Repeater {
      model: page.readable && page.view === "table" ? page.ids : []
      delegate: Column {
        id: arow
        required property var modelData
        readonly property string aid: modelData
        readonly property bool held: page.isQuarantined(aid)
        width: parent ? parent.width : 0
        spacing: Style.space(4)

        Rectangle { width: parent.width; height: 1; color: page.s.faint }

        Item {
          width: parent.width
          height: Math.max(nameText.implicitHeight, qButton.implicitHeight, releaseButton.implicitHeight)
          Text {
            id: nameText
            anchors.left: parent.left
            anchors.right: arow.held ? releaseButton.left : qButton.left
            anchors.rightMargin: Style.space(8)
            anchors.verticalCenter: parent.verticalCenter
            elide: Text.ElideRight
            textFormat: Text.PlainText
            text: page.labelOf(arow.aid) + (arow.held ? "  · quarantined" : "") + (page.isOff(arow.aid) ? "  · switched off" : "")
            color: arow.held ? page.s.urgent : page.s.foreground
            font.family: page.s.fontFamily
            font.pixelSize: Style.font.body
          }
          DangerButton {
            id: qButton
            visible: !arow.held
            anchors.right: parent.right
            anchors.verticalCenter: parent.verticalCenter
            text: "Quarantine"
            question: page.quarantineQuestion(arow.aid)
            confirmText: "Quarantine"
            maxWidth: arow.width
            foreground: page.s.foreground
            fontFamily: page.s.fontFamily
            onConfirmed: page.quarantineAgent(arow.aid)
          }
          ActionButton {
            id: releaseButton
            visible: arow.held
            anchors.right: parent.right
            anchors.verticalCenter: parent.verticalCenter
            text: "Release"
            bordered: true
            focusable: true
            tooltipText: "Ends the quarantine. It gets back no link, session or chat it lost."
            fontFamily: page.s.fontFamily
            foreground: page.s.foreground
            onClicked: page.releaseAgent(arow.aid)
          }
        }
        Text {
          width: parent.width
          wrapMode: Text.WordWrap
          textFormat: Text.PlainText
          text: "Can reach: " + page.reachWords(page.reachNow(arow.aid))
          color: page.s.dim
          font.family: page.s.fontFamily
          font.pixelSize: Style.font.caption
        }
        Text {
          width: parent.width
          wrapMode: Text.WordWrap
          textFormat: Text.PlainText
          text: "Reached by: " + page.reachWords(page.reachedNow(arow.aid))
          color: page.s.dim
          font.family: page.s.fontFamily
          font.pixelSize: Style.font.caption
        }
      }
    }
  }

  // --- the work going along the links -----------------------------------------------
  // Tasks between agents (collab.py): what one asked, delegated or passed
  // to another, open first, then the last few finished. Here because a task
  // only travels along a link above and is judged against it at every step;
  // until the Chats tab went it sat on each agent's Agents → Chats,
  // filtered to that agent. Read from the state file's `tasks` (s.vTasks);
  // Cancel is `agentvoice tasks cancel ID`, the one the CLI offers.
  readonly property var collaborationTasks: {
    var open = [], finished = []
    for (var task of (s.vTasks || [])) {
      if (!task) continue
      if (task.state === "pending" || task.state === "active") open.push(task)
      else if (["completed", "cancelled", "failed", "refused"].indexOf(task.state) >= 0) finished.push(task)
    }
    // The daemon publishes tasks oldest first.
    return open.concat(finished.reverse().slice(0, 5))
  }
  function taskCaption(task) {
    var status = task.state
    if (task.state === "active") {
      status = "working"
    } else if (task.state === "pending") {
      status = task.kind === "pass" ? "passing" : "queued"
      var place = Number(task.position) || 0
      if (place > 0) {
        var suffix = place % 100 >= 11 && place % 100 <= 13 ? "th"
                     : (["th", "st", "nd", "rd"][place % 10] || "th")
        status += " (" + place + suffix + " in line)"
      }
    }
    return (task.from_label || task.from) + " → " + (task.to_label || task.to) + " · "
           + (task.kind && status.indexOf("passing") !== 0 ? task.kind + " · " : "") + status
           + (task.reason ? " · " + task.reason : "")
  }

  Process {
    id: taskCanceller
    property string note: ""
    property bool launched: false
    onStarted: launched = true
    onRunningChanged: if (!running && !launched) note = "Could not start agentvoice."
    stderr: StdioCollector {
      onStreamFinished: {
        var message = text.trim()
        if (message !== "") taskCanceller.note = message
      }
    }
  }

  // --- the agent clicked ----------------------------------------------------------
  // Its links and, for a voice agent, how it works with the others: not a
  // link's, so here whether the crew is drawn, listed or cannot be read.
  Column {
    id: belowSlot
    width: parent.width
    visible: !page.beside && agentCard.wanted
  }
  Card {
    id: agentCard
    objectName: "agentCard"
    parent: page.beside ? besideSlot : belowSlot
    width: parent ? parent.width : 0
    readonly property string aid: page.selectedAgent()
    readonly property bool app: aid !== "" && page.appIds.indexOf(aid) >= 0
    // An application agent has only what the map says of it.
    readonly property bool wanted: aid !== "" && (!app || (page.readable && page.view === "map"))
    visible: wanted
    title: aid === "" ? "" : page.labelOf(aid)
    subtitle: aid === "" ? ""
              : (page.readable && page.view === "map" ? "selected on the map" : "selected") +
                (app ? " · application agent" : "") +
                (page.isQuarantined(aid) ? " · quarantined" : "") +
                (page.isOff(aid) ? " · switched off" : "")
    foreground: page.s.foreground
    fontFamily: page.s.fontFamily

    Column {
      id: agentInspector
      objectName: "agentInspector"
      width: parent.width
      spacing: Style.space(6)
      visible: aid !== "" && page.readable && page.view === "map"
      readonly property string aid: page.selectedAgent()
      readonly property bool held: aid !== "" && page.isQuarantined(aid)
      readonly property bool app: aid !== "" && page.appIds.indexOf(aid) >= 0
      readonly property var team: aid === "" ? null : page.teamIn(page.plan, aid)
      property string linkTo: ""
      property string teamWith: ""
      // Another agent: nothing asked or picked about the last one stays.
      onAidChanged: {
        linkTo = ""
        teamWith = ""
        if (page.pendingQuarantine !== "" && page.pendingQuarantine !== aid)
          page.quarantineCancelled(page.pendingQuarantine)
        if (quarantineButton.armedFor !== aid) quarantineButton.disarm()
      }
      Text {
        width: parent.width
        visible: !agentInspector.app
        wrapMode: Text.WordWrap
        textFormat: Text.PlainText
        text: agentInspector.aid === "" ? "" : "Can reach: " + page.reachWords(page.reachNow(agentInspector.aid))
        color: page.s.dim
        font.family: page.s.fontFamily
        font.pixelSize: Style.font.caption
      }
      Text {
        width: parent.width
        wrapMode: Text.WordWrap
        textFormat: Text.PlainText
        text: agentInspector.aid === "" ? "" : "Reached by: " + page.reachWords(page.reachedNow(agentInspector.aid))
        color: page.s.dim
        font.family: page.s.fontFamily
        font.pixelSize: Style.font.caption
      }
      Text {
        width: parent.width
        visible: agentInspector.app
        wrapMode: Text.WordWrap
        textFormat: Text.PlainText
        text: page.isFocusedApp(agentInspector.aid)
              ? "Only you can ask it, so a link into it carries nothing."
                + (page.canOpen(agentInspector.aid) ? " To change that, turn on “Let my agents ask it anyway” under Access on the Application Agents tab." : "")
              : "It is asked questions and given tasks by the agents linked to it, and starts nothing itself. Draw a line from another agent's dot onto it, or open that agent and use Link to. Manage it on the Application Agents tab."
        color: page.s.dim
        font.family: page.s.fontFamily
        font.pixelSize: Style.font.caption
      }
      AppHeldLine {
        s: page.s
        agent: agentInspector.app ? (page.appRowOf(agentInspector.aid) || ({})) : ({})
        width: parent.width
      }
      // Linking from the keyboard: the same as drawing a line.
      Flow {
        width: parent.width
        spacing: Style.space(8)
        visible: !agentInspector.held && !agentInspector.app
        Dropdown {
          id: linkToChoice
          width: Math.min(Style.space(170), parent.width)
          showLabel: false
          readonly property var others: page.ids.concat(page.appIds).filter(function(id) { return id !== agentInspector.aid })
          options: others.map(function(id) { return { value: id, label: "Link to " + page.labelOf(id) + (page.appIds.indexOf(id) >= 0 ? " (application agent)" : "") } })
          value: others.indexOf(agentInspector.linkTo) >= 0 ? agentInspector.linkTo : (others.length ? others[0] : "")
          foreground: page.s.foreground
          fontFamily: page.s.fontFamily
          onChanged: function(v) { agentInspector.linkTo = v }
        }
        ActionButton {
          text: "Add link"
          bordered: true
          focusable: true
          enabled: linkToChoice.value !== "" && page.linkOf(agentInspector.aid, linkToChoice.value) === null
          tooltipText: page.linkOf(agentInspector.aid, linkToChoice.value) !== null ? "That link is already there." : "A new line allows ask; add more in its inspector."
          fontFamily: page.s.fontFamily
          foreground: page.s.foreground
          onClicked: page.drawLink(agentInspector.aid, linkToChoice.value)
        }
      }
      // Teams: a way to group agents, nothing more.
      Text {
        width: parent.width
        visible: agentInspector.team !== null
        wrapMode: Text.WordWrap
        textFormat: Text.PlainText
        text: agentInspector.team ? "In " + agentInspector.team.name + ". A team grants nothing: its outline and lines are drawn from the saved links." : ""
        color: page.s.dim
        font.family: page.s.fontFamily
        font.pixelSize: Style.font.caption
      }
      Flow {
        width: parent.width
        spacing: Style.space(8)
        visible: !agentInspector.held && !agentInspector.app && agentInspector.aid !== ""
        ActionButton {
          objectName: "leaveTeam"
          visible: agentInspector.team !== null
          text: "Leave " + (agentInspector.team ? agentInspector.team.name : "team")
          bordered: true
          focusable: true
          tooltipText: "Takes it out of the team. No link changes."
          fontFamily: page.s.fontFamily
          foreground: page.s.foreground
          onClicked: page.leaveTeam(agentInspector.aid)
        }
        Dropdown {
          id: teamWithChoice
          objectName: "teamWith"
          visible: agentInspector.team === null
          width: Math.min(Style.space(190), parent.width)
          showLabel: false
          readonly property var choices: agentInspector.aid === "" || agentInspector.team !== null ? [] : page.teamChoices(agentInspector.aid)
          options: choices
          value: choices.some(function(c) { return c.value === agentInspector.teamWith }) ? agentInspector.teamWith : (choices.length ? choices[0].value : "")
          foreground: page.s.foreground
          fontFamily: page.s.fontFamily
          onChanged: function(v) { agentInspector.teamWith = v }
        }
        ActionButton {
          objectName: "teamUp"
          visible: agentInspector.team === null
          text: "Team up"
          bordered: true
          focusable: true
          enabled: teamWithChoice.value !== ""
          tooltipText: teamWithChoice.value === "" ? "There is nobody to team up with." : "Puts it in a team with the one chosen. A team grants nothing."
          fontFamily: page.s.fontFamily
          foreground: page.s.foreground
          onClicked: page.teamUp(agentInspector.aid, teamWithChoice.value)
        }
      }
      DangerButton {
        id: quarantineButton
        // Whose question this is, whoever is clicked while it is up.
        property string armedFor: ""
        onArmedChanged: if (armed) armedFor = agentInspector.aid
        visible: !agentInspector.held && !agentInspector.app && agentInspector.aid !== ""
        text: "Quarantine"
        question: agentInspector.aid !== "" ? page.quarantineQuestion(agentInspector.aid) : ""
        confirmText: "Quarantine"
        maxWidth: agentInspector.width
        foreground: page.s.foreground
        fontFamily: page.s.fontFamily
        onConfirmed: page.quarantineAgent(quarantineButton.armedFor)
        onCancelled: page.quarantineCancelled(quarantineButton.armedFor)
      }
      ActionButton {
        visible: agentInspector.held
        text: "Release"
        bordered: true
        focusable: true
        tooltipText: "Ends the quarantine. It gets back no link, session or chat it lost."
        fontFamily: page.s.fontFamily
        foreground: page.s.foreground
        onClicked: page.releaseAgent(agentInspector.aid)
      }
    }

    // Built again for each agent clicked, with an AgentContext that stays
    // on that agent, so a pick or an open question never moves to another.
    Loader {
      id: collabLoader
      width: parent.width
      readonly property string aid: agentCard.app ? "" : agentCard.aid
      readonly property var builtFor: ({ id: "" })
      active: false
      visible: active
      onAidChanged: renew()
      Component.onCompleted: renew()
      function renew() {
        active = false
        builtFor.id = aid
        active = aid !== ""
      }
      sourceComponent: Column {
        objectName: "agent-collab"
        spacing: Style.space(8)
        AgentContext { id: who; s: page.s; agentId: collabLoader.builtFor.id }
        ToolSwitches {
          width: parent.width
          program: who.program
          collaboration: who.collaboration
          acceptsWork: who.acceptsWork
          chatSearch: who.chatSearch
          agentLabel: who.label
          quarantined: page.readable ? page.isQuarantined(who.agentId) : "unreadable"
          chatsSaved: page.s.setting("saveChats", false) === true
          foreground: page.s.foreground
          accent: page.s.accent
          urgent: page.s.urgent
          fontFamily: page.s.fontFamily
          onCollaborationPicked: function(value) { page.writeAgent(who, "collaboration", value) }
          onAcceptsWorkPicked: function(value) { page.writeAgent(who, "acceptsWork", value) }
          onChatSearchPicked: function(value) { page.writeAgent(who, "chatSearch", value) }
          waits: function(field) { return waiting.waits(["field:" + who.agentId + ":" + field]) }
        }
        TextLink {
          text: who.label + "'s other settings ›"
          foreground: page.s.foreground
          accent: page.s.accent
          font.family: page.s.fontFamily
          onActivated: page.s.goTo("agents", who.agentId)
        }
      }
    }
  }

  // --- every agent at a glance ------------------------------------------------------
  // What each can do now, not only what is saved for it. The lists of which
  // program can do what are ToolSwitches' own.
  ToolSwitches { id: programs; visible: false }
  Card {
    objectName: "crewGlance"
    width: parent.width
    title: "Every agent at a glance"
    subtitle: "Click one to change it."
    foreground: page.s.foreground
    fontFamily: page.s.fontFamily
    Repeater {
      model: page.ids
      delegate: Column {
        id: glance
        required property var modelData
        readonly property string aid: modelData
        readonly property bool held: page.isQuarantined(aid)
        readonly property string reaches: "reaches " + page.reachWords(page.reachNow(aid))
        readonly property var says: {
          var h = page.handsOn(who)
          var out = [h === "cannot" ? "starts no work itself" : "hands on: " + h]
          if (page.takesWork(who) !== "") out.push("takes: " + page.takesWork(who))
          out.push("chats: " + page.searches(who))
          return out
        }
        width: parent ? parent.width : 0
        spacing: Style.space(4)
        AgentContext { id: who; s: page.s; agentId: glance.aid }
        Rectangle { width: parent.width; height: 1; color: page.s.faint }
        Flow {
          width: parent.width
          spacing: Style.space(8)
          ActionButton {
            id: pick
            objectName: "glance:" + glance.aid
            text: page.labelOf(glance.aid)
            width: Math.min(implicitWidth, parent.width)
            bordered: true
            focusable: true
            accessibleName: "Change " + page.labelOf(glance.aid) + ": " + glance.reaches + ", " + glance.says.join(", ")
                            + (glance.held ? ", quarantined" : "") + (page.isOff(glance.aid) ? ", switched off" : "")
            foreground: page.s.foreground
            fontFamily: page.s.fontFamily
            onClicked: page.showAgent(glance.aid)
          }
          Text {
            width: Math.min(implicitWidth, parent.width)
            height: Math.max(implicitHeight, pick.implicitHeight)
            verticalAlignment: Text.AlignVCenter
            wrapMode: Text.WordWrap
            textFormat: Text.PlainText
            text: glance.reaches + (glance.held ? " · quarantined" : "") + (page.isOff(glance.aid) ? " · switched off" : "")
            color: glance.held ? page.s.urgent : page.s.dim
            font.family: page.s.fontFamily
            font.pixelSize: Style.font.caption
          }
        }
        Flow {
          width: parent.width
          spacing: Style.space(6)
          Repeater {
            model: glance.says
            delegate: Pill {
              required property var modelData
              width: Math.min(implicitWidth, parent ? parent.width : implicitWidth)
              text: modelData
              foreground: page.s.foreground
              fontFamily: page.s.fontFamily
            }
          }
        }
      }
    }
  }

  CardGrid {
    width: parent.width
    // --- teams, listed -----------------------------------------------------------------
    // The map draws them (an outline round the boxes); this lists what is saved,
    // including a team the map cannot draw now (a member quarantined), and ungroups.
    Card {
      objectName: "crewTeams"
      title: "Teams"
      subtitle: "They grant nothing by themselves."
      foreground: page.s.foreground
      fontFamily: page.s.fontFamily

      Text {
        width: parent.width
        wrapMode: Text.WordWrap
        textFormat: Text.PlainText
        text: (page.teams.length === 0 ? "No teams saved yet."
               : page.teams.length === 1 ? "1 team saved."
               : page.teams.length + " teams saved.") +
              " Group agents by dragging one onto another on the map, or open an agent and use Team with. Saved links still decide who reaches whom."
        color: page.s.dim
        font.family: page.s.fontFamily
        font.pixelSize: Style.font.caption
      }
      Repeater {
        model: page.teams
        delegate: Item {
          id: trow
          required property var modelData
          width: parent ? parent.width : 0
          height: Math.max(tlabel.implicitHeight, tdisband.implicitHeight)
          Text {
            id: tlabel
            anchors.left: parent.left
            anchors.right: tdisband.left
            anchors.rightMargin: Style.space(8)
            anchors.verticalCenter: parent.verticalCenter
            wrapMode: Text.WordWrap
            textFormat: Text.PlainText
            text: trow.modelData.name + ": " + trow.modelData.members.map(function(id) { return page.labelOf(id) }).join(", ")
                  + (page.teamNamed(page.plan, trow.modelData.name) ? "" : "  (not drawn now: it needs two agents that are not quarantined)")
            color: page.s.foreground
            font.family: page.s.fontFamily
            font.pixelSize: Style.font.caption
          }
          ActionButton {
            id: tdisband
            anchors.right: parent.right
            anchors.verticalCenter: parent.verticalCenter
            text: "Disband"
            bordered: true
            focusable: true
            accessibleName: "Disband " + trow.modelData.name
            tooltipText: "Ungroups the agents. No link changes."
            foreground: page.s.foreground
            fontFamily: page.s.fontFamily
            fontSize: Style.font.caption
            onClicked: page.disbandTeam(trow.modelData.name)
          }
        }
      }
      ActionButton {
        visible: page.teams.length > 1
        text: "Clear teams"
        bordered: true
        focusable: true
        foreground: page.s.foreground
        fontFamily: page.s.fontFamily
        onClicked: page.writeTeams([])
      }
    }

    Card {
      objectName: "crewTasks"
      title: "Tasks between agents"
      subtitle: "Asked, delegated or passed along a link above."
      foreground: page.s.foreground
      fontFamily: page.s.fontFamily

      Text {
        width: parent.width
        visible: page.collaborationTasks.length === 0
        wrapMode: Text.WordWrap
        textFormat: Text.PlainText
        text: "No tasks between agents right now. Passing a chat to another agent shows here."
        color: page.s.dim
        font.family: page.s.fontFamily
        font.pixelSize: Style.font.body
      }
      Repeater {
        model: page.collaborationTasks
        Item {
          id: taskRow
          required property var modelData
          readonly property bool isOpen: modelData.state === "pending" || modelData.state === "active"
          width: parent ? parent.width : 0
          height: Math.max(taskText.implicitHeight, isOpen ? cancelTask.implicitHeight : 0)

          Text {
            id: taskText
            anchors.left: parent.left
            anchors.right: taskRow.isOpen ? cancelTask.left : parent.right
            anchors.rightMargin: taskRow.isOpen ? Style.space(8) : 0
            anchors.verticalCenter: parent.verticalCenter
            wrapMode: Text.Wrap
            textFormat: Text.PlainText
            text: page.taskCaption(taskRow.modelData)
            color: taskRow.isOpen ? page.s.foreground : page.s.dim
            font.family: page.s.fontFamily
            font.pixelSize: Style.font.caption
          }
          ActionButton {
            id: cancelTask
            anchors.right: parent.right
            anchors.verticalCenter: parent.verticalCenter
            visible: taskRow.isOpen
            enabled: !taskCanceller.running
            text: "Cancel"
            bordered: true
            focusable: true
            foreground: page.s.foreground
            fontFamily: page.s.fontFamily
            fontSize: Style.font.caption
            tooltipText: "Cancel this task: " + page.taskCaption(taskRow.modelData)
            onClicked: {
              taskCanceller.note = ""
              taskCanceller.launched = false
              taskCanceller.command = ["agentvoice", "tasks", "cancel", String(taskRow.modelData.id)]
              taskCanceller.running = true
            }
          }
        }
      }
      Text {
        width: parent.width
        visible: text !== ""
        wrapMode: Text.WordWrap
        textFormat: Text.PlainText
        text: taskCanceller.note
        color: page.s.urgent
        font.family: page.s.fontFamily
        font.pixelSize: Style.font.caption
      }
    }
  }

  // One link's abilities, Ask me first and what it amounts to: a table row
  // and the map's inspector both draw this, and both edit through `pg`.
  component LinkEditor: Column {
    id: ed
    property var pg
    property string from: ""
    property string to: ""
    readonly property var link: from !== "" && pg ? pg.linkOf(from, to) : null
    spacing: Style.space(6)

    ToggleChips {
      width: parent.width
      options: ed.pg.abilities.map(function(a) {
        var why = ed.pg.isAppLike(ed.from) ? ed.pg.labelOf(ed.from) + " is an application agent, so it starts nothing."
                : ed.pg.isAppLike(ed.to) && ed.pg.intoApp.indexOf(a) < 0 ? ed.pg.applicationLine(ed.pg.labelOf(ed.to))
                : ed.pg.heldIds.indexOf(ed.to) >= 0 && !(ed.link && ed.link.allow.indexOf(a) >= 0) ? ed.pg.waitingLine(ed.pg.labelOf(ed.to))
                : ed.pg.isQuarantined(ed.from) ? ed.pg.labelOf(ed.from) + " is quarantined, so it starts nothing."
                : ed.pg.isQuarantined(ed.to) && ed.pg.intoQuarantine.indexOf(a) < 0
                  ? ed.pg.labelOf(ed.to) + " is quarantined: a link into it carries only ask and delegate." : ""
        return { value: a, label: a, tooltip: "Lets " + ed.pg.labelOf(ed.from) + " " + ed.pg.verbs[a] + " " + ed.pg.labelOf(ed.to) + ".",
                 disabledReason: why }
      })
      chipStates: {
        var st = {}
        for (var i = 0; i < ed.pg.abilities.length; i++)
          st[ed.pg.abilities[i]] = ed.link && ed.link.allow.indexOf(ed.pg.abilities[i]) >= 0 ? "on" : "off"
        return st
      }
      foreground: ed.pg.s.foreground
      accent: ed.pg.s.accent
      fontFamily: ed.pg.s.fontFamily
      onToggled: function(value, state) { ed.pg.setAbility(ed.from, ed.to, value, state === "on") }
    }
    Row {
      spacing: Style.space(8)
      FocusSwitch {
        // Found by name by bench/preview/targets/crew.qml.
        objectName: "askFirst"
        enabled: !(ed.pg.heldIds.indexOf(ed.to) >= 0 && ed.link !== null && ed.link.askFirst === true)
        accessibleName: "Ask me first"
        checked: ed.link !== null && ed.link.askFirst === true
        foreground: ed.pg.s.foreground
        accent: ed.pg.s.accent
        onToggled: ed.pg.setAskFirst(ed.from, ed.to, !(ed.link !== null && ed.link.askFirst === true))
      }
      Text {
        anchors.verticalCenter: parent.verticalCenter
        textFormat: Text.PlainText
        text: "Ask me first" + (ed.pg.trustOf(ed.from) === "trusted" ? " (advisory: " + ed.pg.labelOf(ed.from) + " is Trusted)" : "")
        color: ed.pg.s.foreground
        font.family: ed.pg.s.fontFamily
        font.pixelSize: Style.font.caption
      }
    }
    Text {
      width: parent.width
      wrapMode: Text.WordWrap
      textFormat: Text.PlainText
      text: ed.from !== "" ? ed.pg.effectiveLine(ed.from, ed.to) : ""
      color: ed.pg.s.dim
      font.family: ed.pg.s.fontFamily
      font.pixelSize: Style.font.caption
    }
  }
}
