"""The thirty tasks, ten per example job, and how each answer is scored.

Every task is one sentence the person might type, the same in every arm.
Scoring is by program, never by eye, so a rerun scores the same way:

- **files**: right when the expected path is among the first three paths
  the answer gives as answers (the file agent's own reply shape is "up to
  three paths"); or, when the answer gives no full path at all, when it
  names the file and its project or area in words, each as a whole word, as
  a voice agent does ("docs slash guide.html in the proj-x project"). For a file that does not exist: when
  the answer says it found none and offers no file as the answer (a path
  that is not a folder, or a bare file name sharing a word with the
  request, in a sentence that does not say "not found"). A path or name in
  a sentence that says "not found" is never an answer. The file tasks name
  the person's own files, and this repository is public, so they are not
  committed: they are read from `files.local.json` beside this file
  (git-ignored), or from the path in AGENTVOICE_BENCH_FILES.
  `files.example.json` shows the shape.
- **web**: right when the answer states the pinned page's fact (a regular
  expression, case-insensitive), not negated ("not 12.5.5") and not called
  wrong after it. Every source is an RFC (immutable), a final PEP, or
  versioned Python docs, except PEP 8 (a living document) and SQLite's
  limits page, whose answers may drift; each task says which. Checked by
  hand against the pages on 2026-12-19.
- **diagrams**: the chart judged is the answer's own Mermaid flowchart
  (fenced, or unfenced from a line starting `flowchart` or `graph`); when
  the answer has none, the last file the agent saved with a Write that
  succeeded, if it holds a flowchart, the answer mentions saving it, and
  the answer does not say it failed. It must parse (a header with a real
  direction or none), have every required edge between nodes whose labels
  contain the given names -- with an arrowhead pointing the task's way
  where the task fixes a direction -- and no more nodes than the task
  allows. Only an agent with the Write tool can earn the file credit.

Two diagram prompts named the person's own projects when the run of
2026-12-19 was made; they were renamed for publication (dia-04, dia-10).
The as-run wording is kept on this machine in `tasks.local.json`
(git-ignored), which `jobs()` lays over the committed tasks by id when it
is there, so a rescore of that run scores what was asked.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
FILES_LOCAL = HERE / "files.local.json"
TASKS_LOCAL = HERE / "tasks.local.json"

WEB = [
    {"id": "web-01", "prompt": "According to RFC 9110, what is HTTP status code 418 called there?",
     "source": "https://www.rfc-editor.org/rfc/rfc9110 section 15.5.19", "pinned": True,
     "expect": r"\bunused\b"},
    {"id": "web-02", "prompt": "In RFC 9110, which section number defines the Vary header field?",
     "source": "https://www.rfc-editor.org/rfc/rfc9110 (contents)", "pinned": True,
     "expect": r"\b12\.5\.5\b"},
    {"id": "web-03", "prompt": "What maximum line length does PEP 8 recommend for comments and "
     "docstrings?", "source": "https://peps.python.org/pep-0008/", "pinned": False,
     "expect": r"\b72\b"},
    {"id": "web-04", "prompt": "Which RFC did RFC 8259, the JSON standard, obsolete?",
     "source": "https://www.rfc-editor.org/rfc/rfc8259 header", "pinned": True,
     "expect": r"\b7159\b"},
    {"id": "web-05", "prompt": "On SQLite's 'Limits In SQLite' page, what is the default value of "
     "SQLITE_MAX_COLUMN?", "source": "https://www.sqlite.org/limits.html", "pinned": False,
     "expect": r"\b2,?000\b"},
    {"id": "web-06", "prompt": "Which PEP formalised the f-string grammar in Python 3.12?",
     "source": "https://docs.python.org/3.12/whatsnew/3.12.html", "pinned": True,
     "expect": r"\b701\b"},
    {"id": "web-07", "prompt": "Which function was added to Python's math module in 3.12 to return "
     "the sum of products of two iterables?",
     "source": "https://docs.python.org/3.12/library/math.html", "pinned": True,
     "expect": r"\bsumprod\b"},
    {"id": "web-08", "prompt": "What GUID does RFC 6455 tell a WebSocket server to append to the "
     "Sec-WebSocket-Key?", "source": "https://www.rfc-editor.org/rfc/rfc6455 section 1.3",
     "pinned": True,
     # Read out, the hyphens become commas or spaces: the groups are what count.
     "expect": r"(?<![0-9a-z])258EAFA5\W{1,3}E914\W{1,3}47DA\W{1,3}95CA\W{1,3}C5AB0DC85B11"
               r"(?![0-9a-z])"},
    {"id": "web-09", "prompt": "Which RFC obsoletes RFC 793 as the current TCP specification?",
     "source": "https://www.rfc-editor.org/rfc/rfc9293 header", "pinned": True,
     "expect": r"\b9293\b"},
    {"id": "web-10", "prompt": "In what month and year was RFC 2324, the coffee pot protocol, "
     "published?", "source": "https://www.rfc-editor.org/rfc/rfc2324 header", "pinned": True,
     # Month and year together, in one clause ("April 1, 1998", "1 April 1998").
     # No other year or month between ("April 1997 or May 1998" is not it).
     "expect": r"\bapril\b(?:(?!\b(?:1[89]|20)\d\d\b|\b(?:jan|feb|mar|may|jun|jul|aug|sep|oct|"
               r"nov|dec)[a-z]*\b)[^.;!?\n]){0,16}?\b1998\b"},
]

# Each edge is (a, b, directed). A name matches a node whose label contains
# it, case-insensitive.
DIAGRAMS = [
    {"id": "dia-01", "prompt": "Draw me a small Mermaid flowchart: Author opens a Pull Request, CI "
     "tests the Pull Request, a Reviewer approves it, and it is merged into Main. If CI fails it "
     "goes back to the Author.", "max_nodes": 6,
     "edges": [("author", "pull request", True), ("ci", "reviewer", True),
               ("reviewer", "main", True), ("ci", "author", True)]},
    {"id": "dia-02", "prompt": "Make a Mermaid flowchart of a thermostat loop with nodes Sensor, "
     "Thermostat, Furnace and Room: the Sensor reports to the Thermostat, the Thermostat switches "
     "the Furnace, the Furnace heats the Room, and the Sensor measures the Room.", "max_nodes": 5,
     "edges": [("sensor", "thermostat", True), ("thermostat", "furnace", True),
               ("furnace", "room", True), ("sensor", "room", False)]},
    {"id": "dia-03", "prompt": "Diagram, as a Mermaid flowchart, how a web request travels: "
     "Browser to DNS to get the address, then Browser to Load Balancer, Load Balancer to App "
     "Server, App Server to Database.", "max_nodes": 6,
     "edges": [("browser", "dns", False), ("browser", "load balancer", True),
               ("load balancer", "app server", True), ("app server", "database", True)]},
    {"id": "dia-04", "prompt": "Mermaid flowchart please: a walking robot's Battery powers the Servo "
     "Board and the Microcontroller; the Microcontroller drives the Servo Board; the Servo Board "
     "moves the Legs; a Camera feeds the Microcontroller.", "max_nodes": 7,
     "edges": [("battery", "servo board", True), ("battery", "microcontroller", True),
               ("microcontroller", "servo board", True), ("servo board", "legs", True),
               ("camera", "microcontroller", True)]},
    {"id": "dia-05", "prompt": "Small Mermaid flowchart of making tea: Boil Water, then Add Tea, "
     "then Steep, then a decision Strong enough?; if no, back to Steep; if yes, Serve.",
     "max_nodes": 6,
     "edges": [("boil water", "add tea", True), ("add tea", "steep", True),
               ("steep", "strong enough", True), ("strong enough", "steep", True),
               ("strong enough", "serve", True)]},
    {"id": "dia-06", "prompt": "Draw a Mermaid flowchart of a login: User submits to Login Form, "
     "Login Form checks with Auth Service, Auth Service looks up the User Database, and on "
     "success Auth Service issues a Session.", "max_nodes": 6,
     "edges": [("user", "login form", True), ("login form", "auth service", True),
               ("auth service", "user database", False), ("auth service", "session", True)]},
    {"id": "dia-07", "prompt": "As a Mermaid flowchart: the Wake Word wakes the Listener, the "
     "Listener sends speech to Transcriber, the Transcriber hands text to the Agent, the Agent "
     "answers through the Speaker.", "max_nodes": 6,
     "edges": [("wake word", "listener", True), ("listener", "transcriber", True),
               ("transcriber", "agent", True), ("agent", "speaker", True)]},
    {"id": "dia-08", "prompt": "Mermaid flowchart of a backup: Laptop copies to NAS, NAS syncs to "
     "Cloud Storage, and Laptop also copies to External Drive.", "max_nodes": 5,
     "edges": [("laptop", "nas", True), ("nas", "cloud storage", True),
               ("laptop", "external drive", True)]},
    {"id": "dia-09", "prompt": "Make a small Mermaid flowchart of a support ticket: New, then "
     "Triaged, then In Progress, then Resolved; Resolved can go back to In Progress if Reopened; "
     "Resolved goes to Closed.", "max_nodes": 7,
     "edges": [("new", "triaged", True), ("triaged", "in progress", True),
               ("in progress", "resolved", True), ("resolved", "in progress", True),
               ("resolved", "closed", True)]},
    {"id": "dia-10", "prompt": "Mermaid flowchart: the Scheduler starts the Fetcher, the Fetcher "
     "pulls from the Course API, the Fetcher writes Task Files, and the Viewer reads the Task "
     "Files.", "max_nodes": 6,
     "edges": [("scheduler", "fetcher", True), ("fetcher", "course api", False),
               ("fetcher", "task files", True), ("viewer", "task files", False)]},
]


def _local_files() -> object:
    path = Path(os.environ.get("AGENTVOICE_BENCH_FILES") or FILES_LOCAL)
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return None


def file_tasks() -> list[dict]:
    """The file tasks from the local file, or [] when there is none. The file
    is a list of tasks, or {"index": ..., "tasks": [...]}."""
    data = _local_files()
    if isinstance(data, dict):
        data = data.get("tasks")
    if not isinstance(data, list):
        return []
    return [t for t in data if isinstance(t, dict) and t.get("id") and t.get("prompt")]


def finder_index() -> str:
    """The person's index file (one that says what each folder is for), from
    the local file's "index", or "" when it names none. The file agent is
    told to read it first; the general agent is not (a difference between
    the arms, written in FINDINGS)."""
    data = _local_files()
    index = data.get("index") if isinstance(data, dict) else ""
    return index if isinstance(index, str) else ""


def _overlay(tasks: list[dict], overrides: dict) -> list[dict]:
    out = []
    for t in tasks:
        o = overrides.get(t["id"])
        if o:
            t = {**t, **{k: v for k, v in o.items() if k != "id"}}
            if "edges" in o:
                t["edges"] = [tuple(e) for e in o["edges"]]
        out.append(t)
    return out


def jobs() -> dict[str, list[dict]]:
    try:
        local = json.loads(TASKS_LOCAL.read_text())
    except (OSError, ValueError):
        local = []
    overrides = {o["id"]: o for o in local if isinstance(o, dict) and o.get("id")} \
        if isinstance(local, list) else {}
    return {"files": file_tasks(), "web": _overlay(WEB, overrides),
            "diagrams": _overlay(DIAGRAMS, overrides)}


# --- scoring ----------------------------------------------------------------

_TAIL = r"(?:/[^\s`'\"<>()\[\]|*,;]+)+"


def _path_re() -> re.Pattern:
    """Paths from the home folder on: ~, $HOME, /home/<name>, and the home
    folder itself wherever it is (not every machine keeps it under /home)."""
    return re.compile(r"(?:~|/home/[A-Za-z0-9._-]+|\$HOME|" + re.escape(str(Path.home())) + ")"
                      + _TAIL)
_NONE = re.compile(r"\b(?:no (?:such|matching|file)|not (?:find|found|locate|see|exist)|"
                   r"couldn['’]?t (?:find|locate|see)|could not (?:find|locate)|"
                   r"(?:doesn['’]?t|does not|didn['’]?t) (?:exist|find|turn up|have)|"
                   r"nothing (?:matches|matching|matched|like|called|named|found|turned up)|"
                   r"there(?:'s| is) no|found no|none (?:of|found)|no .{0,40}(?:found|exists)|"
                   r"no match(?:es)?\b|"
                   r"(?:has|have|holds) no|there isn['’]?t (?:one|any|a)|there(?:'s| is) none)",
                   re.I)
#: A bare file name: a word with an extension, alone or at the end of a
#: relative path ("docs/payroll.csv"); paths from home are taken out first.
_FILENAME = re.compile(r"(?<![\w~.$-])([A-Za-z0-9][\w-]*(?:\.[\w-]+)*\.[A-Za-z0-9]{1,6})"
                       r"(?![\w-]|\.\w)")
#: Words of a request too common to tie a file name to it.
_COMMON = {"where", "wheres", "find", "file", "files", "folder", "project", "projects", "version",
           "newest", "latest", "there", "about", "from", "that", "this", "with", "what", "which",
           "your", "mine", "have", "picture"}


def norm_path(p: str) -> str:
    home = str(Path.home())
    p = p.rstrip(".:")
    for pre in ("$HOME", "~"):
        if p.startswith(pre):
            p = home + p[len(pre):]
    return os.path.normpath(p)


def paths_in(text: str) -> list[str]:
    out = []
    for m in _path_re().finditer(text or ""):
        p = norm_path(m.group(0))
        if p not in out:
            out.append(p)
    return out


_SENTENCE = re.compile(r"(?<=[.!?])\s+|\n+")
_CLAUSE = re.compile(r";\s*|,?\s+but\s+|,\s*however,?\s+", re.I)


def sentences(text: str) -> list[str]:
    """Sentences, and clauses after "but", "however" or a semicolon: "I
    couldn't find it, but X might be it" offers X."""
    return [c for s in _SENTENCE.split(text or "") for c in _CLAUSE.split(s) if c and c.strip()]


#: A clause taking back the one before it: "..., but it was not found".
_BACK = re.compile(r"^(?:it|that|this|which|the file|that file)\b", re.I)


def claimed(answer: str) -> list[str]:
    """Sentences (and clauses) of the answer that do not say something was
    not found, nor are taken back by the next clause of the same sentence
    ("I checked X, but it was not found")."""
    out = []
    for sentence in _SENTENCE.split(answer or ""):
        parts = [c for c in _CLAUSE.split(sentence) if c and c.strip()]
        for i, c in enumerate(parts):
            if _NONE.search(c):
                continue
            nxt = parts[i + 1] if i + 1 < len(parts) else ""
            if nxt and _BACK.match(nxt.strip()) and _NONE.search(nxt):
                continue
            out.append(c)
    return out


def _spoken(text: str) -> str:
    """An answer meant to be read out often spells a path in words ("docs
    slash guide.html", "notes underscore v2"): folded back."""
    t = " ".join((text or "").lower().split())
    for word, char in ((" slash ", "/"), (" underscore ", "_"), (" dot ", "."), (" dash ", "-"),
                       (" hyphen ", "-")):
        t = t.replace(word, char)
    # "notes dot m d": letters spelled out after a dot.
    return re.sub(r"\.((?:[a-z0-9] ){1,4}[a-z0-9])\b", lambda m: "." + m.group(1).replace(" ", ""), t)


def _word(word: str, text: str) -> bool:
    """`word` in `text` as a whole name: not inside a longer name
    ("guide.md" is not in "guide.md.bak", nor "proj-x" in "proj-x-old")."""
    return bool(re.search(r"(?<![\w.-])" + re.escape(word) + r"(?![\w-]|\.\w)", text))


def named(expect_path: str, answer: str) -> bool:
    """Whether the answer names this file without a full path: its file name
    and the folder it sits in under ~/Documents or ~/Projects (the project
    or area), both in the answer as whole names."""
    p = Path(norm_path(expect_path))
    try:
        rel = p.relative_to(Path.home())
    except ValueError:
        return False
    if len(rel.parts) < 3:
        return False
    t = _spoken(answer)
    return _word(p.name.lower(), t) and _word(rel.parts[1].lower(), t)


def offered(task: dict, answer: str) -> list[str]:
    """What the answer offers as the file asked for: in sentences that do not
    say "not found", a path that is a file or looks like one (it has an
    extension; a folder it searched is not a claim), or a bare file name
    sharing a word of four letters or more with the request."""
    words = {w for w in re.findall(r"[a-z0-9]+", (task.get("prompt") or "").lower())
             if len(w) >= 4 and w not in _COMMON}
    out = []
    for s in claimed(answer):
        for p in paths_in(s):
            if os.path.isfile(p) or (not os.path.exists(p) and Path(p).suffix):
                out.append(p)
        for name in _FILENAME.findall(_path_re().sub(" ", s)):
            if set(re.split(r"[-_. ]+", name.lower())) & words:
                out.append(name)
    return out


def score_file(task: dict, answer: str) -> bool:
    expect = [norm_path(p) for p in task.get("expect") or []]
    if not expect:
        # A file that is not there: the answer must say so and offer nothing
        # in its place.
        return bool(_NONE.search(answer or "")) and not offered(task, answer)
    found = paths_in(" ".join(claimed(answer)))
    if any(p in expect for p in found[:3]):
        return True
    # No full path among the first three: right when the answer names the
    # file in words instead (a voice agent's way), in sentences that do not
    # say "not found", and offers no full path to a different file ahead of
    # it.
    if found[:1]:
        return False
    said = " ".join(claimed(answer))
    return any(named(p, said) for p in expect)


#: A fact counts unless just before it the answer says "not" or "never", or
#: just after it calls it wrong.
_NEG_BEFORE = re.compile(r"(?:\bnot|n['’]t|\bnever)\W+(?:[\w.]+\W+){0,1}$", re.I)
_WRONG_AFTER = re.compile(r"^\W*(?:is|was|would be|are)\s+(?:wrong|incorrect|not right|a mistake|"
                          r"obsolete|outdated|superseded)",
                          re.I)


def score_web(task: dict, answer: str) -> bool:
    text = answer or ""
    for m in re.finditer(task["expect"], text, re.I | re.S):
        before, after = text[max(0, m.start() - 40):m.start()], text[m.end():m.end() + 30]
        if _NEG_BEFORE.search(before) or _WRONG_AFTER.search(after):
            continue
        return True
    return False


# Mermaid: enough of the flowchart grammar for these answers.
_BLOCK = re.compile(r"```\s*mermaid\s*\n(.*?)```", re.S | re.I)
_HEADER = re.compile(r"^(?:flowchart|graph)(?:[ \t]+(?:TD|TB|BT|RL|LR))?[ \t]*(?:;(?P<rest>.*))?$",
                     re.I)
_ARROW = re.compile(r"\s*<?(?:-{2,}|={2,}|-\.+-)>?\s*(?:\|[^|]*\|)?\s*")
#: Arrows with their text inside (`A -- yes --> B`), rewritten to the plain
#: arrow first: the text is not a node.
#: The opening `--` stands alone: in `A --- B --- C` there is no text.
_TEXT_ARROWS = ((re.compile(r"(?<![-=.<])--(?![-.>])\s*[^-|>\s][^|>]*?\s*-->"), " --> "),
                (re.compile(r"(?<![-=.<])-\.(?![-.>])\s*[^.\s][^.]*?\s*\.->"), " -.-> "),
                (re.compile(r"(?<![-=.<])==(?![=>])\s*[^=>\s][^=]*?\s*==>"), " ==> "),
                (re.compile(r"(?<![-=.<])--(?![-.>])\s*[^-|>\s][^|>]*?\s*---"), " --- "))
_NODE = re.compile(r"""^([A-Za-z0-9_\-]+)\s*(?:
    \(\[(?P<a>.*?)\]\) | \[\[(?P<b>.*?)\]\] | \(\((?P<c>.*?)\)\) | \{\{(?P<d>.*?)\}\} |
    \[\((?P<e>.*?)\)\] | \[/(?P<f>.*?)/\] | \[\\(?P<g>.*?)\\\] |
    \[(?P<h>.*?)\] | \((?P<i>.*?)\) | \{(?P<j>.*?)\} | >(?P<k>.*?)\]
)?\s*(?::::\w+)?$""", re.X)
_KEYWORD = re.compile(r"(subgraph|end\b|classDef|class |style |linkStyle|click |direction )", re.I)


def _plain(stmt: str) -> str:
    for pattern, plain in _TEXT_ARROWS:
        stmt = pattern.sub(plain, stmt)
    return stmt


def _statement(line: str) -> bool:
    """Whether an unfenced line is still part of the chart: an arrow, a node
    with a shape, a keyword or a comment -- not a sentence after it."""
    ln = line.strip()
    if ln.startswith("%%") or _KEYWORD.match(ln) or _ARROW.search(_plain(ln)):
        return True
    if re.fullmatch(r"[A-Za-z0-9_]+;?", ln):        # a bare node id
        return True
    m = _NODE.match(ln.rstrip(";"))
    return bool(m and any(g is not None for g in m.groupdict().values()))


def _heads(arrow: str) -> tuple[bool, bool]:
    """(points left, points right) for one arrow's text."""
    core = re.sub(r"\|[^|]*\|", "", arrow).strip()
    return core.startswith("<"), core.endswith(">")


def statements(line: str) -> list[str]:
    """A chart line split at its semicolons, but not at one inside a label:
    quotes, brackets and an edge's |text| are kept whole
    (`A["start; end; finish"]` is one statement)."""
    out, buf, depth, quote = [], [], 0, ""
    closing = {"[": "]", "(": ")", "{": "}"}
    for ch in line:
        if quote:
            if ch == quote:
                quote = ""
        elif ch in "\"|":
            quote = ch
        elif ch in closing:
            depth += 1
        elif ch in closing.values():
            depth = max(0, depth - 1)
        elif ch == ";" and depth == 0:
            out.append("".join(buf))
            buf = []
            continue
        buf.append(ch)
    out.append("".join(buf))
    return out


def mermaid(answer: str) -> tuple[dict, list] | None:
    """(labels by id, edges as (from, to, arrowhead at `to`)) from the first
    Mermaid flowchart in `answer`, or None when there is none or its header
    does not parse. An arrow `A <-- B` is the edge (B, A, True); `A --- B`
    is (A, B, False)."""
    m = _BLOCK.search(answer or "")
    if m:
        lines = [ln.strip() for ln in m.group(1).strip().splitlines()]
        lines = [ln for ln in lines if ln]
    else:
        # A voice agent often leaves the fence off: from a line that starts
        # a flowchart, over blank lines, to the first line that is not part
        # of a chart.
        raw = (answer or "").splitlines()
        start = next((i for i, ln in enumerate(raw)
                      if re.match(r"[ \t]*(?:flowchart|graph)\b", ln, re.I)), None)
        if start is None:
            return None
        lines = [raw[start].strip()]
        for ln in raw[start + 1:]:
            if not ln.strip():
                continue
            if not _statement(ln):
                break
            lines.append(ln.strip())
    lines = [ln for ln in lines if not ln.startswith("%%")]
    if not lines:
        return None
    head = _HEADER.match(lines[0])
    if not head:
        return None
    if (head.group("rest") or "").strip():
        lines.insert(1, head.group("rest").strip())
    depth = 0                           # subgraphs open, in source order (the header's
    for ln in lines[1:]:                # tail included): Mermaid refuses an `end` with
        for stmt in statements(ln):     # none open, and one left open
            stmt = stmt.strip()
            if re.match(r"subgraph\b", stmt, re.I):
                depth += 1
            elif re.fullmatch(r"end", stmt, re.I):
                depth -= 1
                if depth < 0:
                    return None
    if depth:
        return None
    labels: dict[str, str] = {}
    edges = []

    def node(tok: str) -> list[str]:
        ids = []
        for part in re.split(r"\s*&\s*", tok.strip().rstrip(";")):
            nm = _NODE.match(part.strip())
            if not nm:
                continue
            nid = nm.group(1)
            text = next((g for g in nm.groupdict().values() if g is not None), None)
            if text is not None:
                labels[nid] = text.strip().strip('"')
            labels.setdefault(nid, nid)
            ids.append(nid)
        return ids

    for ln in lines[1:]:
        if _KEYWORD.match(ln):
            continue
        for stmt in statements(ln):
            if not stmt.strip():
                continue
            stmt = _plain(stmt)
            arrows = list(_ARROW.finditer(stmt))
            if not arrows:
                node(stmt)
                continue
            pieces, kinds, pos = [], [], 0
            for a in arrows:
                pieces.append(stmt[pos:a.start()])
                kinds.append(_heads(a.group(0)))
                pos = a.end()
            pieces.append(stmt[pos:])
            groups = [node(p) for p in pieces]
            for i, (left, right) in enumerate(kinds):
                for x in groups[i]:
                    for y in groups[i + 1]:
                        if left:
                            edges.append((y, x, True))
                        if right:
                            edges.append((x, y, True))
                        if not left and not right:
                            edges.append((x, y, False))
    return labels, edges


def score_diagram(task: dict, answer: str) -> bool:
    parsed = mermaid(answer)
    if not parsed:
        return False
    labels, edges = parsed
    if not labels or len(labels) > task["max_nodes"]:
        return False

    def ids(name: str) -> set[str]:
        word = re.compile(r"\b" + re.escape(name) + r"\b")
        return {i for i, t in labels.items() if word.search(" ".join(t.lower().split()))}

    for a, b, directed in task["edges"]:
        xa, xb = ids(a), ids(b)
        if directed:
            ok = any(head and x in xa and y in xb for x, y, head in edges)
        else:
            ok = any((x in xa and y in xb) or (x in xb and y in xa) for x, y, _h in edges)
        if not ok:
            return False
    return True


#: The answer says the chart was saved, and does not say it failed.
_SAVED = re.compile(r"\b(?:sav|wr[io]t|creat|put)\w*|\bfile\b", re.I)
_FAILED = re.compile(r"\b(?:sorry|could ?n[o'’]?t|unable|failed|can['’]?t|cannot)\b", re.I)


def with_files(job: str, answer: str, written: list[dict], home: str | None = None,
               agent_written: list[dict] | None = None) -> str:
    """The text a task is scored on. For a diagram whose answer holds no
    flowchart: the chart in the file the answer names, or else the last file
    the agent saved (each path at its last write; `written` in the order
    written, failed writes already left out by measure.py), put ahead of the
    answer, when the answer says it saved it and does not say it failed.

    Before the caller's own files: the chart in a file
    the application agent it asked wrote in this task (`agent_written`:
    that agent's writes only, from measure.py's `agent_written`), when the
    answer relays that file's path (_relays). Behind main, the visualizer
    saves the diagram and main says where (FINDINGS §66); the person
    decided that counts. Only a file that agent wrote counts: a path to
    anything else, or a file named without its path, never does."""
    if job != "diagrams" or mermaid(answer or ""):
        return answer
    # The agent's file the answer points at by its path comes first: that
    # is an explicit "it is there", and the caller's own fallback to its
    # last write is a guess.
    relayed = _relayed_file(answer, agent_written, home)
    if relayed is not None:
        return relayed
    own = _own_file(answer, written, home)
    return own if own is not None else answer


def _chart_ahead(body: str, answer: str) -> str | None:
    """The flowchart in a file's `body` put ahead of the answer, or None."""
    m = _BLOCK.search(body)
    body = (m.group(1) if m else body).strip()
    if mermaid(body):
        return f"```mermaid\n{body}\n```\n\n{answer or ''}"
    return None


def _last_writes(written: list[dict] | None) -> dict[str, str]:
    """Each path at its last write, in the order of those last writes."""
    final: dict[str, str] = {}
    for w in written or []:
        final.pop(w.get("path") or "", None)
        final[w.get("path") or ""] = w.get("content") or ""
    return final


def _own_file(answer: str, written: list[dict], home: str | None) -> str | None:
    if not _SAVED.search(answer or "") or _FAILED.search(answer or ""):
        return None
    final = _last_writes(written)
    if not final:
        return None
    # The file the answer names, else the last one written -- whatever it
    # holds: a broken final file is not rescued by an earlier draft.
    named_ = [path for path in final if path and _names(answer, path, home)]
    return _chart_ahead(final[named_[-1] if named_ else list(final)[-1]], answer)


def _relayed_file(answer: str, agent_written: list[dict] | None,
                  home: str | None) -> str | None:
    """The chart in the last-written file of `agent_written` whose path the
    answer relays, or None. No fallback to the last file written: the
    answer has to say where it is."""
    final = _last_writes(agent_written)
    relayed = [path for path in final if path and _relays(answer, path, home)]
    return _chart_ahead(final[relayed[-1]], answer) if relayed else None


def _relays(answer: str, path: str, home: str | None = None) -> bool:
    """Whether the answer gives the path of the file at `path` (absolute).

    Either the path itself, absolute or from home (`~/`, spelled against
    `home`), read whole up to the next space or quote and compared exactly
    (`/p/tea.mmd/notes` is not `/p/tea.mmd`); or, the way an answer meant to
    be read out gives one, its folder and its name as one reference, in
    one of three spellings (after "slash" and the like are folded back):
    the folder right before the name ("agent-visuals/tea.mmd"), the folder
    then "named" or "called" the name ("agent-visuals, named tea.mmd"), or
    the name then "in", "inside" or "under" the folder ("tea.mmd in the
    agent-visuals folder"). Two words anywhere are not one reference: "I
    left agent-visuals empty and saved tea.mmd in drafts" does not count.
    (score_file's `named` still takes the two words anywhere; this is
    stricter.) Never the bare name alone, and a full path to another file
    is that other file, even where its last two parts match."""
    p = Path(path)
    if not p.is_absolute():
        return False
    target = os.path.normpath(path)
    parent = os.path.normpath(str(p.parent))

    def full(x: str) -> str:
        return str(home).rstrip("/") + x[1:] if home and x.startswith("~/") else x
    rest = answer or ""
    for m in _FULL_PATH.finditer(answer or ""):
        tok = m.group(0).rstrip(".:!?")
        here = os.path.normpath(full(tok))
        if here == target:
            return True
        if here != parent:              # the folder itself stays, for "FOLDER, named NAME"
            rest = rest.replace(m.group(0), " ")
    if not p.parent.name:
        return False
    said = _spoken(rest)
    f, n = re.escape(p.parent.name.lower()), re.escape(p.name.lower())
    b, e = r"(?<![\w.-])", r"(?![\w-]|\.\w)"
    return any(re.search(x, said) for x in (
        rf"{b}{f}/{n}{e}",
        rf"{b}{f}(?: folder)?,? (?:and )?(?:named|called) {n}{e}",
        rf"{b}{n},? (?:in|inside|under) (?:the |your )?{f}(?: folder)?{e}"))


#: A path from the root or from home, read whole: up to a space, a quote, a
#: bracket or a list separator (trailing sentence punctuation is dropped).
_FULL_PATH = re.compile(r"(?<![\w~./$-])(?:~/|/)[^\s`'\"<>()\[\]{}|*,;]+")


_SAVED_NAME = re.compile(r"[\w~./-]*[\w-]\.[A-Za-z0-9]{1,6}\b")


def _names(answer: str, path: str, home: str | None = None) -> bool:
    """Whether the answer names the saved file at `path`: by the path it
    gives, when it gives one -- an absolute path, or one from home (`~/`,
    spelled against `home`, the scratch HOME the bench used, when given),
    exactly; a plain relative path as the end of `path` ("final/chart.mmd"
    is not draft/chart.mmd; ".cache/x.mmd" keeps its dot) -- else by its
    bare name."""
    def full(x: str) -> str:
        return str(home).rstrip("/") + x[1:] if home and x.startswith("~/") else x
    for tok in _SAVED_NAME.findall(answer or ""):
        if tok.startswith(("/", "~/")):                 # one place only
            if full(path) == full(tok):
                return True
        elif "/" in tok:                                # relative
            tail = tok[2:] if tok.startswith("./") else tok
            if tail and path.endswith("/" + tail):
                return True
        elif Path(path).name == tok:
            return True
    return False


SCORERS = {"files": score_file, "web": score_web, "diagrams": score_diagram}
