import QtQuick
import qs.Commons

// One bar on the Application Agents page, there only while it has words: what
// is wrong ("alert") or what was just done, with at most one button.
Rectangle {
  id: notice

  required property var s
  property string words: ""
  property string tone: ""
  // Off, as it is drawn on the other pages (HeldLine).
  property bool raised: true
  readonly property int size: raised ? Style.font.bodySmall : Style.font.caption
  readonly property real leading: raised ? 1.12 : 1
  property string action: ""
  // Why the button cannot work now; said under the words.
  property string actionReason: ""
  readonly property color tint: tone === "alert" ? s.urgent : s.accent
  signal acted()

  width: parent ? parent.width : 0
  visible: words !== ""
  height: visible ? line.implicitHeight + line.y * 2 : 0
  radius: Style.cornerRadius
  color: Qt.rgba(tint.r, tint.g, tint.b, 0.08)
  border.width: 1
  border.color: Qt.rgba(tint.r, tint.g, tint.b, 0.4)
  Accessible.role: tone === "alert" ? Accessible.AlertMessage : Accessible.StaticText
  Accessible.name: words

  // A Flow, so a long sentence wraps the button under the words.
  Flow {
    id: line
    x: Style.space(notice.raised ? 14 : 10)
    y: Style.space(notice.raised ? 7 : 6)
    width: parent.width - x * 2
    spacing: Style.space(12)
    AppText {
      s: notice.s
      font.pixelSize: notice.size
      lineHeight: notice.leading
      width: Math.min(implicitWidth, parent.width)
      height: act.visible ? Math.max(implicitHeight, act.height) : implicitHeight
      verticalAlignment: Text.AlignVCenter
      text: notice.words
    }
    AppButton {
      id: act
      dressed: notice.raised
      visible: notice.action !== ""
      text: notice.action
      accessibleName: notice.action + ": " + notice.words
      enabled: notice.actionReason === ""
      opacity: enabled ? 1 : 0.5
      ink: notice.s.foreground
      accent: notice.s.accent
      fontFamily: notice.s.fontFamily
      onClicked: notice.acted()
    }
    AppText { s: notice.s; tone: "dim"; font.pixelSize: notice.size; lineHeight: notice.leading; dimness: notice.raised ? 0.72 : 0.6; width: parent.width; text: notice.action !== "" ? notice.actionReason : "" }
  }
}
