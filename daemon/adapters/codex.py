"""Codex CLI, headless, via `codex exec --json`.

Verified against a signed-in CLI (codex-cli 0.154.0, gpt-5.6-terra) on
2026-09-22. A whole turn is four lines of newline-delimited JSON:

    {"type": "thread.started", "thread_id": "01a0cc69-..."}
    {"type": "turn.started"}
    {"type": "item.completed", "item": {"id": ..., "type": "agent_message",
                                        "text": "A wake word is ..."}}
    {"type": "turn.completed", "usage": {...}}

Assistant text arrives whole, on `item.completed` with `item.type` of
`agent_message` -- not as deltas, so there is no partial-token stream to
regroup here the way the Claude adapter does. `thread_id` is the handle
`codex exec resume` takes, and it really does carry context: a second turn
recalled a number from the first.

Text extraction stays structural rather than keyed to that one event name.
The guess turned out right, but it was a guess when written, and the cost of
being wrong -- an adapter that looks correct and silently yields nothing -- is
worse than the cost of walking a few extra keys.

One trap worth recording: `codex exec` reads additional input from stdin and
will block forever waiting for it. A turn left to inherit a terminal hangs
with no output at all, which is why send() passes stdin=DEVNULL.
"""
from __future__ import annotations

import json
import os
import signal
import subprocess
import threading
from pathlib import Path
from typing import Any, Iterator

from launch_extras import LaunchRefused

from .base import (
    Adapter, Chunk, Drain, Watchdog, feed, hung_error, installed, not_installed,
    stop_tree,
    KILL_CODES,
    cut_short_error,
)

# Keys that have carried assistant text in this family of protocols. Checked
# in order; the first non-empty string wins.
_TEXT_KEYS = ("text", "delta", "content", "message")

#: Item types that are not the answer. Where the text lives stays structural
#: -- see the module docstring -- but not every item is something to say out
#: loud: `reasoning` is the model thinking, and a plan or a todo list is
#: scaffolding. Spoken, they came out as the assistant talking to itself.
_NOT_SPEECH = frozenset({
    "error", "reasoning", "reasoning_summary", "todo_list", "plan",
    "web_search", "file_change", "patch_apply", "mcp_tool_call",
})


#: Item types that are something the agent did, for progress talk.
_ACTIVITY = frozenset({"command_execution", "file_change", "web_search",
                       "mcp_tool_call", "patch_apply"})


def watch_item(dog, kind: str, item: dict) -> None:
    """Tell the watchdog what is in flight (multi-agent M10, rule 3b): ANY
    `item.started` without its `item.completed`, whatever its type. Not
    `_ACTIVITY`, which is for progress talk and names five types; a running
    command is an item like any other (tests/fixtures/quiet/
    codex-sleep-150.json: 150 s with nothing written between the two)."""
    if dog is None or not isinstance(item, dict):
        return
    item_id = str(item.get("id") or "")
    if kind == "item.started":
        dog.begin(item_id)
    elif kind == "item.completed":
        dog.end(item_id)


def activity_chunks(kind: str, item: dict, started: set[str]) -> list[Chunk]:
    """Progress-talk chunks for one `item.*` event.

    The activity is announced once per item, on whichever event arrives
    first (a file change has only `item.completed`), and its end on
    `item.completed`. `started` holds the ids already announced, for the
    turn. Separate from send() so the narration replay goes through it.
    """
    itype = str(item.get("type", ""))
    if itype not in _ACTIVITY:
        return []
    item_id = str(item.get("id") or "")
    out = []
    if item_id:
        new = item_id not in started
        started.add(item_id)
    else:
        # No id to match on: announced where it begins.
        new = kind == "item.started" or itype in ("file_change", "patch_apply")
    if new:
        name = "file_change" if itype == "patch_apply" else itype
        out.append(Chunk(activity={"name": name, "input": item,
                                   "id": item_id, "helper": False}))
    if kind == "item.completed" and item_id:
        out.append(Chunk(tool_done=item_id))
    return out


def _harvest_text(node: Any, depth: int = 0) -> str:
    """Pull assistant text out of an item of unknown shape."""
    if depth > 4:
        return ""
    if isinstance(node, str):
        return node
    if isinstance(node, list):
        return "".join(_harvest_text(x, depth + 1) for x in node)
    if isinstance(node, dict):
        for key in _TEXT_KEYS:
            if key in node:
                found = _harvest_text(node[key], depth + 1)
                if found:
                    return found
    return ""


def _codex_home() -> Path:
    return Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")


_CACHE: dict = {}


def codex_models() -> list[dict]:
    """The models Codex itself offers, from the list it caches.

    Codex fetches its model list from the server and keeps it in
    models_cache.json, which is the only place the names that work for this
    account are written down -- they change every few months, and a list
    typed in here would be stale by the next release. The ones Codex hides
    from its own picker (review models, retired ones) are left out.
    """
    path = _codex_home() / "models_cache.json"
    try:
        stamp = path.stat().st_mtime_ns
        if _CACHE.get("stamp") == (str(path), stamp):
            return _CACHE["models"]
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        return []
    out = []
    for m in data.get("models") or []:
        if not isinstance(m, dict) or not m.get("slug"):
            continue
        if m.get("visibility", "list") != "list":
            continue
        out.append(m)
    out.sort(key=lambda m: m.get("priority", 999))
    # Read once per change: it is 600KB, and the settings ask often.
    _CACHE.update(stamp=(str(path), stamp), models=out)
    return out


#: runtime.SKILL_REF's pattern, held here so a name the daemon hands over is
#: checked again before it is written into a `-c` value (phase M11).
SKILL_REF = r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}(?::[A-Za-z0-9][A-Za-z0-9._-]{0,63})?"


class ConfigUnaccounted(Exception):
    """Codex's config.toml exists but cannot be read whole (phase M10)."""


#: How much of config.toml is read, and how many servers it may name.
#: Past either, the file is not accounted for and no turn starts.
CONFIG_MAX = 4 * 1024 * 1024
CONFIG_SERVERS_MAX = 1000


def config_servers() -> dict | None:
    """The MCP servers in Codex's own config.toml, name -> definition, read
    now, every one of them (_argv decides what to do with a name `-c` cannot
    carry). No file is no servers. A file
    that is there but cannot be read whole -- too large, too many servers,
    not TOML, unreadable -- is None: some of its servers could not be named,
    so the caller does not start Codex (Codex review of M10)."""
    import re
    import tomllib
    try:
        with open(_codex_home() / "config.toml", "rb") as f:
            data = f.read(CONFIG_MAX + 1)
    except FileNotFoundError:
        return {}
    except OSError:
        return None
    if len(data) > CONFIG_MAX:
        return None
    try:
        table = tomllib.loads(data.decode("utf-8")).get("mcp_servers", {})
    except (ValueError, UnicodeDecodeError, RecursionError):
        return None
    if not isinstance(table, dict) or len(table) > CONFIG_SERVERS_MAX:
        return None
    return {n: spec for n, spec in sorted(table.items()) if isinstance(n, str) and isinstance(spec, dict)}


def codex_default_model() -> str:
    """The model in Codex's own config.toml, which it uses when given none."""
    try:
        import tomllib
        with open(_codex_home() / "config.toml", "rb") as f:
            return str(tomllib.load(f).get("model") or "")
    except (OSError, ValueError):
        return ""


#: Why Codex cannot hold each application agent rule (E6c; G1 item 11). Every
#: row is refused: a row says "enforced" only where a recorded turn shows
#: Codex holding it, and none does. backend_refusal shows the first 200
#: characters of a reason, so each one leads with what is missing. The
#: evidence and the change each would need are in the comments below and in
#: tests/fixtures/app-agents/codex/.
_WHY = {
    # Its levels are Codex's own approval modes. At Ask the sandbox and the
    # approval policy are whatever the person's own config.toml says (this
    # adapter passes neither). At Trusted, --approve-for-me hands a command
    # that wants out of the sandbox to an automatic reviewer model. At both,
    # the account's app connectors and Codex's sub-agents act outside the
    # sandbox (codex debug prompt-input, fixtures/app-agents/codex/
    # prompt-input.json). It has no "edits" level at all.
    "level": ("refused: Codex's levels are its own approval modes, not Agent Voice's guard: at "
              "Trusted an automatic reviewer model, not you, decides if a command leaves the sandbox, "
              "and connectors act outside it at any level"),
    # What Codex loads besides the approved files: the person's own
    # $CODEX_HOME/AGENTS.md is in every prompt, and project_doc_max_bytes=0
    # does not take it out (it stops only a project's); CODEX_HOME cannot
    # move without a second copy of the sign-in. Its sub-agent tools
    # (spawn_agent and the rest) and the account's app connectors are offered
    # too, and nothing here switches them off. Recorded with `codex debug
    # prompt-input` (no model turn): fixtures/app-agents/codex/prompt-input.json.
    "tools": ("refused: Codex puts your own ~/.codex/AGENTS.md in every prompt "
              "(project_doc_max_bytes=0 does not stop it) and offers sub-agent tools and your "
              "account's app connectors, which approval does not cover"),
    # As launched, only Agent Voice's own tool servers run decide()
    # (--guard); Codex's own tools reach no guard of Agent Voice's. Codex
    # 0.174 has PreToolUse hooks, and a recorded turn
    # (fixtures/app-agents/codex/hook-probe.json) shows one given with -c
    # running before its shell ("Bash", {command}) and apply_patch
    # ("apply_patch", {command: the patch}), its deny blocking both and its
    # allow taken. What that turn does not show, and what would be needed:
    # the hook before every other tool Codex offers (sub-agents, the
    # account's connectors, web search, cua_repl, code-mode exec) or those
    # switched off; what Codex does when the hook fails or times out;
    # permission_hook.py reading apply_patch's targets out of the patch; and
    # trust without --dangerously-bypass-hook-trust, which runs every other
    # enabled hook unreviewed too.
    "fullGuard": ("refused: a recorded turn shows Codex's hook before its shell and apply_patch "
                  "only, not its sub-agents, connectors or web search, and permission_hook does "
                  "not read apply_patch's targets; no hook is wired in"),
    # Nothing judges what Codex's shell reads: the sandbox lets it read the
    # whole disk, and a sandbox of mounts cannot say "**/.ssh/" or ".env*" at
    # any depth, judged as written and after links.
    "excludedPaths": ("refused: nothing judges what Codex's shell reads: its sandbox lets it read "
                      "every file, and cannot express the excluded list (names at any depth, "
                      "judged as written and after links)"),
    # The caller word goes only to Agent Voice's tool servers (crew_mcp /
    # desktop_mcp codex_config). The daemon builds a called session at the
    # agent's granted level (wake_listen._app_side_adapter), so Codex's own
    # tools run at that level, never lowered to the caller's.
    "callerLimit": ("refused: the caller word reaches only Agent Voice's tool servers; Codex's "
                    "own tools run at the agent's granted level, never lowered to the caller's"),
    # Writes by Codex's shell and apply_patch are judged by nothing against
    # the manifest's changes. Its writable folders are folders, so a declared
    # single file (~/Documents/INDEX.md) cannot be one, and a writable folder
    # holds its dot files, which a declared ** never matches.
    "declaredChanges": ("refused: nothing judges Codex's shell and apply_patch writes against the "
                        "declared changes; its sandbox can open whole folders, dot files "
                        "included, never one declared file"),
    # Its crew server is started with the caller word, so it lists no
    # collaboration tool (crew_mcp.starts_nothing); but Codex's shell is
    # unguarded. Its read-only and workspace-write sandboxes both refused a
    # Unix-socket connect (codex sandbox, no model turn), yet at Trusted the
    # automatic reviewer may let a command out of the sandbox, where it can
    # run `agentvoice type` or reach the crew socket; and its own sub-agents
    # are a chain Agent Voice does not see.
    "noCrewOut": ("refused: Codex's shell is unguarded, and at Trusted its automatic reviewer may "
                  "let a command out of the sandbox, where it can reach Agent Voice; its own "
                  "sub-agent tools stay on"),
}


class Codex(Adapter):
    name = "codex"
    #: The application agent support table (G1 item 11), for the person and
    #: for callers: see _WHY. Nothing here is "enforced", so the launch check
    #: (runtime.app_launch_check, appagents.backend_refusal) refuses every
    #: application agent on Codex and names the first rule it needs.
    APP_SUPPORT = {
        "person": {rule: _WHY[rule] for rule in
                   ("level", "tools", "fullGuard", "excludedPaths")},
        "callers": {rule: _WHY[rule] for rule in
                    ("level", "tools", "fullGuard", "excludedPaths", "callerLimit",
                     "declaredChanges", "noCrewOut")},
    }
    remembers = True          # resume <thread_id>, verified across two turns
    # `resume <id>` with and without --approve-for-me and another -m, both
    # ways, recalled a marker from the first turn: recorded against 0.171.0
    # in tests/fixtures/resume/codex-level-and-model.json (M2). A model
    # change makes Codex emit an `error` item (a warning that the session was
    # recorded with another model) and then answer normally.
    carries_session_across = frozenset({"level", "model"})
    #: Two silence limits (multi-agent M10): its stream says when an item
    #: starts and completes (tests/fixtures/quiet/codex-sleep-150.json).
    watches_work = True

    # Codex's own spelling of "do not stop to ask", as used by omarchy-agent.
    def __init__(self, model: str | None = None, spoken: bool = True,
                 cwd: str | None = None, full_auto: bool | None = None,
                 ask_permission: bool = True, effort: str | None = None,
                 named: str = ""):
        self.model = model
        #: Which extra agent this is, so a question the desktop tools put on
        #: screen is filed as that agent's. Empty for the main agent.
        self.named = named
        #: Agent Voice's desktop tools (plan 12a), set by the daemon from
        #: desktopTools exactly as for Claude.
        self.desktop_tools = False
        #: The notes tools (crew_mcp.py, Phase 14): always, since Codex can
        #: take an MCP server; guarded on this agent's own level.
        self.crew_tools = True
        #: The Guide's point-at tools (tour_mcp.py, walkthrough plan W4).
        #: Set for the Guide and nobody else; no setting turns it on.
        self.guide_tools = False
        #: Codex's read-only sandbox, whatever the level: set for the Guide
        #: (W5), which explains and points and never changes a file.
        self.read_only = False
        #: The servers in Codex's own config.toml this agent is switched on
        #: for (phase M10): name -> the digest of the definition approved
        #: (tooldetect.spec_digest), set by the daemon. Every other server
        #: there, and one whose definition no longer matches, is started
        #: with enabled=false: see _argv.
        self.mcp_on: dict = {}
        #: The skills switched off for this agent where Codex looks (phase
        #: M11, skillscan.native_off): one `-c skills.config=[...]` with
        #: enabled=false for each, which Codex merges with any in its
        #: config.toml (tests/fixtures/skills/spike-m11.json). Its own
        #: Agent Voice skills reach it as the index, so naming them here
        #: only keeps a same-named one of Codex's from showing beside them.
        self.skills_off: tuple = ()
        #: Why those could not be named, or "": then no turn starts.
        self.skills_unknown: str = ""
        self.effort = effort
        self.spoken = spoken
        self.cwd = cwd
        # --approve-for-me is Codex's unattended mode. Without it Codex uses
        # its own default, which asks -- and with no terminal to ask in, a
        # turn that needs approval stalls until the adapter is cancelled.
        # That fails closed, which is the right direction. The flag itself is
        # read off `--help` rather than observed, which is a hypothesis and
        # not a contract -- unlike the event envelope below, which was
        # recorded from a real turn.
        self.full_auto = (not ask_permission) if full_auto is None else full_auto
        #: What it was asked for, kept as given: the daemon's reconcile_agent
        #: compares this to decide whether a refresh may keep the adapter.
        #: Without it every idle refresh rebuilt a Codex main agent and threw
        #: away its conversation (found in Phase 8, fixed in Phase 9).
        self.ask_permission = ask_permission
        self._proc: subprocess.Popen | None = None
        self._lock = threading.Lock()

    def available(self) -> bool:
        """Installed AND signed in.

        An unauthenticated Codex reaches `thread.started` and then 401s five
        times per transport before failing the turn, so it would narrate an
        auth error rather than answer. Absent is the more useful verdict:
        the loop falls back to echoing instead.
        """
        if not installed("codex"):
            return False
        home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
        return (home / "auth.json").exists()

    # --- an application agent's launch (E6c; G1 items 9, 10, 11) ------------

    def _claimed(self) -> bool:
        """True when this launch's id is one an application agent claims
        (runtime.Config.app_claimed). A lookup that fails counts as claimed.
        Only None and "" are no id; any other value that is not a string
        (0, False, [], bytes, a list) counts as claimed, so _app_words
        refuses it -- read as no id, it would get a voice agent's launch."""
        if self.named is None or (isinstance(self.named, str) and self.named == ""):
            return False
        if not isinstance(self.named, str):
            return True
        try:
            from runtime import Config
            return bool(Config().app_claimed(self.named))
        except Exception:  # noqa: BLE001 -- unsure is refused, not let through
            return True

    def _app_words(self) -> tuple[str, str] | None:
        """None for an agent that is not an application agent; else its
        caller word and the fingerprint it is started under.

        It is one when it was handed a caller or a fingerprint, or when its
        id is one an application agent claims -- never only from the caller
        word, so a launch that lost its caller is not taken for a voice
        agent's. Then a missing, empty or malformed id, caller or
        fingerprint is LaunchRefused: nothing is started.

        Whether a word was handed over is decided before anything is made of
        it: any value but None or "" -- bytes, a number, any object -- marks
        an application agent's launch, and one that is not a proper word is
        then refused. Read the other way round, a malformed caller would
        count as no caller, and an id no manifest claims would get a voice
        agent's launch (G1 item 9: a caller with no id is denied)."""
        from permission_hook import _FP_WORD, _ID_WORD, PERSON_CALLER
        raw_caller, raw_fp = self.caller, self.app_fingerprint
        handed = any(v is not None and not (isinstance(v, str) and v == "")
                     for v in (raw_caller, raw_fp))
        if not handed and not self._claimed():
            return None
        caller = raw_caller if isinstance(raw_caller, str) else None
        fingerprint = raw_fp if isinstance(raw_fp, str) else None
        named = self.named if isinstance(self.named, str) else ""
        if not _ID_WORD.fullmatch(named) or not fingerprint \
                or not _FP_WORD.fullmatch(fingerprint):
            raise LaunchRefused("Agent Voice did not start it: an application agent needs its "
                                "own id and the approval it is started under.")
        if not caller or (caller != PERSON_CALLER and not _ID_WORD.fullmatch(caller)):
            raise LaunchRefused("Agent Voice did not start it: an application agent is started "
                                "only for someone, the person or an agent, and this launch "
                                "did not say who.")
        return caller, fingerprint

    def _app_check(self) -> None:
        """The check every launch of an application agent makes, read fresh
        (runtime.app_launch_check: the caller, the approval and fingerprint,
        the person's program, and this adapter's support table for that
        caller). LaunchRefused with its reason; nothing for any other agent.
        Codex starts a process for every turn, so this runs before each one.
        With APP_SUPPORT as it is, it refuses every application agent."""
        app = self._app_words()
        if app is None:
            return
        caller, fingerprint = app
        from runtime import app_launch_check
        why = app_launch_check(self.named, fingerprint, caller, self).why
        if why:
            raise LaunchRefused(f"Agent Voice did not start it: {why}.")

    def _argv(self, text: str, session_id: str | None) -> list[str]:
        # Phase M17: the person's extra flags, checked here, at launch,
        # against what is never passed (launch_extras). Straight after
        # `exec`: a flag that wants a value and was given none then meets
        # `--json`, which clap will not take as a value, so Codex says so
        # instead of starting -- placed before `resume ID` it would take
        # `resume`, and the session id would become the request.
        argv = ["codex", "exec", *self._extras_argv(), "--json", "--skip-git-repo-check"]
        if getattr(self, "ephemeral", False):
            # A quiet side turn (Phase 16, ask_agent): no session file kept.
            argv.append("--ephemeral")
        if self.model:
            argv += ["-m", self.model]
        if self.effort and self.effort in self.efforts():
            argv += ["-c", f'model_reasoning_effort="{self.effort}"']
        if self.read_only:
            argv += ["--sandbox", "read-only"]
        elif self.full_auto:
            argv.append("--approve-for-me")
        # An application agent's servers always run decide() (--guard), at
        # every level, Trusted included, and carry its two guard words, so
        # their tools stop the moment its approval does (G1 items 9, 10).
        # Codex has no hook, so there is nowhere else for that to happen.
        app = self._app_words()
        caller, fingerprint = app if app is not None else ("", "")
        guard = not self.full_auto or app is not None
        if self.desktop_tools:
            # Codex has no hook to ask through, so below "trusted" the server
            # asks itself (--guard); Codex's own approval is turned off for it
            # because in `exec` it cannot ask and refuses every change.
            from desktop_mcp import codex_config
            argv += codex_config(self.name, self.named, guard=guard,
                                 caller=caller, fingerprint=fingerprint)
        servers = config_servers()
        if servers is None:
            # Its servers cannot all be named, so some would start with
            # their switch off: no turn rather than that (Codex review).
            raise ConfigUnaccounted(
                "Codex's config.toml cannot be read whole, so Agent Voice cannot switch its MCP "
                "servers off; Codex was not started. Make the file smaller, or fix it.")
        import re
        from tooldetect import spec_digest
        for name, spec in servers.items():
            if (self.mcp_on or {}).get(name) == spec_digest(spec):
                continue                    # switched on, as approved
            if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", name):
                # `-c` cannot name it (a dotted path; quoting is refused
                # too, tried against 0.171.0), so Codex would start it with
                # its switch off: no turn until it is switched on or renamed
                # (Codex review of M10, pass 2).
                shown = name if re.fullmatch(r"[\w .:@+-]{1,64}", name) else "one of its servers"
                raise ConfigUnaccounted(
                    f"Codex's config.toml has a server Agent Voice cannot switch off ({shown}), "
                    f"so Codex was not started. Turn it on for this agent, or rename it.")
            # Found in the user's own config.toml and not switched on
            # for this agent, or changed since it was (phase M10):
            # Codex would start it otherwise. Read now, not from the
            # last scan, so a server added or rewritten since is off
            # from its first turn -- and only names that are there,
            # because naming one that is not stops Codex from starting
            # at all ("invalid transport"). Recorded in
            # tests/fixtures/tools/codex-mcp-enabled.json.
            argv += ["-c", f"mcp_servers.{name}.enabled=false"]
        if self.skills_unknown:
            raise ConfigUnaccounted(f"{self.skills_unknown} Codex was not started.")
        off = [n for n in (self.skills_off or ()) if re.fullmatch(SKILL_REF, n)]
        if off:
            # A name is quoted as a TOML string; SKILL_REF admits no quote or
            # backslash, so nothing in it can end the string early.
            argv += ["-c", "skills.config=[" + ",".join(
                f'{{name="{n}",enabled=false}}' for n in sorted(off)) + "]"]
        if self.crew_tools:
            # Below Trusted the notes server asks for itself (--guard), on
            # Codex's own level, not on the desktop server's condition: with
            # desktopTools off a Codex agent below Trusted still gets it
            # (merged plan, Phase 8 corrections; A14-3).
            import crew_mcp
            argv += crew_mcp.codex_config(self.name, self.named, guard=guard,
                                          caller=caller, fingerprint=fingerprint)
        if self.guide_tools:
            # The Guide's point-at tools (W4): nothing in them asks.
            import tour_mcp
            argv += tour_mcp.codex_config(self.name, self.named)
        # Every option goes BEFORE `resume`: the resume subcommand rejects
        # --approve-for-me ("unexpected argument"), which failed every turn
        # after the first for a trusted Codex agent. Checked against
        # codex-cli 0.170.0 on 2026-11-18, with -m and -c alike.
        if session_id:
            argv += ["resume", session_id]
        # The prompt is NOT appended: it goes to stdin, because argv is world
        # readable through /proc/<pid>/cmdline. `codex exec` with no trailing
        # prompt reads one from stdin -- verified against the real CLI.
        return argv

    def handed_servers(self) -> list[dict]:
        """What _argv hands this process (phase M16), by the same tests:
        Agent Voice's own servers, the config.toml servers switched on as
        approved, and every other config.toml server, started switched off.
        Read now, as _argv reads it; an unreadable file names none."""
        out = []
        if self.desktop_tools:
            out.append({"name": "agentvoice-desktop", "source": "agentvoice", "on": True})
        if self.crew_tools:
            out.append({"name": "agentvoice-crew", "source": "agentvoice", "on": True})
        if self.guide_tools:
            out.append({"name": "agentvoice-tour", "source": "agentvoice", "on": True})
        try:
            from tooldetect import spec_digest
            servers = config_servers() or {}
            for name, spec in sorted(servers.items()):
                on = (self.mcp_on or {}).get(name) == spec_digest(spec)
                out.append({"name": name, "source": "found", "on": on})
        except Exception:               # noqa: BLE001 -- shown as nothing found
            pass
        return out

    @classmethod
    def models(cls) -> list[dict]:
        """Model choices for the settings: Codex's own list, best first."""
        out = []
        for m in codex_models():
            name = str(m.get("display_name") or m["slug"])
            about = str(m.get("description") or "").rstrip(".")
            out.append({"value": m["slug"],
                        "label": f"{name} — {about}" if about else name})
        return out

    def efforts(self) -> tuple[str, ...]:
        """The reasoning levels the model in force takes, from Codex's list.

        Its own default when none is chosen. A model the list does not know
        gets none: a level Codex would reject is worse than no slider.
        """
        want = (self.model or "").strip() or codex_default_model()
        for m in codex_models():
            if m["slug"] == want:
                return tuple(str(level["effort"]) for level in
                             m.get("supported_reasoning_levels") or []
                             if isinstance(level, dict) and level.get("effort"))
        return ()

    def why_unavailable(self) -> str:
        if not installed("codex"):
            return not_installed("codex")
        return "codex is not signed in — run: codex login"

    def send(self, text: str, session_id: str | None = None) -> Iterator[Chunk]:
        try:
            # An application agent: refused before anything is read or
            # started when its launch check fails (E6c).
            self._app_check()
            argv = self._argv(text, session_id)
            # Phase M17: its own environment variables, checked like its flags.
            env = self._popen_env()
        except (ConfigUnaccounted, LaunchRefused) as e:
            yield Chunk(error=str(e))
            return
        prompt = self.with_preamble(text)
        try:
            # stdin carries the prompt and is then closed. Closing was always
            # required -- `codex exec` otherwise waits on it ("Reading
            # additional input from stdin...") and never returns -- and the
            # prompt now rides the same channel rather than argv, which any
            # local account can read out of /proc.
            proc = subprocess.Popen(argv, cwd=self.cwd, env=env, stdin=subprocess.PIPE,
                                    start_new_session=True,
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                    text=True, bufsize=1)
        except OSError as e:
            yield Chunk(error=f"could not start codex: {e}")
            return
        self._launched(argv, proc)          # phase M16: Agent details → Advanced
        feed(proc, prompt)

        # Drained in the background from here on: stderr is a 64KB pipe
        # and it is not read until stdout ends, so a chatty CLI fills it,
        # blocks on its next write, and stops producing stdout -- which the
        # watchdog then reports as "stopped responding".
        errors = Drain(proc.stderr)

        with self._lock:
            self._proc = proc
        dog = Watchdog(proc, self.idle_timeout_s, work_s=self.work_timeout_s,
                       unattended=self.unattended)
        #: For the daemon to poke while a tool call of this turn waits on it
        #: (a collaboration question, Phase 16).
        self.watchdog = dog

        spoken_any = False
        incomplete = ""
        tools_seen: set[str] = set()
        started: set[str] = set()
        try:
            for line in proc.stdout:
                dog.poke()
                line = line.strip()
                if not line or not line.startswith("{"):
                    continue          # codex interleaves plain log lines
                try:
                    msg = json.loads(line)
                except json.JSONDecodeError:
                    continue

                kind = msg.get("type", "")

                if kind == "thread.started":
                    yield Chunk(session_id=msg.get("thread_id"))

                elif kind == "error":
                    # Retry chatter is noisy but not terminal; only turn.failed
                    # ends the turn.
                    continue

                elif kind == "turn.failed":
                    err = (msg.get("error") or {}).get("message") or "codex turn failed"
                    yield Chunk(error=str(err))

                elif kind.startswith("item."):
                    item = msg.get("item") or msg
                    itype = str(item.get("type", ""))
                    watch_item(dog, kind, item)
                    yield from activity_chunks(kind, item, started)
                    if "tool" in itype or "command" in itype:
                        # Announced once, on whichever event arrives first.
                        if itype not in tools_seen:
                            tools_seen.add(itype)
                            yield Chunk(tool=item.get("name") or itype)
                        continue
                    if itype in _NOT_SPEECH:
                        continue
                    found = _harvest_text(item)
                    if not found.strip():
                        continue
                    # Only `item.completed`. `item.started` and `item.updated`
                    # carry the same item again as it grows, so harvesting all
                    # three said the answer two or three times over.
                    if kind == "item.completed":
                        spoken_any = True
                        yield Chunk(text=found)
                    else:
                        # Kept in case nothing ever completes. A silent turn is
                        # the one failure a voice interface cannot report.
                        incomplete = found

                elif kind == "turn.completed":
                    pass

            if not spoken_any and incomplete.strip():
                yield Chunk(text=incomplete)
                spoken_any = True

            code = proc.wait()
            if dog.fired:
                # Killed for going quiet. Indistinguishable from a cancel by
                # exit code alone, and silence is the one thing a voice
                # interface must never answer with.
                yield Chunk(error=hung_error("codex", dog))
                return
            if code in KILL_CODES and not self._we_stopped(proc):
                # HPB round 2: killed from outside, mid-answer or before it:
                # an error and no `done`, so no half answer is handed on.
                yield Chunk(error=cut_short_error("codex", code))
                return
            if code != 0 and not spoken_any and code not in KILL_CODES:
                err = errors.text().splitlines()
                yield Chunk(error=(err[-1] if err else f"codex exited {code}"))
        finally:
            dog.stop()
            with self._lock:
                self._proc = None
            for stream in (proc.stdout, proc.stderr):
                try:
                    stream.close()
                except Exception:
                    pass

        yield Chunk(done=True)

    def _we_stopped(self, proc) -> bool:
        """Whether cancel() stopped `proc` (HPB round 2)."""
        with self._lock:
            return getattr(self, "_stopped_proc", None) is proc

    def cancel(self) -> None:
        with self._lock:
            proc = self._proc
            # Marked under the lock its turn registers the process under, so
            # the turn tells our stop from a kill from outside (HPB round 2).
            self._stopped_proc = proc
        if proc and proc.poll() is None:
            stop_tree(proc, signal.SIGTERM)
