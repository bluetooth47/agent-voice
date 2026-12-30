"""bench/try/try.py: what its box is given, what it takes of the sign-in, and
that clearing up happens however it ends."""

import importlib.util
import json
import os
import resource
import shutil
import signal
import subprocess
import sys
import tempfile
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
    for flag in ("--unshare-user", "--unshare-pid", "--unshare-ipc", "--unshare-net", "--clearenv",
                 "--die-with-parent", "--new-session"):
        assert flag in cmd
    kept = [cmd[i + 1] for i, a in enumerate(cmd) if a == "--setenv"]
    assert not {"DBUS_SESSION_BUS_ADDRESS", "HYPRLAND_INSTANCE_SIGNATURE", "SSH_AUTH_SOCK"} & set(kept)


def test_an_unreadable_lock_is_told_as_unknown(box, monkeypatch):
    def gone(*_a, **_k):
        raise FileNotFoundError
    monkeypatch.setattr(box.subprocess, "run", gone)
    assert box.screen_locked() == "unknown"


def _hyprctl(tmp_path, said, age=0):
    host = tmp_path / "locked"
    host.write_text(said)
    os.utime(host, (time.time() - age,) * 2)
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


def _killed(tmp_path, body, until):
    """Run `body` with try.py as `t`, and kill -9 it once it has said a line."""
    code = f"""
import importlib.util, os, subprocess, sys, time
spec = importlib.util.spec_from_file_location("t", {str(TRY / "try.py")!r})
t = importlib.util.module_from_spec(spec); spec.loader.exec_module(t)
pipe, _ = t.janitor()
folder = t.make_folder(pipe)
{body}
time.sleep(60)
"""
    main = subprocess.Popen([sys.executable, "-B", "-c", code], stdout=subprocess.PIPE, text=True)
    path, child = main.stdout.readline().split()
    assert os.path.exists(path)
    os.kill(main.pid, signal.SIGKILL)
    main.wait()
    end = time.monotonic() + 20
    while time.monotonic() < end and not until(path, child):
        time.sleep(0.05)
    assert until(path, child)


def test_killed_outright_it_still_clears_up(tmp_path):
    """kill -9: the window it had only just opened ends, and its folder goes,
    with a folder in it that the box had made unwritable."""
    _killed(tmp_path, """
os.makedirs(folder / "home/shut/in"); (folder / "home/shut/in/f").touch()
os.chmod(folder / "home/shut/in", 0o500); os.chmod(folder / "home/shut", 0)
p = subprocess.Popen(
    ["/usr/bin/sway", "-c", "import time; time.sleep(60)", str(folder / "conf")],
    executable=sys.executable, start_new_session=True)
time.sleep(0.3)
print(folder, p.pid, flush=True)
""", lambda path, child: not os.path.exists(path) and not os.path.exists(f"/proc/{child}"))


def test_clearing_up_follows_no_link(box, tmp_path):
    mine = tmp_path / "mine"
    mine.mkdir()
    (mine / "keep").write_text("x")
    mine.chmod(0o500)
    r, w = os.pipe()
    folder = box.make_folder(w)
    (folder / "out").symlink_to(mine)
    dev, ino, path = os.read(r, 4096).decode().split()
    os.close(r), os.close(w)
    assert box.clear(int(dev), int(ino), path)
    assert not folder.exists()
    assert mine.stat().st_mode & 0o777 == 0o500 and (mine / "keep").exists()
    mine.chmod(0o700)


def test_a_kept_log_is_never_what_a_link_leads_to(box, tmp_path):
    secret = tmp_path / "secret"
    secret.write_text("SECRET")
    root = tmp_path / "root"
    (root / "box").mkdir(parents=True)
    (root / "box/daemon.log").symlink_to(secret)
    (root / "box/other.log").symlink_to(secret)
    os.mkfifo(root / "box/notices.log")
    (root / "box/shell.log").write_text("fine")
    # Where they go: an earlier run's file, a link in its place, and a pipe nobody reads.
    (tmp_path / "kept").mkdir()
    (tmp_path / "other").write_text("mine")
    (tmp_path / "kept" / "shell.log").symlink_to(tmp_path / "other")
    os.mkfifo(tmp_path / "kept" / "daemon.log")
    box.keep_logs(root, tmp_path / "kept")
    assert (tmp_path / "other").read_text() == "mine"
    (tmp_path / "kept" / "daemon.log").unlink(missing_ok=True)
    assert [f.name for f in (tmp_path / "kept").iterdir()] == ["shell.log"]
    assert not (tmp_path / "kept" / "shell.log").is_symlink()


def test_only_the_launcher_is_stopped_by_a_number(box, tmp_path):
    """A number and a start time in /tmp name any process: it has to be this script."""
    note = tmp_path / "try.py"
    note.write_text("import time; time.sleep(60)")
    ours = subprocess.Popen([sys.executable, "-IB", str(note)])
    other = subprocess.Popen(["tail", "-f", str(note)], stdout=subprocess.DEVNULL)
    try:
        time.sleep(0.3)
        assert box.launcher(ours.pid) and not box.launcher(other.pid) and not box.launcher(2 ** 22 + 1)
    finally:
        for p in (ours, other):
            p.kill(), p.wait()


def test_the_way_out_leads_to_one_address(box):
    ok = box.way_out.wanted
    end = b" HTTP/1.1\r\nHost: x\r\n\r\n"
    assert ok(b"CONNECT api.anthropic.com:443" + end) == ("api.anthropic.com", 443)
    for no in (b"CONNECT 127.0.0.1:631", b"CONNECT localhost:443", b"CONNECT api.anthropic.com:80",
               b"CONNECT api.anthropic.com.evil.test:443", b"CONNECT evil.test/api.anthropic.com:443",
               b"GET http://api.anthropic.com/", b"CONNECT :443", b""):
        assert ok(no + end) is None, no
    assert ok(b"CONNECT api.anthropic.com:443 HTTP/1.1") is None


def test_an_old_lock_answer_is_no_answer(tmp_path):
    assert _hyprctl(tmp_path, "no", age=5).returncode == 0
    assert _hyprctl(tmp_path, "no", age=60).returncode == 1


def test_stop_leaves_a_folder_it_did_not_make(box):
    """One like it by name, with something in it and nobody's `owner`, stays."""
    folder = Path(tempfile.mkdtemp(prefix=box.PREFIX, dir="/tmp"))
    try:
        (folder / "notes.txt").write_text("mine")
        os.utime(folder, (time.time() - 600,) * 2)
        assert str(folder) not in [path for path, *_ in box.others()]
        assert (folder / "notes.txt").read_text() == "mine"
        (folder / "notes.txt").unlink()
        os.utime(folder, (time.time() - 600,) * 2)
        assert str(folder) not in [path for path, *_ in box.others()]
        assert not folder.exists(), "an empty one left by a kill goes"
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def test_a_wide_folder_needs_no_descriptor_for_each(box, tmp_path):
    for n in range(300):
        (tmp_path / f"wide/{n}").mkdir(parents=True)
    st = (tmp_path / "wide").stat()
    was = resource.getrlimit(resource.RLIMIT_NOFILE)
    resource.setrlimit(resource.RLIMIT_NOFILE, (min(200, was[1]), was[1]))
    try:
        box.open_up(st.st_dev, st.st_ino, str(tmp_path / "wide"))
    finally:
        resource.setrlimit(resource.RLIMIT_NOFILE, was)


def _stand_in(name, tmp_path, *args, stdin=""):
    """One of bin/'s scripts, its folders those of `tmp_path`."""
    script = (TRY / "bin" / name).read_text().replace("/run/try-host", str(tmp_path)) \
        .replace("/run/try-box", str(tmp_path))
    return subprocess.run(["bash", "-c", script, name, *args], capture_output=True, text=True,
                          input=stdin)


needs_jq = pytest.mark.skipif(not shutil.which("jq"), reason="needs jq")


@needs_jq
def test_the_windows_are_told_as_hyprland_tells_them(box, monkeypatch, tmp_path):
    monkeypatch.setattr(box, "inner_pid", lambda pid: {900: 12}.get(pid))
    full = "503c5bb2d54e45b7e4d0c9cdfa739502"
    tree = {"id": 1, "nodes": [{"id": 2, "nodes": [], "floating_nodes": [
        {"id": 5, "pid": 900, "app_id": "try-render", "name": "Render \"x\"",
         "foreign_toplevel_identifier": full}]},
        {"id": 6, "pid": 901, "name": "outside the box", "foreign_toplevel_identifier": "f" * 32}]}
    (tmp_path / "windows").write_text(json.dumps(box.windows_of(tree)))
    got = json.loads(_stand_in("hyprctl", tmp_path, "clients", "-j").stdout)
    assert got == [{"address": "0x5", "class": "try-render", "title": "Render \"x\"", "pid": 12,
                    "stableId": full[-16:]}]
    os.utime(tmp_path / "windows", (time.time() - 60,) * 2)
    assert _stand_in("hyprctl", tmp_path, "clients", "-j").returncode == 1, "an old list is none"
    assert _stand_in("hyprctl", tmp_path, "dispatch", "exec", "x").returncode == 1
    assert _stand_in("grim", tmp_path, "-T", "0" * 16, "-").returncode == 1


def test_a_process_outside_a_box_has_no_number_in_one(box):
    assert box.inner_pid(os.getpid()) is None or os.path.exists("/.dockerenv")
    assert box.inner_pid(None) is None and box.inner_pid(2 ** 30) is None


@needs_jq
def test_the_pretend_phone_gets_the_exact_text(tmp_path):
    text = "“a b.zip” arrived; $(id) \\n <b>"
    assert _stand_in("notify-phone", tmp_path, stdin=text).returncode == 0
    assert _stand_in("notify-phone", tmp_path, "-t", "Hi", "two", "words").returncode == 0
    got = [json.loads(line) for line in (tmp_path / "phone.log").read_text().splitlines()]
    assert [(m["title"], m["text"]) for m in got] == [("", text), ("Hi", "two words")]
    assert text in (tmp_path / "notices.log").read_text()


def test_the_box_is_not_given_the_window_programs_own_socket(box, tmp_path):
    cmd, fds = box.box_command(tmp_path, tmp_path / "sway/wayland-1", None)
    for fd in fds:
        os.close(fd)
    under = [source for _, source, _ in _mounts(cmd) if "/sway" in source]
    assert under == [str(tmp_path / "sway/wayland-1")]
    assert not any("sway.sock" in word or word == "SWAYSOCK" for word in cmd)


def test_a_test_and_the_persons_own_do_not_see_each_other(box):
    made = [Path(tempfile.mkdtemp(prefix=p, dir="/tmp")) for p in (box.PREFIX, box.TEST_PREFIX)]
    try:
        for folder in made:
            (folder / "owner").write_text("1 1\n")
        mine = [path for path, *_ in box.others()]
        box.PREFIX = box.TEST_PREFIX
        tests = [path for path, *_ in box.others()]
        assert str(made[0]) in mine and str(made[1]) not in mine
        assert str(made[1]) in tests and str(made[0]) not in tests
    finally:
        for folder in made:
            shutil.rmtree(folder)


def test_the_copy_never_locks_itself():
    """It has no password to unlock with."""
    assert json.loads((TRY / "shell.json").read_text())["idle"] == {"screensaver": 0, "lock": 0}


@pytest.mark.parametrize("job, code", [("build", 0), ("tests", 1), ("download", 0)])
def test_the_things_to_watch_end_as_they_say_and_again(tmp_path, job, code):
    (tmp_path / "Downloads").mkdir()
    for _ in range(2):
        got = subprocess.run([str(TRY / "jobs" / job), "1"], env={**os.environ, "HOME": str(tmp_path)})
        assert got.returncode == code
        left = [f.name for f in (tmp_path / "Downloads").iterdir()]
        assert left == (["holiday-photos.zip"] if job == "download" else [])


def _look(box, monkeypatch, tmp_path, picture="theme/backgrounds/a.png", **files):
    me, copy = tmp_path / "me", tmp_path / "copy"
    now = me / ".local/state/omarchy/current"
    for d in (now / "theme/backgrounds", me / ".config/omarchy", me / ".local/state/agentvoice",
              me / "Pictures", copy / ".local/state/omarchy/current", copy / ".config/omarchy",
              copy / ".local/state/agentvoice"):
        d.mkdir(parents=True)
    said = {".local/state/omarchy/current/theme/colors.toml": 'accent = "#ff0000"\n',
            ".local/state/omarchy/current/theme/CLAUDE.md": "PRIVATE",
            ".config/omarchy/shell.toml": '[font]\nbase-size = 10\n[other]\nkey = "PRIVATE"\n',
            ".config/omarchy/shell.json": "PRIVATE",
            ".local/state/agentvoice/window.json":
                '{"version": 1, "width": 2786, "height": 1780, "text": 170, "more": "PRIVATE"}', **files}
    for name, text in said.items():
        (me / name).write_text(text)
    (now / "theme/backgrounds/a.png").write_text("picture")
    (me / "Pictures/family.png").write_text("PRIVATE")
    (now / "background").symlink_to(now / picture if picture.startswith("theme") else me / picture)
    monkeypatch.setattr(Path, "home", lambda: me)
    for name in ("XDG_STATE_HOME", "XDG_CONFIG_HOME"):
        monkeypatch.delenv(name, raising=False)
    box.look(copy, True)
    return copy, {str(f.relative_to(copy)): f.read_text() for f in copy.rglob("*") if f.is_file()}


def test_the_copy_looks_like_the_persons_and_holds_no_more(box, monkeypatch, tmp_path):
    copy, got = _look(box, monkeypatch, tmp_path)
    now = ".local/state/omarchy/current/"
    assert got == {now + "theme/colors.toml": 'accent = "#ff0000"\n', now + "background": "picture",
                   now + "background.png": "picture",
                   ".config/omarchy/shell.toml": "[font]\nbase-size = 10\n",
                   ".local/state/agentvoice/window.json":
                       '{"version": 1, "width": 2786, "height": 1780, "text": 170}'}


def test_a_picture_of_the_persons_own_stays_out(box, monkeypatch, tmp_path):
    _, got = _look(box, monkeypatch, tmp_path, picture="Pictures/family.png")
    assert not any("background" in name for name in got) and "PRIVATE" not in "".join(got.values())


@pytest.mark.parametrize("odd", ["", "[", '[font]\nbase-size = "PRIVATE"\n', "font = 3\n"])
def test_sizes_that_make_no_sense_are_left_out(box, monkeypatch, tmp_path, odd):
    _, got = _look(box, monkeypatch, tmp_path, **{
        ".config/omarchy/shell.toml": odd, ".local/state/agentvoice/window.json":
        '{"version": 1, "width": "PRIVATE", "height": 1, "text": 1}'})
    assert ".config/omarchy/shell.toml" not in got and "PRIVATE" not in "".join(got.values())


def _inside(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    spec = importlib.util.spec_from_file_location("try_inside", TRY / "inside.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    said = []
    monkeypatch.setattr(mod.subprocess, "run", lambda argv, **kw: said.append((argv, kw)))
    return mod, said


def test_all_five_agents_wait_there_and_no_google_sign_in(box, tmp_path):
    box.lay_out(tmp_path)
    home = tmp_path / "home"
    examples = {p.name for p in (ROOT / "docs/app-agents/examples").iterdir()}
    assert {p.name for p in (home / ".config/agentvoice/app-agents").iterdir()} == examples
    assert set(box.AGENTS) == examples
    assert (home / ".agents/skills/sample-design/SKILL.md").is_file()
    assert not (home / ".gemini").exists() and not list(home.rglob("antigravity-oauth*"))


def test_the_made_up_notes_are_written_as_shared_notes(monkeypatch, tmp_path):
    mod, said = _inside(monkeypatch, tmp_path)
    monkeypatch.setattr(mod, "Path", lambda _: TRY / "notes")
    mod.notes()
    assert [argv[:5] for argv, _ in said] == [["agentvoice", "agents", "notes", "communal", "write"]] * 4
    for argv, kw in said:
        assert argv[5] in {p.stem for p in (TRY / "notes").iterdir()} and kw["input"] and kw["check"]


def test_a_failed_turn_on_antigravity_says_why_once(monkeypatch, tmp_path):
    mod, said = _inside(monkeypatch, tmp_path)
    history = tmp_path / "history.jsonl"
    assert mod.cannot_answer(history, 0) == 0
    lines = [{"agent_id": "visualizer", "error": "auth"}, {"agent_id": "notes-helper", "error": "auth"},
             {"agent_id": "web-agent", "error": ""}, {"agent_id": "web-agent", "error": "auth"}]
    history.write_text("".join(json.dumps(e) + "\n" for e in lines) + "not json\n" + '{"agent_id": "vis')
    done = mod.cannot_answer(history, 0)
    assert [argv[5] for argv, _ in said] == ["Visualizer can't answer in this window",
                                             "Web agent can't answer in this window"]
    assert mod.cannot_answer(history, done) == done and len(said) == 2
    with open(history, "a") as f:       # the half line, finished
        f.write('ualizer", "error": "auth"}\n')
    mod.cannot_answer(history, done)
    assert len(said) == 3


def test_a_refused_typed_line_is_said_in_the_window(monkeypatch, tmp_path):
    mod, said = _inside(monkeypatch, tmp_path)
    log = tmp_path / "daemon.log"
    log.write_text("  \x1b[33mtyped message for “Notes helper” not sent: typing is off\x1b[0m\n"
                   "  ⌨ typed\n")
    done = mod.not_sent(log, 0)
    assert [argv[5:] for argv, _ in said] == [["Not sent to Notes helper", "typing is off"]]
    assert mod.not_sent(log, done) == done and len(said) == 1
