"""bench/try/try.py: what its box is given, what it takes of the sign-in, and
that clearing up happens however it ends."""

import importlib.util
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
TRY = ROOT / "bench/try"


@pytest.fixture
def box(monkeypatch):
    monkeypatch.setattr(sys, "path", list(sys.path))
    spec = importlib.util.spec_from_file_location("try_box", TRY / "try.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _signed_in(monkeypatch, tmp_path, minutes):
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    (tmp_path / ".claude").mkdir()
    f = tmp_path / ".claude/.credentials.json"
    f.write_text(json.dumps({"claudeAiOauth": {
        "accessToken": "short", "refreshToken": "RENEWS", "scopes": ["a"],
        "expiresAt": (time.time() + minutes * 60) * 1000}, "other": "RENEWS"}))
    return f


def test_the_token_that_renews_the_sign_in_stays_out(box, monkeypatch, tmp_path):
    f = _signed_in(monkeypatch, tmp_path, 90)
    before = f.read_bytes(), f.stat().st_mtime_ns
    got, said = box.sign_in()
    assert json.loads(got)["claudeAiOauth"]["accessToken"] == "short"
    assert b"RENEWS" not in got and b"refresh" not in got
    assert "short" not in said
    assert (f.read_bytes(), f.stat().st_mtime_ns) == before


def test_no_start_with_under_an_hour_left(box, monkeypatch, tmp_path):
    _signed_in(monkeypatch, tmp_path, 55)
    got, why = box.sign_in()
    assert got is None and "renews" in why


@pytest.mark.parametrize("text", ["", "[]", "{}", '{"claudeAiOauth": {"expiresAt": 1}}'])
def test_a_sign_in_it_cannot_read_is_no_sign_in(box, monkeypatch, tmp_path, text):
    _signed_in(monkeypatch, tmp_path, 90).write_text(text)
    assert box.sign_in()[0] is None


def _mounts(cmd):
    """(option, source, place) of everything bwrap is told to show."""
    return [(a, cmd[i + 1], cmd[i + 2]) for i, a in enumerate(cmd)
            if a in ("--bind", "--ro-bind", "--ro-bind-try", "--dev-bind-try", "--dev-bind",
                     "--bind-try")]


def test_the_box_is_given_nothing_of_the_persons(box, tmp_path):
    cmd, fds = box.box_command(tmp_path, tmp_path / "sway/wayland-1", b"SECRET")
    for fd in fds:
        os.close(fd)
    assert not any("SECRET" in word for word in cmd), "the token must not be in argv"
    for option, source, place in _mounts(cmd):
        allowed = source.startswith(("/usr", "/etc/", "/sys/dev", "/dev/dri", str(tmp_path) + "/")) \
            or source == str(TRY)
        assert allowed, f"{option} {source} {place}"
        assert option != "--bind" or source.startswith(str(tmp_path) + "/"), source
    for flag in ("--unshare-user", "--unshare-pid", "--unshare-ipc", "--clearenv",
                 "--die-with-parent", "--new-session"):
        assert flag in cmd
    kept = [cmd[i + 1] for i, a in enumerate(cmd) if a == "--setenv"]
    assert not {"DBUS_SESSION_BUS_ADDRESS", "HYPRLAND_INSTANCE_SIGNATURE", "SSH_AUTH_SOCK"} & set(kept)


def test_an_unreadable_lock_is_told_as_unknown(box, monkeypatch):
    def gone(*_a, **_k):
        raise FileNotFoundError
    monkeypatch.setattr(box.subprocess, "run", gone)
    assert box.screen_locked() == "unknown"


def _hyprctl(tmp_path, said):
    host = tmp_path / "locked"
    host.write_text(said)
    script = (TRY / "bin/hyprctl").read_text().replace("/run/try-host/locked", str(host))
    return subprocess.run(["bash", "-c", script, "hyprctl", "-j", "monitors"], capture_output=True,
                          text=True)


def test_the_lock_answer_fails_closed(tmp_path):
    assert json.loads(_hyprctl(tmp_path, "yes").stdout)[0]["solitaryBlockedBy"] == ["LOCK"]
    assert json.loads(_hyprctl(tmp_path, "no").stdout)[0]["solitaryBlockedBy"] == []
    for odd in ("unknown", "", "nope"):
        assert _hyprctl(tmp_path, odd).returncode == 1


def test_systemd_run_starts_the_index_helper_only():
    def run(*args):
        return subprocess.run(["bash", str(TRY / "bin/systemd-run"), *args], capture_output=True)
    assert run("--user", "sh", "-c", "echo no").returncode == 1
    assert run("--unit=agentvoice-index-helper", "sh", "-c", "echo no").returncode == 1


@pytest.mark.skipif(not os.path.isdir("/proc/self"), reason="needs /proc")
def test_killed_outright_it_still_clears_up(tmp_path):
    """kill -9 on the program: what it started ends and its folder goes."""
    code = f"""
import importlib.util, os, subprocess, sys, time
spec = importlib.util.spec_from_file_location("t", {str(TRY / "try.py")!r})
t = importlib.util.module_from_spec(spec); spec.loader.exec_module(t)
folder = t.make_folder()
pipe, _ = t.janitor(folder)
p = subprocess.Popen(["sleep", "60"], start_new_session=True)
os.write(pipe, f"{{p.pid}} {{t.started(p.pid)}}\\n".encode())
open(folder[2] + "/a", "w").close()
print(folder[2], p.pid, flush=True)
time.sleep(60)
"""
    main = subprocess.Popen([sys.executable, "-B", "-c", code], stdout=subprocess.PIPE, text=True)
    path, child = main.stdout.readline().split()
    assert os.path.exists(path)
    os.kill(main.pid, signal.SIGKILL)
    main.wait()
    until = time.monotonic() + 20
    while time.monotonic() < until and (os.path.exists(path) or os.path.exists(f"/proc/{child}")):
        time.sleep(0.05)
    assert not os.path.exists(path)
    assert not os.path.exists(f"/proc/{child}")
