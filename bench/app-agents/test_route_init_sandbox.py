"""HPC on the bench's sandboxed route, run for real: the application agent's
init question (permission_hook._init_verdict, adapters/claude_code.py
InitMarks) inside the bench's own bubblewrap sandbox (scratch.Scratch.spawn),
which gives the daemon a pid namespace and a /proc of its own. No model turn.

What holds there, and is shown here: the daemon, the CLI it starts and the
CLI's hook are all inside the one namespace, so every pid the hook and the
daemon read -- /proc, the kernel's peer credentials, the pidfd -- is that
namespace's; the CLI is the daemon's own child there (the bench's `claude`
wrapper execs the real one in its place: tests/test_app_bench_route.py, and
scratch.wrapper_script); so the hook believes the daemon and nobody else,
exactly as on the host route (tests/test_hpc_init_hook.py, section 7).

Not under tests/ for the reason test_route_sandbox.py gives: `pytest tests`
runs where no sandbox can be made, and a skip there fails the `full` job.
`python test_route_init_sandbox.py` prints why it cannot run here, or
nothing; run it with

    ~/.local/share/agentvoice/venv/bin/python -m pytest -p no:cacheprovider -q \\
        bench/app-agents/test_route_init_sandbox.py
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

sys.dont_write_bytecode = True
BENCH = Path(__file__).resolve().parent
ROOT = BENCH.parent.parent
sys.path.insert(0, str(BENCH))

import scratch  # noqa: E402
from test_route_sandbox import fakehome  # noqa: E402,F401 -- fixture


def _missing() -> str:
    """Why this test cannot run here, or "": everything it needs, checked
    before it is collected, so a host without one prints why rather than
    failing inside (or a skip being taken for a pass). Scratch.build copies
    the Vosk model and writes a wrapper around the real `claude`; the
    sandbox shows the Agent Voice venv; the hook believes no listener on a
    kernel without SO_PEERPIDFD, so there every answer would be
    init-unasked."""
    if not shutil.which("bwrap"):
        return "bubblewrap is not installed"
    try:
        ok = subprocess.run(["bwrap", "--unshare-pid", "--ro-bind", "/", "/", "--proc", "/proc",
                             "true"], capture_output=True, timeout=20).returncode == 0
    except (OSError, subprocess.SubprocessError):
        ok = False
    if not ok:
        return "bubblewrap cannot make a sandbox with a pid namespace here"
    if not Path("/usr/bin/python3").exists():
        return "no /usr/bin/python3"
    try:
        scratch.real_claude()
    except scratch.BenchError as e:
        return str(e)
    for what, path in (("the Agent Voice venv", scratch.VENV_PY),
                       ("the Vosk model", scratch.REAL_MODELS / scratch.VOSK)):
        if not Path(path).exists():
            return f"{what} is not installed ({path})"
    sys.path.insert(0, str(ROOT / "daemon"))
    try:
        import permission_hook
        if not permission_hook.pidfd_supported():
            return "this kernel gives no pidfd for a socket's peer (SO_PEERPIDFD, Linux 6.5)"
    finally:
        sys.path.remove(str(ROOT / "daemon"))
    return ""


MISSING = _missing()
needs_sandbox = pytest.mark.skipif(bool(MISSING), reason=MISSING or "sandbox available")

#: Run inside the sandbox as the daemon: serves the real InitMarks, starts
#: the CLI stand-in (which runs the hook in a child of its own, as Claude
#: Code does, once per line it reads), and prints one JSON line.
PROBE = r'''
import json, os, subprocess, sys
sys.path.insert(0, sys.argv[1])
import adapters.claude_code as cc
import permission_hook as h

HOOK = """
import sys
sys.path.insert(0, %r)
import permission_hook as h
h.INIT_WAIT_S = 0.3
print(h._init_verdict()[1] or "allow")
""" % sys.argv[1]
CLI = r"""
import os, subprocess, sys
for line in sys.stdin:
    r = subprocess.run([sys.executable, "-B", "-c", sys.argv[1]], capture_output=True, text=True)
    print((r.stdout.strip() or "error " + r.stderr.strip()[-200:]).replace("\n", " "), flush=True)
"""
#: A plain process that starts the CLI with the launch's environment and
#: passes its lines through.
MIDDLE = r"""
import json, os, subprocess, sys
env = dict(os.environ, **json.loads(sys.argv[1]))
p = subprocess.Popen(json.loads(sys.argv[2]), env=env, stdin=sys.stdin, stdout=sys.stdout)
sys.exit(p.wait())
"""

def stat(pid):
    with open(f"/proc/{pid}/stat") as f:
        return int(f.read().rsplit(")", 1)[1].split()[1])

marks = cc.InitMarks()
assert marks.start(), "not served"
token = "ab" * 16
launch = {h.INIT_ENV: token, h.INIT_SOCK_ENV: marks.where}
base = {k: v for k, v in os.environ.items() if k not in launch}
cli_cmd = [sys.executable, "-B", "-c", CLI, HOOK]

def ask(p):
    p.stdin.write("ask\n")
    p.stdin.flush()
    return p.stdout.readline().strip()

out = {"daemon": os.getpid()}
cli = subprocess.Popen(cli_cmd, env={**base, **launch}, stdin=subprocess.PIPE,
                       stdout=subprocess.PIPE, text=True)
out["cli_parent"] = stat(cli.pid)
assert marks.add(token, cli)
out["unmarked"] = ask(cli)
marks.set(token, True)
out["marked"] = ask(cli)
marks.set(token, False)
out["cleared"] = ask(cli)
cli.stdin.close()
cli.wait(10)

# The same launch's token, but the CLI started by another process under
# this one (the daemon is its grandparent): marked, and still not believed.
token2 = "cd" * 16
import types
assert marks.add(token2, types.SimpleNamespace(pid=os.getpid()))   # covers all below
marks.set(token2, True)
mid = subprocess.Popen([sys.executable, "-B", "-c", MIDDLE,
                        json.dumps({h.INIT_ENV: token2, h.INIT_SOCK_ENV: marks.where}),
                        json.dumps(cli_cmd)], env=base, stdin=subprocess.PIPE,
                       stdout=subprocess.PIPE, text=True)
out["grandparent"] = ask(mid)
mid.stdin.close()
mid.wait(10)
marks.close()
print(json.dumps(out), flush=True)
'''


@needs_sandbox
def test_the_init_question_inside_the_benchs_sandbox(fakehome, request):
    """Inside the sandbox: the daemon is a small pid of its own namespace,
    its CLI's parent is the daemon, and the hook is denied before the mark
    (before-init), allowed with it, denied again once it is cleared, and
    never believes a daemon that is not the CLI's parent (init-unasked)."""
    root = Path(tempfile.mkdtemp(prefix="avi-"))     # short: a socket path is < 108 bytes
    request.addfinalizer(lambda: scratch.wipe(root))
    s = scratch.Scratch(root, {})
    s.build()
    probe = s.work / "init-probe.py"
    probe.write_text(PROBE)
    log_path = s.logs / "init-probe.log"
    with open(log_path, "wb") as log:
        p = s.spawn(["/usr/bin/python3", "-B", str(probe), str(ROOT / "daemon")], log)
        p.wait(timeout=60)
    text = log_path.read_text()
    lines = [x for x in text.splitlines() if x.startswith("{")]
    assert lines, text[-2000:]
    got = json.loads(lines[-1])
    assert got["daemon"] < 100, got             # a pid namespace of its own
    assert got["cli_parent"] == got["daemon"], got
    assert (got["unmarked"], got["marked"], got["cleared"]) == \
        ("before-init", "allow", "before-init"), got
    assert got["grandparent"] == "init-unasked", got


if __name__ == "__main__":
    print(MISSING)
