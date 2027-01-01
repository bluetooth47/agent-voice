"""The rules the person sets, judged: the six a settings page can hold an
application agent to, and the shared "never touch" list, which every agent is
held to (the app agents v2 contract, section 4).

One judge, for the permission hook, the daemon's own tools, the watches and
the notes store. It only narrows: what it lets through goes on to every other
check. What it cannot read, does not know, or has no time for, it refuses.

**A path is judged by every way it can be read**: as written, with `..` taken
out, at each link it passes, and where it ends; by the folder itself, whatever
it is called (a bind mount); and a file with a second name by whether that
name could be in a listed place. A "never" also counts another case or another
composition of accents as the same name; an "only" does not.

**A name that is not ordinary text is refused**, the file's or a folder's on the
way to it: a byte that is not text is read by Claude Code as U+FFFD, and so as
another file (`is_text`).

**Nothing here predicts what a search returns.** No agent on Claude Code has a
search tool of its program's (permission_hook.SEARCH_REFUSED): Agent Voice looks
for an application agent and asks here about each result.

Imported by the hook: standard library, and little of it.
"""
from __future__ import annotations

import os
import re
import stat
import time
import unicodedata

KINDS = ("read", "list", "search", "write", "note", "watch")
RULES = ("paths.never", "paths.only", "paths.write", "files.contents", "files.limit", "notes.write")
NEVER_MAX = 64
#: How long one call may take to judge: past it, refused.
BUDGET_S = 5.0
LISTED = "that place is on your “Never touch” list"
OUTSIDE = "that place is outside the ones you let it look in"
SLOW = "it takes too long to check"
NOT_TEXT = ("the name of that file, or of a folder on the way to it, has a character that is not "
            "ordinary text, so it could be taken for another file")
NAMES_ONLY = "it may look at names only, never inside a file"

#: The tools that show part of a file as they change it. Not Write, which
#: shows only what it was given.
SHOWING = ("Edit", "MultiEdit", "NotebookEdit")
#: Handles, and one process's own view of the disk: where they lead for the
#: tool is not where they lead here.
_HANDLES = re.compile(r"/(?:proc/(?:self|thread-self|\d+)(?:/task/\d+)?/(?:fd|cwd|root|map_files)"
                      r"|dev/(?:fd|stdin|stdout|stderr))(?:/|$)")
_NOTE = re.compile(r"[a-z0-9][a-z0-9-]{0,47}@(?:0|[1-9][0-9]{0,15})")
_ID = re.compile(r"[a-z0-9][a-z0-9-]{0,47}")


class Refused(Exception):
    """This call is refused; the text says why."""


class Unseen(Refused):
    """Refused for where the file is, or is not (Place)."""


class Place(str):
    """A refusal for where a file is, that it is not there, or that it cannot
    be told. The hook answers all of those alike (HIDDEN): a file tool's
    answer must not tell a private file from one that does not exist."""


HIDDEN = "there is no file there that you may open"


def _said(e: Refused) -> str:
    return Place(e) if isinstance(e, Unseen) else str(e)


# --- which rules --------------------------------------------------------------------

def is_text(path: str) -> bool:
    """Whether a path is ordinary text all through, so that every program reads
    it as the same one: no byte that is not text (Python keeps one as a lone
    surrogate) and no U+FFFD, which is what others make of such a byte."""
    return "\ufffd" not in path and not any("\ud800" <= c <= "\udfff" for c in path)


def restricts(rules) -> bool:
    """Whether a set of rules could refuse anything. Unsure is yes."""
    return not isinstance(rules, dict) or any(
        not (r == "paths.never" and v == [] or r == "files.contents" and v == "inside")
        for r, v in rules.items())


def _own(spec) -> dict:
    """The rules of one agent as its spec has them: each rule of its settings
    page, with a value."""
    settings = spec.get("settings") if isinstance(spec, dict) else None
    if not isinstance(settings, dict) or settings.get("why") != "" \
            or not isinstance(settings.get("rules"), dict):
        raise Refused("its saved choices can't be used")
    if spec.get("page") is None and not settings["rules"]:
        return {}
    import appsettings
    if set(settings["rules"]) != set(appsettings.rule_parts(spec.get("page"))):
        raise Refused("a rule on its settings page has no saved value")
    return settings["rules"]


def sets_for(cfg, spec, caller) -> tuple[list[dict], str]:
    """(every set of rules this agent is held to, why they cannot be told):
    its own first, always; then those of the application agent that asked it,
    when one did; then the shared list. `caller` is its caller word."""
    try:
        import callerword
        sets, who = [_own(spec)], callerword.parse(caller)
        if who is None:
            return [], "who it is working for can't be told"
        if who[1]:
            asker = cfg.agent_by_id(who[0])
            if not isinstance(asker, dict) or asker.get("kind") != "app":
                return [], "whoever asked it can't be checked now"
            sets.append(_own(asker))
        never, why = cfg.never_touch()
        if why:
            return [], f"the shared “Never touch” list can't be used ({why})"
        return sets + ([{"paths.never": never}] if never else []), ""
    except Refused as e:
        return [], str(e)
    except Exception as e:  # noqa: BLE001 -- unsure: refused
        return [], f"its rules could not be read ({type(e).__name__})"


def exclusion_specs(cfg, spec, caller) -> tuple[list[dict], str]:
    """(each application agent whose excluded paths this one is held to, why
    that cannot be told): itself when it has them, and the application agent
    that asked it when that one has. `caller` is its caller word, "" for none."""
    try:
        import callerword
        specs = [spec]
        if caller:
            who = callerword.parse(caller)
            if who is None:
                return [], "who it is working for can't be told, so its excluded paths can't be"
            if who[1]:
                asker = cfg.agent_by_id(who[0])
                if not isinstance(asker, dict) or asker.get("kind") != "app":
                    return [], "whoever asked it can't be checked now, nor its excluded paths"
                specs.append(asker)
        out = []
        for one in specs:
            on = one.get("excludedPaths")
            if on is False:
                continue
            if on is not True:
                return [], "whether this application agent has excluded paths cannot be read"
            ignore = one.get("ignoreFile")
            if not isinstance(ignore, str) or "\0" in ignore or (
                    ignore and not ignore.startswith("/")):
                return [], "this application agent's ignore file is not a plain absolute path"
            out.append(one)
        return out, ""
    except Exception as e:  # noqa: BLE001 -- unsure: refused
        return [], f"its excluded paths could not be read ({type(e).__name__})"


def ignore_of(spec):
    """The ignore file of a spec from exclusion_specs, as the matcher takes it:
    None for none. Format 2 approves the file's bytes, so no others are taken."""
    import exclusions
    ignore = spec.get("ignoreFile") or None
    if ignore and spec.get("ignoreSha"):
        return exclusions.Approved(ignore, spec["ignoreSha"])
    return ignore


def shell_refusal(cfg, spec) -> str:
    """Why an application agent of format 2 may not run at all: it has a
    shell, which no list can hold, and the shared list has an entry."""
    tools = spec.get("appTools") or ()
    if spec.get("format") != 2 or not any(t == "shell" or str(t).startswith("cli:") for t in tools):
        return ""
    never, why = cfg.never_touch()
    if why:
        return f"it can run commands, and the shared “Never touch” list can't be used ({why})"
    return ("it can run commands, which can't be held to the shared “Never touch” list on the "
            "Communal page") if never else ""


# --- one value --------------------------------------------------------------------------

#: A place written plainly, in letters that hide nothing: what a settings page
#: takes (appsettings.path_problem), without loading it.
_PLAIN = re.compile(r"~|~?(?:/(?!\.{1,2}(?:/|$))[^/\x00-\x1f\x7f]+)+")


def plain_places(value) -> bool:
    """Whether this is a list of places as a settings page would save it."""
    if not isinstance(value, list) or len(value) > NEVER_MAX \
            or not all(isinstance(p, str) and len(p) <= 512 and _PLAIN.fullmatch(p) for p in value) \
            or len(set(value)) != len(value):
        return False
    if all(p.isascii() for p in value):
        return True
    import appsettings
    return not any(map(appsettings.path_problem, value))


def _checked(rules) -> dict:
    if not isinstance(rules, dict):
        raise Refused("a set of its rules can't be read")
    for rule, v in rules.items():
        if rule not in RULES:
            raise Refused(f"the rule {str(rule)[:40]} is not one this Agent Voice knows")
        ok = {"paths.never": lambda: plain_places(v), "paths.only": lambda: plain_places(v),
              "paths.write": lambda: plain_places([v]),
              "files.contents": lambda: isinstance(v, str) and v in ("names", "inside"),
              "files.limit": lambda: type(v) is int and v >= 1,
              "notes.write": lambda: isinstance(v, list) and all(
                  isinstance(n, str) and _NOTE.fullmatch(n) for n in v)}[rule]
        if not ok():
            raise Refused(f"the rule {rule} can't be read")
    return rules


# --- places --------------------------------------------------------------------------------

def _under(path: str, base: str) -> bool:
    return path == base or path.startswith(base.rstrip("/") + "/")


def _fold(path: str) -> str:
    return unicodedata.normalize("NFC", unicodedata.normalize("NFC", path).casefold())


def _stat(path: str):
    """What is there, None when nothing is."""
    try:
        return os.stat(path)
    except (FileNotFoundError, NotADirectoryError):
        return None
    except (OSError, ValueError):
        raise Unseen("the place it names can't be looked at") from None


def _mounts() -> list[tuple[str, str, str]]:
    """(where, the disk, which folder of it) of each mount, the last one at a
    place last. Raises when they cannot be read: refused."""
    def plain(text: str) -> str:
        return re.sub(r"\\([0-7]{3})", lambda m: chr(int(m.group(1), 8)), text)
    out = {}
    with open("/proc/self/mountinfo", encoding="utf-8", errors="surrogateescape") as f:
        for line in f:
            _, _, dev, root, at = line.split(" ", 5)[:5]
            out[plain(at)] = (plain(at), dev, plain(root))
    if "/" not in out:
        raise Refused("what is mounted where can't be told")
    return list(out.values())


def _many_names(st) -> bool:
    return st is not None and stat.S_ISREG(st.st_mode) and st.st_nlink > 1


def _is_dir(st) -> bool:
    return st is not None and stat.S_ISDIR(st.st_mode)


class _Place:
    """A path in all its spellings: `forms` (absolute, plain, the one as
    written first), `folded` the same whatever their case, `end` where it
    really is, `st` what is there now."""
    __slots__ = ("forms", "folded", "end", "st")

    def __init__(self, path: str, cwd: str, cache: dict, until: float, entry: bool = False) -> None:
        import exclusions
        if not isinstance(path, str) or not path or "\0" in path:
            raise Unseen("the place it names is not a plain path")
        if path.startswith("~") and path != "~" and not path.startswith("~/"):
            raise Unseen("the place it names is another account's")
        full = os.path.expanduser(path)
        full = full if full.startswith("/") else os.path.join(cwd, full)
        tidy = os.path.normpath("/" + full.lstrip("/"))
        forms: dict[str, None] = {tidy: None}
        ends: dict[str, None] = {}
        # As the kernel follows it, and as a program that tidies `..` and
        # composes accents first opens it: past a link those are two places.
        for one in dict.fromkeys((tidy, full, unicodedata.normalize("NFC", tidy))):
            try:
                spelled, found = exclusions._spellings(one, cwd, cache, until)
            except exclusions._Unusable:
                raise Unseen("the place it names can't be followed") from None
            except exclusions._Late:
                raise Refused(SLOW) from None
            for s in spelled:
                if _HANDLES.search(s):
                    raise Unseen("it names a place by a handle, which can't be checked")
                forms[os.path.normpath("/" + s.lstrip("/"))] = None
            for end in found:
                ends[os.path.normpath("/" + end.lstrip("/"))] = None
        there = [(e, st) for e in ends for st in [_stat(e)] if st is not None]
        if len(there) > 1 and not entry:
            raise Unseen("the place it names can be read as two different ones")
        self.end, self.st = there[0] if there else (next(iter(ends)), None)
        self.forms, self.folded = list(forms), {_fold(f) for f in forms}


# --- the judge --------------------------------------------------------------------------------

class Judge:
    """Sets of rules read once, for one call or one batch of results:
    `Judge(sets, ctx)(kind, paths) -> why`. Links are followed once and
    remembered, so make a new one for each answer. Making one can raise
    Refused; calling it never raises."""

    def __init__(self, rule_sets, ctx, budget_s: float = BUDGET_S) -> None:
        if not isinstance(rule_sets, (list, tuple)):
            raise Refused("its rules can't be read")
        self.ctx, self.budget = ctx, budget_s
        self.sets = [_checked(r) for r in rule_sets]
        self.cwd = ctx.cwd if isinstance(ctx.cwd, str) and ctx.cwd.startswith("/") else "/"
        self.cache: dict = {}
        self.stats: dict = {}
        self.linked: dict = {}
        self.mounts: "list | None" = None
        self.until = time.monotonic() + budget_s
        self.never = [self._entry(p) for r in self.sets for p in r.get("paths.never", ())]
        self.only = [[self._entry(p) for p in (*r["paths.only"], *(() if i else self._saves(r)))]
                     for i, r in enumerate(self.sets) if "paths.only" in r]
        self.write = [self._entry(r["paths.write"]) for r in self.sets if "paths.write" in r]
        self.own = [self._entry(p) for p in _own_folders(ctx.spec, self.cwd)] if self.only else []

    def _saves(self, rules: dict) -> list:
        """The save folder of an agent in Antigravity's closed box, by its own
        rules: there it is a place of its own beside "Look in", or an empty list
        would leave it nowhere to write. Only the box says it is one
        (agy_sandbox._Ctx); for any other agent `paths.only` is all there is.
        Only its own set, the first: an asker with the same rules gets nothing."""
        if getattr(self.ctx, "boxed", False) is not True or "paths.write" not in rules:
            return []
        return [rules["paths.write"]] if rules == self.ctx.spec["settings"]["rules"] else []

    def _in_time(self) -> None:
        if time.monotonic() > self.until:
            raise Refused(SLOW)

    def _entry(self, path: str) -> _Place:
        return _Place(path, "/", self.cache, self.until, entry=True)

    # -- where

    def _above(self, place: _Place):
        """What is at `place` and at each folder above it, by its real path."""
        at = place.end
        while True:
            if at not in self.stats:
                self.stats[at] = _stat(at)
            if self.stats[at] is not None:
                yield self.stats[at].st_dev, self.stats[at].st_ino
            if at == "/":
                return
            at = os.path.dirname(at)

    def _in_never(self, place: _Place) -> bool:
        if any(_under(f, b) for e in self.never for f in place.folded for b in e.folded):
            return True
        there = {(e.st.st_dev, e.st.st_ino) for e in self.never if e.st is not None}
        if there and any(x in there for x in self._above(place)):
            return True
        disk = self._on_disk(place.end)
        if any(at[0] == disk[0] and _under(_fold(disk[1]), _fold(at[1]))
               for e in self.never for at in [self._on_disk(e.end)]):
            return True                     # a folder inside a listed one, mounted elsewhere
        return _many_names(place.st) and any(self._holds(e, place.st) for e in self.never)

    def _on_disk(self, path: str) -> tuple[str, str]:
        """(the disk, the path on it) of a real path: the same for one place
        wherever it is mounted."""
        if self.mounts is None:
            self.mounts = _mounts()
        at, dev, root = max((m for m in self.mounts if _under(path, m[0])), key=lambda m: len(m[0]))
        return dev, os.path.normpath(root + "/" + path[len(at.rstrip("/")):])

    def _second_names(self, entry: _Place) -> "set | None":
        """The files in a listed folder with a second name somewhere; None
        when not all of it could be looked at."""
        if entry.end not in self.linked:
            from pathlib import Path

            import permission_hook
            self.linked[entry.end] = permission_hook._linked(Path(entry.end))
        return self.linked[entry.end]

    def _holds(self, entry: _Place, st) -> bool:
        if not _is_dir(entry.st):
            return False                    # nothing there, or that one file (_above)
        held = self._second_names(entry)
        if held is None:
            raise Unseen("it has a second name, and whether that is a place you listed can't be told")
        return (st.st_dev, st.st_ino) in held

    def _in_only(self, place: _Place, allowed: list) -> bool:
        """Every spelling inside a place it may look in, or a folder of its own."""
        bases = [b for e in (*allowed, *self.own) for b in e.forms]
        return all(any(_under(f, b) for b in bases) for f in place.forms) \
            and not _many_names(place.st)

    def _holds_listed(self, place: _Place) -> bool:
        """Whether a listed place is somewhere under this folder."""
        return any(_under(b, f) for f in place.folded for e in self.never for b in e.folded)

    def _path(self, path) -> _Place:
        self._in_time()
        if not is_text(path) or not is_text(self.cwd) and not path.startswith(("/", "~")):
            raise Refused(NOT_TEXT)         # as asked: the same words, whatever is there
        place = _Place(path, self.cwd, self.cache, self.until)
        if self.never and self._in_never(place):
            raise Unseen(LISTED)
        if any(not self._in_only(place, allowed) for allowed in self.only):
            raise Unseen(OUTSIDE)
        if not is_text(place.end):          # and where it leads, once it is known not to be private
            raise Refused(NOT_TEXT)
        return place

    def names(self, pattern: str, bases) -> bool:
        """Whether a word of a shell command with wildcards stands for a listed
        place or something in it, whatever is there now."""
        if not any(c in pattern for c in "*?["):
            return False
        import fnmatch
        home = os.path.expanduser(pattern)
        for b in [""] if home.startswith("/") else bases:
            parts = _fold(os.path.normpath(os.path.join(b, home))).split("/")
            for e in self.never:
                for f in e.folded:
                    listed = f.split("/")
                    if len(parts) >= len(listed) and all(map(fnmatch.fnmatchcase, listed, parts)):
                        return True
        return False

    # -- what is done there

    def _writes(self, place: _Place) -> None:
        for e in self.write:
            if not all(any(_under(f, b) and f != b for b in e.forms) for f in place.forms):
                raise Refused("it may write only in the folder you picked")
        if self.write:
            import permission_hook
            # And where it leads: past a link and `..` the written path can be
            # an ordinary name while the file is one that runs something.
            for target in dict.fromkeys((place.forms[0], place.end)):
                why = permission_hook.declared_edit(self.ctx.spec, target)
                if why:
                    raise Refused(why)

    def _keeps(self, place: _Place) -> bool:
        """Whether this is a file its approved changes name in full: one it
        keeps itself. Never by a link of that name, or with a second name."""
        if _many_names(place.st):
            return False
        named = [p for c in self.ctx.spec.get("changes") or () if c.get("tool") == "edit"
                 for p in c.get("paths") or () if "*" not in p]
        home = os.path.expanduser("~")
        for p in named:
            e = self._entry(p)
            # Nor through a linked folder above it, one above home aside.
            written = e.forms[0]
            if _under(written, home):
                written = os.path.normpath(os.path.realpath(home) + written[len(home):])
            if e.end == place.end == written:
                return True
        return False

    def _opens(self, place: _Place) -> None:
        """`files.contents` and `files.limit`, for one file about to be shown.
        The file it keeps itself is free of its own two, not of its asker's."""
        if not any(r.get("files.contents") == "names" or "files.limit" in r for r in self.sets):
            return
        free = (0,) if self._keeps(place) else ()
        others = [r for i, r in enumerate(self.sets) if i not in free]
        if any(r.get("files.contents") == "names" for r in others):
            raise Refused(NAMES_ONLY)
        if any("files.limit" in r for r in others) and (
                self.ctx.opened(place.end, free) if free else self.ctx.opened(place.end)) is not True:
            raise Refused("it has opened as many files as you let it for one question, or they "
                          "can't be counted now; it should say what it has and ask you to narrow "
                          "it down")

    def _judge(self, kind, paths) -> None:
        if kind not in KINDS:
            raise Refused("what it would do is not known")
        if not isinstance(paths, (list, tuple)) or not all(isinstance(p, str) for p in paths):
            raise Refused("the places it names can't be read")
        if kind == "note":
            return self._note()
        if self.ctx.tool in ("Glob", "Grep"):
            raise Refused("what a search would return can't be told")
        if kind in ("read", "write") and not paths:
            raise Refused("it does not name the file")
        if kind == "search" and any(r.get("files.contents") == "names" for r in self.sets):
            raise Refused(NAMES_ONLY)
        places = [self._path(p) for p in paths]
        for place in places:
            if kind == "read" and _is_dir(place.st) and (self.only or self._holds_listed(place)):
                raise Unseen("it is a folder")
            if kind == "write":
                self._writes(place)
        if kind == "read" or kind == "write" and self.ctx.tool in SHOWING:
            for place in places:
                self._neighbours(kind, place)
            for end in {p.end: p for p in places}.values():
                self._opens(end)            # last: it counts
        self.ctx.ends = list(dict.fromkeys(p.end for p in places))

    def _neighbours(self, kind, place: _Place) -> None:
        """For a file that is not there: what Claude Code would name, or open,
        in its place. Asked for its own file tools alone (`ctx.suggests`): another
        program, or Agent Voice opening a file itself, names no neighbour. (A
        format 2 agent is refused it before it gets here.)"""
        if place.st is not None or not (self.never or self.only) \
                or not getattr(self.ctx, "suggests", False):
            return
        import exclusions
        found = exclusions._suggested(place.forms[0], self.cwd, self.until, kind == "read")
        if isinstance(found, exclusions.Verdict):
            raise Unseen("what is beside it can't be looked at")
        for one in found:
            try:
                self._path(one)
            except Unseen:
                raise
            except Refused as e:
                # Said of the file beside it, not of the one asked for.
                raise e if str(e) == SLOW else Unseen("what is beside it can't be opened safely") from None

    def _note(self) -> None:
        ticks = ticked(self.sets)
        if ticks is None:
            return
        given = self.ctx.tool_input if isinstance(self.ctx.tool_input, dict) else {}
        if given.get("scope") == "mine":
            return                          # its own notes: not what this rule is about
        if given.get("scope") != "communal" or not isinstance(given.get("name"), str):
            raise Refused("the note it names can't be read")
        import notes
        why = notes.tick_refusal(given["name"], self.ctx.spec["id"], ticks)
        if why:
            raise Refused(why)

    def __call__(self, kind, paths) -> str:
        """Why it is refused, "" when it is not. Never raises."""
        try:
            self.until = time.monotonic() + self.budget
            self._judge(kind, paths)
            self._in_time()
            return ""
        except Refused as e:
            return _said(e)
        except Exception as e:  # noqa: BLE001 -- a check that cannot judge refuses
            return f"the rules could not be checked ({type(e).__name__})"


def openable(path, cwd) -> bool:
    """Whether `path` is a plain file that is there and can be read now: what an
    agent that may not look round folders can be pointed at. Claude Code answers
    a Read or an Edit of anything else by naming, or opening, a neighbour."""
    try:
        place = _Place(path, cwd, {}, time.monotonic() + BUDGET_S, entry=False)
        return place.st is not None and stat.S_ISREG(place.st.st_mode) \
            and all(os.path.exists(f) for f in place.forms) and os.access(place.end, os.R_OK)
    except Exception:  # noqa: BLE001 -- what cannot be told is not opened
        return False


def ticked(sets) -> "frozenset | None":
    """The notes that every set with `notes.write` lets it change; None when none has it."""
    lists = [frozenset(r["notes.write"]) for r in sets if "notes.write" in r]
    return frozenset.intersection(*lists) if lists else None


def _own_folders(spec, cwd: str) -> list[str]:
    """Where an application agent works, and its own copies of its skills: the
    only places outside `paths.only` it may read."""
    import paths
    aid = spec["id"]
    if not _ID.fullmatch(aid):
        raise Refused("who it is can't be told")
    work, plugins = paths.RUNTIME_DIR / "app-agents", paths.DATA_DIR / "agent-plugins"
    out = [str(work / aid)]
    here = os.path.normpath(cwd)            # a throwaway's: this one's, never another's
    if os.path.dirname(here) == str(work / ".tmp") \
            and re.fullmatch(re.escape(aid) + "-[0-9a-f]{12}", os.path.basename(here)):
        out.append(here)
    try:
        names = os.listdir(plugins)
    except (FileNotFoundError, NotADirectoryError):
        names = []
    return out + [str(plugins / n) for n in names if re.fullmatch(re.escape(aid) + "-[0-9a-f]{20}", n)]


class Ctx:
    """What the judge is told beside the paths. `opened(path) -> bool` counts a
    file against the turn's limits: True while within every one."""
    __slots__ = ("spec", "cwd", "tool", "tool_input", "_opened", "ends", "suggests")

    def __init__(self, spec, cwd, tool, tool_input=None, opened=None, suggests=False) -> None:
        self.spec, self.cwd, self.tool = spec, cwd, tool
        self.tool_input, self._opened = tool_input, opened
        #: Whether this is a file tool of Claude Code's, which answers for a
        #: missing file with what is beside it.
        self.suggests = suggests
        #: The real path of each file judged and let through, for whoever opens it.
        self.ends: list[str] = []

    def opened(self, path, free=()) -> bool:
        """`free`: the sets whose own limit this file does not count against."""
        if self._opened is None:
            return False
        return (self._opened(path, free) if free else self._opened(path)) is True


def judge(rule_sets, kind, paths, ctx) -> str:
    """Why this call is refused, "" to let it go on to the other checks.

    `rule_sets`: a list of {rule: value} (sets_for); every one must allow it.
    `kind`: one of KINDS. `paths`: what the call names. `ctx`: see Ctx."""
    try:
        return Judge(rule_sets, ctx)(kind, paths)
    except Refused as e:
        return _said(e)
    except Exception as e:  # noqa: BLE001 -- a check that cannot judge refuses
        return f"the rules could not be checked ({type(e).__name__})"
