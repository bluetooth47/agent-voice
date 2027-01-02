---
name: agentvoice-dev
description: The procedure for changing Agent Voice's own code in this repository, from first look to commit, which guide to read for which change, and what else has to be updated. Use when adding, fixing, reviewing, testing or deploying anything in the agent-voice repository (daemon, settings pages, permission hook, adapters, installer, docs). Not for questions about using Agent Voice.
---

# Changing Agent Voice

`AGENTS.md` holds the rules that always apply. This is the order to work in. Paths are from
the top of the repository.

## 1. Look first

- `git status -sb` and `git log --oneline -5`. Work that isn't yours: leave it, and use a
  worktree of your own (`git worktree add -b NAME ../agent-voice-NAME dev`).
- Start from `dev`, on a branch of its own. Small or large, one subject to a branch.
- Say in one line what will be different for the person when you are done. If you can't,
  ask.

## 2. Read the guide for your change, and only that

| What changes | Read first | Then look at |
|---|---|---|
| A setting | `docs/dev/settings-and-pages.md` | `manifest.json`, `daemon/runtime.py`, the page that owns it |
| A page or other QML | `docs/dev/settings-and-pages.md`, `docs/dev/previews.md` | `docs/CODEBASE.md` section 5 |
| The hook, cards, links, tools, flags, application agents | `docs/dev/security.md`, all of it | `SECURITY.md`, the module's docstring |
| Wake word, speech, turns, the lock | `docs/dev/daemon.md` | `docs/CODEBASE.md` section 4 |
| An AI provider | `docs/dev/providers.md` | `daemon/adapters/base.py` |
| The installer, a download, a deploy | `docs/dev/installing-and-deploying.md` | `models.lock` |
| A bug with no known cause | `docs/dev/debugging.md` | then the row it belongs to |

Every module in `daemon/` opens with a docstring saying why it exists. Read it before you change
the module. Where a document and the code disagree, the code is right: fix the document.

## 3. Make the change

- **Bug:** write the test that fails first, and see it fail.
- **Look for the other ways in.** Find every caller. A guard goes in the one function they all
  pass through.
- **Reuse** what is in `ui/` and the module's neighbours before adding something new. New pages
  look like the Agents page: cards along the top, the chosen one's boxes below.
- **Plain words** in anything the person reads. A control that does nothing says why.

## 4. Update what goes with it

| You changed | Also update | Caught if forgotten? |
|---|---|---|
| A setting | manifest, `DEFAULTS`, one page's control, its entry in `ui/SettingsIndex.js` (search) | yes |
| A file added, renamed or removed in `pages/` or `ui/` | that folder's `qmldir` | yes |
| A new module in `daemon/` | its row in `docs/CODEBASE.md` section 4 | yes |
| A page or tab, added or renamed | `daemon/templates/agentvoice-guide.md`, what agents tell the person | yes |
| A feature, or how something is done | the same file | **no** |
| A guide in `docs/dev/` | its row in `AGENTS.md` | yes |
| This skill | both copies: `.agents/skills/` and `.claude/skills/` | yes |
| How something is laid out or talks to something else | the section of `docs/CODEBASE.md` that describes it | **no** |
| Anything the person will notice | `CHANGELOG.md`, and `README.md` if it is described there | **no** |
| What is protected, or what isn't | `SECURITY.md` and `docs/dev/security.md` | **no** |
| A command that writes | its case in the `bench/preview/preview.sh` stub | **no** |
| A command the daemon runs on the desktop | a stand-in for every test in `tests/conftest.py` | **no** |
| A number somebody may quote | `bench/FINDINGS.md`, with the hardware | **no** |
| A trap that cost you time | the guide it belongs in | **no** |

Go through the rows marked **no** by hand; nothing else will.

## 5. Check

1. `git add` new files first: the QML check reads only files git knows.
2. Run the tests near the change while you work, then `./bin/agentvoice-check`. Look for `FAIL`
   and at the exit status. Change no file in the tree while it runs.
3. QML: draw it with `bench/preview/`, and look at the picture.
4. Touched `install.sh`: `AGENTVOICE_BOX=1 ./bin/agentvoice-check` as well.
5. Touched a security rule: break it on purpose, see a test go red, and put it back.
6. Get a review from a different agent than the one who wrote it, for anything in
   `docs/dev/security.md`'s area or larger than a small fix.

## 6. Finish

- Commit on your branch. The message says what is different and why, then what was **not**
  verified.
- Stop there. Pushing, merging into `dev`, deploying and installing each wait for the person's yes.
- Tell the person what changed for them, what you checked, and what you could not.
