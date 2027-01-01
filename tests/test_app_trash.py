"""A revoked or removed application agent's folder goes to the trash, and no
agent reaches the trash (G1, the person's follow-up of 2026-12-21).

What has to hold:

- a revoke that drops an approval (and so a remove) moves the agent's own
  folder in the agents' folders, its notes, into AGENTS_DIR/.trash/<id>-<
  YYYY-MM-DDTHHMMSS>/ by a rename: whole, the same inode, nothing deleted;
- a name taken already gets the next `-N`, and what had the name is left
  alone;
- a move that cannot be made (the trash a link, another filesystem, no
  renameat2) leaves the folder where it is, says why, and approving the id
  again is refused as a leftover, as before; a link under the id is never
  followed or moved;
- approved again after a move, the agent starts with no folder at all;
- every agent -- the main one, a voice agent, the person's application
  agent and one another agent asked -- at every level is refused, never
  asked, any read, write, listing or search of the trash: by each file
  tool, by Glob and Grep rooted in it or above it whenever the search would
  reach a file in it (its glob and type applied), and by a shell command
  naming it; a search above it that would reach nothing in it is not;
- a Trusted voice agent's other reads are allowed, unjudged, as before.

Scratch homes, settings and manifests; no agent program runs.
"""
from __future__ import annotations

import errno
import io
import os

import pytest

import appagents
import permission_hook as hook
import runtime
from test_permission_hook_app_changes import (  # noqa: F401  (fixtures)
    approve, argv, asked, theo, visualizer, world, write)


#: What is behind the refusal of both tools by name.
pytestmark = pytest.mark.usefixtures("searches_judged")

LEVELS = ("ask", "edits", "trusted")
STAMP = "2026-12-21T101500"
WHO = ("main", "theo", "app-person", "app-caller")


@pytest.fixture
def agents(world, monkeypatch):
    """The agents' folders under the world's home, where every spelling of
    them a command can use leads; the trash holding one removed agent's
    notes."""
    import paths
    data = world.home / ".local" / "share" / "agentvoice"
    d = data / "agents"
    (d / ".trash" / "web-agent-2026-12-20T090000" / "notes").mkdir(parents=True)
    (d / ".trash" / "web-agent-2026-12-20T090000" / "notes" / "plan.md").write_text("old notes")
    monkeypatch.setenv("XDG_DATA_HOME", str(world.home / ".local" / "share"))
    monkeypatch.setattr(paths, "AGENTS_DIR", d)
    monkeypatch.setattr(hook, "AGENTS_DIR", d)
    monkeypatch.setattr(hook, "DATA_DIR", data)
    return d


def as_who(world, monkeypatch, who: str, level: str) -> None:
    if who == "main":
        write(world, permissions={"claude": level})
        argv(monkeypatch, "claude")
    elif who == "theo":
        theo(world, level=level)
        argv(monkeypatch, "claude", "theo")
    elif who == "app-person":
        visualizer(world, monkeypatch, caller="=person", level=level,
                   tools=("read", "edit", "shell"))
    else:
        visualizer(world, monkeypatch, caller="theo", level=level,
                   tools=("read", "edit", "shell"))
        theo(world, level=level)


def calls(agents) -> dict:
    """One call per tool and per way of naming the trash."""
    t = agents / ".trash"
    f = str(t / "web-agent-2026-12-20T090000" / "notes" / "plan.md")
    return {
        "Read": ("Read", {"file_path": f}),
        "Write": ("Write", {"file_path": str(t / "x.md"), "content": "x"}),
        "Edit": ("Edit", {"file_path": f, "old_string": "old", "new_string": "new"}),
        "MultiEdit": ("MultiEdit", {"file_path": f, "edits": [{"old_string": "o",
                                                               "new_string": "n"}]}),
        "NotebookRead": ("NotebookRead", {"notebook_path": str(t / "n.ipynb")}),
        "NotebookEdit": ("NotebookEdit", {"notebook_path": str(t / "n.ipynb"),
                                          "new_source": "x"}),
        "Glob in it": ("Glob", {"pattern": "**/*", "path": str(t)}),
        "Glob by its pattern": ("Glob", {"pattern": str(t) + "/**/*.md"}),
        "Grep in it": ("Grep", {"pattern": "notes", "path": str(t)}),
        "Grep by its glob": ("Grep", {"pattern": "notes", "path": str(agents.parent),
                                      "glob": str(t) + "/**"}),
        "Bash by path": ("Bash", {"command": f"cat {f}"}),
        "Bash by ~": ("Bash", {"command": "ls ~/.local/share/agentvoice/agents/.trash"}),
        "Bash by $XDG_DATA_HOME": ("Bash", {"command": 'ls "$XDG_DATA_HOME"/agentvoice/agents/.trash/'}),
        "Bash in two pieces": ("Bash", {"command": "cd ~/.local/share/agentvoice/agents && "
                                                   "cat .trash/*/notes/plan.md"}),
        "Bash trash-list": ("Bash", {"command": "agentvoice agents trash-list"}),
        "Monitor": ("Monitor", {"command": f"tail -f {f}"}),
    }


TOOLS = ("Read", "Write", "Edit", "MultiEdit", "NotebookRead", "NotebookEdit", "Glob in it",
         "Glob by its pattern", "Grep in it", "Grep by its glob", "Bash by path", "Bash by ~",
         "Bash by $XDG_DATA_HOME", "Bash in two pieces", "Bash trash-list", "Monitor")


def refused(d, r) -> bool:
    return d == "deny" and "the agents' trash" in r and "Nothing was run" in r


# --- every agent, every level, every tool ---------------------------------------

@pytest.mark.parametrize("level", LEVELS)
@pytest.mark.parametrize("who", WHO)
@pytest.mark.parametrize("tool", TOOLS)
def test_no_agent_reaches_the_trash_at_any_level(world, agents, monkeypatch, asked,
                                                 who, level, tool):
    """Refused outright, never asked: the main agent, a voice agent, the
    person's application agent and one asked by another agent, Ask through
    Trusted. Mutation: `why = trash_refusal(...)` in decide() made `why =
    ""`, and every cell is allowed or asked instead (a called agent's file
    tools by reach_refusal excepted, which refuses them as another agent's
    folder)."""
    as_who(world, monkeypatch, who, level)
    name, args = calls(agents)[tool]
    d, r = hook.decide(name, args)
    assert refused(d, r), (who, level, tool, d, r)
    assert asked == []


@pytest.mark.parametrize("level", LEVELS)
@pytest.mark.parametrize("who", WHO)
@pytest.mark.parametrize("tool,args", [
    ("Grep", {"pattern": "notes"}),
    ("Grep", {"pattern": "notes", "glob": "*.md"}),
    ("Grep", {"pattern": "notes", "type": "md"}),
    ("Grep", {"pattern": "notes", "glob": "./{anchored}/**/plan.md"}),
    ("Glob", {"pattern": "**/*.md"}),
    ("Glob", {"pattern": "**/plan.md"}),
], ids=["grep", "grep-glob", "grep-type", "grep-anchored-glob", "glob-md", "glob-name"])
@pytest.mark.parametrize("root", ["home", "data", "agents"])
def test_a_search_from_above_that_would_reach_it_is_refused(world, agents, monkeypatch, asked,
                                                            who, level, tool, args, root):
    """A Glob or Grep from the home, the data folder or the agents' folders
    whose listing, its glob and type applied, holds a file in the trash.
    Mutation: in trash_check drop the `_folder_search` call, and every
    one is allowed (or asked)."""
    as_who(world, monkeypatch, who, level)
    path = {"home": world.home, "data": agents.parent, "agents": agents}[root]
    anchored = {"home": ".local", "data": "agents", "agents": ".trash"}[root]
    args = {k: v.replace("{anchored}", anchored) for k, v in args.items()}
    d, r = hook.decide(tool, {**args, "path": str(path)})
    assert refused(d, r), (who, level, tool, args, root, d, r)
    assert asked == []


@pytest.mark.parametrize("tool,args", [
    ("Grep", {"pattern": "notes", "glob": "*.py"}),
    ("Grep", {"pattern": "notes", "type": "py"}),
    ("Grep", {"pattern": "notes", "glob": "Documents/**"}),
    ("Glob", {"pattern": "**/*.py"}),
    ("Glob", {"pattern": "Documents/*.md"}),
], ids=["grep-py", "grep-type-py", "grep-documents", "glob-py", "glob-documents"])
def test_a_search_from_above_that_reaches_nothing_in_it_is_not_refused_for_it(
        world, agents, monkeypatch, asked, tool, args):
    """Judged by what the search would read, not by where it starts: the
    trash holds no .py file and nothing under Documents. Mutation: in
    glob_reach._reader match anything, and these are
    refused."""
    as_who(world, monkeypatch, "theo", "trusted")
    d, r = hook.decide(tool, {**args, "path": str(world.home)})
    assert d == "allow", (tool, args, d, r)


def test_an_empty_or_missing_trash_refuses_no_search_from_above(world, agents, monkeypatch):
    import shutil
    as_who(world, monkeypatch, "theo", "trusted")
    shutil.rmtree(agents / ".trash")
    (agents / ".trash").mkdir()
    assert hook.decide("Grep", {"pattern": "x", "path": str(world.home)})[0] == "allow"
    (agents / ".trash").rmdir()
    assert hook.decide("Grep", {"pattern": "x", "path": str(world.home)})[0] == "allow"


def test_it_is_refused_through_a_link_and_from_a_relative_place(world, agents, monkeypatch,
                                                                 asked):
    as_who(world, monkeypatch, "theo", "trusted")
    link = world.home / "Documents" / "old"
    link.symlink_to(agents / ".trash")
    for args in ({"file_path": str(link / "web-agent-2026-12-20T090000" / "notes" / "plan.md")},
                 {"file_path": "../.trash/web-agent-2026-12-20T090000/notes/plan.md"}):
        d, r = hook.decide("Read", args, cwd=str(agents / "main"))
        assert refused(d, r), (args, d, r)
    d, r = hook.decide("Grep", {"pattern": "x", "path": str(link)})
    assert refused(d, r), r
    assert asked == []


def climb(target) -> str:
    """`~x/../../..../<target>`: Claude Code reads `~x` as a plain relative
    name, which the first `..` cancels; enough `..` reach `/` from anywhere."""
    return "~x/" + "../" * 40 + str(target).lstrip("/")


@pytest.mark.parametrize("level", LEVELS)
@pytest.mark.parametrize("who", WHO)
@pytest.mark.parametrize("case", ["tilde-name-grep", "tilde-name-glob", "backslash-brace-grep",
                                  "backslash-brace-glob", "overlong-path", "tilde-name-read"])
def test_a_call_it_cannot_judge_is_refused(world, agents, monkeypatch, asked, who, level, case):
    """G1 round 1: none of these spells `.trash`, and each reaches it as
    Claude Code reads it (the adversarial suite's controls show it). What
    cannot be judged is refused, never asked. Mutation: in trash_refusal,
    on _Unjudged refuse only when the input's text holds `.trash` (as
    before), and every cell is allowed or asked."""
    as_who(world, monkeypatch, who, level)
    (agents / "theo").mkdir(exist_ok=True)
    name, args = {
        "tilde-name-grep": ("Grep", {"pattern": "old", "path": climb(agents)}),
        "tilde-name-glob": ("Glob", {"pattern": "**/*.md", "path": climb(agents)}),
        "backslash-brace-grep": ("Grep", {"pattern": "old", "path": str(agents),
                                          "glob": "\\.tr{a,}sh/**"}),
        "backslash-brace-glob": ("Glob", {"pattern": "\\.tr{a,}sh/**", "path": str(agents)}),
        "overlong-path": ("Grep", {"pattern": "old",
                                   "path": "/" + "./" * 2100 + str(agents).lstrip("/")}),
        "tilde-name-read": ("Read", {"file_path": climb(agents / ".trash" / "x")}),
    }[case]
    d, r = hook.decide(name, args, cwd=str(agents / "theo"))
    assert d == "deny" and asked == [], (who, level, case, d, r[:300])


def test_a_trusted_voice_agents_other_reads_stay_unjudged(world, agents, monkeypatch, asked):
    """Reads reach a Trusted voice agent's hook only for the trash: the rest
    are allowed as before, unasked -- a credential, another agent's folder,
    the approvals' key included. Mutation: drop the Trusted read return in
    decide(), and the key read is asked."""
    as_who(world, monkeypatch, "theo", "trusted")
    other = agents / "sora"
    other.mkdir()
    (other / "notes.md").write_text("x")
    for args in ({"file_path": str(world.home / ".ssh" / "id_ed25519")},
                 {"file_path": str(other / "notes.md")},
                 {"file_path": str(hook._tool_key())}):
        assert hook.decide("Read", args) == ("allow", ""), args
    assert asked == []


def test_the_hook_and_the_daemon_name_the_same_trash(agents):
    assert hook._trash() == runtime.app_trash_dir()
    assert hook._sweep_lock() == runtime._sweep_lock_path()


# --- the move ---------------------------------------------------------------------

def _setter(world):
    return lambda key, value: write(world, **{key: value}) or ""


@pytest.fixture
def approved(world, agents, monkeypatch):
    """The visualizer approved, with notes in its folder; the clock fixed."""
    visualizer(world, monkeypatch, caller="=person")
    argv(monkeypatch)
    notes = agents / "visualizer" / "notes"
    notes.mkdir(parents=True)
    (notes / "plan.md").write_text("its notes")
    real = runtime.time.strftime
    monkeypatch.setattr(runtime.time, "strftime",
                        lambda fmt, *a: STAMP if fmt == "%Y-%m-%dT%H%M%S" else real(fmt, *a))
    return agents / "visualizer"


def revoke(world):
    out, err = io.StringIO(), io.StringIO()
    code = runtime._revoke("visualizer", out, err, runtime.Config(), _setter(world))
    return code, out.getvalue(), err.getvalue()


def listed():
    return runtime.Config().app_view().listing.get("visualizer")


def test_a_revoke_moves_the_folder_whole(world, agents, approved):
    """Renamed, never copied or deleted: the same inode, every file in it.
    Mutation: drop the trash_app_folder call in _revoke_locked, and the
    folder stays."""
    ino = approved.stat().st_ino
    code, out, err = revoke(world)
    assert code == 0, err
    moved = agents / ".trash" / f"visualizer-{STAMP}"
    assert not approved.exists()
    assert moved.stat().st_ino == ino
    assert (moved / "notes" / "plan.md").read_text() == "its notes"
    assert f".trash/visualizer-{STAMP}" in out
    assert (agents / ".trash" / "web-agent-2026-12-20T090000" / "notes" / "plan.md").exists()


def test_a_taken_name_gets_the_next_number(world, agents, approved):
    """Mutation: in trash_app_folder replace `continue` on FileExistsError
    with a return, and the second move fails."""
    (agents / ".trash" / f"visualizer-{STAMP}").mkdir()
    (agents / ".trash" / f"visualizer-{STAMP}" / "theirs").write_text("kept")
    (agents / ".trash" / f"visualizer-{STAMP}-2").mkdir()
    code, out, err = revoke(world)
    assert code == 0 and err == "", err
    assert (agents / ".trash" / f"visualizer-{STAMP}-3" / "notes" / "plan.md").exists()
    assert (agents / ".trash" / f"visualizer-{STAMP}" / "theirs").read_text() == "kept"
    assert list((agents / ".trash" / f"visualizer-{STAMP}-2").iterdir()) == []


@pytest.mark.parametrize("how", ["trash-is-a-link", "another-filesystem", "no-renameat2"])
def test_a_move_that_fails_leaves_it_says_why_and_keeps_the_refusal(world, agents, approved,
                                                                    monkeypatch, how):
    """The folder stays, the revoke says why (and still revokes), and the
    id cannot be approved again while it is there. Mutation: in
    trash_app_folder, on EXDEV fall back to a copy (shutil.move), and the
    folder is gone."""
    elsewhere = world.tmp / "elsewhere"
    elsewhere.mkdir()
    if how == "trash-is-a-link":
        import shutil
        shutil.rmtree(agents / ".trash")
        (agents / ".trash").symlink_to(elsewhere)
        said = "not a real folder"
    elif how == "another-filesystem":
        def exdev(*a, **k):
            raise OSError(errno.EXDEV, os.strerror(errno.EXDEV))
        monkeypatch.setattr(runtime, "_renameat2", exdev)
        said = "another filesystem"
    else:
        monkeypatch.setattr(runtime, "_renameat2_fn", lambda: None)
        said = "renameat2"
    code, out, err = revoke(world)
    assert code == 0
    assert said in err and "will be refused" in err, err
    assert (approved / "notes" / "plan.md").read_text() == "its notes"
    assert list(elsewhere.iterdir()) == []
    assert listed().problems == [appagents.LEFTOVER_FOLDER.format(id="visualizer")]


def test_a_link_under_its_id_is_neither_followed_nor_moved(world, agents, approved):
    import shutil
    target = world.tmp / "target"
    shutil.move(str(approved), str(target))
    approved.symlink_to(target)
    code, out, err = revoke(world)
    assert code == 0 and err == "", err
    assert approved.is_symlink() and (target / "notes" / "plan.md").exists()
    assert not list((agents / ".trash").glob("visualizer-*"))


def test_approved_again_after_a_move_it_starts_fresh(world, agents, approved, monkeypatch):
    """Revoked, then approved again by the person: no leftover refuses it and
    there is no folder until it makes one. The same after `app remove` and
    the manifest put back."""
    assert revoke(world)[0] == 0
    a = listed()
    assert a.ok and not a.approved, a.problems
    approve(world, "visualizer")
    assert listed().approved and not approved.exists()
    (approved / "notes").mkdir(parents=True)
    out, err = io.StringIO(), io.StringIO()
    assert runtime._remove("visualizer", out, err, runtime.Config(), _setter(world)) == 0, \
        err.getvalue()
    assert (agents / ".trash" / f"visualizer-{STAMP}-2" / "notes").is_dir()
    assert not approved.exists()


def test_the_trash_check_comes_straight_after_the_gate():
    """In decide(), only the gate's own refusal returns before the trash
    check; its sure refusal returns at once, and one it cannot judge after
    the gate's own denials, with only denials between: nothing above either
    can allow or ask. A move below the shell card, the orders' question, a
    grant or the level fails here even where no other test reaches the line
    it moved past. Mutation: put an allow (`if tool_name in NO_EFFECT:
    return "allow", ""`) above the check."""
    import ast
    import inspect
    fn = ast.parse(inspect.getsource(hook.decide)).body[0]
    calls = [n for n in ast.walk(fn) if isinstance(n, ast.Call)
             and getattr(n.func, "id", "") == "trash_check"]
    assert len(calls) == 1
    returns = sorted((n for n in ast.walk(fn) if isinstance(n, ast.Return)),
                     key=lambda n: n.lineno)
    early = [ast.unparse(r) for r in returns if r.lineno < calls[0].lineno]
    assert early == ["return ('deny', SEARCH_SAID)", "return ('deny', odd)", "return ('deny', gate.refusal)"]
    denials = [r for r in returns if "_trash_denial(trash_why)" in ast.unparse(r)]
    assert len(denials) == 2
    between = [ast.unparse(r) for r in returns
               if denials[0].lineno < r.lineno < denials[1].lineno]
    assert between and all(r.startswith(("return _hidden_denial()", "return _not_given_denial(", "return _excluded_denial(",
                                         "return _reach_denial(", "return _ruled_denial(",
                                         "return _store_denial(", "return _looked_denial(",
                                         "return ('deny',"))
                           for r in between), between
    assert hook._trash_denial("x")[0] == "deny"
    for tool in ("folder_list", "index_search"):
        assert hook._looked_denial(hook.APP_PREFIX + tool, {})[0] == "deny"


# --- G1 round 1 -----------------------------------------------------------------------

def _cc_matches(matcher: str, tool: str) -> bool:
    """How Claude Code 2.1.337 matches a hook's matcher: only letters,
    digits, `_` and `|` is a list of exact names; anything else a regex
    searched unanchored."""
    import re
    if re.fullmatch(r"[a-zA-Z0-9_|]+", matcher):
        return tool in matcher.split("|")
    return re.search(matcher, tool) is not None


@pytest.mark.parametrize("browser", [True, False], ids=["with-browser", "no-browser"])
def test_a_trusted_voice_agents_hook_sees_every_read_and_shell_tool(browser):
    """Through the settings the adapter really emits at Trusted, matched as
    Claude Code matches them: the reads, the searches, every tool that runs
    shell text (Monitor too) and every file writer reach the hook, with
    the browser part on and off. Mutation: drop `|Monitor|KillShell|
    KillBash` from TRUSTED_MATCHER, and Monitor runs unhooked."""
    import json
    from adapters.claude_code import ClaudeCode
    a = ClaudeCode(ask_permission=False)
    a.browser_tools = browser
    argv = a._argv("x", None)
    (entry,) = json.loads(argv[argv.index("--settings") + 1])["hooks"]["PreToolUse"]
    m = entry["matcher"]
    for tool in sorted(hook.READ_ONLY | hook.SHELL_TOOLS | hook.PATH_SCOPED):
        assert _cc_matches(m, tool), (tool, m)
    assert _cc_matches(m, "mcp__claude-in-chrome__navigate") is browser


def test_monitor_and_killshell_at_trusted_go_on_as_bash_does(world, agents, monkeypatch,
                                                             asked):
    """Hooked at Trusted now, they are judged as Bash always was there: an
    ordinary one is allowed unasked."""
    as_who(world, monkeypatch, "theo", "trusted")
    assert hook.decide("Monitor", {"command": "tail -f /tmp/x.log"})[0] == "allow"
    assert hook.decide("KillShell", {"shell_id": "bash_1"})[0] == "allow"
    assert asked == []


@pytest.mark.parametrize("who", ["main", "theo", "app-person"])
@pytest.mark.parametrize("cmd,where", [
    ("ls ~/.local/share//agentvoice//agents/.trash/*/notes", "home"),
    ("cat ~/.local/./share/agentvoice/./agents/.trash/*/notes/plan.md", "home"),
    ("cd .local/share/agentvoice/agents && cat .trash/*/notes/plan.md", "home"),
    ("cd .local/share/agentvoice && cat agents//.trash/*/notes/plan.md", "home"),
    ("cat ../.trash/*/notes/plan.md", "theo"),
    ("cat $HOME/.local/share/agentvoice/agents/.trash/x", "home"),
    ("cat ~/.local/sha*/agentvoice/agents/.trash/x", "home"),
    ("cat $SOMEWHERE/.trash/x", "home"),
], ids=["double-slash", "dot-segment", "cd-from-home", "cd-data-double-slash",
        "dotdot-from-an-agents-folder", "home-variable", "wildcard", "unknown-variable"])
def test_a_shell_spelling_of_the_trash_is_refused(world, agents, monkeypatch, asked, who,
                                                  cmd, where):
    """G1 round 1. Mutation: in _trash_command drop the `.trash`-segment
    words (return "" before them), and the relative and expanded spellings
    get through."""
    as_who(world, monkeypatch, who, "trusted")
    (agents / "theo").mkdir(exist_ok=True)
    cwd = str(world.home) if where == "home" else str(agents / "theo")
    d, r = hook.decide("Bash", {"command": cmd}, cwd=cwd)
    assert d == "deny" and asked == [], (cmd, d, r[:200])


def test_a_trash_of_another_programs_is_not_refused(world, agents, monkeypatch, asked):
    as_who(world, monkeypatch, "theo", "trusted")
    (world.home / "p" / ".trash").mkdir(parents=True)
    for cmd in ("ls .trash", "ls ~/p/.trash", "cd ~/p && ls .trash"):
        d, r = hook.decide("Bash", {"command": cmd}, cwd=str(world.home / "p"))
        assert d == "allow", (cmd, r)
    assert hook.decide("Bash", {"command": "cd $PROJECT && ls"})[0] == "allow"


def test_an_absolute_glob_is_judged_with_its_own_glob(world, agents, monkeypatch, asked):
    """G1 round 1: the pattern split at its fixed folder, the rest its
    glob: the trash holds .md files only. Mutation: in glob_starts add
    every rest as "**" (no glob), and the .py search is refused."""
    as_who(world, monkeypatch, "theo", "trusted")
    assert hook.decide("Glob", {"pattern": f"{agents}/**/*.py"})[0] == "allow"
    assert hook.decide("Glob", {"pattern": "**/*.py", "path": str(agents)})[0] == "allow"
    d, r = hook.decide("Glob", {"pattern": f"{agents}/**/*.md"})
    assert refused(d, r), r
    d, r = hook.decide("Glob", {"pattern": f"{agents}/.trash"})
    assert refused(d, r), r


@pytest.mark.parametrize("who,level", [("main", "trusted"), ("app-person", "trusted"),
                                       ("theo", "ask")])
def test_a_glob_through_a_link_in_the_project_is_refused(world, agents, monkeypatch, asked,
                                                         who, level):
    """G1 round 1: `link/.tr*/**` with `link -> AGENTS_DIR`: its fixed part
    resolves above the trash, and is listed from where it resolves.
    Mutation: in glob_starts add each folder as written (not its real
    path), and it is allowed."""
    as_who(world, monkeypatch, who, level)
    proj = world.home / "p"
    proj.mkdir(exist_ok=True)
    (proj / "link").symlink_to(agents)
    d, r = hook.decide("Glob", {"pattern": "link/.tr*/**"}, cwd=str(proj))
    assert d == "deny" and asked == [], (d, r[:200])


def test_a_refused_search_says_to_search_a_narrower_folder(world, agents, monkeypatch):
    as_who(world, monkeypatch, "theo", "trusted")
    d, r = hook.decide("Grep", {"pattern": "x", "path": str(world.home)})
    assert d == "deny" and "search a narrower folder" in r and str(agents / ".trash") in r


@pytest.mark.parametrize("who", WHO)
def test_no_agent_opens_the_sweeps_lock(world, agents, monkeypatch, asked, who):
    """G1 round 1: whoever holds the lock stops the start-up sweep, so no
    agent names it. Mutation: drop the SWEEP_LOCK_NAME test in
    _trash_command and the _is_sweep_lock test in trash_refusal, and both
    are allowed (or asked)."""
    as_who(world, monkeypatch, who, "trusted")
    lock = str(runtime._sweep_lock_path())
    for name, args in (("Bash", {"command": f"flock {lock} sleep 1000"}),
                       ("Read", {"file_path": lock})):
        d, r = hook.decide(name, args)
        assert d == "deny" and "sweep lock" in r, (name, d, r[:200])
    assert asked == []


@pytest.mark.parametrize("then", ["gone", "replaced"])
def test_a_trash_moved_away_during_the_move_puts_the_folder_back(world, agents, approved,
                                                                 monkeypatch, then):
    """G1 round 1: the trash renamed away between its opening and the
    rename would take the folder out of the agents' folders: put back, and
    refused -- whether nothing is at its place now or another folder is.
    Mutation: drop the trash's place comparison after the rename, and with
    another folder at its place the folder is left in the moved-away
    trash."""
    away = world.tmp / "away"
    real = runtime._renameat2
    calls = []

    def moved_first(*a, **k):
        calls.append(a)
        if len(calls) == 1:
            os.rename(agents / ".trash", away)
            if then == "replaced":
                (agents / ".trash").mkdir()
        return real(*a, **k)
    monkeypatch.setattr(runtime, "_renameat2", moved_first)
    name, why = runtime.trash_app_folder("visualizer")
    assert name == "" and "trash was moved away" in why and "put back" in why, why
    assert (approved / "notes" / "plan.md").read_text() == "its notes"
    assert not list(away.glob("visualizer-*"))


def test_a_folder_swapped_in_at_the_last_moment_is_put_back(world, agents, approved,
                                                           monkeypatch):
    """G1 round 1: another folder put at the agent's name between the check
    and the rename is moved instead: put back at its name, and refused.
    Mutation: drop the put-back rename (return the refusal at once), and
    the replacement is left in the trash."""
    real = runtime._renameat2
    calls = []

    def swapped(*a, **k):
        calls.append(a)
        if len(calls) == 1:
            os.rename(approved, world.tmp / "the-real-one")
            (approved).mkdir()
            (approved / "other").write_text("someone else's")
        return real(*a, **k)
    monkeypatch.setattr(runtime, "_renameat2", swapped)
    name, why = runtime.trash_app_folder("visualizer")
    assert name == "" and "not the folder that was checked" in why and "put back" in why, why
    assert (approved / "other").read_text() == "someone else's"
    assert not list((agents / ".trash").glob("visualizer-*"))


# --- G1 round 2: relative wildcards matched where the shell matches them ---------

@pytest.mark.parametrize("who", ["main", "theo", "app-person"])
@pytest.mark.parametrize("cmd,where", [
    ("cat ag*/.trash/*/notes/plan.md", "data"),
    ("cd ag* && cat .trash/*/notes/plan.md", "data"),
    ("cd ~/.local/share/agentvoice && cat ag?nts/.trash/x", "home"),
    ("cd .local/share/agentvoice && cd ag* && ls .trash", "home"),
], ids=["word-from-its-folder", "cd-target", "word-after-cd", "cd-after-cd"])
def test_a_relative_wildcard_is_matched_in_the_shells_folder(world, agents, monkeypatch,
                                                             asked, who, cmd, where, tmp_path):
    """G1 round 2: `ag*/.trash/` from a folder holding `agents` was matched
    in the hook's own folder (which holds no `agents`), so it named nothing
    and got through. Now each folder the shell is in is joined first, then
    the wildcard matched there, for `cd` targets too. Mutation: in
    _shell_expand glob the word alone and join the folder after (the round
    1 order), and these are allowed."""
    as_who(world, monkeypatch, who, "trusted")
    # The hook's own folder holds no `ag*` (G3: an empty folder of the
    # test's own, never whatever folder the suite was started from).
    empty = tmp_path / "hook-cwd"
    empty.mkdir()
    monkeypatch.chdir(empty)
    assert os.listdir(os.getcwd()) == []
    cwd = str(agents.parent) if where == "data" else str(world.home)
    d, r = hook.decide("Bash", {"command": cmd}, cwd=cwd)
    assert d == "deny" and asked == [], (cmd, d, r[:200])


def test_too_many_folders_to_judge_is_refused_not_cut_short(world, agents, monkeypatch, asked):
    """G1 round 2: past 64 folders the command is refused, never judged on
    the first 64 (a dropped one could be the way in): one word matching 70,
    or three `cd`s that each match under 64 but name 79 folders together.
    Ten folders are judged as usual. Mutation: in _trash_command cut the
    `cd` folders to the first 64 again instead of raising (the `cd` chain
    is allowed), or in _shell_expand stop at 64 matches instead of raising
    (the `ls x*/.trash` is allowed)."""
    as_who(world, monkeypatch, "theo", "trusted")
    many = world.home / "many"
    for i in range(70):
        (many / f"x{i:02d}").mkdir(parents=True)
    few = world.home / "few"
    for i in range(10):
        (few / f"x{i:02d}").mkdir(parents=True)
    assert hook.decide("Bash", {"command": "cd x* && ls .trash"}, cwd=str(few))[0] == "allow"
    d, r = hook.decide("Bash", {"command": "cd x* && ls .trash"}, cwd=str(many))
    assert d == "deny" and "too many" in r, r[:300]
    d, r = hook.decide("Bash", {"command": "ls x*/.trash"}, cwd=str(many))
    assert d == "deny" and "too many" in r, r[:300]
    d, r = hook.decide("Bash", {"command": "cd x0* && cd x1* && cd x2* && ls .trash"},
                       cwd=str(many))
    assert d == "deny" and "too many" in r, r[:300]
