"""A made-up home, an approved File agent and an Index over it, for the file
index's tests. The rules lane builds apprules beside this one: until it is
merged the judge refuses everything, so these tests stand in a judge that
knows the three rules an index answer depends on."""
from __future__ import annotations

import os
import shutil
import subprocess
import time
import types
import zipfile
from pathlib import Path

import app2help as h
import appindex
import apprules

TOOL = "mcp__agentvoice-app__index_search"


def _under(path, entry):
    home = str(Path.home())
    entry = home + entry[1:] if entry == "~" or entry.startswith("~/") else entry
    for p in (os.path.abspath(path), os.path.realpath(path)):
        for e in (os.path.normpath(entry), os.path.realpath(entry)):
            if p == e or p.startswith(e.rstrip("/") + "/"):
                return True
    return False


def stand_in(rule_sets, kind, paths, ctx):
    for rules in rule_sets:
        for p in paths:
            if any(_under(p, e) for e in rules.get("paths.never", ())):
                return "never"
            if "paths.only" in rules and not any(_under(p, e) for e in rules["paths.only"]):
                return "outside"
        if kind in ("read", "search") and rules.get("files.contents") == "names":
            return "names only"
    return ""


def can_sandbox() -> bool:
    """bwrap and a user systemd that will run a unit: what the real helper needs."""
    if not (shutil.which("bwrap") and shutil.which("systemd-run")):
        return False
    try:
        unit = f"av-index-test-probe-{os.getpid()}"
        return subprocess.run(["systemd-run", "--user", "--wait", "--unit=" + unit, "--collect", "--quiet",
                               "bwrap", "--unshare-all", "--ro-bind", "/", "/", "true"],
                              capture_output=True, timeout=20).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def can_bwrap() -> bool:
    if not shutil.which("bwrap"):
        return False
    try:
        return subprocess.run(["bwrap", "--unshare-all", "--ro-bind", "/", "/", "true"],
                              capture_output=True, timeout=20).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


class World:
    def __init__(self, tmp_path, monkeypatch, judge=stand_in):
        self.w = h.make(tmp_path, monkeypatch)
        h.hold_everything(monkeypatch)
        if judge is not stand_in or not hasattr(apprules, "Judge"):
            monkeypatch.delattr(apprules, "Judge", raising=False)
            monkeypatch.setattr(apprules, "judge", judge, raising=False)
        h.ready(self.w, "file-agent")
        self.home = self.w.home
        self.where = self.w.data / "app-index"
        self.made = []

    def file(self, rel, text="", data: bytes | None = None) -> Path:
        p = self.home / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data if data is not None else text.encode())
        return p

    def docx(self, rel, text) -> Path:
        p = self.home / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(p, "w") as z:
            z.writestr("word/document.xml", f"<d><p>{text}</p></d>")
        return p

    def choose(self, confirm=True, **values):
        rev = h.choices(self.w, "file-agent").rev
        got = h.ask(self.w, "file-agent", "set", confirm=confirm, values=values, rev=rev)
        assert got["ok"], got

    def shared(self, *paths):
        h.write(self.w, neverTouch=list(paths))

    def index(self, launcher=None) -> "appindex.Index":
        idx = appindex.Index(root=self.home, where=self.where,
                             launcher=launcher or appindex.direct_launcher)
        self.made.append(idx)
        return idx

    def built(self, launcher=None):
        idx = self.index(launcher)
        idx.start()
        assert idx.sync(60), "the index did not settle"
        return idx

    def call(self, *more_rule_sets, lines=30):
        import runtime
        spec = runtime.Config().agent_by_id("file-agent")
        assert spec is not None
        left = [lines]

        def take(n):
            got = max(0, min(n, left[0]))
            left[0] -= got
            return got
        return types.SimpleNamespace(
            agent="file-agent", caller="=person", origin="", spec=spec,
            rule_sets=[spec["settings"]["rules"], *more_rule_sets], take_lines=take,
            lines_left=lines, pid=os.getpid())

    def on_disk(self, marker: str) -> list[str]:
        """The index's files that hold `marker`'s bytes."""
        if not self.where.is_dir():
            return []
        out = []
        for p in self.where.iterdir():
            try:
                if marker.encode() in p.read_bytes():
                    out.append(p.name)
            except OSError:
                pass
        return out

    def stop(self):
        for idx in self.made:
            idx.stop()


def wait_for(what, seconds=60.0, idx=None):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if idx is not None:
            idx.poll(time.time())
        if what():
            return True
        time.sleep(0.05)
    return False
