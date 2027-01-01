"""The application agent bench's route, as committed (node BF): the parts that
need no sandbox. They run everywhere the check runs, the bare runner included.

What the three X nodes each had to patch in memory, in a driver outside the
repo, is proved here and in bench/app-agents/test_route_sandbox.py (the check's
"bench sandbox" step, for what needs bubblewrap, the installed venv and its
models), with a FAKE `claude` and no model turn:

- the lock detector's stub says "unlocked" (exit 1), as the daemon reads it;
- the `claude` wrapper files an application agent's processes under its id
  and does not narrow its tools;
- readiness covers an application agent (`app_agents`), not only `crew`;
- an application agent can be put in the specialist's place (run.py
  --app-agent): its settings, one job only, the swap undone after.

HOME inside the sandbox, the folders and masks, approval in the scratch store
and one typed task end to end are in the sandbox file. Every name, path and
project in here is invented.
"""
from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import sys
from pathlib import Path

import pytest

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parent.parent
BENCH = ROOT / "bench/app-agents"
sys.path.insert(0, str(BENCH))

import roles  # noqa: E402
import run  # noqa: E402
import scratch  # noqa: E402
from adapters.claude_code import GUARDED_TOOLS, ClaudeCode  # noqa: E402

WEB = ROOT / "tests/fixtures/app-agents/v1/web-agent"
FP = "0123456789abcdef0123456789abcdef"
_REAL_START = scratch.Scratch.start


@pytest.fixture(autouse=True)
def _the_real_bench_never_runs_here(monkeypatch):
    """A test of run.main that fails to stop where it should would otherwise
    run the real bench: claude-usage, `claude --version`, a build against the
    person's sign-in. These raise instead; a test that needs one sets its own."""
    def never(*_a, **_k):
        raise AssertionError("the real bench ran: a refusal this test expects did not happen")
    for obj, name in ((run, "usage_pct"), (run, "machine"), (scratch, "credentials_source"),
                      (scratch.Scratch, "spawn"), (scratch.Scratch, "start")):
        monkeypatch.setattr(obj, name, never)


# --- 1. the lock detector's stub --------------------------------------------------

def test_the_lock_stub_exits_one_unlocked_and_no_other_stub_changes(tmp_path):
    for name in scratch.STUBS:
        stub = tmp_path / name
        stub.write_text(scratch.stub_script(name, tmp_path / "stubs.log"))
        stub.chmod(0o700)
        code = subprocess.run([str(stub)], capture_output=True).returncode
        assert code == (1 if name == "omarchy-hyprland-session-locked" else 0), name
    assert "omarchy-hyprland-session-locked" in scratch.STUBS


def test_the_daemon_reads_the_built_lock_stub_as_unlocked(tmp_path, monkeypatch):
    """The detector's own reader, on the stub the bench builds: 0 would be a
    locked screen, which stops every turn under way."""
    import wake_listen
    stub = tmp_path / "omarchy-hyprland-session-locked"
    stub.write_text(scratch.stub_script(stub.name, tmp_path / "stubs.log"))
    stub.chmod(0o700)
    monkeypatch.setenv("PATH", f"{tmp_path}:/usr/bin:/bin")
    assert wake_listen.session_locked() is False


# --- 2. the wrapper ---------------------------------------------------------------

def _wrapper(tmp_path):
    real = tmp_path / "real-claude"
    real.write_text("#!/bin/bash\nprintf '%s\\n' \"$@\"\n")
    real.chmod(0o700)
    logs = tmp_path / "logs"
    logs.mkdir()
    w = tmp_path / "claude"
    w.write_text(scratch.wrapper_script(str(real), logs, {"scout": "WebSearch,WebFetch"}))
    w.chmod(0o700)
    return w, logs


def _call(w, hook: str):
    args = ["-p", "--settings", hook, "--mcp-config", "/x.json", "--plugin-dir", "/skill",
            "--tools", "WebFetch,WebSearch", "--model", "sonnet"]
    out = subprocess.run([str(w), *args], capture_output=True, text=True,
                         timeout=30).stdout.splitlines()
    return args, out


@pytest.mark.parametrize("caller", ["main", "person", "visualizer"])
def test_the_wrapper_files_an_application_agent_under_its_id_and_leaves_its_tools(tmp_path, caller):
    """The hook command the daemon really writes for an application agent
    ends `<id> CALLER FINGERPRINT`."""
    w, logs = _wrapper(tmp_path)
    hook = ClaudeCode._hook_settings("file-agent", GUARDED_TOOLS, caller=caller, fingerprint=FP)
    assert f"file-agent {caller} {FP}" in hook
    args, out = _call(w, hook)
    assert out == args                                  # nothing narrowed, nothing dropped
    assert list(logs.glob("file-agent-*.jsonl"))
    assert not list(logs.glob("main-*.jsonl"))


def test_the_wrapper_still_narrows_a_voice_specialist_and_leaves_main_alone(tmp_path):
    w, logs = _wrapper(tmp_path)
    args, out = _call(w, ClaudeCode._hook_settings("scout"))
    assert "--mcp-config" not in out and "--plugin-dir" not in out
    assert out[-2:] == ["--tools", "WebSearch,WebFetch"]
    assert list(logs.glob("scout-*.jsonl"))
    args, out = _call(w, ClaudeCode._hook_settings())
    assert out == args and list(logs.glob("main-*.jsonl"))


def test_asking_which_version_it_is_is_no_agents_process(tmp_path):
    """`agentvoice app list` asks it. Only that, exactly: with anything beside
    it, it is filed like every other."""
    w, logs = _wrapper(tmp_path)

    def says(*args):
        return subprocess.run([str(w), *args], capture_output=True, text=True,
                              timeout=30).stdout.splitlines()
    assert says("--version") == ["--version"] and list(logs.iterdir()) == []
    assert says("--version", "-p") == ["--version", "-p"] and list(logs.glob("main-*.jsonl"))


# --- 3. readiness -----------------------------------------------------------------

@pytest.fixture
def waiting(tmp_path):
    s = scratch.Scratch(tmp_path / "root", {})
    state = s.rundir
    (state / "crew").mkdir(parents=True)
    (state / "crew/calls.sock").write_text("")
    s.proc = subprocess.Popen(["sleep", "60"])
    yield s, state / "state"
    s.proc.kill()
    s.proc.wait()


def test_wait_ready_covers_an_application_agent_in_app_agents(waiting):
    s, state = waiting
    state.write_text(json.dumps({"crew": [{"id": "scout"}], "app_agents": []}))
    s.wait_ready(timeout=2, agents=("scout",))                       # a voice agent: crew
    with pytest.raises(scratch.BenchError):
        s.wait_ready(timeout=1, agents=("web-agent",))               # not published yet
    state.write_text(json.dumps({"crew": [], "app_agents": [{"id": "web-agent", "problem": "x"}]}))
    with pytest.raises(scratch.BenchError):
        s.wait_ready(timeout=1, agents=("web-agent",))               # published with a problem
    state.write_text(json.dumps({"crew": [{"id": "scout"}],
                                 "app_agents": [{"id": "web-agent", "problem": ""}]}))
    s.wait_ready(timeout=2, agents=("web-agent", "scout"))


# --- 6. an application agent in the specialist's place ----------------------------

@pytest.fixture
def app(monkeypatch):
    monkeypatch.setattr(run, "APP", {"job": "web", "id": "web-agent", "label": "Web agent",
                                     "dir": WEB, "entry": {"id": "web-agent", "fingerprint": FP}})


def test_settings_put_the_application_agent_in_the_specialists_place(app, tmp_path):
    spec, _folders, ready = run.settings_for("specialist", "web", tmp_path, "sonnet")
    assert spec["appAgentApprovals"] == [run.APP["entry"]] and spec["crewLinks"] == []
    assert spec["voiceAgents"] == [] and ready == ("web-agent",) and _folders == {}
    for arm in ("handoff", "told"):                       # R1's link, exactly
        hand, _f, ready = run.settings_for(arm, "web", tmp_path, "sonnet")
        assert hand["crewLinks"] == [{"from": "main", "to": "web-agent", "allow": ["ask"],
                                      "askFirst": False}]
        assert ready == ("web-agent",)
    alone, _f, ready = run.settings_for("alone", "web", tmp_path, "sonnet")
    assert "appAgentApprovals" not in alone and ready == ()
    other, _f, _r = run.settings_for("specialist", "files", tmp_path, "sonnet")
    assert other["voiceAgents"][0]["id"] == roles.SPECIALISTS["files"]["id"]


def test_app_agent_needs_one_job_and_a_manifest_folder(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(run, "_main", lambda *a: (_ for _ in ()).throw(
        AssertionError("main went on to the bench")))
    assert run.main(["--app-agent", str(WEB)]) == 2                 # three jobs
    assert run.main(["--jobs", "web", "--app-agent", str(tmp_path / "nope")]) == 2
    err = capsys.readouterr().err
    assert "one job" in err and "not an application agent folder" in err
    assert run.APP is None


def test_main_swaps_the_specialist_and_puts_it_back(tmp_path, monkeypatch):
    seen = []
    monkeypatch.setattr(scratch, "bwrap", lambda: "/usr/bin/bwrap")
    monkeypatch.setattr(run, "machine", lambda: {})

    def prepare(s, job, model):
        run.APP["entry"] = {"id": run.APP["id"], "fingerprint": FP}

    def one(s, arm, job, task, model):
        seen.append((arm, roles.SPECIALISTS[job]["id"], roles.SPECIALISTS[job]["label"],
                     run.settings_for(arm, job, s.root, model)[2], sorted(s.narrow)))
        return {"job": job, "task": task["id"], "kind": "", "arm": arm, "right": True,
                "first_s": 1.0, "done_s": 2.0, "fresh_in": 1, "total": 2, "cost_usd": 0.0,
                "asked": 0, "error": False, "tools": [], "by_agent": {}, "wrote_file": False,
                "side_by": None, "no_microphone": True}
    monkeypatch.setattr(run, "prepare_app_agent", prepare)
    monkeypatch.setattr(run, "run_one", one)
    before = dict(roles.SPECIALISTS)
    out = tmp_path / "out.json"
    code = run.main(["--jobs", "web", "--arms", "specialist,told", "--tasks", "web-01",
                     "--root", str(tmp_path / "root"), "--out", str(out), "--usage-stop", "100",
                     "--app-agent", str(WEB)])
    assert code == 0
    assert [(a, i, l, r) for a, i, l, r, _n in seen] == [
        ("specialist", "web-agent", "Web agent", ("web-agent",)),
        ("told", "web-agent", "Web agent", ("web-agent",))]
    assert all("web-agent" not in n for *_x, n in seen)             # never narrowed
    assert roles.SPECIALISTS == before and run.APP is None
    assert json.loads(out.read_text())["app_agent"]["fingerprint"] == FP


# --- the manifest id is a folder name: B1 ------------------------------------------

def _src(tmp_path, ident, name="x"):
    src = tmp_path / "src"
    src.mkdir(exist_ok=True)
    (src / "manifest.json").write_text(json.dumps({"id": ident, "name": name}))
    return src


@pytest.mark.parametrize("ident", ["/tmp/victim", "../../victim", "a/b", "..", "A-agent", "",
                                   "x" * 49, "-lead", "web agent"])
def test_an_id_that_is_not_a_plain_word_is_refused_before_anything_is_written(tmp_path, ident):
    victim = tmp_path / "victim"
    victim.mkdir()
    (victim / "precious.txt").write_text("keep me")
    with pytest.raises(scratch.BenchError) as e:
        run.read_manifest(_src(tmp_path, ident.replace("/tmp/victim", str(victim))))
    assert "plain id word" in str(e.value) or "id and name" in str(e.value)
    assert (victim / "precious.txt").read_text() == "keep me"


def test_install_refuses_a_link_on_the_way_and_deletes_nothing_through_it(tmp_path):
    victim = tmp_path / "victim" / "web-agent"
    victim.mkdir(parents=True)
    (victim / "precious.txt").write_text("keep me")
    s = scratch.Scratch(tmp_path / "root", {})
    s.root.mkdir()
    (s.config / "agentvoice").mkdir(parents=True)
    (s.config / "agentvoice/app-agents").symlink_to(victim.parent)       # a reused --root
    with pytest.raises(scratch.BenchError):
        run.install_app_agent(s, WEB)
    assert (victim / "precious.txt").read_text() == "keep me"
    (s.config / "agentvoice/app-agents").unlink()
    (s.config / "agentvoice").rmdir()
    (s.config / "agentvoice").symlink_to(victim.parent)                   # a link higher up
    with pytest.raises(scratch.BenchError):
        run.install_app_agent(s, WEB)
    assert [p.name for p in victim.iterdir()] == ["precious.txt"]


# --- links planted in the root: B2 -------------------------------------------------

@pytest.fixture
def built(tmp_path, monkeypatch):
    monkeypatch.setattr(scratch, "check_credentials", lambda *a, **k: None)
    monkeypatch.setattr(scratch, "credentials_source", lambda: tmp_path / "nope")
    s = scratch.Scratch(tmp_path / "root", {"x": 1})
    s.claude_binary = "/bin/true"
    (s.data / "agentvoice/models" / scratch.VOSK).mkdir(parents=True)
    (s.root / scratch.MARKER).touch()
    s.build()
    return s


def test_build_writes_through_no_planted_link(built, tmp_path):
    s = built
    mine = tmp_path / "real-home"
    mine.mkdir()
    shell = mine / "shell.json"
    shell.write_text('{"mine": true}')
    rc = mine / ".bashrc"
    rc.write_text("# mine\n")
    (s.config / "omarchy/shell.json").unlink()
    (s.config / "omarchy/shell.json").symlink_to(shell)
    with pytest.raises(scratch.BenchError):
        s.build()
    (s.config / "omarchy/shell.json").unlink()
    (s.bin / "claude").unlink()
    (s.bin / "claude").symlink_to(rc)
    with pytest.raises(scratch.BenchError):
        s.build()
    assert shell.read_text() == '{"mine": true}' and rc.read_text() == "# mine\n"
    assert rc.stat().st_mode & 0o777 != 0o700


def test_the_per_task_clean_up_deletes_through_no_link(built, tmp_path):
    s = built
    real = tmp_path / "real-home/agentvoice"
    (real / "agents/finder").mkdir(parents=True)
    (real / "agents/finder/role.md").write_text("mine")
    shutil.rmtree(s.data / "agentvoice")
    (s.data / "agentvoice").symlink_to(real)
    with pytest.raises(scratch.BenchError):
        for d in (s.run, s.state, s.data / "agentvoice/agents", s.data / "agentvoice/chats"):
            s.rmtree(d)                                  # run_one's own clean-up loop
    assert (real / "agents/finder/role.md").read_text() == "mine"


def test_the_answers_file_appends_through_no_link(built, tmp_path):
    s = built
    rc = tmp_path / ".profile"
    rc.write_text("# mine\n")
    (s.root / "answers.jsonl").symlink_to(rc)
    with pytest.raises(scratch.BenchError):
        s.append(s.root / "answers.jsonl", "$(touch /tmp/x)\n")
    assert rc.read_text() == "# mine\n"
    (s.root / "answers.jsonl").unlink()
    s.append(s.root / "answers.jsonl", "one\n")
    s.append(s.root / "answers.jsonl", "two\n")
    assert (s.root / "answers.jsonl").read_text() == "one\ntwo\n"


def test_logs_and_tasks_move_through_no_link(built, tmp_path):
    s = built
    real = tmp_path / "real-home/tasks"
    real.mkdir(parents=True)
    (s.logs / "daemon.log").write_text("log")
    (s.root / "tasks").symlink_to(real)                  # the task folder's parent
    with pytest.raises(scratch.BenchError):
        s.rename(s.logs / "daemon.log", s.root / "tasks/t1-alone/daemon.log")
    assert list(real.iterdir()) == [] and (s.logs / "daemon.log").exists()
    (s.root / "tasks").unlink()
    secret = tmp_path / "real-home/token"
    secret.write_text("TOKEN")
    (s.logs / "planted").symlink_to(secret)              # a link in logs: never moved
    with pytest.raises(scratch.BenchError):
        s.rename(s.logs / "planted", s.root / "tasks/t1-alone/planted")
    assert secret.read_text() == "TOKEN" and not (s.root / "tasks/t1-alone/planted").exists()


def test_a_file_mask_takes_its_source_from_outside_the_root(built, tmp_path, monkeypatch):
    """The masks used to bind root/empty, which a link planted there could
    stand in for (bwrap resolves a bind's source on the host)."""
    home = tmp_path / "fakehome"
    (home / "Documents").mkdir(parents=True)
    (home / "Projects/p").mkdir(parents=True)
    (home / "Projects/p/.env").write_text("T=1")
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setattr(scratch, "bwrap", lambda: "/usr/bin/bwrap")
    argv = built.sandbox(0)
    i = argv.index(str(home / "Projects/p/.env"))
    assert argv[i - 2:i + 1] == ["--dev-bind", "/dev/null", str(home / "Projects/p/.env")]
    assert not any(str(built.root / "empty") == a for a in argv)
    # the root is read-only but for the folders the daemon writes
    flat = [(a, argv[j + 2]) for j, a in enumerate(argv) if a in ("--ro-bind", "--bind")]
    assert ("--ro-bind", str(built.root)) in flat
    assert {p for kind, p in flat if kind == "--bind"} == {
        str(built.root / n) for n in scratch.WRITABLE}


def test_confined_refuses_a_link_anywhere_below_the_root_and_a_path_outside(tmp_path):
    root = tmp_path / "root"
    (root / "a/b").mkdir(parents=True)
    (tmp_path / "out").mkdir()
    (root / "a/link").symlink_to(tmp_path / "out")
    assert scratch.confined(root, root / "a/b/new.txt")
    for bad in (root / "a/link", root / "a/link/x", tmp_path / "out", root / ".." / "out"):
        with pytest.raises(scratch.BenchError):
            scratch.confined(root, bad)


# --- S1 to S4, and the smaller ones --------------------------------------------------

def test_a_linked_app_agent_folder_is_refused(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(run, "_main", lambda *a: (_ for _ in ()).throw(
        AssertionError("main went on to the bench with a linked folder")))
    link = tmp_path / "link"
    link.symlink_to(WEB)
    assert run.main(["--jobs", "web", "--app-agent", str(link)]) == 2
    assert "leads through a link" in capsys.readouterr().err


def _fake_prepare(s, job, model):
    run.APP["entry"] = {"id": run.APP["id"], "fingerprint": FP}


def test_a_results_file_is_not_resumed_for_another_specialist(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(scratch, "bwrap", lambda: "/usr/bin/bwrap")
    monkeypatch.setattr(run, "machine", lambda: {})
    out = tmp_path / "out.json"
    out.write_text(json.dumps({"rows": [], "app_agent": {"id": "other-agent"}}))
    args = ["--jobs", "web", "--tasks", "web-01", "--root", str(tmp_path / "root"),
            "--out", str(out), "--usage-stop", "100"]
    assert run.main([*args, "--app-agent", str(WEB)]) == 2
    assert "holds rows for other-agent" in capsys.readouterr().err
    out.write_text(json.dumps({"rows": []}))              # R1's own file, for the hand-made one
    assert run.main([*args, "--app-agent", str(WEB)]) == 2
    out.unlink()
    monkeypatch.setattr(run, "prepare_app_agent", _fake_prepare)
    monkeypatch.setattr(run, "run_one", lambda *a: (_ for _ in ()).throw(KeyboardInterrupt("x")))
    run.main([*args, "--app-agent", str(WEB), "--out", str(tmp_path / "plain.json")])
    assert run.main([*args, "--out", str(tmp_path / "plain.json")]) == 2     # same file, no agent


def test_the_default_results_name_carries_the_agent(tmp_path, monkeypatch):
    monkeypatch.setattr(scratch, "bwrap", lambda: "/usr/bin/bwrap")
    monkeypatch.setattr(run, "machine", lambda: {})
    monkeypatch.setattr(run, "prepare_app_agent", _fake_prepare)
    seen = []
    monkeypatch.setattr(run, "HERE", tmp_path)
    monkeypatch.setattr(run, "run_one", lambda *a: seen.append(1) or (_ for _ in ()).throw(
        KeyboardInterrupt("x")))
    run.main(["--jobs", "web", "--tasks", "web-01", "--root", str(tmp_path / "root"),
              "--usage-stop", "100", "--app-agent", str(WEB)])
    assert [p.name for p in (tmp_path / "results").glob("*.json")][0].endswith("-sonnet-web-agent.json")


def test_rescore_reads_the_application_agent_from_the_results_file(tmp_path, monkeypatch):
    root = tmp_path / "kept"
    folder = root / "tasks/web-01-specialist"
    folder.mkdir(parents=True)
    out = tmp_path / "r.json"
    out.write_text(json.dumps({"rows": [{"job": "web", "task": "web-01", "kind": "", "arm": "specialist",
                                         "done_s": None, "right": False, "sent": 1.0,
                                         "first_s": None, "fresh_in": None, "total": None,
                                         "cost_usd": 0.0, "asked": 0, "error": False, "tools": [],
                                         "by_agent": {}, "wrote_file": False, "side_by": None,
                                         "no_microphone": True}],
                               "app_agent": {"id": "web-agent", "job": "web"}}))
    callers = []
    monkeypatch.setattr(run.measure, "read_logs", lambda f: [])
    monkeypatch.setattr(run.measure, "task_numbers", lambda ev, caller, sent: callers.append(caller)
                        or {"first_s": None, "done_s": None, "answer": "", "error": False,
                            "fresh_in": None, "total": None, "cost_usd": 0.0, "asked": 0,
                            "by_agent": {}, "written": [], "side_by": None, "tools": []})
    before = dict(roles.SPECIALISTS)
    assert run.rescore(root, out) == 0
    assert callers == ["web-agent"] and roles.SPECIALISTS == before


def test_the_sandbox_hides_the_account_home_when_home_is_something_else(built, tmp_path, monkeypatch):
    import pwd
    monkeypatch.setenv("HOME", str(tmp_path / "other"))
    monkeypatch.setattr(scratch, "bwrap", lambda: "/usr/bin/bwrap")
    argv = built.sandbox(0)
    tmpfs = [argv[i + 1] for i, a in enumerate(argv) if a == "--tmpfs"]
    assert str(tmp_path / "other") in tmpfs and pwd.getpwuid(os.getuid()).pw_dir in tmpfs
    assert "pointing at a home folder" not in (BENCH / "scratch.py").read_text()


def test_a_hook_of_no_known_shape_is_said_loudly(tmp_path):
    w, logs = _wrapper(tmp_path)
    hook = '{"hooks": {"command": "/py /d/permission_hook.py claude a b c d e"}}'
    done = subprocess.run([str(w), "--settings", hook], capture_output=True, text=True, timeout=30)
    assert "UNKNOWN HOOK SHAPE" in done.stderr and (logs / "unknown-hook-shape").exists()
    ok = tmp_path / "ok"
    ok.mkdir()
    w2, logs2 = _wrapper(ok)
    done = subprocess.run([str(w2), "--settings", ClaudeCode._hook_settings("scout")],
                          capture_output=True, text=True, timeout=30)
    assert "UNKNOWN" not in done.stderr and not (logs2 / "unknown-hook-shape").exists()


def test_the_approval_entry_is_not_listened_for_and_a_missing_field_is_a_bench_error():
    row = {"id": "a", "fingerprint": FP, "parts": {}, "manifest": {"level": "edits"}, "detected": {}}
    e = run.approval_entry(row, "haiku")
    assert e["listen"] is False and e["level"] == "edits" and e["model"] == "haiku"
    del row["parts"]
    with pytest.raises(scratch.BenchError):
        run.approval_entry(row, "haiku")


def test_more_secret_names_are_masked_and_the_scan_says_what_it_misses(tmp_path, monkeypatch):
    home = tmp_path / "h"
    (home / "Documents").mkdir(parents=True)
    p = home / "Projects/p"
    (p / ".claude").mkdir(parents=True)
    for n in (".envrc", ".mcp.json", "prod.tfvars", "client_secret_123.json", ".claude/settings.local.json"):
        (p / n).write_text("x")
    (p / ".claude/settings.json").write_text("fine")
    (p / "notes.md").write_text("fine")
    monkeypatch.setenv("HOME", str(home))
    found = {str(x.relative_to(p)) for x, _d in scratch.Scratch(tmp_path / "r", {}).secrets()}
    assert found == {".envrc", ".mcp.json", "prod.tfvars", "client_secret_123.json",
                     ".claude/settings.local.json"}
    assert "does not cover" in scratch.Scratch.secrets.__doc__


def test_a_task_is_scored_with_the_real_home_and_no_scratch_home(monkeypatch):
    assert not hasattr(run, "unscratch")
    seen = []
    monkeypatch.setattr(run.tasks, "with_files",
                        lambda job, answer, written, home=None, agent_written=None:
                        seen.append((answer, written, home, agent_written)) or answer)
    monkeypatch.setitem(run.tasks.SCORERS, "web", lambda task, text: True)
    numbers = {"done_s": 1.0, "error": False, "answer": "Saved ~/x.mmd.",
               "written": [{"path": str(Path.home() / "x.mmd"), "content": "c"}]}
    assert run.score("web", {}, numbers, Path("/some/root")) is True
    assert seen == [("Saved ~/x.mmd.", numbers["written"], str(Path.home()), [])]


# --- logs/ and the other folders the daemon writes: B2, round 2 -------------------

@pytest.fixture
def alarm():
    """A test that hangs on a planted FIFO is a failure, not a stuck suite."""
    signal.signal(signal.SIGALRM, lambda *_: (_ for _ in ()).throw(TimeoutError("hung")))
    signal.alarm(15)
    yield
    signal.alarm(0)


def _victim(tmp_path, name=".bashrc"):
    v = tmp_path / "real-home" / name
    v.parent.mkdir(exist_ok=True)
    v.write_text("# mine\n")
    return v


def test_start_and_note_append_to_no_link_left_in_logs(built, tmp_path, monkeypatch):
    s = built
    rc = _victim(tmp_path)
    (s.logs / "daemon.log").symlink_to(rc)
    monkeypatch.setattr(scratch, "VENV_PY", Path("/bin/sh"))
    monkeypatch.setattr(scratch.Scratch, "start", _REAL_START)
    monkeypatch.setattr(s, "spawn", lambda argv, log: subprocess.Popen(["true"]))
    with pytest.raises(scratch.BenchError):
        s.start()
    s._note("a bench note")
    assert rc.read_text() == "# mine\n"


def test_cli_output_is_written_through_no_link(built, tmp_path, monkeypatch):
    s = built
    rc = _victim(tmp_path, ".zshrc")
    (s.logs / "app-check.out").symlink_to(rc)
    monkeypatch.setattr(s, "spawn", lambda argv, log: subprocess.Popen(["true"]))
    with pytest.raises(scratch.BenchError):
        s.cli(["app", "check", "x"], "app-check")
    assert rc.read_text() == "# mine\n"


def test_a_fifo_or_a_link_to_a_device_is_refused_and_never_blocks_or_floods(built, tmp_path, alarm):
    s = built
    os.mkfifo(s.logs / "web-agent-1.jsonl")
    with pytest.raises(scratch.BenchError):
        s.read_logs()
    (s.logs / "web-agent-1.jsonl").unlink()
    os.mkfifo(s.logs / "daemon.log")
    assert s.daemon_log() == ""                       # refused, not hung
    (s.logs / "daemon.log").unlink()
    (s.logs / "daemon.log").symlink_to("/dev/zero")
    assert s.daemon_log() == ""                       # refused, not read forever
    (s.logs / "stubs.log").symlink_to("/dev/zero")
    assert s.proof()["stubs_called"] == []
    (s.logs / "x-1.jsonl").symlink_to("/dev/zero")
    with pytest.raises(scratch.BenchError):
        s.read_logs()
    with pytest.raises(scratch.BenchError):
        s.read(s.logs / "x-1.jsonl")


def test_note_writes_no_link(built, tmp_path):
    rc = _victim(tmp_path)
    (built.logs / "daemon.log").symlink_to(rc)
    built._note("a bench note")
    assert rc.read_text() == "# mine\n"


def test_type_writes_through_no_link(built, tmp_path):
    s = built
    real = tmp_path / "real-home" / "typed"
    real.mkdir(parents=True)
    s.rundir.mkdir(parents=True, exist_ok=True)
    (s.rundir / "typed").symlink_to(real)
    with pytest.raises(scratch.BenchError):
        s.type("main", "hello")
    assert list(real.iterdir()) == []


def test_the_between_task_sweep_removes_links_fifos_and_devices_and_keeps_files(built, tmp_path):
    s = built
    rc = _victim(tmp_path)
    (s.rundir / "typed").mkdir(parents=True)
    for folder in (s.logs, s.work, s.data / "agentvoice", s.rundir / "typed"):
        (folder / "link").symlink_to(rc)
        (folder / "dirlink").symlink_to(tmp_path)
        os.mkfifo(folder / "fifo")
        (folder / "device").symlink_to("/dev/zero")
        (folder / "plain.txt").write_text("keep")
    (s.work / "sub").mkdir()
    (s.work / "sub/inner-link").symlink_to(rc)
    s.sweep()
    for folder in (s.logs, s.work, s.data / "agentvoice", s.rundir / "typed"):
        # `confirmed` and the audit log: what start() confirmed (bench confirmed.py).
        own = ("sub", "confirmed", "audit.log", ".audit.lock")
        assert sorted(p.name for p in folder.iterdir() if p.name not in own) in (
            ["plain.txt"], ["models", "plain.txt"]), folder
    assert list((s.work / "sub").iterdir()) == []
    assert rc.read_text() == "# mine\n" and tmp_path.is_dir()


TASK = {"id": "web-01", "prompt": "p", "expect": "x"}


def _numbers():
    return {"first_s": 1.0, "done_s": 2.0, "answer": "x", "error": False, "fresh_in": 1, "total": 2,
            "cost_usd": 0.0, "asked": 0, "tools": [], "written": [], "side_by": None,
            "by_agent": {}}


@pytest.fixture
def driven(built, monkeypatch):
    s = built
    for name in ("start", "wait_ready"):
        monkeypatch.setattr(s, name, lambda *a, **k: None)
    monkeypatch.setattr(s, "type", lambda *a: 1.0)
    monkeypatch.setattr(s, "read_logs", lambda: [])
    monkeypatch.setattr(s, "exited", lambda: True)
    monkeypatch.setattr(run.measure, "task_numbers", lambda *a: _numbers())
    monkeypatch.setattr(run.time, "sleep", lambda *_: None)
    return s


def test_run_one_stops_the_run_when_stop_does_not_confirm_the_daemon_gone(driven, tmp_path, monkeypatch):
    s = driven
    rc = _victim(tmp_path)

    def stop(*a, **k):                           # planted while it ran, and not confirmed gone
        (s.logs / "planted").symlink_to(rc)
        (s.logs / "kept.log").write_text("x")
        return False
    monkeypatch.setattr(s, "stop", stop)
    with pytest.raises(scratch.BenchError) as e:
        run.run_one(s, "alone", "web", TASK, "sonnet")
    assert "not confirmed gone" in str(e.value)
    # nothing was moved, swept or deleted under the root afterwards
    assert (s.logs / "planted").is_symlink() and (s.logs / "kept.log").exists()
    assert not (s.root / "tasks").exists()


def test_run_one_sweeps_between_tasks_and_flags_an_unknown_hook_shape(driven, tmp_path, monkeypatch):
    s = driven
    rc = _victim(tmp_path)

    def stop(*a, **k):
        (s.logs / "planted").symlink_to(rc)
        (s.logs / "unknown-hook-shape").write_text("")
        return True
    monkeypatch.setattr(s, "stop", stop)
    row = run.run_one(s, "alone", "web", TASK, "sonnet")
    assert row["error"] is True and "no known shape" in row["bench_error"] and row["right"] is False
    assert not (s.logs / "planted").exists() and not (s.logs / "planted").is_symlink()
    assert rc.read_text() == "# mine\n"
    monkeypatch.setattr(s, "stop", lambda *a, **k: True)
    clean = run.run_one(s, "alone", "web", {**TASK, "id": "web-02"}, "sonnet")
    assert clean["error"] is False


# --- the application agent's own file, behind main (the person, 2026-12-21) -------------

DIA = {"id": "dia-05", "prompt": "p", "max_nodes": 6, "edges": [("boil water", "add tea", True)]}
CHART = "flowchart TD\n A[Boil Water] --> B[Add Tea]\n"
SAVED = "/elsewhere/agent-visuals/tea.mmd"


def _relayed(by="visualizer"):
    return {**_numbers(), "answer": f"The Visualizer saved it at {SAVED}.",
            "agent_written": [{"by": by, "path": SAVED, "content": CHART}]}


def test_run_one_scores_the_application_agents_relayed_file(driven, monkeypatch):
    s = driven
    monkeypatch.setattr(s, "stop", lambda *a, **k: True)
    monkeypatch.setattr(run.measure, "task_numbers", lambda *a: _relayed())
    assert run.run_one(s, "handoff", "diagrams", DIA, "sonnet")["right"] is False   # R1's sketch
    monkeypatch.setattr(run, "APP", {"job": "diagrams", "id": "visualizer", "label": "Visualizer",
                                     "dir": WEB, "entry": {"id": "visualizer", "fingerprint": FP}})
    row = run.run_one(s, "handoff", "diagrams", {**DIA, "id": "dia-06"}, "sonnet")
    assert row["right"] is True
    # Another agent's file at that path is not the application agent's.
    monkeypatch.setattr(run.measure, "task_numbers", lambda *a: _relayed("sketch"))
    assert run.run_one(s, "handoff", "diagrams", {**DIA, "id": "dia-07"}, "sonnet")["right"] is False


def test_rescore_scores_the_relayed_file_of_the_agent_the_results_name(tmp_path, monkeypatch):
    root = tmp_path / "kept"
    (root / "tasks/dia-05-handoff").mkdir(parents=True)
    row = {"job": "diagrams", "task": "dia-05", "kind": "", "arm": "handoff", "done_s": 2.0,
           "right": False, "sent": 1.0, "first_s": 1.0, "fresh_in": 1, "total": 2, "cost_usd": 0.0,
           "asked": 0, "error": False, "tools": [], "by_agent": {}, "wrote_file": False,
           "side_by": None, "no_microphone": True}
    monkeypatch.setattr(run.tasks, "jobs", lambda: {"files": [], "web": [], "diagrams": [DIA]})
    monkeypatch.setattr(run.measure, "read_logs", lambda f: [])
    monkeypatch.setattr(run.measure, "task_numbers", lambda ev, caller, sent: _relayed())
    monkeypatch.setattr(run, "report", lambda r: "")
    out = tmp_path / "r.json"
    for label, right in (({"id": "visualizer", "job": "diagrams"}, True), (None, False),
                         ({"id": "web-agent", "job": "web"}, False)):
        result = {"rows": [dict(row)]}
        if label:
            result["app_agent"] = label
        out.write_text(json.dumps(result))
        assert run.rescore(root, out) == 0
        assert json.loads(out.read_text())["rows"][0]["right"] is right, label


# --- the smaller ones, round 2 --------------------------------------------------------

def test_a_failed_prepare_keeps_the_label_in_the_results_file(tmp_path, monkeypatch):
    monkeypatch.setattr(scratch, "bwrap", lambda: "/usr/bin/bwrap")
    monkeypatch.setattr(run, "machine", lambda: {})
    out = tmp_path / "out.json"
    row = {"job": "web", "task": "web-01", "arm": "specialist", "right": True, "first_s": 1.0,
           "done_s": 1.0, "fresh_in": 1, "total": 1, "cost_usd": 0.0, "asked": 0, "kind": "",
           "error": False, "tools": [], "by_agent": {}, "wrote_file": False, "side_by": None,
           "no_microphone": True}
    out.write_text(json.dumps({"rows": [row], "app_agent": {"id": "web-agent", "job": "web"}}))

    def failing(*a):
        raise scratch.BenchError("the sign-in expires within 3 hours")
    monkeypatch.setattr(run, "prepare_app_agent", failing)
    args = ["--jobs", "web", "--tasks", "web-01", "--root", str(tmp_path / "root"),
            "--out", str(out), "--usage-stop", "100"]
    run.main([*args, "--app-agent", str(WEB)])
    after = json.loads(out.read_text())
    assert after["rows"] == [row] and after["app_agent"]["id"] == "web-agent"
    assert run.main(args) == 2                         # not resumed as the hand-made specialist's


def test_install_app_agent_refuses_a_linked_folder_on_its_own(tmp_path):
    link = tmp_path / "link"
    link.symlink_to(WEB)
    s = scratch.Scratch(tmp_path / "root", {})
    s.root.mkdir()
    with pytest.raises(scratch.BenchError):
        run.install_app_agent(s, link)
    assert not (s.config / "agentvoice").exists()
    deep = tmp_path / "deep"
    deep.mkdir()
    (deep / "web-agent").symlink_to(WEB)
    with pytest.raises(scratch.BenchError):
        run.install_app_agent(s, deep / "web-agent")


def test_an_old_results_file_without_the_job_is_not_rescored_by_guessing(tmp_path, monkeypatch, capsys):
    out = tmp_path / "old.json"
    out.write_text(json.dumps({"rows": [], "app_agent": {"id": "web-agent"}}))
    assert run.rescore(tmp_path, out) == 2
    assert "without the job" in capsys.readouterr().err
    monkeypatch.setattr(run, "APP", {"job": "web", "id": "other-agent", "label": "x", "dir": WEB,
                                     "entry": None})
    assert run.rescore(tmp_path, out) == 2
    monkeypatch.setattr(run, "APP", {"job": "web", "id": "web-agent", "label": "x", "dir": WEB,
                                     "entry": None})
    monkeypatch.setattr(run, "report", lambda r: "")
    assert run.rescore(tmp_path, out) == 0
