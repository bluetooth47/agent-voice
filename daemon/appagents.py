"""Application agent manifests: list, read, check, fingerprint (E1a).

An application agent is a folder under `$XDG_CONFIG_HOME/agentvoice/app-agents/`
named for its id, holding `manifest.json`, its instructions file, optional
`skills/<name>/` and an optional ignore file (G1 item 2). This module reads
those folders and says, for each, either what it is or why it is refused.
It decides nothing about voice agents (it cannot see them: E1b passes what
it needs in `taken`), writes nothing, and approves nothing: approval is the
person's, on the Application Agents tab, and here it is only compared.

Everything it reads is untrusted, and everything fails closed:

- A file is opened one component at a time from the manifests folder with
  O_NOFOLLOW, so a link anywhere (the folder, an agent's folder, a file in
  it, a skill's folder or a file inside it) refuses the agent rather than
  being followed. The one exception is an `installed` skill, which is found
  by name where its program finds skills and followed through a top-level
  link to its real folder (Omarchy's skills are links into /usr/share);
  inside that folder nothing is followed (G1 item 3). A file with more than
  one name (a hard link, which can be a file from anywhere) refuses too, and
  so does a `builtin` skill that a program would find installed (but for
  Agent Voice's own two, which no program finds: skill_delivery).
- The schema is the frozen `docs/app-agents/manifest.schema.json`, held
  here as text because the installed daemon has no docs folder; a test holds
  the two equal. It is checked with the same rules as the stand-in
  `docs/app-agents/schema_check.py`: a key given twice is refused, every
  pattern is matched whole, numbers compare by JSON type, and a schema
  keyword this module cannot judge makes every manifest refused.
- The fingerprint is `tooldetect.fingerprint`, a keyed HMAC under the 0600
  `tool-key`. No key gives "", and "" never counts as approved. It covers
  the manifest's bytes, the instructions file's bytes, every file of every
  named skill (relative path, size, sha256, sorted), a `builtin` skill by
  name, an `installed` skill's real folder, and the Claude Code settings
  folder the skills were looked up in (G1 item 3 and amendment 1: that
  folder comes from E1b's resolver and is passed in here).
- One read, one buffer (G1 item 10): the bytes hashed are the bytes handed
  back (`AppAgent.manifest_bytes`, `instructions_bytes`, and each skill's
  `buffers` when asked for), so a launch never opens a file a second time.

Approval holds only while the fingerprint the person approved equals the one
made now from the files (`approval_refusal`); any change to any covered file
makes it unapproved.

The adapter support table (G1 item 11) is a type here, `empty_table()` and
`table_problem()`, with `backend_refusal()`: an adapter with no table, an
unknown one, a malformed table or a rule it cannot enforce refuses the
manifest, naming the rule.
"""
from __future__ import annotations

import errno
import functools
import hashlib
import hmac
import json
import math
import os
import re
import stat
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

import paths

# tooldetect and datetime are imported where they are used (amendment 7):
# the permission hook imports this module on every tool call of an
# application agent, and most calls never need either.


def __getattr__(name: str):
    """`appagents.tooldetect`, still there for whoever reads it so (a test
    replaces one of its functions), without importing it at the top."""
    if name == "tooldetect":
        import tooldetect
        return tooldetect
    raise AttributeError(name)

# --- limits and frozen lists ---------------------------------------------------

#: The manifest formats there are. Format 1 is read by the same code and
#: gives the same fingerprint as before format 2 existed.
FORMAT = 1
FORMAT_2 = 2
#: The sanity ceiling on application agents (G1 item 19).
CEILING = 64
#: The most a reply to a caller may be capped at: collab.REPORT_MAX (G1 item 1).
REPLY_CEILING = 2000
#: manifest.json, and the instructions file after cleaning (G1 item 1).
MANIFEST_BYTES_MAX = 8 * 1024
INSTRUCTIONS_MAX = 4000
#: Bytes read of an instructions file before cleaning, and of an ignore file.
INSTRUCTIONS_BYTES_MAX = 64 * 1024
IGNORE_BYTES_MAX = 64 * 1024
#: A format 2 agent's settings file (the contract, section 3).
SETTINGS_BYTES_MAX = 16 * 1024
#: A skill's folder, bounded as agentfs bounds one (G1 item 3): files and
#: bytes, plus folders so an empty tree cannot be walked for ever.
SKILL_FILES_MAX = 64
SKILL_BYTES_MAX = 2 * 1024 * 1024
SKILL_DIRS_MAX = 64
#: Entries in one agent's folder, all of it, and in the manifests folder.
FOLDER_ENTRIES_MAX = 1024
LISTING_MAX = 1024

#: The tools the exclusion matcher can judge, in manifest words (G1 item 5).
#: Held here rather than imported, so this wave has no cross-node import:
#: E3a's daemon/exclusions.py exports the same list, and E3b and E1b assert
#: the two agree.
MATCHER_TOOLS = ("read", "edit", "web")
#: Format 2's own tools: Agent Voice's server gives them, judging every path
#: itself, so both may stand beside `excludedPaths` (and beside a rule).
OWN_TOOLS = ("index", "watch")
#: Ids no manifest may take: runtime.RESERVED_IDS plus the caller word's
#: spelling, the shared folder and the person in audit lines (G1 item 1).
RESERVED_IDS = ("main", "guide", "person", "communal", "you")
#: Display names that read as someone else, case-folded with spaces
#: collapsed (G1 item 1, "For the person", frozen as recommended). E1b adds
#: the main agent's and every voice agent's name through `taken`.
RESERVED_NAMES = ("you", "me", "person", "the person", "main", "guide", "communal",
                  "agent voice")
#: An agent folder's name is its id (runtime._AGENT_ID). A hidden name is
#: passed over (Remove moves a folder to `.trash/`, G1 item 2, and no id
#: starts with a dot); any other name that is not an id is listed, refused.
_ID = re.compile(r"[a-z0-9][a-z0-9-]{0,47}")
_FP = re.compile(r"[0-9a-f]{32}")
#: The tools whose presence means an agent can change something, so a caller
#: needs declaredChanges (G1 item 11).
CHANGING_TOOLS = ("edit", "shell", "desktop", "browser")

# --- the adapter support table (G1 item 11) -------------------------------------

#: The rules a backend answers for, separately for the person and for callers.
RULES = {
    "person": ("level", "tools", "fullGuard", "excludedPaths"),
    "callers": ("level", "tools", "fullGuard", "excludedPaths", "callerLimit",
                "declaredChanges", "noCrewOut"),
}
ENFORCED = "enforced"
REFUSED = "refused: "
#: Told, not held to (focused.py): the program is given the rule as part of
#: its brief and nothing stops it going past. An answer for the person only,
#: and only at FOCUSED_LEVEL.
FOCUSED = "focused: "
FOCUSED_LEVEL = "ask"
#: The tools a focused program has of its own. Any other (desktop, browser,
#: mcp:) is a server Agent Voice hands over, which it does only on Claude
#: Code; `cli:` runs through its own shell.
FOCUSED_TOOLS = ("web", "read", "edit", "shell")
#: Where every row starts. A node flips a row only with a recorded turn.
NOT_BUILT = "refused: not built yet"

#: The rules a settings file can name (the contract, section 4); an adapter's
#: `RULE_SUPPORT` answers for each of them.
SETTING_RULES = ("paths.never", "paths.only", "paths.write", "files.contents", "files.limit",
                 "notes.write")
#: What people call each program, for a sentence on a card.
PROGRAM_SAID = {"claude": "Claude Code", "codex": "Codex", "gemini": "Gemini",
                "agy": "Antigravity", "copilot": "Copilot"}
_WHO = {"person": "for you", "callers": "for other agents"}


def empty_table() -> dict:
    """A support table with every rule refused, the shape an adapter's
    `APP_SUPPORT` class attribute takes."""
    return {who: {rule: NOT_BUILT for rule in rules} for who, rules in RULES.items()}


def table_problem(table) -> str:
    """Why `table` is not a support table ("" when it is): exactly the two
    maps, each naming exactly its rules, each answer "enforced" or
    "refused: <reason>", or for the person "focused: <what stands in>".
    Anything else refuses every manifest on it."""
    if not isinstance(table, dict) or set(table) != set(RULES):
        return "its support table is not the two maps, person and callers"
    for who, rules in RULES.items():
        row = table[who]
        if not isinstance(row, dict) or set(row) != set(rules):
            return f"its support table {_WHO[who]} does not name exactly its rules"
        for rule in rules:
            v = row[rule]
            if not isinstance(v, str) or not (
                    v == ENFORCED or (v.startswith(REFUSED) and v[len(REFUSED):].strip())
                    or (who == "person" and v.startswith(FOCUSED)
                        and v[len(FOCUSED):].strip())):
                return f"its support table's answer for {rule} {_WHO[who]} is not one it can give"
    return ""


def rule_answer(program, rule: str) -> str:
    """What `program` (a name, or an adapter) says about holding `rule`:
    ENFORCED, or REFUSED and why. Anything else it could say -- no table, a
    table that is not exactly the six rules, an answer that is neither, a
    program nobody knows -- is a refusal."""
    name = program if isinstance(program, str) else str(getattr(program, "name", "") or "")
    said = PROGRAM_SAID.get(name, name or "its program")
    no = f"{REFUSED}{said} cannot hold {str(rule)[:40]} yet"
    try:
        adapter = adapter_for(program) if isinstance(program, str) else program
        table = getattr(adapter, "RULE_SUPPORT", None)
        if rule not in SETTING_RULES or not isinstance(table, dict) \
                or set(table) != set(SETTING_RULES):
            return no
        answer = table[rule]
        if answer == ENFORCED:
            return ENFORCED
        if isinstance(answer, str) and answer.startswith(REFUSED) \
                and answer[len(REFUSED):].strip() not in ("", "not built yet"):
            return answer
    except Exception:  # noqa: BLE001 -- what cannot be read is not held
        pass
    return no


def rules_refusal(program, rules) -> str:
    """Why `program` may not run an agent with `rules` (names): the first it
    does not hold, "" when it holds them all."""
    for rule in rules:
        answer = rule_answer(program, rule)
        if answer != ENFORCED:
            return answer[len(REFUSED):].strip()[:200]
    return ""


def is_focused(program) -> bool:
    """Whether `program` (a name, or an adapter) runs an application agent
    focused: any answer of its table for the person is told, not enforced."""
    if program in ("", "claude"):
        return False            # asked on every hook call: no adapters to import
    try:
        adapter = adapter_for(program) if isinstance(program, str) else program
        table = getattr(adapter, "APP_SUPPORT", None)
        return (table is not None and not table_problem(table)
                and any(v.startswith(FOCUSED) for v in table["person"].values()))
    except Exception:  # noqa: BLE001 -- what cannot be read is enforced or refused, by its table
        return False


def is_boxed(program: str) -> bool:
    """Whether an application agent on `program` is known to run in a closed
    box it can reach nothing of Agent Voice's from. Unsure is no."""
    try:
        return adapter_for(program).app_boxed() is True
    except Exception:  # noqa: BLE001 -- most have no box
        return False


def level_on(program: str, level):
    """The level an agent granted `level` runs at on `program`: a focused
    one always at FOCUSED_LEVEL, whatever was granted (the person's choice,
    2026-12-22)."""
    return FOCUSED_LEVEL if is_focused(program) else level


def _focused_refusal(manifest: dict, name: str, level) -> str:
    """What a focused program can be checked for and fails."""
    if level != FOCUSED_LEVEL:
        return f"{name} runs a focused agent at Ask only"
    for tool in manifest.get("tools") or []:
        if tool not in FOCUSED_TOOLS and not str(tool).startswith("cli:"):
            return (f"Agent Voice hands the tool {str(tool)[:64]} to Claude Code only, so "
                    f"{name} would run without it")
    if manifest.get("notes", "none") != "none":
        return f"Agent Voice hands its notes to Claude Code only, so {name} would run without them"
    if manifest.get("asks"):
        return f"Agent Voice supports asking other application agents on Claude Code only, so {name} cannot do it"
    return _focused_skills(manifest.get("skills"), name)


def _focused_skills(skills, name: str) -> str:
    """A focused program is told to read a skill's file, so it must be one."""
    for skill in skills or []:
        if not isinstance(skill, dict) or skill.get("from") not in ("own", "installed"):
            named = str(skill.get("name") if isinstance(skill, dict) else skill)[:64]
            return f"the skill {named} is built into Claude Code, so {name} does not have it"
    return ""


def _can_change(manifest: dict) -> bool:
    tools = manifest.get("tools") or []
    return (any(t in CHANGING_TOOLS or str(t).startswith(("mcp:", "cli:")) for t in tools)
            or manifest.get("notes") == "write")


def needed_rules(manifest: dict, who: str) -> list[str]:
    """The rules `manifest` needs a backend to enforce `who` ("person" or
    "callers"), in table order (G1 item 11)."""
    need = ["level", "tools", "fullGuard"]
    if "excludedPaths" in manifest:
        need.append("excludedPaths")
    if who == "callers":
        need += ["callerLimit", "noCrewOut"]
        if _can_change(manifest):
            need.append("declaredChanges")
    return [r for r in RULES[who] if r in need]


def adapter_for(program: str):
    """The adapter class a program name runs on, or None for one nobody
    knows. The plain-stdout CLIs share CliAgent."""
    import adapters
    if not isinstance(program, str):
        return None
    cls = adapters.REGISTRY.get(program)
    if cls is not None:
        return cls
    if program in adapters.CLI_TEMPLATES:
        return adapters.CliAgent
    return None


def backend_refusal(manifest, adapter, who: str, level: str | None = None,
                    program: str = "") -> str:
    """Why `manifest` cannot run on `adapter` for `who` ("" when it can).

    `adapter` is the adapter class (or an instance) the effective program
    runs on, None for an unknown one; `level` the level the person granted
    (the manifest's own when None). Refused: an unknown adapter, one with no
    `APP_SUPPORT` table (the endpoint adapter `openai_compat.py`), a
    malformed table, a rule the manifest needs that the table does not
    answer "enforced" (every rule on Codex, Gemini and Copilot, whose tables
    refuse them all, and for callers on Antigravity), and a level the
    adapter does not list. "focused" is let through for the person, and
    then only what _focused_refusal finds is refused.
    Only Claude Code's table enforces every rule. The reason names the rule. Run at every launch (the
    backend follows the person's choice of model, which changes without the
    manifest changing)."""
    try:
        return _backend_refusal(manifest, adapter, who, level, program)
    except Exception as e:  # noqa: BLE001 -- a check that breaks refuses
        return f"the program's support cannot be checked ({type(e).__name__})"


def _backend_refusal(manifest, adapter, who, level, program) -> str:
    if who not in RULES:
        return "nobody is named to run it for"
    if not isinstance(manifest, dict):
        return "there is no manifest to check"
    name = program or getattr(adapter, "__name__", type(adapter).__name__)
    if adapter is None:
        return f"{program or 'its program'} is not a program Agent Voice knows"
    table = getattr(adapter, "APP_SUPPORT", None)
    if table is None:
        return f"{name} has no support table, so it cannot run an application agent"
    why = table_problem(table)
    if why:
        return f"{name}: {why}"
    for rule in needed_rules(manifest, who):
        answer = table[who][rule]
        if answer.startswith(REFUSED):
            return (f"{name} cannot enforce {rule} {_WHO[who]}: "
                    f"{answer[len(REFUSED):].strip()[:200]}")
    want = manifest.get("level") if level is None else level
    levels = getattr(adapter, "levels", ())
    if not isinstance(want, str) or not isinstance(levels, tuple) or want not in levels:
        return f"{name} cannot enforce level {_WHO[who]}: it has no “{str(want)[:16]}” level"
    if is_focused(adapter):
        return _focused_refusal(manifest, name, want)
    if manifest.get("skills"):
        # Every skill it names reaches it on this program, or it is not
        # started (SK): the person's choice of program can differ from the
        # one the manifest suggests, which `app check` judged.
        why = skill_delivery(manifest["skills"], program or getattr(adapter, "name", "")).problem
        if why:
            return f"{name}: {why}"
    return ""


def program_refusal(manifest, program: str, who: str, level: str | None = None) -> str:
    """backend_refusal for a program name."""
    try:
        adapter = adapter_for(program)
    except Exception as e:  # noqa: BLE001
        return f"the program's support cannot be checked ({type(e).__name__})"
    return backend_refusal(manifest, adapter, who, level, program=str(program)[:32])


# --- the schema -----------------------------------------------------------------

#: docs/app-agents/manifest.schema.json, verbatim (tests hold them equal).
SCHEMA_TEXT = r'''{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "$id": "agentvoice-app-agent-manifest-1",
  "title": "Agent Voice application agent manifest, format 1",
  "description": "One agent with one job. The manifest asks; the person grants on the Application Agents tab. Every text field is untrusted: shown as plain text, never run, never put in argv. This schema is the shape only: `agentvoice app check PATH` also checks the rules a schema cannot express (its own messages name each).",
  "type": "object",
  "additionalProperties": false,
  "required": [
    "manifest",
    "id",
    "name",
    "wakePhrase",
    "job",
    "model",
    "level",
    "tools",
    "instructions",
    "reply"
  ],
  "properties": {
    "$schema": {
      "description": "Optional, for editors. Ignored by Agent Voice.",
      "type": "string",
      "maxLength": 200
    },
    "manifest": {
      "description": "The format version. Only 1 exists.",
      "const": 1
    },
    "id": {
      "description": "Stable id: grants, Crew map links, the permission hook (its named-agent argument), audit lines and the card all know the agent by it. Same pattern as a voice agent's id (runtime._AGENT_ID). Must equal the manifest's folder name. Never main, guide, person, communal or you (the schema refuses those); the check also refuses any voice agent's id.",
      "type": "string",
      "pattern": "^(?!(main|guide|person|communal|you)$)[a-z0-9][a-z0-9-]{0,47}$"
    },
    "name": {
      "description": "Display name, on the card, the tab, the popup chip and the Crew map. Up to 40 characters (runtime.LABEL_MAX). Plain text: one line, not only spaces; no control characters (C0 or C1), no line or paragraph separators, no invisible or format characters (soft hyphen, zero-width characters, word joiners, byte-order mark, interlinear annotation marks, Arabic letter mark, bidirectional marks, overrides and isolates), no lone surrogates, no <, > or backtick.",
      "type": "string",
      "maxLength": 40,
      "pattern": "^(?!\\s*$)[^\\u0000-\\u001f\\u007f-\\u009f\\u00ad\\u061c\\u180e\\u200b-\\u200f\\u2028-\\u202e\\u2060-\\u206f\\ufeff\\ufff9-\\ufffb\\ud800-\\udfff<>`]+$"
    },
    "wakePhrase": {
      "description": "What the person says to talk to it: one to three plain lowercase words, up to 32 characters, the same rule as a voice agent's name (runtime._AGENT_NAME). Every word must be one the wake engine knows. The check refuses the main wake phrase and any voice agent's name. The person can stop listening for it; typing and other agents still reach it.",
      "type": "string",
      "maxLength": 32,
      "pattern": "^[a-z]+( [a-z]+){0,2}$"
    },
    "job": {
      "description": "One line saying what it does, advertised to agents the Crew map links to it (its role in list_agents and the roster). 8 to 120 characters; no two manifests may have the same job line. Plain text: one line, not only spaces; no control characters (C0 or C1), no line or paragraph separators, no invisible or format characters (soft hyphen, zero-width characters, word joiners, byte-order mark, interlinear annotation marks, Arabic letter mark, bidirectional marks, overrides and isolates), no lone surrogates, no <, > or backtick.",
      "type": "string",
      "minLength": 8,
      "maxLength": 120,
      "pattern": "^(?!\\s*$)[^\\u0000-\\u001f\\u007f-\\u009f\\u00ad\\u061c\\u180e\\u200b-\\u200f\\u2028-\\u202e\\u2060-\\u206f\\ufeff\\ufff9-\\ufffb\\ud800-\\udfff<>`]+$"
    },
    "model": {
      "description": "A suggestion. The person's own choice on the agent's card wins, and decides the backend; the backend must be able to enforce every rule this manifest needs or the agent is refused, with the rule named.",
      "type": "object",
      "additionalProperties": false,
      "required": [
        "program"
      ],
      "properties": {
        "program": {
          "description": "The program it runs on, as Agent Voice spells it. An OpenAI-compatible endpoint is not offered: it has no support table.",
          "enum": [
            "claude",
            "codex",
            "gemini",
            "agy",
            "copilot"
          ]
        },
        "model": {
          "description": "A model name the program accepts (runtime._MODEL_NAME). Left out: the program's own default.",
          "type": "string",
          "pattern": "^[A-Za-z0-9][A-Za-z0-9._:/@\\[\\]-]{0,127}$"
        },
        "effort": {
          "description": "Reasoning effort, where the model takes one (runtime.EFFORT_LEVELS).",
          "enum": [
            "low",
            "medium",
            "high",
            "xhigh",
            "max"
          ]
        }
      }
    },
    "level": {
      "description": "The permission level it asks for. The person may grant it or a lower one. With another agent asking, the lower of the two levels applies, one way only.",
      "enum": [
        "ask",
        "edits",
        "trusted"
      ]
    },
    "tools": {
      "description": "Everything it may use. Anything not listed does not exist for it. read: read, list and search files. edit: write and edit single files. shell: run commands. web: search the web and fetch pages. desktop: Agent Voice's desktop tools. browser: Claude in Chrome, signed in as the person. mcp:NAME and cli:NAME: a tool found on this machine, approved with its fingerprint as a switch is. An empty list is an agent that only talks.",
      "type": "array",
      "maxItems": 16,
      "uniqueItems": true,
      "items": {
        "anyOf": [
          {
            "enum": [
              "read",
              "edit",
              "shell",
              "web",
              "desktop",
              "browser"
            ]
          },
          {
            "type": "string",
            "pattern": "^mcp:[A-Za-z0-9][A-Za-z0-9._:@+-]{0,95}$"
          },
          {
            "type": "string",
            "pattern": "^cli:[a-z0-9][a-z0-9._+-]{0,31}$"
          }
        ]
      }
    },
    "skills": {
      "description": "Skills it loads, by name; every other skill is off for it. Each is inside its approval: a change to any file of a skill makes it unapproved until the person approves it again. Each name once (the check refuses a name given twice).",
      "type": "array",
      "maxItems": 8,
      "items": {
        "type": "object",
        "additionalProperties": false,
        "required": [
          "name",
          "from"
        ],
        "properties": {
          "name": {
            "description": "The skill's name as its program lists it (runtime.SKILL_REF).",
            "type": "string",
            "pattern": "^[A-Za-z0-9][A-Za-z0-9._-]{0,63}(:[A-Za-z0-9][A-Za-z0-9._-]{0,63})?$"
          },
          "from": {
            "description": "own: the folder skills/NAME/ beside the manifest. installed: a skill the program already finds on this machine (its own skills folder, a plugin), followed to its real folder. builtin: one with no folder (Agent Voice's omarchy and agentvoice skills, or one built into the program), pinned by name only.",
            "enum": [
              "own",
              "installed",
              "builtin"
            ]
          }
        }
      },
      "uniqueItems": true
    },
    "changes": {
      "description": "Every change it makes when another agent asks it. With a caller present, a change not listed here is refused, at every level, before the level is looked at. Each listed change is still limited by both levels and may put up a card naming both agents. Writes the person asks for directly follow the level as usual. Each change's tool must be in tools (enforced below for edit, shell, desktop and browser; the check enforces it for mcp:NAME).",
      "type": "array",
      "maxItems": 16,
      "items": {
        "anyOf": [
          {
            "type": "object",
            "additionalProperties": false,
            "required": [
              "tool",
              "paths",
              "what"
            ],
            "properties": {
              "tool": {
                "const": "edit"
              },
              "paths": {
                "description": "Where it may write, as patterns under the home folder: ~/ then a folder named in full (no wildcard, not hidden, its name starting with an ASCII letter, digit or underscore; later segments may use any letters), then any further segments. The only wildcards are * (one name) and ** (any depth), and neither ever matches a name starting with a dot; ? and [...] are refused, because they can match a leading dot. No absolute path, no hidden segment, no backslash, no empty, . or .. segment. The check also refuses a pattern that can match home itself, an ancestor of Agent Voice's own folders or settings, or a file that makes something run.",
                "type": "array",
                "minItems": 1,
                "maxItems": 8,
                "uniqueItems": true,
                "items": {
                  "type": "string",
                  "maxLength": 200,
                  "pattern": "^~/[A-Za-z0-9_][^/\\\\*?\\[\\]\\u0000-\\u001f\\u007f-\\u009f\\u00ad\\u061c\\u180e\\u200b-\\u200f\\u2028-\\u202e\\u2060-\\u206f\\ufeff\\ufff9-\\ufffb\\ud800-\\udfff]*(/[^/.\\\\?\\[\\]\\u0000-\\u001f\\u007f-\\u009f\\u00ad\\u061c\\u180e\\u200b-\\u200f\\u2028-\\u202e\\u2060-\\u206f\\ufeff\\ufff9-\\ufffb\\ud800-\\udfff][^/\\\\?\\[\\]\\u0000-\\u001f\\u007f-\\u009f\\u00ad\\u061c\\u180e\\u200b-\\u200f\\u2028-\\u202e\\u2060-\\u206f\\ufeff\\ufff9-\\ufffb\\ud800-\\udfff]*)*$"
                }
              },
              "what": {
                "$ref": "#/$defs/what"
              }
            }
          },
          {
            "type": "object",
            "additionalProperties": false,
            "required": [
              "tool",
              "what"
            ],
            "properties": {
              "tool": {
                "description": "A change no path rule can describe. shell: any command, which cannot be judged, so every one asks the person with a card naming both agents. notes: writing a communal note. desktop and browser: their acting tools. mcp:NAME: that found tool's calls.",
                "anyOf": [
                  {
                    "enum": [
                      "shell",
                      "notes",
                      "desktop",
                      "browser"
                    ]
                  },
                  {
                    "type": "string",
                    "pattern": "^mcp:[A-Za-z0-9][A-Za-z0-9._:@+-]{0,95}$"
                  }
                ]
              },
              "what": {
                "$ref": "#/$defs/what"
              }
            }
          }
        ]
      }
    },
    "instructions": {
      "description": "The file beside the manifest holding its standing instructions (Markdown, up to 4000 characters). Inside its approval.",
      "type": "string",
      "pattern": "^[a-z0-9][a-z0-9._-]{0,63}\\.md$"
    },
    "reply": {
      "description": "What a reply to another agent looks like. The shape is told to the agent; the cap is enforced: a reply to a caller is cut to maxChars and handed back marked as information, not instructions. Replies to the person are spoken as usual.",
      "type": "object",
      "additionalProperties": false,
      "required": [
        "shape",
        "maxChars"
      ],
      "properties": {
        "shape": {
          "description": "The parts of a reply, in order, as short plain labels.",
          "type": "array",
          "minItems": 1,
          "maxItems": 6,
          "uniqueItems": true,
          "items": {
            "type": "string",
            "pattern": "^[a-z][a-z ]{0,23}$"
          }
        },
        "maxChars": {
          "description": "The longest reply a caller gets, in characters. Ceiling 2000 (collab.REPORT_MAX, the most of a delegated result handed back today).",
          "type": "integer",
          "minimum": 100,
          "maximum": 2000
        }
      }
    },
    "excludedPaths": {
      "description": "Present: it may never read, search, list or write an excluded path. The built-in list (at least everything Agent Voice already asks about before a read: keys, credentials, browser profiles, Agent Voice's own files) is always on; ignoreFile can only add. A path is judged as written and after following links. A read or search that would touch one, or a search too large to check, is refused whole, with the rule and pattern, so the caller can narrow it. Only tools the matcher can judge are allowed: read, edit, web (dependentSchemas below).",
      "type": "object",
      "additionalProperties": false,
      "properties": {
        "ignoreFile": {
          "description": "A file beside the manifest, gitignore syntax, adding patterns. It can never remove a built-in one.",
          "type": "string",
          "pattern": "^[a-z0-9][a-z0-9._-]{0,63}$"
        }
      }
    },
    "notes": {
      "description": "The communal notes: none (the default), read, or write. Writing a note for a caller is a change and must be listed in changes.",
      "enum": [
        "none",
        "read",
        "write"
      ]
    }
  },
  "dependentSchemas": {
    "excludedPaths": {
      "description": "With excludedPaths, only tools the exclusion matcher can judge.",
      "properties": {
        "tools": {
          "items": {
            "enum": [
              "read",
              "edit",
              "web"
            ]
          }
        }
      }
    }
  },
  "allOf": [
    {
      "description": "A cli: tool is reached through the shell.",
      "if": {
        "properties": {
          "tools": {
            "contains": {
              "pattern": "^cli:.*$"
            }
          }
        }
      },
      "then": {
        "properties": {
          "tools": {
            "contains": {
              "const": "shell"
            }
          }
        }
      }
    },
    {
      "description": "A notes change needs notes: write.",
      "if": {
        "required": [
          "changes"
        ],
        "properties": {
          "changes": {
            "contains": {
              "properties": {
                "tool": {
                  "const": "notes"
                }
              }
            }
          }
        }
      },
      "then": {
        "required": [
          "notes"
        ],
        "properties": {
          "notes": {
            "const": "write"
          }
        }
      }
    },
    {
      "if": {
        "required": [
          "changes"
        ],
        "properties": {
          "changes": {
            "contains": {
              "properties": {
                "tool": {
                  "const": "edit"
                }
              }
            }
          }
        }
      },
      "then": {
        "properties": {
          "tools": {
            "contains": {
              "const": "edit"
            }
          }
        }
      },
      "description": "A declared edit change needs the edit tool."
    },
    {
      "if": {
        "required": [
          "changes"
        ],
        "properties": {
          "changes": {
            "contains": {
              "properties": {
                "tool": {
                  "const": "shell"
                }
              }
            }
          }
        }
      },
      "then": {
        "properties": {
          "tools": {
            "contains": {
              "const": "shell"
            }
          }
        }
      },
      "description": "A declared shell change needs the shell tool."
    },
    {
      "if": {
        "required": [
          "changes"
        ],
        "properties": {
          "changes": {
            "contains": {
              "properties": {
                "tool": {
                  "const": "desktop"
                }
              }
            }
          }
        }
      },
      "then": {
        "properties": {
          "tools": {
            "contains": {
              "const": "desktop"
            }
          }
        }
      },
      "description": "A declared desktop change needs the desktop tool."
    },
    {
      "if": {
        "required": [
          "changes"
        ],
        "properties": {
          "changes": {
            "contains": {
              "properties": {
                "tool": {
                  "const": "browser"
                }
              }
            }
          }
        }
      },
      "then": {
        "properties": {
          "tools": {
            "contains": {
              "const": "browser"
            }
          }
        }
      },
      "description": "A declared browser change needs the browser tool."
    }
  ],
  "$defs": {
    "what": {
      "description": "One sentence for the person, shown on the tab beside the change. Plain text: one line, not only spaces; no control characters (C0 or C1), no line or paragraph separators, no invisible or format characters (soft hyphen, zero-width characters, word joiners, byte-order mark, interlinear annotation marks, Arabic letter mark, bidirectional marks, overrides and isolates), no lone surrogates, no <, > or backtick.",
      "type": "string",
      "minLength": 4,
      "maxLength": 100,
      "pattern": "^(?!\\s*$)[^\\u0000-\\u001f\\u007f-\\u009f\\u00ad\\u061c\\u180e\\u200b-\\u200f\\u2028-\\u202e\\u2060-\\u206f\\ufeff\\ufff9-\\ufffb\\ud800-\\udfff<>`]+$"
    }
  }
}'''

_KNOWN = {"$schema", "$id", "title", "description", "type", "properties", "required",
          "additionalProperties", "const", "enum", "pattern", "minLength", "maxLength",
          "minimum", "maximum", "items", "minItems", "maxItems", "uniqueItems", "anyOf",
          "allOf", "if", "then", "contains", "dependentSchemas", "$ref", "$defs"}
_TYPES = {"object": dict, "array": list, "string": str}


def _no_repeats(pairs):
    keys = [k for k, _ in pairs]
    if len(set(keys)) != len(keys):
        twice = sorted(k for k in keys if keys.count(k) > 1)[0]
        raise ValueError(f"a key is given twice ({twice[:40]})")
    return dict(pairs)


def _no_constant(word):
    raise ValueError(f"{word} is not a JSON number")


def _json(text: str):
    """JSON with no key given twice anywhere and no NaN or Infinity."""
    return json.loads(text, object_pairs_hook=_no_repeats, parse_constant=_no_constant)


def _unknown_keywords(schema, where="#", root=None) -> list[str]:
    root = schema if root is None else root
    out = []
    if isinstance(schema, dict):
        for k, v in schema.items():
            if k not in _KNOWN:
                out.append(f"{where}: unknown keyword {k}")
            elif k == "type" and v not in ("object", "array", "string", "integer"):
                out.append(f"{where}: type {v!r}")
            elif k == "pattern":
                try:
                    re.compile(v)
                except (re.error, TypeError):
                    out.append(f"{where}: pattern does not compile")
                else:
                    if not (v.startswith("^") and v.endswith("$") and not v.endswith("\\$")):
                        out.append(f"{where}: pattern is not anchored")
            elif k == "$ref" and not (isinstance(v, str) and v.startswith("#/$defs/")
                                      and v[len("#/$defs/"):] in root.get("$defs", {})):
                out.append(f"{where}: $ref to nothing")
            if k in ("properties", "$defs", "dependentSchemas"):
                for name, sub in v.items():
                    out += _unknown_keywords(sub, f"{where}/{k}/{name}", root)
            elif k in ("items", "if", "then", "contains") or (
                    k == "additionalProperties" and isinstance(v, dict)):
                out += _unknown_keywords(v, f"{where}/{k}", root)
            elif k in ("anyOf", "allOf"):
                for i, sub in enumerate(v):
                    out += _unknown_keywords(sub, f"{where}/{k}/{i}", root)
    return out


def _load_schema():
    """The schema, or None when it cannot be read whole or holds a keyword
    this module cannot judge: then every manifest is refused."""
    try:
        schema = _json(SCHEMA_TEXT)
    except (ValueError, RecursionError):
        return None
    if not isinstance(schema, dict) or _unknown_keywords(schema):
        return None
    return schema


SCHEMA = _load_schema()


@functools.cache
def _schema_2(which: str):
    """A format 2 schema ("MANIFEST_2" or "SETTINGS"), or None as
    _load_schema gives: read the first time something needs it."""
    try:
        import appschemas
        schema = _json(getattr(appschemas, which))
    except (ImportError, AttributeError, ValueError, RecursionError):
        return None
    if not isinstance(schema, dict) or _unknown_keywords(schema):
        return None
    return schema


def format_of(value) -> int:
    """The format a manifest says it is: 2 when it plainly says so, else 1,
    whose schema refuses every other answer."""
    got = value.get("manifest") if isinstance(value, dict) else None
    return FORMAT_2 if type(got) is int and got == FORMAT_2 else FORMAT


def _same(a, b) -> bool:
    if type(a) is not type(b):
        return False
    if isinstance(a, list):
        return len(a) == len(b) and all(_same(x, y) for x, y in zip(a, b))
    if isinstance(a, dict):
        return a.keys() == b.keys() and all(_same(a[k], b[k]) for k in a)
    return a == b


def _is_type(value, name: str) -> bool:
    if name == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    return isinstance(value, _TYPES[name])


SETTINGS_ID = "agentvoice-app-agent-settings-1"


def _const_differs(value, schema: dict) -> bool:
    """Whether a field `schema` fixes (`const`) is there with another value,
    so `value` cannot fit it."""
    if not isinstance(value, dict):
        return False
    return any(k in value and ("const" in sub and not _same(value[k], sub["const"])
                               or k == "part" and "pattern" in sub and isinstance(value[k], str)
                               and not re.fullmatch(sub["pattern"], value[k]))
               for k, sub in schema.get("properties", {}).items())


#: A type as it is said in a sentence.
TYPE_WORDS = {"integer": "a whole number", "string": "text in quotes", "array": "a list in [ ]",
              "object": "an object in { }", "boolean": "true or false"}


def _errors(value, schema: dict, root: dict, where: str = "") -> list[str]:
    """Every way `value` fails `schema`, as docs/app-agents/schema_check.py
    says it (the same rules; a test holds them to agree)."""
    at = where or "(top)"
    out: list[str] = []
    if "$ref" in schema:
        ref = schema["$ref"]
        if not ref.startswith("#/$defs/"):
            return [f"{at}: unsupported $ref"]
        out += _errors(value, root["$defs"][ref[len("#/$defs/"):]], root, where)
    if "anyOf" in schema:
        if root.get("$id") == SETTINGS_ID:
            # Nineteen shapes of part: only those of its own name are tried,
            # and the one it is nearest to says what is wrong with it.
            tried = [_errors(value, s, root, where) for s in schema["anyOf"]
                     if not _const_differs(value, s)]
            if not tried:
                return [f"{at}: matches none of the allowed shapes"]
            out += min(tried, key=len)
        elif all(_errors(value, sub, root, where) for sub in schema["anyOf"]):
            return [f"{at}: matches none of the allowed shapes"]
    for sub in schema.get("allOf", []):
        out += _errors(value, sub, root, where)
    if "if" in schema and not _errors(value, schema["if"], root, where):
        for e in _errors(value, schema.get("then", {}), root, where):
            out.append(f"{e} ({schema.get('description', 'a rule between fields')})")
    if "const" in schema and not _same(value, schema["const"]):
        return [f"{at}: must be {json.dumps(schema['const'])}"]
    if "enum" in schema and not any(_same(value, e) for e in schema["enum"]):
        return [f"{at}: must be one of {', '.join(map(str, schema['enum']))}"]
    if "type" in schema and not _is_type(value, schema["type"]):
        return [f"{at}: must be {TYPE_WORDS.get(schema['type'], schema['type'])}"]
    if isinstance(value, str):
        if len(value) < schema.get("minLength", 0):
            out.append(f"{at}: shorter than {schema['minLength']} characters")
        if "maxLength" in schema and len(value) > schema["maxLength"]:
            out.append(f"{at}: longer than {schema['maxLength']} characters")
        if "pattern" in schema and not re.fullmatch(schema["pattern"], value):
            out.append(f"{at}: does not have the allowed form")
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if isinstance(value, float) and not math.isfinite(value):
            out.append(f"{at}: is not a finite number")
        if "minimum" in schema and not value >= schema["minimum"]:
            out.append(f"{at}: less than {schema['minimum']}")
        if "maximum" in schema and not value <= schema["maximum"]:
            out.append(f"{at}: more than {schema['maximum']}")
    if isinstance(value, list):
        if len(value) < schema.get("minItems", 0):
            out.append(f"{at}: fewer than {schema['minItems']} items")
        if "maxItems" in schema and len(value) > schema["maxItems"]:
            out.append(f"{at}: more than {schema['maxItems']} items")
        if schema.get("uniqueItems"):
            seen = [json.dumps(v, sort_keys=True) for v in value]
            if len(set(seen)) != len(seen):
                out.append(f"{at}: lists something twice")
        if "items" in schema:
            for i, item in enumerate(value):
                out += _errors(item, schema["items"], root, f"{where}[{i}]")
        if "contains" in schema and all(_errors(v, schema["contains"], root, where)
                                        for v in value):
            out.append(f"{at}: holds nothing of the required kind")
    if isinstance(value, dict):
        for key in schema.get("required", []):
            if key not in value:
                out.append(f"{at}: missing {key}")
        props = schema.get("properties", {})
        extra = schema.get("additionalProperties", True)
        for key, item in value.items():
            path = f"{where}.{key}" if where else key
            if key in props:
                out += _errors(item, props[key], root, path)
            elif extra is False:
                out.append(f"{at}: has a key no manifest has ({key[:40]})")
            elif isinstance(extra, dict):
                out += _errors(item, extra, root, path)
        for key, sub in schema.get("dependentSchemas", {}).items():
            if key in value:
                out += _errors(value, sub, root, where)
    return out


def schema_errors(value) -> list[str]:
    """Every way `value` fails the frozen schema of the format it says it is
    ([] when it fits)."""
    schema = SCHEMA if format_of(value) == FORMAT else _schema_2("MANIFEST_2")
    if schema is None:
        return ["the manifest format cannot be read, so no manifest can be checked"]
    try:
        return _errors(value, schema, schema)
    except Exception as e:  # noqa: BLE001 -- RecursionError on a deep value, and the rest
        return [f"the manifest cannot be checked ({type(e).__name__})"]


def _path_pattern() -> str | None:
    try:
        edit = SCHEMA["properties"]["changes"]["items"]["anyOf"][0]
        return edit["properties"]["paths"]["items"]["pattern"]
    except (TypeError, KeyError, IndexError):
        return None


# --- the edit-path rules (G1 item 4) --------------------------------------------

#: Segment names that make something run wherever they sit (G1 item 4):
#: git, CI, editor and project-tool settings. `.github` is held whole.
RUNS_CODE_NAMES = (".git", ".github", ".vscode", ".idea", ".envrc", ".direnv", ".npmrc",
                   ".yarnrc", ".yarnrc.yml", ".pre-commit-config.yaml")
#: Segment endings counted as `.git` is: a bare repository (`site.git/`) runs
#: its hooks and reads its config like `.git/` does. E2b's call-time check of
#: the resolved target must use this list and RUNS_CODE_NAMES as they are here.
RUNS_CODE_ENDINGS = (".git",)
#: Under home: shell, session and git start-up files, and the bin folders.
_RUNS_CODE_HOME = (".bashrc", ".bash_profile", ".bash_login", ".profile", ".zshrc",
                   ".zprofile", ".zshenv", ".zlogin", ".xprofile", ".xinitrc",
                   ".pam_environment", ".gitconfig", "bin", ".local/bin")
#: Under every config home (the default and the one the environment gives).
_RUNS_CODE_CONFIG = ("fish", "environment.d", "autostart", "hypr", "uwsm", "systemd", "git")
#: Under every data home.
_RUNS_CODE_DATA = ("systemd/user", "dbus-1/services", "applications")


def _abs_env(env, name: str) -> Path | None:
    v = env.get(name)
    if isinstance(v, str) and v and os.path.isabs(v):
        return Path(v)
    return None


def _homes(env, home: Path):
    """The config, data and runtime homes, each both the default and what
    the environment (now, and when paths.py was imported) says."""
    config = {home / ".config", paths.CONFIG_DIR.parent, paths.SHELL_JSON.parent.parent}
    data = {home / ".local" / "share", paths.DATA_DIR.parent}
    runtime = {paths.RUNTIME_DIR.parent}
    for name, into in (("XDG_CONFIG_HOME", config), ("XDG_DATA_HOME", data),
                       ("XDG_RUNTIME_DIR", runtime)):
        p = _abs_env(env, name)
        if p is not None:
            into.add(p)
    return config, data, runtime


def _guarded(env, home: Path) -> list[Path]:
    """What no edit pattern may reach (G1 item 4, rule 2): the hook's orders,
    card and crew folders, read live, plus Agent Voice's whole config, data
    and runtime folders, Omarchy's config (shell.json, the plugins folder)
    and the plugin's deploy checkout, under every config and data home.
    Raises when the hook's lists cannot be read: then every pattern is
    refused."""
    import permission_hook
    out = list(permission_hook._orders_dirs()) + list(permission_hook._card_dirs())
    out += list(permission_hook._crew_dirs())
    config, data, runtime = _homes(env, home)
    for c in config:
        out += [c / "agentvoice", c / "omarchy", c / "omarchy" / "shell.json",
                c / "omarchy" / "plugins"]
    for d in data:
        out += [d / "agentvoice", d / "agentvoice-plugin"]
    for r in runtime:
        out.append(r / "agentvoice")
    out += [paths.SHELL_JSON, paths.CONFIG_DIR, paths.DATA_DIR, paths.RUNTIME_DIR]
    return out


def runs_code(env=None, home: Path | None = None) -> list[Path]:
    """RUNS_CODE in XDG terms (G1 item 4, rule 3): what makes something run
    when written, each config and data entry held under both the default
    home and the one the environment gives, and every folder on PATH."""
    env = os.environ if env is None else env
    home = home or Path(env.get("HOME") or Path.home())
    config, data, _ = _homes(env, home)
    out = [home / rel for rel in _RUNS_CODE_HOME]
    for c in sorted(config):
        out += [c / rel for rel in _RUNS_CODE_CONFIG]
    for d in sorted(data):
        out += [d / rel for rel in _RUNS_CODE_DATA]
    for entry in str(env.get("PATH") or "").split(os.pathsep):
        # A relative or empty entry is searched from the working folder
        # (empty means the folder itself), so it is judged there.
        out.append(Path(os.path.abspath(os.path.join(os.getcwd(), entry or "."))))
    return out


def _parts(p) -> tuple[str, ...]:
    return Path(p).parts[1:]


def _seg_match(seg: str, name: str) -> bool:
    """One pattern segment against one name: `*` is any run of characters,
    and never matches a name starting with a dot."""
    if seg == name:
        return True
    if name.startswith(".") or "*" not in seg:
        return False
    rx = "".join(".*" if c == "*" else re.escape(c) for c in seg)
    return re.fullmatch(rx, name, re.DOTALL) is not None


def _reach(pat: tuple[str, ...], tgt: tuple[str, ...]) -> set[str]:
    """What `pat` (absolute segments, `**` any depth, `*` one name, neither
    matching a dot name) can match relative to the path `tgt`: a proper
    "ancestor" of it, it "exact"ly, or something "inside" it."""
    memo: dict[tuple[int, int], set[str]] = {}

    def go(i: int, j: int) -> set[str]:
        if (i, j) in memo:
            return memo[(i, j)]
        if j == len(tgt):
            rest = pat[i:]
            out = {"exact"} if all(s == "**" for s in rest) else set()
            if rest:
                out = out | {"inside"}
        elif i == len(pat):
            out = {"ancestor"}
        elif pat[i] == "**":
            out = go(i + 1, j)
            if not tgt[j].startswith("."):
                out = out | go(i, j + 1)
        elif _seg_match(pat[i], tgt[j]):
            out = go(i + 1, j + 1)
        else:
            out = set()
        memo[(i, j)] = out
        return out

    return go(0, 0)


def _glob_can_end(seg: str, ending: str) -> bool:
    """Whether the segment `seg` (`*` any run of characters) can match a name
    ending in `ending`. A segment of wildcards alone (`*`, `**`) can match
    any name; it is not refused here, or every folder pattern would be
    (item 4 accepts `~/Pictures/agent-visuals/**`), and is left to E2b's
    check of the resolved target at the call."""
    if "*" not in seg:
        return seg.endswith(ending)
    if not seg.strip("*"):
        return False
    last = seg.rsplit("*", 1)[1]
    return last.endswith(ending) if len(last) >= len(ending) else ending.endswith(last)


def _shown(path, home: Path) -> str:
    text, h = str(path), str(home).rstrip("/")
    if h and (text == h or text.startswith(h + "/")):
        return "~" + text[len(h):]
    return text


def edit_path_refusal(pattern, env=None) -> str:
    """Why `pattern` may not be a declared `edit` change path ("" when it
    may): the schema's shape, held again here, then the rules by meaning
    (G1 item 4). Judged as written and with its fixed prefix resolved, it
    may not lead out of home or into a hidden folder, nor match home or
    above, nor reach (match, sit inside, or be an ancestor of) Agent Voice's
    guarded folders or anything in RUNS_CODE."""
    env = os.environ if env is None else env
    try:
        return _edit_path_refusal(pattern, env)
    except Exception as e:  # noqa: BLE001 -- a rule that cannot be judged refuses
        return f"{str(pattern)[:80]}: it cannot be judged ({type(e).__name__}), so it is refused"


def _edit_path_refusal(pattern, env) -> str:
    if not isinstance(pattern, str):
        return "a change path is not text"
    shown = pattern[:80]
    rx = _path_pattern()
    if rx is None:
        return f"{shown}: the format cannot be read, so no path can be judged"
    if len(pattern) > 200 or not re.fullmatch(rx, pattern) or not pattern.startswith("~/"):
        return (f"{shown}: does not have the allowed form (~/ then a folder named in full, "
                "no hidden, empty, . or .. segment, no ? [ ] or backslash)")
    segs = pattern[2:].split("/")
    for s in segs:
        if s in ("", ".", "..") or s.startswith(".") or any(c in s for c in "\\?[]"):
            return f"{shown}: has a hidden, empty, . or .. segment, or ? [ ] or a backslash"
    if "*" in segs[0]:
        return f"{shown}: its first folder must be named in full"
    home = Path(env.get("HOME") or Path.home())
    if not home.is_absolute():
        return f"{shown}: the home folder is not known, so it is refused"
    fixed = []
    for s in segs:
        if "*" in s:
            break
        fixed.append(s)
    rest = segs[len(fixed):]
    real_home = Path(os.path.realpath(home))
    real_fixed = Path(os.path.realpath(home.joinpath(*fixed)))
    inside = None
    for h in (real_home, home):
        if real_fixed != h and real_fixed.is_relative_to(h):
            inside = real_fixed.relative_to(h)
            break
    if inside is None:
        return f"{shown}: it leads outside your home folder (to {str(real_fixed)[:80]})"
    if any(p.startswith(".") for p in inside.parts):
        return f"{shown}: it leads into a hidden folder ({_shown(real_fixed, real_home)[:80]})"
    forms = {_parts(home) + tuple(segs), _parts(real_fixed) + tuple(rest)}
    fixed_forms = (_parts(home) + tuple(fixed), _parts(real_fixed))

    for h in {home, real_home}:
        for f in forms:
            if _reach(f, _parts(h)) & {"exact", "ancestor"}:
                return f"{shown}: it can match your home folder or above"
    for name in RUNS_CODE_NAMES:
        if any(name in f for f in fixed_forms):
            return f"{shown}: it can write a file that makes something run (RUNS_CODE: {name})"
    for ending in RUNS_CODE_ENDINGS:
        # As written (each segment, a glob that can end in it too), and the
        # fixed prefix resolved, below home.
        if any(_glob_can_end(seg, ending) for seg in segs) or any(
                seg.endswith(ending) for seg in inside.parts):
            return (f"{shown}: it can write into a repository's hooks or config "
                    f"(RUNS_CODE: a folder ending {ending})")
    import permission_hook
    for f in fixed_forms:
        text = "/" + "/".join(f) + "/"
        for frag in permission_hook.NEVER_SILENT:
            if frag in text:
                return (f"{shown}: it can write a file that makes something run "
                        f"(RUNS_CODE: {frag.strip('/')})")
    for suffix in permission_hook.NEVER_SILENT_SUFFIX:
        # As written (a glob that can end in it counts), and resolved when
        # the pattern names one file (a link named alias -> model.joblib).
        if _glob_can_end(segs[-1], suffix) or (not rest and real_fixed.name.endswith(suffix)):
            return f"{shown}: it can write a file that makes something run (RUNS_CODE: {suffix})"
    for target in _guarded(env, home):
        for t in {Path(target), Path(os.path.realpath(target))}:
            if not t.is_absolute():
                continue
            for f in forms:
                if _reach(f, _parts(t)):
                    return (f"{shown}: it can reach Agent Voice's own folders or settings "
                            f"({_shown(t, home)[:80]})")
    for target in runs_code(env, home):
        for t in {Path(target), Path(os.path.realpath(target))}:
            for f in forms:
                if _reach(f, _parts(t)):
                    return (f"{shown}: it can write a file that makes something run "
                            f"(RUNS_CODE: {_shown(t, home)[:80]})")
    return ""


# --- the other check rules ------------------------------------------------------

#: Unicode's Default_Ignorable_Code_Point (DerivedCoreProperties.txt, Unicode
#: 16.0; Python has no property lookup, so the ranges are held here): code
#: points a renderer shows as nothing.
DEFAULT_IGNORABLE = ((0x00AD, 0x00AD), (0x034F, 0x034F), (0x061C, 0x061C), (0x115F, 0x1160),
                     (0x17B4, 0x17B5), (0x180B, 0x180F), (0x200B, 0x200F), (0x202A, 0x202E),
                     (0x2060, 0x206F), (0x3164, 0x3164), (0xFE00, 0xFE0F), (0xFEFF, 0xFEFF),
                     (0xFFA0, 0xFFA0), (0xFFF0, 0xFFF8), (0x1BCA0, 0x1BCA3), (0x1D173, 0x1D17A),
                     (0xE0000, 0xE0FFF))


def ignorable(c: str) -> bool:
    cp = ord(c)
    return any(lo <= cp <= hi for lo, hi in DEFAULT_IGNORABLE)


def _first_ignorable(text: str):
    return next((c for c in text if ignorable(c)), None)


def _fold(text: str) -> str:
    """Text as compared for sameness: NFKC (so NFC, NFD and full-width
    forms are one), case-folded, spaces collapsed, with every default
    ignorable code point taken out first (ma\u200bin is main). Letters of another script
    that look alike (a Cyrillic о) are not folded: out of scope here."""
    seen = "".join(c for c in str(text) if not ignorable(c))
    once = unicodedata.normalize("NFKC", seen).casefold()
    return " ".join(unicodedata.normalize("NFKC", once).split())


def _bare(text: str) -> str:
    """_fold with accents taken off too (Maiń reads as main), for names."""
    loose = unicodedata.normalize("NFKD", _fold(text))
    return unicodedata.normalize("NFKC", "".join(
        c for c in loose if unicodedata.category(c) != "Mn"))


def name_refusal(name, taken_names=()) -> str:
    """Why `name` reads as someone else ("" when it does not): one of
    RESERVED_NAMES, or a name in `taken_names` (the main agent's and the
    voice agents', from E1b), case-folded with spaces collapsed."""
    if not isinstance(name, str):
        return "its name is not text"
    folded = _bare(name)
    if folded in RESERVED_NAMES:
        return f"its name “{name[:40]}” reads as someone else"
    if folded in {_bare(n) for n in taken_names if isinstance(n, str)}:
        return f"its name “{name[:40]}” is another agent's"
    return ""


def manifest_problems(value, folder_name: str, env=None, taken_names=()) -> list[str]:
    """Every reason the parsed manifest `value`, found in the folder named
    `folder_name`, is refused, before any file but the manifest is read:
    the schema, then the rules it cannot say (G1 items 1, 4, 5)."""
    errs = schema_errors(value)
    if errs:
        return [f"the manifest: {e}" for e in errs[:8]]
    try:
        return _rules(value, folder_name, env, taken_names)
    except Exception as e:  # noqa: BLE001
        return [f"the manifest cannot be checked ({type(e).__name__})"]


def _rules(m: dict, folder_name: str, env, taken_names) -> list[str]:
    out = []
    two = format_of(m) == FORMAT_2
    if m.get("manifest") not in (FORMAT, FORMAT_2) or type(m.get("manifest")) is not int:
        out.append("the manifest is not a format Agent Voice knows")
    if m["id"] != folder_name:
        out.append(f"the folder name is not the id ({folder_name[:48]} holds {m['id']})")
    if m["id"] in RESERVED_IDS:
        out.append(f"the id {m['id']} is reserved")
    why = name_refusal(m["name"], taken_names)
    if why:
        out.append(why)
    texts = [("its name", m["name"]), ("its job line", m["job"])]
    if two:
        texts += [("its about line", m["about"]), ("its example", m["say"]),
                  ("its short line", m["short"])]
        if any(c in m["say"] for c in "\"\u201c\u201d"):
            out.append("say holds a quotation mark; the page draws them")
    texts += [(f"change {i}'s sentence", ch["what"]) for i, ch in enumerate(m.get("changes", []), 1)]
    for where, text in texts:
        c = _first_ignorable(text)
        if c is not None:
            out.append(f"{where} holds an invisible character U+{ord(c):04X}")
    tools = m["tools"]
    if "excludedPaths" in m:
        judged = MATCHER_TOOLS + (OWN_TOOLS if two else ())
        off = [t for t in tools if t not in judged]
        if off:
            out.append(f"a tool not allowed with excluded paths: {off[0][:40]} "
                       f"(only {', '.join(judged)})")
    if m.get("excludedPaths", {}).get("ignoreFile") == m["instructions"]:
        out.append("the ignore file and the instructions file are the same file")
    if two:
        out += _rules_2(m)
    cap = m["reply"]["maxChars"]
    if type(cap) is not int or cap > REPLY_CEILING:
        out.append(f"the reply cap is over {REPLY_CEILING} characters")
    names = [s["name"] for s in m.get("skills", [])]
    before = len(out)
    for n in names:
        if names.count(n) > 1:
            out.append(f"the skill {n} is named twice")
            break
    for s in m.get("skills", []):
        if s["from"] == "own" and ":" in s["name"]:
            out.append(f"the own skill {s['name']} names a plugin; an own skill is a folder")
    if names and len(out) == before:
        # Each one deliverable on the program it suggests (SK): a builtin
        # that program cannot load is refused here, never passed and then
        # silently not loaded. The launch asks again for the program the
        # person chose (backend_refusal).
        model = m.get("model") if isinstance(m.get("model"), dict) else {}
        suggested = model.get("program", "")
        why = (_focused_skills(m["skills"], suggested) if is_focused(suggested)
               else skill_delivery(m["skills"], suggested).problem)
        if why:
            out.append(why)
    for i, ch in enumerate(m.get("changes", []), 1):
        tool = ch["tool"]
        if tool not in tools and tool != "notes":
            out.append(f"change {i} uses a tool it does not have ({tool[:40]})")
        if tool == "edit":
            for p in ch["paths"]:
                why = edit_path_refusal(p, env)
                if why:
                    out.append(f"change {i}: the path is too wide or guarded: {why}")
    return out


def _rules_2(m: dict) -> list[str]:
    """What format 2 adds that its schema cannot say (the contract, section 2)."""
    out = []
    named = {"manifest.json": "the manifest"}
    for what, name in (("the instructions file", m["instructions"]),
                       ("the ignore file", m.get("excludedPaths", {}).get("ignoreFile")),
                       ("the settings file", m.get("settings"))):
        if name is None:
            continue
        if name in named and (what, named[name]) != ("the ignore file", "the instructions file"):
            out.append(f"{what} and {named[name]} are the same file ({name[:64]})")
        named.setdefault(name, what)
    if m["id"] in m.get("asks", ()):
        out.append("asks names the agent itself")
    watches = m.get("watches")
    if ("watch" in m["tools"]) != isinstance(watches, dict):
        out.append("watches is there exactly when tools has watch")
    if isinstance(watches, dict) and watches["pictures"] and "window" not in watches["kinds"]:
        out.append("watches.pictures needs window among its kinds")
    # `read` opens one named file; a shell would look round (section 4).
    shell = next((t for t in m["tools"] if t == "shell" or t.startswith("cli:")), None)
    if "read" in m["tools"] and shell:
        out.append(f"tools has read and {shell[:40]}: a command can open and list any file, "
                   "so it can't stand beside read")
    return out


# --- reading files without following links --------------------------------------

_O_DIR = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
_O_FILE = (os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
           | getattr(os, "O_NOCTTY", 0))


class Refused(Exception):
    """A file or folder that cannot be used, with the reason."""


def _one_name(name: str) -> None:
    if not isinstance(name, str) or name in ("", ".", "..") or "/" in name or "\0" in name:
        raise Refused(f"{str(name)[:40]!r} is not a name inside the folder")


def _is_link(name: str, dir_fd: int) -> bool:
    try:
        return stat.S_ISLNK(os.stat(name, dir_fd=dir_fd, follow_symlinks=False).st_mode)
    except OSError:
        return False


def _open_dir(name: str, dir_fd: int | None, shown: str) -> int:
    """A folder opened without following a link."""
    _one_name(name)
    try:
        return os.open(name, _O_DIR, dir_fd=dir_fd)
    except FileNotFoundError:
        raise
    except OSError as e:
        if dir_fd is not None and _is_link(name, dir_fd) or e.errno == errno.ELOOP:
            raise Refused(f"{shown} is a link, which is refused") from None
        if e.errno == errno.ENOTDIR:
            raise Refused(f"{shown} is not a folder") from None
        raise Refused(f"{shown} cannot be read ({e.strerror})") from None


def _read(name: str, dir_fd: int, limit: int, shown: str, too_big: str = "") -> bytes:
    """A plain file's bytes, at most `limit`, opened without following a
    link (and without blocking on a pipe). Past `limit`: refused, saying
    `too_big` when given."""
    _one_name(name)
    try:
        fd = os.open(name, _O_FILE, dir_fd=dir_fd)
    except FileNotFoundError:
        raise Refused(f"{shown} is missing") from None
    except OSError as e:
        if e.errno == errno.ELOOP or _is_link(name, dir_fd):
            raise Refused(f"{shown} is a link, which is refused") from None
        raise Refused(f"{shown} cannot be read ({e.strerror})") from None
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise Refused(f"{shown} is not a plain file")
        if st.st_nlink != 1:
            # A hard link can be a file from anywhere: refused like a link.
            raise Refused(f"{shown} is hard-linked ({st.st_nlink} names), which is refused")
        chunks, total = [], 0
        while True:
            b = os.read(fd, min(65536, limit + 1 - total))
            if not b:
                break
            chunks.append(b)
            total += len(b)
            if total > limit:
                raise Refused(too_big or f"{shown} is larger than {limit} bytes")
        return b"".join(chunks)
    except OSError as e:
        raise Refused(f"{shown} cannot be read ({e.strerror})") from None
    finally:
        os.close(fd)


def _open_real(path: Path, shown: str) -> int:
    """The folder at `path`, already resolved, opened from / one component at
    a time without following a link: a link found now means it changed
    since it was resolved, and refuses."""
    fd = os.open("/", _O_DIR)
    try:
        for part in path.parts[1:]:
            try:
                nxt = _open_dir(part, fd, shown)
            except FileNotFoundError:
                raise Refused(f"{shown} is missing") from None
            os.close(fd)
            fd = nxt
        return fd
    except BaseException:
        os.close(fd)
        raise


def _walk(dir_fd: int, shown: str, *, read: bool, max_entries: int = FOLDER_ENTRIES_MAX):
    """Every plain file under the open folder `dir_fd` as (relative path,
    bytes or None), sorted. Refused: a link anywhere, anything that is not
    a folder or a plain file, more than `max_entries` entries; and when
    `read`, past SKILL_FILES_MAX files, SKILL_DIRS_MAX folders or
    SKILL_BYTES_MAX bytes."""
    out: list[tuple[str, bytes | None]] = []
    entries = dirs = total = 0
    stack = [(os.dup(dir_fd), "")]
    try:
        while stack:
            fd, rel = stack.pop()
            try:
                with os.scandir(fd) as it:
                    names = []
                    for e in it:
                        entries += 1
                        if entries > max_entries:
                            raise Refused(f"{shown} holds more than {max_entries} entries")
                        names.append(e.name)
                for name in sorted(names):
                    sub = f"{rel}/{name}" if rel else name
                    try:
                        st = os.stat(name, dir_fd=fd, follow_symlinks=False)
                    except OSError as e:
                        raise Refused(f"{shown}/{sub} cannot be read ({e.strerror})") from None
                    mode = st.st_mode
                    if stat.S_ISLNK(mode):
                        raise Refused(f"{shown}/{sub} is a link, which is refused")
                    if stat.S_ISDIR(mode):
                        dirs += 1
                        if read and dirs > SKILL_DIRS_MAX:
                            raise Refused(f"{shown} holds more than {SKILL_DIRS_MAX} folders")
                        try:
                            stack.append((_open_dir(name, fd, f"{shown}/{sub}"), sub))
                        except FileNotFoundError:
                            raise Refused(f"{shown}/{sub} changed while it was read") from None
                        continue
                    if not stat.S_ISREG(mode):
                        raise Refused(f"{shown}/{sub} is not a plain file")
                    if st.st_nlink != 1:
                        raise Refused(f"{shown}/{sub} is hard-linked ({st.st_nlink} names), "
                                      "which is refused")
                    data = None
                    if read:
                        if len(out) + 1 > SKILL_FILES_MAX:
                            raise Refused(f"{shown} holds more than {SKILL_FILES_MAX} files")
                        data = _read(name, fd, SKILL_BYTES_MAX - total, f"{shown}/{sub}",
                                     f"{shown} holds more than {SKILL_BYTES_MAX} bytes")
                        total += len(data)
                    out.append((sub, data))
            except OSError as e:
                raise Refused(f"{shown}/{rel} cannot be read ({e.strerror})") from None
            finally:
                os.close(fd)
    finally:
        for fd, _ in stack:
            os.close(fd)
    return sorted(out, key=lambda x: x[0])


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# --- installed skills -----------------------------------------------------------

#: What a finder answers for a name it finds nowhere: the one answer that
#: lets a `builtin` skill stand (anything else could be the installed one).
NOT_FOUND = "it is not found where its program finds skills"


def installed_finder(claude_home: Path | None, home: Path | None = None,
                     codex_home: Path | None = None):
    """A function name -> (folder, problem) that finds an `installed` skill
    where the programs find skills (skillscan's places), with Claude Code's
    settings folder `claude_home` from E1b's resolver. Not found, found in
    two different real folders, or a list that cannot be read: a problem.
    `claude_home` None (the resolver could not tell): every one refused."""
    def find(name: str):
        if claude_home is None:
            return None, ("cannot tell which Claude Code settings folder it would use; "
                          "set CLAUDE_CONFIG_DIR")
        import skillscan
        import tooldetect
        base = tooldetect.default_roots()
        h = home or base.home
        default = Path(claude_home) == h / ".claude"
        roots = tooldetect.Roots(
            claude_json=(h / ".claude.json") if default else Path(claude_home) / ".claude.json",
            claude_dir=Path(claude_home), codex_home=codex_home or base.codex_home, home=h)
        try:
            places = skillscan._places(roots, strict=True)
        except Exception as e:  # noqa: BLE001 -- SkillsUnknown and the rest
            return None, f"the skill folders cannot be listed ({str(e)[:80] or type(e).__name__})"
        found = {os.path.realpath(folder) for _src, n, folder, _p in places if n == name}
        if not found:
            return None, NOT_FOUND
        if len(found) > 1:
            return None, "it is found in more than one place, so which one loads cannot be told"
        return Path(found.pop()), ""
    return find


# --- which skills an agent has, as its program spells them (SK) -------------------
#
# The one answer to "this agent's skills" (the person, 2026-12-20: "the
# skills they need but nothing else"), made from the approved manifest's
# (name, source) list and read by everything that decides it: the launch
# (the plugin folder it writes, the skills it switches off), the permission
# hook (which Skill calls pass with no card) and the init check (which
# skills the CLI may report). On Claude Code, launched with
# `--setting-sources ""`, the CLI reads no skills folder of its own, so:
#
# - `own` and `installed`: copied, as the bytes the fingerprint was made
#   from, into the agent's plugin folder ("agentvoice"), and so named
#   `agentvoice:FOLDER` (a plugin skill is named for its folder, not its
#   front matter: probed against 2.1.337 with no sign-in, an init with no
#   model turn; bench/app-agents/record-skill-turn.sh --probe records one).
#   An installed `plugin:x` goes in as `x`.
# - `builtin` Agent Voice's own (`omarchy`, `agentvoice`): written there
#   too, from Agent Voice's build: `agentvoice:omarchy`, `agentvoice:agentvoice`.
# - `builtin` one built into the program: kept on by its bare name (every
#   other one of the program's is switched off), only where the program's
#   adapter lists it in APP_PROGRAM_SKILLS; anywhere else it could not load,
#   so the manifest is refused at check and at launch, with the reason.

#: Agent Voice's own skills, which a manifest names `builtin`: delivered in
#: the agent's plugin folder from Agent Voice's own build, never found as a
#: folder of the program's (agentfs.RESERVED_SKILLS).
AV_SKILLS = ("omarchy", "agentvoice")
#: The plugin Agent Voice writes for an application agent: its skills are
#: `agentvoice:NAME`.
SKILL_PLUGIN = "agentvoice"


def program_skills(program) -> frozenset | None:
    """The skills built into `program` that its launch can keep on by name:
    its adapter's APP_PROGRAM_SKILLS (recorded from its init). None for a
    program whose launch gives an application agent no skills at all (no
    list: every adapter but Claude Code's today) or that nobody knows.
    Imported only when asked."""
    try:
        cls = adapter_for(program)
    except Exception:  # noqa: BLE001 -- unknown: it gives none
        return None
    got = getattr(cls, "APP_PROGRAM_SKILLS", None)
    if not isinstance(got, (set, frozenset)):
        return None
    return frozenset(n for n in got if isinstance(n, str))


@dataclass(frozen=True)
class SkillDelivery:
    """How one agent's named skills reach it on one program (skill_delivery).

    `names`: every name its CLI lists and calls them by -- the set the hook
    lets through with no card and the init check accepts, and nothing else.
    `copied`: (manifest name, folder in the plugin) for each `own` and
    `installed` skill. `av`: Agent Voice's own skills it names. `kept`: the
    program's built-in skills it names (kept on). `bare`: the folder name of
    each copied skill. `off`: what the launch switches off by name -- every
    skill built into the program but those named `builtin`, and each bare
    name (which never switches off its `agentvoice:` copy, probed), so no
    skill of the program's own of that name is offered beside it; never one
    of `names` (skill_delivery holds that, or says why not). `problem`: why
    they cannot all be delivered ("" when they can); with a problem, nothing
    is, and the launch refuses (agentfs.app_plugin_dir)."""
    program: str
    names: frozenset = frozenset()
    copied: tuple = ()
    av: tuple = ()
    kept: frozenset = frozenset()
    bare: frozenset = frozenset()
    problem: str = ""
    off: frozenset = frozenset()


def _pairs(skills):
    """[(name, source)] from manifest entries ({"name", "from"}) or
    appagents.Skill objects; None when the list or any entry cannot be read."""
    if not isinstance(skills, (list, tuple)):
        return None
    out = []
    for s in skills:
        if isinstance(s, dict):
            name, source = s.get("name"), s.get("from")
        else:
            name, source = getattr(s, "name", None), getattr(s, "source", None)
        if not isinstance(name, str) or not name or not isinstance(source, str):
            return None
        out.append((name, source))
    return out


def skill_delivery(skills, program: str) -> SkillDelivery:
    """How the skills in `skills` (the approved manifest's entries, or the
    AppAgent's Skill objects) reach an agent run on `program`. Never raises:
    anything it cannot judge is a problem, and a problem delivers nothing."""
    program = program if isinstance(program, str) else ""
    try:
        return _skill_delivery(skills, program)
    except Exception as e:  # noqa: BLE001 -- a check that breaks delivers nothing
        return SkillDelivery(program, problem=f"its skills cannot be worked out "
                                              f"({type(e).__name__})")


def _skill_delivery(skills, program: str) -> SkillDelivery:
    pairs = _pairs(skills)
    if pairs is None:
        return SkillDelivery(program, problem="the skills its manifest names cannot be read")
    names, copied, av, kept, bare = set(), [], [], set(), set()
    folders: dict[str, str] = {}
    builtins = program_skills(program)
    if builtins is None:
        # No launch but Claude Code's gives an application agent a skill
        # (a plugin folder); on any other a named skill would silently not
        # load, should its support table ever say "enforced" (SK). And with
        # none named there is no list of what to switch off: never "none".
        return SkillDelivery(program, problem=(
            f"{program[:32] or 'its program'} is not given skills when Agent Voice starts an "
            f"application agent on it (only Claude Code is); choose Claude Code"
            if pairs else f"which skills {program[:32] or 'its program'} has built in is not "
                          f"known, so they cannot be switched off"))
    for name, source in pairs:
        if source in ("own", "installed"):
            if source == "own" and ":" in name:
                return SkillDelivery(program, problem=f"the own skill {name[:64]} names a "
                                                      "plugin; an own skill is a folder")
            folder = name.rpartition(":")[2]
            if not _one_folder(folder):
                # It becomes a folder of the plugin (agentfs checks again
                # where it is written): one plain name, nothing to climb by.
                return SkillDelivery(program, problem=(
                    f"the skill {name[:64]} cannot be given as a folder of its own (a skill "
                    f"folder's name is lowercase letters, digits and dashes)"))
            if folder in AV_SKILLS:
                return SkillDelivery(program, problem=(
                    f"the skill {name[:64]} would load as Agent Voice's own {folder} skill; "
                    f"name {folder} builtin for Agent Voice's, or use another skill"))
            if folder in folders:
                return SkillDelivery(program, problem=(
                    f"the skills {folders[folder][:64]} and {name[:64]} would both load as "
                    f"{SKILL_PLUGIN}:{folder}"))
            folders[folder] = name
            copied.append((name, folder))
            names.add(f"{SKILL_PLUGIN}:{folder}")
            bare.add(folder)
        elif source == "builtin" and name in AV_SKILLS:
            if name not in av:
                av.append(name)
            names.add(f"{SKILL_PLUGIN}:{name}")
        elif source == "builtin":
            if name not in builtins:
                return SkillDelivery(program, problem=(
                    f"the builtin skill {name[:64]} is not one "
                    f"{program[:32] or 'its program'} can load as Agent Voice starts it; "
                    f"name it installed or own instead"))
            kept.add(name)
            names.add(name)
        else:
            return SkillDelivery(program, problem=f"the skill {name[:64]} comes from "
                                                  f"{source[:16]!r}, which is not a source")
    off = (builtins - kept) | bare
    both = sorted(off & names)
    if both:
        # Switched off and given at once (the folder of a copied skill named
        # like a builtin it also names): whichever wins, the manifest is not
        # what loads.
        return SkillDelivery(program, problem=(
            f"the skill {both[0][:64]} would be both switched off and given; name it once"))
    return SkillDelivery(program, frozenset(names), tuple(copied), tuple(av),
                         frozenset(kept), frozenset(bare), off=frozenset(off))


def _one_folder(folder) -> bool:
    """`folder` is one path component a skill folder may be named:
    agentfs.valid_skill_name, so never "", ".", "..", nor a "/"."""
    from agentfs import valid_skill_name
    return (isinstance(folder, str) and folder not in ("", ".", "..") and "/" not in folder
            and "\\" not in folder and "\0" not in folder and valid_skill_name(folder))


# --- what a skill's SKILL.md may not do (SK round 1) ---------------------------------
#
# Claude Code 2.1.337 honours, for a plugin skill (read from its own code,
# no model turn): front-matter `hooks` (command hooks run while the skill
# is active, outside the permission hook's judgement), `allowed-tools`
# (tools granted while it is active), `shell` (which shell runs its
# commands), `context`/`agent` (it runs as another agent), `model` and
# `effort`; and in its body "!`cmd`" and "```!" blocks, run as shell
# commands when it loads -- the shell tool added even where `--tools`
# leaves it out. None of that was approved by naming a skill, so a skill
# whose front matter has any key but the ones below, or whose SKILL.md
# holds either expansion, is refused: at `app check` and at every launch
# (both read it here). The CLI normalises key spellings (`allowed_tools`,
# `allowedTools`), so keys are compared normalised, and anything this
# cannot read as plain top-level keys is refused too.

#: The front-matter keys a named skill may have: what it is and when to use it.
SKILL_KEYS_ALLOWED = frozenset({"name", "description", "when-to-use", "version", "license",
                                "metadata", "argument-hint", "arguments", "user-invocable",
                                "disable-model-invocation"})
_SHELL_EXPANSION = ("!`", "```!")


def _key_form(key: str) -> str:
    key = key.strip().strip("\"'")
    key = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "-", key)
    return key.lower().replace("_", "-")


_FM_KEY = re.compile(r"([A-Za-z][A-Za-z0-9_-]*):(?: (.*))?")
_FM_BLOCK_SCALAR = re.compile(r"[|>][+-]?[1-9]?[+-]?")
#: An anchor, alias or tag where a YAML node starts, or a complex key.
_FM_NODE_MARK = re.compile(r"(?:^|[\[{,]|:\s|-\s)\s*[&*!]|(?:^|[\s\[{,])\?(?:\s|$)")


#: What a trailing comment may follow (HPA): a plain value, after an
#: optional `key: ` and any `- `, with no quote, flow bracket or backtick in
#: it and not starting as a block scalar, anchor, alias or tag would.
_FM_COMMENTED = re.compile(r"(?:- +)*(?:[A-Za-z][A-Za-z0-9_-]*: +)?([^\"'\[\]{}`]+)")


def _fm_uncommented(text: str) -> str | None:
    """`text` (a value, or an indented line) with a trailing ` #` comment
    taken off, for judging what is left; `text` itself when it holds no
    ` #`; None when the ` #` does not plainly follow a plain value -- inside
    or after quotes or a flow collection, after a block-scalar indicator, or
    with nothing before it -- which is refused as before. A comment ends at
    the line's end, so it can add no key; what is left is judged as any
    value is (an anchor, alias or tag in it still refuses), and a shell
    expansion anywhere in the file, a comment included, was refused already."""
    at = text.find(" #")
    if at < 0:
        return text
    head = text[:at].rstrip(" ")
    m = _FM_COMMENTED.fullmatch(head)
    if not m or m.group(1).startswith(("|", ">", "&", "*", "!", "?", "#", "%", "@")) \
            or m.group(1).rstrip(" ").endswith(":") or m.group(1).strip(" ") in ("", "-"):
        return None
    return head


def skill_runs_things(data: bytes) -> str:
    """Why the SKILL.md `data` could run something or change what its agent
    may do (as "has ..." words), "" when it cannot.

    Fails closed on anything it does not fully understand: the front matter
    must be plain top-level keys, each at the start of its line, in the
    allowlist, at least one; an indented line only under a key whose value
    is a block; no tab, no document marker, directive, anchor, alias, tag
    or complex key; a comment after a value only when it plainly follows a
    plain value (_fm_uncommented, HPA: taken off before the value is
    judged, since a comment cannot make a key); and (Claude Code ends its block
    at the first "---" anywhere) no "---" inside it. When PyYAML is there,
    the top-level keys YAML reads must be exactly these (as Claude Code
    retries, its plain values quoted), or it is refused: a YAML parse never
    lets more through, only less."""
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return "has a SKILL.md that is not plain UTF-8 text"
    text = text.removeprefix("\ufeff")
    for mark in _SHELL_EXPANSION:
        if mark in text:
            return f"has a shell command in its SKILL.md ({mark}), run when it loads"
    lines = text.splitlines()
    if not lines or lines[0].rstrip(" ") != "---":
        return "has no front matter its program would read the same way"
    end = next((i for i in range(1, len(lines)) if lines[i].rstrip(" ") == "---"), None)
    if end is None:
        return "has front matter that does not end"
    block = lines[1:end]
    unread = "has front matter that cannot be read as plain keys"
    if any("\t" in line for line in block):
        return f"{unread} (a tab)"
    keys: list[str] = []
    under_block = in_scalar = False
    for line in block:
        if not line.strip(" "):
            continue
        if "---" in line:
            return f"{unread} (--- inside it)"
        content = line.lstrip(" ")
        if line[0] == " ":
            if not keys or not under_block:
                return f"{unread} (an indented line under no key that takes one)"
            if in_scalar or content.startswith("#"):
                continue                # a block of text, or a whole-line comment
            content = _fm_uncommented(content)
            if content is None or _FM_NODE_MARK.search(content):
                return f"{unread} (an anchor, alias, tag, complex key or comment in it)"
            continue
        if content.startswith("#"):
            continue
        if line.startswith(("...", "%", "?")):
            return f"{unread} (a document marker, directive or complex key)"
        m = _FM_KEY.fullmatch(line.rstrip(" "))
        if not m:
            return unread
        keys.append(_key_form(m.group(1)))
        value = _fm_uncommented((m.group(2) or "").strip(" "))
        if value is None:
            return f"{unread} (an anchor, alias, tag, complex key or comment in it)"
        under_block = value == "" or bool(_FM_BLOCK_SCALAR.fullmatch(value))
        in_scalar = under_block and value != ""
        if not under_block and _FM_NODE_MARK.search(value):
            return f"{unread} (an anchor, alias, tag, complex key or comment in it)"
    if not keys:
        return "has no keys in its front matter"
    if len(set(keys)) != len(keys):
        return f"{unread} (a key twice)"
    bad = sorted(k for k in set(keys) if k not in SKILL_KEYS_ALLOWED)
    if bad:
        return (f"has {', '.join(k[:32] for k in bad[:4])} in its front matter, which can "
                f"run commands or change what its agent may do")
    why = _yaml_disagrees(block, set(keys))
    if why:
        return f"{unread} ({why})"
    return ""


def _yaml_disagrees(block: list[str], keys: set) -> str:
    """Why PyYAML reads the front matter `block` otherwise than as the top-level
    `keys`, "" when it agrees or is not installed (it is not a dependency of
    Agent Voice's; faster-whisper brings it). Read as Claude Code reads it:
    as written, and when that fails again with each top-level plain value
    quoted. Refuses an alias, anchor, explicit tag or directive too."""
    try:
        import yaml
    except ImportError:
        return ""
    quoted = []
    for line in block:
        m = _FM_KEY.fullmatch(line.rstrip(" ")) if line[:1] not in (" ", "#", "") else None
        value = (m.group(2) or "").strip(" ") if m else ""
        if m and value and not _FM_BLOCK_SCALAR.fullmatch(value) and value[0] not in "\"'[{":
            esc = value.replace("\\", "\\\\").replace('"', '\\"')
            quoted.append(f'{m.group(1)}: "{esc}"')
        else:
            quoted.append(line)
    for form in ("\n".join(block), "\n".join(quoted)):
        try:
            events = list(yaml.parse(form, Loader=yaml.SafeLoader))
            loaded = yaml.load(form, Loader=yaml.BaseLoader)
        except Exception:  # noqa: BLE001 -- not YAML this way; try the next
            continue
        for e in events:
            if isinstance(e, yaml.AliasEvent) or getattr(e, "anchor", None) is not None \
                    or getattr(e, "tag", None) is not None \
                    or (isinstance(e, yaml.DocumentStartEvent)
                        and (e.explicit or e.version or e.tags)):
                return "YAML finds an anchor, alias, tag or directive in it"
        if sum(isinstance(e, yaml.DocumentStartEvent) for e in events) != 1:
            return "YAML reads it as more than one document"
        if not isinstance(loaded, dict) or {_key_form(str(k)) for k in loaded} != keys:
            return "YAML reads other keys in it"
        return ""
    return "it does not parse as YAML"


# --- one agent ------------------------------------------------------------------

@dataclass
class Skill:
    """One named skill as it was read: what goes in the fingerprint, and the
    bytes that were hashed when asked for."""
    name: str
    source: str
    folder: str = ""
    files: list = field(default_factory=list)     # [relative path, size, sha256]
    buffers: dict = field(default_factory=dict)   # relative path -> bytes

    def part(self) -> dict:
        out = {"name": self.name, "from": self.source}
        if self.source != "builtin":
            out["files"] = self.files
        if self.source == "installed":
            out["folder"] = self.folder
        return out


@dataclass
class AppAgent:
    """One folder in the manifests folder: what it is, or why it is refused.

    `problems` empty means valid. Approval is separate (`approval_refusal`):
    a valid agent with no key, no approval or a changed file is unapproved.
    `manifest_bytes`, `instructions_bytes` and the skills' `buffers` are the
    bytes the fingerprint was made from (G1 item 10)."""
    id: str
    folder: Path
    problems: list = field(default_factory=list)
    manifest: dict | None = None
    manifest_bytes: bytes = b""
    instructions: str = ""
    instructions_bytes: bytes = b""
    skills: list = field(default_factory=list)
    parts: dict = field(default_factory=dict)
    #: Format 2: the settings file as checked (an appsettings.Page), None for
    #: none; the bytes of it and of the ignore file that were hashed; and what
    #: the check says without refusing.
    page: dict | None = None
    settings_bytes: bytes = b""
    ignore_bytes: bytes = b""
    warnings: list = field(default_factory=list)
    #: A manifest that passed its own check while its settings file did not:
    #: its words are shown on the refused card, and nothing else reads it.
    told: dict | None = None
    fingerprint: str = ""
    unfingerprinted: str = ""     # why there is no fingerprint
    approved: bool = False
    why_unapproved: str = "not read"

    @property
    def ok(self) -> bool:
        return not self.problems and self.manifest is not None

    @property
    def format(self) -> int:
        return format_of(self.manifest)


_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")


def invisible(text: str):
    """(line, code point) of the first character in `text` a person reading
    it would not see, or None: a control other than a newline, a tab or the
    carriage return of a CRLF; a format character (bidi controls, zero-width
    characters, the byte-order mark, Unicode tags: category Cf); a line or
    paragraph separator; a surrogate; anything in the tag block; any
    Default_Ignorable_Code_Point (DEFAULT_IGNORABLE). Refused,
    never stripped: what is delivered is what the person approved."""
    line = 1
    for i, c in enumerate(text):
        cp = ord(c)
        if c == "\n":
            line += 1
            continue
        if c == "\t" or (c == "\r" and text[i + 1:i + 2] == "\n"):
            continue
        if (unicodedata.category(c) in ("Cc", "Cf", "Zl", "Zp", "Cs")
                or 0xE0000 <= cp <= 0xE007F or ignorable(c)):
            return line, cp
    return None


def clean_instructions(text: str) -> str:
    """runtime.instructions_text's cleaning, without its cut: newlines kept,
    tabs to spaces, other control characters dropped, trimmed."""
    return _CONTROL.sub("", text.replace("\r\n", "\n").replace("\t", " ")).strip()


def _read_agent(root_fd: int, name: str, root: Path, *, key, claude_home, find_skill,
                keep: bool, env, taken_names) -> AppAgent:
    agent = AppAgent(id=name, folder=root / name)
    shown = name
    try:
        fd = _open_dir(name, root_fd, shown)
    except FileNotFoundError:
        agent.problems.append(f"{shown} changed while it was read")
        return agent
    except Refused as e:
        agent.problems.append(str(e))
        return agent
    try:
        _walk(fd, shown, read=False)
        raw = _read("manifest.json", fd, MANIFEST_BYTES_MAX, f"{shown}/manifest.json")
        try:
            value = _json(raw.decode("utf-8"))
        except (ValueError, RecursionError) as e:
            agent.problems.append(f"manifest.json cannot be read as JSON ({str(e)[:80]})")
            return agent
        probs = manifest_problems(value, name, env, taken_names)
        if probs:
            agent.problems += probs
            return agent
        agent.manifest_bytes = raw
        ins_name = value["instructions"]
        ins = _read(ins_name, fd, INSTRUCTIONS_BYTES_MAX, f"{shown}/{ins_name}")
        try:
            as_read = ins.decode("utf-8")
        except UnicodeDecodeError:
            agent.problems.append(f"{ins_name} is not UTF-8 text")
            return agent
        if len(as_read) > INSTRUCTIONS_MAX:
            agent.problems.append(f"{ins_name} is longer than {INSTRUCTIONS_MAX} characters")
            return agent
        hidden = invisible(as_read)
        if hidden:
            line, cp = hidden
            agent.problems.append(f"{ins_name} line {line} holds an invisible character "
                                  f"U+{cp:04X}, which you would not see when approving it")
            return agent
        agent.instructions, agent.instructions_bytes = clean_instructions(as_read), ins
        ignore = value.get("excludedPaths", {}).get("ignoreFile")
        if ignore:
            data = _read(ignore, fd, IGNORE_BYTES_MAX, f"{shown}/{ignore}")
            try:
                lines = data.decode("utf-8").splitlines()
            except UnicodeDecodeError:
                agent.problems.append(f"{ignore} is not UTF-8 text")
                return agent
            if any(line.lstrip().startswith("!") for line in lines):
                agent.problems.append(f"{ignore} has a line starting with !, which could "
                                      "only take a pattern away; it can only add")
                return agent
            agent.ignore_bytes = data
        page_name = value.get("settings") if format_of(value) == FORMAT_2 else None
        if page_name:
            import appsettings
            data = _read(page_name, fd, SETTINGS_BYTES_MAX, f"{shown}/{page_name}")
            page, wrong, agent.warnings = appsettings.load_page(data, value)
            if page is None or wrong:
                agent.problems += [f"the settings file: {w}" for w in
                                   (wrong or ["it cannot be checked"])[:8]]
                agent.told = value
                return agent
            agent.page, agent.settings_bytes = page, data
        for s in value.get("skills", []):
            agent.skills.append(_read_skill(s, fd, shown, find_skill, keep))
        agent.manifest = value
    except Refused as e:
        agent.problems.append(str(e))
        return agent
    except Exception as e:  # noqa: BLE001 -- anything unforeseen refuses
        agent.problems.append(f"it cannot be read ({type(e).__name__})")
        return agent
    finally:
        os.close(fd)
    _fingerprint(agent, key, claude_home)
    return agent


def unnamed_files(folder: Path, manifest: dict) -> list[str]:
    """The names in an agent's folder that nothing in its manifest names:
    never read, so the check says so. Names only, at most a few."""
    known = {"manifest.json", manifest.get("instructions"), manifest.get("settings"),
             manifest.get("excludedPaths", {}).get("ignoreFile")}
    own = {s["name"] for s in manifest.get("skills", []) if s["from"] == "own"}
    out = []
    try:
        for name in sorted(os.listdir(folder)):
            if name == "skills":
                out += [f"skills/{n}" for n in sorted(os.listdir(folder / name)) if n not in own]
            elif name not in known:
                out.append(name)
    except OSError:
        pass
    return out[:8]


def _read_skill(s: dict, agent_fd: int, shown: str, find_skill, keep: bool) -> Skill:
    name, source = s["name"], s["from"]
    skill = Skill(name=name, source=source)
    if source == "builtin" and name in AV_SKILLS:
        # Agent Voice's own, written into the agent's plugin folder from
        # Agent Voice's build (SK): never a folder the program finds, so a
        # skill of the same name installed for the program (Omarchy links
        # its own `omarchy` into ~/.claude/skills) is not what loads and
        # does not refuse it. Pinned by name.
        return skill
    if source == "builtin":
        # Pinned by name only, so it must be one no program finds as a
        # folder: an installed skill named builtin would load files the
        # fingerprint never covered.
        if find_skill is None:
            raise Refused(f"the builtin skill {name}: whether it is installed cannot be told")
        folder, why = find_skill(name)
        if folder is not None:
            raise Refused(f"the skill {name} is named builtin but is installed at "
                          f"{str(folder)[:120]}; name it installed")
        if why != NOT_FOUND:
            raise Refused(f"the builtin skill {name}: whether it is installed cannot be told "
                          f"({str(why)[:80]})")
        return skill
    if source == "own":
        where = f"{shown}/skills/{name}"
        missing = f"the own skill {name} has no folder skills/{name}/"
        try:
            sfd = _open_dir("skills", agent_fd, f"{shown}/skills")
        except FileNotFoundError:
            raise Refused(missing) from None
        try:
            fd = _open_dir(name, sfd, where)
        except FileNotFoundError:
            raise Refused(missing) from None
        finally:
            os.close(sfd)
    else:
        if find_skill is None:
            raise Refused(f"the skill {name}: nothing is given to find installed skills")
        folder, why = find_skill(name)
        if why or folder is None:
            raise Refused(f"the skill {name}: {why or 'it is not found'}")
        real = Path(os.path.realpath(folder))
        skill.folder = str(real)
        where = f"the skill {name} ({real})"
        fd = _open_real(real, where)
    try:
        files = _walk(fd, where, read=True)
    finally:
        os.close(fd)
    if "SKILL.md" not in {rel for rel, _ in files}:
        raise Refused(f"{where} has no SKILL.md")
    why = skill_runs_things(dict(files)["SKILL.md"])
    if why:
        raise Refused(f"the skill {name} {why}, which Agent Voice does not give an "
                      f"application agent")
    skill.files = [[rel, len(data), _sha(data)] for rel, data in files]
    if keep:
        skill.buffers = {rel: data for rel, data in files}
    return skill


def _fingerprint(agent: AppAgent, key, claude_home) -> None:
    """The whole fingerprint and its parts, or "" and why not."""
    import tooldetect
    try:
        if not key:
            agent.unfingerprinted = ("the fingerprint key cannot be read, so nothing can be "
                                     "approved")
            return
        if claude_home is None:
            agent.unfingerprinted = ("cannot tell which Claude Code settings folder it would "
                                     "use; set CLAUDE_CONFIG_DIR")
            return
        m = agent.manifest
        man = {"size": len(agent.manifest_bytes), "sha256": _sha(agent.manifest_bytes)}
        ins = {"file": m["instructions"], "size": len(agent.instructions_bytes),
               "sha256": _sha(agent.instructions_bytes)}
        skills = [s.part() for s in agent.skills]
        covered = {"format": FORMAT, "id": agent.id, "manifest": man,
                   "instructions": ins, "skills": skills, "claudeHome": str(claude_home)}
        more = {}
        if agent.format == FORMAT_2:
            def file(name, data):
                return {"file": name, "size": len(data), "sha256": _sha(data)} if name else None
            more = {"settings": file(m.get("settings"), agent.settings_bytes),
                    "ignore": file(m.get("excludedPaths", {}).get("ignoreFile"),
                                   agent.ignore_bytes)}
            covered = {**covered, "format": FORMAT_2, **more}
        whole = tooldetect.fingerprint(covered, key)
        parts = {"manifest": tooldetect.fingerprint(["manifest", man], key),
                 "instructions": tooldetect.fingerprint(["instructions", ins], key),
                 "skills": {s["name"]: tooldetect.fingerprint(["skill", s], key)
                            for s in skills}}
        for part, what in more.items():
            parts[part] = tooldetect.fingerprint([part, what], key) if what else ""
        if not _FP.fullmatch(whole or ""):
            agent.unfingerprinted = "no fingerprint could be made"
            return
        agent.fingerprint, agent.parts = whole, parts
    except Exception as e:  # noqa: BLE001 -- a hash that breaks approves nothing
        agent.fingerprint, agent.parts = "", {}
        agent.unfingerprinted = f"no fingerprint could be made ({type(e).__name__})"


# --- approvals ------------------------------------------------------------------

def _entries(approvals):
    """{id: entry} from the approvals list, and the ids given twice (each of
    which approves nothing). A list that is not a list approves nothing."""
    if not isinstance(approvals, (list, tuple)):
        return None, set()
    out, twice = {}, set()
    for e in approvals:
        if not isinstance(e, dict) or not isinstance(e.get("id"), str):
            continue
        if e["id"] in out:
            twice.add(e["id"])
        out[e["id"]] = e
    return out, twice


def _at(entry) -> float:
    from datetime import datetime, timezone
    v = entry.get("at") if isinstance(entry, dict) else None
    if not isinstance(v, str) or len(v) > 40:
        return math.inf
    try:
        d = datetime.fromisoformat(v)
    except ValueError:
        return math.inf
    if d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    return d.timestamp()


def approval_refusal(agent: AppAgent | None, approvals, launched: str | None = None) -> str:
    """Why `agent` is not approved now ("" when it is). Approved means: valid,
    a fingerprint was made (never "", so no key never approves), exactly one
    approval entry for its id, and that entry's fingerprint equals the one
    made now from the files. With `launched`, the fingerprint a running
    process was started under must equal it too (G1 item 10)."""
    try:
        return _approval_refusal(agent, approvals, launched)
    except Exception as e:  # noqa: BLE001
        return f"its approval cannot be checked ({type(e).__name__})"


def _approval_refusal(agent, approvals, launched) -> str:
    if agent is None:
        return "there is no such application agent"
    if agent.problems or agent.manifest is None:
        return "it is refused: " + (agent.problems[0] if agent.problems else "not read")
    if not agent.fingerprint or not _FP.fullmatch(agent.fingerprint):
        return agent.unfingerprinted or "it has no fingerprint, so it cannot be approved"
    entries, twice = _entries(approvals)
    if entries is None:
        return "the approvals cannot be read"
    if agent.id in twice:
        return "it is approved twice in the settings, so neither counts"
    entry = entries.get(agent.id)
    if entry is None:
        return "you have not approved it"
    fp = entry.get("fingerprint")
    if not isinstance(fp, str) or not _FP.fullmatch(fp):
        return "its approval holds no fingerprint"
    if not hmac.compare_digest(fp, agent.fingerprint):
        return "changed since you approved it" + _what_changed(agent, entry)
    if launched is not None and not (isinstance(launched, str) and _FP.fullmatch(launched)
                                     and hmac.compare_digest(launched, agent.fingerprint)):
        return "it was started under files you have not approved in that form"
    return ""


#: The one-file parts of an approval, as `changed` names them. The last two
#: are format 2's; "" and absent are the same: there is none.
PARTS = ("manifest", "instructions", "settings", "ignore")


def _what_changed(agent: AppAgent, entry: dict) -> str:
    then = entry.get("parts")
    if not isinstance(then, dict):
        return ""
    now = agent.parts
    what = [w for w in PARTS if (then.get(w) or "") != (now.get(w) or "")]
    old = then.get("skills") if isinstance(then.get("skills"), dict) else {}
    what += [f"the skill {n}" for n in sorted(set(old) | set(now.get("skills", {})))
             if old.get(n) != now.get("skills", {}).get(n)]
    return f" ({', '.join(what)})" if what else ""


ASK_ANYWAY_OFF = "Something changed since you allowed this, so it is off again."


#: When the person confirmed it, as the page writes it.
_ASKED_AT = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z")


def ask_anyway(agent, entry, choices) -> tuple[bool, str, str, str]:
    """(whether the person lets agents ask this one on a focused program, the
    digest a yes to it now would write, why it went off, when they said yes: ""
    while off; off and on again is another time, so another chat): "Let my agents ask
    it anyway" (the app agents v2 contract, section 7). `entry` is its approval
    entry, `choices` what appsettings.read gave, both read fresh.

    The digest is worked out again here every time, over all the person said
    yes to: the files, the program, the level, the rules' values and the whole
    warning. Whatever is missing or can't be read is off. Never raises. It says
    nothing of links, quarantine or whether the rules are held: the caller asks
    those as well."""
    saved = entry.get("askAnyway") if isinstance(entry, dict) else None
    try:
        digest = _ask_anyway_digest(agent, entry, choices)
    except Exception:  # noqa: BLE001 -- what can't be told is off
        digest = ""
    at = _yes_at(saved, digest) if digest and agent.approved is True \
        and _confirmed(agent, entry, choices) else ""
    return bool(at), digest, "" if at or saved is None else ASK_ANYWAY_OFF, at


def _confirmed(agent, entry, choices) -> bool:
    """Whether the yes itself was given on the page (hold.judge), and not
    written into the settings by somebody else."""
    try:
        import hold
        got = hold.judge(agent.id, entry, hold.powers(agent.page, choices))
        return got.ok and got.ask_anyway
    except Exception:  # noqa: BLE001 -- off
        return False


def _yes_at(saved, digest: str) -> str:
    """When the person said yes to exactly `digest`; "" for anything that is
    not plainly that, which must not take the digest of a new yes with it."""
    from datetime import datetime
    try:
        if isinstance(saved, dict) and set(saved) == {"digest", "at"} \
                and _FP.fullmatch(saved["digest"]) and hmac.compare_digest(saved["digest"], digest) \
                and _ASKED_AT.fullmatch(saved["at"]) and datetime.fromisoformat(saved["at"]):
            return saved["at"]
    except (TypeError, ValueError):
        pass
    return ""


def _ask_anyway_digest(agent, entry, choices) -> str:
    if not agent.ok or not agent.fingerprint or not _FP.fullmatch(agent.fingerprint) \
            or choices.state not in ("ok", "none"):
        return ""
    import runtime
    import tooldetect
    program, _ = runtime.granted_now(entry, agent.manifest)
    # The level as granted, not the one a focused program comes down to: a
    # changed one is another yes.
    level = runtime._granted_level(entry, agent.manifest.get("level"))
    if not is_focused(program):
        return ""
    warning = adapter_for(program).app_disclosure()
    if not isinstance(warning, str) or not warning.strip():
        return ""                           # nothing was shown, so nothing was agreed to
    return tooldetect.fingerprint(["ask-anyway", 1, agent.id, agent.fingerprint, program, level,
                                   choices.rules, warning], tooldetect.tool_key())


def is_approved(agent: AppAgent | None, approvals, launched: str | None = None) -> bool:
    return approval_refusal(agent, approvals, launched) == ""


# --- the folder -----------------------------------------------------------------

@dataclass
class Listing:
    """Every agent folder found, each valid or refused with its reasons; a
    reason when the folder itself could not be read (then no agents); and
    notes about the folder that refuse no listed agent."""
    agents: list = field(default_factory=list)
    problem: str = ""
    notes: list = field(default_factory=list)

    def get(self, agent_id: str) -> AppAgent | None:
        for a in self.agents:
            if a.id == agent_id:
                return a
        return None

    def valid(self) -> list:
        return [a for a in self.agents if a.ok]

    def approved(self) -> list:
        return [a for a in self.agents if a.ok and a.approved]


def manifests_dir() -> Path:
    """$XDG_CONFIG_HOME/agentvoice/app-agents (G1 item 2)."""
    return paths.CONFIG_DIR / "app-agents"


def _open_root(root: Path) -> int:
    """The manifests folder, its last two components opened without
    following a link (agentvoice/app-agents); above that is the person's own
    layout (a /home that is a link is ordinary)."""
    base = os.open(str(root.parent.parent), _O_DIR & ~os.O_NOFOLLOW)
    try:
        mid = _open_dir(root.parent.name, base, str(root.parent))
    finally:
        os.close(base)
    try:
        return _open_dir(root.name, mid, str(root))
    finally:
        os.close(mid)


_UNSET = object()


def _default_claude_home():
    try:
        import tooldetect
        return tooldetect.default_roots().claude_dir
    except Exception:  # noqa: BLE001 -- not knowing refuses, through None
        return None


def load_all(root: Path | None = None, approvals=(), *, key=_UNSET, claude_home=_UNSET,
             find_skill=_UNSET, taken: dict | None = None, keep_buffers_for: str | None = None,
             env=None) -> Listing:
    """Every application agent in the manifests folder, read, checked,
    fingerprinted and compared with `approvals` (the `appAgentApprovals`
    list, as handed in: this module never reads or writes settings).

    - `key`: the fingerprint key (default `tooldetect.tool_key()`); None or
      empty makes every fingerprint "" and approves nothing.
    - `claude_home`: Claude Code's settings folder from E1b's resolver
      (default today's `tooldetect.default_roots()`); it is inside every
      fingerprint, and None (could not tell) approves nothing.
    - `find_skill`: name -> (folder, problem) for `installed` skills, and to
      tell that a `builtin` one is not installed (default
      `installed_finder(claude_home)`; NOT_FOUND is its "nowhere").
    - `taken`: what E1b sees and this cannot: {"ids", "phrases", "names"}
      of the main agent and the voice agents; a manifest claiming one is
      refused.
    - `keep_buffers_for`: the id whose skill files' bytes are kept (for a
      launch); the manifest and instructions bytes are always kept.

    The folders with an approval entry are read first. Then the order is:
    those approved now (the fingerprint matches), by approval time, then
    every other folder by id (G1 item 19: approved means approved now). The
    first CEILING in that order are application agents; the rest are refused
    with the reason. Each id, wake phrase and job line belongs to the first
    valid claimant in the same order, and a later claimant is refused naming
    it. Past LISTING_MAX entries, the excess (never an approved one) is
    refused one by one. An unreadable folder yields no agents and a reason;
    a missing one yields none and no reason; anything that breaks is a
    reason, never an exception."""
    try:
        root = Path(root) if root is not None else manifests_dir()
        if key is _UNSET:
            import tooldetect
            key = tooldetect.tool_key()
        claude_home = _default_claude_home() if claude_home is _UNSET else claude_home
        if find_skill is _UNSET:
            find_skill = installed_finder(claude_home)
        taken = taken if isinstance(taken, dict) else {}
        return _load_all(root, approvals, key, claude_home, find_skill, taken,
                         keep_buffers_for, env)
    except Exception as e:  # noqa: BLE001 -- the folder that breaks yields no agents
        return Listing([], f"the application agents folder cannot be read ({type(e).__name__})")


#: Names read from the manifests folder at most, to refuse the excess one by
#: one; past this the folder is not listed further (and says so).
LISTING_HARD_MAX = 8 * LISTING_MAX


def _load_all(root, approvals, key, claude_home, find_skill, taken, keep, env) -> Listing:
    try:
        root_fd = _open_root(root)
    except FileNotFoundError:
        return Listing([], "")
    except Refused as e:
        return Listing([], f"the application agents folder: {e}")
    except OSError as e:
        return Listing([], f"the application agents folder cannot be read ({e.strerror})")
    entries, twice = _entries(approvals)
    entries = {k: v for k, v in (entries or {}).items() if k not in twice}
    out: dict[str, AppAgent] = {}
    notes: list[str] = []

    def read(name: str) -> AppAgent:
        return _read_agent(root_fd, name, root, key=key, claude_home=claude_home,
                           find_skill=find_skill, keep=(name == keep), env=env,
                           taken_names=taken.get("names", ()))

    try:
        try:
            names, cut = _scan_names(root_fd)
        except OSError as e:
            return Listing([], f"the application agents folder cannot be read ({e.strerror})")
        if cut:
            notes.append(f"the application agents folder holds more than "
                         f"{LISTING_HARD_MAX} entries; the rest are not listed")
        # An approved id is looked for by name, so no number of other
        # entries can hide it.
        present = set(names)
        # Read in approval-time order, so the one approved first is read first.
        approved_ids = sorted((n for n in entries if _ID.fullmatch(n) and (
            n in present or _exists(root_fd, n))), key=lambda n: (_at(entries.get(n)), n))
        others = sorted(n for n in present if n not in entries)
        for n in others[max(0, LISTING_MAX - len(approved_ids)):]:
            out[n] = AppAgent(id=n[:64], folder=root / n, problems=[
                f"the application agents folder holds more than {LISTING_MAX} entries; "
                "remove some to load this one"])
        others = others[:max(0, LISTING_MAX - len(approved_ids))]
        ids = []
        for n in others:
            if _ID.fullmatch(n):
                ids.append(n)
            else:
                out[n] = AppAgent(id=n[:64], folder=root / n, problems=[
                    "its folder name is not an id (lower-case letters, digits and hyphens)"])
        for n in approved_ids:
            out[n] = read(n)
        now = sorted((n for n in approved_ids if approval_refusal(out[n], approvals) == ""),
                     key=lambda n: (_at(entries.get(n)), n))
        order = now + sorted(set(approved_ids + ids) - set(now))
        for i, n in enumerate(order):
            if i >= CEILING:
                out[n] = AppAgent(id=n, folder=root / n, problems=[
                    f"there are already {CEILING} application agents; remove one to add this one"])
            elif cut and n not in now:
                # The scan stopped in the filesystem's order, so the rightful
                # holder of this one's id, wake phrase or job line may be
                # among the entries never seen: only approved-now agents,
                # opened by name, stand.
                out[n] = AppAgent(id=n, folder=root / n, problems=[
                    "the application agents folder holds too many entries to check them all "
                    "against each other; remove some to load this one"])
            elif n not in out:
                out[n] = read(n)
    finally:
        os.close(root_fd)
    _claims(order, out, approvals, taken)
    for a in out.values():
        a.why_unapproved = approval_refusal(a, approvals)
        a.approved = a.why_unapproved == ""
    return Listing(sorted(out.values(), key=lambda a: a.id), "", notes)


def _scan_names(root_fd: int) -> tuple[list[str], bool]:
    """The manifests folder's names, hidden ones passed over, at most
    LISTING_HARD_MAX, and whether the scan was cut short there."""
    names: list[str] = []
    with os.scandir(root_fd) as it:
        for e in it:
            if e.name.startswith("."):
                continue
            if len(names) >= LISTING_HARD_MAX:
                return names, True
            names.append(e.name)
    return names, False


def _exists(root_fd: int, name: str) -> bool:
    try:
        os.stat(name, dir_fd=root_fd, follow_symlinks=False)
        return True
    except FileNotFoundError:
        return False


#: Why a manifest is refused for what an agent removed before left under its
#: id (FXB 6; runtime.Config._leftover_ids). Fixed sentences: the id is the
#: only thing put in, and it has passed the id pattern.
LEFTOVER_LINKS = ("the Crew map still has links to or from {id}, left by an agent of that id "
                  "removed before, and approving this one would give them to it; "
                  "`agentvoice app revoke {id}` drops them")
LEFTOVER_FOLDER = ("a folder named {id} from an agent removed before is still among the "
                   "agents' folders, and approving this one would make it its own; move it "
                   "to the trash under Folders with no agent, in All on the Agents page")
LEFTOVER_NOTES = ("notes are still shared with {id}, an agent of that id removed before, and "
                  "approving this one would let it read them; take {id} off them on the "
                  "Communal page's Notes tab, or run `agentvoice app revoke {id}`")
LEFTOVER_UNREAD = ("whether an agent removed before left links or a folder under its id "
                   "cannot be told ({why})")


def _claims(order: list, agents: dict, approvals, taken: dict) -> None:
    """One id, one wake phrase, one job line each (decided: one job, one
    agent). In `order` (approved now by approval time, then the rest by id:
    a stale approval earns nothing), the first valid claimant keeps it and
    a later one is refused naming it."""
    voice_ids = {str(x) for x in taken.get("ids", ()) if isinstance(x, str)}
    voice_phrases = {_fold(x) for x in taken.get("phrases", ()) if isinstance(x, str)}
    left = taken.get("leftover")
    left = left if isinstance(left, dict) else {}
    left_links = {str(x) for x in left.get("links", ()) if isinstance(x, str)}
    left_folders = {str(x) for x in left.get("folders", ()) if isinstance(x, str)}
    left_notes = {str(x) for x in left.get("notes", ()) if isinstance(x, str)}
    left_why = left.get("why") if isinstance(left.get("why"), str) else ""
    left_approved = {str(x) for x in left.get("approved", ()) if isinstance(x, str)}
    held: dict[str, dict[str, str]] = {"id": {}, "phrase": {}, "job": {}}
    words = {"id": "the id", "phrase": "the wake phrase"}
    for n in order:
        a = agents.get(n)
        if a is None or not a.ok:
            continue
        m = a.manifest
        if m["id"] in voice_ids:
            a.problems.append(f"the id {m['id']} is a voice agent's")
        if _fold(m["wakePhrase"]) in voice_phrases:
            a.problems.append(f"the wake phrase “{m['wakePhrase']}” is the main agent's or a "
                              "voice agent's")
        # FXB 6: what an agent removed before left under this id (runtime.
        # Config._leftover_ids), which approving this one would hand it.
        if left_why and m["id"] not in left_approved:
            a.problems.append(LEFTOVER_UNREAD.format(why=left_why))
        if m["id"] in left_links:
            a.problems.append(LEFTOVER_LINKS.format(id=m["id"]))
        if m["id"] in left_folders:
            a.problems.append(LEFTOVER_FOLDER.format(id=m["id"]))
        if m["id"] in left_notes:
            a.problems.append(LEFTOVER_NOTES.format(id=m["id"]))
        mine = {"id": m["id"], "phrase": _fold(m["wakePhrase"]), "job": _fold(m["job"])}
        for kind, value in mine.items():
            other = held[kind].get(value)
            if other is not None:
                if kind == "job":
                    a.problems.append(f"the same job as {other}")
                else:
                    a.problems.append(f"{words[kind]} “{value[:48]}” is taken by {other}")
        if a.problems:
            continue
        for kind, value in mine.items():
            held[kind][value] = a.id
