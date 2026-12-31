# Application agents: approving, using and fixing one

An application agent is an agent with one job: finding files, looking things up
on the web, drawing diagrams, or whatever you need. It has a settings page of its
own, and it does nothing until you approve it.

## Making one

Talk to one of your agents about it. Give that agent the skill **make-app-agent**:
Settings, Agents, the agent, Tools & skills, **Add a skill**. Then say what you
want, such as "make me an application agent that ...". It asks a few questions, shows you the
page before anything is built, and lets you try it. The skill's own files are in
[make-app-agent/](make-app-agent/SKILL.md), and can be read by any other coding agent, or by you.

An agent is a small folder, `~/.config/agentvoice/app-agents/<id>/` (under
`$XDG_CONFIG_HOME` if you set that): `manifest.json`
(what it is and the most it may do), `instructions.md`, usually `settings.json` (its
page), and perhaps skills of its own. The exact format is in
[manifest-2.schema.json](manifest-2.schema.json) and
[settings.schema.json](settings.schema.json). [examples/file-agent](examples/file-agent)
is a full one. Agents of the first format
([manifest.schema.json](manifest.schema.json)) still work, with no settings of their own.

To give Visualizer your design skill, name it under `skills` in its
`manifest.json` and approve Visualizer again.

- `agentvoice app check FOLDER` says what is wrong with one, what is worth knowing and
  what each of its settings comes to.
- `agentvoice app draw FOLDER` draws its page, `--show` in a window. Nothing there is saved.
- `agentvoice app list` and `agentvoice app show ID` say what is loaded, and why one is refused.

None of these approves anything. There is no command that does.

## Approving, linking, listening

- **Approve** on the Application Agents page. The card shows what it asks
  for. Approval covers the manifest, the instructions, the settings file, the file of
  private paths and every file of every `own` and `installed` skill it names: change any
  of them and it is unapproved until you approve again. A changed file stops the agent at
  its next step, not later.
- **Its settings** are yours to change on its page once it is approved, or by talking to
  it: it proposes, and you answer on screen. (One on Antigravity can't propose a
  change; use its page.) A setting marked "enforced" is a rule Agent Voice
  holds it to; the others are only told to it. Loosening a rule asks a second time. Your
  choices are kept apart from its files, and an agent whose choices can't be read does not
  start.
- **What was not done on Agent Voice's own pages waits.** An approval or a loosened rule that got
  into the settings another way is listed at the top of the page and does nothing until you confirm it.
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
- **What a watching agent can still see.** It is kept from chats that are or were in a folder it may not look in, but
  a chat from a private folder might rarely still be named, when nothing says any more that it was there. The agent doesn't show a chat's messages, but
  a chat's name, or a terminal's window title, can repeat words from one. The title of a window that matches what was asked for goes to the
  agent, and can name a private file. When it says that its list of folders is full, no new chat can be watched until you
  remove the agent and add it again.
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
requests; your own conversations with it are kept as usual. It can ask only
the application agents its manifest names under `asks`, one question at a time,
and one that was asked that way asks nobody else.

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

On **Antigravity** it runs in a closed box where it sees only its own folders and
the ones you gave it, and that holds: rules about places (`paths.*`) are enforced. The rest
is told, not held: its job, its tools, what it asks you about. An agent with any other
rule does not start there. It can read your Google sign-in while it runs and send
what it reads out through Google; the card says so before you approve. It always runs at Ask.
Your other agents may ask it only after you turn on that agent's own switch, "Let my agents ask
it anyway", and confirm its warning. A manifest that needs `index`, `watch`, `asks`, `desktop`, `browser`,
an `mcp:` tool, notes or a `builtin` skill is refused, because Agent Voice hands
those to Claude Code only. An endpoint (an OpenAI-compatible address) has no
table and is refused.

## When the check or the tab refuses it

| It says | What to do |
|---|---|
| a key no manifest has | a typo or a field from another format: remove or rename it |
| does not have the allowed form | the field breaks its rule in the schema (case, length, characters) |
| the folder name is not the id | rename the folder or the `id` |
| the id is reserved or taken | pick another `id`; a new version of an installed agent keeps its name or its wake phrase |
| the wake phrase is taken | pick another `wakePhrase` |
| the same job as another | make the job line say what this one does differently |
| a tool not allowed with excluded paths | keep only `read`, `edit`, `web`, `index` and `watch`, or drop `excludedPaths` |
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
| the part X is not one this Agent Voice has | a misspelt part, or one from a newer version: that setting is not on its page |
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
