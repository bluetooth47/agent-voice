"""Read the programs' own records. Cache conclusions, never conversation text."""
import json
import os
import re
import sqlite3
from contextlib import closing
from functools import lru_cache
from pathlib import Path

from appsettings import plain_label
from appwatch_local import Pause, boot, process, read, signature, stuck

DONE = "finished its turn"
OLD = "had already finished its turn before this watch began"
LIMIT = "stopped: usage limit"
ERROR = "stopped: hit an error"
INTERRUPTED = "was stopped before it finished"
LOST = "ended without finishing"
UNKNOWN = "stopped; can't tell how"
NOWHERE = "can't tell which folder this chat is in"
ID = re.compile(r"[a-zA-Z0-9_-]{1,128}")


def claude_home():
    return Path(os.getenv("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")


def codex_home():
    return Path(os.getenv("CODEX_HOME") or Path.home() / ".codex")


def desktops():
    config = Path(os.getenv("XDG_CONFIG_HOME") or Path.home() / ".config")
    return config / "Claude/claude-code-sessions"


def outcome(rows):
    if not rows:
        return None
    last = rows[-1]
    duration = last["type"] == "system"
    if duration and len(rows) >= 2:
        last = rows[-2]
    if last["type"] == "assistant":
        if type(last.get("isApiErrorMessage", False)) is not bool:
            raise ValueError
        if last.get("isApiErrorMessage"):
            return LIMIT if last.get("error") == "rate_limit" else ERROR
        # Only a terminal session writes turn_duration after its last message:
        # Desktop and the others end on the end_turn itself (the 10 s hold
        # and a status of idle stand behind it).
        if last["message"].get("stop_reason") == "end_turn" and (
                duration or last.get("entrypoint") not in (None, "cli")):
            return DONE
    if last["type"] == "user":
        content = last["message"]["content"]
        if isinstance(content, list):
            content = " ".join(c.get("text", "") for c in content)
        if content.startswith("[Request interrupted by user"):
            return INTERRUPTED
    return UNKNOWN


def local_command(r):
    """/cost and its like write user records that start no turn."""
    content = (r.get("message") or {}).get("content")
    return bool(r.get("isMeta")) or isinstance(content, str) and content.startswith(
        ("<command-name>", "<local-command-"))


@lru_cache(maxsize=256)
def tail(path, mark, codex):
    size = mark[2]
    with path.open("rb") as f:
        length = 65536
        while True:
            offset = max(0, size - length)
            f.seek(offset)
            data = f.read(length)
            if offset:
                data = data.partition(b"\n")[2]
            # A last line still being written, or cut short by a crash.
            whole = data.rfind(b"\n") + 1
            # Whether something that may have begun a turn follows the last
            # record judged: a line cut short, or one passed over.
            cut, data = whole < len(data), data[:whole]
            # A command that printed its own output ran here: it began no turn.
            command = hidden = False
            title, rows, result = "", [], None
            for line in data.splitlines():
                r = json.loads(line)
                kind = r["type"]
                if codex:
                    if kind != "event_msg":
                        continue
                    payload = r["payload"]
                    event = payload["type"]
                    if event == "task_started":
                        result = "busy"
                    elif event == "turn_aborted":
                        result = INTERRUPTED
                    elif event == "task_complete":
                        err = payload.get("error")
                        result = DONE if err is None else (
                            LIMIT if err.get("codex_error_info") == "usage_limit_exceeded" else ERROR)
                elif not r.get("isSidechain"):
                    if kind == "custom-title":
                        title = plain_label(r["customTitle"])
                    if kind == "user" and local_command(r):
                        text = str((r.get("message") or {}).get("content"))
                        if text.startswith(("<local-command-stdout>", "<local-command-stderr>")):
                            command = False
                        elif text.startswith(("<command-name>", "<local-command-")):
                            command = True
                        else:
                            hidden = True
                        continue
                    if kind in ("assistant", "user") or (
                            kind == "system" and r.get("subtype") == "turn_duration"):
                        rows.append(r)
                        command = hidden = False
            if not offset or length >= 4194304 or result or len(rows) >= 2:
                break
            length *= 2
    if list(mark) != signature(path):
        raise ValueError
    # How a turn ends is the last thing Codex writes: none in the whole
    # window, with more before it, is a turn still under way.
    if codex and result is None and offset:
        result = "busy"
    return title, result if codex else outcome(rows), cut or command or hidden


def summary(path, codex=False):
    mark = signature(path)
    if not mark:
        raise ValueError
    title, result, after = tail(path, tuple(mark), codex)
    return title, result, mark, after


def transcript(sid):
    if not ID.fullmatch(sid):
        raise ValueError
    path, = (claude_home() / "projects").glob(f"*/{sid}.jsonl")
    return path


def registries():
    for path in (claude_home() / "sessions").glob("*.json"):
        try:
            r = json.loads(read(path))
            if path.stem == str(int(r["pid"])) and ID.fullmatch(r["sessionId"]):
                yield r
        except (OSError, ValueError, KeyError, TypeError):
            continue


def desktop(path):
    d = json.loads(read(path, 1048576))
    if d["sessionId"] != path.stem or not ID.fullmatch(d["cliSessionId"]):
        raise ValueError
    return d


def connect():
    db = codex_home() / "state_5.sqlite"
    # With no write-ahead log beside it, a read-only open would create one.
    how = "?mode=ro" if Path(str(db) + "-wal").exists() else "?mode=ro&immutable=1"
    return sqlite3.connect(db.as_uri() + how, uri=True, timeout=.5)


def threads(sid=None):
    sql = "SELECT id, rollout_path, title, name FROM threads "
    with closing(connect()) as conn:
        rows = conn.execute(sql + "WHERE id=?", (sid,)) if sid else conn.execute(
            sql + "ORDER BY updated_at_ms DESC LIMIT 10000")
        for key, name, title, alias in rows:
            if ID.fullmatch(key):
                yield key, Path(name), plain_label(alias or title or key), plain_label(title or "")


#: What each record has named so far: {(path, device, inode): (read up to, folders, its time then)}.
#: A record only grows, so each part is read once.
_named: dict = {}
_CWD = re.compile(rb'(?<!\\)"cwd"\s*:\s*"((?:[^"\\]|\\.)*)"')
#: A longer line than this is no record of theirs.
_LINE_MAX = 64 << 20


def folders_in(path, codex=False):
    """Every folder a record was ever written in: a chat can move to another.
    Empty when it names none yet. A folder named inside what was said or done
    there is no such name: only a record's own `cwd` is."""
    mark = signature(path)
    if not mark:
        raise ValueError
    key = (str(path), *mark[:2])
    at, found, then = _named.get(key, (0, frozenset(), None))
    if at > mark[2] or at == mark[2] and then != mark[3]:
        at, found = 0, frozenset()              # written anew: it only ever grows
    seen = {f.encode() for f in found}
    with path.open("rb") as f:
        f.seek(at)
        rest = b""
        while chunk := f.read(1 << 20):
            rest += chunk
            whole = rest.rfind(b"\n") + 1
            if len(rest) - whole > _LINE_MAX:
                raise ValueError
            for line in rest[:whole].splitlines():
                if all(m in seen for m in _CWD.findall(line)):
                    continue                    # almost every line: none, or one that is known
                got = json.loads(line)
                if codex:
                    got = got.get("payload") if got.get("type") in ("session_meta", "turn_context") else None
                cwd = got.get("cwd") if isinstance(got, dict) else None
                if cwd:
                    found = found | {cwd}
                    seen.add(str(cwd).encode())
            at, rest = at + whole, rest[whole:]
            while len(_named) > 4096:
                _named.pop(next(iter(_named)), None)
            _named[key] = at, found, mark[3]
    return found


#: Where each chat was seen to be, while the daemon runs: a process that ended, or a
#: record since deleted, says no more where that was.
_been: dict = {}


def folders(t, rows=None):
    """Every folder a chat is known to be, or to have been, in: what its records
    say, all of them, and what the programs say of it now. None known, or a
    record that names none: a Pause, and nobody may watch it. `rows`: gives
    the registry, read once for a whole request."""
    codex = t["program"] == "codex"
    if codex:
        with closing(connect()) as conn:
            (record, *found), = conn.execute("SELECT rollout_path, cwd FROM threads WHERE id=?", (t["id"],))
        records = [Path(record)]
    else:
        found, ids = [], [t["cli"]]
        if "desktop" in t:
            d = desktop(Path(t["desktop"]))
            ids = [d["cliSessionId"], *(d.get("priorCliSessionIds") or [])]
            found += [d.get("cwd"), d.get("originCwd")]
        if not all(isinstance(i, str) and ID.fullmatch(i) for i in ids):
            raise ValueError
        records = [p for i in ids for p in (claude_home() / "projects").glob(f"*/{i}.jsonl")]
        for r in rows() if rows else registries():
            if r["sessionId"] in ids:
                found.append(r.get("cwd"))
                proc = process(r["pid"])
                if proc and proc[0] == str(r.get("procStart")):
                    # Where it is even when the folder itself was moved.
                    found.append(os.readlink(f"/proc/{int(r['pid'])}/cwd"))
    for record in records:
        named = folders_in(record, codex)
        if not named:
            raise Pause(NOWHERE)
        found += named
    found = {f for f in found if f}
    if not found or not all(isinstance(f, str) and f.startswith("/") for f in found):
        raise Pause(NOWHERE)
    while len(_been) > 4096:
        _been.pop(next(iter(_been)), None)
    key = t["program"], t["id"]
    _been[key] = _been.get(key, frozenset()) | found
    return _been[key]


def sessions():
    by_cli = {}
    for path in desktops().glob("*/*/local_*.json"):
        try:
            d = desktop(path)
            cli = d["cliSessionId"]
            by_cli[cli] = dict(program="claude", id=path.stem, title=plain_label(d.get("title") or cli),
                               cli=cli, aliases=[cli, *d.get("priorCliSessionIds", [])],
                               desktop=str(path))
        except (OSError, ValueError, TypeError, KeyError):
            continue
    for r in registries():
        sid = r["sessionId"]
        host = r.get("hostSessionId") or ""
        if host.startswith("local_") and sid not in by_cli:
            continue
        t = by_cli.setdefault(sid, dict(program="claude", id=sid, cli=sid))
        t.update(pid=int(r["pid"]), start=str(r.get("procStart")), boot=boot(), last=r.get("status"))
        if "desktop" not in t:
            t["title"] = plain_label(r.get("name") or "") or sid
    for sid, t in by_cli.items():
        try:
            path = transcript(sid)
            title, result, mark, _ = summary(path)
            if title and "desktop" not in t:
                t["title"] = title
            t["record"] = str(path)
            if t.get("last", "idle") == "idle" and result:
                t["already"] = mark
            yield t
        except (ValueError, OSError, KeyError, TypeError):
            continue
    try:
        for sid, path, title, alias in threads():
            yield dict(program="codex", id=sid, title=title, aliases=[alias], record=str(path))
    except (sqlite3.Error, OSError):
        return


def prepare(t):
    if t["program"] == "codex":
        _, result, mark, _ = summary(Path(t["record"]), True)
        if result and result != "busy":
            t["already"] = mark


def held(sid):
    try:
        s = (codex_home() / "thread-writer-locks" / (sid + ".lock")).stat()
    except FileNotFoundError:
        return False
    for line in read("/proc/locks", 4194304).splitlines():
        fields = line.split()
        if fields[1] == b"->":
            continue
        # btrfs reports the superblock here and the subvolume in stat.
        # An inode collision only delays reporting a lost writer.
        if int(fields[5].rsplit(b":", 1)[-1]) == s.st_ino:
            return True
    return False


def ending(result, old):
    if result == DONE:
        return "finished", OLD if old else DONE
    key = "error" if result in (ERROR, LIMIT) else "stopped"
    if old:
        return key, "had already stopped" + (result[7:] if result.startswith("stopped") else "")
    return key, result


def codex(world, item, m):
    t = item["target"]
    (_, path, _, _), = threads(t["id"])
    if str(path) != t["record"]:
        raise Pause("the thread record changed")
    _, result, mark, _ = summary(path, True)
    if not result:
        raise ValueError
    if result != "busy":
        return ending(result, mark == t.get("already"))
    # "Lost" only for a writer this watch has seen: a Codex that keeps no
    # lock of this name must not read as dead.
    m["over"] = False
    if held(t["id"]):
        m["alive"] = True
        m.pop("free", None)
    elif m.get("alive") and m.get("free") == mark:
        m["over"] = True
        return "stopped", LOST
    else:
        m["free"] = mark
    return stuck(world, item, m, mark, "has written nothing")


def claude_record(t, m):
    cli, r = own_record(t, m)
    if r is None:
        # Closed and resumed: the same session under another process.
        for other in registries():
            host = other.get("hostSessionId") or ""
            if other["sessionId"] != cli or ("desktop" in t and host != t["id"]):
                continue
            proc = process(other["pid"])
            if proc and proc[0] == str(other.get("procStart")):
                m.update(pid=int(other["pid"]), start=proc[0], boot=boot())
                return cli, other
    return cli, r


def own_record(t, m):
    cli = t["cli"]
    if "desktop" in t:
        cli = desktop(Path(t["desktop"]))["cliSessionId"]
        if cli != m.get("cli"):
            for key in ("pid", "start", "boot", "hold", "began", "last", "signature", "changed"):
                m.pop(key, None)
            m["cli"] = cli
        matches = [r for r in registries() if r["sessionId"] == cli
                   and r.get("hostSessionId") == t["id"]]
        if matches:
            r = matches[0]
            m.update(pid=int(r["pid"]), start=str(r["procStart"]), boot=boot())
        elif cli != t["cli"] and not m.get("pid"):
            return cli, None
    pid = m.get("pid", t.get("pid"))
    if not pid:
        return cli, None
    proc = process(pid)
    gone = (not proc or proc[0] != m.get("start", t.get("start"))
            or boot() != m.get("boot", t.get("boot")))
    try:
        r = json.loads(read(claude_home() / "sessions" / f"{pid}.json"))
    except FileNotFoundError:
        if gone:
            return cli, None
        raise
    if int(r["pid"]) != pid or not ID.fullmatch(r["sessionId"]):
        raise Pause("the session identity changed")
    if not str(r["procStart"]).isdecimal():
        raise ValueError
    if r["sessionId"] != cli or gone or str(r["procStart"]) != proc[0]:
        return cli, None
    return cli, r


def session(world, item, m):
    t = item["target"]
    if t["program"] == "codex":
        return codex(world, item, m)
    cli, r = claude_record(t, m)
    path = Path(t["record"]) if cli == t["cli"] else transcript(cli)
    _, result, mark, after = summary(path)
    status = r["status"] if r else "gone"
    # A terminal session with no process is closed for good; a Desktop one
    # without is only idle.
    m["over"] = status == "gone" and "desktop" not in t
    if status not in ("idle", "gone") or not result:
        m.pop("hold", None)
    if r:
        m["last"] = status
    if status != "busy":
        m.pop("changed", None)
    if status == "shell":
        return None
    if status == "waiting":
        m["asked"] = r.get("statusUpdatedAt")
        return "answer", ("needs your permission" if r.get("waitingFor") == "permission prompt"
                          else "is asking you something")
    if status == "busy":
        helpers = path.with_suffix("") / "subagents"
        stamps = [signature(p) for p in sorted(helpers.glob("*.jsonl"))]
        return stuck(world, item, m, [mark, hash_stamps(stamps)], "has written nothing")
    if status not in ("idle", "gone") or not result:
        raise ValueError
    # The registry and transcript can cross in either order at a turn boundary.
    hold = [mark, status, r.get("statusUpdatedAt") if r else None]
    now = world.mono()
    if m.get("hold") != hold or m.get("began", 0) > now:
        m.update(hold=hold, began=now)
    if now - m["began"] < 10:
        return None
    worked = m.get("last", t.get("last")) in ("busy", "waiting", "shell")
    if status == "gone" and result == DONE and after:
        # A turn may have begun since that end: it is not known to be the end.
        return ("stopped", LOST) if worked else ending(UNKNOWN, mark == t.get("already"))
    if status == "gone" and result not in (DONE, LIMIT, ERROR):
        return "stopped", LOST if worked else "was closed"
    return ending(result, mark == t.get("already"))


def hash_stamps(stamps):
    import hashlib
    return hashlib.sha256(str(stamps).encode()).hexdigest()


def verify(t, m):
    """An event may have waited for hours. Check its owner before delivery."""
    if t["program"] == "codex":
        (_, path, _, _), = threads(t["id"])
        if str(path) != t["record"]:
            raise Pause("the thread record changed")
    elif "desktop" in t:
        if desktop(Path(t["desktop"]))["sessionId"] != t["id"]:
            raise Pause("the desktop session changed")
    else:
        if signature(t["record"]) is None:
            raise Pause("the session record changed")
        claude_record(t, m)
