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
  readonly property bool split: width >= Style.space(620)
  readonly property string talkRefusal: page.talkRefusal(a)

  objectName: "app:" + a.id
  foreground: s.foreground
  accent: s.accent
  fontFamily: s.fontFamily

  Flow {
    width: parent.width
    spacing: Style.space(20)

    Column {
      width: hero.split ? Math.floor((parent.width - parent.spacing) * 0.6) : parent.width
      spacing: Style.space(6)
      Flow {
        width: parent.width
        spacing: Style.space(8)
        AppText {
          s: hero.s
          width: Math.min(implicitWidth, parent.width)
          font.pixelSize: Style.font.title
          font.bold: true
          text: hero.a.name || hero.a.id
        }
        Pill {
          text: hero.approved ? (hero.page.holdState(hero.a) === "held" ? "Held" : "Approved") : hero.a.state === "changed" ? "Changed since approved"
                : hero.a.state === "refused" ? "Refused" : "Waiting for approval"
          tone: hero.approved ? (hero.page.holdState(hero.a) === "held" ? "alert" : "active") : hero.a.state === "unapproved" ? "busy" : "alert"
          foreground: hero.s.foreground
          accent: hero.s.accent
          urgent: hero.s.urgent
          fontFamily: hero.s.fontFamily
        }
        Pill {
          text: hero.approved && hero.a.granted && hero.a.granted.level ? "level: " + hero.page.levelLabel(hero.a.granted.level) : ""
          tooltip: "What you granted it. An agent never gets more than it asked for."
          foreground: hero.s.foreground
          accent: hero.s.accent
          urgent: hero.s.urgent
          fontFamily: hero.s.fontFamily
        }
        Pill {
          objectName: "focused:" + hero.a.id
          text: hero.page.focusedOnly(hero.a) && hero.page.heldLine(hero.a) === "" && hero.a.state !== "refused" ? "Focused" : ""
          tone: "busy"
          foreground: hero.s.foreground
          accent: hero.s.accent
          urgent: hero.s.urgent
          fontFamily: hero.s.fontFamily
        }
      }
      AppText { s: hero.s; font.pixelSize: Style.font.body; text: hero.page.plain(hero.a.about) || hero.page.plain(hero.a.job) }
      AppText {
        s: hero.s
        text: hero.page.plain(hero.a.say) !== "" ? "Say: “" + hero.a.say + "”"
              : hero.page.plain(hero.a.wakePhrase) !== "" ? "Say: “" + hero.a.wakePhrase + "”, then what you want." : ""
      }
      AppText {
        s: hero.s
        tone: "dim"
        text: hero.a.id + (hero.a.wakePhrase ? " · wake phrase “" + hero.a.wakePhrase + "”" : "")
      }
    }

    Column {
      width: hero.split ? parent.width - parent.spacing - Math.floor((parent.width - parent.spacing) * 0.6) : parent.width
      spacing: Style.space(6)
      AppHeldLine { id: slot; s: hero.s; agent: hero.a; full: true; width: parent.width; height: implicitHeight }
      AppHeld {
        s: hero.s
        visible: slot.implicitHeight === 0 && hero.a.state !== "refused"
        state_: hero.page.heldOf(hero.a)
        sharedList: hero.page.sharedListed
      }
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
        ActionButton {
          objectName: "talk:" + hero.a.id
          visible: hero.approved && !!hero.a.settings
          text: "Change it by talking"
          bordered: true
          selected: enabled
          enabled: hero.talkRefusal === ""
          opacity: enabled ? 1 : 0.5
          tooltipText: "It listens, then shows you what would change before anything does."
          foreground: hero.s.foreground
          accent: hero.s.accent
          fontFamily: hero.s.fontFamily
          onClicked: hero.page.talk(hero.a)
        }
        ActionButton {
          objectName: "access:" + hero.a.id
          visible: hero.page.entryOf(hero.a.id) !== null
          text: (hero.page.accessOpen ? "▾" : "▸") + " Access"
          accessibleName: "Access, " + (hero.page.accessOpen ? "open" : "folded")
          tooltipText: "What it runs on, what it may do, its wake phrase, who may ask it, and what you approved."
          bordered: true
          foreground: hero.s.foreground
          accent: hero.s.accent
          fontFamily: hero.s.fontFamily
          onClicked: hero.page.accessOpen = !hero.page.accessOpen
        }
      }
      AppText {
        s: hero.s
        tone: "dim"
        text: hero.approved && hero.a.settings ? (hero.page.readyOf(hero.a).ok ? hero.talkRefusal : "It can't start now; why is below.") : ""
      }
    }
  }
}
