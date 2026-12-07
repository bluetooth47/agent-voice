# Walkthroughs: a tour you click through, and a guide you talk to

Status: **plan only, nothing built.** Written 2026-12-06 for review. Mockups
are in `docs/planning/walkthrough-mockups/` (HTML sources and rendered PNGs,
copies in `~/Pictures/Agent Voice Mockups/`). The questions for the person
are at the end, all answered 2026-12-06.

## What exists today, and the gap

First-run setup (M28, `Setup.qml`) already walks a fresh install through
four steps -- Microphone, Wake word, Your agent, Done -- and writes a marker
at `$XDG_STATE_HOME/agentvoice/setup.json`. It makes the thing *work*. It
does not show anyone *where anything is*: the bar icon and what its colours
mean, the popup, mute versus the service switch, the HUD, the permission
card, the settings pages. Those are learned by accident today, and the
CLAUDE.md lesson "mute was reachable only by a right click and a keybind,
and neither announces itself" is exactly that failure.

Two walkthroughs fill it:

1. **The tour** -- "Show me around". Classic product-tour coach marks: the
   screen dims, one thing is lit, a small card says what it is, Next. It takes
   about four minutes, eighteen stops (End tour on every one), works with no agent and no network.
2. **The guide** -- "Talk me through it". Omarchy's default agent (whatever
   `omarchy default agent` says; Claude Code here) runs as a guide over open
   mic. It walks the same ground, but you can interrupt with any question,
   and it answers by *pointing*: it lights the real control on screen and
   says what it does. It can also ask about your preferences and offer a
   change on a card, which happens only when you click Apply.

## Where they are offered

- **After setup's Done step** -- the Done page grows a "What next" row with
  three choices: *Show me around* (tour), *Talk me through it* (guide, only
  when an agent is ready), *I'll explore*. Mockup B1.
- **About page** -- "Take the tour" and "Talk to the guide" beside the
  existing "Run setup again".
- **The Overview reminder** -- same rule as setup's: offered once by itself,
  "Not now" ends the reminding.
- **By voice** -- "show me around" and "give me the tour" join the spoken
  command table in `speech_text.py` (so the Agent Voice skill learns them
  for free). The guide is *not* a spoken command on its own: starting it
  costs tokens, so it is started from a click, or the agent offers it and the
  person clicks the card's Start.

Neither is ever forced. Esc ends either one at any step; the marker records
where, and "Resume tour" picks up there.

## The main agent's default name (decided 2026-12-06)

Today a fresh install's main agent has no name of its own: `mainName` is
empty, so it is shown as its wake phrase, "Hey Computer". The person's
decision: **the main agent is named after the program that answers**.
Claude Code makes it "Claude", Codex "Codex", Gemini "Gemini", Copilot
"Copilot", Antigravity "Antigravity". The program is `mainProgram`, or
`omarchy default agent` when that is empty, read when setup finishes.

- Only a default: a name the person has typed is never replaced, and
  changing the program later does not rename an agent they have named.
- The wake phrase follows too ("hey claude", "hey codex"), decided
  2026-12-06, on one condition: wake accuracy for each of those names is
  measured first (the same clips as FINDINGS §23 and §24) and written in
  `bench/FINDINGS.md`. A name that wakes poorly keeps "hey computer" as its
  default phrase, and the plan says which.
- The mockups use Claude throughout, as a new Claude Code user would see.

## Part 1: the tour

### How it is drawn

One tour, three surfaces. The tour's position lives in one place -- a marker
file `$XDG_STATE_HOME/agentvoice/tour.json` like setup's (`{status, step,
at}`) -- and the step list lives in one place, `ui/TourSteps.js`: for each
step its id, which **surface** owns it (`bar`, `popup`, `hud`, `overlay`),
the target's `objectName`, the title and body text, and how it advances
(`next` button, `click` on the target, or `event` such as "a wake was
heard"). Each surface draws only the steps it owns, with one shared
component, `ui/TourMark.qml`:

- a scrim over the surface with a cut-out around the target, outlined in
  the theme's accent (`Commons.Color`, never a bare `Color`);
- a card beside the cut-out with a caret toward it: step title, two short
  sentences at most, "3 of 9" with dots, and Back, Next, End tour;
- the target itself stays live inside the cut-out, so a step that says
  "click it" can be done for real.

Why per-surface rather than one full-screen layer: the bar, the popup, the
HUD and the overlay are four separate layer-shell windows on whichever
monitor the bar is on. A tour layer on top of them would have to know their
geometry across monitors; each surface already knows its own.

### The stops

| # | Surface | Target | Says | Advances on |
|---|---|---|---|---|
| 1 | overlay | -- (centred card) | Welcome: what Agent Voice is in one line; how long the tour is | Start |
| 2 | bar | the bar icon | "This is Agent Voice. Its colour says what it is doing: dim is off, white is listening for the wake phrase, accent is hearing you. Click it." | click on the icon |
| 3 | popup | service switch + Mute mic | "Mute lets go of the microphone and keeps everything warm. The switch turns the whole service off and takes a few seconds to come back." | Next |
| 4 | popup | Open mic | "Open mic listens without the wake phrase for a few minutes." | Next |
| 5 | popup | agent row + type box | "Pick who answers, or type to them when you cannot talk." | Next |
| 6 | hud | the HUD (live) | "Try it: say *hey theo, what time is it*." The card waits for a real wake; "Skip" if the room is not right | a wake event, or Skip |
| 7 | hud | HUD's Stop and More | "Stop cuts a reply off. More shows the whole exchange." | Next |
| 8 | overlay | a **practice** permission card | "When an agent wants to do something that changes things, it asks here. Doing nothing denies it." | Next |
| 9 | overlay | Agents: your agent's Identity card | "This is your agent." Name, wake phrase, and which program answers: the parts most people change first | Next |
| 10 | overlay | Agents: Permissions card | The three levels in plain words, and the project folder. The tour never sets the level | Next |
| 11 | overlay | Agents: Add an agent | "Each one has its own name, wake phrase, voice and conversation." **Add one now** adds an agent and lights its Name and Wake phrase; the tour waits on "Done naming". Next skips | Next, or Done naming |
| 12 | overlay | Agent details: the five tabs | One line each: personality, tools and skills, notes, chats; Advanced "you will rarely need" | Next |
| 13 | overlay | Listening: wake threshold | Raise it if it wakes by itself, lower it if it misses you | Next |
| 14 | overlay | Conversation: open mic length | How long open mic keeps listening | Next |
| 15 | overlay | Voice and sounds: voice and reply volume | How it sounds, and how loud | Next |
| 16 | overlay | Chats: the list | Every past conversation, and how to pick one back up | Next |
| 17 | overlay | sidebar: Communal, Crew map, Other settings lit together | Named so they are not a mystery, one line each, and explicitly left for later | Next |
| 18 | overlay | -- (centred card) | Done. A recap, where the tour lives again (About), and the offer of the guide | Finish |

Stops 9 to 17 walk the settings a page at a time, because the Agents page
holds what most people change and anyone setting up a second agent needs to
be shown how. Each stop lights one thing and says one or two sentences; the
technical pages get a single stop that names them and leaves them for later.
"End tour" is on every card, so eighteen stops is a ceiling, not a sentence.

Step 6 is the one that matters most and is optional: it is the only place a
first-time user hears the whole loop work. If the service is off, the
microphone is muted or lent, or the screen is locked, the card says which and
offers Skip instead of waiting forever.

### The practice permission card (step 8)

It is a **drawing**, not a card. It never goes through `cards.py` or
`Desk.answer`, it has no nonce, and its buttons do nothing but advance the
tour. It is labelled "Practice" in its title bar and its question is fixed
text written in `TourSteps.js`. The reason to be strict: a tour that taught
people to click Allow on something that looked like a real card would be
training the exact reflex the permission system exists to interrupt. So the
practice card's copy is about *reading* the card ("check the command before
allowing it"), and its highlighted button is Deny. A real card arriving
during the tour pauses the tour and draws on top, as always.

### Keyboard and screen readers (M29 rules)

Every tour card takes focus when it appears: Enter or Right is Next, Left is
Back, Esc ends. Each card is a `ui/Card` with `Accessible.name` set to the
step title and `Accessible.description` to its body, and buttons are
`ui/ActionButton`. A "click the icon" step also accepts Enter, so it never
needs a pointer. `tests/test_keyboard.py` gets the new controls;
`preview.sh keys` walks the tour.

## Part 2: the guide

### What it is

A voice conversation with Omarchy's default agent, wearing a guide's
instructions, with open mic on for the length of the tour, and one new tool:
**point at something**. It should feel like someone standing beside you
walking you through it, whom you can ask anything. The person can interrupt
at any time -- "wait, what's a crew map?", "how do I make it quieter?", "why
did it ignore me just then?" -- and it answers out loud and by lighting the
real control, then picks up where it left off.

### It covers everything the tour does (decided 2026-12-06)

The guide's route **is** the tour's: the same eighteen stops from
`ui/TourSteps.js`, in the same order, handed to it in its instructions and
through `targets()`, so the two cannot drift apart. What changes is the
manner, not the ground:

- each stop is said rather than shown on a card, with the same target lit;
- a question at any stop is answered, then the guide says where it was and
  carries on; "skip that" or "move on" goes to the next stop;
- the live wake step (stop 6) is the same real wake, talked through, with
  "skip" always heard;
- the permission card stop is the same practice drawing, never a real card;
- Add an agent (stop 11): the guide lights the button and the person clicks
  it; the guide can then offer a name and a wake phrase for the new agent on
  an offer card, since those are preference keys;
- it tracks which stops it has covered (`covered(stop)`, reported to the
  overlay), and before it finishes it mentions any it skipped, so ending
  early is the person's choice rather than the guide forgetting. The summary
  card (A5) lists every stop, ticked or not.

A test holds the coverage: every stop in `TourSteps.js` appears in the
guide's route, and a stop added to the tour without one fails.

### Which agent, and what it runs as

- **Program:** whatever the main agent follows (`mainProgram`, empty means
  `omarchy default agent`). If that program has no sign-in or is not
  installed, the guide is not offered and the Done page says why, with the
  tour still there. An endpoint backend (no tools on this machine) can talk
  but cannot point; it is offered as "talk only".
- **Identity:** a separate, temporary agent named **Guide**, not the
  person's main agent. It has its own chat, saved like any other chat
  under the Guide's name (open question 2, answered), so a tour does not
  land in the main agent's history or memory but can be read back later.
- **Level:** Read-only, whatever the main agent's level is. No desktop
  tools, no browser, no crew, no notes. Skills: only the Agent Voice skill
  and the Omarchy skill, which already exist for exactly this ("explain
  only" is their standing rule).
- **Instructions:** `daemon/templates/guide.md`: who you are, the route, keep
  answers to two or three spoken sentences, point before you explain, never
  tell the person to run a command that changes a setting -- tell them
  where to click. Built from the same sources as the skill, so it cannot
  describe a setting that no longer exists.

### The point-at tool

A new MCP server, `daemon/tour_mcp.py`, handed only to the Guide, through
`tooldetect.delivery` like every other tool, with three tools:

- `show(target, note)` -- light `target` and put `note` beside it. Opens the
  overlay on the right page, scrolls the target into view, or opens the
  popup for popup targets.
- `targets()` -- the catalogue: every target id, the surface and page it is
  on, and its label. Generated from the QML (`objectName`s, like
  `SettingsIndex.js` is), so it cannot drift.
- `clear()` -- take the light away.
- `offer(key, value, why)` -- put a "Set it for me" card beside the lit
  control: the setting's own label, its current value, the proposed one
  and the guide's one-line reason. Nothing changes until the person clicks
  **Apply** on that card; the overlay then writes it with the same
  `s.put` the real control uses. Dismiss, Esc, a lock or a permission
  card arriving all drop the offer unapplied.

What keeps it harmless, and the test that holds each:

- **It offers, it never acts.** No tool clicks, writes a setting or answers
  anything. A change happens only from the person's click on the real
  control or on Apply in an offer card, and the Apply runs in the overlay,
  not in the server. (`test_tour_mcp.py`: the server has no writing path.)
- **Only preference settings can be offered.** `offer` takes keys from an
  allowlist, `GUIDE_OFFERABLE` (voice, volume, speed, wake phrase, open mic
  length, HUD placement and the like), and refuses everything else. Never
  offerable, with a test that fails if one is added: permission levels,
  tool, skill and MCP switches, crew links and quarantine, launch extras,
  project folders, and anything in `NEVER_SILENT`. Those are what an agent
  would need to promote itself, so the guide can light them and explain
  them but the person sets them by hand.
- **The value is checked twice**: by the server against the setting's
  schema in `manifest.json`, and again by the overlay before it writes.
- **One offer at a time**, and the card shows old and new values in plain
  text, so the person can see exactly what Apply will do.
- **Targets from the catalogue only.** An unknown id is refused, not
  guessed. Nothing inside the permission card is in the catalogue, and a
  test fails if one is added: a guide that could light "Allow" would be a
  way for any model to steer a person's click.
- **A real card wins.** While a permission card is up, `show` is refused
  and any light is cleared; the guide's HUD line says "waiting while you
  answer that".
- **The note is plain text**, `Text.PlainText`, capped at 160 characters,
  through `speech_text.safe_for_terminal`; it is drawn in a card that is
  visibly the Guide's (its name and icon), never styled as a system message.
- **Locked means gone.** A lock clears every light and ends the guide, as
  it stops every turn.
- **Rate limit**: at most one `show` a second; the rest are refused, so a
  looping model cannot strobe the screen.

### Open mic, and how it ends

Starting the guide turns open mic on for the Guide only, for as long as the
guide runs, with the same indicator the popup already shows, and a HUD line
"Guide · listening -- just talk". It ends when:

- the person says "that's all", "end the tour" or "stop the guide";
- they click End on the guide's bar or press Esc in the overlay;
- three minutes pass with nothing said (the guide says it is stopping);
- the screen locks, the service stops, or the microphone is muted.

At the end the open mic returns to what it was before, the Guide's
temporary folder is deleted, and the summary card (mockup A5) lists what was
covered. The chat itself is saved like any other; the summary card's
"Keep this chat" becomes "Open this chat".

### Before it starts: the consent card

The guide spends the person's subscription. So the first card says, in
plain words: which program and account it uses, that it is listening the
whole time without a wake phrase, that it can point but not change, and
roughly what it costs ("a few minutes of Claude Code, about like a short
chat"). Start and Not now. Mockup A1.

## Mockups

Base tour:

- **B1** setup's Done page with the three "What next" choices
- **B2** stop 2: the bar icon lit, coach card below it
- **B3** stop 3: the popup, Mute and the service switch lit together
- **B4** stop 6: "Try it", the HUD lit, the card waiting for a wake
- **B5** stop 8: the practice permission card
- **B6** stop 9: the Agents page, your agent's Identity lit
- **B7** stop 10: the Permissions card lit
- **B8** stop 11: Add an agent lit, with "Add one now"
- **B9** stop 11 continued: the new agent open, its name and phrase lit
- **B10** stop 12: Agent details, the five tabs lit
- **B11** stops 13 to 16, Listening shown: one control lit per everyday page
- **B12** stop 17: Communal, Crew map and Other settings lit together, left
  for later
- **B13** stop 18: finished, with the recap and the guide offered

Guide:

- **A1** the consent card
- **A2** the guide pointing at Open mic on the Conversation page, its note
  beside it, the HUD showing it listening
- **A3** a question asked mid-tour ("how do I make it quieter?") and the
  answer: the Voice page, volume lit
- **A4** a real permission card arriving: the guide steps back
- **A5** the summary card at the end
- **A6** an offer: the guide asks a preference and proposes a change on a
  card; only Apply makes it
- **A7** where offers stop: the permission level lit and explained, not
  offered

## Milestones

Each ends with `./bin/agentvoice-check` green and screenshots from
`preview.sh`.

- **W1 Tour engine.** `ui/TourSteps.js`, `ui/TourMark.qml`, the marker,
  tour steps on the overlay only (1 and 8 to 18), including Add one now, entry points on Done and
  About. Tests: marker parsing, every step's target exists as an
  `objectName`, keyboard.
- **W2 Bar, popup and HUD steps** (2 to 7), including the live wake step.
  Tests: each surface draws only its own steps; the wake step's skip
  reasons.
- **W3 Voice command** "show me around"; the Overview reminder; the main
  agent named after its program, and its wake phrase where measured.
- **W4 Point-at server.** `tour_mcp.py`, the target catalogue generator,
  every refusal above with a test, delivery through `tooldetect`, and
  `offer` with the `GUIDE_OFFERABLE` allowlist and its never-offerable test.
- **W5 The Guide.** The tour's eighteen stops as its route, with the
  coverage test; temporary agent, instructions template, open mic for
  the guide only, ending rules, the consent, offer and summary cards. One real
  recorded guide turn per backend that offers it, in
  `tests/fixtures/guide/`, before that backend is offered (the standing
  rule: a backend earns its place with one real turn).
- **W6 Polish.** Light theme, a 1280x720 screen, a screen reader pass,
  README section, CHANGELOG.

The tour (W1 to W3) is useful alone and ships first; the guide builds on its
step list and marks.

## Questions for the person (answered)

1. ~~Names: "tour" and "guide", or something else ("Show me around" /
   "Talk me through it" are the button labels either way)?~~
   **Answered 2026-12-06: "tour" and "guide".**
2. ~~Should the Guide's chat be thrown away by default (proposed), or saved
   like any chat?~~
   **Answered 2026-12-06: saved like any other chat.**
3. ~~Should the guide ever offer a "Set it for me" button beside a light --
   the person still clicks, but on the guide's card rather than the real
   control? Proposed: no in W5, revisit later. It is the one place the
   guide would come near changing something.~~
   **Answered 2026-12-06: yes.** The guide asks about the person's
   preferences as it goes and offers changes on a card; Apply is the
   person's click. Limited to `GUIDE_OFFERABLE` (see the point-at tool).
4. ~~Offer the tour automatically after setup's Done, or only show the
   choices there and let the person pick (proposed)?~~
   **Answered 2026-12-06: only show the choices; nothing starts on its own.**

5. ~~Is the live "say the wake phrase" step (B4) worth the risk of a noisy
   room making the first impression a failure? Proposed yes, with Skip
   always visible and a "didn't hear it? that's fine" fallback after 20
   seconds.~~
   **Answered 2026-12-06: yes, keep the live step. Skip must be visible
   the whole time, from the first moment, not only after the 20 seconds.**
