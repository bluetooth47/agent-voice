# The settings file

`settings.json` lists the agent's settings, in boxes (`sections`), and Agent Voice draws
the page from it. Each setting is a ready-made part. The exact fields of every part are
in `DOCS/settings.schema.json`; `DOCS/examples/file-agent/settings.json` is a full one.
The top box, its approval, its model, its level, who may ask it and "What it did last"
are on every page by themselves. Don't add them.

## Which part

| For | Part | Can be a rule |
|---|---|---|
| on or off | `switch` | see "What Agent Voice does itself" |
| one of two to six | `choice` | `files.contents`: may it look inside files |
| one of many | `menu` | |
| a number by feel, or exactly | `slider`, `number` | `files.limit`: files it may open in one turn |
| files and folders (places, not patterns: `*` is just a character) | `path-list` | `paths.never`, `paths.only` |
| one folder | `folder` | `paths.write`: the only place it may write |
| short entries, such as names | `text-list` | |
| one line of text | `text` | |
| small rows, such as who is who | `table` | |
| which of the shared notes | `note-list` | `notes.write`: the only notes it may change |
| from and to | `time-range` | |
| days of the week (a row of buttons) with a time | `schedule` | |
| a line to read (short, with a second line in `help`) | `info` | |
| how the index is doing, with Rebuild | `status` | |
| the newest picture it made | `picture` | |
| things it is running (with words for `add`, `stop` and `empty`) | `job-list` | |

**Labels** say what happens, in the person's words. `help` is one short line, only when the label
leaves a question. Three or four boxes of two to four settings read well.
`"wide": true` on a box gives it the whole width, for a list with long lines.

**`needs`** names a switch: the setting shows only while it is on. A rule can't have one.

**Defaults** are what it does on the first day. Start a rule on the careful side: the person
can loosen it with one more click.

## A rule, or only told

A setting is a preference unless the file says otherwise: the agent reads it, and nothing
stops it. (An `info` line sets nothing, and what Agent Voice does itself, below, is neither.) To have it held, the part needs `"rule"`, with one of the six names above. No other
rules exist; if the person wants one, say it can only be told.

The check lists what every setting comes to, and names the rule you could add. Go
through that list with the person, and ask about each "only told" one that sounds like
a promise.

`paths.only` holds for writing as well, so the save folder has to lie inside it. The save
folder has to be *inside* a folder the manifest's `changes` declares, never that one itself:
`~/Documents/plans/weeks` with `~/Documents/plans/**`. Settle both when you list the settings, so
that the place doesn't change on the person later.

## What Agent Voice does itself

`"does"` names something Agent Voice carries out, so the agent has no say in it:

| `does` | On a | What happens |
|---|---|---|
| `changes.allow` | `switch` | off: it can change no file at all |
| `asks.allow` | `switch` | off: it can ask no other agent |
| `files.open` | `switch` | opens the picture or page it just made |
| `files.screen` | `menu` from `monitors` | on which screen |
| `notes.place` | `menu` from `note-places` | who else reads a new note |
| `index.rebuild` | `status` | the state of the index, and Rebuild |
| `watch.list` | `job-list` | the things it watches |
| `notify.test` | `button`, in a box kept for each watch | sends a test message |

A switch that says "may change files" or "may ask" without its `does` stops nothing.

## For the whole agent, or for each thing it runs

A box with `"for"` and the key of the `job-list` is kept once for each thing in that list; a
new one starts from the defaults. Every other box is the whole agent's, and so is every rule.
The only such list is the things it watches (`watch.list`). Agent Voice does the watching,
so what can be set for a watch is fixed: put any key in such a box, and the check lists the
ones there are (a draft to throw away will do, when you only want the list). One you leave off the page still counts, as
it starts: both notices on, quiet hours off.

## A missing part

Look at the table again first: most wishes fit a part that is there. A part that fits but shows
something the person doesn't want counts as missing too. Then:

1. Use the closest one, so that the page works, and say what it can't do.
2. Write `part-request.md` in `app-agent-drafts/`, beside the `ID` folder: what the person wants to set, why no part
   does it, one example of its value, and what the agent does with it.
3. Show it to the person. On a yes, hand it to a coding agent who works on Agent Voice if
   you can reach one; if not, tell the person where the file is, to pass on.
   Never build it yourself as part of this, and never write a part name that isn't in the table: that
   setting would be missing from the page, and the agent wouldn't be told of it.
