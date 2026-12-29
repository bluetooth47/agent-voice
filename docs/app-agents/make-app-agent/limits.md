# What an application agent can't do

Say the ones that matter for this agent, in plain words, before the person gets
attached to a plan.

**It never approves itself or widens itself.** Not by talking, not by editing its
files or its saved choices. The manifest is the most it may ever do; a setting can
only narrow that.

**Its settings file holds no code, commands, web addresses to load, colours, sizes
or positions.** A button does one of the few things Agent Voice knows how to do.

**The program it runs on decides what is held:**

| | Claude Code | Antigravity | Codex, Gemini, Copilot |
|---|---|---|---|
| Runs an application agent | yes | yes, at Ask only | no |
| Places it may go or write (`paths.*`) | held | held | |
| File contents, number of files, notes (`files.*`, `notes.write`) | held | can't be held, so it won't start | |
| Its tools and its job | held | told, not held | |
| Asked by other agents | yes, along a link | only after the person turns on that agent's own switch and reads its warning | |
| Finding files, watching, notes, desktop, browser, tool servers | yes | no | |

Suggest Claude Code unless the person wants a Google model. On Antigravity it can also
send what it reads out through Google; the person is shown that before approving.
It runs only on the one version of Claude Code it was tested with.

**Only one agent may have the `index` tool for now** (the one that finds files by name or
by the words in them). With two, each finds only what *both* are allowed to see: give a
second one "Look in: Pictures" and the first may find nothing at all. If another agent there
has it already, approved or not, leave `index` out and let yours ask that agent, through `asks`. The
check says so when it sees two.

**The index covers the home folder only,** without hidden folders, build folders and other
drives. Searches match whole words as they are written.

**`read` opens a file it is given the path of.** It doesn't look for files, and it can't see what is
in a folder. An agent whose job is "go through everything in this folder" has two ways: ask
the agent that has the index (it gives a few paths at a time, not a whole folder), or work from one file
that lists their paths, kept by the person. If the names can be told beforehand (`week-01.md`, `week-02.md`), it can also just try them. Say which, and
what it will miss.

**It reaches the person by answering, and by files it saves.** It can't send mail or a message, and
it can't print. (Only an agent that watches something can have Agent Voice tell the person that it happened: on screen, or
on their phone if they have that set up and switched it on: [watching.md](watching.md).)

**A shell can't be held to places.** An agent with `shell` can have no rule about files
or folders, and can't have `read` beside it. Another agent asking it brings up a card
for every command.

**A site can't be blocked.** "Never use this site" is a preference: the search is
done elsewhere.

**It remembers the chat while the person is talking to it,** so it can ask a question and wait for the answer.
What it must know next week it has to save.

**It can't be made quicker, cheaper or cleverer than its model.** Small model, narrow job.
It has no timer of its own: a schedule on its page is only told to it, and nothing
starts it at that hour.

**When another agent asks it,** only the changes listed in its manifest are possible, the
lower of the two agents' levels counts, and it starts with an empty chat each time. An
agent that was asked by an application agent can't ask a third.

**When it asks another** (`asks`), that needs no link on the Crew map when the person started it. The
other one has to be installed and approved, and answers within its own rules *and* those of
the one asking: with "Look only in Recipes" on yours, it is told of nothing outside Recipes. It answers
as it is set up to: if its page says "Most answers: 3", yours gets three.
