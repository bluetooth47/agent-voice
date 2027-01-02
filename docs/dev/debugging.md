# Finding out why something misbehaves

Read before you guess. Start with what is running, then what it says, then the code.

## Is it the code you are reading?

There are three copies: the clone you edit, the deployed plugin that draws the UI, and the
installed daemon the service runs. A fix in one isn't in the others.

```bash
agentvoice diagnostics
```

It names the settings build and the service build, whether they match, the service's state and
every setting changed from its default. It is made from allowlists, so it holds no words or keys.
The UI reads QML only when the shell starts: a deployed page that looks old may only need
`omarchy-restart-shell`, which is the person's to run.

## What is it doing?

```bash
agentvoice status
```

```bash
journalctl --user -u agentvoice -n 200 -o json
```

Use `-o json`: the plain view shows a line with a carriage return in it as `[blob data]`. The log
holds timings, wake events, tools, locks and errors, never what was said, unless the person turned
that on. Don't turn it on for them.

## Where to look

| What the person says | Look at |
|---|---|
| "It doesn't hear its name" | `agentvoice monitor` (live scores); `daemon/crosscheck.py`; is the mic muted, locked or lent to another program? |
| "It stopped listening" | `agentvoice locked`, then `status`; `docs/dev/daemon.md` on the lock |
| "The switch does nothing" | Is the key drawn, in `DEFAULTS`, and read where it is used? `docs/dev/settings-and-pages.md`. Is the change held, waiting for a confirm (`daemon/hold.py`)? |
| "It only works after a restart" | A value kept on a built object: `docs/dev/daemon.md`, the first section |
| "The agent didn't answer" | `daemon/failure.py` for the kind of error; then the CLI by hand: signed in, in quota, right version? |
| "An application agent won't start" | `agentvoice app list`; the check's Claude Code version line; a file changed since it was approved |
| "It answered the wrong question" | `docs/dev/daemon.md`, a warm process talks between turns |
| "The page is blank or a control is missing" | the preview's log for `ReferenceError`; `qmldir` |
| "The whole desktop flickers" | something is writing inside the plugins folder: `docs/dev/installing-and-deploying.md` |

## Then

- Reproduce it in a test before you fix it. If it can't be reproduced, say so; don't ship a guess as a
  fix.
- Look for the same shape elsewhere. Most bugs here came in groups.
- "No error in the log" is not proof that it ran. Run it, and look at what it produced.
