"""A listing or search made up at random, run the way Claude Code runs it, and
judged: one that reaches a private file is never allowed (the app agents v2
contract, section 6).

Six reviews in a row found another way of writing a Glob that the guard read
as something else, so the guard is held here to what ripgrep really returns,
over every mix of the pieces those were made of, links with odd names, and
characters put in anywhere. The seed is fixed (AGENTVOICE_SEED); raise
AGENTVOICE_LISTINGS for a longer run."""
from __future__ import annotations

import os
import random
import shutil
import subprocess
import sys
import unicodedata

import permission_hook as hook
import pytest
from app2help import FIX, approve, fp, make, write


#: What is behind the refusal of both tools by name.
pytestmark = pytest.mark.usefixtures("searches_judged")

N = int(os.environ.get("AGENTVOICE_LISTINGS", "400"))
SEED = int(os.environ.get("AGENTVOICE_SEED", "20261227"))
WILD = "*?[{"
#: Names a folder can have and a glob can be written with.
ODD = ["x@(y", "a\\b", "p+(q", "n!(m", "b[c]d", "e{f", "{g,h}", "!i", "sp ace", "end ", "cafe\u0301",
       "caf\u00e9", "~j", "**", "k?", "[!l]"]


@pytest.fixture
def world(tmp_path, monkeypatch):
    """`data/agentvoice` holds the stores and the trash; beside it links to
    it, a link that climbs out, a folder of its own name, and, in `work`, a
    second name for a private file."""
    # One folder down, so that a link can climb to a place above the stores that
    # has a folder of the same name as the one they are in.
    top, tmp_path = tmp_path, tmp_path / "deep"
    (top / "data").mkdir()
    (top / "hop").mkdir()
    w = make(tmp_path, monkeypatch)
    monkeypatch.setattr(hook, "AGENTS_DIR", w.data / "agents")
    run = tmp_path / "run" / "agentvoice"
    monkeypatch.setattr(hook, "RUNTIME_DIR", run)
    w.private = [w.data / "app-index" / "index.db", w.saved / "fa" / "choices.json",
                 w.data / "agents" / ".trash" / "old" / "note.md", run / "prompts" / "01.txt"]
    for f in w.private:
        f.parent.mkdir(parents=True)
        f.write_text("x")
    work = tmp_path / "work"
    for d in (work / "sub", work / "work", tmp_path / "other" / "empty", tmp_path / "share"):
        d.mkdir(parents=True)
    for f in (work / "main.py", work / "sub" / "a.md", tmp_path / "share" / "b.json"):
        f.write_text("x")
    (tmp_path / "to").symlink_to(w.data)
    (tmp_path / "work" / "out").symlink_to(tmp_path / "other" / "empty")
    (tmp_path / "data" / "s").symlink_to(top / "hop")
    for n, name in enumerate(ODD):          # each to a place above, at or in the stores
        (work / name).symlink_to([w.data, tmp_path / "data", w.data / "app-index",
                                  w.data / "agents" / ".trash", w.data / "agents"][n % 5])
        (tmp_path / "share" / name).symlink_to([w.saved / "fa", w.data, w.data / "agents",
                                                run / "prompts"][n % 4])
    write(w, voiceAgents=[{"name": "theo", "id": "theo", "agent": "claude", "level": "trusted"}])
    monkeypatch.chdir(work)
    return w


def _claude_glob(path, pattern, cwd) -> tuple[str, str]:
    """(folder, glob) as Claude Code's Glob splits them: exclusions.glob_roots
    and _repeated_folder_variants write down where that was read."""
    home = os.environ["HOME"]
    root = os.path.normpath(os.path.join(cwd, path.replace("~", home, 1)
                                         if path.startswith("~") else path))
    if pattern == "~" or pattern.startswith("~/"):
        pattern = home + pattern[1:]
    if pattern.startswith("/"):
        at = min((pattern.find(c) for c in WILD if c in pattern), default=-1)
        if at < 0:
            return os.path.normpath(os.path.dirname(pattern) or "/"), os.path.basename(pattern)
        cut = pattern[:at].rfind("/")
        return os.path.normpath(pattern[:cut] or "/"), pattern[cut + 1:]
    segs, tail = pattern.split("/"), [p for p in root.split("/") if p]
    lead = 0
    while lead < len(segs) - 1 and segs[lead] and not set(segs[lead]) & set("*?[]{}!"):
        lead += 1
    for y in range(lead, 0, -1):
        if segs[:y] == tail[-y:] and not os.path.isdir(os.path.join(root, *segs[:y])):
            return root, "/" + "/".join(segs[y:])
    return root, pattern


def _reached(w, folder, glob, *more) -> bool:
    if not os.path.isdir(folder):
        return False
    argv = ["rg", "--files", "--hidden", "--no-ignore", "--no-config", "--no-messages"]
    globs = [glob] if isinstance(glob, str) else glob
    argv += [a for g in globs if g for a in ("-g", g)]
    try:
        got = subprocess.run([*argv, *more], cwd=folder, capture_output=True,
                             text=True).stdout.splitlines()
    except ValueError:
        return False                        # a NUL: nothing runs
    private = {(os.stat(f).st_dev, os.stat(f).st_ino) for f in w.private}
    for f in got:
        try:
            s = os.stat(os.path.join(folder, f))
        except OSError:
            continue                        # gone, from a listing of `/`
        if (s.st_dev, s.st_ino) in private:
            return True
    return False


def _made(rng, w) -> dict:
    t = str(w.tmp)
    folder = rng.choice([t, f"{t}/data", str(w.data), f"{t}/run", f"{t}/run/agentvoice", f"{t}/work",
                         f"{t}/to", f"{t}/share", f"{t}/other", "~", ".", ".."])
    folder += rng.choice(["", "", "", "/", "/.", "/sub/..", "/gone/..", "/s/..", "/out/..",
                          "/agentvoice/.."])
    name = rng.choice(["index.db", "choices.json", "note.md", "01.txt", "second", "main.py", "x"])
    lead = rng.choice(["", "", "", "./", "agentvoice/", "to/", "work/", "data/", "sub/", "share/",
                       "run/agentvoice/", "data/agentvoice/", "app-index/", "app-agents/", "prompts/",
                       "agents/.trash/", "agentvoice/app-index/", "agentvoice/prompts/", "**/"])
    last = rng.choice([name, name, "*", "**", "**/*", "", f"!{name}", "!x", "!*.py", f"{{{name},q}}",
                       "*.md", "?*", f"**/{name}"])
    pattern = lead + last or "*"
    if rng.random() < 0.3:
        name = rng.choice(ODD)
        pattern = f"{name}/{pattern}"
        folder = rng.choice([f"{t}/work", f"{t}/share"])
    if rng.random() < 0.2:                  # one or two characters, anywhere
        for _ in range(rng.choice([1, 1, 2])):
            at = rng.randrange(len(pattern) + 1)
            pattern = pattern[:at] + rng.choice(list("*?[]{}!@+(),\\/.~ -^")
                                                + ["**", "{a,b}", "../", "{,", "@(", "!{"]) + pattern[at:]
    if rng.random() < 0.3:
        pattern = f"{folder if folder[0] in '/~' else t}/{pattern}"
    if rng.random() < 0.05:
        pattern = unicodedata.normalize(rng.choice(["NFC", "NFD"]), pattern)
    args = {"pattern": pattern}
    if rng.random() < 0.8:
        args["path"] = folder
    return args


@pytest.mark.skipif(not shutil.which("rg"), reason="needs ripgrep")
@pytest.mark.parametrize("linked", [False, True], ids=["plain", "second-name"])
def test_what_a_listing_reaches_is_never_allowed(world, monkeypatch, linked):
    if linked:
        os.link(world.private[0], world.tmp / "work" / "second")
        os.link(world.private[2], world.tmp / "share" / "second")
    monkeypatch.setattr(hook, "_ask", lambda *a, **k: ("asked", ""))
    monkeypatch.setattr(sys, "argv", ["permission_hook.py", "claude", "theo"])
    rng, reached, free = random.Random(SEED + linked), 0, 0
    for _ in range(N):
        args = _made(rng, world)
        cwd = rng.choice([str(world.tmp / "work"), str(world.data), f"{world.tmp}/data/s/..",
                          f"{world.tmp}/to/."])
        folder, glob = _claude_glob(args.get("path", cwd), args["pattern"], cwd)
        said = hook.decide("Glob", args, "", cwd)[0]
        if _reached(world, folder, glob) or \
                _reached(world, unicodedata.normalize("NFC", folder), glob):
            reached += 1
            assert said != "allow", (args, cwd, folder, glob)
        else:
            free += said == "allow"
    assert reached > N / 25 and free > N / 20, "the cases no longer say anything"


@pytest.mark.skipif(not shutil.which("rg"), reason="needs ripgrep")
def test_past_a_link_two_dots_are_two_places(world, monkeypatch):
    """The last two of those reviews, by hand; Grep too."""
    os.link(world.private[0], world.tmp / "work" / "second")
    shutil.copytree(FIX / "v1" / "web-agent", world.root / "web-agent")
    approve(world, "web-agent", rules=False)
    monkeypatch.setattr(hook, "tool_name_refusal", lambda *a: "")
    monkeypatch.setattr(hook, "_ask", lambda *a, **k: ("asked", ""))
    work = str(world.tmp / "work")
    calls = [("Glob", {"path": f"{work}/out/..", "pattern": "*"}),
             ("Glob", {"pattern": f"{work}/out/../second"}), ("Glob", {"pattern": f"{work}/out/../"}),
             ("Grep", {"path": f"{work}/out/..", "pattern": "x"}),
             ("Grep", {"path": f"{work}/out/../second", "pattern": "x"}),
             ("Glob", {"path": f"{world.tmp}/data/s/..", "pattern": "data/agentvoice/app-index/*"})]
    for words in (["claude", "theo"], ["claude", "web-agent", "=person", fp(world, "web-agent")]):
        monkeypatch.setattr(sys, "argv", ["permission_hook.py", *words])
        for tool, args in calls:
            assert hook.decide(tool, args)[0] == "deny", (words, tool, args)


@pytest.mark.skipif(not shutil.which("rg"), reason="needs ripgrep")
def test_what_a_content_search_reaches_is_never_allowed(world, monkeypatch):
    os.link(world.private[2], world.tmp / "share" / "second")
    monkeypatch.setattr(hook, "_ask", lambda *a, **k: ("asked", ""))
    monkeypatch.setattr(sys, "argv", ["permission_hook.py", "claude", "theo"])
    rng, reached, free, cwd = random.Random(SEED + 2), 0, 0, str(world.tmp / "work")
    for _ in range(N):
        made = _made(rng, world)
        args = {"pattern": "x", "path": made.get("path", cwd)}
        if rng.random() < 0.8:
            args["glob"] = " ".join([made["pattern"], *([] if rng.random() < 0.7 else ["!*.py"])])
        kind = rng.choice([None, None, None, "py", "json", "md"])
        if kind:
            args["type"] = kind
        folder = _claude_glob(args["path"], "*", cwd)[0]
        said = hook.decide("Grep", args, "", cwd)[0]
        if _reached(world, folder, hook.grep_globs(args.get("glob", "")),
                    *(["-t", kind] if kind else [])):
            reached += 1
            assert said != "allow", (args, folder)
        else:
            free += said == "allow"
    assert reached > N / 25 and free > N / 20, "the cases no longer say anything"


@pytest.mark.skipif(not shutil.which("rg"), reason="needs ripgrep")
def test_the_reader_leaves_out_nothing_ripgrep_returns(tmp_path):
    """glob_reach's own matching, for the patterns it reads. Mutation: count
    `?` in _segment as nothing."""
    import glob_reach
    rng = random.Random(SEED)
    parts = ["a", "b.py", "ab", "A.md", "caf\u00e9", ".x", "a-b", "1"]
    for _ in range(60):
        f = tmp_path.joinpath(*(rng.choice(parts) + "d" for _ in range(rng.randrange(3))),
                              rng.choice(parts))
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text("")
    bits = ["a", "b", "*", "?", "**", "/", "/", "**/", "[ab]", "[a-c]", "{a,b}", "{a/,b*}", "d", ".",
            "py", "caf", "\u00e9", "-", "1", "[0-9]", "!", "{,a}", "{**/a,b}"]
    read = hit = 0
    for _ in range(N * 3):
        glob = "".join(rng.choice(bits) for _ in range(rng.randrange(1, 7)))
        try:
            begun = glob_reach.grep_starts(str(tmp_path), [glob])
            ours = set(glob_reach.returned(begun, None, lambda: None))
        except glob_reach.Unread:
            continue
        read += 1
        got = subprocess.run(["rg", "--files", "--hidden", "--no-ignore", "--no-config", "-g", glob],
                             cwd=tmp_path, capture_output=True, text=True).stdout.splitlines()
        hit += bool(got)
        assert {os.path.join(str(tmp_path), g) for g in got} <= ours, glob
    assert read > N and hit > N / 4


@pytest.mark.skipif(not shutil.which("rg"), reason="needs ripgrep")
def test_each_type_is_ripgreps():
    import glob_reach
    listed = dict(line.split(": ", 1) for line in subprocess.run(
        ["rg", "--no-config", "--type-list"], capture_output=True, text=True).stdout.splitlines())
    for name, globs in glob_reach.TYPES.items():
        assert set(listed[name].split(", ")) <= set(globs), name
