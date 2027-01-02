# Previews: seeing a QML change

Read before you draw a page with `bench/preview/`, or write a target in `bench/preview/targets/`.

## How a preview works

To see a QML change rather than guess at it: copy `Commons` and `Ui` from
`/usr/share/omarchy/shell` (copies -- Quickshell does not resolve the
singletons through a symlink) next to a `shell.qml` that instantiates the
file, run `qs -p` on that directory, and screenshot it with `grim`. It runs
beside the real shell and touches nothing of it.

`bench/preview/preview.sh` does all of that: `preview.sh --size 520x720
--shots 8 settings` walks the whole settings page a screenful at a time,
`--theme flexoki-light` checks a light theme, and `knob` drives a slider with
synthetic mouse events (QtTest's `TestEvent`), so nobody's real pointer
moves. `--arg '{"page":"agents","agent":"main"}'` opens a page, `popup`
draws the bar widget's popup with no bar behind it, and `clicks` drives
real controls and logs what each one wrote. `--state FILE` draws it as if
the service were running with that state file (`bench/preview/states/
showcase.json` is the one the README's `docs/images/hero-popup-2.png` was made
from): the file goes into a scratch runtime directory and `agentvoice` becomes a stub that only answers
`is-active`. It never takes the keyboard (Exclusive focus is rewritten to None in
its copies) and never writes shell.json (`omarchy bar set` is stubbed to a
log). Two things it found out the hard way: a directory under `qs -p` needs a
`qmldir` before its files see each other as types, and a Timer placed
directly under `ShellRoot` never fires.

## Traps when writing or running a target

Each of these looked like a fault in the product and was a fault in the preview.

- **Pass `--state FILE`** (such as `bench/preview/states/showcase.json`) for anything that shows
  the overlay. Without it the runtime folder is the real one, and the person's real conversation
  is drawn and ends up in the picture. Pass `--size` too, so no desktop shows around it.
- **Read `<out>.writes`, not only the PASS lines.** The log of what each click wrote is the
  proof; a check reads one instant.
- **A new command that writes needs its own case in `preview.sh`'s `agentvoice` stub.** A verb
  with no case goes to the real installed program and the real data.
- **Opening a page reloads the state file**, so values a target set by hand (`vOpenMic` and
  others) are gone after `open()`. Set them again, and check the control just before clicking it.
- **A target's helpers are members of the overlay.** One named `page()` replaced
  `overlay.page`. Use names `Settings.qml` doesn't have.
- **Write an overlay member by name** (`overlay[name] = value`, through a helper). A plain
  assignment fails qmllint, which can't see the plugin's types from a target.
- **Drags need a small first step.** Press, move about 8 px, then go to the target; with a large
  first move, the dragged thing trails the pointer and lands a row off.
- **Press Tab once per Timer tick** (60 to 80 ms) and judge on the next one. Several in a loop
  are judged before focus has moved.
- **Ctrl shortcuts need the card focused.** Call `forceActiveFocus()` on `settingsCard` first;
  previews never get the keyboard by themselves.
- **A tooltip can take the next click.** After a synthetic click the pointer stays, and the
  tooltip covers what is above it.
- **A `DangerButton` reads `"⚠ " + text`** until it is armed; the confirm button is plain.
- **If the log simply stops**, suspect a layout that never settles.

## Traps in the QML itself

- **`Process` has no `exitCode` property.** Use `onExited: function(code, status)`. qmllint doesn't
  catch this; look for `ReferenceError` in the preview's log.
- **`SegmentedChoice` shows a pick for 5 s while it is written.** When the pick only opens a
  question, set `holding = false` on Cancel, or a second click does nothing.
