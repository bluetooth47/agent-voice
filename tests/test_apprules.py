"""The judge of the rules a person sets (daemon/apprules.py; the app agents v2
contract, section 4). The hook, the notes store and the launch around it are in
test_app_rules_held.py."""
from __future__ import annotations

import os
import unicodedata

import apprules
import exclusions
import paths
import pytest

NEVER = [{"paths.never": ["~/taxes", "~/diary.md"]}]
ONLY = [{"paths.only": ["~/work"]}]


@pytest.fixture
def home(tmp_path, monkeypatch):
    h = tmp_path / "home"
    for d in ("taxes/2025", "work/sub", "other"):
        (h / d).mkdir(parents=True)
    for f in ("taxes/2025/sum.txt", "work/a.txt", "work/sub/b.txt", "other/c.txt", "diary.md"):
        (h / f).write_text(f)
    monkeypatch.setenv("HOME", str(h))
    monkeypatch.setattr(paths, "RUNTIME_DIR", tmp_path / "run")
    monkeypatch.setattr(paths, "DATA_DIR", tmp_path / "data")
    return h


def ctx(home, tool="Read", given=None, opened=lambda p: True, cwd=None, changes=(), suggests=True):
    return apprules.Ctx({"id": "file-agent", "changes": list(changes)}, str(cwd or home / "work"),
                        tool, given, opened, suggests)


def judge(home, sets, kind, *paths, **kw):
    return apprules.judge(sets, kind, [str(p) for p in paths], ctx(home, **kw))


# --- where a path leads ------------------------------------------------------------

def ways(home):
    """Every way of naming a listed file, or one in a listed folder."""
    f = home / "taxes" / "2025" / "sum.txt"
    (home / "work" / "link").symlink_to(home / "taxes")
    (home / "work" / "file-link").symlink_to(f)
    (home / "work" / "hop").symlink_to("link")
    os.link(f, home / "work" / "second-name.txt")
    (home / "work" / "dangling").symlink_to(home / "taxes" / "new")
    return {"itself": home / "taxes", "in it": f, "tilde": "~/taxes/2025/sum.txt",
            "not there yet": home / "taxes" / "new.txt", "relative": "../taxes/2025/sum.txt",
            "dots": f"{home}/work/../taxes/./2025//sum.txt", "case": home / "TAXES" / "2025",
            "a link": home / "work" / "link" / "2025" / "sum.txt",
            "a link to the file": "file-link", "a link to a link": "hop/2025/sum.txt",
            "a dangling link": "dangling", "a second name": "second-name.txt",
            "the root's own link": f"/proc/self/root{f}", "a listed file": "~/diary.md",
            "through a listed link's parent": f"{home}/work/link/../taxes/2025/sum.txt"}


WAYS = ("itself", "in it", "tilde", "not there yet", "relative", "dots", "case", "a link",
        "a link to the file", "a link to a link", "a dangling link", "a second name",
        "the root's own link", "a listed file", "through a listed link's parent")


@pytest.mark.parametrize("kind", ["read", "list", "search", "write", "watch"])
@pytest.mark.parametrize("way", WAYS)
def test_a_listed_place_is_refused_however_it_is_named(home, way, kind):
    """Mutation: Judge._in_never answering False."""
    why = judge(home, NEVER, kind, ways(home)[way], tool="mcp__agentvoice-app__index_search"
                if kind in ("list", "search") else "Write" if kind == "write" else "Read")
    assert isinstance(why, apprules.Place) and why


@pytest.mark.parametrize("way", [w for w in WAYS if w != "a second name"])
def test_the_only_places_are_judged_by_where_a_name_leads_too(home, way):
    """Mutation: Judge._in_only answering True."""
    assert judge(home, ONLY, "read", ways(home)[way])


def test_what_is_beside_a_listed_place_is_let_through(home):
    (home / "taxes2").mkdir()
    (home / "taxes2" / "x").write_text("x")
    (home / "diary.md.bak").write_text("x")
    for p in (home / "work" / "a.txt", home / "taxes2" / "x", "~/diary.md.bak", "a.txt", "new.txt"):
        assert judge(home, NEVER, "read", p) == "", p
    for p in (home / "work", "a.txt", "~/work/sub/new.txt"):
        assert judge(home, ONLY, "list", p) == "", p


def test_a_listed_folder_that_is_a_link_is_shut_at_both_ends(home):
    (home / "papers").symlink_to(home / "taxes")
    for p in (home / "taxes" / "2025", home / "papers" / "2025"):
        assert judge(home, [{"paths.never": ["~/papers"]}], "read", p)


def test_the_same_folder_by_another_name_is_the_same_folder(home, monkeypatch):
    """A bind mount: no path leads from one to the other, only what is there."""
    real, there = apprules._stat, home / "mounted"
    there.mkdir()
    (there / "x").write_text("x")
    monkeypatch.setattr(apprules, "_stat", lambda p: real(str(home / "taxes") if p == str(there) else p))
    assert judge(home, NEVER, "read", there / "x") == apprules.LISTED


def test_a_folder_inside_a_listed_one_mounted_elsewhere_is_still_in_it(home, monkeypatch):
    """Mutation: the _on_disk lines out of Judge._in_never."""
    (home / "mnt").mkdir()
    (home / "mnt" / "s.txt").write_text("x")
    monkeypatch.setattr(apprules, "_mounts", lambda: [("/", "8:1", "/"), (str(home / "mnt"), "8:1", f"{home}/taxes/2025")])
    assert judge(home, NEVER, "read", home / "mnt" / "s.txt") == apprules.LISTED
    monkeypatch.setattr(apprules, "_mounts", lambda: [("/", "8:1", "/"), (str(home / "mnt"), "8:2", f"{home}/taxes/2025")])
    assert judge(home, NEVER, "read", home / "mnt" / "s.txt") == "", "another disk"

    def unreadable():
        raise OSError
    monkeypatch.setattr(apprules, "_mounts", unreadable)
    assert judge(home, NEVER, "read", "a.txt")


def test_the_mounts_here_are_read():
    got = apprules._mounts()
    assert any(m[0] == "/" for m in got) and all(len(m) == 3 for m in got)


def test_accents_written_another_way_are_the_same_name(home):
    (home / unicodedata.normalize("NFC", "café")).mkdir()
    sets = [{"paths.never": ["~/" + unicodedata.normalize("NFC", "café")]}]
    assert judge(home, sets, "read", home / unicodedata.normalize("NFD", "café") / "x")


def test_a_place_that_can_be_read_two_ways_is_refused(home, tmp_path):
    (tmp_path / "far" / "in").mkdir(parents=True)
    (tmp_path / "far" / "a.txt").write_text("x")
    (home / "work" / "out").symlink_to(tmp_path / "far" / "in")
    assert judge(home, NEVER, "read", f"{home}/work/out/../a.txt")
    assert judge(home, NEVER, "read", "/proc/self/cwd/a.txt")
    assert judge(home, NEVER, "read", "/dev/fd/3")
    assert judge(home, NEVER, "read", "~root/x")


def test_a_file_in_an_allowed_folder_with_a_second_name_may_be_from_outside(home):
    os.link(home / "other" / "c.txt", home / "work" / "c.txt")
    assert judge(home, ONLY, "read", "c.txt") == apprules.OUTSIDE


def test_an_empty_only_list_means_nowhere(home):
    assert judge(home, [{"paths.only": []}], "read", "a.txt") == apprules.OUTSIDE


def test_its_own_folders_pass_the_only_list_and_nobody_elses(home, tmp_path):
    work, plugins = tmp_path / "run" / "app-agents", tmp_path / "data" / "agent-plugins"
    mine, copy = work / "file-agent", plugins / ("file-agent-" + "a" * 20)
    throwaway = work / ".tmp" / ("file-agent-" + "b" * 12)
    others = [work / "watcher", plugins / ("watcher-" + "a" * 20), plugins / "file-agent-x",
              work / ".tmp" / ("file-agent-" + "c" * 12)]
    for d in (mine, copy, throwaway, *others):
        d.mkdir(parents=True)
    for d in (mine, copy, throwaway):
        assert judge(home, ONLY, "read", d / "x", cwd=throwaway) == "", d
    for d in others:
        assert judge(home, ONLY, "read", d / "x", cwd=throwaway), d
    assert judge(home, [{**ONLY[0], "paths.never": [str(mine)]}], "read", mine / "x", cwd=mine)
    # Nor another agent's, though it were run from there.
    theirs = work / ".tmp" / ("watcher-" + "b" * 12)
    theirs.mkdir()
    assert judge(home, ONLY, "read", theirs / "x", cwd=theirs)


def test_a_file_that_is_not_there_is_judged_by_its_neighbours(home):
    """Claude Code answers with "Did you mean diary.md?", or opens a screenshot
    spelled another way. Mutation: Judge._neighbours returning at once."""
    assert judge(home, NEVER, "read", "~/diary.txt")
    assert judge(home, NEVER, "write", "~/diary", tool="Edit")
    assert judge(home, NEVER, "write", "~/diary.txt", tool="Write") == "", "it makes the file"
    shot = [{"paths.never": ["~/Shot 1\u202fPM.png"]}]
    (home / "Shot 1\u202fPM.png").write_text("x")
    assert judge(home, shot, "read", "~/Shot 1 PM.png")
    assert judge(home, ONLY, "read", "~/work/new.txt") == ""
    # Only Claude Code does that: for a new file in the save folder of an agent on
    # Antigravity, whose working folder may be beside it, nothing else is judged.
    (home / "beside").mkdir()
    kw = {"cwd": home / "beside"}
    assert judge(home, ONLY, "read", "~/work/new.txt", **kw)
    assert judge(home, ONLY, "read", "~/work/new.txt", suggests=False, **kw) == ""
    assert judge(home, ONLY, "read", "~/other/new.txt", suggests=False, **kw)


def test_a_folder_that_holds_a_listed_place_is_not_read(home):
    assert judge(home, NEVER, "read", home) and not judge(home, NEVER, "list", home)


# --- each rule ---------------------------------------------------------------------

def test_it_writes_only_inside_the_folder_picked(home):
    """Mutation: Judge._writes doing nothing."""
    sets = [{"paths.write": "~/work"}]
    changes = [{"tool": "edit", "paths": ["~/work/**", "~/other/**"]}]
    (home / "work" / "out").symlink_to(home / "other")
    os.link(home / "other" / "c.txt", home / "work" / "hard.txt")
    kw = {"tool": "Write", "changes": changes}
    assert judge(home, sets, "write", home / "work" / "new" / "x.png", **kw) == ""
    for p in (home / "other" / "x.png", home / "work", home / "work" / "out" / "x.png",
              home / "work" / "hard.txt", f"{home}/work/../other/x"):
        assert judge(home, sets, "write", p, **kw), p
    assert judge(home, sets, "read", home / "other" / "c.txt") == ""
    # And always inside what was approved.
    assert judge(home, sets, "write", home / "work" / "x.png", tool="Write")


def test_names_only_opens_nothing_and_still_lists(home):
    """Mutation: the files.contents line out of _opens, or out of _judge."""
    sets = [{"files.contents": "names"}]
    assert judge(home, sets, "read", "a.txt") == apprules.NAMES_ONLY
    assert judge(home, sets, "write", "a.txt", tool="Edit") == apprules.NAMES_ONLY
    assert judge(home, sets, "search", "a.txt", tool="mcp__agentvoice-app__index_search")
    assert judge(home, sets, "list", "a.txt", tool="mcp__agentvoice-app__index_search") == ""
    assert judge(home, sets, "write", "a.txt", tool="Write") == ""
    assert judge(home, [{"files.contents": "inside"}], "read", "a.txt") == ""


def test_a_file_past_the_limit_is_refused_and_none_uncounted(home):
    """Mutation: _opens not asking ctx.opened."""
    sets, seen = [{"files.limit": 2}], []

    def opened(p):
        seen.append(p)
        return len(set(seen)) <= 2
    for f, ok in (("a.txt", True), ("a.txt", True), ("sub/b.txt", True), ("../other/c.txt", False)):
        assert (judge(home, sets, "read", f, opened=opened) == "") is ok, f
    assert judge(home, sets, "search", "a.txt", tool="mcp__agentvoice-app__index_search") == ""
    for broken in (None, lambda p: 1, lambda p: None, lambda p: 1 / 0):
        assert judge(home, sets, "read", "a.txt", opened=broken)
    # What another rule refuses is never counted.
    seen.clear()
    judge(home, [{**NEVER[0], "files.limit": 2}], "read", "~/diary.md", opened=opened)
    assert seen == []


def test_the_file_it_keeps_itself_is_free_of_its_own_limits_only(home):
    changes = [{"tool": "edit", "paths": ["~/work/a.txt", "~/work/*.md"]}]
    kw = {"changes": changes, "opened": lambda p: False}
    mine = {"files.contents": "names", "files.limit": 1}
    assert judge(home, [mine], "read", "a.txt", **kw) == ""
    assert judge(home, [mine], "read", "sub/b.txt", **kw)
    assert judge(home, [{**mine, "paths.never": ["~/work/a.txt"]}], "read", "a.txt", **kw)
    assert judge(home, [{}, mine], "read", "a.txt", **kw), "not of whoever asked it"
    # Its own names-only does not come back because its asker counts files.
    seen = []

    def count(p, free=()):
        seen.append((p, free))
        return True
    kw["opened"] = count
    assert judge(home, [mine, {"files.limit": 5}], "read", "a.txt", **kw) == ""
    assert seen == [(str(home / "work" / "a.txt"), (0,))]
    (home / "work" / "a.txt").unlink()
    (home / "work" / "a.txt").symlink_to(home / "diary.md")
    assert judge(home, [mine], "read", "a.txt", **kw), "a link put in its place"


def test_every_set_has_to_allow(home):
    for sets in ([{}, NEVER[0]], [NEVER[0], {}], [ONLY[0], {"paths.only": ["~"]}]):
        assert judge(home, sets, "read", "~/taxes/2025/sum.txt")
    assert judge(home, [ONLY[0], {"paths.only": ["~/other"]}], "read", "a.txt")
    assert apprules.ticked([{"notes.write": ["a@1", "b@1"]}, {"notes.write": ["b@1"]}, {}]) == {"b@1"}
    assert apprules.ticked([{}, NEVER[0]]) is None


# --- what cannot be judged --------------------------------------------------------------

@pytest.mark.parametrize("sets", [
    None, {}, "x", [None], [[]], [{"paths.maybe": []}], [{"paths.never": None}], [{"paths.never": "~"}],
    [{"paths.never": ["work"]}], [{"paths.never": [1]}], [{"paths.never": ["~/../x"]}],
    [{"paths.never": ["~/a\0"]}], [{"paths.never": ["~/x"] * 65}], [{"paths.only": None}],
    [{"paths.write": ["~/work"]}], [{"paths.write": None}], [{"files.contents": "all"}],
    [{"files.contents": True}], [{"files.limit": 0}], [{"files.limit": True}], [{"files.limit": "5"}],
    [{"files.limit": None}], [{"notes.write": "x@1"}], [{"notes.write": ["x"]}]])
def test_a_rule_that_cannot_be_read_refuses(home, sets):
    """Mutation: _checked handing back what it was given."""
    for kind in ("read", "list", "write", "watch", "note"):
        assert apprules.judge(sets, kind, [str(home / "work" / "a.txt")],
                              ctx(home, given={"scope": "mine", "name": "x"})), kind


@pytest.mark.parametrize("kind,paths", [("open", ["~/work/a.txt"]), (None, []), ("read", []),
                                        ("write", []), ("read", None), ("read", [None]),
                                        ("read", [""]), ("read", ["a\0b"])])
def test_a_call_that_cannot_be_read_refuses(home, kind, paths):
    assert apprules.judge(NEVER, kind, paths, ctx(home))


def test_too_slow_is_refused(home, monkeypatch):
    """Mutation: _in_time doing nothing and _spellings given no deadline."""
    clock = iter(range(0, 10 ** 6, 4))
    monkeypatch.setattr(apprules.time, "monotonic", lambda: next(clock))
    assert judge(home, NEVER, "read", "a.txt")


@pytest.mark.parametrize("name", ["_Place.__init__", "_stat", "Judge._in_never", "Judge._path"])
def test_a_judge_that_breaks_refuses(home, monkeypatch, name):
    def broken(*a, **k):
        raise RuntimeError
    at = apprules
    *way, last = name.split(".")
    for w in way:
        at = getattr(at, w)
    monkeypatch.setattr(at, last, broken)
    assert "could not be checked" in judge(home, NEVER, "read", "a.txt")


def test_a_place_that_cannot_be_looked_at_refuses(home):
    loop = home / "work" / "loop"
    loop.symlink_to(loop)
    assert judge(home, NEVER, "read", "loop/x")
    assert judge(home, [{"paths.never": ["~/work/loop"]}], "read", "a.txt"), "nor a list with one"
    if os.getuid():
        shut = home / "work" / "shut"
        shut.mkdir()
        shut.chmod(0)
        try:
            assert judge(home, NEVER, "read", "shut/x")
        finally:
            shut.chmod(0o700)


def test_a_listed_folder_not_wholly_seen_holds_any_second_name(home, monkeypatch):
    import permission_hook
    os.link(home / "other" / "c.txt", home / "work" / "c.txt")
    assert judge(home, NEVER, "read", "c.txt") == ""
    monkeypatch.setattr(permission_hook, "SEARCH_FILE_CAP", 0)
    assert judge(home, NEVER, "read", "c.txt")


# --- searches ------------------------------------------------------------------------------

@pytest.mark.parametrize("tool", ["Glob", "Grep"])
def test_a_programs_own_search_is_never_let_through(home, tool):
    """Refused by name before it gets here; nothing here predicts one either."""
    for sets in (NEVER, ONLY, [{"files.limit": 5}]):
        assert apprules.judge(sets, "search", [str(home / "work")], ctx(home, tool, {"pattern": "x"}))


def test_a_checker_answers_as_judge_path_does(home):
    (home / ".ssh").mkdir()
    (home / ".ssh" / "id_rsa").write_text("x")
    check = exclusions.checker(None, str(home))
    for p in ("work/a.txt", ".ssh/id_rsa", "", None, "a\0b", str(home / "other"), ".env"):
        assert check(p) == exclusions.judge_path(p, None, str(home)), p
    assert not exclusions.checker(str(home / "nothing"), str(home))("work/a.txt").allowed
    assert not exclusions.checker(None, "not/absolute")("x").allowed


def test_a_checkers_paths_each_have_their_own_time(home, monkeypatch):
    check = exclusions.checker(None, str(home))
    monkeypatch.setattr(exclusions, "PATH_BUDGET_S", -1.0)
    assert not check("work/a.txt").allowed
    monkeypatch.setattr(exclusions, "PATH_BUDGET_S", 2.0)
    assert check("work/a.txt").allowed


def test_a_plain_place_is_what_a_settings_page_would_take():
    """apprules reads a list without loading the settings page's checker: the two agree."""
    import appsettings
    part = {"part": "path-list", "key": "x"}
    for p in ("~", "~/a", "/a/b c", "~/.ssh", "~/a..b", "~/...", "/", "a", "", "~a", "~/", "~/a/", "~//a", "~/./a",
              "~/a/..", "/..", "~/a\n", "~/a\x7f", "~/é", "~/a\u200b", "/" + "x" * 511, "/" + "x" * 512, 7, None):
        assert apprules.plain_places([p]) is (appsettings.misfit(part, [p]) == ""), ascii(p)
    for v in ([], ["~/a", "~/a"], ["~/a"] * 1 + ["~/b"], [f"~/{i}" for i in range(65)], "~/a", None, ("~/a",)):
        assert apprules.plain_places(v) is (appsettings.misfit(part, v) == ""), v


def test_its_save_folder_is_a_place_of_its_own_beside_look_in(tmp_path, monkeypatch):
    """In Antigravity's closed box alone: an empty "Look in" leaves it the folder
    the person picked for it to write in, and nothing else, and that opens nothing in
    another's rules. For any other agent `paths.only` is all there is. Mutation:
    `boxed`, or the test that the rules are its own, out of `Judge._saves`."""
    import agy_sandbox
    monkeypatch.setenv("HOME", str(tmp_path))
    save, docs = tmp_path / "Pictures/save", tmp_path / "Documents"
    for d in (save, docs):
        d.mkdir(parents=True)
        (d / "a.txt").write_text("x")
    own = {"paths.only": [], "paths.write": str(save)}
    spec = {"id": "drawer", "changes": [{"tool": "edit", "paths": ["~/Pictures/**"]}],
            "settings": {"rules": own}}

    def judge(sets, kind, path):
        return apprules.judge(sets, kind, [str(path)], agy_sandbox._Ctx(spec, "/", kind, str(path)))
    assert not judge([own], "read", save / "a.txt") and not judge([own], "write", save / "b.txt")
    assert judge([own], "read", docs / "a.txt") and judge([{"paths.only": []}], "read", save / "a.txt")
    assert judge([own, {"paths.only": [str(docs)]}], "read", save / "a.txt")
    assert judge([own, dict(own)], "read", save / "a.txt"), "an asker with the same rules gets nothing"
    assert judge([own, dict(own)], "write", save / "b.txt")
    assert judge([own, {"paths.never": [str(save)]}], "read", save / "a.txt")
    assert judge([own, {"paths.only": [], "paths.write": str(tmp_path / "Pictures")}], "read", save / "a.txt")
    for kind, tool, name in (("read", "Read", "a.txt"), ("write", "Write", "b.txt")):
        ctx = apprules.Ctx(spec, "/", tool, {"file_path": str(save / name)})
        assert apprules.judge([own], kind, [str(save / name)], ctx) == apprules.OUTSIDE, "no box"


def test_the_save_folders_rules_are_asked_of_where_a_path_leads(home):
    save = home / "Pictures" / "saved"
    (save / ".git" / "hooks" / "sub").mkdir(parents=True)
    (save / ".git" / "hooks" / "pre-commit").write_text("#!/bin/sh\n")
    (save / "glink").symlink_to(save / ".git" / "hooks" / "sub")
    changes = [{"tool": "edit", "paths": ["~/Pictures/**"]}]
    sets = [{"paths.write": str(save)}]
    kw = {"tool": "Write", "changes": changes, "cwd": home}
    assert judge(home, sets, "write", save / "pre-commit.txt", **kw) == ""
    assert judge(home, sets, "write", f"{save}/glink/../pre-commit", **kw)


def test_a_file_reached_through_a_linked_folder_is_not_one_it_keeps(home):
    (home / "work" / "sub").rename(home / "other" / "sub")
    (home / "work" / "sub").symlink_to(home / "other" / "sub")
    changes = [{"tool": "edit", "paths": ["~/work/sub/b.txt"]}]
    assert judge(home, [{"files.contents": "names"}], "read", "sub/b.txt", changes=changes)
