import QtQuick
import qs.Commons
import qs.Commons as Commons
import qs.Ui

// How one agent works with the others (Phases 14 and 16): what it can start
// with them, whether it takes work from them, and which saved chats it may
// search. Drawn in the clicked agent's panel on the Crew map. (Its tools are
// on its Tools & skills tab, whether it may write notes on its Notes tab.)
//
//   ToolSwitches {
//     program: "claude"
//     collaboration: a.collaboration       // "off" | "ask" | "announce" | "allow"
//     onCollaborationPicked: function(value) { ... }
//     acceptsWork: a.acceptsWork
//     onAcceptsWorkPicked: function(value) { ... }
//     chatSearch: a.chatSearch             // "off" | "own" | "all"
//     agentLabel: "Theo"
//     quarantined: false                   // or "unreadable"
//     chatsSaved: true
//     onChatSearchPicked: function(value) { ... }   // "all" only after the question
//   }
//
// Make one per agent rather than moving one between agents: a chip holds
// what was picked while the write goes round, and the question is about one.
//
// Chat search (master plan M20): which saved chats its chat tools may find
// and read -- none, its own and the ones shared with it, or every one.
// "Every chat" widens what it reads to every agent's conversations, so it is
// asked first (a ToolConfirm here), and chatSearchPicked("all") is emitted
// from that question's onConfirmed and nowhere else
// (tests/test_chat_search.py).
Column {
  id: sw

  property string program: ""

  property color foreground: Commons.Color.foreground
  property color accent: Commons.Color.accent
  property color urgent: Commons.Color.urgent
  property color dim: Qt.rgba(foreground.r, foreground.g, foreground.b, 0.6)
  property string fontFamily: Style.font.family

  property string collaboration: "announce"
  signal collaborationPicked(string value)
  property bool acceptsWork: true
  // What one of these is until the person confirms it, "" when it counts
  // (ui/HeldLine.qml): "collaboration", "acceptsWork" or "chatSearch".
  property var waits: function(field) { return "" }
  function waitsFirst(field, hint) {
    var w = waits(field)
    return w === "" ? hint : w + "\nOnce you do: " + hint
  }
  signal acceptsWorkPicked(bool value)
  // "off", "own" or "all": chatSearch / mainChatSearch (M20). Missing is
  // "own"; anything else is what the daemon reads as off.
  property string chatSearch: "own"
  signal chatSearchPicked(string value)
  // Its name, for the question before "Every chat".
  property string agentLabel: ""
  // true when it is quarantined, "unreadable" when the quarantine list cannot
  // be read: either way the daemon gives it no chat.
  property var quarantined: false
  // saveChats: with nothing saved there is nothing to search.
  property bool chatsSaved: true
  // The question before "Every chat" is up.
  property bool confirmingAll: false

  // The programs that can start collaboration: agentfs.COLLAB_PROGRAMS.
  readonly property var collabPrograms: ["claude", "codex"]
  readonly property string collabWhyNot: {
    if (program === "endpoint")
      return "An endpoint can be asked and given work (what it is sent leaves this machine), but cannot start any."
    if (program === "") return "No program is chosen for it."
    if (collabPrograms.indexOf(program) < 0)
      return "Can be asked and given work, but cannot start any: only Claude Code and Codex can."
    return ""
  }
  readonly property string collabLevel:
    ["off", "ask", "announce", "allow"].indexOf(collaboration) >= 0 ? collaboration : "ask"
  // Keep these descriptions in step with agentfs.COLLAB_SAYS.
  readonly property var collabHints: ({
    off: "Starts nothing with other agents: the tools are not offered to it.",
    ask: "Asks you first, on screen and out loud, before it asks, gives work to, passes to or messages another agent.",
    announce: "Shows a notification when it gives work to or passes to another agent, with three seconds to say stop; " +
              "questions and messages go quietly, shown on screen.",
    allow: "Works with the other agents quietly; it is still shown on screen, in the chat and in the audit log. " +
           "Sending anything to an endpoint is still said out loud."
  })

  // The programs that take the crew server, and so the chat tools (M20).
  readonly property var chatsPrograms: ["claude", "codex"]
  readonly property string chatsWhyNot: {
    if (program === "endpoint") return "An endpoint runs nothing on this machine, so it has no chat tools."
    if (program === "") return "No program is chosen for it."
    if (chatsPrograms.indexOf(program) < 0) return "Chat search needs Claude Code or Codex."
    return ""
  }
  readonly property string chatScope: ["off", "own", "all"].indexOf(chatSearch) >= 0 ? chatSearch : "off"
  // What the scope does not hold, by program: the permission hook asks a
  // Claude agent below Trusted before it reads the chat files directly;
  // Codex has no hook, and its read-only sandbox reads files.
  readonly property string chatsFilesNote: program === "codex"
      ? "Codex can read the chat files directly at any level: it has no permission hook."
      : "at Trust everything it could read the chat files directly; below that it is asked first."
  readonly property string chatsHint: {
    if (quarantined === "unreadable")
      return "The crew settings can't be read, so it can search no chat until they are fixed on the Crew map."
    if (quarantined === true)
      return "Quarantined, so it can search no chat whatever this says. Release it on the Crew map."
    if (chatScope === "off")
      return "It has no chat tools. Even so, " + chatsFilesNote
    var out = (chatScope === "own" ? "Its own saved chats and the ones shared with it."
                                   : "Every saved chat, every agent's.") +
              " Searches are never logged. This holds through its chat tools: " + chatsFilesNote
    if (!chatsSaved)
      out += " Nothing is being saved now (Chats page), so there is nothing to search."
    return out
  }
  // Every way in to the choice comes here. "Every chat" only opens the
  // question; the question's own button says yes to it.
  function pickChatSearch(v) {
    if (v === "all") {
      if (chatScope !== "all") confirmingAll = true
      return
    }
    confirmingAll = false
    if (v !== chatScope) chatSearchPicked(v)
  }

  width: parent ? parent.width : 0
  spacing: Style.space(8)

  SettingRow {
    objectName: "crew-collaboration"
    width: parent.width
    stacked: sw.collabWhyNot === ""
    label: "Hands work to other agents"
    hint: sw.waitsFirst("collaboration", sw.collabWhyNot !== "" ? sw.collabWhyNot : sw.collabHints[sw.collabLevel])
    changed: sw.collabWhyNot === "" && sw.collabLevel !== "announce"
    foreground: sw.foreground
    fontFamily: sw.fontFamily
    onReset: sw.collaborationPicked("announce")
    SegmentedChoice {
      width: parent.width
      wrap: true
      visible: sw.collabWhyNot === ""
      options: [
        { value: "off", label: "Off" },
        { value: "ask", label: "Ask me first" },
        { value: "announce", label: "Announce" },
        { value: "allow", label: "Quietly" }
      ]
      value: sw.collabLevel
      foreground: sw.foreground
      fontFamily: sw.fontFamily
      onCommitted: function(v) { if (v !== sw.collabLevel) sw.collaborationPicked(v) }
    }
  }
  SettingRow {
    objectName: "crew-acceptsWork"
    width: parent.width
    visible: sw.program !== ""
    stacked: true
    label: "Takes work from agents"
    hint: sw.waitsFirst("acceptsWork", sw.acceptsWork
          ? "Other agents may ask it questions, give it tasks and pass it a conversation. " +
            "It works at its own permission level; their request is never your approval."
          : "Other agents may ask it questions, but not give it tasks or pass it a conversation. " +
            "A pass you start yourself still works.")
    changed: !sw.acceptsWork
    foreground: sw.foreground
    fontFamily: sw.fontFamily
    onReset: sw.acceptsWorkPicked(true)
    SegmentedChoice {
      width: parent.width
      wrap: true
      options: [
        { value: "true", label: "Yes" },
        { value: "false", label: "Questions only" }
      ]
      value: String(sw.acceptsWork)
      foreground: sw.foreground
      fontFamily: sw.fontFamily
      onCommitted: function(v) { if ((v === "true") !== sw.acceptsWork) sw.acceptsWorkPicked(v === "true") }
    }
  }
  SettingRow {
    objectName: "crew-chatSearch"
    width: parent.width
    stacked: sw.chatsWhyNot === ""
    label: "May search saved chats"
    hint: sw.waitsFirst("chatSearch", sw.chatsWhyNot !== "" ? sw.chatsWhyNot : sw.chatsHint)
    changed: sw.chatsWhyNot === "" && sw.chatScope !== "own"
    foreground: sw.foreground
    fontFamily: sw.fontFamily
    onReset: sw.pickChatSearch("own")
    SegmentedChoice {
      id: chatChoice
      width: parent.width
      wrap: true
      visible: sw.chatsWhyNot === ""
      options: [
        { value: "off", label: "Off" },
        { value: "own", label: "Its own and shared" },
        { value: "all", label: "Every chat" }
      ]
      value: sw.chatScope
      foreground: sw.foreground
      fontFamily: sw.fontFamily
      onCommitted: function(v) { sw.pickChatSearch(v) }
    }
  }
  ToolConfirm {
    width: parent.width
    visible: sw.confirmingAll && sw.chatsWhyNot === ""
    title: "Let " + (sw.agentLabel || "this agent") + " search every saved chat?"
    lines: [
      { label: "It can find", value: "Every saved chat: every agent's, including the ones " +
                                     (sw.agentLabel || "it") + " was never part of" },
      { label: "Who gets it", value: (sw.agentLabel || "This agent") + " only" },
      { label: "How much", value: "At most 10 matches a search and 8000 characters a read, through its chat tools. " +
                                  "What it searches for is never logged." }
    ]
    warning: sw.program === "codex"
             ? "Codex has no permission hook: at any level it could read the chat files directly whatever this says."
             : "At Trust everything it could read the chat files directly whatever this says."
    confirmText: "Allow every chat"
    foreground: sw.foreground
    accent: sw.accent
    urgent: sw.urgent
    fontFamily: sw.fontFamily
    onConfirmed: { sw.confirmingAll = false; sw.chatSearchPicked("all") }
    // The chip picked is held as chosen while a write goes round
    // (SegmentedChoice); nothing was written, so it goes back at once and
    // a second "Every chat" asks again.
    onCancelled: { sw.confirmingAll = false; chatChoice.holding = false }
  }
}
