import QtQuick
import QtQuick.Controls as QQC
import qs.Commons
import qs.Commons as Commons

// The page list down the side of the settings overlay.
//
// `pages` is [{ id, label, icon, badge? }]; `current` is an id. A badge is a
// short string drawn after the label in the urgent colour, for a page with
// something wrong on it ("!" on Agents when one has no folder for "edits").
//
// Keyboard: Up/Down (or k/j) move and pick, so the page follows the cursor
// the way a list of tabs does; Tab leaves.
//
// `compact` (UI plan): icons only, a rail beside a page that wants the
// width (Chats). Each entry still says its name, as a tooltip-sized label
// on hover and to a screen reader through the list's description.
//
// It scrolls when it is given less height than its list, and keeps the open
// page's entry in view.
FocusScope {
  id: nav

  property var pages: []
  property string current: ""
  property bool compact: false

  property color foreground: Commons.Color.foreground
  property color accent: Commons.Color.accent
  property color urgent: Commons.Color.urgent
  // Translucent rather than Qt.darker: darker is dimmer only on a dark
  // theme, and on a light one made every hint as black as the label.
  property color dim: Qt.rgba(foreground.r, foreground.g, foreground.b, 0.6)
  property string fontFamily: Style.font.family

  signal picked(string id)
  // An entry was clicked, or Enter pressed on one: the person is done here
  // (a drawer folds), where picked() also follows the arrow keys.
  signal chosen()

  implicitWidth: Style.space(150)
  implicitHeight: list.implicitHeight
  activeFocusOnTab: true
  Accessible.role: Accessible.PageTabList
  Accessible.name: "Settings pages"
  Accessible.description: { var i = indexOf(current); return i >= 0 ? "Open: " + pages[i].label : "" }
  Accessible.focusable: true

  function indexOf(id) {
    for (var i = 0; i < pages.length; i++) if (pages[i].id === id) return i
    return -1
  }
  function step(d) {
    if (pages.length === 0) return
    var i = indexOf(current)
    i = Math.max(0, Math.min(pages.length - 1, (i < 0 ? 0 : i) + d))
    picked(pages[i].id)
  }

  // Scrolls the entry `item` is into view; anything else is left alone.
  function bringIntoView(item) {
    if (!item || item.parent !== list) return
    scroll.contentY = Math.max(0, Math.min(Math.max(scroll.contentY, item.y + item.height - scroll.height),
                                           item.y, Math.max(0, scroll.contentHeight - scroll.height)))
  }
  function showCurrent() { bringIntoView(entries.itemAt(indexOf(current))) }
  onCurrentChanged: Qt.callLater(showCurrent)
  onHeightChanged: Qt.callLater(showCurrent)

  // Up/Down already opened the page, so Enter only says "done".
  Keys.onReturnPressed: chosen()
  Keys.onEnterPressed: chosen()
  Keys.onUpPressed: step(-1)
  Keys.onDownPressed: step(1)
  Keys.onPressed: function(e) {
    if (e.key === Qt.Key_K) { step(-1); e.accepted = true }
    else if (e.key === Qt.Key_J) { step(1); e.accepted = true }
  }

  // The compact entry under the pointer, whose name shows beside the rail.
  property var over: null

  Flickable {
    id: scroll
    anchors.fill: parent
    contentWidth: width
    contentHeight: list.implicitHeight
    clip: interactive
    interactive: contentHeight > height + 0.5
    boundsBehavior: Flickable.StopAtBounds
    flickableDirection: Flickable.VerticalFlick
    QQC.ScrollBar.vertical: QQC.ScrollBar { policy: QQC.ScrollBar.AsNeeded }

    Column {
      id: list
      width: parent.width
      spacing: Style.space(2)

      Repeater {
        id: entries
        model: nav.pages

        Rectangle {
          id: entry
          required property var modelData
          // "nav-communal": the tour (ui/TourSteps.js) lights entries by it.
          objectName: "nav-" + modelData.id
          Component.onDestruction: if (nav.over === entry) nav.over = null
          readonly property bool selected: modelData.id === nav.current
          width: list.width
          // Grows for a label that wraps (a page name wider than the
          // sidebar), rather than running into the page.
          height: nav.compact ? Math.round(Style.spacing.controlHeight * 0.95)
                  : Math.max(Math.round(Style.spacing.controlHeight * 0.85),
                             entryLabel.implicitHeight + Style.space(8))
          radius: Style.cornerRadius
          color: selected ? Style.selectedFillFor(nav.foreground, nav.accent)
                 : hover.containsMouse ? Qt.rgba(nav.foreground.r, nav.foreground.g, nav.foreground.b, 0.06)
                 : "transparent"
          border.width: selected && nav.activeFocus ? 1 : 0
          border.color: nav.accent

          Row {
            id: entryRow
            anchors.left: parent.left
            anchors.leftMargin: nav.compact ? (parent.width - Style.space(16)) / 2 : Style.space(10)
            anchors.right: parent.right
            anchors.rightMargin: nav.compact ? 0 : Style.space(8)
            anchors.verticalCenter: parent.verticalCenter
            spacing: Style.space(10)

            Text {
              anchors.verticalCenter: parent.verticalCenter
              width: Style.space(16)
              horizontalAlignment: Text.AlignHCenter
              text: entry.modelData.icon || ""
              color: entry.selected ? nav.foreground : nav.dim
              font.family: nav.fontFamily
              font.pixelSize: Style.font.body
            }
            Text {
              id: entryLabel
              visible: !nav.compact
              anchors.verticalCenter: parent.verticalCenter
              width: entryRow.width - Style.space(16) - entryRow.spacing
                     - (entryBadge.visible ? entryBadge.implicitWidth + entryRow.spacing : 0)
              wrapMode: Text.WordWrap
              text: entry.modelData.label
              color: entry.selected ? nav.foreground : nav.dim
              font.family: nav.fontFamily
              font.pixelSize: Style.font.body
              font.bold: entry.selected
            }
            Text {
              id: entryBadge
              anchors.verticalCenter: parent.verticalCenter
              visible: !!entry.modelData.badge && !nav.compact
              text: entry.modelData.badge || ""
              color: nav.urgent
              font.family: nav.fontFamily
              font.pixelSize: Style.font.caption
              font.bold: true
            }
          }

          // Compact: a badge is a dot on the icon, and the name shows on hover.
          Rectangle {
            visible: nav.compact && !!entry.modelData.badge
            x: parent.width / 2 + Style.space(6)
            y: Style.space(5)
            width: Style.space(6); height: width; radius: width / 2
            color: nav.urgent
          }
          MouseArea {
            id: hover
            anchors.fill: parent
            hoverEnabled: true
            cursorShape: Qt.PointingHandCursor
            onContainsMouseChanged: {
              if (containsMouse) nav.over = entry
              else if (nav.over === entry) nav.over = null
            }
            onClicked: { nav.forceActiveFocus(); nav.picked(entry.modelData.id); nav.chosen() }
          }
        }
      }
    }
  }

  // Outside the scroller, which would cut it off.
  Rectangle {
    visible: nav.compact && nav.over !== null
    x: parent.width + Style.space(6)
    y: nav.over ? nav.over.y - scroll.contentY + (nav.over.height - height) / 2 : 0
    z: 10
    width: tipText.implicitWidth + Style.space(12)
    height: tipText.implicitHeight + Style.space(6)
    radius: Style.cornerRadius
    color: Commons.Color.tooltip.background
    border.width: 1
    border.color: Commons.Color.tooltip.border
    Text {
      id: tipText
      anchors.centerIn: parent
      text: nav.over ? nav.over.modelData.label : ""
      color: Commons.Color.tooltip.text
      font.family: nav.fontFamily
      font.pixelSize: Style.font.caption
    }
  }
}
