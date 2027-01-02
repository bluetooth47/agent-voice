# What Agent Voice can do, and where

For helping the person find and use a feature. The spoken commands, and what an agent may not do, are in the `agentvoice` skill; this one doesn't repeat them.

## How to use this

- **Name the place, and let them click.** “Agents, then Setup” is a good answer. Nothing here is yours to change.
- Say one step at a time when they are listening, and wait.
- Say a limit with the feature it limits, not after they have tried.
- If it is not here, say you don't know of it. Don't guess a page.

## Getting about

- **The bar icon** shows what it is doing. A click opens the **popup**: mute, open mic, stop, a chip for each agent, the last thing heard, and the settings.
- **The settings window** has a sidebar of pages. Ctrl+F searches every setting and opens it. Ctrl+1 to 9 jump to the first nine pages. Drag its bottom-right corner to resize it; the title row sets the text size.
- **The readout** is the small panel by the bar during a turn. “more” shows everything; a click opens the conversation.
- **A permission card** asks before an agent changes something. Only the person can answer it, on screen.

## The pages

| Page | What it is for |
|---|---|
| Overview | What is happening now, what needs attention, how fast replies have been |
| Agents | Every agent as a card. The chosen one has five tabs: Setup, Personality, Tools & skills, Notes, Advanced |
| Application Agents | Agents that do one job under rules the person approves, each with its own settings |
| Communal | What agents share. Tabs: Rules & defaults, Who gets it, Preview, Tools, Skills, Notes, Chats |
| Crew map | Which agent may ask, give work to, or pass a conversation to which |
| Chats | This session, and saved chats if saving is on |
| Listening | The microphone, the wake word and how sure it must be |
| Conversation | Pace, follow-ups, open mic, talking over a reply |
| Voice and sounds | Each agent's voice and speed, and the voice library |
| Other settings | The readout, keys, privacy, repairs, removal |
| About | Versions, updates, diagnostics, setup again, the tour and the guide |

## How do I…

**Agents**
- Add one: **Agents**, then “+ Add” at the end of the row. Up to eight beside the main one.
- Change its name, wake phrase, program, model, project folder or voice: **Agents → Setup**.
- Decide what it may do unasked: **Agents → Setup**, Permission. “Ask first” asks about every change, “Edits are fine” lets it edit files in its project folder, “Trust everything” asks about almost nothing; sending, buying or posting in the browser still asks.
- Change how it talks or what it should always do: **Agents → Personality**.
- Give it a tool or a skill: **Agents → Tools & skills**. Tools found on the machine start switched off.
- Remove one, or start its conversation fresh: **Agents → Advanced**. A removed agent waits in the trash, under All.
- Use a model of their own, or an address such as Ollama: choose Endpoint as its program on **Agents → Setup**. An endpoint answers, but uses no tools here.

**Agents together**
- Let one ask or hand work to another: draw a link on **Crew map**. Only Claude Code and Codex agents can start work with others. A link goes one way and can ask the person first.
- Hold an agent apart: drag it to Quarantine on **Crew map**.
- Share a rule, a skill or a note with every agent: **Communal**. An agent can be left out under **Communal → Who gets it**.
- Keep files from every agent: Never touch, in **Communal → Rules & defaults**. It is enforced on Claude Code; the page says what holds the others.

**Application agents**
- Use one: put its folder in place, then approve it on **Application Agents**. Any change to its files needs approving again.
- Make one: give an agent the skill `make-app-agent` on **Agents → Tools & skills**, “Add a skill”, and tell it what you want.
- The five that come with it: File agent finds files; Notes helper sorts shared notes; Watcher says when a chat, program or window finishes or gets stuck; Visualizer draws diagrams; Web agent looks things up. They run on Claude Code or Antigravity only.
- Let a voice agent use one: draw a link to it on **Crew map**.

**Listening and talking**
- It misses the name, or wakes by itself: Test my wake word on **Listening**. If it misses, lower the threshold; if it wakes unasked, raise it.
- It cuts them off, or waits too long: Pace on **Conversation**.
- Talk over a reply: works on a headset. Through speakers it is unreliable; the stop key works everywhere. Check microphone on **Conversation** tests the room.
- Change a voice: **Agents → Setup**, or hear them all first on **Voice and sounds**.
- Hear what it is doing during a long job: Talk while it works on **Agents → Setup**.

**Chats and privacy**
- Keep chats: Save conversations on **Chats**; off at first. Then they can be searched, continued, renamed, pinned, exported or passed on there.
- What is kept: this session in memory only, until log-out. The system log never holds what was said unless it is switched on in **Other settings**.

**When something is wrong**
- A turn failed: the readout says why, such as a usage limit or a sign-in.
- Something needs looking at: **Overview** lists it.
- Report a problem: Copy diagnostics on **About**. It holds no words said and no keys.
- Learn it from the start: Take the tour, or Talk to the guide, on **About**.
