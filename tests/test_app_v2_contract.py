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


@pytest.mark.parametrize("path", sorted((V2.parent / "v1").glob("*/manifest.json")),
                         ids=lambda p: p.parent.name)
def test_a_format_1_manifest_is_not_format_2(path):
    value = json.loads(path.read_text())
    assert value["manifest"] == 1
    assert _errors(value, FORMAT_1) == [] and _errors(value, SCHEMAS["manifest.json"]) != []


# --- the saved files, the report and the commands agree with the folders -------

REPORT = json.loads((V2 / "report.json").read_text())
FAILURES = json.loads((V2 / "report-failures.json").read_text())["cases"]
CHANGE = json.loads((V2 / "change.json").read_text())["cases"]
ROWS = [a for r in [REPORT, *FAILURES.values()] for a in r["agents"]]
CODES = {"loosens", "stale", "missing", "unreadable", "misfit", "bad-value", "not-approved",
         "not-page", "no-item", "off", "busy", "locked", "too-big", "failed"}


def _parts(page: dict, per_item: bool):
    for section in page["sections"]:
        if ("for" in section) == per_item:
            yield from section["parts"]


def test_every_row_has_the_same_keys():
    assert all(set(a) == set(ROWS[0]) for a in ROWS)


@pytest.mark.parametrize("row", ROWS, ids=lambda a: f"{a['id']}-{a['choices']['state']}")
def test_a_row_says_what_its_settings_file_says(row):
    if row["settings"] is None:
        assert row["choices"]["state"] == "none"
        return
    page = row["settings"]["page"]
    assert page == _read(row["id"], "settings.json")
    rules = {p["key"]: p["rule"] for p in _parts(page, False) if "rule" in p}
    assert {r["key"]: r["rule"] for r in row["settings"]["rules"]} == rules
    if row["choices"]["state"] in ("ok", "misfit"):
        assert set(row["choices"]["values"]) == {p["key"] for p in _parts(page, False)
                                                 if "default" in p}
    else:
        assert row["choices"]["values"] == {}
    if row["held"]["state"] == "enforced":
        assert row["ready"]["ok"] and row["choices"]["state"] == "ok"
        assert all(r["held"] == "enforced" for r in row["settings"]["rules"])
    if any(r["held"] != "enforced" for r in row["settings"]["rules"]):
        assert not row["ready"]["ok"]


def test_the_saved_choices_are_the_reports():
    saved = json.loads((V2 / "choices.json").read_text())
    row = next(a for a in REPORT["agents"] if a["id"] == saved["agent"])
    assert saved["values"] == row["choices"]["values"] and saved["rev"] == row["choices"]["rev"]
    parts = {p["key"]: p for p in _parts(row["settings"]["page"], False) if "default" in p}
    assert saved["keys"] == {k: {"part": p["part"], "rule": p.get("rule", ""),
                                 "does": p.get("does", "")} for k, p in parts.items()}
    assert saved["page"] == row["parts"]["settings"]


def test_a_saved_watch_is_the_reports():
    saved = json.loads((V2 / "watches.json").read_text())["items"][0]
    listed = next(a for a in REPORT["agents"] if a["id"] == "watcher")["items"]["watches"]["list"]
    row = next(w for w in listed if w["id"] == saved["id"])
    assert all(saved[k] == row[k] for k in ("rev", "label", "kind", "until", "by", "values"))
    keys = {p["key"] for p in _parts(_read("watcher", "settings.json"), True) if "default" in p}
    assert set(saved["values"]) == keys


@pytest.mark.parametrize("name", sorted(CHANGE))
def test_a_command_answers_in_one_of_the_two_shapes(name):
    case = CHANGE[name]
    assert case["in"]["op"] in {"set", "start", "reset", "stop", "restore", "do"}
    assert "fingerprint" in case["in"]
    if case["out"]["ok"]:
        assert set(case["out"]) == {"ok", "rev", "undo", "said"} and case["exit"] == 0
        assert case["out"]["undo"] is None or "fingerprint" in case["out"]["undo"]
    else:
        assert case["out"]["code"] in CODES and case["exit"] == 1
        assert ("confirm" in case["out"]) == (case["out"]["code"] == "loosens")


def test_what_a_watch_cannot_tell_says_why():
    listed = [w for a in ROWS if a["items"] for w in a["items"]["watches"]["list"]]
    keys = {p["key"] for p in _parts(_read("watcher", "settings.json"), True)}
    said = [c for w in listed for c in w["cannot"]]
    assert said and all(set(c) == {"key", "why"} and c["why"] and c["key"] in keys for c in said)


def test_a_change_card_names_settings_of_that_agent():
    got = json.loads((V2 / "proposal.json").read_text())
    card, undo = got["card"], got["answered"]["undo"]
    labels = {p["key"]: p["label"] for p in _parts(_read(card["who"], "settings.json"), True)}
    assert all(c["label"] == labels[c["key"]] for c in card["changes"])
    assert card["loosens"] == any(c["loosens"] for c in card["changes"])
    assert set(undo["values"]) == {c["key"] for c in card["changes"]}
    assert set(got["unverified"]) == {"id", "kind", "who", "label"}


def test_a_focused_agent_is_granted_ask_only():
    assert all(a["granted"]["level"] == "ask" for a in ROWS if a["backend"]["focused"])
