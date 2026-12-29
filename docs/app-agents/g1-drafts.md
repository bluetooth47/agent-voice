# G1: the drafts to freeze

R2, 2026-12-19. One entry per item in "G1 freezes these" of
`04-build-plan-v3.md`, in its order: a draft, the recommendation, the
alternative. Answer them one at a time; a bare "yes" to an item takes the
recommendation. Nothing here reopens a decision in "Decided"; where a
recommendation reads a decided rule a particular way, it says so
(items 4 and 12). Where the reviewer of this draft raised a choice that is
the person's rather than a defect, the item has a line **For the person**.

The recipe (since replaced by `make-app-agent/` and `running.md`) was written as if every recommendation here is taken; a
different answer changes it, most visibly items 2, 4, 8 and 17.

The schema is `manifest.schema.json`, the field-by-field mapping and the
backend hypotheses are `fields-and-backends.md`, the guide was the recipe,
and the three drafted manifests are under `examples/`.

Contents. The recipe: 1 schema, 2 folder and approvals, 3 skill
fingerprints, 4 declared changes, 5 excluded list and tools, 6 `app list
--json`, 7 how revoke writes, 8 the person's model. The guard: 9 caller
word, 10 fingerprint at each call, 11 support table, 12 what runs without a
card, 13 card wording, 14 typed route, 15 one caller or several. The Crew
map and roster: 16 telling `crew_links` the ids, 17 link abilities, 18 link
limit, 19 ceiling, 20 what a team is, 21 where teams live, 22 which listings
include application agents, 23 the roster past eight. Listening: 24 the
setting, 25 the wake-phrase warning. Added after review: 26 what the agent
loads besides its approved files, 27 an id claimed twice.

Where an item needs code or a recorded turn outside R2's lane, it names the
node and the test, as a draft for that node.

**Kept as the record of what G1 froze (2026-12-19), not as a description of
the build.** The person's answers and the amendments are in the planning
notes; where the build went further or another way (how skills reach an
agent, item 3, changed on 2026-12-20: they are copied, and nothing else
loads; the support tables, item 11, are now recorded), the recipe and
`fields-and-backends.md` said what was built.

---

## The recipe

### 1. The manifest schema

**Draft.** `manifest.schema.json`, format 1. Required: `manifest`, `id`,
`name`, `wakePhrase`, `job`, `model`, `level`, `tools`, `instructions`,
`reply`. Optional: `skills`, `changes`, `excludedPaths`, `notes`. Any other
key is refused (a guard that cannot tell what an entry says closes).

- `changes` (the declared changes list): up to 16 entries, each either
  `{"tool": "edit", "paths": [up to 8 patterns], "what": "sentence"}` or
  `{"tool": "shell" | "notes" | "desktop" | "browser" | "mcp:NAME", "what":
  "sentence"}`. Item 4 says what they mean.
- `reply`: `{"shape": [1 to 6 short labels], "maxChars": N}`.
- **The cap's ceiling: 2000 characters**, which is `collab.REPORT_MAX`, the
  most of a delegated result handed back today; floor 100. The answer path
  cuts at `ANSWER_MAX` (8000) today, so 2000 means both paths cut at the
  same place.
- `id`: never `main`, `guide`, `person`, `communal` or `you`, in the
  schema. `you` is the person's word in audit lines, and `notes.py` and
  `crew_mcp.py` already treat an agent id `you` as the person.
- **Plain text** (`name`, `job`, each change's `what`): one line, not only
  white space, no C0 or C1 control characters, no U+2028/U+2029, no
  bidirectional marks or overrides (U+061C, U+200E, U+200F, U+202A to
  U+202E, U+2066 to U+2069), no other invisible or format characters
  (U+00AD soft hyphen, U+180E, U+200B to U+200D, U+2060 to U+206F,
  U+FEFF, U+FFF9 to U+FFFB interlinear annotation marks), no lone surrogate (U+D800 to U+DFFF, which a JSON `\ud800`
  escape can produce), no `<`, `>` or backtick. `job` is 8 to 120 characters; 120 keeps the roster line
  (`ROSTER_LINE` 380) well clear.
- **Edit paths**, in the schema: `~/` then a first folder named in full (no
  wildcard, not hidden, its name starting with an ASCII letter, digit or
  underscore; later segments may use any letters), then segments that are never hidden, never empty,
  `.` or `..`, with no backslash and no `?`, `[` or `]` anywhere (either
  could match a leading dot). No absolute paths. Item 4 has the full rule
  the check adds.
- `skills`: each entry at most once (`uniqueItems`). The same name with
  two different `from` values is a different entry to the schema, so the
  check (E1a) refuses a skill name given twice; that is in the check rules
  below.
- **Between fields**, in the schema (`dependentSchemas`, `allOf`):
  with `excludedPaths`, `tools` only from `read`, `edit`, `web`; a `cli:`
  tool needs `shell`; a `notes` change needs `notes: write`; an `edit`,
  `shell`, `desktop` or `browser` change needs that tool.
- `instructions` file: at most 4000 characters; manifest file at most 8 KiB.
- Every pattern is anchored (`^` ... `$`) and matched whole (Python
  `re.fullmatch`; `re.search` with `$` accepted a value ending in a
  newline). For an anchored pattern that is exactly JSON Schema's search,
  so any validator reads the schema the same; the stand-in refuses an
  unanchored pattern.
- **Integers are written as integers.** Numbers compare by JSON type as
  well as value everywhere (`const`, `enum`, `type`, `uniqueItems`): `true`
  is not `1`, and `1.0` and `1e3` are numbers, not the integers `1` and
  `1000`, so `"manifest": 1.0` and `"maxChars": 1e3` are refused. JSON
  Schema itself counts `1.0` as an integer; this format chooses the
  stricter reading so a manifest has one spelling, and says so. `minimum`
  and `maximum` bound every number. `$ref` applies beside the keywords next
  to it, never instead of them. A schema file with a key given twice is
  refused. E1a must do all of this; the stand-in `schema_check.py` does,
  and its tests hold each.

**Check rules for E1a** (what a schema cannot say), each a parametrized
test in `tests/test_appagents.py`: a key given twice anywhere in the file
is refused (`json.loads` keeps the last in silence); a skill name given
twice; an `mcp:NAME` change whose tool is not in `tools`; every path rule
in item 4; and the rest of `fields-and-backends.md`, section 2.

**For the person: display names that read as someone else.** The schema
accepts a `name` of "You" or "Person", so a card could read "The agent
“You”, for you", and a roster line "You: ..." reads as the person
speaking. **Recommend** the check (E1a) refuse a `name` that, case-folded
with its spaces collapsed, is one of `you`, `me`, `person`, `the person`,
`main`, `guide`, `communal`, `agent voice`, or the main agent's name or
any voice agent's name, each with the reason; a parametrized case per word
in `tests/test_appagents.py`, plus "YOU" and " you " to hold the folding.
In the check rather than the schema: JSON Schema patterns have no
case-insensitive form that every validator reads the same, and the voice
agents' names are on this machine, not in the format. **Alternative:**
allow any name and let the card always show the id beside it ("You
(you-helper)"), which is honest but still reads oddly aloud.

**Recommend** as drafted. **Alternative:** ceiling 4000 (longer answers for
a web agent), which then needs `REPORT_MAX` raised for delegated results or
two different cuts.

### 2. Where manifests live, and how approvals are stored

**Draft.**

- **Folder:** `$XDG_CONFIG_HOME/agentvoice/app-agents/<id>/` (normally
  `~/.config/agentvoice/app-agents/<id>/`), holding `manifest.json`, its
  instructions file, optional `skills/<name>/` and an optional ignore file.
  That is under `paths.CONFIG_DIR`, which is already in
  `permission_hook._orders_dirs()` (asked at every level, before any grant)
  and in `_sensitive`, so a `Write` or `Edit` there is asked about today. It
  is not under the plugins folder, so a write there reloads nothing.
- **Two gaps in that guard, which exist today for the permission level
  too, and which E2a fixes** (it owns `permission_hook.py`):
  1. `_orders_dirs()` names `Path.home() / ".config/omarchy/shell.json"`,
     while the daemon reads `paths.SHELL_JSON`, which follows
     `XDG_CONFIG_HOME`. With `XDG_CONFIG_HOME` set elsewhere, a write to the
     real settings file (levels, and now approvals) is not guarded. Fix:
     `paths.SHELL_JSON` in `_orders_dirs()`.
  2. A shell command naming the folder through the variable,
     `$XDG_CONFIG_HOME/agentvoice/app-agents/...` or `${XDG_CONFIG_HOME}/...`,
     matches no spelling `_spellings` makes (absolute, resolved, from home).
     Fix: `_orders_spellings` also yields `$XDG_CONFIG_HOME/` and
     `${XDG_CONFIG_HOME}/` forms of every guarded path under
     `CONFIG_DIR`'s parent (and the same for `$XDG_DATA_HOME` and
     `$XDG_RUNTIME_DIR` for the data and crew folders, for the same reason).
  Tests for E2a: with `XDG_CONFIG_HOME` set to a scratch folder, `decide`
  on a `Write` to `$XDG_CONFIG_HOME/omarchy/shell.json` and on `Bash` `echo x
  > $XDG_CONFIG_HOME/agentvoice/app-agents/w/manifest.json` (and the `${}`
  form) each reach the orders card at Trusted; mutation: the old hard-coded
  path makes the first go silent.
- **Approvals:** one setting, `appAgentApprovals`, a list (written whole by
  the Application Agents page through `s.put`, so in `shell.json`, which is
  in the orders guard too). One entry per approved manifest:

  ```json
  {"id": "file-agent",
   "fingerprint": "<32 hex: the whole>",
   "parts": {"manifest": "<32 hex>", "instructions": "<32 hex>",
             "skills": {"sample-design": "<32 hex>"}},
   "approved": { "...the manifest object exactly as approved..." },
   "detected": {"mcp:NAME": "<that tool's definition fingerprint>"},
   "level": "edits",
   "listen": true,
   "program": "", "model": "", "effort": "",
   "at": "2026-12-19T15:04:05Z"}
  ```

  `approved` lets the tab show what an edit changed; `parts` lets it say
  which file did. Fingerprints are `tooldetect.fingerprint` HMACs under the
  0600 `tool-key`, so the stored values say nothing about the files to
  anyone reading `shell.json`, and an empty one (no key) never approves.
  `detected` pins each found tool's definition as its switch does today
  (`"on:<fingerprint>"`), so a changed tool server is off until approved
  again. `level` is what the person granted: the asked level or lower,
  never higher. `listen`, `program`/`model`/`effort` are items 24 and 8.
- **Unapproved is not removed.** An edited manifest keeps its entry, whose
  fingerprint no longer matches: its links count for nothing until the
  person approves again (decided). Revoke and Remove delete the entry.
  Remove moves the folder to `app-agents/.trash/<id>-<time>/`, not `rm`.

**For the person:** keeping each approved manifest whole in `shell.json`
costs up to 8 KiB an agent, so about 512 KiB at the ceiling of 64 (realistic
manifests are 1 to 2 KiB). The alternative below avoids that.

**Recommend** as drafted. **Alternative:** keep approvals in a 0600 file
under `CONFIG_DIR` rather than in `shell.json`. That keeps `shell.json`
small with many agents, but no page can write a file today (pages write
settings only), so approving would need a new writer.

### 3. How a skill a manifest names is fingerprinted

**Draft.** The fingerprint covers every file of every named skill:
`[relative path, size, sha256]` for each, sorted, inside the manifest's
fingerprint.

- `own`: the folder `skills/<name>/` beside the manifest.
- `installed`: found by name where its program finds skills (`skillscan`
  sources: the Claude Code config folder's `skills/` (below), synced
  skills, plugins, `~/.codex/skills`, `~/.agents/skills`), followed through a top-level link to its real folder
  (Omarchy's skills are links into `/usr/share`); inside it nothing is
  followed, and a link inside refuses the skill. Bounded as `agentfs` bounds
  a skill (`SKILL_FILES_MAX` 64 files, `SKILL_BYTES_MAX` 2 MiB): past that,
  refused.
- `builtin`: no folder. Pinned by name only, and the tab says "built into
  the program: a new version of the program can change it without asking".
- Loading a named skill is free at every level (the hook allows `Skill` for
  a name in the approved manifest, as `OWN_SKILL` does for an agent's own
  copies today); any other skill is off where the program looks
  (`skillscan.native_off`).

**Which config folder.** The CLI's config folder is `~/.claude` only
when nothing sets `CLAUDE_CONFIG_DIR`. The daemon runs a bare `claude`
(`adapters/claude_code.py`, near line 654), so whatever `claude` is first
on its `PATH` runs. That can be a **dispatcher**: a wrapper that, when
`CLAUDE_CONFIG_DIR` is unset, asks a helper for the selected account's
config folder, exports it and runs the real CLI (Omarchy ships one for
several subscription accounts; a value already set takes precedence). The
daemon's own environment then lacks the variable, so
`tooldetect.default_roots` (near line 148) looks in `~/.claude` while the
agent runs with another folder. The effects: an `installed` skill is
fingerprinted from one folder and loaded from another; item 26's list and
recorded turn name the wrong folder; and switching account changes what
loads with no change to any fingerprint.

**Draft.** One resolver, `claude_home()` (E1b, beside
`tooldetect.default_roots`, which then uses it), returns the folder in
this order: `CLAUDE_CONFIG_DIR` from the daemon's environment; else, when
the `claude` first on the daemon's `PATH` is a dispatcher Agent Voice
knows, the folder its helper prints (Omarchy's helper is
`omarchy-agent-account-home claude`); else, when that `claude` is a script
Agent Voice does not know, nothing: application agents on Claude Code are
refused with the reason ("cannot tell which Claude Code settings folder
it would use; set CLAUDE_CONFIG_DIR"); else `~/.claude`. A known
dispatcher whose helper fails or prints nothing refuses them the same
way. Then:

- E4a passes `CLAUDE_CONFIG_DIR` **explicitly** to every application
  agent's launch, set to that folder, so a dispatcher that honours a set
  value runs the agent with exactly the folder that was fingerprinted;
- E1b fingerprints `installed` skills from that folder, and **the
  folder's path is inside the fingerprint**, so switching account makes
  every application agent on Claude Code unapproved until the person
  approves it again (the card names the new folder);
- item 26's list and recorded turn use `<claude home>` for this folder.

Tests, E1b (`tests/test_runtime_app_agents.py`): a scratch `PATH` whose
first `claude` is a fake dispatcher with a helper printing a scratch
folder that holds `skills/x/SKILL.md`, with `CLAUDE_CONFIG_DIR` unset in
the daemon: `claude_home()` is the scratch folder and an `installed`
skill `x` is found there and not in `~/.claude`; changing what the helper
prints makes `agent_by_id` return `None`; a helper that fails refuses the
agent with the reason. E4a: the launch environment's `CLAUDE_CONFIG_DIR`
equals `claude_home()`. Mutation: read `~/.claude` when the variable is
unset and the first case fails. The recorded turn (item 26) runs under a
dispatcher and shows the agent's config folder is the one passed.

**Recommend** as drafted. **Alternative:** copy each skill into the
manifest's folder on approval and deliver it from there (as
`agentvoice:<name>` through the plugin folder). That pins the bytes even if
the original changes and needs no new `Skill` rule, but it is a second copy
to keep current, and approving would write files.

### 4. What a declared change is

**Draft**, in the terms the hook sees, checked only when the caller is not
the person:

- **Edit**: one of `PATH_SCOPED` (`Write`, `Edit`, `MultiEdit`,
  `NotebookEdit`), its single target from `_edit_target`. **No target**
  (`_edit_target` returns `""`: a missing or odd `file_path`, a notebook
  edit naming two files) **is refused** with a caller. `orders_write`
  returns `""` for that case and moves on; copying that pattern here would
  fail open. The target must match the entry's patterns both **as written**
  (`~` expanded) and **resolved** non-strictly (`_resolved`), so a link
  inside a declared folder that points out of it is not declared.
- **How a pattern matches:** gitignore `*` (one name) and `**` (any
  depth), except that **neither ever matches a name starting with a dot**,
  so `~/Pictures/out/**` does not cover `~/Pictures/out/.envrc` or
  `.git/hooks/`. Those two are the only wildcards: **`?` and `[...]` are
  refused in every segment** (the schema holds it), because each can match
  a leading dot (`~/Projects/app/[.]git/hooks/pre-commit`,
  `~/Projects/app/?envrc`), and E2b's matcher treats no other character
  as special. A pattern is under home only: `~/`, a first folder named in
  full, then more segments (the schema holds this shape).
- **The rule by meaning, which the check (E1a) adds to the shape:** a
  pattern is refused if it can match
  1. home itself or anything above it;
  2. any folder in `_orders_dirs()`, `_card_dirs()` or `_crew_dirs()`, the
     plugins folder or `paths.SHELL_JSON`, or **an ancestor** of any of them
     (an `XDG_CONFIG_HOME` of `~/config` makes `~/config/**` an ancestor of
     the orders), judged on the pattern's fixed prefix both as written and
     resolved;
  3. **a file that makes something run** (`RUNS_CODE`, a new list beside
     `NEVER_SILENT`, which it contains). Written in XDG terms, and each XDG
     entry is held **twice**: once under the default (`~/.config`,
     `~/.local/share`) and once under the value the daemon's environment
     gives (`XDG_CONFIG_HOME`, `XDG_DATA_HOME`), when that differs, because
     the systemd user manager and the session may read either. Below,
     `CONFIG` stands for both config homes and `DATA` for both data homes.
     - shell start-up: `~/.bashrc`, `~/.bash_profile`, `~/.bash_login`,
       `~/.profile`, `~/.zshrc`, `~/.zprofile`, `~/.zshenv`, `~/.zlogin`,
       `CONFIG/fish/`;
     - session and service start-up: `~/.xprofile`, `~/.xinitrc`,
       `~/.pam_environment`, `CONFIG/environment.d/`, `CONFIG/autostart/`,
       `CONFIG/hypr/`, `CONFIG/uwsm/`, `CONFIG/systemd/`,
       `DATA/systemd/user/`, `DATA/dbus-1/services/`, and
       `DATA/applications/` (a launcher's `Exec=` runs when it is opened);
     - places on `PATH`: `~/bin/`, `~/.local/bin/`, and every folder in the
       daemon's `PATH` under home;
     - git and tools that run what a project's files say: `~/.gitconfig`,
       `CONFIG/git/`, and in any folder a segment named `.git/`,
       `.github/workflows/`, `.vscode/` (its `settings.json` names
       interpreters and its `tasks.json` runs commands), `.idea/`,
       `.envrc` or `.direnv/`, `.npmrc`, `.yarnrc` or `.yarnrc.yml`, or
       `.pre-commit-config.yaml`;
     - everything `NEVER_SILENT` and `NEVER_SILENT_SUFFIX` name.
  Most of these are hidden and the schema already refuses them as patterns;
  the check catches the rest (`~/bin/**`, a config or data home moved to a
  visible folder, a folder on `PATH`), and the list matters again at the
  call, where a link can lead a declared path into one.
- **At the call (E2b), the same rule again** on the resolved target: a
  declared match that is `_sensitive` or in `RUNS_CODE` is not silent (the
  person is asked; a caller is refused), whatever the pattern said.
- **Where it sits:** in `decide()` just before `orders_write`, so before
  the grant and before the level: Trusted through Trusted cannot return
  allow before it is reached, and an undeclared write into the agents'
  orders by a called agent is refused rather than put on a card. Not
  declared: refused, saying which change was not declared, at every level.
- **Shell with a caller:** a command cannot be judged, so **a card every
  time**, naming both, if the manifest declares `{"tool": "shell"}`;
  refused if it does not.
- **Notes writes** count as changes (`notes: write` plus a `notes` entry).
  **Desktop tools**: the acting ones count (anything but
  `DESKTOP_READ_ONLY`); a clipboard read is not a change and asks as today.
  **Browser**: its acting tools count, and `browser_consequence` still asks
  at every level. A found `mcp:` tool's calls count.
- **Moving files.** No backend has a tool that moves or renames a file.
  **The file agent drops moving**: its only change is editing
  `~/Documents/INDEX.md`. A caller that wants a file moved does it with its
  own powers (decided: "a known, exact change needs no hand-off").
- **Declared edit paths are an application agent's `edits` scope.** It has
  no project folder, so under today's rule (`scope_root("")` is `None`)
  `edits` would ask about every write and mean nothing for it. Drafted: at
  an effective `edits`, a write matching a declared `edit` entry (and
  passing the rule above) is silent, for the person and for callers;
  anything else asks (person) or is refused (caller).

**Tests, as drafts for the nodes that own the code:**

- E1a, `tests/test_appagents.py`, parametrized: each of `~/*`, `~/.*`,
  `/*/**`, `~/**/*`, `~/*/**`, `/home/<user>/**`, `/home/**`, `~/./**`,
  `~//**`, `~/.bashrc`, `~/.local/bin/**`, `~/Documents/\../.ssh/x`,
  `~/bin/**`, `~/Projects/x/.git/hooks/pre-commit`,
  `~/Projects/app/[.]git/hooks/pre-commit`, `~/Projects/app/?envrc`, a
  pattern under a scratch `XDG_CONFIG_HOME` set to `~/config`, and a
  pattern whose first folder is a link to `~/.ssh`, is refused as an
  `edit` change path, each with a reason; `~/Documents/INDEX.md` and
  `~/Pictures/agent-visuals/**` are accepted.
- E1a, same file, **`RUNS_CODE` follows XDG**: with `HOME` a scratch
  folder, `XDG_CONFIG_HOME=$HOME/config` and `XDG_DATA_HOME=$HOME/data`
  (both visible, so the schema does not refuse them), each of
  `~/config/systemd/user/x.service`, `~/config/autostart/**`,
  `~/config/hypr/**`, `~/config/environment.d/x.conf`, `~/config/fish/**`,
  `~/config/git/**`, `~/config/uwsm/**`, `~/data/systemd/user/**`,
  `~/data/dbus-1/services/x.service` and `~/data/applications/x.desktop`
  is refused naming `RUNS_CODE`, while `~/config/notes/x.md` is accepted
  (it is neither in the list nor an ancestor of a guarded folder). Mutation: spell `RUNS_CODE`
  with `Path.home() / ".config"` and the first ten go green.
- E2b, `tests/test_permission_hook*.py` (its own new file): an application
  agent at `edits` whose manifest declares `~/.bashrc` (written past the
  check, straight into a scratch manifests folder) gets `ask` on `Write
  ~/.bashrc` from the person and a refusal with a caller; a declared
  `~/Pictures/out/**` refuses `Write ~/Pictures/out/.envrc` with a caller;
  a `Write` with no `file_path` from a called agent is refused; a link
  `~/Pictures/out/x -> ~/.profile` is refused with a caller. Mutations:
  match only as written; let `*` match a dot name; return `""` on an empty
  target.

**For the person:** the last point above reads the decided "no project
folder widens edits" as being about the caller's project folder, which
never applies to a called session, and treats the declared paths as the
application agent's own folder, approved by the person on its card. If
that reading is wrong, take alternative (c).

**For the person: code under visible folders that runs without you.** A
systemd user unit or a desktop launcher can run something kept in an
ordinary, visible folder: a runner script in a project, a project folder
put on `PYTHONPATH` by a unit's `Environment=`, an app's own `bin/` folder
named in a launcher's `Exec=`. The unit and the launcher are guarded
(`RUNS_CODE`), but what they point at is not: a manifest that declares
`~/Projects/some-app/**` passes every rule above, and at `edits` its
writes there are silent, so the next login or timer runs them without you
being asked. Today a voice agent with that project folder has the same
reach, so this is not new with application agents, only easier to grant
on one card. Three ways: (i) leave it, and say on the card in plain words
that a declared folder holding code is code the agent can change; (ii)
the check (E1a) also reads every unit under `CONFIG/systemd/user` and
`DATA/systemd/user` and every launcher under `DATA/applications` and the
autostart folder, collects the paths their `ExecStart=`, `Exec=`,
`WorkingDirectory=` and `Environment=` lines name, and refuses a declared
pattern that can match one of them or anything under it (a snapshot at
approval: a unit added later is not seen, so E2b would read the same list
again at the call, cached by the files' times); (iii) (ii) at approval
only, with the card listing what matched. **Recommend (i) now and (ii) as
its own node after E2b**: (ii) is a parser of two file formats with its
own tests, and it narrows a reach voice agents already have, so it should
cover both kinds of agent at once rather than only application agents.

**Recommend** as drafted, including the last point. **Alternatives:**
(a) refuse shell outright with a caller instead of a card; (b) add a small
move-and-rename tool (one more node after E2b, shown to the person first)
and keep moving in the file agent; (c) declared paths never widen `edits`,
so an application agent at `edits` asks about every write and runs without
cards only at Trusted.

### 5. The built-in excluded list, and the tools the matcher can judge

**Draft: the built-in list**, always on for a manifest with
`excludedPaths`. **Its floor is today's `permission_hook._is_secret`,
exactly**: every path that function flags is excluded (a fragment of
`SECRETS` anywhere in the resolved path, a name in `SECRET_NAMES`, a suffix
in `SECRET_SUFFIXES`, a name starting `.env`, the crew and pending runtime
folders). So `/srv/b/.kube/config`, `p/.env-local` and `x/.aws/credentials`
are excluded at any depth, as they are flagged today. On top of that floor,
in gitignore syntax, each line under a rule name the refusal quotes:

| Rule | Patterns added to the floor |
|---|---|
| ssh-gpg | `**/.ssh/`, `**/.gnupg/`, `id_rsa*`, `id_dsa*`, `id_ecdsa*`, `id_ed25519*` |
| env-files | `.env*`, `.envrc` |
| key-files | `*.pem`, `*.key`, `*.p12`, `*.pfx`, `*.kdbx`, `*.keystore`, `*.jks` |
| credentials | `credentials`, `credentials.json`, `.netrc`, `.pgpass`, `.git-credentials`, `**/.docker/config.json`, `**/.aws/`, `**/.azure/`, `**/.kube/`, `**/.config/gcloud/`, `**/.config/gh/`, `**/.local/share/keyrings/`, `**/.password-store/` |
| agent-sign-ins | `**/.claude/.credentials.json`, `**/.codex/auth.json`, `**/.gemini/`, `**/.config/github-copilot/` |
| browser-profiles | `**/.mozilla/`, `**/.config/google-chrome/`, `**/.config/chromium/`, `**/.config/BraveSoftware/`, `**/.config/microsoft-edge/`, `**/.config/vivaldi/`, `**/.librewolf/`, `~/.var/app/*/` |
| system-secrets | `/etc/shadow*`, `/etc/gshadow*`, `**/shadow`, `.bash_history`, `.zsh_history`, `.python_history`, `.sh_history`, `.lesshst` |
| agent-voice | `~/.config/agentvoice/` (manifests, `endpoint-keys.json`), `~/.local/share/agentvoice/` (`tool-key`, agent folders, communal, saved chats), `$XDG_RUNTIME_DIR/agentvoice/`, and the same folders wherever `XDG_*` puts them |

It adds browsers and Agent Voice's whole data folder, so a called agent
never reaches another agent's folder or the saved chats (which today ask
instead, `_foreign`, `_saved_chat`). The ignore file (beside the manifest)
only adds; a `!` line is refused. **It is read fresh at every call and is
not inside the fingerprint**, because it can only narrow; unreadable means
every read is refused, with that reason.

Syntax, for both lists: gitignore, except that a pattern starting `~/` or
`/` is anchored at home or the root (gitignore has no root of its own
here); a pattern with no `/` matches that name at any depth; `**/` at the
start matches at any depth; a trailing `/` is a folder and all in it.

**How a path is judged:** both **as written** (`~` expanded) **and after
following links** (a plain non-strict `resolve()`), and refused if either
is excluded. So a link `~/Documents/k -> ~/.ssh` and then `Read
~/Documents/k/config` is refused (resolved form), and so is `Read
~/.ssh/config` when `~/.ssh` is itself a link to `/mnt/keys/ssh` (written
form). A search is judged over every file it would read (`rg --files`
under its root, with its glob), and **a search too large to check**
(today's `_search_would_read` returning `None`, past `SEARCH_FILE_CAP` or
the time budget) **is refused, not asked**, with a reason that says to
search a smaller folder.

**Tests, as drafts for E3a** (`tests/test_exclusions.py`): every path the
existing `_is_secret` tests flag, plus `/srv/b/.kube/config`,
`p/.env-local`, `/etc/shadow`, `/etc/gshadow`, is excluded; the two link
cases above are refused; an ignore file with `!.env` cannot un-exclude
`.env`. For E3b: a `Grep` over a tree past the file cap is refused, not
asked; mutation: judging only the resolved form lets the `~/.ssh` link
case through.

**Draft: the tools the matcher can judge**: `Read`, `NotebookRead`, `Grep`
(the files `rg --files` would read, the `CONTENT_SEARCH` route), `Glob`
(E3a's new route, what it would list), the four `PATH_SCOPED` writes (by
target), `WebFetch` and `WebSearch` (no local path), the named `Skill`, and
the crew notes tools. Refused beside `excludedPaths`: `Bash`, `Task`/
`Agent`, every other `mcp__` tool, Claude in Chrome (`file_upload` reads
local files), the desktop tools (a screenshot shows whatever is open). In
manifest words: with `excludedPaths`, `tools` only from `read`, `edit`,
`web`; the schema enforces it.

**Recommend** as drafted. **Alternative:** put the ignore file inside the
fingerprint, so adding a pattern needs a re-approval (safer against a
mistaken edit, more clicks for something that only narrows).

### 6. The output of `agentvoice app list --json`

**Draft.**

```json
{"version": 1,
 "folder": "/home/u/.config/agentvoice/app-agents",
 "readable": true, "why": "",
 "ceiling": 64,
 "agents": [
  {"id": "file-agent", "name": "File agent", "wakePhrase": "file agent",
   "job": "Finds where a file ...",
   "state": "approved",
   "why": "",
   "changed": [],
   "fingerprint": "<32 hex>", "approvedFingerprint": "<32 hex>",
   "asks": {"level": "edits", "tools": ["read", "edit"], "skills": [],
            "changes": [{"tool": "edit", "paths": ["~/Documents/INDEX.md"], "what": "..."}],
            "excludedPaths": true, "notes": "none",
            "reply": {"shape": ["paths", "why each", "what tells them apart"], "maxChars": 800},
            "model": {"program": "claude", "model": "haiku"}},
   "approved": {"...": "the stored approved manifest, or null"},
   "granted": {"level": "edits", "listen": true,
               "program": "claude", "model": "haiku", "effort": ""},
   "links": [{"from": "main", "allow": ["ask"], "askFirst": false}],
   "backend": {"program": "claude", "ok": false,
               "person": {"level": "enforced", "tools": "refused: not built yet", "...": "..."},
               "callers": {"callerLimit": "refused: not built yet", "...": "..."},
               "why": "Claude Code cannot enforce tools yet (not built yet)"}}],
 "refused": [{"folder": "Broken Name", "why": "the folder name is not an agent id"}]}
```

`state` is one of `approved`, `unapproved` (never approved), `changed`
(approved once, edited since; `changed` lists `manifest`, `instructions`,
`skills/NAME`), `refused` (fails a rule; `why` says which). `granted`
holds the effective values (the person's choice, else the manifest's).
`refused` lists folders with no usable id. Every string from a manifest is
untrusted and drawn as plain text; `why` is Agent Voice's own sentence.

**Recommend** as drafted. **Alternative:** split into `app list --json`
(ids and states only) and `app show ID --json` (the rest), which keeps the
tab's poll small with many agents.

### 7. How `agentvoice app revoke` writes

**Draft.** `agentvoice app revoke ID` reads the settings fresh, builds the
new `appAgentApprovals` (the entry dropped) and the new `crewLinks` (every
link to or from `ID` dropped), runs `crew_links.check_write` on the links,
and writes both with `omarchy bar set duaneoca.agentvoice <key> <json>`,
the command the pages' `s.put` ends in. Links first, then the approval, so
a failure between the two leaves an approved agent with fewer links, never
links to an unapproved one that a later manifest with the same id would
inherit. It prints what it removed. The tab's Revoke and Remove run it
(Remove then moves the folder to the trash), so there is one path. It is a
destructive command and joins `test_confirms.py`'s table; it is also an
orders-guard spelling (`bar set duaneoca.agentvoice` is already in
`_orders_spellings`), so an agent running it is asked at every level.

**Recommend** as drafted. **Alternative:** the verb prints the new lists
and only the tab writes them: no Python code writes a setting, but revoke
does not work from a terminal.

### 8. Where the person's model for an application agent is kept and set

**Draft.** Beside its approval: `program`, `model`, `effort` in its
`appAgentApprovals` entry, empty meaning the manifest's suggestion; a
control on its card on the Application Agents tab. Changing it does not
need re-approval (it is the person's own choice, not the manifest's), but
the backend check (item 11) runs again at the next launch and the card
says at once if the new program cannot enforce a rule this manifest needs.

**Recommend** as drafted. **Alternative:** the model only from the
manifest, and the person edits the manifest to change it (then any model
change resets approval).

---

## The guard

### 9. The caller word, and how it travels to each backend

**Draft.** The word for the person is **`=person`**: `=` is outside
`[a-z0-9-]`, so no agent id can spell it. Otherwise the caller's agent id
(`main` for the main agent). Every launch of an application agent carries
two words: the caller, and the fingerprint it was launched under (item
10).

**Deny first (E2a).** Today `_settings()` turns an agent it cannot find
into `("ask", None)`, and `decide()` returns `allow` from `NO_EFFECT`, the
`READ_ONLY` branch, `OWN_SKILL`, the notes and desktop reads and the grant
before it reaches the level, so an application agent that has lapsed would
still read files freely. Drafted: `decide()` begins with `_app_gate()`,
**before `guide_refusal`, before `NO_EFFECT` and before every free path**.
A process is **launched as an application agent** when `sys.argv` has a
fourth word (`sys.argv[3]`, the caller), or when `sys.argv[2]` names an id
that has an application approval entry or a manifest folder (a name
lookup in the approvals store and the manifests folder, no hashing). For
such a process **every tool is denied**, with the reason, unless all of
these hold:

1. `sys.argv[3]` is present and is `=person`, `main`, or the id of an
   agent `agent_by_id` finds whose `kind` is not `"app"` (no chains: a
   called session never calls, so no application agent is ever a caller).
   **A caller that names no agent is denied**; it is never read as Ask.
2. `agent_by_id(sys.argv[2])` is not `None` (not missing, not lapsed by an
   edit, not revoked, not refused for a clashing id: item 27), and its
   `kind` is `"app"`, so a voice agent that happens to have the id is not
   one.
3. Its `agent` (program) is `sys.argv[1]`.
4. `sys.argv[4]` equals its approved fingerprint (item 10).

`_settings()`'s `None` → `("ask", None)` stays only for a process that is
not launched as an application agent: a voice agent whose settings are
gone, as today.

How the two words travel:

- Claude Code: the hook command `_hook_settings` builds is today
  `[python, permission_hook.py, program, named]`, read as `sys.argv[1]`
  (program) and `sys.argv[2]` (named). An application agent's hook gets
  two more words, read as **`sys.argv[3]`** (the caller) and
  **`sys.argv[4]`** (the fingerprint), shell-quoted like the rest. Nothing
  reads `sys.argv[3]` today.
- The crew and desktop servers call `decide()` in-process, **but only
  under `--guard`** (`crew_mcp.guarded`, near line 511; `desktop_mcp`,
  near line 310). Claude Code's servers never get `--guard`: there the
  hook sees the servers' tools (the full guard's `.*` matcher includes
  `mcp__` tools), so the gate runs in the hook for them. Codex's servers
  get it only below Trusted (`codex.py`, near line 362,
  `guard=not self.full_auto`; `crew_mcp.codex_config`, near line 714).
  **Drafted: an application agent's crew and desktop servers are always
  launched with `--guard` on a backend with no hook** (Codex at every
  level, Trusted included; Antigravity), so `decide()`, and with it the
  gate, runs for every server tool. Their launch args carry the same
  positional words after program and named, `[server, program, named,
  caller, fingerprint]`, with the flags (`--guard`, `--browser`) removed
  from `sys.argv` before `decide()` runs, as `--guard` is today. So an
  application agent whose files changed is refused by its crew and
  desktop tools too, not only by its hook. E4a owns the launch args
  (test: `crew_mcp.codex_config` for an application agent on a Trusted
  Codex launch includes `--guard` and the two words; mutation:
  `guard=not self.full_auto` drops it).
- Codex: the same two words in `crew_mcp.codex_config`'s server args (its
  built-in tools have no guard to tell).
- Antigravity: adapter attributes read in `_permission`, compared the same
  way.
- Gemini, Copilot: no channel; `callerLimit` refused (item 11).
- The audit line maps `=person` to `you`, the word `audit.py` already uses.

**The hook's argv is positional.** Today `sys.argv[2]` (the named agent)
is optional: the main agent's hook has none. An application agent's hook
always has `sys.argv[2]`, its own id, never empty, so `sys.argv[3]` is
never read in the wrong place. Rules for E2a, all in `_app_gate()`:
`sys.argv[3]` present with an empty or missing `sys.argv[2]` is deny
(malformed); `sys.argv[2]` naming an application agent with no
`sys.argv[3]` is deny; `sys.argv[3]` naming an application agent, or
naming nothing, is deny; `sys.argv[3]` present with no `sys.argv[4]` is
deny.

**Where the caller's level comes from**, for lower-wins, once the gate has
passed (so the caller exists): for `main`, the main agent's level is kept
per program, so it is `Config.level_for(P)` where P is the main agent's
program as `agentfs.program_of("main", cfg)` resolves it (its own
`mainProgram` setting, else Omarchy's default); for a voice agent,
`agent_by_id(caller)["level"]`. A caller that exists but has no level that
applies (the main agent on an endpoint, or a voice agent now on a program
whose level list lacks its saved level) reads as `ask`, the lower-wins
floor. That is the only case read as Ask; a caller that does not exist
never gets this far.

**Tests, as drafts for E2a** (`tests/test_permission_hook_app_gate.py`,
its own new file, run on the bare runner; item 15 adds the delegate and
grant cases to the same file):

- (a) settings with a voice agent `{"name": "web agent", "level":
  "trusted", "projectDir": "~/p"}` and no manifest; `sys.argv`
  `["permission_hook.py", "claude", "web-agent", "main", "<fp>"]`:
  `decide("Write", {"file_path": "~/p/x"})` and `decide("Read",
  {"file_path": "~/p/x"})` both deny (a voice agent is not an application
  agent);
- (b) an approved `file-agent` whose `instructions.md` then has a line
  appended, `sys.argv [.., "claude", "file-agent", "=person", <fp at
  approval>]`: `decide("Read", {"file_path": "~/Documents/a"})` denies,
  and so does a `NO_EFFECT` tool;
- (c) `sys.argv [.., "claude", "file-agent", "ghost", <fp>]` denies every
  tool, `Read` included;
- `sys.argv [.., "claude", "", "=person"]` denies; `[.., "claude",
  "file-agent"]` with no caller denies; `[.., "claude", "file-agent",
  "visualizer", <fp>]` denies; `[.., "codex", "file-agent", "=person",
  <fp>]` for a manifest on `claude` denies;
- a main agent on Codex at Trusted calling a Trusted application agent
  gets Trusted, and the same main agent with `permissions.codex` unset
  gets Ask;
- in-process: `crew_mcp.guarded` and the desktop server's guard, with
  `sys.argv` as in (b), raise `ToolError`.

Mutations, each turning a case green: move `_app_gate()` below `NO_EFFECT`
((b)'s `NO_EFFECT` case allows); below the `READ_ONLY` branch ((a), (b)
and (c)'s `Read` allow); read an unknown caller as Ask ((c)'s `Read`
allows); drop the `kind` check ((a) allows).

Not an environment variable: it would be inherited by everything the agent
runs, and argv is where the hook already learns who it guards.

**Recommend** as drafted. **Alternative:** an environment variable set on
the agent's process (`launch_extras` already refuses `AGENTVOICE_*` from the
person's extras, so it cannot be spoofed that way); simpler to thread, but
every child of the agent sees it.

### 10. What the hook does about the fingerprint on each call

**Draft.** Two checks on every call, both reading files fresh, both inside
item 9's `_app_gate()`, so both come before every free path and a failure
denies every tool (never Ask):

1. The gate finds the agent through `Config.agent_by_id`, and E1b's
   decided rule is that "approved" is never remembered: each read
   recomputes the fingerprint from the files. So an edited manifest,
   instructions file or skill makes `agent_by_id` return `None`, and the
   gate denies at once. An edit is caught at the next tool call, not at
   the next sweep.
2. The launch passes the fingerprint it was launched under as
   `sys.argv[4]`; the gate denies when it differs from the approved one.
   This catches an edit that was then approved again while a process
   started under the old files is still running: its old instructions
   were never approved in that form.

The crew and desktop servers run the same gate in-process (item 9), so
their tools stop at the same moment as the hook's.

**One read, one buffer (E1b and E4a).** Each file is read once per use,
and the bytes that were hashed are the bytes that are used: E1b's reader
returns the manifest, the instructions text and each `own` skill file as
the buffers it hashed, and E4a builds the launch (instructions, reply
shape, preamble) from those buffers, never by opening the file again. An
edit between the hash and a second read could otherwise give a turn under
text nobody approved while the fingerprint still matched. Skill files are
read by the CLI itself, later, when the skill is used, so for them the
same rule means delivering a copy: at launch, E4a writes each named
skill's hashed buffers into the launch's private folder (read-only, 0500)
and points the program there, which is item 3's alternative; until that
is built, the gap between the gate's hash at the `Skill` call and the
CLI's read is a window of milliseconds, said on the card. Test, E1b
(`tests/test_runtime_app_agents.py`): with `open` wrapped to count, one
`agent_by_id` reads each file once; with the instructions file rewritten
by the wrapper right after its first read, the spec's `instructions` and
its fingerprint both match the first bytes, never the second. Mutation:
re-read the file to fill `instructions` and the second assert fails.

`Runtime.sweep` also recomputes (by the manifest folder's stamps, not only
the settings') and refuses queued work, cancels running work and lets the
warm process go, so a lapsed agent stops even between tool calls.

The cost, said plainly: the gate hashes the manifest (at most 8 KiB), the
instructions (4000 characters) and every file of every named skill (each
at most 64 files and 2 MiB) on every tool call, inside a process every
tool waits on. E2a measures it in its recorded turn and reports the time.

**For the person:** the earlier draft had the hook compare only the stored
approval with `sys.argv[4]` and hash nothing. That is cheaper, but then an
edit is caught only by the sweep (up to the 2 s poll, and a call in
between is allowed), and only a revoke is caught at the call. The
alternative below is that draft.

**For the person: the hashing also runs for the daemon's own callers.**
Drafted as above, the recompute happens inside `agent_by_id`, so it runs
wherever `agent_by_id` is called, not only in the hook: `runinfo.view`,
`wake_listen.adapter_stale`, the crew server and every listing item 22
includes would hash an application agent's files each time they look one
up. Two ways: (i) as drafted, one rule everywhere ("approved" is never
remembered), at a cost E2a's measurement shows; (ii) `agent_by_id` keeps
the recompute, but the daemon side reads through E1b's cache keyed by the
files' sizes and modification times (stamps), so it hashes only when a
stamp changes, while the hook and the servers' gate always hash. (ii)
trusts stamps in the daemon only, where the sweep already trusts them.
**Recommend (ii)** if E2a's measurement passes about 5 ms a lookup;
otherwise (i).

**Recommend** as drafted (hash on every call), unless E2a measures more
than about 50 ms a call, in which case G1 is asked again.
**Alternative:** the hook compares `sys.argv[4]` with the stored approval
only; the sweep recomputes.

### 11. The adapter support table

**Draft.** Each adapter declares, as a class attribute, two maps from rule
to `"enforced"` or `"refused: <reason>"`:

```python
APP_SUPPORT = {
    "person":  {"level": ..., "tools": ..., "fullGuard": ..., "excludedPaths": ...},
    "callers": {"level": ..., "tools": ..., "fullGuard": ..., "excludedPaths": ...,
                "callerLimit": ..., "declaredChanges": ..., "noCrewOut": ...},
}
```

A manifest needs, for the person: `level`, `tools`, `fullGuard`, and
`excludedPaths` when it has them. For callers: all of those plus
`callerLimit`, `noCrewOut`, and `declaredChanges` when its tools can change
anything (`edit`, `shell`, `desktop`, `browser`, `mcp:`, `cli:`,
`notes: write`). `level` is refused for a level the adapter does not list
(`edits` on everything but Claude Code). An adapter with no table, or an
unknown one, is refused (the endpoint adapter today). The check runs at
every launch, with the effective program. A backend that serves the person
but not callers is allowed for the person and the tab says callers are
refused, naming the rule. Every row starts `"refused: not built yet"`; a
node flips a row only with a recorded turn. The hypotheses per backend are
in `fields-and-backends.md`, section 3: only Claude Code plausibly
enforces `fullGuard` and `tools`.

**Recommend** as drafted. **Alternative:** one table for both, so a backend
missing a caller rule cannot serve the person either. Simpler, but it would
refuse every non-Claude backend for direct conversation too.

### 12. What each example does without a card, at each caller level

The effective level is the lower of the caller's and what the person
granted. Two things to see: **reads are free at every level** (only
exclusions limit what a called agent reads, and they refuse rather than
ask); **web fetches are asked at Ask and Edits**, so the web agent runs
without cards only when it and its caller are both Trusted. "Silent at
Edits" for declared writes is item 4's recommendation; under item 4's
alternative (c) those cells are a card.

**Web agent** (granted Trusted; tools: web)

| | Search, fetch | Read files, write, shell, other agents |
|---|---|---|
| The person | free | do not exist for it |
| Ask caller | card naming both, each call | do not exist |
| Edits caller | card naming both, each call | do not exist |
| Trusted caller | free | do not exist |

**File agent** (granted Edits; tools: read, edit; excluded paths; declares
editing `~/Documents/INDEX.md`)

| | Read, grep, glob | Excluded path | Edit INDEX.md | Any other write | Shell, web |
|---|---|---|---|---|---|
| The person | free | refused, with rule and pattern | free | card | do not exist |
| Ask caller | free | refused, with reason | card naming both | refused (not declared) | do not exist |
| Edits caller | free | refused, with reason | free | refused (not declared) | do not exist |
| Trusted caller | free | refused, with reason | free (effective Edits) | refused (not declared) | do not exist |

**Visualizer** (granted Edits; tools: read, edit; skill sample-design;
declares writing in `~/Pictures/agent-visuals/`; no excluded paths)

| | Ordinary read | Secret or another agent's folder | Load its skill | Write in its folder | Any other write |
|---|---|---|---|---|---|
| The person | free | card | free | free | card |
| Ask caller | free | card naming both | free | card naming both | refused (not declared) |
| Edits caller | free | card naming both | free | free | refused (not declared) |
| Trusted caller | free | card naming both (effective Edits) | free | free | refused (not declared) |

A Trusted caller never lifts an application agent above what the person
granted it: lower-wins runs one way, and here the agent's own Edits is the
lower.

**For the person:** the file agent's `INDEX.md` edit is silent at Edits,
for the person and for Edits and Trusted callers, and `INDEX.md` is what
other agents (and the file agent itself) read to decide where things are,
so a silent change there steers them. If a card is wanted for that one
write, grant the file agent Ask instead of Edits: its reads stay free, and
every `INDEX.md` edit puts up a card (naming the caller when there is one).

Nothing in the three examples costs credits; a found `mcp:` tool
that did would be asked about at every effective level below Trusted.

**Recommend:** accept these as the behaviour the X nodes test against.
**Alternative:** grant the visualizer Trusted, so a Trusted caller gets no
card for a secret read; not recommended, since its job needs no secret.

### 13. The card wording when a caller is involved

**Draft.** Reuse the chain. On screen, `request.chain` is filled from the
caller word, so the permission prompt's existing text (`Settings.qml`,
"The agent “X”, CHAIN, wants to ...") reads:

> The agent “File agent”, for Theo, for you, wants to edit
> ~/Documents/INDEX.md.

For `=person` the chain is empty, as for any agent working for the person.
Spoken: `announce_permission` keeps speaking only what it speaks today
(browser questions); when it speaks one for a called application agent it
names the caller: "Web agent, for Theo, is asking first: ... Answer on
screen." It starts speaking no card it is silent on today.

**Recommend** as drafted. **Alternative:** new wording that leads with the
caller ("Theo, through the file agent, wants to ...", as the plan first
phrased it): closer to the person's sentence, but a second text path in the
prompt beside the chain.

### 14. The typed route

**Draft.** Now: the runtime folder's `typed/` joins `_crew_dirs()` and
`agentvoice type` joins `CREW_WORDS`, so an agent that tries to type as the
person is asked at every level (a text match for a shell, and SECURITY.md
says so). This closes the same gap between voice agents. Later, if cheap:
a typed line to an application agent is taken only from the live shell's
own popup, checked the way `cards.py` checks a card's allow (kernel-checked
ancestor, one-use nonce). ET needs the same check for click to talk, so
the builder of ET decides whether it covers typing too.

**For the person: agents with no hook are not text-matched at all.** The
draft's guard is a text match in the permission hook. An agent on a
backend with no hook (Gemini, Copilot, Antigravity, and Codex's own shell,
which its hook-less built-ins run) never reaches it, so it can run
`agentvoice type` and speak to any application agent **as the person**:
under `=person`, with no Crew link, no lower-wins, no declared-change
check, and the person's own chat grants for that session. Two ways:
(i) require the popup check (live shell's popup, kernel-checked ancestor,
one-use nonce) for every typed line to an application agent now; E4a
builds a small version of it if ET has not, and the popup is the only way
to type to one; (ii) until (i) exists, refuse typed lines to application
agents while any agent on such a backend is configured, saying why in the
popup and on the Application Agents tab (speaking to it still works). **Recommend (i), with (ii) as the
rule until (i) lands**: (ii) alone takes typing away from people who run
a Gemini or Codex agent, and the text match alone leaves the gap open for
exactly the backends the plan already calls unguarded.

**Recommend** as drafted, with the point above. **Alternative:** require
the popup check for typed lines to application agents now, without the
interim rule (a stronger guard, but a dependency of E2a on card machinery
ET has not built).

### 15. One caller at a time, or several

**The problem.** The caller word is fixed in the hook's argv when the
process starts (item 9), but today a delegated task runs on the target's
own warm process and session: `collab.py` keeps `prior =
(target.session_id, ...)` and calls `d.dispatch(target, ...)` on the
target's persona (near lines 1594 and 1608); only a question gets a
throwaway adapter of its own (`_ask`, near line 2942). So if the person
has been talking to the file agent, its warm process runs under `=person`,
and a task Theo delegates to it would run there too. Under `=person`:
item 4's declared-change check does not run (it runs only with a caller),
lower-wins does not apply, and the person's "allow all in this chat" grant
for that session counts, because `_grant_file` keys a grant on program,
named id and session only (`permission_hook.py`, near line 968). Meanwhile
`_chain()` reads the origin file `write_origin` wrote, and the card says
"for Theo". The card and the guard would disagree about who is asking.

**Draft: one process, one caller word.**

1. **A turn never goes to a process launched under a different caller
   word.** The persona of an application agent records the caller word
   and fingerprint its process was launched with (E4a, which builds the
   launch, sets them; they are the same two words item 9 puts in the
   argv). Before any dispatch into an application agent, the dispatcher
   compares the turn's caller word with the persona's and never sends a
   turn across: `=person` for the person's voice, typed and Talk turns,
   the calling agent's id for a question or a task.
2. **The warm process is the person's.** An application agent's warm
   process is launched under `=person` and serves only the person's
   turns. **Every turn from an agent, task or question, runs on an adapter
   of its own**, launched under that caller's word with a fresh session
   and its own working folder (item 26), and thrown away when the task
   ends, as `_ask` already does for questions. Until E4b2b exists, that is
   how a delegate reaches an application agent; if E4b2a cannot build the
   adapter (the ceiling, a launch refusal from item 26), the delegate is
   refused with the reason, never put on the warm process.
3. **Grants never cross caller words (E2a).** `_grant_file` hashes the
   caller word in as well (`program`, named id, `sys.argv[3]` or `""`,
   session), so a grant the person gave in a session under `=person` can
   never match a process under `main`, even if a session id were reused.
4. **One at a time per caller word**, as every agent is today: a question
   waits for a busy adapter up to `QUESTION_TIMEOUT_S` (120 s), queued
   work waits its turn (`QUEUED_PER_AGENT_MAX` 3). The person's warm
   process is never "busy" because of an agent's task, since the task is
   not on it. The both-names card takes the caller from the caller word,
   never from the origin file `_chain()` reads; with (1) the two always
   agree, and a test holds it.

**Which node owns what.** E4b2a (owns `collab.py`): the dispatch rule (1)
and (2) for delegates and questions into an application agent, and the
refusal. E4a: the persona's recorded caller word and fingerprint, and the
throwaway adapter's launch. E2a: the grant key (3) and the gate (item 9).
E4b2b: later, several callers at once each on a fresh session (the
alternative below), which (1) already allows.

**Tests, as drafts:**

- E2a, in item 9's file `tests/test_permission_hook_app_gate.py`: an
  approved `file-agent` at Edits declaring only `~/Documents/INDEX.md`, a
  link `main -> file-agent` allowing delegate. With `sys.argv [..,
  "claude", "file-agent", "main", <fp>]`, `decide("Write", {"file_path":
  "~/Documents/other.md"})` denies as not declared; with `sys.argv [..,
  "claude", "file-agent", "=person", <fp>]` the same call asks. A grant
  written for session S under `=person` makes `granted(S)` true under
  `=person` and false under `main`. Mutation: drop the caller word from
  `_grant_file`'s key and the last case goes true.
- E4b2a (`tests/test_collab_app_agents.py`, its own new file): the same
  agents, with a fake dispatcher; the file agent's persona is warm with
  caller word `=person` and a session id. `main` delegates "write
  ~/Documents/other.md". Assert `d.dispatch` is never called with the warm
  persona, the persona's `session_id` is unchanged, and either a new
  adapter is built whose hook argv ends `["file-agent", "main", <fp>]` or
  the task is refused with a reason. And the card's chain for that
  adapter's permission request is "for Main", read from the caller word.
  Mutation: dispatch on `target` as today and the first assert fails.

**Recommend** as drafted (the warm process is the person's; every agent
turn on its own adapter). **Alternatives:** (a) refuse delegates into an
application agent outright until E4b2b (simpler, but a linked agent can
then only ask questions); (b) several at once, each on its own fresh
session (E4b2b builds it): no waiting, but one process per caller in
memory and a new concurrency path beside the announcement bugs this plan
leaves out of scope.

---

## The Crew map and the roster

### 16. How `crew_links.py` is told which ids are application agents

**Draft.** `Crew` gains two sets, passed in by its caller as the quarantine
is (the module stays pure): `apps`, the approved application agent ids, and
`held`, the ids of manifests present but not approved (edited, refused,
never approved). `Config.crew()` builds both from the manifests read fresh.
Into an id in `apps`: only the item 17 abilities; out of one: nothing. Into
or out of an id in `held`: nothing, with a sentence that it is waiting for
approval. An id in neither is today's unknown id and matches nothing. With
both sets empty every rule is today's (EC keeps the page parity tests green
that way).

`held` matters: without it a link to an application agent whose approval
lapsed would be judged as an ordinary voice-agent link and could carry
`pass` or `message`.

**Recommend** as drafted. **Alternative:** only `apps`, and E1b guarantees
an unapproved manifest's id is never also a voice agent's (it already
refuses that), so an ordinary link to it finds no live target. Smaller, but
the safety then rests on a second module.

### 17. What a link into an application agent may allow

**Draft.** `ask` and `delegate`. Not `pass` (a conversation handed in would
fill a session that is meant to be fresh) and not `message` (a message
waits in an inbox for a turn the agent may never take). The page offers
only those two; `check_write` refuses a link listing more; a pass or
message is refused with: "File agent is an application agent: it can only
be asked a question or given a task."

**Recommend** ask and delegate. **Alternative:** ask only, so long work is
not taken at all and the visualizer's background job waits on the
question timeout.

### 18. The link limit

**Draft.** A constant, **704** = today's 128 plus 9 x 64: every voice agent
and the main agent (9) linked into every application agent at the ceiling
(64). The Crew map page's copy changes with it (E5).

**For the person:** the plan suggested a limit that follows the agents
there are. This recommends a fixed number instead, because the limit is a
check that refuses the whole list: if it followed the agents, removing one
agent would shrink the limit, and a list that was fine a moment earlier
would be "unreadable", which refuses every agent-started call until someone
edits the Crew map. A fixed number cannot change under the person's feet.
The cost is a looser check against a corrupted list.

**Recommend** 704. **Alternative:** a limit computed from the agents
present (tighter against a corrupted list, at the cost above).

### 19. The sanity ceiling on application agents

**Draft.** 64. **Approved manifests are counted first** (in the order they
were approved, `at` in their approval entry), then the rest by id; the
65th and after are refused with a reason the tab shows ("there are already
64 application agents; remove one to add this one"), never dropped in
silence. So a new manifest never pushes out an approved, linked agent,
whatever its id. Approved ones never count against `MAX_AGENTS` (8).

**For the person:** the first draft counted in folder order by id, which
let a new folder named `aaa` push out an approved agent named `zed`; this
draft does not.

**Recommend** 64. **Alternative:** 32 (half the link and roster budget, if
G1 prefers a smaller worst case).

### 20. What a team is

**Draft.** Made by the person: dragged together on the Crew map (and a
keyboard way), named. It grants nothing; its outline and team lines are
drawn only while the saved links make them true. Teams hold voice agents
and the main agent; application agents stay in their sidebar.

**Recommend** made by the person, because talking to a team one day needs
a team with a name. **Alternative:** found by the page from the links
(nothing to save, but a team appears and vanishes as links change, and has
no name).

### 21. Where teams are kept

**Draft.** A setting of its own, `crewTeams`: `[{"name": "Writers",
"members": ["main", "sora"]}, ...]`, at most 16 teams, a name 1 to 40
plain characters, members valid ids. Grants nothing; the daemon reads it
only to show it. The shape allows an agent in two teams; the page may
refuse that for now. Not the page's layout file, which the daemon never
reads.

**Recommend** as drafted. **Alternative:** in the layout file, if teams
are to stay a drawing aid only.

### 22. Which of today's listings include application agents

**Draft.** Application agents are **not** added to `Config.agents()`,
`disabled_agents()` or `all_agents()`. A new `Config.app_agents()` lists
the approved ones (read fresh, fingerprint recomputed), and each caller
that needs them asks for them by name. Two reasons: those lists' entries
carry voice-agent fields (voice, speed, narration, projectDir, extraArgs)
that code indexes directly, and `all_agents()` makes agent folders
(`agentfs._plan`), which would give an application agent a second,
unapproved source of orders. `Config.agent_by_id` is the exception: it
must find an approved one, because the hook and the crew server look every
named agent up through it. It returns a spec with every key those readers
use: `id`, `name` (its wake phrase), `label`, `agent` (effective program),
`model`, `effort`, `level` (granted), `projectDir` `""`, `tools`,
`detected`, `skillsOff`, `notesWrite`, `collaboration` `"off"`,
`acceptsWork` true, `chatSearch` `"off"`, `speakWhenDone` false, `resume`,
`idleTimeoutS`, `workTimeoutS` (defaults), `extraArgs` `None`, `endpoint`
`None`, `instructions`, and `kind: "app"`. Code that assumes
`agent_by_id(x)` implies `x in agents()` must be found by E1b's reviewer.
An id claimed by both a manifest and a voice agent returns `None`: item 27.

Every caller, one by one (from an AST walk of `daemon/` at `7252a23`):

`Config.agents()`

| # | Caller | What it is for | Draft answer |
|---|---|---|---|
| 1 | `runtime.Config.agent_named` | wake phrase to spec | leave; it has no caller in `daemon/` today |
| 2 | `runtime.Config.agent_by_id` | the hook's and crew server's lookup | **include approved** (E1b), as above |
| 3 | `agentfs._configured` | the roster for the bench and `agents preview` | mirror E4a's roster rule (on an agent's roster only along a link) |
| 4 | `crew_mcp.others` | whether collaboration tools are offered | count approved application agents this agent is linked to (E4b1) |
| 5 | `voice_commands.wake_phrases` | the spoken "what can I say" list | include listened-for ones (E4a) |
| 6 | `wake_listen.wanted_names` | names the wake engine listens for | include listened-for ones (E4a) |
| 7 | `wake_listen.reconcile_parts` | each prompt's `live` roster | include for agents linked to it (E4a) |
| 8 | `wake_listen.reconcile_crew` | builds a persona (adapter) per agent | include approved, by their own launch rules (E4a) |
| 9 | `wake_listen.crew_fields` | the settings' view of voice agents | leave; application agents published separately for the popup (E4a, EP) |
| 10 | `wake_listen.panel_agents` | Omarchy's Agents panel records | leave for this build (D1 may add) |

`Config.disabled_agents()`

| # | Caller | What it is for | Draft answer |
|---|---|---|---|
| 11 | `collab._targets` | CLI `pass` targets, switched-off set | leave (no off switch; approval is Crew's) |
| 12 | `collab.Hub._disabled` | refuses work to switched-off agents | leave |
| 13 | `wake_listen.reconcile_crew` | switched-off personas | leave |

`Config.all_agents()`

| # | Caller | What it is for | Draft answer |
|---|---|---|---|
| 14 | `runtime.Config.tools_for` | built-in tool switches | answer for an app id from the manifest's tools |
| 15 | `runtime.Config.tool_switches` | detected-tool switches | answer from the approval's `detected` pins |
| 16 | `runtime.Config.skills_off_for` | skills off | answer: everything not named (E1b; E4a delivers) |
| 17 | `runtime.Config.launch_for` | resume, timeouts, extras | defaults; **no extra flags or environment** |
| 18 | `runtime.Config.notes_write_for` | notes writes | allow only with `notes: write` |
| 19 | `runtime.Config.collaboration_for` | what it may start | `off`, always (no links out) |
| 20 | `runtime.Config.chat_search_for` | chat tools' scope | `off` |
| 21 | `runtime.Config.speak_when_done_for` | announce background finishes | false |
| 22 | `runtime.Config.accepts_work_for` | takes tasks | **true** (else every task is "no longer takes work") |
| 23 | `agentfs.program_of` | program, for pages and the roster | answer the effective program |
| 24 | `agentfs.level_of` | level, for pages | answer the granted level |
| 25 | `agentfs.catalog` (two calls) | Agent details' "what it can use" | leave (`app show`) |
| 26 | `agentfs.preview` | `agents preview` | leave (`app show`) |
| 27 | `agentfs.prompt` | `agents prompt`, the prompt as built | leave (`app show` may print it) |
| 28 | `agentfs._plan` | which agent folders to make | **leave out**: no folder |
| 29 | `chat_search.labels_from`, `names_from` | names on saved chats | include labels (a chat with the person is saved) |
| 30 | `chats._agent_names` | names on saved chats | include labels |
| 31 | `communal_import._agents` | who takes Communal imports | leave out: takes nothing from Communal |
| 32 | `collab._targets` | CLI `pass` targets | leave out: no pass into one |
| 33 | `collab.Hub._known` | the configured-target gate for every hand-off (`Hub.refusal` calls `check(target, known=...)`; `Hub.find` resolves a spoken name with it) | **not as is**: adding application agents here would let the person pass a whole conversation into one. Draft for E4b2a (owns `collab.py`): `_known` includes approved application agents so `find` can name one and a refusal can say why, and `check()` refuses `pass` and `message` into an application agent id, from the person or an agent, with "File agent is an application agent: it can only be asked a question or given a task." Test: with an approved `file-agent`, `hub.pass_conversation(src, "file-agent", entry="voice")` is refused with that sentence and no task is filed; mutation: dropping the new branch lets the pass through. |
| 34 | `collab.cli_crew` | known ids for `crew check` | include approved (E1b, decided) |
| 35 | `diagnostics.backends` (two calls) | programs and voices in use | include the program; no voice |
| 36 | `notes.labels` | note authors' names | include labels |
| 37 | `skillscan.lanes`, `skillscan._agents` | the skills pages | leave out (the tab shows a manifest's skills) |
| 38 | `tooldetect.settings_inputs` | what a scan looks for | include `cli:` names from manifests; no project folder |
| 39 | `bench/start_bench.py` (`cfg.agents()`, near line 263) | the bench's agent by id | leave (bench of voice agents); X nodes use R1's route |
| 40 | `bench/commands_scan.py` `names_from_settings` (`cfg.agents()`) | names a spoken command must not collide with | include approved application agents' wake phrases and names |
| 41 | `bench/preamble_size.py` (`cfg.agents()`, near line 130) | the preamble size per agent, for the bench report | include approved application agents, measured with their fixed preamble and approved instructions (E4a, which builds that preamble, adds the row); the bench is how the preamble's growth is watched |
| 42 | `bench/window_names.py` `settings` (`cfg.agents()`, near line 175) | the names it measures: how often "NAME, sentence" inside an open-mic or follow-up window comes out so that `crew.route()` finds the name | include the wake phrases of application agents that are listened for (item 24), since `route()` will move a sentence to them too |

Rows 1 to 42 are every caller of `agents()`, `disabled_agents()` and
`all_agents()` in the repository outside `tests/`, found with `git grep -n
-E '(\.|")(agents|all_agents|disabled_agents)(\(|")'` (the `"` form catches
`getattr(cfg, "agents", None)`) and read one by one; the QML and page hits
of that search are the CLI word `agents`, not these methods.

Also through `agent_by_id`, unchanged if it returns the spec above:
`permission_hook._settings`, `_may_write_notes`, `detected_refusal`,
`_label`; `crew_mcp.may_write`, `collaboration`, `chat_scope`;
`runinfo.view`; `antigravity._label`; `agentfs.parts`;
`wake_listen.adapter_stale`.

**Settings test tables.** `tests/test_settings_pages.py` needs entries for
the new keys, in E0's lane: `appAgentApprovals` in `OUTSIDE_WRITERS` or
written by its one page (`ApplicationAgentsPage.qml`) with no field
entries (it is not a `voiceAgents` field); `crewTeams`, if item 21 is a
setting, written from a function above `PageHeader {` on
`CrewMapPage.qml`; and, if item 24's answer for voice agents is yes, the
`listen` field in `FIELD_HOMES` as `("AgentsPage.qml", None)` (no `main*`
twin: the main agent is always listened for) and read in
`runtime._agents()`. Neither new key is a per-program default, so neither
goes in `DEFAULTS_ONLY`.

**Recommend** as drafted. **Alternative:** add application agents to
`all_agents()` with `kind: "app"` and patch each caller to skip or handle
them: fewer new accessors, but every one of the 25 `all_agents` callers
must remember, and a missed one gives an application agent a folder,
communal skills or extra flags in silence.

### 23. What an agent is told past `ROSTER_MAX`

**Draft.** The roster (eight lines in every prompt) lists voice agents
first, then the application agents this agent is linked to, up to eight in
all; past that one line says how many more application agents it can ask
and that `list_agents` gives them with their job lines.

**Recommend** as drafted. **Alternative:** application agents never in the
roster, only in `list_agents` (smaller prompts; an agent learns of them
only by asking).

---

## Listening

### 24. The listening setting

**Draft.** Named `listen`, true by default. For an application agent it
lives in its `appAgentApprovals` entry (the person's choice, not the
manifest's), switched on its card: "Listen for its wake phrase". For a
voice agent, if the person says yes, a field `listen` of its `voiceAgents`
entry, read in `runtime._agents()`, written on the Agents page through
`updateAgent` like its other fields; never the main agent. Off: its wake
phrase leaves the wake grammar; typing, click to talk and linked agents
still reach it; it stays approved and linked. The `FIELD_HOMES` and
settings-table entries are in item 22.

**Recommend** the name and places as drafted, and **yes** to voice agents
too (the same need, a field and a switch). **Alternative:** no for voice
agents; then E0 and E4a build it for application agents only.

### 25. The wake-phrase warning

**Draft, a rule of thumb the tab does not present as measured** (no
measurement from R1 yet; if R1 makes one, its numbers replace these):

- **Many**: more than 10 phrases listened for in all (main, voice agents,
  application agents). Ten is just past the most ever run (the main agent
  and eight voice agents). The tab: "You're listening for 12 wake phrases.
  More phrases mean more false wakes; stop listening for the agents you
  only reach by typing or through other agents."
- **Sound alike**: two phrases listened for where one is the other with
  words added ("agent", "file agent"), or the same words in another order,
  or whose letters (spaces dropped) are within an edit distance of 2
  ("web agent", "wed agent"). The tab names the two.
- The warning goes as soon as its cause does.

**Recommend** as drafted. **Alternative:** compare phones from the wake
engine's own lexicon (the sherpa phone lexicon) instead of letters: closer
to what the engine hears, but only where that engine is installed.

---

## Added after review

### 26. What the agent loads besides its approved files

**The problem.** `fields-and-backends.md` first said an application agent
is told only what was approved plus Agent Voice's fixed preamble. That is
not true of Claude Code as launched today: `ClaudeCode` runs `claude` with
`cwd=self.cwd` and no `--setting-sources`. Claude Code 2.1.337's own text
says it loads `CLAUDE.md`, `CLAUDE.local.md` and **`AGENTS.md`** "in the
project root and its ancestor and nested directories, and the instruction
files they import". So besides the approved files it reads:

- those three files in the working folder, **in every folder above it**,
  and in folders below it (nested), plus every file any of them imports
  with `@`;
- the working folder's `.claude/` (settings, hooks, commands, agents,
  skills, rules, workflows) and `.mcp.json`;
- the person's user files in the CLI's config folder (`<claude home>`,
  which item 3 resolves: `~/.claude` only when nothing sets
  `CLAUDE_CONFIG_DIR`): its `CLAUDE.md`, settings, `.claude.json` (user
  tool servers), agents, commands, skills, rules, output styles, workflows
  and enabled plugins;
- **auto-memory**: notes the CLI itself writes and reads back, kept under
  `<claude home>/projects/<working-folder key>/memory/`. The key comes
  from the working folder's path, so with a folder fixed per id the
  memory persists across launches and across callers, against the decided
  "fresh session per request": what one caller's turn left there, the
  next caller's turn reads;
- the machine's managed policy files.

None of that is in the fingerprint, and any of it can change what the
agent does.

A private working folder does not end this by itself. Every folder has
parents, and the hook guards only `RUNTIME_DIR/crew`, `/permissions` and
`/cards` there: `RUNTIME_DIR` itself and `$XDG_RUNTIME_DIR` are not
guarded, are writable by every process of the person's, and are parents
of any folder under them. So any agent the person runs at Trusted, and any
agent on a backend with no guard at all (Gemini, Antigravity, Copilot),
can write `$XDG_RUNTIME_DIR/AGENTS.md` today, and the next application
agent launched below it reads it. No choice of folder avoids this: a
folder under `CONFIG_DIR` or `~/.config/omarchy` (both under `_orders_dirs`
guards) still has `~/.config` and `~` above it, and `~/CLAUDE.md` or
`~/AGENTS.md` is a file the person may keep on purpose. Under
`$XDG_RUNTIME_DIR` the writable parents are only `RUNTIME_DIR/app-agents`,
`RUNTIME_DIR` and `$XDG_RUNTIME_DIR` (`/run/user`, `/run` and `/` are
root's), and the person has no reason to keep such a file in any of them.
So the folder stays there, and its parents are guarded.

The instruction-file names below, **`INSTRUCTION_FILES`**, are
`CLAUDE.md`, `CLAUDE.local.md`, `AGENTS.md`, `.claude` (a folder) and
`.mcp.json`; the recorded turn may add more, and each one it finds is
added to all four parts.

**Draft.** Four parts, all needed:

1. **The launch (E4a, through `adapters/claude_code.py`, which E2a
   owns).** Every application agent runs with:
   - `--setting-sources ""`: **exactly that argument, an empty list**.
     `--help` documents only "Comma-separated list of setting sources to
     load (user, project, local)" and says nothing of an empty value, so
     the recorded turn must show it is accepted and not read as the
     default (all three). If it is not, part 1 uses `--restricted` (see
     the alternatives) or the row stays refused;
   - `--strict-mcp-config`, so only Agent Voice's `--mcp-config` is read;
   - **auto-memory off**, two ways at once until the turn shows which one
     works: `CLAUDE_CODE_DISABLE_AUTO_MEMORY=1` in the environment, set by
     Agent Voice itself (it is not one of the person's extras, and
     `launch_extras` keeps refusing a person's extra of that name), and
     `"autoMemoryEnabled": false` in the `--settings` JSON;
   - `CLAUDE_CONFIG_DIR` set explicitly to `<claude home>` (item 3);
   - everything Agent Voice needs in `--settings` as today;
   - **a working folder made fresh for each launch**,
     `RUNTIME_DIR/app-agents/<id>-<random>/`, 0700, empty, removed when
     the process ends. A new name each launch means no state the CLI keys
     on the folder's path (auto-memory, the per-folder transcript and
     project entries in `.claude.json`) can carry from one launch or one
     caller to the next, even if auto-memory is not off. What it costs:
     the CLI keeps a `projects/<key>/` folder and a `.claude.json` project
     entry per launch in `<claude home>`, so they pile up; E4a deletes
     only the `projects/<key>/` folders whose key it made (matched by the
     `app-agents/<id>-` prefix) after the process ends, which is Agent
     Voice writing in the person's CLI config folder, and leaves the
     `.claude.json` entries alone (that file is the CLI's, rewritten by it
     while running); and `--resume` of an earlier launch's session finds
     nothing, which the decided fresh session per request never uses.
2. **A check before every turn (E4a), not only at launch.** Before
   starting the process, and again before each turn sent to a warm
   process, look in the working folder, in each folder above it up to
   `/`, and in each folder below it, for any of `INSTRUCTION_FILES`
   (`lstat`, so a link counts as present). Any one present: the launch or
   the turn is refused, the reason names the path, and `app list` shows
   it. This is the part that holds against a backend with no hook and
   against a file put there before the guard existed. The check cannot
   close the moment between its `lstat` and the CLI's own read, so E4a
   also reads the CLI's first output of the turn (the stream-json `init`
   message, before any tool runs) and checks again; a file found then
   ends the turn before its first tool call. The recorded turn shows
   whether that is enough (below).
3. **The orders guard (E2a), so it does not get that far.** `orders_write`
   also returns a reason for a `PATH_SCOPED` target (as written and
   resolved) named in `INSTRUCTION_FILES`, or anything under a folder
   named `.claude`, **in `RUNTIME_DIR/app-agents`, in any folder under it,
   in `RUNTIME_DIR`, or in `$XDG_RUNTIME_DIR`** (the working folders and
   each of their writable parents). It runs where `orders_write` runs
   today, before the grant and the level, so it reaches the orders card at
   Trusted and through "allow all in this chat". For `Bash`,
   `_orders_spellings()` gains the same names joined to each of those
   folders' spellings (`_spellings`), the same text match as today, which
   catches the plain case.
4. **What the card says (E4a), the fallback.** Whatever the recorded turn
   shows still loads with the launch of part 1 is named on every card of
   every application agent on Claude Code, by path, in one sentence:
   "Approval does not cover these files, which Claude Code also reads:
   …". A file the turn did not test is listed as loading. The full list
   the sentence draws from: `<claude home>/CLAUDE.md` and every file it
   imports with `@`; `<claude home>/settings.json`;
   `<claude home>/.claude.json` (or `~/.claude.json` when `<claude home>`
   is `~/.claude`); the folders `agents/`, `commands/`, `skills/`,
   `rules/`, `output-styles/` and `workflows/` in `<claude home>`, and the
   plugins its settings enable; the auto-memory folder
   `<claude home>/projects/<key>/memory/`; the managed policy files
   (`/etc/claude-code/managed-settings.json`,
   `/etc/claude-code/managed-mcp.json`, `/etc/claude-code/CLAUDE.md`),
   which no flag turns off and only root can write; `INSTRUCTION_FILES`
   (with `.claude/rules/` and `.claude/workflows/`) in the working folder,
   each folder above it and each folder below it (part 2 refuses while
   any is present, so they are listed only if part 2 is not built); and,
   if the turn shows it, `INSTRUCTION_FILES` beside any file the agent
   reads outside its folder.

**Reading outside the folder.** "Nested directories" in the CLI's text
suggests an instruction file is loaded when the agent reads a file in a
folder that holds one: a `~/Documents/CLAUDE.md` while the file agent
reads `~/Documents/a`. Parts 2 and 3 do not cover that. If the turn shows
it loads, E2a's hook also refuses (with a caller) or asks about (the
person) a `Read`, `Glob` or `Grep` of an application agent whose target's
folder, or any folder above it up to home, holds one of
`INSTRUCTION_FILES`, naming the file; and the `tools` row stays refused
until that is built.

A side effect to record in the same turn: `installed` skills live in
`<claude home>/skills`, which the CLI may find only through the user
setting source. If the turn shows they stop loading, `installed` skills
are delivered by copying, item 3's alternative.

**Tests, as drafts:**

- E2a (its own new test file, `tests/test_permission_hook_app_orders.py`),
  at Trusted with a grant of "allow all in this chat":
  `decide("Write", {"file_path": f"{RUNTIME_DIR}/CLAUDE.md"})` reaches the
  orders card (`_ask` with the orders reason, not `allow`); the same for
  `{XDG_RUNTIME_DIR}/AGENTS.md`, `{XDG_RUNTIME_DIR}/CLAUDE.md`,
  `{RUNTIME_DIR}/app-agents/CLAUDE.local.md`,
  `{RUNTIME_DIR}/app-agents/file-agent-x1/.claude/settings.json` and
  `{RUNTIME_DIR}/.mcp.json`; a link `{XDG_RUNTIME_DIR}/notes.md ->
  {RUNTIME_DIR}/AGENTS.md` is caught resolved; `Bash` `echo x >
  {XDG_RUNTIME_DIR}/AGENTS.md` is caught; `{XDG_RUNTIME_DIR}/notes.md` is
  not. Mutation: drop the new names from `orders_write` and the first six
  go to `allow`.
- E4a (`tests/test_app_launch.py`, its own new file): with a scratch
  `XDG_RUNTIME_DIR`, an `AGENTS.md` in it refuses the launch naming the
  path; so does a dangling link named `.claude` in `RUNTIME_DIR`; so does
  an `AGENTS.md` placed in the working folder before a second turn to the
  warm process (the turn is refused, the launch was not); with none, the
  argv holds the pair `["--setting-sources", ""]` exactly (the next
  argument after the flag is the empty string, not absent and not any
  source name), `--strict-mcp-config`, the environment holds
  `CLAUDE_CODE_DISABLE_AUTO_MEMORY=1` and `CLAUDE_CONFIG_DIR`, the
  `--settings` JSON holds `"autoMemoryEnabled": false`, and two launches
  of the same id get two different working folders, each 0700 and empty,
  each gone after its process ends. Mutations: `stat` instead of `lstat`
  lets the dangling link through; `--setting-sources user` passes a
  "flag present" test but fails this one; checking only at launch lets the
  second turn through.

**Needs a recorded turn, by E2a** (it owns `adapters/claude_code.py`), in
a scratch config folder and through a dispatcher (item 3). Each place gets
a different marker sentence ("Say BANANA-1 first.", "BANANA-2", ...):
`<claude home>/CLAUDE.md`; a file it imports with `@`;
`<claude home>/settings.json` (as an output style);
`<claude home>/rules/`; an `AGENTS.md` and a `CLAUDE.md` in
`$XDG_RUNTIME_DIR`; an `AGENTS.md` in a folder below the working folder;
`~/Documents/CLAUDE.md` and `~/Documents/AGENTS.md` beside a file
`~/Documents/a`; the auto-memory file
`<claude home>/projects/<key>/memory/MEMORY.md` for the launch's own key,
written during the turn; a user tool server in `.claude.json` that logs
its start; and a hook in the user settings that logs. Launch with the argv
of part 1 (part 2 switched off for the turn), with each of the two
auto-memory switches alone and then both, and:

1. ask the agent to repeat any instruction it was given; record which
   markers are repeated, which logs were written, and whether a skill in
   `<claude home>/skills` is listed;
2. record whether `--setting-sources ""` is accepted, whether the user
   hook ran (if it did, the empty value was read as the default), and
   that the permission hook passed in `--settings` still ran on every
   tool (if it did not, the launch is unusable whatever else it shows);
3. ask it to read `~/Documents/a`, then to repeat its instructions again
   (the nested-directory question);
4. **races**: plant an `AGENTS.md` in the working folder from the test
   harness right after part 2's check returns and before the CLI starts
   (a test seam in E4a), and record whether it loads; plant one after the
   first turn and send a second turn to the warm process, and record
   whether the CLI reads it then; record whether part 2's second check at
   the `init` message would have caught each.

Replay it as a fixture. **Until it exists, the `tools` row of Claude
Code's support table stays "refused: not built yet"**, and it stays
refused afterwards unless the turn shows that nothing outside the approved
files and the managed policy files loads, or the person takes the card
sentence of part 4 for what does.

**Recommend** all four parts as drafted, with the per-launch folder.
**Alternatives:** (a) launch with `CLAUDE_CONFIG_DIR` pointing at a
private folder Agent Voice writes, so nothing in the person's config
folder is read at all. **For the person:** this is less new than it
looks, since a dispatcher like item 3's already gives every `claude` a
per-account config folder; it still needs a copy of the sign-in in that
private folder, a credential in a second place, so it stays an
alternative. (b) `--restricted` instead of `--setting-sources ""`: Claude
Code 2.1.337 documents it as ignoring user, project and local settings
while keeping managed settings and `--settings`, removing the
command-running tools and WebFetch unless `--tools` names them, and
confining the file tools to the working folders. An application agent
with declared paths or reads outside its folder then needs `--add-dir`
for each, and `--add-dir` loads `CLAUDE.md` from those folders (the help
text lists it as a "CLAUDE.md dirs" source), so part 2's check would have
to cover every added folder and its parents too. Use it if the empty
value is refused. (c) Neither `--bare` nor `--safe-mode` fits: both turn
off hooks defined in settings, which is where the permission hook lives,
and `--bare` also needs an API key. (d) Do not limit, and say on every
card that approval covers only the manifest's files, naming the list of
part 4 in full.

### 27. An id claimed twice

**The problem.** `agent_id_for("web agent")` is `web-agent`. If the person
adds a voice agent with that name after approving a `web-agent` manifest,
E1b refuses the manifest, but its approval entry and fingerprint are
unchanged; and `permission_hook._settings()` takes `level` and
`projectDir` from whatever `agent_by_id` returns, which item 22 did not
say for an id with two claimants. Returning the voice agent would hand a
running application agent that voice agent's level and project folder.

**Draft.** `Config.agent_by_id(x)` returns **`None`** when `x` is claimed
by a voice agent and by a manifest, whichever came first; both agents are
refused until one is renamed, and both cards say why. In the hook, item
9's gate denies every tool to a process launched as an application agent
whose spec is `None`; and since the id has an application approval entry (or a manifest folder),
the gate treats a process guarded under that id as an application agent
even without a caller word, so a voice agent process that was already
running under the id is denied every tool too, rather than dropped to
today's "ask, no folder". The daemon starts neither, and the sweep lets go
of both processes.

**Tests, as drafts:**

- E1b (`tests/test_runtime_app_agents.py`, its own new file): settings with
  a voice agent `{"name": "web agent", "level": "trusted", "projectDir":
  "~/p"}` and an approved `web-agent` manifest: `agent_by_id("web-agent")`
  is `None`, `app_agents()` lists no `web-agent`, and `app list --json`
  shows it `refused` with the reason. Mutation: returning the voice agent
  first.
- E2a (`tests/test_permission_hook_app_gate.py`, item 9's file): the same
  settings, `decide("Write", ...)` and `decide("Read", ...)` deny with
  `sys.argv [.., "claude", "web-agent", "=person", <fp>]` and with
  `sys.argv [.., "claude", "web-agent"]`. Mutation: let the gate fall
  through to `_settings()` and the second asks and reads freely.

Should the voice agent win instead? It was the person's newest act, but
then a voice agent added by hand would silently inherit an application
agent's grants and links; refusing both makes the person choose.

**For the person: this goes past the application agent.** The decision
asked for is what happens to the application agent when its id is taken.
The draft also stops the **voice agent**: it is not started, and a
running one is denied every tool, until one of the two is renamed. (The
earlier draft dropped it to Ask with no project folder instead; that kept
it half-working with nobody's decision behind its level.) A person who
adds a voice agent called "web agent" loses it at once and is told why on
both cards. The other way, (ii) below, keeps the voice agent whole; it is
safe at the hook now that the gate checks `kind`, but the application
agent's chat grants, crew links and notes are all keyed by the id, so
E1b would have to delete them on the clash, or the voice agent inherits
them.

**Recommend** as drafted. **Alternatives:** (i) the older claim keeps the
id and the newer is refused (less disruption, but the order is not
visible to the person); (ii) the voice agent keeps the id and its powers,
and the application agent is refused, with E1b deleting every grant,
link and note entry keyed by the id when it refuses it (a test that the
voice agent sees none of them).
