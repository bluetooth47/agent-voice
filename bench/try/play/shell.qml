// Things to watch in the try-out, and the phone its messages go to. A shell of
// its own beside Omarchy's: it is no part of Agent Voice and can approve
// nothing (the daemon takes an answer from the Omarchy shell alone).
import QtQuick
import Quickshell
import Quickshell.Io
import Quickshell.Wayland

ShellRoot {
  id: root
  // Not read again when a file here is edited: that would end what it started.
  settings.watchFiles: false

  readonly property color ground: "#1a1b26"
  readonly property color line: "#565f89"
  readonly property color words: "#c0caf5"
  readonly property color quiet: "#9aa5ce"
  readonly property string face: "monospace"
  // As large as the settings' own text, as far as the panel and the phone still
  // fit side by side in a window of half a screen.
  readonly property real zoom: Math.max(1, Math.min(1.4, Number(Quickshell.env("TRY_TEXT")) / 100 || 1))

  component Words: Text {
    color: root.words
    font.family: root.face
    font.pixelSize: Math.round(13 * root.zoom)
    textFormat: Text.PlainText
    wrapMode: Text.Wrap
  }

  component Press: Rectangle {
    id: press
    property string label: ""
    signal pressed()
    implicitWidth: said.implicitWidth + 24
    implicitHeight: Math.round(30 * root.zoom)
    color: over.hovered ? "#3b4261" : "#292e42"
    border.color: root.line
    opacity: enabled ? 1 : 0.5
    activeFocusOnTab: true
    Accessible.role: Accessible.Button
    Accessible.name: label
    Accessible.onPressAction: pressed()
    Keys.onReturnPressed: pressed()
    Keys.onSpacePressed: pressed()
    Words { id: said; anchors.centerIn: parent; text: press.label; wrapMode: Text.NoWrap }
    HoverHandler { id: over; enabled: press.enabled }
    TapHandler { enabled: press.enabled; onTapped: press.pressed() }
  }

  // One thing to watch: a button that starts it, and how it is getting on.
  component Job: Row {
    id: job
    property string label: ""
    property var command: ["/opt/try/jobs/" + job.name]
    property string name: ""
    property string about: ""
    property int seconds: 0
    property string ended: ""
    spacing: 12
    Process {
      id: program
      command: job.command
      onExited: function(code, status) {
        job.ended = "Ended at " + new Date().toLocaleTimeString(Qt.locale(), "HH:mm:ss")
          + (code === 0 ? "." : ", with an error.")
      }
    }
    Timer {
      interval: 1000; repeat: true; running: program.running
      onTriggered: job.seconds = Math.max(0, job.seconds - 1)
    }
    Press {
      width: 150 * root.zoom
      label: program.running ? "Running" : (job.ended === "" ? "Start " : "Again: ") + job.label
      enabled: !program.running
      onPressed: { job.seconds = 180; program.running = true }
    }
    Column {
      width: 330 * root.zoom
      Words { width: parent.width; text: job.about }
      Words {
        width: parent.width
        color: root.quiet
        text: program.running && job.seconds === 0 ? "Any moment now, or waiting for you to close it."
              : program.running ? "About " + Math.floor(job.seconds / 60) + ":" + ("0" + job.seconds % 60).slice(-2) + " left"
              : job.ended === "" ? "Not started." : job.ended
      }
    }
  }

  PanelWindow {
    WlrLayershell.namespace: "try-things-to-watch"
    WlrLayershell.layer: WlrLayer.Top
    WlrLayershell.keyboardFocus: WlrKeyboardFocus.OnDemand
    exclusionMode: ExclusionMode.Ignore
    anchors { bottom: true; left: true }
    margins { bottom: 16; left: 16 }
    implicitWidth: things.implicitWidth + 32
    implicitHeight: things.implicitHeight + 32
    color: "transparent"
    Rectangle {
      anchors.fill: parent
      color: root.ground
      border.color: root.line
      Column {
        id: things
        property bool open: false
        anchors { left: parent.left; top: parent.top; margins: 16 }
        spacing: 14
        // Closed to begin with: a theme that lets light through shows what is
        // behind the settings.
        Press { label: things.open ? "Hide the things to watch" : "Things to watch (pretend)"; onPressed: things.open = !things.open }
        Column {
          visible: things.open
          spacing: 14
          Job { label: "download"; name: "download"; about: "“download”: ~/Downloads/holiday-photos.zip arrives" }
          Job { label: "build"; name: "build"; about: "“build”: a program that ends well" }
          Job { label: "tests"; name: "tests"; about: "“tests”: a program that ends with an error" }
          Job {
            label: "render"; name: "render"
            about: "“render”: a window that shows PICTURE FINISHED at the end"
            command: ["foot", "--app-id=try-render", "--title=Render", "--font=monospace:size=18", "/opt/try/jobs/render"]
          }
          Row {
            spacing: 12
            Press {
              width: 150 * root.zoom
              label: "Claude Code"
              // Floating, at the size try.py gives it: beside this and the phone.
              onPressed: Quickshell.execDetached(["foot", "--app-id=try-claude", "--title=Claude Code", "--font=monospace:size=" + Math.round(9 * root.zoom),
                                                  "--working-directory=" + Quickshell.env("HOME") + "/Projects/garden",
                                                  "claude", "--model", "haiku", "--permission-mode", "default"])
            }
            Words { width: 330 * root.zoom; text: "Opens a real session in a terminal here, in ~/Projects/garden" }
          }
        }
      }
    }
  }

  ListModel { id: messages }

  // The file is there before this starts (inside.py), one message a line.
  Process {
    running: true
    command: ["tail", "-n", "+1", "-F", "/run/try-box/phone.log"]
    stdout: SplitParser {
      onRead: function(line) {
        try {
          var m = JSON.parse(line)
          messages.insert(0, { at: String(m.at), title: String(m.title), text: String(m.text) })
        } catch (e) { return }
        // Shown afresh, so that it is over the settings when they are open.
        phone.visible = false
        phone.visible = true
      }
    }
  }

  PanelWindow {
    id: phone
    visible: false
    WlrLayershell.namespace: "try-pretend-phone"
    WlrLayershell.layer: WlrLayer.Overlay
    WlrLayershell.keyboardFocus: WlrKeyboardFocus.None
    exclusionMode: ExclusionMode.Ignore
    anchors { bottom: true; right: true }
    margins { bottom: 16; right: 16 }
    implicitWidth: 300 * root.zoom
    implicitHeight: 380 * root.zoom
    color: "transparent"
    Rectangle {
      anchors.fill: parent
      radius: 24
      color: root.ground
      border { color: root.words; width: 3 }
      Words { id: head; anchors { top: parent.top; left: parent.left; margins: 18 } text: "Pretend phone"; font.bold: true }
      Words { id: sub; anchors { top: head.bottom; left: head.left; topMargin: 2 } color: root.quiet; text: "Nothing was really sent." }
      ListView {
        anchors { top: sub.bottom; bottom: shut.top; left: parent.left; right: parent.right; margins: 18; topMargin: 12; bottomMargin: 12 }
        clip: true
        spacing: 8
        model: messages
        delegate: Rectangle {
          id: message
          required property string at
          required property string title
          required property string text
          width: ListView.view.width
          height: body.implicitHeight + 16
          radius: 8
          color: "#292e42"
          Column {
            id: body
            anchors { left: parent.left; right: parent.right; top: parent.top; margins: 8 }
            Words { width: parent.width; color: root.quiet; text: message.at + (message.title === "" ? "" : "  " + message.title) }
            Words { width: parent.width; text: message.text }
          }
        }
      }
      Press {
        id: shut
        anchors { bottom: parent.bottom; horizontalCenter: parent.horizontalCenter; bottomMargin: 14 }
        label: "Hide"
        onPressed: phone.visible = false
      }
    }
  }
}
