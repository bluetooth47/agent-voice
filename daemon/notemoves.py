"""Moving and copying a note between agents and Communal, combining notes
into one topic, changing who reads one, and undoing a move, a copy or a
change of readers (master plan, phase M13; readers, the Agents page build).

A note is a topic: one file per subject, `<name>.md`, with its entry in the
folder's `.meta.json` (rev, author, time, hash, taint, lock) and its past
versions under `.history/<name>/` (notes.py). **A move carries all three**:
the file, its entry and its history. The entry travels whole, with one
exception, the rev: a folder that once had a note of that name keeps a
tombstone of its rev, and a note arriving goes on from at least there, so
an agent that read the old one can never write over the new one on a rev it
happens to share (notes.py's rule, kept across a move).

Only the person does any of this: the Notes tabs and `agentvoice notes
move|copy|combine|undo|readers` call it; no crew tool does, and an agent
running those commands is asked at every level (the orders guard's
NOTE_WORDS).

**Changing who reads a note is a move** between the folders that mean it
(notes.py): an agent's, `communal/notes` (every agent) and the folder of
notes with a list (notes.SHARED). So it is one of these transfers, journaled
and undone like one; from one list to another only the entry changes (the
action `readers`). In a record `from` and `to` are the inner folders; what
goes out names homes. `change` marks a change of readers, `was` the list a
note left behind, which Undo needs.

**One transfer, under the one lock every note write takes** (agentfs.
_locked), the M12 journal's way (transfer.py):

1. anything an earlier transfer left unfinished is settled first;
2. both records are read; either one unreadable refuses (an unreadable
   record locks every note in its folder, and a move must not wash that
   off); the note is read and must be text; the destination must have no
   note of that name and room for one more;
3. a journal record (`begun`) names the note, its digest, the entry it will
   have where it lands, and the destination's entry it replaces (a
   tombstone, or none);
4. the text is staged in the destination folder (`.t-<op>.md`, which no
   reader lists), and the source read again: it must not have changed;
5. the destination's record gets the entry first, so that even a reader that
   skipped recovery would see the note's taint and lock, never a note "made
   by hand";
6. a move hides the source (`.t-<op>-gone.md`) and then publishes the stage
   by one no-replace rename: between the two the note is in neither place,
   never both; a copy only publishes;
7. `published`; the history is copied over, by each version's own name; a
   move then tombstones the source's entry, drops its history and deletes
   the hidden copy; `done`.

**Crash-safe.** Recovery (transfer.recover, which the daemon runs when it
starts and on its poll, and notes._current before any note is read) rolls a
record back until the note has landed and forward once it has, as M12 does.

**Combine** merges several notes of one folder into one topic note: the
first named is the one kept (or a new name is made); they must have exactly
the same readers, which the result keeps; each other note's text
is added under a heading of its topic. The result is tainted if any part
was, and locked if any part was. Each note combined away keeps its whole
history -- its last text saved as a version first -- so the Notes tab's
"Earlier notes" can put it back. Recorded and recovered like a move; it
cannot be undone in one step.

**Undo** of a move or a copy is tied to the exact revision: the note where
it landed must still have the digest and the rev it landed with. A copy is
taken back only while the original is unchanged too.

**Confirm before widening** (section 7.3): into Communal, out of a
quarantined agent (or any agent when the list cannot be read), or a note
that may hold text from web pages. `move()` and `copy()` refuse those
without `confirmed`, checked under the lock, so the page's question is a
question and this still holds.

Every transfer writes one audit line: ids, the note's name and sizes, never
its text.
"""
from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import os
import shutil
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import agentfs  # noqa: E402
import notes  # noqa: E402
import paths  # noqa: E402
import transfer  # noqa: E402
from agentfs import COMMUNAL, MAIN, AgentFsError  # noqa: E402

#: What a note record may say was done. `remove` is the undo of a copy.
ACTIONS = ("move", "copy", "remove", "combine", "readers")
#: The most notes one Combine takes.
COMBINE_MAX = 20
SHARED, EVERY, PERSON = notes.SHARED, notes.EVERY, notes.PERSON


def _label(target: str) -> str:
    return "Communal" if notes.home_of(target) == COMMUNAL else target


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# --- the record's shape ------------------------------------------------------------

def _entry_ok(e, target: str, tomb_ok: bool = False) -> bool:
    if not notes._valid_entry(e, target == SHARED):
        return False
    return tomb_ok or e["hash"] != ""


def _folder_ok(t) -> bool:
    return t == SHARED or transfer._target_ok(t)


def valid(rec) -> bool:
    """A note record in the shape this writes; transfer._valid asks here for
    any record whose kind is "note". Anything else is never acted on."""
    if not isinstance(rec, dict) or rec.get("kind") != "note":
        return False
    action, frm, to, name = rec.get("action"), rec.get("from"), rec.get("to"), rec.get("name")
    if action not in ACTIONS or not isinstance(rec.get("op"), str) \
            or not transfer._OP.fullmatch(rec["op"]):
        return False
    if not notes.valid_name(name) or not _folder_ok(frm) or not _folder_ok(to):
        return False
    if action == "readers" and frm != SHARED:
        return False
    if (action in ("move", "copy")) == (frm == to):
        return False
    if not isinstance(rec.get("digest"), str) or not transfer._DIGEST.fullmatch(rec["digest"]):
        return False
    if not _entry_ok(rec.get("entry"), to):
        return False
    before = rec.get("before")
    if before is not None and not _entry_ok(before, to, tomb_ok=True):
        return False
    was = rec.get("was")
    if (was is None) == (frm == SHARED and action in ("move", "copy", "readers")) \
            or (was is not None and not notes.valid_readers(was)):
        return False
    if not all(isinstance(rec.get(k, False), bool)
               for k in ("change", "no_undo", "from_gone", "to_gone")) \
            or isinstance(rec.get("left_at"), bool) \
            or not isinstance(rec.get("left_at", 0), (int, type(None))):
        return False
    left = rec.get("left_out", [])
    if not isinstance(left, list) or not all(isinstance(i, str) and notes.NAME.fullmatch(i)
                                             for i in left):
        return False
    versions = rec.get("versions", [])
    if not isinstance(versions, list) or len(versions) > 4 * notes.HISTORY_KEEP or \
            not all(isinstance(v, str) and notes._VERSION.fullmatch(v) for v in versions):
        return False
    if action == "combine":
        sources = rec.get("sources")
        if not isinstance(sources, list) or not 1 <= len(sources) <= COMBINE_MAX:
            return False
        seen = {name}
        for src in sources:
            if not isinstance(src, dict) or set(src) != {"name", "digest", "entry"} \
                    or not notes.valid_name(src["name"]) or src["name"] in seen \
                    or not isinstance(src["digest"], str) \
                    or not transfer._DIGEST.fullmatch(src["digest"]) \
                    or not _entry_ok(src["entry"], ""):
                return False
            seen.add(src["name"])
        prior = rec.get("prior", "")
        if not isinstance(prior, str) or not (prior == "" or transfer._DIGEST.fullmatch(prior)):
            return False
    undo_of = rec.get("undo_of", "")
    return isinstance(undo_of, str) and (undo_of == "" or bool(transfer._OP.fullmatch(undo_of)))


# --- the folders, by path, the way notes.py reaches them ------------------------------

def _dir(target: str, create: bool = False) -> Path:
    """`target`'s notes folder, links refused on the way (notes.notes_dir).
    A destination agent's own folder is never made here: a move must not
    bring back an agent that was just moved to the trash."""
    return notes.notes_dir(target, create=create, make_folder=target == MAIN)


def _open(d: Path) -> int:
    return os.open(d, transfer._DIR)


def _bytes(d: Path, file: str) -> bytes | None:
    """A file in the notes folder, None when it is not there."""
    try:
        return notes._read_note_bytes(d / file)
    except notes.NotesError:
        return None


def _tombstone(e: dict, keep_lock: bool, meta: dict | None = None) -> dict:
    """What a folder keeps of a note that left: its rev moved on, so a write
    based on the note that was here is refused (notes._seen's rule). In the
    shared folder a note combined away keeps its readers, who its past
    versions come back to; one moved out leaves none (`meta`, its record)."""
    out = {"rev": e["rev"] + 1, "author": notes.YOU, "at": time.time(), "hash": "",
           "tainted": False, "locked": bool(keep_lock and e["locked"])}
    if "writers" in e:
        out["writers"] = e["writers"]       # its versions may be put back
    if "readers" in e:
        out.update(readers=e["readers"], readers_at=e["readers_at"])
        if meta is not None:
            out.update(readers=[], readers_at=notes._stamp(meta))
    return out


def _plain(e: dict) -> dict:
    """The entry without who reads it, as the other folders keep it."""
    return {k: v for k, v in e.items() if k not in ("readers", "readers_at")}


def _same(a: dict | None, b: dict | None) -> bool:
    """The same entry, whoever reads it: an id may have been taken off the
    list since (notes.forget_agent)."""
    return (a is None) == (b is None) and (a is None or _plain(a) == _plain(b))


# --- history, which travels with the note ---------------------------------------------

def _copy_versions(frm_dir: Path, to_dir: Path, name: str, versions: list[str]) -> None:
    """Each saved version named, from `frm_dir`'s history into `to_dir`'s, by
    its own name, so doing it twice changes nothing. Nothing is pruned here:
    the next write keeps the newest twenty, as for any note. One that cannot
    be read is an error: the caller is about to remove the ones it copied."""
    if not versions:
        return
    src = notes._history_dir(frm_dir, name)
    dest = notes._history_dir(to_dir, name, create=True)
    for v in versions:
        if os.path.lexists(dest / v):
            continue
        data = notes._read_note_bytes(src / v)
        if data is not None:
            agentfs._atomic_write(dest / v, data)


def _drop_history(d: Path, name: str, only: list[str] | None = None) -> None:
    """The note's history in `d`, gone with it: all of it (a move), or just
    the versions named (the undo of a copy, which leaves whatever was there
    before the copy came)."""
    try:
        hd = notes._history_dir(d, name)
    except AgentFsError:
        return
    if not os.path.isdir(hd) or os.path.islink(hd):
        return
    if only is None:
        shutil.rmtree(hd)
        return
    for v in only:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(hd / v)
    with contextlib.suppress(OSError):
        os.rmdir(hd)


# --- one move or copy -------------------------------------------------------------------

def _writers(d: Path, name: str, entry: dict | None) -> tuple[set[str], bool]:
    """The agents that wrote this note's text, a saved version of it or a
    note combined into it, and whether that is all of them: not when the
    versions cannot be listed, when there are as many as are kept, so older
    ones may be gone, or when it was combined and its entry does not say of
    whose."""
    entry = entry or {}
    who = {entry["author"]} if entry.get("author") else set()
    told = "writers" in entry or not _was_combined(name)
    who |= set(entry.get("writers", []))
    told = told and notes.UNSURE not in who
    who.discard(notes.UNSURE)
    try:
        found = notes._version_names(d, name)
    except (notes.NotesError, AgentFsError):
        return who - {notes.YOU}, False
    who |= {notes._VERSION.fullmatch(v).group(2) for v in found}
    return who - {notes.YOU}, told and len(found) < notes.HISTORY_KEEP


def _was_combined(name: str) -> bool:
    """Whether the journal has a combine into a note of this name, in any
    folder (it may have moved since), or cannot be read."""
    try:
        for d, n in transfer._files(strict=True):
            rec = transfer._read_record(d / n)
            if rec is None or rec.get("kind") == "note" and rec["action"] == "combine" \
                    and rec["name"] == name:
                return True
    except (OSError, AgentFsError):
        return True
    return False


def _why_confirm(cfg, frm: str, to: str, name: str, entry: dict | None) -> list[tuple[str, str]]:
    """Why a note must be confirmed before other agents read it, as (code,
    words): every agent will (master plan, section 7.3), it comes out of a
    quarantined agent (any agent when the list cannot be read), or it may
    hold text from web pages."""
    out = []
    if to == COMMUNAL:
        out.append(("every-agent", "every agent will be able to read this note, and its past "
                                   "versions"))
    if frm != COMMUNAL:
        # Wherever it is kept now: out of a quarantined agent's folder, and
        # maybe read by nobody yet, the text is still that agent's.
        q = cfg.quarantined() if cfg is not None else None
        who, all_known = _writers(_dir(frm), name, entry)
        if q is None:
            if frm != SHARED or who or not all_known:
                out.append(("quarantine-unreadable", "the quarantine list cannot be read, so every "
                                                     "agent counts as quarantined"))
        elif frm in q:
            out.append(("quarantined", f"{frm} is quarantined"))
        elif who & set(q):
            out.append(("quarantined", f"{', '.join(sorted(who & set(q)))}, who wrote some of it, "
                                       "is quarantined"))
        elif q and not all_known:
            out.append(("quarantined", "whether a quarantined agent wrote some of it cannot be told"))
    if entry is not None and entry.get("tainted"):
        out.append(("web-text", "it may contain text from web pages"))
    return out


def _must_confirm(why: list[tuple[str, str]]) -> None:
    if why:
        raise notes.NotesError("; ".join(w for _, w in why)
                               + ": run it again with --confirm once you are sure",
                               code="needs-confirm", why=[c for c, _ in why])


def _other_folder(target: str, frm: str) -> str:
    """The other communal folder, when a note landing in `target` has to
    reckon with it: a home has one set of names. Not where it comes from."""
    if target in notes._PAIR and notes._other(target) != frm:
        return notes._other(target)
    return ""


def _move_locked(frm: str, name: str, to: str, action: str, *, undo_of: str = "",
                 expect: str | None = None, expect_rev: int | None = None,
                 cfg=None, confirmed: bool = True, readers: list | None = None,
                 change: bool = False, left_out: list | None = None) -> dict:
    """Move or copy the note between two folders, the lock held and the
    journal settled. Into SHARED it is read by `readers`."""
    sd, smeta, sgot = notes._current(frm)
    if smeta is None:
        raise notes.NotesError(f"the notes record in {_label(frm)} (.meta.json) cannot be read, "
                               "so nothing is moved out of it until it is fixed",
                               "unreadable-record", "unreadable-record")
    data = sgot.get(name)
    if isinstance(data, notes.NotesError):
        raise notes.NotesError(f"{name} cannot be moved: {data}")
    if data is None:
        raise notes.NotesError(f"{_label(frm)} has no note called {name}"
                               + (" any more; Undo is refused" if undo_of else ""),
                               code="changed" if undo_of else "not-found",
                               **({"readers": _readers_now(notes.home_of(frm), name)}
                                  if undo_of else {}))
    try:
        notes._decode(data)
    except notes.NotesError as e:
        raise notes.NotesError(f"{name} cannot be moved: {e}") from None
    e = smeta[name]
    digest = _sha(data)
    if expect is not None and (digest != expect or e["rev"] != expect_rev):
        raise notes.NotesError(f"{name} in {_label(frm)} changed since it was moved there; "
                               "Undo is refused so the change is not lost" if undo_of else
                               f"{name} has changed since it was shown; look again",
                               code="changed", readers=_readers_in(frm, e), rev=e["rev"])
    if not confirmed:
        _must_confirm(_why_confirm(cfg, frm, to, name, e))
    dd = _dir(to, create=True)
    dmeta = notes._load_meta(dd)
    if dmeta is None:
        raise notes.NotesError(f"the notes record in {_label(to)} (.meta.json) cannot be read, "
                               "so nothing is moved into it until it is fixed",
                               "unreadable-record", "unreadable-record")
    dnames = notes._note_names(dd)
    beside, gone = _other_folder(to, frm), None
    if beside:
        od, ometa, ogot = notes._current(beside)
        gone = (ometa or {}).get(name)
        dnames = dnames + list(ogot)
    if name in dnames or os.path.lexists(dd / (name + notes.SUFFIX)) or \
            (beside and os.path.lexists(od / (name + notes.SUFFIX))):
        raise notes.NotesError(f"{_label(to)} already has a note called {name}; rename or "
                               "combine that one first", code="name-taken")
    if len(dnames) >= notes.FOLDER_MAX and not (frm in notes._PAIR and to in notes._PAIR
                                                and action == "move"):
        raise notes.NotesError(f"{_label(to)} already holds {notes.FOLDER_MAX} notes, the most "
                               "a folder can", "too-many", "too-many")
    before = dmeta.get(name)
    entry = _plain(e)
    if action != "move" or notes.home_of(frm) != notes.home_of(to):
        entry["made"] = notes._made(dmeta)      # another note, in another place
    for left in (before, gone):
        if left is not None:
            entry["rev"] = max(entry["rev"], left["rev"])
            entry["locked"] = bool(entry["locked"] or left["locked"])
    if to == SHARED:
        entry.update(readers=sorted(readers or []), readers_at=notes._stamp(dmeta))
    versions = notes._version_names(sd, name)
    for v in versions:
        try:
            notes._read_note_bytes(notes._history_dir(sd, name) / v)
        except notes.NotesError as err:
            raise notes.NotesError(f"a saved version of {name} cannot be read ({err}), and it "
                                   "would be lost; nothing was changed") from None
    rec = {"v": 1, "op": transfer._new_op(), "kind": "note", "action": action, "from": frm,
           "to": to, "name": name, "digest": digest, "files": 1, "bytes": len(data),
           "entry": entry, "before": before, "versions": versions, "undo_of": undo_of,
           "at": round(time.time(), 3), "state": "begun"}
    if frm == SHARED:
        rec["was"] = list(e["readers"])
    if change:
        rec["change"] = True
    if left_out:
        rec["left_out"] = sorted(left_out)
    stage, hidden = f".t-{rec['op']}.md", f".t-{rec['op']}-gone.md"
    staged = published = False
    hid = False
    entered = False
    # Both folders opened before anything is recorded, so a folder that
    # cannot be opened leaves no record behind and no descriptor open.
    dfd = _open(dd)
    try:
        sfd = _open(sd)
    except BaseException:
        os.close(dfd)
        raise
    try:
        transfer._save(rec)
        agentfs._write_beneath(dfd, stage, data, 0o600)
        staged = True
        transfer._fsync(dfd)
        if notes._read_note_bytes(sd / (name + notes.SUFFIX)) != data:
            raise notes.NotesError(f"{name} changed while it was being moved; nothing was "
                                   "changed, try again")
        dmeta[name] = entry
        notes._save_meta(dd, dmeta)
        entered = True
        if action == "move":
            transfer._rename(sfd, name + notes.SUFFIX, sfd, hidden)
            hid = True
            if notes._read_note_bytes(sd / hidden) != data:
                # An editor saved it after the look above: put back, unread.
                raise notes.NotesError(f"{name} changed while it was being moved; nothing was "
                                       "changed, try again", code="changed")
        transfer._rename(dfd, stage, dfd, name + notes.SUFFIX)
        published, staged = True, False
        transfer._fsync(dfd)
        transfer._fsync(sfd)
        rec["state"] = "published"
        transfer._save(rec)
    except BaseException as err:
        if not published:
            if staged:
                with contextlib.suppress(OSError):
                    os.unlink(stage, dir_fd=dfd)
            stranded = False
            if hid:
                try:
                    transfer._rename(sfd, hidden, sfd, name + notes.SUFFIX)
                except (OSError, AgentFsError):
                    stranded = True         # another of its name is there now
            if entered:
                with contextlib.suppress(OSError, AgentFsError):
                    _restore_entry(dd, name, entry, before)
            with contextlib.suppress(OSError, AgentFsError):
                transfer._forget(rec)
            if stranded and isinstance(err, Exception):
                raise notes.NotesError(f"{name} was not {'moved' if action == 'move' else 'copied'}, and "
                                       "another note of that name appeared meanwhile: its text is kept "
                                       f"in {sd / hidden}") from None
        if isinstance(err, OSError):
            done = "moved" if action == "move" else "copied"
            if published:
                raise notes.NotesError(f"it was {done}, and recording that failed "
                                       f"({err.strerror}); it is finished on the next try") from None
            if err.errno == 28:
                raise notes.NotesError("the disk is full; nothing was changed") from None
            raise notes.NotesError(f"it could not be {done} ({err.strerror}); nothing was "
                                   "changed") from None
        raise
    finally:
        os.close(dfd)
        os.close(sfd)
    return _finish_or_say(rec)


def _restore_entry(dd: Path, name: str, entry: dict, before: dict | None) -> None:
    """Put the destination's entry back as it was, if it is still the one a
    transfer wrote and no note of that name is there."""
    meta = notes._load_meta(dd)
    if meta is None or name not in meta or not _same(meta[name], entry) or \
            os.path.lexists(dd / (name + notes.SUFFIX)):
        return
    if before is None:
        meta.pop(name, None)
    else:
        meta[name] = before
    notes._save_meta(dd, meta)


def _finish(rec: dict) -> dict:
    """Step 7, for a published record; run again by recovery, so each part
    is safe to repeat."""
    action, frm, to, name, op = rec["action"], rec["from"], rec["to"], rec["name"], rec["op"]
    if action == "combine":
        if not rec.get("from_gone"):
            _finish_combine(rec)
    elif action in ("move", "copy") and not (rec.get("from_gone") or rec.get("to_gone")):
        # A move is about to remove them all, so all there are now.
        _copy_versions(_dir(frm), _dir(to), name, rec["versions"] if action == "copy" else
                       sorted({*rec["versions"], *notes._version_names(_dir(frm), name)}))
    # An agent removed since took its side with it, and a folder by that id is
    # another agent's: nothing goes into it, or is taken out of it.
    if action in ("move", "remove") and not rec.get("from_gone"):
        sd = _dir(frm)
        meta = notes._load_meta(sd)
        if meta is None:
            raise notes.NotesError(f"the notes record in {_label(frm)} cannot be read, so the "
                                   f"note's old entry there cannot be closed")
        # The undo of a copy: what that folder had before the copy came (a
        # locked tombstone stays locked), and only the versions it brought.
        orig = (transfer._finished(rec["undo_of"])
                if action == "remove" and rec.get("undo_of") else None)
        held = bool(orig and orig.get("before") and orig["before"]["locked"])
        e = meta.get(name)
        if e is not None and e["hash"] == rec["entry"]["hash"] and \
                not os.path.lexists(sd / (name + notes.SUFFIX)):
            meta[name] = _tombstone({**e, "locked": held}, keep_lock=True, meta=meta)
            notes._save_meta(sd, meta)
        if action == "move":
            if not rec.get("to_gone"):              # else they stay, as earlier notes
                _drop_history(sd, name)
        else:
            _drop_history(sd, name, only=orig["versions"] if orig else [])
        _drop_hidden(rec, sd / f".t-{op}-gone.md")
    undo_of = rec.get("undo_of", "")
    if undo_of:
        orig = transfer._finished(undo_of)
        if orig is not None and orig.get("state") == "done":
            orig["state"], orig["undone_by"] = "undone", op
            transfer._save(orig)
    if action == "move" and frm == COMMUNAL and to != SHARED:
        # Not every agent's any more: what _undo_readers goes by.
        sd = _dir(SHARED)
        meta = notes._load_meta(sd)
        if meta and name in meta:
            meta[name]["readers_at"] = notes._stamp(meta)
            notes._save_meta(sd, meta)
    if rec.get("change") and to == COMMUNAL:
        rec["left_at"] = _list_stamp(name)
    rec["state"] = "done"
    transfer._save(rec)
    transfer._prune()
    return rec


def _drop_hidden(rec: dict, path: Path) -> None:
    """The note as it was where it came from, gone now that it is in its new
    place. Not what was moved (an editor that had it open wrote on): that text
    is kept among the note's versions, which only the person opens."""
    data = notes._read_note_bytes(path)
    if data is None:
        return
    if _sha(data) != rec["digest"]:
        there = _dir(rec["from"] if rec.get("to_gone") else rec["to"])
        notes._keep_version(there, rec["name"], data, notes.YOU, rec["entry"]["tainted"])
    path.unlink()


def _finish_or_say(rec: dict) -> dict:
    try:
        return _finish(rec)
    except (OSError, AgentFsError) as e:
        why = e.strerror if isinstance(e, OSError) else str(e)
        raise notes.NotesError(f"{rec['name']} is in {_label(rec['to'])} now, but finishing "
                               f"the {rec['action']} failed ({why}); it is finished on the "
                               "next try") from None


def _remove_locked(target: str, name: str, *, undo_of: str, expect: str, expect_rev: int,
                   versions: list[str]) -> dict:
    """Take back a copy (the undo of a copy), only while it is exactly the
    revision that landed."""
    d, meta, got = notes._current(target)
    if meta is None:
        raise notes.NotesError(f"the notes record in {_label(target)} cannot be read; Undo is "
                               "refused until it is fixed", "unreadable-record")
    data = got.get(name)
    if not isinstance(data, bytes):
        raise notes.NotesError(f"{_label(target)} has no note called {name} any more",
                               code="changed")
    e = meta[name]
    if _sha(data) != expect or e["rev"] != expect_rev:
        raise notes.NotesError(f"{name} in {_label(target)} changed since it was copied there; "
                               "Undo is refused so the change is not lost", code="changed",
                               readers=_readers_in(target, e), rev=e["rev"])
    rec = {"v": 1, "op": transfer._new_op(), "kind": "note", "action": "remove", "from": target,
           "to": target, "name": name, "digest": expect, "files": 1, "bytes": len(data),
           "entry": dict(e), "before": None, "versions": list(versions), "undo_of": undo_of,
           "at": round(time.time(), 3), "state": "begun"}
    transfer._save(rec)
    fd = _open(d)
    try:
        transfer._rename(fd, name + notes.SUFFIX, fd, f".t-{rec['op']}-gone.md")
        transfer._fsync(fd)
        rec["state"] = "published"
        transfer._save(rec)
    except BaseException:
        if rec["state"] == "begun":
            if os.path.lexists(d / f".t-{rec['op']}-gone.md") and \
                    not os.path.lexists(d / (name + notes.SUFFIX)):
                with contextlib.suppress(OSError, AgentFsError):
                    transfer._rename(fd, f".t-{rec['op']}-gone.md", fd, name + notes.SUFFIX)
            transfer._forget(rec)
        raise
    finally:
        os.close(fd)
    return _finish_or_say(rec)


# --- combine ---------------------------------------------------------------------------

def _combined_text(into: str, texts: dict[str, str], order: list[str], into_exists: bool) -> str:
    parts = []
    if into_exists:
        parts.append(texts[into].rstrip("\n"))
    for n in order:
        if n == into and into_exists:
            continue
        parts.append(f"## {notes.topic_label(n)}\n\n{texts[n].strip(chr(10))}".rstrip("\n"))
    return "\n\n".join(p for p in parts if p != "") + "\n"


def _combine_folder(home: str, into: str, names: list[str]) -> str:
    """The one folder all the notes to combine are in, with the same readers:
    combining must show no agent a word it could not read."""
    if home != COMMUNAL:
        return home
    view = notes._Home(home)
    at = {n: view.at(n) for n in {*names, into}}
    if any(len(a) == 2 for a in at.values()):
        raise notes.NotesError(notes._TWICE, code="name-taken")
    folders = {at[n][0] for n in names if at[n]}
    readers = {json.dumps(view.readers(at[n][0], n)) for n in names if at[n]}
    if len(folders) > 1 or len(readers) > 1:
        raise notes.NotesError("these notes are not read by the same agents; choose the same "
                               "readers for each, then combine them", code="different-readers")
    if into not in names and at[into]:
        raise notes.NotesError(f"there is already a note called {into}: pick it among the notes "
                               "to combine, or give the combined note another name",
                               code="name-taken")
    return folders.pop() if folders else COMMUNAL


def _combine_locked(home: str, into: str, names: list[str], shown: dict) -> dict:
    target = _combine_folder(home, into, names)
    d, meta, got = notes._current(target)
    if meta is None:
        raise notes.NotesError(f"the notes record in {_label(target)} (.meta.json) cannot be "
                               "read, so nothing is combined until it is fixed",
                               "unreadable-record", "unreadable-record")
    texts, raw = {}, {}
    for n in names:
        data = got.get(n)
        if isinstance(data, notes.NotesError):
            raise notes.NotesError(f"{n} cannot be combined: {data}")
        if data is None:
            raise notes.NotesError(f"{_label(target)} has no note called {n}", code="not-found")
        try:
            texts[n] = notes._decode(data)
        except notes.NotesError as e:
            raise notes.NotesError(f"{n} cannot be combined: {e}") from None
        raw[n] = data
    for n, (rev, was) in shown.items():
        now = _readers_in(target, meta[n])
        what = " and ".join([t for t, moved in (("its text", rev != meta[n]["rev"]),
                                                ("who reads it", was != now)) if moved])
        if what:
            raise notes.NotesError(f"{n} is not as it was shown: {what} changed since. Nothing was "
                                   "combined; look again", code="changed", readers=now,
                                   rev=meta[n]["rev"])
    into_exists = into in names
    if not into_exists and (into in got or os.path.lexists(d / (into + notes.SUFFIX))):
        raise notes.NotesError(f"there is already a note called {into}: pick it among the notes "
                               "to combine, or give the combined note another name",
                               code="name-taken")
    text = _combined_text(into, texts, names, into_exists)
    if len(text) > notes.NOTE_MAX:
        raise notes.NotesError(f"combined, they would be {len(text)} characters, and a note holds "
                               f"at most {notes.NOTE_MAX}", "too-long")
    new = text.encode("utf-8")
    before = meta.get(into)
    parts = [meta[n] for n in names]
    beside = _other_folder(target, "")
    gone = notes._current(beside)[1] if beside and not into_exists else None
    gone = (gone or {}).get(into, {"rev": 0, "locked": False})
    was_at = max(before["rev"] if before else 0, gone["rev"])
    entry = {"rev": was_at + 1, "author": notes.YOU, "at": time.time(),
             "hash": notes._hash(new), "tainted": any(p["tainted"] for p in parts),
             "locked": any(p["locked"] for p in parts) or gone["locked"]
             or bool(before and before["locked"])}
    if not into_exists:
        entry["made"] = notes._made(meta)
    elif "made" in before:
        entry["made"] = before["made"]
    # Who wrote the parts, by name only: a part's old versions may hold what
    # this note's readers were never given, so they stay with the part.
    wrote, sure = set(), True
    for n in dict.fromkeys((*names, into)):
        who, all_known = _writers(d, n, meta.get(n))
        wrote, sure = wrote | who, sure and all_known
    entry["writers"] = sorted(wrote)[:notes.WRITERS_MAX] + (
        [] if sure and len(wrote) <= notes.WRITERS_MAX else [notes.UNSURE])
    if target == SHARED:
        entry.update(readers=list(parts[0]["readers"]), readers_at=notes._stamp(meta))
    sources = [{"name": n, "digest": _sha(raw[n]), "entry": _plain(meta[n])}
               for n in names if n != into]
    rec = {"v": 1, "op": transfer._new_op(), "kind": "note", "action": "combine", "from": target,
           "to": target, "name": into, "digest": _sha(new), "files": len(names),
           "bytes": len(new), "parts_bytes": sum(len(raw[n]) for n in names),
           "entry": entry, "before": before, "versions": [],
           "sources": sources, "prior": _sha(raw[into]) if into_exists else "",
           "undo_of": "", "at": round(time.time(), 3), "state": "begun"}
    transfer._save(rec)
    published = False

    def back():
        """The record as it was, and the journal's: nothing was combined."""
        with contextlib.suppress(OSError, AgentFsError):
            _uncombine_entry(d, rec)
        transfer._forget(rec)
    try:
        # Each note combined away keeps its last text as a version, so its
        # whole past is there to restore from Earlier notes.
        for src in sources:
            notes._keep_version(d, src["name"], raw[src["name"]], src["entry"]["author"],
                                src["entry"]["tainted"])
        if into_exists:
            notes._keep_version(d, into, raw[into], before["author"], before["tainted"])
            if notes._read_note_bytes(d / (into + notes.SUFFIX)) != raw[into]:
                raise notes.NotesError(f"{into} changed while it was being combined; nothing "
                                       "was changed, try again")
        # Its entry first (notes._write says why): readers, taint and lock.
        meta[into] = dict(entry)
        notes._save_meta(d, meta)
        agentfs._atomic_write(d / (into + notes.SUFFIX), new, exclusive=not into_exists)
        published = True
        rec["state"] = "published"
        transfer._save(rec)
    except agentfs.Conflict:
        back()
        raise notes.NotesError(f"a note called {into} appeared meanwhile; nothing was "
                               "changed") from None
    except BaseException as err:
        if not published:
            back()
        if isinstance(err, OSError) and not published:
            raise notes.NotesError(f"they could not be combined ({err.strerror}); nothing was "
                                   "changed") from None
        raise
    return _finish_or_say(rec)


def _uncombine_entry(d: Path, rec: dict) -> None:
    """The kept note's entry as it was before a combine that did not land."""
    meta = notes._load_meta(d)
    if meta is None:
        raise notes.NotesError(f"the notes record in {_label(rec['to'])} cannot be read")
    into = rec["name"]
    if into in meta and _same(meta[into], rec["entry"]):
        if rec["before"] is None:
            del meta[into]
        else:
            meta[into] = dict(rec["before"])
        notes._save_meta(d, meta)


def _finish_combine(rec: dict) -> None:
    """The combined note's entry, each other note's tombstone, and their
    files gone: safe to repeat. A note changed by hand since (a crash, then
    an edit before recovery) is left where it is."""
    d = _dir(rec["to"])
    meta = notes._load_meta(d)
    if meta is None:
        raise notes.NotesError(f"the notes record in {_label(rec['to'])} cannot be read")
    into = rec["name"]
    data = _bytes(d, into + notes.SUFFIX)
    if data is not None and _sha(data) == rec["digest"] and \
            not _same(meta.get(into), rec["entry"]):
        # The entry was saved before the text, so this one was lost since.
        # Who reads it is what the record says now: never what the journal
        # remembers, which would bring back readers the record no longer has.
        e = dict(rec["entry"])
        if "readers" in e:
            now = meta.get(into)
            e.update(readers=[i for i in e["readers"] if now and i in now["readers"]],
                     readers_at=notes._stamp(meta),
                     tainted=e["tainted"] or now is None)
        meta[into] = e
    for src in rec["sources"]:
        n = src["name"]
        path = d / (n + notes.SUFFIX)
        cur = _bytes(d, n + notes.SUFFIX)
        if cur is not None and _sha(cur) != src["digest"]:
            continue
        e = meta.get(n)
        if e is not None and e["hash"] != "":
            meta[n] = _tombstone(e, keep_lock=True)
        if cur is not None:
            with contextlib.suppress(FileNotFoundError):
                path.unlink()
    notes._save_meta(d, meta)


# --- recovery ----------------------------------------------------------------------------

def settle(rec: dict) -> str:
    """Finish or roll back one note record left open (transfer._settle sends
    note records here; the lock is held). Returns what was done."""
    if rec["state"] == "published":
        _finish(rec)
        return "finished"
    action, frm, to, name, op = rec["action"], rec["from"], rec["to"], rec["name"], rec["op"]
    if rec.get("from_gone"):
        # What the agent had went with it. A copy half made in the other
        # folder is taken out below; one that landed stays.
        action = "copy" if action == "move" else action
    stage, hidden, file = f".t-{op}.md", f".t-{op}-gone.md", name + notes.SUFFIX
    if action == "combine" and rec.get("from_gone"):
        transfer._forget(rec)
        return "set aside: its agent is gone"
    if action == "combine":
        d = _dir(to)
        data = _bytes(d, file)
        if data is not None and _sha(data) == rec["digest"]:
            rec["state"] = "published"
            transfer._save(rec)
            _finish(rec)
            return "finished"
        _uncombine_entry(d, rec)
        transfer._forget(rec)
        return "rolled back"
    if action == "readers":
        meta = notes._load_meta(_dir(SHARED))
        if meta is None:
            raise notes.NotesError("the record of who reads the shared notes cannot be read")
        e = meta.get(name)
        if e is not None and e["readers_at"] == rec["entry"]["readers_at"]:
            _finish(rec)
            return "finished"
        transfer._forget(rec)
        return "rolled back"
    if action == "remove":
        d = _dir(frm)
        if os.path.lexists(d / hidden) and not os.path.lexists(d / file):
            rec["state"] = "published"
            transfer._save(rec)
            _finish(rec)
            return "finished"
        transfer._forget(rec)
        return "rolled back"
    sd = _dir(frm)
    try:
        dd = _dir(to)
        dd_there = dd.is_dir()
    except AgentFsError:
        dd, dd_there = None, False
    landed = False
    if dd_there and not os.path.lexists(dd / stage):
        data = _bytes(dd, file)
        landed = data is not None and _sha(data) == rec["digest"]
    if landed and (action != "move" or os.path.lexists(sd / hidden)
                   or not os.path.lexists(sd / file)):
        rec["state"] = "published"
        transfer._save(rec)
        _finish(rec)
        return "finished"
    if dd_there:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(dd / stage)
        _restore_entry(dd, name, rec["entry"], rec["before"])
    if action == "move" and os.path.lexists(sd / hidden):
        if os.path.lexists(sd / file):
            raise transfer.Stuck(f"{name} was hidden in {_label(frm)} by a move that did not "
                                 f"finish, and a new {name} is there now; the old one is in "
                                 f"notes/{hidden}")
        fd = _open(sd)
        try:
            transfer._rename(fd, hidden, fd, file)
            transfer._fsync(fd)
        finally:
            os.close(fd)
    transfer._forget(rec)
    return "rolled back"


# --- what the person does --------------------------------------------------------------

def _readers_in(target: str, entry: dict | None):
    """Who reads a note in this folder, from its entry, as results say it."""
    if target == COMMUNAL:
        return EVERY
    if target == SHARED:
        return list(entry["readers"]) if entry else []
    return [target]


def _readers_now(home: str, name: str):
    """Who reads the note in this home now; None when none, or cannot tell."""
    view = notes._Home(home)
    at = view.at(name)
    return view.readers(at[0], name) if len(at) == 1 else None


def _was(rec: dict):
    """Who read the note before a move, copy or change."""
    return list(rec["was"]) if rec["from"] == SHARED else _readers_in(rec["from"], None)


def result(rec: dict) -> dict:
    frm, to = notes.home_of(rec["from"]), notes.home_of(rec["to"])
    readers = _readers_in(rec["to"], rec["entry"])
    if rec.get("change"):
        return {"op": rec["op"], "kind": "note", "action": "readers", "name": rec["name"],
                "from": frm, "home": to, "was": _was(rec), "readers": readers,
                "rev": rec["entry"]["rev"], "left_out": rec.get("left_out", []),
                **({"undo_of": rec["undo_of"]} if rec.get("undo_of") else {})}
    out = {"op": rec["op"], "kind": "note", "action": rec["action"], "from": frm,
           "to": to, "name": rec["name"], "bytes": rec["bytes"],
           "rev": rec["entry"]["rev"], "versions": len(rec.get("versions", [])),
           "undo_of": rec.get("undo_of", ""), "readers": readers}
    if rec["action"] == "combine":
        out["combined"] = [s["name"] for s in rec["sources"]]
    return out


def history_row(rec: dict) -> dict:
    """What transfer.history says of a note's record beyond a skill's."""
    out = {"from": notes.home_of(rec["from"]), "to": notes.home_of(rec["to"]),
           "readers": _readers_in(rec["to"], rec["entry"])}
    if rec.get("change"):
        out["action"] = "readers"
        out["was"] = _was(rec)
    if rec["state"] in ("begun", "published") and rec.get("problem"):
        out["state"] = "stuck"
    return out


def _lists_in(rec: dict) -> list[list]:
    lists = [x["readers"] for x in (rec["entry"], rec.get("before")) if x and "readers" in x]
    return lists + ([rec["was"]] if "was" in rec else [])


def ids_in(rec: dict) -> set[str]:
    """The agents a record names, as a folder or on a list."""
    return ({rec["from"], rec["to"]} | {i for ids in _lists_in(rec) for i in ids}) \
        - {COMMUNAL, SHARED}


def forget_in(rec: dict, agent: str) -> bool:
    """Take `agent` out of a record (transfer.forget_agent); whether it was
    named: as a folder, or on a list of readers."""
    lists = _lists_in(rec)
    if agent not in (rec["from"], rec["to"]) and not any(agent in ids for ids in lists):
        return False
    for ids in lists:
        if agent in ids:
            ids.remove(agent)
    rec["no_undo"] = True
    for side in ("from", "to"):
        if rec[side] == agent:
            rec[side + "_gone"] = True
    return True


def _check(frm: str, to: str, name: str) -> None:
    for t in (frm, to):
        if not transfer._target_ok(t):
            raise notes.NotesError(f"not an agent id or communal: {t!r}", code="bad-name")
    notes._check_name(name)
    if frm == to:
        raise notes.NotesError(f"{name} is in {_label(to)} already", code="name-taken")


def _folder_of(home: str, name: str) -> str:
    """The folder of this home the note is in, or the home's own when there
    is none (the move then says so)."""
    if home != COMMUNAL:
        return home
    at = notes._Home(home).at(name)
    if len(at) == 2:
        raise notes.NotesError(notes._TWICE, code="name-taken")
    return at[0] if at else home


def _settled(home: str, name: str) -> None:
    """After recovery, the lock held: refuse a note an unfinished change that
    cannot be settled still holds."""
    if (home, name) in transfer.blocked():
        raise notes.NotesError(f"an unfinished change holds {name}, and it cannot be finished yet "
                               "(`agentvoice notes history` says why)")


def _do(frm: str, name: str, to: str, action: str, confirmed: bool, cfg, rev=None) -> dict:
    _check(frm, to, name)
    with agentfs._locked(), transfer.working():
        cfg = _cfg(cfg)             # here: a revoke or a quarantine may have been in the way
        transfer._recover_locked()
        for home in (frm, to):
            _settled(home, name)
        folder = _folder_of(frm, name)
        shown = _at_rev(folder, name, rev) if rev is not None else {}
        rec = _move_locked(folder, name, to, action, cfg=cfg, confirmed=confirmed, **shown)
        transfer._audit(rec, f"note_{action}")
    return result(rec)


def _at_rev(folder: str, name: str, rev: int) -> dict:
    """Refuse a note that is not at the rev the person was shown. What
    _move_locked, which reads it again, must then find."""
    _, meta, got = notes._current(folder)
    e, data = (meta or {}).get(name), got.get(name)
    if not isinstance(data, bytes) or e is None:
        return {}                                   # _move_locked says what is wrong
    if e["rev"] != rev:
        raise notes.NotesError(f"{name} has changed since it was shown; look again", code="changed",
                               readers=_readers_in(folder, e), rev=e["rev"])
    return {"expect": _sha(data), "expect_rev": rev}


def move(frm: str, name: str, to: str, *, confirmed: bool = False, cfg=None, rev=None) -> dict:
    """Move the note `name` from `frm` to `to` (agent folder ids, or
    communal), with its history and its entry. A widening move needs
    `confirmed`; `cfg` is read for the quarantine list (a fresh Config when
    None)."""
    return _do(frm, name, to, "move", confirmed, cfg, rev)


def copy(frm: str, name: str, to: str, *, confirmed: bool = False, cfg=None, rev=None) -> dict:
    return _do(frm, name, to, "copy", confirmed, cfg, rev)


def _cfg(cfg):
    if cfg is not None:
        return cfg
    from runtime import Config
    return Config()


def combine(target: str, into: str, names: list[str], *, revs: list[int], was: list) -> dict:
    """Combine the notes `names` of `target` into the topic note `into`: one
    of them (kept, the others added under it) or a new name. `revs` and
    `was` (EVERY or a list of ids), one of each per name in the same order:
    what the person was shown. A note that is not so now is refused: they
    never saw what would go into the combined one, which may be locked. (A
    lock can change without a rev, but only the person changes one, and the
    combined note keeps any part's.)"""
    if not transfer._target_ok(target):
        raise notes.NotesError(f"not an agent id or communal: {target!r}")
    notes._check_name(into)
    if not isinstance(names, list) or len(names) != len(set(names)):
        raise notes.NotesError("name each note to combine once")
    for n in names:
        notes._check_name(n)
    others = [n for n in names if n != into]
    if len(others) < 1 or len(names) < 2 or len(names) > COMBINE_MAX:
        raise notes.NotesError(f"combine takes 2 to {COMBINE_MAX} notes")
    if not (isinstance(revs, list) and isinstance(was, list) and
            len(revs) == len(was) == len(names)):
        raise notes.NotesError("say the rev and the readers each note was shown with: one --rev and "
                               "one --was for each, in the order of the names", code="bad-readers")
    with agentfs._locked(), transfer.working():
        transfer._recover_locked()
        for n in {into, *names}:
            _settled(target, n)
        rec = _combine_locked(target, into, names, dict(zip(names, zip(revs, was))))
        transfer._audit(rec, "note_combine", parts_bytes=rec["parts_bytes"])
    return result(rec)


# --- who reads a note -------------------------------------------------------------------

def roster(cfg) -> list[dict]:
    """Every agent a note can be shared with, in the roster's order: main,
    the voice agents (switched off ones and ones whose program has no notes
    tools too), then the application agents approved now whose manifest gives
    them notes. For the grid's columns and for "every agent there is now"."""
    q = _quarantined(cfg)

    def row(i, label, kind, program):
        if program == "endpoint" or not program or not agentfs._runnable(program):
            why = agentfs._why_not("notes", program)
        elif program not in agentfs.NOTES_PROGRAMS:
            why = f"{agentfs._label(program)} has no notes tools"
        else:
            why = ""
        if not notes.valid_reader(i):
            why = f"its id is {i}, a name Agent Voice keeps for itself"
        try:
            agentfs._no_link(paths.AGENTS_DIR / i)
            folder = (paths.AGENTS_DIR / i).is_dir()
        except (OSError, AgentFsError):
            folder = False
        return {"id": i, "label": label, "kind": kind, "folder": folder,
                "quarantined": q is None or i in q, "why_not": why}
    out = [row(MAIN, cfg.main_label(), "main", agentfs.program_of(MAIN, cfg))]
    out += [row(a["id"], a["label"], "voice", a.get("agent") or "") for a in cfg.all_agents()]
    taken = {a["id"] for a in out}
    out += [row(a["id"], a["label"], "app", a.get("agent") or "") for a in cfg.app_agents()
            if a.get("notes", "none") != "none" and a["id"] not in taken]
    return out


def _quarantined(cfg):
    try:
        return cfg.quarantined()
    except Exception:           # noqa: BLE001 -- unreadable reads as everyone
        return None


def parse_list(text) -> str | list[str]:
    """`@all`, `@none` or ids with commas, as EVERY or a sorted list."""
    if text == "@all":
        return EVERY
    if text == "@none":
        return []
    ids = sorted({i.strip() for i in str(text or "").split(",")})
    if not notes.valid_readers(ids):
        raise notes.NotesError(f"not a list of agents: {text!r} (@all, @none, or ids with commas "
                               f"between, at most {notes.READERS_MAX})", code="bad-readers")
    return ids


def check_new(ids, cfg, people: list[dict] | None = None) -> None:
    """Refuse to put on a list an id nobody has now, or a voice agent with
    no folder: making its folder is what clears an id of an earlier agent's
    places (notes.forget_agent)."""
    if not ids:
        return
    if not cfg.settings_readable():
        raise notes.NotesError("the settings cannot be read, so which agents there are cannot "
                               "be told")
    known = {a["id"]: a for a in (roster(cfg) if people is None else people)}
    for i in ids:
        if i not in known or not notes.valid_reader(i):
            raise notes.NotesError(f"there is no agent {i!r} to share a note with",
                                   code="unknown-agent")
        if known[i]["kind"] == "voice" and not known[i]["folder"]:
            raise notes.NotesError(f"{known[i]['label']} has no folder yet; it gets one when Agent "
                                   "Voice next starts", code="no-folder")


CHANGES = ("add", "remove", "set", "all", "each", "none")


def _wanted(change: str, ids: list[str], now, cfg) -> tuple[object, list[str]]:
    """(who reads it after the change, the agents that could not be listed)."""
    if change == "all":
        return EVERY, []
    if change == "none":
        return [], []
    if change == "set":
        return ids, []
    if change == "add":
        return (EVERY if now == EVERY else sorted({*now, *ids})), []
    if change == "remove" and now != EVERY:
        return [i for i in now if i not in ids], []
    # A list of the agents there are now: one added later is not on it.
    if not cfg.settings_readable():
        raise notes.NotesError("the settings cannot be read, so which agents there are cannot "
                               "be told")
    people = roster(cfg)
    missing = [i for i in ids if i not in {a["id"] for a in people}]
    if missing:
        raise notes.NotesError(f"there is no agent {missing[0]!r}", code="unknown-agent")
    able = [a["id"] for a in people if notes.valid_reader(a["id"])
            and (a["kind"] != "voice" or a["folder"])]
    return (sorted(i for i in able if i not in ids),
            sorted(a["id"] for a in people if a["id"] not in able and a["id"] not in ids))


def _gains(now, then) -> bool:
    """Whether some agent reads the note after that did not before."""
    if now == EVERY:
        return False
    return then == EVERY or any(i not in now for i in then)


def change_readers(home: str, name: str, change: str, ids=(), *, was=None, rev=None,
                   confirmed: bool = False, cfg=None) -> dict:
    """notes.set_readers' work: only it calls this. `ids` for add, remove and
    set; `was` (EVERY or a list) and `rev`: what the person was shown, and a
    note that is not so now is refused, asked again."""
    notes._check_home(home)
    notes._check_name(name)
    ids = sorted(set(ids)) if isinstance(ids, (list, tuple)) else [""]
    if change not in CHANGES or (change in ("add", "remove", "set")) != bool(ids) \
            or not notes.valid_readers(ids):
        raise notes.NotesError("not a change of readers", code="bad-readers")
    with agentfs._locked(), transfer.working():
        cfg = _cfg(cfg)             # here: a revoke or a quarantine may have been in the way
        transfer._recover_locked()
        _settled(home, name)
        folder = _folder_of(home, name)
        _, meta, got = notes._current(folder)
        if got.get(name) is None:
            raise notes.NotesError(f"there is no note called {name}", code="not-found")
        if meta is None:
            raise notes.NotesError(notes._BROKEN_SHARED if folder == SHARED else notes._BROKEN,
                                   "unreadable-record", "unreadable-record")
        if isinstance(got[name], notes.NotesError):
            raise got[name]
        e = meta[name]
        now = _readers_in(folder, e)
        if (was is not None and was != now) or (rev is not None and rev != e["rev"]):
            raise notes.NotesError(f"{name} or who reads it has changed since it was shown; look "
                                   "again", code="changed", readers=now, rev=e["rev"])
        then, left_out = _wanted(change, ids, now, cfg)
        if then == now:
            if folder == SHARED and change in ("none", "set", "each"):
                # Chosen, if already so: an agent in the trash that read it
                # does not get it back (notes._give_back_locked).
                e["readers_at"] = notes._stamp(meta)
                notes._save_meta(_dir(SHARED), meta)
            return {"op": "", "kind": "note", "action": "readers", "name": name, "from": home,
                    "home": home, "was": now, "readers": now, "rev": e["rev"], "left_out": left_out}
        if then != EVERY:
            if len(then) > notes.READERS_MAX:
                raise notes.NotesError(f"a note is shared with at most {notes.READERS_MAX} agents; "
                                       "share it with every agent instead", code="too-many")
            check_new([i for i in then if now == EVERY or i not in now], cfg)
        if _gains(now, then) and not confirmed:
            _must_confirm(_why_confirm(cfg, folder, COMMUNAL if then == EVERY else SHARED,
                                       name, e))
        # The text the person was asked about, should an editor save it now.
        rec = _to_readers(folder, name, then, left_out=left_out, expect=_sha(got[name]),
                          expect_rev=e["rev"])
        transfer._audit(rec, "note_readers")
    return result(rec)


def _to_readers(folder: str, name: str, then, **kw) -> dict:
    """The note in `folder` read by `then` (EVERY or a list), the lock held:
    a move to where that is kept, or a new list where it is."""
    if then != EVERY and folder == SHARED:
        return _relist(name, then, **kw)
    return _move_locked(folder, name, COMMUNAL if then == EVERY else SHARED, "move",
                        readers=None if then == EVERY else then, change=True, **kw)


def _relist(name: str, then: list[str], *, undo_of: str = "", expect: str | None = None,
            expect_rev: int | None = None, left_out: list | None = None) -> dict:
    """One list to another: only the note's entry changes, in one save."""
    d, meta, got = notes._current(SHARED)
    e, data = meta[name], got[name]
    if isinstance(data, notes.NotesError):
        raise data
    if expect is not None and (_sha(data) != expect or e["rev"] != expect_rev):
        raise notes.NotesError(f"{name} changed since; Undo is refused, since it would show an "
                               "agent what was written after" if undo_of else
                               f"{name} has changed since it was shown; look again", code="changed",
                               readers=list(e["readers"]), rev=e["rev"])
    entry = {**e, "readers": sorted(then), "readers_at": notes._stamp(meta)}
    rec = {"v": 1, "op": transfer._new_op(), "kind": "note", "action": "readers", "from": SHARED,
           "to": SHARED, "name": name, "digest": _sha(data), "files": 1, "bytes": len(data),
           "entry": entry, "before": None, "versions": [], "was": list(e["readers"]),
           "change": True, "undo_of": undo_of, "at": round(time.time(), 3), "state": "begun"}
    if left_out:
        rec["left_out"] = sorted(left_out)
    transfer._save(rec)
    meta[name] = dict(entry)
    try:
        # Once more, as a move does: an editor may have saved it just now.
        if notes._read_note_bytes(d / (name + notes.SUFFIX)) != data:
            raise notes.NotesError(f"{name} changed while this was done; nothing was changed, "
                                   "look again", code="changed", readers=rec["was"], rev=e["rev"])
        notes._save_meta(d, meta)
    except BaseException:
        transfer._forget(rec)
        raise
    return _finish_or_say(rec)


def _list_stamp(name: str) -> int | None:
    """When the shared folder last had a list for this name, a gone one
    included. A note that every agent reads and that had a list in between
    differs in it, whatever the clock did."""
    e = (notes._load_meta(_dir(SHARED)) or {}).get(name)
    return e["readers_at"] if e else None


def _undo_readers(rec: dict) -> dict:
    """Undo a change of readers, unless they changed since. One that gives an
    agent the note back is also refused when the text changed: what was
    written after "take away" was not written for that agent."""
    name, folder, op = rec["name"], rec["to"], rec["op"]
    then = _was(rec)
    _, meta, got = notes._current(folder)
    e = (meta or {}).get(name)
    if notes.home_of(folder) == COMMUNAL and _folder_of(COMMUNAL, name) != folder \
            or got.get(name) is None or e is None \
            or (folder == COMMUNAL and _list_stamp(name) != rec.get("left_at", -1)) \
            or (folder == SHARED and e["readers_at"] != rec["entry"]["readers_at"]):
        raise notes.NotesError(f"who reads {name} has changed since; Undo is refused",
                               code="changed",
                               readers=_readers_now(notes.home_of(folder), name))
    # Nobody goes back on a list who could not be put there today. Refused
    # when it only gives; taking it from every agent goes on without them.
    now, left_out = _readers_in(folder, e), []
    if then != EVERY and notes.home_of(rec["from"]) == COMMUNAL:
        cfg = _cfg(None)
        if now != EVERY:
            check_new([i for i in then if i not in now], cfg)
        for i in then if now == EVERY else ():
            try:
                check_new([i], cfg)
            except notes.NotesError as why:
                if why.code not in ("unknown-agent", "no-folder"):
                    raise
                left_out.append(i)
        then = [i for i in then if i not in left_out]
    tied = {}
    if notes.home_of(rec["from"]) != COMMUNAL or _gains(_readers_in(folder, e), then):
        tied = {"expect": rec["digest"], "expect_rev": rec["entry"]["rev"]}
    if notes.home_of(rec["from"]) != COMMUNAL:
        return _move_locked(folder, name, rec["from"], "move", undo_of=op, change=True, **tied)
    return _to_readers(folder, name, then, undo_of=op, left_out=left_out, **tied)


def undo(op: str) -> dict:
    """Undo the note move, copy or change of readers `op`, if neither side
    changed since."""
    return transfer._undo(op, "note")


def undo_locked(rec: dict) -> dict:
    """transfer._undo's note half: the record is a finished, undoable note
    record and the lock is held."""
    name, op = rec["name"], rec["op"]
    for home in (rec["from"], rec["to"]):
        _settled(notes.home_of(home), name)
    if rec.get("change"):
        return _undo_readers(rec)
    if rec["action"] == "move":
        return _move_locked(rec["to"], name, rec["from"], "move", undo_of=op,
                            expect=rec["digest"], expect_rev=rec["entry"]["rev"],
                            readers=rec.get("was"))
    if rec["action"] == "copy":
        sd = _dir(rec["from"])
        data = _bytes(sd, name + notes.SUFFIX)
        if data is None or _sha(data) != rec["digest"]:
            raise notes.NotesError(f"the original {name} in {_label(rec['from'])} changed or is "
                                   "gone since it was copied; Undo is refused, since it would "
                                   "remove the only copy as it was", code="changed")
        return _remove_locked(rec["to"], name, undo_of=op, expect=rec["digest"],
                              expect_rev=rec["entry"]["rev"], versions=rec["versions"])
    raise notes.NotesError("that cannot be undone")


def history(limit: int = 20) -> list[dict]:
    return transfer.history(limit, kind="note")


def lanes(cfg) -> dict:
    """Every notes home as a lane, for the Notes screens: the main agent's,
    each agent's, and Communal's, each note with its topic label, first line
    and who reads it; and the agents a note can be shared with. A folder that
    cannot be read is a lane with its problem."""
    labels = notes.labels(cfg)
    q = _quarantined(cfg)
    targets = [MAIN] + [t for t in agentfs.targets() if t not in (COMMUNAL, MAIN)] + [COMMUNAL]
    out = []
    for t in targets:
        lane = {"id": t, "label": "Communal" if t == COMMUNAL else labels.get(t, t),
                "quarantined": t != COMMUNAL and (q is None or t in q),
                "notes": [], "locked_all": False, "problem": ""}
        try:
            got = notes.list_notes(t, reader=PERSON)
        except (AgentFsError, OSError) as e:
            lane["problem"] = str(e)
            out.append(lane)
            continue
        for n in got["notes"]:
            n["author_label"] = labels.get(n["author"], n["author"])
        lane.update(notes=got["notes"], locked_all=got["locked_all"], problem=got["problem"])
        out.append(lane)
    try:
        agents = roster(cfg)
    except Exception:           # noqa: BLE001 -- no columns rather than no notes
        agents = []
    return {"lanes": out, "agents": agents, "quarantine_readable": q is not None}


# --- CLI -----------------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="agentvoice notes",
                                 description="Moving, copying and combining notes, and who reads "
                                             "each. "
                                             "One folder's notes: agentvoice agents notes.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("lanes", help="every notes folder, each note with its topic")
    p.add_argument("--json", action="store_true")
    for verb, what in (("move", "move a note, with its history, to another agent or Communal"),
                       ("copy", "copy a note, with its history, to another agent or Communal")):
        p = sub.add_parser(verb, help=what)
        p.add_argument("frm", metavar="FROM", help="an agent's folder id, or communal")
        p.add_argument("name")
        p.add_argument("to", metavar="TO", help="an agent's folder id, or communal")
        p.add_argument("--confirm", action="store_true",
                       help="into Communal, out of a quarantined agent, or a note that may hold "
                            "text from web pages: you were asked")
        p.add_argument("--rev", type=int, help="only if the note is still at this rev")
        p.add_argument("--json", action="store_true")
    p = sub.add_parser("readers", help="change which agents read a note")
    p.add_argument("home", metavar="HOME", help="an agent's folder id, or communal")
    p.add_argument("name")
    p.add_argument("change", choices=CHANGES,
                   help="add ID, remove ID, set ID,ID, all (every agent, new ones too), each (a "
                        "list of every agent there is now) or none")
    p.add_argument("ids", nargs="?", metavar="IDS")
    p.add_argument("--was", metavar="LIST",
                   help="only if these read it now: @all, @none or ID,ID")
    p.add_argument("--rev", type=int, help="only if the note is still at this rev")
    p.add_argument("--confirm", action="store_true",
                   help="every agent, a note out of a quarantined agent's folder, or one that may "
                        "hold text from web pages: you were asked")
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("search", help="your search over every note; the words on stdin")
    p.add_argument("--line", action="store_true",
                   help="the words are one line holding a JSON string")
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("combine", help="combine notes of one folder into one topic note")
    p.add_argument("target", help="an agent's folder id, or communal")
    p.add_argument("into", help="the note kept (one of NAMES), or a new note's name")
    p.add_argument("names", nargs="+", metavar="NAME")
    p.add_argument("--rev", type=int, action="append", default=[], metavar="REV",
                   help="the rev each NAME was shown at, in their order")
    p.add_argument("--was", action="append", default=[], metavar="LIST",
                   help="who read each NAME then, in their order: @all, @none or ID,ID")
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("undo", help="undo a move, a copy or a change of readers, if nothing "
                                    "changed since")
    p.add_argument("op", help="its id, from the move's output or `history`")
    p.add_argument("--json", action="store_true")
    p = sub.add_parser("history", help="the moves, copies, combines and changes of readers recorded")
    p.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    from speech_text import safe_for_terminal as safe
    try:
        if a.cmd == "lanes":
            from runtime import Config
            got = lanes(Config())
            if a.json:
                print(json.dumps(got, ensure_ascii=False))
            else:
                for lane in got["lanes"]:
                    print(safe(lane["label"]) + (" (quarantined)" if lane["quarantined"] else ""))
                    for n in lane["notes"]:
                        print(safe(f"  {n['name']}  {n['first_line']}"))
                    if lane["problem"]:
                        print(safe(f"  ! {lane['problem']}"))
            return 0
        if a.cmd == "history":
            got = history()
            if a.json:
                print(json.dumps(got))
            else:
                for r in got:
                    where = (f"{r['from']} → {r['to']}" if r["action"] in ("move", "copy")
                             else f"in {r['from']}")
                    extra = (" (undone)" if r["state"] == "undone" else
                             f" ({r['state']}: {r['problem']})" if r["state"] == "stuck" else
                             " (undo)" if r["undo_of"] else "")
                    print(safe(f"{r['op']}  {r['action']} {r['name']} {where}{extra}"))
            return 0
        if a.cmd == "undo":
            print(json.dumps(undo(a.op)))
            return 0
        if a.cmd == "combine":
            print(json.dumps(combine(a.target, a.into, list(a.names), revs=a.rev,
                                     was=[parse_list(w) for w in a.was])))
            return 0
        if a.cmd == "readers":
            ids = parse_list(a.ids) if a.ids is not None else []
            if not isinstance(ids, list):
                raise notes.NotesError("name the agents by id; for every agent use `all`",
                                       code="bad-readers")
            got = notes.set_readers(a.home, a.name, a.change, ids, actor=PERSON,
                                    was=None if a.was is None else parse_list(a.was),
                                    rev=a.rev, confirmed=a.confirm)
            if a.json:
                print(json.dumps(got, ensure_ascii=False))
            else:
                who = ("every agent" if got["readers"] == EVERY else
                       ", ".join(got["readers"]) or "no agent")
                print(safe(f"{got['name']} (in {got['home']}) is read by {who}"
                           + (f"; undo {got['op']}" if got["op"] else "")))
            return 0
        if a.cmd == "search":
            got = notes.search(_words(a.line), reader=PERSON)
            if a.json:
                print(json.dumps(got, ensure_ascii=False))
            else:
                for h in got["hits"]:
                    print(safe(f"{h['home']}/{h['name']}: {h['line']}"))
                if got["more"]:
                    print("…and more")
            return 0
        fn = move if a.cmd == "move" else copy
        print(json.dumps(fn(a.frm, a.name, a.to, confirmed=a.confirm, rev=a.rev)))
        return 0
    except (OSError, AgentFsError) as e:
        print(f"agentvoice notes: {safe(str(e))}", file=sys.stderr)
        if getattr(a, "json", False):
            print(json.dumps(notes.error_out(e), ensure_ascii=False))
        elif a.cmd in ("move", "copy"):
            return 3 if notes.exit_code(e) == 3 else 1      # as before there was --json
        return notes.exit_code(e)


def _words(line: bool) -> str:
    """What to search for, from stdin: never argv, which every local account
    can read."""
    cap = 6 * notes.QUERY_MAX + 100
    data = sys.stdin.buffer.readline(cap) if line else sys.stdin.buffer.read(cap)
    try:
        text = data.decode("utf-8")
        text = json.loads(text) if line else text
    except ValueError:
        raise notes.NotesError("the words are not one line of JSON" if line
                               else "the words are not UTF-8") from None
    if not isinstance(text, str):
        raise notes.NotesError("the JSON line must hold a string")
    return text


if __name__ == "__main__":
    sys.exit(main())
