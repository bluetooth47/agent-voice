# Installing and deploying

Read before you deploy, touch `install.sh` or `bin/agentvoice-deploy`, or add something that is downloaded.

## Where to work: the clone, never the plugin folder

Work in the development clone, `~/Projects/agent-voice`. Never edit, test or
save notes through `~/.config/omarchy/plugins/duaneoca.agentvoice`.

The reason is Omarchy, not this project. The shell runs
`inotifywait -m -r -e close_write,create,delete,move` over the whole plugins
folder (`/usr/share/omarchy/shell/services/PluginRegistry.qml:726`) and
exempts only top-level hidden entries, `.git/` and `__pycache__/`
(`localPluginIdForPath`, :791). Any other write (a Markdown note, an
editor's swap file, a `.pytest_cache`) makes `shell.qml` call
`reloadPlugins()` after 150 ms, which unloads and reloads every panel,
service and widget on the desktop. That was bug H; one shell logged 507 of
those reloads in a day. Omarchy's files are never edited to fix it.

How it is laid out since M0:

- **The plugin path is a symlink** to a deploy checkout,
  `~/.local/share/agentvoice-plugin`. `inotifywait -r` does not follow a
  symlink, so nothing written in that checkout reloads anything, a deploy
  included. Omarchy finds, lists and loads the plugin through the link as
  before (`io.voxtype.settings` was already one); `omarchy plugin remove`
  unlinks it and leaves the checkout. Going back to a real folder: `rm` the
  link and `mv` the checkout back.
- **The deploy checkout changes only through `bin/agentvoice-deploy`**, run
  from the clone. It refuses a dirty clone, a red (strict) check, a target
  that is not its own checkout of this plugin or has local edits, and running
  from inside the plugins folder. It fetches the commit and checks it out
  detached, offers `./install.sh --yes` once the daemon is idle, and says
  (never runs) `omarchy-restart-shell` when QML changed: the shell reads QML
  only when it starts. `--quick` is for a small change to the settings pages
  (`pages/`, `ui/`, tests, docs): every static check, and only the tests that
  name what changed; it refuses when anything else differs from the deployed
  commit. The way back is the same command with an older
  commit; it prints the one it replaced and logs every deploy to
  `~/.local/state/agentvoice/deploys.log`.
- **`./bin/agentvoice-check` writes nothing in the tree**: no bytecode, no
  pytest cache, and its last line proves it. A file anything else writes
  during the run (an editor, an agent working in the clone) fails that line
  too, and the line names it.
- **Pushes go to `fork` only.** In the clone, `upstream` (duaneoca) has its
  push URL disabled and `remote.pushDefault` is `fork`. The deploy checkout
  has no `origin`, so `omarchy plugin update` refuses at the fetch instead of
  pulling someone else's HEAD onto a detached deploy.
- **After `omarchy-restart-shell`, the shell's watcher is new.** Moving a
  watched folder leaves the old watcher on its inodes under the old name; a
  restart is what ends that (found in M0).

## Testing the installer on a machine that is not yours

```bash
AGENTVOICE_BOX=1 ./bin/agentvoice-check      # or bench/install-in-a-box.sh
```

Eight real installs under bubblewrap with an empty HOME, no shell.json, no
systemd user bus, a cold uv cache and named commands withheld. Opt-in, because
each one downloads about 100MB.

Every install bug this project has had hid behind something the development
machine already had: a configured widget, a systemd session, `gum`, `uv`, a warm
cache. A first install died silently after 700MB because `jq` exits 2 on a
missing shell.json; another reported `pkexec: command not found` and exit 127
when it could not bootstrap uv. Neither was reachable here. If you change
`install.sh`, run the box.

A pass there means the pieces are on disk afterwards, not that the exit status
was 0 -- an installer that returns 0 having done nothing is the same false green
as a skipped suite.

## What is pinned, and what is deliberately not

**Models are pinned and verified.** `models.lock` holds the piper-voices
revision and a sha256 for every file an install downloads; all three scripts
that fetch one read it, and `download()` refuses a file whose hash does not
match and a file with no hash at all. A voice absent from the lock is not
installable, so adding one to `Settings.qml` means adding it to the lock --
check 9 fails otherwise. Refresh with `./bench/pin-models.sh > models.lock`,
which costs one API call because the `.onnx` hashes come from Hugging Face's
own LFS metadata rather than from downloading a gigabyte of voices.

**Python dependencies are not pinned, and that is the open question.**
`requirements*.txt` give ranges, so six declared packages resolve to about
forty distributions at whatever version is newest that day. The protection a
lockfile with `--generate-hashes` would buy is real -- a compromised release
of any of those forty runs code at install time -- but the cost is the thing
`requirements.txt` was deliberately built to avoid: a pinned numpy against a
newer CPython is exactly the breakage that comment is about, and a lockfile
nobody refreshes rots into a worse state than a range.

**Deferred, on purpose:** work out a refresh routine first -- who regenerates
the lock, how often, and what tells you it has gone stale -- and only then
add the lock. A lockfile without that routine is a snapshot of one afternoon.
