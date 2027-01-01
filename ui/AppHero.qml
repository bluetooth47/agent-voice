import QtQuick
import qs.Commons
import qs.Ui

// The chosen application agent at the top of its page: what it is for, an
// example to say, whether it is held to its rules, who can ask it.
Card {
  id: hero

  required property var page
  required property var a
  readonly property var s: page.s
  readonly property bool approved: a.state === "approved"
  readonly property bool focused: page.focusedOnly(a)
  readonly property bool held: approved && page.holdState(a) === "held"
  readonly property bool stopped: approved && (held || !page.readyOf(a).ok)
  readonly property bool split: width >= Style.space(620)
  readonly property string talkRefusal: page.talkRefusal(a)

  // Something else on the page is asked first.
  readonly property bool waits: a.state === "unapproved" || a.state === "changed"

  objectName: "app:" + a.id
  raised: true
  foreground: s.foreground
  accent: s.accent
  fontFamily: s.fontFamily

  Flow {
    width: parent.width
    spacing: Style.space(20)

    Column {
      width: hero.split ? Math.floor((parent.width - parent.spacing) * 0.6) : parent.width
      spacing: Style.space(7)
      Flow {
        width: parent.width
        spacing: Style.space(8)
        AppText {
          s: hero.s
          width: Math.min(implicitWidth, parent.width)
          font.pixelSize: Style.font.heading
          font.bold: true
          text: hero.a.name || hero.a.id
        }
        Pill {
          // Approved and well needs no word here: its card says "ready", and what
          // was approved is under Access. Waiting is said by the box below.
          text: hero.approved ? (hero.page.holdState(hero.a) === "held" ? "Held" : "") : hero.a.state === "refused" ? "Refused" : ""
          tone: "alert"
          foreground: hero.s.foreground
          accent: hero.s.accent
          urgent: hero.s.urgent
          fontFamily: hero.s.fontFamily
        }
        Pill {
          objectName: "focused:" + hero.a.id
          text: hero.focused && hero.page.heldLine(hero.a) === "" && hero.a.state !== "refused" ? "Focused" : ""
          tone: "busy"
          foreground: hero.s.foreground
          accent: hero.s.accent
          urgent: hero.s.urgent
          fontFamily: hero.s.fontFamily
        }
      }
      AppText { s: hero.s; font.pixelSize: Style.font.body; text: hero.page.plain(hero.a.about) || hero.page.plain(hero.a.job) }
      Row {
        width: parent.width
        spacing: Style.space(7)
        visible: said.text !== ""
        AppText { id: lead; s: hero.s; tone: "dim"; font.pixelSize: Style.font.body; width: implicitWidth; text: "Say:" }
        AppText {
          id: said
          s: hero.s
          font.pixelSize: Style.font.body
          width: parent.width - lead.width - parent.spacing
          text: hero.page.plain(hero.a.say) !== "" ? "“" + hero.a.say + "”"
                : hero.page.plain(hero.a.wakePhrase) !== "" ? "“" + hero.a.wakePhrase + "”, then what you want." : ""
        }
      }
    }

    Column {
      width: hero.split ? parent.width - parent.spacing - Math.floor((parent.width - parent.spacing) * 0.6) : parent.width
      spacing: Style.space(6)
      AppHeld {
        s: hero.s
        visible: (hero.stopped || slot.implicitHeight === 0) && hero.a.state !== "refused"
        waits: hero.waits
        stopped: hero.stopped
        heldForChange: hero.held
        state_: hero.page.heldOf(hero.a)
        sharedList: hero.page.sharedListed
      }
      AppHeldLine { id: slot; size: Style.font.bodySmall; s: hero.s; agent: hero.a; showStatus: !hero.stopped; width: parent.width; height: implicitHeight }
      AppText { s: hero.s; tone: "dim"; text: hero.page.runsWords(hero.a) }
      // What it can't do on the program it runs on: Agent Voice's own lines.
      AppText {
        objectName: "limits:" + hero.a.id
        s: hero.s
        tone: "dim"
        text: hero.page.list(hero.a.limits).filter(function(x) { return typeof x === "string" && x !== "" }).join("\n")
      }
      AppText {
        s: hero.s
        tone: "alert"
        text: hero.approved && !hero.page.listenOf(hero.a.id) && hero.page.list(hero.a.links).length === 0
              ? "Only typing reaches it: nobody listens for its wake phrase and no agent is linked." : ""
      }
      Flow {
        width: parent.width
        spacing: Style.space(8)
        AppButton {
          objectName: "talk:" + hero.a.id
          visible: hero.approved && !!hero.a.settings && !hero.focused
          text: "Change it by talking"
          primary: true
          enabled: hero.talkRefusal === ""
          opacity: enabled ? 1 : 0.5
          tooltipText: enabled ? "It listens, then shows you what would change before anything does." : hero.talkRefusal
          ink: hero.s.foreground
          accent: hero.s.accent
          fontFamily: hero.s.fontFamily
          onClicked: hero.page.talk(hero.a)
        }
        AppButton {
          objectName: "access:" + hero.a.id
          visible: hero.page.entryOf(hero.a.id) !== null
          text: (hero.page.accessOpen ? "▾" : "▸") + " Access"
          accessibleName: "Access, " + (hero.page.accessOpen ? "open" : "folded")
          tooltipText: "What it runs on, what it may do, its wake phrase, who may ask it, and what you approved."
          ink: hero.s.foreground
          accent: hero.s.accent
          fontFamily: hero.s.fontFamily
          onClicked: hero.page.accessOpen = !hero.page.accessOpen
        }
      }
      AppText {
        s: hero.s
        tone: "dim"
        text: hero.approved && hero.a.settings && !hero.stopped ? hero.talkRefusal : ""
      }
    }
  }
}
