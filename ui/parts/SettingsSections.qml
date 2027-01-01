import QtQuick
import qs.Commons
import ".."
import "values.js" as Values

// An application agent's own settings, drawn from its settings file: the one
// place the page's frame and its parts meet.
// It starts nothing and saves nothing: every change goes up as a signal, and
// the frame runs `agentvoice app change` with it.
//
// A control shows the report's value. What was just picked stands over it
// (`picks`) until the frame has an answer: saved, a report shows it; refused
// or asked about, it goes back. One change is out at a time; one picked
// meanwhile waits its turn, and is dropped when the one before it was refused.
Column {
  id: sections

  // The overlay: theme, fonts, monitors.
  required property var s
  // One row of `agentvoice app list --json --page`, whole.
  required property var agent
  // The report's `shared`: { neverTouch, state, why }.
  property var shared: ({ neverTouch: [], state: "ok", why: "" })
  // Approved, choices ok or misfit, a good listing, nothing running.
  property bool canChange: false
  // The watch whose settings show, by id; "" for none.
  property string item: ""
  // Goes up by one when a change was refused or a report arrived: a control
  // then drops what was picked and shows the report's value.
  property int settled: 0
  // What the frame says of the last change to this agent: why it was refused,
  // or that it is saved. Said again beside the setting it was about.
  property string trouble: ""
  // `trouble` does not say it was refused: it may have been saved.
  property bool unsure: false
  property string done: ""
  property var doneAbout: null
  readonly property var saved: done !== "" && doneAbout ? { item: doneAbout.item, key: doneAbout.key, bad: false, why: done } : null
  // Whether the frame can put the last change back; asked for with `undoWanted`.
  property bool canUndo: false
  // The second question the frame has for this agent, or null: { words, rows,
  // confirmText }. Drawn under the setting it is about, so what is above and
  // beside it stays where it is; the frame draws it when it is about none.
  // `about`, here and in `doneAbout`, is the { item, key } it is of: it goes out
  // with the change and comes back with its answer, so an answer that comes
  // after another agent was looked at still finds its setting.
  property var question: null
  readonly property var asked: question !== null && question.about ? question.about : null
  readonly property bool saysQuestion: question !== null && asked !== null && stands(asked.item, asked.key)
  // Why the frame cannot send a watch request just now.
  property string tellWhy: ""
  // The refusal is said beside its setting, and that is on the page now, so
  // the frame need not.
  readonly property bool saysTrouble: note !== null && note.bad && note.why === trouble && stands(note.item, note.key)
  // So is a save, from the moment it goes out: the frame's own line would push
  // the page down under the pointer, and let it up again.
  readonly property bool saysDone: out !== null ? stands(out.item, out.key) : saved !== null && stands(saved.item, saved.key)

  // rev: of the values the control was showing when the person began.
  // item "" is the agent itself.
  signal changed(var values, string item, int rev)
  signal acted(string does, string item)
  signal stopped(string item, int rev)
  signal added(string words)
  signal itemPicked(string item)
  // Queued choices that were never sent.
  signal lost(string id, var labels, string why)
  signal undoWanted()
  signal questionConfirmed()
  signal questionCancelled()

  spacing: Style.space(12)

  // --- the file ----------------------------------------------------------------------
  readonly property string agentId: agent && agent.id ? String(agent.id) : ""
  readonly property bool approved: !!agent && agent.state === "approved"
  readonly property string choiceState: agent && agent.choices ? Values.plain(agent.choices.state) : ""
  // Nothing is saved for it yet: what it would start with is shown, off.
  readonly property bool starting: !approved && ["ok", "misfit"].indexOf(choiceState) < 0
  readonly property bool changedPage: !!agent && agent.state === "changed"
  readonly property var preview: changedPage && agent.choicePreview ? agent.choicePreview : null
  // Changed, with nothing saved to show: an empty list here says nothing.
  readonly property bool defaultsOnly: changedPage && preview === null && starting
  // As text, so a report that says the same rebuilds nothing: the keyboard's
  // place and half typed words stay.
  readonly property string pageText: JSON.stringify({ id: agentId, sections: agent && agent.settings && agent.settings.page ? Values.list(agent.settings.page.sections) : [] })
  readonly property var drawn: JSON.parse(pageText).sections
  // Notes at the end of a watch page belong below the chosen watch.
  readonly property var afterItems: {
    var last = -1
    for (var i = 0; i < drawn.length; i++) if (drawn[i]["for"] !== undefined) last = i
    return last < 0 ? [] : drawn.slice(last + 1).filter(function(box) {
      return box["for"] === undefined && box.parts.every(function(p) { return p.part === "info" && !p.needs })
    })
  }
  readonly property var own: boxesFor(drawn.filter(function(x) { return x["for"] === undefined && afterItems.indexOf(x) < 0 }), "")
  readonly property var perItem: drawn.filter(function(x) { return x["for"] !== undefined })
  // Each box says whose it is. A Repeater keeps its rows when a new list equals
  // the old one, so without that two watches would share one set of controls,
  // and a key pressed on one would be saved for the other.
  function boxesFor(sections, id) {
    return sections.map(function(b) { return Object.assign({ agent: agentId, item: id }, b) })
  }
  readonly property var jobPart: {
    for (var i = 0; i < own.length; i++)
      for (var j = 0; j < own[i].parts.length; j++) if (own[i].parts[j].part === "job-list") return own[i].parts[j]
    return null
  }
  // The one list of things it is doing: { state, why, list }.
  readonly property var jobs: {
    var by = jobPart !== null && agent.items && typeof agent.items === "object" ? agent.items[jobPart.key] : null
    return by && typeof by === "object" ? { state: by.state === "ok" ? "ok" : "unreadable", why: Values.plain(by.why), list: Values.list(by.list).filter(function(i) { return i && typeof i.id === "string" }) }
                                        : { state: "ok", why: "", list: [] }
  }
  function itemRow(id) {
    for (var i = 0; i < jobs.list.length; i++) if (jobs.list[i].id === id) return jobs.list[i]
    return null
  }
  readonly property var itemNow: item === "" ? null : itemRow(item)

  function ruleOf(key) {
    var r = agent && agent.settings ? Values.list(agent.settings.rules).filter(function(x) { return x && x.key === key }) : []
    return r.length > 0 ? r[0] : null
  }
  function misfitOf(key) {
    var m = agent && agent.choices ? Values.list(agent.choices.misfit).filter(function(x) { return x && x.key === key }) : []
    return m.length > 0 ? Values.plain(m[0].why).slice(0, 200) || "it no longer fits" : ""
  }
  function cannotOf(id, key) {
    var row = id === "" ? null : itemRow(id)
    var c = row ? Values.list(row.cannot).filter(function(x) { return x && x.key === key }) : []
    return c.length > 0 ? Values.plain(c[0].why).slice(0, 300) || "This can't be told for this one." : ""
  }
  function sourceOf(key) {
    return agent && agent.sources ? Values.list(agent.sources[key]).filter(function(o) { return o && typeof o.id === "string" && typeof o.label === "string" }) : []
  }
  function statusOf(key) {
    var st = agent && agent.status ? agent.status[key] : null
    return st && typeof st === "object" ? { label: Values.plain(st.label), text: Values.plain(st.text), busy: st.busy === true, problem: Values.plain(st.problem) } : { label: "", text: "", busy: false, problem: "" }
  }
  function who(id) {
    if (id === "main") return s.mainLabel
    for (var i = 0; i < s.voiceAgents.length; i++)
      if (s.agentId(s.voiceAgents[i]) === id) return s.agentLabel(s.voiceAgents[i])
    return id
  }
  // Seconds since the epoch, read again with each report.
  readonly property real now: settled >= 0 ? Date.now() / 1000 : 0

  // --- values ----------------------------------------------------------------------------
  // Whether a setting is drawn now: of the agent or the watch that shows, and
  // not hidden by the switch it needs.
  function stands(id, key) {
    if (id !== "" && (id !== item || itemRow(id) === null)) return false
    var all = (id === "" ? own : perItem).reduce(function(out, b) { return out.concat(b.parts) }, [])
    var def = all.filter(function(p) { return p.key === key })[0]
    if (!def) return false
    if (typeof def.needs !== "string") return true
    return shown(id, all.filter(function(p) { return p.key === def.needs })[0] || { key: def.needs }) === true
  }

  // `item + "\n" + key` -> { value }
  property var picks: ({})
  property var queue: []        // { item, key, value, began }
  property var out: null        // { set, item, key, value, rev }
  property var note: null       // { item, key, bad, why }: a refusal
  // Saves of its own, `item + "\n" + rev` -> the rev each made. What was begun
  // before one of those goes on from it; anybody else's change is not in here,
  // so the old rev goes along and the daemon refuses it.
  property var steps: ({})
  function revNow(id, rev) {
    while (steps[id + "\n" + rev] !== undefined) rev = steps[id + "\n" + rev]
    return rev
  }

  function revOf(id) {
    var row = id === "" ? null : itemRow(id)
    return id === "" ? (agent.choices && typeof agent.choices.rev === "number" ? agent.choices.rev : 0) : row ? row.rev : -1
  }
  function savedValue(id, key) {
    var row = id === "" ? null : itemRow(id)
    var by = id === "" ? (agent.choices ? agent.choices.values : null) : row ? row.values : null
    return by && typeof by === "object" && Object.prototype.hasOwnProperty.call(by, key) ? by[key] : undefined
  }
  function pickOf(id, key) {
    var k = id + "\n" + key
    return Object.prototype.hasOwnProperty.call(picks, k) ? picks[k] : null
  }
  // undefined: not known, and never the default passed off as what was saved.
  function shown(id, def) {
    var p = pickOf(id, def.key)
    if (p !== null) return p.value
    if (preview !== null) {
      if (id !== "" && itemRow(id) !== null) return savedValue(id, def.key)
      if (id === "" && Object.prototype.hasOwnProperty.call(preview, def.key)) return preview[def.key]
    }
    return starting ? def["default"] : savedValue(id, def.key)
  }
  // What the person is looking at as they begin.
  function begin(id, def) { return { value: shown(id, def), rev: revOf(id) } }
  function dropPick(id, key) {
    var p = Object.assign({}, picks)
    delete p[id + "\n" + key]
    picks = p
  }

  // A change of its own is being answered: the controls stay on, and what is
  // picked waits.
  readonly property bool live: canChange || (out !== null && approved)
  readonly property bool canAct: canChange && out === null
  // Drawn off only when it lasts, so a save does not blink.
  property bool faded: false
  onLiveChanged: { if (live) { fader.stop(); faded = false } else fader.restart() }
  Component.onCompleted: faded = !live
  Timer { id: fader; interval: 400; onTriggered: sections.faded = !sections.live }

  // `forAgent` is the one the control was built for: a choice still on its way
  // from it never lands on another.
  function choose(forAgent, id, def, value, began) {
    // A key pressed on a slider just before another agent was picked.
    if (forAgent !== agentId) {
      lost(forAgent, [Values.plain(def.label) || def.key], "You went to another agent before Agent Voice took it.")
      return
    }
    if (!live || Values.same(value, shown(id, def))) return
    note = null
    var p = Object.assign({}, picks)
    p[id + "\n" + def.key] = { value: value }
    var from = began || begin(id, def)
    picks = p
    queue = queue.filter(function(q) { return q.item !== id || q.key !== def.key }).concat([{ item: id, key: def.key, label: Values.plain(def.label) || def.key, value: value, began: from }])
    next()
  }
  function next() {
    if (out !== null || queue.length === 0 || !canChange) return
    var q = queue[0]
    queue = queue.slice(1)
    if (revOf(q.item) < 0) { drop(); return }
    var rev = revNow(q.item, q.began.rev)
    out = { set: true, item: q.item, key: q.key, value: q.value, rev: rev }
    patience.restart()
    var values = {}
    values[q.key] = q.value
    changed(values, q.item, rev)
  }
  onCanChangeChanged: if (canChange) next()
  function act(id, def) {
    if (!canAct) return
    note = null
    out = { set: false, item: id, key: def.key }
    patience.restart()
    acted(def.does, id)
  }
  function stop(id, def, rev) {
    if (!canAct) return
    note = null
    out = { set: false, item: "", key: def.key }
    patience.restart()
    stopped(id, rev)
  }
  // Whose change is out, for the frame to hand back with the answer.
  function about() { return out === null ? null : { item: out.item, key: out.key } }
  // The last change put back: only by the setting it was of, and answered there.
  function undo(id, key) {
    if (!canAct || saved === null || saved.item !== id || saved.key !== key) return
    out = { set: false, item: id, key: key }
    note = null
    patience.restart()
    undoWanted()
  }
  // The answer to the question under setting `key`, and to no other.
  function answer(id, key, yes) {
    if (!saysQuestion || asked.item !== id || asked.key !== key) return
    if (!yes) { questionCancelled(); return }
    if (!canAct) return
    out = { set: false, item: id, key: key }
    note = null
    patience.restart()
    questionConfirmed()
  }
  function drop() { picks = ({}); queue = []; out = null; patience.stop() }

  onSettledChanged: settle()
  function settle() {
    var o = out
    if (o === null) { if (queue.length === 0) picks = ({}); return }
    out = null
    patience.stop()
    // Its own save only by the frame's word (`done` is this change's, cleared
    // when it went out): the same value can be somebody else's, saved while
    // this one was refused.
    var ok = trouble === "" && question === null && (!o.set || (done !== "" && Values.same(savedValue(o.item, o.key), o.value) && revOf(o.item) > o.rev))
    if (ok && o.set) steps[o.item + "\n" + o.rev] = o.rev + 1
    if (!ok) {
      var waiting = queue.map(function(q) { return q.label })
      drop()
      if (trouble !== "") note = { item: o.item, key: o.key, bad: true, unsure: unsure, why: trouble }
      if (waiting.length > 0)
        lost(agentId, waiting, question !== null ? "The previous change still needs confirmation." : "The previous change did not finish.")
      return
    }
    if (o.set && !queue.some(function(q) { return q.item === o.item && q.key === o.key })) dropPick(o.item, o.key)
    next()
  }
  // No answer at all, and no report either: longer than the frame waits.
  Timer { id: patience; interval: 25000; onTriggered: sections.drop() }
  // The one before: what of its was still waiting its turn is not sent.
  property string was: ""
  onAgentIdChanged: {
    var waiting = queue.map(function(q) { return q.label }), before = was
    was = agentId
    drop()
    note = null
    steps = ({})
    if (before !== "" && waiting.length > 0) lost(before, waiting, "You went to another agent before Agent Voice took it.")
  }

  // --- drawn ---------------------------------------------------------------------------------
  AppText {
    s: sections.s
    tone: sections.changedPage ? "" : "dim"
    text: sections.drawn.length === 0 ? ""
          : sections.preview !== null ? "Preview for approval. Your choices appear where they still fit. The other settings show its defaults."
          : sections.changedPage ? (sections.starting ? "These are its defaults. Your choices come back when you approve, wherever they still fit."
                                    : "Your saved choices are shown for approval. They come back when you approve.")
          : sections.starting ? "How it starts out. You can change these once you approve it." : ""
  }

  SectionBoxes { board: sections; boxes: sections.own; width: parent.width }

  Column {
    width: parent.width
    visible: sections.itemNow !== null && sections.perItem.length > 0
    spacing: Style.space(2)
    topPadding: Style.space(6)
    AppText {
      objectName: "settingsFor"
      s: sections.s
      font.pixelSize: Style.font.title
      font.bold: true
      maximumLineCount: 3
      elide: Text.ElideRight
      text: sections.itemNow !== null ? "Settings for “" + Values.plain(sections.itemNow.label) + "”" : ""
    }
    AppText {
      s: sections.s
      tone: "dim"
      text: sections.jobs.list.length > 1 ? "Only this watch. Pick another above to change that one." : "Only this watch."
    }
  }
  // By text, so a report that says the same builds nothing again.
  readonly property string itemText: itemNow !== null || starting ? JSON.stringify(boxesFor(perItem, itemNow !== null ? item : "")) : ""
  SectionBoxes {
    board: sections
    width: parent.width
    boxes: sections.itemText !== "" ? JSON.parse(sections.itemText) : []
  }
  SectionBoxes { board: sections; boxes: sections.boxesFor(sections.afterItems, ""); width: parent.width }
}
