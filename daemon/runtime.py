"""Config, state publishing, and speech for the agentvoice daemon.

Three small concerns that the wake loop should not have to know about:

  Config      resolves a knob from shell.json (where the bar widget writes it),
              falling back to the local TOML, then to a built-in default.
  StateFile   publishes what the daemon is doing, for the bar to read.
  Speaker     turns text into audio with Piper.
"""
from __future__ import annotations

import contextlib
import json
import os
import re
import threading
import time
import tomllib
from pathlib import Path

from paths import (RUNTIME_DIR, SHELL_JSON, VOICE_ID, config_toml, is_supertonic,
                   piper_voices, voice_id, voice_stem)
from speech_text import command_mode

PLUGIN_ID = "duaneoca.agentvoice"

# Mirrors manifest.json's barWidget.defaults. Duplicated deliberately: the
# daemon has to run with no plugin installed and no config file present.
#: What a model name may look like: "sonnet", "claude-opus-5-5",
#: "gpt-5.1-codex", "anthropic/claude[1m]". No leading dash, so it can never be
#: read as a flag, and no whitespace, so it is always exactly one argument.
_MODEL_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/@\[\]-]{0,127}")

#: Every effort level any backend here accepts. A closed list rather than a
#: pattern, because the value becomes an argv element after `--effort`.
EFFORT_LEVELS = ("low", "medium", "high", "xhigh", "max")

#: A name for an extra agent, which is also the word that wakes it: one to
#: three plain lowercase words. Letters only, because it goes into a Vosk
#: grammar and is matched against what Whisper writes.
_AGENT_NAME = re.compile(r"[a-z]+( [a-z]+){0,2}")
#: An agent's stable id: what grants, the Agents panel, saved chats and the
#: permission hook know it by, so renaming it or changing its wake phrase
#: breaks none of them. Plain, because it travels in argv and file names.
_AGENT_ID = re.compile(r"[a-z0-9][a-z0-9-]{0,47}")
#: The longest display name kept. Any text, but it is drawn on one line.
LABEL_MAX = 40

#: The program behind an agent, as Omarchy spells it. Checked against the
#: adapters that exist when the agent is built; this only keeps the value a
#: plain word.
_PROGRAM = re.compile(r"[a-z][a-z0-9-]{0,31}")

#: A Piper voice as the settings spell it: "lessac-medium", "en_GB-alan-medium".
_VOICE = VOICE_ID

#: How many extra agents are listened for. Every name is one more word the
#: grammar can match, and one more process and voice held in memory.
MAX_AGENTS = 8

#: How fast a voice speaks, as a percent of its natural pace. Piper slows by
#: stretching each phoneme (length_scale), so the bounds are where it still
#: sounds like speech rather than a tape at the wrong speed.
SPEED_MIN, SPEED_MAX = 50, 200

#: The per-agent tool switches (merged plan, Phase 13, section 3.4), each
#: named by its own key and following the global setting it overrides.
TOOL_GLOBALS = {"desktop": "desktopTools", "browser": "browserTools",
                "omarchySkill": "omarchySkill", "agentvoiceSkill": "agentvoiceSkill"}
#: What each switch may say. Anything else, a missing key or a map that is
#: not a map reads as "inherit": the global setting decides, as it did
#: before the switches existed.
TOOL_CHOICES = ("inherit", "on", "off")


#: Whether an agent may write notes (merged plan, Phase 14, section 3.4).
NOTES_CHOICES = ("allow", "deny")


def notes_choice(holder: dict, key: str) -> str:
    """`notesWrite` as written: a missing key is "allow" (every agent may
    write communal notes unless it is explicitly denied: the user's decision
    2), and a value that is there but is neither word is "deny" -- somebody
    meant to say something, and a guard that cannot read its setting closes."""
    if not isinstance(holder, dict) or key not in holder:
        return "allow"
    value = holder.get(key)
    return value if value in NOTES_CHOICES else "deny"


#: What an agent may start with other agents (merged plan, Phase 16,
#: section 3.4): nothing, asking you first, announcing it out loud with a
#: moment to say stop, or quietly (still shown, logged and in the chat).
COLLAB_CHOICES = ("off", "ask", "announce", "allow")


def collab_choice(holder: dict, key: str) -> str:
    """`collaboration` as written: a missing key is "announce" (the user's
    decision, Phase 8, question 1), and a value that is there but is none of
    the four is "ask" -- somebody meant to say something, and the setting
    that cannot be read asks rather than acts quietly."""
    if not isinstance(holder, dict) or key not in holder:
        return "announce"
    value = holder.get(key)
    return value if value in COLLAB_CHOICES else "ask"


#: Which saved chats an agent's chat tools may search and read (master plan,
#: M20): none, its own and the ones shared with it (the replay rule), or
#: every saved chat.
CHAT_SEARCH_CHOICES = ("off", "own", "all")


def chat_search_choice(holder: dict, key: str) -> str:
    """`chatSearch` as written: a missing key is "own" (question 6's
    default: an agent's own chats and the ones shared with it), and a value
    that is there but is none of the three is "off" -- somebody meant to say
    something, and a setting that cannot be read shows an agent no chat."""
    if not isinstance(holder, dict) or key not in holder:
        return "own"
    value = holder.get(key)
    return value if value in CHAT_SEARCH_CHOICES else "off"


def speak_when_done_choice(holder: dict, key: str) -> bool:
    """`speakWhenDone` as written (master plan M27): a missing key is on
    (question 8's default), and a value that is there but is not a bool is
    off -- an announcement nobody can be sure was wanted stays quiet."""
    if not isinstance(holder, dict) or key not in holder:
        return True
    return holder.get(key) is True


def accepts_choice(holder: dict, key: str) -> bool:
    """`acceptsWork` as written: only an explicit false is off, as
    `enabled` is, so entries written before the setting existed accept."""
    return not (isinstance(holder, dict) and holder.get(key) is False)


def tool_choices(raw) -> dict[str, str]:
    """A tools map as written, cleaned: every switch present, each one of
    TOOL_CHOICES."""
    raw = raw if isinstance(raw, dict) else {}
    return {k: (raw.get(k) if raw.get(k) in TOOL_CHOICES else "inherit")
            for k in TOOL_GLOBALS}


#: A detected tool's switch (phase M10), kept in the same tools maps as the
#: three built-in switches: the key is the tool id, the value "off" or
#: "on:<fingerprint>" -- the definition it approved. A missing key inherits
#: (sharedTools, then off).
DETECTED_KEY = re.compile(r"(?:mcp:[A-Za-z0-9][A-Za-z0-9._:@+-]{0,95}|cli:[a-z0-9][a-z0-9._+-]{0,31})")
APPROVAL = re.compile(r"on:[0-9a-f]{32}")
#: More than anyone switches by hand; a map past it is read only so far.
MAX_DETECTED = 256


def detected_choices(raw) -> dict[str, str] | None:
    """The detected-tool switches in a tools map, cleaned: each key a tool
    id, each value "off" or "on:<fingerprint>". A value that is there but is
    neither reads as "off" -- somebody meant to say something, and a switch
    that cannot be read keeps the tool away. Keys that are no tool id (the
    built-in switches among them) are left out.

    None when the map holds more switches than anyone sets by hand: read
    only so far, an "off" past the cut would be lost and a switch for every
    agent would turn the tool on (Codex review of M10), so the whole map is
    unreadable and its owner gets nothing."""
    out: dict[str, str] = {}
    if not isinstance(raw, dict):
        return out
    for key, value in raw.items():
        if isinstance(key, str) and DETECTED_KEY.fullmatch(key):
            if len(out) >= MAX_DETECTED:
                return None
            out[key] = value if isinstance(value, str) and APPROVAL.fullmatch(value) else "off"
    return out


#: A skill an agent is switched off from (phase M11): its name as the CLI
#: knows it -- a folder name, or a plugin's `plugin:name`. One name is one
#: switch: everything of that name the agent would get, its own copy, the
#: communal one and the one its CLI finds by itself, is off together.
SKILL_REF = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}(?::[A-Za-z0-9][A-Za-z0-9._-]{0,63})?")
#: More than anyone switches off by hand; a longer list is unreadable.
MAX_SKILLS_OFF = 256


def skills_off_choice(raw) -> list[str] | None:
    """`skillsOff` / `mainSkillsOff` as written, cleaned: the names of the
    skills switched off for one agent. A missing key or null is none (every
    skill it would get, it gets: today's behaviour). Anything else that is
    not a list of skill names -- a string, a map, one entry that is not a
    name, more than MAX_SKILLS_OFF -- is None: unreadable. Somebody meant to
    switch something off and nobody can tell what, so the caller gives that
    agent no communal skill and none its CLI finds by itself (master plan,
    M11: "every communal skill off for that agent")."""
    if raw is None:
        return []
    if not isinstance(raw, list) or len(raw) > MAX_SKILLS_OFF:
        return None
    out: list[str] = []
    for name in raw:
        if not isinstance(name, str) or not SKILL_REF.fullmatch(name):
            return None
        if name not in out:
            out.append(name)
    return out


#: The ids `communalOff` may hold (phase M15): "main" or an agent's folder
#: id, the shape crew_links.valid_id checks. More than anyone opts out by
#: hand; a longer list is unreadable.
_COMMUNAL_ID = re.compile(r"[a-z0-9][a-z0-9-]{0,47}")
MAX_COMMUNAL_OFF = 64


def communal_off_choice(raw) -> frozenset[str] | None:
    """`communalOff` as written (phase M15): the agents that take nothing
    from Communal -- no rules, no defaults, no communal skills. A missing key
    or null is nobody. Anything else that is not a list of agent ids is None:
    unreadable, which the caller reads as nobody opted out (master plan,
    Appendix A: the rules may carry safety text, so being told them is the
    safe side)."""
    if raw is None:
        return frozenset()
    if not isinstance(raw, list) or len(raw) > MAX_COMMUNAL_OFF:
        return None
    for a in raw:
        if not isinstance(a, str) or not _COMMUNAL_ID.fullmatch(a):
            return None
    return frozenset(raw)


#: `communalSkills` (phase M31): the skill names the person added to
#: Communal, and the ones taken out of it that every agent has. More than
#: anyone sets by hand; a longer list is unreadable.
MAX_COMMUNAL_SKILLS = 256


def communal_skills_choice(raw) -> dict | None:
    """`communalSkills` as written (phase M31): {"add": [...], "remove":
    [...]}, skill names. Communal is a grouping, not a delivery: a skill
    every agent that takes skills already has is communal by itself
    (skillscan.grouping), "add" makes one communal that is not, and
    "remove" keeps one out of that automatic rule until it is added back.
    Neither list gives or withholds a skill from anyone; an agent's own
    `skillsOff` does that. A missing key or null is neither. Anything else
    -- not a map, another key, an entry that is not a name, a name in both
    lists, more than MAX_COMMUNAL_SKILLS in one -- is None: unreadable,
    which the caller reads as the automatic rule alone, and the page then
    writes nothing over it."""
    if raw is None:
        return {"add": [], "remove": []}
    if not isinstance(raw, dict) or not set(raw) <= {"add", "remove"}:
        return None
    out: dict[str, list[str]] = {}
    for key in ("add", "remove"):
        names = raw.get(key)
        if names is None:
            names = []
        if not isinstance(names, list) or len(names) > MAX_COMMUNAL_SKILLS:
            return None
        got: list[str] = []
        for name in names:
            if not isinstance(name, str) or not SKILL_REF.fullmatch(name):
                return None
            if name not in got:
                got.append(name)
        out[key] = got
    if set(out["add"]) & set(out["remove"]):
        return None
    return out


#: The hung-turn limit (phase M17): seconds of complete silence from an
#: agent's program before its turn is stopped. The bounds of the control.
IDLE_TIMEOUT_MIN, IDLE_TIMEOUT_MAX, IDLE_TIMEOUT_DEFAULT = 30, 600, 90


def idle_timeout_choice(raw) -> int:
    """`idleTimeoutS` as written: a whole number of seconds, held inside the
    bounds; anything that is not a number reads as the default, 90 -- what
    every adapter used before the setting existed."""
    if isinstance(raw, bool) or not isinstance(raw, (int, float)):
        return IDLE_TIMEOUT_DEFAULT
    try:
        value = int(raw)
    except (ValueError, OverflowError):
        return IDLE_TIMEOUT_DEFAULT
    return max(IDLE_TIMEOUT_MIN, min(IDLE_TIMEOUT_MAX, value))


#: The working limit (multi-agent M10): seconds of silence allowed while
#: something the agent's turn started is still in flight. The bounds of the
#: control. The adapter applies max(idle, work), so a smaller value here
#: never shortens the hung-turn limit.
WORK_TIMEOUT_MIN, WORK_TIMEOUT_MAX, WORK_TIMEOUT_DEFAULT = 120, 3600, 900


def work_timeout_choice(raw) -> int:
    """`workTimeoutS` as written: a whole number of seconds, held inside the
    bounds; anything that is not a number reads as the default, 900."""
    if isinstance(raw, bool) or not isinstance(raw, (int, float)):
        return WORK_TIMEOUT_DEFAULT
    try:
        value = int(raw)
    except (ValueError, OverflowError):
        return WORK_TIMEOUT_DEFAULT
    return max(WORK_TIMEOUT_MIN, min(WORK_TIMEOUT_MAX, value))


def resume_choice(raw) -> bool:
    """`resume` as written: only an explicit false is off (a string "false"
    from a hand edit too), so an entry from before M17, or an odd value,
    keeps resuming as it always did."""
    if raw is False:
        return False
    if isinstance(raw, str) and raw.strip().lower() in ("false", "0", "no", "off"):
        return False
    return True


def speed_pct(value, fallback: int = 100) -> int:
    """A speaking speed as a whole percent inside the bounds, or `fallback`.

    Read from a hand-editable file, so anything that is not a number reads as
    unset rather than raising inside the run loop."""
    if isinstance(value, bool):
        return fallback
    try:
        n = int(round(float(value)))
    except (TypeError, ValueError, OverflowError):
        # OverflowError: "inf", or Infinity, which Python's JSON reader
        # accepts. A switched off entry is cleaned too since Phase 10, so
        # this is read on start, where a raise stops the daemon.
        return fallback
    if n <= 0:
        return fallback
    return max(SPEED_MIN, min(SPEED_MAX, n))


#: Custom instructions are added to the agent's system prompt on every turn,
#: so a pasted essay costs tokens on every question. Long enough for a
#: paragraph of preferences; past that it is a document, not an instruction.
INSTRUCTIONS_MAX = 2000

_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")


#: Ids no agent in voiceAgents may have. "guide" is the Guide's: the daemon
#: hands the point-at tools, and the hook its read-only rule, to that id
#: alone (walkthrough plan W5), so a configured agent must never wear it.
RESERVED_IDS = ("main", "guide")


def agent_id_for(name: str) -> str:
    """The id an agent saved before ids existed gets: its wake phrase, as the
    Agents panel already spelled it. So nothing it owned -- a panel record, a
    grant, a running process's hook -- changes name on the upgrade. "main"
    is the main agent's, so an extra agent called that is "agent-main"; "guide"
    is the Guide's (walkthrough plan W5), so one called that is "agent-guide"."""
    s = re.sub(r"[^a-z0-9]+", "-", (name or "").lower()).strip("-")[:48].strip("-")
    return "agent-" + s if s in RESERVED_IDS else s


def display_name(value, fallback: str) -> str:
    """A display name as shown: any text, one line, at most LABEL_MAX
    characters, control characters dropped. Empty falls back to the wake
    phrase with each word capitalised ("hey jarvis" -> "Hey Jarvis")."""
    text = " ".join((value if isinstance(value, str) else "").split())
    text = "".join(c for c in text if c.isprintable())[:LABEL_MAX].strip()
    return text or " ".join(w[:1].upper() + w[1:] for w in (fallback or "").split())


def instructions_text(value) -> str:
    """Standing instructions for an agent: plain text, trimmed, bounded.

    Read from a hand-editable file and handed to an agent CLI, so anything
    that is not a string reads as none, and control characters other than a
    newline are dropped rather than passed on."""
    if not isinstance(value, str):
        return ""
    text = _CONTROL.sub("", value.replace("\r\n", "\n").replace("\t", " ")).strip()
    return text[:INSTRUCTIONS_MAX].rstrip()

#: wakeAlsoSounds: a key is one plain word; an alternative is one to three
#: plain words, or up to twelve ARPAbet phones in capitals.
_ALSO_WORD = re.compile(r"[a-z]{1,32}")
_ALSO_WORDS = re.compile(r"[a-z]{1,32}( [a-z]{1,32}){0,2}")
_ALSO_PHONES = re.compile(r"[A-Z]{1,3}[0-2]?( [A-Z]{1,3}[0-2]?){0,11}")

DEFAULTS = {
    "engine": "vosk",
    "phrase": "hey computer",
    "owwModel": "hey_jarvis",
    "owwThresholdPct": 90,
    # sherpa-onnx keywords_threshold, as a percent like the others. 25 is the
    # library's default and held up in FINDINGS §23; 50 lost half the wakes.
    "sherpaThresholdPct": 15,
    # Vosk + Whisper re-check short bursts sherpa-onnx let pass; crosscheck.py.
    "wakeCrossCheck": True,
    # Master plan M22: a spotter hit wakes only when the second check names
    # the same agent. Off is the old behaviour (either stage can wake).
    "wakeBothAgree": False,
    # The Advanced wake settings: everything tuned by hand to get "theo"
    # waking, each one a setting now. See Config.wake_tuning().
    "shortNameBoostPct": 150,
    "crossCheckMinMs": 300,
    "crossCheckMaxMs": 2600,
    # word -> other ways it is said, for sherpa-onnx: a word from its
    # lexicon, or phones written out ("TH IY1 AH0"). Was ALT_PHONES.
    "wakeAlsoSounds": {"theo": ["TH IY1 AH0"]},
    # Which engines vote in the second check; crosscheck.MODES.
    "crossCheckEngines": "both",
    # Words allowed after the name ("Theo, you there?"). Was 3, fixed.
    "crossCheckTrailingWords": 3,
    # Whisper is prompted with the agents' names (FINDINGS §24).
    "crossCheckWhisperHint": True,
    # sherpa-onnx also listens for "full stop" in every frame, so it stops
    # everything at once, with no wake word and no Whisper.
    "fullStopAnytime": True,
    "leadInMs": 5000,
    "trailingSilenceMs": 1200,
    "quickEndMs": 800,
    "minUtteranceMs": 400,
    "maxUtteranceMs": 30000,
    "micThresholdDb": -38,
    # Follow the room: the gate becomes the noise floor plus gateMarginDb.
    # Off until it has been live-tested; see noise_floor.py.
    "adaptiveGate": False,
    "gateMarginDb": 10,
    # Master plan M23: how fast the room's floor may move, in tenths of a dB
    # per second (the bar schema has no float type). 5 and 30 are the rates
    # noise_floor.py always had. See Config.gate_rates().
    "gateRiseTenths": 5,
    "gateFallTenths": 30,
    "echoTailMs": 350,
    "refractoryMs": 2000,
    # The float is what the code reads; the percent is what the bar schema
    # exposes, because that schema has no float type. __getitem__ converts.
    "wakeConfidence": 0.70,
    "wakeConfidencePct": 70,
    "model": "tiny.en",
    "speakReplies": True,
    "chimes": True,
    "keepHistory": True,
    # Saved chats (chats.py): off, because the conversation was memory-only
    # by design and writing it to disk is the user's choice to make.
    "saveChats": False,
    "chatRetention": "forever",
    # Phase M19: a saved chat's name and one-line summary, written by the
    # chat's own agent once it has gone quiet (chat_names.py). "off" or
    # "owner"; unreadable is off (chat_summaries()).
    "chatSummaries": "owner",
    "livePartials": "auto",
    "bargeIn": False,
    "bargeOnHeadset": True,
    # Every declared setting needs a default here: the check script requires
    # one, `omarchy bar set` needs something to compare against, and the
    # daemon has to run with no plugin installed and no config file at all.
    "useVerifier": True,
    "hud": True,
    "hudLingerMs": 2000,
    # phase M3: drawn by the screen alone; the daemon publishes the kept
    # reply either way (readout.py). No TOML alias: without Omarchy there is
    # no screen to draw them, and a fallback-config key nothing reads would
    # be a setting that does nothing.
    "hudSize": "locked",
    "hudKeepReply": True,
    "hudPosition": "top",
    "hudTextSize": "medium",
    "hudLayout": "cards",  # multi-agent M2; screen-only like the four above
    "bargeFactor": 150,
    "permissions": {},
    "agentModels": {},
    "agentEfforts": {},
    # Agents beyond the main one, each woken by its own name. See
    # Config.agents(): every field is checked there, because a name becomes
    # part of a grammar and a model or effort becomes an argument.
    "voiceAgents": [],
    "projectDir": "",
    "endpointUrl": "",
    "endpointModel": "",
    "endpointIsAgent": False,
    # 0 is the adapter's own default (120s, 300s for an agent).
    "endpointTimeoutS": 0,
    "endpointHistoryTurns": 8,
    # Plan 12a and 12b. Desktop tools are opt-in: they reach outside the
    # project, and at "trusted" they act without asking.
    "desktopTools": False,
    # Plan 12d: Claude in Chrome for Claude Code agents. Opt-in: it is the
    # person's own signed-in browser.
    "browserTools": False,
    "omarchySkill": True,
    # Phase M14: the skill that tells agents how Agent Voice itself works
    # (agentvoice_skill.py). On: it explains, it starts nothing. An agent's
    # own switch beats it. An unreadable value reads as off (get_bool).
    "agentvoiceSkill": True,
    # The main agent's own tool switches (merged plan, Phase 13): a map of
    # desktop / browser / omarchySkill to inherit, on or off. Extra agents
    # keep theirs in their entry, as `tools`.
    "mainTools": {},
    # Phase M10: the tools found on this machine (MCP servers in the CLIs'
    # own settings, and CLIs on PATH) that every agent gets, by tool id
    # ("mcp:<server>", "cli:<name>") to "on:<fingerprint>" or "off". Empty is
    # everything found off: a tool is off until somebody switches it on, and
    # a switch approves one definition (tooldetect.fingerprint). An agent's
    # own entry in its tools map beats this. Written on Communal → Tools.
    "sharedTools": {},
    # Phase M11: the skills switched off for the main agent, by name (the
    # folder's, or a plugin's `plugin:name`): its own, the communal ones and
    # the ones its CLI finds by itself (~/.claude/skills, ~/.codex/skills).
    # Empty is every skill it would get, as before M11. Extra agents keep
    # theirs in their entry, as `skillsOff`. Written on Agent details →
    # Tools & skills, through setAgentSkill.
    "mainSkillsOff": [],
    # Whether the main agent may write notes (merged plan, Phase 14): allow
    # or deny. Extra agents keep theirs in their entry, as `notesWrite`.
    "mainNotesWrite": "allow",
    # What the main agent may start with other agents (merged plan, Phase
    # 16): off, ask, announce or allow; and whether other agents may give it
    # work. Extra agents keep theirs in their entry, as `collaboration` and
    # `acceptsWork`.
    "mainCollaboration": "announce",
    "mainAcceptsWork": True,
    # Phase M20: which saved chats the main agent's chat tools (chats_search,
    # chats_read) may find and open: off, own (the chats it owns and the ones
    # shared with it) or all (every saved chat; the page asks first). A
    # quarantined agent has none whatever this says. Extra agents keep theirs
    # in their entry, as `chatSearch`.
    "mainChatSearch": "own",
    # Phase M8: who may do what to whom (crew_links.py), and who is held
    # apart. Empty is nobody linked: no agent can reach another until the
    # person links them on the Crew map. Lists Omarchy cannot draw a control
    # for, so defaults-only in the manifest, like voiceAgents. No TOML
    # alias: the fallback config has no page to link agents from.
    "crewLinks": [],
    "crewQuarantine": [],
    # Phase M17: how the main agent is launched (Agent details → Advanced).
    # Whether its conversation is carried from turn to turn (only an
    # explicit false is off: unreadable resumes, as before M17); the
    # seconds of silence before a turn is presumed hung (30 to 600; the
    # adapters' 90 before M17); and extra flags for its program, checked
    # at launch by launch_extras (a list, so defaults-only in the manifest;
    # unreadable passes nothing). Extra agents keep theirs in their entry,
    # as `resume`, `idleTimeoutS` and `extraArgs`. No TOML alias: the
    # fallback config has no page to set them from.
    "mainResume": True,
    "mainIdleTimeoutS": 90,
    # Multi-agent M10: the silence allowed while something its turn started
    # is in flight (120 to 3600); the longer of this and the one above
    # applies then. `workTimeoutS` in an extra agent's entry.
    "mainWorkTimeoutS": 900,
    "mainExtraArgs": [],
    # Master plan M27: whether the main agent speaks up -- one short line and
    # a notification -- when background work it started finishes (a task it
    # gave another agent with report_back; with Claude Code, its own
    # background command or helper). Only a bool counts: anything else is
    # off. Extra agents keep theirs in their entry, as `speakWhenDone`.
    "mainSpeakWhenDone": True,
    # Phase M15: the agents that take nothing from Communal, by id ("main"
    # for the main agent): no communal rules or defaults in their prompt and
    # no communal skills. Communal notes stay reachable through the notes
    # tools, being data asked for rather than instructions. Empty is
    # everyone, as before M15; unreadable is everyone too (the rules may
    # carry safety text). A list, so defaults-only in the manifest; written
    # on Communal → Who gets it. No TOML alias: the fallback config has no
    # Communal page.
    "communalOff": [],
    # Phase M31: which skills are communal, beyond the ones every agent
    # already has (communal_skills_choice). A grouping only: no copy is
    # made and nobody is given or denied a skill by it. A map, so
    # defaults-only in the manifest; written on Communal → Skills. No TOML
    # alias: the fallback config has no Communal page.
    "communalSkills": {},
    "conversationMode": True,
    "yieldToRecorders": True,
    "logSpeech": False,
    # Master plan M21: per-day counts and timings for the Overview
    # (stats.py), numbers only. Anything but a plain true reads as off,
    # and so do settings that cannot be read (Config.keep_stats).
    "keepStats": True,
    "followUpMs": 7000,
    "narration": "off",
    "narrationSilenceS": 7,
    "openMicIdleMin": 10,
    "openMicAddressedOnly": True,
    "openMicAuto": False,
    # Phase M4: commands said inside a longer sentence. "alone" is the
    # behaviour before it; anything unreadable reads as that
    # (Config.commands_in_sentences).
    "commandsInSentences": "edges",
    "voice": "lessac-medium",
    "voiceSpeed": 100,
    # Retired (merged plan, Phase 10): the main agent's instructions live in
    # agents/main/instructions.md, and no page writes this any more, so it is
    # gone from manifest.json. Kept here for one release as the legacy read:
    # migration copies it into the file, and agentfs.instructions_for falls
    # back to it only while that file is missing.
    "agentInstructions": "",
    "agentsPanel": True,
    # The main agent's display name: shown in the readout, the popup, saved
    # chats and the Agents panel. Empty is its wake phrase, capitalised.
    "mainName": "",
    # The program the main agent runs; empty follows `omarchy default agent`.
    "mainProgram": "",
}

# The TOML predates the plugin and uses snake_case under sections. Kept working
# so the loop still runs on a box without Omarchy's shell.
TOML_ALIASES = {
    "phrase": ("wake", "phrase"),
    "engine": ("wake", "engine"),
    "owwModel": ("wake", "oww_model"),
    "owwThresholdPct": ("wake", "oww_threshold_pct"),
    "sherpaThresholdPct": ("wake", "sherpa_threshold_pct"),
    "wakeCrossCheck": ("wake", "cross_check"),
    "wakeBothAgree": ("wake", "both_agree"),
    "shortNameBoostPct": ("wake", "short_name_boost_pct"),
    "crossCheckMinMs": ("wake", "cross_check_min_ms"),
    "crossCheckMaxMs": ("wake", "cross_check_max_ms"),
    "wakeAlsoSounds": ("wake", "also_sounds"),
    "crossCheckEngines": ("wake", "cross_check_engines"),
    "crossCheckTrailingWords": ("wake", "cross_check_trailing_words"),
    "crossCheckWhisperHint": ("wake", "cross_check_whisper_hint"),
    "fullStopAnytime": ("wake", "full_stop_anytime"),
    "leadInMs": ("timing", "lead_in_ms"),
    "trailingSilenceMs": ("timing", "trailing_silence_ms"),
    "quickEndMs": ("timing", "quick_end_ms"),
    "minUtteranceMs": ("timing", "min_utterance_ms"),
    "maxUtteranceMs": ("timing", "max_utterance_ms"),
    "model": ("stt", "model"),
    "micThresholdDb": ("audio", "mic_threshold_db"),
    "adaptiveGate": ("audio", "adaptive_gate"),
    "gateMarginDb": ("audio", "gate_margin_db"),
    "gateRiseTenths": ("audio", "gate_rise_tenths"),
    "gateFallTenths": ("audio", "gate_fall_tenths"),
    "echoTailMs": ("audio", "echo_tail_ms"),
    # No manifest entry, deliberately: a refractory window is a property of
    # how the detector behaves, not a knob worth a slider. It still needs a
    # default and an alias so the TOML path can reach it.
    "refractoryMs": ("wake", "refractory_ms"),
    # Written as a float here and as a whole percent in the schema; see
    # _from_toml, which converts.
    "wakeConfidence": ("audio", "wake_confidence"),
    "livePartials": ("stt", "live_partials"),
    "bargeIn": ("audio", "barge_in"),
    "bargeOnHeadset": ("audio", "barge_on_headset"),
    "useVerifier": ("wake", "use_verifier"),
    "hud": ("ui", "hud"),
    "hudLingerMs": ("ui", "hud_linger_ms"),
    "chimes": ("ui", "chimes"),
    "keepHistory": ("ui", "keep_history"),
    "saveChats": ("ui", "save_chats"),
    "chatRetention": ("ui", "chat_retention"),
    "chatSummaries": ("ui", "chat_summaries"),
    "bargeFactor": ("audio", "barge_factor"),
    "permissions": ("agent", "permissions"),
    "agentModels": ("agent", "models"),
    "agentEfforts": ("agent", "efforts"),
    "voiceAgents": ("agent", "voice_agents"),
    "projectDir": ("agent", "project_dir"),
    "endpointUrl": ("agent", "endpoint_url"),
    "endpointModel": ("agent", "endpoint_model"),
    "endpointIsAgent": ("agent", "endpoint_is_agent"),
    "endpointTimeoutS": ("agent", "endpoint_timeout_s"),
    "endpointHistoryTurns": ("agent", "endpoint_history_turns"),
    "desktopTools": ("agent", "desktop_tools"),
    "browserTools": ("agent", "browser_tools"),
    "omarchySkill": ("agent", "omarchy_skill"),
    "agentvoiceSkill": ("agent", "agentvoice_skill"),
    "mainTools": ("agent", "main_tools"),
    "mainSkillsOff": ("agent", "main_skills_off"),
    "mainNotesWrite": ("agent", "main_notes_write"),
    "mainCollaboration": ("agent", "main_collaboration"),
    "mainAcceptsWork": ("agent", "main_accepts_work"),
    "mainChatSearch": ("agent", "main_chat_search"),
    "mainSpeakWhenDone": ("agent", "main_speak_when_done"),
    "conversationMode": ("wake", "conversation_mode"),
    "yieldToRecorders": ("wake", "yield_to_recorders"),
    "logSpeech": ("ui", "log_speech"),
    "keepStats": ("ui", "keep_stats"),
    "followUpMs": ("timing", "follow_up_ms"),
    "narration": ("ui", "narration"),
    "narrationSilenceS": ("timing", "narration_silence_s"),
    "openMicIdleMin": ("wake", "open_mic_idle_min"),
    "openMicAddressedOnly": ("wake", "open_mic_addressed_only"),
    "openMicAuto": ("wake", "open_mic_auto"),
    "commandsInSentences": ("wake", "commands_in_sentences"),
    "agentsPanel": ("ui", "agents_panel"),
    "mainName": ("agent", "main_name"),
    "mainProgram": ("agent", "main_program"),
}


class Config:
    """Reloaded between utterances so knobs can be turned mid-session."""

    def __init__(self) -> None:
        self._stamps: tuple = ()
        self._values: dict = dict(DEFAULTS)
        self.source = "defaults"
        self.reload()

    @staticmethod
    def _stamp(path: Path) -> float:
        try:
            return path.stat().st_mtime
        except OSError:
            return 0.0

    def _from_shell_json(self) -> dict:
        # Whether this widget's entry was found at all, even with nothing in
        # it: settings_readable() tells "read, all defaults" from "unread".
        self._entry_found = False
        self._ambiguous = False
        self._twice = set()
        try:
            data = json.loads(SHELL_JSON.read_text(), object_pairs_hook=self._pairs)
        except Exception:
            return {}
        bar = data.get("bar") or {}
        layout = bar.get("layout") or {}
        for entries in layout.values():
            for entry in entries or []:
                if entry.get("id") == PLUGIN_ID:
                    self._entry_found = True
                    # A key given twice in this entry, anywhere inside it
                    # (voiceAgents[i].notesWrite), or in an object above it,
                    # makes it say two things: a guard reading it closes.
                    self._ambiguous = (any(id(o) in self._twice for o in (data, bar, layout))
                                       or self._has_twice(entry))
                    return {k: v for k, v in entry.items() if k != "id"}
        return {}

    def _has_twice(self, node) -> bool:
        if isinstance(node, dict):
            return id(node) in self._twice or any(self._has_twice(v) for v in node.values())
        if isinstance(node, list):
            return any(self._has_twice(v) for v in node)
        return False

    def _pairs(self, pairs):
        """json's object hook: a key given twice is remembered, so a guard
        can refuse a file that says two things (Phase 14 review: a second
        `"mainNotesWrite": "allow"` after a deny would otherwise win)."""
        out, twice = {}, False
        for k, v in pairs:
            twice |= k in out
            out[k] = v
        # Remembered by object; only this widget's entry, what is inside it
        # and what is above it count (_from_shell_json): another widget's
        # slip is not a reason to doubt these settings.
        if twice:
            self._twice.add(id(out))
        return out

    def _from_toml(self) -> dict:
        self._toml_broken = False
        try:
            raw = tomllib.loads(config_toml().read_text())
        except FileNotFoundError:
            return {}
        except Exception:
            # There but unreadable: settings_readable() says so, so a guard
            # reading a setting from it closes rather than takes the default.
            self._toml_broken = config_toml().exists()
            return {}
        out = {}
        for key, (section, name) in TOML_ALIASES.items():
            table = raw.get(section)
            # `wake = "x"` is valid TOML and no table: skipped, not a crash
            # in every Config() (Codex review of M4).
            value = table.get(name) if isinstance(table, dict) else None
            if value is not None:
                out[key] = value
        # The file writes a float and __getitem__ reads the percent, which is
        # always present from DEFAULTS -- so `wake_confidence = 0.80` in the
        # TOML used to be read, merged, and then ignored by every caller.
        # Converting it here is what makes editing the file do something.
        if "wakeConfidence" in out and "wakeConfidencePct" not in out:
            try:
                out["wakeConfidencePct"] = round(float(out["wakeConfidence"]) * 100)
            except (TypeError, ValueError, OverflowError):
                # `inf` is valid TOML and no confidence (Codex review of M4).
                pass
        return out

    def reload(self) -> bool:
        """True if anything on disk changed since the last read."""
        stamps = (self._stamp(SHELL_JSON), self._stamp(config_toml()))
        if stamps == self._stamps:
            return False
        self._stamps = stamps

        merged = dict(DEFAULTS)
        merged.update(self._from_toml())
        widget = self._from_shell_json()
        merged.update(widget)
        changed = merged != self._values
        self._values = merged
        self.source = f"shell.json[{PLUGIN_ID}]" if widget else (
            "agentvoice.toml" if config_toml().exists() else "defaults")
        return changed

    def __getitem__(self, key: str):
        # The bar schema has no float type, so confidence travels as a whole
        # percent and is converted here rather than everywhere it is read.
        if key == "wakeConfidence" and "wakeConfidencePct" in self._values:
            try:
                return float(self._values["wakeConfidencePct"]) / 100.0
            except (TypeError, ValueError):
                return float(DEFAULTS["wakeConfidence"])
        return self._values.get(key, DEFAULTS.get(key))

    #: get_int / get_bool / get_str rather than int / bool / str: the short
    #: names shadowed the builtins inside this class and read oddly at the
    #: call site (`cfg.str("voice")`).
    #:
    #: Every reader goes through one of these three, and every one of them
    #: has to survive a value of the wrong type. shell.json is hand-edited,
    #: written by `omarchy bar set`, and synced between machines, so
    #: `"leadInMs": "abc"` is a thing it can hold -- and this is read from
    #: inside the run loop, where a ValueError is the daemon stopping. The
    #: built-in default is the answer instead, because a knob that cannot be
    #: parsed has not been set.
    def get_int(self, key: str) -> int:
        try:
            return int(self[key])
        except (TypeError, ValueError):
            return self._fallback(key, int)

    def get_bool(self, key: str) -> bool:
        value = self[key]
        if isinstance(value, str):
            # JSON has a boolean; a TOML or hand edit may still say "true".
            return value.strip().lower() in ("1", "true", "yes", "on")
        try:
            return bool(value)
        except (TypeError, ValueError):
            return self._fallback(key, bool)

    def get_str(self, key: str) -> str:
        value = self[key]
        return "" if value is None else str(value)

    @staticmethod
    def _fallback(key: str, cast):
        """The shipped default for `key`, or the type's zero."""
        try:
            return cast(DEFAULTS[key])
        except (KeyError, TypeError, ValueError):
            return cast()

    def level_for(self, agent: str | None) -> str:
        """The permission level chosen for this agent, defaulting to "ask".

        Levels are per agent because trust is a judgement about one program's
        capabilities, and those differ enormously: Claude Code can be stopped
        mid-call by a hook we answer, Codex cannot be stopped at all. A single
        global level meant that trusting Claude Code silently handed the same
        trust to whatever `omarchy default agent` was switched to next.

        Anything unrecognised reads as "ask". An agent nobody has made a
        decision about has not been trusted, and the absence of a decision
        must never be read as a permissive one.
        """
        raw = self["permissions"]
        if not isinstance(raw, dict) or not agent:
            return "ask"
        value = raw.get(agent)
        return value if value in ("ask", "edits", "trusted") else "ask"

    def model_for(self, agent: str | None) -> str | None:
        """The model chosen for this agent, or None for the CLI's own default.

        Per agent for the same reason levels are: "sonnet" means something to
        Claude Code and nothing to Codex, so a name chosen for one must not be
        handed to whatever `omarchy default agent` is switched to next.

        The value becomes an argv element after `--model`, so anything that
        could be read as a flag or is not plainly a model name reads as unset.
        """
        raw = self["agentModels"]
        if not isinstance(raw, dict) or not agent:
            return None
        value = raw.get(agent)
        if not isinstance(value, str):
            return None
        value = value.strip()
        if not value or not _MODEL_NAME.fullmatch(value):
            return None
        return value

    def effort_for(self, agent: str | None) -> str | None:
        """The effort level chosen for this agent, or None for its default.

        Per agent like the model, and for the same reason. Anything outside
        EFFORT_LEVELS reads as unset: it would otherwise be an argument to a
        CLI that can run commands.
        """
        raw = self["agentEfforts"]
        if not isinstance(raw, dict) or not agent:
            return None
        value = raw.get(agent)
        return value if isinstance(value, str) and value in EFFORT_LEVELS else None

    def wake_tuning(self) -> dict:
        """The Advanced wake settings, clamped and cleaned.

        - short_boost: sherpa-onnx boost for names of three phones or fewer
          (was SHORT_BOOST, 1.5), 0.5 to 3.0;
        - burst_min_ms / burst_max_ms: how long a burst of speech may be for
          the second check to look at it (was 300 and 2600). The minimum is
          kept below the maximum, so a hand edit cannot close the window;
        - engines / trailing / whisper_hint: how the second check votes
          (crosscheck.decide), unknown modes read as "both";
        - also_sounds: {word: [alternative, ...]}. An alternative is either
          lower-case words (one to three, looked up in the lexicon) or
          upper-case phones ("TH IY1 AH0"). Anything else is dropped here,
          and a phone the model has no token for is dropped when listening
          starts. At most 16 words with 8 alternatives each.
        """
        def clamp(key, lo, hi):
            return max(lo, min(hi, self.get_int(key)))

        boost = clamp("shortNameBoostPct", 50, 300) / 100.0
        lo = clamp("crossCheckMinMs", 100, 1000)
        hi = clamp("crossCheckMaxMs", 1000, 5000)
        if lo >= hi:
            lo = min(DEFAULTS["crossCheckMinMs"], hi - 100)
        raw = self["wakeAlsoSounds"]
        also: dict[str, list[str]] = {}
        if isinstance(raw, dict):
            for word, alts in raw.items():
                if len(also) >= 16:
                    break
                word = str(word).strip().lower()
                if not _ALSO_WORD.fullmatch(word) or not isinstance(alts, list):
                    continue
                clean = []
                for alt in alts:
                    if not isinstance(alt, str):
                        continue
                    alt = " ".join(alt.split())
                    if alt and alt not in clean and (
                            _ALSO_WORDS.fullmatch(alt) or _ALSO_PHONES.fullmatch(alt)):
                        clean.append(alt)
                if clean:
                    also[word] = clean[:8]
        engines = self.get_str("crossCheckEngines")
        return {"short_boost": boost, "burst_min_ms": lo, "burst_max_ms": hi,
                "also_sounds": also,
                "engines": engines if engines in ("both", "whisper", "vosk") else "both",
                "trailing": clamp("crossCheckTrailingWords", 0, 6),
                "whisper_hint": self.get_bool("crossCheckWhisperHint")}

    def gate_rates(self) -> tuple[float, float]:
        """Master plan M23: how fast the adaptive gate's floor may rise and
        fall, in dB per second, from gateRiseTenths and gateFallTenths.

        Each is a whole number of tenths, clamped to its bounds (1-30 and
        5-100, noise_floor.RISE_BOUNDS and FALL_BOUNDS). Anything that is
        not a plain whole number -- a bool, a list, "abc", a float with a
        fraction -- and settings that cannot be read give the rates the
        gate always had (0.5 and 3.0), as Appendix A of the plan fixes it.
        Read on every apply() and handed to the running floor: a number,
        never a rebuild.
        """
        import noise_floor

        def tenths(key, bounds):
            default = DEFAULTS[key]
            if not self.settings_readable():
                return default / 10
            value = self[key]
            if isinstance(value, bool):
                return default / 10
            if isinstance(value, float) and value.is_integer():
                value = int(value)
            # ASCII digits only: str.isdigit() takes "²", which int() refuses.
            if isinstance(value, str) and re.fullmatch(r"-?[0-9]{1,6}", value.strip()):
                value = int(value.strip())
            if not isinstance(value, int):
                return default / 10
            lo, hi = round(bounds[0] * 10), round(bounds[1] * 10)
            return max(lo, min(hi, value)) / 10

        return (tenths("gateRiseTenths", noise_floor.RISE_BOUNDS),
                tenths("gateFallTenths", noise_floor.FALL_BOUNDS))

    def wake_both_agree(self) -> bool:
        """Master plan M22: whether a wake needs both stages to agree.

        True only for a plain true (or "true"/"yes"/"on"/"1" from a hand
        edit). Anything else -- a number, a list, a typo, settings that
        cannot be read -- is false, today's behaviour, as Appendix A of the
        plan fixes it. Read on every apply(), so the choice lands on the next
        frame with no rebuild.
        """
        if not self.settings_readable():
            return False
        value = self["wakeBothAgree"]
        if isinstance(value, bool):
            return value
        if isinstance(value, str):
            return value.strip().lower() in ("1", "true", "yes", "on")
        return False

    def agents(self) -> list[dict]:
        """The extra agents, each woken by its own name, cleaned up.

        Read from a list that is hand-editable and synced between machines,
        so every field is checked rather than trusted, the same way the
        per-agent maps above are:

        - a name that is not one to three plain words is dropped, along with
          its agent: it could never be heard, and it goes into a grammar;
        - a second agent with a name already taken is dropped, because one
          word cannot wake two agents;
        - a model, effort or voice that is not plainly one reads as unset, as
          it does for the main agent;
        - a permission level that is not one of the three reads as "ask".
          An agent nobody has made a decision about has not been trusted.

        An agent switched off (`"enabled": false`) is left out, so its name
        leaves the wake grammar and nothing routes to it, but its name stays
        taken: switching it back on must not find a second agent answering
        to it. Only an explicit false is off; a missing or odd value is on,
        so lists written before the switch existed don't change.

        At most MAX_AGENTS, in the order they were added.
        """
        return self._agents()[0]

    def disabled_agents(self) -> set[str]:
        """The ids of agents that are configured but switched off."""
        return self._agents()[1]

    def all_agents(self) -> list[dict]:
        """Every extra agent the settings accept, switched off ones included,
        cleaned exactly as agents() cleans them, each with `enabled`. In the
        order they were added. For the agent folders (merged plan, Phase 10):
        an agent switched off keeps its folder, and gets one on the upgrade.

        An entry agents() would drop for good -- a name that cannot be
        heard, a second claim on a name or an id, past MAX_AGENTS -- is not
        here either."""
        return self._agents()[2]

    def _agents(self) -> tuple[list[dict], set[str], list[dict]]:
        raw = self["voiceAgents"]
        if not isinstance(raw, list):
            return [], set(), []
        out: list[dict] = []
        off: set[str] = set()
        every: list[dict] = []
        seen: set[str] = set()
        seen_ids: set[str] = set()
        for entry in raw:
            if len(out) + len(off) >= MAX_AGENTS:
                break
            if not isinstance(entry, dict):
                continue
            name = " ".join(str(entry.get("name") or "").lower().split())
            if (len(name) > 32 or not _AGENT_NAME.fullmatch(name)
                    or name in seen):
                continue
            seen.add(name)
            raw_id = entry.get("id")
            agent_id = raw_id.strip() if isinstance(raw_id, str) else ""
            if not _AGENT_ID.fullmatch(agent_id) or agent_id in RESERVED_IDS:
                agent_id = agent_id_for(name)
            if agent_id in seen_ids:
                # Two agents answering to one id would share grants, chats
                # and a panel record. Only a hand edit can do this; the
                # settings page never writes a duplicate.
                continue
            seen_ids.add(agent_id)
            enabled = entry.get("enabled") is not False
            if not enabled:
                off.add(agent_id)
            program = str(entry.get("agent") or "claude").strip().lower()
            model = entry.get("model")
            model = model.strip() if isinstance(model, str) else ""
            effort = entry.get("effort")
            voice = entry.get("voice")
            voice = voice.strip() if isinstance(voice, str) else ""
            level = entry.get("level")
            folder = entry.get("projectDir")
            # 0 is "same as the main agent"; anything unreadable reads as that.
            speed = speed_pct(entry.get("speed"), 0)
            talk = entry.get("narration")
            spec = {
                "name": name,
                "id": agent_id,
                "label": display_name(entry.get("label"), name),
                "agent": program if _PROGRAM.fullmatch(program) else "",
                "model": model if _MODEL_NAME.fullmatch(model) else "",
                "effort": effort if effort in EFFORT_LEVELS else "",
                "voice": voice if _VOICE.fullmatch(voice) else "",
                "speed": speed,
                # "" follows the main setting.
                "narration": talk if talk in NARRATION_LEVELS else "",
                "instructions": instructions_text(entry.get("instructions")),
                "level": level if level in ("ask", "edits", "trusted") else "ask",
                # Its tool switches as written, each inherit / on / off.
                "tools": tool_choices(entry.get("tools")),
                # Its switches for the tools found on this machine (M10).
                "detected": detected_choices(entry.get("tools")),
                # The skills switched off for it, by name; None when the
                # list cannot be read (phase M11).
                "skillsOff": skills_off_choice(entry.get("skillsOff")),
                # Whether it may write notes: allow or deny (Phase 14).
                "notesWrite": notes_choice(entry, "notesWrite"),
                # What it may start with other agents, and whether it takes
                # work from them (Phase 16).
                "collaboration": collab_choice(entry, "collaboration"),
                "acceptsWork": accepts_choice(entry, "acceptsWork"),
                # Which saved chats its chat tools may search (phase M20).
                "chatSearch": chat_search_choice(entry, "chatSearch"),
                # Whether it speaks up when background work finishes (M27).
                "speakWhenDone": speak_when_done_choice(entry, "speakWhenDone"),
                "projectDir": folder.strip() if isinstance(folder, str) else "",
                # Phase M17: how it is launched (Agent details → Advanced):
                # whether its conversation is resumed, its hung-turn limit,
                # and its extra flags as written -- judged at launch by
                # launch_extras; None when they cannot be read (then none).
                "resume": resume_choice(entry.get("resume")),
                "idleTimeoutS": idle_timeout_choice(entry.get("idleTimeoutS")),
                # Multi-agent M10: its limit while something is in flight.
                "workTimeoutS": work_timeout_choice(entry.get("workTimeoutS")),
                "extraArgs": _extra_args(entry.get("extraArgs")),
                # Its own OpenAI-compatible endpoint, when its program is
                # "endpoint" (plan 7b); None otherwise.
                "endpoint": (endpoint_entry(entry.get("endpointUrl"),
                                            entry.get("endpointModel"),
                                            entry.get("endpointIsAgent"),
                                            entry.get("endpointTimeoutS"),
                                            entry.get("endpointHistoryTurns"))
                             if program == "endpoint" else None),
            }
            every.append({**spec, "enabled": enabled})
            if enabled:
                out.append(spec)
        return out, off, every

    def tools_for(self, agent_id: str | None) -> dict[str, bool]:
        """Which of the desktop tools, the browser and the Omarchy skill the
        settings give this agent: its own switch where it says on or off,
        else the global setting (merged plan, Phase 13). `agent_id` is ""
        or "main" for the main agent, else an extra agent's id; one the
        settings do not have follows the globals.

        Whether the agent's program can use a tool at all is a separate
        question (agentfs.catalog); this is only what was switched on. Read
        fresh by whoever asks, so a switch turned off reaches a warm
        process on its next turn."""
        if not agent_id or agent_id == "main":
            own = tool_choices(self["mainTools"])
        else:
            spec = next((a for a in self.all_agents() if a["id"] == agent_id), None)
            own = (spec or {}).get("tools") or tool_choices(None)
        out = {k: (own[k] == "on" if own[k] != "inherit" else self.get_bool(g))
               for k, g in TOOL_GLOBALS.items()}
        # One skill name is one switch (phase M11): "omarchy" in its
        # skillsOff switches off the Omarchy skill Agent Voice bundles too,
        # not only a copy in ~/.claude/skills (Codex review of M11).
        try:
            off = self.skills_off_for(agent_id)
        except Exception:
            off = None
        if off is not None and "omarchy" in off:
            out["omarchySkill"] = False
        # Likewise the Agent Voice skill (phase M14): its name is "agentvoice".
        if off is not None and "agentvoice" in off:
            out["agentvoiceSkill"] = False
        # Settings that cannot be read: nobody's decision is behind it, so
        # the new skill is not given (Appendix A: unreadable reads as off).
        if not self.settings_readable():
            out["agentvoiceSkill"] = False
        return out

    def tool_switches(self, agent_id: str | None) -> tuple[dict, dict]:
        """This agent's own switches for the tools found on this machine,
        and the ones for every agent (`sharedTools`), each cleaned by
        detected_choices (phase M10). Which tools are on also needs the
        fingerprint of each one now: tooldetect.rows() joins the two.

        Nothing is switched on when the settings cannot be read (a switch
        the person turned off may be in the part that cannot be read), and
        for an agent the settings do not have: nobody's decision is behind
        it. Read fresh by whoever asks."""
        if not self.settings_readable():
            return {}, {}
        # An oversized map is unreadable: for every agent (sharedTools), or
        # for its owner, who then follows nothing shared either.
        shared = detected_choices(self["sharedTools"]) or {}
        if not agent_id or agent_id == "main":
            own = detected_choices(self["mainTools"])
        else:
            spec = next((a for a in self.all_agents() if a["id"] == agent_id), None)
            if spec is None:
                return {}, {}
            own = spec.get("detected")
        if own is None:
            return {}, {}
        return dict(own), shared

    def skills_off_for(self, agent_id: str | None) -> frozenset[str] | None:
        """The skills switched off for this agent, by name (phase M11), or
        None when that cannot be known: the settings cannot be read, the
        list is not one, or the settings do not have this agent. None gives
        it no communal skill and none its CLI finds by itself; its own
        folder's skills are still its own. Read fresh by whoever asks."""
        if not self.settings_readable():
            return None
        if not agent_id or agent_id == "main":
            got = skills_off_choice(self._values.get("mainSkillsOff"))
        else:
            spec = next((a for a in self.all_agents() if a["id"] == agent_id), None)
            if spec is None:
                return None
            got = spec.get("skillsOff")
        return None if got is None else frozenset(got)

    def launch_for(self, agent_id: str | None) -> dict:
        """How this agent is launched (phase M17): {"resume": bool,
        "idle_s": seconds, "work_s": seconds while something is in flight
        (multi-agent M10), "args": its extra flags as written, a tuple, or
        None when they cannot be read -- then none are passed}. `agent_id`
        is "" or "main" for the main agent. Settings that cannot be read,
        and an agent they do not have, are the defaults: it resumes, 90
        seconds, nothing extra. Read fresh by whoever asks; the flags are
        judged by the adapter at launch, not here."""
        default = {"resume": True, "idle_s": IDLE_TIMEOUT_DEFAULT,
                   "work_s": WORK_TIMEOUT_DEFAULT, "args": ()}
        if not self.settings_readable():
            return default
        if not agent_id or agent_id == "main":
            args = _extra_args(self._values.get("mainExtraArgs"))
            return {"resume": resume_choice(self._values.get("mainResume")),
                    "idle_s": idle_timeout_choice(self._values.get("mainIdleTimeoutS")),
                    "work_s": work_timeout_choice(self._values.get("mainWorkTimeoutS")),
                    "args": None if args is None else tuple(args)}
        spec = next((a for a in self.all_agents() if a["id"] == agent_id), None)
        if spec is None:
            return default
        args = spec.get("extraArgs")
        return {"resume": spec["resume"], "idle_s": spec["idleTimeoutS"],
                "work_s": spec["workTimeoutS"],
                "args": None if args is None else tuple(args)}

    def communal_off(self) -> frozenset[str]:
        """The ids in `communalOff` (phase M15). Empty -- everybody takes
        Communal -- when the list or the settings cannot be read: nobody's
        decision to leave an agent untold can be read then, and the rules
        may be what keeps it careful. Read fresh by whoever asks."""
        if not self.settings_readable():
            return frozenset()
        got = communal_off_choice(self._values.get("communalOff"))
        return got if got is not None else frozenset()

    def communal_skills(self) -> dict | None:
        """`communalSkills` (phase M31): {"add": [...], "remove": [...]},
        or None when it or the settings cannot be read -- then the
        automatic rule alone decides what is communal, which gives and
        withholds nothing. Read fresh by whoever asks."""
        if not self.settings_readable():
            return None
        return communal_skills_choice(self._values.get("communalSkills"))

    def takes_communal(self, agent_id: str | None) -> bool:
        """Whether this agent is told the communal rules and defaults and
        given the communal skills (phase M15). `agent_id` is "" or "main"
        for the main agent, else an extra agent's id."""
        return (agent_id or "main") not in self.communal_off()

    def settings_readable(self) -> bool:
        """False when shell.json exists and this widget's entry could not be
        read from it, when the fallback agentvoice.toml is there and cannot
        be parsed, or when shell.json gives some key twice: the values in
        force may then not be the person's. A guard that reads a setting
        must then close, not take the default."""
        if self.source == "test":
            return True
        if getattr(self, "_toml_broken", False) or getattr(self, "_ambiguous", False):
            return False
        try:
            present = SHELL_JSON.exists()
        except OSError:
            return False
        return not present or getattr(self, "_entry_found", False)

    def notes_write_for(self, agent_id: str | None) -> bool:
        """Whether this agent may write notes through the notes tools (merged
        plan, Phase 14). `agent_id` is "" or "main" for the main agent, else
        an extra agent's id. One the settings do not have -- removed, or a
        hand-mangled id -- has nobody's decision behind it and may not.
        Read fresh by the notes server on every write, so a deny reaches a
        warm process at once."""
        if not self.settings_readable():
            # shell.json is there and its entry could not be read (mid-write,
            # truncated, broken): the defaults would say allow, and a deny the
            # person set would be lost for as long as the file stays broken.
            return False
        if not agent_id or agent_id == "main":
            return notes_choice(self._values, "mainNotesWrite") == "allow"
        spec = next((a for a in self.all_agents() if a["id"] == agent_id), None)
        return bool(spec) and spec.get("notesWrite") == "allow"

    def collaboration_for(self, agent_id: str | None) -> str:
        """What this agent may start with other agents (merged plan, Phase
        16): "off", "ask", "announce" or "allow". `agent_id` is "" or "main"
        for the main agent, else an extra agent's id. Settings that cannot
        be read are "ask" (section 3.4: unreadable asks); an agent the
        settings no longer have has nobody's decision behind it and starts
        nothing. Read fresh by the crew server and the daemon on every call,
        so a change reaches a warm process at once."""
        if not self.settings_readable():
            return "ask"
        if not agent_id or agent_id == "main":
            return collab_choice(self._values, "mainCollaboration")
        spec = next((a for a in self.all_agents() if a["id"] == agent_id), None)
        return spec["collaboration"] if spec else "off"

    def chat_search_for(self, agent_id: str | None) -> str:
        """Which saved chats this agent's chat tools may find and open
        (master plan, M20): "off", "own" or "all". `agent_id` is "" or
        "main" for the main agent, else an extra agent's id. Settings that
        cannot be read are "off" (Appendix A: unreadable is off), and so is
        an agent the settings do not have: nobody's decision is behind it.
        Quarantine is not decided here (chat_search.scope adds it). Read
        fresh by the daemon on every call."""
        if not self.settings_readable():
            return "off"
        if not agent_id or agent_id == "main":
            return chat_search_choice(self._values, "mainChatSearch")
        spec = next((a for a in self.all_agents() if a["id"] == agent_id), None)
        return spec["chatSearch"] if spec else "off"

    def speak_when_done_for(self, agent_id: str | None) -> bool:
        """Whether this agent speaks up when background work it started
        finishes (master plan M27). `agent_id` is "" or "main" for the main
        agent, else an extra agent's id. Settings that cannot be read are
        off (Appendix A: unreadable is quiet), and so is an agent the
        settings do not have. Read fresh when an event arrives and again
        before its line is said, so a switch turned off while one waits
        keeps it quiet."""
        if not self.settings_readable():
            return False
        if not agent_id or agent_id == "main":
            return speak_when_done_choice(self._values, "mainSpeakWhenDone")
        spec = next((a for a in self.all_agents() if a["id"] == agent_id), None)
        return bool(spec) and spec["speakWhenDone"] is True

    def accepts_work_for(self, agent_id: str | None) -> bool:
        """Whether other agents may give this agent a task or pass it a
        conversation (Phase 16). Off, it can still be asked a question, and
        a pass the person starts is not affected. Only an explicit false is
        off; settings that cannot be read are on (section 3.4), because this
        only narrows what agents may send and every send is judged by the
        sender's own `collaboration` too. An agent the settings do not have
        cannot be a target at all."""
        if not self.settings_readable():
            return True
        if not agent_id or agent_id == "main":
            return accepts_choice(self._values, "mainAcceptsWork")
        spec = next((a for a in self.all_agents() if a["id"] == agent_id), None)
        return bool(spec) and spec["acceptsWork"]

    def crew(self):
        """The crew links and the quarantine (phase M8) as one reading, a
        crew_links.Crew: `ok` False, and every agent-started call refused,
        when either list cannot be read or the settings themselves cannot
        (settings_readable). Built from this Config's values, so a caller
        that wants them fresh -- every collaboration call does -- reads a
        fresh Config first."""
        import crew_links
        return crew_links.Crew.from_raw(self._values.get("crewLinks", []),
                                        self._values.get("crewQuarantine", []),
                                        readable=self.settings_readable())

    def crew_links(self) -> list[dict] | None:
        """`crewLinks`, checked and normalised, or None when it cannot be
        read (then every agent-started call is refused)."""
        crew = self.crew()
        return crew.links if crew.ok else None

    def quarantined(self) -> frozenset | None:
        """The ids in `crewQuarantine`, or None when it -- or the settings
        themselves -- cannot be read. Not through crew(): a broken
        `crewLinks` refuses every call, but must not make the quarantine
        unreadable too, which would hide every agent's crew tools (so no
        call could even say why it was refused) and stop every agent's
        communal notes (found live in M8)."""
        if not self.settings_readable():
            return None
        import crew_links
        return crew_links.parse_quarantine(self._values.get("crewQuarantine", []))[0]

    def main_endpoint(self) -> dict | None:
        """The main agent's endpoint, cleaned like an extra agent's, or None
        when the URL or the model is missing."""
        return endpoint_entry(self["endpointUrl"], self["endpointModel"],
                              self["endpointIsAgent"], self["endpointTimeoutS"],
                              self["endpointHistoryTurns"])

    def agent_named(self, name: str | None) -> dict | None:
        """The extra agent whose wake phrase is `name`, or None."""
        if not name:
            return None
        for spec in self.agents():
            if spec["name"] == name:
                return spec
        return None

    def agent_by_id(self, agent_id: str | None) -> dict | None:
        """The extra agent with this stable id, or None. What the permission
        hook and saved chats look an agent up by: a rename keeps the id."""
        if not agent_id:
            return None
        for spec in self.agents():
            if spec["id"] == agent_id:
                return spec
        return None

    def narration(self, spec: dict | None = None) -> str:
        """How much an agent says while it works: its own choice on its
        card, else the main setting. One of NARRATION_LEVELS."""
        own = (spec or {}).get("narration") or ""
        if own in NARRATION_LEVELS:
            return own
        level = self.get_str("narration")
        return level if level in NARRATION_LEVELS else "off"

    def commands_in_sentences(self) -> str:
        """Where a spoken command counts besides on its own (phase M4): one
        of speech_text.COMMAND_MODES. "alone" -- commands only when said on
        their own, as before M4 -- for anything that is not plainly one of
        them, and whenever the settings themselves cannot be read: a mode
        the person never chose must not start acting on their sentences.
        Read on every transcript, so a change applies to the next one."""
        if not self.settings_readable():
            return "alone"
        return command_mode(self["commandsInSentences"])

    def chat_summaries(self) -> str:
        """Phase M19: "owner" when a saved chat's own agent may name and
        summarise it, else "off" -- for anything but "owner", for settings
        that cannot be read (a side turn the person never chose must not
        run), and while chats are not being saved. Read on every look, so
        switching it off stops the next one."""
        from chat_names import mode
        return mode(self["chatSummaries"], self.get_bool("saveChats"),
                    self.settings_readable())

    def keep_stats(self) -> bool:
        """Master plan M21: whether the Overview's numbers are being kept.
        True only for a plain true (or "true"/"yes"/"on"/"1" from a hand
        edit); anything else -- a number, a list, a typo -- is off, and so
        are settings that cannot be read: off collects nothing, which is
        the safe reading of a switch nobody can be sure of. Read on every
        record, so switching it off stops the next one."""
        if not self.settings_readable():
            return False
        value = self["keepStats"]
        if isinstance(value, bool):
            return value
        if isinstance(value, str):
            return value.strip().lower() in ("1", "true", "yes", "on")
        return False

    def narration_silence_s(self) -> float:
        """Seconds of quiet before the first progress sentence, 3 to 30."""
        return float(min(30, max(3, self.get_int("narrationSilenceS"))))

    def main_label(self, phrase: str = "") -> str:
        """The main agent's display name: `mainName`, else its wake phrase."""
        return display_name(self["mainName"], phrase or self.get_str("phrase"))


def _extra_args(raw):
    """`extraArgs` as written (launch_extras.args_choice): a list of strings,
    or None when it cannot be read."""
    from launch_extras import args_choice
    return args_choice(raw)


def endpoint_entry(url, model, is_agent=False, timeout_s=0,
                   history_turns=8) -> dict | None:
    """An endpoint as the adapter takes it, from hand-editable settings.

    The URL goes through endpoints.clean_url, so what is used is what the
    page showed; a model that is not plainly a model name reads as unset,
    as it does for a CLI. None when either is missing: a half-filled
    endpoint is not in use. No key here, ever -- see paths.endpoint_key.
    """
    from endpoints import clean_url
    url = clean_url(url if isinstance(url, str) else "")
    model = model.strip() if isinstance(model, str) else ""
    if not url or not _MODEL_NAME.fullmatch(model):
        return None

    def number(value, default, lo, hi):
        try:
            value = int(value)
        except (TypeError, ValueError, OverflowError):
            return default
        return max(lo, min(hi, value))

    timeout = number(timeout_s, 0, 0, 600)
    return {"url": url, "model": model, "is_agent": is_agent is True,
            # 0 is the adapter's default; anything set is at least 10s.
            "timeout_s": max(10, timeout) if timeout else 0,
            "history_turns": number(history_turns, 8, 0, 50)}


#: How much progress talk: nothing, the stage, or files and searches too.
NARRATION_LEVELS = ("off", "brief", "detailed")


#: How much of a reply travels to the screen. It was 400 characters, which
#: cut a long answer off mid-sentence in the very readout meant for reading it
#: -- "the popup is too small" was partly this. The state file is rewritten
#: once per sentence, in tmpfs, so a few kilobytes cost nothing.
REPLY_MAX = 8000

#: Exchanges kept for the conversation view. A session is rarely more.
HISTORY_MAX = 200


class History:
    """The session's exchanges, for the conversation view.

    Beside the state file, in the runtime directory: tmpfs, 0600, gone at
    logout -- the same place and the same lifetime as the current exchange
    the panel already shows, kept for the session rather than for one turn.
    Never the journal, which keeps weeks, and never anywhere on disk. That is
    the line logSpeech draws, and this stays on the right side of it.

    One JSON object per line, appended as each turn ends, so the screen can
    watch the file and add what is new without re-reading the rest.
    """

    def __init__(self, path: Path | None = None) -> None:
        self.path = path or RUNTIME_DIR / "history.jsonl"

    def append(self, entry: dict) -> None:
        line = json.dumps(entry, ensure_ascii=False) + "\n"
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            fd = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_APPEND,
                         0o600)
            # Tightened even if it already existed: a file somebody else made
            # loose is still holding what was said.
            os.fchmod(fd, 0o600)
            with os.fdopen(fd, "a", encoding="utf-8") as f:
                f.write(line)
            self._trim()
        except OSError:
            # A readout, not a record anything depends on. Losing it must
            # not cost the turn -- the same rule as the state file.
            pass

    def receipt(self, sender: str, recipient: str, sender_id: str = "") -> None:
        """One agent left another a message (multi-agent M4a, D9): a line
        saying so, with the time, and nothing of what it said. This file has
        no crew check and the conversation view reads all of it back, so a
        body written here could never be taken back when its link goes.
        `receipt` marks the row, so nothing offers it as an exchange."""
        self.append({
            "at": round(time.time(), 1), "agent": sender, "agent_id": sender_id,
            "transcript": "", "reply": f"{sender} left {recipient} a message",
            "error": "", "stopped": False, "new": False, "latency_ms": 0,
            "receipt": True,
        })

    def _trim(self) -> None:
        lines = self.path.read_text(encoding="utf-8").splitlines()
        if len(lines) <= HISTORY_MAX:
            return
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text("\n".join(lines[-HISTORY_MAX:]) + "\n", encoding="utf-8")
        tmp.chmod(0o600)
        tmp.replace(self.path)

    def clear(self) -> None:
        try:
            self.path.unlink()
        except FileNotFoundError:
            pass
        except OSError:
            pass


class StateFile:
    """What the daemon is doing, written where the bar widget can watch it.

    Same contract shape Voxtype uses for its own indicator: one small file,
    rewritten on every transition. Written to a temp file and renamed so a
    watcher never reads a half-written line.
    """

    def __init__(self) -> None:
        # 0o700, and the file 0o600 below. This holds the verbatim transcript
        # and the agent's reply, so it is the same thing the prompt in argv
        # was: your speech, readable by somebody else with an account here.
        # It was 0644 in a 0755 directory and safe only because systemd makes
        # $XDG_RUNTIME_DIR 0700 -- which is a protection we inherit rather
        # than one we set, and not ours to rely on.
        RUNTIME_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)
        try:
            RUNTIME_DIR.chmod(0o700)      # mkdir's mode is ignored if it exists
        except OSError:
            pass
        self.path = RUNTIME_DIR / "state"
        self._last: dict = {}
        #: Publishes come from more than one thread once there are extra
        #: agents, and every one of them writes the same temporary file.
        self._lock = threading.RLock()
        #: Given (state, extra) and returns what to actually show. The daemon
        #: sets it so that the microphone's state and each agent's can be
        #: combined into the one line the bar has room for. None shows what
        #: was published, as it always did.
        self.overlay = None
        # Facts that hold for the whole session and belong in every payload,
        # so the panel can render what the running agent actually supports
        # instead of keeping its own copy of that knowledge and drifting.
        self._context: dict = {}
        #: Given every payload written, after it is written. The daemon sets
        #: it to keep Omarchy's Agents panel in step; see agents_panel.py.
        self.mirror = None

    def describe(self, **fields) -> None:
        """Set the sticky fields merged into every subsequent publish."""
        with self._lock:
            if fields != self._context:
                self._context = dict(fields)
                if self._last:
                    # Written as it stands, not through the overlay: it is
                    # already what the overlay made of the last publish.
                    self._write(self._last.get("state", "off"),
                                {k: v for k, v in self._last.items()
                                 if k != "state" and k not in self._context})

    def update(self, **fields) -> None:
        """Change some sticky fields and keep the rest (master plan M21: the
        memory figures, which move on their own clock)."""
        # One hold of the (re-entrant) lock from the read to the write, so a
        # describe() from a turn thread in between is not undone.
        with self._lock:
            self.describe(**{**self._context, **fields})

    def publish(self, state: str, **extra) -> None:
        with self._lock:
            if self.overlay is not None:
                state, extra = self.overlay(state, extra)
            self._write(state, extra)

    def _write(self, state: str, extra: dict) -> None:
        payload = {"state": state, **self._context, **extra}
        if payload == self._last:
            return
        self._last = payload
        tmp = self.path.with_suffix(".tmp")
        try:
            tmp.write_text(json.dumps(payload))
            # Before the rename, so the file is never briefly world readable
            # under its real name.
            tmp.chmod(0o600)
        except FileNotFoundError:
            # The state file lives in /run, which is tmpfs, is cleanable, and
            # is deleted outright by this project's own uninstaller. The
            # directory was created once in __init__, so when it went the next
            # publish raised FileNotFoundError out of the run loop and killed
            # the daemon -- twice, in one session. Losing the readout the bar
            # watches is a cosmetic failure; it must not be a fatal one.
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp.write_text(json.dumps(payload))
        tmp.replace(self.path)
        if self.mirror is not None:
            try:
                self.mirror(payload)
            except Exception as e:      # a side panel must never stop the readout
                print(f"agents panel: {type(e).__name__}: {e}", flush=True)

    @property
    def current(self) -> str:
        """The last state published, for code that must not act out of turn."""
        return str(self._last.get("state", "off"))

    def clear(self) -> None:
        """Best effort: this runs on the way out, including while unwinding a
        failure. It raised the same error as the exception it was cleaning up
        after, which replaced the traceback that said what really happened."""
        try:
            self.publish("off")
        except OSError:
            pass


#: How much audio is handed to PortAudio in one blocking write.
#:
#: Piper returns an entire sentence as a single chunk -- 10.53 seconds of
#: audio in one 464KB buffer, measured on lessac-medium with the sentence
#: that exposed this -- and `out.write()` of that blocks until nearly all of
#: it has played. `_stop` was checked only before a chunk and `watch` only
#: after one, so a sentence could not be interrupted once begun, and *every*
#: way of stopping speech went through one of those two: a locked screen, a
#: mute, another application taking the microphone, the Stop button, the
#: interrupt keybind, and barge-in. Measured before this change: cancel() one
#: second in, and it kept talking for 10.29 seconds.
#:
#: 50ms is one slice of ~1100 samples at 22050Hz. Small enough that a stop is
#: inaudible as a delay, large enough that the write loop is not the thing
#: using the CPU.
SLICE_MS = 50

#: A stream held for a reply is reopened after this long without a sentence.
HOLD_IDLE_S = 5.0


#: Piper's phonemizer is espeak-ng, which keeps global state. Every voice
#: renders under this, so two agents' workers never phonemize at once.
_SYNTH_LOCK = threading.Lock()


class _Render:
    """One piece of text on its way through Piper, and the audio so far."""

    __slots__ = ("text", "opts", "chunks", "done", "dropped", "urgent", "error")

    def __init__(self, text: str, opts: dict) -> None:
        self.text = text
        self.opts = opts
        self.chunks: list = []
        self.done = False
        self.dropped = False
        self.urgent = False
        self.error: BaseException | None = None


def played_share(jobs, played_s: float, rate: float) -> float | None:
    """How much of a line `played_s` seconds of it is, 0 to 1 (multi-agent
    M6). The pieces rendered whole give the seconds per character; the
    pieces not yet rendered, or dropped part way, are reckoned at that rate
    by their length. None when no piece was rendered whole, which is too
    little to measure the rest by."""
    whole = [j for j in jobs if j.done and not j.dropped and j.error is None]
    chars = sum(len(j.text) for j in jobs)
    known_chars = sum(len(j.text) for j in whole)
    known_s = sum(len(c) for j in whole for c in j.chunks) / rate if rate else 0.0
    if chars <= 0 or known_chars <= 0 or known_s <= 0:
        return None
    return max(0.0, min(1.0, played_s / (known_s * chars / known_chars)))


class Speaker:
    """Piper, loaded once and reused. 22ms to first audio, 22x realtime.

    Splits on sentences before synthesising, because Piper returns a whole
    utterance before yielding its first chunk -- so a long reply would
    otherwise sit silent while the entire thing renders.
    """

    #: Set when the requested voice was not on disk and another was used
    #: instead. The caller prints it, because silence with the reason in a log
    #: is the failure this exists to avoid.
    substituted_for: str = ""

    #: Speaking speed in percent. A plain attribute, assigned by the caller
    #: after its spec check: a speed is a number, not a new model.
    speed: int = 100
    #: The voice's own pace. Some voices ship a length_scale other than 1,
    #: so a speed is applied on top of it rather than instead of it.
    _base_scale: float = 1.0
    #: True when the voice is a Supertonic one, which takes its speed as a
    #: number of its own rather than as Piper's length_scale.
    _supertonic: bool = False
    #: How the last say() ended, as a fact rather than an inference
    #: (multi-agent M12): "completed" when every sample of the line was
    #: handed to the device and nothing stopped it, "stopped" when it began
    #: and did not finish -- a watch, a cancel(), or a piece of it dropped
    #: from the render queue (forget(), a cancel's flush), whatever the
    #: reason -- and "nothing" when no audio came out at all. A render error
    #: is raised out of say() as well (and the outcome is left "stopped" or
    #: "nothing"), so a caller that judges by it never gets to read it.
    #: Required speech (a pass's or a delegation's disclosure) is heard only
    #: on "completed"; the caller reads this straight after say() returns,
    #: on the same thread. A class default, because tests build a Speaker
    #: with __new__ and say() assigns it on every call anyway.
    last_outcome: str = "nothing"
    #: Multi-agent M6: how much of the last line played, 0 to 1, or None
    #: when it cannot tell (nothing of it was rendered whole). A cut line's
    #: echo is only ever the part that played, and a talk-over is judged
    #: against that part (`played_share`). Set by say() with last_outcome.
    last_played_share: float | None = None

    def __init__(self, voice: str = "lessac-medium") -> None:
        voice, substituted = self._resolve(voice)
        if is_supertonic(voice):
            from supertonic import SupertonicVoice
            self._voice = SupertonicVoice(voice)
            self._supertonic = True
        else:
            from piper import PiperVoice
            path = (piper_voices() / f"{voice_stem(voice)}.onnx")
            self._voice = PiperVoice.load(str(path))
        self._rate = getattr(self._voice.config, "sample_rate", 22050)
        self._base_scale = float(getattr(self._voice.config, "length_scale", 1.0) or 1.0)
        self.name = voice
        self.substituted_for = substituted
        #: What the settings asked for, which is what a later reload compares
        #: against. Comparing the loaded name would see a substitution as a
        #: changed setting and reload Piper on every reload.
        self.requested = substituted or voice
        self._stop = threading.Event()
        #: When the last say() put its first sound out, by the wall clock. The
        #: end of the turn's latency: everything before it is silence.
        self.first_audio_at: float | None = None

    def superseded(self) -> bool:
        """True when the voice originally asked for has since been downloaded.

        Anything a model loads is reconciled rather than constructed once, and
        a voice file can appear underneath a running daemon -- install.sh
        fetches it. Without this, a substitution outlived the download and the
        only cure was changing an unrelated setting to force a rebuild.
        """
        if not self.substituted_for:
            return False
        return self._loadable(self.substituted_for)

    @staticmethod
    def _loadable(voice: str) -> bool:
        """`voice` is on disk and something here can run it.

        A Piper voice is its file. A Supertonic voice also needs sherpa-onnx,
        which is an optional package: with the model on disk and no package,
        constructing it would raise on every poll instead of falling back.
        """
        if is_supertonic(voice):
            import supertonic
            return supertonic.usable()
        return (piper_voices() / f"{voice_stem(voice)}.onnx").exists()

    @staticmethod
    def _resolve(voice: str) -> tuple[str, str]:
        """The requested voice, or any other one on disk.

        The settings list every voice the project knows, marking the ones not
        downloaded -- and selecting one used to raise here, leaving the daemon
        with no speaker at all. Nothing then retried until some unrelated
        setting changed, so the only cure people found was switching the wake
        engine and back. Falling back keeps speech working and names the
        substitution; being wrong out loud beats being silent.
        """
        here = piper_voices()
        if Speaker._loadable(voice):
            return voice, ""
        available = sorted(voice_id(p.stem) for p in here.glob("*.onnx")
                           if VOICE_ID.fullmatch(voice_id(p.stem)))
        if not available:
            raise FileNotFoundError(f"no piper voice at {here}")
        # Prefer the default when it is one of them: it is the voice every
        # install has, so the substitution is the least surprising one.
        pick = "lessac-medium" if "lessac-medium" in available else available[0]
        return pick, voice

    @staticmethod
    def sentences(text: str) -> list[str]:
        """Split for synthesis, by the same rules the streaming split uses.

        It was `re.split(r"(?<=[.!?])\\s+")` here, which undid the care taken
        in speech_text: that pattern splits "J. Smith" and "version 2.1. Next"
        wherever the streaming path had deliberately kept them together, so
        the same reply was chunked one way on its way to the screen and
        another on its way to Piper.
        """
        from speech_text import iter_sentences
        return list(iter_sentences([text.strip()]))

    def length_scale(self) -> float:
        """Piper's length_scale for the current speed: larger is slower."""
        return self._base_scale * 100.0 / speed_pct(self.speed)

    def synthesis_config(self):
        """None at normal speed, so Piper keeps its own defaults untouched."""
        if speed_pct(self.speed) == 100:
            return None
        from piper import SynthesisConfig
        return SynthesisConfig(length_scale=self.length_scale())

    def cancel(self) -> None:
        self._stop.set()
        # Only flags: cancel() is reached from signal handlers, which must
        # not wait on a lock the interrupted thread may hold. The queue is
        # emptied by whichever side takes the lock next.
        self._flush = True

    # --- rendering ahead ------------------------------------------------------
    #
    # Piper renders and PortAudio plays, and they used to take turns: sentence
    # two was not started until sentence one had finished playing. With
    # ryan-high, about twice realtime, that was a silence of one to three and
    # a half seconds between every sentence, and the first sound of a reply
    # waited for its whole first sentence to render. Rendering now happens on
    # a worker thread, ahead of playback: `prefetch()` queues a sentence the
    # moment it exists, and `say()` takes whatever is ready.
    #
    # The worker only runs Piper. PortAudio is still driven by the one thread
    # that calls say(), which is the rule above.

    def _ahead(self) -> threading.Condition:
        """The render queue's lock, made on first use. Lazily, because tests
        build a Speaker without running __init__."""
        cond = self.__dict__.get("_cond")
        if cond is None:
            cond = self.__dict__.setdefault("_cond", threading.Condition())
            self._jobs: list[_Render] = []
            self._ready: dict[str, _Render] = {}
            self._plans: dict[str, list[str]] = {}
            #: Texts say() has already taken, so a prefetch that loses the
            #: race to its own say() does not render the sentence twice.
            self._taken: dict[str, None] = {}
            self._worker: threading.Thread | None = None
        return cond

    def _flush_if_asked(self) -> None:
        """Drop everything queued or rendered, if cancel() asked. Lock held."""
        if self.__dict__.get("_flush"):
            self._flush = False
            self._drop_all()

    def _drop_all(self) -> None:
        for job in self._jobs:
            job.dropped = job.done = True
        for job in self._ready.values():
            job.dropped = True
        self._jobs.clear()
        self._ready.clear()
        self._plans.clear()
        self._taken.clear()
        self._cond.notify_all()

    def forget(self) -> None:
        """Drop sentences rendered for a reply that is no longer coming."""
        with self._ahead():
            self._flush = False
            self._drop_all()

    def pieces(self, text: str, first: bool = True) -> list[str]:
        """How `text` goes to Piper: by sentence, a long first sentence with
        its opening clause on its own, and very long ones cut at clauses."""
        from speech_text import split_head, split_long
        out: list[str] = []
        for i, sentence in enumerate(self.sentences(text)):
            parts = split_head(sentence) if first and i == 0 else [sentence]
            for part in parts:
                out.extend(split_long(part))
        return out

    def _submit(self, piece: str, urgent: bool) -> "_Render":
        """The render of `piece`: one already queued or done, or a new one.
        Lock held."""
        opts = self._opts()
        job = self._ready.get(piece)
        if job is not None and (job.dropped or job.opts != opts):
            job = None
        if job is None:
            job = _Render(piece, opts)
            self._ready[piece] = job
            self._jobs.append(job)
            # Bounded: a reply that was never spoken must not keep its audio.
            while len(self._ready) > 64:
                old = next(iter(self._ready))
                self._ready.pop(old).dropped = True
            self._cond.notify_all()
        if urgent:
            job.urgent = True
        if self._worker is None or not self._worker.is_alive():
            self._worker = threading.Thread(target=self._work, daemon=True,
                                            name="piper-render")
            self._worker.start()
        return job

    def prefetch(self, text: str, first: bool = False) -> None:
        """Start rendering `text` now, for a say() that will come later.

        Called from the thread that reads the agent's stream, as each
        sentence is complete -- usually while the one before it is playing.
        """
        plan = self.pieces(text, first=first)
        with self._ahead():
            self._flush_if_asked()
            if self._taken.pop(text, False) is None:
                return                  # already being said
            self._plans[text] = plan
            for piece in plan:
                self._submit(piece, urgent=False)

    def _opts(self) -> dict:
        if self._supertonic:
            # Always present, so a sentence rendered ahead at one speed is
            # not played after the speed changed.
            return {"speed": speed_pct(self.speed) / 100.0}
        syn = self.synthesis_config()
        # Only handed over when it says something, so normal speed calls
        # Piper exactly as it always has.
        return {"syn_config": syn} if syn is not None else {}

    def _work(self) -> None:
        """Render queued pieces in order, the urgent ones first. Leaves after
        half a minute with nothing to do; the next submit starts another."""
        cond = self._ahead()
        while True:
            with cond:
                self._flush_if_asked()
                idle_until = time.time() + 30
                while not self._jobs:
                    left = idle_until - time.time()
                    if left <= 0:
                        self._worker = None
                        return
                    cond.wait(left)
                    self._flush_if_asked()
                job = next((j for j in self._jobs if j.urgent), self._jobs[0])
                self._jobs.remove(job)
            self._render(job)

    def _render(self, job: "_Render") -> None:
        import numpy as np
        try:
            # One at a time across every voice: espeak-ng, under Piper's
            # phonemizer, keeps global state.
            with _SYNTH_LOCK:
                for chunk in self._voice.synthesize(job.text, **job.opts):
                    if job.dropped:
                        break
                    pcm = np.frombuffer(chunk.audio_int16_bytes, dtype=np.int16)
                    with self._cond:
                        job.chunks.append(pcm)
                        self._cond.notify_all()
        except Exception as e:          # raised again by the say() that waits
            job.error = e
        finally:
            with self._cond:
                job.done = True
                self._cond.notify_all()

    # --- one stream for a whole reply -----------------------------------------

    @contextlib.contextmanager
    def holding(self):
        """Keep one output stream open across every say() on this thread.

        Opening a stream per sentence cost 27 to 48ms, and closing one drained
        it -- both a silence between sentences. Inside this, say() writes to
        the same stream until the block ends. Only the thread that entered
        it shares the stream; any other thread's say() opens its own.
        """
        self._held_by = threading.get_ident()
        self._held = None
        try:
            yield
        finally:
            out, self._held, self._held_by = self._held, None, None
            if out is not None:
                try:
                    out.stop()      # lets the last word finish
                    out.close()
                except Exception:
                    pass

    def _stream(self):
        """(stream, held): the held stream if this thread holds one."""
        import sounddevice as sd
        held = self.__dict__.get("_held_by") == threading.get_ident()
        if held and self.__dict__.get("_held") is not None:
            if time.time() - self.__dict__.get("_held_at", 0.0) < HOLD_IDLE_S:
                return self._held, True
            # Quiet for a while -- a tool running, the agent thinking. A
            # fresh stream rather than one that has been underrunning.
            old, self._held = self._held, None
            try:
                old.stop()
                old.close()
            except Exception:
                pass
        out = sd.OutputStream(samplerate=self._rate, channels=1, dtype="int16")
        if held:
            out.start()
            self._held = out
            return out, True
        return out, False

    def say(self, text: str, watch=None) -> float:
        """Speak, sentence by sentence. Returns seconds of audio produced.

        `watch` is called between audio chunks and stops the speech when it
        returns true -- which is how barge-in listens while we are talking.
        Called here rather than from a thread on purpose: this opens a
        PortAudio output stream while an input stream is already running, and
        driving two of those from two threads is what crashed every benchmark
        script that tried it (libasound, use-after-free, SEGV). One thread,
        one interleaved loop, no shared PCM handles. Piper runs on the render
        worker; only playback is here.
        """
        self._stop.clear()
        self.first_audio_at = None
        self.last_outcome = "nothing"
        self.last_played_share = None   # never the last line's, if this one raises
        total = 0.0
        ran_out = False     # the loop below reached the end of the last job
        slice_n = max(1, int(self._rate * SLICE_MS / 1000))
        cond = self._ahead()
        with cond:
            self._flush_if_asked()
            plan = self._plans.pop(text, None)
            if plan is None:
                plan = self.pieces(text, first=True)
                self._taken[text] = None
                while len(self._taken) > 64:
                    del self._taken[next(iter(self._taken))]
            jobs = [self._submit(piece, urgent=True) for piece in plan]
            for job in jobs:
                # Taken: what is played once is not kept.
                if self._ready.get(job.text) is job:
                    del self._ready[job.text]
        out, held = self._stream()
        if not held:
            out.__enter__()
        try:
            for job in jobs:
                if self._stop.is_set():
                    break
                taken = 0
                while not self._stop.is_set():
                    with cond:
                        if taken >= len(job.chunks) and not job.done:
                            cond.wait(SLICE_MS / 1000)
                        ready = job.chunks[taken:]
                        finished = job.done
                    if job.error is not None:
                        raise job.error
                    if not ready:
                        if finished:
                            break
                        # Still rendering: nothing is playing, but a lock or
                        # a barge must still be noticed.
                        if watch is not None and watch():
                            self._stop.set()
                        continue
                    taken += len(ready)
                    for pcm in ready:
                        # Sliced, because Piper hands back a whole sentence as
                        # one chunk and a blocking write of that cannot be
                        # interrupted.
                        for at in range(0, len(pcm), slice_n):
                            if self._stop.is_set():
                                break
                            out.write(pcm[at:at + slice_n])
                            if self.first_audio_at is None:
                                self.first_audio_at = time.time()
                            total += len(pcm[at:at + slice_n]) / self._rate
                            if watch is not None and watch():
                                self._stop.set()
                                break
                        if self._stop.is_set():
                            break
            ran_out = True
        finally:
            stopped = self._stop.is_set()
            # Before anything below can raise: the outcome is what the
            # caller judges required speech by, so it must be set whatever
            # happens to the stream afterwards. A stop after the last slice
            # still counts, because abort() drops what was still buffered.
            # A dropped job ends "done" with chunks missing, and the loop
            # above takes done-and-empty as finished -- so forget() or a
            # flush between two pieces would otherwise read as completed
            # with the last sentence (the host, in an endpoint's line)
            # never played. Read before the stop below marks them all.
            lost = any(job.dropped for job in jobs)
            self.last_played_share = played_share(jobs, total, self._rate)
            if total <= 0:
                self.last_outcome = "nothing"
            elif stopped or lost or not ran_out:
                self.last_outcome = "stopped"
            else:
                self.last_outcome = "completed"
            if stopped:
                with cond:
                    for job in jobs:
                        job.dropped = True
                    self._jobs[:] = [j for j in self._jobs if j not in jobs]
                # What has been written is already inside PortAudio's buffer
                # and would go on playing after this returns. abort() drops
                # it; stop() and close() drain it, which is the wrong
                # direction for every caller that asked us to be quiet.
                out.abort()
            if held:
                self._held_at = time.time()
                if stopped:
                    # A held stream that was aborted is reopened next time.
                    self._held = None
                    try:
                        out.close()
                    except Exception:
                        pass
            else:
                out.__exit__(None, None, None)
        return total
