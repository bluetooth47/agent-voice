"""Hold and show: what the person did not confirm on Agent Voice's own pages
waits (the app agents v2 contract, section 5).

The settings file, the saved choices and the key they are sealed with belong
to the account a Trusted agent runs as, so what they say proves nothing about
who wrote it. Agent Voice keeps its own record of what the person last
confirmed, and compares what is saved with it at every reading. New or looser
is held; tighter counts at once, and the record follows it down (`lower`).

    held_settings.py    voice agents, links, tool switches: `counting`
    here                application agents (`judge`), the shared "never touch"
                        list (`shared`), the record, the page's requests, the
                        notice

What this does not do is in LIMIT, and the page says it. The record carries no
seal: one made with a key of the same account would look like a lock and be
none.

Every way of not knowing is "held": no record, one that cannot be read, a
shape that is not ours, a grant it does not name, an error in here.
"""
from __future__ import annotations

import fcntl
import hashlib
import json
import os
import re
import secrets
import stat
import threading
import time
from contextlib import contextmanager
from pathlib import Path

import appagents
import held_settings
import paths
from held_settings import LEVELS

BYTES_MAX = 8 * 1024 * 1024
#: How long a write the page said it is about to make may take to arrive.
ARRIVE_S = 30.0
LOCK_WAIT_S = 1.0
#: What of an approval entry is a preference: no power comes with it.
FREE = ("listen", "model", "effort")
#: Compared by themselves, not as part of "the same approval".
APART = ("level", "askAnyway")
#: What Agent Voice itself does or allows for an application agent, by its
#: `does`: more when on (or, for a place, when it is not Communal alone).
GATES = ("asks.allow", "changes.allow", "files.open", "notes.place")
#: The ones that give it nothing. A test holds the two to be all there are.
NO_POWER = ("index.rebuild", "notify.test", "watch.list", "files.screen")
NEVER = "never"

LIMIT = ("This catches accidents, careless changes and agents that have no shell: a change made "
         "behind your back does not take effect unseen. It does not stop a determined Trusted "
         "agent, which can forge Agent Voice's own record of what you confirmed, or click the "
         "confirm button itself.")
#: An approval entry that is of other files than the ones there now: nothing
#: the list could show would be what a yes to it records.
OTHER_FILES = ("It is saved as approved for other files than the ones there now. Approve it again "
               "on its card, or put it back.")
NO_RECORD = ("the record of what you confirmed was not where Agent Voice keeps it, so nothing "
             "could be taken off it. A new one was begun. If the old one is put back, this "
             "approval would count again")
NOTICE = "Agent Voice is holding a change. Open Application Agents."
WAITING = "Waiting for you to confirm a change made outside this page"

_FP = re.compile(r"[0-9a-f]{32}")
_ID = re.compile(r"[a-z0-9][a-z0-9-]{0,47}")


class Judged:
    """`ok`: the approval counts, at `level` and with `ask_anyway`. `changes`
    is what is held, also when `ok`: a raised level alone leaves the agent
    running at the recorded one. `digest` names exactly this, for a yes."""
    __slots__ = ("ok", "why", "level", "ask_anyway", "changes", "digest", "fits")

    def __init__(self, ok=False, why="", level="ask", ask_anyway=False, changes=(), digest=""):
        self.ok, self.why, self.level = ok, why, level
        self.ask_anyway, self.changes, self.digest = ask_anyway, list(changes), digest
        #: Whether the entry is of the files there are now (`_held_now` says):
        #: one that is not is listed and can't be confirmed.
        self.fits = True


class Unreadable(Exception):
    pass


# --- the record ------------------------------------------------------------------------

def folder() -> Path:
    return paths.DATA_DIR / "confirmed"


def _canon(value) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def _good_grant(g) -> bool:
    return (isinstance(g, dict) and set(g) == {"entry", "powers"} and isinstance(g["entry"], dict)
            and isinstance(g["powers"], dict) and g["entry"].get("level") in LEVELS)


def _good(record) -> bool:
    """Every key we know, in its shape. One we don't is a later Agent Voice's:
    kept as it is, and it grants nothing here."""
    return (isinstance(record, dict) and {"version", "agents", "never", "grants"} <= set(record)
            and type(record["version"]) is int and record["version"] == 1
            and isinstance(record["agents"], dict)
            and all(_ID.fullmatch(k) and _good_grant(g) for k, g in record["agents"].items())
            and isinstance(record["never"], list)
            and all(isinstance(p, str) for p in record["never"])
            and isinstance(record["grants"], dict)
            and all(":" in k for k in record["grants"]))


def load() -> dict | None:
    """The record, None when there is none yet. Raises Unreadable for one that
    is not plainly ours, which is never "nothing recorded"."""
    try:
        fd = os.open(str(folder()), appagents._O_DIR)
    except FileNotFoundError:
        return None
    except OSError as e:
        raise Unreadable("its folder can't be opened") from e
    try:
        st = os.fstat(fd)
        # Exactly 0700. More and others could have written in it; less and Agent
        # Voice could not take anything off it, so a revoked approval would
        # stand in it for whoever puts its entry back.
        if st.st_uid != os.getuid() or stat.S_IMODE(st.st_mode) != 0o700:
            raise Unreadable("its folder is not private, or can't be written")
        try:
            st = os.stat("record.json", dir_fd=fd, follow_symlinks=False)
        except FileNotFoundError:
            return None
        if not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid() or st.st_nlink != 1 \
                or stat.S_IMODE(st.st_mode) != 0o600:
            raise Unreadable("it is not a private file")
        got = appagents._json(appagents._read("record.json", fd, BYTES_MAX, "record.json")
                              .decode("utf-8"))
    except Unreadable:
        raise
    except Exception as e:  # noqa: BLE001 -- whatever stopped it, it was not read
        raise Unreadable("it is damaged, or not one Agent Voice wrote") from e
    finally:
        os.close(fd)
    if not _good(got):
        raise Unreadable("it is not one Agent Voice wrote")
    return got


def stamp() -> tuple:
    """Changes whenever the record does, for whoever keeps a reading."""
    try:
        d, st = os.lstat(folder()), os.lstat(folder() / "record.json")
        # All that `load` looks at: a record that can't be used any more is a
        # change too, for who keeps what it said.
        return (d.st_mode, d.st_uid, st.st_mtime_ns, st.st_ino, st.st_size, st.st_mode,
                st.st_nlink, st.st_uid)
    except OSError:
        return ()


def _made() -> int:
    """The record's folder, made when it is not there, opened."""
    paths.private_dir(paths.DATA_DIR)
    try:
        os.mkdir(folder(), 0o700)
    except FileExistsError:
        pass
    fd = os.open(str(folder()), appagents._O_DIR)
    try:
        st = os.fstat(fd)
        if st.st_uid != os.getuid():
            raise OSError("the record's folder is not this account's")
        if stat.S_IMODE(st.st_mode) != 0o700:
            # Others could write in it, or nothing could be taken off it: what
            # is in it is not to be used, and must not become so by the folder
            # being put right. Made writable first, or it could not be moved.
            os.fchmod(fd, 0o700 | stat.S_IMODE(st.st_mode))
            _set_aside()
            os.fchmod(fd, 0o700)
        return fd
    except BaseException:
        os.close(fd)
        raise


def _save(record: dict) -> None:
    data = _canon(record).encode("utf-8")
    if len(data) > BYTES_MAX or not _good(json.loads(data)):
        raise OSError("that is no record")
    fd = _made()
    tmp = f".record.{secrets.token_hex(6)}"
    try:
        out = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC,
                      0o600, dir_fd=fd)
        try:
            with os.fdopen(out, "wb") as f:
                os.fchmod(f.fileno(), 0o600)
                f.write(data)
                f.flush()
                os.fsync(f.fileno())
            if _begun and stamp() != _begun[0]:
                raise OSError("the record changed meanwhile")
            os.rename(tmp, "record.json", src_dir_fd=fd, dst_dir_fd=fd)
            if _begun:
                _begun[0] = stamp()
        except BaseException:
            try:
                os.unlink(tmp, dir_fd=fd)
            except OSError:
                pass
            raise
        os.fsync(fd)
    finally:
        os.close(fd)


_mine = threading.Lock()
#: The record's stamp when the change under way began to read it. Where the
#: file lock was passed by, another process can have written meanwhile, and a
#: write over that would undo it (a revoke, say): then nothing is written.
_begun: list = []


@contextmanager
def _locked():
    """The record's own lock. Taken after appsettings', never before it.

    Kept by nobody for more than a moment, so one still kept after LOCK_WAIT_S
    is somebody keeping the person from taking something back, and is passed
    by. Within the daemon, where nearly every write is made, `_mine` still
    holds; a file is only ever replaced whole."""
    with _mine:
        with _file_locked():
            _begun[:] = [stamp()]
            try:
                yield
            finally:
                _begun.clear()


@contextmanager
def _file_locked():
    top = _made()
    try:
        fd = os.open(".lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC
                     | os.O_NONBLOCK, 0o600, dir_fd=top)
    except OSError:
        fd = -1
    finally:
        os.close(top)
    if fd < 0 or not stat.S_ISREG(os.fstat(fd).st_mode):
        # Something else stands where the lock was: as one kept too long.
        if fd >= 0:
            os.close(fd)
        yield
        return
    try:
        until = time.monotonic() + LOCK_WAIT_S
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= until:
                    break
                time.sleep(0.02)
        yield
    finally:
        os.close(fd)


def _set_aside() -> None:
    """A record that cannot be used is kept beside the new one, never deleted."""
    where = folder() / "record.json"
    try:
        # First: in a folder made read-only it could not be moved, and in one
        # that can't be searched it would look as if there were none.
        if stat.S_ISDIR(os.lstat(folder()).st_mode):
            os.chmod(folder(), 0o700)
    except OSError:
        pass
    if _there(where):
        os.rename(where, folder() / f"record.json.bad-{int(time.time())}-{secrets.token_hex(2)}")
        if _begun:
            _begun[0] = stamp()


def _there(path) -> bool:
    """Whether something is at `path`. What can't be told is there: only a
    plain "no such file" is a no."""
    try:
        os.lstat(path)
    except FileNotFoundError:
        return False
    except OSError:
        return True
    return True


def _for_a_yes() -> dict:
    """The record a yes is added to. One that cannot be read is set aside,
    never deleted, and a new one begun: everything else in it stays held."""
    try:
        got = load()
    except Unreadable:
        _set_aside()
        got = None
    return got or {"version": 1, "agents": {}, "never": [], "grants": {}}


def _lowered_or_gone(change) -> None:
    """Take something off the record: `change(record)` returns whether there is
    anything to write. A record that can't be lowered confirms nothing any
    more: it is set aside, so what was taken back never stands in it for
    whoever puts the setting back. Raises only when that failed too."""
    last: Exception | None = None
    for _ in range(3):
        try:
            with _locked():
                try:
                    record, lost = load(), False
                except Unreadable:
                    record, lost = _for_a_yes(), True
                if record is not None and (change(record) or lost):
                    _save(record)
            return
        except Exception as e:  # noqa: BLE001 -- once more, then set aside
            last = e
            time.sleep(0.05)
    try:
        with _mine:
            _set_aside()
    except FileNotFoundError:
        return
    if _there(folder() / "record.json"):
        raise last or OSError("the record could not be set aside")


def _recorded() -> dict | None:
    """The record, or None when there is none that can be used."""
    try:
        return load()
    except Unreadable:
        return None


# --- voice agents, links and switches -----------------------------------------------------

def counting(values: dict) -> dict:
    """The settings as read, with everything not confirmed left out of them.
    Never raises. With no record nothing is confirmed."""
    try:
        record = _recorded()
        return held_settings.counting(values, record["grants"] if record else {})
    except Exception:  # noqa: BLE001 -- closed
        return held_settings.nothing(values)


def nothing(values: dict) -> dict:
    """These settings with every power taken out: for ones that can't be told."""
    return held_settings.nothing(values)


# --- application agents ---------------------------------------------------------------------

def powers_of(page, values: dict) -> dict:
    """What these saved values let an agent do: each rule's, and each switch
    that keeps it from something."""
    if page is None:
        return {}
    import appsettings
    out = {rule: values[part["key"]] for rule, part in appsettings.rule_parts(page).items()}
    out.update({part["does"]: values[key] for key, part in appsettings.settable(page).items()
                if part.get("does") in GATES})
    return out


def powers(page, choices) -> dict | None:
    """powers_of what is saved; None when the choices cannot be used, which
    stops the agent by itself."""
    if page is None:
        return {}
    return powers_of(page, choices.values) if choices.state == "ok" else None


def _spelled(path: str) -> tuple[str, str]:
    """A place as it is written and where its links lead now, both absolute."""
    home = str(Path.home())
    full = home + path[1:] if path == "~" or path.startswith("~/") else path
    return os.path.normpath(full), os.path.realpath(full)


def _under(path: str, base: str) -> bool:
    return path == base or path.startswith(base.rstrip("/") + "/")


def _kept_out(place: str, by) -> bool:
    """Whether everything a "never touch" `place` keeps out, `by` keeps out
    too, and will whichever way a link is turned later: it is there under the
    same name, or it lies, by its name and by where it leads, inside an entry
    that is no link and passes through none. An entry that is a link covers
    what it leads to only until somebody turns it."""
    n = _spelled(place)[0]
    if any(_spelled(q)[0] == n for q in by):
        return True
    r = _spelled(place)[1]
    return any(qn == qr and _under(n, qn) and _under(r, qn) for qn, qr in map(_spelled, by))


def _kept_in(place: str, within) -> bool:
    """Whether a "look only in" `place` opens nothing `within` did not, and
    will not when a link is turned: it is there under the same name, or it is
    no link, passes through none, and lies inside an entry by name."""
    n, r = _spelled(place)
    return any(pn == n or (n == r and _under(n, pn)) for pn in (_spelled(p)[0] for p in within))


def _looser(power: str, was, now) -> bool:
    """Whether `now` gives more than `was`, for the record. Unsure is yes.
    Places are compared more strictly than the rules themselves do
    (appsettings.looser, by where links lead at the moment): the record keeps
    the name, and a link can be turned after it was written down."""
    if power == "notes.place":
        return now != was and now != "communal"
    if power in GATES:
        return was is not True and now is not False
    try:
        if power == "paths.never":
            return not all(_kept_out(p, now) for p in was)
        if power == "paths.only":
            return not all(_kept_in(p, was) for p in now)
        if power == "paths.write":
            return not _kept_in(now, [was])
    except Exception:  # noqa: BLE001 -- unsure
        return True
    import appsettings
    return appsettings.looser(power, was, now)


def _rank(level) -> int:
    return LEVELS.index(level) if level in LEVELS else 0


def _base(entry: dict) -> dict:
    return {k: v for k, v in entry.items() if k not in FREE + APART}


def _row(what: str, was, now, power: str = "") -> dict:
    return {"what": what, "power": power, "was": was, "now": now}


#: The parts of an entry by the name the page has for them.
_PART = {"fingerprint": "files", "parts": "files", "program": "program", "detected": "tools"}


def _compare(entry: dict, now: dict | None, grant: dict | None) -> tuple[list, list]:
    """(what stops the agent, what only does not count)."""
    level = LEVELS[_rank(entry.get("level"))]
    if grant is None:
        return [_row("approval", None, level)], []
    was, stops, spared = grant["entry"], [], []
    a, b = _base(was), _base(entry)
    for key in sorted(set(a) | set(b)):
        if key not in a or key not in b or _canon(a[key]) != _canon(b[key]):
            said = key == "program"
            row = _row(_PART.get(key, "approval"), a.get(key) if said else None,
                       b.get(key) if said else None)
            if row not in stops:
                stops.append(row)
    if now is not None:
        had = grant["powers"]
        for p in sorted(set(had) | set(now)):
            # One there and not here is a rule that went, or one never seen.
            if p not in now or p not in had or _looser(p, had[p], now[p]):
                stops.append(_row("rule", had.get(p), now.get(p), p))
    if _rank(level) > _rank(was["level"]):
        spared.append(_row("level", was["level"], level))
    if entry.get("askAnyway") is not None \
            and _canon(entry["askAnyway"]) != _canon(was.get("askAnyway")):
        spared.append(_row("ask-anyway", False, True))
    return stops, spared


def _digest(*what) -> str:
    return hashlib.sha256(_canon(what).encode()).hexdigest()[:32]


def judge(agent_id, entry, now) -> Judged:
    """Whether the saved approval `entry` counts, with the `powers` there are
    now. Never raises: what cannot be judged is held."""
    try:
        if not isinstance(entry, dict) or entry.get("id") != agent_id:
            return Judged(why="you have not approved it")
        record = _recorded()
        grant = record["agents"].get(agent_id) if record else None
        stops, spared = _compare(entry, now, grant)
        digest = _digest("app", agent_id, {k: v for k, v in entry.items() if k not in FREE}, now,
                         grant)
        if stops:
            return Judged(False, WAITING, changes=stops + spared, digest=digest)
        level = LEVELS[min(_rank(entry.get("level")), _rank(grant["entry"]["level"]))]
        ask = entry.get("askAnyway") is not None \
            and not any(r["what"] == "ask-anyway" for r in spared)
        return Judged(True, "", level, ask, spared, digest)
    except Exception as e:  # noqa: BLE001 -- held, never open
        return Judged(why=f"whether you confirmed it could not be checked ({type(e).__name__})")


def effective(entry: dict, judged: Judged) -> dict:
    """The saved entry, as far as it counts."""
    out = {**entry, "level": judged.level}
    if not judged.ask_anyway:
        out.pop("askAnyway", None)
    return out


def recorded_entry(agent_id) -> dict | None:
    """The approval entry the person last confirmed, None when there is none."""
    try:
        record = _recorded()
        return record["agents"][agent_id]["entry"] if record else None
    except Exception:  # noqa: BLE001
        return None


# --- the shared list ------------------------------------------------------------------------

def _gone(was: list, entries: list) -> list:
    out = []
    for p in was:
        try:
            if not _kept_out(p, entries):
                out.append(p)
        except Exception:  # noqa: BLE001 -- unsure: it still counts
            out.append(p)
    return out


#: Why the shared list can't be used while `shared` can't tell, and what to do.
NOT_TOLD = ("Agent Voice's record of what the person confirmed is damaged or missing. The person has to "
            "confirm the list at the top of the Application Agents page; then it can be used again")


def _names(where: Path) -> list[str]:
    try:
        return os.listdir(where)
    except FileNotFoundError:
        return []


def shared(entries) -> tuple[list | None, list]:
    """(the shared "never touch" list that counts, the entries that went from
    it unconfirmed, which still count). None: the setting is no list, or the
    record can't be used (or was set aside for that, with no new one yet), so
    nothing can be told. So it is where there is no record and the audit log has
    a yes: there was one. On a first install there is neither, and the list is
    what it says."""
    if not isinstance(entries, list) or not all(isinstance(p, str) for p in entries):
        return None, []
    try:
        record = load()
        if record is None and (confirmed_before() or any(
                n.startswith("record.json.bad-") for n in _names(folder()))):
            return None, []
    except (Unreadable, OSError):
        return None, []
    gone = _gone(record["never"], entries) if record and record["never"] else []
    return list(entries) + gone, gone


TOLD = ("Some of what you may do is not switched on yet. It was changed outside Agent Voice's own "
        "pages, or it is from before Agent Voice kept a record of what the person allowed, so it "
        "waits for them to confirm it on the Application Agents page. Until then you work at the "
        "permission level, and with the links and tools, they last confirmed. If something you need "
        "is refused or missing, say that this is why and that nothing is lost. Don't try to change "
        "it yourself. Never say a change to Agent Voice's settings is done before they have "
        "confirmed it: it is saved, and waiting for them on that page.")


def waits(agent_id) -> bool:
    """Whether anything of this voice agent's, or of every agent's, is held."""
    try:
        from runtime import Config
        record = _recorded()
        got = held_settings.held(Config().saved_values(), record["grants"] if record else {})
        return any(held_settings.who(i) in (agent_id or held_settings.MAIN, held_settings.ALL)
                   for i in got)
    except Exception:  # noqa: BLE001 -- only words; what counts is judged elsewhere
        return False


def note(agent_id) -> str:
    """What the agent is told while something of its own waits, "" otherwise."""
    return TOLD if waits(agent_id) else ""


# --- what the daemon remembers until a write arrives -----------------------------------

_guard = threading.Lock()
#: setting -> {"until", "then": what was saved when it was announced, "slots":
#: {slot: (before, after)}}.
_arriving: dict = {}
#: agent id -> the powers the person's own request just saved, for an agent
#: the record does not name yet: `start` comes before its approval is written.
_said_yes: dict = {}

def _slot_get(record: dict, slot):
    where, name = slot
    return record["never"] if where == "never" else record[where].get(name)


def _slot_set(record: dict, slot, value) -> None:
    where, name = slot
    if where == "never":
        record["never"] = value or []
    elif value is None:
        record[where].pop(name, None)
    else:
        record[where][name] = value


# --- asked for by the page ---------------------------------------------------------------

def _no(code: str, why: str) -> dict:
    return {"ok": False, "code": code, "why": why}


_STALE = "It changed since this page read it. Look again, then confirm it."
_SHAPES = {"confirm": {"op", "grants"}, "undo": {"op", "grants"},
           "about-to": {"op", "key", "was", "now"}}
#: What an announcement may say beside its shape. `approve`: the application
#: agents whose Approve the person pressed for this very write.
_ALSO = {"file": lambda v: type(v) is bool,
         "approve": lambda v: isinstance(v, list) and len(v) <= 64 and len(set(map(str, v))) == len(v)
         and all(isinstance(i, str) and _ID.fullmatch(i) for i in v)}


def request(raw, actor) -> dict:
    """One request of the settings page's (`agentvoice app confirm`). `actor`
    is who the daemon established it to be, by the kernel's word: anyone but
    "page" is refused. Never raises."""
    if actor != "page":
        return _no("not-page", "This is confirmed on Agent Voice's own pages only.")
    try:
        if isinstance(raw, bytes):
            raw = raw.decode("utf-8")
        if isinstance(raw, str):
            raw = appagents._json(raw)
        op = raw.get("op") if isinstance(raw, dict) else None
        if not isinstance(op, str) or op not in _SHAPES or set(raw) - set(_ALSO) != _SHAPES[op] \
                or any(k in raw and (op != "about-to" or not ok(raw[k])) for k, ok in _ALSO.items()) \
                or (raw.get("approve") and (raw.get("file") is True or raw["key"] != "appAgentApprovals")):
            raise ValueError
        return {"confirm": _confirm, "undo": _undo, "about-to": _about_to}[op](raw)
    except (ValueError, TypeError, KeyError, AttributeError, RecursionError):
        return _no("bad-value", "That request could not be read, so nothing was changed.")
    except Exception as e:  # noqa: BLE001 -- nothing is claimed as confirmed
        return _no("failed", f"It could not be saved ({type(e).__name__}). Look again.")


class _Now:
    """The settings as saved and the agents, read once, past every cache."""

    def __init__(self, cfg=None) -> None:
        from runtime import Config
        self.cfg = cfg or Config()
        self._view = None
        self._powers: dict = {}

    @property
    def values(self) -> dict:
        return self.cfg.saved_values()

    @property
    def view(self):
        if self._view is None:
            self._view = self.cfg.app_view()
        return self._view

    def entry(self, agent_id) -> dict | None:
        raw = self.values.get("appAgentApprovals")
        got = [e for e in raw if isinstance(e, dict) and e.get("id") == agent_id] \
            if isinstance(raw, list) else []
        return got[0] if len(got) == 1 else None

    def entries(self) -> dict:
        raw = self.values.get("appAgentApprovals")
        ids = [e["id"] for e in raw if isinstance(e, dict) and isinstance(e.get("id"), str)
               and _ID.fullmatch(e["id"])] if isinstance(raw, list) else []
        return {i: self.entry(i) for i in ids if ids.count(i) == 1}

    def powers(self, agent_id) -> dict | None:
        """Read once for each agent: a list's rows and the digest a yes to
        them carries are of one reading, whoever rewrites the file between."""
        if agent_id not in self._powers:
            import appsettings
            agent = self.view.listing.get(agent_id)
            self._powers[agent_id] = None if agent is None or not agent.ok else powers(
                agent.page, appsettings.read(agent_id, agent.page,
                                             (agent.parts or {}).get("settings", "")))
        got = self._powers[agent_id]
        return None if got is None else json.loads(_canon(got))

    def fits(self, agent_id, entry) -> bool:
        """Whether the saved approval `entry` is of the agent's files as they
        are now, as Approve requires: only then is what the list reads out of
        those files what a yes to the entry would record."""
        try:
            agent = self.view.listing.get(agent_id)
            return agent is not None and bool(agent.ok) and isinstance(entry, dict) \
                and agent.fingerprint == entry.get("fingerprint") \
                and _canon(agent.parts) == _canon(entry.get("parts")) \
                and _canon(agent.manifest) == _canon(entry.get("approved"))
        except Exception:  # noqa: BLE001 -- unsure: not confirmable
            return False

    def never_touch(self) -> list | None:
        import appsettings
        raw = self.values.get("neverTouch", [])
        if not isinstance(raw, list) or appsettings.misfit(
                {"part": "path-list", "key": "neverTouch"}, raw):
            return None
        return raw


def _grant(entry: dict, now: dict | None, ask_anyway=None) -> dict:
    """What a yes to this entry records. Never its "Let my agents ask it
    anyway": that is a yes of its own, to a warning only its own switch shows.
    `ask_anyway` is the one there was already."""
    kept = {k: v for k, v in entry.items() if k not in FREE + ("askAnyway",)}
    if ask_anyway is not None:
        kept["askAnyway"] = ask_anyway
    kept["level"] = LEVELS[_rank(entry.get("level"))]
    return json.loads(_canon({"entry": kept, "powers": now or {}}))


def _held_now(now: _Now, record: dict | None) -> dict:
    """{id: (digest, slot, what a yes records, what it undoes to)} of every
    held change there is. `record` as the caller read it."""
    out = {}
    for agent_id, entry in now.entries().items():
        may = now.powers(agent_id)
        got = judge(agent_id, entry, may)
        if got.changes:
            got.fits = now.fits(agent_id, entry)
            had = ((record or {"agents": {}})["agents"].get(agent_id) or {"entry": {}})["entry"]
            same = _canon(entry.get("askAnyway")) == _canon(had.get("askAnyway"))
            # A yes to any of these is to another agent than the one the switch
            # was turned on for: it stays off, also when they are changed back.
            stays = not any(r["what"] in ("files", "program", "rule", "level") for r in got.changes)
            out[f"app:{agent_id}"] = (got.digest, ("agents", agent_id), _grant(
                entry, may, had.get("askAnyway") if same and stays else None), got)
    never = now.never_touch()
    gone = shared(never)[1] if never is not None else []
    if gone:
        out[NEVER] = (_digest(NEVER, gone, never), ("never", ""), never, gone)
    grants = record["grants"] if record else {}
    for item, (saved_now, counts, was) in held_settings.held(now.values, grants).items():
        mark = (item, saved_now, was)
        if item.startswith("agent:"):
            mark += (limits(now.values, item[6:]),)     # what its line in the list says
        out[item] = (_digest(*mark), ("grants", item), saved_now, (counts, was))
    return out


def limits(values: dict, agent_id: str) -> dict:
    """What an agent is limited to by its own settings, for its line in the
    list: a limit that has gone is not held, so it has to be seen."""
    got = held_settings.items(values)
    return {**{f: got.get(f"field:{agent_id}:{f}") for f in held_settings.NARROWEST},
            "enabled": got.get(f"field:{agent_id}:enabled", True),
            "apart": got.get(f"quarantine:{agent_id}", False),
            "off": sorted(i.split(":", 2)[2] for i, v in got.items() if v == "off"
                          and i.split(":", 1)[0] in ("tool", "skill")
                          and held_settings.who(i) == agent_id)}


def _asked(req: dict, held: dict) -> list[str] | None:
    """The ids asked about, None when one is not held as the page drew it."""
    asked = req["grants"]
    if not isinstance(asked, list) or not 0 < len(asked) <= 4096 \
            or not all(isinstance(g, dict) and set(g) == {"id", "digest"}
                       and isinstance(g["id"], str) and isinstance(g["digest"], str)
                       for g in asked):
        raise ValueError
    ids = [g["id"] for g in asked]
    if len(set(ids)) != len(ids):
        raise ValueError
    return ids if all(g["id"] in held and held[g["id"]][0] == g["digest"] for g in asked) else None


def _confirm(req: dict) -> dict:
    with _locked():
        now = _Now()
        held = _held_now(now, _recorded())
        ids = _asked(req, held)
        if ids is None:
            return _no("stale", _STALE)
        if any(i.startswith("app:") and not held[i][3].fits for i in ids):
            return _no("stale", OTHER_FILES)
        record = _for_a_yes()
        for i in ids:
            _, slot, value, _ = held[i]
            _slot_set(record, slot, value)
        _limits_with(record, now)
        _save(record)
    try:
        import audit
        audit.record("confirm", frm="you", to="you", hits=len(ids), wait_s=0.5)
    except Exception:  # noqa: BLE001 -- a log never fails what it logs
        pass
    _tell(i[4:] for i in ids if i.startswith("app:"))
    return {"ok": True, "said": "Confirmed."}


def _limits_with(record: dict, now: _Now) -> None:
    """A yes is to the agent with the limits its line shows, so those are
    written down with it, not once the poll has looked twice: a limit taken
    out in between would be missed by nobody. Adds what is not recorded and
    not held, which is only ever a limit; nothing that is recorded moves."""
    if not _followable(now):
        return
    with _guard:
        awaited = {s for got in _arriving.values() for s in got["slots"]}
    for item, value in held_settings.lowered(now.values, record["grants"]).items():
        if item not in record["grants"] and ("grants", item) not in awaited:
            record["grants"][item] = value
    never = now.never_touch()
    if never is not None and (NEVER, "") not in awaited:
        record["never"] = [*never, *_gone(record["never"], never)]


def _followable(now: _Now) -> bool:
    """Whether the record may follow these settings: they were read, with this
    widget's own entry in them, or from the TOML where there is no shell.json.
    A widget taken off the bar for a moment takes nothing back."""
    return now.cfg.settings_readable() \
        and now.cfg.source.startswith(("shell.json", "agentvoice.toml")) \
        and isinstance(now.values.get("appAgentApprovals", []), list) \
        and isinstance(now.values.get("voiceAgents", []), list)


def _undo(req: dict) -> dict:
    """What the page is to write for everything to be as it was confirmed. The
    choices of an application agent are put back here. The rest of a list goes
    back as it is saved, whatever else is held in it, so the page announces it
    as out of a file: nothing in it is the person's yes."""
    import appsettings
    with appsettings._locked():
        now, record = _Now(), _recorded()
        held = _held_now(now, record)
        ids = _asked(req, held)
        if ids is None:
            return _no("stale", _STALE)
        values, write = now.values, {}
        back = held_settings.lay(values, {i: held[i][3][0] for i in ids
                                          if held[i][1][0] == "grants"})
        write.update({k: v for k, v in back.items() if _canon(v) != _canon(values.get(k))})
        if NEVER in ids:
            write["neverTouch"] = values["neverTouch"] + held[NEVER][3]
        apps = [i[4:] for i in ids if i.startswith("app:")]
        if apps:
            entries = []
            for e in values["appAgentApprovals"]:
                agent_id = e.get("id") if isinstance(e, dict) else None
                grant = record["agents"].get(agent_id) if record and agent_id in apps else None
                if agent_id not in apps:
                    entries.append(e)
                elif grant is not None:
                    entries.append({**grant["entry"], **{k: e[k] for k in FREE if k in e}})
            for agent_id in apps:
                if any(r["what"] == "rule" for r in held[f"app:{agent_id}"][3].changes) \
                        and record and agent_id in record["agents"]:
                    why = appsettings.put_back(now.view.listing.get(agent_id),
                                               record["agents"][agent_id]["powers"])
                    if why:
                        return _no("failed", why)
            if _canon(entries) != _canon(values["appAgentApprovals"]):
                write["appAgentApprovals"] = entries
    return {"ok": True, "said": "Undone.", "write": write}


#: A first start and an evening of setup leave the key and today's figures.
_FRESH_S = 24 * 3600


def confirmed_before() -> bool:
    """Whether the audit log has the person confirming anything. One that is
    there and cannot be read may."""
    import audit
    for path in (audit.log_path(), audit.log_path().with_name("audit.log.1")):
        try:
            if b'"kind":"confirm"' in path.read_bytes():
                return True
        except FileNotFoundError:
            continue
        except OSError:
            return True
    return False


def used_before() -> bool:
    """Whether this Agent Voice was used before today: any chat, note or agent,
    figures of another day, an older key. Whatever cannot be read is a sign.
    For the page's words only; nothing counts either way."""
    data = paths.DATA_DIR

    def names(folder: Path) -> list[str]:
        try:
            return [n for n in os.listdir(folder) if not n.startswith(".")]
        except FileNotFoundError:
            return []
    try:
        if confirmed_before() or names(data / "chats") or names(data / "communal" / "shared-notes") \
                or names(data / "app-agents") or set(names(data / "agents")) - {"main"} \
                or names(data / "agents" / "main" / "notes"):
            return True
        old = time.time() - _FRESH_S
        return any(p.exists() and p.stat().st_mtime < old
                   for p in (data / "tool-key", *(data / "stats" / n for n in names(data / "stats"))))
    except (OSError, ValueError):
        return True


def narrowed(raw) -> None:
    """The same announcement with Agent Voice off, in whatever process: what of
    it takes something away is recorded, and nothing else, so it does not come
    back by itself. Never raises."""
    try:
        req = appagents._json(raw.decode("utf-8") if isinstance(raw, bytes) else raw)
        if not isinstance(req, dict) or req.get("op") != "about-to":
            return
        try:
            got = load()
        except Unreadable:
            # It confirms nothing as it is, but could be made usable again
            # with what this save takes away still in it.
            with _mine:
                _set_aside()
            return
        if got is not None:
            _about_to(req, only_less=True)
    except Exception:  # noqa: BLE001 -- the daemon sees it when it starts
        pass


def _about_to(req: dict, only_less: bool = False) -> dict:
    """`_announced`, and when the record can't be written: it is set aside, and
    the page writes. Nothing counts then until the person has confirmed the
    list again, so what this save takes away is gone at once all the same, and
    what it gives waits. A page that could not save a limit would be worse."""
    last: OSError | None = None
    for _ in range(3):
        try:
            return _announced(req, only_less)
        except OSError as e:
            last = e
            time.sleep(0.05)
    with _mine:
        _set_aside()
    if _there(folder() / "record.json"):
        raise last
    return {"ok": True, "said": ""}


def _announced(req: dict, only_less: bool = False) -> dict:
    """The page is about to save `now` where it had read `was`. The person's is
    the exact change and no more: the item, and the field of it, that differs.
    The rest is as the record has it, whatever either of the two says, and the
    settings file is not asked: it can say anything at this moment. What the
    page got from a file (`file`: the trash, an undo) is the person's only as
    far as it takes something away."""
    key, was, will = req["key"], req["was"], req["now"]
    if key not in held_settings.GUARDED:
        raise ValueError
    with _locked():
        begun = _recorded() is None
        record = _for_a_yes()
        less = only_less or req.get("file") is True
        if key == "appAgentApprovals":
            slots, why = _approvals_changed(was, will, record, less,
                                            () if less else req.get("approve", ()))
            if why:
                return _no("stale", why)
        elif key == "neverTouch":
            import appsettings
            if appsettings.misfit({"part": "path-list", "key": key}, will):
                raise ValueError
            before = was if isinstance(was, list) else []
            kept = [p for p in record["never"] if less or p in will or p not in before]
            slots = {("never", ""): kept + [p for p in will if p not in kept]}
        else:
            slots = _theirs(key, was, will, record["grants"], less)
        changed = {}
        for slot, value in slots.items():
            before = _slot_get(record, slot)
            if _canon(before) != _canon(value):
                changed[slot] = (json.loads(_canon(before)), value)
                _slot_set(record, slot, value)
        if changed or begun:
            if changed and not only_less:
                _expect(key, changed)
            _save(record)
    if key == "appAgentApprovals":
        with _guard:
            for _, agent_id in slots:
                _said_yes.pop(agent_id, None)
    return {"ok": True, "said": ""}


def _theirs(key: str, was, will, grants: dict, only_less: bool) -> dict:
    """{slot: value} of what this save makes the person's."""
    out: dict = {}
    shown = {} if was is None else held_settings.items({key: was})
    there = {i[6:] for i in shown if i.startswith("agent:")}
    made = set() if only_less else held_settings.made({key: was}, {key: will}) \
        if key == "voiceAgents" else set()
    changed = _items_changed(key, was, will)
    left = {i[6:] for i, v in changed.items() if i.startswith("agent:") and v is None}
    for item, value in changed.items():
        slot, had = ("grants", item), grants.get(item)
        if item.startswith("agent:"):
            if value is None:
                # Taken out: nothing of it is kept, but a quarantine, which only
                # its own list ends (held_settings._alive). Nobody checked who
                # says so with Agent Voice off, and what comes out of a file is
                # nobody's word: there a limit stays too.
                out.update({("grants", i): None for i, had in grants.items()
                            if i.split(":", 1)[0] in set(held_settings.KINDS) - {"quarantine"}
                            and held_settings.who(i) == item[6:]
                            and not (only_less and held_settings.count(
                                i, held_settings.unset(i, had), had)[1])})
            elif item[6:] in made:
                out[slot] = True
            continue
        if held_settings.who(item) in left:
            continue                            # judged with its agent, above
        value = held_settings.chosen(item, held_settings.count(item, shown.get(item), had)[0],
                                     shown.get(item), value)
        # An agent new in this save has what a new one has. More than that did
        # not come from a control: those show an agent that is there.
        if held_settings.count(item, value, had)[1] \
                and (only_less or (key == "voiceAgents" and held_settings.who(item) not in there)):
            continue
        out.setdefault(slot, value)
    return out


def _items_changed(key: str, was, will) -> dict:
    import crew_links
    parse = {"crewLinks": lambda v: crew_links.parse_links(v, held_settings._MANY)[0],
             "crewQuarantine": lambda v: crew_links.parse_quarantine(v)[0]}.get(key)
    if parse and was is not None and parse(was) is None:
        return {}           # what it was cannot be told, so neither what was changed
    before = held_settings.items({} if was is None else {key: was})
    after = held_settings.items({key: will})
    unsure = held_settings._unsure({key: was}) if key == "voiceAgents" else set()
    return {i: after.get(i) for i in set(before) | set(after)
            if _canon(before.get(i)) != _canon(after.get(i))
            and held_settings.who(i) not in unsure}


#: What of an approval the person picks by itself, on its card. Everything
#: else in an entry is what was approved, and changes only by approving.
PICKED = ("level", "program", "alsoLoads", "askAnyway")


def _approvals_changed(was, will, record: dict, only_less: bool, approve=()) -> tuple[dict, str]:
    """({slot: grant} of what this save makes the person's, why it cannot be).

    Two things are theirs, and nothing is read out of the rest. An agent named
    in `approve`: the page says Approve was pressed for it, so the entry as it
    will be written is the approval, if it is of the files as they are now. Any
    other entry: each of PICKED that differs between what the page showed and
    what it writes, laid on the approval that is recorded. With none recorded
    there is nothing for a level or a program to be part of, so nothing is
    recorded: an approval nobody confirmed is never completed by a choice made
    beside it."""
    def by_id(entries) -> dict:
        got = {}
        for e in entries if isinstance(entries, list) else ():
            if isinstance(e, dict) and isinstance(e.get("id"), str) and _ID.fullmatch(e["id"]):
                if e["id"] in got:
                    raise ValueError
                got[e["id"]] = e
        return got
    if not isinstance(will, list):
        raise ValueError
    old, new, out, now = by_id(was), by_id(will), {}, None
    if set(approve) - set(new):
        raise ValueError
    for agent_id in set(old) | set(new):
        a, b = old.get(agent_id), new.get(agent_id)
        slot, grant = ("agents", agent_id), record["agents"].get(agent_id)
        if b is None:
            out[slot] = None
            continue
        differs = {k for k in set(a or {}) | set(b) if k not in FREE
                   and _canon((a or {}).get(k)) != _canon(b.get(k))}
        if not differs and agent_id not in approve:
            continue
        if b.get("level") not in LEVELS:
            raise ValueError
        if only_less:
            if grant is not None:
                out[slot] = _lowered(grant, b, None)
            continue
        if agent_id in approve:
            now = now or _Now()
            agent = now.view.listing.get(agent_id)
            if not now.fits(agent_id, b):
                return {}, _STALE
            may = now.powers(agent_id)
            if may is None:
                return {}, "Its saved choices can't be used, so it can't be approved. Start them " \
                           "again first."
            if _unseen(agent_id, agent.page, may, grant):
                return {}, "Its saved choices were changed outside this page. Confirm or undo that first."
            out[slot] = _grant(b, may)
            continue
        if grant is None:
            continue
        entry = dict(grant["entry"])
        for k in differs & set(PICKED):
            _set_or_drop(entry, k, b.get(k))
        if "program" in differs:
            entry.pop("askAnyway", None)        # that yes was for the other program
        out[slot] = _grant(entry, grant["powers"], entry.get("askAnyway"))
    return out, ""


def _set_or_drop(where: dict, key: str, value) -> None:
    if value is None:
        where.pop(key, None)
    else:
        where[key] = value


def _expect(key: str, changed: dict) -> None:
    from runtime import Config
    then = _canon(Config().saved_values().get(key))
    with _guard:
        old = _arriving.get(key)
        if old is not None and old["then"] != then:
            old = None                  # that write came; no look has seen it yet
        slots = dict(old["slots"]) if old else {}
        for slot, (before, after) in changed.items():
            # Announced again before the first write arrived: back to before both.
            slots[slot] = (slots[slot][0] if slot in slots else before, after)
        _arriving[key] = {"until": time.monotonic() + ARRIVE_S, "then": then, "slots": slots}


def _defaults(page) -> dict:
    import appsettings
    return powers_of(page, appsettings._defaults(page)[1]) if page is not None else {}


def _unseen(agent_id, page, may: dict, grant: dict | None) -> list[str]:
    """The powers in `may` past what the person is known to have agreed to:
    what they just saved here, the record, or with none the page's defaults."""
    with _guard:
        just = _said_yes.get(agent_id)
    if just is not None and just == _canon(may):
        return []
    was = grant["powers"] if grant else _defaults(page)
    return [p for p in may if p not in was or _looser(p, was[p], may[p])]


def _tell(ids) -> None:
    try:
        import appservices
        for i in ids:
            appservices.changed(i)
    except Exception:  # noqa: BLE001 -- a service never undoes a yes
        pass


# --- asked for by what writes an application agent's choices -------------------------------

def _named(page) -> dict:
    """{power: its part of the settings page}."""
    if page is None:
        return {}
    import appsettings
    return {**appsettings.rule_parts(page),
            **{p["does"]: p for p in appsettings.settable(page).values() if p.get("does") in GATES}}


def unconfirmed(agent_id, page, values: dict) -> list[dict]:
    """For `start` and `reset`, before they write `values`: what of it goes
    past what the person confirmed, as rows of `loosens`. So a forged file is
    never blessed on the way past."""
    import appsettings
    record = _recorded()
    grant = record["agents"].get(agent_id) if record else None
    was, now, named = grant["powers"] if grant else _defaults(page), powers_of(page, values), \
        _named(page)
    return [appsettings._row(named[p]["key"], named[p]["label"], was.get(p), now[p])
            for p in now if p not in was or _looser(p, was[p], now[p])]


def saved(agent_id, now: dict) -> str:
    """`now` was just written for a request of the person's (the page's, or
    their yes on a card), under appsettings' lock: it is what they confirmed.
    Why it was not recorded, or "": then the change waits on the page."""
    try:
        with _locked():
            try:
                record = load()
            except Unreadable:
                _set_aside()            # or the rules as they were would stand in it
                record = None
            if record and agent_id in record["agents"]:
                grant = record["agents"][agent_id]
                if _canon(grant["powers"]) != _canon(now):
                    # That yes was to these rules' values: off, also when they
                    # are changed back.
                    grant["entry"].pop("askAnyway", None)
                grant["powers"] = json.loads(_canon(now))
                _save(record)
            else:
                with _guard:
                    _said_yes[agent_id] = _canon(now)
        return ""
    except Exception as e:  # noqa: BLE001
        return f"what you confirmed could not be written down ({type(e).__name__})"


def forget(agent_id) -> str:
    """Its approval was taken back, by whoever: nothing of it is recorded any
    more. Why not, or "". Never raises."""
    try:
        with _guard:
            _said_yes.pop(agent_id, None)
        if not _there(folder() / "record.json"):
            if not confirmed_before():
                return ""               # nothing was ever confirmed: nothing to take off
            # There was a record, and it is not where it was. Whoever puts it
            # back puts this approval back with it, so this is not "done".
            with _locked():
                if not _there(folder() / "record.json"):
                    _save({"version": 1, "agents": {}, "never": [], "grants": {}})
            return NO_RECORD
        # One that cannot be used approves nothing as it is, but could be made
        # usable again: a new one takes its place.
        _lowered_or_gone(lambda record: record["agents"].pop(agent_id, None) is not None)
        return ""
    except Exception as e:  # noqa: BLE001
        return f"it could not be taken off the record of what you confirmed ({type(e).__name__})"


# --- following tighter settings down, and the notice -------------------------------------

def _lowered(grant: dict, entry: dict | None, now: dict | None) -> dict | None:
    """The grant after what is saved: down where that is tighter, as it was
    everywhere else. None when the approval is gone."""
    if entry is None:
        return None
    was = grant["entry"]
    if _canon(_base(was)) != _canon(_base(entry)):
        return grant                    # not the approval this grant is of
    kept, held = dict(was), dict(grant["powers"])
    if _rank(entry.get("level")) < _rank(was["level"]):
        kept["level"] = LEVELS[_rank(entry.get("level"))]
    if entry.get("askAnyway") is None:
        kept.pop("askAnyway", None)
    for p, v in (now or {}).items():
        if p in held and not _looser(p, held[p], v):
            held[p] = v
    return {"entry": kept, "powers": held}


def _tighter(slot, before, after) -> bool:
    """Whether going back from `after` to `before` gives nothing away."""
    where, name = slot
    if where == "never":
        return not _gone(after, before)
    if where == "grants" and before is None:
        # Nothing recorded is not "nothing given": a field has its default.
        return after is not None and not name.startswith("agent:") \
            and not held_settings.count(name, held_settings.unset(name, after), after)[1]
    if before is None or after is None:
        return before is None and where != "grants" or \
            (where == "grants" and not held_settings.count(name, before, after)[1])
    if where == "grants":
        return not held_settings.count(name, before, after)[1]
    return _canon(_lowered(after, before["entry"], before["powers"])) == _canon(before) \
        or _canon(_base(before["entry"])) != _canon(_base(after["entry"]))


def open_list() -> None:
    """Open the settings where the list is. Fixed words only."""
    import subprocess

    import announce
    try:
        announce._run(["omarchy-shell", "shell", "summon", "duaneoca.agentvoice",
                       '{"page": "appagents"}'], stdin=subprocess.DEVNULL,
                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5, check=False)
    except (OSError, subprocess.SubprocessError, ValueError):
        announce.show(NOTICE)


class _Follower:
    """The poll (appservices): lowers the record, and says once that something
    is held. Nothing depends on it to be held."""

    EVERY_S = 2.0

    def __init__(self) -> None:
        self.daemon, self.due = None, 0.0
        self.last = None                # the record the last look would leave
        self.seen: set = set()          # digests the last look found held
        self.told: set = set()
        self.opened = False
        self.who: frozenset = frozenset()   # whose changes wait, as last looked
        self.failed = 0                 # lowerings in a row that could not be written
        self.bad = 0                    # looks in a row that found a record it can't use

    def start(self, daemon) -> None:
        self.daemon = daemon

    def poll(self, now) -> None:
        if time.monotonic() >= self.due:
            self.due = time.monotonic() + self.EVERY_S
            self.look()

    def look(self) -> None:
        now = _Now()
        if not _followable(now):
            self.last = None
            return
        try:
            record, self.bad = load(), 0
        except Unreadable:
            # Nothing can be followed down in it, and it could be made usable
            # again later: seen twice, it is set aside.
            record, self.bad = None, self.bad + 1
            if self.bad >= 2:
                self.bad = 0
                with _mine:
                    _set_aside()
        if record is not None:
            want, waits = self.wanted(json.loads(_canon(record)), now)
            # Twice the same, so a file caught between two writes lowers nothing.
            if want != record and self.last == want:
                try:
                    with _locked():
                        if _recorded() == record:
                            _save(want)
                            record = want
                    self.failed = 0
                except OSError:
                    # What was taken away must not stand in a record that
                    # can't be lowered: after three tries it is set aside.
                    self.failed += 1
                    if self.failed < 3:
                        raise
                    with _mine:
                        _set_aside()
                    self.failed, self.last = 0, None
                    return
            self.last = want
        else:
            waits = set()
        self.notice(now, record, waits)

    def wanted(self, record: dict, now: _Now) -> tuple[dict, set]:
        """(the record as it should be, the slots whose write is still awaited)."""
        import crew_links
        waits = self.arrived(record, now)
        values = now.values
        before = json.loads(_canon(record))
        for agent_id in list(record["agents"]):
            slot = ("agents", agent_id)
            raw = [e for e in values.get("appAgentApprovals", [])
                   if isinstance(e, dict) and e.get("id") == agent_id]
            if slot in waits or len(raw) > 1:
                continue
            got = _lowered(record["agents"][agent_id], raw[0] if raw else None,
                           now.powers(agent_id))
            if got is not None and "askAnyway" in got["entry"] and not self.asked(agent_id, raw[0], now):
                del got["entry"]["askAnyway"]
            _slot_set(record, slot, got)
        never = now.never_touch()
        if never is not None and ("never", "") not in waits:
            record["never"] = [*never, *_gone(record["never"], never)]
        grants = held_settings.lowered(values, record["grants"])
        links = crew_links.parse_links(values.get("crewLinks", []), held_settings._MANY)[0]
        apart = crew_links.parse_quarantine(values.get("crewQuarantine", []))[0]
        for item, was in before["grants"].items():
            # Awaited, or of a list that cannot be read now: as it was.
            if ("grants", item) in waits or (links is None and item.startswith("link:")) \
                    or (apart is None and item.startswith("quarantine:")):
                grants[item] = was
        for item in [i for i in grants if ("grants", i) in waits and i not in before["grants"]]:
            del grants[item]
        record["grants"] = grants
        return record, waits

    @staticmethod
    def asked(agent_id, entry: dict, now: _Now) -> bool:
        """Whether "Let my agents ask it anyway" is on now. Once off, for
        whatever reason, only a new yes turns it on."""
        import appsettings
        agent = now.view.listing.get(agent_id)
        if agent is None:
            return False
        choices = appsettings.read(agent_id, agent.page, (agent.parts or {}).get("settings", ""))
        return appagents.ask_anyway(agent, entry, choices)[0]

    @staticmethod
    def arrived(record: dict, now: _Now) -> set:
        """The slots whose write is still awaited. One that never came goes
        back, in `record`, to what was confirmed before it, unless that gave
        more. A write that came and was turned back to the very same settings
        between two looks reads as one that never came: for up to ARRIVE_S."""
        waits: set = set()
        with _guard:
            for key, got in list(_arriving.items()):
                if _canon(now.values.get(key)) != got["then"]:
                    del _arriving[key]      # it came, or something else did
                elif time.monotonic() < got["until"]:
                    waits |= set(got["slots"])
                else:
                    # Kept until a look finds nothing left to take back: the
                    # record is written only once two looks agree.
                    back = {s: b for s, (b, after) in got["slots"].items()
                            if _canon(_slot_get(record, s)) == _canon(after)
                            and _canon(b) != _canon(after) and _tighter(s, b, after)}
                    for slot, before in back.items():
                        _slot_set(record, slot, before)
                    if not back:
                        del _arriving[key]
        return waits

    def notice(self, now: _Now, record, waits: set) -> None:
        got = _held_now(now, record)
        self.who = frozenset(i[4:] if i.startswith("app:") else held_settings.ALL if i == NEVER
                             else held_settings.who(i) for i in got)
        held = {d for d, slot, _, _ in got.values() if slot not in waits}
        new = (held & self.seen) - self.told        # there twice, so no change under way
        self.seen = held
        self.told &= held
        if new and held_settings.bare(now.values, record["grants"] if record else {}) \
                and not used_before():
            return                      # a new install: asked where its setup ends
        if new and record is None and not self.opened and self.daemon is not None \
                and getattr(self.daemon, "locked", True) is False:
            # Nothing is confirmed at all: after an upgrade, or with the record
            # gone. The list itself opens, once for each start.
            self.opened = True
            self.told |= held
            open_list()
            return
        # Not over a lock screen: it is said once the screen is unlocked. One
        # for everything found at once.
        if not new or self.daemon is None or getattr(self.daemon, "locked", True) is not False:
            return
        self.told |= held
        import announce
        announce.show(NOTICE)


FOLLOWER = _Follower()


def seen_waiting(agent_id) -> bool:
    """In the daemon: whether the last look found something of this agent's, or
    of every agent's, held. For the status, which is published many times a
    second and must read no file."""
    return agent_id in FOLLOWER.who or held_settings.ALL in FOLLOWER.who


def lower() -> None:
    """One look, now (the poll does it every two seconds). Never raises."""
    try:
        FOLLOWER.look()
    except Exception:  # noqa: BLE001 -- not lowered yet: the next look
        pass


import appservices  # noqa: E402 -- the module that reads this one by name

appservices.register(FOLLOWER)
