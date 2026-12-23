"""The other nine agents Omarchy knows, as plain-text CLI subprocesses.

None of the nine was installed where this was written, so none of their
headless protocols has been observed. Rather than ship nine speculative
JSON parsers,
this is one adapter with a command template per agent and plain stdout
streaming -- the lowest-common-denominator contract that every one of them
supports.

The templates come from `omarchy-agent`, which already encodes each CLI's
spelling of "do not stop and ask". Where that invocation is interactive (most
of them launch a TUI), the template here uses the CLI's documented
non-interactive form instead and is marked UNVERIFIED: it is a starting point
for someone with that agent installed, not a tested path.

Adapters that have answered a real turn live in their own modules:
claude_code.py, codex.py, gemini.py and antigravity.py. Nothing on this
shared template has, so what each template claims about "do not stop and
ask" is a reading of a --help page, not an observation.
"""
from __future__ import annotations

import shlex
import signal
import subprocess
import threading
from typing import Iterator

from .base import (
    Adapter, Chunk, Drain, Watchdog, feed, installed,
    stop_tree,
    KILL_CODES,
    cut_short_error,
)

#: agent id -> (argv template, verified?). "{prompt}" is substituted.
#:
#: There were ten. Nine are gone, and the reason is worth keeping: a
#: marketplace reviewer pointed out that every one of them put the spoken
#: prompt in argv, where /proc makes it readable by any other local account,
#: and documenting that was rightly not accepted as fixing it. Moving them to
#: stdin needed knowing which of them read a prompt there -- and asking each
#: binary gave no answer: crush crashed, opencode and hermes dropped into an
#: interactive TUI, grok, cursor-agent, muse, omp and pi all stopped at auth
#: or configuration first, and openclaw turned out to be a mise stub rather
#: than an install. A prompt written to a channel a CLI is not reading is a
#: turn that hangs until the watchdog kills it, so the choice was between
#: guessing on nine backends and offering none of them.
#:
#: None had ever answered a live turn; the README called them untested for a
#: year. Adding one back is this table plus one real turn proving where its
#: prompt goes, which is the same bar the four first-class adapters met.
#: Confirmed non-interactive by omarchy-agent's own table:
#:   crush -- `crush run "<prompt>"` never prompts.
#: Everything else is the CLI's documented headless form, untested here.
#:
#: A template with no "{prompt}" is one whose CLI takes the prompt on stdin,
#: which keeps spoken text out of argv -- /proc/<pid>/cmdline is world
#: readable on an ordinary Linux box, so anything passed as an argument can
#: be read by any local account while the turn runs. Opt-in per CLI and not
#: assumed: a prompt written to a channel the CLI is not reading is a turn
#: that hangs until the watchdog kills it. Of these ten, only copilot
#: documents piped stdin and only copilot has been shown to accept it, so the
#: other nine still expose the prompt in argv. That is a known limitation
#: rather than a decision, and each one closes as somebody runs a real turn
#: against it.
TEMPLATES: dict[str, tuple[str, bool]] = {
    # Copilot alone, and only because it was run: `--help` documents piped
    # stdin and a real turn confirmed it. No {prompt}, so the adapter feeds it.
    "copilot":      ("copilot --allow-all", True),
}

# --- application agents (G1 item 11; E6p) -------------------------------------
#
# Each template answers for itself, in APP_TABLES: a template with no entry
# has no table, and an application agent on it is refused whole. Two places
# read a table, and they are handed different things:
#
# - runtime.app_launch_check, before every launch, is handed the adapter
#   instance, so it reads that template's own table (`self.APP_SUPPORT`,
#   set in __init__; None for a template with none or a malformed one);
# - the checks by program name (appagents.program_refusal: the tab, `app
#   list`, the wake roster) get the class, which cannot tell one template
#   from another. So the class's table is the weakest of them all: a row is
#   "enforced" there only when every template's table says so, and a
#   template with no table, or a malformed one, refuses every row
#   (shared_table). A template
#   added later with no table cannot borrow another's answers.
#
# A row says "enforced" only with a recorded turn under
# tests/fixtures/app-agents/<template>/ (tests/test_app_support_copilot.py
# holds it). Copilot has none: it is not signed in on the machine this was
# built on, so no turn could run. Each reason also says what the CLI itself
# lacks, read off `copilot --help` 1.0.121 (the lines relied on are in
# tests/fixtures/app-agents/copilot/help-1.0.121.json): read, not observed,
# and none of it is a reason to say "enforced".

#: The rules a table answers, as appagents.RULES names them (held here so
#: an adapter imports nothing of the daemon's; a test holds the two equal,
#: and a rule missing here makes the table malformed, which refuses).
_RULES = {
    "person": ("level", "tools", "fullGuard", "excludedPaths"),
    "callers": ("level", "tools", "fullGuard", "excludedPaths", "callerLimit",
                "declaredChanges", "noCrewOut"),
}
_ENFORCED = "enforced"
_REFUSED = "refused: "

#: Every reason ends with this: a row flips only with a recorded turn.
_NO_TURN = "no turn recorded: not signed in"

COPILOT_APP_SUPPORT = {
    "person": {
        "level": ("refused: Copilot's levels are only --allow-all kept (trusted) or dropped "
                  "(ask); what -p does at ask with a tool that would ask is from its help; "
                  f"{_NO_TURN}"),
        "tools": ("refused: the template passes no tool list, and Copilot loads its own MCP "
                  f"servers, skills, plugins, hooks and AGENTS.md files; {_NO_TURN}"),
        "fullGuard": ("refused: no Agent Voice guard runs: Copilot gets no hook, "
                      "permission_hook.py knows only Claude Code's tools, and a Copilot hook "
                      f"allows on timeout; {_NO_TURN}"),
        "excludedPaths": ("refused: nothing judges its reads: no guard runs, and Copilot's "
                          "read(path) rules use other globs and skip shell commands; "
                          f"{_NO_TURN}"),
    },
}
COPILOT_APP_SUPPORT["callers"] = {
    **COPILOT_APP_SUPPORT["person"],
    "callerLimit": ("refused: no channel carries the caller word to anything that judges it: "
                    f"no Agent Voice hook or server runs in a Copilot turn; {_NO_TURN}"),
    "declaredChanges": ("refused: nothing judges a write against the declared changes: no "
                        "guard runs, and Copilot's write(path) rules use other globs and skip "
                        f"shell; {_NO_TURN}"),
    "noCrewOut": ("refused: no crew server is attached, but no guard stops its shell running "
                  "agentvoice or writing the crew folders, and its MCP config may name any; "
                  f"{_NO_TURN}"),
}

#: template -> its application agent support table. A template not here
#: has none, so an application agent on it is refused whole.
APP_TABLES: dict[str, dict] = {"copilot": COPILOT_APP_SUPPORT}


def _table_ok(table) -> bool:
    """Whether `table` is a support table, by appagents.table_problem's rule
    (a test holds the two to the same answers): exactly the two maps, each
    naming exactly its rules, each answer "enforced" or "refused: <reason>".
    A table that is not is no table: it refuses whole (G1 item 11)."""
    if not isinstance(table, dict) or set(table) != set(_RULES):
        return False
    for who, rules in _RULES.items():
        row = table[who]
        if not isinstance(row, dict) or set(row) != set(rules):
            return False
        for rule in rules:
            v = row[rule]
            if not isinstance(v, str) or not (
                    v == _ENFORCED or (v.startswith(_REFUSED) and v[len(_REFUSED):].strip())):
                return False
    return True


def own_table(template: str) -> dict | None:
    """`template`'s own support table, or None when it has none or its
    table is malformed (both refuse every application agent on it)."""
    table = APP_TABLES.get(template)
    return table if _table_ok(table) else None


def shared_table(templates, tables) -> dict:
    """The support table the class answers with, for the checks by program
    name, which cannot tell its templates apart: a row is "enforced" only
    when every template in `templates` has a table in `tables` saying so.
    Otherwise it is the first refusing template's answer (by name; the
    template named in it when there is more than one). A template whose
    table is missing or malformed (judged whole, first: _table_ok) counts as
    having none and refuses every row, the person's too; no templates at
    all refuses every row."""
    names = sorted(templates)
    good = {name: tables.get(name) for name in names if _table_ok(tables.get(name))}
    out: dict = {}
    for who, rules in _RULES.items():
        out[who] = {}
        for rule in rules:
            answer = _ENFORCED if names else _REFUSED + "no command template"
            for name in names:
                if name not in good:
                    answer = f"{_REFUSED}{name} has no support table"
                    break
                mine = good[name][who][rule]
                if mine == _ENFORCED:
                    continue
                answer = (f"{_REFUSED}{name}: {mine[len(_REFUSED):]}" if len(names) > 1
                          else mine)
                break
            out[who][rule] = answer
    return out


class CliAgent(Adapter):
    """Runs one configured command per turn and streams its stdout."""

    #: What the checks by program name read: the weakest of every template's
    #: table (shared_table). An instance reads its own template's instead.
    APP_SUPPORT = shared_table(TEMPLATES, APP_TABLES)

    #: The flag each template uses to skip approvals. Removed when the user
    #: has asked to be consulted, since none of these can consult anyone.
    BYPASS_FLAGS = ("--allow-all", "--yolo", "--trust", "--auto-approve",
                    "--auto", "--permission-mode", "bypassPermissions")

    def __init__(self, agent: str, spoken: bool = True, cwd: str | None = None,
                 ask_permission: bool = True, named: str = ""):
        template, verified = TEMPLATES[agent]
        #: The agent's own id, "" for the main agent: send() asks, on every
        #: turn, whether an application agent claims it (app_refusal).
        self.named = named
        self.name = agent
        self.template = template
        self.verified = verified
        #: This template's own support table, None when it has none (an
        #: application agent on it is then refused whole). What
        #: runtime.app_launch_check reads, being handed this instance.
        self.APP_SUPPORT = own_table(agent)
        self.spoken = spoken
        self.cwd = cwd
        self.ask_permission = ask_permission
        self._proc: subprocess.Popen | None = None
        self._lock = threading.Lock()

    @property
    def binary(self) -> str:
        return shlex.split(self.template)[0]

    def available(self) -> bool:
        return installed(self.binary)

    def why_unavailable(self) -> str:
        # Omarchy puts a stub on PATH for every agent it knows, so "missing"
        # here usually means "never actually installed", not "not on PATH".
        return f"{self.binary} is not installed — run it once to install it"

    #: What launch_argv shows where a template would put the prompt (none
    #: of the templates offered does: copilot reads it on stdin).
    PROMPT_SLOT = "<the prompt>"

    def _argv(self, prompt: str, session_id: str | None = None) -> list[str]:
        """The command line for `prompt` (phase M16 split this out of send(),
        so Agent details shows what send() runs)."""
        parts = shlex.split(self.template)
        if self.ask_permission:
            # None of these can raise a prompt, so the guard means refusing to
            # hand them a flag that skips one.
            parts = [p for p in parts if p not in self.BYPASS_FLAGS]
        return [prompt if part == "{prompt}" else part.replace("{prompt}", prompt)
                for part in parts]

    def launch_argv(self, session_id: str | None = None) -> list[str] | None:
        return self._argv(self.PROMPT_SLOT, session_id)

    @staticmethod
    def _handed(word) -> bool:
        """Whether a guard word was handed over: anything but None and ""
        counts, whatever its type (0, False, b"", [] included)."""
        return not (word is None or (isinstance(word, str) and word == ""))

    def _claimed(self) -> bool:
        """Whether this launch's id is one an application agent claims (an
        approval entry or a manifest folder: runtime.Config.app_claimed, a
        name lookup, asked fresh on every turn, never cached). None and ""
        are no id; anything else that is not a string is claimed. A lookup
        that raises is left to app_refusal's catch, which refuses."""
        named = self.named
        if named is None or (isinstance(named, str) and named == ""):
            return False
        if not isinstance(named, str):
            return True
        from runtime import Config
        return bool(Config().app_claimed(named))

    def app_refusal(self) -> str:
        """Why send() starts nothing ("" when it may): this is an application
        agent's turn -- handed a caller word or an approval fingerprint, or
        named with an id an application agent claims (the launch that lost
        both words) -- and no rule of this template's table is shown
        enforced by a recorded turn, so nothing below would enforce it. The
        daemon refuses first (runtime.app_launch_check, program_refusal);
        this is the second lock, before any process exists. It refuses every
        such turn whatever the table says: a node that flips a row with a
        recorded turn replaces this with the launch that enforces it. Every
        read is inside the catch, and anything that raises refuses."""
        head = f"Agent Voice did not start it: {self.name} cannot run an application agent"
        try:
            caller = self.caller
            if not (self._handed(caller) or self._handed(self.app_fingerprint)
                    or self._claimed()):
                return ""
        except Exception as e:  # noqa: BLE001 -- unsure is refused, not let through
            return f"{head} (whether this is one could not be checked: {type(e).__name__})"
        try:
            who = "person" if caller == "=person" else "callers"
            table = self.APP_SUPPORT
            if not _table_ok(table):
                return f"{head}: it has no support table"
            for rule in _RULES[who]:
                answer = table[who][rule]
                if answer != _ENFORCED:
                    side = "for you" if who == "person" else "for other agents"
                    return f"{head}: it cannot enforce {rule} {side} ({answer[len(_REFUSED):]})"
            return f"{head}: no launch that enforces its table is built"
        except Exception:  # noqa: BLE001 -- the refusal stands without its reason
            return head

    def send(self, text: str, session_id: str | None = None) -> Iterator[Chunk]:
        # An application agent's turn starts nothing on a template whose
        # rules no recorded turn shows enforced (E6p, the second lock).
        why = self.app_refusal()
        if why:
            yield Chunk(error=why)
            return
        prompt = self.with_preamble(text)
        argv = self._argv(prompt, session_id)
        # A template with no {prompt} means "this CLI reads it on stdin",
        # which keeps spoken text out of argv -- world readable through
        # /proc/<pid>/cmdline on an ordinary Linux box. Opt-in per CLI rather
        # than assumed for all ten: a prompt sent down a channel a CLI is not
        # reading is a turn that hangs until the watchdog kills it, and most
        # of these have never answered a turn here to prove either way.
        on_stdin = "{prompt}" not in self.template
        try:
            proc = subprocess.Popen(argv, cwd=self.cwd, start_new_session=True,
                                    stdin=(subprocess.PIPE if on_stdin
                                           else subprocess.DEVNULL),
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                    text=True, bufsize=1)
        except OSError as e:
            yield Chunk(error=f"could not start {self.binary}: {e}")
            return
        # Phase M16: never with a prompt in it -- the slot is shown instead.
        self._launched(argv if on_stdin else self._argv(self.PROMPT_SLOT), proc)
        if on_stdin:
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
            for line in proc.stdout:
                dog.poke()
                if line.strip():
                    got_text = True
                    yield Chunk(text=line)
            code = proc.wait()
            if dog.fired:
                # Killed for going quiet. Indistinguishable from a cancel by
                # exit code alone, and silence is the one thing a voice
                # interface must never answer with.
                yield Chunk(error=f"{self.binary} stopped responding after "
                                  f"{dog.idle_s:.0f}s")
                return
            if code in KILL_CODES and not self._we_stopped(proc):
                # HPB round 2: killed from outside, mid-answer or before it:
                # an error and no `done`, so no half answer is handed on.
                yield Chunk(error=cut_short_error(self.binary, code))
                return
            if code != 0 and not got_text and code not in KILL_CODES:
                err = errors.text().splitlines()
                yield Chunk(error=(err[-1] if err else f"{self.binary} exited {code}"))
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
