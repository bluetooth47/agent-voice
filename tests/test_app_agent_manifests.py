"""The application agent manifest schema and its three drafted examples
(R2, docs/app-agents/).

Standard library only: the checker in docs/app-agents/schema_check.py is
loaded with runpy, which compiles it without writing bytecode into the tree.
E1a's daemon/appagents.py is what enforces manifests; this holds the
drafts to the schema G1 freezes, and the schema to being generic.
"""
from __future__ import annotations

import copy
import json
import re
import runpy
import shutil
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs" / "app-agents"
CHECK = runpy.run_path(str(DOCS / "schema_check.py"))
SCHEMA = CHECK["load_schema"]()
V1 = ROOT / "tests" / "fixtures" / "app-agents" / "v1"
V2 = ROOT / "tests" / "fixtures" / "app-agents" / "v2"
EXAMPLES = sorted(V1.glob("*/manifest.json"))


def _errors(value) -> list[str]:
    return CHECK["errors"](value, SCHEMA, SCHEMA)


def _example(name: str) -> dict:
    return json.loads((V1 / name / "manifest.json").read_text())


def test_there_are_three_examples():
    assert [p.parent.name for p in EXAMPLES] == ["file-agent", "visualizer", "web-agent"]


@pytest.mark.parametrize("path", EXAMPLES, ids=lambda p: p.parent.name)
def test_each_example_validates(path):
    assert _errors(json.loads(path.read_text())) == []


@pytest.mark.parametrize("path", EXAMPLES, ids=lambda p: p.parent.name)
def test_each_example_is_in_a_folder_named_for_its_id_with_its_files(path):
    m = json.loads(path.read_text())
    assert m["id"] == path.parent.name
    assert (path.parent / m["instructions"]).is_file()
    if "ignoreFile" in m.get("excludedPaths", {}):
        assert (path.parent / m["excludedPaths"]["ignoreFile"]).is_file()


def _string_values(node):
    if isinstance(node, str):
        yield node
    elif isinstance(node, list):
        for item in node:
            yield from _string_values(item)
    elif isinstance(node, dict):
        for key, item in node.items():
            if key not in ("description", "required"):
                yield from _string_values(item)


def test_nothing_in_the_schema_names_an_example():
    text = (DOCS / "manifest.schema.json").read_text().lower()
    values = {v.lower() for v in _string_values(SCHEMA)}
    for path in EXAMPLES:
        m = json.loads(path.read_text())
        named = [m["id"], m["name"].lower(), m["wakePhrase"], m["job"].lower()]
        named += [p.lower() for c in m.get("changes", []) for p in c.get("paths", [])]
        named += [c["what"].lower() for c in m.get("changes", [])]
        named += [s["name"].lower() for s in m.get("skills", [])]
        named += [m["model"].get("model", "").lower()] if m["model"].get("model") else []
        named += [m["excludedPaths"]["ignoreFile"]] if "ignoreFile" in m.get("excludedPaths", {}) else []
        named += [label for label in m["reply"]["shape"] if " " in label]
        for word in named:
            assert word not in text, f"the schema names {word!r} from {path.parent.name}"
        # A one-word label ("answer", "paths") is an ordinary word in a
        # description, but never a value the schema itself holds.
        for label in m["reply"]["shape"]:
            assert label not in values, f"the schema holds {label!r} from {path.parent.name}"
    for word in ("index.md", "visualiz", "file agent", "web agent", "agent-visuals"):
        assert word not in text


def test_the_checker_refuses_a_keyword_it_does_not_know():
    bad = copy.deepcopy(SCHEMA)
    bad["properties"]["level"]["not"] = {}
    assert CHECK["_unknown_keywords"](bad)
    assert CHECK["_unknown_keywords"](SCHEMA) == []


@pytest.mark.parametrize("where, key, value, said", [
    (("properties", "notes"), "type", "boolean", "#/properties/notes: type 'boolean'"),
    (("properties", "reply"), "type", "number", "#/properties/reply: type 'number'"),
    (("properties", "name"), "pattern", "([", "#/properties/name: pattern does not compile"),
    (("allOf", 0), "iff", {}, "#/allOf/0: unknown keyword iff"),
    (("allOf", 1, "then"), "$ref", "#/$defs/nothing", "#/allOf/1/then: $ref to nothing"),
    (("properties", "id"), "pattern", "[a-z]+", "#/properties/id: pattern is not anchored"),
    (("properties", "id"), "pattern", "^[a-z]+", "#/properties/id: pattern is not anchored"),
])
def test_the_checker_refuses_what_it_cannot_validate_and_says_where(where, key, value, said):
    bad = copy.deepcopy(SCHEMA)
    node = bad
    for step in where:
        node = node[step]
    node[key] = value
    found = CHECK["_unknown_keywords"](bad)
    assert len(found) == 1 and found[0].startswith(said), found


def test_a_schema_with_a_key_given_twice_is_refused(tmp_path):
    text = (DOCS / "manifest.schema.json").read_text()
    twice = text.replace('"additionalProperties": false,',
                         '"additionalProperties": false, "additionalProperties": true,', 1)
    assert twice != text
    (tmp_path / "schema.json").write_text(twice)
    with pytest.raises(SystemExit, match="given twice"):
        CHECK["load_schema"](tmp_path / "schema.json")
    (tmp_path / "schema.json").write_text(text)
    assert CHECK["load_schema"](tmp_path / "schema.json") == SCHEMA


def _check(value, schema):
    return CHECK["errors"](value, schema, {"$defs": {"short": {"type": "string", "maxLength": 3}}})


def test_the_checker_applies_the_words_beside_a_ref():
    assert _check("abcd", {"$ref": "#/$defs/short"})
    assert _check("ab", {"$ref": "#/$defs/short", "pattern": "^x+$"})
    assert _check("xx", {"$ref": "#/$defs/short", "pattern": "^x+$"}) == []


def test_the_checker_bounds_every_number_not_only_integers():
    assert _check(1.5, {"maximum": 1})
    assert _check(0.5, {"minimum": 1})
    assert _check(1.0, {"maximum": 1}) == []


def test_numbers_compare_by_json_type_everywhere():
    """One rule (schema_check.py's docstring): 1.0 is a number, never the
    integer 1, for const, enum, type and uniqueItems alike."""
    assert _check(1.0, {"const": 1})
    assert _check(1.0, {"enum": [1]})
    assert _check(1.0, {"type": "integer"})
    assert _check([1, 1.0], {"uniqueItems": True}) == []
    assert _check([1, 1], {"uniqueItems": True})
    assert _check([True, 1], {"uniqueItems": True}) == []


def test_every_pattern_in_the_schema_is_anchored():
    patterns = []

    def walk(node):
        if isinstance(node, dict):
            for k, v in node.items():
                if k == "pattern":
                    patterns.append(v)
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)
    walk(SCHEMA)
    assert len(patterns) >= 10
    for p in patterns:
        assert p.startswith("^") and p.endswith("$"), p


def test_a_key_given_twice_is_refused(tmp_path):
    text = (V1 / "file-agent" / "manifest.json").read_text()
    twice = text.replace('"level": "edits",', '"level": "edits", "level": "trusted",')
    assert twice != text
    (tmp_path / "manifest.json").write_text(twice)
    assert CHECK["check"](tmp_path / "manifest.json", SCHEMA)
    (tmp_path / "manifest.json").write_text(text)
    assert CHECK["check"](tmp_path / "manifest.json", SCHEMA) == []


def _set(key, value):
    return lambda m: m.update({key: value})


def _path(value):
    return lambda m: m["changes"][0].update(paths=[value])


def _add_change(change):
    return lambda m: m.setdefault("changes", []).append(change)


def _tools(*more):
    return lambda m: m["tools"].extend(more)


def _change(change, *tools):
    """Add `change`, and the tools it needs, so only the change is wrong."""
    return lambda m: (m["tools"].extend(tools), m.setdefault("changes", []).append(change))


class _Instead:
    """A break that replaces the whole manifest rather than changing it."""
    def __init__(self, value):
        self.value = value


def _instead(value):
    return lambda m: _Instead(value)


def _apply(m, breaks):
    out = breaks(m)
    return out.value if isinstance(out, _Instead) else m


def _meeting_every_rule(breaks):
    """`breaks` on a manifest that meets every rule between fields, so a
    change with no tool, or one that is not an object, is refused by the
    change rules themselves and not by a rule between fields it trips."""
    def run(m):
        m.pop("excludedPaths", None)
        m.update(notes="write", tools=["read", "edit", "shell", "desktop", "browser"])
        return breaks(m)
    return run


SHELL_CHANGE = {"tool": "shell", "what": "Runs the build."}

#: Characters the plain-text fields refuse, each of which a card would show
#: as nothing, or would let the text lie about its order or its end.
INVISIBLE = {"an Arabic letter mark": "\u061c", "a byte-order mark": "\ufeff",
             "a zero-width space": "\u200b", "a soft hyphen": "\u00ad",
             "a word joiner": "\u2060", "a Mongolian vowel separator": "\u180e",
             "a lone surrogate": "\ud800",
             "an interlinear annotation anchor": "\ufff9",
             "an interlinear annotation separator": "\ufffa",
             "an interlinear annotation terminator": "\ufffb"}


# Each of these is a passing example with one thing broken (the file agent
# unless another is named); every one must fail. Undo the matching rule in
# manifest.schema.json and its case goes green.
BROKEN = {
    "unknown key": _set("extra", 1),
    "no reply": lambda m: m.pop("reply"),
    "reply cap over the ceiling": lambda m: m["reply"].update(maxChars=2001),
    "reply cap under the floor": lambda m: m["reply"].update(maxChars=99),
    "shape label with a capital": lambda m: m["reply"].update(shape=["Paths"]),
    "shape label with a newline": lambda m: m["reply"].update(shape=["paths\n"]),
    "level that is not one": _set("level", "read-only"),
    "id with a capital": _set("id", "File-agent"),
    "id too long": _set("id", "a" * 49),
    "id with a newline after it": _set("id", "file-agent\n"),
    "id main": _set("id", "main"),
    "id guide": _set("id", "guide"),
    "id person": _set("id", "person"),
    "id communal": _set("id", "communal"),
    "id you": _set("id", "you"),
    "name with markup": _set("name", "<b>x</b>"),
    "name with a line separator": _set("name", "File\u2028agent"),
    "name with a bidi override": _set("name", "File \u202eagent"),
    "wake phrase of four words": _set("wakePhrase", "hey there file agent"),
    "wake phrase with a digit": _set("wakePhrase", "agent 2"),
    "wake phrase with a newline after it": _set("wakePhrase", "file agent\n"),
    "job on two lines": _set("job", "Finds files.\nAnd more."),
    "job with a newline after it": _set("job", "Finds where a file or folder is.\n"),
    "job with markup": _set("job", "Finds <b>files</b> for you"),
    "job with a C1 next line": _set("job", "Finds files\u0085and more"),
    "job with a bidi isolate": _set("job", "Finds files \u2066for you"),
    "job too long": _set("job", "x" * 121),
    "endpoint program": lambda m: m["model"].update(program="endpoint"),
    "tool nobody knows": _tools("teleport"),
    "a tool twice": _tools("read"),
    "edit change with no paths": lambda m: m["changes"][0].pop("paths"),
    "edit change with nine paths": lambda m: m["changes"][0].update(
        paths=[f"~/Documents/d{i}/**" for i in range(9)]),
    "change sentence on two lines": lambda m: m["changes"][0].update(what="Keeps the index\ncurrent."),
    "change sentence with a bidi override": lambda m: m["changes"][0].update(
        what="Keeps the \u202eindex current."),
    "edit change climbing out": _path("~/Documents/../.ssh/x"),
    "relative change path": _path("Documents/x"),
    "path ending in a newline": _path("~/Documents/x\n"),
    # The reviewer's list: each of these was accepted by the first schema.
    "path ~/*": _path("~/*"),
    "path ~/.*": _path("~/.*"),
    "path /*/**": _path("/*/**"),
    "path ~/**/*": _path("~/**/*"),
    "path ~/*/**": _path("~/*/**"),
    "path /home/null/**": _path("/home/null/**"),
    "path /home/**": _path("/home/**"),
    "path ~/./**": _path("~/./**"),
    "path ~//**": _path("~//**"),
    "path ~/.bashrc": _path("~/.bashrc"),
    "path ~/.local/bin/**": _path("~/.local/bin/**"),
    "path with a backslash before ..": _path("~/Documents/\\../.ssh/x"),
    "path with a hidden segment deeper": _path("~/Projects/a/.git/hooks/x"),
    "shell change with paths": _add_change({"tool": "shell", "paths": ["~/x"], "what": "runs things"}),
    "instructions in a subfolder": _set("instructions", "../orders.md"),
    "instructions with a newline after it": _set("instructions", "instructions.md\n"),
    "ignore file outside": lambda m: m["excludedPaths"].update(ignoreFile="../ignore"),
    "ignore file with a newline after it": lambda m: m["excludedPaths"].update(
        ignoreFile="private-paths\n"),
    "excluded paths with a key nobody knows": lambda m: m["excludedPaths"].update(also=["~/x"]),
    "excluded paths with shell": _tools("shell"),
    "excluded paths with a found tool server": _tools("mcp:blender"),
    "excluded paths with the browser": _tools("browser"),
    "excluded paths with the desktop": _tools("desktop"),
    "excluded paths with a found command": _tools("shell", "cli:gh"),
    "mcp tool with a newline after it": lambda m: (m.pop("excludedPaths"), m["tools"].append("mcp:x\n")),
    "edit change without the edit tool": lambda m: m["tools"].remove("edit"),
    "notes word nobody knows": _set("notes", "all"),
    "skill with no source": _set("skills", [{"name": "x"}]),
    "skill from somewhere else": _set("skills", [{"name": "x", "from": "elsewhere"}]),
    "format 2": _set("manifest", 2),
    "format true": _set("manifest", True),
    "format 1.0": _set("manifest", 1.0),
    # On the other examples.
    "web: a found command without shell": ("web-agent", _tools("cli:gh")),
    "web: mcp tool with no name": ("web-agent", _tools("mcp:")),
    "web: mcp tool starting with a dash": ("web-agent", _tools("mcp:-x")),
    "web: shell change without shell": ("web-agent", _add_change({"tool": "shell", "what": "runs things"})),
    "web: desktop change without desktop": ("web-agent", _add_change({"tool": "desktop", "what": "moves windows"})),
    "web: browser change without browser": ("web-agent", _add_change({"tool": "browser", "what": "clicks things"})),
    "visualizer: notes change with notes none": ("visualizer", _add_change({"tool": "notes", "what": "writes notes"})),
    "visualizer: notes change with notes unset": ("visualizer", lambda m: (
        m.pop("notes"), m["changes"].append({"tool": "notes", "what": "writes notes"}))),
    # Fix round 2. ? and [...] can each match a leading dot, so they would
    # bring hidden segments back: refused in every segment.
    "path [.]git deeper": _path("~/Projects/app/[.]git/hooks/pre-commit"),
    "path ?envrc deeper": _path("~/Projects/app/?envrc"),
    "path [.]vscode deeper": _path("~/Documents/x/[.]vscode/settings.json"),
    "path with a ] deeper": _path("~/Documents/x]/y"),
    "path with a ? in the first folder": _path("~/Doc?ments/x"),
    # The first folder's name starts with an ASCII letter, digit or
    # underscore (the description says so); later segments may be any letters.
    "path whose first folder starts with a letter past ASCII": _path("~/Écrits/index.txt"),
    # Integers are written as integers (schema_check.py says why).
    "reply cap written 1e3": lambda m: m["reply"].update(maxChars=json.loads("1e3")),
    # Each required key, missing.
    **{f"no {key}": (lambda key: lambda m: m.pop(key))(key)
       for key in ("manifest", "id", "name", "wakePhrase", "job", "model", "level",
                   "tools", "instructions")},
    # Each field given as the wrong kind of value.
    "not an object": _instead([]),
    "$schema a number": _set("$schema", 1),
    "$schema too long": _set("$schema", "./" + "a" * 199),
    "id a number": _set("id", 7),
    "name a number": _set("name", 7),
    "wake phrase a number": _set("wakePhrase", 7),
    "job a number": _set("job", 12345678),
    "model as text": _set("model", "claude"),
    "model name a number": lambda m: m["model"].update(model=5),
    "tools as text": _set("tools", "read"),
    "a tool that is a number": ("web-agent", _tools("shell", 5)),
    "skills as text": _set("skills", "design"),
    "a skill as text": _set("skills", ["design"]),
    "skill name a number": _set("skills", [{"name": 5, "from": "own"}]),
    "changes as an object": _meeting_every_rule(_set("changes", {"tool": "edit"})),
    "a change as text": _meeting_every_rule(_set("changes", ["edit"])),
    "paths as text": lambda m: m["changes"][0].update(paths="~/Documents/x"),
    "a path that is a number": _path(5),
    "change sentence a number": ("web-agent", _change({"tool": "shell", "what": 5}, "shell")),
    "change tool a number": ("web-agent", _change({"tool": 5, "what": "Runs the build."})),
    "instructions a number": _set("instructions", 5),
    "reply as text": _set("reply", "answer"),
    "shape as text": lambda m: m["reply"].update(shape="paths"),
    "shape label a number": lambda m: m["reply"].update(shape=[5]),
    "reply cap as text": lambda m: m["reply"].update(maxChars="800"),
    "reply cap with a fraction": lambda m: m["reply"].update(maxChars=800.5),
    "excluded paths as text": _set("excludedPaths", "private-paths"),
    "ignore file a number": lambda m: m["excludedPaths"].update(ignoreFile=5),
    # Lengths and counts, one over.
    "name too long": _set("name", "N" * 41),
    "wake phrase too long": _set("wakePhrase", "a" * 33),
    "job too short": _set("job", "Finds."),
    "change sentence too short": lambda m: m["changes"][0].update(what="Do."),
    "change sentence too long": lambda m: m["changes"][0].update(what="x" * 101),
    "seventeen tools": ("web-agent", _tools(*(f"mcp:t{i}" for i in range(16)))),
    "nine skills": _set("skills", [{"name": f"s{i}", "from": "own"} for i in range(9)]),
    "seventeen changes": lambda m: m["changes"].extend([m["changes"][0]] * 16),
    "edit change with no path": lambda m: m["changes"][0].update(paths=[]),
    "a path too long": _path("~/Documents/" + "a" * 189),
    "shape with no label": lambda m: m["reply"].update(shape=[]),
    "shape with seven labels": lambda m: m["reply"].update(shape=list("abcdefg")),
    # Repeats and keys nobody knows, inside each object.
    "the same skill twice": _set("skills", [{"name": "x", "from": "own"}] * 2),
    "the same path twice": lambda m: m["changes"][0].update(paths=["~/Documents/x"] * 2),
    "the same shape label twice": lambda m: m["reply"].update(shape=["paths", "paths"]),
    "arguments inside model": lambda m: m["model"].update(args=["--dangerously-skip-permissions"]),
    "a skill with a key nobody knows": _set("skills", [{"name": "x", "from": "own", "run": "y"}]),
    "an edit change with a key nobody knows": lambda m: m["changes"][0].update(also=1),
    "a shell change with a key nobody knows": ("web-agent", _change(dict(SHELL_CHANGE, also=1), "shell")),
    "reply with a key nobody knows": lambda m: m["reply"].update(style="loud"),
    # Missing parts inside each object.
    "model with no program": _set("model", {"model": "haiku"}),
    "skill with no name": _set("skills", [{"from": "own"}]),
    "edit change with no tool": _meeting_every_rule(lambda m: m["changes"][0].pop("tool")),
    "edit change with no sentence": lambda m: m["changes"][0].pop("what"),
    "change with only a sentence": _meeting_every_rule(_set("changes", [{"what": "Runs the build."}])),
    "shell change with no sentence": ("web-agent", _change({"tool": "shell"}, "shell")),
    "reply with no shape": lambda m: m["reply"].pop("shape"),
    "reply with no cap": lambda m: m["reply"].pop("maxChars"),
    # Values no rule allows.
    "model name that is a flag": lambda m: m["model"].update(model="--dangerously-skip-permissions"),
    "model name with a space": lambda m: m["model"].update(model="haiku --yolo"),
    "effort nobody knows": lambda m: m["model"].update(effort="ultra"),
    "skill name with a slash": _set("skills", [{"name": "../x", "from": "own"}]),
    "edit change by a tool nobody knows": lambda m: m["changes"][0].update(tool="teleport"),
    "name of spaces only": _set("name", "   "),
    "job of spaces only": _set("job", " " * 12),
    "change sentence of spaces only": lambda m: m["changes"][0].update(what=" " * 8),
    **{f"name with {what}": (lambda c: _set("name", f"File{c} agent"))(c)
       for what, c in INVISIBLE.items()},
    **{f"job with {what}": (lambda c: _set("job", f"Finds where a{c} file is."))(c)
       for what, c in INVISIBLE.items()},
    **{f"change sentence with {what}": (lambda c: lambda m: m["changes"][0].update(
        what=f"Keeps the{c} index current."))(c) for what, c in INVISIBLE.items()},
}

# Each of these is a passing example changed in a way the schema allows (the
# web agent unless another is named); every one must pass. Between them they
# use every value each list offers and every shape a change can take, so a
# rule that grew stricter than drafted is caught too.
GOOD = {
    **{f"program {p}": (lambda p: lambda m: m["model"].update(program=p))(p)
       for p in ("claude", "codex", "gemini", "agy", "copilot")},
    **{f"effort {e}": (lambda e: lambda m: m["model"].update(effort=e))(e)
       for e in ("low", "medium", "high", "xhigh", "max")},
    "no model name or effort": _set("model", {"program": "claude"}),
    **{f"level {lv}": _set("level", lv) for lv in ("ask", "edits", "trusted")},
    **{f"tool {t}": _tools(t) for t in ("read", "edit", "shell", "desktop", "browser")},
    "a found tool server": _tools("mcp:blender"),
    "a found command, with shell": _tools("shell", "cli:gh"),
    **{f"a skill from {f}": _set("skills", [{"name": "x", "from": f}])
       for f in ("own", "installed", "builtin")},
    "a named skill from a plugin": _set("skills", [{"name": "plug:x", "from": "installed"}]),
    "the same skill from two places": _set("skills", [{"name": "x", "from": "own"},
                                                      {"name": "x", "from": "builtin"}]),
    "a shell change": _change(SHELL_CHANGE, "shell"),
    "a desktop change": _change({"tool": "desktop", "what": "Moves windows."}, "desktop"),
    "a browser change": _change({"tool": "browser", "what": "Fills forms."}, "browser"),
    "a tool server change": _change({"tool": "mcp:blender", "what": "Edits scenes."}, "mcp:blender"),
    "a notes change": lambda m: (m.update(notes="write"),
                                 m.setdefault("changes", []).append({"tool": "notes", "what": "Writes notes."})),
    **{f"notes {n}": _set("notes", n) for n in ("none", "read", "write")},
    "no notes": lambda m: m.pop("notes"),
    "an excluded-paths file with the web": ("file-agent", _tools("web")),
    "an empty excluded-paths": ("file-agent", _set("excludedPaths", {})),
    "a $schema line": _set("$schema", "./manifest.schema.json"),
    "a path with * and ** deeper": ("file-agent", _path("~/Documents/*/notes/**/*.md")),
    "a name with a space and a dot": _set("name", "Mr. Web"),
    "a folder past ASCII deeper": ("file-agent", _path("~/Documents/Écrits/index.txt")),
    "a first folder with a letter past ASCII inside": ("file-agent", _path("~/Docs-é/x")),
}


@pytest.mark.parametrize("case", sorted(BROKEN))
def test_a_broken_manifest_is_refused(case):
    base, breaks = _case(BROKEN, case)
    m = _example(base)
    assert _errors(m) == []
    assert _errors(_apply(m, breaks)), f"{case} was accepted"


def _case(table, case):
    entry = table[case]
    return entry if isinstance(entry, tuple) else (
        "file-agent" if table is BROKEN else "web-agent", entry)


@pytest.mark.parametrize("case", sorted(GOOD))
def test_a_manifest_the_schema_allows_passes(case):
    base, changes = _case(GOOD, case)
    m = _apply(_example(base), changes)
    assert _errors(m) == [], case


def _nodes(schema, path=()):
    """Every keyword and list entry in the schema, by path, except notes."""
    items = schema.items() if isinstance(schema, dict) else enumerate(schema)
    for key, value in items:
        if key in ("description", "title", "$schema", "$id") and isinstance(schema, dict) \
                and not (path and path[-1] == "properties"):
            continue
        yield path + (key,)
        if isinstance(value, (dict, list)):
            yield from _nodes(value, path + (key,))


def _held(schema) -> bool:
    """Whether the cases notice `schema`: a checker refusal, a passing
    variant refused, or a broken one accepted."""
    if CHECK["_unknown_keywords"](schema):
        return True
    try:
        for table, want_errors in ((GOOD, False), (BROKEN, True)):
            for case in table:
                base, changes = _case(table, case)
                m = _apply(_example(base), changes)
                if bool(CHECK["errors"](m, schema, schema)) != want_errors:
                    return True
    except Exception:
        return True
    return False


def test_every_word_of_the_schema_is_held_by_a_case():
    """Delete each keyword and each list entry of the schema in turn: every
    deletion must turn some case. A deletion nothing notices is a rule no
    case holds (a loosening no BROKEN case catches, a narrowing no GOOD
    case catches) or a word that says nothing; either is a fault here."""
    loose = []
    for path in _nodes(SCHEMA):
        mutant = copy.deepcopy(SCHEMA)
        parent = mutant
        for key in path[:-1]:
            parent = parent[key]
        del parent[path[-1]]
        if not _held(mutant):
            loose.append("/".join(map(str, path)))
    assert loose == []


def test_the_checker_command_passes_on_the_examples(capsys):
    assert CHECK["main"]([]) == 0
    n = len(list(DOCS.glob("examples/*/manifest.json")))
    assert n >= 3 and capsys.readouterr().out.strip().endswith(f"{n} of {n} valid")


def test_the_checker_command_reads_both_formats(capsys, tmp_path):
    both = [*EXAMPLES, *sorted(V2.glob("good/*/manifest.json"))]
    assert CHECK["main"]([str(p) for p in both]) == 0
    assert "8 of 8 valid" in capsys.readouterr().out
    shutil.copytree(V2 / "good" / "web-agent", tmp_path / "web-agent")
    page = tmp_path / "web-agent" / "settings.json"
    page.write_text(page.read_text().replace('"text-list"', '"menu"', 1))
    assert CHECK["main"]([str(page.parent / "manifest.json")]) == 1
    assert "settings.json: sections[0].parts[0]" in capsys.readouterr().out


def test_the_recipe_names_the_check_command_and_its_example_validates():
    text = (DOCS / "recipe.md").read_text()
    assert "agentvoice app check" in text
    full = [b for b in re.findall(r"```json\n(.*?)```", text, re.S) if '"manifest": 1' in b]
    assert len(full) == 1
    assert _errors(json.loads(full[0])) == []


def test_every_fragment_in_the_recipe_fits_the_schema():
    text = (DOCS / "recipe.md").read_text()
    fragments = [b for b in re.findall(r"```json\n(.*?)```", text, re.S) if '"manifest": 1' not in b]
    assert len(fragments) >= 5
    for b in fragments:
        for key, value in json.loads("{" + b + "}").items():
            assert key in SCHEMA["properties"], key
            assert CHECK["errors"](value, SCHEMA["properties"][key], SCHEMA, key) == [], b
