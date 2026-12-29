"""Watcher as it is offered (docs/app-agents/examples/watcher). A fresh Claude made it
with only the skill and the person's words (2026-12-28), so its words and the order of
its boxes are its maker's. What is held here is what the person decided."""
from __future__ import annotations

import json
import re
import shutil

import pytest

import app2help as h
import appsettings
import apptools
import permission_hook as hook
import runtime
from appwatchhelp import add, cleanup, items, look, setup, window
from test_app_rules_held import run_as

FOLDER = h.ROOT / "docs" / "app-agents" / "examples" / "watcher"
MANIFEST = json.loads((FOLDER / "manifest.json").read_text())
PAGE = json.loads((FOLDER / "settings.json").read_text())
SAYS = " ".join((FOLDER / "instructions.md").read_text().split())
DESIGN = json.loads((h.GOOD / "watcher" / "settings.json").read_text())


def parts(page, per_watch):
    return {p["key"]: p for s in page["sections"] if ("for" in s) is per_watch for p in s["parts"]}


@pytest.fixture
def world(tmp_path, monkeypatch):
    w = setup(tmp_path, monkeypatch)
    shutil.rmtree(w.root / "watcher")
    shutil.copytree(FOLDER, w.root / "watcher")
    assert h.ask(w, "watcher", "start")["ok"]
    h.approve(w, "watcher")
    yield w
    cleanup(w)


def test_the_check_finds_nothing_to_say(world):
    got = runtime._check_manifest(str(world.root / "watcher"), runtime.Config())
    said = [w for w in got["warnings"] if "installed already" not in w]
    assert got["ok"] and not said, got


def test_every_setting_belongs_to_one_watch_and_none_is_for_all():
    assert {p["part"] for p in parts(PAGE, False).values()} == {"job-list", "info"}
    made, wanted = parts(PAGE, True), parts(DESIGN, True)
    assert set(made) == set(wanted) == set(appsettings.WATCH_KEYS)
    for key, p in made.items():
        same = ("part", "needs", "does", "default")
        assert {k: p.get(k) for k in same} == {k: wanted[key].get(k) for k in same}, key


def test_what_the_person_decided_is_how_a_watch_starts(world):
    item = add(world, "file", "~/a")
    v = items()[item]["values"]
    assert v["phoneText"] == "that" and v["quietOn"] is False and v["stuckAfter"] == 10
    assert all(v[k] for k in ("finished", "answer", "error", "stuck", "desktop", "phone"))


def test_it_only_looks_and_pictures_are_a_permission_of_their_own():
    assert MANIFEST["tools"] == ["watch"] and MANIFEST["level"] == "ask"
    assert not MANIFEST.get("changes") and not MANIFEST.get("asks") and not MANIFEST.get("skills")
    assert MANIFEST["watches"] == {"kinds": ["session", "program", "file", "window"], "pictures": True}
    assert MANIFEST["excludedPaths"] == {} and MANIFEST["notes"] == "none"


def test_it_is_said_that_a_title_can_name_a_private_file():
    said = parts(PAGE, False)["titles"]
    assert "private file" in said["label"] and "only if you choose" in said["help"]
    said = parts(PAGE, False)["chats"]
    assert "private folder might rarely still be named" in said["label"] \
        and "doesn't show a chat's messages, but" in said["help"] and "can repeat words from one" in said["help"]


def test_its_instructions_name_only_what_it_has(world, monkeypatch):
    h.hold_everything(monkeypatch)
    spec = runtime.Config().agent_by_id("watcher")
    named = set(re.findall(r"`([a-z]+_[a-z]+)`", SAYS))
    given = set(apptools.due(spec, "=person"))
    assert given == {"watch_add", "watch_list", "watch_stop", "settings_propose"} == named - set(hook._WATCH_WORDS)
    assert set(hook._WATCH_WORDS) <= named
    labels = {p["label"] for p in parts(PAGE, True).values()} | {"Send a test"}
    quoted = set(re.findall(r'"([A-Z][^"]+)"', SAYS))
    assert quoted <= labels, quoted - labels


@pytest.mark.parametrize("caller", ["=person", "theo"])
def test_the_calls_it_is_told_to_make_reach_the_engine(world, monkeypatch, caller):
    """Private list and all: the hook lets each by, with no card."""
    h.hold_everything(monkeypatch)
    monkeypatch.setattr(runtime, "kernel_refusal", lambda: "")
    here = hook.RUNTIME_DIR / "app-agents" / "watcher"
    here.mkdir(parents=True, exist_ok=True)
    monkeypatch.chdir(here)
    run_as(world, monkeypatch, "watcher", caller)
    for tool, call in (("watch_add", {"kind": "session", "which": ""}), ("watch_add", {"kind": "program", "which": "build"}),
                       ("watch_add", {"kind": "file", "which": "~/Downloads/a.zip"}),
                       ("watch_add", {"kind": "window", "which": "Render", "says_finished": ["PICTURE FINISHED"]}),
                       ("watch_list", {}), ("watch_stop", {"id": "w0a1b2c3d"}),
                       ("settings_propose", {"values": {"finished": False, "phoneText": "what"}, "item": "w0a1b2c3d"})):
        got = hook.decide(hook.APP_PREFIX + tool, call, "s", str(here))
        # Only the person may have its settings changed.
        assert got[0] == ("deny" if caller == "theo" and tool == "settings_propose" else "allow"), (tool, call, got)
    assert hook.decide(hook.APP_PREFIX + "watch_add", {"kind": "file", "which": "~/.ssh/id_rsa"}, "s", str(here))[0] == "deny"
    for tool in ("Read", "Write", "Bash", "WebFetch", "Glob"):
        assert hook.decide(tool, {"file_path": "/tmp/x", "command": "ls", "url": "https://a.org", "pattern": "*"},
                           "s", str(here))[0] == "deny", tool


def test_a_phone_message_says_no_more_than_the_person_chose(world):
    w = world
    w.run.clients = [window("Diary of May")]
    item = add(w, "window", "Diary of May", says_finished=["done"])
    w.run.clients = [window("Diary of May done")]
    look(w)
    assert item not in items() and w.run.sent("notify-phone") == ["Something needs you"]
    assert "Diary" not in " ".join(w.run.sent("notify-send"))
