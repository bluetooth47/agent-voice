"""The bench's sandboxed route, run for real (node BF): HOME, the folders and
masks, `app check` and approval inside the sandbox, and one typed task through
the sandboxed daemon with a FAKE `claude`. No model turn.

Not under tests/: `pytest tests` is also run on machines with no bubblewrap
user namespaces, no installed Agent Voice venv, no Vosk model and no Whisper
cache, where these cannot run and a skip would fail the `full` CI job. The
check runs this file as its own step, "bench sandbox", when the sandbox is
there (`python test_route_sandbox.py` prints why not, or nothing), and
otherwise says it did not:

    ~/.local/share/agentvoice/venv/bin/python -m pytest -p no:cacheprovider -q \
        bench/app-agents/test_route_sandbox.py

The tests that need no sandbox are tests/test_app_bench_route.py. Every name,
path and project in here is invented.
"""
from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import pytest

sys.dont_write_bytecode = True
BENCH = Path(__file__).resolve().parent
ROOT = BENCH.parent.parent
sys.path.insert(0, str(BENCH))
sys.path.insert(0, str(ROOT / "daemon"))

import measure  # noqa: E402
import run  # noqa: E402
import scratch  # noqa: E402
from adapters.claude_code import ClaudeCode  # noqa: E402

WEB = ROOT / "tests/fixtures/app-agents/v1/web-agent"
FILES = ROOT / "tests/fixtures/app-agents/v1/file-agent"
FP = "0123456789abcdef0123456789abcdef"


def _sandbox_missing() -> str:
    """Why the sandbox tests cannot run here, or ""."""
    if not shutil.which("bwrap"):
        return "bubblewrap is not installed"
    try:
        ok = subprocess.run(["bwrap", "--ro-bind", "/", "/", "true"], capture_output=True,
                            timeout=20).returncode == 0
    except (OSError, subprocess.SubprocessError):
        ok = False
    if not ok:
        return "bubblewrap cannot make a sandbox here (no user namespaces?)"
    for what, path in (("the Agent Voice venv", scratch.VENV_PY),
                       ("the Vosk model", scratch.REAL_MODELS / scratch.VOSK),
                       ("the Whisper cache", scratch.HF_HUB)):
        if not Path(path).exists():
            return f"{what} is not installed ({path})"
    return ""


MISSING = _sandbox_missing()
needs_sandbox = pytest.mark.skipif(bool(MISSING), reason=MISSING or "sandbox available")


@pytest.fixture
def fakehome(tmp_path, monkeypatch):
    """A home folder of its own with Documents and Projects (and a secret and
    a file of its own at the top), a fake sign-in with a long life, and the
    runtime folder where the real one is, as the bench's own tests do."""
    home = tmp_path / "home"
    (home / "Documents").mkdir(parents=True)
    (home / "Documents/INDEX.md").write_text("# index\n")
    (home / "Projects/p").mkdir(parents=True)
    (home / "Projects/p/notes.md").write_text("plain")
    (home / "Projects/p/.env").write_text("TOKEN=1")
    (home / "Projects/p/.ssh").mkdir()
    (home / "Projects/p/.ssh/id_ed25519").write_text("KEY")
    (home / "keep.txt").write_text("mine")
    cred = tmp_path / "cred.json"
    cred.write_text(json.dumps({"claudeAiOauth": {"expiresAt": (time.time() + 10 * 3600) * 1000}}))
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")
    monkeypatch.setattr(scratch, "credentials_source", lambda: cred)
    return home


def _tree(path: Path) -> dict:
    return {str(p.relative_to(path)): (p.read_bytes() if p.is_file() and not p.is_symlink() else None)
            for p in sorted(path.rglob("*"))}


def _inside(s, script: str, tmp_path: Path, name: str = "probe.log") -> list[str]:
    with open(tmp_path / name, "wb") as log:
        s.spawn(["/bin/bash", "-c", script], log).wait(timeout=60)
    return (tmp_path / name).read_text().split()


# --- 4 and 5. HOME, the folders, the masks ----------------------------------------

@needs_sandbox
def test_home_inside_is_the_real_path_and_the_real_disk_is_not_written(fakehome, tmp_path):
    s = scratch.Scratch(tmp_path / "root", {})
    s.build()
    before = _tree(fakehome)
    out = _inside(s, """
echo "$HOME"
cd ~ && pwd
test -d ~/Documents && ! test -L ~/Documents && echo documents-folder
test -d ~/Projects && ! test -L ~/Projects && echo projects-folder
mountpoint -q ~/Documents && echo documents-mounted
touch ~/Documents/x 2>/dev/null && echo DOCUMENTS-WRITTEN
touch ~/Projects/p/x 2>/dev/null && echo PROJECTS-WRITTEN
( echo changed > ~/Documents/INDEX.md ) 2>/dev/null && echo INDEX-WRITTEN
test -e ~/keep.txt && echo OWN-FILE-VISIBLE
touch ~/probe && echo probe-in-memory
test -e ~/probe && echo probe-there
""", tmp_path)
    assert out == [str(fakehome), str(fakehome), "documents-folder", "projects-folder",
                   "documents-mounted", "probe-in-memory", "probe-there"], out
    assert _tree(fakehome) == before                      # nothing landed on the disk
    assert not (fakehome / "probe").exists() and (fakehome / "keep.txt").read_text() == "mine"
    env = s.env()                                         # and the rest stays in the scratch
    assert env["HOME"] == str(fakehome)
    assert all(v.startswith(str(tmp_path / "root")) for k, v in env.items()
               if k.startswith("XDG_") or k in ("CLAUDE_CONFIG_DIR", "TMPDIR"))


@needs_sandbox
def test_nothing_inside_can_plant_a_link_where_the_bench_writes_or_a_mask_reads(fakehome, tmp_path):
    """The root is read-only in the sandbox but for the folders the daemon
    writes; a link at its top, in bin/ or in config/ (where the bench writes
    shell.json and the wrapper, and where a mask's source used to be) cannot
    be made. In the writable folders it can, which the bench's own helpers
    (confined) refuse to write through."""
    s = scratch.Scratch(tmp_path / "root", {})
    s.build()
    out = _inside(s, f"""
ln -s ~/keep.txt {s.root}/empty 2>/dev/null && echo TOP-LINK
ln -s ~/keep.txt {s.root}/answers.jsonl 2>/dev/null && echo ANSWERS-LINK
ln -s ~/keep.txt {s.bin}/claude2 2>/dev/null && echo BIN-LINK
ln -sfn ~/keep.txt {s.config}/omarchy/shell.json 2>/dev/null && echo SHELL-LINK
mv {s.config}/omarchy {s.config}/omarchy2 2>/dev/null && echo CONFIG-MOVED
rm -rf {s.logs} 2>/dev/null; test -d {s.logs} && echo logs-still-there
mv {s.data} {s.root}/data2 2>/dev/null && echo DATA-MOVED
ln -s ~/keep.txt {s.data}/agentvoice/agents 2>/dev/null && echo data-link-allowed
""", tmp_path)
    assert out == ["logs-still-there", "data-link-allowed"], out
    with pytest.raises(scratch.BenchError):
        scratch.confined(s.root, s.data / "agentvoice/agents")


@needs_sandbox
def test_the_secret_masks_hold_at_the_paths_the_model_uses(fakehome, tmp_path):
    s = scratch.Scratch(tmp_path / "root", {})
    s.build()
    out = _inside(s, """
wc -c < ~/Projects/p/.env
wc -c < ~/Projects/p/notes.md
ls -A ~/Projects/p/.ssh | wc -l
""", tmp_path)
    assert out == ["0", "5", "0"], out
    assert (fakehome / "Projects/p/.env").read_text() == "TOKEN=1"
    # a mask is a mount on the very path that was bound: none sits on a path
    # outside the real folders, and every secret has one
    argv = s.sandbox(0)
    masked = {argv[i + 2] for i, a in enumerate(argv) if a == "--dev-bind"
              and argv[i + 1] == "/dev/null"}
    masked |= {argv[i + 1] for i, a in enumerate(argv) if a == "--tmpfs"
               and argv[i + 1].startswith(str(fakehome / "Projects"))}
    assert masked == {str(fakehome / "Projects/p/.env"), str(fakehome / "Projects/p/.ssh")}
    binds = {argv[i + 2] for i, a in enumerate(argv) if a == "--ro-bind"}
    assert {str(fakehome / "Documents"), str(fakehome / "Projects")} <= binds
    first_mask = min(i for i, a in enumerate(argv) if argv[i:i + 2] in (
        ["--dev-bind", "/dev/null"], ["--tmpfs", str(fakehome / "Projects/p/.ssh")]))
    assert all(i < first_mask for i, a in enumerate(argv)
               if a == "--ro-bind" and argv[i + 2] in (str(fakehome / "Documents"),
                                                       str(fakehome / "Projects")))


@needs_sandbox
def test_an_edit_path_under_documents_passes_app_check_inside(fakehome, tmp_path):
    """`~/Documents/INDEX.md` in a manifest was refused as "leads outside
    your home folder" when ~/Documents was a link."""
    s = scratch.Scratch(tmp_path / "root", {})
    s.build()
    code, text = s.cli(["app", "check", str(FILES)], "check-files")
    assert code == 0 and "leads outside" not in text, text


@needs_sandbox
def test_prepare_approves_the_manifest_in_the_scratch_store_only(fakehome, tmp_path, monkeypatch):
    real_settings = fakehome / ".config/omarchy/shell.json"
    s = scratch.Scratch(tmp_path / "root", {})
    monkeypatch.setattr(run, "APP", {"job": "web", "id": "web-agent", "label": "Web agent",
                                     "dir": WEB, "entry": None})
    entry = run.prepare_app_agent(s, "web", "haiku")
    listing = json.loads((s.logs / "app-list-after.out").read_text())["agents"]
    row = next(a for a in listing if a["id"] == "web-agent")
    assert row["state"] == "approved" and row["backend"]["ok"]
    assert entry["fingerprint"] == row["fingerprint"] and len(entry["fingerprint"]) == 32
    assert entry["model"] == "haiku" and entry["listen"] is False
    assert entry["approved"] == row["manifest"] and entry["parts"] == row["parts"]
    assert entry["detected"] == row["detected"] and entry["level"] == row["manifest"]["level"]
    also = row.get("alsoLoads") or {}
    assert entry["alsoLoads"] == also.get("digest", "") and also.get("accepted") is True
    assert entry["alsoLoads"], "web-agent runs on Claude Code: its card sentence is accepted"
    shell = json.loads((s.config / "omarchy/shell.json").read_text())
    assert shell["bar"]["layout"]["right"][0]["appAgentApprovals"] == [entry]
    assert (s.config / "agentvoice/app-agents/web-agent/manifest.json").is_file()
    assert not real_settings.exists()                 # no real settings, no real approval


@needs_sandbox
def test_prepare_refuses_a_manifest_that_app_check_refuses(fakehome, tmp_path, monkeypatch):
    bad = tmp_path / "bad"
    bad.mkdir()
    (bad / "manifest.json").write_text(json.dumps({"manifest": 1, "id": "bad-agent"}))
    monkeypatch.setattr(run, "APP", {"job": "web", "id": "bad-agent", "label": "x", "dir": bad,
                                     "entry": None})
    with pytest.raises(scratch.BenchError) as e:
        run.prepare_app_agent(scratch.Scratch(tmp_path / "root", {}), "web", "sonnet")
    assert "refused" in str(e.value)


# --- 7. one typed task, end to end, with a fake claude ----------------------------

#: A `claude` that speaks stream-json: an init that lists what it was given
#: (`--tools`) and the version the daemon's guard was recorded on (as `--version` says too), then one
#: answer per turn after a pause long enough for a lock poll to land in it.
FAKE_CLAUDE = r'''#!/usr/bin/python3
import json, os, sys, time
args = sys.argv[1:]
if args == ["--version"]:                   # `agentvoice app list` asks; no launch
    print(os.environ["FAKE_CLAUDE_VERSION"] + " (Claude Code)")
    sys.exit()
with open(os.environ["FAKE_CLAUDE_LOG"], "a") as f:
    f.write(json.dumps(args) + "\n")
tools = []
for i, a in enumerate(args):
    if a == "--tools" and i + 1 < len(args):
        tools = [x for x in args[i + 1].split(",") if x]
sid = "fake-session"
def out(o):
    sys.stdout.write(json.dumps(o) + "\n")
    sys.stdout.flush()
for line in sys.stdin:
    try:
        text = json.loads(line).get("message", {}).get("content", "")
    except ValueError:
        continue
    out({"type": "system", "subtype": "init", "session_id": sid,
         "claude_code_version": os.environ["FAKE_CLAUDE_VERSION"], "tools": tools,
         "mcp_servers": [], "plugins": [], "agents": [], "skills": [], "slash_commands": [],
         "additional_directories": [], "output_style": "default"})
    out({"type": "user", "isReplay": True, "session_id": sid,
         "message": {"role": "user", "content": text}})
    out({"type": "stream_event", "event": {"type": "message_start"}, "ttft_ms": 5})
    time.sleep(float(os.environ["FAKE_CLAUDE_PAUSE"]))
    out({"type": "stream_event", "event": {"type": "content_block_delta",
                                           "delta": {"type": "text_delta", "text": "Fake answer."}}})
    out({"type": "assistant", "message": {"role": "assistant",
                                          "content": [{"type": "text", "text": "Fake answer."}]}})
    out({"type": "result", "subtype": "success", "is_error": False, "result": "Fake answer.",
         "session_id": sid, "total_cost_usd": 0.0, "duration_ms": 10, "num_turns": 1,
         "usage": {"input_tokens": 1, "output_tokens": 1, "cache_read_input_tokens": 0,
                   "cache_creation_input_tokens": 0}})
'''


@needs_sandbox
def test_a_typed_task_finishes_in_the_sandboxed_daemon_with_a_fake_claude(fakehome, request,
                                                                           monkeypatch):
    """The test that would have caught the lock stub: every turn was stopped
    as "screen locked" until the stub said unlocked. Also: the application
    agent's processes carry its id, and readiness waited on `app_agents`."""
    # A short path: the crew socket lives under the scratch folder, and a Unix
    # socket's path may not pass about 100 characters (pytest's own folders,
    # under xdist, are longer than that).
    root = Path(tempfile.mkdtemp(prefix="avb-"))
    request.addfinalizer(lambda: scratch.wipe(root))
    s = scratch.Scratch(root, {})
    s.build()
    fake = root / "fake-claude"                  # inside the scratch: /tmp is empty in there
    fake.write_text(FAKE_CLAUDE)
    fake.chmod(0o700)
    s.claude_binary = str(fake)
    argv_log = s.logs / "fake-argv.log"          # the root is read-only in there
    monkeypatch.setenv("FAKE_CLAUDE_LOG", str(argv_log))
    monkeypatch.setenv("FAKE_CLAUDE_VERSION", ClaudeCode.APP_RECORDED_CLI)
    monkeypatch.setenv("FAKE_CLAUDE_PAUSE", "3")           # a poll of the lock lands in the turn
    monkeypatch.setattr(run, "APP", {"job": "web", "id": "web-agent", "label": "Web agent",
                                     "dir": WEB, "entry": None})
    entry = run.prepare_app_agent(s, "web", "sonnet")
    s.settings, s.folders, ready = run.settings_for("handoff", "web", root, "sonnet")
    s.build()
    assert ready == ("web-agent",)
    s.start()
    try:
        s.wait_ready(timeout=30, agents=ready)             # an application agent: app_agents
        state = json.loads((s.rundir / "state").read_text())
        assert [a["id"] for a in state["app_agents"]] == ["web-agent"]
        assert "web-agent" not in [c.get("id") for c in state.get("crew") or []]
        time.sleep(1.0)
        sent = s.type("web-agent", "say something")
        numbers = None
        end = time.monotonic() + 40
        while time.monotonic() < end:
            numbers = measure.task_numbers(measure.read_logs(s.logs), "web-agent", sent)
            if numbers["done_s"] is not None or s.exited():
                break
            time.sleep(0.3)
    finally:
        s.stop()
    daemon = s.daemon_log()
    assert numbers and numbers["done_s"] is not None, daemon[-2500:]
    assert numbers["answer"] == "Fake answer." and not numbers["error"]
    assert "locked" not in daemon.lower().replace("unlocked", ""), daemon[-2500:]
    stubs = (s.logs / "stubs.log").read_text()
    assert "omarchy-hyprland-session-locked" in stubs     # it was asked, and said unlocked
    # The application agent's process is filed under its id, not as main.
    assert list(s.logs.glob("web-agent-*.jsonl")) and not list(s.logs.glob("main-*.jsonl"))
    # Its launch is the daemon's own: the hook ends `<id> CALLER FINGERPRINT`, its tools are
    # the manifest's, and the wrapper added no `--tools ""` of its own at the end.
    launches = [json.loads(ln) for ln in argv_log.read_text().splitlines()]
    assert launches
    launch = launches[0]
    hook = json.loads(launch[launch.index("--settings") + 1])["hooks"]["PreToolUse"][0]["hooks"][0]
    words = shlex.split(hook["command"])
    assert words[-3] == "web-agent" and words[-1] == entry["fingerprint"]
    tools = launch[launch.index("--tools") + 1].split(",")
    assert tools and "" not in tools and launch[-2:] != ["--tools", ""]


if __name__ == "__main__":
    # What the check asks: why these cannot run here, or nothing.
    print(MISSING)
