import QtQuick
import Quickshell
import Quickshell.Io
import qs.Commons
// Namespaced as well: on Qt 6.12 a bare `Color` resolves to QtQuick's own
// value-type helper, not to the theme, and every colour read through it was
// undefined. Omarchy's own QML writes Commons.Color for the same reason.
import qs.Commons as Commons
import qs.Ui
import "ui"
import "ui/TourSteps.js" as TourSteps
import "ui/GuideView.js" as GuideView

// Agent Voice bar widget: one icon, one panel, one switch.
//
// The icon's whole job is principle 3 -- you own the mic. Linux gives us no
// OS-level microphone gate, so a wake word means something is listening
// continuously and the only honest answer is to make that impossible to miss.
// Recording is drawn in the urgent colour; released is dimmed.
//
// The id is `voice`, not `root`. A Component assigned to one of PanelHero's
// properties is instantiated in PanelHero's context, where `root` resolves to
// PanelHero -- so anything reaching back into this file has to do it through a
// name PanelHero does not also use.
Panel {
  id: voice
  moduleName: "duaneoca.agentvoice"
  ipcTarget: "duaneoca.agentvoice"

  // The bar sizes each widget from its implicit size. Without these the slot
  // is allocated 0x0, the icon anchors to nothing, and the widget is simply
  // absent -- no warning, no error, nothing in the log.
  implicitWidth: button.implicitWidth
  implicitHeight: button.implicitHeight

  // --- Theme ------------------------------------------------------------------
  readonly property color fg: bar ? bar.foreground : Commons.Color.foreground
  readonly property color urgent: bar ? bar.urgent : Commons.Color.urgent
  // Translucent rather than Qt.darker: darker is dimmer only on a dark
  // theme, and on a light one made every hint as black as the label.
  readonly property color dim: Qt.rgba(fg.r, fg.g, fg.b, 0.6)
  readonly property string fontFamily: bar ? bar.fontFamily : Style.font.family

  // --- Daemon state -----------------------------------------------------------
  property bool serviceActive: false
  property bool busy: false
  // The last reason a switch did nothing. Empty when there is nothing to say.
  // It exists because "the switch won't go on and there is no indication as
  // to why" was a real report, and silence is the worst answer a control can
  // give: the user cannot tell a broken install from a broken switch.
  property string note: ""
  property string vState: "off"
  // The open microphone (agentvoice open-mic, or "keep listening"): who it
  // is open for and until when, from the daemon. Empty when it is closed.
  property var openMic: ({})
  readonly property bool openMicOn: serviceActive && openMic.until !== undefined
  // Why it closed by itself, until the next thing asked or it is opened again.
  readonly property string openMicClosed: serviceActive && !openMicOn && openMic.closed
    ? "Open mic closed: " + cleanLabel(openMic.closed) + "." : ""
  property real nowMs: Date.now()
  readonly property int openMicMinutes: openMicOn
    ? Math.max(1, Math.ceil((Number(openMic.until) * 1000 - nowMs) / 60000)) : 0
  Timer {
    interval: 15000
    repeat: true
    running: voice.openMicOn
    triggeredOnStart: true
    onTriggered: voice.nowMs = Date.now()
  }
  property string lastTranscript: ""
  property int lastMs: 0
  property real lastAudioS: 0
  // From the moment you stopped talking to the first word back; 0 until a
  // turn has got that far. The wait people actually notice.
  property int lastLatencyMs: 0
  property string lastReply: ""
  // Whose turn the readout is showing, with more than one agent.
  property string lastWho: ""
  // The collaboration line for the HUD (Phase 15); "" when nothing is passing.
  // Also why an agent had to start a new chat (phase M2), when nothing is.
  property string collabLine: ""
  // The microphone is muted even though the state names something else:
  // an agent answering a typed turn, or a reply that kept playing (M2).
  property bool micMuted: false
  readonly property bool micOff: vState === "off" || micMuted
  // Which listening window "followup" is: "open" for the open microphone,
  // "followup" after a reply (M2), "undo" for the seconds after "…, stop
  // listening" in which "no" puts the open mic back (M4: open mic is off
  // then, so it reads STILL LISTENING). "" from a daemon that does not say.
  property string vWindow: ""

  // --- the readout (phase M3) ---------------------------------------------------
  // The agent's previous answer, while the turn under way has none of its
  // own yet (the wake word clears `reply`). The daemon keeps it and says
  // when it is gone (readout.py); whether it is drawn is hudKeepReply.
  property string lastKept: ""
  // The payload is the readout's preview, not a turn (readout.py).
  property bool vPreview: false
  // The readout's cards and who has the floor (multi-agent M2, plan section
  // 5): the state file's `cards` and `floor`, [] and {} when absent, and
  // cleared on a lock beside the three lines below. Handed to the HUD, which
  // never reads the file itself.
  property var hudCards: []
  property var hudFloor: ({})
  // Whether talking over a reply works now (`talk_over`, M6): {} when the
  // daemon does not say, which the HUD reads as "no".
  property var hudTalkOver: ({})
  // What each agent chip's Stop does now: the state file's `stops`, {agent
  // id ("main" for the main agent): "turn" | "background"}, {} when absent.
  // From the daemon (Runtime.stops_field), because only it knows an agent's
  // queued tasks and its background work.
  property var agentStops: ({})
  // Whether the daemon publishes cards at all (a build from before them
  // does not): without, the HUD draws the one readout.
  property bool hudCardsPublished: false
  // The cards belong to the daemon that wrote them. When it is gone -- the
  // service off, the state file unreadable or unparseable -- they go too,
  // or the HUD redraws a dead daemon's last cards, a message's words with
  // them, the moment the service is back (M2 review: a daemon killed while
  // the screen locks, restarted by systemd, drew them over the lock).
  // At once, with no linger: nothing they said outlives the daemon.
  function forgetCards() {
    voice.hudCards = []
    voice.hudFloor = ({})
    voice.agentStops = ({})
    readout.dropAll()
    voice.typedRefused = ""
  }
  onServiceActiveChanged: if (!serviceActive) forgetCards()
  // hudLayout: a card per agent, or the one readout. Anything but "single"
  // is cards, so an unreadable value gets the default.
  readonly property string hudLayout: voice.pref("hudLayout", "cards") === "single" ? "single" : "cards"
  // LAST HEARD unfolded by its "more". Here, not on the section: the close
  // handler below cannot reach an id inside the panel's loaded content.
  property bool lastExpanded: false
  // Locked: two fixed lines, the same height every turn. Anything but
  // "dynamic" is locked, so an unreadable value gets the steady one.
  readonly property bool readoutLocked: voice.pref("hudSize", "locked") !== "dynamic"
  readonly property bool keepReply: voice.pref("hudKeepReply", true) !== false
  // small / medium / large; medium is the bar's own body size.
  readonly property real readoutScale: {
    var v = voice.pref("hudTextSize", "medium")
    return v === "small" ? 0.85 : v === "large" ? 1.25 : 1.0
  }
  // The top line: this turn's answer, else the kept one.
  readonly property string readoutReply: voice.lastReply !== "" ? voice.lastReply
                                         : voice.keepReply ? voice.lastKept : ""

  readonly property bool live: serviceActive && vState !== "off"

  // Quote one argument for a shell: the floating-terminal launcher takes a
  // command line, not an argv, so everything handed to it is shell source.
  function shq(s) {
    return "'" + String(s).replace(/'/g, "'\\''") + "'"
  }

  readonly property string configHome:
      Quickshell.env("XDG_CONFIG_HOME")
      || ((Quickshell.env("HOME") || "") + "/.config")

  readonly property string icon: {
    if (!serviceActive) return "󰍭"              // mic off
    if (vState === "locked") return "󰍭"         // closed while the screen is locked
    if (vState === "capture" || vState === "followup") return "󰑊"  // recording you
    if (vState === "transcribing") return "󰗊"   // turning speech into text
    if (vState === "thinking") return "󰔟"
    if (vState === "speaking") return "󰕾"
    if (vState === "listening") return "󰍬"
    if (vState === "off") return "󰍭"           // running, microphone released
    if (vState === "yielded") return "󰍭"       // lent to another app
    return "󰍭"
  }

  readonly property color barIconColor: {
    if (vState === "capture" && serviceActive)
      return bar ? bar.urgent : Commons.Color.urgent
    // Its own colour, the whole time it is open: listening without the wake
    // word is the thing you most need to know is happening.
    if (openMicOn) return Commons.Color.accent
    if (vState === "followup" && serviceActive)
      return bar ? bar.urgent : Commons.Color.urgent
    if (live) return barForeground
    return Qt.darker(barForeground, 1.55)
  }

  readonly property string stateLabel: {
    if (!serviceActive) return "OFF"
    // Its own state rather than OFF, because OFF invites you to switch it
    // back on and then wonder why nothing happens.
    if (vState === "locked") return "CLOSED WHILE LOCKED"
    if (vState === "capture") return "LISTENING TO YOU"
    // Still hot after a reply, waiting to see if you carry on.
    // W5: the Guide holds the open microphone: no wake phrase, no clock.
    if (vState === "followup" && openMicOn && String(openMic.id || "") === "guide")
      return "LISTENING, JUST TALK"
    if (vState === "followup" && openMicOn && vWindow !== "followup")
      return "OPEN MIC · " + String(openMic.who || "").toUpperCase() + " · "
             + openMicMinutes + " MIN LEFT"
    if (vState === "followup") return "STILL LISTENING"
    // These were one state called "thinking", labelled "TRANSCRIBING" -- which
    // described the shorter half and then sat there through the longer one.
    if (vState === "transcribing") return "TRANSCRIBING"
    if (vState === "thinking") return "THINKING"
    if (vState === "speaking") return "SPEAKING"
    if (vState === "listening") return "WAITING FOR \"" + voice.activePhrase.toUpperCase() + "\""
    // The service is up and the microphone is released: the mic keybind, the
    // panic key, a right click on the bar, or the panel's own icon. Its own
    // label because it fell through to the default and read "STARTING"
    // forever -- a running daemon describing itself as still starting.
    if (vState === "off") return "MICROPHONE OFF"
    // Named rather than folded into MICROPHONE OFF, because this one undoes
    // itself and the other does not: nothing here is waiting for you to click
    // anything.
    if (vState === "yielded") return "ANOTHER APP IS RECORDING"
    return "STARTING"
  }

  // --- Settings ---------------------------------------------------------------
  // Both engines keep their own phrase key, and the inactive one stays in
  // shell.json rather than being cleared -- so switching to openWakeWord left
  // the panel announcing the Vosk phrase it was no longer listening for.
  // Everything user-facing reads activePhrase, never the raw keys.
  readonly property string engine: setting("engine", "vosk")
  readonly property bool usingOww: engine === "openwakeword"
  readonly property string phrase: setting("phrase", "hey computer")
  readonly property string owwModel: setting("owwModel", "hey_mycroft")
  readonly property string activePhrase:
      usingOww ? owwModel.replace(/_/g, " ") : phrase
  // Only what the panel actually shows. Every other knob is edited on the
  // settings page, and the copies that used to live here were worse than
  // unused: the check script read this file too when deciding whether a
  // declared setting was drawn anywhere, so a dead `setting("leadInMs", ...)`
  // here kept the check green after the real control was deleted.
  readonly property string voiceName: setting("voice", "lessac-medium")
  readonly property string model: setting("model", "tiny.en")
  readonly property bool speakReplies: setting("speakReplies", true)

  // The switch runs the service; `mic` only releases the microphone while
  // leaving the daemon up, which is the cheap panic button on right-click.
  // Why this is the guard rather than the switch: there are three ways in.
  // The panel's switch is one; the bar icon's middle click and its right
  // click are the other two, and hiding the switch did nothing about either.
  // A guard on one entry point is not a guard.
  // Release or re-engage the microphone, leaving the service alone. Shared by
  // the bar icon's right click and the panel's icon, so both get the same
  // guard and the same refusal -- the right click used to reach the Process
  // directly, which meant no check that `agentvoice` was even there.
  function toggleMic() {
    if (!voice.engineInstalled) {
      voice.note = "The voice engine is not installed yet."
      if (!voice.opened) voice.open()
      return
    }
    // Nothing to mute when nothing is listening; the switch is that control.
    if (!voice.serviceActive) return
    voice.note = ""
    micToggle.running = true
  }

  //: Whether there is a turn to stop. The three states in which the daemon is
  //: either listening to you, working, or talking -- which is exactly when a
  //: stop means something. `_on_interrupt` in the daemon checks the same list
  //: and does nothing outside it, so a control shown at any other moment
  //: would be a button that silently does nothing.
  //: Not during the readout's preview (phase M3): its `speaking` is four
  //: seconds of sample text, and STOP would interrupt nothing -- or, with
  //: collaboration work queued, cancel it (Codex review).
  readonly property bool vTurnRunning: serviceActive && !vPreview
                                       && (vState === "speaking"
                                           || vState === "thinking"
                                           || vState === "transcribing")

  // Stop whatever is happening: the reply being spoken, the agent's turn, and
  // every process the agent started -- `agentvoice interrupt` reaches the
  // process group, not just the CLI.
  //
  // Two ways in, so one guard: the panel's STOP and a left click on the bar
  // icon. The second exists because that is what somebody actually did -- "it
  // was rambling on, I clicked the icon, and it didn't work" -- since a left
  // click opened the panel and nothing else.
  function stopTurn() {
    if (!voice.engineInstalled) {
      voice.note = "The voice engine is not installed yet."
      if (!voice.opened) voice.open()
      return
    }
    // Nothing to stop. Deliberately silent rather than a note: the daemon
    // treats an interrupt outside a turn as a no-op for the same reason, so
    // a stray click cannot leave things in a state nobody asked for.
    if (!voice.vTurnRunning) return
    voice.note = ""
    interrupt.running = true
  }

  // --- one agent's controls (multi-agent M5) ---------------------------------
  // Stop one agent, open its chat, open the request it is waiting on. Two
  // ways in to each: the controls on that agent's card in the readout
  // (Hud.qml, pointer only) and, here, the Stop on its agent chip and the
  // chat and request icons beside the Type field (in the popup's cursor
  // too, the keyboard's way). Both call these, so
  // each guard below is the one guard (tests/test_card_controls.py counts
  // the callers). Only ids travel: an agent id or a card id, each matched
  // whole; never a label, never anything a card says. And nothing here
  // answers a card -- `agentvoice permit` is the overlay's alone, and its
  // two allows stay pointer-only.

  // `agentvoice stop-agent ID`: that agent's turn and every task it
  // started, what "Sora, stop" does; the others carry on.
  function stopAgent(agentId) {
    if (!voice.engineInstalled) {
      voice.note = "The voice engine is not installed yet."
      if (!voice.opened) voice.open()
      return
    }
    // Nothing is running to stop: the switch is that control.
    if (!voice.serviceActive) return
    var id = String(agentId || "")
    if (!/^[a-z0-9][a-z0-9-]{0,47}$/.test(id)) return
    voice.note = ""
    agentStopper.command = ["agentvoice", "stop-agent", id]
    agentStopper.running = true
  }
  // That agent's own chats: the Chats page with its agent filter set to the
  // main agent or a crew member (in the settings, or in the daemon's own
  // `crew`); the overlay checks the id's shape again. An agent the filter
  // does not list (the Guide, never in `crew`) gets the Chats page as it
  // is, which shows this session whole.
  function openAgentChat(agentId) {
    var id = String(agentId || "")
    if (!/^[a-z0-9][a-z0-9-]{0,47}$/.test(id)) return
    var known = id === "main" || String(voice.crewEntry(id).name || "") !== ""
                || voice.agentDetails.some(function(a) { return a && a.id === id })
    if (known)
      voice.summon({ page: "chats", agent: id })
    else
      voice.summon({ page: "chats" })
  }
  // The overlay on THAT card's request, by its id: with no id the desk shows
  // the newest, which would put another agent's command above the Allow
  // (finding 12). No id of the right shape, no summons at all.
  function reviewRequest(cardId) {
    var id = String(cardId || "")
    if (!/^[0-9a-f]{12}$/.test(id)) return
    voice.summon({ mode: "permission", id: id })
  }
  // The oldest request an agent is waiting on, from its card's `approval`
  // mark in the newest payload (plan section 5), or "". Never kept: read
  // from `hudCards` every time, so an answered card's button goes with it.
  function approvalCard(agentId) {
    var id = agentId === "" ? "main" : String(agentId || "")
    var list = Array.isArray(voice.hudCards) ? voice.hudCards : []
    for (var i = 0; i < list.length; i++) {
      var c = list[i]
      if (!c || String(c.id || "") !== id || !Array.isArray(c.marks)) continue
      for (var j = 0; j < c.marks.length; j++) {
        var m = c.marks[j]
        if (m && m.kind === "approval" && /^[0-9a-f]{12}$/.test(String(m.card || ""))) return String(m.card)
      }
    }
    return ""
  }
  // How many requests that agent has waiting (the mark's `count`).
  function approvalCount(agentId) {
    var id = agentId === "" ? "main" : String(agentId || "")
    var list = Array.isArray(voice.hudCards) ? voice.hudCards : []
    for (var i = 0; i < list.length; i++) {
      var c = list[i]
      if (!c || String(c.id || "") !== id || !Array.isArray(c.marks)) continue
      for (var j = 0; j < c.marks.length; j++)
        if (c.marks[j] && c.marks[j].kind === "approval") return Math.max(1, Number(c.marks[j].count) || 1)
    }
    return 0
  }
  // Whether that agent has a turn running: the same `live` the chips read.
  function agentBusy(agentKey) {
    var st = voice.agentState(agentKey)
    // Not "transcribing": with one agent that is the microphone's work, with
    // no turn behind it yet for `stop-agent` to stop (STOP is that control).
    return st !== "idle" && st !== "off" && st !== "paused" && st !== "listening" && st !== "transcribing"
  }
  Process { id: agentStopper }
  // `agentvoice stop-agent ID --background`: the background work an agent's
  // process is still running once its turn is over (a command, a helper it
  // started), and nothing else; tasks running on other agents carry on.
  // Destructive, so it runs only from the DangerButton's onConfirmed under
  // the chips (tests/test_confirms.py); the daemon checks the id again and
  // refuses it while the agent has a turn or queued work.
  function stopAgentBackground(agentId) {
    if (!voice.engineInstalled || !voice.serviceActive) return
    var id = String(agentId || "")
    if (!/^[a-z0-9][a-z0-9-]{0,47}$/.test(id)) return
    voice.note = ""
    backgroundStopper.command = ["agentvoice", "stop-agent", id, "--background"]
    backgroundStopper.running = true
  }
  Process { id: backgroundStopper }
  // What a chip's Stop does now, "turn", "background" or "" (none shown).
  // "turn" needs a crew: with one agent its turn runs on the run loop,
  // which stop-agent cannot reach, and STOP is that control (the daemon
  // never says "turn" then either).
  function chipStop(agentKey) {
    if (!voice.serviceActive) return ""
    var v = voice.agentStops[agentKey === "" ? "main" : String(agentKey)]
    if (v === "turn" && voice.agentKeys.length > 1) return "turn"
    // Application agents are personas of the crew as well: with the main
    // agent and one of them the daemon is in crew mode, and stop-agent
    // reaches either turn.
    if (v === "turn" && voice.pickableKeys.length > 1) return "turn"
    if (v === "background") return "background"
    return ""
  }
  // A chip's Stop, from its click, its screen reader action or Enter on it
  // in the cursor: the turn's stop at once; the background stop only asks,
  // through the confirm under the chips.
  function pressChipStop(agentKey) {
    var kind = voice.chipStop(agentKey)
    if (kind === "turn") voice.stopAgent(agentKey === "" ? "main" : agentKey)
    else if (kind === "background") voice.askStopBackground(agentKey)
  }
  // The confirm lives in the popup's content, out of reach by id from
  // here, so asking is a signal it listens for.
  signal stopBackgroundAsked(string agentKey)
  function askStopBackground(agentKey) { voice.stopBackgroundAsked(String(agentKey || "")) }

  // --- click to talk (ET) ------------------------------------------------------
  // The Talk on a chip, in the room its Stop takes: "I am talking to this
  // agent now". The agent gets the floor and the next thing said, as if its
  // wake phrase had been heard, listened for or not -- which is who it is
  // for: an agent with listening off has no other way to be spoken to.
  // Three ways in -- the Talk's click, its screen reader action, Enter on it
  // in the cursor -- and all three call talkTo(), which holds the guard
  // (tests/test_popup_talk.py counts the callers). It opens nothing while
  // the service is off, the screen is locked, the microphone is lent or
  // muted, and never unmutes: it says why instead, and the note goes when
  // its cause does. The daemon judges it again and takes it only from this
  // popup's own process (cards.py), so nothing an agent runs can move the
  // person's next words to another agent.

  // Why a Talk would open nothing now: "off", "locked", "lent", "muted", or
  // "" when it would open the microphone. micOff covers both ways a muted
  // daemon says so (its "off" state, and `muted` beside another state).
  readonly property string talkBlock: !voice.serviceActive ? "off"
                                      : voice.vState === "locked" ? "locked"
                                      : voice.vState === "yielded" ? "lent"
                                      : voice.micOff ? "muted" : ""
  // The reason the last Talk was refused, and its words. A cause the popup
  // can see (talkBlock's four) is kept only while it is still the cause;
  // the daemon's other reasons until the popup closes or Talk is pressed
  // again.
  property string talkRefused: ""
  property string talkRefusedText: ""
  readonly property string talkNote: voice.talkRefused === "" ? "" : voice.talkRefusedText
  onTalkBlockChanged: voice.talkCauseChanged()
  function talkCauseChanged() {
    if (["off", "locked", "lent", "muted"].indexOf(voice.talkRefused) >= 0
        && voice.talkRefused !== voice.talkBlock) voice.refuseTalk("", "")
  }
  function refuseTalk(why, text) {
    voice.talkRefused = String(why || "")
    voice.talkRefusedText = voice.talkRefused === "" ? "" : String(text || "")
  }
  // What the popup says for each cause it can see, naming the agent.
  function talkWords(why, key) {
    var name = voice.labelFor(key)
    if (why === "off") return "Agent Voice is off. Switch the service on to talk to " + name + "."
    if (why === "locked") return "The screen is locked, so the microphone stays closed."
    if (why === "lent") return "Another app is using the microphone. Talk works again once it stops."
    if (why === "muted") return "The microphone is muted. Unmute it to talk to " + name + "."
    return ""
  }
  // G1 item 26 part 4: what Claude Code also reads beside an application
  // agent's approved files, the daemon's one sentence ("…also reads: A; B;
  // C."), as the chip's tooltip draws it: the tooltip never wraps, so the
  // head on a line and each path on its own, each cut, at most 16.
  function alsoLoadsLines(sentence) {
    var s = String(sentence || "")
    var at = s.indexOf(": ")
    var head = at >= 0 ? s.slice(0, at + 1) : s
    var parts = at >= 0 ? s.slice(at + 2).replace(/\.$/, "").split("; ") : []
    var cut = function(t) { return t.length > 100 ? t.slice(0, 99) + "…" : t }
    var out = [cut(head)]
    for (var i = 0; i < parts.length && i < 16; i++) out.push("  " + cut(parts[i]))
    if (parts.length > 16) out.push("  and " + (parts.length - 16) + " more")
    return out.join("\n")
  }
  // The one way in. Only an agent that is pickable now, and only while it
  // has nothing to stop (its Stop is in that place then). Picks it too, so
  // the line above the chips and the Type field name who is listening.
  function talkTo(agentKey) {
    if (!voice.engineInstalled) {
      voice.note = "The voice engine is not installed yet."
      if (!voice.opened) voice.open()
      return
    }
    // A chip's key, as given: "" is the main agent, and nothing else means it.
    if (typeof agentKey !== "string") return
    var key = agentKey
    if (voice.pickableKeys.indexOf(key) < 0) return
    var block = voice.talkBlock
    if (block !== "") {
      voice.refuseTalk(block, voice.talkWords(block, key))
      return
    }
    if (voice.chipStop(key) !== "") return
    var id = key === "" ? "main" : key
    if (!/^[a-z0-9][a-z0-9-]{0,47}$/.test(id)) return
    if (talker.running) return
    voice.refuseTalk("", "")
    voice.pickAgent(key)
    talker.forKey = key
    talker.command = ["agentvoice", "talk-to", id]
    talker.running = true
  }
  // What `agentvoice talk-to` printed: {"ok", "code", "text"}. A refusal
  // for a cause the popup can see is said in its words while that cause
  // still holds, and not at all once it has gone; any other in the
  // daemon's, plain and cut.
  function talkReplied(key, out) {
    var d = null
    try { d = JSON.parse(String(out || "").trim().split("\n")[0]) } catch (e) { d = null }
    if (d && d.ok === true) return
    var code = d && typeof d.code === "string" ? d.code : ""
    if (["off", "locked", "lent", "muted"].indexOf(code) >= 0) {
      // Only while that cause still holds: an answer that arrives after the
      // microphone came back says nothing (talkBlock, asked again now).
      if (voice.talkBlock === code) voice.refuseTalk(code, voice.talkWords(code, key))
      return
    }
    var text = d && typeof d.text === "string" && d.text !== "" ? d.text
               : "No answer came back from Agent Voice, so nothing was opened."
    text = text.replace(/[\u0000-\u001f\u007f-\u009f]/g, " ").slice(0, 200)
    voice.refuseTalk("daemon", "Talk did nothing: " + text.charAt(0).toLowerCase() + text.slice(1))
  }
  // Why a Talk the daemon took ("Listening.") was dropped before it opened
  // anything: the state's `talk_dropped` {id, code, text, at}, published
  // until its cause clears. Said once per drop (`at`) in the Talk note --
  // a cause the popup can see in its own words, kept only while it holds
  // (talkCauseChanged); any other in the daemon's, plain and cut, until the
  // field goes.
  property real talkDropAt: 0
  function readTalkDrop(d) {
    var t = d && d.talk_dropped && typeof d.talk_dropped === "object"
            && !Array.isArray(d.talk_dropped) ? d.talk_dropped : null
    if (t === null) {
      if (voice.talkRefused === "dropped") voice.refuseTalk("", "")
      voice.talkDropAt = 0
      return
    }
    var at = typeof t.at === "number" ? t.at : -1
    if (at === voice.talkDropAt) return
    voice.talkDropAt = at
    var code = typeof t.code === "string" ? t.code : ""
    var key = typeof t.id === "string" ? (t.id === "main" ? "" : t.id) : ""
    if (["off", "locked", "lent", "muted"].indexOf(code) >= 0) {
      if (voice.talkBlock === code) voice.refuseTalk(code, voice.talkWords(code, key))
      return
    }
    var text = typeof t.text === "string" ? t.text : ""
    text = text.replace(/[\u0000-\u001f\u007f-\u009f]/g, " ").slice(0, 200)
    if (text !== "") voice.refuseTalk("dropped", "Talk did nothing: " + text.charAt(0).toLowerCase() + text.slice(1))
  }
  // A line on stdin, with the pipe held while the daemon checks it: that
  // pipe is how it knows this popup sent it (cards.Verifier.panel).
  Process {
    id: talker
    property string forKey: ""
    property bool launched: false
    stdinEnabled: true
    onStarted: { talker.launched = true; write("talk\n") }
    // `running` going false, not onExited: a spawn that never started emits
    // no exit, and a Talk that did nothing must say so.
    onRunningChanged: if (!running) {
      if (!talker.launched)
        voice.refuseTalk("daemon", "Could not run `agentvoice`. The engine may have been removed.")
      talker.launched = false
    }
    stdout: StdioCollector {
      onStreamFinished: voice.talkReplied(talker.forKey, String(text))
    }
  }

  function toggleService() {
    if (!voice.engineInstalled) {
      // Nothing to toggle, and the panel is where that is explained -- it
      // carries the offer, the size, and the button. Opening it beats any
      // message this could invent, and beats the silence it used to give.
      voice.note = "The voice engine is not installed yet."
      if (!voice.opened) voice.open()
      return
    }
    voice.note = ""
    voice.busy = true
    switcher.command = ["agentvoice", "toggle"]
    switcher.running = true
  }

  Process {
    id: switcher
    // Set by onExited, which a spawn that never started does not emit. It is
    // how a failed spawn is told apart from a command that ran and returned
    // something -- the difference between "the engine is gone" and "systemd
    // refused", and the user is owed one of those rather than nothing.
    property bool exited: false
    onExited: exited = true
    // Not onExited. A spawn that never started -- `agentvoice` not on PATH,
    // because the engine is a second install -- does not emit it: measured
    // with a Process against a missing binary, which logs "failed to start",
    // sets running back to false, and never exits. And onExited was the only
    // thing clearing `busy`, which ToggleSwitch uses to swallow further
    // clicks. So one click on the switch before the engine was installed
    // left busy true for the life of the plugin instance, and the switch
    // ignored every click afterwards -- including after a successful
    // install, which is exactly when someone tries it again.
    //
    // `running` goes false in both cases, after onExited on a real exit and
    // on its own when the spawn failed, so it is the signal that cannot be
    // missed.
    onRunningChanged: if (!running) {
      voice.busy = false
      if (!exited)
        voice.note = "Could not run `agentvoice`. The engine may have been removed."
      exited = false
      probe.running = true            // re-read the truth rather than assume
    }
  }

  Process { id: micToggle; command: ["agentvoice", "mic", "--from", "the bar or popup"] }
  Process { id: openMicToggle; command: ["agentvoice", "open-mic", "off"] }
  function toggleOpenMic() {
    if (!voice.serviceActive) return
    openMicToggle.command = voice.openMicOn ? ["agentvoice", "open-mic", "off"]
                                            : ["agentvoice", "open-mic", "on"]
    openMicToggle.running = true
  }
  Process { id: interrupt; command: ["agentvoice", "interrupt"] }

  // Typed messages. The text goes over stdin, never argv: /proc/<pid>/cmdline
  // is readable by every account on the machine. One line, ended by the
  // newline, so the CLI does not wait for an end of file.
  property string typeTarget: ""          // agent id; "" is the main agent
  readonly property string typeTargetLabel: voice.labelFor(voice.typeTarget)
  readonly property var agentKeys: [""].concat(voice.crew.map(function(a) { return voice.agentId(a) }))

  // Application agents (EP). Whether one is approved comes from its files,
  // which only the daemon reads, so the chips come from the state it
  // publishes (`app_agents`, E4a) and from nothing else: not the settings,
  // not a guess. Absent, unreadable or with the service off, there are none.
  // Each field is the manifest's, untrusted: shape-checked here, drawn only
  // as plain text, and never put in argv except the id, which must have an
  // id's shape. A typed line to one is the person's turn, sent the one way
  // every typed line goes (`agentvoice type ID --line`, the words on stdin);
  // the daemon judges it again on arrival (G1 item 14).
  property var appPublished: []
  // Which daemon run a list came from: `service.started_at`, the time the
  // run began. The daemon's last write on its way out still lists its
  // application agents, and a service started again says it is active
  // seconds before the new daemon writes anything, while the 2 s poll reads
  // the old file again. So once the service is seen stopped, a list from
  // that run (or an older one) is not believed, until the run that is up now
  // writes: its stamp is newer, or a write is seen while it is active.
  property real appSeenRun: -1
  property real appStaleRun: -1
  // Every payload, whole: absent means no application agent (E4a leaves the
  // field out until there has been one). An "off" payload with no stamp
  // cannot be told from the exit write (always "off"), so its list is not
  // taken; a muted daemon's "off" carries its stamp and is.
  function readAppState(d) {
    var stamp = d && d.service && typeof d.service === "object"
                && typeof d.service.started_at === "number" ? d.service.started_at : -1
    if (stamp > voice.appSeenRun) voice.appSeenRun = stamp
    voice.appPublished = Array.isArray(d.app_agents)
                         && (d.service && typeof d.service === "object" && typeof d.service.started_at === "number"
                             ? d.service.started_at > voice.appStaleRun : d.state !== "off")
                         ? d.app_agents : []
    voice.appTyping = !Array.isArray(d.app_agents) ? ""
                      : typeof d.app_typing === "string" ? d.app_typing
                      : "typing to an application agent is off: whether it is safe was not published"
    voice.appTypingOk = Array.isArray(d.app_typing_ok) ? d.app_typing_ok.filter(function(k) { return typeof k === "string" }) : []
  }
  // The service is not running (is-active said no, or there is no engine):
  // the run last seen has ended, and its list goes with it.
  function appRunEnded() {
    voice.appStaleRun = Math.max(voice.appStaleRun, voice.appSeenRun)
    voice.appPublished = []
    voice.appTyping = ""
  }
  // The state file was written just now while the service runs: whoever
  // wrote it is the run that is up, so its stamp is believed again (is-active
  // can fail for a moment with the daemon still there).
  function stateWritten() { if (voice.serviceActive) voice.appStaleRun = -1 }
  // What `agentvoice is-active` said, the one way serviceActive is set.
  function probeSaid(on) {
    if (!on) voice.appRunEnded()
    voice.serviceActive = on
  }
  // Why typing to an application agent is refused now (G1 item 14 (ii)),
  // "" when it is not. Published beside the list; a list with no reason
  // beside it is a state nobody can vouch for, and refuses.
  property string appTyping: ""
  property var appTypingOk: []
  readonly property var appAgents: voice.serviceActive
                                   ? voice.appAgentsFrom(voice.appPublished, voice.agentKeys) : []
  readonly property var appKeys: voice.appAgents.map(function(a) { return a.id })
  // Who a chip may pick: the main agent, each voice agent and each
  // application agent published now. A target that leaves this list is
  // dropped back to the main agent (its draft kept under its own name).
  readonly property var pickableKeys: voice.agentKeys.concat(voice.appKeys)
  onPickableKeysChanged: if (pickableKeys.indexOf(typeTarget) < 0) typeTarget = ""
  // The one way a chip, its screen-reader action or Enter on it in the
  // cursor picks an agent: only one that is pickable now.
  function pickAgent(key) {
    var k = String(key === undefined || key === null ? "" : key)
    if (voice.pickableKeys.indexOf(k) < 0) return
    voice.typeTarget = k
  }
  function isApp(key) { return key !== "" && voice.appKeys.indexOf(String(key)) >= 0 }
  // An application agent's chip says what it is listened for by, or that it
  // is not; "type to it here" only while typing to one is on.
  function listenNote(info) {
    if (info && info.listen === true && typeof info.name === "string" && info.name !== "")
      return "Wake phrase: " + info.name
    return voice.appTyping === "" ? "Not listened for: type to it here" : "Not listened for"
  }
  function appEntry(key) {
    for (var i = 0; i < voice.appAgents.length; i++)
      if (voice.appAgents[i].id === key) return voice.appAgents[i]
    return ({})
  }
  // An agent's name for reading: the main agent's, a voice agent's from its
  // settings entry, an application agent's from the published state.
  function labelFor(key) {
    if (key === "" || key === undefined || key === null) return voice.mainLabel
    if (voice.isApp(key)) return voice.appEntry(key).label
    var e = voice.crewEntry(key)
    return e && e.name ? voice.agentLabel(e) : voice.mainLabel
  }
  // The published list as chips may show it: plain data, no `voice.` in it,
  // so tests/test_popup_app_agents.py runs it as it stands. An entry is
  // dropped whole, never repaired, when its id is not an id's shape, is a
  // reserved word, is a voice agent's (`taken`) or comes twice (both go),
  // or when it has no label. At most 64 (G1 item 19, the ceiling).
  function appAgentsFrom(list, taken) {
    // Far past the ceiling is a corrupted list: unreadable, not scanned.
    if (!Array.isArray(list) || list.length > 4 * 64) return []
    // Control characters, direction marks and overrides, zero-width and
    // other invisible characters, the soft hyphen: a label made of them
    // would be a chip with no name to read.
    var plain = function(v, cap) {
      return typeof v !== "string" ? ""
             : v.replace(/[\u0000-\u001f\u007f-\u009f\u00ad\u034f\u061c\u115f\u1160\u180e\u200b-\u200f\u2028-\u202e\u2060-\u206f\u3164\ufeff\uffa0]/g, " ")
                .replace(/\s+/g, " ").trim().slice(0, cap).trim()
    }
    // Counted with no prototype: `constructor` is an id like any other.
    var ids = Object.create(null)
    for (var i = 0; i < list.length; i++) {
      var raw = list[i]
      if (raw && typeof raw === "object" && typeof raw.id === "string")
        ids[raw.id] = (ids[raw.id] || 0) + 1
    }
    var reserved = ["", "main", "guide", "person"]
    var out = []
    for (var j = 0; j < list.length && out.length < 64; j++) {
      var a = list[j]
      if (!a || typeof a !== "object" || Array.isArray(a)) continue
      var id = typeof a.id === "string" ? a.id : ""
      if (!/^[a-z0-9][a-z0-9-]{0,47}$/.test(id) || reserved.indexOf(id) >= 0) continue
      if (ids[id] !== 1 || !Array.isArray(taken) || taken.indexOf(id) >= 0) continue
      var label = plain(a.label, 40)
      if (label === "") continue
      out.push({ id: id, label: label, name: plain(a.name, 60), listen: a.listen === true,
                 problem: plain(a.problem, 200), alsoLoads: plain(a.alsoLoads, 2000) })
    }
    return out
  }
  // Typing to the picked agent is refused now: an application agent while
  // the daemon says typing to one is off. The Type line says why instead.
  readonly property bool typingRefused: voice.appTypingOff(voice.typeTarget)
  // Off for every application agent but the ones the daemon excepts.
  function appTypingOff(key) {
    return voice.isApp(key) && voice.appTyping !== "" && voice.appTypingOk.indexOf(String(key)) < 0
  }

  property var typedQueue: []
  property string typedRefused: ""
  property string typedSendError: ""
  // It goes when what it was about does.
  onAppTypingChanged: typedSendError = ""
  onTypeTargetChanged: typedSendError = ""
  function sendTyped(t) {
    // Only to an agent that is pickable now, and never to an application
    // agent while typing to one is refused (the daemon refuses it too).
    if (voice.pickableKeys.indexOf(voice.typeTarget) < 0 || voice.typingRefused) return false
    // With the kind it is typed to ("main", "voice" or "app"): a queued line
    // is not sent once its recipient is no longer that kind (an application
    // agent's id taken by a voice agent before the queue drained).
    voice.typedSendError = ""
    var to = voice.typeTarget || "main"
    var kind = to === "main" ? "main" : voice.isApp(to) ? "app" : "voice"
    voice.typedQueue = voice.typedQueue.concat([{ to: to, kind: kind, text: t }])
    if (!typer.running && !typer.settling) voice.sendNextTyped()
    return true
  }
  function sendNextTyped() {
    if (voice.typedQueue.length === 0) return
    var next = voice.typedQueue[0]
    voice.typedQueue = voice.typedQueue.slice(1)
    // Judged again as it leaves: a recipient that is gone, or is no longer
    // the kind it was typed to, or an application agent typing to which is
    // refused since, is not sent to.
    var to = String(next.to)
    var kind = to === "main" ? "main" : voice.isApp(to) ? "app"
               : voice.agentKeys.indexOf(to) >= 0 ? "voice" : ""
    if (kind === "" || kind !== next.kind || (kind === "app" && voice.appTypingOff(to))) {
      voice.typedSendError = kind === "app" && voice.appTypingOff(to)
                             ? "Not sent: " + voice.appTyping
                             : "Not sent: that agent can't be typed to now."
      voice.sendNextTyped()
      return
    }
    typer.err = ""
    typer.launched = false
    typer.pending = next.text.replace(/[\r\n]+/g, " ")
    typer.command = ["agentvoice", "type", next.to, "--line"]
    typer.running = true
  }
  Process {
    id: typer
    property string pending: ""
    property string err: ""
    property bool launched: false
    property bool settling: false
    stdinEnabled: true
    stderr: StdioCollector { onStreamFinished: typer.err = String(text).trim() }
    onStarted: { launched = true; write(typer.pending + "\n"); typer.pending = "" }
    onExited: function(code) { finish(code) }
    onRunningChanged: if (!running && !launched) finish(-1)
    function finish(code) {
      settling = true
      Qt.callLater(typer.settle, code)
    }
    function settle(code) {
      settling = false
      if (code !== 0)
        voice.typedSendError = "Not sent: " + (typer.err || "agentvoice could not queue the line.")
      voice.sendNextTyped()
    }
  }

  // What the agent is pointed at, and how much it may do there. On the panel
  // rather than behind the gear because it is the thing to check *before*
  // speaking -- what am I about to change, and can it act without asking.
  readonly property string projectDir: voice.setting("projectDir", "")
  // Agent, level and posture come from the daemon's state file rather than
  // from shell.json: what a level *means* depends on what the running agent
  // can honour, and only the daemon knows that. Keeping a second copy here
  // is how a screen ends up promising a guarantee that is not in force.
  property string vAgent: ""
  property string permissionLevel: "ask"
  property string vPosture: ""
  // Shown because conversation mode fails quietly on a backend that does
  // not remember: the window opens, it listens, it answers, and every turn
  // starts from nothing.
  property bool vRemembers: true
  // Non-empty when an endpoint is configured and is answering instead of
  // the agent chosen in Omarchy's settings.
  property string vOverriding: ""
  // False when the project and permission settings do not reach the running
  // backend, because it acts somewhere we do not control.
  property bool vGoverned: true
  readonly property string projectLabel: {
    var d = String(voice.projectDir).trim()
    // Said in words: a bare "~" read as a stray mark.
    if (d === "" || d === "~") return "your home folder"
    var home = Quickshell.env("HOME") || ""
    if (home !== "" && d.indexOf(home) === 0) return "~" + d.slice(home.length)
    return d
  }
  // The hero reads the live microphone state, including when a typed turn pauses it.
  readonly property string micStatusText: {
    if (vState === "off") return "Microphone muted"
    if (vState === "listening" && !voice.micMuted)
      return voice.openMicOn ? "Open mic listening" : "Waiting for wake phrase"
    var said = String(voice.stateLabel).toLowerCase()
    said = said.charAt(0).toUpperCase() + said.slice(1)
    // An agent answering a typed turn, or a reply still playing (M2).
    return voice.micMuted ? "Microphone paused · " + said : said
  }
  // What the running backend offers, from the daemon (Settings.levelLabel
  // reads the same list: without "edits", the lowest level is Read-only).
  property var vLevels: []
  // The main agent's level in the words of its settings page.
  function levelLabel(level, levels) {
    if (level === "trusted") return "Trust everything"
    if (level === "edits") return "Edits are fine"
    return !levels || levels.length === 0 || levels.indexOf("edits") >= 0 ? "Ask first" : "Read-only"
  }

  readonly property string targetPermission: {
    if (!voice.serviceActive) return ""
    if (voice.typeTarget === "")
      return voice.vGoverned && voice.mainAgent !== "" ? voice.levelLabel(voice.permissionLevel, voice.vLevels) : ""
    // An application agent's level is granted on its tab and is not in the
    // published state: say nothing rather than a voice agent's default.
    if (voice.isApp(voice.typeTarget)) return ""
    var entry = voice.crewEntry(voice.typeTarget)
    if (entry.agent === "endpoint") return ""
    var info = voice.agentDetails.find(function(agent) { return agent && agent.id === voice.typeTarget })
    // As on the Agents page, use the configured level and the backend's available levels.
    return voice.levelLabel(String(entry.level || "ask"), info ? info.levels : null)
  }

  // Permissions are set on the Agents page. The main agent's tooltip keeps
  // the daemon's explanation of what is in force and where.
  readonly property string mainPosture:
    (voice.vGoverned ? "in " + voice.projectLabel + " · " : "")
    + (voice.vPosture !== "" ? voice.vPosture
       : voice.permissionLevel === "trusted" ? "nothing is asked"
       : voice.permissionLevel === "edits" ? "edits without asking, asks for commands"
       : "asks before every change")
    + (voice.vRemembers ? "" : " · does not remember")
    + (voice.vOverriding === "" ? "" : " · instead of " + voice.vOverriding)

  // systemd is the authority on whether the daemon exists; the state file only
  // says what it is doing. Both are needed: a stale state file outlives a
  // crashed daemon, and would otherwise leave the switch stuck on.
  // The daemon is a separate install: the widget arrives with `omarchy
  // plugin add`, the engine behind it is a few hundred megabytes and does
  // not. Rather than show a dead switch, ask.
  property bool engineInstalled: true
  Process {
    id: enginePresent
    command: ["bash", "-c", "command -v agentvoice >/dev/null && echo yes || echo no"]
    stdout: StdioCollector {
      onStreamFinished: {
        var found = String(text).trim() === "yes"
        // An engine that has arrived makes the complaint about it stale, and
        // a message that outlives its cause is its own bug.
        if (found && !voice.engineInstalled) voice.note = ""
        voice.engineInstalled = found
      }
    }
  }
  // The command is set at the call site, which knows the plugin's path.
  Process { id: installer }

  Process {
    id: probe
    command: ["agentvoice", "is-active"]
    stdout: StdioCollector {
      onStreamFinished: voice.probeSaid(String(text).trim() === "yes")
    }
  }

  Timer {
    interval: 2000
    running: true
    repeat: true
    triggeredOnStart: true
    onTriggered: {
      if (!enginePresent.running) enginePresent.running = true
      // Only probe a command that is on PATH. Quickshell logs a warning for
      // every spawn of a missing binary, so a half-removed engine otherwise
      // writes to the journal twice a second for as long as the bar runs --
      // which is how the broken uninstall was found.
      if (voice.engineInstalled) {
        if (!probe.running) probe.running = true
      } else {
        voice.probeSaid(false)
      }
      // A watch never attaches to a file that was not there, and on a first
      // install it is not: the widget arrives with `plugin add`, the daemon
      // minutes later. Without this retry the panel reads "off" from a
      // failed load, the service starts, and the label sits on STARTING
      // until the shell is restarted. Only fires while actually stuck.
      if (voice.serviceActive && voice.vState === "off") stateFile.reload()
    }
  }

  FileView {
    id: stateFile
    path: (Quickshell.env("XDG_RUNTIME_DIR") || "/run/user/1000") + "/agentvoice/state"
    watchChanges: true
    printErrors: false
    // text() is stale inside the change signal, so route every path through
    // reload -> onLoaded and always parse fresh content.
    onFileChanged: { voice.stateWritten(); stateFile.reload() }
    onLoadFailed: { voice.vState = "off"; voice.forgetCards() }
    onLoaded: {
      try {
        var d = JSON.parse(text())
        voice.vState = String(d.state || "off")
        if (d.transcript !== undefined) voice.lastTranscript = String(d.transcript)
        if (d.ms !== undefined) voice.lastMs = Math.round(d.ms)
        if (d.audio_s !== undefined) voice.lastAudioS = d.audio_s
        if (d.latency_ms !== undefined) voice.lastLatencyMs = Math.round(d.latency_ms)
        // Drawn on the panel's level meter; absent when nothing is listening.
        voice.levelDb = d.level_db !== undefined ? d.level_db : -99
        if (d.gate_db !== undefined) voice.gateDb = d.gate_db
        voice.agentLive = (d.live && typeof d.live === "object") ? d.live : ({})
        voice.agentDetails = Array.isArray(d.crew) ? d.crew : []
        voice.readAppState(d)
        voice.typedRefused = voice.vState !== "locked" && d.typed_refused
                             && typeof d.typed_refused.text === "string" ? d.typed_refused.text : ""
        if (voice.vState === "locked") voice.typedSendError = ""
        if (d.reply !== undefined) voice.lastReply = String(d.reply)
        // Only with a reply field: a payload that does not speak about the
        // exchange (a level update) must not blank the kept answer.
        if (d.reply !== undefined)
          voice.lastKept = d.last_reply !== undefined ? String(d.last_reply) : ""
        // A lock takes both lines off at once, here as well as in the
        // daemon: a locked payload carries no text, and a field that is not
        // sent keeps its old value on screen.
        // The cards, whole, every payload: a mark the daemon dropped is gone
        // from the HUD with this parse (plan section 5, finding 3).
        voice.hudCards = Array.isArray(d.cards) ? d.cards : []
        voice.hudFloor = (d.floor && typeof d.floor === "object" && !Array.isArray(d.floor)) ? d.floor : ({})
        voice.hudTalkOver = (d.talk_over && typeof d.talk_over === "object" && !Array.isArray(d.talk_over)) ? d.talk_over : ({})
        // Every payload, whole: absent means nothing to stop, and a locked
        // payload never carries it.
        voice.agentStops = (d.stops && typeof d.stops === "object" && !Array.isArray(d.stops)) ? d.stops : ({})
        if (voice.vState !== "locked") voice.hudCardsPublished = Array.isArray(d.cards)
        if (voice.vState === "locked") {
          voice.lastTranscript = ""
          voice.lastReply = ""
          voice.lastKept = ""
          // And every card with them, at once: a locked payload carries none.
          voice.hudCards = []
          voice.hudFloor = ({})
        }
        // Absent with a single agent, and then cleared rather than kept: a
        // name left over from when there were several would be wrong.
        voice.lastWho = d.who_label !== undefined ? String(d.who_label) : ""
        // A task list with no line yet publishes collab as "": the notice
        // shows then too (Codex review of M2).
        voice.collabLine = d.collab ? String(d.collab)
                         : d.notice ? String(d.notice) : ""
        voice.micMuted = d.muted === true
        // ET: after the mute flag, so a drop for a mute is kept while it holds.
        voice.readTalkDrop(d)
        voice.vWindow = d.window !== undefined ? String(d.window) : ""
        // After vState, on purpose: the HUD reads it when its `busy` turns
        // false, to close a preview without the turn's linger.
        voice.vPreview = d.preview === true
        if (d.agent !== undefined) voice.vAgent = String(d.agent)
        if (d.level !== undefined) voice.permissionLevel = String(d.level)
        if (d.posture !== undefined) voice.vPosture = String(d.posture)
        if (Array.isArray(d.levels)) voice.vLevels = d.levels.map(function(l) { return String(l) })
        if (d.remembers !== undefined) voice.vRemembers = (d.remembers === true)
        if (d.overriding !== undefined) voice.vOverriding = String(d.overriding)
        voice.openMic = (d.open_mic && typeof d.open_mic === "object") ? d.open_mic : ({})
        if (d.governed !== undefined) voice.vGoverned = (d.governed === true)
      } catch (e) {
        voice.vState = "off"
        voice.forgetCards()
        voice.appPublished = []
        voice.appTyping = ""
      }
    }
  }
  // An unreadable state file publishes no application agent: its chips go
  // with it (EP), beside the cards that go in onLoadFailed above.
  Connections {
    target: stateFile
    function onLoadFailed() { voice.appPublished = []; voice.appTyping = "" }
  }

  BarIconButton {
    id: button
    objectName: "barIcon"
    anchors.fill: parent
    bar: voice.bar
    text: voice.icon
    fontFamily: voice.bar ? voice.bar.fontFamily : Style.font.family
    foreground: voice.barIconColor
    tooltipText: voice.opened ? "" : "Agent Voice — " + voice.stateLabel
    // WidgetButton emits pressed(buttonCode); there is no onClicked.
    // A left click always opens the popup, turn or no turn. It used to stop
    // the turn, which meant a click meant to look at what it was doing ended
    // it. The popup's STOP is one more click, and "full stop" and the wake
    // word still stop everything hands-free.
    onPressed: function(buttonCode) {
      if (buttonCode === Qt.RightButton) {
        if (voice.serviceActive) voice.toggleMic()
        else voice.toggleService()
      } else if (buttonCode === Qt.MiddleButton) {
        voice.toggleService()
      } else {
        voice.toggle()
      }
    }
  }

  // A readout while it works, in its own layer-shell surface. Not the panel
  // below: that one is a KeyboardPanel and takes keyboard focus on every open,
  // which for a hands-free interface would mean roughly 25 seconds of typing
  // going to a status display after every utterance.
  // This widget's own screen: the bar it sits in has one per monitor.
  // `var`: QsWindow.window is typed QObject, and qmllint cannot see a
  // screen on that.
  readonly property var ownWindow: voice.QsWindow.window
  readonly property string screenName: voice.ownWindow && voice.ownWindow.screen
                                       ? String(voice.ownWindow.screen.name || "") : ""
  // Which bar's HUD shows a readout (Hud.chooseScreen): the monitor chosen
  // in Other settings (hudMonitor), else the focused output
  // when a bar is there, else the first, by name, so every widget picks the
  // same one. "" with a single bar: there is nothing to choose between.
  function readoutScreen() {
    var peers = voice.bar && typeof voice.bar.moduleWidgets === "function"
                ? voice.bar.moduleWidgets(voice.moduleName) : [voice]
    var names = []
    for (var i = 0; i < peers.length; i++) {
      var n = peers[i] && peers[i].screenName !== undefined ? String(peers[i].screenName) : ""
      if (n !== "" && names.indexOf(n) < 0) names.push(n)
    }
    if (names.length < 2) return ""
    // The monitor chosen in Other settings, while it is connected.
    var chosen = String(voice.pref("hudMonitor", "") || "")
    if (chosen !== "" && names.indexOf(chosen) >= 0) return chosen
    var focused = voice.bar && typeof voice.bar.focusedScreenName === "function"
                  ? String(voice.bar.focusedScreenName() || "") : ""
    return names.indexOf(focused) >= 0 ? focused : names.sort()[0]
  }

  Hud {
    id: readout
    bar: voice.bar
    screen: voice.ownWindow ? voice.ownWindow.screen : null
    chooseScreen: voice.readoutScreen
    fontFamily: voice.fontFamily
    enabled: voice.serviceActive && voice.setting("hud", true) === true
    lingerMs: voice.setting("hudLingerMs", 2000)
    vState: voice.vState
    stateLabel: voice.stateLabel
    icon: voice.icon
    accent: voice.barIconColor
    // Straight through. The daemon clears both at the wake word now, so there
    // is nothing here to paper over -- and the version that did only blanked
    // the transcript, which left the previous *answer* on screen while it
    // listened for the next question.
    transcript: voice.lastTranscript
    reply: voice.lastReply
    who: voice.lastWho
    collab: voice.collabLine
    // phase M3: the previous answer while this turn has none (hudKeepReply),
    // the size, the edge it sits at and its text size.
    keptReply: voice.keepReply ? voice.lastKept : ""
    locked: voice.readoutLocked
    position: voice.pref("hudPosition", "top") === "bottom" ? "bottom" : "top"
    textScale: voice.readoutScale
    preview: voice.vPreview
    // A click on the readout opens the whole conversation -- the answer to
    // "the popup is too small" for anything longer than a glance.
    onOpenConversation: conversation.running = true
    stoppable: voice.vTurnRunning
    onStopTurn: voice.stopTurn()
    // A card's own controls (M5): the same three functions as the popup's
    // buttons under the agent chips.
    onStopAgent: function(agentId) { voice.stopAgent(agentId) }
    onOpenAgentChat: function(agentId) { voice.openAgentChat(agentId) }
    onReviewRequest: function(cardId) { voice.reviewRequest(cardId) }
    talkOver: voice.hudTalkOver
    tour: voice.tourSurface === "hud" ? voice.tourStep.id : ""
    // multi-agent M2: a card per agent, in the order they arrived.
    cards: voice.hudCards
    floor: voice.hudFloor
    layout: voice.hudLayout
    crewCount: voice.agentDetails.length
    cardsPublished: voice.hudCardsPublished
  }

  // --- the tour's stops on the bar, the popup and the readout (W2) ---------------
  // The tour (ui/TourSteps.js) is eighteen stops across four surfaces. The
  // settings overlay draws its own (Settings.qml); this widget draws the
  // bar's (stop 2), the popup's (3 to 5) and the readout's (6 and 7).
  //
  // The overlay hands one over by writing it into the marker,
  // $XDG_STATE_HOME/agentvoice/tour.json, and closing. The widget on the
  // screen readouts go to takes it up -- but only a marker written just now
  // (TourSteps.fresh): a tour a shell restart cut off must not come back
  // over the desktop by itself, and About offers to resume it instead. The
  // next stop that is the overlay's goes back by summoning it with
  // {"tour": id}. Like the overlay's stops, nothing here writes a setting:
  // the bar icon, Mute, the switches and Stop are lit, and the person
  // decides whether to touch them.
  readonly property string stateHome: Quickshell.env("XDG_STATE_HOME")
                                      || ((Quickshell.env("HOME") || "") + "/.local/state")
  readonly property string tourPath: voice.stateHome + "/agentvoice/tour.json"
  readonly property var tourSurfaces: ["bar", "popup", "hud"]
  readonly property var tourAll: ["overlay", "bar", "popup", "hud"]
  // The stop on show here, or -1.
  property int tourIndex: -1
  property var tourSeen: ({})
  property bool tourHeard: false
  readonly property var tourStep: voice.tourIndex >= 0 ? TourSteps.STEPS[voice.tourIndex] : null
  readonly property string tourSurface: voice.tourStep ? String(voice.tourStep.surface) : ""
  readonly property var tourView: voice.guideMode ? GuideView.view(voice.guideLight, { running: voice.guideRunning })
      : voice.tourStep ? TourSteps.filled(voice.tourStep, { name: voice.mainLabel, phrase: voice.activePhrase }) : null
  // Stop 6 waits for a real wake: whether one can come, said up front.
  readonly property var tourChecks: !voice.guideMode && voice.tourStep && voice.tourStep.id === "try-it"
      ? TourSteps.wakeChecks({ service: voice.serviceActive, state: voice.vState, muted: voice.micOff }) : []
  property var tourItems: []
  property string tourNote: ""

  FileView {
    id: tourFile
    path: voice.tourPath
    printErrors: false
    watchChanges: true
    property bool retried: false
    onFileChanged: reload()
    onLoaded: voice.tourRead(TourSteps.parseMarker(text()))
    onSaveFailed: if (!retried) { retried = true; tourDir.running = true }
  }
  property string tourPending: ""
  Process {
    id: tourDir
    command: ["mkdir", "-p", voice.tourPath.replace(/\/[^\/]*$/, "")]
    onExited: if (voice.tourPending !== "") tourFile.setText(voice.tourPending)
  }
  function tourSave(status, id) {
    voice.tourPending = TourSteps.marker(status, id, new Date().toISOString(),
                                         TourSteps.seenIds(voice.tourSeen), voice.tourHeard)
    tourFile.setText(voice.tourPending)
  }
  // The marker changed. A stop of ours handed over just now is taken up by
  // the widget readouts go to; one of ours on show that the marker has moved
  // away from (the overlay ended it, About restarted it) is let go.
  function tourRead(m) {
    if (voice.guideMode) return
    var i = TourSteps.indexOf(m.step)
    var ours = m.status === "open" && i >= 0 && voice.tourSurfaces.indexOf(TourSteps.STEPS[i].surface) >= 0
    if (voice.tourIndex >= 0) {
      if (!ours) voice.tourIndex = -1
      return
    }
    if (!ours || !TourSteps.fresh(m, Date.now())) return
    var target = voice.readoutScreen()
    if (target !== "" && target !== voice.screenName) return
    voice.tourSeen = TourSteps.seenMap(m.seen)
    voice.tourHeard = m.heard === true
    voice.tourShow(i)
  }
  function tourShow(i) {
    var st = TourSteps.STEPS[i]
    var seen = {}
    for (var k in voice.tourSeen) seen[k] = voice.tourSeen[k]
    seen[st.id] = true
    voice.tourSeen = seen
    voice.tourItems = []
    voice.tourNote = ""
    voice.tourIndex = i
    voice.tourSave("open", st.id)
    // The popup is open for its own stops and shut for the others: the
    // index moves first, so shutting it is not taken for the person
    // closing it (tourOpened).
    if (st.surface === "popup") { if (!voice.opened) voice.open() }
    else if (voice.opened) voice.close()
    if (st.surface === "popup") voice.tourFind()
  }
  function tourNext() {
    if (voice.tourIndex < 0 || voice.guideMode) return
    var j = TourSteps.step(voice.tourIndex, 1, voice.tourAll)
    if (j < 0) voice.tourEnd()
    else voice.tourGo(j)
  }
  function tourBack() {
    if (voice.tourIndex < 0 || voice.guideMode) return
    var j = TourSteps.step(voice.tourIndex, -1, voice.tourAll)
    if (j >= 0) voice.tourGo(j)
  }
  // The card's main key. Stop 2 says "click it", so Enter does what the
  // click does: open the popup, which moves the tour on (tourOpened).
  function tourPrimary() {
    if (voice.guideMode) return
    if (voice.tourStep && voice.tourStep.advance === "click") voice.open()
    else voice.tourNext()
  }
  function tourGo(j) {
    var st = TourSteps.STEPS[j]
    if (st.surface !== "overlay") { voice.tourShow(j); return }
    // The overlay's: hand it back, with what was seen for the last card.
    var seen = TourSteps.seenIds(voice.tourSeen)
    voice.tourIndex = -1
    voice.tourSave("open", st.id)
    voice.summon({ page: String(st.page || "overview"), tour: st.id, seen: seen, heard: voice.tourHeard })
  }
  function tourEnd() {
    if (voice.guideMode) { voice.guideHide(); return }
    if (voice.tourIndex < 0) return
    var id = voice.tourStep.id
    voice.tourIndex = -1
    voice.tourSave("ended", id)
  }
  // Stop 2 moves on when the popup opens, by a click on the lit icon or by
  // Enter; the popup closed some other way during its own stops (Escape on
  // a lit control, the keybind) is the person leaving the tour.
  function tourOpened() {
    if (voice.tourIndex < 0) return
    if (voice.guideMode) {
      if (!voice.opened && voice.tourSurface === "popup") voice.guideHide()
      return
    }
    if (voice.opened && voice.tourStep.id === "bar-icon") voice.tourNext()
    else if (!voice.opened && voice.tourSurface === "popup") voice.tourEnd()
  }
  // A lock ends it, as it does on the overlay. Stop 6 moves on by itself
  // when a wake is heard; Skip is on its card from the start.
  onVStateChanged: {
    if (voice.tourIndex < 0) return
    if (voice.guideMode) {
      if (voice.vState === "locked") voice.guideHide()
      return
    }
    if (voice.vState === "locked") voice.tourEnd()
    else if (voice.vState === "capture" && voice.tourStep.id === "try-it") {
      voice.tourHeard = true
      voice.tourNext()
    }
  }

  // The popup's lit controls, by objectName. The popup builds its contents
  // the first time it opens, so they are looked for again while its stop
  // is up.
  function tourNamed(item, name) {
    if (!item) return null
    if (item.objectName === name) return item
    var kids = item.children || []
    for (var i = 0; i < kids.length; i++) {
      var hit = voice.tourNamed(kids[i], name)
      if (hit) return hit
    }
    return null
  }
  function tourShownItem(it) {
    for (var a = it; a; a = a.parent) if (a.visible === false) return false
    return true
  }
  function tourFind() {
    var st = voice.tourStep
    if (!st || st.surface !== "popup") return
    var found = []
    for (var i = 0; i < st.targets.length; i++) {
      var hit = null
      for (var a = 0; a < st.targets[i].length && !hit; a++) {
        var it = voice.tourNamed(panel.loadedContent, String(st.targets[i][a]))
        if (it && voice.tourShownItem(it)) hit = it
      }
      if (hit) found.push(hit)
    }
    var same = found.length === voice.tourItems.length
    for (var f = 0; same && f < found.length; f++) same = found[f] === voice.tourItems[f]
    if (!same) voice.tourItems = found
    voice.tourNote = found.length === st.targets.length ? ""
                     : !voice.serviceActive ? "Part of this shows only while the voice service is on."
                     : "Part of this is not on screen right now."
  }
  Timer {
    interval: 200
    repeat: true
    running: voice.tourSurface === "popup" && voice.opened
    onTriggered: voice.tourFind()
  }

  // The popup's window, and its card in it: the mark covers the one and
  // its card goes beside the other.
  readonly property Item popupRoot: {
    var it = panel.loadedContent
    while (it && it.parent) it = it.parent
    return it
  }
  readonly property Item popupCard: {
    var it = panel.loadedContent
    while (it && it.parent && it.parent.parent) it = it.parent
    return it
  }
  TourMark {
    id: popupMark
    parent: voice.popupRoot
    anchors.fill: parent
    z: 100
    visible: voice.tourSurface === "popup" && voice.opened && parent !== null
    view: voice.tourView
    stopKey: voice.tourSurface === "popup" ? String(voice.tourIndex) : ""
    targets: voice.tourItems
    index: Math.max(0, voice.tourIndex)
    total: TourSteps.count()
    lane: voice.popupCard
    note: voice.tourNote
    fontFamily: voice.fontFamily
    onNext: voice.tourNext()
    onBack: voice.tourBack()
    onEnd: voice.tourEnd()
    onEndGuide: voice.guideEnd()
  }

  // Stop 2's legend: the icon as the bar draws it in each state.
  function tourGlyph(kind) {
    if (kind === "hearing") return { text: "\u{f044a}", color: voice.bar ? voice.bar.urgent : Commons.Color.urgent }
    if (kind === "idle") return { text: "\u{f036c}", color: voice.barForeground }
    return { text: "\u{f036d}", color: Qt.darker(voice.barForeground, 1.55) }
  }
  // Where the lit thing is on the screen, for the layer below: the bar icon
  // from the bar's own window, the readout's parts from the readout.
  function tourLocate() {
    var st = voice.tourStep
    if (!st) return []
    if (st.surface === "hud") {
      var out = []
      for (var i = 0; i < st.targets.length; i++) {
        var it = readout.tourItem(String(st.targets[i][0]))
        var r = it && it.visible ? readout.screenRect(it) : null
        if (r) out.push(r)
      }
      return out
    }
    var w = voice.ownWindow
    if (!w || !w.contentItem) return []
    var p = button.mapToItem(w.contentItem, 0, 0)
    var sw = w.screen ? w.screen.width : 0, sh = w.screen ? w.screen.height : 0
    var pos = voice.bar && voice.bar.position ? String(voice.bar.position) : "top"
    var ox = pos === "right" ? sw - w.width : 0
    var oy = pos === "bottom" ? sh - w.height : 0
    return [{ x: ox + p.x, y: oy + p.y, width: button.width, height: button.height }]
  }
  // The readout as a whole, which the card goes below on its stops.
  function tourClear() {
    return voice.tourSurface === "hud" ? readout.screenRect(readout.tourItem("hudReadout")) : null
  }
  TourLayer {
    screen: voice.ownWindow ? voice.ownWindow.screen : null
    shown: voice.tourSurface === "bar" || voice.tourSurface === "hud"
    view: voice.tourView
    stopKey: shown ? String(voice.tourIndex) : ""
    index: Math.max(0, voice.tourIndex)
    total: TourSteps.count()
    locate: voice.tourLocate
    glyphFor: voice.tourGlyph
    clearOf: voice.tourClear
    checks: voice.tourChecks
    fontFamily: voice.fontFamily
    onNext: voice.tourPrimary()
    onBack: voice.tourBack()
    onEnd: voice.tourEnd()
    onEndGuide: voice.guideEnd()
  }

  // --- what the Guide points at on the bar, the popup and the readout (W4) -------
  // The daemon publishes what the Guide lit in guide.json (Settings.qml
  // says how it is judged). A stop of the bar's, the popup's or the
  // readout's is drawn here, by the same marks as the tour's, with the
  // Guide's card: no stepping through, no marker written, Hide to take it
  // away. Only on the screen readouts go to, as the tour's stops are.
  property bool guideMode: false
  property var guideLight: null
  // W5: a Guide run under way (its session in guide.json): the cards say
  // End guide, and the readout says it is listening for it.
  property bool guideRunning: false
  Process { id: guideEnder; command: ["agentvoice", "guide", "end"] }
  function guideEnd() { guideEnder.running = true }
  // "" until the file is first read; then the daemon's "pid:count".
  property string guideSeq: "-"
  FileView {
    id: guideFile
    path: (Quickshell.env("XDG_RUNTIME_DIR") || "/run/user/1000") + "/agentvoice/guide.json"
    printErrors: false
    watchChanges: true
    onFileChanged: reload()
    onLoaded: voice.guideRead(GuideView.parse(text()))
    onLoadFailed: voice.guideRead(GuideView.parse(""))
  }
  function guideRead(g) {
    if (g.seq === voice.guideSeq) return
    var first = voice.guideSeq === "-"
    voice.guideSeq = g.seq
    voice.guideRunning = !!(g.session && g.session.active)
    // A file left from before the shell started is not a new pointing.
    if (first) return
    var light = g.light
    var ours = light && voice.tourSurfaces.indexOf(light.surface) >= 0
               && String(light.id).indexOf("stop:") === 0
    if (!ours) { if (voice.guideMode) voice.guideHide(); return }
    var target = voice.readoutScreen()
    if (target !== "" && target !== voice.screenName) return
    var i = TourSteps.indexOf(String(light.id).slice(5))
    if (i < 0) return
    // The tour and the Guide cover the same ground: one at a time.
    if (voice.tourIndex >= 0 && !voice.guideMode) voice.tourEnd()
    voice.guideLight = light
    voice.guideMode = true
    voice.tourItems = []
    voice.tourNote = ""
    voice.tourIndex = i
    if (light.surface === "popup") { if (!voice.opened) voice.open() }
    else if (voice.opened) voice.close()
    if (light.surface === "popup") voice.tourFind()
  }
  function guideHide() {
    voice.guideMode = false
    voice.guideLight = null
    voice.tourIndex = -1
    voice.tourItems = []
  }

  // --- what the popup adds -----------------------------------------------------
  // The popup used to show a switch, a state line and the last thing heard,
  // with "settings" and "conversation" as two caption-sized words in the
  // corner: nothing to change, nothing to pick, and no sign of which of your
  // agents was doing what. Now: the microphone level, a stop button big
  // enough to find in a hurry, the agent picker and the switches people flip
  // day to day. Everything else stays in
  // the overlay -- the main agent's permission level included since M3: it
  // is set per agent, on the Agents page, and the popup's copy was a second
  // way to promote an agent to "trusted" (feedback item 2, bug D).

  property real levelDb: -99
  // The gate in use, when it follows the room; see Settings.gateInForce.
  property real gateDb: NaN
  // name -> what that agent is doing, with more than one agent.
  property var agentLive: ({})
  property var agentDetails: []

  // One copy of the settings for the popup's own controls, so a switch shows
  // its new position the moment it is clicked instead of after shell.json
  // comes back (ui/SettingsStore). Reads fall through to the bar's own
  // `settings` until the store has loaded.
  SettingsStore { id: store }
  function pref(key, fallback) {
    return store.loaded ? store.get(key, fallback) : voice.setting(key, fallback)
  }

  // Omarchy's default agent, from the file `omarchy default agent` writes,
  // so the main agent has a name while the service is stopped.
  property string defaultAgent: ""
  FileView {
    id: defaultAgentFile
    path: voice.configHome + "/omarchy/defaults/agent"
    watchChanges: true
    printErrors: false
    onFileChanged: defaultAgentFile.reload()
    onLoaded: voice.defaultAgent = String(text()).trim()
    onLoadFailed: voice.defaultAgent = ""
  }
  // What the daemon runs, else what it will run: its own choice, else Omarchy's.
  readonly property string mainAgent: vAgent !== "" ? vAgent
                                      : (String(pref("mainProgram", "")) || defaultAgent)
  // As the settings name them; the same list as Settings.programOptions.
  function programLabel(value) {
    var names = { claude: "Claude Code", codex: "Codex", gemini: "Gemini",
                  agy: "Antigravity", copilot: "Copilot",
                  endpoint: "Endpoint" }
    return names[value] || value
  }
  readonly property bool usingEndpoint: String(pref("endpointUrl", "")) !== ""
                                        && String(pref("endpointModel", "")) !== ""
  // Agents switched off on their card have no chip here: they can't be
  // woken, so offering them would be offering nothing.
  readonly property var crew: {
    var v = pref("voiceAgents", [])
    return Array.isArray(v) ? v.filter(function(a) { return (a || {}).enabled !== false }) : []
  }
  // As Settings.agentId / agentLabel: ids for lookups, names for reading.
  function agentId(a) {
    var raw = typeof (a || {}).id === "string" ? a.id.trim() : ""
    if (/^[a-z0-9][a-z0-9-]{0,47}$/.test(raw) && raw !== "main") return raw
    var slug = String((a || {}).name || "").toLowerCase().replace(/[^a-z0-9]+/g, "-")
                 .replace(/^-+|-+$/g, "").slice(0, 48).replace(/-+$/g, "")
    return slug === "main" ? "agent-main" : slug
  }
  function capitalised(phrase) {
    return String(phrase || "").split(" ").map(function(w) {
      return w.charAt(0).toUpperCase() + w.slice(1) }).join(" ")
  }
  function cleanLabel(text) {
    return String(text || "").replace(/\s+/g, " ").replace(/[\u0000-\u001f\u007f]/g, "").trim().slice(0, 40).trim()
  }
  function agentLabel(a) {
    return cleanLabel((a || {}).label) || capitalised(String((a || {}).name || ""))
  }
  function crewEntry(id) {
    for (var i = 0; i < voice.crew.length; i++)
      if (voice.agentId(voice.crew[i]) === id) return voice.crew[i]
    return ({})
  }
  readonly property string mainLabel: cleanLabel(pref("mainName", "")) || capitalised(voice.activePhrase)

  function agentState(name) {
    if (!voice.serviceActive) return "off"
    var live = voice.agentLive || {}
    // By id; "" is the main agent, which has its own entry with several.
    if (live[name] !== undefined) return String(live[name])
    if (name === "" && Object.keys(live).length === 0) {
      if (vState === "thinking" || vState === "speaking" || vState === "transcribing") return vState
    }
    if (vState === "locked" || vState === "off" || vState === "yielded") return "paused"
    return "idle"
  }

  // The four switches flipped day to day. Each is also on its page in the
  // overlay; these write the same keys through the same store.
  readonly property var quickToggles: [
    { key: "speakReplies",     label: "Speak replies",      fallback: true },
    { key: "hud",              label: "Readout",            fallback: true },
    { key: "chimes",           label: "Chimes",             fallback: true },
    { key: "bargeOnHeadset",   label: "Headset interrupt",  fallback: true }
  ]

  // The application agents are seldom used, so they fold to one line (the
  // person, 2026-12-22): a single "Application agents · N ▾" chip that
  // unfolds every one of them (and then folds them again). Folded, the
  // picked one and any with a Stop to show stay beside it, so a running
  // turn or the agent the Type line names is never hidden.
  property bool appsUnfolded: false
  readonly property bool appsFold: voice.appKeys.length > 0
  readonly property var appShown: {
    var keys = voice.appKeys
    if (voice.appsUnfolded) return keys
    return keys.filter(function(k) { return k === voice.typeTarget || voice.chipStop(k) !== "" })
  }
  function toggleAppsFold() {
    if (!voice.appsFold) return
    // Unfolding puts the cursor on the first chip it brought, so the next
    // Down is the one after it, not a trip back up from the end.
    if (!voice.appsUnfolded) {
      var next = voice.appKeys.filter(function(k) { return voice.appShown.indexOf(k) < 0 })[0]
      if (next !== undefined && voice.cursorActive) voice.cursorName = "agent:" + next
    } else if (voice.cursorActive) {
      voice.cursorName = "apps-more"
    }
    voice.appsUnfolded = !voice.appsUnfolded
  }

  // --- keyboard ---------------------------------------------------------------
  // One cursor over the actionable things, in reading order, the way
  // Omarchy's own panels move: j/k or the arrows, Enter to act, Esc to close.
  property bool cursorActive: false
  property int cursor: 0
  // What the cursor is on, by name: when a control comes or goes above it
  // (STOP appearing as a turn starts, an agent's Stop as it finishes) the
  // cursor stays on the same control rather than on whatever slid under it.
  property string cursorName: ""
  // The agent the chat and request icons act on: the one the Type field
  // beside them names (the chip picked), so the line never says one agent
  // and opens another's.
  readonly property string targetId: typeTarget === "" ? "main" : typeTarget
  readonly property string targetCard: voice.approvalCard(voice.typeTarget)
  readonly property var targets: {
    // The header: the picked agent's chats, the settings, then the switch.
    var out = []
    out.push("agent-chat")
    out.push("agent-settings")
    if (voice.engineInstalled) out.push("service")
    if (voice.serviceActive) out.push("openmic", "mic")
    if (voice.engineInstalled) {
      // STOP, in the agents' header, while there is something to stop.
      if (voice.serviceActive && voice.vTurnRunning) out.push("stop")
      for (var c = 0; c < voice.agentKeys.length; c++) {
        var key = voice.agentKeys[c]
        out.push("agent:" + key)
        // Its Stop, right after its chip, while it has one: the turn's, or
        // the smaller one for background work left running.
        var stop = voice.chipStop(key)
        if (stop === "turn") out.push("agent-stop:" + key)
        else if (stop === "background") out.push("agent-bgstop:" + key)
        else out.push("agent-talk:" + key)
      }
      // The application agents' chips, as drawn: folded to the ones kept in
      // sight, with the fold chip last.
      for (var a = 0; a < voice.appShown.length; a++) {
        var akey = voice.appShown[a]
        out.push("agent:" + akey)
        var astop = voice.chipStop(akey)
        if (astop === "turn") out.push("agent-stop:" + akey)
        else if (astop === "background") out.push("agent-bgstop:" + akey)
        else out.push("agent-talk:" + akey)
      }
      if (voice.appsFold) out.push("apps-more")
      // The Type field's line, in reading order: the field, then its
      // agent's request while one waits. Not the field while typing to the
      // picked agent is refused: the line says why instead.
      if (voice.serviceActive && !voice.typingRefused) out.push("type")
      if (voice.targetCard !== "") out.push("agent-review")
    }
    for (var i = 0; i < voice.quickToggles.length; i++) out.push("toggle:" + voice.quickToggles[i].key)
    if (voice.engineInstalled && voice.lastHasText) out.push("more")
    return out
  }
  function cursorOn(name) { return voice.cursorActive && voice.targets[voice.cursor] === name }
  function moveCursor(d) {
    if (!voice.cursorActive) {
      voice.cursorActive = true
    } else {
      voice.cursor = Math.max(0, Math.min(voice.targets.length - 1, voice.cursor + d))
    }
    voice.cursorName = String(voice.targets[voice.cursor] || "")
  }
  function activate(name) {
    if (name === "service") voice.toggleService()
    else if (name === "mic") voice.toggleMic()
    else if (name === "stop") voice.stopTurn()
    else if (name === "openmic") voice.toggleOpenMic()
    else if (name === "more") voice.lastExpanded = !voice.lastExpanded
    else if (name === "agent-settings") voice.openSettings()
    else if (name.indexOf("agent-stop:") === 0) voice.pressChipStop(name.slice(11))
    else if (name.indexOf("agent-bgstop:") === 0) voice.pressChipStop(name.slice(13))
    else if (name.indexOf("agent-talk:") === 0) voice.talkTo(name.slice(11))
    else if (name === "agent-chat") voice.openAgentChat(voice.targetId)
    else if (name === "agent-review") voice.reviewRequest(voice.targetCard)
    else if (name === "apps-more") voice.toggleAppsFold()
    else if (name.indexOf("agent:") === 0) voice.pickAgent(name.slice(6))
    else if (name.indexOf("toggle:") === 0) {
      var key = name.slice(7)
      var toggle = voice.quickToggles.find(function(item) { return item.key === key })
      if (toggle) store.set(key, voice.pref(key, toggle.fallback) !== true)
    }
  }
  onTargetsChanged: {
    var at = cursorName !== "" ? targets.indexOf(cursorName) : -1
    if (at >= 0) {
      cursor = at
    } else {
      if (cursor >= targets.length) cursor = Math.max(0, targets.length - 1)
      // The control it was on went: it is on whatever is there now, by name
      // too, so the old one coming back (an agent busy again) does not take
      // the cursor back to it unasked, under a waiting Enter.
      cursorName = String(targets[cursor] || "")
    }
  }
  onOpenedChanged: {
    if (!opened) { cursorActive = false; cursorName = ""; lastExpanded = false; appsUnfolded = false; refuseTalk("", "") }
    voice.tourOpened()
  }

  // Open the overlay, on a page: {"page": "agents", "agent": "sarah"}.
  function summon(payload) {
    summoner.command = ["omarchy-shell", "shell", "summon", "duaneoca.agentvoice",
                        JSON.stringify(payload || {})]
    summoner.running = true
    voice.close()
  }

  // The header's gear: the settings from the top, on Overview, as the old
  // "All settings" footer did. One agent's settings are a click away there.
  function openSettings() {
    voice.summon({})
  }

  component SectionLabel: PanelSectionHeader {
    foreground: voice.fg
    fontFamily: voice.fontFamily
  }

  // A switch tile: check and fill when on.
  component QuickToggle: Button {
    property string key: ""
    property bool on: false
    selected: on
    bordered: true
    iconText: on ? "✓" : ""
    focusable: false
    Accessible.role: Accessible.CheckBox
    Accessible.name: text
    Accessible.checked: on
    Accessible.onToggleAction: clicked()
    foreground: voice.fg
    fontFamily: voice.fontFamily
  }

  // An agent's chip: one box, the grid's cell, the same size picked or not
  // and busy or not. The name in the middle, always: the room the Stop
  // takes on the right is kept on the left as well, busy or not, so the
  // name does not move when a turn starts. While the agent has something to
  // stop, its Stop sits in that room -- a red square for its turn and
  // queued work, a hollow one once only its background work is left. The
  // Button draws the box and its states (the keyboard cursor, hover,
  // picked) and takes the click that picks the agent; the name is drawn
  // here rather than as the Button's label, and with no tick and no bold
  // the picked chip is not taller or wider than the rest: being picked is
  // the fill and the accent-coloured name.
  component AgentChip: Item {
    id: chip
    required property string agentKey
    readonly property var entry: voice.crewEntry(agentKey)
    // An application agent's chip (EP): its label, phrase and listening
    // from the published state, never from the settings.
    readonly property bool app: voice.isApp(agentKey)
    readonly property var appInfo: app ? voice.appEntry(agentKey) : ({})
    readonly property string status: voice.agentState(agentKey)
    readonly property string agentName: voice.labelFor(agentKey)
    readonly property string stopKind: voice.chipStop(agentKey)
    readonly property bool picked: voice.typeTarget === agentKey
    implicitHeight: chipButton.implicitHeight
    height: implicitHeight

    Button {
      id: chipButton
      anchors.fill: parent
      // An empty label, sized by a hidden caption: the box is as tall as
      // every other chip's, picked or not.
      text: " "
      bordered: true
      selected: chip.picked
      hasCursor: voice.cursorOn("agent:" + chip.agentKey)
      foreground: voice.fg
      fontFamily: voice.fontFamily
      fontSize: Style.font.caption
      horizontalPadding: Style.space(3)
      tooltipText: chip.agentKey === ""
                   ? voice.mainLabel + " · " + chip.status + " · Wake phrase: " + voice.activePhrase
                     + (voice.usingEndpoint ? " · Endpoint" : " · " + (voice.programLabel(voice.mainAgent) || "No agent"))
                     + (voice.serviceActive && voice.mainAgent !== "" ? " · " + voice.mainPosture : "")
                   : chip.app
                   ? chip.agentName + " · " + chip.status + " · Application agent · "
                     + voice.listenNote(chip.appInfo)
                     + (chip.appInfo.problem ? " · Can't run now: " + chip.appInfo.problem : "")
                     + (chip.appInfo.alsoLoads ? "\n" + voice.alsoLoadsLines(chip.appInfo.alsoLoads) : "")
                   : chip.agentName + " · " + chip.status + " · Wake phrase: " + String(chip.entry.name || "")
                     + " · " + voice.programLabel(String(chip.entry.agent || "claude"))
      Accessible.role: Accessible.RadioButton
      Accessible.name: chip.agentName
      Accessible.description: tooltipText
      Accessible.checked: selected
      Accessible.onPressAction: clicked()
      onClicked: voice.pickAgent(chip.agentKey)
    }

    // The room kept on each side of the name: the Stop and a gap either side.
    readonly property real stopRoom: stopBox.width + Style.space(3) * 2

    Text {
      id: chipName
      anchors.left: parent.left
      anchors.right: parent.right
      anchors.leftMargin: chip.stopRoom
      anchors.rightMargin: chip.stopRoom
      anchors.verticalCenter: parent.verticalCenter
      horizontalAlignment: Text.AlignHCenter
      elide: Text.ElideRight
      text: chip.agentName
      textFormat: Text.PlainText
      color: chip.picked ? Commons.Color.accent : voice.fg
      font.family: voice.fontFamily
      font.pixelSize: Style.font.caption
    }

    // The Stop, inside the box: its own MouseArea over the Button's, so a
    // click here is the Stop and does not pick the chip. In the cursor right
    // after the chip ("agent-stop:" or "agent-bgstop:" + its key), named for
    // a screen reader, and pressed through the one pressChipStop().
    Rectangle {
      id: stopBox
      readonly property bool background: chip.stopKind === "background"
      readonly property bool hasCursor: voice.cursorOn((background ? "agent-bgstop:" : "agent-stop:") + chip.agentKey)
      visible: chip.stopKind !== ""
      anchors.right: parent.right
      anchors.rightMargin: Style.space(3)
      anchors.verticalCenter: parent.verticalCenter
      height: Math.round(Style.font.caption * 1.4)
      width: height
      radius: Style.cornerRadius
      color: hasCursor || stopMouse.containsMouse ? Qt.rgba(voice.urgent.r, voice.urgent.g, voice.urgent.b, 0.22)
                                                  : "transparent"
      border.width: hasCursor ? 1 : 0
      border.color: voice.urgent
      // Filled for a turn, hollow for background work: the same place and
      // size, so the chip does not change shape between the two.
      Rectangle {
        anchors.centerIn: parent
        width: Math.round(parent.height * 0.5)
        height: width
        color: stopBox.background ? "transparent" : voice.urgent
        border.width: stopBox.background ? Math.max(1, Math.round(width / 6)) : 0
        border.color: voice.urgent
      }
      MouseArea {
        id: stopMouse
        anchors.fill: parent
        hoverEnabled: true
        cursorShape: Qt.PointingHandCursor
        onClicked: voice.pressChipStop(chip.agentKey)
      }
      PanelToolTip {
        visible: stopMouse.containsMouse
        text: stopBox.background ? chip.agentName + "'s background work is still running. Stop it…"
                                  : "Stop " + chip.agentName + ": its turn and the work it queued. The others carry on."
        fontFamily: voice.fontFamily
      }
      Accessible.role: Accessible.Button
      Accessible.name: stopBox.background ? "Stop " + chip.agentName + "'s background work"
                                           : "Stop " + chip.agentName
      Accessible.onPressAction: voice.pressChipStop(chip.agentKey)
    }

    // Talk (ET), in the Stop's place and at its size whenever the agent
    // has nothing to stop, so the chip never changes shape: a microphone,
    // quiet until pointed at. While a Talk would open nothing (the service
    // off, the screen locked, the microphone lent or muted) it is fainter
    // and its tooltip says why; pressing it says so under the chips. Its
    // own MouseArea, as the Stop's: a click here is the Talk and does not
    // pick the chip a second time. In the cursor right after the chip
    // ("agent-talk:" + its key), and pressed through the one talkTo().
    Rectangle {
      id: talkBox
      readonly property bool hasCursor: voice.cursorOn("agent-talk:" + chip.agentKey)
      readonly property bool blocked: voice.talkBlock !== ""
      visible: chip.stopKind === ""
      anchors.right: parent.right
      anchors.rightMargin: Style.space(3)
      anchors.verticalCenter: parent.verticalCenter
      height: stopBox.height
      width: stopBox.width
      radius: Style.cornerRadius
      color: hasCursor || talkMouse.containsMouse ? Qt.rgba(voice.fg.r, voice.fg.g, voice.fg.b, 0.14)
                                                  : "transparent"
      border.width: hasCursor ? 1 : 0
      border.color: voice.fg
      Text {
        anchors.centerIn: parent
        text: "\u{f036c}"
        textFormat: Text.PlainText
        color: talkBox.hasCursor || talkMouse.containsMouse ? voice.fg : voice.dim
        opacity: talkBox.blocked ? 0.5 : 1.0
        font.family: voice.fontFamily
        font.pixelSize: Math.round(parent.height * 0.72)
      }
      MouseArea {
        id: talkMouse
        anchors.fill: parent
        hoverEnabled: true
        cursorShape: Qt.PointingHandCursor
        onClicked: voice.talkTo(chip.agentKey)
      }
      PanelToolTip {
        visible: talkMouse.containsMouse
        text: talkBox.blocked ? voice.talkWords(voice.talkBlock, chip.agentKey)
                              : "Talk to " + chip.agentName + " now: it listens for what you say next, no wake phrase needed"
        fontFamily: voice.fontFamily
      }
      Accessible.role: Accessible.Button
      Accessible.name: "Talk to " + chip.agentName
      Accessible.description: talkBox.blocked ? voice.talkWords(voice.talkBlock, chip.agentKey) : ""
      Accessible.onPressAction: voice.talkTo(chip.agentKey)
    }
  }

  // The popup's loaded contents, for bench/preview to find a control in.
  function popupContent() { return panel.loadedContent }

  // Whether Last heard has anything to unfold.
  readonly property bool lastHasText: voice.lastTranscript !== "" || voice.readoutReply !== ""

  KeyboardPanel {
    id: panel
    anchorItem: button
    owner: voice
    bar: voice.bar
    open: voice.opened
    focusTarget: panel.loadedContent
    contentWidth: panel.fittedContentWidth(Style.space(380))
    readonly property bool compact: contentWidth < Style.space(335)
    contentHeight: panel.fittedContentHeight(panel.loadedContentHeight, Style.space(760))

    content: PanelKeyCatcher {
      id: keyCatcher
      anchors.fill: parent
      implicitHeight: content.implicitHeight
      onMoveRequested: function(dx, dy) {
        voice.moveCursor(dy !== 0 ? dy : dx)
        Qt.callLater(scroller.revealCursor)
      }
      onActivateRequested: {
        if (!voice.cursorActive) return
        var target = voice.targets[voice.cursor]
        if (target === "type") typeField.forceActiveFocus()
        else voice.activate(target)
      }
      onCloseRequested: voice.close()
      onTabRequested: function(direction) { voice.switchPanel(direction) }
      onTextKey: function(t) {
        // m: the microphone, s: stop, the two things wanted in a hurry.
        if (t === "m" || t === "M") voice.toggleMic()
        else if (t === "s" || t === "S") voice.stopTurn()
      }

    Flickable {
      id: scroller
      anchors.fill: parent
      contentWidth: width
      contentHeight: content.implicitHeight
      clip: true
      interactive: contentHeight > height
      boundsBehavior: Flickable.StopAtBounds

      function cursorItem(item) {
        if (!item.visible) return null
        if (item.hasCursor === true) return item
        for (var i = 0; i < item.children.length; i++) {
          var selected = cursorItem(item.children[i])
          if (selected) return selected
        }
        return null
      }

      function revealCursor() {
        if (contentHeight <= height) return
        var item = cursorItem(content)
        if (!item) return
        var top = item.mapToItem(content, 0, 0).y
        if (top < contentY) contentY = Math.max(0, top)
        else if (top + item.height > contentY + height)
          contentY = Math.min(contentHeight - height, top + item.height - height)
      }

    Column {
      id: content
      width: scroller.width
      spacing: Style.spacing.md

      PanelHero {
        width: parent.width
        title: "Agent Voice"
        meta: voice.serviceActive ? voice.micStatusText
              : voice.engineInstalled ? "Voice service off" : "Voice engine unavailable"
        foreground: voice.fg
        fontFamily: voice.fontFamily
        iconOpacity: voice.serviceActive ? 1.0 : 0.5
        iconComponent: Component {
          Text {
            text: voice.icon
            textFormat: Text.PlainText
            color: voice.barIconColor
            font.family: voice.fontFamily
            font.pixelSize: Style.font.display
          }
        }
        // The picked agent's chats and the settings, as two icons by the
        // service switch: one of each in the popup, where there used to be
        // an icon beside the agents and a button in a footer for each.
        // Chats open on the agent the chips have picked; the gear opens
        // the settings on Overview, as the old All settings did.
        trailingControl: Component {
          Row {
            spacing: Style.space(4)
            PanelActionButton {
              id: chatIcon
              objectName: "popupAgentChat"
              anchors.verticalCenter: parent.verticalCenter
              iconText: "\u{f0822}"
              bordered: true
              tooltipText: "Open " + voice.typeTargetLabel + "'s chats"
              hasCursor: voice.cursorOn("agent-chat")
              foreground: voice.fg
              fontFamily: voice.fontFamily
              Accessible.role: Accessible.Button
              Accessible.name: "Open " + voice.typeTargetLabel + "'s chat"
              Accessible.onPressAction: voice.openAgentChat(voice.targetId)
              onClicked: voice.openAgentChat(voice.targetId)
            }
            PanelActionButton {
              id: agentSettings
              objectName: "popupAgentSettings"
              anchors.verticalCenter: parent.verticalCenter
              iconText: "\u{f0493}"
              bordered: true
              tooltipText: "Settings"
              hasCursor: voice.cursorOn("agent-settings")
              foreground: voice.fg
              fontFamily: voice.fontFamily
              Accessible.role: Accessible.Button
              Accessible.name: "Settings"
              Accessible.onPressAction: voice.openSettings()
              onClicked: voice.openSettings()
            }
            Grid {
              objectName: "popupService"
              anchors.verticalCenter: parent.verticalCenter
              visible: voice.engineInstalled
              columns: panel.compact ? 1 : 2
              columnSpacing: Style.space(4)
              Item {
                width: serviceState.implicitWidth
                height: panel.compact ? serviceState.implicitHeight : serviceSwitch.implicitHeight
                Text {
                  id: serviceState
                  anchors.verticalCenter: parent.verticalCenter
                  text: voice.busy ? (voice.serviceActive ? "Stopping…" : "Starting…")
                        : voice.serviceActive ? "Service on" : "Service off"
                  textFormat: Text.PlainText
                  color: voice.dim
                  font.family: voice.fontFamily
                  font.pixelSize: Style.font.caption
                }
              }
              ToggleSwitch {
                id: serviceSwitch
                trackHeight: Style.space(22)
                checked: voice.serviceActive
                busy: voice.busy
                hasCursor: voice.cursorOn("service")
                foreground: voice.fg
                Accessible.role: Accessible.CheckBox
                Accessible.name: "Voice service"
                Accessible.checked: checked
                Accessible.description: "Controls all listening and loads or unloads the voice models"
                Accessible.onToggleAction: voice.toggleService()
                onToggled: voice.toggleService()
                PanelToolTip {
                  visible: parent.containsMouse
                  text: voice.serviceActive ? "Turn off the voice service and unload the models"
                                             : "Start the voice service"
                  fontFamily: voice.fontFamily
                }
              }
            }
          }
        }
      }
      // Why a switch did nothing, when it did nothing. Takes no space at all
      // the rest of the time, which is almost always: `note` is set only by
      // toggleService refusing, or by a spawn that never started.
      Text {
        width: parent.width
        wrapMode: Text.WordWrap
        visible: voice.note !== "" || store.error !== "" || voice.openMicClosed !== ""
        text: voice.note !== "" ? voice.note : store.error !== "" ? store.error : voice.openMicClosed
        // Untrusted only in the sense that everything shown here is, but the
        // rule in this file has no exceptions.
        textFormat: Text.PlainText
        color: voice.note !== "" || store.error !== "" ? voice.urgent : voice.fg
        font.family: voice.fontFamily
        font.pixelSize: Style.font.caption
      }

      // The engine is a separate, larger install. Offer it rather than
      // showing a switch that cannot turn anything on -- and say the size,
      // because consent to "install" and consent to "download 700MB and run
      // a background service" are not the same consent.
      Column {
        width: parent.width
        spacing: Style.space(6)
        visible: !voice.engineInstalled

        Text {
          width: parent.width
          wrapMode: Text.WordWrap
          text: "The voice engine is not installed yet. It is about 700MB — " +
                "speech recognition, a voice, and the wake word — and runs as " +
                "a background service you can stop at any time. It does not " +
                "start itself after a reboot; that is one click each session, " +
                "on purpose."
          color: voice.dim
          font.family: voice.fontFamily
          font.pixelSize: Style.font.caption
        }

        Button {
          text: "Install the voice engine…"
          bordered: true
          fontFamily: voice.fontFamily
          onClicked: {
            // Quoted, and XDG_CONFIG_HOME rather than ~/.config: the launcher
            // runs this through `bash -c`, so a space in the path would split
            // it into two commands, and the plugin is not under ~/.config at
            // all on a machine that sets the variable.
            installer.command = ["omarchy-launch-floating-terminal-with-presentation",
                                 voice.shq(voice.configHome +
                                   "/omarchy/plugins/duaneoca.agentvoice/install.sh")]
            installer.running = true
            voice.close()
          }
        }
      }

      PanelSeparator { width: parent.width; foreground: voice.fg; visible: voice.serviceActive }

      Column {
        width: parent.width
        spacing: Style.space(6)
        visible: voice.serviceActive

        Item {
          width: parent.width
          height: Math.max(levelTitle.implicitHeight, micButton.implicitHeight)

          SectionLabel {
            id: levelTitle
            anchors.left: parent.left
            anchors.verticalCenter: parent.verticalCenter
            text: "MIC LEVEL"
          }
          // Open mic, as an icon beside Mute rather than a row of its own:
          // lit in the accent while it is on, with the minutes left on a
          // badge; who has the floor is its tooltip.
          PanelActionButton {
            id: openMicIcon
            objectName: "popupOpenMic"
            anchors.right: micButton.left
            anchors.rightMargin: Style.space(4)
            anchors.verticalCenter: parent.verticalCenter
            size: micButton.height
            iconText: "\u{f05cb}"
            bordered: true
            foreground: voice.openMicOn ? Commons.Color.accent : voice.fg
            fontFamily: voice.fontFamily
            hasCursor: voice.cursorOn("openmic")
            readonly property string floor: String(voice.openMic.who || "")
            tooltipText: voice.openMicOn
                         ? "Open mic on · " + voice.openMicMinutes + " min left"
                           + (floor !== "" ? " · " + floor + " has the floor" : "")
                           + " · click to close it"
                         : "Open mic: speech without a wake phrase goes to whoever has the floor"
            Accessible.role: Accessible.CheckBox
            Accessible.name: "Open mic"
            Accessible.checked: voice.openMicOn
            Accessible.description: tooltipText
            Accessible.onToggleAction: voice.toggleOpenMic()
            onClicked: voice.toggleOpenMic()
            Rectangle {
              visible: voice.openMicOn
              anchors.right: parent.right
              anchors.top: parent.top
              anchors.rightMargin: -Style.space(4)
              anchors.topMargin: -Style.space(5)
              width: badge.implicitWidth + Style.space(4)
              height: badge.implicitHeight
              radius: Style.cornerRadius
              color: Commons.Color.accent
              Text {
                id: badge
                anchors.centerIn: parent
                text: voice.openMicMinutes + "m"
                textFormat: Text.PlainText
                color: Commons.Color.popups.background
                font.family: voice.fontFamily
                font.pixelSize: Math.round(Style.font.caption * 0.8)
                font.bold: true
              }
            }
          }
          Button {
            id: micButton
            objectName: "popupMute"
            anchors.right: parent.right
            anchors.verticalCenter: parent.verticalCenter
            text: voice.micOff ? "Unmute mic" : "Mute mic"
            bordered: true
            hasCursor: voice.cursorOn("mic")
            foreground: voice.fg
            fontFamily: voice.fontFamily
            tooltipText: voice.micOff ? "Start listening again (m)"
                                      : "Release the microphone and keep the service warm (m)"
            onClicked: voice.toggleMic()
          }
        }

        LevelMeter {
          id: micLevel
          width: parent.width
          height: quiet ? implicitHeight : Style.space(5)
          readonly property bool quiet: voice.micOff || voice.vState === "yielded" || voice.vState === "locked"
          levelDb: quiet ? -99 : voice.levelDb
          gateDb: quiet ? NaN
                  : voice.pref("adaptiveGate", false) === true && !isNaN(voice.gateDb)
                    ? voice.gateDb : voice.pref("micThresholdDb", -38)
          // Lent to another app, there is nothing to click: say it comes back
          // on its own (the headline already says who has it).
          idleText: voice.vState === "yielded" ? "Listening again as soon as it stops."
                    : voice.vState === "locked" ? "Closed while the screen is locked"
                    : voice.micOff ? "Microphone muted" : ""
          urgent: voice.dim
          foreground: voice.fg
          fontFamily: voice.fontFamily
        }

        Item {
          width: parent.width
          height: thresholdLabel.implicitHeight
          visible: !micLevel.quiet
          Text {
            id: thresholdLabel
            x: Math.min(parent.width - width, parent.width * micLevel.frac(micLevel.gateDb))
            text: "Wake threshold"
            textFormat: Text.PlainText
            color: voice.dim
            font.family: voice.fontFamily
            font.pixelSize: Style.font.caption
          }
        }

      }

      PanelSeparator { width: parent.width; foreground: voice.fg; visible: voice.engineInstalled }

      // The agents, and over them for a moment the question before an
      // agent's background work is stopped: a cover the size of the section,
      // so asking adds nothing to the popup's height.
      Item {
        id: agentsSection
        width: parent.width
        height: agentsColumn.implicitHeight
        visible: voice.engineInstalled

      Column {
        id: agentsColumn
        width: parent.width
        spacing: Style.space(6)

        Item {
          width: parent.width
          height: Math.max(agentsTitle.implicitHeight, targetInfo.implicitHeight,
                           stopAll.visible ? stopAll.implicitHeight : 0)

          SectionLabel {
            id: agentsTitle
            anchors.left: parent.left
            anchors.verticalCenter: parent.verticalCenter
            text: "AGENTS"
          }
          Text {
            id: targetInfo
            anchors.left: agentsTitle.right
            anchors.leftMargin: Style.space(6)
            anchors.right: stopAll.visible ? stopAll.left : parent.right
            anchors.rightMargin: stopAll.visible ? Style.space(6) : 0
            anchors.verticalCenter: parent.verticalCenter
            horizontalAlignment: Text.AlignRight
            elide: Text.ElideRight
            text: voice.typeTargetLabel + " · " + voice.capitalised(voice.agentState(voice.typeTarget))
                  + (voice.targetPermission === "" ? "" : " · " + voice.targetPermission)
            textFormat: Text.PlainText
            color: voice.dim
            font.family: voice.fontFamily
            font.pixelSize: Style.font.caption
            HoverHandler { id: targetInfoHover }
            PanelToolTip {
              visible: targetInfoHover.hovered && targetInfo.truncated
              text: targetInfo.text
              fontFamily: voice.fontFamily
            }
          }
          // STOP, in the agents' own header: small, in the alarm colour,
          // and drawn the whole time the service runs -- dimmed with nothing
          // running -- so the line beside it never shifts as turns start
          // and end. It used to be a button the width of the popup; the red
          // square in each busy chip is the one-agent stop, and this one is
          // every agent (`interrupt`), so with a crew it says "all".
          Button {
            id: stopAll
            objectName: "popupStop"
            anchors.right: parent.right
            anchors.verticalCenter: parent.verticalCenter
            visible: voice.serviceActive
            enabled: voice.vTurnRunning
            opacity: enabled ? 1.0 : 0.35
            readonly property bool everyone: voice.pickableKeys.length > 1
            text: everyone ? "Stop all" : "Stop"
            tooltipText: !voice.vTurnRunning ? "Nothing running to stop"
                         : everyone ? "Stop every agent: their turns and the work they queued (s)"
                         : "Stop the reply (s)"
            Accessible.role: Accessible.Button
            Accessible.name: !voice.vTurnRunning ? "Stop: nothing running"
                             : everyone ? "Stop every agent" : "Stop the reply"
            Accessible.onPressAction: voice.stopTurn()
            iconText: "\u{f04db}"
            iconSize: Style.font.caption
            bordered: true
            hasCursor: voice.cursorOn("stop")
            foreground: voice.urgent
            accent: voice.urgent
            fontFamily: voice.fontFamily
            fontSize: Style.font.caption
            horizontalPadding: Style.space(5)
            verticalPadding: Style.space(2)
            onClicked: voice.stopTurn()
          }
        }

        // Up to four chips share a row; five or more wrap into rows split
        // as evenly as they go (5 as 3 + 2, 7 as 4 + 3, 8 as 4 + 4),
        // because five in one row left a name two letters long beside its
        // Stop (mock-ups, 2026-12-12). Each row's chips share that row's
        // width, so a shorter row has wider chips, not a gap. A narrow
        // popup fits fewer to a row, and the rows still come out even
        // (7 at three a row is 3 + 2 + 2, never 3 + 3 + 1).
        Flow {
          id: agentGrid
          objectName: "popupAgents"
          width: parent.width
          spacing: Style.space(4)
          readonly property int count: voice.agentKeys.length
          readonly property int fits: Math.max(1, Math.min(4, Math.floor(width / Style.space(62))))
          readonly property int rows: count <= 4 && count <= fits ? 1 : Math.max(2, Math.ceil(count / fits))
          // How many chips share the row the chip at `index` is on: the
          // first count % rows rows take one more than the rest.
          function rowLength(index) {
            var base = Math.floor(count / rows), extra = count % rows
            var big = extra * (base + 1)
            return index < big ? base + 1 : base
          }
          Repeater {
            model: voice.agentKeys
            AgentChip {
              required property string modelData
              required property int index
              agentKey: modelData
              readonly property int perRow: agentGrid.rowLength(index)
              width: Math.floor((agentGrid.width - (perRow - 1) * agentGrid.spacing) / perRow)
            }
          }
        }

        // The application agents (EP): a group of their own under the voice
        // agents, drawn only while the daemon publishes at least one. Folded
        // it is one line, the fold chip naming the group (and any chip kept
        // in sight beside it); unfolded, this title and the same chips, rows
        // split the same even way, the fold chip last. The cursor reaches it
        // like any chip.
        Text {
          id: appsTitle
          objectName: "popupAppAgentsTitle"
          width: parent.width
          visible: voice.appKeys.length > 0 && voice.appsUnfolded
          text: "Application agents"
          textFormat: Text.PlainText
          elide: Text.ElideRight
          color: voice.dim
          font.family: voice.fontFamily
          font.pixelSize: Style.font.caption
        }
        Flow {
          id: appGrid
          objectName: "popupAppAgents"
          width: parent.width
          visible: voice.appKeys.length > 0
          spacing: agentGrid.spacing
          // Wider cells than the voice agents' (62): a job's name is longer
          // than a wake name, and at four to a row "File agent" read "File a…".
          // Two to a row in the popup's usual width, more where it is wider.
          readonly property int fits: Math.max(1, Math.min(4, Math.floor(width / Style.space(120))))
          readonly property int count: voice.appShown.length + (voice.appsFold ? 1 : 0)
          readonly property int rows: count <= 4 && count <= fits ? 1 : Math.max(2, Math.ceil(count / fits))
          function rowLength(index) {
            var base = Math.floor(count / rows), extra = count % rows
            var big = extra * (base + 1)
            return index < big ? base + 1 : base
          }
          function cellWidth(index) {
            var perRow = rowLength(index)
            return Math.floor((width - (perRow - 1) * spacing) / perRow)
          }
          Repeater {
            model: voice.appShown
            AgentChip {
              required property string modelData
              required property int index
              agentKey: modelData
              width: appGrid.cellWidth(index)
            }
          }
          Button {
            id: appsMore
            objectName: "popupAppAgentsMore"
            visible: voice.appsFold
            width: appGrid.cellWidth(voice.appShown.length)
            readonly property int hidden: voice.appKeys.length - voice.appShown.length
            // The chevron is Last heard's "more ▾": it unfolds, it picks no
            // one. Sharing the line with a chip kept in sight, the short name.
            text: voice.appsUnfolded ? "Fewer ▴"
                  : (voice.appShown.length > 0 ? "Apps" : "Application agents")
                    + " · " + voice.appKeys.length + " ▾"
            bordered: true
            hasCursor: voice.cursorOn("apps-more")
            foreground: voice.fg
            fontFamily: voice.fontFamily
            fontSize: Style.font.caption
            horizontalPadding: Style.space(3)
            tooltipText: voice.appsUnfolded ? "Fold the application agents back to one line"
                                            : "Show all " + voice.appKeys.length + " application agents"
            Accessible.role: Accessible.Button
            Accessible.name: voice.appsUnfolded ? "Show fewer application agents"
                                                : "Show all " + voice.appKeys.length + " application agents"
            Accessible.onPressAction: voice.toggleAppsFold()
            onClicked: voice.toggleAppsFold()
          }
        }

        // Why a Talk did nothing (ET), right under the chips it was pressed
        // on. No room at all the rest of the time; gone with its cause.
        Text {
          id: talkNoteLine
          objectName: "popupTalkNote"
          width: parent.width
          visible: voice.talkNote !== ""
          text: voice.talkNote
          textFormat: Text.PlainText
          wrapMode: Text.WordWrap
          maximumLineCount: 3
          elide: Text.ElideRight
          color: voice.urgent
          font.family: voice.fontFamily
          font.pixelSize: Style.font.caption
        }

        // The Type field, and on its line the request the agent it names
        // is waiting on, while one waits (only then is it drawn, and only
        // then does the field give it room). Its chats are the header's
        // chat icon. Review does not answer a request: it opens that one by
        // its id, and the overlay's allows stay pointer-only.
        Item {
          id: typeLine
          width: parent.width
          height: Math.max(typeField.visible ? typeField.implicitHeight : 0,
                           typeRefused.visible ? typeRefused.implicitHeight : 0, lineIcons.implicitHeight)

          TextField {
            id: typeField
            objectName: "popupType"
            anchors.left: parent.left
            anchors.right: lineIcons.left
            anchors.rightMargin: reviewIcon.visible ? Style.space(4) : 0
            anchors.verticalCenter: parent.verticalCenter
            visible: voice.serviceActive && !voice.typingRefused
            foreground: voice.fg
            font.family: voice.fontFamily
            hasCursor: voice.cursorOn("type")
            placeholderText: "Type to " + voice.typeTargetLabel + "…"
            Accessible.name: placeholderText
            property string draftTarget: voice.typeTarget
            property string draftOwner: ""
            property var drafts: ({})
            onDraftTargetChanged: {
              if (draftTarget === draftOwner) return
              drafts["agent:" + draftOwner] = text
              draftOwner = draftTarget
              text = drafts["agent:" + draftOwner] || ""
            }
            onAccepted: {
              var t = text.trim()
              if (t === "") return
              if (!voice.sendTyped(t)) return
              text = ""
              delete drafts["agent:" + draftTarget]
            }
            Keys.onEscapePressed: {
              if (text !== "") {
                text = ""
                delete drafts["agent:" + draftTarget]
              } else voice.close()
            }
          }
          // Typing to an application agent is off (G1 item 14 (ii)): the
          // daemon's reason, where the field would be, until its cause goes.
          Text {
            id: typeRefused
            objectName: "popupTypeRefused"
            anchors.left: parent.left
            anchors.right: lineIcons.left
            anchors.rightMargin: reviewIcon.visible ? Style.space(4) : 0
            anchors.verticalCenter: parent.verticalCenter
            visible: voice.serviceActive && voice.typingRefused
            // The daemon's reason is a whole sentence ("typing to an
            // application agent is off while ..."): shown as it is.
            text: voice.appTyping.charAt(0).toUpperCase() + voice.appTyping.slice(1)
            textFormat: Text.PlainText
            wrapMode: Text.Wrap
            maximumLineCount: 4
            elide: Text.ElideRight
            color: voice.dim
            font.family: voice.fontFamily
            font.pixelSize: Style.font.caption
          }
          Row {
            id: lineIcons
            anchors.right: parent.right
            anchors.verticalCenter: parent.verticalCenter
            spacing: Style.space(2)
            PanelActionButton {
              id: reviewIcon
              objectName: "popupAgentReview"
              visible: voice.targetCard !== ""
              readonly property int waiting: voice.approvalCount(voice.typeTarget)
              iconText: "\u{f0026}"
              tooltipText: waiting > 1 ? "Review the oldest of " + waiting + " requests waiting for " + voice.typeTargetLabel
                                       : "Review what " + voice.typeTargetLabel + " is waiting for you to approve"
              hasCursor: voice.cursorOn("agent-review")
              foreground: voice.urgent
              fontFamily: voice.fontFamily
              Accessible.role: Accessible.Button
              Accessible.name: "Review " + voice.typeTargetLabel + "'s request"
              Accessible.description: tooltipText
              Accessible.onPressAction: voice.reviewRequest(voice.targetCard)
              onClicked: voice.reviewRequest(voice.targetCard)
            }
          }
        }
        Text {
          objectName: "popupTypedNote"
          width: parent.width
          visible: voice.serviceActive && voice.vState !== "locked" && text !== ""
          text: voice.typedSendError || voice.typedRefused
          textFormat: Text.PlainText
          wrapMode: Text.Wrap
          color: voice.urgent
          font.family: voice.fontFamily
          font.pixelSize: Style.font.caption
        }
      }

        // Stopping an agent's background work asks first (a ui/DangerButton,
        // tests/test_confirms.py): the "Background" Stop on its chip arms
        // this, and it is drawn only while armed, over the agents, on the
        // popup's own background -- never under them, where it would make
        // the popup taller. Cancel takes the keyboard; when it is done the
        // popup's cursor gets the keys back.
        Rectangle {
          id: backgroundCover
          anchors.fill: parent
          z: 10
          visible: backgroundConfirm.armed
          // Opaque: a theme's popup colour can be translucent, and the chips
          // would show through the question.
          color: Qt.rgba(Commons.Color.popups.background.r, Commons.Color.popups.background.g,
                         Commons.Color.popups.background.b, 1)
          // The pointer stops here: nothing under the question is clicked.
          MouseArea { anchors.fill: parent; hoverEnabled: true }
          DangerButton {
            id: backgroundConfirm
            objectName: "popupBackgroundConfirm"
            anchors.centerIn: parent
            property string agentKey: ""
            readonly property string agentName: voice.labelFor(agentKey)
            text: "Stop background work"
            question: "Stop " + agentName + "'s background work?"
            confirmText: "Stop it"
            maxWidth: backgroundCover.width
            foreground: voice.fg
            urgent: voice.urgent
            fontFamily: voice.fontFamily
            onConfirmed: {
              voice.stopAgentBackground(agentKey === "" ? "main" : agentKey)
              keyCatcher.forceActiveFocus()
            }
            onCancelled: keyCatcher.forceActiveFocus()
            Connections {
              target: voice
              function onStopBackgroundAsked(agentKey) {
                backgroundConfirm.agentKey = agentKey
                backgroundConfirm.arm()
              }
            }
          }
        }
      }

      PanelSeparator { width: parent.width; foreground: voice.fg }
      SectionLabel { text: "VOICE AND SOUNDS" }

      // --- quick toggles ---
      // A Flow, not a Grid: a Grid makes every cell in a column as wide as
      // its widest, so the odd one out spanning the row pushed the second
      // column off the popup.
      Flow {
        id: toggles
        width: parent.width
        spacing: Style.space(6)

        Repeater {
          model: voice.quickToggles
          QuickToggle {
            required property var modelData
            required property int index
            // An odd one out takes the whole row rather than leaving a hole.
            width: panel.compact || (index === voice.quickToggles.length - 1
                                     && voice.quickToggles.length % 2 === 1)
                   ? toggles.width : (toggles.width - toggles.spacing) / 2
            key: modelData.key
            on: voice.pref(modelData.key, modelData.fallback) === true
            text: modelData.label
            hasCursor: voice.cursorOn("toggle:" + modelData.key)
            onClicked: store.set(key, !on)
          }
        }
      }

      PanelSeparator { width: parent.width; foreground: voice.fg; visible: voice.engineInstalled }

      // --- last exchange ---
      // What it last heard, and what it answered. On screen, because the
      // whole problem with an interface you cannot see is being unsure
      // whether it understood you.
      //
      // Always there (phase M3, bug B). It used to appear only once
      // something had been heard and vanish at every wake word, and the
      // whole popup bounced up and down with it through a conversation.
      // Locked (hudSize, the default): two fixed lines, the answer above
      // what is being said now, the same height whatever they hold.
      // Dynamic: the old folded text, which grows with what it shows but
      // keeps its slot when empty. "more" unfolds either, on request.
      Column {
        id: lastExchange
        width: parent.width
        spacing: Style.space(4)
        visible: voice.engineInstalled
        readonly property bool expanded: voice.lastExpanded
        readonly property bool folded: voice.readoutLocked && !expanded

        Item {
          width: parent.width
          height: lastHeader.implicitHeight
          PanelSectionHeader {
            id: lastHeader
            text: "LAST HEARD" + (voice.lastWho !== "" ? " · " + voice.lastWho.toUpperCase() : "")
            foreground: voice.dim
            fontFamily: voice.fontFamily
          }
          // Label and arrow are one control, as the readout's is: a click
          // anywhere on it, or Enter on it from the keyboard cursor.
          Rectangle {
            id: lastMore
            objectName: "lastHeardMore"
            anchors.right: parent.right
            anchors.verticalCenter: parent.verticalCenter
            // In a row of fixed height, so coming and going moves nothing.
            visible: voice.lastHasText
            implicitWidth: moreLabel.implicitWidth + Style.space(12)
            implicitHeight: moreLabel.implicitHeight + Style.space(4)
            radius: Style.cornerRadius
            color: "transparent"
            readonly property bool hasCursor: voice.cursorOn("more")
            border.width: hasCursor ? 1 : 0
            border.color: Commons.Color.accent
            Accessible.role: Accessible.Button
            Accessible.name: lastExchange.expanded ? "Show less of the last exchange"
                                                   : "Show all of the last exchange"
            Accessible.onPressAction: voice.lastExpanded = !voice.lastExpanded
            Text {
              id: moreLabel
              anchors.centerIn: parent
              text: lastExchange.expanded ? "less ▴" : "more ▾"
              color: moreHover.containsMouse || voice.cursorOn("more") ? voice.fg : voice.dim
              font.family: voice.fontFamily
              font.pixelSize: Style.font.caption
              font.underline: moreHover.containsMouse
            }
            MouseArea {
              id: moreHover
              anchors.fill: parent
              anchors.margins: -Style.space(4)
              hoverEnabled: true
              cursorShape: Qt.PointingHandCursor
              onClicked: voice.lastExpanded = !voice.lastExpanded
            }
          }
        }

        ReadoutLines {
          width: parent.width
          visible: lastExchange.folded
          reply: voice.readoutReply
          transcript: voice.lastTranscript
          replyPlaceholder: "No answer yet"
          transcriptPlaceholder: voice.serviceActive ? "Nothing heard yet" : "Not listening"
          pixelSize: Style.font.body
          fontFamily: voice.fontFamily
          foreground: voice.fg
          replyAccent: Commons.Color.accent
          nowAccent: voice.barIconColor
        }

        // Dynamic, or unfolded. The kept answer first: it came before what
        // is being said now. Only while this turn has no answer of its own.
        Text {
          width: parent.width
          wrapMode: Text.WordWrap
          visible: !lastExchange.folded && voice.lastReply === "" && voice.readoutReply !== ""
          maximumLineCount: lastExchange.expanded ? 1000 : 2
          elide: Text.ElideRight
          text: "→ " + voice.readoutReply
          textFormat: Text.PlainText
          color: voice.dim
          font.family: voice.fontFamily
          font.pixelSize: Style.font.body
        }
        Text {
          width: parent.width
          wrapMode: Text.WordWrap
          visible: !lastExchange.folded
          maximumLineCount: lastExchange.expanded ? 1000 : 2
          elide: Text.ElideRight
          // A placeholder rather than nothing: the slot stays, so the popup
          // does not jump when the first words arrive.
          text: voice.lastTranscript !== "" ? voice.lastTranscript
                : voice.serviceActive ? "Nothing heard yet" : "Not listening"
          // Not AutoText: this is a transcript of speech and of a model's
          // reply, so it is attacker-shaped input as far as the bar is
          // concerned. Rich text would hide characters behind markup.
          textFormat: Text.PlainText
          color: voice.lastTranscript !== "" ? voice.fg : voice.dim
          font.italic: voice.lastTranscript === ""
          font.family: voice.fontFamily
          font.pixelSize: Style.font.body
        }
        // The agent's answer, so the panel is a transcript of the exchange
        // rather than only of your half of it.
        Text {
          width: parent.width
          wrapMode: Text.WordWrap
          visible: !lastExchange.folded && voice.lastReply !== ""
          maximumLineCount: lastExchange.expanded ? 1000 : 3
          elide: Text.ElideRight
          text: "→ " + voice.lastReply
          textFormat: Text.PlainText
          color: voice.dim
          font.family: voice.fontFamily
          font.pixelSize: Style.font.body
        }
        Text {
          visible: lastExchange.expanded
          text: voice.lastAudioS.toFixed(1) + "s audio · whisper " + voice.lastMs + "ms" +
                (voice.lastLatencyMs > 0
                 ? " · answered in " + (voice.lastLatencyMs / 1000).toFixed(1) + "s" : "")
          color: voice.dim
          font.family: voice.fontFamily
          font.pixelSize: Style.font.caption
        }
      }

    }
    }
    }
  }

  // The overlay is the same plugin, summoned by id, with a page to open.
  Process { id: summoner }

  // The same overlay, on its Chats page (phase M18; before it, the
  // conversation was a mode of the overlay, and "history" still opens it).
  Process {
    id: conversation
    command: ["omarchy-shell", "shell", "summon", "duaneoca.agentvoice",
              "{\"page\":\"chats\"}"]
  }

}
