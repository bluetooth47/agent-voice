"""The audit log: who changed what between agents, and when (merged plan,
section 3.7, Phase 14).

One JSON line per note write, and from Phase 15 per collaboration task
(from Phase 16 also each call an agent made, refused ones included):
the time, what kind of thing happened, who did it, where, the note's name
or the task's id, and sizes in bytes. **Never the text.** A note is
whatever an agent decided to write down, which may be a file's contents or
something somebody said; the journal-style structural record is what this
keeps, as the daemon's own log lines do (CLAUDE.md, "A check that reads
the code is not a check that the code ran").

That is held two ways, because one of them alone was shown in this project
to miss a leak:

- **by shape**: `record()` takes only named fields, each of a fixed kind --
  an id or a note name matching its pattern, or a whole number. There is
  no field a sentence fits in. A value that does not match is written as
  "?" rather than as itself, so a caller passing the wrong thing cannot
  put it on disk by mistake;
- **by an AST walk** in the tests, over every call to `audit.record` in
  the daemon, that no argument reads a name that holds content.

Written whether or not chats are saved, like the structural log lines:
it is the record of what agents did to each other's notes, and it holds
nothing a chat would. `DATA_DIR/audit.log`, 0600, rotated to
`audit.log.1` at 1 MB (one old file kept).
"""
from __future__ import annotations

import errno
import fcntl
import json
import os
import re
import stat
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import paths  # noqa: E402

ROTATE_AT = 1024 * 1024

#: What a line may say happened.
KINDS = frozenset({
    "note_write", "note_append", "note_restore", "note_lock", "note_unlock",
    "note_refused",
    # One per collaboration task, when it ends (Phase 15).
    "task_pass", "task_delegate", "task_ask", "task_message",
    # A skill found outside Agent Voice copied into an agent's folder or the
    # communal one, by the person (phase M11): the skill's name and size.
    "skill_import",
    # A skill moved or copied between agents and Communal, or a move, copy or
    # import undone, by the person (phase M12): ids, the name and its size.
    "skill_move", "skill_copy", "skill_undo",
    # A note moved or copied between agents and Communal (with its history
    # and its record entry), several combined into one topic, or a move or
    # copy undone, by the person (phase M13): ids, the name and sizes.
    "note_move", "note_copy", "note_combine", "note_undo",
    # Who reads a note changed, by the person: the homes, the name, its size.
    "note_readers",
    # Rules, defaults and skills imported into Communal from a folder, or
    # an import undone, by the person (phase M15): the operation's id and
    # its size; each skill also gets a skill_import line.
    "communal_import", "communal_import_undo",
    # A permission decision the hook made (phase M16): the agent, the tool's
    # name, allow or deny, how it was reached and the level. No argument,
    # no path: the tool's name is all of the call that is kept.
    "permission",
    # An agent searched or read saved chats with its chat tools (phase M20):
    # who, under which scope, how many hits or exchanges came back and how
    # many bytes, and for a read the chat's id. Never what was searched for.
    "chat_search", "chat_read",
    # The person confirmed what waited for them (hold.py): how many grants, in
    # `hits`. Never what they were: that is in the record.
    "confirm",
    # A Talk on an agent's chip in the popup (ET): "you" once the popup
    # check passed ("?" when it did not), the agent, and the refusal's code.
    "talk",
    # An application agent on Claude Code stopped by Agent Voice (G1 item
    # 26, T26): at a turn's `init` (the CLI's version, a list it reported,
    # an instruction file near its folder, no init at all), between turns,
    # or at the launch because the person has not accepted what Claude Code
    # also reads. The agent, who asked for it, and one of APP_REFUSALS --
    # never the reported names or a path.
    "app_refused",
})
#: Why an application agent was stopped (kind app_refused): fixed codes,
#: each one place in adapters/claude_code.py, runtime.py or wake_listen.py.
APP_REFUSALS = frozenset({
    "cli-unrecorded",       # no Claude Code version recorded for the guard
    "cli-changed",          # the init reports another version
    "init-unreadable",      # the init is not a message, a list is missing, or a
                            # line could not be checked without an error
    "init-style",           # an output style nobody approved
    "init-server",          # a tool server nobody approved
    "init-plugin",          # a plugin nobody approved
    "init-agent",           # an agent nobody approved
    "init-skill",           # its skills not shown to be exactly the approved
                            # ones: its skills could not be given as named, one
                            # nobody approved loaded, one it names did not load,
                            # or one was listed twice
    "init-tool",            # a built-in or server tool nobody approved
    "init-command",         # a slash command beyond the recorded and its skills
    "init-directory",       # a folder to read beyond its working folder
    "init-socket",          # its cross-session messaging socket is open
    "init-session",         # a throwaway's init names another session than the
                            # one Agent Voice gave it (G3, --session-id)
    "session-unrecorded",   # a throwaway's session could not be written to its
                            # signed record before the launch (G3 round 1)
    "instruction-file",     # an instruction file appeared near its folder
    "no-init",              # it began a turn without an init
    "before-init",          # the hook: a tool denied, the daemon not (yet)
                            # saying this turn's init was checked and passed
    "init-unasked",         # the hook: a tool denied, the daemon that launched
                            # it not asked (no token, no socket, a listener
                            # that is not its launcher, no answer)
    "not-current",          # the approval, caller or program does not hold now
    "focused",              # the launch: another agent asked a focused agent
                            # (told its rules, not held to them: person only)
    "choices",              # the launch: what the person chose for it is
                            # missing, unreadable, old or no longer fits
    "rule-not-held",        # the launch: its program does not hold it to a
                            # rule of its settings
    "not-accepted",         # the launch: what Claude Code also reads not accepted
    "no-words",             # the launch lacks its id, caller or fingerprint
    "skills-unwritable",    # its skills folder could not be written
    "reader-failed",        # its lines could no longer be read and checked
    "launch-refused",       # an extra flag of the person's refused for it
    "no-terminal",          # its chat asked to move to a terminal (wake_listen
                            # hand_off), where it would run without its guard
    "old-kernel",           # the launch: a kernel before Linux 6.5 (no
                            # SO_PEERPIDFD), where its every tool is refused
})
#: An agent's chat search scope (phase M20; runtime.CHAT_SEARCH_CHOICES).
SCOPES = frozenset({"off", "own", "all"})
#: A saved chat's id (chats.valid_id): random, so it says nothing.
_CHAT = re.compile(r"[0-9a-f]{16}")
#: A permission line's fields, each from a fixed list (phase M16).
DECISIONS = frozenset({"allow", "deny"})
#: How a decision was reached: the person was asked (and answered, or did
#: not), it was refused without asking, the level or an "allow all in this
#: chat" allowed it, or the hook itself failed (a denial).
HOWS = frozenset({"asked", "unanswered", "refused", "level", "chat", "failed"})
LEVELS = frozenset({"ask", "edits", "trusted"})
#: A tool's name as Claude Code sends it ("Bash", "mcp__server__tool").
_TOOL = re.compile(r"[A-Za-z0-9_.:-]{1,128}")
#: How a task ended: collab.DONE, kept here so this file imports nothing.
STATES = frozenset({"completed", "cancelled", "failed", "refused"})
#: An agent's external id ("main", "sora", "otto-ajc"), "you", or
#: "communal" for the shared folder.
_ID = re.compile(r"[a-z0-9][a-z0-9-]{0,47}")
#: A note's name (notes.NAME) or, from Phase 16, a task id.
_NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,63}")
#: Why a write was refused, from a fixed vocabulary: never the agent's own
#: words, which could carry anything.
REASONS = frozenset({"", "denied", "locked", "stale", "unreadable-record",
                     "too-long", "too-many", "bad-name", "not-configured",
                     # an agent that is not a reader of the note it named
                     "not-reader",
                     # Why a collaboration call an agent made was refused
                     # (Phase 16): collab's codes, never its sentences.
                     "off", "unknown", "self", "disabled", "unreachable", "no-work",
                     "cycle", "depth", "open-tasks", "queue-full", "inbox-full", "rate",
                     "timeout", "declined", "unheard", "stopped", "busy", "failed", "changed",
                     # phase M8 (crew_links.CODES)
                     "no-link", "quarantined", "crew-unreadable",
                     # phase M20 (chat_search): the settings could not be
                     # read; no chat by that id the caller may see; chats
                     # are not being saved; inside work another agent asked
                     # for; the caller's turn ended before the answer.
                     "unreadable", "not-found", "not-saved", "for-agent",
                     # ET (click to talk): why a Talk was refused -- not from
                     # the popup, the microphone muted or lent, the agent gone
                     # (cards.Desk.talk, Daemon.talk_refusal).
                     "not-panel", "muted", "lent", "gone",
                     # ET fix round 1: a target that is not an agent id, an
                     # application agent not approved as it is now.
                     "bad-id", "not-approved",
                     # a private or hidden place, where the agent was only
                     # told there is nothing (permission_hook._looked_denial)
                     "private-place"}) | APP_REFUSALS


#: The most a refusal's line waits for the lock when its caller asked to
#: wait for ever (HPB item 8): bounded, so a lock nobody lets go of never
#: holds a refusal up. A caller that gave its own bound keeps it (round 1,
#: N2): the hook's runs inside Claude Code's hook timeout, a Talk's before
#: the popup's reply. Either way a refusal's line that still cannot be
#: written is said on stderr (the daemon's journal, or the hook's own
#: stderr), never dropped silently, and the refusal stands: the log is
#: written after it.
REFUSAL_WAIT_MAX_S = 10.0


def is_refusal(kind: str, reason: str = "", state: str = "", decision: str = "") -> bool:
    """Whether a line records a refusal: an application agent stopped, a
    note write refused, a permission denied, a task refused, a Talk refused."""
    return (kind in ("app_refused", "note_refused") or decision == "deny"
            or state == "refused" or (kind == "talk" and bool(reason)))


def _refusal_wait(wait_s: float | None) -> float:
    """How long a refusal's line waits for the lock: the caller's own bound,
    or REFUSAL_WAIT_MAX_S for a wait for ever, never longer."""
    if wait_s is None:
        return REFUSAL_WAIT_MAX_S
    return min(REFUSAL_WAIT_MAX_S, max(0.0, wait_s))


def _say_unwritten(line: dict, why: str) -> None:
    """A refusal's line that could not be written, said on stderr (HPB
    item 8): its kind, who and its code, each already held to its fixed
    shape, and why in Agent Voice's own words. Never raises."""
    try:
        what = " ".join(str(line.get(k)) for k in ("kind", "from", "reason", "state",
                                                    "decision") if line.get(k))
        print(f"agentvoice: audit: a refusal's line could not be written ({what}): {why}; "
              f"the refusal stands", file=sys.stderr, flush=True)
    except Exception:  # noqa: BLE001 -- saying it must not fail the refusal either
        pass


def log_path() -> Path:
    return paths.DATA_DIR / "audit.log"


def _id(value) -> str:
    return value if isinstance(value, str) and _ID.fullmatch(value) else "?"


def _caller(value) -> str:
    """An id, or two for an application agent that asked for someone
    (`notes-helper+theo`; `+you` when that is the person)."""
    asker, plus, origin = value.partition("+") if isinstance(value, str) else ("?", "", "")
    return _id(asker) + (f"+{_id(origin)}" if plus else "")


def _name(value) -> str:
    if value in (None, ""):
        return ""
    return value if isinstance(value, str) and _NAME.fullmatch(value) else "?"


def _size(value) -> int | None:
    if value is None or isinstance(value, bool) or not isinstance(value, int):
        return None
    return max(0, value)


def record(kind: str, *, frm: str, to: str, note: str = "", task: str = "",
           before: int | None = None, after: int | None = None,
           reason: str = "", state: str = "", tool: str = "", decision: str = "",
           how: str = "", level: str = "", wait_s: float | None = None,
           scope: str = "", hits: int | None = None, chat: str = "",
           caller: str = "") -> bool:
    """Append one line. Returns False when it could not be written; never
    raises, because a log that fails must not fail the write it records
    (the write has already happened by the time this runs).

    `caller`: on a permission line for an application agent (E2b), who
    asked for the process the decision was made in -- an agent id, or
    "you" for the person (the hook maps the caller word `=person` to it).
    Held to an id like `frm` and `to`, or to two ids joined by `+`.

    `wait_s`: give up on the lock after this long rather than wait for it
    (the permission hook, phase M16, whose whole run is inside Claude Code's
    hook timeout). None waits, as every other caller always has, except for
    a refusal's line (is_refusal), which waits at most REFUSAL_WAIT_MAX_S;
    a refusal's line that cannot be written is said on stderr, never
    dropped silently (HPB item 8)."""
    line = {"at": round(time.time(), 3),
            "kind": kind if kind in KINDS else "?",
            "from": _id(frm), "to": _id(to)}
    if caller:
        line["caller"] = _caller(caller)
    if tool:
        line["tool"] = tool if isinstance(tool, str) and _TOOL.fullmatch(tool) else "?"
    if decision:
        line["decision"] = decision if decision in DECISIONS else "?"
    if how:
        line["how"] = how if how in HOWS else "?"
    if level:
        line["level"] = level if level in LEVELS else "?"
    if scope:
        line["scope"] = scope if scope in SCOPES else "?"
    if chat:
        line["chat"] = chat if isinstance(chat, str) and _CHAT.fullmatch(chat) else "?"
    n = _size(hits)
    if n is not None:
        line["hits"] = n
    if note:
        line["note"] = _name(note)
    if task:
        line["task"] = _name(task)
    b, a = _size(before), _size(after)
    if b is not None:
        line["bytes_before"] = b
    if a is not None:
        line["bytes_after"] = a
    if reason:
        line["reason"] = reason if reason in REASONS else "?"
    if state:
        line["state"] = state if state in STATES else "?"
    data = (json.dumps(line, separators=(",", ":")) + "\n").encode()
    refusal = is_refusal(kind, reason, state, decision)
    if refusal:
        wait_s = _refusal_wait(wait_s)
    why = _append(data, wait_s)
    if why and refusal:
        _say_unwritten(line, why)
    return not why


def _append(data: bytes, wait_s: float | None) -> str:
    """Append one encoded line under the lock: "" when written, else why
    not, in Agent Voice's own words. Never raises."""
    try:
        paths.private_dir(paths.DATA_DIR)
        path = log_path()
        # One writer at a time from the size check to the append: two that
        # both saw the log full would otherwise both rotate, and the second
        # would replace the archive with the first one's fresh log.
        lock = os.open(paths.DATA_DIR / ".audit.lock", os.O_WRONLY | os.O_CREAT
                       | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK, 0o600)
        try:
            if not stat.S_ISREG(os.fstat(lock).st_mode):
                return "its lock is not a regular file"   # a FIFO must not stall a save
            if not _lock(lock, wait_s):
                return f"its lock stayed busy for {wait_s:g} seconds"
            _rotate(path)
            # O_NONBLOCK: a FIFO left at this path must not hang a note
            # write forever; it is then refused as not a regular file.
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW
                         | os.O_CLOEXEC | os.O_NONBLOCK, 0o600)
            try:
                if not stat.S_ISREG(os.fstat(fd).st_mode):
                    return "the log is not a regular file"
                os.write(fd, data)
            finally:
                os.close(fd)
        finally:
            os.close(lock)
        return ""
    except OSError as e:
        return f"it could not be written ({errno.errorcode.get(e.errno, 'OSError')})"
    except Exception as e:  # noqa: BLE001 -- never raises, as before
        return f"it could not be written ({type(e).__name__})"


def _lock(fd: int, wait_s: float | None) -> bool:
    """Take the lock: blocking when `wait_s` is None, else trying until it
    has gone. False when it was not had in time."""
    if wait_s is None:
        fcntl.flock(fd, fcntl.LOCK_EX)
        return True
    deadline = time.monotonic() + max(0.0, wait_s)
    while True:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except BlockingIOError:
            if time.monotonic() >= deadline:
                return False
            time.sleep(0.01)


def _rotate(path: Path) -> None:
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        return
    if st.st_size < ROTATE_AT:
        return
    try:
        os.replace(path, path.with_name(path.name + ".1"))
    except OSError:
        pass


def read(limit: int = 200) -> list[dict]:
    """The newest `limit` lines, oldest first, for the CLI."""
    out = []
    for p in (log_path().with_name("audit.log.1"), log_path()):
        try:
            with open(p, encoding="utf-8", errors="replace") as f:
                for raw in f:
                    try:
                        out.append(json.loads(raw))
                    except ValueError:
                        continue
        except OSError:
            continue
    return out[-limit:]
