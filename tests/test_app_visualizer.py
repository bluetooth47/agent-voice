"""The two shipped Antigravity agents, in a scratch home."""
from __future__ import annotations

import json
import os
import shutil
import time
from contextlib import contextmanager
from subprocess import DEVNULL, TimeoutExpired
from types import SimpleNamespace

import pytest

import adapters
import agy_sandbox as box
import app2help as w2
import app_open
import appactivity
import apprules
import appservices
import appsettings
import appturns
import crew_links
import paths
import runtime
from adapters.antigravity import Antigravity, _saved
from adapters.base import Chunk

DRAW, WEB = "visualizer", "web-agent"
EXAMPLES = w2.ROOT / "docs/app-agents/examples"
SVG = b'<svg xmlns="http://www.w3.org/2000/svg"><circle r="4"/></svg>'
HTML = (b'<!DOCTYPE html><html><head><meta charset="UTF-8"><title>Chart</title>'
        b'<style>@media screen { main { color: black } }</style></head><body><main>'
        b'<svg><defs><symbol id="dot"><circle r="4"/></symbol></defs><use href="#dot"/>'
        b'</svg></main></body></html>')


@pytest.fixture
def world(tmp_path, monkeypatch):
    w = w2.make(tmp_path, monkeypatch)
    w.picked = w.home / "Pictures" / "agent-visuals"
    w.picked.mkdir()
    # This suite exercises the launch rules beyond the host's pidfd probe.
    monkeypatch.setattr(runtime, "kernel_refusal", lambda: "")
    monkeypatch.setattr(paths, "RUNTIME_DIR", tmp_path / "run")
    monkeypatch.setattr(box, "why_not", lambda: "")
    monkeypatch.setattr("adapters.antigravity.installed", lambda _: True)
    skill = tmp_path / "claude/skills/sample-design"
    skill.mkdir()
    (skill / "SKILL.md").write_text("---\nname: sample-design\ndescription: d\n---\nUse clear labels.\n")
    w.fp = {}
    for name in (DRAW, WEB):
        shutil.copytree(EXAMPLES / name, w.root / name)
        started = w2.ask(w, name, "start")
        assert started["ok"], started
        w.fp[name] = w2.approve(w, name, program="agy")
    return w


def choose(w, name=DRAW, **values):
    return w2.ask(w, name, "set", rev=w2.choices(w, name).rev, values=values, confirm=True)


def launch(w, name, caller="=person"):
    spec = runtime.Config().agent_by_id(name)
    return adapters.load("agy", level="ask", cwd=str(w.tmp), named=name, caller=caller,
                         fingerprint=w.fp[name], instructions=spec["instructions"] if spec else "")


@pytest.fixture
def process_attempts(monkeypatch):
    started = []

    def popen(argv, **kw):
        started.append(argv)
        raise OSError("a test does not run Antigravity")

    monkeypatch.setattr("adapters.antigravity.subprocess.Popen", popen)
    return started


def refuses(w, name, started, why, caller="=person"):
    agent = launch(w, name, caller)
    agent.call_grant = "the caller already has its link"
    chunks = list(agent.send("hello"))
    assert len(chunks) == 1 and why in chunks[0].error, chunks
    assert not chunks[0].done and started == []


@pytest.mark.parametrize("folder", ["~/Documents", "~/Pictures"])
def test_save_folder_must_be_strictly_inside_pictures(world, process_attempts, folder):
    w = world
    assert not runtime.app_launch_check(DRAW, w.fp[DRAW], "=person", Antigravity).why
    refused = choose(w, saveTo=folder)
    assert not refused["ok"] and "outside" in str(refused), refused
    # A valid seal lets the folder rule judge the value on read.
    raw = w2.raw(w, DRAW)
    raw["values"]["saveTo"] = folder
    raw["seal"] = appsettings._seal(appsettings._choices_parts(raw), w2.KEY)
    (w.saved / DRAW / "choices.json").write_text(json.dumps(raw))
    assert w2.choices(w, DRAW).state == "misfit"
    refuses(w, DRAW, process_attempts, "a saved choice no longer fits")


@pytest.mark.parametrize("damage", ["missing", "broken", "unreadable"])
def test_unusable_choices_start_nothing(world, process_attempts, damage):
    w = world
    assert not runtime.app_launch_check(DRAW, w.fp[DRAW], "=person", Antigravity).why
    file = w.saved / DRAW / "choices.json"
    if damage == "missing":
        file.unlink()
    elif damage == "broken":
        file.write_text("{")
    else:
        file.chmod(0)
    match = {"missing": "choices are missing", "broken": "choices.json cannot be read",
             "unreadable": "choices.json"}
    try:
        refuses(w, DRAW, process_attempts, match[damage])
    finally:
        if damage == "unreadable":
            file.chmod(0o600)


@pytest.mark.parametrize("name", [DRAW, WEB])
def test_no_box_starts_nothing(world, process_attempts, monkeypatch, name):
    tried = []

    def broken(*_):
        tried.append(1)
        raise box.Refused("the box could not start")

    monkeypatch.setattr(box, "_prepare", broken)
    refuses(world, name, process_attempts, "nothing was started: the box could not start")
    assert tried == [1]


@pytest.mark.parametrize("name", [DRAW, WEB])
def test_an_agent_with_a_link_still_needs_the_switch(world, process_attempts, name):
    w = world
    w2.write(w, crewLinks=[{"from": "theo", "to": name, "allow": ["ask"], "askFirst": False}])
    cfg = runtime.Config()
    assert cfg.crew().allows("theo", name, "ask")
    got = runtime.app_launch_check(name, w.fp[name], "theo", Antigravity)
    assert got.code == "focused" and got.why == crew_links.NOT_ANYWAY.rstrip(".")
    refuses(w, name, process_attempts, "has not let agents ask it", caller="theo")
    assert not runtime.app_launch_check(name, w.fp[name], "=person", Antigravity).why


@contextmanager
def prepared(w, monkeypatch):
    """Build its real mount plan and overlay, without starting any processes."""
    monkeypatch.setattr(box, "check", lambda: "/usr/bin/agy")
    monkeypatch.setattr(box, "_sweep", lambda *_: None)
    auth = w.home / ".gemini/antigravity-cli" / box.SIGN_IN[0]
    auth.parent.mkdir(parents=True, exist_ok=True)
    auth.write_text("scratch sign-in")
    # No character devices are needed to test the write mounts and the saver.
    monkeypatch.setattr(box, "mask", lambda *_: None)
    a = launch(w, DRAW)
    assert not a.app_refusal()
    place = box.Place(DRAW)
    assert place.take()
    try:
        made = box.prepare(a._focus.spec, a._focus.agent, a._rule_sets(), place)
        try:
            yield a, made
        finally:
            made.close()
    finally:
        place.release()


def test_only_the_picked_folder_is_writable_and_saved(world, monkeypatch):
    w = world
    chosen = w.home / "Pictures" / "chosen here"
    chosen.mkdir()
    assert choose(w, saveTo=str(chosen))["ok"]
    with prepared(w, monkeypatch) as (a, made):
        assert [p for p, _ in made.saves] == [str(chosen)]
        folder, upper = made.saves[0]
        rules = apprules.Judge(a._rule_sets(), box._Ctx(a._focus.spec, box.WORK, "write", folder))
        for elsewhere in (w.picked, w.home / "Documents"):
            path = str(elsewhere / "chart.svg")
            assert rules("write", [path]) == "it may write only in the folder you picked"
            # A staged copy aimed at a different folder is also refused.
            (upper / "chart.svg").write_bytes(SVG)
            saver = box._Saver(made.judge, made.made)
            saver.folder(upper, str(elsewhere))
            assert saver.not_saved and not saver.saved
            assert not os.path.exists(path)
        assert not rules("write", [str(chosen / "chart.svg")])
        assert made.collect() == ([str(chosen / "chart.svg")], [], [])
        assert (chosen / "chart.svg").read_bytes() == SVG


@pytest.fixture
def viewer(world, monkeypatch):
    desktop = SimpleNamespace(locked=False, calls=[])
    monkeypatch.setattr(app_open, "Popen", lambda argv, **kw: desktop.calls.append((argv, kw)))
    monkeypatch.setattr(app_open, "which", lambda _: None)
    monkeypatch.setattr(appservices, "_services", [app_open.service])
    monkeypatch.setattr(appservices, "_loaded", True)
    appservices.start(desktop)
    yield desktop
    appservices.stop()


def finish(*wrote, how="done", began=None):
    appservices.turn_over(DRAW, time.time() if began is None else began, how,
                          [str(p) for p in wrote], "Made a drawing", [], "you")
    appservices.stop()
    return appactivity.read(DRAW)[0]["facts"]


def test_write_and_open_refuse_a_link_outside_the_picked_folder(world, viewer, monkeypatch):
    w = world
    outside = w.home / "Pictures" / "other"
    outside.mkdir()
    real = outside / "chart.svg"
    real.write_bytes(SVG)
    link = w.picked / "link"
    link.symlink_to(outside, target_is_directory=True)
    target = link / real.name
    with prepared(w, monkeypatch) as (_, made):
        assert "only in the folder you picked" in made.judge.write(str(target))
        _, upper = made.saves[0]
        (upper / "link").mkdir()
        (upper / "link" / real.name).write_bytes(b"different")
        saved, refused, _ = made.collect()
        assert not saved and "link on the way" in refused[0]
    assert real.read_bytes() == SVG
    assert "Saved, not opened" in finish(target)[0]
    assert not viewer.calls


@pytest.mark.parametrize("link_is_directory", [False, True])
def test_a_link_inserted_during_the_walk_is_still_refused(world, viewer, monkeypatch,
                                                        link_is_directory):
    sub = world.picked / "sub"
    sub.mkdir()
    file = sub / "chart.svg"
    file.write_bytes(SVG)
    replaced = sub if link_is_directory else file
    moved = replaced.with_name(replaced.name + "-moved")
    realpath = os.path.realpath

    def swap(path, *, strict=False):
        real = realpath(path, strict=strict)
        if path == str(file):
            replaced.rename(moved)
            replaced.symlink_to(moved, target_is_directory=link_is_directory)
        return real

    monkeypatch.setattr(app_open.os.path, "realpath", swap)
    assert finish(file) == ["Saved, not opened: no eligible picture or page"]
    assert replaced.is_symlink() and not viewer.calls


@pytest.mark.parametrize("ext,data", [
    (".svg", b"<svg><script></script></svg>"),
    (".svg", b'<svg onload="x()"/>'),
    (".svg", b'<svg><use href="javascript:x()"/></svg>'),
    (".svg", b'<svg><use href="&#104;ttps://example.invalid/x#dot"/></svg>'),
    (".svg", b'<svg><rect fill="u&#114;l(https://example.invalid/p)"/></svg>'),
    (".html", b"<html><style>p{background:url(https://example.invalid/x)}</style></html>"),
    (".html", b'<html><style>@import "https://example.invalid/x";</style></html>'),
    (".html", b'<html><meta http-equiv="refresh" content="0;url=https://example.invalid"/></html>'),
    (".svg", b"<svg><foreignObject/></svg>"),
    (".svg", b"<svg><![CDATA[chart]]></svg>"),
    (".html", b"<html><!-->text--><p>Chart</p></html>"),
    (".html", b'<html><title><span title="</title>">Chart</span></title></html>'),
    (".html", b'<html><p title="</title>">Chart</p></html>'),
    (".png", b"<html><script></script></html>"),
    (".jpg", b"<html><p>Chart</p></html>"),
    (".html", b"<html><div hidden>Chart</div></html>"),
    (".svg", b"<svg><rect width=10 /></svg>"),
    (".svg", b"<svg><rect/>\0</svg>"),
    (".svg", b"<svg><text>\x1b</text></svg>"),
    (".html", b"<html><p>\xff</p></html>"),
    (".svg", b'<!DOCTYPE svg><svg/>'),
    (".svg", b'<?xml version="1.0" encoding="UTF-16"?><svg/>'),
    (".svg", b'<rect width="2"/>'),
    (".svg", b'<SVG/>'),
    (".html", b'<html><style>p { color: &amp; }</style></html>'),
])
def test_active_or_ambiguous_files_are_saved_but_not_opened(world, viewer, ext, data):
    file = world.picked / ("chart" + ext)
    file.write_bytes(data)
    assert finish(file) == ["Saved, not opened: it could run or load something"]
    assert not viewer.calls and file.read_bytes() == data


@pytest.mark.parametrize("ext,data", [
    (".svg", b'\xef\xbb\xbf<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
             b'<!-- A chart --><svg><defs><linearGradient id="fill"/></defs>'
             b'<rect width="2" style="fill:url(#fill)"/></svg>'),
    (".html", HTML),
    (".png", b"\x89PNG\r\n\x1a\n"),
    (".jpg", b"\xff\xd8\xff"),
])
def test_plain_files_are_opened(world, viewer, ext, data):
    file = world.picked / ("today" + ext)
    file.write_bytes(data)
    assert finish(file) == ["Opened it"]
    assert viewer.calls == [(["xdg-open", str(file)],
                             dict(stdin=DEVNULL, stdout=DEVNULL, stderr=DEVNULL,
                                  start_new_session=True))]


def test_the_newest_saved_file_is_opened_and_its_turn_gets_the_fact(world, viewer, monkeypatch):
    monkeypatch.setattr(app_open, "which", lambda name: "/usr/bin/uwsm-app" if name == "uwsm-app" else None)
    with prepared(world, monkeypatch) as (agent, made):
        _, upper = made.saves[0]
        (upper / "a.html").write_bytes(HTML)
        (upper / "z.svg").write_bytes(SVG)

        def stream():
            chunks = list(_saved(made))
            # The report order and the modification order are deliberately opposite.
            now = time.time()
            os.utime(world.picked / "z.svg", (now - 0.5, now - 0.5))
            yield from chunks
            yield Chunk(done=True)

        list(appturns.watched(agent, stream(), runtime.Config()))
    appservices.stop()
    assert viewer.calls[0][0] == ["uwsm-app", "--", "xdg-open", str(world.picked / "a.html")]
    assert len(viewer.calls) == 1
    assert appactivity.read(DRAW)[0]["facts"] == ["changed 2 files", "Opened it"]


@pytest.mark.parametrize("gate", [
    "off", "locked", "unknown", "stopped", "unreported", "old", "hardlink", "sibling", "pdf",
    "relative", "not normalized", "inside symlink", "directory", "fifo", "huge", "bad choices",
])
def test_opening_gates(world, viewer, gate):
    w = world
    file = w.picked / ("chart.pdf" if gate == "pdf" else "chart.svg")
    file.write_bytes(SVG)
    path = str(file)
    began = time.time()
    if gate == "off":
        assert choose(w, open=False)["ok"]
    elif gate in ("locked", "unknown"):
        viewer.locked = True if gate == "locked" else None
    elif gate == "old":
        os.utime(file, (began - 10, began - 10))
    elif gate == "hardlink":
        os.link(file, w.picked / "second.svg")
    elif gate == "sibling":
        target = w.home / "Pictures" / "sibling.svg"
        file.rename(target)
        path = str(target)
    elif gate == "relative":
        path = "chart.svg"
    elif gate == "not normalized":
        path = f"{file.parent}/./{file.name}"
    elif gate == "inside symlink":
        path = str(w.picked / "link.svg")
        (w.picked / "link.svg").symlink_to(file)
    elif gate == "directory":
        file.unlink()
        file.mkdir()
    elif gate == "fifo":
        file.unlink()
        os.mkfifo(file)
    elif gate == "huge":
        with file.open("ab") as f:
            f.truncate(app_open.MAX_BYTES + 1)
    elif gate == "bad choices":
        (w.saved / DRAW / "choices.json").unlink()
    facts = finish(*([] if gate == "unreported" else [path]),
                   how="stopped" if gate == "stopped" else "done", began=began)
    assert not viewer.calls
    if gate in ("off", "unreported"):
        assert not facts


@pytest.mark.parametrize("screen,listed", [("DP-2", True), ("DP-2", False),
                                          ("DP-2", "timeout"), ("main", False)])
def test_open_on_a_live_monitor(world, viewer, monkeypatch, screen, listed):
    assert choose(world, screen=screen)["ok"]
    file = world.picked / "chart.svg"
    file.write_bytes(SVG)
    seen = []

    def monitors(argv, *, timeout):
        assert argv == ["hyprctl", "-j", "monitors"] and timeout > 0
        seen.append("listed")
        if listed == "timeout":
            raise TimeoutExpired(argv, timeout)
        return json.dumps([{"name": "DP-2" if listed else "eDP-1"}])

    def dispatch(*args):
        assert args == ('hl.dsp.focus({ monitor = "DP-2" })', "focusmonitor", "DP-2")
        assert not viewer.calls
        seen.append("focused")

    monkeypatch.setattr(app_open, "_run", monitors)
    monkeypatch.setattr(app_open, "_dispatch", dispatch)
    assert finish(file) == ["Opened it"] and len(viewer.calls) == 1
    assert seen == ([] if screen == "main" else ["listed", "focused"] if listed is True else ["listed"])


def test_the_switch_and_monitor_keys_come_from_the_page(world, viewer, monkeypatch):
    w = world
    settings = w.root / DRAW / "settings.json"
    page = json.loads(settings.read_text())
    parts = {p["does"]: p for p in appsettings.parts_of(page) if "does" in p}
    parts["files.open"]["key"] = "view"
    parts["files.screen"].update(key="monitor", needs="view")
    settings.write_text(json.dumps(page))
    (w.saved / DRAW / "choices.json").unlink()
    w2.write(w, appAgentApprovals=[e for e in w.values["appAgentApprovals"] if e["id"] != DRAW])
    started = w2.ask(w, DRAW, "start")
    assert started["ok"], started
    w2.approve(w, DRAW, program="agy")
    assert choose(w, monitor="DP-7")["ok"]
    monkeypatch.setattr(app_open, "_run", lambda *a, **k: '[{"name":"DP-7"}]')
    seen = []
    monkeypatch.setattr(app_open, "_dispatch", lambda *a: seen.append(a))
    file = w.picked / "chart.svg"
    file.write_bytes(SVG)
    assert finish(file) == ["Opened it"] and len(viewer.calls) == 1
    assert seen == [('hl.dsp.focus({ monitor = "DP-7" })', "focusmonitor", "DP-7")]


@pytest.mark.parametrize("name,values,lines", [
    (DRAW, {"style": "theme", "detail": "full", "type": "html",
            "saveTo": "~/Pictures/a-new-folder", "screen": "DP-2"},
     ["Style: Match my desktop", "How much it shows: Every detail", "File type: Web page (HTML)",
      "Save folder: ~/Pictures/a-new-folder", "Open it when it's done: on", "Open it on: DP-2"]),
    (WEB, {"prefer": ["example.org"], "never": ["example.net"], "depth": "thorough",
           "recent": "week", "sources": False},
     ["Look here first: example.org", "Never use: example.net", "How far it goes: Check several sources",
      "How recent: The past week", "Show its sources: off"]),
])
def test_example_check_and_prompt(world, name, values, lines):
    w = world
    report = runtime._check_manifest(str(w.root / name), runtime.Config())
    assert report["ok"] and not report["problems"], report
    assert choose(w, name, **values)["ok"]
    a = launch(w, name)
    assert not a.app_refusal()
    prompt = a.with_preamble("a request")
    told = prompt.split("Settings the person chose:\n", 1)[1]
    for line in lines:
        assert f"- {line}\n" in told
    if name == DRAW:
        assert f'change files only inside "{w.home}/Pictures/a-new-folder".' in prompt
        assert "/Pictures/**" not in prompt
