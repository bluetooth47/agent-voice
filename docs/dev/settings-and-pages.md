# Settings and pages

Read before you add a setting, or change anything in `pages/`, `ui/` or the QML at the top of the repository. To see the change, read [previews.md](previews.md).

## Settings are three things, not one

A new setting is not done until all three exist, and the check script enforces
the last two:

1. `manifest.json` → `barWidget.schema` and `barWidget.defaults`
2. `daemon/runtime.py` → `DEFAULTS`, and `TOML_ALIASES` if it belongs in the
   fallback config
3. a page in `pages/` → an actual control, written with `s.put("key", ...)`

It also needs an entry in `ui/SettingsIndex.js`, or the settings search can't
find it (`tests/test_settings_search.py` fails).

Skipping step 3 gives a setting that works from `omarchy bar set` and is
invisible in the UI. That has happened.

The overlay is `Settings.qml` -- the shared state, the store, the functions
that launch things, the conversation view and the permission prompt -- plus
one file per sidebar page in `pages/`, each handed the overlay as `s`. Each
key is changed on exactly one page (`test_settings_pages.py`); put it on the
page whose subject it is, not wherever there is room, or the page drifts back
into the twelve-box scroll it was split out of. Building blocks with no
setting names in them live in `ui/`. Both folders need their `qmldir` kept in
step (the check script does it).

Every field of a `voiceAgents` entry, its `main*` twin and the six
defaults-only keys have a home too: `FIELD_HOMES` in the same test, which
fails when the daemon reads a field with no home or a second page writes one.
`bench/key-inventory.py` prints key -> page -> control, to diff before and
after moving a control. And a button that destroys something is a
`ui/DangerButton` whose action runs in `onConfirmed`: `test_confirms.py`
lists each destructive command, where it is built, and fails if anything
reaches it from outside a confirmation. A new destructive command joins that
table.

Everything on a page is reachable without a pointer and named for a screen
reader (M29). A button is a `ui/ActionButton` (Omarchy's Button is
unfocusable unless told), a switch a `ui/FocusSwitch`, a numeric setting a
`ui/SliderRow`, a clickable word a `ui/TextLink`, a group a `ui/Card`; the
old root-level `KnobRow` and `SettingsGroup` are gone. Anything else that
takes Tab sets `Accessible.name`, and a `MouseArea` that does something sits
in something the keyboard reaches or is listed in `KEYBOARD_ELSEWHERE` with
the key that does it (`tests/test_keyboard.py`). The permission card's two
allows are the one deliberate exception: pointer-only, so no stray keypress
approves a card. `preview.sh keys` walks every page with Tab to prove it
from the other side.

Omarchy's Agents panel shows each voice agent from a record the daemon
writes (`daemon/agents_panel.py`). That panel is Omarchy's and is never
edited: what a section can show is a name, the plan text on its right and a
hover note, so the live status goes in the plan text. Its token and prompt
fields stay zero, because the agent's own collector already counts the CLI a
voice turn runs. The same scratch-directory trick renders the real panel:
copy `/usr/share/omarchy/shell/plugins/agents` beside `Commons` and `Ui`, put
records in `$XDG_STATE_HOME/omarchy/agents/usage/`, and stub
`omarchy-agent-usage-update` on PATH so opening it runs no collector.

## Read the theme through `Commons.Color`, never a bare `Color`

Under Qt 6.12 a bare `Color` is QtQuick's own value-type helper, and
`Color.tooltip.background` is `undefined`. The live shell happens to load
plugins with `import QtQuick 6.11`, which hides it -- but qmllint does not,
and the check failed on it 25 times before anyone looked; a standalone
Quickshell does not either. Omarchy's own QML writes `Commons.Color`, with
`import qs.Commons as Commons`, and so does every file here.
`test_no_qml_reads_a_colour_through_a_bare_color` holds it.

## A control with more than one way in needs one guard, not one each

Two bugs of this shape in one afternoon, both reported as "I can't turn it
on" with nothing on screen to explain it.

`toggleService` had three callers: the panel's switch, the bar icon's middle
click, and its right click. Hiding the switch when no engine is installed
looked like a fix and guarded one of the three. `toggleMic` had two, and the
bar's right click reached the Process directly, so it never checked that
`agentvoice` existed at all. The guard belongs in the function every entry
point must pass through, and a test asserts the caller count so that dropping
to one caller makes someone re-read the reasoning rather than quietly
loosening it.

The matching rule for the user: **a control that does nothing must say why.**
Silence cannot be told apart from a broken install, which leaves nothing to
act on. `note` exists for that, the panel draws it, and it clears itself when
the thing it complained about stops being true -- a message that outlives its
cause is its own bug. A spawn that never started is distinguishable from a
command that ran, because `onExited` is not emitted for the first; use
`running` going false, which is emitted for both.

And the two controls are not interchangeable. The switch stops the *service*,
which unloads ~600MB and costs three to four seconds to come back. Mute
releases the *microphone* and keeps everything warm. Someone who only knows
about the switch will use it as a mute and pay that price every time --
which is exactly what happened here, because mute was reachable only by a
right click and a keybind, and neither announces itself. Anything that
changes what the microphone is doing belongs somewhere a person can find it.
