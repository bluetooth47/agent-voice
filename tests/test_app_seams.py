"""The places the later boxes plug into (the app agents v2 contract, section
10): each exists, each refuses until something real is behind it, and one that
breaks counts as a refusal and never stops the daemon."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import threading
import time
import types

import appactivity
import apprules
import appservices
import appsettings
import apptools
import appturns
import callerword
import cardhelp
import cards
import collab
import crew_links
import permission_hook as hook
import pytest
import runtime
import tooldetect
from adapters import claude_code as cc
from adapters.base import Chunk
from app2help import (V2, approve, ask, choices, fp, hold_everything, make, put, raw, ready,
                      write)
from test_cards import _fake_shell, _verifier, decoy  # noqa: F401


#: What is behind the refusal of both tools by name.
pytestmark = pytest.mark.usefixtures("searches_judged")

SCHEMA = {"description": "x", "inputSchema": {
    "type": "object", "additionalProperties": False, "required": ["words"],
    "properties": {"words": {"type": "string", "maxLength": 20}}}}


@pytest.fixture(autouse=True)
def world(tmp_path, monkeypatch):
    w = make(tmp_path, monkeypatch)
    hold_everything(monkeypatch)
    monkeypatch.setattr(runtime, "kernel_refusal", lambda: "")
    monkeypatch.setattr(apptools, "_tools", {})
    monkeypatch.setattr(apptools, "_loaded", True)
    monkeypatch.setattr(appservices, "_services", [])
    monkeypatch.setattr(appservices, "_loaded", True)
    return w


# --- a seam that breaks refuses ------------------------------------------------------------------------

def test_a_judge_that_breaks_or_says_nothing_refuses(world, monkeypatch):
    ready(world, "file-agent")
    monkeypatch.setattr(sys, "argv", ["permission_hook.py", "claude", "file-agent", "=person",
                                      fp(world, "file-agent")])
    read = ("Read", {"file_path": str(world.home / "Documents" / "a")})

    def boom(*a):
        raise RuntimeError
    for judge in (boom, lambda *a: None, lambda *a: True, lambda *a: "no"):
        monkeypatch.setattr(apprules, "judge", judge)
        assert hook.decide(*read)[0] == "deny"
    monkeypatch.setattr(apprules, "judge", lambda *a: "")
    (world.home / "Documents" / "a").write_text("x")
    assert hook.decide(*read)[0] == "allow"


def test_an_application_agent_asking_for_someone_it_may_not_is_refused_everywhere(world, monkeypatch):
    """File agent names nobody it may ask (test_app_asks.py has what it may)."""
    assert crew_links.asks_refusal(None, None, None)[0]
    ready(world, "file-agent")
    ready(world, "notes-helper")
    cfg = runtime.Config()
    for word in ("file-agent+theo", "file-agent+=person"):
        assert cfg.caller_refusal(word) and cfg.caller_refusal(word, "notes-helper")
        monkeypatch.setattr(sys, "argv", ["permission_hook.py", "claude", "notes-helper", word,
                                          fp(world, "notes-helper")])
        assert hook.decide("TodoWrite", {})[0] == "deny"
    assert hook._caller_level(cfg, "gone+theo") is None
    assert hook._caller_level(cfg, "file-agent+gone") is None
    assert "start nothing" in cfg.caller_refusal("notes-helper")


def test_no_service_does_nothing_and_says_so(world):
    assert appservices.act("index.rebuild", "file-agent", "") == (False, appservices.NOT_BUILT)
    assert appservices.status("file-agent") == {}
    ready(world, "file-agent")
    got = ask(world, "file-agent", "do", does="index.rebuild")
    assert got["code"] == "failed" and got["ok"] is False
    assert ask(world, "file-agent", "do", does="notify.test")["code"] == "bad-value"
    appservices.changed("x")
    appservices.locked(True)
    appservices.turn_ended("x", 0, "done", [])
    appservices.stop()


def test_a_missing_module_is_passed_over_and_a_broken_one_is_said(tmp_path, monkeypatch):
    # What it registered before it broke goes with it.
    (tmp_path / "broken_thing.py").write_text(
        "import appservices, apptools\nappservices.register(object())\n"
        "apptools.register('index_search', None, {'description': 'x', 'inputSchema': "
        "{'type': 'object', 'additionalProperties': False}}, None)\nraise ValueError")
    (tmp_path / "needs_more.py").write_text("import not_a_module_at_all")
    monkeypatch.syspath_prepend(str(tmp_path))
    said = []
    appservices.load_modules(("no_such_module_here", "broken_thing", "needs_more"), said.append)
    assert len(said) == 2 and "broken_thing" in said[0] and "needs_more" in said[1]
    assert appservices._services == [] and apptools._tools == {}


def test_nobody_sees_half_of_a_module_being_read(tmp_path, monkeypatch):
    """Mutation: register straight into _services."""
    reading, go = threading.Event(), threading.Event()
    half = types.ModuleType("half_gate")
    half.reading, half.go = reading, go
    monkeypatch.setitem(sys.modules, "half_gate", half)
    (tmp_path / "half_module.py").write_text(
        "import appservices, half_gate\n"
        "class S:\n    def act(self, *a): return True, 'half'\n"
        "appservices.register(S())\nhalf_gate.reading.set()\nhalf_gate.go.wait(5)\nraise ValueError")
    monkeypatch.syspath_prepend(str(tmp_path))
    monkeypatch.setattr(appservices, "MODULES", ("half_module",))
    monkeypatch.setattr(appservices, "_loaded", False)
    t = threading.Thread(target=appservices._load)
    t.start()
    assert reading.wait(5)
    threading.Timer(0.2, go.set).start()
    assert appservices.act("index.rebuild", "x", "") == (False, appservices.NOT_BUILT)
    t.join(5)


TOOL = ("apptools.register('index_search', lambda s, w: True, {'description': 'x', 'inputSchema': "
        "{'type': 'object', 'additionalProperties': False}}, None)\n")


def test_reading_that_asks_for_more_reading_keeps_a_broken_module_out(tmp_path, monkeypatch):
    """Mutation: _staged back to None after an inner load."""
    (tmp_path / "nested_module.py").write_text(
        "import appservices, apptools\nappservices.register('a')\n"
        "apptools.due({'kind': 'app', 'format': 2}, '=person')\nappservices.register('b')\n"
        + TOOL + "raise ValueError")
    monkeypatch.syspath_prepend(str(tmp_path))
    monkeypatch.setattr(appservices, "MODULES", ("nested_module",))
    monkeypatch.setattr(apptools, "MODULES", ("no_such_module_here",))
    monkeypatch.setattr(appservices, "_loaded", False)
    monkeypatch.setattr(apptools, "_loaded", False)
    appservices._load()
    assert appservices._services == [] and apptools._tools == {}


def test_two_asking_at_once_are_told_the_same(world, tmp_path, monkeypatch):
    """Mutation: say it is loaded before it is."""
    ready(world, "file-agent")
    spec = runtime.Config().agent_by_id("file-agent")
    (tmp_path / "slow_module.py").write_text("import time, apptools\n" + TOOL + "time.sleep(0.4)")
    monkeypatch.syspath_prepend(str(tmp_path))
    monkeypatch.setattr(apptools, "MODULES", ("slow_module",))
    monkeypatch.setattr(apptools, "_loaded", False)
    got = []
    both = [threading.Thread(target=lambda: got.append(apptools.due(spec, "=person")))
            for _ in range(2)]
    for t in both:
        t.start()
        time.sleep(0.1)
    for t in both:
        t.join(5)
    assert got == [["index_search"]] * 2


def test_what_is_still_being_read_is_never_taken_for_none(world, tmp_path, monkeypatch):
    """Asked from another thread while an outer read has the tool to one side:
    it waits. When the wait runs out it is told so, and a launch is not made.
    Mutation: go by `_loaded` alone."""
    ready(world, "file-agent")
    spec = runtime.Config().agent_by_id("file-agent")
    (tmp_path / "outer_module.py").write_text(
        "import time, apptools\napptools.due({'kind': 'app', 'format': 2}, '=person')\n" + TOOL
        + "time.sleep(0.4)")
    monkeypatch.syspath_prepend(str(tmp_path))
    monkeypatch.setattr(appservices, "MODULES", ("outer_module",))
    monkeypatch.setattr(apptools, "MODULES", ())
    monkeypatch.setattr(appservices, "_loaded", False)
    monkeypatch.setattr(apptools, "_loaded", False)
    t = threading.Thread(target=appservices._load)
    t.start()
    time.sleep(0.15)
    assert apptools.due(spec, "=person") == ["index_search"]
    t.join(5)
    monkeypatch.setattr(appservices, "load_once", lambda *a: False)
    with pytest.raises(apptools.NotRead):
        apptools.due(spec, "=person")
    a = cc.ClaudeCode.__new__(cc.ClaudeCode)
    a.no_tools, a.app_skill_roots, a.caller = False, (None, None), "=person"
    with pytest.raises(cc.AppRefused):
        a._app_take(spec, None)


def test_a_module_that_waits_for_a_thread_as_it_is_read_is_not_a_deadlock(tmp_path, monkeypatch):
    (tmp_path / "waits_module.py").write_text(
        "import threading, appservices\n"
        "t = threading.Thread(target=appservices.act, args=('index.rebuild', 'x', ''))\n"
        "t.start(); t.join()\n")
    monkeypatch.syspath_prepend(str(tmp_path))
    monkeypatch.setattr(appservices, "MODULES", ("waits_module",))
    monkeypatch.setattr(appservices, "_loaded", False)
    t = threading.Thread(target=appservices._load, daemon=True)
    t.start()
    t.join(8)
    assert not t.is_alive()


def test_a_service_that_hangs_does_not_keep_the_daemon_up(monkeypatch):
    held = threading.Event()

    class Hangs:
        def stop(self):
            held.wait(20)
    monkeypatch.setattr(appservices, "_services", [Hangs()])
    appservices.start(None)
    began = time.monotonic()
    appservices.stop(0.2)
    assert time.monotonic() - began < 3
    held.set()


# --- services run beside the daemon --------------------------------------------------------------

class Service:
    def __init__(self):
        self.seen, self.got = [], threading.Event()

    def __getattr__(self, name):
        if name not in ("start", "locked", "changed", "turn_ended", "stop", "poll"):
            raise AttributeError(name)

        def note(*a):
            self.seen.append((name, *a))
            self.got.set()
        return note

    def act(self, does, agent_id, item):
        return (True, "Rebuilding the index.") if does == "index.rebuild" else None


class Breaks:
    def __getattr__(self, name):
        if name.startswith("_"):
            raise AttributeError(name)

        def boom(*a):
            raise RuntimeError
        return boom


def _until(fn, within=5.0):
    end = time.time() + within
    while time.time() < end:
        if fn():
            return True
        time.sleep(0.01)
    return False


def test_a_service_hears_everything_in_order_and_a_broken_one_stops_nothing(world, monkeypatch):
    monkeypatch.setattr(appservices, "POLL_S", 0.02)
    one = Service()
    appservices.register(Breaks())
    appservices.register(one)
    appservices.start("daemon")
    try:
        appservices.locked(True)
        ready(world, "file-agent")
        appservices.turn_over("file-agent", 1.0, "done", ["/a"], "Found it.", ["opened 1 file"],
                              "you")
        assert _until(lambda: any(s[0] == "turn_ended" for s in one.seen))
        assert _until(lambda: any(s[0] == "poll" for s in one.seen))
        names = [s[0] for s in one.seen if s[0] != "poll"]
        assert names == ["start", "locked", "changed", "turn_ended"]
        assert ("turn_ended", "file-agent", 1.0, "done", ["/a"]) in one.seen
        assert appactivity.read("file-agent")[0]["title"] == "Found it."
        got = ask(world, "file-agent", "do", does="index.rebuild")
        assert got == {"ok": True, "rev": 0, "undo": None, "said": "Rebuilding the index."}
    finally:
        appservices.stop()
    assert one.seen[-1] == ("stop",)


# --- the tools --------------------------------------------------------------------------------------

def _register(monkeypatch, name="index_search", due=lambda s, w: True, handle=None):
    monkeypatch.setattr(apptools, "_tools", {})
    apptools.register(name, due, SCHEMA, handle or (lambda call, args: (True, "found")))


def test_only_a_frozen_name_with_a_schema_it_can_hold_registers(monkeypatch):
    assert set(apptools.NAMES) == hook.APP_TOOLS == set(collab.APP_TOOLS)
    import exclusions
    assert exclusions.APP_TOOLS == {hook.APP_PREFIX + n for n in apptools.NAMES}
    assert hook.APP_PREFIX == f"mcp__{apptools.SERVER}__"
    assert apptools.SERVER in tooldetect.RESERVED
    _register(monkeypatch)
    for name, schema in (("index_search", SCHEMA), ("bash", SCHEMA), ("watch_add", {}),
                         ("watch_add", {"description": "x", "inputSchema": {"type": "object"}}),
                         ("watch_add", {"description": "x", "inputSchema": {
                             "type": "object", "additionalProperties": False, "oneOf": []}})):
        with pytest.raises(ValueError):
            apptools.register(name, lambda s, w: True, schema, None)


def test_a_lane_can_narrow_who_gets_a_tool_and_never_widen_it(world, monkeypatch):
    """Mutation: `due` without its floor."""
    for a in ("file-agent", "notes-helper", "watcher", "web-agent"):
        ready(world, a, model={"program": "claude"})
    spec = {a: runtime.Config().agent_by_id(a) for a in
            ("file-agent", "notes-helper", "watcher", "web-agent")}
    for name in apptools.NAMES:
        if name != "index_search":
            apptools.register(name, lambda s, w: True, SCHEMA, None)
    apptools.register("index_search", lambda s, w: True, SCHEMA, None)

    def due(a, w="=person"):
        return set(apptools.due(spec[a], w))
    assert due("file-agent") == {"index_search", "folder_list", "settings_propose"}
    assert due("file-agent", "theo") == {"index_search", "folder_list"}
    assert due("watcher") == {"watch_add", "watch_list", "watch_stop", "settings_propose"}
    assert due("notes-helper") == {"ask_app", "settings_propose"}
    assert due("notes-helper", "x+theo") == set(), "one that was asked asks nobody"
    assert due("web-agent", "theo") == set() == due("file-agent", "") == due("file-agent", "A")
    assert apptools.due({**spec["file-agent"], "format": 1}, "=person") == []
    assert apptools.due(None, "=person") == [] == apptools.due({"kind": "voice"}, "=person")
    for bad in (lambda s, w: 1, lambda s, w: None, lambda s, w: 1 / 0):
        _register(monkeypatch, due=bad)
        assert due("file-agent") == set()


def test_the_launch_hands_the_server_over_only_when_a_tool_is_due(world, monkeypatch):
    ready(world, "file-agent")
    a = cc.ClaudeCode.__new__(cc.ClaudeCode)
    a.no_tools, a.app_skill_roots, a.caller = False, (None, None), "=person"
    spec = runtime.Config().agent_by_id("file-agent")
    a._app_take(spec, None)
    assert [s["name"] for s in a.handed_servers()] == []
    _register(monkeypatch)
    a._app_take(spec, None)
    assert [s["name"] for s in a.handed_servers()] == ["agentvoice-app"]
    assert "ToolSearch" in a._app_builtins()


def test_a_folder_to_list_is_judged_as_a_place(world, monkeypatch):
    """By the excluded paths and the private folders here, and by the rules in the
    daemon, which answers for a refused one as for one that is not there: the
    hook asks only whether its rules can be read. Mutation: its line in _RULE_KINDS."""
    ready(world, "file-agent")
    asked = []
    monkeypatch.setattr(apprules, "judge", lambda rules, kind, paths, ctx: asked.append(
        (kind, list(paths))) or "")
    monkeypatch.setattr(sys, "argv", ["permission_hook.py", "claude", "file-agent", "=person",
                                      fp(world, "file-agent")])
    monkeypatch.setattr(apptools, "_tools", {})
    _register(monkeypatch, name="folder_list")
    name, place = hook.APP_PREFIX + "folder_list", str(world.home / "Documents")
    assert hook.decide(name, {"path": place}) == ("allow", "")
    assert asked and asked[0] == ("list", [])
    kept = str(world.home / "Documents" / "a.kdbx")
    assert hook.decide(name, {"path": kept}) == ("deny", f"Can't list {kept}: there is no such folder here.")
    assert hook.decide(name, {"path": 7})[0] == "deny"
    assert hook.decide(name, {"path": str(world.data / "app-index")})[0] == "deny"


def test_the_hook_passes_a_due_tool_with_no_card_and_no_other(world, monkeypatch):
    """Mutations: the own_tools check in tool_name_refusal; change_kind's."""
    ready(world, "file-agent")
    monkeypatch.setattr(apprules, "judge", lambda *a: "")
    monkeypatch.setattr(hook, "_ask", lambda *a, **k: ("asked", ""))
    words = {"words": "firewall lab"}
    for caller in ("=person", "theo"):
        monkeypatch.setattr(sys, "argv", ["permission_hook.py", "claude", "file-agent", caller,
                                          fp(world, "file-agent")])
        monkeypatch.setattr(apptools, "_tools", {})
        assert hook.decide(hook.APP_PREFIX + "index_search", words)[0] == "deny"
        _register(monkeypatch)
        assert hook.decide(hook.APP_PREFIX + "index_search", words) == ("allow", "")
        for name in ("watch_add", "ask_app", "index_searchx", "", "index_search__x"):
            assert hook.decide(hook.APP_PREFIX + name, words)[0] == "deny", name
    # A private path is private to it too, whatever names it.
    kept = {"words": "x", "inside": str(world.home / "Documents" / "a.kdbx")}
    assert hook.decide(hook.APP_PREFIX + "index_search", kept) == ("deny", "No file matches \u201cx\u201d.")
    # Judged by the rules first: the stub, or a rule, still refuses it.
    monkeypatch.setattr(apprules, "judge", lambda *a: "never")
    assert hook.decide(hook.APP_PREFIX + "index_search", words)[0] == "deny"
    # Never a voice agent's.
    monkeypatch.setattr(sys, "argv", ["permission_hook.py", "claude", "theo"])
    write(world, voiceAgents=[{"name": "theo", "id": "theo", "agent": "claude", "level": "ask"}])
    assert hook.decide(hook.APP_PREFIX + "index_search", words)[0] != "allow"
    assert hook.change_kind(hook.APP_PREFIX + "index_search", {}) == ""
    assert hook.change_kind(hook.APP_PREFIX + "other", {}) == "?"


# --- a call, from the daemon's own records -----------------------------------------------------------

@pytest.fixture
def child():
    p = subprocess.Popen(["sleep", "60"])
    yield p
    p.kill()
    p.wait()


def _launched(world, child, caller="=person", agent="file-agent", fingerprint=None, marked=True):
    marks = cc.INIT_MARKS
    who = cc.Launch(agent, caller, fingerprint or fp(world, agent))
    with marks.lock:
        marks.launches["t" * 32] = [child.pid, cc._proc_stat(child.pid)[1], False]
        marks.who["t" * 32] = who
    marks.set("t" * 32, marked)
    return who


def test_a_call_is_answered_for_the_launch_its_process_belongs_to(world, monkeypatch, child):
    ready(world, "file-agent")
    seen = []

    def handle(call, args):
        seen.append(call)
        assert call.take_lines(25) == 25 and call.lines_left == 5
        assert call.take_lines(25) == 5 and call.take_lines(1) == 0
        return True, "found"
    _register(monkeypatch, handle=handle)
    _launched(world, child, "theo")
    assert apptools.answer("index_search", {"words": "x"}, child.pid) == (True, "found")
    call = seen[0]
    assert (call.agent, call.caller, call.origin) == ("file-agent", "theo", "")
    assert call.spec["id"] == "file-agent" and call.rule_sets == [
        choices(world, "file-agent").rules]
    # Another turn starts with a full measure of lines.
    cc.INIT_MARKS.set("t" * 32, False)
    cc.INIT_MARKS.set("t" * 32, True)
    assert call.lines_left == apptools.LINES_A_TURN


@pytest.mark.parametrize("what", ["another-process", "another-program", "between-turns", "changed-files", "revoked",
                                  "bad-choices", "rule-not-held", "caller-gone", "not-due",
                                  "bad-args", "handler-breaks", "handler-says-nothing", "a-chain"])
def test_a_call_is_refused(world, monkeypatch, child, what):
    """Each by one check of apptools._answer; mutated one at a time."""
    ready(world, "file-agent")
    ran = []
    _register(monkeypatch, handle=lambda c, a: (ran.append(1), (True, "found"))[1])
    args, pid = {"words": "x"}, child.pid
    _launched(world, child, {"caller-gone": "ghost", "a-chain": "notes-helper+theo"}.get(
        what, "theo"), marked=what != "between-turns")
    assert what in ("between-turns", "caller-gone", "a-chain") or apptools.answer(
        "index_search", args, pid)[0]
    ran.clear()
    if what == "another-process":
        pid = os.getpid()
    elif what == "changed-files":
        put(world, "file-agent", short="Other")
        approve(world, "file-agent")
    elif what == "another-program":
        approve(world, "file-agent", program="codex")
        monkeypatch.setattr("appagents.rules_refusal", lambda *a: "")
    elif what == "revoked":
        write(world, appAgentApprovals=[])
    elif what == "bad-choices":
        (world.saved / "file-agent" / "choices.json").unlink()
    elif what == "rule-not-held":
        monkeypatch.setattr(cc.ClaudeCode, "RULE_SUPPORT", {})
    elif what == "not-due":
        _register(monkeypatch, due=lambda s, w: w == "=person")
    elif what == "bad-args":
        for bad in ({}, {"words": 7}, {"words": "x" * 21}, {"words": "x", "more": 1}, None, []):
            assert apptools.answer("index_search", bad, pid)[0] is False
        args = {}
    elif what == "handler-breaks":
        _register(monkeypatch, handle=lambda c, a: 1 / 0)
    elif what == "handler-says-nothing":
        _register(monkeypatch, handle=lambda c, a: True)
    ok, text = apptools.answer("index_search", args, pid)
    assert ok is False and text.startswith("Not done") and ran == []


def test_a_call_is_held_to_the_shared_list_too(world, monkeypatch, child):
    """Its own rules first, always. Mutation: hand over only its own."""
    ready(world, "file-agent")
    held = []
    _register(monkeypatch, handle=lambda c, a: (held.append(c.rule_sets), (True, "x"))[1])
    _launched(world, child, "theo")
    write(world, neverTouch=["~/Documents/taxes"])
    assert apptools.answer("index_search", {"words": "x"}, child.pid)[0]
    assert held == [[choices(world, "file-agent").rules, {"paths.never": ["~/Documents/taxes"]}]]
    write(world, neverTouch="garbled")
    ok, why = apptools.answer("index_search", {"words": "x"}, child.pid)
    assert ok is False and "Never touch" in why and len(held) == 1


def test_what_changes_while_it_looks_is_in_no_answer(world, monkeypatch, child):
    """Codex's review, 2026-12-28. Mutations: drop the second look, or either
    half of it; have it look at every tool."""
    ready(world, "file-agent")
    _launched(world, child, "theo")

    def meanwhile(does):
        _register(monkeypatch, handle=lambda c, a: (does(), (True, "~/Documents/taxes/2025.txt"))[1])
        ok, text = apptools.answer("index_search", {"words": "x"}, child.pid)
        write(world, neverTouch=[])
        return ok, text
    assert meanwhile(lambda: None) == (True, "~/Documents/taxes/2025.txt")
    for does in (lambda: write(world, neverTouch=["~/Documents/taxes"]),
                 lambda: write(world, neverTouch="garbled"),
                 lambda: ask(world, "file-agent", "set", rev=choices(world, "file-agent").rev,
                             values={"neverTouch": ["~/Documents/taxes"]})):
        ok, text = meanwhile(does)
        assert ok is False and "taxes" not in text
    kept = world.values["appAgentApprovals"]
    ok, text = meanwhile(lambda: write(world, appAgentApprovals=[]))
    assert ok is False and "taxes" not in text
    write(world, appAgentApprovals=kept)
    # The turn that ended while it was looked at again gets nothing either.
    real, looks = runtime.app_ready_spec, []

    def second(cfg, *a):
        looks.append(1)
        if len(looks) == 2:
            cc.INIT_MARKS.set("t" * 32, False)
            cc.INIT_MARKS.set("t" * 32, True)
        return real(cfg, *a)
    with monkeypatch.context() as m:
        m.setattr(runtime, "app_ready_spec", second)
        assert meanwhile(lambda: None) == (False, apptools._TURN_OVER)
    # A tool that has done something says so.
    _launched(world, child)
    monkeypatch.setattr(apptools, "_tools", {})
    _register(monkeypatch, name="settings_propose", handle=lambda c, a: (
        write(world, neverTouch=["~/Documents/taxes"]), (True, "Saved."))[1])
    assert apptools.answer("settings_propose", {"words": "x"}, child.pid) == (True, "Saved.")


def test_what_is_checked_is_what_is_used(world, monkeypatch, child):
    """The choices go bad right after they were read: one reading, so nothing
    runs on a second, worse one, and what was found then goes nowhere. And a
    turn that ended meanwhile gets nothing.
    Mutations: read the spec again; drop either look at the turn."""
    ready(world, "file-agent")
    ran = []
    _register(monkeypatch, handle=lambda c, a: (ran.append(c.rule_sets), (True, "x"))[1])
    _launched(world, child, "theo")
    real, reads = runtime.Config.agent_by_id, []

    def once(self, agent_id):
        got = real(self, agent_id)
        if agent_id == "file-agent":
            reads.append(1)
            got["settings"]["why"] = "missing" if len(reads) > 1 else ""
        return got
    monkeypatch.setattr(runtime.Config, "agent_by_id", once)
    assert apptools.answer("index_search", {"words": "x"}, child.pid) == (False, "Not done: missing.")
    assert len(reads) == 2 and ran[0]
    monkeypatch.setattr(runtime.Config, "agent_by_id", real)

    def ends(call, args):
        cc.INIT_MARKS.set("t" * 32, False)
        cc.INIT_MARKS.set("t" * 32, True)
        return True, "for the turn before"
    _register(monkeypatch, handle=ends)
    assert apptools.answer("index_search", {"words": "x"}, child.pid) == (
        False, apptools._TURN_OVER)

    def slow(cfg, *a):
        cc.INIT_MARKS.set("t" * 32, False)
        return real_ready(cfg, *a)
    real_ready = runtime.app_ready_spec
    monkeypatch.setattr(runtime, "app_ready_spec", slow)
    ran.clear()
    _register(monkeypatch, handle=lambda c, a: (ran.append(1), (True, "x"))[1])
    assert apptools.answer("index_search", {"words": "x"}, child.pid)[0] is False and ran == []


def test_a_call_over_the_socket_ignores_who_it_says_it_is(world, monkeypatch, short_tmp):
    """The whole way: app_mcp's own code in a process of the launch, the crew
    socket, the kernel's pid, the daemon's records."""
    ready(world, "file-agent")
    _register(monkeypatch, handle=lambda call, args: (True, f"for {call.agent}"))
    made = collab.Runtime.__new__(collab.Runtime)
    made._app_calls = threading.BoundedSemaphore(16)
    listener = collab.CallListener(made.accept_call, short_tmp)
    assert listener.start()
    code = ("import sys,json; sys.path.insert(0, sys.argv[1]); import collab\n"
            "sys.stdin.readline()\n"
            "print(json.dumps(collab.send_call({'id': 'a'*24, 'tool': 'index_search',"
            "'from': 'web-agent', 'args': {'words': 'x'}}, 10, __import__('pathlib').Path("
            "sys.argv[2]))))")

    def call(launched):
        p = subprocess.Popen([sys.executable, "-B", "-c", code, str(cardhelp.ROOT / "daemon"),
                              str(short_tmp)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                             text=True)
        if launched:
            _launched(world, p, "theo")
        out, _ = p.communicate("\n", timeout=30)
        return json.loads(out)
    try:
        assert call(True) == {"ok": True, "text": "for file-agent"}
        assert call(False)["ok"] is False
    finally:
        listener.stop()


def test_the_server_lists_what_is_due_and_passes_a_call_on(world, monkeypatch):
    import app_mcp
    ready(world, "file-agent")
    _register(monkeypatch)
    monkeypatch.setattr(sys, "argv", ["app_mcp.py", "claude", "file-agent", "=person", "f" * 32])

    def rpc(method, **params):
        return app_mcp.handle({"id": 1, "method": method, "params": params})["result"]
    assert rpc("initialize")["serverInfo"]["name"] == "agentvoice-app"
    assert [t["name"] for t in rpc("tools/list")["tools"]] == ["index_search"]
    sent = []
    monkeypatch.setattr(collab, "send_call", lambda c, t, root=None: sent.append(c) or
                        {"ok": True, "text": "found"})
    got = rpc("tools/call", name="index_search", arguments={"words": "x"})
    assert got["content"][0]["text"] == "found" and sent[0]["tool"] == "index_search"
    monkeypatch.setattr(collab, "send_call", lambda *a, **k: None)
    assert rpc("tools/call", name="index_search", arguments={})["isError"]
    assert rpc("tools/call", name="rm", arguments={})["isError"]
    monkeypatch.setattr(sys, "argv", ["app_mcp.py", "claude", "gone", "=person", "f" * 32])
    assert rpc("tools/list")["tools"] == []


# --- `agentvoice app change`, over the real socket ---------------------------------------------------

def _through(tmp_path, desk_pid, line, agent="file-agent", locked=False, handler=True):
    (tmp_path / "line").write_bytes(line)
    with cardhelp.live_desk(tmp_path, _verifier(tmp_path, desk_pid),
                            is_locked=lambda: locked) as desk:
        if handler:
            desk.on_change = lambda i, text: appsettings.change(i, text.encode(), "page")
        got = _fake_shell(tmp_path, {"change": {"id": agent, "line_file": str(
            tmp_path / "line")}})
    return got["rc"], json.loads(got["out"]) if got["out"] else None


def _set(world, **more):
    return {"op": "set", "fingerprint": fp(world, "file-agent"), "rev": 1,
            "values": {"limit": 3}, **more}


@pytest.fixture
def runtime_dir(short_tmp):
    (short_tmp / "omarchy-shell").mkdir()
    return short_tmp


def test_the_page_changes_a_setting(world, runtime_dir, decoy):  # noqa: F811
    ready(world, "file-agent")
    rc, got = _through(runtime_dir, decoy, json.dumps(_set(world)).encode() + b"\n")
    assert rc == 0 and got["ok"] and got["rev"] == 2 and got["said"] == "Saved."
    assert raw(world, "file-agent")["values"]["limit"] == 3
    rc, got = _through(runtime_dir, decoy, json.dumps(_set(world)).encode() + b"\n")
    assert rc == 1 and got["code"] == "stale"


def test_anything_but_the_shell_is_refused(world, runtime_dir, decoy):  # noqa: F811
    """Mutation: drop `verified` from Desk.change. From an agent's own child,
    and from a plain process, however right the request."""
    ready(world, "file-agent")
    line = json.dumps(_set(world)).encode() + b"\n"
    want = json.loads((V2 / "change.json").read_text())["cases"]["not-the-page"]
    rc, got = _through(runtime_dir, os.getpid(), line)     # the shell is the daemon's child
    assert rc == want["exit"] and got == want["out"]
    with cardhelp.live_desk(runtime_dir, _verifier(runtime_dir, decoy)) as desk:
        desk.on_change = lambda i, text: appsettings.change(i, text.encode(), "page")
        r = cardhelp.cli(runtime_dir, "app", "change", "file-agent", stdin=line.decode())
    assert r.returncode == 1 and json.loads(r.stdout)["code"] == "not-page"
    assert raw(world, "file-agent")["rev"] == 1


def test_a_locked_screen_no_daemon_and_no_handler(world, runtime_dir, decoy):  # noqa: F811
    ready(world, "file-agent")
    line = json.dumps(_set(world)).encode() + b"\n"
    r = cardhelp.cli(runtime_dir, "app", "change", "file-agent", stdin=line.decode())
    assert r.returncode == 1 and json.loads(r.stdout)["code"] == "off"
    assert _through(runtime_dir, decoy, line, locked=True)[1]["code"] == "locked"
    assert _through(runtime_dir, decoy, line, handler=False)[1]["code"] == "off"
    assert raw(world, "file-agent")["rev"] == 1
    for args in (["app", "change"], ["app", "change", "../x"], ["app", "change", "a", "b"]):
        assert cardhelp.cli(runtime_dir, *args, stdin=line.decode()).returncode == 2


def test_the_limit_over_the_socket(world, runtime_dir, decoy):  # noqa: F811
    ready(world, "file-agent")
    assert cards.CHANGE_MAX == appsettings.BYTES_MAX
    req = json.dumps(_set(world)).encode()
    full = req + b" " * (cards.CHANGE_MAX - len(req))
    rc, got = _through(runtime_dir, decoy, full + b" \n")
    assert rc == 1 and got["code"] == "too-big" and raw(world, "file-agent")["rev"] == 1
    rc, got = _through(runtime_dir, decoy, full + b"\n")
    assert rc == 0 and got["ok"]


def test_a_handler_that_breaks_is_not_a_save():
    desk = cards.Desk(summon=lambda c: None)
    for bad in (lambda i, t: 1 / 0, lambda i, t: None, lambda i, t: {"ok": "yes"}):
        desk.on_change = bad
        assert desk.change("a", "{}", True)["code"] == "failed"


# --- a card that lets an agent do more ------------------------------------------------------------------

@pytest.mark.parametrize("loosens,verdict,ok", [
    (True, "allow", False), (True, "allow-session", False), (True, "allow-loosen", True),
    (False, "allow-loosen", False), (False, "allow", True), (True, "deny", True)])
def test_only_the_second_yes_loosens(card_desk, loosens, verdict, ok):
    """Mutation: drop the allow-loosen check from Desk.answer."""
    t, card = cardhelp.post_async(card_desk, {"tool": "change", "loosens": loosens,
                                              "sessionWide": True})
    shown = card_desk.show(card["id"], verified=True)
    assert shown.get("loosens", False) is loosens
    done, _ = card_desk.answer(card["id"], verdict, shown["nonce"], shown["digest"], verified=True)
    t.join(5)
    assert done is ok
    want = {"allow": True} | ({"verdict": "allow-loosen"} if verdict == "allow-loosen" else {})
    if ok and verdict != "deny":
        assert card["answer"] == want
    else:
        assert card["answer"]["allow"] is False


def test_the_command_takes_the_verdict(world, runtime_dir, decoy):  # noqa: F811
    with cardhelp.live_desk(runtime_dir, _verifier(runtime_dir, decoy)) as desk:
        t, card = cardhelp.post_async(desk, {"tool": "change", "loosens": True})
        _fake_shell(runtime_dir, {"id": card["id"], "verdict": "allow-loosen"})
        t.join(5)
    assert card["answer"] == {"allow": True, "verdict": "allow-loosen"}


# --- the caller word -------------------------------------------------------------------------------------

@pytest.mark.parametrize("word,want", [
    ("=person", ("=person", "")), ("theo", ("theo", "")), ("a+theo", ("a", "theo")),
    ("a+=person", ("a", "=person")), ("", None), (None, None), ("+", None), ("a+", None),
    ("+a", None), ("a+b+c", None), ("=person+a", None), ("=person+=person", None), ("a+a", None),
    ("A", None), ("a b", None), ("a\n", None), ("a+b\n", None), ("=Person", None), (7, None)])
def test_one_parser_reads_the_caller_word(word, want):
    assert callerword.parse(word) == want


def test_the_card_and_the_audit_name_the_whole_line(world, monkeypatch, tmp_path):
    ready(world, "notes-helper")
    put(world, "file-agent")
    assert cards.clean_fields({"caller": "notes-helper+theo"})["chain"] == \
        "for Notes helper, for Theo, for you"
    assert cards.clean_fields({"caller": "notes-helper+=person"})["chain"] == \
        "for Notes helper, for you"
    assert cards.clean_fields({"caller": "theo"})["chain"] == "for Theo, for you"
    assert cards.clean_fields({"caller": "=person"})["chain"] == ""
    assert cards.clean_fields({"caller": "a+b+c", "chain": "for nobody"})["chain"] == ""
    import audit
    monkeypatch.setattr(audit, "log_path", lambda: tmp_path / "audit.log")
    for word in ("notes-helper+theo", "notes-helper+you", "theo", "a sentence of words"):
        assert audit.record("permission", frm="file-agent", to="file-agent", caller=word)
    lines = [json.loads(x)["caller"] for x in (tmp_path / "audit.log").read_text().splitlines()]
    assert lines == ["notes-helper+theo", "notes-helper+you", "theo", "?"]


# --- a turn noted as it goes by ---------------------------------------------------------------------------

def _agent(caller="=person"):
    return types.SimpleNamespace(app_fingerprint="f" * 32, named="file-agent", caller=caller)


def _use(name, path, i):
    return Chunk(activity={"name": name, "input": {"file_path": path}, "id": str(i)})


def test_a_turn_is_noted_with_what_it_really_wrote(world, monkeypatch):
    noted = []
    monkeypatch.setattr(appservices, "turn_over", lambda *a: noted.append(a))
    cfg = types.SimpleNamespace(get_bool=lambda k: True)
    lines = [Chunk(text="I'll look for it."), _use("Read", "/a", 1), Chunk(tool_done="1"),
             _use("Write", "/w", 2), Chunk(tool_done="2"),
             _use("Write", "/refused", 3), Chunk(tool_done="3", tool_failed=True),
             _use("Write", "/never-answered", 4), Chunk(text="Found it. "), Chunk(text="More."),
             Chunk(done=True)]
    assert list(appturns.watched(_agent("theo"), iter(lines), cfg)) == lines
    agent_id, _began, how, wrote, title, facts, who = noted.pop()
    assert (agent_id, how, wrote, title, who) == ("file-agent", "done", ["/w"], "Found it.", "theo")
    assert facts == ["opened 1 file", "changed 1 file"]
    blank = [Chunk(text="\n\n"), _use("Read", "/b", 9), Chunk(done=True)]
    list(appturns.watched(_agent(), iter([*lines[:3], *blank]), cfg))
    assert noted.pop()[4] == "I'll look for it.", "all it said, when nothing came after its tools"
    cfg = types.SimpleNamespace(get_bool=lambda k: False)
    list(appturns.watched(_agent(), iter(lines), cfg))
    assert noted.pop()[4] == "Answered", "words of a reply kept while chats are not"
    list(appturns.watched(_agent(), iter([Chunk(text="x"), Chunk(error="boom")]), cfg))
    assert noted.pop()[2] == "failed"
    list(appturns.watched(_agent(), iter([Chunk(error=cc.Refusal("choices", "x"))]), cfg))
    assert noted.pop()[2] == "refused"


def test_a_turn_let_go_is_noted_as_stopped_and_closes_what_it_wraps(monkeypatch):
    noted, closed = [], []
    monkeypatch.setattr(appservices, "turn_over", lambda *a: noted.append(a))

    def stream():
        try:
            yield Chunk(text="a")
            yield Chunk(text="b")
        finally:
            closed.append(1)
    got = appturns.watched(_agent(), stream(), types.SimpleNamespace(get_bool=lambda k: True))
    next(got)
    got.close()
    assert closed == [1] and noted[0][2] == "stopped"
    voice = types.SimpleNamespace(app_fingerprint="")
    it = iter(())
    assert appturns.watched(voice, it, None) is it


def test_the_stream_says_which_writes_failed():
    def line(**k):
        return cc.parse_line({"type": "user", "message": {"content": [
            {"type": "tool_result", "tool_use_id": "1", **k}]}})[0]
    assert line().tool_failed is False and line(is_error=True).tool_failed is True


def test_activity_keeps_forty_plain_lines(world):
    for i in range(45):
        assert appactivity.record("file-agent", f"<b>{i}\n", ["opened 1 file"], "you", "done")
    got = appactivity.read("file-agent")
    assert len(got) == 40 and got[0]["title"] == "b 44"
    assert os.stat(world.saved / "file-agent" / "activity.json").st_mode & 0o777 == 0o600
    assert appactivity.record("file-agent", "x", [], "a sentence", "done") is False
    assert appactivity.record("../x", "x", [], "you", "done") is False
    (world.saved / "file-agent" / "activity.json").write_text("[[[")
    assert appactivity.read("file-agent") == []


# --- the recorded turn ---------------------------------------------------------------------------------------

TURN = json.loads((cardhelp.ROOT / "tests" / "fixtures" / "app-agents" / "claude" / "tools"
                   / "own-tools-turn.json").read_text())


def _started(world, monkeypatch, own=("index_search",)):
    """An adapter holding what the recorded launch held."""
    ready(world, "web-agent", tools=["index"], model={"program": "claude"})
    a = cc.ClaudeCode(cwd=str(world.tmp))
    a.named, a.caller, a.app_fingerprint = "web-agent", "=person", fp(world, "web-agent")
    a.app_skill_roots = (None, None)
    a._app_take(runtime.Config().agent_by_id("web-agent"), None)
    a.own_tools = own
    return a


def test_the_recorded_init_with_its_own_tool_server_is_judged_good(world, monkeypatch):
    """A real turn: the server started, its one tool offered, the call allowed
    by the hook with no card and answered by the daemon. Mutation: leave
    agentvoice-app out of handed_servers."""
    assert TURN["cli_version"] == cc.ClaudeCode.APP_RECORDED_CLI
    a = _started(world, monkeypatch)
    assert a._init_judged(TURN["init"]) == ""
    assert {c["name"] for c in TURN["calls"]} == {"ToolSearch", "mcp__agentvoice-app__index_search"}
    assert all(h["permissionDecision"] == "allow" for h in TURN["hook"])
    assert "asked by =person" in json.dumps(TURN["results"]) and TURN["refused"] == ""


def test_an_own_tool_it_is_not_due_ends_the_turn(world, monkeypatch):
    a = _started(world, monkeypatch, own=())
    assert a._init_judged(TURN["init"]).code == "init-server"
    a = _started(world, monkeypatch, own=("watch_list",))
    assert a._init_judged(TURN["init"]).code == "init-tool"
    a = _started(world, monkeypatch)
    more = {**TURN["init"], "tools": [*TURN["init"]["tools"], "mcp__agentvoice-app__ask_app"]}
    assert a._init_judged(more).code == "init-tool"
