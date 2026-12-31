"""What the page reads: `agentvoice app list --json --page` against the frozen
example (the app agents v2 contract, section 8), and after every command."""
from __future__ import annotations

import fcntl
import io
import json
import os
import re
import shutil
import signal
import sys
import time

import appreport
import appsettings
import crew_links
import hold
import holdhelp
import pytest
import runtime
from app2help import (BOX_SAID, FIX, V2, agent_now, agy_box, approve, ask, hold_everything, make, put, ready,
                      write)

REPORT = json.loads((V2 / "report.json").read_text())
FAILURES = json.loads((V2 / "report-failures.json").read_text())["cases"]
#: What version 1 answered, key for key (dev fc5aa50).
V1_TOP = {"version", "folder", "readable", "why", "ceiling", "agents", "refused"}
V1_ROW = {"id", "name", "wakePhrase", "job", "state", "why", "changed", "fingerprint",
          "approvedFingerprint", "asks", "manifest", "parts", "detected", "approved", "granted",
          "links", "backend", "did", "alsoLoads"}


REAL_VERSION = appreport.claude_version
REAL_HOLD = {k: getattr(hold, k) for k in ("counting", "judge", "unconfirmed", "waits")}


@pytest.fixture(autouse=True)
def world(tmp_path, monkeypatch):
    w = make(tmp_path, monkeypatch)
    monkeypatch.setattr(runtime, "kernel_refusal", lambda: "")
    from adapters.claude_code import ClaudeCode
    monkeypatch.setattr(appreport, "claude_version", lambda: ClaudeCode.APP_RECORDED_CLI)
    monkeypatch.setattr(appreport, "monitor_source", lambda: [
        {"id": "main", "label": "Main screen"}, {"id": "DP-5", "label": "DP-5 (3840 × 2160)"}])
    return w


def report(page=True):
    """Through the command the page runs."""
    out = io.StringIO()
    args = ["list", "--json"] + (["--page"] if page else [])
    assert runtime.cli_app(args, None, out, io.StringIO()) == 0
    return json.loads(out.getvalue())


def row(agent, page=True):
    return next(a for a in report(page)["agents"] if a["id"] == agent)


def same_shape(mine, theirs, at=""):
    """Every key of the example, each of its kind; a list by its first item."""
    if theirs is None or mine is None:
        return
    assert type(mine) is type(theirs), (at, mine, theirs)
    if isinstance(theirs, dict):
        if at.rsplit(".", 1)[-1] in ("values", "status", "sources", "items", "detected"):
            return
        assert set(theirs) <= set(mine), (at, set(theirs) - set(mine))
        for k in theirs:
            same_shape(mine[k], theirs[k], f"{at}.{k}")
    elif isinstance(theirs, list) and mine and theirs:
        same_shape(mine[0], theirs[0], f"{at}[]")


def everyone(world, monkeypatch):
    hold_everything(monkeypatch)
    ready(world, "file-agent")
    ready(world, "notes-helper")
    ready(world, "watcher")
    put(world, "visualizer")
    ask(world, "visualizer", "start")
    approve(world, "visualizer", program="agy")
    put(world, "web-agent")
    shutil.copytree(FIX / "v1" / "web-agent", world.root / "old-agent")
    m = json.loads((world.root / "old-agent" / "manifest.json").read_text())
    m.update(id="old-agent", name="Old agent", wakePhrase="old agent",
             job="Looks things up the way it did before.")
    (world.root / "old-agent" / "manifest.json").write_text(json.dumps(m))
    approve(world, "old-agent", rules=False)
    appsettings.add_item("watcher", "file", {"path": "/x/a.zip"}, "theo")


def test_the_real_report_has_every_key_of_the_example_and_of_version_1(world, monkeypatch):
    everyone(world, monkeypatch)
    got = report()
    assert got["version"] == 2 and V1_TOP <= set(got) and set(REPORT) == set(got)
    for want in REPORT["agents"]:
        mine = next(a for a in got["agents"] if a["id"] == want["id"])
        assert V1_ROW <= set(mine)
        assert set(want) == set(mine), want["id"]
        same_shape(mine, want, want["id"])


def test_a_good_agent_says_enforced_and_ready(world, monkeypatch):
    everyone(world, monkeypatch)
    r = row("file-agent")
    assert r["state"] == "approved" and r["choices"]["state"] == "ok"
    assert r["held"] == {"state": "enforced", "why": "", "shared": "enforced", "line": "",
                         "brief": "", "disclosure": ""}
    assert r["ready"] == {"ok": True, "why": ""} and r["backend"]["ok"]
    assert [x["held"] for x in r["settings"]["rules"]] == ["enforced"] * 4
    assert r["approvedRules"][0] == {"key": "neverTouch", "rule": "paths.never",
                                     "label": "Never touch"}
    old = row("old-agent")
    assert old["format"] == 1 and old["settings"] is None and old["choices"]["state"] == "none"
    assert old["held"]["state"] == "enforced" and old["ready"]["ok"]
    assert old["about"] == old["short"] == old["job"] and old["say"] == ""


def test_enforced_is_never_said_of_what_is_not_held(world, monkeypatch):
    """Mutations: leave out of _rules the approval, the program's answer, its
    version, or the choices."""
    from adapters.base import Adapter
    from adapters.claude_code import ClaudeCode
    monkeypatch.setattr(ClaudeCode, "RULE_SUPPORT", Adapter.RULE_SUPPORT)
    ready(world, "file-agent")
    r = row("file-agent")                       # nothing holds a rule
    assert r["held"]["state"] == "no" and not r["ready"]["ok"] and not r["backend"]["ok"]
    assert r["ready"]["why"] == "Claude Code cannot hold paths.never yet"
    hold_everything(monkeypatch)
    assert row("file-agent")["held"]["state"] == "enforced"
    monkeypatch.setattr(appreport, "claude_version", lambda: "9.9.9")
    r = row("file-agent")
    assert r["held"]["state"] == "no" and "9.9.9" in r["settings"]["rules"][0]["why"]
    assert r["ready"]["ok"] is False and "9.9.9" in r["ready"]["why"]
    assert r["held"]["shared"] == "told"
    shutil.copytree(FIX / "v1" / "web-agent", world.root / "web-agent")     # no rule of its own
    approve(world, "web-agent", rules=False)
    r = row("web-agent")
    assert r["held"]["state"] == "no" and "9.9.9" in r["ready"]["why"], "the launch refuses it too"
    monkeypatch.setattr(appreport, "claude_version", lambda: "")
    assert row("file-agent")["held"]["state"] == "no"


def test_each_rule_says_its_own_reason(world, monkeypatch):
    from adapters.claude_code import ClaudeCode
    hold_everything(monkeypatch)
    ready(world, "file-agent")
    monkeypatch.setattr(ClaudeCode, "RULE_SUPPORT", {
        **ClaudeCode.RULE_SUPPORT, "paths.never": "refused: no list", "files.limit":
        "refused: no counting"})
    got = {x["rule"]: x for x in row("file-agent")["settings"]["rules"]}
    assert got["paths.never"]["why"] == "no list" and got["files.limit"]["why"] == "no counting"
    assert {x["held"] for x in got.values()} == {"no"}


def test_an_unapproved_agents_rules_are_not_called_held(world, monkeypatch):
    hold_everything(monkeypatch)
    put(world, "file-agent")
    ask(world, "file-agent", "start")
    r = row("file-agent")
    assert r["choices"]["state"] == "ok" and r["held"]["state"] == "no"
    assert {x["held"] for x in r["settings"]["rules"]} == {"no"}


def test_antigravity_with_a_rule_is_not_ready_and_without_one_is_told(world, monkeypatch):
    agy_box(monkeypatch, box=False)
    put(world, "visualizer")
    ask(world, "visualizer", "start")
    approve(world, "visualizer", program="agy")
    r = row("visualizer")
    want = next(a for a in REPORT["agents"] if a["id"] == "visualizer")
    assert r["held"] == want["held"] and r["ready"] == want["ready"]
    assert r["settings"]["rules"] == want["settings"]["rules"]
    assert r["backend"]["why"] == want["backend"]["why"]
    put(world, "web-agent")
    want = next(a for a in REPORT["agents"] if a["id"] == "web-agent")
    assert want["state"] == "unapproved" and want["held"]["disclosure"], "read before approving"
    assert row("web-agent")["held"]["why"].endswith("nothing holds it to them")
    agy_box(monkeypatch)
    r = row("web-agent")
    for key in ("held", "ready", "choices", "state", "why"):
        assert r[key] == want[key], key


def test_antigravitys_box_holds_the_rules_or_nothing_starts(world, monkeypatch):
    """Mutations: leave the box's problem out of _ready, out of _held or out
    of version_problem; let one that raises pass."""
    agy_box(monkeypatch)
    put(world, "visualizer")
    ask(world, "visualizer", "start")
    approve(world, "visualizer", program="agy")
    put(world, "web-agent")
    ask(world, "web-agent", "start")
    approve(world, "web-agent", program="agy")
    want = _case("focused-rules-held")
    r = row("visualizer")
    for key in ("held", "ready", "backend"):
        assert r[key] == want[key], key
    assert r["settings"]["rules"] == want["settings"]["rules"]
    assert row("web-agent")["held"]["state"] == "told" and row("web-agent")["ready"]["ok"]

    def broken():
        raise OSError
    for problem, why in ((lambda: "its closed box can't be made here", "its closed box can't be made here"),
                         (broken, "whether it can be held here can't be told"),
                         (lambda: None, "whether it can be held here can't be told")):
        agy_box(monkeypatch, problem)
        for agent in ("visualizer", "web-agent"):
            r = row(agent)
            assert r["ready"] == {"ok": False, "why": why}, agent
            assert r["held"]["state"] == "no" and r["held"]["why"] == why, agent
            assert r["held"]["disclosure"] == BOX_SAID and r["held"]["shared"] == "told"
            assert r["held"]["line"] == ""
    # Approved, and its choices gone: nothing it is told counts for anything.
    agy_box(monkeypatch)
    file = world.saved / "web-agent" / "choices.json"
    good = file.read_bytes()
    file.unlink()
    r = row("web-agent")
    assert r["state"] == "approved" and not r["ready"]["ok"] and r["held"]["state"] == "no"
    file.write_bytes(good)
    file.chmod(0o600)
    agy_box(monkeypatch, said=broken)
    assert "can't be read" in row("web-agent")["held"]["disclosure"]
    agy_box(monkeypatch)
    put(world, "web-agent", page=lambda s: s.update(agent="x"))
    r = row("web-agent")
    assert r["state"] == "refused" and r["askAnyway"] is None
    assert r["held"]["disclosure"] == r["held"]["brief"] == r["held"]["line"] == ""
    hold_everything(monkeypatch)
    ready(world, "file-agent")
    assert row("file-agent")["held"]["disclosure"] == ""


def _case(name):
    return FAILURES[name]["agents"][0]


def test_the_failure_shapes(world, monkeypatch):
    hold_everything(monkeypatch)
    ready(world, "file-agent")
    keep = ("state", "choices", "held", "ready", "settings", "approvedRules")

    def check(name, r, but=()):
        want = _case(name)
        for k in keep:
            if k in but:
                continue
            a, b = r[k], want[k]
            if k == "choices":
                a, b = ({**x, "rev": 0, "values": {}} for x in (a, b))
            assert a == b, (name, k)
    file = world.saved / "file-agent" / "choices.json"
    good = file.read_bytes()
    file.unlink()
    check("missing", row("file-agent"))
    file.write_bytes(good)
    file.chmod(0o600)

    d = json.loads(good)
    d["values"]["limit"] = 30
    d["seal"] = appsettings._seal(appsettings._choices_parts(d), appsettings._key())
    file.write_text(json.dumps(d))
    check("misfit", row("file-agent"))
    # The saved value, never the default in its place.
    assert row("file-agent")["choices"]["values"]["limit"] == 30
    assert _case("misfit")["choices"]["values"]["limit"] == 30
    file.write_bytes(good)

    ask(world, "file-agent", "set", rev=1, values={"limit": 4})
    put(world, "file-agent", page=lambda s: s["sections"][0].update(title="Where it goes"))
    r = row("file-agent")
    assert r["changed"] == ["settings"] and r["why"] == _case("changed")["why"]
    check("changed", r, but=("settings",))

    put(world, "web-agent", page=lambda s: s["sections"][0]["parts"][1].update(key="prefer"))
    r = row("web-agent")
    want = _case("refused")
    assert r["state"] == "refused" and r["settings"] is None and r["held"] == want["held"]
    assert (r["about"], r["say"], r["short"]) == (want["about"], want["say"], want["short"])
    assert r["choices"] == want["choices"] and not r["ready"]["ok"]


def test_the_shared_list(world):
    write(world, neverTouch=["~/.ssh"])
    assert report()["shared"] == {"neverTouch": ["~/.ssh"], "state": "ok", "why": ""}
    for bad in ("~/.ssh", {"a": 1}, [7], ["a"], ["~/../x"], ["~/a"] * 2,
                [f"~/{i}" for i in range(65)]):
        write(world, neverTouch=bad)
        got = report()["shared"]
        assert got["state"] == "unreadable" and got["neverTouch"] == [] and got["why"], bad


def test_a_shell_and_a_shared_list_is_not_ready_as_the_launch_has_it(world):
    """Mutation: leave apprules.shell_refusal out of the report."""
    put(world, "web-agent", tools=["web", "shell"],
        changes=[{"tool": "shell", "what": "Runs things."}])
    ready(world, "web-agent")
    assert row("web-agent")["ready"] == {"ok": True, "why": ""}
    for never in (["~/Documents/taxes"], "garbled"):
        write(world, neverTouch=never)
        r = row("web-agent")
        assert r["ready"]["ok"] is False and "run commands" in r["ready"]["why"]
        assert r["held"]["state"] == "no"


def test_without_page_nothing_only_the_person_sees_comes_out(world, monkeypatch):
    """Mutation: drop any one `self.page` from the row."""
    everyone(world, monkeypatch)
    write(world, neverTouch=["~/secret-place/"])
    assert "secret-place" in json.dumps(report()) and "secret-place" not in json.dumps(
        report(page=False)), "in the reason it cannot be used"
    write(world, neverTouch=["~/secret-place"])
    ask(world, "file-agent", "set", rev=1, values={"neverTouch": ["~/hidden-place"]})
    import appactivity
    assert appactivity.record("file-agent", "Found the hidden thing", ["opened 1 file"], "you", "done")
    assert "hidden" in json.dumps(report())
    plain = report(page=False)
    text = json.dumps(plain)
    assert "hidden" not in text and "secret-place" not in text and "a.zip" not in text
    for r in plain["agents"]:
        assert r["choices"]["values"] == {} and r["items"] is None and r["status"] == {}
        assert r["sources"] == {} and r["last"] == []
    out = io.StringIO()
    assert runtime.cli_app(["show", "file-agent", "--json"], None, out, io.StringIO()) == 0
    assert "hidden" not in out.getvalue()
    assert set(json.loads(out.getvalue())) == set(plain["agents"][0])


def test_each_command_is_followed_by_a_report_that_shows_what_it_did(world, monkeypatch):
    hold_everything(monkeypatch)
    put(world, "file-agent")
    assert row("file-agent")["choices"]["state"] == "missing"
    ask(world, "file-agent", "start")
    assert row("file-agent")["choices"]["state"] == "ok"
    assert row("file-agent")["state"] == "unapproved"
    approve(world, "file-agent")
    assert row("file-agent")["ready"]["ok"]
    ask(world, "file-agent", "set", rev=1, values={"limit": 3})
    r = row("file-agent")["choices"]
    assert r["rev"] == 2 and r["values"]["limit"] == 3
    ask(world, "file-agent", "reset", confirm=True)
    r = row("file-agent")["choices"]
    assert r["rev"] == 3 and r["values"]["limit"] == 5

    ready(world, "watcher")
    item, _ = appsettings.add_item("watcher", "file", {"path": "/x/a.zip"}, "theo")

    def listed():
        return row("watcher")["items"]["watches"]
    assert listed()["state"] == "ok"
    got = listed()["list"][0]
    assert set(got) == set(next(a for a in REPORT["agents"] if a["id"] == "watcher")
                           ["items"]["watches"]["list"][0])
    assert got["where"] == ["desktop", "phone"] and got["by"] == "theo" and got["since"] > 0
    ask(world, "watcher", "set", item=item["id"], rev=1, values={"phone": False})
    assert listed()["list"][0]["where"] == ["desktop"] and listed()["list"][0]["rev"] == 2
    ask(world, "watcher", "stop", item=item["id"], rev=2)
    assert listed()["list"] == []
    ask(world, "watcher", "restore", item=item["id"], rev=3)
    assert listed()["list"][0]["rev"] == 4


def test_what_a_service_says_is_shown_plain_and_by_the_parts_key(world, monkeypatch):
    import appservices
    hold_everything(monkeypatch)
    ready(world, "file-agent")
    ready(world, "watcher")
    item, _ = appsettings.add_item("watcher", "file", {"path": "/x/a.zip"}, "=person")

    class Service:
        def status(self, agent_id):
            return {"index.rebuild": {"label": "Still <b>building", "text": "48,210 <b>files",
                                      "busy": True},
                    "items": {item["id"]: {"state": "no change for 8 min", "tone": "idle",
                                           "since": 5, "cannot": [
                                               {"key": "phone", "why": "No phone."},
                                               {"key": "nope", "why": "x"}, 7]}}}

    class Broken:
        def status(self, agent_id):
            raise RuntimeError
    monkeypatch.setattr(appservices, "_services", [Broken(), Service()])
    assert row("file-agent")["status"] == {
        "index": {"label": "Still b building", "text": "48,210 b files", "busy": True,
                  "problem": ""}}
    got = row("watcher")["items"]["watches"]["list"][0]
    assert got["state"] == "no change for 8 min" and got["since"] == 5
    assert got["cannot"] == [{"key": "phone", "why": "No phone."}] and got["where"] == ["desktop"]
    monkeypatch.setattr(appservices, "_services", [])
    none = row("file-agent")["status"]["index"]
    assert none["problem"] and none["label"] == ""


def test_an_index_still_building_is_the_example(world, monkeypatch):
    import appservices
    hold_everything(monkeypatch)
    ready(world, "file-agent")
    want = _case("index-building")

    class Service:
        def status(self, agent_id):
            return {"index.rebuild": {k: v for k, v in want["status"]["index"].items()
                                      if k != "problem"}}
    monkeypatch.setattr(appservices, "_services", [Service()])
    r = row("file-agent")
    assert r["status"] == want["status"] and r["limits"] == want["limits"] == []


def test_what_it_cannot_do_is_said_of_the_program_it_runs_on(world, monkeypatch):
    """Mutations: drop any one of the four conditions in _limits."""
    everyone(world, monkeypatch)
    assert {a["id"]: a["limits"] for a in report()["agents"]} == {
        a["id"]: a["limits"] for a in REPORT["agents"]}, "Antigravity, an index, format 1"
    approve(world, "visualizer", program="claude")
    want = _case("no-looking-round")
    r = row("visualizer")
    for key in ("limits", "held", "ready", "backend"):
        assert r[key] == want[key], key
    assert row("visualizer", page=False)["limits"] == want["limits"]
    old = json.loads((world.root / "old-agent" / "manifest.json").read_text())
    (world.root / "old-agent" / "manifest.json").write_text(json.dumps({**old, "tools": ["read"]}))
    assert row("old-agent")["limits"] == [], "a format 1 agent keeps its search tools"
    put(world, "visualizer", page=lambda s: s.update(agent="x"))
    r = row("visualizer")
    assert r["state"] == "refused" and r["limits"] == [] and r["about"]


def test_the_sources(world, monkeypatch):
    hold_everything(monkeypatch)
    ready(world, "notes-helper")
    monkeypatch.setattr(appreport, "notes_now", lambda *a: [
        {"id": "a@0", "label": "a"}, {"id": "b@1798300000", "label": "b"}])
    got = row("notes-helper")["sources"]
    assert [x["id"] for x in got["mayChange"]] == ["a@0", "b@1798300000"]
    assert {"id": "theo", "label": "Theo’s notes"} in got["newNotes"]
    # Only a note there is may be ticked, and only a place there is chosen.
    assert ask(world, "notes-helper", "set", rev=1, values={"mayChange": ["c@0"]})["code"] \
        == "bad-value"
    assert ask(world, "notes-helper", "set", rev=1, values={"newNotes": "nobody"})["code"] \
        == "bad-value"
    assert ask(world, "notes-helper", "set", rev=1, values={"mayChange": ["a@0"]},
               confirm=True)["ok"]
    ready(world, "visualizer", model={"program": "claude"})
    assert row("visualizer")["sources"]["screen"][1]["id"] == "DP-5"


def test_the_newest_picture_and_nothing_that_only_looks_like_one(world):
    import os
    folder = world.home / "Pictures" / "p"
    folder.mkdir()
    png = b"\x89PNG\r\n\x1a\n" + b"0" * 20
    for i, (name, data) in enumerate([("old.png", png), ("new.png", png), ("code.svg", b"<svg/>"),
                                      ("lies.png", b"<script>"), ("big.png", png)]):
        (folder / name).write_bytes(data)
        os.utime(folder / name, (1000 + i, 1000 + i))
    os.truncate(folder / "big.png", appreport.PICTURE_MAX + 1)
    os.utime(folder / "big.png", (3000, 3000))
    (folder / "link.png").symlink_to(world.home / "x.png")
    import time
    at = time.strftime("saved %Y-%m-%d %H:%M:%S", time.localtime(1001))
    assert appreport.picture_source("~/Pictures/p") == [
        {"id": str(folder / "new.png"), "label": "new.png", "note": at}]
    # Drawn over the same name: another note, though nothing else moved.
    os.utime(folder / "new.png", (1002, 1002))
    assert appreport.picture_source("~/Pictures/p")[0]["note"] not in ("", at)
    assert re.fullmatch(r"saved \d\d:\d\d:\d\d", appreport._saved_at(time.time()))
    assert appreport.picture_source("~/none") == [] and appreport.picture_source(None) == []


def test_the_report_never_raises_on_a_broken_saved_file(world, monkeypatch):
    everyone(world, monkeypatch)
    for f in list(world.saved.glob("*/*.json")):
        f.write_bytes(b"\xff\x00[")
    got = report()
    assert got["readable"] and len(got["agents"]) == 6
    assert row("watcher")["items"]["watches"]["state"] == "unreadable"
    assert agent_now(world, "watcher").ok


def test_the_notes_there_really_are(world, monkeypatch):
    import notes
    monkeypatch.setattr("paths.COMMUNAL_DIR", world.data / "communal")
    monkeypatch.setattr("paths.AGENTS_DIR", world.data / "agents")
    notes.write("communal", "shopping-list", "milk", None, reader=notes.PERSON)
    made = notes._load_meta(notes.notes_dir("communal"))["shopping-list"]["made"]
    assert made > 0
    assert appreport.note_source() == [
        {"id": "shopping-list@%d" % made, "label": "shopping-list", "note": "changed today"}]


# --- "Let my agents ask it anyway" ---------------------------------------------------------------

AT = "2026-12-27T21:15:00.123Z"


def test_the_switch_for_other_agents_is_off_until_that_very_yes(world, monkeypatch):
    """Mutations: leave any one thing out of the digest; drop the check of the
    approval, of the choices, of the warning, or of the digest itself."""
    import appagents
    import crew_links
    import tooldetect
    monkeypatch.setattr(crew_links, "ANYWAY_OPEN", True, raising=False)
    agy_box(monkeypatch)
    put(world, "visualizer")
    ask(world, "visualizer", "start")

    def yes(**over):
        approve(world, "visualizer", program="agy", **over)

    def now():
        got = row("visualizer")["askAnyway"]
        return {**got, "digest": "d" * 32 if got["digest"] else ""}
    yes()
    assert now() == _case("ask-anyway-off")["askAnyway"]
    digest = row("visualizer")["askAnyway"]["digest"]
    assert row("visualizer", page=False)["askAnyway"] == {"on": False, "digest": "", "why": "",
                                                             "open": True}
    kept = {"digest": digest, "at": AT}
    yes(askAnyway=kept)
    assert now() == _case("ask-anyway-on")["askAnyway"]
    assert row("visualizer", page=False)["askAnyway"]["on"] is True
    # Shut for everybody: no switch is on, whatever was said yes to.
    for shut in (False, None, 1, "yes"):
        monkeypatch.setattr(crew_links, "ANYWAY_OPEN", shut, raising=False)
        assert now() == {**_case("ask-anyway-on")["askAnyway"], "on": False, "open": False}
    monkeypatch.delattr(crew_links, "ANYWAY_OPEN")
    assert now()["on"] is now()["open"] is False
    monkeypatch.setattr(crew_links, "ANYWAY_OPEN", True, raising=False)
    stale = _case("ask-anyway-stale")["askAnyway"]

    for bad in (True, 1, {}, "", 0, False, digest, [digest], {"digest": digest}, {"at": AT}, {**kept, "x": 1},
                {**kept, "digest": "0" * 32}, {**kept, "digest": digest + "0"}, {**kept, "digest": 7},
                *({**kept, "at": at} for at in ("", 7, None, "yesterday", "2026-12-27", AT + "x",
                                                "2026-12-27T21:15:00Z", "2026-02-31T21:15:00.123Z"))):
        yes(askAnyway=bad)
        assert now() == stale, bad
    yes(askAnyway=kept)
    # A word of the warning, and a warning that can't be read.
    agy_box(monkeypatch, said=lambda: BOX_SAID + ".")
    assert now() == stale
    for said in (lambda: "", lambda: None, lambda: 1 / 0):
        agy_box(monkeypatch, said=said)
        assert now() == {**stale, "digest": ""}
    agy_box(monkeypatch)
    assert now()["on"]
    # No key.
    with monkeypatch.context() as m:
        m.setattr(tooldetect, "tool_key", lambda: None)
        a, entry = agent_now(world, "visualizer"), world.values["appAgentApprovals"][0]
        a.approved = True
        assert appagents.ask_anyway(a, entry, appsettings.Choices("ok"))[0] is False
    # A rule's value; back again it is the same yes.
    r = row("visualizer")
    was = r["choices"]["values"]["saveTo"]
    ask(world, "visualizer", "set", rev=r["choices"]["rev"], values={"saveTo": "~/Pictures/other"},
        confirm=True)
    assert row("visualizer")["choices"]["values"]["saveTo"] != was
    assert now() == stale
    ask(world, "visualizer", "set", rev=row("visualizer")["choices"]["rev"], values={"saveTo": was},
        confirm=True)
    assert now()["on"]
    # The level granted, though it runs at Ask here whichever it is.
    yes(askAnyway=kept, level="ask")
    assert now() == {**stale, "digest": "d" * 32}
    yes(askAnyway=kept)
    assert now()["on"]
    # The choices lost, the program, a file, a second entry.
    file = world.saved / "visualizer" / "choices.json"
    good = file.read_bytes()
    file.unlink()
    assert now() == {**stale, "digest": ""}
    file.write_bytes(good)
    file.chmod(0o600)
    approve(world, "visualizer", program="claude", askAnyway=kept)
    assert row("visualizer")["askAnyway"] is None
    yes(askAnyway=kept)
    entry = world.values["appAgentApprovals"]
    write(world, appAgentApprovals=entry + entry)
    assert row("visualizer")["askAnyway"]["on"] is False
    write(world, appAgentApprovals=entry)
    assert now()["on"]
    text = world.root / "visualizer" / "instructions.md"
    text.write_text(text.read_text() + "x")
    assert now() == stale
    approve(world, "visualizer", program="agy")
    assert now() == _case("ask-anyway-off")["askAnyway"], "Approve writes an entry without it"


def test_the_switch_covers_the_program_the_level_and_the_agent(monkeypatch):
    import appagents
    import tooldetect
    seen = []
    agy_box(monkeypatch)
    monkeypatch.setattr(tooldetect, "tool_key", lambda: b"k" * 32)
    monkeypatch.setattr(tooldetect, "fingerprint", lambda parts, key: seen.append(parts) or "a" * 32)
    monkeypatch.setattr(runtime, "granted_now", lambda e, m: ("agy", "ask"))
    monkeypatch.setattr(runtime, "_granted_level", lambda e, asked: "edits")
    a = appagents.AppAgent("drawer", None, manifest={}, fingerprint="f" * 32, approved=True)
    good = appsettings.Choices("ok", rules={"paths.write": "~/x"})
    assert appagents.ask_anyway(a, {"id": "drawer", "askAnyway": {"digest": "a" * 32, "at": AT}}, good) == (
        True, "a" * 32, "", AT)
    assert seen == [["ask-anyway", 1, "drawer", "f" * 32, "agy", "edits", {"paths.write": "~/x"}, BOX_SAID]]
    for state in ("missing", "unreadable", "old", "misfit"):
        assert appagents.ask_anyway(a, {"id": "drawer", "askAnyway": {"digest": "a" * 32, "at": AT}}, appsettings.Choices(state)) == (
            False, "", appagents.ASK_ANYWAY_OFF, "")
    a.approved = False
    assert appagents.ask_anyway(a, {"id": "drawer", "askAnyway": {"digest": "a" * 32, "at": AT}}, good)[0] is False
    for args in ((None, None, None), (a, 7, good), (a, {}, None)):
        assert appagents.ask_anyway(*args)[0] is False


def test_the_switch_is_no_setting(world, monkeypatch):
    agy_box(monkeypatch)
    put(world, "visualizer")
    ask(world, "visualizer", "start")
    approve(world, "visualizer", program="agy")
    got = ask(world, "visualizer", "set", rev=1, values={"askAnyway": True})
    assert got["ok"] is False and row("visualizer")["askAnyway"]["on"] is False


# --- which Claude Code there is --------------------------------------------------------------

@pytest.fixture
def claude(tmp_path, monkeypatch):
    """A `claude` on PATH that is a script, as Omarchy's account switch is: it
    says what the file `says` holds and counts how often it ran."""
    import types

    import paths
    (tmp_path / "bin").mkdir()
    exe, says, ran = tmp_path / "bin" / "claude", tmp_path / "says", tmp_path / "ran"
    exe.write_text(f"#!/bin/sh\necho x >> {ran}\ncat {says}\n")
    exe.chmod(0o755)
    says.write_text("2.1.356 (Claude Code)\n")
    monkeypatch.setenv("PATH", f"{tmp_path / 'bin'}:/usr/bin:/bin")
    monkeypatch.setattr(paths, "RUNTIME_DIR", tmp_path / "versions")
    clock = [1000.0]
    monkeypatch.setattr(appreport.time, "time", lambda: clock[0])
    return types.SimpleNamespace(exe=exe, says=says, clock=clock,
                                 runs=lambda: len(ran.read_text().split()) if ran.exists() else 0)


def test_an_update_behind_a_wrapper_is_seen(claude):
    """Mutation: keep a script's answer as a program's is kept."""
    assert REAL_VERSION() == REAL_VERSION() == "2.1.356" and claude.runs() == 1
    claude.says.write_text("2.1.400 (Claude Code)\n")
    claude.clock[0] += appreport.VERSION_KEEP_S - 1
    assert REAL_VERSION() == "2.1.356" and claude.runs() == 1
    claude.clock[0] += 1
    assert REAL_VERSION() == "2.1.400" and claude.runs() == 2
    claude.clock[0] -= 500                      # a clock set back keeps nothing
    assert REAL_VERSION() == "2.1.400" and claude.runs() == 3


def test_one_that_gives_no_answer_is_not_asked_every_time(claude, monkeypatch):
    """Mutation: do not keep the empty answer."""
    claude.says.write_text("who knows\n")
    assert REAL_VERSION() == REAL_VERSION() == "" and claude.runs() == 1
    claude.says.write_text("2.1.356 (Claude Code)\n")
    claude.clock[0] += appreport.VERSION_KEEP_S
    assert REAL_VERSION() == "2.1.356"
    claude.exe.write_text("#!/bin/sh\nexec sleep 20\n")
    monkeypatch.setattr(appreport, "VERSION_WAIT_S", 0.2)
    assert REAL_VERSION() == ""


def test_a_version_probe_timeout_stops_the_wrappers_child(claude, tmp_path, monkeypatch):
    lock = tmp_path / "probe.lock"
    ready = tmp_path / "probe.pid"
    claude.exe.write_text(f"""#!{sys.executable}
import fcntl, os, time
child = os.fork()
if child:
    os.waitpid(child, 0)
else:
    with open({str(lock)!r}, "w") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        with open({str(ready)!r}, "w") as pid:
            pid.write(str(os.getpid()))
        time.sleep(10)
""")
    monkeypatch.setattr(appreport, "VERSION_WAIT_S", 0.75)
    assert REAL_VERSION() == ""
    assert ready.is_file(), "the test wrapper never started its child"
    deadline = time.monotonic() + 1
    with lock.open("a") as handle:
        while True:
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    os.kill(int(ready.read_text()), signal.SIGKILL)
                    pytest.fail("the version probe's child still holds the lock")
                time.sleep(0.01)


def test_the_first_use_installer_is_never_run(claude, tmp_path):
    """Mutation: drop the question whether it is installed."""
    ran = tmp_path / "installed"
    claude.exe.write_text(f'#!/bin/bash\ntouch {ran} || mise use -g "claude" || exit 1\n')
    assert REAL_VERSION() == "" and not ran.exists()


def test_an_unreadable_picture_does_not_hide_the_next_one(world, monkeypatch):
    import os
    folder = world.home / "Pictures"
    for i, name in enumerate(("good.png", "bad.png")):
        (folder / name).write_bytes(b"\x89PNG\r\n\x1a\n" + b"0" * 20)
        os.utime(folder / name, (1000 + i, 1000 + i))
    open_file = os.open

    def without_bad(name, *args, **kwargs):
        if name == "bad.png":
            raise PermissionError(name)
        return open_file(name, *args, **kwargs)

    monkeypatch.setattr(os, "open", without_bad)
    assert [p["label"] for p in appreport.picture_source(str(folder))] == ["good.png"]

def test_switch_uses_the_counted_level_while_a_level_change_waits(world, monkeypatch):
    ready(world, "visualizer")
    approve(world, "visualizer", program="agy", level="ask")
    agy_box(monkeypatch)
    for k, fn in REAL_HOLD.items():
        monkeypatch.setattr(hold, k, fn)
    assert holdhelp.confirm()["ok"]
    entry, = world.values["appAgentApprovals"]
    write(world, appAgentApprovals=[{**entry, "level": "edits"}])
    waiting = row("visualizer")
    assert waiting["granted"]["level"] == "ask"
    granted = {"digest": waiting["askAnyway"]["digest"], "at": "2026-12-29T01:02:03.456Z"}
    holdhelp.save(world, appAgentApprovals=[{**entry, "askAnyway": granted}])
    assert row("visualizer")["askAnyway"]["on"]
    assert crew_links.anyway(runtime.Config(), "visualizer") == (True, granted["at"], "")

    write(world, appAgentApprovals=[{**entry, "askAnyway": granted, "level": "edits"}])
    assert not row("visualizer")["askAnyway"]["on"]
    assert crew_links.anyway(runtime.Config(), "visualizer")[2] == crew_links.NOT_ANYWAY
