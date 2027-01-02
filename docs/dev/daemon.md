# The daemon

Read before you change anything in `daemon/` that is loaded, kept running between turns, or listening. Permissions and links between agents have their own guide: [security.md](security.md).

## Anything a model loads is reconciled, not constructed once

`Pipeline.apply()` decides when to rebuild the wake engine, the transcription
model and the speaker. A new model-backed setting belongs in the spec it
compares, or changing it will silently do nothing until the service restarts.
Include a file mtime when the artifact can be rewritten underneath it — that
is why the verifier's mtime is in the wake spec.

Release what you replace. Dropping the reference is not enough: glibc keeps
the arena and RSS barely moves, so call `Pipeline._release()`, which also
runs `malloc_trim(0)`.

Four bugs of this shape shipped in one evening, so the rule is narrower than
"re-read your settings" -- an audit found all twenty-five settings reconciled
already. It is about values that live on a *constructed object*:

- a constructor argument belongs in the spec, because changing it means
  building the thing again: the wake model, the phrase, `useVerifier`;
- a plain attribute is assigned after the spec check, because rebuilding
  ~100MB for a number is waste: `owwThresholdPct`, the gate, the timings;
- anything read from a **file** is reconciled outside the config-changed
  guard, because a file changes with no setting change at all: the verifier's
  mtime, a Piper voice arriving, `vocab.txt`.

Get the first two the wrong way round and the setting either does nothing or
reloads a model on every poll. Miss the third and the fix waits for something
unrelated to be touched, which is how "switching engines and back" became
folklore for "make it notice".

## The microphone closes while the screen is locked

Not a setting. A locked machine that still answers a wake word undoes every
permission decision in this project by letting anyone walk up to the desk, so
there is nothing to switch off.

Two flags, and this is the part to get right: `Daemon.enabled` is what the
*user* asked for -- the panel switch, the panic keybind -- and `Daemon.locked`
is what the *session* is doing. Listening needs both (`Daemon.listening`).
Nothing is saved and restored around a lock, so there is no stored copy to
fall out of step, and unlocking cannot turn the microphone on for somebody
who had deliberately turned it off. Toggling `enabled` on lock would do
exactly that.

Three things have to happen on the way in, and each of them was a separate
leak:

- **the frames are dropped before anything measures them**, not after the
  wake word scores them;
- **a capture already underway is abandoned, not suspended.** Frames stop
  arriving either way, but `buf` keeps what was recorded up to the lock, so
  the utterance would resume on unlock joined to whatever was said next;
- **the HUD hides at once, with no linger.** It is a layer-shell surface, so
  it draws *over* the lock screen -- lingering leaves the last thing you said
  and the last thing the agent answered on a locked machine's display.

Detection is Omarchy's own `omarchy-hyprland-session-locked` rather than a
reimplementation, because the subtleties belong to whoever maintains it:
Hyprland reports no lock state directly, so it infers one from
`solitaryBlockedBy`, and that stays set once the lock's client has died. Its
exit 2 ("undetermined") becomes `None` here and the daemon keeps whatever it
last knew -- `false` is the fail-open answer and `true` would shut the
microphone for good on a machine with no compositor to ask, which is every
development run in a terminal. When nothing can answer at all, the daemon
*says so*: a fail-open nobody is told about is worse than either answer.

The 2s idle poll is the mechanism, because it needs nothing installed and
cannot be forgotten. `agentvoice lock` and `agentvoice unlock` exist for
binding to whatever locks the screen if that window matters; they are an
optimisation, not the guarantee.

To check it without locking yourself out: `agentvoice lock`, then
`agentvoice locked` and `agentvoice status`, then `agentvoice unlock`. To
check the real thing, lock the screen and read `journalctl --user -u
agentvoice -f`.

Since M27 a lock stops every turn under way but not an idle agent's
background work (a command or helper it was asked for before the lock,
`Adapter.background_running()`): that keeps going, as a delegated task
always did, and its finish is a notification only. `silence()` is where
that is decided, and nothing else may keep a process alive through a lock.

## A warm process talks between turns

Claude Code's warm process is not quiet between turns (M27, recorded in
`tests/fixtures/background/`): when background work it started finishes,
it writes `task_notification` and then takes a whole turn by itself, with
its own `result`. Nothing read stdout between turns before M27, so the next
turn's reading took that `result` for its own and answered the person's new
question with the background report. So:

- **One reader per process.** `Pump` reads every line a claude process
  writes, from its first turn on; a turn registers with `pump.begin()` and
  gets its lines in order. Nothing else calls `readline()` on it.
- **A turn starts at its own echo.** Every turn carries
  `--replay-user-messages`; until the echo arrives, lines that belong to an
  unprompted turn (one due or under way) are that turn's. The recording
  shows the CLI answering a finish first when both arrive together.
- **Only tracked work speaks up.** An announcement comes from a task the
  daemon started and saw end, or from the CLI's own `task_notification` for
  a task that process started in the background. An unprompted turn with no
  finish before it is read and dropped; no CLI verb, crew tool or file can
  file one (`test_announce.py` holds the callers). Its notification text is
  fixed, because `notify-send` takes it in argv.
- **Announcing never stops the agent.** Its process may still be doing other
  background work; a lock, a stop or the interrupt cuts the line and
  nothing else.
