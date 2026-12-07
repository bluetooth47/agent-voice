import QtQuick
import Quickshell
import Quickshell.Wayland
import qs.Commons
import qs.Commons as Commons
import qs.Ui

// The tour's stops on the bar and the readout (walkthrough plan, stops 2,
// 6 and 7), drawn over the whole screen the widget's bar is on.
//
// The bar and the readout are windows of their own, so this cannot reach
// into them the way the overlay's mark does: the widget works out where
// the lit thing is on the screen (`locate`), and this cuts the hole there.
// The hole is also cut out of the window's input region, so the lit thing
// stays live -- the bar icon is clicked for real on stop 2, Stop and more
// on stop 7 -- while a press anywhere else is swallowed.
//
// The keyboard: primed with Exclusive when it appears and then OnDemand,
// the way Omarchy's KeyboardPanel takes it (Ui/KeyboardPanel.qml says why:
// Exclusive alone sends every pointer event here, which would stop the
// click on the lit icon from reaching the bar). Never while hidden.
PanelWindow {
  id: layer

  // Whether a stop of this layer is up.
  property bool shown: false
  // What the card says and lights; see TourMark.
  property var view: null
  property string stopKey: ""
  property int index: 0
  property int total: 0
  property var locate: null
  property var glyphFor: null
  property var clearOf: null
  property var checks: []
  property string note: ""
  property string fontFamily: Style.font.family

  signal next()
  signal back()
  signal end()
  signal endGuide()

  visible: shown
  color: "transparent"
  exclusionMode: ExclusionMode.Ignore
  WlrLayershell.namespace: "agentvoice-tour"
  WlrLayershell.layer: WlrLayer.Overlay
  WlrLayershell.keyboardFocus: shown ? (primed ? WlrKeyboardFocus.OnDemand : WlrKeyboardFocus.Exclusive)
                                     : WlrKeyboardFocus.None
  anchors {
    top: true
    bottom: true
    left: true
    right: true
  }

  property bool primed: false
  onShownChanged: {
    primed = false
    if (shown) prime.restart()
  }
  onStopKeyChanged: if (shown) { primed = false; prime.restart() }
  Timer {
    id: prime
    interval: 250
    onTriggered: { layer.primed = true; mark.takeFocus() }
  }

  // Everything but the lit thing takes the pointer.
  readonly property var hole: {
    var h = mark.holes
    if (!h || h.length === 0) return { x: 0, y: 0, width: 0, height: 0 }
    var l = h[0].x, t = h[0].y, r = l + h[0].width, b = t + h[0].height
    for (var i = 1; i < h.length; i++) {
      l = Math.min(l, h[i].x); t = Math.min(t, h[i].y)
      r = Math.max(r, h[i].x + h[i].width); b = Math.max(b, h[i].y + h[i].height)
    }
    return { x: l, y: t, width: r - l, height: b - t }
  }
  mask: Region {
    item: mark
    Region {
      intersection: Intersection.Subtract
      x: layer.hole.x
      y: layer.hole.y
      width: layer.hole.width
      height: layer.hole.height
    }
  }

  TourMark {
    id: mark
    anchors.fill: parent
    visible: layer.shown
    view: layer.view
    stopKey: layer.stopKey
    index: layer.index
    total: layer.total
    locate: layer.locate
    glyphFor: layer.glyphFor
    clearOf: layer.clearOf
    checks: layer.checks
    note: layer.note
    preferBelow: true
    borderSpec: Border.surfaceSpec("popups", "border", Commons.Color.popups.border, Math.max(1, Style.space(2)))
    fontFamily: layer.fontFamily
    onNext: layer.next()
    onBack: layer.back()
    onEnd: layer.end()
    onEndGuide: layer.endGuide()
  }
}
