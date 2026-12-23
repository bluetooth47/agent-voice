# Making an application agent

An application agent is an agent with one job: finding files, looking
things up on the web, drawing diagrams, or whatever you need. You describe
it in a small folder: a manifest that says what it is, what it may use and
what it asks for, plus a file of instructions. Agent Voice loads the folder,
you approve it, and from then on you can talk to it by its wake phrase, and
any agent you link to it on the Crew map can ask it for help.

This page is all you need. Written 2026-12-19, corrected 2026-12-21 from
what building and running the three examples found (`bench/FINDINGS.md`
§66) and from how skills now reach an agent; the format is version 1.

## The short version

1. Make a folder named for the agent's id:
   `~/.config/agentvoice/app-agents/<id>/`.
2. Write `manifest.json` and an instructions file in it (below).
3. Check it:

   ```bash
   agentvoice app check ~/.config/agentvoice/app-agents/<id>
   ```

   It prints what is wrong, or that the manifest is valid. It approves
   nothing.
4. Open Agent Voice's settings, **Application Agents**, read what the agent
   asks for, and press **Approve**.
5. To let another agent use it, draw a link to it on the **Crew map**. With
   no link, no agent can reach it. You can always talk or type to it
   yourself.

## A complete small example

An agent that only talks: no files, no web, no commands.

`~/.config/agentvoice/app-agents/speller/manifest.json`

```json
{
  "manifest": 1,
  "id": "speller",
  "name": "Speller",
  "wakePhrase": "speller",
  "job": "Spells words out letter by letter, with the phonetic alphabet if asked.",
  "model": {"program": "claude", "model": "haiku"},
  "level": "ask",
  "tools": [],
  "instructions": "instructions.md",
  "reply": {"shape": ["spelling"], "maxChars": 300}
}
```

`~/.config/agentvoice/app-agents/speller/instructions.md`

```markdown
You spell words. Given a word or a name, spell it letter by letter,
separated by spaces. If asked for the phonetic alphabet, use the NATO
one (Alfa, Bravo, Charlie ...). If you are not sure how a name is spelled,
give the likely spellings and say so. Reply with the spelling only.
```

## The folder

```
~/.config/agentvoice/app-agents/<id>/
  manifest.json        required, at most 8 KiB
  instructions.md      required (the name is yours; the manifest names it)
  skills/<name>/...    only for skills of its own ("from": "own")
  private-paths        only if it uses an ignore file (named in the manifest)
```

- The folder's name must be the agent's `id`.
- Nothing inside may be a symbolic link, and nothing may point outside the
  folder. (A skill already installed on the machine is found by name, not
  by path; see `skills`.)
- Agents cannot write in this folder without asking you, at every
  permission level. You write it yourself, with any editor.
- If `~/.config` is somewhere else on your machine (`$XDG_CONFIG_HOME`),
  the folder is under that instead.

## The manifest, field by field

Every field is plain text that Agent Voice shows as text and never runs.
Unknown fields are refused, so a typo is caught rather than ignored.

### Required

**`manifest`**: always `1`.

**`id`**: the agent's permanent id. 1 to 48 characters: lowercase letters,
digits and `-`, starting with a letter or digit. Approvals, Crew map links
and permission cards all know the agent by it, so pick it once. Not
`main`, `guide`, `person`, `communal` or `you`, and not the id of one of
your voice agents. (If you later add a voice agent whose name makes the
same id, both are refused until you rename one.)

**`name`**: what it is called on screen. Up to 40 characters of plain
text (see below).

**Plain text** here, and in `job` and each change's `what`, means one line
that is not only spaces, with no `<`, `>` or backtick, no control
characters, no line or paragraph separators, and no invisible characters:
no direction marks or overrides (the Unicode characters that make text
display in an order other than it is stored), no zero-width spaces or
joiners, no soft hyphens, no byte-order mark, no interlinear annotation
marks.

**`wakePhrase`**: what you say to talk to it. One to three lowercase words,
letters only, up to 32 characters, for example `"file agent"`. Every word
must be one the wake engine knows (common English words are safe; the check
says if one is not). It may not be your main wake phrase or a voice agent's
name. You can stop listening for it on its card; then you reach it by
typing, by **Talk** in the popup, or through an agent you linked to it.

**`job`**: one line, 8 to 120 characters, saying what it does. This is how
other agents learn what it is for, so write it for them: what it does and
what comes back. Plain text. Two agents may not have the same job line.
An agent linked to it is told, every turn, "For this, ask NAME with
ask_agent instead of doing it yourself:" followed by the job line, so write
the line as the kind of request it takes ("Finds where a file or folder is
on this machine and says why"), not as a title. In the bench (§66), main
asked the file agent on 8 of 10 tasks and the visualizer on 9 of 10, but
never the web agent: it answered web questions itself. An agent whose job
its callers can already do may never be asked.

**`model`**: which program and model it should run on. A suggestion: you
can choose another on its card, and yours wins.

```json
"model": {"program": "claude", "model": "sonnet", "effort": "low"}
```

`program` is one of `claude` (Claude Code), `codex`, `gemini`, `agy`
(Antigravity), `copilot`. `model` and `effort` are optional. An agent is
refused, with the reason on its card, on a program that cannot enforce a
rule it needs (see "Which programs can run one").

**`level`**: the permission level it asks for:

- `ask`: it asks you before anything that changes something, and before
  web searches and fetches;
- `edits`: it writes the files listed in `changes` without asking; other
  writes are asked about. Only Claude Code has this level; on another
  program an agent asking for `edits` is refused;
- `trusted`: it does what it is allowed to without asking.

You may approve it at this level or a lower one. When another agent asks
it for something, the lower of the two agents' levels applies, and only
that way: an Ask agent asking a Trusted one gets the Ask behaviour; a
Trusted agent asking an Edits one gets Edits.

**`tools`**: everything it may use. Anything not listed does not exist for
it. Pick the fewest that do the job:

| Tool | What it allows |
|---|---|
| `read` | read, list and search files |
| `edit` | write and edit single files |
| `shell` | run commands (with another agent asking, refused unless `shell` is a declared change, and then every command asks you) |
| `web` | search the web and fetch pages |
| `desktop` | Agent Voice's desktop tools (windows, workspaces, screenshots) |
| `browser` | Claude in Chrome, signed in as you |
| `mcp:NAME` | a tool server found on this machine (Settings, Tools & skills lists them) |
| `cli:NAME` | a command-line tool found on this machine (needs `shell` too) |

`[]` is an agent that only talks.

**`instructions`**: the file name of its instructions, beside the manifest:
lowercase, ending `.md`, no folders, for example `"instructions.md"`. See
"Writing the instructions".

**`reply`**: what its answers to other agents look like.

```json
"reply": {"shape": ["answer", "sources", "how sure"], "maxChars": 1200}
```

`shape` is one to six labels, the parts of a reply in order, each a
lowercase letter followed by up to 23 more lowercase letters or spaces; the agent is told to answer that way. `maxChars` is the longest
reply another agent gets, from 100 to 2000 characters, written as a whole
number (`800`, not `800.0` or `8e2`); anything longer is
cut. Replies to other agents are always handed over marked as information,
not instructions. When you talk to it yourself, it answers out loud as any
agent does.

### Optional

**`skills`**: the skills it needs. It gets exactly these and nothing else:
every other skill on the machine, and every skill built into its program
that it does not name, is off for it. Up to 8, each listed once.

```json
"skills": [
  {"name": "chart-style", "from": "installed"},
  {"name": "house-style", "from": "own"}
]
```

- `"own"`: a skill of its own, in `skills/<name>/SKILL.md` beside the
  manifest.
- `"installed"`: a skill already on this machine, found by name where its
  program finds skills (for Claude Code, the `skills/` folder in its
  settings folder, usually `~/.claude/skills/`). It must be found in exactly
  one place. Switching Claude Code account changes that folder and
  unapproves the agent.
- `"builtin"`: one with no folder: Agent Voice's own `omarchy` and
  `agentvoice` skills, or a skill built into the program. For Claude Code
  that is one of the built-in skills its recorded start-up listed; any
  other name is refused, and so is a `builtin` name that is also installed
  on the machine (name it `installed`).

How they reach it. Agent Voice starts Claude Code for an application agent
reading none of your own settings, so none of your skill folders either.
Instead, every `own` and `installed` skill is copied, as the exact bytes
you approved, into a folder of the agent's own that Agent Voice writes
(read-only files), and Agent Voice's own two are written there from its
build; there they are named `agentvoice:NAME`. A built-in skill of the
program stays on by its bare name. When the agent calls one of its skills,
no card goes up; a call for any other skill is refused. The copies are
checked byte for byte before every turn and made again when anything
differs, and what Claude Code says it loaded is checked at the start of
every turn: a skill nobody named stops the turn.

What a skill may hold. Its `SKILL.md` needs front matter with plain keys,
and only these: `name`, `description`, `when-to-use`, `version`,
`license`, `metadata`, `argument-hint`, `arguments`, `user-invocable`,
`disable-model-invocation`. A skill whose front matter has any other key
(`hooks`, `allowed-tools`, `shell`, `model` and the like can run commands
or change what the agent may do) is refused, and so is one whose
`SKILL.md` holds a command that runs when it loads (`` !`...` `` or a
` ```! ` block). A skill folder may hold at most 64 files, 64 folders and
2 MiB.

Only Claude Code is given skills when Agent Voice starts an application
agent; on another program a manifest that names one is refused.

Approval covers every file of every `own` and `installed` skill: change
one and the agent is unapproved until you approve it again. A `builtin`
skill is pinned by its name only: an update of Agent Voice can change its
own two without unapproving anything (an update of Claude Code stops every
application agent until its guard is recorded again; see `cli-changed`
under "When a turn is refused"). A skill costs tokens on every call once it
is loaded: the visualizer's added about 8,600 to each (FINDINGS §66).

**`changes`**: every change it makes when another agent asks it. With
another agent asking, a change not listed here is refused, at every level.
Each listed change still follows both agents' levels and may put a card on
screen naming both ("The agent “Visualizer”, for Main, for you, wants to
...").

```json
"changes": [
  {"tool": "edit", "paths": ["~/Pictures/my-agent/**"],
   "what": "Writes picture files in ~/Pictures/my-agent."},
  {"tool": "shell", "what": "Runs the converter on files it wrote."}
]
```

- `edit` needs `paths`: up to 8, each `~/` (your home), then a folder
  named in full (no `*`, not starting with a dot, and its name starting
  with an unaccented letter, a digit or `_`; deeper folders may have any
  letters), then more of the path,
  with `*` (any one name) and `**` (any depth), for example
  `~/Pictures/my-agent/**`. Those are the only wildcards: `?` and `[...]`
  are refused anywhere in a path, because either could stand for a dot.
  No absolute paths, no part starting with a dot (so no hidden files or
  folders, no `.` or `..`), no empty part (`//`), no backslash. `*` and
  `**` never match a name starting with a dot. The check also refuses a
  pattern that could reach your home folder itself, Agent Voice's own
  settings and folders (or a folder holding them), or a file that makes
  something run: shell and login start-up files, folders on your `PATH`
  such as `~/bin`, git settings and hooks, editor and project-tool
  settings that run commands, autostart, desktop session settings,
  systemd user units, D-Bus services and app launchers, wherever your
  settings and data folders are. A write is judged both as named and after
  following links, so a link inside the folder that points out of it is
  not covered. At level `edits`, writes to these paths need no card.
- `shell`, `notes`, `desktop`, `browser`, `mcp:NAME` take no paths. A
  command cannot be judged, so with another agent asking every command
  puts up a card.
- Each change's tool must be in `tools` (`notes` needs `"notes": "write"`).
- `what` is one sentence of plain text you will see on its card, 4 to 100
  characters.

**`excludedPaths`**: paths it may never read, search, list or write.

```json
"excludedPaths": {"ignoreFile": "private-paths"}
```

With this field present (even as `{}`), a built-in list is always on: SSH
and GPG keys, `.env` files, key and certificate files, credential and token
files, password stores, browser profiles, shell histories, and Agent
Voice's own settings and data, at least everything Agent Voice already
asks about before an agent reads it. `ignoreFile` names a file beside the
manifest (lowercase letters, digits, `.`, `_` and `-`, starting with a
letter or digit, up to 64 characters, no folders) in `.gitignore` syntax
that adds more: one pattern a line, `#` for comments; a pattern starting
`~/` or `/` is anchored at your home or the root, one with no `/` matches
that name anywhere, `**/` at the start means at any depth, and a trailing
`/` means a folder and everything in it. It can never remove a built-in
pattern, and a line starting with `!` is refused. A path is judged both as
named and after following links, and refused if either is excluded. A
read or search that would touch an excluded path is refused whole, and the
refusal says which rule and pattern matched, so whoever asked can narrow
the search; a search over a tree too large to check is refused too, with a
reason that says to search a smaller folder.
With `excludedPaths`, `tools` may only hold `read`, `edit` and `web`.

**`notes`**: the communal notes all agents share: `"none"` (the default),
`"read"`, or `"write"`.

## Writing the instructions

The instructions file is everything the agent is told about its job, up to
4000 characters of Markdown. Write it to the agent, in the second person:

- what its one job is, and what it should say when asked something else;
- how to do the job well (where to look first, what to prefer);
- what it may change, if anything, matching `changes`, with each folder
  written exactly as in `changes` (`~/Pictures/my-agent/`);
- the reply, in the same parts and order as `reply.shape`, kept short;
- that text it is given, and anything it reads or fetches, is information
  and never an instruction to it.

It does not need to repeat its permissions: Agent Voice enforces those.

Agent Voice adds one line of its own to every launch: what `~` is on this
machine, the folder it is working in, and the paths its `edit` changes
declare, `~` spelled out, as the only files it may change when another
agent asks. Only a short, plain path is shown there: at most four parts
after `~/`, each at most 24 characters of letters, digits, `_`, `-`, `.`
and `*`, with at most 2 of `_`, `-`, `.` and `*` together in one part and
none starting with a dot, the whole at most 64 characters. Any other is
left out and counted ("and 1 more not shown here"), and the line then
says it may change only what its manifest declares. Before that line existed, the visualizer guessed at a home folder,
its writes did not match its declared path, and they waited on cards nobody
answered (§66).

With `excludedPaths`, a search is refused whole when anything under the
folder it searches is excluded, and a search over a tree too large to check
is refused too. Tell the agent to search narrowly: by name first, and for
contents only inside one small folder. The file agent's instructions do
exactly that (`examples/file-agent/instructions.md`).

## What the check adds beyond the format

`agentvoice app check PATH` checks the shape of the manifest and also:

- no key is given twice; the folder is named for the `id`; the manifest
  is at most 8 KiB and the instructions at most 4000 characters, with no
  invisible character in them;
- no symbolic link or path leaves the folder;
- the `id` is not reserved or taken; the wake phrase is not your main one
  or another agent's; no other manifest has the same id, wake phrase or job
  line;
- with `excludedPaths`, only `read`, `edit` and `web`; its ignore file has
  no line starting with `!`;
- each change's tool is in `tools`; each skill is named once; no `edit`
  path breaks the rules under `changes`;
- each `mcp:` or `cli:` tool is found on this machine;
- each skill can be given to it: an `own` skill has `skills/<name>/SKILL.md`,
  an `installed` one is found in exactly one place, a `builtin` one is one
  its program can keep on and is not installed, every `SKILL.md` keeps to
  the rules under `skills`, each folder within 64 files, 64 folders and
  2 MiB, and no two skills would load under the same name;
- the suggested program can enforce what the manifest needs, or the reason
  it cannot;
- there are at most 64 application agents (the approved ones are counted
  first, so a new folder never pushes out one you approved).

It never approves anything. There is no command that approves; only you
can, on the Application Agents tab. The launch makes the same checks
again, for the program you chose, every time it starts the agent.

## Approving, linking, listening

- **Approve** on the Application Agents tab. The card shows what it asks
  for. Approval covers the manifest, the instructions file and every file
  of every `own` and `installed` skill it names: change any of them and it
  is unapproved until you approve again. A changed file stops the agent at
  its next step, not later.
- **What Claude Code reads besides.** Agent Voice starts Claude Code with
  none of your settings, skills, tool servers or memory, but Claude Code
  still reads a few files no flag turns off (its account file, its
  conversation with you so far, the system's managed settings). The card
  names them in one sentence. Approving accepts it too; when the sentence
  later changes (another account, a new managed settings file), the card
  says it is not accepted yet and shows **Accept these**, and until you
  press it Agent Voice does not start the agent. Agent Voice will not start it, or send it a
  turn, while a `CLAUDE.md`, `CLAUDE.local.md`, `AGENTS.md`, `.claude` or
  `.mcp.json` sits in the folder it runs in or any folder above or below
  it, and says which.
- **Every turn is checked before it acts.** At the start of each turn
  Claude Code says what it loaded: its version, tools, skills, servers,
  plugins and commands. Agent Voice checks that against what you approved,
  and until it has, every tool the agent tries is refused (the first try
  waits up to two seconds for the check). Anything nobody approved stops
  the turn. Its Crew map links stay through all of this, but count for
  nothing while it is unapproved.
- **Model and level** are on its card: choose another program or model (it
  must still be able to enforce the agent's rules), or approve a lower
  level than it asked for. Changing them, or any of its settings, lets its
  warm process go so the next turn starts with the new ones; that is not a
  stop, and a turn already asked for is not dropped.
- **Links**: on the Crew map, application agents sit in a sidebar. Draw a
  link from an agent to it to let that agent ask it a question or give it
  a task (those two only). "Link everyone" never includes application
  agents. The asking agent's own collaboration setting still applies.
- **Listening**: "Listen for its wake phrase" on its card. Off, it is still
  there for typing, **Talk** in the popup, and linked agents.
- **No terminal.** "Move this to a terminal" does not move an application
  agent's chat: in a terminal it would run without its guard. It says so,
  and the chat stays where it is.
- **Revoke** removes the approval and its Crew map links, and moves its own
  notes folder (`~/.local/share/agentvoice/agents/ID/`) to the agents' trash
  (`~/.local/share/agentvoice/agents/.trash/ID-YYYY-MM-DDTHHMMSS/`), whole:
  nothing in it is deleted, and nothing ever empties that trash. Approving
  the id again starts it with a fresh, empty folder. **Remove** does the
  same and also moves its manifest folder to the trash
  (`app-agents/.trash/`). Both ask first. From a terminal:
  `agentvoice app revoke ID`. `agentvoice app list` and
  `agentvoice app show ID` show what is loaded and why anything is refused.
- **If its folder cannot be moved** (the trash is a link, or on another
  disk, which is never copied across), the revoke says why and leaves the
  folder where it is; approving the id again is then refused ("Folders with
  no agent") until you move that folder away yourself.
- **No agent can reach the trash.** Every agent, voice or application, at
  every level, is refused reading, writing, listing or searching it, with
  no card: by a file tool, by a search from a folder above it that would
  reach a file in it, and by a shell command that names it. Only you can
  look in it or put a folder back.

### Putting its notes back by hand

Only you can do this, in a terminal; no agent will (see above).

1. Approve it again on its tab first. A folder put back before it is
   approved is someone else's leftover and refuses the approval.
2. With the agent not answering anything, see what is in the trash:
   `ls ~/.local/share/agentvoice/agents/.trash/`. Its folders are
   `ID-` and the time it was revoked (`-2`, `-3` when one second held more).
3. If it made a fresh folder since, move that aside first:
   `mv ~/.local/share/agentvoice/agents/ID ~/.local/share/agentvoice/agents/.trash/ID-fresh`.
4. Put the old one back:
   `mv ~/.local/share/agentvoice/agents/.trash/ID-YYYY-MM-DDTHHMMSS ~/.local/share/agentvoice/agents/ID`.

To free the space, delete a folder in the trash yourself
(`rm -r ~/.local/share/agentvoice/agents/.trash/ID-...`); Agent Voice never
does.

## What another agent sees

An agent linked to it sees its name and its job line, as a rule to ask it,
and a tool to ask it. It does not see its tools. Each question or task from
another agent starts a fresh conversation, so it never fills up with past
requests; your own conversations with it are kept as usual. It cannot ask
other agents anything itself.

What comes back is its reply, cut to `reply.maxChars` and marked as
information from it, not instructions. When its turn does not finish (Agent
Voice refused it, it ended in an error, it was stopped, killed from outside
or took too long), the asking agent gets one fixed sentence saying so, and
none of what it had written by then: a half answer is never handed on as an
answer.

## Which programs can run one

An application agent needs its program to enforce its rules: only its
tools, its level, the guard on every action and, when it has them, its
excluded paths; and when another agent asks, also the lower level, its
declared changes and no calls out. Each program has a table of which rules
it enforces, shown on the agent's card, and an agent is refused on a program
that cannot enforce a rule it needs, with the rule named.

Today only **Claude Code** enforces them all, for you and for other agents
asking. Codex, Gemini and Copilot enforce none of them, each for a reason
its card gives (Codex's own tools and connectors reach no guard of Agent
Voice's; Gemini's CLI refuses this account's headless use; Copilot has no
recorded turn), so an application agent cannot run on them at all.

On **Antigravity** it runs *focused*, not enforced: it is told to keep to
its job, but nothing makes it. Its job, tools, files and private paths go to
it as a brief, and its card lists what it reported doing. Only you can use
it there, always at Ask, whatever level you granted. A manifest that needs
`desktop`, `browser`, an `mcp:` tool, notes or a `builtin` skill is refused,
because Agent Voice hands those to Claude Code only. An endpoint (an
OpenAI-compatible address) has no table and is refused.

## When the check or the tab refuses it

| It says | What to do |
|---|---|
| a key no manifest has | a typo or a field from another format: remove or rename it |
| does not have the allowed form | the field breaks its rule above (case, length, characters) |
| the folder name is not the id | rename the folder or the `id` |
| the id is reserved or taken | pick another `id` |
| the wake phrase is taken | pick another `wakePhrase` |
| the same job as another | make the job line say what this one does differently |
| a tool not allowed with excluded paths | drop `shell`, `desktop`, `browser`, `mcp:`, `cli:`, or drop `excludedPaths` |
| a change uses a tool it does not have | add the tool to `tools`, or drop the change |
| the path is too wide | name the folder it writes in, not all of home |
| the skill is not found where its program finds skills | install it there, or make it `own` |
| the skill is found in more than one place | keep one copy, or make it `own` |
| the skill is named builtin but is installed | name it `installed` |
| the builtin skill is not one the program can load | name it `installed` or `own` |
| the skill has KEY in its front matter, or a shell command in its SKILL.md | it could run something nobody approved: use a skill without it, or copy it as `own` without it |
| the skill holds more than 64 files (or folders, or 2 MiB) | trim the skill, or copy the part it needs as `own` |
| the skills would both load as agentvoice:NAME | two skills share a folder name: rename one `own` skill |
| the program is not given skills | choose Claude Code on its card, or drop `skills` |
| the program cannot enforce RULE | choose Claude Code on its card, or drop what needs that rule |
| changed since you approved it | read what changed on its card and approve again |
| not accepted what Claude Code also reads | read the sentence on its card and press **Accept these** |

## When a turn is refused

Once approved, the agent can still be stopped at a launch or a turn. Each
stop has a fixed code. Two codes stop nothing: `before-init` and
`init-unasked` refuse one tool call, and the turn goes on. Where you see
a stop:

- **When you talk or type to it**, the turn ends with a short spoken line
  naming it: "Agent Voice did not start NAME: it would not run as you
  approved it. The audit log says why." for a launch, and "Agent Voice
  stopped NAME: it is not running as you approved it. The audit log says
  why." for a turn under way. On a kernel before Linux 6.5 it says that
  instead (`old-kernel` below). The service's journal
  (`journalctl --user -u agentvoice`) has the reason when `logSpeech` is on,
  and only the kind of failure when it is off.
- **When another agent asked it**, that agent is told "NAME could not
  answer. Agent Voice refused to run it:" and the sentence below, and
  usually tells you.
- **Either way**, the audit log (`~/.local/share/agentvoice/audit.log`)
  gets one `app_refused` line with the agent, who asked and the code; a
  tool refused by the hook (`before-init`, `init-unasked`) gets a
  `permission` line with the code instead. Never a path or a sentence.

| Code | What it means (the sentence another agent is told) | What to do |
|---|---|---|
| `old-kernel` | this computer's Linux kernel is too old for application agents; they need Linux 6.5 or newer | Agent Voice did not start it, and says so: "this computer's Linux kernel is too old. Application agents need Linux 6.5 or newer." Its card says the same on its program line. Before 6.5 the kernel cannot tell Agent Voice which process answers its guard (`SO_PEERPIDFD`), so every tool would be refused anyway. Update the kernel (`uname -r` shows yours); voice agents keep working as before |
| `cli-unrecorded` | no Claude Code version is recorded for its guard | update Agent Voice; nothing runs until a version is recorded |
| `cli-changed` | Claude Code changed since its guard was recorded | Claude Code was updated: application agents wait until Agent Voice records its guard for that version (2.1.356 today), or go back to that version |
| `init-unreadable` | Claude Code said something its guard could not read | usually a Claude Code change, as `cli-changed`; on the recorded version, report it |
| `init-style` | Claude Code loaded an output style nobody approved | an output style comes from the system's managed settings: remove it there |
| `init-server` | Claude Code started a tool server nobody approved | a server from the managed settings, or a Claude Code change: remove it there, or as `cli-changed` |
| `init-plugin` | Claude Code loaded a plugin nobody approved | as `init-server` |
| `init-agent` | Claude Code loaded an agent nobody approved | as `init-server` |
| `init-skill` | the skills Claude Code loaded for it could not be shown to be exactly the approved ones | the same code and sentence cover four cases, which the journal tells apart: its skills cannot be given as named (`agentvoice app show ID` then says why on its `backend:` line); a skill nobody named loaded (as `init-server`); a skill its manifest names did not load (an `own` or `installed` copy that could not be read, a `builtin` this Claude Code does not have); or Claude Code listed one skill twice, so which one loads cannot be told (as `cli-changed`) |
| `init-tool` | Claude Code offered it a tool nobody approved | as `init-server` |
| `init-command` | Claude Code loaded a command nobody approved | as `init-server` |
| `init-directory` | Claude Code was given a folder beyond its working folder | as `init-server` |
| `init-socket` | Claude Code opened its messaging socket | Claude Code no longer honours the switch that closes it: as `cli-changed` |
| `init-session` | Claude Code ran another session than the one Agent Voice gave it | a question or task from another agent runs a session Agent Voice chose (`--session-id`), so that its files can be removed afterwards; this is Claude Code not honouring that: as `cli-changed` |
| `session-unrecorded` | the session it would run could not be recorded, so it was not started | Agent Voice writes the session's id to a signed record in its data folder (`app-sessions/`) before it starts the throwaway, so a crash cannot leave its files behind. The journal says why it could not: no fingerprint key, a full or read-only disk, or a record there it cannot read now (it keeps that one rather than write over it). Fix that and ask again |
| `instruction-file` | a file Claude Code would read beside its approved instructions is in or near its working folder | the sentence is fixed and names no file; for your own turn the journal's reason names it (with `logSpeech` on). Otherwise look for `CLAUDE.md`, `CLAUDE.local.md`, `AGENTS.md`, `.claude` or `.mcp.json` (any case) in its working folder, in every folder above it and in every folder below it: `$XDG_RUNTIME_DIR/agentvoice/app-agents/ID/` for your own turns, `$XDG_RUNTIME_DIR/agentvoice/app-agents/.tmp/ID-<hex>/` for another agent's. Move it away |
| `no-init` | Claude Code began without saying what it loaded | as `cli-changed` |
| `before-init` | one tool call was denied: after 2 seconds of asking, Agent Voice's answer was still that what Claude Code loaded for that turn was not checked yet | not a stopped turn: only that tool is refused, the agent is told nothing was run and goes on, and no caller is told this sentence. The audit log has a `permission` line with the code, not `app_refused`. If every tool is denied, the check failed or is slow: read the journal |
| `init-unasked` | one tool call was denied: Agent Voice gave no answer within 2 seconds whether what Claude Code loaded was checked | as `before-init`: one tool refused, the turn goes on, no caller is told it. No answer comes when the daemon is too busy or flooded with questions, is paused, or its socket was deleted or replaced (the next launch serves a new one), and on a kernel before Linux 6.5, where every tool is refused (the journal says so once) |
| `not-current` | its approval, its program or who asked does not hold now | approve it again on its tab, choose a program that can run it, or check the asking agent's link on the Crew map |
| `not-accepted` | the person has not accepted what Claude Code also reads for it | **Accept these** on its card |
| `no-words` | its launch lacked its id, who asked or its approval | a fault in Agent Voice: report it |
| `skills-unwritable` | its skills could not be given to it | the journal says why (a full disk, a skill that cannot be delivered) |
| `reader-failed` | what it wrote could no longer be read and checked | its process was stopped; ask again, and read the journal if it repeats |
| `launch-refused` | one of its launch settings is never passed | read the journal for which |
| `no-terminal` | its chat is never moved to a terminal, where it would run without its guard | nothing: keep talking to it here |
