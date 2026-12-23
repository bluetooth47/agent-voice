"""`agentvoice mic` mutes and nothing else, says who asked, and a stop ends
in time.

A mute ended every agent's turn: `systemctl kill` with no `--kill-whom` sends
the signal to every process in the unit, and SIGUSR1 ends the ones that do
not handle it, which is every agent's CLI and every MCP server.
"""
from __future__ import annotations

import os
import re
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
CLI = ROOT / "bin/agentvoice"


def _mic(tmp_path, *args):
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    log = tmp_path / "systemctl.log"
    (bin_ / "systemctl").write_text(f'#!/bin/sh\necho "$@" >> "{log}"\nexit 0\n')
    (bin_ / "systemctl").chmod(0o755)
    env = {**os.environ, "XDG_RUNTIME_DIR": str(tmp_path / "run"),
           "PATH": f"{bin_}{os.pathsep}{os.environ['PATH']}"}
    done = subprocess.run(["bash", str(CLI), "mic", *args], env=env,
                          capture_output=True, text=True, timeout=20)
    assert done.returncode == 0, done.stderr
    kills = [ln for ln in log.read_text().splitlines() if " kill " in f" {ln} "]
    return kills, tmp_path / "run" / "agentvoice" / "mic-from"


def test_a_mute_signals_the_daemon_and_none_of_its_children(tmp_path):
    kills, _ = _mic(tmp_path)
    assert len(kills) == 1 and "--kill-whom=main" in kills[0].split()


def test_nothing_in_the_project_signals_the_whole_unit():
    files = [CLI, ROOT / "install.sh", ROOT / "bin/agentvoice-deploy",
             *ROOT.glob("*.qml"), *ROOT.glob("pages/*.qml"), *ROOT.glob("daemon/**/*.py")]
    for f in files:
        for line in f.read_text().splitlines():
            if re.search(r"systemctl\b.*\bkill\b", line) and not line.lstrip().startswith("#"):
                assert "--kill-whom=main" in line, f"{f.name}: {line.strip()}"


def test_the_mute_says_who_asked(tmp_path):
    _, note = _mic(tmp_path, "--from", "the settings")
    assert note.read_text() == "the settings"


def test_a_mute_nobody_signed_names_the_program_that_ran_it(tmp_path):
    _, note = _mic(tmp_path)
    assert re.fullmatch(r"a command run by [A-Za-z0-9 ._-]+", note.read_text())


@pytest.mark.parametrize("wrote, age, shown", [
    ("the bar or popup", 0, "the bar or popup"),
    ("the bar or popup", 60, "a signal"),               # left from an earlier one
    ("\x1b[31mred\r\n", 0, "31mred"),                   # it reaches a terminal
    (None, 0, "a signal"),
])
def test_the_log_line_says_who_toggled_the_microphone(daemon, tmp_path, monkeypatch,
                                                      capsys, wrote, age, shown):
    note = tmp_path / "mic-from"
    monkeypatch.setattr(type(daemon), "MIC_FROM_FILE", note)
    if wrote is not None:
        note.write_text(wrote)
        os.utime(note, (time.time() - age,) * 2)
    daemon._on_toggle()
    out = capsys.readouterr().out
    assert "mic released" in out and f"(by {shown})" in out
    assert not note.exists(), "read once, or the next mute gets this one's name"


# --- the stop ------------------------------------------------------------------

STUCK = """
import signal, sys, hashlib
sys.path.insert(0, {daemon!r})
import wake_listen
def stopped(*_):
    raise SystemExit(0)
signal.signal(signal.SIGTERM, stopped)
wake_listen.bound_the_stop(lambda: open({mark!r}, "w").close(), limit=0.3)
print("ready", flush=True)
{busy}
"""


def _stop(tmp_path, busy):
    mark = tmp_path / "cleaned"
    p = subprocess.Popen([sys.executable, "-c", STUCK.format(
        daemon=str(ROOT / "daemon"), mark=str(mark), busy=busy)],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        assert p.stdout.readline().strip() == "ready"
        time.sleep(0.3)                     # into the busy line
        p.send_signal(signal.SIGTERM)
        out, err = p.communicate(timeout=15)
    finally:
        p.kill()
    return p.returncode, out, err, mark.exists()


def test_a_stop_during_a_long_native_call_still_ends_and_cleans_up(tmp_path):
    """The handler cannot run until the call returns, which was past the two
    seconds systemd gives; then SIGKILL, and the pidfile stayed."""
    code, out, err, cleaned = _stop(
        tmp_path, "hashlib.pbkdf2_hmac('sha256', b'a', b'b', 2_000_000_000)")
    assert code == 0 and cleaned
    assert "still stopping" in out and "Thread" in err


def test_a_teardown_that_hangs_ends_too(tmp_path):
    """Past the unwind no Python thread runs; faulthandler's timer does."""
    code, _, err, _ = _stop(tmp_path, """
import atexit, time
atexit.register(lambda: (time.sleep(0.1), sum(range(10 ** 12))))
time.sleep(60)""")
    assert code == 1 and "Timeout" in err


def test_an_ordinary_stop_is_left_alone(tmp_path):
    code, out, err, cleaned = _stop(tmp_path, "import time; time.sleep(60)")
    assert (code, cleaned) == (0, False) and "still stopping" not in out and not err
