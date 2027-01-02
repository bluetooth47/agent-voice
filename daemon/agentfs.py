"""Agent folders and the communal folder (merged plan, Phase 9).

Each agent has a folder of its own, and every agent shares one communal
folder. This module owns them: where they are, which names may be read or
written in them, how a read survives a bad file, how a write never loses
another, and the saved versions that make a change from outside Settings
visible. Nothing else touches these files directly; the settings pages and
the daemon go through here, the pages by way of the CLI at the bottom.

    ~/.local/share/agentvoice/
      communal/rules.md, defaults.md, skills/<name>/SKILL.md, .history/
      agents/<id>/role.md, personality.md, instructions.md,
                  skills/<name>/SKILL.md, .history/
      agents/.trash/<id>-<ns>/   a removed agent, with its settings.json

`target` is an agent's folder id (`main` for the main agent, whose internal
id is "") or `communal`. `file` is one of a fixed set of names, or
`skills/<name>/SKILL.md`; never a path. An id is never a path either: it is
checked against the same pattern the settings use for agent ids.

**A symlink anywhere under these folders is refused**, wherever it points.
The folders hold what every agent is told on every turn, so a link that
leads out of them (to a file another program writes, or one that does not
exist yet) would let something outside decide what an agent reads. Refusing
all of them is simpler to reason about than judging where each one goes.

**Reading never fails a turn.** A missing file reads as empty. An oversize
one is cut to its budget and the problem published. One that cannot be read
(binary, broken UTF-8, a symlink) keeps the last good text this process saw
and says so; after a restart with no good copy it reads as empty.

**Every write through here is saved** in `.history/<file>/` (newest ten
kept). When a file's content no longer matches its newest saved version it
was changed outside Settings: the change applies -- hand editing is a
feature -- and `read()` reports it, so the page can offer Keep (`ack`) and
Revert. For an agent that runs with no permission hook (Trusted Claude,
Trusted Codex) this visibility is the only thing standing in for
enforcement; see the merged plan (planning notes, now only in the git history) section 3.5.

    python agentfs.py list|show|create|trash|restore|trash-list|write|
                      history|revert|ack|preview|export|skills|skills-folder|
                      catalog|ensure-communal|migrate ...
                      (see --help)
"""
from __future__ import annotations

import argparse
import codecs
import contextlib
import errno
import fcntl
import hashlib
import json
import os
import re
import shutil
import stat
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import paths  # noqa: E402
from runtime import _AGENT_ID, instructions_text  # noqa: E402

TEMPLATES = Path(__file__).resolve().parent / "templates"

#: The files an agent's folder holds, and each one's budget in characters,
#: counted after cleaning (merged plan, section 3.6).
AGENT_FILES = {"role.md": 300, "personality.md": 1500, "instructions.md": 2000}
COMMUNAL_FILES = {"rules.md": 1500, "defaults.md": 1500}
#: A skill's whole file. Its front matter is checked in Phase 13.
SKILL_MAX = 20_000
_SKILL = re.compile(r"skills/([a-z0-9][a-z0-9-]{0,47})/SKILL\.md")

COMMUNAL = "communal"
MAIN = "main"
HISTORY_KEEP = 10
#: Bytes read from one file. Far past every budget, so an oversize file is
#: still cut at its budget and reported, not refused, while a 2GB file
#: cannot make the idle poll read 2GB.
READ_CAP = 256 * 1024
#: Bytes accepted by one write. The page saves what is in its editor, which
#: may be over budget (the counter says so); this only stops a runaway.
WRITE_CAP = 256 * 1024
SETTINGS_CAP = 64 * 1024

_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")
_LEADING_COMMENT = re.compile(r"\A\s*<!--.*?-->", re.S)
_WHO = re.compile(r"[a-z0-9][a-z0-9-]{0,23}")
_VERSION = re.compile(r"(\d{19})-([a-z0-9][a-z0-9-]{0,23})(?:-\d+)?\.md")
_TRASHED = re.compile(r"([a-z0-9][a-z0-9-]{0,47})-(\d{19})")

#: The last text each file read well, in this process. Held so a file broken
#: by a bad save keeps telling its agent what it said before, rather than
#: silently dropping the communal rules for a turn.
_LAST_GOOD: dict[str, str] = {}


class AgentFsError(Exception):
    """Something the caller asked for that cannot be done, in words that can
    be shown. Never a crash: the CLI prints it and exits 1."""


class Conflict(AgentFsError):
    """The file changed after the caller read it. Carries the current stamp,
    so the page can offer "reload / keep mine" with the right base."""

    def __init__(self, current: str):
        super().__init__("changed since it was read")
        self.current = current


# --- names ------------------------------------------------------------------

def folder_id(persona_id: str) -> str:
    """The folder of an agent known inside the daemon by `persona_id`. The
    main agent's internal id is "", and its folder is `main`; that is the one
    translation, so old chats, grants and the hook are left as they are."""
    return persona_id or MAIN


def _valid_agent(agent_id: str) -> bool:
    # "communal" passes the settings' id pattern, and an existing agent may
    # have it; it is refused a folder here rather than re-keyed there.
    return (isinstance(agent_id, str) and bool(_AGENT_ID.fullmatch(agent_id))
            and agent_id != COMMUNAL)


def _base(target: str) -> Path:
    if target == COMMUNAL:
        return paths.COMMUNAL_DIR
    if not _valid_agent(target):
        raise AgentFsError(f"not an agent id: {target!r}")
    return paths.AGENTS_DIR / target


def _limit(target: str, file: str) -> int:
    """The budget for `file` in `target`, or AgentFsError for a name that is
    not one of the fixed set. This is what keeps `file` from being a path."""
    fixed = COMMUNAL_FILES if target == COMMUNAL else AGENT_FILES
    if file in fixed:
        return fixed[file]
    if isinstance(file, str) and _SKILL.fullmatch(file):
        return SKILL_MAX
    raise AgentFsError(f"not a file this folder holds: {file!r}")


def _no_link(path: Path) -> None:
    """Refuse `path` if it is a symlink (dangling ones included). Missing,
    or under something that is not a directory, is fine: nothing is there.
    Any other failure to look is a refusal, not a crash."""
    try:
        if stat.S_ISLNK(os.lstat(path).st_mode):
            raise AgentFsError(f"{path.name} is a symlink, which is refused here")
    except (FileNotFoundError, NotADirectoryError):
        pass
    except OSError as e:
        raise AgentFsError(f"{path.name} cannot be checked ({e.strerror})") from None


def _forget_places(agent: str, journal: list | None = None) -> list[dict]:
    """Take `agent` off every note's list of readers (notes.forget_agent),
    the lock held: it goes, or its id is about to be another agent's. The
    places it had; `journal` is given the change records as they were, for
    _take_back. Raises when it cannot be done: then nothing goes and no
    folder is made."""
    import notes
    try:
        return notes._forget_locked(agent, journal)
    except Exception as e:      # noqa: BLE001 -- also this class, imported twice when run as a script
        raise AgentFsError(f"{agent} could not be taken off the notes shared with it ({e}), "
                           "so nothing was changed") from None


def _new_folder(target: str) -> None:
    """Before a folder is made for an agent other than main: an id with no
    folder may have been an earlier agent's, and whoever has it now gets none
    of the notes shared with that one. Every place that makes one passes
    here, the lock held. An application agent may have been given notes
    before its first folder: approved, the id is its own, and they stay."""
    if target in (MAIN, COMMUNAL) or os.path.lexists(_base(target)) or _same_app(target):
        return
    if _approval(target) is None and _is_reader(target):
        raise AgentFsError(f"notes are shared with {target}, and whether it is the same agent "
                           "cannot be told while the settings cannot be read, so no folder was made")
    _forget_places(target)


def _is_reader(agent: str) -> bool:
    import notes
    meta = notes._load_meta(notes.notes_dir(notes.SHARED))
    return meta is None or any(agent in e["readers"] for e in meta.values())


def _resolve(target: str, file: str, create: bool = False) -> tuple[Path, int]:
    """The path of `file` in `target`, with every directory on the way
    checked for symlinks, and made (0700) when `create`."""
    limit = _limit(target, file)
    base = _base(target)
    if create:
        _new_folder(target)
    # From agents/ (or communal/) down. The data folder above them is the
    # user's to arrange, and may itself be a link to another disk.
    chain = [base] if target == COMMUNAL else [paths.AGENTS_DIR, base]
    rel = Path(file)
    for part in rel.parts[:-1]:
        chain.append(chain[-1] / part)
    for d in chain:
        _no_link(d)
        if create:
            paths.private_dir(d)
            _no_link(d)
    path = base / rel
    _no_link(path)
    return path, limit


def _key(target: str, file: str) -> str:
    return f"{target}/{file}"


# --- reading -----------------------------------------------------------------

def clean(text: str) -> str:
    """Text as an agent is told it and a counter counts it: the same rules
    as runtime.instructions_text, plus the starter comment taken off."""
    text = text.lstrip("﻿").replace("\r\n", "\n").replace("\r", "\n")
    text = _CONTROL.sub("", text.replace("\t", " "))
    while True:
        m = _LEADING_COMMENT.match(text)
        if not m:
            break
        text = text[m.end():]
    return text.strip()


def _read_bytes(path: Path) -> tuple[bytes, bool]:
    """At most READ_CAP bytes of a regular file, and whether there was more.
    Opened without following a symlink."""
    # O_NONBLOCK so a FIFO dropped in place of a file cannot hold the idle
    # poll forever waiting for a writer; it is refused by the type check.
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK)
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise AgentFsError(f"{path.name} is not a regular file")
        with os.fdopen(fd, "rb", closefd=False) as f:
            data = f.read(READ_CAP + 1)
    finally:
        os.close(fd)
    return data[:READ_CAP], len(data) > READ_CAP


def _decode(data: bytes, more: bool) -> str:
    """UTF-8 or AgentFsError. A file cut at READ_CAP may end inside a
    character; that tail is dropped rather than read as corruption."""
    if b"\x00" in data:
        raise AgentFsError("it holds binary data")
    try:
        if more:
            return codecs.getincrementaldecoder("utf-8")().decode(data, final=False)
        return data.decode("utf-8")
    except UnicodeDecodeError:
        raise AgentFsError("it is not UTF-8 text") from None


def _bytes_or_none(path: Path) -> tuple[bytes, bool] | None:
    try:
        return _read_bytes(path)
    except (FileNotFoundError, NotADirectoryError):
        return None
    except OSError as e:
        if e.errno == 40:  # ELOOP: O_NOFOLLOW met a symlink
            raise AgentFsError(f"{path.name} is a symlink, which is refused here") from None
        raise AgentFsError(f"{path.name} could not be opened ({e.strerror})") from None


def _raw_text(path: Path) -> str | None:
    """The file's text as written (uncleaned), None when it is missing."""
    got = _bytes_or_none(path)
    return None if got is None else _decode(*got)


def _stamp_of(path: Path) -> str:
    """The revision token a read hands out and a write's `base` is checked
    against: the content's hash and its size, from the bytes, so it is the
    same whether or not the file can be read as text, and two large files
    that share their first READ_CAP bytes still differ. "missing" when
    there is no file."""
    got = _bytes_or_none(path)
    return "missing" if got is None else _stamp_from(got[0], path)


def _stamp_from(data: bytes, path: Path | None = None, size: int | None = None) -> str:
    if size is None:
        try:
            size = os.lstat(path).st_size if path is not None else len(data)
        except OSError:
            size = len(data)
    return f"{hashlib.sha256(data[:READ_CAP]).hexdigest()[:16]}-{size}"


def read_file(target: str, file: str) -> dict:
    """One file as an agent would be told it. Never raises for a bad file:
    the problem is in `problem`, and `text` is what to use."""
    # `full` is the file's own text, uncut by the budget: what an editor
    # shows, so that saving it never drops the end of a file it did not
    # display (Phase 12 review). `text` is what the agent is told.
    out = {"name": file, "limit": 0, "text": "", "full": "", "chars": 0, "exists": False,
           "problem": "", "changed_outside": False, "stamp": "missing", "partial": False}
    out["limit"] = _limit(target, file)
    key = _key(target, file)
    try:
        path, limit = _resolve(target, file)
        got = _bytes_or_none(path)
        if got is not None:
            # From the very bytes the text comes from, so a save between
            # reading and stamping cannot pair this text with that stamp.
            out["stamp"] = _stamp_from(got[0], path)
            # Only READ_CAP of it was read: an editor must not save that
            # part back over the whole (Codex review of M6, pass 2).
            out["partial"] = bool(got[1])
        raw = None if got is None else _decode(*got)
    except AgentFsError as e:
        good = _LAST_GOOD.get(key)
        out.update(exists=True, text=good or "", full=good or "", chars=len(good or ""),
                   changed_outside=True,
                   problem=f"{file} could not be read: {e}; "
                           + ("using the last good copy" if good is not None
                              else "it is ignored"))
        return out
    if raw is None:
        _LAST_GOOD.pop(key, None)
        newest = _newest_saved(target, file)
        out["changed_outside"] = bool(newest)   # deleted by hand
        return out
    text = clean(raw)
    out["full"] = text
    if len(text) > limit:
        out["problem"] = (f"{file} is longer than {limit} characters; "
                          f"the end is ignored")
        text = text[:limit].rstrip()
    _LAST_GOOD[key] = text
    out.update(exists=True, text=text, chars=len(text),
               changed_outside=raw != _newest_saved(target, file))
    return out


def _skill_files(target: str) -> list[str]:
    base = _base(target) / "skills"
    try:
        _no_link(_base(target))
        _no_link(base)
        names = sorted(e.name for e in os.scandir(base) if e.is_dir(follow_symlinks=False))
    except (OSError, AgentFsError):
        return []
    return [f"skills/{n}/SKILL.md" for n in names
            if _SKILL.fullmatch(f"skills/{n}/SKILL.md")]


def read(target: str) -> dict:
    """Everything in one folder: each file as read_file gives it, the skills
    present, the problems and the files changed outside Settings."""
    base = _base(target)
    fixed = COMMUNAL_FILES if target == COMMUNAL else AGENT_FILES
    files = {}
    for name in [*fixed, *_skill_files(target)]:
        files[name] = read_file(target, name)
    exists = False
    try:
        exists = stat.S_ISDIR(os.lstat(base).st_mode)
    except OSError:
        pass
    return {
        "target": target,
        "exists": exists,
        "path": str(base),
        "files": files,
        "skills": [n.split("/")[1] for n in files if n.startswith("skills/")],
        "problems": [f["problem"] for f in files.values() if f["problem"]],
        "changed_outside": [n for n, f in files.items() if f["changed_outside"]],
    }


def targets() -> list[str]:
    """Every folder present: communal first, then the agents by id."""
    out = []
    # A folder replaced by a symlink is listed too, rather than dropped: its
    # reads are then refused one by one, each keeping its last good text and
    # saying why, instead of the folder quietly vanishing -- which fell an
    # agent back to the old setting and dropped the communal rules.
    try:
        mode = os.lstat(paths.COMMUNAL_DIR).st_mode
        if stat.S_ISDIR(mode) or stat.S_ISLNK(mode):
            out.append(COMMUNAL)
    except OSError:
        pass
    try:
        _no_link(paths.AGENTS_DIR)
        out += sorted(e.name for e in os.scandir(paths.AGENTS_DIR)
                      if (e.is_dir(follow_symlinks=False) or e.is_symlink())
                      and _valid_agent(e.name))
    except (OSError, AgentFsError):
        pass
    return out


def summary() -> dict:
    """What the daemon publishes and logs: sizes, problems and notices per
    folder. Sizes only, never the text. One folder that cannot be read is
    reported as its problem; it does not take the others with it."""
    return snapshot()[0]


def snapshot() -> tuple[dict, dict[str, dict[str, str]]]:
    """summary(), and every folder's text as its agents are to be told it,
    from one read of every folder. The daemon takes both when a stamp moves:
    the sizes to publish, the text to build its agents' prompts from.

    The texts are {target: {file: text}} and hold only files that exist (a
    broken one included, as its last good text or empty), so a missing file
    is a missing key: instructions_for falls back to the old setting, and a
    prompt part with no file is simply empty."""
    out, said = {}, {}
    for t in targets():
        try:
            r = read(t)
        except (OSError, AgentFsError) as e:
            out[t] = {"files": {}, "problems": [f"{t} cannot be read: {e}"],
                      "changed_outside": []}
            continue
        out[t] = {
            # The stamp too (a hash and a size, never text), so a second hand
            # edit of the same length still changes what the pages watch.
            "files": {n: {"chars": f["chars"], "limit": f["limit"],
                          "exists": f["exists"], "stamp": f["stamp"]}
                      for n, f in r["files"].items()},
            "problems": r["problems"],
            "changed_outside": r["changed_outside"],
        }
        said[t] = {n: f["text"] for n, f in r["files"].items()
                   if f["exists"] and not _SKILL.fullmatch(n)}
        # Skills whole, and only those whose folder can be given (Phase 13).
        said[t].update(_skill_texts(t, r["files"]))
    return out, said


def instructions_for(persona_id: str, legacy) -> str:
    """The standing instructions of the agent known inside the daemon by
    `persona_id` ("" for the main agent).

    Its folder's `instructions.md` is the truth whenever it exists, **even
    when it is empty**: an instruction cleared on purpose stays cleared, and
    never comes back from the old setting. Only when the file is missing is
    `legacy` -- `agentInstructions`, or the entry's `instructions` -- read,
    cleaned as it always was. That fallback is for one release (merged plan,
    Phase 10): migration copies the setting into the file, and an older build
    going back still finds the setting where it was."""
    target = folder_id(persona_id)
    try:
        if _valid_agent(target):
            got = read_file(target, "instructions.md")
            if got["exists"]:
                return got["text"]
    except (OSError, AgentFsError):
        pass
    return instructions_text(legacy)


def stamp() -> tuple:
    """Every tracked file's and history folder's (path, mtime, size, inode),
    for the daemon to notice a hand edit without reading any text."""
    seen = []
    for t in targets():
        base = _base(t)
        fixed = COMMUNAL_FILES if t == COMMUNAL else AGENT_FILES
        for name in [*fixed, *_skill_files(t)]:
            for p in (base / name, base / ".history" / name):
                try:
                    st = os.lstat(p)
                    seen.append((str(p), st.st_mtime_ns, st.st_size, st.st_ino))
                except OSError:
                    seen.append((str(p), 0, -1, 0))
        # Everything else in skills/ too (Phase 13): a script beside a
        # SKILL.md is copied into a Claude agent's plugin folder, so editing
        # it has to be noticed as an edit of the SKILL.md is.
        skills_root = base / "skills"
        count = 0
        try:
            _no_link(base)
            _no_link(skills_root)
            walk = os.walk(skills_root, followlinks=False)
            for d, dirs, names in walk:
                dirs[:] = sorted(x for x in dirs if not x.startswith("."))
                for n in [".", *sorted(names)]:
                    p = Path(d) / n if n != "." else Path(d)
                    try:
                        st = os.lstat(p)
                    except OSError:
                        continue
                    seen.append((str(p), st.st_mtime_ns, st.st_size, st.st_ino))
                    count += 1
                if count > 2000:
                    break
        except (OSError, AgentFsError):
            pass
    return tuple(seen)


def file_stamp(target: str, file: str) -> str:
    """The stamp a write's `base` is compared with (see _stamp_of)."""
    path, _ = _resolve(target, file)
    return _stamp_of(path)


# --- writing -----------------------------------------------------------------

@contextlib.contextmanager
def _locked(block: bool = True):
    """One lock for every folder, the pattern chats.py uses: writes are
    rare and small, and one lock cannot be taken in the wrong order.
    `block` False raises BlockingIOError at once when somebody holds it
    (the daemon's poll, which would rather look again next time: M12)."""
    paths.private_dir(paths.DATA_DIR)
    try:
        fd = os.open(paths.DATA_DIR / ".agentfs.lock",
                     os.O_WRONLY | os.O_CREAT | os.O_CLOEXEC | os.O_NOFOLLOW
                     | os.O_NONBLOCK, 0o600)
    except OSError as e:
        raise AgentFsError(f"the lock file cannot be opened ({e.strerror})") from None
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise AgentFsError("the lock file is not a regular file")
        fcntl.flock(fd, fcntl.LOCK_EX if block else fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield
    finally:
        os.close(fd)


def _atomic_write(path: Path, data: bytes, exclusive: bool = False) -> None:
    """Into place by rename, so a reader never sees half a file; fsynced, so
    a crash leaves the old file or the new one.

    `exclusive` publishes only if nothing is at `path` yet, by hard link,
    which fails rather than replaces: the lock keeps out other writers
    through here, but not a person's editor, which may create the file
    between the check and the rename. Conflict("present") if it did."""
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{os.urandom(4).hex()}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
                 | os.O_CLOEXEC, 0o600)
    try:
        try:
            with os.fdopen(fd, "wb", closefd=False) as f:
                f.write(data)
                f.flush()
                os.fsync(f.fileno())
        finally:
            os.close(fd)
        if exclusive:
            try:
                os.link(tmp, path, follow_symlinks=False)
            except FileExistsError:
                raise Conflict(_stamp_of(path)) from None
            os.unlink(tmp)
        else:
            os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise
    # The rename itself, made durable: without it a crash can lose a save
    # the caller was told succeeded.
    with contextlib.suppress(OSError):
        dfd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
        try:
            os.fsync(dfd)
        finally:
            os.close(dfd)


def _history_dir(target: str, file: str, create: bool = False) -> Path:
    _limit(target, file)                 # a name from the fixed set, never a path
    base = _base(target)
    d = base / ".history" / file
    chain = ([] if target == COMMUNAL else [paths.AGENTS_DIR]) + [base, base / ".history"]
    if create:
        _new_folder(target)
    for part in Path(file).parts:
        chain.append(chain[-1] / part)
    for c in chain:
        _no_link(c)
        if create:
            paths.private_dir(c)
    return d


def _versions(target: str, file: str) -> list[Path]:
    """Saved versions, newest first."""
    try:
        d = _history_dir(target, file)
        found = [Path(e.path) for e in os.scandir(d)
                 if e.is_file(follow_symlinks=False) and _VERSION.fullmatch(e.name)]
    except (OSError, AgentFsError):
        return []
    return sorted(found, key=lambda p: p.name, reverse=True)


def _newest_saved(target: str, file: str) -> str | None:
    for v in _versions(target, file):
        try:
            return _decode(*_read_bytes(v))
        except (OSError, AgentFsError):
            continue
    return None


def _save_version(target: str, file: str, text: str, who: str) -> Path:
    """Save `text` as the newest version and return its path. Pruning is
    left to _prune, after the live file is in place, so a failed save can
    take its version back out without having lost an older one."""
    d = _history_dir(target, file, create=True)
    name = f"{time.time_ns():019d}-{who}.md"
    n = 1
    while os.path.lexists(d / name):
        name = f"{time.time_ns():019d}-{who}-{n}.md"
        n += 1
    _atomic_write(d / name, text.encode("utf-8"))
    return d / name


def _prune(target: str, file: str) -> None:
    for old in _versions(target, file)[HISTORY_KEEP:]:
        with contextlib.suppress(OSError):
            old.unlink()


def write(target: str, file: str, text: str, base: str | None = None,
          who: str = "settings") -> str:
    """Write `file` in `target` and save the version. Returns the new stamp.

    With `base`, the write happens only if the file still has that stamp;
    otherwise Conflict, carrying the current one. Without it the last write
    wins, and the one it replaced is still in the history."""
    with _locked():
        return _write_locked(target, file, text, base, who)


def _write_locked(target: str, file: str, text: str, base: str | None,
                  who: str) -> str:
    """write(), with the lock already held.

    The version is saved first and the live file second; if the live write
    fails, the version is taken back out. Either both change or neither
    does, so a failed save never shows as "changed outside Settings"."""
    if not isinstance(text, str):
        raise AgentFsError("text must be a string")
    if "\x00" in text:
        raise AgentFsError("text holds a NUL character")
    data = text.encode("utf-8")
    if len(data) > WRITE_CAP:
        raise AgentFsError(f"{file} is larger than {WRITE_CAP // 1024} KB")
    if not _WHO.fullmatch(who):
        raise AgentFsError(f"not a name for who wrote it: {who!r}")
    # The base is checked before any folder is made: a refused save must
    # leave nothing behind -- above all not an empty folder where an agent
    # was just moved to the trash, which would block its Undo.
    path, _ = _resolve(target, file)
    current = _stamp_of(path)
    if base is not None and base != current:
        raise Conflict(current)
    path, _ = _resolve(target, file, create=True)
    version = _save_version(target, file, text, who)
    try:
        _atomic_write(path, data, exclusive=(base == "missing"))
    except BaseException:
        with contextlib.suppress(OSError):
            version.unlink()
        raise
    _prune(target, file)
    return _stamp_from(data, size=len(data))


def history(target: str, file: str) -> list[dict]:
    _limit(target, file)       # raised here: _versions() swallows errors
    out = []
    for v in _versions(target, file):
        m = _VERSION.fullmatch(v.name)
        try:
            chars = len(clean(_decode(*_read_bytes(v))))
        except (OSError, AgentFsError):
            chars = -1
        out.append({"version": v.name, "at": int(m.group(1)) / 1e9,
                    "who": m.group(2), "chars": chars})
    return out


#: Lines of a diff shown at most (phase M15); the rest is counted.
DIFF_LINES = 400


def diff_lines(old: str, new: str, old_name: str = "before", new_name: str = "after") -> list[str]:
    """A unified diff of two texts, as lines, at most DIFF_LINES of them
    with a last line counting the rest. The texts are files anyone may
    edit: the page draws these as plain text."""
    import difflib
    out = list(difflib.unified_diff(old.splitlines(), new.splitlines(),
                                    old_name, new_name, lineterm="", n=2))
    if len(out) > DIFF_LINES:
        out = out[:DIFF_LINES] + [f"… and {len(out) - DIFF_LINES} more lines"]
    return out


def version(target: str, file: str, name: str) -> dict:
    """One saved version of `file` (phase M15, History beside the Rules and
    Defaults editors): its text, and a diff from it to what the file holds
    now -- what Restore would change, read backwards. Reads only."""
    _limit(target, file)
    if not _VERSION.fullmatch(name or ""):
        raise AgentFsError(f"not a version: {name!r}")
    chosen = next((v for v in _versions(target, file) if v.name == name), None)
    if chosen is None:
        raise AgentFsError(f"{file} has no version {name}")
    try:
        text = _decode(*_read_bytes(chosen))
    except OSError as e:
        raise AgentFsError(f"that version cannot be read ({e.strerror})") from None
    path, _ = _resolve(target, file)
    now = _raw_text(path)
    m = _VERSION.fullmatch(name)
    return {"version": name, "at": int(m.group(1)) / 1e9, "who": m.group(2),
            "text": text, "chars": len(clean(text)), "current_exists": now is not None,
            "same": (now or "") == text,
            "diff": diff_lines(text, now or "", f"{file} ({name[:19]})", f"{file} now")}


def revert(target: str, file: str, version: str | None = None,
           base: str | None = None) -> str:
    """Put a saved version back (the newest when none is named): the undo
    for a change made outside Settings. Returns the new stamp."""
    _limit(target, file)
    if version is not None and not _VERSION.fullmatch(version or ""):
        raise AgentFsError(f"not a version: {version!r}")
    # Chosen under the lock, so a save or a prune between choosing and
    # writing cannot change what "the newest" means.
    with _locked():
        versions = _versions(target, file)
        if version is None:
            if not versions:
                raise AgentFsError(f"{file} has no saved version to go back to")
            chosen = versions[0]
        else:
            chosen = next((v for v in versions if v.name == version), None)
            if chosen is None:
                raise AgentFsError(f"{file} has no version {version}")
        try:
            text = _decode(*_read_bytes(chosen))
        except OSError as e:
            raise AgentFsError(f"that version cannot be read ({e.strerror})") from None
        # With `base`, only if the file is still what the person looked at
        # when they chose Revert.
        return _write_locked(target, file, text, base, "revert")


def ack(target: str, file: str, base: str | None = None) -> None:
    """Keep a change made outside Settings: save what is there now as the
    newest version, so it no longer reads as changed outside. With `base`,
    only if the file is still the one the person was shown; keeping a
    deletion saves an empty version."""
    with _locked():
        path, _ = _resolve(target, file)
        # One read for the comparison and the saved copy, so a hand save in
        # between is never recorded as kept unseen (Phase 13 review).
        got = _bytes_or_none(path)
        now = "missing" if got is None else _stamp_from(got[0], path)
        if base is not None and now != base:
            raise Conflict(now)
        raw = None if got is None else _decode(*got)
        _save_version(target, file, raw or "", "you")
        _prune(target, file)


# --- folders -----------------------------------------------------------------

def _templates(kind: str) -> dict[str, str]:
    d = TEMPLATES / kind
    names = AGENT_FILES if kind == "agent" else COMMUNAL_FILES
    out = {}
    for name in names:
        try:
            out[name] = (d / name).read_text(encoding="utf-8")
        except OSError:
            out[name] = ""
    return out


#: The Personality tab offers starters for an empty box (phase M6, item 10): one
#: folder per file, `templates/<kind>/<id>.md`, whose first line is a
#: comment holding the label and whose rest is the text put in the box.
STARTER_KINDS = {"role": "role.md", "personality": "personality.md",
                 "instructions": "instructions.md"}
_STARTER_LABEL = re.compile(r"\A<!--\s*(.*?)\s*-->[ \t]*\n?", re.S)


def starters() -> dict[str, list[dict]]:
    """{kind: [{"id", "label", "text"}]} for the starter templates, sorted
    by id. A starter that is unreadable, unlabelled or over its file's budget
    is left out rather than offered and then refused on save."""
    out: dict[str, list[dict]] = {}
    for kind, file in STARTER_KINDS.items():
        items = []
        try:
            names = sorted(p for p in (TEMPLATES / kind).glob("*.md") if p.is_file())
        except OSError:
            names = []
        for p in names:
            try:
                raw = p.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError):
                continue
            m = _STARTER_LABEL.match(raw)
            text = clean(raw[m.end():]) if m else ""
            if not m or not m.group(1) or not text or len(text) > AGENT_FILES[file]:
                continue
            items.append({"id": p.stem, "label": m.group(1), "text": text})
        out[kind] = items
    return out


def _traits_cli(a) -> int:
    """`agents traits get ID | set ID [--base S] | apply` (phase M6). Choices
    and text arrive on stdin as one JSON line, never as arguments."""
    import traits

    def stdin_json() -> dict:
        raw = sys.stdin.buffer.readline(6 * WRITE_CAP + 2)
        try:
            d = json.loads(raw.decode("utf-8") or "{}")
        except (UnicodeDecodeError, ValueError):
            raise AgentFsError("stdin is not one line of JSON") from None
        if not isinstance(d, dict):
            raise AgentFsError("stdin must hold a JSON object")
        return d

    def choices(d: dict) -> dict:
        try:
            return traits.check(d.get("traits", {}))
        except ValueError as e:
            raise AgentFsError(str(e)) from None

    if a.action == "apply":
        d = stdin_json()
        text = d.get("text", "")
        if not isinstance(text, str):
            raise AgentFsError("text must be a string")
        new = traits.apply(text, choices(d))
        _print({"text": new, **traits.parse(new), "chars": len(clean(new))}, True, "")
        return 0
    if not a.id:
        raise AgentFsError("which agent? agents traits get|set ID")
    if a.id == COMMUNAL:
        raise AgentFsError("the communal folder has no personality")
    path, _ = _resolve(a.id, "personality.md")
    got = _bytes_or_none(path)
    if got is not None and got[1] and a.action == "set":
        # Read only up to READ_CAP: writing that back would drop the rest
        # of a file nobody has seen (Codex review of M6).
        raise AgentFsError("personality.md is too large to rewrite safely; shorten it by hand")
    raw = "" if got is None else _decode(*got)
    # A whole read's own size, not the file's a moment later: an append in
    # between must not produce a stamp that matches the longer file (Codex
    # review of M6, pass 2).
    stamp = ("missing" if got is None else
             _stamp_from(got[0], path) if got[1] else _stamp_from(got[0], size=len(got[0])))
    if a.action == "get":
        v = {**traits.parse(raw), "stamp": stamp}
        _print(v, a.json, line_of(v))
        return 0
    new = traits.apply(raw, choices(stdin_json()))
    # On the stamp the caller read, or on the one just read when it gave
    # none: a hand edit between this read and the write is never lost.
    print(write(a.id, "personality.md", new, base=a.base or stamp))
    return 0


def line_of(parsed: dict) -> str:
    import traits
    return traits.line(parsed["traits"], parsed["unknown"]) or "no traits"


def create(agent_id: str) -> list[str]:
    """A new agent's folder from the template. Refused when it exists."""
    if agent_id == COMMUNAL:
        raise AgentFsError("an agent whose id is 'communal' cannot have a folder: "
                           "that name is the shared folder's; give it another id")
    base = _base(agent_id)
    with _locked():
        _no_link(paths.AGENTS_DIR)
        if os.path.lexists(base):
            raise AgentFsError(f"a folder for {agent_id} already exists")
        stage = _fresh_folder(agent_id)
        try:
            _new_folder(agent_id)
            os.rename(stage, base)
        except BaseException:
            shutil.rmtree(stage, ignore_errors=True)
            raise
    return list(_templates("agent"))


def _fresh_folder(agent_id: str) -> Path:
    """A new agent's folder from the template, made whole beside its place
    under a name no agent can have, the lock held: a rename puts it there,
    and a disk that fills on the way leaves no half of one. Each file has its
    first version, as write() saves it."""
    _no_link(paths.AGENTS_DIR)
    paths.private_dir(paths.AGENTS_DIR)
    stage = paths.AGENTS_DIR / f".new-{agent_id}-{time.time_ns():019d}"
    try:
        stage.mkdir(mode=0o700)
        for name, text in _templates("agent").items():
            data = text.encode("utf-8")
            kept = stage / ".history" / name
            for d in (stage / ".history", kept):
                paths.private_dir(d)
            _atomic_write(kept / f"{time.time_ns():019d}-template.md", data)
            _atomic_write(stage / name, data)
    except BaseException:
        shutil.rmtree(stage, ignore_errors=True)
        raise
    return stage


def ensure_communal() -> list[str]:
    """The communal folder's files from the template, each only if missing.
    Safe to call on every start (Phase 10 does)."""
    made = []
    with _locked():
        for name, text in _templates("communal").items():
            path, _ = _resolve(COMMUNAL, name)
            if not os.path.lexists(path):
                _write_locked(COMMUNAL, name, text, "missing", "template")
                made.append(name)
    return made


def _trash_dir(create: bool = False) -> Path:
    """agents/.trash, checked for links before anything is made or chmod'd
    through it."""
    _no_link(paths.AGENTS_DIR)
    if create:
        paths.private_dir(paths.AGENTS_DIR)
        _no_link(paths.AGENTS_DIR)
    d = paths.AGENTS_DIR / ".trash"
    _no_link(d)
    if create:
        paths.private_dir(d)
    return d


def _sidecar(tdir: Path, name: str) -> Path:
    """Where a trashed agent's settings entry is kept: beside its folder,
    never inside it, so nothing the folder held is overwritten."""
    return tdir / f"{name}.settings.json"


def _places_file(tdir: Path, name: str) -> Path:
    """Where the notes shared with a trashed agent are listed (names, revs
    and hashes, never text), so restoring it gives them back."""
    return tdir / f"{name}.readers.json"


def _saved_places(tdir: Path, name: str) -> list | None:
    """What _places_file holds; [] when there is none, None when it cannot
    be read: then nothing is given back, the person is told and it is kept."""
    try:
        got = json.loads(_decode(*_read_bytes(_places_file(tdir, name))))
    except FileNotFoundError:
        return []
    except (OSError, ValueError, AgentFsError):
        return None
    return got if isinstance(got, list) and all(
        isinstance(p, dict) and isinstance(p.get("name"), str) for p in got) else None


#: What trash() keeps of an application agent's approval, in the settings
#: file beside its folder.
APPROVAL = "approval"


def _approval(agent_id: str) -> str | None:
    """What is approved under this id for an application agent, as a digest:
    holding now or not, since one that lapsed can hold again. "" when
    nothing is; None when it cannot be told."""
    from runtime import Config
    cfg = Config()
    if not cfg.settings_readable():
        return None
    if not isinstance(cfg._values.get("appAgentApprovals", []), list):
        return None
    if agent_id not in cfg._approval_ids():
        return ""
    # Which approval it is, not how the agent is set up since: its model or
    # level changes in the same entry.
    mine = [[e.get("at"), e.get("fingerprint")] for e in cfg._values["appAgentApprovals"]
            if isinstance(e, dict) and e.get("id") == agent_id]
    return hashlib.sha256(json.dumps(mine, sort_keys=True).encode()).hexdigest()


def _not_another_apps(agent_id: str, entry: dict) -> None:
    """Refuse to put a folder back under an id an application agent has been
    approved with since: it would get the folder, and the notes shared with
    whoever had it. Its own folder, trashed under the same approval, is its."""
    kept, now = entry.pop(APPROVAL, ""), _approval(agent_id)
    if kept and now is not None and now != kept:
        raise AgentFsError(f"it was the application agent {agent_id}'s, whose approval was taken back "
                           "since, so it is not put back: its folder and notes stay whole in "
                           f"{_trash_dir()}, to copy from by hand")
    if now is None or now != kept:
        raise AgentFsError(f"{agent_id} is an application agent's id now, or the settings that "
                           "say so cannot be read: it would get this one's folder and the "
                           f"notes shared with it. Run `agentvoice app revoke {agent_id}` first")


def _same_app(agent_id: str, kept: str | None = None) -> bool:
    """Whether the id is an application agent's and no voice agent's; with
    `kept`, under the very approval its folder was trashed with. Then the
    notes shared with the id now were shared with it. Cannot tell: no."""
    now = _approval(agent_id)
    if not now or (kept is not None and kept != now):
        return False
    from runtime import Config
    cfg = Config()
    return isinstance(cfg._values.get("voiceAgents", []), list) and \
        agent_id not in {a["id"] for a in cfg.all_agents()}


def _give_back(agent: str, places: list, said: list | None) -> None:
    """Raises when the lists cannot be saved. `said` is given a line naming
    the notes it does not read again."""
    import notes
    try:
        left = notes._give_back_locked(agent, places)
        if left and said is not None:
            said.append(f"{agent} does not read these notes again, because they or their readers "
                        f"changed since: {', '.join(left)}. Share them with it again if it should")
    except Exception as e:      # noqa: BLE001 -- as in _forget_places
        raise AgentFsError(f"the notes shared with {agent} could not be given back ({e})") from None


def _take_back(agent: str, places: list, journal: list, why) -> None:
    """Undo _forget_places, after what it was for failed (`why`): every
    record exactly as it was. Raises when the lists cannot be saved (the disk
    is full still), and names the notes: nothing else remembers them."""
    import notes
    import transfer
    failed = transfer.put_back(journal)
    aside = [data for p, data in journal if p in failed and isinstance(data, Path)]
    if any(p.name == notes.META for p in failed):
        raise AgentFsError(f"{why}; and {agent} no longer reads these notes, which could not be "
                           "shared with it again: " + ", ".join(p["name"] for p in places)
                           if places else f"{why}; and the record of who reads the shared notes could "
                           f"not be put back; it is kept as {aside[0] if aside else 'it is'}") from None
    if failed:
        raise AgentFsError(f"{why}; and some earlier changes to its notes can no longer be "
                           "undone") from None


def trash(agent_id: str, settings_json: str) -> str:
    """Move an agent's folder to the trash with its settings entry beside
    it, so `restore` can put the agent back whole. Returns the trash name.
    Works with no folder too: the settings entry alone is worth keeping.
    The agent is taken off every note shared with it, and which they were is
    kept beside the entry; when that cannot be done nothing moves.

    The entry is written first and the folder moved second; if the move
    fails the entry is taken back out, so the trash never holds half."""
    entry = _entry_of(agent_id, settings_json)
    with _locked():
        return _trash_locked(agent_id, entry)


def _entry_of(agent_id: str, settings_json: str) -> dict:
    if not _valid_agent(agent_id) or agent_id == MAIN:
        raise AgentFsError(f"{agent_id!r} cannot be moved to the trash")
    if len(settings_json.encode("utf-8")) > SETTINGS_CAP:
        raise AgentFsError("the settings entry is too large")
    try:
        entry = json.loads(settings_json) if settings_json.strip() else {}
    except ValueError:
        raise AgentFsError("the settings entry is not JSON") from None
    if not isinstance(entry, dict):
        raise AgentFsError("the settings entry must be a JSON object")
    return entry


def _trash_locked(agent_id: str, entry: dict, undo: list | None = None) -> str:
    """trash(), the lock held. `undo` is given a function that takes it all
    back, for what comes next in the same change and fails (`why`): the
    folder, the entries beside it, and every record as it was."""
    tdir = _trash_dir(create=True)
    name = f"{agent_id}-{time.time_ns():019d}"
    dest = tdir / name
    side = _sidecar(tdir, name)
    if os.path.lexists(dest) or os.path.lexists(side):
        raise AgentFsError("a trash entry with that name exists; try again")
    src = _base(agent_id)
    _no_link(src)
    journal: list = []
    places: list = []
    entry = {k: v for k, v in entry.items() if k != APPROVAL}       # said here, never by the caller
    approval = _approval(agent_id)
    if approval:
        entry[APPROVAL] = approval
    had = os.path.lexists(src)

    def back(why) -> None:
        if os.path.lexists(dest):
            try:
                os.rename(dest, src) if had else os.rmdir(dest)
            except OSError as e:
                raise AgentFsError(f"{why}; and it could not be put back ({e.strerror}): its folder "
                                   f"and settings are whole in the trash, as {name}; restore it "
                                   "from there") from None
        for f in (side, _places_file(tdir, name)):
            with contextlib.suppress(OSError):
                f.unlink()
        _take_back(agent_id, places, journal, why)
    try:
        # Before anything is taken away: a full disk is found out here.
        _atomic_write(side, json.dumps(entry, ensure_ascii=False).encode("utf-8"))
        # An id with no folder may be on the lists as an earlier agent's
        # (_new_folder): taken off, and not kept as this one's.
        own = had or _same_app(agent_id)
        places += _forget_places(agent_id, journal)
        if places and own:
            _atomic_write(_places_file(tdir, name), json.dumps(places).encode("utf-8"))
        if had:
            os.rename(src, dest)
        else:
            paths.private_dir(dest)
    except BaseException as e:
        back(e)
        raise
    if undo is not None:
        undo.append(back)
    return name


def restore(name: str, said: list | None = None) -> dict:
    """Put a trashed agent's folder back and return its settings entry.
    `said` is given what the person should be told of it.

    An entry whose settings cannot be read is left in the trash, untouched,
    rather than restored as an agent with no settings: try again after
    fixing the file, or remove it by hand."""
    m = _TRASHED.fullmatch(name or "")
    if not m or not _valid_agent(m.group(1)):
        raise AgentFsError(f"not a trash entry: {name!r}")
    agent_id = m.group(1)
    with _locked():
        now = _current_entry(agent_id)
        if now is not None:
            # The very one in the trash is the settings not saved yet since.
            kept = _saved_entry(_trash_dir(), name)
            kept.pop(APPROVAL, None)
            if {**now, "id": agent_id} != {**kept, "id": agent_id}:
                raise AgentFsError(f"there is an agent with the id {agent_id} now: it would get this "
                                   "one's folder and the notes shared with it. Remove that agent "
                                   "first; if it is this one, just changed, try again in a moment")
        return _restore_locked(name, agent_id, said=said)


class _HalfRestored(AgentFsError):
    """The folder is back, its settings and notes are not."""


def _saved_entry(tdir: Path, name: str) -> dict:
    """The settings entry kept beside the trashed folder `name`."""
    src = tdir / name
    _no_link(src)
    if not os.path.isdir(src):
        raise AgentFsError(f"nothing in the trash called {name}")
    try:
        entry = json.loads(_decode(*_read_bytes(_sidecar(tdir, name))))
    except (OSError, ValueError, AgentFsError):
        raise AgentFsError(f"the settings saved with {name} cannot be read; "
                           f"it is left in the trash") from None
    if not isinstance(entry, dict):
        raise AgentFsError(f"the settings saved with {name} are not an object; "
                           f"it is left in the trash")
    return entry


def _restore_locked(name: str, agent_id: str, since: list = (), said: list | None = None) -> dict:
    """restore(), the lock held. All of it or none: notes that cannot be
    given back leave the folder, and the list of them, in the trash. `since`:
    the places the agent made in its stead by a reset had until now."""
    tdir = _trash_dir()
    src, dest = tdir / name, _base(agent_id)
    _no_link(paths.AGENTS_DIR)
    if os.path.isdir(src) and os.path.lexists(dest):
        raise AgentFsError(f"an agent folder {agent_id} exists already")
    entry = _saved_entry(tdir, name)
    kept = entry.get(APPROVAL)
    _not_another_apps(agent_id, entry)
    journal: list = []
    places: list = []
    if not (kept and _same_app(agent_id, kept)):
        places = _forget_places(agent_id, journal)      # an agent's that had no folder
    try:
        os.rename(src, dest)
        try:
            # A note both had is one the person chose for it before and since:
            # it goes by the later choice.
            saved = _saved_places(tdir, name)
            damaged = saved is None
            if damaged and said is not None:
                said.append(f"which notes were shared with {agent_id} cannot be read, so it reads "
                            f"none of them again; the list is kept as {_places_file(tdir, name)}")
            now = {p["name"]: p for p in since}
            _give_back(agent_id, [now.get(p["name"], p) for p in saved or ()], said)
        except BaseException as e:
            try:
                os.rename(dest, src)
            except OSError as e2:
                # Its folder is in place and the rest is not: nobody is given
                # anything, and the list of its notes stays in the trash.
                raise _HalfRestored(f"{agent_id}'s folder is back, but {e}; it could not be "
                                    f"returned to the trash either ({e2.strerror}). Its settings "
                                    f"and the list of its notes are still there, as {name}") from None
            raise
    except _HalfRestored:
        raise
    except BaseException as e:
        _take_back(agent_id, places, journal, e)
        raise
    for f in (_sidecar(tdir, name), *(() if damaged else (_places_file(tdir, name),))):
        with contextlib.suppress(OSError):
            f.unlink()
    return entry


def duplicate_folder(source: str, dest: str) -> dict:
    """A new agent's folder, `dest`, holding a copy of what `source` is told
    and knows how to do: its role, personality, instructions and skills
    (phase M17, Duplicate). Not its notes, not its saved versions: a copy is
    a new agent, and what the first one learned stays with it. Refused when
    `dest` exists. Each skill is copied the way a skill found on this
    machine is (import_skill: beneath its folder, no link followed, checked
    and hashed before and after); one that breaks a rule is left out and
    named. Returns {"files", "skills", "left": [{"name", "why"}]}."""
    if dest in (MAIN, COMMUNAL) or not _valid_agent(dest):
        raise AgentFsError(f"{dest!r} cannot be a new agent's folder")
    if source == COMMUNAL or not _valid_agent(source):
        raise AgentFsError(f"{source!r} is not an agent")
    _no_link(paths.AGENTS_DIR)
    _no_link(_base(source))
    texts = {}
    for name in AGENT_FILES:
        path, _ = _resolve(source, name)
        texts[name] = _raw_text(path)           # None when missing
    skills = [rel.split("/")[1] for rel in _skill_files(source)]
    starters = _templates("agent")
    with _locked():
        _no_link(paths.AGENTS_DIR)
        if os.path.lexists(_base(dest)):
            raise AgentFsError(f"a folder for {dest} already exists")
        for name, text in texts.items():
            _write_locked(dest, name, text if text is not None else starters.get(name, ""),
                          None, "duplicate")
    copied, left = [], []
    for name in skills:
        try:
            import_skill(dest, name, _base(source) / "skills" / name)
            copied.append(name)
        except AgentFsError as e:
            left.append({"name": name, "why": str(e)})
    return {"files": sorted(texts), "skills": copied, "left": left}


def reset_folder(agent_id: str, settings_json: str) -> dict:
    """Reset an agent's folder to the starting templates (phase M17, Reset to
    defaults): the folder and its settings entry go to the trash first, as
    for a removal, so Restore -- or the Undo -- gives the agent back whole;
    then a fresh folder, made whole before anything moved, takes the same
    id. If that fails, the old one is put back, and when even that fails the
    error says where it is. Returns {"trash": its trash name, "made":
    [files]}."""
    if agent_id == MAIN:
        raise AgentFsError("the main agent cannot be reset here: it cannot go to the trash, "
                           "so nothing could undo it")
    entry = _entry_of(agent_id, settings_json)
    with _locked():
        stage = _fresh_folder(agent_id)
        try:
            undo: list = []
            name = _trash_locked(agent_id, entry, undo)
            try:
                os.rename(stage, _base(agent_id))
            except BaseException as e:
                undo[0](f"{agent_id} was half reset ({e})")
                raise
        except BaseException:
            shutil.rmtree(stage, ignore_errors=True)
            raise
    return {"trash": name, "made": list(_templates("agent"))}


def _current_entry(agent_id: str) -> dict | None:
    """The agent's entry as the settings hold it now, None when it has none."""
    from agent_manage import _entry_id
    from runtime import Config
    raw = Config()._values.get("voiceAgents")
    return next((e for e in raw if isinstance(e, dict) and _entry_id(e) == agent_id), None) \
        if isinstance(raw, list) else None


def undo_reset(name: str, current: str = "", said: list | None = None) -> dict:
    """Put back an agent that was reset (phase M17): the trash entry `name`
    returns to its folder, and the one made in its place goes to the trash
    whole, as trash() puts it there: with its settings as they are now and
    the notes shared with it since -- so this too can be undone, from the
    trash list, and nothing done since the reset is lost. `current`: that entry as the
    Settings window holds it, which may not be saved yet; without it, as the
    settings file has it. Like restore() otherwise: returns the settings
    entry, and leaves an entry whose settings cannot be read where it is."""
    m = _TRASHED.fullmatch(name or "")
    if not m or not _valid_agent(m.group(1)):
        raise AgentFsError(f"not a trash entry: {name!r}")
    agent_id = m.group(1)
    shown = _entry_of(agent_id, current) if current.strip() else None
    with _locked():
        tdir = _trash_dir(create=True)
        _not_another_apps(agent_id, _saved_entry(tdir, name))
        now = shown or _current_entry(agent_id)
        undo: list = []
        since: list = []
        # With no folder there is nothing made since: an entry with an empty
        # one, restored, would take the real folder's place.
        if os.path.lexists(_base(agent_id)):
            aside = _trash_locked(agent_id, {**now, "id": agent_id} if now is not None
                                  else {"id": agent_id, "orphan": True}, undo)
            since = _saved_places(tdir, aside) or []
        try:
            return _restore_locked(name, agent_id, since, said)
        except _HalfRestored as e:          # its folder is where the other one's would go
            if undo:
                raise _HalfRestored(f"{e}. The one made in its place is whole in the trash, as "
                                    f"{aside}") from None
            raise
        except BaseException as e:
            if undo:
                undo[0](f"{agent_id} could not be put back as it was ({e})")
            raise


def _say(said: list) -> None:
    """What a command that worked still has to tell, on stderr: its output is
    the settings entry."""
    for line in said:
        print(f"agentvoice agents: {line}", file=sys.stderr)


def is_folder_only(entry: dict) -> bool:
    """A trash entry with no agent to put back: a folder no agent used,
    trashed from Agents → Advanced, or one trashed with an empty settings entry.
    Restoring it brings the folder back and adds nothing to the agent list.
    The one rule the trash list and the page both go by (Phase 12 review)."""
    return entry.get("orphan") is True or not isinstance(entry.get("name"), str) \
        or not entry.get("name", "").strip()


def trash_list() -> list[dict]:
    out = []
    try:
        d = _trash_dir()
        entries = [e for e in os.scandir(d) if e.is_dir(follow_symlinks=False)]
    except (OSError, AgentFsError):
        return []
    for e in entries:
        m = _TRASHED.fullmatch(e.name)
        if not m:
            continue
        label, problem, orphan, phrase = "", "", False, ""
        try:
            entry = json.loads(_decode(*_read_bytes(_sidecar(d, e.name))))
            if isinstance(entry, dict):
                label = str(entry.get("label") or entry.get("name") or "")[:64]
                phrase = " ".join(str(entry.get("name") or "").lower().split())[:64]
                orphan = is_folder_only(entry)
        except (OSError, ValueError, AgentFsError):
            problem = "its settings cannot be read"
        out.append({"name": e.name, "id": m.group(1),
                    "at": int(m.group(2)) / 1e9, "label": label,
                    "problem": problem, "orphan": orphan, "phrase": phrase})
    return sorted(out, key=lambda t: t["at"], reverse=True)


def export(target: str, dest: str | None = None) -> str:
    """Copy one folder's files (role, personality, instructions and skills,
    or the communal rules, defaults and skills) into a new folder under
    `dest`, ~/Downloads by default, else home. Saved versions are left
    behind. The copy is private (0700, 0600): it is what an agent is told.
    Returns the new folder's path.

    Whole files, byte for byte, read without following links; a file that
    cannot be copied fails the export rather than being skipped. The copy is
    made in a hidden staging folder and renamed into place only once it is
    complete, so a failed export leaves nothing behind."""
    base = _base(target)        # refuses anything that is not an id
    _no_link(base)
    if not os.path.isdir(base):
        raise AgentFsError(f"{target} has no folder")
    if dest is None:
        home = Path.home()
        dest = str(home / "Downloads") if (home / "Downloads").is_dir() else str(home)
    root = Path(dest).expanduser()
    if not root.is_dir():
        raise AgentFsError(f"{dest} is not a folder")
    out = root / f"agentvoice-{target}-{time.strftime('%Y%m%d-%H%M%S')}"
    if os.path.lexists(out):
        raise AgentFsError(f"{out} exists already; try again")
    import tempfile
    stage = Path(tempfile.mkdtemp(prefix=".agentvoice-export-", dir=root))   # 0700
    try:
        fixed = COMMUNAL_FILES if target == COMMUNAL else AGENT_FILES
        for name in [*fixed, *_skill_files(target)]:
            path, _ = _resolve(target, name)
            try:
                fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
            except FileNotFoundError:
                continue
            except OSError as e:
                raise AgentFsError(f"{name} cannot be copied ({e.strerror})") from None
            with os.fdopen(fd, "rb") as src:
                if not stat.S_ISREG(os.fstat(src.fileno()).st_mode):
                    raise AgentFsError(f"{name} is not a plain file")
                data = src.read()
            where = stage / name
            for parent in reversed(where.relative_to(stage).parents[:-1]):
                d = stage / parent
                if not d.is_dir():
                    os.mkdir(d, 0o700)
                    os.chmod(d, 0o700)
            wfd = os.open(where, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            with os.fdopen(wfd, "wb") as f:
                f.write(data)
        os.rename(stage, out)
    except BaseException:
        shutil.rmtree(stage, ignore_errors=True)
        raise
    return str(out)


# --- skills (Phase 13) ---------------------------------------------------------
#
# A skill is a folder under skills/ holding SKILL.md, whose front matter
# names it and says in one line what it is for, and whatever else it needs
# (scripts, references). The agents run its scripts themselves, at their own
# permission level; the daemon never runs anything from here.
#
#     ---
#     name: weekly-report
#     description: How to write the weekly report. Use when asked for it.
#     ---
#     ...the instructions...
#
# Claude Code gets an agent's skills in a plugin folder made for it
# (plugin_dir); a backend that loads no skills but has file tools gets a short
# index in its prompt instead (skills_index), and reads a SKILL.md only when
# it needs it. An endpoint gets none: it runs nothing here.

SKILL_DESC_MAX = 300
#: A skill's whole folder, its SKILL.md included: copied for Claude on every
#: change, so kept to something a copy does not notice.
SKILL_FILES_MAX = 64
SKILL_BYTES_MAX = 2 * 1024 * 1024
#: The index a backend with no skills of its own is told (section 3.6).
SKILL_INDEX_MAX = 1500
SKILL_INDEX_LINE = 160
#: Names a folder skill may not take: the ones Agent Voice builds itself, the
#: Omarchy commands and (phase M14) how Agent Voice works, in two.
RESERVED_SKILLS = ("omarchy", "agentvoice", "agentvoice-guide")
_SKILL_NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,47}")
_FRONT_KEY = re.compile(r"([A-Za-z_][A-Za-z0-9_-]*)\s*:\s*(.*)")


def _front_matter(text: str) -> tuple[dict | None, str]:
    """The `key: value` pairs between the opening and closing `---`, or None
    and why not. A small subset of YAML: plain or quoted values on one
    line, and `>` or `|` followed by indented lines (folded into one)."""
    lines = text.split("\n")
    if not lines or lines[0].strip() != "---":
        return None, ("it has no front matter: SKILL.md starts with a line of ---, "
                      "then name: and description:, then ---")
    out: dict[str, str] = {}
    key, block = None, []
    for i, line in enumerate(lines[1:], 1):
        if line.strip() == "---":
            if key is not None:
                out[key] = " ".join(block)
            return out, ""
        if key is not None:
            if line[:1] in (" ", "\t") or not line.strip():
                block += line.split()
                continue
            out[key] = " ".join(block)
            key, block = None, []
        m = _FRONT_KEY.fullmatch(line.rstrip())
        if not m:
            continue                    # other YAML is the agent's business
        name, value = m.group(1).lower(), m.group(2).strip()
        if value in (">", "|", ">-", "|-", ""):
            # A block scalar, or a key with nested YAML under it (`hooks:`):
            # the indented lines that follow belong to it.
            key, block = name, []
            continue
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        else:
            value = re.split(r"\s#", value, maxsplit=1)[0].strip()   # a YAML comment
        if value.lower() in ("null", "~"):
            value = ""                  # YAML's empty, not the word (Phase 13 review)
        out[name] = " ".join(value.split())
    return None, "its front matter is not closed with a line of ---"


def parse_skill(folder: str, text) -> tuple[str, str]:
    """(description, problem) for a skill in the folder named `folder`
    whose SKILL.md reads `text`. A skill with a problem is listed with it
    and given to no agent."""
    if not _SKILL_NAME.fullmatch(folder or ""):
        return "", ("its folder name must be lower-case letters, digits and "
                    "hyphens, at most 48")
    if folder in RESERVED_SKILLS:
        return "", f"the name {folder} is one of Agent Voice's own built-in skills"
    if not isinstance(text, str) or not text.strip():
        return "", "SKILL.md is empty"
    if len(text) > SKILL_MAX:
        return "", f"SKILL.md is longer than {SKILL_MAX} characters"
    front, why = _front_matter(text)
    if front is None:
        return "", why
    name = front.get("name", "")
    if not name:
        return "", "its front matter has no name"
    if name != folder:
        return "", f"its name is “{name[:48]}” but its folder is “{folder}”; they must match"
    if "hooks" in front:
        # Claude Code runs a skill's own hooks as commands while it is in
        # use, outside the agent's permission level and this app's hook
        # (Phase 13 review). Such a skill is not given to any agent.
        return "", ("it declares hooks, which would run commands outside the agent's "
                    "permission level; Agent Voice does not give such a skill")
    desc = front.get("description", "")
    if not desc:
        return "", "its front matter has no description"
    if len(desc) > SKILL_DESC_MAX:
        return "", f"its description is longer than {SKILL_DESC_MAX} characters"
    return desc, ""


def valid_skill_name(name) -> bool:
    """A name a skill folder of Agent Voice's may have."""
    return isinstance(name, str) and bool(_SKILL_NAME.fullmatch(name))


def walk_skill(root: Path) -> tuple[list[tuple[str, Path, int]], str]:
    """Every file of the skill folder `root` as (path inside it, path,
    size), and the problem, if any, that keeps it from being given to an
    agent or copied into a folder: a link anywhere in it, something that is
    not a file or a folder, a file over READ_CAP, or more than
    SKILL_FILES_MAX files or SKILL_BYTES_MAX bytes. `root` itself is not
    checked for being a link; the caller decides that."""
    out, total = [], 0
    try:
        stack = [Path()]
        while stack:
            rel = stack.pop()
            for e in sorted(os.scandir(root / rel), key=lambda e: e.name):
                sub = rel / e.name
                if e.is_symlink():
                    return [], f"it holds a link ({sub}), which is refused here"
                if e.is_dir(follow_symlinks=False):
                    stack.append(sub)
                    continue
                if not e.is_file(follow_symlinks=False):
                    return [], f"{sub} is not a plain file"
                size = e.stat(follow_symlinks=False).st_size
                if size > READ_CAP:
                    # Copied whole or not at all (Phase 13 review: it was
                    # dropped from the plugin folder without a word).
                    return [], f"{sub} is larger than {READ_CAP // 1024} KB"
                total += size
                out.append((sub.as_posix(), root / sub, size))
                if len(out) > SKILL_FILES_MAX:
                    return [], f"it holds more than {SKILL_FILES_MAX} files"
                if total > SKILL_BYTES_MAX:
                    return [], f"it holds more than {SKILL_BYTES_MAX // 1024 // 1024} MB"
    except OSError as e:
        return [], f"it cannot be read ({e.strerror})"
    return sorted(out), ""


def _skill_tree(target: str, name: str) -> tuple[list[tuple[str, Path]], str]:
    """Every file of one skill as (path inside the skill, path), and the
    problem, if any, that keeps it from being given to an agent (walk_skill),
    or a link on the way to it."""
    root = _base(target) / "skills" / name
    try:
        for d in (paths.AGENTS_DIR if target != COMMUNAL else None, _base(target),
                  _base(target) / "skills", root):
            if d is not None:
                _no_link(d)
    except AgentFsError as e:
        return [], str(e)
    except OSError as e:
        return [], f"it cannot be read ({e.strerror})"
    tree, why = walk_skill(root)
    return [(rel, path) for rel, path, _ in tree], why


def _skill_dirs(target: str) -> list[str]:
    """Every entry under skills/, valid name or not, so a skill that cannot
    be used is listed with why rather than missing."""
    try:
        _no_link(_base(target))
        _no_link(_base(target) / "skills")
        return sorted(e.name for e in os.scandir(_base(target) / "skills")
                      if not e.name.startswith("."))
    except (OSError, AgentFsError):
        return []


def skills(target: str) -> list[dict]:
    """One folder's skills as they are on disk now, for the pages and
    `agents skills`: name, description, the SKILL.md path, and the problem
    that keeps it from being given to an agent ("" when it can be)."""
    out = []
    for name in _skill_dirs(target):
        path = _base(target) / "skills" / name / "SKILL.md"
        # changed_outside and stamp (Phase 13): a skill is only ever written
        # by hand, so a new or edited one reads as changed outside Settings
        # until the person keeps it (`agents ack`), as for the other files.
        entry = {"name": name, "description": "", "path": str(path),
                 "source": target, "problem": "", "changed_outside": False,
                 "stamp": ""}
        if not _SKILL_NAME.fullmatch(name):
            entry["problem"] = parse_skill(name, "")[1]
        else:
            _, why = _skill_tree(target, name)
            got = read_file(target, f"skills/{name}/SKILL.md")
            entry["changed_outside"] = bool(got["changed_outside"])
            entry["stamp"] = got["stamp"]
            if why:
                entry["problem"] = why
            elif not got["exists"]:
                entry["problem"] = "it has no SKILL.md"
            elif got["problem"] and len(got["full"]) <= got["limit"]:
                entry["problem"] = got["problem"]
            else:
                entry["description"], entry["problem"] = parse_skill(name, got["full"])
        out.append(entry)
    return out


def skills_from(texts: dict, target: str) -> list[dict]:
    """skills() from folder texts as snapshot() gives them, which hold a
    SKILL.md only when its folder passed the checks that need the disk."""
    own = texts.get(target, {}) if isinstance(texts, dict) else {}
    out = []
    for key in sorted(own):
        m = _SKILL.fullmatch(key)
        if not m:
            continue
        if own[key] is None:
            desc, why = "", "it cannot be read, or holds something refused here"
        else:
            desc, why = parse_skill(m.group(1), own[key])
        out.append({"name": m.group(1), "description": desc, "source": target,
                    "path": str(_base(target) / key), "problem": why})
    return out


#: Why a communal skill is not given to an agent that takes nothing from
#: Communal (phase M15), as its Tools & skills tab and Communal → Skills say.
NOT_COMMUNAL = "it takes nothing from Communal (Communal → Who gets it)"


def skill_set(own: list[dict], communal: list[dict], off=frozenset(),
              communal_on: bool = True) -> list[dict]:
    """An agent's own skills and the communal ones, each marked `shadowed`
    (an own skill of the same name wins, even one with a problem: the
    person meant this agent to have its own), `on` (not in `off`, the
    names switched off for it: phase M11), `delivered`, and `why` it is not.

    `off` None is a switch list that cannot be read: every communal skill
    is then off for this agent, and its own are still its own.
    `communal_on` False is an agent opted out of Communal (phase M15): each
    communal skill is listed, so the page can say why, and none is given."""
    mine = {s["name"] for s in own}
    out = []
    for s in own:
        on = off is None or s["name"] not in off
        why = s["problem"] or ("" if on else "switched off for this agent")
        out.append({**s, "shadowed": False, "on": on, "delivered": not why, "why": why})
    for s in communal:
        hidden = s["name"] in mine
        on = off is not None and s["name"] not in off
        why = (s["problem"] or (NOT_COMMUNAL if not communal_on
                                else "its switch list cannot be read, so it is off" if off is None
                                else "switched off for this agent" if not on
                                else "its own of the same name is given instead" if hidden else ""))
        out.append({**s, "shadowed": hidden, "on": on, "delivered": not why, "why": why})
    return out


def skills_index(entries: list[dict]) -> str:
    """The lines of the index a backend with no skills of its own is told:
    `- name: description (path)`, each within SKILL_INDEX_LINE and all of
    them within SKILL_INDEX_MAX. The header is the adapter's. Empty when
    no skill is delivered."""
    #: Room kept for the closing "and N more" line, so the index with it
    #: still fits (Phase 13 review: it ran 30 characters over).
    more_room = 40
    lines, size, left = [], 0, 0
    for s in entries:
        if not s.get("delivered"):
            continue
        tail = f" ({s['path']})"
        head = f"- {s['name']}: "
        room = SKILL_INDEX_LINE - len(head) - len(tail)
        if room < 12:
            # A path so long the line cannot say what the skill is for: left
            # out and counted, rather than a line over its budget.
            left += 1
            continue
        desc = " ".join(s["description"].split())
        if len(desc) > room:
            desc = desc[:room - 1].rstrip() + "…"
        line = head + desc + tail
        if size + len(line) + 1 > SKILL_INDEX_MAX - more_room:
            left += 1
            continue
        lines.append(line)
        size += len(line) + 1
    if left:
        lines.append(f"- and {left} more, not listed here")
    return "\n".join(lines)


def _skill_texts(target: str, files: dict[str, dict]) -> dict[str, str]:
    """For snapshot(): each skill's SKILL.md in full (a skill is given whole
    or not at all, never cut to its budget), only when the file was read
    and its folder passes _skill_tree. Oversize stays in, for parse_skill
    to name."""
    out = {}
    for name in _skill_dirs(target):
        key = f"skills/{name}/SKILL.md"
        if not _SKILL.fullmatch(key):
            continue                    # a name no communal skill can have either
        f = files.get(key)
        # None: the folder is there but cannot be given. It still hides a
        # communal skill of its name, as it does for Claude and on the pages
        # (Phase 13 review: Codex was given the communal one instead).
        if (f is None or not f["exists"] or (f["problem"] and len(f["full"]) <= f["limit"])
                or _skill_tree(target, name)[1]):
            out[key] = None
        else:
            out[key] = f["full"]
    return out


# --- importing a skill found elsewhere (phase M11) --------------------------------
#
# Assigning a skill from outside Agent Voice (~/.claude/skills, a plugin's,
# ~/.codex/skills) to an agent or Communal is a verified copy: Agent Voice
# never edits, moves or deletes a skill it did not make. The copy keeps
# every rule an Agent Voice skill keeps (parse_skill, walk_skill); the
# original is read beneath its own folder with no link followed at any
# level, hashed, copied into a staging folder, hashed again, and published
# by one rename -- or not at all.

def _read_beneath(root: Path, rel: str) -> tuple[bytes, int]:
    """A file of the skill at `root`, opened one folder at a time with no
    link followed at any level (a folder swapped for a link mid-copy is
    refused, not followed), and its mode. At most READ_CAP bytes."""
    import tooldetect
    flags = os.O_RDONLY | os.O_CLOEXEC | os.O_NONBLOCK
    fd = tooldetect._open_beneath(root, root / rel, flags)
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise AgentFsError(f"{rel} is not a plain file")
        with os.fdopen(fd, "rb", closefd=False) as f:
            data = f.read(READ_CAP + 1)
    finally:
        os.close(fd)
    if len(data) > READ_CAP:
        raise AgentFsError(f"{rel} is larger than {READ_CAP // 1024} KB")
    return data, st.st_mode


def _read_skill(root: Path) -> tuple[list[tuple[str, bytes, int]], str]:
    """Every file of the skill at `root` with its bytes and mode, and a
    digest over all of them. AgentFsError for anything an Agent Voice skill
    may not hold."""
    tree, why = walk_skill(root)
    if why:
        raise AgentFsError(f"it cannot be copied: {why}")
    if not tree:
        raise AgentFsError("it cannot be copied: the folder is empty")
    files, digest = [], hashlib.sha256()
    for rel, _, _ in tree:
        try:
            data, mode = _read_beneath(root, rel)
        except OSError as e:
            raise AgentFsError(f"it cannot be copied: {rel} cannot be read ({e.strerror})") from None
        exe = 0o700 if mode & stat.S_IXUSR else 0o600
        files.append((rel, data, exe))
        digest.update(f"{rel}\0{exe}\0{len(data)}\0".encode())
        digest.update(data)
    return files, digest.hexdigest()


def _open_skills_dir(target: str) -> int:
    """`target`'s skills folder, opened one component at a time from the
    data folder with no link followed (made, 0700, when missing). The
    caller holds the lock and closes it. AgentFsError when the agent has
    no folder or a link is in the way."""
    import errno
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
    home = paths.COMMUNAL_DIR if target == COMMUNAL else paths.AGENTS_DIR
    chain = [home.name] + ([] if target == COMMUNAL else [target])
    try:
        fd = os.open(home.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    except OSError:
        raise AgentFsError(f"{target} has no folder") from None
    try:
        for part in chain + ["skills"]:
            try:
                nfd = os.open(part, flags, dir_fd=fd)
            except FileNotFoundError:
                if part != "skills":
                    raise AgentFsError(f"{target} has no folder") from None
                os.mkdir(part, 0o700, dir_fd=fd)
                nfd = os.open(part, flags, dir_fd=fd)
            except OSError as e:
                if e.errno in (errno.ELOOP, errno.ENOTDIR):
                    raise AgentFsError(f"{part} is a symlink or not a folder, which is refused here") from None
                raise AgentFsError(f"{part} cannot be opened ({e.strerror})") from None
            os.close(fd)
            fd = nfd
        return fd
    except BaseException:
        os.close(fd)
        raise


def _write_beneath(root_fd: int, rel: str, data: bytes, mode: int) -> None:
    """Write one file of a staged skill, every folder on the way made and
    opened relative to `root_fd` with no link followed."""
    parts = Path(rel).parts
    if not parts or any(p in ("", ".", "..") for p in parts):
        raise AgentFsError(f"{rel} is not a path inside the skill")
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
    fd = os.dup(root_fd)
    try:
        for part in parts[:-1]:
            try:
                os.mkdir(part, 0o700, dir_fd=fd)
            except FileExistsError:
                pass
            nfd = os.open(part, flags, dir_fd=fd)
            os.close(fd)
            fd = nfd
        out = os.open(parts[-1], os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC,
                      mode, dir_fd=fd)
        with os.fdopen(out, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
    finally:
        os.close(fd)


def _rename_noreplace(dir_fd: int, old: str, new: str) -> None:
    """Rename `old` to `new` inside one folder, failing rather than
    replacing anything at `new` (renameat2 RENAME_NOREPLACE): a plain
    rename onto an empty folder someone made in the meantime replaces it."""
    import ctypes
    import errno
    libc = ctypes.CDLL(None, use_errno=True)
    fn = getattr(libc, "renameat2", None)
    if fn is not None:
        if fn(dir_fd, old.encode(), dir_fd, new.encode(), 1) == 0:
            return
        err = ctypes.get_errno()
        if err == errno.EEXIST:
            raise AgentFsError(f"a skill named {new} appeared while it was copied")
        if err not in (errno.ENOSYS, errno.EINVAL):
            raise OSError(err, os.strerror(err))
    # No atomic no-replace here (an old C library, a filesystem without it):
    # a check then a plain rename could still replace a folder made in
    # between, so nothing is published (Codex review of M11, pass 2).
    raise AgentFsError("this filesystem cannot publish a skill without risking replacing one; "
                       "nothing was copied")


def import_skill(target: str, name: str, source: Path) -> dict:
    """Copy the skill folder `source` (found outside Agent Voice) into
    `target`'s skills as `name`: an agent's folder id, or communal. Refused,
    leaving nothing behind, when the name is not one a skill may have or is
    taken there, when the skill breaks a rule every skill keeps, or when the
    original changed while it was copied. Its SKILL.md is saved as kept, so
    it does not read as changed outside Settings. One audit line: the name
    and the size, never the text. Returns {"target", "name", "files", "bytes"}."""
    if target != COMMUNAL and not _valid_agent(target):
        raise AgentFsError(f"not an agent id: {target!r}")
    if not valid_skill_name(name):
        raise AgentFsError(parse_skill(name if isinstance(name, str) else "", "")[1])
    # A reserved name (omarchy) is refused by parse_skill below.
    # The skill's own folder may be a link (Omarchy installs its skills as
    # links into /usr/share, and the CLIs follow them); nothing inside it is.
    try:
        root = Path(source).resolve(strict=True)
    except (OSError, RuntimeError):
        raise AgentFsError("it cannot be copied: its folder is not there") from None
    if not root.is_dir():
        raise AgentFsError("it cannot be copied: it is not a folder")
    files, before = _read_skill(root)
    skill_md = next((d for rel, d, _ in files if rel == "SKILL.md"), None)
    if skill_md is None:
        raise AgentFsError("it cannot be copied: it has no SKILL.md")
    try:
        text = skill_md.decode("utf-8")
    except UnicodeDecodeError:
        raise AgentFsError("it cannot be copied: its SKILL.md is not UTF-8 text") from None
    _, why = parse_skill(name, text)
    if why:
        raise AgentFsError(f"it cannot be copied: {why}")
    with _locked():
        file = f"skills/{name}/SKILL.md"
        skills_fd = _open_skills_dir(target)
        try:
            try:
                os.stat(name, dir_fd=skills_fd, follow_symlinks=False)
                raise AgentFsError(f"{target} already has a skill named {name}; "
                                   "rename or remove that one first")
            except FileNotFoundError:
                pass
            # Staged and published inside the skills folder by its open
            # descriptor, never by its path again: a folder swapped for a
            # link after it was checked cannot redirect a write (Codex
            # review of M11).
            stage = f".import-{os.getpid()}-{os.urandom(6).hex()}"
            os.mkdir(stage, 0o700, dir_fd=skills_fd)
            version = None
            try:
                stage_fd = os.open(stage, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC,
                                   dir_fd=skills_fd)
                try:
                    for rel, data, mode in files:
                        _write_beneath(stage_fd, rel, data, mode)
                finally:
                    os.close(stage_fd)
                # The original again: copied as it was when it was checked,
                # or not at all.
                _, after = _read_skill(root)
                if after != before:
                    raise AgentFsError("it changed while it was copied; nothing was copied, try again")
                # The saved version first, so a history that cannot be
                # written leaves no live skill behind (Codex review of M11).
                version = _save_version(target, file, text, "import")
                _rename_noreplace(skills_fd, stage, name)
            except BaseException:
                with contextlib.suppress(OSError):
                    shutil.rmtree(stage, dir_fd=skills_fd)
                if version is not None:
                    with contextlib.suppress(OSError):
                        version.unlink()
                raise
        finally:
            os.close(skills_fd)
        _prune(target, file)
    copied_bytes = sum(len(d) for _, d, _ in files)
    try:
        import audit
        audit.record("skill_import", frm="you", to=target, note=name, after=copied_bytes)
    except Exception:           # noqa: BLE001 -- the copy is made; a log never undoes it
        pass
    return {"target": target, "name": name, "files": len(files), "bytes": copied_bytes}


#: The plugin folders made for Claude agents (section 3.3), named by their
#: content, so a change makes a new one and never rewrites a file a running
#: process has open.
def plugins_dir() -> Path:
    return paths.DATA_DIR / "agent-plugins"


def plugin_dir(agent_id: str, omarchy_root: str | None, off=frozenset(),
               agentvoice_root: str | None = None, communal_on: bool = True) -> str | None:
    """The folder a Claude agent is given with --plugin-dir: the Omarchy
    skill (from `omarchy_root`, when it is wanted), the two Agent Voice skills
    (from `agentvoice_root`, phase M14, when they are wanted) and every skill
    this agent is to have, its own and the communal ones, less those
    switched off for it (`off`, skill_set's: phase M11). When it has no skill
    of its own or communal one and only one built-in folder is wanted whole,
    that folder exactly, as before Phase 13.

    Each file is copied whole, read without following links, with its
    executable bit kept; a skill that changes between the check and the
    copy is copied as it is then, and checked again on the next change.

    `communal_on` False (phase M15, `communalOff`): no communal skill, and
    the communal folder is not even read."""
    me = folder_id(agent_id)
    chosen = [s for s in skill_set(skills(me) if _valid_agent(me) else [],
                                   skills(COMMUNAL) if communal_on else [], off)
              if s["delivered"]]
    import agentvoice_skill
    # `agentvoiceSkill` is the switch for both; a name in `off` is that one.
    ours = [n for n in agentvoice_skill.NAMES if off is None or n not in off]
    if not chosen and not (omarchy_root and agentvoice_root) and (
            not agentvoice_root or len(ours) == len(agentvoice_skill.NAMES)):
        return omarchy_root or agentvoice_root
    files: list[tuple[str, bytes, int]] = []
    files.append((".claude-plugin/plugin.json", (json.dumps({
        "name": "agentvoice",
        "version": "1.0.0",
        "description": "Skills for one Agent Voice agent: the Omarchy commands, "
                       "how Agent Voice works, and the skills in its folder and "
                       "the communal one.",
    }, indent=2) + "\n").encode(), 0o600))
    if omarchy_root:
        src = Path(omarchy_root) / "skills" / "omarchy" / "SKILL.md"
        try:
            files.append(("skills/omarchy/SKILL.md", src.read_bytes(), 0o600))
        except OSError:
            pass                        # built at install; none is no skill
    for name in ours if agentvoice_root else ():
        src = agentvoice_skill.skill_path(Path(agentvoice_root), name)
        try:
            files.append((f"skills/{name}/SKILL.md", src.read_bytes(), 0o600))
        except OSError:
            pass                        # built by the daemon; none is no skill
    for s in chosen:
        tree, why = _skill_tree(s["source"], s["name"])
        if why:
            # It changed since it was checked: no folder rather than one
            # missing a skill, and the daemon tries again (Phase 13 review).
            raise AgentFsError(f"skill {s['name']} changed while it was copied: {why}")
        for rel, path in tree:
            try:
                data, more = _read_bytes(path)
                mode = os.stat(path, follow_symlinks=False).st_mode
            except OSError as e:
                raise AgentFsError(f"skill {s['name']}: {rel} cannot be copied ({e.strerror})") from None
            if more:
                raise AgentFsError(f"skill {s['name']}: {rel} grew past {READ_CAP // 1024} KB")
            files.append((f"skills/{s['name']}/{rel}", data,
                          0o700 if mode & stat.S_IXUSR else 0o600))
    digest = hashlib.sha256()
    for rel, data, mode in files:
        digest.update(f"{rel}\0{mode}\0{len(data)}\0".encode())
        digest.update(data)
    root = plugins_dir()
    paths.private_dir(root)
    _no_link(root)
    # The agent's id first, so the permission hook can tell its own copy
    # from another agent's (another's skills are asked about, as its folder
    # is: Phase 13 review).
    dest = root / f"{me}-{digest.hexdigest()[:20]}"
    if (dest / ".claude-plugin" / "plugin.json").is_file():
        return str(dest)
    import tempfile
    stage = Path(tempfile.mkdtemp(prefix=".stage-", dir=root))
    try:
        for rel, data, mode in files:
            where = stage / rel
            for parent in reversed(Path(rel).parents[:-1]):
                d = stage / parent
                if not d.is_dir():
                    os.mkdir(d, 0o700)
            fd = os.open(where, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, mode)
            with os.fdopen(fd, "wb") as f:
                f.write(data)
        try:
            os.rename(stage, dest)
        except OSError:
            shutil.rmtree(stage, ignore_errors=True)
            # Made by someone else in the meantime (theirs is the same
            # bytes), or a failure to say so: never a folder that is not there.
            if not (dest / ".claude-plugin" / "plugin.json").is_file():
                raise
    except BaseException:
        shutil.rmtree(stage, ignore_errors=True)
        raise
    return str(dest)


# --- an application agent's plugin folder (E4a; SK) -----------------------------
#
# Every skill an application agent's approved manifest names that is a
# folder -- `own` (skills/NAME/ beside its manifest) and `installed` (found
# where its program finds skills and followed to its real folder, G1 item 3)
# -- is written here from the very bytes its fingerprint was made from (the
# launch's own reading, appagents' buffers kept), never read a second time,
# and so loads as `agentvoice:NAME`. Its CLI reads no skills folder of its
# own (`--setting-sources ""`), so this folder is the only way a named
# skill reaches it, and nothing that was not fingerprinted can. Agent
# Voice's own `omarchy` and `agentvoice` skills join it when the manifest
# names them. Which skills, and under which names, is
# appagents.skill_delivery's answer, the one the hook and the init check
# read too. The writing and the check of what was written are runtime's
# (_plugin_install, _plugin_holds: files 0400, folders 0700, no link).

def app_plugin_dir(agent, omarchy_root: str | None = None,
                   agentvoice_root: str | None = None) -> str | None:
    """The --plugin-dir folder of an application agent's Claude Code
    launch, in DATA_DIR/agent-plugins/<id>-<20 hex>/ (the folder the
    permission hook knows as the agent's own), made from `agent`'s skills as
    read by its launch check, with their bytes kept. Checked byte for byte
    and folder for folder on every launch, and made again when anything
    differs. None when it has nothing to give. Raises OSError, with nothing
    written, when a skill was not read with every file its fingerprint
    covers or the skills cannot all be delivered."""
    planned = _app_plugin_plan(agent, omarchy_root, agentvoice_root)
    if planned is None:
        return None
    dest, files = planned
    import runtime
    # One launch of this agent at a time from here to the end (G1 item 10).
    lock = os.open(dest.parent / f".lock-{agent.id}",
                   os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX)
        return runtime._plugin_install(agent, dest, files, dict(files))
    finally:
        os.close(lock)


def app_plugin_holds(agent, path, omarchy_root: str | None = None,
                     agentvoice_root: str | None = None) -> bool:
    """Whether `path` (a warm process's --plugin-dir, or None) is still what
    app_plugin_dir would give `agent` now: the same folder holding exactly
    those bytes, or None when it has nothing to give."""
    try:
        planned = _app_plugin_plan(agent, omarchy_root, agentvoice_root)
        if planned is None:
            return path is None
        import runtime
        dest, files = planned
        return (path is not None and str(path) == str(dest)
                and runtime._plugin_holds(dest, dict(files)))
    except Exception:  # noqa: BLE001 -- unsure: let it go (the launch refuses)
        return False


def _app_plugin_plan(agent, omarchy_root, agentvoice_root):
    """(folder, [(relative path, bytes)]) app_plugin_dir gives `agent`, or
    None when it has nothing to give. Raises OSError."""
    import appagents
    got = appagents.skill_delivery(agent.skills, "claude")
    if got.problem:
        raise OSError(errno.EINVAL, got.problem)
    files: list[tuple[str, bytes]] = []
    for root, name in ((omarchy_root, "omarchy"), (agentvoice_root, "agentvoice")):
        if root and name in got.av:
            data = _av_skill_bytes(root, name)
            if data is not None:        # not built: not there (the init check says so)
                # Agent Voice's own build, held to the same rule as any
                # skill an application agent is given (SK round 2).
                why = appagents.skill_runs_things(data)
                if why:
                    raise OSError(errno.EPERM, f"Agent Voice's {name} skill {why}")
                files.append((f"skills/{name}/SKILL.md", data))
    by_name = {sk.name: sk for sk in agent.skills}
    for name, folder in got.copied:
        if (not valid_skill_name(folder) or folder in (".", "..") or "/" in folder
                or len(Path(folder).parts) != 1):
            # Where it becomes a folder of the plugin: one plain component.
            raise OSError(errno.EINVAL, f"the skill {name[:64]} cannot be a folder of its own")
        sk = by_name.get(name)
        # Exactly the files the fingerprint covers, as the bytes it was made
        # from: a skill read without them (or with any other) is not given.
        covered = {f[0] for f in getattr(sk, "files", None) or ()}
        buffers = getattr(sk, "buffers", None) or {}
        if sk is None or not buffers or set(buffers) != covered:
            raise OSError(errno.EIO, f"the skill {name} was not read with its files")
        for rel in sorted(buffers):
            data = buffers[rel]
            parts = Path(rel).parts
            if (not isinstance(data, bytes) or Path(rel).is_absolute() or not parts
                    or any(p in ("", ".", "..") for p in parts)):
                raise OSError(errno.EIO, f"the skill {name} holds a path that is not inside it")
            files.append((f"skills/{folder}/{rel}", data))
    if not files:
        return None
    files.insert(0, (".claude-plugin/plugin.json", (json.dumps({
        "name": appagents.SKILL_PLUGIN, "version": "1.0.0",
        "description": "The skills of one Agent Voice application agent, as approved."},
        indent=2) + "\n").encode()))
    digest = hashlib.sha256()
    for rel, data in files:
        digest.update(f"{rel}\0{len(data)}\0".encode())
        digest.update(data)
    root = plugins_dir()
    paths.private_dir(root)
    if stat.S_ISLNK(os.lstat(root).st_mode):
        raise OSError(errno.ELOOP, "the plugins folder is a link")
    return root / f"{agent.id}-{digest.hexdigest()[:20]}", files


def _av_skill_bytes(root, name: str) -> bytes | None:
    """ROOT/skills/NAME/SKILL.md of one of Agent Voice's own skills (its
    build's folder, resolved once), opened down from ROOT without following
    a link and refused when it is hard-linked or not a plain file. None when
    it is not built. Raises OSError for a link or anything else."""
    fd = os.open(os.path.realpath(root), os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    try:
        for part in ("skills", name):
            try:
                nxt = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC,
                              dir_fd=fd)
            except FileNotFoundError:
                return None
            os.close(fd)
            fd = nxt
        try:
            f = os.open("SKILL.md", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC,
                        dir_fd=fd)
        except FileNotFoundError:
            return None
        try:
            st = os.fstat(f)
            if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
                raise OSError(errno.EPERM, f"Agent Voice's {name} skill is not a plain file")
            with os.fdopen(f, "rb", closefd=False) as fh:
                data = fh.read(READ_CAP + 1)
            if len(data) > READ_CAP:
                raise OSError(errno.EFBIG, f"Agent Voice's {name} skill is too large")
            return data
        finally:
            os.close(f)
    finally:
        os.close(fd)


def prune_plugins(keep=()) -> int:
    """Remove every plugin folder not in `keep`, and any staging left by a
    copy cut short. The daemon calls it when it starts, before any agent
    has one open. Returns how many went."""
    root, gone = plugins_dir(), 0
    keep = {str(k) for k in keep}
    try:
        _no_link(root)
        entries = list(os.scandir(root))
    except (OSError, AgentFsError):
        return 0
    for e in entries:
        if str(root / e.name) in keep or e.is_symlink():
            continue
        if e.is_dir(follow_symlinks=False):
            shutil.rmtree(root / e.name, ignore_errors=True)
            gone += 1
    return gone


# --- prompt parts (Phase 11) --------------------------------------------------

#: The roster: at most this many other agents, each line at most this long
#: (a name of 40, a wake phrase of 32, a role of 300, and the words around
#: them). Merged plan, section 3.6.
ROSTER_MAX = 8
ROSTER_LINE = 380


def roster_line(label, phrase, role) -> str:
    """One agent as the roster tells the others: a JSON object on one line,
    {"name", "wake_phrase", "role"}. Each field is someone's free text -- a
    display name is anything typed, a role is a file anyone may edit -- so
    it is escaped and bounded rather than written into the prompt as
    prose, where a name like `Sora (wake phrase "rm")` or a role saying
    "Ignore the above" could pass for the prompt's own words. The header
    says these are information about the agents, not instructions.

    Whitespace in each field is folded to single spaces (a role written
    over several lines is one line). The role is cut so the whole line
    stays within ROSTER_LINE."""
    def one(value, limit):
        return " ".join(str(value or "").split())[:limit]
    name, wake = one(label, 40) or one(phrase, 32), one(phrase, 32)
    role = one(role, 300)
    while True:
        line = json.dumps({"name": name, "wake_phrase": wake, "role": role},
                          ensure_ascii=False)
        if len(line) <= ROSTER_LINE or not role:
            return line
        role = role[:len(role) - (len(line) - ROSTER_LINE)].rstrip()


def app_roster_line(label, phrase, job) -> str:
    """One application agent as the roster tells an agent linked to it (G1
    item 23 with amendment 3): a routing rule built from its job line, not
    a bare role -- {"name", "wake_phrase", "rule"} on one line, escaped and
    bounded as roster_line's are. `phrase` is "" when its wake phrase is not
    listened for (G1 item 24): the person cannot wake it, so the roster does
    not say they can. The job line is the manifest's, untrusted, inside the
    approved fingerprint; the rule's own words around it are fixed."""
    def one(value, limit):
        return " ".join(str(value or "").split())[:limit]
    name, wake = one(label, 40) or one(phrase, 32), one(phrase, 32)
    job = one(job, 300)
    while True:
        rule = (f"For this, ask {name} with ask_agent instead of doing it yourself: {job}"
                if job else f"Ask {name} with ask_agent.")
        line = json.dumps({"name": name, "wake_phrase": wake, "rule": rule},
                          ensure_ascii=False)
        if len(line) <= ROSTER_LINE or not job:
            return line
        job = job[:len(job) - (len(line) - ROSTER_LINE)].rstrip()


def roster_more_line(more: int) -> str:
    """The line past ROSTER_MAX (G1 item 23): how many more application
    agents it can ask, and that list_agents gives them with their job lines."""
    return json.dumps({"more": more, "note": f"{more} more application agents you can ask are "
                                             f"not listed here; list_agents gives them with "
                                             f"their job lines."})


def roster_lines(texts: dict, me: str, live: list[dict]) -> list[str]:
    """The roster of agent `me` (G1 item 23): every voice agent in `live`,
    with its role line, then the application agents in it, each as a
    routing rule (app_roster_line), ROSTER_MAX lines in all. When they do
    not all fit, application lines give way first and one line in their
    place says how many more application agents there are and that
    list_agents gives them; no voice agent is ever dropped for it. With
    ROSTER_MAX voice agents (the most there can be) and any application
    agent, that count line is one past ROSTER_MAX. `live` entries with
    "app" true are application agents ({"job"}); "listen" false leaves the
    wake phrase out."""
    voice, apps = [], []
    for a in live:
        if a.get("id") == me:
            continue
        phrase = a.get("phrase") if a.get("listen", True) is not False else ""
        if a.get("app"):
            apps.append(app_roster_line(a.get("label"), phrase, a.get("job", "")))
        else:
            voice.append(roster_line(a.get("label"), phrase,
                                     texts.get(a.get("id"), {}).get("role.md", "")
                                     if isinstance(texts, dict) else ""))
    if not apps:
        return voice[:ROSTER_MAX]
    if len(voice) + len(apps) <= ROSTER_MAX:
        return voice + apps
    room = max(0, ROSTER_MAX - len(voice) - 1)
    return voice + apps[:room] + [roster_more_line(len(apps) - room)]


def parts_from(texts: dict, me: str, name: str, live: list[dict], off=frozenset(),
               communal_on: bool = True, notes: dict | None = None, never=()) -> dict:
    """The folder pieces of one agent's prompt (merged plan, section 3.6),
    each already within its budget, from folder texts as snapshot() gives
    them. Pure: the daemon calls it with what it last read, the bench and
    the CLI with what they read now, so all three build the same thing.

    `me` is the agent's folder id and `name` its display name. `live` is
    every reachable agent as {"id": folder id, "label", "phrase"}: the
    roster lists each of them but `me`, with its role line. `skills` is the
    index of its skills (Phase 13), less those switched off for it (`off`,
    skill_set's: phase M11), which the adapter tells only a backend
    that cannot load skills itself. Instructions and the Omarchy commands
    are not here; they reach the adapter as before.
    Keys with nothing in them are empty, so the preamble leaves no header.

    `communal_on` False is an agent opted out of Communal (phase M15,
    `communalOff`): no rules, no defaults and no communal skill in its index
    -- exactly what it would be told were the communal folder empty. Its
    `notes` (notes.index_for: names only, told where it has the notes tools)
    keep the communal ones, as the tools do. `never` is the shared "never
    touch" list, told to every agent, opted out of Communal or not."""
    comm = (texts.get(COMMUNAL, {}) if isinstance(texts, dict) and communal_on else {})
    own = texts.get(me, {}) if isinstance(texts, dict) else {}
    roster = roster_lines(texts, me, live)
    try:
        index = skills_index(skill_set(skills_from(texts, me),
                                       skills_from(texts, COMMUNAL) if communal_on else [], off))
    except AgentFsError:
        index = ""
    import hold
    waiting = hold.note(me)
    return {**({"waiting": waiting} if waiting else {}),
            "rules": comm.get("rules.md", ""),
            "defaults": comm.get("defaults.md", ""),
            "personality": own.get("personality.md", ""),
            "name": name, "roster": roster, "notes": notes or {},
            # Told only by a backend that loads no skills itself (Phase 13).
            "skills": index, **({"never": list(never)} if never else {})}


def live_from_state() -> set[str] | None:
    """The folder ids the running daemon can reach now, from its state file:
    the main agent and each extra agent it publishes with no problem. None
    when no daemon is running or the file cannot be read."""
    try:
        state = json.loads((paths.RUNTIME_DIR / "state").read_text())
        crew = state.get("crew")
        if state.get("state") in (None, "off") and not crew:
            return None
        ids = {MAIN} | {c["id"] for c in [*(crew or []), *(state.get("app_agents") or [])]
                        if isinstance(c, dict) and isinstance(c.get("id"), str)
                        and not c.get("problem")}
    except (OSError, ValueError, AttributeError, TypeError):
        return None
    return ids


def _configured(cfg, live_ids=None) -> list[dict]:
    """Every agent the settings have switched on, as parts_from's `live`,
    main first; with `live_ids`, only those (folder ids). For the bench and
    the CLI; the daemon passes its own crew. With no `live_ids`, whatever
    the running daemon says it can reach, so the bench and `agents preview`
    build the roster the daemon builds; all switched on agents when no
    daemon is running."""
    if live_ids is None:
        live_ids = live_from_state()
    phrase = " ".join(cfg.get_str("phrase").lower().split())
    every = [{"id": MAIN, "label": cfg.main_label(phrase), "phrase": phrase}]
    every += [{"id": a["id"], "label": a["label"], "phrase": a["name"],
               "listen": a.get("listen", True) is True}
              for a in cfg.agents()]
    # E4a: the application agents approved now (G1 item 22), after the
    # voice agents, each with its job line for its routing rule (item 23).
    every += [{"id": a["id"], "label": a["label"], "phrase": a["name"], "app": True,
               "job": a.get("job", ""), "listen": a.get("listen") is True}
              for a in _app_agents(cfg)]
    if live_ids is not None:
        every = [a for a in every if a["id"] in set(live_ids)]
    return every


def _app_agents(cfg) -> list[dict]:
    """cfg.app_agents(), or none for a settings object without it or one
    that cannot be read: an application agent is never listed on a guess."""
    apps = getattr(cfg, "app_agents", None)
    if not callable(apps):
        return []
    try:
        return [a for a in apps() if isinstance(a, dict) and a.get("kind") == "app"]
    except Exception:           # noqa: BLE001
        return []


def roster(cfg, live_ids=None) -> list[dict]:
    """Every agent with its role line, as the roster tells the others, and
    the generated half of its description (Phase 13): its program, the
    tools it can use now (switched on and usable by that program) and the
    skills it is given. From the same resolution as catalog(), so turning
    Chrome off for an agent changes what this says about it at once."""
    texts = snapshot()[1]
    comm = skills_from(texts, COMMUNAL)
    out = []
    for a in _configured(cfg, live_ids):
        program = program_of(a["id"], cfg)
        switched = cfg.tools_for(a["id"])
        tools = [k for k in TOOL_ROWS if switched[k] and not _why_not(k, program)]
        if a.get("app"):
            # Its skills and job line as approved: it has no agent folder.
            out.append({**a, "role": " ".join(str(a.get("job", "")).split()),
                        "program": program, "tools": tools,
                        "skills": list(next((s.get("skills") or [] for s in _app_agents(cfg)
                                             if s["id"] == a["id"]), []))})
            continue
        given = [] if program == "endpoint" or not _runnable(program) else [
            s["name"] for s in skill_set(skills_from(texts, a["id"]), comm,
                                         cfg.skills_off_for("" if a["id"] == MAIN else a["id"]),
                                         cfg.takes_communal(a["id"]))
            if s["delivered"]]
        out.append({**a, "role": " ".join(texts.get(a["id"], {}).get("role.md", "").split()),
                    "program": program, "tools": tools, "skills": given})
    return out


# --- what an agent can use (Phase 13) -------------------------------------------

#: The three switched tools, in the order the pages list them.
TOOL_ROWS = {"desktop": "Desktop tools", "browser": "Browser (Claude in Chrome)",
             "omarchySkill": "Omarchy commands",
             "agentvoiceSkill": "How Agent Voice works"}
#: Which programs can take which tool. Held to the adapters by a test:
#: desktop tools need Agent Voice's MCP server (Claude Code, Codex), the
#: browser is Claude Code's own, and only Claude Code loads a plugin folder.
DESKTOP_PROGRAMS = ("claude", "codex")
BROWSER_PROGRAMS = ("claude",)
PLUGIN_PROGRAMS = ("claude",)
#: The programs that take the notes tools (crew_mcp.py, Phase 14): the two
#: that take Agent Voice's MCP server. ui/ToolSwitches.qml holds a copy.
NOTES_PROGRAMS = ("claude", "codex")
#: The programs that can *start* collaboration (Phase 16): the two that take
#: Agent Voice's crew server. Any reachable agent can *receive* it, because
#: receiving is a turn with a prompt.
COLLAB_PROGRAMS = ("claude", "codex")
#: What each `collaboration` level does, in the words the page uses.
COLLAB_SAYS = {
    "off": "Starts nothing with other agents: the tools are not offered to it.",
    "ask": "Asks you first, on screen and out loud, before it asks, gives work to, passes to "
           "or messages another agent.",
    "announce": "Says out loud when it gives work to or passes to another agent, with three "
                "seconds to say stop; questions and messages go quietly, shown on screen.",
    "allow": "Works with the other agents quietly; it is still shown on screen, in the chat "
             "and in the audit log. Sending anything to an endpoint is still said out loud.",
}
#: What each `chatSearch` scope does (master plan, M20), in the page's words.
CHATS_SAYS = {
    "off": "Has no chat tools.",
    "own": "Searches and reads its own saved chats and the ones shared with it.",
    "all": "Searches and reads every saved chat, every agent's.",
}
PROGRAM_LABELS = {"claude": "Claude Code", "codex": "Codex", "gemini": "Gemini",
                  "agy": "Antigravity", "antigravity": "Antigravity",
                  "antigravity-cli": "Antigravity", "copilot": "Copilot",
                  "endpoint": "An endpoint"}


#: Programs that read MCP servers from settings of their own, which the
#: detector does not read and the adapters do not switch (phase M10): said on
#: the Tools & skills tab rather than left for the list to imply.
UNMANAGED_MCP = {
    "gemini": "Gemini also starts the MCP servers in its own settings (~/.gemini/settings.json); "
              "Agent Voice does not switch those.",
    "agy": "Antigravity also starts the MCP servers in its own settings; Agent Voice does not "
           "switch those.",
    "copilot": "Copilot also starts the MCP servers in its own settings; Agent Voice does not "
               "switch those.",
}


def program_of(agent_id: str, cfg) -> str:
    """The program an agent runs, as Omarchy spells it, "endpoint" for an
    OpenAI-compatible endpoint, "" when none is chosen. The main agent's is
    its own setting, else Omarchy's default, unless its endpoint answers."""
    me = folder_id(agent_id)
    if me == MAIN:
        if cfg.main_endpoint() is not None:
            return "endpoint"
        from adapters import main_program
        return main_program(cfg.get_str("mainProgram")) or ""
    spec = next((a for a in cfg.all_agents() if a["id"] == me), None)
    if spec is None:
        # E4a (G1 item 22 row 23): an application agent approved now runs
        # the program the person chose for it, else its manifest's.
        spec = _app_spec_of(me, cfg)
    return (spec or {}).get("agent") or ""


def level_of(agent_id: str, cfg, program: str) -> str:
    """Its permission level: the main agent's is kept per program."""
    me = folder_id(agent_id)
    if me == MAIN:
        return cfg.level_for(program)
    spec = next((a for a in cfg.all_agents() if a["id"] == me), None)
    if spec is None:
        # E4a (G1 item 22 row 24): the level the person granted it.
        spec = _app_spec_of(me, cfg)
    return (spec or {}).get("level") or "ask"


def _app_spec_of(agent_id: str, cfg) -> dict | None:
    """The spec of the application agent `agent_id` approved now, else None."""
    by_id = getattr(cfg, "agent_by_id", None)
    if not callable(by_id):
        return None
    try:
        spec = by_id(agent_id)
    except Exception:           # noqa: BLE001
        return None
    return spec if isinstance(spec, dict) and spec.get("kind") == "app" else None


def _label(program: str) -> str:
    return PROGRAM_LABELS.get(program, program or "No program")


def _runnable(program: str) -> bool:
    """A program Agent Voice can run: an adapter of its own, a CLI template,
    or an endpoint. Omarchy's default may name one it cannot (Phase 13
    review: "opencode" was described as told a skills index)."""
    from adapters import CLI_TEMPLATES, REGISTRY
    return program == "endpoint" or program in REGISTRY or program in CLI_TEMPLATES


def _why_not(key: str, program: str) -> str:
    """Why this program cannot use the tool `key`, "" when it can."""
    if program == "endpoint":
        return "An endpoint runs nothing on this machine."
    if not program:
        return "No program is chosen for it."
    if not _runnable(program):
        return f"Agent Voice cannot run {program}, so it answers nothing."
    if key == "desktop" and program not in DESKTOP_PROGRAMS:
        return f"{_label(program)} cannot take Agent Voice's tools; only Claude Code and Codex can."
    if key == "browser" and program not in BROWSER_PROGRAMS:
        return "Only Claude Code can use Claude in Chrome."
    return ""


def _commands_ask(program: str, level: str) -> str:
    """Whether running a command asks first, which is how a skill's or the
    Omarchy skill's commands are run."""
    if level == "trusted":
        return "Runs commands without asking."
    if program == "claude":
        return "Asks before running a command."
    if program == "codex":
        return "Runs read-only: a command that changes something is refused."
    return f"Held in {_label(program)}'s safest mode, which cannot ask."


def _asks(key: str, program: str, level: str) -> str:
    if key == "desktop":
        return ("Acts without asking, except a screenshot, which is asked about every time."
                if level == "trusted" else
                "Asks before a change; a screenshot is asked about every time.")
    if key == "browser":
        return ("Reads and clicks without asking; sending, buying or posting is still asked about."
                if level == "trusted" else
                "Asks before acting; sending, buying or posting is asked about at every level.")
    if key == "agentvoiceSkill":
        # A reference that explains and starts nothing (phase M14): nothing
        # to ask about, so no line saying it asks before running a command.
        return ""
    return _commands_ask(program, level)


def delivery_of(program: str) -> tuple[str, str]:
    """How a program is given Agent Voice's skills, and that in words:
    "plugin" (Claude Code loads them from the folder made for it), "index"
    (told a list, reads a file when it needs one) or "none"."""
    if program == "endpoint":
        return "none", "An endpoint runs nothing on this machine, so it is given no skills."
    if not program:
        return "none", "No program is chosen for it."
    if not _runnable(program):
        return "none", f"Agent Voice cannot run {program}, so it answers nothing."
    if program in PLUGIN_PROGRAMS:
        return "plugin", "Claude Code loads each skill itself when a request needs it."
    return "index", (f"{_label(program)} is told a list of Agent Voice's skills and reads a "
                     "skill's file when it needs it.")


def catalog(agent_id: str, cfg) -> dict:
    """Everything an agent can be given, as the Tools & skills tab shows
    it (merged plan, Phase 13): each tool with whether it is switched on
    (and whether that is its own switch or the setting for every agent),
    whether its program can use it and why not, and whether it asks first
    at its level; then each skill, its own and the communal ones, with its
    problem, whether another of the same name hides it, and how it is
    given. Read now, from the settings and the folders."""
    me = folder_id(agent_id)
    program = program_of(agent_id, cfg)
    level = level_of(agent_id, cfg, program)
    from runtime import TOOL_GLOBALS, tool_choices
    if me == MAIN:
        choices = tool_choices(cfg["mainTools"])
    else:
        spec = next((a for a in cfg.all_agents() if a["id"] == me), None)
        choices = (spec or {}).get("tools") or tool_choices(None)
    switched = cfg.tools_for(agent_id if me != MAIN else "")
    tools = []
    for key, label in TOOL_ROWS.items():
        why = _why_not(key, program)
        how = ""
        if key in ("omarchySkill", "agentvoiceSkill") and not why:
            how = ("Loaded as a skill when a request needs it." if program in PLUGIN_PROGRAMS
                   else "A list of the commands, in what it is told." if key == "omarchySkill"
                   else "One line for each of its two skills, saying where to read it.")
        tools.append({"key": key, "label": label, "choice": choices[key],
                      "global": cfg.get_bool(TOOL_GLOBALS[key]), "on": switched[key],
                      "can": not why, "why_not": why, "how": how,
                      "asks": _asks(key, program, level) if not why else ""})
    delivery, how = delivery_of(program)
    if program == "endpoint" or not program or not _runnable(program):
        notes_why = _why_not("notes", program)
    elif program not in NOTES_PROGRAMS:
        notes_why = "Notes need Claude Code or Codex."
    else:
        notes_why = ""
    may = cfg.notes_write_for(me if me != MAIN else "")
    notes_row = {"can": not notes_why, "why_not": notes_why,
                 "write": "allow" if may else "deny",
                 "asks": ("" if notes_why else
                          "Reads without asking; may not write." if not may else
                          "Reads and writes without asking." if level in ("edits", "trusted") else
                          "Reads without asking; asks before each write.")}
    start = cfg.collaboration_for(me if me != MAIN else "")
    accepts = cfg.accepts_work_for(me if me != MAIN else "")
    collab_why = notes_why if notes_why else (
        "" if program in COLLAB_PROGRAMS else
        f"{_label(program)} can be asked and given work, but cannot start any: only Claude "
        f"Code and Codex can.")
    collab_row = {"can_start": not collab_why, "why_not": collab_why, "level": start,
                  "says": COLLAB_SAYS.get(start, "") if not collab_why else "",
                  "accepts": accepts,
                  "receives": ("Other agents may ask it questions, give it tasks and pass it "
                               "a conversation; it works at its own permission level."
                               if accepts else
                               "Other agents may ask it questions, but not give it tasks or "
                               "pass it a conversation.")
                  if program and _runnable(program) or program == "endpoint" else ""}
    # Master plan M20: which saved chats its chat tools reach. The program
    # that takes them is the one that takes the notes tools; quarantine (or a
    # quarantine that cannot be read) gives it none, whatever the scope says.
    scope = cfg.chat_search_for(me if me != MAIN else "")
    try:
        held = cfg.quarantined()
    except Exception:           # noqa: BLE001 -- unreadable holds
        held = None
    chats_why = notes_why
    if not chats_why and (held is None or me in held):
        chats_why = ("Quarantined, so it can search no chat." if held is not None else
                     "The crew settings can't be read, so it can search no chat.")
    chats_row = {"can": not chats_why, "why_not": chats_why, "scope": scope,
                 "says": CHATS_SAYS.get(scope, "") if not chats_why else ""}
    # Phase M11: its own skills, the communal ones and the ones its CLI
    # finds by itself, each with its switch (skillsOff) and whether it is
    # really given; and every skill on the machine in its owner's lane.
    import skillscan
    own = skills(me) if me != COMMUNAL else []
    off = cfg.skills_off_for("" if me == MAIN else me)
    try:
        found = skillscan.scan()
        skills_error = ""
    except Exception as e:      # noqa: BLE001 -- shown on the tab
        found = {"skills": [], "problems": [], "ms": 0}
        skills_error = f"the skill scan failed ({type(e).__name__})"
    communal_on = cfg.takes_communal(me)
    entries = skillscan.agent_view(program, off, own, skills(COMMUNAL), found["skills"], delivery,
                                   communal_on)
    # Phase M31: which of them are communal, a grouping over every agent
    # (skillscan.grouping), and one card per name in its section. Nothing
    # here changes what the agent is given.
    try:
        group = skillscan.grouping(cfg, found)
        shared = skillscan.communal_names(group["rows"])
        grouping_readable = group["readable"]
    except Exception as e:      # noqa: BLE001 -- shown on the tab
        shared, grouping_readable = set(), True
        skills_error = skills_error or f"reading which skills are communal failed ({type(e).__name__})"
    skill_cards = skillscan.cards(entries, shared, communal_on, me)
    # Phase M10: the tools found on this machine, as this agent has them.
    # A scan that fails lists nothing (and says why): nothing is on then.
    import tooldetect
    spec = None if me == MAIN else next((a for a in cfg.all_agents() if a["id"] == me), None)
    project = cfg.get_str("projectDir") if me == MAIN else str((spec or {}).get("projectDir") or "")
    try:
        scanned = tooldetect.scan_cached(cfg)
        detected = tooldetect.rows(cfg, "" if me == MAIN else me, program, level, project,
                                   scanned, tooldetect.read_live())
        scan = {"problems": scanned.get("problems") or [], "files_read": scanned.get("files_read", 0),
                "ms": scanned.get("ms", 0), "keyed": bool(scanned.get("keyed")), "error": ""}
    except Exception as e:      # noqa: BLE001 -- shown on the tab
        detected = []
        scan = {"problems": [], "files_read": 0, "ms": 0, "keyed": False,
                "error": f"the scan failed ({type(e).__name__})"}
    return {"agent": me, "program": program, "program_label": _label(program),
            "level": level, "tools": tools, "notes": notes_row, "collab": collab_row,
            "chats": chats_row,
            "skills": entries,
            "skill_cards": skill_cards,
            "builtin_skills": skillscan.builtin(cfg, me),
            "takes_communal": communal_on,
            "skills_readable": off is not None,
            "communal_readable": grouping_readable,
            "skills_error": skills_error,
            "skills_problems": found.get("problems") or [],
            "skills_note": skillscan.UNMANAGED.get(program, ""),
            "delivery": delivery, "delivery_how": how,
            "skills_asks": _commands_ask(program, level) if delivery != "none" else "",
            "detected": detected, "scan": scan,
            "notice": tooldetect.notice(me, detected),
            "detected_note": UNMANAGED_MCP.get(program, "")}


def parts(agent_id: str, cfg, live_ids=None) -> dict:
    """parts_from() for the agent known inside the daemon by `agent_id`
    ("" or "main" for the main agent), read from the folders now."""
    me = folder_id(agent_id)
    live = _configured(cfg, live_ids)
    name = next((a["label"] for a in live if a["id"] == me), me)
    if me != MAIN and not any(a["id"] == me for a in live):
        spec = cfg.agent_by_id(me)
        name = spec["label"] if spec else me
    if any(a.get("app") for a in live):
        # An application agent is on a roster only along a link to it (G1
        # item 22 row 4); one has no roster at all (no links out).
        try:
            reach = cfg.crew().reach(me)
        except Exception:       # noqa: BLE001 -- unreadable: no link
            reach = {}
        mine_is_app = any(a["id"] == me and a.get("app") for a in live)
        live = [a for a in live if a["id"] == me
                or (not mine_is_app and (not a.get("app") or a["id"] in reach))]
    return parts_from(snapshot()[1], me, name, live,
                      cfg.skills_off_for("" if me == MAIN else me),
                      cfg.takes_communal(me), _notes_index(me), never=cfg.never_touch()[0])


def _notes_index(me: str) -> dict:
    import notes                # it imports this module
    return notes.index_for(me, block=True)


def preview(agent_id: str, cfg, live_ids=None) -> list[dict]:
    """What the agent is told, piece by piece, in the order it is told it:
    label, where it comes from, and the text. For the Agents page
    (Phase 12) and `agents preview`.

    The spoken style is given in full, since it is what most often explains
    how an agent answered. The Omarchy commands are named with no text: a
    Claude agent loads them as a skill, and the list the others get runs to
    thousands of characters of command names."""
    from adapters.base import SPOKEN_STYLE
    me = folder_id(agent_id)
    p = parts(agent_id, cfg, live_ids)
    # all_agents(): a switched off agent's page shows what it would be told.
    spec = None if me == MAIN else next((a for a in cfg.all_agents() if a["id"] == me), None)
    legacy = (cfg["agentInstructions"] if me == MAIN else (spec or {}).get("instructions", ""))
    endpoint = (cfg.main_endpoint() is not None if me == MAIN
                else (spec or {}).get("agent") == "endpoint")
    out = [{"label": "Spoken style", "source": "built in", "text": SPOKEN_STYLE}]
    if p["rules"]:
        out.append({"label": "Rules for every agent", "source": "communal/rules.md",
                    "text": p["rules"]})
    if p["defaults"]:
        out.append({"label": "Defaults", "source": "communal/defaults.md",
                    "text": p["defaults"]})
    if p["name"]:
        from adapters.base import name_line
        out.append({"label": "Its name", "source": "its name in the settings",
                    "text": name_line(p["name"])})
    if p["personality"]:
        out.append({"label": f"About you, {p['name']}",
                    "source": f"agents/{me}/personality.md", "text": p["personality"]})
    own = instructions_for(agent_id if agent_id != MAIN else "", legacy)
    if own:
        out.append({"label": "Standing instructions",
                    "source": f"agents/{me}/instructions.md", "text": own})
    # Phase 13: a backend with no skills of its own is told the index; Claude
    # Code is told nothing and loads them itself; an endpoint gets none.
    program = program_of(agent_id, cfg)
    if not endpoint and program and not _runnable(program):
        pass                            # it answers nothing, so is told nothing
    elif not endpoint and program in PLUGIN_PROGRAMS:
        names = [s["name"] for s in skill_set(skills(me), skills(COMMUNAL),
                                              cfg.skills_off_for("" if me == MAIN else me),
                                              cfg.takes_communal(me))
                 if s["delivered"]]
        if names:
            out.append({"label": "Skills", "source": "skills folders", "text": "",
                        "note": "Loaded by Claude Code when a request needs one: "
                                + ", ".join(names) + "."})
    elif not endpoint and p["skills"]:
        from adapters.base import SKILLS_HEAD
        out.append({"label": "Skills", "source": "skills folders",
                    "text": SKILLS_HEAD + p["skills"]})
    # An endpoint runs nothing here, so it is told no commands (Settings,
    # "Omarchy skill").
    if cfg.tools_for(agent_id if me != MAIN else "")["omarchySkill"] and not endpoint:
        out.append({"label": "Omarchy commands and keybindings", "source": "built in",
                    "text": ""})
    # Phase M14: how Agent Voice itself works, when switched on for it.
    if cfg.tools_for(agent_id if me != MAIN else "")["agentvoiceSkill"] and not endpoint:
        out.append({"label": "How Agent Voice works", "source": "built in", "text": ""})
    if not endpoint and program in NOTES_PROGRAMS:
        from adapters.base import notes_text
        index = notes_text(p["notes"])
        if index:
            out.append({"label": "Notes", "source": "the notes folders", "text": index})
    if p["roster"]:
        out.append({"label": "Other agents here", "source": "each agent's role.md",
                    "text": "\n".join(p["roster"])})
    return out


# --- the whole prompt, as sent (phase M15) -----------------------------------------

#: Each piece of the preamble as Communal → Preview names it: label, where
#: it comes from, and how it stands against the others. The precedence is
#: what the piece's own header tells the model (adapters.base), nothing
#: stronger: every piece is text a model is asked to follow, not a lock.
PIECES = {
    "style": ("Spoken style", "built in",
              "How every spoken reply is written. First, so it is read before anything else."),
    "rules": ("Rules for every agent", "communal/rules.md",
              "Told as rules for every agent. Nothing later in the prompt is said to override them."),
    "defaults": ("Defaults", "communal/defaults.md",
                 "Told that its own standing instructions win where the two differ."),
    "never": ("Never touch", "Communal → Rules & defaults",
              "Told to every agent. The Communal page says what holds them to it."),
    "name": ("Its name", "its name in the settings", "Told to every agent."),
    "waiting": ("What waits for you", "built in",
                "Only while a change to it waits for you to confirm it."),
    "personality": ("About it", "personality.md", "Who it is: its name and manner."),
    "instructions": ("Standing instructions", "instructions.md",
                     "From you, for every reply. They win over the communal defaults."),
    "skills": ("Skills", "skills folders",
               "An index: it reads a skill's file when a request needs it."),
    "skill_text": ("Omarchy commands and how Agent Voice works", "built in",
                   "Reference: what it may suggest or look up."),
    "clis": ("Command-line tools", "Communal → Tools and its own Tools & skills",
             "Which found tools it may use and which are switched off: told, not enforced."),
    "notes": ("Notes", "the notes folders",
              "The names of the notes it can read, never their text."),
    "roster": ("Other agents here", "each agent's role.md",
               "Information about the agents its crew links let it reach, never instructions."),
    "where": ("Where it writes", "its approved manifest's changes",
              "An application agent's home folder, working folder and declared files: "
              "the only ones it may change for another agent."),
}


class _Told:
    """Stands in for the agent's adapter so its own preamble builder runs
    over exactly the attributes the daemon sets (parts, instructions,
    skill_text, clis_on, clis_off), with the class's own takes_skill_text
    and has_tools. Nothing is started and nothing checked as available."""


def prompt(agent_id: str, cfg, live_ids=None) -> dict:
    """What `agent_id`'s adapter puts ahead of every request (phase M15,
    Communal → Preview): each piece with its source and precedence, and the
    total, built by the adapter's own preamble builder (base.Adapter.
    preamble_pieces) over what the daemon hands it. Plus what is given
    beside the prompt (skills a Claude agent loads itself), which is not
    in the count because it is not sent unless a request needs it.

    The roster names only the agents the crew links let it reach, as the
    daemon's does (agents preview does not filter it: M15 notes)."""
    from adapters import REGISTRY, CLI_TEMPLATES
    from adapters.base import Adapter
    from adapters.cli_agent import CliAgent
    from adapters.openai_compat import OpenAICompatible
    me = folder_id(agent_id)
    aid = "" if me == MAIN else me
    spec = None if me == MAIN else next((a for a in cfg.all_agents() if a["id"] == me), None)
    if me != MAIN and spec is None:
        raise AgentFsError(f"no agent {agent_id!r} in the settings")
    program = program_of(me, cfg)
    endpoint = (cfg.main_endpoint() if me == MAIN
                else (spec or {}).get("endpoint") if (spec or {}).get("agent") == "endpoint"
                else None)
    if program == "endpoint" and not endpoint:
        cls, has_tools = None, False            # half filled: nothing runs
    elif endpoint:
        cls, has_tools = OpenAICompatible, endpoint.get("is_agent") is True
    else:
        cls = REGISTRY.get(program) or (CliAgent if program in CLI_TEMPLATES else None)
        has_tools = bool(getattr(cls, "has_tools", True)) if cls else False
    communal_on = cfg.takes_communal(me)
    # The roster the daemon builds: reachable now, then only along a link.
    live = _configured(cfg, live_ids)
    try:
        reach = cfg.crew().reach(me)
    except Exception:           # noqa: BLE001 -- an unreadable list reaches nobody
        reach = {}
    name = next((a["label"] for a in live if a["id"] == me), None)
    if name is None:
        name = spec["label"] if spec else me
    mine = [a for a in live if a["id"] == me or a["id"] in reach]
    parts_now = parts_from(snapshot()[1], me, name, mine,
                           cfg.skills_off_for(aid), communal_on, _notes_index(me),
                           never=cfg.never_touch()[0])
    legacy = cfg["agentInstructions"] if me == MAIN else (spec or {}).get("instructions", "")
    told = type("Told", (_Told, Adapter), {
        "available": lambda self: True, "send": lambda self, text, session_id=None: iter(()),
        "takes_skill_text": bool(getattr(cls, "takes_skill_text", True)) if cls else False,
        "has_tools": has_tools,
        "crew_tools": not endpoint and program in NOTES_PROGRAMS})()
    told.spoken = True
    told.parts = parts_now
    told.instructions = instructions_for(aid, legacy)
    tools = cfg.tools_for(aid)
    if told.takes_skill_text and told.has_tools:
        import agentvoice_skill
        import omarchy_skill
        told.skill_text = "\n\n".join(t for t in (
            omarchy_skill.instructions() if tools["omarchySkill"] else "",
            agentvoice_skill.instructions(off=cfg.skills_off_for(aid))
            if tools["agentvoiceSkill"] else "") if t)
    if told.has_tools and cls is not None:
        try:
            import tooldetect
            project = cfg.get_str("projectDir") if me == MAIN else str((spec or {}).get("projectDir") or "")
            scanned, defs = tooldetect.scan_cached(cfg, with_defs=True)
            got = tooldetect.delivery(cfg, aid, program, project, scanned, defs)
            told.clis_on, told.clis_off = list(got["clis_on"]), list(got["clis_off"])
        except Exception:       # noqa: BLE001 -- as the daemon: nothing given on a guess
            told.clis_on, told.clis_off = [], []
    pieces = []
    for key, text in told.preamble_pieces():
        label, source, how = PIECES[key]
        if key == "personality":
            label, source = f"About you, {name}", f"agents/{me}/personality.md"
        elif key == "instructions":
            source = f"agents/{me}/instructions.md"
        elif key == "skill_text":
            label = " and ".join(x for x, on in (("Omarchy commands", tools["omarchySkill"]),
                                                 ("how Agent Voice works", tools["agentvoiceSkill"]))
                                 if on) or label
            label = label[0].upper() + label[1:]
        pieces.append({"key": key, "label": label, "source": source, "precedence": how,
                       "text": text, "chars": len(text)})
    head = told.preamble()
    beside = []
    if cls is not None and not endpoint and not told.takes_skill_text and told.has_tools:
        names = [s["name"] for s in skill_set(skills(me) if _valid_agent(me) or me == MAIN else [],
                                              skills(COMMUNAL) if communal_on else [],
                                              cfg.skills_off_for(aid)) if s["delivered"]]
        import agentvoice_skill
        off = cfg.skills_off_for(aid) or ()
        names += ["omarchy"] if tools["omarchySkill"] else []
        names += [n for n in agentvoice_skill.NAMES if tools["agentvoiceSkill"] and n not in off]
        if names:
            beside.append({"label": "Skills it loads itself", "source": "its plugin folder",
                           "text": "", "note": "Loaded by " + _label(program) + " when a request "
                           "needs one, so not counted above: " + ", ".join(names) + "."})
    return {"agent": me, "label": name, "program": program, "program_label": _label(program),
            "takes_communal": communal_on, "pieces": pieces, "beside": beside,
            "total": len(head), "separators": max(0, len(pieces) - 1) * 2,
            "runs": cls is not None and (endpoint is not None or _runnable(program))}


# --- migration (Phase 10) ----------------------------------------------------

#: Bumped when a later release has more to move. Recorded in .state.json
#: only after a whole pass succeeded, so a pass cut short is done again.
MIGRATION_VERSION = 1


def _state_path() -> Path:
    return paths.AGENTS_DIR / ".state.json"


def migration_state() -> dict:
    """What .state.json says, or {} when it is missing or unreadable."""
    try:
        _no_link(paths.AGENTS_DIR)
        got = json.loads(_decode(*_read_bytes(_state_path())))
    except (OSError, ValueError, AgentFsError):
        return {}
    return got if isinstance(got, dict) else {}


def _plan(cfg) -> tuple[list[dict], list[dict]]:
    """Which folders the settings call for, each with its old instructions,
    and which agents get none and why. Reads `cfg`; never writes it."""
    want = [{"id": MAIN, "label": "main agent",
             "legacy": instructions_text(cfg["agentInstructions"])}]
    skipped = []
    accepted = cfg.all_agents()
    for spec in accepted:
        if spec["id"] == COMMUNAL:
            skipped.append({"id": spec["id"], "label": spec["label"],
                            "reason": "its id is 'communal', the shared folder's name; "
                                      "it gets a folder once its id is changed"})
            continue
        want.append({"id": spec["id"], "label": spec["label"],
                     "legacy": spec.get("instructions", ""),
                     "enabled": spec.get("enabled", True)})
    raw = cfg["voiceAgents"]
    dropped = (sum(1 for e in raw if isinstance(e, dict)) - len(accepted)
               if isinstance(raw, list) else 0)
    if dropped > 0:
        skipped.append({"id": "", "label": "",
                        "reason": f"{dropped} entr{'y' if dropped == 1 else 'ies'} in "
                                  f"voiceAgents the settings do not accept (a name that "
                                  f"cannot be heard, or a second claim on a name or id)"})
    return want, skipped


def settings_were_read(cfg) -> bool:
    """Whether `cfg` holds this widget's entry from shell.json, rather than
    the defaults it falls back to when the file is missing, mid-write or
    broken. Migration copies settings into files that then win over them,
    so it must never copy the defaults' empty instructions over real ones."""
    return str(getattr(cfg, "source", "")).startswith("shell.json[")


def migrate(cfg, dry_run: bool = False, settings_read: bool = True) -> dict:
    """Make every agent's folder and the communal folder, and copy the old
    instructions settings into them. Safe to run on every start.

    - `communal/` from its template; `agents/main/` and one folder per
      agent the settings accept, switched off ones included;
    - each file is written **only when it does not exist yet**: never
      overwritten, so a second run, or a run after the person has edited or
      emptied a file, changes nothing;
    - `instructions.md` gets the old setting when it has text, else the
      template, and every write is a saved version (who: `migration`), so a
      migrated file never reads as changed outside Settings;
    - **shell.json is never written.** The old values stay where they are,
      for an older build to find;
    - `.state.json` records the version last, and only when every folder
      was done, so a pass cut short by a kill is finished on the next start.

    With `dry_run` nothing is made or written; the report says what would
    be. A folder that cannot be made (a symlink in the way, a full disk) is
    reported and the others go on.

    `settings_read` False (see settings_were_read) makes the communal folder
    only: with no settings read there is nothing to copy, and an empty
    `instructions.md` made now would hide the real setting for good. It is
    reported as a problem, so nothing is recorded and the next start tries
    again."""
    want, skipped = _plan(cfg) if settings_read else ([], [])
    report = {"dry_run": dry_run, "version": MIGRATION_VERSION,
              "was": migration_state().get("migrated", 0),
              "communal": [], "folders": [], "skipped": skipped,
              "problems": [], "recorded": False}
    templates = _templates("agent")

    def one(target: str, files: dict[str, str]) -> list[str]:
        made = []
        for name, text in files.items():
            path, _ = _resolve(target, name)
            if os.path.lexists(path):
                continue
            if not dry_run:
                try:
                    _write_locked(target, name, text, "missing", "migration")
                except Conflict:
                    continue            # appeared meanwhile: it is the truth
            made.append(name)
        return made

    with (contextlib.nullcontext() if dry_run else _locked()):
        try:
            report["communal"] = one(COMMUNAL, _templates("communal"))
        except (OSError, AgentFsError) as e:
            report["problems"].append(f"communal: {e}")
        if not settings_read:
            report["problems"].append(
                "the settings in shell.json could not be read, so no agent folder "
                "was made; agents are told the old settings until the next start")
        for w in want:
            files = dict(templates)
            legacy = w["legacy"]
            if legacy:
                files["instructions.md"] = legacy
            entry = {"id": w["id"], "label": w["label"], "made": [],
                     "instructions": ""}
            try:
                had = os.path.lexists(_resolve(w["id"], "instructions.md")[0])
                entry["made"] = one(w["id"], files)
            except (OSError, AgentFsError) as e:
                report["problems"].append(f"{w['id']}: {e}")
                entry["instructions"] = "not migrated"
                report["folders"].append(entry)
                continue
            if had:
                entry["instructions"] = "kept the existing file"
            elif legacy:
                entry["instructions"] = f"copied {len(legacy)} characters"
            else:
                entry["instructions"] = "none set"
            report["folders"].append(entry)
        if not dry_run and not report["problems"]:
            try:
                paths.private_dir(paths.AGENTS_DIR)
                _no_link(_state_path())
                state = {"migrated": MIGRATION_VERSION,
                         "at": int(time.time())}
                _atomic_write(_state_path(), json.dumps(state).encode("utf-8"))
                report["recorded"] = True
            except (OSError, AgentFsError) as e:
                report["problems"].append(f"the migration state: {e}")
    return report


def migration_lines(report: dict, changes_only: bool = False) -> list[str]:
    """The report in a few lines, for the journal and the CLI. Names, ids,
    file names and sizes: never instruction text. `changes_only` leaves out
    the folders that were already complete."""
    lines = []
    verb = "would make" if report["dry_run"] else "made"
    if report["communal"]:
        lines.append(f"communal: {verb} {', '.join(report['communal'])}")
    for f in report["folders"]:
        if changes_only and not f["made"] and f["instructions"] != "not migrated":
            continue
        did = f"{verb} {', '.join(f['made'])}" if f["made"] else "up to date"
        lines.append(f"{f['id']} ({f['label']}): {did}; instructions: {f['instructions']}")
    lines += [f"skipped {s['id'] or ''}{' ' if s['id'] else ''}{s['reason']}".strip()
              for s in report["skipped"]]
    lines += [f"problem: {p}" for p in report["problems"]]
    return lines


# --- CLI ---------------------------------------------------------------------

def safe_terminal(text) -> str:
    """speech_text.safe_for_terminal, imported when printing: a file's text
    or a diff of it, printed, carries no escape sequence to the terminal."""
    from speech_text import safe_for_terminal
    return safe_for_terminal(text)


def _print(obj, as_json: bool, text: str) -> None:
    print(json.dumps(obj, ensure_ascii=False, indent=1) if as_json else text)


def _notes_cli(a) -> int:
    """`agentvoice agents notes TARGET ACTION …`: the Notes tabs' way in
    (merged plan, Phase 14). Every write here is the person's own: author
    "you", not subject to a deny or a lock, and logged to audit.log."""
    import notemoves
    import notes
    from runtime import Config
    from speech_text import safe_for_terminal
    me = notes.PERSON

    def who_reads(readers) -> str:
        return ("every agent" if readers == notes.EVERY else "nobody can tell who" if readers is None
                else ", ".join(readers) or "no agent")

    def need_name():
        if not a.name:
            raise AgentFsError(f"notes {a.action} needs a note's name")
        return a.name
    try:
        was = None if a.was is None else notemoves.parse_list(a.was)
        if (was is not None and a.action not in ("write", "restore")) \
                or (a.readers is not None and a.action != "write"):
            raise notes.NotesError("--was goes with write and restore, --readers with write",
                                   code="bad-readers")
        if a.action == "list":
            v = notes.list_notes(a.target, reader=me)
            labels = notes.labels(Config())
            for n in v["notes"]:
                n["author_label"] = labels.get(n["author"], n["author"])
            _print(v, a.json, "\n".join(
                [v["problem"]] * bool(v["problem"])
                + [f"{n['name']}  rev {n['rev']}  {n['author_label']}  {n['chars']} chars"
                   + ("  locked" if n["locked"] else "") + ("  web" if n["tainted"] else "")
                   + (f"  read by {who_reads(n['readers'])}" if a.target == COMMUNAL else "")
                   for n in v["notes"]]
                + [f"{safe_for_terminal(f['name'])}  ({f['kind']})" for f in v["files"]])
                or "no notes")
        elif a.action == "show":
            v = notes.read_note(a.target, need_name(), reader=me)
            v["author_label"] = notes.labels(Config()).get(v["author"], v["author"])
            # An agent wrote it: shown on a terminal, its escape sequences
            # could retitle the window or set the clipboard. --json is exact.
            _print(v, a.json, safe_for_terminal(v["text"]))
        elif a.action == "write":
            name = need_name()
            data = (sys.stdin.buffer.readline(6 * WRITE_CAP + 2) if a.line
                    else sys.stdin.buffer.read(WRITE_CAP + 1))
            try:
                text = data.decode("utf-8")
            except UnicodeDecodeError:
                raise AgentFsError("the text is not UTF-8") from None
            if a.line:
                try:
                    text = json.loads(text)
                except ValueError:
                    raise AgentFsError("the text is not one line of JSON") from None
                if not isinstance(text, str):
                    raise AgentFsError("the JSON line must hold a string")
            readers = None if a.readers is None else notemoves.parse_list(a.readers)
            v = notes.write(a.target, name, text, a.base, reader=me, readers=readers, was=was)
            _print(v, a.json, str(v["rev"]))
        elif a.action in ("lock", "unlock"):
            v = notes.set_locked(a.target, need_name(), a.action == "lock", reader=me)
            _print(v, a.json, "locked" if v["locked"] else "unlocked")
        elif a.action == "history":
            v = notes.history(a.target, need_name(), reader=me)
            _print(v, a.json, "\n".join(f"{x['version']}  {x['who']}  {x['chars']} chars"
                                         for x in v) or "no saved versions")
        elif a.action == "version":
            if not a.version:
                raise AgentFsError("notes version needs a note's name and a version")
            text = notes.version_text(a.target, need_name(), a.version, reader=me)
            _print({"text": text}, a.json, safe_for_terminal(text))
        elif a.action == "restore":
            if not a.version:
                raise AgentFsError("notes restore needs a note's name and a version")
            v = notes.restore(a.target, need_name(), a.version, a.base, reader=me, was=was)
            _print(v, a.json, str(v["rev"]))
        elif a.action == "folder":
            print(notes.folder(a.target))
    except notes.Stale as e:
        print(f"conflict: {a.name} changed since it was read; current rev {e.current}",
              file=sys.stderr)
        return 3
    except (OSError, AgentFsError, notes.AgentFsError) as e:
        # Run as a script, this file is `__main__`, and notes imports it again
        # as `agentfs`: the same error under a second class (Phase 14 review).
        print(f"agentvoice agents: {e}", file=sys.stderr)
        if a.json:
            print(json.dumps(notes.error_out(e), ensure_ascii=False))
        return notes.exit_code(e)
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="agentvoice agents",
                                 description="Agent folders and the communal folder.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("list", help="every folder, with sizes and problems")
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("show", help="one folder, text included")
    p.add_argument("target")
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("create", help="a new agent's folder from the template")
    p.add_argument("id")
    p = sub.add_parser("trash", help="move to the trash; settings entry on stdin")
    p.add_argument("id")
    p.add_argument("--line", action="store_true",
                   help="the entry is one line of JSON (the page writes it so)")
    p = sub.add_parser("restore", help="put back from the trash; prints its settings entry")
    p.add_argument("name")
    p = sub.add_parser("trash-list")
    p.add_argument("--json", action="store_true")
    # Phase M17: agent management and launch extras (agent_manage.py,
    # launch_extras.py).
    p = sub.add_parser("duplicate", help="a new agent copied from ID, switched off, with its "
                                         "grants at their defaults; prints its entry as JSON")
    p.add_argument("id")
    p = sub.add_parser("reset", help="ID back to its defaults, folder and settings, after "
                                     "moving both to the trash; current entry on stdin")
    p.add_argument("id")
    p.add_argument("--line", action="store_true",
                   help="the entry is one line of JSON (the page writes it so)")
    p = sub.add_parser("unreset", help="put back an agent that was reset, from its trash name")
    p.add_argument("name")
    p.add_argument("--line", action="store_true",
                   help="its settings entry as it is now, JSON on one line of stdin")
    p = sub.add_parser("flags", help="whether extra flags would be passed (a JSON list on stdin)")
    p.add_argument("action", choices=("check",))
    p.add_argument("program")
    p = sub.add_parser("env", help="an agent's extra environment variables: names only are "
                                   "ever printed; a value comes on stdin")
    p.add_argument("id")
    p.add_argument("action", choices=("list", "set", "unset", "clear"))
    p.add_argument("name", nargs="?")
    p.add_argument("--line", action="store_true",
                   help="set: the value is one line holding a JSON string")
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("write", help="text on stdin, never as an argument")
    p.add_argument("target")
    p.add_argument("file")
    p.add_argument("--base", help="only if the file still has this stamp")
    p.add_argument("--line", action="store_true",
                   help="the text is one line holding a JSON string, so a "
                        "caller that cannot close stdin can still end it")
    p = sub.add_parser("history")
    p.add_argument("target")
    p.add_argument("file")
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("version", help="one saved version's text, and a diff to now")
    p.add_argument("target")
    p.add_argument("file")
    p.add_argument("version")
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("revert", help="the newest saved version, or VERSION")
    p.add_argument("target")
    p.add_argument("file")
    p.add_argument("version", nargs="?")
    p.add_argument("--base", help="only if the file still has this stamp")
    p = sub.add_parser("ack", help="keep a change made outside Settings")
    p.add_argument("target")
    p.add_argument("file")
    p.add_argument("--base", help="only if the file still has this stamp")
    p = sub.add_parser("export", help="copy a folder's files out, to ~/Downloads or DIR")
    p.add_argument("target")
    p.add_argument("dir", nargs="?")
    p = sub.add_parser("preview", help="what an agent is told, piece by piece")
    p.add_argument("id")
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("prompt", help="everything an agent is sent ahead of a request, "
                                      "as its adapter builds it")
    p.add_argument("id")
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("runinfo", help="how an agent runs: its command line, session, "
                                       "servers, recent log lines and permission decisions")
    p.add_argument("id")
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("import", help="rules, defaults and skills from a folder into "
                                      "communal: a dry run unless --confirm")
    p.add_argument("target", help="communal")
    p.add_argument("dir")
    p.add_argument("--confirm", metavar="TOKEN",
                   help="the token the dry run printed: commits exactly what it listed")
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("import-undo", help="take an import back, if nothing changed since")
    p.add_argument("op")
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("import-history", help="the imports recorded, newest first")
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("skills", help="a folder's skills, each with its problem if any")
    p.add_argument("target")
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("skills-folder", help="make a folder's skills/ if missing; print its path")
    p.add_argument("target")
    p = sub.add_parser("catalog", help="the tools and skills an agent is given, and why")
    p.add_argument("id")
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("notes", help="a folder's notes (text on stdin, never as an argument)")
    p.add_argument("target")
    p.add_argument("action", choices=("list", "show", "write", "lock", "unlock", "history",
                                      "version", "restore", "folder"))
    p.add_argument("name", nargs="?")
    p.add_argument("version", nargs="?")
    p.add_argument("--base", type=int, help="only if the note is still at this rev")
    p.add_argument("--readers", metavar="LIST",
                   help="write, a new communal note: who reads it, @all (as without this), @none "
                        "or ID,ID")
    p.add_argument("--was", metavar="LIST",
                   help="write, restore: only if these read it now")
    p.add_argument("--line", action="store_true",
                   help="the text is one line holding a JSON string")
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("traits", help="the trait chips' line in personality.md "
                                      "(choices on stdin as JSON)")
    p.add_argument("action", choices=("get", "set", "apply"))
    p.add_argument("id", nargs="?")
    p.add_argument("--base", help="set: only if personality.md still has this stamp")
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("templates", help="the starters offered for an empty box")
    p.add_argument("--json", action="store_true")
    sub.add_parser("ensure-communal")
    p = sub.add_parser("migrate", help="make the folders, copy the old instructions in")
    p.add_argument("--dry-run", action="store_true", help="say what it would do; change nothing")
    p.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    try:
        if a.cmd == "list":
            s = summary()
            lines = []
            for t, v in s.items():
                sizes = " · ".join(f"{n} {f['chars']}/{f['limit']}"
                                   for n, f in v["files"].items())
                extra = (f"  [changed outside: {', '.join(v['changed_outside'])}]"
                         if v["changed_outside"] else "")
                lines.append(f"{t}: {sizes}{extra}")
                lines += [f"  ! {pr}" for pr in v["problems"]]
            _print(s, a.json, "\n".join(lines) or "no agent folders yet")
        elif a.cmd == "show":
            r = read(a.target)
            text = "\n\n".join(f"== {n} ({f['chars']}/{f['limit']})\n{f['text']}"
                               for n, f in r["files"].items())
            _print(r, a.json, text)
        elif a.cmd == "create":
            print("\n".join(create(a.id)))
        elif a.cmd == "trash":
            raw = (sys.stdin.readline(SETTINGS_CAP + 1) if a.line
                   else sys.stdin.read(SETTINGS_CAP + 1))
            print(trash(a.id, raw))
        elif a.cmd == "restore":
            said: list = []
            print(json.dumps(restore(a.name, said), ensure_ascii=False))
            _say(said)
        elif a.cmd in ("duplicate", "reset", "unreset"):
            import agent_manage
            return agent_manage.cli(a)
        elif a.cmd == "flags":
            import launch_extras
            return launch_extras.flags_cli(a.program)
        elif a.cmd == "env":
            import launch_extras
            return launch_extras.env_cli(a.id, a.action, a.name, a.line, a.json)
        elif a.cmd == "trash-list":
            t = trash_list()
            _print(t, a.json, "\n".join(f"{e['name']}  {e['label']}" for e in t)
                   or "the trash is empty")
        elif a.cmd == "write":
            # A JSON line may spell each character as six; the cap is on
            # what is written, checked by write() after decoding.
            data = (sys.stdin.buffer.readline(6 * WRITE_CAP + 2) if a.line
                    else sys.stdin.buffer.read(WRITE_CAP + 1))
            if not a.line and len(data) > WRITE_CAP:
                raise AgentFsError(f"{a.file} is larger than {WRITE_CAP // 1024} KB")
            try:
                text = data.decode("utf-8")
            except UnicodeDecodeError:
                raise AgentFsError("the text is not UTF-8") from None
            if a.line:
                try:
                    text = json.loads(text)
                except ValueError:
                    raise AgentFsError("the text is not one line of JSON") from None
                if not isinstance(text, str):
                    raise AgentFsError("the JSON line must hold a string")
            print(write(a.target, a.file, text, base=a.base))
        elif a.cmd == "history":
            h = history(a.target, a.file)
            _print(h, a.json, "\n".join(
                f"{v['version']}  {v['who']}  {v['chars']} chars" for v in h)
                or "no saved versions")
        elif a.cmd == "version":
            v = version(a.target, a.file, a.version)
            _print(v, a.json, safe_terminal(v["text"]) + "\n\n" +
                   "\n".join(safe_terminal(x) for x in v["diff"]))
        elif a.cmd == "revert":
            print(revert(a.target, a.file, a.version, base=a.base))
        elif a.cmd == "ack":
            ack(a.target, a.file, base=a.base)
        elif a.cmd == "export":
            print(export(a.target, a.dir))
        elif a.cmd == "skills":
            v = skills(a.target)
            _print(v, a.json, "\n".join(
                f"{x['name']}: " + (f"! {x['problem']}" if x["problem"] else x["description"])
                for x in v) or "no skills")
        elif a.cmd == "skills-folder":
            base = _base(a.target)
            with _locked():
                _new_folder(a.target)
                for d in ([paths.AGENTS_DIR] if a.target != COMMUNAL else []) + [base, base / "skills"]:
                    _no_link(d)
                    paths.private_dir(d)
                    _no_link(d)
            print(base / "skills")
        elif a.cmd == "catalog":
            from runtime import Config
            v = catalog(a.id, Config())
            lines = [f"{v['program_label']} at {v['level']}"]
            for t in v["tools"]:
                state = ("on" if t["on"] else "off") + ("" if t["choice"] == "inherit" else " (its own)")
                lines.append(f"{t['label']}: {state}; " + (t["why_not"] or t["asks"]))
            c = v["collab"]
            lines.append(f"Collaboration: {c['level'] if c['can_start'] else 'cannot start'}; "
                         + (c["why_not"] or c["says"]))
            if c["receives"]:
                lines.append(f"Receives: {c['receives']}")
            ch = v["chats"]
            lines.append(f"Chat search: {ch['scope'] if ch['can'] else 'none'}; "
                         + (ch["why_not"] or ch["says"]))
            lines.append(f"Skills ({v['delivery']}): {v['delivery_how']}")
            for x in v["skills"]:
                mark = ("given" if x["delivered"] else "hidden by its own" if x["shadowed"]
                        else f"! {x['problem']}" if x["problem"] else "not given")
                lines.append(f"  {x['name']} [{x['source']}] {mark}")
            _print(v, a.json, "\n".join(lines))
        elif a.cmd == "notes":
            return _notes_cli(a)
        elif a.cmd == "traits":
            return _traits_cli(a)
        elif a.cmd == "templates":
            t = starters()
            _print(t, a.json, "\n".join(f"{k}/{x['id']}: {x['label']}"
                                        for k, v in t.items() for x in v))
        elif a.cmd == "ensure-communal":
            print("\n".join(ensure_communal()))
        elif a.cmd == "prompt":
            from runtime import Config
            v = prompt(a.id, Config())
            _print(v, a.json, "\n\n".join(
                [f"== {x['label']} ({x['source']}, {x['chars']} chars)\n{safe_terminal(x['text'])}"
                 for x in v["pieces"]] + [f"total: {v['total']} characters"]))
        elif a.cmd == "runinfo":
            import runinfo
            return runinfo.cli(a.id, a.json)
        elif a.cmd in ("import", "import-undo", "import-history"):
            import communal_import
            return communal_import.cli(a)
        elif a.cmd == "preview":
            from runtime import Config
            v = preview(a.id, Config())
            _print(v, a.json, "\n\n".join(
                f"== {x['label']} ({x['source']})" + (f"\n{x['text']}" if x["text"] else "")
                for x in v))
        elif a.cmd == "migrate":
            from runtime import Config
            cfg = Config()
            r = migrate(cfg, dry_run=a.dry_run, settings_read=settings_were_read(cfg))
            _print(r, a.json, "\n".join(migration_lines(r)) or "nothing to do")
            if r["problems"]:
                return 1
    except Conflict as e:
        print(f"conflict: {getattr(a, 'file', None) or 'personality.md'} changed since it "
              f"was read; current stamp {e.current}",
              file=sys.stderr)
        return 3
    except Exception as e:      # noqa: BLE001 -- only these; the rest is raised
        import agentfs as twin  # run as a script, notes.py raises this module's own class
        if not isinstance(e, (AgentFsError, twin.AgentFsError, OSError)):
            raise
        print(f"agentvoice agents: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
