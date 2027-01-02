# Changelog

What each milestone changed, newest first. The commits hold the detail:
what was measured, and what was not verified. The version in
`manifest.json` has been 0.2.0 throughout the redesign round; builds are
told apart by commit (About shows both the settings' and the service's).

## Two skills about Agent Voice (2027-01-01)

- **The built-in skill is two.** `agentvoice` is for working by voice: the spoken commands, the wake
  phrases, what only you may do. `agentvoice-guide` is new: what Agent Voice can do, its pages, how
  to do common things, and every setting with a whole sentence instead of a few letters.
  One switch covers both, Agent Voice skills. The Guide has both too.
- **Built-in skills are in the lists.** Communal → Skills, each agent's Tools & skills tab,
  `agentvoice skills lanes` and `agentvoice skills communal` show them, with who has each.

## Working on the code (2027-01-01)

- **The rules are one page**, `AGENTS.md`, which every coding agent reads; `CLAUDE.md` loads it.
  The rest moved, word for word, into guides in `docs/dev/`, one for each kind of change.
- **A skill, `agentvoice-dev`**, gives the steps of a change and what else to update.
- **`docs/CODEBASE.md`** has the modules it was missing, and a test that fails when a new one is
  left out.

## Application agents, version 2 (from 2026-12-27)

- **Make one by talking.** The skill `make-app-agent` (Tools & skills, Add a
  skill) teaches one of your agents to design a new application agent with you.
  It replaces the written recipe; `docs/app-agents/running.md` keeps what was in it about
  approving, using and fixing one.
- **`agentvoice app draw FOLDER`** draws a draft's settings page with the code that
  draws the real one, in pictures or, with `--show`, in a window. It approves and saves nothing.
- **`agentvoice app check`** says which rule would hold a setting that is only told to
  the agent, suggests the part a misspelt one was meant to be, and warns of a second agent with
  an index, of places that aren't there, and of tools an agent isn't given. A changed copy of an
  installed agent can be checked beside it.

## The Agents page (from 2026-12-26)

- **Agents and Agent details are one page.** Every agent is a card across
  the top; the one you pick is below it, in five tabs: Setup, Personality,
  Tools & skills, Notes and Advanced. Old links to Agent details still open
  the right agent and tab. Keys 1 to 5 pick a tab; [ and ] pick the agent
  before or after.
- **Agents can be reordered** on All, by dragging the handle or by focusing
  it and pressing Up or Down. Main stays first. Trash and folders with no
  agent are on All as well.
- **Personality** is in cards, and what you type there is kept when you
  switch agents or leave the page. Its "What X is told" box is read only.
- **Talk while it works** is set on each agent's Setup tab. Conversation keeps
  how long it waits in silence first.
- **The crew settings are on the Crew map.** Collaboration, takes work and
  chat search are in the panel of the agent you click, for main and for each
  other agent. The map's panel also has a line for every agent.
- **The settings window can be resized.** Drag its bottom-right corner, or
  Tab to it and use the arrow keys (Shift for small steps). The title row
  sets the text size, from 80 to 220 percent, and Normal size puts both back.
  The size and text size are remembered. At a small size the sidebar folds
  to its icons. The window opens taller, and when it is short the agent cards
  shrink to one slim row each.
- **A note can be read by chosen agents**, not only by its own agent or by
  every agent. On Communal's Notes tab, a grid ticks which agents read each
  note, "Every agent" included. On an agent's Notes tab, you can share an
  existing note with it, give one of its notes to another agent, or take a
  note away. Only you change who reads a note, and every list, read, search
  and write checks it.
- **An agent can no longer lift a note's lock without asking.** The guard
  missed `unlock` when an option sat before the verb (`agents notes hazel
  --json unlock x`), and missed the `python3 -m agentfs` form. Both now ask
  first. (On dev as 8a79a3c.)

## The bug backlog (from 2026-12-22)

- **A Stop that lands as a turn starts is never lost.** It was wiped, and
  the turn ran on; a stopped task even said "completed". The same for the stop
  key, a lock, a quarantine, a deleted link and an agent switched off, and
  for a line an agent says unprompted.
- **Two ways round a card are closed.** A search whose file filter held two
  patterns ("*.txt,.env") read a secret file with no card. And a shell
  command could reach the person's own `agentvoice` commands by putting a
  redirect or a variable among its words. A command that names Agent Voice
  and cannot be read as a harmless one now asks, at every level.
- **The ryan voices no longer turn to gibberish at the word "dot".** One
  stressed "dot", which every spoken file name has, garbled the rest of the
  sentence. The word is now given to them with a lighter stress.
- **An agent tells you what its helper found.** Work given to another agent
  is done without speaking. When it is over, the agent that gave it takes a
  turn by itself at a quiet moment, tells you in its own words, and listens.
  Not while locked, muted, lent out or silenced, and at most three such turns
  in a row without you: then the result waits for your next message. "Stop"
  drops it. The fixed lines "I'll get Sora to do that" and "the task is done"
  are gone: a notification names who was given work, and it is said aloud
  only when that cannot be shown, or when the work goes to an outside server.
- **The multi-agent redesign's known gaps** (docs/CODEBASE.md, section 12):
  - The popup says why an open mic closed by itself.
  - A Stop on an agent's card counts while a request for it is being heard,
    leaves no window open after a line, and no longer silences later lines.
  - A task waits for an agent that is answering another's question.
  - A lock landing during a pass moves nothing.
  - The hook asks before an agent runs `agentvoice stop-agent`.
  - Send, "Nothing yet" and `agentvoice history` no longer take a message
    receipt for an exchange.
  - A card tells you to say the name its agent listens for.
  - A stopped turn of yours is no longer called a task.
- **Mute no longer ends the agents.** `agentvoice mic` signalled every
  process in the unit, and SIGUSR1 ends a CLI that does not handle it. It
  signals the daemon only now, and the log says who asked.
- **The installer's shortcuts are free keys.** They were Omarchy's own for
  Apps and the background. Now Super+Alt+X stops and Super+Alt+M mutes; the
  installer looks at Omarchy's bindings as well as yours, and Other settings
  → Keys says when a key runs two things.
- **Every agent knows its own name**, and the names of the notes it can
  read. Its name was told only with a personality; a note was found only by
  looking. Names alone: a note's text never goes in a prompt.
- **A stop ends in time.** Twice at logout the daemon was still there after
  Omarchy's two seconds. It now writes where each thread was, cleans up and
  leaves after 1.3 s. What held it those two times is not known; the next
  time says.
- **Add a skill** on an agent's Tools & skills: a searchable list of the
  skills on this machine it does not have, each with an Add, and Undo. The
  skill is copied into the agent's folder; nothing leaves where it was.
- **The readout can stay on one monitor**: Other settings → Monitor
  (`hudMonitor`). Unset, or unplugged, it follows you as before.
- **A missing program says how to install it**, on the agent's card and the
  Overview, the main agent's included.
- **"Jarvis" is gone** from the suggested names, the example phrases and the
  examples. openWakeWord's default is now "hey mycroft": on that engine with
  no wake model chosen, say that, or choose "hey jarvis" again.
- **`agentvoice agents rename-ids OLD=NEW`** gives an agent a new id and
  moves everything kept under the old one: settings, crew links, folder,
  chats and sessions, notes, figures. It says what it would do until
  `--apply`, refuses while the service runs, and puts all of it back if any
  part fails. The audit log keeps the names things happened under.

## Focused application agents on Antigravity (2026-12-22)

An application agent can run on Antigravity, told to keep to its job rather
than made to. Its card says so: "Focused, not enforced: it is told to keep to
this job, but nothing makes it."

- **For you only, at Ask only**, whatever level was granted. A link into one
  carries nothing, and the Crew map says why.
- **A third answer in the support table**, `focused: <what stands in>`,
  beside enforced and refused, for the person's column only. What can be
  checked still is: the approval before every turn, and a tool, notes or a
  skill that only Claude Code is handed is refused.
- **The brief** (`daemon/focused.py`): job, tools, files it may write,
  private paths and its skills' files, from the approved manifest.
- **What it reported doing** is on the card, with anything outside its job
  marked. A search's or command's words are kept only while chats are saved.
- **Typing to any other application agent is off** while one is approved on
  Antigravity, which has no hook to stop it typing as you.
- **Recorded on agy 1.6.2**: a web agent turn (three searches, no card) and a
  visualizer turn (read its skill, one card, one file written). Not tried in
  the running service.

## The guard recorded on Claude Code 2.1.356 (2026-12-22)

Claude Code moved from 2.1.337, so the check, the deploy and every
application agent's launch refused until this.

- **Every recorded turn made again** on 2.1.356, each through the adapter's
  own `_spawn` (`bench/app-agents/rec_launch.py`). The six that had no
  committed recorder have one: `record-rule-turn.sh`.
- **More of Claude Code's own records are closed to agents**
  (`TRANSCRIPT_NAMES`): background sessions (`jobs/`, `daemon/`), `backups/`,
  feedback drafts and bundles, `/insights` reports, `uploads/`,
  `image-cache/`, `tasks/` and `child-logs/`.
- **A throwaway's `session-env/ID/` is swept too.** 2.1.356 writes a file
  there, and one in `file-history/ID/`, even with
  `--no-session-persistence`; the first was being left behind.
- **New built-ins, each looked at before it was listed**: the plugins
  `cc-plugin-flag` and `cc-plugin-flag-gate`; the skill `eval-builder`,
  switched off by name like the others; the command `big-bets`.
  `design-consent` and `design-revoke` are gone from Claude Code and from
  the list.
- `grep_globs` and the Glob rules in `exclusions.py` were compared with
  2.1.356 offline and needed no change.

## Application agents: the last follow-ups to G1 (G3, 2026-12-21)

Decided by the person on 2026-12-21. Local branch `app/g3`; nothing
deployed.

- **A throwaway's session id is Agent Voice's choice.** A uuid4 is made
  before each launch, written with the Claude Code settings folder into the
  signed record before the spawn, and passed as `--session-id` (never
  `--resume`). An init naming any other session, or none, is refused with
  the new code `init-session`; nothing the child says is recorded any more.
  The assigned id is swept on success, on refusal (after the stopped
  process ends) and from the record after a crash, with no transcript.
  Recorded on Claude Code 2.1.337 (`tools/session-id-turn.json`): the init
  and every line carried the id given, and with `--no-session-persistence`
  nothing on disk was named by it.
- **A record that cannot be read for now is kept.** `read_app_sessions`
  answers `RECORD_UNREADABLE` (a descriptor limit, an I/O error, the key
  unreadable for now) apart from "no record"; a removal keeps such a
  record, adding to one refuses rather than writes over it, and the sweep
  leaves it for a start that can read it.
- **The resume fixture recorded again** with Trusted's G1 matcher (three
  real turns, Claude Code 2.1.337), and its one-difference allowance in
  `tests/test_adapters.py` removed. The procedure is now kept:
  `tests/fixtures/resume/record-claude.sh`.
- **The suite leaves nothing in /tmp.** The collab, chat-search and
  exclusions tests made socket folders with `tempfile.mkdtemp` and never
  removed them (the tmpfs ran out of inodes); they use a `short_tmp`
  fixture that removes its folder, and three bench scripts remove theirs at
  exit. The spin test left a `mktemp` file (`/tmp/tmp.*`) on every run; it
  now runs with its own TMPDIR. A run that leaves anything new directly in /tmp (or TMPDIR), but
  `pytest-of-*`, now fails, naming each entry; each xdist worker removes its
  sandbox before it reports done.
- Two tests no longer depend on who runs them: the failed-removal sweep
  test injects `EACCES` instead of a 0500 folder (root ignores it), and the
  relative-wildcard trash test runs the hook from an empty folder of its
  own.

- **Round 1 of review.** No record, no launch (`session-unrecorded`).
  Letting go waits for every process a throwaway started, escalates to
  SIGKILL, and keeps the record while one may still run; the init's
  session check is tied to the process. Records carry a signed version, and
  a G1 record's ids (its child's) are never deleted. Only errors that pass
  keep a record as unreadable; EPERM keeps it as refused; a socket at its
  name is no record; 0000 folders and own records are repaired; a malformed
  MAC is no record and never stops the sweep; a record for another settings
  folder is never discarded. Each test run gets a private TMPDIR (the check
  and the conftest), only this project's names count in /tmp itself, and
  short socket folders stay in /tmp. A drive in the frame-loop tests starts
  with the CLI's mailbox empty (a command another test left failed
  `test_nothing_heard_and_too_short` once). The resume recorder makes its
  own scratch folder and never removes a given path.

- **Round 2 of review.** The recorder scripts (the resume recorder, the
  three bench turn recorders and the messaging-socket probe) each make a
  new scratch folder with `bench/scratch_pin.py` (realpath, then mkdtemp
  inside /tmp or a folder of yours there) and remove only that: through a
  descriptor on it, checked against its device and inode, never following
  a link, the credentials copy unlinked relative to `claude/` opened with
  O_NOFOLLOW. Their first argument is now a parent folder, and the scratch
  folder goes at exit unless `REC_KEEP=1`. A record is replaceable only
  once it is known gone (ENOENT), not a file (a link, a socket, a device)
  or not a valid signed record: any other read error keeps it, an EACCES
  that outlives the 0000 repair included, and the repair's own errors are
  no longer swallowed. The repair refuses a hard-linked record before any
  change, and the record folder is repaired through a descriptor checked
  against its lstat. A throwaway's process group counts as ended only when
  `killpg(pgid, 0)` says ESRCH (a member left gets SIGKILL); each process
  it starts is noted (pid and start time) in the signed record, and the
  start-up sweep leaves the record and what it names while one runs. The
  suite's /tmp check uses the exact prefixes this project makes and skips
  another run's private folder; onnxruntime's `.ses` lands in the sandbox
  instead of being exempted; the check decides its temp folder's emptiness
  with `find`, so a name that is only a newline is seen.

## Application agents: the person's follow-ups on the guards (G1, 2026-12-21)

Five follow-ups the person decided on 2026-12-21. Local branch `app/g1`;
nothing deployed, and the hand test's new steps (25 to 27) have not run.

- **A revoked agent's notes go to a trash.** Revoke (and remove) moves the
  application agent's own folder in the agents' folders into
  `agents/.trash/ID-YYYY-MM-DDTHHMMSS/` by one rename (`renameat2`, no
  replace, same filesystem; `-N` when taken), so the id approved again
  starts fresh. Nothing empties it. A move that fails leaves the folder,
  says why and keeps the leftover refusal. The record of folders kept
  across a revoke (`.app-folders.json`) is gone. The recipe says how the
  person puts a folder back by hand.
- **No agent reaches the trash.** Every agent, voice or application, at
  every level, is refused outright (no card) a read, write, listing or
  search of it: the file tools, a Glob or Grep from above judged by
  ripgrep's listing with its glob and type, and a shell command naming it.
  Trusted voice agents on Claude Code now hook Read, NotebookRead, Glob and
  Grep too (allowed unjudged otherwise); the resume fixture was recorded
  before that and allows exactly that matcher difference until it is
  recorded again.
- **A throwaway's session records** (for each session id Agent Voice
  recorded for it, the transcript, file checkpoints, todo list and debug
  log; its `projects/<key>/` entry once empty) go with its working folder,
  at the end of its turn and in the start-up sweep.
- **The sweep runs one at a time** (an `fcntl` lock in the runtime folder;
  a second run returns at once and says so).
- **The card clients pin their listener with a pidfd** (`SO_PEERPIDFD`),
  as the init gate does; before Linux 6.5 voice agents' cards keep the pid
  alone (SECURITY.md).
- **Before Linux 6.5 no application agent is started**: the launch is
  refused (`old-kernel`), the person hears that Linux 6.5 or newer is
  needed, the card says so, and the recipe has the row.
- **Round 1, after review**: a call whose reach of the trash cannot be
  judged is refused; Monitor and every shell tool are hooked at Trusted;
  shell spellings with `//`, `/./`, a `cd`, `..`, `$HOME`, an XDG variable
  or a wildcard before `.trash` are refused; an absolute Glob is judged
  with its own glob and a Glob through a link from where it resolves; no
  agent may name the sweep's lock; the move puts a folder back when the
  trash or the folder changed under it. A throwaway's sessions are only
  those Agent Voice recorded (a signed record in `app-sessions/`, written
  before the launch and at the init), never an id read from disk, never a
  whole `projects/` entry; the crash sweep works from the records. The card
  clients decide peer-pidfd support once and refuse when it cannot be
  probed. A test that read the init marks before the adapter wrote them
  (about 1 run in 12 under load) now waits for them.
- **Round 2, after the second review**: a throwaway records only the
  session id of its first init that passed every check (a refused init, a
  later one and a `result` line add none); its record is written under a
  random `O_EXCL` name through the record folder's descriptor, read without
  waiting (a FIFO cannot hold the sweep) and kept until everything it
  names is gone, or while its settings folder is not known; relative
  wildcards before `.trash` are matched in the shell's folder, not the
  hook's, and more than 64 candidates refuse; the card clients fall back
  to the bare pid only on a kernel before 6.5 whose probe said
  `ENOPROTOOPT`. SECURITY.md names who can write the agents' folder and
  three more limits.

## Application agents (2026-12-21)

An application agent environment: one recipe for an agent with a single
job, and the parts of Agent Voice that load, approve, run and advertise any
agent made from it. Built on the local branch `app-agents`; nothing here
has been deployed. The guide was `docs/app-agents/recipe.md`, now
`docs/app-agents/running.md` and the skill `make-app-agent`.

- **Manifests** (`appagents.py`): a folder per agent under
  `~/.config/agentvoice/app-agents/`, checked against a frozen schema and
  the machine, fingerprinted (manifest, instructions, every skill file).
  `agentvoice app list|show|check|revoke|remove|wake-check`; no approve
  verb.
- **The Application Agents page**: what each asks for against what was
  approved, approve, the person's own model and level, Accept these (what
  Claude Code also reads), listening on or off, revoke and remove, the
  wake-phrase check measured on demand.
- **The guard** (`permission_hook.py`): every tool of an application agent
  reaches the hook at every level; a deny-first gate re-reads the approval
  and the fingerprint at each call; the caller word (`=person` or an agent
  id); lower-wins one way; declared changes before the level; excluded
  paths refused, not asked (`exclusions.py`); only its own skills; no reach
  into the crew, typed and chats folders for another agent; tools denied
  until the turn's init is checked (HPC).
- **The launch** (`adapters/claude_code.py`, `runtime.app_launch_check`):
  only on a program whose support table enforces every rule it needs
  (today Claude Code; Codex, Gemini, Antigravity and Copilot refuse every
  rule, each with its reason); `--setting-sources ""`, auto-memory off,
  Claude Code's messaging socket off; each turn's init compared with what
  was approved; a refusal has a fixed code (`audit.APP_REFUSALS`).
- **Skills**: a manifest's named skills reach the agent, its own, installed
  and built-in ones, copied from the approved bytes and checked before each
  turn, and nothing else loads (the person, 2026-12-20).
- **Crew**: application agents sit in a sidebar of the Crew map; a link into
  one carries ask and delegate only, none goes out; teams (`crewTeams`)
  are drawn as one outline. A called session is fresh, its reply cut to
  the manifest's cap and marked as information; a turn that does not finish
  hands on a fixed sentence, never a half answer.
- **The popup**: application agents' chips, and Talk on every chip.
- **Fixed on the way**: an application agent's chat is never moved to a
  terminal (`no-terminal`); a settings reload is no longer counted as a
  stop; a turn killed from outside ends in an error, not a quiet `done`.
- **The bench**: R1's thirty tasks, and the three examples against R1's
  specialists (`bench/FINDINGS.md` §65, §66). The check's bench sandbox
  step now also runs the init question across the sandbox's own pid
  namespace (`bench/app-agents/test_route_init_sandbox.py`); each says why
  when it cannot run, and a crash or a skipped test is a FAIL. `measure.py`
  and `run.py --rescore` read logs as the rest of the bench reads anything
  under its scratch folder.
- **The check names a Claude Code update**: a line compares `claude --version`
  with the version the guard was recorded on (`ClaudeCode.APP_RECORDED_CLI`)
  and fails naming both and what to re-check (`permission_hook.grep_globs`,
  `TRANSCRIPT_NAMES`, the recorded init turn); without claude it says not
  run. The bench now credits a diagram file the application agent wrote
  when main's answer relays its path (the person, 2026-12-21); X3's
  visualizer hand-off rescored from 1/10 to 7/10 with no model turn
  (`bench/FINDINGS.md` §66, with its known limits).
- **Docs**: the recipe (skills, the X runs' findings, every refusal code),
  `fields-and-backends.md` (the support tables as built), README,
  SECURITY.md (what the guard does and does not stop), the codebase map,
  and `docs/app-agents-hand-test.md`.

Not verified, and in the hand test: approving and talking to an
application agent live, by wake phrase, Talk or typing; a both-names card
answered by a person; making a team by mouse drag; a delegate to the
visualizer; a real turn where a tool is allowed after the init is
checked. A real tool refused before it was checked only by the tests (the
hand test's step 22 is an optional try at a narrow window).

## Popup tidy (2026-12-12)

From using the multi-agent build, and the mock-ups of 2026-12-12.

- **Popup.** The picked agent's chats and the settings (on Overview) are
  two icons by the service switch, replacing the gear, the chat icon and the Chats / All
  settings footer. Open mic is an icon beside Mute, with the minutes left
  on a badge. STOP is a small "Stop all" in the agents' header. Each busy
  chip has its own stop; once only background work is left it asks first
  and runs `agentvoice stop-agent ID --background`. Chips go four to a row
  and split evenly past that.
- **Settings.** Open chat goes to the Chats page filtered to that agent;
  Agent details loses its Chats tab. The Collaboration list moves to the
  Crew map.
- **Docs.** The README's table and hero picture (now `hero-popup.png`),
  the codebase map and the hand test describe the new popup.

Not verified: the background stop against a real Claude process with
background work running.

## Multi-agent M8 · Wrap-up (2026-12-11)

The last milestone of the multi-agent plan: what a person reads and what an
agent is told now match what M0 to M12 built. No behaviour changed.

- **The Agent Voice skill** (`agentvoice_skill.py`) now explains the cards,
  every way the floor moves (`mic_floor.HOWS`, a pass and Continue
  included), that a name on its own inside an open window moves nothing,
  stopping one agent (by voice, its card, and `agentvoice stop-agent ID`
  among the commands to suggest, with where the id is), and talking over a
  reply with a crew: with open mic off, or the floor's holder busy, unnamed
  words go to the agent talked over and replace its turn. M3 and M9 had
  already brought in the floor and "work keeps running". The new settings
  come in from the manifest and pages as before. The skill is cut to fit
  20,000 characters by shortening the settings' notes (90, 60, 40, then 20
  characters). Measured with plain-word wake phrases: one, three or five
  agents still fit at 40, as before M8 (one agent with a 40-character
  label 19,659; five such agents 19,935). Nine agents fit at 40 only with
  labels of 16 characters or less (with the suite's three-word phrase);
  with 20-character labels they need 20 (20,031 at 40), and the suite's
  worst case, nine agents with 40-character labels, is 20,211 at 40 and
  builds at 20 (18,735). Before M8 every one of
  these fitted at 40 (that worst case 19,601).
- **The tour's stops 6 and 7** call the readout a card, say that each agent
  gets one with its own Stop, and say what "Has the floor" means. They
  already lit the floor's card (M2).
- **README**: the cards and what their marks mean, stopping one agent, the
  floor, a name inside a window, talking over one agent of several, the task
  bounds. New pictures, made with `bench/preview/preview.sh` on Tokyo Night
  from synthetic data: the hero (the popup now says who has the floor and
  offers Open chat), the readout as cards (fixture
  `cards-contract-example`), the Conversation page with open mic on, and
  Chats (the agents' colours changed in M2). They have new file names, except
  the hero, because CLAUDE.md names `hero.png`. Every one, and the
  mock-up frames, was rendered from a scratch copy of the worktree in which
  `bench/preview/targets/Backdrop.qml` was moved from layer `Top` to
  `Overlay`, so no live notification shows through; the tracked file is
  unchanged.
- **`docs/CODEBASE.md`**: the redesign in section 1, both sockets, and a
  list in section 12 of the eighteen gaps the milestones' reviews left,
  each checked against the code, and two more from M8's review
  (`agentvoice stop-agent` is not asked about by the hook; the preview's
  backdrop lets notifications through), with M10's open questions. One was a docstring alone and is fixed:
  `Daemon._capture_opens` said a card's Stop is read after a capture, when
  it is read during one. The behaviour that docstring hid stays on the list.
- **`bench/FINDINGS.md` §64**: M10's four recordings, and what the redesign
  rests on that nobody has measured.
- **`docs/multi-agent-hand-test.md`**: the deploy steps and the hand test,
  24 steps, for the person, each that changes a link, a level or a
  setting saying how to put it back. Nothing has been deployed.
- Settings: `bench/key-inventory.py` against the list taken before M1 shows
  exactly `hudLayout`, `workTimeoutS` and `mainWorkTimeoutS` added, each
  with one page and one control. `nameSpotInWindow` was never added (M7b
  shipped none), and `talkOverOther` exists nowhere.

## Multi-agent M7b · Names inside a window (2026-12-11)

From the multi-agent plan (F7, M7) and review finding 10, with the
person's decisions of 2026-12-11. Inside an open-mic or follow-up window a
name is found only in what Whisper wrote, and Whisper wrote "Soar",
"Azul", "Fido" and "Juneau" often enough that a sentence for one agent went
to whoever held the floor.

- **Inside a window, Whisper is told the agents' names.** With more than
  one agent, an open-mic or follow-up window's transcription starts its
  prompt with every configured agent's name ("Theo, Sora, Hazel, Juno,
  Sage."), ahead of your vocabulary, the way the wake word's second check
  has always prompted. A wake word's capture, push-to-talk and talking over
  a reply are unchanged, and so is a single agent, with or without the
  Guide running. Only agents the wake engine can hear are named. It is always on; there
  is no setting. A name added, removed or renamed is in the next window
  with no restart and nothing reloaded. Who a sentence goes to is decided
  exactly as before: a name at the start wins, and a name heard and not
  confirmed sends nothing.
- **What that costs: a word that sounds like a name can become one.** Told
  the names, Whisper also writes them for things that only sound like
  them. On synthetic speech, "Sorta." came out as "Sora." in 75 of 96
  window clips and "Sort of." in 18 of 96; "Hey, so what now?" as "Hazel,
  what now?" in 3 of 96; "Say." as "Sage.", "Though." and "See you." as
  "Theo.", "You know." as "Juno." a few times each: 117 of 1,152
  sound-alike clips in all, against 0 of the same clips without the names.
  Ordinary sentences with no name-like word (the 144-clip set) were routed
  to nobody, with or without the names.
- **So a name on its own inside a window moves nothing.** 100 of those 117
  were a bare name ("Sora."), which until now moved the floor to that
  agent, or opened its window with open mic off. Inside an open-mic or
  follow-up window it now moves no floor, opens no window and sends
  nothing; the readout says "heard Sora — say what it's for" for a few
  seconds, gone at a lock. A name said as the wake word, with push-to-talk
  or over a reply works as before, and so does a window whose prompt had
  no names: with one agent and the Guide's tour running, a bare "Theo."
  is handled as it was, with no notice (the tour keeps the open mic, as
  it always has). **What remains:** a name with words
  after it still goes to that agent, as it must for "Sora, check the
  build": "Sort of, yeah." written "Sora, yeah." sends "yeah" to Sora.
  That was 17 of the 1,152 sound-alike clips.
- **A name measured to be misheard even so says so.** Juno still failed
  (bench/FINDINGS.md §63): its agent's card on the Agents page and the
  Overview say its name is often misheard inside an open window, so what
  follows goes to whoever has the floor, and to say it as a wake word with
  no window open or pick another name. The agent still works: it answers
  its wake word and anything typed to it. An agent the wake engine cannot
  hear is not flagged: its name is in no prompt, and its card already says
  why it cannot be woken.
- Measured on synthetic speech only (eight Piper voices, base.en); nobody's
  own voice yet. The numbers, before and after, are in §63.

## Multi-agent M9 · Work keeps running (2026-12-10)

From the multi-agent plan (F23-F26, D11-D13, M9) and review findings 7
and 8. An agent's work is no longer stopped because you talked to it about
something else, or started a dictation in another program.

- **Naming an agent that is working on a task for another agent does not
  stop the task.** "Hazel, what time is it" while Hazel is drafting
  something Theo gave her: the task carries on, her card says "Next: after
  Theo's task", and she answers once the task has finished. One request
  waits per agent; a second replaces the first. Her own conversation turn
  is still replaced by a new request, as before, and so is the turn of a
  conversation you passed to her: only a delegated task is waited behind.
  A waiting request is dropped, never started, by a lock (one heard before
  a lock never starts after the unlock, even if it was filed as the lock
  landed), "full stop", the stop key, "Hazel, stop" (or her Stop), a mute
  still on when the task ends, or the agent being removed or switched off.
  If her task is cancelled some other way (the Collaboration list, a crew
  link removed, a quarantine), the readout says "Hazel's request was
  dropped — its task was cancelled" for a few seconds. "Hazel, stop" and
  then "Hazel, ..." straight after is a new request, sent once she has
  stopped, even while her task is still winding down as you speak. A
  microphone lent to another program when the task ends does not drop
  it: it waits, with its mark, until the microphone is back, for up to ten
  minutes ("Hazel's request was dropped — the microphone was in use too
  long" after that). A mute still on when the task ends drops it, lent or
  not. Its timings in the Overview count
  from when it started, not from when it was asked. It is kept in memory
  only: never on a command line, in the state file or in the journal.
- **A microphone lent to another program stops the voice, not the work.**
  Starting a dictation or a call used to stop an agent mid-answer, and one
  that was still thinking was stopped by its own first sentence. Now it
  goes on; what it would have said waits, its card says "Result waiting",
  and it is said once, in order, when the other program stops recording.
  A sentence cut off by the dictation is said again whole, and so is one
  cut off by the microphone being lent again while it is being said: it
  goes back to waiting, with everything after it; a line that played to
  its end is never said again. The stop key, or an agent's own Stop,
  pressed while held words are being said cuts the line at once and drops
  the rest (the key: all of it; a Stop: that agent's). A stop given while
  the microphone is lent is still a stop.
- **A lock is unchanged,** except that it also drops what an ordinary
  turn was holding for a lent microphone, so the unlock says nothing that
  was waiting before it. It still stops every turn under way, holds
  nothing of an ordinary turn, and spares only a delegated task and
  background work, whose held reply is said after the unlock as before.
  A conversation passed to an agent is a conversation when you name that
  agent (a new request replaces its turn) and a task for the lock (its
  turn runs on behind it and its held reply is said after the unlock), as
  every bound task's is; whether that should change is an open question.
- **"NAME, stop" stops that agent and the tasks it gave out that have not
  started.** Tasks of its already running on other agents carry on; each
  has its own Stop, and "full stop" and the stop key still stop everything.
- **Departures from the plan's text.** An agent counts as rebuilt for a
  waiting request when it is replaced or removed; a level changed while the
  request waited is applied when it starts (it runs on the new level),
  rather than dropping it. The "Result waiting" mark is drawn from the
  words still waiting to be said and goes when they are said or dropped;
  it does not clear when the card is opened or the agent is named.
- No setting was added, removed or renamed.

## Multi-agent M6 · Talking over a reply cuts the voice, never the work (2026-12-08)

From the multi-agent plan (F13, F24, D7, M6) and review findings 2 and 13.
With extra agents, talking over a reply (a headset, or a room that passed
`agentvoice calibrate` with "On speakers too" on) used to cancel the
speaking agent's whole turn and hand what you said to it, whoever it was
for. Now:

- **Its voice stops, its work does not.** The agent you talked over keeps
  working; the rest of its answer appears on its card marked "voice cut:
  text only", and nothing more of that turn is said aloud. Its turn ends
  only if you ask it something new ("Theo, never mind, do X") or say stop.
  When its turn ends the card lingers and fades like any finished reply,
  still saying "voice cut", and then goes; the mark never keeps a card on
  screen by itself, and is never on a card with no reply, nor on an earlier
  exchange when a line said in that agent's voice afterwards is talked
  over. It goes at once at a lock, at your next request to that
  agent, or when the readout clears it.
- **Your words go to one agent**: the one you name, or with no name the
  one with the floor (the outline), not the one that was talking. If the
  agent with the floor is busy with a turn of its own, unnamed words go to
  the one you talked over, as with open mic off, and the floor stays put.
  A cough goes nowhere and cuts nothing else.
- **The agents' own words heard back are dropped, and nothing else is.**
  What you said is compared with what actually came out of the speaker --
  the part of a cut sentence that played, measured in characters to the
  end of the word under way, not the rest -- and "stop" and "full stop" are
  taken before that comparison, so a reply that said "I can stop the
  build" cannot turn your "stop" into an echo. A word or two ("Hazel",
  "yes") counts as an echo only when it is exactly the last thing the
  speaker said. A name the agents just said still does not move the open
  mic's floor: "Hazel, check the docs" said over "Ask Hazel about it" goes
  to Hazel, and the floor stays where it was. "Hazel" alone there does
  nothing, and the readout says so: "heard Hazel — say what it's for".
- **A lock or a lent microphone ends a talk-over still waiting** to become
  a capture: nothing recorded before the lock is heard after the unlock. A
  mute ends it too, and keeps the card's mark.
- **A disclosure talked over is not heard** (M12): "Passing this chat to
  Sora" cut off passes nothing, and says so on the card; one the agent
  makes after its voice was cut is not said at all, and is refused too.
- **The readout does not say "speaking"** for an agent talked over: the
  sentences it shows and does not say publish "thinking".
- **The Conversation page says whether it works now** ("On while your
  headset is the output", "Off through these speakers", ...) and has a
  **Check microphone** button that runs the check. A pass switches nothing
  on, so the check now says where the switch is, and so does the page. The
  overlay closes once the check's terminal has started; if it could not
  start, the page says so at once instead of closing on nothing, and a
  second click while the check is still open says that it is.
- `./bin/agentvoice-check` now also fails on a QML property declared twice
  (qmllint's `duplicated-name` and `duplicate-property-binding`): one
  reached review in this milestone, and it would have stopped the settings
  overlay from loading at all.
- No setting was added, removed or renamed. With one agent nothing changed.

## Multi-agent M5 · Card controls (2026-12-08)

From the multi-agent plan (M5, finding 12). Each agent can be stopped on
its own, its chat opened and its waiting request opened, by pointer on its
card and by keyboard in the popup.

- **`agentvoice stop-agent AGENT_ID`** stops one agent, as a spoken "Sora,
  stop" does: its turn and every task it started, nobody else. The id is
  checked whole in the CLI and again in the daemon, and an id with no agent
  behind it is ignored. Both reach one function, `Daemon.stop_agent`.
- **On each card:** Stop while that agent is busy; a click that opens that
  agent's chats (Agent details → Chats; the Guide gets the Chats page); and
  "Needs your approval · Review ›", which opens that card's own request by
  its id. With no id the overlay shows the newest request, which with two
  agents waiting is somebody else's.
- **In the popup:** under the agent chips, for the chip the cursor is on,
  "Stop NAME", "Open chat" and "Review request", in the cursor right after
  that chip: arrows to the chip, Down, Enter. "Stop NAME" is offered with a
  crew only: with one agent its turn runs where `stop-agent` cannot reach
  it, and the big STOP is the stop. The cursor now stays on the
  control it was on when one appears or goes above it.
- **Stop cuts an announcement.** An agent saying a background-finished
  line (M27) is drawn speaking with Stop; Stop cuts the line and leaves its
  agent's process alone, as the global stop does.
- **With a crew the popup's big STOP says "STOP all"**: it stops every busy
  agent, and sits above the new one-agent "Stop NAME".
- **Nothing answers a request** from the readout or the popup; they open
  the overlay, whose allows stay pointer-only.
- **Talking over a reply:** a speaking card suggests saying its name only
  when the state file's `talk_over.available` is true (M6 publishes it);
  until then, and with it off, the card offers Stop.

## Multi-agent M4b · A pass moves the floor (2026-12-08)

From the multi-agent plan (F18, M4b, review finding 9). Until now a pass
switched off the source's follow-up window and left the open mic with the
source, so after "pass this to Sora" the next unnamed sentence still went
to Theo.

- **A pass that has really started moves the mic floor to its target**,
  whoever started it: voice, the Send sheet, `agentvoice pass` or an agent.
  One point in `collab.Runtime.start()` (`_pass_floor`), after `dispatch()`
  returned true and after the cancelled-while-starting check, for a task
  still active (or already completed: a turn can finish on its own thread
  first). Not where the task goes active, which is before the rollback
  points: a refused, cancelled, rolled-back, failed or still-queued pass
  moves nothing and the person's holder keeps the floor.
- **An old pass never undoes a newer choice.** `Task.floor_gen` records the
  floor's generation when the pass is asked for (`pass_conversation()` for
  voice, the sheet and the CLI; `_act()` for an agent), and the move is
  `Daemon.address_floor(target, "pass", expect=floor_gen)`, which does
  nothing if anything moved the floor since. The Guide's pin holds; with
  open mic off nothing moves, as before; and nothing moves while the
  daemon may not speak (a lock or a lent microphone landing as the pass
  starts), so no last holder is left behind a lock either.
- **Marks** (`card_marks()`): `passing` on the source while the pass waits
  for a busy target, meaning exactly what holds it back in `Board.due`
  (the outline stays on the source); `passed` on the
  target and `handed` on the source once its turn has started, while it
  runs and for six seconds after it completed, whether or not the floor
  moved with it. Built from the board alone, no words.
- `test_mic_floor`'s list of floor movers names `Runtime._pass_floor` as
  collab's one caller of `address_floor`.

## Fix · A stop in the first instant of a question is not lost (2026-12-08)

Not a milestone. "Sora, stop" while Sora's side turn for a question was
just starting reached an adapter that had no CLI process yet: Claude
Code's and Codex's `cancel()` kill a process that exists and leave no
flag, so the CLI then started and ran its whole turn (up to
`QUESTION_TIMEOUT_S`) after the person said stop. The answer was thrown
away ("The question was stopped."), so nothing wrong was delivered, but
the work ran. M4a closed the part of the window before `send()` was
called; a stop between that check and the CLI starting inside `send()`
was still lost.

- **A watcher thread in place of the deadline timer** (`Runtime._ask`,
  `ASK_WATCH_TICK_S` 0.1): every tick while the side turn is under way, a
  question no longer active is cancelled again, so the first tick after
  the CLI exists kills it. At the deadline it marks the answer late and
  cancels, as the timer did, and keeps cancelling until the turn ends.
  The turn's `finally` ends it and joins it (daemonised besides), so no
  watcher outlives its question.
- **Unchanged:** who may stop a question, what the asker is told, the
  per-chunk check, the late check after registering, M4a's check before
  `send()`, the deadline's wording and the audit.
- Tests: a side adapter that ignores a cancel arriving before its process
  exists, stopped inside `send()` at that moment, ends within a second
  (five with the re-cancel removed); the deadline ends a turn that will
  not answer near the deadline, not at the adapter's ceiling; no watcher
  thread survives an answered, stopped or late question.

## Multi-agent M3 · One mic floor (2026-12-08)

From the multi-agent plan (F5 to F10, D3, D4, D5, D8, D10, finding 11).
With open mic on, every way of addressing an agent moves the floor to it,
and speech with no name goes to the floor and nowhere else.

- **The wake engine moves the floor** (F6). "Sora, ..." heard by the wake
  engine while Theo holds the open mic used to give Sora one turn and send
  the next unnamed sentence back to Theo. A name at the start of what was
  said, a name alone ("Sora."; F9, it used to be dropped) and push-to-talk
  with a name move it too. A reply, an announcement, a delegated result and
  a typed message never do (D5).
- **One utterance, one recipient** (`mic_floor.recipient`, M7's rules): a
  name in the transcript beats a wake hit for someone else, and a wake
  "both must agree" held and did not confirm sends nothing at all, with
  the HUD's "NAME: heard, not confirmed", rather than the rest of the
  sentence going to whoever held the floor.
- **After a reply, the holder's window** (D3): with open mic on, an agent
  that does not hold the floor opens no follow-up window of its own.
  Push-to-talk with no name goes to the holder.
- **The switches** (finding 11): `agentvoice open-mic on` with no agent now
  reaches the daemon with no agent, and opens it for whoever had the floor
  last while it was on, else the agent last spoken to, else the main
  agent. The popup's
  switch and the Conversation page's button both send no agent, so both
  used to open it for the main agent whatever you had been doing.
  `open-mic on main` is the main agent.
- **A lock really closes it.** The run loop asked whether to close the open
  mic only past the listening gate, which a locked frame never reaches, so
  the open mic survived a lock and was back on at the unlock. It now ends
  when the lock or the lent microphone is seen, and says which ("the
  screen locked").
- **A holder that may no longer hold it closes it** (D4): deleted, switched
  off, handed to a terminal or quarantined, checked every two seconds and
  before push-to-talk would start its agent, which could otherwise have
  run a deleted agent's old adapter.
- The HUD card of an agent just woken says "Wake phrase detected" (the
  `woken` mark); the floor says `talk` while push-to-talk is held.
- Wording: the Conversation page's open-mic paragraph, `openMicAuto`'s
  hint and description, the popup's open-mic row ("Sora has the floor") and
  the generated Agent Voice skill say the new rule. No setting was added,
  removed or renamed.

## Multi-agent M11 · The task cap follows the Crew map (2026-12-08)

From the multi-agent plan (F28, D14, M11) and review finding 14. The
two-open-tasks cap, which stopped a manager briefing a third agent, is
replaced by bounds that follow the links the person drew:

- **One open task per sender and recipient**, counting delegations; a pass
  is limited separately, one at a time, as before. A second delegation to
  an agent while the first is open is refused: "Hazel already has a task from
  you; wait for it or cancel it." Stricter than before in one respect: one
  sender can no longer queue two tasks for the same agent.
- **As many open tasks per sender as it has `delegate` links**, in the crew
  read for that call, never more than eight (`OPEN_DELEGATIONS_CEILING`).
  A task still open to an agent whose link went counts until the sweep
  takes it.
- **An agent's delegation or pass is refused while three tasks are
  pending for its recipient** (`QUEUED_PER_AGENT_MAX`), whoever they are
  from; one runs at a time, as before (`Board.due`). The refusal names the
  recipient ("Hazel already has 3 tasks waiting; try again once one has
  started, or give it to someone else.") and is audited as `queue-full`.
  Pending is what the board says, which is stricter than "waiting behind
  another task": a task admitted to an idle recipient stays pending through
  its three-second cancel window (announce level, or an endpoint), and for
  the caller's whole turn when it waits on `wait_for` -- every agent pass,
  and a delegation asked before the caller's chat exists. So three
  first-turn delegations to an idle Hazel can make a fourth sender hear
  that Hazel has three tasks waiting while Hazel is idle. Never looser.
- Every count is taken from the board inside `_guard`, so its second run,
  under `_admit` with the task going onto the board, decides: two calls
  cannot both see room. `list_agents`' header states the rule.
- **Unchanged:** six acting calls a minute (`RATE_PER_MIN`), three hops and
  no cycles (`DEPTH_MAX`), every link check and every level. A pass the
  person starts (sheet, CLI, voice) does not go through `_guard`: it is
  never refused by these bounds, though it counts against the next agent's.

## Multi-agent M4a · Marks for ask, delegate and message (2026-12-08)

From the multi-agent plan (D6, D9, D15 and M4a). The daemon fills the
marks M1's cards and M2's drawing were built for.

- **`collab.Runtime.card_marks()`**: `task` on a delegated task's target
  (the sender's name, no words: the card shows the target's own progress
  and no transcript), `queued` with its place on the sender of a waiting
  delegation, `asked` on an agent with a question open or answered in the
  last six seconds (its target gets no card), and `message` on its
  recipient. **An approval mark** per agent with a card waiting on the
  daemon's desk (read only, `Desk.pending()`): the oldest card's id and the
  count. A card going up redraws at once (`on_up`), and one coming down at
  the next poll.
- **A message's words are on the recipient's card**: the one text a mark
  carries, its newest 600 characters, under the daemon's own name for the
  sender, never spoken. Judged against the crew links read fresh at every
  compose, and taken back *with a payload of its own* when the sweep finds
  its link deleted, either side quarantined or the settings unreadable,
  and when its recipient reads it. Emptied whenever the readout is
  cleared (a lock, a switch, the ten-minute expiry), so nothing comes back
  after an unlock; a message left while locked is never drawn. The expiry
  only fires when the readout has words on it, so a message left on a
  blank readout stays until it is read, taken back, a lock or a switch,
  judged against fresh settings at every compose meanwhile. Still delivered, with its
  checks, at the recipient's next turn.
- **"This session" keeps a receipt**, "Theo left Sora a message" with the
  time, never the body (`History.receipt`, which takes no text). It is
  drawn as one dim crew line (`ExchangeItem.note`), not a bubble from the
  sender; it is not counted as an exchange (`Settings.historyExchanges`),
  does not end the "reply appears here" line, and the send sheet does not
  offer it as the last exchange.
- The sweep takes a withdrawn message off the cards, and publishes, even
  when something before it in the sweep raises.
- `collab.py`'s docstring says where the no-text rule is bent, for the
  message alone.
- **A stop just before a question is sent sends nothing.** `_ask` checks
  the task once more before the side turn's send: an adapter's send clears
  its own stop first, so a stop landing while the origin was written and
  the cards redrawn was lost and the question answered anyway. Found as a
  flake in `TestAsk::test_a_stop_ends_the_side_turn` (1 in 10 runs before
  M4a, 2 in 8 with M4a's longer redraw; 0 in 12 with the check).
- **Tests** drive the real crew call, sweep and `_compose` and read the
  state file: five withdrawals with the message on screen, each publishing
  by itself; compose-time judging with the sweep held off; the receipt with
  and without a revoke; one sentinel request and brief through a
  delegation, a queued delegation, an ask and a pass with no payload
  holding either; shown, locked, unlocked; two agents' approvals on a real
  desk; an ask at level "ask" carrying the approval mark.

## Multi-agent M10 · Quiet is not hung (2026-12-08)

From the multi-agent plan (F27, M10) and finding 6 of its review. Recorded
first (`tests/fixtures/quiet/`): a Codex `sleep 150` is one open item and
150 s of nothing; Codex's image call writes nothing at all to its stream;
Claude Code heartbeats every 30 s while a foreground command runs.

- **Two limits.** "Stop a turn after" (30–600 s) as before, and "While a
  step is unfinished" (`workTimeoutS` / `mainWorkTimeoutS`, 120–3600,
  default 900) on Agent details → Advanced for Claude Code and Codex. While
  something the turn started is in flight the longer of the two applies, so
  an agent at 600 with the new one at 120 keeps 600, and the page says so.
- **In flight** is a tool the adapter saw start and not finish (for Codex
  any item started and not completed), a crew call waiting for its answer
  (the existing keepalive), and a delegated task from its first line. Never
  a child process or CPU time. Every case ends at a number of seconds.
- **The card says "Quiet for N min"** after a minute of silence with
  something in flight: elapsed silence, no claim that it is working.
- **A stopped turn says which limit, and only what is known**: "said
  nothing for 90 seconds"; "was quiet for 15 minutes with something it
  started unfinished" when a step was open; "was quiet for 15 minutes on a
  task" for a delegated task stopped with nothing seen in flight.
- **Codex plans** (review round 1, recorded): asked to keep a plan,
  `codex exec` said its plan tool was unavailable and wrote no `todo_list`
  item; every item was started and completed together, so nothing stayed
  in flight. Rule 3b is unchanged; were a later Codex to hold a todo_list
  open all turn, a hang there would be stopped at the working limit
  (bounded, tested), not at the idle one.
- **A deleted chat stays deleted after a long turn.** Its id was forgotten
  an hour after a later delete, on the grounds that no turn outlasts the
  600 s hung-turn limit; that limit bounds silence, never a turn, and now
  one silence may be an hour. A turn into it that began before it was
  deleted and ended after the id was forgotten made a new chat of its last
  exchange. The forgotten time is now kept as `deleted_before`, and such a
  turn is not saved.
- Not covered: a Codex image call in an ordinary conversation turn. Nothing
  in the stream says it is running, so it keeps the idle limit; raise
  "Stop a turn after" for an agent that makes images while you wait.
- **Checked by hand:** only Agent details → Advanced at 600/120, in the
  offscreen preview (it says the 600 s limit applies). **Not checked by
  hand:** a live Codex agent's card showing "Quiet for 2 min" while it
  makes an image; `sleep 150` (python3 `time.sleep(150)` for Claude Code,
  whose CLI refuses a bare long sleep) through the running daemon; a CLI
  stopped with `kill -STOP` mid-turn, stopped at the idle limit and said
  aloud. Those were replayed from recordings on a fake clock only.

## Multi-agent M12 · Required speech says whether it was heard (2026-12-08)

From Sage's review, finding 1. A pass's or a delegation's spoken
disclosure is a condition, and whether it was said to the end used to be
inferred from the daemon's flags after the line returned. That held only
while every way of cutting a line also set the interrupt; M6 and M9 would
not have.

- **`Speaker.say()`** records `last_outcome`: `completed`, `stopped` or
  `nothing`. Its return value (seconds) is unchanged.
- **`Daemon.speak()`** returns `said`, `cut` or `unsaid`; callers that
  ignored it still do.
- **`Daemon._say_for()`** is true only for `said`, with the old checks
  kept on top. A delegation at `announce`, an endpoint pass at any level
  and a voice pass whose line is cut half-way are refused (`unheard`) and
  nothing is shared or dispatched, even with the interrupt clear.
- No collaboration logic changed; `collab.py`'s comments say what "to the
  end" now rests on. Nothing on screen changes.

## Multi-agent M2 · The readout as a stack of cards (2026-12-08)

From the multi-agent plan (section 5, D1, D2 and M2). Built and checked
against the M0 fixtures; M1, beside it, is what writes `cards`.

- **One card per agent** (`ui/HudCard.qml`): its glyph and name in its own
  colour, "Has the floor" beside the state word, a line per mark in fixed
  words (a message's own text quoted under it), and its newest words in two
  lines with more ▾. A new agent joins the bottom and nothing changes place;
  a card that leaves the list lingers and fades on its own, a mark never
  does: every payload replaces every card's marks, hovered and unfolded ones
  included. Past the window's height the oldest idle cards fold into "+N
  more". The open-mic floor row sits on top while open mic is on.
- **The gaps pass clicks through.** The readout stays one layer-shell
  window, its input mask the cards and nothing between them (D1, proved
  under a nested compositor before any of this was built).
- **`hudLayout`** (Cards / Single, Other → On-screen readout): Single, a
  lone agent, or a state file with no `cards` keeps the one readout as it
  was, with the tour's names on it. A second card with no crew entry (the
  Guide's, id `guide`) still brings the column, labelled from the card.
- **`ui/AgentTint.js`**: an agent's colour, moved out of `Settings.qml` so a
  chat bubble and its card cannot drift apart. Now seven hue steps rather
  than five, and readable: the lightness moves away from the surface it is
  drawn on until it reaches 4.5:1 (flexoki-light's fourth and fifth steps
  had measured 2.8:1 and 2.9:1). Chat colours change with it.
- **A dead daemon's cards go with it**: an unreadable or unparseable state
  file, or the service going off, drops every card at once, so none comes
  back when the service does.
- **The fold keeps asking cards out**: a card with an approval or a result
  folds only when nothing else can, and then "+N more · needs your
  approval" (or "· result waiting") says so first.
- **Tests**: the consumer half of M0's vocabulary test (the card draws
  exactly the contract's states and kinds); every Text PlainText; no
  property keeps a mark's text; a leaving card loses its marks first; rows
  keyed and never moved; the lock empties every card at once; `hudLayout`
  in all three places, falling back to cards; the mask; the Guide's card;
  every hue step at 4.5:1 on all 24 shipped themes (the rule reproduced in
  the standard library, the JavaScript run in node and held equal to it);
  the cards forgotten with the daemon; the fold order and its words; the
  tour's fallback when every row lingers; no empty body line; a cut judged
  by length.
- **Checked by pointer, in a nested compositor**: a headless sway and a
  virtual pointer clicking `Hud.qml`'s own column (`hudcards --arg
  geometry`): presses on cards reached the readout, presses in the gaps
  reached the window underneath, and with the mask line removed the gaps
  swallowed them. The fold drawn and checked on a 720-pixel-high output
  (`--arg fold`).
- **Not verified**: a click in a gap on the live Hyprland; the live daemon's
  own cards (M1's) on screen; anything a microphone or a person's eyes on
  a real turn would show.

## Multi-agent M1 · The daemon writes a card per agent (2026-12-08)

From the multi-agent plan (section 5 and M1). The state file gains `cards`
and `floor`; every old field is published as before, so nothing on screen
changes until M2 draws them.

- **`daemon/hud_cards.py`**, pure: one card per agent with a reason to be
  on screen (busy, heard, a window open for it, holding the floor, a reply
  waiting, a mark), in the order the cards arrived, with the card states
  and caps of the contract. A delegated task shows as `working` with a
  `task` mark and `for`, and no transcript; so does a turn that has
  started a tool.
- **`floor`** from today's open mic and capture: the open-mic holder, or
  with open mic off the capture or follow-up window that is open, and
  nobody between windows. Who holds it is unchanged (that is M3).
- **"Reply waiting".** A sentence ready while another agent holds the
  speaking turn puts that agent's card at `waiting` the moment it starts
  waiting, published outside the microphone's lock.
- **Words cleared stay cleared, on every card.** One verdict,
  `Daemon._is_stale`, for the single line and the cards: after a lock (or
  ten idle minutes, or a switch) no card shows the words from before it,
  whatever brings the card back. The single line now applies it to a busy
  agent too, which closes a gap where a task that ran through a lock could
  bring its old words back once another agent had spoken.
- **A locked payload is an allow-list** (`hud_cards.strip_for_lock`):
  `muted` and `live` as ids and states. `cards`, `floor`, the last turn's
  timings and the level meter are gone from it with the words; a key added
  later is off the lock screen until it is let in.
- A turn's card leaves when the turn ends, not at the next unrelated
  publish; opening, moving and closing the open mic republish at once.
- Not yet: push-to-talk's window is published as `capture`; the
  contract's `talk` window is M3's (`hud_cards.Mic.kind` is ready for it).
  `talk_over` is M6's.
- **The single-agent state file is held against a recording made before
  M1** (`tests/test_before_m1.py`, `tests/fixtures/readout/
  before-m1-single.json`, recorded at 618afdf): one fixed script replayed,
  every old field the same, except the locked payload's timings and window.
- Measured in `bench/FINDINGS.md` §62 (`bench/card_payload.py`, against
  618afdf): about 1.6 KB more per payload with four agents busy, 0.6 to 0.9
  writes a second without the level meter, 5.1 to 5.5 with it.

## Multi-agent M0 · The HUD card contract, as fixtures (2026-12-08)

From the multi-agent plan (`agent-voice-planning/multi-agent/01-plan.md`,
section 5 and M0). No behaviour changes: nothing in the daemon or the QML
reads these yet.

- **`tests/fixtures/hud/cards-*.json`**, twenty-five state files with the
  new `cards`, `floor` and `talk_over` fields beside the old ones: one per
  mock-up frame (01 to 05, each named for its picture, cards in the order
  they arrived) and the hard cases with no picture (two approvals, a floor
  holder also speaking, markup in a message, a revoked message, the three
  talk-over frames, a follow-up window with open mic off, locked, unlocked
  with nothing new, seven cards, the text caps at their boundary).
  `preview.sh --state` draws any of them.
- **`tests/test_hud_contract.py`** writes the vocabulary down as code: the
  seven card states, the fourteen mark kinds (thirteen since M6 made `cut`
  a field of the card) and the keys each may carry,
  ids matched whole (approval 12 hex, message 16 hex, card id), words only
  in `transcript`, `reply`, `kept` and a message's `text`, 1,200 and 600
  characters at most, no transcript on a card doing a task, no card for an
  ask's target, a floor with open mic off only while a window is open, the
  locked payload's keys an allow-list with no words from any scene in it or
  in the first payload after the unlock, every state, kind and window used
  by some fixture.
  M1 adds the producer half (`hud_cards`), M2 the consumer half
  (`ui/HudCard.qml`).

## W1–W6 · Walkthroughs: the tour and the guide (2026-12-06)

From the walkthrough plan, one commit per milestone on the `walkthroughs`
branch; the commits say what was checked. Its mockups, B1–B13 for the tour
and A1–A7 for the guide, are what the screenshots were compared against.

- **The tour**, eighteen stops in one list (`ui/TourSteps.js`) drawn by one
  mark (`ui/TourMark.qml`): a scrim with the lit controls cut out and still
  live, and a card beside them. Stops 2 to 7 are on the bar, the popup and
  the readout, handed over to the widget and back. Stop 6 waits for a real
  wake, says up front when none can come, and has Skip from the start.
  Stop 8 is a practice permission card that is only a drawing. The tour
  writes no setting; Add one now is the Agents page's own Add an agent.
- **Where it is offered**: setup's Done page (which starts nothing by
  itself), About (with Resume), the Overview until started or dismissed,
  and the spoken "show me around" or "give me the tour".
- **The main agent's default name** is its program's (Claude, Codex,
  Gemini, Copilot, Antigravity) when setup finishes with it unnamed. A
  typed name is never replaced. The wake phrase stays "hey computer": no
  program name passed the wake test fixed before the run (FINDINGS §61).
- **The guide**: a temporary agent on the main program, Claude Code or
  Codex only, holding the open microphone while it walks the tour's stops
  out loud and answers questions. It points with a server of its own
  (`daemon/tour_mcp.py`: targets, show, clear, offer, covered), which the
  daemon judges again: only the guide's own turn, never over a permission
  card or a locked screen, one light a second. It is held to reading by
  refusal, not by asking: the hook denies all but reads, its two skills and
  pointing for the id "guide", Claude gets Read/Glob/Grep/Skill only, Codex
  runs `--sandbox read-only`, and no configured agent may take the id.
  It offers preferences only (`GUIDE_OFFERABLE`), checked again in the
  overlay, written only by Apply. It ends on "that's all", End guide, a
  lock, mute, three quiet minutes or the service stopping, and puts open
  mic back. A summary card lists what it covered. Each program has one
  real recorded guide turn in `tests/fixtures/guide/`.
- **Keyboard and screen readers (W6)**: a keyboard walk of the guide's
  cards (`preview.sh --arg gkeys guide`) found Tab on the summary's tour
  link leaving Done unreachable and the offer card unnamed; both fixed. The
  consent and summary cards now read out every point and the skipped stops,
  and Deny says when the guide has stepped back.
- **Previews**: `preview.sh --screen WxH` draws the settings overlay on a
  screen that size (layer margins in the copy), for a small screen on a big
  monitor. The tour and the guide were checked under `flexoki-light` and
  at 720 high (1080 wide: the monitor here is narrower than 1280).

## After M31 · Voices, the readout and the permission card (2026-11-28)

Not a milestone and with no phase notes of its own: the commits say what
was checked, and `bench/FINDINGS.md` §59 and §60 hold the measurements.

- **A second speech engine, Supertonic 3**, beside Piper on the Voice page:
  five male and five female voices in one 129MB model at 44.1kHz, run by the
  sherpa-onnx already used for the wake word. Added for a second high
  quality male voice, so two agents can be told apart by ear. It renders
  about 2.3x realtime on an i7-1185G7. Numbers and symbols are written as
  words before it sees them, because it misread digits ("line 1716" as "line
  716"). When the model or sherpa-onnx is missing it falls back to a Piper
  voice and says so out loud. Of four engines tried it was the only one that
  kept pace and said every word (FINDINGS §59).
- **Hear a voice before downloading it.** ▶ beside Download plays about ten
  seconds of the voice, recorded from the pinned model and shipped in
  `samples/`: 41 Opus files, 2.7MB between them, the same three sentences in
  each. Once a voice is on the machine, Test reads a minute in the voice
  itself instead. The installer copies `samples/` into the app copy, which
  is where the installed command looks.
- **The readout unfolds.** In the locked size, **more** in its header shows
  the latest question and answer in full, from the start; **less** folds
  them, and it folds by itself when the readout goes.
- **A permission card that fits.** It was a fixed height, so a long command
  with a note pushed the buttons off the bottom. It is now as tall as what
  it says, up to the screen; the command box scrolls first, and the buttons
  wrap on a narrow screen.
- **The card says why "Allow all in this chat" is not offered.** It is
  withheld on purpose for a question asked at every level (the agents'
  orders, the approval cards, a purchase) and when there is no conversation
  to scope it to. At Trusted those are the only cards, so it read as the
  option having gone.
- Fixed: Supertonic failed once Vosk was loaded ("agent error: unknown",
  then "random_device could not be read", or a core dump). libvosk exports
  its own older libstdc++ into the global symbol scope; the system library
  is now opened first, and that is the daemon's only way to import Vosk
  (FINDINGS §60).
- The README was brought up to date with all of the above, and with what
  had gone stale in it: which backends have answered a turn, the test count
  (5,539), the build order, working in a clone and deploying from it, the
  file layout, and **Step aside when another app records**, which it had
  never described.
- Nine more pictures in the README, in `screenshots/`: the Listening,
  Chats, Conversation, Agents, Crew map, Tools & skills and Voice pages, a
  permission card and the readout unfolded. All drawn by
  `bench/preview/preview.sh` from synthetic data.

## M31 · Skills redesign (2026-11-28)

The release blocker M30 found. Both skills screens rebuilt.

- **Agent details → Tools & skills shows one agent.** Its skills are in two
  parts: **From communal**, each with **Exclude** (and **Include again**),
  and **its own skills**, each with a switch. No other agents' lanes.
- **Communal → Skills chooses which skills are communal.** The communal ones
  are at the top, each with **Remove…**; below is every skill any agent has,
  with a search field and a switch. Adding and removing both ask first.
- **A skill every agent already has is communal by itself**, once there are
  at least two agents whose program takes skills and that take Communal.
  Removing one puts it back under each agent's own skills, still on, and
  keeps it out of Communal until it is added back.
- **Communal is a grouping, not a copy.** An agent whose program does not
  have a skill does not get it, and each skill says who that is and why.
  Which skills are communal is the `communalSkills` setting.
- Dragging, **Move to…**, **Undo** and **Give a copy** are gone from the
  pages. `agentvoice skills import`, `move`, `copy`, `undo` and `history`
  are unchanged in a terminal, and `agentvoice skills communal` prints the
  grouping.
- **One line per tool** on Tools & skills: its name with its three buttons
  on the right, and under it only a reason it cannot be used, a change since
  it was turned on, or a warning. The rest folds behind the row's "?".
- The built-in Omarchy and Agent Voice skills stay under Tools, one control
  each, and are not in the skill lists.

## M30 · Release candidate, paused (2026-11-27)

Built nothing. The live checks found the skills screens unusable, so the
release candidate was paused and the fix became M31. It reruns on top of
M31, and the hand-off to Phase 17 waits for that.

## M29 · Consistency audit, keyboard and light theme (2026-11-23)

- **Every page is built the same way.** The Overview, Voice, Other settings
  and About pages, and the wake-word test on Listening, had their groups as a
  capitalised heading over a box; they are titled cards now, like the rest.
  Every slider is the same row as every other setting: the label, "?" and
  "reset" on the left, the number on the right, one line underneath, and a
  slider that does not apply right now dimmed with the reason.
- **Everything works from the keyboard.** Tab reaches every button (29 could
  only be clicked), every switch (none could be reached), the "?" and
  "reset" beside each setting, the Overview's agent cards and links, and the
  folds in a conversation; Space or Enter presses them; Enter on a slider
  lets you type its number. The page scrolls to keep what has the keyboard
  on screen, and each control has an outline while it has it. Every control
  has a name a screen reader can say. One exception, on purpose: Allow on a
  permission card is still pointer-only, so no stray keypress approves
  anything (Deny is reachable).
- Checked in both a dark theme and `flexoki-light`, wide and narrow, on a
  fresh install and with eight agents; no setting was added, moved, renamed
  or removed.

## M28 · Settings search, and first-run setup (2026-11-23)

- **Settings search**: a box at the top of the settings sidebar (Ctrl+F).
  "pause" finds the pause that ends a turn; Enter opens its page, unfolds the
  Advanced section it is folded in, scrolls to it, outlines it and puts the
  keyboard on it. Every setting is in the index, one agent's settings once
  per agent, with the words people look for them by; a setting not shown for
  the current choice (an engine's threshold) still opens its page and says
  why it is not there. A test fails when a setting has no entry, or its
  entry names a page other than the one that changes it.
- **First-run setup**: on a fresh install (no settings, no agent folder, the
  service never started) the settings open on four steps: microphone (level
  and gate), wake word (engine, phrase, and three tries through the wake
  test), your agent (the programs found, a name), done. Each step starts
  from what is set and writes only what is changed in it; Skip changes
  nothing. Never on a configured install, and only once by itself: the
  Overview offers to finish it, and About has **Run setup again**. A marker
  in `~/.local/state/agentvoice/setup.json` remembers it, outside the
  settings; an older build ignores it.
- Fixed: a deep link to Communal's "Who gets it" or "Preview" tab opened
  Rules instead (the summons did not know the two tabs M15 added).

## M27 · Agents speak up when background work finishes (2026-11-23)

- **When background work finishes, the agent that started it says one short
  line and a notification appears**, without waiting for its name: a Claude
  Code agent's own background command or helper (what Claude Code then says
  by itself, at most 300 characters aloud, all of it in the chat marked
  unprompted), and a task any agent gave another to report back on ("The task
  I gave Sora is done, and I have the result.").
- Never over anybody, at most one line per agent every two minutes, five
  minutes to be said or it is not; while locked, muted, lent out or with
  notifications silenced, only the notification, and nothing is said later.
  The notification's words are fixed, never the model's. A stop drops what
  waits. **Speak up when work finishes** on each agent's Voice card, on by
  default.
- **A lock no longer stops an agent's background work**; a turn under way
  still stops.
- Fixed: a warm Claude Code process that finished background work took a
  turn by itself, nothing read it, and the *next* question was answered with
  that turn's text and the real answer came a turn late. Every Claude turn now
  carries `--replay-user-messages` and one thread reads the process's output
  between turns.

## M26 · Other settings, and About (2026-11-23)

- **Display & privacy is now Other settings**: the readout (with the Agents
  panel switch), privacy, the keys and, moved from About, **Maintenance**
  (Repair, add openWakeWord or sherpa-onnx, Remove Agent Voice). Links to the
  old page still open it.
- **Writing what is said to the journal asks first**, saying the journal keeps
  it for weeks. Turning it off is one click.
- **Keys are read live** from `bindings.lua` and checked against what Hyprland
  has loaded, with **Open bindings file**. Read only.
- **About**: both builds (the settings' and the service's) with commit, branch
  and install time, and whether their daemon code differs; **Copy
  diagnostics** (built from allowlists: no transcript, reply, key, URL path or
  folder text, even with logging on); **Check for updates** (only on a click,
  naming the remote it asked); what runs on this machine and what goes out,
  each backend not found / installed / has answered a turn here; a probe for
  Ollama and llama.cpp on loopback; every voice command with the wake
  phrases; this changelog, the license and the README.
- `install.sh` stamps the commit, branch and install time; new CLI verbs
  `agentvoice about`, `agentvoice diagnostics [copy]`, `agentvoice keys`.
- Fixed: "Saved chats are off" pointed to the Display settings; saving chats
  has been on the Chats page since M18.

## M25 · Voice page (2026-11-23)

Each agent's voice and speed with a test button and a link to its card; the
library opens on Downloaded with one search box and one filter, and its
columns line up (bug F). Transcription moved under Advanced.

## M24 · Conversation page (2026-11-23)

Pace presets; follow-ups, open mic (live, with Turn on / off), progress talk
and talking over it as cards; a drawing of one turn from the live timings,
with "N turns today hit the limit. Raise it"; the full command list.

## M23 · Listening as a pipeline, and gate speed (2026-11-23)

The Listening page laid out as the four stages a sound passes through. How
fast the microphone gate follows the room is now two settings (rise and fall).

## M22 · Wake decisions that match the controls (2026-11-23)

Three wake decisions, the third new: the spotter alone, either stage, or both
must agree. A missing second stage holds wakes closed rather than falling back.

## M21 · Stats, and the Overview page (2026-11-23)

Turns, wakes and false wakes, waits and memory on the Overview, from per-day
counts kept 90 days (never text), with a switch and Clear stats.

## M20 · Chat search as an agent tool (2026-11-23)

Agents can search and read saved chats they are allowed to (their own and the
ones shared with them by default), each chat judged before it is even counted.

## M19 · Chat names, summaries and search filters (2026-11-23)

Saved chats get a proper name and a one-line summary from their own agent (a
quiet side turn; a rename by you always wins), and the search gets filters.

## M18 · Chats page (2026-11-22)

Chats in the sidebar: saving and privacy, a grouped list, search, bubbles.

## M17 · Advanced: controls and agent management (2026-11-22)

Extra flags and environment variables per agent, judged at launch (a flag that
would switch the guard off is refused); resume on or off; the hung-turn limit;
duplicate and reset an agent.

## M16 · Agent details Advanced: what is running (2026-11-22)

The exact command line (secrets masked), session, servers given and started,
recent log lines and permission decisions, read only.

## M15 · Communal: who gets it, preview, import, history (2026-11-22)

Opt an agent out of Communal; preview the whole prompt as sent; import rules
and skills; history of every text.

## M14 · The Agent Voice skill (2026-11-22)

A generated skill that explains Agent Voice to its own agents (commands, wake
phrases, settings and where they live). It explains; it changes nothing.

## M13 · Note categories, and moving notes (2026-11-22)

Notes as topics in categories; move, copy and combine them between agents and
Communal, with their history and undo.

## M12 · Skills: move, copy, undo (2026-11-22)

Drag a skill between agents and Communal; crash-safe, with undo and an audit
line.

## M11 · Skills: scan, lanes, assign (2026-11-22)

Every skill on the machine, who gets it, and a switch for each, enforced where
the CLI looks too.

## M10 · Tool detection, and real tool controls (2026-11-22)

MCP servers and command-line tools found on the machine, off until switched
on; Claude Code turns carry `--strict-mcp-config`, so off is off.

## M9 · Crew map, drawn (2026-11-22)

Agents as boxes and links as lines: drag to link, a red zone to quarantine.

## M8 · Crew links and quarantine, enforced, with the table (2026-11-22)

An agent reaches another only along a link you made, judged four times; nobody
is linked on upgrade, with a one-click "link everyone as before".

## M7 · Authenticated answers for approval cards (2026-11-22)

The daemon holds every approval card and takes an allow only from the live
shell's own overlay; anything else denies the card.

## M6 · Agent details: agent tabs, personality and instructions (2026-11-22)

Agent tabs instead of a drop-down; trait chips, hints, starter templates, Try
it, and meters on each box.

## M5 · The Agents page (2026-11-22)

One card per agent, the main one included, with a header strip; the
duplicate tool sections at the bottom are gone (bug E).

## M4 · Commands inside sentences (2026-11-21)

One command table; a command said at the start or end of a sentence counts
(bug A); it says what it did, and "no" right after undoes an open-mic switch.

## M3 · Popup and readout (2026-11-21)

The popup no longer bounces (bug B) and lost its old global permission section
(bug D); the readout gets size, position, text size and a Preview.

## M2 · Daemon bug sweep (2026-11-21)

Open-mic chats keep their earlier turns across a level change (I); the
surprise chime is gone (J); "still listening" clears when open mic ends (K);
a turn cut at the limit says so (C).

## M1 · Shared UI pieces, and the key inventory (2026-11-21)

Building blocks every page shares, and a confirm on every button that destroys
something.

## M0 · Housekeeping, and bug H (2026-11-21)

Working on Agent Voice no longer reloads the whole desktop shell (bug H): a
development clone, a deploy script, and a check that writes nothing.

## Before the redesign: phases 1 to 16, and orders-guard

The wake word, transcription and spoken replies (phases 1 to 3); progress talk
(4); open mic and handing a chat to a terminal (5); OpenAI-compatible
endpoints, desktop tools and the Omarchy skill (6); the editor and browser
tools (7); agents as folders with their own instructions, notes, tools and
skills (8 to 14); collaboration between agents and shared chats (15, 16); and
the orders guard, which asks before an agent writes its own settings.
