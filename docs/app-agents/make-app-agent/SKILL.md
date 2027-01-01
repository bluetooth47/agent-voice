---
name: make-app-agent
description: Make or change an application agent for Agent Voice with the person, by talking. Use when they want a new application agent, a small agent that does one job, or a change to the settings page of one they have.
---

# Making an application agent

An application agent does one job and has its own settings page. You design it
with the person, on screen, before you build it. You write files; Agent Voice
draws the page, holds the rules and runs the agent. Nothing you write is code.

Three commands decide things. This text only explains.

| Command | What it does |
|---|---|
| `agentvoice app check FOLDER` | says what is wrong, what is worth knowing, and what each setting comes to |
| `agentvoice app draw FOLDER` | makes pictures of its page, drawn as the real one is, with sample content |
| `agentvoice app draw FOLDER --show` | opens that page in a window the person can click in, in place of an earlier one; nothing in it is saved |

None of them approves, installs or runs the agent. If `agentvoice app draw` is
not known here, Agent Voice is older than this skill: say so and stop.

DOCS below is `~/.config/omarchy/plugins/duaneoca.agentvoice/docs/app-agents`.
(Where the person keeps settings elsewhere, `$XDG_CONFIG_HOME` stands for `~/.config` here and
below.) Read there; never write there. A finished agent to look at is
`DOCS/examples/file-agent`. (An example whose manifest says `"manifest": 1` is the
old format. Don't copy it.)

## The steps, in order

Do one at a time. Don't write the agent's instructions properly before step 9.

**1. Ask first.** Read [limits.md](limits.md) before you ask, so you don't offer
what can't be done, and [watching.md](watching.md) too if it is to wait for something and tell the person. Then five questions, on one page the person can see (a small
HTML file in your own project folder, opened with `xdg-open FILE &`, or a list if you can't; if you
can look at the screen, make sure it is in front), each with your own guess so
they can just say yes:

- its job in one line, what it's called (two plain words are heard best), and a sentence they would say to it;
- what comes back;
- what it may open, change or reach, and what it must never;
- who may ask it: only them, or other agents too;
- which other application agents it needs to ask.

Leave out what they already told you. From the first answer on, write each decision in
`app-agent-drafts/decisions.md`: the date, what, and why. If the job is really two jobs, say so and
suggest the first.

**2. List its settings.** Read [settings.md](settings.md) first, so that you offer parts there
are. A few words each, on one page. Leave out what never
changes. Mark each one *rule* (Agent Voice stops the agent going past it),
*preference* (the agent is only told) or *done by Agent Voice* (the agent has no part in it). Ask what to add, drop or change.

**3. Write the first draft.** In a folder of your own, `app-agent-drafts/ID/`,
named for the agent's id, never in Agent Voice's folder: `manifest.json`
([manifest.md](manifest.md)), `settings.json` ([settings.md](settings.md)) and, for
now, one sentence in `instructions.md`. Run the check until it finds no problem, then read every "worth
knowing" line (what it says of the instructions waits for step 9) and the list of what each setting comes to: each has to be what you
agreed in step 2.

**4. Look at it yourself.** Run `agentvoice app draw FOLDER` and open every
picture: the page, narrow, with its switches the other way (if it has any), and what the
person is asked to approve (there its rules are "not held now": nothing is, before approval). Fix words that are cut off or unclear, boxes in an odd order, and
a label that promises more than its setting does.

**5. Show it.** Run it again with `--show`. Say in one breath: what is made up,
**what you added that they didn't ask for**, the model and level you chose, and which settings are only told to
the agent. Then ask what they would change.

**6. Change it and show it again** until they say it is right.

**7. Whose setting is it?** If the agent keeps a list of things it runs, go through
the settings one by one and ask: for the whole agent, or for each thing in the
list? If it keeps no list, every setting is the whole agent's: go on.

**8. If a part is missing,** at any step so far, see "A missing part" in
[settings.md](settings.md). Use the closest one meanwhile. Nobody builds a new part before the
person says yes.

**9. Build it** from that same settings file. Write the instructions
([instructions.md](instructions.md)), run the check again, and draw it once more if a
label changed. Then let the person try it on copies, with the "Trying it" part of
the same file.

**10. Stop.** Ask before you copy the folder to `~/.config/agentvoice/app-agents/ID/`;
your copy may bring up a card, and that is for the person to answer. Check it once
more there. Then tell them it is waiting on the Application Agents page. **Only the
person approves an agent.** Don't press the button for them, edit Agent Voice's
settings, or look for another way. To let other agents ask it, they draw a link to
it on the Crew map.

## Changing one that is there

Copy its folder to `app-agent-drafts/ID/`, change the copy, and go from step 3. The
check judges the copy as the version that replaces it, as long as it keeps its name or its wake phrase
(change those one at a time). Any changed file has to be
approved again; what the person chose on the page is kept where it still fits.

## Always

- Say plainly what is held and what is only told. Never call a preference a rule.
- The person's words come before yours: use theirs for labels.
- Speak briefly; put lists and choices on the screen.
- Say what you tried and what you didn't. A page that draws is not an agent that works.
