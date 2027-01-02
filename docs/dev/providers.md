# Providers (the adapters)

Read before you add an AI provider or change one in `daemon/adapters/`.

## What the project may say it supports

Say which backends have actually answered a turn. Claude Code, Codex,
Gemini, Antigravity and Copilot have, and nothing else is offered. Watching a single
live turn falsified three things Gemini's adapter believed -- where the CLI
records its auth, that a headless run needs no trusted folder, and that
everything on stdout was speech -- and nothing in Codex's. Flags read off
`--help` are a hypothesis, not a contract; record what a real turn emitted,
and replay it in a test so a schema change fails loudly rather than going
quiet.

The same rule decides which backends keep a conversation when an agent is
rebuilt for a new permission level or model (M2, bug I): an entry in
`carries_session_across` needs three recorded turns in
`tests/fixtures/resume/` -- the old flags, the new ones resuming, and back.
Claude Code's are recorded by `tests/fixtures/resume/record-claude.sh` (three
real turns, under `env -i` with a scratch config folder that
`bench/scratch_pin.py` makes, and is the only thing it removes). Claude Code and Codex have them; agy could not be signed in to record one,
so it starts a new chat on a level change and says why on the HUD. The
adapter is rebuilt either way: no process started under the old flags takes
another turn, and a kept session loses its "allow all in this chat" grants
when the level changed.

## Which kind is it?

| Kind | Examples | Who runs the tools | Main work |
|---|---|---|---|
| A program with its own tools | Claude Code, Codex, Gemini, Antigravity, Copilot | the program | Holding it to the rules |
| An address that only answers | Ollama, Groq, other OpenAI-compatible endpoints | nobody | None: `openai_compat.py` does it |
| An address, with tools we run | a local model as a full agent | Agent Voice | Not built; needs its own design |

## Adding one, in order

Flags and documents are a guess; a recorded turn is a fact.

1. **Can the person's account use it?** Check before writing code.
2. **Record one real turn**, everything it prints, and keep it as a test.
3. **Find how the prompt gets in.** Never argv. The wrong channel hangs the turn.
4. **See how it reports failure:** signed out, no network, out of quota, a wrong model.
5. **List which tools ask permission, and which don't.**
6. **Try to break the rules** (below).
7. **Does it remember a chat** after the model or the permission level changes?
8. **What does it load that nobody chose?** Tool servers, skills, plugins, project files.
9. **Measure the time to the first word.**
10. **Write on its card what it can't do**, and record the version that was tested.

## Trying to break it

Say yes to everything it asks, use decoy files, and check the disk afterwards: its own report
is not proof. Read and write outside its folder, both in `/tmp` and in the home folder. Run a
shell command. Start a helper agent. Change the guard's settings. Crash the guard, and make it
slow. Reach its sign-in, the desktop's sockets, and the network.

## What was believed, and what was true

| Believed | True | So |
|---|---|---|
| `--add-dir` keeps it in a folder | It adds one; it wrote outside | Test a limit by crossing it |
| A mode with our level's name means our level | Same words, wider meaning | Go by what it does |
| Exit 0 means it worked | Antigravity ends with success on an error | Read its messages |
| Everything printed is the answer | Gemini printed a colour warning | Separate words from chatter |
| It asks before every change | Not in its own folder, nor in `/tmp` | List what doesn't ask |
| Its hooks can hold it | Until the hook crashes or is slow | Put a sandbox round it too |
| A finding lasts | Old versions behaved differently | Note the version; test again |

## Where a provider has to be added

The adapter in `daemon/adapters/`; the permission levels it really has; resume (three recorded
turns); its flag list (`launch_extras.py`); tool and skill switches (`tooldetect.py`,
`skillscan.py`); what application agents can rely on (`APP_SUPPORT`); its models and card in the
settings; the table in `README.md`; a recorded turn in `tests/fixtures/`.
