"""Give agents new ids, carrying everything kept under the old ones
(the bug backlog, 2026-12-22).

An agent's id is made from its first name and never changes by itself, so an
agent offered "jarvis" as a name and called Hazel ever since is still
`jarvis-ajc` underneath. This moves such an id:

    agentvoice agents rename-ids OLD=NEW [OLD=NEW ...]           what it would do
    agentvoice agents rename-ids OLD=NEW [OLD=NEW ...] --apply   do it

What moves: the settings (the agent's entry, the crew links, quarantine and
every other list of ids), its folder, its chats and their sessions, its
notes' authorship, its figures, its place on the Crew map, its environment.
What does not: the audit log, which says what happened under the name it
happened under, and the trash.

It refuses while the service runs: the daemon holds chats and settings in
memory and would write the old ids back. Everything it changes is copied
aside first, and a failure part way puts all of it back. The way back
afterwards is the same command the other way round.
"""
from __future__ import annotations

import argparse
import contextlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import agentfs
import paths

PLUGIN = "duaneoca.agentvoice"
ID = re.compile(r"[a-z0-9][a-z0-9-]{0,47}")
RESERVED = {"main", "guide", "you", agentfs.COMMUNAL}
#: Fields that hold words, not ids. An id is matched whole everywhere else,
#: but an agent may be *called* what its id is, or a message may be one word.
WORDS = {"name", "label", "title", "text", "heard", "reply", "said", "summary",
         "description", "instructions", "phrase", "query", "note", "display",
         # A voice or a program may share an agent's plain-word id.
         "mainName", "voice", "model", "agent", "program", "endpointModel", "effort",
         # What a journal record says was done.
         "kind", "action", "state"}

#: Lists of a note's readers and writers, in its record and in the journal.
LISTS = {"readers", "was", "left_out", "writers"}


class RenameError(Exception):
    """Nothing was changed, and why."""


def swap(value, ids: dict[str, str], field: str = "", keys: bool = True):
    """`value` with every whole string, and every key, that is an old id
    made the new one, except in the fields that hold words. `keys` is off
    inside a notes record and a journal record: their keys are notes' names
    and fields, never ids, and a note or a field called what an agent's id
    was would lose what is under it (its lock and taint, or all of it)."""
    if isinstance(value, dict):
        if not field and (set(value) == {"version", "notes"} or {"op", "kind", "state"} <= set(value)):
            keys = False
        out = {ids.get(k, k) if keys else k: swap(v, ids, k, keys) for k, v in value.items()}
        for k in LISTS & set(out):
            if isinstance(out[k], list) and all(isinstance(i, str) for i in out[k]):
                # As notes.py keeps them: once each, though the new id may be
                # there already as an earlier agent's.
                out[k] = sorted(set(out[k]))
        return out
    if isinstance(value, list):
        return [swap(v, ids, field, keys) for v in value]
    if isinstance(value, str) and field not in WORDS:
        return ids.get(value, value)
    return value


def _state_home() -> Path:
    return Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state")


def stores() -> list[Path]:
    """Every JSON file that may hold an agent's id."""
    data, out = paths.DATA_DIR, []
    for folder, pattern in ((data / "chats", "*.json"), (data / "stats", "*.json"),
                            (paths.AGENTS_DIR / ".transfers", "*.json"),
                            (paths.AGENTS_DIR / ".transfers-shared", "*.json"),
                            (paths.AGENTS_DIR, ".state.json"),
                            (paths.AGENTS_DIR, "*/notes/.meta.json"),
                            (paths.COMMUNAL_DIR, "notes/.meta.json"),
                            (paths.COMMUNAL_DIR, "shared-notes/.meta.json"),
                            (paths.CONFIG_DIR, "agent-env.json"),
                            (_state_home() / "agentvoice", "crew-layout.json"),
                            (_state_home() / "agentvoice", "tools-notice.json")):
        out += [p for p in sorted(folder.glob(pattern)) if p.is_file() and not p.is_symlink()]
    return out


def _write(path: Path, data: bytes) -> None:
    """Into place by rename, keeping the file's mode."""
    mode = path.stat().st_mode & 0o777
    tmp = path.with_name(f".{path.name}.{os.getpid()}.rename")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, mode)
    with os.fdopen(fd, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def service_running() -> bool:
    """Anything but a clear "no" counts as running."""
    try:
        got = subprocess.run(["systemctl", "--user", "is-active", "agentvoice"],
                             capture_output=True, text=True, timeout=10).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return True
    return got not in ("inactive", "failed", "unknown")


def save_setting(key: str, value) -> None:
    done = subprocess.run(["omarchy", "bar", "set", PLUGIN, key, json.dumps(value), "--json"],
                          capture_output=True, text=True, timeout=30)
    if done.returncode != 0:
        raise RenameError(f"{key} could not be saved: "
                          f"{(done.stderr or done.stdout).strip()[-200:] or 'no reason given'}")


def parse(pairs: list[str]) -> dict[str, str]:
    ids: dict[str, str] = {}
    for p in pairs:
        old, eq, new = p.partition("=")
        if not eq or not ID.fullmatch(old) or not ID.fullmatch(new):
            raise RenameError(f"{p!r} is not OLD=NEW, two ids of letters, digits and dashes")
        if old in RESERVED or new in RESERVED:
            raise RenameError(f"{p}: {old if old in RESERVED else new} is kept for Agent Voice itself")
        if old in ids or new in ids.values():
            raise RenameError(f"{p}: that id is named twice")
        ids[old] = new
    if set(ids) & set(ids.values()):
        raise RenameError("an id cannot be both given up and taken in one go")
    return ids


def plan(ids: dict[str, str], settings: dict, taken=()) -> dict:
    """What would change: {"settings": {key: new value}, "files": [(path,
    new bytes)], "folders": [(old, new)]}. Reads only; raises RenameError
    for anything that makes the whole of it unsafe."""
    entries = settings.get("voiceAgents")
    have = {e.get("id") for e in entries if isinstance(e, dict)} if isinstance(entries, list) else set()
    for old, new in ids.items():
        if old not in have:
            raise RenameError(f"no agent in the settings has the id {old}")
        if new in have or new in set(taken) or os.path.lexists(paths.AGENTS_DIR / new):
            raise RenameError(f"{new} is taken")
        inbox = paths.RUNTIME_DIR / "crew" / "inbox" / f"{old}.jsonl"
        if inbox.exists() and inbox.stat().st_size:
            raise RenameError(f"{old} has a message waiting, signed for that id; "
                              "let it be delivered first")
    changed = {}
    for key, value in settings.items():
        new_value = swap(value, ids, key)
        if new_value != value:
            if key == "appAgentApprovals":
                # An approval is for one manifest under one id. Never carried.
                raise RenameError("an application agent's approval names that id")
            changed[key] = new_value
    files = []
    for path in stores():
        try:
            raw = path.read_bytes()
        except OSError as e:
            raise RenameError(f"{path} cannot be read ({e.strerror})") from None
        if not any(old.encode() in raw for old in ids):
            continue
        try:
            value = json.loads(raw)
        except ValueError:
            raise RenameError(f"{path} is not JSON, so what it says about an agent "
                              "cannot be moved") from None
        moved = swap(value, ids)
        if moved != value:
            indent = 1 if raw.count(b"\n") > 2 else None
            data = json.dumps(moved, ensure_ascii=False, indent=indent).encode()
            if len(data) > agentfs.READ_CAP >= len(raw):
                raise RenameError(f"{path} would be too large to read back with the longer id")
            files.append((path, data))
    folders = [(paths.AGENTS_DIR / o, paths.AGENTS_DIR / n) for o, n in ids.items()
               if (paths.AGENTS_DIR / o).is_dir()]
    return {"settings": changed, "files": files, "folders": folders, "ids": dict(ids)}


def _taken(ids: dict[str, str], cfg) -> set[str]:
    """The new ids an application agent claims, its approval holding or not:
    it would get the notes shared with the voice agent. Cannot tell: taken."""
    return set(cfg.app_ids()[0]) | {n for n in ids.values()
                                    if cfg.app_claimed(n) or agentfs._approval(n) is None}


def _who_reads(path: Path) -> bool:
    """A record of who reads notes, or of a change to that an Undo goes by."""
    return path.parent.name in (".transfers", ".transfers-shared") or \
        path == paths.COMMUNAL_DIR / "shared-notes" / ".meta.json"


def _nobody(data: bytes, ids: dict[str, str]) -> bytes:
    """The shared notes' record with none of these ids on a list."""
    value = json.loads(data)
    gone = {*ids, *ids.values()}
    for e in value.get("notes", {}).values():
        if isinstance(e, dict) and isinstance(e.get("readers"), list):
            e["readers"] = [i for i in e["readers"] if i not in gone]
    return json.dumps(value, ensure_ascii=False, indent=1).encode()


def settle(ids: dict[str, str]) -> None:
    """Before anything is renamed, the lock held: no note may be half moved
    (its journal names the old ids), and a new id left on a note's list by an
    agent long gone is taken off it first."""
    import notes
    import transfer
    transfer._recover_locked()
    if transfer.pending():
        raise RenameError("a change to a note or a skill did not finish and cannot be settled "
                          "(`agentvoice notes history` says why)")
    if notes._load_meta(notes.notes_dir(notes.SHARED)) is None:
        raise RenameError("the record of who reads the shared notes cannot be read")
    for new in ids.values():
        notes._forget_locked(new)


def apply(p: dict, settings: dict, save=save_setting, backup_root: Path | None = None) -> Path:
    """Do it, or put back everything done so far and raise. Returns the
    folder the old copies are in. While it runs neither id reads a shared
    note, and the new one is put on the lists last, once the settings say
    whose it is: killed on the way, it leaves no id on a list that another
    agent could have next."""
    root = backup_root or paths.DATA_DIR / "backups"
    paths.private_dir(root)
    kept = root / f"rename-ids-{time.strftime('%Y-%m-%d-%H%M%S')}"
    kept.mkdir(mode=0o700)
    old_settings = {k: settings[k] for k in p["settings"]}
    (kept / "settings.json").write_text(json.dumps(old_settings, indent=1, ensure_ascii=False))
    os.chmod(kept / "settings.json", 0o600)
    copies = []
    for i, (path, _) in enumerate(p["files"]):
        copy = kept / f"{i:04d}-{path.name.lstrip('.')}"
        shutil.copy2(path, copy)
        copies.append((path, copy))
    (kept / "files.json").write_text(json.dumps([[str(a), b.name] for a, b in copies], indent=1))
    undo = []
    try:
        # Files first, by their old paths: a notes list sits in a folder
        # that is about to move.
        last = []
        for (path, data), (_, copy) in zip(p["files"], copies):
            if _who_reads(path):
                last.append((path, data))
                if path.name != ".meta.json":
                    continue
                data = _nobody(data, p["ids"])
            undo.append(lambda path=path, copy=copy: _write(path, copy.read_bytes()))
            _write(path, data)
        for old, new in p["folders"]:
            os.rename(old, new)
            undo.append(lambda old=old, new=new: os.rename(new, old))
        for key, value in p["settings"].items():
            undo.append(lambda key=key: save(key, old_settings[key]))
            save(key, value)
        kept_of = dict(copies)
        for path, data in last:
            # Back to nobody first: the step that gave it that undoes the rest.
            undo.append(lambda path=path: _write(path, _nobody(kept_of[path].read_bytes(), p["ids"])
                                                 if path.name == ".meta.json" else
                                                 kept_of[path].read_bytes()))
            _write(path, data)
    except BaseException as e:
        stuck = []
        for back in reversed(undo):
            try:
                back()
            except Exception as again:                 # keep putting the rest back
                stuck.append(str(again))
        if stuck:
            raise RenameError(f"it failed ({e}) and not all of it could be put back "
                              f"({'; '.join(stuck)}); the old copies are in {kept}") from e
        if isinstance(e, Exception):
            raise RenameError(f"nothing was changed: {e}") from e
        raise
    return kept


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="agentvoice agents rename-ids",
                                 description="Give agents new ids, and move everything kept under the old ones.")
    ap.add_argument("pairs", nargs="+", metavar="OLD=NEW")
    ap.add_argument("--apply", action="store_true", help="do it; without this, only say what would change")
    a = ap.parse_args(argv)
    from chats import ChatStore
    from runtime import Config
    from speech_text import safe_for_terminal as safe
    try:
        ids = parse(a.pairs)
        if a.apply and service_running():
            raise RenameError("stop Agent Voice first (agentvoice stop): it keeps the old ids "
                              "in memory and would write them back")
        with agentfs._locked(), ChatStore()._locked():
            cfg = Config()
            if not cfg.settings_readable():
                raise RenameError("the settings cannot be read")
            settings = cfg._from_shell_json()
            taken = _taken(ids, cfg)
            if a.apply:
                plan(ids, settings, taken=taken)     # refuses before anything changes
                settle(ids)
            p = plan(ids, settings, taken=taken)
            for old, new in ids.items():
                print(f"{old} → {new}")
            print(f"  settings: {', '.join(sorted(p['settings'])) or 'none'}")
            print(f"  files:    {len(p['files'])}")
            print(f"  folders:  {len(p['folders'])}")
            if not a.apply:
                print("Nothing was changed. Add --apply to do it.")
                return 0
            kept = apply(p, settings)
        print(f"Done. The old copies are in {kept}. Start Agent Voice again: agentvoice start")
        return 0
    except (RenameError, agentfs.AgentFsError, OSError) as e:
        print(f"agentvoice agents rename-ids: {safe(str(e))}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    with contextlib.suppress(BrokenPipeError):
        sys.exit(main(sys.argv[1:]))
