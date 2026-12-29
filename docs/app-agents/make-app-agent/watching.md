# An agent that watches something

The agent is only there while it is spoken to. It sets a watch up, and Agent Voice does the watching, without a
model and without tokens: it looks every so often, tells the person, and carries on after a restart. A watch only
looks. It can't click, type, answer or start anything, and what it sees goes to the person, not back to the agent.

`watches` in the manifest: the `kinds` it may watch, and `pictures`, a permission of its own that the approval
card shows on its own line. Setting or stopping a watch is no change: it brings up no card, and `changes` stays empty.

| Kind | Found by | What it can tell |
|---|---|---|
| `session` | a Claude Code (Claude Desktop too) or Codex chat, by part of its name. One that is or ever was in a folder the agent may not look in is not there for it, nor is one whose record isn't whole: before its first message, cut off by a crash, or with an earlier part deleted | that it finished its turn, stopped at a limit or an error, has written nothing for a while. Needs an answer: Claude only |
| `program` | process name, number, or a user service ending in `.service` | that it ended; whether it went well, where the system says so; that it uses no processor, which can also be waiting |
| `file` | its full path, one file and not a folder | that a download arrived, or a file stopped changing for a minute, stopped growing, or is gone. Never an error or a question |
| `window` | part of its title, or its app. The agent is told the title of the one window that fits, when three letters of it or more were asked for | that it closed, and that words it was given to look for have newly appeared; with `pictures`, that nothing in it changes |

- **A window has to be given words.** Without them it can only tell that the window closed. They are read in the title,
  and with `pictures` in the window itself: its picture is read on this computer and kept nowhere; no model sees it. Small text is
  often missed, so a session is watched as `session`, not as its window.
- **A window's title can name a private file,** and no rule about places holds for it. When windows are among the kinds, say so
  on the page, in an `info` line.
- **A chat from a private folder might rarely still be named,** when nothing says any more that it was there. A Claude chat's title can say
  what it is about; the messages themselves are never shown. When chats are among the kinds, say that on the page too.
- **What a chat is called:** a Claude chat by its title, a Codex chat by the name it was given. One without a sure name is "Codex chat from
  28 Dec, 21:40", and it can't be found by what was said in it.
- **The list of which folders chats were in can fill up,** after some 1,800 chats. New ones can't be watched then, and the answer says so.
- **While the screen is locked** windows pause; the other kinds carry on.
- **What can't be told is said:** `watch_add` answers with it, and the page shows it in place of that switch.
- **A watch ends** when its end has been told, or the person or the agent stops it. A question or being stuck doesn't end it.
- **The notice** on this computer never says which watch it was, only that there is news; the page does. The phone says "Something
  needs you", or, once the person chooses so, the watch's name and what happened. Only they can choose that.
- **Quiet hours** hold every message until they end; the watching goes on. What was settled meanwhile, a question answered, is not told any more.
  A test message goes at once.
- **Other agents** with a link can set watches too, and stop only their own.
- **Files** are watched only where the agent may go: with `excludedPaths` in the manifest private ones are refused, and a rule about places holds here as well.

**Its settings** are carried out by Agent Voice, so they are neither rule nor preference: say "done by Agent Voice". It
reads them from each watch. The same setting in a box for the whole agent would only be told to an agent that isn't there when it matters.
The list itself is a `job-list` with `"does": "watch.list"`; what else there is to set, see "For the
whole agent, or for each thing it runs" in [settings.md](settings.md).

**In its instructions,** say how to use these:

- `watch_add`: `kind`, and `which` as in the table. Left empty it lists what there is (chats and programs only). When several fit, it names them:
  ask which. For a window also `says_finished`, `says_answer`, `says_error`: up to six short phrases each, as they
  would stand on the screen, without slashes (`Go on? (y/n)` is taken for a path: `Go on?` will do). Ask the person for them when they can't be guessed.
- `watch_list`: the watches with their ids. `watch_stop`: ends one, by its id.
- `settings_propose` with `item`, a watch's id, for "wake me only on errors for that one".
- To repeat the limits `watch_add` answers with, and never to say something is watched when it refused.
