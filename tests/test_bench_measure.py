"""bench/app-agents/measure.py reads the bench's logs as the rest of the bench
reads anything under its scratch folder (scratch.open_regular): the logs were
written inside the sandbox, which can plant a link, a FIFO or a folder under a
log's name. A planted one is BenchError, never followed, never blocked on.
Needs no sandbox and no venv, so it runs wherever the check runs. Every name
and number here is invented.
"""
from __future__ import annotations

import json
import os
import sys
import threading
from pathlib import Path

import pytest

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "bench/app-agents"))

import measure  # noqa: E402
import scratch  # noqa: E402


def _line(t: float, ev: dict) -> str:
    return f"{t}\t{json.dumps(ev)}\n"


def _result(text: str) -> dict:
    return {"type": "result", "result": text, "usage": {"input_tokens": 3}}


def _logs(folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "main-10.jsonl").write_text(_line(101.0, _result("It is 72.")))


def test_plain_logs_are_read(tmp_path):
    _logs(tmp_path / "tasks/t1")
    got = measure.read_logs(tmp_path / "tasks/t1", tmp_path)
    assert [(who, proc, t) for who, proc, t, _ev in got] == [("main", "main-10", 101.0)]
    # Without a root the folder is its own.
    assert len(measure.read_logs(tmp_path / "tasks/t1")) == 1


def test_a_log_that_is_a_link_is_refused_and_not_followed(tmp_path):
    outside = tmp_path / "outside.jsonl"
    outside.write_text(_line(101.0, _result("from outside the scratch folder")))
    folder = tmp_path / "root/tasks/t1"
    _logs(folder)
    (folder / "scout-11.jsonl").symlink_to(outside)
    with pytest.raises(scratch.BenchError):
        measure.read_logs(folder, tmp_path / "root")
    # A link to a file inside the folder is refused too: the bench reads
    # through no link.
    (folder / "scout-11.jsonl").unlink()
    (folder / "scout-11.jsonl").symlink_to(folder / "main-10.jsonl")
    with pytest.raises(scratch.BenchError):
        measure.read_logs(folder)


def test_a_fifo_named_like_a_log_is_refused_without_blocking(tmp_path):
    _logs(tmp_path)
    os.mkfifo(tmp_path / "scout-11.jsonl")
    got: list = []

    def read():
        try:
            measure.read_logs(tmp_path)
        except BaseException as e:  # noqa: BLE001 -- handed to the assertion
            got.append(e)
    th = threading.Thread(target=read, daemon=True)
    th.start()
    th.join(10)
    assert not th.is_alive(), "read_logs blocked on a FIFO"
    assert got and isinstance(got[0], scratch.BenchError)


def test_a_folder_named_like_a_log_is_refused(tmp_path):
    _logs(tmp_path)
    (tmp_path / "scout-11.jsonl").mkdir()
    with pytest.raises(scratch.BenchError):
        measure.read_logs(tmp_path)


def test_a_task_folder_that_is_a_link_or_outside_the_root_is_refused(tmp_path):
    elsewhere = tmp_path / "elsewhere"
    _logs(elsewhere)
    (tmp_path / "root/tasks").mkdir(parents=True)
    (tmp_path / "root/tasks/t1").symlink_to(elsewhere, target_is_directory=True)
    with pytest.raises(scratch.BenchError):
        measure.read_logs(tmp_path / "root/tasks/t1", tmp_path / "root")
    with pytest.raises(scratch.BenchError):
        measure.read_logs(tmp_path / "root/tasks/t1")
    # A link above the folder, inside the root.
    (tmp_path / "root2").mkdir()
    (tmp_path / "root2/tasks").symlink_to(tmp_path / "elsewhere-parent",
                                          target_is_directory=True)
    _logs(tmp_path / "elsewhere-parent/t1")
    with pytest.raises(scratch.BenchError):
        measure.read_logs(tmp_path / "root2/tasks/t1", tmp_path / "root2")
    # Not under the root at all.
    with pytest.raises(scratch.BenchError):
        measure.read_logs(elsewhere, tmp_path / "root")


def test_rescore_reads_no_task_folder_below_a_link_in_the_kept_root(tmp_path):
    """run.py's rescore reads each task's logs under the kept root through no
    link: a `tasks` folder the sandbox swapped for a link is BenchError."""
    import run
    elsewhere = tmp_path / "elsewhere"
    _logs(elsewhere / "web-01-main")
    root = tmp_path / "kept"
    root.mkdir()
    (root / "tasks").symlink_to(elsewhere, target_is_directory=True)
    out = tmp_path / "r.json"
    out.write_text(json.dumps({"rows": [{"job": "web", "task": "web-01", "kind": "", "arm": "main",
                                         "done_s": None, "right": False, "sent": 1.0,
                                         "first_s": None, "fresh_in": None, "total": None,
                                         "cost_usd": 0.0, "asked": 0, "error": False, "tools": [],
                                         "by_agent": {}, "wrote_file": False, "side_by": None,
                                         "no_microphone": True}]}))
    with pytest.raises(scratch.BenchError):
        run.rescore(root, out)
