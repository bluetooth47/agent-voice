"""The final security review's four holes in the permission hook, closed (FXA).

Each was shown open by a proof test that passed before the fix; these
assert the safe outcome instead.

1. **The agent programs' own records of conversations.** Claude Code keeps
   every agent's transcripts under `<claude home>/projects/`, Codex under
   `sessions/`, Gemini and Antigravity under `.gemini/`, Copilot under
   `.copilot/`: the same chats as Agent Voice's saved ones. A called
   application agent is refused them at every level, by name, through a
   link and by a search from at or above one, as it is refused the saved
   chats; for the person's own application agent they are asked below
   Trusted, as a credential is. Every Claude home Agent Voice knows counts:
   the default, CLAUDE_CONFIG_DIR, the pinned account and every account in
   Omarchy's registry.
2. **Instruction files.** The person's own application agent writing
   CLAUDE.md, AGENTS.md, GEMINI.md and the rest of INSTRUCTION_WRITES is a
   card at every level, Trusted and a declared folder included
   (declared_edit now runs _instruction_target); a caller is still refused.
3. **The fingerprint key by a search.** A content search rooted at the key
   or above it is asked at every level, Trusted included, as a Read of the
   key is.
4. **The audit log.** audit.log, the file it rotates to and its lock are in
   the orders: a write is asked at every level.
"""
from __future__ import annotations

import json
import os
import shutil

import pytest

import audit
import permission_hook as hook
from test_permission_hook_app_changes import (  # noqa: F401  (fixtures)
    _later_layers_aside, argv, asked, theo, visualizer, world)


#: What is behind the refusal of both tools by name.
pytestmark = pytest.mark.usefixtures("searches_judged")

LEVELS = ("ask", "edits", "trusted")
OUT = "out of reach"


def claude_home(w):
    """The world's CLAUDE_CONFIG_DIR (test_permission_hook_app_changes)."""
    return w.tmp / "claude"


def transcript(folder, name="0b8e6c1a-1111-2222-3333-444455556666.jsonl"):
    folder.mkdir(parents=True, exist_ok=True)
    f = folder / name
    f.write_text('{"type":"user","message":"the person said this"}\n')
    return f


def called(w, monkeypatch, level):
    """The visualizer, asked by Theo, both at `level`."""
    visualizer(w, monkeypatch, caller="theo", level=level)
    theo(w, level=level)


def person(w, monkeypatch, level):
    visualizer(w, monkeypatch, caller="=person", level=level)


# --- 1. the programs' own records of conversations ----------------------------------

def stores(w) -> dict:
    """One file in each kind of record, under each home the world has."""
    home = w.home
    return {
        "claude transcript": lambda: transcript(claude_home(w) / "projects" / "-home-x"),
        "claude default home": lambda: transcript(home / ".claude" / "projects" / "-home-x"),
        "claude prompt history": lambda: transcript(claude_home(w), "history.jsonl"),
        "codex session": lambda: transcript(home / ".codex" / "sessions" / "2026" / "12"),
        "codex thread store": lambda: transcript(home / ".codex", "state_5.sqlite"),
        "codex prompt history": lambda: transcript(home / ".codex", "history.jsonl"),
        "gemini chat": lambda: transcript(home / ".gemini" / "tmp" / "abc" / "chats"),
        "antigravity conversation": lambda: transcript(
            home / ".gemini" / "antigravity-cli" / "conversations"),
        "copilot session": lambda: transcript(home / ".copilot" / "session-state" / "s1"),
        "claude todos": lambda: transcript(claude_home(w) / "todos", "s-agent-s.json"),
        "claude plans": lambda: transcript(claude_home(w) / "plans", "brave-otter.md"),
        "claude debug log": lambda: transcript(claude_home(w) / "debug", "s.txt"),
        "claude background session": lambda: transcript(
            claude_home(w) / "jobs" / "10278057", "timeline.jsonl"),
        "claude background session's state": lambda: transcript(
            claude_home(w) / "jobs" / "10278057", "state.json"),
        "claude background roster": lambda: transcript(claude_home(w) / "daemon", "roster.json"),
        "claude.json backup": lambda: transcript(
            claude_home(w) / "backups", ".claude.json.backup.1797989137177"),
        "claude task list": lambda: transcript(claude_home(w) / "tasks" / "s", "1.json"),
        "claude feedback draft": lambda: transcript(
            claude_home(w) / "feedback" / "drafts", "d.json"),
        "claude feedback bundle": lambda: transcript(
            claude_home(w) / "feedback-bundles", "b.zip"),
        "claude attachment": lambda: transcript(claude_home(w) / "uploads" / "s", "a.pdf"),
        "claude pasted image": lambda: transcript(claude_home(w) / "image-cache" / "s", "1.png"),
        "claude remote control log": lambda: transcript(claude_home(w) / "child-logs", "s.log"),
        "claude insights report": lambda: transcript(
            claude_home(w) / "usage-data", "report.html"),
        "claude.json in a config folder": lambda: transcript(claude_home(w), ".claude.json"),
        "the default claude.json": lambda: transcript(home, ".claude.json"),
        "codex log": lambda: transcript(home / ".codex" / "log", "codex-tui.log"),
    }


KINDS = ("claude transcript", "claude default home", "claude prompt history",
         "codex session", "codex thread store", "codex prompt history", "gemini chat",
         "antigravity conversation", "copilot session", "claude todos", "claude plans",
         "claude debug log", "claude background session", "claude background session's state",
         "claude background roster", "claude.json backup", "claude task list",
         "claude feedback draft", "claude feedback bundle", "claude attachment",
         "claude pasted image", "claude remote control log", "claude insights report",
         "claude.json in a config folder", "the default claude.json", "codex log")


@pytest.mark.parametrize("level", LEVELS)
@pytest.mark.parametrize("kind", KINDS)
def test_a_called_agent_is_refused_the_programs_records_at_every_level(
        world, monkeypatch, asked, level, kind):
    """Read by name, refused, never asked, Trusted through Trusted included.
    Mutation: drop `*_transcript_stores()` from _reach_dirs and the
    `_transcript` test in _reach_kind: every case is allowed."""
    called(world, monkeypatch, level)
    f = stores(world)[kind]()
    d, r = hook.decide("Read", {"file_path": str(f)})
    assert d == "deny" and r.startswith(OUT), (kind, d, r)
    assert "record of conversations" in r
    assert asked == []


@pytest.mark.parametrize("level", LEVELS)
def test_a_called_agent_may_not_search_from_at_or_above_them(world, monkeypatch, asked, level):
    """Grep and Glob over the record, its home or a folder above it; and a
    glob whose fixed part reaches into it from somewhere else."""
    called(world, monkeypatch, level)
    t = transcript(claude_home(world) / "projects" / "-home-x")
    for tool, args in [
            ("Grep", {"pattern": "said", "path": str(t.parent.parent)}),
            ("Grep", {"pattern": "said", "path": str(claude_home(world))}),
            ("Grep", {"pattern": "said", "path": str(world.tmp)}),
            ("Grep", {"pattern": "said", "path": str(world.home / "Documents"),
                      "glob": str(t.parent) + "/*.jsonl"}),
            ("Glob", {"pattern": "**/*.jsonl", "path": str(claude_home(world))}),
            ("Grep", {"pattern": "said", "path": str(world.home / ".codex")})]:
        d, r = hook.decide(tool, args)
        assert d == "deny" and r.startswith(OUT), (args, d, r)
    assert asked == []


def test_a_called_agent_may_not_read_them_through_a_link(world, monkeypatch, asked):
    called(world, monkeypatch, "trusted")
    t = transcript(claude_home(world) / "projects" / "-home-x")
    link = world.home / "Documents" / "notes.txt"
    link.symlink_to(t)
    d, r = hook.decide("Read", {"file_path": str(link)})
    assert d == "deny" and r.startswith(OUT), r
    assert asked == []


def test_every_claude_home_counts_the_registry_and_the_pinned_one(world, monkeypatch, asked):
    """An account Omarchy's registry names, and the folder an application
    agent's account is pinned to, are Claude homes too."""
    called(world, monkeypatch, "trusted")
    state = world.tmp / "state"
    reg = state / "omarchy" / "agents" / "accounts"
    reg.mkdir(parents=True)
    second = world.tmp / "second-account"
    (reg / "claude.json").write_text(json.dumps({"accounts": [{"home": ""},
                                                              {"home": str(second)}]}))
    monkeypatch.setenv("XDG_STATE_HOME", str(state))
    pinned = world.tmp / "pinned"
    monkeypatch.setenv("OMARCHY_AGENT_CLAUDE_HOME", str(pinned))
    for home in (second, pinned):
        t = transcript(home / "projects" / "-home-x")
        d, r = hook.decide("Read", {"file_path": str(t)})
        assert d == "deny" and r.startswith(OUT), (home, r)
    assert asked == []


@pytest.mark.parametrize("bad", ['{"accounts": [{"home": "relative"}]}', "not json",
                                 '{"accounts": 3}'])
def test_a_registry_that_cannot_be_read_refuses(world, monkeypatch, asked, bad):
    """It could name a home that would then go unjudged: unsure is in."""
    called(world, monkeypatch, "trusted")
    state = world.tmp / "state"
    reg = state / "omarchy" / "agents" / "accounts"
    reg.mkdir(parents=True)
    (reg / "codex.json").write_text(bad)
    monkeypatch.setenv("XDG_STATE_HOME", str(state))
    d, r = hook.decide("Read", {"file_path": str(world.home / "Documents" / "a.md")})
    assert d == "deny" and r.startswith(OUT), r


def test_a_called_agent_still_reads_everything_else(world, monkeypatch, asked):
    """The control: a plain file, and a folder that holds none of them."""
    called(world, monkeypatch, "trusted")
    transcript(claude_home(world) / "projects" / "-home-x")
    f = world.home / "Documents" / "a.md"
    f.write_text("x")
    assert hook.decide("Read", {"file_path": str(f)}) == ("allow", "")
    assert hook.decide("Grep", {"pattern": "x", "path": str(f.parent)}) == ("allow", "")
    assert hook.decide("Read", {"file_path": str(claude_home(world) / "skills" /
                                                 "sample-design" / "SKILL.md")}) == ("allow", "")


@pytest.mark.parametrize("level", ("ask", "edits"))
@pytest.mark.parametrize("kind", KINDS)
def test_the_persons_own_agent_is_asked_below_trusted(world, monkeypatch, asked, level, kind):
    """As a credential is. Mutation: drop the FXA 1 block in decide()'s
    READ_ONLY branch: every case is allowed with no card."""
    person(world, monkeypatch, level)
    f = stores(world)[kind]()
    d, r = hook.decide("Read", {"file_path": str(f)})
    # `.gemini/` was a credential's folder already, and still asks as one.
    said = "this reads" if "/.gemini/" in str(f) else "record of conversations"
    assert d == "asked" and said in r, (kind, d, r)
    assert len(asked) == 1


@pytest.mark.parametrize("level", ("ask", "edits"))
def test_the_persons_own_agent_is_asked_for_a_search_over_them(world, monkeypatch, asked,
                                                                 level):
    person(world, monkeypatch, level)
    t = transcript(claude_home(world) / "projects" / "-home-x")
    for path in (t.parent, claude_home(world), world.home / ".codex"):
        d, r = hook.decide("Grep", {"pattern": "said", "path": str(path)})
        assert d == "asked" and "record of conversations" in r, (path, d, r)
    d, r = hook.decide("Grep", {"pattern": "said", "path": str(world.home / "Documents"),
                                "glob": str(t.parent) + "/*"})
    assert d == "asked", (d, r)


def test_the_persons_own_agent_reads_them_at_trusted(world, monkeypatch, asked):
    person(world, monkeypatch, "trusted")
    t = transcript(claude_home(world) / "projects" / "-home-x")
    assert hook.decide("Read", {"file_path": str(t)}) == ("allow", "")
    assert asked == []


# --- 2. instruction files -------------------------------------------------------------

NAMES = ("CLAUDE.md", "AGENTS.md", "AGENTS.override.md", "GEMINI.md", "claude.md")
#: Copilot's, which a declared `**` never matches (`.github` is a dot name),
#: so they reach the person's check and the caller's, never declared_edit's.
COPILOT = (".github/copilot-instructions.md", ".github/instructions/py.instructions.md")


@pytest.mark.parametrize("level", LEVELS)
@pytest.mark.parametrize("name", NAMES + COPILOT)
def test_the_persons_own_agent_is_asked_before_writing_an_instruction_file(
        world, monkeypatch, asked, level, name):
    """In its own declared folder, at every level, Trusted included, with no
    "allow all in this chat". Mutation: drop the FXA 2 check in decide():
    Edits and Trusted write it silently."""
    person(world, monkeypatch, level)
    target = str(world.home / "Pictures" / "agent-visuals" / "proj" / name)
    d, r = hook.decide("Write", {"file_path": target, "content": "x"}, "s")
    assert d == "asked" and "instruction file" in r, (d, r)
    assert asked[-1]["session"] == ""


@pytest.mark.parametrize("level", ("edits", "trusted"))
def test_the_persons_own_agent_still_writes_a_declared_file_silently(world, monkeypatch, asked,
                                                                      level):
    """The control."""
    person(world, monkeypatch, level)
    target = str(world.home / "Pictures" / "agent-visuals" / "proj" / "chart.svg")
    assert hook.decide("Write", {"file_path": target, "content": "x"})[0] == "allow"
    assert asked == []


@pytest.mark.parametrize("level", LEVELS)
@pytest.mark.parametrize("name", NAMES + COPILOT)
def test_a_caller_is_still_refused_an_instruction_file(world, monkeypatch, asked, level, name):
    called(world, monkeypatch, level)
    target = str(world.home / "Pictures" / "agent-visuals" / "proj" / name)
    d, r = hook.decide("Write", {"file_path": target, "content": "x"})
    assert d == "deny" and "instruction file" in r, (d, r)
    assert asked == []


def test_copilots_instruction_files_are_on_the_list():
    """Mutation: drop "copilot-instructions.md" and INSTRUCTION_ENDINGS'
    test in _instruction_target: both are written silently at Trusted."""
    for name in COPILOT:
        assert "instruction file" in hook._instruction_target("/p/" + name), name
    assert hook._instruction_target("/p/.github/workflows/ci.yml") == ""


@pytest.mark.parametrize("level", ("edits", "trusted"))
def test_a_file_with_a_second_name_is_asked(world, monkeypatch, asked, level):
    """A hard link to CLAUDE.md under another name, in the declared folder:
    no name check sees it. Mutation: drop the _many_names check in
    decide(): written silently."""
    person(world, monkeypatch, level)
    d0 = world.home / "Pictures" / "agent-visuals"
    (d0 / "CLAUDE.md").write_text("x")
    os.link(d0 / "CLAUDE.md", d0 / "notes.md")
    d, r = hook.decide("Write", {"file_path": str(d0 / "notes.md"), "content": "y"}, "s")
    assert d == "asked" and "more than one name" in r, (d, r)
    assert asked[-1]["session"] == ""


@pytest.mark.parametrize("name", NAMES)
def test_declared_edit_says_an_instruction_file_is_not_silent(world, name):
    """declared_edit itself, which "edits" reads for the person. Mutation:
    drop the `_instruction_target` call in declared_edit: it returns ""."""
    spec = {"changes": [{"tool": "edit", "paths": ["~/Pictures/agent-visuals/**"]}]}
    base = world.home / "Pictures" / "agent-visuals" / "proj"
    assert "instruction file" in hook.declared_edit(spec, str(base / name))
    assert hook.declared_edit(spec, str(base / "chart.svg")) == ""


# --- 3. the fingerprint key by a search -------------------------------------------------

#: Whether ripgrep is here: a search's glob and type are judged by its
#: listing, and without it every search above the key is asked (unsure).
RG = shutil.which("rg") is not None


@pytest.fixture
def key(world, monkeypatch):
    """The key where it is on a real machine, inside home
    (~/.local/share/agentvoice/tool-key), with a source file beside it."""
    data = world.home / ".local" / "share" / "agentvoice"
    data.mkdir(parents=True)
    (data / "tool-key").write_text("0" * 64)
    (world.home / "src").mkdir()
    (world.home / "src" / "app.py").write_text("print('hello')\n")
    monkeypatch.setattr(hook, "DATA_DIR", data)
    return data / "tool-key"


def key_searches(w, key):
    return [
        {"pattern": ".", "path": str(key.parent), "output_mode": "content"},
        {"pattern": ".", "path": str(key.parent), "glob": "tool-key", "output_mode": "content"},
        {"pattern": ".", "path": str(w.home), "glob": "tool-*"},
        {"pattern": ".", "path": str(w.home), "glob": "**/agentvoice/*"},
        {"pattern": ".", "path": str(w.home), "glob": "!*.py"},
        {"pattern": ".", "path": str(w.home), "glob": "*.py tool-key"},
        {"pattern": ".", "path": str(w.home), "glob": "*.py,tool-key"},
        {"pattern": ".", "path": str(w.home), "glob": "[{],tool-*"},
        {"pattern": ".", "path": str(w.home), "glob": "./.local/share/agentvoice/*"},
        {"pattern": ".", "path": str(w.home), "glob": ".//./.local/share/agentvoice/tool-key"},
        {"pattern": ".", "path": str(w.home), "glob": "!./src/*"},
        {"pattern": ".", "path": str(w.home)},
        {"pattern": ".", "path": "~/.local"},
        {"pattern": ".", "path": str(key)},
        {"pattern": ".", "path": str(w.home / "Documents"), "glob": str(key.parent) + "/*"},
    ]


@pytest.mark.parametrize("caller", ("=person", "theo"))
@pytest.mark.parametrize("level", LEVELS)
def test_a_search_that_would_read_the_key_is_asked_as_a_read_of_it_is(
        world, monkeypatch, asked, key, caller, level):
    """At every level, Trusted included, for the person and for a caller,
    with no "allow all in this chat". Mutation: drop the _key_search call
    in decide(): at Trusted every search is allowed. Mutation: make
    _key_search return "": the unfiltered ones and those whose glob
    matches the key are allowed. The glob is listed as Claude Code runs it
    (grep_globs): split on spaces and commas, and a piece starting `./` or
    `!./` anchored at the search's folder. Mutation: list the glob as
    written in _search_starts: the split and `./` ones are allowed; drop only
    the `./` rewrite in grep_globs: the `./` ones are allowed."""
    visualizer(world, monkeypatch, caller=caller, level=level)
    theo(world, level=level)
    assert hook.decide("Read", {"file_path": str(key)})[0] == "asked"
    for args in key_searches(world, key):
        asked.clear()
        d, r = hook.decide("Grep", args, "s")
        if caller != "=person" and d == "deny":
            # A caller's search over the data folder, which holds the saved
            # chats, was refused before the key was looked at: stricter.
            assert r.startswith(OUT), (args, r)
            continue
        assert d == "asked" and "approvals' key" in r, (args, d, r)
        assert asked[-1]["session"] == ""


@pytest.mark.parametrize("args", [{"glob": "*.py"}, {"type": "py"}, {"glob": "src/**"},
                                  {"glob": "*.{py,md}"}, {"glob": "*.py *.md"},
                                  {"glob": "./src/*"}])
def test_a_search_whose_filter_leaves_the_key_out_is_not_asked(world, monkeypatch, asked, key,
                                                              args):
    """Judged by what it would read (ripgrep's own listing of the key's
    folder, the search's glob and type applied): `Grep hello ~ --glob
    *.py` cannot return the key, so a Trusted application agent is not
    asked and a voice agent at Edits with "allow all in this chat" is
    allowed, as before FXA. Without ripgrep it cannot be told: asked.
    Mutation: have _reader match anything: every one is asked."""
    person(world, monkeypatch, "trusted")
    want = "allow" if RG else "asked"
    d, r = hook.decide("Grep", {"pattern": "hello", "path": "~", **args}, "s")
    assert d == want, (d, r)
    argv(monkeypatch, "claude", "theo")
    theo(world, level="edits")
    monkeypatch.setattr(hook, "granted", lambda s: True)
    d, r = hook.decide("Grep", {"pattern": "hello", "path": "~", **args}, "s")
    assert d == want, (d, r)


@pytest.mark.parametrize("glob,runs", [
    ("*.py", ["*.py"]),
    ("*.py tool-key", ["*.py", "tool-key"]),
    (" *.py,,tool-key ", ["*.py", "tool-key"]),
    ("*.{py,md}", ["*.{py,md}"]),
    ("*.{py,md},tool-*", ["*.{py,md}", "tool-*"]),
    ("[{],tool-*", ["[{]", "tool-*"]),
    ("{a\\,b,[,]}", ["{a\\,b,[,]}"]),
    ("./.local/*", ["/.local/*"]),
    (".//./x/*", ["/x/*"]),
    ("!./src/*", ["!/src/*"]),
    ("./", ["./"]),
    ("a/./b", ["a/./b"]),
])
def test_grep_globs_are_the_ones_claude_code_runs(glob, runs):
    """Claude Code 2.1.x's Grep: split on whitespace, then on commas (only
    outside braces when a word has both braces), then `./` and `!./`
    anchored at the search's folder (its `Ohi`)."""
    assert hook.grep_globs(glob) == runs


@pytest.mark.parametrize("glob", ["./src/*", "!./.env", "*.py"])
def test_excluded_paths_judge_a_grep_over_its_whole_root_whatever_its_glob(tmp_path, glob):
    """The excluded-paths matcher (exclusions.py) never applies a Grep's
    glob, so Claude Code's rewrites of it (grep_globs) cannot narrow what
    it judges: an excluded file anywhere under the root refuses, `./` and
    `!./` globs included."""
    import exclusions
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "a.py").write_text("x")
    (tmp_path / ".env").write_text("TOKEN=1")
    v = exclusions.judge_content_search({"pattern": ".", "path": str(tmp_path), "glob": glob},
                                        None, str(tmp_path))
    assert v.allowed is False, v


def test_a_search_above_the_key_is_judged_without_running_anything(world, monkeypatch, asked, key):
    """No ripgrep is needed to tell, so none that is missing or wrong can
    make it a no."""
    person(world, monkeypatch, "trusted")

    def none(argv, *a, **k):
        raise AssertionError(argv)
    monkeypatch.setattr(hook.subprocess, "run", none)
    for glob in (None, "*key*", "[!x]*"):
        args = {"pattern": "hello", "path": "~", **({"glob": glob} if glob else {})}
        d, r = hook.decide("Grep", args)
        assert d in ("asked", "deny"), (glob, d, r)
    assert hook.decide("Grep", {"pattern": "hello", "path": "~", "glob": "*.py"})[0] == "allow"


def test_a_search_from_the_folder_it_runs_in_counts(world, monkeypatch, asked, key):
    """No `path`: the search starts where the tool runs."""
    person(world, monkeypatch, "trusted")
    d, r = hook.decide("Grep", {"pattern": "."}, cwd=str(key.parent))
    assert d == "asked" and "approvals' key" in r, (d, r)


def test_a_search_elsewhere_is_not_asked_about_the_key(world, monkeypatch, asked, key):
    person(world, monkeypatch, "trusted")
    d = world.home / "Documents"
    assert hook.decide("Grep", {"pattern": ".", "path": str(d)}, cwd=str(d)) == ("allow", "")
    assert asked == []


def test_no_key_nothing_to_read(world, monkeypatch, asked, key):
    person(world, monkeypatch, "trusted")
    key.unlink()
    assert hook.decide("Grep", {"pattern": ".", "path": str(world.home)}) == ("allow", "")


# --- 4. the audit log -------------------------------------------------------------------

def test_the_audit_files_are_audit_pys_own():
    """audit.log_path(), the name _rotate moves it to, and the lock _append
    takes."""
    log = audit.log_path()
    assert hook._audit_files() == [log, log.with_name(log.name + ".1"),
                                   audit.paths.DATA_DIR / ".audit.lock"]


@pytest.mark.parametrize("name", ("audit.log", "audit.log.1"))
@pytest.mark.parametrize("tool", ("Write", "Edit"))
def test_the_persons_own_trusted_agent_is_asked_before_writing_the_audit_log(
        world, monkeypatch, asked, name, tool):
    """Mutation: drop `*_audit_files()` from _orders_dirs: allowed silently."""
    person(world, monkeypatch, "trusted")
    target = str(hook.DATA_DIR / name)
    args = {"file_path": target, "content": "x"} if tool == "Write" else \
        {"file_path": target, "old_string": "a", "new_string": "b"}
    d, r = hook.decide(tool, args, "s")
    assert d == "asked" and "audit log" in r, (d, r)
    assert asked[-1]["session"] == ""


@pytest.mark.parametrize("level", LEVELS)
def test_any_agent_is_asked_before_writing_the_audit_log(world, monkeypatch, asked, level):
    """A voice agent too, by a file tool and by a shell command naming it."""
    theo(world, level=level)
    argv(monkeypatch, "claude", "theo")
    target = str(hook.DATA_DIR / "audit.log")
    d, r = hook.decide("Write", {"file_path": target, "content": "x"})
    assert d == "asked" and "audit log" in r, (d, r)
    d, r = hook.decide("Bash", {"command": f": > {os.fspath(target)}"})
    assert d == "asked", (d, r)
