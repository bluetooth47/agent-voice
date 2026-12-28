import QtQuick
import Quickshell.Io
import qs.Commons
import qs.Commons as Commons
import qs.Ui
import ".."
import "../ui"

// All, on the Agents page: every agent with its settings and what is wrong
// with it in full, in the order they are listed (dragged or moved with the
// arrow keys; the main agent stays first), the trash, and the folders no
// agent uses. Removing an agent is on its own Advanced tab; putting one back
// is here.
Column {
  id: page

  required property var s
  // On screen now.
  property bool active: false
  // An agent was clicked: where it is in voiceAgents, -1 for the main one.
  signal opened(int index)

  width: parent ? parent.width : 0
  spacing: Style.space(12)

  Process { id: opener }
  HeldLine { id: waiting; s: page.s; visible: false; height: 0 }
  function openFolder(path) {
    opener.command = ["xdg-open", path]
    opener.running = true
  }
  function when(at) {
    return at > 0 ? Qt.formatDateTime(new Date(at * 1000), "MMM d, h:mm AP") : ""
  }

  // --- the order ------------------------------------------------------------------
  // Places are in voiceAgents; the main agent has none and stays first.
  // The one being dragged, and the place it would land, or -1.
  property int dragFrom: -1
  property int dragTo: -1
  // Places mean nothing once the list has changed under the hand (another
  // program, or the shell): the drag is over, and nothing moves.
  readonly property string order: page.s.voiceAgents.map(function(a) { return page.s.agentId(a || {}) }).join(" ")
  onOrderChanged: if (page.dragFrom >= 0) {
    page.dragFrom = -1
    page.dragTo = -1
    page.s.folders.note = "Not moved: the agents changed while you were dragging."
  }
  // The place under the pointer, `y` down the list of rows.
  function placeAt(y) {
    var n = page.s.voiceAgents.length
    for (var i = 1; i <= n; i++) {
      var row = agentRows.itemAt(i)
      if (row && y < row.y + row.height + list.spacing / 2) return i - 1
    }
    return n - 1
  }
  // The handle at that place takes the focus.
  signal focusPlace(int at)
  function move(from, to) {
    if (!page.s.folders.move(from, to)) return false
    // The rows are by place, not by agent: the focus follows the agent.
    Qt.callLater(function() { page.focusPlace(to) })
    return true
  }

  Card {
    objectName: "allAgents"
    width: parent.width
    title: "All agents"
    foreground: page.s.foreground
    fontFamily: page.s.fontFamily
    Column {
      id: list
      width: parent.width
      spacing: Style.space(6)
      Text {
        width: parent.width
        wrapMode: Text.WordWrap
        textFormat: Text.PlainText
        text: "Each is woken by its own name and keeps its own conversation. They can work " +
            "at the same time; they speak one at a time, and never over you. Drag ⋮⋮, or " +
            "focus it and press Up or Down, to change the order."
        color: page.s.dim
        font.family: page.s.fontFamily
        font.pixelSize: Style.font.caption
      }
      Repeater {
        id: agentRows
        // By count, as the roster's.
        model: page.s.voiceAgents.length + 1
        Column {
          id: row
          required property int index
          readonly property int at: index - 1
          width: parent.width
          spacing: Style.space(4)
          Connections {
            target: page
            function onFocusPlace(at) { if (at === row.at) handle.forceActiveFocus() }
          }
          // Where a dragged one would land: above this row going up, under
          // it going down (the one dragged is taken out first).
          Rectangle {
            width: parent.width
            height: Math.max(2, Style.space(2))
            visible: page.dragFrom >= 0 && row.at === page.dragTo && page.dragTo < page.dragFrom
            color: page.s.accent
          }
          AgentContext {
            id: who
            s: page.s
            agentId: row.at < 0 ? "main" : page.s.agentId(page.s.voiceAgents[row.at] || {})
            at: row.at
            held: waiting
          }
          Row {
            width: parent.width
            // The handle. The main agent's place is fixed, so it has none.
            Item {
              id: handle
              width: Style.space(22)
              height: Style.space(30)
              opacity: row.at < 0 ? 0 : 1
              enabled: row.at >= 0
              activeFocusOnTab: row.at >= 0
              Accessible.role: Accessible.Button
              Accessible.name: "Move " + who.label + ": drag it, or press Up or Down"
              Accessible.focusable: row.at >= 0
              Accessible.ignored: row.at < 0
              Keys.onUpPressed: page.move(row.at, row.at - 1)
              Keys.onDownPressed: page.move(row.at, row.at + 1)
              Text {
                anchors.centerIn: parent
                text: "⋮⋮"
                textFormat: Text.PlainText
                color: handle.activeFocus || handleArea.containsMouse ? page.s.accent : page.s.dim
                font.family: page.s.fontFamily
                font.pixelSize: Style.font.body
              }
              MouseArea {
                id: handleArea
                anchors.fill: parent
                hoverEnabled: true
                // The page's own scrolling must not take the drag over.
                preventStealing: true
                cursorShape: pressed ? Qt.ClosedHandCursor : Qt.OpenHandCursor
                onPressed: function(e) {
                  handle.forceActiveFocus()
                  page.dragFrom = row.at
                  page.dragTo = row.at
                }
                onPositionChanged: function(e) {
                  if (page.dragFrom >= 0) page.dragTo = page.placeAt(handleArea.mapToItem(list, e.x, e.y).y)
                }
                onReleased: {
                  var from = page.dragFrom, to = page.dragTo
                  page.dragFrom = -1
                  page.dragTo = -1
                  if (from >= 0 && to !== from) page.move(from, to)
                }
                onCanceled: { page.dragFrom = -1; page.dragTo = -1 }
              }
              Tip { tipText: "Drag to change the order, or press Up or Down"; shown: handleArea.containsMouse && !handleArea.pressed; fontFamily: page.s.fontFamily }
            }
            HeaderStrip {
              width: parent.width - handle.width
              // It opens the agent rather than unfolding.
              controlled: true
              dimmed: !who.on
              name: who.label
              status: (who.wake !== "" ? "“" + who.wake + "” · " : "") + (who.on ? who.status : "switched off")
              tone: who.on ? page.s.statusTone(who.status) : "idle"
              // HeaderStrip keeps the first ones when there is little room.
              pills: who.chips.slice().reverse()
              problem: who.problem
              warning: who.ruleOfTwo
              foreground: page.s.foreground
              accent: page.s.accent
              urgent: page.s.urgent
              fontFamily: page.s.fontFamily
              onToggled: page.opened(row.at)
            }
          }
          Text {
            x: Style.space(34)
            width: parent.width - x
            visible: text !== ""
            wrapMode: Text.WordWrap
            textFormat: Text.PlainText
            text: [who.folderSummary, who.foundOn > 0 ? "found tools switched on: " + who.foundOn : ""]
                  .filter(Boolean).join(" · ")
            color: page.s.dim
            font.family: page.s.fontFamily
            font.pixelSize: Style.font.caption
          }
          Rectangle {
            width: parent.width
            height: Math.max(2, Style.space(2))
            visible: page.dragFrom >= 0 && row.at === page.dragTo && page.dragTo > page.dragFrom
            color: page.s.accent
          }
        }
      }
    }
  }

  // What the last folder operation did, or why it failed.
  Text {
    width: parent.width
    visible: page.s.folders.done !== ""
    wrapMode: Text.WrapAnywhere
    textFormat: Text.PlainText
    text: page.s.folders.done
    color: page.s.foreground
    font.family: page.s.fontFamily
    font.pixelSize: Style.font.caption
  }
  Text {
    width: parent.width
    visible: page.s.folders.note !== ""
    wrapMode: Text.WordWrap
    textFormat: Text.PlainText
    text: page.s.folders.note
    color: page.s.urgent
    font.family: page.s.fontFamily
    font.pixelSize: Style.font.caption
  }

  // Two across when there is room for two.
  CardGrid {
    width: parent.width
    wideAt: Style.space(700)

    Card {
      objectName: "agentTrash"
      title: "Trash"
      foreground: page.s.foreground
      accent: page.s.accent
      fontFamily: page.s.fontFamily
      Column {
        width: parent.width
        spacing: Style.space(8)
        Text {
          width: parent.width
          wrapMode: Text.WordWrap
          textFormat: Text.PlainText
          text: "Removed agents, each with its folder and settings. Restore puts one back as it was."
          color: page.s.dim
          font.family: page.s.fontFamily
          font.pixelSize: Style.font.caption
        }
        Text {
          width: parent.width
          visible: page.s.folders.trash.length === 0
          wrapMode: Text.WordWrap
          textFormat: Text.PlainText
          text: "The trash is empty."
          color: page.s.dim
          font.family: page.s.fontFamily
          font.pixelSize: Style.font.caption
        }
        Repeater {
          model: page.s.folders.trash
          Item {
            id: trashRow
            required property var modelData
            readonly property string label: String(modelData.label || "") || String(modelData.id)
            readonly property string problem: String(modelData.problem || "")
            width: parent.width
            height: Math.max(trashText.implicitHeight, restoreButton.height)
            Column {
              id: trashText
              anchors.left: parent.left
              anchors.right: restoreButton.left
              anchors.rightMargin: Style.space(8)
              anchors.verticalCenter: parent.verticalCenter
              Text {
                width: parent.width
                wrapMode: Text.Wrap
                textFormat: Text.PlainText
                text: trashRow.label + (trashRow.modelData.orphan === true ? "  (a folder no agent used)" : "")
                color: page.s.foreground
                font.family: page.s.fontFamily
                font.pixelSize: Style.font.body
              }
              Text {
                width: parent.width
                wrapMode: Text.Wrap
                textFormat: Text.PlainText
                text: "removed " + page.when(Number(trashRow.modelData.at)) +
                      (trashRow.problem !== "" ? "  ·  cannot be restored: " + trashRow.problem : "")
                color: trashRow.problem !== "" ? page.s.urgent : page.s.dim
                font.family: page.s.fontFamily
                font.pixelSize: Style.font.caption
              }
            }
            ActionButton {
              id: restoreButton
              anchors.right: parent.right
              anchors.verticalCenter: parent.verticalCenter
              text: "Restore"
              accessibleName: "Restore " + trashRow.label
              bordered: true
              focusable: true
              enabled: !page.s.folders.busy && trashRow.problem === ""
              foreground: page.s.foreground
              fontFamily: page.s.fontFamily
              onClicked: page.s.folders.restore(String(trashRow.modelData.name))
            }
          }
        }
      }
    }

    Card {
      visible: page.s.folders.orphans.length > 0
      objectName: "strayFolders"
      title: "Folders with no agent"
      foreground: page.s.foreground
      accent: page.s.accent
      fontFamily: page.s.fontFamily
      Column {
        width: parent.width
        spacing: Style.space(8)
        Text {
          width: parent.width
          wrapMode: Text.WordWrap
          textFormat: Text.PlainText
          text: "No agent in the settings uses these, so nothing reads them. Usually left by a hand edit of the agent list."
          color: page.s.dim
          font.family: page.s.fontFamily
          font.pixelSize: Style.font.caption
        }
        Repeater {
          model: page.s.folders.orphans
          // A Flow, so the question under Move to trash has room.
          Flow {
            id: orphanRow
            required property var modelData
            width: parent.width
            spacing: Style.space(8)
            Text {
              width: Math.min(implicitWidth, orphanRow.width)
              height: Math.max(implicitHeight, openOrphan.height)
              verticalAlignment: Text.AlignVCenter
              wrapMode: Text.WrapAnywhere
              textFormat: Text.PlainText
              text: String(orphanRow.modelData)
              color: page.s.foreground
              font.family: "monospace"
              font.pixelSize: Style.font.caption
            }
            ActionButton {
              id: openOrphan
              text: "Open"
              accessibleName: "Open the folder " + String(orphanRow.modelData)
              bordered: true
              focusable: true
              foreground: page.s.foreground
              fontFamily: page.s.fontFamily
              onClicked: page.openFolder(page.s.dataHome + "/agentvoice/agents/" + String(orphanRow.modelData))
            }
            DangerButton {
              text: "Move to trash"
              question: "Move " + String(orphanRow.modelData) + " to the trash?"
              confirmText: "Move"
              maxWidth: orphanRow.width
              enabled: !page.s.folders.busy
              foreground: page.s.foreground
              urgent: page.s.urgent
              fontFamily: page.s.fontFamily
              onConfirmed: page.s.folders.trashOrphan(String(orphanRow.modelData))
            }
          }
        }
      }
    }
  }
}
