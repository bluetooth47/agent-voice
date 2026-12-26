import QtQuick
import Quickshell.Io
import qs.Commons
import qs.Commons as Commons
import qs.Ui
import ".."
import "../ui"

// All, on the Agents page: every agent with its settings and what is wrong
// with it in full, the trash, and the folders no agent uses. Removing an
// agent is on its own Advanced tab; putting one back is here.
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
  function openFolder(path) {
    opener.command = ["xdg-open", path]
    opener.running = true
  }
  function when(at) {
    return at > 0 ? Qt.formatDateTime(new Date(at * 1000), "MMM d, h:mm AP") : ""
  }

  Card {
    objectName: "allAgents"
    width: parent.width
    title: "All agents"
    subtitle: "Each is woken by its own name and keeps its own conversation. They can work " +
              "at the same time; they speak one at a time, and never over you."
    foreground: page.s.foreground
    fontFamily: page.s.fontFamily
    Repeater {
      // By count, as the roster's.
      model: page.s.voiceAgents.length + 1
      Column {
        id: row
        required property int index
        readonly property int at: index - 1
        width: parent.width
        spacing: Style.space(4)
        AgentContext {
          id: who
          s: page.s
          agentId: row.at < 0 ? "main" : page.s.agentId(page.s.voiceAgents[row.at] || {})
          at: row.at
        }
        HeaderStrip {
          width: parent.width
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
        Text {
          x: Style.space(12)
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

  SettingRow {
    width: parent.width
    stacked: true
    label: "Trash"
    hint: "Removed agents, each with its folder and settings. Restore puts one back as it was."
    foreground: page.s.foreground
    fontFamily: page.s.fontFamily
    Column {
      width: parent.width
      spacing: Style.space(4)
      Text {
        visible: page.s.folders.trash.length === 0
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
          width: parent.width
          height: Math.max(trashText.implicitHeight, restoreButton.height)
          Text {
            id: trashText
            anchors.left: parent.left
            anchors.right: restoreButton.left
            anchors.rightMargin: Style.space(8)
            anchors.verticalCenter: parent.verticalCenter
            wrapMode: Text.WordWrap
            textFormat: Text.PlainText
            text: (String(trashRow.modelData.label || "") || String(trashRow.modelData.id)) +
                  (trashRow.modelData.orphan === true ? "  (a folder no agent used)" : "") +
                  "  ·  removed " + page.when(Number(trashRow.modelData.at)) +
                  (String(trashRow.modelData.problem || "") !== "" ? "  ·  " + trashRow.modelData.problem : "")
            color: page.s.foreground
            font.family: page.s.fontFamily
            font.pixelSize: Style.font.caption
          }
          ActionButton {
            id: restoreButton
            anchors.right: parent.right
            anchors.verticalCenter: parent.verticalCenter
            text: "Restore"
            bordered: true
            focusable: true
            enabled: !page.s.folders.busy && String(trashRow.modelData.problem || "") === ""
            foreground: page.s.foreground
            fontFamily: page.s.fontFamily
            onClicked: page.s.folders.restore(String(trashRow.modelData.name))
          }
        }
      }
    }
  }

  SettingRow {
    width: parent.width
    stacked: true
    visible: page.s.folders.orphans.length > 0
    label: "Folders with no agent"
    hint: "No agent in the settings uses these, so nothing reads them. Usually left by a hand edit of the agent list."
    foreground: page.s.foreground
    fontFamily: page.s.fontFamily
    Column {
      width: parent.width
      spacing: Style.space(4)
      Repeater {
        model: page.s.folders.orphans
        Item {
          id: orphanRow
          required property var modelData
          width: parent.width
          height: Math.max(orphanText.implicitHeight, orphanButtons.height)
          Text {
            id: orphanText
            anchors.left: parent.left
            anchors.right: orphanButtons.left
            anchors.rightMargin: Style.space(8)
            anchors.verticalCenter: parent.verticalCenter
            elide: Text.ElideRight
            textFormat: Text.PlainText
            text: String(orphanRow.modelData)
            color: page.s.foreground
            font.family: "monospace"
            font.pixelSize: Style.font.caption
          }
          Row {
            id: orphanButtons
            anchors.right: parent.right
            anchors.verticalCenter: parent.verticalCenter
            spacing: Style.space(6)
            ActionButton {
              text: "Open"
              bordered: true
              focusable: true
              foreground: page.s.foreground
              fontFamily: page.s.fontFamily
              onClicked: page.openFolder(page.s.dataHome + "/agentvoice/agents/" + String(orphanRow.modelData))
            }
            DangerButton {
              text: "Move to trash"
              question: "Move it to the trash?"
              confirmText: "Move"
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
