# An agent that watches something

The agent is only there while it is spoken to. It sets a watch up, and Agent Voice does the watching, without a
model and without tokens: it looks every so often, tells the person, and carries on after a restart. A watch only
looks. It can't click, type, answer or start anything, and what it sees goes to the person, not back to the agent.

`watches` in the manifest: the `kinds` it may watch, and `pictures`, a permission of its own that the approval
card shows on its own line. Setting or stopping a watch is no change: it brings up no card, and `changes` stays empty.

| Kind | Found by | What it can tell |
|---|---|---|
| `session` | a Claude Code (Claude Desktop too) or Codex chat, by part of its name. One that is or ever was in a folder the agent may not look in is not there for it, nor one whose record isn't whole: no message yet, cut off by a crash, an earlier part deleted | that it finished its turn, stopped at a limit or an error, has written nothing for a while. Needs an answer: Claude only |
| `program` | process name, number, or a user service ending in `.service` | that it ended; whether it went well, where the system says so; that it uses no processor, which can also be waiting |
| `file` | its full path, one file and not a folder | that a download arrived, or a file stopped changing for a minute, stopped growing, or is gone. Never an error or a question |
| `window` | part of its title, or its app. The agent is told the title of the one window that fits, when three letters of it or more were asked for | that it closed, and that words it was given to look for have newly appeared; with `pictures`, that nothing in it changes |

- **A window has to be given words.** Without them it can only tell that it closed. They are read in the title,
  and with `pictures` in the window itself: its picture is read on this computer and kept nowhere; no model sees it. Small text is
  often missed: watch a chat as `session`.
- **A window's title can name a private file,** and no rule about places holds for it. With windows among the kinds, say so
  on the page, in an `info` line.
- **A chat from a private folder might rarely still be named,** when nothing says any more that it was there. An agent doesn't show a
  chat's messages, but its name, or a terminal's window title, can repeat words from one. With chats among the kinds, say both on the page.
- **What a chat is called:** a Claude chat by its title, a Codex chat by the name it was given. One without a sure name is "Codex chat from
  28 Dec, 21:40", and it can't be found by what was said in it.
- **The list of folders chats were in** is full after some 1,800; then no new one can be watched, and the answer says so.
- **While the screen is locked** windows pause; the rest carries on.
- **What can't be told is said:** `watch_add` answers with it, and the page shows it in place of that switch.
- **A watch ends** when its end has been told, or the person or the agent stops it. A question or being stuck doesn't end it.
- **The notice** on this computer never says which watch it was, only that there is news; the page does. The phone says "Something
  needs you", or the watch's name and what happened. Only they can choose that.
- **Quiet hours** hold every message until they end; the watching goes on. A question answered meanwhile isn't told.
  A test message goes at once.
- **Other agents** with a link can set watches, and stop only their own.
- **Files** are watched only where the agent may go: with `excludedPaths` in the manifest private ones are refused; rules about places hold too.

**Its settings** are carried out by Agent Voice, so they are neither rule nor preference but "done by Agent Voice". It
reads them from each watch. One in a box for the whole agent would only be told to an agent that isn't there.
The list is a `job-list` with `"does": "watch.list"`; for the rest see [settings.md](settings.md).

**In its instructions,** say how to use these:

- `watch_add`: `kind`, and `which` as in the table. Left empty it lists what there is (chats and programs only). When several fit, it names them:
  ask which. For a window also `says_finished`, `says_answer`, `says_error`: up to six short phrases each, as they
  would stand on the screen, without slashes (`Go on? (y/n)` is taken for a path: `Go on?` will do). Ask when they can't be guessed.
- `watch_list`: the watches with their ids. `watch_stop`: ends one, by its id.
- `settings_propose` with `item`, a watch's id, for "wake me only on errors for that one".
- To repeat the limits `watch_add` answers with, and never to say something is watched when it refused.
