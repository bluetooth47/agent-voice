"""Read the programs' own records. Cache conclusions, never conversation text."""
import hashlib
import json
import os
import re
import sqlite3
import stat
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


# --- where a chat has been -----------------------------------------------------------------
#
# One rule: a chat may be watched only when everything that says where it has been was
# read whole. What isn't opened, isn't finished, is half written, names no folder or
# fits two chats raises here, and the chat is then not there for the agent. What was
# found before that stays in `seen`: a shut folder counts however the rest ends.

class Unknown(Exception):
    """Not everything that says where a chat has been could be read whole."""


class Seen:
    """The ids a chat goes by, the folders it was in, and whether that is all."""

    def __init__(self, target):
        self.ids, self.folders, self.sure = {target["id"]}, set(), True

    def add(self, folder):
        if isinstance(folder, str) and folder.startswith("/") and "\0" not in folder:
            self.folders.add(folder)
        else:
            self.sure = False

    def tried(self, read, *args):
        """What `read` gives, or None and not sure any more. The rest is looked at
        all the same: a shut folder found there counts."""
        try:
            return read(*args)
        except Exception:
            self.sure = False


def there(folder):
    """What a folder holds, [] when it isn't there. Not Path.glob, which passes
    over what it may not open."""
    try:
        with os.scandir(folder) as entries:
            return list(entries)
    except FileNotFoundError:
        return []


def whole(path, limit):
    """A small file, all of it: a plain file that didn't change meanwhile."""
    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
    with open(fd, "rb") as f:
        s = os.fstat(fd)
        if not stat.S_ISREG(s.st_mode) or s.st_size > limit:
            raise Unknown
        data = f.read(limit + 1)
        if len(data) != s.st_size or stamp(os.fstat(fd)) != stamp(s):
            raise Unknown
    return data


def stamp(s):
    return s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns


def once(pairs):
    out = dict(pairs)
    if len(out) != len(pairs):
        raise Unknown                   # said twice: which one counts is anyone's guess
    return out


#: Records read to their end: {path: (stamp, digest of all of it, its folders)}.
_whole: dict = {}


def places_in(path, seen, codex=False):
    """Put every folder a record names into `seen`, read to its very end, and say
    whether it named any. What was read before is not read as text again, only
    checked to be the same bytes."""
    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
    with open(fd, "rb") as f:
        s = os.fstat(fd)
        if not stat.S_ISREG(s.st_mode):
            raise Unknown
        now, old = stamp(s), _whole.get(str(path))
        if old and old[0] == now:
            seen.folders |= old[2]
            return bool(old[2])
        size, at, found, digest = s.st_size, 0, set(), hashlib.sha256()
        if old and old[0][:2] == now[:2] and old[0][2] <= size:
            while at < old[0][2] and (part := f.read(min(1 << 20, old[0][2] - at))):
                digest.update(part)
                at += len(part)
            if digest.digest() == old[1]:
                found = set(old[2])
            else:
                at, digest = 0, hashlib.sha256()        # written anew
                f.seek(0)
        rest = b""
        while at < size and (part := f.read(min(1 << 20, size - at))):
            digest.update(part)
            at += len(part)
            *lines, rest = (rest + part).split(b"\n")
            for line in filter(None, lines):
                folder = place_of(line, codex)
                if folder is not None and folder not in found:
                    found.add(folder)
                    seen.add(folder)
            if len(rest) > 64 << 20:
                raise Unknown
        if rest or at != size:
            raise Unknown               # a last line that isn't finished
    while len(_whole) >= 4096:
        _whole.pop(next(iter(_whole)), None)
    _whole[str(path)] = now, digest.digest(), frozenset(found)
    seen.folders |= found
    return bool(found)


def place_of(line, codex):
    """The folder one line says it was written in, None when it is of a kind that
    doesn't say. A folder named inside what was said or done there is no such name."""
    r = json.loads(line, object_pairs_hook=once if line.count(b"cwd") > 1 or b"\\u" in line else None)
    if not isinstance(r, dict) or not isinstance(r.get("type"), str):
        raise Unknown
    says = r["type"] in ("user", "assistant")
    if codex:
        says = r["type"] in ("session_meta", "turn_context")
        r = r.get("payload") if says else {}
        if not isinstance(r, dict):
            raise Unknown
    if "cwd" not in r and not says:
        return None
    if not isinstance(r.get("cwd"), str) or not r["cwd"].startswith("/"):
        raise Unknown
    return r["cwd"]


class Evidence:
    """What the programs say of all their chats, read once for a request and
    whole: one file of it that can't be read may be about any chat."""

    def __init__(self):
        self.got = {}

    def once(self, what, read):
        if what not in self.got:
            self.got[what] = read()
        return self.got[what]

    def registry(self):
        def read():
            rows = []
            for e in there(claude_home() / "sessions"):
                if not e.name.endswith(".json"):
                    continue
                r = json.loads(whole(e.path, 1 << 20), object_pairs_hook=once)
                host = r.get("hostSessionId") or ""
                if e.name != f"{int(r['pid'])}.json" or not ID.fullmatch(r["sessionId"]) \
                        or not isinstance(host, str) or not str(r["procStart"]).isdecimal():
                    raise Unknown
                rows.append((int(r["pid"]), str(r["procStart"]), r["sessionId"], host, r.get("cwd")))
            return rows
        return self.once("registry", read)

    def desktop(self):
        def read():
            out = []
            for a in there(desktops()):
                for b in there(a.path) if a.is_dir() else ():
                    for e in there(b.path) if b.is_dir() else ():
                        if not (e.name.startswith("local_") and e.name.endswith(".json")):
                            continue
                        d = json.loads(whole(e.path, 16 << 20), object_pairs_hook=once)
                        cli, prior = d.get("cliSessionId"), d.get("priorCliSessionIds")
                        ids = [*([] if cli is None else [cli]), *([] if prior is None else prior)]
                        if d["sessionId"] != e.name[:-5] or not isinstance(prior, (list, type(None))) or not all(
                                isinstance(i, str) and ID.fullmatch(i) for i in ids):
                            raise Unknown
                        out.append((d["sessionId"], frozenset(ids), d.get("cwd"), d.get("originCwd")))
            return out
        return self.once("desktop", read)

    def projects(self):
        return self.once("projects", lambda: [e.path for e in there(claude_home() / "projects") if e.is_dir()])


def where(t, seen, evidence=None):
    """Put every folder a chat is or ever was in into `seen`, and return only when
    everything that says so was read whole."""
    evidence = evidence or Evidence()
    seen.tried(codex_where if t["program"] == "codex" else claude_where, t, seen, evidence)
    if not seen.sure or not seen.folders:
        raise Unknown


def claude_where(t, seen, evidence):
    rows, known = seen.tried(evidence.registry) or [], seen.tried(evidence.desktop) or []
    chats, desks = {t["cli"]}, {t["id"]: None} if "desktop" in t else {}
    while True:                         # one id leads to the next
        before = len(chats) + len(desks)
        for d in known:
            if d[0] in desks or d[1] & chats:
                desks[d[0]] = d
                chats |= d[1]
        for _, _, sid, host, _ in rows:
            if sid in chats or host in desks:
                chats.add(sid)
                if host.startswith("local_"):
                    desks.setdefault(host, None)
        if len(chats) + len(desks) == before:
            break
    seen.ids |= chats | set(desks)
    for d in desks.values():
        if d is None or not (d[2] or d[3]):
            seen.sure = False           # Desktop has it, and its own record isn't there or says no folder
            continue
        for folder in d[2:]:
            if folder is not None:
                seen.add(folder)
    running = 0
    for pid, start, sid, _, cwd in rows:
        if sid not in chats:
            continue
        seen.add(cwd)
        proc = seen.tried(process, pid)
        if proc and proc[0] == start:
            running += 1
            # Where it is, even when the folder itself was moved or is gone.
            link = seen.tried(os.readlink, f"/proc/{pid}/cwd")
            seen.add(link)
            seen.add(link and link.removesuffix(" (deleted)"))
    for sid in sorted(chats):
        files = [f"{folder}/{sid}" for folder in seen.tried(evidence.projects) or []
                 if seen.tried(is_there, f"{folder}/{sid}.jsonl")]
        for file in files:
            if not seen.tried(places_in, file + ".jsonl", seen):
                seen.sure = False
            seen.tried(helpers, file, seen)
        if len(files) != 1:
            seen.sure = False
    # Two of what should be one: which is meant isn't known.
    if len(desks) > 1 or running > 1:
        seen.sure = False


def is_there(path):
    try:
        os.stat(path)
        return True
    except (FileNotFoundError, NotADirectoryError):
        return False


def helpers(folder, seen):
    """What the helpers it started say, theirs included."""
    for e in there(folder):
        if e.is_dir():
            seen.tried(helpers, e.path, seen)
        elif e.name.endswith(".jsonl"):
            seen.tried(places_in, e.path, seen)


def codex_where(t, seen, evidence):
    with closing(connect()) as conn:
        has = conn.execute("SELECT 1 FROM sqlite_master WHERE name='thread_spawn_edges'").fetchone()
        todo, done = [t["id"]], set()
        while todo:                     # a helper is a thread of its own
            sid = todo.pop()
            if sid in done:
                continue
            done.add(sid)
            seen.ids.add(sid)
            for record, cwd in conn.execute("SELECT rollout_path, cwd FROM threads WHERE id=?", (sid,)):
                seen.add(cwd)
                if not seen.tried(places_in, record, seen, True):
                    seen.sure = False
                break
            else:
                seen.sure = False
            if has:
                todo += [c for c, in conn.execute(
                    "SELECT child_thread_id FROM thread_spawn_edges WHERE parent_thread_id=?", (sid,))]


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
