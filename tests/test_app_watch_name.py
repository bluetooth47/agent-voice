"""A watching agent with excluded paths can watch.

`watch_add`'s "session", "build" and every other word, and a watch's id, were
judged as places: then each is a name inside the agent's own working folder, which
is Agent Voice's and excluded, and every watch was refused (found in a real turn,
2026-12-28). They are names now, and only in a call of exactly the known
arguments, when nothing in them looks like a path. A file's `which` is a place."""
from __future__ import annotations

import os
import sys

import pytest

import appsettings
import appwatch
import apptools
import permission_hook as hook
import runtime
from app2help import approve, hold_everything, ready, write
from appwatchhelp import SID, claude, cleanup, setup, window
from test_app_rules_held import run_as

ADD, STOP, LIST = (hook.APP_PREFIX + t for t in ("watch_add", "watch_stop", "watch_list"))
SAYS = {"says_finished": ["BUILD DONE"], "says_error": ["it failed: 3 errors"], "says_answer": ["Continue?"]}
ODD = ("../build", "./build", "build/", "a/b", "/etc/passwd", "~", "~/.ssh/id_rsa", "~root", ".", "..", ".ssh", " .ssh",
       " ~x", "$HOME", "a$b", "a\\b", "file:/etc/passwd", "file:etc", "FILE:x", "a\nb", "a\tb", "a\x00b", "a\u2028b", "a\u00a0b",
       "x" * 5000, ["build"], {"path": "build"}, 7, None, True)


@pytest.fixture
def world(tmp_path, monkeypatch):
    w = setup(tmp_path, monkeypatch, excludedPaths={})
    hold_everything(monkeypatch)
    monkeypatch.setattr(runtime, "kernel_refusal", lambda: "")
    here = hook.RUNTIME_DIR / "app-agents" / "watcher"
    here.mkdir(parents=True, exist_ok=True)
    monkeypatch.chdir(here)
    w.here = str(here)
    yield w
    cleanup(w)


def decide(w, tool, tool_input):
    return hook.decide(tool, tool_input, "s", w.here)


def before(monkeypatch):
    monkeypatch.setattr(hook, "_watch_names", lambda *a: frozenset())


@pytest.mark.parametrize("caller", ["=person", "theo"])
@pytest.mark.parametrize("never", [[], ["~/Documents"]], ids=["free", "with the shared list"])
def test_an_agent_with_excluded_paths_can_watch(world, monkeypatch, caller, never):
    write(world, neverTouch=never)
    run_as(world, monkeypatch, "watcher", caller)
    calls = [(ADD, {"kind": k, **more}) for k in hook._WATCH_KINDS
             for more in ({}, {"which": ""}, {"which": "Fix the build: part 2"}, {"which": SID}, {"which": "x", **SAYS})]
    calls += [(ADD, {"kind": "file", "which": "~/Downloads/film.mkv"}), (STOP, {"id": "w0a1b2c3d"}), (LIST, {})]
    for tool, call in calls:
        assert decide(world, tool, call) == ("allow", ""), call
    before(monkeypatch)
    for tool, call in calls[:-1]:
        assert decide(world, tool, call)[0] == "deny", "or this shows nothing"


@pytest.mark.parametrize("odd", ODD, ids=lambda o: ascii(o)[:24])
def test_anything_like_a_path_is_judged_as_before(world, monkeypatch, odd):
    run_as(world, monkeypatch, "watcher")
    calls = [{"kind": k, "which": odd} for k in hook._WATCH_KINDS]
    calls += [{"kind": "window", "which": "x", "says_finished": v} for v in ([odd], ["ok", odd], *([] if odd == ["build"] else [odd]))]
    names = [hook._watch_names(ADD, c) for c in calls]
    assert not any("which" in n for n in names[:3]) and not any("says_finished" in n for n in names[3:])

    def places(call):
        try:
            return hook._places(ADD, call)
        except hook._Unjudged as e:
            return str(e)
    now = [places(c) for c in calls]
    before(monkeypatch)
    for got, was in zip(now, map(places, calls)):
        if isinstance(was, str):
            assert got == was
        else:                               # the plain words beside it may be names; the odd one never
            assert set(was) - set(got) <= {"session", "program", "window", "x", "ok"} and set(got) <= set(was)


@pytest.mark.parametrize("call", [
    {}, {"which": "build"}, {"kind": "Session", "which": "build"}, {"kind": "", "which": "build"},
    {"kind": None, "which": "build"}, {"kind": ["session"], "which": "build"}, {"kind": "folder", "which": "build"},
    {"kind": "session", "which": "build", "path": "build"}, {"kind": "session", "which": "build", "Which": "build"},
    {"kind": "session", "which": "build", "extra": 1}, {"kind": "session", "which": "build", "file_path": 7},
    {"kind": "window", "which": "build", "says_finished": "done"}, {"kind": "window", "which": "build", "says_done": ["x"]},
    {"kind": "window", "which": "build", "says_finished": ["done"] * 7},
    {"kind": "window", "which": "build", "says_error": [["done"]]}], ids=str)
def test_any_other_call_is_judged_whole_as_before(world, monkeypatch, call):
    """An unknown argument, a wrong type, a kind that is none of the four."""
    run_as(world, monkeypatch, "watcher")
    now = decide(world, ADD, call)
    before(monkeypatch)
    assert now == decide(world, ADD, call)
    assert now[0] == "deny" or not call


def test_a_files_which_is_still_a_place(world, monkeypatch):
    run_as(world, monkeypatch, "watcher")
    for which in ("build", "~/.ssh/id_rsa", str(world.data / "x"), "../x"):
        assert decide(world, ADD, {"kind": "file", "which": which})[0] == "deny", which
        assert hook._places(ADD, {"kind": "file", "which": which}) == hook._places("x", {"which": which})
    write(world, neverTouch=["~/Documents"])
    run_as(world, monkeypatch, "watcher")
    assert decide(world, ADD, {"kind": "file", "which": "~/Documents/a"})[0] == "deny"
    assert decide(world, ADD, {"kind": "file", "which": "~/Downloads/a"})[0] == "allow"
    assert "says_finished" not in hook._watch_names(ADD, {"kind": "file", "which": "~/a", "says_finished": ["x"]})


@pytest.mark.parametrize("call", [{"id": "build"}, {"id": "w0a1b2c3"}, {"id": "w0a1b2c3d\n"}, {"id": "W0A1B2C3D"},
                                  {"id": "w0a1b2c3d", "path": "x"}, {"id": ["w0a1b2c3d"]}, {"which": "w0a1b2c3d"}], ids=str)
def test_only_a_watchs_id_is_one(world, monkeypatch, call):
    run_as(world, monkeypatch, "watcher")
    assert decide(world, STOP, call)[0] == "deny" and hook._watch_names(STOP, call) == frozenset()


PROPOSE = hook.APP_PREFIX + "settings_propose"


def test_a_change_to_one_watch_can_be_proposed(world, monkeypatch):
    run_as(world, monkeypatch, "watcher")
    call = {"values": {"finished": False}, "item": "w0a1b2c3d"}
    assert decide(world, PROPOSE, call) == ("allow", "")
    before(monkeypatch)
    assert decide(world, PROPOSE, call)[0] == "deny", "or this shows nothing"


def test_a_word_a_time_or_a_place_can_be_proposed(world, monkeypatch):
    """`values` is text, as TEXT_ARGS always said: a menu's word, one level down, was
    judged as a file in the agent's folder. File agent's "How far it looks" too."""
    run_as(world, monkeypatch, "watcher")
    calls = [{"values": v, **more} for more in ({}, {"item": "w0a1b2c3d"}) for v in (
        {"phoneText": "what"}, {"quiet": ["23:00", "07:00"]}, {"depth": "names"}, {"neverTouch": ["~/.ssh", "/etc"]},
        {"path": "x"}, {})]
    for call in calls:
        assert decide(world, PROPOSE, call) == ("allow", ""), call
    before(monkeypatch)
    assert {decide(world, PROPOSE, c)[0] for c in calls} == {"allow", "deny"}, "or this shows nothing"


@pytest.mark.parametrize("call", [
    {}, {"item": "w0a1b2c3d"}, {"values": {"a": "x"}, "x": "y"}, {"values": {"a": "x"}, "item": "w0a1b2c3d", "path": "y"},
    {"values": ["x"]}, {"values": "x"}, {"values": None}, {"Values": {"a": "x"}}, {"values": {"a": "x"}, "Item": "w0a1b2c3d"},
    {"values": {"a": "x"}, "file_path": 7}], ids=str)
def test_any_other_call_of_it_is_judged_whole_as_before(world, monkeypatch, call):
    run_as(world, monkeypatch, "watcher")
    assert hook._watch_names(PROPOSE, call) == frozenset()
    now = decide(world, PROPOSE, call)
    before(monkeypatch)
    assert now == decide(world, PROPOSE, call)


@pytest.mark.parametrize("item", ["w0a1b2c3d\n", "w0a1b2c3de", "../w0a1b2c3d", ["w0a1b2c3d"], "build", "~/x/.ssh/id"], ids=str)
def test_an_item_that_is_no_watchs_id_is_a_place(world, monkeypatch, item):
    run_as(world, monkeypatch, "watcher")
    assert hook._watch_names(PROPOSE, {"values": {}, "item": item}) == frozenset()
    assert decide(world, PROPOSE, {"values": {"finished": False}, "item": item})[0] == "deny"


def test_the_daemon_takes_only_this_agents_own_watch(world, monkeypatch):
    """Another agent's is answered as one that never was."""
    from app2help import fp
    mine = appsettings.add_item("watcher", "file", {"path": "/tmp/a"}, "=person")[0]["id"]
    other = "w12345678"
    real = appsettings.items
    theirs = real("watcher")
    monkeypatch.setattr(appsettings, "items", lambda a: type(theirs)(items=[{**theirs.items[0], "id": other}])
                        if a == "helper" else real(a))
    assert appsettings.items("helper").items[0]["id"] == other
    finger = fp(world, "watcher")
    propose = lambda item: appsettings.propose("watcher", finger, {"finished": False}, item)  # noqa: E731
    assert propose(mine)["ok"]
    assert propose(other) == propose("w00000000") and propose(other)["code"] == "no-item"


def test_no_other_tool_is_judged_differently(world, monkeypatch):
    run_as(world, monkeypatch, "watcher")
    tools = [*(hook.APP_PREFIX + t for t in sorted(hook.APP_TOOLS) if t not in ("watch_add", "watch_stop", "settings_propose")),
             hook.CREW_PREFIX + "ask_agent", hook.CREW_PREFIX + "notes_write", "Read", "Write", "Edit", "Bash", "Glob",
             "WebFetch", "Skill", "mcp__other__watch_add", "watch_add", "watch_stop", ADD + "x", ADD.upper()]
    values = ["build", "w0a1b2c3d", *ODD]
    calls = [(t, c) for t in tools for v in values
             for c in ({"kind": "session", "which": v}, {"id": v}, {"kind": "window", "says_finished": [v]})]

    def every():
        out = []
        for t, call in calls:
            try:
                out.append(hook._places(t, call))
            except hook._Unjudged as e:
                out.append(str(e))
        return out + [decide(world, t, c) for t, c in calls[::7]]
    now = every()
    before(monkeypatch)
    assert now == every()


def test_the_hook_and_the_daemon_mean_the_same_words():
    schema = apptools._tools["watch_add"][1]["inputSchema"]["properties"]
    assert set(schema) == {"kind", "which", *hook._WATCH_WORDS}
    assert {*hook._WATCH_KINDS, "file"} == set(appsettings.KINDS) == set(schema["kind"]["enum"])
    assert hook._WATCH_ID.pattern == appsettings._ITEM.pattern


#: A name that is nowhere but in the call and in files that must not be touched.
TOKEN = "zq7-plain-name"


@pytest.mark.parametrize("kind", hook._WATCH_KINDS)
def test_the_daemon_reaches_no_file_by_these_words(world, monkeypatch, kind):
    """Files of that name lie where a relative path would lead. Every open, listing
    and look the daemon does, and every command it runs, is seen: none has the word."""
    w = world
    for folder in (w.home, w.here, w.data, w.home / "Projects", os.getcwd()):
        (type(w.home)(folder) / TOKEN).write_text("SECRET-TEXT")
    claude(w, title="Fix the build")
    w.run.clients = [window("Fix the build")]
    seen, on = [], [True]

    def hooked(event, args):
        if on[0] and event in ("open", "os.listdir", "os.scandir", "glob.glob", "subprocess.Popen", "sqlite3.connect"):
            seen.append(repr(args))
    sys.addaudithook(hooked)
    for name in ("stat", "lstat", "readlink", "open", "access"):
        real = getattr(os, name)
        monkeypatch.setattr(os, name, lambda *a, _real=real, **k: (seen.append(repr(a)), _real(*a, **k))[1])
    try:
        for call in ({"which": TOKEN}, {"which": "Fix the build", **{k: [TOKEN] for k in hook._WATCH_WORDS}}):
            answer = w.engine.add("watcher", {"kind": kind, **call}, "=person")
            w.clock.t += 31
            w.engine.poll()
            assert "SECRET-TEXT" not in str(answer)
    finally:
        on[0] = False
    assert seen, "or nothing was seen at all"
    assert not [s for s in seen if TOKEN in s]
    assert not [c for c in w.run.calls if TOKEN in str(c)]


def test_the_only_command_given_a_name_is_systemctl_with_a_units(world):
    w = world
    w.engine.add("watcher", {"kind": "program", "which": "zq7.service"}, "=person")
    assert [c[0][-1] for c in w.run.calls if "zq7" in str(c)] == ["zq7.service"]
    w.run.calls.clear()
    for odd in ("--now.service", "a b.service", "zq7;x.service"):
        w.engine.add("watcher", {"kind": "program", "which": odd}, "=person")
    assert all(c[0][-2] == "--" for c in w.run.calls)


_ = (appwatch, approve, ready)
