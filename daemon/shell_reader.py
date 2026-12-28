"""Reading a shell command for permission_hook: what it runs, and whether it
could reach Agent Voice's own program, modules or data in a way that cannot
be read (the attack review of 2026-12-26).

The hook's older checks match words in the command's text, so every new
spelling of a guarded command needed a new rule: `agentvoice agents
2>/dev/null notes ...` was let through because a redirect stood between two
words. This turns the question round. The command is taken apart the way
the shell does it (`read`), each simple command is written out again as plain
words, which the text checks then read (`plain`), and `unclear` asks about
whatever is left over: Agent Voice named, one of its guarded verbs in
sight, and not a command read here as a harmless one.

Two things keep it quiet. Nothing is said about a command that names neither
Agent Voice's program, its modules nor its folders. And a command that only
handles text or files (TEXT: git, grep, ls, ...) may name them freely, as long
as nothing in the line could run that text.

What it cannot see: a command whose text does not hold the name (decoded,
fetched, or put in a file by an earlier call). "Ask me first" is advisory at
Trusted, as SECURITY.md says.
"""
from __future__ import annotations

import ast
import os
import re
import warnings
from pathlib import Path

#: Stands in a word for a piece that is only known once it runs.
HOLE = "\0"

#: Agent Voice's programs, as the `agentvoice` group each one is.
SCRIPTS = {"agentfs": "agents", "notemoves": "notes", "skillscan": "skills", "chats": "chats",
           "runtime": "", "collab": "", "cards": "cards", "try_it": "try",
           "rename_ids": "rename-ids", "communal_import": "import", "transfer": "transfer",
           "crew_mcp": "crew_mcp"}
#: What each group can be asked without the person: anything else in it is a
#: question. A group with no line here is the person's altogether.
HARMLESS = {
    "agents": {"list", "show", "trash-list", "flags", "history", "version", "export", "runinfo",
               "import-history", "skills", "catalog", "templates", "env", "traits", "migrate"},
    "skills": {"lanes", "communal", "addable", "history"},
    "chats": {"list", "show", "rename", "pin", "unpin", "delete", "last", "stats", "search",
              "new", "may-continue", "export"},
    "app": {"list", "show", "check", "wake-check"},
    "cards": {"show"},
}
#: Verbs harmless only while none of these words is among the rest.
WRITES = {"env": {"set", "unset", "clear"},
          "traits": {"set"}}
#: The person's own verbs of `agentvoice` and the groups above.
GROUPS = {"agents", "notes", "skills", "chats", "app"}
PERSONS = {"pass", "type", "try", "guide", "permit", "talk-to", "stop-agent"}
GUARDED = GROUPS | PERSONS
#: Its other verbs, which any command may run, as before.
OTHERS = set("""start stop toggle mic interrupt talk lock unlock locked open-mic hud-preview wake-test
talk-end pending calibrate monitor voice tasks crew tools endpoint history stats commands about
diagnostics keys status is-active help version""".split())

#: Modules that act as the person when imported. The second set are ordinary
#: names too, so they count only where Agent Voice's code is in reach.
MODULES = {"agentfs", "notemoves", "crew_mcp", "skillscan", "communal_import", "rename_ids",
           "agent_manage", "appagents", "tooldetect", "launch_extras",
           "apprules", "apptools", "app_mcp", "appservices", "appactivity",
           "appreport", "appturns", "callerword", "appindex", "appwatch", "appasks",
           "appproposals", "app_open", "appwatch_local", "appwatch_sessions", "appwatch_windows",
           "held_report", "held_settings", "agy_guard", "agy_sandbox"}
COMMON = {"notes", "transfer", "runtime", "cards", "chats", "collab", "audit", "try_it",
          "appsettings", "hold"}
_OURS = re.compile(r"agent-?voice", re.I)

#: Commands that show, search, move or build text and files, and run none of
#: it (their few options that do are in `_runs_text`).
TEXT = set("""
git gh rg grep egrep fgrep ugrep ag ack ls eza lsd exa tree cat bat head tail less more wc sort uniq cut tr
diff cmp comm colordiff delta sed awk gawk mawk jq yq find fd stat file du df touch mkdir rmdir rm cp mv ln
install chmod chown realpath readlink dirname basename pwd cd pushd popd echo printf test [ [[ true false :
which type whereis hash tee date sleep tar zip unzip gzip gunzip zstd rsync sha256sum md5sum b3sum cksum
xxd od hexdump strings nl fold fmt column paste seq pytest ruff mypy pyflakes flake8 black shellcheck qmllint
qmlformat kill killall pkill pgrep systemctl journalctl ps ss lsof man help wl-copy xclip notify-send
code nvim vim nano micro export declare local typeset readonly unset set shopt return exit break continue
wait jobs umask inotifywait mktemp omaview grim identify magick convert codex claude gemini agy
""".split())
SHELLS = {"sh", "bash", "zsh", "dash", "ksh", "fish", "busybox"}
#: Commands that run text handed to them.
FEEDERS = {"xargs", "parallel"}
RUNNERS = SHELLS | {"xargs", "parallel", "eval", "source", ".", "at", "batch", "ssh"}
_PYTHON = re.compile(r"(?:python|pypy|ipython|bpython)[\d.]*$")
_RESERVED = {"if", "then", "elif", "else", "fi", "do", "done", "while", "until", "!", "{", "}",
             "time", "coproc", "esac", "function"}
_OPENS = {"if", "while", "until", "{", "for", "case", "select"}
_CLOSES = {"fi", "done", "esac", "}"}
_DECLARE = {"export", "declare", "local", "typeset", "readonly"}
_ASSIGN = re.compile(r"([A-Za-z_]\w*)(\+?)=")
_LIMIT = 200_000
_WORDS = 20_000
_DEPTH = 8


class Unread(Exception):
    """This is not a command read here."""


class Command:
    """One simple command: its words with quotes, redirects and assignments
    taken off, and the text it is handed on its standard input."""

    def __init__(self):
        self.words: list[str] = []
        self.texts: list[str] = []          # heredocs and here-strings
        self.targets: list[str] = []        # where a redirect goes
        self.inputs: list[str] = []         # those of them it reads from
        self.before: Command | None = None  # the command piped into this one


class _Parser:
    """Enough of the shell's grammar to split a command into its simple
    commands: quoting, substitutions, redirects, heredocs, comments and
    operators. What only the running shell knows becomes HOLE."""

    def __init__(self, text: str, env: dict, depth: int = 0):
        if depth > _DEPTH or len(text) > _LIMIT:
            raise Unread
        self.s, self.i, self.env, self.depth = text, 0, env, depth
        self.out: list[Command] = []
        self.cur = Command()
        self.waiting: list[tuple[Command, str, bool, bool]] = []
        self.assigned: list[tuple[str, str]] = []
        self.set_here: set[str] = set()     # given a value so far, for sure
        self.maybe: set[str] = set()        # and those given one if a test held
        self.fresh: list[str] = []          # by the command being read
        self.parens = 0
        self.nested = depth
        self.grown = 0                      # characters the variables have put in
        self.after = ""
        #: The command before the | the one being read stands behind.
        self.pipe_from: Command | None = None

    # --- pieces ---------------------------------------------------------------

    def _value(self, name: str) -> str:
        """_known, and no more of it in all than a command may hold: a short
        one can stand for gigabytes, and a hook that is late lets it run."""
        value = self._known(name)
        self._grow(len(value))
        return value

    def _grow(self, n: int) -> None:
        self.grown += n
        if self.grown > _LIMIT:
            raise Unread

    def _known(self, name: str) -> str:
        """What `$name` stands for here. One that may not have been given its
        value yet may be empty, and then the word after it takes its place,
        so it is not known."""
        value = self.env.get(name)
        if name == "IFS" and value is None:
            return " "
        if value is None:
            home = os.path.expanduser("~")
            known = {"HOME": home, "PWD": ".", "XDG_DATA_HOME": home + "/.local/share",
                     "XDG_CONFIG_HOME": home + "/.config",
                     "XDG_RUNTIME_DIR": f"/run/user/{os.getuid()}",
                     "USER": os.path.basename(home)}
            return (name.startswith("XDG_") and os.environ.get(name)) or known.get(name, HOLE)
        if name in self.set_here or name in self.maybe and not self.cur.words \
                and _program(value) == "":
            return value
        return HOLE

    def _substitutions(self, text: str) -> None:
        """What `text` (arithmetic, a heredoc) runs in `$(...)` and backticks."""
        find, at = re.compile(r"(?<!\\)((?:\\\\)*)(\$\(|`)"), 0
        while m := find.search(text, at):
            sub = _Parser(text, self.env, self.depth + 1)
            sub.i = m.end()
            try:
                if m.group(2) == "`":
                    end = text.find("`", m.end())
                    end = len(text) if end < 0 else end
                    self._inner(text[m.end():end])
                    at = end + 1
                else:
                    self._inner(sub._until(")"))
                    at = sub.i
            except Unread:
                if _mentions(text):
                    raise
                return

    def _round(self, inside: str) -> None:
        """`((...))`: arithmetic, or a subshell in a subshell."""
        if inside.startswith("(") and inside.endswith(")") and not _mentions(inside):
            self._substitutions(inside)                     # ((1 << 2))
        else:
            self._inner(inside)

    def _inner(self, text: str) -> None:
        sub = _Parser(text, self.env, self.depth + 1)
        sub.set_here, sub.maybe = set(self.set_here), set(self.maybe)
        self.out += sub.parse()
        self.assigned += sub.assigned

    def _until(self, close: str) -> str:
        """The text of a `$(`, `<(`, `${` or `$((` to its closing bracket."""
        s, start, depth, quote = self.s, self.i, 1, ""
        opener = {")": "(", "}": "{"}[close]
        while self.i < len(s):
            c = s[self.i]
            if quote == "'":
                quote = "" if c == "'" else quote
            elif c == "\\":
                self.i += 1
            elif quote == '"':
                quote = "" if c == '"' else quote
            elif c in "'\"":
                quote = c
            elif c == "#" and close == ")" and s[self.i - 1] in " \t\n(;":
                end = s.find("\n", self.i)
                self.i = len(s) if end < 0 else end
            elif c == opener:
                depth += 1
            elif c == close:
                depth -= 1
                if not depth:
                    self.i += 1
                    return s[start:self.i - 1]
            self.i += 1
        raise Unread

    def _dollar(self) -> str:
        """What a `$...` stands for, self.i just past the `$`."""
        s = self.s
        c = s[self.i:self.i + 1]
        if s.startswith("((", self.i):
            self.i += 1
            self._round(self._until(")"))
            return HOLE
        if c == "(":
            self.i += 1
            inner = self._until(")")
            self._inner(inner)
            found = re.fullmatch(r"\s*(?:command\s+-v|which|type\s+-[pP])\s+([\w./-]+)\s*", inner)
            return found.group(1) if found else HOLE
        if c == "{":
            self.i += 1
            inner = self._until("}")
            m = re.match(r"(\w+)", inner)
            for sub in re.finditer(r"\$\(|`", inner):   # ${x:-$(...)}
                self._inner(inner[sub.end():].rstrip(")`"))
            if not m:
                return HOLE
            name, rest = m.group(1), inner[m.end():]
            return self._value(name) if not rest else HOLE
        m = re.compile(r"[A-Za-z_]\w*").match(s, self.i)
        if m:
            self.i = m.end()
            return self._value(m.group())
        if c and c in "0123456789@*#?$!-":
            self.i += 1
            return HOLE
        return "$"

    def _backtick(self) -> str:
        end = self.i
        while end < len(self.s) and self.s[end] != "`":
            end += 2 if self.s[end] == "\\" else 1
        if end >= len(self.s):
            raise Unread
        inner = re.sub(r"\\([`$\\])", r"\1", self.s[self.i:end])
        self.i = end + 1
        self._inner(inner)
        found = re.fullmatch(r"\s*(?:command\s+-v|which|type\s+-[pP])\s+([\w./-]+)\s*", inner)
        return found.group(1) if found else HOLE

    def _double(self) -> str:
        s, out = self.s, []
        while self.i < len(s):
            c = s[self.i]
            self.i += 1
            if c == '"':
                return "".join(out)
            if c == "\\" and self.i < len(s):
                n = s[self.i]
                self.i += 1
                out.append("" if n == "\n" else n if n in '$`"\\' else "\\" + n)
            elif c == "$":
                out.append(self._dollar())
            elif c == "`":
                out.append(self._backtick())
            else:
                out.append(c)
        raise Unread

    def _ansi(self) -> str:
        """`$'...'`, self.i just past the opening quote."""
        s, start = self.s, self.i
        while self.i < len(s) and s[self.i] != "'":
            self.i += 2 if s[self.i] == "\\" else 1
        if self.i >= len(s):
            raise Unread
        body = s[start:self.i]
        self.i += 1
        try:
            text = body.encode("latin-1", "backslashreplace").decode("unicode_escape")
            text.encode()
            return text
        except UnicodeError:
            return HOLE

    def _word(self) -> tuple[list[str], bool]:
        """The next word as the shell would hand it over, one or (an unquoted
        variable holding spaces, `{a,b}`) more, and whether any of it was
        quoted."""
        s, parts, quoted = self.s, [""], False
        braces = False
        while self.i < len(s):
            c = s[self.i]
            if len(parts[-1]) > _LIMIT:
                raise Unread
            if c in " \t\n;&|()" or c in "<>":
                if c in "<>" and s.startswith("(", self.i + 1):     # <(...)
                    self.i += 2
                    self._inner(self._until(")"))
                    parts[-1] += HOLE
                    continue
                break
            self.i += 1
            if c == "\\":
                if self.i < len(s):
                    parts[-1] += "" if s[self.i] == "\n" else s[self.i]
                    self.i += 1
                quoted = True
            elif c == "'":
                end = s.find("'", self.i)
                if end < 0:
                    raise Unread
                parts[-1] += s[self.i:end]
                self.i, quoted = end + 1, True
            elif c == '"':
                parts[-1] += self._double()
                quoted = True
            elif c == "$" and s.startswith("'", self.i):
                self.i += 1
                parts[-1] += self._ansi()
                quoted = True
            elif c == "$" and s.startswith('"', self.i):
                self.i += 1
                parts[-1] += self._double()
                quoted = True
            elif c == "$":
                value = self._dollar()
                split = value.split()
                if value.isspace() and not _ASSIGN.match(parts[0]):
                    parts.append("")        # $IFS
                    continue
                if len(split) > 1 and not (len(parts) == 1 and _ASSIGN.match(parts[0])):
                    parts[-1] += split[0]
                    parts += split[1:]
                else:
                    parts[-1] += value
            elif c == "`":
                parts[-1] += self._backtick()
            elif c in "*?[" and not (c == "[" and parts == [""]):
                parts[-1] += c + HOLE       # a pattern: what it matches is not known
                end = re.compile(r"\]?[^\]\s;&|()<>'\"$`]*\]").match(s, self.i) if c == "[" else None
                self.i = end.end() if end else self.i
            else:
                braces = braces or c == "{"
                parts[-1] += c
        if braces and len(parts) == 1:
            m = re.search(r"\{([^{}]*,[^{}]*)\}", parts[0])
            if m:
                self._grow(len(parts[0]) * (m.group(1).count(",") + 1))
                parts = [parts[0][:m.start()] + p + parts[0][m.end():]
                         for p in m.group(1).split(",")]
        if len(parts) > 1 and not quoted:
            parts = [p for p in parts if p] or [""]
        return [p.replace("*" + HOLE, HOLE).replace("?" + HOLE, HOLE).replace("[" + HOLE, HOLE)
                for p in parts], quoted

    # --- the command ------------------------------------------------------------

    def _delimiter(self) -> tuple[str, bool]:
        """A heredoc's delimiter: quotes taken off and nothing else done."""
        m = re.compile(r"""(?:\\.|'[^']*'|"[^"]*"|[^\s;&|()<>'"\\])+""", re.S).match(self.s, self.i)
        if not m:
            raise Unread
        self.i = m.end()
        whole = m.group().replace("\\\n", "")
        bare = re.sub(r"""\\(.)|\$?'([^']*)'|\$?"([^"]*)\"""",
                      lambda x: x.group(1) or x.group(2) or x.group(3) or "", whole, flags=re.S)
        return bare, bare != whole

    def _end(self) -> None:
        w = self.cur.words
        if len(w) > 1 and w[0] in ("for", "select"):    # `for d in X`: X, when it is one
            self.assigned.append((w[1], w[3] if len(w) == 4 and w[2] == "in" else HOLE))
            self.set_here.add(w[1])
        if self.fresh and (w and w[0] not in _DECLARE or self.after in ("|", "&")):
            self.set_here -= set(self.fresh)    # `a=x cmd`, `a=x | cmd`: not here
        self.fresh = []
        if w and w[0] == "unset":
            self.set_here -= set(w[1:])
            self.maybe -= set(w[1:])
        if self.cur.words or self.cur.texts or self.cur.targets:
            self.cur.before, self.pipe_from = self.pipe_from, None
            self.out.append(self.cur)
        self.cur = Command()

    def _heredocs(self) -> None:
        """The bodies that start on the line self.i is at."""
        for cmd, tag, dash, quoted in self.waiting:
            lines = []
            while self.i < len(self.s):
                end = self.s.find("\n", self.i)
                end = len(self.s) if end < 0 else end
                line = self.s[self.i:end]
                self.i = min(end + 1, len(self.s))
                if (line.lstrip("\t") if dash else line) == tag:
                    break
                lines.append(line)
            body = "\n".join(lines)
            if not quoted:
                self._substitutions(body)
                def put(m):
                    value = self.env.get(m.group(1) or m.group(2), HOLE)
                    self._grow(len(value))
                    return value
                body = re.sub(r"\$(?:\{(\w+)\}|(\w+))", put, body)
            cmd.texts.append(body)
        self.waiting = []

    def _redirect(self) -> None:
        s = self.s
        m = re.compile(r"&>>?|<<<|<<-?|<>|>>|>\||[<>]&|[<>]").match(s, self.i)
        op = m.group()
        self.i = m.end()
        while s[self.i:self.i + 1] in (" ", "\t") or s.startswith("\\\n", self.i):
            self.i += 2 if s[self.i] == "\\" else 1
        if op in ("<<", "<<-"):
            tag, quoted = self._delimiter()
            self.waiting.append((self.cur, tag, op == "<<-", quoted))
            return
        words, quoted = self._word()
        if op == "<<<":
            self.cur.texts.append(" ".join(words))
        else:
            self.cur.targets += words
            if op in ("<", "<>"):
                self.cur.inputs += words

    def parse(self) -> list[Command]:
        s = self.s
        while self.i < len(s):
            c = s[self.i]
            if c in " \t\r":
                self.i += 1
            elif s.startswith("\\\n", self.i):
                self.i += 2
            elif c == "\n":
                self.i += 1
                self.after = ""
                self._end()
                if self.waiting:
                    self._heredocs()
            elif c == "#":
                end = s.find("\n", self.i)
                self.i = len(s) if end < 0 else end
            elif re.compile(r"&>|(?:\d+|\{\w+\})?[<>](?!\()").match(s, self.i):
                self.i = re.compile(r"(?:\d+|\{\w+\})?").match(s, self.i).end()
                self._redirect()
            elif s.startswith("((", self.i) and not self.cur.words:
                self.i += 1
                self._round(self._until(")"))
            elif c in ";&|()":
                two = s[self.i:self.i + 2]
                self.after = two if two in ("&&", "||", ";;") else c
                self.i += len(self.after)
                self.parens = max(0, self.parens + {"(": 1, ")": -1}.get(c, 0))
                self._end()
                if c in "|;" or self.after == "&&":
                    self.pipe_from = self.out[-1] if c == "|" and self.after != "||" \
                        and self.out else None
            else:
                words, quoted = self._word()
                self._take(words, quoted)
        self._end()
        if self.waiting:
            self._heredocs()
        return self.out

    def _take(self, words: list[str], quoted: bool) -> None:
        cur = self.cur
        first = words[0]
        if len(self.out) + len(cur.words) > _WORDS or len(first) > _LIMIT:
            raise Unread
        if not cur.words and not quoted and first in _RESERVED | {"for", "case", "select"}:
            self.nested += (first in _OPENS) - (first in _CLOSES)
            if first in _RESERVED:
                return
        m = _ASSIGN.match(first)
        if m and (not cur.words or cur.words[0] in _DECLARE):
            if self.nested + self.parens <= 0:
                (self.set_here if self.after in ("", ";") else self.maybe).add(m.group(1))
                self.fresh.append(m.group(1))
            self.assigned.append((m.group(1), HOLE if m.group(2) else first[m.end():]))
            return
        if m and cur.words == ["alias"]:
            self.assigned.append(("alias " + m.group(1), first[m.end():]))
        if cur.words and cur.words[0] in ("read", "mapfile", "readarray",
                                               "getopts", "printf") and first.isidentifier():
            self.assigned.append((first, HOLE))
        if not cur.words and "alias " + first in self.env and not quoted:
            words = self.env["alias " + first].split() + words[1:]
        cur.words += words


def read(text: str) -> list[Command]:
    """The simple commands of `text`, substitutions' included. A variable
    given one plain value in the command is read as that value wherever it
    is used; one given more, or none, is a HOLE. Raises Unread."""
    env: dict[str, str] = {}
    for _ in range(8):                      # a=b; c=$a
        p = _Parser(text, env)
        out = p.parse()
        found: dict[str, str] = {}
        for name, value in p.assigned:
            found[name] = value if found.get(name, value) == value else HOLE
        found = {k: HOLE if HOLE in v or "IFS" in found else v for k, v in found.items()}
        if found == env:
            break
        env = found
    return out


def plain(text: str) -> list[str]:
    """Each simple command of `text` as its words, one space between: what
    the hook's text checks read beside the command as written. A pattern or
    variable is left as `*`. Scripts it does not run (`wc -l transfer.py`,
    `test_transfer.py`) are left out. [] when it cannot be read."""
    def idle(words: list[str], w: str) -> bool:
        return w.endswith(".py") and "agentvoice" not in w \
            and (_program(w) is None or _text_only(words))
    try:
        return [" ".join(w for w in c.words if not idle(c.words, w))
                .replace(HOLE, "*") for c in read(text) if c.words]
    except (Unread, RecursionError):
        return []


# --- what is left over ------------------------------------------------------------

def _base(word: str) -> str:
    return word.rstrip("/").rpartition("/")[2]


def _program(word: str, ours: bool = True) -> str | None:
    """The group of Agent Voice's program `word` names: "" for agentvoice
    itself (its own first word says which), None when it names none. Not
    `ours`: a common name (cards.py) is some other project's."""
    base = _base(word)
    if base == "agentvoice" and not word.endswith("/"):
        return ""
    if base.endswith((".py", ".pyc")) and base.rpartition(".")[0] in SCRIPTS:
        name = base.rpartition(".")[0]
        if name in COMMON and not ours:
            return None
        return name if name in ("runtime", "collab") else SCRIPTS[name]
    return None


_OWN_NAME = re.compile(r"(?<![\w-])agentvoice(?![\w-])|(?<!\w)(?:" + "|".join(sorted(MODULES))
                       + r")(?!\w)")
#: What a line does with it that only the person does.
_PERSONS_WORD = re.compile(r"(?<![\w-])(?:import|from|exec|" + "|".join(sorted(
    GUARDED | {"trash", "undo", "move", "copy", "combine", "readers", "revoke", "share", "tool-key",
               "restore", "revert", "unlock", "write", "reset", "duplicate", "rename-ids"}))
    + r")(?![\w-])")


def _mentions(text: str) -> bool:
    """Agent Voice's program or one of its own modules, named in `text`
    with its quotes and backslashes out of the way."""
    return bool(_OWN_NAME.search(re.sub(r"[\"'\\]", "", text)))


def _call(group: str, args: list[str], wrapped: bool) -> str:
    """Why this call of Agent Voice cannot be passed as a harmless one, or
    "". `wrapped`: another command runs it, and may add words."""
    words = [a for a in args if not a.startswith("-")]
    if group in ("", "runtime", "collab"):
        if not words:
            return "with words that are added when it runs" if wrapped else ""
        verb, words = words[0], words[1:]
        if HOLE in verb:
            return "with a command that is only known once it runs"
        if verb in PERSONS:
            return f"{verb}, which only you do"
        if verb in OTHERS:
            return ""
        if verb not in GROUPS:
            return "with a command Agent Voice does not know"
        group = verb
    if group not in HARMLESS:
        return "a part of it that only you use"
    if not words:
        return "with words that are added when it runs" if wrapped else ""
    verb, rest = words[0], words[1:]
    if HOLE in verb:
        return f"{group}, with a command that is only known once it runs"
    if verb not in HARMLESS[group]:
        return f"{group} {verb}"[:60]
    if verb == "migrate" and "--dry-run" not in args:
        return "agents migrate"
    writes = WRITES.get(verb) if group == "agents" else None
    if group == "app" and verb == "list" and ("--page" in args or any(HOLE in w for w in rest)
                                              or wrapped):
        # The settings page's own listing holds what only the person sees.
        return "app list --page"
    if writes and (writes & set(rest) or any(HOLE in w for w in rest) or wrapped):
        return f"{group} {verb}, which may change it"
    return ""


def _names_us(text: str) -> bool:
    return "agentvoice" in text or any(m + ".py" in text for m in SCRIPTS)


def _is_python(text: str) -> bool:
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            return any(not isinstance(n, ast.Expr) for n in ast.parse(text).body)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return False


#: Other languages' interpreters, whose code is not read: Agent Voice's name in it asks.
_OTHER = re.compile(r"(?:node|nodejs|deno|bun|ruby|perl|php|lua|luajit|tclsh|Rscript|guile|gjs|expect)"
                    r"[\d.]*")
_WHOLE_NAME = re.compile(r"(?<![\w-])agentvoice(?![\w-])")


def _names_module(text: str) -> bool:
    return "agentvoice" in text or bool((MODULES | COMMON) & set(re.findall(r"\w+", text)))


_LOADERS = {"__import__", "import_module", "run_path", "run_module", "exec", "eval", "compile",
            "spec_from_file_location", "find_spec", "SourceFileLoader", "load_module",
            "system", "popen", "Popen", "run", "call", "check_call", "check_output",
            "getoutput", "getstatusoutput", "create_subprocess_exec", "create_subprocess_shell",
            "execv", "execve", "execvp", "execvpe", "execl", "execlp", "execle", "spawnv",
            "spawnl", "spawnlp", "spawnvp", "posix_spawn", "posix_spawnp", "enter_module"}


_IMPORTERS = {"__import__", "import_module", "run_module", "find_spec", "enter_module",
              "resolve_name", "locate", "find_loader", "get_loader", "import_from_string",
              "import_string", "importfile", "import_object", "load_entry_point", "safeimport"}
#: Loaders handed code as text.
_CODE = {"exec", "eval", "timeit", "repeat", "Timer", "runctx", "runsource", "runcode", "interact",
         "push", "loads", "run", "debug", "spawn"}
_CODE_IMPORTS = re.compile(r"(?:\b(?:import|from)\s+(?:daemon\.)?|^\s*c)(\w+)", re.M)
#: Loaders that start another program, which need its name or an interpreter's.
_STARTERS = {"system", "popen", "Popen", "run", "call", "check_call", "check_output", "getoutput",
             "getstatusoutput", "create_subprocess_exec", "create_subprocess_shell"} | {
             n for n in _LOADERS if n.startswith(("execv", "execl", "spawn", "posix_"))}
_LOADERS |= _IMPORTERS | {"spawn"}
_INTERPRETER = re.compile(r"(?:^|[/\s])(?:python[\d.]*|pypy\d*|sh|bash|zsh|env|uv)(?:\s|$)")


def _python(code: str, ours: bool, sure: bool = True) -> str:
    """Why this Python could act as the person, or "": it imports one of
    Agent Voice's modules, or names one, or its program, to something that
    loads or runs what it is handed."""
    ours = ours or bool(_OURS.search(code))
    modules = MODULES | COMMON if ours else MODULES
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            tree = ast.parse(re.sub(r"^\s*[%!].*$", "", code, flags=re.M).replace(HOLE, "_"))
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        words = set(re.findall(r"\w+", code))
        if sure and words & (modules | {"agentvoice"}) and words & (_LOADERS | {"import"}):
            return "it runs code that names Agent Voice and could not be read"
        return ""
    texts: list[str] = []
    loads = imports = codes = built = False
    reads = "executable" in code        # sys.executable
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names = [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            names = [node.module or ""] + [a.name for a in node.names]
            if node.module and node.module.split(".")[0] in ("os", "subprocess", "runpy",
                                                             "importlib", "builtins"):
                loads = loads or bool(_LOADERS & set(names))
                imports = imports or bool(_IMPORTERS & set(names))
        else:
            if isinstance(node, ast.Constant) and isinstance(node.value, (str, bytes)):
                v = node.value
                texts.append(v if isinstance(v, str) else v.decode("latin-1"))
            elif isinstance(node, ast.JoinedStr) and any(
                    isinstance(v, ast.Constant) and _WHOLE_NAME.search(str(v.value))
                    for v in node.values) and any(isinstance(v, ast.FormattedValue)
                                                  for v in node.values):
                built = True                # f"agentvoice {verb} x"
            elif isinstance(node, ast.Name) and node.id in _LOADERS - {"run", "call", "compile"}:
                loads = True
            elif isinstance(node, ast.Attribute) and node.attr in _LOADERS - {"compile"}:
                loads = True
            codes = codes or getattr(node, "id", getattr(node, "attr", "")) in _CODE
            if getattr(node, "id", getattr(node, "attr", "")) in _LOADERS - _STARTERS:
                reads = True
            if getattr(node, "id", getattr(node, "attr", "")) in _IMPORTERS:
                imports = True
            continue
        for name in names:
            hit = set(name.split(".")) & modules
            if hit:
                return f"it runs Agent Voice's own code, {sorted(hit)[0]}"
    reads = reads or any(_INTERPRETER.search(t) for t in texts)
    for t in texts:                         # "agentfs", "notemoves:main"
        if t == "try_it":
            continue
        m = re.fullmatch(r"(?:daemon\.)?(\w+)(?:[.:](?!py$)[\w.]+)?", t)
        if m and m.group(1) in MODULES:
            return f"it runs Agent Voice's own code, {m.group(1)}"
        if m and imports and m.group(1) in modules:
            return f"it runs Agent Voice's own code, {m.group(1)}"
    if codes:
        for t in texts:
            hit = set(_CODE_IMPORTS.findall(t)) & modules
            if hit and len(t) < 4000:
                return f"it runs Agent Voice's own code, {sorted(hit)[0]}"
    # A path into its folders: os.path.join(data, "agentvoice", "tool-key").
    if any(t == "tool-key" or t.endswith("agentvoice/tool-key") or
           re.search(r"(?:^|share/)agentvoice/(?:agents|communal|app-agents|chats)\b", t)
           for t in texts):
        return "its code names one of Agent Voice's private files"
    if not loads:
        return ""
    if built:
        return "its code runs one of Agent Voice's programs"
    for t in texts:
        parts = set(re.split(r"[^\w]+", t)) | set(re.split(r"[^\w-]+", t))
        # A command line: `agentvoice newverb`; or a program of its own, started by its path.
        if re.match(r"\s*(?:\S*/)?agentvoice\s+\S", t) and unclear(t, ours=ours, depth=3) or \
                re.fullmatch(r"\.{0,2}/\S+\.py", t) and _base(t)[:-3] in MODULES:
            return "its code runs one of Agent Voice's programs"
        if reads and _base(t).endswith(".py") and _base(t)[:-3] in modules or \
                _base(t.strip()) == "agentvoice" or (len(t.split()) > 1 and _names_us(t) and parts & (GUARDED | modules)):
            return "its code runs one of Agent Voice's programs"
    return ""


def _runs_text(words: list[str]) -> bool:
    """A TEXT command with one of its few options that run something."""
    w0, rest = _base(words[0]), words[1:]
    if w0 in ("find", "fd"):
        return any(a in ("-exec", "-execdir", "-ok", "-okdir", "-x", "-X", "--exec",
                         "--exec-batch") for a in rest)
    if w0 in ("awk", "gawk", "mawk"):
        return any(a.startswith(("-f", "--file", "-i", "-l")) for a in rest) or any("system" in a or "getline" in a or "|" in a for a in rest)
    if w0 == "sed":
        return any(re.search(r"(?:^|[;\n\d}$])\s*e(?:\s|;|$)|[/|,#]\w*e\w*\s*(?:;|$)", a)
                   and not (a.startswith("-") or "." in _base(a)) for a in rest)
    if w0 == "git":
        runs = ("alias.", "core.", "diff.", "pager.", "filter.", "credential.", "gpg.", "sequence.",
                "uploadpack.")
        return any(a in ("--config-env", "bisect", "--exec", "-x", "filter-branch", "foreach")
                   or a.startswith((*("-c" + r for r in runs), "alias.", "--exec=", "--upload-pack"))
                   or a == "-c" and b.startswith(runs) for a, b in zip(rest, rest[1:] + [""]))
    if w0 in ("rg", "tar", "rsync", "sort", "vim", "nvim", "man"):
        return any(a.startswith(("--pre", "--checkpoint-action", "--to-command", "-e", "--rsh",
                                 "--compress-program", "-c", "--cmd", "+", "-P")) for a in rest) \
            and any(_mentions(a) for a in rest)
    return False


def _text_only(words: list[str]) -> bool:
    """A command that only handles text or files, behind `timeout 5` too."""
    i = 0
    while i < len(words) - 1 and (_base(words[i]) in _BEFORE - {".", "source"} or i and (
            words[i].startswith("-") or _ASSIGN.match(words[i])
            or re.fullmatch(r"[\d.]+[smhd]?", words[i]))):
        i += 1
    return _base(words[i]) in TEXT and not _runs_text(words[i:])


#: What may stand before a program and still run it, its options and their
#: values aside.
_BEFORE = {"env", "sudo", "doas", "nohup", "exec", "command", "builtin", "timeout", "nice",
           "ionice", "setsid", "stdbuf", "xargs", "parallel", "systemd-run", "uv", "run", "time",
           "chrt", "taskset", "flock", "strace", "watch", "source", ".", "uwsm-app", "uwsm", "app"}


def _started(words: list[str], ours: bool) -> int | None:
    """Where in `words` one of Agent Voice's programs is run. `agentvoice`
    counts wherever it stands; a script, which is a file like another until
    it is run, only first or behind commands that run what follows."""
    for i, w in enumerate(words):
        group = _program(w, ours)
        if group is None:
            continue
        if i == 0 or _base(words[0]) in _BEFORE | SHELLS | RUNNERS or HOLE in words[0]:
            return i
        if group == "":                     # an unknown command may run it too
            verb = next((a for a in words[i + 1:] if not a.startswith("-")), "")
            if verb in GUARDED or HOLE in verb or _base(words[0]) in ("alias", "hash", "find", "fd"):
                return i
    return None


def _python_parts(words: list[str], ours: bool) -> tuple[list[str], list[str] | None]:
    """(code texts, [program, its arguments...] or None) of a Python call,
    words[0] being the interpreter."""
    i = 1
    while i < len(words):
        w = words[i]
        if w == "--":
            i += 1
            break
        if w.startswith("--"):
            i += 2 if w == "--check-hash-based-pycs" else 1
            continue
        m = re.fullmatch(r"-([A-Za-z]*?)([cmWX])(.*)", w, re.S)
        if m:
            value = m.group(3) or (words[i + 1] if i + 1 < len(words) else "")
            after = words[i + (1 if m.group(3) else 2):]
            if m.group(2) == "c":
                return [value], None
            if m.group(2) == "m":
                name = value.rpartition(".")[2]
                if name in ("runpy", "pdb", "cProfile", "profile", "trace", "timeit", "coverage",
                            "debugpy", "IPython", "viztracer", "memory_profiler", "pydoc",
                            "unittest", "doctest", "code"):
                    # Loaders: each word may be the program, a module or code.
                    for j, a in enumerate(after):
                        bare = a.removeprefix("daemon.")
                        if bare in SCRIPTS and (ours or bare not in COMMON) \
                                or _program(a, ours) is not None:
                            if name in ("pydoc", "unittest", "doctest"):    # it imports it
                                return ["import " + _base(bare).removesuffix(".py")], None
                            return [], [a if a.endswith(".py") else bare + ".py"] + after[j + 1:]
                    return [re.sub(r"^-[a-zA-Z]", "", a) for a in after] + [
                        "import " + a for a in after if re.fullmatch(r"[A-Za-z_][\w.]*", a)], None
                if "." in value and value.split(".")[0] != "daemon":
                    return [], None         # another package's module
                return [], [value.replace(".", "/") + ".py"] + after
            i += 1 if m.group(3) else 2
            continue
        if w.startswith("-") and w != "-":
            i += 1
            continue
        break
    return [], words[i:] or None


#: A folder of Agent Voice's with something after it only the running shell
#: knows: `~/.local/share/agentvoice/a*`.
_HIDDEN_PLACE = re.compile(r"(?:^|(?<!\.cache)/)agentvoice/(?:[^/\0]*\0|\{)")
#: What may be told a folder of Agent Voice's as a whole without reading
#: what is in it.
_LOOKS = set("ls eza lsd exa tree cd pushd du stat file test [ [[ mkdir realpath readlink dirname "
             "basename echo printf df which type find fd".split())


def _at(here: str, word: str) -> str:
    """The place `word` names from the folder `here`, "" when only the
    running shell knows."""
    if HOLE in word or not word:
        return ""
    if word == "~" or word.startswith("~/"):
        word = os.path.expanduser(word)
    if not word.startswith("/"):
        if not here:
            return ""
        word = here + "/" + word
    return os.path.normpath(word)


def _cd(words: list[str]) -> list[str] | None:
    """What a `cd` or `pushd` is given, `builtin cd` too; None for others."""
    i = 0
    while i < len(words) - 1 and words[i] in ("builtin", "command"):
        i += 1
    if words[i] in ("cd", "pushd"):
        return [w for w in words[i + 1:] if not re.fullmatch(r"-[LPe@]+|--", w)]
    return None


#: Where the running shell moves to when that cannot be read.
NOWHERE = ""


def _run_in(cmds: list[Command], start: tuple[str, ...], env_cdpath: bool) -> list[tuple[str, ...]]:
    """The folders each command may run in: where the line starts, and
    wherever a `cd` before it leads, none ever dropped (`cd -`, a subshell
    and `popd` go back). NOWHERE among them: a move that cannot be read."""
    out, seen = [], list(start)
    for c in cmds:
        own = []
        for i, w in enumerate(c.words[1:], 1):          # env -C, git -C, tar --directory
            if w in ("-C", "--chdir", "--directory", "--work-tree") and i + 1 < len(c.words):
                own += [_at(h, c.words[i + 1]) for h in seen]
            elif re.match(r"-C.", w):
                own += [_at(h, w[2:]) for h in seen]
            elif w.startswith(("--chdir=", "--directory=", "--work-tree=")):
                own += [_at(h, w.partition("=")[2]) for h in seen]
        out.append(tuple(dict.fromkeys(seen + own)))
        to = _cd(c.words) if c.words else None
        if to is None:
            if c.words and c.words[0] == "eval" and re.search(r"\b(?:cd|pushd)\b",
                                                              " ".join(c.words)):
                seen.append(NOWHERE)
            continue
        if to[:1] == ["-"] or not to and c.words[-1] == "pushd":
            continue
        for h in list(seen):
            seen.append(_at(h, to[0] if to else "~"))
        if env_cdpath and to and not to[0].startswith(("/", "~", ".")):
            seen.append(NOWHERE)
        seen = list(dict.fromkeys(seen))[-24:]
    return out


#: A line that has to do with where Agent Voice keeps things.
_NEAR = re.compile(r"\.local/share|XDG_(?:DATA|CONFIG|RUNTIME)_|(?<![\w-])agentvoice(?![\w-]|\.py)|omarchy/shell|tool-key")
#: What tells `$X notes move a b` from `$EDITOR notes todo.txt`.
_CHANGES = set("""move copy combine undo readers trash restore reset unreset write lock unlock revoke remove
approve import share continue revert create duplicate skills-folder rename-ids""".split())
_LEAVES = {"tool-key", "shell.json"}


def _takes_all(words: list[str], folders: tuple[str, ...], here: str, fed: bool) -> bool:
    """A command that reads or copies whole trees, over a folder that holds
    one of Agent Voice's: `grep -r x ~/.local/share`."""
    w0, flags = _base(words[0]), [w for w in words[1:] if w.startswith("-")]
    letters = "".join(f[1:] for f in flags if not f.startswith("--"))
    if "recurse" in words or "--directories=recurse" in words:
        letters += "r"
    if w0 in ("grep", "egrep", "fgrep", "zgrep", "ugrep"):
        deep = bool(set("rR") & set(letters)) or any("recursive" in f for f in flags)
    elif w0 in ("cp", "zip"):
        deep = bool(set("rRa") & set(letters)) or any("recurs" in f or f == "--archive" for f in flags)
    elif w0 == "git":
        deep = "grep" in words
        places_from = [here] if "--no-index" in words else []
        return deep and any(f == p or f.startswith(p.rstrip("/") + "/")
                            for f in folders for p in places_from if p and "/.config/" not in f)
    elif w0 in ("find", "fd"):
        deep = fed or _runs_text(words)
        words = words[:1] + [w for w in words[1:] if w.startswith(("/", "~", "."))]
    elif w0 in ("tar", "bsdtar"):
        mode = letters + (words[1] if len(words) > 1 and not words[1].startswith("-") else "")
        deep = bool(set("cru") & set(mode)) or any(f in ("--create", "--append", "--update")
                                                   for f in flags)
    else:
        deep = w0 in ("rg", "ag", "ack", "tar", "rsync", "bsdtar", "7z")
    # ripgrep leaves hidden folders out unless told, or named, to look in them.
    hidden = w0 != "rg" or "." in letters or letters.count("u") > 1 or "--hidden" in flags
    places = words[1:]
    if w0 in ("cp", "rsync") and len([w for w in places if not w.startswith("-")]) > 1 \
            and not any(f.startswith("--ta") for f in flags) and not (w0 == "cp" and "t" in letters) \
            and not places[-1].startswith("-"):
        places = places[:-1]                # where it goes
    elif w0 in ("tar", "bsdtar"):           # `-C x`: `here` is there already
        places = [w for before, w in zip(words, places) if before not in ("-C", "--directory")]
    if "grep" in w0 or w0 in ("rg", "ag", "ack"):       # not what is looked for
        left, given, i = [], False, 0
        while i < len(places):
            w = places[i]
            i += 1
            if w == "--":
                left += ["./" + p if p.startswith("-") else p for p in places[i:]]
                break
            if not w.startswith("-"):
                left.append(w)
                continue
            given = given or w.startswith(("--regexp", "--file=")) or \
                bool(re.match(r"-[a-zA-Z]*[ef]", w)) and not w.startswith("--")
            if re.fullmatch(r"-[a-zA-Z]*[efgtTABCmdMj]|--(?:regexp|file|glob|iglob|type|type-not|"
                            r"max-count|context|(?:after|before)-context|directories|max-depth|"
                            r"include|exclude|exclude-dir|ignore-dir|threads|sort|color|colour|encoding|"
                            r"replace|label)", w):
                i += 1                      # its value
        places = left if given else left[1:]
        if not any(not w.startswith("-") for w in places):
            places.append(".")
    for w in places if deep else ():
        place = "" if w.startswith("-") else _at(here, w)
        if place in folders:
            return True
        # Not the settings' own: `grep -r x ~/.config` is ordinary, and what
        # is there is no note, chat or key.
        if place.startswith("/") and (hidden or "/." in place) and \
                any(f.startswith(place.rstrip("/") + "/") for f in folders if "/.config/" not in f):
            return True
    return False


def unclear(text: str, folders: tuple[str, ...] = (), ours: bool = False, depth: int = 0,
            here: tuple[str, ...] = (), guarded: tuple[str, ...] = ()) -> str:
    """Why this command could reach Agent Voice's program, modules or data in
    a way that cannot be read as harmless, or "". `folders`: Agent Voice's
    data, settings and runtime folders. `ours`: it runs where Agent Voice's
    modules can be imported by name. `here`: the folders it may start in.
    `guarded`: the places an agent is asked about whatever it does there."""
    if depth > 4:
        return "too deep to read"
    try:
        cmds = read(text)
    except (Unread, RecursionError):
        if _mentions(text):
            return "it could not be read"
        return ""
    ours = ours or bool(_OURS.search(text))
    everything = [w for c in cmds for w in c.words]
    heads = {_base(w) for c in cmds for w in c.words[:1]}
    # Something here runs text: what an echo says or a heredoc holds counts.
    fed = bool(RUNNERS & heads) or any(_base(w) in SHELLS for w in everything) or \
        any(c.words and _base(c.words[0]) in ("sed", "awk", "gawk", "mawk") and _runs_text(c.words)
            for c in cmds) or any(_base(w) in RUNNERS - {"."} for c in cmds if c.words
                                  and _base(c.words[0]) in _BEFORE for w in c.words[1:6])
    verbs = GUARDED & set(everything)
    home = os.path.expanduser("~")

    def inner(t: str) -> str:
        t = t.strip()
        bare = re.sub(r"[\"'\\]", "", t)
        if not t or not (_names_us(bare) or _mentions(bare) or _NEAR.search(bare)):
            return ""
        return unclear(t, folders, ours, depth + 1, run_in[n], guarded)

    def another(t: str) -> str:
        """Another language's text: `system("agentvoice", "notes", ...)`."""
        loose = re.sub(r"[^\w./~*-]+", " ", t).split() if _names_us(t) else []
        for i, x in enumerate(loose):
            group = _program(x, ours)
            if group is None:
                continue
            if group not in ("", "runtime", "collab"):
                why = _call(group, loose[i + 1:], False)
                if why:
                    return why
                continue
            at = next((j for j in range(i + 1, min(i + 7, len(loose)))
                       if loose[j] in GUARDED), None)
            why = _call(group, loose[at if group == "" else i + 1:], False) if at else ""
            if why:
                return why
        return ""

    python_here = any(_PYTHON.fullmatch(_base(w)) for w in everything)
    others = any(_OTHER.fullmatch(_base(w)) for c in cmds if c.words and not _text_only(c.words)
                 for w in c.words[:4])
    strangers = any(c.words and not _text_only(c.words) and _program(c.words[0]) is None
                    and _cd(c.words) is None and not _PYTHON.fullmatch(_base(c.words[0]))
                    and c.words[0] not in ("for", "case", "select") for c in cmds)
    run_in = _run_in(cmds, here, "CDPATH" in text)
    near = bool(_NEAR.search(re.sub(r"[\"'\\]", "", text)))

    known: dict[str, bool] = {}

    def under(place: str) -> bool:
        if place not in known:
            known[place] = bool(place) and _under(place)
        return known[place]

    def _under(place: str) -> bool:
        try:
            real = os.path.realpath(place)
        except ValueError:                  # not a name any file has
            return False
        # Not where its own program leads: `~/.local/bin/agentvoice` is a link.
        return any(p == g or p.startswith(g + "/") for g in guarded
                   for p in {place, place if real.endswith("/bin/agentvoice") else real})
    checked = 0
    for n, c in enumerate(cmds):
        words = c.words
        if not words:
            continue
        w0 = _base(words[0])
        if w0 == "for":
            continue                        # its words are read where they are used
        for w in c.targets + ([] if w0 in _LOOKS and not _runs_text(words) else words):
            if _HIDDEN_PLACE.search(w):
                return "in one of Agent Voice's folders, by a name only known once it runs"
        # A look at a folder is free, unless what it lists is handed on.
        looks = w0 in _LOOKS and not _runs_text(words) and not (fed and w0 in ("find", "fd"))
        named = [w.partition("=")[2] if w.startswith("--") and "=" in w else w
                 for w in ([] if looks or _cd(words) is not None else words[1:]) + c.targets]
        for w in named:
            if HOLE in w or len(w) > 4096:
                lead = w.partition(HOLE)[0].rpartition("/")[0]
                if len(lead) > 1 and any(f.startswith(p + "/") for h in run_in[n]
                                         for p in [_at(h, lead)]
                                         if p and p != home and (
                                             p != os.path.dirname(home) or w.endswith(HOLE))
                                         for f in folders if "/.config/" not in f
                                         and "/run/user/" not in f):
                    return "a place beside Agent Voice's private files that is only known once it runs"
                # `cd ~/.local/share/agentvoice && cat */theo/notes/x.md`
                if not w.startswith(("/", "~", "-")) and any(
                        _at(h, lead or ".") in folders for h in run_in[n] if h):
                    return "a pattern over what is in Agent Voice's folder"
                continue
            for h in run_in[n]:
                checked += 1
                place = _at(h, w)
                if checked < 4000 and under(place):
                    return f"what the agents are told, or what guards them: {place[:80]}"
                if place and place in folders:
                    return "a whole folder of Agent Voice's"
            if NOWHERE in run_in[n] and not w.startswith(("/", "~", "-")) and (
                    "agentvoice" in w.split("/")[:-1] or _base(w) in _LEAVES):
                return "in a folder that is only known once it runs"
        if not looks:
            if any(_takes_all(words, folders, h, fed) for h in run_in[n]):
                return "it takes in a whole folder, with Agent Voice's private files in it"
            if near and NOWHERE in run_in[n] and NOWHERE not in here and named \
                    and w0 not in _LOOKS:
                return "in a folder that is only known once it runs"
        # Python, however it is started: `env`, `uv run`, a full path.
        at = next((i for i, w in enumerate(words) if _PYTHON.fullmatch(_base(w))), None)
        if at is None and HOLE in words[0] and {"-c", "-m"} & set(words):
            at = 0                          # `$PY -c ...`
        if at is not None and (w0 not in TEXT or _runs_text(words)):
            codes, call = _python_parts(words[at:], ours)
            for code in codes + ([] if codes else c.texts):
                why = _python(code, ours)
                if why:
                    return why
            if call and HOLE in call[0]:
                # notemov?s.py: a pattern one of its scripts would fit.
                shape = "".join(".*" if ch == HOLE else re.escape(ch)
                                for ch in re.sub(HOLE + "+", HOLE, _base(call[0])))
                if len(_base(call[0]).replace(HOLE, "").removesuffix(".py")) > 3 and any(
                        re.fullmatch(shape, m + ".py") for m in SCRIPTS):
                    return "a script that is only known once it runs"
            if call:
                group = _program(call[0], ours)
                if group is not None:
                    why = _call(group, call[1:], bool(FEEDERS & {_base(w) for w in words[:at]}))
                    if why:
                        return why
            if codes or call:
                continue
        if _text_only(words):
            # Text put in a file counts when another command here names it.
            # Text said or put in a file, where something here could run it.
            said = words[1:] if w0 in ("echo", "printf") else []
            for t in [" ".join(said)] + said + c.texts:
                why = ""
                if _names_module(t) and python_here:
                    why = _python(t, ours, sure=False)
                if not why and fed and not (python_here and _is_python(t)):
                    why = inner(t)
                if not why and (others or fed):
                    why = another(t)
                # The net under all of this: text that names Agent Voice and
                # something only the person does, in a line that also runs
                # what is not read here (a script by its path, make, node).
                if not why and strangers and _mentions(t) and _PERSONS_WORD.search(t) \
                        and not _is_python(t):
                    why = "in text that something in this line could run"
                if why:
                    return why
            continue
        if any(re.search(r"(?:^|/)agentvoice\0", w) for w in words):
            return "with a name that is only known once it runs"
        if any(_OTHER.fullmatch(_base(w)) for w in words[:4]) and \
                any(_WHOLE_NAME.search(t) for t in words[1:] + c.texts):
            return "it runs code that names Agent Voice"
        for t in c.texts:
            why = inner(t) or another(t) or \
                (_python(t, ours, sure=False) if python_here and _names_module(t) else "")
            if why:
                return why
        if w0 in ("eval", "ssh", "watch", "trap"):       # its words, joined, are a command
            why = inner(" ".join(words[1:]))
            if why:
                return why
        hit = _started(words, ours)
        if hit is not None:
            why = _call(_program(words[hit]), words[hit + 1:], bool(FEEDERS & {_base(w) for w in words[:hit]}))
            if why:
                return why
            if hit and verbs - set(words) and w0 in ("alias", "hash"):
                return "under another name"
            if w0 not in ("find", "fd"):    # which may run something else as well
                continue
        for w in words[1:]:
            why = (inner(w) if re.search(r"\s", w) else "") or another(w)
            if why:
                return why
        # A command that is only known once it runs, with a guarded command's words.
        if HOLE in words[0]:
            if len(words) == 1 and _mentions(text):
                return "in a command that is only known once it runs"
            verb = next((w for w in words[1:] if not w.startswith("-")), "")
            why = _call("", words[1:], False) if verb in GUARDED and (
                _mentions(text) or verb in GROUPS and _CHANGES & set(words)) else ""
            if why:
                return why
    # The program under a name of its own (a link, a copy, a variable), and one
    # of its guarded verbs elsewhere in the line.
    names = {_base(c.words[-1]) for c in cmds if c.words
             and _base(c.words[0]) in ("ln", "cp", "install", "mv")
             and any(_program(w, ours) is not None for w in c.words[1:])}
    for c in cmds if names else ():
        if c.words and any(_base(w) in names for w in c.words) and not _text_only(c.words) \
                and (GUARDED | {"trash", "undo", "skills-folder", "ensure-communal", "preview",
                             "prompt"}) & set(c.words):
            return "under another name"
    return ""


def modules_in_reach(folder: str) -> bool:
    """Whether Python started in `folder` finds Agent Voice's modules."""
    try:
        return any((Path(folder) / p / "agentfs.py").exists() for p in ("", "daemon"))
    except OSError:
        return True
