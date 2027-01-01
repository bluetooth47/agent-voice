import QtQuick
import qs.Commons
import qs.Ui

// What an application agent asks for, against what was approved, whether its
// program can hold it, and Approve, Revoke and Remove. In the open while
// it waits for an answer; under Access once it is approved.
Card {
  id: card

  required property var page
  required property var a
  readonly property var s: page.s
  readonly property string aid: a.id
  readonly property bool approved: a.state === "approved"
  readonly property bool canApprove: a.state === "unapproved" || a.state === "changed"
  readonly property var changedFiles: a.state === "changed" ? page.list(a.changed) : []
  readonly property bool hasEntry: page.entryOf(aid) !== null
  readonly property var backend: a.backend && typeof a.backend === "object" ? a.backend : null
  readonly property bool focusedOnly: page.focusedOnly(a)
  readonly property var also: page.alsoLoadsOf(a)
  readonly property var links: page.list(a.links)
  readonly property string refusal: page.approveRefusal(a)
  property bool tableOpen: false
  // Once approved this is a record, one press away; until then all of it shows.
  property bool recordOpen: false
  readonly property bool whole: !approved || recordOpen
  // Set while the first list at the top still waits: one filled button at a time.
  property bool second: false
  // What it asks for, and in one line what it does not. A thing that was
  // approved and is asked for no more is a change, and keeps its row.
  readonly property var asked: {
    var all = a.asks ? page.askRows(a) : []
    function none(r) { return r.asks === "none" && !r.differs }
    var called = a.asks ? [{ label: "ID", asks: aid, was: "", differs: false }] : []
    return { rows: called.concat(all.filter(function(r) { return !none(r) })), none: all.filter(none).map(function(r) { return r.label.toLowerCase() }) }
  }
  // An armed question is about the agent it was asked of.
  onAidChanged: { revoke.disarm(); remove.disarm(); tableOpen = false; recordOpen = false }

  title: approved ? "What you approved" : a.state === "changed" ? "It changed since you approved it"
         : a.state === "refused" ? "It can't be used" : "Waiting for your approval"
  highlighted: canApprove
  raised: true
  foreground: s.foreground
  accent: s.accent
  fontFamily: s.fontFamily

  // Why it is refused or not approved (Agent Voice's own sentence).
  AppText {
    s: card.s
    tone: card.a.state === "changed" ? "" : "alert"
    text: card.a.state === "changed" && card.changedFiles.length > 0 ? "Changed: " + card.changedFiles.join(", ")
          : card.a.state !== "unapproved" && card.page.plain(card.a.why) !== "" ? "⚠  " + String(card.a.why).slice(0, 400) : ""
  }
  AppText {
    s: card.s
    wrapMode: Text.WrapAnywhere
    text: card.changedFiles.indexOf("instructions") >= 0 && card.a.manifest && card.page.plain(card.a.manifest.instructions) !== ""
          ? "Read it first: " + (card.page.folder || "~/.config/agentvoice/app-agents") + "/" + card.aid + "/" + card.a.manifest.instructions : ""
  }

  // Two columns where there is room: what it asks for, and beside it what the
  // answer rests on. All of it is always there; nothing here folds away but the
  // table of programs.
  TextLink {
    objectName: "record:" + card.aid
    visible: card.approved
    font.pixelSize: Style.font.bodySmall
    text: card.recordOpen ? "▾ Hide what it asks for" : "▸ Show what it asks for, and what else is read"
    accessibleName: (card.recordOpen ? "Hide" : "Show") + " what you approved for " + card.aid
    color: card.s.accent
    foreground: card.s.foreground
    accent: card.s.accent
    onActivated: card.recordOpen = !card.recordOpen
  }
  Flow {
    id: halves
    visible: card.whole
    width: parent.width
    spacing: Style.space(24)
    readonly property bool two: width >= Style.space(620)
    Column {
      width: halves.two ? Math.floor((halves.width - halves.spacing) * 0.58) : halves.width
      spacing: Style.space(7)
  AppText { s: card.s; tone: "dim"; text: card.a.state === "refused" ? "Its folder: " + card.aid : "" }

  // --- what it asks for, against what was approved -----------------------------------
      AppText { s: card.s; visible: !!card.a.asks && text !== card.a.about; text: card.page.plain(card.a.job) }
      AppText {
        s: card.s
        font.bold: true
        visible: !!card.a.asks
        text: card.approved ? "Asks for, as approved" : card.a.state === "changed" ? "Asks for now, against what you approved" : "Asks for"
      }
      Repeater {
        model: card.asked.rows
        delegate: Column {
          id: arow
          required property var modelData
          readonly property real labelW: Math.min(Style.space(130), width * 0.36)
          width: parent ? parent.width : 0
          spacing: Style.space(1)
          Row {
            width: parent.width
            spacing: Style.space(8)
            AppText { s: card.s; tone: "dim"; width: arow.labelW; text: arow.modelData.label }
            Column {
              width: parent.width - arow.labelW - parent.spacing
              Repeater {
                model: arow.modelData.lines || [{ words: arow.modelData.asks, added: arow.modelData.differs }]
                delegate: AppText {
                  required property var modelData
                  s: card.s
                  tone: modelData.added ? "alert" : ""
                  text: modelData.words
                }
              }
            }
          }
          AppText {
            s: card.s
            tone: "dim"
            x: arow.labelW + Style.space(8)
            width: parent.width - x
            text: arow.modelData.differs ? "You approved: " + arow.modelData.was : ""
          }
        }
      }
      AppText {
        s: card.s
        tone: "dim"
        text: card.asked.none.length > 0 ? "Doesn't ask for: " + card.asked.none.join(", ") + "." : ""
      }
    }
    Column {
      width: halves.two ? halves.width - halves.spacing - Math.floor((halves.width - halves.spacing) * 0.58) : halves.width
      spacing: Style.space(10)
      AppText {
        s: card.s
        tone: "dim"
        visible: card.a.state === "unapproved" && !!card.a.asks
        text: "Nothing is granted yet. Approving grants exactly this, for the files as they are now (fingerprint " + String(card.a.fingerprint).slice(0, 8) + "…)."
      }
      // --- the backend support table (G1 item 11) ---------------------------------------------
      Column {
        width: parent.width
        spacing: Style.space(4)
        visible: card.backend !== null && card.a.state !== "refused"
        AppText {
          s: card.s
          tone: card.backend !== null && card.backend.ok ? "dim" : "alert"
          text: card.backend === null ? "" : card.backend.ok && card.focusedOnly
                ? "Runs on " + card.s.programLabel(card.backend.program) + (card.page.personOnly(card.a) ? ", for you only. No other agent can use it there." : ".")
                : card.backend.ok
                ? "Runs on " + card.s.programLabel(card.backend.program) + ", which can enforce everything it asks for."
                : "⚠  Cannot run on " + (card.s.programLabel(card.backend.program) || "its program") + " yet: " + String(card.backend.why || "").slice(0, 300)
        }
        TextLink {
          font.pixelSize: Style.font.bodySmall
          width: Math.min(implicitWidth, parent.width)
          wrapMode: Text.Wrap
          text: card.tableOpen ? "Hide what each program enforces" : "Show what each program enforces"
          accessibleName: (card.tableOpen ? "Hide" : "Show") + " the backend table for " + card.aid
          color: card.s.accent
          foreground: card.s.foreground
          accent: card.s.accent
          onActivated: card.tableOpen = !card.tableOpen
        }
        Column {
          id: table
          width: parent.width
          visible: card.tableOpen && card.backend !== null
          spacing: Style.space(2)
          readonly property real labelW: width * 0.34
          readonly property real colW: (width - labelW) / 2
          Row {
            AppText { s: card.s; tone: "dim"; width: table.labelW; text: "Rule" }
            AppText { s: card.s; tone: "dim"; width: table.colW; text: "For you" }
            AppText { s: card.s; tone: "dim"; width: table.colW; text: "For other agents" }
          }
          Repeater {
            model: card.backend !== null ? card.page.ruleOrder : []
            delegate: Row {
              id: rule
              required property var modelData
              AppText { s: card.s; width: table.labelW; text: card.page.ruleNames[rule.modelData] || rule.modelData }
              AppText { s: card.s; width: table.colW; tone: card.page.cellOk(card.backend.person, rule.modelData) ? "" : "dim"; text: card.page.cell(card.backend.person, rule.modelData) }
              AppText { s: card.s; width: table.colW; tone: card.page.cellOk(card.backend.callers, rule.modelData) ? "" : "dim"; text: card.page.cell(card.backend.callers, rule.modelData) }
            }
          }
        }
      }
      // --- what Claude Code also reads (G1 item 26 part 4) --------------------------------------
      // The one sentence naming the files approval does not cover, accepted with
      // the approval (or, once approved, with Accept): until then it does not
      // start on Claude Code. Accept is on the page itself (AppAlso).
      Column {
        width: parent.width
        spacing: Style.space(4)
        visible: card.also !== null && card.a.state !== "refused" && (card.canApprove || card.also.accepted)
        // Whole, never cut: Approve and Accept save the digest of exactly this.
        AppText { s: card.s; text: card.also !== null ? card.also.sentence : "" }
        AppText { s: card.s; tone: "dim"; text: card.canApprove ? "Approving also accepts these." : "You accepted these." }
      }
      AppLinks { page: card.page; a: card.a; visible: !card.hasEntry && card.links.length > 0 }
      // What approving switches on beside what it asks for.
      AppText {
        objectName: "wakes:" + card.aid
        s: card.s
        text: !card.canApprove || card.page.plain(card.a.wakePhrase) === "" ? ""
              : card.page.wakesThen(card.a) ? "Once approved, saying “" + card.a.wakePhrase + "” wakes it." : "Its wake phrase, “" + card.a.wakePhrase + "”, is not listened for."
      }
      AppText {
        s: card.s
        tone: "dim"
        text: !card.hasEntry && card.a.state !== "refused" ? "You can turn that off under Access, and choose there what it runs on." : ""
      }
    }
  }

  // --- approve --------------------------------------------------------------------------
  AppHeldLine { id: heldWhole; visible: card.canApprove; s: card.s; agent: card.a; full: true; size: Style.font.bodySmall; width: parent.width; height: implicitHeight }
  // What its program can't be held to, whole, whoever draws it.
  AppText { s: card.s; text: card.canApprove && heldWhole.implicitHeight === 0 && card.a.held ? card.page.plain(card.a.held.disclosure) : "" }
  Repeater {
    model: card.canApprove ? card.page.loosenRows(card.aid, card.a.choiceDefaults) : []
    delegate: AppText {
      required property var modelData
      s: card.s
      text: "The saved choice for " + modelData.label + " no longer fits. The new default is " + modelData.now + "."
    }
  }
  Flow {
    width: parent.width
    spacing: Style.space(8)
    AppButton {
      objectName: "approve:" + card.aid
      visible: card.canApprove
      text: card.a.state === "changed" ? "Approve the changes" : "Approve"
      primary: !card.second
      enabled: card.refusal === ""
      opacity: enabled ? 1 : 0.5
      tooltipText: card.refusal !== "" ? card.refusal
                   : "Grants what is listed above, for these files exactly." + (card.also !== null ? " Also accepts what Claude Code reads beside them, named above." : "")
      ink: card.s.foreground
      accent: card.s.accent
      fontFamily: card.s.fontFamily
      onClicked: card.page.approve(card.a)
    }
    DangerButton {
      id: revoke
      questionLines: 8
      objectName: "revoke:" + card.aid
      visible: card.hasEntry
      text: "Revoke"
      question: "Revoke the approval of " + (card.a.name || card.aid) + "? Its Crew map links go with it."
      confirmText: "Revoke"
      maxWidth: card.width - Style.space(24)
      busy: card.page.job !== null
      foreground: card.s.foreground
      fontFamily: card.s.fontFamily
      onConfirmed: card.page.revokeAgent(card.aid)
    }
    DangerButton {
      id: remove
      questionLines: 8
      objectName: "remove:" + card.aid
      text: "Remove"
      question: "Remove " + (card.a.name || card.aid) + "? It is revoked, its Crew map links go with it, and its folder moves to the trash."
      confirmText: "Remove"
      maxWidth: card.width - Style.space(24)
      busy: card.page.job !== null
      foreground: card.s.foreground
      fontFamily: card.s.fontFamily
      onConfirmed: card.page.removeAgent(card.aid)
    }
  }
  AppText { s: card.s; tone: "alert"; text: card.canApprove ? card.refusal : "" }
}
