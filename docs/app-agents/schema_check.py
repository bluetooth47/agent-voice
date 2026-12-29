#!/usr/bin/env python3
"""Check application agent manifests against the schema of their format:
manifest.schema.json for format 1, manifest-2.schema.json for format 2, whose
settings file beside it is held to settings.schema.json.

A stand-in until E1b builds `agentvoice app check PATH`: standard library
only, so it runs on the bare runner. It checks what the schema can say
(shapes, patterns, the reserved ids, the rules between fields that JSON
Schema can express) and refuses a key given twice; none of the rules that
need the machine or the other manifests (folder name, taken ids and wake
phrases, paths leaving the folder, which paths are too wide: recipe.md,
"What the check adds beyond the format"). It implements exactly the JSON
Schema keywords the schema uses and refuses a schema that uses any other,
so a keyword added later cannot be ignored here in silence, and refuses a
schema file with a key given twice. Every pattern must be anchored (^ at the
start, $ at the end) and is matched whole (re.fullmatch): for an anchored
pattern that is what JSON Schema's search means, and fullmatch also refuses
the trailing newline Python's $ lets through. Numbers compare by JSON type
as well as value, everywhere (const, enum, type, uniqueItems): an integer
must be written as one, so 1.0 and 1e3 are numbers, not the integer 1 or
1000. (JSON Schema itself counts 1.0 as an integer; this format does not.)

    python3 -B docs/app-agents/schema_check.py [MANIFEST ...]

With no arguments it checks every examples/*/manifest.json beside it.
Exit 0 when every manifest is valid, 1 otherwise.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCHEMA = HERE / "manifest.schema.json"
SCHEMA_2 = HERE / "manifest-2.schema.json"
SETTINGS = HERE / "settings.schema.json"

#: The keywords this checker understands. Anything else in the schema is an
#: error, never a keyword skipped.
KNOWN = {"$schema", "$id", "title", "description", "type", "properties", "required",
         "additionalProperties", "const", "enum", "pattern", "minLength", "maxLength",
         "minimum", "maximum", "items", "minItems", "maxItems", "uniqueItems", "anyOf",
         "allOf", "if", "then", "contains", "dependentSchemas", "$ref", "$defs"}

_TYPES = {"object": dict, "array": list, "string": str}


def _unknown_keywords(schema, where="#", root=None) -> list[str]:
    """Everything in the schema this checker cannot validate: an unknown
    keyword, a type it has no test for, a pattern that does not compile, a
    $ref to nothing. Each is an error, so nothing is skipped in silence."""
    root = schema if root is None else root
    out = []
    if isinstance(schema, dict):
        for k, v in schema.items():
            if k not in KNOWN:
                out.append(f"{where}: unknown keyword {k}")
            elif k == "type" and v not in ("object", "array", "string", "integer"):
                out.append(f"{where}: type {v!r} this checker cannot validate")
            elif k == "pattern":
                try:
                    re.compile(v)
                except (re.error, TypeError):
                    out.append(f"{where}: pattern does not compile")
                else:
                    if not (v.startswith("^") and v.endswith("$") and not v.endswith("\\$")):
                        out.append(f"{where}: pattern is not anchored with ^ and $")
            elif k == "$ref" and not (isinstance(v, str) and v.startswith("#/$defs/")
                                      and v[len("#/$defs/"):] in root.get("$defs", {})):
                out.append(f"{where}: $ref to nothing ({v!r})")
            if k in ("properties", "$defs", "dependentSchemas"):
                for name, sub in v.items():
                    out += _unknown_keywords(sub, f"{where}/{k}/{name}", root)
            elif k in ("items", "if", "then", "contains") or (
                    k == "additionalProperties" and isinstance(v, dict)):
                out += _unknown_keywords(v, f"{where}/{k}", root)
            elif k in ("anyOf", "allOf"):
                for i, sub in enumerate(v):
                    out += _unknown_keywords(sub, f"{where}/{k}/{i}", root)
    return out


def _same(a, b) -> bool:
    """Equal as JSON values are: true is not 1, and 1.0 is not 1."""
    if type(a) is not type(b):
        return False
    if isinstance(a, list):
        return len(a) == len(b) and all(_same(x, y) for x, y in zip(a, b))
    if isinstance(a, dict):
        return a.keys() == b.keys() and all(_same(a[k], b[k]) for k in a)
    return a == b


def _is_type(value, name: str) -> bool:
    if name == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    return isinstance(value, _TYPES[name])


#: A type as it is said in a sentence.
TYPE_WORDS = {"integer": "a whole number", "string": "text in quotes", "array": "a list in [ ]",
              "object": "an object in { }", "boolean": "true or false"}


def errors(value, schema: dict, root: dict, where: str = "") -> list[str]:
    """Every way `value` fails `schema`, each with its JSON path."""
    at = where or "(top)"
    out: list[str] = []
    if "$ref" in schema:
        # Applied beside the other keywords here, never instead of them
        # (JSON Schema 2020-12): a maxLength next to a $ref still counts.
        ref = schema["$ref"]
        if not ref.startswith("#/$defs/"):
            return [f"{at}: unsupported $ref {ref}"]
        out += errors(value, root["$defs"][ref[len("#/$defs/"):]], root, where)
    if "anyOf" in schema:
        if all(errors(value, sub, root, where) for sub in schema["anyOf"]):
            return [f"{at}: matches none of the allowed shapes"]
    for sub in schema.get("allOf", []):
        out += errors(value, sub, root, where)
    if "if" in schema and not errors(value, schema["if"], root, where):
        for e in errors(value, schema.get("then", {}), root, where):
            out.append(f"{e} ({schema.get('description', 'a rule between fields')})")
    if "const" in schema and not _same(value, schema["const"]):
        return [f"{at}: must be {json.dumps(schema['const'])}"]
    if "enum" in schema and not any(_same(value, e) for e in schema["enum"]):
        return [f"{at}: must be one of {', '.join(map(str, schema['enum']))}"]
    if "type" in schema and not _is_type(value, schema["type"]):
        return [f"{at}: must be {TYPE_WORDS.get(schema['type'], schema['type'])}"]
    if isinstance(value, str):
        if len(value) < schema.get("minLength", 0):
            out.append(f"{at}: shorter than {schema['minLength']} characters")
        if "maxLength" in schema and len(value) > schema["maxLength"]:
            out.append(f"{at}: longer than {schema['maxLength']} characters")
        # fullmatch, never search: Python's $ also matches before a final
        # newline, so search() let "id\n" through.
        if "pattern" in schema and not re.fullmatch(schema["pattern"], value):
            out.append(f"{at}: does not have the allowed form")
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if "minimum" in schema and value < schema["minimum"]:
            out.append(f"{at}: less than {schema['minimum']}")
        if "maximum" in schema and value > schema["maximum"]:
            out.append(f"{at}: more than {schema['maximum']}")
    if isinstance(value, list):
        if len(value) < schema.get("minItems", 0):
            out.append(f"{at}: fewer than {schema['minItems']} items")
        if "maxItems" in schema and len(value) > schema["maxItems"]:
            out.append(f"{at}: more than {schema['maxItems']} items")
        if schema.get("uniqueItems"):
            seen = [json.dumps(v, sort_keys=True) for v in value]
            if len(set(seen)) != len(seen):
                out.append(f"{at}: lists something twice")
        if "items" in schema:
            for i, item in enumerate(value):
                out += errors(item, schema["items"], root, f"{where}[{i}]")
        if "contains" in schema and all(errors(v, schema["contains"], root, where)
                                        for v in value):
            out.append(f"{at}: holds nothing of the required kind")
    if isinstance(value, dict):
        for key in schema.get("required", []):
            if key not in value:
                out.append(f"{at}: missing {key}")
        props = schema.get("properties", {})
        extra = schema.get("additionalProperties", True)
        for key, item in value.items():
            path = f"{where}.{key}" if where else key
            if key in props:
                out += errors(item, props[key], root, path)
            elif extra is False:
                out.append(f"{at}: has a key no manifest has ({key[:40]})")
            elif isinstance(extra, dict):
                out += errors(item, extra, root, path)
        for key, sub in schema.get("dependentSchemas", {}).items():
            if key in value:
                out += errors(value, sub, root, where)
    return out


def load_schema(path: Path = SCHEMA) -> dict:
    """The schema, refused whole if a key is given twice anywhere in it
    (json.loads keeps the last in silence, so a second "properties" could
    hide the first one's rules) or if it holds what this cannot validate."""
    try:
        schema = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=_no_repeats)
    except ValueError as e:
        raise SystemExit(f"the schema cannot be read: {e}")
    bad = _unknown_keywords(schema)
    if bad:
        raise SystemExit("the schema holds what this checker cannot validate:\n" + "\n".join(bad))
    return schema


def _no_repeats(pairs):
    """An object whose keys are all different. json.loads keeps the last of
    a repeated key in silence, so "level" given twice would be read as
    whichever came last; refused instead."""
    keys = [k for k, _ in pairs]
    if len(set(keys)) != len(keys):
        raise ValueError(f"a key is given twice ({sorted(k for k in keys if keys.count(k) > 1)[0][:40]})")
    return dict(pairs)


def check(path: Path, schema: dict) -> list[str]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=_no_repeats)
    except (OSError, ValueError) as e:
        return [f"cannot be read as JSON ({str(e)[:80] or type(e).__name__})"]
    return errors(value, schema, schema)


def check_folder(path: Path, schemas: dict) -> list[str]:
    """The manifest at `path` by the format it says it is, and its settings
    file when it names one. What cannot be read is format 1's to refuse."""
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        value = None
    if not isinstance(value, dict) or type(value.get("manifest")) is not int \
            or value["manifest"] != 2:
        return check(path, schemas["1"])
    out = check(path, schemas["2"])
    if isinstance(value.get("settings"), str) and not out:
        out = [f"{value['settings']}: {e}"
               for e in check(path.parent / value["settings"], schemas["settings"])]
    return out


def main(argv: list[str]) -> int:
    schemas = {"1": load_schema(), "2": load_schema(SCHEMA_2), "settings": load_schema(SETTINGS)}
    paths = [Path(a) for a in argv] or sorted(HERE.glob("examples/*/manifest.json"))
    if not paths:
        print("no manifests to check")
        return 1
    failed = 0
    for p in paths:
        errs = check_folder(p, schemas)
        full = p.resolve()
        shown = full.relative_to(HERE) if full.is_relative_to(HERE) else p
        if errs:
            failed += 1
            print(f"FAIL {shown}")
            for e in errs:
                print(f"  {e}")
        else:
            print(f"ok   {shown}")
    print(f"{len(paths) - failed} of {len(paths)} valid")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
