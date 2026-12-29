"""The Guide's own search (app agents v2): words in, short passages out.

No agent on Claude Code has Glob or Grep any more (permission_hook.
SEARCH_REFUSED): what one would return cannot be checked before it runs. This
is what the Guide looks things up with instead, through `guide_search` on its
own server (tour_mcp.py). It is safe by what it cannot be asked:

- **the files are GUIDE_FILES**, written here and nowhere else. The caller
  gives words, never a path, a glob, a pattern or a file name: what it sends
  is cut to letters and digits and only ever compared with words;
- **each file is Agent Voice's own**, inside its checkout or its installed
  copy. One that is a link, is reached through one, is missing, too large or
  unreadable is left out. Nothing of the person's is on the list: no
  settings, notes, chats or data folder;
- **everything is capped**: the words, the passages, the text and the time;
- **it always answers in a sentence**, never with an exception.

Matching is plain Python: a passage scores by the words it shares with the
question, a rare word counting for more than a common one, and a little for
those elsewhere under its heading: the paragraph that answers "uninstall"
says "remove", beside the command that says the other.
"""
from __future__ import annotations

import json
import math
import re
import stat
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

#: Every file it may read, relative to ROOT. What a new person asks is
#: answered in these three: the README, making, approving and fixing an application agent, and
#: what each setting does (the manifest's labels and descriptions, the words
#: the settings window shows). Left out: SECURITY.md, CODEBASE.md, the drafts
#: and the changelog, which are written for whoever changes the code.
#: install.sh copies each beside the installed daemon; a test holds the two
#: together.
GUIDE_FILES = ("README.md", "docs/app-agents/running.md", "manifest.json")
#: What a match in a file counts for, when not 1: the second is long, about one
#: subject, and would crowd out the README on every other.
FILE_WEIGHT = {"docs/app-agents/running.md": 0.6}

TEXT_MAX = 200          #: characters of the question that are looked at
WORDS_MAX = 12          #: different words of it that are searched for
RESULTS_MAX = 4
PASSAGE_MAX = 700       #: characters of one passage
TOTAL_MAX = 2600        #: characters of the whole answer
FILE_MAX = 200_000      #: bytes; a guide file larger than this is not one
TIME_S = 2.0
NEAR = 0.3              #: what a word elsewhere under the heading counts for,
NEAR_MAX = 12           #: unless more passages than this share the heading

NOTHING = ("Nothing in Agent Voice's own guides matches those words. Try other words once; "
           "if that finds nothing either, say you do not know.")
NO_WORDS = "Give two to six plain words to look for, like: mute microphone call."
FAILED = "The guides could not be searched just now. Say you do not know rather than guess."

#: Words too common in a question to tell one passage from another.
_COMMON = frozenset(
    "a about agent agents all am an and any are as at be been but by can could did do does for "
    "from get got had has have how i if in into is it its just like me my no not of on one only or our out "
    "please should so some tell than that the their them then there these they this to too up "
    "us use using voice want was we were what when where which who why will with would you "
    "your".split())
_WORD = re.compile(r"[a-z0-9]+")
_IMAGE = re.compile(r"!\[[^\]]*\]\([^)]*\)")
_LINK = re.compile(r"\[([^\]]*)\]\([^)]*\)")
_HEADING = re.compile(r"#{1,6}\s+(.*)")
#: A new passage begins at a list item or a table row, so one row is one hit.
_ITEM = re.compile(r"\s{0,3}(?:[-*]\s|\d+\.\s|\|)")
_RULE = re.compile(r"[|\s:-]+")


def _stem(word: str) -> str:
    """A word without its ending, so "muting" finds "mute"."""
    for end in ("ing", "ed", "es", "s"):
        if word.endswith(end) and len(word) - len(end) >= 3 and not word.endswith("ss"):
            word = word[:-len(end)]
            if len(word) > 3 and word[-1] == word[-2] and end in ("ing", "ed"):
                word = word[:-1]
            break
    return word[:-1] if len(word) > 3 and word.endswith("e") else word


def _words(text: str) -> list[str]:
    return [_stem(w) for w in _WORD.findall(text.lower().replace("'", "").replace("’", ""))]


def asked_for(words: str) -> list[str]:
    """The words of a question worth searching for, each once, capped."""
    found = [w for w in _WORD.findall(words[:TEXT_MAX].lower().replace("'", "").replace("’", ""))
             if len(w) > 1 and w not in _COMMON]
    return list(dict.fromkeys(_stem(w) for w in found))[:WORDS_MAX]


def _read(root: Path, name: str) -> str:
    """One listed file's text, or "" when it is not plainly ours: reached
    through a link, not a regular file, too large, missing or unreadable."""
    path = root / name
    try:
        if path.resolve(strict=True) != root.resolve() / name:
            return ""
        st = path.lstat()
        if not stat.S_ISREG(st.st_mode) or st.st_size > FILE_MAX:
            return ""
        return path.read_text(encoding="utf-8")
    except (OSError, ValueError, RuntimeError):
        return ""


def _cut(text: str) -> str:
    return text if len(text) <= PASSAGE_MAX else text[:PASSAGE_MAX - 1].rstrip() + "…"


def _markdown(text: str) -> list[tuple[str, str]]:
    """(heading, passage) for each paragraph, list item and table row."""
    out: list[tuple[str, str]] = []
    heading, lines, fenced = "", [], False

    def flush(joint=" "):
        body = joint.join(" ".join(x.split()) for x in lines if x.strip())
        # Fewer than four words is a contents line or an empty cell, no answer.
        if len(body.split()) > 3 and not _RULE.fullmatch(body):
            out.append((heading, _cut(body)))
        lines.clear()

    for line in _IMAGE.sub("", text).splitlines():
        if line.lstrip().startswith("```"):
            # A block of commands keeps its lines: two run together are one
            # wrong command.
            flush("\n" if fenced else " ")
            fenced = not fenced
            continue
        if not fenced:
            m = _HEADING.fullmatch(line)
            if m or not line.strip() or _ITEM.match(line):
                flush()
            if m:
                heading = m.group(1).strip()
                continue
        lines.append(_LINK.sub(r"\1", line))
    flush()
    return out


def _settings(text: str) -> list[tuple[str, str]]:
    """(label, what it does) for each setting the Guide can light, with the
    id that lights it: it never describes one it cannot show."""
    import guide_points
    can_light = guide_points.catalogue()
    out = []
    for s in json.loads(text)["barWidget"]["schema"]:
        target = f"setting:{s.get('key')}"
        what = " ".join(str(s.get("description") or "").split())
        if what and target in can_light:
            out.append((f"{s.get('label') or s['key']} (a setting; show {target})", _cut(what)))
    return out


def passages(root: Path) -> list[tuple[str, str, str]]:
    """(file, heading, passage) for every guide file that can be read. One
    that cannot be made sense of is left out, not the others with it."""
    out = []
    for name in GUIDE_FILES:
        text = _read(root, name)
        try:
            found = _settings(text) if name.endswith(".json") and text else _markdown(text)
        except Exception:               # noqa: BLE001 -- that file only
            continue
        out += [(name, heading, body) for heading, body in found]
    return out


def _search(words: str, root: Path, clock) -> str:
    until = clock() + TIME_S
    wanted = asked_for(words)
    if not wanted:
        return NO_WORDS
    rows = []
    for name, heading, body in passages(root):
        if clock() > until:
            return FAILED
        rows.append((name, heading, body, set(_words(heading)), set(_words(body))))
    weight = {w: math.log(1 + len(rows) / (1 + sum(w in h or w in b for *_, h, b in rows)))
              for w in wanted}
    under: dict[tuple[str, str], list[set[str]]] = {}
    for name, heading, _body, in_heading, in_body in rows:
        under.setdefault((name, heading), []).append(in_heading | in_body)
    # One shared word of several is chance, not an answer.
    least = 1 if len(wanted) < 3 else 2
    scored = []
    for n, (name, heading, body, in_heading, in_body) in enumerate(rows):
        hits = [w for w in wanted if w in in_heading or w in in_body]
        beside = under[name, heading] if len(under[name, heading]) <= NEAR_MAX else []
        near = [w for w in wanted if w not in hits and any(w in b for b in beside)]
        if hits and len(hits) + len(near) >= least:
            score = sum(weight[w] * (1.0 + 0.5 * (w in in_heading)) for w in hits) \
                + sum(weight[w] * NEAR for w in near)
            score *= FILE_WEIGHT.get(name, 1.0)
            scored.append((-score, n, f"{name}, “{heading}”:\n{body}"))
    if clock() > until:
        return FAILED
    out, size = [], 0
    for _score, _n, text in sorted(scored)[:RESULTS_MAX]:
        if size + len(text) + 2 > TOTAL_MAX:
            break
        out.append(text)
        size += len(text) + 2
    return "\n\n".join(out) or NOTHING


def search(words, root: Path = ROOT, clock=time.monotonic) -> str:
    """The best passages for these words, or one sentence saying why none."""
    if not isinstance(words, str):
        return NO_WORDS
    try:
        return _search(words, root, clock)
    except Exception:                   # noqa: BLE001 -- a sentence, never a traceback
        return FAILED
