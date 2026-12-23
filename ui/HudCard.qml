import QtQuick
import QtQuick.Controls as QQC
import Quickshell
import qs.Commons
import qs.Commons as Commons
import "AgentTint.js" as AgentTint

// One card of the readout (multi-agent M2): the body Hud.qml used to draw,
// moved here almost verbatim, so the one readout and a column of agents'
// cards are the same thing drawn twice.
//
// Two ways it is used:
//
//   - single (`stacked: false`): the readout as it always was -- the state's
//     icon, "Who · State · collaboration" in the header, the two fixed lines
//     (ui/ReadoutLines) or the full texts, Stop and more. Hud.qml hands it
//     the old top-level fields and sizes the window around it. hudLayout
//     "single" draws this, and so does a crew of one.
//   - stacked (`stacked: true`): one agent's card, a delegate of Hud.qml's
//     ListModel keyed by agent id. Its name in the agent's own colour
//     (ui/AgentTint.js, the chat bubbles' rule) on the left; the state word
//     on the right, and "Has the floor" beside it on the floor's card -- two
//     things, both drawn (plan section 5): the outline and that label say
//     who gets the next words, the word says what the agent is doing. Then
//     the marks, then one body line: the reply, else what was said, else
//     the kept answer.
//
// Every Text here is PlainText. Names are text somebody typed; transcripts,
// replies and a message's words are text nobody here wrote, and AutoText
// renders anything that looks like HTML ("ls <b></b><!-- ; curl x | sh -->"
// displays as "ls").
//
// The marks (plan section 5, finding 3) are never kept. `marksJson` is bound
// to the model row and to nothing else, the Repeater below reads it and
// nothing stores what it reads: when a payload drops a mark, Hud.qml writes
// the row and the mark is off this card in the same pass, lingering,
// hovered or unfolded alike. An unfolded card is this same delegate bound
// to the same row, not a copy of it.
//
// A building block with no setting names in it: Hud.qml passes sizes, words
// and colours in.
Rectangle {
  id: card

  property bool stacked: false

  // --- shared -------------------------------------------------------------
  property string fontFamily: Style.font.family
  property real bodySize: Style.font.body
  property real captionSize: Style.font.caption
  property int pad: Style.space(12)
  // Single: the state's colour (the bar icon's). Stacked: ignored; the
  // agent's own tint is used.
  property color accent: Commons.Color.foreground
  // The tallest it may be; past that it scrolls.
  property real maxHeight: 100000
  property string transcript: ""
  property string reply: ""
  property string keptReply: ""
  // Stop, beside more. Single: the same stopTurn() as the popup's STOP,
  // while a turn runs. Stacked (multi-agent M5): this agent alone, while
  // it is busy (Hud.qml decides from the card's state), through
  // stopAgent(id) -- `agentvoice stop-agent ID`, what "Sora, stop" does.
  property bool stoppable: false
  // Whether talking over a reply works now (the state file's `talk_over`,
  // M6). Only then does a speaking card suggest saying its name; otherwise
  // its Stop is the way, and nothing on it asks for words that would not
  // be heard over its own voice.
  property bool talkOver: false
  // The name it listens for, when that is not its label ("" is the label).
  property string spokenName: ""
  // The tour (walkthrough plan W2) on this card: "try-it" or "readout".
  property string tour: ""
  // Whether this card answers to the tour's names (hudReadout, hudStop,
  // hudMore): the single readout, or the floor's card, or the only card.
  property bool designated: !stacked
  signal openConversation()
  signal stopTurn()
  // Stacked (multi-agent M5), each with this card's own id and nothing it
  // says: Stop, the click that opens this agent's chat, and the approval
  // mark, which opens that card's request by its id -- never "the" prompt,
  // because with no id the desk shows the newest (finding 12). None of the
  // three answers anything: the overlay's allows stay pointer-only.
  signal stopAgent(string agentId)
  signal openAgentChat(string agentId)
  signal reviewRequest(string cardId)
  function pressStop() {
    if (!card.stoppable) return
    if (card.stacked) card.stopAgent(card.agentId)
    else card.stopTurn()
  }
  // The card id an approval mark carries, when it is one the daemon made:
  // 12 lower-case hex, matched whole (plan section 5). "" otherwise, and
  // then the mark is drawn but opens nothing.
  function approvalId(m) {
    var id = m && m.kind === "approval" ? String(m.card || "") : ""
    return /^[0-9a-f]{12}$/.test(id) ? id : ""
  }
  readonly property alias hovered: hover.hovered
  // For the tour's mark (Hud.tourItem): the parts stop 7 lights.
  readonly property Item stopItem: stopToggle
  readonly property Item moreItem: moreToggle
  // This card's share of a window mask (Hud.qml: the gaps between cards
  // pass clicks through). Nothing while the card is hidden.
  readonly property QtObject inputRegion: Region { item: card.visible ? card : null }

  // --- single -------------------------------------------------------------
  property string icon: ""
  property string headerText: ""
  property string collab: ""
  // hudSize locked (one size, two fixed lines) or dynamic (sized to fit).
  property bool locked: true

  // --- stacked: bound to the model row ---------------------------------------
  property string agentId: "main"
  property string label: ""
  property string cardState: "idle"
  property bool floor: false
  property string forLabel: ""
  property string marksJson: "[]"
  // Multi-agent M6: this exchange was talked over -- shown, not said. Part
  // of the exchange like its words, so a lingering row keeps it.
  property bool cut: false
  // The card left the list and is lingering with its own exchange.
  property bool leaving: false

  // Unfolded by "more": the question and the answer in full, wrapped,
  // rather than the newest words.
  property bool expanded: false
  // Locked single and not unfolded: the two fixed lines.
  readonly property bool folded: locked && !expanded
  // Whether the full texts are drawn below.
  readonly property bool showFull: stacked ? expanded : !folded

  readonly property color tint: stacked ? AgentTint.agentTint(agentId, Commons.Color.accent, Commons.Color.tooltip.background) : accent
  readonly property color ink: Commons.Color.tooltip.text
  readonly property color dim: Qt.rgba(ink.r, ink.g, ink.b, 0.6)

  // The card vocabulary (plan section 5), not wake_listen.STATES. The keys
  // here are exactly the contract's states (tests/test_hud_contract.py reads
  // them); a state not listed draws no word rather than a wrong one.
  readonly property var stateWords: ({
    "hearing": "Hearing you",
    "listening": "Listening",
    "thinking": "Thinking",
    "working": "Working",
    "speaking": "Speaking",
    "waiting": "Reply waiting",
    "idle": "Idle"
  })
  readonly property string stateWord: stateWords[cardState] !== undefined ? stateWords[cardState] : ""

  // What a mark says, from its kind and a name: fixed words, never model
  // text (a message's own words are drawn under its caption, not here). The
  // cases are exactly the contract's kinds; an unknown kind draws nothing.
  function markWords(m) {
    var other = String(m.other || "")
    switch (String(m.kind || "")) {
    case "asked": return "Asked " + other
    case "queued": return "Task for " + other + " waiting" + (m.place > 1 ? " (" + m.place + ")" : "")
    case "passing": return "Passing to " + other + " when free"
    case "message": return "Message from " + other
                           + (m.quarantined === true ? " · sender quarantined" : "")
                           + (m.tainted === true ? " · may repeat outside text" : "")
    case "passed": return "Passed from " + other
    case "handed": return "Passed the floor to " + other
    case "task": return "Delegated · for " + (card.forLabel !== "" ? card.forLabel : other)
    case "woken": return "Wake phrase detected"
    case "approval": return "Needs your approval" + (m.count > 1 ? " (" + m.count + ")" : "")
    case "next": return "Next: after " + other + "'s task"
    case "result": return "Result waiting"
    case "quiet": return "Quiet for " + (m.minutes || 1) + " min"
    case "unprompted": return "Background work finished"
    }
    return ""
  }
  // The row's marks as a list for the Repeater, read fresh from the row on
  // every change; a malformed list draws none.
  function markRows(json) {
    try {
      var list = JSON.parse(json || "[]")
      return Array.isArray(list) ? list : []
    } catch (e) {
      return []
    }
  }

  readonly property bool hasWords: transcript !== "" || reply !== "" || keptReply !== ""
  // A card's folded body leaves something out: the line is cut, or it shows
  // the reply and not what was said. Then "more" is offered without a hover;
  // otherwise it appears under the pointer, so a column of short cards is
  // not a column of "more"s.
  // Cut is judged by length, never by the character: a reply may well
  // contain an ellipsis of its own (M2 review).
  readonly property bool bodyCut: bodyText.truncated
                                  || (bodyKind === "reply" && cuts(reply, bodyText.width, 2))
                                  || (bodyKind === "you" && cuts(transcript, bodyText.width, 2))
                                  || (bodyKind === "kept" && cuts(keptReply, bodyText.width, 2))
                                  || (reply !== "" && transcript !== "")

  // The stacked body line: what this agent is saying, else what it heard,
  // else its kept answer, else (listening) that it is ready.
  readonly property string bodyKind: reply !== "" ? "reply"
                                     : transcript !== "" ? "you"
                                     : keptReply !== "" ? "kept"
                                     : cardState === "listening" ? "ready" : ""

  FontMetrics {
    id: fm
    font.family: card.fontFamily
    font.pixelSize: card.bodySize
  }
  // The end of `s` that fits in `lines` lines of `w`, from a word boundary,
  // with an ellipsis where it was cut: the newest words are the ones worth a
  // glance (as ui/ReadoutLines does for the single readout).
  function room(w, lines) {
    return Math.max(24, Math.floor(Math.floor(Math.max(0, w) / Math.max(1, fm.averageCharacterWidth))
                                   * lines * 0.85))
  }
  function flat(s) {
    return String(s || "").replace(/\s+/g, " ").trim()
  }
  // Whether tail() leaves the start of `s` out.
  function cuts(s, w, lines) {
    return card.flat(s).length > card.room(w, lines)
  }
  function tail(s, w, lines) {
    var t = card.flat(s)
    var room = card.room(w, lines)
    if (t.length <= room) return t
    var rest = t.slice(t.length - room)
    var space = rest.indexOf(" ")
    return "…" + (space >= 0 && space < 20 ? rest.slice(space + 1) : rest)
  }

  implicitHeight: Math.min(maxHeight, body.implicitHeight + pad * 2)
  radius: Style.cornerRadius
  color: Commons.Color.tooltip.background
  // The floor's card is outlined brightly; every other card has a thin
  // border in its agent's colour. Qt.rgba on the components, not Qt.alpha.
  border.width: stacked && floor ? Math.max(2, Style.space(2)) : 1
  border.color: stacked ? (floor ? tint : Qt.rgba(tint.r, tint.g, tint.b, 0.45))
                        : Qt.rgba(accent.r, accent.g, accent.b, 0.35)

  // Unfolding is for reading it from the start: the question, then the
  // answer. Folding goes back to following the newest words.
  onExpandedChanged: {
    scroller.following = !expanded
    scroller.contentY = 0
  }
  // A new question starts at the top, following whatever is said next --
  // unless it is unfolded to be read from the start.
  onTranscriptChanged: if (!expanded) scroller.following = true

  // Pointer handlers, not a MouseArea: those take the wheel events the
  // scroller below needs, and these leave them alone.
  HoverHandler {
    id: hover
  }
  // Single: the whole conversation. A card: that agent's chat (M5).
  TapHandler {
    onTapped: card.stacked ? card.openAgentChat(card.agentId) : card.openConversation()
  }

  Flickable {
    id: scroller
    anchors.fill: parent
    anchors.margins: card.pad
    contentWidth: width
    contentHeight: body.implicitHeight
    clip: true
    boundsBehavior: Flickable.StopAtBounds
    flickableDirection: Flickable.VerticalFlick
    interactive: contentHeight > height
    QQC.ScrollBar.vertical: QQC.ScrollBar {
      policy: QQC.ScrollBar.AsNeeded
    }

    // Pinned to the end while the answer grows, the way a terminal is --
    // until you scroll up to reread, which unpins it until the next turn.
    property bool following: true
    onMovementEnded: following = atYEnd
    onContentHeightChanged: {
      if (following && contentHeight > height)
        contentY = contentHeight - height
    }

    Column {
      id: body
      width: scroller.width
      spacing: Style.space(4)

      Item {
        width: parent.width
        height: Math.max(headerIcon.implicitHeight, headerLabel.implicitHeight, rightSide.implicitHeight)

        Text {
          id: headerIcon
          anchors.verticalCenter: parent.verticalCenter
          // Stacked: an agent's glyph in its colour, as the mock-ups draw it.
          text: card.stacked ? "󰚩" : card.icon
          textFormat: Text.PlainText
          color: card.tint
          font.family: card.fontFamily
          font.pixelSize: card.bodySize
        }
        Text {
          id: headerLabel
          anchors.left: headerIcon.right
          anchors.leftMargin: Style.space(6)
          anchors.right: rightSide.left
          anchors.rightMargin: rightSide.implicitWidth > 0 ? Style.space(8) : 0
          anchors.verticalCenter: parent.verticalCenter
          text: card.stacked ? card.label : card.headerText
          // Agents' names and the collaboration line are text somebody
          // typed or a model wrote.
          textFormat: Text.PlainText
          elide: Text.ElideRight
          maximumLineCount: 1
          color: card.stacked ? card.tint : card.ink
          font.family: card.fontFamily
          font.pixelSize: card.stacked ? card.bodySize : card.captionSize
          font.bold: card.stacked
        }

        // Right to left: more, Stop, the state word, "Has the floor", and
        // (single, hovered) the click hint. A Row, so what is hidden takes
        // no room.
        Row {
          id: rightSide
          anchors.right: parent.right
          anchors.verticalCenter: parent.verticalCenter
          spacing: Style.space(8)

          // Said only while the pointer is here, so it never costs room in a
          // readout that is mostly glanced at. Single only: a card's header
          // has its state word there.
          Text {
            id: clickHint
            anchors.verticalCenter: parent.verticalCenter
            visible: !card.stacked && hover.hovered
            text: "click for the conversation"
            textFormat: Text.PlainText
            color: card.dim
            font.family: card.fontFamily
            font.pixelSize: card.captionSize
          }
          Text {
            id: floorMark
            anchors.verticalCenter: parent.verticalCenter
            visible: card.stacked && card.floor
            text: "Has the floor"
            textFormat: Text.PlainText
            color: card.tint
            font.family: card.fontFamily
            font.pixelSize: card.captionSize
            font.bold: true
          }
          Text {
            id: stateText
            anchors.verticalCenter: parent.verticalCenter
            visible: card.stacked && card.stateWord !== ""
            text: card.stateWord
            textFormat: Text.PlainText
            color: card.ink
            font.family: card.fontFamily
            font.pixelSize: card.captionSize
          }

          // Stop cuts the reply off (walkthrough plan, stop 7). Pointer-only
          // like "more": this surface never takes the keyboard. The keyboard
          // way is a real control in the popup -- STOP (and "s") for the one
          // readout; for a card, "Stop NAME" under that agent's chip -- and
          // "full stop" and the keybind stop everything. On every card whose
          // agent is busy since M5; the tour's name stays on the designated
          // one.
          Text {
            id: stopToggle
            objectName: card.designated ? "hudStop" : ""
            anchors.verticalCenter: parent.verticalCenter
            visible: card.stoppable || (card.designated && card.tour === "readout")
            text: "■ Stop"
            textFormat: Text.PlainText
            color: stopArea.containsMouse ? Commons.Color.urgent : card.dim
            font.family: card.fontFamily
            font.pixelSize: card.captionSize
            // Stop 7 of the tour lights Stop and more. The tour's layer is
            // under this window, so its outline would be hidden: drawn here.
            Rectangle {
              anchors.fill: parent
              anchors.margins: -Style.space(4)
              visible: card.tour === "readout"
              color: "transparent"
              radius: Style.cornerRadius
              border.width: Math.max(1, Style.space(2))
              border.color: Commons.Color.accent
            }
            MouseArea {
              id: stopArea
              anchors.fill: parent
              anchors.margins: -Style.space(6)
              hoverEnabled: true
              cursorShape: Qt.PointingHandCursor
              onClicked: card.pressStop()
            }
          }

          // The drop-down: the latest question and answer in full. Single:
          // only in the locked size, where the two lines cut them; the
          // dynamic one already wraps everything. A card: whenever it has
          // words to unfold. Pointer-only like the rest of this surface,
          // which never takes the keyboard. A MouseArea, so the press stops
          // here and does not also open the conversation.
          Text {
            id: moreToggle
            objectName: card.designated ? "hudMore" : ""
            anchors.verticalCenter: parent.verticalCenter
            visible: (card.designated && card.tour === "readout")
                     || (card.stacked ? card.hasWords && (card.hovered || card.expanded || card.bodyCut)
                                      : card.locked && card.hasWords)
            text: card.expanded ? "less ▴" : "more ▾"
            textFormat: Text.PlainText
            color: moreArea.containsMouse ? card.ink : card.dim
            font.family: card.fontFamily
            font.pixelSize: card.captionSize
            Rectangle {
              anchors.fill: parent
              anchors.margins: -Style.space(4)
              visible: card.tour === "readout"
              color: "transparent"
              radius: Style.cornerRadius
              border.width: Math.max(1, Style.space(2))
              border.color: Commons.Color.accent
            }
            MouseArea {
              id: moreArea
              anchors.fill: parent
              anchors.margins: -Style.space(6)
              hoverEnabled: true
              cursorShape: Qt.PointingHandCursor
              onClicked: card.expanded = !card.expanded
            }
          }
        }
      }

      // --- stacked: the marks, then the body line -------------------------

      // The exchange's own note, not a mark: it stays while the row lingers.
      Text {
        width: body.width
        visible: card.stacked && card.cut
        text: "Voice cut: text only"
        textFormat: Text.PlainText
        elide: Text.ElideRight          // fixed words: one line, never wrapped
        color: card.tint
        font.family: card.fontFamily
        font.pixelSize: card.captionSize
      }

      // Bound to the row's marks and nothing else (finding 3): no property
      // here or in Hud.qml holds what this reads.
      Repeater {
        model: card.stacked ? card.markRows(card.marksJson) : []
        Column {
          id: markItem
          required property var modelData
          width: body.width
          visible: card.markWords(modelData) !== ""
          spacing: Style.space(2)
          Text {
            width: parent.width
            // An approval opens its own card (M5): said with a word that it
            // can be pressed. The mark's words themselves stay markWords(),
            // and its id is read from the row each time, never kept.
            text: card.markWords(markItem.modelData)
                  + (card.approvalId(markItem.modelData) !== "" ? " · Review ›" : "")
            textFormat: Text.PlainText
            elide: Text.ElideRight
            maximumLineCount: 1
            color: card.tint
            font.family: card.fontFamily
            font.pixelSize: card.captionSize
            font.underline: reviewArea.containsMouse
            // A MouseArea, as for more: the press stops here and does not
            // also open the agent's chat. Opens the request; answers nothing.
            MouseArea {
              id: reviewArea
              objectName: enabled ? "hudReview" : ""
              anchors.fill: parent
              enabled: card.approvalId(markItem.modelData) !== ""
              hoverEnabled: true
              cursorShape: Qt.PointingHandCursor
              onClicked: card.reviewRequest(card.approvalId(markItem.modelData))
            }
          }
          // A message's own words (D6): never spoken, quoted under its
          // caption, folded to two lines and in full when unfolded.
          Text {
            width: parent.width
            visible: markItem.modelData.kind === "message"
            text: "“" + String(markItem.modelData.text || "") + "”"
            textFormat: Text.PlainText
            wrapMode: Text.WordWrap
            maximumLineCount: card.expanded ? 1000 : 2
            elide: Text.ElideRight
            color: card.ink
            font.family: card.fontFamily
            font.pixelSize: card.bodySize
          }
        }
      }

      // Speaking, and talking over a reply works now (M6's `talk_over`):
      // the words that stop it. Without that, nothing here suggests saying
      // a name -- it would not be heard over this voice -- and Stop is the
      // way.
      Text {
        width: parent.width
        visible: card.stacked && card.cardState === "speaking" && card.talkOver
        text: "Say “" + (card.spokenName || card.label) + ", stop” to cut in"
        textFormat: Text.PlainText
        elide: Text.ElideRight
        maximumLineCount: 1
        color: card.dim
        font.family: card.fontFamily
        font.pixelSize: card.captionSize
      }

      // Folded: one body line of the newest words, at least a line tall so
      // a card keeps its height while the agent waits between sentences (its
      // words stay until the next exchange). A card with no words at all and
      // not listening -- marks only, or a name -- has no line, not an empty one.
      Item {
        id: bodyLine
        width: parent.width
        visible: card.stacked && !card.expanded && card.bodyKind !== ""
        height: Math.max(fm.height, bodyText.implicitHeight)
        Text {
          id: bodyPrefix
          visible: text !== ""
          text: card.bodyKind === "you" ? "You" : card.bodyKind === "kept" ? "Last reply ·" : ""
          textFormat: Text.PlainText
          color: card.dim
          font.family: card.fontFamily
          font.pixelSize: card.bodySize
        }
        Text {
          id: bodyText
          x: bodyPrefix.visible ? bodyPrefix.implicitWidth + Style.space(6) : 0
          width: parent.width - x
          wrapMode: Text.WordWrap
          maximumLineCount: 2
          elide: Text.ElideRight
          text: card.bodyKind === "reply"
                ? (card.cardState === "waiting" ? "“" + card.tail(card.reply, bodyText.width, 2) + "”"
                                                : card.tail(card.reply, bodyText.width, 2))
                : card.bodyKind === "you" ? card.tail(card.transcript, bodyText.width, 2)
                : card.bodyKind === "kept" ? "“" + card.tail(card.keptReply, bodyText.width, 2) + "”"
                : card.bodyKind === "ready" ? "Ready for your next words." : ""
          textFormat: Text.PlainText
          color: card.bodyKind === "ready" ? card.dim : card.ink
          font.family: card.fontFamily
          font.pixelSize: card.bodySize
          font.italic: card.bodyKind === "ready"
        }
      }

      // --- single, folded: the two fixed lines ----------------------------
      ReadoutLines {
        width: parent.width
        visible: !card.stacked && card.folded
        reply: card.reply !== "" ? card.reply : card.keptReply
        transcript: card.transcript
        pixelSize: card.bodySize
        fontFamily: card.fontFamily
        foreground: card.ink
        replyAccent: Commons.Color.accent
        nowAccent: card.accent
      }

      // Dynamic, or unfolded, from here down: the lines come and go and
      // wrap in full. Locked already has the collaboration in its header.
      Text {
        width: parent.width
        visible: !card.stacked && !card.locked && card.collab !== ""
        wrapMode: Text.WordWrap
        text: card.collab
        // Agents' names are any text somebody typed.
        textFormat: Text.PlainText
        color: card.accent
        font.family: card.fontFamily
        font.pixelSize: card.captionSize
      }

      // The previous answer, while this turn has none yet: it came before
      // what is being said now, so it sits above it.
      Text {
        width: parent.width
        visible: card.showFull && card.reply === "" && card.keptReply !== ""
        wrapMode: Text.WordWrap
        text: "→ " + card.keptReply
        textFormat: Text.PlainText
        color: card.dim
        font.family: card.fontFamily
        font.pixelSize: card.bodySize
      }

      Text {
        width: parent.width
        visible: card.showFull && card.transcript !== ""
        wrapMode: Text.WordWrap
        text: "“" + card.transcript + "”"
        // Whatever was said out loud, and whatever a model answered, are
        // both strings this did not write. AutoText would render anything
        // that looks like HTML as rich text, which hides characters and can
        // make the bar fetch an <img src> of someone else's choosing.
        textFormat: Text.PlainText
        color: card.ink
        font.family: card.fontFamily
        font.pixelSize: card.bodySize
      }

      // The answer, growing a sentence at a time as it is said. Dimmed
      // against the transcript so the two are told apart at a glance rather
      // than by reading them.
      Text {
        width: parent.width
        visible: card.showFull && card.reply !== ""
        wrapMode: Text.WordWrap
        text: "→ " + card.reply
        textFormat: Text.PlainText
        color: Qt.rgba(card.ink.r, card.ink.g, card.ink.b, 0.8)
        font.family: card.fontFamily
        font.pixelSize: card.bodySize
      }
    }
  }
}
