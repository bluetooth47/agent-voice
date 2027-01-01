"""What the person chose for an application agent: kept, held to the settings
file, and changed only by them (the app agents v2 contract, section 5).

A guard, so each state that is not plainly good is shown to stop the agent at
launch and in the middle of a turn, and nothing falls back to a default."""
from __future__ import annotations

import json
import os
import sys
import time

import appagents
import appsettings
import permission_hook as hook
import pytest
import runtime
from adapters.claude_code import ClaudeCode
from app2help import (FIX, V2, approve, ask, agent_now, choices, fp, hold_everything, make, put, raw,
                      ready, write)

CHANGE = json.loads((V2 / "change.json").read_text())["cases"]


@pytest.fixture(autouse=True)
def world(tmp_path, monkeypatch):
    w = make(tmp_path, monkeypatch)
    hold_everything(monkeypatch)
    # What the page's own checks are for stands aside: tested beside each.
    monkeypatch.setattr(runtime, "kernel_refusal", lambda: "")
    return w


def path(w, agent="file-agent", name="choices.json"):
    return w.saved / agent / name


def launch(w, agent="file-agent"):
    adapter = ClaudeCode.__new__(ClaudeCode)
    return runtime.app_launch_check(agent, fp(w, agent), "=person", adapter)


def mid_turn(w, monkeypatch, agent="file-agent"):
    """The gate of a process already running as `agent` for the person."""
    monkeypatch.setattr(sys, "argv", ["permission_hook.py", "claude", agent, "=person",
                                      fp(w, agent)])
    return hook._app_gate().refusal


# --- each state, at launch and mid-turn --------------------------------------------------

def test_good_choices_run_and_a_format_1_agent_has_none(world, monkeypatch):
    ready(world, "file-agent")
    got = choices(world, "file-agent")
    assert got.state == "ok" and got.rev == 1
    assert got.rules == {"paths.never": [], "paths.only": ["~"], "files.contents": "inside",
                         "files.limit": 5}
    assert launch(world).why == "" and mid_turn(world, monkeypatch) == ""
    assert os.stat(path(world)).st_mode & 0o777 == 0o600
    assert os.stat(path(world).parent).st_mode & 0o777 == 0o700
    assert appsettings.read("x", None, "").state == "none"


def _edit(w, fn, seal=True):
    d = raw(w, "file-agent")
    fn(d)
    if seal:
        d["seal"] = appsettings._seal(appsettings._choices_parts(d), appsettings._key())
    path(w).write_text(json.dumps(d))


def _swap(w, text):
    path(w).write_bytes(text)
    os.chmod(path(w), 0o600)


BROKEN = {
    "missing": lambda w: path(w).unlink(),
    "empty": lambda w: _swap(w, b""),
    "not-json": lambda w: _swap(w, b"{"),
    "not-utf8": lambda w: _swap(w, b"\xff"),
    "a-list": lambda w: _swap(w, b"[]"),
    "deep": lambda w: _swap(w, b"[" * 200_000),
    "edited-by-hand": lambda w: _edit(w, lambda d: d["values"].update(limit=20), seal=False),
    "no-seal": lambda w: _edit(w, lambda d: d.update(seal=""), seal=False),
    "another-agents": lambda w: _edit(w, lambda d: d.update(agent="web-agent")),
    "too-new": lambda w: _edit(w, lambda d: d.update(version=2)),
    "version-true": lambda w: _edit(w, lambda d: d.update(version=True)),
    "extra-key": lambda w: _edit(w, lambda d: d.update(more=1)),
    "rev-is-text": lambda w: _edit(w, lambda d: d.update(rev="7")),
    "a-rule-without-a-value": lambda w: _edit(w, lambda d: d["values"].pop("limit")),
    "a-rule-forgotten": lambda w: _edit(w, lambda d: (d["values"].pop("limit"),
                                                      d["keys"].pop("limit"))),
    "a-rule-renamed": lambda w: _edit(w, lambda d: d["keys"]["limit"].update(rule="")),
    "a-key-twice": lambda w: _swap(w, path(w).read_bytes().replace(
        b'"rev":1', b'"rev":1,"rev":1')),
    "readable-by-others": lambda w: os.chmod(path(w), 0o644),
    "a-link": lambda w: (os.rename(path(w), w.tmp / "x"), path(w).symlink_to(w.tmp / "x")),
    "two-names": lambda w: os.link(path(w), w.tmp / "x"),
    "a-folder": lambda w: (path(w).unlink(), path(w).mkdir()),
    "a-pipe": lambda w: (path(w).unlink(), os.mkfifo(path(w), 0o600)),
    "folder-is-a-link": lambda w: (os.rename(path(w).parent, w.tmp / "f"),
                                   path(w).parent.symlink_to(w.tmp / "f")),
    "folder-others-can-write": lambda w: os.chmod(path(w).parent, 0o777),
    "too-large": lambda w: _edit(w, lambda d: d["values"].update(
        gone="x" * appsettings.BYTES_MAX) or d["keys"].update(
        gone={"part": "text", "rule": "", "does": ""})),
    "old-page": lambda w: _edit(w, lambda d: d.update(page="0" * 32)),
    "out-of-range": lambda w: _edit(w, lambda d: d["values"].update(limit=999)),
    "wrong-type": lambda w: _edit(w, lambda d: d["values"].update(limit=True)),
    "not-an-option": lambda w: _edit(w, lambda d: d["values"].update(depth="all")),
    "not-a-list": lambda w: _edit(w, lambda d: d["values"].update(neverTouch="~")),
}
STATE = {"missing": "missing", "old-page": "old", "out-of-range": "misfit",
         "wrong-type": "misfit", "not-an-option": "misfit", "not-a-list": "misfit"}


@pytest.mark.parametrize("name", sorted(BROKEN))
def test_choices_that_are_not_good_stop_it_at_launch_and_mid_turn(world, monkeypatch, name):
    """Mutations, each seen red: in _app_spec_from's settings, `why` left out;
    in the hook's gate, the check of it; in _read_choices, the seal, the mode
    and the links; in _judge, the page and the misfits."""
    ready(world, "file-agent")
    assert launch(world).why == "" and mid_turn(world, monkeypatch) == ""
    BROKEN[name](world)
    got = choices(world, "file-agent")
    assert got.state == STATE.get(name, "unreadable"), got.why
    assert got.why and got.rules == {}
    if got.state != "misfit":
        assert got.values == {}, "a default got past a bad state"
    refused = launch(world)
    assert refused.why == got.why and refused.code == "choices"
    assert got.why in mid_turn(world, monkeypatch)
    for tool, args in (("Read", {"file_path": str(world.home / "a")}), ("TodoWrite", {}),
                       ("Skill", {"skill": "x"})):
        assert hook.decide(tool, args)[0] == "deny"


def test_no_key_means_no_choices(world, monkeypatch):
    ready(world, "file-agent")
    a = agent_now(world, "file-agent")
    monkeypatch.setattr(runtime, "_fingerprint_key", lambda: None)
    assert appsettings.read("file-agent", a.page, a.parts["settings"]).state == "unreadable"


def test_a_folder_that_leads_elsewhere_now_no_longer_fits(world, monkeypatch):
    put(world, "visualizer", model={"program": "claude"})
    ask(world, "visualizer", "start")
    approve(world, "visualizer")
    assert ask(world, "visualizer", "set", rev=1, values={"saveTo": "~/Pictures/mine"},
               confirm=True)["ok"]
    assert choices(world, "visualizer").state == "ok"
    (world.home / "Pictures" / "mine").symlink_to(world.home / "Documents")
    got = choices(world, "visualizer")
    assert got.state == "misfit" and got.misfit[0]["key"] == "saveTo"
    assert mid_turn(world, monkeypatch, "visualizer")


def test_a_rule_the_program_does_not_hold_stops_it(world, monkeypatch):
    """Mutations: drop rules_refusal from the launch check, or the gate."""
    ready(world, "file-agent")
    held = {r: "enforced" for r in appagents.SETTING_RULES}
    for table in ({**held, "files.limit": "refused: Claude Code can't count"}, None, {},
                  {**held, "files.limit": "yes"}, {**held, "more": "enforced"},
                  {k: v for k, v in held.items() if k != "notes.write"}):
        monkeypatch.setattr(ClaudeCode, "RULE_SUPPORT", table)
        assert launch(world).code == "rule-not-held", table
        assert mid_turn(world, monkeypatch)
    monkeypatch.setattr(ClaudeCode, "RULE_SUPPORT", held)
    assert launch(world).why == ""


def test_no_other_program_holds_a_rule():
    from adapters import CLI_TEMPLATES, REGISTRY
    monkey = [n for n in [*REGISTRY, *CLI_TEMPLATES] if n != "claude"]
    assert monkey
    # Antigravity's closed box holds the three about places (tests/test_agy_box.py).
    held = {(n, r) for n in ("agy", "antigravity", "antigravity-cli")
            for r in ("paths.never", "paths.only", "paths.write")}
    for name in monkey:
        for rule in appagents.SETTING_RULES:
            if (name, rule) in held:
                assert appagents.rule_answer(name, rule) == appagents.ENFORCED
                continue
            assert appagents.rule_answer(name, rule).startswith("refused: "), (name, rule)
    from adapters.base import Adapter
    assert set(Adapter.RULE_SUPPORT) == set(appagents.SETTING_RULES)
    assert all(v.startswith("refused") for v in Adapter.RULE_SUPPORT.values())


def test_a_lost_file_is_not_made_again_from_the_defaults(world):
    """A rule cannot be loosened by deleting what holds it. Mutation: let
    `start` make the file whenever there is none."""
    ready(world, "file-agent")
    ask(world, "file-agent", "set", rev=1, values={"neverTouch": ["~/Documents/taxes"]})
    path(world).unlink()
    assert ask(world, "file-agent", "start")["code"] == "missing"
    assert ask(world, "file-agent", "set", rev=1, values={"limit": 1})["code"] == "missing"
    # Nor by an approval given twice, which the report reads as none.
    e = world.values["appAgentApprovals"][0]
    write(world, appAgentApprovals=[e, dict(e)])
    assert ask(world, "file-agent", "start")["code"] == "missing"
    assert not path(world).exists()


# --- the commands ---------------------------------------------------------------------------

def test_set_saves_raises_the_rev_and_offers_an_undo(world):
    ready(world, "file-agent")
    got = ask(world, "file-agent", "set", rev=1, values={"limit": 3})
    assert got == {"ok": True, "rev": 2, "said": "Saved.", "undo": {
        "op": "set", "fingerprint": fp(world, "file-agent"), "rev": 2, "values": {"limit": 5}}}
    assert choices(world, "file-agent").rules["files.limit"] == 3
    # The undo is a whole request. It loosens, so it asks like any other.
    undo = got["undo"]
    again = appsettings.change("file-agent", json.dumps(undo).encode(), "page")
    assert again["code"] == "loosens" and again["loosens"] == [
        {"key": "limit", "label": "Files it may open per search", "was": 3, "now": 5}]
    assert choices(world, "file-agent").rules["files.limit"] == 3
    done = appsettings.change("file-agent", json.dumps(
        {**undo, "confirm": again["confirm"]}).encode(), "page")
    assert done["ok"] and done["rev"] == 3 and choices(world, "file-agent").values["limit"] == 5


def test_the_answers_have_the_frozen_shapes(world):
    ready(world, "file-agent")
    good = ask(world, "file-agent", "set", rev=1, values={"limit": 3})
    assert set(good) == set(CHANGE["set"]["out"]) and set(good["undo"]) == set(
        CHANGE["set"]["out"]["undo"])
    bad = ask(world, "file-agent", "set", rev=2, values={"limit": 4})
    assert set(bad) == set(CHANGE["set-loosens"]["out"])
    assert set(bad["loosens"][0]) == set(CHANGE["set-loosens"]["out"]["loosens"][0])
    assert bad["why"] == CHANGE["set-loosens"]["out"]["why"]
    stale = ask(world, "file-agent", "set", rev=1, values={"limit": 9})
    assert stale == CHANGE["stale"]["out"]


@pytest.mark.parametrize("key,was,now,loosens", [
    ("neverTouch", ["~/a"], [], True), ("neverTouch", ["~/a"], ["~/a", "~/b"], False),
    ("neverTouch", ["~/a/b"], ["~/a"], False), ("neverTouch", ["~/a"], ["~/a/b"], True),
    ("neverTouch", ["~/a"], ["~"], False),
    ("lookIn", ["~/a"], ["~/a/b"], False), ("lookIn", ["~/a"], ["~/a", "~/b"], True),
    ("lookIn", ["~/a"], [], False), ("lookIn", [], ["~/a"], True), ("lookIn", ["~/a"], ["~"], True),
    ("depth", "names", "inside", True), ("depth", "inside", "names", False),
    ("limit", 5, 6, True), ("limit", 5, 4, False), ("limit", 5, 5, False)])
def test_what_loosens_a_rule_asks_a_second_time(world, key, was, now, loosens):
    """Mutation: `looser` answering False."""
    ready(world, "file-agent")
    assert ask(world, "file-agent", "set", rev=1, values={key: was}, confirm=True)["ok"]
    got = ask(world, "file-agent", "set", rev=2, values={key: now})
    assert (got.get("code") == "loosens") is loosens, got
    assert (choices(world, "file-agent").values[key] == now) is (not loosens or was == now)


def test_a_place_moved_behind_a_link_is_not_covered_by_its_name(world):
    """`~/a/out` leads to ~/b: a list that keeps ~/a alone frees ~/b."""
    (world.home / "a").mkdir()
    (world.home / "b").mkdir()
    (world.home / "a" / "out").symlink_to(world.home / "b")
    assert appsettings.looser("paths.never", ["~/a/out"], ["~/a"])
    assert not appsettings.looser("paths.never", ["~/a/out"], ["~/a", "~/b"])
    assert appsettings.looser("paths.only", ["~/a"], ["~/a/out"])
    assert appsettings.looser("paths.write", "~/a", "~/a/out")
    assert appsettings.looser("notes.write", ["x@0"], ["x@1"])
    assert appsettings.looser("no.such", 1, 1) and appsettings.looser("paths.never", 7, [])


def test_a_confirm_is_for_one_request_on_one_file(world):
    """Mutation: compare only the op, or leave the seal out of the hash."""
    ready(world, "file-agent")
    first = ask(world, "file-agent", "set", rev=1, values={"limit": 6})
    for values, rev in (({"limit": 20}, 1), ({"limit": 6, "depth": "names"}, 1)):
        got = ask(world, "file-agent", "set", rev=rev, values=values, confirm=False)
        assert got["code"] == "loosens" and got["confirm"] != first["confirm"]
        sent = {"op": "set", "fingerprint": fp(world, "file-agent"), "rev": rev, "values": values,
                "confirm": first["confirm"]}
        assert appsettings.change("file-agent", json.dumps(sent).encode(),
                                  "page")["code"] == "loosens"
    # `reset` has no rev: only the saved file's seal ties its confirm down.
    asked = ask(world, "file-agent", "reset")
    assert ask(world, "file-agent", "set", rev=1, values={"answers": 7})["ok"]
    late = appsettings.change("file-agent", json.dumps(
        {"op": "reset", "fingerprint": fp(world, "file-agent"),
         "confirm": asked["confirm"]}).encode(), "page")
    assert late["code"] == "loosens" and choices(world, "file-agent").values["answers"] == 7


@pytest.mark.parametrize("change", [
    {}, {"op": "set"}, {"op": "approve"}, {"op": ["set"]}, {"op": "set", "rev": 1},
    {"op": "set", "rev": True, "values": {"limit": 1}}, {"op": "set", "rev": 1, "values": {}},
    {"op": "set", "rev": 1, "values": []}, {"op": "set", "rev": 1, "values": {"limit": 1},
                                            "actor": "page"},
    {"op": "start", "rev": 1}, {"op": "reset", "values": {}}, {"op": "stop", "item": "w1", "rev": 1},
    {"op": "do", "does": "rm"}, {"op": "set", "rev": 1, "values": {"limit": 1}, "item": "../x"}])
def test_a_request_that_is_not_one_is_refused(world, change):
    ready(world, "file-agent")
    before = path(world).read_bytes()
    got = appsettings.change("file-agent", json.dumps(
        {"fingerprint": fp(world, "file-agent"), **change}).encode(), "page")
    assert got["ok"] is False and got["code"] == "bad-value"
    assert path(world).read_bytes() == before


@pytest.mark.parametrize("values,code", [
    ({"limit": 21}, "bad-value"), ({"limit": 0}, "bad-value"), ({"limit": True}, "bad-value"),
    ({"limit": 1.0}, "bad-value"), ({"index": 1}, "bad-value"), ({"nope": 1}, "bad-value"),
    ({"neverTouch": ["a"]}, "bad-value"), ({"neverTouch": ["~/a", "~/a"]}, "bad-value"),
    ({"neverTouch": ["~/../x"]}, "bad-value"), ({"limit": 1, "depth": "x"}, "bad-value"),
    ({"folderMap": "yes"}, "bad-value")])
def test_a_value_that_does_not_fit_saves_nothing_at_all(world, values, code):
    ready(world, "file-agent")
    before = path(world).read_bytes()
    assert ask(world, "file-agent", "set", rev=1, values=values)["code"] == code
    assert path(world).read_bytes() == before


def test_only_the_page_or_a_card_may_change_anything(world):
    """Mutation: drop the check of `actor`."""
    ready(world, "file-agent")
    for actor in ("", None, "agent", "theo", "=person", "PAGE", True):
        got = ask(world, "file-agent", "set", rev=1, values={"limit": 1}, actor=actor)
        assert got["code"] == "not-page", actor
    assert ask(world, "file-agent", "set", rev=1, values={"limit": 1}, actor="card")["ok"]


def test_an_unapproved_agent_takes_start_and_reset_only(world):
    put(world, "file-agent")
    assert ask(world, "file-agent", "set", rev=1, values={"limit": 1})["code"] == "not-approved"
    assert ask(world, "file-agent", "start")["rev"] == 1
    assert ask(world, "file-agent", "set", rev=1, values={"limit": 1})["code"] == "not-approved"
    assert ask(world, "file-agent", "do", does="index.rebuild")["code"] == "not-approved"
    assert ask(world, "file-agent", "reset", confirm=True)["ok"]
    assert appsettings.change("no-such", json.dumps(
        {"op": "start", "fingerprint": "a" * 32}).encode(), "page")["code"] == "not-approved"
    assert appsettings.change("../x", b"{}", "page")["ok"] is False


def test_another_fingerprint_than_the_drawn_one_is_stale(world):
    ready(world, "file-agent")
    for op in ({"op": "start"}, {"op": "reset"}, {"op": "set", "rev": 1, "values": {"limit": 1}}):
        got = appsettings.change("file-agent", json.dumps(
            {**op, "fingerprint": "0" * 32}).encode(), "page")
        assert got["code"] == "stale"


def test_a_misfit_is_mended_by_choosing_again(world):
    ready(world, "file-agent")
    _edit(world, lambda d: d["values"].update(limit=99, answers=99))
    got = choices(world, "file-agent")
    assert got.state == "misfit" and {m["key"] for m in got.misfit} == {"limit", "answers"}
    assert got.values["limit"] == 99
    done = ask(world, "file-agent", "set", rev=1, values={"limit": 20})
    assert done["ok"] and done["undo"] is None
    assert choices(world, "file-agent").state == "misfit"
    # `start`, which Approve runs, settles nothing for the person here.
    assert ask(world, "file-agent", "start")["ok"]
    assert choices(world, "file-agent").state == "misfit"
    assert ask(world, "file-agent", "set", rev=3, values={"answers": 4})["ok"]
    assert choices(world, "file-agent").state == "ok"


# --- a new settings page ------------------------------------------------------------------------

def _page(fn):
    return lambda s: fn({p["key"]: p for x in s["sections"] for p in x["parts"]}, s)


def test_on_a_new_page_a_rule_keeps_its_value_and_the_rest_only_when_the_same(world):
    ready(world, "file-agent")
    assert ask(world, "file-agent", "set", rev=1, values={
        "limit": 2, "neverTouch": ["~/x"], "answers": 9, "folderMap": False})["ok"]

    def new(p, s):
        p["limit"].update(key="most", default=20)          # another key, a looser default
        p["answers"].update(max=5)                         # 9 no longer fits
        p["depth"].update(label="Depth")
    put(world, "file-agent", page=_page(new))
    assert choices(world, "file-agent").state == "old"
    assert ask(world, "file-agent", "set", rev=2, values={"most": 1})["code"] == "not-approved"
    approve(world, "file-agent")
    stale = ask(world, "file-agent", "set", rev=2, values={"most": 1})
    assert stale["code"] == "stale" and "new settings page" in stale["why"]
    got = ask(world, "file-agent", "start")
    assert got == {"ok": True, "rev": 3, "undo": None, "said": ""}
    now = choices(world, "file-agent")
    assert now.state == "ok" and now.values["most"] == 2 and now.values["neverTouch"] == ["~/x"]
    assert now.values["answers"] == 3 and now.values["folderMap"] is False


@pytest.mark.parametrize("was, minimum, maximum, default, looser", [
    (15, 1, 10, 5, False),
    (2, 3, 20, 5, True),
])
def test_updated_approval_replaces_only_misfits(world, was, minimum, maximum, default, looser):
    ready(world, "file-agent")
    assert ask(world, "file-agent", "set", rev=1, confirm=True,
               values={"limit": was, "answers": 9, "folderMap": False, "neverTouch": ["~/taxes"]})["ok"]
    put(world, "file-agent", page=_page(lambda p, s: (
        p["limit"].update(min=minimum, max=maximum, default=default),
        p["answers"].update(part="number", max=5))))
    cfg = runtime.Config()
    report = cfg.app_report(page=True)["agents"][0]
    assert {r["key"]: r["now"] for r in report["choiceDefaults"]} == {
        "limit": default, "answers": 3}
    assert report["choicePreview"] == {
        "neverTouch": ["~/taxes"], "lookIn": ["~"], "depth": "inside",
        "limit": default, "answers": 3, "folderMap": False}
    assert report["choices"]["values"] == {} and not report["ready"]["ok"]
    assert "choicePreview" not in cfg.app_report()["agents"][0]
    got = ask(world, "file-agent", "start")
    if looser:
        assert got["code"] == "loosens" and got["loosens"][0]["now"] == default
        assert raw(world, "file-agent")["values"]["limit"] == was
        got = ask(world, "file-agent", "start", confirm=True)
    assert got["ok"], got
    approve(world, "file-agent")
    now = choices(world, "file-agent")
    assert now.state == "ok" and now.rules["files.limit"] == default
    assert now.values["answers"] == 3 and now.values["folderMap"] is False


def test_approval_without_a_settings_file_can_add_one(world):
    ready(world, "file-agent", settings=None)
    assert not path(world).exists()
    put(world, "file-agent", settings="settings.json")
    report = runtime.Config().app_report(page=True)["agents"][0]
    assert report["choices"]["why"] == "it has no saved choices yet"
    assert ask(world, "file-agent", "start")["ok"]
    approve(world, "file-agent")
    assert choices(world, "file-agent").rules["files.limit"] == 5


@pytest.mark.parametrize("before_fstat", [False, True])
def test_read_of_choices_spans_an_atomic_save(world, monkeypatch, before_fstat):
    ready(world, "file-agent")
    previous = path(world).read_bytes()
    fstat = os.fstat

    def replaced(fd):
        st = fstat(fd)
        if os.readlink(f"/proc/self/fd/{fd}") == str(path(world)):
            monkeypatch.setattr(os, "fstat", fstat)
            appsettings._write_bytes("file-agent", "choices.json", b"next")
            if before_fstat:
                return fstat(fd)
        return st

    monkeypatch.setattr(os, "fstat", replaced)
    assert appsettings._read_saved("file-agent", "choices.json") == (
        b"next" if before_fstat else previous)
    assert path(world).read_bytes() == b"next"


def test_putting_back_a_rule_wakes_services(world, monkeypatch):
    ready(world, "file-agent")
    seen = []
    monkeypatch.setattr(appsettings, "_changed", lambda agent: seen.append(
        (agent, choices(world, agent).rules["files.limit"])))
    agent = agent_now(world, "file-agent")
    import hold
    powers = hold.powers(agent.page, choices(world, agent.id))
    powers["files.limit"] = 2
    assert appsettings.put_back(agent, powers) == ""
    assert seen == [("file-agent", 2)]


def test_a_rule_that_went_away_asks_a_second_time(world):
    """Mutation: _loosened without its pass over the old rules."""
    ready(world, "file-agent")
    put(world, "file-agent", page=_page(lambda p, s: p["limit"].pop("rule")))
    got = ask(world, "file-agent", "start")
    assert got["code"] == "loosens" and got["loosens"] == [
        {"key": "limit", "label": "Files it may open per search", "was": 5, "now": None}]
    assert choices(world, "file-agent").state == "old"
    assert ask(world, "file-agent", "start", confirm=True)["ok"]
    assert choices(world, "file-agent").rules.keys() == {"paths.never", "paths.only",
                                                        "files.contents"}


def test_the_settings_file_going_away_asks_too(world):
    ready(world, "file-agent")
    put(world, "file-agent", settings=None)
    got = ask(world, "file-agent", "start")
    assert got["code"] == "loosens" and len(got["loosens"]) == 5
    assert all(x["now"] is None for x in got["loosens"])
    rev = raw(world, "file-agent")["rev"]
    assert ask(world, "file-agent", "start", confirm=True)["rev"] == rev + 1
    # And with the file gone as well: the rules it was approved with say so.
    path(world).unlink()
    assert ask(world, "file-agent", "start")["code"] == "loosens"


def test_going_back_to_no_settings_page_is_never_refused(world):
    """What the page sends for an agent that had one: asked when something was
    held, plainly yes when nothing was, and never an answer it cannot pass."""
    ready(world, "web-agent", model={"program": "claude"})
    put(world, "web-agent", settings=None)
    got = ask(world, "web-agent", "start")
    assert got["code"] == "loosens" and [x["label"] for x in got["loosens"]] == [
        "Its settings page"]
    assert ask(world, "web-agent", "start", confirm=True)["ok"]
    path(world, "web-agent").write_text("broken")
    assert ask(world, "web-agent", "start", confirm=True)["ok"]
    approve(world, "web-agent")         # approved without one: nothing left to ask
    assert ask(world, "web-agent", "start")["ok"]
    ready(world, "notes-helper")
    path(world, "notes-helper").write_text("broken")
    put(world, "notes-helper", settings=None)
    got = ask(world, "notes-helper", "start")
    assert got["code"] == "loosens"
    assert "Asking other agents" in {x["label"] for x in got["loosens"]}
    assert ask(world, "notes-helper", "start", confirm=True)["ok"]


def test_an_off_switch_that_goes_away_asks_only_while_it_could_still_do_it(world):
    ready(world, "notes-helper")
    assert ask(world, "notes-helper", "set", rev=1, values={"useFiles": False})["ok"]

    def gone(s):
        s["sections"][1]["parts"].pop()
    put(world, "notes-helper", page=gone)
    got = ask(world, "notes-helper", "start")
    assert got["code"] == "loosens"
    assert got["loosens"] == [{"key": "useFiles", "label": "Asking other agents", "was": False,
                               "now": None}]
    put(world, "notes-helper", asks=None)
    assert ask(world, "notes-helper", "start")["ok"]


def test_a_switch_with_a_new_job_that_would_be_on_asks(world):
    put(world, "visualizer", model={"program": "claude"},
        page=_page(lambda p, s: (p["open"].pop("does"), s["sections"][1]["parts"].pop())))
    ask(world, "visualizer", "start")
    approve(world, "visualizer")
    put(world, "visualizer", page=_page(lambda p, s: p["open"].update(does="files.open")))
    got = ask(world, "visualizer", "start")
    assert got["code"] == "loosens" and got["loosens"][0]["key"] == "open"


def test_a_file_newly_named_in_full_asks_since_it_is_read_past_the_limit(world):
    ready(world, "file-agent")
    change = {"tool": "edit", "paths": ["~/Documents/INDEX.md", "~/Documents/private.txt"],
              "what": "Keeps two files."}
    put(world, "file-agent", changes=[change])
    got = ask(world, "file-agent", "start")
    assert got["code"] == "loosens"
    assert "~/Documents/private.txt" in got["loosens"][0]["now"]


def test_reset_always_asks_and_keeps_the_old_file(world):
    ready(world, "file-agent")
    ask(world, "file-agent", "set", rev=1, values={"limit": 1, "neverTouch": ["~/x"]})
    got = ask(world, "file-agent", "reset")
    assert got["code"] == "loosens" and "throws away every choice" in got["why"]
    assert {x["key"] for x in got["loosens"]} == {"limit", "neverTouch"}
    assert ask(world, "file-agent", "reset", confirm=True)["rev"] == 3
    assert choices(world, "file-agent").values["limit"] == 5
    assert len(list(path(world).parent.glob("choices.json.bad-*"))) == 1


@pytest.mark.parametrize("name", ["missing", "edited-by-hand", "a-link", "a-folder", "old-page",
                                  "too-new", "out-of-range"])
def test_reset_works_in_every_bad_state(world, name):
    ready(world, "file-agent")
    BROKEN[name](world)
    first = ask(world, "file-agent", "reset")
    assert first["code"] == "loosens"
    if name in ("missing", "edited-by-hand"):
        assert {x["key"] for x in first["loosens"]} == {"limit", "neverTouch", "lookIn", "depth"}
        assert all(x["was"] is None for x in first["loosens"])
    done = ask(world, "file-agent", "reset", confirm=True)
    assert done["ok"], done
    got = choices(world, "file-agent")
    assert got.state == "ok" and got.rev == done["rev"] > 1


def test_a_request_at_the_limit_is_read_and_one_byte_over_is_not(world):
    ready(world, "file-agent")
    req = json.dumps({"op": "set", "fingerprint": fp(world, "file-agent"), "rev": 1,
                      "values": {"limit": 1}}).encode()
    full = req + b" " * (appsettings.BYTES_MAX - len(req))
    assert appsettings.change("file-agent", full + b" ", "page")["code"] == "too-big"
    assert appsettings.change("file-agent", full, "page")["ok"]


def test_a_file_at_the_limit_is_kept_and_one_byte_over_is_not_written(world):
    ready(world, "file-agent")

    def pad(n):
        _edit(world, lambda d: (d["keys"].update(old={"part": "text", "rule": "", "does": ""}),
                                d["values"].update(old="x" * n)))
        d = raw(world, "file-agent")
        path(world).write_bytes(appsettings._encode(d))
        return path(world).stat().st_size
    size = pad(0)
    assert pad(appsettings.BYTES_MAX - size) == appsettings.BYTES_MAX
    assert choices(world, "file-agent").state == "ok"
    # Same length again but for "limit": 5 -> 1, and then one byte more.
    assert ask(world, "file-agent", "set", rev=1, values={"limit": 1})["ok"]
    before = path(world).read_bytes()
    assert len(before) == appsettings.BYTES_MAX
    got = ask(world, "file-agent", "set", rev=2, values={"answers": 10})
    assert got["code"] == "too-big" and path(world).read_bytes() == before


def test_a_held_lock_is_busy_and_a_broken_write_changes_nothing(world, monkeypatch):
    ready(world, "file-agent")
    before = path(world).read_bytes()
    monkeypatch.setattr(appsettings, "LOCK_WAIT_S", 0.05)
    with appsettings._locked():
        assert ask(world, "file-agent", "set", rev=1, values={"limit": 1})["code"] == "busy"

    def full(*a, **k):
        raise OSError(28, "No space left")
    monkeypatch.setattr(os, "rename", full)
    assert ask(world, "file-agent", "set", rev=1, values={"limit": 1})["code"] == "failed"
    monkeypatch.undo()
    assert path(world).read_bytes() == before
    assert [p.name for p in path(world).parent.iterdir()] == ["choices.json"]


def test_one_agents_choices_are_never_anothers(world):
    ready(world, "file-agent")
    ready(world, "web-agent", model={"program": "claude"})
    os.replace(path(world), path(world, "web-agent"))
    assert choices(world, "web-agent").state == "unreadable"


# --- what it is told -------------------------------------------------------------------------------

def test_it_is_told_the_settings_after_its_instructions(world):
    ready(world, "file-agent")
    ask(world, "file-agent", "set", rev=1, values={"neverTouch": ["~/taxes"]})
    spec = runtime.Config().agent_by_id("file-agent")
    head, said = spec["instructions"].split("\n\nSettings the person chose:\n")
    assert head == agent_now(world, "file-agent").instructions
    assert "- Never touch: ~/taxes" in said and "- Keep your folder map current: on" in said
    assert "- How far it looks: Names, then inside files" in said
    assert spec["settings"]["rev"] == 2 and spec["settings"]["rules"]["files.limit"] == 5


def test_a_hidden_setting_is_not_told_and_keeps_its_value(world):
    ready(world, "visualizer", model={"program": "claude"})
    assert "Open it on: main" in runtime.Config().agent_by_id("visualizer")["instructions"]
    assert ask(world, "visualizer", "set", rev=1, values={"open": False})["ok"]
    assert "Open it on" not in runtime.Config().agent_by_id("visualizer")["instructions"]
    assert choices(world, "visualizer").values["screen"] == "main"


def test_a_changed_rev_lets_a_warm_process_go(world):
    ready(world, "file-agent")
    a = ClaudeCode.__new__(ClaudeCode)
    a.no_tools, a.app_skill_roots, a.caller, a.app_home = False, (None, None), "=person", None
    a._app_take(runtime.Config().agent_by_id("file-agent"), None)
    one = a._app_signature()
    a._app_take(runtime.Config().agent_by_id("file-agent"), None)
    assert a._app_signature() == one
    ask(world, "file-agent", "set", rev=1, values={"limit": 5})
    a._app_take(runtime.Config().agent_by_id("file-agent"), None)
    assert a._app_signature() != one


def test_file_changes_switched_off_are_refused_whatever_the_level(world, monkeypatch):
    """Mutation: drop the changes.allow lines from rules_refusal."""
    monkeypatch.setattr(hook, "tool_name_refusal", lambda *a: "")
    monkeypatch.setattr(hook, "exclusion_refusal", lambda *a: "")
    import apprules
    monkeypatch.setattr(apprules, "judge", lambda *a: "")
    monkeypatch.setattr(hook, "_ask", lambda *a, **k: ("asked", ""))
    index = {"file_path": str(world.home / "Documents" / "INDEX.md"), "content": "x"}
    ready(world, "file-agent")
    assert mid_turn(world, monkeypatch) == ""
    assert hook.decide("Write", index)[0] == "allow"
    ask(world, "file-agent", "set", rev=1, values={"folderMap": False})
    got = hook.decide("Write", index)
    assert got[0] == "deny" and "Keep your folder map current" in got[1]


# --- watches ------------------------------------------------------------------------------------------

@pytest.fixture
def watcher(world):
    ready(world, "watcher")
    item, why = appsettings.add_item("watcher", "file", {"path": "/x/spider-bot.zip"}, "theo")
    assert why == ""
    return item


def test_a_watch_starts_on_the_pages_defaults_named_by_agent_voice(world, watcher):
    assert watcher["label"] == "spider-bot.zip" and watcher["by"] == "theo" and watcher["rev"] == 1
    assert watcher["values"]["stuckAfter"] == 10 and watcher["values"]["phoneText"] == "that"
    shape = json.loads((V2 / "watches.json").read_text())
    saved = raw(world, "watcher", "watches.json")
    assert set(saved) == set(shape) and set(saved["items"][0]) == set(shape["items"][0]) | {"caller"}
    long, _ = appsettings.add_item("watcher", "session", {
        "program": "claude", "id": "1", "title": "<b>a\u202e\n" + "x" * 200}, "=person")
    assert len(long["label"]) <= 80 and "<" not in long["label"] and "\n" not in long["label"]
    assert "title" not in long["target"]


def test_a_watch_changes_stops_and_comes_back(world, watcher):
    got = ask(world, "watcher", "set", item=watcher["id"], rev=1, values={"quietOn": True})
    assert got["ok"] and got["rev"] == 2 and got["undo"]["values"] == {"quietOn": False}
    assert ask(world, "watcher", "set", item=watcher["id"], rev=1,
               values={"quietOn": False})["code"] == "stale"
    assert ask(world, "watcher", "set", item=watcher["id"], rev=2,
               values={"test": True})["code"] == "bad-value"
    assert ask(world, "watcher", "stop", item=watcher["id"], rev=1)["code"] == "stale"
    out = ask(world, "watcher", "stop", item=watcher["id"], rev=2)
    assert out["said"] == "Stopped watching spider-bot.zip." and out["undo"]["rev"] == 3
    assert appsettings.items("watcher").items == []
    assert ask(world, "watcher", "restore", item=watcher["id"], rev=2)["code"] == "stale"
    back = appsettings.change("watcher", json.dumps(out["undo"]).encode(), "page")
    assert back == {"ok": True, "rev": 4, "undo": None, "said": "Watching spider-bot.zip again."}
    assert appsettings.items("watcher").items[0]["values"]["quietOn"] is True
    assert appsettings.change("watcher", json.dumps(out["undo"]).encode(),
                              "page")["code"] == "no-item"


def test_a_stopped_watch_is_gone_after_ten_minutes(world, watcher, monkeypatch):
    out = ask(world, "watcher", "stop", item=watcher["id"], rev=1)
    now = time.time()
    monkeypatch.setattr(appsettings.time, "time", lambda: now + 601)
    assert appsettings.change("watcher", json.dumps(out["undo"]).encode(),
                              "page")["code"] == "no-item"


def test_who_may_stop_a_watch_and_what_may_be_watched(world, watcher):
    assert appsettings.stop_item("watcher", watcher["id"], caller="hazel")
    assert appsettings.stop_item("watcher", watcher["id"], caller="theo") == ""
    put(world, "watcher", watches={"kinds": ["file"], "pictures": False})
    approve(world, "watcher")
    assert appsettings.add_item("watcher", "window", {"class": "x"}, "=person")[0] is None
    assert ask(world, "watcher", "start")["ok"]
    assert appsettings.add_item("file-agent", "file", {"path": "/x"}, "=person")[0] is None
    for bad in ({"path": "x" * 5000}, "x", None):
        assert appsettings.add_item("watcher", "file", bad, "=person")[0] is None


@pytest.mark.parametrize("caller", ["you", "notes-helper+", None])
def test_a_watch_rejects_a_reserved_or_unreadable_caller(world, watcher, caller):
    assert appsettings.add_item("watcher", "file", {"path": "/x"}, caller) == (
        None, "who asked could not be read")


@pytest.mark.parametrize("caller", ["notes-helper+theo", "theo+", None])
@pytest.mark.parametrize("stopped", [False, True])
def test_a_bad_caller_in_a_sealed_watch_makes_the_list_unreadable(world, watcher, caller, stopped):
    item = {**watcher, "caller": caller}
    appsettings._save_items("watcher", [] if stopped else [item],
                            [{"item": item, "at": appsettings._now()}] if stopped else [])
    got = appsettings.items("watcher")
    assert got.state == "unreadable" and got.items == [] and got.stopped == []


def test_a_watch_keeps_its_origin_through_changes_start_and_undo(world, watcher):
    word = "notes-helper+theo"
    item, why = appsettings.add_item("watcher", "file", {"path": "/x/out"}, word)
    assert why == "" and item["by"] == "notes-helper"
    stop = ask(world, "watcher", "stop", item=item["id"], rev=item["rev"])
    assert stop["ok"]
    back = appsettings.change("watcher", json.dumps(stop["undo"]).encode(), "page")
    assert back["ok"]
    edit = ask(world, "watcher", "set", item=item["id"], rev=back["rev"], values={"quietOn": True})
    assert edit["ok"]
    assert appsettings.change("watcher", json.dumps(edit["undo"]).encode(), "page")["ok"]
    assert ask(world, "watcher", "start")["ok"]
    assert appsettings.items("watcher").items[-1]["caller"] == word


def test_at_most_thirty_two(world, watcher):
    for i in range(31):
        assert appsettings.add_item("watcher", "file", {"path": f"/{i}"}, "=person")[1] == ""
    assert "stop one first" in appsettings.add_item("watcher", "file", {"path": "/z"}, "=person")[1]
    assert appsettings.add_item("watcher", "file", {"path": "/z"}, "hazel") == (
        None, "this watch could not be saved")


def test_only_the_person_is_told_when_the_watch_file_is_full(world, watcher, monkeypatch):
    def full(*args):
        raise appsettings._TooBig

    monkeypatch.setattr(appsettings, "_save_items", full)
    target = {"path": "/x"}
    assert appsettings.add_item("watcher", "file", target, "=person") == (
        None, "its list of watches is full")
    assert appsettings.add_item("watcher", "file", target, "theo") == (
        None, "this watch could not be saved")


def test_an_unreadable_list_watches_nothing_and_the_agent_still_starts(world, watcher):
    """Mutation: items() without its seal."""
    d = raw(world, "watcher", "watches.json")
    d["items"][0]["values"]["phoneText"] = "what"
    path(world, "watcher", "watches.json").write_text(json.dumps(d))
    got = appsettings.items("watcher")
    assert got.state == "unreadable" and got.items == []
    assert appsettings.add_item("watcher", "file", {"path": "/x"}, "=person")[0] is None
    assert appsettings.stop_item("watcher", watcher["id"])
    assert ask(world, "watcher", "stop", item=watcher["id"], rev=1)["code"] == "unreadable"
    assert launch(world, "watcher").why == ""
    first = ask(world, "watcher", "reset")
    assert first["why"].endswith("Its list of watches can't be read either, so those watches "
                                 "will stop.")
    assert ask(world, "watcher", "reset", confirm=True)["ok"]
    assert appsettings.items("watcher").state == "ok"
    assert list(path(world, "watcher").parent.glob("watches.json.bad-*"))


def test_start_raises_every_watchs_rev(world, watcher):
    ask(world, "watcher", "start")
    assert appsettings.items("watcher").items[0]["rev"] == 2
    assert ask(world, "watcher", "stop", item=watcher["id"], rev=1)["code"] == "stale"


def test_revoke_keeps_the_choices_and_ends_the_watches_and_remove_moves_them(world, watcher,
                                                                           monkeypatch):
    import io
    monkeypatch.setattr(runtime, "_unshare", lambda a, w=None: "")

    def setter(key, value):
        write(world, **{key: value})
        return ""
    out, err = io.StringIO(), io.StringIO()
    assert runtime.cli_app(["revoke", "watcher"], None, out, err, setter=setter) == 0, err.getvalue()
    assert appsettings.items("watcher").items == [] and path(world, "watcher").exists()
    assert runtime.cli_app(["remove", "watcher"], None, out, err, setter=setter) == 0, err.getvalue()
    assert not (world.saved / "watcher").exists()
    assert len(list((world.saved / ".trash").glob("watcher-*"))) == 1


# --- found by review --------------------------------------------------------------------------------------

def test_a_yes_to_throwing_one_file_away_is_not_a_yes_to_another(world):
    """Mutation: _identity answering "" for everything."""
    ready(world, "file-agent")
    good = path(world).read_bytes()

    def reset(**more):
        return appsettings.change("file-agent", json.dumps(
            {"op": "reset", "fingerprint": fp(world, "file-agent"), **more}).encode(), "page")

    def put_back(mode):
        path(world).write_bytes(good)
        path(world).chmod(mode)
    path(world).unlink()
    asked = reset()
    put_back(0o644)
    assert reset(confirm=asked["confirm"])["code"] == "loosens"
    asked = reset()
    path(world).unlink()
    (world.tmp / "x").write_bytes(good)
    os.link(world.tmp / "x", path(world))
    assert reset(confirm=asked["confirm"])["code"] == "loosens"
    assert reset(confirm=reset()["confirm"])["ok"]


def test_an_off_switch_is_remembered_while_it_can_do_nothing(world):
    """Two pages, neither of which loosens anything by itself. Mutation: drop
    `off` from _settled."""
    folder = ready(world, "file-agent") and world.root / "file-agent"
    ask(world, "file-agent", "set", rev=1, values={"folderMap": False})
    changes = json.loads((folder / "manifest.json").read_text())["changes"]
    put(world, "file-agent", changes=None, page=lambda s: s["sections"][2]["parts"].pop())
    assert ask(world, "file-agent", "start")["ok"]
    assert choices(world, "file-agent").state == "ok"
    put(world, "file-agent", changes=changes)
    got = ask(world, "file-agent", "start")
    assert got["code"] == "loosens"
    assert "Changing files" in {x["label"] for x in got["loosens"]}
    assert ask(world, "file-agent", "start", confirm=True)["ok"]
    assert "folderMap" not in raw(world, "file-agent")["values"]


@pytest.mark.parametrize("over,lost", [
    ({}, True), ({"rules": []}, True), ({"approved": None}, True), ({"approved": {}}, True),
    ({"approved": {"manifest": 2, "settings": "settings.json"}}, True),
    ({"approved": {"manifest": 1}, "rules": [{"key": "a"}]}, True),
    ("format 1", False), ("format 1 + rules", True), ("format 1 + ignore", True),
    ("format 1 + asks", True), ("format 1 of another", True), ("format 1 with no marks", True), ({"approved": {"manifest": 1}, "parts": {}}, True),
    ({"approved": {"manifest": 2}, "rules": [], "parts": {"settings": ""}}, True),
    ({"approved": {"manifest": 1}, "parts": {"settings": None}}, True),
    ({"approved": {"manifest": 1}, "parts": None}, True),
    ({"approved": {"manifest": 1}}, True),             # its parts hold a settings file
    ({"approved": {"manifest": 1, "settings": "x.json"}, "parts": {}}, True),
    ({"approved": {"manifest": 2}, "rules": None, "parts": {}}, True),
    ({"approved": {"manifest": True}, "parts": {}}, True)])
def test_only_an_approval_that_plainly_had_no_choices_makes_new_ones(world, over, lost):
    """Mutation: go by the absence of `rules` alone."""
    put(world, "file-agent")
    approve(world, "file-agent", rules=False)
    if isinstance(over, str):
        old = json.loads((FIX / "v1" / "file-agent" / "manifest.json").read_text())
        parts = {"manifest": "a" * 32, "instructions": "b" * 32, "skills": {}}
        over = {"approved": old, "parts": parts,
                **({"rules": []} if "rules" in over else {}),
                **({"parts": {**parts, "ignore": ""}} if "ignore" in over else {}),
                **({"approved": {**old, "asks": ["web-agent"]}} if "asks" in over else {}),
                **({"approved": {**old, "id": "web-agent"}} if "another" in over else {}),
                **({"parts": dict.fromkeys(parts)} if "marks" in over else {})}
    write(world, appAgentApprovals=[{**world.values["appAgentApprovals"][0], **over}])
    got = ask(world, "file-agent", "start")
    assert (got.get("code") == "missing") is lost, got


def test_a_stopped_watch_does_not_come_back_past_a_start(world, watcher):
    out = ask(world, "watcher", "stop", item=watcher["id"], rev=1)
    assert ask(world, "watcher", "start")["ok"]
    assert appsettings.change("watcher", json.dumps(out["undo"]).encode(),
                              "page")["code"] == "stale"


def test_a_first_approval_starts_with_no_watch_a_revoke_could_not_end(world, watcher):
    write(world, appAgentApprovals=[])
    assert ask(world, "watcher", "start")["ok"]
    got = appsettings.items("watcher")
    assert got.items == [] and got.stopped == []


def test_a_revoke_or_remove_that_leaves_something_says_so(world, watcher, monkeypatch):
    import io
    monkeypatch.setattr(runtime, "_unshare", lambda a, w=None: "")
    monkeypatch.setattr(appsettings, "stop_all", lambda a: "its watches could not be stopped")
    monkeypatch.setattr(appsettings, "trash", lambda a: "its choices could not be moved")

    def setter(key, value):
        write(world, **{key: value})
        return ""
    for verb, code in (("revoke", 1), ("revoke", 1)):
        err = io.StringIO()
        assert runtime.cli_app([verb, "watcher"], None, io.StringIO(), err, setter=setter) == code
        assert "could not be stopped" in err.getvalue()
    monkeypatch.setattr(appsettings, "stop_all", lambda a: "")
    err = io.StringIO()
    assert runtime.cli_app(["remove", "watcher"], None, io.StringIO(), err, setter=setter) == 1
    assert "could not be moved" in err.getvalue()


def test_notes_locked_by_something_else_are_busy_not_a_wait(world):
    import threading

    import agentfs
    ready(world, "notes-helper")
    threads = threading.active_count()
    began = time.monotonic()
    with agentfs._locked():
        got = ask(world, "notes-helper", "set", rev=1, values={"mayChange": ["a@0"]})
        ready(world, "web-agent", model={"program": "claude"})
        # Not a note, whatever it looks like: nothing to wait for.
        assert ask(world, "web-agent", "set", rev=1, values={"prefer": ["list@42"]})["ok"]
    assert got["code"] == "busy" and time.monotonic() - began < 8
    assert threading.active_count() == threads


def test_a_yes_to_a_card_does_not_outlive_the_setting_it_was_given_under(world, monkeypatch):
    """The switch turned off while the card is up. Mutation: _no_longer
    without rules_refusal."""
    import apprules
    monkeypatch.setattr(hook, "tool_name_refusal", lambda *a: "")
    monkeypatch.setattr(hook, "exclusion_refusal", lambda *a: "")
    monkeypatch.setattr(apprules, "judge", lambda *a: "")
    put(world, "file-agent", level="ask")
    ask(world, "file-agent", "start")
    approve(world, "file-agent")
    assert mid_turn(world, monkeypatch) == ""
    turned = []

    def card(fields, *a, **k):
        if turned:
            assert ask(world, "file-agent", "set", rev=1, values={"folderMap": False})["ok"]
        return {"allow": True}
    monkeypatch.setattr(hook, "ask_card", card)
    write_it = ("Write", {"file_path": str(world.home / "Documents" / "INDEX.md"), "content": "x"})
    assert hook.decide(*write_it)[0] == "allow"
    turned.append(1)
    assert hook.decide(*write_it)[0] == "deny"


def test_the_ignore_file_judged_by_is_the_one_approved(world, monkeypatch):
    """Changed after the gate read it. Mutation: drop the ignoreSha check."""
    import apprules
    monkeypatch.setattr(apprules, "judge", lambda *a: "")
    ready(world, "file-agent")
    assert mid_turn(world, monkeypatch) == ""
    gate = hook._app_gate()
    read = ("Read", {"file_path": str(world.home / "Documents" / "a")})
    assert hook.exclusion_refusal(*read, gate) == ""
    (world.root / "file-agent" / "private-paths").write_text("nothing\n")
    assert "not the list that was approved" in hook.exclusion_refusal(*read, gate)


def _no_asks(s):
    s["sections"][1]["parts"].pop()


@pytest.mark.parametrize("between", ["same-key", "no-page"])
def test_an_off_switch_is_remembered_whatever_the_page_does_meanwhile(world, between):
    """The ability goes and comes back; the switch does not. Mutation: leave
    _remember_off out of either place."""
    ready(world, "notes-helper")
    assert ask(world, "notes-helper", "set", rev=1, values={"useFiles": False})["ok"]
    if between == "same-key":
        put(world, "notes-helper", asks=None,
            page=_page(lambda p, s: p["useFiles"].pop("does")))
    else:
        put(world, "notes-helper", asks=None, settings=None)
    assert ask(world, "notes-helper", "start", confirm=True)["ok"]
    approve(world, "notes-helper")
    put(world, "notes-helper", asks=["file-agent"])
    got = ask(world, "notes-helper", "start")
    assert got["code"] == "loosens"
    assert ("Asking other agents", False, None) in [
        (x["label"], x["was"], x["now"]) for x in got["loosens"]]
    assert not any(":" in x["key"] for x in got["loosens"])
    assert ask(world, "notes-helper", "start", confirm=True)["ok"]
    approve(world, "notes-helper")
    assert ask(world, "notes-helper", "start")["ok"], "asked again about what was answered"


def test_too_big_saves_neither_file(world, monkeypatch):
    """Mutation: write the choices before the watches are measured."""
    ready(world, "watcher")
    for i in range(31):
        appsettings.add_item("watcher", "file", {"path": f"/{i}" + "x" * 3000}, "=person")
    d = appsettings.items("watcher")
    for i in d.items:
        i["rev"] = 9
    appsettings._save_items("watcher", d.items, [])
    monkeypatch.setattr(appsettings, "BYTES_MAX", path(world, "watcher", "watches.json")
                        .stat().st_size)
    before = {p.name: p.read_bytes() for p in path(world, "watcher").parent.iterdir()}
    assert ask(world, "watcher", "start")["code"] == "too-big"
    assert {p.name: p.read_bytes() for p in path(world, "watcher").parent.iterdir()} == before
    # A reset leaves a list it can read as it is, however full.
    assert ask(world, "watcher", "reset", confirm=True)["ok"]
    assert path(world, "watcher", "watches.json").read_bytes() == before["watches.json"]


def test_a_start_that_is_refused_changes_no_watch(world, watcher):
    write(world, appAgentApprovals=[])
    path(world, "watcher").write_text("broken")
    before = path(world, "watcher", "watches.json").read_bytes()
    assert ask(world, "watcher", "start")["code"] == "unreadable"
    assert path(world, "watcher", "watches.json").read_bytes() == before


def test_without_a_page_a_start_still_ends_an_old_undo(world, watcher):
    out = ask(world, "watcher", "stop", item=watcher["id"], rev=1)
    put(world, "watcher", settings=None)
    assert ask(world, "watcher", "start", confirm=True)["ok"]
    approve(world, "watcher")
    undo = {**out["undo"], "fingerprint": fp(world, "watcher")}
    assert ask(world, "watcher", "start")["ok"]
    assert appsettings.change("watcher", json.dumps(undo).encode(), "page")["code"] == "stale"


def test_what_cannot_be_looked_at_is_not_replaced(world, monkeypatch):
    ready(world, "file-agent")
    monkeypatch.setattr(appsettings, "_identity", lambda *a: "")
    assert ask(world, "file-agent", "reset")["code"] == "failed"
    monkeypatch.undo()
    with pytest.raises(appagents.Refused):
        appsettings._set_aside("file-agent", "choices.json", "something else")


def test_remove_that_cannot_move_the_choices_can_be_run_again(world, monkeypatch):
    import io
    ready(world, "file-agent")
    monkeypatch.setattr(runtime, "_unshare", lambda a, w=None: "")

    def setter(key, value):
        write(world, **{key: value})
        return ""

    def remove():
        return runtime.cli_app(["remove", "file-agent"], None, io.StringIO(), io.StringIO(),
                               setter=setter)
    real = appsettings.trash
    monkeypatch.setattr(appsettings, "trash", lambda a: "no")
    assert remove() == 1 and (world.root / "file-agent").exists()
    monkeypatch.setattr(appsettings, "trash", real)
    assert remove() == 0 and not (world.root / "file-agent").exists()
    assert not path(world).parent.exists()


def test_everything_that_refuses_is_asked_again_after_a_yes():
    """Each check decide() makes for an application agent before a card is in
    _no_longer too: a new one has to be added there."""
    import ast
    import inspect

    def called(fn):
        tree = ast.parse(inspect.getsource(fn))
        return {n.func.id for n in ast.walk(tree) if isinstance(n, ast.Call)
                and isinstance(n.func, ast.Name)
                and (n.func.id.endswith(("_refusal", "_check")) or n.func.id in (
                    "undeclared", "_page_only", "_init_verdict"))}
    want = called(hook.decide) - {"guide_refusal"}      # the Guide's own, no application agent
    assert want <= called(hook._no_longer), want - called(hook._no_longer)


@pytest.mark.parametrize("agent,key", [("file-agent", "folderMap"), ("notes-helper", "useFiles")])
def test_going_back_to_the_old_files_brings_no_switch_back_on(world, agent, key):
    """A start for files without a page, never approved, and then the approved
    files again: the approval holds, so its choices have to be as they were
    left, or settled. Mutation: keep the old page's name in the file."""
    folder = ready(world, agent) and world.root / agent
    assert ask(world, agent, "set", rev=1, values={key: False})["ok"]
    was = (folder / "manifest.json").read_text()
    for gone in ({"changes": None, "asks": None}, {}):
        put(world, agent, settings=None, **gone)
        assert ask(world, agent, "start", confirm=True)["ok"]
        (folder / "manifest.json").write_text(was)
        got = choices(world, agent)
        assert got.state == "old" and got.values == {}
        again = ask(world, agent, "start")
        if again.get("code") != "loosens":
            assert choices(world, agent).values[key] is False
        else:
            assert key in {x["key"] for x in again["loosens"]}
    assert ask(world, agent, "start", confirm=True)["ok"]


def test_a_readable_list_of_watches_is_left_alone_by_reset(world, watcher):
    """Mutation: raise their revs there too."""
    before = path(world, "watcher", "watches.json").read_bytes()
    assert ask(world, "watcher", "reset", confirm=True)["ok"]
    assert path(world, "watcher", "watches.json").read_bytes() == before


def test_choices_left_with_no_agent_can_be_removed(world, monkeypatch):
    import io
    import shutil
    ready(world, "file-agent")
    monkeypatch.setattr(runtime, "_unshare", lambda a, w=None: "")

    def setter(key, value):
        write(world, **{key: value})
        return ""

    def remove():
        return runtime.cli_app(["remove", "file-agent"], None, io.StringIO(), io.StringIO(),
                               setter=setter)
    # Its folder deleted by hand, its approval still there.
    shutil.rmtree(world.root / "file-agent")
    assert remove() == 0 and not path(world).parent.exists()
    # Nothing but the choices, and a note still shared with it: that first.
    path(world).parent.mkdir(parents=True)
    path(world).write_text("x")
    monkeypatch.setattr(runtime, "_unshare", lambda a, w=None: "still on a list")
    assert remove() == 1 and path(world).exists()
    monkeypatch.setattr(runtime, "_unshare", lambda a, w=None: "")
    assert remove() == 0 and not path(world).parent.exists()
    assert remove() == 1


def test_a_yes_does_not_outlive_the_turns_check(world, monkeypatch):
    """Mutation: _no_longer without _init_verdict."""
    import apprules
    monkeypatch.setattr(hook, "tool_name_refusal", lambda *a: "")
    monkeypatch.setattr(hook, "exclusion_refusal", lambda *a: "")
    monkeypatch.setattr(apprules, "judge", lambda *a: "")
    put(world, "file-agent", level="ask")
    ask(world, "file-agent", "start")
    approve(world, "file-agent")
    assert mid_turn(world, monkeypatch) == ""

    def card(*a, **k):
        monkeypatch.setattr(hook, "_init_verdict", lambda: ("not checked", "x"))
        return {"allow": True}
    monkeypatch.setattr(hook, "ask_card", card)
    assert hook.decide("Write", {"file_path": str(world.home / "Documents" / "INDEX.md"),
                                 "content": "x"}) == ("deny", "not checked")


def test_ticks_can_be_taken_away_whatever_state_the_notes_are_in(world, monkeypatch):
    """And a request looks the notes up once, for what is newly ticked."""
    import appreport
    ready(world, "notes-helper")
    asked = []

    def now(*a):
        asked.append(1)
        return [{"id": "a@0", "label": "a"}, {"id": "b@0", "label": "b"}]
    monkeypatch.setattr(appreport, "notes_now", now)
    assert ask(world, "notes-helper", "set", rev=1, values={"mayChange": ["a@0", "b@0"]},
               confirm=True)["ok"]
    assert len(asked) == 2                      # once for each of the two requests

    def broken(*a):
        raise OSError("gone")
    monkeypatch.setattr(appreport, "notes_now", broken)
    assert ask(world, "notes-helper", "set", rev=2, values={"mayChange": ["a@0", "c@0"]})[
        "code"] == "bad-value"
    assert ask(world, "notes-helper", "set", rev=2, values={"mayChange": ["a@0"]})["ok"]
    assert ask(world, "notes-helper", "set", rev=3, values={"mayChange": []})["ok"]


def test_removing_what_is_left_waits_for_nobody_and_looks_at_the_links_last(world, monkeypatch):
    import io

    import agentfs
    path(world).parent.mkdir(parents=True)
    path(world).write_text("x")

    def remove():
        return runtime.cli_app(["remove", "file-agent"], None, io.StringIO(), io.StringIO())
    began = time.monotonic()
    with agentfs._locked():
        assert remove() == 1
    assert time.monotonic() - began < 10 and path(world).exists()

    def meanwhile(agent_id, wait_s=None):
        write(world, crewLinks=[{"from": "main", "to": "file-agent", "allow": ["ask"],
                                 "askFirst": False}])
        return ""
    monkeypatch.setattr(runtime, "_unshare", meanwhile)
    assert remove() == 1 and path(world).exists()


@pytest.mark.parametrize("program", ["agy", "claude", None])
def test_save_folder_warning_depends_on_manifest_program(world, program):
    def add_rule(s):
        s["sections"][1]["parts"].append({
            "part": "path-list", "key": "lookIn", "label": "Look in",
            "rule": "paths.only", "default": []})
    put(world, "visualizer", page=add_rule, model={"program": program or "claude"},
        changes=[{"tool": "edit", "paths": ["~/Pictures/**", "~/Pictures/cover.png"],
                  "what": "Save pictures"}])
    a = agent_now(world, "visualizer")
    assert a.ok, a.problems
    if program is None:
        a.page.manifest = {"changes": a.manifest["changes"]}
    warnings = appsettings.places_worth_saying(a.page, a.manifest["tools"])
    assert any("cover.png" in w and "could not write" in w for w in warnings)
    assert any("agent-visuals" in w and "could not write" in w for w in warnings) == (program != "agy")


def test_a_saved_value_is_not_carried_to_another_kind_of_part(world):
    text = {"part": "text", "key": "theme", "label": "Theme", "default": ""}
    choice = {"part": "choice", "key": "theme", "label": "Theme", "default": "a",
              "options": [{"id": "a", "label": "A"}, {"id": "b", "label": "B"}]}
    ready(world, "file-agent", page=lambda s: s["sections"][0]["parts"].append(dict(text)))
    assert ask(world, "file-agent", "set", rev=1, values={"theme": "b"})["ok"]
    def swap(s):
        parts = s["sections"][0]["parts"]
        parts[:] = [p for p in parts if p.get("key") != "theme"] + [dict(choice)]
    put(world, "file-agent", page=swap)
    got = ask(world, "file-agent", "start")
    if got.get("code") == "loosens":
        got = ask(world, "file-agent", "start", confirm=True)
    assert got["ok"], got
    assert choices(world, "file-agent").values["theme"] == "a"
