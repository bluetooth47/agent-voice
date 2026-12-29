"""The skill that makes an application agent (docs/app-agents/make-app-agent), what
the check says so that the skill need not, and the drawing of a draft."""
from __future__ import annotations

import importlib.util
import json
import os
import re
import shutil
import sys

import pytest

import agentfs
import agentvoice_skill
import app2help as h
import appagents
import appsettings
import apptools
import runtime
from adapters import antigravity, claude_code

DOCS = h.ROOT / "docs" / "app-agents"
SKILL = DOCS / "make-app-agent"
TEXTS = {p.name: p.read_text() for p in sorted(SKILL.glob("*.md"))}
ALL = "\n".join(TEXTS.values())


@pytest.fixture
def world(tmp_path, monkeypatch):
    return h.make(tmp_path, monkeypatch)


def check(folder):
    return runtime._check_manifest(str(folder), runtime.Config())


def comes_to(got, key):
    return next(s["says"] for s in got["settings"] if s["key"] == key)


# --- the skill -------------------------------------------------------------------

def test_an_agent_can_be_given_it():
    desc, why = agentfs.parse_skill("make-app-agent", TEXTS["SKILL.md"])
    assert not why and "application agent" in desc
    assert not agentfs.walk_skill(SKILL)[1]


def test_it_is_short_and_every_file_is_reached_from_the_main_one():
    assert len(TEXTS["SKILL.md"]) < 7000 and len(ALL) < 24000
    assert {f"{n}.md" for n in re.findall(r"\]\((\w+)\.md\)", TEXTS["SKILL.md"])} == set(TEXTS) - {"SKILL.md"}
    for link in re.findall(r"\]\(([^)#]+)\)", ALL):
        assert (SKILL / link).is_file(), link


def test_the_real_files_it_points_at_are_there():
    assert f"plugins/{agentvoice_skill.PLUGIN_ID}/docs/app-agents`" in TEXTS["SKILL.md"]
    named = set(re.findall(r"DOCS/([\w./-]+[\w])", ALL))
    assert {"settings.schema.json", "manifest-2.schema.json", "examples/file-agent"} <= named
    for name in named:
        assert (DOCS / name).exists(), name
    assert f"plugins/{agentvoice_skill.PLUGIN_ID}/bench/try/try.py --agent" in ALL
    assert "--agent" in (h.ROOT / "bench/try/try.py").read_text()


def test_every_part_rule_and_action_it_names_is_one_there_is_and_none_is_missing():
    said = TEXTS["settings.md"]
    in_code = set(re.findall(r"`([a-z]+(?:[.-][a-z]+)*)`", said))
    assert set(appsettings.KNOWN_PARTS) <= in_code
    assert set(appagents.SETTING_RULES) <= in_code
    does = {d for s in appagents._schema_2("SETTINGS")["properties"]["sections"]["items"]["properties"]
            ["parts"]["items"]["anyOf"] for d in s["properties"].get("does", {}).get("enum", [])}
    does |= {"watch.list"}
    assert does <= in_code
    dotted = {x for x in in_code if "." in x and not x.endswith((".md", ".json"))}
    assert dotted == does | set(appagents.SETTING_RULES)


def test_the_tools_it_names_are_the_ones_agents_get():
    named = set(re.findall(r"`([a-z]+_[a-z]+)`", ALL))
    assert named == set(apptools.NAMES) - {"settings_propose"}


def test_what_it_says_each_program_holds_is_so():
    row = {name: line for line in TEXTS["limits.md"].splitlines() if line.startswith("| ")
           for name in [line.split("|")[1].strip()]}
    agy, claude = antigravity.Antigravity.RULE_SUPPORT, claude_code.ClaudeCode.RULE_SUPPORT
    assert set(claude.values()) == {"enforced"}
    held = {r for r, said in agy.items() if said == "enforced"}
    assert held == {r for r in agy if r.startswith("paths.")}
    places = next(v for k, v in row.items() if "paths.*" in k)
    others = next(v for k, v in row.items() if "files.*" in k)
    assert places.count("held") == 2 and "can't be held" in others


def test_it_gives_no_agent_a_way_to_approve():
    for bad in agentvoice_skill.EXTRA_FORBIDDEN + ("app change", "app confirm", "appAgentApprovals"):
        assert bad not in ALL, bad
    assert "Only the\nperson approves an agent" in TEXTS["SKILL.md"]


def test_nothing_points_at_the_recipe_it_replaced():
    assert not (DOCS / "recipe.md").exists()
    for name in ("README.md", "SECURITY.md", "CLAUDE.md", "install.sh", "docs/CODEBASE.md",
                 "pages/ApplicationAgentsPage.qml", "docs/app-agents/running.md"):
        assert "recipe" not in (h.ROOT / name).read_text().lower(), name


# --- what the check says instead ----------------------------------------------------

def test_a_setting_only_told_comes_with_the_rule_that_would_hold_it(world):
    def undo(s):
        parts = [p for x in s["sections"] for p in x["parts"]]
        for p in parts:
            if p["key"] in ("neverTouch", "limit"):
                p.pop("rule")
            if p["key"] == "folderMap":
                p.pop("does")
    got = check(h.put(world, "file-agent", page=undo))
    assert got["ok"]
    assert '"rule": "paths.never"' in comes_to(got, "neverTouch")
    assert "paths.only" not in comes_to(got, "neverTouch")       # another setting has it
    assert '"rule": "files.limit"' in comes_to(got, "limit")
    assert '"does": "changes.allow"' in comes_to(got, "folderMap")
    assert "add" not in comes_to(check(h.put(world, "file-agent", page=lambda s: s["sections"][1]["parts"][2].update(
        rule="files.limit"))), "answers")


def test_no_rule_is_offered_that_would_be_refused(world):
    """What the line suggests has to pass the same check."""
    def plain(s):
        for x in s["sections"]:
            for p in x["parts"]:
                p.pop("rule", None)
    got = check(h.put(world, "file-agent", page=plain, tools=["edit", "shell"], excludedPaths=None))
    for s in got["settings"]:
        assert '"rule"' not in s["says"], s


def test_a_misspelt_part_is_met_with_the_one_that_was_meant(world):
    def slip(s):
        s["sections"][1]["parts"][1]["part"] = "slidr"
    got = check(h.put(world, "file-agent", page=slip))
    said = next(w for w in got["warnings"] if "slidr" in w)
    assert "did you mean slider?" in said and "told nothing" in said


def test_a_second_agent_with_an_index_is_warned_of(world, tmp_path):
    h.put(world, "file-agent")
    draft = tmp_path / "drafts"
    draft.mkdir()
    shutil.copytree(world.root / "file-agent", draft / "other-finder")
    for name in ("manifest.json", "settings.json"):
        d = json.loads((draft / "other-finder" / name).read_text())
        if name == "manifest.json":
            d.update(id="other-finder", name="Other finder", wakePhrase="other finder",
                     job="Finds something else than the first one does.")
        else:
            d["agent"] = "other-finder"
        (draft / "other-finder" / name).write_text(json.dumps(d))
    got = check(draft / "other-finder")
    assert got["ok"], got
    assert any("only one agent" in w and "asks" in w for w in got["warnings"])


def test_a_draft_of_an_installed_agent_is_checked_as_its_replacement(world, tmp_path):
    h.put(world, "file-agent")
    assert h.ask(world, "file-agent", "start")["ok"]
    h.approve(world, "file-agent")
    shutil.copytree(world.root / "file-agent", tmp_path / "drafts" / "file-agent")
    got = check(tmp_path / "drafts" / "file-agent")
    assert got["ok"], got
    assert any("replaces it" in w for w in got["warnings"])
    assert not any("only one agent" in w for w in got["warnings"])
    # Where it is installed, nothing of the kind is said.
    assert not any("replaces" in w for w in check(world.root / "file-agent")["warnings"])


def test_a_draft_still_may_not_take_another_agents_words(world, tmp_path):
    h.put(world, "file-agent")
    shutil.copytree(world.root / "file-agent", tmp_path / "drafts" / "file-two")
    for name, key in (("manifest.json", "id"), ("settings.json", "agent")):
        f = tmp_path / "drafts" / "file-two" / name
        f.write_text(json.dumps({**json.loads(f.read_text()), key: "file-two"}))
    said = " ".join(check(tmp_path / "drafts" / "file-two")["problems"])
    assert "wake phrase" in said and "same job" in said


def test_places_the_agent_would_look_in_vain_are_said(world):
    def places(s):
        s["sections"][0]["parts"][1]["default"] = ["~/no-such-folder", "/usr", "~/.config"]
    got = check(h.put(world, "file-agent", page=places))
    said = [w for w in got["warnings"] if w.startswith("lookIn")]
    assert any("nothing at ~/no-such-folder" in w for w in said)
    assert any("never looks in /usr" in w for w in said)
    assert any("never looks in ~/.config" in w for w in said)


def test_read_without_index_and_tools_it_is_not_given_are_said(world):
    folder = h.put(world, "file-agent", tools=["read", "edit"], page=lambda s: s["sections"][2]["parts"].pop(0))
    (folder / "instructions.md").write_text("Look with Glob, then open what fits.\n")
    said = " ".join(check(folder)["warnings"])
    assert "read without index" in said and "name Glob" in said


def test_a_wrong_watch_setting_is_met_with_the_ones_there_are(world):
    folder = h.put(world, "watcher")
    f = folder / "settings.json"
    page = json.loads(f.read_text())
    box = next(s for s in page["sections"] if "for" in s)
    box["parts"].append({"part": "switch", "key": "loudly", "label": "Loudly", "default": True})
    f.write_text(json.dumps(page))
    said = " ".join(check(folder)["problems"])
    assert "loudly" in said and all(k in said for k in appsettings.WATCH_KEYS)


# --- drawing a draft -------------------------------------------------------------------

@pytest.fixture
def draft(world, monkeypatch):
    spec = importlib.util.spec_from_file_location("draft", h.ROOT / "bench/preview/draft.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def drawn(draft, folder, scratch):
    folder, manifest = draft.the_draft(str(folder))
    draft.copy_named(folder, manifest, scratch / "config/agentvoice/app-agents" / manifest["id"])
    return draft.with_samples(draft.row_of(manifest, scratch), 1798380000.0)


@pytest.mark.parametrize("agent", ["file-agent", "watcher", "visualizer", "web-agent", "notes-helper"])
def test_a_drawing_is_the_real_row_with_samples_that_say_so(draft, world, tmp_path, agent):
    before = sorted((str(p), p.stat().st_mtime_ns) for p in tmp_path.rglob("*") if p.is_file())
    folder = h.GOOD / agent
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    doc = drawn(draft, folder, scratch)
    a, = doc["agents"]
    assert a["state"] == "unapproved" and a["settings"]["page"]["agent"] == agent
    ok = draft.as_state(doc, "approved")["agents"][0]
    assert ok["state"] == "approved" and doc["agents"][0]["state"] == "unapproved"
    for part in (p for s in a["settings"]["page"]["sections"] if "for" not in s for p in s["parts"]):
        if "default" in part:
            assert ok["choices"]["values"][part["key"]] == part["default"]
    for text in [s["text"] for s in ok["status"].values()] + [x["title"] for x in ok["last"]] \
            + [i["label"] for v in (ok["items"] or {}).values() for i in v["list"]]:
        assert text.startswith("Sample"), text
    # A rule shows as held only when the program it suggests can hold it.
    can = {r["rule"]: appagents.rule_answer(ok["granted"]["program"], r["rule"]) == "enforced"
           for r in ok["settings"]["rules"]}
    assert {r["rule"]: r["held"] == "enforced" for r in ok["settings"]["rules"]} == can
    # And nothing outside the scratch folder was touched, its own settings included.
    after = sorted((str(p), p.stat().st_mtime_ns) for p in tmp_path.rglob("*")
                   if p.is_file() and scratch not in p.parents)
    assert after == before
    assert not list(scratch.rglob("choices.json")) and not list(scratch.rglob("shell.json"))


def test_the_switched_picture_turns_every_switch(draft, world, tmp_path):
    doc = drawn(draft, h.GOOD / "file-agent", tmp_path)
    assert draft.as_state(doc, "approved")["agents"][0]["choices"]["values"]["folderMap"] is True
    assert draft.as_state(doc, "switched")["agents"][0]["choices"]["values"]["folderMap"] is False


def test_only_what_the_manifest_names_is_copied_and_no_link_followed(draft, world, tmp_path):
    folder = tmp_path / "d" / "file-agent"
    shutil.copytree(DOCS / "examples/file-agent", folder)
    (folder / "secret.txt").write_text("not named")
    draft.copy_named(folder, json.loads((folder / "manifest.json").read_text()), tmp_path / "out")
    assert sorted(p.name for p in (tmp_path / "out").iterdir()) == [
        "instructions.md", "manifest.json", "private-paths", "settings.json"]
    os.remove(folder / "private-paths")
    os.symlink("/etc/passwd", folder / "private-paths")
    with pytest.raises(draft.Stop):
        draft.the_draft(str(folder))


def test_a_draft_the_check_refuses_is_not_drawn(draft, world, capsys):
    folder = h.put(world, "file-agent", page=lambda s: s["sections"][1]["parts"][2].update(max=0))
    assert draft.main([str(folder)]) == 1
    said = capsys.readouterr().err
    assert "the check has to pass first" in said and "limit" in said


def test_the_window_needs_a_desktop(draft, monkeypatch, tmp_path):
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    with pytest.raises(draft.Stop, match="no desktop"):
        draft.show(tmp_path, {"agents": [{"id": "x", "name": "X"}]})


def test_the_command_runs_the_drawing_and_says_when_it_is_not_there(world, monkeypatch, tmp_path, capsys):
    ran = []
    import subprocess
    monkeypatch.setattr(subprocess, "run", lambda cmd, **k: ran.append(cmd) or subprocess.CompletedProcess(cmd, 0))
    assert runtime.cli_app(["draw", "/x/y", "--show"], sys.stdin, sys.stdout, sys.stderr) == 0
    assert ran[0][-2:] == ["/x/y", "--show"] and ran[0][-3].endswith("bench/preview/draft.py")
    monkeypatch.setattr(agentvoice_skill, "source_root", lambda: tmp_path)
    assert runtime.cli_app(["draw", "/x/y"], sys.stdin, sys.stdout, sys.stderr) == 1
    assert "not in this install" in capsys.readouterr().err
