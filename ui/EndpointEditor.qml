import QtQuick
import Quickshell.Io
import qs.Commons
import qs.Commons as Commons
import qs.Ui
import ".."
import "EndpointKey.js" as EndpointKey

// One OpenAI-compatible endpoint: address, model, key, timeout, turns
// remembered, and a connection test (plan 7b). Used by the main agent's card
// and by every extra agent whose program is "endpoint".
//
// It writes nothing itself. Every change is an `edited(key, value)` with
// one of the setting names below, and the page that owns the setting writes
// it -- the main card with s.put, an extra card into its voiceAgents entry --
// so each key is still changed on exactly one page.
//
//   EndpointEditor {
//     url: ...; model: ...; isAgent: ...; timeoutS: ...; historyTurns: ...
//     onEdited: function(key, value) { ... }   // endpointUrl, endpointModel,
//   }                                          // endpointIsAgent,
//                                              // endpointTimeoutS,
//                                              // endpointHistoryTurns
Column {
  id: ed

  property string url: ""
  property string model: ""
  property bool isAgent: false
  property int timeoutS: 0
  property int historyTurns: 8
  // Said under the address: what goes to it.
  property string addressNote: ""
  // Something that outlives this editor: a key being saved or cleared is run
  // from it, so choosing another agent does not stop the save half way.
  property var keeper: null

  property color foreground: Commons.Color.foreground
  property color urgent: Commons.Color.urgent
  property color dim: Qt.rgba(foreground.r, foreground.g, foreground.b, 0.6)
  property string fontFamily: Style.font.family

  signal edited(string key, var value)

  spacing: Style.space(10)

  // Shipped presets: only those a real turn has gone through (FINDINGS §14).
  // Kept in step with endpoints.PRESETS by test_endpoints.
  readonly property var presets: [
    { id: "ollama", label: "Ollama", url: "http://localhost:11434/v1" },
    { id: "openai", label: "OpenAI", url: "https://api.openai.com/v1" },
    { id: "groq", label: "Groq", url: "https://api.groq.com/openai/v1" },
    { id: "xai", label: "xAI", url: "https://api.x.ai/v1" }
  ]
  function presetFor(u) {
    for (var i = 0; i < presets.length; i++)
      if (presets[i].url === u) return presets[i].id
    return ""
  }

  // What the daemon will actually use, from endpoints.py's own clean_url,
  // so the page and the daemon cannot disagree about a pasted URL.
  property string cleaned: ""
  // Whether `clean` answered (exit 0: an address, 1: not one). Anything else
  // -- an older agentvoice with no `endpoint` command -- says nothing, rather
  // than calling a good address bad.
  property bool cleanKnown: false
  property var models: []
  property string modelsError: ""
  property string keyShown: ""
  // Why a key button did nothing, or what did not work.
  property string keyNote: ""
  // The host the draft in the key box was pasted for.
  property string draftHost: ""
  // The key save or clear under way (made by runKey), or null.
  property var keyRun: null
  property var result: null
  property bool customModel: false
  property string keyDraft: ""
  // Flipped to empty the key field once its key has been handed over.
  property int keyCleared: 0

  function hostOf(u) {
    return String(u).trim().replace(/^[a-z]+:\/\//i, "").split("/")[0].toLowerCase()
  }
  function saveKey() {
    if (url.trim() === "") { keyNote = "Type an address first: a key is saved for its host."; return }
    if (keyDraft.trim() === "") { keyNote = "Paste a key first."; return }
    if (!runKey("set", keyDraft.trim())) return
    keyDraft = ""
    keyCleared++
  }
  function clearKey_() { runKey("clear", "") }
  // The process belongs to `keeper` and is made by EndpointKey.js, which
  // says why. The key goes to it on stdin.
  function runKey(verb, key) {
    if (keyRun !== null && keyRun.running) { keyNote = "Still saving the last one."; return false }
    keyNote = ""
    keyRun = EndpointKey.run(keeper !== null ? keeper : ed, verb, url, key)
    return true
  }
  Connections {
    target: ed.keyRun
    function onFinished() {
      var verb = ed.keyRun.command[3]
      var host = ed.hostOf(ed.keyRun.command[4])
      // A failure is said even when the address has changed since.
      if (!ed.keyRun.ok) {
        ed.keyNote = verb === "set" ? "Not saved for " + host + ": that does not look like a key or an address, or the key file could not be written."
                                    : "Not cleared for " + host + ": the key file could not be written."
        return
      }
      if (host !== ed.hostOf(ed.url)) return
      // What is used now: after a clear, a key in the login keyring still is.
      ed.keyShown = ""
      ed.afterClear = verb === "clear"
      ed.showKey()
    }
    // A command that never started does not report an exit.
    function onRunningChanged() {
      if (ed.keyRun !== null && !ed.keyRun.running && !ed.keyRun.began)
        ed.keyNote = "Nothing changed: agentvoice could not be run."
    }
  }
  property bool afterClear: false

  function run(proc, args) {
    if (proc.running) return
    proc.forUrl = url
    proc.command = ["agentvoice", "endpoint"].concat(args)
    proc.running = true
  }
  function showKey() { if (url.trim() !== "") run(keyShowProc, ["key", "show", url]) }
  function refresh() {
    cleanKnown = false
    cleaned = ""
    keyShown = ""
    if (url.trim() === "") return
    run(cleanProc, ["clean", url])
    showKey()
  }
  onUrlChanged: {
    models = []; modelsError = ""; result = null; keyNote = ""; afterClear = false
    // A key pasted for one host is not saved for another.
    if (keyDraft !== "" && draftHost !== "" && hostOf(url) !== draftHost) {
      keyDraft = ""
      keyCleared++
      keyNote = "The address changed, so the key typed for the old one was dropped."
    }
    refresh()
  }
  Component.onCompleted: refresh()
  // A test's answer is about one model.
  onModelChanged: result = null

  // Each remembers the address it was asked about, and an answer for an old
  // one is dropped.
  Process {
    id: cleanProc
    property string forUrl: ""
    stdout: StdioCollector { onStreamFinished: if (cleanProc.forUrl === ed.url) ed.cleaned = String(text).trim() }
    onExited: function(exitCode, exitStatus) {
      if (cleanProc.forUrl === ed.url) ed.cleanKnown = exitCode === 0 || exitCode === 1
      else Qt.callLater(ed.refresh)
    }
  }
  Process {
    id: keyShowProc
    property string forUrl: ""
    stdout: StdioCollector {
      onStreamFinished: {
        if (keyShowProc.forUrl !== ed.url) return
        ed.keyShown = String(text).trim()
        if (ed.afterClear && ed.keyShown !== "")
          ed.keyNote = "A key from the login keyring is still used for this host; remove it there."
        ed.afterClear = false
      }
    }
    onExited: function(exitCode, exitStatus) { if (keyShowProc.forUrl !== ed.url) Qt.callLater(ed.showKey) }
  }
  Process {
    id: modelsProc
    property string forUrl: ""
    stdout: StdioCollector {
      onStreamFinished: {
        if (modelsProc.forUrl !== ed.url) return
        try {
          var d = JSON.parse(String(text))
          ed.models = d.models || []
          ed.modelsError = d.error || (ed.models.length ? "" : "it lists no models")
        } catch (e) { ed.models = []; ed.modelsError = "could not read the list" }
      }
    }
    property bool began: false
    onStarted: began = true
    // A command that never started reports no exit, only that it stopped.
    onRunningChanged: {
      if (running) began = false
      else if (!began) ed.modelsError = "agentvoice could not be run."
    }
    // Its answer was for the old address and is dropped: say so.
    onExited: function(exitCode, exitStatus) {
      if (modelsProc.forUrl !== ed.url) ed.modelsError = "The address changed while it was asking. Press List models again."
    }
  }
  Process {
    id: testProc
    property string forUrl: ""
    property string forModel: ""
    readonly property bool stale: forUrl !== ed.url || forModel !== ed.model
    property bool began: false
    onStarted: began = true
    onRunningChanged: {
      if (running) began = false
      else if (!began) ed.result = { ok: false, error: "agentvoice could not be run." }
    }
    onExited: function(exitCode, exitStatus) {
      if (testProc.stale) ed.result = { ok: false, error: "the address or model changed while testing. Press Test again." }
    }
    stdout: StdioCollector {
      onStreamFinished: {
        if (testProc.stale) return
        try { ed.result = JSON.parse(String(text)) }
        catch (e) { ed.result = { ok: false, error: "the test did not finish" } }
      }
    }
  }

  SettingRow {
    width: parent.width
    stacked: true
    label: "Preset"
    hint: "Fills in the address. Anything else that speaks the same dialect (LM Studio, llama.cpp, vLLM, OpenRouter, Hermes) works by typing its address."
    foreground: ed.foreground
    fontFamily: ed.fontFamily
    SegmentedChoice {
      width: parent.width
      wrap: true
      options: [{ value: "", label: "Custom" }].concat(ed.presets.map(function(p) {
        return { value: p.id, label: p.label } }))
      value: ed.presetFor(ed.cleaned || ed.url)
      foreground: ed.foreground
      fontFamily: ed.fontFamily
      onCommitted: function(v) {
        // "Custom" is an address typed by hand.
        if (v === "") { addressField.forceActiveFocus(); addressField.selectAll(); return }
        for (var i = 0; i < ed.presets.length; i++)
          if (ed.presets[i].id === v) ed.edited("endpointUrl", ed.presets[i].url)
      }
    }
  }

  SettingRow {
    objectName: "endpoint-url"
    width: parent.width
    stacked: true
    label: "Address"
    foreground: ed.foreground
    fontFamily: ed.fontFamily
    Column {
      spacing: Style.space(4)
      TextField {
        id: addressField
        width: parent.width
        Accessible.name: "Address"
        text: ed.url
        placeholderText: "localhost:11434, or https://api.example.com/v1"
        foreground: ed.foreground
        font.family: ed.fontFamily
        onEditingFinished: if (text.trim() !== ed.url) ed.edited("endpointUrl", text.trim())
      }
      Text {
        width: parent.width
        visible: ed.url.trim() !== "" && ed.cleanKnown
        wrapMode: Text.WrapAnywhere
        textFormat: Text.PlainText
        text: ed.cleaned !== "" ? "Will use " + ed.cleaned
                                : "That does not look like an address."
        color: ed.cleaned !== "" ? ed.dim : ed.urgent
        font.family: ed.fontFamily
        font.pixelSize: Style.font.caption
      }
      Text {
        width: parent.width
        visible: ed.addressNote !== ""
        wrapMode: Text.Wrap
        textFormat: Text.PlainText
        text: ed.addressNote
        color: ed.dim
        font.family: ed.fontFamily
        font.pixelSize: Style.font.caption
      }
    }
  }

  SettingRow {
    objectName: "endpoint-model"
    width: parent.width
    stacked: true
    label: "Model"
    foreground: ed.foreground
    fontFamily: ed.fontFamily
    Column {
      spacing: Style.space(6)
      Row {
        width: parent.width
        spacing: Style.space(8)
        Dropdown {
          width: parent.width - listButton.width - parent.spacing
          visible: ed.models.length > 0
          showLabel: false
          fontFamily: ed.fontFamily
          foreground: ed.foreground
          options: {
            var out = []
            var known = ed.model === ""
            for (var i = 0; i < ed.models.length; i++) {
              out.push({ label: ed.models[i], value: ed.models[i] })
              if (ed.models[i] === ed.model) known = true
            }
            if (!known) out.push({ label: ed.model + "  (typed)", value: ed.model })
            out.push({ label: "Other…", value: "__other__" })
            return out
          }
          value: ed.customModel ? "__other__" : ed.model
          onChanged: function(v) {
            if (v === "__other__") { ed.customModel = true; return }
            ed.customModel = false
            if (v !== ed.model) ed.edited("endpointModel", v)
          }
        }
        TextField {
          width: parent.width - listButton.width - parent.spacing
          visible: ed.models.length === 0
          Accessible.name: "Model"
          text: ed.model
          placeholderText: "model name, e.g. llama3.2"
          foreground: ed.foreground
          font.family: ed.fontFamily
          onEditingFinished: if (text.trim() !== ed.model) ed.edited("endpointModel", text.trim())
        }
        ActionButton {
          id: listButton
          text: modelsProc.running ? "Asking…" : "List models"
          bordered: true
          foreground: ed.foreground
          fontFamily: ed.fontFamily
          onClicked: {
            if (ed.url.trim() === "") ed.modelsError = "an address first"
            else ed.run(modelsProc, ["models", ed.url])
          }
        }
      }
      TextField {
        width: parent.width
        visible: ed.customModel && ed.models.length > 0
        text: ed.model
        placeholderText: "type a model name"
        Accessible.name: "Model name"
        foreground: ed.foreground
        font.family: ed.fontFamily
        onEditingFinished: if (text.trim() !== ed.model) ed.edited("endpointModel", text.trim())
      }
      Text {
        width: parent.width
        visible: ed.modelsError !== ""
        wrapMode: Text.WordWrap
        textFormat: Text.PlainText
        text: ed.modelsError
        color: ed.urgent
        font.family: ed.fontFamily
        font.pixelSize: Style.font.caption
      }
    }
  }

  SettingRow {
    width: parent.width
    stacked: true
    label: "API key"
    hint: ed.keyShown !== "" ? "Saved: " + ed.keyShown + ". Paste another to replace it, or clear it."
                             : "Ollama and LM Studio need none."
    help: "Saved for this host only, in ~/.config/agentvoice/endpoint-keys.json, " +
          "readable by you alone. Never in the settings file, which is the desktop's " +
          "config and gets copied around. A key in the login keyring " +
          "(secret-tool store --label=agentvoice service agentvoice endpoint HOST) " +
          "is used first.\n\nA key is never sent over plain http to a public host."
    foreground: ed.foreground
    fontFamily: ed.fontFamily
    Column {
      spacing: Style.space(4)
      Row {
        width: parent.width
        spacing: Style.space(8)
        TextField {
          id: keyField
          width: parent.width - saveKey.width - (clearKey.visible ? clearKey.width + parent.spacing : 0) - parent.spacing
          password: true
          placeholderText: ed.keyShown !== "" ? ed.keyShown : "paste a key"
          Accessible.name: "API key"
          foreground: ed.foreground
          font.family: ed.fontFamily
          // The draft lives on ed, and is emptied from there once saved: read
          // and cleared only from inside this field, where `text` is its own.
          onTextChanged: {
            ed.keyDraft = text
            if (text !== "") { ed.draftHost = ed.hostOf(ed.url); ed.keyNote = "" }
          }
          onAccepted: ed.saveKey()
          Connections {
            target: ed
            function onKeyClearedChanged() { keyField.text = "" }
          }
        }
        ActionButton {
          id: saveKey
          text: "Save"
          Accessible.name: "Save the API key"
          bordered: true
          foreground: ed.foreground
          fontFamily: ed.fontFamily
          onClicked: ed.saveKey()
        }
        ActionButton {
          id: clearKey
          visible: ed.keyShown !== ""
          text: "Clear"
          Accessible.name: "Clear the API key"
          bordered: true
          foreground: ed.foreground
          fontFamily: ed.fontFamily
          onClicked: ed.clearKey_()
        }
      }
      Text {
        width: parent.width
        visible: ed.keyNote !== ""
        wrapMode: Text.Wrap
        textFormat: Text.PlainText
        text: ed.keyNote
        color: ed.urgent
        font.family: ed.fontFamily
        font.pixelSize: Style.font.caption
      }
    }
  }

  ToggleRow {
    objectName: "endpoint-isAgent"
    width: parent.width
    label: "This endpoint is an agent"
    hint: "It can run commands or change files on its own machine, as Hermes can."
    help: "agentvoice cannot tell from the URL, so it claims nothing about the far " +
          "end unless you say — and gives it longer to answer, because an agent " +
          "goes quiet while it runs tools.\n\nagentvoice offers an endpoint no " +
          "tools and gates nothing, so the permission level does not reach it."
    checked: ed.isAgent
    foreground: ed.foreground
    fontFamily: ed.fontFamily
    onToggled: ed.edited("endpointIsAgent", !checked)
  }

  Grid {
    id: numbers
    width: parent.width
    columns: width >= Style.space(260) ? 2 : 1
    columnSpacing: Style.space(10)
    rowSpacing: Style.space(10)
    readonly property real cell: columns === 2 ? (width - columnSpacing) / 2 : width

    SliderRow {
      objectName: "endpoint-timeout"
      saveWhenGone: true
      width: numbers.cell
      foreground: ed.foreground; fontFamily: ed.fontFamily
      label: "Gives up after"
      hint: ed.timeoutS > 0 ? "Seconds with nothing from it before the turn ends."
                                   : "Default: 120s, or 300s for an agent. A slow local model may need more."
      value: ed.timeoutS
      minimum: 0; maximum: 600; stepSize: 10
      unit: " s"
      zeroText: "default"
      onCommitted: function(v) { ed.edited("endpointTimeoutS", Math.round(v)) }
    }

    SliderRow {
      objectName: "endpoint-history"
      saveWhenGone: true
      width: numbers.cell
      foreground: ed.foreground; fontFamily: ed.fontFamily
      label: "Turns remembered"
      hint: "Earlier turns sent again with each request. Each one is re-read, and re-billed on a paid service."
      value: ed.historyTurns
      minimum: 0; maximum: 50; stepSize: 1
      unit: ""
      onCommitted: function(v) { ed.edited("endpointHistoryTurns", Math.round(v)) }
    }
  }

  Row {
    width: parent.width
    spacing: Style.space(10)
    ActionButton {
      id: testButton
      text: testProc.running ? "Testing…" : "Test connection"
      bordered: true
      foreground: ed.foreground
      fontFamily: ed.fontFamily
      onClicked: {
        ed.result = null
        if (ed.url.trim() !== "" && ed.model.trim() !== "") {
          if (!testProc.running) testProc.forModel = ed.model
          ed.run(testProc, ["test", ed.url, ed.model])
        }
        else ed.result = { ok: false, error: "an address and a model first" }
      }
    }
    Text {
      anchors.verticalCenter: parent.verticalCenter
      width: parent.width - testButton.width - parent.spacing
      visible: ed.result !== null
      wrapMode: Text.WordWrap
      textFormat: Text.PlainText
      text: ed.result === null ? ""
            : ed.result.ok
              ? "✓ Answered: first word in " + ed.result.first_word_s + "s" +
                (ed.result.key === "sent" ? " · key sent" : " · no key sent")
              : "✗ " + (ed.result.error || "no answer")
      color: ed.result !== null && ed.result.ok ? ed.foreground : ed.urgent
      font.family: ed.fontFamily
      font.pixelSize: Style.font.caption
    }
  }
}
