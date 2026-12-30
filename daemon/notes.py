"""Notes: what agents write down for themselves and for each other (merged
plan, Phase 14).

Each agent has a notes folder of its own, every agent shares the communal
one, and a note only some agents read has a folder beside it:

    ~/.local/share/agentvoice/
      agents/<id>/notes/<name>.md, .meta.json, .history/<name>/<ns>-<who>.md
      communal/notes/         (the same shape) every agent's
      communal/shared-notes/  (the same, plus each note's list of readers)

**Who reads a note** is where it is kept: an agent's folder, that agent;
`communal/notes`, every agent, new ones too; `communal/shared-notes`, exactly
the ids on the note's own list (`readers` in its record entry). A folder of
its own, because losing or breaking that record must close the notes in it:
no entry, no record, a record that cannot be read, or one name in both
communal folders all mean nobody but the person. From outside this module the
two are one *home*, `communal`, with one set of names; SHARED is the inner
name of the second, which no agent's id can be.

`_may` is the one place that is decided, under the lock, from the record read
then. Everything here that hands back a note, its name, its rev, its lock or
its history takes `reader`, an agent's folder id or PERSON, with no default:
forgetting it is a TypeError, never the person. An agent that is not a reader
is answered as if the note were not there. Only the person changes readers
(`set_readers`), and `forget_agent` takes an id that goes, or is about to be
used again, off every list. This holds through these tools; an agent that
runs commands can still open the files, and the pages say so.

The agents reach them through `crew_mcp.py`'s four tools; the settings
pages through `agentvoice agents notes …`, and, to move, copy or combine
them, `agentvoice notes …` (notemoves.py, phase M13). Nothing else writes
here. **A note is a topic**: one file per subject, appended to rather than
started again, which is what the tools' descriptions steer agents toward
and what the Notes tab's cards show (`topic_label`, `first_line`).

**Every write**, under the one lock agentfs uses for every folder: check
the record can be read → check the writer is allowed and the note is not
locked → check `base` → the previous version into `.history/` (twenty
kept) → `.meta.json` updated (rev, author, time, hash, tainted, and readers
in the shared folder) → the new text into place by rename → one `audit.log`
line, which never holds the text. The record first, so a crash between the
two never leaves new text under an old note's readers or without its taint. `append` needs no `base`: it is how two agents add to one note
without either having to read it first.

**Who may write.** Deny (`notesWrite`, read fresh by the caller on every
call) and a per-note lock (set by the person, in `.meta.json`) are checked
here, inside the lock, before anything else about the write, and they beat
every permission level -- *through these tools*. An agent with a shell and
no hook (Trusted) can still change the files themselves; the merged plan (planning notes, now only in the git history)
section 3.5 says so, and the Notes tab says it too. The person's own edits
from Settings are not subject to either: a lock is theirs.

**A record that cannot be read locks everything.** A `.meta.json` that is
corrupt, is a link, or is not the shape this writes reads as every note
locked (fail closed), and nothing rewrites it: replacing it would be the
one way to unlock every note at once. A *missing* record is a fresh start,
and in the shared folder one that nobody but the person is on.

**A hand edit is the person's.** A note whose bytes no longer match the
hash in its record was changed outside these tools: the next read moves its
rev on and shows it as last written by "you", so a write based on the old
rev is refused. Its taint mark is kept: a change made outside cannot be
told apart from an agent's shell write, so it does not wash a note clean.
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import stat
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import agentfs  # noqa: E402
import audit  # noqa: E402
import paths  # noqa: E402
from agentfs import AgentFsError  # noqa: E402

NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,47}")
NOTE_MAX = 20_000
FOLDER_MAX = 200
HISTORY_KEEP = 20
SUFFIX = ".md"
META = ".meta.json"
#: Who wrote a note: an agent's external id, or "you" for the person.
YOU = "you"


class _Person:
    """The person, as a `reader` or an `actor`. An object and not a string,
    so no agent's id can be it."""
    __slots__ = ()

    def __repr__(self) -> str:
        return "PERSON"


PERSON = _Person()
#: The inner name of the folder of notes with a list of readers. Not an id
#: (none can hold "@"), so no agent's id becomes reserved.
SHARED = "@shared"
SHARED_DIR = "shared-notes"
#: Who reads a note in `communal/notes`, as results give it (a list otherwise).
EVERY = "all"
READERS_MAX = 32
#: A saved version: `<ns>-<who>[.t].md`, `.t` when the text it holds was
#: tainted, so restoring it brings the mark back. Two in one nanosecond take
#: the next one, never a suffix: "sora-2" is an id, not sora's second.
_VERSION = re.compile(r"(\d{19})-([a-z0-9][a-z0-9-]{0,47})(\.t)?\.md")
#: Tombstones (hand-deleted notes, unlocked) kept so a rev never restarts;
#: past this many the oldest go, so the record stays well under its cap.
#: A thousand tombstones is about 120 KB of record, under its 256 KB read cap;
#: a rev can be reused only for a note deleted a thousand deletions ago.
TOMBSTONES_KEEP = 1000
_HASH = re.compile(r"[0-9a-f]{16}")
_META_VERSION = 1


class NotesError(AgentFsError):
    """A refusal in words an agent can say aloud. `reason` is the audit
    log's word for it, from audit.REASONS; `code` is the CLI's, and `extra`
    goes beside it in the CLI's JSON (never for an agent)."""

    def __init__(self, message: str, reason: str = "", code: str = "failed", **extra):
        super().__init__(message)
        self.reason = reason
        self.code = code
        self.extra = extra


def error_out(e: Exception) -> dict:
    """A refusal as the CLI's JSON gives it."""
    return {"error": {"code": getattr(e, "code", "failed"), "message": str(e),
                      **getattr(e, "extra", {})}}


def exit_code(e: Exception) -> int:
    return {"changed": 3, "needs-confirm": 4}.get(getattr(e, "code", ""), 1)


class Stale(NotesError):
    """The note changed after the caller read it. Carries the current rev."""

    def __init__(self, current: int):
        super().__init__(f"this note has changed since it was read; it is now at rev "
                         f"{current}. Read it again, then write.", "stale", "changed")
        self.current = current


# --- where --------------------------------------------------------------------

def valid_name(name) -> bool:
    return isinstance(name, str) and bool(NAME.fullmatch(name))


def _check_name(name) -> str:
    if not valid_name(name):
        raise NotesError("a note's name is 1 to 48 characters of a-z, 0-9 and -, "
                         "starting with a letter or digit", "bad-name", "bad-name")
    return name


def home_of(target: str) -> str:
    """The home a folder belongs to: both communal folders are `communal`."""
    return agentfs.COMMUNAL if target == SHARED else target


def _check_home(home) -> str:
    if home != agentfs.COMMUNAL and not agentfs._valid_agent(home):
        raise NotesError(f"not an agent id or communal: {home!r}", code="bad-name")
    return home


def _is_shared(d: Path) -> bool:
    return d.name == SHARED_DIR


def valid_reader(who) -> bool:
    """An id that may be on a note's list: an agent's folder id. Not `you`,
    which is the person's name, nor `communal`."""
    return agentfs._valid_agent(who) and who != YOU


def valid_readers(ids) -> bool:
    return (isinstance(ids, list) and len(ids) <= READERS_MAX
            and all(valid_reader(i) for i in ids) and ids == sorted(set(ids)))


def notes_dir(target: str, create: bool = False, make_folder: bool = True) -> Path:
    """`target`'s notes folder, every directory on the way checked for
    links (agentfs refuses all of them), and made 0700 when `create`.

    `make_folder` False makes `notes/` only inside an agent folder that is
    already there: an agent's write must not bring back a folder that was
    just moved to the trash, which would leave Undo nowhere to put it. A
    folder made here for an agent clears its id from every list first."""
    if target == SHARED:
        chain = [paths.COMMUNAL_DIR, paths.COMMUNAL_DIR / SHARED_DIR]
        for d in chain:
            agentfs._no_link(d)
            if create:
                paths.private_dir(d)
                agentfs._no_link(d)
        return chain[-1]
    base = agentfs._base(target)
    chain = ([] if target == agentfs.COMMUNAL else [paths.AGENTS_DIR]) + [base, base / "notes"]
    if create and not make_folder and target != agentfs.COMMUNAL and not base.is_dir():
        raise NotesError("this agent has no folder now (it may have just been removed), so "
                         "it has nowhere to keep notes", "not-configured")
    if create:
        agentfs._new_folder(target)
    for d in chain:
        agentfs._no_link(d)
        if create:
            paths.private_dir(d)
            agentfs._no_link(d)
    return base / "notes"


def _note_path(d: Path, name: str) -> Path:
    p = d / (name + SUFFIX)
    agentfs._no_link(p)
    return p


def _hash(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()[:16]


# --- the record ---------------------------------------------------------------

_ENTRY = {"rev", "author", "at", "hash", "tainted", "locked"}
#: In `writers`: agents beyond those named may have written some of it.
UNSURE = "?"
WRITERS_MAX = 64


def _valid_writers(who) -> bool:
    """The agents that wrote any part of a combined note, which nothing else
    says: its author is the person, its parts' versions stay with them."""
    return (isinstance(who, list) and len(who) <= WRITERS_MAX + 1
            and all(isinstance(i, str) and (i == UNSURE or NAME.fullmatch(i)) for i in who)
            and len(set(who)) == len(who))


#: A stamp no larger than this, so `name@made` fits what a settings page may hold.
MADE_MAX = 10 ** 16


def _made(meta: dict) -> int:
    """The stamp of a note made now: microseconds, and never one this record
    holds. `name@made` is one note, not one name: deleted and made again it is
    another, so a tick for the first (the rule notes.write) is not one for it."""
    return max([time.time_ns() // 1000] + [e.get("made", 0) + 1 for e in meta.values()])


def note_id(name: str, e: dict | None) -> str:
    """`name@made`; 0 for a note from before there were stamps."""
    return f"{name}@{(e or {}).get('made', 0)}"


def _valid_entry(e, shared: bool = False) -> bool:
    def whole(v):
        return isinstance(v, int) and not isinstance(v, bool) and v >= 0
    at = e.get("at") if isinstance(e, dict) else None
    return (isinstance(e, dict)
            and set(e) - {"writers", "made"} == (_ENTRY | {"readers", "readers_at"} if shared else _ENTRY)
            and _valid_writers(e.get("writers", []))
            and whole(e.get("made", 0)) and e.get("made", 0) < MADE_MAX
            and whole(e["rev"])
            and isinstance(e["author"], str) and bool(NAME.fullmatch(e["author"]))
            and isinstance(at, (int, float)) and not isinstance(at, bool)
            and at == at and 0 <= at < 1e11
            and isinstance(e["hash"], str) and (e["hash"] == "" or bool(_HASH.fullmatch(e["hash"])))
            and isinstance(e["tainted"], bool) and isinstance(e["locked"], bool)
            and (not shared or (valid_readers(e["readers"]) and whole(e["readers_at"]))))


def _stamp(meta: dict) -> int:
    """A `readers_at` for this record: now, and never one it already holds."""
    return max([time.time_ns()] + [e["readers_at"] + 1 for e in meta.values()])


def _no_duplicates(pairs):
    keys = [k for k, _ in pairs]
    if len(keys) != len(set(keys)):
        # `{"locked": true, "locked": false}` parses as unlocked: a record
        # that says two things is not trusted (Phase 14 review).
        raise ValueError("duplicate key")
    return dict(pairs)


def _load_meta(d: Path) -> dict | None:
    """The record, or None when it cannot be trusted (fail closed: every
    note reads as locked). Missing is an empty record, not an unreadable one.
    Trusted only exactly as this module writes it: version 1, no duplicate
    keys, every entry every field of the right shape. In the shared folder
    None also means nobody but the person reads any note there."""
    path = d / META
    try:
        data, more = agentfs._read_bytes(path)
    except (FileNotFoundError, NotADirectoryError):
        return {}
    except (OSError, AgentFsError):
        return None
    if more:
        return None
    try:
        raw = json.loads(data.decode("utf-8"), object_pairs_hook=_no_duplicates)
    except (UnicodeDecodeError, ValueError, RecursionError):
        return None
    if (not isinstance(raw, dict) or set(raw) != {"version", "notes"}
            or raw.get("version") != _META_VERSION or isinstance(raw.get("version"), bool)
            or not isinstance(raw.get("notes"), dict)):
        return None
    out = {}
    for name, e in raw["notes"].items():
        if not valid_name(name) or not _valid_entry(e, _is_shared(d)):
            return None
        out[name] = dict(e)
    return out


def _save_meta(d: Path, meta: dict) -> None:
    """Into place, never larger than _load_meta reads back: tombstones go
    first, the oldest first, and past those it is refused, unwritten."""
    tombs = sorted((e["at"], n) for n, e in meta.items() if e["hash"] == "" and not e["locked"])
    names = [n for _, n in tombs]
    for n in names[:max(0, len(names) - TOMBSTONES_KEEP)]:
        del meta[n]
    names = [n for n in names if n in meta]
    while True:
        data = json.dumps({"version": _META_VERSION, "notes": meta}, indent=1,
                          sort_keys=True).encode()
        if len(data) <= agentfs.READ_CAP:
            break
        if not names:
            raise NotesError("the notes record would be too large to read back; clear some "
                             "notes out first", "too-many", "too-many")
        for n in names[:50]:
            del meta[n]
        names = names[50:]
    agentfs._no_link(d / META)
    agentfs._atomic_write(d / META, data)


def _note_names(d: Path) -> list[str]:
    try:
        entries = list(os.scandir(d))
    except (FileNotFoundError, NotADirectoryError):
        return []
    except OSError as e:
        raise NotesError(f"the notes folder cannot be read ({e.strerror})") from None
    out = []
    for e in entries:
        if not e.name.endswith(SUFFIX) or not e.is_file(follow_symlinks=False):
            continue
        name = e.name[:-len(SUFFIX)]
        if valid_name(name):
            out.append(name)
    return sorted(out)


def _there(d: Path) -> set[str]:
    """Every name something in the folder has, a link or a pipe too, from its
    listing: asking after one path says "not there" when it may not look."""
    try:
        return {n[:-len(SUFFIX)] for n in os.listdir(d) if n.endswith(SUFFIX)}
    except (FileNotFoundError, NotADirectoryError):
        return set()
    except OSError as e:
        raise NotesError(f"the notes folder cannot be read ({e.strerror})") from None


def _read_note_bytes(path: Path) -> bytes | None:
    """The note's bytes, None when it is missing. A note too large to be
    one, a link or something that is not a file is an error, not a crash."""
    try:
        data, more = agentfs._read_bytes(path)
    except (FileNotFoundError, NotADirectoryError):
        return None
    except OSError as e:
        if e.errno == 40:
            raise NotesError(f"{path.name} is a symlink, which is refused here") from None
        raise NotesError(f"{path.name} could not be opened ({e.strerror})") from None
    if more:
        raise NotesError(f"{path.name} is far larger than a note can be")
    return data


def _decode(data: bytes) -> str:
    if b"\x00" in data:
        raise NotesError("it holds binary data")
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        raise NotesError("it is not UTF-8 text") from None


def _mtime(path: Path) -> float:
    """When a file was changed, as the record keeps it: never before 1970
    and never far in the future, which the record would then refuse."""
    try:
        t = os.lstat(path).st_mtime
    except OSError:
        t = time.time()
    return t if 0 <= t < 1e11 else time.time()


def _seen(meta: dict, name: str, data: bytes | None, path: Path, floor: int = 0) -> bool:
    """Record what is on disk for one note now: a note made or changed by
    hand is the person's, at a new rev; one deleted by hand leaves a
    tombstone (its rev, and its lock), so a note made again under that name
    goes on from that rev and a write based on the deleted one's rev is
    refused (Phase 14 review). True when the record changed.

    In the shared folder a file that appears with no entry, or over a
    tombstone, is nobody's until the person says, and counts as possibly web
    text; a live note edited by hand keeps its readers, as it keeps its lock.
    `floor`: the rev the other communal folder has for the name."""
    e = meta.get(name)
    shared = _is_shared(path.parent)
    if data is None:
        if e is not None and e["hash"] != "":
            e.update(hash="", rev=e["rev"] + 1, author=YOU, at=time.time())
            return True
        return False
    h = _hash(data)
    if e is None:
        meta[name] = {"rev": floor + 1, "author": YOU, "at": _mtime(path), "hash": h,
                      "tainted": shared, "locked": False, "made": _made(meta)}
        if shared:
            stamp = _stamp({n: x for n, x in meta.items() if n != name})
            meta[name].update(readers=[], readers_at=stamp)
        return True
    if e["hash"] != h:
        rev = e["rev"]
        if e["hash"] == "":
            rev = max(rev, floor)
            e["made"] = _made(meta)         # made again: another note
            if shared:
                e.update(readers=[], readers_at=_stamp(meta), tainted=True)
        elif any(x["hash"] == h for n, x in meta.items() if n != name):
            e["made"] = _made(meta)         # another note, put in its place by hand
        e.update(rev=rev + 1, author=YOU, at=_mtime(path), hash=h)
        return True
    return False


def _settle_transfers() -> None:
    """With the lock held: finish or roll back a move, copy or combine that
    did not end (phase M13), before any note is read. Half a move is a note
    file with no record entry, which the scan below would take for a note
    made by hand -- its taint and its lock gone -- so nothing is read until
    the journal has been settled. One that cannot be settled stays open, and
    no agent reaches a name it names (transfer.blocked). Skipped inside a transfer, which is
    settling or making the record itself."""
    import transfer
    if transfer.busy() or not transfer.pending():
        return
    transfer._recover_locked()


def _current(target: str, create: bool = False,
             make_folder: bool = True) -> tuple[Path, dict | None, dict]:
    """With the lock held: the folder, its record brought up to date (and
    saved when it moved and can be trusted), and each note's bytes as they
    were read for that, so what is returned and what was hashed are the
    same bytes. A note that cannot be read maps to its NotesError."""
    _settle_transfers()
    d = notes_dir(target, create=create, make_folder=make_folder)
    names = _note_names(d)
    meta = _load_meta(d)
    other = _load_meta(notes_dir(_other(target))) or {} if target in _PAIR else {}
    got: dict = {}
    for name in names:
        try:
            got[name] = _read_note_bytes(_note_path(d, name))
        except NotesError as e:
            got[name] = e
    if meta is not None:
        changed = False
        for name, data in got.items():
            if isinstance(data, (bytes, type(None))):
                changed |= _seen(meta, name, data, d / (name + SUFFIX),
                                 other.get(name, {"rev": 0})["rev"])
        for name in list(meta):
            if name not in got:
                changed |= _seen(meta, name, None, d / (name + SUFFIX))
        if changed and d.is_dir():
            _save_meta(d, meta)
    return d, meta, got


#: The two folders of the home `communal`.
_PAIR = (agentfs.COMMUNAL, SHARED)


def _other(target: str) -> str:
    return SHARED if target == agentfs.COMMUNAL else agentfs.COMMUNAL


# --- who reads ----------------------------------------------------------------

class _Home:
    """One home as it is now, the lock held while this is made and used:
    each of its folders, where every name is, and the names an unfinished
    change holds."""

    def __init__(self, home: str, create: bool = False, make_folder: bool = True):
        import transfer
        self.home = _check_home(home)
        self.parts = {home: _current(home, create=create, make_folder=make_folder)}
        if home == agentfs.COMMUNAL:
            self.parts[SHARED] = _current(SHARED)
        self.there = {t: _there(d) for t, (d, _, _) in self.parts.items()}
        self.blocked = {n for h, n in transfer.blocked() if h == home}
        self._standing: dict[str, str] = {}

    def standing(self, reader: str) -> str:
        """_standing, asked once: it reads the settings, and more for an
        application agent."""
        if reader not in self._standing:
            self._standing[reader] = _standing(reader)
        return self._standing[reader]

    def closed(self, reader: str) -> bool:
        """Whether the id is an application agent's that reads no note now."""
        return self.standing(reader) == "closed"

    def at(self, name: str) -> list[str]:
        """The folders holding something of that name. A link or a pipe there
        counts: it makes the name taken, and is never read. Nothing has a
        name that is not one: it would be a path out of the folder."""
        if not valid_name(name):
            return []
        return [t for t, (_, _, got) in self.parts.items()
                if got.get(name) is not None or name in self.there[t]]

    def entry(self, target: str, name: str) -> dict | None:
        return (self.parts[target][1] or {}).get(name)

    def readers(self, target: str, name: str):
        """Who reads the note `name` in the folder `target`: EVERY, a list of
        ids, or None when that cannot be told (so nobody)."""
        if target in _PAIR and len(self.at(name)) == 2:
            return None
        if target == agentfs.COMMUNAL:
            return EVERY
        if target != SHARED:
            return [target]
        if self.parts[SHARED][1] is None:
            return None
        e = self.entry(SHARED, name)
        return list(e["readers"]) if e is not None else []


def _standing(reader: str) -> str:
    """What the settings say an id is now: "app", an application agent
    approved now whose manifest asks for notes; "closed", one an application
    agent claims that is not that (lapsed, revoked, no notes, a voice
    agent's too); "unsure" when they cannot be read; "" anyone else. A folder says
    nothing: it is still there when an approval lapses."""
    if reader == agentfs.MAIN:
        return ""
    try:
        from runtime import Config
        cfg = Config()
        spec = cfg.agent_by_id(reader)
        if isinstance(spec, dict) and spec.get("kind") == "app":
            return "app" if spec.get("notes", "none") != "none" else "closed"
        if cfg.app_claimed(reader):
            return "closed"
        return "" if cfg.settings_readable() else "unsure"
    except Exception:                   # noqa: BLE001 -- a guard closes
        return "closed"


def _has_place(reader: str, is_now: str | None = None) -> bool:
    """Whether an id on a list is somebody now: the main agent, a voice agent
    with a folder, or an application agent approved now. A voice agent with
    no folder may be a new one whose id has not been cleared yet
    (forget_agent), so it is nobody. `is_now`: its _standing, when known."""
    if reader == agentfs.MAIN:
        return True
    is_now = _standing(reader) if is_now is None else is_now
    if is_now:
        return is_now == "app"
    try:
        return stat.S_ISDIR(os.lstat(paths.AGENTS_DIR / reader).st_mode)
    except OSError:
        return False


def _may(view: _Home, name: str, reader) -> bool:
    """Whether `reader` reads the note `name` of this home: the one place it
    is decided. False for a name no note has."""
    if reader is PERSON:
        return True
    if not valid_reader(reader) or name in view.blocked or view.closed(reader):
        return False
    at = view.at(name)
    if len(at) != 1:
        return False
    if view.home != agentfs.COMMUNAL:
        return view.home == reader
    if at == [agentfs.COMMUNAL]:
        return True
    e = view.entry(SHARED, name)
    return (e is not None and e["hash"] != "" and reader in e["readers"]
            and _has_place(reader, view.standing(reader)))


def may_read(home: str, name: str, reader) -> bool:
    """_may, from the records read now, under the lock."""
    with agentfs._locked():
        return _may(_Home(home), name, reader)


TAKEN = "that name is taken; use another"


def _reader_refusal(view: _Home, name: str, reader) -> str:
    """Why an agent may not write the note `name` here for want of being a
    reader, or "". Before its lock, its rev and any question: all a refused
    agent learns is that a name is taken."""
    if reader is PERSON:
        return ""
    if not valid_reader(reader) or view.home not in (agentfs.COMMUNAL, reader):
        return "you have no notes there"
    if name in view.blocked:
        return TAKEN
    if view.closed(reader):
        return "you have no notes there"
    if view.at(name):
        return "" if _may(view, name, reader) else TAKEN
    if view.home == agentfs.COMMUNAL:
        # The person's lock on a listed note outlives its file.
        e = view.entry(SHARED, name)
        return TAKEN if e is not None and e["locked"] else ""
    # No note of its own by that name. One it had that was shared since is
    # not started again beside it.
    both = _Home(agentfs.COMMUNAL)
    if _may(both, name, reader) and (both.at(name) == [SHARED]
                                     or view.entry(view.home, name) is not None):
        return f"{name} is shared now: use scope communal"
    return ""


#: The most the permission hook waits for the lock: its own time is bounded.
HOOK_WAIT_S = 3.0


@contextlib.contextmanager
def _locked_within(wait_s: float):
    deadline = time.monotonic() + wait_s
    while True:
        lock = agentfs._locked(block=False)
        try:
            lock.__enter__()
            break
        except BlockingIOError:
            if time.monotonic() >= deadline:
                raise NotesError("the notes are busy; try again") from None
            time.sleep(0.02)
    try:
        yield
    finally:
        lock.__exit__(None, None, None)


def _tick_refusal(view: _Home, name: str, reader: str, ticks) -> str:
    """Why an agent that may change only the notes ticked for it may not change
    this communal one; "" when it may, or when no note has the name. One it
    does not read is answered as any other agent's would be."""
    at = view.at(name)
    if not at:
        return ""
    if not _may(view, name, reader):
        return TAKEN
    if note_id(name, view.entry(at[0], name)) in ticks:
        return ""
    return f"the person has not ticked the note {name} for you to change"


def tick_refusal(name: str, reader: str, ticks) -> str:
    """_tick_refusal, before anybody is asked about the write. The write itself
    checks again, inside the lock. Cannot tell: refused."""
    try:
        with _locked_within(HOOK_WAIT_S):
            return _tick_refusal(_Home(agentfs.COMMUNAL), name, reader, ticks)
    except (OSError, AgentFsError):
        return "whether you may change that note can't be told now"


def _ticks(reader, caller) -> tuple["frozenset | None", list[str]]:
    """(the notes this agent may change, None for any; who reads one it makes),
    from its rules, its asker's and its own settings as they are now. Read here
    and not taken from the call. Raises NotesError when they cannot be told.
    Readers named with no notes to tick is a choice nothing applies."""
    import apprules
    import appsettings
    from runtime import Config
    cfg = Config()
    spec = cfg.agent_by_id(reader)
    if spec is None and cfg.app_claimed(reader):
        # Who may read what it makes is on a page that can't be read now.
        raise NotesError("you can't write it now: who would read a new note can't be told",
                         "denied")
    if not isinstance(spec, dict) or spec.get("kind") != "app" or spec.get("format") != 2:
        return None, []
    sets, why = apprules.sets_for(cfg, spec, caller)
    if why:
        raise NotesError(f"you can't write it now: {why}", "denied")
    ticks = apprules.ticked(sets)
    part = appsettings.does_part(spec.get("page"), "notes.place")
    if ticks is None and not part:
        return None, []
    also = spec["settings"]["values"].get(part["key"]) if part else agentfs.COMMUNAL
    return ticks, sorted({reader} | ({also} if also != agentfs.COMMUNAL and valid_reader(also)
                                     and _has_place(also) else set()))


def write_refusal(home: str, name: str, *, reader) -> str:
    """_reader_refusal, before anybody is asked about a write (the hook and
    the notes server). The write itself checks again. Cannot tell: refused."""
    try:
        with _locked_within(HOOK_WAIT_S):
            return _reader_refusal(_Home(home), name, reader)
    except (OSError, AgentFsError) as e:
        return str(e) if isinstance(e, AgentFsError) else "the notes cannot be read"


# --- reading ------------------------------------------------------------------

#: The most of a note's first line a listing carries (phase M13).
FIRST_LINE_MAX = 120


def topic_label(name: str) -> str:
    """A note's name as a topic, for people: "shopping-list" -> "Shopping
    list" (phase M13). The name stays the note's identity; this is only
    how a card reads."""
    words = str(name).replace("-", " ").split()
    return " ".join(words)[:1].upper() + " ".join(words)[1:] if words else str(name)


def first_line(text: str) -> str:
    """The first line with words in it, without Markdown's heading marks,
    cut to FIRST_LINE_MAX: what a topic is about, at a glance. It is the
    note's own text, so whoever shows it shows it as plain text."""
    for line in text.split("\n"):
        line = line.strip().lstrip("#").strip()
        if line:
            line = "".join(c if c.isprintable() else " " for c in line)
            return line if len(line) <= FIRST_LINE_MAX else line[:FIRST_LINE_MAX - 1] + "…"
    return ""


def _entry_out(name: str, e: dict | None, locked_all: bool) -> dict:
    e = e or {"rev": 0, "author": YOU, "at": 0, "tainted": False, "locked": False}
    return {"name": name, "label": topic_label(name), "rev": e["rev"], "author": e["author"],
            "at": e["at"], "tainted": e["tainted"], "locked": locked_all or e["locked"]}


def _gone(d: Path, live) -> list[dict]:
    """Names with saved versions and no note now: a note deleted by hand,
    or one combined into another (phase M13), whose past is still there to
    restore. Newest version first."""
    out = []
    try:
        agentfs._no_link(d / ".history")
        entries = sorted(os.scandir(d / ".history"), key=lambda e: e.name)
    except (OSError, AgentFsError):
        return out
    for e in entries:
        if not valid_name(e.name) or e.name in live or not e.is_dir(follow_symlinks=False):
            continue
        versions = _versions(d, e.name)
        if versions:
            m = _VERSION.fullmatch(versions[0].name)
            out.append({"name": e.name, "label": topic_label(e.name), "versions": len(versions),
                        "latest": versions[0].name, "at": int(m.group(1)) / 1e9})
    return out


def index_for(agent: str, block: bool = False) -> dict | None:
    """What agentfs.parts_from takes as `notes` for the agent whose folder
    id is `agent`: the names it reads, and nothing of what is in them. Under
    the lock, without waiting for it: None when it is held, and the caller
    keeps the index it had (dropping the names would restart idle agents).
    It runs at every idle poll, so it opens the shared record and no note."""
    out: dict = {"communal": [], "own": []}
    if not valid_reader(agent):
        return out
    try:
        import transfer
        with agentfs._locked(block):
            held = transfer.blocked()
            out["own"] = [n for n in _note_names(notes_dir(agent)) if (agent, n) not in held]
            every, listed = notes_dir(agentfs.COMMUNAL), notes_dir(SHARED)
            mine = []
            for n, e in (_load_meta(listed) or {}).items():
                if agent in e["readers"] and e["hash"] != "":
                    mine.append(n)
            here, in_every, in_listed = set(_note_names(listed)), _there(every), _there(listed)
            found = [n for n in mine if n in here and n not in in_every]
            if found and not _has_place(agent):
                found = []
            found += [n for n in _note_names(every) if n not in in_listed]
            out["communal"] = sorted(n for n in found if (agentfs.COMMUNAL, n) not in held)
        return out
    except BlockingIOError:
        return None
    except (OSError, AgentFsError):
        return {"communal": [], "own": []}


_BROKEN = ("The notes record (.meta.json) cannot be read, so every note is treated as locked. "
           "Fix the file or remove it; removing it unlocks every note.")
_BROKEN_SHARED = (f"The record of who reads the shared notes (communal/{SHARED_DIR}/{META}) cannot "
                  "be read, so no agent can read any of them, and each is locked. Fix the file, or "
                  "remove it and choose again who reads each note.")
_TWICE = ("There are two communal notes with this name, one in communal/notes and one in "
          f"communal/{SHARED_DIR}, so no agent can read either. Rename or remove one of the files.")


def list_notes(home: str, *, reader) -> dict:
    """The notes of a home that `reader` reads, each with its record. For the
    person also who reads each, the other files in the folder (which the page
    opens with xdg-open), the notes that are gone and any problem. Under the
    lock, so a record and the note it describes are read together."""
    person = reader is PERSON
    with agentfs._locked():
        view = _Home(home)
        if not person and (not valid_reader(reader) or home not in (agentfs.COMMUNAL, reader)):
            raise NotesError("you have no notes there", "not-reader")
        rows = [(name, target, data) for target, (_, _, got) in view.parts.items()
                for name, data in got.items() if _may(view, name, reader)]
        rows.sort(key=lambda row: row[:2])
        twice = {name for name, _, _ in rows if len(view.at(name)) == 2}
        notes = []
        for name, target, data in rows:
            d, meta, _ = view.parts[target]
            out = _entry_out(name, (meta or {}).get(name), meta is None)
            try:
                if isinstance(data, NotesError):
                    raise data
                text = _decode(data or b"")
                out["chars"] = len(text)
                out["first_line"] = first_line(text)
                out["problem"] = ""
            except NotesError as e:
                out["chars"] = 0
                out["first_line"] = ""
                out["problem"] = str(e)
            if person:
                out["versions"] = len(_versions(d, name))
                out["readers"] = view.readers(target, name)
                if name in twice:
                    out["problem"] = _TWICE
                    out["path"] = str(d / (name + SUFFIX))
            notes.append(out)
        broken = [t for t, (_, meta, _) in view.parts.items() if meta is None]
        if not person:
            # Only what bears on what it reads: not that a listed note exists.
            broken = [t for t in broken if t != SHARED]
        result = {"target": home, "folder": str(view.parts[home][0]), "notes": notes, "files": [],
                  "gone": [], "locked_all": bool(broken), "max": FOLDER_MAX, "note_max": NOTE_MAX,
                  "problem": " ".join(_BROKEN_SHARED if t == SHARED else _BROKEN for t in broken)}
        if not person:
            return result
        if SHARED in view.parts:
            result["shared_folder"] = str(view.parts[SHARED][0])
        for target, (d, _, _) in view.parts.items():
            result["files"] += [f | ({"folder": str(d)} if SHARED in view.parts else {})
                                for f in _other_files(d)]
            live = {n for n in _history_names(d) if view.at(n)}
            result["gone"] += [g | {"readers": view.readers(target, g["name"])}
                               for g in _gone(d, live)]
    return result


def _history_names(d: Path) -> list[str]:
    try:
        agentfs._no_link(d / ".history")
        return os.listdir(d / ".history")
    except (OSError, AgentFsError):
        return []


def _other_files(d: Path) -> list[dict]:
    files = []
    try:
        for e in sorted(os.scandir(d), key=lambda e: e.name):
            if e.name.startswith("."):
                continue
            if e.name.endswith(SUFFIX) and valid_name(e.name[:-len(SUFFIX)]) \
                    and e.is_file(follow_symlinks=False):
                continue
            kind = ("link" if e.is_symlink() else "folder" if e.is_dir(follow_symlinks=False)
                    else "file")
            files.append({"name": e.name, "kind": kind})
    except OSError:
        pass
    return files


def read_note(home: str, name: str, *, reader) -> dict:
    """One note: its text and its record, read together under the lock.
    NotesError when there is none, and the same one when `reader` is not a
    reader of it."""
    _check_name(name)
    with agentfs._locked():
        view = _Home(home)
        at = view.at(name) if _may(view, name, reader) else []
        if len(at) == 2:
            raise NotesError(_TWICE)
        data = view.parts[at[0]][2].get(name) if at else None
        if data is None:
            raise NotesError(f"there is no note called {name}", code="not-found")
        if isinstance(data, NotesError):
            raise data
        meta = view.parts[at[0]][1]
        out = _entry_out(name, (meta or {}).get(name), meta is None)
        if reader is PERSON:
            out["readers"] = view.readers(at[0], name)
    out["text"] = _decode(data)
    out["chars"] = len(out["text"])
    return out


SEARCH_MAX = 50
QUERY_MAX = 200


def _snip(line: str, query: str) -> str:
    """The line, printable and cut to FIRST_LINE_MAX around the match."""
    line = "".join(c if c.isprintable() else " " for c in " ".join(line.split()))
    if len(line) <= FIRST_LINE_MAX:
        return line
    start = max(0, line.casefold().find(query) - 30)
    cut = line[start:start + FIRST_LINE_MAX - 2]
    return ("…" if start else "") + cut + ("…" if start + len(cut) < len(line) else "")


def search(query: str, *, reader) -> dict:
    """The notes `reader` reads whose name or text holds `query`, in any
    case: at most SEARCH_MAX, one hit a note, and whether there are more.
    Nothing it may not read is matched or counted."""
    if not isinstance(query, str) or not query.strip():
        raise NotesError("there is nothing to search for")
    want = " ".join(query.split()).casefold()
    if len(want) > QUERY_MAX:
        raise NotesError(f"a search is at most {QUERY_MAX} characters")
    if reader is PERSON:
        homes = [agentfs.MAIN] + [t for t in agentfs.targets()
                                  if t not in (agentfs.MAIN, agentfs.COMMUNAL)]
    elif valid_reader(reader):
        homes = [reader]
    else:
        raise NotesError("you have no notes there", "not-reader")
    hits: list[dict] = []
    with agentfs._locked():
        for home in homes + [agentfs.COMMUNAL]:
            try:
                view = _Home(home)
            except (OSError, AgentFsError):
                continue                # a folder that cannot be read has none
            for name, data in sorted((n, x) for t in view.parts
                                     for n, x in view.parts[t][2].items()
                                     if isinstance(x, bytes)):
                if not _may(view, name, reader):
                    continue
                text = ""
                with contextlib.suppress(NotesError):
                    text = _decode(data)
                line = next((x for x in text.split("\n")
                             if want in " ".join(x.split()).casefold()), None)
                if want in name or want in topic_label(name).casefold():
                    hits.append({"home": home, "name": name, "in": "name",
                                 "line": first_line(text)})
                elif line is not None:
                    hits.append({"home": home, "name": name, "in": "text",
                                 "line": _snip(line, want)})
                if len(hits) > SEARCH_MAX:
                    return {"hits": hits[:SEARCH_MAX], "more": True}
    return {"hits": hits, "more": False}


# --- writing ------------------------------------------------------------------

def _clean(text) -> str:
    if not isinstance(text, str):
        raise NotesError("the text must be a string")
    if "\x00" in text:
        raise NotesError("the text holds a NUL character")
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _history_dir(d: Path, name: str, create: bool = False) -> Path:
    h = d / ".history"
    for p in (h, h / name):
        agentfs._no_link(p)
        if create:
            paths.private_dir(p)
            agentfs._no_link(p)
    return h / name


def _versions(d: Path, name: str) -> list[Path]:
    try:
        hd = _history_dir(d, name)
        found = [Path(e.path) for e in os.scandir(hd)
                 if e.is_file(follow_symlinks=False) and _VERSION.fullmatch(e.name)]
    except (OSError, AgentFsError):
        return []
    return sorted(found, key=lambda p: p.name, reverse=True)


def _version_names(d: Path, name: str) -> list[str]:
    """The same names, for a caller that goes on to remove them: a folder
    that is there and cannot be listed is an error, not no versions."""
    try:
        return sorted(n for n in os.listdir(_history_dir(d, name)) if _VERSION.fullmatch(n))
    except FileNotFoundError:
        return []
    except OSError as e:
        raise NotesError(f"the saved versions of {name} cannot be read ({e.strerror})") from None


def _keep_version(d: Path, name: str, data: bytes, who: str, tainted: bool) -> Path:
    """The text being replaced, saved under who wrote it and with its taint
    mark, and its path. Pruning waits for _prune, after the write has
    landed, so a write that fails never costs an older version."""
    hd = _history_dir(d, name, create=True)
    who = who if NAME.fullmatch(who or "") else YOU
    mark = ".t" if tainted else ""
    ns = time.time_ns()
    while any(os.path.lexists(hd / f"{ns:019d}-{w}{m}.md")
              for w in (who,) for m in ("", ".t")):
        ns += 1
    path = hd / f"{ns:019d}-{who}{mark}.md"
    agentfs._atomic_write(path, data)
    return path


def _prune(d: Path, name: str) -> None:
    for old in _versions(d, name)[HISTORY_KEEP:]:
        with contextlib.suppress(OSError):
            old.unlink()


def _refuse(message: str, reason: str, *, author: str, target: str, name: str,
            code: str = "failed", **extra) -> NotesError:
    """A refusal, written to the audit log when an agent was refused (worth
    seeing), and returned for the caller to raise."""
    if author != YOU:
        audit.record("note_refused", frm=author, to=target, note=name if valid_name(name) else "",
                     reason=reason)
    return NotesError(message, reason, code, **extra)


def _place_of(view: _Home, name: str, readers, version: str | None) -> str:
    """The folder of this home a write goes to: where the note is; for a new
    one, where `readers` puts it; for a restore, where the version is. The
    person's words: an agent was refused before this."""
    at = view.at(name)
    if len(at) == 2:
        raise NotesError(_TWICE, code="name-taken")
    if version is not None:
        kept = [t for t, (d, _, _) in view.parts.items()
                if any(v.name == version for v in _versions(d, name))]
        if at and at[0] in kept:
            return at[0]
        if at and kept:
            raise NotesError(f"there is another note called {name} now, with other readers; "
                             "rename or combine that one first", code="name-taken")
        if not kept:
            raise NotesError(f"{name} has no version {version}", code="not-found")
        return SHARED if SHARED in kept else kept[0]
    if at:
        if readers is not None:
            raise NotesError(f"there is a note called {name} already; who reads it is changed "
                             "with `agentvoice notes readers`", code="name-taken")
        return at[0]
    return SHARED if readers is not None and readers != EVERY else view.home


def _write(target: str, name: str, produce, *, reader, author: str, allowed, base, kind: str,
           check_base: bool, size: int = 0, readers=None, was=None, version: str | None = None,
           caller=None) -> dict:
    """The one write path, under the lock. `produce(old_text, entry, folder)`
    gives the new text and whether it is tainted (old_text is None when there
    is no note; entry is its record, or None).
    `reader` is who writes, checked before anything else about the write.
    `allowed` is None for the person's own writes, else a function, read
    here inside the lock, saying whether this agent may write notes at all.
    `size`: how long the text is, where that is known before the note is.
    `check_base`: a replacing write must name the rev it was based on.
    `readers`: who reads a note the person makes (EVERY or a list). `was`:
    who the person was shown reads it; refused when that is not so now.
    `caller`: the caller word an application agent's process was started with.
    One that may change only ticked notes (`notes.write`) makes a new note in
    the shared folder, for itself and whoever its settings page adds."""
    if not isinstance(author, str) or not NAME.fullmatch(author):
        raise NotesError(f"not a name for who wrote it: {author!r}")
    if allowed is not None and author == YOU:
        # "you" is the person. An agent known by that id would be written
        # down as them, and its refusals left out of the audit log.
        raise NotesError("an agent whose id is 'you' cannot write notes: that name is the "
                         "person's; give it another id", "not-configured")
    if (reader is PERSON) != (allowed is None) or (reader is not PERSON and reader != author):
        # An agent's write that says it is the person's, or another agent's.
        raise NotesError("who writes and who reads are not the same agent", "not-configured")
    if reader is not PERSON and (readers is not None or was is not None or version is not None):
        raise NotesError("only the person chooses who reads a note", "not-reader")
    if not valid_name(name):
        raise _refuse("a note's name is 1 to 48 characters of a-z, 0-9 and -, starting "
                      "with a letter or digit", "bad-name", author=author, target=target, name="",
                      code="bad-name")
    if readers is not None and (target != agentfs.COMMUNAL
                                or not (readers == EVERY or valid_readers(readers))):
        raise NotesError("not a list of who reads it", code="bad-readers")
    _check_home(target)

    def refuse(message, reason, **kw):
        return _refuse(message, reason, author=author, target=target, name=name, **kw)

    if reader is not PERSON and (not valid_reader(reader)
                                 or target not in (agentfs.COMMUNAL, reader)):
        raise refuse("you have no notes there", "not-reader")       # and no folder is made
    with agentfs._locked():
        if allowed is not None:
            # First: an agent that may not write learns nothing of any note.
            try:
                ok = bool(allowed())
            except Exception:           # noqa: BLE001 -- a check that fails denies
                ok = False
            if not ok:
                raise refuse("You aren't allowed to write notes here. You can still read "
                             "them.", "denied")
        if size > NOTE_MAX:
            raise refuse(f"a note holds at most {NOTE_MAX} characters, and this would be "
                         f"{size}", "too-long")
        if isinstance(readers, list) and readers:
            # Here, so no agent goes, and no other takes its id, in between.
            import notemoves
            notemoves.check_new(readers, notemoves._cfg(None))
        view = _Home(target, create=True,
                     # Text of a note that was there does not bring back the
                     # folder of an agent removed meanwhile: Restore needs its place.
                     make_folder=target == agentfs.MAIN or (allowed is None and not base
                                                            and version is None))
        why = _reader_refusal(view, name, reader)
        if why:
            raise refuse(why, "not-reader")
        if reader is not PERSON and target == agentfs.COMMUNAL:
            try:
                ticks, its = _ticks(reader, caller)
            except NotesError as err:
                raise refuse(str(err), "denied") from None
            except Exception:           # noqa: BLE001 -- a check that fails denies
                raise refuse("what you may change here can't be told now", "denied") from None
            if ticks is None and its and not view.at(name):
                # Never fall back to everyone.
                raise refuse("no new note was made: who your settings page says may read it "
                             "can't be applied", "denied")
            if ticks is not None:
                why = _tick_refusal(view, name, reader, ticks)
                if why:
                    raise refuse(why, "denied")
                if not view.at(name):
                    if any((view.entry(t, name) or {}).get("locked") for t in _PAIR):
                        raise refuse(TAKEN, "not-reader")   # the person's lock outlives the note
                    readers = its
        if name in view.blocked:
            raise NotesError(f"an unfinished change holds {name}; it is finished on the next try "
                             "(`agentvoice notes history` says what is in the way)")
        place = _place_of(view, name, readers, version)
        d, meta, got = view.parts[place]
        if meta is None:
            raise refuse(_BROKEN_SHARED if place == SHARED else
                         "the notes record here cannot be read, so every note is locked "
                         "until the person fixes it", "unreadable-record",
                         code="unreadable-record")
        e = meta.get(name)
        if allowed is not None and e is not None and e["locked"]:
            raise refuse(f"The note {name} is locked by the person: it is read-only for "
                         f"every agent.", "locked")
        if place == SHARED:
            notes_dir(SHARED, create=True)
        path = _note_path(d, name)
        old = got.get(name)
        if isinstance(old, NotesError):
            raise old
        exists = old is not None
        # A name made again goes on from the higher rev the home has had.
        gone = view.entry(_other(place), name) if place in _PAIR and not exists else None
        rev = max(e["rev"] if e else 0, gone["rev"] if gone else 0)
        listed = None
        if place == SHARED:
            listed = readers if readers is not None else list(e["readers"]) if e else []
        if was is not None:
            now = listed if place == SHARED else EVERY if place == agentfs.COMMUNAL else [place]
            if was != now:
                raise NotesError(f"who reads {name} has changed since it was opened; look again, "
                                 "then save", code="changed", readers=now, rev=rev)
        if check_base:
            if exists and base is None and author == YOU:
                # From Settings: "a note called that already exists", with
                # its rev, so the page can offer to keep theirs or replace it.
                raise Stale(rev)
            if exists and (base is None or isinstance(base, bool) or not isinstance(base, int)):
                raise refuse(f"the note {name} already exists: read it first and pass its rev "
                             f"as base (it is at rev {rev}), or append to it", "stale")
            if (exists and base != rev) or (not exists and base not in (None, 0, rev)):
                if author != YOU:
                    audit.record("note_refused", frm=author, to=target, note=name,
                                 reason="stale")
                raise Stale(rev)
        text, tainted = produce(None if old is None else _decode(old), e, d)
        text = _clean(text)
        if len(text) > NOTE_MAX:
            raise refuse(f"a note holds at most {NOTE_MAX} characters, and this would be "
                         f"{len(text)}", "too-long")
        if not exists and count(view) >= FOLDER_MAX:
            raise refuse(f"this notes folder already holds {FOLDER_MAX} notes, the most it "
                         f"can; append to one or ask the person to clear some out",
                         "too-many", code="too-many")
        data = text.encode("utf-8")
        # Read once more just before replacing it: an editor that saved the
        # note since the folder was read is not overwritten unseen. (A save
        # in the instant between this and the rename still can be; the
        # history keeps what this replaced.)
        kept = (_keep_version(d, name, old, e["author"] if e else YOU, bool(e and e["tainted"]))
                if exists else None)
        if exists and _read_note_bytes(path) != old:
            # Saved by hand since the scan (or while history was written):
            # not overwritten; the next read records it as the person's.
            with contextlib.suppress(OSError):
                kept.unlink()
            raise Stale(rev)
        previous = dict(e) if e else None
        entry = {"rev": rev + 1, "author": author, "at": time.time(), "hash": _hash(data),
                 "tainted": bool(tainted),
                 "locked": bool((e and e["locked"]) or (gone and gone["locked"]))}
        if not exists:
            entry["made"] = _made(meta)
        elif "made" in e:
            entry["made"] = e["made"]
        if e and "writers" in e:            # the new text may be the old one, edited
            entry["writers"] = e["writers"]
        if place == SHARED:
            same = previous is not None and previous["readers"] == listed
            entry.update(readers=listed,
                         readers_at=previous["readers_at"] if same else _stamp(meta))

        def back():
            """Nothing was written: the entry as it was, and no version kept
            of a text that is still there."""
            if previous is None:
                meta.pop(name, None)
            else:
                meta[name] = previous
            if kept is not None:
                with contextlib.suppress(OSError):
                    kept.unlink()
        # The entry first: a crash here leaves an entry with no text (a
        # tombstone at the next read) or the old text under it (the person's,
        # at a new rev), never new text without its readers and its taint.
        # Clean text over tainted: that mark goes only once the text has.
        final = entry
        entry = {**entry, "tainted": bool(entry["tainted"] or (exists and e["tainted"]))}
        if place == SHARED:
            # Nor the old text, or an old version, with readers it was not for.
            entry["readers"] = [i for i in listed if exists and i in e["readers"]]
        meta[name] = entry
        try:
            _save_meta(d, meta)
        except BaseException:
            back()
            raise
        try:
            # A new note is published only if nothing appeared there since
            # the folder was read: a hand-made file, or a FIFO the scan
            # skipped, is never replaced unseen.
            agentfs._atomic_write(path, data, exclusive=not exists)
        except BaseException as err:
            back()
            with contextlib.suppress(OSError, AgentFsError):
                _save_meta(d, meta)
            if isinstance(err, agentfs.Conflict):
                raise Stale(rev) from None
            raise
        if final != entry:
            meta[name] = final
            try:
                _save_meta(d, meta)
            except (OSError, AgentFsError):     # it stays marked, and read by fewer
                listed = entry.get("readers")
        _prune(d, name)
        # Inside the lock, so the log's order is the order the writes landed.
        old_size = len(old) if old is not None else None
        audit.record(kind, frm=author, to=target, note=name, before=old_size, after=len(data))
        out = {"name": name, "rev": rev + 1, "chars": len(text), "created": not exists}
        if reader is PERSON:
            out["readers"] = (listed if place == SHARED else
                              EVERY if place == agentfs.COMMUNAL else [place])
    return out


def count(view: _Home) -> int:
    """How many notes the home holds, both communal folders together."""
    return sum(1 for _, _, got in view.parts.values() for v in got.values() if v is not None)


def write(target: str, name: str, text: str, base: int | None = None, *, reader,
          author: str = YOU, tainted: bool = False, allowed=None, readers=None, was=None,
          caller=None) -> dict:
    """Replace (or create) a note. Replacing needs the rev it was read at.
    Its taint is the writer's: the text is all theirs now. A note an agent
    makes in `communal` is every agent's; the person may give `readers`."""
    size = len(_clean(text))            # its own faults before any note is looked at
    return _write(target, name, lambda _old, _e, _d: (text, tainted), reader=reader, size=size,
                  author=author, allowed=allowed, base=base, kind="note_write", check_base=True,
                  readers=readers, was=was, caller=caller)


def append(target: str, name: str, text: str, *, reader, author: str = YOU,
           tainted: bool = False, allowed=None, caller=None) -> dict:
    """Add `text` on a line of its own at the end of a note, making the note
    when there is none. Needs no rev, so two agents can both add to one.
    A tainted note stays tainted."""
    if not isinstance(text, str) or not text.strip():
        raise NotesError("there is nothing to append")
    add = _clean(text).strip("\n")

    def produce(old, e, _d):
        joined = add if not old else old.rstrip("\n") + "\n" + add
        return joined, bool(tainted) or bool(e and e["tainted"] and old is not None)
    return _write(target, name, produce, reader=reader, author=author, allowed=allowed,
                  base=None, kind="note_append", check_base=False, size=len(add), caller=caller)


def _person_only(reader) -> None:
    if reader is not PERSON:
        raise NotesError("only the person does that", "not-reader")


def _place(home: str, name: str) -> str:
    """The folder of this home the note is in, for the person; NotesError
    when there is none, or two."""
    at = [t for t in (_PAIR if home == agentfs.COMMUNAL else (_check_home(home),))
          if os.path.lexists(notes_dir(t) / (name + SUFFIX))]
    if len(at) == 2:
        raise NotesError(_TWICE, code="name-taken")
    if not at:
        raise NotesError(f"there is no note called {name}", code="not-found")
    return at[0]


def set_locked(home: str, name: str, locked: bool, *, reader) -> dict:
    """The person's lock: a locked note is read-only for every agent. Only
    the CLI (the Notes tab) calls this; no tool offers it."""
    _person_only(reader)
    _check_name(name)
    with agentfs._locked():
        _settle_transfers()
        d, meta, got = _current(_place(home, name))
        if meta is None:
            raise NotesError("the notes record (.meta.json) cannot be read; fix or remove "
                             "it first", "unreadable-record", "unreadable-record")
        e = meta.get(name)
        if e is None or got.get(name) is None:
            raise NotesError(f"there is no note called {name}", code="not-found")
        e["locked"] = bool(locked)
        _save_meta(d, meta)
    audit.record("note_lock" if locked else "note_unlock", frm=YOU, to=home, note=name)
    return {"name": name, "locked": bool(locked)}


def is_locked(home: str, name: str, *, reader) -> bool:
    """Whether an agent's write to this note would meet a lock: only to spare
    a question about a write that cannot happen. The write itself checks
    again. Unsure is locked; a note `reader` does not read is answered for
    as a name no note has (write_refusal has the words for it)."""
    if reader is not PERSON and home not in (agentfs.COMMUNAL, reader):
        return True
    try:
        with _locked_within(HOOK_WAIT_S):
            view = _Home(home)
            if not _may(view, name, reader):
                # A name with no note: the lock a tombstone keeps.
                e = view.entry(home, name) if home not in view.at(name) else None
                return view.parts[home][1] is None or bool(e and e["locked"])
            place = (view.at(name) or [home])[0]
            return view.parts[place][1] is None or bool((view.entry(place, name)
                                                         or {}).get("locked"))
    except (OSError, AgentFsError):
        return True


def _history_dirs(home: str, name: str) -> list[Path]:
    """Where the note's versions are: its own folder's, or, for a name no
    note has now, every folder of the home."""
    try:
        return [notes_dir(_place(home, name))]
    except NotesError as e:
        if e.code != "not-found":
            raise
        return [notes_dir(t) for t in (_PAIR if home == agentfs.COMMUNAL else (home,))]


def history(home: str, name: str, *, reader) -> list[dict]:
    """Saved versions of a note, newest first: who wrote each, its size and
    whether it was tainted. The person's only: a version may be from before
    an agent could read the note."""
    _person_only(reader)
    _check_name(name)
    out = []
    for v in sorted((v for d in _history_dirs(home, name) for v in _versions(d, name)),
                    key=lambda v: v.name, reverse=True):
        m = _VERSION.fullmatch(v.name)
        try:
            chars = len(_decode(_read_note_bytes(v) or b""))
        except NotesError:
            chars = -1
        out.append({"version": v.name, "at": int(m.group(1)) / 1e9, "who": m.group(2),
                    "chars": chars, "tainted": bool(m.group(3))})
    return out


def _version_file(d: Path, name: str, version: str) -> Path:
    if not isinstance(version, str) or not _VERSION.fullmatch(version):
        raise NotesError(f"not a version: {version!r}")
    chosen = next((v for v in _versions(d, name) if v.name == version), None)
    if chosen is None:
        raise NotesError(f"{name} has no version {version}")
    return chosen


def version_text(home: str, name: str, version: str, *, reader) -> str:
    _person_only(reader)
    _check_name(name)
    err: NotesError | None = None
    for d in _history_dirs(home, name):
        try:
            data = _read_note_bytes(_version_file(d, name, version))
        except NotesError as e:
            err = e
            continue
        if data is not None:
            return _decode(data)
    raise err or NotesError(f"{name} has no version {version}", code="not-found")


def restore(home: str, name: str, version: str, base: int | None = None, *, reader,
            was=None) -> dict:
    """Put a saved version back, as the person, with the taint it had. The
    text it replaces is saved in turn, so a restore can itself be undone.
    The version is found and read inside the write's lock, so a prune in
    between cannot make it read as empty. Over a live note its readers stay;
    a note that is gone comes back to who read it: the version's folder
    says, and in the shared one the list its tombstone kept."""
    _person_only(reader)
    _check_name(name)
    if not isinstance(version, str) or not _VERSION.fullmatch(version):
        raise NotesError(f"not a version: {version!r}")

    def produce(_old, _e, d):
        chosen = _version_file(d, name, version)
        data = _read_note_bytes(chosen)
        if data is None:
            raise NotesError(f"{name} has no version {version}", code="not-found")
        return _decode(data), bool(_VERSION.fullmatch(chosen.name).group(3))
    return _write(home, name, produce, reader=reader, author=YOU, allowed=None, base=base,
                  kind="note_restore", check_base=True, was=was, version=version)


def folder(home: str) -> str:
    """Make the notes folder if it is missing (for Open folder); its path."""
    with agentfs._locked():
        return str(notes_dir(home, create=True))


# --- who reads: changed by the person, cleared when an agent goes ---------------

def set_readers(home: str, name: str, change: str, ids=(), *, actor, was=None, rev=None,
                confirmed: bool = False, cfg=None) -> dict:
    """Change who reads a note (notemoves.set_readers_locked says how). Only
    the person: this is the one way in, and it takes no other actor."""
    if actor is not PERSON:
        raise NotesError("only the person chooses who reads a note", "not-reader")
    import notemoves
    return notemoves.change_readers(home, name, change, ids, was=was, rev=rev,
                                    confirmed=confirmed, cfg=cfg)


def forget_agent(agent: str) -> list[dict]:
    """Take `agent` off every note's list, because it goes or its id is about
    to be somebody else's, and mark every recorded change that names it as
    no longer undoable (an Undo would hand the note, or the place, to whoever
    has the id next). Returns the places it had, for give_back."""
    with agentfs._locked():
        return _forget_locked(agent)


def _forget_locked(agent: str, journal: list | None = None) -> list[dict]:
    """forget_agent, the lock held. Settled first, then the journal, the
    lists last: after a crash between them the id is still on a list, where
    Config._leftover_ids sees it. An unreadable record is set aside, so that
    mending it later cannot bring old readers back; then nobody reads those
    notes until the person chooses. Raises when it cannot be done. `journal`
    is given (path, bytes) of each file it changes, as it was, for a caller
    that can put them back (transfer.put_back) because the agent stays; with
    none (a revoke, an id with a new holder) what was done stays done."""
    import transfer
    if transfer.pending():
        transfer._recover_locked()
    transfer.forget_agent(agent, journal)
    return _off_every_list(agent, journal)


def _off_every_list(agent: str, journal: list | None = None) -> list[dict]:
    # Brought up to date first: a note edited by hand just before is at the
    # rev _give_back_locked will find.
    d, meta, _ = _current(SHARED)
    if meta is None:
        try:
            aside = d / f"{META}.bad-{time.time_ns()}"
            os.rename(d / META, aside)
            if journal is not None:     # put back too, as it was, if the agent stays
                journal.append((d / META, aside))
        except OSError as e:
            raise NotesError(f"the record of who reads the shared notes cannot be read, nor set "
                             f"aside ({e.strerror})", "unreadable-record",
                             "unreadable-record") from None
        return []
    # readers_at is left as it is: it tells what the person chose, and an
    # agent that goes chooses nothing. So another removed before it still
    # gets its own notes back, and one of the person's changes since stops
    # both. No Undo is opened by it: forget_agent closed all that name it.
    names = sorted(n for n, e in meta.items() if agent in e["readers"])
    if names and journal is not None:
        journal.append((d / META, (d / META).read_bytes()))
    for n in names:
        meta[n]["readers"] = [i for i in meta[n]["readers"] if i != agent]
    if names:
        try:
            _save_meta(d, meta)
        except OSError as e:
            raise NotesError(f"the record of who reads the shared notes cannot be saved "
                             f"({e.strerror})") from None
    return [{"name": n, "readers_at": meta[n]["readers_at"], "rev": meta[n]["rev"],
             "hash": meta[n]["hash"]} for n in names if n in meta]


def _give_back_locked(agent: str, places) -> list[str]:
    """Put `agent` back on the lists it was on (`places`, as _forget_locked
    gave them), the lock held: only where the person changed neither the note
    nor its readers since. Returns the notes still there that it was not put
    back on, for the person to share again. Raises when the lists,
    or a note that would be given back, cannot be read or saved, with none of
    them changed."""
    if not valid_reader(agent) or not isinstance(places, list) or not places:
        return []
    d, meta, got = _current(SHARED)
    if meta is None:
        raise NotesError("the record of who reads the shared notes cannot be read",
                         "unreadable-record", "unreadable-record")
    done, left = [], []
    for p in places:
        e = meta.get(p.get("name")) if isinstance(p, dict) and isinstance(p.get("name"), str) \
            else None
        if e is None or any(p.get(k) != e[k] or isinstance(p.get(k), bool)
                            for k in ("readers_at", "rev", "hash")):
            if e is not None and got.get(p["name"]) is not None and agent not in e["readers"]:
                left.append(p["name"])
            continue
        # The record is only as good as the text it was checked against now.
        if isinstance(got.get(p["name"]), NotesError):
            raise NotesError(f"{p['name']} cannot be read now, so whether it is the note that was "
                             "shared cannot be told", "unreadable")
        ids = sorted({*e["readers"], agent})
        if len(ids) <= READERS_MAX:
            e["readers"] = ids
            done.append(p["name"])
        else:
            left.append(p["name"])
    if done:
        _save_meta(d, meta)
    return left


# --- who is who ---------------------------------------------------------------

def labels(cfg) -> dict[str, str]:
    """External id -> display name, for "last written by"."""
    out = {YOU: "you"}
    try:
        out["main"] = cfg.main_label()
        for a in cfg.all_agents():
            if a["id"] != YOU:              # "you" is the person, always
                out[a["id"]] = a["label"]
    except Exception:                   # noqa: BLE001 -- names are decoration
        pass
    return out
