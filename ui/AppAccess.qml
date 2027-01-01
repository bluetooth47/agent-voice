import QtQuick
import qs.Commons
import qs.Ui

// The same four for every application agent, all the person's own to choose
// with no new approval: what it runs on, its permission, its wake phrase and
// who may ask it.
Card {
  id: card

  required property var page
  required property var a
  readonly property var s: page.s
  readonly property string aid: a.id
  readonly property bool approved: a.state === "approved"
  readonly property var entry: page.shownEntry(aid)
  readonly property bool hasEntry: entry !== null
  readonly property bool listening: hasEntry && (entry.listen === undefined || entry.listen === true)
  readonly property var backend: a.backend && typeof a.backend === "object" ? a.backend : null
  readonly property bool focusedOnly: page.focusedOnly(a)
  // Its suggested model and effort, while it runs on the program they are for.
  readonly property var suggested: a.asks && a.asks.model && (!backend || backend.program === a.asks.model.program) ? a.asks.model : ({})
  readonly property string askedLevel: a.asks && typeof a.asks.level === "string" ? a.asks.level : "ask"
  // Only Agent Voice's own word for it reaches the screen: a level that is not
  // one of ours reads "unknown", whatever the manifest says.
  readonly property string askedLevelLabel: page.levelLabel(card.askedLevel)
  readonly property string program: hasEntry ? page.plain(entry.program) : ""
  readonly property string level: focusedOnly ? "ask" : hasEntry ? page.grantedLevel(entry, askedLevel) : askedLevel
  readonly property string stillReach: page.holdState(a) === "held" ? "Nothing reaches it until you confirm what was changed."
                                       : page.personOnly(a) ? "Typing and Talk in the popup still reach it." : "Typing, Talk in the popup and linked agents still reach it."

  title: "Access"
  subtitle: "the same four for every application agent"
  inlineSubtitle: true
  raised: true
  foreground: s.foreground
  accent: s.accent
  fontFamily: s.fontFamily

  CardGrid {
    width: parent.width
    rowSpacing: Style.space(18)
    columnSpacing: Style.space(24)

    // --- its model: the person's, not the manifest's (G1 item 8) ------------------------------
    AppField {
      objectName: "appmodel:" + card.aid
      s: card.s
      label: "Runs on"
      warning: card.page.heldWas(card.a, "program")
      Column {
        width: parent.width
        spacing: Style.space(6)
        Dropdown {
          width: parent.width
          showLabel: false
          options: [{ value: "", label: card.a.asks && card.a.asks.model && card.a.asks.model.program ? card.s.programLabel(card.page.plain(card.a.asks.model.program)) + ", as it suggests" : "Its suggestion" }]
                   .concat(card.s.programOptions.filter(function(o) { return o.value !== "omarchy" }))
          value: card.program
          foreground: card.s.foreground
          fontFamily: card.s.fontFamily
          // Omarchy's gives its button no name of its own.
          Component.onCompleted: nameTrigger(this)
          function nameTrigger(item) {
            if (item.activeFocusOnTab === true) { item.Accessible.name = "Runs on, " + (card.a.name || card.aid); return }
            for (var i = 0; i < item.children.length; i++) nameTrigger(item.children[i])
          }
          // Omarchy's list drops the binding when it is picked from.
          onChanged: function(v) { card.page.setChoice(card.aid, "program", v); value = Qt.binding(function() { return card.program }) }
        }
        ModelPicker {
          width: Math.min(implicitWidth, parent.width)
          // "Other…" opens a box on the Agents page; there is none here.
          models: card.s.agentModelChoices(card.program || (card.a.asks && card.a.asks.model ? card.page.plain(card.a.asks.model.program) : ""),
                                           card.hasEntry ? card.page.plain(card.entry.model) : "").filter(function(m) { return m.value !== "__other__" })
          model: card.hasEntry ? card.page.plain(card.entry.model) : ""
          modelPlaceholder: card.suggested.model ? card.suggested.model + " (its suggestion)" : "default model"
          efforts: card.s.effortChoices(card.page.efforts)
          effort: card.hasEntry ? card.page.plain(card.entry.effort) : ""
          effortPlaceholder: card.suggested.effort || "default"
          foreground: card.s.foreground
          accent: card.s.accent
          fontFamily: card.s.fontFamily
          onModelCommitted: function(v) { card.page.setChoice(card.aid, "model", v) }
          onEffortCommitted: function(v) { card.page.setChoice(card.aid, "effort", v) }
        }
      }
    }

    AppField {
      objectName: "applevel:" + card.aid
      s: card.s
      label: "Permission"
      note: card.approved ? "It asks for " + card.askedLevelLabel + (card.focusedOnly ? ". On " + (card.backend ? card.s.programLabel(card.backend.program) : "it") + " it always gets ask first." : ". You can give it that or less; it never gets more.")
                          : "Approve the changes first."
      warning: card.page.heldWas(card.a, "level")
      SegmentedChoice {
        width: parent.width
        wrap: true
        tinted: true
        enabled: card.approved
        // Never more than it asks for: those are not offered.
        options: (card.focusedOnly ? ["ask"] : card.page.levelsUpTo(card.askedLevel)).map(function(l) { return { value: l, label: card.s.levelLabel(l) } })
        value: card.level
        accessibleName: "Permission for " + (card.a.name || card.aid)
        foreground: card.s.foreground
        accent: card.s.accent
        fontFamily: card.s.fontFamily
        onCommitted: function(v) { card.page.setLevel(card.aid, card.askedLevel, v) }
      }
    }

    // --- reached by voice, by link, or only by typing -------------------------------------------
    AppField {
      s: card.s
      label: "Wake phrase"
      note: card.listening && card.page.holdState(card.a) !== "held" ? "" : (card.listening ? "" : "Not listening for it. ") + card.stillReach
      Item {
        width: parent.width
        height: phrase.height
        // Its own files say what it is, so it is shown and not typed over.
        Rectangle {
          id: phrase
          width: parent.width - listen.width - Style.space(10)
          height: spoken.implicitHeight + Style.space(14)
          radius: Style.cornerRadius
          color: "transparent"
          border.width: 1
          border.color: Qt.rgba(card.s.foreground.r, card.s.foreground.g, card.s.foreground.b, 0.2)
          AppText {
            id: spoken
            s: card.s
            x: Style.space(10)
            width: parent.width - x * 2
            anchors.verticalCenter: parent.verticalCenter
            lineHeight: 1
            font.pixelSize: Style.font.body
            tone: card.listening ? "" : "dim"
            text: card.page.plain(card.a.wakePhrase)
          }
        }
        FocusSwitch {
          id: listen
          objectName: "applisten:" + card.aid
          anchors.right: parent.right
          anchors.verticalCenter: parent.verticalCenter
          tinted: true
          trackHeight: Style.space(18)
          cursorPad: Style.space(3)
          checked: card.listening
          foreground: card.s.foreground
          accent: card.s.accent
          accessibleName: "Listen for its wake phrase, “" + card.a.wakePhrase + "”"
          Accessible.description: card.stillReach
          onToggled: card.page.setListen(card.aid, !card.listening)
        }
      }
    }
    AppField {
      objectName: "applinks:" + card.aid
      s: card.s
      label: "Who may ask it"
      AppLinks { page: card.page; a: card.a }
      AppAskAnyway { page: card.page; a: card.a }
    }
  }
}
