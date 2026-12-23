"""One real Claude Code turn, started and read the way the daemon does it:
what every recorder here shares.

The process is started by the adapter's own ClaudeCode._spawn, so an
application agent's launch carries its init token, a throwaway its recorded
session id, and its init is judged by the adapter's own check on the pump's
thread, which is what lets the permission hook allow a tool (HPC). A
recorder that ran the argv itself had every tool denied.

Three things differ from a daemon's turn, each in this process only:

- `--include-hook-events` is added to the argv, so the recording shows the
  hook's answers;
- ClaudeCode.APP_RECORDED_CLI is what `claude --version` says now: a
  recorder exists to record the version the guard does not know yet
  (`as_installed`). Every list in the init is still judged;
- a recorder may name refusal codes the turn goes on past (`tolerate`), and
  the fixture says so. Every judgement is kept, tolerated or not.
"""
from __future__ import annotations

import os
import queue
import subprocess
import sys
import time
import types

import json


def as_installed() -> str:
    """The installed Claude Code's version, set as the recorded one here."""
    from adapters.claude_code import ClaudeCode
    done = subprocess.run(["claude", "--version"], stdin=subprocess.DEVNULL,
                          capture_output=True, text=True, timeout=30,
                          env={**os.environ, "DISABLE_AUTOUPDATER": "1"})
    version = done.stdout.split(" ", 1)[0].strip()
    assert done.returncode == 0 and version.count(".") == 2, done.stdout + done.stderr
    ClaudeCode.APP_RECORDED_CLI = version
    return version


def turn(a, prompt: str, *, tolerate=(), edit_env=None, at_spawn=None, started=None,
         on_line=None, limit_s: float = 240):
    """Run `prompt` as one turn of the adapter `a`. Returns a namespace:
    argv, env, added (what the launch added to this process's environment,
    its token as a placeholder), proc, lines (stream events left out, each
    with `_ms` since the start), init, judged (every judgement of an init),
    refused (why Agent Voice ended the turn, or ""), err.

    `edit_env(env)`: changes the launch's environment. `at_spawn()`: runs
    after every launch check and before the process starts. `started(proc)`:
    once it runs. `on_line()`: at each line read."""
    from adapters.claude_code import INIT_MARKS, _write_turn, refusal_code
    from permission_hook import INIT_ENV

    judged: list[str] = []
    real_check = a._init_refusal

    def check(msg, session=None):
        why = real_check(msg, session)
        judged.append(why)
        return "" if why and refusal_code(why) in tolerate else why

    a._init_refusal = check
    seen: dict = {}
    real_popen = subprocess.Popen

    def popen(argv, *args, **kw):
        if seen or not isinstance(argv, list) or os.path.basename(argv[0]) != "claude":
            return real_popen(argv, *args, **kw)
        env = dict(kw.get("env") or os.environ)
        if edit_env is not None:
            edit_env(env)
        kw["env"] = env
        if at_spawn is not None:
            at_spawn()
        seen.update(argv=[*argv, "--include-hook-events"], env=env, t0=time.monotonic())
        return real_popen(seen["argv"], *args, **kw)

    subprocess.Popen = popen
    try:
        with a._lock:
            proc = a._spawn(None)
    finally:
        subprocess.Popen = real_popen
    env = seen["env"]
    added = {k: v for k, v in env.items() if os.environ.get(k) != v}
    if INIT_ENV in added:
        added[INIT_ENV] = "<init token>"
        assert INIT_MARKS.where, "no socket to ask for the init mark"
    if started is not None:
        started(proc)
    pump = a._pump_for(proc)
    q = pump.begin()
    assert _write_turn(proc, prompt)
    lines: list[dict] = []
    refused = ""
    deadline = time.monotonic() + limit_s
    while True:
        if on_line is not None:
            on_line()
        try:
            item = q.get(timeout=max(0.1, deadline - time.monotonic()))
        except queue.Empty:
            refused = "the recorder's own time limit"
            break
        if item is None:
            break
        raw, why, _owed = item
        at = round((time.monotonic() - seen["t0"]) * 1000)
        try:
            msg = json.loads(raw)
        except ValueError:
            if raw.strip():
                lines.append({"_ms": at, "_unparsed": raw.strip()[:200]})
            continue
        if msg.get("type") == "stream_event":
            continue
        msg["_ms"] = at
        lines.append(msg)
        if why:
            refused = str(why)
            break
        if msg.get("type") == "result":
            break
    if on_line is not None:
        on_line()
    try:
        proc.stdin.close()
    except OSError:
        pass
    try:
        proc.wait(30)
    except subprocess.TimeoutExpired:
        proc.kill()
    init = next((m for m in lines if m.get("type") == "system"
                 and m.get("subtype") == "init"), None) or {}
    if refused:
        print("REFUSED:", refused, file=sys.stderr)
        for k in ("claude_code_version", "tools", "plugins", "agents", "skills",
                  "slash_commands", "output_style"):
            print("  init", k, json.dumps(init.get(k)), file=sys.stderr)
    return types.SimpleNamespace(argv=seen["argv"], env=env, added=added, proc=proc,
                                 lines=lines, init=init, judged=judged, refused=refused,
                                 err=a._errors.text(5))


def blocks(lines, role: str, kind: str) -> list[dict]:
    """The content blocks of `kind` in the `role` messages, in order."""
    out = []
    for m in lines:
        content = (m.get("message") or {}).get("content") if m.get("type") == role else None
        out += [b for b in content or [] if isinstance(b, dict) and b.get("type") == kind] \
            if isinstance(content, list) else []
    return out
