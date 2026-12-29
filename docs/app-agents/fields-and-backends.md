# Application agent manifest: what each field maps to, and what each backend can enforce

R2's design note, 2026-12-19, written against `app/r2` at `7252a23` (the
`dev` tip the worktree was cut from). The schema is
`manifest.schema.json`; the guide for someone making an agent was
a recipe, replaced by the skill in `make-app-agent/` and by `running.md`; the decisions to freeze are `g1-drafts.md`. Function names are
the contract; line numbers are hints.

**Status, 2026-12-21.** Sections 1 and 2 are the design as R2 drafted it,
corrected where the build changed it (the `skills`, `tools` and
`instructions` rows). Section 3 was a set of hypotheses; it now gives the
support tables as built and recorded (`APP_SUPPORT` in each adapter), and
the hypotheses it replaced are in this file's history.

## 1. Fields, and the setting or guard each maps to

"Today" means the mechanism exists in the code at `7252a23`. "New power"
means a node in `04-build-plan-v3.md` has to build it once; after that any
manifest can use it.

| Field | Maps to | Today or new |
|---|---|---|
| `manifest` | Format version. `appagents.py` (E1a) refuses any other. | new module, no new power |
| `id` | The stable agent id every guard keys on: `runtime._AGENT_ID`; the permission hook's named-agent argument (`permission_hook._named()`, `sys.argv[2]`, built by `ClaudeCode._hook_settings`); `crewLinks` `from`/`to` (`crew_links.valid_id`); the audit line's `who`; grant files (`_grant_file`). Reserved ids today are `runtime.RESERVED_IDS` (`main`, `guide`); a manifest adds `person` (the caller word's spelling), `communal` (the shared folder's name, `agentfs.COMMUNAL`) and `you` (the person in audit lines, and treated as the person by `notes.py` and `crew_mcp.py`). The schema refuses all five. An id also claimed by a voice agent makes `agent_by_id` return `None` (G1 item 27). | today, plus three reserved words |
| `name` | The display name: `runtime.display_name` / `LABEL_MAX` (40), drawn by the card (`permission_hook._label`), the popup chip (EP), the Crew map sidebar (E5). | today |
| `wakePhrase` | The wake roster: `runtime._AGENT_NAME`, `wake_listen.wanted_names` and `reconcile_crew`, the engines' grammar (`pipe.names`). Listening off (approval store, G1 item 24) takes it out. Refused when it equals the main `phrase` or a voice agent's `name` (E1b; `_agents()` drops a second claim in silence today, this must say why). | today, plus the listening switch (E0, E4a) |
| `job` | The advertised role: the roster line's `role` (`agentfs.roster_line`, cut so the line is at most `ROSTER_LINE` 380) and `list_agents`' role (E4b1, shown only along a Crew link, `Crew.reach`). Untrusted: `roster_line` already JSON-escapes it, and QML shows it as `Text.PlainText`. Inside the fingerprint (the manifest is). | today |
| `model` | A suggestion. The person's choice, kept beside the approval (G1 item 8), wins. Effective `program` picks the adapter (`adapters.load` by program name; there is no model-to-adapter map), so it decides the backend support check (section 3). `model` and `effort` follow `runtime._MODEL_NAME` and `EFFORT_LEVELS` and reach the adapter as a voice agent's do (`takes_model`, `adapters._accepts`). | today |
| `level` | The level the hook reads for a named agent: `permission_hook._settings()` takes `cfg.agent_by_id(named)["level"]`, never `level_for` (keyed by program). So `Config.agent_by_id` must find an approved application agent with its granted level (E1b). The adapter gets it through `adapters.finish()`, only if the program lists the level (`Adapter.levels`). The person may grant it or lower (G1 item 2). | today, through `agent_by_id` |
| (with a caller) | **Caller limit, lower-wins**: effective level = lower of the caller's and the application agent's; no chat grant (`granted()`) counts; no project folder widens `edits`; the caller's own tool switches do not apply. | **new power** (E2a): the caller word (G1 item 9) |
| `tools` | `read`: Claude Code's `Read`, `Glob`, `Grep`, `NotebookRead`, through `--tools` (the Guide's `builtin_tools` path in `ClaudeCode._argv`); judged by the hook's `READ_ONLY` branch. `edit`: `Write`, `Edit`, `MultiEdit`, `NotebookEdit` (`PATH_SCOPED`). `shell`: `Bash`. `web`: `WebFetch`, `WebSearch` (asked below Trusted: they reach the level check in `decide`). `desktop`: the `desktopTools` switch (`TOOL_GLOBALS`), `desktop_mcp`. `browser`: the `browserTools` switch, Claude in Chrome, whose consequential actions are asked at every level (`browser_consequence`). `mcp:NAME`, `cli:NAME`: a detected tool (`tooldetect.TOOL_ID`), approved by fingerprint like a switch (`"on:<fingerprint>"`), delivered by `tooldetect.delivery`, held at each call by `detected_refusal`. Everything else is off: `--strict-mcp-config` (always), `--tools` with only the listed built-ins. `cli:` tools are "told, not enforced" (deny rules stop `gh`, not `sh -c 'gh'`), and only reachable at all with `shell`. | built on Claude Code (E4a: `--tools` per manifest, `APP_BUILTINS`; recorded, FLIP) |
| `skills` | Built (SK; the person, 2026-12-20: "application agents should have the skills they need but nothing else"). One answer, `appagents.skill_delivery(skills, program)`, read by the launch, the hook (`skill_refusal`) and the init check. Claude Code is launched with `--setting-sources ""`, so it reads no skills folder of its own: `own` and `installed` skills are copied, as the bytes the fingerprint was made from, into the agent's plugin folder (`agentfs.app_plugin_dir`, `DATA_DIR/agent-plugins/<id>-<hex>/`, files 0400) and load as `agentvoice:FOLDER`; `builtin` `omarchy` and `agentvoice` are written there from Agent Voice's build; a `builtin` skill of the program's own is kept on by its bare name only if the adapter lists it (`APP_PROGRAM_SKILLS`, Claude Code's recorded init), and every other built-in is switched off by name (`skillOverrides`). A named skill's `Skill` call passes with no card; any other is refused. A `SKILL.md` whose front matter has a key outside `SKILL_KEYS_ALLOWED`, or that holds `` !` `` or ` ```! `, is refused (`skill_runs_things`). The copy is checked byte for byte before every turn (`app_plugin_holds`) and its folder is refused to the agent's own tools (`plugin_copy_write_refusal`). No other adapter gives skills, so a manifest naming one is refused on it. Fingerprinted per G1 item 3. | built (SK) |
| `changes` | **Declared changes**, checked only with a caller that is not the person, before the level, as `orders_write` is: a change not listed is refused at every level; a listed one is still limited by lower-wins and may put up a card naming both. `edit` entries are judged on the single target `_edit_target` gives, as written and resolved non-strictly (`_resolved`), against the listed patterns, where `*` and `**` never match a dot name; no target is refused; a match that is `_sensitive` or runs code is not silent (G1 item 4). `shell` cannot be judged: a card every time (G1 item 4). `notes`, `desktop`, `browser`, `mcp:NAME` are judged by tool name. | **new power** (E2b) |
| `instructions` | The agent's standing instructions, handed to the adapter where a voice agent's `instructions_for` text goes. Up to 4000 characters, control characters dropped (`runtime.instructions_text` does the same for a voice agent at 2000). Inside the fingerprint. An application agent gets no agent folder (G1 item 22), so no `role.md` or `personality.md` and nothing from Communal. **What a plain launch would add (G1's finding, before E4a):** a Claude Code launched with `cwd=self.cwd` and no `--setting-sources` also loads the person's `CLAUDE.md` in the CLI's config folder (which is `~/.claude` only when nothing sets `CLAUDE_CONFIG_DIR`: G1 item 3), a `CLAUDE.md`, `CLAUDE.local.md` or `AGENTS.md` in its working folder, every folder above it and folders below it, and every file those import, that folder's `.claude/` and `.mcp.json`, the person's own settings (hooks, output style, permissions, tool servers, rules, workflows), and its own auto-memory, kept per working-folder path, so it carries across launches and callers; none of them fingerprinted. An application agent is not launched that way (below). G1 item 26 drafted limiting the sources, auto-memory off, a fresh working folder per launch, a launch or turn refused while any such file sits around the working folder, guarding those names in the working folder's writable parents, and a card sentence naming whatever a recorded turn (E2a) shows still loads. **Built (E4a, T26):** `--setting-sources ""` (exactly that, an empty argument: `ClaudeCode._argv`), so none of the person's settings files, auto-memory off, a stable working folder for the person and a fresh one per caller launch, `instruction_file_near` before every launch and turn and at init, the init compared with what was approved (refusal codes `init-*`), and the card's "also reads" sentence, which the person accepts (`not-accepted` until then). | built (E4a, T26) |
| `reply.shape` | Told to the agent (appended to its instructions by the launch, E4a). Not enforced beyond the cap. | today (prompt text) |
| `reply.maxChars` | The cut on every path a reply takes back to a caller: the answer (`collab.answer_wrap`, cut at `ANSWER_MAX` 8000 today) and a delegated result (`Runtime._report`, `deliveries`, `REPORT_MAX` 2000 today). Ceiling 2000 = `REPORT_MAX`, so both paths cut at the same place. Wrapped as information, not instructions, as `answer_wrap` does now. | **new power** (E4b1): a per-agent cap |
| `excludedPaths` | **Excluded paths**: refused, never asked; the refusal names the rule and pattern. Built-in list always on, with today's `_is_secret` as its floor; ignore file only adds (G1 item 5). A path is judged as written and after following links, refused if either is excluded; a search too large to check is refused. Judged by `exclusions.py` (E3a) from the hook (E3b) before anything returns, at every level, which needs the full guard (below). The refuse-instead-of-ask pattern exists for the Guide (`guide_refusal`, and `_ask` turning every question into a denial). Only tools the matcher can judge are allowed (`read`, `edit`, `web`); the schema refuses a manifest with `shell`, `desktop`, `browser` or any `mcp:`/`cli:` tool beside `excludedPaths` (`dependentSchemas`). | **new power** (E3a, E3b) |
| `notes` | The crew server's notes tools: `read` = `CREW_READ_ONLY`, `write` adds `CREW_WRITES` (`notesWrite`, `_may_write_notes`, `Config.notes_write_for`). Communal notes only: an application agent has no folder, so no notes of its own. `none` withholds both. | today, scoped by the manifest |
| (always) | **Full guard**: launched with the hook on every tool (`GUARDED_TOOLS` `.*`), never `TRUSTED_MATCHER`, so at Trusted the hook still sees `Read`, `Glob`, `Grep`, `WebFetch` and the crew tools. For a Trusted voice agent those never reach the hook (`TRUSTED_MATCHER`). | **new power** (E2a) |
| (always) | **Deny first**: for a process launched as an application agent (a caller word in `sys.argv[3]`, or a named id in `sys.argv[2]` that has an application approval entry or a manifest folder: G1 item 9's one rule), `decide()` begins with a gate, before `guide_refusal`, `NO_EFFECT` and every free path, that denies every tool unless the caller exists and is not an application agent, `agent_by_id` finds the agent with `kind` `"app"` on this program, and the fingerprint matches. Today `_settings()` reads a missing agent as Ask and the free paths allow before the level (G1 item 9). The crew and desktop servers run the same gate in their in-process `decide()`, which runs only under `--guard`, so an application agent's servers always get `--guard` on a backend with no hook. | **new power** (E2a) |
| (always) | **Fingerprint at each call**, inside that gate: `agent_by_id` recomputes the fingerprint from the files on every call, so an edited manifest, instructions file or skill denies at the next tool call; and the fingerprint the process was launched under (`sys.argv[4]`) must equal the approved one, so a process started under files since edited and approved again is denied too (G1 item 10). | **new power** (E2a) |
| (with a caller) | **No outgoing Crew calls**: its crew server lists no collaboration and no chat tools (`crew_mcp.listed_tools`, `offers_collab`), `collaboration_for` is `off`, and the daemon refuses a call from it anyway. | today's switch, set by the daemon (E4b2a) |

The fields that need a new power, as the brief expected: the caller limit
(E2a), declared changes (E2b), excluded paths (E3a, E3b), plus three it did
not name: the full guard at Trusted (E2a), the deny-first gate with the
fingerprint check at each call (E2a), and the per-agent reply cap (E4b1). Every other field is a
setting Agent Voice already enforces, reached by a new route.

## 2. What the check adds beyond the schema

The schema already holds: the shapes and patterns (matched whole), the
five reserved ids, plain text that is not only spaces, with no controls,
separators, bidi marks, invisible or format characters, lone surrogates or
markup, edit paths under `~/` with a literal first folder and no hidden,
empty, `.` or `..` segment, no backslash and no `?`, `[` or `]`, each skill
listed once, and these rules between
fields: with `excludedPaths` only `read`, `edit`, `web`; `cli:` needs
`shell`; a `notes` change needs `notes: write`; an `edit`, `shell`,
`desktop` or `browser` change needs that tool.

The check adds what needs the machine, the settings or the other
manifests. These are E1a's (and E1b's, where it needs the settings), each
a test in E1a's own test file, and the check says each in its own words:

- the file parses with no key given twice anywhere (`json.loads` keeps the
  last in silence);
- the folder is named for the `id`; `manifest.json` at most 8 KiB;
  `instructions` at most 4000 characters after cleaning;
- no symlink anywhere inside the manifest's folder, and no path that leaves
  it, except an `installed` skill, which is found by name and followed to
  its own folder;
- `id` is not a voice agent's; `wakePhrase` is not the main phrase or a
  voice agent's name; neither, nor the job line (folded to lower case and
  single spaces), is another manifest's;
- an ignore file line starting with `!` is refused (it can only add);
- an `mcp:NAME` change's tool is in `tools`; a skill name is given once;
- no `edit` pattern can match home or above it, an ancestor of or anything
  in `_orders_dirs`, `_card_dirs`, `_crew_dirs`, the plugins folder or
  `paths.SHELL_JSON`, or a file that makes something run (`RUNS_CODE`: shell
  and session start-up files, systemd user units, D-Bus services and app
  launchers under both the default and the set XDG config and data homes,
  folders on `PATH`, git config and hooks, editor and project-tool
  settings that run commands, `NEVER_SILENT`); the list and its tests are
  G1 item 4;
- a `name` that reads as someone else (`you`, `person`, the main agent's
  or a voice agent's name, case-folded) is refused, if the person takes
  G1 item 1's recommendation;
- each `installed` skill is found, each `own` skill has
  `skills/NAME/SKILL.md`, each `mcp:`/`cli:` tool is one this machine has;
- at most 64 manifests, approved ones counted first (G1 item 19); one past
  it is refused with a reason.

## 3. What each backend enforces (the support tables, as built)

Each adapter's `APP_SUPPORT` answers, per rule and separately for the
person and for callers, "enforced" or "refused: <reason>". A rule says
"enforced" only beside a recorded turn (Claude Code's evidence, rule by rule, is
`ENFORCED_EVIDENCE` in `tests/test_permission_hook_app_gate.py`). The launch check
(`runtime.app_launch_check`, `appagents.backend_refusal`) refuses an agent
on a program whose table does not enforce every rule its manifest needs
for whoever asks, at every launch, naming the first such rule.

The rules, and who needs them (G1 item 11):

| Rule | Needed for the person | Needed for callers |
|---|---|---|
| `level` | yes | yes |
| `tools` (only the listed tools and skills) | yes | yes |
| `fullGuard` (every tool reaches the guard, fingerprint checked) | yes | yes |
| `excludedPaths` | when the manifest has them | when the manifest has them |
| `callerLimit` (caller word, lower-wins) | no | yes |
| `declaredChanges` | no | when `tools` holds anything that can change something (`edit`, `shell`, `desktop`, `browser`, `mcp:`, `cli:`, or `notes: write`) |
| `noCrewOut` | no | yes |

The tables:

| Program | For the person | For callers | Why not, in short (the full reason is on the card) |
|---|---|---|---|
| Claude Code (`claude_code.py`) | every rule enforced | every rule enforced | |
| Codex (`codex.py`) | every rule refused | every rule refused | its levels are its own approval modes; its own `~/.codex/AGENTS.md`, sub-agent tools and the account's app connectors are always there; a recorded hook runs before its shell and `apply_patch` only; nothing judges what its shell reads or writes; its shell is unguarded, so `noCrewOut` is refused too (it was a hypothesis of "enforceable" in R2's draft) |
| Gemini (`gemini.py`) | every rule refused | every rule refused | the CLI refuses headless use on this account (Code Assist for individuals), so no turn could be recorded; besides, no guard of Agent Voice's runs |
| Antigravity (`antigravity.py`) | every rule focused, at Ask only | every rule refused | agy decides what asks (in the recorded turn a read and a write ran unasked); its own tools, skills and servers load; no per-launch hook |
| Copilot (`cli_agent.py`, `copilot`) | every rule refused | every rule refused | no turn recorded (not signed in); no hook, no tool list |
| Endpoint (`openai_compat.py`) | no table: refused | no table: refused | |

So only Claude Code can run an application agent for another agent, or
enforce one for the person. Antigravity runs one for the person *focused*:
an answer "focused: <what stands in>" in the person's column means the rule
is told and nothing holds it (`daemon/focused.py`: the brief and the log).
It is never accepted for callers, and `appagents.level_on` holds such an
agent at Ask. Recorded turns: `web-agent-turn` and `visualizer-turn` under
`tests/fixtures/app-agents/antigravity/`.

Other facts from R2's reading at `7252a23`, with what became of them:

- Recorded turns of the hook deciding at Ask or Edits: none found then
  (`resume/claude-level-and-model.json` records that a session carries
  across a level change, not what the hook decided). The application agent
  turns since are under `tests/fixtures/app-agents/`.
- Launch extras (`launch_extras.py`) apply to Claude Code and Codex only;
  an application agent takes none (G1 item 22, `launch_for`), since a flag
  such as `--bare` switches the guard off.
- `carries_session_across` is `{"level", "model"}` for Claude Code and
  Codex, empty elsewhere; irrelevant to called sessions, which are fresh.
- The orders guard had two gaps (G1 item 2; E2a closed both):
  `_orders_dirs()` hard-codes `~/.config/omarchy/shell.json` where the
  daemon reads `paths.SHELL_JSON` (which follows `XDG_CONFIG_HOME`), and a
  shell command spelling a guarded folder as `$XDG_CONFIG_HOME/...` matches
  no spelling the guard makes.
- Stale comments: `permission_hook.py` near `DESKTOP_SELF_ASKED` and in
  `_sensitive` say a trusted agent "has no hook at all"; since the
  `TRUSTED_MATCHER` it has a hook on writes and the browser. Still there
  at `3aefad1` (near `DESKTOP_SELF_ASKED`).
