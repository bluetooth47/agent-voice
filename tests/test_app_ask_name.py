"""An application agent with excluded paths asking another by its id.

`ask_app`'s `to` was judged as a place: `file-agent` is then a name inside the
agent's own working folder, which is Agent Voice's and excluded, and every ask was
refused (found in a real turn, 2026-12-28). It is a name now, and only when it is
exactly an agent's id: anything else is judged as it was."""
from __future__ import annotations

import pytest

import appasks
import permission_hook as hook
import runtime
from app2help import approve, ask, hold_everything, make, put
from test_app_asks import ASKER, TARGET, Asking  # noqa: F401
from test_app_asks import ask as asking  # noqa: F401
from test_collab import agents, crew  # noqa: F401
from test_app_rules_held import run_as

TOOL = hook.APP_PREFIX + "ask_app"
ODD = ("../file-agent", "./file-agent", "file-agent/", "a/b", "/etc/passwd", "~", "~/.ssh/id_rsa", "~root", ".", "..",
       ".ssh", "File-agent", "file agent", "file-agent\n", "file-agent\x00", " file-agent", "-file", "notes.txt", "file_agent", "ﬁle",
       "file:/etc/passwd", "x" * 49, "x" * 5000, ["file-agent"], [["file-agent"]], {"to": "file-agent"}, {"id": "file-agent"})


@pytest.fixture
def world(tmp_path, monkeypatch):
    w = make(tmp_path, monkeypatch)
    hold_everything(monkeypatch)
    monkeypatch.setattr(runtime, "kernel_refusal", lambda: "")
    # Where Agent Voice runs it: its own runtime folder, which is excluded.
    here = hook.RUNTIME_DIR / "app-agents" / ASKER
    here.mkdir(parents=True, exist_ok=True)
    monkeypatch.chdir(here)
    w.here = str(here)
    put(w, ASKER, excludedPaths={})
    put(w, TARGET)
    for a in (ASKER, TARGET):
        assert ask(w, a, "start")["ok"]
        approve(w, a)
    return w


def decide(w, tool, tool_input):
    return hook.decide(tool, tool_input, "s", w.here)


@pytest.mark.parametrize("caller", ["=person", "theo"])
def test_an_agent_with_excluded_paths_can_ask_another(world, monkeypatch, caller):
    """Mutation: NAME_ARGS empty."""
    run_as(world, monkeypatch, ASKER, caller)
    call = {"to": TARGET, "question": "where is /etc/passwd", "context": "~/.ssh/id_rsa"}
    assert decide(world, TOOL, call) == ("allow", "")
    monkeypatch.setattr(hook, "NAME_ARGS", {})
    got = decide(world, TOOL, call)
    assert got[0] == "deny" and "excluded" in got[1], "or this shows nothing"


@pytest.mark.parametrize("odd", ODD, ids=lambda o: ascii(o)[:24])
def test_anything_but_an_id_is_judged_as_before(world, monkeypatch, odd):
    """A place outside every excluded one passes here as it always did, and the
    daemon refuses it: the test after next. Mutation: the pattern dropped, matched
    with `match`, or the depth."""
    run_as(world, monkeypatch, ASKER)
    call = {"to": odd, "question": "q"}
    now = decide(world, TOOL, call)
    monkeypatch.setattr(hook, "NAME_ARGS", {})
    assert now == decide(world, TOOL, call)
    outside = isinstance(odd, str) and (odd in ("/etc/passwd", "~", "~root") or len(odd) > hook._PLACE_MAX)
    assert now[0] == ("allow" if outside else "deny"), now


def test_an_id_anywhere_else_in_the_call_is_still_a_place(world, monkeypatch):
    run_as(world, monkeypatch, ASKER)
    for call in ({"to": TARGET, "path": TARGET}, {"to": TARGET, "more": {"to": "x"}}, {"to": TARGET, "into": "x"}):
        assert decide(world, TOOL, call)[0] == "deny", call


@pytest.mark.parametrize("to", ["", None, 7, *ODD, "watcher", "main", "sora", ASKER], ids=lambda o: ascii(o)[:24])
def test_the_daemon_still_takes_only_one_it_may_ask(asking, to):  # noqa: F811
    """Whatever the hook lets by."""
    d = asking
    assert appasks
    with Asking(d) as a:
        ok, text = a(to=to)
    assert not ok, text
    if to in ("watcher", "main", "sora", ASKER):
        assert "may ask only" in text, "for what its manifest names, not for something else"
    assert not d.built, "nobody was started"


def test_a_name_is_what_an_agents_id_is():
    assert hook._AGENT_NAME.pattern == runtime._AGENT_ID.pattern
    assert hook._AGENT_NAME.flags == runtime._AGENT_ID.flags


def test_no_other_tool_is_judged_differently(world, monkeypatch):
    run_as(world, monkeypatch, ASKER)
    tools = [*(hook.APP_PREFIX + t for t in sorted(hook.APP_TOOLS) if t != "ask_app"), hook.CREW_PREFIX + "ask_agent",
             hook.CREW_PREFIX + "notes_write", hook.DESKTOP_PREFIX + "open", "Read", "Write", "Edit", "Bash", "WebFetch",
             "Skill", "mcp__other__ask_app", "ask_app", TOOL + "x"]
    values = [TARGET, *ODD, "", None, 7]
    calls = [(t, {key: v, "question": "q"}) for t in tools for v in values for key in ("to", "path", "words")]

    def every():
        out = []
        for t, call in calls:
            try:
                out.append(hook._places(t, call))
            except hook._Unjudged as e:
                out.append(str(e))
        return out + [decide(world, t, {"to": v}) for t in tools for v in (TARGET, "../x", ["y"])]
    now = every()
    monkeypatch.setattr(hook, "NAME_ARGS", {})
    assert now == every()
