"""The check's Claude Code version line (bench/claude_version_check.py and
its block in bin/agentvoice-check).

Two pieces of the hook copy Claude Code 2.1.x (permission_hook.grep_globs and
TRANSCRIPT_NAMES) and an application agent's launch refuses a turn on any
version but ClaudeCode.APP_RECORDED_CLI. The line fails when the installed
version differs, naming both and what to re-check, and says "not run" when
there is no claude. Each case runs the real script, and the real block of the
check script, against a FAKE `claude` on PATH that records how it was called.
Nothing here runs the real claude; stdlib and bash only.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "bench" / "claude_version_check.py"
CHECK = ROOT / "bin" / "agentvoice-check"
sys.path.insert(0, str(ROOT / "bench"))
sys.path.insert(0, str(ROOT / "daemon"))

import claude_version_check as cvc  # noqa: E402
from adapters.claude_code import ClaudeCode  # noqa: E402

RECORDED = ClaudeCode.APP_RECORDED_CLI
#: Records every call (its argument count, then each argument, tab-separated,
#: one line per call), what it read on stdin and two variables, then answers
#: as told.
FAKE = """#!/bin/bash
{ printf '%s' "$#"; for a in "$@"; do printf '\\t%s' "$a"; done; printf '\\n'; } >> "$CALLS/argv"
cat >> "$CALLS/stdin"
echo "${DISABLE_AUTOUPDATER:-unset} ${CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC:-unset}" \\
  > "$CALLS/env"
printf '%s\\n' "$FAKE_SAYS"
exit "${FAKE_EXIT:-0}"
"""
#: Omarchy's first-use stub: running it installs the tool.
STUB = '#!/bin/bash\ntouch "$CALLS/stub-ran"\nmise use -g "claude" || exit 1\n'


@pytest.fixture
def box(tmp_path):
    """A PATH with only what bash needs and (once a test adds it) a claude,
    a HOME of its own, and a folder the fake records into."""
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    calls = tmp_path / "calls"
    calls.mkdir()
    home = tmp_path / "home"
    home.mkdir()
    for tool in ("bash", "cat", "touch", "printf", "sed", "tail", "fold", "env"):
        found = shutil.which(tool)
        if found:
            (bin_ / tool).symlink_to(found)
    env = {"PATH": str(bin_), "HOME": str(home), "CALLS": str(calls),
           "PYTHONDONTWRITEBYTECODE": "1", "LC_ALL": "C"}
    return bin_, calls, env


def claude(bin_: Path, body: str = FAKE) -> None:
    (bin_ / "claude").write_text(body)
    (bin_ / "claude").chmod(0o755)


def run_script(env: dict, says: str = "", exit_: int = 0) -> subprocess.CompletedProcess:
    # Something on the checker's own stdin: a claude that inherited it
    # instead of being given nothing would read it.
    return subprocess.run([sys.executable, str(SCRIPT), str(ROOT)], capture_output=True,
                          text=True, env={**env, "FAKE_SAYS": says, "FAKE_EXIT": str(exit_)},
                          input="a prompt that must never reach claude\n", timeout=60)


def run_block(env: dict, says: str = "", exit_: int = 0) -> subprocess.CompletedProcess:
    """The check script's own 11b block, run as the check runs it."""
    text = CHECK.read_text()
    block = text[text.index("# 11b. "):text.index("# 12. ")]
    prelude = (f"set -uo pipefail\nROOT={str(ROOT)!r}\nPY={sys.executable!r}\nfail=0\n"
               "say() { printf '  %-46s %s\\n' \"$1\" \"$2\"; }\n")
    return subprocess.run(["bash", "-c", prelude + block + 'echo "fail=$fail"\n'],
                          capture_output=True, text=True, timeout=60,
                          env={**env, "FAKE_SAYS": says, "FAKE_EXIT": str(exit_)})


def test_the_recorded_version_passes_and_claude_is_asked_only_its_version(box):
    bin_, calls, env = box
    claude(bin_)
    done = run_script(env, f"{RECORDED} (Claude Code)")
    assert (done.returncode, done.stdout.strip()) == (0, f"ok {RECORDED}"), done.stderr
    assert (calls / "argv").read_text().splitlines() == ["1\t--version"]     # one call, one word
    assert (calls / "stdin").read_text() == ""
    assert (calls / "env").read_text().split() == ["1", "1"]
    block = run_block(env, f"{RECORDED} (Claude Code)")
    assert "fail=0" in block.stdout and f"ok {RECORDED}" in block.stdout, block.stdout


def test_another_version_fails_naming_both_and_what_to_check_again(box):
    bin_, calls, env = box
    claude(bin_)
    done = run_script(env, "2.1.999 (Claude Code)")
    assert done.returncode == 1
    line = done.stdout.strip()
    assert line.startswith("FAIL: ") and "2.1.999" in line and RECORDED in line
    for what in ("SEARCH_REFUSED", "TRUSTED_MATCHER", "mentions/record.py", "grep_globs", "TRANSCRIPT_NAMES", "init turn", "APP_RECORDED_CLI"):
        assert what in line, what
    block = run_block(env, "2.1.999 (Claude Code)")
    assert "fail=1" in block.stdout and "FAIL" in block.stdout
    flat = " ".join(block.stdout.split())
    assert "2.1.999" in flat and RECORDED in flat and "grep_globs" in flat
    assert "TRANSCRIPT_NAMES" in flat and "init turn" in flat


def test_no_claude_is_not_run_and_never_a_pass_or_a_failure(box):
    bin_, calls, env = box
    done = run_script(env)
    assert (done.returncode, done.stdout.strip()) == (3, "not run (claude is not installed)")
    block = run_block(env)
    assert "fail=0" in block.stdout
    assert "not run (claude is not installed)" in block.stdout and " --" in block.stdout
    assert "ok" not in block.stdout.replace("not", "")


def test_a_cold_stub_is_not_run(box):
    bin_, calls, env = box
    claude(bin_, STUB)
    done = run_script(env)
    assert done.returncode == 3 and done.stdout.startswith("not run (")
    assert "stub" in done.stdout
    assert not (calls / "stub-ran").exists()


@pytest.mark.parametrize("says,exit_", [
    ("", 0),                                    # said nothing
    ("Claude Code", 0),                         # no version in it
    (f"{RECORDED} (Claude Code)", 2),           # a version, and an error exit
    ("<b>2.1.337</b>", 0),                      # nothing printed that is not a version
])
def test_a_claude_that_does_not_say_a_version_fails(box, says, exit_):
    bin_, calls, env = box
    claude(bin_)
    done = run_script(env, says, exit_)
    assert done.returncode == 1 and done.stdout.startswith("FAIL: ")
    assert "without a version" in done.stdout and "<b>" not in done.stdout
    assert "fail=1" in run_block(env, says, exit_).stdout


def test_nothing_recorded_fails():
    code, line = cvc.verdict("", RECORDED)
    assert code == cvc.FAIL and "no Claude Code version is recorded" in line
    assert cvc.verdict(RECORDED, RECORDED) == (cvc.OK, f"ok {RECORDED}")


def test_a_crash_in_the_script_is_a_failure_of_the_line(box, tmp_path):
    bin_, calls, env = box
    claude(bin_)
    broken = tmp_path / "py"
    broken.write_text("#!/bin/bash\necho 'Traceback (most recent call last):'\nexit 0\n")
    broken.chmod(0o755)
    text = CHECK.read_text()
    block = text[text.index("# 11b. "):text.index("# 12. ")]
    prelude = (f"set -uo pipefail\nROOT={str(ROOT)!r}\nPY={str(broken)!r}\nfail=0\n"
               "say() { printf '  %-46s %s\\n' \"$1\" \"$2\"; }\n")
    done = subprocess.run(["bash", "-c", prelude + block + 'echo "fail=$fail"\n'],
                          capture_output=True, text=True, timeout=60, env=env)
    assert "fail=1" in done.stdout and "exited 0" in done.stdout
