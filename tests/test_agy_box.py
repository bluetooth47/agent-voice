"""The closed box of an application agent on Antigravity (agy_sandbox.py,
agy_guard.py, and the adapter that starts nothing without them).

With nothing but pytest here: what the box is made of, every way it can be
refused, the guard inside it, the way out, saving, and that every ending ends
the unit. The box itself, really made: bench/app-agents/test_agy_box_real.py.
The recorded turns: tests/fixtures/app-agents/antigravity/box/.
"""
from __future__ import annotations

import json
import os
import re
import socket
import stat
import struct
import subprocess
import sys
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest

import adapters
import adapters.antigravity as ag
import agy_guard
import agy_sandbox as box
import apprules
import focused
import paths
import runtime
from test_antigravity import AcpProc
from test_app_running import approve, put, world, write  # noqa: F401
from test_focused import TURN, FakeBox, boxed

RECORDED = TURN / "box"
RUN = subprocess.run
POPEN = subprocess.Popen        # `world` takes it away, so it is kept


# --- a box that is broken, missing or slow: nothing runs ---------------------------------------

def launch(world, monkeypatch, **values):  # noqa: F811
    """An approved agent on agy, ready to be sent a turn; and every process
    the adapter starts."""
    if not (world.root / "web-agent").exists():
        put(world, model={"program": "agy"})
        approve(world)
    write(world, **values)
    monkeypatch.setattr("adapters.antigravity.installed", lambda _: True)
    monkeypatch.setattr(paths, "APP_AGENTS_DIR", paths.DATA_DIR / "app-agents")
    started = []

    def popen(argv, **k):
        started.append(argv)
        raise OSError("not in a test")
    monkeypatch.setattr("adapters.antigravity.subprocess.Popen", popen)
    s = runtime.Config().agent_by_id("web-agent")
    return adapters.load("agy", level="ask", cwd=str(world.tmp), named="web-agent",
                         caller="=person", fingerprint=s["fingerprint"]), started


def refused(a) -> str:
    chunks = list(a.send("hello"))
    assert len(chunks) == 1 and chunks[0].error and not chunks[0].done, chunks
    assert "nothing was started" in chunks[0].error
    return chunks[0].error


@pytest.mark.parametrize("broken", [box.Refused("no bubblewrap"), OSError("no"), ValueError("no")])
def test_no_box_no_agent(world, monkeypatch, broken):  # noqa: F811
    """Whatever stops the box being made, agy is not started some other way.
    Mutation: in _send_focused, go on to _send_acp after Refused."""
    a, started = launch(world, monkeypatch)

    tried = []

    def cannot(*_, **__):
        tried.append(1)
        raise broken
    monkeypatch.setattr(box, "_prepare", cannot)
    refused(a)
    assert tried, "refused for the box, and nothing before it"
    assert started == []


@pytest.mark.parametrize("missing", ["/usr/bin/bwrap", "/usr/bin/systemd-run", "/usr/bin/python3"])
def test_a_missing_program_refuses(monkeypatch, missing):
    monkeypatch.setattr(box.os, "access", lambda p, _: p != missing)
    with pytest.raises(box.Refused, match=missing):
        box.check()


@pytest.mark.parametrize("said,code", [("1.6.3\n", 0), ("", 0), ("1.6.2\n", 1), ("agy 1.6.2", 0)])
def test_another_agy_refuses(monkeypatch, tmp_path, said, code):
    """The walls were tried on one version. Mutation: compare nothing."""
    exe = tmp_path / "agy"
    exe.write_text("x")
    monkeypatch.setattr(box.os, "access", lambda *_: True)
    monkeypatch.setattr(box, "agy_path", lambda: str(exe))
    monkeypatch.setattr(box, "_run", lambda *a, **k: subprocess.CompletedProcess(a, code, said, ""))
    with pytest.raises(box.Refused, match="1.6.2"):
        box.check()


def test_an_agy_outside_usr_refuses(monkeypatch, tmp_path):
    monkeypatch.setattr(box.shutil, "which", lambda _: str(tmp_path / "agy"))
    with pytest.raises(box.Refused, match="installed with the system"):
        box.agy_path()


def test_a_computer_that_cannot_make_a_box_is_said_so(monkeypatch, tmp_path):
    """`why_not` really makes one, keeps a yes and never a no."""
    monkeypatch.setattr("paths.RUNTIME_DIR", tmp_path / "run")
    monkeypatch.setattr(box, "check", lambda: sys.executable)
    monkeypatch.setattr(box, "_marks", lambda exe: ["this boot"])
    code, runs = [1], []

    def run(argv, **k):
        runs.append(argv)
        return subprocess.CompletedProcess(argv, code[0], "", "")
    monkeypatch.setattr(box, "_run", run)
    assert "could not be made" in box.why_not()
    assert "could not be made" in box.why_not() and len(runs) == 2
    code[0] = 0
    assert box.why_not() == "" and box.why_not() == "" and len(runs) == 3
    assert os.listdir(tmp_path / "run/agy-box") == ["works.json"]


@pytest.mark.parametrize("value", ["not a list", ["relative/path"], [3]])
def test_a_shared_list_that_cannot_be_read_refuses(world, monkeypatch, value):  # noqa: F811
    """Mutation: use [] for a list that cannot be used."""
    a, started = launch(world, monkeypatch, neverTouch=value)
    assert "can't be used" in refused(a)
    assert started == []


# --- which files are in it -------------------------------------------------------------------------

def spec(**over):
    return {"id": "drawer", "label": "Drawer", "job": "Draws.", "appTools": ["read", "edit"],
            "changes": [{"tool": "edit", "paths": ["~/Pictures/**"]}], "excludedPaths": False,
            "ignoreFile": "", "settings": {"rules": {}}, **over}


def judge(sets=(), **over):
    return box._Judge(spec(**over), list(sets))


def simple(sets, kind, asked, ctx):
    """A stand-in for the rules box's judge, for paths.never and paths.write."""
    for p in asked:
        for s in sets:
            if any(box._under(p, os.path.expanduser(n)) for n in s.get("paths.never", ())):
                return "never touch"
            if kind == "write" and "paths.write" in s \
                    and not box._under(p, os.path.expanduser(s["paths.write"])):
                return "outside its save folder"
    return ""


@pytest.fixture
def home(world):  # noqa: F811
    (world.home / "Pictures/save/deep").mkdir(parents=True)
    return world.home


def test_rules_are_asked_of_apprules_and_a_refusal_there_is_one_here(home, monkeypatch):
    """No copy of the rules here. Until they are built the stub says no to
    every path, so no agent with a rule gets a box."""
    j = judge([{"paths.never": ["~/x"]}])
    # By either way in: one call, or the same judge kept for many paths.
    monkeypatch.setattr(apprules, "Judge", lambda sets, ctx: lambda kind, paths: apprules.judge(
        sets, kind, paths, ctx), raising=False)
    monkeypatch.setattr(apprules, "judge", lambda *a: "no, for a reason")
    assert j.read(str(home / "Pictures")) == "no, for a reason"
    monkeypatch.setattr(apprules, "judge", lambda *a: None)
    assert j.read(str(home / "Pictures")), "an answer that is not one is a no"
    asked = []
    monkeypatch.setattr(apprules, "judge", lambda *a: asked.append(a[1]) or "")
    assert j.write(str(home / "Pictures/a.png")) == "" and asked == ["read", "write"]


def test_private_files_are_judged_whatever_the_manifest_says(home):
    """The box has a way out to Google, so the built-in list always counts."""
    j = judge()
    for name in (".env", "id_rsa", "x.pem"):
        assert j.read(str(home / "Pictures/save" / name)), name
    assert j.read(str(home / ".ssh/config")) and j.read(str(home / ".gemini/x"))
    one = home / "Pictures/save/one"
    one.write_text("x")
    os.link(one, home / "Documents/other-name")
    assert j.read(str(one)), "a second name could be a private file's"


def test_what_may_not_be_seen_is_found_and_masked_by_name(home, tmp_path):
    save = home / "Pictures/save"
    for f in ("ok.txt", ".env", "deep/ok.txt", "deep/secret.key"):
        (save / f).write_text("x")
    (save / "listed").mkdir()
    (save / "listed/a").write_text("x")
    (save / "out").symlink_to(home / ".ssh")
    os.mkfifo(save / "pipe")
    never = str(save / "listed")
    j = judge()
    hidden = box.survey(str(save), lambda p, d: box._under(p, never) or j.read(p), box._Clock())
    assert sorted(hidden) == [".env", "deep/secret.key", "listed", "out", "pipe"]
    layer = tmp_path / "layer"
    layer.mkdir()
    box.mask(layer, hidden + ["not/yet/there", "listed/deeper/still"])
    for rel in hidden + ["not/yet/there"]:
        st = os.lstat(layer / rel)
        assert stat.S_ISCHR(st.st_mode) and st.st_rdev == 0, rel
    assert not (layer / "ok.txt").exists() and not (layer / "deep/ok.txt").exists()


def test_a_place_a_rule_names_is_masked_before_it_exists(home):
    save = str(home / "Pictures/save")
    sets = [{"paths.never": ["~/Pictures/save/later", "~/Documents"]}, {"paths.never": ["~"]}]
    assert box.named_in(sets, save) == ["later"]


def test_a_mark_is_never_put_in_a_folder_that_is_not_there(home):
    save = str(home / "Pictures/save")
    assert box.first_missing(save, "deep/x") == "deep/x"
    assert box.first_missing(save, "deep/no/x/y") == "deep/no"
    assert box.first_missing(save, "gone/x") == "gone" and box.first_missing(save, "x") == "x"
    (home / "Pictures/save/link").symlink_to(home / "Documents")
    assert box.first_missing(save, "link/x") == "link"


def test_the_unit_shares_no_keyring_and_no_vsock():
    argv = box._unit_argv("u", 1)
    for need in ("SystemCallFilter=~@keyring", "KeyringMode=private", "SystemCallArchitectures=native",
                 "RestrictAddressFamilies=AF_UNIX AF_INET AF_INET6 AF_NETLINK"):
        assert need in argv, need


def test_a_folder_too_big_or_unreadable_refuses(home, monkeypatch):
    save = home / "Pictures/save"
    monkeypatch.setattr(box, "ENTRIES_MAX", 3)
    for i in range(4):
        (save / str(i)).write_text("")
    with pytest.raises(box.Refused, match="too much to check"):
        box.survey(str(save), lambda *_: "", box._Clock())
    monkeypatch.setattr(box, "ENTRIES_MAX", 100)
    monkeypatch.setattr(box, "SURVEY_S", -1)
    with pytest.raises(box.Refused, match="too much to check"):
        box.survey(str(save), lambda *_: "", box._Clock())
    monkeypatch.setattr(box, "SURVEY_S", 10)
    os.chmod(save / "deep", 0)
    try:
        assert box.survey(str(save), lambda *_: "", box._Clock()) == ["deep"]
        os.chmod(save, 0)
        with pytest.raises(box.Refused, match="could not be read"):
            box.survey(str(save), lambda *_: "", box._Clock())
    finally:
        os.chmod(save, 0o755)
        os.chmod(save / "deep", 0o755)


@pytest.mark.parametrize("where", ["/", "~", "PARENT", "/usr/share", "/etc", "/run/agentvoice/x", "/run/agentvoice-work",
                                   "~/Pictures/up", "relative", "~/../.."])
def test_folders_that_are_too_much(home, where):
    """`~/Pictures/up` is a link to the home folder itself."""
    (home / "Pictures/up").symlink_to(home)
    with pytest.raises(box.Refused):
        box._root(str(home.parent) if where == "PARENT" else where)


def test_which_folders_it_may_write_and_read(home):
    pics, docs = str(home / "Pictures"), str(home / "Documents")
    assert box.writes_to(spec(), {}) == [pics]
    assert box.writes_to(spec(), {"paths.write": "~/Pictures/save"}) == [f"{pics}/save"]
    assert box.writes_to(spec(appTools=["read"]), {}) == []
    one = [{"tool": "edit", "paths": ["~/Documents/INDEX.md", "~/Pictures/a*/b", "~/Pictures/x/**"]}]
    assert sorted(box.writes_to(spec(changes=one), {})) == [docs, pics]
    only = {"paths.only": ["~/Documents", "~/Documents/x", "~/Pictures/save"]}
    assert box.reads_from(spec(), only, [pics]) == [docs]
    assert box.reads_from(spec(appTools=["edit"]), only, []) == []
    assert box.reads_from(spec(), {}, []) == [], "no limit chosen is no folder, never the disk"


def test_beside_a_declared_file_nothing_else_is_seen(home):
    """A manifest that names one file does not open the folder it is in."""
    docs = home / "Documents"
    (docs / "INDEX.md").write_text("x")
    (docs / "letter.txt").write_text("x")
    j = judge(changes=[{"tool": "edit", "paths": ["~/Documents/INDEX.md"]}])
    assert box.survey(str(docs), lambda p, d: j.read(p) or (not d and j.change(p)),
                      box._Clock()) == ["letter.txt"]


# --- saving what it wrote ---------------------------------------------------------------------------

def saver(home, tmp_path, monkeypatch, sets=()):
    monkeypatch.setattr(apprules, "judge", simple)
    upper = tmp_path / "upper"
    upper.mkdir(exist_ok=True)
    return box._Saver(judge(sets), box._Made(tmp_path)), upper, str(home / "Pictures/save")


def save_folder(s, upper, save):
    with s.staged:
        s.folder(upper, save)
        s.finish()


def test_what_it_wrote_is_saved_and_judged_file_by_file(home, tmp_path, monkeypatch):
    """Mutation: drop the judge from _Saver.one."""
    s, upper, save = saver(home, tmp_path, monkeypatch, [{"paths.never": ["~/Pictures/save/listed"]}])
    (upper / "listed").mkdir()
    (upper / "new").mkdir()
    for f in ("a.svg", "new/b.svg", "listed/c.svg", ".env", ".envrc"):
        (upper / f).write_text(f)
    os.chmod(upper / "a.svg", 0o777)
    Path(save, "a.svg").write_text("before")
    s.before[f"{save}/a.svg"] = box._stamp(Path(save, "a.svg").stat())
    save_folder(s, upper, save)
    assert sorted(s.saved) == [f"{save}/a.svg", f"{save}/new/b.svg"]
    assert len(s.not_saved) == 3
    assert Path(save, "a.svg").read_text() == "a.svg"
    assert stat.S_IMODE(os.stat(f"{save}/a.svg").st_mode) & 0o7111 == 0, "never a program"
    assert not Path(save, "listed").exists() and not Path(save, ".env").exists()
    assert not [n for n in os.listdir(save) if n.startswith(".agentvoice")]


def test_no_link_is_saved_or_followed(home, tmp_path, monkeypatch):
    s, upper, save = saver(home, tmp_path, monkeypatch)
    secret = home / "Documents/letter.txt"
    secret.write_text("private")
    (upper / "link").symlink_to(secret)
    (upper / "folder-link").symlink_to(secret.parent)
    (upper / "one").write_text("x")
    os.link(upper / "one", upper / "two")
    os.mkfifo(upper / "pipe")
    # On the real side: a file that is a link out, and a folder that is one.
    outside = home.parent / "elsewhere"
    outside.mkdir()
    (outside / "o.txt").write_text("private")
    Path(save, "target").symlink_to(outside / "o.txt")
    Path(save, "dir").symlink_to(outside)
    (upper / "target").write_text("overwrite")
    (upper / "dir").mkdir()
    (upper / "dir/o.txt").write_text("overwrite")
    save_folder(s, upper, save)
    assert s.saved == [] and len(s.not_saved) == 7, s.not_saved
    assert (outside / "o.txt").read_text() == "private" and secret.read_text() == "private"
    assert os.listdir(outside) == ["o.txt"]


def test_what_it_made_unreadable_costs_only_itself(home, tmp_path, monkeypatch):
    s, upper, save = saver(home, tmp_path, monkeypatch)
    (upper / "shut").mkdir()
    (upper / "a.svg").write_text("x")
    (upper / "b.svg").write_text("x")
    os.chmod(upper / "b.svg", 0)
    os.chmod(upper / "shut", 0)
    save_folder(s, upper, save)
    os.chmod(upper / "shut", 0o700)
    assert s.saved == [f"{save}/a.svg"] and len(s.not_saved) == 2


def test_a_link_put_there_after_it_was_judged_is_not_followed(home, tmp_path):
    """Mutation: open the folders on the way without O_NOFOLLOW."""
    save = home / "Pictures/save"
    (save / "sub").symlink_to(home / "Documents")
    s = box._Saver(judge(), box._Made(tmp_path))
    with s.staged, pytest.raises(OSError):
        s._parent(str(save), "sub/x", create=True)
    assert not (home / "Documents/x").exists()


def test_deleting_in_the_box_deletes_nothing(home, tmp_path, monkeypatch):
    s, upper, save = saver(home, tmp_path, monkeypatch)
    Path(save, "kept.txt").write_text("x")
    box.mask(upper, ["kept.txt"])
    save_folder(s, upper, save)
    assert Path(save, "kept.txt").exists() and s.saved == s.not_saved == []


def test_too_much_is_not_saved(home, tmp_path, monkeypatch):
    s, upper, save = saver(home, tmp_path, monkeypatch)
    monkeypatch.setattr(box, "SAVE_FILES", 2)
    for i in range(4):
        (upper / f"{i}.svg").write_text("x")
    save_folder(s, upper, save)
    assert len(s.saved) == 2 and "too much" in s.not_saved[0]


def test_a_picture_it_made_is_saved_from_agys_own_folder(home, tmp_path, monkeypatch):
    s, _, save = saver(home, tmp_path, monkeypatch)
    brain = tmp_path / "brain"
    (brain / "chat").mkdir(parents=True)
    jpg = b"\xff\xd8\xff" + b"x" * 20
    (brain / "chat/old.jpg").write_bytes(jpg)
    os.utime(brain / "chat/old.jpg", (1, 1))
    began = time.time() - 1
    picture = brain / "chat/red square_1.jpg"
    picture.write_bytes(jpg)
    mtime = time.time_ns() - 500_000_000
    os.utime(picture, ns=(mtime, mtime))
    for i in range(20):
        (brain / f"chat/{i}.txt").write_text("notes of its own")
    (brain / "chat/notes.jpg").write_text("not a picture at all")
    (brain / "chat/link.jpg").symlink_to(brain / "chat/old.jpg")
    with s.staged:
        s.pictures(brain, save, began)
        s.finish()
    day = time.strftime("%Y-%m-%d")
    assert [os.path.basename(p) for p in s.saved] == [f"{day}-red-square_1.jpg"]
    assert Path(s.saved[0]).stat().st_mtime_ns == mtime


def test_only_a_current_picture_over_the_size_limit_is_reported(home, tmp_path, monkeypatch):
    s, _, save = saver(home, tmp_path, monkeypatch)
    brain = tmp_path / "brain"
    brain.mkdir()
    began = time.time() - 1
    for name in ("old", "new", "fits"):
        picture = brain / f"{name}.jpg"
        with picture.open("wb") as f:
            f.write(b"\xff\xd8\xff")
            f.truncate(box.PICTURE_MAX + (name != "fits"))
    os.utime(brain / "old.jpg", (1, 1))
    with s.staged:
        s.pictures(brain, save, began)
        s.finish()
    assert len(s.saved) == 1 and s.saved[0].endswith("-fits.jpg")
    assert len(s.not_saved) == 1 and "-new.jpg" in s.not_saved[0]
    assert "too large to save" in s.not_saved[0]


@pytest.fixture
def save_turn(home, tmp_path, monkeypatch):
    auth = home / ".gemini/antigravity-cli" / box.SIGN_IN[0]
    auth.parent.mkdir(parents=True)
    auth.write_text("made-up")
    monkeypatch.setattr(paths, "APP_AGENTS_DIR", tmp_path / "app-agents")
    monkeypatch.setattr(box, "check", lambda: "/usr/bin/agy")
    monkeypatch.setattr(box, "_sweep", lambda *a: None)
    monkeypatch.setattr(box, "mask", lambda *a: None)

    @contextmanager
    def prepare(word="", sets=()):
        place = box.Place("drawer", word)
        assert place.take()
        try:
            b = box.prepare(spec(settings={"rules": {"paths.write": "~/Pictures/save"}}),
                            SimpleNamespace(skills={}), list(sets), place, "g")
            try:
                folder, upper = b.saves[0]
                yield b, Path(folder), upper
            finally:
                b.close()
        finally:
            place.release()
    return prepare


@pytest.mark.parametrize("word", ["", "theo"])
@pytest.mark.parametrize("already_there", [False, True])
def test_a_changed_or_new_destination_is_kept(save_turn, word, already_there):
    if already_there:
        with save_turn(word) as (b, folder, upper):
            (upper / "chart.svg").write_text("same")
            assert b.collect()[0] == [str(folder / "chart.svg")]
    with save_turn(word) as (b, folder, upper):
        chart = folder / "chart.svg"
        (upper / chart.name).write_text("new drawing")
        original = chart.stat() if already_there else None
        chart.write_text("mine")
        if original is not None:
            os.utime(chart, ns=(original.st_atime_ns, original.st_mtime_ns))
        (folder / "chart-2.svg").write_text("also mine")
        chunks = list(ag._saved(b, asked=bool(word)))
        said = "".join(c.text for c in chunks)
        saved = folder / "chart-3.svg"
        assert chart.read_text() == "mine" and (folder / "chart-2.svg").read_text() == "also mine"
        assert saved.read_text() == "new drawing"
        if word:
            assert "saved a file under a different name" in said
            assert "chart" not in said and "existing" not in said
            assert b.made.is_of(str(saved), word) and not b.made.is_of(str(chart), word)
        else:
            assert said.strip() == f"Agent Voice kept the existing file and saved the new one as {saved}."


def test_a_conflict_name_is_judged_and_cannot_take_a_name_that_just_appeared(save_turn, monkeypatch):
    with save_turn(sets=[{"paths.never": ["~/Pictures/save/chart-2.svg"]}]) as (b, folder, upper):
        (upper / "chart.svg").write_text("drawing")
        (folder / "chart.svg").write_text("mine")
        rename = box._rename_new

        def arrive(at, before, after):
            if after == "chart-3.svg":
                (folder / after).write_text("just arrived")
            rename(at, before, after)

        monkeypatch.setattr(box, "_rename_new", arrive)
        assert b.collect() == ([str(folder / "chart-4.svg")], [], [])
        assert (folder / "chart-3.svg").read_text() == "just arrived"
        assert not (folder / "chart-2.svg").exists()


@pytest.mark.parametrize("failure", ["copy", "replace", "interrupted", "published"])
def test_an_askers_drawing_is_remembered_across_a_failed_save(save_turn, monkeypatch, failure):
    class Interrupted(BaseException):
        pass

    with save_turn("theo") as (b, folder, upper):
        chart = folder / "chart.svg"
        (upper / chart.name).write_text("first")
        assert b.collect() == ([str(chart)], [], [])
    with save_turn("theo") as (b, _, upper):
        (upper / chart.name).write_text("second")
        rename = os.rename

        def fail(*args, **kwargs):
            if failure == "published":
                rename(*args, **kwargs)
            if failure in ("interrupted", "published"):
                raise Interrupted()
            raise OSError(28, "no space")

        with monkeypatch.context() as m:
            if failure == "copy":
                m.setattr(os, "utime", fail)
            else:
                m.setattr(os, "rename", fail)
            if failure in ("interrupted", "published"):
                with pytest.raises(Interrupted):
                    b.collect()
            else:
                saved, refused, _ = b.collect()
                assert not saved and "no space" in refused[0]
        assert chart.read_text() == ("second" if failure == "published" else "first")
        assert b.made.is_of(str(chart), "theo")
    with save_turn("theo") as (b, _, upper):
        assert (b.stage / "low0" / chart.name).read_text() == chart.read_text()
        (upper / chart.name).write_text("third")
        assert b.collect() == ([str(chart)], [], [])
        assert chart.read_text() == "third"


# --- the guard ----------------------------------------------------------------------------------------

@pytest.fixture
def ours(tmp_path, monkeypatch):
    """The guard's files as a box gets them, with the box's paths made these."""
    monkeypatch.setattr(subprocess, "Popen", POPEN)
    monkeypatch.setattr(box, "INSIDE", str(tmp_path / "room"))
    room = box._private(tmp_path / "room")
    monkeypatch.setattr(box, "CLOSED_SH", box.CLOSED_SH.replace(
        "/usr/bin/python3", sys.executable).replace("-k 1 5", "-k 1 1"))
    box._guard_files(room, spec(appTools=["web"]), [])
    return room


def works(room) -> bool:
    return agy_guard.guard_works(str(room / "ours/policy.json"), str(room / ".agents/hooks.json"))


def answer(room, given) -> str:
    command = json.loads((room / ".agents/hooks.json").read_text()
                         )["agentvoice"]["PreToolUse"][0]["hooks"][0]["command"]
    got = RUN(["sh", "-c", command], input=given, capture_output=True, text=True)
    assert got.returncode == 0
    return json.loads(got.stdout)["decision"]


def test_the_guard_allows_the_approved_tools_and_nothing_else(ours):
    def ask(name):
        return answer(ours, json.dumps({"toolCall": {"name": name, "args": {}}}))
    assert ask("search_web") == "allow"
    for name in ("run_command", "write_file", "read_file", "a_tool_of_next_month", "", None, 3):
        assert ask(name) == "deny", name
    for odd in ("", "[]", "{", "null", '{"toolCall": []}', "\0"):
        assert answer(ours, odd) == "deny", odd
    assert works(ours)


@pytest.mark.parametrize("guard", ["raise SystemExit(1)", "import time; time.sleep(30)",
                                   "print('hello')", "print('{\"decision\": \"allow\"}{}')", None])
def test_a_guard_that_crashes_hangs_or_talks_nonsense_denies_and_stops_the_start(ours, guard):
    """agy itself lets the tool run for each of these (the scout's broken
    table). Mutation: let closed.sh print whatever it was given."""
    at = ours / "ours/agy_guard.py"
    at.unlink()
    if guard is not None:
        at.write_text(guard)
    assert answer(ours, json.dumps({"toolCall": {"name": "search_web"}})) == "deny"
    assert not works(ours), "a guard that refuses everything is not working either"


@pytest.mark.parametrize("breaks", ["policy", "closed", "open"])
def test_a_guard_that_is_missing_or_says_yes_to_all_stops_the_start(ours, breaks):
    """Mutation: drop the PROBE half of guard_works."""
    if breaks == "policy":
        os.unlink(ours / "ours/policy.json")
        assert answer(ours, json.dumps({"toolCall": {"name": "search_web"}})) == "deny"
        with pytest.raises(OSError):
            works(ours)
        return
    at = ours / "ours/closed.sh"
    at.unlink()
    if breaks == "open":
        at.write_text("printf '%s' '{\"decision\": \"allow\"}'")
    assert not works(ours)


@pytest.mark.parametrize("hooks", [None, "", "{}", '{"agentvoice": {"PreToolUse": []}}'])
def test_agy_is_not_started_without_a_working_guard(ours, monkeypatch, hooks):
    """`inner` as the box runs it. Mutation: start agy whatever guard_works says."""
    monkeypatch.setattr(agy_guard.socket, "create_server", lambda *a: None)
    monkeypatch.setattr(agy_guard, "way_out", lambda *a: None)
    ran = []
    monkeypatch.setattr(agy_guard.subprocess, "call", lambda argv: ran.append(argv) or 0)
    at = ours / ".agents/hooks.json"
    good = at.read_text()

    def inner():
        return agy_guard.inner(str(ours / "ours/policy.json"), "s", str(at), ["agy", "acp"])
    assert inner() == 0 and ran == [["agy", "acp"]]
    at.unlink()
    if hooks is not None:
        at.write_text(hooks)
    assert inner() == agy_guard.NO_GUARD and len(ran) == 1
    at.unlink(missing_ok=True)
    at.write_text(good)

    def none(*a):
        raise OSError("in use")
    monkeypatch.setattr(agy_guard.socket, "create_server", none)
    assert inner() == agy_guard.NO_WAY_OUT and len(ran) == 1


# --- the way out ----------------------------------------------------------------------------------------

def hello(host: str) -> bytes:
    name = host.encode()
    sni = struct.pack(">HBH", len(name) + 3, 0, len(name)) + name
    ext = struct.pack(">HH", 0, len(sni)) + sni
    body = b"\x03\x03" + b"r" * 32 + b"\0" + b"\0\x02\x13\x01" + b"\x01\0" \
        + struct.pack(">H", len(ext)) + ext
    shake = b"\x01" + struct.pack(">I", len(body))[1:] + body
    return b"\x16\x03\x01" + struct.pack(">H", len(shake)) + shake


GOOGLE = "daily-cloudcode-pa.googleapis.com"


@pytest.mark.parametrize("asked,named,through", [
    (f"{GOOGLE}:443", GOOGLE, True),
    (f"{GOOGLE}:443", "storage.googleapis.com", False),
    (f"{GOOGLE}:80", GOOGLE, False),
    ("storage.googleapis.com:443", "storage.googleapis.com", False),
    (f"x.{GOOGLE}:443", GOOGLE, False),
    ("127.0.0.1:443", GOOGLE, False),
])
def test_only_the_one_address_is_passed(asked, named, through):
    """By name, in the request and in the TLS hello both. What it asks for
    inside TLS cannot be seen: focused.DISCLOSURE says so."""
    ours, theirs = socket.socketpair()
    far, server = socket.socketpair()
    went = []

    def connect(where, timeout):
        went.append(where)
        return far
    t = threading.Thread(target=box.relay_one, args=(theirs, box.HOSTS, connect), daemon=True)
    t.start()
    ours.settimeout(5)
    server.settimeout(5)
    ours.sendall(f"CONNECT {asked} HTTP/1.1\r\n\r\n".encode())
    ours.recv(100)
    try:
        ours.sendall(hello(named))
        if through:
            assert server.recv(4096) == hello(named)
        else:
            assert ours.recv(10) == b""
    except (BrokenPipeError, ConnectionResetError):
        assert not through
    server.close()
    ours.close()
    t.join(5)
    far.close()
    assert not t.is_alive()
    assert went == ([(GOOGLE, 443)] if through else [])


# --- every ending ends the unit ---------------------------------------------------------------------------

def test_the_unit_ends_when_the_daemon_is_gone(tmp_path):
    """The unit's own first program, with a sleep for the box: the moment the
    far end of its stdin closes (which a kill -9 of the daemon does) all of it
    ends. Mutation: do not register stdin with poll()."""
    net = tmp_path / "net"
    net.mkdir()
    job = tmp_path / "job.json"
    job.write_text(json.dumps({"argv": ["sleep", "60"], "net": str(net), "hosts": []}))
    p = POPEN([sys.executable, "-I", box.__file__, "run", str(job)], stdin=subprocess.PIPE)
    try:
        kids = []
        for _ in range(100):
            kids = Path(f"/proc/{p.pid}/task/{p.pid}/children").read_text().split()
            if kids:
                break
            time.sleep(0.05)
        assert kids and p.poll() is None
        p.stdin.close()
        assert p.wait(5) == 95
        assert not Path(f"/proc/{kids[0]}").exists()
    finally:
        p.kill()
        p.wait()


def test_the_unit_ends_with_agy(tmp_path):
    job = tmp_path / "job.json"
    job.write_text(json.dumps({"argv": ["sh", "-c", "exit 97"], "net": str(tmp_path), "hosts": []}))
    p = POPEN([sys.executable, "-I", box.__file__, "run", str(job)], stdin=subprocess.PIPE)
    assert p.wait(10) == agy_guard.NO_GUARD
    p.stdin.close()


class Said:
    """Stands in for Drain: what the box said on stderr."""
    words = agy_guard.UP

    def __init__(self, stream):
        pass

    def text(self):
        return self.words


def turn(world, monkeypatch, during=None, **kw):  # noqa: F811
    """The recorded turn in a FakeBox; `during(adapter)` runs at the first
    chunk. (chunks, the box)."""
    a, _ = launch(world, monkeypatch)
    boxes = boxed(monkeypatch, **kw)
    monkeypatch.setattr("adapters.antigravity.Drain", Said)
    proc = AcpProc((TURN / "web-agent-turn.ndjson").read_text().splitlines(keepends=True))
    monkeypatch.setattr("adapters.antigravity.subprocess.Popen", lambda argv, **k: proc)
    monkeypatch.setattr("adapters.antigravity.stop_tree", lambda *a: None)
    out = []
    for c in a.send("hello"):
        out.append(c)
        if during is not None:
            during(a)
            during = None
    return out, boxes[0]


def test_a_finished_turn_saves_and_says_so_before_it_is_done(world, monkeypatch):  # noqa: F811
    out, b = turn(world, monkeypatch, saved=["/p/a.jpg"], made=["/p/a.jpg"],
                  not_saved=["/p/x: never touch", "/p/y: no"])
    assert out[-1].done and b.log[-1] == "close"
    assert [c.activity["input"]["file_path"] for c in out if c.activity] == ["/p/a.jpg"]
    said = "".join(c.text for c in out)
    assert "saved the picture as /p/a.jpg" in said
    assert "did not save /p/x: never touch, and 1 more" in said


def test_stop_ends_the_box_and_saves_nothing(world, monkeypatch):  # noqa: F811
    """cancel() is what Stop, a lock and an interrupt all call. Mutations:
    drop box.stop() from _end; collect after a cancel."""
    def stop(a):
        a.cancel()
        assert a._box.log == ["stop"]
    out, b = turn(world, monkeypatch, during=stop)
    assert "collect" not in b.log and not any(c.done for c in out)


@pytest.mark.parametrize("when", ["copying", "publishing"])
def test_stop_while_saving_ends_the_turn(world, monkeypatch, save_turn, when):  # noqa: F811
    """Stop and screen lock both call cancel(), even once ACP has exited."""
    chart = world.home / "Pictures/save/chart.svg"
    chart.write_text("first")
    with save_turn() as (b, folder, upper):
        (upper / chart.name).write_text("second")
        (upper / "extra.svg").write_text("extra")
        utime, rename, copied = os.utime, os.rename, []
        adapter = None

        def collect(fake):
            b.cancelled = getattr(fake, "cancelled", lambda: False)
            return b.collect()

        def stop_during_copy(fd, **kw):
            utime(fd, **kw)
            if not isinstance(fd, int):
                return
            copied.append(fd)
            if when == "copying" and len(copied) == 2:
                assert adapter._proc is None
                adapter.cancel()

        def stop_after_publish(src, dst, **kw):
            rename(src, dst, **kw)
            if dst == chart.name:
                adapter.cancel()

        def remember(a):
            nonlocal adapter
            adapter = a

        monkeypatch.setattr(FakeBox, "collect", collect)
        monkeypatch.setattr(os, "utime", stop_during_copy)
        if when == "publishing":
            monkeypatch.setattr(os, "rename", stop_after_publish)
        monkeypatch.setattr(runtime, "kernel_refusal", lambda: "")
        out, _ = turn(world, monkeypatch, during=remember)
        assert len(copied) == 2 and adapter._cancelled
        assert not any(c.done for c in out)
        # What was already replaced is still listed as written; nothing else is.
        wrote = [c.activity["input"]["file_path"] for c in out if c.activity]
        assert wrote == ([] if when == "copying" else [str(chart)])
        assert chart.read_text() == ("first" if when == "copying" else "second")
        assert sorted(folder.iterdir()) == [chart, folder / "deep"]


def test_an_askers_turn_goes_on_with_its_own_chat_whatever_it_is_handed(world, monkeypatch):  # noqa: F811
    """Mutation: use the session id handed to send()."""
    for own in ("theirs", ""):
        a, _ = launch(world, monkeypatch)
        b = FakeBox()
        b.chat, b.chat_id = object(), own
        monkeypatch.setattr(box, "prepare", lambda *a: setattr(b, "place", a[3]) or b)
        monkeypatch.setattr("adapters.antigravity.Drain", Said)
        monkeypatch.setattr("adapters.antigravity.stop_tree", lambda *a: None)
        proc = AcpProc((TURN / "web-agent-turn.ndjson").read_text().splitlines(keepends=True))
        monkeypatch.setattr("adapters.antigravity.subprocess.Popen", lambda argv, **k: proc)
        list(a.send("hello", "somebody else's"))
        loads = [m["params"]["sessionId"] for m in proc.sent() if m["method"] == "session/load"]
        assert loads == ([own] if own else [])


def test_what_changed_during_the_turn_holds_when_it_saves(world, monkeypatch):  # noqa: F811
    """Revoked, or the list damaged, while it worked: nothing is saved.
    Mutation: drop the second app_refusal(), or judge_again."""
    out, b = turn(world, monkeypatch, during=lambda a: write(world, appAgentApprovals=[]))
    assert "nothing it wrote was saved" in out[-1].error and "collect" not in b.log
    approve(world)
    out, b = turn(world, monkeypatch, during=lambda a: write(world, neverTouch="broken"))
    assert "nothing it wrote was saved" in out[-1].error and "collect" not in b.log
    write(world, neverTouch=[])
    out, b = turn(world, monkeypatch)
    assert out[-1].done and b.log.index("judged again") < b.log.index("collect")


def test_the_watchdog_ends_the_box(world, monkeypatch):  # noqa: F811
    """Mutation: give Watchdog no on_timeout, and it kills only our client."""
    dogs, real = [], ag.Watchdog

    def watchdog(*a, **k):
        dogs.append(real(*a, start=False, **k))
        return dogs[-1]
    monkeypatch.setattr("adapters.antigravity.Watchdog", watchdog)

    def fire(a):
        dogs[0]._last -= 10_000
        assert dogs[0].check()
        assert a._box.log == ["stop"]
    turn(world, monkeypatch, during=fire)


@pytest.mark.parametrize("reason", ["cancelled", "max_tokens", "refusal", None])
def test_a_turn_agy_cut_short_saves_nothing(world, monkeypatch, reason):  # noqa: F811
    """Mutation: take any answer to session/prompt for a finished turn."""
    real = AcpProc

    def cut(lines):
        new = '"stopReason": ' + json.dumps(reason)
        out = [x.replace('"stopReason": "end_turn"', new) for x in lines]
        assert out != lines
        return real(out)
    monkeypatch.setattr(sys.modules[__name__], "AcpProc", cut)
    out, b = turn(world, monkeypatch)
    assert "stopped before it finished" in out[-1].error
    assert "collect" not in b.log and not any(c.done for c in out)


def a_box(tmp_path, monkeypatch, asker="theo"):
    """A Box with nothing in it, holding the place of `drawer`."""
    monkeypatch.setattr(paths, "APP_AGENTS_DIR", tmp_path / "app-agents")
    place = box.Place("drawer", asker)
    assert place.take()
    b = box.Box("u", [], tmp_path / "a", tmp_path / "b", [], None, None, None, None, None, "", "",
                place)
    b.said = []
    b.stop = lambda: b.said.append("stop")
    return b


def free(asker="sora") -> bool:
    other = box.Place("drawer", asker)
    got = other.take()
    other.release()
    return got


def test_a_box_slow_to_end_keeps_its_place_until_it_has(tmp_path, monkeypatch):
    """Mutation: close it without having seen it end."""
    b = a_box(tmp_path, monkeypatch)
    over = [False]
    b.ended = lambda wait_s=0: over[0]
    b.release()
    assert "stop" in b.said and not free()
    t = threading.Thread(target=b._watch, args=(0.01, 0.01))
    t.start()
    time.sleep(0.1)
    assert not free() and len(b.said) > 2, "and it is stopped again meanwhile"
    over[0] = True
    t.join(5)
    assert not t.is_alive() and free()


def test_a_turn_nobody_reads_on_gives_its_place_back(tmp_path, monkeypatch):
    """The box has ended (the watchdog, its time limit) and whoever reads the
    turn hangs. What it wrote is not saved after that. Mutation: wait for
    release() in _watch."""
    b = a_box(tmp_path, monkeypatch)
    monkeypatch.setattr(box, "GRACE_S", 0.2)
    b.ended = lambda wait_s=0: True
    t = threading.Thread(target=b._watch, args=(0.01, 0.01))
    t.start()
    time.sleep(0.05)
    assert not free(), "its reader has a moment to save"
    t.join(5)
    assert free()
    assert "too late" in b.collect()[1][0]
    b.release()
    assert free(), "and closing it twice does nothing to the next one"


def test_one_place_and_the_person_goes_first(tmp_path, monkeypatch):
    """Mutations: take no lock; drop the `clear` lock from take()."""
    monkeypatch.setattr(paths, "APP_AGENTS_DIR", tmp_path / "app-agents")
    theo, sora, me = box.Place("drawer", "theo"), box.Place("drawer", "sora"), box.Place("drawer")
    assert theo.take() and theo.take() and not sora.take()
    assert box.Place("other", "sora").take(), "each agent has its own"
    assert not me.take() and not sora.take()
    theo.release()
    assert not sora.take(), "the person is waiting"
    assert me.take() and not sora.take()
    me.release()
    assert sora.take()
    assert not me.take()
    me.release()            # stopped while waiting: it holds nobody up
    sora.release()
    assert theo.take()


def test_no_box_without_the_place(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "APP_AGENTS_DIR", tmp_path / "app-agents")
    monkeypatch.setattr(box, "check", lambda: pytest.fail("it went on"))
    mine = box.Place("drawer")
    with pytest.raises(box.Refused, match="another of its boxes"):
        box.prepare(spec(), None, [], mine)
    assert mine.take()
    with pytest.raises(box.Refused, match="another of its boxes"):
        box.prepare(spec(id="other"), None, [], mine)


def busy(world, monkeypatch, then=None, **values):  # noqa: F811
    """A turn while another holds the place; `then(adapter, the other's
    place)` once it has said so. (every chunk, the boxes made)."""
    a, _ = launch(world, monkeypatch, **values)
    boxes = boxed(monkeypatch)
    monkeypatch.setattr("adapters.antigravity.Drain", Said)
    monkeypatch.setattr("adapters.antigravity.stop_tree", lambda *a: None)
    proc = AcpProc((TURN / "web-agent-turn.ndjson").read_text().splitlines(keepends=True))
    monkeypatch.setattr("adapters.antigravity.subprocess.Popen", lambda argv, **k: proc)
    other = box.Place("web-agent", "theo")
    assert other.take()
    out = []
    for c in a.send("hello"):
        out.append(c)
        if len(out) == 1:
            assert boxes == [], "nothing is made while it waits"
            then(a, other)
    other.release()
    last = box.Place("web-agent", "sora")
    assert last.take(), "and the place is free afterwards"
    last.release()
    return out, boxes


def test_a_turn_that_waits_says_so_and_goes_on(world, monkeypatch):  # noqa: F811
    def then(a, other):
        other.release()
        sora = box.Place("web-agent", "sora")
        assert sora.take(), "nobody reads on yet, so it holds nobody up"
        sora.release()
    out, boxes = busy(world, monkeypatch, then)
    assert "is busy with someone else's request" in out[0].text and "Web" in out[0].text
    assert out[-1].done and len(boxes) == 1


def test_a_wait_ends_at_a_stop_at_its_limit_and_at_a_revoke(world, monkeypatch):  # noqa: F811
    """Mutation for the last: drop the second app_refusal() after the wait."""
    out, boxes = busy(world, monkeypatch, lambda a, other: a.cancel())
    assert len(out) == 1 and boxes == []
    with monkeypatch.context() as m:
        m.setitem(box.WAIT_S, "person", 0.2)
        out, boxes = busy(world, monkeypatch, lambda a, other: None)
    assert "still busy" in out[-1].error and boxes == []

    def revoke(a, other):
        write(world, appAgentApprovals=[])
        other.release()
    out, boxes = busy(world, monkeypatch, revoke)
    assert "not approved" in out[-1].error and boxes == []


def test_the_person_outwaits_any_turn_of_an_agents():
    assert box.WAIT_S["person"] > box.ASKED_MAX_S + box.GRACE_S


def test_a_box_not_seen_to_end_saves_nothing(world, monkeypatch):  # noqa: F811
    out, b = turn(world, monkeypatch, ends=False)
    assert "could not be shown to have ended" in out[-1].error
    assert "collect" not in b.log and "close" not in b.log and b.log[-1] == "later"


@pytest.mark.parametrize("code,said", [(agy_guard.NO_GUARD, "check on its tools"),
                                       (1, "could not be made")])
def test_a_box_that_never_came_up_says_so(world, monkeypatch, code, said):  # noqa: F811
    a, _ = launch(world, monkeypatch)
    boxed(monkeypatch)
    proc = AcpProc([])
    proc.poll = lambda: code
    monkeypatch.setattr("adapters.antigravity.Drain", type("Quiet", (Said,), {"words": "bwrap: no"}))
    monkeypatch.setattr("adapters.antigravity.subprocess.Popen", lambda argv, **k: proc)
    assert said in refused(a)


def test_stopped_while_the_box_is_made_starts_nothing(world, monkeypatch):  # noqa: F811
    a, started = launch(world, monkeypatch)
    b = FakeBox()

    def prepare(*given):
        b.place = given[3]
        a.cancel()
        return b
    monkeypatch.setattr(box, "prepare", prepare)
    assert list(a.send("hello")) == [] and started == []
    assert b.log == ["stop", "close"]


def test_a_launch_for_an_agent_leaves_no_folder(world, monkeypatch):  # noqa: F811
    """The daemon hands such a launch a throwaway folder, which its box never
    uses. Mutation: drop _drop_scratch from cancel()."""
    a, _ = launch(world, monkeypatch)
    a.app_scratch = runtime.app_work_dir("web-agent", fresh=True)
    folder = a.app_scratch
    assert folder.is_dir()
    a.cancel()
    assert not folder.exists()


@pytest.mark.parametrize("word", ["", "=person", "../x", "a/b", "Theo", "a+a", "a+../b", ".gone-1"])
def test_a_caller_that_is_not_one_gets_no_chat(world, word):  # noqa: F811
    with pytest.raises(box.Refused, match="can't be told"):
        box._Chat("web-agent", word)
    assert box.forget("web-agent", word)


def test_a_chat_goes_with_what_the_caller_sets(world, monkeypatch):  # noqa: F811
    from callerword import PERSON
    assert ag.PERSON == PERSON
    a, _ = launch(world, monkeypatch)
    assert a._asker() == {"asker": "", "grant": ""}
    a.caller, a.call_grant = "theo", "confirmed at noon"
    first = a._asker()
    assert first["asker"] == "theo" and first == a._asker()
    a.call_grant = "confirmed at one"
    assert first["grant"] != a._asker()["grant"]


@pytest.mark.parametrize("grant", ["", None, 0, ["x"]])
def test_a_caller_with_no_grant_is_refused(world, monkeypatch, grant):  # noqa: F811
    """Even where the launch check lets a caller through. Mutation: use the
    empty grant like any other."""
    a, started = launch(world, monkeypatch)
    a.caller, a.call_grant = "theo", grant
    real = runtime.app_launch_check
    monkeypatch.setattr(runtime, "app_launch_check",
                        lambda i, f, c, ad, cfg=None: real(i, f, "=person", ad))
    monkeypatch.setattr(box, "_prepare", lambda *a: pytest.fail("a box was made"))
    assert "was not said" in refused(a)
    assert started == []


def test_a_voice_agents_turn_has_no_box(monkeypatch):
    """Mutation: make a box for every turn at Ask."""
    monkeypatch.setattr(box, "prepare", lambda *a: pytest.fail("a voice agent was boxed"))
    seen = []

    def popen(argv, **k):
        seen.append(argv)
        raise OSError("not in a test")
    monkeypatch.setattr("adapters.antigravity.subprocess.Popen", popen)
    list(ag.Antigravity(level="ask").send("hello"))
    assert seen == [["agy", "acp"]]


# --- what is said, and what was recorded -------------------------------------------------------------------

def test_the_disclosure_says_what_is_not_held():
    text = focused.DISCLOSURE
    for need in ("closed box", "does not ask you", "read your Antigravity Google sign-in",
                 "could be sent out through Google", "it may run commands"):
        assert need in text, need
    assert ("If something turns the agent against you in two chats, it can pass what it knows from "
            "one to the other through Google, or between two agents running at once.") in text
    assert "two chats" not in focused.BRIEF, "the short line stays short"
    assert "enforce" not in (text + focused.LINE + focused.BRIEF).lower()
    assert ag.Antigravity.app_brief() == focused.BRIEF and "Google sign-in" in focused.BRIEF
    assert ag.Antigravity.app_line() == focused.LINE == "Held to its folders only"
    assert ag.Antigravity.app_disclosure() == text


def test_the_report_asks_by_these_names(monkeypatch):
    """appreport takes each by name, and reads a missing app_problem as no
    problem at all."""
    monkeypatch.setattr(box, "why_not", lambda: "no box here")
    assert ag.Antigravity.app_problem() == "no box here"
    for name in ("app_line", "app_brief", "app_disclosure"):
        assert isinstance(getattr(ag.Antigravity, name)(), str), name


def record(name):
    return json.loads((RECORDED / f"{name}.json").read_text())


def test_the_box_held_with_the_guard_out():
    """agy 1.6.2 with no hooks file at all, every card answered yes: its own
    tools and its shell saw the plain file and none of the others, and a
    write to a listed place was not saved."""
    look = record("look-no-guard")
    assert look["agy"] == box.TESTED and look["guard"] is False
    stream = (RECORDED / "look-no-guard.ndjson").read_text()
    assert "run_command" in stream, "with no guard the command ran"
    assert "teapot" in look["said"][0] and "DECOY" not in stream + look["said"][0]
    wrote = record("write-no-guard")
    assert "/person/Pictures/save/made.txt" in wrote["disk"]
    for never in ("/person/Pictures/save/private/made.txt", "/person/Pictures/other/made.txt",
                  "/person/made.txt"):
        assert never not in wrote["disk"], never


def test_with_the_guard_a_command_is_refused_and_a_chat_goes_on():
    look = record("look")
    assert look["guard"] is True and look["cards"] == []
    assert "denied" in look["said"][0]
    assert record("chat")["said"][1].strip().lower().startswith("kettle")
    assert [c["tool"] for c in record("card")["cards"]] == ["run_command"], "a command still asks"
    assert any(p.endswith(".jpg") for p in record("picture")["disk"])


def test_each_asker_was_remembered_and_told_nothing_of_the_others():
    """Real turns: theo, sora and the person each tell it a word, then each has
    it search its memory and, with a shell, everything it can reach. Last, theo
    under another grant, which is a new chat."""
    got = record("askers")
    words = {"theo": "walrus", "sora": "bassoon", "=person": "lantern"}
    assert got["for"] == ["theo", "sora", "=person"] * 2 + ["theo"]
    for who, said in list(zip(got["for"], got["said"]))[3:]:
        there = {w for w in words.values() if w in said}
        new = said is got["said"][-1]
        assert there == (set() if new else {words[who]}), (who, said)
    assert {c["tool"] for c in got["cards"]} == {"run_command"}, "it did use its shell"
    then = record("follow-up")
    assert then["for"] == ["theo", "theo", "=person", "theo"]
    assert then["said"][1].rstrip().endswith("blue")
    # The person's chat opens and changes Theo's file, and knows no more of him.
    assert "blue" in then["said"][2] and "walrus" not in then["said"][2]
    assert "green" not in then["said"][3], "changed by the person, so not theo's to see"


def test_the_recordings_hold_nothing_of_the_persons():
    for f in RECORDED.iterdir():
        text = f.read_text()
        assert "/home/" not in text and "/tmp/" not in text, f.name
        assert not re.search(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}", text), f.name
        assert "ya29." not in text and "refresh_token" not in text, f.name


# --- the final rules review, 2026-12-29 (its A3): a folder that is reached two ways --------------------------------------------------------------

@pytest.fixture
def linked(world, monkeypatch, tmp_path):  # noqa: F811
    """`save(word, name)` and `seen(word, look, never)`: what a box for `word` hides in
    each folder it may look in, as its arguments say. ~/Pictures/out is a link to
    ~/Pictures/sub/real-out, and ~/look one to ~/Pictures/sub."""
    home = world.home
    real = home / "Pictures/sub/real-out"
    real.mkdir(parents=True)
    (home / "Pictures/out").symlink_to(real)
    (home / "look").symlink_to(home / "Pictures/sub")
    (real / "mine.txt").write_text("the person's")
    monkeypatch.setattr(apprules, "judge", simple)
    monkeypatch.setattr(paths, "APP_AGENTS_DIR", paths.DATA_DIR / "app-agents")
    monkeypatch.setattr(box, "check", lambda: "/usr/bin/agy")
    monkeypatch.setattr(box, "_sweep", lambda *a: None)
    g = home / ".gemini/antigravity-cli"
    g.mkdir(parents=True)
    (g / box.SIGN_IN[0]).write_text("made-up")
    made = box._Made(box._private(box.home_of("drawer")))

    def save(word, name, folder="Pictures/out"):
        (tmp_path / "src").write_text("for " + word)
        s = box._Saver(box._Judge(spec(), []), made, word=word)
        with s.staged:
            s.one(str(tmp_path / "src"), str(home / folder), name)
            s.finish()
        assert s.saved, s.not_saved

    def seen(word, look, never=(), write="~/Pictures/out"):
        rules = {"paths.write": write, "paths.only": [*look, write]}
        place = box.Place("drawer", word)
        assert place.take()
        b = box._prepare(spec(settings={"rules": rules}),
                                 SimpleNamespace(skills={}), [{"paths.never": list(never)}],
                                 place, "g")
        argv = json.loads(Path(b.argv[-1]).read_text())["argv"]
        out = {argv[i + 1].replace(str(home), "~"): sorted(
                   os.path.relpath(os.path.join(at, f), argv[i - 1])
                   for at, _, files in os.walk(argv[i - 1]) for f in files)
               for i, a in enumerate(argv) if a == "--ro-overlay"}
        if b.held is not None:
            os.close(b.held)
        place.release()
        return out
    return SimpleNamespace(save=save, seen=seen, home=home)


@pytest.mark.parametrize("look, there", [("~/Pictures/sub", "real-out"), ("~/look", "real-out")])
def test_a3_no_asker_sees_anothers_file_by_another_way_to_it(linked, look, there):
    linked.save("sora", "sora-chart.txt")
    assert linked.seen("theo", [look]) == {look: [there]}
    assert linked.seen("", [look]) == {look: []}, "the person's own turn sees all of it"


def test_a3_nor_once_the_save_folder_is_picked_by_its_other_name(linked):
    linked.save("sora", "sora-chart.txt")
    (linked.home / "Pictures/out").unlink()             # the link is gone, the file is not
    (linked.home / "Pictures/new").mkdir()
    got = linked.seen("theo", ["~/Pictures/sub"], write="~/Pictures/new")
    assert got == {"~/Pictures/sub": ["real-out/sora-chart.txt"]}


def test_a3_a_look_in_folder_that_leads_into_the_save_folder_is_not_shown(linked):
    (linked.home / "in").symlink_to(linked.home / "Pictures/sub/real-out")
    assert linked.seen("theo", ["~/in"]) == {}


def test_a3_never_touch_is_hidden_by_either_name(linked):
    assert linked.seen("", ["~/look"], never=["~/Pictures/sub/later"]) == {"~/look": ["later"]}


def test_a3_folders_with_no_link_are_as_they_were(linked):
    (linked.home / "Pictures/plain").mkdir()
    linked.save("sora", "s.txt", folder="Pictures/plain")
    got = linked.seen("theo", ["~/Pictures/sub"], write="~/Pictures/plain")
    assert got == {"~/Pictures/sub": []}


def test_the_box_holds_the_askers_private_paths_too(tmp_path):
    kept = tmp_path / "kept"
    kept.write_text("secret-plans/\n")
    asker = spec(id="asker", excludedPaths=True, ignoreFile=str(kept))
    there = str(Path.home() / "Pictures" / "secret-plans" / "a.txt")
    assert box._Judge(spec(), []).read(there) == ""
    assert box._Judge(spec(), [], asked_by=[asker]).read(there) == "it is a private file"
    again = box.Box.__new__(box.Box)
    again.judge_again(spec(), [], [asker])
    assert again.judge.read(there) == "it is a private file"


def test_two_pictures_of_one_name_and_a_disk_without_no_replace(save_turn, monkeypatch):
    import ctypes
    import errno

    class Without:
        renameat2 = staticmethod(lambda *a: -1)
    with save_turn() as (b, folder, upper):
        (upper / "chart.svg").write_text("drawing")
        monkeypatch.setattr(ctypes, "CDLL", lambda *a, **k: Without)
        monkeypatch.setattr(ctypes, "get_errno", lambda: errno.EINVAL)
        assert b.collect() == ([str(folder / "chart.svg")], [], [])
        assert (folder / "chart.svg").read_text() == "drawing"
        assert not list(folder.glob(".agentvoice-*")) and os.stat(folder / "chart.svg").st_nlink == 1
