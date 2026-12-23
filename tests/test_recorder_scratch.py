"""The recorder scripts remove only what they made (G3 round 2).

tests/fixtures/resume/record-claude.sh and bench/app-agents/
record-tools-turn.sh, record-skill-turn.sh, record-crew-out-turn.sh,
record-rule-turn.sh and probe-messaging-socket.sh each make their scratch folder with
bench/scratch_pin.py (realpath, then mkdtemp inside /tmp or a folder of
yours there) and remove through a descriptor on it, checked against the
device and inode it had when made, never following a link.

Nothing here takes a turn or starts Claude Code: each script runs with a
scratch HOME whose sign-in is a fake that has expired, a `jq` on PATH that
says so (and swaps a folder for a link to a decoy first, the way a
misbehaving process could), and for the probe an `env` and `sleep` that do
nothing. Every decoy is a folder this test made in its own scratch folder,
and each test checks that every file in its decoys is still there.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
PIN = ROOT / "bench" / "scratch_pin.py"
SCRIPTS = {
    "record-claude": ROOT / "tests" / "fixtures" / "resume" / "record-claude.sh",
    "record-tools": ROOT / "bench" / "app-agents" / "record-tools-turn.sh",
    "record-skill": ROOT / "bench" / "app-agents" / "record-skill-turn.sh",
    "record-crew-out": ROOT / "bench" / "app-agents" / "record-crew-out-turn.sh",
    "record-rule": ROOT / "bench" / "app-agents" / "record-rule-turn.sh",
    "probe-messaging": ROOT / "bench" / "app-agents" / "probe-messaging-socket.sh",
}
FAKE_JQ = r"""#!/bin/bash
# The sign-in has no time left. Before saying so, swap the scratch folder
# ($SWAP=top) or its claude/ folder ($SWAP=sub) for a link to $DECOY.
last="${@: -1}"
case "$last" in
  */.credentials.json)
    d=$(dirname "$last"); s=$(dirname "$d")
    case "$SWAP" in
      sub) mv "$d" "$d.moved" && ln -s "$DECOY" "$d" ;;
      top) mv "$s" "$s.moved" && ln -s "$DECOY" "$s" ;;
    esac
    echo 0 ;;
  *) echo 0.1 ;;
esac
"""
FAKE_ENV = r"""#!/bin/bash
# Stands in for `env -i ... claude`: runs nothing. The first time, swaps the
# probe's folder ($SWAP=sub) or the scratch folder ($SWAP=top) for a link.
for a in "$@"; do case "$a" in HOME=*) r=$(dirname "${a#HOME=}") ;; esac; done
[ -e "$FAKEBIN/.swapped" ] && exit 0
touch "$FAKEBIN/.swapped"
case "$SWAP" in
  sub) mv "$r" "$r.moved" && ln -s "$DECOY" "$r" ;;
  top) s=$(dirname "$r"); mv "$s" "$s.moved" && ln -s "$DECOY" "$s" ;;
esac
exit 0
"""


@pytest.fixture
def box(short_tmp):
    if not os.path.realpath(short_tmp).startswith("/tmp/"):
        pytest.skip("the recorders take a parent folder under /tmp")
    return Path(os.path.realpath(short_tmp))


def _decoy(where: Path) -> Path:
    d = where / "decoy"
    (d / "claude").mkdir(parents=True)
    (d / "keep.txt").write_text("keep")
    (d / ".credentials.json").write_text("not the copy")
    (d / "claude" / ".credentials.json").write_text("not the copy either")
    return d


def _intact(d: Path):
    assert (d / "keep.txt").read_text() == "keep"
    assert (d / ".credentials.json").read_text() == "not the copy"
    assert (d / "claude" / ".credentials.json").read_text() == "not the copy either"


def pin(*args):
    return subprocess.run([sys.executable, "-I", "-B", str(PIN), *map(str, args)],
                          capture_output=True, text=True, timeout=30)


def made(parent, prefix="t."):
    r = pin("make", parent, prefix)
    assert r.returncode == 0, r.stderr
    dev, ino, path = r.stdout.rstrip("\n").split(" ", 2)
    return dev, ino, Path(path)


# --- the helper -----------------------------------------------------------

def test_a_folder_made_in_a_decoy_parent_is_the_only_thing_removed(box):
    decoy = _decoy(box)
    dev, ino, s = made(decoy)
    assert s.parent == decoy and s.name.startswith("t.")
    assert oct(s.stat().st_mode & 0o777) == "0o700"
    (s / "a" / "b").mkdir(parents=True)
    (s / "a" / "b" / "f").write_text("x")
    os.symlink(decoy, s / "link")
    assert pin("remove", dev, ino, s).returncode == 0
    assert not s.exists()
    _intact(decoy)


def test_a_scratch_folder_swapped_for_a_link_is_left_alone(box):
    decoy = _decoy(box)
    dev, ino, s = made(box)
    s.rename(box / "moved")
    os.symlink(decoy, s)
    r = pin("remove", dev, ino, s)
    assert r.returncode == 3, r.stderr
    assert pin("forget", dev, ino, s, ".credentials.json").returncode == 3
    _intact(decoy)
    assert (box / "moved").is_dir()


def test_a_scratch_folder_swapped_for_another_folder_is_left_alone(box):
    decoy = _decoy(box)
    dev, ino, s = made(box)
    s.rename(box / "moved")
    decoy.rename(s)
    r = pin("remove", dev, ino, s)
    assert r.returncode == 3, r.stderr
    assert "no longer the folder" in r.stderr
    assert pin("forget", dev, ino, s, "claude/.credentials.json").returncode == 3
    _intact(s)


def test_the_copy_is_not_removed_through_a_claude_folder_swapped_for_a_link(box):
    decoy = _decoy(box)
    dev, ino, s = made(box)
    (s / "claude").mkdir()
    (s / "claude" / ".credentials.json").write_text("copy")
    (s / "claude").rename(s / "claude.moved")
    os.symlink(decoy, s / "claude")
    r = pin("forget", dev, ino, s, "claude/.credentials.json")
    assert r.returncode == 3, r.stderr
    _intact(decoy)
    # the real copy goes with the folder this script made
    assert pin("remove", dev, ino, s).returncode == 0
    assert not s.exists()
    _intact(decoy)


def test_forget_unlinks_the_copy_in_the_folder_made(box):
    dev, ino, s = made(box)
    (s / "claude").mkdir()
    (s / "claude" / ".credentials.json").write_text("copy")
    assert pin("forget", dev, ino, s, "claude/.credentials.json").returncode == 0
    assert not (s / "claude" / ".credentials.json").exists()
    assert pin("forget", dev, ino, s, "claude/.credentials.json").returncode == 0
    assert pin("forget", dev, ino, s, "../x").returncode == 2
    assert pin("remove", dev, ino, s).returncode == 0


def test_a_parent_given_as_tmp_slash_makes_a_new_folder_in_tmp_and_removes_only_it(box):
    _decoy(box)
    dev, ino, s = made("/tmp/", "agentvoice-pin-test.")
    try:
        assert s.parent == Path("/tmp")
        assert pin("remove", dev, ino, s).returncode == 0
        assert not s.exists()
        _intact(box / "decoy")
    finally:
        shutil.rmtree(s, ignore_errors=True)


@pytest.mark.parametrize("parent", ["/tmp/x/../../decoy", "/", "/usr", "/tmp/../usr", "/proc"])
def test_a_parent_outside_tmp_or_not_ours_is_refused(box, parent):
    r = pin("make", parent, "t.")
    assert r.returncode == 2, r.stdout
    assert r.stdout == ""


def test_a_link_in_tmp_to_outside_it_is_refused_as_a_parent(box):
    os.symlink("/usr", box / "out")
    r = pin("make", box / "out", "t.")
    assert r.returncode == 2 and "resolves to /usr" in r.stderr


def test_dots_resolve_before_the_folder_is_made(box):
    decoy = _decoy(box)
    dev, ino, s = made(f"{box}/x/../decoy")
    assert s.parent == decoy
    assert not (box / "x").exists()
    assert pin("remove", dev, ino, s).returncode == 0
    _intact(decoy)


# --- the scripts ----------------------------------------------------------

def _run(name, parent, box, swap="none"):
    script = SCRIPTS[name]
    text = script.read_text()
    # never run a script that could remove the path it is given
    assert "scratch_pin.py" in text and 'rm -rf "$S"' not in text \
        and 'rm -rf "$R"' not in text, f"{script} removes a given path"
    home = box / "home"
    (home / ".claude").mkdir(parents=True, exist_ok=True)
    (home / ".claude" / ".credentials.json").write_text('{"claudeAiOauth":{"expiresAt":0}}')
    fakebin = box / "fakebin"
    fakebin.mkdir(exist_ok=True)
    for tool, body in (("jq", FAKE_JQ), ("env", FAKE_ENV), ("sleep", "#!/bin/bash\nexit 0\n")):
        (fakebin / tool).write_text(body)
        (fakebin / tool).chmod(0o755)
    env = {"PATH": f"{fakebin}:/usr/bin:/bin", "HOME": str(home), "LANG": "C.UTF-8",
           "AGENTVOICE_PY": sys.executable, "SWAP": swap, "DECOY": str(box / "decoy"),
           "FAKEBIN": str(fakebin)}
    args = [str(parent)] if name == "probe-messaging" else [str(parent), str(box / "out.json")]
    if name == "record-rule":
        args.insert(0, "read")          # the case it records
    r = subprocess.run(["/bin/bash", str(script), *args], env=env, capture_output=True,
                       text=True, timeout=120, cwd=box)
    assert not (box / "out.json").exists()
    return r


def _expected(name):
    return 0 if name == "probe-messaging" else 3


@pytest.mark.parametrize("name", sorted(SCRIPTS))
def test_a_script_given_a_decoy_parent_removes_only_its_own_folder(box, name):
    decoy = _decoy(box)
    r = _run(name, decoy, box)
    assert r.returncode == _expected(name), r.stdout + r.stderr
    _intact(decoy)
    assert sorted(p.name for p in decoy.iterdir()) == [".credentials.json", "claude", "keep.txt"]


@pytest.mark.parametrize("name", sorted(SCRIPTS))
def test_a_script_given_dots_into_a_decoy_removes_only_its_own_folder(box, name):
    decoy = _decoy(box)
    r = _run(name, f"{box}/x/../decoy", box)
    assert r.returncode == _expected(name), r.stdout + r.stderr
    _intact(decoy)
    assert sorted(p.name for p in decoy.iterdir()) == [".credentials.json", "claude", "keep.txt"]


@pytest.mark.parametrize("name", sorted(SCRIPTS))
def test_a_script_whose_folder_is_swapped_for_a_link_removes_nothing_through_it(box, name):
    decoy = _decoy(box)
    parent = box / "parent"
    parent.mkdir()
    r = _run(name, parent, box, swap="top")
    assert r.returncode == _expected(name), r.stdout + r.stderr
    _intact(decoy)
    assert "no longer the folder" in r.stderr or "without following a link" in r.stderr
    moved = [p for p in parent.iterdir() if p.name.endswith(".moved")]
    assert len(moved) == 1   # what it made, kept, since its name now names a link


@pytest.mark.parametrize("name", sorted(SCRIPTS))
def test_a_script_whose_inner_folder_is_swapped_for_a_link_removes_nothing_through_it(box, name):
    decoy = _decoy(box)
    parent = box / "parent"
    parent.mkdir()
    r = _run(name, parent, box, swap="sub")
    assert r.returncode == _expected(name), r.stdout + r.stderr
    _intact(decoy)
    assert sorted(p.name for p in decoy.iterdir()) == [".credentials.json", "claude", "keep.txt"]
    assert list(parent.iterdir()) == []   # its own folder, the link and all, is gone


@pytest.mark.parametrize("name", sorted(SCRIPTS))
def test_a_script_given_tmp_slash_removes_only_its_own_folder(box, name):
    _decoy(box)
    prefix = {"record-claude": "record-claude.", "record-tools": "record-tools.",
              "record-skill": "record-skill.", "record-crew-out": "record-crew-out.",
              "record-rule": "record-rule.",
              "probe-messaging": "probe-messaging."}[name]
    before = {p for p in os.listdir("/tmp") if p.startswith(prefix)}
    r = _run(name, "/tmp/", box)
    assert r.returncode == _expected(name), r.stdout + r.stderr
    _intact(box / "decoy")
    assert box.is_dir()
    assert {p for p in os.listdir("/tmp") if p.startswith(prefix)} == before


@pytest.mark.parametrize("name", sorted(SCRIPTS))
def test_a_script_refuses_a_parent_outside_tmp(box, name):
    r = _run(name, "/tmp/x/../../decoy", box)
    assert r.returncode == 2, r.stdout + r.stderr
    assert "resolves to /decoy" in r.stderr
