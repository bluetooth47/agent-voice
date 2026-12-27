"""The frozen shapes of application agent format 2 and its settings file
(docs/app-agents/manifest-2.schema.json, settings.schema.json), and the
example folders every box of the v2 build tests against.

This holds the schemas and the fixtures to each other. What the loader must
refuse beyond a schema is marked "check" in bad.json; here those cases are
only shown to pass the schema, so the loader's own tests cannot be green
because the schema caught them.
"""
from __future__ import annotations

import copy
import json
import runpy
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs" / "app-agents"
V2 = ROOT / "tests" / "fixtures" / "app-agents" / "v2"
CHECK = runpy.run_path(str(DOCS / "schema_check.py"))
SCHEMAS = {"manifest.json": CHECK["load_schema"](DOCS / "manifest-2.schema.json"),
           "settings.json": CHECK["load_schema"](DOCS / "settings.schema.json")}
FORMAT_1 = CHECK["load_schema"]()
AGENTS = sorted(p.name for p in (V2 / "good").iterdir())
BAD = json.loads((V2 / "bad.json").read_text())["cases"]
WARN = json.loads((V2 / "warn.json").read_text())["cases"]


def _read(agent: str, file: str) -> dict:
    return json.loads((V2 / "good" / agent / file).read_text())


def _errors(value, schema) -> list[str]:
    return CHECK["errors"](value, schema, schema)


def _changed(case: dict) -> dict:
    value = copy.deepcopy(_read(case["agent"], case["file"]))
    at = value
    for step in case["at"][:-1]:
        at = at[step]
    if case["value"] is None:
        del at[case["at"][-1]]
    else:
        at[case["at"][-1]] = case["value"]
    return value


def test_the_five_agents_are_there():
    assert AGENTS == ["file-agent", "notes-helper", "visualizer", "watcher", "web-agent"]


@pytest.mark.parametrize("agent", AGENTS)
@pytest.mark.parametrize("file", sorted(SCHEMAS))
def test_a_good_folder_fits(agent, file):
    assert _errors(_read(agent, file), SCHEMAS[file]) == []


@pytest.mark.parametrize("name", sorted(BAD))
def test_a_bad_case_is_refused_where_it_says(name):
    case = BAD[name]
    schema = FORMAT_1 if case["where"] == "schema-1" else SCHEMAS[case["file"]]
    errors = _errors(_changed(case), schema)
    if case["where"] == "check":
        assert errors == [], "the schema catches it, so say schema"
    else:
        assert errors != []


@pytest.mark.parametrize("name", sorted(WARN))
def test_a_warning_fits(name):
    assert _errors(_changed(WARN[name]), SCHEMAS[WARN[name]["file"]]) == []


@pytest.mark.parametrize("path", sorted(DOCS.glob("examples/*/manifest.json")),
                         ids=lambda p: p.parent.name)
def test_a_format_1_manifest_is_not_format_2(path):
    value = json.loads(path.read_text())
    if value["manifest"] == 1:
        assert _errors(value, FORMAT_1) == [] and _errors(value, SCHEMAS["manifest.json"]) != []
