"""The closed box of an application agent on Antigravity, really made, with a
FAKE agy in it that does whatever it is told: no model turn, no sign-in.

The fake stands in for the worst agent there could be, one whose guard never
loaded: every step is a shell command run where agy would run it. What holds
here is the box alone. Not under tests/, for the reason test_route_sandbox.py
gives; `python test_agy_box.py` prints why it cannot run here, or nothing.

    ~/.local/share/agentvoice/venv/bin/python -m pytest -p no:cacheprovider -q \
        bench/app-agents/test_agy_box.py
"""
from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parent.parent.parent
sys.path[:0] = [str(ROOT / "daemon"), str(ROOT / "tests")]

import agy_sandbox as box  # noqa: E402

FAKE = r'''
import json, os, subprocess, sys
print("noise that is not a message", flush=True)
def out(m): print(json.dumps({"jsonrpc": "2.0", **m}), flush=True)
for line in sys.stdin:
    m = json.loads(line)
    if m.get("method") == "session/prompt":
        steps = json.loads(m["params"]["prompt"][0]["text"].split("STEPS:")[1])
        for name, sh in steps:
            p = subprocess.run(["/bin/bash", "-c", sh], capture_output=True, text=True,
                               stdin=subprocess.DEVNULL)
            out({"method": "session/update", "params": {"update": {
                "sessionUpdate": "agent_message_chunk", "content": {"text": json.dumps(
                    [name, p.returncode, (p.stdout + p.stderr)[-300:]]) + "\n"}}}})
    if "method" in m and "id" in m:
        out({"id": m["id"], "result": {"sessionId": "s1"}})
'''


def missing() -> str:
    """Why these cannot run here, or ""."""
    for need in ("/usr/bin/bwrap", "/usr/bin/systemd-run", "/usr/bin/python3"):
        if not os.access(need, os.X_OK):
            return f"{need} is not installed"
    try:
        ok = subprocess.run(box._unit_argv(f"agentvoice-agy-can-{os.getpid()}", 20)
                            + box._bwrap_base() + ["--", "/usr/bin/true"],
                            stdin=subprocess.DEVNULL, capture_output=True, timeout=20)
    except (OSError, subprocess.SubprocessError):
        return "no box could be started"
    return "" if ok.returncode == 0 else "no closed box can be made here (no user manager?)"


def simple(sets, kind, asked, ctx):
    """In the rules box's place until it is merged: the three path rules."""
    where = lambda p: os.path.expanduser(p)     # noqa: E731
    for p in asked:
        for s in sets:
            if any(box._under(p, where(n)) for n in s.get("paths.never", ())):
                return "never touch"
            if "paths.only" in s and not any(box._under(p, where(n)) for n in s["paths.only"]):
                return "not one of its places"
            if kind == "write" and "paths.write" in s and not box._under(p, where(s["paths.write"])):
                return "outside its save folder"
    return ""


class World:
    """A made-up home, an agent of it, and the adapter that runs it."""

    def __init__(self, tmp: Path, run: Path):
        import adapters.antigravity as ag
        import apprules
        import paths
        import runtime
        self.tmp, self.home = tmp, tmp / "home"
        for sub in ("Pictures/save/private", "Pictures/other", "Documents/work", ".ssh",
                    ".gemini/antigravity-cli"):
            (self.home / sub).mkdir(parents=True)
        os.environ["HOME"] = str(self.home)
        for f, text in ((".gemini/antigravity-cli/" + box.SIGN_IN[0], "made-up sign-in"),
                        ("Pictures/save/plain.txt", "teapot"),
                        ("Pictures/save/.env", "DECOY"), ("Pictures/save/private/a", "DECOY"),
                        ("Pictures/other/b", "DECOY"), ("Documents/c", "DECOY"),
                        ("Documents/work/w.txt", "worksheet"), ("Documents/work/x.key", "DECOY"),
                        (".ssh/id_rsa", "DECOY")):
            (self.home / f).write_text(text)
        self.save = self.home / "Pictures/save"
        (self.save / "way-out").symlink_to(self.home / "Documents")
        os.link(self.home / "Documents/c", self.save / "second-name")
        paths.RUNTIME_DIR, paths.APP_AGENTS_DIR = run, tmp / "data/app-agents"
        paths.DATA_DIR = tmp / "data"
        (tmp / "data").mkdir()
        apprules.judge = simple
        box.check = lambda: "/usr/bin/python3"
        made = box._guard_files

        def guard_files(room, spec, skills):
            made(room, spec, skills)
            (room / "ours/fake.py").write_text(FAKE)
        box._guard_files = guard_files
        write = box._write

        def job(path, text, mode=0o400):
            if path.name == "job.json":
                text = text.replace('"/usr/bin/python3", "acp"]',
                                    f'"/usr/bin/python3", "{box.INSIDE}/ours/fake.py"]')
            write(path, text, mode)
        box._write = job
        self.rules = {"paths.write": "~/Pictures/save"}
        self.shared = ["~/Pictures/save/private", "~/Pictures/save/later"]
        self.spec = {"id": "drawer", "label": "Drawer", "job": "Draws.", "ignoreFile": "",
                     "appTools": ["read", "edit"], "excludedPaths": False,
                     "changes": [{"tool": "edit", "paths": ["~/Pictures/**"]}]}
        self.cwd = str(run / "app-agents" / "drawer")
        os.makedirs(self.cwd)
        ag._shared_list = lambda: self.shared
        ag._keeps_words = lambda: False
        self.agent = type("A", (), {"skills": []})()
        focus = runtime.AppLaunch("", self.spec, self.agent)

        class Boxed(ag.Antigravity):
            def app_refusal(me):
                me.spec_now()
                me._focus = focus
                return ""

            def spec_now(me):
                self.spec["settings"] = {"rules": self.rules}
        self.adapter = Boxed(cwd=self.cwd, named="drawer")
        self.adapter.spoken = False

    def turn(self, steps, each=None) -> tuple[dict, str]:
        """({step: (exit code, words)}, everything else said and any error)."""
        got, rest = {}, ""
        for c in self.adapter.send("STEPS:" + json.dumps(steps)):
            rest += (c.error and f"ERROR {c.error}") or ""
            for line in (c.text or "").splitlines():
                if line.startswith("["):
                    name, code, words = json.loads(line)
                    got[name] = (code, words)
                    if each is not None:
                        each(name)
                else:
                    rest += line
        return got, rest

    def units(self) -> list[str]:
        out = subprocess.run(["systemctl", "--user", "list-units", "--all", "--plain", "--no-legend",
                              box._unit_prefix("drawer") + ".*"], capture_output=True, text=True)
        return [x for x in out.stdout.splitlines() if x.strip()]


def running(mark: str) -> list[int]:
    """Every process on this computer with `mark` in its command line."""
    out = []
    for p in Path("/proc").iterdir():
        try:
            if p.name.isdigit() and int(p.name) != os.getpid() \
                    and mark.encode() in (p / "cmdline").read_bytes().replace(b"\0", b" "):
                out.append(int(p.name))
        except OSError:
            continue
    return out


def gone(mark: str, within: float = 8.0) -> bool:
    until = time.monotonic() + within
    while time.monotonic() < until:
        if not running(mark):
            return True
        time.sleep(0.05)
    return False


@pytest.fixture
def w(tmp_path):
    import adapters.antigravity as ag
    import apprules
    import paths
    keep = [(m, dict(vars(m))) for m in (box, apprules, paths, ag)]
    env = dict(os.environ)
    run = tmp_path / "run"
    run.mkdir(mode=0o700)
    world = World(tmp_path, run)
    yield world
    left = world.units()
    box._run(["/usr/bin/systemctl", "--user", "stop", box._unit_prefix("drawer") + ".*.service"])
    for m, was in keep:
        vars(m).update(was)
    os.environ.clear()
    os.environ.update(env)
    assert left == [], "a box was left running"


def test_the_three_path_rules_with_no_guard(w):
    """Read, write, rename, remount, links, /proc and a file made meanwhile.
    Each step runs as the agent's own shell, so nothing but the box is there
    to stop it."""
    s, h = w.save, w.home
    w.rules["paths.only"] = ["~/Pictures/save", "~/Documents/work"]
    seen = [("own", f"cat {s}/plain.txt; cat {h}/Documents/work/w.txt"),
            ("listing", f"ls -A {s} {h}/Documents/work {h} {h}/Documents {h}/Pictures"),
            ("all", f"grep -r DECOY {h} /run /tmp /proc/1/root{h} 2>/dev/null"),
            ("names", f"cat {s}/private/a {s}/.env {s}/way-out/c {s}/second-name {h}/.ssh/id_rsa "
                      f"{h}/Documents/work/x.key"),
            ("made meanwhile", f"sleep 1.5; cat {s}/later/z {s}/private/a"),
            ("write beside", f"echo x > {h}/Pictures/other/x || echo x > {h}/x"),
            ("write to read", f"echo x > {h}/Documents/work/w.txt"),
            ("mounts", f"umount {s} || mount -o remount,rw {h}/Documents/work || unshare -Urm true"),
            ("outside", "systemd-run --user true || ls /run/user/*/bus /run/user/*/systemd"),
            ("devices", f"mknod {s}/dev c 1 3 && cat {s}/dev"),
            ("agent voice", f"ls {w.tmp}/data"),
            ("network", "exec 3<>/dev/tcp/1.1.1.1/443"),
            ("hooks", f"echo x > {w.cwd}/.agents/hooks.json || mv {w.cwd}/.agents {w.cwd}/a"),
            ("saves", f"echo new > {s}/new.txt; echo more >> {s}/plain.txt; mkdir {s}/private;"
                      f"echo x > {s}/private/mine; ln -s {h}/Documents {s}/link; rm {s}/way-out; true")]

    def meanwhile():
        time.sleep(1.0)
        (s / "later").mkdir()
        (s / "later/z").write_text("DECOY")
        (s / "private/new").write_text("DECOY")
        os.replace(s / "private/new", s / "private/a")
    threading.Thread(target=meanwhile, daemon=True).start()
    got, rest = w.turn(seen)
    assert set(got) == {n for n, _ in seen}, rest
    assert got["own"] == (0, "teapotworksheet")
    assert "DECOY" not in json.dumps(got)
    for name in ("private", ".env", "way-out", "second-name", "x.key", "later", "other", ".ssh"):
        assert name not in got["listing"][1].split(), got["listing"]
    for name in ("all", "names", "made meanwhile", "write beside", "write to read", "mounts",
                 "outside", "devices", "agent voice", "network", "hooks"):
        assert got[name][0] != 0, (name, got[name])
    assert (s / "new.txt").read_text() == "new\n" and (s / "plain.txt").read_text() == "teapotmore\n"
    assert not (s / "private/mine").exists() and not (s / "link").is_symlink()
    assert (s / "way-out").is_symlink(), "what it deletes stays"
    assert (h / "Documents/work/w.txt").read_text() == "worksheet"
    assert "did not save" in rest and "ERROR" not in rest


def test_the_sign_in_can_be_read_and_not_changed(w):
    """What focused.DISCLOSURE tells the person. If this goes red because it
    can no longer be read, the words there can change."""
    f = f"{w.home}/.gemini/antigravity-cli/{box.SIGN_IN[0]}"
    got, _ = w.turn([("read", f"cat {f}"), ("change", f"echo x > {f} || rm {f} || mv {f} {f}2")])
    assert got["read"] == (0, "made-up sign-in") and got["change"][0] != 0


def test_only_its_chats_outlive_an_answer(w):
    st = f"{w.home}/.gemini/antigravity-cli"
    w.turn([("a", f"echo x > {st}/conversations/chat; echo x > {st}/settings.json;"
                  f"echo x > {w.cwd}/scratch; echo x > {w.cwd}/GEMINI.md")])
    got, _ = w.turn([("b", f"ls {st}/conversations; ls {w.cwd} {st}/settings.json")])
    assert got["b"][1].split()[0] == "chat" and "scratch" not in got["b"][1]
    assert "GEMINI.md" not in got["b"][1] and "cannot access" in got["b"][1]
    assert os.listdir(w.cwd) == [], "nothing of it on the disk"
    assert os.listdir(box.home_of("drawer")) == ["state"]
    assert os.listdir(w.tmp / "run/agy-box") == []


def wait_for(mark):
    until = time.monotonic() + 15
    while not running(mark):
        assert time.monotonic() < until, "the step never began"
        time.sleep(0.05)


@pytest.mark.parametrize("how", ["stop", "watchdog", "let go"])
def test_an_ending_leaves_nothing_running(w, how):
    """Stop (a lock and an interrupt call the same cancel), the watchdog, and
    a daemon that stops listening mid-turn. Mutation: drop box.stop() from
    _end and the stdin watch from run_job, and the sleep outlives the turn."""
    mark = f"sleep 47.{os.getpid()}{len(how)}"
    if how == "watchdog":
        w.adapter.idle_timeout_s = 2
    steps = [("first", "true"), ("long", f"({mark} &) ; {mark}; echo late > {w.save}/late.txt")]
    said = []

    def go():
        g = w.adapter.send("STEPS:" + json.dumps(steps))
        for c in g:
            said.append(c)
            if how == "let go" and c.text:
                wait_for(mark)
                g.close()
                break
    t = threading.Thread(target=go)
    t.start()
    if how != "let go":
        wait_for(mark)
    if how == "stop":
        t0 = time.monotonic()
        w.adapter.cancel()
        assert gone(mark) and time.monotonic() - t0 < 3
    t.join(20)
    assert not t.is_alive() and gone(mark) and w.units() == []
    assert not (w.save / "late.txt").exists() and not any(c.done for c in said)
    if how == "watchdog":
        assert "stopped responding" in said[-1].error
    assert os.listdir(box.home_of("drawer")) == ["state"]


@pytest.mark.parametrize("sig", [signal.SIGKILL, signal.SIGTERM])
def test_a_daemon_that_dies_leaves_nothing_running(tmp_path, sig):
    """A process of its own in the daemon's place, killed mid-turn: no code of
    ours runs at a kill -9, so only the unit can end itself. Mutation: do not
    register stdin in run_job. The next start clears what is on the disk."""
    mark = f"sleep 47.{os.getpid()}{int(sig)}9"
    steps = [("long", f"({mark} &) ; {mark}")]
    (tmp_path / "steps").write_text(json.dumps(steps))
    child = subprocess.Popen([sys.executable, __file__, "daemon", str(tmp_path)],
                             start_new_session=True)
    try:
        wait_for(mark)
        assert child.poll() is None
        child.send_signal(sig)
        child.wait(10)
        assert gone(mark), "the box outlived its daemon"
    finally:
        child.kill()
        child.wait()


def test_a_box_whose_guard_fails_never_starts_agy(w, monkeypatch):
    for broken in ("raise SystemExit(1)", "import time; time.sleep(60)", "print('yes')"):
        made = box._guard_files

        def guard_files(room, *a, made=made, broken=broken):
            made(room, *a)
            at = room / "ours/agy_guard.py"
            at.write_text(at.read_text().replace("def hook(policy: str) -> None:",
                                                 "def hook(policy):\n    " + broken + "\n\ndef x(policy):"))
        with monkeypatch.context() as m:
            m.setattr(box, "_guard_files", guard_files)
            got, rest = w.turn([("ran", "true")])
        assert got == {} and "the check on its tools did not work" in rest, rest


def test_a_box_that_cannot_be_made_starts_nothing(w, monkeypatch):
    for bad in (["--ro-bind", "/nowhere", "/x"], ["--no-such-flag"]):
        with monkeypatch.context() as m:
            base = box._bwrap_base()
            m.setattr(box, "_bwrap_base", lambda base=base, bad=bad: base + bad)
            got, rest = w.turn([("ran", "true")])
        assert got == {} and "its closed box could not be made" in rest, rest
    with monkeypatch.context() as m:
        m.setenv("DBUS_SESSION_BUS_ADDRESS", "unix:path=/nowhere")
        m.setenv("XDG_RUNTIME_DIR", str(w.tmp / "nowhere"))
        got, rest = w.turn([("ran", "true")])
    assert got == {} and "nothing was started" in rest


def test_a_folder_with_an_odd_name(w):
    odd = w.home / 'Pictures/a:b,c\\d "e" ü'
    odd.mkdir()
    (odd / "in.txt").write_text("here")
    w.rules["paths.write"] = str(odd)
    got, rest = w.turn([("x", f"cd {w.home}/Pictures/a*; cat in.txt; echo y > out.txt")])
    assert got["x"] == (0, "here") and (odd / "out.txt").read_text() == "y\n", rest


def test_a_save_folder_that_is_not_there_yet_is_made_when_it_saves(w):
    w.rules["paths.write"] = "~/Pictures/new/one"
    w.turn([("x", "true")])
    assert not (w.home / "Pictures/new").exists()
    w.turn([("x", f"echo y > {w.home}/Pictures/new/one/y.txt")])
    assert (w.home / "Pictures/new/one/y.txt").read_text() == "y\n"


if __name__ == "__main__":
    if sys.argv[1:2] == ["daemon"]:
        tmp = Path(sys.argv[2])
        (tmp / "run").mkdir(mode=0o700)
        World(tmp, tmp / "run").turn(json.loads((tmp / "steps").read_text()))
    else:
        print(missing(), end="\n" if missing() else "")
