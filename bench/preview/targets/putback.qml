// An agent put back that no longer reads a note it did, from the real
// `agentvoice agents`, and what the page says of it. PASS/FAIL lines.
//
//   headless.sh --state bench/preview/states/agents.json --scratch-data \
//     --config bench/preview/configs/agents8.json --size 1100x900 --wait 45 \
//     --out "$MYTMP/back" putback
//
// It stops with the warning of the last Undo showing, for the screenshot.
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
      overlay.open('{"page":"agents","agent":"sora","tab":"setup"}')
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
      command: ["bash", "-c", "agentvoice agents migrate >/dev/null; agentvoice agents create sora >/dev/null; echo '\"one\"' | agentvoice agents notes communal write plan --line --readers sora"]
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
        if (overlay.at > 19) { console.warn("PREVIEW DONE"); stop() }
      }
    }
    function place(id) { for (var i = 0; i < voiceAgents.length; i++) if (agentId(voiceAgents[i]) === id) return i; return -1 }
    function run(line) { other.command = ["bash", "-c", line]; other.running = true }
    function said() { return folders.warning.indexOf("sora does not read these notes again") === 0 && folders.warning.indexOf("plan") > 0 }
    function shown() { return part("folderWarning") }
    function step(n) {
      if (n === 1) folders.remove(place("sora"))
      else if (n === 3) {
        check(place("sora") < 0 && folders.trashed !== null, "Sora is removed " + folders.note)
        run("echo '\"two\"' | agentvoice agents notes communal write plan --base 1 --line 2>&1")
      } else if (n === 4) folders.undo()
      else if (n === 6) {
        check(place("sora") >= 0 && said() && folders.note === "", "Undo: the engine's words are kept: " + folders.warning + folders.note)
        check(shown() !== null && shown().words === folders.warning, "and shown")
        folders.exportFolder("sora")
        goTo("listening", "")
      } else if (n === 8) {
        goTo("agents", "hazel", "personality")
      } else if (n === 9) {
        check(shown() !== null, "still there after another operation, another page and another agent")
        var ok = part("noticeSeen")
        check(String(ok.accessibleName).indexOf("sora does not read") > 0, "the button says it to a screen reader")
        ok.forceActiveFocus()
        key(Qt.Key_Space)
      } else if (n === 10) {
        check(shown() === null && folders.warning === "", "Got it, by the keyboard, puts it away")
        check(focused() && focused().visible && focused().objectName !== "noticeSeen", "and the keyboard is on something in sight")
        // Changed while it is being removed: its folder comes back.
        folders.remove(place("hazel"))
        outside('.voiceAgents |= map(if .id == "hazel" then .label = "Hazel Two" else . end)')
      } else if (n === 13) {
        check(agent("hazel").label === "Hazel Two" && folders.hasFolder("hazel"), "an agent changed during its removal keeps its folder: " + folders.note)
        check(folders.note.indexOf("failed too") < 0, "and nothing failed")
        folders.warning = ""
        // Given the note again, reset, the note changed, and the reset undone.
        run("agentvoice notes readers communal plan add sora --confirm 2>&1")
      } else if (n === 14) {
        console.warn("PREVIEW NOTE " + other.said)
        folders.resetAgent(place("sora"))
      } else if (n === 16) {
        check(folders.resetDone !== null, "Sora is reset " + folders.note)
        run("echo '\"three\"' | agentvoice agents notes communal write plan --base 2 --line 2>&1")
      } else if (n === 17) folders.undoReset()
      else if (n === 19) check(said() && shown() !== null, "Undo of a reset says it too: " + folders.warning + folders.note)
    }
  }
}
