# Agent Voice: codebase summary for agents

How the code is laid out and why. Read the section you need, not all of it. The
rules for working here are in `AGENTS.md` and the guides in `docs/dev/`. Written
2026-11-21, and kept up since: a module missing from it fails a test
(`tests/test_dev_docs.py`). Every module in `daemon/` opens with a long docstring
explaining why it exists. Read that docstring before changing the module.
Where a docstring and the code disagree, the code wins. (The `collab.py`
and `crew_mcp.py` docstrings that said crew calls travel as files were
corrected in M8: they use a Unix socket, see 4.4.) Brought in line with the
multi-agent redesign (its M0 to M12, merged into `multi-agent`) on
2026-12-11; the gaps that redesign left are listed in section 12. Brought
up to the Agents page build (2026-12-26): the Agents and Agent details pages
are one, the crew settings are on the Crew map, and a note has readers
(section 6).

---

## 1. What it is

Agent Voice (`duaneoca.agentvoice`, v0.2.0, MIT) is a hands-free voice front
end for whichever AI coding agent is installed on an **Omarchy** (Arch +
Hyprland + Quickshell) desktop. You say a wake phrase, speak a request, and it
sends the transcript to an agent (Claude Code, Codex, Gemini, Antigravity,
Copilot or any OpenAI-compatible endpoint), then reads the reply aloud one
sentence at a time. Everything runs locally except the agent itself.

Up to 8 extra agents can run beside the main one. Each agent has a folder of
its own (role, personality, instructions, skills, notes) and all share a
communal folder. Claude Code and Codex agents can collaborate: ask each
other questions, delegate tasks, pass the conversation, leave messages.

With extra agents (the multi-agent redesign), the readout is a column of
cards, one per agent with a reason to be on screen (`hud_cards.py` writes
`cards` and `floor` into the state file, `ui/HudCard.qml` draws them; the
contract is `tests/test_hud_contract.py` and `tests/fixtures/hud/`). One
**mic floor** (`mic_floor.py`) decides who gets speech with no name. It
moves only by the ways in `mic_floor.HOWS`: the wake engine, a name and a
request at the start of a sentence, a bare name (but not inside a window
whose prompt had the names, M7b), push-to-talk with a name, a pass once its
turn has started (the person's or an agent's, M4b), and Continue on the
Chats page. A reply, an announcement, a delegated result or a typed message
never moves it. Each agent can be stopped alone (`Daemon.stop_agent`,
`agentvoice stop-agent`, its card's Stop). Talking over a reply cuts that
agent's voice and not its work. The words go to the agent named; unnamed,
to the floor's holder while open mic is on and it is free, else to the agent
talked over, as a new request that replaces its turn (`_barged_listener`,
`_talk_over_listener`). A microphone lent to another program stops the
voices and not the work, and naming an agent on a delegated task queues the
request behind the task. A turn is stopped for
silence on one limit, or on a longer one while something it started is in
flight (the adapters' `Watchdog`).

It has two halves:

| Half | Language | Runs as | Lives in |
|---|---|---|---|
| **Daemon** | Python 3 | systemd user service `agentvoice.service` | `daemon/` |
| **Desktop UI** | QML (Quickshell plugin) | loaded by Omarchy's shell | `*.qml`, `pages/`, `ui/` |

They talk through files in `$XDG_RUNTIME_DIR/agentvoice/`, Unix signals and the
`bin/agentvoice` CLI. The UI reaches the daemon over no socket of its own.
There are two sockets: `$RUNDIR/crew/calls.sock`, between the crew MCP
server (run inside an agent's CLI) and the daemon, and
`$RUNDIR/cards/cards.sock`, which holds the permission cards (section 2).

---

## 2. Where things live on disk

| Path | What |
|---|---|
| `~/Projects/agent-voice/` | **The development clone. Work here.** Remotes: `fork` (push), `upstream` (duaneoca, push disabled). |
| `~/.config/omarchy/plugins/duaneoca.agentvoice` | **The live plugin path: a symlink** to the deploy checkout below (since M0). Never written directly. |
| `~/.local/share/agentvoice-plugin/` | **The deploy checkout** the symlink points at, on a detached HEAD. Changed only by `bin/agentvoice-deploy`. |
| `~/.local/state/agentvoice/deploys.log` | One line per deploy: time, previous commit, new commit, target. |
| `~/.local/share/agentvoice/app/` | **An installed copy** of the daemon. The service runs this copy, not the repo. Update it with `./install.sh --yes`. |
| `~/.local/share/agentvoice/{venv,models,verifiers,wakewords}` | Interpreter, wheels, Vosk/Whisper/Piper/sherpa models, trained verifiers. |
| `~/.local/share/agentvoice/agents/<id>/` | One folder per agent (`main` for the main agent): `role.md`, `personality.md`, `instructions.md`, `skills/<name>/SKILL.md`, `notes/`, `.history/`. See section 6. |
| `~/.local/share/agentvoice/agents/.trash/<id>-<ns>/` | A removed agent's folder plus its `settings.json` entry, for Undo/Restore. |
| `~/.local/share/agentvoice/agents/.state.json` | Migration record (`MIGRATION_VERSION`). |
| `~/.local/share/agentvoice/communal/` | Shared by every agent: `rules.md`, `defaults.md`, `skills/`, `notes/`, `.history/`, and `shared-notes/`: notes that only the agents on their own list read (section 6). |
| `~/.local/share/agentvoice/agent-plugins/` | Per-agent Claude `--plugin-dir` folders built from the Omarchy skill plus the agent's and communal skills. An application agent's is `<id>-<20 hex>/` (`agentfs.app_plugin_dir`): its named skills copied from the bytes its launch check hashed, files 0400, folders 0700, checked byte for byte before each launch (`app_plugin_holds`) and never written by the agent (`plugin_copy_write_refusal`). |
| `~/.local/share/agentvoice/omarchy-skill/` | Generated Omarchy skill. |
| `~/.local/share/agentvoice/agentvoice-skill/` | M14: the two generated Agent Voice skills (`skills/agentvoice/SKILL.md`, `skills/agentvoice-guide/SKILL.md`, a `stamp` of what it was built from). Written by the daemon; the orders guard covers it like the folders above. Left in place by an uninstall (regenerable, like `agent-plugins/`). |
| `~/.local/share/agentvoice/chats/` | Saved chats (opt-in), 0600, `index.json`. |
| `~/.local/share/agentvoice/stats/YYYY-MM-DD.json` | M21: the Overview's per-day counts and timings (`stats.py`); numbers and ids only, 0600 in a 0700 folder, kept 90 days, nothing written with `keepStats` off. |
| `~/.local/share/agentvoice/audit.log` | One JSON line per note write, collaboration task and agent call; never text. 0600, rotated at 1 MB. Locks: `.agentfs.lock`, `.audit.lock`. |
| `~/.config/omarchy/shell.json` | **Main settings store.** The bar widget writes the keys here (`omarchy bar set`). |
| `~/.config/agentvoice/agentvoice.toml` | Fallback config for machines without Omarchy. |
| `$XDG_STATE_HOME/agentvoice/window.json` (default `~/.local/state/agentvoice/`) | The settings window's size and text size (`ui/WindowSize.js`, `Settings.qml` `windowPath`). Not in shell.json; nothing else reads it. A failed save is said in the sidebar. |
| `~/.config/agentvoice/endpoint-keys.json` | API keys for endpoints, keyed by host. |
| `~/.config/agentvoice/agent-env.json` | M17: each agent's extra environment variables (`launch_extras.py`), 0600 in a 0700 folder, written atomically under `.agent-env.lock`; never a link, never in shell.json. Values are never printed, logged or published (runinfo, the page and the CLI show names only). A file other accounts can read is not used. Inside the orders guard (`CONFIG_DIR`). |
| `~/.config/agentvoice/app-agents/<id>/` | **Application agents** (`appagents.manifests_dir`, `runtime.app_agents_dir`): one folder per agent, named for its id: `manifest.json` (the frozen `docs/app-agents/manifest.schema.json`, held in the daemon as `appagents.SCHEMA_TEXT`), the instructions file it names, optional `skills/<name>/`, an optional ignore file (`excludedPaths.ignoreFile`). The person's to write; the daemon only reads it, one component at a time with no link followed, every call. `.trash/<id>-<time>-<random>` holds what `app remove` moved. Named on its own in the orders guard (`_orders_dirs`). |
| `appAgentApprovals` in shell.json | The approvals, one entry per id (`fingerprint`, the `approved` manifest, `parts`, `detected`, granted `level`, `listen`, `program`/`model`/`effort`, `alsoLoads`, `at`). Written only by the Application Agents page (`writeApprovals`) and `agentvoice app revoke\|remove`; compared on every read (`Config.app_view`, `appagents.approval_refusal`), never remembered as "approved". |
| `$XDG_RUNTIME_DIR/agentvoice/` | Runtime IPC, see below. |
| `~/.local/state/omarchy/agents/usage/agentvoice-<key>.json` | Records that Omarchy's Agents panel shows. |

Runtime files (`$RUNDIR` = `$XDG_RUNTIME_DIR/agentvoice/`):

| File | What |
|---|---|
| `state` | JSON for the bar: top-level `state` first (the CLI's `vstate` anchors on it), plus `who`, `collab` (one-line collaboration status) and `tasks` (public task board, never a brief). |
| `pid`, `command`, `typed/` | Daemon pid; atomic command file; typed input. |
| `history.jsonl` | This session's conversation, "This session" on the Chats page (tmpfs). |
| `cards/cards.sock` | Unix socket (0600 in 0700): approval cards (M7). Askers post and wait on it; the overlay's `pending`/`permit` show and answer. The daemon holds every card. |
| `permissions/` | Before M7, the hook's `<id>.request` / `.response` files. Nothing reads them now; writes there are still asked about (orders guard). |
| `grants/` | "Allow all in this chat" grants, keyed by session hash; cleared at start. |
| `prompts/` | 0600 instruction files handed to adapters; since M10 also `mcp-<random>.json`, the MCP servers handed to Claude Code by path (a found server's definition can carry a key; argv is world readable). |
| `runinfo.json` | M16: what each agent runs, for the Advanced tab, written by the daemon's idle poll (`publish_runinfo`) from the live adapters (`runinfo.record_for`): the next command line (the adapter's own `launch_argv`, i.e. its `_argv`) and the last one it really started, both redacted; session, timeouts, the servers it is given, its structural log ring; the daemon's pid (a file left by a dead daemon is ignored). 0600. |
| `tools/scan.json`, `tools/live.json` | M10: the last scan of the tools found on this machine (nothing secret in it: names, sources, masked commands, fingerprints; 0600 in 0700), and each Claude agent's last init event's server list (name and status), for the Tools & skills tab. |
| `crew/calls.sock` | Unix socket: crew MCP server → daemon calls, caller identified by `SO_PEERCRED`. |
| `crew/origin/<id>.json` | Who an agent is working for during a task (for "Sora, for Theo, for you"). |
| `diffs/` | `show_changes` output from the desktop tools. |
| `app-agents/<id>/`, `app-agents/.tmp/<id>-<12 hex>/` | An application agent's working folders (`runtime.app_work_dir`), each 0700, never a link: a stable one for the person's warm process (its conversation resumes), and a throwaway per launch for an agent caller, deleted with its process (`remove_app_work`). |
| `app-init/init.sock` | HPC: where the hook asks whether this turn's init was checked (`permission_hook.init_socket`), served by `claude_code.InitMarks` (a fresh name beside it when something was planted there). It answers a token and takes nothing else: no mark can be set through it. |
| `wake-test.json`, `wake-auto.json`, `wake-auto.pid` | Wake-word tests. |

The service unit runs `ExecStart=<venv>/python -u <app>/daemon/wake_listen.py`.
Its template is `desktop/agentvoice.service.in`.

`daemon/paths.py` resolves all of these paths (`AGENTS_DIR`, `COMMUNAL_DIR`
are new). Never hard-code a path; add it there instead.

---

## 3. Repository layout

```
manifest.json        plugin manifest: kinds bar-widget + overlay; barWidget.schema/defaults = every setting
Panel.qml            bar icon + its popup: STOP, level meter, agent chips, 5 quick toggles, voice,
                     last heard (no permission picker since M3); passes the readout to the HUD,
                     and since multi-agent M2 the state file's `cards` and `floor` (absent = empty,
                     emptied on locked); M5: one agent's controls -- stopAgent, openAgentChat,
                     reviewRequest (by card id only) -- shared by the HUD's cards and the popup;
                     `talk_over` handed on. Popup since the 2026-12-12 tidy: the picked agent's
                     chats and the settings (Overview) as header icons, open mic as an icon beside Mute, a small
                     "Stop all" in the agents' header, a stop inside each busy chip (`stops` in the
                     state file; background work asks first, `stop-agent ID --background`), chips
                     four to a row and split evenly past that. Application agents (EP): a group
                     of chips under the voice agents, from the state file's `app_agents` only
                     (`appAgentsFrom`: shape-checked, plain text, at most 64; folded to two
                     rows with a "more" chip), typed to only while `app_typing` is empty.
                     Talk (ET): in a chip's Stop place while it has nothing to stop, one
                     entry `talkTo()` -> `agentvoice talk-to ID` (the daemon takes it only
                     from this popup: `cards.Desk.talk`); a refusal or a `talk_dropped` is
                     said under the chips
Hud.qml              layer-shell readout beside the bar during a turn (hidden at once on lock);
                     multi-agent M2: with a crew and hudLayout "cards", a column of ui/HudCard
                     (one per agent, a ListModel keyed by id: appended, never reordered; each
                     lingers on its own, its marks never), the open-mic floor row and "+N more";
                     the window's mask is the cards, so the gaps pass clicks through. M5: each card
                     has Stop while its agent is busy, a click for its chat, and a pressable
                     approval mark; all three are signals up to Panel.qml, which answer nothing.
                     Otherwise
                     the one readout: locked (ui/ReadoutLines, one size) or dynamic, top or bottom,
                     with the collaboration line ("Theo → Sora: passing")
Settings.qml         the overlay: shared state `s`, SettingsStore, launch functions, permission prompt,
                     send sheet, sidebar frame, Ctrl+1..9/0/PgUp/PgDn page jumps, agentTint (an agent's
                     colour from the theme accent); summon {"mode":"history"} opens the Chats page;
                     M28: settings search (`reveal()`), first-run setup's mode and marker;
                     the resizable window (`ui/WindowGrip.qml`, `ui/WindowSize.js`) and its
                     text size (`ui/TextSizeControl.qml`), saved in window.json
                     (section 2); old `agentdetails` links are sent to the Agents page
Setup.qml            M28: first-run setup (microphone, wake word, your agent, done), writing only
                     SETUP_KEYS through the overlay's put()
AgentFolders.qml     add/remove/restore agent folders for every page (via `agentvoice agents`), so an
                     operation and its Undo outlive the page that started it
Chats.qml            the chats browser (M18: one component, three places): list (search box ->
                     `chats search` on stdin with agent:/before:/after:, agent chips, title / agents /
                     date / turns / duration / summary (M19) or last line),
                     a chat as bubbles (ExchangeItem/ChatBubble), continue, new, share, send, rename
                     (stdin), pin, export, delete; scope all (Chats page) / agent / multi
pages/               one file per sidebar page, each handed the overlay as `s`. The Agents page is
                     `AgentsPage.qml` with `AgentContext.qml` (the chosen agent's entry, read only),
                     `AgentsAllView.qml`, and one file per tab: `AgentSetupTab`, `AgentPersonalityTab`,
                     `AgentToolsTab`, `AgentNotesTab`, `AgentAdvancedTab` (section 5.1)
ui/                  building blocks with no setting names (see 5.2)
bin/                 agentvoice (control CLI), agentvoice-check, agentvoice-train-verifier
install.sh           installer/uninstaller (uv, venv, models pinned by models.lock, systemd unit)
models.lock          piper-voices revision + sha256 for every downloadable file
samples/             <voice>.ogg: ten seconds of each offered voice, for ▶ on a voice not downloaded
daemon/              the Python daemon (see section 4); daemon/templates/ seeds new folders
tests/               pytest suite: 199 files, about 5900 `def test_` functions (counted 2026-12-26);
                     tests/fixtures/{agents,collab,preamble}; tests/fixtures/hud/cards-*.json are
                     the multi-agent HUD contract's payloads (test_hud_contract.py; each is a whole
                     state file, so `preview.sh --state` draws it)
bench/               benchmarks, FINDINGS.md (measured claims, through §53), baselines/phase8.json,
                     preview/ (QML renderer: `preview.sh` draws on the desktop, `headless.sh` on a
                     sway of its own, several at once; targets in preview/targets/, `notes.seed.py` seeds the notes ones), latency/preamble/roster benches, install-in-a-box
CHANGELOG.md         what each milestone changed, newest first
AGENTS.md            the rules every agent needs, and where to find the rest (CLAUDE.md loads it)
docs/dev/            the working guides: one for each kind of change
.agents/skills/, .claude/skills/   the `agentvoice-dev` skill, the same file twice: Codex reads the
                     first, Claude Code the second, and a plugin may hold no symlinks
```

---

## 4. The daemon (`daemon/`)

### 4.1 The core loop: `wake_listen.py` (about 5700 lines)

This file is the entry point (`main()`), and its structure is:

- **Wake engines.** Three are selected by the `engine` setting (default
  `vosk`):
  - **Vosk**, restricted to a grammar of the wake phrase;
  - **openWakeWord** (`OwwWake`), optional;
  - **sherpa-onnx keyword spotter** (`SherpaWake`, model
    `sherpa-onnx-kws-zipformer-zh-en-3M`).

  An optional personal **verifier** (`verifier.py`) and a **cross-check**
  (`crosscheck.py`: Vosk + Whisper must both hear the same name) sit on top
  of the engine. Since M22 there are three wake decisions
  (`crosscheck.decision`): **first only** (the spotter alone), **either
  stage** (a spotter hit wakes at once and the second check rescues a short
  burst it missed: the default) and **both must agree** (`wakeBothAgree`: a
  spotter hit is held, `crosscheck.Agreement`, while the second check hears
  the burst up to it, and wakes only on the same name; the frames said
  meanwhile are carried into the capture). When the second stage cannot run
  (`crosscheck.both_blocker`: openWakeWord, Vosk, a sherpa-onnx that fell
  back, the check switched off, a Vosk-only check with no Vosk model) wakes
  are held closed and the state file's `wake_decision` says why; nothing
  falls back to one stage. "Full stop" keeps its immediate path in every
  mode, and a lock or mute drops a held wake (`Pipeline.forget_wake`).
- **`Pipeline`** owns the models: wake engine, Whisper (faster-whisper) for
  transcription, and Vosk partials. `Pipeline.apply()` *reconciles* them
  against config: it compares a spec and rebuilds only when that spec
  changes. Read the reconcile rules in docs/dev/daemon.md before adding any
  model-backed setting. `_release()` frees the replaced model and calls
  `malloc_trim`.
- **`Daemon`** holds all the state:
  - flags: `enabled` (what the user asked for), `locked` (what the session is
    doing), and `listening`, which needs both;
  - the agent and session id, the speaker, interrupt events;
  - the crew of multiple agents (`personas`), follow-up window, open mic,
    barge-in, narration, typed input, chat save/continue, terminal handoff
    (`hand_off`), lock/yield reconciliation, and publishing to the state
    file and the Agents panel;
  - **agent folders:** runs `agentfs.migrate()` at start;
    `reconcile_parts()` / `reconcile_agent_files()` feed each adapter its
    folder pieces (`adapter.parts`) between turns; `tools_for()` and
    `plugin_dir_for()` give each agent its tools and skills;
  - **collaboration:** `self.collab = collab.Runtime(self)`; hooks into the
    loop are marked "collab" (`turn_ended`, `tick`, `stop_from`,
    `stop_all`, `deliveries`, `take_asides`). Voice commands "pass this to
    Sora …" and "Sora, take over" go through `pass_command()`;
    `side_adapter()` runs quiet `ask_agent` turns (ephemeral, nothing kept);
  - **commands inside sentences (M4):** `sentence_command()` is the one
    hook, called after the checks for a command said on its own, from the
    run loop's one-agent chain and from `_send()` (several agents; never
    for a typed message). It refuses while locked, lent out, while another
    program records (`recording_elsewhere()`, pw-dump at that moment) and
    on the agent's own voice (`_said_lately`, filled by `speak()`). The
    open-mic and goodbye commands act there and say their fixed sentence;
    new/continue chat act inside the agent's turn (`answer(command=…)` →
    `chat_in_sentence()`). The rest of the sentence goes to the agent once.
    `take_undo()` puts an open-mic switch back on "no" or "cancel that"
    within `UNDO_S` (3s) of the turn that carried the rest, under the same
    guards, and only if no other switch happened since (`_open_mic_gen`).
    After "…, stop listening" nothing listens without the wake word, so the
    frame loop opens an `undo` capture for those seconds (`undo_due()`)
    that takes nothing but an undo.
- **`Daemon.run()`** is the frame loop. It reads 100ms PipeWire frames via
  `sounddevice` (imported *inside* `run()` so tests can fake it). Each frame
  goes through gate → wake → capture (endpointing) → transcribe →
  `answer()` → `speak()`. `answer()` streams from the adapter, and
  `speech_text` chunks the stream into sentences for Piper.
- **States** (`STATES`): off, locked, yielded, listening, capture,
  transcribing, thinking, speaking, followup. Panel.qml must draw every
  state; check 10b enforces this. Since M2 a `followup` payload says which
  window it is (`window`: `open` for the open microphone, `followup` after a
  reply); a payload naming an agent's state while the microphone is muted
  carries `muted: true`; the sticky fields carry `limit_hits` (`{date,
  today, last}`: turns cut at `maxUtteranceMs` today, kept across a daemon
  restart through the old state file); and when a rebuild ended a
  conversation every publish but a locked one carries `notice` (why; the
  HUD's extra line, until that agent's next turn). Since M22 `notice` also
  carries "NAME: heard, not confirmed" for four seconds when both stages
  must agree and one did not, and the sticky fields carry `wake_decision`
  (`{mode: first | either | both, closed, blocked, why}`: `blocked` is a
  `crosscheck.BLOCKERS` code saying why "both must agree" cannot run now,
  whatever is chosen; `closed` that it is chosen anyway). Since M3 a turn with no
  answer yet carries `last_reply` (the answer before it, for the readout's
  top line), and the Display page's Preview publishes four seconds of a
  sample `speaking` payload with `preview: true` (`agentvoice
  hud-preview`; never mirrored to Omarchy's Agents panel). Both readout
  lines clear together, and stay cleared, on a lock, an agent switch, a
  chat switch from the conversation view and ten idle minutes: see
  `readout.py`.
- **Cards (multi-agent M1).** Every unlocked payload also carries `cards`
  and `floor` (contract in section 5 of the multi-agent plan;
  `hud_cards.py`). `_compose` adds them last, from `_cards_and_floor`: the
  agent the single line shows takes its words from that line, every other
  agent's come from `Persona.last`, and both go by one verdict,
  `_is_stale(p)` (its cached turn is the object `_readout_cleared` marked),
  so words cleared by a lock, an expiry or a switch stay off every card
  before and after the unlock. `floor` is today's open mic, or with it off
  the capture or follow-up window that is open, and `{}` between windows;
  starting, moving and ending the open mic recompose at once. A reply
  ready while another agent speaks says so: `_take_floor` sets
  `Persona.waiting` under the floor and publishes after letting go of it
  (the floor is the microphone's lock, the state file's lock comes second).
  A tool started this turn (`Persona.tool_started`) makes the card
  "working", as a delegated task does. A locked payload keeps only
  `hud_cards.strip_for_lock`'s allow-list: an allow-list since M1, where it
  had been a list of text keys to remove.
- **Marks (multi-agent M4a).** `_card_marks()` hands each `Record` its
  marks: `collab.card_marks()` (`task`, `asked`, `queued`, `message`;
  M4b: `passing`, `passed`, `handed`) and
  `hud_cards.approval_marks()` over `cards.Desk.pending()`, read only. A
  message mark is the only mark with words, judged with
  `crew_links.refusal` against fresh settings at every compose; the sweep
  and `deliveries()` drop one and publish then, and `_readout_cleared`
  empties the buffer (`collab.clear_shown`; the ten-minute expiry skips a blank readout, so a message alone on screen stays until read, taken back, a lock or a switch). `approvals_poll()` (the run
  loop, `poll_session`, and the desk's `on_up`) redraws when the waiting
  cards change.
- **Rebuilds keep the conversation (M2, bug I).** `reconcile_agent` (main)
  and `_rebuild_persona` (extra agents) always build a new adapter when the
  program, folder, endpoint, level or model changes, so no process started
  under old flags survives. `carry_session()` then keeps the session when
  only the level and/or model changed and the adapter's
  `carries_session_across` covers it (`sessions.carry`); a kept session
  loses its "allow all in this chat" grants on any level change, Ask ↔
  Edits included (`permission_hook.revoke`; if one cannot be removed the
  session is dropped instead). `catch_up_flags()` applies a level or folder
  that moved while an agent was busy before its next turn starts
  (`dispatch()`, and the single-agent path before `answer()`), and refuses
  the turn of an agent deleted or switched off meanwhile. `adapter_stale()`
  (also what collaboration calls check) counts a level that moved without
  moving the hook, Ask ↔ Edits.
- **Speaking up when background work finishes (M27).** `announce_event` (any thread: collab's `_announce_finish`, or `background_finished` from an adapter's `on_unprompted`, which takes it only from the agent's current adapter and conversation) reads `speakWhenDone` fresh, queues it on `self.announcer` and shows the fixed notification at once. `announce_poll`, every pass of the run loop above the listening gate: a stop from a signal, stale events, and -- locked, lent, muted (`not enabled`), silenced (`notifications_silenced`, cached 5 s) or switched off -- everything waiting taken as shown, never kept for later. `deliver_announcements`, below the gate at a quiet moment (phase wake, or an open-mic window nobody is speaking into; never a reply's follow-up window): a crew event (a task given to another agent is over) is not a line but a turn: `dispatch(p, announce.FINISH_PROMPT)`, the result fenced ahead of it by `deliveries`, recognised by its text (`unasked`) and never by a mark in `last`; it is dropped once a turn has taken the result (`Runtime.has_report`), and after `UNASKED_MAX` in a row (`Persona.unasked`, reset by any turn the person starts) the result waits for the person. The helper's own turn is silent (`Runtime.works_quietly`): no speech, no follow-up window, not `_last_target`. A background event is a line: not while `_room_busy` (speaking, `_hold_speech`, a floor lease, a turn somebody asked for); with extra agents on a thread (`_announce_beside`, taking the floor), with one on the run loop (`_announce_here`, which returns the payload; the loop then opens the follow-up window). An announcing thread never stops its agent (`_here.announcing` in `speak()`; `_on_interrupt` cuts the line only). The readout shows it speaking (`_announcing` in `_compose_line`), `unprompted: true` and a `notice` line; a lock strips both. `_record_unprompted`: one journal line each (words only with `logSpeech`), and the history and the agent's open chat (never a new one) marked unprompted. `silence()` (a lock, a lent microphone) leaves an idle agent whose adapter reports `background_running()` alone: its work goes on, as a task does.
- **One mic floor (multi-agent M3).** `self._mic_floor` (`mic_floor.py`)
  is who unnamed speech goes to: the open mic's holder, until when, the
  generation (`_open_mic_gen`), why it last closed and what it last was.
  `open_mic` is a read-only property over it (`open_mic_until` too, with a
  setter for the time only). `start/touch/end_open_mic` delegate to it, and
  every way a person addresses an agent goes through `address_floor(p,
  how)`: `_woken` (the wake engine), `_send` (a name at the start of the
  transcript, or with push-to-talk; never a typed one, D5, nor a name found
  in `_said_lately`), `_bare_name` (a name alone: the floor moves, and with
  open mic off that agent's window opens through `invite`; since M7b not
  inside an open-mic or follow-up window whose prompt had the names, where
  it moves nothing and shows "heard NAME — say what it's for"), and `invite`
  (Continue); since M4b also `collab.Runtime._pass_floor`, once a pass's
  turn has started. An AST test (`test_mic_floor.FLOOR_MOVERS`) lists every
  caller. `_send` asks `mic_floor.recipient` for the one recipient: a name
  wins, then a confirmed wake, a wake held and not confirmed sends nothing
  (`_held_wake`, set in `note_held`, covering the speech it began;
  `_held_for`), else the window's agent. With open mic on, `_due_follow_up`
  opens only the holder's window (D3) and push-to-talk with no name goes to
  the holder. `apply_open_mic_command` with no agent opens it for the
  floor's last holder (an agent that held it while it was on), else the
  last spoken to (`_last_target`), else main (`mic_floor.pick`);
  `bin/agentvoice open-mic on` sends no agent as no agent. Multi-agent M5:
  `stop_agent(p)` is the one way to stop one agent -- `follow_up` off,
  `collab.stop_from`, cutting an M27 line it is saying unprompted
  (interrupt and speaker only, never its adapter), `p.stop()` -- called by `_send` for a spoken "Sora,
  stop" and by `apply_stop_agent_command` for `agentvoice stop-agent`. A lock or a lent
  microphone ends it at the transition (`_lock_ends_open_mic`, after the
  locked payload is written) and, as a backstop, at the listening gate; a
  mute holds it. A holder deleted, switched off, handed to a terminal or
  quarantined (read fresh, as collaboration reads it; an unreadable list
  closes) ends it too, saying why (D4, `_floor_refusal`): at the 2 s poll
  (`_floor_poll`), as its window would open, before push-to-talk primes it
  (`_talk_target`) and when a switch picks one. `MicFloor` holds its own
  lock: the speech watcher's lock poll may close it while the run loop
  moves it.
  The floor's `woken` mark and push-to-talk's `talk` window reach `cards`
  and `floor` from the same object.
- **Chimes (M2, bug J).** `chime(name, why)` logs `chime: NAME (why)` for
  every sound played. A wake for the agent the open microphone is already
  listening for re-arms silently (`listening_for`, asked with who held it
  before the wake moved the floor).
- **Longest turn (M2, bug C).** `maxUtteranceMs` counts from the first
  voiced frame of a capture (from the key going down with push-to-talk),
  not from when the window opened; each cut is counted (`count_limit_hit`).
- **Open mic off (M2, bug K).** An open-mic window nobody has started
  speaking into closes on the frame `open_mic` goes `None`.
- **Signals.** `SIGUSR1` toggles the mic and `SIGUSR2` interrupts. `SIGTERM`
  raises SystemExit so `finally` cleans up the pidfile and the panel records.
  Other commands arrive as the atomic file `$RUNDIR/command` (including
  `chat-continue ID [AGENT]`, `chat-new`, `task-cancel ID`), or as files in
  `$RUNDIR/typed/` for typed input.

### 4.2 Supporting modules

| Module | Role |
|---|---|
| `runtime.py` | `Config`: precedence shell.json → TOML → `DEFAULTS`, reloaded by mtime stamp, with per-agent getters `level_for`, `model_for`, `effort_for`, `agents()`, `all_agents()` (switched-off ones too), `tools_for`, `notes_write_for`, `collaboration_for`, `accepts_work_for`. `settings_readable()` is False when the entry is missing, the TOML is broken or shell.json repeats a key; guards then close. Also `StateFile`, `History`, `Speaker` (Piper TTS, or Supertonic through `supertonic.py`). Helpers: `agent_id_for`, `display_name`, `instructions_text`, `speed_pct`, `tool_choices`, `notes_choice`, `collab_choice`. **Application agents** (E1b): `Config.agent_by_id` also gives one approved now (`kind` "app", its granted `level`), its files read and fingerprinted again on every call (an id a voice agent also claims is None for both); `app_view`, `app_claimed`, `app_report`, `caller_refusal`, `app_typing_refusal`. `PERSON_CALLER` (`=person`), `APP_RESERVED_IDS`. `app_launch_check` (every launch, read fresh, never raises: the caller, the approval, the fingerprint equal to the approved and the launched one, the program, on Claude Code what it also reads accepted (`not-accepted`), then `appagents.backend_refusal`); `_audit_app_refused` (one `app_refused` line: id, who asked, code). `app_work_dir` / `remove_app_work`. `cli_app` behind `agentvoice app` (section 8). |
| `paths.py` | Every path, plus `scope_root` (the project root for permission scoping; returns `None` rather than HOME on purpose). |
| `agentfs.py` | **Owns the agent and communal folders** (Phase 9): fixed file names and budgets (role 300, personality 1500, instructions 2000, rules/defaults 1500, skill 20000 chars), refuses every symlink, reads never fail a turn, every write saved to `.history/` (10 kept) and detects outside edits (Keep = `ack`, Revert). Also create/trash/restore/export, skills parsing + index + `plugin_dir` (Phase 13), `catalog` (which tools a program can use), roster lines, `parts`/`preview` (prompt pieces), and `migrate` (Phase 10). Since M6, `starters()` (the templates offered for an empty box, `templates/{role,personality,instructions}/*.md`, first line a label comment) and the `traits get|set|apply` and `templates` verbs. CLI behind `agentvoice agents`. `app_plugin_dir` / `app_plugin_holds`: an application agent's `--plugin-dir` (section 2), made from `appagents.skill_delivery`'s plan; nothing written when a skill was not read whole or cannot be delivered. |
| `traits.py` | M6: the trait chips' one managed line at the top of `personality.md` (`Traits: warm, brief, casual.`), after any leading comment. `parse`, `apply`: free text is returned byte for byte, unknown hand-typed values are kept, a category holds one value. Pure. |
| `try_it.py` | M6: Try it. `refusal()` (locked, lent out, stale, unknown, no program, busy, `MIN_GAP_S` 10 s), the request and status files in `$RUNDIR/try/` (0600 in 0700; the draft on stdin, never argv), `draft_parts`, `first_sentence`, and the CLI's half (`try_it.py client AGENT`). The daemon's half is `Daemon.take_try` / `try_adapter` / `handle_try`: a throwaway adapter at level ask with `no_tools` (Claude: `--tools "" --strict-mcp-config`, recorded in `tests/fixtures/try/`), none of Agent Voice's tools, `ephemeral`; never a chat, never the readout; the journal gets timing and length only. |
| `notes.py` | Notes store (Phase 14) under `agents/<id>/notes/`, `communal/notes/` (every agent) and `communal/shared-notes/` (the agents on each note's list; section 6): `_may` is the one reader check, `set_readers` the one way to change a list (the person only). `.meta.json` (rev, author, hash, tainted, lock), 20 versions kept, base-rev conflict check, `append` without base, deny/lock checked inside the lock, corrupt meta locks everything, hand edits show as "you". M13: a note is a topic (`topic_label`, `first_line` in every listing, with its saved-version count); `gone` lists names with history and no note (Earlier notes); `_current` settles an open transfer before it reads, so half a move never reads as a note made by hand. |
| `collab.py` | Collaboration (Phases 15–16): `Task` (kinds pass/delegate/ask/message; pending → active → completed/cancelled/failed/refused), the board, checks at request and at turn start, the pass order (tell the user first, then share the chat), per-chat target sessions, `crew/origin` files, the call socket server, limits (`DEPTH_MAX` 3, `RATE_PER_MIN` 6, `QUESTION_TIMEOUT_S` 120, `CANCEL_WINDOW_S` 3; multi-agent M11: one open delegation per sender and recipient (a pass is limited apart, one at a time), as many per sender as it has `delegate` links in the crew read for the call up to `OPEN_DELEGATIONS_CEILING` 8, and an agent's delegation or pass refused while `QUEUED_PER_AGENT_MAX` 3 tasks are pending for its recipient (pending as the board has it: a cancel window or `wait_for` counts while the recipient is idle; a pass the person starts skips `_guard`), each counted from the board inside `_guard` so the run under `_admit` decides), wrapping of returned text as information. CLI: `collab.py pass|tasks`. M20: `CHAT_TOOLS` (`chats_search`, `chats_read`) travel on the same socket and through the same `_caller` (the kernel's pid, the agent's running turn; a side turn refused), with their own rate (`chat_search.RATE_PER_MIN` 20), then `chat_search.answer`. M27: `_announce_finish` (from `turn_ended`): a `delegate` with `report_back` that completed or failed is one `announce.Event` (source `crew`) for the caller, through `Daemon.announce_event`, unless the Crew map no longer lets its result come back; `stop_from` / `stop_all` drop what waits to be said (`Daemon.drop_announcements`, only noted from a signal). Multi-agent M4a: `card_marks()` for the HUD cards (`task` with no words, `queued`, `asked`, and `message` with its newest 600 characters from the in-memory `_shown` buffer, judged against fresh crew links at each compose); the sweep and `deliveries()` take a shown message back and publish then; `clear_shown()` from the readout's clear; `_receipt` writes "X left Y a message" to the session history, never the body. Multi-agent M4b: a pass moves the mic floor once its turn has started: `Task.floor_gen` (the floor's generation when the pass was asked for, in `pass_conversation()` and `_act()`), and `_pass_floor`, called from one point in `start()` after `dispatch()` returned true and the cancelled-while-starting check, for a task still active or already completed, which calls `Daemon.address_floor(target, "pass", expect=floor_gen)` (nothing if the floor moved since, the Guide pins it, or open mic is off; nothing while the daemon may not speak); `card_marks()` adds `passing` (source, while `Board.due` holds the pass back), `passed` (target) and `handed` (source), the last two while the pass runs and `FLASH_S` after. **Application agents:** no chains (`is_app`; `_caller` refuses every crew and chat call from one, whichever process it comes from); a pass or a message into one is refused (`refusal`, `crew_links.application_line`); what goes back to a caller is cut to `reply_cap` (the smaller of the default and the manifest's `reply.maxChars`; `clean_cap` holds every cap to `APP_REPLY_FLOOR`..`REPORT_MAX`, anything unreadable the floor); a refused side turn is told by its code only (`REFUSAL_SAID`, `refusal_sentence`, one sentence per `audit.APP_REFUSALS` code, never the error's words), an errored one as `ERROR_SAID` with none of what it wrote. |
| `crew_mcp.py` | MCP stdio server `agentvoice-crew`, started for every Claude Code and Codex agent regardless of `desktopTools`. 13 tools: `notes_list/read/write/append`, `list_agents`, `ask_agent`, `delegate`, `pass_conversation`, `message_agent`, `task_status`, `cancel_task`, and (M20) `chats_search`, `chats_read`, listed unless the agent's `chatSearch` is off or it is quarantined (`offers_chats`, shared with the daemon's warm-process check), sent to the daemon over the call socket like the collaboration tools, no `--guard` question. Collaboration tools hidden when the agent's `collaboration` is off or it is quarantined (`offers_collab`, shared with the daemon's warm-process check); a quarantined agent writes no communal note. argv `crew_mcp.py <program> [<id> [<caller> <fingerprint>]] [--guard]`; `--guard` = Codex below Trusted, which has no hook. A server started with a caller word, or for an id an application agent claims, lists no collaboration or chat tool and refuses one sent anyway (`starts_nothing`, `STARTS_NOTHING`); notes stay when its manifest asks for them. `has_colleague` counts an approved application agent the agent is linked to (`linked_apps`). |
| `tooldetect.py` | M10: the tools found on this machine. **Reads, never starts anything** (a test makes `subprocess` fail during a scan): MCP servers from `~/.claude.json` (`mcpServers`, and `projects[<dir>]` for each agent's project, the local scope), each project's `.mcp.json`, enabled Claude Code plugins (`installed_plugins.json` + `enabledPlugins`, `${CLAUDE_PLUGIN_ROOT}` filled in), and `~/.codex/config.toml`; CLIs from `CURATED_CLIS` (ones that reach an account or a service) plus any added by name (a `cli:` key in a tools map), with `shutil.which`. Bounded (16 MB for `.claude.json`, 512 KB others, 200 servers, 64 plugins), regular files only, an agent-writable file (a project's `.mcp.json`, a plugin's) never followed through a link. **Nothing secret leaves it**: env and header values never, key-like arguments masked, a URL's query and password dropped (`shown_command`). A tool's **fingerprint** is an HMAC over every definition of it under `DATA_DIR/tool-key` (0600), so the approval stored in the world-readable shell.json says nothing about what it covers; any change to a definition (or a project's copy appearing) moves it. `rows()` joins the scan with `Config.tool_switches` for one agent (own switch → `sharedTools` → off; on only while the approved fingerprint holds; whether its program can use it and why not; whether it asks at its level, from the recordings in `tests/fixtures/tools/`; live status); `delivery()` is what the daemon hands each backend; `switched_on_keys()` is the hook's settings-only view; `notice()`/`dismiss()` the one-time "off since this version" list (`$XDG_STATE_HOME/agentvoice/tools-notice.json`). `scan_cached()` reuses a scan while no file, PATH folder or setting it depends on moved. CLI behind `agentvoice tools`. |
| `rename_ids.py` | `agentvoice agents rename-ids OLD=NEW [--apply]`: a new id for an agent, with everything kept under the old one, or nothing at all (`tests/test_rename_ids.py`). **A new file or setting that stores agent ids joins `stores()`** (settings are all covered), or a rename leaves it behind. Stopped service only; an agent is always asked. |
| `skillscan.py` | M11: every skill on this machine and who gets it. **Reads, never starts anything** (tested): the skills Claude Code finds by itself (`~/.claude/skills`, claude.ai's synced ones under `skills/synced/<bucket>/`, each enabled plugin's `skills/`) and Codex does (`~/.codex/skills`, `~/.agents/skills`; Codex's `.system` ones and its plugins' are its own and not switched), as recorded in `tests/fixtures/skills/spike-m11.json`. A skill's own folder may be a link (Omarchy's are) and is followed, as the CLIs do; nothing inside is. Bounded (200 skills, 400 entries a folder, 64 KB of a SKILL.md for its description). Marks what the person already switched off in the CLIs' own settings (`user_off`: Claude's `skillOverrides`, Codex's `[[skills.config]]`). `agent_view()` is one agent's skills (its own, communal, its CLI's) with `on` / `delivered` / `why`; `lanes()` puts every skill in its owner's lane plus Unused (found outside, no agent gets it; the CLI's `lanes` only since M31); **M31:** `grouping()` is Communal → Skills: every skill any agent has (by name: its own folder's, the communal folder's when it takes Communal, and what its CLI finds and would offer, a skill excluded by its `skillsOff` still counted), who has it, who excluded it, who lacks it and why, whether every counted agent has it (`auto`: an agent counts when its program takes skills and it takes Communal, switched on or not, and at least two count) and whether it is communal (auto and not in `communalSkills.remove`, or in `.add`); a grouping only, which no delivery path reads; `cards()` is one agent's tab, one card per name in a `communal` or `own` section with the other copies under `also`; `native_off()` is what the daemon switches off where the CLI looks: every name in `skillsOff` plus every Agent Voice skill's name (so the CLI's own of that name is never offered beside it), each with every name it goes by (its folder's and its front matter's, which may differ outside Agent Voice: `alias_map`, kept while no SKILL.md moved), or, with an unreadable list, every name the CLI finds, listed in full (`SkillsUnknown` when a folder cannot be listed, holds more than can be listed, or the plugin list cannot be read). "omarchy" in a list also switches off the bundled Omarchy skill (`Config.tools_for`). `import_skill()` → `agentfs.import_skill`. CLI behind `agentvoice skills`. |
| `notemoves.py` | M13: moving and copying a note between agents and Communal, combining notes of one folder into one topic, and Undo of a move or copy; `agentvoice notes move\|copy\|combine\|undo\|history\|lanes\|readers`. `readers HOME NAME add|remove|set IDS` changes a note's list; `all` (every agent, new ones too), `each` (a list of every agent there is now) and `none` set it as a whole. Only the person runs it. A move carries the file, its `.meta.json` entry (rev, author, taint, lock) and its `.history/`; the rev goes on from a destination tombstone if higher, and a destination tombstone's lock is kept. Under agentfs's lock, through transfer.py's journal (`kind: "note"`): both records must be readable (a corrupt one refuses); the text staged as `.t-<op>.md`; the destination's entry written before the file lands; a move hides the source (`.t-<op>-gone.md`) then publishes by one no-replace rename; history copied by version name; the source tombstoned. Recovery rolls back until landed, forward after. Combine keeps the first note named (or a new name), adds each other under a `## Topic` heading, ORs taint and lock, saves each other's last text as a version and tombstones it; it takes one `--rev` and one `--was` for each note, as the person was shown them, and refuses when one is not so now. Widening (into Communal, out of a quarantined agent or any agent when the list is unreadable, a tainted note) refused without `confirmed`, checked under the lock. Undo tied to digest and rev. One audit line each (`note_move`, `note_copy`, `note_combine`, `note_undo`): ids, name, sizes. Only the person: the orders guard's `NOTE_WORDS`. |
| `communal_import.py` | M15: rules, defaults and skills imported into Communal from a folder laid out as Export writes it, and Undo; `agentvoice agents import communal DIR [--confirm TOKEN]`, `import-undo OP`, `import-history`. `plan()` is a dry run that writes nothing: every file it would write, a diff per text, each skill new/same/clash, the agents reached (those that take Communal), the agents whose own skill hides one, the ignored entries, every problem (a link anywhere, a special file, a text over its budget, a skill over the bounds or with a problem, a reserved name, more than 20 skills, a clash: nothing is replaced), and a token over what was read and what it replaces. `commit()` re-reads under agentfs's lock, checks the token, and runs one record (`kind: "import"`) through transfer.py's journal: old and new bytes of each text in `agents/.transfers/<op>.d/`, skills staged as `.t-<op>-a-<name>` and published by no-replace renames, texts written with a version named for the op. Recovery rolls a `begun` record back (only what still hashes as imported; a hand-edited text leaves it `stuck`) and finishes a `published` one. `undo()` only while every skill and text is as imported; itself one record. Audit: `communal_import`/`communal_import_undo` (op id, size) and one `skill_import` per skill. Only the person: the orders guard's `FOLDER_WORDS`. |
| `transfer.py` | M12: moving and copying a skill between Agent Voice's own folders (agents and Communal), and Undo. Only the person moves anything (the pages and `agentvoice skills move\|copy\|undo`; no agent tool; the orders guard asks an agent that runs them). One transfer under agentfs's lock: anything left unfinished settled first; the source read whole by descriptor with no link followed, within the bounds every skill keeps (64 files, 2 MiB, 256 KB a file, a SKILL.md `parse_skill` accepts) and hashed; a journal record (`agents/.transfers/<op>.open.json`, inside the orders guard); the folder staged in the destination's skills folder (`.t-<op>`) by its descriptor; the source hashed again; a move hides the source (`.t-<op>-gone`) and then publishes by one no-replace rename (never in two places, at worst in neither for a moment); the history travels; the record finished (`<op>.json`, 100 kept). `recover()` finishes a published record and rolls back any other; the daemon calls it at start before any agent is built, and on its poll without waiting for the lock. Undo is tied to the digest: a move goes back only while the destination is unchanged and the source free of that name; a copy or an import is taken back only while it is unchanged and (a copy) the original still is too. One audit line each (`skill_move`, `skill_copy`, `skill_undo`): ids, name, size. Since M13 the journal is shared with notes: a record's `kind` sends it to notemoves.py for validation, settling and undo; `working()`/`busy()` mark a transfer or recovery in progress, so notes' own settle-before-read stays out of it; `history(kind=)`. Since M15 `kind: "import"` goes to communal_import.py the same way. |
| `crew_links.py` | M8: crew links and quarantine, pure. `parse_links`/`parse_quarantine` (unreadable → None and why), `Crew` (`abilities`, `allows`, `asks_first`, `reach`, `reached_by`; none out of quarantine, only ask/delegate into it), `everyone(ids)` for "Link everyone as before", `refusal()` with audit codes `no-link`, `quarantined`, `crew-unreadable`; M20 `search_refusal()`, its form for chat search (no target: unreadable or quarantined only). `QUARANTINE_BRIEF_MAX` 1000. M9: `check_write()`, what the Crew map may save (stricter than reading: no id nobody has unless that link or quarantined id is already saved, nothing out of a quarantined agent, only ask/delegate into one), run by `agentvoice crew check` (`collab.cli_crew`: one JSON line on stdin, JSON verdict on stdout, settings read from disk, nothing written). The Crew map page mirrors it; `test_crew_links.py` runs the page's JS against it in node. **Application agents** (G1 items 16-18): `Crew` is handed `apps` (approved) and `held` (present, not approved); a link into an approved one carries only `INTO_APP` (ask, delegate), a pass or message to one is refused (`application_line`), a link out of one counts for nothing, and a link into or out of a held one waits and comes back on approval (`is_application`; unreadable sets close). `LINKS_MAX` 704, `APPS_MAX` 64. Teams (`crewTeams`) grant nothing and are not read here. |
| `audit.py` | `audit.record()` takes only typed fields (ids, names, integers); a bad value is written as "?". A test AST-walks every call. Since M16 the kind `permission` (written by the hook: tool name by pattern, decision, how, level, each from a fixed list; never an argument or a path) and `wait_s`, which gives up on the lock rather than wait. M20: kinds `chat_search` / `chat_read` with `scope` (off/own/all), `hits` (a count) and `chat` (a 16-hex id); never the query. Kind `talk` (a Talk on a chip, with its refusal code) and `app_refused` (an application agent stopped: id, who asked, one of `APP_REFUSALS`, the fixed codes for the init check, the hook's init gate and the launch; never the names the CLI reported or a path). `is_refusal`; a refusal's line waits at most `REFUSAL_WAIT_MAX_S` and is said on stderr if still unwritten. |
| `launch_extras.py` | M17: an agent's extra flags and environment variables, **checked at launch in the adapter** (`checked`, `checked_env`, `popen_env`), never only on the page. A denylist per program written three ways: exact names read off `claude --help` 2.1.330 and `codex exec --help` 0.171.0, each with its category (`level`, `hooks`, `config`, `mcp`, `tools`, `skills`, `dirs`, `prompt`, `session`, `stream`, `own`, `model`, `writes`, `elsewhere`, `exits`); words that put any flag's name in a category (`permission`, `hook`, `mcp`, `tool`, `dir`, `prompt`, `session`, `format`, `key`, `token`…); and shapes (every element a flag on its own: never a bare word, never `--`, one short flag per element, `--no-X` judged as X, a prefix of a refused name refused). Only Claude Code and Codex are passed any (`PROGRAMS`); a refused one raises `LaunchRefused`, whose words name the flag and never its value (`failure` kind `refused`). Environment names: a denylist of exact names, prefixes and suffixes (PATH, HOME, LD_*, PYTHON*, NODE_*, XDG_*, the proxies, *_BASE_URL and other addresses, CLAUDE_*, CODEX_*, AGENTVOICE_*, BASH_*, GIT_*…). `agentvoice agents flags check PROGRAM` (one JSON line on stdin) and `agentvoice agents env ID list|set NAME|unset NAME|clear` (a value on stdin; names only ever printed). |
| `agent_manage.py` | M17: Duplicate and Reset to defaults, the settings-entry half (agentfs does the folders: `duplicate_folder`, `reset_folder`, `undo_reset`). `duplicate_entry`: a new id and wake phrase, switched off, at Ask, no tool switched on, no extra flag or environment variable, every restriction the original has kept (a tool or skill off, notes denied, collaboration off/ask, work refused); a quarantined agent, or any while the list cannot be read, is not copied. `reset_entry`: id, wake phrase, name and switch kept, everything else a new agent's; the old folder and entry go to the trash first so Restore (or Undo) puts it back. `agentvoice agents duplicate ID | reset ID --line | unreset NAME`. |
| `stats.py` | M21: the Overview's numbers. `record_turn(agent, kind, turn_id, wake_to_reply_ms=, transcribe_ms=, reply_ms=)` (once per random turn id; `kind` from `TURN_KINDS`; the wake figure only for `wake`), `record_wake(how)`, `record_rejection(stage)` (`second-check`: a name heard and turned down; `confidence`), `record_limit_hit()`, `record_answer(program)` (M26: a turn that said something and did not fail, by adapter name from `ANSWER_PROGRAMS`, for About's "has answered a turn here"): each a locked read-modify-write of today's file, atomic, never raising (False instead), a damaged file replaced, a link not followed; pruned past 90 days (day-named regular files only). Waits are fixed-bucket histograms with n/sum/min/max; `quantile` interpolates in the bucket and stays within min..max. `summary(days)` (today and the range, every timing with its count, `None` for no data) for `agentvoice stats`; `clear()`. `memory()`: the daemon's RSS and, apart, the sum over its descendants. The daemon calls it only through `Daemon.keep_stat` (reads `Config.keep_stats()` each time), `note_wake` (after each `feed_wake`), `count_turn` (end of `answer()`, from the turn's clock: `kind`, `woke`, `whisper_ms`, `voice_end`, `first_audio`) and `count_limit_hit`; an AST test holds what those calls read. |
| `runinfo.py` | M16: the Advanced tab's read-only view (Agents → Advanced). `redact_argv` (secret-named, header and environment flags, `-c key=value` whose key names a secret, key-shaped words, known key prefixes anywhere, bearer tokens, a URL's password and query; the session id stays); `Ring`, the daemon's per-agent log ring, whose `add` types every field (kind, seconds, tool names by pattern, `failure.KINDS`, the `sessions` changes) so no text fits; `record_for` (one adapter's record); `write`/`read` of `$RUNDIR/runinfo.json`; `view` (the published record, given vs seen servers from `tools/live.json`, the agent's `permission` audit lines) for `agentvoice agents runinfo ID [--json]`. |
| `speech_text.py` | Markdown → speakable prose, sentence boundaries, code blocks → "Code omitted", `safe_for_terminal`, `as_prompt`; `pass_command` ("pass/send this to NAME …") and `is_take_over`. Since M4 the **command table** (`COMMANDS`: id, phrases, effect, the positions it may sit at, the in-sentence phrases, CLI equivalent, the fixed sentence said when it fires inside a sentence) and **`find_command(text, mode, names)`**: the rules from before M4 first (`exact`), then a command at the start or end (`edges`) or in its own clause (`clause`), with the never-fires rules (an object after it, a negation, quoted or reported speech, a question, two commands). |
| `voice_commands.py` | `agentvoice commands [--json]`: the table, which positions each mode allows (`mode_positions`, M24) and each enabled agent's wake phrase, from the settings. The Conversation page lists commands from it. |
| `cards.py` | **Approval cards** (M7). `Desk`: the daemon's cards, posted, shown, answered once (`_finish` under one lock); silence, expiry, a stop, a hung-up asker or a lock is no. `Listener` on `cards/cards.sock`; `Verifier`: an asker must descend from the daemon; an **allow** counts only from a process whose parent is the live Omarchy shell (exe `quickshell`, `-p $OMARCHY_PATH/shell`, not descended from the daemon), whose stdout (`pending`) or stdin (`permit`) is a pipe that shell holds, carrying the card's one-use nonce and digest, while unlocked. A failed allow **denies** the card. `ask()`: the hook's client, which checks the listener is its own ancestor. CLI `cards.py show [ID]` / `answer ID VERDICT` (nonce on stdin). `LOCAL_DESK` in the daemon. ET: `Desk.talk` (the popup's Talk, `agentvoice talk-to`), taken as an allow is: only from the live shell's popup (`Verifier.panel`) while unlocked, then the daemon's `on_talk` (`Daemon.request_talk`, `talk_refusal`); refusals by code (`not-panel`, `locked`, `off`, ...). Security-critical. |
| `permission_hook.py` | Claude Code **PreToolUse hook**. Posts the card to the daemon over `cards/cards.sock` (M7; `ask_card` → `cards.ask`, or `LOCAL_DESK` in-process) and waits on the same connection. Levels: `ask` / `edits` / `trusted`. Fails *closed*; hook settings use `onFailure: "block"`. Crew rules: notes reads allowed, notes writes asked at Ask and refused when `notesWrite` is deny; collaboration tools pass (the daemon asks). Loading the agent's own skill is a read. **Found tools** (M10, `detected_refusal`): a call to an MCP server that is not Agent Voice's own is refused unless this agent's switch for it is on now (read fresh; unreadable settings, an agent not configured or on another program, any failure: refused), before any grant; one that is on is asked below Trusted. **Orders guard** (`orders_write`, 92c71ff): see section 8. Since M16 each decision that is not simply a free tool gets one `permission` audit line (`_record_decision`: agent, tool name, allow/deny, how — asked, unanswered, refused, level, chat, failed — and level), written after the decision is on stdout, outside main()'s catch and inside its own, with a half-second lock budget; `_HOW` is set where decide() and _ask() reach a decision and read only by main(). M20: `CREW_CHATS` (`chats_search`, `chats_read`) pass at every level, as reads (the daemon decides which chats); a direct read of the saved-chats folder (`_saved_chat`: Read, Glob, a Grep rooted there or whose pre-search would read a chat file, a link into it) is asked below Trusted, as another agent's folder is. **The app gate** (E2a onward), first in `decide()`: `_app_gate` reads the hook's argv (program, id, caller word, fingerprint; `=person` is `PERSON_CALLER`) and `Config.agent_by_id` fresh on every call, so a caller that is absent, malformed or nobody, an agent not approved now, or a fingerprint other than the launched one denies every tool, the free ones included. Then `_init_verdict` (HPC: asks the daemon over `init_socket()` whether this turn's init passed; `before-init` / `init-unasked` deny), `tool_name_refusal` and `skill_refusal` (only what the manifest gives, by the names `appagents.skill_delivery` gives), `exclusion_refusal` (`exclusions.judge`), `reach_refusal` (a called agent never reaches saved chats, other agents' folders or the crew folders), `plugin_copy_write_refusal`. With a caller: lower-wins one way (`_caller_level`, `_lower`; no project folder widens edits, no chat grant counts), then `undeclared` / `declared_edit` before the level (a shell change is a card every time). Security-critical. |
| `shell_reader.py` | What a shell command runs, for the hook: a small parser of the shell's grammar (`read`), each simple command as plain words for the text checks (`plain`), and `unclear`, which asks about any command that names Agent Voice's program, modules or folders and is not one read there as harmless (`HARMLESS` lists what is; a new verb asks until it is added). Standard library only: the hook imports it. |
| `appagents.py` | Application agent manifests: list, read, check, fingerprint; writes nothing and approves nothing. `load_all` → `Listing` (each `AppAgent` valid or refused with reasons; `CEILING` 64), every file opened component by component with O_NOFOLLOW (a link or hard link refuses), checked against `SCHEMA` and `manifest_problems` (reserved ids and names; `edit_path_refusal`: a declared edit path may not leave home, enter a hidden folder or reach Agent Voice's folders or anything `runs_code` lists). The fingerprint is `tooldetect.fingerprint` over manifest, instructions, every skill file and the Claude Code folder looked in; `approval_refusal` / `is_approved` compare it with `appAgentApprovals`, "" never counting. `skill_delivery` (`SkillDelivery`: what a launch gives, keeps and switches off; only Claude Code takes skills), `skill_runs_things` (a SKILL.md whose front matter could run something is refused, fail closed). Support tables: `RULES`, `empty_table`, `table_problem`, `needed_rules`, `backend_refusal` / `program_refusal` (no table, a malformed one, or a needed rule not "enforced" refuses, naming the rule). |
| `exclusions.py` | The excluded-paths matcher (E3a), asked by the hook for an agent whose manifest has `excludedPaths`: `judge(tool_name, tool_input, ignore_file, cwd)` → `Verdict` (refused with the rule and pattern). Built-in rules always on (`builtin_rules`: the hook's `_is_secret` as floor, `/proc` and `/dev/fd`, sign-in folders, account registries, Agent Voice's own folders), the ignore file only adds (`!` or anything unreadable refuses every call); a hard-linked file refused; a path judged as written, at every link hop and where it ends, without regex, under `PATH_BUDGET_S`; searches and listings judged by what they would reach (`judge_content_search`, `judge_glob`). A tool outside `JUDGED_TOOLS` is refused. |
| `announce.py` | M27: agents speak up when background work finishes. `Event` (agent, `source` crew/background, `key`, `status` completed/failed, `text` for background only, `label`/`other` the daemon's names; `problem()` refuses a forged or malformed one); `fixed_line` (background with no words: "My background task has finished."; a crew event has none, it starts a turn with `FINISH_PROMPT`), `handoff_text` (the notification that stands in for saying a hand-over: `Daemon.show_handoff`, `Runtime._shown_handoff`; not shown, or an endpoint host, and it is said, and unheard still refuses), `notification_text` (fixed words around the agents' names, never model text: it goes in `notify-send`'s argv), `hud_note`, `spoken_part` (`speech_text.make_speakable`, at most `SPOKEN_MAX` 300, cut after a sentence else at a word), `what_is_said` (spoken, kept for the chat). `Announcer`: thread-safe queue; `offer` (dedupe by agent+source+key for `SEEN_KEEP_S`, `QUEUE_MAX` 16), `next_due(ready)` (FIFO, `RATE_S` 120 per agent, an agent's lines keep their order, `ready` says go/wait/off/gone), `expired` (`STALE_S` 300; crew `CREW_STALE_S` 1800, and `RATE_S` holds no crew event), `take_all`, `drop`, `may_notify` (same rate). `notify()` (`notify-send --app-name=Agent Voice -- TEXT`, stdin closed, 5 s, never raises: "missing"/"failed"), `silenced()` (`omarchy-shell notifications isDnd`, then `$XDG_STATE_HOME/omarchy/notifications/quiet.json`; no file off, unreadable on). |
| `mic_floor.py` | Multi-agent M3: the mic floor, pure on an injectable clock. `MicFloor` (`holder`, `until`, `pinned` for the Guide, `gen`, `why`, `last`; `start`, `touch`, `end`, `address(agent, how, expect=None)` with `how` in `HOWS` and nothing else, `gone`, `woken` for the card mark), `recipient(named, woken, confirmed, holder)` (M7's five routing rules: one agent or None, never two) and `pick` (who `open-mic on` with no agent opens it for: last holder, else last spoken to, else main). One re-entrant lock makes each method atomic. Imports nothing of the daemon. |
| `hud_cards.py` | Multi-agent M1: one card per agent with a reason to be on screen, and `floor`, for every unlocked payload (contract: `tests/test_hud_contract.py`, fixtures in `tests/fixtures/hud/`). Pure: `Daemon._cards_and_floor` hands it a `Record` per agent (its words, whether they are stale, `waiting`, `working_for`, a tool started) and a `Mic`, and the card order last published (cards keep the order they arrived in, D2). Owns `CARD_STATES`, `MARK_KINDS`, the card's `cut` flag (M6: its exchange was talked over; not a reason to list a card, false when stale), `CARD_TEXT_MAX` (1,200, newest end; 600 for a message) and `strip_for_lock`, the locked payload's allow-list (`muted`, and `live` as ids and states). M4a: `approval_marks` (per agent, the oldest pending card's id and a count) and the id shapes `APPROVAL_ID`, `MESSAGE_ID`, matched whole; a mark with an id of any other shape is not drawn. |
| `readout.py` | M3, bug B: the readout's kept reply (`last_reply`), when both lines clear and stay cleared (`gone`: lock, agent or chat switch, `KEEP_S` 600 s idle), and the 4 s preview. Pure, on an injectable clock; `Daemon._compose` calls it for every unlocked payload. |
| `sessions.py` | M2, bug I: the pure rule for whether a conversation survives an adapter rebuild (`carry`, `spec_changes`, `why`). |
| `crew.py` | Multiple agents: `Persona` (own adapter/session/voice, plus `task`, `saved_conversation`, `turn_id`, `answering` for collaboration), `route()` picks who was addressed by wake name; multi-agent M7b: `WINDOW_MISHEARD`, the names measured to be misheard inside an open window even with the names in Whisper's prompt, and `window_name_problem()`, the fixed words for one. With extra agents, each turn runs on its own thread. |
| `chats.py` | Saved conversations (opt-in `saveChats`), 0600, `index.json`. Shared chats (Phase 15): `owner`, `participants`, `shared_with`, per-speaker `sessions`; `may_replay`, `may_continue`. CLI includes `may-continue`. M18: `delete_all` (only `<id>.json` files and their temporaries directly in the folder; a link removed as a link, never followed or counted; the index rewritten with `purged`), `delete` remembers the id an hour in `deleted` and then, since multi-agent M10, its time in `deleted_before` (a turn is not bounded by an hour), and `record(began=)` refuses a turn that began before either (or, for a chat whose file is gone, before `deleted_before`) (the daemon passes the time the turn was sent), so a save in flight never restores deleted history; `stats` (lstat, creates nothing); `search` (the `find` scorer, `score()`, with the last word also a prefix; every chat or one agent's). `rename ID` with no title and `search` read stdin. M19: `instant_title` (the first-sentence title, stored at creation), `renamed` (set by `rename`), `auto_title` / `summary` / `named_for` / `named_at` (`set_name`, which never touches `title` and never recreates a deleted chat); `user_renamed` (the flag, or a title that is not the instant one: a rename from before M19 or by an older build) and `display_title` (rename > written name > first sentence), which is the index's `title`; `score()` counts every name as a title and the summary at 1.5; `parse_query` / `parse_date` / `agent_matches` give `search` its `agent:`, `before:`, `after:` filters (an unreadable one is reported, `left out:` on stderr). M20: `search(may_see=)` judges each chat (index entry, then file) before any filter, score or count; `expired(retention)` is what the next prune would delete (`_doomed`, shared with `prune`). M27: an exchange may be `kind: "unprompted"` (no transcript; what an agent said by itself), shown "NAME (unprompted)". |
| `chat_search.py` | M20: chat search as an agent tool, the daemon's side. `scope()` (settings unreadable → `unreadable`; `crew_links.search_refusal`: crew settings unreadable or quarantined; `off`; else `own`/`all`), `visible()` (the `may_see` for `ChatStore.search`: `own` = `chats.may_replay`, `all` = every chat; never one `ChatStore.expired` lists), `answer()` (no work another agent asked for (`for-agent`); the first check; `saveChats` off = no saved chats; the search or the read; the last check with settings read again, the turn still live, every chat reloaded and judged under both readings; one audit line and one journal line of numbers). What is handed back: `search_text` / `hit_text` (id, title, dates, speakers, summary, a snippet, quarantined speakers marked; `HITS_MAX` 10), `read_text` (fenced, `READ_MAX` 8000, where to go on). `plain()` strips control and format characters. |
| `chat_names.py` | M19: names and summaries. `mode()` (owner only with saving on and readable settings), `due()` / `pick()` (quiet `IDLE_S` 120 s, used within `FRESH_S` a day, `named_for` != `updated`), `Budget` (`PER_HOUR` 10, seeded from the index's `named_at`), `refusal()` (off, locked or undetermined, unreadable crew settings, quarantined owner, owner gone, no program, a different program from the chat's, a backend `try_it.backend_refusal` refuses, busy), `prompt()` (fenced, first exchange plus the newest, `TRANSCRIPT_MAX` 6000), `parse()` / `clean()` (control and format characters out, caps 60 / 160), `make_side()` (level ask, `no_tools`, `ephemeral`, no parts or instructions, not spoken). The daemon's half is `Daemon.name_chats` (the idle poll, below the listening gate, every `LOOK_EVERY_S`) and `_name_one` (a thread; journal gets seconds and lengths). |
| `eager.py` | Transcribes at pauses while the person is still talking. |
| `barge.py`, `headset.py` | Barge-in: VAD plus an echo-calibrated gate; only works on a headset. |
| `crosscheck.py` | Vosk + Whisper must both hear the wake name; M22: the three wake decisions, why "both must agree" cannot run (`BLOCKERS`), and the hold (`Agreement`). |
| `noise_floor.py` | Adaptive gate: room floor median + `gateMarginDb`. M23: `rise_db_per_s` / `fall_db_per_s` on the running floor, set in place by `set_rates()` (bounded by `RISE_BOUNDS`, `FALL_BOUNDS`) from `Config.gate_rates()` (`gateRiseTenths`, `gateFallTenths`; unreadable → 0.5 and 3.0); `SPEEDS` is the page's slow / normal / fast. |
| `narration.py` | "Progress talk": fixed-table sentences from the agent's real tool events. Never model-written. |
| `chimes.py` | wake / heard / done sounds. |
| `failure.py` | Classifies agent errors (limit, auth, network…) without repeating their text. |
| `agents_panel.py` | Writes Omarchy Agents-panel records; "Working for Theo" during a task. |
| `desktop_mcp.py` | Stdlib-only MCP stdio server `agentvoice-desktop`: window/workspace/editor/browser tools via Hyprland. `servers()` returns its entry; `serve(handler=)` is shared with crew_mcp. Enabled per agent by `tools_for`. |
| `omarchy_skill.py` | Generates the Omarchy skill from `omarchy commands --json` + `hyprctl binds -j`. |
| `agentvoice_skill.py` | M14: generates the two Agent Voice skills, **explain only** (question 7), each fact in one of them: `agentvoice` (working by voice) and `agentvoice-guide` (features, pages, every setting; its words are `templates/agentvoice-guide.md`, by hand, each page and control held to the QML by a test). `skillscan.builtin` lists them on the pages. In `agentvoice`: the command table (`speech_text.table`: every phrase, effect and where it counts, the mode now in force), each agent's wake phrase (as escaped JSON strings; a phrase that is not plain words is left out), and in the guide every setting with its page (label and first sentence from `manifest.json`, page from the `put("key"` calls in `pages/`), what an agent cannot do itself (a terminal handoff ends the turn it is said in), the `agentvoice` commands to *suggest* (never run), and the files from `paths.py`. **Never teaches** what the orders guard asks about: `forbidden()` matches every fragment the guard matches on a command (card answers, passes, skill and note moves, folder writes, the guarded folders) plus `permit`, `bar set`, `shell.json`, and `build()` writes nothing when the text holds one; a command whose terminal form the guard asks about (`agentvoice pass …`) is not printed as the person's way. At most 20,000 characters (the settings notes are cut shorter before anything is refused). `stale()` is a hash of the generator, `speech_text.py`, `manifest.json`, the page files, the wake phrases and the mode, kept per file while its size and mtime stay. The daemon builds it in `reconcile_extras` (`_refresh_agentvoice_skill`; a refused build is said once and not retried until an input changes). Delivered per agent by `agentfs.plugin_dir` beside `omarchy` (Claude Code, whatever the Omarchy switch says) and as one index line, ≤160 characters, in `skill_text` for the other CLIs; an endpoint gets nothing. `agentvoice` is a reserved skill name. `python daemon/agentvoice_skill.py show|build`. |
| `guide.py`, `tour_mcp.py` | The Guide: a temporary agent that talks the tour through. `guide.py` is its route, its instructions (`templates/guide.md`), what it is equipped with and its session; `tour_mcp.py` is its one server (`show`, `targets`, `clear`, `offer`, `guide_search`). |
| `guide_search.py` | The Guide's own search, behind `guide_search(words)` on `tour_mcp.py`, since no Claude agent has Glob or Grep. Words in, up to four short passages out, from a list of files written in the code (`GUIDE_FILES`: README, the application agent guide, the manifest's setting descriptions); `install.sh` copies them beside the installed daemon. |
| `endpoints.py` | Endpoint helper CLI: clean URL, list models, test, keys, reasoning text. M26: `probe_local()` (`endpoint probe-local`): `GET /v1/models` on 127.0.0.1:11434 (Ollama) and :8080 (llama.cpp), no proxy, no redirects, no key; About's Look. |
| `diagnostics.py` | M26, About: `about()` (the plugin folder's commit and branch beside `read_stamp(DATA_DIR/app)`, which reads install.sh's VERSION tolerantly: line one as always, then `commit=`, `branch=`, `installed=`; `compare()` asks git whether the daemon files differ between the two); `report()` (Copy diagnostics: settings shown only by kind through `settings_summary`, journal lines only when they fully match a `STRUCTURAL` shape, read with `-o json`, each `\r`/`\n` piece judged alone; home collapsed, keys masked last); `copy()` (wl-copy on stdin, its pipes to /dev/null); `update_check()` (one `ls-remote` of the tracked remote, or origin, or none); `backends()` (each backend not found / installed / answered, the last from `stats.record_answer` only). git runs with `core.fsmonitor=`, `protocol.ext.allow=never`, no prompts. |
| `keybinds.py` | M26, Other settings → Keys: every `o.bind(...)` in bindings.lua whose command starts `agentvoice`, checked against `hyprctl binds -j` (a Lua binding is matched by keys and description; an `exec` one by its argument); talk + talk-end on one key is one "Hold" row; a key something else also runs on is a `clash`. `--taken KEYS` is the installer's check, `--clashes` its warning. Read only. |
| `voices.py` | Voice library: fetch (sha256 vs models.lock), sample, remove. `sample` reads a minute in a voice that is on disk; for one that is not it plays `samples/<voice>.ogg` (`clip_for`, `play_clip`: PyAV decodes, sounddevice plays), about ten seconds of that same voice saying `PREVIEW`, and never another voice's. `bench/render-samples.py` records them from models checked against models.lock; `tests/test_voice_samples.py` fails when the folder and the voices `Settings.qml` offers differ. |
| `supertonic.py` | The second speech engine: Supertonic 3 through sherpa-onnx, ten voices (`supertonic_m1-high` … `supertonic_f5-high`, `paths.SUPERTONIC_VOICES`) as speaker numbers over one shared model (`engine()`, weakly held). `SupertonicVoice` stands in for `PiperVoice` inside `runtime.Speaker`; `spoken()` writes numbers and symbols as words first, because the model misreads digits (FINDINGS §59). `runnable()`/`usable()` decide the fallback to a Piper voice. `voices.py` fetches and unpacks its archive; `install.sh` does the same when a Supertonic voice is configured. |
| `verifier.py` | Train/load a personal wake verifier. |
| `monitor.py`, `wake_test.py`, `wake_auto.py` | Live wake scores; "say it ten times" test; automatic test with synthesized clips. |
| `appsettings.py` | An application agent's settings file (`load_page`, untrusted until checked) and the person's choices, sealed in `DATA/app-agents/<id>/choices.json`. Broken or hand-changed choices stop the agent. |
| `apprules.py` | The one judge of the rules the person sets for an application agent, and of the shared "never touch" list. It only narrows; what it can't read or doesn't know it refuses. |
| `appschemas.py` | The format 2 schemas held as text, because the installed daemon has no `docs/`. Equal to the files in `docs/app-agents/` (tested). |
| `apptools.py`, `app_mcp.py` | Agent Voice's own tools for an application agent: `apptools` registers them, decides who is due one and answers the call in the daemon; `app_mcp` is the stdio server, which decides nothing. |
| `appindex.py` | File search for application agents: a boxed helper with no network reads the files, and every answer is judged again as it is given. No box, no search. |
| `appasks.py` | `ask_app`: one application agent asks another its approved manifest names. Only the tool; `crew_links.asks_refusal` judges. |
| `appproposals.py` | `settings_propose`, "Change it by talking": the agent proposes values, a card shows before and after, and only the person's yes writes. |
| `appservices.py` | What the daemon runs for application agents (index, watches, opening files): each registers one object with `start`, `poll`, `locked`, `stop` and so on. |
| `appturns.py`, `appactivity.py` | A turn noted as it goes by: what it did and which files it wrote, for the services and for the newest 40 lines on the agent's page. Never evidence for a decision. |
| `appreport.py` | What `agentvoice app list --json` says of an agent's settings, rules and whether it would start. Reads only; what only the person may see needs `--page`. |
| `app_open.py` | Opens the picture or page an application agent just saved. |
| `appwatch.py`, `appwatch_local.py`, `appwatch_sessions.py`, `appwatch_windows.py` | Watches, which only look: the list and its engine, then this machine's state, the programs' own session records, and window pictures, which are kept nowhere. |
| `callerword.py` | The caller word (`=person`, an agent's id, or `ASKER+ORIGIN`): the one place it is taken apart. |
| `hold.py`, `held_settings.py`, `held_report.py` | Hold and show: an added power the person didn't confirm on Agent Voice's own pages doesn't count until they do. The record, which settings are powers, and what the pages are told. |
| `focused.py` | How an application agent on Antigravity is described: held to its folders, told the rest. `DISCLOSURE` is what the person is told of it; nothing in it is called enforced. |
| `agy_sandbox.py`, `agy_guard.py` | The closed box an application agent runs in on Antigravity, and the allow-list hook and checks that run inside it. No box, no start. |
| `glob_reach.py` | Whether a listing could return a file from a private folder, for the hook. |
| `mentions.py` | An `@path` in a prompt made plain text again, since Claude Code reads those with no tool call. |
| `guide_points.py` | What the Guide may point at and offer, and the one place its pointing is judged. |
| `native_libs.py` | Loads Vosk without letting its old libstdc++ answer for the system's. |
| `templates/agent/{role,personality,instructions}.md`, `templates/communal/{rules,defaults}.md` | Seeds for new folders; a leading `<!-- -->` comment is never sent. |
| `vocab.txt`, `agentvoice.toml` | Default custom vocabulary; fallback config. |

### 4.3 Backend adapters (`daemon/adapters/`)

The contract (`base.py`) is `Adapter.send(text, session_id)`, which streams
`Chunk`s. Each adapter also implements `prepare()`, `cancel()`, `models()`,
`efforts()`, `posture()` / `guards_permissions`, `why_unavailable()`, and
`preamble()`. `feed()` hands the prompt over on **stdin, never argv**.
`Watchdog` kills hung turns (and is poked while a collaboration question
waits).

**Quiet is not hung** (multi-agent M10). `Watchdog` has two limits: `idle_s`
with nothing in flight, and max(`idle_s`, `work_s`) while something the turn
started has not finished. What is in flight is a set keyed by id, filled by
`begin(id)` and emptied by `end(id)`: Claude Code's `Chunk(activity=…)` /
`Chunk(tool_done=…)` through `watched()`, Codex's every `item.started` /
`item.completed` whatever its type through `codex.watch_item()` (not the
progress-talk list). A delegated task (`unattended`, set by the daemon per
turn from `p.task`) runs under the working limit from its first line,
because the stream may give no signal at all: Codex's image call writes no
item (`tests/fixtures/quiet/codex-image.json`). No child process or CPU time
is read as work, and every case ends at a number of seconds. `quiet_for()`
is the elapsed silence; `Adapter.quiet_for()` returns it only while a turn
runs with something in flight, and the card's `quiet` mark reads it
(`Daemon._quiet_marks`, redrawn by `_watch_quiet` every 5 s). `hung_error()`
says which limit was reached, and `failure.py` speaks it: `hung` (idle),
`hung_work` (a step was open: `fired_open`), `hung_task` (a delegated task
with nothing seen in flight; no step is claimed). Only Claude Code and Codex have two limits (`watches_work`,
from their recordings); Gemini, Antigravity and Copilot keep one, and
runinfo's `timeouts` carries `work_s` only for the first two.

**What is running** (M16): `launch_argv(session_id)` is the command line
the next turn would start, from the adapter's own `_argv` (Gemini's and the
shared CLI adapter's were split out of `send()` for it; an endpoint has
none; since M17 it holds the extra flags too, or the refusal); every adapter notes the argv it really handed Popen as
`last_launch` (`_launched`), `launch_running()` says whether that process
lives, `handed_servers()` lists the MCP servers its next process is given
by `_argv`'s own conditions, and `prompt_channel` says how the request
reaches it. `runinfo.record_for` reads only these.

**How it is launched** (M17): `extra_args`, `extra_env` and `resume` on the
base, set by the daemon between turns (`Daemon.apply_launch`, from
`Config.launch_for` and the env file), and `idle_timeout_s` (the hung-turn
limit, read by each turn's `Watchdog`; an endpoint keeps its own). Claude
Code appends `_extras_argv()` at the end of its argv and Codex straight
after `exec` (so a flag left wanting a value meets one clap refuses, never
`resume`); both pass `env=_popen_env()` to Popen. Each check raises
`LaunchRefused`, which `prepare()` swallows and `send()` turns into one
error in our own words; no process starts. A changed flag or variable lets
the idle process go, as a tool switch does. Resume off is the daemon's:
every turn is sent with no session, the session is dropped (and its
"allow all in this chat" revoked) when the turn ends, and a continued chat
is replayed rather than resumed.

**Application agents** (E2a onward). `adapters.load(caller=, fingerprint=)`
sets `Adapter.caller` (`=person` or the asking agent's id) and
`app_fingerprint` before anything starts. Each adapter answers
`APP_SUPPORT` (the shape `appagents.RULES` gives: for `person` level,
tools, fullGuard, excludedPaths; for `callers` also callerLimit,
declaredChanges, noCrewOut), each rule "enforced" or "refused: <reason>",
flipped only with a recorded turn. Claude Code enforces every rule for
both. Codex (`_WHY`), Gemini, Antigravity and Copilot
(`COPILOT_APP_SUPPORT` in `cli_agent.APP_TABLES`; any other template has
none) refuse every rule, each with its reason. The endpoint adapter has no
table (the base's `APP_SUPPORT` is None) and is refused whole.
`runtime.app_launch_check` judges this at every launch. `where_line`
(base.py) is the preamble's last piece (`where`) for an agent that declares
edit paths: what `~` is, its working folder and those paths, quoted, plain
characters only (`where_path`). `KILL_CODES` (-15, 143, -9, 137) tell a
signal's end from a failure; `cut_short_error` names a kill nobody here
sent.

Claude Code for an application agent: the hook on every tool at every
level (never `TRUSTED_MATCHER`), its command carrying id, caller and
fingerprint; `--setting-sources ""` (none of the person's settings files)
beside `--strict-mcp-config`; `--tools` from `APP_BUILTINS`, every other
`APP_KNOWN_BUILTINS` name also denied; its built-in skills off but those
named (`APP_PROGRAM_SKILLS`); auto-memory and the cross-session messaging
socket off (`CLAUDE_CODE_HARBOR_KITE=0`, `_popen_env`); a folder from
`runtime.app_work_dir`. Each turn's init is judged (`_init_refusal`: the
version against `APP_RECORDED_CLI`, every list against the `APP_RECORDED_*`
sets and the manifest, an instruction file near its folder, the socket). A
refusal is an `AppRefused` / `Refusal` carrying an `audit.APP_REFUSALS`
code (`cli-unrecorded`, `cli-changed`, `init-unreadable`, `init-style`,
`init-server`, `init-plugin`, `init-agent`, `init-skill`, `init-tool`,
`init-command`, `init-directory`, `init-socket`, `init-session`,
`instruction-file`, `no-init`, and the launch's own, `session-unrecorded`
among them). A throwaway (G3) runs a session id Agent Voice chose: a
uuid4 made in `_spawn`, written with its settings folder to its signed
record (`runtime.record_app_session`, payload version `app-sessions/2`)
before `Popen` (no record, no launch: `session-unrecorded`), and passed as
`--session-id`; its pump is built with that id, and an init naming any
other is refused (`init-session`). `InitMarks` (`INIT_MARKS`) marks a launch
whose init passed, under a random token in its CLI's environment
(`permission_hook.INIT_ENV`, `INIT_SOCK_ENV`), and says yes to the hook
only for that process or one descending from it, by `SO_PEERCRED` and a
pidfd; `_init_moved` drops a warm process whose socket moved.
`reload_settings()` (the daemon's reload) lets the warm process go at the
end of any turn under way and is not a stop; `cancel()` is (counted in
`_stops`) and deletes a throwaway folder (`_let_go_of_scratch`) once every
process it started has ended (`_ended`: SIGTERM, 5 s, SIGKILL, 5 s); one
still running keeps the record for the start-up sweep.

**Prompt assembly** (`preamble()`, Phase 11), most stable first so prompt
caches survive: spoken style → communal rules → communal defaults → "About
you, NAME:" personality → instructions → skills index (backends without
skill loading) → Omarchy commands → roster of other agents (as information)
→ `where_line` (an application agent's declared edit paths).
Pieces come from `adapter.parts` (built by `agentfs.parts_from`); empty
pieces leave no header, so empty folders give the old preamble byte for
byte.

| Adapter | Notes |
|---|---|
| `claude_code.py` | A warm `claude -p` stream-json process. `--resume` (carried across a level or model change: `carries_session_across`, recorded in `tests/fixtures/resume/`); instructions via `--append-system-prompt-file`; the hook via `--settings` (full matcher below Trusted; at Trusted `TRUSTED_MATCHER`: Bash + edit tools, plus the browser when on); **`--strict-mcp-config` on every turn** (M10: otherwise `claude -p` also starts every server in the user's settings, the project's `.mcp.json` unapproved, and every plugin's; recorded in `tests/fixtures/tools/claude-strict-mcp.json`) and one `--mcp-config <0600 file>` (`base.private_config_file`, a random name) with desktop and crew servers and the found servers switched on for this agent (`detected_servers`); a CLI switched off is refused by `permissions.deny` `Bash(name)` / `Bash(name *)` in the hook settings (plain forms only: `sh -c` gets past, so "told, not enforced"); at Trusted the hook's matcher adds the found servers so a switch turned off reaches a warm process; the init event's `mcp_servers` kept as `live_servers`; the skills switched off for this agent where Claude looks (M11, `skills_off`) as `skillOverrides: {name: "off"}` in the same `--settings` (its Skill tool then refuses them, recorded; a bare name never touches the agent's own `agentvoice:` copy), and `--disable-slash-commands` (no skill at all) when those cannot be named (`skills_unknown`). `--plugin-dir` from `agentfs.plugin_dir`; `--no-session-persistence` for side turns. The only backend that can ask permission. **M27:** a warm process talks between turns: when a background command or helper it started finishes, the CLI writes `task_notification` and takes a whole turn by itself (recorded in `tests/fixtures/background/`). One `Pump` thread per process reads every stdout line from the first turn on: a registered turn's lines go to its queue, the rest to `Between`, which tracks `task_started` (`is_backgrounded`, not a helper's), `background_tasks_changed` and our own finishes (completed/failed), collects the unprompted turn's top-level text and hands an `Unprompted` to `on_unprompted` (set by the daemon) on a thread of its own; a turn with no finish before it is dropped. `--replay-user-messages` on every turn: a turn's lines before its own echo that belong to an unprompted turn (one due or under way) are held and read as that turn's, so the next turn never takes its `result` (the bug before M27: the background report was the reply to the next question). A finish a turn of ours began on and that got no turn of its own within `UNPROMPTED_GRACE_S` (5 s) was answered there. While background work runs, or a finish of it is still to be said (`Between.pending`), the idle let-go waits, up to `BACKGROUND_KEEP_S` (30 min) after the last turn; `background_running()` answers the same (a lock spares the process then). |
| `codex.py` | `codex exec --json`, `thread_id` resume; options before `resume`; carried across a level or model change (recorded; a model change makes Codex emit a warning `error` item, then answer). Crew server via `crew_mcp.codex_config` (`--guard` below Trusted); every server in its own `config.toml` not switched on for this agent gets `-c mcp_servers.<name>.enabled=false` (M10), read from the file at the turn (naming one that is not there stops Codex starting); `mcp_on` holds the digest of each approved definition (`tooldetect.spec_digest`), so one rewritten since the scan is disabled; a file that cannot be read whole (over 4 MB or 1000 servers, not TOML), or an unapproved server whose name `-c` cannot carry (a dot: quoting is refused too), stops the turn with the reason (`ConfigUnaccounted`); the skills switched off for this agent (M11, `skills_off`) as one `-c skills.config=[{name="…",enabled=false},…]`, which Codex merges with config.toml's own (recorded), and no turn when those cannot be named (`skills_unknown`); below Trusted Codex refuses MCP calls itself (recorded); `--ephemeral` side turns. Read-only unless trusted. Keeps `ask_permission` so a refresh no longer rebuilds it (Phase 9 fix). |
| `gemini.py` | Plain text, one-shot, **no memory**; `--approval-mode plan`. |
| `antigravity.py` | `agy`. At Ask a turn runs through `agy acp`: each `session/request_permission` is a card (`permission_hook.ask_card`), answered `allow_once` only on a checked yes and `reject_once` otherwise, never `allow_always`; the mode is set to `default` before every prompt; a refusal nobody heard about is said (replayed from `tests/fixtures/acp/`). Trusted and turns with no tools use print mode (stream-json, `--conversation` resume; a refusal there arrives as `denied_actions`). Not carried across a level change (no recorded turn: agy was not signed in during M2), so it starts fresh and says why. |
| `listed_models.py` | The model lists Antigravity and Gemini print when asked, kept in a file and refreshed on a thread. |
| `cli_agent.py` | Plain-stdout template; only `copilot` remains (no memory). |
| `openai_compat.py` | Any `/chat/completions` endpoint. History replayed, capped by `endpointHistoryTurns`. |
| `__init__.py` | `load()` picks the backend. The main agent follows `omarchy default agent` unless `mainProgram` or an endpoint URL overrides it. |

Rule: a backend is offered only after it has answered **one real turn**.
Notes and collaboration exist only for Claude Code and Codex
(`NOTES_PROGRAMS`, `COLLAB_PROGRAMS` in agentfs).

### 4.4 Collaboration flow

- **User-started** (Phase 15): voice "pass this to Sora, …" / "Sora, take
  over", the Send sheet, or `agentvoice pass TO < brief`. The user is told
  the chat goes with it, then the target is added to `shared_with` and runs
  in its own session for that chat, at its own level.
- **Agent-started** (Phase 16): a crew tool call goes over
  `$RUNDIR/crew/calls.sock`. The daemon identifies the caller by kernel pid
  (must descend from that agent's running turn), checks chain depth, limits
  and `acceptsWork`, then applies the caller's `collaboration`: `off`
  refuses, `ask` shows the card and says it aloud, `announce` speaks one
  line and waits 3 s for "stop", `allow` is quiet. Sending to an endpoint is
  always said aloud with its host.
- **Talking over a reply cuts the voice, never the work** (multi-agent
  M6). With extra agents, `_barge_watch` firing stops the sentence (the
  watch returning true), sets the speaker's `Persona.voice_cut` and records
  two things: `_barged_by` (who was speaking) and `_barged_listener` (the
  mic floor's holder, else the speaker). It sets no interrupt and cancels no
  adapter. `speak()` returns `cut` for an agent with `voice_cut` before the
  floor, so the rest of its turn is published as text (the card's `cut`
  flag, its state "thinking"/"working") and nothing it says later -- a disclosure, a
  refusal -- is heard (M12 refuses the work). The run loop opens the
  capture for the listener (`_talk_over_listener`; a holder that may no
  longer hold the floor closes the open mic, D4, and the speaker listens),
  and `_send` routes it once: a name wins, else the listener. A holder
  with a turn of its own under way (`busy`) has no window, so the speaker
  takes the capture and the holder keeps the floor. A new request to the
  speaker replaces its turn through `dispatch()`, as ever; a bare "stop" in
  that capture stops the speaker (`talked_over`), through M5's
  `stop_agent()`, so a line it is saying unprompted is cut too. After "stop" and "full
  stop", never before, a transcript that is only what was just said aloud
  (`_own_voice_back`) is dropped: it is judged against `_played_lately`,
  which `note_played()` fills from speak()'s `finally` with what came out
  of the speaker -- the whole line when said, nothing when unsaid or when
  the share is unknown, and when cut the share that played
  (`Speaker.last_played_share`, from `runtime.played_share`, a share of
  characters), cut at that many characters and carried to the end of the
  word under way -- and a capture of one or two words counts only when it
  is exactly the last words that played (`speech_text.heard_last`). That
  rule routes; it never moves the floor. Whether a name moves the floor is
  M3's `_name_heard_back`, unchanged: a name found in any line said lately
  moves nothing, so "Hazel, check the docs" said over "Ask Hazel about it"
  goes to Hazel and Sora keeps the floor; a bare "Hazel" there sends and
  moves nothing and says so on the HUD (`_note_bare_name`: "heard Hazel —
  say what it's for", the label in fixed words, the `_wake_note` slot).
  `voice_cut` clears at `dispatch()`, at the turn's end, and for an agent
  with no turn at the run loop's next wake-phase pass. The card's `cut`
  flag (`Record.cut`, a card field beside `marks`, not a mark) outlasts it:
  `Persona.cut_shown`, set with `voice_cut` only for a sentence of that
  agent's own running turn (`busy` and `_in_turn()`: a line the loop says
  in an idle agent's voice is cut and marks nothing), keeps it while that
  exchange is shown (never on a stale one) and is cleared by the next `dispatch()`
  to that agent, `_readout_cleared()` and `_forget_talk_over()`. It is
  never a reason to list a card: a finished turn's card leaves the list
  like any other, and the HUD lingers the row with its exchange, `cut`
  included, for `hudLingerMs` and fades it. That one runs from `_lock_ends_open_mic` and from
  the run loop's not-listening branch, and drops a barge still waiting for
  the loop (`_barged`, `_barged_by`, `_barged_listener`); a mute keeps
  `cut`. A cut agent's shown sentences publish "thinking", not "speaking"
  (`_voice_state`). A cut owner's lease holds no open-mic or follow-up
  window shut (`_due_follow_up_blocked`), and no open-mic, Continue or undo
  window opens while a barge waits (`open_mic_due`, and `self._barged is
  None` on the other two). Every
  unlocked payload carries `talk_over` (`talk_over_state`, pure: `bargeIn`
  -> calibrated; else the idle poll's `_output`: headset / headset-off /
  off / unknown); `reconcile_talk_over` asks the output on the idle poll
  when both switches are off and redraws when it moves. With one agent
  nothing changed.
- **A disclosure is heard only if it played to the end** (multi-agent
  M12). The announce line, the endpoint's host line and the voice pass's
  "Passing this chat to …" are conditions: `_say_for()` false refuses the
  work (code `unheard`) and dispatches nothing. It is true only when
  `Speaker.say()` recorded `last_outcome == "completed"` (every sample
  written, nothing stopped it; `stopped` and `nothing` otherwise), which
  `speak()` reports as `said` (`cut`, `unsaid` otherwise). The old flag
  checks (listening, may_speak, interrupt clear) still apply on top; a cut
  that leaves them all clear refuses all the same. A speaker that reports
  no outcome counts as unheard. `tests/cut_speaker.py` drives the real
  `Speaker.say()` with no numpy or sound card.
- **Names inside a window** (multi-agent M7b, finding 10). Every capture
  the run loop opens goes through `new_capture_utterance(kind)` (an AST
  test holds it). For `WINDOW_KINDS` ("open", "followup") it passes
  `window_names()` -- over `_window_agents()`: the main agent and each
  extra agent `reconcile_crew` built (so only names the wake engine hears),
  main first; none when no extra agent but the Guide is there; never the
  Guide -- to `Pipeline.new_utterance(names)`, which puts
  `names_prompt(names)` ("Theo, Sora, Hazel.", the line `_whisper_names`
  writes for the wake word's second check) in front of the vocabulary and
  the transcript so far in every piece's prompt (`transcribe_piece`). A
  wake word's, push-to-talk's, a talk-over's and the undo's captures keep
  the prompt they had. Read when the window opens, an argument to each
  Whisper call, never part of the model: a rename reaches the next window
  with nothing rebuilt. Routing is unchanged (`_send`, `mic_floor.recipient`).
  The cost, measured in §63: a word that sounds like a name ("Sorta.") can
  be written as one. So `_send` hands `_bare_name` the capture's kind, and
  a bare name in a window kind, while `_window_agents()` names anyone,
  moves no floor, opens no window and sends nothing (the fixed "(only a name — nothing to send)" line and M6's
  `_note_bare_name` notice); as a wake word, push-to-talk or a talk-over
  it moves the floor as M3 made it. A name with words still routes.
  A name measured to fail even so is on `crew.WINDOW_MISHEARD` (juno,
  FINDINGS §63); `crew_fields()` publishes `name_problems` over the same
  `_window_agents()` ({agent id or "main": fixed words}; left out with no extra agent, so one agent's state file is unchanged), kept apart from an
  agent's `problem` (which means unreachable: "Cannot be reached", left out
  of the send sheet). Settings draws it as the card's problem line on the
  Agents page and in the Overview's list (`Settings.nameProblem`).
- **Work keeps running** (multi-agent M9, D11-D13, findings 7 and 8).
  Only an explicit stop, a lock, the person replacing that same agent's own
  conversation turn, a rebuild and a real failure end a turn.
  *Named again:* `_woken()` and `dispatch()` leave a turn that is a
  delegated task for another agent running (`_waits_behind`: `_on_task`,
  busy with a `delegate` bound, and not already told to stop; a pass is the
  person's conversation and is replaced as ever, and "NAME, stop" then
  "NAME, ..." is a fresh request after the stop); the person's request
  goes into `Persona.next_request`, a `crew.Waiting` (one slot, the newest
  replaces the older; the words in memory only, out of its repr and never
  printed; `asked_at` from the capture's endpoint, `stored_at`), and the
  card gets `next` ("Next: after Theo's task"). The run loop's
  `drain_waiting()`, called just before both `collab.tick()`s (the wake
  phase's and an empty follow-up window's), starts it through `dispatch()`
  on the loop's thread once the task's thread has exited. While the
  microphone is lent it stays waiting, mark and all. Otherwise
  `_waiting_refusal` checks it fresh: not locked and no lock at or after
  `asked_at` (`_locked_at`, set by both lock transitions; both by
  `time.monotonic()`, `asked_at` from the clock's `heard_mono` at the
  endpoint), so a request filed as a lock landed never starts after the
  unlock; not muted unless typed; `p.interrupt` clear; still the same
  Persona; no stop key pending. A mute is looked at before the lent
  microphone, and a request kept for a lent microphone goes after
  `LENT_WAIT_MAX_S` (600 s from `lent_since`, the first drain that found
  it ready and lent), with its own HUD note.
  Anything else drops it, named and not quoted; an interrupt found there is
  the task's being cancelled (`collab._stopped`: the Collaboration list, a
  link, a quarantine), and only that drop sets a HUD note,
  `_note_request_dropped` ("Hazel's request was dropped — its task was
  cancelled", the `_wake_note` slot). `_start_waiting` moves the clock's
  `TURN_MOMENTS` on by the wait, so the Overview's timings leave it out,
  and stops the new turn if the stop key's handler ran while it was being
  started (`collab._stop_requested`; the handler stops only busy turns).
  `collab.tick` counts an agent with a waiting request as busy, so a
  queued task never takes it first. `drop_waiting()` is called by a lock
  (`reconcile_lock`, `apply_lock_command`), `full_stop()`, the stop key
  (`_on_interrupt`, no publish from the signal) and `stop_agent()`. A
  capture opened for an agent on a delegated task neither clears its
  interrupt (its end must read as stopped) nor primes its process;
  `_capture_opens` notes the stop key's count (`_stop_keys`, from
  `_on_interrupt`) instead, and the "interrupted before sending" discard
  (`_stopped_since_capture`) takes such a capture's request only for a key
  pressed since, so "Hazel, stop. Hazel, ..." sends the second request
  while her task is still winding down.
  *A lent microphone:* `quiet_reason()` is the one answer to "why can
  nothing be said": `lock`, `yield` or "" (`may_speak` is its negation).
  `reconcile_yield` calls `yield_voices()` (every voice cancelled, the
  queue drained, no turn stopped, no interrupt set) instead of `silence()`,
  and the way back clears no interrupts. `speak()` returns `unsaid` for
  `yield` without stopping anything; for `lock` it does exactly what it
  did. In `answer()` a lock still stops an ordinary turn, and a sentence
  that meets a lent microphone -- before `speak()` or inside it, whole when
  it was cut -- is held, and so is the rest of that reply (`held_rest`), so
  `collab.hold` keeps it in order and `release_held()` says it once from
  the run loop when the microphone is back. Each entry is a `collab.Held`
  (unpacks as persona, text) with `ordinary` (no task): both lock
  transitions call `drop_ordinary_held()`, and `hold()` refuses an
  ordinary entry once locked, under the lock that drop takes, so a lock
  landing between answer()'s last look and the hold keeps nothing. A
  task's entries behave as before. `release_held()` puts a line the
  microphone being lent again kept from being heard back on the list with
  everything after it, ahead of anything held since, ordinary entries left
  out if the screen locked meanwhile: `_lent_again` decides on speak()'s
  own report through `_say_for(outcome=)` (never a line it said), quiet for
  "yield", no stop of the agent, no stop key, still on. A lock, a stop or a
  mute takes the line. `collab.releasing` names whose line is being said:
  `_on_interrupt` cuts it (sets that agent's flag, cancels its voice) and
  release_held drops the rest; `stop_agent` cuts it as it cuts an
  announcement, and `poll_session`, which takes the command file between
  two chunks while the loop is saying it, hands a `stop-agent` there to
  `apply_stop_agent_command`.
  `arm_follow_up()` is false while lent. *A result nobody heard:* the `result` mark is drawn from
  `collab.held` itself (`_wait_marks`), so it goes when the words are said
  (`release_held` publishes as it takes them) or dropped by a stop.
  *"NAME, stop":* `collab.stop_from` cancels that agent's pending tasks
  (and pending work further down a chain of its that has already finished,
  but not under a task running on another agent), its own questions, and
  what waits for it or in its voice; a task of its already running on
  another agent carries on. `stop_all` (full stop, the stop key) is
  unchanged.
- Nothing one agent says is the user's approval; returned text is wrapped
  with its source and a web-taint warning when relevant.
- **Crew links and quarantine** (M8, `crew_links.py`, `crewLinks` and
  `crewQuarantine`): an agent-started call from A to B with ability X
  (ask, delegate, message, pass) runs only along a link A → B listing X.
  No link, or an empty list, is refused; an unreadable list refuses every
  agent-started call (and flashes in the HUD). Checked against the
  settings read fresh at the request (`_guard`), after the card or the
  spoken line (`_act`), when queued work starts (`start`, `_ask`) and at
  delivery (the answer in `_ask`, messages and results in `deliveries`);
  `Runtime.sweep` on every poll refuses queued work and cancels running
  work whose link or quarantine changed. `askFirst` makes the effective
  level `ask` (the M7 card) short of `off`. A quarantined agent starts
  nothing (tools hidden and refused), a link into it carries only ask and
  delegate, a delegation into it is the brief alone (capped, never the
  chat, a new session), its answers and results come back marked, and it
  writes no communal note. When one is quarantined the daemon detaches
  its sessions, lets its warm process go and revokes its shares
  (`ChatStore.detach`); release restores nothing. A pass the person starts
  needs no link but is refused into quarantine (voice, sheet, CLI). Each
  agent's prompt roster names only whom it may reach; `list_agents` lists
  only those, with `you_may`.

---

## 5. The desktop UI

- `manifest.json` declares `entryPoints`: barWidget → `Panel.qml`, overlay →
  `Settings.qml`, `keepLoaded: true`.
- The UI shells out to `agentvoice …` for everything. It reads
  `$RUNDIR/state` and `agentvoice is-active`, polled twice a second. Folder
  text goes through `agentvoice agents …` with text on stdin as one JSON line.
- The overlay deep-links with `{page, agent, tab, focus}` (e.g.
  `{"page":"agents","agent":"sora"}`; the old `agentdetails` name still lands
  there, and its `prompt` tab on Personality, its `chats` tab on Chats).
  `focus` (M24) is a setting's key
  to bring into view, `^[A-Za-z]{1,40}$` and nothing else; `goTo()` clears
  `focusKey`, the summon sets it after, and a page acts on the keys it holds
  (the Conversation page: its six timings) and ignores the rest.
  Ctrl+1..9 jump to pages. `{"mode":"setup","step":"wake"}` (M28) opens
  first-run setup.
- **Settings search** (M28): `ui/SettingsSearch.qml` at the top of the
  sidebar (Ctrl+F), asking `ui/SettingsIndex.js`, one entry per setting
  (label, key, synonyms → page, agent, tab, anchor). The anchor is an
  `objectName` on the control (`set-<key>`, `agent-<field>` inside an
  Agents card, which is itself `agent-<id>`, or an older name such as
  `pauseKnob`). `Settings.reveal()` opens the page, finds the control
  (`findNamed`, retried for ~2 s while the page builds), `flip()`s every
  folded ancestor (an `AdvancedSection`, a foldable `Card`, an agent's
  `HeaderStrip`), scrolls to it, outlines it (`flashBox`) and focuses the
  first thing under it that takes the keyboard; a control hidden for the
  current choice (an engine's threshold) says so under the box with the
  entry's `when`. **A new setting needs an index entry and an anchor**:
  `tests/test_settings_search.py` fails otherwise, and also when the entry
  names a page other than the one that writes the key.
- **First-run setup** (M28): root-level `Setup.qml`, drawn in place of the
  sidebar and page while the overlay's `mode` is `"setup"`: microphone
  (meter, gate), wake word (engine, phrase, three tries through the
  daemon's wake test), your agent (program from `agentvoice about backends`,
  name), done. Offered by itself once, only for a summons that asked for
  nothing, when every one of these is known: no marker, settings loaded and
  none of setup's agent keys changed, no agent folder, the service never
  started (`setupFresh`). Also About → Run setup again, and the Overview's
  "Setup is not finished" line. The marker is
  `$XDG_STATE_HOME/agentvoice/setup.json` (`open` / `skipped` / `done` /
  `dismissed`, and the step). Setup writes only `SETUP_KEYS` in
  `tests/test_settings_pages.py`, each only when changed in it.
- Read colours as `Commons.Color` (with `import qs.Commons as Commons`),
  never a bare `Color`. Any text from a transcript, a model reply, a folder
  file or an agent name needs `textFormat: Text.PlainText`.
- **QML changes need a shell restart to be seen** (`omarchy-restart-shell`).
  Tell the user first. Verify with a screenshot.
- `bench/preview/sheet.sh` (M29) runs the settings target over every page
  and tab, wide and narrow, dark and `flexoki-light`, a fresh install and
  eight agents, and tiles each variant into one contact sheet; a run that
  writes anything is reported.
- `bench/preview/preview.sh` renders any surface beside the live shell
  without touching it. Targets: settings (M29: `"narrow": true` in the
  payload draws the card 500 px), keys (M29: every page and tab walked with
  Tab alone, then again with every fold opened: each focusable control
  reached, each stop named, the page scrolled to the focus, the order logged,
  nothing written; `--arg PAGE` or `PAGE/TAB` for one, `shot` for a focused
  control), popup, knob, clicks, agents,
  hudcards (multi-agent M2: the stacked readout from an M0 fixture given to
  `--state`; `--arg` runs a script that rewrites the state file step by step
  -- erase-rest, erase-hover, erase-unfold, erase-leave, markup, fade,
  result, order-02, order-04, order-05, lock, guide, fold, dead, tints,
  geometry -- and logs PASS/FAIL, timing a
  message's disappearance and the lock's every 10 ms from the write;
  `PREVIEW_FIXTURES` points it at `tests/fixtures`),
  search (M28: Ctrl+F, "pause" to the folded pause knob, an agent's model,
  a details tab, a Communal tab, a hidden control's note, old deep links,
  nothing written; `--arg results|landed`, `,narrow`), setup (M28: `--arg
  fresh` with `--config fresh.json --service-off`, `configured`, `reminder`,
  `walk` with `--state`, or one step by name; the marker is copied to
  `<out>.setup.json`),
  speakup (M27: the Speak up switch on three agents' Voice cards, each write
  checked; `--config crew3.json`),
  voices, gallery (every ui/ piece; `--arg narrow,long`, `danger`, `keys`),
  other and about (M26: Other settings reached through the old `display` id,
  the journal question, Repair and Remove read back from the write log; About
  over a synthetic install, journal and PATH, with Copy, Check for updates,
  Look and the pager stubbed to the log; `--arg shot`, other's `privacy`),
  voicepage (M25: the Voice page, clicked and its column x positions measured; the
  `voice` verb is a stub that logs, and `voices` needs `PREVIEW_REAL_VOICE=1`),
  conversation (M24: the Conversation page, clicked and checked; `--arg shot`)
  and conversationclicks (every control on it, page-agnostic, to diff against an
  older checkout's writes), confirms (every DangerButton, cancelled then confirmed), details,
  detailshots, folders, notes, shared, tools, persist, and since M5
  agentclicks (the same actions on the old and new Agents page, to diff the
  writes) and agentshots (one scene per shot; `--arg '{"width":560}'` draws
  the narrow layout, `'{"keys":true}'` walks the page by keyboard). Since
  M6 `details` also walks the agent tabs, a rename, a starter, the trait
  chips, the meter and Try it (`agentvoice try` is a stub that logs the
  draft to `<out>.try`; `PREVIEW_TRY=refuse` makes it refuse), and
  `detailshots` with `--config` gives sora two chips chosen. Since M7
  `card` draws the permission card from a synthetic card the stubbed
  `agentvoice pending` serves (`--arg verified|unverified|allow`;
  `PREVIEW_PERMIT=refuse` makes the stubbed `permit` refuse), and checks
  the nonce arrived on stdin, never argv. Since M8 `crew` draws the Crew
  map (`--arg empty|linked|clicks`, `:520` for the narrow card; configs
  `crew3.json` and `agents8.json`); `clicks` drives Link everyone, a chip,
  Ask me first, Delete, Add link, Quarantine and Release through real saves
  and checks each list written. Since M9 it opens on the map: `linked:W:sparse`
  draws a few lines, `linked:W:table` the table, and `drags` drives the map
  with synthetic pointer and key events (draw a line, the inspector's chip
  and Ask me first, the reverse, Delete line, a drop into the zone confirmed
  and one cancelled, a drag out, a box moved, and create / reverse / delete
  from the keyboard), every save through this checkout's `agentvoice crew
  check`; the layout goes to a scratch `XDG_STATE_HOME`, copied to
  `<out>.layout.json`. Options
  include `--state FILE`, `--theme`, `--live-config`, `--config FILE` (a
  synthetic shell.json from `bench/preview/configs/`, so nothing real is
  shown or written) and `--arg '{"page":…}'`. It never moves the real
  pointer. Since M10 the
  `agents` and `tools` routes see a **synthetic machine** (three Claude Code
  servers, one Codex server, a PATH of two fake CLIs: never the person's
  own), and `tools` (with `--config crew3.json`) drives Sora's Tools &
  skills tab: the notice, a built-in chip, github picked On, its confirm
  checked for what it shows (the command and the key's name, never its
  value), cancelled, then turned on, gh likewise, github off, Dismiss;
  Hazel's (Codex) reasons; the Agents page's read-only summary and its
  link; Communal → Tools turning linear on for every agent and adding a
  CLI by name.

### 5.1 Pages (`pages/`)

| Page | What |
|---|---|
| `OverviewPage.qml` | Status and quick links. M21: the numbers (`agentvoice stats --days 7 --json`, read on open, after each turn and every 30 s): tiles for turns per agent, wake to first word, reply after you stop, transcription (each with p95 and its turn count, "no data yet" with none), wakes / turned down (false wakes labelled as the second check's), uptime and memory (the state file's `service`); a Today / 7 days choice (shown only, writes nothing); wakes by hour (`MiniBars`). The microphone card (level, gate, the one Mute) and the agents' cards with **last chat ›** (`agentvoice chats last --json`, only for a chat whose file is there). |
| `AgentsPage.qml` | The Agents page (2026-12-26: Agents and Agent details are one page). A roster of every agent across the top, each a `ui/AgentRosterCard.qml` (state dot, name and wake phrase, what it is doing, its settings as pills, its On switch, a problem or warning line; a click, Enter or Space opens it), with **All** and **Add an agent** (with its limit) at its ends. The chosen agent is below in five tabs (`TabStrip`): Setup, Personality, Tools & skills, Notes, Advanced. 1 to 5 pick a tab, [ and ] the agent before or after; never from a text box or during the tour. Each tab is handed the overlay as `s` and the chosen agent's entry through `AgentContext.qml`. Which tab writes which key is checked by `FIELD_HOMES` in `test_settings_pages.py`. |
| `AgentContext.qml` | The chosen agent as the Agents page's tabs, its roster cards and the Crew map read it: its entry, what is saved for it, what the daemon says of it. Read only: a tab writes with a literal key (`s.put`, `s.putMap`) or a literal field (`s.updateAgent(a.index, "field", value)`). |
| `AgentSetupTab.qml` | Setup, one agent. Identity (name, wake phrase, listening for the wake phrase, the wake model for main, runs on, model and effort; an endpoint's settings sit under Runs on), Permission (level, the Trust everything confirm with its own "Trust it" button, project folder; for an endpoint, a note in place of level and folder), Voice (voice, speed), While it works (talk while it works, speak up when work finishes; another agent may follow the main agent's choice). |
| `AgentPersonalityTab.qml` | Personality, one agent, in cards: Role; Personality (the trait chips, starter examples, Try it); Standing instructions; What the agent is told (read only, updated after every save). One editor per file, kept for the agent for good (`ui/PersonalityDraft.qml`): the first time an agent is shown three are made for it, and another agent gets its own. Typed text that its file is not known to hold is kept in `ui/PersonalityDrafts.js` (a library, so it outlives the page), `ui/PersonalityKeeper.qml` saves what the editors could not when the page is destroyed under them; `PersonalityDraft.qml` asks `PersonalityDrafts.js`' `keeper()` for it, which makes one per overlay. Writes no setting. |
| `AgentToolsTab.qml` | Tools & skills, one agent. The notice for a built-in that has been off since this version; Built in (desktop, browser and Omarchy tools, each with its help); Found on this machine (a `ToolConfirm` before one is switched on; Rescan); From communal (`ui/SkillCard`, Exclude or Include again); the agent's own skills (a switch on each, Add a skill through `ui/SkillAdder.qml`, open folder, rescan); How to write a skill, and a link to Communal. Writes only through `setAgentTool` and `setAgentSkill`. |
| `AgentNotesTab.qml` | Notes, one agent: the agent's own notes folder (`NotesPanel`): share an existing note with this agent, give one of its notes to another agent, take a note away from it, new note, the editor (`NoteEditor`), history, lock (the person's), and under More: combine, earlier notes, other files, open folder. Whether this agent may write notes at all is `mainNotesWrite` (or its entry). A note's readers change through `NoteMover`, which runs `agentvoice notes readers`. |
| `AgentAdvancedTab.qml` | Advanced, one agent: How it starts (the command line now and the last one started, extra flags and environment variables, resume, start fresh, the two time limits); Conversation; MCP servers; Activity (what is sent, the log, permission decisions); This agent (id, folder, open, export, duplicate, reset, remove, trash with restore). An endpoint agent has no flags, variables, resume or time limits here, and the tab says why. |
| `AgentsAllView.qml` | All agents: every agent in its order, with a drag handle (or focus it and press Up or Down; main stays first; a move is refused with its reason while a folder operation runs); Undo; Trash with restore; and Folders with no agent. |
| `ApplicationAgentsPage.qml` | Page id `appagents`. One card per manifest, from `agentvoice app list --json` (the page reads no file): its job, what it asks for against what was approved, the backend support table (For you / For other agents, one row per rule), why one is refused, and on Claude Code what it also reads (Accept these). **Approve** writes the entry from the card as drawn, its fingerprint included (`approvalEntry` → `writeApprovals`, the only writer of `appAgentApprovals` on any page; `capRefusal` keeps the list under what `omarchy bar set` takes). Once approved: program, model and effort, the granted level (at most what it asked), Listen for its wake phrase. Revoke and Remove (`DangerButton`s) run `agentvoice app revoke|remove ID`, the id checked against the id pattern first. Folders it cannot use, approvals whose folder is gone, and the measured wake check (`agentvoice app wake-check --json`, on demand only). Manifest text is plain text throughout. |
| `CommunalPage.qml` | Tabs: Rules & defaults (each editor with its `FileHistory`, and Import… beside Export: M15), Who gets it (M15: one switch per agent into `communalOff`, Start fresh = `chats new ID`, and why communal notes stay reachable), Preview (M15: one agent's whole prompt from `agents prompt`, its adapter's own builder, with each piece's source, precedence and size and the total), Tools (desktop tools, browser and Omarchy skill for every agent, moved from the Agents page in M5; since M10 the tools found on this machine, each "on for every agent" through a `ToolConfirm` into `sharedTools`, Rescan, and "Add a command-line tool by name"), Skills (M31: from `skills communal`, the communal skills, each with Remove… behind a `ToolConfirm`, then every skill any agent has with a `SearchField` and a switch whose change asks first; each row names who has it, who lacks it and why, who excluded it; `setCommunal` writes `communalSkills`, reached only from those confirms; nothing is copied or moved from here), Notes (`NoteGrid.qml`, 2026-12-26: every note against every agent, one tick per agent from `agentvoice notes lanes`, "Every agent" included; each tick is one `agentvoice notes readers` change through `NoteMover`, nothing moves until the daemon answers; Lock beside a note is the person's), Chats (multi-agent conversations). States plainly that rules are text, not enforcement. Writes only those seven settings (M14 added `agentvoiceSkill`, M15 `communalOff`, M31 `communalSkills`). |
| `CrewMapPage.qml` | Since 2026-12-26 each agent's collaboration, takes-work and chat-search settings are in the clicked agent's panel here (`ToolSwitches.qml`; `mainCollaboration` / `mainAcceptsWork` / `mainChatSearch` for main, `updateAgent` for the rest), with "Every agent at a glance" as one line per voice agent. M8–M9: who may do what to whom, drawn (Map) or as a table (Table). **Map** (M9): agent boxes that drag (positions in `$XDG_STATE_HOME/agentvoice/crew-layout.json`, fractions of the map, never read by the daemon; none saved: a ring), a `ui/CrewEdge` line per link with an arrow at the agent it reaches (a two-way pair bows apart), a label chip on each line ("A D M P", "?" for ask first; on a crowded map only the selected agent's), drag from an agent's dot onto another to link (allows ask), a red zone to quarantine by dragging into (a `DangerButton` armed by the drop; Cancel puts the box back) and out of to release, and an inspector: a line's abilities, Ask me first, Also allow the reverse, Delete line; an agent's reach, Link to, Quarantine/Release. Keyboard: Tab to boxes and labels, Enter opens, arrows move a box, Delete on a label arms Delete line. **Table** (M8): the "no links yet" banner with **Link everyone as before** (a `DangerButton`), From / To / Allows (`ToggleChips`, disabled with the reason into or out of quarantine) / Ask me first (advisory for Trusted agents) / Delete, Add link, per agent Quarantine (confirm: what it loses) or Release, can reach / reached by, and the effective line. An unreadable list gets a banner and "Start again with no links". **Every edit goes through `commit()`**: trimmed for quarantine, queued, checked by `agentvoice crew check`, and written only by `applyChecked()` (quarantine first) through `writeQuarantine` / `writeLinks`; a refusal empties the queue and says "Not saved: …". "Changed outside Settings at HH:MM" comes from the overlay (`crewOutsideAt`). Its reading of the lists mirrors `crew_links.py`, checked in node. **Application agents** (G1 items 16-18) are not on the map: each approved one is a box in a sidebar of its own (from `agentvoice app list --json`); a line can be drawn into one carrying only ask and delegate, none out of one, and Link everyone (`everyoneLinks`) leaves them out. **Teams** (`crewTeams`, G1 items 20-21; `parseTeams`, written only by `writeTeams`) group agents and grant nothing: a team gesture means links, checked and saved through `commit()`. What is drawn -- every line, team outline and what each carries -- comes from the saved lists alone through one pure function, `drawPlan` (a team outline only while every pair inside is linked alike), run in node by `test_crew_links.py`. |
| `ListeningPage.qml` | M23: the pipeline, four `ui/StageBlock`s, each with its own `ui/AdvancedSection`: 1 Microphone (meter, gate Fixed / Follows the room, **Adapts** slow / normal / fast writing `gateRiseTenths` and `gateFallTenths` together (`gateSpeeds`, held equal to `noise_floor.SPEEDS`), the fixed level; Advanced: margin and the exact rates), 2 First listener (engine, its threshold, the phrase link; `owwBlock` with Your voice and A phrase of your own, `sherpaBlock` with the boost and Also sounds like, each only for its engine), 3 Second check (who votes, greyed with `secondCheckReason`; Advanced: window, trailing words, Whisper hint), 4 Decision (below, Vosk's confidence, today's line from `agentvoice stats --days 1 --json`); then Test my wake word. M22: **When a wake counts** (First only / Either stage / Both must agree, one control writing `wakeCrossCheck` and `wakeBothAgree`); Both is refused with the reason when the second stage cannot run, and the daemon's `wake_decision.closed` is said under it. |
| `VoicePage.qml` | Voice (M25): speak replies and chimes; each agent's voice and speed read-only with a ▶ Test and a link to its Agents card (`goTo("agents", id)`); the library, opening on Downloaded, with one search box and one filter; transcription (`model`, `livePartials`) under Advanced. Writes only those four keys; a voice reaches `voice`/`voiceAgents` through `assignVoice`. |
| `ChatsPage.qml` | M18: the Chats page. A foldable "Saving and privacy" card (folded once chats are saved, until opened): `saveChats`, `chatRetention`, `keepHistory` (moved from Display, same names), where the chats are and their size (`chats stats --json`, read on open, when the saved count moves and after a delete), and **Delete all saved chats** (a `DangerButton` stating the count and scope; `deleteAllChats()` starts `chats delete --all` from its `onConfirmed` only). M19: **Names and summaries** (`chatSummaries`, Off / By the chat's agent, with the measured cost). Under it `Chats { followSummon: true }`. |
| `ConversationPage.qml` | M24: **Pace** (a `CompactSelector`: Patient / Balanced / Snappy, Custom named when the four timings are none of them; a timing never written reads as its shipped value, as the daemon does); a `CardGrid` of four `Card`s (two columns from 720 px): Follow-ups, **Open mic** (the live state from the state file's `open_mic` as `s.vOpenMic`, a Turn on / Turn off button whose one entry is `toggleOpenMic()`, which checks the service and says why when it cannot), While it works (how long it stays quiet before its first word; whether an agent talks while it works is set on its Setup tab), Talking over it (`bargeFactor` under Advanced; multi-agent M6: a status line from the state file's `talk_over` as `s.vTalkOver`, the **Check microphone** button, `s.checkMicrophone()` -- `agentvoice calibrate` in a floating terminal, a constant command line, no setting; the overlay closes in the Process's `onStarted`, and `running` going false without a start sets `micCheckNote` at once -- and the line saying a pass switches nothing on); **Three different stops** (open mic, a reply, the service, each saying what it leaves); **A turn, start to end** (`ui/TurnTimeline` from the live values, the limit note with **Raise it →**, and the six timings under Advanced, which a deep link `focus` or the note opens, scrolls to and outlines); **Voice commands** (`commandsInSentences`, and every command from `agentvoice commands --json`: no phrase is written on the page, `tests/test_conversation_page.py` holds it). Every number goes through `num()`, which reads a stored string the way `Config.get_int` does. |
| `OtherSettingsPage.qml` | M26 (`DisplayPage.qml` until then; `goTo("display")` is an alias for its id `other`): **On-screen readout** (`hud`, `hudLingerMs`, multi-agent M2's `hudLayout` (Cards / Single), the four M3 keys, Preview, `agentsPanel`); **Privacy** (the "Saved chats → Go to Chats" pointer, `yieldToRecorders`, `logSpeech` with ⚠, whose switch writes false at once and true only through `turnOnSpeechLog()`, called from a `ToolConfirm`'s `onConfirmed`; `keepStats` and **Clear stats** (a `DangerButton`; `clearStats()` starts `agentvoice stats clear` from its `onConfirmed` only), the lock line); **Keys** (read live from `agentvoice keys --json`, read only, with the bar icon's own clicks and **Open bindings file**: `omarchy-launch-editor` on a path checked by `bindingsPath()`); **Maintenance** (Repair or Install and the two add-ons through `fetchNow`, Remove Agent Voice as a `DangerButton` into `removeEverything()`, moved from About). Writes exactly the keys Display did, and `hudLayout`. |
| `AboutPage.qml` | M28: **Run setup again** (`s.runSetup("mic")`). M26: **This install** (`agentvoice about --json --plugin DIR`: the settings' build and the service's, commit, branch or "detached" or "unknown branch", install time, and whether their daemon files differ; the engine rows), **Copy diagnostics** (`agentvoice diagnostics copy`, and Show for the same report on the page), **Check for updates** (`about updates`, only from its button, naming the remote it asked); **Runs here, and what goes out** (`about backends`: what runs locally, each backend cloud/local with not found / installed / has answered a turn here, and who uses it; **Look**, `endpoint probe-local`, only from its button); **Voice commands** (the table from `agentvoice commands --json`, with the wake phrases); **Changes, license, README** (the newest `CHANGELOG.md` entry; each document opened read only in `less` with LESSSECURE through `omarchy-launch-tui`). Writes no setting. |

### 5.2 Building blocks (`ui/`)

| Component | What |
|---|---|
| `AdvancedSection.qml` | Collapsed "Advanced (N)" fold for fine-tuning. |
| `AgentTabs.qml` | One tab per agent with a state dot; one row that scrolls at nine. |
| `AgentRosterCard.qml` | 2026-12-26: one agent in the Agents page roster (see `AgentsPage.qml`): state dot, name and wake phrase, pills, the On switch, problem and warning lines; the whole card opens the agent. |
| `Card.qml`, `CardGrid.qml` | Titled box (optionally foldable); two across from 520 px of page, one when narrower. |
| `ChatBubble.qml` | One turn as a left or right bubble; plain, selectable text; `stripe` (M18) the speaking agent's colour down its left edge; width from `FontMetrics` (a hidden measuring Text froze the overlay on a 200-exchange session). |
| `CompactSelector.qml` | "Label: value ▾" mini selector; a disabled one says why. |
| `CrewEdge.qml` | M9: one Crew map line (QtQuick.Shapes): border to border between two boxes, a quadratic bend for a two-way pair, an arrowhead, dashed when it carries nothing; exposes the chip point (`midX`, `midY` at `chipT`). |
| `DangerButton.qml` | ⚠ button whose first click arms an inline "Really …? Cancel / Do it" strip; 6 s or Escape disarms; Cancel has focus; the action runs only in `onConfirmed`. |
| `DraggableCard.qml`, `DropLane.qml`, `UndoToast.qml` | Drag moves, Ctrl+drag copies, a "Move to…" menu as the keyboard way; a lane can refuse with a reason; Undo for 10 s. They only ask: the page moves. |
| `HeaderStrip.qml`, `Pill.qml` | Foldable agent header (dot, name, pills, caret, a problem and a warning line shown folded or open); `controlled` makes a click ask through `toggled()` rather than assign, so the caller's binding survives. Small toned label. |
| `Hint.qml`, `Tip.qml` | One plain line with the detail in a tooltip; the shared themed tooltip. |
| `MenuList.qml` | Pick-one popup list with keyboard walking, headings and disabled entries with reasons. |
| `ModelPicker.qml` | Model and effort joined in one control. |
| `StageBlock.qml` | A numbered pipeline stage with a connector line. |
| `InfoRow.qml` | M26: a label and a plain-text value on one line, the About page's rows; `ok: false` draws the value urgent. |
| `TurnTimeline.qml` | One turn drawn from its timings (lead-in, you talk up to the limit, the pause, the reply, the follow-up window), blocks growing with the square root of their time and a legend with the real numbers; a mark on "you talk" while turns were cut today. |
| `StatTile.qml`, `MiniBars.qml` | One Overview number; per-hour bars with a readout line. |
| `SearchField.qml` | Search box (debounced, Escape clears) with filter chips; `submitted` and `stepped` (M28) for a result list under it. |
| `SettingsSearch.qml`, `SettingsIndex.js` | M28: Settings search. The index is plain JSON between `BEGIN`/`END ENTRIES` (key, key + field, field or action; page, agent, tab, anchor, words, when, advanced); `search()` ranks label words, then synonyms, then the key, agent and page names, every query word required. The piece shows up to twelve results over the page and hands one to `Settings.reveal()`. |
| `ToggleChips.qml` | Row of on/off (optionally inherit) chips; a disabled chip says why. |
| `EndpointEditor.qml` | Endpoint URL/model/key/test editor. |
| `EndpointKey.js` | 2026-12-26: saving or clearing an endpoint's API key as a process that finishes even when the editor is gone (a `.pragma library`, so what it starts belongs to the engine). |
| `ExchangeItem.qml` | One exchange as bubbles (M18): you on the right, the named agent on the left in its `tint`; thinking folded; failed / stopped under it; agent-to-agent questions folded to one line that opens to both agents' bubbles. Multi-agent M4a: `note`, a crew line (a message receipt) drawn dim and centred with no bubble; `Settings.historyExchanges` counts the session's rows less receipts. |
| `FileEditor.qml` | The one editor for each folder file; Keep/Revert for outside edits, base-stamp conflicts. Since M6: `sentChars` (agentfs.clean's count, checked against it in node), a `BudgetMeter`, `current` (the draft) and `fill(text)` (a starter or the chips' text, saved like typing). |
| `BudgetMeter.qml` | M6: a thin bar and "used / limit", toned from 85% and past the budget. |
| `StarterChips.qml` | M6: "Start from:" and one button per template; hands the text up. |
| `InstructionsBox.qml` | Free-text box that saves on focus loss. |
| `LevelMeter.qml` | Mic level meter. |
| `NoteGrid.qml` | 2026-12-26: Communal's Notes tab (`pages/CommunalPage.qml`): every note against every agent in a grid, "Every agent" included. Ticks show `agentvoice notes lanes`; a tick or Lock sends one change and waits for the daemon. |
| `NoteCheck.qml` | One box of the notes grid: whether an agent reads a note, as the daemon last said; a box that cannot change says why when pressed. |
| `NoteEditor.qml` | One note open, on an agent's Notes tab or Communal's: its name (for a new one), a plain-text box, Save, History with View and Restore, and the person's lock where the screen offers it. |
| `NoteReading.qml` | What the notes screens draw, read from the daemon and never worked out in the page: `agentvoice notes lanes` (each note, who reads it, the agents it can be shared with) and `agentvoice agents notes HOME list`. |
| `NoteRow.qml` | One note in an agent's list: its name, its first line and who else has it. Tab reaches it; Enter or Space opens it. |
| `NoteDrafts.js` | Note text typed and not yet saved, kept while the shell runs, so a page rebuilt under the editor does not lose it. |
| `PersonalityDraft.qml` | Keeps what was typed into one Personality file's editor for good (see `AgentPersonalityTab.qml`). |
| `PersonalityDrafts.js` | Text typed on the Personality tab that its file is not known to hold, by folder and file; a library, so it outlives the page. |
| `PersonalityKeeper.qml` | Saves what the Personality editors could not when the page was destroyed under them (a box left with text, or a write still running). Made by `PersonalityDrafts.js`' `keeper()`, called from `PersonalityDraft.qml`. |
| `NotesPanel.qml` | One notes folder (2026-12-26: the agent's Notes tab; its rows are `NoteRow.qml`, what it draws comes from `NoteReading.qml`, and its editor is `NoteEditor.qml`, which keeps unsaved text in `NoteDrafts.js`): editor, history with View/Restore, lock, Open folder. Since M13 the notes are topic cards (`SkillCard`: topic, first line, rev and author) in `DropLane`s: this folder's first (Open, Lock, and Pick while combining), then every folder's from `agentvoice notes lanes`, whose cards open on their own tab (`openElsewhere`). Every drop and Move to… goes through `noteDropped` (refuses a clash, a note with a problem, an unreadable record, saying why) into `NoteMover`. Combine picks notes in order (the first is kept); Earlier notes puts one back from its newest version. Polls skip a reading that changed nothing and wait while a card is dragged. Names no setting. |
| `NoteMover.qml` | Readers (2026-12-26): `change()` runs `agentvoice notes readers HOME NAME add|remove|all|each|none` with `--was` and `--rev` from the note as drawn. M13: the note move/copy/combine/undo commands, built here only. `request()` runs at once or, when it widens (into Communal, out of a quarantined agent or with an unreadable list, a tainted note), shows a `ToolConfirm` (who can read it, that past versions go too) whose `onConfirmed` alone calls `transferNote()`, the one place `--confirm` is added. Combine always asks (`combineNotes()` only from its confirm). Then an `UndoToast`; failures said. |
| `PageHeader.qml` | Page title row. |
| `PromptPreview.qml` | What an agent is told, piece by piece, each labelled with its source (since M15 optionally with how it stands against the others and its size). Read only. |
| `FileHistory.qml` | M15: a folder file's saved versions beside its editor: when, who, size; View (its text and a diff to now, `agents version`); Restore (`agents revert … --base` the editor's stamp, never while changed outside Settings) and Undo for ten seconds. |
| `CommunalImport.qml` | M15: the import box: Check (the dry run, listed), Import… → a `ToolConfirm` whose `onConfirmed` alone calls `commitImport()` (the only place `--confirm` and the token are built), then Undo for ten seconds. |
| `HudCard.qml` | Multi-agent M2: one box of the readout. `stacked: false` is the one readout as before (icon, header, Stop, more, collaboration line, ReadoutLines when locked, the full texts when not, `objectName`s for the tour); `stacked: true` is one agent's card: its glyph and label in its `AgentTint` colour, "Has the floor" beside (never instead of) the state word, a line per mark (fixed words per kind, `markWords()`; a message's own text quoted, two lines, all when unfolded), the newest words in two lines with more ▾. Marks come in as the row's `marksJson` and are parsed in the Repeater's model only: no property keeps a mark's text. M6: `cut` draws "Voice cut: text only" above the marks; a lingering row keeps it, as it keeps its words, where its marks go at once. Its states and kinds equal the contract's (`tests/test_hud_contract.py`). Every Text is PlainText. `inputRegion` is its share of the HUD's mask. M5: `stopAgent`, `openAgentChat`, `reviewRequest` signals, each with an id only; Stop on every busy card (`pressStop`), the approval mark pressable when its card id is 12 hex ("· Review ›"), and the "Say “NAME, stop”" hint only while speaking with `talkOver`. |
| `AgentTint.js` | Multi-agent M2: an agent's colour from the theme accent and its id (main = the accent, others one of seven hue steps), its lightness moved until it reaches 4.5:1 against the surface each caller passes (the card's `tooltip.background`, the overlay's `menu.background`); moved out of `Settings.qml` so a chat bubble and a card cannot drift apart. `tests/test_agent_tint.py` checks every step on every shipped theme. |
| `ReadoutLines.qml` | M3: the locked readout, two fixed-height slots (last answer, dim with an accent bar; what is being said now, bright), each showing the end of its text, PlainText. Used by the HUD and the popup. |
| `SegmentedChoice.qml` | Segmented enum control; `wrap: true` (with a width set) lets the chips wrap in a half-width card. |
| `SendSheet.qml` | "Send to another agent": target, editable brief, what goes with it; sends via `agentvoice pass`. |
| `SettingRow.qml` | One setting on one line. "?" and "reset" are `TextLink`s (M29); a control inside with no name of its own (chips, Omarchy's Dropdown) is given the row's label for a screen reader (`lendName`). |
| `SliderRow.qml` | M29: a numeric setting -- SettingRow's header (label, "?", "reset", `hint`, `disabledReason` dimming the row) over a `VoiceSlider`, committing on release; the number is typed by clicking it or Enter on the slider. Replaced the root-level `KnobRow.qml`. |
| `ActionButton.qml` | M29: Omarchy's Button with `focusable: true` and an accessible name (text, else tooltip). Every button on a page or in a ui/ piece is one; only the chips inside SegmentedChoice/TabStrip/ToggleChips/AgentTabs (one Tab stop per control) and the permission card's two allows (pointer-only, fail-closed) stay plain Buttons (`tests/test_keyboard.py`). |
| `FocusSwitch.qml` | M29: Omarchy's ToggleSwitch taking Tab focus (accent outline, Space/Enter flip, a named check box). Every switch is one; `ToggleRow` names it after its label. |
| `TextLink.qml` | M29: a small word that does something ("?", "reset", "Listening settings ›", "last chat ›", the toast's ×): Tab, Enter/Space, an accent outline while focused, an accessible name. |
| `SettingsStore.qml` | The single copy of the widget's settings; `put()` writes through `omarchy bar set`. |
| `SidebarNav.qml` | The page list down the side. |
| `StatusCard.qml` | Boxed status line with a state chip. |
| `TabStrip.qml` | Tabs across the top of a page. |
| `ToggleRow.qml` | A SettingRow with a `FocusSwitch`. |
| `ToolSwitches.qml` | The collaboration block in the Crew map's clicked-agent panel: what it can start with the others, whether it takes work, and which saved chats it may search (Off / Its own and shared / Every chat, with its confirm). Its tools are on the agent's Tools & skills tab, and its notes permission on its Notes tab. Also drawn hidden on the Crew map as the `programs` lookup. |
| `ToolConfirm.qml` | M10: the inline question before a found tool is switched on (title, plain-text lines, a warning, Cancel focused, Escape cancels, no timer). The only element besides `DangerButton` allowed an `onConfirmed` (test_confirms), and only for a tool switch or (M11) giving a copy of a skill found on this machine. |
| `SkillAdder.qml` | "Add a skill" on an agent's Tools & skills tab: `skills addable`, a search, an Add per row (`skills import` or `copy`, never `--confirm`), and Undo. `preview.sh … skilladd` drives it. |
| `SkillCard.qml` | M11: one skill as a card: name, a line of what it is for, a source pill, an optional switch (emits `toggled(on)`; the page writes), a status line, a details drop-down (description, source path, size, problems, shadowing, who gets it) and room for buttons. Plain text throughout. Since M12 draggable between `DropLane`s (a drag on its header moves, Ctrl copies; `canMove` false offers copying alone) with a Move to… menu (Menu or Ctrl+M from the keyboard); it only emits `moveRequested`. |
| `VoiceAgentRow.qml` | One agent's voice, read-only: name, voice, pace, ▶ Test, "Change on Agents →". Fixed right-hand cells, so rows line up. |
| `VoiceLibraryRow.qml` | One voice in the library: trash cell first (reserved on every row, bug F), name, Test or Download, Use for. Every column but the name is fixed-width. |
| `WindowGrip.qml` | The settings window's bottom-right corner: dragged, or focused with Tab and moved with the arrow keys (Shift for small steps). It only reports how far it moved; `Settings.qml` changes the size. |
| `WindowSize.js` | The settings window's size and text size as numbers: what may be stored and what a stored size comes to on the screen. `Settings.qml` keeps them in `window.json` (section 2). |
| `TextSizeControl.qml` | The settings window's text size in its title row (smaller, the value, larger; a compact form for a narrow window). It only asks; `Settings.qml` changes it. |
| `VoiceSlider.qml` | Snapping slider for a setting. |

---

## 6. Agent folders, skills, notes, chats (data)

- **Settings knobs stay in shell.json; content lives in folders.** The old
  `agentInstructions` setting and `voiceAgents[i].instructions` were
  migrated into `instructions.md` (Phase 10). `agentInstructions` is gone
  from the manifest but kept in `runtime.DEFAULTS` for migration only.
- Folder id is the agent id; the main agent's internal id is `""` and its
  folder/external id is `main`. An agent with id `communal` gets no folder.
- Removing an agent moves its folder plus settings entry to `.trash`;
  Restore puts both back.
- **Skills** (Phase 13): `skills/<name>/SKILL.md` with front matter; own
  skills shadow communal ones of the same name; `omarchy` is reserved.
  Claude gets them as a plugin dir (`agent-plugins/`); other backends get a
  skills index in the preamble. Since M11 a skill switched off for an agent
  (`skillsOff`) is in neither, and the CLIs' own skills are switched off
  where they look (`skillscan.py`). A skill found outside Agent Voice is
  given to an agent or Communal only as a **checked copy**
  (`agentfs.import_skill`: the rules every skill keeps, read beneath its
  folder with no link followed, hashed before and after, staged and
  published inside the skills folder by its open descriptor with a
  no-replace rename, its SKILL.md's version saved first, one `skill_import`
  audit line of name and size); the original is never edited, moved or
  deleted.
- **Notes** (Phase 14): per agent and communal, reached by agents through
  crew tools and by the UI through `agentvoice agents notes`. Notes are
  information, never instructions; returned with author, time and a taint
  warning if the writer could browse.
- **Who reads a note** (2026-12-26). Where a note is kept decides it: an
  agent's own folder (that agent only); `communal/notes/` (every agent, new
  ones too); `communal/shared-notes/`, the agents on the note's own list
  (`readers` in its entry in that folder's `.meta.json`, at most 32, sorted,
  never `you`, `communal` or an id that is not an agent's). No entry, no
  record, a record that cannot be read, or one name in both communal folders:
  nobody but the person reads it.
  - `notes._may(view, name, reader)` is the one place this is decided, under
    the folder lock. Every list, read, search, write, append, history,
    restore, lock, the names put in an agent's prompt, and the move, copy,
    combine and undo paths in `notemoves.py` call it with the reader's id;
    there is no default reader, so forgetting one is an error, not the person.
    An agent that is not a reader gets the answer for a note that is not there.
  - Only the person changes a list: `notes.set_readers` takes only the
    `PERSON` actor, and `notemoves.change_readers` writes it. The Communal
    Notes tab (`NoteGrid`) and an agent's Notes tab (`NotesPanel`) reach it
    through `NoteMover.change()`, which runs `agentvoice notes readers`.
    Taking an every-agent note from one agent leaves the list of the others.
    Removing an agent takes its id off every list (`forget_agent`), and an id
    that is used again does not inherit them.
  - Through these tools only. An agent with a shell (Trust everything) can
    open the files and read or change any note, its list included (SECURITY.md).
- **Chats**: shared chats carry `owner`, `shared_with`, `participants`,
  per-agent `sessions`. Only the owner and `shared_with` may be replayed a
  chat.

---

## 7. Settings (the "three places" rule)

A setting is only finished when it exists in all three places:

1. `manifest.json` → `barWidget.schema` + `barWidget.defaults`;
2. `daemon/runtime.py` → `DEFAULTS` (and `TOML_ALIASES` if it belongs in the
   fallback config);
3. exactly **one** page in `pages/`, written with `s.put("key", …)`.
   `test_settings_pages.py` enforces the one page.

Current keys, grouped:

- **Wake/listening:** `engine`, `phrase`, `mainName`, `owwModel`,
  `owwThresholdPct`, `sherpaThresholdPct`, `shortNameBoostPct`,
  `wakeConfidencePct`, `wakeAlsoSounds`, `wakeCrossCheck`, `wakeBothAgree`,
  `crossCheck*`,
  `useVerifier`, `micThresholdDb`, `adaptiveGate`, `gateMarginDb`,
  `gateRiseTenths`, `gateFallTenths`,
  `yieldToRecorders`, `fullStopAnytime`.
- **Turn timing:** `leadInMs`, `minUtteranceMs`, `maxUtteranceMs`,
  `trailingSilenceMs`, `quickEndMs`, `echoTailMs`, `followUpMs`,
  `conversationMode`, `openMicAuto`, `openMicIdleMin`,
  `openMicAddressedOnly`.
- **Speech:** `voice`, `voiceSpeed`, `speakReplies`, `chimes`, `narration`,
  `narrationSilenceS`, `bargeIn`, `bargeOnHeadset`, `bargeFactor`.
- **Agent:** `mainProgram`, `model`, `agentModels`, `agentEfforts`,
  `permissions` (per program), `projectDir`, `voiceAgents` (extra agents,
  max 8), `endpointUrl`, `endpointModel`, `endpointIsAgent`,
  `endpointTimeoutS`, `endpointHistoryTurns`, `desktopTools`,
  `browserTools`, `omarchySkill`, `agentvoiceSkill` (M14: bool, default on;
  the Agent Voice skill, per agent in its tools map beside the other three;
  unreadable reads as off, and so does unreadable settings).
- **Launch (M17):** `mainResume` (bool, default true; only an explicit false is off), `mainIdleTimeoutS` (30–600, default 90, held in bounds; not a number reads 90), multi-agent M10's `mainWorkTimeoutS` / `voiceAgents[i].workTimeoutS` (120–3600, default 900; the adapter applies the larger of it and the idle limit while something is in flight; `work_s` in `launch_for`; not drawn for a program with one limit), `mainExtraArgs` (list, defaults-only, `[]`; not a list of strings reads as none), and `voiceAgents[i].resume` / `.idleTimeoutS` / `.extraArgs`. Settings unreadable: resume, 90, nothing extra. Written only on Agents → Advanced: the main twins put directly (`putLaunch`), an extra agent's through `Settings.setAgentField`. `Config.launch_for`. The flags are judged by the adapter at launch, whoever wrote them.
- **Skills switched off (M11):** `mainSkillsOff` (list, defaults-only, `[]`) and `voiceAgents[i].skillsOff`: skill names (a folder's, or a plugin's `plugin:name`). One name is one switch: the agent's own copy, the communal one and its CLI's own of that name, together. Missing = every skill it would get (as before M11); anything that is not a list of names, or over 256, is unreadable: no communal skill and none its CLI finds, its own still given. Written only through `Settings.setAgentSkill`, from Agent details; `Config.skills_off_for`.
- **Found tools (M10):** `sharedTools` (map tool id → `"on:<fingerprint>"` / `"off"`, defaults-only, `{}` = everything found off; written on Communal → Tools). An agent's own switches for found tools sit in its tools map beside the built-in three (`mainTools`, `voiceAgents[i].tools`): `mcp:<server>` / `cli:<name>` → `"on:<fingerprint>"` / `"off"`, missing = follow `sharedTools`; anything else reads as off. Written only through `Settings.setAgentTool`, from the agent's Tools & skills tab. Unreadable settings switch nothing on.
- **Crew (M8):** `crewLinks` (list of `{from, to, allow, askFirst}` by
  stable id; `[]` = nobody linked), `crewQuarantine` (list of ids). Both
  defaults-only in the manifest (lists), written on the Crew map page.
  Unreadable (not a list, a malformed link, `null`, settings unreadable)
  = every agent-started call refused. No TOML alias. `crewTeams` (list,
  defaults-only): the Crew map's teams, which grant nothing.
- **Application agents:** `appAgentApprovals` (list, defaults-only, `[]`;
  written only on the Application Agents page, and by `agentvoice app
  revoke|remove`; not a list = nothing approved). `voiceAgents[i].listen`
  (G1 item 24: missing is on, only `false` is written).
- **Main agent tools and collaboration (new):** `mainTools` (map
  desktop/browser/omarchySkill/agentvoiceSkill → inherit/on/off; in defaults but not in the
  schema list), `mainNotesWrite` (allow/deny, default allow),
  `mainCollaboration` (off/ask/announce/allow, default announce),
  `mainAcceptsWork` (default true), `mainChatSearch` (off/own/all, default
  own; M20; unreadable, an unknown agent or unreadable settings = off),
  `mainSpeakWhenDone` (M27: bool, default true; only a bool counts, anything
  else, an unknown agent or unreadable settings = off; `Config.speak_when_done_for`;
  written on the Agents page's Setup tab).
- **Other settings (Display until M26, same names):** `hud`, `hudLingerMs`, the four M3 readout keys, `agentsPanel`, `yieldToRecorders`,
  `logSpeech` (off by default), `keepStats` (M21, on; anything but a plain true, or unreadable settings, is off).
- **Chats (M18, moved from Display, same names):** `keepHistory`,
  `saveChats`, `chatRetention`. **M19:** `chatSummaries` (off/owner,
  default owner; unreadable, or saving off, is off).
- **Removed:** `agentInstructions` (now `agents/main/instructions.md`).

Per-agent maps (`permissions`, `agentModels`, `agentEfforts`) are keyed **by
program name**. Extra agents carry their own fields inside `voiceAgents[i]`,
each with a stable `id`, now including `tools`, `notesWrite`,
`collaboration`, `acceptsWork`, `chatSearch` and `speakWhenDone` (same values as the main ones). Unreadable
values fail safe: a bad `notesWrite` is deny, a bad `collaboration` is ask;
an unknown agent id gets deny / off.

---

## 8. CLI (`bin/agentvoice`)

| Commands | What they do |
|---|---|
| `start` / `stop` / `toggle` | Control the service (the panel switch). Stopping unloads ~600MB. |
| `mic [--from WHAT]` | Mute or unmute (SIGUSR1 to the daemon alone, `--kill-whom=main`: the rest of the unit is the agents); everything stays warm. `--from` is a word for the log line. |
| `interrupt` | Stop the reply in progress (SIGUSR2). |
| `talk` / `talk-end` | Push to talk. |
| `talk-to AGENT_ID` | ET: the popup's Talk: that agent gets the floor and the next thing said, no wake phrase (`main`: the main agent). Taken only from the popup's own call, unlocked and unmuted (`cards.Desk.talk`); anything else is refused and audited (`talk`), and the crew guard asks an agent that runs it. |
| `lock` / `unlock` / `locked` | Close the mic for a screen lock, or report whether it is closed. |
| `open-mic on\|off` | Open mic. |
| `stop-agent AGENT_ID` | Multi-agent M5: stop that one agent (`main`: the main agent), as "NAME, stop" does -- its turn and every task it started. The id is checked whole here and again in `Daemon.apply_stop_agent_command`; an unknown id is ignored. The Stop on a card and the popup's Stop NAME run it. |
| `commands [--json]` | Every spoken command and each agent's wake phrase (voice_commands.py). |
| `about [updates\|backends] [--json] [--plugin DIR]` | M26: this install and both builds; ask the tracked remote for a newer commit; what runs here and what goes out (diagnostics.py). |
| `diagnostics [copy] [--plugin DIR]` | M26: the report Copy diagnostics copies, or put it on the clipboard through wl-copy on stdin. |
| `keys [--json]` | M26: which keys run agentvoice (keybinds.py). |
| `type <agent> <text>` | Typed input to an agent. |
| `wake-test start\|stop\|auto\|auto-stop` | Wake-word tests. |
| `permit <id> allow\|allow-session\|deny`, `pending [<id>]` | Answer or show a permission request, through the daemon (M7). Nonce and digest on stdin. An allow counts only from the overlay; from anywhere else it is refused and the card denied. `pending` gives the nonce only to the overlay's own call. |
| `calibrate` | Check whether the room supports barge-in. |
| `monitor` | Live wake-word scores. |
| `voice fetch\|sample\|remove` | The Voice page's library. |
| `chats list\|show\|rename\|pin\|unpin\|delete\|export\|continue ID [AGENT]\|share ID AGENT\|unshare ID AGENT\|new [AGENT]`, `history` | Saved chats; this session's conversation. M18: `delete --all` (prints the count), `stats [--json]`, `search [--agent ID] [--json]` (words on stdin), `rename ID` (title on stdin). |
| `pass TO [--from ID] [--chat ID] < brief` | Pass the conversation to another agent (collab.py). |
| `tasks [--json]`, `tasks cancel ID` | Collaboration tasks; cancel sends `task-cancel`. |
| `app list [--json]`, `app show ID [--json]`, `app check PATH [--json]`, `app draw PATH [--show]`, `app revoke ID`, `app remove ID`, `app wake-check [--json]` | Application agents (`runtime.cli_app`, `APP_USAGE`). `list`/`show`: each agent and why it is or is not approved (`Config.app_report`; the tab's poll). `check`: is this manifest folder valid, what is worth knowing, what each setting comes to; approves nothing. `draw`: a draft's page in pictures or a window (`bench/preview/draft.py`), in a scratch folder. `revoke`: drops its approval and every Crew map link to or from it, through `omarchy bar set` (the one writer of `crewLinks` outside the Crew map); `remove`: revoke, then move the folder to `.trash/`. `wake-check`: the measured wake-phrase check, on demand and slow. **There is no approve verb**: approval is the person's, on the tab. The orders guard asks an agent running `revoke` or `remove` at every level (`ORDERS_WORDS`). |
| `agents list\|show\|create\|trash\|restore\|trash-list\|write\|history\|revert\|ack\|preview\|export\|skills\|catalog\|migrate …` | Agent folders (agentfs.py); text on stdin. |
| `agents runinfo ID [--json]` | M16: `runinfo.view`: the command line ID's next turn starts and the last one it started (redacted; never a prompt), working directory, session, timeouts, the servers it is given and those its program said it started, its recent structural log lines and permission decisions. Says when the service is not running or has not published. |
| `agents duplicate ID`, `agents reset ID --line < entry`, `agents unreset NAME [--line < entry]` | M17 (`agent_manage.py`): a copy, switched off, with no grant, secret or session (its entry printed as JSON, for the page to save); a reset (old folder and entry to the trash first; the reset entry printed); putting a reset agent back (the fresh folder goes to the trash as a folder no agent uses). The orders guard asks an agent running any of them at every level. |
| `agents flags check PROGRAM < JSON line`, `agents env ID list [--json] \| set NAME [--line] < value \| unset NAME \| clear` | M17 (`launch_extras.py`): whether each extra flag would be passed, by the launch's own judge; an agent's environment variables, names only ever printed. `env … set/unset/clear` is asked at every level when an agent runs it. |
| `agents prompt ID [--json]` | M15: everything ID's adapter puts ahead of a request, built by `Adapter.preamble_pieces` over what the daemon hands it (parts, instructions, skill text, CLIs, a roster along crew links): each piece's source, precedence and size, the total, and the skills a Claude agent loads beside it. |
| `agents version TARGET FILE VERSION [--json]` | M15: one saved version's text and a diff from it to the file now. Reads only. |
| `agents import communal DIR [--confirm TOKEN] [--json]`, `agents import-undo OP`, `agents import-history [--json]` | M15: `communal_import.py`. Without `--confirm` a dry run that changes nothing and prints the token; with it, exactly that, all or nothing. The orders guard asks an agent running `import` or `import-undo` at every level. |
| `agents traits get ID\|set ID [--base S]\|apply`, `agents templates` | M6: the trait chips' line (choices and text on stdin as JSON); the starters. |
| `try AGENT < draft.json` | M6: Try it. One sentence in AGENT's voice from a no-tools side turn on the draft; refused with the reason. |
| `skills lanes [--json]` | M11: every skill on this machine in its owner's lane, Communal and Unused, with who gets each (`skillscan.py`). Reads files only. No page reads it since M31. |
| `skills addable ID [--json]` | What "Add a skill" offers (`skillscan.addable`): every skill the agent does not have, whether it is an `import` or a `copy`, and why one is blocked (broken, or its owner is quarantined). Reads files only. |
| `skills communal [--json]` | M31: every skill any agent has, who has it, who lacks it and why, and which are communal (`skillscan.grouping`). Reads files only; the orders guard does not ask. |
| `skills import SOURCE_ID\|PATH TO [--confirm]` | M11: give an agent (or `communal`) a checked copy of a skill found outside Agent Voice, by its id from `lanes` or (M12) a folder's path (with a `/`); the original is unchanged. Since M12 recorded, so `undo` takes it back; into Communal needs `--confirm`. The orders guard asks when an agent runs it. |
| `skills move\|copy FROM NAME TO [--confirm]` | M12 (no page runs it since M31): between agents' folders and `communal` (`transfer.py`); prints the op as JSON, its `op` id among it. Into Communal, or out of a quarantined agent (or any agent when the quarantine list cannot be read), refused without `--confirm`. |
| `skills undo OP`, `skills history [--json]` | M12: undo a move, copy or import if neither side changed since; the transfers recorded, newest first, stuck ones with why. |
| `tools scan [--json] [--rescan]` | M10: the MCP servers and CLIs found on this machine (`tooldetect.py`). Reads files only; never starts a tool; never prints a secret value. |
| `tools dismiss AGENT` | M10: hide AGENT's "off since this version" notice (a state file, not a setting). |
| `agents notes TARGET list\|show\|write\|lock\|unlock\|history\|version\|restore\|folder` | Notes (notes.py via agentfs). Since M13 an agent running write, lock, unlock or restore here (or `agents write\|revert\|ack\|trash\|restore\|create\|migrate\|traits set`) is asked at every level: through it a write is the person's, past locks and deny (the orders guard's `FOLDER_WORDS`). |
| `notes readers HOME NAME add\|remove\|set IDS` or `all\|each\|none` | 2026-12-26: who reads a note (section 6). The person only. `--was LIST` and `--rev N` act only if the note still reads as given; `--confirm` for every agent, a note out of a quarantined folder, or one that may hold web text. `notemoves.py`. |
| `notes move\|copy FROM NAME TO [--confirm]` | M13: a note with its history and entry (`notemoves.py`). Into Communal, out of a quarantined agent (or any, list unreadable), or a note that may hold web text: refused without `--confirm`. |
| `notes combine TARGET INTO NAME… --rev R… --was LIST…` / `notes undo OP` / `notes history [--json]` / `notes lanes [--json]` | M13: one topic from several notes of a folder (the first, or a new name); undo a move or copy while unchanged; the journal's note records; every folder's notes as lanes. |
| `endpoint clean\|models\|test\|key` | The endpoint editor. |
| `stats [--days N] [--json]`, `stats clear` | M21: the Overview's numbers, today and the last N days (default 7, at most 90); `clear` deletes every day file and prints how many. Reads files; no daemon needed. `chats last --json`: each agent's newest saved chat id. |
| `status` (JSON), `is-active` | Status for scripts and the bar. |

Commands that are not signals are written atomically to `$RUNDIR/command`.

---

## 9. Security model (do not weaken)

Summarized; the full text is in `docs/dev/security.md`.

- The permission hook **fails closed**: every exit path emits a decision,
  its command is `shlex.quote`d, and Claude's hook entry has
  `onFailure: "block"`.
- Paths are judged with a non-strict `resolve()` (dangling symlinks count).
  `edits` means source files inside the project only. Files that make
  something else run (`.claude/settings.json`, `.mcp.json`, `.envrc`,
  `.git/hooks`) always ask. Bash is never path-scoped.
- **Orders guard** (92c71ff): a write to `agents/`, `communal/`,
  `agent-plugins/`, `omarchy-skill/`, `~/.config/agentvoice/` or
  `shell.json` (or a Bash command mentioning those paths or
  `bar set duaneoca.agentvoice`) is asked about at **every** level,
  Trusted included, with no "allow all in this chat". A trusted Claude
  agent therefore now gets a hook on Bash/Write/Edit/MultiEdit/NotebookEdit.
  Bash matching is on command text: it catches the plain case, not a
  determined one. Trusted Codex has no hook, so for it outside-edit
  detection (Keep/Revert) is the only control.
- **Card answers** (M7, `cards.py`): an allow counts only from the overlay,
  checked by the kernel's word (SO_PEERCRED, a pidfd where the kernel has
  one, /proc): parent is the live Omarchy shell, the pipe is the shell's,
  the nonce and digest match, the screen is unlocked. Anything else denies
  the card. The orders guard's second layer asks at every level about
  `agentvoice permit`, the card socket and the old `permissions/` folder,
  and about writes to what the shell runs (`~/.config/omarchy`, this
  plugin's checkout) and the daemon's installed code (`app/`, `venv/`).
  Not sound against a same-user process set on defeating it (see
  docs/dev/security.md); below Trusted an agent cannot become one unasked.
  Since M8 it also asks about `agentvoice pass`, `collab.py pass`,
  `agentvoice chats share` and anything under `$RUNDIR/crew`: a pass the
  person files is governed only by quarantine, so an agent that filed one
  itself would step round its crew links. `CREW_WORDS` now also holds
  `agentvoice type`, `talk-to`, `try`, `guide`, `chats continue` and
  Claude Code's `cc-socks`.
- **Application agents** (on Claude Code, or on Antigravity in a closed box,
  `agy_sandbox.py`; the other backends refuse. What follows is Claude Code's guard):
  - The full guard at every level, Trusted included: the hook on every
    tool, and deny first. `decide()` runs the app gate before anything can
    allow, and every failure in it denies.
  - The fingerprint at each call: the files are read and hashed again for
    every tool call, and a change since the approval or since the launch
    denies every tool until it is approved and started again.
  - The caller word is fixed at launch, on the hook's argv (never the
    environment); `=person` is the person, and anything else must be an
    agent here. Lower-wins, one way: with a caller, the lower of the two
    levels, never raised, with no chat grant and no project folder widening
    edits.
  - Declared changes are judged before the level, with a caller: an
    undeclared change is refused at every level, and a shell change is a
    card every time.
  - Excluded paths are refused, never asked (`exclusions.py`): a tool the
    matcher cannot judge, or an unreadable ignore file, refuses every call.
  - It has no collaboration tools and searches no chat
    (`crew_mcp.starts_nothing`, `collab._caller`). Links go into it only
    (ask, delegate). Its one way out is `ask_app`, to an application agent
    its approved manifest names, with no third hop (`appasks.py`).
  - The init gate (HPC): until the daemon has checked this turn's init,
    every tool is denied (`_init_verdict`), and a turn whose init loaded
    anything unapproved is ended (`_init_refusal`).
  - Approval is only on the tab; the manifests folder and
    `appAgentApprovals` are inside the orders guard.

  What stays open (a shell's text match, a socket an agent's shell can
  delete, which only denies) is in SECURITY.md.
- Notes: `notesWrite` deny and a per-note lock beat every level through the
  crew tools; a corrupt `.meta.json` locks all notes. Who reads a note
  (section 6) is checked on every call through the crew tools and the
  notes CLI; only the person changes it. The orders guard's notes verbs
  (`write`, `lock`, `unlock`, `restore`) are also read with options before
  the verb and in the `python3 -m agentfs` form (8a79a3c). For a shell it is
  still a text match (SECURITY.md).
- Collaboration: caller identity from `SO_PEERCRED`, never from the call;
  another agent's words are never the user's approval; targets run at their
  own level in their own per-chat session.
- Agent folders refuse every symlink. The audit log never holds text.
- Glob and Grep are refused to every Claude agent (`SEARCH_REFUSED`): a search
  can't be judged before it runs.
- **Extra flags and environment variables (M17)** are checked in the
  adapter at launch against a per-program denylist (`launch_extras.py`),
  refused even after a confirm and whoever wrote the setting; a refusal
  starts no process. Variables live in a 0600 file, never in shell.json,
  never printed, logged or published.
- Spoken text and folder text **never go in argv**, because
  `/proc/<pid>/cmdline` is world-readable. Use stdin, prompt files (0600),
  or an HTTPS body.
- Transcripts, replies, folder files and agent names are untrusted in the
  UI: PlainText in QML, `safe_for_terminal` for printing, `shq` for the
  floating-terminal launcher.
- **The mic closes while the screen is locked.** Not a setting. Detection
  uses `omarchy-hyprland-session-locked`; frames are dropped before
  measurement and the HUD hides at once.
- `logSpeech` is off by default; structural log lines are never gated.
- Models are pinned by sha256 in `models.lock`. Python dependencies are
  deliberately not pinned yet.

---

## 10. Development workflow

- **Where:** in the clone, `~/Projects/agent-voice`. The plugin folder
  changes only through `bin/agentvoice-deploy` (see
  `docs/dev/installing-and-deploying.md`).
- **Before any commit:** run `./bin/agentvoice-check`: static checks
  (settings ↔ UI, parse, shellcheck-ish, pinned downloads, QML property
  lint -- qmllint's `missing-property`, and since M6 `duplicated-name` and
  `duplicate-property-binding` -- states drawn) then pytest, then a check that the run wrote nothing
  in the tree. `AGENTVOICE_BOX=1` for real installs under
  bubblewrap when `install.sh` changes. CI (`.github/workflows/check.yml`)
  runs `check` and `full` (`AGENTVOICE_NO_SKIPS=1`).
- **Tests** cover `speech_text`, `permission_hook`, `runtime.Config`, the
  adapters (recorded real turns replayed), the frame loop (fake
  `sounddevice` in `test_states.py`; `tests/frame_loop.py` drives it over a
  scripted microphone on a fake clock, 200ms of audio time per frame, and
  records every state payload), and new suites `test_agentfs`,
  `test_agentfs_migrate`, `test_preamble`, `test_agent_pages`,
  `test_tools_skills`, `test_notes`, `test_collab` (replays
  `fixtures/collab/recorded-session.json`), `test_turn_latency`. Do not test
  QML behaviour or the real microphone.
- **Deploying:** `bin/agentvoice-deploy [--install] [COMMIT]` from the
  clone; the way back is the same with an older commit.
- **Installing:** `./install.sh --yes` copies to
  `~/.local/share/agentvoice/app` and restarts the service. **This kills any
  voice turn in progress**, including the one you may be running inside. Do
  it last, or ask the user.
- **Git:**
  - Work on a branch of its own off `dev`. `main` follows `dev`.
  - **Push only to the `fork` remote (bluetooth47/agent-voice). Never push to
    duaneoca/agent-voice** (`upstream` in the clone; its push URL is
    disabled).
  - The user's own uncommitted work may be in the tree, so don't commit
    blindly.
  - End commit messages with the Co-Authored-By line.
- **Claims:** measure before asserting, and record numbers in
  `bench/FINDINGS.md`. Correct wrong claims in place.
- **The steps, and what else to update:** the skill `agentvoice-dev`.
- **The user is often using the desktop while you work:** never drive the
  real pointer.

---

## 11. Current state

Not kept here, because it goes stale:

- what each round built: `CHANGELOG.md`, newest first;
- what was measured: `bench/FINDINGS.md`;
- what is installed: `agentvoice diagnostics`, and the last line of
  `~/.local/state/agentvoice/deploys.log`;
- what nobody has tried by hand: `docs/multi-agent-hand-test.md` and
  `docs/app-agents-hand-test.md`.

`docs/app-agents/` holds the application agents' schemas, guide (`running.md`), the
skill that makes one (`make-app-agent/`) and what each backend can enforce.

---

## 12. Known issues

- **Some voice commands fire only when said alone** ("stop", "full stop",
  "take over", moving to a terminal); inside a longer sentence they go to
  the agent as ordinary text.
- **The popup resizes** as the last-heard line appears and disappears.
- The orders guard matches Bash on command text only, and so do the crew
  guard and an application agent's check on its skills' copy
  (`plugin_copy_write_refusal`; the copy is checked byte for byte again
  before every launch).
- An application agent's shell can delete or replace the init socket. That
  only denies every application agent's tools until the daemon serves a
  fresh one; it never allows.
- Card answers (M7) are checked against what a same-user process can
  forge, not against one that sets out to: a plugin dropped into the
  shell's folder, injected input through the virtual keyboard or pointer,
  or a race on the overlay's pipes through `/proc/PID/fd` all still get a
  yes. Hence "advisory for Trusted agents".

### Known gaps after the multi-agent redesign

Found in the milestones' reviews (2026-12-11) and gone through on 2026-12-22.
All but one are fixed, or were in code the popup's redesign has since removed
(`actionBusy`, the `agentActions` row). What stays:

- `wake_listen.py:Daemon._floor_refusal`: an unreadable quarantine list
  closes the main agent's open mic too; only the Guide is exempt. Kept on
  purpose: the main agent can be quarantined like any other, and a guard that
  cannot tell closes. The popup now says why it closed.

Open questions for the person, not gaps:

- A lock spares a passed chat's turn and says its held words after the
  unlock (M9).
- Whether a pass should keep the short hung-turn limit, where the person may
  be waiting to hear it (M10, a).
- A Codex image asked for in an ordinary conversation turn is still stopped
  at the short limit, because its stream is silent with nothing in flight
  (M10, b; `tests/fixtures/quiet/codex-image.json`).
- If a planning Codex turn keeps an item open all turn, a real hang there
  waits the long limit (15 minutes by default) instead of 90 s (M10, c).
- Whether an agent's pass may take the floor from someone other than itself
  (M4b).
- Whether six acting calls a minute and three queued tasks per recipient
  are the right bounds (M11).
