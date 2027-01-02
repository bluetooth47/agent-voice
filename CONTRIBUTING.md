# Contributing

The rules that always apply are in [AGENTS.md](AGENTS.md), one page, for people
and coding agents alike. It lists the guides in [docs/dev/](docs/dev/), one for
each kind of change: settings and pages, the daemon, security, tests,
providers, installing. Read the one for yours. The steps from first look to
commit, and what else to update, are in
[the `agentvoice-dev` skill](.agents/skills/agentvoice-dev/SKILL.md).

The short version:

```bash
./bin/agentvoice-check                     # before every commit, ~17min
AGENTVOICE_BOX=1 ./bin/agentvoice-check    # plus eight real installs
bin/agentvoice-deploy [COMMIT]             # put a commit into the live plugin
```

Work in a clone outside `~/.config/omarchy/plugins` (here,
`~/Projects/agent-voice`), never in the installed plugin folder: Omarchy
reloads every plugin on any write in that folder. `agentvoice-deploy` is the
one way the live copy changes, and it leaves the live checkout on a detached
HEAD, so `omarchy plugin update` is not the way to update this plugin
here. Deploy a commit instead. The details are in
[docs/dev/installing-and-deploying.md](docs/dev/installing-and-deploying.md).

Run the first one. Run the second if you touched `install.sh` — every install
bug this project has had hid behind something the development machine already
had.

To see a QML change without restarting your shell, render it beside the live
one: `bench/preview/preview.sh settings` (or `popup`, or `--help` for the
rest). It never takes the keyboard and never writes your settings, and
`--state bench/preview/states/showcase.json` shows it as if the service were
running.
