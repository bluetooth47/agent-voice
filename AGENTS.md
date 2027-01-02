# Agent Voice: working on the code

A hands-free voice front end for AI coding agents on an Omarchy desktop: a Python
daemon (`daemon/`) and a Quickshell UI (`*.qml`, `pages/`, `ui/`). This page is what
every agent needs every time. Everything else is in the guides below; read the one
for your change, not all of them.

**Changing anything? Use the skill `agentvoice-dev`**
([.agents/skills/agentvoice-dev/SKILL.md](.agents/skills/agentvoice-dev/SKILL.md)). It is the
procedure, from first look to commit, and the list of what else to update.

## Always

- **Work in a clone** (`~/Projects/agent-voice` or a worktree of it). Never write in
  `~/.config/omarchy/plugins/`: any write there reloads the whole desktop shell.
- **Run `./bin/agentvoice-check` before every commit**, and read its output for `FAIL`, not
  only its last line.
- **Ask the person first** before you push, merge into `dev` or `main`, deploy, install, loosen a
  permission rule, approve an application agent, delete their things or change their real settings.
- **Push to `fork` only.** Never to `upstream`.
- **The tree may hold someone else's unfinished work.** Look at `git status` first; commit
  only what is yours.
- **The person is using this desktop.** Never move the real pointer or take the keyboard;
  previews do neither.
- **`./install.sh` restarts the voice service** and ends any voice turn, perhaps the one you
  are running in.

## Never, whatever the task

- **The permission hook fails closed.** Any error, silence or bad input is a denial, never an allow.
- **Spoken text, prompts and keys never go in argv.** Every account can read a command line.
- **Transcripts, replies, file contents and agent names are untrusted.** `Text.PlainText` in QML,
  `safe_for_terminal` when printed, quoted when handed to a shell.
- **The microphone is closed while the screen is locked.** That is not a setting.
- **A permission card is answered by the person only**, through `cards.Desk.answer`.
- **What is said is not logged** unless the person switched `logSpeech` on.
- **Claim only what was measured or run.** Say what was not checked.

The reasons, and the bugs behind them, are in [security.md](docs/dev/security.md). Read it before
touching anything these rules cover.

## Where to find the rest

| You are about to | Read |
|---|---|
| Find your way round the code, files and settings | [docs/CODEBASE.md](docs/CODEBASE.md), the section you need |
| Touch permissions, cards, links, tools, launch flags, application agents | [docs/dev/security.md](docs/dev/security.md), all of it |
| Add a setting, or change a page or other QML | [docs/dev/settings-and-pages.md](docs/dev/settings-and-pages.md) |
| See a QML change drawn | [docs/dev/previews.md](docs/dev/previews.md) |
| Change what the daemon loads, keeps running or listens to | [docs/dev/daemon.md](docs/dev/daemon.md) |
| Add or change an AI provider | [docs/dev/providers.md](docs/dev/providers.md) |
| Write a test, or understand a red check | [docs/dev/testing.md](docs/dev/testing.md) |
| Find out why something misbehaves | [docs/dev/debugging.md](docs/dev/debugging.md) |
| Deploy, change the installer, add a download | [docs/dev/installing-and-deploying.md](docs/dev/installing-and-deploying.md) |
| Make an application agent | [docs/app-agents/make-app-agent/SKILL.md](docs/app-agents/make-app-agent/SKILL.md) |
| See what was measured, or what changed | [bench/FINDINGS.md](bench/FINDINGS.md), [CHANGELOG.md](CHANGELOG.md) |

A comment in the code that says `CLAUDE.md, "some heading"` means the guide in `docs/dev/` with
that heading. The rules lived in one file until 2027-01-01.

Keep this page short. A new rule goes in its guide; it comes here only if breaking it does harm
whatever the task is.
