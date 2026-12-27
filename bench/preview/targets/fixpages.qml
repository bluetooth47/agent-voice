// What the last correctness review of the Agents page found on its pages, each
// done again with real clicks and keys. PASS/FAIL lines.
//
//   PREVIEW_WINDOW='{"version":1,"width":700,"height":600,"text":100}' \
//   headless.sh --state bench/preview/states/agents.json --scratch-data \
//     --config bench/preview/configs/agents8.json --size 1100x900 --wait 105 \
//     --out "$MYTMP/fix" fixpages
//   grep PREVIEW "$MYTMP/fix.log"
//
// Changes "from outside" are written straight to the scratch shell.json, as
// another program would.
import QtQuick
import QtTest
import Quickshell
import Quickshell.Io
import qs.Commons
import "plugin"

ShellRoot {
  Backdrop { }

  Settings {
    id: overlay
    Component.onCompleted: {
      seed.running = true
      overlay.open('{"page":"agents","agent":"sora","tab":"tools"}')
    }
    TestEvent { id: input }
    property var keys: null
    function key(k) {
      if (!keys) keys = Qt.createQmlObject("import QtTest; TestEvent {}", pageScroll.contentItem)
      keys.keyClick(k, Qt.NoModifier, -1)
    }
    function check(ok, what) { console.warn("PREVIEW " + (ok ? "PASS " : "FAIL ") + what) }
    function seek(item, test) {
      if (!item || item.visible === false) return null
      if (test(item)) return item
      var kids = item.children || []
      for (var i = 0; i < kids.length; i++) {
        var hit = seek(kids[i], test)
        if (hit) return hit
      }
      return null
    }
    function part(name) { return seek(pageScroll.Window.contentItem, function(i) { return i.objectName === name }) }
    function words(within, text) {
      return seek(within, function(i) { return i.clicked !== undefined && i.text !== undefined && String(i.text).indexOf(text) === 0 })
    }
    function row(label) {
      return seek(pageScroll.contentItem, function(i) { return i.label !== undefined && i.hint !== undefined && String(i.label) === label })
    }
    function boxIn(within) { return seek(within, function(i) { return i.cursorRectangle !== undefined && i.readOnly !== true }) }
    function click(item, what) {
      if (!item) { check(false, "found " + what); return }
      var y = item.mapToItem(pageScroll.contentItem, 0, 0).y
      pageScroll.contentY = Math.max(0, Math.min(y - 120, pageScroll.contentHeight - pageScroll.height))
      input.mouseClick(item, item.width / 2, item.height / 2, Qt.LeftButton, Qt.NoModifier, -1)
    }
    function agent(id) { return voiceAgents.filter(function(a) { return agentId(a) === id })[0] || {} }
    function tools() { return seek(pageScroll.contentItem, function(i) { return i.askTool !== undefined }) }
    function github() { return ((tools().catalog || {}).detected || []).filter(function(r) { return r.id === "mcp:github" })[0] || {} }
    function asking() { return seek(pageScroll.contentItem, function(i) { return i.confirmText !== undefined && i.lines !== undefined }) }
    function focused() { return pageScroll.Window.activeFocusItem }
    function holder() {
      for (var i = focused(); i; i = i.parent) if (String(i.objectName).indexOf("roster-") === 0) return i.objectName
      return ""
    }
    // The scratch shell.json, with jq, by another program.
    function outside(filter) {
      other.command = ["bash", "-c", 'f="$XDG_CONFIG_HOME/omarchy/shell.json"; jq "$1" "$f" > "$f.o" && mv "$f.o" "$f"', "x",
                       '(.bar.layout[]?[]? | select(.id=="duaneoca.agentvoice")) |= (' + filter + ')']
      other.running = true
    }
    Process {
      id: other
      property string said: ""
      stdout: StdioCollector { onStreamFinished: other.said = String(text).trim() }
    }
    Process {
      id: seed
      command: ["bash", "-c", "agentvoice agents migrate >/dev/null"]
      onRunningChanged: if (!running) overlay.folders.refresh()
    }

    property int at: 0
    property int warm: 0
    property var kept: null
    Timer {
      interval: 1800; running: true; repeat: true
      onTriggered: {
        if (!overlay.store.loaded || seed.running || ++overlay.warm < 3) return
        overlay.at += 1
        try { overlay.step(overlay.at) }
        catch (e) { overlay.check(false, "step " + overlay.at + " " + e) }
        if (overlay.at > 48) { console.warn("PREVIEW DONE"); stop() }
      }
    }
    function step(n) {
      if (n === 1) {
        // --- 4: "As every agent (off)", after every agent was given it ---
        setAgentTool("sora", "mcp:github", "off")
      } else if (n === 2) {
        check(github().choice === "off" && github().shared === "off", "github is off for Sora and for every agent")
        outside('.sharedTools["mcp:github"] = "on:' + github().fp + '"')
      } else if (n === 4) {
        click(words(row("github · MCP server"), "As every agent"), "As every agent")
      } else if (n === 5) {
        check(agent("sora").tools["mcp:github"] === "off", "following every agent, who has it now, is not written before the answer")
        check(asking() !== null, "it asks first")
        if (asking()) click(words(asking(), "Cancel"), "Cancel")
        // --- 9: Runs on changed, the daemon still on the program before ---
        goTo("agents", "main", "setup")
        outside('.mainProgram = "codex" | .permissions = {"claude": "ask"}')
      } else if (n === 7) {
        check(vAgent === "claude", "the daemon still says Claude")
        click(words(part("agent-level"), "Trust everything"), "Trust everything")
      } else if (n === 8) {
        click(words(part("agent-level"), "Trust it"), "Trust it")
      } else if (n === 9) {
        var p = setting("permissions", {})
        check(p.claude === "ask" && p.codex === "trusted", "Trust it is saved for Codex and not for Claude: " + JSON.stringify(p))
        // --- 5: a switch scrolled out of sight ---
        overlay["windowWidth"] = 480; overlay["windowHeight"] = 520
        overlay["windowText"] = 150
      } else if (n === 10) {
        goTo("agents", "sora", "setup")
      } else if (n === 11) {
        var on = seek(part("roster-sora"), function(i) { return i.objectName === "agent-enabled" })
        on.forceActiveFocus()
        check(holder() === "roster-sora", "Sora's switch has the keyboard")
        key(Qt.Key_BracketRight)
      } else if (n === 12) {
        check(detailsAgent !== "sora", "] chose the next agent: " + detailsAgent)
        check(holder() === "roster-" + detailsAgent && focused().objectName !== "agent-enabled",
              "the keyboard is on the card in sight: " + holder() + " " + focused().objectName)
        key(Qt.Key_Space)
      } else if (n === 13) {
        check(agent("sora").enabled !== false, "Space did not switch Sora off")
        var sw = seek(part("roster-" + detailsAgent), function(i) { return i.objectName === "agent-enabled" })
        sw.forceActiveFocus()
        input.mouseWheel(sw, 4, 4, Qt.NoButton, Qt.NoModifier, 0, 120, -1)
        kept = holder()
      } else if (n === 14) {
        console.warn("PREVIEW NOTE after the wheel: " + kept + " -> " + holder() + " " + (focused() ? focused().objectName : ""))
        var r = part("roster"), c = part(holder())
        var b = c ? c.mapToItem(r, 0, 0, c.width, c.height) : null
        check(b !== null && b.x >= -1 && b.x + b.width <= r.width + 1, "after the wheel the keyboard is on a card in sight")
        // --- a tab left by a key ---
        overlay["windowText"] = 100; overlay["windowWidth"] = 900; overlay["windowHeight"] = 900
        goTo("agents", "sora", "setup")
      } else if (n === 15) {
        kept = seek(part("agent-listen"), function(i) { return i.flip !== undefined && i.checked !== undefined })
        kept.forceActiveFocus()
        key(Qt.Key_5)
      } else if (n === 16) {
        check(detailsTab === "advanced" && focused() !== kept && focused().visible, "the keyboard left the tab that was left")
        key(Qt.Key_Space)
        check(agent("sora").listen !== false, "and Space changed nothing out of sight")
        // --- drafts while the list is reordered from outside ---
        kept = boxIn(part("agentEnv"))
        kept.text = "HALF_TYPED"
        outside('.voiceAgents |= (.[1:2] + .[0:1] + .[2:])')
      } else if (n === 18) {
        check(agentId(voiceAgents[1]) === "sora", "Sora was moved")
        check(detailsAgent === "sora" && boxIn(part("agentEnv")).text === "HALF_TYPED", "a half-typed variable stays when its agent moves")
        goTo("agents", "sora", "setup")
      } else if (n === 19) {
        kept = boxIn(part("agent-label"))
        kept.text = "Half"
        outside('.voiceAgents |= (.[1:2] + .[0:1] + .[2:])')
      } else if (n === 21) {
        check(agentId(voiceAgents[0]) === "sora" && boxIn(part("agent-label")) === kept && kept.text === "Half", "so does what is typed on Setup")
        var wake = boxIn(part("agent-name"))
        wake.forceActiveFocus(); wake.text = ""
        key(Qt.Key_Return)
      } else if (n === 22) {
        check(agent("sora").name === "sora", "an empty wake phrase is not saved")
        // --- a note link no page used ---
        overlay.noteLink = { home: "communal", name: "x" }
        goTo("communal", "", "rules")
        check(overlay.noteLink !== null, "a note link lasts for the goTo() it was set for")
        goTo("agents", "main", "setup")
        check(overlay.noteLink === null, "and no longer")
        // --- the settings cannot be read ---
        other.command = ["bash", "-c", 'f="$XDG_CONFIG_HOME/omarchy/shell.json"; cp "$f" "$f.good"; echo "{ broken" > "$f"']
        other.running = true
      } else if (n === 24) {
        kept = voiceAgents.length
        check(kept > 1, "the agents stay on screen when the file cannot be read: " + kept)
        put("sharedTools", {})
      } else if (n === 25) {
        check(store.error.indexOf("cannot be read") > 0, "a map is not written over it: " + store.error)
        other.command = ["bash", "-c", 'f="$XDG_CONFIG_HOME/omarchy/shell.json"; mv "$f.good" "$f"']
        other.running = true
      } else if (n === 27) {
        check(store.unread === "" && setting("sharedTools", {})["mcp:github"] !== undefined, "read again once it can be")
      } else if (n === 28) {
        // --- remove all, after one was added behind the page ---
        env('for n in ONE_KEY TWO_KEY; do echo "\\"v\\"" | agentvoice agents env sora set $n --line; done')
      } else if (n === 30) {
        goTo("agents", "sora", "advanced")
      } else if (n === 32) {
        env('echo "\\"v\\"" | agentvoice agents env sora set THREE_KEY --line')
      } else if (n === 34) {
        click(words(part("agentEnv"), "⚠ Remove all"), "Remove all")
      } else if (n === 35) {
        kept = seek(part("agentEnv"), function(i) { return i.question !== undefined && String(i.question).indexOf("Remove all 2") === 0 })
        check(kept !== null, "it asks about the two on screen")
        if (kept) click(seek(kept, function(i) { return i.clicked !== undefined && String(i.text).indexOf("Remove all") >= 0 && i !== kept }), "Remove all, confirmed")
      } else if (n === 38) {
        env("agentvoice agents env sora list --json")
      } else if (n === 40) {
        check(other.said.indexOf("THREE_KEY") >= 0 && other.said.indexOf("ONE_KEY") < 0, "only those two went: " + other.said)
        // --- a question cancelled with the keyboard on its yes ---
        goTo("agents", "sora", "tools")
      } else if (n === 42) {
        click(words(row("github · MCP server"), "On"), "github → On")
      } else if (n === 43) {
        kept = words(asking(), "Turn on")
        kept.forceActiveFocus()
        key(Qt.Key_Escape)
      } else if (n === 44) {
        check(asking() === null, "Escape closes the question")
        key(Qt.Key_Space)
      } else if (n === 45) {
        check(agent("sora").tools["mcp:github"] === "off", "and Space afterwards answers nothing")
        // --- a switch scrolled off the top ---
        overlay["windowHeight"] = 500
        seek(part("roster-hazel"), function(i) { return i.objectName === "agent-enabled" }).forceActiveFocus()
      } else if (n === 46) {
        pageScroll.contentY = pageScroll.contentHeight - pageScroll.height
        key(Qt.Key_Space)
      } else if (n === 47) {
        check(agent("hazel").enabled !== false && pageScroll.contentY < 200, "Space on a switch scrolled away shows it first: " + pageScroll.contentY)
        key(Qt.Key_Space)
      } else if (n === 48) {
        check(agent("hazel").enabled === false, "and works it once it is seen")
      }
    }
    function env(script) { other.command = ["bash", "-c", script]; other.running = true }
  }
}
