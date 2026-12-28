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
  subtitle: "The same four for every application agent."
  foreground: s.foreground
  accent: s.accent
  fontFamily: s.fontFamily

  CardGrid {
    width: parent.width
    rowSpacing: Style.space(16)
    columnSpacing: Style.space(24)

    // --- its model: the person's, not the manifest's (G1 item 8) ------------------------------
    SettingRow {
      objectName: "appmodel:" + card.aid
      stacked: true
      label: "Runs on"
      hint: [card.page.heldWas(card.a, "program"), "Empty uses the manifest's suggestion. Changing it needs no new approval."].filter(Boolean).join("\n")
      foreground: card.s.foreground
      accent: card.s.accent
      fontFamily: card.s.fontFamily
      Flow {
        width: parent.width
        spacing: Style.space(8)
        Dropdown {
          width: Math.min(Style.space(230), parent.width)
          showLabel: false
          options: [{ value: "", label: "Its suggestion" + (card.a.asks && card.a.asks.model && card.a.asks.model.program ? " (" + card.a.asks.model.program + ")" : "") }]
                   .concat(card.s.programOptions.filter(function(o) { return o.value !== "omarchy" }))
          value: card.program
          foreground: card.s.foreground
          fontFamily: card.s.fontFamily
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

    SettingRow {
      objectName: "applevel:" + card.aid
      stacked: true
      label: "Permission it gets"
      hint: [card.page.heldWas(card.a, "level"), "It asks for " + card.askedLevelLabel + (card.focusedOnly ? ". On " + (card.backend ? card.backend.program : "it") + " it always gets ask first." : ". You can give it that or less; it never gets more.")].filter(Boolean).join("\n")
      disabledReason: card.approved ? "" : "Approve the changes first."
      foreground: card.s.foreground
      accent: card.s.accent
      fontFamily: card.s.fontFamily
      Flow {
        width: parent.width
        Dropdown {
          width: Math.min(Style.space(230), parent.width)
          showLabel: false
          options: (card.focusedOnly ? ["ask"] : card.page.levelsUpTo(card.askedLevel)).map(function(l) { return { value: l, label: card.page.levelLabel(l) } })
          value: card.level
          foreground: card.s.foreground
          fontFamily: card.s.fontFamily
          onChanged: function(v) { card.page.setLevel(card.aid, card.askedLevel, v); value = Qt.binding(function() { return card.level }) }
        }
      }
    }

    // --- reached by voice, by link, or only by typing -------------------------------------------
    ToggleRow {
      objectName: "applisten:" + card.aid
      label: "Listen for its wake phrase"
      hint: card.listening ? "Off takes “" + card.a.wakePhrase + "” out of the wake engine. " + card.stillReach
            : "Not listening for “" + card.a.wakePhrase + "”. " + card.stillReach
      checked: card.listening
      foreground: card.s.foreground
      accent: card.s.accent
      fontFamily: card.s.fontFamily
      onToggled: card.page.setListen(card.aid, !card.listening)
    }
    Column {
      spacing: Style.space(3)
      AppText { s: card.s; font.pixelSize: Style.font.body; text: "Who may ask it" }
      AppLinks { page: card.page; a: card.a }
      AppAskAnyway { page: card.page; a: card.a }
    }
  }
}
