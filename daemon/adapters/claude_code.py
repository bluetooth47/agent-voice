"""Claude Code, headless, streaming, with session resume.

One process carries the conversation from turn to turn, instead of one per
turn. Measured on the 2014 dev machine against `claude` 2.1.325 with Haiku:
a process started for the turn took ~1.0s to come up (MCP servers connected,
session loaded) and 2.3-2.5s to its first word; the same turn written to a
process that was already running reached its first word in 1.3-1.4s. That
second is dead air after every single thing anyone says, so it is worth the
~230MB a waiting process holds -- but only while it is likely to be used,
which is why it is started when the wake word fires and let go after a few
idle minutes rather than kept forever.
"""
from __future__ import annotations

import atexit
import json
import os
import queue
import re
import shlex
import signal
import subprocess
import sys
import threading
import time
import weakref
from pathlib import Path
from typing import Iterator

import mentions
from launch_extras import LaunchRefused

from .base import (
    Adapter, Chunk, Drain, SPOKEN_STYLE, Unprompted, Watchdog, hung_error, installed, not_installed,
    private_config_file, prompt_file, stop_tree, watched,
)

#: Every tool. The hook's `matcher` is also the limit of what the permission
#: system can see, so naming the dangerous ones here put the rest outside it
#: entirely. Which tools are free is decided in permission_hook.py, where it
#: can be read, tested and said out loud -- see NO_EFFECT and READ_ONLY.
GUARDED_TOOLS = ".*"

#: Seconds a running claude waits for the next turn before it is let go.
#: Long enough to cover a conversation with pauses in it, short enough that
#: ~230MB is not held all afternoon on a machine that has 4GB.
KEEP_WARM_S = 300.0

#: Master plan M27: while the process still runs background work it
#: started (a command, a helper), the idle let-go above waits, up to this
#: long after its last turn ended. Letting it go kills that work.
BACKGROUND_KEEP_S = 1800.0

#: After a turn during which a background task finished, how long to wait
#: for the turn the CLI then takes by itself before deciding the reply
#: already covered it. Recorded: that turn starts within 0.1 s.
UNPROMPTED_GRACE_S = 5.0

#: The most of an unprompted turn's own words kept (base.Unprompted).
UNPROMPTED_TEXT_MAX = 8000

#: Exit statuses that mean we stopped it, not that it failed.
_STOPPED = (-15, 143, -9, 137)

#: Every level `claude --effort` accepts, lowest first (2.1.325's --help).
EFFORTS = ("low", "medium", "high", "xhigh", "max")

#: Names Claude Code resolves to a current model itself, every one of which
#: takes all five levels.
_CURRENT = {"default", "fable", "opus", "sonnet", "haiku", "opusplan"}

#: A full model id, wherever it sits: "claude-opus-4-6", the Bedrock
#: "us.anthropic.claude-haiku-5-5", the dated "claude-opus-4-5-20251101" and
#: Vertex's "claude-opus-4-5@20251101". The minor version is one or two
#: digits so a date is never read as one.
_MODEL_ID = re.compile(r"claude-(fable|mythos|opus|sonnet|haiku)-(\d+)(?:-(\d{1,2}))?(?!\d)")


def _default_model() -> str:
    """What `claude` runs with no --model: the environment, then settings."""
    value = os.environ.get("ANTHROPIC_MODEL", "").strip()
    if value:
        return value
    home = os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude"
    try:
        value = json.loads((Path(home) / "settings.json").read_text()).get("model")
    except (OSError, ValueError, AttributeError):
        return ""
    return value.strip() if isinstance(value, str) else ""


def effort_levels(model: str | None) -> tuple[str, ...]:
    """The effort levels `model` takes, or none.

    The CLI does not check: `--effort max` with a model that has no effort
    parameter is accepted and the turn runs, so whether the slider means
    anything has to be worked out here. From Anthropic's model table: every
    current model takes all five; xhigh arrived with Opus 4.7, so Opus and
    Sonnet 4.6 stop at four; Opus 4.5 has three; Sonnet 4.5, Haiku 4.5 and
    everything older have none. A name nothing here recognises gets no
    slider -- a level silently dropped is worse than no level offered.
    """
    name = (model or "").strip().lower() or _default_model().lower() or "default"
    if name.split("[", 1)[0] in _CURRENT:
        return EFFORTS
    found = _MODEL_ID.search(name)
    if not found:
        return ()
    family = found.group(1)
    version = (int(found.group(2)), int(found.group(3) or 0))
    if family in ("fable", "mythos"):
        return EFFORTS
    if family == "opus":
        if version >= (4, 7):
            return EFFORTS
        if version == (4, 6):
            return ("low", "medium", "high", "max")
        if version == (4, 5):
            return ("low", "medium", "high")
        return ()
    if family == "sonnet":
        if version >= (5, 0):
            return EFFORTS
        if version == (4, 6):
            return ("low", "medium", "high", "max")
        return ()
    return EFFORTS if version >= (5, 0) else ()     # haiku

#: Every adapter that may own a process, so one left waiting is not orphaned
#: when the daemon is run in a terminal and stopped with ctrl-c. Under systemd
#: the unit's cgroup is killed whole and this is belt and braces.
_LIVE: "weakref.WeakSet[ClaudeCode]" = weakref.WeakSet()


@atexit.register
def _stop_all() -> None:
    for adapter in list(_LIVE):
        try:
            adapter.cancel()
        except Exception:
            pass


def _write_turn(proc, text: str) -> bool:
    """Hand one turn to a running claude on stdin. False if it has gone.

    stdin, never argv: `/proc/<pid>/cmdline` is world readable on an ordinary
    Linux box, so a prompt passed as an argument is readable by every local
    account for as long as the process lives -- and this process now lives
    for minutes, not for one turn. The stream-json input protocol is one JSON
    object per line, and stdin stays open between turns, which is what keeps
    the process alive to take the next one.
    """
    line = json.dumps({"type": "user",
                       "message": {"role": "user", "content": text},
                       "parent_tool_use_id": None, "session_id": ""})
    try:
        proc.stdin.write(line + "\n")
        proc.stdin.flush()
        return True
    except (OSError, ValueError, AttributeError):
        return False


def parse_line(msg: dict) -> list[Chunk]:
    """The chunks one stream-json line carries, apart from `result`.

    Separate from send() so the narration replay reads a recorded turn
    through exactly the code a live one goes through.
    """
    kind = msg.get("type")
    if kind == "system" and msg.get("subtype") == "init":
        return [Chunk(session_id=msg.get("session_id"))]
    if kind == "stream_event":
        event = msg.get("event") or {}
        etype = event.get("type")
        if etype == "message_start":
            if msg.get("ttft_ms") is not None:
                return [Chunk(ttft_ms=msg["ttft_ms"])]
        elif etype == "content_block_delta":
            delta = event.get("delta") or {}
            if delta.get("type") == "text_delta":
                return [Chunk(text=delta.get("text", ""))]
        elif etype == "content_block_start":
            block = event.get("content_block") or {}
            if block.get("type") == "tool_use":
                return [Chunk(tool=block.get("name"))]
        return []
    # The whole message, once a block is complete: the only place a tool's
    # arguments arrive in one piece (the stream sends them as JSON
    # fragments). A subagent's messages carry the id of the Task that
    # started it, and stream no deltas of their own.
    if kind == "assistant":
        helper = bool(msg.get("parent_tool_use_id"))
        out = []
        for block in (msg.get("message") or {}).get("content") or []:
            if isinstance(block, dict) and block.get("type") == "tool_use":
                out.append(Chunk(activity={
                    "name": str(block.get("name") or ""),
                    "input": block.get("input") if isinstance(block.get("input"), dict) else {},
                    "id": str(block.get("id") or ""),
                    "helper": helper}))
        return out
    if kind == "user":
        content = (msg.get("message") or {}).get("content")
        if isinstance(content, list):
            return [Chunk(tool_done=str(b.get("tool_use_id") or ""),
                          tool_failed=b.get("is_error") is True)
                    for b in content
                    if isinstance(b, dict) and b.get("type") == "tool_result"]
    return []


def _ended(procs) -> bool:
    """Stop each process (its whole group): SIGTERM, a wait of 5 s, then
    SIGKILL and 5 s more (G3 round 1). True only when every one is known
    to have ended (poll) and so is every process left in its group
    (_group_gone): a helper the leader started outlives it in the group
    and could still write under the session's id (G3 round 2)."""
    for proc in procs:
        try:
            if proc.poll() is None:
                stop_tree(proc, signal.SIGTERM)
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                stop_tree(proc)                         # SIGKILL
                proc.wait(timeout=5)
        except Exception:  # noqa: BLE001 -- judged by poll() below
            pass
    ended = True
    for proc in procs:
        try:
            if proc.poll() is None:
                ended = False
                continue
        except Exception:  # noqa: BLE001 -- not known to be gone
            ended = False
            continue
        if not _group_gone(getattr(proc, "pid", None)):
            ended = False
    return ended


#: How long a process group's last members get after its SIGKILL.
_GROUP_WAIT = 5.0


def _group_gone(pgid) -> bool:
    """Whether the process group `pgid` (a throwaway's process leads one of
    its own: start_new_session) has no process left in it: only
    `os.killpg(pgid, 0)` giving ESRCH says so. One still there gets SIGKILL
    (the whole group) and up to _GROUP_WAIT s to go. Its id stays reserved
    while any member lives, so it names no other group then; once none
    does, another group could have it only after the pids wrap round, which
    the few milliseconds since its leader was reaped do not allow."""
    if not isinstance(pgid, int) or pgid <= 1:
        return False
    deadline = time.monotonic() + _GROUP_WAIT
    killed = False
    while True:
        try:
            os.killpg(pgid, 0)
        except ProcessLookupError:
            return True
        except PermissionError:
            pass                        # a member there it may not signal: not gone
        except OSError:
            return False
        if not killed:
            killed = True
            try:
                os.killpg(pgid, signal.SIGKILL)
            except ProcessLookupError:
                return True
            except OSError:
                pass
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.02)


# --- what a warm claude says between turns (master plan M27) -----------------

_TASK_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")


def _top(msg: dict) -> bool:
    """A line of the conversation itself, not of a helper (a subagent's
    messages carry the id of the tool call that started it)."""
    return not msg.get("parent_tool_use_id")


def is_echo(msg: dict) -> bool:
    """Our own turn coming back (--replay-user-messages): the user message
    written on stdin, echoed when the CLI starts the turn for it -- recorded
    after that turn's init and before its first words. Only what was written
    to stdin is echoed, so a turn the CLI takes by itself has none."""
    return msg.get("type") == "user" and msg.get("isReplay") is True and _top(msg)


class Between:
    """The background work one claude process started, and the turns it
    takes by itself when that work finishes (tests/fixtures/background/).

    `track` sees every line the process writes, in a turn of ours or not:
    `task_started` with `is_backgrounded` (not a helper's own) starts a task;
    `background_tasks_changed` says which still run; `task_notification`
    for one of ours, completed or failed, is a finish. Only those finishes,
    the CLI's own job tracking, start an announcement: a turn the CLI takes
    with none before it is read off the stream and dropped -- a model writing
    "done" is text, not an event.

    `feed` reads a turn that is not ours (`foreign`), collecting its own
    top-level words; at its `result` it hands back the Unprompted to say.
    Not thread-safe by itself: one reader at a time (the pump's lock)."""

    def __init__(self) -> None:
        #: Task id -> True: backgrounded by a turn of this process, not ended.
        self.started: dict[str, bool] = {}
        #: What `background_tasks_changed` last said still runs.
        self.running: set[str] = set()
        #: [task id, status, when read, whether a turn of ours began since].
        self.finished: list[list] = []
        #: A turn that is not ours is under way.
        self.auto = False
        self.text: list[str] = []
        self._size = 0

    @property
    def outstanding(self) -> bool:
        return bool(self.started or self.running)

    @property
    def pending(self) -> bool:
        """Work still running, or a finish whose turn has not ended yet:
        letting the process go now would lose what it is about to say (found
        live in M27: a lock in those two seconds killed it, and the finish
        was never announced)."""
        return self.outstanding or bool(self.finished) or self.auto

    @property
    def foreign(self) -> bool:
        """A turn that is not ours is due (a finish read) or under way."""
        return bool(self.finished) or self.auto

    def track(self, msg: dict) -> None:
        if msg.get("type") != "system":
            return
        sub, tid = msg.get("subtype"), msg.get("task_id")
        ours = isinstance(tid, str) and bool(_TASK_ID.fullmatch(tid))
        if sub == "task_started":
            if ours and msg.get("is_backgrounded") is True and not msg.get("owned_by_subagent"):
                self.started[tid] = True
        elif sub == "task_updated":
            patch = msg.get("patch") if isinstance(msg.get("patch"), dict) else {}
            # A command moved to the background after it started.
            if ours and patch.get("is_backgrounded") is True and not msg.get("owned_by_subagent"):
                self.started[tid] = True
        elif sub == "background_tasks_changed":
            tasks = msg.get("tasks")
            if isinstance(tasks, list):
                self.running = {t["task_id"] for t in tasks
                                if isinstance(t, dict) and isinstance(t.get("task_id"), str)}
        elif sub == "task_notification" and ours and tid in self.started:
            # Taken off as it is read: the same finish reported twice -- or
            # replayed -- is one finish.
            del self.started[tid]
            self.running.discard(tid)
            status = msg.get("status")
            if status in ("completed", "failed"):
                self.finished.append([tid, status, time.time(), False])
            # "killed", "stopped": ended on purpose, by the agent or by us.

    def turn_began(self) -> None:
        """Our echo arrived: a turn of ours is under way, and may answer for
        the finishes read so far (the CLI may fold one into it). Each now
        waits for a turn of its own after ours, or for UNPROMPTED_GRACE_S."""
        for f in self.finished:
            f[3] = True
        self.auto, self.text, self._size = False, [], 0

    def forget_covered(self) -> None:
        """Before a new turn of ours: a finish a turn of ours already began
        on, whose own turn never came, was answered there."""
        self.finished = [f for f in self.finished if not f[3]]

    def feed(self, msg: dict) -> Unprompted | None:
        """One line of a turn that is not ours. At its end, what to say if a
        finish came before it, else None."""
        kind = msg.get("type")
        if kind == "result":
            out = None
            if self.finished:
                out = Unprompted(
                    tasks=tuple((f[0], f[1]) for f in self.finished),
                    text=" ".join(self.text).strip()[:UNPROMPTED_TEXT_MAX],
                    session=msg.get("session_id") if isinstance(msg.get("session_id"), str) else None,
                    finished=min(f[2] for f in self.finished),
                    failed=any(f[1] == "failed" for f in self.finished) or bool(msg.get("is_error")))
            self.finished, self.auto, self.text, self._size = [], False, [], 0
            return out
        if kind == "system" and msg.get("subtype") == "init":
            self.auto = True
        elif kind in ("stream_event", "assistant") and _top(msg):
            self.auto = True
            if kind == "assistant":
                for block in (msg.get("message") or {}).get("content") or []:
                    if (isinstance(block, dict) and block.get("type") == "text"
                            and isinstance(block.get("text"), str)
                            and self._size < UNPROMPTED_TEXT_MAX):
                        self.text.append(block["text"])
                        self._size += len(block["text"])
        return None

    def settle(self, now: float) -> Unprompted | None:
        """With no turn under way, finishes whose own turn never started
        within the grace: one a turn of ours began on was answered there and
        is dropped; one read between turns is said with no words of its own."""
        if self.auto:
            return None
        due = [f for f in self.finished if now - f[2] >= UNPROMPTED_GRACE_S]
        if not due:
            return None
        self.finished = [f for f in self.finished if f not in due]
        said = [f for f in due if not f[3]]
        if not said:
            return None
        return Unprompted(tasks=tuple((f[0], f[1]) for f in said), text="",
                          finished=min(f[2] for f in said),
                          failed=any(f[1] == "failed" for f in said))


#: Lines an application agent's turn may carry before its `init` (E4a): the
#: bookkeeping of background work it already started, which runs nothing and
#: says nothing. Anything else before a checked init ends the turn.
APP_BEFORE_INIT = frozenset({"task_started", "task_updated", "task_progress",
                             "task_notification", "background_tasks_changed"})


def is_init(msg: dict) -> bool:
    return isinstance(msg, dict) and msg.get("type") == "system" and msg.get("subtype") == "init"


#: Content blocks that run a tool or carry what one gave back.
TOOL_BLOCKS = frozenset({"tool_use", "tool_result", "server_tool_use", "mcp_tool_use",
                         "mcp_tool_result", "web_search_tool_result", "web_fetch_tool_result"})


def _blocks(msg: dict) -> list:
    """Every content block of a line, wherever the line carries them."""
    out = []
    for where in (msg.get("message"), msg):
        content = where.get("content") if isinstance(where, dict) else None
        if isinstance(content, list):
            out += [b for b in content if isinstance(b, dict)]
    return out


def carries_tools(msg: dict) -> bool:
    """Whether a line runs a tool or carries a tool's result."""
    return any(b.get("type") in TOOL_BLOCKS for b in _blocks(msg))


def app_bookkeeping(msg: dict) -> bool:
    """A bookkeeping line that may come before an application agent's
    checked init: background work's own bookkeeping (APP_BEFORE_INIT) or a
    rate-limit notice, carrying no tool call and no tool result
    (tests/fixtures/background/claude-bash.json, phase "between"). Nothing
    else is: an application agent is never given the Agent tool, so no
    helper of its own can be at work between its turns."""
    if not isinstance(msg, dict) or carries_tools(msg):
        return False
    if msg.get("type") == "system":
        return msg.get("subtype") in APP_BEFORE_INIT
    return msg.get("type") == "rate_limit_event"


class Refusal(str):
    """Why Agent Voice stopped an application agent's turn, in plain words
    (the string itself, for the turn's error and the journal), with a fixed
    code for the audit log (`code`, one of audit.APP_REFUSALS): the log never
    takes the sentence, which can carry a name the CLI reported or a path."""
    code = ""

    def __new__(cls, code: str, text: str) -> "Refusal":
        out = super().__new__(cls, text)
        out.code = code
        return out

    def __reduce__(self):
        # HPB item 4: copy and pickle rebuild it from its code and its
        # sentence. str's own reduction passes the sentence alone, which
        # __new__ cannot take. Nothing in the daemon pickles one today (its
        # one multiprocessing use, the wake check, sends plain tuples), so
        # this keeps a later use from failing on it, or losing its code.
        return (type(self), (self.code, str(self)))


class AppRefused(LaunchRefused):
    """An application agent's launch or turn Agent Voice did not start (G1
    item 26, T26): the plain sentence (str(e)) and its fixed audit code
    (`code`, one of audit.APP_REFUSALS). Written to the audit log once, where
    the refusal reaches someone (send(), a side launch for a caller), never
    where it is raised: prepare() meets the same check and says nothing."""

    def __init__(self, code: str, text: str) -> None:
        super().__init__(text)
        self.code = code

    def __reduce__(self):
        # HPB item 4, as Refusal: an exception rebuilds from self.args (the
        # sentence alone), which __init__ cannot take.
        return (type(self), (self.code, str(self)))


def refusal_code(why, default: str = "not-current") -> str:
    """The audit code of a refusal: its own, or `default` for one without
    (a plain sentence or a LaunchRefused from the person's extra flags)."""
    code = getattr(why, "code", "")
    return code if isinstance(code, str) and code else default


def refused_error(e) -> "Refusal":
    """A refused launch or turn as its turn's error (XFIX): the sentence,
    as before, carrying the refusal's fixed code, so whoever is told can
    choose its own words by the code and never repeat the sentence, which
    can name a path or something the CLI reported."""
    return Refusal(refusal_code(e, "launch-refused"), str(e))


#: Said for any init or line the check could not read without an error (S3):
#: the turn is refused, never let through.
UNREADABLE = "Claude Code said something its guard could not read"


def _parse(raw: str) -> dict | None:
    raw = (raw or "").strip()
    if not raw:
        return None
    try:
        msg = json.loads(raw)
    except json.JSONDecodeError:
        return None
    return msg if isinstance(msg, dict) else None


def _proc_stat(pid: int) -> tuple[int, int]:
    """(parent pid, start time in ticks) of a live process, from /proc.
    Raises when it cannot be read."""
    fd = os.open(f"/proc/{pid}/stat", os.O_RDONLY | os.O_CLOEXEC)
    try:
        stat = os.read(fd, 4096).decode("utf-8", "replace")
    finally:
        os.close(fd)
    # The command name is in brackets and may hold spaces and brackets.
    rest = stat.rsplit(")", 1)[1].split()
    return int(rest[1]), int(rest[19])


#: A file as a question about it names one: the sha256 of its real path.
_FILE = re.compile(r"[0-9a-f]{64}")


class Launch:
    """One application agent's launch as the daemon made it, for a call its
    process sends (apptools): who it runs, for whom, under which approval, and
    what this turn has used up. Set by _spawn; never from anything the process
    says."""
    __slots__ = ("agent", "caller", "fingerprint", "asker", "turn", "_lock", "_lines", "_opened")
    program = "claude"
    #: Files one turn may open and have counted: past it, none is.
    FILES_MAX = 1000

    def __init__(self, agent: str, caller: str, fingerprint: str,
                 asker: "Launch | None" = None) -> None:
        self.agent, self.caller, self.fingerprint = agent, caller, fingerprint
        #: The launch of the application agent that asked it, when one did: the
        #: files it opens count against that one's turn as well.
        self.asker = asker
        self._lock = threading.Lock()
        #: Which of its turns this is: up by one as each begins.
        self.turn = 0
        self.turn_began()

    def turn_began(self) -> None:
        import apptools
        with self._lock:
            self.turn += 1
            self._lines = apptools.LINES_A_TURN
            self._opened: dict[str, int] = {}

    def opened(self, file: str) -> list[int]:
        """Count `file` (a digest of its real path) as opened in this turn:
        [which one it is, 1 for the first; the same in its asker's turn, when
        an application agent asked it]. The same file is the same number
        again. [] when it cannot be counted, which is a refusal."""
        chain = [self]
        if "+" in self.caller:
            if self.asker is None or self.asker.agent != self.caller.partition("+")[0]:
                return []
            chain.append(self.asker)
        out = []
        for one in chain:
            with one._lock:
                if file not in one._opened and len(one._opened) >= self.FILES_MAX:
                    return []
                out.append(one._opened.setdefault(file, len(one._opened) + 1))
        return out

    def lines_left(self) -> int:
        with self._lock:
            return self._lines

    def take_lines(self, n: int) -> int:
        """Use up to `n` of the lines this turn may still show."""
        with self._lock:
            got = min(max(0, int(n)), self._lines)
            self._lines -= got
            return got


class InitMarks:
    """HPC: which application agent processes have had this turn's init
    checked and passed, held in the daemon's memory and nowhere else, and
    the socket the permission hook asks it over (permission_hook.
    _init_verdict, which denies every tool of an application agent until
    the answer is yes).

    A launch is registered under a random token, which _spawn hands its CLI
    in the environment (permission_hook.INIT_ENV, and the socket's path in
    INIT_SOCK_ENV), with the pid and start time of the process it started;
    a mark for it is a flag beside them. A question is one line, a token;
    the answer is yes only when that launch is marked now and the asking
    process -- by the kernel's word (SO_PEERCRED, pinned by a pidfd), not by
    anything it says -- is that very process or descends from it, with the
    start time it was launched with. So a mark covers one process: never
    another launch's, and never a process that has gone and whose pid came
    round again. There is one other request: the token, a space and a digest of
    a file's real path counts that file as opened in the launch's turn
    (Launch.opened; the rule `files.limit`) and answers which one it is. The
    socket can add to that count and nothing else: it cannot set a mark,
    so nothing the agent runs can make one. Nothing is read from a process
    that does not descend from a live registered launch, and a launch's
    processes are read a few at a time (_admit): a flood holds up only the
    launch it comes from.

    The socket is served at `path` (permission_hook.init_socket() unless
    given) when that place is free or holds a socket, and otherwise -- a
    folder, a file or a link planted there, which are never followed,
    moved or removed -- at a fresh name beside it, or in a fresh folder
    beside its folder. Its file found gone or replaced at a later launch is
    served again the same way, so a launch from then on is asked at the new
    place.
    """

    #: How far up a peer's ancestors the answer looks for the launch.
    ANCESTORS_MAX = 64
    #: How long one connection may take to say its token: far below the
    #: hook's own limit (permission_hook.INIT_ASK_S), and each connection is
    #: read on a thread of its own, so a slow one holds up nobody else.
    READ_S = 0.1
    #: Connections read at once, in all; more are closed unread (the hook,
    #: finding no answer, asks again until its wait ends, then denies).
    READERS = 32
    #: Of those, how many one launch's processes may hold. A connection is
    #: taken only from a process that descends from a live registered
    #: launch (by the kernel's word, before a byte is read), and counted
    #: against that launch: anything else on the account is closed at
    #: once, and an agent flooding the socket holds up only its own hooks.
    PER_LAUNCH = 4
    #: How long the walk's verdict for one peer process (the launch it
    #: descends from, or none) is kept before it is walked again. A flood
    #: comes from few processes (threads share one pid), each reconnecting
    #: thousands of times a second: walked at every connection, the accept
    #: thread fell so far behind under load that a real hook's question
    #: waited past the hook's limit (measured: ~117 us a connection, a
    #: marked launch denied 2 times in 8). Kept, each is closed in a few
    #: microseconds. A pid that came round inside this time is judged by
    #: its predecessor's verdict for at most this long: a delay for a hook
    #: (it asks again), never a yes, which answer() alone gives.
    VERDICT_S = 0.25
    #: The most peers' verdicts kept at once.
    VERDICTS_MAX = 4096

    def __init__(self, path=None) -> None:
        self.lock = threading.Lock()
        #: token -> [pid, start ticks, marked]
        self.launches: dict[str, list] = {}
        #: token -> what that launch is (Launch), for launch_for.
        self.who: dict[str, Launch] = {}
        self._path = path
        self.sock = None
        #: Where it serves now: the path a launch is handed, or "".
        self.where = ""
        #: (device, inode) of the socket file it bound, to tell when
        #: something replaced it (start()).
        self._bound: tuple | None = None
        self.failed = ""
        #: token -> connections of that launch's being read now.
        self._reading: dict[str, int] = {}
        #: peer pid -> (its launch's token or None, kept until), _admit.
        self._verdicts: dict[int, tuple] = {}
        #: Said once on stderr: this kernel cannot pin who asks.
        self._said_pidfd = False

    def path(self) -> Path:
        if self._path is not None:
            return Path(self._path)
        from permission_hook import init_socket
        return init_socket()

    # --- the daemon's side ----------------------------------------------------

    def add(self, token: str, proc, who: "Launch | None" = None) -> bool:
        """Register `proc`'s launch under `token`, unmarked. False (and no
        registration: its hook then denies every tool) when its pid or start
        time cannot be read, or the socket cannot be served."""
        try:
            pid = int(proc.pid)
            _ppid, start = _proc_stat(pid)
        except Exception:  # noqa: BLE001 -- unregistered: its hook denies
            return False
        if not self.start():
            return False
        with self.lock:
            self.launches[token] = [pid, start, False]
            if who is not None:
                self.who[token] = who
            self._verdicts.clear()
        return True

    def set(self, token: str | None, marked: bool) -> None:
        """Mark or clear a registered launch; nothing for an unknown one."""
        if not token:
            return
        with self.lock:
            entry = self.launches.get(token)
            if entry is not None:
                if marked and not entry[2] and token in self.who:
                    self.who[token].turn_began()
                entry[2] = bool(marked)

    def drop(self, token: str | None) -> None:
        if not token:
            return
        with self.lock:
            self.launches.pop(token, None)
            self.who.pop(token, None)
            self._verdicts.clear()

    def marked(self, token: str | None) -> bool:
        with self.lock:
            entry = self.launches.get(token) if token else None
            return bool(entry and entry[2])

    def answer(self, token: str, peer: int) -> bool:
        """Whether `peer` may count `token`'s mark: the launch is marked,
        and `peer` is its process or descends from it, the start time
        matching at the launch's pid. Unsure is no."""
        with self.lock:
            entry = self.launches.get(token)
            if entry is None or not entry[2]:
                return False
            pid, start = entry[0], entry[1]
        try:
            p = peer
            for _ in range(self.ANCESTORS_MAX):
                if p <= 1:
                    return False
                parent, began = _proc_stat(p)
                if p == pid:
                    if began != start:
                        return False    # that pid is another process now
                    break
                p = parent
            else:
                return False
        except Exception:  # noqa: BLE001 -- unsure is no
            return False
        with self.lock:
            entry = self.launches.get(token)
            return bool(entry is not None and entry[0] == pid and entry[1] == start
                        and entry[2])

    def launch_for(self, pid: int) -> "Launch | None":
        """The launch process `pid` (the kernel's word) is or descends from,
        while its turn's init is checked and passed; None for any other."""
        token = self._launch_of(pid)
        if token is None or not self.answer(token, pid):
            return None
        with self.lock:
            return self.who.get(token)

    # --- the socket -------------------------------------------------------------

    def _serving(self, path: str) -> bool:
        """Whether the socket file at `path` is still the one it bound."""
        try:
            st = os.lstat(path)
        except OSError:
            return False
        import stat as _stat
        return _stat.S_ISSOCK(st.st_mode) and (st.st_dev, st.st_ino) == self._bound

    @staticmethod
    def _shut(sock) -> None:
        import socket
        for step in (lambda: sock.shutdown(socket.SHUT_RDWR), sock.close):
            try:
                step()
            except OSError:
                pass

    @staticmethod
    def _own_folder(folder: Path) -> bool:
        """`folder` as a real folder of this account's, 0700, made when it
        is not there (its parent too). False for anything else at that
        name -- a link, a file, another account's -- which is left as it
        is."""
        try:
            os.makedirs(folder.parent, mode=0o700, exist_ok=True)
            os.mkdir(folder, 0o700)
        except FileExistsError:
            pass
        except OSError:
            return False
        try:
            fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        except OSError:
            return False                # a link, a file: not followed, not touched
        try:
            if os.fstat(fd).st_uid != os.getuid():
                return False
            os.fchmod(fd, 0o700)
            return True
        except OSError:
            return False
        finally:
            os.close(fd)

    def _places(self):
        """Where to serve, in order: the path; a fresh name beside it; a
        fresh folder beside its folder, with the same name in it."""
        import secrets
        path = self.path()
        yield path
        yield path.with_name(f"{path.name}.{secrets.token_hex(6)}")
        yield path.parent.with_name(f"{path.parent.name}.{secrets.token_hex(6)}") / path.name

    def _bind(self, path: Path):
        """A listening socket at `path`, or None. A socket already there
        (the last daemon's) is replaced; anything else is left alone. The
        umask is never touched (it is the whole daemon's): the folder is
        0700 before anything is bound in it, and the socket 0600 after."""
        import socket
        import stat as _stat
        if not self._own_folder(path.parent):
            return None
        try:
            st = os.lstat(path)
            if not _stat.S_ISSOCK(st.st_mode):
                return None             # a folder, file or link: never followed or removed
            os.unlink(path)
        except FileNotFoundError:
            pass
        except OSError:
            return None
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            sock.bind(str(path))
            # Never through a link (one swapped in after the bind raises).
            os.chmod(path, 0o600, follow_symlinks=False)
            st = os.lstat(path)
            sock.listen(16)
        except (OSError, NotImplementedError):
            sock.close()
            return None
        return sock, (st.st_dev, st.st_ino)

    def start(self) -> bool:
        """Serve the socket: at the first launch, and again at any later one
        that finds its file gone or replaced (an agent's own tools can
        delete it, or put something of their own there, which no hook
        believes: until the next launch, every hook denies). False when it
        cannot be served anywhere: every hook that asks then finds nobody,
        and denies; said once on the daemon's stderr."""
        with self.lock:
            if self.sock is not None:
                if self._serving(self.where):
                    return True
                old, self.sock, self._bound, self.where = self.sock, None, None, ""
                self._shut(old)
            got = None
            for place in self._places():
                if len(str(place)) > 107:
                    continue
                got = self._bind(place)
                if got is not None:
                    break
            if got is None:
                if not self.failed:
                    self.failed = "unservable"
                    print("agentvoice: application agents' init marks: no socket could be "
                          f"served at or beside {self.path()}; their every tool is denied",
                          file=sys.stderr, flush=True)
                return False
            sock, self._bound = got
            self.sock, self.where, self.failed = sock, str(place), ""
            from permission_hook import pidfd_supported
            if not self._said_pidfd and not pidfd_supported():
                self._said_pidfd = True
                print("agentvoice: this kernel cannot tell which process is at the other end "
                      "of a socket (no SO_PEERPIDFD, Linux 6.5 or later): application agents' "
                      "every tool is denied on it", file=sys.stderr, flush=True)
        threading.Thread(target=self._loop, args=(sock,), name="claude-init-marks",
                         daemon=True).start()
        return True

    def close(self) -> None:
        """Stop serving; its own socket file goes, anything else there stays."""
        with self.lock:
            mine = self.where if self.sock is not None and self._serving(self.where) else ""
            sock, self.sock, self._bound, self.where = self.sock, None, None, ""
        if mine:
            try:
                os.unlink(mine)
            except OSError:
                pass
        if sock is not None:
            self._shut(sock)

    def _launch_of(self, pid: int) -> str | None:
        """The token of the registered launch `pid` is or descends from --
        the nearest one up its ancestors, its start time matching -- or
        None. Bounded by ANCESTORS_MAX; unsure is None."""
        with self.lock:
            by_pid = {entry[0]: (token, entry[1]) for token, entry in self.launches.items()}
        if not by_pid:
            return None
        try:
            p = pid
            for _ in range(self.ANCESTORS_MAX):
                if p <= 1:
                    return None
                parent, began = _proc_stat(p)
                found = by_pid.get(p)
                if found is not None:
                    return found[0] if found[1] == began else None
                p = parent
        except Exception:  # noqa: BLE001 -- unsure: not admitted
            return None
        return None

    def _admit(self, conn) -> tuple | None:
        """Before anything is read: (the launch's token, the peer's pid, its
        pidfd or None) for a connection from this account's process that
        descends from a live registered launch, with a reading slot taken
        for it (at most PER_LAUNCH a launch, READERS in all); None for any
        other, which is closed unread. Cheap for a peer seen in the last
        VERDICT_S: one getsockopt and a lookup, no /proc read."""
        import socket
        import struct
        from permission_hook import _peer_pidfd, _pidfd_pid
        pid, uid, _gid = struct.unpack("3i", conn.getsockopt(
            socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i")))
        if uid != os.getuid() or pid <= 1:
            return None
        now = time.monotonic()
        with self.lock:
            seen = self._verdicts.get(pid)
        if seen is not None and seen[1] > now:
            token = seen[0]
        else:
            token = self._launch_of(pid)
            with self.lock:
                if len(self._verdicts) >= self.VERDICTS_MAX:
                    self._verdicts = {k: v for k, v in self._verdicts.items() if v[1] > now}
                    if len(self._verdicts) >= self.VERDICTS_MAX:
                        self._verdicts.clear()
                self._verdicts[pid] = (token, now + self.VERDICT_S)
        if token is None:
            return None
        with self.lock:
            if token not in self.launches \
                    or self._reading.get(token, 0) >= self.PER_LAUNCH \
                    or sum(self._reading.values()) >= self.READERS:
                return None
            self._reading[token] = self._reading.get(token, 0) + 1
        pidfd = _peer_pidfd(conn)
        if pidfd is not None and _pidfd_pid(pidfd) != pid:
            self._release(token, pidfd)
            return None
        return token, pid, pidfd

    @staticmethod
    def _close_fd(fd) -> None:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass

    def _loop(self, sock) -> None:
        while True:
            try:
                conn, _ = sock.accept()
            except OSError:
                if self.sock is not sock:
                    return
                time.sleep(0.05)
                continue
            try:
                admitted = self._admit(conn)
            except Exception:  # noqa: BLE001 -- not admitted
                admitted = None
            if admitted is None:
                conn.close()
                continue
            try:
                threading.Thread(target=self._serve, args=(conn, *admitted),
                                 name="claude-init-mark", daemon=True).start()
            except Exception:  # noqa: BLE001 -- no thread: no answer
                self._release(admitted[0], admitted[2])
                conn.close()

    def _release(self, token: str, pidfd) -> None:
        self._close_fd(pidfd)
        with self.lock:
            n = self._reading.get(token, 0) - 1
            if n > 0:
                self._reading[token] = n
            else:
                self._reading.pop(token, None)

    def _serve(self, conn, launch: str, pid: int, pidfd) -> None:
        try:
            self._one(conn, pid, pidfd)
        except Exception:  # noqa: BLE001 -- one question never ends the socket
            pass
        finally:
            self._release(launch, pidfd)
            try:
                conn.close()
            except OSError:
                pass

    def _one(self, conn, pid: int, pidfd) -> None:
        """One question from an admitted peer (`pid`, pinned by `pidfd`
        when the kernel gives one), answered at once: a token on one line,
        then yes or no, or, with a file's digest after it, the numbers
        Launch.opened gives. Anything else -- a line that is not a token, a
        slow writer, a peer that is gone -- is no."""
        from permission_hook import INIT_NO, INIT_YES, _FP_WORD, _pidfd_pid
        conn.settimeout(self.READ_S)
        raw = b""
        deadline = time.monotonic() + self.READ_S
        while not raw.endswith(b"\n") and len(raw) <= 100 and time.monotonic() < deadline:
            try:
                chunk = conn.recv(128)
            except OSError:
                break
            if not chunk:
                break
            raw += chunk
        line = raw[:-1].decode("ascii", "replace") if raw.endswith(b"\n") else ""
        token, asks, file = line.partition(" ")
        yes = (bool(_FP_WORD.fullmatch(token)) and self.answer(token, pid)
               and (pidfd is None or _pidfd_pid(pidfd) == pid))
        said = INIT_YES if yes else INIT_NO
        if asks:
            with self.lock:
                who = self.who.get(token)
            got = who.opened(file) if yes and who is not None and _FILE.fullmatch(file) else []
            said = (" ".join(map(str, got)) + "\n").encode() if got else INIT_NO
        try:
            conn.sendall(said)
        except OSError:
            pass


#: The daemon's init marks (HPC): one socket for every application agent.
INIT_MARKS = InitMarks()


class Pump:
    """Every line one running claude writes, read on one thread for as long
    as it lives (master plan M27).

    A warm process is not quiet between turns: when a background task it
    started finishes, the CLI says so and takes a turn by itself, `result`
    and all (recorded). Before M27 nothing read stdout between turns, so that
    turn waited in the pipe and the next turn's reading took its `result`
    for its own: the person heard the background report as the answer to
    their new question, and the real answer a turn late. Now one thread
    reads everything. While a turn is registered (`begin`) its lines go to
    that turn's queue, in order; otherwise they are Between's to read. Started
    by the first turn, so nothing a turn is owed is read before it asks."""

    def __init__(self, proc, bg: Between, hand, check=None, refused=None,
                 token: str | None = None, marks: "InitMarks | None" = None) -> None:
        self.proc, self.bg, self.hand = proc, bg, hand
        #: HPC: the launch's token in the daemon's init marks (INIT_MARKS),
        #: for an application agent's process the adapter started; None for
        #: any other. Its mark says "this turn's init was checked and
        #: passed" to the permission hook, which denies every tool without
        #: it: set only by publish(), cleared by any clear of init_ok, any
        #: refusal, and release().
        self.token = token
        self.marks = marks if marks is not None else INIT_MARKS
        self.released = False
        self._init_ok = False
        self._refused = ""
        self.lock = threading.Lock()
        self.turn: queue.Queue | None = None
        self.ended = False
        self.thread: threading.Thread | None = None
        #: An application agent's init check (E4a, G1 item 26): a turn the
        #: CLI takes by itself between ours is judged by it too, and runs
        #: nothing it says before a checked init. None for any other agent.
        self.check = check
        #: Told why, on a thread of its own, when the check lets it go.
        self.on_refused = refused
        #: Asked, after an init between our turns passed `check`, whether
        #: the process still matches what the launch check reads now (its
        #: model, effort, instructions, tools, skills): why not, or "".
        self.still = None
        #: A `result` was read since the turn registered (begin): an init
        #: after it is a turn the CLI takes by itself, asked `still` too.
        self._after_result = False

    @property
    def init_ok(self) -> bool:
        """Whether this turn's init passed the check (an application agent)."""
        return self._init_ok

    @init_ok.setter
    def init_ok(self, value: bool) -> None:
        # Cleared here, so every clear clears the hook's mark too; set only
        # by publish(), once everything that judges the init has passed.
        self._init_ok = bool(value)
        if not value:
            self._mark(False)

    @property
    def refused(self) -> str:
        """Why Agent Voice let the process go, or ""."""
        return self._refused

    @refused.setter
    def refused(self, why: str) -> None:
        self._refused = why
        if why:
            self._mark(False)

    def _mark(self, marked: bool) -> None:
        if self.token:
            self.marks.set(self.token, marked)

    def publish(self) -> None:
        """Tell the hook (HPC) what the gate found: marked only while this
        turn's init passed, nothing refused it and the process is still the
        adapter's. Called after every check of an init has passed."""
        self._mark(self._init_ok and not self._refused and not self.released)

    def release(self) -> None:
        """The adapter let go of the process (a stop, a reload, a refusal, a
        new process in its place): its mark is cleared and dropped, and
        nothing it says later can set it again."""
        self.released = True
        self._mark(False)
        if self.token:
            self.marks.drop(self.token)

    def begin(self) -> "queue.Queue":
        """Register a turn: every line read from here is put on the queue
        this returns, as (line, why it refused or "", whether that refusal's
        note is owed by whoever takes the line), until end()."""
        q: queue.Queue = queue.Queue()
        with self.lock:
            self.turn = q
            self._after_result = False
            if self.ended:
                q.put(None)
            self.bg.forget_covered()
            if self.thread is None:
                self.thread = threading.Thread(target=self._run, name="claude-stdout",
                                               daemon=True)
                self.thread.start()
        return q

    def end(self, q) -> None:
        """The turn read its `result`: what is already queued behind it is a
        turn the CLI took by itself, read now, in order, under the lock."""
        with self.lock:
            if self.turn is q:
                self.turn = None
            while True:
                try:
                    item = q.get_nowait()
                except queue.Empty:
                    break
                if item is None:
                    break
                raw, why, owed = item
                self._between(raw, (why, owed))
            waiting = bool(self.bg.finished)
        if waiting:
            self._settle_later()

    def _run(self) -> None:
        try:
            out = self.proc.stdout
            while True:
                raw = out.readline()
                if not raw:
                    break
                with self.lock:
                    if self.turn is not None:
                        self.turn.put(self._in_turn(raw))
                        continue
                    self._between(raw)
                    waiting = bool(self.bg.finished) and not self.bg.auto
                if waiting:
                    self._settle_later()
        except (OSError, ValueError, AttributeError):
            # A closed pipe after the child exited is the stream's normal
            # end; while it still runs, the reading broke (fix round 3).
            if self._alive():
                self._reader_failed()
        except Exception:  # noqa: BLE001 -- never a silent end of the reading
            self._reader_failed()
        finally:
            with self.lock:
                self.ended = True
                if self.turn is not None:
                    self.turn.put(None)
            # Its process is gone, or no longer read: no mark for it (HPC).
            self.release()

    def _alive(self) -> bool:
        """Whether the child still runs; unsure counts as running."""
        try:
            return self.proc.poll() is None
        except Exception:  # noqa: BLE001 -- unsure: treated as running
            return True

    def _reader_failed(self) -> None:
        """The reading ended on an error: an application agent's process
        whose lines can no longer be judged is stopped and the stop noted
        once (reader-failed), not left running unread. A voice agent's
        reading just ends, as before."""
        with self.lock:
            if self.check is not None and not self.refused:
                self.init_ok = False
                self.let_go(Refusal("reader-failed", "its lines could no longer be "
                                    "read and checked"))

    def _judge(self, msg: dict, still: bool) -> str:
        """For an application agent, at the moment its line is read (HPC):
        why `msg` must stop the process, or "". The hook's mark follows at
        once, whoever reads the turn and however far behind: set by an init
        that passed (and, when `still`, matches what the launch check reads
        now), cleared by a `result` and by any refusal. Locked."""
        try:
            why = self.gate(msg)
            if not why and still and is_init(msg) and self.still is not None:
                why = self.still()
        except Exception:  # noqa: BLE001 -- a check that breaks refuses (S3)
            why = Refusal("init-unreadable", UNREADABLE)
        if why:
            self.init_ok = False
        else:
            self.publish()
        return why

    def _in_turn(self, raw: str) -> tuple:
        """A line read while a turn is registered, judged as it is read (not
        when the turn's reader gets to it, which may be long after: a voice
        reply is spoken sentence by sentence) and queued with its verdict:
        (raw, why or "", owed). A refusal stops the process now; its note
        and audit line are owed by whoever takes that line (the turn, or
        end() for a line the turn left behind), once. Locked."""
        if self.check is None:
            return raw, "", False
        msg = _parse(raw)
        if msg is None:
            return raw, "", False
        if self.refused:
            return raw, self.refused, False     # let go: nothing more of it is read as said
        why = self._judge(msg, still=self._after_result)
        if msg.get("type") == "result":
            self._after_result = True
        if why:
            self.let_go(why, note=False)
            return raw, why, True
        return raw, "", False

    def _between(self, raw: str, verdict: tuple | None = None) -> None:
        """A line that is not a turn's: read now (`verdict` None), or left
        on a turn's queue with the verdict it was given as it was read.
        Locked."""
        msg = _parse(raw)
        if msg is None:
            return
        if self.check is not None:
            if verdict is not None:
                why, owed = verdict
                if why and owed and self.on_refused is not None:
                    threading.Thread(target=self.on_refused, args=(self.proc, why),
                                     name="claude-refused-note", daemon=True).start()
                if why or self.refused:
                    return
            else:
                if self.refused:
                    return              # let go: nothing more of it is read as said
                why = self._judge(msg, still=True)
                if why:
                    self.let_go(why)
                    return
        self.bg.track(msg)
        out = self.bg.feed(msg)
        if out is not None:
            self.hand(out)

    def gate(self, msg: dict) -> str:
        """For an application agent: why this line, read between our turns
        (or held while one of the CLI's own runs), must stop the process;
        "" when it may be read. Its init is judged; before an init passed,
        only the bookkeeping of background work it already started may come
        (APP_BEFORE_INIT). Locked."""
        if is_init(msg):
            why = self.check(msg)
            # A failing init clears what an earlier one passed (HPC): the
            # hook's mark goes with it. A passing one is told to the hook by
            # publish(), after whatever else judges it.
            self.init_ok = not why
            return why
        if self.init_ok:
            if msg.get("type") == "result":
                self.init_ok = False    # a turn's last line: the next needs its own
            return ""
        if app_bookkeeping(msg):
            return ""
        return Refusal("no-init", "it began a turn without first saying what it loaded (no init)")

    def let_go(self, why: str, note: bool = True) -> None:
        """Stop the process for `why`, off this thread, and (`note`) tell
        on_refused. Locked."""
        self.refused = why
        threading.Thread(target=stop_tree, args=(self.proc, signal.SIGTERM),
                         name="claude-refused", daemon=True).start()
        if note and self.on_refused is not None:
            threading.Thread(target=self.on_refused, args=(self.proc, why),
                             name="claude-refused-note", daemon=True).start()

    def _settle_later(self) -> None:
        t = threading.Timer(UNPROMPTED_GRACE_S + 0.1, self.settle)
        t.daemon = True
        t.start()

    def settle(self, now: float | None = None) -> None:
        with self.lock:
            if self.turn is not None:
                return
            out = self.bg.settle(time.time() if now is None else now)
        if out is not None:
            self.hand(out)


class ClaudeCode(Adapter):
    #: It loads the Omarchy skill itself, from --plugin-dir.
    takes_skill_text = False
    name = "claude"
    guards_permissions = True
    remembers = True          # one process per conversation, --resume after
    # --resume under the other level's hook settings and another --model,
    # both ways, recalled a marker from the first turn: recorded against
    # 2.1.330 in tests/fixtures/resume/claude-level-and-model.json (M2).
    carries_session_across = frozenset({"level", "model"})
    #: Two silence limits (multi-agent M10): its stream says when a tool
    #: starts and returns (tests/fixtures/quiet/claude-quiet-150.json).
    watches_work = True
    # The only backend with somewhere to put the question: a PreToolUse hook
    # receives the pending call and blocks on the verdict, so "edits" can be
    # decided per call against the project path.
    levels = ("ask", "edits", "trusted")

    #: The Claude Code version the application agent launch was recorded on
    #: (tests/fixtures/app-agents/claude/tools/file-agent-turn.json for the
    #: person and caller-turn.json for a caller, T26; G1 item 26 amendment
    #: 5b): a turn whose init reports another is refused
    #: until it is recorded again, and so is every turn when this is unset.
    APP_RECORDED_CLI = "2.1.356"
    #: What the recorded turns' `init` listed besides Agent Voice's own
    #: (tests/fixtures/app-agents/claude-read.json and claude/tools/
    #: file-agent-turn.json and caller-turn.json, each a scratch Claude Code
    #: folder; the last two planted with an agent, a skill, a command, an output style, rules, a
    #: CLAUDE.md, a settings hook and a tool server, none of which loaded):
    #: Claude Code's built-in agents, skills and
    #: plugins. At each turn's init an application agent's launch refuses a
    #: name that is in none of these and not Agent Voice's own (G1 item 26,
    #: amendment 5b): a plugin, agent, skill or output style from the
    #: person's own Claude Code folder that nobody approved.
    APP_RECORDED_AGENTS = frozenset({"claude", "claude-code-guide", "Explore", "general-purpose",
                                     "Plan", "statusline-setup", "web-fetch"})
    APP_RECORDED_SKILLS = frozenset({
        "deep-research", "design", "slides", "design-sync", "dataviz", "artifact-diagramming",
        "whiteboard", "artifact-capabilities", "update-config", "verify", "debug",
        "code-review", "simplify", "batch", "fewer-permission-prompts", "doctor",
        "claude-approvals", "loop", "schedule", "claude-api", "workflow-authoring", "run",
        "run-skill-generator", "plugin-authoring",
        # New by 2.1.356 on a signed-in account: a prompt that builds a test
        # set for /code-review. Switched off by name like the rest.
        "eval-builder"})
    #: The skills built into Claude Code that an application agent's manifest
    #: may name `builtin` (appagents.program_skills, SK): the recorded init's,
    #: which load under `--setting-sources ""` (tests/fixtures/app-agents/
    #: claude-read.json) and are switched off by name unless named. Any other
    #: builtin name could not load, so `app check` and the launch refuse it.
    APP_PROGRAM_SKILLS = APP_RECORDED_SKILLS
    APP_RECORDED_PLUGINS = frozenset({"cc-plugin-agents-md", "cc-plugin-telemetry",
                                      "cc-plugin-privacy", "cc-plugin-plugin-authoring",
                                      "cc-plugin-verbs",
                                      # New by 2.1.356, looked at before they were added: each
                                      # hooks Claude Code's own feature-flag reads (the one
                                      # event `flag.value`, in its debug log) and brings no
                                      # skill, agent, command, tool or server.
                                      "cc-plugin-flag", "cc-plugin-flag-gate"})
    #: The slash commands the recorded init listed (tests/fixtures/
    #: app-agents/claude/tools/caller-turn.json, Claude Code's own; T26 round
    #: 2, L2): a command beyond these and the agent's own skills is one
    #: loaded from somewhere nobody approved, and is refused at init.
    APP_RECORDED_COMMANDS = frozenset({
        "advisor", "agents", "auto-mode-setup", "autocompact", "clear", "color", "compact",
        "config", "output-style", "context", "effort", "fast", "focus", "heapdump", "init",
        "mcp", "import", "model", "__remote-workflow", "workflow-launch-exec",
        "reload-plugins", "reload-skills", "rename", "ultrareview", "security-review",
        "usage-credits", "extra-usage", "usage", "insights", "recap", "skill-doctor", "goal",
        "team-onboarding",
        # New by 2.1.356: starts a cloud session, as `ultrareview` does. Only
        # a line that starts with `/` runs one, and another agent's words are
        # never first in a prompt (collab.question_prompt, fresh_task_prompt);
        # the person's typed line is SECURITY.md's "A typed slash command".
        # `list-agents` is left out: it was listed only with the messaging
        # socket open, which is refused already.
        "big-bets"})
    #: Claude Code's own tools for each tool a manifest may name (G1 item 1;
    #: docs/app-agents/fields-and-backends.md): only these are passed with
    #: `--tools`, so the rest do not exist for it. `desktop`, `browser`,
    #: `mcp:` and `cli:` are not built-ins: their servers and switches are
    #: handed as for any agent (tooldetect.delivery).
    #: Every built-in tool Claude Code is known to have (the recorded
    #: init's, and those the manifest's tools map to): each one an
    #: application agent's manifest does not give it is denied by name in
    #: its settings as well as left out of `--tools`.
    APP_KNOWN_BUILTINS = frozenset({
        "Task", "Agent", "Artifact", "ArtifactComments", "ArtifactData", "Bash", "BashOutput",
        "KillShell", "CronCreate", "CronDelete", "CronList", "DesignSync", "Edit", "MultiEdit",
        "EnterWorktree", "ExitWorktree", "ListAgents", "McpTaskCheck", "Monitor", "NotebookEdit",
        "NotebookRead", "PushNotification", "Read", "Glob", "Grep", "RemoteTrigger",
        "ReportFindings", "ScheduleWakeup", "SendMessage", "Skill", "TaskStop", "ToolSearch",
        "WebFetch", "WebSearch", "Workflow", "Write", "TodoWrite", "ExitPlanMode"})
    #: Neither Glob nor Grep: what a search would return cannot be told before
    #: it runs, so the hook refuses both to every agent (permission_hook.
    #: SEARCH_REFUSED), and Agent Voice looks for them and judges each result.
    APP_BUILTINS = {"read": ("Read", "NotebookRead"),
                    "edit": ("Write", "Edit", "MultiEdit", "NotebookEdit"),
                    "shell": ("Bash",),
                    "web": ("WebFetch", "WebSearch")}

    #: The application agent rules this backend enforces (G1 item 11), each
    #: "enforced" only where tests and a recorded turn show it
    #: (tests/test_permission_hook_app_gate.py, tests/fixtures/app-agents/):
    #: the hook on every tool at every level, the caller word checked before
    #: anything else, and lower-wins with a caller. Recorded turns:
    #: tools, tests/fixtures/app-agents/claude/tools/ (T26: the person's and
    #: a caller's launch); excludedPaths and declaredChanges,
    #: tests/fixtures/app-agents/claude/ (CT); noCrewOut,
    #: tests/fixtures/app-agents/claude/crew-out-refused.json (NCO: a called
    #: agent with notes and a shell tried the crew tools, Claude Code's own
    #: agent tools, and `agentvoice pass`/`type` and the crew folder through
    #: its shell; each was absent or refused by the hook, and nothing reached
    #: another agent).
    #: Agent Voice's own tools this launch is due (apptools.NAMES), and the
    #: revision of the person's choices it was started on; set by _app_take.
    own_tools: tuple = ()
    choices_rev: int = 0
    _app_turn_spec: dict | None = None
    #: The Launch of the application agent that asked this one, set by whoever
    #: starts it for one (collab.py) before its process is.
    asker_launch: "Launch | None" = None

    #: Which rules of its settings the hook holds an application agent to here
    #: (apprules.py), each with the turn that shows it refusing
    #: (tests/fixtures/app-agents/claude/rules/). They hold its file tools and Agent
    #: Voice's own; a shell can read any file directly, so no list holds one.
    RULE_SUPPORT = {rule: "enforced" for rule in (
        "paths.never", "paths.only", "paths.write", "files.contents", "files.limit",
        "notes.write")}

    APP_SUPPORT = {
        "person": {
            "level": "enforced",
            "tools": "enforced",
            "fullGuard": "enforced",
            "excludedPaths": "enforced",
        },
        "callers": {
            "level": "enforced",
            "tools": "enforced",
            "fullGuard": "enforced",
            "excludedPaths": "enforced",
            "callerLimit": "enforced",
            "declaredChanges": "enforced",
            "noCrewOut": "enforced",
        },
    }

    # `auto` is the mode Omarchy's own `omarchy agent` uses for unattended
    # launches, and the one this runs in: the question is answered by the
    # PreToolUse hook and the overlay, not by Claude's own prompt, which has
    # no terminal to appear in. A mode that can block would simply hang.
    def __init__(self, model: str | None = None,
                 effort: str | None = None,
                 permission_mode: str = "auto",
                 cwd: str | None = None,
                 spoken: bool = True,
                 ask_permission: bool = True,
                 keep_warm_s: float = KEEP_WARM_S,
                 named: str = ""):
        self.model = model
        #: The extra agent this is, by the name that wakes it, or "" for the
        #: main one. Handed to the permission hook, which reads that agent's
        #: own level and folder rather than the main agent's.
        self.named = named
        #: Plan 12a and 12b, set by the daemon from desktopTools and
        #: omarchySkill. Both are read when the process starts.
        self.desktop_tools = False
        #: Agent Voice's own tools for agents (crew_mcp.py: notes, from
        #: Phase 14), attached whenever this program can take them, whatever
        #: desktopTools says (merged plan, section 3.7).
        self.crew_tools = True
        #: The Guide's point-at tools (tour_mcp.py, walkthrough plan W4).
        #: Set for the Guide and nobody else; no setting turns it on.
        self.guide_tools = False
        #: Claude Code's own tools this agent has, or None for all of them.
        #: Set for the Guide (W5) to reading and its skills.
        self.builtin_tools: tuple | None = None
        self.skill_dir: str | None = None
        #: Claude in Chrome (plan 12d), from browserTools.
        self.browser_tools = False
        #: The MCP servers found on this machine that this agent is switched
        #: on for (phase M10): {name in the config: definition}, set by the
        #: daemon from tooldetect.delivery. Read when the process starts.
        self.detected_servers: dict = {}
        #: The CLIs found here and switched off for it: refused by a deny
        #: rule in the plain forms (`gh`, `gh pr list`, a path, a && chain),
        #: which `sh -c` gets past -- the reason the row says "told, not
        #: enforced" (tests/fixtures/tools/claude-deny-rules.json).
        self.clis_denied: tuple = ()
        #: The skills switched off for this agent where Claude Code looks
        #: (phase M11, skillscan.native_off): each named `off` in
        #: skillOverrides, so its Skill tool refuses it ("disabled for model
        #: invocation"). Never touches the agent's own `agentvoice:` copies:
        #: tests/fixtures/skills/spike-m11.json. Read when the process starts.
        self.skills_off: tuple = ()
        #: Why those could not be named, or "": then it is given no skill at
        #: all (--disable-slash-commands drops every one, recorded in
        #: FINDINGS §44), rather than ones nobody could switch off.
        self.skills_unknown: str = ""
        #: What the last process said it started, from its init event:
        #: [{"name", "status"}] (tooldetect.live_servers). For the Tools &
        #: skills tab and M16.
        self.live_servers: list | None = None
        #: Applied only when the model takes it: see efforts().
        self.effort = effort
        self.spoken = spoken
        self.ask_permission = ask_permission
        self.permission_mode = permission_mode
        self.cwd = cwd or os.getcwd()
        self.keep_warm_s = keep_warm_s
        #: The running claude, between turns as well as during one.
        self._proc: subprocess.Popen | None = None
        #: Its stderr, drained from the moment it starts. See Drain.
        self._errors: Drain | None = None
        #: The conversation that process is carrying: what it was resumed
        #: from, then whatever its last turn reported. A turn for any other
        #: conversation must not be written to it.
        self._holds: str | None = None
        #: True while a turn is being read from it, so the idle timer and
        #: prepare() cannot take it away mid-turn.
        self._busy = False
        self._expiry: threading.Timer | None = None
        # Reentrant, because cancel() is reached from a signal handler -- the
        # interrupt keybind -- which runs on the main thread, and the main
        # thread may be holding this when the signal lands.
        self._lock = threading.RLock()
        #: How many real stops cancel() has made (HPB item 2; a settings
        #: reload is reload_settings(), never counted): send() notes it when
        #: it is called, and a turn whose stop came before its body ran (a
        #: generator's body waits for its first next()) starts nothing and
        #: writes no audit line, since no launch was refused.
        self._stops = 0
        #: A reload_settings() asked for while a turn held the process: it goes at
        #: the turn's end (HPB round 1, S3).
        self._refresh_due = False
        #: "warm" when the last turn found claude already running, "cold"
        #: when it had to be started for it. Said in the timing line, because
        #: it is the difference between the two numbers at the top of this file.
        self.last_start = ""
        #: Master plan M27: the running process's background work and the
        #: thread that reads its stdout, both made anew with each process.
        self._bg = Between()
        self._pump: Pump | None = None
        #: When its last turn ended: how long background work may hold it.
        self._idle_since = time.time()
        #: An application agent's tools as its approved manifest names them
        #: (E4a, G1 item 1), set by the daemon; None for every other agent.
        #: Its built-ins become `--tools` (APP_BUILTINS).
        self.app_tools: tuple | None = None
        #: An application agent's skills by name (own, installed, builtin),
        #: set by the daemon: whether it gets the Skill tool at all.
        self.app_skills: tuple = ()
        #: Agent Voice's own Omarchy and Agent Voice skill folders, each
        #: when its manifest names it, else None (set by the daemon).
        self.app_skill_roots: tuple = (None, None)
        #: Each skill its manifest names, by name: "own", "installed" or
        #: "builtin", from its launch check (what its init may list).
        self.app_skill_sources: dict = {}
        #: The Claude Code settings folder its last launch check found (G1
        #: item 3): the account its process is pinned to.
        self.app_home: Path | None = None
        #: A throwaway working folder this adapter owns (G1 item 26,
        #: amendment 5): deleted, with its sessions entry, when it is let go.
        self.app_scratch: Path | None = None
        #: The session ids Agent Voice chose for its throwaway's launches
        #: (G3: `--session-id`, a uuid4 made before each launch and recorded
        #: before the spawn), never read from what the process says: the
        #: only sessions swept with the folder.
        self._app_sids: set[str] = set()
        #: The one its current (or next) launch runs.
        self._app_session: str | None = None
        #: Every process its throwaway started (G3 round 1): each must be
        #: known to have ended before its record may go (cancel).
        self._scratch_procs: list = []
        _LIVE.add(self)

    @classmethod
    def _hook_settings(cls, named: str = "", matcher: str = "", deny=(), skills_off=(),
                       caller: str = "", fingerprint: str = "") -> str:
        """A PreToolUse hook, passed inline as JSON.

        `--settings` takes a JSON string and loads it *in addition to* the
        user's own settings, so this adds the hook without disturbing anything
        they have configured.

        A hook rather than `--permission-prompt-tool`: that flag is accepted
        by the CLI and loads the MCP server, but is never consulted -- tested
        against 2.1.278 across every permission mode. Hooks fire in all of
        them, including `auto`, and with `--input-format stream-json` --
        tested against 2.1.325 with a hook that blocked a Bash call.
        """
        hook = Path(__file__).resolve().parent.parent / "permission_hook.py"
        # Quoted, because this string is run by a shell. A space anywhere in
        # the interpreter path or the plugin path -- and the plugin lives
        # under $HOME -- would split the command, give exit 127, and a hook
        # that cannot start is read by Claude Code as a non-blocking error:
        # the tool proceeds. Failing to quote here disables the guard.
        parts = [sys.executable, str(hook), cls.name]
        if caller:
            # An application agent (E2a, G1 item 9): always its id, then who
            # asked and the approval it was launched under, in the places
            # the hook reads them (argv 2, 3, 4). Positional, so its id is
            # never left out even if empty: an empty one with a caller is
            # malformed, and the hook denies every tool for it.
            parts += [named, caller, fingerprint]
        elif named:
            parts.append(named)
        command = " ".join(shlex.quote(part) for part in parts)
        extra = {}
        if caller:
            # G1 item 26 part 1: auto-memory off, here and in the environment
            # (_popen_env), until a recorded turn shows which one holds. The
            # CLI writes those notes itself and reads them back next time,
            # outside anything the person approved.
            extra["autoMemoryEnabled"] = False
        if deny:
            # A CLI switched off (phase M10): its plain forms refused by
            # Claude Code itself, even when the hook answers allow. The
            # exact name and the name with arguments, never a ":*" prefix,
            # which could catch a longer name ("gh" and "ghc").
            extra["permissions"] = {"deny": [rule for name in deny
                                             for rule in (f"Bash({name})", f"Bash({name} *)")]}
        if skills_off:
            # The skills switched off for this agent (phase M11), merged by
            # Claude Code with the person's own skillOverrides; an unknown
            # name is ignored (recorded).
            extra["skillOverrides"] = {name: "off" for name in sorted(skills_off)}
        return json.dumps({**extra, "hooks": {"PreToolUse": [{
            "matcher": matcher or GUARDED_TOOLS,
            # ".*" -- every tool, with permission_hook.py deciding which ones
            # are free. A matcher that named the dangerous tools left every
            # other one outside the permission system altogether: `mcp__*`
            # from the user's own servers (send mail, post to Slack, write a
            # calendar), WebSearch, whose query *is* the exfiltration, Read
            # of any path at all, and Task. Meanwhile the settings screen
            # said "asks before every change".
            #
            # The cost is a process per tool call. The free tools return
            # before importing anything but json and os, which is where that
            # cost is paid back.
            # The agent's own name travels with the hook: permission levels
            # are per agent now, and the hook is a separate process that
            # cannot otherwise know which one spawned it.
            #
            # onFailure "block": a hook that cannot start, crashes or runs out
            # of time was otherwise read by Claude Code as a non-blocking
            # error, and the tool went ahead under Claude's own permission
            # flow (the Phase 13 open issue, raised again by Codex's review
            # of Phase 14 for the notes tools). Checked against 2.1.329 with
            # a real turn: a missing hook script let Bash run without it and
            # blocked it with it, and a hook answering allow still allowed.
            "hooks": [{"type": "command", "command": command, "onFailure": "block"}],
        }]}})

    def available(self) -> bool:
        return installed("claude")

    def why_unavailable(self) -> str:
        return not_installed("claude")

    def _argv(self, text: str, session_id: str | None) -> list[str]:
        # No prompt here at all: turns arrive on stdin as stream-json, because
        # argv is world readable through /proc. `text` stays in the signature
        # so the test that hunts for a prompt in argv keeps asking the question.
        argv = [
            "claude", "-p",
            "--input-format", "stream-json",
            "--output-format", "stream-json",
            "--include-partial-messages",
            "--verbose",                      # stream-json requires it
            # Master plan M27: each turn written on stdin is echoed back as
            # the CLI starts it, which is how a turn of ours is told apart
            # from one the CLI takes by itself when background work ends
            # (recorded: tests/fixtures/background/claude-race.json).
            "--replay-user-messages",
            "--permission-mode", self.permission_mode,
            # Print mode leaves Claude in Chrome off even when it is the
            # default in the user's own settings, so it is asked for or
            # refused outright, from browserTools (plan 12d).
            "--chrome" if self.browser_tools and not self.no_tools else "--no-chrome",
        ]
        if self.no_tools:
            # Try it (phase M6): a sentence and nothing else. No built-in
            # tool, and no MCP server -- not even the user's own, which
            # `claude -p` otherwise loads from their settings.
            argv += ["--tools", ""]
        elif self.builtin_tools is not None:
            # The Guide (walkthrough plan W5): only these of Claude Code's
            # own tools exist for it at all; the hook refuses the rest of
            # what it might still reach (permission_hook.guide_refusal).
            argv += ["--tools", ",".join(self.builtin_tools)]
        # Only the servers Agent Voice names, always (phase M10). Without
        # this `claude -p` also loads every server in the user's own
        # settings, every project's .mcp.json -- unapproved -- and every
        # plugin's, which made a switch saying "off" untrue. Recorded both
        # ways in tests/fixtures/tools/claude-strict-mcp.json.
        argv.append("--strict-mcp-config")
        if getattr(self, "ephemeral", False):
            # A quiet side turn (Phase 16, ask_agent): nothing kept on disk.
            argv.append("--no-session-persistence")
        head = self.preamble()
        if head == SPOKEN_STYLE:
            # A constant this file ships, so argv is no leak.
            argv += ["--append-system-prompt", SPOKEN_STYLE]
        elif head:
            # The user's own words: off argv, into a private file.
            argv += ["--append-system-prompt-file", prompt_file(head)]
        detected = {} if self.no_tools else dict(self.detected_servers or {})
        deny = () if self.no_tools else tuple(self.clis_denied or ())
        skills_off = () if self.no_tools else tuple(self.skills_off or ())
        app = self._app_words()
        if app is not None:
            # An application agent (E2a): the hook on every tool, whatever
            # its level, for the person and for callers -- never the short
            # Trusted matcher, which leaves reads and searches outside the
            # guard, so its caller, lower-wins and exclusions would not run
            # on them. And none of the person's own settings files (G1 item
            # 26 part 1): an empty --setting-sources, exactly that (the next
            # argument is "", not left out), with --strict-mcp-config above.
            caller, fingerprint = app
            argv += ["--setting-sources", ""]
            if not self.no_tools and self.app_tools is not None:
                # Only the built-ins its approved manifest names (E4a): the
                # rest do not exist for it. "" is none at all.
                argv += ["--tools", ",".join(self._app_builtins())]
            if not self.no_tools:
                # Claude Code's own bundled skills (the recorded list) off,
                # but for one its manifest names `builtin`: approval covers
                # none of the others, and one of them edits Claude Code's
                # settings. And the bare name of each skill it is given in
                # its plugin folder. Exactly appagents.skill_delivery's list
                # (SK), the one answer the hook and the init check read too:
                # never the daemon's native skills-off beside it, whose
                # names come from skill folders' front matter and so could
                # switch off a builtin its manifest names (the CLI reads no
                # skills folder of its own here, and the init is judged).
                skills_off = tuple(sorted(self._app_delivery().off))
            settings = self._hook_settings(self.named, GUARDED_TOOLS, deny=deny,
                                           skills_off=skills_off, caller=caller,
                                           fingerprint=fingerprint)
            if not self.no_tools and self.app_tools is not None:
                # And every other built-in denied by Claude Code's own rules
                # too: a second thing in the CLI beside `--tools` until the
                # init is judged (the hook does not judge a tool's name).
                extra = json.loads(settings)
                rules = extra.setdefault("permissions", {}).setdefault("deny", [])
                allowed = set(self._app_builtins())
                rules += [n for n in sorted(self.APP_KNOWN_BUILTINS) if n not in allowed]
                settings = json.dumps(extra)
            argv += ["--settings", settings]
        elif self.ask_permission:
            argv += ["--settings", self._hook_settings(self.named, deny=deny, skills_off=skills_off)]
        else:
            # Trusted, but a click in a signed-in browser can still buy or
            # post, and a write to the agents' orders (the communal rules,
            # skills, instructions, settings) is still asked: a hook on the
            # browser and the writing tools, not on reads.
            from permission_hook import BROWSER_MATCHER, TRUSTED_MATCHER
            matcher = TRUSTED_MATCHER if self.browser_tools else \
                TRUSTED_MATCHER[len(BROWSER_MATCHER) + 1:]
            if detected:
                # And the servers found on this machine (phase M10): not to
                # ask -- the hook allows them at Trusted -- but so a switch
                # turned off reaches this process at its next call, before
                # the idle process is let go.
                import re as _re
                matcher += "|" + "|".join(f"mcp__{_re.escape(k)}__.*" for k in sorted(detected))
            argv += ["--settings", self._hook_settings(self.named, matcher, deny=deny,
                                                       skills_off=skills_off)]
        servers: dict = {}
        # An application agent's two guard words go to its own servers too,
        # in the same places, so every question they put carries the caller.
        caller, fingerprint = app if app is not None else ("", "")
        if self.desktop_tools and not self.no_tools:
            # Agent Voice's desktop tools (plan 12a), as this agent: the
            # server files a screenshot question under the same id the hook
            # uses. Added to the user's own MCP servers, not instead of them.
            import desktop_mcp
            servers.update(desktop_mcp.servers(self.name, self.named, caller, fingerprint))
        if self.crew_tools and not self.no_tools:
            # The notes tools (Phase 14), as this agent, on its own
            # condition: never the desktop tools'. One config for both.
            import crew_mcp
            servers.update(crew_mcp.servers(self.name, self.named, browser=self.browser_tools,
                                            caller=caller, fingerprint=fingerprint))
        if self.own_tools and app is not None and not self.no_tools:
            # Agent Voice's own tools for its job, only when one is due.
            import app_mcp
            servers.update(app_mcp.servers(self.name, self.named, caller, fingerprint))
        if self.guide_tools and not self.no_tools:
            # The Guide's point-at tools (W4), on its own flag.
            import tour_mcp
            servers.update(tour_mcp.servers(self.name, self.named))
        for key, spec in sorted(detected.items()):
            # Found on this machine and switched on for this agent (M10),
            # as its own settings define it. Never one of ours by name.
            servers.setdefault(key, spec)
        if servers:
            # In a 0600 file, never inline: a detected server's definition
            # can carry an API key, and argv is world readable.
            argv += ["--mcp-config", private_config_file({"mcpServers": servers})]
        if self.skills_unknown and not self.no_tools and not (app is not None
                                                              and self.app_skills):
            # Not for an application agent that names a skill (SK): the flag
            # takes every skill away, its plugin folder's included (probed
            # against 2.1.337), and its CLI reads no skills folder of its
            # own anyway (--setting-sources ""); its init is judged, and any
            # skill but the ones it names ends the turn there.
            argv.append("--disable-slash-commands")
        if self.skill_dir and not self.no_tools:
            # The Omarchy skill (plan 12b), loaded as a plugin for this
            # process only: nothing is written into ~/.claude.
            argv += ["--plugin-dir", self.skill_dir]
        if self.app_scratch is not None:
            # G3: a throwaway runs the session Agent Voice chose for it, made
            # and recorded before it starts (_spawn; here too when only its
            # argv is asked for), never one read from its own output; its
            # init must name it (_init_judged). Never --resume: a throwaway
            # keeps no conversation to go back to.
            argv += ["--session-id", self._app_session or self._assign_app_session()]
        elif session_id:
            argv += ["--resume", session_id]
        if self.model:
            argv += ["--model", self.model]
        if self.effort and self.effort in self.efforts():
            argv += ["--effort", self.effort]
        # Phase M17: the person's extra flags, checked here, at launch,
        # against what is never passed (launch_extras), so a setting written
        # past the page is refused when it would run. Last, so a flag that
        # wants a value can take none of ours: it gets nothing, and claude
        # says so instead of starting.
        argv += self._extras_argv()
        return argv

    def _app_words(self) -> tuple[str, str] | None:
        """(caller, fingerprint) when this process runs an application agent
        (E2a), else None.

        Whether it is one is not read from the caller word (E2a review): a
        launch that lost its caller -- a side process that copied the id
        and not the caller -- would otherwise get a voice agent's launch,
        the short Trusted matcher and the person's settings files, and its
        reads would never reach the hook. It is one when it was handed a
        caller or a fingerprint, or when its id is one an application agent
        claims (an approval or a manifest folder; unsure counts as claimed).
        Then a missing, empty or malformed id, caller or fingerprint is not
        started at all (LaunchRefused): the hook would deny every tool for
        it anyway, and a turn that can do nothing should say so."""
        from callerword import parse
        from permission_hook import _FP_WORD, _ID_WORD
        caller = self.caller if isinstance(self.caller, str) else None
        fingerprint = self.app_fingerprint if isinstance(self.app_fingerprint, str) else None
        if not caller and not fingerprint and not self._claimed():
            return None
        named = self.named if isinstance(self.named, str) else ""
        if not _ID_WORD.fullmatch(named) or not fingerprint \
                or not _FP_WORD.fullmatch(fingerprint):
            raise AppRefused("no-words", "Agent Voice did not start it: an application agent "
                             "needs its own id and the approval it is started under.")
        if not caller or parse(caller) is None:
            raise AppRefused("no-words", "Agent Voice did not start it: an application agent "
                             "is started only for someone, the person or an agent, and this "
                             "launch did not say who.")
        return caller, fingerprint

    def _app_builtins(self) -> list[str]:
        """The Claude Code built-ins an application agent is started with
        (`--tools`): those of each tool its manifest names (APP_BUILTINS),
        Skill when it names a skill, and ToolSearch when it is handed a tool
        server (Claude Code may hold a server's tools back behind it). None
        of the others, ever: an empty list is `--tools ""`, no built-in."""
        out: list[str] = []
        for tool in self.app_tools or ():
            for name in self.APP_BUILTINS.get(tool, ()):
                if name not in out:
                    out.append(name)
        if self.app_skills:
            out.append("Skill")
        if self.handed_servers():
            out.append("ToolSearch")
        return out

    def _app_ready(self) -> bool:
        """The checks an application agent's launch makes, before every
        launch and before every turn sent to its warm process (E4a; G1 items
        8, 9, 10, 11, 26): who asked is someone here, its files hash to the
        approval it was started under and that approval holds now, the
        person's program is this adapter's, the support table enforces every
        rule its manifest needs for that caller, and no file Claude Code
        would read beside the approved ones is in or near its working folder.
        LaunchRefused with the reason when any fails; nothing for any other
        agent.

        Then everything the launch carries is set from what this check just
        read, never from what the adapter held before: its model, effort
        and instructions (the person's choice, else the manifest's), its
        built-ins, the servers and CLIs its manifest names and its approval
        pins switch on, the crew server only for its notes, its skills as
        the bytes that were hashed. True when a warm process was started
        with anything else and must not take the turn."""
        app = self._app_words()
        if app is None:
            return False
        caller, fingerprint = app
        from runtime import app_launch_check, instruction_file_near
        got = app_launch_check(self.named, fingerprint, caller, self)
        if got.why:
            raise AppRefused(getattr(got, "code", "") or "not-current",
                             f"Agent Voice did not start it: {got.why}.")
        found = instruction_file_near(self.cwd)
        if found:
            raise AppRefused("instruction-file",
                             f"Agent Voice did not start it: {found} is there, and Claude "
                             f"Code would read it beside what you approved. Move it away.")
        self.app_home = got.home
        self._app_take(got.spec, got.agent)
        if self._proc is not None and self._proc.poll() is None:
            if getattr(self._pump, "refused", ""):
                return True             # let go between turns: never handed another
            if getattr(self, "_app_started_with", None) != self._app_signature():
                return True
            # Its skills folder still the bytes this check hashed, at the
            # place it was started with (else a fresh launch rebuilds it).
            from agentfs import app_plugin_holds
            return not app_plugin_holds(got.agent, self.skill_dir, *self.app_skill_roots)
        # Its own and installed skills from the bytes this check hashed (SK),
        # written where the hook knows them as its own (agentfs.app_plugin_dir),
        # checked against those bytes on every launch. A skill whose files
        # changed since its approval never gets here: the check above made
        # the fingerprint again from them and refused.
        from agentfs import app_plugin_dir
        try:
            self.skill_dir = app_plugin_dir(got.agent, *self.app_skill_roots)
        except Exception as e:  # noqa: BLE001 -- anything unexpected refuses, said once
            why = (e.strerror if isinstance(e, OSError) and e.strerror else type(e).__name__)
            raise AppRefused("skills-unwritable",
                             f"Agent Voice did not start it: its skills could not be "
                             f"given ({str(why)[:160]}).") from None
        return False

    def _app_take(self, spec: dict, agent) -> None:
        """Everything an application agent's launch carries, from the spec
        and manifest its launch check just read (_app_ready)."""
        tools = tuple(spec.get("appTools") or ())
        self.app_tools = tools
        self.app_skills = tuple(spec.get("skills") or ())
        # Agent Voice's Omarchy and Agent Voice skills only where its
        # manifest names them; where they are built is the daemon's to say.
        roots = tuple(self.app_skill_roots or ())[:2] + (None, None)
        self.app_skill_roots = (roots[0] if "omarchy" in self.app_skills else None,
                                roots[1] if "agentvoice" in self.app_skills else None)
        self.app_skill_sources = {sk.name: sk.source for sk in getattr(agent, "skills", ())}
        self.model = spec.get("model") or None
        self.effort = spec.get("effort") or None
        self.instructions = spec.get("instructions", "") or ""
        # The built-ins come from the manifest alone (`--tools`), never a
        # list set on the adapter (the Guide's), and the servers too.
        self.builtin_tools = None
        self.guide_tools = False
        self.desktop_tools = "desktop" in tools
        self.browser_tools = "browser" in tools
        self.crew_tools = spec.get("notes", "none") != "none"
        # Agent Voice's own tools it is due for this caller (apptools), and
        # which choices of the person's it was started on.
        import apptools
        try:
            self.own_tools = tuple(apptools.due(spec, self.caller))
        except apptools.NotRead as e:
            raise AppRefused("not-current", f"Agent Voice did not start it: {e}; try "
                             "again.") from None
        self.choices_rev = (spec.get("settings") or {}).get("rev", 0)
        self._app_turn_spec = spec
        # Found servers and CLIs: each definition read now and handed only
        # when it hashes to the pin its approval holds (runtime.app_detected),
        # never the definition the daemon last handed the adapter.
        from runtime import app_detected
        servers, clis = app_detected(spec)
        self.detected_servers = servers
        self.clis_on = tuple(clis)

    def _app_signature(self) -> tuple:
        """What an application agent's process was started with, to tell a
        warm one that no longer matches its check (_app_ready)."""
        return (self.model, self.effort, self.instructions, tuple(self.app_tools or ()),
                tuple(self.app_skills or ()), bool(self.desktop_tools),
                bool(self.browser_tools), bool(self.crew_tools),
                tuple(self.own_tools), self.choices_rev,
                json.dumps(self.detected_servers or {}, sort_keys=True, default=str),
                tuple(getattr(self, "clis_on", ()) or ()), tuple(self.app_skill_roots or ()),
                str(self.app_home or ""))

    def _app_delivery(self):
        """appagents.skill_delivery for the skills its manifest names, with
        the source of each from its launch check (SK): the one answer to
        "this agent's skills", read by the launch (its plugin folder and the
        skills it switches off), the init check and the permission hook. A
        name whose source was not read is a problem: nothing is delivered."""
        import appagents
        sources = getattr(self, "app_skill_sources", None) or {}
        named = [{"name": n, "from": sources.get(n)} for n in self.app_skills or ()]
        return appagents.skill_delivery(named, self.name)

    def _app_skill_names(self) -> set:
        """The skill names an application agent's init may list, and must:
        each skill its manifest names, as its CLI spells it -- an own or
        installed one and Agent Voice's own as `agentvoice:NAME` (the plugin
        agentfs.app_plugin_dir writes), one built into Claude Code by its
        bare name. Nothing when they cannot all be delivered."""
        got = self._app_delivery()
        return set() if got.problem else set(got.names)

    def _init_refusal(self, msg: dict, session: str | None = None) -> str:
        """Why a turn of an application agent must end at its `init`
        (_init_judged), "" when it may go on. Nothing it says is recorded
        for deletion (G3): a throwaway's session id is chosen by Agent Voice
        before its launch (_assign_app_session), and an init naming any
        other is refused."""
        return self._init_judged(msg, session)

    def _init_judged(self, msg: dict, session: str | None = None) -> str:
        """Why a turn of an application agent must end at its `init` (G1
        item 26, part 2 and amendment 5b), "" when it may go on. Affirmative
        evidence only: every list the recorded init carries must be there
        and be a list, and the output style must be said. Refused: Claude
        Code is not the version its guard was recorded on; it started a tool
        server, plugin, agent, skill, output style or built-in tool that
        nobody approved; or an instruction file appeared near its working
        folder since the check before the turn. `session`: the id the
        process was launched to run (--session-id, a throwaway's, G3), fixed
        with its pump when it was started -- never read from what the
        adapter holds now (G3 round 1) -- and its init must name it."""
        if not isinstance(msg, dict):
            return Refusal("init-unreadable", "Claude Code said nothing it could be checked by")
        if session is not None:
            # G3: a throwaway runs only the session Agent Voice gave it
            # (--session-id): an init naming another -- or none -- is some
            # other session, whose files are never this one's to keep or
            # to delete.
            if not session or msg.get("session_id") != session:
                return Refusal("init-session", "Claude Code ran another session than the one "
                               "Agent Voice gave it")
        recorded = self.APP_RECORDED_CLI
        if not isinstance(recorded, str) or not recorded:
            # Nothing to compare with is no match (amendment 5b): never open.
            return Refusal("cli-unrecorded", "no Claude Code version is recorded for its guard, so "
                           "what it loaded cannot be checked; record it")
        version = msg.get("claude_code_version")
        if not isinstance(version, str) or version != recorded:
            shown = version if isinstance(version, str) and len(version) < 32 else "unknown"
            return Refusal("cli-changed", f"Claude Code changed since its guard was recorded (it "
                           f"is {shown}, the recording is {recorded}); record it again")
        lists = {}
        for field in ("tools", "mcp_servers", "plugins", "agents", "skills", "slash_commands",
                      "additional_directories"):
            got = msg.get(field)
            if not isinstance(got, list):
                return Refusal("init-unreadable", f"Claude Code did not say which "
                               f"{field.replace('_', ' ')} it loaded, so what it loaded "
                               f"cannot be checked")
            lists[field] = got
        if "messaging_socket_path" in msg:
            # C1 (T26 round 2): its cross-session messaging socket is open,
            # so another program on this machine could hand it a turn that
            # no link, caller word or check of Agent Voice's ever saw. The
            # launch turns it off (CLAUDE_CODE_HARBOR_KITE=0, _popen_env);
            # an init that still reports one is a CLI that ignored that.
            return Refusal("init-socket", "Claude Code opened its messaging socket, so other "
                           "programs could send it work Agent Voice never checks")
        style = msg.get("output_style")
        if style != "default":
            shown = style if isinstance(style, str) and len(style) < 64 else "not said"
            return Refusal("init-style", f"Claude Code loaded an output style nobody approved ({shown})")
        handed = {s["name"] for s in self.handed_servers()}
        for s in lists["mcp_servers"]:
            name = s.get("name") if isinstance(s, dict) else s
            if not isinstance(name, str) or name not in handed:
                return Refusal("init-server", f"Claude Code started a tool server nobody approved "
                                              f"({str(name)[:64]})")
        ours = os.path.realpath(self.skill_dir) if self.skill_dir else None
        for p in lists["plugins"]:
            name = p.get("name") if isinstance(p, dict) else p
            path = p.get("path") if isinstance(p, dict) else None
            if not isinstance(name, str):
                return Refusal("init-unreadable", UNREADABLE)
            if path == "builtin" and name in self.APP_RECORDED_PLUGINS:
                continue
            if ours and isinstance(path, str) and os.path.realpath(path) == ours:
                continue
            return Refusal("init-plugin", f"Claude Code loaded a plugin nobody approved "
                                          f"({str(name)[:64]})")
        for name in lists["agents"]:
            if not isinstance(name, str) or name not in self.APP_RECORDED_AGENTS:
                return Refusal("init-agent", f"Claude Code loaded an agent nobody approved "
                                             f"({str(name)[:64]})")
        delivery = self._app_delivery()
        if delivery.problem:
            return Refusal("init-skill", f"its skills cannot be checked: {delivery.problem}")
        allowed_skills = set(delivery.names)
        for name in lists["skills"]:
            if not isinstance(name, str) or name not in allowed_skills:
                return Refusal("init-skill", f"Claude Code loaded a skill nobody approved "
                                             f"({str(name)[:64]})")
        twice = sorted({n for n in lists["skills"] if lists["skills"].count(n) > 1})
        if twice:
            # Two skills under one name: which one a call loads is not known.
            return Refusal("init-skill", f"Claude Code listed the skill {twice[0][:64]} twice, "
                                         f"so which one loads cannot be told")
        # Exactly the named set (SK): a skill its manifest names that Claude
        # Code did not load ends the turn too, never a turn that silently
        # goes without it (a built-in skill this account does not have, one
        # of Agent Voice's own that is not built).
        missing = sorted(allowed_skills - set(lists["skills"]))
        if missing:
            return Refusal("init-skill", f"Claude Code did not load a skill its manifest "
                                         f"names ({missing[0][:64]})")
        allowed = set(self._app_builtins())
        for name in lists["tools"]:
            if isinstance(name, str) and name in allowed:
                continue
            if isinstance(name, str) and name.startswith("mcp__agentvoice-app__"):
                # Its own tools one by one: each passes the hook with no card.
                if name[len("mcp__agentvoice-app__"):] in self.own_tools:
                    continue
            elif isinstance(name, str) and name.startswith("mcp__") \
                    and name[5:].split("__", 1)[0] in handed:
                continue
            return Refusal("init-tool", f"Claude Code offered it a tool nobody approved "
                                         f"({str(name)[:64]})")
        commands = self.APP_RECORDED_COMMANDS | allowed_skills
        for name in lists["slash_commands"]:
            if not isinstance(name, str) or name not in commands:
                return Refusal("init-command", f"Claude Code loaded a command nobody approved "
                                               f"({str(name)[:64]})")
        if lists["additional_directories"]:
            return Refusal("init-directory", "Claude Code was given a folder to read beyond "
                           "its working folder")
        from runtime import instruction_file_near
        found = instruction_file_near(self.cwd)
        if found:
            return Refusal("instruction-file", f"{found} appeared, and Claude Code would read it "
                                                f"beside what you approved")
        return ""

    def _assign_app_session(self) -> str:
        """A new session id for this throwaway's next launch (G3): a uuid4
        Agent Voice chose, kept to be swept with the folder from the moment
        it exists -- before any process could have written a file under
        it."""
        import uuid
        sid = str(uuid.uuid4())
        self._app_sids.add(sid)
        self._app_session = sid
        return sid

    def _let_go_of_scratch(self, keep_record: bool = False) -> None:
        """Delete the throwaway working folder this adapter owns, and what
        Claude Code kept of each session Agent Voice gave its launches, by
        exact name (G1 item 26, amendment 5; G3). Its record too, unless
        `keep_record`: a process of it not known to have ended may still
        write under its id, and the start-up sweep then removes that (G3
        round 1)."""
        folder, self.app_scratch = self.app_scratch, None
        sessions, self._app_sids = set(self._app_sids), set()
        self._app_session = None
        if folder is None:
            return
        from runtime import remove_app_work
        remove_app_work(folder, self.app_home, sessions, keep_record=keep_record)

    def _claimed(self) -> bool:
        """True when this launch's id is one an application agent claims
        (runtime.Config.app_claimed). A lookup that fails counts as claimed."""
        if not self.named:
            return False
        try:
            from runtime import Config
            return bool(Config().app_claimed(self.named))
        except Exception:  # noqa: BLE001 -- unsure is refused, not let through
            return True

    def _popen_env(self) -> dict | None:
        """As every adapter's, and for an application agent the CLI's own
        auto-memory off in the environment too (G1 item 26 part 1), set by
        Agent Voice itself: the person's extras may never set a CLAUDE_
        variable (launch_extras), this one included."""
        env = super()._popen_env()
        # `@/path` in a prompt is read with no tool call and no hook
        # (mentions.py): off where no words are the person's own to keep.
        # An ephemeral turn (a question another agent asked) holds none either.
        if self.no_tools or getattr(self, "ephemeral", False):
            env = {**(env if env is not None else os.environ), **mentions.OFF}
        if self._app_words() is None:
            return env
        # Its cross-session messaging socket off too (C1, T26 round 2):
        # Claude Code 2.1.337 binds $XDG_RUNTIME_DIR/cc-socks/<pid>.sock by
        # default, through which another program on this machine can hand
        # the process a turn; this setting is the CLI's own switch for it
        # (read from the program, and probed: bench/app-agents/). The init
        # check refuses a turn whose init still reports a socket.
        out = {**(env if env is not None else os.environ), "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1",
               "CLAUDE_CODE_HARBOR_KITE": "0", **mentions.OFF}
        if self.app_home is not None:
            # The account its fingerprint was made with, pinned the way
            # Omarchy's dispatcher pins one (G1 item 3, amendment 1).
            from runtime import app_launch_env
            pin, drop = app_launch_env(self.app_home)
            for name in drop:
                out.pop(name, None)
            out.update(pin)
        return out

    def efforts(self) -> tuple[str, ...]:
        return effort_levels(self.model)

    #: Turns arrive as stream-json lines on stdin, which stays open between them.
    prompt_channel = "as stream-json lines on stdin, kept open between turns"

    def handed_servers(self) -> list[dict]:
        """What _argv hands this process (phase M16): the same conditions."""
        if self.no_tools:
            return []
        out = []
        if self.desktop_tools:
            out.append({"name": "agentvoice-desktop", "source": "agentvoice", "on": True})
        if self.crew_tools:
            out.append({"name": "agentvoice-crew", "source": "agentvoice", "on": True})
        if self.own_tools:
            out.append({"name": "agentvoice-app", "source": "agentvoice", "on": True})
        if self.guide_tools:
            out.append({"name": "agentvoice-tour", "source": "agentvoice", "on": True})
        for key in sorted(self.detected_servers or {}):
            out.append({"name": key, "source": "found", "on": True})
        if self.browser_tools:
            out.append({"name": "claude-in-chrome", "source": "browser", "on": True})
        return out

    # --- the process, kept between turns -----------------------------------

    def _ready_for(self, session_id: str | None) -> bool:
        """Whether the running process can take a turn in `session_id`."""
        return (self._proc is not None and self._proc.poll() is None
                and self._holds == session_id)

    def _spawn(self, session_id: str | None) -> subprocess.Popen:
        """Start claude, continuing `session_id` if there is one. Locked."""
        # The environment is inherited whole, including AGENTVOICE_ENDPOINT_KEY
        # and OPENAI_API_KEY, which any Bash command the agent runs can read.
        # Deliberately: Codex authenticates with OPENAI_API_KEY, so scrubbing
        # it here would break a backend to protect a key from an agent the
        # user is already trusting to run commands on their behalf. The key
        # that matters is not in the environment on this machine anyway --
        # endpoint_key() prefers the login keyring.
        # An application agent (E4a): its checks again at the very launch,
        # whatever asked for the process (a turn, or prepare() at the wake).
        self._app_ready()
        launched_as = None                  # the id this very process runs (G3)
        if self.app_scratch is not None:
            # G3: a throwaway's session id is Agent Voice's choice, a new one
            # for each launch (--session-id in _argv), recorded with its
            # settings folder before it starts, so the start-up sweep removes
            # that session's files after a crash, transcript or none; and
            # kept here, so letting go removes them after a success or a
            # refusal. Never --resume (session_id is not used).
            # G3 round 1: no record, no launch -- a session that could not
            # be recorded is one a crash would leave to nobody.
            sid = launched_as = self._assign_app_session()
            session_id = None
            from runtime import record_app_session
            why = (record_app_session(self.app_scratch, self.app_home, sid)
                   if self.app_home is not None else "its settings folder is not known")
            if why:
                raise AppRefused("session-unrecorded",
                                 f"Agent Voice did not start it: the session it would run "
                                 f"could not be recorded ({why}), and a crash would leave its "
                                 f"files behind.")
        argv = self._argv("", session_id)
        # What it is started with, to tell when a warm process no longer
        # matches what the next check reads (a model the person changed).
        self._app_started_with = self._app_signature()
        # Phase M17: its own environment variables on top of the daemon's,
        # checked like its flags; None when it has none, as before.
        env = self._popen_env()
        # HPC: an application agent's launch gets a token of its own, in its
        # CLI's environment only (the hook inherits it; no tool can change
        # it), naming its init mark in the daemon's memory (INIT_MARKS).
        # Until a turn's init is checked and passed, the hook denies every
        # tool of that process.
        # The socket's place goes beside it (served first, so it is known):
        # none when it cannot be served, and then the hook, asking nobody
        # who launched it, denies.
        token = None
        if self._is_app():
            import secrets
            from permission_hook import INIT_ENV, INIT_SOCK_ENV
            token = secrets.token_hex(16)
            env = {**(env if env is not None else os.environ), INIT_ENV: token}
            env.pop(INIT_SOCK_ENV, None)
            if INIT_MARKS.start() and INIT_MARKS.where:
                env[INIT_SOCK_ENV] = INIT_MARKS.where
        # Where its hook will ask, fixed for the life of the process
        # (_init_moved); None for a launch that is not asked at all.
        self._init_where = (env.get(INIT_SOCK_ENV, "") if token else None)
        proc = subprocess.Popen(argv, cwd=self.cwd, env=env,
                                stdin=subprocess.PIPE,
                                stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, text=True, bufsize=1,
                                start_new_session=True)
        # Drained in the background from here on: stderr is a 64KB pipe and
        # a process that lives for minutes has plenty of time to fill it,
        # block on its next write, and stop producing stdout -- which the
        # watchdog then reports as "stopped responding".
        self._errors = Drain(proc.stderr)
        self._proc, self._holds = proc, session_id
        if launched_as is not None:
            # G3: every process a throwaway starts is waited for before its
            # files go (cancel), and its init must name the session it was
            # launched to run (chosen above, before the spawn), fixed here
            # with its pump.
            self._scratch_procs.append(proc)
            # G3 round 2: and noted in its record (pid and start time), so a
            # start-up sweep after a crash, or after a cancel that found it
            # alive, leaves its files and the record while it still runs.
            # The session is recorded already (above); a note that cannot
            # be written leaves the record as it was.
            from runtime import process_start
            start = process_start(proc.pid)
            if start is not None:
                record_app_session(self.app_scratch, self.app_home, launched_as,
                                   process=(proc.pid, start))
        # Master plan M27: this process's own background work, and the one
        # thread that will read everything it writes.
        self._bg = Between()
        self._pump = self._new_pump(proc, self._bg, token, session=launched_as)
        self._launched(argv, proc)          # phase M16: Agents → Advanced
        return proc

    def _hand_unprompted(self, said: Unprompted) -> None:
        """Pass what the CLI said by itself to the daemon, on a thread of its
        own: the pump never waits on a listener."""
        listener = self.on_unprompted
        if listener is None:
            return
        threading.Thread(target=listener, args=(said,), name="claude-unprompted",
                         daemon=True).start()

    def background_running(self) -> bool:
        with self._lock:
            proc = self._proc
            return (proc is not None and proc.poll() is None and not self._busy
                    and self._bg.pending)

    def _forget(self) -> subprocess.Popen | None:
        """Let go of the running process and return it, to be stopped. Locked."""
        proc, self._proc, self._holds = self._proc, None, None
        pump = getattr(self, "_pump", None)
        if proc is not None and pump is not None and pump.proc is proc:
            # HPC: its init mark goes now, before it is stopped: a stop, a
            # reload, a refusal or a new process in its place.
            pump.release()
        if self._expiry is not None:
            self._expiry.cancel()
            self._expiry = None
        return proc

    def _arm_expiry(self) -> None:
        """Let go of an idle process after `keep_warm_s`. Locked."""
        if self._expiry is not None:
            self._expiry.cancel()
        proc = self._proc
        if proc is None or self.keep_warm_s <= 0:
            self._expiry = None
            return
        timer = threading.Timer(self.keep_warm_s, self._expire, args=(proc,))
        timer.daemon = True
        timer.start()
        self._expiry = timer

    def _expire(self, proc) -> None:
        with self._lock:
            if self._proc is not proc or self._busy:
                return
            if (self._bg.pending and proc.poll() is None
                    and time.time() - self._idle_since < BACKGROUND_KEEP_S):
                # Master plan M27: letting it go would kill the background
                # work it is still doing; asked again a while later.
                self._arm_expiry()
                return
            self._forget()
        stop_tree(proc, signal.SIGTERM)

    def prepare(self, session_id: str | None = None) -> None:
        """Start claude now, so the turn about to be spoken finds it running.

        Called when the wake word fires. The person then talks for a few
        seconds and Whisper takes another, which is far longer than the ~1s
        claude needs to start -- so by the time there is a prompt, there is a
        process waiting for it. Never raises: a process that cannot start
        here is started again by send(), which can say why out loud.
        """
        stale = None
        with self._lock:
            if self._busy:
                return
            if not self._ready_for(session_id):
                stale = self._forget()
                try:
                    self._spawn(session_id)
                except (OSError, LaunchRefused):
                    # Said by the turn's own send(), which reaches the same
                    # check. The process let go above is still stopped below:
                    # this returned past it before M17, and left it running.
                    pass
            self._arm_expiry()
        if stale is not None and stale.poll() is None:
            stop_tree(stale, signal.SIGTERM)

    def _take(self, session_id: str | None, *, fresh: bool = False, asked: int | None = None):
        """The process this turn will use, started if need be, marked busy.

        Returns (proc, its Drain, a process to stop) or raises OSError. Never
        yields while holding the lock -- a generator suspended inside it would
        leave every other thread that reaches cancel() waiting on the turn.

        `asked`: the stop count send() noted (HPB round 1, S2). Compared here,
        under the lock cancel() counts a stop under, so a stop that landed
        after the turn's last look starts nothing: None is returned, and no
        process is started or taken. A stop after this returns finds the
        process registered, and stops it.
        """
        with self._lock:
            if asked is not None and self._stopped_since(asked):
                return None
            if self._expiry is not None:
                self._expiry.cancel()
                self._expiry = None
            stale = None
            self.last_start = "warm"
            if fresh or not self._ready_for(session_id) or self._init_moved():
                stale = self._forget()
                self.last_start = "cold"
                try:
                    self._spawn(session_id)
                except BaseException:
                    # The one let go is not this turn's to keep, and nobody
                    # else holds it now (phase M17: a refused launch raises
                    # here as a failed start always could).
                    if stale is not None and stale.poll() is None:
                        stop_tree(stale, signal.SIGTERM)
                    raise
            self._busy = True
            return self._proc, self._errors, stale

    def _init_moved(self) -> bool:
        """HPC: whether the warm process's hook asks a socket place the
        daemon no longer serves. Its place is fixed in its environment at
        launch; when the socket was replaced since (an agent's shell can
        plant a folder there) and is served elsewhere now -- moved here if
        no launch has moved it yet -- every tool it tries would be denied
        for good. Then it is not kept: the turn starts a fresh process that
        resumes the conversation, handed the new place. Locked."""
        where = getattr(self, "_init_where", None)
        if where is None or self._proc is None:
            return False
        INIT_MARKS.start()
        return INIT_MARKS.where != where

    def _own(self, msg: dict) -> list[Chunk]:
        """The chunks of one line of our own turn."""
        if msg.get("type") == "system" and msg.get("subtype") == "init":
            # Which servers this process started (phase M10): names and
            # status only.
            from tooldetect import live_servers
            self.live_servers = live_servers(msg.get("mcp_servers"))
        return parse_line(msg)

    def _is_app(self) -> bool:
        """Whether this launch is an application agent's. A launch whose
        words cannot be read is judged as one: it is refused before any
        process anyway."""
        try:
            return self._app_words() is not None
        except LaunchRefused:
            return True

    def _new_pump(self, proc, bg: Between, token: str | None = None,
                  session: str | None = None) -> Pump:
        """The pump for `proc`; for an application agent, one that judges
        every init of a turn the CLI takes by itself and lets the process go
        on a refusal (E4a), and, for a process _spawn started with `token`,
        registers it in the init marks (HPC), unmarked."""
        if not self._is_app():
            return Pump(proc, bg, self._hand_unprompted)
        if token:
            INIT_MARKS.add(token, proc, Launch(
                self.named, self.caller, self.app_fingerprint, self.asker_launch))
        pump = Pump(proc, bg, self._hand_unprompted,
                    check=lambda msg: self._init_refusal(msg, session),
                    refused=self._refused_between, token=token)
        pump.still = lambda: self._app_still(proc)
        return pump

    def _app_still(self, proc) -> str:
        """Why `proc`, about to take a turn by itself, must go (Pump.still):
        it is not this adapter's process any more, the launch check refuses
        now, or what it was started with (model, effort, instructions,
        tools, skills and their files) is not what the check reads now. ""
        when it may go on."""
        if self._proc is not proc:
            return Refusal("not-current", "it is not the process Agent Voice started for it "
                           "any more")
        try:
            if self._app_ready():
                return Refusal("not-current", "what it was started with is not what was "
                               "approved now (its model, effort, instructions, tools or skills)")
        except LaunchRefused as e:
            return Refusal(refusal_code(e), str(e).removeprefix(
                "Agent Voice did not start it: ").rstrip("."))
        return ""

    def _audit_refused(self, why) -> None:
        """One audit line for a turn of this application agent stopped (G1
        item 26, T26): its id, who asked and the refusal's fixed code."""
        from runtime import _audit_app_refused
        caller = self.caller if isinstance(self.caller, str) else ""
        _audit_app_refused(self.named, caller, refusal_code(why))

    def _audit_launch_refused(self, e) -> None:
        """The one audit line for a launch or turn refused before it began,
        written where send() tells the person or caller (S1): only for an
        application agent (an AppRefused, or any refusal of a launch that is
        one); a voice agent's refused extra flag is not this log's."""
        if not isinstance(e, AppRefused):
            try:
                if self._app_words() is None:
                    return
            except LaunchRefused:
                pass
        self._audit_refused(Refusal(refusal_code(e, "launch-refused"), str(e)))

    def _refused_between(self, proc, why: str) -> None:
        """A turn the CLI took by itself was refused (Pump.gate): let go of
        that process, if it is still this adapter's."""
        self._audit_refused(why)
        with self._lock:
            gone = self._forget() if self._proc is proc else None
        if gone is not None and gone.poll() is None:
            stop_tree(gone, signal.SIGTERM)
        import sys as _sys
        print(f"agentvoice: {self.named}: Agent Voice stopped it: {why}.", file=_sys.stderr,
              flush=True)

    def _pump_for(self, proc) -> Pump:
        """The pump reading `proc` (master plan M27): the one made with it,
        or -- for a process this adapter did not spawn itself -- a new one."""
        with self._lock:
            pump = self._pump
            if pump is None or pump.proc is not proc:
                pump = self._new_pump(proc, Between())
                if self._proc is proc:
                    self._pump, self._bg = pump, pump.bg
            return pump

    def send(self, text: str, session_id: str | None = None) -> Iterator[Chunk]:
        """The turn's chunks. Not a generator itself: it notes how many stops
        there have been as it is called, before the body waits for its first
        next() (HPB item 2), so a stop in between is told from a refusal."""
        return self._send(text, session_id, getattr(self, "_stops", 0))

    def _stopped_since(self, asked: int) -> bool:
        """Whether cancel() ran since send() was called (HPB item 2)."""
        return getattr(self, "_stops", 0) != asked

    def _send(self, text: str, session_id: str | None, asked: int) -> Iterator[Chunk]:
        if self._stopped_since(asked):
            # Stopped before its body ran: nothing is started or checked, so
            # nothing was refused. A stop says nothing and leaves no audit
            # line (one refusal, one line; no refusal, no line). A cancel of
            # a throwaway deletes its folder, which the check below would
            # otherwise report as an instruction-file refusal.
            return
        try:
            # An application agent (E4a, G1 item 26 part 2): checked before
            # every turn, a warm process's included, not only at launch. A
            # warm one started under another model, effort, instructions or
            # tools than this check read is let go: the turn starts fresh,
            # resuming the conversation.
            if self._app_ready():
                with self._lock:
                    gone = self._forget()
                if gone is not None and gone.poll() is None:
                    stop_tree(gone, signal.SIGTERM)
        except LaunchRefused as e:
            # A warm process started under what no longer holds is let go:
            # the hook would deny its every tool anyway.
            with self._lock:
                gone = self._forget()
            if gone is not None and gone.poll() is None:
                stop_tree(gone, signal.SIGTERM)
            if self._stopped_since(asked):
                return                  # a stop during the check: no refusal of anyone's
            self._audit_launch_refused(e)
            yield Chunk(error=refused_error(e))
            return
        if self._stopped_since(asked):
            return                      # stopped during the check: start nothing
        try:
            took = self._take(session_id, asked=asked)
            if took is None:
                return                  # stopped since: nothing started (S2)
            proc, errors, stale = took
        except LaunchRefused as e:
            if self._stopped_since(asked):
                return
            # Phase M17: our own words, naming the flag and never its value.
            self._audit_launch_refused(e)
            yield Chunk(error=refused_error(e))
            return
        except OSError as e:
            yield Chunk(error=f"could not start claude: {e}")
            return
        if stale is not None and stale.poll() is None:
            stop_tree(stale, signal.SIGTERM)

        finished = False
        dog = None
        turn = None
        pump = self._pump_for(proc)
        try:
            if self._app_turn_spec is not None:
                from focused import desktop_theme
                # A warm process keeps its system prompt across turns.
                theme = desktop_theme(self._app_turn_spec)
                if theme:
                    text = f"{theme}\n\n{text}"
            # Registered before the write, so not one line of this turn is
            # read as between-turn talk (master plan M27).
            turn = pump.begin()
            if not _write_turn(proc, text):
                # Died between the check and the write -- the idle timer, or
                # the CLI itself. Once more from cold, then give up honestly.
                pump.end(turn)
                turn = None
                if self._stopped_since(asked):
                    return              # the write failed because of a stop (S2)
                try:
                    took = self._take(session_id, fresh=True, asked=asked)
                    if took is None:
                        return          # stopped since: no second process (S2)
                    proc, errors, _ = took
                except LaunchRefused as e:
                    if self._stopped_since(asked):
                        return
                    self._audit_launch_refused(e)
                    yield Chunk(error=refused_error(e))
                    return
                except OSError as e:
                    yield Chunk(error=f"could not start claude: {e}")
                    return
                pump = self._pump_for(proc)
                turn = pump.begin()
                if not _write_turn(proc, text):
                    yield Chunk(error="claude exited before it could be asked")
                    return

            dog = Watchdog(proc, self.idle_timeout_s, work_s=self.work_timeout_s,
                           unattended=self.unattended)
            #: For the daemon to poke while a tool call of this turn waits
            #: on it (a collaboration question, Phase 16).
            self.watchdog = dog
            bg = pump.bg
            # Master plan M27. Until this turn's own echo arrives, a turn the
            # CLI takes by itself may still come first: a background task
            # finished just before this was written, and the CLI answers
            # that before it answers us (recorded:
            # tests/fixtures/background/claude-race.json). While one is due
            # or under way its lines are held and read as its own, and its
            # `result` ends it, not this turn. The echo settles it: from
            # there on every line is ours, and anything held was ours too
            # (the CLI folded the finish into this turn).
            ours = False
            held: list[dict] = []
            # An application agent (E4a, G1 item 26 part 2, amendment 5b):
            # nothing of a turn is used, and no turn ends as done, until an
            # init that passed _init_refusal. A held init (a turn the CLI
            # takes by itself first) is judged as it arrives, like our own.
            gated = pump.check is not None
            # The stream does not end at the end of a turn any more -- the
            # process waits for the next one -- so the turn ends at its
            # `result`, and the pump keeps what comes after.
            while True:
                item = turn.get()
                if item is None:
                    break                     # the process ended
                dog.poke()
                raw, why, owed = item
                msg = _parse(raw)
                if msg is None:
                    continue
                kind = msg.get("type")
                if gated:
                    # Judged as the pump read it (Pump._in_turn), the hook's
                    # mark with it (HPC); a refusal already stopped the
                    # process, and its one audit line is this turn's to write.
                    if why and owed:
                        self._audit_refused(why)
                    if why:
                        with self._lock:
                            gone = self._forget() if self._proc is proc else None
                        if gone is not None and gone.poll() is None:
                            stop_tree(gone, signal.SIGTERM)
                        elif gone is None and proc.poll() is None:
                            stop_tree(proc, signal.SIGTERM)
                        yield Chunk(error=Refusal(refusal_code(why, "init-unreadable"),
                                                  f"Agent Voice stopped it: {why}."))
                        return
                bg.track(msg)
                if not ours and is_echo(msg):
                    ours = True
                    bg.turn_began()
                    for early in held:
                        yield from watched(dog, self._own(early))
                    held = []
                    continue
                if not ours and bg.foreign:
                    held.append(msg)
                    said = bg.feed(msg)
                    if kind == "result":
                        held = []
                        if said is not None:
                            self._hand_unprompted(said)
                    continue
                if kind != "result":
                    yield from watched(dog, self._own(msg))
                else:
                    # Marked finished before anything else is yielded: a
                    # consumer that stops reading at the error chunk still
                    # leaves a process that has completed its turn, and that
                    # one is safe to keep.
                    finished = True
                    with self._lock:
                        if self._proc is proc:
                            self._holds = msg.get("session_id") or self._holds
                    if msg.get("subtype") != "success" and msg.get("is_error"):
                        yield Chunk(error=str(msg.get("result") or "agent error"))
                    yield Chunk(done=True,
                                session_id=msg.get("session_id"),
                                cost_usd=msg.get("total_cost_usd"),
                                duration_ms=msg.get("duration_ms"))
                    return

            # The stream ended without a result: the process is gone.
            stopped_by_us = getattr(pump, "refused", "") if gated else ""
            if stopped_by_us:
                # XFIX fix round 1: Agent Voice let it go mid-turn (its
                # reading broke, or a refusal between lines): a refused
                # turn, never an ordinary end, so nothing it wrote is taken
                # as its answer.
                yield Chunk(error=Refusal(refusal_code(stopped_by_us, "reader-failed"),
                                          f"Agent Voice stopped it: {stopped_by_us}."))
                return
            code = proc.wait()
            if dog.fired:
                # Killed for going quiet. Indistinguishable from a cancel by
                # exit code alone, and silence is the one thing a voice
                # interface must never answer with.
                yield Chunk(error=hung_error("claude", dog))
                return
            if code not in _STOPPED:
                # A cancel closes the pipe under us; that is not a failure.
                err = errors.text() if errors is not None else ""
                yield Chunk(error=err or f"claude exited {code}")
            elif not self._stopped_since(asked):
                # HPB round 1, S1: killed by a signal nobody here sent (the
                # out-of-memory killer, a kill from outside). Not our stop,
                # so not a quiet end: what it wrote is not a whole answer,
                # and whoever reads the turn is told it did not finish.
                yield Chunk(error=f"claude was stopped before it finished (exit {code})")
        finally:
            if dog is not None:
                dog.stop()
            if turn is not None:
                # What came after the result is the pump's from here.
                pump.end(turn)
            with self._lock:
                self._busy = False
                self._idle_since = time.time()
                # A reload_settings() asked for while this turn ran (HPB round 1, S3):
                # the process goes now, so the next start reads the new
                # settings.
                due, self._refresh_due = getattr(self, "_refresh_due", False), False
                if self._proc is proc:
                    if finished and proc.poll() is None and not due:
                        self._arm_expiry()
                    else:
                        # Abandoned mid-turn -- the consumer stopped reading,
                        # or raised -- or already dead. Either way it is not a
                        # process anyone should write the next turn to: one
                        # still working would answer the old question first.
                        stale = self._forget()
                        if stale is not None and stale.poll() is None:
                            stop_tree(stale, signal.SIGTERM)

    def reload_settings(self) -> None:
        """Let the warm process go so that the next start reads new settings
        (a preamble, instructions, effort, tools or the session to keep):
        the daemon's reload, which is not a stop (HPB round 1, S3). It is
        not counted as one, so a turn asked just before it still runs, on
        the new settings, and a refusal it races is still said and audited;
        a throwaway's folder stays. A turn under way keeps its process to
        its end, and the process goes then: it is never cut mid-answer."""
        with self._lock:
            if self._busy:
                self._refresh_due = True
                return
            proc = self._forget()
        if proc is not None and proc.poll() is None:
            stop_tree(proc, signal.SIGTERM)

    def cancel(self) -> None:
        """Stop the turn in progress, and the process carrying it.

        A process that was interrupted mid-turn may still be working on the
        old question, so it is not kept: the next prepare() starts a fresh
        one with --resume, which is exactly what every turn used to cost.
        """
        with self._lock:
            # Counted first (HPB item 2): a turn asked before this stop whose
            # body has not run yet starts nothing and is not a refusal.
            self._stops = getattr(self, "_stops", 0) + 1
            proc = self._forget()
        if proc is not None and proc.poll() is None:
            stop_tree(proc, signal.SIGTERM)
        if self.app_scratch is not None:
            # A throwaway working folder goes with its process (E4a). G3: and
            # only once every process it started has ended (one let go
            # earlier, as a refused init's is, included), so none is still
            # writing its session's files as they are removed: SIGTERM, 5 s,
            # then SIGKILL and 5 s more. One that is still not gone keeps
            # the record, for the start-up sweep (G3 round 1).
            procs = list(self._scratch_procs)
            if proc is not None and all(p is not proc for p in procs):
                procs.append(proc)
            self._scratch_procs = []
            self._let_go_of_scratch(keep_record=not _ended(procs))
