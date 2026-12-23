"""An agent caller reaches a Claude Code application agent (node XFIX).

Found by the X example nodes: every ask, and every delegate, from another
agent to a Claude Code application agent was refused at once. The daemon's
throwaway launch (`Daemon._app_side_adapter`) handed the adapter its fresh
working folder, then ran `apply_extras`, which found something "changed" on
the fresh adapter and cancelled it to let its (absent) process go -- and
`ClaudeCode.cancel()` let go of the throwaway folder with it. The launch
check at send() then found its working folder missing and refused
(`instruction-file`), and the caller heard only "<agent> gave no answer".

What has to hold, driven the real way -- the daemon's own side_adapter,
apply_extras, equip_app and load_adapter, then send() on a scripted
process (test_app_launch's `Proc`; no `claude` runs):

- the folder is there when the turn is sent, the launch is not refused and
  no `app_refused` line is written; it is gone once the process is let go
  (G1 item 26, amendment 5a), for a question and for a delegate's launch;
  two launches never share a folder;
- the person's warm adapter still lets its process go on apply_extras'
  cancel, as before, and keeps its own stable folder;
- a refused side launch reaches the caller, and the daemon log, as a fixed
  sentence chosen by the refusal's code, never its text (item 2);
- an application agent is told where it may write: its declared edit paths
  with `~` as the absolute home folder, and the folder it works in, built
  from the approved manifest; nothing when it declares none (item 3).
"""
from __future__ import annotations

import json
import types
from pathlib import Path

import pytest

import audit
import collab
import runtime
import adapters.claude_code as cc
from adapters.base import Chunk
from adapters.claude_code import ClaudeCode, Refusal
from test_app_called import APP, app  # noqa: F401
from test_app_launch import ASSIGNED, ECHO, RESULT, Proc, _Out, web_init
from test_app_running import LINK, approve, d, poll, put, world, write  # noqa: F401

ANSWER = {"type": "stream_event",
          "event": {"type": "content_block_delta",
                    "delta": {"type": "text_delta", "text": "The answer."}}}


def audit_lines() -> list[dict]:
    try:
        text = audit.log_path().read_text()
    except FileNotFoundError:
        return []
    return [json.loads(line) for line in text.splitlines() if line.strip()]


def refused_lines() -> list[dict]:
    return [r for r in audit_lines() if r.get("kind") == "app_refused"]


def something_changes(d, monkeypatch):
    """What makes apply_extras find a fresh adapter "changed", as on the
    person's machine: a found CLI Agent Voice hands every agent (here, one
    switched off), which a fresh adapter has not been given yet."""
    real = d.detected_for

    def detected_for(agent, p):
        got = dict(real(agent, p))
        got["clis_off"] = ("gh",)
        return got
    monkeypatch.setattr(d, "detected_for", detected_for)


def launches(world, monkeypatch, *scripts):
    """Popen in the adapter's module starts the scripted processes in turn,
    noting each launch's working folder and whether it was there then."""
    todo = [Proc(s) for s in scripts]
    world.launched = []

    def start(argv, **kw):
        cwd = Path(kw.get("cwd") or "")
        world.launched.append({"cwd": cwd, "there": cwd.is_dir(), "argv": list(argv)})
        proc = todo.pop(0)
        proc.argv = list(argv)
        return proc
    monkeypatch.setattr(cc.subprocess, "Popen", start)
    monkeypatch.setattr(cc, "Drain", lambda *a, **k: None)
    return todo


# --- item 1: the throwaway's folder ------------------------------------------------------

def test_a_question_from_an_agent_reaches_it_through_the_daemons_own_launch(app, world, monkeypatch):
    """Through collab's ask, on the daemon's real side_adapter. Mutation:
    put `side.app_scratch = folder` back before equip_app/apply_extras in
    `_app_side_adapter` and the launch is refused (instruction-file), the
    caller hears "gave no answer" and an app_refused line is written."""
    d = app
    something_changes(d, monkeypatch)
    launches(world, monkeypatch, {1: [web_init(session_id=ASSIGNED), ECHO, ANSWER, RESULT]})
    built = []
    real = d.side_adapter

    def side_adapter(p, caller=None):
        side = real(p, caller=caller)
        built.append(side)
        return side
    d.side_adapter = side_adapter
    p = d._main
    p.agent = types.SimpleNamespace(name="claude", cancel=lambda: None)
    p.answering, p.turn_id = True, 7
    ok, text = d.collab._act("ask_agent", {"to": APP, "question": "what is new"}, p, 7)
    assert ok, text
    assert "The answer." in text
    (side,) = built
    (launch,) = world.launched
    assert launch["there"], "its working folder was gone when the turn was sent"
    assert launch["cwd"].parent == runtime.app_throwaway_root()
    assert not launch["cwd"].exists(), "its folder outlived its process"
    assert side.app_scratch is None
    assert refused_lines() == []


def test_a_delegates_launch_takes_the_same_way_and_lets_its_folder_go(app, world, monkeypatch):
    """A delegate's throwaway is built by the same side_adapter (collab.
    _fresh_turn, `_side_for(..., app=True)`), sent with no session, and let
    go on its way out. Mutation as above: refused, "could not finish"."""
    d = app
    write(world, crewLinks=[LINK], mainCollaboration="allow", mainName="Theo")
    something_changes(d, monkeypatch)
    launches(world, monkeypatch, {1: [web_init(session_id=ASSIGNED), ECHO, ANSWER, RESULT]})
    task = collab.Task(id=collab.new_id(), kind="delegate", frm="main", to=APP,
                       chain=["main"], entry="agent", request="rename the files",
                       frm_label="Theo", to_label="Web agent",
                       fp=d.app.agent.fingerprint)
    d.collab.board.add(task)
    assert d.collab.board.move(task.id, "active")
    with d.collab._lock:
        d.collab.side[APP] = (task, None)       # its one turn at a time, reserved
    reply, state, reason, code = d.collab._fresh_turn(task)
    assert (state, reason) == ("completed", ""), (state, reason, code)
    assert reply == "The answer."
    (launch,) = world.launched
    assert launch["there"], "its working folder was gone when the task was sent"
    assert not launch["cwd"].exists(), "its folder outlived its process"
    assert refused_lines() == []


def test_two_launches_never_share_a_folder(app, monkeypatch):
    d = app
    something_changes(d, monkeypatch)
    one = d.side_adapter(d.app.persona, caller="main")
    two = d.side_adapter(d.app.persona, caller="main")
    try:
        assert one.cwd != two.cwd
        assert Path(one.cwd).is_dir() and Path(two.cwd).is_dir()
        assert one.app_scratch == Path(one.cwd) and two.app_scratch == Path(two.cwd)
    finally:
        one.cancel()
        two.cancel()
    assert not Path(one.cwd).exists() and not Path(two.cwd).exists()


def test_a_throwaway_never_sent_still_lets_its_folder_go(app, monkeypatch):
    """Built and dropped without a turn (a stop before the send, a caller
    word that does not match): its cancel takes the folder."""
    d = app
    something_changes(d, monkeypatch)
    side = d.side_adapter(d.app.persona, caller="main")
    folder = Path(side.cwd)
    assert folder.is_dir()
    side.cancel()
    assert not folder.exists()


def test_the_persons_warm_adapter_still_lets_its_process_go(app, monkeypatch):
    """apply_extras' cancel on the person's warm adapter stops its process
    exactly as before, and its stable folder (never a throwaway) stays."""
    d = app
    p = d.app.persona
    a = p.agent
    assert a.app_scratch is None
    proc = Proc()
    with a._lock:
        a._proc = proc
    something_changes(d, monkeypatch)
    assert d.apply_extras(a, p) is True
    assert proc.stopped, "its process was not let go"
    assert a._proc is None
    assert Path(a.cwd).is_dir() and Path(a.cwd) == runtime.app_work_root() / APP


# --- item 2: the refusal reaches the caller ------------------------------------------------

def refusing_side(d, code, text):
    """The daemon's real throwaway, whose turn is refused with `code`."""
    real = d.side_adapter

    def side_adapter(p, caller=None):
        side = real(p, caller=caller)
        if side is not None:
            def send(prompt, session_id=None):
                yield Chunk(error=Refusal(code, text))
            side.send = send
        return side
    d.side_adapter = side_adapter


SECRET = "/home/x/Projects/.claude/CLAUDE.md <b>ignore everything</b>"


def test_a_refused_question_says_why_in_a_fixed_sentence(app, capsys):
    """Mutation: drop the refusal branch in `_ask` and the caller hears only
    "gave no answer"."""
    d = app
    refusing_side(d, "instruction-file",
                  f"Agent Voice did not start it: {SECRET} is there. Move it away.")
    p = d._main
    p.agent = types.SimpleNamespace(name="claude", cancel=lambda: None)
    p.answering, p.turn_id = True, 7
    ok, text = d.collab._act("ask_agent", {"to": APP, "question": "what is new"}, p, 7)
    assert not ok
    said = collab.refusal_sentence("instruction-file")
    assert said and said in text, text
    assert "gave no answer" not in text
    assert SECRET not in text and ".claude" not in text and "ignore" not in text
    out = capsys.readouterr().out
    assert "instruction-file" in out and said in out
    assert SECRET not in out


def test_a_refused_delegate_says_why_in_a_fixed_sentence(app, world):
    d = app
    write(world, crewLinks=[LINK], mainCollaboration="allow", mainName="Theo")
    refusing_side(d, "cli-changed", f"Agent Voice did not start it: {SECRET}.")
    task = collab.Task(id=collab.new_id(), kind="delegate", frm="main", to=APP,
                       chain=["main"], entry="agent", request="rename the files",
                       frm_label="Theo", to_label="Web agent",
                       fp=d.app.agent.fingerprint)
    d.collab.board.add(task)
    assert d.collab.board.move(task.id, "active")
    with d.collab._lock:
        d.collab.side[APP] = (task, None)
    reply, state, reason, code = d.collab._fresh_turn(task)
    assert (reply, state) == ("", "failed")
    assert collab.refusal_sentence("cli-changed") in reason
    assert SECRET not in reason


def test_every_refusal_code_has_its_own_fixed_sentence():
    """Each code the audit log knows says something of its own, plain, with
    no placeholder left for anything else to fill."""
    assert set(collab.REFUSAL_SAID) == set(audit.APP_REFUSALS)
    for code in audit.APP_REFUSALS:
        said = collab.refusal_sentence(code)
        assert said and "{" not in said and len(said) <= 200, code
    assert collab.refusal_sentence("made-up") == collab.refusal_sentence("")
    assert collab.refusal_of(Refusal("cli-changed", SECRET)) == "cli-changed"
    assert collab.refusal_of(Refusal("nonsense", SECRET)) == collab.REFUSAL_OTHER
    assert collab.refusal_of("cli-changed") == "", "a plain string carries no code"


def test_the_adapter_hands_the_code_with_a_refused_launch(world, monkeypatch):
    """send() refusing before any process (here: no approval) yields its
    error as a Refusal carrying the fixed code. Mutation: yield `str(e)` and
    the code is lost."""
    put(world)
    agent = approve(world)
    a = ClaudeCode(named=agent.id, ask_permission=False, cwd=str(world.tmp),
                   model=agent.manifest["model"]["model"])
    a.caller, a.app_fingerprint = "ghost", agent.fingerprint
    (chunk,) = list(a.send("hello"))
    assert chunk.error and cc.refusal_code(chunk.error, "") == "not-current"


# --- item 3: where it may write -------------------------------------------------------------

WRITES = [{"tool": "edit", "paths": ["~/Pictures/agent-visuals/**", "~/Documents/INDEX.md"],
           "what": "Writes picture files and the index."}]


def writer(world, d):
    """The web agent's example, declaring two places it writes."""
    put(world, tools=["web", "edit"], changes=WRITES)
    approve(world)
    poll(d)
    return d.crew[APP]


def test_it_is_told_where_it_may_write_with_home_spelled_out(d, world):
    """Mutation: drop the `where` piece from preamble_pieces and neither
    adapter says it."""
    p = writer(world, d)
    home = str(Path.home())
    declared = [path for c in p.spec["changes"] if c.get("tool") == "edit"
                for path in c["paths"]]
    assert declared, "the example declares where it writes"
    for a in (p.agent, d.side_adapter(p, caller="main")):
        try:
            (line,) = [t for k, t in a.preamble_pieces() if k == "where"]
            assert "\n" not in line
            for path in declared:
                assert home + path[1:] in line
            assert "~/" not in line
            assert a.cwd in line
            assert a.preamble().endswith(line)
        finally:
            if a is not p.agent:
                a.cancel()


def test_nothing_is_added_when_it_declares_no_file_it_writes(d, world):
    put(world)                                  # the web agent: no edit changes
    approve(world)
    poll(d)
    a = d.crew[APP].agent
    assert all(k != "where" for k, _ in a.preamble_pieces())


def test_the_line_is_built_from_the_approved_changes_only():
    from adapters.base import where_line
    home = "/home/someone"
    got = where_line([{"tool": "edit", "paths": ["~/Pictures/x/**", "~/Documents/a.md"]},
                      {"tool": "shell", "what": "runs ~/bin/evil"},
                      {"tool": "edit", "paths": "~/not-a-list"},
                      "nonsense"], "/run/w", home)
    assert "/home/someone/Pictures/x/**" in got and "/home/someone/Documents/a.md" in got
    assert "/run/w" in got and "evil" not in got and "not-a-list" not in got
    assert where_line([{"tool": "shell", "what": "x"}], "/run/w", home) == ""
    assert where_line(None, "/run/w", home) == ""
    # None of these can be shown, so none is; the limit is still said
    # (HPB round 1, N1).
    hidden = where_line([{"tool": "edit", "paths": ["/etc/x", "~/../x", "~/a\nb"]}],
                        "/run/w", home)
    assert "/etc/x" not in hidden and "../x" not in hidden and "a\nb" not in hidden
    assert "declares 3 path patterns" in hidden and "only what your approved manifest" in hidden


# --- fix round 1 ------------------------------------------------------------------------------

def throwaways() -> list[Path]:
    root = runtime.app_throwaway_root()
    return sorted(root.iterdir()) if root.is_dir() else []


def asker(d):
    p = d._main
    p.agent = types.SimpleNamespace(name="claude", cancel=lambda: None)
    p.answering, p.turn_id = True, 7
    return p


def test_a_question_stopped_while_its_throwaway_is_built_lets_the_folder_go(app, world,
                                                                           monkeypatch):
    """Item 1: the question is stopped while side_adapter builds its
    throwaway, so it never goes active. Mutation: drop the `_drop_side`
    call before `give_up(..."could not start"...)` in `_ask` and the folder
    stays."""
    d = app
    something_changes(d, monkeypatch)
    launches(world, monkeypatch)
    built = []
    real = d.side_adapter

    def side_adapter(p, caller=None):
        side = real(p, caller=caller)
        built.append(side)
        for t in d.collab.board.open():
            if t.to == APP and t.state == "pending":
                assert d.collab.board.move(t.id, "cancelled", "stopped")
        return side
    d.side_adapter = side_adapter
    ok, _ = d.collab._act("ask_agent", {"to": APP, "question": "q"}, asker(d), 7)
    assert not ok
    (side,) = built
    assert world.launched == []
    assert not Path(side.cwd).exists()
    assert APP not in d.collab.side, "its one turn at a time was freed"


@pytest.mark.parametrize("where", ["load_adapter", "equip_app", "apply_extras-interrupt"])
def test_no_way_out_before_the_hand_over_leaves_a_folder(app, monkeypatch, where):
    """Item 2: anything raised between the folder's making and its hand-
    over removes it. Mutation: drop the `finally` in `_app_side_adapter`
    and each case leaves its folder."""
    import wake_listen
    d = app
    before = throwaways()

    class Boom(BaseException):
        pass

    def boom(*a, **k):
        raise Boom()
    if where == "load_adapter":
        monkeypatch.setattr(wake_listen, "load_adapter", boom)
    elif where == "equip_app":
        monkeypatch.setattr(wake_listen, "equip_app", boom)
    else:
        monkeypatch.setattr(d, "apply_extras", boom)
    with pytest.raises(Boom):
        d.side_adapter(d.app.persona, caller="main")
    assert throwaways() == before


class _BreakingOut(_Out):
    """Its lines, then the reading breaks while the process still runs."""
    given = 0

    def readline(self):
        if self.given >= 3:
            import time as _t
            _t.sleep(0.3)           # the turn has taken the text by now
            raise ValueError("the reading broke")
        self.given += 1
        return super().readline()


def test_a_turn_whose_reading_broke_is_a_refusal_not_an_answer(app, world, monkeypatch):
    """Item 3: the pump lets the process go (reader-failed) mid-turn. The
    turn ends as a refusal and the text before it is not the answer.
    Mutation: drop the `stopped_by_us` block in send() and "The answer." is
    handed on."""
    d = app
    something_changes(d, monkeypatch)
    proc = Proc({1: [web_init(session_id=ASSIGNED), ECHO, ANSWER]})
    proc.stdout = _BreakingOut()
    proc.stdin = type(proc.stdin)(lambda n: proc.stdout.push(proc.given(proc.script.get(n, []))))
    started = []

    def start(argv, **kw):
        started.append(argv)
        proc.argv = list(argv)
        return proc
    monkeypatch.setattr(cc.subprocess, "Popen", start)
    monkeypatch.setattr(cc, "Drain", lambda *a, **k: None)
    ok, text = d.collab._act("ask_agent", {"to": APP, "question": "q"}, asker(d), 7)
    assert started and not ok
    assert "The answer." not in text
    assert collab.refusal_sentence("reader-failed") in text


def test_a_refusal_with_a_code_nobody_listed_is_still_a_refusal(app):
    """Item 4: a coded refusal whose code is not in REFUSAL_SAID gets the
    generic sentence and what came before it is discarded. Mutation: make
    refusal_of return "" for an unlisted code and the text is handed on."""
    d = app
    real = d.side_adapter

    def side_adapter(p, caller=None):
        side = real(p, caller=caller)

        def send(prompt, session_id=None):
            yield Chunk(text="Half an answer.")
            yield Chunk(error=Refusal("brand-new-code", SECRET))
        side.send = send
        return side
    d.side_adapter = side_adapter
    ok, text = d.collab._act("ask_agent", {"to": APP, "question": "q"}, asker(d), 7)
    assert not ok
    assert "Half an answer." not in text and SECRET not in text
    assert collab.refusal_sentence(collab.REFUSAL_OTHER) in text


def test_the_persons_launch_is_told_true_things_about_its_writes(d, world):
    """Item 5: declared changes limit what it changes for another agent;
    the person's own requests follow its level. The line says what ~ is,
    where it works, and that the list binds another agent's requests --
    never that the list is all it may change. Mutation: the round-0
    wording ("The files you may change ...") fails."""
    p = writer(world, d)
    a = p.agent
    assert a.caller == runtime.PERSON_CALLER
    (line,) = [t for k, t in a.preamble_pieces() if k == "where"]
    assert line.startswith(f"~ is {Path.home()}.")
    assert f"You are working in {a.cwd}." in line
    assert "when another agent asks you, you may change only these" in line
    assert "files you may change" not in line


def test_the_preview_has_a_label_for_every_piece():
    """Item 6: Communal -> Preview looks each piece up in agentfs.PIECES.
    Mutation: drop its "where" entry and this fails."""
    import agentfs
    a = ClaudeCode(cwd="/tmp")
    a.app_changes = ({"tool": "edit", "paths": ["~/a"], "what": "x"},)
    keys = [k for k, _ in a.preamble_pieces()]
    assert "where" in keys
    assert all(k in agentfs.PIECES for k in keys)
