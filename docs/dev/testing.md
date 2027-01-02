# Testing

Read before you add or change a test, and when the check is red.

## Before every commit

```bash
./bin/agentvoice-check
```

Fifteen static checks plus the test suite: about two minutes for the
checks, and about 15 for the tests (16,290 tests in 15 min 26 s on the
i7-1185G7's eight threads, spread by pytest-xdist, with the desktop in use:
the "tests" line of the check run on 2027-01-01 on branch dev-skill; 11,120
took 3 min 18 s on 2026-12-21). Run it in the background. Where xdist is missing, as on the bare
runner, it runs on one process; `AGENTVOICE_JOBS=1` forces that. A test that passes alone and fails spread out is usually reading
something a thread has not finished writing. One is the Claude Code version: when
`claude --version` is not `ClaudeCode.APP_RECORDED_CLI` the check fails naming both,
because `permission_hook.grep_globs` and `TRANSCRIPT_NAMES` copy Claude Code 2.1.x and
an application agent's turn refuses any other version. Re-check those two, record the
init turns again (`tests/fixtures/app-agents/claude/tools/`), then move the constant.
Read the new version's tool list too: no agent is given a search or listing tool, and
every such name belongs in `permission_hook.SEARCH_REFUSED` and `TRUSTED_MATCHER`; and
run `tests/fixtures/mentions/record.py` again, since which paths in a prompt it reads by
itself can change. Without claude it says not run. Each run gets a temp folder of its own
(the check sets TMPDIR; `tests/conftest.py` makes `agentvoice-run-*` and
points TMPDIR and `tempfile.tempdir` at it), and the suite fails when that
is not empty at the end, or when a name this project makes (`av*`,
`agentvoice*`, ...) is left directly in /tmp (`pytest_sessionfinish`):
socket folders made with a bare `tempfile.mkdtemp` and never removed once
ran the tmpfs out of inodes and failed random tests with ENOSPC. Use
`tmp_path`, or `short_tmp` where a socket's path must stay under 108 bytes
(it is made in /tmp itself, not the private folder). The last check is that the run wrote
nothing in the tree (see above). It exists because
this project shipped a string of bugs that reached the user first: an unbound
shell variable, a gum box rendered 298 columns wide, a Python method whose
body was orphaned into dead code after a `return`, and three settings that
were declared in the manifest, wired through the daemon, and never drawn in
the UI. Every one of those is the kind a second of automation catches.

## What earns a test

Add one when you touch:

- **`speech_text.py`** — sentence boundaries and markdown flattening. Every
  rule there exists because something sounded wrong when spoken aloud.
- **`permission_hook.py`** — a bug here fails open. Anything that changes how
  a decision is reached needs a case proving silence, corruption and malformed
  input all still deny.
- **`runtime.Config`** — precedence and reload. A value the daemon read once
  and never again has caused two separate "it does nothing" bugs.
- **`adapters/`** — the streaming contract, the cold-stub check, and the
  permission posture of each backend under `ask_permission` on and off.

Do not try to test the QML's behaviour, the audio loop, or anything needing a
microphone. Those are exercised by hand, and `agentvoice monitor` exists so a
wake word can be diagnosed with numbers rather than guesses. The QML's
*property references* are checked: `qmllint` catches a control bound to a name
that does not exist, which is how `suffix` versus `unit` shipped.

## Testing on a runner that has nothing installed

```bash
python3 -m venv /tmp/ci && /tmp/ci/bin/pip install -q -r requirements-dev.txt
AGENTVOICE_STRICT=1 AGENTVOICE_PYTHON=/tmp/ci/bin/python ./bin/agentvoice-check
```

That is the `check` job: pytest and nothing else, because the daemon imports
numpy, piper and onnxruntime lazily, inside the functions that use them, so
the suite runs in seconds without a machine-learning wheel. The development
machine has all of them, which makes it the wrong place to find out whether a
new test can run anywhere else. Three red builds have come from this -- a
test that skipped on every runner, a search that prompted because ripgrep was
absent, and three driven tests that needed numpy for `frame_db`.

The matching rule: **a test that cannot run on the bare runner must either
not need the dependency, or be honest that it is skipping.** Which of the two
depends on what the test is for. `importorskip` is right for the numeric
code -- test_barge and the verifier negatives measure numpy's own output, and
there is nothing to check without it. It was wrong for the frame loop, whose
whole purpose is to execute the path a parser cannot see: skipping it on CI
would have left the one check that cannot be fooled running only on a laptop.
So the RMS is reproduced in the standard library there and asserted equal to
`frame_db` wherever numpy exists, which the `full` job guarantees is
somewhere.

The second job, `full`, installs the real stack and sets
`AGENTVOICE_NO_SKIPS=1`, because on a runner with everything available a skip
is a test that was meant to run and did not. Both jobs have to pass, and they
fail for opposite reasons: `check` fails if a test needs a wheel, `full` fails
if a test ducks out.

## A check that reads the code is not a check that the code ran

`logSpeech` is off by default, so the words somebody said are not written to
the journal -- the journal keeps entries for weeks, and "log the replies"
means keeping a transcript of everything the agent read out, including file
contents and key names. The structural lines are never gated: timings, wake
events, tool markers, lock transitions, errors. Nearly every bug here was
found from those rather than from the words.

The way that was *verified* is the part worth writing down, because it failed
twice in the same direction. The audit grepped for `print(` and looked for
content on that line; the completed-transcript print wraps, and its first
physical line holds a carriage return and 120 spaces and nothing else. Then
journalctl renders a line containing a `\r` as `[214B blob data]`, so reading
the journal for leaked speech also found none. Two independent checks, both
clean, and the transcript had been going to the journal the whole time. A
reviewer found it by opening the file.

So, in order of how much they are worth:

- **run it and look at the output.** The frame loop is driven in
  `test_states.py` by putting a fake `sounddevice` in `sys.modules` -- the
  import is inside `run()` -- whose stream delivers frames from its own
  thread the way PortAudio does. Real frame sizes, real `frame_db`, real
  endpointing. It reads *both* streams, because systemd journals stderr too.
  `tests/frame_loop.py` does the same over a scripted microphone on a fake
  clock (200ms of audio time per frame), so a ten-minute open-mic window
  runs in milliseconds and "within one frame" is a number in the assertion.
- **parse it, never grep it.** The audit is an AST walk and matches on every
  identifier a `print` reads, at any depth. Matching on the presence of
  `safe_for_terminal` in the source was worse than it looked: it only fired
  when a second rule was already being kept, so a print interpolating a raw
  transcript would have passed by being wrong twice.
- **mutate it.** A test that has never failed is a guess. Reintroduce the
  leak and watch the test go red -- all three of the gate's mutations are
  caught, and the identifier-based audit catches one the substring version
  passed.

And when checking the journal by hand, `journalctl -o json`: the default
renderer hides exactly the lines most likely to carry speech, because a
progress line rewrites itself with a carriage return.

## Claims in the README and in commits

Measure before asserting. `bench/FINDINGS.md` records what was measured, on
what hardware, with the numbers. If a claim there turns out to be wrong,
correct it in place rather than leaving two versions of the truth — the
Voxtype-transcription architecture and the "31% of one core" figure were both
wrong, and both are now written down as corrections with the reasoning.

## Traps

- **qmllint reads only tracked files.** `git add` a new QML file before the check, or it is first
  linted by the deploy.
- **The suite must not reach the desktop.** A new command the daemon runs needs a stand-in in
  `tests/conftest.py` for every test, not only the new ones: one missed `notify-send` put real
  popups on the person's screen on every run.
- **One spoken turn per `drive()`** in `tests/frame_loop.py`. After a spoken reply the daemon
  drains the scripted queue, and any actions left in it run then.
- **The installer's box fails inside the voice service.** An agent started by voice inherits
  that service's limits, and bubblewrap says "Can't open source /: Function not
  implemented". Run it through the user's systemd:

  ```bash
  systemd-run --user --wait --pipe --quiet --working-directory="$PWD" -E AGENTVOICE_BOX=1 -E PATH="$PATH" -E HOME="$HOME" ./bin/agentvoice-check
  ```

- **A test must pass on any date.** Four went red on 1 January 2027, because a chat from
  last year is named with its year and the test's sample is from December.
- **`agentvoice lock` lasts 10 seconds** when the screen isn't really locked. A longer check has to
  call it again every few seconds.
- **Don't switch on tools or links for a real agent to test something.** Prove it with
  fixtures, and say the live check was not done.
