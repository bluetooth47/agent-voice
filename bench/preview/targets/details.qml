// The Agents page's tabs and Communal (merged plan, Phase 12), driven end
// to end through the real `agentvoice agents` command:
//
//   preview.sh --live-config --wait 100 --out /tmp/d details
//   grep PREVIEW /tmp/d.log; cat /tmp/d.writes
//
// Saves each of an agent's three files and both communal files, and checks
// the "What this agent is told" preview picks each one up; makes a save
// conflict and keeps "mine"; edits a file by hand and reverts it from the
// notice; forces a save the CLI refuses and checks the typed text stays and
// the reason shows; walks the tabs by synthetic click,
// saves on leaving the box, exports, removes an agent from Advanced and undoes it,
// restores one from the trash list, and trashes and restores a folder no
// agent uses. preview.sh points `agentvoice agents` at a scratch data folder
// (PREVIEW_DATA) and shell.json at a scratch copy, so nothing real is
// touched. Every check is a PREVIEW PASS or FAIL line in the log.
import QtQuick
import QtTest
import Quickshell
import Quickshell.Io
import "plugin"

ShellRoot {
  Backdrop { }

  Settings {
    id: overlay
    Component.onCompleted: {
      seed.running = true
      overlay.open('{"page":"agentdetails","agent":"main"}')
    }

    TestEvent { id: input }

    readonly property string scratch: Quickshell.env("PREVIEW_DATA")

    property int passed: 0
    property int failed: 0
    function check(ok, what) {
      if (ok) passed++; else failed++
      console.warn("PREVIEW " + (ok ? "PASS " : "FAIL ") + what)
    }
    function find(item, test) {
      if (!item) return null
      if (item.visible !== false && test(item)) return item
      var kids = item.children || []
      for (var i = 0; i < kids.length; i++) {
        var hit = find(kids[i], test)
        if (hit) return hit
      }
      return null
    }
    function content() { return overlay.pageScroll ? overlay.pageScroll.contentItem : null }
    // What the page is on, with what the Personality tab holds.
    function details() {
      var pg = overlay.pageItem
      if (!pg || pg.pickTab === undefined) return null
      var words = find(content(), function(i) { return i.previewParts !== undefined }) || ({ previewParts: [] })
      return { target: pg.target, tab: pg.all ? "all" : pg.tab, tabs: pg.tabs, pickTab: pg.pickTab,
               previewParts: words.previewParts, chipStates: words.chipStates, tryNote: words.tryNote }
    }
    // The roster: the chosen card, and every card's agent in order.
    function tabs() {
      var out = { current: "", agents: [] }
      for (var i = -1; i < overlay.voiceAgents.length; i++) {
        var id = i < 0 ? "main" : overlay.agentId(overlay.voiceAgents[i])
        var c = card(id)
        if (!c) continue
        out.agents.push({ id: id })
        if (c.chosen) out.current = id
      }
      return out
    }
    function card(id) { return find(content(), function(i) { return i.objectName === "roster-" + id }) }
    function clickTab(label) {
      click(find(content(), function(i) { return i.modelData !== undefined && i.chosen !== undefined && i.modelData.label === label }), label + " tab")
    }
    function editor(file) { return find(content(), function(i) { return i.file === file && i.saved !== undefined }) }
    function button(label) { return find(content(), function(i) { return i.text === label && i.clicked !== undefined }) }
    function click(item, label) {
      if (!item) { check(false, "found " + label); return }
      var flick = overlay.pageScroll
      if (flick && content()) {
        var y = item.mapToItem(content(), 0, 0).y
        flick.contentY = Math.max(0, Math.min(y - 120, flick.contentHeight - flick.height))
      }
      input.mouseClick(item, item.width / 2, item.height / 2, Qt.LeftButton, Qt.NoModifier, -1)
    }
    function told(text) {
      var p = details()
      if (!p) return ""
      for (var i = 0; i < p.previewParts.length; i++)
        if (String(p.previewParts[i].text).indexOf(text) >= 0) return p.previewParts[i].from
      return ""
    }
    function indexOf(id) {
      for (var i = 0; i < overlay.voiceAgents.length; i++)
        if (overlay.agentId(overlay.voiceAgents[i]) === id) return i
      return -1
    }
    function sh(script) {
      shell.command = ["bash", "-c", script, "preview", overlay.scratch]
      shell.running = true
    }

    // The folders, made from the scratch shell.json, as the daemon makes them.
    Process {
      id: seed
      command: ["agentvoice", "agents", "migrate"]
      onRunningChanged: if (!running) overlay.folders.refresh()
    }
    Process { id: shell }

    property int step: 0
    property int warm: 0
    property string made: ""
    property string trashName: ""

    Timer {
      interval: 2000
      repeat: true
      running: true
      onTriggered: {
        if (!overlay.store.loaded || seed.running || ++overlay.warm < 3) return
        overlay.step++
        var p = overlay.details()
        var e
        switch (overlay.step) {
        case 1:
          overlay.check(p !== null && p.target === "main", "the Agents page is open on the main agent")
          e = overlay.editor("role.md")
          overlay.check(e && e.loaded && e.exists, "its role is read from the migrated folder")
          if (e) e.save("Synthetic role: quick lookups.")
          break
        case 2:
          e = overlay.editor("role.md")
          overlay.check(e && e.saved === "Synthetic role: quick lookups." && e.status === "Saved · applies on the next turn",
                        "the role saved and says it applies on the next turn (" + (e ? e.status : "") + ")")
          overlay.editor("personality.md").save("Synthetic personality: dry and brief.")
          break
        case 3:
          overlay.check(overlay.told("Synthetic personality") === "From " + overlay.mainLabel + "'s personality",
                        "the preview shows the personality, labelled by its source (" + overlay.told("Synthetic personality") + ")")
          overlay.check(overlay.told("Synthetic role") === "", "its own role is not in what it is told")
          // Typed into the box, then saved by moving focus away, as a click
          // elsewhere does. (Ctrl+S and the keyboard walk need keyboard
          // focus, which a preview never takes: they are checked in the
          // real shell.)
          e = overlay.editor("instructions.md")
          var area = overlay.find(e, function(i) { return i.placeholderText !== undefined && i.textFormat !== undefined })
          overlay.check(area !== null, "the instructions box is found")
          if (area) {
            area.forceActiveFocus()
            area.text = "Synthetic instruction, saved on leaving the box."
            overlay.check(e.status.indexOf("Unsaved") === 0, "typing shows Unsaved (" + e.status + ")")
            overlay.pageScroll.forceActiveFocus()
          }
          break
        case 4:
          e = overlay.editor("instructions.md")
          overlay.check(e && e.saved === "Synthetic instruction, saved on leaving the box.", "leaving the box saved the instructions (" + (e ? e.status : "") + ")")
          overlay.check(overlay.told("saved on leaving the box") === "From " + overlay.mainLabel + "'s instructions", "the preview shows them")
          // Typing in the personality while someone else saves it: an idle
          // editor would just reload, so the edit must be under way.
          var parea = overlay.find(overlay.editor("personality.md"), function(i) { return i.placeholderText !== undefined && i.textFormat !== undefined })
          parea.forceActiveFocus()
          parea.text = "Mine, typed before the other save landed."
          overlay.sh('printf %s "\\"Written elsewhere.\\"" | agentvoice agents write main personality.md --line')
          break
        case 5:
          overlay.folders.refresh()
          // Leaving the box saves it, on the stamp read before the other save.
          Qt.callLater(function() { overlay.pageScroll.forceActiveFocus() })
          break
        case 6:
          e = overlay.editor("personality.md")
          overlay.check(e && e.conflictStamp !== "" && e.holding, "a stale save is refused, not applied (" + (e ? e.note : "") + ")")
          overlay.click(overlay.button("Keep mine"), "Keep mine")
          break
        case 7:
          e = overlay.editor("personality.md")
          overlay.check(e && e.saved === "Mine, typed before the other save landed." && !e.holding, "Keep mine replaced the other version")
          // A hand edit of the role, outside Settings.
          overlay.sh('printf "Edited by hand." > "$1/agents/main/role.md"')
          break
        case 8:
          overlay.folders.refresh()
          break
        case 9:
          e = overlay.editor("role.md")
          overlay.check(e && e.saved === "Edited by hand." && e.changedOutside, "a hand edit shows, with the outside-change notice")
          overlay.click(overlay.button("Revert"), "Revert")
          break
        case 10:
          e = overlay.editor("role.md")
          overlay.check(e && e.saved === "Synthetic role: quick lookups." && !e.changedOutside, "Revert put the saved version back")
          // A save the CLI refuses: the file has become a symlink.
          overlay.sh('rm "$1/agents/main/role.md" && ln -s /etc/hostname "$1/agents/main/role.md"')
          break
        case 11:
          overlay.editor("role.md").save("Typed, and refused.")
          break
        case 12:
          e = overlay.editor("role.md")
          overlay.check(e && e.holding && e.unsaved === "Typed, and refused." && e.note.indexOf("Not saved:") === 0,
                        "a refused save keeps the text and says why (" + (e ? e.note : "") + ")")
          overlay.sh('rm "$1/agents/main/role.md"')
          break
        case 13:
          overlay.editor("role.md").showTheirs()
          overlay.goTo("communal", "")
          break
        case 14:
          e = overlay.editor("rules.md")
          overlay.check(e && e.loaded, "Communal shows its rules")
          if (e) e.save("Synthetic rule: never shout.")
          overlay.editor("defaults.md").save("Synthetic default: metric units.")
          break
        case 15:
          overlay.check(overlay.editor("rules.md").saved === "Synthetic rule: never shout." &&
                        overlay.editor("defaults.md").saved === "Synthetic default: metric units.", "both communal files saved")
          overlay.goTo("agents", "")
          break
        case 16:
          overlay.check(p && p.target === "main", "the page remembered the agent")
          overlay.check(overlay.told("never shout") === "From Communal · rules", "the rules reach the preview")
          overlay.check(overlay.told("metric units") === "From Communal · defaults", "and the defaults")
          overlay.clickTab("Tools & skills")
          break
        case 17:
          overlay.check(p.tab === "tools" && overlay.find(overlay.content(), function(i) { return i.text === "Desktop tools" }) !== null,
                        "a click opens Tools & skills")
          overlay.check(p.tabs.every(function(t) { return t.id !== "chats" }), "an agent has no Chats tab (its chats are the Chats page's filter)")
          break
        case 18:
          overlay.clickTab("Advanced")
          break
        case 19:
          overlay.check(p.tab === "advanced", "and Advanced")
          overlay.click(overlay.button("Export"), "Export")
          break
        case 20:
          overlay.check(overlay.folders.done.indexOf("Copied to ") === 0, "Export copied the folder (" + overlay.folders.done + ")")
          overlay.goTo("agents", "")
          break
        case 21:
          var ap = overlay.find(overlay.content(), function(i) { return i.addAgent !== undefined })
          overlay.made = ""
          if (ap) ap.addAgent()
          break
        case 22:
          overlay.made = overlay.agentId(overlay.voiceAgents[overlay.voiceAgents.length - 1] || {})
          overlay.check(overlay.made !== "" && overlay.folders.note === "", "an agent was added to remove (" + overlay.made + ")")
          overlay.goTo("agentdetails", overlay.made)
          break
        case 23:
          overlay.check(p && p.target === overlay.made && p.tab === "personality", "an old Agent details link opens its Personality tab")
          e = overlay.editor("instructions.md")
          overlay.check(e && e.target === overlay.made && e.loaded, "its editors read its own folder")
          // The roster is keyed by id.
          var tb = overlay.tabs()
          overlay.check(tb && tb.current === overlay.made, "its card is the chosen one (" + (tb ? tb.current : "none") + ")")
          p.pickTab("advanced")
          break
        case 24:
          // A DangerButton since M1: armed, then confirmed (the clicks
          // themselves are driven by the confirms target).
          overlay.danger("Remove", "Remove, armed and confirmed")
          break
        case 25:
          overlay.check(overlay.indexOf(overlay.made) < 0 && overlay.folders.trashed !== null, "Remove took it off the list, into the trash")
          overlay.check(p.target === "main", "and the page fell back to the main agent")
          var tb2 = overlay.tabs()
          overlay.check(tb2 && tb2.current === "main" && tb2.agents.every(function(a) { return a.id !== overlay.made }),
                        "and so did the roster, without its card (" + (tb2 ? tb2.current : "none") + ")")
          overlay.click(overlay.button("Undo"), "Undo")
          break
        case 26:
          overlay.check(overlay.indexOf(overlay.made) >= 0 && overlay.folders.trashed === null, "Undo put it back")
          overlay.folders.remove(overlay.indexOf(overlay.made))
          break
        case 27:
          overlay.goTo("agents", "", "all")       // where the trash and stray folders are
          overlay.trashName = overlay.folders.trashed ? overlay.folders.trashed.name : ""
          overlay.check(overlay.trashName !== "", "removed again")
          break
        case 28:
          overlay.check(overlay.folders.trash.length > 0 && overlay.folders.trash[0].name === overlay.trashName, "the trash list shows it")
          overlay.click(overlay.find(overlay.content(), function(i) { return i.text === "Restore" && i.clicked !== undefined }), "Restore")
          break
        case 29:
          overlay.check(overlay.indexOf(overlay.made) >= 0, "Restore from the trash list put it back")
          overlay.sh('agentvoice agents create stray-preview')
          break
        case 30:
          overlay.folders.refresh()
          break
        case 31:
          overlay.check(overlay.folders.orphans.indexOf("stray-preview") >= 0, "a folder no agent uses is listed")
          var before = overlay.voiceAgents.length
          overlay.danger("Move to trash", "Move to trash, armed and confirmed")
          overlay.made = String(before)
          break
        case 32:
          overlay.check(overlay.folders.orphans.indexOf("stray-preview") < 0 &&
                        overlay.folders.trash.length > 0 && overlay.folders.trash[0].orphan === true,
                        "it went to the trash, marked as having no agent")
          overlay.folders.restore(overlay.folders.trash[0].name)
          break
        case 33:
          overlay.check(overlay.folders.done.indexOf("Put the folder stray-preview back") === 0 &&
                        String(overlay.voiceAgents.length) === overlay.made,
                        "restoring it brings the folder back and adds no agent (" + overlay.folders.done + ")")
          overlay.goTo("agentdetails", "main")
          break
        case 34:
          // A second save while the first is still writing is saved next.
          e = overlay.editor("role.md")
          e.save("Queued, first.")
          e.save("Queued, second.")
          break
        case 35:
          e = overlay.editor("role.md")
          overlay.check(e && e.saved === "Queued, second." && !e.holding,
                        "a save made during another is saved after it (" + (e ? e.saved : "") + ")")
          // Typing for one agent, then picking another before leaving the box.
          e = overlay.editor("personality.md")
          var area2 = overlay.find(e, function(i) { return i.placeholderText !== undefined && i.textFormat !== undefined })
          area2.forceActiveFocus()
          area2.text = "Typed for the main agent, then the agent changed."
          overlay.goTo("agentdetails", overlay.agentId(overlay.voiceAgents[overlay.voiceAgents.length - 1] || {}))
          break
        case 36:
          e = overlay.editor("personality.md")
          var area3 = overlay.find(e, function(i) { return i.placeholderText !== undefined && i.textFormat !== undefined })
          overlay.check(e && e.target !== "main" && area3.text.indexOf("Typed for the main agent") < 0,
                        "the other agent's editor does not show the main agent's typing")
          overlay.pageScroll.forceActiveFocus()
          overlay.goTo("agentdetails", "main")
          break
        case 37:
          e = overlay.editor("personality.md")
          overlay.check(e && e.saved === "Typed for the main agent, then the agent changed." && overlay.folders.note === "",
                        "and that typing was saved under the main agent (" + (e ? e.saved : "") + overlay.folders.note + ")")
          // --- M6: tabs, starters, trait chips, meters, Try it -------------
          // The agent removed and restored above: its files are still the
          // templates, so every box reads empty.
          overlay.made = overlay.agentId(overlay.voiceAgents[overlay.voiceAgents.length - 1] || {})
          tb = overlay.tabs()
          overlay.check(tb && tb.agents.length >= 2 && tb.agents[0].id === "main", "the roster has the main agent first (" +
                        (tb ? tb.agents.map(function(a) { return a.id }).join(",") : "none") + ")")
          overlay.click(overlay.card(overlay.made), "the restored agent's card")
          break
        case 38:
          overlay.check(p.target === overlay.made, "a click on a card opens that agent (" + p.target + ")")
          // Renamed: same id, new label.
          var list = JSON.parse(JSON.stringify(overlay.voiceAgents))
          list[overlay.indexOf(overlay.made)].label = "Renamed In Preview"
          overlay.put("voiceAgents", list)
          break
        case 39:
          tb = overlay.tabs()
          overlay.check(p.target === overlay.made && tb.current === overlay.made &&
                        overlay.card(overlay.made).name === "Renamed In Preview",
                        "a rename keeps the selection and relabels the card")
          e = overlay.editor("role.md")
          var st = overlay.find(overlay.content(), function(i) { return i.starters !== undefined && i.picked !== undefined })
          overlay.check(e && e.loaded && e.current === "" && st !== null && st.starters.length >= 3,
                        "an empty role offers starters (" + (st ? st.starters.length : 0) + ")")
          overlay.click(overlay.find(st, function(i) { return i.text === "Quick answers" && i.clicked !== undefined }), "a starter")
          break
        case 40:
          e = overlay.editor("role.md")
          overlay.check(e && e.saved.indexOf("Quick answers and lookups") === 0 && !e.holding,
                        "the starter filled the box and was saved (" + (e ? e.saved.slice(0, 30) : "") + ")")
          var first = overlay.find(overlay.content(), function(i) { return i.starters !== undefined && i.picked !== undefined })
          overlay.check(!first || first.starters.every(function(x) { return x.label !== "Quick answers" }),
                        "and the role's starters went away")
          overlay.click(overlay.button("Warm"), "the Warm chip")
          break
        case 41:
          e = overlay.editor("personality.md")
          overlay.check(e && e.saved === "Traits: warm." && !e.holding, "Warm wrote the managed line (" + (e ? JSON.stringify(e.saved) : "") + ")")
          overlay.check(p.chipStates("tone").warm === "on", "and reads back as on")
          var parea2 = overlay.find(e, function(i) { return i.placeholderText !== undefined && i.textFormat !== undefined })
          parea2.forceActiveFocus()
          parea2.text = "Traits: warm.\n\nFree words, typed by hand.\nTraits: not this line."
          overlay.pageScroll.forceActiveFocus()
          break
        case 42:
          overlay.click(overlay.button("Brief"), "the Brief chip")
          break
        case 43:
          e = overlay.editor("personality.md")
          overlay.check(e && e.saved === "Traits: warm, brief.\n\nFree words, typed by hand.\nTraits: not this line.",
                        "Brief changed only the line (" + (e ? JSON.stringify(e.saved) : "") + ")")
          overlay.click(overlay.button("Warm"), "Warm again, to clear it")
          break
        case 44:
          e = overlay.editor("personality.md")
          overlay.check(e && e.saved === "Traits: brief.\n\nFree words, typed by hand.\nTraits: not this line.",
                        "clearing Warm kept the rest (" + (e ? JSON.stringify(e.saved) : "") + ")")
          var meter = overlay.find(e, function(i) { return i.limit !== undefined && i.used !== undefined && i.ratio !== undefined })
          overlay.check(meter && meter.limit === 1500 && meter.used === e.sentChars(e.saved) && meter.used === e.saved.length,
                        "the meter counts what is told, the line included (" + (meter ? meter.used + "/" + meter.limit : "none") + ")")
          // Unsaved typing in the instructions: Try it sends the draft.
          var iarea = overlay.find(overlay.editor("instructions.md"), function(i) { return i.placeholderText !== undefined && i.textFormat !== undefined })
          iarea.text = "Draft instruction, not saved yet."
          overlay.click(overlay.button("▶ Try it"), "Try it")
          break
        case 45:
          var refusing = Quickshell.env("PREVIEW_TRY") === "refuse"
          overlay.check(p.tryNote === (refusing ? "Not tried: another agent is answering; try again when it has finished"
                                                : "Said: “Hello from the preview: nothing was run.”"),
                        "Try it shows what came back (" + p.tryNote + ")")
          var tbtn = overlay.find(overlay.content(), function(i) { return i.text === "▶ Try it" && i.clicked !== undefined })
          overlay.check(tbtn && !tbtn.enabled, "and waits ten seconds before another")
          tryLog.running = true
          break
        case 46:
          var d = null
          try { d = JSON.parse(overlay.tryDraft) } catch (err) { }
          overlay.check(d && d.personality === "Traits: brief.\n\nFree words, typed by hand.\nTraits: not this line." &&
                        d.instructions === "Draft instruction, not saved yet.",
                        "the draft went on stdin, unsaved typing included (" + overlay.tryDraft.slice(0, 80) + ")")
          overlay.check(overlay.tryArgs.indexOf("agentvoice try " + overlay.made) >= 0 &&
                        overlay.tryArgs.indexOf("Draft instruction") < 0,
                        "argv named only the agent (" + overlay.tryArgs.trim() + ")")
          console.warn("PREVIEW DONE " + overlay.passed + " passed, " + overlay.failed + " failed")
          break
        }
      }
    }
    function danger(label, what) {
      var b = find(content(), function(i) { return i.text === label && i.arm !== undefined && i.confirm !== undefined })
      check(b !== null, "found " + what)
      if (b) { b.arm(); b.confirm() }
    }
    function labelOf(id) {
      var i = indexOf(id)
      return i >= 0 ? overlay.agentLabel(overlay.voiceAgents[i]) : ""
    }
    property string tryDraft: ""
    property string tryArgs: ""
    Process {
      id: tryLog
      command: ["bash", "-c", "tail -n 1 \"${1%.writes}.try\"; echo ---; grep '^agentvoice try' \"$1\" || true",
                "try", Quickshell.env("PREVIEW_WRITES")]
      stdout: StdioCollector {
        onStreamFinished: {
          var parts = String(text).split("\n---\n")
          overlay.tryDraft = parts[0] || ""
          overlay.tryArgs = parts[1] || ""
        }
      }
    }
    function s_saveText() {
      var want = overlay.saveChats ? "No saved chats with" : "Saving chats is off"
      return overlay.find(overlay.content(), function(i) { return typeof i.text === "string" && i.text.indexOf(want) === 0 }) !== null
          || (overlay.saveChats && overlay.find(overlay.content(), function(i) { return i.openChat !== undefined }) !== null)
    }
  }
}
