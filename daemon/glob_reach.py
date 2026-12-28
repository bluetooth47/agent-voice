"""Whether a listing (Claude Code's Glob) could return a file from a private
folder. For permission_hook, which refuses or asks when it could.

It does not work out what a pattern returns. That was tried, and lost to one
more odd spelling each time. It rests on two facts instead:

- **A listing returns only files under the real folder it starts in.** ripgrep
  follows no link below that, and no glob climbs out. So a listing whose every
  possible starting folder, links followed, holds nothing private returns
  nothing private, whatever its pattern means.
- **Where a tool splits a pattern into a folder and a glob, the folder is some
  first part of it, as written.** Which part is the tool's business (it has
  changed, and cuts at characters nobody expects), so every one that is really
  there counts as a starting folder.

Only for a listing that starts above a private folder does the pattern matter,
and then only a small set of forms is read, each exactly (`parse`): plain names,
`*`, `?`, `**`, `[abc]`, `[0-9]`, `{a,b}`, a leading `!`. Anything else is
refused with the reason (`Unread`), wherever the listing starts: backslashes,
`@(...)` and the like, braces inside braces, `..` past a wildcard, control
characters. A private file that could be reached and cannot be ruled out counts
as reached.

A content search (Grep) starts in exactly the folder it names, and its glob and
type only leave files out of that, so an odd glob is refused there only when the
folder holds something private.

Standard library only, no program run, and `spent()` is asked throughout: it
raises when the time the caller has is up."""
from __future__ import annotations

import os
import re
import unicodedata

#: Patterns one with braces may stand for, folders in one, and entries looked at
#: in one folder: past any of them nothing is ruled out.
ALTERNATIVES_MAX = 64
SEGMENTS_MAX = 64
ENTRIES_MAX = 20_000
LONGEST = 4096

#: The file types a search may name that are read here, as ripgrep has them
#: (test_glob_reach holds each to `rg --type-list`). Any other counts as every file.
TYPES = {
    "py": ("*.py", "*.pyi"), "python": ("*.py", "*.pyi"),
    "js": ("*.js", "*.jsx", "*.vue", "*.cjs", "*.mjs"),
    "ts": ("*.ts", "*.tsx", "*.cts", "*.mts"), "typescript": ("*.ts", "*.tsx", "*.cts", "*.mts"),
    "rust": ("*.rs",), "go": ("*.go",), "java": ("*.java", "*.jsp", "*.jspx", "*.properties"),
    "c": ("*.[chH]", "*.[chH].in", "*.cats"), "css": ("*.css", "*.scss"), "qml": ("*.qml",),
    "html": ("*.htm", "*.html", "*.ejs"), "lua": ("*.lua",), "toml": ("*.toml", "Cargo.lock"),
    "yaml": ("*.yaml", "*.yml"), "sql": ("*.sql", "*.psql"),
}

_EXTGLOB = re.compile(r"[*?!+@]\(")
#: Plain characters and ranges of letters and digits. Not `[!a]`: whether that
#: stands for a `/` too is not the same in every ripgrep.
_CLASS = re.compile(r"\[(?:[0-9A-Za-z]-[0-9A-Za-z]|[^\[\]{}/!^-])+\]")


class Unread(Exception):
    """This listing is not judged, and so not allowed; the text says why."""


def _no(what: str) -> Unread:
    return Unread(f"it is written in a way this check does not read ({what}); use plain names "
                  "with *, ?, **, [abc] and {a,b}")


def _plain(text: str, what: str, unseen: tuple[str, ...]) -> None:
    if len(text) > LONGEST:
        raise Unread(f"its {what} is longer than {LONGEST} characters")
    if any(unicodedata.category(c) in unseen for c in text):
        raise _no(f"its {what} holds a character that is not seen")
    if "\\" in text:
        raise _no(f"its {what} holds a backslash")


def _expand(pattern: str) -> list[str]:
    """The patterns `pattern` stands for: each `{a,b}` taken apart."""
    todo, done = [pattern], []
    while todo:
        p = todo.pop()
        i = p.find("{")
        if i < 0:
            if "}" in p:
                raise _no("a } with no {")
            done.append(p)
        else:
            j = p.find("}", i)
            if j < 0 or "{" in p[i + 1:j]:
                raise _no("a { that does not close, or one inside another")
            todo += [p[:i] + o + p[j + 1:] for o in p[i + 1:j].split(",")]
        if len(done) + len(todo) > ALTERNATIVES_MAX:
            raise Unread(f"its pattern stands for more than {ALTERNATIVES_MAX} patterns")
    return done


def _segment(seg: str) -> "list[str] | None":
    """One name's pattern as the plain pieces a name must hold in order, the
    first at its start and the last at its end; None for `**`, any number of
    folders. Never fewer names than it means: `?` and `[abc]` count as `*`, in
    any case of letter. (Not a regular expression: one can be written that
    takes longer than there is, and no clock stops it.)"""
    if seg == "**":
        return None
    if "**" in seg:
        raise _no("a ** beside something else in one name")    # crosses folders in some
    rest = _CLASS.sub("*", seg)
    if "[" in rest or "]" in rest:
        raise _no("a [ or ] that is not a plain [abc] or [0-9]")
    return rest.replace("?", "*").casefold().split("*")


def _named(name: str, pieces: list[str]) -> bool:
    """Whether `name`, casefolded, is one these pieces stand for."""
    first, last = pieces[0], pieces[-1]
    if len(pieces) == 1:
        return name == first
    if len(name) < len(first) + len(last) or not (name.startswith(first) and name.endswith(last)):
        return False
    at, end = len(first), len(name) - len(last)
    for piece in pieces[1:-1]:
        at = name.find(piece, at, end)
        if at < 0:
            return False
        at += len(piece)
    return True


def parse(pattern: str) -> tuple[bool, list[list[str]]]:
    """(whether it starts at `/`, the names and wildcards of each pattern it
    stands for). An empty last one is a pattern that ends in `/`: all of it.
    Raises Unread."""
    _plain(pattern, "pattern", ("Cc", "Cf", "Cs", "Zl", "Zp"))
    if pattern != pattern.strip():
        raise _no("its pattern has a space at an end")
    if _EXTGLOB.search(pattern):
        raise _no("a ( after *, ?, !, + or @")
    if pattern.startswith("!"):
        return False, [["**"]]              # everything but that: everything
    absolute, out = pattern.startswith("/"), []
    for alt in _expand(pattern):
        if alt.startswith("/") != absolute or alt == "~" or alt.startswith("~/"):
            raise _no("a choice in { } that starts somewhere else")
        while alt.startswith("./"):
            alt = alt[2:]
        segs = (alt[1:] if absolute else alt).split("/")
        if len(segs) > SEGMENTS_MAX:
            raise Unread(f"its pattern is more than {SEGMENTS_MAX} folders deep")
        wild = False
        for s in segs[:-1]:
            if s in ("", "."):
                raise _no("two slashes together, or a . among its folders")
        for s in segs:
            if s == ".." and wild:
                raise _no("a .. after a wildcard")
            if s.startswith("!"):
                raise _no("a ! that does not start it")
            _segment(s)
            wild = wild or bool(set(s) & set("*?["))
        out.append(segs)
    return absolute, out


def places(folder: str) -> list[str]:
    """Where `folder`, absolute, may really be: as the kernel follows it, as a
    program that tidies `..` away first opens it (past a link those are two
    places), and that with its accents composed."""
    tidy = os.path.normpath(folder)
    return list(dict.fromkeys((folder, tidy, unicodedata.normalize("NFC", tidy))))


def _rest(segs: list[str], anywhere: bool = True) -> tuple[bool, tuple[str, ...]]:
    """(whether it counts at any depth, it): a name alone is looked for at
    every depth, as ripgrep does, and an end in `/` is everything."""
    named = [s for s in segs if s]
    return anywhere and len(named) == 1, tuple(named if segs[-1] else [*named, "**"])


def glob_starts(folder: str, pattern: str, spent) -> dict[str, list]:
    """{real folder the listing may start in: [(at any depth, the rest of the
    pattern), ...]}, for a Glob of `pattern` (its `~` already read) from the
    absolute `folder`. Raises Unread."""
    _plain(folder, "folder", ("Cc", "Cs"))
    absolute, alts = parse(pattern)
    out: dict[str, dict] = {}

    def add(real: str, segs: list[str]) -> None:
        out.setdefault(real, {})[_rest(segs)] = None
    for base in (["/"] if absolute else places(folder)):
        real = os.path.realpath(base)
        tails = [[p.casefold() for p in re.split(r"[\\/]", t) if p] for t in {base, real}]
        for segs in alts:
            add(real, segs)
            # Each first part of it that is there, wherever that leads. All of
            # it too: that one file, or everything in that folder.
            for n in range(1, len(segs) + 1):
                spent()
                for one in places(os.path.join(base, *segs[:n])):
                    if n == len(segs) and os.path.lexists(one):
                        add(os.path.realpath(one), ["**"])
                    elif n < len(segs) and os.path.isdir(one):
                        add(os.path.realpath(one), segs[n:])
            # The folder's own name said again (`work/*` in .../work): the tool
            # leaves it out when there is no such folder in it.
            for n in range(1, 1 if absolute else len(segs)):
                said = [s.casefold() for s in segs[:n]]
                if any(t[-n:] == said for t in tails) \
                        and not os.path.isdir(os.path.join(base, *segs[:n])):
                    add(real, segs[n:])
    return {k: list(v) for k, v in out.items()}


def grep_starts(folder: str, globs: list[str]) -> dict[str, list]:
    """The same for a content search of the absolute `folder` with ripgrep's
    `globs`. One that cannot be read is kept as its Unread, raised only if
    it comes to matter."""
    _plain(folder, "folder", ("Cc", "Cs"))
    rests: list = []
    for g in globs:
        if g.startswith("!"):
            continue                        # only takes files away
        try:
            at_top = g.startswith("/")
            _, alts = parse(g[1:] if at_top else g)
            rests += [_rest(segs, not at_top) for segs in alts]
        except Unread as e:
            rests.append(e)
    return {os.path.realpath(p): list(rests) or [(False, ("**",))] for p in places(folder)}


def _reader(rests: list, kind: str | None):
    """A function: whether a file, by its names from the starting folder down,
    is one the search could return."""
    kinds = [_segment(k) for k in TYPES.get(kind or "", ())]
    read = []

    def match(names: tuple[str, ...]) -> bool:
        if kinds and names and not any(_named(names[-1].casefold(), k) for k in kinds):
            return False
        for r in rests:
            if isinstance(r, Unread):
                raise r
        if not read:
            for anywhere, rest in rests:
                segs = [_segment(s) for s in rest]
                read.append([None, *segs] if anywhere else segs)
        return any(_match(names, segs) for segs in read)
    return match


def _match(names: tuple[str, ...], segs: list) -> bool:
    here = {0}                              # how many of segs are used up
    for name in map(str.casefold, names):
        after = set()
        for i in here:
            while i < len(segs) and segs[i] is None:
                after.add(i)                # `**` takes this folder too
                i += 1
            if i < len(segs) and _named(name, segs[i]):
                after.add(i + 1)
        here = after
    return any(all(s is None for s in segs[i:]) for i in here)


def files(folder: str, spent) -> list[tuple[str, ...]] | None:
    """Every file under `folder` by its names from there, links not followed
    (`folder` itself, `()`, when it is a file); None when not all of it could
    be looked at."""
    if not os.path.isdir(folder):
        return [()] if os.path.lexists(folder) else []
    out, seen, todo = [], 0, [()]
    while todo:
        spent()
        names = todo.pop()
        try:
            with os.scandir(os.path.join(folder, *names)) as entries:
                for e in entries:
                    seen += 1
                    if seen > ENTRIES_MAX:
                        return None
                    (todo if e.is_dir(follow_symlinks=False) else out).append((*names, e.name))
        except FileNotFoundError:
            continue
        except OSError:
            return None
    return out


def _under(path: str, base: str) -> bool:
    return path == base or path.startswith(base.rstrip("/") + "/")


def reached(begun: dict[str, list], kind: str | None, place: str, spent) -> str:
    """The starting folder from which the search could return a file of `place`
    (a folder, or one file), "" when none. Raises Unread."""
    real, held = os.path.realpath(place), None
    for start, rests in begun.items():
        spent()
        if _under(start, real):
            return start                    # it starts in there
        if not _under(real, start):
            continue
        if held is None:
            held = files(real, spent)
            if held is None:
                return start
        down, match = tuple(os.path.relpath(real, start).split("/")), _reader(rests, kind)
        for f in held:
            spent()
            if match((*down, *f)):
                return start
    return ""


def returned(begun: dict[str, list], kind: str | None, spent):
    """Every file the search could return, by path. Raises Unread, too when
    they are too many or cannot all be looked at."""
    for start, rests in begun.items():
        found, match = files(start, spent), _reader(rests, kind)
        if found is None:
            raise Unread("what it would search cannot be listed, or is too much to check")
        for names in found:
            spent()
            if not names or match(names):
                yield os.path.join(start, *names)
