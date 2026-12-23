"""Gemini CLI, headless.

Deliberately uses plain text output rather than `-o stream-json`: guessing an
event schema produces an adapter that looks right and silently yields nothing,
which is the worst failure mode available. Plain stdout has no schema to get
wrong. The cost is losing tool-call visibility and token counts.

Watched against a live turn on 2026-09-22, which corrected three guesses:

  - auth lives at security.auth.selectedType, not the selectedAuthType this
    used to grep for, so a configured Gemini was reported as absent;
  - headless runs refuse outright in a folder the CLI has not been told to
    trust, and the project directory is the user's to choose, so it will
    usually be one Gemini has never seen;
  - the CLI prints "Warning: 256-color support not detected" on stdout, which
    this would have handed to the speaker and said out loud.

Google discontinued Gemini CLI for individual *Code Assist* accounts in June
2026 (IneligibleTierError, UNSUPPORTED_CLIENT) and points them at Antigravity.
An AI Studio API key still drives this CLI -- that is a different product from
the OAuth login that was withdrawn -- so the check below accepts a key and
refuses the login path rather than reporting a backend that 401s every turn.

Folder trust, as observed against gemini-cli 0.60.0 on 2026-10-01:

  - `security.folderTrust.enabled` defaults to **true**, and a folder with no
    rule is untrusted, not unknown: `isTrustedFolder()` ends in
    `return isTrusted ?? false`.
  - the decision lives in ~/.gemini/trustedFolders.json (0600) as
    path -> TRUST_FOLDER | TRUST_PARENT | DO_NOT_TRUST. It is permanent, not
    per session or per boot, and it is matched by *longest prefix* on
    symlink-resolved paths -- so trusting a directory once covers everything
    beneath it, and a DO_NOT_TRUST on an ancestor distrusts every project
    under it until a longer rule overrides it.
  - an untrusted headless run does not hang, which this used to say. It
    prints `Approval mode overridden to "default" because the current folder
    is not trusted`, then refuses with exit **55** and names the three ways
    out: `--skip-trust`, GEMINI_CLI_TRUST_WORKSPACE=true, or trusting the
    folder in interactive mode. There is no `gemini trust` subcommand in
    this version.
  - `--skip-trust` is not a weaker form of the environment variable: in the
    bundle it *is* `process.env["GEMINI_CLI_TRUST_WORKSPACE"] = "true"`.

What trust gates is the repo's own ability to run things: project hooks,
workspace skills, project agents, stdio MCP servers, and MCP auto-approval.
So asserting it below is what lets an unfamiliar repo in projectDir load its
own `.gemini/settings.json` -- see the note at the call site.
"""
from __future__ import annotations

import json
import os
import signal
import subprocess
import threading
from pathlib import Path
from typing import Iterator

from .base import (
    Adapter, Chunk, Drain, Watchdog, feed, installed, not_installed,
    stop_tree,
    KILL_CODES,
    cut_short_error,
)
from .listed_models import ListedModels, parse_gemini

#: `gemini --list-models`, read through a file kept fresh on a thread.
MODELS = ListedModels("gemini", ["gemini", "--list-models"], parse_gemini)


#: What `gemini -p` exits with in a folder it does not trust. Observed, not
#: documented: 0.60.0 prints the trust message and exits 55 before the model
#: is asked anything.
TRUST_EXIT = 55


def _gemini_home() -> Path:
    """Where the CLI keeps its own state. GEMINI_CLI_HOME relocates it."""
    return Path(os.environ.get("GEMINI_CLI_HOME") or Path.home())


def _folder_trust_enabled() -> bool:
    """`security.folderTrust.enabled`, which defaults to true in 0.60.0."""
    try:
        data = json.loads((_gemini_home() / ".gemini/settings.json").read_text())
    except (OSError, ValueError):
        return True
    trust = ((data.get("security") or {}).get("folderTrust") or {})
    value = trust.get("enabled")
    return True if value is None else bool(value)


# The one refusal a *different* folder can escape: nothing has been written
# about this path, so a project folder that is trusted works. An explicit
# DO_NOT_TRUST on an ancestor is inherited by everything beneath it, and the
# advice has to differ -- see why_unavailable.
NEVER_ASKED = "Gemini has never been asked about this folder"


def folder_trust(path: str) -> tuple[bool, str]:
    """Is `path` a folder Gemini has been told to trust, and why.

    The same resolution the CLI does, read out of its own files rather than
    guessed, because the answer decides whether a turn can run at all: an
    untrusted folder makes `gemini -p` exit 55 without asking the model
    anything. Mirrored here so the panel can say so before a turn instead of
    reporting exit 55 afterwards.

    Checked against gemini-cli 0.60.0's `checkPathTrust`/`isPathTrusted`:

      - GEMINI_RESTRICTED_MODE=true, or TRUST_WORKSPACE=false, wins and
        distrusts; TRUST_WORKSPACE=true wins and trusts. Both are the user's
        own environment, not ours -- agentvoice used to set the second one
        itself for every folder, which handed an unfamiliar repo its own
        hooks, skills, project agents and stdio MCP servers on the first
        turn. That is exactly what folder trust is for, so it is theirs to
        answer now.
      - with the feature disabled in settings, everything is trusted.
      - otherwise ~/.gemini/trustedFolders.json decides, by *longest prefix*
        over real (symlink-resolved) paths. TRUST_PARENT means the rule's
        parent directory. A DO_NOT_TRUST on an ancestor therefore distrusts
        every project beneath it until a longer rule overrides it.
      - no rule at all is untrusted, not unknown: the CLI ends in
        `return isTrusted ?? false`.
    """
    if (os.environ.get("GEMINI_RESTRICTED_MODE") == "true"
            or os.environ.get("GEMINI_CLI_TRUST_WORKSPACE") == "false"):
        return False, "GEMINI_RESTRICTED_MODE is set"
    if os.environ.get("GEMINI_CLI_TRUST_WORKSPACE") == "true":
        return True, "GEMINI_CLI_TRUST_WORKSPACE=true is set in your environment"
    if not _folder_trust_enabled():
        return True, "folder trust is turned off in ~/.gemini/settings.json"

    try:
        rules = json.loads(
            (_gemini_home() / ".gemini/trustedFolders.json").read_text())
    except (OSError, ValueError):
        rules = {}
    if not isinstance(rules, dict):
        rules = {}

    def real(p: str) -> Path:
        try:
            return Path(p).expanduser().resolve()
        except (OSError, RuntimeError, ValueError):
            return Path(p)

    here = real(path)
    best_len, best_level, best_rule = -1, None, ""
    for rule, level in rules.items():
        if not isinstance(rule, str) or not isinstance(level, str):
            continue
        effective = real(str(Path(rule).parent)
                         if level == "TRUST_PARENT" else rule)
        if here == effective or effective in here.parents:
            if len(rule) > best_len:
                best_len, best_level, best_rule = len(rule), level, rule
    if best_level in ("TRUST_FOLDER", "TRUST_PARENT"):
        return True, f"trusted by the rule for {best_rule}"
    if best_level == "DO_NOT_TRUST":
        return False, f"{best_rule} is marked DO_NOT_TRUST, and that covers this folder"
    return False, NEVER_ASKED


# --- application agents (E6g; G1 items 9, 11) ------------------------------------
#
# Why each rule is refused on Gemini, read from this adapter and from
# gemini-cli 0.74.1's own bundle (its policies/plan.toml and yolo.toml, its
# hook runner and its GEMINI.md loader), never from a recorded turn: a row
# says "enforced" only where a recorded turn shows it, and none can be: Gemini
# CLI no longer runs a turn for an individual Code Assist sign-in (NO_TURN).
# Each reason is at most 200 characters, the most appagents.backend_refusal
# shows the person.
#
# What Gemini has that could carry a rule, and why it does not yet:
#   - BeforeTool hooks (a command before each tool, which can block it) could
#     run Agent Voice's guard, but the guard (permission_hook.py) reads only
#     Claude Code's hook input and tool names; Gemini's are its own
#     (read_file, write_file, replace, run_shell_command, glob, grep_search,
#     list_directory, read_many_files, web_fetch, google_web_search,
#     save_memory, activate_skill, MCP tools). fullGuard, excludedPaths,
#     callerLimit and declaredChanges all wait on that guard.
#   - The policy engine (`--admin-policy` files, the highest tier) and system
#     settings (GEMINI_CLI_SYSTEM_SETTINGS_PATH: tools.core, MCP servers,
#     context file names) could narrow the tool set, but rules match a tool's
#     arguments as text, which cannot judge a path the way G1 item 5 does
#     (written and resolved, every file a search reads).
#   - Its approval modes are not Agent Voice's levels: plan mode's own policy
#     lets a headless run write plan files and call exit_plan_mode
#     (`interactive = false` -> allow), and yolo allows every tool.
#: Said in every row: whatever Gemini could enforce, no turn can show it while
#: the CLI refuses the sign-in (the error, sanitized, is
#: tests/fixtures/app-agents/gemini/cli-refuses-account.json, not a turn).
NO_TURN = "; and no turn can be recorded: Gemini CLI refuses Code Assist for individuals"
_LEVEL = ("refused: Gemini's approval modes are not Agent Voice's guard: plan mode lets a "
          "headless run leave it, yolo allows all" + NO_TURN)
_TOOLS = ("refused: Gemini gets no tool list or policy, so it has its shell, writes, web, "
          "memory, and any MCP, skills, GEMINI.md" + NO_TURN)
_FULL_GUARD = ("refused: nothing hands Gemini the permission hook, which reads only Claude "
               "Code's tool names, so no tool reaches it" + NO_TURN)
_EXCLUDED = ("refused: no guard judges reads; Gemini's policy rules match arguments as text, "
             "blind to links and to what a search reads" + NO_TURN)
_CALLER_LIMIT = ("refused: no channel for the caller word: Gemini runs no guard of Agent "
                 "Voice's to carry it, so lower-wins cannot run" + NO_TURN)
_DECLARED = ("refused: nothing judges writes or commands against declared changes: yolo runs "
             "all, plan refuses all but plan files" + NO_TURN)
_NO_CREW_OUT = ("refused: no crew server, but at Trusted its shell can run agentvoice and its "
                "file tools reach the runtime folder" + NO_TURN)


class Gemini(Adapter):
    name = "gemini"

    #: Which application agent rules Gemini enforces (G1 item 11): none, each
    #: with its reason above. A manifest on Gemini is refused naming the first
    #: rule it needs (appagents.backend_refusal, at build and at every launch),
    #: and send() refuses again before starting a process (_app_refusal).
    APP_SUPPORT = {
        "person": {
            "level": _LEVEL,
            "tools": _TOOLS,
            "fullGuard": _FULL_GUARD,
            "excludedPaths": _EXCLUDED,
        },
        "callers": {
            "level": _LEVEL,
            "tools": _TOOLS,
            "fullGuard": _FULL_GUARD,
            "excludedPaths": _EXCLUDED,
            "callerLimit": _CALLER_LIMIT,
            "declaredChanges": _DECLARED,
            "noCrewOut": _NO_CREW_OUT,
        },
    }

    def __init__(self, model: str | None = None, spoken: bool = True,
                 cwd: str | None = None, approval_mode: str | None = None,
                 ask_permission: bool = True, named: str = ""):
        self.model = model
        self.spoken = spoken
        self.cwd = cwd
        #: The agent's id, "" for the main agent and for a throwaway turn
        #: (chat naming). Taken so that a launch whose id an application agent
        #: claims is refused even when it lost its caller word and fingerprint
        #: (G1 item 9; _app_refusal). Nothing else here reads it.
        self.named = named
        # There is no way to prompt from here, so asking for permission means
        # choosing the mode that cannot act: `plan` is Gemini's documented
        # read-only mode. `yolo` is the unattended one and is only used when
        # the user has explicitly turned the guard off.
        self.approval_mode = approval_mode or ("plan" if ask_permission else "yolo")
        #: Compared by the daemon's reconcile_agent; see Codex for why.
        self.ask_permission = ask_permission
        self._proc: subprocess.Popen | None = None
        self._lock = threading.Lock()

    #: Withdrawn for individuals in June 2026. Present in settings long after
    #: it stopped working, so treating it as usable means narrating an auth
    #: error once per sentence -- exactly what available() exists to prevent.
    DEAD_AUTH = {"oauth-personal", "LOGIN_WITH_GOOGLE"}

    def available(self) -> bool:
        if not installed("gemini"):
            return False
        # An untrusted folder is the same kind of fact as a missing login: the
        # turn cannot run, and it fails with exit 55 before the model is asked
        # anything. Reported as unavailable so the panel says why *before* a
        # turn rather than narrating a number afterwards.
        if not self._trusted():
            return False
        # An unauthenticated Gemini fails on every turn, so treat it as absent
        # rather than as a backend that errors once per sentence.
        return self.signed_in()

    @classmethod
    def signed_in(cls) -> bool:
        """Whether Gemini has a sign-in that can still answer a turn."""
        if any(os.environ.get(k) for k in
               ("GEMINI_API_KEY", "GOOGLE_GENAI_USE_VERTEXAI", "GOOGLE_GENAI_USE_GCA")):
            return True
        settings = os.path.expanduser("~/.gemini/settings.json")
        try:
            with open(settings) as handle:
                data = json.load(handle)
        except (OSError, ValueError):
            return False
        auth = ((data.get("security") or {}).get("auth") or {})
        chosen = auth.get("selectedType") or data.get("selectedAuthType")
        return bool(chosen) and chosen not in cls.DEAD_AUTH

    @classmethod
    def models(cls) -> list[dict]:
        """Gemini's own list, offered only once Gemini can run a turn here:
        a list for a CLI that cannot sign in would invite a choice that does
        nothing."""
        if not installed("gemini") or not cls.signed_in():
            return []
        return MODELS.get()

    def _trusted(self) -> bool:
        return folder_trust(self.cwd or os.getcwd())[0]

    def why_unavailable(self) -> str:
        if not installed("gemini"):
            return not_installed("gemini")
        trusted, why = folder_trust(self.cwd or os.getcwd())
        if not trusted:
            where = self.cwd or os.getcwd()
            home = str(Path.home())
            # Named in full, because the fix is per folder and permanent: one
            # interactive run in that directory writes the answer to
            # ~/.gemini/trustedFolders.json and it is never asked again.
            #
            # Which fix to name depends on *why*, and getting that wrong sends
            # someone somewhere that cannot work. An explicit DO_NOT_TRUST is
            # inherited by every folder beneath it until a longer rule
            # overrides it, so when home carries one, "set a project folder"
            # is advice that changes nothing: the new folder inherits the
            # same refusal. Only an unasked-about home is escaped that way.
            if why != NEVER_ASKED:
                return (f"gemini does not trust {where} ({why}) — that covers "
                        f"every folder inside it, so run `gemini` in the one "
                        f"you want and say yes, which overrides it there")
            # Home is the one folder that cannot be trusted more specifically
            # than itself, so it gets its own sentence.
            if where == home:
                return (f"gemini does not trust {where} ({why}) — and that is "
                        f"your home directory, so set a project folder in "
                        f"Agent Voice settings instead")
            return (f"gemini does not trust {where} ({why}) — run `gemini` in "
                    f"that folder once and say yes; it is remembered")
        settings = os.path.expanduser("~/.gemini/settings.json")
        try:
            with open(settings) as handle:
                data = json.load(handle)
        except (OSError, ValueError):
            return "gemini has no auth configured — run: gemini"
        auth = ((data.get("security") or {}).get("auth") or {})
        chosen = auth.get("selectedType") or data.get("selectedAuthType")
        if chosen in self.DEAD_AUTH:
            # The single most likely reason today, and the one nobody would
            # guess from a silent fallback to echoing.
            return ("Google withdrew this Gemini login in June 2026 — "
                    "use an API key, or switch to Antigravity")
        return "gemini has no auth configured — run: gemini"

    def _argv(self, text: str, session_id: str | None) -> list[str]:
        """The command line, without the prompt (phase M16 split this out of
        send(), so Agent details shows what send() runs)."""
        # An empty `-p` forces headless mode and the prompt arrives on stdin,
        # which --help describes as "appended to input on stdin (if any)" and
        # a real turn confirms. Out of argv, where /proc exposes it to any
        # local account.
        argv = ["gemini", "-p", "", "--approval-mode", self.approval_mode]
        if self.model:
            argv += ["-m", self.model]
        return argv

    def _claimed(self, named) -> bool:
        """True when `named` is an id an application agent claims (an approval
        entry or a manifest folder: runtime.Config.app_claimed, a name lookup).
        "" is not; anything that is not a string is. A lookup that raises is
        left to the caller's catch, which refuses."""
        if named == "":
            return False
        if not isinstance(named, str):
            return True
        from runtime import Config
        return bool(Config().app_claimed(named))

    def _app_refusal(self) -> str:
        """Why this launch is not started as an application agent, "" when it
        is not one or may be.

        It is one when it was handed a caller word or a fingerprint (anything
        but the empty string, a non-string included), or when its id is one
        an application agent claims (G1 item 9), so a launch that lost both
        words is not taken for a voice agent's. Then every rule for its side
        of the table (person or callers) must be "enforced", not only those
        this manifest needs: the adapter never sees the manifest, so it asks
        for the most any manifest could need. And a launch with no id, no
        caller or no fingerprint of the right shape is malformed, whatever
        the table says. The daemon checks first (program_refusal,
        app_launch_check); this is the last word before a process exists.
        Every read is inside the catch: a marker or a check that raises
        refuses."""
        try:
            caller, fingerprint, named = self.caller, self.app_fingerprint, self.named
            if caller == "" and fingerprint == "" and not self._claimed(named):
                return ""
            import appagents
            from permission_hook import _FP_WORD, _ID_WORD
            from runtime import PERSON_CALLER
            who = "person" if caller == PERSON_CALLER else "callers"
            table = self.APP_SUPPORT
            why = appagents.table_problem(table)
            if why:
                return f"Agent Voice did not start it on gemini: {why}."
            for rule in appagents.RULES[who]:
                answer = table[who][rule]
                if answer != appagents.ENFORCED:
                    side = "for you" if who == "person" else "for other agents"
                    return (f"Agent Voice did not start it: gemini cannot enforce {rule} "
                            f"{side}: {answer[len(appagents.REFUSED):].strip()}")
            if not (isinstance(named, str) and _ID_WORD.fullmatch(named)
                    and isinstance(fingerprint, str) and _FP_WORD.fullmatch(fingerprint)):
                return ("Agent Voice did not start it: an application agent needs its own id "
                        "and the approval it is started under.")
            if not (isinstance(caller, str)
                    and (caller == PERSON_CALLER or _ID_WORD.fullmatch(caller))):
                return ("Agent Voice did not start it: an application agent is started only "
                        "for someone, the person or an agent, and this launch did not say who.")
            return ""
        except Exception as e:  # noqa: BLE001 -- unsure is refused, not let through
            return (f"Agent Voice did not start it: whether gemini may run an application "
                    f"agent could not be checked ({type(e).__name__})")

    def send(self, text: str, session_id: str | None = None) -> Iterator[Chunk]:
        # An application agent on Gemini starts no process while its support
        # table refuses a rule: nothing below would enforce it (E6g).
        why = self._app_refusal()
        if why:
            yield Chunk(error=why)
            return
        prompt = self.with_preamble(text)
        argv = self._argv(text, session_id)

        # No trust override. This used to set GEMINI_CLI_TRUST_WORKSPACE=true
        # for whatever folder it was pointed at -- which is the same thing the
        # CLI's own `--skip-trust` does, and it is offered for headless use,
        # but it switches on precisely what folder trust exists to withhold:
        # the folder's own hooks, skills, project agents and stdio MCP
        # servers. `projectDir` is an arbitrary directory, often a repository
        # somebody else wrote, so that answer is the user's to give. An
        # untrusted folder is reported by why_unavailable() before a turn
        # starts, and by the exit-55 branch below if one starts anyway.
        try:
            proc = subprocess.Popen(argv, cwd=self.cwd, stdin=subprocess.PIPE,
                                    start_new_session=True,
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                    text=True, bufsize=1)
        except OSError as e:
            yield Chunk(error=f"could not start gemini: {e}")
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
        dog = Watchdog(proc, self.idle_timeout_s)

        got_text = False
        try:
            # Gemini prints prose, and prefixes its own notices. Those are
            # dropped rather than spoken.
            for line in proc.stdout:
                dog.poke()
                stripped = line.strip()
                if not stripped:
                    continue
                if stripped.startswith(("YOLO mode", "Approval mode", "Loaded cached",
                                        "Data collection", "Flushing", "Warning:",
                                        "Warning ")):
                    continue
                got_text = True
                yield Chunk(text=line)
            code = proc.wait()
            if dog.fired:
                # Killed for going quiet. Indistinguishable from a cancel by
                # exit code alone, and silence is the one thing a voice
                # interface must never answer with.
                yield Chunk(error=f"gemini stopped responding after "
                                  f"{dog.idle_s:.0f}s")
                return
            if code == TRUST_EXIT and not got_text:
                # The folder became untrusted between the availability check
                # and the turn, or the check was wrong. Either way the number
                # means one thing, and saying "gemini exited 55" out loud
                # tells nobody anything.
                yield Chunk(error=self.why_unavailable())
                return
            if code in KILL_CODES and not self._we_stopped(proc):
                # HPB round 2: killed from outside, mid-answer or before it:
                # an error and no `done`, so no half answer is handed on.
                yield Chunk(error=cut_short_error("gemini", code))
                return
            if code != 0 and not got_text and code not in KILL_CODES:
                err = errors.text().splitlines()
                yield Chunk(error=(err[-1] if err else f"gemini exited {code}"))
        finally:
            dog.stop()
            with self._lock:
                self._proc = None
            for stream in (proc.stdout, proc.stderr):
                try:
                    stream.close()
                except Exception:
                    pass

        # Gemini's headless mode is one-shot: no session handle to carry, so
        # each turn starts clean. Continuity would need the OpenAI-compatible
        # adapter against a Gemini endpoint instead.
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
