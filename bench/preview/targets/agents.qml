// End to end on the Agents page, through real saves: run with a scratch
// config so every write lands in a scratch shell.json and comes back through
// the store's reload, exactly as on the real shell.
//
//   preview.sh --config bench/preview/configs/agents8.json \
//     --state bench/preview/states/agents.json --wait 60 --out /tmp/a agents
//   grep PREVIEW /tmp/a.log
//
// Each check logs "PREVIEW PASS ..." or "PREVIEW FAIL ...", and the last line
// is "PREVIEW DONE n passed, m failed". It expects the agents8 config (sora,
// hazel, echo-local, nova, atlas, max, sage); --live-config with the real
// shell.json works too if it has a "sora".
//
// What it is for: a control that lost its place after every save (a Repeater
// handed a new array rebuilds everything under it), a dropdown that closed
// under you for the same reason, a half-typed name saved onto the agent
// picked next, and that a save of one agent leaves every other agent's
// entry exactly as it was. Those only show on the round trip, so a stubbed
// write could never catch them.
import QtQuick
import QtTest
import Quickshell
import "plugin"

ShellRoot {
  Backdrop { }

  Settings {
    id: overlay
    Component.onCompleted: overlay.open('{"page":"agents","agent":"sora"}')

    TestEvent { id: input }

    property int passed: 0
    property int failed: 0
    function check(ok, what) {
      if (ok) passed++; else failed++
      console.warn("PREVIEW " + (ok ? "PASS " : "FAIL ") + what)
    }

    // Skips what cannot be seen or clicked: hidden items, and anything fully
    // transparent (SegmentedChoice's measuring copy of its chips).
    function find(item, test) {
      if (!item || item.visible === false || item.opacity === 0) return null
      if (test(item)) return item
      var kids = item.children || []
      for (var i = 0; i < kids.length; i++) {
        var hit = find(kids[i], test)
        if (hit) return hit
      }
      return null
    }
    // Hidden ones too: for asking whether something is there but not shown.
    function findAny(item, test) {
      if (!item) return null
      if (test(item)) return item
      var kids = item.children || []
      for (var i = 0; i < kids.length; i++) {
        var hit = findAny(kids[i], test)
        if (hit) return hit
      }
      return null
    }
    function content() { return overlay.pageScroll ? overlay.pageScroll.contentItem : null }
    function cardIn(root, title) {
      return find(root, function(i) { return i.title === title && i.highlighted !== undefined })
    }
    // A synthetic click lands wherever the item is on screen, so anything
    // below the fold is scrolled to first or the click hits nothing.
    function reveal(item) {
      var f = overlay.pageScroll
      if (!f || !item) return
      var y = item.mapToItem(f.contentItem, 0, 0).y
      f.contentY = Math.max(0, Math.min(y - 40, f.contentHeight - f.height))
    }
    function roster(id) { return find(content(), function(i) { return i.objectName === "roster-" + id }) }
    // The item around the chosen agent's tabs, if it is `id`'s.
    function tabsOf(id) { return find(content(), function(i) { return i.objectName === "agent-" + id }) }
    // Setup, built again for each agent: the same item means it was not.
    function setupTab() { return find(content(), function(i) { return i.runOn !== undefined && i.write !== undefined }) }
    function rowOrSlider(label) { return find(content(), function(i) { return i.label === label && i.unit === "%" }) }
    function findLast(name) {
      var hit = null
      find(content(), function(i) { if (i.objectName === name) hit = i; return false })
      return hit
    }
    function switchIn(root) { return find(root, function(i) { return i.trackWidth !== undefined && i.toggled !== undefined }) }
    function field(root, label) {
      return find(rowIn(root, label), function(i) { return i.placeholderText !== undefined && i.editingFinished !== undefined })
    }
    // Keys go to the overlay's card, as the real shell's focus would.
    property var keyInput: null
    function key(k, mods) {
      if (!keyInput) keyInput = Qt.createQmlObject("import QtTest; TestEvent {}", overlay.pageScroll.contentItem)
      for (var i = overlay.pageScroll; i; i = i.parent) if (i.objectName === "settingsCard") i.forceActiveFocus()
      keyInput.keyClick(k, mods === undefined ? Qt.NoModifier : mods, -1)
    }
    function clickItem(b, label) {
      if (!b) { check(false, "found " + label); return false }
      reveal(b)
      console.warn("PREVIEW click " + label)
      input.mouseClick(b, b.width / 2, b.height / 2, Qt.LeftButton, Qt.NoModifier, -1)
      return true
    }
    function clickIn(root, text, label) {
      return clickItem(find(root, function(i) { return i.text === text && i.clicked !== undefined }), label)
    }
    function rowIn(root, label) {
      return find(root, function(i) { return i.label === label && i.stacked !== undefined })
    }
    function dropdownIn(root) {
      return find(root, function(i) { return i.popupOpen !== undefined && i.options !== undefined })
    }
    function endpointOf(root) { return find(root, function(i) { return i.objectName === "agent-endpoint" }) }
    function selectorIn(root, label) {
      return find(root, function(i) { return (i.label === label || i.accessibleName === label) && i.placeholder !== undefined && i.committed !== undefined })
    }
    // The MenuList a CompactSelector opens: a Popup, so in `data`, not
    // `children`.
    function menuOf(sel) {
      var d = sel ? sel.data : []
      for (var i = 0; i < d.length; i++) if (d[i] && d[i].entries !== undefined && d[i].choose !== undefined) return d[i]
      return null
    }
    // Opens the selector with a real click, then chooses through the menu's
    // own choose(), which is what a click on an entry calls.
    property var pending: null
    function openSelector(root, label) {
      var sel = selectorIn(root, label)
      if (!clickItem(sel, label + " selector")) return
      pending = sel
    }
    function choose(value, label) {
      var m = menuOf(pending)
      check(m !== null && m.opened, label + ": the menu opened")
      if (!m) return
      for (var i = 0; i < m.entries.length; i++) {
        var e = m.entries[i]
        if (String((e !== null && typeof e === "object") ? e.value : e) === value) { m.choose(i); return }
      }
      check(false, label + ": " + value + " is offered")
    }
    function agent(id) {
      for (var i = 0; i < overlay.voiceAgents.length; i++)
        if (overlay.agentId(overlay.voiceAgents[i]) === id) return overlay.voiceAgents[i]
      return null
    }

    property var before: ({})
    property var held: null
    property var heldDrop: null
    property int step: 0
    // Ticks after the settings first loaded: a click sent while the overlay
    // is still coming up lands on nothing.
    property int warm: 0
    readonly property var steps: [
      function() {
        var b = {}
        for (var i = 0; i < overlay.voiceAgents.length; i++)
          b[overlay.agentId(overlay.voiceAgents[i])] = JSON.stringify(overlay.voiceAgents[i])
        overlay.before = b
        check(roster("sora") && roster("sora").chosen && !roster("main").chosen, "the deep link chose sora")
        check(overlay.detailsTab === "setup", "on Setup")
        check(roster("sora").chips.length >= 3, "her card has its pills (" + roster("sora").chips.map(function(p) { return p.text }).join(" | ") + ")")
        for (var t of ["Identity", "Permission", "Voice", "While it works"])
          check(cardIn(tabsOf("sora"), t) !== null, "sora has her " + t + " card")
        check(endpointOf(tabsOf("sora")) === null, "and no endpoint block")
        held = setupTab()
        openSelector(cardIn(tabsOf("sora"), "Identity"), "Effort")
      },
      function() { choose((agent("sora") || {}).effort === "high" ? "low" : "high", "sora effort") },
      function() {
        check(["high", "low"].indexOf((agent("sora") || {}).effort) >= 0, "the effort was saved and read back")
        check(setupTab() === held, "Setup was not rebuilt by the save")
        clickIn(cardIn(tabsOf("sora"), "Voice"), "Its own", "sora speed: its own")
      },
      function() {
        check(Number((agent("sora") || {}).speed) >= 50, "its own speed was saved (" + (agent("sora") || {}).speed + ")")
        check(find(tabsOf("sora"), function(i) { return i.label === "Its own speed" && i.unit === "%" }) !== null, "its speed slider is shown")
        var d = dropdownIn(rowIn(cardIn(tabsOf("sora"), "Voice"), "Voice"))
        check(d !== null, "its voice dropdown is drawn")
        if (d) { d.open(); heldDrop = d }
      },
      function() {
        check(heldDrop && heldDrop.popupOpen, "the voice dropdown opened")
        overlay.put("chimes", overlay.setting("chimes", true) !== true)
      },
      function() {
        check(heldDrop && heldDrop.popupOpen, "the dropdown stayed open through an unrelated save")
        if (heldDrop) heldDrop.close()
        clickIn(cardIn(tabsOf("sora"), "Voice"), "Same as main (110%)", "speed back to main")
      },
      function() {
        check(Number((agent("sora") || {}).speed || 0) === 0, "speed back to following the main agent")
        // Typed, and another agent picked before the box is left.
        var f = field(cardIn(tabsOf("sora"), "Identity"), "Name")
        check(f !== null, "her name box is found")
        if (f) { f.forceActiveFocus(); f.text = "Sora Typed" }
        clickItem(roster("hazel"), "hazel's card")
      },
      function() {
        check(roster("hazel").chosen, "a click on a card chooses it")
        check((agent("sora") || {}).label === "Sora Typed", "the half-typed name was saved on sora (" + (agent("sora") || {}).label + ")")
        check(JSON.stringify(agent("hazel")) === overlay.before["hazel"], "and hazel's entry was not touched")
        var f = field(cardIn(tabsOf("hazel"), "Identity"), "Name")
        check(f && f.text === "Hazel", "hazel's box shows her own name (" + (f ? f.text : "none") + ")")
        clickItem(roster("main"), "the main agent's card")
      },
      function() {
        var m = tabsOf("main")
        check(rowIn(cardIn(m, "Identity"), "Wake phrase") !== null, "the main agent has its wake phrase")
        check(rowIn(cardIn(m, "Voice"), "Voice") !== null, "and its voice")
        check(find(m, function(i) { return i.label === "Speaking speed" && i.unit === "%" }) !== null, "and its speaking speed")
        check(switchIn(roster("main")) === null, "and no switch on its card")
        openSelector(cardIn(m, "Identity"), "Effort")
      },
      function() { choose("low", "main effort low") },
      function() {
        var eff = overlay.setting("agentEfforts", {})
        check(eff && eff.claude === "low", "the main effort was saved per program (" + JSON.stringify(eff) + ")")
        key(Qt.Key_BracketRight)
      },
      function() {
        check(roster("sora").chosen, "] goes to the next agent")
        key(Qt.Key_3)
      },
      function() {
        check(overlay.detailsTab === "tools", "3 opens Tools & skills")
        key(Qt.Key_BracketLeft); key(Qt.Key_BracketLeft)
      },
      function() {
        check(roster("sage").chosen && overlay.detailsTab === "tools", "[ goes back, round to the last, on the same tab")
        clickItem(find(content(), function(i) { return i.label === "All" && i.clicked !== undefined }), "All")
      },
      function() {
        check(overlay.detailsTab === "all", "All opens")
        check(tabsOf(overlay.detailsAgent) === null, "All has no tabs")
        check(find(content(), function(i) { return i.text === "Trash" || i.title === "Trash" }) !== null, "All has the trash")
        clickItem(roster("echo-local"), "echo's card")
      },
      function() {
        check(roster("echo-local").chosen && overlay.detailsTab !== "all", "a card leaves All (" + overlay.detailsTab + ")")
        key(Qt.Key_1)
      },
      function() {
        var e = tabsOf("echo-local")
        check(endpointOf(e) !== null, "the endpoint agent has its endpoint block")
        check(rowIn(cardIn(e, "Permission"), "Level") === null && cardIn(e, "Permission") !== null,
              "its Permission card says why instead of offering a level")
        clickItem(switchIn(roster("nova")), "nova's switch")
      },
      function() {
        check((agent("nova") || {}).enabled === true, "the roster's switch turned nova on")
        check(roster("echo-local").chosen, "and did not choose it")
        clickItem(switchIn(roster("nova")), "nova's switch, back")
      },
      function() {
        check((agent("nova") || {}).enabled === false, "and off again")
        overlay.goTo("agents", "atlas", "advanced")
      },
      function() {
        // A slider moved by key, and another agent picked at once: saved,
        // and on the agent it was moved for.
        var sl = find(find(content(), function(i) { return i.objectName === "set-idleTimeoutS" }), function(i) { return i.nudge !== undefined })
        check(sl !== null, "the hung-turn slider is there")
        // Max is given the very value the key is heading for: it must not
        // pass for atlas's own.
        overlay.setAgentField("max", "idleTimeoutS", 120)
        if (sl) sl.nudge(3)
        clickItem(roster("max"), "max's card")
      },
      function() {
        check((agent("atlas") || {}).idleTimeoutS === 120, "the slider's change was saved on atlas (" + (agent("atlas") || {}).idleTimeoutS + ")")
        check((agent("max") || {}).idleTimeoutS === 120, "and max kept its own")
        overlay.put("voiceAgents", overlay.voiceAgents.map(function(a) {
          var c = JSON.parse(JSON.stringify(a))
          if (c.id === "max") delete c.idleTimeoutS
          return c
        }))
        overlay.goTo("agents", "atlas", "setup")
      },
      function() {
        clickIn(cardIn(tabsOf("atlas"), "Voice"), "Its own", "atlas speed: its own")
      },
      function() {
        var sl = find(rowOrSlider("Its own speed"), function(i) { return i.nudge !== undefined })
        check(sl !== null, "atlas's speed slider is there")
        if (sl) { sl.nudge(-4); sl.dropKeys(); sl.nudge(2) }
        clickItem(roster("max"), "max's card")
      },
      function() {
        check(Number((agent("atlas") || {}).speed) === 120, "a speed moved by key was saved on atlas (" + (agent("atlas") || {}).speed + ")")
        check(Number((agent("max") || {}).speed) === 130, "and max kept its own (" + (agent("max") || {}).speed + ")")
        // Two entries with one id: the one picked is the one written.
        var l = JSON.parse(JSON.stringify(overlay.voiceAgents))
        l.push({ id: "max", name: "maxine", label: "Second Max", agent: "claude" })
        overlay.put("voiceAgents", l)
      },
      function() {
        clickItem(findLast("roster-max"), "the second max's card")
      },
      function() {
        var f = field(cardIn(tabsOf("max"), "Identity"), "Name")
        check(f && f.text === "Second Max", "Setup is the second one's (" + (f ? f.text : "none") + ")")
        overlay.goTo("agents", "max", "setup")
      },
      function() {
        var f = field(cardIn(tabsOf("max"), "Identity"), "Name")
        check(f && f.text === "Max", "a link to the id opens the first, Setup too (" + (f ? f.text : "none") + ")")
        clickItem(findLast("roster-max"), "the second max again")
      },
      function() {
        overlay.goTo("agents", "", "tools")
      },
      function() {
        var tools = find(content(), function(i) { return i.objectName === "toolsTab" })
        check(tools && !tools.enabled, "Tools & skills is read only for an entry not in use")
        overlay.goTo("agents", "", "advanced")
      },
      function() {
        var sl = find(find(content(), function(i) { return i.objectName === "set-idleTimeoutS" }), function(i) { return i.nudge !== undefined })
        if (sl) sl.nudge(1)
      },
      function() {
        var l = overlay.voiceAgents, last = l[l.length - 1]
        check(last.idleTimeoutS === 100 && (agent("max") || {}).idleTimeoutS === undefined,
              "its launch setting is written on it alone (" + last.idleTimeoutS + ")")
        overlay.put("voiceAgents", JSON.parse(JSON.stringify(l.slice(0, -1))))
      },
      function() {
        // The three settings that moved to the Crew map.
        overlay.goTo("crew", "sora")
      },
      function() {
        var c = find(content(), function(i) { return i.objectName === "agent-collab" })
        check(c !== null, "the Crew map's panel has sora's three settings")
        clickIn(c, "Quietly", "sora collaboration: quietly")
      },
      function() {
        check((agent("sora") || {}).collaboration === "allow", "saved on sora (" + (agent("sora") || {}).collaboration + ")")
        overlay.goTo("crew", "main")
      },
      function() {
        clickIn(find(content(), function(i) { return i.objectName === "agent-collab" }), "Quietly", "main collaboration: quietly")
      },
      function() {
        check(overlay.setting("mainCollaboration", "") === "allow", "and the main agent's own key (" + overlay.setting("mainCollaboration", "") + ")")
        overlay.goTo("agents", "hazel", "tools")
      },
      function() {
        clickIn(content(), "Tools for every agent: Communal → Tools ›", "the link to every agent's tools")
      },
      function() {
        check(overlay.page === "communal" && overlay.communalTab === "tools", "it opens Communal → Tools")
        // Nobody but sora and nova was touched; sora lost nothing.
        for (var id in overlay.before) {
          if (id === "sora" || id === "atlas") continue     // changed above
          check(JSON.stringify(agent(id)) === overlay.before[id], id + "'s entry is byte for byte as it was")
        }
        var was = JSON.parse(overlay.before["sora"] || "{}"), now = agent("sora") || {}
        var lost = Object.keys(was).filter(function(k) { return !(k in now) })
        check(lost.length === 0, "sora kept every field (" + (lost.join(", ") || "none lost") + ")")
        check(JSON.stringify(now.futureField) === JSON.stringify(was.futureField), "including a field this build does not know")
        overlay.goTo("listening", "")
      },
      function() { clickIn(content(), "Agents → Setup ›", "Listening → Agents") },
      function() {
        check(overlay.page === "agents" && roster("main").chosen, "the link opens the main agent")
        overlay.goTo("agents", "sora", "setup")
      },
      // The confirm in front of Trust everything, and boxes half typed when
      // another agent is picked.
      function() {
        held = JSON.stringify(overlay.voiceAgents)
        clickIn(cardIn(tabsOf("sora"), "Permission"), "Trust everything", "sora: trust everything")
      },
      function() {
        check(setupTab().trustPending === true, "the confirm is up")
        check(JSON.stringify(overlay.voiceAgents) === held, "and nothing is saved yet")
        clickItem(roster("max"), "max's card")
      },
      function() {
        check(setupTab().trustPending === false, "max's Setup has no confirm waiting")
        check(JSON.stringify(overlay.voiceAgents) === held, "and nothing was saved by switching")
        clickItem(roster("sora"), "sora's card")
      },
      function() {
        check(setupTab().trustPending === false, "nor has sora's, back again")
        clickIn(cardIn(tabsOf("sora"), "Permission"), "Trust everything", "sora: trust everything again")
      },
      function() { clickIn(cardIn(tabsOf("sora"), "Permission"), "Cancel", "cancel") },
      function() {
        check(setupTab().trustPending === false && JSON.stringify(overlay.voiceAgents) === held, "Cancel saves nothing")
        clickIn(cardIn(tabsOf("sora"), "Permission"), "Trust everything", "sora: trust everything, a third time")
      },
      function() { clickIn(cardIn(tabsOf("sora"), "Permission"), "Trust it", "trust it") },
      function() {
        check((agent("sora") || {}).level === "trusted", "Trust it saves it on sora (" + (agent("sora") || {}).level + ")")
        check((agent("max") || {}).level === "ask", "and not on max")
        var f = field(cardIn(tabsOf("sora"), "Permission"), "Project folder")
        check(f !== null, "her folder box is found")
        if (f) { f.forceActiveFocus(); f.text = "~/Projects/typed" }
        held = JSON.stringify(agent("max"))
        clickItem(roster("max"), "max's card")
      },
      function() {
        check((agent("sora") || {}).projectDir === "~/Projects/typed", "a half-typed folder lands on sora")
        check(JSON.stringify(agent("max")) === held, "and max is untouched")
        clickItem(roster("echo-local"), "echo's card")
      },
      function() {
        var f = field(endpointOf(tabsOf("echo-local")), "Address")
        check(f !== null, "echo's address box is found")
        if (f) { f.forceActiveFocus(); f.text = "localhost:4321" }
        held = JSON.stringify(agent("sora"))
        clickItem(roster("sora"), "sora's card")
      },
      function() {
        check((agent("echo-local") || {}).endpointUrl === "localhost:4321", "a half-typed address lands on echo (" + (agent("echo-local") || {}).endpointUrl + ")")
        check(JSON.stringify(agent("sora")) === held, "and sora is untouched")
        overlay.goTo("agents", "main", "setup")
      },
      function() {
        var f = field(cardIn(tabsOf("main"), "Identity"), "Wake phrase")
        held = overlay.setting("phrase", "")
        if (f) { f.forceActiveFocus(); f.text = "one two three four"; f.editingFinished() }
      },
      function() {
        var r = rowIn(cardIn(tabsOf("main"), "Identity"), "Wake phrase"), f = field(cardIn(tabsOf("main"), "Identity"), "Wake phrase")
        check(overlay.setting("phrase", "") === held && f && f.text === held, "a phrase that cannot be one is not saved")
        check(r && r.hint.indexOf("Not saved") >= 0, "and the row says so")
        console.warn("PREVIEW DONE " + overlay.passed + " passed, " + overlay.failed + " failed")
      }
    ]

    Timer {
      interval: 1500
      repeat: true
      running: true
      onTriggered: {
        if (!overlay.store.loaded || ++overlay.warm < 3 || overlay.store.busy) return
        if (overlay.step < overlay.steps.length) overlay.steps[overlay.step++]()
      }
    }
  }
}
