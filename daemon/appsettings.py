"""An application agent's settings: the file that says which there are, and
what the person chose (the app agents v2 contract, sections 3 and 5).

Two halves.

**The settings file** (`load_page`) is part of the agent's folder and so of its
approval. It is untrusted until checked: the frozen schema, then what a schema
cannot say. It holds no code, commands, addresses or layout.

**The choices** live in `DATA/app-agents/<id>/choices.json`, sealed with the
key approvals are made with. This is a guard: some settings are rules Agent
Voice holds the agent to. So a file that is missing, broken, too new, made for
another settings page or out of range stops the agent, and says why; a default
is never used to get past one. `change` is the only writer (with the watch
tools for `watches.json`), always for the person: the daemon has checked that
the settings page asked, or that the person answered a card. What a rule allows
is only ever widened by an answer that repeats the exact request
(`loosens`, then `confirm`).

What the seal does not catch: an old sealed file put back, by something that
can write there. Like the approvals and the key, that rests on the guards
(permission_hook.private_store_check).

Nothing here raises for its caller: every failure is an answer that refuses.
"""
from __future__ import annotations

import errno
import fcntl
import difflib
import functools
import hashlib
import hmac
import json
import os
import re
import secrets
import stat
import time
from contextlib import contextmanager
from pathlib import Path

import appagents
import callerword
import paths

#: At most this much of a request, or of either saved file.
BYTES_MAX = 256 * 1024
LOCK_WAIT_S = 5.0
ITEMS_MAX = 32
TARGET_MAX = 4096
#: How long a stopped watch can be brought back.
RESTORE_S = 600
STEPS_MAX = 200

#: The parts that have a value, and so a place in choices.json.
VALUE_PARTS = ("switch", "choice", "menu", "slider", "number", "path-list", "folder", "text",
               "text-list", "note-list", "time-range", "schedule", "table")
KNOWN_PARTS = VALUE_PARTS + ("status", "button", "job-list", "info", "picture")
#: Beside a rule about files, an agent's tools may be nothing but these (A in
#: the contract): any other could go round it.
FILE_RULE_TOOLS = ("read", "edit", "web", "index", "watch")

#: What a section kept per watch may hold: key -> (part, value when left out).
WATCH_KEYS = {"finished": ("switch", True), "answer": ("switch", True), "error": ("switch", True),
              "stuck": ("switch", True), "stuckAfter": ("slider", 10),
              "desktop": ("switch", True), "phone": ("switch", True),
              "phoneText": ("choice", "that"), "quietOn": ("switch", False),
              "quiet": ("time-range", ["23:00", "07:00"]), "every": ("choice", "30s"),
              "test": ("button", None)}
WATCH_OPTIONS = {"phoneText": ("that", "what"), "every": ("10s", "30s", "1m", "5m")}
KINDS = ("session", "program", "file", "window")

_KEY = re.compile(r"[a-z][A-Za-z0-9]{0,31}")
_ID = re.compile(r"[a-z0-9][a-z0-9-]{0,47}")
_FP = re.compile(r"[0-9a-f]{32}")
_ITEM = re.compile(r"w[0-9a-f]{8}")
_MONITOR = re.compile(r"main|[A-Za-z0-9][A-Za-z0-9._-]{0,31}")
_NOTE = re.compile(r"[a-z0-9][a-z0-9-]{0,47}@(?:0|[1-9][0-9]{0,15})")
_BY = re.compile(r"you|[a-z0-9][a-z0-9-]{0,47}")


class Page(dict):
    """A settings file as checked. `manifest` is the one it was checked
    against, for what a chosen folder has to lie inside. A copy made without
    it judges every folder as not fitting."""
    manifest: dict | None = None


# --- the settings file -----------------------------------------------------------

def parts_of(page, per_item: bool = False) -> list[dict]:
    """The parts kept for the agent itself, or those kept for each watch."""
    if not isinstance(page, dict):
        return []
    return [p for s in page["sections"] if ("for" in s) == per_item for p in s["parts"]]


def settable(page, per_item: bool = False) -> dict[str, dict]:
    return {p["key"]: p for p in parts_of(page, per_item) if p["part"] in VALUE_PARTS}


def rule_parts(page) -> dict[str, dict]:
    """{rule: its part}."""
    return {p["rule"]: p for p in parts_of(page) if "rule" in p}


def does_part(page, does: str) -> dict | None:
    return next((p for per in (False, True) for p in parts_of(page, per)
                 if p.get("does") == does), None)


def load_page(raw: bytes, manifest: dict) -> tuple[Page | None, list[str], list[str]]:
    """(the page, why it is refused, what is only worth saying). The page is
    None whenever there is a reason to refuse."""
    try:
        return _load_page(raw, manifest)
    except Exception as e:  # noqa: BLE001 -- a file that breaks the check is refused
        return None, [f"it cannot be checked ({type(e).__name__})"], []


def _load_page(raw, manifest):
    if not isinstance(raw, bytes) or len(raw) > appagents.SETTINGS_BYTES_MAX:
        return None, [f"it is larger than {appagents.SETTINGS_BYTES_MAX} bytes"], []
    try:
        value = appagents._json(raw.decode("utf-8"))
    except (ValueError, RecursionError) as e:
        return None, [f"it cannot be read as JSON ({str(e)[:80]})"], []
    schema = appagents._schema_2("SETTINGS")
    if schema is None:
        return None, ["its format cannot be read, so it cannot be checked"], []
    wrong = appagents._errors(value, schema, schema)
    if wrong:
        return None, [_name_part(w, value) for w in wrong[:8]], []
    page, notes = Page(value), []
    page["sections"] = [dict(s) for s in value["sections"]]
    for section in page["sections"]:
        section["parts"] = [_known_part(p, notes) for p in section["parts"]]
    page.manifest = manifest
    # Judged with the unknown parts as they came, so a rule on one refuses.
    wrong = _page_rules(value, page, manifest)
    return (None, wrong[:8], notes) if wrong else (page, [], notes)


_AT = re.compile(r"^sections\[(\d+)\]\.parts\[(\d+)\]")


def _name_part(why: str, value) -> str:
    """A reason that says only `sections[1].parts[2]`, with that part's own key
    in front: nobody counts boxes."""
    at = _AT.match(why)
    try:
        key = value["sections"][int(at[1])]["parts"][int(at[2])]["key"]
        return f"{key}: {why}" if _KEY.fullmatch(key) else why
    except (TypeError, KeyError, IndexError):
        return why


def explain(page, can_hold) -> list[dict]:
    """What each setting comes to, for whoever is writing the file: the check
    is otherwise silent about a rule left off, and a setting that looks like a
    limit is then only words to the agent. `can_hold(rule)` is "" or why the
    program can't."""
    out = []
    for section in page["sections"]:
        for p in section["parts"]:
            if p["part"] not in KNOWN_PARTS:
                continue
            if "rule" in p:
                why = can_hold(p["rule"])
                how, says = "rule", f"a rule, {p['rule']}: " + (
                    f"NOT held, so the agent would not start ({why})" if why
                    else "Agent Voice holds the agent to it")
            elif "does" in p:
                how, says = "does", f"done by Agent Voice itself ({p['does']})"
            elif "for" in section:
                how, says = "item", "kept for each item in the list, used by Agent Voice"
            elif p["part"] in VALUE_PARTS:
                how, says = "told", "only told to the agent, nothing holds it to this" + _could(p, page)
            else:
                how, says = "shown", "shown on the page, nothing to set"
            out.append({"key": p["key"], "label": p.get("label", p["key"]), "how": how, "says": says})
    return out


_ABOUT_FILES = re.compile(r"file|open|read|document|page", re.I)


def _could(p: dict, page) -> str:
    """The line that would make Agent Voice hold this setting, "" when there is
    none: a rule left off is no mistake the check can see, only one it can ask about."""
    manifest = getattr(page, "manifest", None) or {}
    tools, kind = manifest.get("tools") or [], p["part"]
    used = {q.get(k) for q in parts_of(page) for k in ("rule", "does")}
    judged = all(t in FILE_RULE_TOOLS for t in tools)
    files = judged and bool({"read", "index"} & set(tools))
    changes = judged and bool(_edit_paths(manifest))
    ways = {
        "path-list": [("rule", "paths.never", files or changes, "it must stay out of these places"),
                      ("rule", "paths.only", files or changes, "it must stay inside these places")],
        "folder": [("rule", "paths.write", changes, "it may only write in this folder")],
        "slider": [("rule", "files.limit", files and _ABOUT_FILES.search(p["label"]),
                    "this is how many files it may open in one turn")],
        "note-list": [("rule", "notes.write", manifest.get("notes") == "write" and "shell" not in tools,
                       "it may only change these notes")],
        "switch": [("does", "changes.allow", changes, "off must stop it changing files"),
                   ("does", "asks.allow", bool(manifest.get("asks")), "off must stop it asking other agents")]}
    ways["number"] = ways["slider"]
    if kind == "schedule":
        return " (nothing starts it at that time)"
    said = [f'if {when}, add "{field}": "{name}"' for field, name, can, when in ways.get(kind, ())
            if can and name not in used and "needs" not in p
            and (field == "does" or not _rule_needs(name, p, manifest, tools))
            and (name != "paths.write" or not folder_problem(p["default"], manifest))]
    return f" ({'; '.join(said)})" if said else ""


def places_worth_saying(page, tools, skipped=()) -> list[str]:
    """What the places a page starts with leave out, for whoever writes it:
    one that is not there, and one the index never looks in."""
    out = []
    rules = rule_parts(page)
    if "paths.only" in rules:
        only = rules["paths.only"]
        manifest = getattr(page, "manifest", None) or {}
        kept = [p for p in _edit_paths(manifest) if "*" not in p]
        if not appagents.is_focused((manifest.get("model") or {}).get("program")):
            kept += [rules["paths.write"]["default"]] if "paths.write" in rules else []
        out += [f"{only['key']}: {one[:80]} is not in it, and that rule holds for writing too, so it "
                "could not write there" for one in kept if not covered(one, only["default"])]
    for p in parts_of(page):
        if p["part"] not in ("path-list", "folder"):
            continue
        default = p["default"] if p["part"] == "path-list" else [p["default"]]
        for one in default:
            full = os.path.expanduser(one)
            if not os.path.lexists(full):
                out.append(f"{p['key']}: there is nothing at {one[:80]} on this computer")
            if p.get("rule") != "paths.only" or "index" not in tools:
                continue
            inside = one == "~" or _at_or_under(full, str(Path.home()))
            names = one.split("/")[1:]
            folders = names if not os.path.isfile(full) else names[:-1]
            if not inside or any(n.startswith(".") for n in names) or set(folders) & set(skipped):
                out.append(f"{p['key']}: the index never looks in {one[:80]} (it covers your home folder, "
                           "without hidden and build folders), so searches find nothing there")
    return out


def _known_part(part: dict, notes: list) -> dict:
    if part["part"] in KNOWN_PARTS:
        return part
    near = difflib.get_close_matches(str(part["part"]), KNOWN_PARTS, 1)
    notes.append(f"the part {part['part']} ({part['key']}) is not one this Agent Voice has"
                 + (f" (did you mean {near[0]}?)" if near else "")
                 + "; the page says so in its place, and the agent is told nothing of this setting")
    # Nothing else of it was judged, so nothing else of it goes anywhere.
    return {k: part[k] for k in ("part", "key", "label")}


def _page_rules(raw: dict, page: Page, manifest: dict) -> list[str]:
    """What the schema cannot say (section 3), each reason naming its place."""
    out: list[str] = []
    tools = manifest.get("tools") or []
    if raw["agent"] != manifest["id"]:
        out.append(f"agent is {raw['agent']}, not {manifest['id']}")
    everything = [(s, p) for s in raw["sections"] for p in s["parts"]]
    keys = [p["key"] for _, p in everything]
    for k in sorted({k for k in keys if keys.count(k) > 1}):
        out.append(f"the key {k} is given to two parts")
    texts = [("a section title", s["title"]) for s in raw["sections"]]
    texts += [(p["key"], t) for _, p in everything if p["part"] in KNOWN_PARTS
              for t in _texts(p)]
    for where, text in texts:
        c = appagents._first_ignorable(text)
        if c is not None:
            out.append(f"{where}: holds an invisible character U+{ord(c):04X}")
    lists = [(s, p) for s, p in everything if p["part"] == "job-list"]
    if len(lists) > 1:
        out.append(f"{lists[1][1]['key']}: a second job-list")
    for s, p in lists:
        if "for" in s:
            out.append(f"{p['key']}: a job-list inside a section with for")
    for s in raw["sections"]:
        if "for" in s and not (len(lists) == 1 and lists[0][1]["key"] == s["for"]):
            out.append(f"for names no job-list ({s['for']})")
    for once in ("rule", "does"):
        got = [p[once] for _, p in everything
               if isinstance(p.get(once), str) and p["part"] in KNOWN_PARTS]
        for name in sorted({g for g in got if got.count(g) > 1}):
            out.append(f"{name} is on two parts")
    for s, p in everything:
        out += [f"{p['key']}: {why}" for why in _part_rules(p, s, raw, page, manifest, tools)]
    return out


def _texts(part: dict):
    for k in ("label", "help", "hint", "add", "unit", "action", "stop", "empty"):
        if isinstance(part.get(k), str):
            yield part[k]
    for one in [*part.get("options", ()), *part.get("columns", ())]:
        yield one["label"]
    todo = [part.get("default")]
    while todo:
        v = todo.pop()
        if isinstance(v, str):
            yield v
        elif isinstance(v, list):
            todo += v


def _part_rules(p: dict, section: dict, raw: dict, page: Page, manifest: dict, tools) -> list[str]:
    out, kind, per_item = [], p["part"], "for" in section
    if kind not in KNOWN_PARTS:
        return ["a rule on a part this Agent Voice does not have"] if "rule" in p else []
    if per_item:
        out += _watch_part(p)
    for group in ("options", "columns"):
        ids = [o["id"] for o in p.get(group, ())]
        if len(set(ids)) != len(ids):
            out.append(f"{group} holds an id twice")
    if kind in ("slider", "number"):
        step = p.get("step", 1)
        if p["min"] >= p["max"]:
            out.append("min is not below max")
        elif kind == "slider" and (p["max"] - p["min"]) // step > STEPS_MAX:
            out.append(f"more than {STEPS_MAX} steps")
    if "from" in p and kind == "menu":
        want = {"monitors": "main", "note-places": "communal"}[p["from"]]
        if p["default"] != want:
            out.append(f"its default has to be {want}")
    if "default" in p and not out:
        why = misfit(p, p["default"], page)
        if why:
            out.append(f"its default does not fit: {why}{_which_folder(p, manifest)}")
    if "needs" in p:
        scope = [q for s in raw["sections"] if s.get("for") == section.get("for")
                 for q in s["parts"]]
        switch = next((q for q in scope if q["key"] == p["needs"]), None)
        if switch is None or switch["part"] != "switch":
            out.append(f"needs names no switch beside it ({p['needs']})")
        elif "needs" in switch:
            out.append(f"needs names a switch that has needs itself ({p['needs']})")
    rule = p.get("rule")
    if rule is not None:
        if per_item:
            out.append(f"the rule {rule} is inside a section with for")
        if "needs" in p:
            out.append(f"the rule {rule} is on a part with needs, which could hide it")
        out += _rule_needs(rule, p, manifest, tools)
    if kind == "picture" and "paths.write" not in {q.get("rule") for s in raw["sections"] for q
                                                    in s["parts"] if q["part"] in KNOWN_PARTS}:
        out.append("a picture needs a folder with the rule paths.write")
    does = p.get("does")
    if does is not None:
        why = _does_needs(does, kind, per_item, raw, manifest, tools)
        if why:
            out.append(f"{does} {why}")
    return out


def _which_folder(p: dict, manifest) -> str:
    """What would fit, for a save folder that does not."""
    trees = [x for x in _edit_paths(manifest) if x.endswith("/**")]
    if p.get("rule") != "paths.write":
        return ""
    if not trees:
        return ". An edit change has to declare a folder first, as in ~/Documents/plans/**"
    one = trees[0][:-3] + "/saved"
    return (". It has to be a folder inside one that changes declares, not that one itself: "
            + (f"{one} fits {trees[0]}" if not folder_problem(one, manifest) else f"a folder in {trees[0][:-3]}"))


def _watch_settings() -> str:
    more = {k: ": " + " ".join(v) for k, v in WATCH_OPTIONS.items()} | {"stuckAfter": " in minutes"}
    return ", ".join(f"{key} ({part}{more.get(key, '')})" for key, (part, _) in WATCH_KEYS.items())


def _watch_part(p: dict) -> list[str]:
    want = WATCH_KEYS.get(p["key"])
    if want is None:
        return [f"is not a setting a watch has. Those are {_watch_settings()}"]
    if p["part"] != want[0]:
        return [f"has to be a {want[0]}"]
    ids = {o["id"] for o in p.get("options", ())}
    if p["key"] in WATCH_OPTIONS and not ids <= set(WATCH_OPTIONS[p["key"]]):
        return [f"has an option a watch does not; the ids are {', '.join(WATCH_OPTIONS[p['key']])}"]
    if p["key"] == "phoneText" and p["default"] == "what":
        return ["only the person may choose what a phone message says"]
    if "does" in p and p["key"] != "test":
        return ["cannot do anything of its own in a section with for"]
    return []


def _edit_paths(manifest) -> list[str]:
    return [p for ch in (manifest or {}).get("changes") or [] if ch.get("tool") == "edit"
            for p in ch.get("paths") or []]


def _rule_needs(rule: str, p: dict, manifest: dict, tools) -> list[str]:
    out = []
    if rule.startswith(("paths.", "files.")):
        other = [t for t in tools if t not in FILE_RULE_TOOLS]
        if other:
            out.append(f"the rule {rule} cannot be held beside the tool {str(other[0])[:40]}")
    if rule == "paths.write" and ("edit" not in tools or not _edit_paths(manifest)):
        out.append("the rule paths.write needs the edit tool and a declared edit change")
    if rule == "files.contents" and {o["id"] for o in p["options"]} != {"names", "inside"}:
        out.append("the rule files.contents takes exactly the options names and inside")
    if rule == "files.limit" and p["min"] < 1:
        out.append("the rule files.limit starts at 1")
    if rule == "notes.write" and (manifest.get("notes") != "write" or "shell" in tools):
        out.append("the rule notes.write needs notes: write, and no shell")
    return out


def _does_needs(does, kind, per_item, raw, manifest, tools) -> str:
    known = [p for s in raw["sections"] for p in s["parts"] if p["part"] in KNOWN_PARTS]
    here, rules = {p.get("does") for p in known}, {p.get("rule") for p in known}
    ok = {"index.rebuild": "index" in tools, "notify.test": per_item and "watch" in tools,
          "watch.list": "watch" in tools,
          # Without the rule, a new note is read by everyone whatever the menu says.
          "notes.place": manifest.get("notes") == "write" and "notes.write" in rules,
          "files.open": "paths.write" in rules, "files.screen": "files.open" in here,
          "asks.allow": bool(manifest.get("asks")),
          "changes.allow": bool(_edit_paths(manifest))
                           and all(t in FILE_RULE_TOOLS for t in tools)}
    need = {"index.rebuild": "needs the index tool",
            "notify.test": "needs the watch tool and a section with for",
            "watch.list": "needs the watch tool", "notes.place": "needs notes: write and a part with the rule notes.write, "
                           "or everyone would read a new note whatever it says",
            "files.open": "needs a folder with the rule paths.write",
            "files.screen": "needs files.open", "asks.allow": "needs asks",
            "changes.allow": "needs a declared edit change, and no tool that could go round it"}
    of = {p.get("does"): p.get("from") for p in known}
    if does == "notes.place" and of[does] != "note-places":
        return "goes with note-places"
    if does == "files.screen" and of[does] != "monitors":
        return "goes with monitors"
    return "" if ok.get(does) else need.get(does, "is not something Agent Voice does")


# --- one value ---------------------------------------------------------------------

@functools.cache
def _value_schema(kind: str) -> dict:
    """The frozen shape of a part's default, which is the shape of its value."""
    root = appagents._schema_2("SETTINGS")
    shapes = root["properties"]["sections"]["items"]["properties"]["parts"]["items"]["anyOf"]
    return next(s["properties"]["default"] for s in shapes
                if s["properties"]["part"].get("const") == kind and "default" in s["properties"])


def misfit(part: dict, value, page=None, links=True) -> str:
    """Why `value` does not fit `part` ("" when it does). Without `links`, a
    folder is judged as written only: for an answer an agent reads."""
    try:
        return _misfit(part, value, page, links)
    except Exception as e:  # noqa: BLE001 -- what cannot be judged does not fit
        return f"it cannot be checked ({type(e).__name__})"


def _misfit(part, value, page, links) -> str:
    kind = part["part"]
    if kind == "menu" and "from" in part:
        rx = _MONITOR if part["from"] == "monitors" else _ID
        return "" if isinstance(value, str) and rx.fullmatch(value) else "it is not one of the choices"
    if kind == "note-list":
        ok = (isinstance(value, list) and len(value) <= 200
              and all(isinstance(v, str) and _NOTE.fullmatch(v) for v in value)
              and len(set(value)) == len(value))
        return "" if ok else "it is not a list of notes"
    root = appagents._schema_2("SETTINGS")
    wrong = appagents._errors(value, _value_schema(kind), root)
    if wrong:
        return wrong[0].removeprefix("(top): ")
    if kind in ("choice", "menu"):
        return "" if value in [o["id"] for o in part["options"]] else "it is not one of the choices"
    if kind in ("slider", "number"):
        if value < part["min"]:
            return f"{value} is less than {part['min']}"
        if value > part["max"]:
            return f"{value} is more than {part['max']}"
        step = part.get("step", 1)
        return "" if (value - part["min"]) % step == 0 else f"{value} is not on a step of {step}"
    if kind == "time-range":
        return "" if value[0] != value[1] else "it starts and ends at the same time"
    if kind == "table":
        wide = len(part["columns"])
        return "" if all(len(row) == wide for row in value) else f"a row does not have {wide} columns"
    if kind in ("path-list", "folder"):
        for one in value if kind == "path-list" else [value]:
            why = path_problem(one)
            if why:
                return why
        if part.get("rule") == "paths.write":
            return folder_problem(value, getattr(page, "manifest", None), links)
    if kind in ("text", "text-list"):
        for one in value if kind == "text-list" else [value]:
            if appagents._first_ignorable(one) is not None:
                return "it holds an invisible character"
    return ""


def path_problem(path: str) -> str:
    """Why this is not a plain path: the shape is the schema's."""
    if appagents.invisible(path) is not None:
        return "a path holds an invisible character"
    if path != "~" and (path.endswith("/") or any(s in ("", ".", "..")
                                                  for s in path.split("/")[1:])):
        return f"{path[:80]} is not written plainly (no .., // or / at the end)"
    return ""


def forms(path: str) -> set[str]:
    """A path as written and where its links lead, both absolute."""
    home = str(Path.home())
    full = home + path[1:] if path == "~" or path.startswith("~/") else path
    return {os.path.normpath(full), os.path.realpath(full)}


def _at_or_under(path: str, base: str) -> bool:
    return path == base or path.startswith(base.rstrip("/") + "/")


def covered(path: str, by) -> bool:
    """Whether every form of `path` is at or under some form of an entry."""
    bases = [f for b in by for f in forms(b)]
    return all(any(_at_or_under(f, b) for b in bases) for f in forms(path))


def folder_problem(folder: str, manifest, links=True) -> str:
    """Why a `paths.write` folder is not strictly inside what the declared
    edit changes cover, as written and where links lead ("" when it is)."""
    home = str(Path.home())
    text = folder if folder.startswith("~") else (
        "~" + folder[len(home):] if _at_or_under(folder, home) else "")
    if not text.startswith("~/") or "*" in text:
        return "the folder has to be inside your home folder, with no * in its name"
    why = appagents.edit_path_refusal(text + "/**") if links else ""
    if why:
        return why
    for f in forms(folder) if links else (os.path.normpath(os.path.expanduser(folder)),):
        if not any(_inside_pattern(f, p, links) for p in _edit_paths(manifest)):
            return "the folder is outside what the agent was approved to change"
    return ""


def _inside_pattern(folder: str, pattern: str, links=True) -> bool:
    """`folder` strictly inside the tree `pattern` (ending in /**) declares."""
    if not pattern.endswith("/**"):
        return False
    segs = pattern[2:-3].split("/")
    fixed = []
    for s in segs:
        if "*" in s:
            break
        fixed.append(s)
    rest = tuple(segs[len(fixed):])
    base = os.path.join(str(Path.home()), *fixed)
    tgt = appagents._parts(folder)
    for prefix in {os.path.normpath(base), os.path.realpath(base) if links else os.path.normpath(base)}:
        top = appagents._parts(prefix) + rest
        if "ancestor" in appagents._reach(top, tgt) \
                and "exact" in appagents._reach(top + ("**",), tgt):
            return True
    return False


def looser(rule: str, was, now) -> bool:
    """Whether `now` lets an agent do something `was` did not. Unsure is yes."""
    try:
        if rule == "paths.never":
            return not all(covered(p, now) for p in was)
        if rule == "paths.only":
            return not all(covered(p, was) for p in now)
        if rule == "paths.write":
            return not covered(now, [was])
        if rule == "files.contents":
            return now != was and now != "names"
        if rule == "files.limit":
            return now > was
        if rule == "notes.write":
            return not set(now) <= set(was)
    except Exception:  # noqa: BLE001
        pass
    return True


# --- words ---------------------------------------------------------------------------

_DAYS = {"mon": "Mon", "tue": "Tue", "wed": "Wed", "thu": "Thu", "fri": "Fri", "sat": "Sat",
         "sun": "Sun"}


def words(part: dict, value) -> str:
    """A value as the page or a card says it."""
    kind = part["part"]
    if value is None:
        return ""
    if kind == "switch":
        return "on" if value else "off"
    if kind in ("choice", "menu"):
        return next((o["label"] for o in part.get("options", ()) if o["id"] == value), str(value))
    if kind in ("slider", "number"):
        return f"{value} {part['unit']}" if part.get("unit") else str(value)
    if kind == "time-range":
        return f"{value[0]} to {value[1]}"
    if kind == "schedule":
        return ", ".join(_DAYS[d] for d in value["days"]) + f" at {value['at']}" \
            if value["days"] else "never"
    if kind == "table":
        return "; ".join(", ".join(row) for row in value) or "none"
    if kind == "note-list":
        return ", ".join(v.split("@")[0] for v in value) or "none"
    if isinstance(value, list):
        return ", ".join(value) or "none"
    return str(value) or "nothing"


def told(page, choices) -> str:
    """What the agent is told of its settings, "" when there are none."""
    if page is None or choices.state != "ok":
        return ""
    lines = []
    for key, part in settable(page).items():
        if "needs" in part and choices.values.get(part["needs"]) is not True:
            continue
        lines.append(f"- {part['label']}: {words(part, choices.values[key])}")
    return "Settings the person chose:\n" + "\n".join(lines) if lines else ""


# --- the files -------------------------------------------------------------------------

def root() -> Path:
    return paths.DATA_DIR / "app-agents"


def _key():
    """The key approvals are made with, or None: then nothing is sealed and
    nothing sealed is believed."""
    from runtime import _fingerprint_key
    return _fingerprint_key()


def _folder(agent_id: str, create: bool = False) -> int:
    """The agent's folder, opened through no link; FileNotFoundError when it
    is not there, appagents.Refused when it cannot be trusted."""
    if not isinstance(agent_id, str) or not _ID.fullmatch(agent_id):
        raise appagents.Refused("it is not an agent id")
    if create:
        paths.private_dir(paths.DATA_DIR)
    fd = os.open(str(paths.DATA_DIR), appagents._O_DIR & ~os.O_NOFOLLOW)
    try:
        for name in ("app-agents", agent_id):
            if create:
                try:
                    os.mkdir(name, 0o700, dir_fd=fd)
                except FileExistsError:
                    pass
            nxt = appagents._open_dir(name, fd, name)
            os.close(fd)
            fd = nxt
            st = os.fstat(fd)
            if st.st_uid != os.getuid() or st.st_mode & 0o022:
                raise appagents.Refused(f"the folder {name} is not only this account's to write")
        return fd
    except BaseException:
        os.close(fd)
        raise


def _read_saved(agent_id: str, name: str) -> bytes | None:
    """A saved file's bytes, None when there is none. Refused: a link, more
    than one name, another account's, a mode that is not 0600, too large."""
    try:
        fd = _folder(agent_id)
    except FileNotFoundError:
        return None
    try:
        appagents._one_name(name)
        for attempt in range(2):
            try:
                opened = os.open(name, appagents._O_FILE, dir_fd=fd)
            except FileNotFoundError:
                return None
            except OSError as e:
                raise appagents.Refused(f"{name} cannot be read ({e.strerror})") from None
            try:
                st = os.fstat(opened)
                # A save may unlink the old inode just after open. Check a
                # fresh snapshot rather than trusting an inode with no name.
                if st.st_nlink == 0 and attempt == 0:
                    continue
                if not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid() \
                        or stat.S_IMODE(st.st_mode) != 0o600 or st.st_nlink != 1:
                    raise appagents.Refused(f"{name} is not a private file of this account's")
                with os.fdopen(opened, "rb", closefd=False) as source:
                    data = source.read(BYTES_MAX + 1)
                if len(data) > BYTES_MAX:
                    raise appagents.Refused(f"{name} is larger than {BYTES_MAX} bytes")
                return data
            finally:
                os.close(opened)
    finally:
        os.close(fd)


def _identity(agent_id, name: str) -> str:
    """What is at a saved file's place now, for one that cannot be read: a
    yes to throwing one away is not a yes to throwing away another. "missing"
    when nothing is, "" when it cannot be told, which nothing may be done on."""
    def said(st) -> str:
        return (f"{st.st_dev} {st.st_ino} {st.st_mode} {st.st_nlink} {st.st_size} "
                f"{st.st_mtime_ns} {st.st_ctime_ns}")
    try:
        fd = _folder(agent_id)
    except FileNotFoundError:
        return "missing"
    except (OSError, appagents.Refused):
        try:
            return "folder " + said(os.lstat(root() / str(agent_id)))
        except (OSError, ValueError):
            return ""
    try:
        return said(os.stat(name, dir_fd=fd, follow_symlinks=False))
    except FileNotFoundError:
        return "missing"
    except OSError:
        return ""
    finally:
        os.close(fd)


def _commit(agent_id: str, files: dict) -> None:
    """Write each of {name: value}, None for one that stays as it is. All are
    made and measured first, so too big is nothing written."""
    ready = {name: _measured(v) for name, v in files.items() if v is not None}
    for name, data in ready.items():
        _write_bytes(agent_id, name, data)


def _measured(value: dict) -> bytes:
    data = _encode(value)
    if len(data) > BYTES_MAX:
        raise _TooBig()
    return data


def _write_saved(agent_id: str, name: str, value: dict) -> None:
    """A new file renamed over the old. Raises; nothing changes when it does."""
    _write_bytes(agent_id, name, _measured(value))


def _write_bytes(agent_id: str, name: str, data: bytes) -> None:
    fd = _folder(agent_id, create=True)
    tmp = f".{name}.{secrets.token_hex(6)}"
    try:
        out = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC,
                      0o600, dir_fd=fd)
        try:
            with os.fdopen(out, "wb") as f:
                os.fchmod(f.fileno(), 0o600)
                f.write(data)
                f.flush()
                os.fsync(f.fileno())
            os.rename(tmp, name, src_dir_fd=fd, dst_dir_fd=fd)
        except BaseException:
            try:
                os.unlink(tmp, dir_fd=fd)
            except OSError:
                pass
            raise
        os.fsync(fd)
    finally:
        os.close(fd)


def _encode(value) -> bytes:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def _set_aside(agent_id: str, name: str, seen: str | None = None) -> None:
    """Rename a file to <name>.bad-<time>, whatever it is; never deleted.
    `seen`: only while it is what _identity said then."""
    if seen is not None and _identity(agent_id, name) != seen:
        raise appagents.Refused(f"{name} changed while it was being replaced")
    try:
        fd = _folder(agent_id)
    except FileNotFoundError:
        return
    try:
        to = f"{name}.bad-{time.strftime('%Y%m%d-%H%M%S')}-{secrets.token_hex(2)}"
        os.rename(name, to, src_dir_fd=fd, dst_dir_fd=fd)
    except FileNotFoundError:
        pass
    finally:
        os.close(fd)


class _TooBig(Exception):
    pass


class _Busy(Exception):
    pass


@contextmanager
def _locked():
    """The one lock for everything under DATA/app-agents."""
    paths.private_dir(paths.DATA_DIR)
    try:
        os.mkdir(root(), 0o700)
    except FileExistsError:
        pass
    top = os.open(str(root()), appagents._O_DIR)
    try:
        fd = os.open(".lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC
                     | os.O_NONBLOCK, 0o600, dir_fd=top)
    finally:
        os.close(top)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise OSError(errno.EINVAL, "the lock is not a file")
        until = time.monotonic() + LOCK_WAIT_S
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= until:
                    raise _Busy() from None
                time.sleep(0.02)
        yield
    finally:
        os.close(fd)


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _seal(parts: list, key) -> str:
    import tooldetect
    return tooldetect.fingerprint(parts, key)


def _sealed(value, saved, key) -> bool:
    want = _seal(value, key)
    return bool(want) and isinstance(saved, str) and _FP.fullmatch(saved) is not None \
        and hmac.compare_digest(want, saved)


def _whole(v, least: int = 0) -> bool:
    return isinstance(v, int) and not isinstance(v, bool) and least <= v < 2 ** 53


# --- choices.json ------------------------------------------------------------------------

class Choices:
    """What was read. `values` is every agent-wide setting, defaults filled in
    ({} unless ok or misfit); `rules` is {rule: value}, only when ok. `data`
    is the sealed file itself for this module, None when it cannot be used."""
    __slots__ = ("state", "why", "rev", "values", "rules", "misfit", "data", "mark")

    def __init__(self, state: str, why: str = "", rev: int = 0, values=None, rules=None,
                 misfit=None, data=None, mark: str = "") -> None:
        self.state, self.why, self.rev = state, why, rev
        self.values, self.rules, self.misfit = values or {}, rules or {}, misfit or []
        self.data, self.mark = data, mark


NONE = Choices("none")


def read(agent_id, page, page_fp) -> Choices:
    """The person's choices for this agent as they are on disk now."""
    if page is None:
        return NONE
    got = _read_choices(agent_id)
    if got.state != "ok":
        return got
    try:
        return _judge(got, page, page_fp)
    except Exception as e:  # noqa: BLE001
        return Choices("unreadable", f"choices.json cannot be checked ({type(e).__name__})",
                       mark=got.mark)


def _read_choices(agent_id) -> Choices:
    """The file alone, not yet held against a page: ok, missing or unreadable."""
    mark = _identity(agent_id, "choices.json")
    try:
        raw = _read_saved(agent_id, "choices.json")
        if raw is None:
            return Choices("missing", "its saved choices are missing", mark=mark)
        mark = hashlib.sha256(raw).hexdigest()
        d = appagents._json(raw.decode("utf-8"))
        if not isinstance(d, dict) or not _whole(d.get("version")):
            raise appagents.Refused("choices.json is not one Agent Voice wrote")
        if d["version"] != 1:
            raise appagents.Refused("choices.json was saved by a newer Agent Voice")
        if set(d) != {"version", "agent", "rev", "at", "page", "keys", "values", "seal"} \
                or not _whole(d["rev"]) or not isinstance(d["keys"], dict) \
                or not isinstance(d["values"], dict) or not isinstance(d["page"], str):
            raise appagents.Refused("choices.json is not one Agent Voice wrote")
        if d["agent"] != agent_id:
            raise appagents.Refused("choices.json is another agent's")
        if not _sealed(_choices_parts(d), d["seal"], _key()):
            raise appagents.Refused("choices.json was changed outside Agent Voice")
        for k, was in d["keys"].items():
            if not isinstance(was, dict) or set(was) != {"part", "rule", "does"} \
                    or not all(isinstance(v, str) for v in was.values()):
                raise appagents.Refused("choices.json is not one Agent Voice wrote")
            if was["rule"] and k not in d["values"]:
                raise appagents.Refused(f"the rule {k} has no saved value")
        if not set(d["values"]) <= set(d["keys"]):
            raise appagents.Refused("choices.json holds a value for nothing")
        return Choices("ok", rev=d["rev"], data=d, mark=d["seal"])
    except appagents.Refused as e:
        return Choices("unreadable", str(e), mark=mark)
    except Exception as e:  # noqa: BLE001 -- UnicodeDecodeError, RecursionError and the rest
        return Choices("unreadable", f"choices.json cannot be read ({type(e).__name__})", mark=mark)


def _choices_parts(d: dict) -> list:
    return ["choices", 1, d["agent"], d["rev"], d["at"], d["page"], d["keys"], d["values"]]


def _was(part: dict) -> dict:
    return {"part": part["part"], "rule": part.get("rule", ""), "does": part.get("does", "")}


def _judge(got: Choices, page, page_fp) -> Choices:
    d = got.data
    if not isinstance(page_fp, str) or not _FP.fullmatch(page_fp) or d["page"] != page_fp:
        return Choices("old", "its settings page changed since they were saved", rev=d["rev"],
                       data=d, mark=got.mark)
    values, wrong = {}, []
    for key, part in settable(page).items():
        if key in d["values"]:
            if d["keys"][key] != _was(part):
                return Choices("unreadable", f"the saved {key} is for another setting",
                               mark=got.mark)
            values[key] = d["values"][key]
            why = misfit(part, values[key], page)
            if why:
                wrong.append({"key": key, "why": why[:200]})
        elif "rule" in part:
            return Choices("unreadable", f"the rule {key} has no saved value", mark=got.mark)
        else:
            values[key] = part["default"]
    if wrong:
        return Choices("misfit", "a saved choice no longer fits", rev=d["rev"], values=values,
                       misfit=wrong, data=d, mark=got.mark)
    return Choices("ok", rev=d["rev"], values=values, data=d, mark=got.mark,
                   rules={r: values[p["key"]] for r, p in rule_parts(page).items()})


def _choices_file(agent_id, rev: int, page_fp: str, keys: dict, values: dict) -> dict:
    d = {"version": 1, "agent": agent_id, "rev": rev, "at": _now(), "page": page_fp,
         "keys": keys, "values": values}
    d["seal"] = _seal(_choices_parts(d), _key())
    if not d["seal"]:
        raise OSError(errno.EACCES, "the key choices are sealed with cannot be read")
    return d


# --- watches.json --------------------------------------------------------------------------

class Items:
    __slots__ = ("state", "why", "items", "stopped", "mark")

    def __init__(self, state="ok", why="", items=None, stopped=None, mark="") -> None:
        self.state, self.why, self.mark = state, why, mark
        self.items, self.stopped = items or [], stopped or []


def _caller_by(caller):
    """A watch's `by` from the whole word for who asked, None for no such word.
    The agent id "you" and its like never read as the person."""
    from runtime import APP_RESERVED_IDS

    who = callerword.parse(caller)
    if who is None or who[0] in APP_RESERVED_IDS and caller != "main":
        return None
    return "you" if caller == callerword.PERSON else who[0]


def item_caller(item):
    """The whole word for who a watch is for. One saved before the word was kept
    tells it only for the person: an agent's may have been for someone else, so
    None, which no check lets through."""
    if "caller" in item:
        return item["caller"]
    return callerword.PERSON if item["by"] == "you" else None


def _good_item(i) -> bool:
    return (isinstance(i, dict)
            and set(i) - {"caller"} == {"id", "rev", "label", "kind", "target", "until",
                                       "by", "at", "values"}
            and isinstance(i["id"], str) and _ITEM.fullmatch(i["id"]) is not None
            and _whole(i["rev"], 1) and i["kind"] in KINDS and isinstance(i["target"], dict)
            and all(isinstance(i[k], str) for k in ("label", "until", "by", "at"))
            and _BY.fullmatch(i["by"]) is not None and isinstance(i["values"], dict)
            and ("caller" not in i or _caller_by(i["caller"]) == i["by"])
            and set(i["values"]) == {k for k, (p, _) in WATCH_KEYS.items() if p in VALUE_PARTS})


def items(agent_id) -> Items:
    """The agent's watches. A missing file is none; an unreadable one watches
    nothing and says so."""
    mark = _identity(agent_id, "watches.json")
    try:
        raw = _read_saved(agent_id, "watches.json")
        if raw is None:
            return Items()
        mark = hashlib.sha256(raw).hexdigest()
        d = appagents._json(raw.decode("utf-8"))
        if not isinstance(d, dict) or not _whole(d.get("version")):
            raise appagents.Refused("watches.json is not one Agent Voice wrote")
        if d["version"] != 1:
            raise appagents.Refused("watches.json was saved by a newer Agent Voice")
        if set(d) != {"version", "agent", "at", "items", "stopped", "seal"} \
                or not isinstance(d["items"], list) or not isinstance(d["stopped"], list) \
                or d["agent"] != agent_id:
            raise appagents.Refused("watches.json is not one Agent Voice wrote")
        if not _sealed(["watches", 1, d["agent"], d["at"], d["items"], d["stopped"]], d["seal"],
                       _key()):
            raise appagents.Refused("watches.json was changed outside Agent Voice")
        ids = [i.get("id") for i in d["items"] if isinstance(i, dict)]
        if len(d["items"]) > ITEMS_MAX or not all(map(_good_item, d["items"])) \
                or len(set(ids)) != len(ids) \
                or not all(isinstance(s, dict) and set(s) == {"item", "at"} and _good_item(s["item"])
                           and isinstance(s["at"], str) for s in d["stopped"]):
            raise appagents.Refused("watches.json is not one Agent Voice wrote")
        return Items(items=d["items"], stopped=d["stopped"], mark=d["seal"])
    except appagents.Refused as e:
        return Items("unreadable", str(e), mark=mark)
    except Exception as e:  # noqa: BLE001
        return Items("unreadable", f"watches.json cannot be read ({type(e).__name__})", mark=mark)


def _age(at: str) -> float:
    import calendar
    try:
        return time.time() - calendar.timegm(time.strptime(at, "%Y-%m-%dT%H:%M:%SZ"))
    except (ValueError, OverflowError):
        return float("inf")


def _save_items(agent_id, live: list, stopped: list) -> None:
    _write_saved(agent_id, "watches.json", _items_file(agent_id, live, stopped))


def _items_file(agent_id, live: list, stopped: list) -> dict:
    stopped = [s for s in stopped if 0 <= _age(s["at"]) + 5 <= RESTORE_S + 5][-ITEMS_MAX:]
    at = _now()
    seal = _seal(["watches", 1, agent_id, at, live, stopped], _key())
    if not seal:
        raise OSError(errno.EACCES, "the key watches are sealed with cannot be read")
    return {"version": 1, "agent": agent_id, "at": at, "items": live, "stopped": stopped,
            "seal": seal}


def _items_after(ctx: "_Ctx") -> dict | None:
    """watches.json as a `start` leaves it, None for no change:
    every watch's rev up by one, the stopped ones too, so nothing begun on the
    old page lands. With no approval there were none to keep: a revoke ends
    every watch, and any still here is one it could not end."""
    got = items(ctx.id)
    if got.state != "ok" or not (got.items or got.stopped):
        return None
    if not ctx.entries:
        return _items_file(ctx.id, [], [])
    return _items_file(ctx.id, [{**i, "rev": i["rev"] + 1} for i in got.items],
                       [{**s, "item": {**s["item"], "rev": s["item"]["rev"] + 1}}
                        for s in got.stopped])


def plain_label(text, most: int = 80) -> str:
    """One plain line, at most `most`: what a list, a card and a phone may show."""
    out = "".join(c if c.isprintable() and not appagents.ignorable(c) and c not in "<>`" else " "
                  for c in str(text)[:400])
    return " ".join(out.split())[:most].strip()


def _label_of(kind: str, target: dict) -> str:
    """Agent Voice's own name for a target, never the agent's words."""
    for got in (target.get("title"), os.path.basename(str(target.get("path") or "")),
                target.get("unit"), target.get("class"), target.get("id")):
        if isinstance(got, str) and plain_label(got):
            return plain_label(got)
    return f"process {target['pid']}" if _whole(target.get("pid"), 1) else f"a {kind}"


def _item_defaults(page) -> dict:
    here = settable(page, per_item=True)
    return {k: json.loads(json.dumps(here[k]["default"] if k in here else v))
            for k, (part, v) in WATCH_KEYS.items() if part in VALUE_PARTS}


def add_item(agent_id, kind, target: dict, caller):
    """(the new watch, "") or (None, why). `target` is what Agent Voice
    resolved, plus two words it may carry for the list and that are not kept
    in it: `title` (a session's or window's own) and `until`. The settings are
    the page's defaults: a caller never chooses them."""
    try:
        with _locked():
            ctx = _Ctx(agent_id)
            why = ctx.refusal or ("" if ctx.approved else "it is not approved") \
                or ctx.choices.why
            if why:
                return None, why
            watches = ctx.agent.manifest.get("watches")
            if not isinstance(watches, dict) or kind not in watches["kinds"]:
                return None, f"it was not approved to watch a {str(kind)[:20]}"
            if not isinstance(target, dict) or len(_encode(target)) > TARGET_MAX:
                return None, "what to watch could not be read"
            by = _caller_by(caller)
            if by is None:
                return None, "who asked could not be read"
            got = items(agent_id)
            if got.state != "ok":
                return None, f"its list of watches can't be read ({got.why})"
            if len(got.items) >= ITEMS_MAX:
                if caller != callerword.PERSON:
                    return None, "this watch could not be saved"
                return None, f"it already watches {ITEMS_MAX} things; stop one first"
            keep = {k: v for k, v in target.items() if k not in ("title", "until")}
            new = {"id": "w" + secrets.token_hex(4), "rev": 1, "label": _label_of(kind, target),
                   "kind": kind, "target": keep,
                   "until": plain_label(target.get("until") or "") or "Until it finishes",
                   "by": by, "caller": caller, "at": _now(), "values": _item_defaults(ctx.page)}
            _save_items(agent_id, [*got.items, new], got.stopped)
    except _Busy:
        return None, "its settings are being saved by something else; try again"
    except _TooBig:
        return None, ("its list of watches is full" if caller == callerword.PERSON
                      else "this watch could not be saved")
    except Exception as e:  # noqa: BLE001
        return None, f"it could not be saved ({type(e).__name__})"
    _changed(agent_id)
    return new, ""


def stop_item(agent_id, item_id, caller=None) -> str:
    """End a watch; "" when it ended. With a caller, only their own watch."""
    try:
        with _locked():
            got = items(agent_id)
            if got.state != "ok":
                return f"its list of watches can't be read ({got.why})"
            one = next((i for i in got.items if i["id"] == item_id), None)
            if one is None or (caller is not None and item_caller(one) != caller):
                return "there is no such watch"
            _stop(agent_id, got, one)
    except _Busy:
        return "its settings are being saved by something else; try again"
    except Exception as e:  # noqa: BLE001
        return f"it could not be saved ({type(e).__name__})"
    _changed(agent_id)
    return ""


def _stop(agent_id, got: Items, one: dict) -> None:
    gone = {**one, "rev": one["rev"] + 1}
    _save_items(agent_id, [i for i in got.items if i is not one],
                [*got.stopped, {"item": gone, "at": _now()}])


def stop_all(agent_id) -> str:
    """Revoke: every watch ends for good. An unreadable list is set aside.
    An agent that never had one leaves nothing behind for it."""
    try:
        if not isinstance(agent_id, str) or not _ID.fullmatch(agent_id) \
                or not os.path.lexists(root() / agent_id / "watches.json"):
            return ""
        with _locked():
            got = items(agent_id)
            if got.state != "ok":
                _set_aside(agent_id, "watches.json")
            elif got.items or got.stopped:
                _save_items(agent_id, [], [])
        return ""
    except FileNotFoundError:
        return ""
    except Exception as e:  # noqa: BLE001
        return f"its watches could not be stopped ({type(e).__name__})"


def trash(agent_id) -> str:
    """Remove: the agent's folder here moves to .trash/, whole. "" when done
    or there is none."""
    try:
        if not isinstance(agent_id, str) or not _ID.fullmatch(agent_id):
            return "it is not an agent id"
        if not os.path.lexists(root() / agent_id):
            return ""
        with _locked():
            top = os.open(str(root()), appagents._O_DIR)
            try:
                try:
                    os.mkdir(".trash", 0o700, dir_fd=top)
                except FileExistsError:
                    pass
                bin_fd = appagents._open_dir(".trash", top, ".trash")
                try:
                    name = f"{agent_id}-{time.strftime('%Y%m%d-%H%M%S')}-{secrets.token_hex(4)}"
                    os.rename(agent_id, name, src_dir_fd=top, dst_dir_fd=bin_fd)
                finally:
                    os.close(bin_fd)
            finally:
                os.close(top)
        return ""
    except Exception as e:  # noqa: BLE001
        return f"its saved choices could not be moved to the trash ({type(e).__name__})"


# --- changing them ---------------------------------------------------------------------------

OPS = {"set": {"values", "rev", "item", "confirm"}, "start": {"confirm"}, "reset": {"confirm"},
       "stop": {"item", "rev"}, "restore": {"item", "rev"}, "do": {"does", "item"}}
NEEDED = {"set": {"values", "rev"}, "stop": {"item", "rev"}, "restore": {"item", "rev"},
          "do": {"does"}}
DOABLE = ("index.rebuild", "notify.test")

_SAID = {
    "stale": "It changed since this page read it. Look again, then change it.",
    "busy": "Something else is saving its settings. Try again in a moment.",
    "too-big": "That is more than can be saved. Nothing was changed.",
    "not-page": "Settings are changed on the Application Agents page only.",
    "locked": "The screen is locked, so nothing was changed.",
    "off": "Turn Agent Voice on first: it saves these settings.",
    "missing": "Its saved choices are missing, so nothing can be changed. Start them again below.",
    "unreadable": "Its saved choices can't be read, so nothing can be changed. "
                  "Start them again below.",
    "no-item": "It is not watching that any more.",
    "bad-value": "That request could not be read, so nothing was changed.",
}


def no(code: str, why: str = "", **more) -> dict:
    return {"ok": False, "code": code, "why": why or _SAID[code], **more}


def _yes(rev: int, undo=None, said: str = "Saved.") -> dict:
    return {"ok": True, "rev": rev, "undo": undo, "said": said}


def entries_for(cfg, agent_id) -> list[dict]:
    """Every approval entry of this id, as written."""
    raw = cfg._values.get("appAgentApprovals")
    return [e for e in raw if isinstance(e, dict) and e.get("id") == agent_id] \
        if isinstance(raw, list) else []


class _Ctx:
    """The agent, its approval and its choices, read now, past every cache.
    `refusal`: why nothing about it can be changed at all."""

    def __init__(self, agent_id) -> None:
        from runtime import Config
        self.id, self.cfg, self.refusal = agent_id, Config(), ""
        self.agent = self.page = None
        self.page_fp, self.approved, self.program = "", False, ""
        self.choices, self.entries, self.notes = NONE, [], None
        if not isinstance(agent_id, str) or not _ID.fullmatch(agent_id):
            self.refusal = "that is not an agent id"
            return
        view = self.cfg.app_view(keep_buffers_for=agent_id)
        self.agent = view.listing.get(agent_id)
        if self.agent is None:
            self.refusal = view.why or "there is no such application agent"
        elif not self.agent.ok or not self.agent.fingerprint:
            self.refusal = (self.agent.problems or [self.agent.unfingerprinted
                                                    or "it is refused"])[0]
        if self.refusal:
            return
        self.page = self.agent.page
        self.page_fp = self.agent.parts.get("settings", "")
        spec = self.cfg._app_spec(agent_id, view)
        self.approved = spec is not None
        self.program = (spec or {}).get("agent", "")
        # What the person confirmed says which rules it had, where there is that:
        # the saved entry is anybody's to write.
        import hold
        was = hold.recorded_entry(agent_id)
        self.entries = [was] if was is not None else entries_for(self.cfg, agent_id)
        self.choices = read(agent_id, self.page, self.page_fp)

    @property
    def name(self) -> str:
        return self.agent.manifest["name"]

    @property
    def label_of(self) -> dict:
        """What the person approved each rule as."""
        out = {}
        for e in self.entries:
            for r in e.get("rules") if isinstance(e.get("rules"), list) else ():
                if isinstance(r, dict) and all(isinstance(r.get(k), str) for k in ("rule", "label")):
                    out[r["rule"]] = r
        return out


def parse_request(raw) -> tuple[dict | None, dict | None]:
    """(the request, None) or (None, the answer that refuses it)."""
    if isinstance(raw, bytes):
        if len(raw) > BYTES_MAX:
            return None, no("too-big")
        try:
            raw = appagents._json(raw.decode("utf-8"))
        except (ValueError, RecursionError):
            return None, no("bad-value")
    if not isinstance(raw, dict) or not isinstance(raw.get("op"), str) or raw["op"] not in OPS:
        return None, no("bad-value")
    op = raw["op"]
    if not set(raw) <= {"op", "fingerprint"} | OPS[op] or not NEEDED.get(op, set()) <= set(raw):
        return None, no("bad-value")
    if not isinstance(raw.get("fingerprint"), str) or not _FP.fullmatch(raw["fingerprint"]) \
            or ("rev" in raw and not _whole(raw["rev"])) \
            or ("item" in raw and not (isinstance(raw["item"], str) and _ITEM.fullmatch(raw["item"]))) \
            or ("confirm" in raw and not (isinstance(raw["confirm"], str)
                                          and _FP.fullmatch(raw["confirm"]))) \
            or ("values" in raw and not (isinstance(raw["values"], dict) and raw["values"])) \
            or ("does" in raw and raw["does"] not in DOABLE):
        return None, no("bad-value")
    return raw, None


def change(agent_id, request, actor) -> dict:
    """Carry out one request of the person's (FIX/change.json). `actor` is
    who the daemon established it to be: "page", the settings page, checked by
    the kernel's word (cards.Verifier.panel); or "card", a change card the
    person said yes to. Anyone else is refused. Never raises."""
    if actor not in ("page", "card"):
        return no("not-page")
    try:
        req, wrong = parse_request(request)
        if wrong:
            return wrong
        # A copy the caller cannot change underneath the checks.
        req = json.loads(json.dumps(req))
        if req["op"] == "do":
            return _do(agent_id, req)
        with _locked():
            ctx = _Ctx(agent_id)
            answer = _early(ctx, req) or {"set": _set, "start": _start, "reset": _reset,
                                          "stop": _stop_op, "restore": _restore}[req["op"]](ctx, req)
    except _Busy:
        return no("busy")
    except _TooBig:
        return no("too-big")
    except Exception as e:  # noqa: BLE001 -- whatever broke, nothing is claimed as saved
        return no("failed", f"It could not be saved ({type(e).__name__}). Look again before you "
                            "change it.")
    if answer["ok"]:
        _changed(agent_id)
    return answer


def _early(ctx: _Ctx, req: dict) -> dict | None:
    if ctx.refusal:
        return no("not-approved", _sentence(ctx.refusal))
    if not hmac.compare_digest(req["fingerprint"], ctx.agent.fingerprint):
        return no("stale")
    if req["op"] not in ("start", "reset") and not ctx.approved:
        return no("not-approved", "You have not approved it as it is now, so nothing was changed.")
    return None


def _sentence(text: str) -> str:
    text = str(text).strip()
    return (text[:1].upper() + text[1:]).rstrip(".") + "."


def _confirm(ctx: _Ctx, req: dict, loosens: list, *more) -> str:
    """The keyed hash a second yes repeats: this exact request, against this
    exact saved file, for exactly what the person was shown."""
    return _seal(["confirm", ctx.id, {k: v for k, v in req.items() if k != "confirm"},
                  ctx.choices.mark, loosens, *more], _key())


def _ask_again(ctx: _Ctx, req: dict, loosens: list, why: str = "", *more) -> dict | None:
    """The answer `loosens`, or None once `req` repeats itself with it."""
    want = _confirm(ctx, req, loosens, *more)
    if want and hmac.compare_digest(req.get("confirm", ""), want):
        return None
    if not want:
        return no("failed", "The key its choices are sealed with can't be read.")
    return no("loosens", why or f"This lets {ctx.name} do more than it can now.",
              confirm=want, loosens=loosens)


def _row(key, label, was, now) -> dict:
    return {"key": key, "label": label, "was": was, "now": now}


def _values_problem(asked: dict, parts: dict, ctx: _Ctx, had: dict, links=True) -> str:
    for key, value in asked.items():
        part = parts.get(key)
        if part is None:
            return "It has no such setting."
        why = misfit(part, value, ctx.page, links) or _not_there(part, value, ctx, had.get(key))
        if why:
            return f"{part['label']}: {_sentence(why)}"
        if links and ctx.program == "agy" and part.get("rule") == "paths.only" \
                and any(os.path.isfile(os.path.expanduser(path)) for path in value):
            return "Look in takes folders for an agent running on Antigravity."
    return ""


def _not_there(part, value, ctx, had) -> str:
    """A note or a place that is not one now. What was chosen before may stay."""
    if part["part"] == "note-list":
        if set(value) <= set(had if isinstance(had, list) else ()):
            return ""               # none newly ticked: nothing to look up
        if ctx.notes is None:
            import appreport
            import notes
            try:
                # Once a request, and well inside the time others wait for the
                # lock this is called under.
                ctx.notes = {s["id"] for s in appreport.notes_now()}
            except Exception as e:  # noqa: BLE001
                if isinstance(e, notes.NotesError) and "busy" in str(e):
                    raise _Busy() from None
                return "the notes can't be read now"
        known = ctx.notes | set(had if isinstance(had, list)
                                                                   else ())
        return "" if set(value) <= known else "one of those notes is not there"
    if part.get("from") == "note-places" and value != had:
        import appreport
        if value not in {s["id"] for s in appreport.place_source(ctx.cfg)}:
            return "there is no such agent"
    return ""


def _set(ctx: _Ctx, req: dict) -> dict:
    if "item" in req:
        return _set_item(ctx, req)
    c = ctx.choices
    if c.state in ("missing", "unreadable"):
        return no(c.state)
    if c.state == "old":
        return no("stale", "Its settings page changed since these were saved. Use its new settings "
                           "page first.")
    if c.state == "none":
        return no("bad-value", "It has no settings of its own.")
    if req["rev"] != c.rev:
        return no("stale")
    parts = settable(ctx.page)
    why = _values_problem(req["values"], parts, ctx, c.values)
    if why:
        return no("bad-value", why)
    loosens = [_row(k, parts[k]["label"], c.values[k], v) for k, v in req["values"].items()
               if "rule" in parts[k] and looser(parts[k]["rule"], c.values[k], v)]
    # A misfit is mended here while nothing is held yet, since its rules cannot
    # be compared. Once all of it fits it is: a rule somebody else loosened
    # beside the misfit is asked about, not confirmed in passing. A switch the
    # person turns on in this very request is their own yes.
    after = {**c.values, **req["values"]}
    fits_now = not any(misfit(parts[k], v, ctx.page) for k, v in after.items())
    if fits_now:
        own = {k for k in req["values"] if "rule" not in parts[k]}
        loosens = [r for r in _past_the_record(ctx, after, loosens) if r["key"] not in own]
    if loosens:
        again = _ask_again(ctx, req, loosens)
        if again:
            return again
    elif "confirm" in req:
        return no("stale")          # confirmed something that no longer is so
    keys = {**c.data["keys"], **{k: _was(parts[k]) for k in parts}}
    values = {**c.data["values"], **c.values, **req["values"]}
    _commit(ctx.id, {"choices.json": _choices_file(ctx.id, c.rev + 1, ctx.page_fp, keys, values)})
    kept = _kept(ctx, after) if fits_now else None
    if kept:
        return kept
    before = {k: c.values[k] for k in req["values"]}
    fits = not any(misfit(parts[k], v, ctx.page) for k, v in before.items())
    return _yes(c.rev + 1, {"op": "set", "fingerprint": req["fingerprint"], "rev": c.rev + 1,
                            "values": before} if fits else None, _said(parts, before, req["values"]))


def _said(parts: dict, before: dict, values: dict) -> str:
    """"Saved.", and which of the places just added is not there: one slip of
    the finger in "Never touch" protects nothing and looks as if it did. For the
    page only; a proposal's answer says how many settings changed."""
    gone = []
    for k, v in values.items():
        if parts[k]["part"] in ("path-list", "folder"):
            had = before[k] if isinstance(before[k], list) else [before[k]]
            gone += [p for p in (v if isinstance(v, list) else [v])
                     if p not in had and not os.path.lexists(os.path.expanduser(p))]
    if not gone:
        return "Saved."
    more = f" (and {len(gone) - 1} more)" if len(gone) > 1 else ""
    return f"Saved. There is nothing at {plain_label(gone[0])}{more} now, so check how it is written."


def _set_item(ctx: _Ctx, req: dict) -> dict:
    got = items(ctx.id)
    if got.state != "ok":
        return no("unreadable", "Its list of watches can't be read, so nothing can be changed.")
    one = next((i for i in got.items if i["id"] == req["item"]), None)
    if one is None:
        return no("no-item")
    if one["rev"] != req["rev"] or "confirm" in req:
        return no("stale")
    parts = settable(ctx.page, per_item=True)
    why = _values_problem(req["values"], parts, ctx, one["values"])
    if why:
        return no("bad-value", why)
    new = {**one, "rev": one["rev"] + 1, "values": {**one["values"], **req["values"]}}
    _save_items(ctx.id, [new if i is one else i for i in got.items], got.stopped)
    return _yes(new["rev"], {"op": "set", "fingerprint": req["fingerprint"], "item": one["id"],
                             "rev": new["rev"],
                             "values": {k: one["values"][k] for k in req["values"]}})


# --- a change an agent proposes, for the person to say yes to (appproposals) ----------------------

#: The most one card may have to show. More is changed on the page: a card
#: never leaves a part of what it asks for out.
PROPOSAL_TEXT_MAX = 8000
_LISTS = ("path-list", "text-list", "note-list", "table")
_MOVED = no("stale", "Its settings changed after this was proposed. Ask it again.")


def propose(agent_id, fingerprint, values, item=None) -> dict:
    """What a `set` of `values` would change, with nothing written: {"ok": True,
    "request", "rows", "loosens", "bound", "name", "itemLabel"}, or a refusal
    as change() words one. The rows, before and after, are made from the
    settings file and the saved choices, never from the agent's words. `bound`
    ties the request to those very rows, that very saved file and the approval
    as it is now (accept)."""
    try:
        raw = {"op": "set", "fingerprint": fingerprint, "rev": 0, "values": values}
        req, wrong = parse_request(raw if item is None else {**raw, "item": item})
        if wrong:
            return wrong
        req = json.loads(json.dumps(req))
        with _locked():
            ctx = _Ctx(agent_id)
            return _early(ctx, req) or _proposal(ctx, req)
    except _Busy:
        return no("busy")
    except Exception as e:  # noqa: BLE001 -- unsure: nothing to put on a card
        return no("failed", f"It could not be checked ({type(e).__name__}).")


def accept(agent_id, proposal: dict, loosen: bool) -> dict:
    """Write a proposal the person said yes to, through the same code as `set`.
    Called by the daemon alone, from the answer to that proposal's card
    (cards.Desk.answer); `loosen` is that answer's, true only for the second
    yes. Everything is worked out again under the lock: unless it comes to the
    same rows on the same saved file, it is `stale` and nothing is written."""
    try:
        with _locked():
            ctx = _Ctx(agent_id)
            req = proposal["request"]
            got = _early(ctx, req)
            if got:
                return _MOVED if got["code"] == "stale" else got
            now = _proposal(ctx, req)
            if not now["ok"]:
                return now if now["code"] in ("missing", "unreadable", "no-item") else _MOVED
            if not hmac.compare_digest(now["bound"], proposal["bound"]):
                return _MOVED
            if now["loosens"] and loosen is not True:
                return no("loosens", "Letting it do more needs a second yes.")
            got = _set(ctx, req)
            if got.get("code") == "loosens" and loosen is True:
                marked = {r["key"] for r in now["rows"] if r["loosens"]}
                if not {r["key"] for r in got["loosens"]} <= marked:
                    # Never a yes to something the card didn't show as more.
                    return no("stale", "Saving this would also confirm a change the card doesn't "
                                       "show. Look at its settings page first.")
                got = _set(ctx, {**req, "confirm": got["confirm"]})
            if not got["ok"] and str(got.get("why", "")).startswith(SAVED_BUT):
                # The change took effect: the card and the agent are told so,
                # never "nothing was changed".
                _changed(agent_id)
                return _yes(req["rev"] + 1, None, got["why"])
    except _Busy:
        return no("busy")
    except _TooBig:
        return no("too-big")
    except Exception as e:  # noqa: BLE001 -- nothing is claimed as saved
        return no("failed", f"It could not be saved ({type(e).__name__}). Look again before you "
                            "change it.")
    if got["ok"]:
        n = len(req["values"])
        got["said"] = "Changed 1 setting." if n == 1 else f"Changed {n} settings."
        _changed(agent_id)
    return got


def _proposal(ctx: _Ctx, req: dict) -> dict:
    c = ctx.choices
    if c.state in ("missing", "unreadable"):
        return no(c.state)
    if c.state != "ok":
        return no("stale", "Its settings can't be changed until you have looked at its page.")
    parts, had, rev, mark, label = settable(ctx.page), c.values, c.rev, c.mark, ""
    if "item" in req:
        got = items(ctx.id)
        if got.state != "ok":
            return no("unreadable", "Its list of watches can't be read, so nothing can be changed.")
        one = next((i for i in got.items if i["id"] == req["item"]), None)
        if one is None:
            return no("no-item")
        parts, had, rev = settable(ctx.page, per_item=True), one["values"], one["rev"]
        mark, label = [c.mark, got.mark], _which(one, got.items)
    if not req["values"].keys() <= parts.keys():
        return no("bad-value", _keys_there_are(ctx.page, parts, "item" in req))
    # Where a link leads is for the person's card and page: the agent is not told.
    why = _values_problem(req["values"], parts, ctx, had, links=False)
    if why:
        return no("bad-value", why)
    values = {k: v for k, v in req["values"].items() if v != had.get(k)}
    if not values:
        return no("bad-value", "They are set that way already.")
    rows = [_change_row(ctx, parts[k], had.get(k), v) for k, v in values.items()]
    labels = [p["label"] for p in parts.values()]
    for row in rows:
        if labels.count(row["label"]) > 1:
            row["label"] = _which_setting(ctx.page, parts, row["key"])
        gate = parts[row["key"]].get("needs")
        if gate and {**had, **values}.get(gate) is not True:
            row["off"] = parts[gate]["label"]       # saved, and counts for nothing until then
        if row["was"] == row["now"] and not any(row.get(k) for k in ("added", "removed", "order")):
            return no("bad-value", f"{row['label']}: what would change can't be shown on a card. "
                                   "It can be changed on its page.")
        if parts[row["key"]]["part"] in ("path-list", "folder"):
            now, was = (v if isinstance(v, list) else [v] for v in
                        (values[row["key"]], had.get(row["key"])))
            new = [p for p in now if p not in was]
            if any(p != " ".join(p.split()) for p in new):
                return no("bad-value", f"{row['label']}: a path with a space at an end, or two in "
                                       "a row, reads as another on a card. It can be added on its "
                                       "page.")
            # A name that only looks like the one meant is not there.
            row["missing"] = [p for p in new if not os.path.lexists(os.path.expanduser(p))]
            if not row["missing"]:
                del row["missing"]
    if len(json.dumps([rows, label], ensure_ascii=False)) > PROPOSAL_TEXT_MAX:
        return no("too-big", "That is too much to show on one card. It can be changed on its page.")
    if any(appagents._first_ignorable(t) is not None or not t.isprintable() for t in _strings(rows)):
        return no("bad-value", "One of them holds a character that can't be shown.")
    request = {**req, "rev": rev, "values": values}
    bound = _seal(["proposal", 1, ctx.id, request, ctx.entries, mark, rows,
                   label], _key())
    if not bound:
        return no("failed", "The key its choices are sealed with can't be read.")
    return {"ok": True, "request": request, "rows": rows, "bound": bound, "name": ctx.name,
            "loosens": any(r["loosens"] for r in rows), "itemLabel": label}


def _which_setting(page: Page, parts: dict, key: str) -> str:
    """A label two settings share, with its section before it, and the key
    after it where even that does not tell them apart."""
    said = {k: f"{next((s.get('title', '') for s in page['sections'] if parts[k] in s['parts']), '')}: "
               f"{p['label']}" for k, p in parts.items()}
    return f"{said[key]} ({key})" if list(said.values()).count(said[key]) > 1 else said[key]


def _keys_there_are(page: Page, parts: dict, per_item: bool) -> str:
    """For the agent alone, which is told its settings by their labels: the keys
    to propose with, and what each takes. From its own approved settings file."""
    def takes(p):
        if p["part"] in ("choice", "menu") and "options" in p:
            return " or ".join(json.dumps(o["id"]) + f" ({o['label']})" for o in p["options"])
        return {"switch": "true or false", "slider": f"{p.get('min')} to {p.get('max')}",
                "number": f"{p.get('min')} to {p.get('max')}", "time-range": 'as ["23:00", "07:00"]',
                "folder": "a path", "path-list": "a list of paths, all of them",
                "text-list": "a list, all of it"}.get(p["part"], p["part"])
    said = "It has no such setting" + (" for one watch" if per_item else "")
    if parts:
        said += ". The keys are: " + "; ".join(f"{k} = {p['label']}, {takes(p)}" for k, p in parts.items())
    if settable(page, per_item=not per_item):
        said += (". Others are the whole agent's: leave item out" if per_item
                 else ". Others are kept for each watch: give item, its id from watch_list")
    return said + "."


def _change_row(ctx: _Ctx, part: dict, was, now) -> dict:
    """One setting on a change card, before and after in words."""
    import hold
    row = {"key": part["key"], "label": part["label"], "was": _place_words(ctx, part, was),
           "now": _place_words(ctx, part, now),
           # A switch that lets it ask others or change files counts too, as it
           # does in `start`: here an agent asks for it, not the person.
           # A rule is compared as the record compares it (by name too, not
           # only by where a link leads now). Files opening by itself and a
           # phone message that says what happened are the person's to turn on.
           "loosens": "rule" in part and hold._looser(part["rule"], was, now)
           or part.get("does") in (*_GATE_SAID, "files.open") and now is True
           or part["key"] == "phoneText" and now == "what"}
    if part.get("does") == "notes.place" and now != "communal":
        # Another agent will read what this one writes: named in the second question.
        row["loosens"], row["reader"] = True, _reader(ctx, now)
    if part["part"] in _LISTS:
        # One by one: a name with a comma in it reads as two in `was` and `now`.
        def said(one):
            if isinstance(one, list):       # a table's row, each cell by its column
                return ", ".join(f"{c['label']}: {json.dumps(v, ensure_ascii=False)}"
                                 for c, v in zip(part["columns"], one))
            return one.split("@")[0] if part["part"] == "note-list" else one
        new = [v for v in now if v not in was]
        row["added"] = [said(v) for v in new]
        row["removed"] = [said(v) for v in was if v not in now]
        if [v for v in was if v in now] + new != list(now):
            row["order"] = [said(v) for v in now]   # not only longer or shorter
    return row


def _reader(ctx: _Ctx, agent_id: str) -> str:
    """The agent that will read new notes, by name; its id when it has none."""
    if agent_id == "main":
        return ctx.cfg.main_label()
    return (ctx.cfg.agent_by_id(agent_id) or {}).get("label") or agent_id


def _which(item: dict, live: list) -> str:
    """The watch a card is about, told apart from every other one: a file by its
    whole path, and any two that still read alike by their ids."""
    def said(one):
        path = one["target"].get("path") if one["kind"] == "file" else None
        return f"{one['label']} ({path})" if isinstance(path, str) else one["label"]
    mine = said(item)
    return f"{mine} ({item['id']})" if sum(said(i) == mine for i in live) > 1 else mine


def _place_words(ctx: _Ctx, part: dict, value) -> str:
    """words() for a card, where two values must never read alike: text in
    quotes, a choice whose name another shares with its id, a schedule with no
    days with its time; and an agent's place for notes by its name on the page."""
    kind, said = part["part"], words(part, value)
    if kind in ("choice", "menu"):
        options = part.get("options", ())
        if part.get("from") == "note-places":
            import appreport
            options = appreport.place_source(ctx.cfg)
        mine = [o["label"] for o in options if o["id"] == value]
        if not mine:
            return said
        return f"{mine[0]} ({value})" if [o["label"] for o in options].count(mine[0]) > 1 \
            else mine[0]
    if kind == "text":
        return f"“{value}”" if value else "nothing"
    if kind == "schedule" and not value["days"]:
        return f"never (time kept: {value['at']})"
    return said


def _strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, (list, dict)):
        for v in value.values() if isinstance(value, dict) else value:
            yield from _strings(v)


def _stop_op(ctx: _Ctx, req: dict) -> dict:
    got = items(ctx.id)
    if got.state != "ok":
        return no("unreadable", "Its list of watches can't be read, so nothing can be stopped. "
                                "None of them is running.")
    one = next((i for i in got.items if i["id"] == req["item"]), None)
    if one is None:
        return no("no-item")
    if one["rev"] != req["rev"]:
        return no("stale")
    _stop(ctx.id, got, one)
    return _yes(0, {"op": "restore", "fingerprint": req["fingerprint"], "item": one["id"],
                    "rev": one["rev"] + 1}, f"Stopped watching {one['label']}.")


def _restore(ctx: _Ctx, req: dict) -> dict:
    got = items(ctx.id)
    if got.state != "ok":
        return no("unreadable", "Its list of watches can't be read, so nothing can come back.")
    gone = next((s for s in got.stopped if s["item"]["id"] == req["item"]
                 and _age(s["at"]) <= RESTORE_S), None)
    if gone is None or any(i["id"] == req["item"] for i in got.items):
        return no("no-item", "It can't be brought back any more.")
    if gone["item"]["rev"] != req["rev"]:
        return no("stale")
    watches = ctx.agent.manifest.get("watches")
    if not isinstance(watches, dict) or gone["item"]["kind"] not in watches["kinds"]:
        return no("not-approved", "It is not approved to watch that any more.")
    if len(got.items) >= ITEMS_MAX:
        return no("too-big", f"It already watches {ITEMS_MAX} things. Stop one first.")
    back = {**gone["item"], "rev": gone["item"]["rev"] + 1}
    _save_items(ctx.id, [*got.items, back], [s for s in got.stopped if s is not gone])
    return _yes(back["rev"], None, f"Watching {back['label']} again.")


def _do(agent_id, req: dict) -> dict:
    ctx = _Ctx(agent_id)
    early = _early(ctx, req)
    if early:
        return early
    if ctx.choices.state != "ok":
        return no("failed", _sentence(ctx.choices.why or "It has no settings of its own"))
    if does_part(ctx.page, req["does"]) is None:
        return no("bad-value", "It has no such button.")
    if (req["does"] == "notify.test") != ("item" in req):
        return no("bad-value")
    if "item" in req:
        got = items(agent_id)
        if got.state != "ok" or not any(i["id"] == req["item"] for i in got.items):
            return no("no-item")
    import appservices
    ok, said = appservices.act(req["does"], agent_id, req.get("item", ""))
    return _yes(0, None, said) if ok is True else no("failed", _sentence(said))


# --- start and reset: the file made, or made again ----------------------------------------------

def _defaults(page) -> tuple[dict, dict]:
    parts = settable(page)
    return ({k: _was(p) for k, p in parts.items()},
            {k: json.loads(json.dumps(p["default"])) for k, p in parts.items()})


#: A switch that is gone from the page, so its own label is too.
_GATE_SAID = {"asks.allow": "Asking other agents", "changes.allow": "Changing files"}


def _named_in_full(manifest) -> list[str]:
    return sorted({p for p in _edit_paths(manifest) if "*" not in p})


def _still_able(does: str, manifest: dict) -> bool:
    return bool(manifest.get("asks")) if does == "asks.allow" else bool(_edit_paths(manifest))


def _loosened(ctx: _Ctx, data: dict | None, keys: dict, values: dict) -> list[dict]:
    """What the agent could do under `values` that it could not under the
    saved file `data` (None: whatever it was is not known)."""
    out, labels, parts = [], ctx.label_of, settable(ctx.page)
    was_keys = data["keys"] if data else {}
    old = {w["rule"]: (k, data["values"][k]) for k, w in was_keys.items() if w["rule"]}
    if data is None:
        old = {r: (e.get("key") if isinstance(e.get("key"), str) else "", None)
               for r, e in labels.items() if r in appagents.SETTING_RULES}
    keys = {k: w for k, w in keys.items() if k in parts}     # not what is only remembered
    new = {w["rule"]: k for k, w in keys.items() if w["rule"]}
    for rule, key in new.items():
        if rule in old:
            was = old[rule][1]
            if was is None or looser(rule, was, values[key]):
                out.append(_row(key, parts[key]["label"], was, values[key]))
        elif data is None:
            out.append(_row(key, parts[key]["label"], None, values[key]))
    for rule, (key, was) in old.items():
        if rule not in new:
            out.append(_row(key, labels.get(rule, {}).get("label") or key, was, None))
    # Switches Agent Voice itself acts on.
    for key, w in keys.items():
        if w["part"] == "switch" and w["does"] and values[key] is True:
            before = was_keys.get(key, {})
            kept = before.get("does") == w["does"] and data["values"].get(key) is True
            if data is not None and not kept:
                was = data["values"].get(key) if before.get("does") == w["does"] else None
                out.append(_row(key, parts[key]["label"], was, True))
    now_does = {w["does"] for w in keys.values()}
    for key, w in was_keys.items():
        if w["does"] in ("asks.allow", "changes.allow") and w["does"] not in now_does \
                and data["values"].get(key) is False \
                and _still_able(w["does"], ctx.agent.manifest):
            out.append(_row("" if key.startswith("off:") else key, _GATE_SAID[w["does"]], False,
                            None))
    # A file an edit change names in full is read past the rules on files.
    files = [new[r] for r in ("files.contents", "files.limit") if r in new]
    if files:
        approved = next((e["approved"] for e in ctx.entries
                         if isinstance(e.get("approved"), dict)), None)
        try:
            then = _named_in_full(approved)
        except (AttributeError, TypeError):
            then = []
        now = _named_in_full(ctx.agent.manifest)
        if set(now) - set(then):
            out.append(_row(files[0], "Files it may always open", then or None, now))
    return out


def had_choices(entries: list) -> bool:
    """Whether an approval given before means there were choices, so that a
    missing file was lost. Only a valid approval that had no settings page
    can say there were no choices."""
    def mark(v) -> bool:
        return isinstance(v, str) and _FP.fullmatch(v) is not None

    def none(e) -> bool:
        was, parts = e.get("approved"), e.get("parts")
        if appagents.schema_errors(was) or was["id"] != e.get("id") \
                or not isinstance(parts, dict):
            return False
        names = {"manifest", "instructions", "skills"}
        if appagents.format_of(was) == appagents.FORMAT_2:
            names |= {"settings", "ignore"}
            ignore = was.get("excludedPaths", {}).get("ignoreFile")
            if "settings" in was or e.get("rules") != [] or parts.get("settings") != "" \
                    or not (mark(parts.get("ignore")) if ignore else parts.get("ignore") == ""):
                return False
        elif "rules" in e:
            return False
        return (set(parts) == names
                and mark(parts["manifest"]) and mark(parts["instructions"])
                and isinstance(parts["skills"], dict) and all(map(mark, parts["skills"].values()))
                and set(parts["skills"]) == {s["name"] for s in was.get("skills", [])})
    return not all(map(none, entries))


def _start(ctx: _Ctx, req: dict) -> dict:
    file = _read_choices(ctx.id)
    if ctx.page is None:
        return _start_without_page(ctx, req, file)
    if file.state == "unreadable":
        return no("unreadable")
    if file.state == "missing":
        if had_choices(ctx.entries):
            return no("missing")
        keys, values = _defaults(ctx.page)
        _commit(ctx.id, {"choices.json": _choices_file(ctx.id, 1, ctx.page_fp, keys, values),
                         "watches.json": _items_after(ctx)})
        return _kept(ctx, values) or _yes(1, None, "")
    data = file.data
    if ctx.choices.state == "unreadable":       # sealed, but not for this page's settings
        return no("unreadable")
    keys, values, _ = _settled(ctx.agent, ctx.choices, data)
    loosens = _past_the_record(ctx, values, _loosened(ctx, data, keys, values))
    if loosens:
        again = _ask_again(ctx, req, loosens)
        if again:
            return again
    elif "confirm" in req:
        return no("stale")
    _commit(ctx.id, {"choices.json": _choices_file(ctx.id, data["rev"] + 1, ctx.page_fp, keys,
                                                   values), "watches.json": _items_after(ctx)})
    return _kept(ctx, values) or _yes(data["rev"] + 1, None, "")


def choice_preview(agent, choices) -> tuple[dict | None, list[dict]]:
    """Preview the settings after approval, and the choices replaced by defaults."""
    if agent.page is None or choices.data is None:
        return None, []
    _, values, replaced = _settled(agent, choices, choices.data)
    return {key: values[key] for key in settable(agent.page)}, replaced


def _settled(agent, choices, data: dict) -> tuple[dict, dict, list]:
    """Carry over choices that still fit. A rule's value follows its rule."""
    page = agent.page
    keys, values = _defaults(page)
    replaced = []
    same = agent.approved and choices.state in ("ok", "misfit")
    old_rules = {w["rule"]: data["values"][k] for k, w in data["keys"].items() if w["rule"]}
    for key, part in settable(page).items():
        rule = keys[key]["rule"]
        if rule and rule in old_rules:
            was = old_rules[rule]
        elif not rule and key in data["values"]:
            before = data["keys"][key]
            kinds = {before["part"], keys[key]["part"]}
            # A value saved for one kind of part says nothing about another: a
            # text "theme" is not the choice of that name.
            if before["rule"] or before["does"] != keys[key]["does"] \
                    or len(kinds) > 1 and kinds != {"slider", "number"}:
                continue
            was = data["values"][key]
        else:
            continue
        if not same and misfit(part, was, page):
            replaced.append(_row(key, part["label"], was, values[key]))
        else:
            values[key] = was
    for key, w in data["keys"].items():
        # Kept and ignored, so a setting that comes back has its value. Never a
        # rule or a switch with a job: those are only ever the page's own.
        if key not in keys and not w["rule"] and not w["does"] and key in data["values"]:
            keys[key], values[key] = w, data["values"][key]
    _remember_off(agent, data, keys, values)
    return keys, values, replaced


def _remember_off(agent, data: dict, keys: dict, values: dict) -> None:
    """A switch that was off over something the agent cannot do for now is
    remembered, or the ability would come back switched on and unasked. Under a
    name no page's key can have, so nothing on a page takes its place; with no
    page, under its own, where it is what that page would find. One that was
    asked about (the agent can do it) is dropped: that was answered."""
    was = {w["does"] for k, w in data["keys"].items()
           if w["does"] in _GATE_SAID and data["values"].get(k) is False}
    for key in [k for k, w in keys.items() if k.startswith("off:") or (
            agent.page is None and w["does"] in _GATE_SAID
            and _still_able(w["does"], agent.manifest))]:
        del keys[key], values[key]
    for does in was:
        if not _still_able(does, agent.manifest) \
                and (agent.page is not None or does not in {w["does"] for w in keys.values()}):
            keys[f"off:{does}"] = {"part": "switch", "rule": "", "does": does}
            values[f"off:{does}"] = False


def _start_without_page(ctx: _Ctx, req: dict, file: Choices) -> dict:
    """The agent has no settings file now. If it had one, that is asked about
    a second time, with whatever it held the agent to. Once approved without
    one, there is nothing left to loosen."""
    data = file.data if file.state == "ok" else None
    had = [e["approved"].get("settings") if isinstance(e.get("approved"), dict) else "?"
           for e in ctx.entries]
    # A switch that was off is looked at on every start; the page and its rules
    # only until the person approved the agent without them.
    loosens = [x for x in _loosened(ctx, data, {}, {}) if x["was"] is False]
    if any(had) or (not had and file.state != "missing"):
        loosens = [_row("", "Its settings page", next((h for h in had if h and h != "?"), None),
                        None), *_loosened(ctx, data, {}, {})]
        if data is None:
            # Whether a switch over these was off cannot be told any more.
            loosens += [_row("", said, None, None) for does, said in _GATE_SAID.items()
                        if _still_able(does, ctx.agent.manifest)]
    if loosens:
        again = _ask_again(ctx, req, loosens, "", file.mark)
        if again:
            return again
    elif "confirm" in req:
        return no("stale")
    if data is None:
        _commit(ctx.id, {"watches.json": _items_after(ctx)})
        return _kept(ctx, {}) or _yes(0, None, "")
    keys, values = dict(data["keys"]), dict(data["values"])
    _remember_off(ctx.agent, data, keys, values)
    # For no page at all now: the one they were for has to be settled again, so
    # nothing dropped here comes back as its default.
    _commit(ctx.id, {"choices.json": _choices_file(ctx.id, data["rev"] + 1, "", keys, values),
                     "watches.json": _items_after(ctx)})
    return _kept(ctx, values) or _yes(data["rev"] + 1, None, "")


def _reset(ctx: _Ctx, req: dict) -> dict:
    if ctx.page is None:
        return no("bad-value", "It has no settings of its own.")
    # What is there is known before it is read, is part of what is said yes to,
    # and is still that when it is moved.
    choices_at, watches_at = (_identity(ctx.id, n) for n in ("choices.json", "watches.json"))
    file = _read_choices(ctx.id)
    data = file.data if file.state == "ok" else None
    keys, values = _defaults(ctx.page)
    loosens = _past_the_record(ctx, values, _loosened(ctx, data, keys, values))
    lost = items(ctx.id).state != "ok"      # its list of watches; a good one is left alone
    if not choices_at or (lost and not watches_at):
        return no("failed", "What is saved for it can't be looked at, so it can't be replaced.")
    why = f"This throws away every choice you made for {ctx.name}, its rules included."
    if lost:
        why += " Its list of watches can't be read either, so those watches will stop."
    again = _ask_again(ctx, req, loosens, why, choices_at, watches_at if lost else "")
    if again:
        return again
    # A file whose rev is not known: past any the page could still hold.
    rev = data["rev"] + 1 if data else int(time.time())
    new = _choices_file(ctx.id, rev, ctx.page_fp, keys, values)
    _measured(new)
    if _identity(ctx.id, "choices.json") != choices_at \
            or (lost and _identity(ctx.id, "watches.json") != watches_at):
        return no("stale")
    # Cut short from here on, the choices are missing: the agent stops.
    _set_aside(ctx.id, "choices.json", choices_at)
    if lost:
        _set_aside(ctx.id, "watches.json", watches_at)
    _commit(ctx.id, {"choices.json": new})
    return _kept(ctx, values) or _yes(rev, None, "Started again.")


def _past_the_record(ctx: _Ctx, values: dict, loosens: list) -> list:
    """`loosens`, with what of `values` goes past what the person confirmed
    (hold.unconfirmed): a file somebody else wrote is asked about, not taken
    over. Its `was` is the confirmed value, so that row takes the place of one
    worked out from the file."""
    import hold
    more = hold.unconfirmed(ctx.id, ctx.page, values)
    keys = {r["key"] for r in more}
    return [r for r in loosens if r["key"] not in keys] + more


#: How the answer begins when the change is saved and only what goes with it failed.
SAVED_BUT = "It was saved, but "


def _kept(ctx: _Ctx, values: dict) -> dict | None:
    """What was just written is what the person confirmed (hold.saved): after
    the file, so that a stop in between leaves it held. The answer when that
    could not be written down, else None."""
    import hold
    why = hold.saved(ctx.id, hold.powers_of(ctx.page, values))
    return no("failed", f"{SAVED_BUT}{why}. Confirm it on this page.") if why else None


def put_back(agent, powers: dict) -> str:
    """Undo of rules changed outside the page: the confirmed values written
    into the choices again, under the lock its caller holds. Why not, or ""."""
    if agent is None or not agent.ok or agent.page is None:
        return "Its settings page can't be used, so nothing was put back."
    c = read(agent.id, agent.page, (agent.parts or {}).get("settings", ""))
    if c.state != "ok":
        return "Its saved choices can't be used. Start them again instead."
    import hold
    named = hold._named(agent.page)
    if set(powers) != set(named):
        return "Its settings page changed since you confirmed it. Confirm it as it is, or start " \
               "its choices again."
    values = {**c.data["values"], **c.values, **{named[p]["key"]: v for p, v in powers.items()}}
    if any(misfit(named[p], v, agent.page) for p, v in powers.items()):
        return "What you confirmed no longer fits its settings page. Choose it again."
    keys = {**c.data["keys"], **{k: _was(p) for k, p in settable(agent.page).items()}}
    _commit(agent.id, {"choices.json": _choices_file(agent.id, c.rev + 1,
                                                     agent.parts["settings"], keys, values)})
    _changed(agent.id)
    return ""


def _changed(agent_id) -> None:
    try:
        import appservices
        appservices.changed(agent_id)
    except Exception:  # noqa: BLE001 -- a service never undoes a save
        pass
