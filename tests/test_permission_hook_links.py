"""A path with a link and a `..` is judged both ways it can be read.

`work/up/../name`, where `up` links to a folder elsewhere, is one file to
the kernel (the link is followed, then `..` climbs from where it led) and
another to Claude Code, which takes `..` out of the text before it opens
anything: `work/name`. The guards followed links only the kernel's way, so
with `name` a link to a private key the key was read with no card. Each
guard now takes either reading as enough to ask, and "inside the project"
needs both.
"""
from __future__ import annotations

import os
import types

import pytest

import exclusions
import permission_hook as hook

WRITES = ("Write", "Edit", "MultiEdit", "NotebookEdit")


@pytest.fixture
def w(tmp_path, monkeypatch):
    """A made-up home with a project in it. `up` leads to a folder deep in
    the project, so the kernel's reading of `up/../name` is a file that is
    not there, inside the project: nothing to ask about that way."""
    home = tmp_path / "home"
    work = home / "work"
    (work / "deep" / "sub").mkdir(parents=True)
    (work / "src").mkdir()
    (work / "src" / "a.py").write_text("x\n")
    (home / "other").mkdir()
    (home / "other" / "plain.txt").write_text("x\n")
    (home / ".ssh").mkdir()
    (home / ".ssh" / "id_rsa").write_text("made up\n")
    (work / "up").symlink_to(work / "deep" / "sub")
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.chdir(work)
    seen = []

    def ask(tool, tool_input, note="", session="", announce=False):
        seen.append(note)
        return "asked", note
    monkeypatch.setattr(hook, "_ask", ask)

    def level(name):
        monkeypatch.setattr(hook, "_settings", lambda *a: (name, work.resolve()))
    level("edits")
    return types.SimpleNamespace(home=home, work=work, level=level, notes=seen)


def places(w):
    return {
        "key": w.home / ".ssh" / "id_rsa",
        "approvals key": hook._tool_key(),
        "saved chat": hook.DATA_DIR / "chats" / "c1.json",
        "another agent": hook.AGENTS_DIR / "somebody" / "notes" / "n.md",
        "crew": hook.RUNTIME_DIR / "crew" / "x.json",
        "settings": hook._paths.SHELL_JSON,
        "cards": hook.DATA_DIR / "app" / "daemon" / "x.py",
        "outside": w.home / "other" / "plain.txt",
    }


READ_ASKED = ("key", "approvals key", "saved chat", "another agent", "crew")
#: Asked at every level, whatever the project.
ORDERS = ("approvals key", "another agent", "crew", "settings", "cards")


def call(tool, path):
    own = "notebook_path" if tool == "NotebookEdit" else "file_path"
    return hook.decide(tool, {own: str(path), "content": "x"})[0]


def through(w, name):
    (w.work / "name").symlink_to(places(w)[name])
    return f"{w.work}/up/../name"


@pytest.mark.parametrize("level", ["ask", "edits"])
@pytest.mark.parametrize("name", READ_ASKED)
def test_a_read_through_a_link_and_dots_asks(w, name, level):
    w.level(level)
    assert call("Read", places(w)[name]) == "asked"         # named directly
    assert call("Read", through(w, name)) == "asked"


@pytest.mark.parametrize("tool", WRITES)
@pytest.mark.parametrize("name", ["key", "approvals key", "saved chat", "another agent",
                                  "crew", "settings", "cards", "outside"])
def test_a_write_through_a_link_and_dots_asks_at_edits(w, name, tool):
    assert call(tool, places(w)[name]) == "asked"
    assert call(tool, through(w, name)) == "asked"


@pytest.mark.parametrize("tool", WRITES)
@pytest.mark.parametrize("target", [".git/hooks/pre-commit", ".claude/settings.json", ".envrc"])
def test_a_file_in_the_project_that_runs_something_asks_at_edits(w, target, tool):
    (w.work / "name").symlink_to(w.work / target)
    assert call(tool, f"{w.work}/up/../name") == "asked"


@pytest.mark.parametrize("level", ["ask", "edits", "trusted"])
@pytest.mark.parametrize("name", ORDERS)
def test_a_write_to_agent_voices_own_files_says_so_at_every_level(w, name, level):
    """At Ask every write is a card; this one has to say what it reaches."""
    w.level(level)
    assert call("Write", through(w, name)) == "asked"
    assert w.notes[-1].startswith("this changes") or w.notes[-1].startswith("this reaches")


@pytest.mark.parametrize("path", ["up/../name", "~/work/up/../name", "./up/./..//name",
                                  "src/../up/../name"])
def test_every_way_of_writing_it_asks(w, path):
    through(w, "key")
    assert call("Read", path) == "asked"
    assert call("Write", path) == "asked"


def test_the_kernels_reading_still_counts(w):
    """The other way round: only what the link leads to is private."""
    (w.home / ".ssh" / "keys").mkdir()
    (w.work / "in").symlink_to(w.home / ".ssh" / "keys")
    path = f"{w.work}/in/../id_rsa"
    assert call("Read", path) == "asked"
    assert call("Write", path) == "asked"


def test_a_reading_that_cannot_be_made_is_asked(w, monkeypatch):
    monkeypatch.setattr(hook.os, "getcwd", lambda: (_ for _ in ()).throw(OSError("gone")))
    assert hook._is_secret("up/../src/a.py")
    assert not hook._inside("up/../src/a.py", w.work)


def test_an_absolute_path_needs_no_working_folder(w, monkeypatch):
    monkeypatch.setattr(hook.os, "getcwd", lambda: (_ for _ in ()).throw(OSError("gone")))
    assert hook._inside(f"{w.work}/src/a.py", w.work)
    assert hook._is_secret(f"{w.work}/src/a.py") is False


def test_an_instruction_file_through_a_link_and_dots(w):
    (w.work / "name").symlink_to(w.work / "CLAUDE.md")
    assert hook._instruction_target(f"{w.work}/up/../name")
    (w.work / "name").unlink()
    (w.work / "name").symlink_to(hook.RUNTIME_DIR / "app-agents" / "x" / "CLAUDE.md")
    assert hook._instruction_write(f"{w.work}/up/../name")


def test_an_agent_programs_records_through_a_link_and_dots(w):
    (w.work / "name").symlink_to(w.home / ".claude" / "projects" / "p" / "s.jsonl")
    assert hook._transcript(f"{w.work}/up/../name")


def test_the_skill_copies_through_a_link_and_dots(w):
    (w.work / "name").symlink_to(hook.DATA_DIR / "agent-plugins" / "a" / "SKILL.md")
    assert hook.plugin_copy_write_refusal(
        "Write", {"file_path": f"{w.work}/up/../name"}, hook.AppGate(), str(w.work))


def test_a_command_that_names_the_trash_through_a_link_and_dots(w):
    """A shell follows the link first, so there the tidied text is the one
    that misses it."""
    (hook.AGENTS_DIR / "somebody").mkdir(parents=True, exist_ok=True)
    (w.work / "in").symlink_to(hook.AGENTS_DIR / "somebody")
    assert hook._trash_command(f"cat {w.work}/in/../.trash/x", str(w.work))


# --- hard links: only an application agent's checks can see one ---------------------

def test_a_hard_link_through_a_link_and_dots_is_seen(w):
    os.link(w.home / ".ssh" / "id_rsa", w.work / "hard.txt")
    path = f"{w.work}/up/../hard.txt"
    assert hook._many_names(path)
    for tool in ("Read", "Write", "Edit"):
        v = exclusions.judge(tool, {"file_path": path}, cwd=str(w.work))
        assert not v.allowed and v.rule == exclusions.HARD_LINK, tool


# --- excluded paths ------------------------------------------------------------------

@pytest.mark.parametrize("tool", ["Read", "Write", "Edit"])
@pytest.mark.parametrize("name", ["key", "approvals key", "saved chat", "crew"])
def test_excluded_paths_refuse_it(w, name, tool):
    v = exclusions.judge(tool, {"file_path": through(w, name)}, cwd=str(w.work))
    assert not v.allowed and v.rule != "error", v


def test_a_folder_read_through_a_link_and_dots_is_refused(w):
    (w.work / "name").symlink_to(w.home / "other")
    v = exclusions.judge("Read", {"file_path": f"{w.work}/up/../name"}, cwd=str(w.work))
    assert not v.allowed and "is a folder" in v.reason


def test_a_folder_read_past_a_part_that_is_not_there_is_refused(w):
    """The kernel finds nothing at `gone/../src`; Claude Code opens src."""
    v = exclusions.judge("Read", {"file_path": f"{w.work}/gone/../src"}, cwd=str(w.work))
    assert not v.allowed and "is a folder" in v.reason


def test_a_repeated_folder_is_dropped_from_the_tidied_root_too(w, monkeypatch):
    """`work/alias/*.pem` searched in .../work/alias becomes `/*.pem`: judged
    from the folder as Claude Code writes it, not only as given."""
    (w.work / "alias").symlink_to(w.home / "other")
    flags = []
    monkeypatch.setattr(exclusions, "_rg_files",
                        lambda root, extra, deadline: flags.extend(extra) or [])
    # A spelling of it whose own end is not `work/alias`.
    exclusions.judge("Glob", {"pattern": "work/alias/*.pem",
                              "path": f"{w.work}/src/../alias"}, cwd=str(w.work))
    assert "/*.pem" in flags


def test_what_a_missing_file_would_suggest_is_judged_both_ways(w):
    """The kernel's reading is there, Claude Code's is not, and it would
    answer with the excluded file beside it."""
    (w.work / "deep" / "server.txt").write_text("x\n")
    (w.work / "server.pem").write_text("made up\n")
    v = exclusions.judge("Read", {"file_path": f"{w.work}/up/../server.txt"}, cwd=str(w.work))
    assert not v.allowed


@pytest.mark.parametrize("tool,given", [("Grep", {"pattern": "x"}), ("Glob", {"pattern": "*"}),
                                        ("Glob", {"pattern": "name/*"})])
def test_a_search_lists_both_folders(w, monkeypatch, tool, given):
    asked = []
    monkeypatch.setattr(exclusions, "_rg_files",
                        lambda root, extra, deadline: asked.append(root) or [])
    path = f"{w.work}/up/.."
    assert exclusions.judge(tool, {**given, "path": path}, cwd=str(w.work)).allowed
    assert {os.path.realpath(r) for r in asked} == {str(w.work), str(w.work / "deep")}
    del asked[:]
    exclusions.judge(tool, {**given, "path": f"{w.work}/src/.."}, cwd=str(w.work))
    assert {os.path.realpath(r) for r in asked} == {str(w.work)}
    assert len(set(asked)) == 1, "an ordinary `..` is listed once, as before"


# --- ordinary paths stay silent ------------------------------------------------------

def test_ordinary_paths_ask_nothing(w):
    (w.work / "inner").symlink_to(w.work / "src" / "a.py")
    (w.home / "linked").symlink_to(w.work)              # a project that is a link
    paths = [w.work / "src" / "a.py", w.work / "new.py", w.work / "not" / "there" / "yet.py",
             "src/a.py", "~/work/src/a.py", "src/../src/a.py", "gone/../src/a.py",
             "./src//a.py", w.work / "inner", w.work / "up" / "n.py", "up/../src/a.py",
             f"{w.home}/linked/src/a.py", f"{w.home}/linked/src/../new.py",
             "~/linked/src/../src/a.py", "~/linked/../work/src/a.py"]
    for path in paths:
        for tool in ("Read", *WRITES):
            assert call(tool, path) == "allow", (tool, path)
        if os.path.exists(os.path.expanduser(path)):
            assert exclusions.judge("Read", {"file_path": str(path)},
                                    cwd=str(w.work)).allowed, path
    assert w.notes == []
    assert call("Read", w.home / "other" / "plain.txt") == "allow"
    assert call("Read", "~/work/../other/plain.txt") == "allow"


def test_a_path_with_no_dots_is_followed_once(w, monkeypatch):
    calls = []
    real = hook._resolved
    monkeypatch.setattr(hook, "_resolved", lambda p: calls.append(p) or real(p))
    assert len(hook._ends(str(w.work / "src" / "a.py"))) == 1 == len(calls)


# --- a relative path, and a folder the hook was not started in ----------------

def from_elsewhere(w, monkeypatch, name, target):
    """The hook started outside the folder Claude Code says the tool runs in."""
    there = w.work / "gone-under-it"
    there.mkdir()
    (there / name).symlink_to(target)
    monkeypatch.chdir(w.home / "other")
    return str(there)


@pytest.mark.parametrize("name", READ_ASKED)
def test_a_relative_read_is_judged_from_the_folder_the_tool_runs_in(w, monkeypatch, name):
    cwd = from_elsewhere(w, monkeypatch, "notes.txt", places(w)[name])
    assert hook.decide("Read", {"file_path": "notes.txt"}, cwd=cwd)[0] == "asked"


@pytest.mark.parametrize("name", ["key", "settings", "outside"])
def test_a_relative_write_is_judged_from_the_folder_the_tool_runs_in(w, monkeypatch, name):
    # From the hook's own folder, the project, the name is an ordinary new file.
    there = w.work / "gone-under-it"
    there.mkdir()
    (there / "notes.txt").symlink_to(places(w)[name])
    said = hook.decide("Write", {"file_path": "notes.txt", "content": "x"}, cwd=str(there))[0]
    assert said == "asked"


def test_a_folder_named_past_a_link_in_a_shell_command_is_the_private_one(w):
    store = next(d for d in hook._stores() if d.name == "app-agents")
    store.mkdir(parents=True, exist_ok=True)
    (store.parent / "beside").mkdir(exist_ok=True)
    (w.work / "out").symlink_to(store.parent / "beside")
    # The shell follows `out` first, so this is the store itself.
    assert hook._store_command(f"cat {w.work}/out/../app-agents/x.json") == "app-agents"
    assert hook._store_command(f"cd {w.work}/out/.. && cat app-agents/x.json") == "app-agents"


# --- "Never touch" against a shell command ------------------------------------

def never_touched(w, cmd):
    return hook._listed_command(cmd, str(w.work), [str(w.home / "taxes")])


@pytest.fixture
def taxes(w):
    (w.home / "taxes" / "sub").mkdir(parents=True)
    (w.home / "taxes" / "sum.txt").write_text("made up\n")
    (w.work / "sum.txt").write_text("plain\n")
    (w.work / "taxlink").symlink_to(w.home / "taxes" / "sub")
    return w


@pytest.mark.parametrize("path", ["{home}/taxes/sum.txt", "{work}/taxlink/../sum.txt",
                                  "taxlink/../sum.txt", "/proc/self/root{home}/taxes/sum.txt",
                                  "/dev/fd/../root/x"])
def test_never_touch_holds_a_command_by_any_way_to_the_place(taxes, path):
    assert never_touched(taxes, "cat " + path.format(home=taxes.home, work=taxes.work))


@pytest.mark.parametrize("cmd", [
    "cat sum.txt", "cat sum.txt > /dev/null 2>/dev/stderr", "cat /dev/stdin",
    "diff /dev/fd/3 sum.txt", "cat /proc/cpuinfo", "git log --oneline main..HEAD",
    "sed s/a/b/ sum.txt", "git commit -m '" + "a/" + "b" * 300 + "'", "ls ~nobody"])
def test_never_touch_leaves_ordinary_commands_alone(taxes, cmd):
    assert never_touched(taxes, cmd) == ""
