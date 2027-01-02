"""Config, state publishing, and speech for the agentvoice daemon.

Three small concerns that the wake loop should not have to know about:

  Config      resolves a knob from shell.json (where the bar widget writes it),
              falling back to the local TOML, then to a built-in default.
  StateFile   publishes what the daemon is doing, for the bar to read.
  Speaker     turns text into audio with Piper.
"""
from __future__ import annotations

import contextlib
import errno
import json
import os
import stat
import sys
import re
import threading
import time
from pathlib import Path

from paths import (DATA_DIR, RUNTIME_DIR, SHELL_JSON, VOICE_ID, config_toml, is_supertonic,
                   piper_voices, voice_id, voice_stem)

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


def listen_choice(holder: dict, key: str) -> bool:
    """`listen` as written (G1 item 24): whether the wake engine listens for
    this voice agent's wake phrase. A missing key is on (true by default), and
    a value that is there but is not a bool is off -- if somebody meant to
    stop listening and the value is unreadable, stop."""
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
    phrase with each word capitalised ("hey computer" -> "Hey Computer")."""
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
    "owwModel": "hey_mycroft",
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
    "hudMonitor": "",      # a monitor's name; "" or one not there: the focused one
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
    # theirs in their entry, as `skillsOff`. Written on Agents →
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
    # Application agents (G1 items 2, 8, 24): one entry per approved manifest,
    # holding its id, fingerprint, parts, approved manifest snapshot, detected
    # tool pins, granted level, listening switch, the person's program/model/
    # effort choice, and approval timestamp. Written only by the Application
    # Agents page; defaults-only in the manifest, no TOML alias.
    "appAgentApprovals": [],
    # Places no agent may touch (the app agents v2 contract, section 4): up to
    # 64 paths, set on Communal. The permission hook holds Claude Code's
    # agents to it (apprules.py); every agent is told it. A list Omarchy cannot
    # draw a control for, so defaults-only in the manifest; no TOML alias.
    "neverTouch": [],
    # Crew map teams (G1 item 21): [{"name": "...", "members": [...]}], at most
    # 16 teams, name 1 to 40 plain characters, members valid ids. Grants
    # nothing; written only on the Crew map page; defaults-only, no TOML alias.
    "crewTeams": [],
    # Phase M17: how the main agent is launched (Agents → Advanced).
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
        #: The same as saved, before what the person did not confirm was left
        #: out of it (hold.counting).
        self._saved: dict | None = None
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
        #: Whether the file was read, or is not there: with no entry in it the
        #: person has set nothing, which is not the same as not knowing.
        self._shell_known = False
        self._twice = set()
        try:
            data = json.loads(SHELL_JSON.read_text(), object_pairs_hook=self._pairs)
        except FileNotFoundError:
            self._shell_known = not SHELL_JSON.is_symlink()     # a link to nothing is not nothing
            return {}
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
                    self._shell_known = True
                    return {k: v for k, v in entry.items() if k != "id"}
        self._shell_known = True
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
            import tomllib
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
        import hold
        stamps = (self._stamp(SHELL_JSON), self._stamp(config_toml()), hold.stamp())
        if stamps == self._stamps:
            return False
        self._stamps = stamps

        merged = dict(DEFAULTS)
        merged.update(self._from_toml())
        widget = self._from_shell_json()
        merged.update(widget)
        # From either file: what was not confirmed on a page does not count.
        self._saved = merged
        if self._ambiguous or not self._shell_known:
            # shell.json can't be read, or says two things: nothing it may have
            # limited is known, so nothing is given.
            merged = hold.nothing(merged)
        else:
            merged = hold.counting(merged)
        changed = merged != self._values
        self._values = merged
        self.source = f"shell.json[{PLUGIN_ID}]" if self._entry_found else (
            "agentvoice.toml" if config_toml().exists() else "defaults")
        return changed

    def saved(self, key: str):
        """A setting as it is saved, held changes included: only for reading
        one to write it back, never to decide anything by."""
        return self.saved_values().get(key, DEFAULTS.get(key))

    def saved_values(self) -> dict:
        # A test that sets _values itself saved just those.
        got = getattr(self, "_saved", None)
        return self._values if got is None else got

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

        A voice agent whose id an application agent also claims (an approval
        entry or a manifest folder of that id) is left out too, so the daemon
        starts neither until one is renamed (G1 item 27); voice_clashes()
        says why. Application agents themselves are never here (G1 item 22):
        app_agents() lists them.
        """
        out = self._agents()[0]
        clashes = self._clashing([s["id"] for s in out])
        return [s for s in out if s["id"] not in clashes] if clashes else out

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
                # Whether the wake engine listens for its wake phrase (G1 item
                # 24); off leaves typing, Talk and linked agents working. Read
                # only here; E4a makes the wake roster obey it.
                "listen": listen_choice(entry, "listen"),
                "projectDir": folder.strip() if isinstance(folder, str) else "",
                # Phase M17: how it is launched (Agents → Advanced):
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
            kind, spec = self._who(agent_id)
            if kind == "app":
                # An application agent has what its approved manifest names
                # and nothing it would inherit (G1 item 22, row 14).
                if not self.settings_readable():
                    return dict.fromkeys(TOOL_GLOBALS, False)
                return {k: spec["tools"][k] == "on" for k in TOOL_GLOBALS}
            if kind == "closed":
                # An id an application agent claims but that is not one now
                # (lapsed, revoked, refused, or claimed twice): nobody's
                # decision is behind it, so not even the globals.
                return dict.fromkeys(TOOL_GLOBALS, False)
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
        # Likewise the Agent Voice skills (phase M14), both by the first's name,
        # "agentvoice": it was one skill when people switched it off.
        # "agentvoice-guide" alone takes out only that one (agentfs.plugin_dir).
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
            kind, spec = self._who(agent_id)
            if kind == "app":
                # Its approval's pins for the tools its manifest names, and
                # nothing shared: sharedTools is every agent's, and an
                # application agent has only what was approved (row 15).
                return dict(spec["detected"]), {}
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
            kind, spec = self._who(agent_id)
            if kind == "app":
                return _app_skills_off(spec)
            if spec is None:
                return None
            got = spec.get("skillsOff")
        return None if got is None else frozenset(got)

    def skills_home_for(self, agent_id: str | None) -> Path | None:
        """The Claude Code settings folder skillscan lists `agent_id`'s
        native skills in (skillscan.native_off): for an application agent
        approved now, the real folder it was read with (G1 item 3); None for
        every other agent, which keeps tooldetect.default_roots(). An id an
        application agent claims that is not one now raises
        skillscan.SkillsUnknown: no turn is started for it anyway."""
        if agent_id and agent_id != "main" and self.app_claimed(agent_id):
            kind, spec = self._who(agent_id)
            if kind == "app" and spec.get("claudeHome"):
                return Path(spec["claudeHome"])
            import skillscan
            raise skillscan.SkillsUnknown(
                f"{agent_id} is an application agent that is not approved now")
        return None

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
        kind, spec = self._who(agent_id)
        if kind == "app":
            # The defaults and no extra flags or environment (row 17): a
            # flag is one more thing nobody approved in the manifest.
            return default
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
        for the main agent, else an extra agent's id. An id an application
        agent claims takes nothing from Communal: it is told only what its
        approved files say (G1 item 22, row 31)."""
        if agent_id and agent_id != "main" and self.app_claimed(agent_id):
            return False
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

    def never_touch(self) -> tuple[list, str]:
        """(the shared "never touch" list, why it cannot be used). It is kept
        in shell.json alone, so only that file has to be readable. A list that
        cannot be read whole is no list: whoever is held to it refuses."""
        if self.source != "test" and (getattr(self, "_ambiguous", False)
                                      or not getattr(self, "_shell_known", False)):
            return [], "the settings can't be read"
        raw = self._values.get("neverTouch", [])
        import apprules
        if isinstance(raw, list) and (raw == [] or apprules.plain_places(raw)):
            # An entry that went from it without the person's yes on a page
            # still counts (hold.py, "hold and show").
            import hold
            try:
                got = hold.shared(list(raw))[0]
            except Exception:  # noqa: BLE001 -- closed: whoever is held to it refuses
                got = None
            if got is None:
                return [], hold.NOT_TOLD
            return got, ""
        import appsettings
        if not isinstance(raw, list):
            return [], "neverTouch is not a list"
        if len(raw) > apprules.NEVER_MAX:
            return [], f"neverTouch holds more than {apprules.NEVER_MAX} places"
        why = appsettings.misfit({"part": "path-list", "key": "neverTouch"}, raw)
        return [], f"neverTouch: {why or 'it holds something that is not a place'}"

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
        _kind, spec = self._who(agent_id)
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
            # An id an application agent claims is "off" whatever the
            # settings say (G1 item 22: it starts nothing).
            return "off" if self.app_claimed(agent_id) else "ask"
        if not agent_id or agent_id == "main":
            return collab_choice(self._values, "mainCollaboration")
        _kind, spec = self._who(agent_id)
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
        _kind, spec = self._who(agent_id)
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
        _kind, spec = self._who(agent_id)
        return bool(spec) and spec["speakWhenDone"] is True

    def accepts_work_for(self, agent_id: str | None) -> bool:
        """Whether other agents may give this agent a task or pass it a
        conversation (Phase 16). Off, it can still be asked a question, and
        a pass the person starts is not affected. Only an explicit false is
        off; settings that cannot be read are on (section 3.4), because this
        only narrows what agents may send and every send is judged by the
        sender's own `collaboration` too. An agent the settings do not have
        cannot be a target at all. An application agent approved now always
        takes work (decided: it has no such setting); one whose approval
        lapsed takes none."""
        if not self.settings_readable():
            # Not for an id an application agent claims: whether it is
            # approved cannot be read, so it is no target (as agent_by_id).
            return not self.app_claimed(agent_id)
        if not agent_id or agent_id == "main":
            return accepts_choice(self._values, "mainAcceptsWork")
        _kind, spec = self._who(agent_id)
        return bool(spec) and spec["acceptsWork"]

    def crew(self):
        """The crew links and the quarantine (phase M8) as one reading, a
        crew_links.Crew: `ok` False, and every agent-started call refused,
        when either list cannot be read or the settings themselves cannot
        (settings_readable). Built from this Config's values, so a caller
        that wants them fresh -- every collaboration call does -- reads a
        fresh Config first.

        The application agent ids (G1 item 16) are read from the manifests
        now, on every call, never kept: `apps`, the ones approved now, and
        `held`, the ones present but not approved (edited, refused, never
        approved, or claimed twice). So a link into one whose approval has
        lapsed counts for nothing at once, and comes back as it was when the
        edited files are approved again."""
        return self.crew_from(self.app_state())

    def crew_from(self, state: tuple[frozenset, frozenset, str]):
        """crew(), built from `state`, one app_state() reading: so a caller
        that keys a cache on the state (collab's sweep) gets the crew of the
        very same reading, never a second one."""
        import crew_links
        readable = self.settings_readable()
        apps, held, why = state if readable else (frozenset(), frozenset(), "")
        if why:
            # Which ids are application agents could not be told: a voice
            # agent whose id a folder may claim, or a link into a waiting
            # one, cannot be judged, so the crew allows nothing and every
            # id reads as an application agent (is_application).
            return crew_links.Crew(None, None, why, apps=(), held=_Unjudged(why))
        return crew_links.Crew.from_raw(self._values.get("crewLinks", []),
                                        self._values.get("crewQuarantine", []),
                                        readable=readable, apps=apps, held=held)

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
        hook and saved chats look an agent up by: a rename keeps the id.

        Also an application agent approved now (G1 item 22): its spec has
        every key the hook and the crew server read, with `kind` "app" and
        its granted `level`. Its files are read and fingerprinted again on
        this call, never remembered, so an edit since the approval gives
        None at once (G1 item 10). An id a voice agent and an application
        agent both claim is None for both (G1 item 27)."""
        if not agent_id:
            return None
        for spec in self.agents():
            if spec["id"] == agent_id:
                return spec
        if any(s["id"] == agent_id for s in self._agents()[2]):
            return None             # a voice agent switched off, or one claimed twice
        return self._app_spec(agent_id)

    # --- application agents (E1b) ---------------------------------------------------
    #
    # Read from the manifests folder and `appAgentApprovals` on every call:
    # "approved" is never kept on this object, because a manifest changes
    # with no setting changing at all (CLAUDE.md, "anything read from a file
    # is reconciled outside the config-changed guard"). Everything fails
    # closed: settings that cannot be read, a folder that cannot be read, an
    # approvals list that is not one, a fingerprint key or a Claude Code
    # settings folder that cannot be found, each give no application agent
    # and a reason, never a stale or partial approval.

    def _approval_ids(self) -> set[str]:
        """The ids `appAgentApprovals` names, valid or not as entries, each
        a claim on its id. A list that is not one names none (and approves
        none: appagents refuses it)."""
        raw = self._values.get("appAgentApprovals")
        if not isinstance(raw, list):
            return set()
        return {e["id"] for e in raw if isinstance(e, dict) and isinstance(e.get("id"), str)
                and _AGENT_ID.fullmatch(e["id"])}

    def _who(self, agent_id: str) -> tuple[str, dict | None]:
        """Who an extra id is, for the per-agent accessors: ("voice", spec)
        for a voice agent the settings accept (switched off included, as
        before); ("app", spec) for an application agent approved now;
        ("closed", None) for an id an application agent claims that is
        neither -- lapsed, revoked, refused, or claimed by a voice agent too
        -- which every accessor answers as shut; ("none", None) otherwise."""
        claimed = self.app_claimed(agent_id)
        spec = next((a for a in self._agents()[2] if a["id"] == agent_id), None)
        if spec is not None:
            return ("closed", None) if claimed else ("voice", spec)
        if claimed:
            app = self._app_spec(agent_id)
            return ("app", app) if app is not None else ("closed", None)
        return "none", None

    def app_claimed(self, agent_id: str | None) -> bool:
        """Whether an application agent claims `agent_id`: an approval entry
        names it, or the manifests folder has an entry of that name. A name
        lookup only, nothing read or hashed, so it is cheap enough for every
        listing. A folder that cannot be looked in claims it (closed). A
        reserved id is never claimed: no manifest may take it (a folder
        named `main` is refused, never the main agent's double)."""
        if (not isinstance(agent_id, str) or not _AGENT_ID.fullmatch(agent_id)
                or agent_id in APP_RESERVED_IDS):
            return False
        return agent_id in self._approval_ids() or _manifest_present(agent_id)

    def _clashing(self, ids) -> dict[str, str]:
        """{id: why} for the voice agent ids in `ids` an application agent
        also claims (G1 item 27): neither is started until one is renamed."""
        out = {}
        approved = self._approval_ids()
        for agent_id in ids:
            if agent_id in approved:
                out[agent_id] = (f"the id {agent_id} is also an application agent's (it has an "
                                 f"approval on the Application Agents tab); rename one of them")
            elif _manifest_present(agent_id):
                out[agent_id] = (f"the id {agent_id} is also an application agent's (a folder "
                                 f"of that name is in {app_agents_dir()}); rename one of them")
        return out

    def voice_clashes(self) -> dict[str, str]:
        """{voice agent id: why it is not started}: each voice agent, switched
        off ones included, whose id an application agent also claims (G1 item
        27). For the Agents page, which says why on its card."""
        return self._clashing([s["id"] for s in self._agents()[2]])

    def _app_taken(self, leftover: bool = True) -> dict:
        """What the main agent and the voice agents hold, for appagents'
        `taken` (G1 items 1 and 27): ids, wake phrases, and names a display
        name must not read as. Switched-off voice agents included: their
        names stay taken. With `leftover` (FXB 6) also what agents removed
        before left (_leftover_ids); a caller that reads only "ids" passes
        False and no folder is listed."""
        voice = self._agents()[2]
        phrase = " ".join(self.get_str("phrase").lower().split())
        phrases = {p for p in (phrase, *_oww_phrases(self.get_str("owwModel"))) if p}
        phrases |= {s["name"] for s in voice}
        names = phrases | {s["label"] for s in voice} | {self.main_label()}
        ids = {"main"} | {s["id"] for s in voice}
        out = {"ids": ids, "phrases": sorted(phrases), "names": sorted(n for n in names if n)}
        if leftover:
            out["leftover"] = self._leftover_ids(ids)
        return out

    def _leftover_ids(self, voice_ids: set) -> dict:
        """What an agent removed before left under its id (FXB 6), for
        appagents' `taken`: {"links": ids, "folders": ids, "notes": ids on a
        note's list of readers, "why": "", "approved": the ids with an
        approval entry}.

        Removing a voice agent drops its entry and moves its folder to the
        trash, and nothing more: its Crew map links stay, matching nothing,
        so that Restore brings it back linked (crew_links: an unknown id is
        an agent removed), and a hand edit of the list leaves its folder in
        AGENTS_DIR too. A manifest that took the id would, once approved,
        have those links count as its own (crew_links reads a link by id)
        and that folder as its own (its notes live there). So an id that
        links or a folder name, and that is held by no agent now -- not
        main, not a voice agent (switched off included), and not an
        application agent with an approval entry, whose links and notes they
        are (a link to an id with none could not be written: `crew check`
        refuses one; revoke and remove drop them) -- is a leftover, and
        appagents refuses a manifest claiming it. `why` is set, and every
        id with no approval entry is refused, when either cannot be read:
        unsure is a refusal, never an inheritance."""
        approved = self._approval_ids()
        held = set(voice_ids) | approved
        out = {"links": [], "folders": [], "notes": [], "why": "", "approved": sorted(approved)}
        raw = self._values.get("crewLinks", [])
        if not isinstance(raw, list):
            out["why"] = "the Crew map's links cannot be read"
        else:
            ends = {e.get(k) for e in raw if isinstance(e, dict) for k in ("from", "to")}
            out["links"] = sorted(i for i in ends
                                  if isinstance(i, str) and _AGENT_ID.fullmatch(i)
                                  and i not in held)
        import paths
        try:
            with os.scandir(paths.AGENTS_DIR) as it:
                # Folders only (FXB round 1): a plain file under an id's name
                # is nobody's folder, and agentfs refuses a link as one.
                found = {e.name for e in it
                         if not e.name.startswith(".") and _AGENT_ID.fullmatch(e.name)
                         and e.name not in held and e.is_dir(follow_symlinks=False)}
        except (FileNotFoundError, NotADirectoryError):
            found = set()
        except (OSError, ValueError):
            found = set()
            out["why"] = out["why"] or "the agents' folders cannot be listed"
        # An application agent's own folder from before it was revoked or
        # removed is not here: the revoke that dropped its approval moved it
        # to the trash (trash_app_folder), so a folder under an id nobody
        # holds is always someone else's or one that could not be moved,
        # and both are refused until the person moves them away.
        out["folders"] = sorted(found)
        try:
            import notes
            import transfer
            record = notes._load_meta(notes.notes_dir(notes.SHARED))
            undoable, why = set(), ""
            if record is not None:
                undoable = transfer.named_ids()     # an Undo would give it those notes
        except Exception as e:      # noqa: BLE001 -- unsure is a refusal
            record, why = None, str(e)
        if record is None:
            out["why"] = out["why"] or why or "who reads the shared notes cannot be read"
        else:
            # Gone notes' lists too: a note put back comes back to them.
            out["notes"] = sorted((undoable | {i for e in record.values() for i in e["readers"]})
                                  - held)
        return out

    def app_view(self, keep_buffers_for: str | None = None) -> "AppView":
        """Every application agent folder, read, checked against the voice
        agents and fingerprinted now (appagents.load_all), with the approval
        entries and the Claude Code settings folder it was read with. Never
        cached: each call reads the files again. Settings that cannot be read
        give no agents and say so."""
        import appagents
        if not self.settings_readable():
            why = "the settings can't be read, so no application agent is used until they can"
            return AppView(appagents.Listing([], why), why, None, "", {})
        approvals = self._values.get("appAgentApprovals", [])
        if not isinstance(self._values.get("voiceAgents", []), list):
            # Who holds which id, wake phrase and name cannot be told, so no
            # manifest can be checked against them (G1 item 27): closed.
            why = ("voiceAgents in the settings is not a list, so which ids and wake phrases "
                   "the voice agents hold cannot be told; no application agent is used")
            return AppView(appagents.Listing([], why), why, None, "", {}, judged=False)
        if not self._approval_ids() and not _folder_has_entries():
            # Nothing claims anything: no folder to read and no approval to
            # check, so no helper is run and no file is hashed (the crew is
            # read on every collaboration call and every poll).
            why = "" if isinstance(approvals, list) else \
                "appAgentApprovals is not a list, so no application agent is approved"
            return AppView(appagents.Listing([], ""), why, None, "", {})
        taken = self._app_taken()
        key = _fingerprint_key()
        # The daemon's own stamp-keyed cache (G1 item 10 (ii), amendment 7):
        # only where use_app_cache() switched it on, never for a launch
        # (which asks for the buffers), and never in the hook or a server,
        # which always hash.
        cache = keep_buffers_for is None and _APP_CACHE["on"]
        stamp = _app_cache_key(approvals, taken, key) if cache else None
        hit = _app_cache_get(stamp)
        if hit is not None:
            return hit
        home, home_why = _claude_home_now(cache)
        listing = appagents.load_all(app_agents_dir(), approvals, key=key,
                                     claude_home=home,
                                     taken=taken,
                                     keep_buffers_for=keep_buffers_for)
        why = listing.problem
        if not why and not isinstance(approvals, list):
            why = "appAgentApprovals is not a list, so no application agent is approved"
        view = AppView(listing, why, home, home_why, _approval_entries(approvals),
                       judged=not listing.problem)
        _app_cache_put(stamp, view)
        return view

    def _app_spec(self, agent_id: str, view: "AppView | None" = None) -> dict | None:
        """The spec of the application agent `agent_id` if it is approved
        now, else None. Read fresh (app_view) unless `view` is that reading."""
        if not self.settings_readable() or agent_id not in self._approval_ids():
            return None
        view = view or self.app_view()
        agent = view.listing.get(agent_id)
        entry = view.entries.get(agent_id)
        if agent is None or entry is None or not agent.ok or not agent.approved:
            return None
        if view.home is None:
            return None
        import hold
        settings = self.app_settings(agent)
        judged = hold.judge(agent_id, entry, settings.pop("powers", None))
        if not judged.ok:
            return None
        return _app_spec_from(agent, hold.effective(entry, judged), view.home, settings)

    def app_hold(self, agent, entry):
        """What is held of the application agent `agent`'s approval `entry`
        (hold.Judged), read now; None when there is no approval."""
        import hold
        if entry is None or agent is None or not agent.ok:
            return None
        return hold.judge(agent.id, entry, self.app_settings(agent).get("powers"))

    def app_agents(self) -> list[dict]:
        """The application agents approved now, each as agent_by_id gives it
        (G1 item 22's `Config.app_agents()`). Read fresh on every call.
        None is read at all when nothing is approved (no entry in
        appAgentApprovals): the roster and the wake names ask on every poll."""
        if not self.settings_readable() or not self._approval_ids():
            return []
        view = self.app_view()
        out = []
        for agent in view.listing.approved():
            spec = self._app_spec(agent.id, view)
            if spec is not None:
                out.append(spec)
        return out

    def app_agent(self, agent_id: str | None, launched: str | None = None,
                  keep_buffers: bool = False):
        """The appagents.AppAgent `agent_id` as read now, if it is approved
        now (and, with `launched`, was started under the fingerprint it has
        now: G1 item 10), else None. With `keep_buffers` its skill files'
        bytes are kept too, so a launch uses the bytes that were hashed."""
        if not isinstance(agent_id, str) or agent_id not in self._approval_ids():
            return None
        view = self.app_view(keep_buffers_for=agent_id if keep_buffers else None)
        if self._app_spec(agent_id, view) is None:
            return None
        agent = view.listing.get(agent_id)
        if launched is not None:
            import appagents
            if appagents.approval_refusal(agent, self._values.get("appAgentApprovals"),
                                          launched):
                return None
        return agent

    def app_refusal(self, agent_id: str | None, launched: str | None = None) -> str:
        """Why `agent_id` is not an application agent approved now ("" when
        it is), with `launched` the fingerprint a process was started under
        (G1 items 9, 10). Agent Voice's own sentence, for a card or a log."""
        import appagents
        if not isinstance(agent_id, str) or not _AGENT_ID.fullmatch(agent_id):
            return "that is not an agent id"
        view = self.app_view()
        if view.why and not view.listing.agents:
            return view.why
        agent = view.listing.get(agent_id)
        if agent is None:
            return "there is no such application agent"
        clash = _with_clash(agent, self._app_taken(leftover=False)["ids"] - {"main"})
        if clash and clash != agent.problems:
            return clash[0]
        why = appagents.approval_refusal(agent, self._values.get("appAgentApprovals"), launched)
        if why:
            return _home_reason(why, view)
        if self._app_spec(agent_id, view) is not None:
            return ""
        held = self.app_hold(agent, view.entries.get(agent_id))
        return (held.why if held is not None and not held.ok else "") or "it is not approved"

    def app_ids(self) -> tuple[frozenset, frozenset]:
        """(`apps`, `held`) for crew_links (G1 item 16), read now: the ids of
        application agents approved now, and every other id an application
        agent claims -- a folder present but not approved for any reason, or
        an approval entry whose agent is not approved now. Ids only, each a
        valid agent id, so the Crew never closes on a stray folder name."""
        apps, held, why = self.app_state()
        return (apps, held) if not why else (frozenset(), _Unjudged(why))

    def app_state(self) -> tuple[frozenset, frozenset, str]:
        """(`apps`, `held`, why): app_ids with the reason, "" when the ids
        could be judged. When they could not (the manifests folder or
        voiceAgents cannot be read) both sets are empty and `why` says why:
        every crew decision then closes (crew(); app_ids hands crew_links a
        `held` it refuses). Comparable, so the sweep can key a cache on it."""
        if not self.settings_readable():
            return frozenset(), frozenset(), ""
        view = self.app_view()
        if not view.judged:
            return frozenset(), frozenset(), (view.why or "the application agents cannot be "
                                              "read, so no crew link is followed")
        apps = frozenset(s["id"] for s in (self._app_spec(a.id, view)
                                           for a in view.listing.approved()) if s)
        present = {a.id for a in view.listing.agents
                   if _AGENT_ID.fullmatch(a.id) and a.id not in APP_RESERVED_IDS}
        present |= self._approval_ids() - set(APP_RESERVED_IDS)
        return apps, frozenset(present - apps), ""

    def app_changes(self, agent_id: str | None) -> list[dict] | None:
        """The declared changes of the application agent `agent_id` approved
        now (G1 item 4), each as the manifest writes it; None when it is not
        one now. For the hook (E2a, E2b)."""
        spec = self._app_spec(agent_id) if isinstance(agent_id, str) else None
        return None if spec is None else json.loads(json.dumps(spec["changes"]))

    def app_exclusions(self, agent_id: str | None) -> dict | None:
        """Whether the application agent `agent_id` approved now has excluded
        paths (G1 items 3, 5): {"on": bool, "ignoreFile": its ignore file's
        absolute path, or ""}. The matcher (E3a) reads that file fresh and it
        can only add. None when it is not one now. Nothing guards by this
        reading: the permission hook never calls it, and reads the same two
        fields from the spec its own gate passed
        (permission_hook.exclusion_refusal), which refuses when there is
        none."""
        spec = self._app_spec(agent_id) if isinstance(agent_id, str) else None
        if spec is None:
            return None
        return {"on": spec["excludedPaths"], "ignoreFile": spec["ignoreFile"]}

    def app_fingerprint(self, agent_id: str | None) -> str:
        """The fingerprint the application agent `agent_id` is approved
        under, made now from its files; "" when it is not approved now (and
        "" never matches anything: G1 item 10)."""
        spec = self._app_spec(agent_id) if isinstance(agent_id, str) else None
        return spec["fingerprint"] if spec else ""

    def app_settings(self, agent) -> dict:
        """What the person chose for the application agent `agent` (an
        appagents.AppAgent read now), as its spec carries it: `why` it may
        not run on them ("" when it may), `rev`, `values`, and `rules` as
        {rule: value}. Read from disk on every call, never through the
        daemon's cache: the file changes with no setting changing."""
        if agent.page is None:
            return {"why": "", "rev": 0, "values": {}, "rules": {}, "powers": {}}
        import appsettings
        import hold
        got = appsettings.read(agent.id, agent.page, (agent.parts or {}).get("settings", ""))
        if got.state != "ok":
            return {"why": got.why or "its choices cannot be used", "rev": got.rev,
                    "values": {}, "rules": {}, "told": "", "powers": None}
        return {"why": "", "rev": got.rev, "values": got.values, "rules": got.rules,
                "told": appsettings.told(agent.page, got), "powers": hold.powers(agent.page, got)}

    def caller_refusal(self, word: str | None, target: str = "") -> str:
        """Why `word` is not a caller an application agent may be launched
        for ("" when it is: G1 item 9): the person (PERSON_CALLER), the main
        agent, or a voice agent agent_by_id finds now. An application agent
        is never a caller (no chains), and a word naming nobody is refused,
        never read as Ask. Settings that cannot be read refuse every word."""
        if not self.settings_readable():
            return "the settings can't be read, so who is asking cannot be checked"
        if word == PERSON_CALLER or word == "main":
            return ""
        import callerword
        who = callerword.parse(word)
        if who is not None and who[1]:
            # An application agent asking `target` for someone (section 7 of
            # the app agents v2 contract): judged by the one function. With no
            # target it can't be, and is refused.
            import crew_links
            return crew_links.asks_refusal(self.crew(), crew_links.Ask(*who, target),
                                           self)[0].rstrip(".")
        if not isinstance(word, str) or not _AGENT_ID.fullmatch(word):
            return "the caller is not the person or an agent id"
        if word in APP_RESERVED_IDS:
            # "you", "person", "communal", "guide": words that read as the
            # person or as Communal elsewhere (G1 item 1), never a caller,
            # even when a voice agent's id is spelled so.
            return f"the caller word {word} is reserved, and names no caller"
        spec = self.agent_by_id(word)
        if spec is None:
            return f"the caller {word} is no agent here now"
        if spec.get("kind") == "app":
            return f"the caller {word} is an application agent, and those start nothing"
        return ""

    def caller_known(self, word: str | None) -> bool:
        """caller_refusal(word) == ""."""
        return self.caller_refusal(word) == ""

    def app_report(self, page: bool = False) -> dict:
        """`agentvoice app list --json [--page]`: the shape G1 item 6 froze,
        with format 2's keys beside it (appreport)."""
        return _app_report(self, page)

    # --- running them (E4a) ---------------------------------------------------------

    def listened_agents(self) -> list[dict]:
        """Every extra agent whose wake phrase the wake engine listens for
        (G1 item 24): the voice agents that are switched on with `listen`
        on, then the application agents approved now with `listen` on, each
        {"id", "name" (its wake phrase), "label", "kind"}. Never the main
        agent, which is always listened for and is not here at all. A phrase
        a voice agent holds is never an application agent's (appagents
        refuses it), and none is here twice.

        Read on every call: an application agent's approval comes from its
        files, so one edited since is gone on the next call with no setting
        moved (the daemon reads through its stamp-keyed cache: use_app_cache)."""
        out = [{"id": s["id"], "name": s["name"], "label": s["label"], "kind": "voice"}
               for s in self.agents() if s.get("listen", True) is True]
        seen = {a["name"] for a in out}
        for s in self.app_agents():
            if s.get("listen") is True and s["name"] not in seen:
                seen.add(s["name"])
                out.append({"id": s["id"], "name": s["name"], "label": s["label"],
                            "kind": "app"})
        return out

    def app_typing_refusal(self, target: str = "") -> str:
        """Why a typed line to an application agent is not taken now, "" when
        it is (G1 item 14, its interim rule (ii)). The typed folder and
        `agentvoice type` are guarded by the permission hook's text match, and
        an agent on a backend with no hook never reaches that match: it could
        type to an application agent as the person. So while any agent that
        runs here is on such a backend, a typed line to an application agent
        is refused and this says why; speaking to it still works. An
        application agent on Antigravity is such a backend too, but runs in a
        closed box that nothing here can be typed from (the person's yes of
        2026-12-29; bench/app-agents/test_agy_box_real.py shows it). So it
        counts only while that box is not known to work here, and never for a
        line to itself (`target`): it gains nothing by asking itself. A voice
        agent or the main agent on Antigravity has no box and always counts.
        Until the popup check (item 14 (i), with click to talk) exists."""
        if not self.settings_readable():
            return ("the settings can't be read, so whether every agent here has the permission "
                    "hook cannot be told; type to it once they can")
        from adapters import main_program
        unguarded = []
        main = "endpoint" if self.main_endpoint() is not None else (
            main_program(self.get_str("mainProgram")) or "")
        if main and main not in HOOKED_PROGRAMS:
            unguarded.append(("the main agent", main))
        for s in self._agents()[0]:
            if s.get("agent") and s.get("agent") not in HOOKED_PROGRAMS:
                unguarded.append((s["label"], s["agent"]))
        for s in self.app_agents():
            if s["id"] != target and s["agent"] and s["agent"] not in HOOKED_PROGRAMS:
                import appagents
                # Any other runs nowhere.
                if appagents.is_focused(s["agent"]) and not appagents.is_boxed(s["agent"]):
                    unguarded.append((s["label"], s["agent"]))
        if not unguarded:
            return ""
        who, program = unguarded[0]
        from agentfs import PROGRAM_LABELS
        if PROGRAM_LABELS.get(program) == "Antigravity":
            program = "Antigravity"
        more = f" (and {len(unguarded) - 1} more)" if len(unguarded) > 1 else ""
        return (f"typing to an application agent is off while {who}{more} runs on {program}, "
                f"which has no permission hook and could type to it as you; speak to it "
                f"instead, or move that agent to Claude Code")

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
        from speech_text import command_mode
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


# --- application agents (E1b) -------------------------------------------------------

#: The caller word for the person (G1 item 9): `=` is outside an agent id's
#: letters, so no agent id can spell it.
PERSON_CALLER = "=person"

#: The permission levels, lowest first: a grant is the asked level or lower.
_LEVELS = ("ask", "edits", "trusted")

#: Ids no manifest may take (appagents.RESERVED_IDS, which a test holds
#: equal): runtime.RESERVED_IDS plus the words that read as the person or as
#: Communal. None is ever an application agent's, so none is ever claimed,
#: revoked, or accepted as a caller word (but "main", the main agent).
APP_RESERVED_IDS = ("main", "guide", "person", "communal", "you")


class AppView:
    """One reading of the application agents: the appagents.Listing, why
    there are none at all ("" when the folder was listed), the Claude Code
    settings folder they were fingerprinted with (None when it could not be
    told, and `home_why` says why), and the approval entries by id (ids given
    twice left out: they approve nothing). `judged` is False when which ids
    the application agents hold could not be told at all (the folder or
    voiceAgents could not be read): then every crew decision closes.

    A plain class rather than a dataclass: the permission hook imports this
    module on every tool call, and `dataclasses` costs it milliseconds there
    (G1 amendment 7)."""
    __slots__ = ("listing", "why", "home", "home_why", "entries", "judged")

    def __init__(self, listing, why: str, home: Path | None, home_why: str, entries: dict,
                 judged: bool = True) -> None:
        self.listing, self.why, self.home, self.home_why = listing, why, home, home_why
        self.entries, self.judged = entries, judged

    def __repr__(self) -> str:
        return f"AppView(why={self.why!r}, home={self.home!r}, judged={self.judged})"


class _Unjudged:
    """A `held` crew_links refuses (it is no list of ids), carrying why the
    application agents could not be read: what app_ids hands a caller that
    has no other way to say "closed" (cli_crew's check_write)."""
    __slots__ = ("why",)

    def __init__(self, why: str) -> None:
        self.why = why

    def __eq__(self, other) -> bool:
        return isinstance(other, _Unjudged) and other.why == self.why

    def __hash__(self) -> int:
        return hash(("unjudged", self.why))

    def __repr__(self) -> str:
        return f"<application agents not read: {self.why}>"


def _oww_phrases(model: str) -> set[str]:
    """The wake phrases an openWakeWord `owwModel` is said as: its name with
    "_" as spaces, and, for one given as an .onnx path, the file stem as
    verifier.resolve_model keys it, with and without a bundled model's
    version suffix ("hey_jarvis_v0.1")."""
    model = (model or "").strip()
    if not model:
        return set()
    stems = {model}
    if model.endswith(".onnx"):
        stems = {Path(model).stem}
    stems |= {re.sub(r"_v\d+(\.\d+)*$", "", s) for s in stems}
    return {" ".join(s.replace("_", " ").lower().split()) for s in stems} - {""}


def app_agents_dir() -> Path:
    """$XDG_CONFIG_HOME/agentvoice/app-agents (G1 item 2), the folder
    appagents.manifests_dir() names. Here so the cheap name lookups
    (app_claimed, in every listing) need not import appagents."""
    import paths
    return paths.CONFIG_DIR / "app-agents"


def _fingerprint_key() -> bytes | None:
    """The fingerprint key (tooldetect.tool_key) when one exists, else None,
    which approves nothing. Never made here: reading the settings must write
    nothing, and with no key no approval can hold anyway. `agentvoice app
    list` makes it, so the tab can show a fingerprint to approve."""
    import tooldetect
    try:
        if not tooldetect._key_path().exists():
            return None
    except (OSError, AttributeError):
        return None
    return tooldetect.tool_key()


# --- the daemon's cache of the application agents (G1 item 10 (ii), amendment 7) ---
#
# Every listing the daemon makes asks which application agents are approved:
# the wake roster, each prompt's roster, the personas, the published state,
# every poll. Hashing every file of every agent each time measured past the
# 5 ms G1 item 10 allows, so the daemon -- and only the daemon -- reads
# through this cache, keyed by the stamps (size, times, inode) of every
# entry in the manifests folder and in each installed skill's folder, the
# approvals as written, what the voice agents hold, the fingerprint key and
# the Claude Code settings folder. A stamp that moves reads everything
# again. The hook and the servers' gate never switch it on, so they always
# hash; a launch never reads through it (it asks for the buffers). Entries
# are also read again every APP_CACHE_MAX_S whatever the stamps say: a skill
# of the same name appearing in another skills folder moves no stamp here.

APP_CACHE_MAX_S = 30.0
#: The most entries stamped under the manifests folder or one skill folder;
#: past it nothing is cached (every read hashes, as without the cache).
_STAMP_ENTRIES_MAX = 4096
_APP_CACHE: dict = {"on": False, "key": None, "view": None, "at": 0.0,
                    "home": None, "home_at": 0.0}


def use_app_cache(on: bool = True) -> None:
    """Switch the daemon's stamp-keyed cache of the application agents on
    (wake_listen.main, the daemon's own process) or off. Off by default, so
    every other process -- the permission hook, the crew and desktop
    servers, the CLI -- hashes on every read (G1 item 10)."""
    _APP_CACHE.update(on=bool(on), key=None, view=None, at=0.0, home=None, home_at=0.0)


def _tree_stamp(root, limit: int = _STAMP_ENTRIES_MAX):
    """(path, mode, inode, size, mtime_ns, ctime_ns) for `root` and every
    entry under it, never following a link, sorted; None when it cannot all
    be stamped (too many entries, an error other than not being there)."""
    out = []
    todo = [str(root)]
    try:
        st = os.lstat(todo[0])
    except FileNotFoundError:
        return (("absent", str(root)),)
    except OSError:
        return None
    out.append((todo[0], st.st_mode, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns))
    if not stat.S_ISDIR(st.st_mode):
        return tuple(out)
    while todo:
        here = todo.pop()
        try:
            with os.scandir(here) as it:
                for e in it:
                    if len(out) > limit:
                        return None
                    s = e.stat(follow_symlinks=False)
                    out.append((e.path, s.st_mode, s.st_ino, s.st_size, s.st_mtime_ns,
                                s.st_ctime_ns))
                    if stat.S_ISDIR(s.st_mode):
                        todo.append(e.path)
        except OSError:
            return None
    return tuple(sorted(out))


def _app_cache_key(approvals, taken, key):
    """The stamp the cache is keyed by, or None when one cannot be made
    (then nothing is cached and the read hashes)."""
    try:
        import hashlib
        tree = _tree_stamp(app_agents_dir())
        if tree is None:
            return None
        skills = []
        view = _APP_CACHE["view"]
        if view is not None:
            for agent in view.listing.agents:
                for sk in getattr(agent, "skills", ()):
                    if getattr(sk, "folder", ""):
                        got = _tree_stamp(sk.folder)
                        if got is None:
                            return None
                        skills.append(got)
        return (json.dumps(approvals, sort_keys=True, default=str),
                json.dumps(taken, sort_keys=True, default=str),
                hashlib.sha256(key).hexdigest() if key else "",
                os.environ.get("CLAUDE_CONFIG_DIR", ""), os.environ.get("PATH", ""),
                os.environ.get("HOME", ""), tree, tuple(skills))
    except Exception:  # noqa: BLE001 -- no stamp is no cache, never a stale answer
        return None


def _app_cache_get(stamp):
    if stamp is None or _APP_CACHE["key"] != stamp:
        return None
    if time.monotonic() - _APP_CACHE["at"] >= APP_CACHE_MAX_S:
        return None
    return _APP_CACHE["view"]


def _app_cache_put(stamp, view) -> None:
    if stamp is None:
        return
    _APP_CACHE.update(key=stamp, view=view, at=time.monotonic())


def _claude_home_now(cached: bool) -> tuple[Path | None, str]:
    """resolve_claude_home(), its folder made real (so switching account
    behind a link to it changes the fingerprint and lapses every approval:
    G1 item 3). With `cached` (the daemon's cache), the answer of the last
    APP_CACHE_MAX_S: Omarchy's helper is a process, and every listing would
    run it. A launch never uses that: it resolves again and pins the
    account (app_launch_env)."""
    if cached and _APP_CACHE["home"] is not None \
            and time.monotonic() - _APP_CACHE["home_at"] < APP_CACHE_MAX_S:
        return _APP_CACHE["home"]
    home, home_why = resolve_claude_home()
    if home is not None:
        home = Path(os.path.realpath(home))
    if cached:
        _APP_CACHE.update(home=(home, home_why), home_at=time.monotonic())
    return home, home_why


#: Where a revoked or removed application agent's own folder in the agents'
#: folders (its notes) goes (G1, the person's follow-up of 2026-12-21):
#: AGENTS_DIR/.trash/<id>-<YYYY-MM-DDTHHMMSS>/, moved there whole by a
#: rename on the same filesystem, never deleted and never emptied by Agent
#: Voice. The voice agents' trash is the same folder; their entries are
#: named <id>-<19 digits> (agentfs._TRASHED), so neither is taken for the
#: other. No agent reads, writes, lists or searches it, at any level
#: (permission_hook.trash_refusal); only the person puts a folder back, by
#: hand (docs/app-agents/running.md).
APP_TRASH = ".trash"
#: The most names tried for one move: `<id>-<time>`, then `-2` and up.
APP_TRASH_TRIES = 50


def app_trash_dir() -> Path:
    import paths
    return paths.AGENTS_DIR / APP_TRASH


def trash_app_folder(agent_id: str) -> tuple[str, str]:
    """Move `agent_id`'s folder in the agents' folders into the trash, once
    a revoke has dropped its approval, so an agent of that id approved
    later starts with a fresh, empty folder and inherits none of its notes.
    Returns (the name it now has in the trash, why it was not moved): ("",
    "") when there is no folder to move, (name, "") when moved, ("", why)
    when it could not be, in which case it stays where it is and a later
    approval of that id is refused as a leftover (Config._leftover_ids)
    until the person moves it.

    The agents' folder is opened once without following a link; the agent's
    folder and the trash are opened from it the same way, so a link (to
    anywhere) is never followed and never moved, and the folder that is
    moved is the one that was looked at: renameat2 with RENAME_NOREPLACE,
    which never replaces anything, fails where it is missing, and fails
    rather than copy across filesystems; after it the moved entry must be
    that very folder (device and inode). A name already taken (two moves in
    one second, or one the person made) gets the next free `-N`. Called
    under the revoke lock."""
    import paths
    if not isinstance(agent_id, str) or not _AGENT_ID.fullmatch(agent_id):
        return "", "it is not an agent id"
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
    root_fd = agent_fd = trash_fd = None
    try:
        try:
            root_fd = os.open(str(paths.AGENTS_DIR), flags)
        except FileNotFoundError:
            return "", ""
        except OSError as e:
            return "", f"the agents' folders cannot be opened ({e.strerror or 'not a real folder'})"
        try:
            agent_fd = os.open(agent_id, flags, dir_fd=root_fd)
        except FileNotFoundError:
            return "", ""
        except OSError as e:
            if e.errno in (errno.ELOOP, errno.ENOTDIR):
                return "", ""               # a link or a file is nobody's folder
            return "", f"its folder cannot be opened ({e.strerror})"
        opened = os.fstat(agent_fd)
        if not stat.S_ISDIR(opened.st_mode) or opened.st_uid != os.getuid():
            return "", "its folder is not one of this account's"
        if _renameat2_fn() is None:
            return "", "this system has no renameat2 (glibc 2.28 or newer), so it cannot be moved safely"
        try:
            os.mkdir(APP_TRASH, 0o700, dir_fd=root_fd)
        except FileExistsError:
            pass
        except OSError as e:
            return "", f"the trash cannot be made ({e.strerror})"
        try:
            trash_fd = os.open(APP_TRASH, flags, dir_fd=root_fd)
        except OSError:
            return "", "the trash is not a real folder (a link or a file)"
        stamp = time.strftime("%Y-%m-%dT%H%M%S")
        name = ""
        for n in range(1, APP_TRASH_TRIES + 1):
            name = f"{agent_id}-{stamp}" if n == 1 else f"{agent_id}-{stamp}-{n}"
            now = os.stat(agent_id, dir_fd=root_fd, follow_symlinks=False)
            if (now.st_dev, now.st_ino) != (opened.st_dev, opened.st_ino):
                return "", "it was replaced while it was being moved"
            try:
                _renameat2(root_fd, agent_id, trash_fd, name)
                break
            except FileExistsError:
                continue
            except OSError as e:
                if e.errno == errno.EXDEV:
                    return "", "the trash is on another filesystem, and it is never copied"
                return "", f"it could not be moved ({e.strerror})"
        else:
            return "", "no free name for it in the trash"
        # After the move (G1 round 1): the trash must still be the folder at
        # its own place, and what was moved the folder that was checked. A
        # trash renamed away while this ran would have taken it out of the
        # agents' folders, and a folder swapped in at the last moment is not
        # the one that was judged: either is put back where it was, and the
        # move refused.
        why = ""
        try:
            moved = os.stat(name, dir_fd=trash_fd, follow_symlinks=False)
            if (moved.st_dev, moved.st_ino) != (opened.st_dev, opened.st_ino):
                why = "what was moved is not the folder that was checked (it was replaced while this ran)"
            held = os.fstat(trash_fd)
            here = os.stat(APP_TRASH, dir_fd=root_fd, follow_symlinks=False)
            if not why and (here.st_dev, here.st_ino) != (held.st_dev, held.st_ino):
                why = "the trash was moved away while this ran"
        except OSError:
            why = why or "the trash was moved away while this ran"
        if why:
            try:
                _renameat2(trash_fd, name, root_fd, agent_id)
            except OSError as e:
                return "", (f"{why}, and putting it back failed ({e.strerror or type(e).__name__}): "
                            f"it is {name} in what was the trash")
            return "", f"{why}, so it was put back"
        return name, ""
    except OSError as e:
        return "", f"it could not be moved ({e.strerror or type(e).__name__})"
    finally:
        for fd in (root_fd, agent_fd, trash_fd):
            if fd is not None:
                os.close(fd)


def _folder_has_entries() -> bool:
    """Whether the manifests folder holds anything but hidden entries (the
    trash). No folder is False; one that cannot be listed is True, so it is
    read properly and its reason given."""
    try:
        with os.scandir(app_agents_dir()) as it:
            return any(not e.name.startswith(".") for e in it)
    except (FileNotFoundError, NotADirectoryError):
        return False
    except OSError:
        return True


def _manifest_state(agent_id: str) -> str:
    """"present", "absent" or "unknown" (the folder cannot be looked in):
    the manifests folder's entry named `agent_id`, never followed."""
    try:
        os.lstat(app_agents_dir() / agent_id)
        return "present"
    except (FileNotFoundError, NotADirectoryError):
        return "absent"
    except (OSError, ValueError):
        return "unknown"


def _manifest_present(agent_id: str) -> bool:
    """Whether the manifests folder has an entry named `agent_id`: a name
    lookup, never followed (a link is present). Not there, or no folder at
    all, is False; a folder that cannot be looked in is True, so an id it
    may hold is treated as claimed."""
    try:
        os.lstat(app_agents_dir() / agent_id)
        return True
    except (FileNotFoundError, NotADirectoryError):
        return False
    except (OSError, ValueError):
        return True


def _approval_entries(approvals) -> dict:
    """{id: entry} from `appAgentApprovals`, leaving out every id given
    twice (neither counts, as appagents reads it)."""
    if not isinstance(approvals, list):
        return {}
    out, twice = {}, set()
    for e in approvals:
        if isinstance(e, dict) and isinstance(e.get("id"), str):
            if e["id"] in out:
                twice.add(e["id"])
            out[e["id"]] = e
    return {k: v for k, v in out.items() if k not in twice}


def _granted_level(entry: dict, asked: str) -> str:
    """The level the person granted (G1 item 2): the entry's, never above
    the asked one; missing or unreadable is "ask"."""
    got = entry.get("level")
    if got not in _LEVELS or asked not in _LEVELS:
        return "ask"
    return _LEVELS[min(_LEVELS.index(got), _LEVELS.index(asked))]


def _person_choice(entry: dict, key: str, suggested, ok) -> str:
    """The person's program, model or effort for an application agent (G1
    item 8): theirs when it is plainly one, the manifest's suggestion when
    they chose none (missing or ""), and "" when they wrote something that
    cannot be read -- for a program that is no program, which refuses it."""
    raw = entry.get(key)
    if raw is None or raw == "":
        return suggested if isinstance(suggested, str) and ok(suggested) else ""
    return raw if isinstance(raw, str) and ok(raw) else ""


def _suggested_for(suggest: dict, program: str) -> dict:
    """The manifest's suggested model and effort when they are for
    `program`; nothing once the person chose another. A Claude model's name
    means nothing to Antigravity, whose turn would fail on it."""
    named = suggest.get("program")
    return suggest if not named or named == program else {}


#: A pinned definition in an approval's `detected` (G1 item 2): written as
#: the switch writes it ("on:<fingerprint>") or bare.
_BARE_FP = re.compile(r"[0-9a-f]{32}")


def _app_pins(entry: dict, tools) -> dict[str, str]:
    """{tool id: "on:<fingerprint>" or "off"} for every found tool
    (`mcp:`/`cli:`) the manifest names, from the approval's `detected` pins;
    a tool it names with no readable pin is off, and a pin for a tool it does
    not name is not here at all (G1 item 22, row 15)."""
    raw = entry.get("detected")
    raw = raw if isinstance(raw, dict) else {}
    out = {}
    for tool in tools:
        if not (isinstance(tool, str) and DETECTED_KEY.fullmatch(tool)):
            continue
        pin = raw.get(tool)
        if isinstance(pin, str) and _BARE_FP.fullmatch(pin):
            pin = "on:" + pin
        out[tool] = pin if isinstance(pin, str) and APPROVAL.fullmatch(pin) else "off"
    return out


def _app_spec_from(agent, entry: dict, home: Path, settings: dict) -> dict:
    """The spec agent_by_id gives for an approved application agent (G1 item
    22): every key the hook, the crew server and the per-agent accessors
    read, the voice-only ones empty, plus what only an application agent
    has. Built from the manifest as read for the fingerprint, never from a
    second read of the file."""
    m = agent.manifest
    suggest = m.get("model") if isinstance(m.get("model"), dict) else {}
    tools = list(m.get("tools") or [])
    named = [s["name"] for s in m.get("skills", [])]
    excluded = m.get("excludedPaths")
    ignore = excluded.get("ignoreFile") if isinstance(excluded, dict) else None
    switch = {"desktop": "desktop" in tools, "browser": "browser" in tools,
              "omarchySkill": "omarchy" in named, "agentvoiceSkill": "agentvoice" in named}
    phrase = " ".join(str(m["wakePhrase"]).lower().split())
    import appagents
    program = _person_choice(entry, "program", suggest.get("program"),
                             lambda v: bool(_PROGRAM.fullmatch(v)))
    suggest = _suggested_for(suggest, program)
    told = settings.pop("told", "")
    settings.pop("powers", None)
    return {
        "kind": "app",
        "id": agent.id,
        "name": phrase,
        "label": display_name(m.get("name"), phrase),
        "agent": program,
        "model": _person_choice(entry, "model", suggest.get("model"),
                                lambda v: bool(_MODEL_NAME.fullmatch(v))),
        "effort": _person_choice(entry, "effort", suggest.get("effort"),
                                 lambda v: v in EFFORT_LEVELS),
        # A focused program (Antigravity) runs it at Ask whatever was granted.
        "level": appagents.level_on(program, _granted_level(entry, m.get("level"))),
        "projectDir": "",
        # The built-in switches, from what the manifest names: on or off,
        # never "inherit" (nothing global reaches it).
        "tools": {k: ("on" if v else "off") for k, v in switch.items()},
        "detected": _app_pins(entry, tools),
        # Worked out when asked, by skills_off_for: everything not named.
        "skillsOff": None,
        "notesWrite": "allow" if m.get("notes") == "write" else "deny",
        "collaboration": "off",
        "acceptsWork": True,
        "chatSearch": "off",
        "speakWhenDone": False,
        "listen": listen_choice(entry, "listen"),
        "resume": True,
        "idleTimeoutS": IDLE_TIMEOUT_DEFAULT,
        "workTimeoutS": WORK_TIMEOUT_DEFAULT,
        "extraArgs": None,
        "endpoint": None,
        "voice": "",
        "speed": 0,
        "narration": "",
        # And, after them, what the person chose on its settings page: by
        # file, never argv (each adapter's preamble).
        "instructions": agent.instructions + (f"\n\n{told}" if told else ""),
        # What only an application agent has.
        "fingerprint": agent.fingerprint,
        "job": m.get("job", ""),
        "appTools": tools,
        "skills": named,
        "changes": json.loads(json.dumps(m.get("changes", []))),
        "reply": json.loads(json.dumps(m.get("reply", {}))),
        "notes": m.get("notes", "none"),
        "excludedPaths": isinstance(excluded, dict),
        "ignoreFile": str(agent.folder / ignore) if isinstance(ignore, str) and ignore else "",
        # The bytes of it the approval covers (format 2; "" for format 1,
        # whose fingerprint never did).
        "ignoreSha": appagents._sha(agent.ignore_bytes) if ignore and agent.format == 2 else "",
        "askedLevel": m.get("level", "ask"),
        # Format 2 (the app agents v2 contract): its choices as read for this
        # very spec, whom it may ask, and what it may watch.
        "format": agent.format,
        "settings": settings,
        "page": agent.page,
        "asks": list(m.get("asks", [])),
        "watches": json.loads(json.dumps(m["watches"])) if "watches" in m else None,
        # What Claude Code also reads beside the approved files, as the
        # person accepted it on its card (G1 item 26 part 4): the digest of
        # the sentence they were shown (also_loads_digest), "" when none.
        "alsoLoadsAccepted": _accepted_digest(entry),
        # The Claude Code settings folder it was read and fingerprinted
        # with (real path), and the real folder of each `installed` skill
        # it names, as fingerprinted: what skills_off_for keeps on.
        "claudeHome": str(home),
        # E1a's own real path (appagents._read_skill resolved it once and
        # opened it without following a link), never resolved again here.
        "skillFolders": {sk.name: sk.folder for sk in agent.skills
                         if sk.source == "installed" and sk.folder},
    }


def _app_skills_off(spec: dict) -> frozenset[str] | None:
    """Every name of every skill its program's CLI finds by itself, where
    that CLI looks -- the Claude Code settings folder the agent was read
    with (`claudeHome`), never ~/.claude by default -- except the
    `installed` skills the manifest names, kept on only as the folder that
    was fingerprinted (G1 items 3, 22 row 16). So a skill named `own` or
    `builtin` keeps no native skill of that name on, and a native skill
    that shares a name with a kept one switches the name off for both (one
    name is one switch: closed). None when they cannot all be listed (then
    every one is off)."""
    try:
        import skillscan
        home = spec.get("claudeHome")
        program = spec.get("agent") or ""
        family = skillscan.FAMILY.get(program)
        if not home:
            return None
        if family is None:
            return frozenset()
        named = dict(spec.get("skillFolders") or {})
        kept = set(named.values())
        off: set[str] = set()
        for src, name, folder, plugin in skillscan._places(skillscan.roots(Path(home)),
                                                           strict=True):
            if skillscan.SOURCES[src]["family"] != family:
                continue
            real = os.path.realpath(folder)
            if name in named and real != named[name]:
                # The installed skill it names resolves somewhere else now
                # than where it was fingerprinted (a link retargeted since):
                # what would load is not what was approved. Not known.
                return None
            if real in kept:
                continue
            off |= skillscan._aliases(name, folder, plugin)
        return frozenset(n for n in off if SKILL_REF.fullmatch(n))
    except Exception:  # noqa: BLE001 -- not knowing switches everything off
        return None


# --- which Claude Code settings folder (G1 item 3, amendment 1) ---------------------

#: Dispatchers Agent Voice knows: a `claude` on PATH whose whole file is
#: exactly this script (with or without one final newline), and the helper it asks for the
#: account's settings folder when CLAUDE_CONFIG_DIR is unset. Omarchy's is
#: `omarchy-agent-account-exec claude`, which asks
#: `omarchy-agent-account-home claude`: nothing printed (exit 0) is the
#: primary account, the default folder.
KNOWN_DISPATCHERS = (
    (b'#!/bin/bash\nexec omarchy-agent-account-exec claude "$@"',
     ("omarchy-agent-account-home", "claude")),
)
#: Where a real Claude Code CLI that is a script lives: inside its npm
#: package (an npm install's bin link resolves to its cli.js). Any other
#: script -- whatever runs it -- may pick its own settings folder.
_CLI_PACKAGE = "/node_modules/@anthropic-ai/claude-code/"
#: The most of the `claude` file read to tell what it is; a known
#: dispatcher is far smaller, and a larger script is no known one.
_CLAUDE_READ_MAX = 64 * 1024
HELPER_TIMEOUT_S = 5
_CANNOT_TELL = ("cannot tell which Claude Code settings folder it would use; "
                "set CLAUDE_CONFIG_DIR")


def resolve_claude_home(env=None) -> tuple[Path | None, str]:
    """Claude Code's settings folder as the daemon's `claude` would use it,
    and "" -- or None and the reason it cannot be told (G1 item 3 with
    amendment 1). In this order: CLAUDE_CONFIG_DIR from the environment
    (absolute, or refused); when the `claude` first on PATH is a dispatcher
    Agent Voice knows, the folder its helper prints, the default
    `~/.claude` when it prints nothing and exits 0, and refused when it
    fails; when that `claude` is some other script, refused; else the
    default. Never raises; asked again on every read."""
    try:
        return _resolve_claude_home(os.environ if env is None else env)
    except Exception as e:  # noqa: BLE001 -- not knowing refuses
        return None, f"{_CANNOT_TELL} ({type(e).__name__})"


def claude_home(env=None) -> Path | None:
    """resolve_claude_home's folder, or None."""
    return resolve_claude_home(env)[0]


def _home_reason(why: str, view: AppView) -> str:
    """appagents says only that the settings folder could not be told; the
    resolver knows why (a helper that failed, a wrapper it does not know),
    and that is what the person can act on."""
    if view.home is None and view.home_why and _CANNOT_TELL in why:
        return why.replace(_CANNOT_TELL, view.home_why)
    return why


def _absolute(text: str, what: str) -> tuple[Path | None, str]:
    if "\n" in text or "\x00" in text or not os.path.isabs(text):
        return None, f"{what} is not one absolute path; {_CANNOT_TELL}"
    return Path(text), ""


def _package_entry(real: str, data: bytes) -> bool:
    """Whether `real` (the resolved `claude`) is exactly the entry point
    Claude Code's npm package names for `claude` in its package.json `bin`,
    run by node. Any other file in the package -- a wrapper script beside
    it that may pick another settings folder -- is not."""
    marker = _CLI_PACKAGE.rstrip("/")
    norm = real.replace(os.sep, "/")
    at = norm.find(marker + "/")
    if at < 0 or not data.startswith(b"#!"):
        return False
    words = data.split(b"\n", 1)[0][2:].decode("utf-8", "replace").split()
    words = words[1:] if words and os.path.basename(words[0]) == "env" else words[:1]
    words = [w for w in words if not w.startswith("-")]
    if not words or os.path.basename(words[0]) != "node":
        return False
    root = norm[:at + len(marker)]
    raw, _why = _read_claude(root + "/package.json", follow=False)
    if raw is None or len(raw) > _CLAUDE_READ_MAX:
        return False
    try:
        pkg = json.loads(raw)
    except (ValueError, RecursionError):
        return False
    if not isinstance(pkg, dict) or pkg.get("name") != "@anthropic-ai/claude-code":
        return False
    # Only `bin` as an object naming `claude`: npm's string shorthand
    # declares a command named after the unscoped package (`claude-code`).
    bin_ = pkg.get("bin")
    entry = bin_.get("claude") if isinstance(bin_, dict) else None
    if not isinstance(entry, str) or not entry:
        return False
    return os.path.normpath(os.path.join(root, entry)) == norm


def _read_claude(path: str, follow: bool = True) -> tuple[bytes | None, str]:
    """The `claude` file's bytes (its first _CLAUDE_READ_MAX and one more),
    or None and why not. Opened without blocking and only if it is a
    regular file: a FIFO or a device there would hang the read."""
    import stat
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | getattr(os, "O_CLOEXEC", 0)
                     | (0 if follow else getattr(os, "O_NOFOLLOW", 0)))
    except OSError as e:
        return None, f"cannot be read ({e.strerror})"
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return None, "is not a regular file"
        chunks, left = [], _CLAUDE_READ_MAX + 1
        while left > 0:
            chunk = os.read(fd, left)
            if not chunk:
                break
            chunks.append(chunk)
            left -= len(chunk)
        return b"".join(chunks), ""
    except OSError as e:
        return None, f"cannot be read ({e.strerror})"
    finally:
        os.close(fd)


def _resolve_claude_home(env) -> tuple[Path | None, str]:
    import shutil
    import subprocess
    conf = env.get("CLAUDE_CONFIG_DIR")
    if conf:
        return _absolute(conf, "CLAUDE_CONFIG_DIR")
    home = env.get("HOME") or str(Path.home())
    if not os.path.isabs(home):
        return None, f"HOME is not an absolute path; {_CANNOT_TELL}"
    default = Path(home) / ".claude"
    search = env.get("PATH", "")
    found = shutil.which("claude", path=search)
    if found is None:
        return default, ""
    real = os.path.realpath(found)
    data, why = _read_claude(real)
    if data is None:
        return None, f"the claude command at {found} {why}; {_CANNOT_TELL}"
    if data.startswith(b"\x7fELF"):
        return default, ""
    for script, helper in KNOWN_DISPATCHERS:
        if data in (script, script + b"\n"):
            break
    else:
        if _package_entry(real, data):
            return default, ""
        return None, (f"the claude command at {found} is not one Agent Voice knows (not the "
                      f"Claude Code program, nor a dispatcher it knows), and it may pick its "
                      f"own settings folder; {_CANNOT_TELL}")
    exe = shutil.which(helper[0], path=search)
    if exe is None:
        return None, f"the Claude Code account helper {helper[0]} is not on PATH; {_CANNOT_TELL}"
    try:
        done = subprocess.run([exe, *helper[1:]], env=dict(env), stdin=subprocess.DEVNULL,
                              capture_output=True, timeout=HELPER_TIMEOUT_S, check=False)
    except subprocess.TimeoutExpired:
        return None, f"the Claude Code account helper did not answer in time; {_CANNOT_TELL}"
    except OSError as e:
        return None, f"the Claude Code account helper cannot be run ({e.strerror}); {_CANNOT_TELL}"
    if done.returncode != 0:
        said = done.stderr.decode("utf-8", "replace").strip().splitlines()
        said = "".join(c for c in (said[0] if said else "") if c.isprintable())[:120]
        return None, (f"the Claude Code account helper failed (exit {done.returncode}"
                      f"{': ' + said if said else ''}), so which account would run cannot be told")
    try:
        out = done.stdout.decode("utf-8")
    except UnicodeDecodeError:
        return None, f"the Claude Code account helper printed something unreadable; {_CANNOT_TELL}"
    out = out[:-1] if out.endswith("\n") else out
    if not out.strip():
        # The primary account: deliberate (amendment 1), and then the CLI
        # keeps its default global file, ~/.claude.json.
        return default, ""
    return _absolute(out, "what the Claude Code account helper printed")


# --- launching an application agent (E4a) -----------------------------------------

#: The programs whose every agent here runs under Agent Voice's permission
#: hook, or runs nothing here at all (an endpoint): the ones that cannot type
#: to an application agent past the hook's text match (G1 item 14).
HOOKED_PROGRAMS = ("claude", "endpoint")

#: The files Claude Code reads from a working folder, every folder above it
#: and every folder below it, besides what was approved (G1 item 26,
#: `INSTRUCTION_FILES`; the hook's own list, held equal by a test). Compared
#: without case. `.claude` is a folder.
APP_INSTRUCTION_FILES = ("CLAUDE.md", "CLAUDE.local.md", "AGENTS.md", ".claude", ".mcp.json")
#: The most entries looked at below a working folder before a turn; past it
#: the turn is refused, since what is there cannot all be checked.
INSTRUCTION_SCAN_MAX = 2000


#: Why no application agent starts on this computer (G1, the person's
#: follow-up of 2026-12-21): its hook believes the daemon's word that a
#: turn's init was checked only from a listener pinned by a pidfd
#: (SO_PEERPIDFD, Linux 6.5), so on an older kernel every tool it tried
#: would be refused (permission_hook.NO_PIDFD). The launch is refused
#: instead, saying so, with audit code OLD_KERNEL_CODE; failure.py and
#: collab.py say the same in fixed words, and the tab's card shows it.
OLD_KERNEL = ("this computer's Linux kernel is too old for application agents: they need "
              "Linux 6.5 or newer, which can tell Agent Voice which process answers for "
              "them (SO_PEERPIDFD)")
OLD_KERNEL_CODE = "old-kernel"


def kernel_refusal() -> str:
    """OLD_KERNEL when this kernel gives no pidfd for a socket's other end
    (the hook's own test, permission_hook.pidfd_supported), else ""."""
    try:
        import permission_hook
        return "" if permission_hook.pidfd_supported() else OLD_KERNEL
    except Exception:  # noqa: BLE001 -- what cannot be told is refused
        return OLD_KERNEL


class AppLaunch:
    """What app_launch_check found: `why` "" when the launch may go ahead,
    with the agent's spec (agent_by_id's), its appagents.AppAgent as read
    for this launch (its skills' bytes kept), and the Claude Code settings
    folder its fingerprint was made with. `code`: the refusal's fixed audit
    code (audit.APP_REFUSALS), "not-current" unless said; the check writes
    no audit line itself -- whoever tells someone of the refusal does, once
    (T26 round 2, S1)."""
    __slots__ = ("why", "spec", "agent", "home", "code")

    def __init__(self, why: str, spec: dict | None = None, agent=None,
                 home: Path | None = None, code: str = "") -> None:
        self.why, self.spec, self.agent, self.home = why, spec, agent, home
        self.code = (code or "not-current") if why else ""


def app_launch_check(agent_id, fingerprint, caller, adapter, cfg=None) -> AppLaunch:
    """Whether an application agent may be started now on `adapter` for
    `caller` under `fingerprint`, read fresh (never the daemon's cache), the
    check every launch makes (G1 items 9, 10, 11, 26): the caller is the
    person or an agent here; the agent is approved now, its fingerprint made
    again from its files equals the approved one and the one it is started
    under; the person's choice of program is the adapter's; and the
    adapter's support table enforces every rule this manifest needs, for the
    person or for callers. Never raises: a check that breaks refuses."""
    try:
        return _app_launch_check(agent_id, fingerprint, caller, adapter, cfg)
    except Exception as e:  # noqa: BLE001 -- a launch that cannot be checked is not made
        return AppLaunch(f"whether it may start could not be checked ({type(e).__name__})")


def _app_launch_check(agent_id, fingerprint, caller, adapter, cfg) -> AppLaunch:
    import hmac

    import appagents
    cfg = cfg if cfg is not None else Config()
    if not isinstance(agent_id, str) or not _AGENT_ID.fullmatch(agent_id):
        return AppLaunch("it has no application agent id")
    # G1: a kernel before 6.5 runs no application agent at all; refused here
    # with its own code, rather than started and every tool refused.
    why = kernel_refusal()
    if why:
        return AppLaunch(why, code=OLD_KERNEL_CODE)
    why = cfg.caller_refusal(caller, agent_id)
    if why:
        return AppLaunch(why)
    if not isinstance(fingerprint, str) or not _BARE_FP.fullmatch(fingerprint):
        return AppLaunch("it was not given the approval it is started under")
    # Read now, every file hashed, the skills' bytes kept: never the cache.
    view = cfg.app_view(keep_buffers_for=agent_id)
    spec = cfg._app_spec(agent_id, view)
    agent = view.listing.get(agent_id)
    if spec is None or agent is None:
        return AppLaunch(cfg.app_refusal(agent_id, fingerprint) or "it is not approved now")
    why = appagents.approval_refusal(agent, cfg._values.get("appAgentApprovals"), fingerprint)
    if why:
        return AppLaunch(_home_reason(why, view))
    if not hmac.compare_digest(spec["fingerprint"], fingerprint):
        return AppLaunch("its files are not the ones it was approved and started with; it has "
                         "to be started again")
    program = str(getattr(adapter, "name", "") or "")
    if spec["agent"] != program:
        return AppLaunch(f"it is set to run on {spec['agent'] or 'no program'} now, not "
                         f"{program or 'this program'}")
    why = spec["settings"]["why"]
    if why:
        # The person's choices cannot be used: never on the defaults instead.
        return AppLaunch(why, code="choices")
    import apprules
    why = appagents.rules_refusal(adapter, spec["settings"]["rules"]) \
        or apprules.shell_refusal(cfg, spec)
    if why:
        return AppLaunch(why, code="rule-not-held")
    if program == "claude":
        # G1 item 26 part 4: on Claude Code, only once the person accepted
        # what it also reads beside the approved files, as the card says it
        # now for the folder this launch was read with.
        why = also_loads_refusal(spec, view.home)
        if why:
            return AppLaunch(why, code="not-accepted")
    who = "person" if caller == PERSON_CALLER else "callers"
    if who == "callers" and appagents.is_focused(adapter):
        # Its rules are told, not enforced, so nothing would limit what one
        # agent could have it do for another: the person only, unless they
        # turned on its own switch with the whole warning before them. Then it
        # is judged as for the person, who let them.
        import crew_links
        why = crew_links.anyway(cfg, agent_id)[2]
        if why:
            return AppLaunch(why.rstrip("."), code="focused")
        who = "person"
    why = appagents.backend_refusal(agent.manifest, adapter, who, spec["level"],
                                    program=program)
    if why:
        return AppLaunch(why)
    return AppLaunch("", spec, agent, view.home)


def app_ready_spec(cfg, agent_id, fingerprint, program) -> tuple[dict | None, str]:
    """(the spec of the application agent `agent_id`, started under
    `fingerprint` on `program`, "") when it may go on, or (None, why): not
    approved in that form, set to run on another program now, its choices not usable, or a rule its program does not hold. One
    reading, so what is checked is what is used. For a process already
    running, at each of its calls; a launch asks the same in app_launch_check."""
    import hmac

    import appagents
    spec = cfg.agent_by_id(agent_id)
    if not isinstance(spec, dict) or spec.get("kind") != "app":
        return None, "it is not approved now"
    if not isinstance(fingerprint, str) or not hmac.compare_digest(spec["fingerprint"],
                                                                   fingerprint):
        return None, "its files are not the ones it was started with"
    if spec["agent"] != program:
        return None, "it is set to run on another program now"
    import apprules
    why = spec["settings"]["why"] or appagents.rules_refusal(spec["agent"],
                                                             spec["settings"]["rules"]) \
        or apprules.shell_refusal(cfg, spec)
    return (None, why) if why else (spec, "")


def _audit_app_refused(agent_id, caller, code: str) -> None:
    """One audit line (kind app_refused) for an application agent Agent
    Voice stopped (G1 item 26, T26): its id, who asked ("you" for the
    person) and a fixed code from audit.APP_REFUSALS. Never raises."""
    try:
        import audit
        # Names the audit walk knows hold no content (tests/test_notes.py):
        # an id, who asked, a fixed code.
        frm = agent_id
        who = "you" if caller == PERSON_CALLER else caller
        audit.record("app_refused", frm=frm, to=frm, caller=who, reason=code, wait_s=0.5)
    except Exception:  # noqa: BLE001 -- a log that fails never changes the refusal
        pass


def app_needs(spec: dict) -> dict:
    """What appagents.needed_rules reads of a manifest, from an application
    agent's spec (which was built from that manifest as fingerprinted):
    its tools, its notes and whether it has excluded paths. For the
    daemon's check before it builds an agent; the launch checks the
    manifest itself (app_launch_check)."""
    out = {"tools": list(spec.get("appTools") or ()), "notes": spec.get("notes", "none")}
    if spec.get("excludedPaths"):
        out["excludedPaths"] = {}
    return out


def _plugin_install(agent, dest: Path, files: list, want: dict) -> str:
    """Write `files` as the application agent's plugin folder `dest`
    (agentfs.app_plugin_dir, under its lock): set aside whatever is there
    that is not exactly `want`, stage, rename, check. Files 0400, folders
    0700. Raises OSError."""
    import shutil
    import tempfile
    root = dest.parent
    if _plugin_holds(dest, want):
        return str(dest)
    if os.path.lexists(dest):
        # Not the bytes that were hashed: set aside and made again, never
        # used.
        aside = root / f".stale-{agent.id}-{os.getpid()}-{time.monotonic_ns()}"
        try:
            os.rename(dest, aside)
        except FileNotFoundError:
            pass
        else:
            shutil.rmtree(aside, ignore_errors=True)
    stage = Path(tempfile.mkdtemp(prefix=".stage-", dir=root))
    try:
        for rel, data in files:
            for parent in reversed(Path(rel).parents[:-1]):
                if not (stage / parent).is_dir():
                    os.mkdir(stage / parent, 0o700)
            # Read-only: nothing the agent runs as this account rewrites a
            # skill by accident between launches (and each launch checks).
            fd = os.open(stage / rel, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o400)
            with os.fdopen(fd, "wb") as f:
                f.write(data)
        os.chmod(stage, 0o700)
        os.rename(stage, dest)
    finally:
        shutil.rmtree(stage, ignore_errors=True)
    if not _plugin_holds(dest, want):
        raise OSError(errno.EIO, "its skills folder is not what was written")
    return str(dest)


def _plugin_holds(dest: Path, want: dict) -> bool:
    """Whether `dest` is exactly the tree `want` ({relative path: bytes})
    makes: every file a read-only (0400) regular file of this account's
    with exactly those bytes; every folder, `dest` included, one of this
    account's, 0700 or 0500, and only the folders those files are in;
    nothing else of any kind, and no link anywhere."""
    folders = {""} | {str(p) for rel in want for p in Path(rel).parents[:-1]}
    me = os.getuid()
    try:
        seen_files, seen_dirs = {}, set()
        todo = [(dest, "")]
        while todo:
            here, rel = todo.pop()
            st = os.lstat(here)
            if not stat.S_ISDIR(st.st_mode) or st.st_uid != me \
                    or stat.S_IMODE(st.st_mode) not in (0o700, 0o500):
                return False
            seen_dirs.add(rel)
            with os.scandir(here) as it:
                for e in it:
                    name = f"{rel}/{e.name}" if rel else e.name
                    s = e.stat(follow_symlinks=False)
                    if stat.S_ISDIR(s.st_mode):
                        todo.append((Path(e.path), name))
                    elif stat.S_ISREG(s.st_mode) and s.st_uid == me \
                            and stat.S_IMODE(s.st_mode) == 0o400:
                        seen_files[name] = e.path
                    else:
                        return False
        if seen_dirs != folders or set(seen_files) != set(want):
            return False
        for name, path in seen_files.items():
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
            with os.fdopen(fd, "rb") as f:
                if f.read(len(want[name]) + 1) != want[name]:
                    return False
        return True
    except OSError:
        return False


def app_detected(spec: dict, cfg=None) -> tuple[dict, list]:
    """({server key: definition}, [CLI names]) an application agent's launch
    is handed of the tools found on this machine (G1 item 22 row 15): each
    `mcp:`/`cli:` tool its manifest names whose approval pin is "on:<fp>",
    read now, and handed only when what is read hashes to that pin -- a
    definition changed since its approval (another command, arguments or
    environment) is not started. The definition handed is the one Claude
    Code itself would pick (user, then plugin scope; tooldetect.delivery).
    Nothing when the definitions or the key cannot be read."""
    named = {t for t in spec.get("appTools") or () if isinstance(t, str)}
    raw = spec.get("detected")
    pins = {}
    for t, v in (raw.items() if isinstance(raw, dict) else ()):
        # Named in its manifest's tools, and pinned on by a readable
        # fingerprint: anything else is no pin (never an exception).
        if t in named and isinstance(v, str) and v.startswith("on:") \
                and _BARE_FP.fullmatch(v[3:]) and v[3:].isascii():
            pins[t] = v[3:]
    if not pins:
        return {}, []
    import hmac

    import tooldetect
    try:
        key = tooldetect.tool_key()
        if not key:
            return {}, []
        dirs, extra = tooldetect.settings_inputs(cfg if cfg is not None else Config())
        result, _tried, defs = tooldetect._scan(tooldetect.default_roots(), dirs, extra,
                                                tooldetect.default_path(), key)
    except Exception:                   # noqa: BLE001 -- unreadable: nothing handed
        return {}, []
    servers, clis = {}, []
    for t in result.get("tools") or []:
        fp = pins.get(t.get("id"))
        found = t.get("fp")
        if not fp or not isinstance(found, str) or not found \
                or not hmac.compare_digest(found.encode("utf-8"), fp.encode("ascii")):
            continue
        if t["kind"] == "cli":
            clis.append(t["name"])
            continue
        mine = sorted((d for d in defs if d["name"] == t["name"] and d["backend"] == "claude"
                       and d["scope"] in ("user", "plugin")),
                      key=lambda d: tooldetect._PRECEDENCE.get(d["scope"], 9))
        k = tooldetect.server_key(t["name"])
        if mine and k not in tooldetect.RESERVED and k not in servers:
            servers[k] = json.loads(json.dumps(mine[0]["spec"]))
    return servers, clis


def app_launch_env(home) -> tuple[dict, tuple]:
    """(variables to set, variables to drop) for a launch made with the
    Claude Code settings folder `home` (G1 item 3, amendment 1): the account
    pinned the way Omarchy's dispatcher pins one -- its own variable set to
    the folder, or empty for the default -- so a switch of account between
    the check and the start changes nothing; and CLAUDE_CONFIG_DIR set only
    when the folder is not the default `~/.claude`, so the CLI keeps its
    default global file (~/.claude.json) for the primary account and never
    reads ~/.claude/.claude.json by mistake."""
    real = Path(os.path.realpath(str(home)))
    base = os.environ.get("HOME") or str(Path.home())
    default = Path(os.path.realpath(os.path.join(base, ".claude")))
    if real == default:
        return {"OMARCHY_AGENT_CLAUDE_HOME": ""}, ("CLAUDE_CONFIG_DIR",)
    return {"OMARCHY_AGENT_CLAUDE_HOME": str(real), "CLAUDE_CONFIG_DIR": str(real)}, ()


def app_work_root() -> Path:
    """RUNTIME_DIR/app-agents: where application agents' working folders are
    (G1 item 26, amendment 5)."""
    import paths
    return paths.RUNTIME_DIR / "app-agents"


_FRESH_WORK = re.compile(r"([a-z0-9][a-z0-9-]{0,47})-([0-9a-f]{12})")
#: Where throwaway working folders are: a name no agent id can take (ids
#: never start with a dot), so no stable folder -- nor its sessions key --
#: is ever shaped like a throwaway's.
THROWAWAY_DIR = ".tmp"


def app_throwaway_root() -> Path:
    return app_work_root() / THROWAWAY_DIR


def _private_real_dir(path: Path) -> None:
    """`path` made if missing, 0700, and refused unless it is a real folder
    of this account's (never a link to one elsewhere)."""
    try:
        os.mkdir(path, 0o700)
    except FileExistsError:
        pass
    _own_folder_0700(path)


def _own_folder_0700(path) -> None:
    """Make `path` 0700 when it is a real folder of this account's, through
    a descriptor on it (O_DIRECTORY|O_NOFOLLOW) checked against an lstat of
    the name, so a folder swapped for a link between the check and the
    change cannot have the change land elsewhere (G3 round 2: os.chmod by
    name followed one). O_PATH, and the change through its /proc entry,
    which names that very folder: a folder made 0000 cannot be opened for
    reading. Raises OSError (ENOTDIR when it is not a real folder of this
    account's)."""
    try:
        fd = os.open(path, os.O_PATH | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    except NotADirectoryError:
        raise OSError(errno.ENOTDIR, f"{path} is not a folder of this account's") from None
    try:
        st = os.fstat(fd)
        named = os.lstat(path)
        if not stat.S_ISDIR(st.st_mode) or not _mine(st) \
                or (st.st_dev, st.st_ino) != (named.st_dev, named.st_ino):
            raise OSError(errno.ENOTDIR, f"{path} is not a folder of this account's")
        if stat.S_IMODE(st.st_mode) != 0o700:
            os.chmod(f"/proc/self/fd/{fd}", 0o700)
    finally:
        os.close(fd)


def app_work_dir(agent_id: str, fresh: bool = False) -> Path:
    """An application agent's working folder (G1 item 26 with amendment 5):
    the person's warm process has a stable one per id,
    RUNTIME_DIR/app-agents/<id>/, so its conversation resumes after an idle
    relaunch or a change of level or model; a throwaway process for an
    agent caller gets a fresh, empty one per launch,
    RUNTIME_DIR/app-agents/.tmp/<id>-<12 hex>/, which remove_app_work
    deletes when it ends -- under a folder no agent id can name, so no
    stable folder is ever shaped like a throwaway. Each 0700, made here,
    never a link. Raises OSError."""
    if not isinstance(agent_id, str) or not _AGENT_ID.fullmatch(agent_id):
        raise OSError(errno.EINVAL, "not an agent id")
    import paths
    paths.private_dir(paths.RUNTIME_DIR)
    root = app_work_root()
    _private_real_dir(root)
    if not fresh:
        folder = root / agent_id
        _private_real_dir(folder)
        return folder
    import secrets
    tmp = app_throwaway_root()
    _private_real_dir(tmp)
    for _ in range(8):
        folder = tmp / f"{agent_id}-{secrets.token_hex(6)}"
        try:
            os.mkdir(folder, 0o700)
        except FileExistsError:
            continue
        return folder
    raise OSError(errno.EEXIST, "no fresh working folder could be made")


def project_key(folder) -> str:
    """The name Claude Code keeps a working folder's sessions and memory
    under, in `<claude home>/projects/`: its path with every character that
    is not a letter or a digit made "-" (as recorded:
    tests/fixtures/app-agents/)."""
    return re.sub(r"[^A-Za-z0-9]", "-", str(folder))


def remove_app_work(folder, claude_home, sessions=(), keep_record: bool = False) -> list[str]:
    """Delete a throwaway working folder app_work_dir made, and what Claude
    Code kept of its sessions in `claude_home`: for each session id Agent
    Voice gave it -- those handed in (the ids the adapter chose for its
    launches, G3) and those in its record (record_app_session) --
    that session's own files, each by its exact name (session_files), never
    by a prefix or a pattern over a store, never by a name found on disk,
    and never a whole `projects/` entry: that entry goes only once it is
    empty (G1 item 26, amendment 5; G1, the person's follow-up of
    2026-12-21, and its round 1). Then its record, unless `keep_record`
    (G3: a process of it may still be running) or the record must stay
    (below). A stable folder (no random part) is never deleted here.
    Returns what was deleted. Never raises."""
    gone: list[str] = []
    try:
        folder = Path(folder)
        if folder.parent != app_throwaway_root() or not _FRESH_WORK.fullmatch(folder.name):
            return gone
    except (OSError, ValueError):
        return gone
    if _remove_owned(folder, app_work_root()):
        gone.append(str(folder))
    if claude_home:
        ids = {x for x in sessions if isinstance(x, str) and _SESSION_ID.fullmatch(x)}
        got = read_app_sessions(folder)
        other_home = isinstance(got, tuple) and not _same_home(got[0], claude_home)
        if isinstance(got, tuple) and not other_home:
            ids |= set(got[1])          # a G1 record's ids are never here (read_app_sessions)
        gone += _remove_sessions(folder, claude_home, ids)
        # G1 round 2: the record goes only once every target is gone, so a
        # removal that failed for now (a busy or unwritable folder) is tried
        # again by the next start-up sweep, never forgotten. G3: and never
        # while it could not be read (_KEPT: it may name sessions nobody
        # handed in, which only it remembers), never when it names another
        # settings folder than this removal's (its sessions are there, and
        # only it says so), and never when asked to keep it (a process of
        # the throwaway not known to be gone may still write under its id).
        if not keep_record and not any(got is k for k in _KEPT) and not other_home \
                and not _left_behind(folder, claude_home, ids):
            forget_app_sessions(folder)
    return gone


def _left_behind(folder: Path, claude_home, sessions) -> bool:
    """Whether the throwaway `folder` or any file of `sessions` in
    `claude_home` is still there (seen without following a link). True when
    that cannot be told."""
    try:
        key = project_key(folder)
        paths = [folder] + [p for s in sessions for p in session_files(claude_home, key, s)]
        for p in paths:
            try:
                os.lstat(p)
                return True
            except FileNotFoundError:
                pass
        return False
    except (OSError, ValueError, TypeError):
        return True


#: A Claude Code session id, as its files are named.
_SESSION_ID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")


def session_files(claude_home, key: str, session: str) -> list[Path]:
    """Where Claude Code keeps one session's own files among its records of
    conversations (permission_hook.TRANSCRIPT_NAMES), each named by the
    session's id and nothing else: its transcript and its folder (subagents,
    tool results) under `projects/<key>/`, its file checkpoints, its todo
    list, its debug log and its environment folder (`session-env/ID/`, whose
    scripts Claude Code runs ahead of a session's shell commands; 2.1.356
    writes one there and one in `file-history/ID/` even with
    `--no-session-persistence`: claude/tools/session-id-turn.json). The prompt history and `.claude.json` hold
    every session's lines in one file, and plans and the paste cache are
    named by neither, so none of those is here."""
    home = Path(claude_home)
    return [home / "projects" / key / f"{session}.jsonl", home / "projects" / key / session,
            home / "file-history" / session, home / "todos" / f"{session}-agent-{session}.json",
            home / "debug" / f"{session}.txt", home / "session-env" / session]


def _remove_sessions(folder: Path, claude_home, sessions=()) -> list[str]:
    """Every file of each session id in `sessions` (session_files) in
    `claude_home`, through no link, each removal by its exact name; then the
    throwaway `folder`'s `projects/<key>/` entry, only when that leaves it
    empty (rmdir, never a tree: project_key is lossy, so another folder's
    sessions could share the name). Only ids given: none is read from disk
    (G1 round 1: a name planted in the entry is not a session of its own).
    Never raises."""
    gone: list[str] = []
    try:
        home = Path(claude_home)
        key = project_key(folder)
        for session in sorted({x for x in sessions
                               if isinstance(x, str) and _SESSION_ID.fullmatch(x)}):
            for path in session_files(home, key, session):
                if _remove_owned(path, home, files=True):
                    gone.append(str(path))
        if _rmdir_owned(home / "projects" / key, home):
            gone.append(str(home / "projects" / key))
    except (OSError, ValueError, TypeError):
        pass
    return gone


def _rmdir_owned(path: Path, owned_from: Path) -> bool:
    """Remove the folder `path` only when it is empty, as _remove_owned
    judges a folder (through no link, every folder from `owned_from` down
    this account's). Never raises."""
    return _remove_owned(path, owned_from, empty_only=True)


def _claude_homes() -> list[Path]:
    """Every Claude Code settings folder Agent Voice knows (the hook's own
    list: the default, where the environment points it, and each account
    in Omarchy's registry), each once."""
    try:
        import permission_hook
        homes = permission_hook._cli_homes()["claude"]
    except Exception:  # noqa: BLE001 -- the ones the environment names, then
        homes = [Path.home() / ".claude"]
        for var in ("CLAUDE_CONFIG_DIR", "OMARCHY_AGENT_CLAUDE_HOME"):
            value = os.environ.get(var)
            if value and value.startswith("/"):
                homes.append(Path(value))
    return list(dict.fromkeys(Path(os.path.normpath(h)) for h in homes))


def _same_home(a, b) -> bool:
    try:
        return os.path.normpath(str(a)) == os.path.normpath(str(b))
    except (TypeError, ValueError):
        return False


# --- what Agent Voice recorded of each throwaway's sessions (G1 round 1) ---------
#
# The sessions swept with a throwaway are only those Agent Voice recorded
# itself: the settings folder its process was launched with and the session
# id Agent Voice chose for it (G3: `--session-id`, a uuid4), both written
# before the launch, so nothing the process writes is made before its id is
# recorded, and nothing it says is ever taken for an id. Kept on disk (the data folder, not the runtime
# folder a reboot empties) so the start-up sweep finds a crashed
# throwaway's, and signed with the fingerprint key (an HMAC, as an approval
# is): a record an agent wrote, or changed, names nothing to delete.

def app_sessions_dir() -> Path:
    return DATA_DIR / "app-sessions"


#: The signed payload's version for records whose ids Agent Voice chose
#: (G3: --session-id). A G1 record ("app-sessions/1") holds ids its child
#: said: its settings folder is believed, its ids never deleted.
_RECORD_VERSION = "app-sessions/2"
_RECORD_V1 = "app-sessions/1"
_MAC = re.compile(r"[0-9a-f]{64}")


def _record_mac(key: bytes, folder: str, home: str, sessions: list[str],
                version: str = _RECORD_VERSION, procs=()) -> str:
    import hashlib
    import hmac
    fields = [version, folder, home, sessions]
    if procs:
        fields.append([list(x) for x in procs])     # G3 round 2; none: as before
    body = json.dumps(fields, separators=(",", ":"))
    return hmac.new(key, body.encode(), hashlib.sha256).hexdigest()


def process_start(pid) -> int | None:
    """When the process `pid` started (field 22 of /proc/<pid>/stat, in
    clock ticks since boot): with its pid, what tells it from a later
    process given the same pid. None when there is no such process or it
    cannot be read."""
    try:
        if not isinstance(pid, int) or pid <= 1:
            return None
        with open(f"/proc/{pid}/stat", "rb") as f:
            raw = f.read(4096)
        # the name (field 2) is in parentheses and may hold anything, ")" too
        fields = raw[raw.rindex(b")") + 2:].split()
        return int(fields[19])          # fields[0] is field 3
    except (OSError, ValueError, IndexError):
        return None


def _process_lives(pid: int, start: int) -> bool:
    """Whether the process `pid` that started at `start` is still there:
    a pid alone could be another process's by now."""
    return process_start(pid) == start


#: At most this many processes noted in one throwaway's record.
_MAX_PROCS = 64


def record_app_session(folder, claude_home, session: str = "", process=None) -> str:
    """Record (or add to the record of) the throwaway `folder`'s settings
    folder and, when given, a session id of it, and a process it started
    (G3 round 2: `process`, its (pid, start time), process_start: the
    start-up sweep leaves the record and what it names alone while one of
    them lives). "" when written, else why not (no fingerprint key, an
    unwritable data folder)."""
    try:
        folder = Path(folder)
        if folder.parent != app_throwaway_root() or not _FRESH_WORK.fullmatch(folder.name):
            return "it is not a throwaway working folder"
        home = os.path.normpath(str(claude_home))
        if not home.startswith("/"):
            return "its settings folder is not a full path"
        if session and not _SESSION_ID.fullmatch(session):
            return "that is not a session id"
        key = _fingerprint_key()
        if not key:
            return "there is no fingerprint key to sign it with"
        if process is not None and not _valid_procs([process]):
            return "that is not a process"
        got = _read_app_record(folder)
        if any(got is k for k in _KEPT):
            # G3: written over, the ids it holds would be lost.
            return "its record could not be read, so it was not written over"
        if got is not None and not _same_home(got[0], home):
            # G3 round 1: a record for another settings folder: written
            # over, the sessions it names there would never be swept.
            return "its record names another settings folder"
        ids = set(got[1]) if got is not None else set()
        if session:
            ids.add(session)
        ids = sorted(ids)
        procs = [tuple(x) for x in got[2]] if got is not None else []
        if process is not None and tuple(process) not in procs:
            procs.append(tuple(process))
        if len(procs) > _MAX_PROCS:
            return "it has started too many processes to note"
        d = app_sessions_dir()
        d.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        _private_real_dir(d)
        rec = {"v": _RECORD_VERSION, "folder": str(folder), "home": home, "sessions": ids}
        if procs:
            rec["procs"] = [list(x) for x in procs]
        rec["mac"] = _record_mac(key, str(folder), home, ids, procs=procs)
        body = json.dumps(rec)
        # G1 round 2: written under a random name made new (O_EXCL), in the
        # record folder opened by descriptor, then renamed into place: a
        # name planted beforehand (a hard link to another file, a link) is
        # never opened, so never truncated or written through.
        import secrets                  # here: the hook imports this module
        dfd = _open_records_dir()
        try:
            tmp = f".{folder.name}.{secrets.token_hex(8)}.tmp"
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
                         | os.O_CLOEXEC, 0o600, dir_fd=dfd)
            try:
                try:
                    os.write(fd, body.encode())
                    os.fsync(fd)
                finally:
                    os.close(fd)
                os.replace(tmp, f"{folder.name}.json", src_dir_fd=dfd, dst_dir_fd=dfd)
            except BaseException:
                try:
                    os.unlink(tmp, dir_fd=dfd)
                except OSError:
                    pass
                raise
        finally:
            os.close(dfd)
        return ""
    except (OSError, ValueError, TypeError) as e:
        return f"it could not be written ({getattr(e, 'strerror', '') or type(e).__name__})"


def _open_records_dir() -> int:
    """A descriptor of the record folder, a real folder of this account's
    reached through no link at its last step. Raises OSError otherwise."""
    dfd = os.open(app_sessions_dir(), os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
                  | os.O_CLOEXEC)
    if not _mine(os.fstat(dfd)):
        os.close(dfd)
        raise _NotOurs(errno.EPERM, "the record folder is not this account's")
    return dfd


class _RecordUnreadable:
    """read_app_sessions's answer for a record that may be there and could
    not be read for now (G3)."""

    def __repr__(self) -> str:
        return "RECORD_UNREADABLE"


#: A record that could not be read (an error that is not one of _GONE, the
#: fingerprint key unreadable for now): not the same as no record. Its ids
#: may be the only note of sessions to delete, so it is kept
#: (remove_app_work, record_app_session, _sweep_records) for a later read.
RECORD_UNREADABLE = _RecordUnreadable()


class _RecordRefused(_RecordUnreadable):
    def __repr__(self) -> str:
        return "RECORD_REFUSED"


#: A record whose read the system refused (EPERM: a security module, a
#: syscall filter; EACCES still, after an own record's mode was given back,
#: G3 round 2): nothing says it is not Agent Voice's valid record: it names
#: nothing to delete, and is kept and never written over, like one
#: unreadable for now.
RECORD_REFUSED = _RecordRefused()
_KEPT = (RECORD_UNREADABLE, RECORD_REFUSED)

#: The only open errors that say a record is not there or is not a file
#: (G3 round 2): no such name, a link (O_NOFOLLOW), a socket (ENXIO), a
#: device (ENODEV). Only these, a file that is not a regular one of this
#: account's, and a payload that is not a valid signed record are no
#: record, so replaceable; any other error keeps it (G3 round 1 kept only
#: the passing ones, and an EACCES that outlived its repair, or an
#: unexpected errno, let an append write [B] over a valid [A]).
_GONE = (errno.ENOENT, errno.ELOOP, errno.ENXIO, errno.ENODEV)


class _NotOurs(OSError):
    """The record folder is not a real folder of this account's."""


def read_app_sessions(folder):
    """(settings folder, session ids) Agent Voice recorded for the throwaway
    `folder`, or what _read_app_record answers instead (None,
    RECORD_UNREADABLE, RECORD_REFUSED)."""
    got = _read_app_record(folder)
    return got[:2] if isinstance(got, tuple) else got


def _valid_procs(procs) -> bool:
    return isinstance(procs, list) and len(procs) <= _MAX_PROCS and all(
        isinstance(x, (list, tuple)) and len(x) == 2
        and all(type(n) is int for n in x) and x[0] > 1 and x[1] >= 0 for x in procs)


def _read_app_record(folder):
    """(settings folder, session ids, processes) Agent Voice recorded for
    the throwaway `folder` (processes: (pid, start time) pairs, G3 round 2);
    None when there is no record or it is not Agent Voice's own
    (not a plain file of this account's, does not parse, names another
    folder, not signed with the fingerprint key); RECORD_REFUSED when the
    system refused its read (EPERM, or EACCES after its mode was given
    back), RECORD_UNREADABLE for any other error that does not say it is
    gone (_GONE): neither is the same as none, and both are kept (G3, G3
    round 2). A G1 record (signed "app-sessions/1", whose ids its child said)
    gives its settings folder and no ids or processes (G3 round 1)."""
    try:
        folder = Path(folder)
        name = f"{folder.name}.json"
    except (TypeError, ValueError, AttributeError):
        return None
    try:
        raw = _read_record(name)
    except _NotOurs:
        return None
    except OSError as e:
        if e.errno in _GONE:
            return None
        if e.errno in (errno.EPERM, errno.EACCES):
            return RECORD_REFUSED
        return RECORD_UNREADABLE
    if raw is None:
        return None
    try:
        rec = json.loads(raw)
        home, ids, mac = rec.get("home"), rec.get("sessions"), rec.get("mac")
        version = rec.get("v", _RECORD_V1)
        procs = rec.get("procs", [])
        if rec.get("folder") != str(folder) or not isinstance(home, str) \
                or not isinstance(ids, list) or not isinstance(mac, str) \
                or not _MAC.fullmatch(mac) or version not in (_RECORD_VERSION, _RECORD_V1) \
                or not all(isinstance(x, str) and _SESSION_ID.fullmatch(x) for x in ids) \
                or not _valid_procs(procs):
            # G3 round 1: the MAC's form first, so compare_digest is only
            # ever handed ASCII hex (a non-ASCII one raised TypeError and
            # stopped the sweep).
            return None
    except (ValueError, TypeError, AttributeError):
        return None
    try:
        key = _fingerprint_key()
    except Exception:  # noqa: BLE001 -- a key that cannot be read now: for now
        return RECORD_UNREADABLE
    if not key:
        # No key to check it with: whether it is Agent Voice's cannot be
        # told now, and a key that is back later can.
        return RECORD_UNREADABLE
    import hmac
    procs = [tuple(x) for x in procs]
    if not hmac.compare_digest(mac, _record_mac(key, str(folder), home, ids, version, procs)):
        return None
    if version != _RECORD_VERSION:
        return home, [], []             # G1's ids came from its child: never deleted
    return home, list(ids), procs


def _record_lives(folder) -> bool:
    """Whether a process the throwaway `folder`'s record notes is still
    there (same pid, same start time): G3 round 2, the start-up sweep then
    leaves the folder, its sessions and the record alone, since that process
    can still write under its id (cancel found it alive, or the daemon
    stopped without one), and sweeps them at the first start after none
    is left. True when that cannot be told (a read that raises). Never
    raises."""
    try:
        got = _read_app_record(folder)
        return isinstance(got, tuple) and any(_process_lives(p, s) for p, s in got[2])
    except Exception:  # noqa: BLE001 -- one record never stops the sweep; unsure is kept
        return True


def _read_record(name: str) -> bytes | None:
    """The bytes of the record `name`, read through the record folder's
    descriptor, never following a link and never waiting (O_NONBLOCK: a
    FIFO planted at the name would hold the start-up sweep at open; G1
    round 2); None when it is not a regular file of this account's or is
    too big. The record folder's mode is repaired first, and an own record
    made unreadable (0000) in it is given back 0600 (G3 round 1: as at
    1ed4707, never kept for good). Raises OSError (_NotOurs when the
    folder is not this account's): the open's own error, or the repair's
    (G3 round 2: an EMFILE there was swallowed and the EACCES read as no
    record)."""
    d = app_sessions_dir()
    try:
        _private_real_dir(d)
    except FileNotFoundError:
        raise
    except OSError as e:
        if e.errno == errno.ENOTDIR:
            raise _NotOurs(errno.EPERM, str(e)) from None
        raise
    dfd = _open_records_dir()
    try:
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
        try:
            fd = os.open(name, flags, dir_fd=dfd)
        except PermissionError as e:
            if e.errno != errno.EACCES:
                raise
            if not _give_back_read(dfd, name):
                return None             # gone, or not a regular file of this account's
            fd = os.open(name, flags, dir_fd=dfd)
    finally:
        os.close(dfd)
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or not _mine(st) or st.st_size > 65536:
            return None
        return os.read(fd, 65537)
    finally:
        os.close(fd)


def _give_back_read(dfd: int, name: str) -> bool:
    """Make the record `name` 0600 again when it is a regular file of this
    account's with one name (reached through no link: an O_PATH
    descriptor, then its /proc entry, which names that very file). True
    when it was; False when it is gone or not a regular file of this
    account's (no record). Raises OSError for anything else: a repair that
    failed (EMFILE, ...) keeps the record, and so does a file with another
    name too (G3 round 2: a hard link there would have had the mode of
    whatever it names changed, so it is refused before any change)."""
    try:
        fd = os.open(name, os.O_PATH | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=dfd)
    except OSError as e:
        if e.errno in _GONE:
            return False
        raise
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or not _mine(st):
            return False
        if st.st_nlink != 1:
            raise PermissionError(errno.EACCES, "a record with another name is not repaired",
                                  name)
        os.chmod(f"/proc/self/fd/{fd}", 0o600)
        return True
    finally:
        os.close(fd)


def forget_app_sessions(folder) -> None:
    try:
        dfd = _open_records_dir()
        try:
            os.unlink(f"{Path(folder).name}.json", dir_fd=dfd)
        finally:
            os.close(dfd)
    except (OSError, ValueError):
        pass


def _sweep_lock_path() -> Path:
    """The sweep's lock (permission_hook.SWEEP_LOCK_NAME, which a test holds
    equal): no agent may name it, so none can hold it."""
    return RUNTIME_DIR / "app-sweep.lock"


def sweep_app_work() -> list[str]:
    """What a previous run left of application agents' throwaway working
    folders, deleted at the daemon's start (HPB item 3): a kill, a crash or
    a stop before a cancel ran leaves RUNTIME_DIR/app-agents/.tmp/<id>-<12
    hex>/ behind, with whatever its process was writing (a half-written
    file included), and nothing else ever sweeps it.

    Only what is provably Agent Voice's own, under its own root: the root
    and `.tmp` real folders of this account's (never a link, which is not
    followed), and in `.tmp` only an entry named exactly as app_work_dir
    names a throwaway, deleted by remove_app_work (a real folder of this
    account's, reached through no link, by its exact name). A stable
    folder, anything else in the root or in `.tmp`, and anything outside
    it are never touched. And since G1 what Claude Code kept of each
    throwaway Agent Voice recorded (record_app_session), signed: the files
    of each recorded session in its recorded settings folder, when that is
    one Agent Voice knows (_claude_homes) -- nothing found on disk, and
    never a whole `projects/` entry. A record whose folder a reboot took
    is swept the same way.

    One at a time (G1): it holds a lock on a file in the runtime folder,
    and a second run while one holds it does nothing and says so on
    stderr; no agent may name that file (permission_hook.trash_refusal).
    Returns what was deleted."""
    import fcntl
    gone: list[str] = []
    try:
        path = _sweep_lock_path()
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_CLOEXEC | os.O_NOFOLLOW, 0o600)
    except OSError as e:
        print(f"agentvoice: application agents' leftover work was not swept: its lock file "
              f"cannot be opened ({e.strerror})", file=sys.stderr, flush=True)
        return gone
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print("agentvoice: application agents' leftover work is being swept by another "
                  "run already; this one did nothing", file=sys.stderr, flush=True)
            return gone
        except OSError as e:
            print(f"agentvoice: application agents' leftover work was not swept: its lock "
                  f"file cannot be locked ({e.strerror})", file=sys.stderr, flush=True)
            return gone
        return _sweep_app_work_locked()
    finally:
        os.close(fd)                    # closing drops the lock


def _sweep_app_work_locked() -> list[str]:
    gone: list[str] = []
    try:
        tmp = app_throwaway_root()
        names = []
        ok = True
        for folder in (app_work_root(), tmp):
            st = os.lstat(folder)
            if not stat.S_ISDIR(st.st_mode) or not _mine(st):
                ok = False
                break
        if ok:
            names = sorted(os.listdir(tmp))
    except (OSError, ValueError):
        names = []
    for name in names:
        if _FRESH_WORK.fullmatch(name) and not _record_lives(app_throwaway_root() / name):
            gone += remove_app_work(app_throwaway_root() / name, None)
    gone += _sweep_records()
    return gone


def _sweep_records() -> list[str]:
    """Each signed record's sessions in its settings folder, then the
    record (and its throwaway folder, if a run left it)."""
    gone: list[str] = []
    try:
        d = app_sessions_dir()
        # G3 round 1: its own folder, repaired (0000); round 2: through a
        # descriptor checked against the name, never by name.
        _own_folder_0700(d)
        names = sorted(os.listdir(d))
    except (OSError, ValueError):
        return gone
    homes = None
    for name in names:
        if not name.endswith(".json") or not _FRESH_WORK.fullmatch(name[:-5]):
            continue
        folder = app_throwaway_root() / name[:-5]
        try:
            got = _read_app_record(folder)
            if isinstance(got, tuple) and any(_process_lives(p, s) for p, s in got[2]):
                continue                # G3 round 2: a process of it still runs
        except Exception:  # noqa: BLE001 -- G3 round 1: one record never stops the rest
            continue
        if not isinstance(got, tuple):
            # None: not ours, names nothing to delete. RECORD_UNREADABLE or
            # RECORD_REFUSED (G3): kept, untouched, for a start that can
            # read it.
            continue
        if homes is None:
            homes = _claude_homes()
        if any(_same_home(got[0], h) for h in homes):
            gone += remove_app_work(folder, got[0], got[1])
        # G1 round 2: a settings folder not known now (its account not in
        # the registry for now, its variable unset this start) deletes
        # nothing and keeps the record for a start that knows it. (The
        # throwaway folder itself, if left, the loop above already swept.)
    return gone


def _mine(st) -> bool:
    """Whether a stat result is of something this account owns."""
    return st.st_uid == os.getuid()


def _remove_owned(path, owned_from, files: bool = False, empty_only: bool = False) -> bool:
    """Delete the folder `path` when it is reached from / through no link
    (each part opened with O_NOFOLLOW, and its real path is itself), and
    every folder from `owned_from` (one of its parents) down to it is this
    account's. Removed through the descriptor of its parent folder, opened
    in that walk, so a folder above it swapped after the check cannot send
    the removal anywhere else. With `files`, a plain file of this account's
    at `path` is removed the same way too (never a link, whatever it points
    at). With `empty_only`, the folder only when it is empty (rmdir), never
    a tree. Whether it was removed; never raises."""
    import shutil
    try:
        path = Path(os.path.abspath(str(path)))
        owned_from = Path(os.path.abspath(str(owned_from)))
        if os.path.realpath(path) != str(path) or owned_from not in path.parents:
            return False
        parts = path.parts
        first_owned = len(owned_from.parts) - 1
        flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
        fd = os.open("/", os.O_RDONLY | os.O_DIRECTORY)
    except (OSError, ValueError):
        return False
    try:
        for i, name in enumerate(parts[1:-1], start=1):
            nfd = os.open(name, flags, dir_fd=fd)
            os.close(fd)
            fd = nfd
            if i >= first_owned and not _mine(os.fstat(fd)):
                return False
        st = os.stat(parts[-1], dir_fd=fd, follow_symlinks=False)
        if files and stat.S_ISREG(st.st_mode) and _mine(st):
            os.unlink(parts[-1], dir_fd=fd)
            return True
        if not stat.S_ISDIR(st.st_mode) or not _mine(st):
            return False
        if empty_only:
            os.rmdir(parts[-1], dir_fd=fd)      # fails, and so refuses, unless empty
            return True
        shutil.rmtree(parts[-1], dir_fd=fd, ignore_errors=True)
        try:
            os.stat(parts[-1], dir_fd=fd, follow_symlinks=False)
            return False
        except FileNotFoundError:
            return True
    except (OSError, ValueError):
        return False
    finally:
        os.close(fd)


def instruction_file_near(cwd) -> str:
    """The first of APP_INSTRUCTION_FILES found in the working folder `cwd`,
    in any folder above it up to /, or anywhere below it, as a path; "" when
    there is none (G1 item 26 part 2, run before every launch and every
    turn). Along the real path (os.path.realpath), the one the CLI walks
    from its own getcwd(). Names are compared without case and never
    followed, so a dangling link of such a name counts. A folder that
    cannot be listed is a reason too: what is there cannot be told."""
    want = {n.casefold() for n in APP_INSTRUCTION_FILES}
    here = Path(os.path.realpath(str(cwd)))
    for folder in (here, *here.parents):
        try:
            with os.scandir(folder) as it:
                for e in it:
                    if e.name.casefold() in want:
                        return str(folder / e.name)
        except OSError:
            return f"{folder} (it cannot be looked in)"
    seen = 0
    todo = [here]
    while todo:
        folder = todo.pop()
        try:
            with os.scandir(folder) as it:
                for e in it:
                    seen += 1
                    if seen > INSTRUCTION_SCAN_MAX:
                        return f"{here} (more files below it than can be checked)"
                    if e.name.casefold() in want:
                        return str(folder / e.name)
                    if e.is_dir(follow_symlinks=False):
                        todo.append(folder / e.name)
        except OSError:
            return f"{folder} (it cannot be looked in)"
    return ""


#: Managed policy files: no flag turns them off and only root can write them.
CLAUDE_MANAGED_FILES = ("/etc/claude-code/managed-settings.json",
                        "/etc/claude-code/managed-mcp.json", "/etc/claude-code/CLAUDE.md")
ALSO_LOADS_HEAD = "Approval does not cover these files, which Claude Code also reads: "


def app_also_loads(claude_home) -> list[str]:
    """What an application agent on Claude Code may still read besides its
    approved files, by path (G1 item 26 part 4, the fallback card).

    From the recorded turns (tests/fixtures/app-agents/claude/tools/
    file-agent-turn.json for the person and caller-turn.json for a caller,
    Claude Code 2.1.337, launched with the adapter's own argv): with `--setting-sources ""`, `--strict-mcp-config` and
    auto-memory off, nothing planted in `<claude home>` loaded -- not its
    CLAUDE.md nor a file that imports, settings.json (its hook never ran and
    its output style was not used), rules/, agents/, commands/, skills/,
    output-styles/, the auto-memory file, nor a tool server in .claude.json
    (never started) -- and neither did an AGENTS.md or CLAUDE.md beside a
    file it read. So listed are only what it still reads or the turn did
    not test: the CLI's own global file (it holds the account, and the CLI
    reads and rewrites it), the person's own conversation with the agent
    (the session transcript Claude Code writes and reads back whole on
    --resume; a caller's throwaway keeps none), the workflows folder, and
    the managed policy
    files, which no flag turns off and only root can write. The instruction
    files near its working folder are not listed: the check before every
    turn and at init refuses while any is there (part 2)."""
    if not claude_home:
        return []
    home = Path(str(claude_home))
    base = os.environ.get("HOME") or str(Path.home())
    default = Path(os.path.realpath(os.path.join(base, ".claude"))) == \
        Path(os.path.realpath(str(home)))
    out = [(os.path.join(base, ".claude.json") if default else f"{home}/.claude.json")
           + " (the account and its own state; the tool servers in it are not started)",
           # L3 (T26 round 2): the person's own turns with it are kept as a
           # transcript Claude Code writes and reads back whole on --resume.
           f"{home}/projects/<folder>/<session>.jsonl (your conversation with it so far, "
           f"read back when it goes on)",
           f"{home}/workflows/ (not tested)"]
    out += list(CLAUDE_MANAGED_FILES)
    return out


def also_loads_sentence(claude_home) -> str:
    """app_also_loads as the one sentence every card of an application agent
    on Claude Code carries (G1 item 26 part 4); "" with no folder."""
    paths_ = app_also_loads(claude_home)
    return (ALSO_LOADS_HEAD + "; ".join(paths_) + ".") if paths_ else ""


_DIGEST = re.compile(r"[0-9a-f]{32}")


def sentence_digest(sentence) -> str:
    """The digest of one sentence string exactly as given (32 hex); "" for
    none. What the report hands with the sentence it shows is always this of
    that very string, never of a second build (which could resolve a path
    differently in between)."""
    import hashlib
    if not isinstance(sentence, str) or not sentence:
        return ""
    return hashlib.sha256(sentence.encode()).hexdigest()[:32]


def also_loads_digest(claude_home) -> str:
    """The digest of also_loads_sentence for `claude_home`, built now (32
    hex), which the card writes into the approval as `alsoLoads` when the
    person accepts the sentence it shows; "" when there is no sentence. The
    launch builds it afresh and compares: a sentence that changed since the
    person saw it refuses."""
    return sentence_digest(also_loads_sentence(claude_home))


def _accepted_digest(entry) -> str:
    """The `alsoLoads` an approval entry holds, when it is a digest; else ""."""
    got = entry.get("alsoLoads") if isinstance(entry, dict) else None
    return got if isinstance(got, str) and _DIGEST.fullmatch(got) else ""


def also_loads_refusal(spec, claude_home) -> str:
    """Why an application agent may not run on Claude Code yet: the person
    has not accepted, on its card, what Claude Code also reads beside the
    approved files, as the card says it now (G1 item 26 part 4; the
    sentence changes with the settings folder and with Agent Voice). ""
    once they have. What cannot be told refuses."""
    want = also_loads_digest(claude_home)
    if not want:
        return "what Claude Code would also read beside what you approved cannot be told"
    import hmac
    got = spec.get("alsoLoadsAccepted") if isinstance(spec, dict) else ""
    if not isinstance(got, str) or not hmac.compare_digest(got, want):
        return ("on Claude Code it also reads files your approval does not cover, and you have "
                "not accepted them: open its card on the Application Agents page to see which, "
                "and accept them")
    return ""


# --- `agentvoice app list --json` (G1 item 6) --------------------------------------

APP_LIST_VERSION = 2


def _changed_parts(agent, entry: dict) -> list[str]:
    """Which files changed since the approval, as G1 item 6 spells them:
    `manifest`, `instructions`, `skills/NAME`; format 2 adds `settings` and
    `ignore`."""
    then = entry.get("parts") if isinstance(entry.get("parts"), dict) else {}
    now = agent.parts or {}
    import appagents
    out = [w for w in appagents.PARTS if (then.get(w) or "") != (now.get(w) or "")]
    old = then.get("skills") if isinstance(then.get("skills"), dict) else {}
    new = now.get("skills") if isinstance(now.get("skills"), dict) else {}
    out += [f"skills/{n}" for n in sorted(set(old) | set(new)) if old.get(n) != new.get(n)]
    return out


def _backend(manifest: dict | None, program: str, level: str, rules=()) -> dict:
    """The backend part of a listed agent: each rule's answer for the person
    and for callers, and whether the effective program can run it, `rules`
    (the names of its settings file's) held included."""
    import appagents
    if not isinstance(manifest, dict):
        return {"program": program, "ok": False, "focused": False, "person": {}, "callers": {},
                "why": "it is refused, so no program runs it"}
    person = appagents.program_refusal(manifest, program, "person", level)
    callers = appagents.program_refusal(manifest, program, "callers", level)
    try:
        table = getattr(appagents.adapter_for(program), "APP_SUPPORT", None)
    except Exception:  # noqa: BLE001
        table = None
    if table is None or appagents.table_problem(table):
        why = person or callers or "it has no support table"
        rows = {who: {rule: appagents.REFUSED + why[:200] for rule in rules}
                for who, rules in appagents.RULES.items()}
    else:
        rows = {who: dict(table[who]) for who in appagents.RULES}
    # G1: the card says what the launch would (app_launch_check), first.
    kernel = kernel_refusal()
    # A focused program answers the person only: its card says so, and that
    # is no reason it cannot run.
    focused = appagents.is_focused(program)
    why = kernel or person or appagents.rules_refusal(program, rules) \
        or ("" if focused else callers)
    return {"program": program, "ok": not why, "focused": focused,
            "person": rows["person"], "callers": rows["callers"], "why": why}


def _with_clash(agent, voice_ids) -> list[str]:
    """An agent's problems, with the id clash first when a voice agent has
    its id (G1 item 27): appagents stops at the first rule a manifest
    breaks (often the name, which the voice agent holds too), and the
    person needs to hear that the id is the reason both are stopped."""
    problems = list(agent.problems)
    if agent.id in voice_ids and not any("voice agent" in p for p in problems):
        problems.insert(0, f"the id {agent.id} is a voice agent's too, so neither is used "
                           f"until one is renamed")
    return problems


def granted_now(entry, manifest: dict) -> tuple[str, str]:
    """(the program, the level) this approval entry gives the agent, the
    manifest's own where the person chose none."""
    import appagents
    e = entry if isinstance(entry, dict) else {}
    suggest = manifest.get("model") if isinstance(manifest.get("model"), dict) else {}
    level = _granted_level(e, manifest.get("level")) if entry is not None else manifest.get("level")
    program = _person_choice(e, "program", suggest.get("program"),
                             lambda v: bool(_PROGRAM.fullmatch(v)))
    return program, appagents.level_on(program, level)


def held_entry(agent, saved, judged) -> dict | None:
    """The approval entry as the page is shown it: as far as it counts. Of one
    that is held, what the person last confirmed; with nothing confirmed, no
    more than that it is there, at Ask."""
    import hold
    if saved is None or judged is None:
        return saved
    if judged.ok:
        return hold.effective(saved, judged)
    free = {k: saved[k] for k in hold.FREE if k in saved}
    was = hold.recorded_entry(agent.id)
    if was is not None:
        return {**was, **free}
    return {**{k: saved[k] for k in ("id", "fingerprint", "alsoLoads", "at") if k in saved}, **free,
            "level": "ask"}


def _app_report(cfg: "Config", page: bool = False) -> dict:
    """`app list --json`. `page`: for the settings page, with what only the
    person may see (appreport); any other listing leaves that empty."""
    import appagents
    import appreport
    import appsettings
    import crew_links
    import focused
    import held_report
    view = cfg.app_view()
    apps, held = cfg.app_ids()
    try:
        limit = crew_links.links_max(apps, held)
    except TypeError:
        limit = crew_links.LINKS_WITH_APPS_MAX
    links = crew_links.parse_links(cfg._values.get("crewLinks", []), limit)[0] or []
    approvals = cfg._values.get("appAgentApprovals", [])
    voice_ids = cfg._app_taken(leftover=False)["ids"] - {"main"}
    out = {"version": APP_LIST_VERSION, "folder": str(app_agents_dir()),
           "readable": not view.why, "why": view.why, "ceiling": appagents.CEILING,
           "shared": appreport.shared(cfg, page), "hold": held_report.top(cfg, page),
           "agents": [], "refused": []}
    more = appreport.Reporter(cfg, page)
    for agent in view.listing.agents:
        if not _AGENT_ID.fullmatch(agent.id):
            out["refused"].append({"folder": agent.id, "why": (agent.problems or ["refused"])[0]})
            continue
        saved = view.entries.get(agent.id)
        judged = cfg.app_hold(agent, saved)
        # What counts of it: every line below, and what Approve carries over,
        # is made from this and never from the saved entry as it is.
        entry = held_entry(agent, saved, judged)
        m = agent.manifest if agent.ok or isinstance(agent.manifest, dict) else None
        spec = cfg._app_spec(agent.id, view)
        stored_fp = entry.get("fingerprint") if isinstance(entry, dict) else None
        stored_fp = stored_fp if isinstance(stored_fp, str) and _BARE_FP.fullmatch(stored_fp) else ""
        if agent.problems or m is None:
            state, changed = "refused", []
            why = "; ".join(_with_clash(agent, voice_ids)[:4]) or "it cannot be read"
        elif spec is not None:
            state, why, changed = "approved", "", []
        elif judged is not None and not judged.ok \
                and not appagents.approval_refusal(agent, approvals):
            state, why, changed = "approved", judged.why, []
        elif entry is not None and agent.fingerprint and stored_fp \
                and stored_fp != agent.fingerprint:
            state, changed = "changed", _changed_parts(agent, entry)
            why = appagents.approval_refusal(agent, approvals)
        else:
            state, changed = "unapproved", []
            why = appagents.approval_refusal(agent, approvals) or "it is not approved"
        why = _home_reason(why, view)
        granted = None
        asks = None
        backend = _backend(None, "", "ask")
        if m is not None:
            e = entry if isinstance(entry, dict) else {}
            suggest = m.get("model") if isinstance(m.get("model"), dict) else {}
            program, level = granted_now(entry, m)
            suggest = _suggested_for(suggest, program)
            granted = {
                "level": level, "listen": listen_choice(e, "listen"),
                "program": program,
                "model": _person_choice(e, "model", suggest.get("model"),
                                        lambda v: bool(_MODEL_NAME.fullmatch(v))),
                "effort": _person_choice(e, "effort", suggest.get("effort"),
                                         lambda v: v in EFFORT_LEVELS)}
            asks = {"level": m.get("level"), "tools": list(m.get("tools") or []),
                    "skills": json.loads(json.dumps(m.get("skills", []))),
                    "changes": json.loads(json.dumps(m.get("changes", []))),
                    "excludedPaths": isinstance(m.get("excludedPaths"), dict),
                    "notes": m.get("notes", "none"),
                    "reply": json.loads(json.dumps(m.get("reply", {}))),
                    "model": json.loads(json.dumps(suggest))}
            backend = _backend(m, granted["program"], level, appsettings.rule_parts(agent.page))
        # G1 item 26 part 4: on Claude Code, the sentence the card shows of
        # what it also reads beside the approved files, the digest Approve
        # (or Accept) writes for it, and whether the approval holds it now.
        also = None
        if granted is not None and granted["program"] == "claude":
            sentence = also_loads_sentence(view.home)
            digest = sentence_digest(sentence)      # of this very string (T26 round 1)
            accepted = bool(digest) and _accepted_digest(entry) == digest
            also = {"sentence": sentence, "digest": digest, "accepted": accepted}
        start_why = ""
        if spec is not None and also is not None and not also["accepted"]:
            start_why = also_loads_refusal(spec, view.home)
        if spec is not None and not start_why:
            import apprules
            start_why = apprules.shell_refusal(cfg, spec)
        words = m or agent.told
        approved_copy = entry.get("approved") if isinstance(entry, dict) else None
        if approved_copy is None and state == "approved":
            approved_copy = m
        # What Approve writes into the entry exactly as shown (G1 item 2): the
        # manifest as fingerprinted (the same read), the per-file parts, and
        # the definition fingerprint of each found tool it names.
        out["agents"].append({
            "id": agent.id,
            "name": words.get("name", "") if words else "",
            "wakePhrase": words.get("wakePhrase", "") if words else "",
            "job": words.get("job", "") if words else "",
            "state": state, "why": why, "changed": changed,
            "fingerprint": agent.fingerprint or "", "approvedFingerprint": stored_fp,
            "asks": asks,
            "manifest": json.loads(json.dumps(m)) if (m is not None and not agent.problems) else None,
            "parts": dict(agent.parts) if agent.fingerprint and isinstance(agent.parts, dict) else {},
            "detected": _detected_pins(cfg, m.get("tools") if m is not None else None)
                        if (m is not None and not agent.problems) else {},
            "approved": approved_copy if isinstance(approved_copy, dict) else None,
            "granted": granted,
            "links": [{"from": ln["from"], "allow": list(ln["allow"]),
                       "askFirst": ln["askFirst"]} for ln in links if ln["to"] == agent.id],
            "backend": backend,
            # What a focused agent's program said it did, newest last. For the
            # page only: it holds every asker's words, and the person's.
            "did": focused.read(agent.id)[-12:] if page and backend["focused"] else [],
            "alsoLoads": also,
            **more.row(agent, entry, state, why, backend, start_why, saved, judged)})
    return out


def _detected_pins(cfg, tools) -> dict:
    """{"mcp:NAME": "<definition fingerprint>"} for each tool the manifest
    names (`mcp:`/`cli:`) that is found on this machine now, as the switches
    pin it (tooldetect's `fp`). A tool not found is missing: it is off until
    it is, and an approval holds no pin for it (`_app_pins`)."""
    named = [x for x in (tools or []) if isinstance(x, str) and DETECTED_KEY.fullmatch(x)]
    if not named:
        return {}
    try:
        import tooldetect
        found = {x["id"]: x for x in tooldetect.scan_cached(cfg)["tools"]}
    except Exception:
        return {}
    return {x: found[x]["fp"] for x in named
            if x in found and found[x].get("found") and _BARE_FP.fullmatch(found[x].get("fp") or "")}


def _bar_set(key: str, value) -> str:
    """Write one setting the way the pages' s.put does (G1 item 7):
    `omarchy bar set duaneoca.agentvoice KEY JSON --json`, an argv list,
    never a shell. "" when it was written, else why not. The only setting
    writer in Python; only `app revoke` calls it, and only for crewLinks and
    appAgentApprovals (a test holds both)."""
    import shutil
    import subprocess
    text = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    exe = shutil.which("omarchy")
    if exe is None:
        return "omarchy is not on PATH"
    try:
        done = subprocess.run([exe, "bar", "set", PLUGIN_ID, key, text, "--json"],
                              stdin=subprocess.DEVNULL, capture_output=True, timeout=30,
                              check=False)
    except subprocess.TimeoutExpired:
        return "omarchy bar set did not finish in time"
    except OSError as e:
        return f"omarchy bar set could not be run ({e.strerror})"
    if done.returncode != 0:
        said = done.stderr.decode("utf-8", "replace").strip().splitlines()
        said = "".join(c for c in (said[0] if said else "") if c.isprintable())[:160]
        return f"omarchy bar set failed (exit {done.returncode}{': ' + said if said else ''})"
    return ""


#: One argv element is at most 128 KiB on Linux (MAX_ARG_STRLEN); a value
#: past this is refused before anything is written.
BAR_SET_MAX = 120 * 1024

APP_USAGE = ("usage: agentvoice app list [--json [--page]] | show ID [--json] | check PATH [--json] "
             "| draw PATH [--show] "
             "| change ID < request | confirm < request | held --json [--page] | revoke ID "
             "| remove ID | wake-check [--json]")


def cli_app(args: list[str], stdin, out, err, cfg=None, setter=None) -> int:
    """`agentvoice app list|show|check|revoke` (G1 items 5, 6, 7). There is
    no approve verb, and nothing here approves: approval is the person's, on
    the Application Agents tab, because an agent with a shell could run any
    verb this has. `check PATH` reads a manifest folder and says what is
    wrong with it, approving nothing. `revoke ID` is the one writer of
    `crewLinks` outside the Crew map and of `appAgentApprovals` outside the
    tab; the tab's Revoke and Remove run it."""
    from speech_text import safe_for_terminal as plain
    verb, rest = (args[0], args[1:]) if args else ("", [])
    as_json = "--json" in rest
    rest = [a for a in rest if a != "--json"]
    page = verb == "list" and as_json and "--page" in rest
    if page:
        # What only the person may see too: the settings page's own poll. An
        # agent that runs it is asked about, or refused (the hook).
        rest.remove("--page")
    if verb in ("list", "show"):
        # The one place the key is made (tooldetect.tool_key, 0600): the tab
        # asks this for the fingerprint it will approve.
        import tooldetect
        tooldetect.tool_key()
    if verb == "held" and as_json and rest in ([], ["--page"]):
        import held_report
        print(json.dumps(held_report.top(cfg or Config(), bool(rest)), ensure_ascii=False),
              file=out)
        return 0
    if verb == "list" and not rest:
        report = (cfg or Config()).app_report(page)
        if as_json:
            print(json.dumps(report, ensure_ascii=False), file=out)
            return 0
        if report["why"]:
            print(plain(f"no application agents: {report['why']}"), file=out)
        for a in report["agents"]:
            line = f"{a['id']}  {a['state']}"
            if a["name"]:
                line += f"  {a['name']}"
            if a["why"]:
                line += f"  ({a['why']})"
            print(plain(line), file=out)
        for r in report["refused"]:
            print(plain(f"{r['folder']}  refused  ({r['why']})"), file=out)
        if not report["agents"] and not report["refused"] and not report["why"]:
            print("no application agents", file=out)
        return 0
    if verb == "show" and len(rest) == 1:
        report = (cfg or Config()).app_report()
        found = next((a for a in report["agents"] if a["id"] == rest[0]), None)
        if found is None:
            print(plain(f"no application agent {rest[0][:48]}"
                        + (f": {report['why']}" if report["why"] else "")), file=err)
            return 1
        if as_json:
            print(json.dumps(found, ensure_ascii=False), file=out)
            return 0
        for key in ("id", "name", "wakePhrase", "job", "state", "why"):
            print(plain(f"{key}: {found[key]}"), file=out)
        if found["changed"]:
            print(plain("changed: " + ", ".join(found["changed"])), file=out)
        if found["granted"]:
            print(plain("granted: " + json.dumps(found["granted"], ensure_ascii=False)), file=out)
        if found["asks"]:
            print(plain("asks: " + json.dumps(found["asks"], ensure_ascii=False)), file=out)
        print(plain("links in: " + (", ".join(f"{ln['from']} ({'/'.join(ln['allow'])})"
                                              for ln in found["links"]) or "none")), file=out)
        b = found["backend"]
        print(plain(f"backend: {b['program'] or '?'} "
                    + (f"cannot: {b['why']}" if not b["ok"]
                       else "focused, not enforced: told to keep to its job, for you only"
                       if b["focused"] else "can run it")), file=out)
        return 0
    if verb == "check" and len(rest) == 1:
        got = _check_manifest(rest[0], cfg or Config())
        if as_json:
            print(json.dumps(got, ensure_ascii=False), file=out)
        elif got["ok"]:
            print(plain(f"{got['id']}: no problems found (nothing was approved)"), file=out)
            if got.get("settings"):
                print("What each setting on its page comes to:", file=out)
            for s in got.get("settings", ()):
                print(plain(f"  {s['label']} ({s['key']}): {s['says']}"), file=out)
        else:
            for p in got["problems"]:
                print(plain(f"{got['id'] or rest[0][:80]}: {p}"), file=out)
        for w in got.get("warnings", ()) if not as_json else ():
            print(plain(f"{got['id'] or rest[0][:80]}: worth knowing: {w}"), file=out)
        return 0 if got["ok"] else 1
    if verb == "draw" and rest:
        return _draw(rest, err)
    if verb == "revoke" and len(rest) == 1:
        return _revoke(rest[0], out, err, cfg, setter or _bar_set)
    if verb == "remove" and len(rest) == 1:
        return _remove(rest[0], out, err, cfg, setter or _bar_set)
    if verb == "wake-check" and not rest:
        return _wake_check_cli(cfg or Config(), as_json, out, err)
    print(APP_USAGE, file=err)
    return 2


def _draw(rest: list[str], err) -> int:
    """`app draw PATH`: a draft's page, drawn by the previews of the checkout
    (bench/preview/draft.py) in a scratch folder. It approves and saves nothing."""
    import agentvoice_skill
    import subprocess
    root = agentvoice_skill.source_root()
    script = root / "bench" / "preview" / "draft.py" if root else None
    if script is None or not script.is_file():
        print("the drawing tool (bench/preview/draft.py) is not in this install", file=err)
        return 1
    return subprocess.run([sys.executable, "-B", str(script), *rest], check=False).returncode


# --- the measured wake-phrase check (G1 amendment 4) -----------------------------------

#: The rule for naming a phrase as the cause of false wakes "alone". Every
#: phrase is scored on its own pass over the clips of ordinary talk, so for
#: each there are two counts: the clips it woke, and the clips it woke where
#: no other listened-for phrase (the main phrase included) did. A phrase is
#: named only from the second count, as a share of all the clips that woke
#: anything. With N phrases an even share is 1/N, so a fixed small threshold
#: would flag nearly every phrase once there are several: a phrase is named
#: when its alone-share is at least WAKE_EVEN_FACTOR times an even share and
#: at least WAKE_ALONE_MIN.
WAKE_EVEN_FACTOR = 2
WAKE_ALONE_MIN = (1, 5)
WAKE_RULE = ("A phrase is named when the clips it wakes on its own (no other phrase you listen for wakes "
             "on them) are at least twice an even share of all the false wakes, and at least 20% of them.")

#: How long the scoring itself may take (seconds). Making the test speech the
#: first time (a few minutes of speech synthesis) is not counted. Measured on
#: this machine: about 14 seconds a phrase for the 480 stored clips, so ten
#: minutes is room for some forty phrases and stops a run that is stuck.
WAKE_SCORE_SECONDS = 600

#: The words the tab shows with every figure. FINDINGS "False wakes against
#: the number of names listened for": synthesized speech, the first stage
#: only, one-word names; neither a shared word nor a multi-word phrase was
#: measured.
WAKE_CAVEAT = ("Relative, from synthesized speech, first stage only: compare phrases with each "
               "other, not with how often it wakes in your room. Multi-word phrases and a word "
               "shared between phrases were not measured.")


def _load_wake_crowd():
    """bench/app-agents/wake_crowd.py as a module, or (None, why). The bench
    is in the clone, not every install, and needs numpy, Piper and Vosk."""
    import importlib.util
    path = Path(__file__).resolve().parent.parent / "bench" / "app-agents" / "wake_crowd.py"
    if not path.is_file():
        return None, "the wake test (bench/app-agents/wake_crowd.py) is not in this install"
    try:
        spec = importlib.util.spec_from_file_location("wake_crowd", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        import wake_listen  # noqa: F401  (the daemon's own wake path)
        mod.wake_listen = sys.modules["wake_listen"]
        return mod, ""
    except Exception as e:                       # a missing model or module: say which
        return None, f"the wake test cannot run here ({type(e).__name__}: {str(e)[:120]})"


def _listened_phrases(cfg) -> tuple[str, list[dict]]:
    """The main wake phrase and every other phrase the wake engine listens
    for, in the order the daemon adds them: each voice agent that is on and
    listened for, each application agent approved now and listened for."""
    main = " ".join(str(cfg.get_str("phrase")).lower().split())
    out = []
    for s in cfg.agents():
        if s.get("listen", True) is True and s.get("name"):
            out.append({"phrase": s["name"], "who": s.get("label") or s.get("id") or s["name"]})
    for s in cfg.app_agents():
        if s.get("listen", True) is True and s.get("name"):
            out.append({"phrase": s["name"], "who": s.get("label") or s.get("id") or s["name"]})
    return main, out


class _WakeRefusal(Exception):
    pass


def _score_in_child(crowd, main, wanted, clips, progress, limit):
    """Each phrase on a pass of its own, in a child process killed at `limit`
    seconds, so a feed that blocks cannot outlive the deadline. Returns
    ((sets, unheard), "") or (None, why). sets: phrase -> clip indexes it woke."""
    import multiprocessing
    ctx = multiprocessing.get_context("fork")
    recv, send = ctx.Pipe(duplex=False)

    def work():
        try:
            sets, unheard = {}, {}
            with contextlib.redirect_stdout(sys.stderr):   # the wake path prints what it rejects
                passes = [""] + [w["phrase"] for w in wanted if w["phrase"] != main]
                for i, ph in enumerate(passes):
                    pipe, reset = crowd.vosk_pipe(main)
                    pipe._choose_names([ph] if ph else [])
                    if ph and ph not in set(pipe.names):
                        unheard[ph] = dict(pipe.unheard).get(ph, "the wake engine cannot hear it")
                        continue
                    if progress:
                        progress(f"scoring {ph or main!r} ({i + 1} of {len(passes)})")
                    key = ph or main
                    sets[key] = [n for n, pcm in enumerate(clips)
                                 if crowd.feed(pipe, pcm, crowd.wake_listen, reset) == key]
            send.send(("ok", sets, unheard))
        except BaseException as e:                         # reported, never raised in the child
            send.send(("err", f"{type(e).__name__}: {str(e)[:120]}"))
        finally:
            send.close()

    child = ctx.Process(target=work, daemon=True)
    child.start()
    send.close()
    try:
        got = recv.recv() if recv.poll(limit) else None
    except EOFError:
        got = ("err", "the scoring process ended without an answer")
    finally:
        if child.is_alive():
            child.kill()
        child.join(5)
        recv.close()
    if got is None:
        return None, (f"scoring took longer than {int(limit) if limit >= 1 else limit} seconds and was stopped; "
                      f"nothing is shown as clean")
    if got[0] != "ok":
        return None, f"the wake test failed ({got[1]})"
    return ({k: set(v) for k, v in got[1].items()}, got[2]), ""


def _wake_check(cfg, crowd=None, out_dir: Path | None = None, progress=None,
                deadline_s: float | None = None) -> dict:
    """Score the listened-for phrases through the first stage on the stored
    clips of ordinary talk (wake_crowd), each phrase on a pass of its own
    next to the main phrase. {"ok", "why", "caveat", "rule", "main",
    "negatives", "measured", "false", "main_fired", "main_alone",
    "phrases": [{"phrase", "who", "heard", "why", "fired", "alone", "share",
    "large"}]}: `fired` the clips the phrase woke, `alone` those where no
    other listened-for phrase did, `share` alone / false. `ok` is False,
    with `why`, when it cannot run here, scored nothing, or ran past the
    deadline (WAKE_SCORE_SECONDS, not counting first-time synthesis)."""
    from fractions import Fraction
    main, wanted = _listened_phrases(cfg)
    base = {"ok": False, "why": "", "caveat": WAKE_CAVEAT, "rule": WAKE_RULE, "main": main,
            "negatives": 0, "measured": 0, "false": 0, "main_fired": 0, "main_alone": 0,
            "phrases": []}
    if not cfg.settings_readable():
        return {**base, "why": "the settings can't be read"}
    if not main:
        return {**base, "why": "there is no main wake phrase to test against"}
    if crowd is None:
        crowd, why = _load_wake_crowd()
        if crowd is None:
            return {**base, "why": why}
    out_dir = out_dir or (DATA_DIR / "wake-check")
    limit = WAKE_SCORE_SECONDS if deadline_s is None else deadline_s
    try:
        manifest_file = out_dir / "manifest.json"
        inside = out_dir.resolve()

        def readable(path: Path) -> Path:
            """`path` resolved, which must lie inside the clips folder."""
            real = path.resolve()
            if not real.is_relative_to(inside) or not real.is_file():
                raise _WakeRefusal(f"{path.name} is not a file inside {out_dir}")
            return real
        if progress:
            progress("reading the test speech" if manifest_file.exists()
                     else "making the test speech once (a few minutes)")
        manifest = json.loads(readable(manifest_file).read_text()) if manifest_file.exists() \
            else crowd.make(out_dir)
        import wave
        clips = []
        for m in manifest:
            if m.get("want"):
                continue
            with wave.open(str(readable(out_dir / str(m["file"])))) as w:
                clips.append(w.readframes(w.getnframes()))
        if not clips:
            return {**base, "why": "there are no clips of ordinary talk to score against"}
        scored, why = _score_in_child(crowd, main, wanted, clips, progress, limit)   # synthesis above is not counted
        if scored is None:
            return {**base, "why": why}
        sets, unheard = scored
    except _WakeRefusal as e:
        return {**base, "why": str(e)}
    except Exception as e:
        return {**base, "why": f"the wake test failed ({type(e).__name__}: {str(e)[:120]})"}
    n = len(clips)
    any_fired = set().union(*sets.values()) if sets else set()
    false = len(any_fired)

    def alone(key):
        others = set().union(*[s for k, s in sets.items() if k != key]) if len(sets) > 1 else set()
        return sets[key] - others
    measured = len(sets)                       # the main phrase and each phrase that could be heard
    rows = []
    for w in wanted:
        ph = w["phrase"]
        if ph == main:
            continue
        k = len(sets.get(ph, ()))
        al = len(alone(ph)) if ph in sets else 0
        share = round(al / false, 3) if false else 0.0
        rows.append({"phrase": ph, "who": w["who"], "heard": ph in sets, "why": unheard.get(ph, ""),
                     "fired": k, "alone": al, "share": share,
                     "large": bool(false) and Fraction(al, false) >= max(Fraction(*WAKE_ALONE_MIN),
                                                                         Fraction(WAKE_EVEN_FACTOR, measured))})
    return {**base, "ok": True, "negatives": n, "measured": measured, "false": false,
            "main_fired": len(sets[main]), "main_alone": len(alone(main)), "phrases": rows}


def _wake_check_cli(cfg, as_json: bool, out, err) -> int:
    """`app wake-check [--json]`: the measured check, on demand. Progress to
    stderr; the result as one JSON line on stdout. Exit 1 when it cannot run
    (the reason is in the result too)."""
    got = _wake_check(cfg, progress=lambda s: print(s, file=err, flush=True))
    if as_json:
        print(json.dumps(got, ensure_ascii=False), file=out)
    else:
        if not got["ok"]:
            print(f"agentvoice: the wake check cannot run: {got['why']}", file=err)
        else:
            print(f"{got['false']}/{got['negatives']} clips of ordinary talk woke something; the main "
                  f"phrase woke {got['main_fired']} ({got['main_alone']} on its own)", file=out)
            for r in got["phrases"]:
                note = "" if r["heard"] else f"  (cannot be heard: {r['why']})"
                print(f"  {r['phrase']}: woke {r['fired']}, {r['alone']} on its own"
                      f"{'  <- named' if r['large'] else ''}{note}", file=out)
            print(got["rule"], file=out)
            print(got["caveat"], file=out)
    return 0 if got["ok"] else 1


def _check_manifest(where: str, cfg: "Config") -> dict:
    """`app check PATH`: the manifest folder at PATH (or the folder of the
    manifest.json named), read and checked as the daemon would read it,
    against the voice agents and the application agents there are; nothing
    approved, nothing written. {"ok", "id", "problems", "warnings", "settings"}:
    a warning is worth knowing and refuses nothing; `settings` is what each
    setting comes to on the program the manifest suggests."""
    import appagents
    try:
        p = Path(where).expanduser()
        folder = p.parent if p.name == "manifest.json" else p
        folder = Path(os.path.abspath(folder))
    except (OSError, ValueError, RuntimeError) as e:
        return {"ok": False, "id": "", "problems": [f"that path cannot be used ({type(e).__name__})"]}
    if not cfg.settings_readable():
        return {"ok": False, "id": folder.name[:48],
                "problems": ["the settings can't be read, so it cannot be checked against them"]}
    taken = cfg._app_taken()
    home, home_why = resolve_claude_home()
    try:
        root_fd = os.open(str(folder.parent), os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    except OSError as e:
        return {"ok": False, "id": folder.name[:48],
                "problems": [f"its folder cannot be opened ({e.strerror})"]}
    try:
        agent = appagents._read_agent(root_fd, folder.name, folder.parent, key=None,
                                      claude_home=home,
                                      find_skill=appagents.installed_finder(home),
                                      keep=False, env=None, taken_names=taken["names"])
    finally:
        os.close(root_fd)
    problems = list(agent.problems)
    warnings, settings = [], []
    if agent.ok:
        appagents._claims([agent.id], {agent.id: agent}, (), taken)
        problems = list(agent.problems)
        m = agent.manifest
        here = os.path.realpath(folder)
        installed = cfg.app_view().listing.valid()
        replaces = ""
        if any(a.id == m["id"] and not a.ok and os.path.realpath(a.folder) != here
               for a in cfg.app_view().listing.agents):
            replaces = (f"there is an application agent {m['id']} already, which can't be used as it is; "
                        "this one would take its place")
        for other in installed:
            if os.path.realpath(other.folder) == here:
                continue
            om = other.manifest
            if om["id"] == m["id"]:
                # A draft of one that is installed takes its place, so what that
                # one holds is free to it. Another agent under its id is refused.
                if om["name"] != m["name"] and om["wakePhrase"] != m["wakePhrase"]:
                    problems.append(f"the id {m['id']} is taken by the application agent {other.id}: another agent "
                                    "needs an id of its own, and a new version of that one keeps its name or its wake phrase")
                else:
                    replaces = f"{m['id']} is installed already; this was checked as the version that replaces it"
                continue
            if appagents._fold(om["wakePhrase"]) == appagents._fold(m["wakePhrase"]):
                problems.append(f"its wake phrase is the application agent {other.id}'s")
            if appagents._fold(om["job"]) == appagents._fold(m["job"]):
                problems.append(f"the same job as {other.id}")
        if home is None and home_why:
            problems.append(home_why)
        warnings = list(agent.warnings) + ([replaces] if replaces else [])
        if agent.format == appagents.FORMAT_2:
            warnings += [f"nothing names {n[:64]}, so it is never read"
                         for n in appagents.unnamed_files(folder, m)]
            have = {a.id for a in cfg.app_view().listing.agents}
            warnings += [f"asks names {a}, which is not installed" for a in m.get("asks", [])
                         if a not in have]
            approvals = cfg._values.get("appAgentApprovals", [])
            warnings += [f"asks names {a.id}, which waits to be approved: until it is, nothing can ask it"
                         for a in installed if a.id in m.get("asks", [])
                         and not appagents.is_approved(a, approvals)]
            warnings += _worth_knowing(agent, installed)
            if agent.page is not None:
                import appindex
                import appsettings
                warnings += appsettings.places_worth_saying(agent.page, m["tools"], appindex.SKIP)
                answer = {r: appagents.rule_answer(m["model"]["program"], r)
                          for r in appagents.SETTING_RULES}
                settings = appsettings.explain(agent.page, lambda r: "" if answer[r]
                                               == appagents.ENFORCED else answer[r][len(appagents.REFUSED):])
                warnings += [f"on {m['model']['program']}, the program it suggests, it would not start: "
                             f"{s['label']} is {s['says']}" for s in settings
                             if s["how"] == "rule" and "NOT held" in s["says"]]
    return {"ok": not problems, "id": agent.id[:48], "problems": problems, "warnings": warnings,
            "settings": settings}


#: Tools of Claude Code's that no format 2 agent is handed, and what to use.
_NOT_HANDED = re.compile(r"\b(Glob|Grep)\b")


def _worth_knowing(agent, installed) -> list[str]:
    """What the check says of a format 2 agent that is no mistake in any one
    file: each names what to do about it."""
    m, out = agent.manifest, []
    if "index" in m["tools"]:
        others = [a.manifest["name"] for a in installed
                  if a.id != m["id"] and "index" in a.manifest["tools"]]
        if others:
            out.append(f"{others[0]} has the index tool too. For now only one agent may have it: with two, "
                       "each finds only what both may see. Take index out, and ask "
                       f"{others[0]} for places through asks")
    elif "read" in m["tools"]:
        out.append("it has read without index: it opens files it is given the path of, and finds none by itself")
    said = _NOT_HANDED.search(agent.instructions or "")
    if said:
        out.append(f"its instructions name {said[0]}, which it is not given: to look for files it has "
                   "index_search and folder_list, from the index tool")
    if m.get("excludedPaths") is None and ({"read", "index"} & set(m["tools"])
                                           or "file" in (m.get("watches") or {}).get("kinds", ())):
        out.append('it has no excludedPaths, so the built-in list of keys, passwords and private files is not '
                   'refused to it. "excludedPaths": {} puts that list on')
    if "window" in (m.get("watches") or {}).get("kinds", ()) and "says_" not in (agent.instructions or ""):
        out.append("it may watch windows, and its instructions never say to give watch_add the words to look for "
                   "(says_finished, says_answer, says_error): without them a window only tells when it closes")
    return out


#: How long `app revoke` waits for another revoke to finish before it
#: refuses (they are serialised by a lock file in the runtime folder).
REVOKE_LOCK_WAIT_S = 10.0


def _revoke_lock_path() -> Path:
    return RUNTIME_DIR / "app-revoke.lock"


@contextlib.contextmanager
def _revoke_lock():
    """Hold the revoke lock (flock on a file in the runtime folder) for the
    whole read-check-write, so two revokes never write from one reading.
    Yields "" when held, else why it could not be."""
    import fcntl
    path = _revoke_lock_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        fd = os.open(path, os.O_RDWR | os.O_CREAT | getattr(os, "O_CLOEXEC", 0)
                     | getattr(os, "O_NOFOLLOW", 0), 0o600)
    except OSError as e:
        yield f"its lock file cannot be opened ({e.strerror})"
        return
    try:
        deadline = time.monotonic() + REVOKE_LOCK_WAIT_S
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    yield "another revoke is still running; try again when it has finished"
                    return
                time.sleep(0.05)
            except OSError as e:
                yield f"its lock file cannot be locked ({e.strerror})"
                return
        yield ""
    finally:
        os.close(fd)        # closing drops the lock


def _canon(value) -> str:
    """One spelling of a settings value, to tell whether it changed."""
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def _revoke(agent_id: str, out, err, cfg, setter) -> int:
    """`app revoke ID` (G1 item 7): drop the approval entry and every link to
    or from ID, check the new links with crew_links.check_write, and write
    the links first and the approvals second, so a failure between the two
    leaves an approved agent with fewer links, never links a later manifest
    with the same id would inherit.

    Only an id that can be an application agent's (not reserved, not a voice
    agent's) and that one really claims (an approval entry, or a folder of
    that name; a folder that cannot be looked in refuses). Two revokes run
    one after the other (a lock file), and the settings are read again just
    before each write: if either list changed since they were read -- the
    person saved the Crew map or the tab meanwhile -- nothing more is
    written, as `crew check` refuses a stale page.

    What this cannot close: a link the Crew map saves after revoke's final
    read can survive, because the shell writes without a lock revoke could
    share. Such a link names an id with no approval, so it counts for
    nothing (crew_links holds it as waiting), and `crew check` refuses new
    links to unknown ids."""
    if not _AGENT_ID.fullmatch(agent_id):
        print(APP_USAGE, file=err)
        return 2

    def refuse(why: str) -> int:
        print(f"agentvoice: nothing was revoked: {why}", file=err)
        return 1

    with _revoke_lock() as locked:
        if locked:
            return refuse(locked)
        return _revoke_locked(agent_id, out, err, cfg, setter, refuse)


RENAME_NOREPLACE = 1


def _renameat2(src_fd: int, src: str, dst_fd: int, dst: str, flags: int = RENAME_NOREPLACE) -> None:
    """renameat2(2) through libc (glibc 2.28 or newer), so the move fails
    instead of replacing anything at the destination. Raises OSError."""
    import ctypes
    fn = _renameat2_fn()
    if fn is None:
        raise OSError(errno.ENOSYS, "renameat2 is not available")
    if fn(src_fd, os.fsencode(src), dst_fd, os.fsencode(dst), flags) != 0:
        e = ctypes.get_errno()
        raise OSError(e, os.strerror(e))


def _renameat2_fn():
    """libc's renameat2, or None when this libc has none."""
    import ctypes
    try:
        libc = ctypes.CDLL(None, use_errno=True)
        fn = libc.renameat2
    except (OSError, AttributeError):
        return None
    fn.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
    fn.restype = ctypes.c_int
    return fn


def _trash_target(agent_id: str):
    """What `app remove` moves through, opened without following a link:
    (root_fd, agent_fd, trash_fd, why). The manifests folder is resolved and
    opened once (root_fd); the agent's folder and `.trash` are opened
    relative to it with O_NOFOLLOW|O_DIRECTORY, so the folder that is later
    moved is the one that was looked at (agent_fd, which the caller
    fstat()s). (None, None, None, "") when there is no folder to move;
    (None, None, None, why) when it must not be moved. The caller closes the
    fds."""
    try:
        root = Path(os.path.realpath(app_agents_dir()))
        root_fd = os.open(str(root), os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    except FileNotFoundError:
        return None, None, None, ""
    except OSError as e:
        return None, None, None, f"the manifests folder cannot be opened ({e.strerror})"
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
    agent_fd = trash_fd = None
    try:
        try:
            agent_fd = os.open(agent_id, flags, dir_fd=root_fd)
        except FileNotFoundError:
            os.close(root_fd)
            return None, None, None, ""
        except OSError:
            raise OSError(0, f"{agent_id} is not a real folder (a link or a file)") from None
        # Only a folder that is to be moved needs renameat2: an approval with
        # no folder can still be revoked where it is missing.
        if _renameat2_fn() is None:
            raise OSError(0, "this system has no renameat2 (glibc 2.28 or newer), so a folder cannot be moved safely")
        try:
            os.mkdir(".trash", 0o700, dir_fd=root_fd)
        except FileExistsError:
            pass
        try:
            trash_fd = os.open(".trash", flags, dir_fd=root_fd)
        except OSError:
            raise OSError(0, ".trash is not a real folder (a link or a file)") from None
        return root_fd, agent_fd, trash_fd, ""
    except OSError as e:
        for fd in (root_fd, agent_fd, trash_fd):
            if fd is not None:
                os.close(fd)
        return None, None, None, (e.strerror or str(e)) if e.errno in (None, 0) else \
            f"{agent_id} or its .trash cannot be used ({e.strerror})"


def _remove(agent_id: str, out, err, cfg, setter) -> int:
    """`app remove ID`: `app revoke ID`, then the folder `<folder>/ID` moved
    to `<folder>/.trash/ID-<time>-<random>`, all under the revoke lock.

    Before anything is opened or revoked: a reserved id or a voice agent's id
    is refused. The manifests folder is opened once, resolved, and the agent
    folder and `.trash` are opened from it without following links, so a link
    (to anywhere) is refused, not followed. The agent folder is fstat()ed;
    the move is renameat2 with RENAME_NOREPLACE (no replacing, and nothing
    done where renameat2 is missing); after it the moved entry's
    (st_dev, st_ino) must be the folder that was opened, or the person is told
    it is not. The folder moves only after the revoke fully worked (code 0)."""
    if not _AGENT_ID.fullmatch(agent_id):
        print(APP_USAGE, file=err)
        return 2

    def refuse(why: str) -> int:
        print(f"agentvoice: nothing was removed: {why}", file=err)
        return 1

    cfg = cfg or Config()
    if not cfg.settings_readable():
        return refuse("the settings can't be read")
    if agent_id in APP_RESERVED_IDS:
        return refuse(f"{agent_id} is a reserved id, never an application agent's")
    if any(s["id"] == agent_id for s in cfg._agents()[2]):
        return refuse(f"{agent_id} is a voice agent; remove it on Agents → Advanced")
    with _revoke_lock() as locked:
        if locked:
            return refuse(locked)
        root_fd, agent_fd, trash_fd, why = _trash_target(agent_id)
        if why:
            return refuse(why)
        import appsettings
        if root_fd is None and not appsettings.entries_for(cfg, agent_id) \
                and os.path.lexists(appsettings.root() / agent_id):
            # Only its choices are left, of a Remove that could not finish or a
            # folder deleted by hand.
            # Whatever a revoke cut short left goes too, or it is run again.
            # The links are looked at again last: the Crew map writes without
            # this lock.
            left = (_still_there(agent_id) or _unshare(agent_id, 5.0) or _still_there(agent_id)
                    or appsettings.trash(agent_id))
            if left:
                return refuse(left)
            print(f"{agent_id} was gone; what you had chosen for it is now in the trash too",
                  file=out)
            return 0
        try:
            opened = os.fstat(agent_fd) if agent_fd is not None else None
            code = _revoke_locked(agent_id, out, err, cfg, setter, lambda w: (
                print(f"agentvoice: nothing was revoked or removed: {w}", file=err) or 1))
            if code != 0:
                return code
            # What the person chose for it first: if that cannot be moved, the
            # manifest stays, so this can be run again, and no later agent of
            # the id starts from what is left.
            left = appsettings.trash(agent_id)
            if left:
                print(f"agentvoice: {agent_id} was revoked, but not removed: {left}; run "
                      f"`agentvoice app remove {agent_id}` again", file=err)
                return 1
            if root_fd is None:
                print(f"{agent_id} had no folder to move", file=out)
                return 0
            name = ""
            for _ in range(20):
                # Right before the move: the name still leads to the folder opened.
                try:
                    now = os.stat(agent_id, dir_fd=root_fd, follow_symlinks=False)
                except OSError as e:
                    print(f"agentvoice: {agent_id} was revoked, but its folder was not moved "
                          f"({e.strerror})", file=err)
                    return 1
                if (now.st_dev, now.st_ino) != (opened.st_dev, opened.st_ino):
                    print(f"agentvoice: {agent_id} was revoked, but its folder was not moved: it is "
                          f"not the folder that was checked (it was replaced while this ran)", file=err)
                    return 1
                import secrets
                name = f"{agent_id}-{time.strftime('%Y%m%d-%H%M%S')}-{secrets.token_hex(4)}"
                try:
                    _renameat2(root_fd, agent_id, trash_fd, name)
                    break
                except FileExistsError:
                    continue
                except OSError as e:
                    print(f"agentvoice: {agent_id} was revoked, but its folder was not moved "
                          f"({e.strerror})", file=err)
                    return 1
            else:
                print(f"agentvoice: {agent_id} was revoked, but its folder was not moved: "
                      f"no free name in .trash", file=err)
                return 1
            try:
                moved = os.stat(name, dir_fd=trash_fd, follow_symlinks=False)
            except OSError as e:
                print(f"agentvoice: {agent_id} was revoked and a folder was moved to .trash/{name}, "
                      f"but it could not be checked ({e.strerror})", file=err)
                return 1
            if (moved.st_dev, moved.st_ino) != (opened.st_dev, opened.st_ino):
                print(f"agentvoice: {agent_id} was revoked, but what was moved to .trash/{name} is "
                      f"not the folder that was checked (it was replaced while this ran); "
                      f"look at it before keeping or deleting it", file=err)
                return 1
            import focused
            focused.forget(agent_id)        # what a focused agent did, with it
            print(f"removed {agent_id}: its folder is now .trash/{name}", file=out)
            return 0
        finally:
            for fd in (root_fd, agent_fd, trash_fd):
                if fd is not None:
                    os.close(fd)


def _revoke_locked(agent_id, out, err, cfg, setter, refuse) -> int:
    import crew_links
    cfg = cfg or Config()
    if not cfg.settings_readable():
        return refuse("the settings can't be read")
    if agent_id in APP_RESERVED_IDS:
        return refuse(f"{agent_id} is a reserved id, never an application agent's")
    if any(s["id"] == agent_id for s in cfg._agents()[2]):
        return refuse(f"{agent_id} is a voice agent; remove it on Agents → Advanced")
    # As saved: these are written back, held changes and all.
    approvals = cfg.saved("appAgentApprovals")
    links_raw, quarantine_raw = cfg.saved("crewLinks"), cfg.saved("crewQuarantine")
    if not isinstance(approvals, list):
        return refuse("appAgentApprovals is not a list; fix it on the Application Agents tab")
    if not isinstance(links_raw, list):
        return refuse("crewLinks is not a list; fix the links on the Crew map first")
    entry = any(isinstance(e, dict) and e.get("id") == agent_id for e in approvals)
    folder = _manifest_state(agent_id)
    if folder == "unknown":
        return refuse(f"whether {app_agents_dir()} has a folder {agent_id} cannot be told")
    if not entry and folder == "absent":
        return refuse(f"{agent_id} is not an application agent (no approval and no manifest "
                      f"folder of that id)")
    snapshot = (_canon(approvals), _canon(links_raw), _canon(quarantine_raw))
    new_approvals = [e for e in approvals
                     if not (isinstance(e, dict) and e.get("id") == agent_id)]
    new_links = [ln for ln in links_raw
                 if not (isinstance(ln, dict) and agent_id in (ln.get("from"), ln.get("to")))]
    apps, held, why = cfg.app_state()
    if why:
        return refuse(f"the crew links without it cannot be checked ({why})")
    known = ["main"] + [s["id"] for s in cfg.all_agents()]
    got, why = crew_links.check_write(new_links, quarantine_raw, known, saved_links=links_raw,
                                      saved_quarantine=quarantine_raw,
                                      apps=apps - {agent_id}, held=held | {agent_id})
    if got is None:
        return refuse(f"the crew links without it cannot be saved ({why}); "
                      f"fix them on the Crew map first")
    writes = []
    if len(new_links) != len(links_raw):
        writes.append(("crewLinks", got["crewLinks"]))
    if len(new_approvals) != len(approvals):
        writes.append(("appAgentApprovals", new_approvals))
    for key, value in writes:
        size = len(json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode())
        if size > BAR_SET_MAX:
            return refuse(f"{key} is {size // 1024} KiB, too long to write through "
                          f"`omarchy bar set`, which takes the value as one argument (at most "
                          f"{BAR_SET_MAX // 1024} KiB) and has no other way in; remove "
                          f"{agent_id}'s entry from {key} in {SHELL_JSON} by hand")
    expect = snapshot
    for i, (key, value) in enumerate(writes):
        # Read again just before writing: a list the person changed since
        # the reading above would be overwritten by one built before it.
        now = Config()
        if not now.settings_readable():
            return _refuse_partial(err, i, writes, "the settings can't be read now")
        current = tuple(_canon(now.saved(k)) for k in ("appAgentApprovals", "crewLinks",
                                                       "crewQuarantine"))
        if current != expect:
            return _refuse_partial(err, i, writes,
                                  "the crew links or the approvals changed outside Settings "
                                  "while this was being saved, so it was not; run it again")
        failed = setter(key, value)
        if failed:
            done = "" if i == 0 else " (the links were already removed)"
            print(f"agentvoice: {key} was not written: {failed}{done}", file=err)
            return 1
        written = _canon(value)
        expect = (written, expect[1], expect[2]) if key == "appAgentApprovals" else \
            (expect[0], written, expect[2])
    dropped = len(links_raw) - len(new_links)
    approved = len(approvals) - len(new_approvals)
    stopped = ""
    if folder != "absent" or approved:
        # Its choices stay, for an approval later; nothing goes on watching.
        import appsettings
        stopped = appsettings.stop_all(agent_id)
        if stopped:
            print(f"agentvoice: {agent_id}: {stopped}. Its approval is gone, so none of them "
                  f"reports; run `agentvoice app revoke {agent_id}` again", file=err)
    import hold
    forgot = hold.forget(agent_id)
    if forgot or hold.recorded_entry(agent_id) is not None:
        # Its entry is gone, but putting it back would count: not revoked.
        print(f"agentvoice: {agent_id}: {forgot or 'it is still on the record of what you confirmed'}; "
              f"run `agentvoice app revoke {agent_id}` again", file=err)
        return 1
    # Off every note shared with it, whether or not it had an approval, a
    # link or a folder. Not possible: what was revoked stays so, it is said,
    # and _leftover_ids refuses the id until it is.
    unshared = _unshare(agent_id)
    if unshared:
        print(f"agentvoice: {agent_id} is still on the lists of notes shared with it: {unshared}; "
              f"run `agentvoice app revoke {agent_id}` again", file=err)
    if not writes and (unshared or stopped):
        return 1
    # The Crew map and the tab write without this lock, so one may have
    # saved between the last reading and a write: read once more, and never
    # say it was revoked while a link or an approval for it is still there.
    left = _still_there(agent_id)
    if left:
        print(f"agentvoice: {agent_id} is not fully revoked: {left} (saved by another window "
              f"while this ran); run `agentvoice app revoke {agent_id}` again", file=err)
        return 1
    trashed = ""
    if approved or folder != "absent":      # or a revoke before this one was cut short
        # G1 (the person, 2026-12-21): only now that its approval is gone,
        # and never for a revoke that was refused, its own folder in the
        # agents' folders (its notes) goes to the trash, so an agent of this
        # id approved later starts with a fresh one. Never deleted: the
        # person can put it back by hand. One that cannot be moved stays,
        # and approving the id again is refused until it is moved away.
        import agentfs
        try:
            with agentfs._locked():         # no note is written or moved meanwhile
                trashed, unmoved = trash_app_folder(agent_id)
        except (OSError, agentfs.AgentFsError) as e:
            trashed, unmoved = "", str(e)
        if unmoved:
            print(f"agentvoice: {agent_id}'s own folder in {app_trash_dir().parent} was not moved "
                  f"to the trash: {unmoved}; approving {agent_id} again will be refused until "
                  f"that folder is moved away", file=err)
    if not writes:
        print(f"{agent_id} had no approval and no links; nothing to revoke"
              + (f". Its notes folder was moved to the trash as {APP_TRASH}/{trashed}"
                 if trashed else ""), file=out)
        return 0
    print(f"revoked {agent_id}: {'its approval' if approved else 'no approval'} removed, "
          f"{dropped} link{'' if dropped == 1 else 's'} removed"
          + (f", its notes folder moved to the trash as {APP_TRASH}/{trashed}" if trashed else ""),
          file=out)
    return 1 if unshared or stopped else 0


def _unshare(agent_id: str, wait_s: float | None = None) -> str:
    """Take a revoked agent off every note's list of readers; why not, or "".
    `wait_s`: give up on the notes' lock after this long."""
    try:
        import notes
        if wait_s is None:
            notes.forget_agent(agent_id)
        else:
            with notes._locked_within(wait_s):
                notes._forget_locked(agent_id)
        return ""
    except Exception as e:          # noqa: BLE001 -- the revoke stands either way
        return str(e) or type(e).__name__


def _still_there(agent_id: str) -> str:
    """What the settings, read now, still hold for `agent_id` ("" when
    nothing): its approval entry, links to or from it, or that they cannot
    be read (which is not "nothing")."""
    now = Config()
    if not now.settings_readable():
        return "the settings can't be read now, so whether it is gone cannot be told"
    approvals, links = now.saved("appAgentApprovals"), now.saved("crewLinks")
    if not isinstance(approvals, list) or not isinstance(links, list):
        return "the approvals or the crew links are not lists now"
    left = []
    if any(isinstance(e, dict) and e.get("id") == agent_id for e in approvals):
        left.append("its approval")
    n = sum(1 for ln in links if isinstance(ln, dict) and agent_id in (ln.get("from"),
                                                                       ln.get("to")))
    if n:
        left.append(f"{n} link{'' if n == 1 else 's'} to or from it")
    return " and ".join(left) + (" still there" if left else "")


def _refuse_partial(err, i: int, writes: list, why: str) -> int:
    """A revoke stopped before write `i`: say so, and what was written."""
    done = " (the links were already removed; the approval was not)" if i else ""
    print(f"agentvoice: nothing more was revoked: {why}{done}", file=err)
    return 1


def main(argv: list[str]) -> int:
    import sys
    if argv[:1] == ["app"]:
        return cli_app(argv[1:], sys.stdin, sys.stdout, sys.stderr)
    print(APP_USAGE, file=sys.stderr)
    return 2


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
        after, which replaced the traceback that said what really happened.

        No application agent is shown from a run that has ended (E4b2a fix
        round 1, for the popup): `app_agents` is left out and typing to one
        is refused, until the next daemon writes its own."""
        try:
            with self._lock:
                self._context = {k: v for k, v in self._context.items()
                                 if k not in ("app_agents", "app_typing")}
                self.publish("off", app_typing="Agent Voice is not running.")
        except Exception as e:          # noqa: BLE001 -- never over what is unwinding
            try:
                print(f"state: the last write failed ({type(e).__name__})", flush=True)
            except Exception:           # noqa: BLE001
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


#: Sounds a Piper voice cannot say, and what it is given instead. One stressed
#: "dot" makes both ryan voices garble the rest of the sentence, and espeak
#: says it for every "runtime.py" and "example.com": 5 sentences in 5 came
#: back as nonsense, none with the lighter stress (bench/FINDINGS.md). Other
#: words with the same vowel are fine. Each pair is the same length, except
#: the glide mark (ʲ) that espeak writes between two vowels, which ryan-high
#: garbles the rest of the sentence at ("Theo", "video", "real", "see all"):
#: 12 sentences in 27 that had it garbled, none in 25 with it removed. It is
#: removed outright, so it alone may be replaced by nothing. Only ryan-high:
#: ryan-medium and ryan-low were not garbled by it and keep it.
#: A voice matching more than one key gets the pairs of all of them.
MISSPOKEN = {
    "en_US-ryan-": (("d\u02c8\u0251\u02d0t", "d\u02cc\u0251\u02d0t"),),
    "en_US-ryan-high": (("\u02b2", ""),),
}


def respell_phonemes(voice, stem: str) -> None:
    """Make a loaded Piper voice avoid the sounds MISSPOKEN lists for it."""
    pairs = [p for k, v in MISSPOKEN.items() if stem.startswith(k) for p in v]
    if not pairs:
        return
    phonemize = voice.phonemize

    def fixed(text):
        out = []
        for sentence in phonemize(text):
            sentence = list(sentence)
            for old, new in pairs:
                n = len(old)
                i = 0
                while i <= len(sentence) - n:
                    if sentence[i:i + n] == list(old):
                        sentence[i:i + n] = list(new)
                        if not new:      # removed: the next one is now at i
                            continue
                    i += 1
            out.append(sentence)
        return out
    voice.phonemize = fixed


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
            respell_phonemes(self._voice, voice_stem(voice))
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


if __name__ == "__main__":
    # `agentvoice app ...`. Through the module every other one imports, so
    # there is one `runtime` in the process, not this script's copy as well.
    import sys
    import runtime as _runtime
    sys.exit(_runtime.main(sys.argv[1:]))
