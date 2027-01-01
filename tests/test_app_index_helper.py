"""The index's helper: what it sends is not believed, it sees no index and no
network, and it never outlives the daemon."""
from __future__ import annotations

import json
import os
import shutil
import signal
import struct
import subprocess
import sys
import tempfile
import textwrap
import time
from pathlib import Path

import pytest

import index_help as ih
import appindex

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def world(tmp_path, monkeypatch):
    got = ih.World(tmp_path, monkeypatch)
    yield got
    got.stop()


#: The suite points XDG_RUNTIME_DIR at a scratch folder; systemctl looks for
#: the user's systemd there.
REAL_ENV = {**os.environ, "XDG_RUNTIME_DIR": f"/run/user/{os.getuid()}"}


def unit_state(unit):
    return subprocess.run(["systemctl", "--user", "is-active", unit + ".service"],
                          capture_output=True, text=True, env=REAL_ENV).stdout.strip()


@pytest.fixture
def open_world(monkeypatch):
    """A world outside /tmp, which the helper's sandbox replaces."""
    base = Path(os.path.expanduser("~")) / ".cache"
    base.mkdir(exist_ok=True)
    where = Path(tempfile.mkdtemp(prefix="zqkv-index-", dir=base))
    got = ih.World(where, monkeypatch)
    yield got
    got.stop()
    shutil.rmtree(where)


# --- a helper that lies -------------------------------------------------------

FAKE = r'''
import json, struct, sys, time
MODE = sys.argv[1]
inp, out = sys.stdin.buffer, sys.stdout.buffer
def send(o):
    b = json.dumps(o).encode()
    out.write(struct.pack(">I", len(b)) + b); out.flush()
while True:
    head = inp.read(4)
    if len(head) < 4: break
    req = json.loads(inp.read(struct.unpack(">I", head)[0]))
    if req["op"] == "list":
        entries = [["a.txt", "f", 1, 1, 14, 1]] if req["dir"] == "" else []
        if MODE == "list-escapes": entries = [["../x.txt", "f", 1, 1, 14, 1]]
        if MODE == "list-slash": entries = [["sub/x.txt", "f", 1, 1, 14, 1]]
        if MODE == "list-hidden": entries = [[".env", "f", 1, 1, 14, 1]]
        if MODE == "list-types": entries = [["a.txt", "f", "1", 1, 14, 1]]
        send({"op": "list", "dir": req["dir"], "entries": entries, "more": False, "error": ""})
        continue
    reply = {"op": req["op"], "path": req.get("path"), "stamp": req.get("stamp"),
             "status": "ok", "text": "zqkvliemarker"}
    if MODE == "garbage": out.write(b"\xff" * 64); out.flush(); continue
    if MODE == "not-json": out.write(struct.pack(">I", 4) + b"{{{{"); out.flush(); continue
    if MODE == "huge-frame": out.write(struct.pack(">I", 1 << 31) + b"zqkvliemarker"); out.flush(); continue
    if MODE == "too-much": reply["text"] = "zqkvliemarker " * 200_000
    if MODE == "slow": time.sleep(30)
    if MODE == "other-file": reply["path"] = "Documents/other.txt"
    if MODE == "other-stamp": reply["stamp"] = [9, 9, 9, 9]
    if MODE == "bad-type": reply["text"] = ["zqkvliemarker"]
    if MODE == "bad-status": reply["status"] = "zqkvliemarker"
    send(reply)
'''


@pytest.mark.parametrize("mode", ["garbage", "not-json", "huge-frame", "too-much", "slow",
                                  "other-file", "other-stamp", "bad-type", "bad-status",
                                  "list-escapes", "list-slash", "list-hidden", "list-types"])
def test_nothing_is_stored_from_a_helper_that_lies(world, tmp_path, mode):
    fake = tmp_path / "fake.py"
    fake.write_text(FAKE)
    idx = world.index(launcher=lambda root, where: [sys.executable, str(fake), mode])
    idx.reply_s = 2
    idx.start()
    began = time.monotonic()
    idx.sync(20)
    assert time.monotonic() - began < 20
    assert not world.on_disk("zqkvliemarker")
    ok, text = idx.search(world.call(), {"words": "zqkvliemarker"})
    assert "Documents/" not in text and ".env" not in text
    if not mode.startswith("list-"):
        assert ok and "1 file skipped" in text
        assert "1 file skipped" in idx.status("file-agent")["index.rebuild"]["problem"]


# --- the real helper, asked directly ------------------------------------------

def talk(root, where, *requests):
    data = b""
    for r in requests:
        b = json.dumps(r).encode()
        data += struct.pack(">I", len(b)) + b
    got = subprocess.run(appindex.direct_launcher(root, where), input=data,
                         capture_output=True, timeout=30).stdout
    out = []
    while got:
        n = struct.unpack(">I", got[:4])[0]
        out.append(json.loads(got[4:4 + n]))
        got = got[4 + n:]
    return out


def stamp(p):
    s = os.lstat(p)
    return [s.st_mtime_ns, s.st_ctime_ns, s.st_size, s.st_ino]


def test_the_helper_reads_nothing_through_a_link_or_out_of_its_root(tmp_path):
    root = tmp_path / "root"
    (root / "d").mkdir(parents=True)
    outside = tmp_path / "outside.txt"
    outside.write_text("zqkvoutside")
    (root / "d/link.txt").symlink_to(outside)
    (root / "dirlink").symlink_to(tmp_path)
    os.mkfifo(root / "d/pipe.txt")
    asks = [{"op": "read", "path": p, "stamp": stamp(root / p)}
            for p in ("d/link.txt", "d/pipe.txt")]
    asks += [{"op": "read", "path": p, "stamp": stamp(outside)}
             for p in ("../outside.txt", str(outside), "dirlink/outside.txt")]
    got = talk(root, tmp_path / "where", *asks)
    assert "zqkvoutside" not in json.dumps(got)


# --- the sandbox --------------------------------------------------------------

PROBE = r'''
import json, os, socket, sys
where, daemon = sys.argv[1], int(sys.argv[2])
got = {"index": os.path.isdir(where) and os.listdir(where)}
got["daemon"] = os.path.exists(f"/proc/{daemon}/root") and os.path.exists(f"/proc/{daemon}/root{where}/index.db")
try:
    socket.create_connection(("1.1.1.1", 53), 2); got["net"] = True
except OSError:
    got["net"] = False
got["run"] = os.path.exists(f"/run/user/{os.getuid()}/bus")
try:
    open(os.path.expanduser("~/zqkv-write-probe"), "w").close(); got["writes"] = True
except OSError:
    got["writes"] = False
print(json.dumps(got))
'''


@pytest.mark.skipif(not ih.can_sandbox(), reason="needs bwrap and a user systemd")
@pytest.mark.parametrize("which", ["helper", "converter"])
def test_inside_the_sandbox_there_is_no_index_and_no_network(tmp_path, which):
    # Not under /tmp: the sandbox replaces it, which would prove nothing.
    where = Path(os.environ["HOME"]) / ".cache" / f"zqkv-probe-{os.getpid()}-{which}"
    where.mkdir(parents=True)
    (where / "index.db").write_text("x")
    try:
        inner = [os.path.realpath(sys.executable), "-I", "-c", PROBE, str(where),
                 str(os.getpid())]
        if which == "helper":
            argv = appindex.helper_command(inner, where, unit=f"av-index-test-{os.getpid()}")
        else:
            argv = appindex.converter_command(inner)
        done = subprocess.run(argv, capture_output=True, text=True, timeout=40,
                              stdin=subprocess.DEVNULL)
        got = json.loads(done.stdout.strip().splitlines()[-1])
        assert not got["index"] and not got["daemon"]
        assert got["net"] is False and got["run"] is False and got["writes"] is False
    finally:
        (where / "index.db").unlink()
        where.rmdir()


@pytest.mark.skipif(not ih.can_sandbox(), reason="needs bwrap and a user systemd")
def test_the_whole_helper_works_inside_its_sandbox_and_leaves_no_unit(open_world):
    world = open_world
    unit = f"av-index-test-{os.getpid()}"
    world.file("Documents/a.txt", "zqkvunit words")
    world.docx("Documents/b.docx", "jqkvnested words")

    def launcher(root, where):
        return appindex.helper_command(appindex.direct_launcher(root, where), where, unit=unit)
    idx = world.built(launcher=launcher)
    ok, text = idx.search(world.call(), {"words": "zqkvunit"})
    assert ok and "a.txt" in text, text
    ok, text = idx.search(world.call(), {"words": "jqkvnested"})
    assert ok and "b.docx" in text, text           # a converter nested in the helper's sandbox
    idx.stop()

    assert ih.wait_for(lambda: unit_state(unit) == "inactive", 10), unit_state(unit)


@pytest.mark.skipif(not ih.can_sandbox(), reason="needs bwrap and a user systemd")
def test_a_unit_ends_when_the_daemon_is_killed_outright(tmp_path):
    unit = f"av-index-test-kill-{os.getpid()}"
    where = Path(os.environ["HOME"]) / ".cache" / f"zqkv-kill-{os.getpid()}"
    parent = textwrap.dedent(f'''
        import subprocess, sys, time
        sys.path.insert(0, {str(ROOT / "daemon")!r})
        import appindex
        from pathlib import Path
        argv = appindex.helper_command(appindex.direct_launcher(Path({str(tmp_path)!r}), None),
                                       Path({str(where)!r}), unit={unit!r})
        p = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        print("up", flush=True)
        time.sleep(60)
        ''')

    boss = subprocess.Popen([sys.executable, "-c", parent], stdout=subprocess.PIPE, text=True)
    try:
        assert boss.stdout.readline() == "up\n"
        assert ih.wait_for(lambda: unit_state(unit) == "active", 10), unit_state(unit)
        boss.send_signal(signal.SIGKILL)
        boss.wait()
        assert ih.wait_for(lambda: unit_state(unit) == "inactive", 10), unit_state(unit)
    finally:
        boss.kill()
        subprocess.run(["systemctl", "--user", "stop", unit + ".service"], capture_output=True,
                       env=REAL_ENV)
        where.rmdir()


def test_the_real_launcher_is_the_sandboxed_one(tmp_path):
    argv = appindex.sandbox_launcher(tmp_path, tmp_path / "where")
    assert argv[0].endswith("systemd-run") and "--user" in argv and "--pipe" in argv
    assert any("agentvoice-index-helper" in a for a in argv)
    assert "Nice=10" in argv and "CPUWeight=20" in argv
    assert any(a.endswith("bwrap") for a in argv)
    assert "--unshare-all" in argv and str(tmp_path / "where") in argv
    assert appindex.Index().launcher is appindex.sandbox_launcher


def test_the_main_helper_has_a_stop_timeout_and_no_runtime_limit(tmp_path):
    argv = appindex.sandbox_launcher(tmp_path, tmp_path / "where")
    assert "TimeoutStopSec=3s" in argv
    assert not any(arg.startswith("RuntimeMaxSec=") for arg in argv)


# --- never outliving the daemon -----------------------------------------------

def gone(pid, seconds=10):
    def dead():
        try:
            return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0] == "Z"
        except OSError:
            return True
    return ih.wait_for(dead, seconds)


def test_stop_leaves_no_helper(world):
    world.file("Documents/a.txt", "x")
    idx = world.built()
    pid = idx.helper_pid
    idx.stop()
    assert idx.helper_pid is None
    assert pid is None or gone(pid)


@pytest.mark.parametrize("busy", [False, True])
def test_a_daemon_killed_outright_takes_its_helper_with_it(tmp_path, busy):
    """`busy`: the helper is in the middle of a request and reads nothing."""
    parent = textwrap.dedent(f'''
        import subprocess, sys, struct, json, time
        sys.path.insert(0, {str(ROOT / "daemon")!r})
        import appindex
        from pathlib import Path
        root = Path({str(tmp_path)!r})
        p = subprocess.Popen(appindex.direct_launcher(root, root / "w"), stdin=subprocess.PIPE,
                             stdout=subprocess.PIPE)
        def send(o):
            b = json.dumps(o).encode(); p.stdin.write(struct.pack(">I", len(b)) + b); p.stdin.flush()
        if {busy}:
            for _ in range(2000):
                send({{"op": "list", "dir": "", "start": 0}})
        print(p.pid, flush=True)
        time.sleep(60)
        ''')
    for i in range(400):
        (tmp_path / f"a-rather-long-file-name-to-fill-the-pipe-{i}.txt").write_text("x")
    boss = subprocess.Popen([sys.executable, "-c", parent], stdout=subprocess.PIPE, text=True)
    try:
        helper = int(boss.stdout.readline())
        time.sleep(0.5)
        boss.send_signal(signal.SIGKILL)
        boss.wait()
        assert gone(helper)
    finally:
        boss.kill()


def test_batches_drain_large_replies_and_release_pipe_before_yield(world):
    path = world.file("Documents/large.txt", "x" * appindex.MB)
    idx = world.index()
    req = dict(op="read", path="Documents/large.txt", stamp=stamp(path), padding="x" * 65536)
    idx.reply_s = 5
    replies = idx._ask_many([req] * 4)
    assert len(next(replies)["text"]) == appindex.MB
    assert not idx._pipe.locked()
    replies.close()
    assert idx._ask(op="list", dir="", start=0)["entries"]


@pytest.mark.parametrize("op", ["list", "read"])
def test_pipeline_sends_ahead_and_checks_second_reply_against_second_request(world, op):
    code = """
import sys, struct, json
inp = sys.stdin.buffer
def take():
    return json.loads(inp.read(struct.unpack(">I", inp.read(4))[0]))
a, b = take(), take()
if a["op"] == "list":
    reply = dict(op="list", dir=a["dir"], entries=[], error="", more=False)
else:
    reply = dict(op="read", path=a["path"], stamp=a["stamp"], status="ok", text="x")
data = json.dumps(reply).encode()
sys.stdout.buffer.write((struct.pack(">I", len(data)) + data) * 2)
"""
    idx = world.index(lambda *a: [sys.executable, "-c", code])
    idx.reply_s = 5
    reqs = [dict(op=op, dir=p, path=p, start=0, stamp=[1]*4) for p in ("a", "b")]
    with pytest.raises(appindex._Unavailable) as failure:
        list(idx._ask_many(reqs))
    assert isinstance(failure.value.__cause__, ValueError)
    assert not idx._pipe.locked() and idx.helper_pid is None


def test_stalled_reader_times_out_and_stop_interrupts_writes(world):
    import threading
    idx = world.index(lambda *a: [sys.executable, "-c", "import time; time.sleep(30)"])
    reqs = [dict(op="list", dir="x" * 65536, start=0)] * 64
    idx.reply_s = 0.3
    with pytest.raises(appindex._Unavailable):
        list(idx._ask_many(reqs))
    assert not idx._pipe.locked() and not idx.helper_pid
    idx.reply_s = 30
    errors = []

    def run():
        try:
            list(idx._ask_many(reqs))
        except appindex._Unavailable:
            errors.append(True)

    worker = threading.Thread(target=run)
    worker.start()
    assert ih.wait_for(lambda: idx.helper_pid, 3)
    idx.stop()
    worker.join(2)
    assert errors and not idx._pipe.locked() and not idx.helper_pid


def test_search_can_quote_while_build_pipe_is_busy(world):
    world.file("Documents/a.txt", "zqkvconcurrent")
    idx = world.built()
    with idx._pipe:
        start = time.monotonic()
        ok, text = idx.search(world.call(), {"words": "zqkvconcurrent"})
        assert ok and "a.txt" in text and time.monotonic() - start < 10


def test_request_windows_never_exceed_64(world, monkeypatch):
    idx = world.index()
    sizes = []

    def exchange(reqs):
        sizes.append(len(reqs))
        return reqs

    monkeypatch.setattr(idx, "_exchange", exchange)
    for op in ("read", "list"):
        reqs = [dict(op=op, path=f"{n}.txt", dir=str(n)) for n in range(200)]
        assert list(idx._ask_many(reqs)) == reqs
    assert max(sizes) == 64
