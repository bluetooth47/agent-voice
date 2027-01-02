# Agent Voice

[![check](https://github.com/bluetooth47/agent-voice/actions/workflows/check.yml/badge.svg)](https://github.com/bluetooth47/agent-voice/actions/workflows/check.yml)

**Talk to your coding agent, and hear it answer.** Agent Voice is a voice
extension for [Omarchy](https://omarchy.org). Say a wake phrase, ask for
something, and the agent on your machine (Claude Code, Codex, Gemini,
Antigravity, Copilot, or a model behind an OpenAI-compatible endpoint) does
it and answers out loud.

![The bar popup beside the settings' Overview: the picked agent's chats and the settings by the service switch, the microphone level with open mic and Mute beside it, the agents with Stop all, quick switches and the last exchange; and the Overview's tour reminder, today's numbers and the microphone](docs/images/hero-popup-2.png)

- **Local first.** The wake word, transcription and speech all run on your
  machine, CPU only. Only the agent's own call leaves it, if your agent does.
- **You own the microphone.** Nothing listens until you turn it on, and
  that consent is per session: a reboot or a logout turns it off again. A
  locked screen always closes it.
- **It asks before it acts.** Below Trusted, a change the agent wants to make
  comes up as a card on screen, and silence means no.
- **Built for old hardware.** It was benchmarked on a 2014 laptop. If a part
  needed a GPU, it did not ship.

Omarchy already has dictation: Voxtype types what you say into the focused
window when you hold F9. Agent Voice is the other half. It uses a wake word
instead of a key, sends your words to an agent instead of a text field, and
speaks the answer back. The two work side by side, and Agent Voice stops
listening while Voxtype, a call or a recorder has the microphone.

## Contents

- [Install](#install)
- [First run](#first-run)
- [Talking to it](#talking-to-it)
- [Agents](#agents)
- [Application agents](#application-agents)
- [What an agent may do](#what-an-agent-may-do)
- [The settings](#the-settings)
- [Privacy](#privacy)
- [When something is wrong](#when-something-is-wrong)
- [What it costs to run](#what-it-costs-to-run)
- [Removing it](#removing-it)
- [Development](#development)
- [License](#license)

## Install

Two steps. The first adds the bar icon and the settings:

```bash
omarchy plugin add https://github.com/bluetooth47/agent-voice.git --enable
```

The second installs the part that listens, a Python service with a few
hundred megabytes of models behind it. Open the bar icon and it offers to do
this for you, or run it yourself:

```bash
~/.config/omarchy/plugins/duaneoca.agentvoice/install.sh
```

It needs `uv` and brings its own Python, so an Omarchy update never breaks it.
It also installs `bubblewrap` and `poppler` if they are missing: without
bubblewrap, file search and application agents on Antigravity don't work at all, and
without poppler, file search can't read inside PDFs. Watcher's window pictures
need `grim` and `tesseract`; the installer only says so if one is missing and
installs neither. Expect about 750MB on disk.
Two optional wake engines can be added later from the settings, or with `--oww` (openWakeWord, about
150MB) and `--sherpa` (sherpa-onnx, about 60MB).

The installer also offers to add these key bindings. It never replaces a key
you have already bound, and if you say no it prints them for you to paste:

| Key | What it does |
|---|---|
| F8 (hold) | Talk to the agent without the wake word. A press while it is answering stops it. |
| Super+Alt+Space | Mute or unmute the microphone. |
| Super+Ctrl+Space | Stop the answer, keep listening. |

F9 stays Voxtype's, and Super+Space stays Omarchy's launcher.

## First run

The first time the settings open, a short **setup** walks through three
things: your microphone level, the wake word (choose a phrase, then say it
three times to see how many woke it), and which of the agents on your
machine answers. Each step changes only what you change, and **Skip setup**
changes nothing.

![Setup's last page: a summary of the microphone, wake word, agent and service, and three choices: Show me around, Talk me through it, or I'll explore](docs/images/setup.png)

Its last page offers two ways to learn the rest, or to skip straight to the settings. Neither starts by itself.

**The tour** is eighteen short stops you click through, about four minutes.
Each stop dims the screen, leaves the real control lit and usable, and
explains it in a card beside it. It covers the bar icon, mute, open mic, the
readout, a practice permission card, your agent and its permissions, and the
pages you can leave for later. Enter moves on, Left goes back, and Esc ends
it. It changes nothing. Start it again from the About page, or by saying
"show me around".

![A tour stop: the Agents page dimmed, the Permission card lit, and the tour's card beside it explaining Ask first, Edits are fine and Trust everything, with Back and Next](docs/images/tour-2.png)

**The guide** is the same route, talked through. It is a temporary agent
that runs on your main agent's program (Claude Code or Codex), listens
without a wake phrase, points at things on screen and answers questions as
it goes. Talk to it naturally: "skip to the end", "go back", "say that
again" and "show me permissions" all work. It can read and point, nothing
more. It can suggest a preference such as a voice or the speaking speed,
but nothing is written until you press **Apply**. Say "that's all" or press
**End guide** to finish, and a summary shows what it covered.

![The guide pointing: the Conversation page dimmed, the "Closes after" control lit, and the guide's note beside it explaining open mic](docs/images/guide-2.png)

In the settings, **Ctrl+F** searches every page. Type "pause" or "voice",
press Enter, and it opens the page and puts the keyboard on the control.

## Talking to it

| You want to | Do this |
|---|---|
| Ask something | Say the wake phrase, then your request: "hey computer, what's on my calendar?" |
| Ask without the wake word | Hold F8 and talk. Best in a noisy room. |
| Follow up | Just keep talking. It listens for a few seconds after each answer. |
| Keep talking for a while | Say "keep listening", or click the open-mic icon beside Mute in the popup. It stops after ten quiet minutes. With several agents, what you say goes to whoever has the floor; start a sentence with another name to hand it over. |
| Stop the answer | Press F8 or Super+Ctrl+Space, or click Stop. On a headset, just talk over it. |
| Stop one agent | Say "Sora, stop", press the stop inside its name in the popup, or press Stop on its card. The others carry on. |
| Interrupt while it works | Say the wake phrase again, then the new request. An agent busy with a task another agent gave it finishes that first, then answers. |
| Stop every agent at once | Say "full stop", or click **Stop all** in the popup. |
| End a conversation | Say "goodbye", "stop" or "never mind". |
| Go quiet for a while | Mute: Super+Alt+Space, or **Mute mic** in the popup. |
| Carry on typing | Say "move this to a terminal". The chat opens there, ready to resume. |

Commands also work at the start or end of a sentence: "take notes, and keep
listening" opens the mic and sends "take notes". `agentvoice commands` lists
every phrase and where it counts.

Three short sounds tell you where it is without looking: two rising notes
when it heard the wake word, one soft note when it heard you finish, and a
chime when a long task is done. While it works, the readout in the corner
shows what you said and what it is answering. Click **more** to read both in
full, or click the readout to open the whole conversation.

![The readout unfolded: the question in full, then the whole answer, with "less" in its header](docs/images/readout-more.png)

With more than one agent the readout becomes a column of cards, one for
each agent with something under way, in the order you called them. Each
says what that agent is doing, shows its own words, and has its own Stop.
The outlined card **has the floor**: with open mic on, anything you say
without a name goes there. Marks on a card say the rest: a task it is doing
for another agent, a question it asked, a message left for it, a request
waiting for your approval (click it to review), a reply waiting its turn to
be spoken, or how long it has been quiet on a long step. A card fades a
while after its agent finishes, and a locked screen clears them all.

![The readout as cards: open mic with Sora holding the floor; Theo speaking, having asked Sora something; Sora with a reply waiting; Hazel working on a task for Theo, with a message from Juno and a request waiting for approval](docs/images/readout-cards.png)

**Mute or switch off?** Mute releases the microphone and keeps everything
loaded, so it is back the moment you unmute. The service switch unloads
about 600MB and takes three or four seconds to come back. Use mute for a call
or a quiet moment, and the switch when you are done for the day.

## Agents

The main agent follows Omarchy's default agent, so changing it there changes
who answers. You can add up to eight more on the **Agents** page. Each has
its own name, wake phrase, program and model, voice, permission level,
project folder and conversation. Say "hey computer" for one and "otto" for
another, or start a sentence with a name ("Sora, check the build") to reach
that agent from anywhere. They can work at the same time and take turns to
speak. Inside an open window (open mic, or the few seconds after a reply), say
the name with the request: "Sora, check the build" goes to Sora, while
"Sora" on its own only puts a note on the readout. If a name is often
misheard inside a window, its card on the Agents page says so.

With more than one agent, talking over one on a headset stops its voice, not
its work: the rest of its answer appears on its card marked "voice cut".
What you said goes to the agent you name. With no name, it goes to the agent
with the floor if open mic is on and that agent is free. Otherwise (open mic
off, which is the default, or the floor's agent busy) it goes to the agent
you talked over, as a new request that replaces its turn: say a name to
leave its work running. A dictation or a call in another program stops the
voices too: the agents keep working, and what they would have said waits
until the microphone is back.

![The Agents page: the agents in a row, the main one chosen, and its Setup tab with the Identity, Permission, Voice and While it works cards](docs/images/agents-2.png)

These have answered real turns here, and nothing else is offered:

| Runs on | Remembers the conversation | Can use tools | Can ask permission on screen |
|---|---|---|---|
| Claude Code | yes | yes | yes |
| Codex | yes | yes | no: held read-only below Trusted |
| Antigravity | yes | yes | no: held to its safest mode |
| Gemini | no | yes | no: held to its safest mode |
| Copilot | no | yes | no: held to its safest mode |
| An OpenAI-compatible endpoint (Ollama, OpenAI, Groq, xAI and others) | yes, the last eight turns | no | not needed: an endpoint acts on its own machine |

For an endpoint, choose **Endpoint** as the agent's program. Presets fill in
the address, **Test connection** says in plain words what is wrong, and keys
are kept in a private file, never in the settings.

**Working together.** Claude Code and Codex agents can ask each other
questions, hand each other tasks, pass on a conversation or leave a
message, but only along a link you draw on the **Crew map**. A link goes one
way, can ask you first, and can be deleted while work is under way.
Quarantine holds an agent apart from the rest. An agent may have one task
open with each agent it has a delegate link to, and the work it hands out
shows up as cards ("Delegated · for Theo"), so you can see who is doing
what for whom. Each agent's collaboration, whether it takes work from
others, and whether it may search saved chats are set in the panel of the
agent you click on the Crew map.

![The Crew map: three agents as boxes, arrows between them labelled with what each link carries, and the quarantine zone underneath](docs/images/crew-map-2.png)

**Tools and skills.** On an agent's **Tools & skills** tab, under
**Agents**, each agent has switches for desktop tools (windows, workspaces,
media, clipboard), the browser, the MCP servers and command-line tools found
on your machine, and skills.
Everything found on the machine starts switched off. **Communal** sets rules,
skills and notes that every agent shares. Communal's Notes tab has a grid of
which agents read each note: tick the ones that may read it.

![Agents, Tools & skills: skills from Communal, each with Exclude, and the agent's own skills, each with a switch](docs/images/skills-2.png)

Agent Voice also gives its agents three skills of its own: the exact
Omarchy commands and key bindings on your machine, what you can say to Agent
Voice, and what it can do and where to click. So "how do I keep the mic open?"
and "how do I stop you asking about every edit?" get real answers. They are
listed under **Communal**, Skills, and on each agent's **Tools & skills** tab.

## Application agents

An application agent does one job, under rules you approve. Five come with the
plugin, as folders in [docs/app-agents/examples](docs/app-agents/examples):

| Agent | What it does | Runs on |
|---|---|---|
| File agent | Finds where a file or folder is, and says why it matched. It is told not to read out what is in it. | Claude Code |
| Notes helper | Finds, sorts and tidies the notes your agents share, and says what changed. | Claude Code |
| Watcher | Watches a chat, program, file or window and tells you when it finishes, gets stuck, needs your answer or errors. | Claude Code |
| Visualizer | Turns what you give it into a diagram or chart, saved as a picture file, and opens it. It reads only its save folder and the folders you add under "Look in" (none at first); what it reads there goes to Google. To use your own design skill, add it under `skills` in `manifest.json` and approve the Visualizer again. Say "picture agent". | Antigravity |
| Web agent | Looks things up on the web and answers briefly, with its sources and how sure it is. | Antigravity |

To use one, copy its folder into `~/.config/agentvoice/app-agents/` and approve
it on the **Application Agents** page. To make your own, give one of your agents
the skill `make-app-agent` (its Tools & skills tab, **Add a skill**) and say what
you want. It asks a few questions and shows you the new agent's settings page
before anything is built. [docs/app-agents/running.md](docs/app-agents/running.md)
is the guide to approving, using and fixing one.

- **You approve it**, on that page and nowhere else: there is no command that
  approves. The card shows what it asks for. Change its manifest, instructions, settings file, private paths or skills and it is
  unapproved until you approve it again. `agentvoice app check FOLDER` says
  what is wrong with one and approves nothing.
- **Each has its own settings** on the page: the folders it may look in or
  never touch, what it tells you about, where pictures are saved. A setting
  marked enforced is a rule Agent Voice holds it to; the others are only told to
  it. You can also ask the agent to change one: it shows you the change, and
  nothing is written until you say yes on screen. (An agent on Antigravity
  can't offer this; use the page.)
- **You talk to it** by its wake phrase, by typing to it, or with **Talk** on
  its chip in the popup. You can stop listening for its wake phrase and still
  reach it the other ways. Typing to one is off while any of your agents runs on
  a program with no permission hook (Codex, say), which could type to it as you;
  the readout says so.
- **Your other agents ask it** only along a link you draw to it on the **Crew
  map**. A link lets an agent ask it a question or give it a task, nothing else.
  One application agent asks another only if you approved it with that agent
  named (Notes helper may ask File agent).
- **On Claude Code** it has only what you approved: its tools, its skills and
  its level. When another agent asks, the lower of the two levels applies.
- **On Antigravity** it runs in a closed box that holds it to
  its folders, and what it writes is checked file by file as it is copied out; the
  rest is only told to it. It can read your Google sign-in while it runs and
  send what it reads out through Google; the card says so before you approve.
  Your other agents may ask it only if you turn that on for it.
- **Codex, Gemini and Copilot** can't run one.

Not yet tried with a real turn: Notes helper on any model, and Visualizer and
Web agent on Antigravity. The numbers in `bench/FINDINGS.md` (§65 and §66) are
from the first versions of these agents, all on Claude Code, and do not
describe today's.

## What an agent may do

Each agent has its own level, and an agent you have not decided about is
treated as **Ask first**.

| Level | What happens |
|---|---|
| Ask first | Every change comes up as a card. |
| Edits are fine | It may edit files inside its project folder. Commands, web fetches and anything outside the folder still ask. |
| Trust everything | Nothing is asked. |

![A permission card: which agent wants to run which command, the command in full, a countdown, and Deny, Allow once and Allow all in this chat](docs/images/permission-card.png)

A card shows the exact command, counts down, and denies if you do nothing.
Reading files is never asked about, because a card on every read would teach
you to click yes. Only the card on your screen can say yes: an agent that
tries to answer its own card gets a no. A locked screen denies every card.

Some files always ask, even at Edits are fine, because changing them would
make something else run: Claude Code's settings, `.mcp.json`, `.envrc`, git
hooks and the like.

**The limits, plainly.** Agent Voice gives an agent a microphone and your
shell, running as you. The permission card guards against accidents and a
passing stranger. It is not a sandbox. A shell command can read files the
card cannot name, answers are spoken aloud in whatever room you are in, and
a wake word is an open microphone. Prefer Ask first or Edits are fine on a
machine that matters. [SECURITY.md](SECURITY.md) has the full list, and how
to report a problem.

## The settings

The settings have eleven pages. The ones you will visit most:

**Listening** is laid out the way a wake word travels: the microphone and its
gate, the first listener (the wake engine), a second check, and the decision.
**Test my wake word** counts how many tries woke it and why the others did
not. Three engines are offered because they fail differently: Vosk takes any
phrase and is the default, openWakeWord separates near-misses better, and
sherpa-onnx catches short names with the fewest false wakes.

![The Listening page: four numbered stages, the microphone with its gate, the first listener with its engine, the second check, and the decision](docs/images/listening-2.png)

**Conversation** sets the pace (Patient, Balanced or Snappy), the follow-up
window, open mic, how long an agent stays quiet before it speaks while it
works, and talking over an answer. Whether an agent talks while it works is
set on its **Setup** tab. Conversation says whether talking over an answer
works right now, with your current output, and **Check microphone** tests
your room for it.

![The Conversation page: the pace, follow-ups, and open mic switched on with Theo holding the floor](docs/images/conversation-open-mic-2.png)

**Voice and sounds** gives each agent its own voice and speed. Every voice
can be heard before you download it, and **Test** plays one you have.

![The Voice and sounds page: quick switches, each agent's voice with a Test button, and the voice library](docs/images/voice-2.png)

**Chats** keeps this session's conversation in memory. With saving switched
on, it also keeps past chats you can search, continue, rename, pin, export
or pass to another agent. "Theo, continue the chat about the garden" works
by voice too.

![The Chats page: this session and saved chats grouped by day, and one chat open as a conversation](docs/images/chats-crew-2.png)

The rest: **Overview** (what it is doing and how it has been going),
**Agents** (every agent's Setup, Personality, Tools & skills, Notes and
Advanced tabs), **Communal**, **Crew map**, **Other settings** (the readout,
key bindings, logs and repairs) and **About** (versions, the tour,
diagnostics and removal).

The settings window can be resized from its bottom-right corner. Its title
row sets the text size, from 80 to 220 percent. Both are remembered.

## Privacy

- **Nothing you said goes to the system log**, unless you switch on
  **Write what is said to the system log** in Other settings. The log keeps
  the shape of each turn (timings, wake events, tool names, errors), never
  the words.
- **This session's conversation is kept in memory only**, readable by you
  alone, and is gone when you log out.
- **Saved chats are off by default.** Switched on, they live in
  `~/.local/share/agentvoice/chats/`, readable by you alone, for as long as
  you choose.
- **Spoken requests never travel on a command line,** where other accounts
  on the machine could read them. They go to the agent privately.
- **File search keeps a copy.** An application agent that searches files does
  it in an index on your machine, holding file names and the words of text files
  and documents.
- **Your agent keeps its own history.** Claude Code, Codex and the rest
  record their sessions in their own folders. That is theirs to configure,
  not Agent Voice's.

## When something is wrong

**It does not wake, or wakes too often.** Open **Listening** and run **Test
my wake word**. If it misses you, lower the threshold; if it wakes when
nobody called it, raise it. **Gate follows the room** helps when the room's
noise changes during the day. For openWakeWord, a personal verifier trained
on about two dozen clips of your voice rejects other voices
(`agentvoice-train-verifier`). `agentvoice monitor` shows the scores live.

**It will not let you interrupt through speakers.** On a laptop, the
answer reaches the microphone about as loud as your voice, so talking over
it cannot be heard reliably. Use F8 or Super+Ctrl+Space instead. A headset
does not have this problem. `agentvoice calibrate` measures your own room.

**A turn failed.** The readout says why in plain words: a usage limit, a
sign-in, or a service it could not reach.

**Anything else.** Settings, then **About**, then **Copy diagnostics** puts a
short report on the clipboard: versions, the settings you changed and recent
log lines, with nothing you said and no keys. **Show** lets you read it
first. To watch the service live:

```bash
journalctl --user -u agentvoice -f
```

## What it costs to run

About 600MB of memory and 5% of one core while idle, mostly the models:
Whisper for transcription, a Piper voice, and the wake engine. Only the
models in use are loaded. On disk it is about 750MB, or 900MB with
openWakeWord. Every figure was measured; [bench/FINDINGS.md](bench/FINDINGS.md)
has the numbers, the hardware and the method.

## Removing it

Settings, then **About**, then **Remove Agent Voice** takes off the service,
the models and the widget in one go. By hand:

```bash
~/.local/share/agentvoice/app/install.sh --uninstall
omarchy plugin remove duaneoca.agentvoice
```

It leaves behind what cannot be downloaded again (a trained verifier and the
recordings it was built from), the login keyring and Whisper's shared model
cache. It names each one on the way out, with the command to remove it.

## Development

```bash
VIRTUAL_ENV=~/.local/share/agentvoice/venv uv pip install -r requirements-dev.txt
./bin/agentvoice-check          # fourteen static checks, then about 6,600 tests
```

The check takes about a minute and writes nothing in the tree. Work in a
clone, not the plugin folder: Omarchy reloads the whole shell when anything
there changes. `bin/agentvoice-deploy` puts a checked commit on the desktop.

- [CONTRIBUTING.md](CONTRIBUTING.md): how to send a change.
- [AGENTS.md](AGENTS.md): the working rules, for people and agents alike, and
  the guides in [docs/dev/](docs/dev/).
- [docs/CODEBASE.md](docs/CODEBASE.md): how the code is laid out and fits
  together.
- [CHANGELOG.md](CHANGELOG.md): what each milestone changed.
- [bench/FINDINGS.md](bench/FINDINGS.md): every measured claim.

The screenshots are made by `bench/preview/preview.sh` on the Tokyo Night
theme, from a synthetic configuration and scratch data, so every agent and
chat in them is made up.

## License

MIT, in [LICENSE](LICENSE). The models are not covered by it: the installer
downloads Whisper, Piper, Vosk, openWakeWord, sherpa-onnx and Supertonic
from their own projects, each under its own terms. A trained verifier is
yours and stays on your machine.
