# The multi-agent redesign: deploying it, and the hand test

Written 2026-12-11 for M8, the last milestone of the multi-agent plan. Every
milestone (M0 to M12, with M7 split into M7a and M7b) is merged into the
local branch `multi-agent`. None of it has run as the service yet, and
nothing here has been deployed or pushed. These steps are for the person.
No agent deploys, restarts the shell or pushes.

The steps check what the tests cannot: a real microphone, a headset, a real
lock screen, the live Hyprland HUD, and how things look. Every step says
what to do and what to expect. Where a step names the milestone that built
the behaviour, `CHANGELOG.md` has that milestone's entry.

Keep the journal open in a terminal for the whole test:

```bash
journalctl --user -u agentvoice -f
```

When you check the journal for words, use `journalctl --user -u agentvoice
-o json`. The default view hides a line that holds a carriage return, and a
line that rewrites itself is the one most likely to carry speech.

## Part 1. Deploying

The clone (`~/Projects/agent-voice`) is on `walkthroughs` at `fe6cba0`.
`multi-agent` was cut from that same commit, so `walkthroughs` can
fast-forward to it. `multi-agent` is checked out in the integration worktree
(`~/Projects/agent-voice-multi/integration`), so the clone cannot check it
out by name. Merge it, or deploy it by name.

1. **Read what is going in.**

   ```bash
   cd ~/Projects/agent-voice
   git status                                   # must be clean
   git log --oneline --first-parent walkthroughs..multi-agent
   ```

   Expect one merge per milestone (M0 to M12, the flake fix, the stop fix)
   and M8 on top. If M8 (`multi/m8-wrap`) is not in that list, it has not
   been merged into `multi-agent` yet. Merge it first.

2. **Bring it into the clone.** Either fast-forward the clone's branch:

   ```bash
   git merge --ff-only multi-agent              # on walkthroughs
   ```

   or leave `walkthroughs` where it is and deploy the commit by name in step
   3 (`bin/agentvoice-deploy multi-agent`). Expect "Fast-forward" and no
   merge commit. If git refuses a fast-forward, `walkthroughs` has moved
   since `fe6cba0`. Stop there and decide how to combine them.

3. **Deploy.**

   ```bash
   bin/agentvoice-deploy                        # or: bin/agentvoice-deploy multi-agent
   ```

   It refuses a dirty clone. It runs the strict check on exactly that
   commit (a few minutes) and checks out the commit in the deploy checkout.
   It prints "deployed … The way back: bin/agentvoice-deploy COMMIT"
   (write that commit down) and "QML changed: run omarchy-restart-shell?
   (not run …)".

   Then it asks "Run ./install.sh --yes now? [y/N]". Say yes: the daemon
   changed too, and only the installer copies it to where the service runs
   it. After the yes it waits for the daemon to be idle (no turn under way,
   no task open), checking every two seconds, for up to 300 seconds, and
   then runs the installer, which restarts the service.

   - If an agent is still working after 300 seconds it stops with "the
     daemon stayed busy for 300s; deployed but not installed (run
     ./install.sh --yes in …)". The plugin checkout is deployed; the
     service still runs the old build. Let the work finish (or stop it),
     then run the installer **in the deploy checkout itself**:

     ```bash
     cd ~/.local/share/agentvoice-plugin && ./install.sh --yes
     ```

     Not in the path the script prints: that is the symlink under
     `~/.config/omarchy/plugins`, which is never worked through (CLAUDE.md).
   - If you answered no, it says "not installed: the daemon still runs the
     previous build". Run the same two commands when you are ready.
   - Do not go on to step 4 until the installer has run.

4. **Restart the shell.** QML changed (the readout, the popup, several
   settings pages), and the shell reads QML only when it starts:

   ```bash
   omarchy-restart-shell
   ```

5. **Check it is running what you deployed.** Settings → About shows the
   settings' build and the service's build. Both should be the deployed
   commit. `agentvoice status` should answer with a `cards` field.

6. **Look before believing.** Take a screenshot of the readout during the
   first steps below. Look at it, rather than trusting how the readout
   seemed to behave.

**The way back:** `bin/agentvoice-deploy <the commit step 3 printed>`, say
yes to the installer, then `omarchy-restart-shell`. The rule is the commit
step 3 printed. On 2026-12-11 that should be `6013151`: the deploy checkout
is there, and the last line of `~/.local/state/agentvoice/deploys.log` is
`2884a08 → 6013151`. `fe6cba0` was never deployed.

**Pushing** to `fork` is the very last step, after this test. It is not part
of deploying: `git -C ~/Projects/agent-voice push fork multi-agent`.

## Part 2. Set-up for the test

- Three agents on: Theo (the main agent), Sora and Hazel, each on Claude
  Code or Codex. Add Juno (steps 4 and 18) and Sage (step 18). One of them
  should be a Codex agent, for step 21.
- **Each agent's wake phrase is its own name:** "theo", "sora", "hazel",
  "juno", "sage". The steps say "Sora, …" meaning her wake phrase.
- On the Crew map, links from Theo to Sora, Hazel, Juno and Sage, each
  carrying ask, delegate, pass and message.
- Every agent at its usual level (Edits are fine or Trust everything). The
  steps that put one on Ask first say so, and say to put it back.
- Other settings → On-screen readout → Readout: Cards (the default).
- Speech logging off (Other settings → Privacy), as it ships.
- A headset for steps 12 to 14. Laptop speakers for step 14's first half.

## Part 3. The hand test

### 1. Cards, in the order they were named (M1, M2)

**Do:** say each name with a request, quickly one after another: "Theo,
what's on today", "Sora, check the build", "Hazel, draft a note".
**Expect:** three cards, each in its agent's own colour, in the order
named, each showing its own words. A new card joins at the bottom, and no
card moves when another arrives. The card of an agent just woken says "Wake
phrase detected" for a moment.

**Then:** hover one card after its agent has finished. It stays while the
pointer is on it, and fades once the pointer leaves. An idle card nobody
hovers fades by itself. Unfold a long reply with "more ▾".
**Then:** switch to a light theme (`flexoki-light`) and look at the cards
again. Every name and word should be readable. **Put it back:** your usual
theme.

### 2. A click in a gap goes through (M2)

**Do:** with two or more cards up, click in the empty space between two
cards, on something you can see reacting (a window, a desktop icon).
**Expect:** the click reaches the window underneath. A click on a card
opens that agent's chats.

### 3. One mic floor (M3)

**Do:** with open mic off, wake Sora ("Sora, what time is it"). Then turn
open mic on from the popup without naming anyone.
**Expect:** it opens for Sora, the last agent spoken to. The popup says
"Sora has the floor". The readout's top row reads "Open mic on · Listening
· Sora has the floor", and Sora's card has the outline and "Has the floor".

**Then:** say two sentences with no name. **Expect:** both go to Sora. The
outline and the answers agree.

**Then:** "Theo, what's next". **Expect:** Theo answers and the floor moves
to him. Turn open mic off and on again from the popup, then off and on
again from Settings → Conversation. **Expect:** both times it comes back on
Theo, the last holder, not on the main agent by default.

**Then: a wake heard and not confirmed sends nothing (M3).** Note the
setting first, then Listening → When a wake counts → **Both must agree**.
The wake engine listens only while no window is capturing, so make Theo
busy first: with open mic on and the floor on Theo, ask him something long
("Theo, explain the build in detail"). While he is still thinking, say a
near-miss of Sora's name with a request after it, softly ("Soda, check the
build"), until the wake engine fires for Sora and the second check turns it
down. **Expect:** nothing is sent to anyone: not to Sora, and not to Theo
when he finishes and his window opens on the rest of what you said. The
floor stays on Theo. The readout says "Sora: heard, not confirmed" for a
few seconds; the journal says "(heard Sora, not confirmed — nothing
sent)". With open mic off and everyone idle the same near-miss shows only
that notice. It may take several tries to provoke; say so if it never
happened. **Put it back:** When a wake counts to what you noted.

### 4. A name inside a window (M7b)

**Do:** open mic on, floor on Theo. Say "Sora." on its own.
**Expect:** nothing is sent and the floor stays on Theo. For a few seconds
the readout says "heard Sora — say what it's for".

**Then:** "Sora, check the build". **Expect:** it goes to Sora and the floor
moves to her.

**Then:** turn open mic off, wait for every window to close, and say "Sora"
as her wake word. **Expect:** it works as before, with no notice.

**Then:** open Settings → Agents and open Juno. **Expect:** her card says
"Its name is often misheard inside an open window, so what follows goes to
whoever has the floor. Say it as a wake word with no window open, or pick
another name." The Overview lists the same line, starting "Juno:". Theo,
Sora, Hazel and Sage have no such line.

**Then:** open mic on, floor on Theo. Say "Juno, what time is it" and watch
who answers: Juno, or Theo (the name misheard). Write down which.

### 5. A reply waits its turn (M1, M3)

**Do:** ask Theo something long ("Theo, explain how the build works in
detail"). While he is still thinking, say "Sora, what time is it".
**Expect:** the floor moves to Sora. If Theo finishes while Sora is
talking, his card says "Reply waiting", and he speaks after her. A card
with the floor shows both its state word and "Has the floor".

### 6. A pass moves the floor (M4b)

**Do:** open mic on, floor on Theo, Sora idle. "Theo, pass this to Sora".
**Expect:** Theo says "Passing this chat to Sora". About three seconds
later the outline is on Sora, and a sentence with no name goes to her.
Theo's card says "Passed the floor to Sora", and hers says "Passed from
Theo".

**Then:** pass again, and say "stop" within those three seconds.
**Expect:** nothing moves.

**Then:** with Sora busy on something, "Theo, pass this to Sora".
**Expect:** Theo's card says "Passing to Sora when free", and keeps the
outline until her turn starts.

### 7. Ask, delegate, message (M4a)

**Do:** ask Theo to ask Sora something, to give Hazel a task, and to leave
Sora a message.
**Expect:**

- The ask: a line "Asked Sora" on Theo's card, and no card for Sora from
  it.
- The task: Hazel's card opens with "Delegated · for Theo". It shows what
  Hazel is doing, never Theo's request.
- The message: its text is on Sora's card, under "Message from Theo".

### 8. Taking a message back with the pointer on it (M4a, M2)

**Do:** with Theo's message showing on Sora's card, hold the pointer over
that card. On the Crew map, delete the Theo → Sora link.
**Expect:** the text is gone within one poll (two seconds), with the
pointer still on the card.

**Then:** Chats → "This session". **Expect:** one dim line, "Theo left
Sora a message", with no text.

**Then:** repeat with Sora's card unfolded ("more ▾"), and once more by
quarantining Theo instead of deleting the link. **Expect:** the same both
times.

**Then:** put one agent on Ask first and have it want to change a file.
**Expect:** its permission card comes up, and its readout card shows
"Needs your approval · Review ›".

**Put it back:** redraw Theo → Sora on the Crew map with ask, delegate,
pass and message; release Theo from quarantine; set the Ask first agent
back to its usual level.

### 9. A real lock (M1, M3)

**Do:** with open mic on and a reply being spoken, lock the screen with
your usual lock key.
**Expect:** every card is gone at once and nothing more is said. Nothing
of the words is on the lock screen. The journal says open mic ended
because "the screen locked".

**Then:** unlock. **Expect:** open mic is off, and nothing listens without
a wake word. No card shows anything from before the lock, also after you
wake another agent.

Quick version without locking: `agentvoice lock`, `agentvoice locked`,
`agentvoice status`, `agentvoice unlock`. It lapses after ten seconds with
no real lock, so run the commands quickly.

### 10. Mute (M3)

**Do:** open mic on with the floor on Sora. Mute (Super+Alt+Space), wait,
then unmute.
**Expect:** open mic picks up where it was, still on Sora.

### 11. Quarantining the open-mic holder (M3)

**Do:** open mic on with the floor on Sora. On the Crew map, quarantine
Sora.
**Expect:** within two seconds the open mic closes, and the journal says
"its agent is quarantined". The popup's switch just turns off. Saying why
in the popup is a known gap (docs/CODEBASE.md, section 12).

**Put it back:** release Sora from quarantine on the Crew map, and check
the Theo → Sora link still carries what Part 2 says.

### 12. Talking over a reply, on a headset (M6)

Headset as the output. Note whether Conversation → "Interrupt by talking,
on a headset" is on, then switch it on. **Put it back** after step 14: to
what you noted.

- **a.** Open mic on, floor on Sora ("Sora, hello" moves it there).
  "Theo, tell me a long story about the rollout". While he reads, say "and
  check the build too". **Expect:** Theo's voice stops, Sora answers, and
  Theo's card keeps filling in, marked "Voice cut: text only". Nothing
  more of Theo is said. Journal: "heard you over us — voice cut, Theo
  keeps working", then "(talked over: for Sora)". No "stopping", and none
  of your words.
- **b.** The same, but say "Hazel, what time is it". **Expect:** Hazel
  answers and Theo carries on in silence. Journal: "(talked over: for
  Hazel, by name)".
- **c.** "Theo, never mind, tell me the weather". **Expect:** his old turn
  is replaced, and he answers aloud.
- **d.** Open mic off (or the floor on Theo), and a sentence with no name
  over Theo. **Expect:** it goes to Theo as a new request.
- **e.** Cough while Theo reads. **Expect:** his voice stops, nothing is
  sent, and his answer finishes as text.
- **f.** A bare "stop" over Theo. **Expect:** Theo's turn ends. Sora's
  tasks are untouched.
- **g.** Floor on Sora while Sora is busy. A sentence with no name over
  Theo. **Expect:** it goes to Theo, and the floor stays on Sora. Journal:
  "(talked over: for Theo)".
- **h.** Say "stop" over a reply that itself says "stop" ("…I can stop the
  build"). **Expect:** Theo stops. Again over a reply that ends "…I will
  stop": **expect** Theo stops. Say "full stop" the same way: **expect**
  everyone stops.
- **i.** Over a reply that said "Ask Hazel about it", say "Hazel" alone.
  **Expect:** nothing is sent, the open mic stays where it was, and the
  readout says "heard Hazel — say what it's for" for a few seconds. Then
  say "Hazel, check the docs" over the same kind of reply. **Expect:** it
  goes to Hazel, and the floor does not move.
- **j.** After (a), when Theo's turn finishes. **Expect:** his card still
  shows "Voice cut" while the reply lingers, then fades with it like any
  finished reply. The mark never keeps a card up by itself.

### 13. A disclosure that was talked over does not count (M12, M6)

**Do:** "Theo, pass this to Sora", and talk over "Passing this chat to
Sora" before it ends.
**Expect:** nothing is passed. Theo's card says it couldn't say that out
loud. Journal: "pass … refused".

(Since 2026-12-22 a hand-over at Announce shows a notification and is said
aloud only when that cannot be shown: turn on do-not-disturb first.)

**Then:** the same for a delegation at the "Announce" level. Theo's
collaboration level is set on the Crew map, in its Collaboration list. The
main agent's default is already Announce, so note what it is and set it to
Announce only if it is not. Ask him to give Hazel a task, and talk over the
announcement. **Expect:** the delegation is refused ("I couldn't say that
out loud…"). **Put it back:** Theo's collaboration level to what you noted.

### 14. When talking over is off, it says so (M6, M5)

- **Laptop speakers, talking over off.** **Expect:** Conversation → Talking
  over it reads "Off through these speakers. Run the check…". A speaking
  card offers Stop, not "Say NAME, stop", and each card's Stop works.
- **Headset, "Interrupt by talking, on a headset" off.** **Expect:** within
  about ten seconds the line names that switch. Switch it on, and it reads
  "On while your headset is the output". **Put it back:** the switch to the
  value you noted at step 12.
- **Check microphone.** Press it with the mouse, then reach it with Tab
  and press Enter. **Expect:** a terminal runs `agentvoice calibrate`, and
  the overlay closes once it has started. If the room passes, the check
  says where the switch is. Nothing switches itself on: the page still
  says Off until you switch it.
- **A second press** while the check's terminal is still open. **Expect:**
  "The check is already open." If the launcher cannot start at all, the
  page says "The check could not be opened…" at once and the overlay
  stays open. (That one may not be reachable on a working desktop. Say so
  if you could not try it.)

### 15. Approvals, by pointer and by keyboard (M5)

**Do:** have Hazel and then Sora each wait for approval (both on Ask
first). Click Hazel's "Needs your approval · Review ›".
**Expect:** the overlay opens Hazel's request, not Sora's, though Sora's
is newer.

**Then:** keyboard only. Open the popup and arrow to Hazel's chip. Press
Enter on the stop right after it, then on the chats icon in the header and
the request icon at the end of the Type line, all of which now name Hazel. **Expect:** each does what it says, for Hazel. The allow buttons on
the request still need the pointer: no key approves it.

**Put it back:** answer or deny both requests, and set Hazel and Sora back
to their usual levels.

### 16. Stopping one agent (M5, the stop fix)

**Do:** three agents, two of them working. Press Stop on Sora's card.
**Expect:** only Sora stops.

**Then:** say "Sora, stop" while Sora and Hazel both work. **Expect:** only
Sora stops.

**Then:** while an agent is saying a "background work finished" line,
press Stop on its card. **Expect:** the line is cut, and nothing else of
that agent stops.

**Then:** ask Theo to ask Sora a question, and say "Sora, stop" at the very
start of Sora's side turn. **Expect:** the question's CLI process is gone
within a moment (`ps` or the journal), not after a whole answer.

### 17. One agent only (M2, M6)

**Do:** switch off every agent but Theo.
**Expect:** the readout is the single readout, as before the redesign:
same look, and the tour's stops 6 and 7 light it. Talking over a reply
on a headset behaves as before: the journal says "heard you over us —
stopping", and your words become the next turn. **Put it back:** switch
Sora, Hazel, Juno and Sage on again, and check their Crew map links are as
Part 2 says.

### 18. One agent hands out four tasks (M11)

**Do:** with the links from Part 2 (Theo to Sora, Hazel, Juno and Sage,
each with delegate), all four idle, ask Theo to give each of them a task in
one turn.
**Expect:** four cards open, each "Delegated · for Theo".
**Write down** whether the six-calls-a-minute limit refused anything,
here or in ordinary use during the rest of the test. That note decides
whether the rate is ever revisited.

### 19. Naming an agent busy on a task (M9)

**Do:** while Hazel works on a task Theo gave her, say "Hazel, what time is
it".
**Expect:** the task carries on. Hazel's card says "Next: after Theo's
task". The task finishes first, then she answers.

**Then:** "Hazel, stop. Hazel, what time is it", said straight after one
another while she is on a task. **Expect:** the task stops, and the second
request is sent once she has stopped. It is not lost.

**Then:** queue a request behind her task again, and delete the Theo →
Hazel link on the Crew map. **Expect:** the task is cancelled, and the
readout says "Hazel's request was dropped — its task was cancelled" for a
few seconds.

**Put it back:** redraw Theo → Hazel with ask, delegate, pass and message.
Step 20 needs it.

### 20. A microphone lent to another program (M9)

**Do:** start a dictation (Voxtype, F9) or a recorder while an agent is
still thinking.
**Expect:** its first sentence arrives during the dictation. Nothing is
said, the work is not stopped, and its card says "Result waiting". When
the dictation ends, the answer is said once, in order.

**Then:** with a request waiting behind Hazel's task (as in step 19), start
a recording before the task ends and keep it going.

- Stop recording within ten minutes of the task's end. **Expect:** the
  request starts when the microphone comes back.
- Keep recording for more than ten minutes. **Expect:** the readout says
  "Hazel's request was dropped — the microphone was in use too long", and
  the request never runs.

### 21. Quiet is not hung (M10)

- **a.** Ask a Codex agent, as a task delegated by another agent, to
  generate an image. **Expect:** its card shows "Quiet for 1 min", "Quiet
  for 2 min", and it finishes instead of "stopped responding".
- **b.** Ask a Claude Code agent and a Codex agent each to run a command
  that takes 150 seconds (`python3 -c 'import time; time.sleep(150)'`).
  **Expect:** neither is stopped at 90 seconds.
- **c.** Mid-turn, with nothing running, `kill -STOP <the CLI's pid>`.
  **Expect:** it is stopped at the agent's hung-turn limit, and the
  sentence saying so is spoken. Listen to the wording, then
  `kill -CONT` or end it.
- **d.** Agents → (the agent) → Advanced shows both limits. Set "Stop a turn
  after" to 600 and "While a step is unfinished" to 120. **Expect:** the
  hint says the 600-second limit applies. Press Stop on the card of an
  agent in (a): **expect** it ends. **Put it back:** both limits to what
  they were (90 and 900 if never changed).

### 22. The mock-ups against the live HUD

**Do:** open `~/Projects/agent-voice-notes/planning/multi-agent/mockups/`
and look at frames 07 to 09d beside what the live readout showed during
steps 6, 7 and 12. (07 and 08 are in the old desktop theme, 09a to 09d in
Tokyo Night; the frames are the preview's drawing of the same widget.)
**Expect:** the same layout, words and marks: "Delegated · for Theo" and the
agent's own progress line (07), "Passing to Sora when free" with the outline
still on Theo (08), Theo speaking (09a), "Voice cut: text only" with Sora
hearing you (09b), his answer as text (09c), and the cut lingering with the
finished reply before it fades (09d). Note any difference in size, colour
or position, and whether live notifications or the bar cover a card.

### 23. Nothing you said reached the journal

**Do:** after all of the above, read `journalctl --user -u agentvoice -o
json --since today`.
**Expect:** timings, wake events, tool markers and the lines quoted above,
and none of your words or the replies' words.

### 24. Optional: the names in your own voice (M7a, M7b)

The measurement behind step 4 used synthetic voices only. Run it on your
own voice from the clone after step 2 (or from
`~/Projects/agent-voice-multi/integration`). It opens the microphone,
records the room alone first (stay quiet for about five seconds), then each
name in each window kind (20 a kind by default, `--per-kind`) and twelve
sentences with no name, Enter to start and stop each. It can be stopped and
resumed. These match `bench/window_names.py` at M8:

```bash
PY="env HF_HUB_OFFLINE=1 $HOME/.local/share/agentvoice/venv/bin/python -I -B"
$PY bench/window_names.py --record ~/agentvoice-names
$PY bench/window_names.py --corpus ~/agentvoice-names ~/agentvoice-names-out
$PY bench/window_names.py --corpus ~/agentvoice-names --prompt wake ~/agentvoice-names-out
```

The second line scores the clips with the names in the window's prompt
(`--prompt window`, the default: what the build does now); the third with
the wake capture's prompt, which is what every window had before M7b.

## What to write down

For each step: passed, failed (with what you saw), or not tried. Also:

- Step 18: whether the six-calls-a-minute limit got in the way.
- Step 4: whether "Juno, …" reached Juno.
- The open questions in docs/CODEBASE.md, section 12, if the test changed
  your mind on any of them.
