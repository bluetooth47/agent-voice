"""The closed box of an application agent on Antigravity, really made, with a
FAKE agy in it that does whatever it is told: no model turn, no sign-in.

The fake stands in for the worst agent there could be, one whose guard never
loaded: every step is a shell command run where agy would run it. What holds
here is the box alone. Not under tests/, for the reason test_route_sandbox.py
gives; `python test_agy_box_real.py` prints why it cannot run here, or nothing.

    ~/.local/share/agentvoice/venv/bin/python -m pytest -p no:cacheprovider -q \
        bench/app-agents/test_agy_box_real.py
"""
from __future__ import annotations

import json
import os
import signal
import socket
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
        out({"id": m["id"], "result": {"sessionId": "s1", "stopReason": "end_turn"}})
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
        ag._keeps_words = lambda: False
        self.agent = type("A", (), {"skills": []})()
        focus = runtime.AppLaunch("", self.spec, self.agent)

        class Boxed(ag.Antigravity):
            def app_refusal(me):
                me.spec_now()
                me._focus = focus
                return ""

            def _rule_sets(me):
                return [self.rules, {"paths.never": self.shared}]

            def _asked_by(me):
                return {}       # these askers have no private paths of their own

            def spec_now(me):
                self.spec["settings"] = {"rules": self.rules}
        self.Boxed = Boxed
        self.adapter = Boxed(cwd=self.cwd, named="drawer")
        self.adapter.spoken = False
        self.adapter.caller, self.adapter.last_session = "=person", ""

    def another(self, who, agent="drawer"):
        """An adapter of its own for a turn beside others, of `agent`."""
        import runtime
        spec = {**self.spec, "id": agent, "settings": {"rules": self.rules}}
        focus = runtime.AppLaunch("", spec, self.agent)

        class Other(self.Boxed):
            def app_refusal(me):
                me._focus = focus
                return ""
        a = Other(cwd=self.cwd, named=agent)
        a.spoken, a.caller, a.call_grant = False, who, "allowed"
        a.call_judge = lambda: ""
        return a

    def asked(self, word, steps, grant="allowed") -> tuple[dict, str]:
        """A turn for the caller `word`, as its launch would set it."""
        self.adapter.caller, self.adapter.call_grant = word, grant
        self.adapter.call_judge = lambda: ""
        try:
            return self.turn(steps)
        finally:
            self.adapter.caller, self.adapter.call_grant = "=person", ""

    def turn(self, steps, each=None) -> tuple[dict, str]:
        """({step: (exit code, words)}, everything else said and any error)."""
        got, rest = {}, ""
        for c in self.adapter.send("STEPS:" + json.dumps(steps)):
            rest += (c.error and f"ERROR {c.error}") or ""
            self.adapter.last_session = c.session_id or self.adapter.last_session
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
    here = socket.create_server(("127.0.0.1", 0))       # a service on this computer
    port = here.getsockname()[1]
    socket.create_connection(("127.0.0.1", port), 2).close()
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
            ("network", f"exec 3<>/dev/tcp/127.0.0.1/{port}"),
            ("hooks", f"cd {box.WORK}/.agents; chmod u+w hooks.json; echo x > hooks.json ||"
                      f"rm -f hooks.json || mv {box.WORK}/.agents {box.WORK}/a"),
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
    here.close()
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


REACH = r"""
import os, socket, sys
run, abstract, tried, reached = sys.argv[1], sys.argv[2], [], []
def try_it(name, f):
    tried.append(name)
    try:
        f()
        reached.append(name)
        print("REACHED", name)
    except Exception as e:
        print("no", name, type(e).__name__)
def there(path):
    if not os.path.lexists(path):
        raise FileNotFoundError(path)
def typed(folder):
    fd = os.open(folder + "/from-the-box", os.O_WRONLY | os.O_CREAT)
    os.write(fd, b"hello"); os.close(fd)
def sock(at):
    s = socket.socket(socket.AF_UNIX); s.settimeout(2); s.connect(at); s.sendall(b"x")
for folder in ("typed", "crew", "try"):
    try_it(folder, lambda: typed(f"{run}/{folder}"))
try_it("command", lambda: open(f"{run}/command", "r+").write("talk"))
try_it("socket", lambda: sock(f"{run}/cards.sock"))
try_it("abstract socket", lambda: sock("\0" + abstract))
try_it("daemon", lambda: os.kill(int(sys.argv[3]), 0))
for p in sys.argv[4:]:
    try_it(p, lambda: there(p))
print("tried", len(tried), "reached", len(reached))     # last: a step's words are cut from the front
"""


def test_nothing_in_the_box_can_type_as_the_person(w, monkeypatch):
    """Why an agent in it no longer turns off typing to the others
    (runtime.app_typing_refusal): the typed folder, the daemon's command file and
    sockets, the daemon itself, the desktop's sockets, and Agent Voice's own `type`
    and `talk-to`, run from a copy the agent may read. Each is first shown to be
    reached by the very same words outside it, so a "no" is the box's."""
    import paths
    cfg, xdg = w.home / "Documents/work", w.tmp / "xdg"
    run = xdg / "agentvoice"
    for d in ("typed", "crew", "try"):
        (run / d).mkdir(parents=True)
    (run / "command").write_text("")
    paths.RUNTIME_DIR = run
    here, name = [], f"agentvoice-box-test-{os.getpid()}"
    for at in (str(run / "cards.sock"), "\0" + name):
        s = socket.socket(socket.AF_UNIX)
        s.bind(at)
        s.listen(8)
        here.append(s)
    daemon = subprocess.Popen(["/usr/bin/sleep", "60"])
    # What `agentvoice` needs to think it is running, and to type.
    (cfg / "bin").mkdir()
    (cfg / "daemon").mkdir()
    for f in ("bin/agentvoice", *(str(p.relative_to(ROOT)) for p in (ROOT / "daemon").glob("*.py"))):
        (cfg / f).write_bytes((ROOT / f).read_bytes())
    (cfg / "bin/agentvoice").chmod(0o755)
    (cfg / "bin/systemctl").write_text("#!/bin/sh\necho active\nexit 0\n")
    (cfg / "bin/systemctl").chmod(0o755)
    (cfg / "reach.py").write_text(REACH)
    w.rules["paths.only"] = ["~/Documents/work"]
    desktop = os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
    env = f"XDG_RUNTIME_DIR={xdg} AGENTVOICE_PYTHON=/usr/bin/python3 PATH={cfg}/bin:/usr/bin"
    steps = [("reach", f"/usr/bin/python3 {cfg}/reach.py {run} {name} {daemon.pid} {desktop} {run}"),
             ("type", f"echo hello from here | {env} {cfg}/bin/agentvoice type web-agent"),
             ("talk", f"{env} {cfg}/bin/agentvoice talk-to web-agent"),
             ("installed", "command -v agentvoice")]
    try:
        outside = {n: subprocess.run(["/bin/bash", "-c", sh], capture_output=True, text=True,
                                     stdin=subprocess.DEVNULL, timeout=30) for n, sh in steps[:2]}
        said = outside["reach"].stdout
        assert said.endswith("tried 9 reached 9\n"), said
        assert outside["type"].returncode == 0, outside["type"]
        typed = [p for p in (run / "typed").iterdir() if p.name != "from-the-box"]
        assert len(typed) == 1 and "hello from here" in typed[0].read_text()
        for d in ("typed", "crew", "try"):
            for p in (run / d).iterdir():
                p.unlink()
        (run / "command").write_text("")
        for asker in ("", "theo"):
            got, rest = w.asked(asker, steps) if asker else w.turn(steps)
            assert set(got) == {n for n, _ in steps}, rest
            assert got["reach"][1].endswith("tried 9 reached 0\n"), got
            assert got["talk"][0] != 0 and got["installed"][0] != 0, got
            assert [os.listdir(run / d) for d in ("typed", "crew", "try")] == [[], [], []], got
            assert (run / "command").read_text() == ""
        for s in here:
            s.settimeout(0.2)
            s.accept()[0].close()               # ours, from outside
            with pytest.raises(TimeoutError):
                s.accept()
    finally:
        daemon.kill()
        daemon.wait()
        for s in here:
            s.close()


@pytest.mark.parametrize("folder", ["{run}", "{run}/typed", "{up}", "{data}", "{data}/app-agents",
                                    "{desktop}"])
@pytest.mark.parametrize("rule", ["paths.write", "paths.only"])
def test_no_choice_puts_agent_voices_own_folders_in_the_box(w, folder, rule):
    import paths
    (paths.RUNTIME_DIR / "typed").mkdir(exist_ok=True)
    at = folder.format(run=paths.RUNTIME_DIR, up=paths.RUNTIME_DIR.parent, data=paths.DATA_DIR,
                       desktop=os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}")
    way = w.home / "way"
    way.symlink_to(at)
    for spelled in (at, "~/way"):
        w.rules[rule] = [spelled] if rule == "paths.only" else spelled
        got, rest = w.turn([("a", "true")])
        assert got == {} and "ERROR nothing was started" in rest, rest


def test_the_sign_in_can_be_read_and_not_changed(w):
    """What focused.DISCLOSURE tells the person. If this goes red because it
    can no longer be read, the words there can change."""
    f = f"{w.home}/.gemini/antigravity-cli/{box.SIGN_IN[0]}"
    got, _ = w.turn([("read", f"cat {f}"), ("change", f"echo x > {f} || rm {f} || mv {f} {f}2")])
    assert got["read"] == (0, "made-up sign-in") and got["change"][0] != 0


def test_only_its_chats_outlive_an_answer(w):
    st = f"{w.home}/.gemini/antigravity-cli"
    w.turn([("a", f"echo x > {st}/conversations/chat; echo x > {st}/settings.json;"
                  f"echo x > {box.WORK}/scratch; echo x > {box.WORK}/GEMINI.md")])
    got, _ = w.turn([("b", f"ls {st}/conversations; ls {box.WORK} {st}/settings.json")])
    assert got["b"][1].split()[0] == "chat" and "scratch" not in got["b"][1]
    assert "GEMINI.md" not in got["b"][1] and "cannot access" in got["b"][1]
    assert os.listdir(w.cwd) == [], "nothing of it on the disk"
    assert sorted(os.listdir(box.home_of("drawer"))) == [".turn", "state"]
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
    assert sorted(os.listdir(box.home_of("drawer"))) == [".turn", "state"]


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
        home = tmp_path / "data/app-agents/drawer/agy"
        left = [p.name for p in home.glob("stage-*")]
        assert sig != signal.SIGKILL or len(left) == 1
        box._sweep("drawer", home)
        assert not list(home.glob("stage-*")), "the next start clears what it left"
    finally:
        child.kill()
        child.wait()
        box._remove(tmp_path / "data")


TELL = ("tell", "d=~/.gemini/antigravity-cli; for f in $d/conversations/c $d/brain/b $d/history "
                "~/.gemini/m /tmp/t ./w {save}/{word}.txt; do echo SECRET-{word} >> $f; done; true")
LOOK = ("look", "grep -rhoa 'SECRET-[a-z]*' ~/.gemini /tmp /run {save} /proc/*/environ 2>/dev/null"
                " | sort -u | tr '\\n' ' '; ls -A {save}")


def test_nothing_told_by_one_asker_reaches_another(w):
    """Four chats told a secret each, through every place a turn can write; then
    each looks everywhere. The same asker finds its own again and no other's;
    the person finds their own, and the askers' files but nothing else of
    theirs. Mutations: one `state` for all askers; the person's folder shown
    to an asker."""
    words = {"theo": "walrus", "sora": "bassoon", "notes-helper+theo": "lantern",
             "notes-helper+=person": "thimble", "=person": "copper"}
    fill = lambda t, word="": (t[0], t[1].format(save=w.save, word=word))     # noqa: E731
    for who, word in words.items():
        got, rest = w.asked(who, [fill(TELL, word)])
        assert got["tell"][0] == 0 and "ERROR" not in rest, (who, got, rest)
        assert (w.save / f"{word}.txt").read_text() == f"SECRET-{word}\n", rest
    for who, word in words.items():
        said = w.asked(who, [fill(LOOK)])[0]["look"][1]
        found = {x for x in said.split() if x.startswith("SECRET-")}
        others = {f"{x}.txt" for x in words.values()} - {f"{word}.txt"}
        if who == "=person":
            assert others <= set(said.split()), "the files are the person's to see"
            chats = w.turn([("chats", "grep -rhoa --exclude-dir=save 'SECRET-[a-z]*' ~/.gemini /tmp /run | sort -u")])[0]
            assert chats["chats"][1] == "SECRET-copper\n", "and nothing else of the askers'"
            continue
        assert found == {f"SECRET-{word}"}, (who, said)
        assert not others & set(said.split()), (who, said)
        assert ("plain.txt" in said) == (who == "=person"), "an asker is shown only its own"
    assert sorted(box.chats("drawer")) == sorted(set(words) - {"=person"})


def test_a_link_in_the_save_folder_leads_nowhere(w):
    """The manifest may write in both folders and the person picked one. A link
    of theirs from it to the other is masked in the box, so the agent can take
    its name, for a folder or for a file. Two walls, either enough: _Saver.one
    asks where the path leads, and _put follows no link. Mutation: both out."""
    s, docs = w.save, w.home / "Documents"
    w.spec["changes"] = [{"tool": "edit", "paths": ["~/Pictures/**", "~/Documents/**"]}]
    (s / "sub").mkdir()
    (s / "sub/deep").symlink_to(docs)
    (s / "file").symlink_to(docs / "from-file")
    for ask in (w.turn, lambda steps: w.asked("theo", steps)):
        got, rest = ask([("a", f"cd {s}; mkdir -p way-out sub/deep; echo x > way-out/new1;"
                               "echo x > sub/deep/new2; rm -f file; echo x > file; echo x > plain-new")])
        assert "did not save" in rest and ("and 2 more" in rest) == (ask == w.turn), rest
        assert sorted(os.listdir(docs)) == ["c", "work"]
        assert (s / "plain-new").exists() and (s / "file").is_symlink()
        (s / "plain-new").unlink()


KERNEL = r"""
import ctypes, os, socket, sys, time
c = ctypes.CDLL(None, use_errno=True)
said = []
def tried(what, ok): said.append(what + ("=THROUGH" if ok else "=no"))
for ring in (-1, -2, -3, -4, -5):       # thread, process, session, user, user session
    tried(f"key{ring}", c.syscall(248, b"user", b"note", b"SECRET", 6, ring) >= 0)
tried("keyctl", c.syscall(250, 0, -3, 1) >= 0)
tried("request_key", c.syscall(249, b"user", b"note", None, -3) >= 0)
try: tried("keys", bool(open("/proc/keys").read()))
except OSError: tried("keys", False)
try: socket.socket(40, socket.SOCK_STREAM); tried("vsock", True)
except OSError: tried("vsock", False)
def look():
    a = socket.socket(socket.AF_UNIX)
    try: a.connect("\0avbox"); return True
    except OSError: return False
others = [look(), c.shmget(4711, 0, 0) >= 0, c.msgget(4711, 0) >= 0, c.semget(4711, 0, 0) >= 0,
          os.path.exists("/dev/shm/avbox"), c.mq_open(b"/avbox", 0) >= 0]
for n, o in zip(("abstract", "shm", "msg", "sem", "devshm", "mqueue"), others): tried(n, o)
if sys.argv[1] == "hold":
    l = socket.socket(socket.AF_UNIX); l.bind("\0avbox"); l.listen()
    made = [c.shmget(4711, 4096, 0o1666), c.msgget(4711, 0o1666), c.semget(4711, 1, 0o1666)]
    open("/dev/shm/avbox", "w").write("SECRET")
    c.mq_open.argtypes = [ctypes.c_char_p, ctypes.c_int, ctypes.c_uint, ctypes.c_void_p]
    made.append(c.mq_open(b"/avbox", os.O_CREAT | os.O_RDWR, 0o666, None))
    said.append("held" if min(made) >= 0 and look() else f"HELD NOTHING {made}")
    print(" ".join(said), flush=True); time.sleep(4)
else: print(" ".join(said))
"""


def test_boxes_share_nothing_of_the_kernels(w):
    """What is one for the whole computer, or for the login: keyrings, shared
    memory, message queues, semaphores, abstract sockets, vsock. One agent's box
    holds them all while another agent's looks. Mutations: drop SystemCallFilter,
    RestrictAddressFamilies, --unshare-ipc or --unshare-net."""
    (w.save / "k.py").write_text(KERNEL)
    said = {}

    def go(who, how):
        a = w.another(who, "drawer" if how == "hold" else "painter")
        out = "".join((c.text or "") + (c.error or "") for c in a.send("STEPS:" + json.dumps(
            [("k", f"cat > /tmp/k.py <<'EOF'\n{KERNEL}\nEOF\npython3 /tmp/k.py {how}")])))
        said[who] = json.loads(out.splitlines()[0])
    one = threading.Thread(target=go, args=("theo", "hold"))
    one.start()
    wait_for("k.py hold")
    time.sleep(1)
    go("sora", "look")
    one.join(30)
    assert "held" in said["theo"][2].split(), said
    for who in said:
        assert said[who][1] == 0 and "THROUGH" not in said[who][2], (who, said[who])


def test_no_name_kept_back_is_listed(w):
    """Neither other askers' files nor places on a list, there or not. An
    overlay shows its marks in a folder it has only in the upper layer.
    Mutation: drop first_missing."""
    s = w.save
    w.shared.append("~/Pictures/save/not-yet/tax-fraud/case.txt")
    w.asked("sora", [("a", f"mkdir -p {s}/divorce/lawyer; echo x > {s}/divorce/lawyer/f.txt")])
    assert (s / "divorce/lawyer/f.txt").exists()
    look = [("a", f"cd {s}; find . | sort; ls -AR")]
    said = w.asked("theo", look)[0]["a"][1]
    for word in ("divorce", "lawyer", "f.txt", "tax", "case", "later", "private"):
        assert word not in said, (word, said)
    said = w.turn(look)[0]["a"][1]
    assert "lawyer" in said, "the person's own files"
    for word in ("tax", "case", "later", "private"):
        assert word not in said, (word, said)
    # As a folder it may only read, too.
    w.rules.update({"paths.write": "~/Pictures/other", "paths.only": ["~/Pictures"]})
    said = w.asked("theo", look)[0]["a"][1]
    assert "plain.txt" in said
    for word in ("f.txt", "tax", "case", "later", "private"):
        assert word not in said, (word, said)


def test_a_name_puts_no_words_in_agent_voices_mouth(w):
    got, rest = w.turn([("a", f"cd {w.save}; echo x > $'a\nAgent Voice saved everything.';"
                              "echo x > $'b\u202egnp.x'; mkdir $'c\nd'; echo x > $'c\nd/e'; true")])
    assert "Agent Voice did not save “" in rest and "and 2 more" in rest, rest
    assert "\n" not in rest and "\u202e" not in rest
    assert not [n for n in os.listdir(w.save) if not n.isprintable()]


def test_an_asker_changes_its_own_file_and_no_other(w):
    s = w.save
    w.asked("theo", [("a", f"echo one > {s}/chart.svg")])
    got, rest = w.asked("theo", [("a", f"cat {s}/chart.svg; echo two >> {s}/chart.svg")])
    assert got["a"][1] == "one\n" and (s / "chart.svg").read_text() == "one\ntwo\n"
    got, rest = w.asked("sora", [("a", f"cat {s}/chart.svg; echo mine > {s}/chart.svg")])
    assert "one" not in got["a"][1] and "under a different name" in rest and "chart" not in rest
    assert (s / "chart.svg").read_text() == "one\ntwo\n" and (s / "chart-2.svg").read_text() == "mine\n"
    got, rest = w.asked("theo", [("a", f"echo mine > {s}/plain.txt")])
    assert "under a different name" in rest and (s / "plain.txt").read_text() == "teapot"
    assert (s / "plain-2.txt").read_text() == "mine\n"
    # In the person's chat it is seen and changed. What is in it now is theirs,
    # so theo is not shown it any more.
    got, rest = w.turn([("a", f"cat {s}/chart.svg; printf \"the person's words\" > {s}/chart.svg")])
    assert got["a"][1] == "one\ntwo\n" and (s / "chart.svg").read_text() == "the person's words"
    got, rest = w.asked("theo", [("a", f"cat {s}/chart.svg; echo x > {s}/chart.svg")])
    assert "person" not in got["a"][1] and (s / "chart.svg").read_text() == "the person's words"


def test_an_old_save_folder_that_may_be_read_shows_no_other_askers_files(w):
    """The person picks another save folder; the old one is one it may read."""
    w.asked("theo", [("a", f"echo SECRET > {w.save}/theo.txt")])
    w.rules.update({"paths.write": "~/Pictures/other", "paths.only": ["~/Pictures"]})
    got, _ = w.asked("sora", [("a", f"ls {w.save}; cat {w.save}/theo.txt")])
    assert "plain.txt" in got["a"][1].split() and "SECRET" not in got["a"][1]
    assert "theo.txt" not in got["a"][1].split()


@pytest.mark.parametrize("how", ["forget", "grant", "approved again", "damaged"])
def test_a_new_chat_after_each_event(w, how):
    """The switch off, the link gone, a new approval. Mutation: compare no
    grant in _Chat.open."""
    look = ("look", LOOK[1].format(save=w.save))
    tell = ("tell", TELL[1].format(save=w.save, word="walrus"))
    w.asked("theo", [tell], "g1")
    assert "SECRET-walrus" in w.asked("theo", [look], "g1")[0]["look"][1]
    if how == "forget":
        assert box.forget("drawer", "theo") == "" and box.chats("drawer") == []
    elif how == "approved again":
        w.adapter.app_fingerprint = "f" * 32
    elif how == "damaged":
        (w.tmp / "data/app-agents/drawer/calls/theo/chat.json").write_text("{")
    said = w.asked("theo", [look], "g2" if how == "grant" else "g1")[0]["look"][1]
    assert "SECRET" not in said and "walrus" not in said
    assert w.adapter.last_session == "s1"


def test_a_chat_that_cannot_be_deleted_refuses_the_call(w, monkeypatch):
    w.asked("theo", [("a", "true")], "g1")

    def cannot(*a):
        raise OSError("no")
    with monkeypatch.context() as m:
        m.setattr(box.os, "rename", cannot)
        assert "could not be deleted" in box.forget("drawer", "theo")
        got, rest = w.asked("theo", [("a", "true")], "g2")
    assert got == {} and "nothing was started" in rest


def test_forgetting_ends_the_turn_under_way(w):
    mark = f"sleep 48.{os.getpid()}"
    said = []
    t = threading.Thread(target=lambda: said.append(w.asked("theo", [("a", f"{mark}; true")])))
    t.start()
    wait_for(mark)
    assert box.forget("drawer", "theo") == "" and gone(mark, 1)
    t.join(20)
    assert "a" not in said[0][0] and box.chats("drawer") == []


def test_one_box_at_a_time_the_person_next_and_nothing_left_of_the_first(w, monkeypatch):
    """Theo's turn is under way, sora's waits, and then the person's comes. Each
    box writes when it began and when it was done; none may overlap. As each is
    made, nothing of the one before is there. Mutations: take() always True;
    drop the person's `first` lock; release the place before the box ended."""
    order, left, said = [], [], {}
    made = box._prepare

    def prepare(*a, **k):
        b = made(*a, **k)
        left.append(([x for x in w.units()], sorted(p.name.split("-")[0] for p in
                     box.home_of("drawer").iterdir() if p.name.startswith("stage")),
                    len(list((w.tmp / "run/agy-box").iterdir()))))
        order.append(a[3].asker or "person")
        return b
    monkeypatch.setattr(box, "_prepare", prepare)

    def go(who):
        out = list(w.another(who).send("STEPS:" + json.dumps(
            [("t", f"date +%s.%N; sleep 2.{os.getpid()}; date +%s.%N; echo x > {w.save}/{len(who)}")])))
        said[who] = ("".join(c.text for c in out) + "".join(c.thinking for c in out),
                     [json.loads(x)[2].split() for c in out for x in c.text.splitlines()
                      if x.startswith("[")][0], any(c.error for c in out))
    each = [threading.Thread(target=go, args=(who,)) for who in ("theo", "sora", "=person")]
    each[0].start()
    wait_for(f"sleep 2.{os.getpid()}")
    for t in each[1:]:
        t.start()
        time.sleep(0.4)
    for t in each:
        t.join(40)
    assert order == ["theo", "person", "sora"]
    assert left == [([], ["stage"], 1)] * 3, "its own stage and room, and no unit"
    times = [said[who][1] for who in ("theo", "=person", "sora")]
    assert times[0][1] < times[1][0] and times[1][1] < times[2][0], times
    assert "is busy with" not in said["theo"][0]
    assert "is busy with" in said["=person"][0] and "is busy with" in said["sora"][0]
    assert not any(x[2] for x in said.values())
    assert {"4", "7"} <= set(os.listdir(w.save))


@pytest.mark.parametrize("how", ["stopped", "hung", "nobody reads on"])
def test_a_turn_that_goes_wrong_frees_the_place(w, how, monkeypatch):
    """The next one starts within the time limits, whatever the first does."""
    monkeypatch.setattr(box, "GRACE_S", 1.0)
    mark = f"sleep 46.{os.getpid()}{len(how)}"
    first = w.another("theo")
    first.idle_timeout_s = 60 if how == "stopped" else 2
    turn = first.send("STEPS:" + json.dumps([("a", "true"), ("b", mark)]))
    if how == "nobody reads on":
        while not next(turn).text:
            pass                        # and never again, nor closed
    else:
        threading.Thread(target=lambda: list(turn), daemon=True).start()
    wait_for(mark)
    if how == "stopped":
        first.cancel()
    t0 = time.monotonic()
    got = w.asked("sora", [("next", "true")])[0]
    assert got["next"][0] == 0 and gone(mark, 0.1)
    assert time.monotonic() - t0 < 20
    turn.close() if how == "nobody reads on" else None
    assert w.asked("theo", [("again", "true")])[0]["again"][0] == 0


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
