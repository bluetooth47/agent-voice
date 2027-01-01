"""Excluded paths for application agents (E3a; G1 item 5 and amendment 6).

A manifest with `excludedPaths` may never read, search, list or write an
excluded path. This module answers that one question, for the hook to ask
(E3b wires it in; nothing here decides levels, cards, callers or declared
changes). Every answer is a `Verdict`: allowed, or refused with the rule and
the pattern that matched, in a sentence the caller can act on.

What is excluded:

- **The built-in list, always on.** Its floor is today's
  `permission_hook._is_secret`, exactly: it is called on every path a caller
  names and on every file a search or listing would reach, so whatever it
  flags is excluded, and whatever it comes to flag later is excluded the day
  it does. The hook's own lists are also matched against every spelling of
  a path (`_floor`), since `_is_secret` judges only where a path ends up. On
  top of the floor, the rules in `RULES`: a process's environment and
  anything else under `/proc/` or `/dev/fd/` (amendment 6; "after following
  links" in the hook names the hook's own process, not the tool's, so all
  of `/proc` is refused), then G1's table, then Agent Voice's own folders.
- **Where the table's folders really are.** Each rule naming a folder in
  the config or data home is spelled under the default (`**/.config/...`)
  and again under `XDG_CONFIG_HOME` / `XDG_DATA_HOME` as they are now; the
  agent sign-ins also under `CLAUDE_CONFIG_DIR`, `CODEX_HOME`, the Omarchy
  account dispatcher's pinned homes, the homes its account registries
  name, and its accounts folder. Every configured folder (home included)
  is protected both as written, lexically normalised, and where the kernel
  really takes it (`/x/link/..` is `/x` to the first and the link's parent
  to the second). Every built-in or ignore-file pattern whose fixed part
  is a link (`~/.password-store -> ~/sync/pass`) is spelled again at each
  folder the link chain passes through and where it ends, so the target is
  refused by its own path. A configured folder or fixed part that cannot be
  followed (a loop, a folder that cannot be examined) refuses every call,
  naming its rule: dropping it would drop the rule.
- **The Omarchy account registries** (`<state>/omarchy/agents/accounts/
  {claude,codex,grok}.json`): one that is absent adds nothing; one that is
  there is read like the ignore file (no link, no FIFO, a regular file, to
  the end, at most `REGISTRY_MAX` bytes) and must be a JSON object whose
  `accounts` is a list (empty is fine) of objects each with a `home` that is
  text, absolute or empty (the primary account, `~/.<provider>`); a missing
  or null `accounts` or `home` is refused. Anything else refuses every call under
  `REGISTRY`, since it could name a home that would go unprotected.
- **An ignore file that can only add.** gitignore syntax, read fresh at
  every call (it is not in the fingerprint, because it can only narrow). A
  line starting `!` is refused, and so is a file that cannot be read, is a
  link, is not a regular file, is too large, is not UTF-8 or holds a
  pattern this cannot parse: each of those refuses *every* call, tools with
  no path included, with the reason, until the file is fixed. Nothing in it
  is consulted before the built-in list, and nothing in it can remove an
  entry from that list.
- **A file with more than one name** (a regular file whose link count is
  over one: a hard link to `~/.ssh/id_ed25519` read as `notes.txt` is the
  key under another name, and no path rule can see that).

How a pattern matches (both lists): gitignore, except that `~/` and `/`
anchor at home and at the root; a pattern with no `/`, one starting `**/`,
and (unlike gitignore) one with a `/` only in the middle all match at any
depth, since there is no folder of the ignore file's own to anchor at; a
trailing `/` is the folder and everything in it, and the folder's own name
too. A pattern that matches a folder excludes everything under it. POSIX
classes (`[[:digit:]]`) are understood, ASCII only as git's are. Matching
ignores case, three ways, and any is a match: the name case-folded against
the pattern case-folded (`STRASSE` is `straße`); both folded a character at
a time, so a name keeps its length for `?` and `[...]` (`?.txt` matches
`ß.txt`, which case-folds to `ss.txt`); and the name as written against the
pattern as written (`[K]` with the Kelvin sign matches a file named with
it, which both foldings turn into `k`). Each of those is a choice for
the wider match: here a wider match costs a refusal, a narrower one a
secret. Matching uses no regex: a wildcard segment is matched by a two-
pointer glob (`_Glob`), linear in the name for each piece of the pattern,
reading the clock as it goes. Judging one path has a deadline
(`PATH_BUDGET_S`): the link walk reads the clock at every component, and an
answer is checked against it once more before ALLOWED is returned, so a
slow stat or hook check refuses instead of allowing late.

How a path is judged: as written (`~` expanded, made absolute against the
working folder), with `.` and `..` taken out lexically, at every hop of the
link chain it passes through (`notes.txt -> private.dat -> ordinary.txt`
is judged as all three), and where it ends. A path that does not exist yet
is still judged (CLAUDE.md, "A path that does not exist yet still has to be
judged"). Refused if any spelling is excluded. So a link inside an allowed
folder that points at an excluded file is refused, and so is `~/.ssh/config`
when `~/.ssh` is itself a link elsewhere, and so is the place it leads.

Searches and listings are judged by what they could return, never by their
arguments alone, and always by the larger set when the tool's own is not
known:

- **Content search** (`Grep`, the `CONTENT_SEARCH` route): every file
  `rg --files --hidden --no-ignore` lists under the search's root. Claude
  Code 2.1.337's bundled code reads as running `rg --hidden --no-follow`
  with ignore rules on, but no recorded turn shows it, so ignore files are
  not trusted to hide anything. A `glob` or `type` narrows the tool's search
  (it splits a glob on spaces and commas outside braces, then rewrites each
  piece in a way not reproduced here), so this judges the whole root instead:
  it refuses more often than it needs to, never less. `output_mode` changes
  nothing: a count or a list of matching names over an excluded file is a
  disclosure too, and refused the same.
- **Listing** (`Glob`, a new route: CLAUDE.md notes Glob is deliberately off
  `CONTENT_SEARCH` for the asking guard, and for exclusions it is on): the
  files `rg --files --hidden --no-ignore` lists from inside the root for the
  pattern given both as `--glob` (the tool's own) and `--iglob` (ignoring
  case), so the listing holds every file either lists. One real turn showed
  the tool lists hidden and gitignored files and no links
  (`tests/fixtures/exclusions/glob-turn.json`, replayed in the tests). A
  pattern starting `!` is refused: as a whole-pattern negation its case-
  insensitive form lists fewer files than the tool's.
- Both are listed twice, once as the tool lists and once following links
  (`--follow`), so a link in the folder to an excluded place refuses the
  search though neither tool follows one today. Either listing ending in a
  ripgrep error (a link loop, a broken link, a folder it cannot read)
  refuses: part of the tree went unseen. The reason says only that the
  listing could not be completed; ripgrep's own complaint, which can name
  the excluded file, goes in `Verdict.record` for the daemon alone.
- The root itself is judged (it may be a link, and ripgrep follows a root
  that is one), and every listed file is judged in every spelling.
- **Refused, not asked, when it cannot be checked**: ripgrep missing, a
  listing past `FILE_CAP` files (each run, and the two runs together) or
  `BUDGET_S` seconds. The refusal says to
  search a smaller folder. ripgrep is run with `--no-config` and without
  `RIPGREP_CONFIG_PATH`: whether the real tool reads that file is not
  known, and nothing a config file can add lists more than `--hidden
  --no-ignore --follow` already do.

A search's refusal names the rule and the pattern, not the excluded file it
found: Glob is refused precisely because a file's existence is the thing
kept back. `Verdict.path` holds it for the daemon's own record.

**Known limits**, accepted:

- *The listing-then-tool race.* This is a check made before the tool runs.
  A file created, renamed or linked between the listing here and the
  tool's own run is not seen (`permission_hook._search_would_read` has the
  same limit).
- *Grep with `glob` or `type` is judged over its whole root.* The tool's
  rewrite of those is not reproduced, so an excluded file the narrowing
  would have skipped still refuses the search: it over-refuses, never
  under-refuses.
- *Any-depth folder names are followed through links only at the known
  homes.* `**/.password-store/` is spelled again where `~/.password-store`
  leads, but a `.password-store` link deeper down (`~/x/.password-store ->
  /elsewhere`) is not chased to `/elsewhere` when the matcher is built. A
  path through it is still refused (every hop of its chain is judged, and
  the hop is named `.password-store`), and so is a search over it; only a
  path that names `/elsewhere` directly is not.
- *A mixed spelling can miss.* A rule that is matched only when part of it
  is case-folded and part is not (`straße?` against a name `STRASSEß`)
  matches none of the three ways. Such a rule is the person's own, and
  names on Linux are case-sensitive anyway.
- *A configured home's link chain is protected at its two ends only.* A
  configured folder is protected as written and where it really leads. A
  spelling between them, at a link it passes through on the way, is not
  made a home of its own; it is refused only where `_expand` happens to
  follow a pattern's fixed part through that link.

`JUDGED_TOOLS` is every tool this can judge. A manifest with excluded paths
may use nothing else (G1 item 5: a shell, `Task`, any other `mcp__` tool,
the browser and the desktop tools are refused beside `excludedPaths`), and
`judge` refuses any other name. `Skill` and the crew notes tools carry no
local path; this lets them through once the ignore file has been read, and
which skill and which notes is decided elsewhere.

Standard library only, and every failure refuses.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import stat
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import paths  # noqa: E402

# --- the built-in list --------------------------------------------------------

#: The process rules (amendment 6, and the reviewers' wider rule), then G1
#: item 5's table, added to the floor. Rule name, then its patterns, in the
#: syntax above. The agent-voice rule and the moved-home spellings are not
#: here because they depend on the environment; `builtin_rules()` adds them
#: at each call. The environment rule comes first so its refusal says so.
RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("process-environment", ("/proc/*/environ", "/proc/*/task/*/environ")),
    ("process-files", ("/proc/", "/dev/fd/", "/dev/stdin", "/dev/stdout",
                       "/dev/stderr")),
    ("ssh-gpg", ("**/.ssh/", "**/.gnupg/", "id_rsa*", "id_dsa*", "id_ecdsa*",
                 "id_ed25519*")),
    ("env-files", (".env*", ".envrc")),
    ("key-files", ("*.pem", "*.key", "*.p12", "*.pfx", "*.kdbx", "*.keystore",
                   "*.jks")),
    ("credentials", ("credentials", "credentials.json", ".netrc", ".pgpass",
                     ".git-credentials", "**/.docker/config.json", "**/.aws/",
                     "**/.azure/", "**/.kube/", "**/.config/gcloud/",
                     "**/.config/gh/", "**/.local/share/keyrings/",
                     "**/.password-store/")),
    ("agent-sign-ins", ("**/.claude/.credentials.json", "**/.codex/auth.json",
                        "**/.gemini/", "**/.config/github-copilot/")),
    ("browser-profiles", ("**/.mozilla/", "**/.config/google-chrome/",
                          "**/.config/chromium/", "**/.config/BraveSoftware/",
                          "**/.config/microsoft-edge/", "**/.config/vivaldi/",
                          "**/.librewolf/", "~/.var/app/*/")),
    ("system-secrets", ("/etc/shadow*", "/etc/gshadow*", "**/shadow",
                        ".bash_history", ".zsh_history", ".python_history",
                        ".sh_history", ".lesshst")),
)

#: The rule name a refusal gives for the floor, `permission_hook._is_secret`.
FLOOR = "secrets-floor"
#: The rule name for Agent Voice's own folders.
AGENT_VOICE = "agent-voice"
#: The rule name for a line of the manifest's ignore file.
IGNORE_FILE = "ignore-file"
#: The rule name for a file with more than one name.
HARD_LINK = "hard-link"
#: The sign-in rule, which the moved account folders join.
SIGN_INS = "agent-sign-ins"
#: The rule name for an Omarchy account registry that cannot be read.
REGISTRY = "account-registry"
#: The rule name for a configured home (`$HOME`, `XDG_*_HOME`, the folders
#: `paths` chose) that cannot be followed to where it really is.
HOMES = "configured-homes"

# --- the tools ----------------------------------------------------------------

READ_TOOLS = frozenset({"Read", "NotebookRead"})
#: permission_hook.PATH_SCOPED: one named target each.
EDIT_TOOLS = frozenset({"Write", "Edit", "MultiEdit", "NotebookEdit"})
#: permission_hook.CONTENT_SEARCH.
CONTENT_SEARCH = frozenset({"Grep"})
LISTING = frozenset({"Glob"})
WEB_TOOLS = frozenset({"WebFetch", "WebSearch"})
#: crew_mcp's notes tools (`mcp__agentvoice-crew__notes_*`): served by the
#: daemon, which reads the notes itself; no path of the agent's choosing.
NOTES_TOOLS = frozenset(f"mcp__agentvoice-crew__notes_{verb}"
                        for verb in ("list", "read", "write", "append"))
#: Agent Voice's own tools (apptools.NAMES, which a test holds equal). What
#: each names a file by is judged beside this (permission_hook.
#: exclusion_refusal, through judge_path), and what each gives back where it
#: is worked out, in the daemon.
APP_TOOLS = frozenset(f"mcp__agentvoice-app__{t}" for t in (
    "index_search", "folder_list", "watch_add", "watch_list", "watch_stop", "ask_app",
    "settings_propose"))
NO_PATH_TOOLS = frozenset({"Skill"}) | NOTES_TOOLS | APP_TOOLS

#: Every tool the matcher can judge. Beside `excludedPaths`, nothing else.
JUDGED_TOOLS = (READ_TOOLS | EDIT_TOOLS | CONTENT_SEARCH | LISTING | WEB_TOOLS
                | NO_PATH_TOOLS)

# --- limits -------------------------------------------------------------------

#: The same cap as the asking guard's pre-search (permission_hook).
FILE_CAP = 20_000
#: One budget for listing and judging a search. Past it the search is
#: refused as too large to check.
BUDGET_S = 6.0
#: The budget for judging one named path (a read, an edit, a search's root).
PATH_BUDGET_S = 2.0
#: An ignore file is a short list of patterns.
IGNORE_FILE_MAX = 64 * 1024
#: An Omarchy account registry holds a few hundred bytes per account; a
#: megabyte is thousands of accounts, and one past it is refused, not cut.
REGISTRY_MAX = 1024 * 1024
#: Links followed in one path before it counts as a loop (the kernel's 40).
LINK_HOPS_MAX = 40
#: What is kept of ripgrep's complaints.
STDERR_MAX = 16 * 1024


@dataclass(frozen=True)
class Verdict:
    """An answer. `allowed` or not; when not, `rule` and `pattern` say what
    matched (or, for a refusal that is not a match, what stopped the check),
    `reason` is the sentence for the caller and `path` the spelling that
    matched, for the daemon's record only. `record` is more for that record
    (ripgrep's own complaint, which can name an excluded file): never shown
    to the agent, and left out of the repr so it is not printed by accident."""
    allowed: bool
    rule: str = ""
    pattern: str = ""
    reason: str = ""
    path: str = ""
    record: str = field(default="", repr=False)


ALLOWED = Verdict(True)


def _refuse(rule: str, reason: str, pattern: str = "", path: str = "",
            record: str = "") -> Verdict:
    return Verdict(False, rule=rule, pattern=pattern, reason=reason, path=path,
                   record=record)


class _Unusable(Exception):
    """An ignore file, a pattern, a registry, a configured home or a path
    that cannot be used: refused. `rule` and `pattern` say which built-in
    entry it stopped, when it stopped one (None: the ignore file)."""

    def __init__(self, message: str, rule: str | None = None, pattern: str = ""):
        super().__init__(message)
        self.rule = rule
        self.pattern = pattern


class _Late(Exception):
    """The deadline passed: refused."""


def _check(deadline: float) -> None:
    if time.monotonic() > deadline:
        raise _Late()


def _allowed(deadline: float) -> Verdict:
    """ALLOWED, unless the deadline has passed meanwhile (a slow stat, a
    slow hook check): an answer that comes too late is a refusal."""
    _check(deadline)
    return ALLOWED


# --- following links ------------------------------------------------------------

_NOT_LINK = object()


def _chain(path: str, cache: dict, deadline: float) -> tuple[str, list[str]]:
    """Follow the absolute `path` the way the kernel does, one component at
    a time, and return where it ends and the full path spelled at every link
    it passes (each with the rest of the path still to come). A component
    that does not exist ends the following; the rest is taken as written. A
    loop past `LINK_HOPS_MAX` links, or a component that cannot be examined,
    is _Unusable. `cache` holds what each component is, for one call; the
    clock is read at every component."""
    hops: list[str] = []
    todo = [c for c in path.split("/") if c][::-1]
    resolved = ""
    links = 0
    while todo:
        _check(deadline)
        name = todo.pop()
        if name == ".":
            continue
        if name == "..":
            resolved = resolved.rpartition("/")[0]
            continue
        cand = resolved + "/" + name
        target = cache.get(cand)
        if target is None:
            try:
                st = os.lstat(cand)
                target = os.readlink(cand) if stat.S_ISLNK(st.st_mode) else _NOT_LINK
            except (FileNotFoundError, NotADirectoryError):
                target = _NOT_LINK
            except OSError as e:
                raise _Unusable(f"{cand} cannot be examined ({e.strerror or e})") from None
            cache[cand] = target
        if target is _NOT_LINK:
            resolved = cand
            continue
        links += 1
        if links > LINK_HOPS_MAX:
            raise _Unusable(f"{path} leads round a loop of links")
        rest = todo[::-1]
        base = "" if target.startswith("/") else resolved
        hops.append(base + "/" + "/".join([target.strip("/")] + rest))
        resolved = base
        todo.extend([c for c in target.split("/") if c][::-1])
    return resolved or "/", hops


# --- where things are -----------------------------------------------------------

class _Ctx:
    """What building one matcher needs: the link cache, the deadline, and
    home in every spelling (computed once)."""

    def __init__(self, deadline: float):
        self.cache: dict = {}
        self.deadline = deadline
        self._homes: list[Path] | None = None

    def places(self, value: str, rule: str, what: str) -> list[str]:
        """An absolute folder as configured, in both spellings that can
        differ: lexically normalised (`/x/link/..` as `/x`) and where the
        kernel really takes it (links followed before `..`). One that leads
        round a loop or cannot be examined refuses, naming `rule`."""
        lexical = os.path.normpath(value)
        try:
            end, _ = _chain(value, self.cache, self.deadline)
        except _Unusable as e:
            raise _Unusable(f"{what} {value} cannot be followed ({e})",
                            rule=rule, pattern=value) from None
        return list(dict.fromkeys([lexical, end]))

    def env(self, var: str, rule: str) -> list[str]:
        """`$var` as `places`, or nothing when it is unset or relative (a
        relative XDG home is ignored by the programs that read it, too)."""
        value = os.environ.get(var)
        if not value or not value.startswith("/"):
            return []
        return self.places(value, rule, f"${var}")

    def homes(self) -> list[Path]:
        """Every spelling of home a `~/` pattern is anchored at: `$HOME` and
        the password file's, each lexically and resolved. More anchors only
        match more; links under them are followed by `_expand`."""
        if self._homes is not None:
            return self._homes
        candidates: list[str] = []
        try:
            candidates.append(str(Path.home()))
        except (RuntimeError, KeyError, OSError):
            pass
        try:
            import pwd
            candidates.append(pwd.getpwuid(os.getuid()).pw_dir)
        except (ImportError, KeyError, OSError):
            pass
        found: list[Path] = []
        for c in candidates:
            if c and c.startswith("/"):
                for spelling in self.places(c, HOMES, "home"):
                    p = Path(spelling)
                    if p not in found:
                        found.append(p)
        if not found:
            raise _Unusable("home cannot be found, so ~/ patterns cannot be anchored",
                            rule=HOMES, pattern="~/")
        self._homes = found
        return found


# --- patterns -----------------------------------------------------------------

#: POSIX classes, ASCII only as git's are: (single characters, ranges).
_POSIX_CLASSES: dict[str, tuple[str, tuple[tuple[str, str], ...]]] = {
    "alnum": ("", (("a", "z"), ("A", "Z"), ("0", "9"))),
    "alpha": ("", (("a", "z"), ("A", "Z"))),
    "blank": (" \t", ()),
    "cntrl": ("\x7f", (("\x00", "\x1f"),)),
    "digit": ("", (("0", "9"),)),
    "graph": ("", (("\x21", "\x7e"),)),
    "lower": ("", (("a", "z"),)),
    "print": ("", (("\x20", "\x7e"),)),
    "punct": ("!\"#$%&'()*+,-./:;<=>?@[\\]^_`{|}~", ()),
    "space": (" \t\n\v\f\r", ()),
    "upper": ("", (("A", "Z"),)),
    "xdigit": ("", (("0", "9"), ("a", "f"), ("A", "F"))),
}


class _Fold1(dict):
    """Each character folded on its own, to one character: its case fold
    when that is one character, else its lower case when that is, else
    itself. So a name keeps its length (`ß` stays `ß`, where casefold makes
    it `ss`), which `?` and `[...]` need. Filled as characters are met."""

    def __missing__(self, code: int) -> str:
        c = chr(code)
        f = c.casefold()
        if len(f) != 1:
            f = c.lower()
            if len(f) != 1:
                f = c
        self[code] = f
        return f


_FOLD1 = _Fold1()


def _fold1(text: str) -> str:
    return text.lower() if text.isascii() else text.translate(_FOLD1)


_VARIANTS: dict[str, tuple[str, ...]] = {}


def _variants(c: str) -> tuple[str, ...]:
    """`c` and its other cases, one character each: what `[...]` is asked
    about, so `[A-Z]` holds `q` and `[a-z]` holds `Q`."""
    found = _VARIANTS.get(c)
    if found is None:
        found = tuple(dict.fromkeys(v for v in (c, c.lower(), c.upper(), c.casefold())
                                    if len(v) == 1))
        _VARIANTS[c] = found
    return found


class _Class:
    """A `[...]`: characters and ranges as written, `negate` for `[!...]`.
    It holds a character when any case of it is inside (for `[!...]`: when
    none is), as a regex ignoring case does."""
    __slots__ = ("chars", "ranges", "negate")

    def __init__(self, chars: set[str], ranges: list[tuple[str, str]], negate: bool):
        self.chars = frozenset(chars)
        self.ranges = tuple(ranges)
        self.negate = negate

    def has(self, c: str) -> bool:
        for v in _variants(c):
            if v in self.chars or any(lo <= v <= hi for lo, hi in self.ranges):
                return not self.negate
        return self.negate


_ANY = object()     # ?
_STAR = object()    # *, any run of them


def _tokens(seg: str) -> list:
    """One segment of a gitignore pattern, in its own case, as tokens: a
    one-character string (a literal), `_ANY`, `_STAR` or a `_Class`. `\\`
    escapes; an unclosed `[`, an unknown class, a backwards range or a
    trailing backslash is a pattern this cannot read."""
    out: list = []
    i, n = 0, len(seg)
    while i < n:
        c = seg[i]
        if c == "\\":
            if i + 1 >= n:
                raise _Unusable(f"a trailing backslash in {seg!r}")
            out.append(seg[i + 1])
            i += 2
        elif c == "*":
            while i < n and seg[i] == "*":
                i += 1
            out.append(_STAR)
        elif c == "?":
            out.append(_ANY)
            i += 1
        elif c == "[":
            j = i + 1
            negate = j < n and seg[j] in "!^"
            if negate:
                j += 1
            chars: set[str] = set()
            ranges: list[tuple[str, str]] = []
            prev: str | None = None     # a single character a `-` may follow
            first = True
            while j < n and (seg[j] != "]" or first):
                ch = seg[j]
                if ch == "[" and seg.startswith("[:", j):
                    end = seg.find(":]", j + 2)
                    if end < 0:
                        raise _Unusable(f"an unclosed [: in {seg!r}")
                    cls = seg[j + 2:end]
                    if cls not in _POSIX_CLASSES:
                        raise _Unusable(f"an unknown class [:{cls}:] in {seg!r}")
                    singles, spans = _POSIX_CLASSES[cls]
                    chars.update(singles)
                    ranges.extend(spans)
                    prev = None
                    j = end + 2
                elif ch == "-" and prev is not None and j + 1 < n and seg[j + 1] != "]":
                    if seg[j + 1] == "\\" and j + 2 < n:
                        hi, j = seg[j + 2], j + 3
                    else:
                        hi, j = seg[j + 1], j + 2
                    if hi < prev:
                        raise _Unusable(f"a backwards range {prev}-{hi} in {seg!r}")
                    ranges.append((prev, hi))
                    prev = None
                elif ch == "\\" and j + 1 < n:
                    chars.add(seg[j + 1])
                    prev = seg[j + 1]
                    j += 2
                else:
                    chars.add(ch)
                    prev = ch
                    j += 1
                first = False
            if j >= n:
                raise _Unusable(f"an unclosed [ in {seg!r}")
            out.append(_Class(chars, ranges, negate))
            i = j + 1
        else:
            out.append(c)
            i += 1
    return out


class _Glob:
    """A wildcard segment, matched without a regex and in time linear in the
    name for each piece: the pieces between `*`s are found left to right,
    each at its first place (the classic two-pointer match; leftmost is
    always right, since every piece has a fixed length), the first piece at
    the start and the last at the end. A piece of literals alone is found by
    `str.find`; one with `?` or `[...]` is tried at each place. The clock
    is read before each piece is looked for, and inside the search of one
    with `?` or `[...]`. `fold` folds the literals as the name is folded."""
    __slots__ = ("pieces", "minimum")

    def __init__(self, tokens: list, fold):
        pieces: list = [[]]
        for t in tokens:
            if t is _STAR:
                pieces.append([])
            elif isinstance(t, str):
                pieces[-1].extend(fold(t))
            else:
                pieces[-1].append(t)
        self.pieces = tuple("".join(p) if all(isinstance(x, str) for x in p) else tuple(p)
                            for p in pieces)
        self.minimum = sum(len(p) for p in self.pieces)

    @staticmethod
    def _at(piece, name: str, i: int) -> bool:
        if isinstance(piece, str):
            return name.startswith(piece, i)
        if i < 0 or i + len(piece) > len(name):
            return False
        for k, t in enumerate(piece):
            c = name[i + k]
            if t is _ANY:
                continue
            if isinstance(t, str):
                if c != t:
                    return False
            elif not t.has(c):
                return False
        return True

    def _find(self, piece, name: str, i: int, end: int, deadline: float) -> int:
        if isinstance(piece, str):
            return name.find(piece, i, end)
        for k in range(i, end - len(piece) + 1):
            if (k - i) & 255 == 255:
                _check(deadline)
            if self._at(piece, name, k):
                return k
        return -1

    def match(self, name: str, deadline: float) -> bool:
        pieces = self.pieces
        n = len(name)
        if len(pieces) == 1:
            return n == self.minimum and self._at(pieces[0], name, 0)
        if n < self.minimum:
            return False
        first, last = pieces[0], pieces[-1]
        if not self._at(first, name, 0) or not self._at(last, name, n - len(last)):
            return False
        i, end = len(first), n - len(last)
        for piece in pieces[1:-1]:
            _check(deadline)
            k = self._find(piece, name, i, end, deadline)
            if k < 0:
                return False
            i = k + len(piece)
        return True


#: The three ways a name is matched, in the order of `_Seg.lits`/`globs`
#: and of a part's spellings: case-folded, folded a character at a time,
#: and as written.
_FOLDS = (str.casefold, _fold1, str)


class _Seg:
    """One segment, ready to match a name three ways: the name case-folded
    against the pattern case-folded (`ß` as `ss`); the name folded a
    character at a time against the pattern folded the same way (`ß` stays
    one character for `?`); and the name as written against the pattern as
    written (`K` against `[K]`, which a folded `k` can miss). Any way
    matching is a match. A segment with no wildcard has `lits`, its three
    spellings; one with a wildcard has `globs`. `dup[k]` lists the earlier
    ways that are the same pattern as way k, which is then skipped when the
    name is spelled the same too."""
    __slots__ = ("text", "lits", "globs", "dup")

    def __init__(self, text: str):
        tokens = _tokens(text)
        self.text = text
        if all(isinstance(t, str) for t in tokens):
            plain = "".join(tokens)
            self.lits = tuple(f(plain) for f in _FOLDS)
            self.globs = None
            forms = self.lits
        else:
            self.lits = None
            self.globs = tuple(_Glob(tokens, f) for f in _FOLDS)
            forms = tuple(g.pieces for g in self.globs)
        self.dup = tuple(tuple(j for j in range(k) if forms[j] == forms[k])
                         for k in range(len(forms)))

    def match(self, names: tuple[str, str, str], deadline: float) -> bool:
        """`names` is one part in the three spellings of `_FOLDS`."""
        if self.lits is not None:
            return names[0] == self.lits[0] or names[1] == self.lits[1] \
                or names[2] == self.lits[2]
        for k, g in enumerate(self.globs):
            if any(names[j] == names[k] for j in self.dup[k]):
                continue
            if g.match(names[k], deadline):
                return True
        return False


def _unescape(seg: str) -> str | None:
    """A segment's literal text in its own case, or None if it has a
    wildcard: what to look for on disk."""
    out, i = [], 0
    while i < len(seg):
        c = seg[i]
        if c == "\\" and i + 1 < len(seg):
            out.append(seg[i + 1])
            i += 2
        elif c in "*?[":
            return None
        else:
            out.append(c)
            i += 1
    return "".join(out)


@dataclass(frozen=True, eq=False)
class _Pattern:
    """A compiled pattern. `anchor` is the literal folder it starts at
    (case-folded segments) and `anchor1` the same folded a character at a
    time, or both None for any depth; `segs` the rest, each a `_Seg`, or
    None for `**`. `disk` is the anchor in its own case and `raw` the
    pattern's segments as written, for following links on disk."""
    rule: str
    text: str
    anchor: tuple[str, ...] | None
    anchor1: tuple[str, ...] | None
    segs: tuple
    raw: tuple[str, ...]
    disk: tuple[str, ...] | None


def _split(text: str) -> tuple[str, list[str]]:
    """A pattern's anchor kind ('~', '/' or '') and its segments, `**`
    runs collapsed, `.` and `..` refused."""
    if text == "~" or text.startswith("~/"):
        kind, body = "~", text[1:]
    elif text.startswith("~"):
        raise _Unusable(f"{text!r}: only ~/ is understood, not another account's home")
    elif text.startswith("/"):
        kind, body = "/", text
    else:
        kind, body = "", text
    segs: list[str] = []
    for s in body.split("/"):
        if s and not (s == "**" and segs and segs[-1] == "**"):
            segs.append(s)
    if any(s in (".", "..") for s in segs):
        raise _Unusable(f"{text!r}: . and .. are not understood in a pattern")
    if kind == "" and segs[:1] == ["**"]:
        segs = segs[1:]         # any depth already
    return kind, segs


def _make(rule: str, text: str, anchor: tuple[str, ...] | None,
          raw: list[str]) -> _Pattern:
    segs = tuple(None if s == "**" else _Seg(s) for s in raw)
    if anchor is None:
        return _Pattern(rule, text, None, None, segs, tuple(raw), None)
    return _Pattern(rule, text, tuple(a.casefold() for a in anchor),
                    tuple(_fold1(a) for a in anchor), segs, tuple(raw), tuple(anchor))


def _compile(text: str, rule: str, ctx: _Ctx) -> list[_Pattern]:
    """`text` as patterns: one per home spelling for a `~/` pattern, one
    otherwise. A pattern matches a path when it matches the path or any
    folder above it."""
    kind, segs = _split(text)
    if kind == "~":
        return [_make(rule, text, tuple(h.parts[1:]), segs) for h in ctx.homes()]
    if kind == "/":
        return [_make(rule, text, (), segs)]
    return [_make(rule, text, None, segs)]


def _prefix(segs: tuple, parts: list[tuple[str, str, str]], j0: int,
            deadline: float) -> bool:
    """True when `segs` matches parts[j0:j0+L] for some L: the pattern
    matches the folder parts[:j0+L], and so everything under it. Each part
    comes in the three spellings of `_FOLDS` (`_Seg.match`). Each (segment, part) pair is
    visited once, so this is linear in both."""
    seen: set[tuple[int, int]] = set()
    stack = [(0, j0)]
    n = len(parts)
    while stack:
        k, j = stack.pop()
        if (k, j) in seen:
            continue
        seen.add((k, j))
        if len(seen) & 1023 == 0:
            _check(deadline)
        if k == len(segs):
            return True
        s = segs[k]
        if s is None:
            stack.append((k + 1, j))
            if j < n:
                stack.append((k, j + 1))
        elif j < n and s.match(parts[j], deadline):
            stack.append((k + 1, j + 1))
    return False


def _parse_ignore(raw: str) -> list[str]:
    """The patterns of an ignore file, or _Unusable. gitignore's rules: a
    line starting `#` is a comment, trailing spaces go unless escaped, a
    leading space is part of the pattern. A line starting `!` refuses the
    whole file (it could only remove, which this file may not do). A line
    with leading spaces is kept both as written and without them, escaped,
    so `  #draft` and `  !x` are names, as gitignore reads them."""
    if raw.startswith("﻿"):
        raw = raw[1:]
    if "\0" in raw:
        raise _Unusable("it holds a NUL byte")
    found: list[str] = []
    for number, line in enumerate(raw.splitlines(), 1):
        if line.startswith("#"):
            continue
        # Trailing spaces and tabs go, except one escaped by a backslash.
        end = len(line)
        while end and line[end - 1] in " \t" and not (end >= 2 and line[end - 2] == "\\"):
            end -= 1
        line = line[:end]
        if not line.strip():
            continue
        if line.startswith("!"):
            raise _Unusable(f"line {number} starts with ! ({line!r}); "
                            "this file can only add patterns")
        found.append(line)
        bare = line.lstrip(" \t")
        if bare != line:
            found.append("\\" + bare if bare[:1] in "#!" else bare)
    return found


def _read_bounded(path: str | os.PathLike, cap: int, *,
                  missing_ok: bool = False) -> bytes | None:
    """A file's bytes, read fresh and to the end: never through a link
    (`O_NOFOLLOW`), never blocking on a FIFO (`O_NONBLOCK`, then it must be
    a regular file), at most `cap` bytes (past it: _Unusable, never cut).
    None when it does not exist and `missing_ok`."""
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0) \
        | getattr(os, "O_NONBLOCK", 0)
    try:
        fd = os.open(os.fspath(path), flags)
    except (FileNotFoundError, NotADirectoryError) as e:
        if missing_ok:
            return None
        raise _Unusable(f"it cannot be opened ({e.strerror or e})") from None
    except OSError as e:
        raise _Unusable(f"it cannot be opened ({e.strerror or e})") from None
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise _Unusable("it is not a regular file")
        chunks: list[bytes] = []
        size = 0
        while True:
            chunk = os.read(fd, 65536)
            if not chunk:
                break
            size += len(chunk)
            if size > cap:
                raise _Unusable(f"it is larger than {cap} bytes")
            chunks.append(chunk)
    except OSError as e:
        raise _Unusable(f"it cannot be read ({e.strerror or e})") from None
    finally:
        os.close(fd)
    return b"".join(chunks)


class Approved(str):
    """The path of an ignore file, with the sha256 of the bytes the person
    approved: any others are no list, so everything is refused."""
    sha256 = ""

    def __new__(cls, path: str, sha256: str) -> "Approved":
        out = super().__new__(cls, path)
        out.sha256 = sha256
        return out


def _read_ignore(path: str | os.PathLike) -> list[str]:
    """The ignore file's patterns, read as `_read_bounded` reads, at most
    `IGNORE_FILE_MAX` bytes of UTF-8."""
    data = _read_bounded(path, IGNORE_FILE_MAX)
    if isinstance(path, Approved) and hashlib.sha256(data).hexdigest() != path.sha256:
        raise _Unusable("it is not the list that was approved")
    try:
        return _parse_ignore(data.decode("utf-8"))
    except UnicodeDecodeError:
        raise _Unusable("it is not UTF-8 text") from None


#: The providers the Omarchy account dispatcher keeps registries for.
_PROVIDERS = ("claude", "codex", "grok")


def _read_registry(path: str) -> list[str] | None:
    """The homes an Omarchy account registry names (`""` for the primary
    account, whose home is `~/.<provider>`), or None when there is none.
    One that is there but cannot be read whole and understood is
    _Unusable under `REGISTRY`: it could name a home that then goes
    unprotected. Read as `_read_bounded` reads, at most `REGISTRY_MAX`."""
    def bad(why: str) -> _Unusable:
        return _Unusable(f"the account registry {path} cannot be used: {why}",
                         rule=REGISTRY, pattern=path)
    try:
        data = _read_bounded(path, REGISTRY_MAX, missing_ok=True)
    except _Unusable as e:
        raise bad(str(e)) from None
    if data is None:
        return None
    try:
        registry = json.loads(data.decode("utf-8"))
    except UnicodeDecodeError:
        raise bad("it is not UTF-8 text") from None
    except (ValueError, RecursionError):
        raise bad("it is not JSON") from None
    if not isinstance(registry, dict):
        raise bad("it is not a JSON object")
    accounts = registry.get("accounts")
    if not isinstance(accounts, list):
        raise bad("it has no list of accounts")
    homes = [""]        # the dispatcher adds the primary account if none is
    for account in accounts:
        if not isinstance(account, dict):
            raise bad("an account in it is not an object")
        home = account.get("home")
        if not isinstance(home, str):
            raise bad("an account's home is missing or not text")
        if home and not home.startswith("/"):
            raise bad("an account's home is not an absolute path")
        homes.append(home)
    return homes


def _agent_voice_folders(ctx: _Ctx) -> list[str]:
    """Agent Voice's config, data and runtime folders, wherever XDG puts
    them now, wherever `paths` put them at import, and at the defaults,
    each lexically and resolved."""
    folders: list[str] = []
    for h in ctx.homes():
        folders += [str(h / ".config/agentvoice"), str(h / ".local/share/agentvoice")]
    folders.append(f"/run/user/{os.getuid()}/agentvoice")
    for var in ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_RUNTIME_DIR"):
        folders += [os.path.join(v, "agentvoice") for v in ctx.env(var, AGENT_VOICE)]
    for d in (paths.CONFIG_DIR, paths.DATA_DIR, paths.RUNTIME_DIR):
        folders += ctx.places(str(d), AGENT_VOICE, "Agent Voice's folder")
    out: list[str] = []
    for f in folders:
        f = os.path.normpath(f)
        if f.startswith("/") and f not in out:
            out.append(f)
    return out


def _account_roots(ctx: _Ctx) -> list[str]:
    roots = [os.path.join(s, "omarchy/agents/accounts")
             for s in ctx.env("XDG_STATE_HOME", SIGN_INS)]
    for h in ctx.homes():
        roots.append(str(h / ".local/state/omarchy/agents/accounts"))
    return list(dict.fromkeys(roots))


def _sign_in_folders(ctx: _Ctx) -> list[str]:
    """Folders an agent CLI keeps its sign-in in besides `~/.claude` and
    `~/.codex`: where the environment points them now, the Omarchy account
    dispatcher's pinned homes, and the homes its account registries name
    (each lexically and resolved; the registries' own folder is excluded
    whole, and a registry that cannot be read refuses, `_read_registry`)."""
    out: list[str] = []
    for var in ("CLAUDE_CONFIG_DIR", "CODEX_HOME", "OMARCHY_AGENT_CLAUDE_HOME",
                "OMARCHY_AGENT_CODEX_HOME", "OMARCHY_AGENT_GROK_HOME"):
        out += ctx.env(var, SIGN_INS)
    for root in _account_roots(ctx):
        for provider in _PROVIDERS:
            homes = _read_registry(os.path.join(root, provider + ".json"))
            for home in homes or ():
                if home:
                    out += ctx.places(home, SIGN_INS, "a home the account registry names")
                else:
                    out += [str(h / f".{provider}") for h in ctx.homes()]
    return list(dict.fromkeys(out))


def _literal(path: str) -> str:
    """An absolute folder as a pattern that means exactly that folder."""
    return "/" + "/".join(_escape(s) for s in Path(path).parts[1:])


def _escape(segment: str) -> str:
    return re.sub(r"([\\*?\[\]!#])", r"\\\1", segment)


def builtin_rules(ctx: _Ctx | None = None) -> list[tuple[str, tuple[str, ...]]]:
    """The built-in list as (rule, patterns), the floor aside: `RULES`, each
    `.config` and `.local/share` rule again under the XDG homes set now, the
    moved sign-in folders, and Agent Voice's folders, every configured
    folder both as written (normalised) and where it really is. Folder
    names are escaped, so a `[` in a home folder's name is a `[`. Raises
    _Unusable when a configured folder or a registry cannot be used."""
    if ctx is None:
        ctx = _Ctx(math.inf)
    rules = [(rule, tuple(texts)) for rule, texts in RULES]
    homes: dict[str, list[str]] = {"config": [], "data": []}
    for var, key in (("XDG_CONFIG_HOME", "config"), ("XDG_DATA_HOME", "data")):
        homes[key] += ctx.env(var, HOMES)
    homes["config"] += ctx.places(str(paths.CONFIG_DIR.parent), HOMES, "the config home")
    homes["data"] += ctx.places(str(paths.DATA_DIR.parent), HOMES, "the data home")
    moved: list[tuple[str, tuple[str, ...]]] = []
    for rule, texts in RULES:
        extra = []
        for t in texts:
            for lead, key in (("**/.config/", "config"), ("**/.local/share/", "data")):
                if t.startswith(lead):
                    extra += [_literal(h) + "/" + t[len(lead):] for h in homes[key]]
        if extra:
            moved.append((rule, tuple(dict.fromkeys(extra))))
    signs = []
    for d in _sign_in_folders(ctx):
        signs += [_literal(d) + "/.credentials.json", _literal(d) + "/auth.json"]
    signs += [_literal(r) + "/" for r in _account_roots(ctx)]
    folders = tuple(_literal(f) + "/" for f in _agent_voice_folders(ctx))
    return rules + moved + [(SIGN_INS, tuple(dict.fromkeys(signs))), (AGENT_VOICE, folders)]


def _expand(patterns: list[_Pattern], ctx: _Ctx) -> list[_Pattern]:
    """Each pattern again wherever its fixed part leads through links.

    The fixed part is the anchor and the literal segments after it; an
    any-depth pattern starting with a literal is tried at each home. If
    that folder (or file) is a link, or lies behind one, the pattern is
    spelled again at every hop of the chain and where it ends, with its
    remaining segments, under the same rule. `~/.password-store ->
    ~/sync/pass` then excludes `~/sync/pass/**` as `**/.password-store/`.
    A fixed part that cannot be followed (a loop, a folder that cannot be
    examined) refuses, naming the pattern: dropping it would drop the rule."""
    homes = [tuple(h.parts[1:]) for h in ctx.homes()]
    out: list[_Pattern] = []
    seen: set[tuple] = set()
    for p in patterns:
        _check(ctx.deadline)
        if p.anchor is None:
            if not p.raw or _unescape(p.raw[0]) is None:
                continue
            starts = homes
        else:
            starts = [p.disk]
        for start in starts:
            fixed = list(start)
            k = 0
            while k < len(p.raw) and p.raw[k] is not None and _unescape(p.raw[k]) is not None:
                fixed.append(_unescape(p.raw[k]))
                k += 1
            if not fixed:
                continue
            where = "/" + "/".join(fixed)
            try:
                end, hops = _chain(where, ctx.cache, ctx.deadline)
            except _Unusable as e:
                raise _Unusable(f"{where}, where pattern {p.text} applies, cannot be "
                                f"followed ({e})", rule=p.rule, pattern=p.text) from None
            for spelling in [os.path.normpath(h) for h in hops] + [end]:
                key = (p.rule, p.text, spelling, p.raw[k:])
                if spelling == where or key in seen:
                    continue
                seen.add(key)
                out.append(_make(p.rule, p.text, tuple(Path(spelling).parts[1:]),
                                 list(p.raw[k:])))
    return out


class _Matcher:
    """The built-in list and one reading of the ignore file, compiled. One
    per call, so the ignore file is never older than the call."""

    def __init__(self, ignore_file: str | os.PathLike | None, deadline: float):
        ctx = _Ctx(deadline)
        self.cache = ctx.cache
        self.deadline = deadline
        patterns: list[_Pattern] = []
        # The built-in list first and unconditionally: the ignore file is
        # read after it and only appended to it.
        for rule, texts in builtin_rules(ctx):
            for t in texts:
                patterns += _compile(t, rule, ctx)
        if ignore_file is not None:
            if not os.fspath(ignore_file):
                raise _Unusable("no file was named")
            for t in _read_ignore(ignore_file):
                patterns += _compile(t, IGNORE_FILE, ctx)
        patterns += _expand(patterns, ctx)
        self.patterns = patterns
        # Sorted for speed only; every pattern is still tried. Each index is
        # keyed by both foldings of its name. Anchored patterns by the first
        # segment of their fixed start (the anchor's, or a literal first
        # segment at the root); any-depth patterns whose first segment is a
        # plain name by that name; the rest are tried whenever any part of
        # the path could match their first segment (`_could_start`).
        self.anchored_by: dict[str, list[_Pattern]] = {}
        self.anchored_any: list[_Pattern] = []
        self.everywhere: list[_Pattern] = []
        self.by_name: dict[str, list[_Pattern]] = {}
        self.wild: list[_Pattern] = []
        for p in patterns:
            if p.anchor is not None:
                if p.anchor:
                    keys = (p.anchor[0], p.anchor1[0], p.disk[0])
                elif p.segs and p.segs[0] is not None and p.segs[0].lits is not None:
                    keys = p.segs[0].lits
                else:
                    self.anchored_any.append(p)
                    continue
                for key in dict.fromkeys(keys):
                    self.anchored_by.setdefault(key, []).append(p)
            elif not p.segs:
                self.everywhere.append(p)
            elif p.segs[0].lits is not None:
                for key in dict.fromkeys(p.segs[0].lits):
                    self.by_name.setdefault(key, []).append(p)
            else:
                self.wild.append(p)
        # What a part must look like to start a wild pattern, per folding: a
        # fixed beginning, a fixed end, or (for the rest) the segment itself.
        ways = len(_FOLDS)
        self.starts: list[tuple[str, ...]] = [()] * ways
        self.ends: list[tuple[str, ...]] = [()] * ways
        self.generic: list[list[_Glob]] = [[] for _ in range(ways)]
        self.always = False
        for p in self.wild:
            for way, g in enumerate(p.segs[0].globs):
                first, last = g.pieces[0], g.pieces[-1]
                if len(g.pieces) > 1 and isinstance(first, str) and first:
                    self.starts[way] += (first,)
                elif len(g.pieces) > 1 and isinstance(last, str) and last:
                    self.ends[way] += (last,)
                elif len(g.pieces) > 1 and first == "" and last == "":
                    self.always = True
                else:
                    self.generic[way].append(g)
        # The floor, read from the hook itself at each call so the two
        # cannot drift. If it cannot be loaded, nothing is allowed.
        import permission_hook
        self.hook = permission_hook
        self.secrets = tuple((f, f.casefold()) for f in permission_hook.SECRETS)
        self.names = {n.casefold(): n for n in permission_hook.SECRET_NAMES}
        self.suffixes = {s.casefold() for s in permission_hook.SECRET_SUFFIXES}
        self.private: list[tuple[str, str]] = []
        for base in (permission_hook.RUNTIME_DIR / "crew", permission_hook.PENDING):
            spellings = {os.path.normpath(str(base))}
            try:
                end, hops = _chain(os.path.normpath(str(base)), self.cache, deadline)
            except _Unusable as e:
                raise _Unusable(f"{base} cannot be followed ({e})",
                                rule=FLOOR, pattern=str(base)) from None
            spellings |= {end} | {os.path.normpath(h) for h in hops}
            for s in spellings:
                self.private.append((s.casefold().rstrip("/"), str(base)))

    def match(self, spelling: str) -> tuple[str, str] | None:
        """(rule, pattern) for an absolute path spelled one way, or None:
        the rules, then the hook's lists."""
        return self.rules(spelling) or self._floor(spelling)

    def _could_start(self, spelled: list[list[str]]) -> bool:
        """Whether any part, in any of its three spellings, could match the
        first segment of a wild pattern. Never False when one does: a fixed
        beginning or end is necessary for the match, and the rest are
        matched outright."""
        if self.always:
            return True
        for way, parts in enumerate(spelled):
            if any(spelled[j] == parts and self.starts[j] == self.starts[way]
                   and self.ends[j] == self.ends[way] and not self.generic[way]
                   for j in range(way)):
                continue
            starts, ends, generic = self.starts[way], self.ends[way], self.generic[way]
            for part in parts:
                if (starts and part.startswith(starts)) or (ends and part.endswith(ends)):
                    return True
                for g in generic:
                    if g.match(part, self.deadline):
                        return True
        return False

    def rules(self, spelling: str) -> tuple[str, str] | None:
        """(rule, pattern) from the built-in rules and the ignore file. Each
        part is matched three ways (`_Seg`)."""
        _check(self.deadline)
        raw = [s for s in spelling.split("/") if s]
        folded = [s.casefold() for s in raw]
        one = [_fold1(s) for s in raw]
        parts = list(zip(folded, one, raw))
        for p in self.everywhere:
            return p.rule, p.text
        head: list[_Pattern] = []
        if raw:
            for key in dict.fromkeys(parts[0]):
                head += self.anchored_by.get(key, [])
        for p in dict.fromkeys(self.anchored_any + head):
            n = len(p.anchor)
            if (tuple(folded[:n]) == p.anchor or tuple(one[:n]) == p.anchor1
                    or tuple(raw[:n]) == p.disk) \
                    and _prefix(p.segs, parts, n, self.deadline):
                return p.rule, p.text
        candidates: list[_Pattern] = []
        for name in dict.fromkeys(folded + one + raw):
            candidates += self.by_name.get(name, [])
        if self.wild and self._could_start([folded, one, raw]):
            candidates += self.wild
        for p in dict.fromkeys(candidates):
            # Any depth: a leading ** run, matched once over the whole path.
            if _prefix((None,) + p.segs, parts, 0, self.deadline):
                return p.rule, p.text
        return None

    def _floor(self, spelling: str) -> tuple[str, str] | None:
        """permission_hook._is_secret's own lists, read from it, matched
        without regard to case on this spelling: a fragment anywhere, a
        name, a suffix, a name starting .env, the crew and pending folders.
        `_is_secret` itself is asked once per path, in `_judge_one`."""
        text = spelling.casefold().rstrip("/") + "/"
        name = spelling.rstrip("/").rsplit("/", 1)[-1]
        for frag, folded in self.secrets:
            if folded in text:
                return FLOOR, frag
        if name.casefold() in self.names:
            return FLOOR, self.names[name.casefold()]
        suffix = Path(name).suffix.casefold() if name else ""
        if suffix and suffix in self.suffixes:
            return FLOOR, "*" + suffix
        if name.casefold().startswith(".env"):
            return FLOOR, ".env*"
        for folded, shown in self.private:
            if text.startswith(folded + "/"):
                return FLOOR, shown + "/"
        return None


def _spellings(path: str, cwd: str, cache: dict,
               deadline: float) -> tuple[list[str], list[str]]:
    """Every spelling of `path` to judge, and where it ends: as written
    (absolute), lexically normalised, each hop of its link chain (and that
    normalised), and the end. Followed both as written, the way the kernel
    does, and normalised first, the way Claude Code does before it opens a
    file: `link/../name` can end in two places, and both are judged."""
    p = os.path.expanduser(path)
    if not p.startswith("/"):
        p = os.path.join(cwd, p)
    if p.startswith("~"):
        raise _Unusable(f"{path!r} names another account's home")
    p = "/" + p.lstrip("/")
    ends: list[str] = []
    hops: list[str] = []
    for form in dict.fromkeys((p, os.path.normpath(p))):
        end, passed = _chain(form, cache, deadline)
        hops += passed
        if end not in ends:
            ends.append(end)
    out: list[str] = []
    for s in [p, os.path.normpath(p)] + [x for h in hops for x in (h, os.path.normpath(h))] \
            + ends:
        s = s.rstrip("/") or "/"
        if s not in out:
            out.append(s)
    return out, ends


def _cwd(cwd: str | os.PathLike | None) -> str:
    if cwd is None:
        cwd = os.getcwd()
    cwd = os.fspath(cwd)
    if not cwd.startswith("/"):
        raise _Unusable("the working folder is not an absolute path")
    return cwd


def _matcher_or_refusal(ignore_file, deadline: float) -> _Matcher | Verdict:
    try:
        return _Matcher(ignore_file, deadline)
    except _Unusable as e:
        if e.rule is None or e.rule == IGNORE_FILE:
            return _refuse(IGNORE_FILE,
                           f"Refused: the excluded-paths list cannot be used ({e}), so "
                           "nothing is read until it is fixed.", pattern=e.pattern)
        if e.rule == REGISTRY:
            return _refuse(REGISTRY,
                           f"Refused: {e}, so the sign-in folders it may name cannot be "
                           "protected. Nothing is read until it is fixed or removed.",
                           pattern=e.pattern)
        return _refuse(e.rule,
                       f"Refused: {_rule_words(e.rule)} cannot be applied ({e}), so nothing "
                       "is read until that is fixed.", pattern=e.pattern)
    except _Late:
        return _refuse("too-slow", "Refused: the excluded-paths list took too long to "
                                   "prepare. Nothing was read.")
    except Exception as e:  # noqa: BLE001 -- any failure is a refusal
        return _refuse("error", f"Refused: the excluded-paths check failed ({type(e).__name__}).")


def _rule_words(rule: str) -> str:
    if rule == IGNORE_FILE:
        return "this agent's ignore file"
    if rule == FLOOR:
        return "the built-in rule for secrets"
    return f"the built-in rule {rule}"


def _judge_one(m: _Matcher, path, cwd: str, *, named: bool = True) -> Verdict:
    """`path` in every spelling: the rules, then the hook's lists, then
    `_is_secret` itself, then whether the file has another name. `named` is
    a path the caller gave, named in the reason; otherwise a listed file,
    which is not."""
    if not isinstance(path, str) or not path:
        return _refuse("input", "Refused: no plain path was given, so it cannot be checked.")
    if "\0" in path:
        return _refuse("input", "Refused: the path holds a NUL byte.")
    try:
        spellings, ends = _spellings(path, cwd, m.cache, m.deadline)
    except _Unusable as e:
        if named:
            return _refuse("input", f"Refused: {e}.")
        # A file a search would read: its path is what is kept back, so it
        # goes in the record only (E3b fix round 1).
        return _refuse("input", "Refused: a file this would read cannot be examined, so what "
                                "it would read cannot be checked. Nothing was searched; search "
                                "a smaller folder, or one whose files can all be read.",
                       pattern="a file that can be examined", record=str(e))

    def refusal(rule: str, pattern: str, where: str) -> Verdict:
        if named:
            reason = (f"Refused: {path}, as written or at a link it passes through, is "
                      f"excluded by {_rule_words(rule)} (pattern {pattern}). Nothing was read.")
        else:
            reason = (f"Refused: this would read or list a path excluded by "
                      f"{_rule_words(rule)} (pattern {pattern}). Nothing was searched; "
                      "search a folder that does not hold it, or narrow the pattern.")
        return _refuse(rule, reason, pattern=pattern, path=where)

    # Every spelling against the named rules first, then against the floor,
    # so a refusal names the most telling rule there is.
    for s in spellings:
        hit = m.rules(s)
        if hit:
            return refusal(*hit, s)
    for s in spellings:
        hit = m._floor(s)
        if hit:
            return refusal(*hit, s)
    if m.hook._is_secret(spellings[0]):
        return refusal(FLOOR, "permission_hook._is_secret", ends[0])
    for end in ends:
        try:
            st = os.stat(end)
        except (FileNotFoundError, NotADirectoryError):
            continue
        except OSError as e:
            return _refuse("input", f"Refused: {path if named else 'a file it would read'} cannot "
                                    f"be examined ({e.strerror or e}).")
        if stat.S_ISREG(st.st_mode) and st.st_nlink > 1:
            where = path if named else "a file it would read"
            return _refuse(HARD_LINK,
                           f"Refused: {where} has {st.st_nlink} names (a hard link), so it may be "
                           "an excluded file under another name. Nothing was read.",
                           pattern="more than one name", path=end)
    return _allowed(m.deadline)


def _guarded(fn, *args) -> Verdict:
    try:
        return fn(*args)
    except _Late:
        return _refuse("too-slow", "Refused: checking this against the excluded paths took "
                                   "too long. Nothing was read; ask for less.")
    except _Unusable as e:
        return _refuse("input", f"Refused: {e}.")
    except Exception as e:  # noqa: BLE001
        return _refuse("error", f"Refused: the excluded-paths check failed ({type(e).__name__}).")


# --- public: one path ---------------------------------------------------------

def judge_path(path, ignore_file: str | os.PathLike | None = None,
               cwd: str | os.PathLike | None = None) -> Verdict:
    """Allowed, or refused with the rule and pattern that matched `path` in
    any spelling. `ignore_file` is the manifest's ignore file, None when it
    names none (the built-in list still applies); it is read now."""
    return _guarded(_path, path, ignore_file, cwd)


def _path(path, ignore_file, cwd) -> Verdict:
    deadline = time.monotonic() + PATH_BUDGET_S
    try:
        here = _cwd(cwd)
    except OSError:
        return _refuse("input", "Refused: the working folder cannot be found.")
    m = _matcher_or_refusal(ignore_file, deadline)
    if isinstance(m, Verdict):
        return m
    return _judge_one(m, path, here)


def checker(ignore_file: str | os.PathLike | None = None, cwd: str | os.PathLike | None = None):
    """judge_path for many paths: a function of one path that gives its
    Verdict. The lists, and the links it meets, are read once, as this is
    called; make a new one for each answer or batch. Each path has a
    deadline of its own, and what cannot be judged is refused."""
    try:
        here = _cwd(cwd)
        m = _matcher_or_refusal(ignore_file, time.monotonic() + PATH_BUDGET_S)
    except (OSError, _Unusable):
        m = _refuse("input", "Refused: the working folder cannot be found.")
    if isinstance(m, Verdict):
        return lambda path: m

    def one(path) -> Verdict:
        m.deadline = time.monotonic() + PATH_BUDGET_S
        return _guarded(_judge_one, m, path, here)
    return one


# --- listing through ripgrep --------------------------------------------------

def _too_large(root: str) -> Verdict:
    return _refuse("too-large",
                   f"Refused: what this would read under {root} is too large to check "
                   f"(over {FILE_CAP} files or {BUDGET_S:g} seconds). Nothing was searched; "
                   "search a smaller folder.")


def _rg_files(root: str, extra: list[str], deadline: float) -> list[str] | Verdict:
    """The files `rg --files --hidden` lists under `root` with `extra` flags,
    spelled under `root`, or a refusal: ripgrep missing, any error under
    the root (a loop, a broken link, a folder it cannot read), past the cap
    or the budget. ripgrep's first complaint goes in the refusal's
    `record` only, never its reason: it can name the very file kept back.

    Run from inside the root with `.` as its target, the way the tool runs
    it: a glob holding a `/` (`deep/*`) is matched against the path ripgrep
    prints, and from an absolute target it matches nothing. A root that is
    a file is listed from its folder. NUL-separated, so a name holding a
    newline is one name."""
    if os.path.isdir(root):
        here, target = root, "."
    else:
        here, target = os.path.dirname(root) or "/", os.path.basename(root) or "."

    def cannot(why: str) -> Verdict:
        return _refuse("listing",
                       f"Refused: the listing under {root} could not be completed, so "
                       "what this would read cannot be checked. Nothing was searched; "
                       "search a smaller folder, or one whose files can all be read.",
                       pattern="a complete listing", record=why)
    if not os.path.isdir(here):
        return cannot("no such folder")
    argv = ["rg", "--files", "--null", "--no-config", "--hidden", *extra, "--", target]
    env = {k: v for k, v in os.environ.items() if k != "RIPGREP_CONFIG_PATH"}
    try:
        proc = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                stdin=subprocess.DEVNULL, env=env, cwd=here)
    except OSError as e:
        if e.filename == here or not isinstance(e, FileNotFoundError):
            return cannot(e.strerror or str(e))
        return _refuse("no-ripgrep",
                       "Refused: ripgrep (rg) is not installed, so what this would read "
                       "cannot be checked. Nothing was searched; read a file by name instead.")
    import selectors
    sel = selectors.DefaultSelector()
    buf = bytearray()
    err = bytearray()
    count = 0
    try:
        sel.register(proc.stdout, selectors.EVENT_READ, "out")
        sel.register(proc.stderr, selectors.EVENT_READ, "err")
        open_streams = 2
        while open_streams:
            left = deadline - time.monotonic()
            if left <= 0:
                return _too_large(root)
            for key, _ in sel.select(timeout=left):
                chunk = os.read(key.fileobj.fileno(), 1 << 16)
                if not chunk:
                    sel.unregister(key.fileobj)
                    open_streams -= 1
                elif key.data == "out":
                    buf += chunk
                    count += chunk.count(b"\0")
                    if count > FILE_CAP:
                        return _too_large(root)
                elif len(err) < STDERR_MAX:
                    err += chunk
        try:
            code = proc.wait(timeout=max(deadline - time.monotonic(), 0.05))
        except subprocess.TimeoutExpired:
            return _too_large(root)
    finally:
        sel.close()
        if proc.poll() is None:
            proc.kill()
            proc.wait()
        proc.stdout.close()
        proc.stderr.close()
    complaint = next((ln.strip() for ln in err.decode("utf-8", "replace").splitlines()
                      if ln.strip()), "")
    if code == 1 and not buf and not complaint:
        return []
    if code != 0 or complaint:
        return cannot(complaint[:300] or f"exit {code}")
    names = bytes(buf).split(b"\0")
    if names and names[-1] == b"":
        names.pop()
    out = []
    for raw in names:
        name = os.fsdecode(raw)
        while name.startswith("./"):
            name = name[2:]
        out.append(os.path.join(here, name))
    return out


def _listing(root: str, extra: list[str], deadline: float) -> list[str] | Verdict:
    """Every file the tool could read or list under `root`, and every file
    reached through a link under it as well, or a refusal.

    Two listings: the tool's own (ripgrep follows no link inside the tree,
    and neither does the tool), and one with `--follow`, so a link in the
    folder that leads to an excluded file or folder is refused even though
    today's tool would not read through it: a newer one might, and a refusal
    costs less. Either one ending in an error refuses."""
    files = _rg_files(root, extra, deadline)
    if isinstance(files, Verdict):
        return files
    followed = _rg_files(root, extra + ["--follow"], deadline)
    if isinstance(followed, Verdict):
        return followed
    union = set(files) | set(followed)
    if len(union) > FILE_CAP:
        return _too_large(root)
    return sorted(union)


def _judge_listing(m: _Matcher, root: str, extra: list[str], cwd: str,
                   deadline: float) -> Verdict:
    """Every file `_listing` names, judged in every spelling; the first
    excluded one refuses the whole search."""
    files = _listing(root, extra, deadline)
    if isinstance(files, Verdict):
        return files
    m.deadline = deadline
    for f in files:
        if time.monotonic() > deadline:
            return _too_large(root)
        v = _judge_one(m, f, cwd, named=False)
        if not v.allowed:
            return v
    return _allowed(deadline)


def _absolute(path: str, cwd: str) -> str:
    p = os.path.expanduser(path)
    if p.startswith("~"):
        raise _Unusable(f"{path!r} names another account's home")
    return p if p.startswith("/") else os.path.join(cwd, p)


def _readings(path: str) -> list[str]:
    """The absolute `path` as written and, when it holds a `..`, with that
    taken out of the text first (see _spellings)."""
    return [path, os.path.normpath(path)] if ".." in path.split("/") else [path]


def _roots(path: str) -> list[str]:
    """_readings, for a search: one that leads to the same folder is listed
    once."""
    return list({os.path.realpath(r): r for r in reversed(_readings(path))}.values())[::-1]


# --- public: searches ---------------------------------------------------------

def judge_content_search(tool_input, ignore_file: str | os.PathLike | None = None,
                         cwd: str | os.PathLike | None = None) -> Verdict:
    """A content search (`Grep`): its root in every spelling, then every file
    under it, ignore files or not. Refused whole if any is excluded, and
    refused when that cannot be told."""
    return _guarded(_content_search, tool_input, ignore_file, cwd, None)


def _content_search(tool_input, ignore_file, cwd, m) -> Verdict:
    start = time.monotonic()
    if not isinstance(tool_input, dict):
        return _refuse("input", "Refused: the search's input is not an object.")
    try:
        here = _cwd(cwd)
    except OSError as e:
        return _refuse("input", f"Refused: the working folder cannot be used ({e}).")
    root = tool_input.get("path", here)
    if not isinstance(root, str) or not root:
        return _refuse("input", "Refused: the search's path is not a plain path.")
    for key in ("glob", "type"):
        if tool_input.get(key) is not None and not isinstance(tool_input.get(key), str):
            return _refuse("input", f"Refused: the search's {key} is not plain text.")
    if m is None:
        m = _matcher_or_refusal(ignore_file, start + PATH_BUDGET_S)
        if isinstance(m, Verdict):
            return m
    m.deadline = start + PATH_BUDGET_S
    v = _judge_one(m, root, here)
    if not v.allowed:
        return v
    for r in _roots(_absolute(root, here)):
        v = _judge_listing(m, r, ["--no-ignore"], here, start + BUDGET_S)
        if not v.allowed:
            return v
    return v


_GLOB_CHARS = re.compile(r"[*?\[{]")


def glob_roots(pattern: str, path, cwd: str) -> tuple[str, list[str]]:
    """Where a `Glob` lists and the pattern variants it lists with, the way
    Claude Code 2.1.337 splits them: a pattern starting at `/` (or `~/`) is
    cut before the first segment holding `*`, `?`, `[` or `{`, and that
    folder is the root; a pattern with none of those is its own folder and
    name. Otherwise the root is `path`, or the working folder. A `..`
    segment, `~` naming another account, or a pattern starting `!` (a
    negation, which ignoring case would narrow) is _Unusable."""
    if not isinstance(pattern, str) or not pattern:
        raise _Unusable("the glob has no pattern")
    if path is not None and (not isinstance(path, str) or not path):
        raise _Unusable("the glob's path is not a plain path")
    pat = pattern
    if pat == "~" or pat.startswith("~/"):
        pat = os.path.expanduser(pat)
    elif pat.startswith("~"):
        raise _Unusable(f"{pattern!r} names another account's home")
    if pat.startswith("/"):
        found = _GLOB_CHARS.search(pat)
        if found is None:
            root, rel = os.path.dirname(pat) or "/", os.path.basename(pat)
        else:
            head = pat[:found.start()]
            cut = head.rfind("/")
            root, rel = head[:cut] or "/", pat[cut + 1:]
    else:
        root = _absolute(path, cwd) if path is not None else cwd
        rel = pat
    if ".." in rel.split("/"):
        raise _Unusable(f"{pattern!r} climbs out with .., which cannot be judged; "
                        "give the folder as the path instead")
    variants = [rel]
    bare = rel
    while bare.startswith("./"):
        bare = bare[2:]
    if bare != rel:
        variants.append(bare)
    if not pat.startswith("/"):
        for v in list(variants):
            variants += [s for s in _repeated_folder_variants(v, root) if s not in variants]
    if any(v.startswith("!") for v in variants):
        raise _Unusable(f"{pattern!r} is a negation, which cannot be judged; "
                        "name what to list instead")
    return root, [v for v in variants if v]


#: What Claude Code 2.1.337's vVn counts as a wildcard in a leading segment.
_GLOB_SEGMENT = re.compile(r"[*?\[\]{}!]")


def _repeated_folder_variants(rel: str, root: str) -> list[str]:
    """The root-anchored patterns Claude Code 2.1.337's Glob may search
    instead of `rel` (EVn calling vVn in the bundle): when the leading
    literal segments of a relative pattern repeat the end of the search
    folder (`mixed/.env` searched in .../mixed), and those folders do not
    exist under it, it drops them and searches `/.env` from the folder.

    Wider than the tool, never narrower: every number of repeated segments
    that matches (the tool takes the longest), whether or not the folders
    exist (the tool rewrites only when they do not), compared ignoring case
    (the tool compares exactly), against the folder as written and where it
    leads. Over-refusing is the safe direction (E3b fix round 1)."""
    segs = rel.split("/")
    g = 0
    while g < len(segs) - 1 and segs[g] != "" and not _GLOB_SEGMENT.search(segs[g]):
        g += 1
    if g == 0:
        return []
    spellings = [root]
    try:
        spellings.append(os.path.realpath(root))
    except (OSError, ValueError):
        pass
    out: list[str] = []
    for spelling in dict.fromkeys(spellings):
        tail = [p.casefold() for p in re.split(r"[\\/]+", spelling) if p]
        for y in range(g, 0, -1):
            if len(tail) >= y and [s.casefold() for s in segs[:y]] == tail[-y:]:
                v = "/" + "/".join(segs[y:])
                if v not in out:
                    out.append(v)
    return out


def glob_flags(variants: list[str]) -> list[str]:
    """ripgrep's flags for a Glob's listing: hidden files are always listed
    (`_rg_files`), ignore files never consulted, and each pattern variant
    given both as the tool gives it and ignoring case, so the listing holds
    whatever either matches."""
    extra = ["--no-ignore"]
    for v in variants:
        extra += ["--glob", v, "--iglob", v]
    return extra


def judge_glob(tool_input, ignore_file: str | os.PathLike | None = None,
               cwd: str | os.PathLike | None = None) -> Verdict:
    """A listing (`Glob`): its root in every spelling, then every file
    `glob_flags` lists. Refused whole if any is excluded, and refused when
    that cannot be told."""
    return _guarded(_glob, tool_input, ignore_file, cwd, None)


def _glob(tool_input, ignore_file, cwd, m) -> Verdict:
    start = time.monotonic()
    if not isinstance(tool_input, dict):
        return _refuse("input", "Refused: the listing's input is not an object.")
    try:
        here = _cwd(cwd)
        root, variants = glob_roots(tool_input.get("pattern"), tool_input.get("path"), here)
    except _Unusable as e:
        return _refuse("input", f"Refused: {e}.")
    except OSError as e:
        return _refuse("input", f"Refused: the working folder cannot be used ({e}).")
    if m is None:
        m = _matcher_or_refusal(ignore_file, start + PATH_BUDGET_S)
        if isinstance(m, Verdict):
            return m
    m.deadline = start + PATH_BUDGET_S
    for r in dict.fromkeys([root, tool_input.get("path") or root]):
        v = _judge_one(m, r, here)
        if not v.allowed:
            return v
    for r in _readings(root)[1:]:
        variants += [v for v in glob_roots(tool_input["pattern"], r, here)[1] if v not in variants]
    for r in _roots(root):
        v = _judge_listing(m, r, glob_flags(variants), here, start + BUDGET_S)
        if not v.allowed:
            return v
    return v


# --- public: any tool ---------------------------------------------------------

def _edit_target(tool_name: str, tool_input: dict) -> str:
    """permission_hook._edit_target's rule: the tool's own field, a string,
    and no second path field naming something else. "" when not plain."""
    own = "notebook_path" if tool_name == "NotebookEdit" else "file_path"
    other = "file_path" if own == "notebook_path" else "notebook_path"
    target = tool_input.get(own)
    if not isinstance(target, str) or not target:
        return ""
    second = tool_input.get(other)
    if second is not None and second != target:
        return ""
    return target


#: The edits Claude Code answers with "Did you mean ...?" when the file is
#: not there. Write is not one: it creates the file.
SUGGESTING_EDITS = frozenset({"Edit", "MultiEdit", "NotebookEdit"})
#: V2t: a macOS screenshot's name, whose space before AM/PM the tool
#: respells (an ordinary space for U+202F and back) when the file is not there.
_SCREENSHOT = re.compile(r"^(.+)([ \u202F])(AM|PM)(\.png)$")


def _node_extname(name: str) -> str:
    """Node's path.extname (posix) of a bare file name, rule for rule: the
    last `.` and what follows it, except that a name whose only dots lead
    it has none (`.bashrc`), and neither has `..`; `..draft` has `.draft`,
    `...` has `.`. The table in the tests is checked against node itself
    (E3b fix round 2)."""
    start_dot, pre_dot = -1, 0
    for i in range(len(name) - 1, -1, -1):
        if name[i] == ".":
            if start_dot == -1:
                start_dot = i
            elif pre_dot != 1:
                pre_dot = 1
        elif start_dot != -1:
            pre_dot = -1
    if start_dot == -1 or pre_dot == 0 \
            or (pre_dot == 1 and start_dot == len(name) - 1 and start_dot == 1):
        return ""
    return name[start_dot:]


def _node_stems(name: str) -> set[str]:
    """A name without its extension: Node's path.basename(n, extname(n)),
    which is what qwt compares, and Python's splitext as well (wider)."""
    ext = _node_extname(name)
    return {s for s in (name[:len(name) - len(ext)] if ext else name,
                        os.path.splitext(name)[0]) if s}


def _not_there(folder: str) -> bool:
    """True only when `folder`, or a folder above it, is confirmed absent."""
    try:
        os.lstat(folder)
    except (FileNotFoundError, NotADirectoryError):
        return True
    except OSError:
        return False
    return False


def _suggested(path: str, cwd: str, deadline: float, respell: bool) -> list[str] | Verdict:
    """What Claude Code 2.1.337 names, or reads instead, when the file a
    Read or an Edit names does not exist; [] when it exists.

    - findSimilarFile (qwt): an entry of the same folder with the same stem
      and a short extension. Wider here: every entry whose name is the stem
      or the stem followed by a `.`, for each way the stem can be read.
    - TKe: for a path under the working folder's parent but not under the
      working folder, the same relative path under the working folder.
      Judged whether or not it exists (the tool names it only when it
      does).
    - V2t (a Read, `respell`): the screenshot name with its other space
      before AM/PM, which the tool reads instead.
    A folder that cannot be listed refuses, whatever the error (EIO, EACCES,
    ENOMEM, ...): the tool's own listing, a moment later, may work and name
    an excluded file, and refusing a read of a file that does not exist
    costs nothing (E3b fix round 2). The one exception is a folder that is
    not there, confirmed by a second look (lstat): nothing in it can be
    named, and the tool's listing fails the same way. One past FILE_CAP
    entries refuses too."""
    if os.path.exists(path):
        return []
    out: list[str] = []
    folder, name = os.path.split(path)
    stems = _node_stems(name)
    try:
        with os.scandir(folder or "/") as entries:
            for k, entry in enumerate(entries):
                if k & 255 == 255:
                    _check(deadline)
                if k > FILE_CAP:
                    return _refuse("too-large", f"Refused: {path} does not exist, and the folder "
                                                "it would be in is too large to check for what "
                                                "the tool would name instead. Nothing was read.")
                n = entry.name
                if n != name and any(n == s or n.startswith(s + ".") for s in stems):
                    out.append(os.path.join(folder, n))
    except OSError as e:
        if isinstance(e, (FileNotFoundError, NotADirectoryError)) and _not_there(folder or "/"):
            pass
        else:
            return _refuse("input", f"Refused: {path} does not exist, and the folder it would be "
                                    "in cannot be listed, so what Claude Code would name "
                                    "instead cannot be checked. Nothing was read.",
                           pattern="a folder that can be listed",
                           record=f"{folder or '/'}: {type(e).__name__} {e.errno}")
    parent = os.path.dirname(cwd.rstrip("/")) or "/"
    try:
        real = os.path.join(os.path.realpath(folder or "/"), name)
    except (OSError, ValueError):
        real = path
    for a in dict.fromkeys([os.path.normpath(path), real]):
        start = parent if parent == "/" else parent + "/"
        if a.startswith(start) and not a.startswith(cwd.rstrip("/") + "/") \
                and a != cwd.rstrip("/"):
            out.append(os.path.join(cwd, os.path.relpath(a, parent)))
    found = _SCREENSHOT.match(name) if respell else None
    if found:
        other = "\u202f" if found.group(2) == " " else " "
        out.append(os.path.join(folder, f"{found.group(1)}{other}{found.group(3)}{found.group(4)}"))
    return list(dict.fromkeys(out))


def _judge_suggestions(m: _Matcher, tool_name: str, target: str, cwd: str) -> Verdict:
    """For a Read or an Edit of a file that does not exist: refused when
    anything the tool would name or read instead is excluded, without
    naming it (E3b fix round 1)."""
    deadline = time.monotonic() + PATH_BUDGET_S
    m.deadline = deadline
    found: list[str] = []
    for path in _readings(_absolute(target, cwd)):
        more = _suggested(path, cwd, deadline, tool_name in READ_TOOLS)
        if isinstance(more, Verdict):
            return more
        found += more
    for f in found:
        v = _judge_one(m, f, cwd, named=False)
        if not v.allowed:
            return _refuse(v.rule, f"Refused: {target} does not exist, and Claude Code would "
                                   f"answer by naming or reading a file beside it that is "
                                   f"excluded by {_rule_words(v.rule)} (pattern {v.pattern}). "
                                   "Nothing was read.", pattern=v.pattern, path=v.path,
                           record=v.record)
    return _allowed(deadline)


def judge(tool_name, tool_input, ignore_file: str | os.PathLike | None = None,
          cwd: str | os.PathLike | None = None) -> Verdict:
    """The exclusions answer for one tool call by an application agent whose
    manifest has `excludedPaths`. A tool not in `JUDGED_TOOLS` is refused,
    and so is every call while the ignore file cannot be used.

    `ignore_file` is the manifest's ignore file, or None when it names none;
    `cwd` is the folder the tool resolves a relative path against (the
    agent's working folder; by default this process's, which for the hook
    is the one the CLI started it in). Only the exclusions question is
    answered: levels, cards, callers, declared changes and which skill or
    notes a call may name are the hook's other checks."""
    return _guarded(_judge, tool_name, tool_input, ignore_file, cwd)


def _judge(tool_name, tool_input, ignore_file, cwd) -> Verdict:
    start = time.monotonic()
    if not isinstance(tool_name, str) or tool_name not in JUDGED_TOOLS:
        return _refuse("tool", f"Refused: {str(tool_name)[:80]} cannot be checked against "
                               "excluded paths, so an agent with excluded paths may not use it.")
    if not isinstance(tool_input, dict):
        return _refuse("input", "Refused: the tool's input is not an object.")
    # The list first, for every tool: an ignore file that cannot be used
    # refuses a call with no path too.
    m = _matcher_or_refusal(ignore_file, start + PATH_BUDGET_S)
    if isinstance(m, Verdict):
        return m
    if tool_name in CONTENT_SEARCH:
        return _content_search(tool_input, ignore_file, cwd, m)
    if tool_name in LISTING:
        return _glob(tool_input, ignore_file, cwd, m)
    if tool_name in NO_PATH_TOOLS or tool_name == "WebSearch":
        return _allowed(start + PATH_BUDGET_S)
    if tool_name == "WebFetch":
        url = tool_input.get("url")
        if not isinstance(url, str) or not re.match(r"https?://", url, re.IGNORECASE):
            return _refuse("input", "Refused: only an http or https address can be fetched "
                                    "by an agent with excluded paths.")
        return _allowed(start + PATH_BUDGET_S)
    if tool_name in EDIT_TOOLS:
        target = _edit_target(tool_name, tool_input)
        if not target:
            return _refuse("input", "Refused: the edit does not name one plain file.")
    else:
        own = "notebook_path" if tool_name == "NotebookRead" else "file_path"
        target = tool_input.get(own)
        if not isinstance(target, str) or not target:
            return _refuse("input", "Refused: the read does not name one plain file.")
    named = [target]
    # Any other field that names a place is judged too.
    for key in ("file_path", "notebook_path", "path"):
        value = tool_input.get(key)
        if value is not None and value not in named:
            if not isinstance(value, str) or not value:
                return _refuse("input", f"Refused: {key} is not a plain path.")
            named.append(value)
    here = _cwd(cwd)
    for p in named:
        v = _judge_one(m, p, here)
        if not v.allowed:
            return v
    if tool_name in READ_TOOLS or tool_name in SUGGESTING_EDITS:
        v = _judge_suggestions(m, tool_name, target, here)
        if not v.allowed:
            return v
    if tool_name in READ_TOOLS and any(Path(r).is_dir()
                                       for r in _readings(_absolute(target, here))):
        return _refuse("input", f"Refused: {target} is a folder; reading a folder "
                                "lists it, so use Glob, which is checked.")
    return _allowed(start + PATH_BUDGET_S)


__all__ = ["ALLOWED", "BUDGET_S", "CONTENT_SEARCH", "EDIT_TOOLS", "FILE_CAP", "FLOOR",
           "AGENT_VOICE", "HARD_LINK", "HOMES", "IGNORE_FILE", "JUDGED_TOOLS", "LISTING",
           "NOTES_TOOLS", "PATH_BUDGET_S", "READ_TOOLS", "REGISTRY", "REGISTRY_MAX",
           "RULES", "SIGN_INS", "Verdict",
           "WEB_TOOLS", "builtin_rules", "checker", "glob_flags", "glob_roots", "judge",
           "judge_content_search", "judge_glob", "judge_path"]
