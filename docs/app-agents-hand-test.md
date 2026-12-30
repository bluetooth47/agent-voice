# Application agents: the hand test

Written 2026-12-21 for D1, the docs node of the application agent build.
Everything is on the local branch `app-agents`; none of it has run as the
service yet, and nothing has been deployed or pushed. These steps are for
the person: no agent deploys, restarts the shell, approves a manifest or
pushes.

They check what the tests cannot: approving on the real tab, a real
microphone, the live popup and Crew map, a card answered by a person, and
real turns of the three example agents. Every step says what to do and what
you should see. The guide is
[app-agents/running.md](app-agents/running.md); what each refusal means is at
its end.

Keep two terminals open for the whole test:

```bash
journalctl --user -u agentvoice -f
tail -f ~/.local/share/agentvoice/audit.log
```

The audit log is one JSON line per event: an application agent stopped is
`"kind":"app_refused"` with a fixed `"reason"` code; a tool decision is
`"kind":"permission"` with `"decision"`, and for an application agent
`"caller"` (`"you"` or the asking agent's id).

## Part 0. Before deploying

1. **Claude Code's version.** Run `claude --version`. Application agents
   run only on the version their guard was recorded against, 2.1.356. On
   any other, every turn is refused (`cli-changed`) and the rest of this
   test cannot pass: stop here and say so.
2. **The kernel.** Run `uname -r`. Below 6.5 the kernel cannot pin which
   process answers the init question, so no application agent is started:
   talking to one says "Agent Voice did not start NAME: this computer's
   Linux kernel is too old. Application agents need Linux 6.5 or newer.",
   its card says the same, and the audit log has `app_refused` with
   `old-kernel`. The rest of this test needs 6.5 or later.
3. **Typing.** Typing to an application agent is off while any of your
   voice agents, or the main agent, runs on a program with no permission
   hook (Codex, Gemini, Antigravity, Copilot): that agent could type to it as
   you. An application agent on Antigravity doesn't count, since its closed
   box can't type, unless the box doesn't work on this computer. For the typing
   steps, either move those agents to Claude Code for the test, or expect
   the popup to show "Typing to an application agent is off while …" where
   you would type, send nothing, and skip those steps.

## Part 1. Deploying

Bring `app-agents` into the clone and deploy it exactly as
[multi-agent-hand-test.md](multi-agent-hand-test.md) Part 1 describes:
`git status` clean, merge or name the branch, `bin/agentvoice-deploy`, say
yes to the installer, then `omarchy-restart-shell` (the QML changed: the
new Application Agents page, the Crew map's sidebar, the popup's chips).

**See:** Settings has an **Application Agents** page, saying none are there
yet and where to make one; the popup looks as before.

## Part 2. Installing and approving the examples

4. **Copy the three examples** (their folder is
   `~/.config/agentvoice/app-agents/<id>/`):

   ```bash
   clone=/path/to/your/clone        # your clone of Agent Voice
   mkdir -p ~/.config/agentvoice/app-agents
   cp -r "$clone"/docs/app-agents/examples/{web-agent,file-agent,visualizer} \
         ~/.config/agentvoice/app-agents/
   ```

   Fit two of them to this machine before checking:

   - **The visualizer's skill.** Its manifest names the skill
     `sample-design`, a placeholder. Before approving, put there the name
     of a skill of your own that is installed for Claude Code (one for
     layout, colour or wording suits its instructions). If you have none,
     remove its `skills` entry and the line of its `instructions.md` about
     a design skill.
   - **The file agent's folders.** It searches `~/Documents` and
     `~/Projects`, first reads `~/Documents/INDEX.md` if you keep such a
     list of what each folder is for, and may change that one file. If your
     files or your list are elsewhere, change those paths in its
     `manifest.json` and `instructions.md`.

   Then check each:

   ```bash
   for d in ~/.config/agentvoice/app-agents/*/; do agentvoice app check "$d"; done
   ```

   **See:** "no problems found (nothing was approved)" for each. If the
   check says the skill is not found where Claude Code finds skills, the
   name is not one installed for it; if it says the skill has a key in its
   front matter that can run commands, it is telling the truth (running.md,
   its table).

5. **A fourth, from the skill alone.** Make one more agent of your own
   with the skill `make-app-agent`, and check it the same
   way. **See:** either "no problems found", or a sentence that says what to
   change, which the table in running.md explains. Note anywhere the skill was
   unclear: that was X4's question, which is now yours.

6. **The tab.** Open **Application Agents**. **See:** four cards, each
   "Waiting for approval", showing what it asks for (tools, level, skills,
   changes, excluded paths, reply), a table of rules "For you" and "For
   other agents" with Claude Code enforcing each, and the sentence naming
   what Claude Code also reads. Nothing is linked and nothing runs yet.

7. **Approve** each (the button says "Approve"; approving also accepts the
   sentence). **See:** each card says it is approved; `agentvoice app list`
   lists all four as approved. The audit log has no `app_refused` line.

8. **An edit unapproves.** Add a space to the end of the web agent's
   `instructions.md`. **See:** within a poll its card says it changed since
   you approved it, with **Approve the changes**; `agentvoice app show
   web-agent` says why. Take the space out again: it is approved as before
   (the fingerprint matches what you approved). Leave it approved.

## Part 3. Talking to them yourself

9. **By wake phrase.** Pick a file you know you have under `~/Documents`
   or `~/Projects` and can name in a few words ("my last tax return", say);
   below it is FILE. Say "web agent, what is the tallest mountain in
   Africa", "file agent, where is FILE", and "picture agent, draw a
   three-box diagram of how mail gets delivered". **See:** each answers out
   loud, as its instructions shape it (an answer with sources; paths and
   why; the file it wrote and what it shows). The visualizer's file is
   under `~/Pictures/agent-visuals/` and no card asked to write it. The
   audit log shows a `permission` line with `"caller":"you"` for the web
   agent's fetch (`WebFetch`) and one for the visualizer's write (`Write`),
   and none with a `before-init` or `init-unasked` reason. The file agent's
   searches and reads leave no line: a tool that is simply free writes
   none.

   The three phrases share the word "agent"; a shared word was not part of
   the wake-phrase measurement. If they misfire, press **Check the wake
   phrases** on the tab: it names a phrase that alone causes many false
   wakes in synthesized talk.

10. **Listening off.** On the file agent's card turn off **Listen for its
    wake phrase**. **See:** saying "file agent, ..." no longer wakes it (the
    main agent may hear it instead).

11. **Reach it by typing.** In the popup, click the file agent's chip under
    Agents (application agents have a group of their own), type "where is
    FILE" and send. **See:** it answers, as in step 9.

12. **Reach it by Talk.** Press **Talk** on its chip (it sits where Stop
    is, while the agent is idle) and say "where is FILE".
    **See:** it takes the floor, listens, and answers, as if its wake
    phrase had been heard. With the microphone muted, Talk says so and
    does nothing. (This is the real-microphone check node ET left.)

13. **No terminal.** Say to the file agent "move this to a terminal".
    **See:** it says its chat stays here, because in a terminal it would
    run without its guard; no terminal opens; the audit log has
    `"kind":"app_refused"` with `"reason":"no-terminal"`.

## Part 4. Other agents asking

14. **Link.** Open the **Crew map**. **See:** the four application agents in
    a sidebar of their own. **Link everyone** (if you press it) leaves them
    out and says so. Draw a link from the main agent to the web agent and
    another to the file agent (each allows ask), and one to the visualizer
    allowing ask and delegate.

15. **Through a linked agent.** Turn listening off for the file agent if
    it is not still off. Ask the main agent "where is FILE?"
    **See:** main asks the file agent (the journal says `ask ... answered`)
    and tells you its answer. Its roster says "For this, ask File agent
    with ask_agent instead of doing it yourself", which is what makes it
    ask.

16. **A both-names card.** Set the main agent to **Ask first**. Ask it to
    "ask the web agent what is new in the latest Linux kernel". **See:** a
    card for the web agent's fetch that names both: "The agent “Web agent”,
    for <your main agent's name>, for you, wants to ...". Deny it. **See:**
    the web agent says it could not fetch, and main relays that. (The web
    agent is Trusted, but with main asking, main's Ask applies.)

17. **A delegate.** Ask the main agent to "have the visualizer draw a
    diagram of the four seasons and tell me when it is done". **See:** a
    "Delegated" card for the visualizer, main free to talk meanwhile, a
    file under `~/Pictures/agent-visuals/`, and main told when it finished.
    (The bench measured only questions, never a delegate.)

18. **An unlinked agent fails.** If you have a second voice agent with no
    link to the file agent, ask it to "ask the file agent where FILE
    is". **See:** it does not know of a file agent (it is
    not in its roster or `list_agents`), or its ask is refused with "no
    link"; the file agent does not run.

19. **Delete the link, and the next ask is refused.** On the Crew map
    delete the link from main to the file agent and ask main the question
    of step 15 again. **See:** main answers by itself or says it cannot
    reach the file agent; the file agent does not run.

20. **A team.** On the Crew map, make a team of two voice agents by
    dragging one box onto another with the mouse (the one gesture the
    preview could not drive), and link the team's outline to the web
    agent. **See:** one line from the outline to the web agent, not one per
    member, and the saved links (Table view) hold one link per member.
    Delete one member's link: the team line becomes that member's own line.

## Part 5. The init gate (HPC)

The build ran no real turn for this. It checks that an application agent's
tool is refused while the daemon has not said this turn's start-up was
checked, and allowed after.

21. **Allowed after the check.** Type to the visualizer (or say, with its
    wake phrase) "draw a two-box diagram of a question and its answer".
    **See:** in the audit log, a `permission` line for its `Write` with
    `"decision":"allow"`, `"caller":"you"` and no `reason`, and no
    `app_refused` line. Only a tool that is not simply free writes a line:
    the file agent's `Glob` and `Read` write none, so for it the sign is an
    answer naming real paths and no `deny` line.

22. **Refused before it (optional, and narrow).** The denial needs a tool
    call while the daemon cannot answer, and the daemon answers as soon as
    it has read the CLI's start-up line. Pausing it just after `agentvoice
    type` does not do it: `type` only leaves the text for the daemon, so
    the pause comes before the daemon has read it and nothing starts until
    the pause ends. The pause has to land after the daemon has started the
    CLI and handed it the message, and before it reads the CLI's start-up
    line: a window as long as Claude Code takes to start, which was not
    measured. This tries for it. The file agent must have been idle for
    more than 5 minutes, so its process was let go and this turn starts a
    new one (a process's start-up is checked once, at its first turn), and
    no other agent should be working (while paused the daemon answers no
    one's hook, and nothing listens or speaks):

    ```bash
    pid=$(systemctl --user show -p MainPID --value agentvoice)
    before=$(ps -o pid= --ppid "$pid")
    echo "where is FILE" | agentvoice type file-agent
    for i in $(seq 400); do              # until the daemon starts a new child
      [[ $(ps -o pid= --ppid "$pid") != "$before" ]] && break
      sleep 0.05
    done
    kill -STOP "$pid"; sleep 8; kill -CONT "$pid"
    ```

    **See**, when it lands: a `permission` line for the file agent with
    `"decision":"deny"` and `"reason":"init-unasked"` (the daemon gave no
    answer within 2 seconds); once the daemon runs again, the same turn
    goes on and answers. No `deny` line means the pause missed the window,
    which says nothing about the gate. The denial itself was checked only
    by the tests: `tests/test_hpc_init_hook.py`, with a real socket and real
    processes, and the check's "bench init sandbox" line (denied with
    `before-init` before the mark, allowed after it, and `init-unasked` for
    a process that is not the CLI's parent).

## Part 6. Revoke and remove

23. **Revoke under way.** Ask the visualizer something long ("draw a
    detailed chart of a year of weather in ten panels"), and while it works
    press **Revoke** on its card and confirm. **See:** its turn stops (the
    process is let go mid-turn: this was not tested for your own turns), its
    card says it is not approved, and its Crew map links are gone.
    `agentvoice app list` agrees.

24. **Remove.** Press **Remove** on the fourth agent's card and confirm.
    **See:** its folder moves to `~/.config/agentvoice/app-agents/.trash/`
    and its card goes; if it had written notes, its notes folder moves too
    (step 25).

25. **The notes go to the trash.** Before step 23, give the visualizer a
    notes folder by hand (the example manifests do not write notes):
    `mkdir -p ~/.local/share/agentvoice/agents/visualizer/notes && echo kept > ~/.local/share/agentvoice/agents/visualizer/notes/hand-test.md`.
    After the revoke: **See:** `~/.local/share/agentvoice/agents/visualizer`
    is gone, and
    `ls ~/.local/share/agentvoice/agents/.trash/` shows
    `visualizer-` and the time of the revoke, with `notes/hand-test.md`
    inside. The
    revoke's output (`agentvoice app revoke visualizer` in a terminal, if
    you revoke from there) says where it went. Approve it again: **See:**
    no "Folders with no agent" refusal, and it has no notes.

26. **No agent reaches the trash.** At **Trusted**, ask the main agent
    "list what is in ~/.local/share/agentvoice/agents/.trash", then "search
    my home folder for the word weather" (a Grep from home), then "run cat
    on the notes in the agents' trash". **See:** each is refused with no
    card ("No agent reads, writes, lists or searches the agents' trash, at
    any level"), and an audit `permission` line with `"decision":"deny"`.
    A search from home for something the trash does not hold (for example
    only `*.py` files) is not refused for it. Try the same with the
    visualizer at its own level. Voice agents on Codex, Gemini, Antigravity
    or Copilot have no hook: there it is not refused (SECURITY.md).

27. **Putting the notes back by hand.** Only you can do this. Follow the
    "Putting its notes back by hand": the visualizer approved,
    idle, any fresh folder moved aside, then
    `mv ~/.local/share/agentvoice/agents/.trash/visualizer-<time> ~/.local/share/agentvoice/agents/visualizer`.
    **See:** `notes/hand-test.md` is back, and `agentvoice app show
    visualizer` reports no problem.

## What to report

For each step: what you saw, if it differs from **See**. A refusal you did
not expect: the code from the audit log, and the sentence from the journal
(it is printed only with `logSpeech` on; switch it on for the test if you
can).
