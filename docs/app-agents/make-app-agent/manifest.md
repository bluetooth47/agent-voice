# The manifest

`manifest.json` says what the agent is and the most it may ever do. The exact fields are explained in
`DOCS/manifest-2.schema.json`; `DOCS/examples/file-agent/manifest.json` is a full
one. What the schema doesn't tell you:

**`id`** is for good: approvals, links and saved choices hang on it. The folder has the
same name.

**`job`** (at most 120 characters) is read by other agents, who use it to decide whether to ask. Write it as the
kind of request it takes and what comes back ("Finds where a file is on this machine
and says why"), not as a title. An agent whose job its callers can do themselves is
seldom asked.

**`about`, `say`, `short`** are for the person: one or two sentences, something to say to
it (begin with its wake phrase, no quotation marks), and a few words for its card.

**`wakePhrase`**: one to three common words, unlike the names of other agents. Two are heard best.

**`tools`**: the fewest that do the job. Each brings something with it:

| Tool | It gets | Bear in mind |
|---|---|---|
| `read` | opens a file it is given | finds nothing by itself |
| `index` | `index_search`, `folder_list` | only one agent may have it for now |
| `edit` | writes files | list where in `changes` |
| `web` | searches the web, reads pages | |
| `watch` | `watch_add`, `watch_list`, `watch_stop` | needs `watches`; read [watching.md](watching.md) |
| `shell`, `desktop`, `browser`, `mcp:NAME`, `cli:NAME` | as they are named | no rule about places can be held beside one |

No tools, `asks` or `notes`: it only talks. `asks` brings `ask_app` (not if its page switches it
off, or an app agent asks it); a settings page, `settings_propose` to the person.

**`level`**: `ask` puts a card up before it changes something or uses the web; `edits`
writes what `changes` lists without a card; `trusted` doesn't ask either way when the person talks to it. When
another agent asks it, the lower of the two levels counts, and every shell command still brings up a card. Start at `ask`, or at
`edits` when it writes in one folder of its own.

**`changes`**: every change it makes, each with a sentence the person reads when approving.
Name a folder in full (`~/Pictures/my-agent/**`), as narrow as the job allows. Writing notes is
`{"tool": "notes", "what": "…"}`. With another agent asking, anything not listed is refused.

**`excludedPaths`**: put it in for any agent with `read`, `index` or `watch`, even as `{}`. Keys,
passwords and private files are then refused. Only `read`, `edit`, `web`, `index` and
`watch` go with it. An `ignoreFile` adds `.gitignore` patterns (`labs/` shuts every
folder so named). It isn't on the page, so tell the person what is in it.

**`notes`**: the shared notes: `none`, `read` (`notes_list`, `notes_read`) or `write` (and `notes_write`,
`notes_append`; none deletes). For what only it must remember, use a file of its own, with `edit`.

**`asks`**: ids of application agents it may ask. Only when needed.

**`skills`**: only if it can't do the job from its instructions. Each costs tokens every
turn. `own` ones go in `skills/NAME/` in its folder.

**`reply`**: the parts of an answer in order (lowercase letters and spaces only), and the longest one another agent gets.

**`model`**: a suggestion only. `haiku` for finding and
fetching, `sonnet` where it has to judge or write.
