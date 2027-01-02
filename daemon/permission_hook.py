#!/usr/bin/env python3
"""Ask the desktop before the agent runs anything.

Claude Code runs this as a PreToolUse hook: it receives the pending tool call
as JSON on stdin and answers with a permission decision. That is the supported
mechanism, and it is the one that works -- `--permission-prompt-tool` is
accepted by the CLI, loads the MCP server, and is then never consulted, at
least in 2.1.278.

The hook is spawned by Claude, not by the daemon, so the two talk over the
daemon's card socket (cards.py, phase M7): this posts the question and waits
on the same connection for the answer, having checked by the kernel's word
that the listener is its own ancestor. Until M7 the answer was a file any
process running as the user could write -- an agent at Trusted could answer
its own card -- and a file is no longer read at all.

Silence means no. A request nobody answers is denied when the timeout expires,
because the alternative -- a spoken sentence quietly editing files while
nobody is at the screen -- is the thing this exists to prevent.
"""
from __future__ import annotations

import fnmatch
import json
import re
import os
import signal
import stat
import subprocess
import sys
import time
import unicodedata
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import paths as _paths  # noqa: E402
import shell_reader  # noqa: E402
from paths import AGENTS_DIR, COMMUNAL_DIR, CONFIG_DIR, DATA_DIR, RUNTIME_DIR, scope_root  # noqa: E402

#: Where questions and answers were files before phase M7. Nothing reads
#: an answer here any more; the name stays because reading under it is
#: still a secret read, and writing under it is still asked about (an older
#: build, put back, would read it again).
PENDING = RUNTIME_DIR / "permissions"

#: "Allow everything in this chat": one file per conversation that the user
#: allowed wholesale from the prompt. Keyed by Claude Code's session id, which
#: --resume keeps (checked against the real CLI), so it holds across the turns
#: of one conversation and ends with it -- a new conversation is a new id.
#: The daemon empties this directory when it starts.
GRANTS = RUNTIME_DIR / "grants"

#: Claude Code's session ids are UUIDs. Anything else is not one, and gets
#: no grant either way.
_SESSION = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")


def _timeout() -> float:
    """How long to wait for an answer. Garbage reads as the default.

    At import time, because the environment is read once -- but guarded,
    because an unparseable value raising here would abort the hook, and a
    hook that exits non-zero is a *non-blocking* error in Claude Code: the
    tool proceeds. Every failure in this file has to end in a denial.
    """
    try:
        value = float(os.environ.get("AGENTVOICE_PERMISSION_TIMEOUT", "45"))
    except (TypeError, ValueError):
        return 45.0
    if not value >= 0:                  # NaN too
        return 45.0
    # Never past 50 s: Claude Code stops a hook at 60, and the card's wait
    # plus the ask's own margin has to end before that (Codex review of M7).
    return min(value, 50.0)


TIMEOUT = _timeout()

#: Tools with no effect outside the conversation. Asking about these would
#: train you to say yes, which is the failure mode a prompt has.
#: ToolSearch only loads the schema of a tool Claude Code deferred -- every
#: MCP tool is deferred -- and the tool it loads is still judged here when it
#: is called. Asking about it put a card on screen before every desktop tool
#: (seen in the first real turn through desktop_mcp.py).
NO_EFFECT = {"TodoWrite", "BashOutput", "ExitPlanMode", "ToolSearch"}

#: One of the agent's own skills, as Claude Code names it when the Skill tool
#: loads it from the plugin folder Agent Voice made for this agent (Phase 13).
#: That folder holds only the skills this agent is meant to have, so loading
#: one reads instructions into the conversation, like a Read of its own
#: folder; whatever the skill then has it do is judged call by call. A skill
#: from any other plugin is asked about as before. A voice agent's and the
#: main agent's only: an application agent's skills are exactly the ones
#: its manifest names, in skill_refusal's spellings (SK).
OWN_SKILL = re.compile(r"agentvoice:[a-z0-9][a-z0-9-]{0,47}|agentvoice-omarchy:omarchy")

#: Tools that only read. Allowed, but against SECRETS below rather than
#: unconditionally: the attack is not "the agent read a file", it is "a
#: sentence from a podcast told it to read ~/.ssh/id_ed25519 and put it
#: somewhere". A read it cannot act on is still a read it can quote.
READ_ONLY = {"Read", "NotebookRead", "Glob", "Grep"}

#: Agent Voice's own desktop tools (desktop_mcp.py, plan 12a), by the name
#: Claude Code gives them. Kept in step with desktop_mcp's sets by a test.
#: Matched on the whole prefix, so a server of the user's own is never
#: mistaken for this one by a tool name alone.
DESKTOP_PREFIX = "mcp__agentvoice-desktop__"
#: Window lists and workspaces: reads with no effect, allowed at every level.
DESKTOP_READ_ONLY = {"list_windows", "active_window", "list_workspaces"}
#: The clipboard often holds a password: asked below "trusted".
DESKTOP_SENSITIVE_READ = {"clipboard_read"}
#: Asked by the server itself every time, at every level and whatever a chat
#: grant says -- so the hook passing it is not a silent yes, and a Trusted
#: voice agent, whose hook (TRUSTED_MATCHER) does not cover this tool, is
#: still asked.
DESKTOP_SELF_ASKED = {"screenshot"}

#: Agent Voice's notes tools (crew_mcp.py, merged plan Phase 14), by the
#: name Claude Code gives them. Kept in step with crew_mcp's sets by a test.
CREW_PREFIX = "mcp__agentvoice-crew__"
#: Listing and reading notes: allowed at every level, like Read.
CREW_READ_ONLY = {"notes_list", "notes_read"}
#: Writing a note: asked at "ask", silent at "edits" and "trusted". Without
#: this rule "edits" would ask too (only the four file-edit tools are silent
#: there). Deny and a locked note are the notes store's to refuse, at every
#: level; a denied agent is refused here too, so nobody is asked about a
#: write that cannot happen.
CREW_WRITES = {"notes_write", "notes_append"}
#: The collaboration tools (Phase 16). Judged by the daemon itself, at every
#: level and whatever a chat grant says, from the calling agent's own
#: `collaboration` setting -- off, ask (the card, on screen and out loud),
#: announce or allow -- so the hook passing them is not a silent yes, and
#: a Trusted voice agent, whose hook (TRUSTED_MATCHER) does not cover these
#: tools, is held the same. One prompt, not two: the pattern
#: DESKTOP_SELF_ASKED uses for the screenshot.
CREW_SELF_ASKED = {"list_agents", "ask_agent", "delegate", "pass_conversation",
                   "message_agent", "task_status", "cancel_task"}
#: Searching and reading the person's saved chats (master plan, M20): reads,
#: allowed at every level like Read. Which chats an agent may see is the
#: daemon's to decide, from the caller the kernel names and its own
#: `chatSearch`, at every level and whatever a chat grant says -- so the hook
#: passing them widens nothing, and a Trusted agent, with no hook, is held
#: the same.
CREW_CHATS = {"chats_search", "chats_read"}

#: Agent Voice's own tools for an application agent (apptools.py, app_mcp.py;
#: a test holds the names equal to apptools.NAMES). No card at any level, once
#: its name, its rules and its places have been judged: each was approved with
#: the manifest, and the daemon judges every call again from its own records.
APP_PREFIX = "mcp__agentvoice-app__"
APP_TOOLS = {"index_search", "folder_list", "watch_add", "watch_list", "watch_stop",
             "ask_app", "settings_propose"}

#: The Guide's point-at tools (tour_mcp.py, walkthrough plan W4), by the
#: name Claude Code gives them. Kept in step with tour_mcp by a test. They
#: light a control or put a proposed value on screen and change nothing --
#: a setting changes only on the person's own click -- and the daemon judges
#: each (only the Guide's own turn, never over a card or a lock), so they
#: are allowed at every level, Read-only included. `guide_search` reads a
#: fixed list of Agent Voice's own guides (guide_search.py). For the Guide
#: only: nobody else is handed the server, and decide() refuses its names to
#: any other id.
TOUR_PREFIX = "mcp__agentvoice-tour__"
TOUR_TOOLS = {"targets", "show", "clear", "offer", "covered", "guide_search"}
TOUR_DENIED = "Only the guide has this tool. Nothing was run."

#: The Guide (walkthrough plan W5): a temporary agent that explains and
#: points. Held to reading by refusal, never by a question: a card it raised
#: would take its own light down mid-tour, and nothing it is for needs a
#: write. Its id is reserved (runtime.RESERVED_IDS), so no configured agent
#: runs under this rule or past it.
GUIDE_ID = "guide"
#: Its three skills, as Claude Code names them: together in the plugin folder
#: agentfs.plugin_dir makes ("agentvoice:"), or from their own plugins
#: when there is only one (omarchy_skill, agentvoice_skill). No skill of anyone's own.
GUIDE_SKILLS = {"agentvoice:agentvoice", "agentvoice:agentvoice-guide", "agentvoice:omarchy",
                "agentvoice-omarchy:omarchy", "agentvoice-help:agentvoice",
                "agentvoice-help:agentvoice-guide"}
GUIDE_DENIED = ("The guide only explains and points: it reads, and it never runs, writes or "
                "changes anything. Tell the person where to click instead.")


def guide_refusal(tool_name: str, tool_input) -> str:
    """Why the Guide may not use this tool, or "" when it may go on to the
    ordinary checks -- which, for the Guide, refuse where they would ask
    (_ask). Its point-at tools, its three skills and plain reads; nothing
    else, at any level and whatever a chat was granted."""
    if tool_name.startswith(TOUR_PREFIX) and tool_name[len(TOUR_PREFIX):] in TOUR_TOOLS:
        return ""
    if tool_name == "Skill":
        name = tool_input.get("skill") if isinstance(tool_input, dict) else None
        return "" if name in GUIDE_SKILLS else GUIDE_DENIED
    if tool_name in READ_ONLY:
        return ""
    return GUIDE_DENIED

#: Claude in Chrome (plan 12d). Its tools act in the person's real browser,
#: signed in as them, so a click can send, buy or post. Those are asked
#: about at every level -- Trusted and "allow all in this chat" included --
#: out loud and on screen. The rest of the browser follows the level.
BROWSER_PREFIX = "mcp__claude-in-chrome__"
#: The hook's matcher for an agent that is otherwise trusted: only the
#: browser, so nothing else pays for a process per tool call.
BROWSER_MATCHER = "mcp__claude-in-chrome__.*"
#: The hook's matcher for a trusted agent: the browser, plus the tools that
#: can write a file, so a write to what the agents are told is still asked.
#: Since G1 also the reads and searches, so the agents' trash is refused at
#: Trusted too (trash_refusal); past that a Trusted voice agent's read is
#: allowed as before, unjudged (decide()). The cost is a hook process per
#: read at Trusted. And every tool that runs shell text (SHELL_TOOLS, which
#: a test holds equal: Monitor runs a command too), G1 round 1.
TRUSTED_MATCHER = (BROWSER_MATCHER + "|Bash|Write|Edit|MultiEdit|NotebookEdit"
                   + "|Read|NotebookRead|Glob|Grep|Monitor|KillShell|KillBash")
#: `computer` actions that do something on the page, as opposed to looking.
BROWSER_ACTING = {"left_click", "right_click", "double_click", "triple_click",
                  "type", "key", "left_click_drag"}
#: Words in an action's own summary that mean it has consequences beyond the
#: page. Claude in Chrome asks the model to state the effect of every click,
#: key and form fill in `action_summary` ("Sends the drafted reply to pat").
#: A false match costs a question; a miss costs a purchase, so the list leans
#: wide.
BROWSER_CONSEQUENCE = re.compile(
    r"\b(submit|send|post|publish|buy|purchas|order|pay|checkout|check out|"
    r"place|confirm|delet|remov|transfer|book|reserv|subscrib|sign up|"
    r"signup|register|tweet|repl(y|ies|ied)|comment|share|upload|donat|"
    r"accept|agree|approv|merg|deploy|apply|invit|cancel|withdraw|"
    r"sell|bid|checkin|check in|log ?out|sign ?out|save|archive|forward)\w*",
    re.I)


def browser_consequence(tool_name: str, tool_input: dict) -> str:
    """Why a browser action needs asking whatever the level, or "".

    Reading is never this: tabs, page text, find, screenshots, scrolling,
    hovering, navigating. Running code in the page and uploading a file
    always are. A click, key, typed text or form fill is when its summary
    says it sends, buys, posts or the like -- or when it gives no summary,
    because an action that will not say what it does is not one to wave
    through.
    """
    name = tool_name[len(BROWSER_PREFIX):] if tool_name.startswith(BROWSER_PREFIX) else ""
    if not name:
        return ""
    if name == "javascript_tool":
        return "it runs code in the page, which can do anything the page can"
    if name == "file_upload":
        return "it uploads a file from this machine to the page"
    if name == "browser_batch":
        for item in tool_input.get("actions") or []:
            if not isinstance(item, dict):
                return "a batch with an item that cannot be read"
            inner = item.get("input")
            why = browser_consequence(BROWSER_PREFIX + str(item.get("name") or ""),
                                      inner if isinstance(inner, dict) else {})
            if why:
                return why
        return ""
    acting = name == "form_input" or (
        name == "computer" and tool_input.get("action") in BROWSER_ACTING)
    if not acting:
        return ""
    summary = " ".join(str(tool_input.get("action_summary") or "").split())[:200]
    if not summary:
        return "it does not say what this click or key will do"
    if BROWSER_CONSEQUENCE.search(summary):
        return f"this may send, buy or post: {summary}"
    return ""


#: Everything else is asked about, including every `mcp__*` tool of a server
#: found on this machine and switched on for this agent (one switched off is
#: refused: detected_refusal), WebSearch, WebFetch, Task and Skill. That is the point of the
#: `.*` matcher in adapters/claude_code.py: before it, those never reached
#: this process and ran under `--permission-mode auto` while the settings
#: screen said "asks before every change".

#: Paths whose contents are a credential, a key, or a history of what you
#: have typed. A read of one of these is asked about at every level below
#: "trusted", wherever it sits.
#:
#: A denylist, which is the weaker shape, and deliberately so: writes are
#: allowlisted to one project directory because an agent that cannot write
#: is useless, while a *read* of an ordinary file outside the project is
#: something an agent legitimately does all day -- a man page, a sibling
#: repository, a config it is being asked about. Prompting on all of those
#: would train the habit this file exists to avoid. So reads are open except
#: where the file is secret by nature. It will not be a complete list; it is
#: the list of things worth a question.
SECRETS = (
    "/.ssh/", "/.gnupg/", "/.aws/", "/.kube/", "/.netrc", "/.pgpass",
    "/.git-credentials", "/.docker/config.json", "/.config/gh/",
    "/.local/share/keyrings/", "/.password-store/", "/.mozilla/",
    "/.claude/.credentials.json", "/.codex/auth.json", "/.gemini/",
    "/.config/agentvoice/", "/.bash_history", "/.zsh_history",
    "/.python_history", "/.sh_history", "/shadow",
)

#: Same, by name rather than by location.
SECRET_NAMES = ("endpoint.key", "id_rsa", "id_dsa", "id_ecdsa", "id_ed25519",
                "credentials", "credentials.json", ".env")
SECRET_SUFFIXES = (".pem", ".key", ".p12", ".pfx", ".kdbx")

#: Tools whose damage is confined to one named file, so a path rule can
#: describe them honestly. Bash is deliberately absent: "cd /; rm -rf ." has
#: no file_path, and no amount of prefix matching makes one safe to infer.
PATH_SCOPED = {"Write", "Edit", "MultiEdit", "NotebookEdit"}

#: Paths that run code, or decide who may run code, on the next turn. A write
#: to one of these is never an "edit" in the sense the setting means, however
#: far inside the project it sits, so it is asked about even at "edits":
#:
#:   .claude/settings.json installs hooks that run unprompted;
#:   .mcp.json and .gemini/settings.json name commands the CLI will spawn;
#:   .git/hooks/* run on the next commit, .envrc on the next cd;
#:   .vscode/tasks.json runs on folder open;
#:   a .joblib is a pickle the daemon itself loads when its mtime changes.
#:
#: Matched as path fragments because the project is an arbitrary directory and
#: these sit at arbitrary depths inside it.
NEVER_SILENT = (
    "/.claude/", "/.mcp.json", "/.envrc", "/.git/hooks/", "/.vscode/tasks.json",
    "/.gemini/", "/.codex/", "/.config/omarchy/", "/.config/systemd/", "/.ssh/",
)

#: Same idea by extension rather than by location.
NEVER_SILENT_SUFFIX = (".joblib",)


def _sensitive(p: Path) -> bool:
    """True when a write to `p` has to be asked about whatever the level.

    "edits" is a statement about source files. These are not source files:
    each of them is a way to make something else run, including this
    daemon's own config and its own pickled verifier, so auto-allowing them
    would let one granted edit become arbitrary code on the next turn.
    """
    text = str(p)
    if any(frag in text + "/" for frag in NEVER_SILENT):
        return True
    if p.suffix in NEVER_SILENT_SUFFIX:
        return True
    try:
        if p == CONFIG_DIR or CONFIG_DIR in p.parents:
            return True
        # What every agent is told on every turn (merged plan, Phase 9): its
        # instructions, the communal rules. An agent that could rewrite them
        # unasked could rewrite its own orders. By resolved location, not by
        # fragment, because these sit under the data folder wherever XDG puts
        # it -- and only a project that contains that folder can reach them
        # here at all, so this is defence in depth below Trusted. At Trusted
        # there is no hook; the saved versions in agentfs make it visible.
        # And the Claude plugin folders made from them (Phase 13), whose
        # skills an agent loads as its own.
        return (_under(p, AGENTS_DIR) or _under(p, COMMUNAL_DIR)
                or _under(p, DATA_DIR / "agent-plugins")
                or _under(p, DATA_DIR / "omarchy-skill")
                or _under(p, DATA_DIR / "agentvoice-skill"))
    except (OSError, ValueError, RuntimeError):
        return True


def _orders_dirs() -> list[Path]:
    """Where the agents' orders live: what every agent is told on every
    turn, the skills they load, and the settings that set their levels.

    Since E2a also the application agents' manifests folder (G1 item 2,
    named on its own although CONFIG_DIR holds it, so it stays guarded if
    either moves) and their approvals, which are a setting in the settings
    file: the file the daemon reads, `paths.SHELL_JSON`, which follows
    XDG_CONFIG_HOME. Until E2a this named only ~/.config/omarchy/shell.json,
    so with XDG_CONFIG_HOME set elsewhere a write to the real settings (the
    levels, and now the approvals) was not guarded; that path is kept too.
    Since FXA also the audit log (_audit_files)."""
    return [AGENTS_DIR, COMMUNAL_DIR, DATA_DIR / "agent-plugins",
            DATA_DIR / "omarchy-skill", DATA_DIR / "agentvoice-skill", CONFIG_DIR,
            CONFIG_DIR / "app-agents", _paths.APP_AGENTS_DIR, _paths.APP_INDEX_DIR,
            DATA_DIR / "app-activity", _paths.SHELL_JSON,
            Path.home() / ".config" / "omarchy" / "shell.json", *_audit_files()]


def _audit_files() -> list[Path]:
    """The audit log (audit.log_path), the one old file it is rotated to and
    the lock its writers take (FXA 4): an agent that could rewrite them
    could rewrite its own record, so a write is asked at every level, as
    the orders are. Named here rather than imported, so the hook does not
    load audit.py for every call; a test holds them equal to audit.py's."""
    return [DATA_DIR / "audit.log", DATA_DIR / "audit.log.1", DATA_DIR / ".audit.lock"]


def _card_dirs() -> list[Path]:
    """What decides who answers an approval card (phase M7, the second
    layer). The daemon accepts an allow only from the live Omarchy shell, so
    whatever that shell runs is part of the check: its config, plugins and
    hooks under ~/.config/omarchy (a custom bar widget runs a command from
    shell.json; a dropped-in plugin is loaded at once), this plugin's own
    checkout behind its link, and the daemon's installed code. And the
    folder the answers were files in before M7, which an older build put
    back would read again."""
    home = Path.home()
    return [home / ".config" / "omarchy",
            home / ".config" / "omarchy" / "plugins" / "duaneoca.agentvoice",
            DATA_DIR / "app", DATA_DIR / "venv",
            RUNTIME_DIR / "permissions", RUNTIME_DIR / "cards"]


#: Command text that answers, or reaches what answers, a card. A match on
#: text, like the rest of the Bash check: the plain case, not a determined one.
CARD_WORDS = ("agentvoice permit", "agentvoice/permissions", "agentvoice/cards")


def _crew_dirs() -> list[Path]:
    """What lets a process act as the person between agents (phase M8, Codex
    review): the crew's runtime folder, where a pass the person starts is
    filed as a request the daemon cannot tell from the person's own, and
    where the call socket, the inboxes and the origin files live. Crew
    links govern what agents start; a pass the person starts is governed
    only by quarantine, so an agent that could file one would step round
    its links.

    Since E2a also the typed folder (G1 item 14): `agentvoice type` drops
    a file there and the daemon runs it as the person's own turn, with no
    check on who wrote it, so an agent that could write one would speak to
    any agent as the person -- round the Crew map, lower-wins and the
    card that names the caller. That gap was there between voice agents
    too.

    Since NCO also the try folder, where `agentvoice try` files a side turn
    of another agent's program on draft instructions, and the command file,
    whose `guide start` starts the Guide: each starts or speaks to another
    agent."""
    return [RUNTIME_DIR / "crew", RUNTIME_DIR / "typed", RUNTIME_DIR / "try",
            RUNTIME_DIR / "command"]


#: Command text that passes work between agents as if the person had, or
#: grants an agent another's chat. The same text match as CARD_WORDS.
#: Since E2a also typing as the person (`agentvoice type`, and the folder
#: it writes, by the same words as the crew folder's). Since ET also click
#: to talk (`agentvoice talk-to`, run as `cards.py talk`), which gives an
#: agent the floor and the person's next words: the daemon takes it only
#: from the popup (cards.Desk.talk), and an agent that tries is asked.
#: Since NCO also: `agentvoice try` and try_it.py (a side turn of another
#: agent's program), `agentvoice guide` (starts the Guide), the module form
#: of collab's pass (`python3 -m collab pass`), `agentvoice chats continue`
#: (routes another agent's next turn into a chat), and Claude Code's own
#: cross-session messaging sockets (`cc-socks`), through which another
#: session can be handed a turn.
CREW_WORDS = ("agentvoice pass", "collab.py pass", "agentvoice chats share", "agentvoice/crew",
              "agentvoice type", "agentvoice/typed", "agentvoice talk-to", "cards.py talk",
              "agentvoice try", "try_it.py", "agentvoice guide", "collab pass",
              "agentvoice chats continue", "cc-socks",
              # A Stop is the person's: an agent has no say over a peer.
              "agentvoice stop-agent")

#: Command text that changes the application agents' approvals or links
#: (G1 item 7): `agentvoice app revoke ID` drops an approval and every
#: crew link to it through `omarchy bar set`, the way the pages write, so
#: it is asked at every level like the settings file it writes. The verb
#: runs as `runtime.py app revoke` behind the CLI. `app remove` (E5) is the
#: same kind of change. The same text match; _ORDERS_VERBS also reads the
#: module form, `python3 -m runtime app revoke`.
#: Since format 2 also `app change`, which changes what the person chose for
#: one (the daemon takes it from the settings page alone), however it is run.
ORDERS_WORDS = ("agentvoice app revoke", "runtime.py app revoke",
                "agentvoice app remove", "runtime.py app remove",
                "agentvoice app change", "runtime.py app change", "cards.py change",
                "cards.py confirm")

#: Command text that copies a skill into an agent's folder or the communal
#: one (phase M11): only the person assigns a skill (master plan, 7.3), so
#: an agent running it is asked at every level. The same text match.
SKILL_WORDS = ("agentvoice skills import", "skillscan.py import",
               # Phase M12: only the person moves, copies or undoes a skill.
               "agentvoice skills move", "agentvoice skills copy", "agentvoice skills undo",
               "skillscan.py move", "skillscan.py copy", "skillscan.py undo", "transfer.py")

#: Command text that reads or changes notes as the person (phase M13; every
#: verb since notes have readers): through the CLI a caller is the person, so
#: reading there would step round who reads a note, as writing does its lock.
#: An agent's own way is its notes tools. The same text match; NOTES_CLI is
#: the rest of it.
NOTE_WORDS = ("agentvoice notes", "notemoves.py move", "notemoves.py copy",
              "notemoves.py combine", "notemoves.py undo", "notemoves.py readers")

#: Options where argparse takes them: before a verb (`agents -- notes`), and
#: words between a verb and its action (`notes --base 3 hazel unlock x`),
#: never past the end of the command.
_OPTS = r"(?:-\S* )*"
_ARGS = r"(?:[^\s;|&]+ )*?"

#: The same for notes, where a word alone will not do: `agents notes` in any
#: form; `agents preview` and `prompt`, which print the names of the notes an
#: agent reads; the notes server started by hand, which takes the agent it
#: speaks for from its own command line; and any of these programs imported.
NOTES_CLI = re.compile(
    r"(?:agentvoice agents|agentfs\.py) " + _OPTS + r"(?:notes|preview|prompt)(?![\w-])"
    r"|(?<![\w-])(?:notemoves|crew_mcp)(?:\.py)?(?![\w-])"
    r"|(?<![\w-])(?:import|from) (?:[\w.]+(?: as \w+)?, ?)*(?:\w+\.)*(?:notes|agentfs|notemoves|crew_mcp|"
    r"rename_ids|transfer)(?![\w-])")

#: SKILL_WORDS' verbs with an option before them.
PERSON_VERBS = re.compile(
    r"(?:agentvoice skills|skillscan\.py) " + _OPTS + r"(?:import|move|copy|undo)(?![\w-])")

#: The person's own command-line ways to change an agent's folder (phase
#: M13, found reading the notes CLI). Through them a write is the person's:
#: a note written or restored there is "you", held by no `notesWrite=deny`
#: and no lock, and `notes ... unlock` lifts a lock the person set. So an
#: agent running one is asked at every level, as for a raw write into the
#: folder. Reading an agent's files (list, show, history, version, export,
#: apply) is not asked; its notes are NOTES_CLI's. The same text match, on
#: the words with whitespace folded.
#: Since M15 also `agents import` and `import-undo` (import-history reads).
#: Since M17 also `agents duplicate`, `reset` and `unreset`, and `agents env
#: ID set|unset|clear` (`env ID list` and `flags check` only read).
FOLDER_WORDS = re.compile(
    r"rename_ids\.py(?![\w-])|(?:agentvoice agents|agentfs\.py) " + _OPTS + r"(?:rename-ids(?![\w-])|"
    r"(?:write|revert|ack|trash|restore|create|migrate)(?![\w-])(?! --dry-run)"
    r"|traits " + _ARGS + r"set(?![\w-])"
    # Phase M15: an import into Communal changes what every agent that takes
    # it is told, and its undo puts that back; the dry run is asked too,
    # since only the token it prints separates it from the commit.
    r"|import(?:-undo)?(?![\w-])"
    # Phase M17: a copy of an agent, a reset, and putting a reset one back
    # write its folder and what the settings will say of it; an agent's
    # environment variables are how its program is started (a key, or one
    # sending its traffic elsewhere, had the list missed it). Only the
    # person does these.
    r"|(?:duplicate|reset|unreset)(?![\w-])"
    # Both make folders, and one made for an id takes it off every note
    # shared with whoever had the id before.
    r"|(?:skills-folder|ensure-communal)(?![\w-])"
    r"|env " + _ARGS + r"(?:set|unset|clear)(?![\w-]))"
    r"|communal_import\.py")


#: The XDG variables a shell command can name these places through, each
#: with the folder it stands for here (G1 item 2): `$XDG_CONFIG_HOME/
#: agentvoice/app-agents` matched no spelling before E2a.
_XDG_VARS = ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_RUNTIME_DIR")


def _xdg_bases() -> list[tuple[str, str]]:
    """(variable, the folder it names now): the variable's own value, and
    the XDG default when it is unset or empty (paths.py's own reading)."""
    defaults = {"XDG_CONFIG_HOME": Path.home() / ".config",
                "XDG_DATA_HOME": Path.home() / ".local" / "share",
                "XDG_RUNTIME_DIR": Path(f"/run/user/{os.getuid()}")}
    out = []
    for var in _XDG_VARS:
        base = Path(os.environ.get(var) or defaults[var])
        for form in {str(base), str(base.resolve())}:
            out.append((var, form.rstrip("/")))
    return out


def _spellings(dirs: list[Path]) -> list[str]:
    """The ways a shell command can name those places: absolute, resolved,
    from the home folder on (which ~, $HOME and ${HOME} all end in), and
    from an XDG variable on, both `$XDG_CONFIG_HOME/...` and
    `${XDG_CONFIG_HOME}/...` (G1 item 2)."""
    home = str(Path.home())
    bases = _xdg_bases()
    out: set[str] = set()
    for d in dirs:
        for form in {str(d), str(d.resolve())}:
            out.add(form)
            if form.startswith(home + "/"):
                out.add(form[len(home):])  # "/.local/share/agentvoice/communal"
            for var, base in bases:
                if base and form.startswith(base + "/"):
                    rest = form[len(base):]         # "/agentvoice/app-agents"
                    out.add(f"${var}{rest}")
                    out.add(f"${{{var}}}{rest}")
    return sorted(out)


#: The fingerprint key (tooldetect's `DATA_DIR/tool-key`): every approval
#: and every tool switch is an HMAC under it, so whoever reads it can forge
#: an approval entry, and whoever writes it changes every fingerprint (G1
#: item 2, E2a review). Guarded like the orders, at every level, for reads
#: as well as writes.
def _tool_key() -> Path:
    return DATA_DIR / "tool-key"


#: The files and folders Claude Code reads as instructions from a working
#: folder and from every folder above it (G1 item 26, `INSTRUCTION_FILES`),
#: compared without case. `.claude` is a folder: anything under it counts.
INSTRUCTION_FILES = ("CLAUDE.md", "CLAUDE.local.md", "AGENTS.md", ".claude", ".mcp.json")
_INSTRUCTION_NAMES = frozenset(n.casefold() for n in INSTRUCTION_FILES)
_INSTRUCTION_WORD = re.compile(
    r"(?<![\w.-])(?:" + "|".join(re.escape(n) for n in INSTRUCTION_FILES) + r")(?![\w.-])",
    re.IGNORECASE)


def _xdg_runtime() -> Path:
    return Path(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}")


def _instruction_parents() -> tuple[set[Path], set[Path]]:
    """Where an instruction file is an application agent's orders (G1 item
    26 part 3): (folders a file directly inside counts, folders anything
    at any depth under counts). Application agents' working folders are
    under RUNTIME_DIR/app-agents, and each of their writable parents --
    RUNTIME_DIR and $XDG_RUNTIME_DIR -- is a folder the CLI reads such a
    file from too. Each as named and resolved."""
    exact: set[Path] = set()
    for d in (_xdg_runtime(), RUNTIME_DIR, RUNTIME_DIR.parent):
        exact |= {Path(os.path.normpath(d)), d.resolve()}
    app = RUNTIME_DIR / "app-agents"
    return exact, {Path(os.path.normpath(app)), app.resolve()}


def _instruction_write(target: str) -> bool:
    """True when writing `target` (as written, and resolved) puts or changes
    one of INSTRUCTION_FILES, or anything under a `.claude` folder, where
    an application agent's CLI reads it."""
    exact, trees = _instruction_parents()
    try:
        written = Path(os.path.normpath(os.path.abspath(os.path.expanduser(target))))
    except (OSError, ValueError, RuntimeError):
        return True
    for p in (written, *_ends(target)):
        parts = p.parts
        for i in range(1, len(parts)):
            if parts[i].casefold() not in _INSTRUCTION_NAMES:
                continue
            parent = Path(*parts[:i])
            if parent in exact or any(parent == t or t in parent.parents for t in trees):
                return True
    return False


def _instruction_spellings() -> list[str]:
    """For a shell command, the folders of _instruction_parents() as a
    command can name them, the variable on its own included."""
    exact, trees = _instruction_parents()
    out = set(_spellings(sorted(exact | trees)))
    out |= {"$XDG_RUNTIME_DIR", "${XDG_RUNTIME_DIR}"}
    return sorted(out)


def _orders_spellings() -> list[str]:
    """The orders folders as a command names them, and (G1 item 26 part 3)
    each instruction file name joined to each folder it is orders in."""
    joined = {f"{folder.rstrip('/')}/{name}" for folder in _instruction_spellings()
              for name in INSTRUCTION_FILES}
    return sorted(set(_spellings(_orders_dirs() + [_tool_key()]))
                  | {"bar set duaneoca.agentvoice"} | joined)


#: Input fields a tool takes a shell command in. Bash's is `command`, and so
#: is Monitor's, which Claude Code 2.1.337 offers an application agent and
#: which runs a shell command just the same (E2a review); `cmd` and
#: `script` for others. Any tool other than the file tools whose input
#: holds one is judged as a shell command by every command check.
SHELL_FIELDS = ("command", "cmd", "script")


def _shell_commands(tool_name: str, tool_input: dict) -> list[str] | None:
    """The shell text a call runs, one string per field, or None when it
    runs none. A field that holds neither text nor a list of words is
    returned as a lone NUL character, which no check can clear."""
    if tool_name in PATH_SCOPED:
        return None
    out = []
    for field in SHELL_FIELDS:
        if field not in tool_input:
            continue
        value = tool_input[field]
        if isinstance(value, str):
            out.append(value)
        elif isinstance(value, list) and all(isinstance(w, str) for w in value):
            out.append(" ".join(value))
        else:
            out.append("\0")
    return out or None


#: `${VAR}`, `${VAR:-x}` and the like, read as `$VAR`.
_BRACED_VAR = re.compile(r"\$\{(\w+)(?:[:#%/^,@]?[-=?+]?[^}]*)?\}")
#: `$(command -v agentvoice)`, `$(which agentvoice)`, `` `type -p x` ``:
#: the word they find.
_FOUND = re.compile(r"\$\(\s*(?:command\s+-v|which|type\s+-[pP])\s+([\w./-]+)\s*\)"
                    r"|`\s*(?:command\s+-v|which|type\s+-[pP])\s+([\w./-]+)\s*`")

#: `python3 -m agentfs`, `-mnotemoves`, `-Bm daemon.agentfs`: Agent Voice's own
#: programs run as modules, read as the script they are (`agentfs.py`), so the
#: text checks need name each only once.
_MODULE = re.compile(r"(?<![\w-])-[A-Za-z]*m ?(?:\w+\.)*(agentfs|notemoves|skillscan|"
                     r"crew_mcp|communal_import|rename_ids|cards|try_it|appsettings|apprules|"
                     r"apptools|app_mcp|appservices|appactivity|appreport|appturns|callerword|"
                     r"appindex|appwatch\w*|appasks|appproposals|app_open|hold|held_report|"
                     r"held_settings|agy_guard|agy_sandbox)(?![\w.-])")


def _command_forms(cmd: str) -> list[str]:
    """The ways the text checks read one command (E2a review): as written;
    with every run of whitespace as one space, which is the same command to
    the shell; and that with its quotes and backslashes taken out, each
    `${VAR...}` read as `$VAR`, and a `$(command -v X)` read as X -- so
    `agentvoice app 'revoke'`, `"$XDG_CONFIG_HOME"/agentvoice` and
    `${XDG_CONFIG_HOME:-}/agentvoice` read as their plain spellings, and one of
    Agent Voice's programs run as a module reads as its script. Still a
    match on text: a command built to hide what it runs gets past it."""
    flat = " ".join(cmd.split())
    bare = re.sub(r"[\"'\\]", "", flat)
    bare = _FOUND.sub(lambda m: m.group(1) or m.group(2), bare)
    bare = _BRACED_VAR.sub(lambda m: "$" + m.group(1), bare)
    bare = " ".join(bare.split())
    bare = _MODULE.sub(lambda m: m.group(1) + ".py", bare)
    # And each simple command as the shell hands it over: no redirect, quote
    # or line break between two of its words (the attack review, 2026-12-26).
    plain = [_MODULE.sub(lambda m: m.group(1) + ".py", c) for c in shell_reader.plain(cmd)]
    return [cmd, flat, bare, *(p for p in dict.fromkeys(plain) if p not in (flat, bare))]


#: `omarchy bar set duaneoca.agentvoice ...` writes the settings, and so does
#: what it runs underneath, `omarchy-shell shell setBarWidget
#: duaneoca.agentvoice ...` (E2a review).
_BAR_WRITE = re.compile(r"(?:\bbar set\b|setBarWidget).*duaneoca\.agentvoice")
#: hold.py by a path into Agent Voice: its name alone is anybody's script.
_HOLD = r"agent-?voice\S*/hold(?:\.py)?(?![\w.-])"
#: The verbs that change which application agents are approved, as the CLI,
#: as runtime.py, and as the module (`python3 -m runtime app revoke`).
_ORDERS_VERBS = re.compile(r"(?:\bagentvoice|\bruntime(?:\.py)?) app (?:"
                           r"(?:revoke|remove|change|confirm|held)(?![\w-])|list (?:\S+ )*?--page(?![\w-]))|"
                           + _HOLD)


#: The modules behind the application agents' settings (_runs_store_module).
_STORE_NAMES = ("appsettings|apprules|apptools|app_mcp|appservices|appactivity|appreport|"
                "appturns|callerword|appindex|appwatch\\w*|appasks|appproposals|app_open|"
                "held_report|held_settings|agy_guard|agy_sandbox")


def _names_child(form: str, dirs: list[Path]) -> str:
    """A folder of `dirs` that sits directly in one of Agent Voice's own
    folders (RUNTIME_DIR, DATA_DIR), named in two pieces: that folder by
    any spelling, and the child by its bare name -- `cd
    $XDG_RUNTIME_DIR/agentvoice && ... > typed/1.msg` (E2a review)."""
    for d in dirs:
        if d.parent not in (RUNTIME_DIR, DATA_DIR):
            continue
        if not re.search(r"(?<![\w.-])" + re.escape(d.name) + r"(?![\w.-])", form):
            continue
        if any(sp in form for sp in _spellings([d.parent])):
            return d.name
    return ""


#: The note of a command shell_reader could not read as a harmless one.
_UNCLEAR = "this command could use Agent Voice as you, or open its private files, and it cannot be " \
           "told that it does not"


def _names_private(form: str) -> str:
    """One of Agent Voice's own private places named in a command's text,
    `agentvoice/agents` or the key's file, wherever the path around it leads.
    No attempt is made to work that out: a link, a moved $HOME or `dd if=`
    each found a way past one, and there is little else such a path can be."""
    kids = {d.name for d in _orders_dirs() + _card_dirs() + _crew_dirs()
            if d.parent in (DATA_DIR, CONFIG_DIR, RUNTIME_DIR)} - {"app", "venv"} | {"chats"}
    m = re.search(r"agentvoice/+(?:\./+)*(?:" + "|".join(sorted(map(re.escape, kids)))
                  + r")(?![\w-])|(?<![\w-])" + re.escape(_tool_key().name) + r"(?![\w-])", form)
    return m.group(0) if m else ""


def _command_orders(cmd: str) -> str:
    """Why this shell command could change the agents' orders, or ""."""
    forms = _command_forms(cmd)
    if "\0" in cmd:
        return "this command could not be read"

    def hit(frags) -> str:
        for frag in frags:
            if any(frag in f for f in forms):
                return frag
        return ""
    frag = hit(_orders_spellings())
    if frag:
        return f"this command touches what the agents are told ({frag})"
    frag = hit(ORDERS_WORDS)
    if frag:
        return ("this command changes which application agents are approved, and "
                f"their links ({frag})")
    m = _runs_store_module(cmd)
    if m:
        return ("this command runs what keeps your choices for application agents "
                f"({m.group(0)[:80]})")
    for f in forms[1:]:
        m = _BAR_WRITE.search(f) or _ORDERS_VERBS.search(f)
        if m:
            return ("this command changes the settings, which application agents are "
                    f"approved, or their links ({m.group(0)[:80]})")
        if _INSTRUCTION_WORD.search(f) and any(sp in f for sp in _instruction_spellings()):
            return ("this command could write instructions an application agent's program "
                    "reads, where it starts")
        child = _names_child(f, _orders_dirs())
        if child:
            return f"this command touches what the agents are told ({child})"
    frag = hit(sorted(set(_spellings(_card_dirs())) | set(CARD_WORDS))) \
        or next((c for f in forms[1:] for c in [_names_child(f, _card_dirs())] if c), "")
    if frag:
        return f"this command could answer an approval card, or change what does ({frag})"
    frag = hit(sorted(set(_spellings(_crew_dirs())) | set(CREW_WORDS))) \
        or next((c for f in forms[1:] for c in [_names_child(f, _crew_dirs())] if c), "")
    if frag:
        return ("this command could pass work between agents as if you had, "
                f"stepping round the Crew map ({frag})")
    frag = hit(NOTE_WORDS) or next((m.group(0) for f in forms[1:]
                                    for m in [NOTES_CLI.search(f)] if m), "")
    if frag:
        return (f"this command reads or changes notes as you, past any lock and whoever may "
                f"read them ({frag[:80]})")
    frag = hit(SKILL_WORDS)
    if frag:
        return f"this command gives, moves or takes back a skill, which only you do ({frag})"
    for flat in forms[1:]:
        m = PERSON_VERBS.search(flat)
        if m:
            return ("this command gives, moves or takes back a skill, which only you do "
                    f"({m.group(0)})")
        m = FOLDER_WORDS.search(flat)
        if m:
            return ("this command changes an agent's folder as you "
                    f"({m.group(0)})")
    for f in forms:
        place = _names_private(f)
        if place:
            return (f"this command names a private place of Agent Voice's ({place}): its agents, "
                    "their notes and chats, its keys or its records. That always asks, whatever the command does")
    # Whatever is left: Agent Voice's program, modules or data, reached in a
    # way that cannot be read as a harmless one (shell_reader).
    folders = {f(str(d)) for d in (DATA_DIR, CONFIG_DIR, RUNTIME_DIR)
               for f in (os.path.normpath, os.path.realpath)}
    here = os.getcwd()
    guarded = {f(str(d)) for d in _orders_dirs() + [_tool_key()] + _card_dirs() + _crew_dirs()
               for f in (os.path.normpath, os.path.realpath)}
    why = shell_reader.unclear(cmd, tuple(folders), shell_reader.modules_in_reach(here),
                               here=(here,), guarded=tuple(guarded))
    if why:
        return f"{_UNCLEAR} ({why})"
    return ""


def orders_write(tool_name: str, tool_input) -> str:
    """Why this call could change the agents' orders, or "".

    Asked about at every level, Trusted and "allow all in this chat"
    included (the Rule of Two, Phase 13): a web page that steers a trusted
    agent should not be able to rewrite what the other agents are told --
    nor, since phase M7, answer an approval card or change what does.
    For a shell command (Bash, Monitor, any tool with a command field) this
    is a match on the command text and on its words as the shell reads
    them, and one that names Agent Voice and cannot be read as harmless is
    asked about (shell_reader). One that never holds the name gets past it.

    Since E2a also: the settings file where XDG puts it, the manifests
    folder, the fingerprint key, the typed folder, the approval verbs, and
    instruction files where an application agent's program reads them (G1
    item 26 part 3). A file tool whose target is not plain is a reason too.
    """
    if not isinstance(tool_input, dict):
        return "this call's input could not be read"
    if tool_name in PATH_SCOPED:
        target = _edit_target(tool_name, tool_input)
        if not target:
            return "the file this call writes is not plain"
        if any(f in tool_input for f in SHELL_FIELDS):
            return "this file tool's input also carries a command"
        try:
            ends = _ends(target)
            if any(_under(r, d) for r in ends for d in _orders_dirs() + [_tool_key()]):
                if any(_under(r, d) for r in ends for d in _audit_files()):
                    return f"this changes the audit log, the record of what agents did ({target})"
                return f"this changes what the agents are told ({target})"
            if _instruction_write(target):
                return ("this writes instructions an application agent's program reads, "
                        f"where it starts ({target})")
            if any(_under(r, d) for r in ends for d in _card_dirs()):
                return f"this changes what answers approval cards ({target})"
            if any(_under(r, d) for r in ends for d in _crew_dirs()):
                return f"this reaches what passes work between agents ({target})"
        except (OSError, ValueError, RuntimeError):
            return "this may change what the agents are told"
        return ""
    for cmd in _shell_commands(tool_name, tool_input) or ():
        why = _command_orders(cmd)
        if why:
            return why
    return ""


def _under(p: Path, base: Path) -> bool:
    """True when the resolved `p` is `base` or inside it, `base` resolved
    too, since the data folder may itself sit behind a link."""
    root = base.resolve()
    return p == root or root in p.parents


def _foreign(path: str) -> bool:
    """True when `path` is in another agent's folder (merged plan, Phase 9).

    An agent may read its own folder and the communal one, but not, past its
    notes tools, the communal notes only some agents read, nor the saved
    versions of its own notes; another agent's
    instructions, notes and skills are asked about below Trusted, the way a
    credential is. Its own folder is told apart by the id this hook was
    started with (argv[2]; the main agent's is "", its folder `main`).
    Anything directly in agents/ that is not its own -- the trash, another
    id, the folder itself -- counts as another's. Either reading of the path
    (_ends) counts. Unsure means foreign.
    """
    return any(_foreign_end(p) for p in _ends(path))


def _foreign_end(p: Path) -> bool:
    """_foreign, for one resolved reading of a path."""
    try:
        me = _named() or "main"
        # The Claude plugin folders hold copies of each agent's skills
        # (Phase 13), named "<id>-<hash>": another agent's copy is as
        # private as its folder (Phase 13 review).
        plugins = (DATA_DIR / "agent-plugins").resolve()
        if p == plugins:
            return True
        if plugins in p.parents:
            # Exactly "<its id>-<20 hex>": "sora" must not own "sora-x-…".
            owner, _, digest = p.relative_to(plugins).parts[0].rpartition("-")
            return not (owner == me and len(digest) == 20
                        and all(c in "0123456789abcdef" for c in digest))
        if _under(p, COMMUNAL_DIR / "shared-notes"):
            return True
        root = AGENTS_DIR.resolve()
        if p == root:
            return True
        if root not in p.parents:
            return False
        parts = p.relative_to(root).parts
        # Its own notes' saved versions are the person's to see (notes.
        # history): one may be from before it could read the note.
        return parts[0] != me or parts[1:3] == ("notes", ".history")
    except (OSError, ValueError, RuntimeError):
        return True


def _saved_chat(path: str) -> bool:
    """True when `path` is the saved-chats folder or inside it (master plan,
    M20). An agent finds saved chats through chats_search and chats_read,
    which the daemon holds to its `chatSearch` scope -- its own chats and
    the ones shared with it, by default. Read straight off the disk they
    would be every agent's, whatever that scope says, so below Trusted it is
    asked about, as another agent's folder is. Unsure means yes."""
    try:
        return any(_under(p, DATA_DIR / "chats") for p in _ends(path))
    except (OSError, ValueError, RuntimeError):
        return True


#: Where each agent program keeps its own record of conversations (FXA 1):
#: the same chats as the saved ones above, every agent's, kept by the CLI
#: itself, under each home Agent Voice knows for that program. By name
#: under the home; a name with a wildcard is matched against what the home
#: holds now. Claude Code: its transcripts (`projects/`, and `transcripts/`
#: from older versions), what was typed, pasted and attached (`uploads/`,
#: and `image-cache/` from older versions), its per-session files. Its todo
#: lists (`tasks/`, once `todos/`), plans and logs (`debug/`, and
#: `child-logs/` of remote control), and `.claude.json` (which some
#: versions keep each project's prompt history in; the default home's is
#: `~/.claude.json`, beside it, as tooldetect.roots has it) with its copies
#: in `backups/`. Its background sessions (`jobs/ID/`: `timeline.jsonl` and
#: `state.json` hold what was asked and answered; `daemon/`: the roster has
#: each one's request and the words that attach to it), what `/feedback`
#: packs or drafts, and `/insights`' reports (`usage-data/`). Checked
#: against 2.1.356 and code.claude.com/docs/en/claude-directory. Codex:
#: `sessions/`, the archive, the prompt history, the SQLite stores its
#: threads are in and its log (`log/codex-tui.log`). Gemini and Antigravity (`agy`): under
#: `.gemini`, the chats and checkpoints (`tmp/`, `history/`) and
#: Antigravity's folders. Copilot: its session state and history.
TRANSCRIPT_NAMES = {
    "claude": ("projects", "transcripts", "sessions", "history.jsonl", "paste-cache",
               "image-cache", "uploads", "file-history", "todos", "tasks", "plans", "debug",
               "child-logs", "jobs", "daemon", "backups", "feedback", "feedback-bundles",
               "usage-data", ".claude.json"),
    "codex": ("sessions", "archived_sessions", "history.jsonl", "session_index.jsonl*",
              "*.sqlite*", "sqlite", "log"),
    "gemini": ("tmp", "history", "antigravity", "antigravity-cli",
               "antigravity-unified-session"),
    "copilot": ("session-state", "history-session-state", "session-store.db*",
                "command-history-state.json", "logs"),
}
#: The most of an Omarchy account registry read; a larger one is not used.
_REGISTRY_MAX = 1 << 20


def _abs_env(name: str) -> list[Path]:
    value = os.environ.get(name)
    if isinstance(value, str) and value.startswith("/") and "\0" not in value:
        return [Path(value)]
    return []


def _account_homes(provider: str) -> list[Path]:
    """The homes Omarchy's account registry for `provider` names (its
    `accounts[].home`; "" is the primary account, the default home, which
    is listed anyway). None there adds nothing. One that is there and
    cannot be read whole and understood raises ValueError: it could name a
    home that would then go unjudged."""
    roots = [Path.home() / ".local" / "state"] + _abs_env("XDG_STATE_HOME")
    out: list[Path] = []
    for root in dict.fromkeys(roots):
        f = root / "omarchy" / "agents" / "accounts" / f"{provider}.json"
        try:
            fd = os.open(f, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK)
        except (FileNotFoundError, NotADirectoryError):
            continue
        except OSError as e:
            raise ValueError(f"the account registry {f} cannot be read") from e
        import stat as _stat
        with os.fdopen(fd, "rb") as fh:
            if not _stat.S_ISREG(os.fstat(fh.fileno()).st_mode):
                raise ValueError(f"the account registry {f} is not a plain file")
            data = fh.read(_REGISTRY_MAX + 1)
        if len(data) > _REGISTRY_MAX:
            raise ValueError(f"the account registry {f} is too large")
        registry = json.loads(data.decode("utf-8"))
        accounts = registry.get("accounts") if isinstance(registry, dict) else None
        if not isinstance(accounts, list):
            raise ValueError(f"the account registry {f} has no list of accounts")
        for account in accounts:
            home = account.get("home") if isinstance(account, dict) else None
            if not isinstance(home, str) or (home and not home.startswith("/")) \
                    or "\0" in home:
                raise ValueError(f"an account in {f} has no plain home")
            if home:
                out.append(Path(home))
    return out


def _cli_homes() -> dict[str, list[Path]]:
    """Each program's homes: the default, where the environment points it
    now (the daemon's, and an application agent's pinned account), and for
    Claude Code and Codex every account Omarchy's registry names. Raises
    ValueError when a registry cannot be used."""
    h = Path.home()
    return {
        "claude": [h / ".claude", *_abs_env("CLAUDE_CONFIG_DIR"),
                   *_abs_env("OMARCHY_AGENT_CLAUDE_HOME"), *_account_homes("claude")],
        "codex": [h / ".codex", *_abs_env("CODEX_HOME"), *_abs_env("OMARCHY_AGENT_CODEX_HOME"),
                  *_account_homes("codex")],
        "gemini": [h / ".gemini", *(p / ".gemini" for p in _abs_env("GEMINI_CLI_HOME"))],
        "copilot": [h / ".copilot", *_abs_env("COPILOT_HOME")],
    }


def _transcript_stores() -> list[Path]:
    """Every place in TRANSCRIPT_NAMES under every home of _cli_homes(), as
    written (normalised). Raises when a home or a registry cannot be read;
    the callers count that as "yes"."""
    out: list[Path] = [Path(os.path.normpath(Path.home() / ".claude.json"))]
    for program, homes in _cli_homes().items():
        for home in dict.fromkeys(Path(os.path.normpath(h)) for h in homes):
            listing = None
            for name in TRANSCRIPT_NAMES[program]:
                if not any(c in name for c in "*?["):
                    out.append(home / name)
                    continue
                if listing is None:
                    try:
                        listing = os.listdir(home)
                    except (FileNotFoundError, NotADirectoryError):
                        listing = []
                out += [home / n for n in listing if fnmatch.fnmatchcase(n, name)]
    return list(dict.fromkeys(out))


def _transcript(path: str, stores: list[Path] | None = None) -> bool:
    """True when `path`, resolved, is one of the agent programs' own records
    of conversations or inside one (_transcript_stores). Unsure means yes."""
    try:
        ends = _ends(path)
        return any(_under(p, d) for d in (_transcript_stores() if stores is None else stores)
                   for p in ends)
    except (OSError, ValueError, RuntimeError):
        return True


def _here(cwd) -> list[str]:
    """The folders a relative place is judged from: this process's, and the
    one the tool runs in when that is a plain absolute path."""
    out = [os.getcwd()]
    if isinstance(cwd, str) and cwd.startswith("/") and "\0" not in cwd:
        out.append(cwd)
    return list(dict.fromkeys(out))


def _transcript_search(tool_name: str, tool_input: dict, cwd=None) -> list[str]:
    """For a search: the first root it reads from (its folder, or a glob's
    fixed part) that is at, in or above one of the agent programs' own
    records of conversations, as a one-item list; [] when none is. A search
    that cannot be judged is ["?"]."""
    try:
        for folder in _here(cwd):
            for base in _search_roots(tool_name, tool_input, folder):
                for form in _forms(base):
                    if _holds_transcripts(form):
                        return [form]
        return []
    except (_Unjudged, OSError, ValueError, RuntimeError):
        return ["?"]


#: One piece of a Grep glob as Claude Code reads it when the glob holds
#: braces: an escaped character, a character class, a brace or a comma.
_GLOB_TOKEN = re.compile(r"\\.|\[[!^]?\]?[^\]]*\]|[{},]")
#: A glob piece's leading `./` (any number, any slashes), after an optional
#: `!`, followed by something that is not a slash.
_DOT_SLASH = re.compile(r"(!?)(?:\./+)+(?=[^/])")
#: White space as Claude Code (JavaScript) reads it, which is not Python's:
#: U+FEFF is in it, U+001C to U+001F and U+0085 are not.
_JS_SPACE = ("\t\n\v\f\r \u00a0\u1680\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007"
             "\u2008\u2009\u200a\u2028\u2029\u202f\u205f\u3000\ufeff")
_JS_SPACES = re.compile(f"[{_JS_SPACE}]+")


def _as_searched(tool_name: str, tool_input):
    """A Grep's or Glob's input with its `path` as Claude Code reads it: the
    white space at its ends taken off (recorded on 2.1.356,
    tests/fixtures/search/). The file tools' paths reach this hook already
    so; a search's do not, and `" ~/.ssh "` read as written is a folder that
    is not there."""
    if tool_name in ("Grep", "Glob") and isinstance(tool_input, dict) \
            and isinstance(tool_input.get("path"), str):
        return {**tool_input, "path": tool_input["path"].strip(_JS_SPACE)}
    return tool_input


def grep_globs(glob: str) -> list[str]:
    """The ripgrep `--glob`s Claude Code's Grep runs for its `glob` argument
    (2.1.x, read from the installed program): split on whitespace; a word
    holding both `{` and `}` split again on each comma outside braces
    (escapes and character classes skipped), any other word on every comma;
    empty pieces dropped; then each piece starting `./` or `!./` anchored at
    the search's folder as `/` or `!/` (its `Ohi`, for a folder searched
    from itself, which is how the listing below runs). Every other glob it
    adds only leaves files out (`!.git` and the like), so a listing without
    them can only hold more."""
    pieces: list[str] = []
    for word in _JS_SPACES.split(glob):
        if "{" in word and "}" in word:
            depth = start = 0
            for m in _GLOB_TOKEN.finditer(word):
                if m.group() == "{":
                    depth += 1
                elif m.group() == "}":
                    depth = max(0, depth - 1)
                elif m.group() == "," and depth == 0:
                    pieces.append(word[start:m.start()])
                    start = m.end()
            pieces.append(word[start:])
        else:
            pieces += [p for p in word.split(",") if p]
    out = []
    for piece in (p for p in pieces if p):
        m = _DOT_SLASH.match(piece)
        out.append(f"{m.group(1)}/{piece[m.end():]}" if m else piece)
    return out


def _key_search(tool_name: str, tool_input, cwd=None) -> str:
    """Why this content search could return the fingerprint key's bytes,
    "" when it is no content search or would not: judged as the private
    folders are (_folder_search). One that cannot be judged is a why."""
    if tool_name not in CONTENT_SEARCH or not isinstance(tool_input, dict):
        return ""
    try:
        key = _tool_key()
        return f"this search would read the approvals' key ({key})" \
            if _folder_search(tool_name, tool_input, cwd, key) else ""
    except _Unjudged as e:
        return f"where this search reads cannot be checked ({e}), and it could read the approvals' key"
    except (OSError, ValueError, RuntimeError):
        return "where this search reads cannot be checked, and it could read the approvals' key"


def _holds_transcripts(path: str) -> bool:
    """True when the folder `path` (a search's root), resolved, is one of
    those records, inside one, or above one: a search there would read
    them. Unsure means yes."""
    try:
        r = _resolved(path)
        for d in _transcript_stores():
            dr = d.resolve()
            if r == dr or r in dr.parents or dr in r.parents:
                return True
        return False
    except (OSError, ValueError, RuntimeError):
        return True


# --- the agents' trash (G1, the person's follow-up of 2026-12-21) ----------------
#
# A revoked or removed application agent's notes folder is moved into the
# agents' trash (runtime.trash_app_folder), as a removed voice agent's
# folder is (agentfs.trash). "So agents don't even ask for it": every agent,
# voice or application, at every level, is refused outright, with no card,
# any read, write, listing or search of it -- by a tool that names a place
# in it, a search from a folder above it that would reach a file in it
# (judged by ripgrep's listing of the trash as the search runs, the way the
# fingerprint key is), and a shell command that names it. Only the person
# puts a folder back, by hand.

#: How a refusal names it.
TRASH_SAID = "the agents' trash"
#: Command text that lists or names it without spelling its folder: the
#: voice agents' trash list, and the folder from Agent Voice's data folder on.
TRASH_WORDS = ("agentvoice agents trash-list", "agentfs.py trash-list", "agentvoice/agents/.trash")
#: `.trash` as a word of its own, for a command that also names the agents'
#: or the data folder (`cd ~/.local/share/agentvoice/agents && cat .trash/x`).
_TRASH_WORD = re.compile(r"(?<![\w.-])\.trash(?![\w-])")
#: A `.trash` path segment inside a shell word: what comes before it is the
#: folder it is in, as written.
_TRASH_SEGMENT = re.compile(r"(?:^|/)\.trash(?=/|$)")
#: What ends a shell word for the trash check (whitespace is split first).
_SHELL_BREAKS = re.compile(r"[;&|()<>`=,]+")
#: `cd DIR` / `pushd DIR`: a folder later words are relative to.
_CD = re.compile(r"(?:^|[;&|(\s])(?:cd|pushd)\s+([^\s;&|()<>]+)")
#: A `$VAR` or `${VAR}` (the command forms read `${VAR...}` as `$VAR`).
_SHELL_VAR = re.compile(r"\$(\w+)")
#: The sweep's lock file (runtime._sweep_lock_path, which a test holds
#: equal): no agent opens it, so none can hold it and stop the sweep.
SWEEP_LOCK_NAME = "app-sweep.lock"


def _trash() -> Path:
    """The agents' trash: runtime.app_trash_dir(), which a test holds equal."""
    return AGENTS_DIR / ".trash"


def _sweep_lock() -> Path:
    return RUNTIME_DIR / SWEEP_LOCK_NAME


def _in_trash(form: str) -> bool:
    """True when `form` (absolute, or relative to this process's folder), as
    written with `.` and `..` taken out or resolved, is the trash or inside
    it. Unsure is yes."""
    try:
        t = _trash()
        written = Path(os.path.normpath(os.path.join(os.getcwd(), form)))
        tw = Path(os.path.normpath(t))
        if written == tw or tw in written.parents:
            return True
        return _under(_resolved(form), t)
    except (OSError, ValueError, RuntimeError):
        return True


def _is_sweep_lock(form: str) -> bool:
    """True when `form`, as written or resolved, is the sweep's lock file."""
    try:
        lock = _sweep_lock()
        written = Path(os.path.normpath(os.path.join(os.getcwd(), form)))
        if written == Path(os.path.normpath(lock)):
            return True
        return _resolved(form) == lock.resolve()
    except (OSError, ValueError, RuntimeError):
        return True


#: How long the checks of the trash and the private folders may take in all,
#: for one call: past it the call is refused. Well inside the time Claude Code
#: gives a hook, so the answer is always this file's own.
PLACES_BUDGET_S = 10.0
#: And how long after the hook began they must be done once a card has been
#: waited for.
PLACES_LATEST_S = 57.0
_places_until: float | None = None


def _start_clock(after_card: bool = False) -> None:
    """The time for this call's checks of places starts now: decide(), and
    again once a card is answered."""
    global _places_until
    _places_until = time.monotonic() + PLACES_BUDGET_S
    if after_card and _HOOK_STARTED is not None:
        _places_until = min(_places_until, _HOOK_STARTED + PLACES_LATEST_S)


def _in_time() -> None:
    """Raises _Unjudged when it is up."""
    if _places_until is not None and time.monotonic() > _places_until:
        raise _Unjudged("it takes too long to check")


def _search_starts(tool_name: str, tool_input: dict, cwd) -> tuple[dict, str | None]:
    """(where this search starts and what it takes from there, its type), as
    glob_reach has them: judged by the real folders it could start in, and by
    its pattern only from one that holds something private. Raises _Unjudged
    for a pattern that is not one of the few forms read there."""
    import glob_reach
    glob, kind = tool_input.get("glob"), tool_input.get("type")
    if (glob is not None and not isinstance(glob, str)) or \
            (kind is not None and not isinstance(kind, str)):
        raise _Unjudged("its glob or type is not text")
    out: dict[str, list] = {}
    try:
        for folder in _here(cwd):
            root = _search_roots(tool_name, tool_input, folder)[0]
            if tool_name == "Glob":
                begun = glob_reach.glob_starts(root, _tilde(tool_input.get("pattern") or ""),
                                               _in_time)
            else:
                begun = glob_reach.grep_starts(root, grep_globs(glob) if glob else [])
                if glob and _ELSEWHERE.search(glob):
                    # A glob that names a place of its own. ripgrep only looks for
                    # it in the folder searched (`/*.py` is `*.py` at its top); a
                    # reader that went there instead would find these.
                    for piece in grep_globs(glob):
                        if piece.startswith("!"):
                            continue
                        for at, rests in glob_reach.glob_starts(
                                root, _tilde(piece), _in_time).items():
                            if at != "/":
                                begun.setdefault(at, []).extend(rests)
            for at, rests in begun.items():
                out.setdefault(at, []).extend(rests)
    except glob_reach.Unread as e:
        raise _Unjudged(str(e)) from None
    # A file a glob asks for comes back whatever the type (ripgrep's order).
    asked = tool_name == "Glob" or any(not g.startswith("!") for g in grep_globs(glob or ""))
    return out, None if asked else kind or None


#: A Grep glob with a piece that starts at `/` or `~`, or climbs.
_ELSEWHERE = re.compile(r"(?:^|[\s,{])[/~]|\.\.")


def _folder_search(tool_name: str, tool_input: dict, cwd, place: Path) -> str:
    """For Glob and Grep: the folder from which this search could return a file
    of `place`, "" when it could not. Raises _Unjudged."""
    import glob_reach
    begun, kind = _search_starts(tool_name, tool_input, cwd)
    try:
        return glob_reach.reached(begun, kind, str(place), _in_time)
    except glob_reach.Unread as e:
        raise _Unjudged(str(e)) from None


#: The most places one word may stand for, over every folder it is joined
#: to; past it the command is not judged, and so refused (G1 round 2).
_EXPAND_MOST = 64


def _shell_expand(word: str, bases=()) -> list[str]:
    """The places `word` names: a leading `~`/`~/` and every `$HOME` and
    XDG variable taken as the folder it names (a `$VAR` this cannot read,
    or `~name`, raises _Unjudged); a relative word joined to each of
    `bases` first, so a wildcard in it is matched where the shell would
    match it, never in this process's own folder (G1 round 2); a wildcard
    gives what it matches, or the word as written when nothing does. More
    than _EXPAND_MOST places raises _Unjudged, never a shorter list."""
    if word == "~" or word.startswith("~/"):
        word = str(Path.home()) + word[1:]
    elif word.startswith("~"):
        raise _Unjudged("a word names ~ and a name before .trash")
    known = {"HOME": str(Path.home())}
    for var, base in _xdg_bases():
        known.setdefault(var, base)

    def sub(m):
        if m.group(1) not in known:
            raise _Unjudged(f"a word names ${m.group(1)} before .trash")
        return known[m.group(1)]
    word = _SHELL_VAR.sub(sub, word)
    wild = bool(_GLOB_CHARS.search(word))
    import glob as globmod
    if word.startswith("/") or not bases:
        places = [(word, word)]
    else:
        # The folder joined is literal: a wildcard character in its name
        # is escaped, so only the word's own wildcards match.
        places = [(os.path.join(b, word), os.path.join(globmod.escape(b), word))
                  for b in bases]
    got: list[str] = []
    for plain, pattern in places:
        hits = []
        if wild:
            for hit in globmod.iglob(pattern):
                hits.append(hit)
                if len(got) + len(hits) > _EXPAND_MOST:
                    raise _Unjudged("a word before .trash matches too many folders")
        got += hits or [plain]
        if len(got) > _EXPAND_MOST:
            raise _Unjudged("a word before .trash names too many folders")
    return got


def _norm_slashes(text: str) -> str:
    """`//` as `/` and `/./` as `/`, which the shell and the kernel read
    the same."""
    text = re.sub(r"/{2,}", "/", text)
    while "/./" in text:
        text = text.replace("/./", "/")
    return text


def _trash_command(cmd: str, cwd=None) -> str:
    """The words in this shell command that name the trash, or "": any
    spelling of its folder (with `//` and `/./` tidied), the trash-list
    verbs, `.trash` beside a spelling of the agents' or the data folder,
    and every word with a `.trash` segment whose folder -- `~`, `$HOME`
    and the XDG variables expanded, joined to the folder the command runs
    in and to each `cd` target -- is the agents' folders (G1 round 1). A
    word it cannot read (`$OTHER/.trash`, `~name/.trash`) raises
    _Unjudged."""
    if "\0" in cmd:
        return ""
    forms = [_norm_slashes(f) for f in _command_forms(cmd)]
    for frag in _spellings([_trash()]) + list(TRASH_WORDS):
        if any(frag in f for f in forms):
            return frag
    for f in forms:
        if SWEEP_LOCK_NAME in f:
            return SWEEP_LOCK_NAME
    near = _spellings([AGENTS_DIR, DATA_DIR])
    for f in forms[1:]:
        m = _TRASH_WORD.search(f)
        if m and any(sp in f for sp in near):
            return m.group(0)
    bare = forms[2]                         # the whole line, `cd`s and all
    words = []
    for chunk in bare.split():
        for word in _SHELL_BREAKS.split(chunk):
            m = _TRASH_SEGMENT.search(word)
            if m:
                words.append((word, word[:m.start()]))
    if not words:
        return ""
    bases = list(_here(cwd))
    for m in _CD.finditer(bare):
        grown = [os.path.normpath(t) for t in _shell_expand(m.group(1), bases)]
        bases = list(dict.fromkeys(bases + grown))
        if len(bases) > _EXPAND_MOST:
            # G1 round 2: never a shorter list -- a dropped folder could be
            # the one the command reaches the trash from.
            raise _Unjudged("its `cd`s name too many folders to judge")
    for word, folder in words:
        for got in (_shell_expand(folder, bases) if folder else bases):
            if any(_in_trash(at) for at in _forms(os.path.join(got, ".trash"))):
                return word[:120]
    return ""


def trash_check(tool_name, tool_input, cwd=None) -> tuple[str, bool]:
    """(why this call reaches the agents' trash or the sweep's lock, "" when
    it does not; whether that is only because it cannot be judged). For
    every agent at every level. A call whose places or search cannot be
    judged is refused (G1 round 1: an input that does not spell `.trash`
    can still reach it) -- decide() lets the app gate's own denials, which
    say more, go first for that one -- and so is anything else that
    breaks."""
    if not isinstance(tool_input, dict) or not isinstance(tool_name, str):
        return "", False                    # refused later as unreadable
    try:
        try:
            for cmd in _shell_commands(tool_name, tool_input) or ():
                frag = _trash_command(cmd, cwd)
                if frag == SWEEP_LOCK_NAME:
                    return f"this command names Agent Voice's sweep lock ({frag})", False
                if frag:
                    return f"this command names {TRASH_SAID} ({frag[:120]})", False
            folders = _here(cwd)
            for path in _places(tool_name, tool_input):
                for folder in folders:
                    at = path if os.path.isabs(path) else os.path.join(folder, path)
                    for form in _forms(at):
                        _in_time()
                        if _in_trash(form):
                            return f"this reaches {TRASH_SAID} ({path[:200]})", False
                        if _second_name(form, [_trash()]):
                            return (f"this is another name for a file in {TRASH_SAID} "
                                    f"({path[:200]})"), False
                        if _is_sweep_lock(form):
                            return f"this reaches Agent Voice's sweep lock ({path[:200]})", False
            if tool_name in SEARCHES:
                where = _folder_search(tool_name, tool_input, cwd, _trash())
                if where:
                    return (f"this search would reach {TRASH_SAID} "
                            f"({_trash()}) from {where[:200]}; search a narrower folder "
                            "that does not hold it, or give a glob or type its files do not "
                            "match"), False
                if _linked_search(tool_name, tool_input, cwd, [_trash()]):
                    return ("this search would reach another name for a file in "
                            f"{TRASH_SAID}"), False
        except _Unjudged as e:
            return f"{e}, so whether it reaches {TRASH_SAID} cannot be told", True
        return "", False
    except Exception as e:  # noqa: BLE001 -- a check that cannot judge refuses
        return (f"whether this reaches {TRASH_SAID} could not be checked "
                f"({type(e).__name__})"), True


def trash_refusal(tool_name, tool_input, cwd=None) -> str:
    """Why this call reaches the agents' trash, "" when it does not
    (trash_check without telling the two kinds apart)."""
    return trash_check(tool_name, tool_input, cwd)[0]


# --- what the person chose, and the file index -----------------------------------------
#
# DATA/app-agents holds what the person chose for each application agent, its
# rules among them, and what it did (DATA/app-activity, for one on
# Antigravity); DATA/app-index a second copy of the names
# and words of the person's files (the app agents v2 contract, section 6). An
# agent that could write the first could empty its own list. Judged straight
# after the trash and read the way the trash check reads a call, so before
# every allow, grant and level, whoever asked and whether or not there are
# excluded paths:
#
#   an application agent    refused, either folder, any way
#   a voice agent           reading app-index refused; anything else a card,
#                           at every level
#
# A file tool's write to app-index by a voice agent is a card, as a write to
# either folder is. A shell command that names app-index is refused: whether
# it only writes there cannot be told from its words.

STORE_SAID = {"app-agents": "what you chose for your application agents",
              "app-activity": "what your application agents did",
              "app-index": "the index of your files",
              "prompts": "what your agents are told, with what you chose for them",
              "confirmed": "Agent Voice's record of what you confirmed"}
#: The modules behind the settings page, named by any agent.
_STORE_MODULES = re.compile(r"(?<![\w-])(?:" + _STORE_NAMES + r")(?![\w-])")
_PYTHON_WORD = re.compile(r"(?:\S*/)?(?:i|b)?(?:python|pypy)[\d.]*")
_PAGE_VERBS = re.compile(r"cards\.py (?:change|confirm)(?![\w-])|(?:\bagentvoice|\bruntime(?:\.py)?) app (?:"
                         r"(?:change|confirm|held)(?![\w-])|list (?:\S+ )*?--page(?![\w-]))|" + _HOLD)
_STORE_SEGMENT = re.compile(r"(?:^|/)(app-agents|app-activity|app-index|prompts|confirmed)(?=/|$)")


def _stores() -> list[Path]:
    """The most guarded first: a call that reaches two is judged by that one. The two folders, and the one the programs' own prompts are handed over
    in (adapters/base.prompt_file): an application agent's ends with what the
    person chose for it. And the record of what the person confirmed, and what
    an agent on Antigravity searched for and ran (focused._file): the person's
    own chat's and every asker's together."""
    return [_paths.APP_INDEX_DIR, _paths.APP_AGENTS_DIR, DATA_DIR / "app-activity",
            DATA_DIR / "confirmed", RUNTIME_DIR / "prompts"]


def _second_name(form: str, folders=None) -> list[str]:
    """Which of `folders` (the stores) hold the file `form` under another name too: a hard link has no path that leads back. Only a file with more
    than one name is looked for."""
    try:
        st = os.stat(form)
    except OSError:
        return []
    return _is_second(st, [(d.name, _linked(d)) for d in folders or _stores()]) \
        if st.st_nlink > 1 else []


def _is_second(st, linked) -> list[str]:
    """Which stores of `linked` (name, what _linked gave) the file with this
    stat is another name for. A store not wholly seen counts as holding it."""
    if st.st_nlink < 2 or not stat.S_ISREG(st.st_mode):
        return []
    return [name for name, held in linked if held is None or (st.st_dev, st.st_ino) in held]


def _linked(folder: Path) -> set[tuple[int, int]] | None:
    """The files under `folder` that have a second name somewhere; None when
    not all of it could be looked at (an error, more than 20,000 entries)."""
    out, seen, todo = set(), 0, [str(folder)]
    while todo:
        try:
            it = os.scandir(todo.pop())
        except FileNotFoundError:
            continue                        # no such folder
        except OSError:
            return None
        try:
            with it as entries:
                for e in entries:
                    seen += 1
                    if seen > SEARCH_FILE_CAP:
                        return None
                    try:
                        if e.is_dir(follow_symlinks=False):
                            todo.append(e.path)
                            continue
                        st = e.stat(follow_symlinks=False)
                    except FileNotFoundError:
                        continue            # gone since: only this one
                    if stat.S_ISREG(st.st_mode) and st.st_nlink > 1:
                        out.add((st.st_dev, st.st_ino))
        except OSError:
            return None
    return out


def _linked_search(tool_name: str, tool_input: dict, cwd, folders=None) -> set[str]:
    """Which of `folders` (the stores) hold a file of which this search would reach under another name.
    Its own files are looked at only when some private file has a
    second name, or they could not all be seen. Raises _Unjudged when what it
    would reach cannot be listed."""
    linked = [(name, held) for name, held in ((d.name, _linked(d)) for d in folders or _stores())
              if held is None or held]
    if not linked:
        return set()
    out: set[str] = set()
    import glob_reach
    begun, kind = _search_starts(tool_name, tool_input, cwd)
    try:
        for f in glob_reach.returned(begun, kind, _in_time):
            try:
                out.update(_is_second(os.stat(f, follow_symlinks=False), linked))
            except FileNotFoundError:
                continue
            except OSError:
                raise _Unjudged("a file it would search cannot be looked at") from None
    except glob_reach.Unread as e:
        raise _Unjudged(str(e)) from None
    return out


def _in_folder(form: str, folder: Path) -> bool:
    """_in_trash for any folder. Unsure is yes."""
    try:
        written = Path(os.path.normpath(os.path.join(os.getcwd(), form)))
        tidy = Path(os.path.normpath(folder))
        return written == tidy or tidy in written.parents \
            or any(_under(_resolved(f), folder) for f in _forms(form))
    except (OSError, ValueError, RuntimeError):
        return True


def _store_command(cmd: str, cwd=None) -> str:
    """The name of the private store this shell command names, or "". A
    reading of its words, as every check of a command here is."""
    if "\0" in cmd:
        return ""
    found = _store_words(cmd, cwd)
    return next((d.name for d in _stores() if d.name in found), "")


def _store_words(cmd: str, cwd) -> set[str]:
    """Every store a command names."""
    out = set()
    forms = [_norm_slashes(f) for f in _command_forms(cmd)]
    for d in _stores():
        spelled = _spellings([d])
        if any(sp in f for f in forms for sp in spelled) or any(_names_child(f, [d])
                                                                for f in forms):
            out.add(d.name)
    bare = forms[2]
    words = [(m.group(1), word[:m.start()]) for chunk in bare.split()
             for word in _SHELL_BREAKS.split(chunk) for m in _STORE_SEGMENT.finditer(word)]
    for name, folder in words:
        try:
            bases = list(_here(cwd))
            for m in _CD.finditer(bare):
                grown = []
                for t in _shell_expand(m.group(1), bases):
                    # As a shell follows it (the link first), and tidied.
                    grown += [t, os.path.normpath(t)] if ".." in t.split("/") \
                        else [os.path.normpath(t)]
                bases = list(dict.fromkeys(bases + grown))
                if len(bases) > _EXPAND_MOST:
                    raise _Unjudged("its `cd`s name too many folders to judge")
            places = _shell_expand(folder, bases) if folder else bases
        except _Unjudged:
            # A folder of that name, somewhere this cannot tell: taken for the
            # store, but for two words any project uses.
            if name not in ("prompts", "confirmed"):
                out.add(name)
            continue
        if any(d.name == name and _in_folder(os.path.join(got, name), d)
               for d in _stores() for got in places):
            out.add(name)
    return out


def private_store_check(tool_name, tool_input, cwd=None) -> tuple[str, str]:
    """(which store this call reaches, why), ("", "") when neither. The store
    is "?" when that cannot be told, which is a refusal for every agent."""
    if not isinstance(tool_input, dict) or not isinstance(tool_name, str):
        return "", ""                       # refused later as unreadable
    try:
        found: dict[str, str] = {}
        for cmd in _shell_commands(tool_name, tool_input) or ():
            name = _store_command(cmd, cwd)
            if name:
                found.setdefault(name, f"this command names {STORE_SAID[name]}")
        folders = _here(cwd)
        for path in _places(tool_name, tool_input):
            for folder in folders:
                at = path if os.path.isabs(path) else os.path.join(folder, path)
                for form in _forms(at):
                    _in_time()
                    for d in _stores():
                        if _in_folder(form, d):
                            found.setdefault(d.name, f"this reaches {STORE_SAID[d.name]} "
                                                     f"({path[:200]})")
                    for other in _second_name(form):
                        found.setdefault(other, f"this is another name for a file in "
                                                f"{STORE_SAID[other]} ({path[:200]})")
        if tool_name in SEARCHES:
            for name in _linked_search(tool_name, tool_input, cwd):
                found.setdefault(name, "this search would reach another name for a file in "
                                       + STORE_SAID[name])
            for d in _stores():
                where = _folder_search(tool_name, tool_input, cwd, d)
                if where:
                    found.setdefault(d.name, f"this search would reach {STORE_SAID[d.name]} from "
                                             f"{where[:200]}; search a narrower folder, or give a "
                                             "glob or type its files do not match")
        return next(((d.name, found[d.name]) for d in _stores() if d.name in found), ("", ""))
    except _Unjudged as e:
        return "?", f"{e}, so whether it reaches Agent Voice's private files cannot be told"
    except Exception as e:  # noqa: BLE001 -- a check that cannot judge refuses
        return "?", (f"whether this reaches Agent Voice's private files could not be checked "
                     f"({type(e).__name__})")


def _page_only(tool_name, tool_input) -> str:
    """For an application agent: the settings page's own command, or one of
    the modules behind it, named in a shell command. "" for anything else."""
    for cmd in _shell_commands(tool_name, tool_input) or ():
        m = next(filter(None, map(_PAGE_VERBS.search, _command_forms(cmd))), None) \
            or _runs_store_module(cmd)
        if m:
            return f"this command names what only you run ({m.group(0)[:60]})"
    return ""


#: Commands that run the one after them, and their options that take a word of
#: their own, for finding which program a line runs.
_CARRIERS = {"env": "uCS", "sudo": "ugUhpCDRT", "doas": "uC", "nohup": "", "nice": "n",
             "ionice": "cnpu", "time": "fo", "timeout": "sk", "stdbuf": "ioe", "setsid": "",
             "exec": "a", "command": "", "builtin": "", "uv": "", "uvx": "", "chronic": ""}
_DURATION = re.compile(r"\d+(?:\.\d+)?[smhd]?")
#: Code that reads one of the modules in, and a file that is one.
_STORE_IMPORT = re.compile(r"(?:\bfrom|\bimport\w*|\brun_(?:module|path))\W[^\n;]*?(?<![\w-])(?:"
                           + _STORE_NAMES + r")(?![\w-])")
_STORE_FILE = re.compile(r"(?:.*/)?(?:" + _STORE_NAMES + r")\.py")


def _carried(words: list[str]) -> list[str]:
    """`words` from the program they run on, the commands that only carry it
    taken off with their own options."""
    while words and shell_reader._base(words[0]) in _CARRIERS:
        carrier = shell_reader._base(words[0])
        takes, i = _CARRIERS[carrier], 1
        while i < len(words):
            w = words[i]
            if w == "--":
                i += 1
                break
            if w.startswith("-") and w != "-":
                if carrier == "command" and set(w) & {"v", "V"}:
                    return []               # says where it is, and runs nothing
                i += 2 if len(w) == 2 and w[1] in takes else 1
            elif re.match(r"\w+=", w) or carrier == "uv" and w == "run":
                i += 1
            else:
                break
        if carrier == "timeout" and i < len(words) and _DURATION.fullmatch(words[i]):
            i += 1
        words = words[i:]
    return words


def _fed(c) -> tuple[list[str], list[str]]:
    """(texts, words) a command reads on its input, as far as the line says:
    its here-documents and the files it is redirected from, and the same of
    everything piped into it with the words that was given."""
    texts, words, seen = list(c.texts), list(c.inputs), 0
    while c.before is not None and seen < 64:
        c, seen = c.before, seen + 1
        texts += c.texts
        words += c.inputs + _carried(c.words)[1:]
    return texts, words


def _reads_store(texts, words) -> "re.Match | None":
    return next(filter(None, map(_STORE_IMPORT.search, [*texts, *words])), None) \
        or next(filter(None, map(_STORE_FILE.fullmatch, words)), None)


def _runs_store_module(cmd: str, depth: int = 0):
    """The module behind the settings page that Python is run with in this
    command, or None: the module after `-m`, the script, an import in the code
    after `-c` or in what it reads as its program. A file handed to another
    tool, a file it writes, and a name read, printed or searched for are words.
    A reading of the line, like every check of a command here: one built to
    hide what it runs gets past it."""
    try:
        commands = [c for c in shell_reader.read(cmd) if c.words]
    except (shell_reader.Unread, RecursionError):
        return _STORE_MODULES.search(cmd)       # not read: any mention
    for c in commands:
        words = _carried(c.words)
        if not words:
            continue
        base, rest, m = shell_reader._base(words[0]), words[1:], None
        if _PYTHON_WORD.fullmatch(words[0]):
            m = _python_store_module(rest, c)
        elif base == "eval" or base in shell_reader.SHELLS:
            texts = [" ".join(rest[1:] if rest[:1] == ["--"] else rest)] if base == "eval" \
                else _shell_text(rest, c)
            m = next(filter(None, (_runs_store_module(x, depth + 1) for x in texts if x)), None) \
                if depth < 4 else None
        elif words[0].endswith(".py"):
            m = _STORE_FILE.fullmatch(words[0])
        if m:
            return m
    return None


def _shell_text(args: list[str], c) -> list[str]:
    """The commands a shell started with `args` runs, as far as they are in the
    line: the word after its options when one of them is `-c`, and otherwise
    what it reads on its input when it is given no script."""
    i, text, fed = 0, False, False
    while i < len(args) and args[i][:1] in ("-", "+") and args[i] not in ("-", "--"):
        w = args[i]
        text, fed = text or not w.startswith("--") and "c" in w, fed or w == "-s"
        i += 2 if w[-1:] in "oO" and not w.startswith("--") else 1
    i += i < len(args) and args[i] in ("-", "--")
    if text:
        return args[i:i + 1]
    if i < len(args) and not fed:
        return []
    texts, words = _fed(c)
    return [*texts, *words]


def _python_store_module(args: list[str], c):
    """The module of the settings page `python ARGS` runs or imports, or None.
    `c`: the command, for what it reads when it is given no program."""
    i = 0
    while i < len(args):
        w = args[i]
        # An option with a value of its own first, joined to it or not: the
        # letters of `-Xfaulthandler` are not options.
        m = re.fullmatch(r"-[bBdEiIOPqsSuvx]*([XW])(.*)", w, re.S)
        if m or w == "--check-hash-based-pycs":
            i += 1 if m and m.group(2) else 2
            continue
        m = re.fullmatch(r"-[bBdEiIOPqsSuvx]*([cm])(.*)", w, re.S)
        if m:
            what = m.group(2) or (args[i + 1] if i + 1 < len(args) else "")
            return _STORE_IMPORT.search(what) if m.group(1) == "c" else _STORE_MODULES.search(what)
        if re.fullmatch(r"-[A-Za-z]*[Vh?][A-Za-z]*|--version|--help(?:-\w+)?", w):
            return None
        if w == "-":
            break
        if not w.startswith("-"):
            return _STORE_FILE.fullmatch(w)
        i += 1
    return _reads_store(*_fed(c))


def _store_denial(why: str) -> tuple[str, str]:
    return "deny", (f"{why}. No agent opens or changes that: only you do, on the Application "
                    "Agents page. Nothing was run.")


def _trash_denial(why: str) -> tuple[str, str]:
    return "deny", (f"{why}. No agent reads, writes, lists or searches the agents' trash, at "
                    "any level; only you put a folder back from it, by hand. Nothing was run.")


# --- application agents: the caller and lower-wins (E2a, G1 items 9, 10, 15) ----
#
# An application agent's hook is started with two more words than a voice
# agent's: `permission_hook.py PROGRAM ID CALLER FINGERPRINT`. CALLER is who
# asked for this process -- the person (PERSON_CALLER) or an agent id -- and
# FINGERPRINT the approval it was launched under. The crew and desktop
# servers take the same words in the same places, and call decide() in this
# process, so every question they put carries them too.
#
# The gate below runs first, before anything in decide() can return: every
# free path (NO_EFFECT, a plain read, the notes and desktop reads, the chat
# tools) and every refusal that returns at once are after it. A process
# launched as an application agent is denied every tool, never read as Ask,
# while its caller is absent, empty, malformed or names nobody, while it is
# not approved now, or while its files are not the ones it was launched
# under.

#: The caller word for the person (G1 item 9; runtime.PERSON_CALLER, which a
#: test holds equal). `=` is not a letter an agent id has, so no agent id can
#: spell it, and an agent whose id is `person` is never taken for the person.
PERSON_CALLER = "=person"
#: The levels, lowest first: lower-wins takes the earlier of two.
LEVELS = ("ask", "edits", "trusted")
#: An agent id (runtime._AGENT_ID) and a fingerprint (32 hex: appagents).
_ID_WORD = re.compile(r"[a-z0-9][a-z0-9-]{0,47}")
_FP_WORD = re.compile(r"[0-9a-f]{32}")
#: Read as "no argument given", so a caller that left out the gate argument
#: gets one read fresh rather than none.
_FRESH = object()


class AppGate:
    """What the gate found for a process launched as an application agent.

    `refusal` is why every tool is denied ("" when the gate passed). When it
    passed: `spec` is the agent as Config.agent_by_id gave it for this call,
    `caller` the caller word, `level` the effective level (the lower of the
    agent's and the caller's, unless the caller is the person) and `root`
    the folder "edits" may write in (None with a caller: no project folder
    widens "edits" for another agent)."""
    __slots__ = ("refusal", "spec", "caller", "level", "root", "cfg")

    def __init__(self, refusal: str = "", spec: dict | None = None, caller: str = "",
                 level: str = "ask", root: Path | None = None, cfg=None) -> None:
        self.refusal = refusal
        self.spec = spec
        self.caller = caller
        self.level = level
        self.root = root
        self.cfg = cfg

    @property
    def for_person(self) -> bool:
        return not self.refusal and self.caller == PERSON_CALLER


def _closed(why: str) -> AppGate:
    return AppGate(refusal=f"this application agent may not use any tool now: {why}. "
                           "Nothing was run.")


def _caller_word() -> str:
    """sys.argv[3], the caller word, or "" when the process has none."""
    return sys.argv[3] if len(sys.argv) > 3 else ""


def _caller_level(cfg, caller: str) -> str | None:
    """The level of a caller that exists (the gate checked it), for
    lower-wins. The main agent's is kept per program (Config.level_for its
    program, as agentfs resolves it); a voice agent's is its own. One that
    has no level that applies -- the main agent on an endpoint, a level its
    program does not offer -- reads as "ask", the floor.

    None when the caller cannot be read after all: the lookup finds nobody,
    finds an application agent, or raises (E2a review). caller_refusal()
    passed a moment before, so this is settings changing underneath or a
    fault, and the gate closes on it rather than reading it as Ask, which
    would leave the free tools running."""
    try:
        import agentfs
        import appagents
        import callerword
        who = callerword.parse(caller)
        if who is None:
            return None
        if who[1]:
            # An application agent asking for someone: the lower of its own and
            # that of whoever is behind it (the person adds no limit).
            spec = cfg.agent_by_id(who[0])
            if not isinstance(spec, dict) or spec.get("kind") != "app" \
                    or spec.get("level") not in LEVELS:
                return None
            if who[1] == PERSON_CALLER:
                return spec["level"]
            behind = _caller_level(cfg, who[1])
            return None if behind is None else _lower(spec["level"], behind)
        if caller == "main":
            program = agentfs.program_of("main", cfg)
            level = cfg.level_for(program) if program and program != "endpoint" else "ask"
        else:
            spec = cfg.agent_by_id(caller)
            if not isinstance(spec, dict) or spec.get("kind") == "app":
                return None
            program, level = spec.get("agent") or "", spec.get("level")
        levels = getattr(appagents.adapter_for(program), "levels", ())
        if level in LEVELS and isinstance(levels, tuple) and level in levels:
            return level
        return "ask"
    except Exception:  # noqa: BLE001 -- see the docstring
        return None


def _lower(a: str, b: str) -> str:
    """The lower of two levels; anything that is not a level is "ask"."""
    if a not in LEVELS or b not in LEVELS:
        return "ask"
    return LEVELS[min(LEVELS.index(a), LEVELS.index(b))]


def _app_gate() -> AppGate | None:
    """None when this process is not launched as an application agent;
    otherwise what the gate found, which denies every tool unless its
    `refusal` is "". Read fresh on every call, never kept: a long-lived
    server asks again for each tool. Never raises.

    Launched as an application agent (G1 item 9): sys.argv has a fourth
    word, or sys.argv[2] names an id an application agent claims (an
    approval entry or a manifest folder: a name lookup, nothing hashed),
    so a process guarded under such an id with no caller word -- a voice
    agent started before the id was claimed twice (item 27), or a launch
    that lost its caller -- is denied too, rather than dropped to Ask with
    its reads free."""
    try:
        return _app_gate_unguarded()
    except Exception as e:  # noqa: BLE001 -- a gate that breaks closes
        return _closed(f"the check of who is asking failed ({type(e).__name__})")


def _app_gate_unguarded() -> AppGate | None:
    argv = sys.argv
    program = argv[1] if len(argv) > 1 else ""
    named = argv[2] if len(argv) > 2 else ""
    if len(argv) <= 3:
        if not named:
            return None                     # the main agent
        from runtime import Config
        if not Config().app_claimed(named):
            return None                     # a voice agent, or the Guide
        return _closed(f"{named[:48]} is an application agent's id and this process was "
                       "started with no caller word")
    if len(argv) > 5:
        return _closed("it was started with more words than an application agent's guard takes")
    if not isinstance(named, str) or not _ID_WORD.fullmatch(named):
        return _closed("it was started with a caller word but no agent id of its own")
    caller = argv[3]
    if not caller:
        return _closed("its caller word is empty")
    import callerword
    if callerword.parse(caller) is None:
        return _closed("its caller word is neither the person nor an agent id")
    launched = argv[4] if len(argv) > 4 else ""
    if not _FP_WORD.fullmatch(launched):
        return _closed("it was started with no approval fingerprint")
    from runtime import Config
    cfg = Config()
    why = cfg.caller_refusal(caller, named)
    if why:
        return _closed(why)
    spec = cfg.agent_by_id(named)
    if not isinstance(spec, dict) or spec.get("kind") != "app":
        if isinstance(spec, dict):
            return _closed(f"{named} is not an application agent")
        try:
            why = cfg.app_refusal(named, launched) or "it is not approved now"
        except Exception:  # noqa: BLE001
            why = "it is not approved now"
        return _closed(why)
    if spec.get("agent") != program or not program:
        return _closed("it is approved for another program than the one it runs on")
    import hmac
    approved = spec.get("fingerprint")
    if not isinstance(approved, str) or not _FP_WORD.fullmatch(approved) \
            or not hmac.compare_digest(approved, launched):
        # G1 item 10: an edit since the launch, approved again or not. Its
        # running instructions were never approved in that form.
        return _closed("its files are not the ones it was approved and started with; it "
                       "has to be started again")
    # What the person chose for it, read for this very call: missing, broken,
    # made for another page or out of range stops every tool of a running agent
    # too, and so does a rule its program does not hold.
    settings = spec.get("settings")
    if not isinstance(settings, dict) or not isinstance(settings.get("why"), str) \
            or not isinstance(settings.get("rules"), dict):
        return _closed("what you chose for it cannot be read")
    if settings["why"]:
        return _closed(settings["why"])
    if settings["rules"]:
        import appagents
        why = appagents.rules_refusal(program, settings["rules"])
        if why:
            return _closed(why)
    import apprules
    why = apprules.shell_refusal(cfg, spec)
    if why:
        return _closed(why)
    own = spec.get("level") if spec.get("level") in LEVELS else "ask"
    if caller == PERSON_CALLER:
        return AppGate(spec=spec, caller=caller, level=own,
                       root=scope_root(str(spec.get("projectDir") or "")), cfg=cfg)
    # Lower-wins, one way only (decided): never above the caller's level nor
    # the agent's own, and no project folder widens "edits".
    theirs = _caller_level(cfg, caller)
    if theirs is None:
        return _closed(f"who asked for it ({caller}) could not be looked up")
    return AppGate(spec=spec, caller=caller, level=_lower(own, theirs),
                   root=None, cfg=cfg)


def app_refusal() -> str:
    """Why this process, launched as an application agent, may use no tool
    now; "" when it is not one or the gate passes. For the servers' own
    questions (desktop_mcp's screenshot) and for _ask."""
    gate = _app_gate()
    return gate.refusal if gate is not None else ""


# --- the turn's init, checked before any tool (HPC) -----------------------------
#
# The adapter judges an application agent's process by its stream: each
# turn's `init` (its CLI version, what it loaded) is checked as the daemon
# reads that line. The CLI has already acted by then, so a tool called
# before the daemon read and passed the init -- or after a turn's `result`
# and before the next checked init -- ran before anything said no. This
# closes that from the hook's side: for an application agent, every tool is
# denied until the daemon says this process's init was checked and passed.
#
# The mark lives in the daemon's own memory (adapters/claude_code.py,
# InitMarks), never in a file, and is judged and cleared on the daemon's
# reading thread as each line is read, however far behind the person's
# consumer of the turn is. The hook asks for it over a socket and believes
# only the process that launched its CLI: the launched CLI is the topmost of
# the hook's ancestors (the hook included) that carry the launch's token in
# the environment they were started with, the launcher is that CLI's parent,
# and the listener must be that very process -- by a pidfd the kernel gives
# for the other end of the socket (SO_PEERPIDFD), so a listener that exited
# and whose pid came round again is not it, and by the account. The daemon
# in turn answers yes for the launch the hook names only when the asking
# process, by the kernel's word, is or descends from that launch's process
# with the same start time. The socket takes a question and nothing else:
# there is no way to set a mark through it, so nothing an agent runs -- a
# shell included -- can make one. A socket of its own at the path, the
# systemd user manager's included, is not the launcher, so it is not
# believed: every tool is denied rather than allowed.
#
# What an agent with a shell can still do, during a turn whose init passed:
# delete or replace the socket, so every application agent's tool is denied
# (never allowed) until the daemon next serves a fresh one, at a launch or
# a turn (a warm process that asks the old place is not kept: its next turn
# starts a fresh one, ClaudeCode._init_moved); flood the socket, which
# holds up only its own launch's hooks (the daemon reads nothing from a
# process outside every launch, and a few connections a launch,
# InitMarks._admit); read its own launch's token, which is not a secret; or
# change the hook's or the daemon's own code, a write the orders guard asks
# about, by text matching for a shell. Setting a mark in the daemon's memory
# needs ptrace of an ancestor, which Yama's default (ptrace_scope 1)
# refuses. A nested CLI that a marked agent's shell starts runs under the
# outer launch's token, so its tools are allowed exactly while the outer
# launch is marked. And a hook that got its yes just before a refusal still
# allows that one call; the refusal stops the process.
#
# The same holds on the bench's sandboxed route (bench/app-agents: the
# daemon runs under bubblewrap with a pid namespace of its own and its own
# /proc): the daemon, its CLI and the hook are all inside it, the CLI is
# the daemon's child there, and every pid read is that namespace's.

#: Set by the adapter in the environment of an application agent's CLI, and
#: only there: the launch's token (32 hex), which names its mark. The CLI's
#: environment is fixed at its start; no tool the agent runs can change it.
INIT_ENV = "AGENTVOICE_APP_LAUNCH"
#: Beside it: the socket the daemon serves the marks on (InitMarks.where),
#: init_socket() when absent.
INIT_SOCK_ENV = "AGENTVOICE_APP_INIT_SOCK"
#: How long a tool call waits for its turn's init to be checked before it is
#: denied: a legitimate first call can come close behind the init line,
#: before the daemon has read it. Polled.
INIT_WAIT_S = 2.0
INIT_POLL_S = 0.05
#: One question's limit, connect to answer (the daemon gives a connection
#: far less, InitMarks.READ_S).
INIT_ASK_S = 0.5
#: The answers, one line each; anything else is no.
INIT_YES = b"yes\n"
INIT_NO = b"no\n"
#: The audit codes of a denial for it (audit.APP_REFUSALS): the daemon,
#: asked, said its init is not checked (yet); or it could not be asked --
#: no token, no socket, a listener that is not the launcher, a reply that is
#: neither yes nor no.
INIT_CODE = "before-init"
UNASKED_CODE = "init-unasked"
BEFORE_INIT = ("this application agent's turn has not been checked by Agent Voice yet (it "
               "has not said what it loaded), so it may not use any tool now. Nothing was run.")
#: The reason when the kernel cannot pin who answers (no SO_PEERPIDFD:
#: Linux before 6.5, or an architecture without it): never allowed here.
NO_PIDFD = ("this computer's kernel cannot tell Agent Voice which process answers for it "
            "(it lacks SO_PEERPIDFD, Linux 6.5 or later), so an application agent may not "
            "use any tool on it. Nothing was run.")


def init_socket() -> Path:
    """Where the daemon first tries to serve the marks."""
    return RUNTIME_DIR / "app-init" / "init.sock"


def _parent(pid: int) -> int:
    """The parent of a live process, from /proc. Raises when unreadable."""
    with open(f"/proc/{pid}/stat", "rb") as f:
        stat = f.read().decode("utf-8", "replace")
    # The command name is in brackets and may hold spaces and brackets.
    return int(stat.rsplit(")", 1)[1].split()[1])


def _started_env(pid: int) -> dict:
    """INIT_ENV and INIT_SOCK_ENV as `pid` was started with them: this
    process's own environment for itself, /proc/PID/environ (which nothing
    changes after a process starts) for any other. {} when unreadable."""
    want = (INIT_ENV, INIT_SOCK_ENV)
    if pid == os.getpid():
        return {k: os.environ[k] for k in want if k in os.environ}
    try:
        with open(f"/proc/{pid}/environ", "rb") as f:
            raw = f.read()
    except OSError:
        return {}
    out = {}
    for entry in raw.split(b"\0"):
        key, eq, value = entry.partition(b"=")
        name = key.decode("utf-8", "replace")
        if eq and name in want and name not in out:
            out[name] = value.decode("utf-8", "replace")
    return out


def _launch() -> tuple[str, str, int, int] | None:
    """(token, socket path, the CLI's pid, its parent's pid) for the launch
    this process runs under: the topmost of a run of this process and its
    ancestors started with the same token, and the parent of that one, the
    process that launched it. None when no ancestor carries a token."""
    p = os.getpid()
    token = cli = None
    sock = ""
    for _ in range(128):
        env = _started_env(p)
        if token is None:
            if INIT_ENV in env:
                token, cli, sock = env[INIT_ENV], p, env.get(INIT_SOCK_ENV, "")
        elif env.get(INIT_ENV) == token:
            cli, sock = p, env.get(INIT_SOCK_ENV, "")
        else:
            return token, sock, cli, p
        if p <= 1:
            break
        p = _parent(p)
    return (token, sock, cli, _parent(cli)) if token is not None else None


def _launch_token() -> str | None:
    """The launch's token, or None when nothing above this process has one."""
    try:
        found = _launch()
    except (OSError, ValueError, IndexError):
        return None
    return found[0] if found else None


def _pidfd_opt() -> int | None:
    """SO_PEERPIDFD's number here, or None where it has none (its number is
    not the same on every architecture: guessing would read another option
    back as a descriptor)."""
    import socket
    opt = getattr(socket, "SO_PEERPIDFD", None)
    if opt is None:
        import platform
        opt = 77 if platform.machine() in ("x86_64", "aarch64", "riscv64") else None
    return opt


def pidfd_supported() -> bool:
    """Whether this kernel gives a pidfd for the other end of a socket:
    asked of a socket pair of this process's own, whose other end is alive
    for certain. Without it no listener can be pinned, and the hook
    believes none."""
    import socket
    opt = _pidfd_opt()
    if opt is None:
        return False
    a = b = None
    try:
        a, b = socket.socketpair(socket.AF_UNIX, socket.SOCK_STREAM)
        fd = _peer_pidfd(a)
        if fd is None:
            return False
        os.close(fd)
        return True
    except OSError:
        return False
    finally:
        for end in (a, b):
            if end is not None:
                end.close()


def _peer_pidfd(conn) -> int | None:
    """A pidfd for the process that listens at the other end (SO_PEERPIDFD),
    or None. It pins that process: a pid that died and came round is not it."""
    import socket
    opt = _pidfd_opt()
    if opt is None:
        return None
    try:
        fd = conn.getsockopt(socket.SOL_SOCKET, opt)
    except OSError:
        return None
    try:
        if os.readlink(f"/proc/self/fd/{fd}") == "anon_inode:[pidfd]":
            return fd
    except OSError:
        return None
    return None


def _pidfd_pid(fd: int) -> int:
    """The pid a pidfd refers to now: -1 once that process is gone."""
    try:
        with open(f"/proc/self/fdinfo/{fd}") as f:
            for line in f:
                if line.startswith("Pid:"):
                    return int(line.split()[1])
    except (OSError, ValueError, IndexError):
        pass
    return -1


def _ask_once(token: str, sock: str, cli: int, launcher: int, file: str = "") -> str:
    """One question to the launcher: "yes", "no", or "" when it could not be
    asked or believed (no socket, a listener that is not `launcher` alive,
    another account, a reply that is neither). With `file` (a digest) that
    file is counted as opened, and the answer is its number, or two."""
    import socket
    import struct
    conn = pidfd = None
    try:
        conn = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        conn.settimeout(INIT_ASK_S)
        conn.connect(sock)
        _pid, uid, _gid = struct.unpack("3i", conn.getsockopt(
            socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i")))
        pidfd = _peer_pidfd(conn)
        if uid != os.getuid() or pidfd is None or launcher <= 0 \
                or _pidfd_pid(pidfd) != launcher:
            return ""
        conn.sendall(f"{token} {file}".strip().encode("ascii") + b"\n")
        reply = b""
        while len(reply) <= 16 and not reply.endswith(b"\n"):
            chunk = conn.recv(16)
            if not chunk:
                break
            reply += chunk
        # Still the same live process, still the CLI's parent, after the
        # answer as before it.
        if _pidfd_pid(pidfd) != launcher or _parent(cli) != launcher:
            return ""
        if file:
            return reply.decode("ascii").strip() if _NUMBERS.fullmatch(reply) else \
                "no" if reply == INIT_NO else ""
        return "yes" if reply == INIT_YES else "no" if reply == INIT_NO else ""
    except Exception:  # noqa: BLE001 -- a mark that cannot be read is no mark
        return ""
    finally:
        for close in ((lambda: os.close(pidfd)) if pidfd is not None else None,
                      conn.close if conn is not None else None):
            if close is not None:
                try:
                    close()
                except OSError:
                    pass


#: Which of the turn's files one is, and which of its asker's.
_NUMBERS = re.compile(rb"[1-9][0-9]{0,3}(?: [1-9][0-9]{0,3})?\n")


def _file_number(path: str) -> list[int]:
    """Count `path` (a real path) as opened in this turn, by the daemon that
    launched this agent: [which file of the turn it is] and, for one asked by
    an application agent, which of that one's. [] when nobody can say."""
    import hashlib
    found = _launch()
    if found is None or not _FP_WORD.fullmatch(found[0]) or not pidfd_supported():
        return []
    token, sock, cli, launcher = found
    sock = sock or str(init_socket())
    if not sock.startswith("/") or "\0" in sock or len(sock) > 107:
        return []
    file = hashlib.sha256(os.fsencode(path)).hexdigest()
    deadline = time.monotonic() + INIT_WAIT_S
    while True:
        said = _ask_once(token, sock, cli, launcher, file)
        if said not in ("", "no"):
            return [int(n) for n in said.split()]
        if said == "no" or time.monotonic() >= deadline:
            return []
        time.sleep(INIT_POLL_S)             # as many are asking as it reads at once


def _init_verdict() -> tuple[str, str]:
    """For a process launched as an application agent: ("", "") once the
    daemon that launched its CLI says the turn's init was checked and
    passed, waiting up to INIT_WAIT_S for it; else (BEFORE_INIT, its code).
    No token anywhere above it is a denial too: the adapter always gives
    one. Never raises."""
    try:
        found = _launch()
        if found is None:
            return BEFORE_INIT, UNASKED_CODE
        token, sock, cli, launcher = found
        if not _FP_WORD.fullmatch(token):
            return BEFORE_INIT, UNASKED_CODE
        if not sock:
            sock = str(init_socket())
        if not sock.startswith("/") or "\0" in sock or len(sock) > 107:
            return BEFORE_INIT, UNASKED_CODE
        if not pidfd_supported():
            return NO_PIDFD, UNASKED_CODE
        deadline = time.monotonic() + INIT_WAIT_S
        while True:
            said = _ask_once(token, sock, cli, launcher)
            if said == "yes":
                return "", ""
            left = deadline - time.monotonic()
            if left <= 0:
                return BEFORE_INIT, (INIT_CODE if said == "no" else UNASKED_CODE)
            time.sleep(min(INIT_POLL_S, left))
    except Exception:  # noqa: BLE001 -- a check that breaks denies
        return BEFORE_INIT, UNASKED_CODE


def init_refusal() -> str:
    """BEFORE_INIT, or "" once the turn's init was checked (_init_verdict)."""
    return _init_verdict()[0]


def _settings(gate=_FRESH) -> tuple[str, Path | None]:
    """The permission level and project directory, read fresh.

    The hook is a separate process spawned by Claude, so it cannot be handed
    these by the daemon -- it has to read the same config the daemon reads.
    Any failure falls back to the strictest setting: a config this cannot
    parse must not become a reason to stop asking.

    The directory is None when no project is configured, which makes "edits"
    behave as "ask" rather than as "all of home". See `paths.scope_root`.

    For an application agent, what its gate found (`gate`, read fresh when
    not given): the effective level, lower-wins already applied, and no
    folder with a caller; a closed gate is "ask" and no folder, though
    decide() has denied before it gets here.
    """
    if gate is _FRESH:
        gate = _app_gate()
    if gate is not None:
        if gate.refusal:
            return "ask", None
        return gate.level, gate.root
    try:
        from runtime import Config
        cfg = Config()
        # argv[1] is the agent that installed this hook. Without it the level
        # cannot be resolved, and an unresolved level is "ask" -- a hook that
        # does not know who it is guarding must not stop guarding.
        agent = sys.argv[1] if len(sys.argv) > 1 else ""
        # argv[2], when present, is the stable id of the extra agent this
        # process belongs to, which has a level and a folder of its own. An
        # id, not a name, so renaming the agent or changing its wake phrase
        # leaves this process guarded by the same decision. One that is no longer
        # configured, or that now names a different program, has nobody's
        # decision behind it: "ask", and no folder, so "edits" cannot widen.
        named = _named()
        if named:
            spec = cfg.agent_by_id(named)
            # An application agent is only ever judged through its gate.
            if spec is None or spec.get("agent") != agent or spec.get("kind") == "app":
                return "ask", None
            return spec["level"], scope_root(spec["projectDir"])
        return cfg.level_for(agent), scope_root(cfg.get_str("projectDir"))
    except Exception:
        return "ask", None


NOTES_DENIED = "You aren't allowed to write notes here. You can still read them."


def _may_write_notes(gate=_FRESH) -> bool:
    """The agent's `notesWrite`, read fresh (merged plan, Phase 14). Any
    failure to read it is a no: a deny here only spares a question about a
    write the notes store would refuse anyway. An application agent's is
    its own, from the spec its gate read (never its caller's); a closed gate
    is a no."""
    if gate is _FRESH:
        gate = _app_gate()
    if gate is not None:
        return (not gate.refusal and isinstance(gate.spec, dict)
                and gate.spec.get("notesWrite") == "allow")
    try:
        from runtime import Config
        cfg = Config()
        named = _named()
        if named:
            spec = cfg.agent_by_id(named)
            agent = sys.argv[1] if len(sys.argv) > 1 else ""
            if spec is None or spec.get("agent") != agent:
                return False
        return cfg.notes_write_for(named)
    except Exception:
        return False


def _notes_question(crew: str, tool_input) -> tuple[dict, str, str]:
    """For a notes write about to be asked about: the input as the card
    shows it (only the fields the tool declares, so an extra `command`
    cannot put words on the card that are not what runs), one line saying
    what it writes where, and the refusal when this agent does not read the
    note, or the note is locked (nobody is asked about a write the store
    would refuse, and only a reader is told of a lock). Unsure whether it is
    a reader is a refusal; unsure of the lock is not: the store checks both
    again, inside its own lock."""
    raw = tool_input if isinstance(tool_input, dict) else {}
    keep = ("scope", "name", "text") + (("base",) if crew == "notes_write" else ())
    clean = {k: raw[k] for k in keep if k in raw}
    name = raw.get("name")
    name = name if isinstance(name, str) and re.fullmatch(r"[a-z0-9][a-z0-9-]{0,47}", name) else ""
    scope = raw.get("scope")
    where = ("its own notes" if scope == "mine" else
             "the communal notes" if scope == "communal" else "")
    text = raw.get("text")
    size = f"{len(text)} characters" if isinstance(text, str) else "no text"
    verb = "adds to" if crew == "notes_append" else "writes"
    note = (f"this {verb} the note “{name or '?'}” in {where or 'an unknown place'} "
            f"({size})")
    locked = ""
    base = raw.get("base", 0)
    if not name or not where or (crew == "notes_write" and "base" in raw and (
            isinstance(base, bool) or not isinstance(base, int) or base < 0)):
        # The server refuses these before writing anything; nobody is asked.
        return clean, note, ("That note name, scope or base is not valid: a name is 1 to 48 "
                             "characters of a-z, 0-9 and -; scope is mine or communal; base "
                             "is the rev notes_read gave, or left out.")
    if name and where:
        try:
            import notes
            import agentfs
            me = agentfs.folder_id(_named())
            target = "communal" if scope == "communal" else me
            if target == "communal":
                # Before anything about the note, as the notes server does.
                import runtime
                held = runtime.Config().quarantined()
                if held is None or me in held:
                    return clean, note, ("You are quarantined, so you can't write the communal "
                                         "notes. You can still read them, and write your own.")
            locked = notes.write_refusal(target, name, reader=me)
        except Exception:
            return clean, note, "Whether you may read that note could not be told."
        try:
            if not locked and notes.is_locked(target, name, reader=me):
                locked = (f"The note {name} is locked by the person: it is read-only for "
                          f"every agent.")
        except Exception:
            pass
    return clean, note, locked


def _chain() -> str:
    """The chain the asking agent works for, from the origin file the daemon
    writes while it runs a task; "" when there is none or it cannot be read.
    Never raises: this is on the way to a question, and a hook that throws
    is a hook that permitted."""
    try:
        import collab
        chain = collab.read_origin(_named() or "main")
        return collab.chain_text(chain) if chain else ""
    except Exception:
        return ""


def _caller_chain(gate: AppGate) -> str:
    """The chain for an application agent's card, from its caller word and
    nothing else (E2b, G1 items 13 and 15): "for Theo, for you" when the
    voice agent theo asked, "" for the person, as for any agent working for
    the person. Never from the origin file _chain() reads: the process was
    started for exactly one caller, and the card must say the same as the
    guard. The caller's name as the card desk words it (cards._caller_label:
    its label, with its id beside it when another agent shares the label;
    its id when there is no label). The same words collab.chain_text
    writes, so the prompt's existing sentence reads "The agent “File
    agent”, for Theo, for you, wants to ...". Never raises."""
    caller = gate.caller
    if not caller or caller == PERSON_CALLER:
        return ""
    try:
        import cards
        return cards.caller_chain(caller, gate.cfg) if gate.cfg is not None else \
            f"for {caller}, for you"
    except Exception:  # noqa: BLE001 -- the id is still the truth
        return f"for {caller}, for you"


# --- declared changes (E2b, G1 items 4 and 12) --------------------------------------
#
# With a caller that is not the person, an application agent makes only the
# changes its manifest declares. The check sits in decide() before the grant,
# before the orders guard and before the level, so Trusted through Trusted
# cannot return allow before it is reached, and a change nobody declared is
# refused, never put on a card. Every tool is sorted into one kind: not a
# change (reads, the web, loading a skill), a kind a manifest can declare
# (edit, shell, notes, desktop, browser, mcp:NAME), or a change no kind
# covers -- which includes every tool this file does not know, so a tool a
# new Claude Code adds is refused for a called agent until it is sorted here.

#: Tools that change nothing a declared change is about: reads (only
#: exclusions limit what a called agent reads, G1 item 12), the web (asked
#: at Ask and Edits by the level, never a change), loading a skill, and the
#: tools with no effect.
NOT_A_CHANGE = READ_ONLY | NO_EFFECT | {"WebFetch", "WebSearch", "Skill"}
#: Tools that run or stop a shell command by name, whatever their input
#: holds; any other tool with a command field is a shell too (_shell_commands).
SHELL_TOOLS = {"Bash", "Monitor", "KillShell", "KillBash"}
#: Claude in Chrome's tools that only read the page: its text, the console,
#: the network log, the tab list; and the `computer` actions that only look
#: at it. Everything else acts and needs a declared `browser` change (E2b
#: review): opening a tab or navigating is a GET in the person's signed-in
#: browser, which can act (`.../close?confirm=yes`), and `javascript:` and
#: `file://` go further; scrolling and hovering run the page's own code.
#: An unknown browser tool or action acts.
BROWSER_LOOKING = {"read_page", "find", "get_page_text", "tabs_context_mcp",
                   "read_console_messages", "read_network_requests"}
BROWSER_LOOKING_ACTIONS = {"screenshot", "zoom", "wait"}
#: What each kind is called in a refusal.
_KIND_WORDS = {"shell": "running shell commands", "notes": "writing notes",
               "desktop": "acting on the desktop", "browser": "acting in your browser"}
#: The note on the card a declared shell command puts up, every time.
SHELL_NOTE = ("another agent asked for this, and a shell command cannot be judged, so it is "
              "asked every time")


def change_kind(tool_name: str, tool_input) -> str:
    """What kind of change this call is, in the terms a manifest's
    `changes` uses (G1 item 4): "" when it is not a change; "edit",
    "shell", "notes", "desktop", "browser" or "mcp:<server key>"; "crew"
    for a call to another agent or to saved chats; "?" for a change no
    declared kind covers. Fails closed: input that is not an object, and
    any tool not sorted here, is "?"."""
    if tool_name in PATH_SCOPED:
        return "edit"
    if not isinstance(tool_input, dict):
        return "?"
    # A server's tool by the server it belongs to first, whatever its input
    # holds (E2b review): a found server's tool carrying a `command` field
    # is that server's change, never a shell command a `shell` entry covers.
    if tool_name.startswith(CREW_PREFIX):
        name = tool_name[len(CREW_PREFIX):]
        if name in CREW_WRITES:
            return "notes"
        if name in CREW_READ_ONLY:
            return ""
        # No chains (decided): a session another agent asked for makes no
        # call to another agent and reads no saved chats. The daemon refuses
        # them too; this is the hook's half.
        return "crew"
    if tool_name.startswith(APP_PREFIX):
        # Its own tools change nothing a manifest declares: a watch, a question
        # and a proposal each have their own approval (the contract, section 10).
        return "" if tool_name[len(APP_PREFIX):] in APP_TOOLS else "?"
    if tool_name.startswith(DESKTOP_PREFIX):
        name = tool_name[len(DESKTOP_PREFIX):]
        # The acting ones count; a clipboard read is not a change and asks
        # as today (G1 item 4). A screenshot is not in DESKTOP_READ_ONLY.
        return "" if name in DESKTOP_READ_ONLY | DESKTOP_SENSITIVE_READ else "desktop"
    if tool_name.startswith(BROWSER_PREFIX):
        name = tool_name[len(BROWSER_PREFIX):]
        if name == "computer":
            return "" if tool_input.get("action") in BROWSER_LOOKING_ACTIONS else "browser"
        if name == "tabs_context_mcp" and tool_input.get("createIfEmpty") not in (None, False):
            return "browser"        # it makes a tab group when there is none
        return "" if name in BROWSER_LOOKING else "browser"
    if tool_name.startswith(TOUR_PREFIX):
        return "" if tool_name[len(TOUR_PREFIX):] in TOUR_TOOLS else "?"
    if tool_name.startswith("mcp__"):
        key, sep, rest = tool_name[5:].partition("__")
        return f"mcp:{key}" if key and sep and rest else "?"
    if tool_name in SHELL_TOOLS or _shell_commands(tool_name, tool_input) is not None:
        return "shell"
    if tool_name in NOT_A_CHANGE:
        return ""
    return "?"


def _home_forms() -> list[Path]:
    """The home folder as written and resolved: a declared `~/` names both."""
    home = Path.home()
    return list(dict.fromkeys((home, Path(os.path.realpath(home)))))


def _pattern_forms(pattern) -> list[tuple[str, ...]]:
    """A declared edit path as absolute segments, under each home form;
    none for anything not of the declared shape (the check, E1a, already
    refused those; a stray one here only declares less)."""
    if not isinstance(pattern, str) or not pattern.startswith("~/") or "\0" in pattern:
        return []
    segs = tuple(pattern[2:].split("/"))
    if any(s in ("", ".", "..") or s.startswith(".") or any(c in s for c in "\\?[]")
           for s in segs):
        return []
    if "*" in segs[0]:
        return []                   # G1 item 4: the first folder is named in full
    return [h.parts[1:] + segs for h in _home_forms()]


def _declared_match(p: Path, forms: list[tuple[str, ...]]) -> bool:
    """Whether the absolute path `p` is matched whole by one of `forms`:
    `*` one name, `**` any depth, neither ever a name starting with a dot
    (appagents._reach, the matcher the check itself uses)."""
    import appagents
    if not p.is_absolute():
        return False
    parts = p.parts[1:]
    return any("exact" in appagents._reach(f, parts) for f in forms)


def _at_or_in(p: Path, base) -> bool:
    """`p` is `base` or inside it, `base` taken as written and resolved."""
    for b in {Path(base), Path(os.path.realpath(base))}:
        if b.is_absolute() and (p == b or b in p.parents):
            return True
    return False


#: The names git recognises a repository's own folder by (a git dir): its
#: files, and the folders it keeps. A bare repository needs no `.git` in its
#: name -- four plain Writes (HEAD, config, objects/x, refs/x) make one, and
#: its config runs a command on the next `git status` there (E2b review) --
#: so a declared write is judged by these as well as by RUNS_CODE.
#: Compared casefolded: on a case-insensitive volume `HeAd` is HEAD. A
#: declared file literally named `config` or `HEAD` is therefore never
#: silent (a card for the person, a refusal for a caller): that fails closed.
GIT_DIR_FILES = ("HEAD", "config", "commondir", "gitdir", "packed-refs")
GIT_DIR_FOLDERS = ("objects", "refs", "hooks", "info")
_GIT_FILES_FOLDED = frozenset(n.casefold() for n in GIT_DIR_FILES)
_GIT_FOLDERS_FOLDED = frozenset(n.casefold() for n in GIT_DIR_FOLDERS)
_GIT_MARKS_FOLDED = frozenset(n.casefold() for n in ("HEAD", "commondir", "gitdir"))
#: Files that make something run by their ending wherever they sit: a
#: Python `.pth` in any site folder runs its `import` lines at start-up.
RUNS_CODE_SUFFIX = (".pth",)


def _is_git_dir(folder: Path) -> bool:
    """Whether `folder` already holds what makes git take it as a
    repository's own folder. Unsure (it cannot be listed, but is there) is
    yes; a folder that is not there is no."""
    try:
        names = set(os.listdir(folder))
    except FileNotFoundError:
        return False
    except NotADirectoryError:
        return False
    except OSError:
        return True
    return any(n.casefold() in _GIT_MARKS_FOLDED for n in names)


def _repo_shaped(p: Path, forms: list[tuple[str, ...]]) -> str:
    """Why a write to `p` is or would make a git repository's own folder,
    judged below the declared root (the literal start of each pattern that
    matches, or a literal file's folder): its name is one of a git dir's
    files, a folder between the root and it is named as a git dir's
    folders, or the root or a folder between already is one. "" otherwise.
    Names are compared casefolded. Limit, closed: a declared file literally
    named `config` or `HEAD` is never silent (a card, or a refusal)."""
    import appagents
    parts = p.parts[1:]
    fixed = []
    for f in forms:
        if "exact" not in appagents._reach(f, parts):
            continue
        n = next((i for i, seg in enumerate(f) if "*" in seg), len(f))
        fixed.append(min(n, len(f) - 1, len(parts) - 1))
    if not fixed:
        return f"{p} is not among the files its manifest declares it writes"
    root = min(fixed)
    below = parts[root:]
    if below and below[-1].casefold() in _GIT_FILES_FOLDED:
        return f"{p} is named as a git repository's own file ({below[-1]})"
    for seg in below[:-1]:
        if seg.casefold() in _GIT_FOLDERS_FOLDED:
            return f"{p} is in a folder named as a git repository's own ({seg})"
    folder = Path("/", *parts[:root])
    for i in range(len(below)):
        d = folder.joinpath(*below[:i])
        if _is_git_dir(d):
            return f"{p} is inside a git repository's own folder ({d})"
    return ""


def _runs_code_at(p: Path) -> str:
    """Why a write to `p` is never silent whatever was declared (G1 item 4,
    at the call): it makes something run or decides who may (`_sensitive`,
    RUNS_CODE in XDG terms, a repository's own folder), it reaches Agent
    Voice's own folders or settings, or it is home or above. "" otherwise.
    Raises when a list cannot be read; the caller refuses then."""
    import appagents
    if _sensitive(p):
        return f"{p} is a file that makes something run or decides who may"
    if p.name.endswith(RUNS_CODE_SUFFIX):
        return f"{p} makes something run (RUNS_CODE: {p.suffix})"
    for seg in p.parts:
        if seg in appagents.RUNS_CODE_NAMES or any(seg.endswith(e)
                                                   for e in appagents.RUNS_CODE_ENDINGS):
            return f"{p} is in a folder that makes something run (RUNS_CODE: {seg})"
    for base in appagents.runs_code():
        if _at_or_in(p, base):
            return f"{p} makes something run (RUNS_CODE: {base})"
    for home in _home_forms():
        for base in appagents._guarded(os.environ, home):
            if _at_or_in(p, base):
                return f"{p} is in Agent Voice's own folders or settings"
        if p == home or p in home.parents:
            return f"{p} is your home folder or above it"
    return ""


def declared_edit(spec, target) -> str:
    """"" when a write to `target` is one of the application agent's
    declared edit paths and nothing makes it not silent; otherwise why not.
    The target must match a declared pattern both as written (`~`
    expanded) and resolved, so a link inside a declared folder that leads
    out of it is not declared, and the rule by meaning runs again on both
    (G1 item 4); neither may be an instruction file (FXA 2). No target, an unreadable list and any failure are a why."""
    try:
        if not isinstance(target, str) or not target or "\0" in target:
            return "the file it would write is not plain"
        changes = spec.get("changes") if isinstance(spec, dict) else None
        if not isinstance(changes, list):
            return "its declared changes cannot be read"
        forms = [f for entry in changes
                 if isinstance(entry, dict) and entry.get("tool") == "edit"
                 and isinstance(entry.get("paths"), list)
                 for pattern in entry["paths"] for f in _pattern_forms(pattern)]
        if not forms:
            return "its manifest declares no file it may write"
        written = Path(os.path.expanduser(target))
        if not written.is_absolute():
            return f"{target[:200]} is not an absolute path"
        resolved = _resolved(target)
        if not _declared_match(written, forms):
            return f"{target[:200]} is not among the files its manifest declares it writes"
        if not _declared_match(resolved, forms):
            return (f"{target[:200]} leads to {str(resolved)[:200]}, which is not among the "
                    "files its manifest declares it writes")
        for p in (written, resolved):
            why = _runs_code_at(p) or _repo_shaped(p, forms)
            if why:
                return why[:300]
        # An instruction file, even in a declared folder (FXA 2): never
        # silent, for the person too, whose own write of one is asked.
        why = _instruction_target(target)
        if why:
            return why[:300]
        # A file with a second name (a hard link) is the same bytes wherever
        # that name is, and resolving cannot say where: never silent.
        try:
            st = os.stat(resolved)
        except FileNotFoundError:
            return ""
        import stat as _stat
        if not _stat.S_ISREG(st.st_mode) or st.st_nlink > 1:
            return (f"{target[:200]} is not a plain file with one name (a folder, a device, "
                    "or a file hard-linked elsewhere)")
        return ""
    except Exception as e:  # noqa: BLE001 -- a check that cannot judge refuses
        return f"the write could not be judged ({type(e).__name__})"


#: What a called application agent never writes, even inside a folder its
#: manifest declares (HPA): the files and folders an agent's CLI reads as
#: instructions or settings from the folder it runs in and the folders
#: around it, so a write there steers whatever agent next runs in that
#: folder. Compared without case, as any segment of the target written or
#: resolved, so a folder of that name counts with everything in it.
#:
#: Names a declared pattern can match (no leading dot), from each CLI
#: installed here, read from its own code (round 1): the hook's own
#: INSTRUCTION_FILES (Claude Code); AGENTS.override.md, read before
#: AGENTS.md (Codex 0.174.0, `project_doc_fallback_filenames` aside, which
#: the person's own config may add to); GEMINI.md (Gemini CLI's default
#: `contextFileName`, and Antigravity's `agy`); Copilot CLI reads
#: AGENTS.md, CLAUDE.md and GEMINI.md too, and the rest of what it reads is
#: under `.github`, which RUNS_CODE holds whole. AGENT.md is read by no CLI
#: here; it is kept because other agents' CLIs read it.
#:
#: Names with a leading dot can never match a declared pattern (`*` and
#: `**` skip dot names, and declared_edit wants both the written and the
#: resolved target matched), so they never reach this check today; they are
#: kept so the rule still holds if that ever changes: Claude Code's
#: `.claude` and `.mcp.json` (in INSTRUCTION_FILES), Gemini's `.gemini`,
#: Codex's `.codex`, Codex and Antigravity's `.agents` (skills, agents),
#: Cursor's, and the folders git hook managers run from.
INSTRUCTION_WRITES = INSTRUCTION_FILES + ("AGENTS.override.md", "GEMINI.md", "AGENT.md",
                                          "copilot-instructions.md",
                                          ".gemini", ".codex", ".agents", ".cursor",
                                          ".cursorrules", ".husky", ".githooks")
_INSTRUCTION_WRITES_FOLDED = frozenset(n.casefold() for n in INSTRUCTION_WRITES)
#: Copilot's path-scoped instructions (`.github/instructions/NAME.instructions.md`):
#: by the ending, wherever the file is.
INSTRUCTION_ENDINGS = (".instructions.md",)


def _many_names(target: str) -> bool:
    """True when `target`, links followed, is a file with more than one
    name (a hard link), or is there and cannot be examined, in either
    reading (_ends)."""
    for p in _ends(target):
        try:
            if os.stat(p).st_nlink > 1:
                return True
        except FileNotFoundError:
            continue
        except (OSError, ValueError):
            return True
    return False


def _instruction_target(target) -> str:
    """Why a called application agent may not write `target` because it is,
    or is inside, one of INSTRUCTION_WRITES, as written (`~` expanded) or
    resolved; "" when it is neither. Not plain text, and any failure, is a
    why (declared_edit says the same of a target that is not plain)."""
    try:
        if not isinstance(target, str) or not target or "\0" in target:
            return "the file it would write is not plain"
        written = Path(os.path.normpath(os.path.expanduser(target)))
        for p in (written, *_ends(target)):
            hit = next((seg for seg in p.parts
                        if seg.casefold() in _INSTRUCTION_WRITES_FOLDED
                        or seg.casefold().endswith(INSTRUCTION_ENDINGS)), "")
            if hit:
                return (f"{str(p)[:200]} is an instruction file ({hit[:64]}), which steers "
                        "whatever agent next runs in that folder; another agent's request "
                        "never writes one, even in a folder its manifest declares")
        return ""
    except Exception as e:  # noqa: BLE001 -- a check that cannot judge refuses
        return f"whether it writes an instruction file could not be judged ({type(e).__name__})"


def undeclared(tool_name: str, tool_input, gate: AppGate) -> str:
    """Why an application agent another agent asked may not make this call,
    because its manifest does not declare it (G1 item 4); "" when the call
    is not a change, or is one it declares -- which still goes on to the
    orders guard, the grant (none counts) and the effective level. For the
    person "" always: the level decides, as for any agent. Fails closed: a
    closed gate, a spec or list that cannot be read, any failure."""
    try:
        if gate.for_person:
            return ""
        if gate.refusal or not isinstance(gate.spec, dict):
            return gate.refusal or "who this application agent is cannot be read"
        kind = change_kind(tool_name, tool_input)
        if kind == "":
            return ""
        who = f"{gate.caller} asked for this"
        if kind == "edit":
            target = _edit_target(tool_name, tool_input) if isinstance(tool_input, dict) else ""
            why = _instruction_target(target) or declared_edit(gate.spec, target)
            return f"{who}, and {why}" if why else ""
        if kind == "crew":
            return (f"{who}, and an application agent another agent asked makes no call to "
                    "another agent and reads no saved chats")
        if kind == "?":
            return (f"{who}, and {tool_name[:128]} is not a read and is no change an "
                    "application agent's manifest can declare")
        changes = gate.spec.get("changes")
        if not isinstance(changes, list):
            return f"{who}, and its declared changes cannot be read"
        declared = {c.get("tool") for c in changes if isinstance(c, dict)}
        if kind.startswith("mcp:"):
            import tooldetect
            key = kind[4:]
            if any(isinstance(t, str) and t.startswith("mcp:") and t[4:]
                   and tooldetect.server_key(t[4:]) == key for t in declared):
                return ""
            return f"{who}, and its manifest does not declare changes through {key[:64]}"
        if kind in declared:
            return ""
        return f"{who}, and its manifest does not declare {_KIND_WORDS.get(kind, kind)}"
    except Exception as e:  # noqa: BLE001 -- a check that cannot judge refuses
        return f"the declared changes could not be checked ({type(e).__name__})"


def _undeclared_denial(why: str) -> tuple[str, str]:
    return "deny", (f"not declared: {why}. An application agent makes a change another agent "
                    "asks for only when its manifest declares it. Nothing was run.")


# --- tool names (the person's addition, 2026-12-20, beyond G1) -----------------------
#
# A second layer beside Claude Code's own `--tools` and its settings' deny
# list, which until now were all that kept a tool nobody approved out: an
# application agent may call a tool only by a name its approved manifest
# gives it -- the built-ins of each tool it names, Skill when it names a
# skill, ToolSearch when it is handed a server, and the tools of each server
# its launch is handed. Read from the one mapping its launch uses
# (adapters/claude_code.py: APP_BUILTINS through ClaudeCode._app_builtins,
# APP_KNOWN_BUILTINS, handed_servers, and _app_take for what a spec hands
# it), never a copy of it, so the hook and the launch cannot drift. For every
# application agent, excluded paths or not, first after the gate. Only the
# name is judged here: which skill, which file and which change are the
# checks below. Every failure refuses.

#: The start of every refusal by name.
NOT_GIVEN = "not given"


def _app_launch_view(spec: dict, caller: str = ""):
    """(ClaudeCode, an adapter holding what an application agent's launch
    takes from `spec`): ClaudeCode._app_take run on an instance made without
    __init__, so nothing is started, registered or read but what the launch
    reads (its found servers, pinned and hashed, runtime.app_detected).
    Imported here, never at the top (amendment 7). Raises when any of it
    cannot be read."""
    from adapters.claude_code import ClaudeCode
    view = ClaudeCode.__new__(ClaudeCode)
    view.no_tools = False
    view.app_skill_roots = (None, None)
    view.caller = caller
    view._app_take(spec, None)
    return ClaudeCode, view


def tool_name_refusal(tool_name, gate: AppGate) -> str:
    """Why this application agent may not call a tool by this name at all,
    because its approved manifest does not give it one ("" when it does).
    `gate` is the passed gate: its spec is the approved manifest as read for
    the fingerprint. A name Agent Voice does not know, a server that is not
    handed to it (an unapproved or changed found server included), a spec
    whose tools or skills cannot be read, and any failure all refuse."""
    try:
        spec = gate.spec if isinstance(gate, AppGate) and not gate.refusal else None
        if not isinstance(spec, dict):
            return ("who this application agent is, and so which tools its manifest gives "
                    "it, cannot be read")
        tools, skills = spec.get("appTools"), spec.get("skills")
        if not isinstance(tools, list) or not all(isinstance(t, str) for t in tools) \
                or not isinstance(skills, list) or not all(isinstance(s, str) for s in skills):
            return "the tools its manifest gives it cannot be read"
        if not isinstance(tool_name, str) or not tool_name:
            return "the call names no tool"
        shown = tool_name[:80]
        cls, view = _app_launch_view(spec, gate.caller)
        if tool_name.startswith("mcp__"):
            # The server is the word before the next "__", exactly, as the
            # launch's own init check reads it (never a prefix), and a tool
            # after it: a server's name alone, or with nothing after the
            # "__", is no tool of any server.
            server, sep, tool = tool_name[5:].partition("__")
            if not server or not sep or not tool:
                return f"{shown} names no tool of a server"
            handed = {s.get("name") for s in view.handed_servers() if isinstance(s, dict)}
            if server not in handed:
                return (f"{shown} is a tool of a server that is not approved and handed to "
                        "this application agent (Application Agents tab)")
            if server == CREW_PREFIX[5:-2]:
                # Agent Voice's own crew server: only the notes tools its
                # manifest's `notes` gives (read: list and read; write: those
                # and the two writes), from the server's own lists. Never its
                # collaboration or chat tools: a called agent calls no one.
                import crew_mcp
                notes = spec.get("notes")
                given = (crew_mcp.READ_ONLY if notes == "read" else
                         crew_mcp.READ_ONLY | crew_mcp.WRITES if notes == "write" else None)
                if given is None:
                    return f"its manifest's notes setting cannot be read, so {shown} is not given"
                if tool not in given:
                    return f"its manifest does not give it {shown}"
            if server == APP_PREFIX[5:-2] and (tool not in APP_TOOLS
                                               or tool not in view.own_tools):
                return f"{shown} is not one of the tools it is due now"
            return ""
        given = view._app_builtins()
        if isinstance(given, list) and tool_name in given:
            return ""
        if tool_name not in cls.APP_KNOWN_BUILTINS:
            return f"{shown} is not a tool Agent Voice knows, so no manifest can give it"
        return f"its manifest does not give it {shown}"
    except Exception as e:  # noqa: BLE001 -- a check that cannot judge refuses
        return f"which tools its manifest gives it could not be read ({type(e).__name__})"


def _not_given_denial(why: str) -> tuple[str, str]:
    return "deny", (f"{NOT_GIVEN}: {why}. An application agent uses only the tools its "
                    "approved manifest gives it. Nothing was run.")


# --- excluded paths (E3b, G1 item 5 and amendment 6) ---------------------------------
#
# An application agent whose manifest has `excludedPaths` never reads,
# searches, lists or writes an excluded path, for the person and for every
# caller, at every level. exclusions.py (E3a) is the only judge: decide()
# asks it about every call such an agent makes, first after the gate and
# before anything below can return -- NO_EFFECT, the free reads, the crew
# and desktop read-only tools, the grant and Trusted -- and a tool it
# cannot judge is refused, never asked about. Its refusal is handed back as
# the reason, so the agent (and, through it, whoever asked) is told the rule
# and the pattern and can narrow what it asked for. Every failure refuses.

#: The start of every excluded-paths refusal, so it reads apart from the
#: other denials (and a test can tell which check denied).
EXCLUDED = "excluded"


def exclusion_refusal(tool_name, tool_input, gate: AppGate, cwd=None) -> str:
    """Why this call by an application agent with excluded paths is refused
    (G1 item 5); "" when neither it nor the application agent that asked it
    has any, or exclusions.judge allows the call under each of theirs. `gate` is the passed gate (its spec is the approved manifest
    as read for the fingerprint, so `excludedPaths` and `ignoreFile` are the
    approved ones); `cwd` is the folder the tool runs in as Claude Code
    reports it in the hook's input. A relative path or search root is
    judged against that folder and against this process's own, and refused
    if either refuses, so a hook started somewhere else cannot judge the
    wrong folder.

    Fails closed: a spec that does not say plainly whether it has excluded
    paths, an ignore file that is not plain text, a folder that is not an
    absolute path, a judge that raises or answers anything but an allowed
    Verdict -- each refuses. The matcher is imported here, not at the top,
    so a voice agent's hook never loads it (amendment 7)."""
    try:
        spec = gate.spec if isinstance(gate, AppGate) and not gate.refusal else None
        if not isinstance(spec, dict):
            return ("who this application agent is cannot be read, so its excluded paths "
                    "cannot be applied")
        _as_the_module()
        import apprules
        held, why = apprules.exclusion_specs(gate.cfg, spec, gate.caller)
        if why or not held:
            return why
        import exclusions
        if not isinstance(tool_name, str) or tool_name not in exclusions.JUDGED_TOOLS:
            shown = str(tool_name)[:80]
            return (f"{shown} cannot be checked against excluded paths, so an application agent "
                    "with excluded paths may not use it (only reads, searches, listings, file "
                    "edits, the web, skills and notes can be checked). Nothing was run")
        here = [os.getcwd()]
        if cwd is not None:
            if not isinstance(cwd, str) or not cwd.startswith("/") or "\0" in cwd:
                return "the folder this tool runs in is not a plain absolute path"
            here.append(cwd)
        asks = [(folder, None) for folder in dict.fromkeys(here)]
        if tool_name in exclusions.APP_TOOLS:
            # Agent Voice's own tools: each place one names, judged as a path.
            asks += [(folder, p) for folder in dict.fromkeys(here)
                     for p in _places(tool_name, tool_input)]
        for ignore, folder, place in [(apprules.ignore_of(one), *ask)
                                      for one in held for ask in asks]:
            v = exclusions.judge(tool_name, tool_input, ignore, folder) \
                if place is None else exclusions.judge_path(place, ignore, folder)
            if not isinstance(v, exclusions.Verdict):
                return "the excluded-paths check gave no answer, so nothing was read"
            if v.allowed is True:
                continue
            reason = v.reason if isinstance(v.reason, str) and v.reason else (
                "Refused by the excluded-paths check.")
            # The rule and the pattern, always, in words a caller can act on;
            # never `v.path` or `v.record`, which can name the file kept back.
            rule = v.rule if isinstance(v.rule, str) and v.rule else "?"
            pattern = v.pattern if isinstance(v.pattern, str) else ""
            why = f"{reason} (rule {rule}" + (f", pattern {pattern})" if pattern else ")")
            # For where the place is; a check that could not judge says so.
            # A match names what it matched; "input" is a path nobody can follow
            # (a link to itself, a folder that can't be opened), which the
            # daemon answers as a missing one too.
            settled = place is not None and (bool(v.path) or rule == "input")
            return _place(why) if settled else why
        return ""
    except Exception as e:  # noqa: BLE001 -- a check that cannot judge refuses
        return f"the excluded-paths check failed ({type(e).__name__}), so nothing was read"


# --- the rules the person set (the app agents v2 contract, section 4) -----------------
#
# apprules.judge is the only judge. For an application agent, straight after
# excluded paths and before anything that can allow: its own rules, those of
# the application agent that asked it, and the shared "never touch" list. For
# a voice agent, before anything can allow or ask: the shared list alone, and
# with an empty one nothing is loaded and nothing changes.

RULED = "a rule you set"
#: What each tool does, in the judge's words. One that is not here touches no
#: file and no note: the web, a skill, a list of tools.
_RULE_KINDS = {"Read": "read", "NotebookRead": "read", "Glob": "list", "Grep": "search",
               **{t: "write" for t in PATH_SCOPED},
               **{CREW_PREFIX + t: "note" for t in CREW_WRITES},
               APP_PREFIX + "index_search": "list", APP_PREFIX + "folder_list": "list",
               APP_PREFIX + "watch_add": "watch"}
#: Agent Voice's own, which judge each thing they find in the daemon: here
#: only that the rules can be read.
_LOOKS_ITSELF = {APP_PREFIX + "index_search", APP_PREFIX + "folder_list"}
#: The audit's word for a refusal the agent is told less about (audit.REASONS).
PRIVATE_CODE = "private-place"
#: The file tools that say something of a file that is there, or of its
#: neighbours when it is not.
_OPENERS = {"Read", "NotebookRead", "Edit", "MultiEdit", "NotebookEdit"}


def _as_the_module() -> None:
    """exclusions and apprules read this module by its name. Run as the hook it
    is __main__, and importing it again would run the whole file a second time
    (~10 ms a call): they are handed this one."""
    if __name__ == "__main__":
        sys.modules.setdefault("permission_hook", sys.modules[__name__])


def _place(why: str) -> str:
    import apprules
    return apprules.Place(why)


def _is_place(why) -> bool:
    import apprules
    return isinstance(why, apprules.Place)


def _hides(tool_name, gate) -> bool:
    """Whether a refusal of this call must not tell a private file from one
    that is not there: a file tool of an agent that finds files only through
    Agent Voice (every one not of format 1)."""
    return (gate is not None and isinstance(gate.spec, dict) and tool_name in _OPENERS
            and gate.spec.get("format") != 1)


def _looked_denial(tool_name, tool_input) -> tuple[str, str]:
    """A refusal for where a place is, of a call that looks for files through
    the daemon: denied, in the words the daemon has for a place that is not
    there (appindex; a test holds the two equal), with no rule, pattern or
    list named. The audit line says which it was. Only the words: Claude Code
    marks a hook's refusal as one, so an agent can still tell that a path is
    private (or that a link leads somewhere private), and no more."""
    global _CODE
    _CODE = PRIVATE_CODE
    given = tool_input if isinstance(tool_input, dict) else {}

    def shown(key):
        return "".join(c if c.isprintable() else ascii(c)[1:-1] for c in str(given.get(key, ""))[:512])
    if tool_name == APP_PREFIX + "folder_list":
        return "deny", f"Can't list {shown('path')}: there is no such folder here."
    return "deny", f"No file matches \u201c{shown('words')}\u201d."


def _hidden_denial() -> tuple[str, str]:
    import apprules
    return "deny", f"{apprules.HIDDEN}. Nothing was opened."


def _openable(tool_name, tool_input, cwd) -> bool:
    """Whether the file an opener names is a plain one that is there."""
    import apprules
    _as_the_module()
    target = tool_input.get("notebook_path" if tool_name.startswith("Notebook") else "file_path") \
        if isinstance(tool_input, dict) else None
    return isinstance(target, str) and all(apprules.openable(target, f) for f in _here(cwd))


def _changes_off(tool_name, spec) -> str:
    """The switch over an application agent's file changes (`changes.allow`)."""
    if tool_name in PATH_SCOPED and spec.get("page") is not None:
        import appsettings
        part = appsettings.does_part(spec["page"], "changes.allow")
        if part is not None and spec["settings"]["values"].get(part["key"]) is not True:
            return f"“{part['label']}” is off, so it changes no file"
    return ""


def _rules_unusable(tool_name, gate: AppGate) -> str:
    """The refusals of rules_refusal that don't depend on the file named. For
    an agent that must not tell a private file from a missing one they are
    given before anything looks for the file: given after, a file that is
    there would be answered with them and a missing one without."""
    try:
        import apprules
        _as_the_module()
        why = _changes_off(tool_name, gate.spec)
        if why:
            return why
        sets, why = apprules.sets_for(gate.cfg, gate.spec, gate.caller)
        if not why and any(map(apprules.restricts, sets)):
            apprules.Judge(sets, apprules.Ctx(gate.spec, "/", tool_name))
        return why
    except Exception as e:  # noqa: BLE001 -- a check that cannot judge refuses
        import apprules
        return str(e) if isinstance(e, apprules.Refused) \
            else f"its rules could not be checked ({type(e).__name__})"


def rules_refusal(tool_name, tool_input, gate: AppGate, cwd=None) -> str:
    """Why a rule the person set refuses this call; "" when none does. The
    switch over its file changes (`changes.allow`) is held here too."""
    global _OPENS
    _OPENS = ""
    try:
        import apprules
        _as_the_module()
        spec = gate.spec
        why = _changes_off(tool_name, spec)
        if why:
            return why
        kind = _RULE_KINDS.get(tool_name)
        commands = _shell_commands(tool_name, tool_input) if kind is None else None
        if kind is None and not commands:
            return ""
        sets, why = apprules.sets_for(gate.cfg, spec, gate.caller)
        if why:
            return why
        for cmd in commands or ():
            why = _listed_command(cmd, cwd, [p for s in sets for p in s.get("paths.never", ())])
            if why:
                return why
        if commands or not any(map(apprules.restricts, sets)):
            return ""
        places = _ruled_places(tool_name, tool_input, kind)

        def opened(path, free=()) -> bool:
            # Its own number first, its asker's second, as the sets are.
            got = _file_number(path)
            asked = [i for i, s in enumerate(sets) if "files.limit" in s and i not in free]
            return bool(asked) and all(i < len(got) and got[i] <= sets[i]["files.limit"]
                                       for i in asked)
        ends = set()
        for folder in _here(cwd):
            ctx = apprules.Ctx(spec, folder, tool_name, tool_input, opened, suggests=True)
            why = apprules.judge(sets, kind, places, ctx)
            if not isinstance(why, str):
                return "the rule gave no answer"
            if why:
                return why
            ends.update(ctx.ends)
        if tool_name in _FILE_TOOLS and ends:
            if len(ends) != 1:
                return "it names more than one file"
            end = ends.pop()
            if _odd_path(tool_name, {"file_path": end}):
                # Claude Code takes white space off the end of the path it is handed
                # back too, and would open the file beside it.
                return apprules.Place("its name is not one that can be opened safely")
            _OPENS = end
        return ""
    except _Unjudged as e:
        return f"{e}, so its rules cannot be applied"
    except Exception as e:  # noqa: BLE001 -- a check that cannot judge refuses
        return f"its rules could not be checked ({type(e).__name__})"


def _ruled_places(tool_name, tool_input, kind) -> list[str]:
    """What the rules judge of a call by a tool known here: for a file tool the
    file it names, not its other words (a page range, a cell's id)."""
    if tool_name in _LOOKS_ITSELF:
        return []
    places = _places(tool_name, tool_input)     # raises on one that is not text
    if kind not in ("read", "write"):
        return places
    out: list[str] = []

    def walk(value, key) -> None:
        if isinstance(value, dict):
            for k, v in value.items():
                walk(v, k)
        elif isinstance(value, (list, tuple)):
            for v in value:
                walk(v, key)
        elif key in PLACE_KEYS and value:
            out.append(_tilde(value))
    walk(tool_input, None)
    return out


def _named_places(tool_input) -> list[str]:
    """For a tool of Claude Code's that is not known here: what it names that
    could only be a place, by its key or by how it starts."""
    out = []
    for key, v in tool_input.items() if isinstance(tool_input, dict) else ():
        for one in v if isinstance(v, (list, tuple)) else (v,):
            if isinstance(one, str) and 0 < len(one) <= _PLACE_MAX and "\n" not in one and (
                    key in PLACE_KEYS or re.search("file|path", str(key), re.IGNORECASE)
                    or one.startswith(("/", "~/", "file:"))):
                out += dict.fromkeys((one, _file_url_path(one) or one))
    return out


def shared_refusal(tool_name, tool_input, cwd=None) -> str:
    """Why the shared "never touch" list refuses a voice agent this call; ""
    when it does not. An empty list changes nothing."""
    try:
        kind = _RULE_KINDS.get(tool_name)
        if kind == "note" or not isinstance(tool_input, dict):
            return ""                       # refused later as unreadable
        commands = _shell_commands(tool_name, tool_input) if kind is None else None
        others = [] if kind or commands or tool_name in NO_EFFECT \
            or str(tool_name).startswith("mcp__") else _named_places(tool_input)
        if not (kind or commands or others):
            return ""
        from runtime import Config
        never, why = Config().never_touch()
        if why:
            return f"the shared “Never touch” list can't be used ({why})"
        if not never:
            return ""
        import apprules
        _as_the_module()
        for cmd in commands or ():
            why = _listed_command(cmd, cwd, never)
            if why:
                return why
        if commands:
            return ""
        places = _ruled_places(tool_name, tool_input, kind) if kind else others
        for folder in _here(cwd):
            why = apprules.judge([{"paths.never": never}], kind or "read", places,
                                 apprules.Ctx({"id": ""}, folder, tool_name, tool_input,
                                              suggests=True))
            if why:
                return why
        return ""
    except _Unjudged as e:
        return f"{e}, so the shared “Never touch” list cannot be applied"
    except Exception as e:  # noqa: BLE001 -- a check that cannot judge refuses
        return f"the shared “Never touch” list could not be checked ({type(e).__name__})"


#: Programs that go through a folder and everything under it, with how each is
#: told to look in hidden folders (None: it always does) and how deep to go.
#: grep and ls only with a flag for it.
_BROAD = {"find": (None, ("-maxdepth",)), "grep": (None, ()),
          "rg": (("--hidden", "-.", "-uu", "-uuu"), ("-d", "--max-depth", "--maxdepth")),
          "fd": (("--hidden", "-H", "-u", "-uu"), ("-d", "--max-depth")),
          "tree": (("-a",), ("-L",)), "ls": (("-a", "-A", "--all", "--almost-all"), ()),
          "ag": (("--hidden", "-u"), ("--depth",)), "ack": (None, ())}
#: Those whose first plain word is a pattern.
_PATTERN_FIRST = ("grep", "rg", "fd", "ag", "ack")
_BROAD_NAMES = {"egrep": "grep", "fgrep": "grep", "zgrep": "grep", "fdfind": "fd", "ripgrep": "rg"}


def _has_flag(words, flags) -> bool:
    """Whether one of `flags` is among a command's words, one-letter ones also
    among several written together (`-laR`)."""
    return any(w == f or len(f) == 2 and re.fullmatch(r"-[A-Za-z.]+", w) and f[1] in w[1:]
               for w in words for f in flags)


def _after_pattern(args: list[str]) -> list[str]:
    """The arguments of a grep or its like without the one it looks for: the
    first plain word, unless a flag gives that."""
    if any(w.startswith(("-e", "-f", "--regexp", "--file")) for w in args):
        return args
    first = next((i for i, w in enumerate(args) if not w.startswith("-")
                  and args[i - 1:i] not in (["--search-path"], ["--base-directory"])), None)
    return args if first is None else args[:first] + args[first + 1:]


def _broad_search(tool_name, tool_input, cwd=None) -> str:
    """Why this shell command would go through Agent Voice's private files by
    accident: a search or a listing of everything under a folder that holds
    them, which names none of them. "" when it would not, or none is seen.

    To stop accidents, no more (the person's decision, 2026-12-27): the plain
    programs with a plain folder, or the one it runs in. Not seen: a folder in a
    variable or a pattern, a script, another program, `cp -r` and `tar`."""
    try:
        for cmd in _shell_commands(tool_name, tool_input) or ():
            here = _here(cwd)
            for c in shell_reader.read(cmd):
                words = _carried(c.words) or c.words
                if not words:
                    continue
                if words[0] in ("cd", "pushd"):
                    to = next((w for w in words[1:] if not w.startswith("-")), "~")
                    here = [os.path.join(h, os.path.expanduser(to)) for h in here]
                    continue
                name = os.path.basename(words[0])
                name = _BROAD_NAMES.get(name, name)
                if name not in _BROAD \
                        or name == "grep" and not _has_flag(words, ("-r", "-R", "--recursive")) \
                        or name == "ls" and not _has_flag(words, ("-R", "--recursive")):
                    continue
                hidden, depths = _BROAD[name]
                deep = next((int(words[i + 1]) for i, w in enumerate(words[:-1])
                             if w in depths and words[i + 1].isdigit()), None)
                args = _after_pattern(words[1:]) if name in _PATTERN_FIRST else words[1:]
                named = [p for w in args if not w.startswith("-") and shell_reader.HOLE not in w
                         for h in here for p in [os.path.join(h, os.path.expanduser(w))]
                         if os.path.exists(p)]
                for folder in named or here:
                    for private in (*_stores(), _trash(), _tool_key()):
                        real, at = os.path.realpath(private), os.path.realpath(folder)
                        if not os.path.lexists(real) or not _in_folder(real, Path(at)):
                            continue
                        way = os.path.relpath(real, at).split("/")
                        if (deep is None or len(way) <= deep) and (
                                hidden is None or _has_flag(words, hidden)
                                or not any(x.startswith(".") and x != "." for x in way)):
                            return (f"this goes through everything under {at[:200]}, and Agent Voice's "
                                    "private files are in there")
        return ""
    except Exception:  # noqa: BLE001 -- a help against accidents, not a guard
        return ""


#: What runs the text it is given as an argument, or on its input.
_RUNS_CODE = re.compile(r"(?:ba|da|z|k|fi|a)?sh|eval|source|xargs|ssh|su|awk|(?:python|pypy|node|deno|bun|perl|ruby|"
                        r"lua|php)[\d.]*")


_STANDARD_STREAM = re.compile(r"/dev/(?:stdin|stdout|stderr|fd/\d+)")


def _roundabout(word: str, at: str) -> bool:
    """Whether a word of a command that the rules couldn't judge may be a way
    round them: a path through a link and `..`, or through a process's own
    handles. Not one of the standard streams, not a word with no folder in it,
    and not one with a name too long for any file to have."""
    import apprules
    return ("/" in word or bool(apprules._HANDLES.search(at))) \
        and not _STANDARD_STREAM.fullmatch(at) \
        and all(len(name.encode("utf-8", "replace")) <= 255 for name in at.split("/"))


def _listed_command(cmd: str, cwd, never: list[str]) -> str:
    """Why this shell command names a listed place, "" when none is seen to: a
    reading of its words, as every check of a command here is. One that hides
    what it opens gets past it, and the Communal page says so."""
    if not never:
        return ""
    import apprules
    judge = apprules.Judge([{"paths.never": never}], apprules.Ctx({"id": ""}, "/", ""))
    words, wild = {}, True
    bare = _norm_slashes(_command_forms(cmd)[2])
    try:
        read = shell_reader.read(cmd)
        wild = any(shell_reader.HOLE in w for c in read for w in (*c.words, *c.targets))
        for c in read:
            args = _carried(c.words) or c.words
            name = shell_reader._base(args[0]) if args else ""
            if _BROAD_NAMES.get(name, name) in _PATTERN_FIRST:
                args = [args[0], *_after_pattern(args[1:])]
            for w in (*args, *c.targets):
                if shell_reader.HOLE in w:
                    # What comes after is not known; the folder before it is.
                    w = w[:w.index(shell_reader.HOLE)].rpartition("/")[0]
                words[w] = None
                if len(w.split()) == 1:     # docker's -v ./x:/y, curl's -F f=@x;type=y
                    words.update(dict.fromkeys(re.split("[:;,]", w)))
            # A command or code handed to what runs it: every word of it.
            if _RUNS_CODE.fullmatch(name):
                for text in (*args[1:], *c.texts):
                    words.update(dict.fromkeys(re.split(r"[\s\"'`()\[\]{},;|&<>=]+", text)))
                    words.update(dict.fromkeys(re.split(r"[\"'`()\n]", text)))
        # Its plain words are all there by now; what is left is what holds a slash.
        words.update(dict.fromkeys(w for chunk in bare.split() for w in _SHELL_BREAKS.split(chunk)
                                   if "/" in w or w.startswith("~") or wild and _GLOB_CHARS.search(w)))
    except (shell_reader.Unread, RecursionError):
        words.update(dict.fromkeys(w for chunk in bare.split() for w in _SHELL_BREAKS.split(chunk)))
    bases = list(_here(cwd))
    for m in _CD.finditer(bare):
        try:
            bases = list(dict.fromkeys(bases + [os.path.normpath(t) for t in
                                                _shell_expand(m.group(1), bases)]))
        except _Unjudged:
            continue
        if len(bases) > _EXPAND_MOST:
            return "its `cd`s name too many folders to check"
    for word in words:
        # --file=~/x, curl's @x and its file://
        for one in dict.fromkeys(w for x in (word, word.partition("=")[2])
                                 for w in (x, x.lstrip("@"), _file_url_path(x) or "")):
            if one == "*" and not wild:
                continue                    # quoted: a sum, or a pattern
            if not one or one.startswith("-") or len(one) > _PLACE_MAX or "\0" in one:
                continue
            try:
                alternatives = _braces(one)
            except _Unjudged:
                alternatives = [one]
            for alt in alternatives:
                if judge.names(re.sub(r"^\$(?:HOME\b|\{HOME\})", "~", alt), bases):
                    return f"{apprules.LISTED} ({one[:120]})"
                try:
                    places = _shell_expand(alt, bases)
                except _Unjudged:
                    continue
                for at in places:
                    why = judge("list", [at])
                    if why and (why in (apprules.LISTED, apprules.SLOW) or _roundabout(alt, at)):
                        return f"{why} ({one[:120]})"
    return ""


def _ruled_denial(why: str) -> tuple[str, str]:
    return "deny", f"{RULED}: {why}. Nothing was run."


def _excluded_denial(why: str) -> tuple[str, str]:
    return "deny", f"{EXCLUDED}: {why}"


# --- what a called application agent never reaches (NCO fix round 1) ----------------
#
# A session another agent asked for makes no call to another agent and reads
# no saved chats (no chains, G1 items 9 and 16). Its crew server offers none
# of those tools and the daemon refuses them, but a plain Read of a saved
# chat, another agent's notes or the crew's inboxes was free at Trusted: the
# secrets rule and the foreign-folder and saved-chat questions ask only below
# Trusted, and the agent-voice exclusion applies only to a manifest with
# excludedPaths. So, for every session whose caller is an agent (never the
# person's own), at every level and whatever its manifest declares: any tool
# whose input names a place in the saved chats, another agent's folder or
# the crew folders (_crew_dirs) is refused, and so is a search (Glob, Grep)
# rooted at or above one of them -- whatever its filters, since a glob can
# outrank an ignore rule. Judged where the path ends up, links followed, and
# against the folder the tool runs in as well as this process's. Every text
# argument is judged as a place but what a tool writes or searches for
# (PLACE_ARGS, TEXT_ARGS), so a tool not listed is judged by all of its; a
# place argument that is not text refuses. A search is judged by its root
# and by the fixed part of every pattern its glob stands for (braces
# expanded, `~` and `..` resolved), and a `..` after a wildcard refuses
# (NCO fix round 2). Since HPA: braces are expanded only as ripgrep reads
# them (a backslash, or a brace that does not pair, refuses), a place
# longer than PATH_MAX refuses rather than being skipped, and so does a
# place argument that is not text at any depth. A shell
# command cannot be judged by path: for a caller it is refused when
# undeclared and a card every time when declared, carrying the crew note
# when it names Agent Voice or the runtime folder (_caller_shell_note).

#: The start of every such refusal.
OUT_OF_REACH = "out of reach"
#: Tools whose `path` is the root of a search rather than one file.
SEARCHES = {"Glob", "Grep"}
#: What ends the fixed part of a glob: a wildcard, a class, braces, an
#: extended pattern's "(".
_GLOB_CHARS = re.compile(r"[*?\[{]|[!+@]\(")
#: For each tool APP_BUILTINS gives (adapters/claude_code.py), the
#: arguments that name a file or folder, which must be text when present,
#: and those that are free text and never a place (what is written, what is
#: searched for). Every other text argument, at any depth -- one Claude Code
#: does not send today, an edit's own `file_path` -- is judged as a place,
#: and so is every text argument of a tool not listed here.
PLACE_ARGS = {"Read": ("file_path",), "Write": ("file_path",), "Edit": ("file_path",),
              "MultiEdit": ("file_path",), "NotebookRead": ("notebook_path",),
              "NotebookEdit": ("notebook_path",), "Glob": ("path", "pattern"),
              "Grep": ("path", "glob")}
TEXT_ARGS = {"Write": ("content",), "Edit": ("old_string", "new_string"),
             "MultiEdit": ("old_string", "new_string"), "NotebookEdit": ("new_source",),
             "Grep": ("pattern",), CREW_PREFIX + "notes_write": ("text",),
             CREW_PREFIX + "notes_append": ("text",),
             APP_PREFIX + "index_search": ("words",),
             APP_PREFIX + "ask_app": ("question", "context"),
             # What it proposes for its own settings: paths it may name there and
             # that nothing opens; the daemon holds them to its settings page.
             APP_PREFIX + "settings_propose": ("values",)}
#: Arguments that name an agent, by its id, when they are exactly one: judged as
#: a place, `file-agent` is a name inside the agent's own working folder, which
#: is Agent Voice's and excluded, so no agent with excluded paths could ask
#: another. The daemon holds the id to the manifest's `asks`. Anything else in
#: such an argument is judged as every other text is.
NAME_ARGS = {APP_PREFIX + "ask_app": ("to",)}
_AGENT_NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,47}")
#: The watch tools' names, for the same reason: "session", "build" and a watch's id
#: were read as files in the agent's own folder, so none with excluded paths
#: could watch anything. What each kind of watch takes `which` for: a file's
#: path, or part of a title, a process's name. The daemon opens nothing by
#: the last (appwatch.resolve), and judges a chat by its folder itself.
_WATCH_ID = re.compile(r"w[0-9a-f]{8}")
_WATCH_KINDS = ("session", "program", "window")
_WATCH_WORDS = ("says_error", "says_finished", "says_answer")
#: What makes a text more than a plain name: then it is judged as a place.
_PATHLIKE = re.compile(r"[/\\$]|\A\s*[~.]|[^\S ]|[\x00-\x1f\x7f-\x9f]")
#: Argument names that name a place whatever the tool (HPA): at any depth,
#: one of these, or one of the tool's PLACE_ARGS, that is not plain text
#: refuses, as a top-level one always did -- `{"edits": [{"file_path": 7}]}`
#: is not skipped. Never one of the tool's TEXT_ARGS.
PLACE_KEYS = ("file_path", "notebook_path", "path")
#: More than this many text arguments, or nesting deeper, or more values
#: in all, is not judged: refused.
_MAX_ARGS, _MAX_DEPTH, _MAX_NODES = 512, 12, 4096
#: The longest place judged (PATH_MAX). A longer one is refused, never
#: skipped (HPA): the kernel opens no path that long, so only a tool that
#: first tidies it (`./././…` down to a protected folder) could open it,
#: and what that tool would open is not what would be judged.
_PLACE_MAX = 4096
#: The patterns one brace-expanded glob may stand for before it is refused,
#: and how deeply its braces may nest.
_MAX_ALTERNATIVES, _MAX_BRACE_DEPTH = 256, 32


class _Unjudged(Exception):
    """A call whose places cannot be read; its message says why, in words."""


def _reach_dirs() -> list[Path]:
    """The places a called agent never reaches: the saved chats, the agents'
    folders (its own excepted, by _foreign), the notes shared with some of
    them, the plugin copies of their
    skills, the crew folders, and (FXA 1) every agent program's own record
    of conversations (_transcript_stores), which holds the same chats.
    Raises when those records' homes cannot be read."""
    return [DATA_DIR / "chats", AGENTS_DIR, DATA_DIR / "agent-plugins",
            COMMUNAL_DIR / "shared-notes", *_crew_dirs(),
            *_transcript_stores()]


#: How a refusal names the agent programs' own records of conversations.
TRANSCRIPTS_SAID = "the agent programs' own records of conversations"


def _plugin_copy_not_mine(p: Path) -> bool:
    """True when the resolved `p` is the skill-copies folder itself or in a
    copy that is not this agent's own ("<its id>-<20 hex>"). Judged here on
    its own, beside _foreign, so a called agent never reaches another's
    skills whatever that check says."""
    plugins = (DATA_DIR / "agent-plugins").resolve()
    if p == plugins:
        return True
    if plugins not in p.parents:
        return False
    owner, _, digest = p.relative_to(plugins).parts[0].rpartition("-")
    return not (owner == (_named() or "main") and len(digest) == 20
                and all(c in "0123456789abcdef" for c in digest))


#: _reach_kind could not look: a refusal, but not one for where the place is.
REACH_UNSURE = "a place that cannot be told apart from Agent Voice's crew folders"
TRANSCRIPTS_UNSURE = f"a place that cannot be told apart from {TRANSCRIPTS_SAID}, which can't be listed now"


def _reach_kind(path: str) -> str:
    """Which of them `path` is in, in words ("" when none). Unsure is in."""
    try:
        if _saved_chat(path):
            return "the saved chats"
        r = _resolved(path)
        if _plugin_copy_not_mine(r):
            return "another agent's skills"
        if _foreign(path):
            return "another agent's folder"
        if any(_under(r, d) for d in _crew_dirs()):
            return "the crew folders, where agents pass work and messages"
        if _transcript(path):
            # Yes, or unsure: only the words tell which.
            try:
                sure = any(_under(r, d) for d in _transcript_stores())
            except (OSError, ValueError, RuntimeError):
                sure = False
            return TRANSCRIPTS_SAID if sure else TRANSCRIPTS_UNSURE
        return ""
    except (OSError, ValueError, RuntimeError):
        return REACH_UNSURE


def _holds_reach(path: str) -> str:
    """Which of them lies at or below the folder `path` (a search's root), in
    words; "" when none. Unsure is yes."""
    try:
        r = _resolved(path)
        stores = set(_transcript_stores())
        for d in _reach_dirs():
            dr = d.resolve()
            if r == dr or r in dr.parents:
                return ("the saved chats" if d == DATA_DIR / "chats" else
                        "the notes shared with some agents" if d == COMMUNAL_DIR / "shared-notes" else
                        "the crew folders" if d in _crew_dirs() else
                        TRANSCRIPTS_SAID if d in stores else "other agents' folders")
        return ""
    except (OSError, ValueError, RuntimeError):
        return "a folder that cannot be checked"


def _braces(pattern: str) -> list[str]:
    """Every pattern `pattern`'s braces stand for, expanded as the search
    itself reads them (ripgrep's globset, which Claude Code's Glob and Grep
    hand the pattern to; ripgrep 16 here): `{a,b}` and nested groups are
    alternatives, and an alternative may hold a `/`; a brace or comma inside
    a `[...]` class is a literal character; a comma outside braces is a
    literal comma. So a brace cannot hide an absolute or climbing
    alternative, and nothing the search reads literally is expanded (HPA).

    Refused, never guessed at: a backslash (ripgrep's escape) in a pattern
    that also holds a brace or a `..` segment, or one that ends the pattern
    (round 1: a backslash elsewhere, `\\[draft\\]*.svg`, is judged by
    _glob_bases both as ripgrep reads it and as written); a brace that does
    not close or was never opened, and a class that does not close (ripgrep
    refuses such a pattern too); nesting past _MAX_BRACE_DEPTH; more than
    _MAX_ALTERNATIVES patterns."""
    if "\\" in pattern:
        if "{" in pattern or "}" in pattern or pattern.endswith("\\") \
                or ".." in re.sub(r"\\(.)", r"\1", pattern).split("/"):
            raise _Unjudged("its pattern holds a backslash beside a brace or a `..`, which "
                            "this check does not expand")
        return [pattern]
    n = len(pattern)

    def grown(outs: list[str], piece: list[str]) -> list[str]:
        if len(outs) * len(piece) > _MAX_ALTERNATIVES:
            raise _Unjudged("its pattern stands for too many patterns to check")
        return [a + b for a in outs for b in piece]

    def seq(i: int, depth: int) -> tuple[list[str], int, str]:
        """The alternatives from `i` to the end of the pattern (depth 0), or
        to the `,` or `}` that ends this alternative of a group; with the
        index after it and the character that ended it ("" at the end)."""
        outs, lit = [""], []            # lit: literal text not yet joined on
        while i < n:
            c = pattern[i]
            if c == "[":
                j = i + 1
                if j < n and pattern[j] in "!^":
                    j += 1
                if j < n and pattern[j] == "]":
                    j += 1
                k = pattern.find("]", j)
                if k < 0:
                    raise _Unjudged("its pattern has a [ that does not close")
                lit.append(pattern[i:k + 1])
                i = k + 1
            elif c == "{":
                if depth >= _MAX_BRACE_DEPTH:
                    raise _Unjudged("its pattern nests braces too deeply to check")
                outs, lit = grown(outs, ["".join(lit)]), []
                alts, i, end = [], i + 1, ","
                while end == ",":
                    got, i, end = seq(i, depth + 1)
                    if len(alts) + len(got) > _MAX_ALTERNATIVES:
                        raise _Unjudged("its pattern stands for too many patterns to check")
                    alts.extend(got)
                outs = grown(outs, alts)
            elif c in ",}" and depth:
                return grown(outs, ["".join(lit)]), i + 1, c
            elif c == "}":
                raise _Unjudged("its pattern has a } that was never opened")
            else:
                lit.append(c)
                i += 1
        if depth:
            raise _Unjudged("its pattern has a { that does not close")
        return grown(outs, ["".join(lit)]), i, ""

    return seq(0, 0)[0]


#: An unescaped wildcard in one segment of a pattern ripgrep reads with `\`
#: as its escape.
_GLOB_CHARS_ESCAPED = re.compile(r"(?<!\\)(?:\\\\)*(?:[*?\[{]|[!+@]\()")


def _fixed_part(full: str, escapes: bool) -> str:
    """The fixed part of the absolute or rooted pattern `full`: its
    segments before the first that holds a wildcard. With `escapes`, as
    ripgrep reads it -- `\\x` is the character x, never a wildcard, and a
    fixed segment is taken with its escapes undone. A `..` (or what could
    match one) after a wildcard climbs out of any fixed part: refused."""
    wildcard = _GLOB_CHARS_ESCAPED if escapes else _GLOB_CHARS
    fixed, wild = [], False
    for part in full.split("/"):
        if not wild and not wildcard.search(part):
            fixed.append(re.sub(r"\\(.)", r"\1", part) if escapes else part)
            continue
        wild = True
        bare = re.sub(r"\\(.)", r"\1", part) if escapes else part
        if ".." in bare or (bare[:1] in ".[" and fnmatch.fnmatchcase("..", bare)):
            raise _Unjudged("its pattern climbs with .. after a wildcard")
    return "/".join(fixed) or "/"


def _glob_bases(root: str, pattern: str) -> list[str]:
    """The folder each pattern `pattern` stands for starts from: under
    `root` when relative, its own when absolute or `~`/`~/`; the fixed part
    before the first wildcard, `..` and links taken out when it is judged.
    A pattern with a backslash gives two: as ripgrep reads it (escapes
    undone) and as written (Claude Code's Glob cuts its folder at the first
    wildcard character, escaped or not). Refused: a `..` after a wildcard,
    one longer than _PLACE_MAX, and `~name`, which only this check would
    read as someone's home."""
    bases = []
    for alt in _braces(pattern):
        alt = _tilde(alt)
        full = alt if os.path.isabs(alt) else os.path.join(root, alt)
        if len(full) > _PLACE_MAX:
            raise _Unjudged(_TOO_LONG)
        bases.append(_fixed_part(full, False))
        if "\\" in full:
            bases.append(_fixed_part(full, True))
    return bases


#: Why a place longer than _PLACE_MAX is refused.
_TOO_LONG = f"a place it names is longer than {_PLACE_MAX} characters"


def _tilde(path: str) -> str:
    """`path` with a leading `~` or `~/` taken as home, as Claude Code's own
    tools take it. `~name` is refused (round 1): only this check, through
    os.path.expanduser, would read it as that account's home; the tool
    reads a relative name, and the two need not be the same folder."""
    if path == "~" or path.startswith("~/"):
        return str(Path.home()) + path[1:]
    if path.startswith("~"):
        raise _Unjudged("a place it names starts with ~ and a name, which is read as "
                        "someone's home by one reader and as a plain name by another")
    return path


def _search_roots(tool_name: str, tool_input: dict, here: str) -> list[str]:
    """Every folder a search reaches from: its `path` (`here`, the folder it
    runs in, when none; a relative one under `here`), and the fixed part of
    each pattern its Glob `pattern` or Grep `glob` stands for. All are
    judged, and any one refuses; one too long to judge refuses."""
    root = tool_input.get("path")
    if root is not None and not isinstance(root, str):
        raise _Unjudged("its search folder is not text")
    root = os.path.join(here, _tilde(root)) if root else here
    if len(root) > _PLACE_MAX:
        raise _Unjudged(_TOO_LONG)
    roots = [root]
    key = "pattern" if tool_name == "Glob" else "glob"
    pattern = tool_input.get(key)
    if pattern is not None and not isinstance(pattern, str):
        raise _Unjudged(f"its {key} is not text")
    if pattern:
        if len(pattern) > _PLACE_MAX:
            raise _Unjudged(_TOO_LONG)
        roots.extend(_glob_bases(root, pattern))
    return roots


#: What a browser strips from a URL's ends (C0 controls and space) and takes
#: out of it anywhere (tab and newlines), by the WHATWG URL standard.
_URL_ENDS = "".join(chr(c) for c in range(0x21))
_URL_SCHEME = re.compile(r"([A-Za-z][A-Za-z0-9+.-]*):")


def _file_url_path(value: str) -> str | None:
    """The path a browser opens for `value` when it parses as a `file:`
    URL (WHATWG: ends stripped of C0 and space, tab and newlines taken out
    anywhere, the scheme in any case, `\\` read as `/`, a `localhost` or
    empty host, query and fragment cut off, percent escapes undone); None
    when it is not one. A file URL naming another host cannot be judged:
    refused."""
    from urllib.parse import unquote
    url = re.sub(r"[\t\n\r]", "", value.strip(_URL_ENDS))
    m = _URL_SCHEME.match(url)
    if not m or m.group(1).lower() != "file":
        return None
    rest = url[m.end():].replace("\\", "/")
    rest = re.split(r"[?#]", rest, maxsplit=1)[0]
    if rest.startswith("//"):
        host, _, rest = rest[2:].partition("/")
        if host.lower() not in ("", "localhost"):
            raise _Unjudged("it names a file: URL on another machine")
    return unquote("/" + rest.lstrip("/"))


def _watch_names(tool_name: str, tool_input: dict) -> frozenset:
    """The arguments of a call that name a watch, what to watch or what to set,
    and are no places. Only for a call of exactly the known arguments, each of its own type; for any
    other none, and all of it is judged as it stands."""
    if type(tool_input) is not dict:
        return frozenset()
    if tool_name == APP_PREFIX + "watch_stop":
        one = tool_input.get("id")
        return frozenset({"id"} if len(tool_input) == 1 and type(one) is str and _WATCH_ID.fullmatch(one) else ())
    if tool_name == APP_PREFIX + "settings_propose":
        # `values` is what it proposes for its own settings, a path to shut as much as a
        # word of a menu: TEXT_ARGS says so, and it holds one level down as well. The
        # daemon holds each to the settings file, opens none, and the person answers.
        if not {*tool_input} <= {"values", "item"} or type(tool_input.get("values")) is not dict:
            return frozenset()
        one = tool_input.get("item", "w00000000")
        return frozenset({"values", "item"} if type(one) is str and _WATCH_ID.fullmatch(one) else ())
    if tool_name != APP_PREFIX + "watch_add" or not {*tool_input} <= {"kind", "which", *_WATCH_WORDS}:
        return frozenset()
    kind, which = tool_input.get("kind"), tool_input.get("which", "")
    said = {k: tool_input[k] for k in _WATCH_WORDS if k in tool_input}
    if type(which) is not str or not all(type(v) is list and len(v) <= 6 and all(type(w) is str for w in v)
                                         for v in said.values()):
        return frozenset()
    if kind == "file":
        return frozenset({"kind"})
    if type(kind) is not str or kind not in _WATCH_KINDS:
        return frozenset()

    def plain(text) -> bool:
        return len(text) <= _PLACE_MAX and not _PATHLIKE.search(text) and _file_url_path(text) is None
    return frozenset({"kind"} | ({"which"} if plain(which) else set())
                     | {k for k, v in said.items() if all(map(plain, v))})


def _places(tool_name: str, tool_input: dict) -> list[str]:
    """Every text argument of this call that could name a place (see
    PLACE_ARGS), a `file:` URL as the path a browser would open too, but for a
    file tool, which opens none. Refused
    (HPA), never skipped: a place argument -- one of the tool's PLACE_ARGS
    or PLACE_KEYS, at any depth -- that is present but not plain text; a
    place-shaped argument (those, a `url`, `paths`) longer than _PLACE_MAX
    or starting `~name`; input too large or deep to read. Any other text
    argument is judged as a place too, as written (no `~name` expanded),
    and is skipped when longer than _PLACE_MAX: a command, a prompt, the
    text a browser types (round 1)."""
    # A file tool takes a plain path, as it stands (_odd_path refuses any other).
    addresses = tool_name not in _FILE_TOOLS
    texts = set(TEXT_ARGS.get(tool_name, ()))
    named = PLACE_ARGS.get(tool_name, ())
    searched = set(named) if tool_name in SEARCHES else set()
    names = NAME_ARGS.get(tool_name, ())
    watched = _watch_names(tool_name, tool_input)
    place_keys = (set(named) | set(PLACE_KEYS)) - texts
    shaped = place_keys | {"url", "paths"}
    found: list[str] = []
    visited = [0]

    def walk(value, key, depth):
        visited[0] += 1
        if depth > _MAX_DEPTH or visited[0] > _MAX_NODES:
            raise _Unjudged("its input is too large to check")
        if depth == 1 and key in watched:
            return
        if depth and key in place_keys and not isinstance(value, str):
            raise _Unjudged(f"its {str(key)[:64]} is not text")
        if isinstance(value, dict):
            for k, v in value.items():
                walk(v, k, depth + 1)
        elif isinstance(value, (list, tuple)):
            for v in value:
                walk(v, key, depth + 1)
        elif isinstance(value, str) and value and key not in texts \
                and not (depth == 1 and key in searched) \
                and not (depth == 1 and key in names and _AGENT_NAME.fullmatch(value)):
            if len(value) > _PLACE_MAX:
                if key in shaped:
                    raise _Unjudged(_TOO_LONG)
                return
            url = _file_url_path(value) if addresses else None
            if url is not None:
                found.append(url)           # and as it stands, below
            if key in shaped:
                value = _tilde(value)
            elif value.startswith("~") and not (value == "~" or value.startswith("~/")):
                pass                    # judged as the relative name it is
            else:
                value = _tilde(value)
            if len(found) >= _MAX_ARGS:
                raise _Unjudged("its input is too large to check")
            found.append(value)
    walk(tool_input, None, 0)
    return found


def _forms(path: str) -> list[str]:
    """`path` (absolute, or relative to this process's folder) as written
    and with `.` and `..` taken out lexically, as Node's path.resolve does
    before a tool opens it (round 1): `<link>/../..` climbs from the link
    itself there, and from its target once resolved. Both are judged."""
    tidy = os.path.normpath(os.path.join(os.getcwd(), path))
    return list(dict.fromkeys((path, tidy)))


def reach_refusal(tool_name, tool_input, gate: AppGate, cwd=None) -> str:
    """Why this call by an application agent another agent asked reaches
    what it never may (see above); "" when it does not, and for the person's
    own sessions always. Every failure refuses."""
    try:
        if not isinstance(gate, AppGate) or gate.refusal:
            return "who this application agent is cannot be read"
        if gate.for_person:
            return ""
        if not isinstance(tool_input, dict) or not isinstance(tool_name, str):
            return "this call's input could not be read"
        who = f"{gate.caller} asked for this"
        folders = [None]
        if cwd is not None:
            if not isinstance(cwd, str) or not cwd.startswith("/") or "\0" in cwd:
                return f"{who}, and the folder this tool runs in is not a plain absolute path"
            folders.append(cwd)

        def at(path: str, folder) -> str:
            return path if folder is None or os.path.isabs(path) else os.path.join(folder, path)

        try:
            named = _places(tool_name, tool_input)
            for folder in folders:
                for path in named:
                    for form in _forms(at(path, folder)):
                        kind = _reach_kind(form)
                        if kind:
                            why = f"{who}, and this reaches {kind}"
                            return why if kind in (REACH_UNSURE, TRANSCRIPTS_UNSURE) else _place(why)
                if tool_name in SEARCHES:
                    for base in _search_roots(tool_name, tool_input, folder or os.getcwd()):
                        for form in _forms(base):
                            kind = _reach_kind(form) or _holds_reach(form)
                            if kind:
                                return (f"{who}, and this search's folder holds {kind}; "
                                        "search a folder that holds none of them")
        except _Unjudged as e:
            return f"{who}, and {e}, so where it reaches cannot be checked"
        return ""
    except Exception as e:  # noqa: BLE001 -- a check that cannot judge refuses
        return f"where this call reaches could not be checked ({type(e).__name__})"


def _reach_denial(why: str) -> tuple[str, str]:
    return "deny", (f"{OUT_OF_REACH}: {why}. An application agent another agent asked "
                    "reads no saved chats, no agent program's own record of conversations, "
                    "no other agent's folder and nothing in the crew folders, and changes "
                    "none of them. Nothing was run.")


def _caller_shell_note(tool_name: str, tool_input) -> str:
    """For a shell command a called agent's declared shell would run: the
    crew note when the command names Agent Voice or the runtime folder at
    all (an alias, a variable or a glob for the program or a folder name
    gets past the exact words), else "". The card goes up either way."""
    try:
        runtime = {str(_xdg_runtime()), str(_xdg_runtime().resolve()), "XDG_RUNTIME_DIR",
                   "/run/user/"}
        for cmd in _shell_commands(tool_name, tool_input) or ():
            for form in _command_forms(cmd):
                low = form.casefold()
                if "agentvoice" in low or any(r.casefold() in low for r in runtime):
                    return ("this command could pass work between agents as if you had, "
                            "stepping round the Crew map (it names Agent Voice or its "
                            "runtime folder)")
        return ""
    except Exception:  # noqa: BLE001 -- the card still goes up; say the worst
        return ("this command could pass work between agents as if you had, stepping round "
                "the Crew map (it could not be read)")


def skill_refusal(tool_name, tool_input, gate: AppGate) -> str:
    """Why an application agent may not load this skill (NCO fix round 1;
    SK): a Skill call naming anything but a skill its approved manifest
    names, as its CLI spells it for that skill's source -- an own or
    installed one and Agent Voice's own as `agentvoice:NAME` (its plugin
    folder), one built into the program by its bare name -- is refused, for
    the person and every caller, at every level. The names are
    appagents.skill_delivery's, made from the manifest as read and hashed
    now for this call (the gate's spec carries names, not sources), the one
    answer the launch and the init check use too. Claude Code's own skills
    and commands start workflows, reviews and other agents; none of the
    others was approved. "" for any other tool; one that passes here is
    loaded with no card (OWN_SKILL's place in decide)."""
    if tool_name != "Skill":
        return ""
    try:
        spec = gate.spec if isinstance(gate, AppGate) and not gate.refusal else None
        skills = spec.get("skills") if isinstance(spec, dict) else None
        if not isinstance(skills, list) or not all(isinstance(x, str) for x in skills):
            return "the skills its manifest gives it cannot be read"
        name = tool_input.get("skill") if isinstance(tool_input, dict) else None
        if not isinstance(name, str) or not name:
            return "the call names no skill"
        if not skills:
            return "its manifest does not name the skill this call asks for"
        launched = spec.get("fingerprint")
        if not isinstance(launched, str) or not launched:
            # Never the manifest approved now in its place: the skills of
            # the approval this process was started under, or none.
            return "the approval it was started under is not known, so neither are its skills"
        import appagents
        agent = gate.cfg.app_agent(_named(), launched=launched)
        if agent is None or [s.name for s in agent.skills] != skills:
            return "the skills its manifest gives it cannot be read now"
        got = appagents.skill_delivery(agent.skills, str(spec.get("agent") or ""))
        if got.problem:
            return f"its skills cannot be given: {got.problem}"
        if name in got.names:
            return ""
        return "its manifest does not name the skill this call asks for"
    except Exception as e:  # noqa: BLE001 -- a check that cannot judge refuses
        return f"which skills its manifest gives it could not be read ({type(e).__name__})"


def plugin_copy_write_refusal(tool_name, tool_input, gate: AppGate, cwd=None) -> str:
    """Why an application agent may not make this call (SK rounds 1, 2): a
    file tool writing, or a shell command naming, the folder its skills are
    copied to (DATA_DIR/agent-plugins), whichever copy -- its own included.
    For the person and every caller, at every level. Fails closed: input
    that is not an object, a file tool (by its name in any case) whose
    destination cannot be told, or a folder to run in that is not a plain
    absolute path, is refused here, never left to a later check. A relative
    destination is judged against `cwd`, the folder the tool runs in, as
    written and resolved. A shell command is matched on its text (the
    folder as written, or its name), so it catches the plain case: the
    launch checks the copy byte for byte before every turn (and the init
    check at launch); see the SK report for what stays open within a turn.
    "" for anything else."""
    if not isinstance(gate, AppGate):
        return ""
    if not isinstance(tool_input, dict) or not isinstance(tool_name, str):
        return "this call's input could not be read, so where it writes cannot be told"
    plugins = DATA_DIR / "agent-plugins"
    canon = {t.lower(): t for t in PATH_SCOPED}.get(tool_name.lower())
    if canon is not None:
        if cwd is not None and (not isinstance(cwd, str) or not cwd.startswith("/")
                                or "\0" in cwd):
            return "the folder this tool runs in is not a plain absolute path"
        target = _edit_target(canon, tool_input)
        if not target or not isinstance(target, str) or "\0" in target:
            return "the file this call writes cannot be told"
        try:
            path = os.path.expanduser(target)
            if not os.path.isabs(path):
                path = os.path.join(cwd or os.getcwd(), path)
            written = Path(os.path.abspath(path))
            if (written == plugins or plugins in written.parents or _under(written, plugins)
                    or any(_under(p, plugins) for p in _ends(path))):
                return f"this writes where its skills are copied ({target[:120]})"
        except (OSError, ValueError, RuntimeError, TypeError):
            return "where this call writes cannot be told"
        return ""
    for cmd in _shell_commands(tool_name, tool_input) or ():
        if "agent-plugins" in cmd or any(sp in cmd for sp in _spellings([plugins])):
            return "this command names the folder its skills are copied to"
    return ""


#: Server prefixes that are Agent Voice's own (or Claude in Chrome's,
#: switched by browserTools): judged by their own rules, never as found.
_OWN_PREFIXES = (DESKTOP_PREFIX, CREW_PREFIX, BROWSER_PREFIX, TOUR_PREFIX, APP_PREFIX)


class _Pinned:
    """An application agent's own tool switches, as its gate read them, in
    the shape tooldetect.switched_on_keys reads (Config.tool_switches gives
    the same for it: its approval's pins and nothing shared), so the
    switches are not read and hashed a second time in one decision."""

    def __init__(self, spec) -> None:
        detected = spec.get("detected") if isinstance(spec, dict) else None
        self._own = dict(detected) if isinstance(detected, dict) else {}

    def tool_switches(self, _agent_id) -> tuple[dict, dict]:
        return dict(self._own), {}


def detected_refusal(tool_name: str, gate=_FRESH) -> str:
    """Why a call to an MCP server that is not Agent Voice's own is refused,
    or "" when its switch is on for this agent (phase M10).

    Claude Code is started with only the servers Agent Voice names
    (--strict-mcp-config): its own, Claude in Chrome, and the ones found on
    this machine that this agent was switched on for, under the name
    tooldetect.server_key gives them. Its process keeps what it started with
    until it is let go, so a switch turned off meanwhile is held here, at the
    call, read fresh. Any other server is one nobody switched on. Settings
    that cannot be read, an agent the settings do not have or now running
    another program, and any failure here switch nothing on.

    An application agent's switches are the pins of its own approval, read
    by its gate (`gate`, fresh when not given) -- never its caller's: the
    caller's tool switches do not limit or widen it (decided). A closed gate
    switches nothing on."""
    if not tool_name.startswith("mcp__") or tool_name.startswith(_OWN_PREFIXES):
        return ""
    if gate is _FRESH:
        gate = _app_gate()
    if gate is not None:
        if gate.refusal:
            return gate.refusal
        try:
            import tooldetect
            keys = tooldetect.switched_on_keys(_Pinned(gate.spec), _named())
        except Exception:
            return "its tool switches cannot be read, so the tools found on this machine are off."
        if tooldetect.tool_server_key(tool_name) in keys:
            return ""
        return ("that tool server is not approved for this application agent "
                "(Application Agents tab).")
    try:
        from runtime import Config
        import tooldetect
        cfg = Config()
        named = _named()
        if named:
            spec = cfg.agent_by_id(named)
            agent = sys.argv[1] if len(sys.argv) > 1 else ""
            if spec is None or spec.get("agent") != agent:
                return "this agent's tool switches cannot be read, so its found tools are off."
        keys = tooldetect.switched_on_keys(cfg, named)
    except Exception:
        return "its tool switches cannot be read, so the tools found on this machine are off."
    # Exact, never a prefix: a key never holds "__", so the first one after
    # "mcp__" ends it (tooldetect.server_key; Codex review of M10).
    if tooldetect.tool_server_key(tool_name) in keys:
        return ""
    return ("that tool server is switched off for this agent in Agent Voice "
            "(Agents, its Tools & skills tab).")


def _named() -> str:
    """The id of the extra agent this hook guards, or "" for the main one."""
    return sys.argv[2] if len(sys.argv) > 2 else ""


def _label() -> str:
    """What the person calls the agent asking, for the card on screen. Its
    display name, read fresh; the id when it cannot be read. Never decides
    anything: only `_named()` reaches a grant."""
    named = _named()
    try:
        from runtime import Config
        cfg = Config()
        if not named:
            return cfg.main_label()
        spec = cfg.agent_by_id(named)
        return spec["label"] if spec else named
    except Exception:
        return named


def _inside(path: str, root: Path | None) -> bool:
    """True when `path` resolves to something under `root`.

    Resolved on both sides, because the whole point is to answer "is this in
    the project", and `~/project/../../etc/passwd` is not, however it is
    spelled.

    `resolve()` without `strict` is what does it: it resolves every symlink it
    can and leaves the rest of the path alone, so a file that does not exist
    yet is still judged -- Write creates files -- and so is a *dangling*
    symlink. Testing `exists()` first and resolving only the parent used to
    miss exactly that: `exists()` follows links, so a link whose target was
    not there yet counted as "does not exist", and `notes.txt ->
    ~/.config/systemd/user/evil.service` was judged to be inside the project.
    Both readings of the path (_ends) have to be inside.
    """
    if not path or root is None:
        return False
    try:
        return all(p == root or root in p.parents for p in _ends(path))
    except (OSError, RuntimeError, ValueError):
        return False


def _resolved(path: str) -> Path:
    """`path` with symlinks and `..` taken out, or something harmless-looking
    that `_sensitive` will still judge rather than crash on."""
    try:
        return Path(path).expanduser().resolve()
    except (OSError, RuntimeError, ValueError):
        return Path("/.ssh/unparseable")


def _ends(path: str) -> list[Path]:
    """Where `path` leads, read both ways: links followed before `..`, as
    the kernel does, and `..` taken out of the text first, as Claude Code
    does before it opens a file. They differ for `link/../name`, where
    `link` leads to a folder elsewhere: judged only the first way, `name`
    could be a link to a private key and be read with no card. A guard
    takes either as enough to ask; "inside" needs both. One entry when the
    path has no `..`. _forms is the same for a place whose `~` is already
    expanded, unresolved.

    A relative path is judged from this process's folder and from the one
    Claude Code says the tool runs in (_CWD_SEEN): the two differ when that
    folder is gone and the hook is started somewhere else."""
    ends = [_resolved(path)]
    try:
        full = os.path.expanduser(path)
        if not os.path.isabs(full):
            full = os.path.join(os.getcwd(), full)
            for folder in _here(_CWD_SEEN)[1:]:
                there = os.path.join(folder, os.path.expanduser(path))
                ends.append(_resolved(there))
                if ".." in there.split("/"):
                    ends.append(_resolved(os.path.normpath(there)))
        if ".." in full.split("/"):
            ends.append(_resolved(os.path.normpath(full)))
    except (OSError, RuntimeError, ValueError):
        ends.append(Path("/.ssh/unparseable"))
    return list(dict.fromkeys(ends))


def _edit_target(tool_name: str, tool_input: dict) -> str:
    """The one file an edit tool will write, or "" when that is not plain.

    The tool's own field: `notebook_path` for NotebookEdit, `file_path` for
    the rest. A value that is not a string, or a second path field naming a
    different file, is not plain, and "" sends it to the question -- a
    harmless `file_path` beside the real `notebook_path` used to be the one
    judged, and an integer became a relative name inside the project.
    """
    own = "notebook_path" if tool_name == "NotebookEdit" else "file_path"
    other = "file_path" if own == "notebook_path" else "notebook_path"
    target = tool_input.get(own)
    if not isinstance(target, str) or not target:
        return ""
    second = tool_input.get(other)
    if second is not None and second != target:
        return ""
    return target


def _paths_in(tool_input: dict) -> list[str]:
    """Every value in a tool's input that names a place on disk."""
    keys = ("file_path", "notebook_path", "path", "pattern", "glob")
    return [str(tool_input[k]) for k in keys
            if isinstance(tool_input.get(k), str) and tool_input[k]]


def _key_path(path: str) -> bool:
    """True when `path` is the fingerprint key (_tool_key), as written or
    resolved. Unsure means yes."""
    try:
        key = _tool_key()
        written = Path(os.path.normpath(os.path.abspath(os.path.expanduser(path))))
        return written == Path(os.path.normpath(key)) or any(_under(p, key) for p in _ends(path))
    except (OSError, ValueError, RuntimeError):
        return True


def _is_secret(path: str) -> bool:
    """True when reading `path` is worth a question however read-only it is."""
    return _key_path(path) or any(_secret_end(p) for p in _ends(path))


def _secret_end(p: Path) -> bool:
    """_is_secret, for one resolved reading of a path (_ends)."""
    text = str(p) + "/"
    if any(frag in text for frag in SECRETS):
        return True
    if p.name in SECRET_NAMES or p.suffix in SECRET_SUFFIXES:
        return True
    # The agents' messages, calls and who-works-for-whom (Phase 16), and the
    # questions on screen: another agent's business, asked about below
    # Trusted like any credential (Codex review of 8dcea3c).
    for private in (RUNTIME_DIR / "crew", PENDING):
        if _under(p, private):
            return True
    return p.name.startswith(".env")


#: Tools that return the *contents* of files they were never asked for by
#: name. Glob is deliberately absent: it returns paths, and that
#: `credentials.json` exists is a far smaller thing than what is inside it.
CONTENT_SEARCH = {"Grep"}

#: Caps on the pre-search. A repository with a million files must not hold
#: the hook open, and a search that cannot be enumerated inside them is
#: answered by asking rather than by assuming it is clean.
SEARCH_FILE_CAP = 20_000
#: One budget for the whole question, not one per strategy. Three five second
#: timeouts in a row meant a Grep of $HOME sat for 23 seconds inside a hook
#: that blocks the tool -- measured, and the agent simply looks hung.
SEARCH_BUDGET_S = 2.0


def _searchable(root: str, glob: str | None = None) -> list[str] | None:
    """Every file a content search under `root` would actually read.

    `rg --files` rather than a walk, because it applies the same ignore
    rules the search itself will: a `.env` listed in .gitignore cannot come
    back in results, so asking about it would be a prompt about nothing --
    and a guard that fires when it need not is how people learn to click
    through guards that matter.

    None when the question cannot be answered inside the caps. The caller
    asks in that case; "could not tell" is not "nothing there".

    With the search's own `glob`, ripgrep is given it too: a glob that names
    a file outranks the .gitignore that hides it, so the ignored `.env` the
    plain listing leaves out is what `glob: ".env"` searches, and ripgrep
    lists it then. git cannot answer that, so it is skipped for it.

    Asked the way Claude Code runs the search (recorded,
    tests/fixtures/search/): from inside the folder, and the glob taken
    apart as it does it (grep_globs). Handed over whole, `*.none,.env` is
    one glob that matches nothing, so the listing was empty and the search
    was let through while the real one read the .env; and from outside,
    `sub/.env` matches nothing either.
    """
    if not os.path.isdir(root):
        return [root] if os.path.lexists(root) else []
    globs = grep_globs(glob) if glob else []
    deadline = time.time() + SEARCH_BUDGET_S

    def left() -> float:
        return deadline - time.time()

    try:
        # --hidden, because rg skips dotfiles by default and almost everything
        # on the protected list is one: .ssh, .aws, .gnupg, .env. Without it
        # this looked like it worked and saw none of them. Ignore rules still
        # apply with it, so an ignored .env is still not a prompt.
        argv = ["rg", "--files", "--null", "--hidden", "--no-follow"]
        for piece in globs:
            argv += ["--glob", piece]
        proc = subprocess.run(argv + ["--", "."], cwd=root,
                              capture_output=True, timeout=max(left(), 0.1))
        # rg exits 1 for "no files", a real answer, and 2 for trouble: a
        # folder this user may not read is one the search cannot read either.
        trouble = [ln for ln in proc.stderr.splitlines()
                   if ln.strip() and not ln.endswith(b"Permission denied (os error 13)")]
        if proc.returncode in (0, 1) or proc.returncode == 2 and proc.stderr and not trouble:
            files = [os.path.normpath(os.path.join(root, os.fsdecode(n)))
                     for n in proc.stdout.split(b"\0") if n]
            return None if len(files) > SEARCH_FILE_CAP else files
        # Any other trouble, such as a glob it cannot read. The walk sees more
        # than any search would; git below could see less.
        return _walk(root, deadline, bool(globs))
    except subprocess.SubprocessError:
        return None                         # too slow: could not tell
    except (OSError, ValueError):
        pass

    if globs:
        return _walk(root, deadline, True)

    # Second choice, and it answers the same question: tracked files plus
    # untracked ones git is not ignoring, which is the set rg would have
    # searched. Without this the walk below sees everything a .gitignore
    # hides -- and on this repository that is bench/.venv, whose certifi
    # ships a cacert.pem: a public CA bundle matching the `.pem` rule, so
    # every search prompted about a credential that is nothing of the kind.
    try:
        proc = subprocess.run(
            # `-c core.fsmonitor=`: git reads that key from the repository's
            # own .git/config and *executes* it. So enumerating a project was
            # running code the project carried -- as the session user, before
            # anything was asked, at every level including `ask`. The guard
            # whose job is deciding whether something may run, running it.
            #
            # .git/config is not fetched by `git clone`, but it travels in a
            # tarball, a zip, or a copied directory, which is what makes an
            # imported or shared project the case that matters. Reported
            # against a272d79 by a marketplace reviewer as a static trace;
            # reproduced here before fixing, and `git describe` in
            # paths.build_id turned out to have the same shape.
            #
            # `--no-optional-locks` because a guard inspecting a repository
            # has no business writing to its index.
            ["git", "-c", "core.fsmonitor=", "--no-optional-locks",
             "-C", root, "ls-files", "--cached", "--others",
             "--exclude-standard", "-z"],
            capture_output=True, text=True, timeout=max(left(), 0.1))
        if proc.returncode == 0:
            names = [n for n in proc.stdout.split("\0") if n]
            if len(names) > SEARCH_FILE_CAP:
                return None
            # Where git's answer can be shorter than ripgrep's, not this
            # one: a repository inside this one is listed as a folder, an
            # ignored folder searched by name as empty, and a .ignore or
            # .rgignore can bring back what .gitignore leaves out.
            here = Path(root)
            holds = {root, *map(str, here.parents),
                     *(os.path.join(root, str(p)) for n in names for p in Path(n).parents)}
            if names and not any(n.endswith("/") or os.path.isdir(os.path.join(root, n))
                                 for n in names) \
                    and not any(os.path.lexists(os.path.join(d, f)) for d in holds
                                for f in (".ignore", ".rgignore")):
                return [os.path.join(root, n) for n in names]
    except (OSError, subprocess.SubprocessError):
        pass

    return _walk(root, deadline)


def _walk(root: str, deadline: float, git: bool = False) -> list[str] | None:
    """The same question without ripgrep, and answered more cautiously.

    Without rg there is nothing to read .gitignore for us, so this sees
    ignored files too and will ask about an ignored .env that could never
    have come back in results. That is the right way round: the alternative
    was returning "cannot tell" whenever rg was absent, which made every
    single search prompt -- a guard nobody can live with is a guard that
    gets switched off.

    `.git` is skipped. It is large, it is most of the walk on any real
    repository, and the credential files this list names live in $HOME
    rather than inside a checkout's object store. Not with `git`: a search
    with a glob of its own can bring it back.
    """
    out: list[str] = []

    def unseen(e: OSError) -> None:
        if not isinstance(e, PermissionError):
            raise e                         # part of the tree went unseen
    try:
        for here, dirs, names in os.walk(root, onerror=unseen):
            if ".git" in dirs and not git:
                dirs.remove(".git")
            for n in names:
                out.append(os.path.join(here, n))
                # Checked per file rather than per directory: one directory
                # holding a million entries is the case that blew the budget.
                if len(out) > SEARCH_FILE_CAP or time.time() > deadline:
                    return None
            if time.time() > deadline:
                return None
    except OSError:
        return None
    return out


def _search_would_read(tool_input: dict, transcripts: bool = False,
                       cwd: str | None = None) -> list[str] | None:
    """Protected files a content search would return the contents of.

    The hole this closes: `_paths_in` judges a tool by its *arguments*, which
    works for a read -- the argument is the file -- and not at all for a
    search, whose arguments are a pattern and a directory while its output is
    whatever lies beneath. So reading credentials.json asked, and grepping
    the folder it sits in did not, for the same bytes. Reported against
    cba1abf by a marketplace reviewer.
    """
    found: list[str] = []
    for here in _here(cwd):
        more = _search_from(here, tool_input, transcripts)
        if more is None:
            return None
        found += [f for f in more if f not in found]
    return found


def _search_from(here: str, tool_input: dict, transcripts: bool) -> list[str] | None:
    """_search_would_read, for a search run in the folder `here`."""
    root = tool_input.get("path")
    root = root if isinstance(root, str) and root else here
    # Spelled as the tool will read it. Handed over verbatim, "~/x" was a
    # directory that does not exist to rg and to the walk, so the pre-search
    # found nothing and the search was allowed -- while the tool itself
    # expanded the tilde and searched the real tree. (`~name` is a plain
    # name to it, so not one to expand here.)
    if root != "~" and not root.startswith("~/"):
        root = os.path.join(here, root)
    # Through a link first, or `..` first: both, since they can differ.
    found: list[str] = []
    for form in dict.fromkeys([str(_resolved(root)),
                               str(_resolved(os.path.normpath(os.path.expanduser(root))))]):
        more = _search_in(form, tool_input, transcripts)
        if more is None:
            return None
        found += more
    return found


def _search_in(root: str, tool_input: dict, transcripts: bool) -> list[str] | None:
    """_search_would_read, for a search of the folder `root`, resolved."""
    glob = tool_input.get("glob")
    glob = glob if isinstance(glob, str) and glob else None
    # A search rooted at the agent folders or anything above them can
    # return another agent's files whatever its filters say (a glob can
    # outrank an ignore rule), so it is asked about without enumerating.
    # Searches that wide -- home, / -- were past the file cap and asked
    # already; the new case is the data folder itself.
    files = _searchable(root, glob) if glob else _searchable(root)
    if files is None:
        return None
    try:
        agents = AGENTS_DIR.resolve()
        if Path(root) == agents or Path(root) in agents.parents:
            return [str(agents)]
        # Likewise the notes only some agents read, while there are any.
        shared = (COMMUNAL_DIR / "shared-notes").resolve()
        if (Path(root) == shared or Path(root) in shared.parents) and shared.is_dir() \
                and any(n.endswith(".md") for n in os.listdir(shared)):
            return [str(shared)]
    except (OSError, RuntimeError, ValueError):
        return [root]
    found = [f for f in files if _is_secret(f) or _foreign(f) or _saved_chat(f)]
    if transcripts and not found:
        # An application agent's (FXA 1): the agent programs' own records of
        # conversations too, the list read once for the whole listing.
        try:
            stores = _transcript_stores()
        except (OSError, ValueError, RuntimeError):
            return [root]
        found = [f for f in files if _transcript(f, stores)]
    return found


def _grant_file(session: str) -> Path:
    """Where the grant for `session` lives, for this agent. Named by a hash of
    who is asking and the session, so two agents never share a grant and the
    id is never trusted as a filename. The caller word is in it too (G1 item
    15): a grant the person gave a session of an application agent can never
    match a process started for another caller, even if a session id were
    reused."""
    import hashlib
    agent = sys.argv[1] if len(sys.argv) > 1 else ""
    key = f"{agent}\0{_named()}\0{_caller_word()}\0{session}".encode()
    return GRANTS / (hashlib.sha256(key).hexdigest()[:32] + ".grant")


def _grants_count() -> bool:
    """Whether "allow all in this chat" can count for this process at all:
    not with a caller word that is not the person's. Another agent asking
    gets no chat grant, whoever gave it (decided)."""
    caller = _caller_word()
    return caller in ("", PERSON_CALLER)


def granted(session: str) -> bool:
    """True only for a grant this user wrote, for exactly this conversation.

    Every way of being unsure is a no: a missing or malformed id, a file that
    is a symlink, belongs to someone else or is writable by anyone else, or
    holds anything but the record `grant()` writes. A no here is not a
    denial -- it just means the question is asked as usual."""
    try:
        if not _SESSION.fullmatch(session or "") or not _grants_count():
            return False
        path = _grant_file(session)
        st = os.lstat(path)
        import stat as _stat
        if (not _stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid()
                or st.st_mode & 0o077):
            return False
        record = json.loads(path.read_text())
        return (isinstance(record, dict) and record.get("session") == session
                and record.get("agent") == (sys.argv[1] if len(sys.argv) > 1 else "")
                and record.get("who") == _named()
                and record.get("caller", "") == _caller_word())
    except Exception:
        return False


def grant(session: str) -> bool:
    """Remember "allow everything" for this conversation. False if it could not."""
    try:
        if not _SESSION.fullmatch(session or "") or not _grants_count():
            return False
        GRANTS.mkdir(parents=True, exist_ok=True, mode=0o700)
        GRANTS.chmod(0o700)
        path = _grant_file(session)
        staged = path.with_suffix(f".{os.getpid()}.staging")
        fd = os.open(staged, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump({"session": session, "who": _named(),
                       "agent": sys.argv[1] if len(sys.argv) > 1 else "",
                       "caller": _caller_word(), "at": time.time()}, f)
        os.replace(staged, path)
        return True
    except Exception:
        return False


def revoke(session: str) -> bool:
    """Forget every "allow all in this chat" for `session`, for any agent.
    True when none is left behind; False when one may be.

    Called by the daemon, not the hook: since phase M2 a conversation is
    kept across a change of permission level (bug I), and the level is the
    newer decision. Someone who lowers Trusted to Ask expects to be asked
    again, so a grant made under the old level must not outlive it in the
    session that was carried over. Before M2 the session itself was dropped,
    which took the grant's meaning with it.

    False -- the folder could not be listed, a grant file could not be read
    or a grant for this session could not be removed -- makes the daemon
    drop the session after all, which is the other way to make the grant
    mean nothing (Codex review of M2: a grant left behind was otherwise
    still honoured on the next turn). A file nothing can parse is skipped:
    `granted()` cannot parse it either, so it grants nothing. Never raises:
    the caller is the idle poll."""
    if not _SESSION.fullmatch(session or ""):
        return True                 # granted() refuses such an id outright
    try:
        try:
            entries = list(os.scandir(GRANTS))
        except FileNotFoundError:
            return True
        cleared = True
        for entry in entries:
            if not entry.name.endswith(".grant"):
                continue
            try:
                if not entry.is_file(follow_symlinks=False):
                    continue        # granted() refuses anything but a file
                text = Path(entry.path).read_text()
            except FileNotFoundError:
                continue            # gone already
            except OSError:
                # Unreadable now is not unreadable to the next hook: a read
                # that fails for a moment may succeed for it (Codex review).
                cleared = False
                continue
            try:
                record = json.loads(text)
            except Exception:
                # Nothing parses it -- granted() catches the same failure,
                # RecursionError included -- so it grants nothing.
                continue
            if isinstance(record, dict) and record.get("session") == session:
                try:
                    os.unlink(entry.path)
                except FileNotFoundError:
                    pass
                except OSError:
                    cleared = False
        return cleared
    except Exception:
        return False                # unsure: the daemon drops the session


#: How the decision being made was reached, for its audit line (phase M16):
#: "level", "chat", "asked" or "unanswered", set where decide() and _ask()
#: reach one; "" for a tool that is simply free. Read once, by main(), after
#: the decision has been written out. Nothing that decides ever reads it.
_HOW = ""

#: What the gate found for the decision being made (decide() sets it), so
#: the audit line reads the level from it instead of reading and hashing an
#: application agent's files a second time. Nothing that decides reads it.
_GATE_SEEN = None

#: The fixed audit code of the decision being made, when it has one (HPC:
#: INIT_CODE for a tool denied before its turn's init was checked); "" for
#: every other. Read once, by main(), for the audit line.
_CODE = ""


#: The real path of the one file the rules let this call open, "" for none. The
#: tool is told to open that one and not what the agent wrote, so a link on the way
#: cannot be turned between the check and the opening. Read once, by main().
_OPENS = ""


def _opening(tool_input) -> dict:
    """`tool_input` with that path in place of the one it names."""
    if not _OPENS or not isinstance(tool_input, dict):
        return {}
    return {**tool_input, **{k: _OPENS for k in PLACE_KEYS if isinstance(tool_input.get(k), str)}}


#: What the agent is told beside an allow, "" for nothing. Claude Code hands a
#: hook's `additionalContext` to the model, and not the reason of an allow (both
#: tried in a real turn on 2.1.356). Read once, by main().
_TOLD = ""
WAITS = ("Saved. Anything in it that lets an agent do more than before does not count yet: it waits "
         "for the person to confirm it on Agent Voice's own page. Don't say that part is done.")


def _told_of_waiting(tool_name, tool_input) -> str:
    """WAITS, for a change of Agent Voice's settings just allowed on a card,
    where what loosens waits for a page (hold.py)."""
    try:
        if not (Path(__file__).resolve().parent / "hold.py").is_file():
            return ""
        settings = [_paths.SHELL_JSON, _paths.config_toml()]
        if tool_name in PATH_SCOPED:
            r = _resolved(_edit_target(tool_name, tool_input))
            return WAITS if any(_under(r, s) for s in settings) else ""
        spelled = _spellings(settings)
        return WAITS if any(_BAR_WRITE.search(f) or any(x in f for x in spelled)
                            for cmd in _shell_commands(tool_name, tool_input) or ()
                            for f in _command_forms(cmd)) else ""
    except Exception:  # noqa: BLE001 -- only words: the yes stands as it is
        return ""


def _by(how: str, result: tuple[str, str]) -> tuple[str, str]:
    """`result`, unchanged, noting how it was reached (see _HOW)."""
    global _HOW
    _HOW = how
    return result


#: Claude Code's own search tools, refused to every agent at every level (the
#: person's decision, 2026-12-27). What one would return has to be predicted, and
#: each prediction was got past by one more spelling: a glob starting with `#`
#: is a comment to ripgrep, which then lists everything. An ordinary agent is
#: not offered them (2.1.356 has them only where `--tools` names them); the
#: Guide and application agents look for files with Agent Voice's tools instead.
#: **A new Claude Code version may bring a search tool under another name**:
#: look for one in its tool list and add it here, and to TRUSTED_MATCHER.
SEARCH_REFUSED = frozenset({"Glob", "Grep"})
SEARCH_SAID = ("Agent Voice gives no agent this tool, because what a search would return cannot be "
               "checked before it runs. Nothing was searched.")


ODD_PATH = ("the file it names is not a plain path: no file: address, and no space at an end. "
            "Nothing was run.")
NOT_TEXT_PATH = ("the name of that file, or of a folder on the way to it, has a character that is not "
                 "ordinary text, so it could be taken for another file. Nothing was run.")
#: Tools that take the path of one file.
_FILE_TOOLS = {"Read", "NotebookRead", *PATH_SCOPED}


def _odd_path(tool_name, tool_input) -> str:
    """Why a file tool may not be given the path it names, "" for a plain one:
    something with a scheme (`file:` and the like), a control character, white
    space at an end, or a character that is not text (apprules.is_text). Never
    decoded: what such a thing stands for depends on who reads
    it, and the tool may not read it as this hook does. Claude Code hands this
    hook a tidied path for Read and Write (2.1.356); this does not count on it."""
    if tool_name not in _FILE_TOOLS or not isinstance(tool_input, dict):
        return ""
    todo = [(k, v) for k, v in tool_input.items()]
    while todo:
        key, value = todo.pop()
        if isinstance(value, dict):
            todo += value.items()
        elif isinstance(value, (list, tuple)):
            todo += [(key, v) for v in value]
        elif key not in PLACE_KEYS or not isinstance(value, str):
            continue
        elif not value.isascii() and _not_text(value):
            return NOT_TEXT_PATH
        elif (_URL_SCHEME.match(value) or value != value.strip(_JS_SPACE) or value != value.strip()
                or any(unicodedata.category(c) in ("Cc", "Zl", "Zp") for c in value)):
            return ODD_PATH
    return ""


def _not_text(value: str) -> bool:
    import apprules
    return not apprules.is_text(value)


def decide(tool_name: str, tool_input: dict, session: str = "",
           cwd: str | None = None) -> tuple[str, str]:
    """Return (decision, reason). decision is 'allow' or 'deny'. `cwd` is the
    folder the tool runs in as Claude Code reports it (the hook's input),
    None when nobody reported one; only the excluded-paths check reads it."""
    global _GATE_SEEN, _CODE, _CWD_SEEN, _TOLD, _OPENS
    _CODE = _TOLD = _OPENS = ""
    _CWD_SEEN = cwd
    if isinstance(tool_name, str) and tool_name in SEARCH_REFUSED:
        return "deny", SEARCH_SAID
    odd = _odd_path(tool_name, tool_input)
    if odd:
        return "deny", odd
    _start_clock()
    tool_input = _as_searched(tool_name, tool_input)
    # First, before anything below can return (E2a, G1 item 9): a process
    # launched as an application agent with a caller that is absent, empty,
    # malformed or nobody, or that is not approved now, or whose files
    # changed since it was started, is denied every tool -- the free ones
    # included. Read once for this call and handed to everything below.
    gate = _app_gate()
    _GATE_SEEN = gate
    if gate is not None and not gate.refusal:
        # Its turn's init checked and passed by the daemon (HPC), before
        # anything else is judged: until then every tool is denied, Skill
        # and the free ones included, after a short wait for a call that
        # came close behind the init line. A gate closed for it, so the one
        # refusal below says it; the audit line still reads who asked from
        # the gate that passed (_GATE_SEEN), with the fixed code.
        why, code = _init_verdict()
        if why:
            _CODE = code or UNASKED_CODE
            gate = AppGate(refusal=why)
    if gate is not None and gate.refusal:
        return "deny", gate.refusal
    # The agents' trash (G1, the person's follow-up of 2026-12-21): every
    # agent, voice or application, at every level, refused outright and
    # never asked -- straight after the gate, so before every layer below
    # that could allow or ask: the shell card a caller's declared shell
    # gets, the orders' question, a grant and the level.
    trash_why, trash_unsure = trash_check(tool_name, tool_input, cwd)
    hides = _hides(tool_name, gate)
    looks = gate is not None and tool_name in _LOOKS_ITSELF
    if trash_why and not trash_unsure:
        if looks:
            return _looked_denial(tool_name, tool_input)
        return _hidden_denial() if hides else _trash_denial(trash_why)
    # What the person chose for their application agents, and the index of
    # their files: here for the same reasons, whoever asked and at every level.
    store, store_why = private_store_check(tool_name, tool_input, cwd)
    if gate is not None and not store:
        store_why = _page_only(tool_name, tool_input) if isinstance(tool_input, dict) else ""
    if store == "app-index" and gate is None and tool_name in PATH_SCOPED:
        store = "app-agents"                # a write there is asked about, a read never
    if store_why and (gate is not None or store == "app-index"):
        if not (gate is not None and store == "?"):
            if looks:
                return _looked_denial(tool_name, tool_input)
            return _hidden_denial() if hides else _store_denial(store_why)
    if gate is not None:
        # Its tool by name (the person's addition, 2026-12-20), before anything
        # else is judged: a tool its approved manifest does not give it is
        # refused, naming the tool, whatever its level and whoever asked.
        why = tool_name_refusal(tool_name, gate) or skill_refusal(tool_name, tool_input, gate)
        if why:
            return _not_given_denial(why)
        if hides:
            why = _rules_unusable(tool_name, gate)
            if why:
                return _ruled_denial(why)
        if hides and (trash_why or store or not _openable(tool_name, tool_input, cwd)):
            # Not there, a folder, or not to be told: Claude Code would answer by
            # naming or opening a neighbour. The same words as for a private file.
            return _hidden_denial()
        # Excluded paths (E3b, G1 item 5), straight after the gate and before
        # anything below can return or ask: every call such an agent makes is
        # judged by exclusions.py, a tool it cannot judge is refused, and the
        # refusal names the rule and the pattern. For the person and every
        # caller alike, at every level, Trusted included.
        why = exclusion_refusal(tool_name, tool_input, gate, cwd)
        if why:
            if looks and _is_place(why):
                return _looked_denial(tool_name, tool_input)
            return _hidden_denial() if hides else _excluded_denial(why)
        # The rules the person set, the same way: they only narrow.
        why = rules_refusal(tool_name, tool_input, gate, cwd)
        if why:
            import apprules
            return _hidden_denial() if hides and isinstance(why, apprules.Place) \
                else _ruled_denial(why)
        # What a called agent never reaches (NCO fix round 1): the saved
        # chats, other agents' folders and the crew folders, by any tool
        # that names a place, at every level, before anything can allow.
        why = reach_refusal(tool_name, tool_input, gate, cwd)
        if why:
            if looks and _is_place(why):
                return _looked_denial(tool_name, tool_input)
            return _hidden_denial() if hides else _reach_denial(why)
        # Where its skills are copied (SK round 1): never written by it, its
        # own copy included, whoever asked and at every level.
        why = plugin_copy_write_refusal(tool_name, tool_input, gate, cwd)
        if why:
            return "deny", f"{why}: Agent Voice writes an application agent's skills, never " \
                           f"the agent. Nothing was run."
        if not gate.for_person:
            # Another agent asked (decided): no "allow all in this chat"
            # counts, and none is offered on a card, so none is written.
            session = ""
    # A call whose reach of the trash cannot be judged (G1 round 1): refused
    # here, after the gate's own denials above (each a denial too, and one
    # that says more), before anything below can allow or ask.
    if trash_why:
        return _trash_denial(trash_why)
    if store == "?":
        return _store_denial(store_why)
    if gate is None:
        # The shared "never touch" list: every voice agent, at every level,
        # before anything below can allow or ask.
        why = shared_refusal(tool_name, tool_input, cwd)
        if why:
            return _ruled_denial(why)

    # What the gate found goes to every later decision, so an application
    # agent's level, switches and notes are read once, from the spec it
    # checked. Any other agent reads them as before (looked up when called,
    # so a test's stand-in for one is the one used).
    if gate is None:
        def settings():
            return _settings()

        def may_write_notes():
            return _may_write_notes()

        def refused_found():
            return detected_refusal(tool_name)
    else:
        def settings():
            return _settings(gate)

        def may_write_notes():
            return _may_write_notes(gate)

        def refused_found():
            return detected_refusal(tool_name, gate)
    def chat_granted():
        # Never consulted for a process another agent asked for (decided),
        # whatever a grant file says: not only "no session", no lookup.
        return (gate is None or gate.for_person) and granted(session)

    if _named() == GUIDE_ID:
        why = guide_refusal(tool_name, tool_input)
        if why:
            return "deny", why
    # Input that is not plain is refused before anything reads it (E2a
    # review): not an object, or a file tool whose path fields are missing,
    # not text, or name two different files -- which every check below would
    # otherwise read as naming nothing to guard.
    if not isinstance(tool_input, dict):
        return "deny", "this call's input could not be read. Nothing was run."
    if tool_name in PATH_SCOPED and not _edit_target(tool_name, tool_input):
        return "deny", ("the file this call would write is not plain (a path missing, not "
                        "text, or two different paths). Nothing was run.")
    if tool_name in PATH_SCOPED and any(f in tool_input for f in SHELL_FIELDS):
        # A file tool carrying a command field (E2a review, round 2): judged
        # only as a file write, the command would pass every command check.
        return "deny", ("this file tool's input also carries a command, which a file tool "
                        "does not take. Nothing was run.")
    if store:
        # A voice agent and what the person chose: a card at every level, never
        # covered by "allow all in this chat" -- unless its tool server is off,
        # which no yes to a card switches on.
        why = refused_found()
        if why:
            return "deny", why
        return _ask(tool_name, tool_input, note=store_why, session="")
    if gate is None and tool_name in READ_ONLY and settings()[0] == "trusted":
        # A Trusted voice agent's reads reach the hook only so the trash
        # check above can refuse them (TRUSTED_MATCHER, G1): past it they
        # are what they were before that, which is allowed, unjudged.
        return _by("level", ("allow", ""))
    # Declared changes (E2b, G1 item 4): with a caller that is not the
    # person, a change the manifest does not declare is refused -- before
    # NO_EFFECT (whose tools are not changes, so a later addition there
    # cannot skip this), before the browser's and the orders' questions,
    # before the grant and before the level, so Trusted through Trusted
    # cannot allow it first and a change nobody declared is never put on a
    # card. A declared shell command cannot be judged: a card every time,
    # naming both.
    if gate is not None and not gate.for_person:
        why = undeclared(tool_name, tool_input, gate)
        if why:
            return _undeclared_denial(why)
        if change_kind(tool_name, tool_input) == "shell":
            why = orders_write(tool_name, tool_input)
            said = _caller_shell_note(tool_name, tool_input)
            return _ask(tool_name, tool_input,
                        note=(said if said and why.startswith(_UNCLEAR) else why) or said or SHELL_NOTE,
                        session="")

    if tool_name in NO_EFFECT:
        return "allow", ""

    # Before the grant and the level: these are asked about at every level,
    # and "allow all in this chat" is not an answer to "buy this".
    why = browser_consequence(tool_name, tool_input)
    if why:
        return _ask(tool_name, tool_input, note=why, announce=True)
    why = orders_write(tool_name, tool_input) or _broad_search(tool_name, tool_input, cwd)
    if why:
        said = _ask(tool_name, tool_input, note=why, session="")
        if said[0] == "allow":
            _TOLD = _told_of_waiting(tool_name, tool_input)
        return said
    # The fingerprint key, read: asked at every level, like a write to the
    # orders (E2a review, G1 item 2), since an approval can be forged with it.
    key = [p for p in _paths_in(tool_input) if _key_path(p)]
    if key:
        return _ask(tool_name, tool_input, note=f"this reads the approvals' key ({key[0]})",
                    session="")
    # And by a search (FXA 3): a content search rooted at the key or above it
    # returns its bytes as a Read of it would, so it is asked the same way, at
    # every level -- here, before the grant and before Trusted's return
    # below skips the pre-search.
    why = _key_search(tool_name, tool_input, cwd)
    if why:
        return _ask(tool_name, tool_input, note=why, session="")
    # An application agent writing an instruction file (FXA 2), anywhere: a
    # caller's was refused above (undeclared), the person's is a card at
    # every level, Trusted and a declared folder included.
    if gate is not None and tool_name in PATH_SCOPED:
        target = _edit_target(tool_name, tool_input)
        if _instruction_target(target):
            return _ask(tool_name, tool_input, session="",
                        note=(f"this writes an instruction file ({target[:200]}), which steers "
                              "whatever agent next runs in that folder"))
        # A file with a second name may be one under that name, and no name
        # check can see it (declared_edit says the same).
        if _many_names(target):
            return _ask(tool_name, tool_input, session="",
                        note=(f"{target[:200]} is a file with more than one name, which may be "
                              "an instruction file under another"))

    # A server found on this machine (phase M10), before the grant: "allow
    # all in this chat" is not an answer to a tool switched off since.
    why = refused_found()
    if why:
        return "deny", why

    desktop = tool_name[len(DESKTOP_PREFIX):] if tool_name.startswith(DESKTOP_PREFIX) else ""
    if desktop in DESKTOP_READ_ONLY or desktop in DESKTOP_SELF_ASKED:
        return "allow", ""
    if desktop in DESKTOP_SENSITIVE_READ:
        if chat_granted():
            return _by("chat", ("allow", ""))
        if settings()[0] == "trusted":
            return _by("level", ("allow", ""))
        return _ask(tool_name, tool_input, note="this reads the clipboard",
                    session=session)

    crew = tool_name[len(CREW_PREFIX):] if tool_name.startswith(CREW_PREFIX) else ""
    if crew in CREW_READ_ONLY or crew in CREW_SELF_ASKED or crew in CREW_CHATS:
        return "allow", ""

    if gate is not None and tool_name.startswith(APP_PREFIX) \
            and tool_name[len(APP_PREFIX):] in APP_TOOLS:
        # Its name, its rules and its places were judged above.
        return "allow", ""

    if tool_name.startswith(TOUR_PREFIX):
        if _named() == GUIDE_ID and tool_name[len(TOUR_PREFIX):] in TOUR_TOOLS:
            return "allow", ""
        return "deny", TOUR_DENIED

    # Allowed wholesale for this conversation, from the prompt. Like
    # "trusted", it covers everything, credentials included -- that is what
    # the button says -- but only this agent, only this conversation.
    if chat_granted():
        if crew in CREW_WRITES and not may_write_notes():
            return "deny", NOTES_DENIED
        return _by("chat", ("allow", ""))

    if crew in CREW_WRITES:
        # After the grant, so "allow all in this chat" covers it as it
        # covers other tools (merged plan, Phase 8 corrections).
        if not may_write_notes():
            return "deny", NOTES_DENIED
        clean, note, locked = _notes_question(crew, tool_input)
        if locked:
            return "deny", locked
        level, _ = settings()
        if level in ("edits", "trusted"):
            return _by("level", ("allow", ""))
        return _ask(tool_name, clean, note=note, session=session)

    if (tool_name == "Skill" and isinstance(tool_input, dict)
            and isinstance(tool_input.get("skill"), str)
            and (gate is not None or OWN_SKILL.fullmatch(tool_input["skill"]))):
        # An application agent's passed skill_refusal at the top of this
        # function, or it would not be here: one its manifest names, in its
        # program's spelling, so loaded with no card at every level, for the
        # person and for callers (SK). Any other agent's by OWN_SKILL.
        return "allow", ""

    # Reads are free unless they are reads of a credential. Checked before
    # the level, because this holds at "ask" and at "edits" alike -- only
    # "trusted" below skips it, which is what "trusted" means.
    if tool_name in READ_ONLY:
        secrets = [p for p in _paths_in(tool_input) if _is_secret(p)]
        note = f"this reads {secrets[0]}" if secrets else ""
        if not secrets:
            secrets = [p for p in _paths_in(tool_input) if _foreign(p)]
            note = (f"this reads another agent's folder, or old versions of a note ({secrets[0]})"
                    if secrets else "")
        if not secrets:
            # M20: past the chat tools' scope, every agent's saved chats.
            secrets = [p for p in _paths_in(tool_input) if _saved_chat(p)]
            note = (f"this reads saved chats directly ({secrets[0]}), not just the ones "
                    f"its chat tools may show it" if secrets else "")
        if not secrets and gate is not None:
            # FXA 1: the same chats, every agent's, as each agent program
            # keeps them itself -- for an application agent, read by name or
            # searched from at or above one of those records.
            secrets = [p for p in _paths_in(tool_input) if _transcript(p)]
            if not secrets and tool_name in CONTENT_SEARCH:
                secrets = _transcript_search(tool_name, tool_input, cwd)
            note = (f"this reads an agent program's own record of conversations "
                    f"({secrets[0]}), every agent's chats" if secrets else "")

        # The level is consulted *before* the pre-search, not after. At
        # "trusted" the answer is allow whatever the tree holds, and paying
        # for an enumeration to then ignore it is pure latency -- 23 seconds
        # of it on $HOME, inside a hook the tool is waiting on.
        if not secrets and tool_name in CONTENT_SEARCH \
                and settings()[0] != "trusted":
            found = _search_would_read(tool_input, gate is not None, cwd)
            if found is None:
                secrets = ["?"]
                note = ("this searches a tree too large to check for "
                        "credentials")
            elif found:
                secrets = found
                note = (f"this search would read {found[0]}"
                        + (f" and {len(found) - 1} more"
                           if len(found) > 1 else ""))

        if not secrets:
            return "allow", ""
        level, _ = settings()
        if level == "trusted":
            return _by("level", ("allow", ""))
        return _ask(tool_name, tool_input, note=note, session=session)

    level, root = settings()
    if level == "trusted":
        return _by("level", ("allow", ""))
    if level == "edits" and tool_name in PATH_SCOPED:
        target = _edit_target(tool_name, tool_input)
        if target and _inside(target, root) \
                and not any(_sensitive(p) for p in _ends(target)):
            return _by("level", ("allow", ""))
        # An application agent has no project folder: its declared edit
        # paths are its "edits" scope (G1 item 4), approved by the person on
        # its card, for the person and for callers alike. The same rule by
        # meaning runs on the target first, so a declared path that leads
        # into something that runs code is asked about, never silent.
        if gate is not None and target and not declared_edit(gate.spec, target):
            return _by("level", ("allow", ""))

    return _ask(tool_name, tool_input, session=session)


#: The folder the tool being decided on runs in (decide() sets it), for the
#: checks repeated once a card is answered.
_CWD_SEEN = None


def _no_longer(tool_name, tool_input) -> str:
    """Why an application agent may not make this call after all, now that
    the person has said yes to it: everything that refuses outright, asked
    again of its approval and its choices as they are this moment. A setting
    turned while the card was up wins over the yes. For any other agent the
    shared "never touch" list, "" while it is empty."""
    gate = _app_gate()
    if gate is None:
        return shared_refusal(tool_name, tool_input, _CWD_SEEN)
    if gate.refusal:
        return gate.refusal
    _start_clock(after_card=True)
    cwd = _CWD_SEEN
    return (_init_verdict()[0] or trash_check(tool_name, tool_input, cwd)[0]
            or private_store_check(tool_name, tool_input, cwd)[1]
            or _page_only(tool_name, tool_input)
            or tool_name_refusal(tool_name, gate) or skill_refusal(tool_name, tool_input, gate)
            or (_rules_unusable(tool_name, gate) if _hides(tool_name, gate) else "")
            or ("" if not _hides(tool_name, gate) or _openable(tool_name, tool_input, cwd)
                else _hidden_denial()[1])
            or exclusion_refusal(tool_name, tool_input, gate, cwd)
            or rules_refusal(tool_name, tool_input, gate, cwd)
            or reach_refusal(tool_name, tool_input, gate, cwd)
            or plugin_copy_write_refusal(tool_name, tool_input, gate, cwd)
            or undeclared(tool_name, tool_input, gate) or detected_refusal(tool_name, gate))


def _ask(tool_name: str, tool_input: dict, note: str = "",
         session: str = "", announce: bool = False) -> tuple[str, str]:
    """Put the question on screen and wait for an answer.

    Split out of decide() so both the write path and the read-a-secret
    path ask the same way, through the same file protocol and the same
    timeout. `note` is why it is being asked, when that is not obvious
    from the tool and the path.

    Every question this process puts goes through the application agent
    gate again first (E2a), the desktop server's own screenshot question
    included: a card is never put up for a process whose caller is not a
    real one, or whose approval has lapsed or changed since it started.
    And (E2b) a change its manifest does not declare is refused here too,
    for a question that did not come through decide() (the desktop
    server's screenshot); the card's chain is its caller, from the caller
    word, never from an origin file.
    """
    gate = _app_gate()
    if gate is not None:
        if gate.refusal:
            return "deny", gate.refusal
        why = undeclared(tool_name, tool_input, gate)
        if why:
            return _undeclared_denial(why)
    if _named() == GUIDE_ID:
        # The Guide is never asked about anything: what would be a
        # question for another agent is a refusal for it (W5).
        return "deny", (f"{note[:1].upper()}{note[1:]}, and the guide does not ask: it "
                        "only reads what anyone may." if note else GUIDE_DENIED)
    # One line the overlay can show without wrapping. The full input goes
    # along too, for anything that wants the detail.
    # A notebook edit writes its notebook_path; with a different file_path
    # beside it, showing that one would be a prompt that lies about its
    # target, so both are shown.
    nb = tool_input.get("notebook_path") if tool_name == "NotebookEdit" else None
    if isinstance(nb, str) and nb:
        other = tool_input.get("file_path")
        nb = nb if other in (None, nb) else f"{nb} (and file_path {other})"
    if tool_name in {CREW_PREFIX + name for name in CREW_WRITES}:
        # Show exactly the contribution the notes store would accept.
        import notes
        try:
            summary = notes._clean(tool_input.get("text"))
        except notes.NotesError as exc:
            return "deny", str(exc)
        if tool_name == CREW_PREFIX + "notes_append":
            summary = summary.strip("\n")
            if not summary.strip():
                return "deny", "There is nothing to append."
        if len(summary) > notes.NOTE_MAX:
            return "deny", f"A note holds at most {notes.NOTE_MAX} characters."
        shown, cut = summary, 0
    else:
        summary = str(tool_input.get("command")
                      or nb
                      or tool_input.get("file_path")
                      or tool_input.get("path")
                      or tool_input.get("url")
                      or tool_input.get("action_summary")
                      or tool_input.get("pattern")
                      or tool_input.get("text") or "")
        # Say how much was cut, including when spaces hide the rest.
        shown, cut = summary[:400], max(0, len(summary) - 400)
    if cut:
        shown += f"… (+{cut} more characters, {summary.count(chr(10)) + 1} lines)"
    # Handed to the daemon over its socket, not left on disk: `input` is the
    # whole tool call, which for a write is the entire file content.
    answer = ask_card({
        "tool": tool_name,
        # Which agent is asking, when there is more than one: two can be at
        # work at once, and a card that only says "the agent" cannot be
        # answered knowingly.
        "who": _named(),
        "label": _label(),
        # Whom it is working for, while it does a task another agent passed
        # it (Phase 15): "for Theo, for you". Words on the card only; it
        # never changes what is decided. An application agent's is its
        # caller word's (E2b, G1 item 13), never the origin file's.
        "chain": _chain() if gate is None else _caller_chain(gate),
        # Who asked an application agent for this, as its process was
        # started: the person's word or an agent id ("" for any other
        # agent). The desk fills the chain from it if the chain is missing.
        "caller": gate.caller if gate is not None else "",
        "summary": shown,
        "note": note,
        "truncated": cut,
        "length": len(summary),
        "input": tool_input,
        # Whether "allow everything in this chat" can be offered: only when
        # there is a conversation to scope it to.
        # Never for a process another agent asked for (decided).
        "sessionWide": bool(_SESSION.fullmatch(session or "")) and _grants_count(),
        # Said out loud by the daemon as well as shown (plan 12d): a
        # purchase should not wait on somebody happening to look.
        "announce": bool(announce),
    })
    if answer is None:
        return _by("unanswered", ("deny", f"Nobody answered within {TIMEOUT:.0f} seconds. "
                                 "Nothing was changed. Asking again brings the approval card back."))
    global _HOW
    _HOW = "asked"                      # an answer came back: yes or no
    # `is True`, not truthiness: only the literal yes the daemon sends for a
    # checked allow counts. An answer holding anything else is one this
    # cannot read, and that is a denial.
    if answer.get("allow") is True:
        # The gate again, now the answer is in (E2a review): a revoke, an
        # edit or a settings change while the card was up wins over a yes
        # given to the agent as it was.
        why = _no_longer(tool_name, tool_input)
        if why:
            return "deny", why
        # This one is allowed whatever happens next; the grant only saves
        # asking again in this conversation.
        if answer.get("session") is True:
            grant(session)
        return "allow", ""
    return "deny", str(answer.get("reason") or "Denied at the desktop.")


def ask_card(fields: dict, timeout: float | None = None, on_posted=None,
             stop=None) -> dict | None:
    """Put one question on screen and wait for its answer, shared by the
    hook, the desktop server's screenshot and the daemon's collaboration
    questions (Phase 16).

    Since phase M7 through the daemon (cards.py), never a file: inside the
    daemon the desk is called directly; anywhere else the question goes over
    the card socket, whose listener must be this process's ancestor. The
    daemon accepts an allow only from the overlay, checked by the kernel's
    word, for this card's nonce and digest.

    Returns the answer as a dict -- a denial with its reason when anything
    went wrong on the way, which every caller treats as a no -- or None when
    nobody answered within `timeout`. Only `answer.get("allow") is True` is
    a yes. `on_posted` runs once the card is up (the daemon says the question
    out loud then); it cannot change the answer. `stop()` true ends the wait
    early as None (the caller's turn was stopped), and takes the card down."""
    import cards
    timeout = TIMEOUT if timeout is None else timeout
    desk = cards.LOCAL_DESK
    if desk is not None:
        return desk.post(fields, timeout, on_posted=on_posted, stop=stop)
    # In the hook, the whole run must end inside Claude Code's 60 s, counted
    # from when it started, not from when it asked (Codex review of M7,
    # pass 2). The desktop and crew servers are long-lived and set no start.
    not_after = (_HOOK_STARTED + HOOK_BUDGET_S) if _HOOK_STARTED is not None else None
    return cards.ask(fields, timeout, stop=stop, on_sent=on_posted, not_after=not_after)


#: When this hook run began (main()), for the budget above. None outside
#: the hook.
_HOOK_STARTED: float | None = None
#: Claude Code stops a hook at 60 s; this leaves room for its own start and
#: the decision on the way out.
HOOK_BUDGET_S = 55.0


def _die_cleanly() -> None:
    """Turn a kill into a normal unwind, so the card goes away.

    Claude kills the whole process group when a turn is interrupted. The
    default SIGTERM disposition skips `finally`; before phase M7 that left
    the .request file behind, and `agentvoice pending` then showed a question
    nobody was waiting for an answer to, forever. Now the card's connection
    closes either way and the daemon takes it down, but an orderly exit is
    still the one that says nothing odd.
    """
    def raise_it(signum, _frame):
        raise SystemExit(f"interrupted by signal {signum}")

    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        try:
            signal.signal(sig, raise_it)
        except (OSError, ValueError):
            pass


#: How the hook leaves when its decision may not have reached Claude Code:
#: at once, with status 2, running nothing after (no atexit, no flush at
#: shutdown). Returning 2 is not enough: CPython flushes stdout again at
#: shutdown, and a second failure there makes the status 120, which Claude
#: Code reads as a non-blocking error -- the tool runs (E2a review, round
#: 2). A name of its own so the in-process tests can stand in for it.
_HARD_EXIT = os._exit


def _block_now(why: str) -> int:
    """Exit 2 now, after one best-effort line on stderr (Claude Code shows
    stderr as the reason for a blocking exit). Returns 2 only when a test
    has replaced _HARD_EXIT."""
    try:
        os.write(2, f"agentvoice: {why}. Nothing was run.\n".encode())
    except BaseException:                       # noqa: BLE001 -- best effort
        pass
    _HARD_EXIT(2)
    return 2


def _emit(decision: str, reason: str = "", told: str = "", instead: dict | None = None) -> int:
    out = {"hookSpecificOutput": {
        "hookEventName": "PreToolUse",
        "permissionDecision": decision,
    }}
    if reason:
        out["hookSpecificOutput"]["permissionDecisionReason"] = f"agentvoice: {reason}"
    if instead and decision == "allow":
        out["hookSpecificOutput"]["updatedInput"] = instead
    if told and decision == "allow":
        out["hookSpecificOutput"]["additionalContext"] = f"agentvoice: {told}"
    json.dump(out, sys.stdout)
    sys.stdout.write("\n")
    return 0


def _record_decision(tool_name, decision: str, how: str) -> None:
    """One audit line for the decision just written (phase M16): the agent,
    the tool's name, allow or deny, how it was reached, the level. Never the
    arguments, never a path. Not for a tool that is simply free (`how` "").

    Runs after the decision is on stdout and changes nothing about it:
    every failure is swallowed -- a full disk, a lock held elsewhere (given
    up after half a second, a denial's line as well as an allow's: the hook
    passes its own bound, wait_s=0.5, and audit._refusal_wait keeps a
    caller's bound for a refusal's line, only capping it at
    REFUSAL_WAIT_MAX_S; a denial's line left unwritten is said on the
    hook's stderr, and the denial stands), an import error, a signal
    arriving now -- and nothing reads what it returns. A test makes it
    raise and checks every decision, silence's included, is the same."""
    if not how:
        return
    try:
        import audit
        who = _named() or "main"
        # The level, when reading it is cheap: decide() has loaded the
        # settings code already (every level and refused path), or a person
        # was asked and the wait dwarfs it. On an "allow all in this chat"
        # path importing it would cost the call ~40 ms (FINDINGS §50) for a
        # field that path does not depend on; it is left out there.
        level = (_settings(_GATE_SEEN)[0] if _GATE_SEEN is not None else _settings()[0]) \
            if (how in ("asked", "unanswered") or "runtime" in sys.modules) else ""
        # Who asked an application agent for it (E2b): the caller its gate
        # passed, the person's word as "you", the word audit already uses
        # for the person; "?" when the gate refused or never ran -- a
        # refused word is nobody's, and `you` must never read as the person
        # unless the gate found the person; none for any other agent.
        gate = _GATE_SEEN
        if gate is not None and not gate.refusal and gate.caller:
            frm = gate.caller.replace(PERSON_CALLER, "you")
        else:
            frm = "?" if (gate is not None or len(sys.argv) > 3) else ""
        # A fixed code from audit's list (HPC: a tool before its turn's init
        # was checked), on a denial only; never a sentence.
        code = _CODE if decision == "deny" else ""
        audit.record("permission", frm=who, to=who, caller=frm, tool=tool_name,
                     decision=decision, how=how, level=level, wait_s=0.5, reason=code)
    except BaseException:                       # noqa: BLE001 -- see docstring
        pass


#: A `cwd` the hook's input holds as null: present, so never read as absent
#: (only an absent one falls back to the hook's own folder), and not text,
#: so the excluded-paths check refuses it (E3b fix round 1).
_NULL_FOLDER = object()


def _reported_folder(payload: dict):
    """The hook input's `cwd` as found; None only when the field is absent."""
    if "cwd" not in payload:
        return None
    value = payload["cwd"]
    return _NULL_FOLDER if value is None else value


def main() -> int:
    """Decide, and whatever happens, say so.

    Everything here is inside one catch, because of how Claude Code reads a
    hook: exit 0 with a decision is the decision, exit 2 is a block, and
    *anything else* -- an unhandled traceback, an ImportError, a full disk
    while posting the card -- is a non-blocking error, which means
    the tool runs. So the failure mode of this file is not "the hook broke",
    it is "the guard was not there". Every path out of here is a denial that
    names itself.
    """
    global _HOOK_STARTED, _HOW, _GATE_SEEN, _CODE
    tool_name, decision, how = "unknown", "deny", "failed"
    try:
        _HOOK_STARTED = time.monotonic()
        _HOW = ""
        _GATE_SEEN = None
        _CODE = ""
        # Inside the catch (E2a review): a failure installing the handlers
        # is a denial too, never an exit code Claude Code reads as "go on".
        _die_cleanly()
        # Input that is not what Claude Code sends is refused before anything
        # reads it (E2a review): it used to become `{}`, "unknown" and `{}`,
        # which the level could then allow.
        try:
            payload = json.load(sys.stdin)
        except Exception:
            payload = None
        tool = payload.get("tool_name") if isinstance(payload, dict) else None
        tool_input = payload.get("tool_input") if isinstance(payload, dict) else None
        if not isinstance(payload, dict):
            decision, reason = "deny", "the hook's input could not be read. Nothing was run."
        elif not isinstance(tool, str) or not tool:
            decision, reason = "deny", "the hook's input names no tool. Nothing was run."
        elif not isinstance(tool_input, dict):
            tool_name = tool
            decision, reason = "deny", "the tool's input could not be read. Nothing was run."
        else:
            tool_name = tool
            session = payload.get("session_id")
            # The folder the tool runs in, as Claude Code reports it. Passed
            # as found (a value that is there but not text is refused by the
            # excluded-paths check, never dropped); absent is None.
            decision, reason = decide(tool_name, tool_input,
                                      session if isinstance(session, str) else "",
                                      _reported_folder(payload))
        how = _HOW or ("refused" if decision == "deny" else "")
        code = _emit(decision, reason, _TOLD, _opening(payload.get("tool_input"))
                     if isinstance(payload, dict) else None)
    except BaseException as e:                  # noqa: BLE001 -- see docstring
        decision, how = "deny", "failed"
        try:
            code = _emit("deny", f"the permission hook failed: "
                                 f"{type(e).__name__}. Nothing was run.")
        except BaseException:
            # Even the denial could not be written. Exit 2, which Claude Code
            # reads as a block in its own right.
            return _block_now("the permission hook could not write its decision")
    # After the decision is out, and outside the catch above, so nothing in
    # the record can turn into a second, different answer (phase M16).
    # Flushed first: a hook killed outright while the line is written (a
    # SIGKILL, which no handler sees) has still handed its decision over.
    # A flush that fails may have handed over nothing, and exit 0 with no
    # decision lets the tool run: exit 2 blocks it (E2a review).
    try:
        sys.stdout.flush()
    except BaseException:                       # noqa: BLE001
        return _block_now("the permission hook could not hand over its decision")
    _record_decision(tool_name, decision, how)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
