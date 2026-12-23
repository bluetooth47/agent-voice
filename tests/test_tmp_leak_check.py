"""The suite's own leak check (tests/conftest.py, G3 round 1).

Each test runs an inner pytest over a tiny test folder whose conftest loads
this suite's conftest, as the suite does, and reads its verdict:

- a run that leaves nothing passes, even while another program of the
  account makes entries directly in /tmp (a Rust tool's `.tmpXXXXXX`, a
  shell's `tmp.XXXXXXXXXX`): the listing cannot tell whose they are;
- anything left in the run's private temp folder (TMPDIR, which every
  bare tempfile or mktemp of a test lands in) fails it;
- a name this project makes, left directly in /tmp, fails it;
- a run that failed already keeps its own exit status;
- a short folder for Unix sockets stays short whatever TMPDIR is.

Each inner run gets a temp folder and a short root of its own (TMPDIR,
AGENTVOICE_TEST_SHORT_ROOT): /tmp is shared with every other test of the
outer run, whose short folders come and go while it runs, so the inner
run's "/tmp" is a folder made for it (`root` below) and watched by exactly
the code that watches /tmp. What a test here makes is removed here.
"""
from __future__ import annotations

import os
import shutil
import socket
import subprocess
import sys
import textwrap
import time
import uuid
from pathlib import Path

import pytest

import conftest

TESTS = Path(__file__).resolve().parent
CONF = textwrap.dedent(f"""
    import importlib.util, sys
    sys.path.insert(0, {str(TESTS)!r})
    _s = importlib.util.spec_from_file_location("suite_conftest", {str(TESTS / "conftest.py")!r})
    _m = importlib.util.module_from_spec(_s)
    sys.modules["suite_conftest"] = _m
    _s.loader.exec_module(_m)
    globals().update({{k: v for k, v in vars(_m).items() if not k.startswith("__")}})
""")


@pytest.fixture
def root(short_tmp):
    """The inner runs' /tmp: a short folder of this test's own."""
    return short_tmp


def inner(tmp_path, root, body, *args, background=False, env=None):
    """An inner pytest over `body`, with this suite's conftest, its temp
    folder and short root its own; its tmp_path root is given (--basetemp),
    as the check's is kept apart."""
    d = tmp_path / f"inner-{uuid.uuid4().hex[:6]}"
    d.mkdir()
    (d / "td").mkdir()
    (d / "conftest.py").write_text(CONF)
    (d / "test_inner.py").write_text(textwrap.dedent(body))
    e = {k: v for k, v in os.environ.items() if not k.startswith("PYTEST_")}
    e.update(PYTHONDONTWRITEBYTECODE="1", TMPDIR=str(d / "td"),
             AGENTVOICE_TEST_SHORT_ROOT=str(root), **(env or {}))
    cmd = [sys.executable, "-m", "pytest", "-p", "no:cacheprovider", "-p", "no:xdist", "-q",
           "-c", "/dev/null", "--rootdir", str(d), "--confcutdir", str(d),
           "--basetemp", str(d / "bt"), str(d), *args]
    p = subprocess.Popen(cmd, cwd=str(d), env=e, stdout=subprocess.PIPE,
                         stderr=subprocess.STDOUT, text=True)
    if background:
        return p
    out, _ = p.communicate(timeout=120)
    return p.returncode, out


def test_a_clean_run_passes_while_another_program_makes_entries_in_tmp(tmp_path, root):
    """Another program of the account makes entries directly in the watched
    folder while a clean run goes on (a Rust tool's `.tmpXXXXXX`, mktemp's
    `tmp.XXXXXXXXXX`): the run passes. Mutation: flag every new entry
    (drop `name.startswith(_OURS)` from _what_was_left) and this fails."""
    tag = uuid.uuid4().hex[:8]
    started, go = tmp_path / "started", tmp_path / "go"
    p = inner(tmp_path, root, f"""
        import os, time
        def test_waits(tmp_path):
            open({str(started)!r}, "w").close()
            end = time.monotonic() + 60
            while not os.path.exists({str(go)!r}) and time.monotonic() < end:
                time.sleep(0.05)
            (tmp_path / "x").write_text("x")
    """, background=True)
    try:
        end = time.monotonic() + 60
        while not started.exists() and p.poll() is None and time.monotonic() < end:
            time.sleep(0.05)
        os.mkdir(root / f".tmp{tag}")
        (root / f"tmp.{tag}").write_text("")
    finally:
        go.touch()
        out, _ = p.communicate(timeout=120)
    assert started.exists(), out
    assert p.returncode == 0, out
    assert "left" not in out


def test_a_leak_into_the_runs_own_temp_folder_fails_it(tmp_path, root):
    """A bare tempfile.mkdtemp() (no folder named) lands in the run's
    private folder, which must be empty at the end; it is removed either
    way. Mutation: skip the private folder's listing and this passes."""
    code, out = inner(tmp_path, root, """
        import os, tempfile
        def test_leaks():
            d = tempfile.mkdtemp(prefix="g3leak-")
            assert os.path.dirname(d) == os.environ["AGENTVOICE_TEST_TMPDIR"]
            assert os.environ["TMPDIR"] == os.environ["AGENTVOICE_TEST_TMPDIR"]
    """)
    assert code == 1, out
    assert "FAILED: this test run left 1 thing behind" in out and "/g3leak-" in out
    private = next(l.split()[0] for l in out.splitlines() if "/g3leak-" in l)
    assert not os.path.exists(os.path.dirname(private)), "the private folder is removed"


def test_a_child_process_leak_into_the_runs_temp_folder_fails_it(tmp_path, root):
    """mktemp in a script the test runs inherits TMPDIR (the spin test's
    leak, G3)."""
    code, out = inner(tmp_path, root, """
        import subprocess
        def test_leaks():
            subprocess.run(["mktemp"], check=True, capture_output=True)
    """)
    assert code == 1 and "/tmp." in out, out


def test_a_project_named_leak_directly_in_tmp_fails_the_run(tmp_path, root):
    """A name this project makes (here a short_tmp-style `av-` folder),
    left directly in the watched folder (/tmp, here the inner run's own).
    Mutation: drop the watched-folder comparison from _what_was_left and
    this passes."""
    code, out = inner(tmp_path, root, f"""
        import os
        def test_leaks():
            os.mkdir({str(root / "av-g3leak")!r})
    """)
    assert code == 1 and str(root / "av-g3leak") in out, out


def test_only_this_users_pytest_root_and_the_basetemp_are_pytests(tmp_path, root):
    """`pytest-of-<another>` is no pytest root of this run's; a configured
    --basetemp directly in the watched folder is."""
    code, out = inner(tmp_path, root, f"""
        import os
        def test_leaks():
            os.mkdir({str(root / "pytest-of-g3other")!r})
    """)
    assert code == 1 and "pytest-of-g3other" in out, out
    code, out = inner(tmp_path, root, """
        def test_ok(tmp_path):
            (tmp_path / "x").write_text("x")
    """, "--basetemp", str(root / "av-g3bt"))
    assert code == 0, out


def test_a_failed_run_keeps_its_own_exit_status(tmp_path, root):
    """An interrupted run (2) that also leaked is still 2, never lowered to
    1. Mutation: set TESTS_FAILED whatever the status was and this fails."""
    code, out = inner(tmp_path, root, f"""
        import os
        def test_leaks_then_stops():
            os.mkdir({str(root / "av-g3int")!r})
            raise KeyboardInterrupt
    """)
    assert code == 2, (code, out)
    assert str(root / "av-g3int") in out


def test_the_watched_root_is_tmp_unless_a_run_is_given_another():
    """The run watches the short root it was given (AGENTVOICE_TEST_SHORT_ROOT),
    else /tmp itself, and the folder it was given (G3 round 2: compared
    with the setting, so a run given one, in one process or many, passes)."""
    given = os.environ.get("AGENTVOICE_TEST_SHORT_ROOT")
    if given:
        assert conftest.SHORT_ROOT == given
    elif os.access("/tmp", os.W_OK | os.X_OK):
        assert conftest.SHORT_ROOT == "/tmp"
    assert conftest.SHORT_ROOT in conftest._WATCHED


def test_other_programs_names_and_another_runs_temp_folder_are_not_this_runs(tmp_path, root):
    """G3 round 2: only the exact prefixes this project makes are its
    (avahi-* is not, though it starts with "av"), and another run's private
    temp folder (agentvoice-run-*) is that run's. A name of this project's
    left beside them still fails the run. Mutation: put back the bare "av"
    in _OURS, or drop the _OTHER_RUNS skip, and the clean run fails."""
    code, out = inner(tmp_path, root, f"""
        import os
        def test_others_make_these():
            os.mkdir({str(root / "avahi-g3")!r})
            os.mkdir({str(root / "agentvoice-run-g3other")!r})
    """)
    assert code == 0, out
    assert "left" not in out
    code, out = inner(tmp_path, root, f"""
        import os
        def test_leaks():
            os.mkdir({str(root / "avahi-g3b")!r})
            os.mkdir({str(root / "agentvoice-tests-g3b")!r})
    """)
    assert code == 1 and "agentvoice-tests-g3b" in out and "avahi-g3b" not in out, out


def test_a_single_process_run_given_a_short_root_passes_its_own_checks(tmp_path, root):
    """G3 round 2: the root check above, run by itself in one process with
    AGENTVOICE_TEST_SHORT_ROOT set (as the inner runs here are), passed
    nowhere but under xdist. Mutation: put back its
    `"AGENTVOICE_TEST_SHORT_ROOT" not in os.environ or ...` line and this
    fails."""
    code, out = inner(tmp_path, root, f"""
        import sys
        sys.path.insert(0, {str(TESTS)!r})
        from test_tmp_leak_check import test_the_watched_root_is_tmp_unless_a_run_is_given_another as t
        def test_it():
            t()
    """)
    assert code == 0, out


def test_a_short_folder_holds_a_socket_whatever_tmpdir_is(tmp_path, monkeypatch):
    """The run's private temp folder may be long (the check puts it inside
    its own scratch folder); short_tmp makes its folder directly in /tmp,
    so a socket in it still binds. Mutation: drop `dir=SHORT_ROOT` from
    conftest.short_dir and this fails."""
    long = tmp_path / ("x" * 60) / ("y" * 60)
    long.mkdir(parents=True)
    monkeypatch.setenv("TMPDIR", str(long))
    monkeypatch.setattr("tempfile.tempdir", str(long))
    d = conftest.short_dir()
    try:
        path = d / "agent.sock"
        assert len(str(path).encode()) < 108
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            s.bind(str(path))
        finally:
            s.close()
        assert os.path.dirname(d) == conftest.SHORT_ROOT
    finally:
        shutil.rmtree(d, ignore_errors=True)


def _leftovers_fn() -> str:
    """bin/agentvoice-check's own `leftovers` function, as written there."""
    text = (TESTS.parent / "bin" / "agentvoice-check").read_text()
    start = text.index("leftovers() {")
    return text[start:text.index("\n}\n", start) + 3]


def _leftovers(d) -> tuple[int, str]:
    p = subprocess.run(["bash", "-c", _leftovers_fn() + 'leftovers "$1"', "x", str(d)],
                       capture_output=True, text=True, timeout=30)
    return p.returncode, p.stdout


def test_the_checks_temp_folder_test_sees_a_name_that_is_only_a_newline(short_tmp):
    """G3 round 2: the check took `ls -A`'s text for emptiness, and where ls
    prints control characters as they are, a file named only "\\n" lists
    as an empty line, so `[[ -n $left_tmp ]]` was false and the run passed.
    Now emptiness is find's first entry, and the names are printed C-quoted.
    Mutation: make `leftovers` decide by
    `[[ -n $(ls -A --show-control-chars "$1") ]]`, and the newline name
    passes as empty (coreutils 9.12's own default prints "?" in a pipe)."""
    d = short_tmp / "run"
    d.mkdir()
    assert _leftovers(d) == (0, "")
    (d / "\n").write_text("")
    code, out = _leftovers(d)
    assert code == 1 and '"\\n"' in out, (code, out)
    (d / "\n").unlink()
    (d / ".hidden").mkdir()
    assert _leftovers(d)[0] == 1
    assert _leftovers(short_tmp / "missing")[0] == 2
    if os.geteuid() != 0:
        os.chmod(d, 0)
        try:
            assert _leftovers(d)[0] == 2
        finally:
            os.chmod(d, 0o700)


def test_onnxruntimes_session_file_never_lands_in_the_runs_temp_folder(tmp_path, root):
    """G3 round 2: onnxruntime writes `$TMPDIR/.ses` when it is imported,
    which round 1 exempted by name. The suite's conftest now imports it
    first with TMPDIR pointed at its sandbox, so a test importing it leaves
    the private folder empty, and a `.ses` there is a leak like any other.
    Mutation: drop the `_onnxruntime_in_the_sandbox()` call, and the clean
    run fails; put back the `.ses` exemption, and the planted one passes."""
    pytest.importorskip("onnxruntime")
    code, out = inner(tmp_path, root, """
        import os
        def test_imports_it():
            import onnxruntime  # noqa: F401
            assert os.listdir(os.environ["AGENTVOICE_TEST_TMPDIR"]) == []
    """)
    assert code == 0, out
    code, out = inner(tmp_path, root, """
        import os
        def test_plants_one():
            open(os.path.join(os.environ["AGENTVOICE_TEST_TMPDIR"], ".ses"), "w").close()
    """)
    assert code == 1 and "/.ses" in out, out
