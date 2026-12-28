#!/usr/bin/env python3
"""Is the installed Claude Code the one the guard was recorded against?

    python3 bench/claude_version_check.py [REPO]

One line of `bin/agentvoice-check`. Two pieces of the permission hook copy
what Claude Code 2.1.x does rather than ask it: `permission_hook.grep_globs`
(how its Grep splits a glob and anchors `./`) and
`permission_hook.TRANSCRIPT_NAMES` (where it keeps transcripts). And an
application agent's launch compares each turn's `init` with a recorded one,
made on `ClaudeCode.APP_RECORDED_CLI`; a turn on any other version is
refused (G1 item 26, amendment 5b). So a new Claude Code is found here,
before a commit, rather than by a refused turn or a guard that has quietly
stopped matching.

It runs `claude --version` and nothing else: no turn, no sign-in, no
credentials file read, stdin closed, the updater and other non-essential
traffic switched off for that one process. A cold stub (Omarchy's
first-use installer, `adapters.base.installed`) is never run, because
running one installs Claude Code.

Prints one line and exits:

- 0 `ok <version>`: the same version;
- 1 `FAIL: ...`: a different one, naming both and what to re-check; or a
  `claude` that is there and did not say a version;
- 3 `not run (why)`: no `claude` to ask (the installer-in-a-box, the bare
  runner).
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

#: What `claude --version` prints first: "2.1.337 (Claude Code)".
VERSION = re.compile(r"^\s*(\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.-]{1,24})?)(?=\s|$)")
TIMEOUT_S = 30

#: What a change of version means checking again.
RECHECK = ("its tool list, for a search or listing tool under a new name (every one belongs in "
           "permission_hook.SEARCH_REFUSED and TRUSTED_MATCHER: no agent is given one), "
           "tests/fixtures/mentions/record.py (which paths in a prompt it reads by itself), "
           "permission_hook.grep_globs (Grep's glob split and ./ anchoring), "
           "permission_hook.TRANSCRIPT_NAMES (where it keeps transcripts) and the recorded init "
           "turn (tests/fixtures/app-agents/claude/tools/file-agent-turn.json and "
           "caller-turn.json), then record them again and move ClaudeCode.APP_RECORDED_CLI")

OK, FAIL, NOT_RUN = 0, 1, 3


def recorded(repo: Path) -> str:
    """The version the guard was recorded on, from the adapter itself."""
    sys.path.insert(0, str(repo / "daemon"))
    from adapters.claude_code import ClaudeCode
    value = ClaudeCode.APP_RECORDED_CLI
    return value if isinstance(value, str) else ""


def installed(repo: Path) -> bool:
    """The daemon's own answer to "is claude there", cold stubs counted absent."""
    sys.path.insert(0, str(repo / "daemon"))
    from adapters.base import installed as there
    return there("claude")


def reported(timeout: float = TIMEOUT_S) -> tuple[str | None, str]:
    """(version, "") from `claude --version`, or (None, why not)."""
    env = {**os.environ, "DISABLE_AUTOUPDATER": "1",
           "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1"}
    try:
        done = subprocess.run([shutil.which("claude") or "claude", "--version"],
                              stdin=subprocess.DEVNULL, capture_output=True, text=True,
                              errors="replace", timeout=timeout, env=env)
    except subprocess.TimeoutExpired:
        return None, f"`claude --version` did not answer in {timeout:g} s"
    except OSError as e:
        return None, f"`claude --version` could not start ({e.strerror or e})"
    m = VERSION.match(done.stdout or "")
    if done.returncode != 0 or not m:
        return None, f"`claude --version` exited {done.returncode} without a version"
    return m.group(1), ""


def verdict(was: str, now: str | None, why: str = "") -> tuple[int, str]:
    """The check's line for the recorded version `was` and the installed
    `now` (None when it could not be read, `why` saying why)."""
    if not was:
        return FAIL, ("FAIL: no Claude Code version is recorded for the guard "
                      "(ClaudeCode.APP_RECORDED_CLI is empty); record its init turn")
    if now is None:
        return FAIL, f"FAIL: {why}, so it cannot be compared with {was}"
    if now != was:
        return FAIL, (f"FAIL: Claude Code is {now} here and its guard was recorded on {was}: "
                      f"re-check {RECHECK}")
    return OK, f"ok {now}"


def main(argv: list[str]) -> int:
    repo = Path(argv[1]).resolve() if len(argv) > 1 else Path(__file__).resolve().parent.parent
    sys.dont_write_bytecode = True
    if not installed(repo):
        print("not run (claude is not installed"
              + (", only Omarchy's first-use stub)" if shutil.which("claude") else ")"))
        return NOT_RUN
    code, line = verdict(recorded(repo), *reported())
    print(line)
    return code


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
