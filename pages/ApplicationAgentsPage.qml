import QtQuick
import Quickshell.Io
import qs.Commons
import qs.Commons as Commons
import qs.Ui
import ".."
import "../ui"
import "../ui/parts"

// Application Agents (G1 items 2, 3, 6, 7, 8, 11, 17, 24, 25, 27; node E5; app
// agents v2, 2026-12-27).
//
// Every agent in ~/.config/agentvoice/app-agents/ is a card across the top;
// the chosen one is below: what it is for and whether it is held to its rules
// (ui/AppHero), what it waits for (ui/AppApproval), Access (ui/AppAccess), its
// own settings (ui/parts), what it did last. This is the one home of
// `appAgentApprovals` and the only place anything is approved: Approve writes
// the entry from the card as it was drawn (its fingerprint included, never one
// read again at the click), by writeApprovals() and nowhere else. The list is
// what `agentvoice app list --json --page` reports; the files are never read
// here. Revoke and Remove are `agentvoice app revoke` (Remove: `agentvoice app
// remove`, which also moves the folder to the trash). An agent's own settings
// are changed by `agentvoice app change`, run here and nowhere else.
//
// Everything a manifest says is untrusted text: plain text only, never an
// instruction, never argv. The one thing the page puts in argv is an id, and
// only after it matches the agent id pattern.
Column {
  id: page

  required property var s

  spacing: Style.space(12)
  // Clear of the line under the window's own title.
  topPadding: Style.space(6)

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
    // Agent Voice counts less than is saved until the person answers: they
    // differ, and neither is behind.
    if (page.waitsFor(r)) return true
    // On a program that only ever gives Ask, that is what it was granted.
    if (r.granted.level !== (page.focusedOnly(r) ? "ask" : page.grantedLevel(e, asked))) return false
    if (r.granted.listen !== (e.listen === undefined || e.listen === true)) return false
    if (typeof e.model === "string" && e.model !== "" && r.granted.model !== e.model) return false
    if (typeof e.effort === "string" && e.effort !== "" && r.granted.effort !== undefined && r.granted.effort !== e.effort) return false
    // The program decides what the level means, so a change of it counts too.
    var own = typeof e.program === "string" && e.program !== "" ? e.program : r.manifest && r.manifest.model ? r.manifest.model.program : ""
    if (own && r.granted.program !== undefined && r.granted.program !== own) return false
    return true
  }
  function pendingRevokes() {
    return page.attempts.filter(function(at) {
      if (page.listingSerial < at.serial + 2 || page.reloads <= at.reload) return true
      // Both read again and again since, and still not the same: nothing is on
      // its way any more (disagreeing() goes on holding what differs).
      if (page.listingSerial >= at.serial + 5 && page.reloads >= at.reload + 2) return false
      var e = page.entryOf(at.id)
      // With no folder there is no row to agree with, and liveList leaves its
      // entry out of every write anyway.
      // The same for one that is refused.
      var row = page.rowOf(at.id)
      if (row === null || row.state === "refused") return false
      if (!page.shownApproved(at.id)) return e !== null
      return e === null || !page.entryMatches(e, page.rowOf(at.id))
    }).map(function(at) { return at.id })
  }
  // Agents whose saved approval is not what the latest listing shows for it:
  // one of the two is behind, and a list written now could bring back what was
  // just taken away, or leave out what was just given.
  function disagreeing() {
    return page.approvals.filter(function(e) {
      var r = e && typeof e === "object" ? page.rowOf(e.id) : null
      if (r === null || r.granted === undefined) return false
      if (page.shownApproved(e.id)) return !page.entryMatches(e, r)
      return r.state === "unapproved" && e.fingerprint === r.fingerprint
    }).map(function(e) { return e.id })
  }
  // Why a write has to wait for the last one to be seen, "" when it need not.
  // Lasts about a second: one list is saved, read back and listed at a time.
  function waitWhy() {
    if (page.settling !== null) return "Saving the approval of " + page.settling.id + "; try again in a moment."
    if (page.unsent("appAgentApprovals")) return "Saving the last change; try again in a moment."
    var odd = page.disagreeing()
    // The same after three listings, with the settings read twice since: neither
    // is behind, they just differ (a name edited by hand that the daemon does
    // not take), and only a write can mend it.
    if (page.oddSince !== null && page.oddSince.key === page.oddKey(odd) && page.listingSerial >= page.oddSince.serial + 3
        && page.reloads >= page.oddSince.reload + 2) return ""
    return odd.length === 0 ? "" : "Waiting for the saved approval of " + odd.join(", ") + " to be read again; try again in a moment."
  }
  property var oddSince: null      // { key, serial, reload }: what disagrees, and since when
  // Which ones, and in what: another difference starts the wait again.
  function oddKey(ids) {
    return ids.length === 0 ? "" : JSON.stringify(ids.map(function(id) {
      var r = page.rowOf(id)
      return [page.approvals.filter(function(e) { return e && e.id === id }), r ? [r.state, r.approvedFingerprint, r.granted] : null]
    }))
  }
  function watchDisagreement() {
    var key = page.oddKey(page.disagreeing())
    if (key === "") { page.oddSince = null; return }
    if (page.oddSince === null || page.oddSince.key !== key) {
      page.oddSince = { key: key, serial: page.listingSerial, reload: page.reloads }
    }
    // Both read again soon, not at the next five seconds.
    if (page.listingSerial < page.oddSince.serial + 3 || page.reloads < page.oddSince.reload + 2) { page.s.store.reload(); soon.restart() }
  }
  function liveList(list, keepId) {
    return list.filter(function(e) {
      if (!e || typeof e !== "object" || typeof e.id !== "string") return false
      // The one approved a moment ago is not listed as approved yet.
      return e.id === keepId || page.shownApproved(e.id)
             || (page.settling !== null && e.id === page.settling.id && e.fingerprint === page.settling.fingerprint)
    })
  }
  // `leaving`: the last chance to write, so nothing is waited for: leave() has
  // built the list on what the store is sending, or on the file as it is now.
  function writeRefusal(list, target, leaving) {
    if (!page.reportOk) return "The list of application agents could not be read just now, so nothing is written."
    if (page.job !== null) return "A revoke is running; try again when it has finished."
    var pending = pendingRevokes()
    if (pending.length > 0)
      return "Waiting to see the result of the revoke or remove of " + pending.join(", ") + "; try again in a moment."
    if (page.waitWhy() !== "" && leaving !== true) return page.waitWhy()
    if (target !== undefined && !list.some(function(e) { return e.id === target }))
      return "That agent is not shown as approved right now, so nothing is written."
    if (listBytes(list) > page.hardBytes)
      return "The saved approvals are longer than " + (page.hardBytes / 1024) + " KiB, which can be written back; " +
             "the list was edited by hand past what can be written. Fix it in the settings file."
    return growthRefusal(list)
  }
  function writeApprovals(list, keepId, target, leaving) {
    var live = liveList(list, keepId)
    var why = writeRefusal(live, target, leaving)
    page.writeNote = why
    if (why !== "") return false
    if (keepId !== undefined) {
      var kept = live.filter(function(e) { return e.id === keepId })[0]
      page.settling = { id: keepId, fingerprint: kept ? kept.fingerprint : "", serial: page.listingSerial }
      // Said to be an approval. No other write is one, whatever it holds.
      page.s.putApproval(live, keepId)
    } else page.s.put("appAgentApprovals", live)
    return true
  }

  // An approval just written: until a listing shows it the agent still reads as
  // not approved, and any other write would leave its entry out (liveList).
  property var settling: null      // { id, fingerprint, serial }
  // The store still has a change of this key to send, or to see come back.
  // `pending` alone is not enough: a value changed and changed back is dropped
  // from it while the write is still queued.
  function unsent(key) {
    var t = page.s.store
    return page.sending(key) || (!!t.pending && t.pending[key] !== undefined)
  }
  // Still to be written, or being written: not yet anything another window
  // could have answered with a revoke.
  function sending(key) {
    var t = page.s.store
    return (!!t.inFlight && t.inFlight.key === key) || (t.queue || []).some(function(q) { return q.key === key })
  }
  function settleApproval() {
    var w = page.settling
    if (w === null) return
    // Counted from when the store had nothing left to send.
    if (page.unsent("appAgentApprovals")) { w.serial = page.listingSerial; return }
    var r = page.rowOf(w.id)
    if ((r !== null && r.state === "approved" && r.approvedFingerprint === w.fingerprint)
        || page.listingSerial >= w.serial + 3) page.settling = null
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
  // Something of it was changed outside these pages and waits for the person
  // (daemon/hold.py): `held`, it does not start; `part`, the rest of it runs.
  function holdState(r) { return r && r.hold && typeof r.hold === "object" ? plain(r.hold.state) : "" }
  // What `what` ("level", "program") counts as until it is confirmed, for the
  // control that sets it; "" when it counts.
  function heldWas(r, what) {
    var hit = page.waitsFor(r) ? page.list(r.hold.changes).filter(function(x) { return x && (x.what === what || (what === "level" && x.what === "approval")) })[0] : null
    return hit ? "⚠  This doesn't count yet. Until you confirm it: " + (plain(hit.was) || "none") + "." : ""
  }
  function waitsFor(r) { return ["held", "part"].indexOf(page.holdState(r)) >= 0 }
  // The saved entry as far as it counts: what this page writes starts from
  // here, so what stands in the settings file and nobody confirmed is not
  // carried on by the next Approve or the next small change. Agent Voice from
  // before `hold` counts all of it.
  function counted(id) {
    var e = entryOf(id), r = page.rowOf(id)
    if (e === null || r === null || page.holdState(r) === "" || !r.granted || typeof r.granted !== "object") return e
    var g = r.granted, own = r.manifest && r.manifest.model ? r.manifest.model : {}, out = Object.assign({}, e)
    // On a program that only ever gives Ask the report says Ask whatever was
    // granted for the others: only a level that waits is taken down there, by
    // itself or with an approval nobody confirmed.
    if (page.levels.indexOf(g.level) >= 0
        && (!page.focusedOnly(r) || page.list(r.hold.changes).some(function(x) { return x && ["level", "approval"].indexOf(x.what) >= 0 }))) out.level = g.level
    if (typeof g.listen === "boolean") out.listen = g.listen
    ;["program", "model", "effort"].forEach(function(k) {
      if (typeof g[k] === "string" && (plain(e[k]) || plain(own[k])) !== g[k]) out[k] = g[k]
    })
    var any = page.askAnywayOf(r)
    if (any === null || !any.on) delete out.askAnyway
    return out
  }
  // Where a small change starts from. Before the first list is confirmed nothing
  // counts yet, so `counted` would throw away every level the person ever gave:
  // then the entry stays as it is, and the list still asks about all of it (a
  // save confirms only the field that was changed).
  function changeable(id) {
    var h = page.report ? page.report.hold : null
    return h && ["first", "lost"].indexOf(h.state) >= 0 ? entryOf(id) : page.counted(id)
  }
  // Model, effort and listening are free choices (hold.FREE). Keep their
  // latest saved values even when the listing still shows the previous ones.
  function holdOver(e, c) {
    if (c === null) return e
    var out = Object.assign({}, e, { level: c.level, program: c.program })
    ;["level", "program"].forEach(function(k) { if (out[k] === undefined) delete out[k] })
    if (c.askAnyway === undefined) delete out.askAnyway
    return out
  }
  function grantedLevel(old, asked) {
    // As the daemon reads it (runtime._granted_level): a saved level that is not
    // one of ours counts as Ask, never as what is asked for now.
    if (!old || Object.keys(old).length === 0) return asked
    if (page.levels.indexOf(old.level) < 0) return "ask"
    return page.levelsUpTo(asked).indexOf(old.level) >= 0 ? old.level : asked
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
    var entry = { id: a.id, fingerprint: a.fingerprint,
             parts: a.parts,
             approved: a.manifest,
             detected: a.detected,
             level: grantedLevel(old, asked),
             listen: old.listen === undefined || old.listen === true,
             program: plain(old.program), model: plain(old.model), effort: plain(old.effort),
             alsoLoads: also !== null ? also.digest : "",
             at: typeof old.at === "string" && old.at !== "" ? old.at : at }
    // The rules of a version 2 agent, so its card can say later which went. An
    // entry without them is a version 1 approval, and only that may start with
    // no saved choices.
    if (a.format === 2)
      entry.rules = page.list(a.settings ? a.settings.rules : []).map(function(r) { return { key: r.key, rule: r.rule, label: r.label } })
    return entry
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
  // "Let my agents ask it anyway", for an agent on a program that can only be
  // told: { open, on, digest, why }, or null when there is no such switch. Agent
  // Voice works the digest out again at every reading; the page only keeps it.
  // `open`: agents may be let in at all. Agent Voice says so and nothing here
  // does; a report that does not say is a no.
  function askAnywayOf(a) {
    var v = a ? a.askAnyway : null
    if (!v || typeof v !== "object") return null
    return { open: v.open === true, on: v.open === true && v.on === true, digest: typeof v.digest === "string" && /^[0-9a-f]{32}$/.test(v.digest) ? v.digest : "", why: plain(v.why) }
  }
  // The question, frozen as it is drawn: whose, for which files, and the whole
  // of what it can't be held to. `why` when it can't be asked.
  function askAnywayQuestion(a) {
    var v = askAnywayOf(a), text = a && a.held && typeof a.held === "object" ? plain(a.held.disclosure) : ""
    if (v === null || v.on) return null
    var why = !v.open ? "Not available yet." : a.state !== "approved" ? "Approve it first."
              : v.digest === "" || text === "" ? "Agent Voice did not say what it can't be held to, so this stays off." : ""
    return { id: a.id, fingerprint: a.fingerprint, digest: v.digest, text: text, why: why }
  }
  function sameQuestion(q) {
    var r = q ? page.rowOf(q.id) : null, now = r ? page.askAnywayQuestion(r) : null
    return page.reportOk && now !== null && now.why === "" && JSON.stringify(now) === JSON.stringify(q)
  }
  // "" when the yes was taken, else why not. `at` to the millisecond: off and
  // on again within a second are two times.
  function allowAskAnyway(q) {
    if (!page.sameQuestion(q)) return "It changed since this was asked, so nothing was done. Look again."
    page.agreed[q.id] = q
    setEntry(q.id, "askAnyway", { digest: q.digest, at: new Date().toISOString() })
    return ""
  }
  // Off needs no question: the key goes.
  function stopAskAnyway(a) { if (validId(a.id)) setEntry(a.id, "askAnyway", undefined) }
  function withValue(entry, key, value) {
    var copy = Object.assign({}, entry)
    if (value === undefined) delete copy[key]
    else copy[key] = value
    // Allowed for that program at that level: changing back asks again.
    if ((key === "program" || key === "level") && value !== entry[key]) delete copy.askAnyway
    return copy
  }
  // A yes to that question is for what was drawn then, and is not written once
  // Agent Voice would ask it of something else.
  property var agreed: Object.create(null)        // id -> the question it was a yes to
  function outdated(x) {
    if (x.key !== "askAnyway" || x.value === undefined) return false
    var q = page.agreed[x.id]
    return !q || q.digest !== x.value.digest || !page.sameQuestion(q)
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
    if (needsStart(a)) {
      if (page.changing !== null || page.finishing !== null) return "Saving… One moment."
      if (!page.s.serviceActive) return "Turn Agent Voice on first: approving this one also saves its settings, which only Agent Voice can do."
    }
    return writeRefusal(liveList(withEntry(page.approvals, approvalEntry(a, counted(a.id), nowText())), a.id), a.id)
  }
  // A version 2 agent's own settings are made, or settled, before its approval
  // is written (`start`). So is one that was approved as version 2: its rules or
  // its settings would otherwise go without a second question.
  function needsStart(a) {
    return a.format === 2 || page.list(a.approvedRules).length > 0 || (!!a.approved && a.approved.manifest === 2)
  }
  // Whether its wake phrase is listened for once this card is approved: from the
  // very entry that would be written.
  function wakesThen(a) { return approvalEntry(a, counted(a.id), "").listen }
  function approve(a) {
    if (!validId(a.id) || (a.state !== "unapproved" && a.state !== "changed") || approveRefusal(a) !== "") return
    var entry = approvalEntry(a, counted(a.id), nowText())
    if (!needsStart(a)) { writeApprovals(withEntry(page.approvals, entry), a.id, a.id); return }
    // Frozen as the card shows it now; written by finishApproval once the
    // settings are there.
    page.change(a.id, { op: "start", fingerprint: a.fingerprint },
                { entry: JSON.parse(JSON.stringify(entry)), before: JSON.stringify(entryOf(a.id)),
                  state: a.state, approvedFingerprint: plain(a.approvedFingerprint),
                  granted: JSON.stringify(a.granted || null) })
  }
  // Its settings were made; the entry waits for a listing begun after that.
  property var finishing: null     // { id, approval }
  // "" when the frozen approval was written, else why not. Everything that
  // held at the click is asked again: the row still shows the same files and the
  // same earlier approval and what it granted (changed or revoked elsewhere, it
  // would not), and nobody saved
  // another entry for it meanwhile.
  function finishApproval(id, frozen) {
    var r = page.rowOf(id)
    if (r === null || r.fingerprint !== frozen.entry.fingerprint || r.state !== frozen.state
        || plain(r.approvedFingerprint) !== frozen.approvedFingerprint || JSON.stringify(r.granted || null) !== frozen.granted)
      return "It changed while you were approving it, so nothing was approved. Look at it again."
    if (JSON.stringify(entryOf(id)) !== frozen.before)
      return "Its saved approval changed while you were approving it, so nothing was approved. Look at it again."
    return writeApprovals(withEntry(page.approvals, frozen.entry), id, id) ? "" : page.writeNote
  }
  // A choice made while the last one is still being saved waits its turn, and
  // the page shows it meanwhile (shownEntry).
  property var edits: []           // [{ id, key, value, fingerprint, at }]
  // Keep the labels while the board is alive, for leave() during teardown.
  property var settingsWaiting: null
  readonly property int editLimitMs: 20000
  function shownEntry(id) {
    var e = entryOf(id)
    if (e === null) return null
    var out = Object.assign({}, e)
    page.edits.forEach(function(x) { if (x.id === id) out[x.key] = x.value })
    return out
  }
  function dropEdits(gone, why) {
    page.edits = page.edits.filter(function(x) { return gone.indexOf(x) < 0 })
    page.keepWords(page.notSaved(gone) + " " + why)
  }
  // Said at the top until it was seen, whatever is saved or opened next.
  function keepWords(text) {
    var old = page.s.folders.appWarning
    page.s.folders.appWarning = (old !== "" ? old + "\n" : "") + text
  }
  function notSaved(list) {
    var ids = list.map(function(x) { return x.id }).filter(function(id, i, all) { return all.indexOf(id) === i })
    return "Not saved: what was just chosen for " + page.names(ids) + "."
  }
  function nextEdit() {
    // Chosen for an approval that has gone or been given again since: a choice
    // made for one set of files is not one for another.
    var lost = page.edits.filter(function(x) { var e = page.entryOf(x.id); return e === null || e.fingerprint !== x.fingerprint || page.outdated(x) })
    if (lost.length > 0) page.dropEdits(lost, "Its approval changed meanwhile.")
    if (page.edits.length === 0) return
    var x = page.edits[0]
    var why = page.writeRefusal(liveList(page.approvals), x.id)
    if (why !== "") {
      if (Date.now() - x.at >= page.editLimitMs) page.dropEdits(page.edits, why)
      return
    }
    page.edits = page.edits.slice(1)
    page.setEntry(x.id, x.key, x.value, true)
  }
  // The page is going (another one was picked, the window shut) with choices
  // still waiting, or a revoke that did not start or was not heard from: the
  // choices are sent as one list, and what is not certain is said at the top
  // of this page, where the overlay keeps it.
  function savedNow() {
    var doc = null
    try {
      settingsFile.reload()
      settingsFile.waitForJob()
      doc = JSON.parse(settingsFile.text())
    } catch (e) { return null }
    var found = null, layout = doc && doc.bar && doc.bar.layout ? doc.bar.layout : {}
    for (var side in layout)
      page.list(layout[side]).forEach(function(w) { if (found === null && w && w.id === page.s.store.widgetId) found = w })
    if (found === null) return null
    return found.appAgentApprovals === undefined ? [] : Array.isArray(found.appAgentApprovals) ? found.appAgentApprovals : null
  }
  FileView {
    id: settingsFile
    path: page.s.store.configPath
    preload: false
    blockLoading: true
    printErrors: false
  }
  function leave() {
    var out = []
    var waiting = page.settingsWaiting
    if (waiting !== null)
      out.push("Not saved for " + page.nameOf(waiting.id) + ": " + waiting.labels.join(", ") + ".")
    if (page.changing !== null)
      out.push("A save for " + page.nameOf(page.changing.id) + " was still in progress when you left. Check the saved choices when you return.")
    if (page.edits.length > 0) {
      // Written and not read back yet, or listed late: the file itself says what
      // is approved now, a revoke made elsewhere included.
      var list = page.sending("appAgentApprovals") ? page.approvals : page.savedNow()
      var lost = [], sent = []
      if (list === null) {
        out.push(page.notSaved(page.edits) + " The settings could not be read.")
        page.edits = []
        list = []
      }
      // One approved for the files it has now that the listing does not show yet:
      // liveList would leave it out, so nothing is sent.
      if (list.some(function(e) {
            var r = e ? page.rowOf(e.id) : null
            return r !== null && r.state === "unapproved" && e.fingerprint === r.fingerprint
                   && (page.settling === null || page.settling.id !== e.id) })) {
        out.push(page.notSaved(page.edits) + " Another approval was still being read.")
        page.edits = []
      }
      var begun = Object.create(null)      // an agent may be called "constructor"
      page.edits.forEach(function(x) {
        var e = list.filter(function(o) { return o && o.id === x.id })[0]
        if (!e || e.fingerprint !== x.fingerprint || page.outdated(x)) { lost.push(x); return }
        // The file as it is now, but never what of it still waits. Once for each
        // agent: the next choice goes on top of the one before.
        var copy = page.withValue(begun[x.id] ? e : page.holdOver(e, page.changeable(x.id)), x.key, x.value)
        begun[x.id] = true
        var next = withEntry(list, copy)
        // An agent no longer listed as approved is left out of what is written.
        if (!liveList(next).some(function(o) { return o.id === x.id })) { lost.push(x); return }
        list = next
        sent.push(x)
      })
      if (lost.length > 0) out.push(page.notSaved(lost) + " Its approval changed meanwhile.")
      if (sent.length > 0 && !page.writeApprovals(list, undefined, undefined, true)) out.push(page.notSaved(sent) + " " + page.writeNote)
      page.edits = []
    }
    if (page.finishing !== null) out.push(page.finishing.id + " was not approved: the page was left before it was finished.")
    if (page.job !== null)
      out.push((page.jobStarted ? "The page was left while " + page.job.id + " was being " + (page.job.remove ? "removed" : "revoked") + "; look whether that was finished."
                                : page.job.id + " was not " + (page.job.remove ? "removed" : "revoked") + ": the page was left before that started. Do it again."))
    if (out.length > 0) page.keepWords(out.join("\n"))
    // The next one of these pages has to hold it too.
    page.s.appSettling = page.settling
  }
  Component.onCompleted: {
    var w = page.s.appSettling
    page.s.appSettling = null
    if (w !== null) page.settling = { id: w.id, fingerprint: w.fingerprint, serial: 0 }
  }
  Component.onDestruction: page.leave()
  Timer {
    interval: 200
    repeat: true
    running: page.edits.length > 0
    onTriggered: page.nextEdit()
  }
  // `now`: its turn has come.
  function setEntry(id, key, value, now) {
    var e = entryOf(id)
    if (e === null) return
    if (now !== true && (page.edits.length > 0 || (page.reportOk && page.job === null && page.pendingRevokes().length === 0 && page.waitWhy() !== ""))) {
      page.edits = page.edits.filter(function(x) { return x.id !== id || x.key !== key }).concat([{ id: id, key: key, value: value, fingerprint: e.fingerprint, at: Date.now() }])
      return
    }
    writeApprovals(withEntry(page.approvals, page.withValue(page.changeable(id), key, value)), undefined, id)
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

  // --- the report: `agentvoice app list --json --page` ---------------------------------------
  property var report: null
  // Why the last poll gave nothing usable ("" when it did). A failed poll
  // leaves the last good rows on screen to read, but nothing is approvable
  // from them.
  property string pollWhy: ""
  property string reportText: ""
  // Goes up when a report arrived or a change was refused: ui/parts then shows
  // what the report says again.
  property int settled: 0
  // An Agent Voice from before `--page` refuses it with a usage line. The
  // plain listing is then asked for: its agents, with no settings of their own.
  property bool askPage: true
  // Changes finished. A listing already under way when one finished may show
  // the values from before it, so it is thrown away and read again.
  property int changesDone: 0
  property bool readAgain: false
  readonly property bool reportOk: report !== null && report.readable === true && pollWhy === ""
  readonly property var rows: report && Array.isArray(report.agents) ? report.agents.filter(function(r) { return r && validId(r.id) }) : []
  readonly property var refusedFolders: report && Array.isArray(report.refused) ? report.refused : []
  readonly property string folder: report && typeof report.folder === "string" ? report.folder : ""
  // An approval whose manifest folder has gone: revoked from here too.
  readonly property var orphans: page.approvals.filter(function(e) {
    if (!e || typeof e !== "object" || !validId(e.id)) return false
    return page.reportOk && !page.rows.some(function(r) { return r.id === e.id })
  })
  function refresh() {
    if (lister.busy) { page.readAgain = true; return }
    lister.busy = true
    lister.since = page.changesDone
    lister.code = 0
    lister.running = true
  }
  // What one poll printed: the report, or why it is not one.
  function takeListing(text) {
    var d = null
    try { d = JSON.parse(String(text).trim().split("\n").pop()) } catch (e) { d = null }
    if (d && typeof d === "object" && Array.isArray(d.agents) && Array.isArray(d.refused)) {
      // The same answer leaves everything drawn as it is.
      if (String(text) !== page.reportText) { page.reportText = String(text); page.report = d }
      page.pollWhy = ""
      // Here and not only when the rows change: they do while the last failure
      // still stands, and nothing is dropped on one.
      page.dropStaleQuestion()
      page.settled = page.settled + 1
      page.listingSerial = page.listingSerial + 1
    } else {
      page.pollWhy = String(text).trim() === "" ? "agentvoice gave no answer" : "agentvoice gave an answer this page cannot read"
      if (page.report === null) page.report = { readable: false, why: page.pollWhy, agents: [], refused: [] }
    }
  }
  Process {
    id: lister
    property string out: ""
    property int code: 0
    property int since: 0
    // From its start until its answer was taken: the answer comes a moment after
    // the process stops, and a new one must not be started over it.
    property bool busy: false
    command: page.askPage ? ["agentvoice", "app", "list", "--json", "--page"] : ["agentvoice", "app", "list", "--json"]
    stdout: StdioCollector { onStreamFinished: lister.out = text }
    onExited: function(code) { lister.code = code }
    onRunningChanged: if (!running) Qt.callLater(page.listed)
  }
  function listed() {
    var text = lister.out
    lister.out = ""
    lister.busy = false
    var again = page.readAgain
    page.readAgain = false
    page.listingEnded(text)
    if (again && !lister.busy) page.refresh()
  }
  function listingEnded(text) {
    if (lister.code === 2 && page.askPage) { page.askPage = false; page.refresh(); return }
    // Read again as soon as the change under way has its answer.
    if (page.changing !== null) return
    if (lister.since !== page.changesDone) { page.refresh(); return }
    page.takeListing(text)
    // A revoke seen through is over: the person's own next change to that agent
    // must not read as its result being unknown again.
    var open = page.pendingRevokes()
    if (open.length > 0) page.s.store.reload()
    if (open.length < page.attempts.length) page.attempts = page.attempts.filter(function(at) { return open.indexOf(at.id) >= 0 })
    page.settleApproval()
    page.watchDisagreement()
    var f = page.finishing
    if (f === null) return
    page.finishing = null
    var why = page.finishApproval(f.id, f.approval)
    if (why !== "") page.refuseChange(f.id, why, "failed")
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
    // An earlier write failing says nothing of the approval queued behind it.
    function onFailed(key) { if (key === "appAgentApprovals" && !page.unsent(key)) page.settling = null }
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
    if (!validId(id) || page.job !== null || revoker.running) return
    page.say(id, "")
    page.job = { id: id, remove: thenRemove }
    page.jobStarted = false
    // What was asked about it, or could be undone, was under this approval.
    if (page.asking !== null && page.asking.id === id) page.asking = null
    if (page.done !== null && page.done.id === id) page.done = null
    if (page.s.appProposalResults) page.s.forgetProposal(id)
    revoker.said = ""
    revoker.errText = ""
    revoker.launched = false
    revoker.command = thenRemove ? ["agentvoice", "app", "remove", id] : ["agentvoice", "app", "revoke", id]
    page.startRevoke()
  }
  // Not while a list written before it is still on its way: sent after the
  // revoke, it would put the approval back. The store settles or gives up in
  // seconds, and no new write starts while there is a job.
  function startRevoke() {
    // Nor while a change of settings is on its way: its answer comes first.
    if (page.job === null || page.jobStarted || page.changing !== null || page.finishing !== null || page.unsent("appAgentApprovals") || page.unsent("crewLinks")) return
    page.jobStarted = true
    revoker.running = true
  }
  property bool jobStarted: false
  Timer {
    interval: 200
    repeat: true
    running: page.job !== null && !page.jobStarted
    onTriggered: page.startRevoke()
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
    } else if (code !== 0 && revoker.launched) {
      // Part of it may be done (the links gone, the approval not): kept at the
      // top until it was seen, whichever page is open next.
      var old = page.s.folders.appWarning
      page.s.folders.appWarning = (old !== "" ? old + "\n" : "") + "Not " + (j.remove ? "removed" : "revoked") + " (" + j.id + "): " +
                                  (revoker.errText || "agentvoice gave no reason") + "."
      if (page.s.pageScroll) page.s.pageScroll.contentY = 0
    } else if (!revoker.launched) {
      page.say(j.id, "Not " + (j.remove ? "removed" : "revoked") + ": the agentvoice command could not be run.")
    } else {
      page.say(j.id, revoker.said || (j.remove ? "Removed." : "Revoked."))
    }
    // Read again now: nothing is written until the settings were read after this.
    page.s.store.reload()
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
  // Pairs that sound alike shown before "and N more".
  readonly property int fewAlikes: 5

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

  // --- which agent ------------------------------------------------------------------------------
  // Kept on the overlay (s.appAgent), so leaving the page and coming back, or a
  // link that names one, finds it. One that has gone falls back to the first.
  readonly property string chosen: {
    if (page.rowOf(page.s.appAgent) !== null) return page.s.appAgent
    return page.rows.length > 0 ? page.rows[0].id : ""
  }
  readonly property var agent: page.rowOf(page.chosen)
  property bool accessOpen: false
  property bool makeOpen: false
  function pick(id) {
    if (!validId(id)) return
    page.s.appAgent = id
  }
  // [ and ] for the agent before and after, as on the Agents page.
  function key(k) {
    if (k !== Qt.Key_BracketLeft && k !== Qt.Key_BracketRight) return false
    var n = page.rows.length
    if (n === 0) return false
    var here = page.rows.findIndex(function(r) { return r.id === page.chosen })
    pick(page.rows[(here + (k === Qt.Key_BracketRight ? 1 : -1) + n) % n].id)
    focusCard()
    return true
  }
  // The chosen agent's card takes the keyboard: what had it was the last
  // agent's, or has gone.
  function focusCard() {
    for (var i = 0; i < cardList.count; i++) {
      var it = cardList.itemAt(i) as AgentRosterCard
      if (it && it.visible && it.chosen) { it.clicked = true; it.forceActiveFocus(); return }
    }
  }
  // A link to an agent the listing does not have is said, not answered with
  // another agent.
  readonly property string lostLink: page.reportOk && page.s.appAgent !== "" && page.rowOf(page.s.appAgent) === null
                                     ? "There is no application agent “" + page.s.appAgent + "” here." : ""

  // --- what the report says, whichever Agent Voice wrote it ---------------------------------------
  function focusedOnly(a) { return !!a && !!a.backend && a.backend.focused === true }
  // Focused, and the person has not let the other agents ask it there: only
  // then does a link to it count for nothing. Agent Voice's word, read as off.
  function personOnly(a) { return focusedOnly(a) && !(a.askAnyway && typeof a.askAnyway === "object" && a.askAnyway.open === true && a.askAnyway.on === true) }
  // Agent Voice's own words for the top line, in place of "Focused".
  function heldLine(a) { return a && a.held && typeof a.held === "object" ? plain(a.held.line) : "" }
  // An Agent Voice from before `held` says it only by its support table, so
  // "enforced" then needs every rule in it to say so.
  function heldOf(a) {
    var h = a.held
    if (h && typeof h === "object")
      return { state: h.state === "enforced" || h.state === "told" ? h.state : "no", why: plain(h.why), shared: plain(h.shared) }
    if (a.format !== undefined) return { state: "no", why: "Agent Voice did not say", shared: "" }
    if (focusedOnly(a)) return { state: "told", why: "", shared: "" }
    if (a.state !== "approved") return { state: "no", why: a.state === "changed" ? "it changed since you approved it" : "you have not approved it", shared: "" }
    var p = a.backend && a.backend.ok === true ? a.backend.person : null
    var all = !!p && ["level", "tools", "fullGuard", "excludedPaths"].every(function(k) { return p[k] === "enforced" })
    return { state: all ? "enforced" : "no", why: all ? "" : plain(a.backend ? a.backend.why : ""), shared: "" }
  }
  readonly property bool sharedListed: !!report && !!report.shared && list(report.shared.neverTouch).length > 0
  function readyOf(a) {
    if (a.ready && typeof a.ready === "object") return { ok: a.ready.ok === true, why: plain(a.ready.why) }
    if (a.state !== "approved") return { ok: false, why: plain(a.why) }
    if (a.backend && a.backend.ok !== true) return { ok: false, why: plain(a.backend.why) }
    var also = alsoLoadsOf(a)
    if (also !== null && !also.accepted) return { ok: false, why: "you have not accepted what Claude Code also reads" }
    return { ok: true, why: "" }
  }
  function choiceState(a) { return a.choices && typeof a.choices.state === "string" ? a.choices.state : "none" }
  function itemList(a) {
    var out = []
    var by = a && a.items && typeof a.items === "object" ? a.items : {}
    for (var k in by) if (by[k]) out = out.concat(list(by[k].list))
    return out.filter(function(i) { return i && typeof i.id === "string" })
  }
  // A card's one or two words, and what to look at on it.
  function cardState(a) {
    if (a.state === "refused") return { word: "refused", tone: "idle", problem: plain(a.why) || "It can't be used" }
    if (a.state === "changed") return { word: "changed, waits for you", tone: "busy", asks: true, problem: "Approve the changes" }
    if (a.state !== "approved") return { word: "waits for you", tone: "busy", asks: true, problem: "Needs your approval" }
    var r = readyOf(a)
    if (holdState(a) === "held") return { word: "held", tone: "idle", problem: r.why || "Waiting for you to confirm a change" }
    if (!r.ok) return { word: "can't start", tone: "idle", problem: r.why || "It can't start" }
    // One that has ended stays on the list until it is stopped. One that is
    // paused or not being looked at is still a watch, so none is called running.
    var n = itemList(a).filter(function(i) { return !/^(stopped|finished)/i.test(plain(i.state)) }).length
    return n > 0 ? { word: n === 1 ? "1 watch" : n + " watches", tone: "busy", problem: "" } : { word: "ready", tone: "active", problem: "" }
  }
  function names(ids) {
    return ids.length < 2 ? ids.join("") : ids.slice(0, -1).join(", ") + " and " + ids[ids.length - 1]
  }
  // "Runs on Claude Code · haiku. Theo and Sora can ask it."
  function runsWords(a) {
    if (a.state === "refused") return ""
    var g = a.granted && typeof a.granted === "object" ? a.granted : {}
    var ask = a.asks && a.asks.model ? a.asks.model : {}
    var program = (a.backend && plain(a.backend.program)) || plain(g.program) || plain(ask.program)
    var model = plain(g.model) || (program === ask.program ? plain(ask.model) : "")
    var runs = program === "" ? "" : page.s.programLabel(program) + (model !== "" ? " · " + (/^[a-z]+$/.test(model) ? model.charAt(0).toUpperCase() + model.slice(1) : model) : "")
    if (a.state !== "approved") return runs === "" ? "" : "Will run on " + runs + "."
    var from = list(a.links).map(function(l) { return page.who(l.from) })
    if (from.length > 0 && !personOnly(a) && !readyOf(a).ok)
      return (runs === "" ? "" : "Runs on " + runs + ". ") + "Linked to " + names(from) + ", for when it can start."
    return (runs === "" ? "" : "Runs on " + runs + ". ") +
           (personOnly(a) || from.length === 0 ? "Only you can ask it." : names(from) + " can ask it.")
  }
  // The number of milliseconds since the epoch, read again with each report.
  readonly property real now: page.settled >= 0 ? Date.now() : 0
  function ago(at) {
    var t = Number(at) * 1000, d = page.now - t
    if (!(t > 0)) return ""
    if (d < 90000) return "just now"
    if (d < 3600000) return Math.round(d / 60000) + " min ago"
    var then = new Date(t), today = new Date(page.now)
    var days = Math.round((new Date(today.getFullYear(), today.getMonth(), today.getDate())
                           - new Date(then.getFullYear(), then.getMonth(), then.getDate())) / 86400000)
    if (days <= 0) return Math.round(d / 3600000) + " h ago"
    if (days === 1) return "yesterday"
    return Qt.formatDate(then, days < 7 ? "dddd" : "d MMM")
  }
  function whenLine(e) {
    var asked = plain(e["for"])
    return ago(e.at) + (asked === "" ? "" : ", for " + (asked === "you" ? "you" : page.who(asked)))
  }
  function factsLine(e) {
    var how = ({ stopped: "stopped", failed: "failed", refused: "refused" })[e.how]
    return (how ? [how] : []).concat(list(e.facts).map(String)).join(" · ").slice(0, 400)
  }
  // A value in words, for the second question.
  function valueWords(a, p, v) {
    if (v === undefined || v === null) return ""
    if (typeof v === "boolean") return v ? "On" : "Off"
    if (typeof v === "number") return v + (p.unit ? " " + p.unit : "")
    var named = list(p.options).concat(list(a.sources ? a.sources[p.key] : []))
    function label(x) { var hit = named.filter(function(o) { return o && o.id === x })[0]; return hit ? String(hit.label) : String(x) }
    // Agent Voice's own word for the one choice that is a rule: two options an
    // agent named alike must not read alike.
    if (p.rule === "files.contents") return label(v) + (v === "names" ? " (never inside files)" : v === "inside" ? " (reads inside files)" : "")
    if (p.part === "time-range" && isList(v)) return list(v).join(" to ")
    if (p.part === "table" && isList(v)) return v.length === 0 ? "None" : list(v).map(function(r) { return list(r).join(" · ") }).join("\n")
    if (isList(v)) return v.length === 0 ? "None" : list(v).map(label).join("\n")
    if (typeof v === "object") return list(v.days).length === 0 ? "Never" : list(v.days).join(", ") + " at " + plain(v.at)
    return label(v)
  }

  // --- its own settings: `agentvoice app change` -------------------------------------------------------
  // One request at a time, the JSON on stdin. The daemon checks who sent it by
  // that pipe, as it does for Talk, and does the writing; the page says what
  // came of it.
  property var changing: null      // { id, request, approval }
  property var asking: null        // { id, request, approval, confirm, why, rows }: a second question
  property var done: null          // { id, said, undo }
  property var trouble: null       // { id, why, code }
  readonly property var proposalResult: page.s.appProposalResults[":" + page.chosen] || null
  readonly property var shownDone: page.proposalResult === null ? page.done : page.proposalResult.ok ? page.proposalResult : null
  property var heard: null         // { id, said }: what it was told, or that it listens
  readonly property int changeLimitMs: 20000
  // "" when a change may be sent now: also one that was asked about, or
  // undone, a while after it was drawn.
  function changeRefusal() {
    if (!page.reportOk) return "The application agents could not be read just now, so nothing is changed."
    if (page.job !== null || page.pendingRevokes().length > 0) return "A revoke is not finished yet; try again in a moment."
    if (page.changing !== null || page.finishing !== null || changer.running) return "Still saving the last change; try again in a moment."
    return page.s.serviceActive ? "" : page.offWords
  }
  function nameOf(id) { var r = page.rowOf(id); return r !== null && plain(r.name) !== "" ? plain(r.name) : id }
  // Whether something was saved can't be told from these: `failed` is also "It
  // was saved, but". Then `why` stands alone, with no "not saved" before it.
  function unclear(code) { return code === "unknown" || code === "failed" }
  function refuseChange(id, why, code) {
    // Its own page is not the one that shows: said at the top, until seen.
    if (id !== page.chosen && validId(id)) page.keepWords((page.unclear(code) ? "For " : "Not saved for ") + page.nameOf(id) + ": " + String(why).slice(0, 400))
    page.trouble = { id: id, why: String(why).slice(0, 400), code: code || "" }
    page.settled = page.settled + 1
  }
  // `approval` is what Approve froze, for a `start` that ends in writing it.
  // `about`: the setting it is of, { item, key }, handed back with the answer.
  function change(id, request, approval, about) {
    if (!validId(id)) return
    var row = page.rowOf(id)
    var no = page.changeRefusal()
    // Asked about, or undone, after it changed or lost its approval.
    if (no === "" && (row === null || row.fingerprint !== request.fingerprint)) no = "It changed since this was asked, so nothing was done. Look again."
    if (no === "" && row.state !== "approved" && request.op !== "start" && request.op !== "reset") no = "It is not approved now, so nothing was changed."
    if (no !== "") { refuseChange(id, no, "off"); return }
    page.asking = null
    page.done = null
    if (page.s.appProposalResults) page.s.forgetProposal(id)
    // Another agent's refusal stays until it is seen there.
    if (page.trouble !== null && page.trouble.id === id) page.trouble = null
    page.heard = null
    page.changing = { id: id, request: request, approval: approval || null, state: row.state, about: about || null }
    changer.job = page.changing
    changer.code = -1
    changer.line = JSON.stringify(request) + "\n"
    changer.out = ""
    changer.command = ["agentvoice", "app", "change", id]
    changer.running = true
    changeLimit.restart()
  }
  readonly property string offWords: "Turn Agent Voice on first: only it can save these."
  // `j` is the change it answers: a late answer to one given up on is not the
  // next one's.
  function changeReplied(text, code, j) {
    if (j === null || page.changing !== j) return
    changeLimit.stop()
    page.changing = null
    page.changesDone = page.changesDone + 1
    var d = null
    try { d = JSON.parse(String(text).trim().split("\n").pop()) } catch (e) { d = null }
    if (d && d.ok === true && code === 0 && typeof d.rev === "number" && typeof d.said === "string"
        && (d.undo === null || (typeof d.undo === "object" && ["set", "restore"].indexOf(d.undo.op) >= 0))) {
      if (j.approval) page.finishing = { id: j.id, approval: j.approval }
      else page.showSaved(j.id, d.said, d.undo, j.about)
    } else if (d && d.code === "loosens" && page.job !== null && page.job.id === j.id) {
      refuseChange(j.id, "Nothing was changed: a revoke was asked for meanwhile.", "failed")
    } else if (d && d.code === "loosens" && typeof d.confirm === "string" && /^[0-9a-f]{32}$/.test(d.confirm)) {
      // `why` is drawn whole: it can end in what else stops with a yes.
      page.asking = { id: j.id, request: j.request, approval: j.approval, confirm: d.confirm, state: j.state, about: j.about || null,
                      why: plain(d.why), rows: page.loosenRows(j.id, d.loosens) }
      if (j.id !== page.chosen) page.keepWords("Not saved yet for " + page.nameOf(j.id) + ": it asks you a second time first. Go back to it to answer.")
      page.settled = page.settled + 1
      Qt.callLater(function() { if (confirmBox.visible) confirmBox.takeFocus() })
    } else if (d && d.ok === false && plain(d.why) !== "") {
      refuseChange(j.id, plain(d.why), plain(d.code) || "unknown")
    } else {
      refuseChange(j.id, "No clear answer came back, so whether that was saved is not known. What is shown here is read again now.", "unknown")
    }
    page.refresh()
  }
  function showSaved(id, said, undo, about) {
    if (page.trouble !== null && page.trouble.id === id) page.trouble = null
    page.done = { id: id, said: plain(said) || "Saved.", undo: undo || null, about: about || null }
  }
  // What each loosened setting was and would be, worded from its own settings
  // file. No `now` is a setting its new page no longer has, never an empty value.
  function loosenRows(id, rows) {
    var a = page.rowOf(id)
    return list(rows).map(function(r) {
      var part = (a ? page.partOf(a, r.key) : null) || {}
      function words(v) { return page.valueWords(a || {}, part, v) }
      return { label: (plain(r.label) || String(r.key)) + (part.rule ? " (" + page.ruleSense(part.rule) + ")" : ""),
               was: r.was === null || r.was === undefined ? "not known" : words(r.was),
               now: r.now === null || r.now === undefined ? "gone, it no longer has this setting" : words(r.now) }
    })
  }
  function partOf(a, key) {
    var s = a.settings && a.settings.page ? list(a.settings.page.sections) : []
    for (var i = 0; i < s.length; i++) {
      var hit = list(s[i].parts).filter(function(p) { return p && p.key === key })
      if (hit.length > 0) return hit[0]
    }
    return null
  }
  // Asked of a state that is gone: it goes with it, and never comes back with it.
  onRowsChanged: dropStaleQuestion()
  function dropStaleQuestion() {
    var q = page.asking
    if (q === null || !page.reportOk) return
    var r = page.rowOf(q.id)
    if (r !== null && r.state === q.state && r.fingerprint === q.request.fingerprint) return
    page.asking = null
    refuseChange(q.id, "It changed since this was asked, so nothing was done. Look again.", "stale")
  }
  function confirmAsked() {
    var q = page.asking
    if (q === null) return
    // Something else is under way: it stays, to be answered in a moment.
    var wait = page.changeRefusal()
    if (wait !== "") { refuseChange(q.id, wait, "off"); return }
    // Answered once, whatever comes of it.
    page.asking = null
    var r = page.rowOf(q.id)
    // Approved, revoked or changed since: it was asked of another state.
    if (r === null || r.state !== q.state) {
      refuseChange(q.id, "It changed since this was asked, so nothing was done. Look again.", "stale")
    } else page.change(q.id, Object.assign({}, q.request, { confirm: q.confirm }), q.approval, q.about)
  }
  function undoDone() {
    var saved = page.shownDone
    if (saved && saved.id === page.chosen && saved.undo !== null) page.change(saved.id, saved.undo, null, saved.about)
  }
  Timer {
    id: changeLimit
    interval: page.changeLimitMs
    onTriggered: { var j = page.changing; changer.running = false; page.changeReplied("", -1, j) }
  }
  Process {
    id: changer
    property string line: ""
    property string out: ""
    property int code: -1
    property var job: null
    stdinEnabled: true
    onExited: function(code) { changer.code = code }
    onStarted: { write(changer.line); changer.line = "" }
    // `running` going false, not onExited: one that never started emits none.
    onRunningChanged: if (!running) {
      var j = changer.job
      Qt.callLater(function() { page.changeReplied(changer.out, changer.code, j) })
    }
    stdout: StdioCollector { onStreamFinished: changer.out = String(text) }
  }

  // Why its settings cannot be changed now, "" when they can.
  function lockedWhy(a) {
    if (!a || !a.settings || a.state !== "approved") return ""
    if (!page.reportOk) return ""
    return page.s.serviceActive ? "" : page.offWords
  }
  // Which watch's settings show: the one clicked, else the first.
  property string itemPicked: ""
  readonly property string item: {
    var its = page.agent ? page.itemList(page.agent) : []
    if (its.some(function(i) { return i.id === page.itemPicked })) return page.itemPicked
    return its.length > 0 ? its[0].id : ""
  }

  // --- talking to it, and telling it what to watch -----------------------------------------------------
  function talkRefusal(a) {
    if (focusedOnly(a)) return "Change its settings here on the page."
    if (!page.s.serviceActive) return "Agent Voice is off. Turn it on to change this by talking."
    var r = readyOf(a)
    if (!r.ok) return "It can't start now" + (r.why !== "" ? ": " + r.why.slice(0, 200) : "") + "."
    if (page.s.vState === "off") return "The microphone is muted. Unmute it to change this by talking."
    if (page.s.vState === "yielded") return "Another app is using the microphone. Talking works again once it stops."
    return ""
  }
  function talk(a) {
    if (!validId(a.id) || talkRefusal(a) !== "" || teller.running) return
    teller.start(a.id, ["agentvoice", "talk-to", a.id], "talk\n", "")
  }
  // The person's own words to the agent, as if typed in the popup: on stdin,
  // never in argv.
  function tellRefusal() {
    if (teller.running) return "Still passing on the last one. Try again in a moment."
    if (!page.s.serviceActive) return "Agent Voice is off. Turn it on first."
    if (page.s.vState === "yielded") return "Another app is using the microphone. Try again once it stops."
    return ""
  }
  function tell(id, words) {
    var line = String(words).replace(/[\u0000-\u001f\u007f-\u009f\u2028\u2029]+/g, " ").trim()
    if (!validId(id) || line === "") return
    var why = tellRefusal()
    if (why !== "") { refuseChange(id, why, "refused"); return }
    teller.start(id, ["agentvoice", "type", id, "--line", "--literal"], line + "\n", "Watch request queued.")
  }
  function told(j, code, out, err) {
    if (j.launched && code === 0) {
      if (j.talk) {
        page.heard = { id: j.id, at: j.at, talk: true, capturing: false, said: "Waiting for the microphone…" }
        talkNoticeLimit.restart()
        updateTalkNotice(page.s.talkStatus)
      } else page.heard = { id: j.id, said: j.ok }
      return
    }
    var d = null
    try { d = JSON.parse(String(out).trim().split("\n")[0]) } catch (e) { d = null }
    refuseChange(j.id, (d && plain(d.text)) || String(err).trim().split("\n").pop().replace(/^agentvoice: /, "")
                       || "The agentvoice command could not be run.", "failed")
  }
  function updateTalkNotice(status) {
    var h = page.heard
    if (!h || !h.talk) return
    var d = status.dropped
    if (d && d.id === h.id && typeof d.at === "number" && d.at >= h.at && plain(d.text) !== "") {
      talkNoticeLimit.stop()
      page.heard = { id: h.id, said: d.text }
    } else if (status.state === "capture" && status.who === h.id) {
      talkNoticeLimit.stop()
      if (!h.capturing) page.heard = Object.assign({}, h, { capturing: true, said: "Listening. Say what to change." })
    } else if (h.capturing || ["off", "locked", "yielded"].indexOf(status.state) >= 0) {
      talkNoticeLimit.stop()
      page.heard = null
    }
  }
  Connections {
    target: page.s
    function onTalkStatusChanged() { page.updateTalkNotice(page.s.talkStatus) }
  }
  Timer {
    id: talkNoticeLimit
    interval: 21000  // daemon's TALK_WAIT_S, plus time for the state to arrive
    onTriggered: if (page.heard && page.heard.talk) page.heard = null
  }
  Process {
    id: teller
    property var now: null
    property string line: ""
    property string out: ""
    property string err: ""
    property int code: -1
    function start(id, argv, text, ok) {
      teller.now = { id: id, ok: ok, launched: false, talk: argv[1] === "talk-to", at: Date.now() / 1000 }
      teller.line = text
      teller.out = ""
      teller.err = ""
      teller.code = -1
      teller.command = argv
      teller.running = true
    }
    stdinEnabled: true
    onStarted: { teller.now.launched = true; write(teller.line); teller.line = "" }
    onExited: function(code) { teller.code = code }
    onRunningChanged: if (!running) Qt.callLater(function() { page.told(teller.now, teller.code, teller.out, teller.err) })
    stdout: StdioCollector { onStreamFinished: teller.out = String(text) }
    stderr: StdioCollector { onStreamFinished: teller.err = String(text) }
  }

  PageHeader {
    width: parent.width
    title: "Application Agents"
    subtitle: "Small agents that each do one job."
    inline: true
    foreground: page.s.foreground
    fontFamily: page.s.fontFamily
  }

  // What waits for the person comes before everything else here.
  StayPut {
    s: page.s
    showing: heldList.wanted
    words: heldList.done
    HeldList {
      id: heldList
      objectName: "heldList"
      raised: true
      s: page.s
      held: page.report !== null && page.report.hold ? page.report.hold : null
      onSettled: { page.s.store.reload(); soon.restart() }
    }
  }
  // Sent here for a switch that is only in Access.
  readonly property string accessWanted: page.s.appAccessWanted
  onAccessWantedChanged: Qt.callLater(page.openWanted)
  function openWanted() {
    if (page.s.appAccessWanted === "") return
    if (page.s.appAccessWanted === page.s.appAgent) page.accessOpen = true
    page.s.appAccessWanted = ""
  }
  KeptNotice {
    objectName: "revokeWarning"
    words: page.s.folders.appWarning
    foreground: page.s.foreground
    tint: page.s.urgent
    fontFamily: page.s.fontFamily
    onSeen: page.s.folders.appWarning = ""
  }
  AppNotice {
    objectName: "listingFailed"
    s: page.s
    tone: "alert"
    words: page.report === null || page.reportOk ? ""
           : "The application agents could not be read: " + (page.pollWhy !== "" ? page.pollWhy : page.report.why ? String(page.report.why).slice(0, 300) : "unknown") +
             ". Nothing can be approved or changed until they can." + (page.rows.length > 0 ? " This is what was read last." : "")
  }
  AppNotice { objectName: "writeNote"; s: page.s; tone: "alert"; words: page.writeNote }
  AppNotice {
    objectName: "sharedUnreadable"
    s: page.s
    tone: "alert"
    words: page.report !== null && page.report.shared && page.report.shared.state === "unreadable"
           ? "Your list of what no agent may touch can't be read (" + page.plain(page.report.shared.why).slice(0, 200) + "), so agents are refused every file until it is fixed on Communal." : ""
    action: "Open Communal"
    onActed: page.s.goTo("communal", "", "rules")
  }
  AppNotice { s: page.s; tone: "alert"; words: page.lostLink }
  // What is wrong further down, out of sight under the chosen agent.
  AppNotice {
    objectName: "furtherDown"
    s: page.s
    tone: "alert"
    words: {
      var out = []
      if (page.alikes.length > 0) out.push(page.alikes.length === 1 ? "Two wake phrases sound alike." : page.alikes.length + " pairs of wake phrases sound alike.")
      if (page.orphans.length > 0) out.push(page.orphans.length === 1 ? "One approved agent's folder is gone." : page.orphans.length + " approved agents' folders are gone.")
      if (page.refusedFolders.length > 0) out.push(page.refusedFolders.length === 1 ? "One folder can't be used." : page.refusedFolders.length + " folders can't be used.")
      return out.join(" ")
    }
    action: "Show"
    onActed: {
      var sc = page.s.pageScroll
      wakeButton.forceActiveFocus()
      if (sc) sc.contentY = Math.max(0, Math.min(overallCard.mapToItem(sc.contentItem, 0, 0).y - Style.space(12), sc.contentHeight - sc.height))
    }
  }

  // --- every agent -----------------------------------------------------------------------------------
  // As many across as fit, and Make one at the end. With more agents than two
  // fifths of the window holds, the rest wait behind Show all: the chosen one
  // and the ones that need the person stay in sight.
  Item {
    id: roster
    // Where settings search lands for approving, listening and the model: every
    // one of them starts by choosing an agent.
    objectName: "appAgentApprovals"
    width: parent.width
    readonly property bool narrow: width < Style.space(500)
    readonly property real gap: Style.space(8)
    readonly property real cardsWidth: narrow ? width : width - makeTile.width - gap
    readonly property int count: page.rows.length
    readonly property int across: Math.max(1, Math.min(Math.max(count, 1), Math.floor((cardsWidth + gap) / (Style.space(narrow ? 150 : 200) + gap))))
    readonly property real cell: (cardsWidth - gap * (across - 1)) / across
    readonly property int maxRows: Math.max(2, Math.floor((page.s.pageScroll ? page.s.pageScroll.height : Style.space(600)) * 0.4 / Style.space(86)))
    readonly property int room: across * maxRows
    property bool all: false
    readonly property var shown: {
      var ids = page.rows.map(function(r) { return r.id })
      if (all || count <= room) return ids
      var first = page.rows.filter(function(r) { return r.id !== page.chosen && page.cardState(r).problem !== "" }).map(function(r) { return r.id })
      first = [page.chosen].concat(first).slice(0, room)
      for (var i = 0; i < ids.length && first.length < room; i++) if (first.indexOf(ids[i]) < 0) first.push(ids[i])
      return ids.filter(function(id) { return first.indexOf(id) >= 0 })
    }
    height: narrow ? makeTile.y + makeTile.height : Math.max(cards.implicitHeight, makeTile.height)

    Grid {
      id: cards
      width: roster.cardsWidth
      columns: roster.across
      columnSpacing: roster.gap
      rowSpacing: roster.gap
      // Asked for again as the cards are made.
      readonly property int count: cardList.count
      // Every card in a row as tall as the row's tallest, so one with a problem
      // makes no ragged row, and no empty boxes of the rows without one.
      function tallest(index) {
        var place = -1, seen = 0, tall = Style.space(54), rowOf = {}
        for (var i = 0; i < cardList.count; i++) {
          var it = cardList.itemAt(i)
          var its = page.rows[i]
          if (!it || !its || roster.shown.indexOf(its.id) < 0) continue
          var row = Math.floor(seen++ / columns)
          if (i === index) place = row
          rowOf[row] = Math.max(rowOf[row] || Style.space(54), it.implicitHeight)
        }
        // -1: beside the first row.
        return index < 0 ? rowOf[0] || tall : place < 0 ? tall : rowOf[place]
      }
      Repeater {
        id: cardList
        // By count: a new list from every reading would rebuild each card,
        // and the keyboard's place with it.
        model: page.rows.length
        delegate: AgentRosterCard {
          id: tile
          required property int index
          readonly property var a: page.rows[index] || ({ id: "", state: "" })
          readonly property var st: page.cardState(a)
          objectName: "appcard:" + a.id
          visible: roster.shown.indexOf(a.id) >= 0
          width: roster.cell
          height: cards.count >= 0 ? cards.tallest(index) : 0
          name: a.name || a.id
          quiet: true
          status: st.word
          tone: st.tone
          line: page.plain(a.short) || page.plain(a.job)
          // What only waits for an answer is no fault: its state says it.
          problem: st.asks === true || (a.state === "approved" && page.heldOf(a).state === "no" && a.held && page.plain(a.held.disclosure) !== "") ? "" : st.problem
          chosen: page.chosen === a.id
          footer: Component {
            Column {
              visible: height > 0
              AppHeldLine { id: heldSlot; size: Style.font.bodySmall; s: page.s; agent: tile.a; width: parent.width; height: implicitHeight }
              Pill {
                text: heldSlot.implicitHeight === 0 && page.heldLine(tile.a) === "" && tile.a.state !== "refused" && page.focusedOnly(tile.a) ? "Focused, not enforced" : ""
                width: Math.min(implicitWidth, parent.width)
                tone: "busy"
                textColor: tile.chosen ? page.s.foreground : toneColor
                foreground: page.s.foreground
                accent: page.s.accent
                urgent: page.s.urgent
                fontFamily: page.s.fontFamily
              }
            }
          }
          foreground: page.s.foreground
          accent: page.s.accent
          urgent: page.s.urgent
          fontFamily: page.s.fontFamily
          onPicked: page.pick(a.id)
        }
      }
    }
    ActionButton {
      id: makeTile
      objectName: "makeOne"
      width: roster.narrow ? roster.width : Math.max(Style.space(76), implicitWidth)
      height: roster.narrow ? implicitHeight : cards.count > 0 ? cards.tallest(-1) : Style.space(54)
      x: roster.narrow ? 0 : roster.width - width
      y: roster.narrow && roster.count > 0 ? cards.implicitHeight + roster.gap : 0
      text: "+ Make one"
      bordered: false
      selected: page.makeShown
      DashedFrame { tint: Qt.rgba(page.s.foreground.r, page.s.foreground.g, page.s.foreground.b, 0.2) }
      tooltipText: "How to add an application agent"
      foreground: page.s.foreground
      accent: page.s.accent
      fontFamily: page.s.fontFamily
      onClicked: page.makeOpen = !page.makeOpen
    }
  }
  TextLink {
    visible: roster.count > roster.room
    readonly property int needy: page.rows.filter(function(r) { return roster.shown.indexOf(r.id) < 0 && page.cardState(r).problem !== "" }).length
    text: roster.all ? "Show fewer" : "Show all " + roster.count + (needy > 0 ? " (" + needy + " more to look at)" : "")
    accessibleName: text + " application agents"
    color: page.s.accent
    foreground: page.s.foreground
    accent: page.s.accent
    onActivated: roster.all = !roster.all
  }

  // With no agent at all this is the page.
  readonly property bool makeShown: makeOpen || (report !== null && reportOk && rows.length === 0)
  Card {
    raised: true
    objectName: "makeOneHow"
    visible: page.makeShown
    width: parent.width
    title: "Make one"
    foreground: page.s.foreground
    fontFamily: page.s.fontFamily
    AppText {
      s: page.s
      text: "Ask one of your agents for it. First give that agent the skill make-app-agent: Agents, Tools & skills, Add a skill. It shows you the new agent's page before it builds anything. The finished one goes in " +
            (page.folder !== "" ? page.folder : "~/.config/agentvoice/app-agents") + " and appears here to be approved."
    }
  }

  // --- the chosen one -----------------------------------------------------------------------------------
  // Built once and kept while agents are changed, so the reading every few
  // seconds never takes the keyboard's place away. `agentBox.a` is never null.
  Column {
    id: agentBox
    readonly property var a: page.agent !== null ? page.agent : ({ id: "", name: "", state: "refused", why: "", links: [], did: [], asks: null, backend: null })
    readonly property string choiceWord: page.choiceState(a)
    readonly property bool approved: a.state === "approved"
    readonly property var question: page.asking === null || page.asking.id !== a.id || page.asking.request.fingerprint !== a.fingerprint ? null
        : { about: page.asking.about || null, words: page.asking.why, rows: page.asking.rows,
            confirmText: page.asking.request.op === "reset" ? "Start again" : page.asking.approval ? "Approve anyway" : "Change it anyway" }
    objectName: "app-agent-" + a.id
    width: parent.width
    visible: page.agent !== null
    spacing: Style.space(12)

    AppHero { page: page; a: agentBox.a; width: parent.width }

    // What came of the last thing asked for, on this agent.
    AppNotice {
      objectName: "appSaved"
      s: page.s
      // Said beside the setting it is about, where there is one: a line that
      // comes and goes up here would move everything under it.
      words: page.shownDone !== null && page.shownDone.id === agentBox.a.id && !sections.saysDone ? page.shownDone.said : ""
      action: page.shownDone !== null && page.shownDone.undo !== null ? "Undo" : ""
      actionReason: page.changeRefusal() || (sections.out !== null ? "Waiting for the saved choices to refresh…" : "")
      onActed: page.undoDone()
    }
    AppNotice {
      objectName: "appHeard"
      s: page.s
      words: page.heard !== null && page.heard.id === agentBox.a.id ? page.heard.said : ""
    }
    AppNotice {
      objectName: "appTrouble"
      s: page.s
      tone: "alert"
      // Said beside the setting it is about, where there is one.
      words: page.trouble !== null && page.trouble.id === agentBox.a.id && !sections.saysTrouble ? page.trouble.why : ""
    }
    AppNotice {
      objectName: "appProposalTrouble"
      s: page.s
      tone: "alert"
      words: page.proposalResult !== null && !page.proposalResult.ok ? page.proposalResult.why : ""
    }
    AppNotice { objectName: "revokeSaid"; s: page.s; words: page.notes[agentBox.a.id] || "" }
    AppConfirm {
      id: confirmBox
      objectName: "appConfirm"
      s: page.s
      // Under its setting, where it is about one (ui/parts/PartSlot).
      visible: agentBox.question !== null && !sections.saysQuestion
      words: page.asking !== null ? page.asking.why : ""
      rows: page.asking !== null ? page.asking.rows : []
      confirmText: agentBox.question !== null ? agentBox.question.confirmText : ""
      onConfirmed: page.confirmAsked()
      onCancelled: page.asking = null
      onClosed: page.focusCard()
    }

    AppAlso { page: page; a: agentBox.a; width: parent.width }

    // Its saved choices cannot be used, and the one way on from there.
    AppNotice {
      id: choicesNotice
      objectName: "appChoices"
      s: page.s
      tone: "alert"
      readonly property bool lost: agentBox.approved && ["missing", "unreadable"].indexOf(agentBox.choiceWord) >= 0
      // Waiting to be approved, none are saved yet; lost ones say so when asked.
      readonly property bool lostWaiting: agentBox.a.state !== "refused" && !agentBox.approved
          && (agentBox.choiceWord === "unreadable" || (page.trouble !== null && page.trouble.id === agentBox.a.id
                                                       && ["missing", "unreadable"].indexOf(page.trouble.code) >= 0))
      readonly property bool lostWatches: agentBox.approved && sections.jobs.state === "unreadable"
      readonly property bool resetNeeded: lost || lostWaiting || lostWatches
      words: lostWatches ? "Its watch list can't be read. Start again replaces all its saved choices and rules and clears the unreadable list."
             : lostWaiting ? "Its earlier choices can't be used. Start them again, then approve it."
             : !agentBox.approved ? ""
             : lost ? "It can't start: " + page.plain(agentBox.a.choices.why).slice(0, 300) + ". Its rules were in there too, so it stays stopped until you start its choices again."
             : agentBox.choiceWord === "old" ? "It can't start: " + page.plain(agentBox.a.choices.why).slice(0, 300) + "."
             : agentBox.choiceWord === "misfit" ? "It can't start until you choose again: " + page.misfitWords(agentBox.a) + "."
             : page.readyOf(agentBox.a).ok || !page.agentStops(agentBox.a) ? "" : "It can't start: " + page.readyOf(agentBox.a).why.slice(0, 300) + "."
      action: resetNeeded ? "Start again" : agentBox.approved && agentBox.choiceWord === "old" ? "Use its new settings page" : ""
      actionReason: page.changing !== null ? "Saving…" : !page.reportOk ? "The list could not be read just now." : page.s.serviceActive ? "" : page.offWords
      onActed: page.change(agentBox.a.id, { op: choicesNotice.resetNeeded ? "reset" : "start", fingerprint: agentBox.a.fingerprint }, null)
    }

    StayPut {
      id: answered
      s: page.s
      // The agent that waited here last: only its own answer is said.
      property string waited: ""
      readonly property bool waits: showing && agentBox.a.state !== "refused"
      onWaitsChanged: if (waits) waited = agentBox.a.id
      showing: !agentBox.approved
      words: !agentBox.approved || waited !== agentBox.a.id ? "" : "Approved. " + (page.plain(agentBox.a.say) !== "" ? "Try it: “" + agentBox.a.say + "”" : "You can use it now.")
      AppApproval { page: page; a: agentBox.a; width: parent.width; second: heldList.wanted }
    }
    // Built again for each agent: a list just picked from holds its choice for a
    // few seconds, and must not hold it over another agent's.
    Loader {
      readonly property string forId: agentBox.a.id
      width: parent.width
      visible: page.accessOpen && page.entryOf(forId) !== null
      active: visible
      id: accessLoader
      onForIdChanged: Qt.callLater(renew)
      // The one being replaced stays with the agent it was built for, so a pick
      // still on its way from it never lands on another.
      property string madeFor: ""
      readonly property var gone: ({ id: madeFor, name: "", state: "refused", links: [], asks: null, backend: null })
      Component.onCompleted: madeFor = forId
      function renew() { active = false; madeFor = forId; active = Qt.binding(function() { return accessLoader.visible }) }
      // Inside a component `page: page` would be the new object's own, empty.
      readonly property var owner: page
      sourceComponent: AppAccess { page: accessLoader.owner; a: accessLoader.owner.rowOf(accessLoader.madeFor) || accessLoader.gone }
    }
    AppApproval { page: page; a: agentBox.a; width: parent.width; visible: agentBox.approved && page.accessOpen }

    // --- its own settings: ui/parts draws them, this page runs what they ask for -------------
    AppProposal {
      s: page.s
      agent: agentBox.a
      request: page.proposal
      width: parent.width
      height: implicitHeight
      onAnswered: function(verdict) { page.proposalAnswered(verdict) }
    }
    AppNotice { objectName: "appLocked"; s: page.s; words: page.lockedWhy(agentBox.a) }
    SettingsSections {
      id: sections
      objectName: "appSections"
      width: parent.width
      visible: !!agentBox.a.settings
      s: page.s
      agent: agentBox.a
      shared: page.report !== null && page.report.shared ? page.report.shared : ({ neverTouch: [], state: "ok", why: "" })
      onQueueChanged: page.settingsWaiting = sections.queue.length === 0 ? null
          : { id: sections.agentId, labels: sections.queue.map(function(q) { return q.label }) }
      canChange: agentBox.approved && ["ok", "misfit"].indexOf(agentBox.choiceWord) >= 0 && page.reportOk
                 && page.changing === null && page.finishing === null && page.s.serviceActive
      item: page.item
      settled: page.settled
      trouble: page.trouble !== null && page.trouble.id === agentBox.a.id ? page.trouble.why : ""
      unsure: page.trouble !== null && page.trouble.id === agentBox.a.id && page.unclear(page.trouble.code)
      tellWhy: page.tellRefusal()
      doneAbout: page.shownDone !== null && page.shownDone.id === agentBox.a.id ? page.shownDone.about || null : null
      canUndo: page.shownDone !== null && page.shownDone.id === agentBox.a.id && page.shownDone.undo !== null
      onUndoWanted: page.undoDone()
      question: agentBox.question
      onQuestionConfirmed: page.confirmAsked()
      onQuestionCancelled: page.asking = null
      done: page.shownDone !== null && page.shownDone.id === agentBox.a.id ? page.shownDone.said : ""
      onChanged: function(values, item, rev) {
        var r = { op: "set", fingerprint: agentBox.a.fingerprint, rev: rev, values: values }
        if (item !== "") r.item = item
        page.change(agentBox.a.id, r, null, sections.about())
      }
      onActed: function(does, item) {
        var r = { op: "do", fingerprint: agentBox.a.fingerprint, does: does }
        if (item !== "") r.item = item
        page.change(agentBox.a.id, r, null, sections.about())
      }
      onStopped: function(item, rev) { page.change(agentBox.a.id, { op: "stop", fingerprint: agentBox.a.fingerprint, item: item, rev: rev }, null, sections.about()) }
      onAdded: function(words) { page.tell(agentBox.a.id, words) }
      onItemPicked: function(item) { page.itemPicked = item }
      onLost: function(id, labels, why) {
        page.keepWords("Not saved for " + page.nameOf(id) + ": " + labels.join(", ") + ". " + why)
      }
    }

    AppLast { page: page; a: agentBox.a; width: parent.width }
    AppDid { page: page; a: agentBox.a; width: parent.width }
  }
  // The change it proposes when talked to, and the answer: the card's owner in
  // Settings.qml fills the first and hears the second.
  property var proposal: null
  signal proposalAnswered(string verdict)
  // Not ready for a reason that AppAlso does not already say.
  function agentStops(a) { return a.state === "approved" && (page.alsoLoadsOf(a) === null || page.alsoLoadsOf(a).accepted) }
  function misfitWords(a) {
    return list(a.choices.misfit).map(function(m) {
      var p = page.partOf(a, m.key)
      return (p ? plain(p.label) : String(m.key)) + " (" + plain(m.why) + ")"
    }).join(", ").slice(0, 400)
  }

  // --- the tab as a whole: what is approved, and the wake phrases -------------------------------
  // The quiet end of the page: no box of its own, for nothing in it is a setting.
  Column {
    id: overallCard
    objectName: "appOverall"
    width: parent.width
    spacing: Style.space(6)
    topPadding: Style.space(4)
    leftPadding: Style.space(15)
    rightPadding: leftPadding
    Accessible.role: Accessible.Grouping
    Accessible.name: "Approvals and wake phrases"

    AppText {
      s: page.s
      tone: "dim"
      width: overallCard.inner
      text: page.report === null ? "Reading the application agents…"
            : page.rows.length === 0 ? (page.reportOk ? "None yet." : "")
            : page.rows.filter(function(r) { return r.state === "approved" }).length + " of " + page.rows.length +
              " approved. Approving is only ever done here; an edited manifest waits for you again."
    }
    readonly property real inner: width - leftPadding * 2
    AppText { s: page.s; tone: "dim"; wrapMode: Text.WrapAnywhere; width: overallCard.inner; text: "Folder: " + (page.folder !== "" ? page.folder : "~/.config/agentvoice/app-agents") }
    Text {
      width: overallCard.inner
      visible: page.listBytes(page.approvals) > page.capBytes * 0.75
      wrapMode: Text.WordWrap
      textFormat: Text.PlainText
      text: "The saved approvals are " + Math.ceil(page.listBytes(page.approvals) / 1024) + " KiB of the " + (page.capBytes / 1024) + " KiB that can be kept. Revoke the ones you no longer need."
      color: page.s.dim
      font.family: page.s.fontFamily
      font.pixelSize: Style.font.bodySmall
    }

    // The wake phrases: shown only while there is something to say, and
    // gone with its cause (a derived list, not a remembered flag).
    Column {
      id: crowd
      objectName: "wakeWarnings"
      width: overallCard.inner
      spacing: Style.space(4)
      visible: page.alikes.length > 0 || page.phrases.length > page.manyPhrases
      Repeater {
        model: alikeMore.all ? page.alikes : page.alikes.slice(0, page.fewAlikes)
        delegate: Text {
          required property var modelData
          width: crowd.width
          wrapMode: Text.WordWrap
          textFormat: Text.PlainText
          text: "⚠  “" + modelData[0].phrase + "” (" + modelData[0].who + ") and “" + modelData[1].phrase + "” (" + modelData[1].who +
                ") sound alike, so saying one can wake the other. Change one, or stop listening for one."
          color: page.s.urgent
          font.family: page.s.fontFamily
          font.pixelSize: Style.font.bodySmall
        }
      }
      TextLink {
        id: alikeMore
        objectName: "alikeMore"
        property bool all: false
        visible: page.alikes.length > page.fewAlikes
        text: all ? "Show fewer" : "and " + (page.alikes.length - page.fewAlikes) + " more"
        accessibleName: all ? "Show fewer pairs that sound alike"
                            : "Show " + (page.alikes.length - page.fewAlikes) + " more pairs that sound alike"
        foreground: page.s.foreground
        accent: page.s.accent
        onActivated: all = !all
      }
      Text {
        width: crowd.width
        visible: page.phrases.length > page.manyPhrases
        wrapMode: Text.WordWrap
        textFormat: Text.PlainText
        text: "You're listening for " + page.phrases.length + " wake phrases; more phrases mean more false wakes. Stop listening for the agents you only reach by typing or through other agents."
        color: page.s.dim
        font.family: page.s.fontFamily
        font.pixelSize: Style.font.bodySmall
      }
    }

    // Which phrase is the problem: measured, on demand.
    Column {
      id: measured
      objectName: "wakeCheck"
      width: overallCard.inner
      spacing: Style.space(4)
      AppButton {
        id: wakeButton
        fontSize: Style.font.bodySmall
        objectName: "wakeCheckButton"
        width: Math.min(implicitWidth, parent.width)
        text: page.wakeRunning ? "Checking…" : parent.width < Style.space(170) ? "Check phrases" : "Check the wake phrases"
        accessibleName: page.wakeRunning ? "Checking the wake phrases" : "Check the wake phrases"
        enabled: !page.wakeRunning
        opacity: enabled ? 1 : 0.5
        tooltipText: "Tries each phrase you listen for on recorded-style speech of ordinary talk and says which ones wake by mistake. Takes a few seconds, and a few minutes the first time."
        ink: page.s.foreground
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
        font.pixelSize: Style.font.bodySmall
      }
      Text {
        width: parent.width
        visible: page.wakeShown !== null && !page.wakeShown.ok
        wrapMode: Text.WordWrap
        textFormat: Text.PlainText
        text: page.wakeShown !== null ? "The check could not run: " + String(page.wakeShown.why).slice(0, 300) : ""
        color: page.s.urgent
        font.family: page.s.fontFamily
        font.pixelSize: Style.font.bodySmall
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
          font.pixelSize: Style.font.bodySmall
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
        font.pixelSize: Style.font.bodySmall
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
        font.pixelSize: Style.font.bodySmall
      }
      Text {
        width: parent.width
        visible: page.wakeShown !== null && page.wakeShown.ok
        wrapMode: Text.WordWrap
        textFormat: Text.PlainText
        text: page.wakeShown !== null ? String(page.wakeShown.rule) + " " + String(page.wakeShown.caveat) : ""
        color: page.s.dim
        font.family: page.s.fontFamily
        font.pixelSize: Style.font.bodySmall
      }
    }
  }

  // --- what cannot be a card -----------------------------------------------------------------------
  Card {
    raised: true
    objectName: "refusedFolders"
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
    raised: true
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
          questionLines: 8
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

  // --- how the card shows a manifest ---------------------------------------------------------------------
  readonly property var levelWords: ({ ask: "ask (asks before it changes anything)",
                                       edits: "edits (changes files in its own scope without asking)",
                                       trusted: "trusted (runs without asking)" })
  function fmtLevel(v) { return typeof v === "string" ? (page.levelWords[v] || v) : "" }
  function fmtList(v) { return isList(v) ? (v.length ? list(v).map(String).join(", ") : "none") : "" }
  readonly property var optionalRows: ["May ask", "Watches", "Pictures of windows", "Rules it is held to"]
  function fmtWatches(m) {
    return m && m.watches && typeof m.watches === "object"
           ? fmtList(list(m.watches.kinds).map(function(kind) { return kind === "session" ? "chat" : kind })) : "none"
  }
  function fmtPictures(m) { return m && m.watches && m.watches.pictures === true ? "yes, it may look at pictures of the windows it watches" : "none" }
  // Each on a line, its label being the agent's words, with what kind it is in
  // Agent Voice's.
  function fmtRules(v) {
    return list(v).map(function(r) { return r ? String(r.label) + ": " + page.ruleSense(r.rule) : "" }).join("\n") || "none"
  }
  function ruleSense(rule) {
    return ({ "paths.never": "paths it can't open", "paths.only": "the only paths it can open", "paths.write": "the only folder it can write in",
              "files.contents": "whether it reads inside files", "files.limit": "how many files it can open",
              "notes.write": "the only notes it can change" })[rule] || String(rule)
  }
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
      var paths = list(c.paths).join(", ")
      return String(c.tool) + (paths !== "" ? " " + paths : "") + (c.what ? ": " + c.what : "")
    }).join("\n")
  }
  function fmtExcluded(v) {
    var on = v === true || (v !== null && typeof v === "object")
    // Its own file only where the manifest names one.
    return !on ? "no excluded paths" : "refuses secret paths (a built-in list" + (v !== true && plain(v.ignoreFile) !== "" ? ", plus its own ignore file" : "") + ")"
  }
  function fmtReply(v) {
    if (!v || typeof v !== "object") return ""
    return (isList(v.shape) ? list(v.shape).join(" · ") : "") + (v.maxChars ? ", at most " + v.maxChars + " characters" : "")
  }
  function fmtModel(v) {
    if (!v || typeof v !== "object") return "none suggested"
    return [page.s.programLabel(v.program), v.model, v.effort].filter(function(x) { return x }).join(" ") || "none suggested"
  }
  // The rows of what it asks for, each with what was approved where that
  // differs. The approved copy is the manifest, which may leave out what it
  // does not ask for; `a.asks` never does.
  function askRows(a) {
    var k = a.asks || {}, w = a.approved && typeof a.approved === "object" ? a.approved : null
    var rules = page.list(a.settings ? a.settings.rules : []).filter(Boolean)
    var oldRules = page.list(a.approvedRules).filter(Boolean)
    var defs = [
      ["Level", page.fmtLevel(k.level), w ? page.fmtLevel(w.level) : null],
      ["Tools", page.fmtList(k.tools), w ? page.fmtList(w.tools || []) : null],
      ["Skills", page.fmtSkills(k.skills), w ? page.fmtSkills(w.skills || []) : null],
      ["Changes it makes", page.fmtChanges(k.changes), w ? page.fmtChanges(w.changes || []) : null],
      ["May ask", page.fmtList(page.list(a.mayAsk)), w ? page.fmtList(page.list(w.asks)) : null],
      ["Watches", page.fmtWatches(a.manifest), w ? page.fmtWatches(w) : null],
      ["Pictures of windows", page.fmtPictures(a.manifest), w ? page.fmtPictures(w) : null],
      ["Rules it is held to", page.fmtRules(rules), w ? page.fmtRules(oldRules) : null],
      ["Secrets", page.fmtExcluded(a.manifest && a.manifest.excludedPaths ? a.manifest.excludedPaths : k.excludedPaths), w ? page.fmtExcluded(w.excludedPaths) : null],
      ["Notes", plain(k.notes), w ? plain(w.notes) || "none" : null],
      ["Replies", page.fmtReply(k.reply), w ? page.fmtReply(w.reply) : null],
      ["Suggested model", page.fmtModel(k.model), w ? page.fmtModel(w.model) : null]
    ]
    var out = []
    for (var i = 0; i < defs.length; i++) {
      var was = defs[i][2]
      // Only what it has, or had: most agents ask nobody and watch nothing.
      if (page.optionalRows.indexOf(defs[i][0]) >= 0 && defs[i][1] === "none" && (was === null || was === "none")) continue
      var row = { label: defs[i][0], asks: defs[i][1], was: was === null ? "" : was,
                  differs: a.state === "changed" && was !== null && was !== defs[i][1] }
      if (row.label === "Level" && page.focusedOnly(a)) {
        row.asks = k.level === "ask" ? "On Antigravity it gets Ask first"
                  : "Asks for " + page.levelLabel(k.level) + "; on Antigravity it gets Ask first"
      }
      if (row.label === "Rules it is held to" && a.state === "changed" && w) {
        function sameRule(x, y) { return x.key === y.key && x.rule === y.rule && x.label === y.label }
        row.lines = rules.map(function(r) {
          return { words: page.fmtRules([r]), added: !oldRules.some(function(old) { return sameRule(r, old) }) }
        })
        if (!row.lines.length) row.lines.push({ words: "none", added: false })
        var removed = oldRules.filter(function(old) { return !rules.some(function(r) { return sameRule(r, old) }) })
        row.differs = removed.length > 0
        row.was = page.fmtRules(removed)
      }
      out.push(row)
    }
    // What the manifest says about itself, only when it changed.
    if (a.state === "changed" && w) {
      var self = [["Name", a.name, w.name], ["Wake phrase", a.wakePhrase, w.wakePhrase], ["Job", a.job, w.job],
                  ["About", a.about, w.about], ["Example", a.say, w.say], ["On its card", a.short, w.short]]
      for (var j = 0; j < self.length; j++)
        if (typeof self[j][2] === "string" && self[j][1] !== undefined && self[j][2] !== self[j][1])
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
