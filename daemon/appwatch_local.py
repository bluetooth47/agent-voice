"""Things a watch can learn from this machine without touching its target."""
import fcntl
import os
import re
import select
import stat
import struct
import threading
from pathlib import Path

import appsettings
import callerword
import paths


class Pause(Exception):
    """Something must be put right before this watch may look again."""


def read(path, limit=65536):
    with open(path, "rb") as f:
        data = f.read(limit + 1)
    if len(data) > limit:
        raise ValueError
    return data


def command(world, argv, data=None):
    result = world.run(argv, input=data, capture_output=True, timeout=8)
    if result.returncode or len(result.stdout) > 32 << 20:
        raise ValueError
    return result.stdout


def boot():
    return read("/proc/sys/kernel/random/boot_id").decode().strip()


def process(pid):
    try:
        raw = read(f"/proc/{int(pid)}/stat").decode(errors="replace")
    except (FileNotFoundError, ProcessLookupError):
        return None
    name, fields = raw.rsplit(")", 1)
    fields = fields.split()
    if fields[0] in ("X", "Z"):
        return None
    return fields[19], name.partition("(")[2], int(fields[11]) + int(fields[12])


def stat_of(pid):
    """(state, start time) even of a zombie, None when there is no process."""
    try:
        raw = read(f"/proc/{int(pid)}/stat").decode(errors="replace")
    except (FileNotFoundError, ProcessLookupError):
        return None
    fields = raw.rsplit(")", 1)[1].split()
    return fields[0], fields[19]


def has_ended(fd):
    """Readable once the whole process has exited, not only its first thread."""
    poll = select.poll()
    poll.register(fd, select.POLLIN)
    return bool(poll.poll(0))


def tree_cpu(pid, cycle):
    """The processor time of a process and everything under it: a script that
    waits for its compiler is not stuck. One walk of /proc a cycle."""
    if "tree" not in cycle:
        kids, used = {}, {}
        for p in Path("/proc").iterdir():
            if not p.name.isdecimal():
                continue
            try:
                raw = read(p / "stat").decode(errors="replace")
            except (OSError, ValueError):
                continue
            f = raw.rsplit(")", 1)[1].split()
            kids.setdefault(int(f[1]), []).append(int(p.name))
            used[int(p.name)] = sum(int(f[i]) for i in (11, 12, 13, 14))
        cycle["tree"] = kids, used
    kids, used = cycle["tree"]
    total, todo, seen = 0, [int(pid)], set()
    while todo:
        one = todo.pop()
        if one not in seen:
            seen.add(one)
            total += used.get(one, 0)
            todo += kids.get(one, ())
    return total


_hung: dict = {}


def bounded(key, fn, seconds=5):
    """fn() on a thread of its own: a dead network mount stops one watch, not
    all of them. While a call for `key` hangs, no second one is started."""
    old = _hung.get(key)
    if old and old.is_alive():
        raise TimeoutError
    got = []

    def run():
        try:
            got.append((True, fn()))
        except BaseException as e:  # noqa: BLE001 -- raised again below
            got.append((False, e))

    t = threading.Thread(target=run, daemon=True, name="watch-file")
    t.start()
    t.join(seconds)
    if t.is_alive():
        _hung[key] = t
        raise TimeoutError
    _hung.pop(key, None)
    ok, value = got[0]
    if ok:
        return value
    raise value


def exit_info(fd):
    info = bytearray(64)
    struct.pack_into("=Q", info, 0, 8)
    fcntl.ioctl(fd, 0xC040FF0B, info)
    return info


def exit_status(fd):
    try:
        info = exit_info(fd)
        if struct.unpack_from("=Q", info)[0] & 8:
            return struct.unpack_from("=i", info, 60)[0]
    except (OSError, ValueError):
        pass
    return None


def unit(world, name):
    if not re.fullmatch(r"[A-Za-z0-9_:@.-]{1,247}\.service", name):
        raise Pause("invalid service name")
    out = command(world, ["systemctl", "--user", "show",
                         "--property=LoadState,ActiveState,Result,ExecMainStatus,InvocationID",
                         "--", name])
    return dict(line.split("=", 1) for line in out.decode().splitlines())


def programs(world, which):
    if which.endswith(".service"):
        u = unit(world, which)
        if u["LoadState"] == "loaded" and u["InvocationID"] and u["ActiveState"] in (
                "activating", "active", "reloading", "deactivating"):
            yield dict(unit=which, invocation=u["InvocationID"], title=which)
        return
    here = boot()
    pids = (int(p.name) for p in Path("/proc").iterdir() if p.name.isdecimal())
    for pid in sorted(pids, reverse=True):
        try:
            proc = process(pid)
            if proc:
                yield dict(pid=pid, start=proc[0], boot=here, title=proc[1])
        except OSError:
            continue


UNCLEAR = "stopped", "ended; can't tell how"
SUCCESS = "finished", "ended without an error"


def service(world, target):
    u = unit(world, target["unit"])
    if u["LoadState"] != "loaded" or u["InvocationID"] != target["invocation"]:
        return UNCLEAR
    if u["ActiveState"] not in ("inactive", "failed"):
        return None
    if u["Result"] in ("signal", "core-dump"):
        return "error", "was killed"
    if u["ActiveState"] == "failed" or u["Result"] in (
            "exit-code", "timeout", "watchdog", "oom-kill", "resources", "protocol"):
        return "error", "failed"
    return SUCCESS if u["Result"] == "success" and u["ExecMainStatus"] == "0" else UNCLEAR


class Handles:
    def __init__(self):
        self.live = {}

    def keep(self, ids):
        for key in self.live.keys() - ids:
            os.close(self.live.pop(key))

    def __del__(self):
        self.keep(set())

    @staticmethod
    def open(target):
        try:
            fd = os.pidfd_open(target["pid"])
        except ProcessLookupError:
            return None
        try:
            p = process(target["pid"])
            if p and p[0] == target["start"] and boot() == target["boot"]:
                return fd
        except Exception:
            os.close(fd)
            raise
        os.close(fd)
        return None

    def program(self, world, item, memory, cycle):
        t, key = item["target"], item["id"]
        if boot() != t["boot"]:
            return "stopped", "stopped: the computer restarted"
        pid = t["pid"]
        if key not in self.live:
            fd = self.open(t)
            if fd is None:
                return "stopped", "ended while I wasn't watching; can't tell how"
            self.live[key] = fd
        if world.exit_status is exit_status and "noExit" not in memory:
            try:
                exit_info(self.live[key])
                memory["noExit"] = False
            except OSError:
                memory["noExit"] = True
        if not has_ended(self.live[key]):
            return stuck(world, item, memory, tree_cpu(pid, cycle), "has used no processor")
        code = world.exit_status(self.live[key])
        if code is None and stat_of(pid) == ("Z", t["start"]):
            # How it ended can be read once its parent has collected it.
            memory["zombie"] = memory.get("zombie", 0) + 1
            if memory["zombie"] <= 3:
                return None
        if code is None:
            memory["noExit"] = True
            return UNCLEAR
        if os.WIFSIGNALED(code):
            return "error", "was killed"
        if os.WIFEXITED(code):
            return SUCCESS if code == 0 else ("error", "failed")
        return UNCLEAR


def elapsed(world, memory, signature):
    now = world.mono()
    if memory.get("signature") != signature or not 0 <= memory.get("changed", -1) <= now:
        memory.update(signature=signature, changed=now)
        memory.pop("episode", None)
    return now - memory["changed"]


def stuck(world, item, memory, signature, words):
    minutes = int(elapsed(world, memory, signature) // 60)
    if minutes >= item["values"]["stuckAfter"]:
        return "stuck", f"{words} for {minutes} min"


def spellings(path):
    # realpath alone misses a forbidden directory on the way to an allowed one.
    yield path
    pending = list(reversed(Path(path).parts[1:]))
    here = Path("/")
    hops = 0
    while pending:
        part = pending.pop()
        if part == "/":
            here = Path("/")
        elif part == "..":
            here = here.parent
        else:
            here /= part
            try:
                mode = here.lstat().st_mode
            except FileNotFoundError:
                continue
            if stat.S_ISLNK(mode):
                hops += 1
                if hops > 40:
                    raise Pause("too many links")
                dest = here.readlink()
                here = here.parent
                pending.extend(reversed(dest.parts))
                yield str(here.joinpath(*reversed(pending)))
    yield str(here)


def caller_word(cfg, by):
    """Who a watch works for, as sets_for reads it: an application agent that
    asked brings its own rules, which only a chain word says."""
    if by == "you":
        return callerword.PERSON
    if by == "main":
        return by                       # the main agent: no rules of its own
    asker = cfg.agent_by_id(by)
    if not isinstance(asker, dict):
        raise Pause("whoever asked for it can't be checked now")
    return f"{by}+{callerword.PERSON}" if asker.get("kind") == "app" else by


def path_allowed(cfg, spec, path, by, *, optional=False):
    import apprules
    import exclusions
    import permission_hook

    # Its own rules, an asking agent's and the shared "never touch" list.
    sets, why = apprules.sets_for(cfg, spec, caller_word(cfg, by))
    if why:
        raise Pause(why)
    ignore = (spec["ignoreFile"] or None) if spec["excludedPaths"] else None
    if ignore and spec.get("ignoreSha"):
        ignore = exclusions.Approved(ignore, spec["ignoreSha"])
    denied = [Path(f) for p in (paths.DATA_DIR, paths.CONFIG_DIR) for f in appsettings.forms(str(p))]
    permission_hook._start_clock()
    for p in dict.fromkeys(spellings(path)):
        inp = {"file_path": p}
        store, _ = permission_hook.private_store_check("Read", inp)
        if optional and store == "?":
            raise Pause("can't check the file rules")
        if store or any(
                Path(f).is_relative_to(base) for f in appsettings.forms(p) for base in denied):
            if optional:
                return False
            raise Pause("this file is private")
        if spec["excludedPaths"]:
            verdict = exclusions.judge_path(p, ignore)
            if not verdict.allowed:
                if optional and verdict.path:
                    return False
                raise Pause("this file is excluded")
    if any(map(apprules.restricts, sets)):
        ctx = apprules.Ctx(spec, os.getcwd(), "Read", {"file_path": path})
        why = apprules.judge(sets, "watch", [path], ctx)
        if why:
            if optional and why in (apprules.LISTED, apprules.OUTSIDE, apprules.NOT_TEXT):
                return False
            raise Pause(f"the file rules do not allow this watch: {why}")
    return True


def signature(path):
    try:
        s = os.stat(path)
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(s.st_mode):
        raise Pause("this isn't a regular file")
    return [s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns]


def download_paths(path):
    return (path, path + ".part", path + ".crdownload", path + ".partial")


def file_info(paths):
    return [signature(p) if p is not None else None for p in paths]


def open_files():
    # Share one walk. Only read fdinfo for files that might have settled.
    found = {}
    for proc in Path("/proc").iterdir():
        if not proc.name.isdecimal():
            continue
        try:
            if proc.stat().st_uid != os.getuid():
                continue
            with os.scandir(proc / "fd") as entries:
                for fd in entries:
                    try:
                        # The link's text and fdinfo only: a stat would reach
                        # into every open file's file system, a hung one
                        # included. Sockets, pipes and devices are no file.
                        link = os.readlink(fd.path)
                        if not link.startswith("/") or link.startswith(("/proc/", "/dev/")) \
                                and not link.startswith("/dev/shm/"):
                            continue
                        info = dict(line.split(b":", 1) for line in
                                    read(proc / "fdinfo" / fd.name, 65536).splitlines()
                                    if line.startswith((b"flags:", b"ino:")))
                    except (FileNotFoundError, PermissionError, ProcessLookupError, ValueError):
                        continue
                    if int(info[b"flags"], 8) & 3:
                        found.setdefault(int(info[b"ino"]), []).append(fd.path)
        except (FileNotFoundError, PermissionError, ProcessLookupError):
            continue
    return found


def writing(files, main):
    """Whether one of the writers holds this very file, under whatever path: a
    container's is another. Only those with its inode number are stat'ed."""
    for fd in files.get(main[1], ()):
        try:
            s = os.stat(fd)
        except (FileNotFoundError, PermissionError, ProcessLookupError):
            continue
        if [s.st_dev, s.st_ino] == main[:2]:
            return True
    return False


def file(world, item, memory, cycle, paths):
    t = item["target"]
    current = file_info(paths)
    main, *parts = current
    before = memory.get("file", t.get("initial", [None]))
    memory["file"] = current
    if current != before:
        memory["moved"] = True
    if not any(current):
        memory.pop("changed", None)
        if memory.get("missing"):
            return "stopped", "is gone"
        memory["missing"] = any(before)
        return None
    memory["missing"] = False
    if main and main[2] and not any(parts):
        if before[0] != main and any(part and part[:2] == main[:2] for part in before[1:]):
            return "finished", "arrived"
        if elapsed(world, memory, current) >= 60:
            if "open" not in cycle:
                cycle["open"] = open_files()
            if not writing(cycle["open"], main) and file_info(paths) == current:
                return "finished", ("stopped changing" if memory.get("moved")
                                    else "was already there and is not changing")
    return stuck(world, item, memory, current, "has not changed")
