#!/usr/bin/env python3
"""What format 2 costs: the settings page's listing and one tool call of an
agent with rules, each against the code before it, in the same run (the app
agents v2 contract, section 12: at most 2 and 1.5 times).

    python3 bench/app-agents/format2_cost.py OLD_CHECKOUT [ROUNDS]

OLD_CHECKOUT is a worktree from before format 2, with twenty format 1 agents;
this checkout runs twenty of format 2. Everything is in a scratch folder. The
rules themselves are not built here, so the judge is stood in for by one that
allows, and Claude Code by a table that holds them all: both are what the hook
does around the judge, not what the judge will cost.
"""
from __future__ import annotations

import json
import os
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parents[2]
N = 20
SETUP = r"""
import json, sys, os, types
sys.path.insert(0, sys.argv[1]); fmt, n = int(sys.argv[2]), int(sys.argv[3])
import runtime, tooldetect, appagents, paths
from pathlib import Path
tooldetect.tool_key()
root = paths.CONFIG_DIR / "app-agents"
def shell(entries):
    paths.SHELL_JSON.parent.mkdir(parents=True, exist_ok=True)
    paths.SHELL_JSON.write_text(json.dumps({"bar": {"layout": {"right": [
        {"id": runtime.PLUGIN_ID, "appAgentApprovals": entries}]}}}))
    sys.path.insert(0, str(Path(sys.argv[1]).parent / "bench" / "app-agents"))
    import confirmed
    confirmed.everything()
shell([])
view = runtime.Config().app_view()
assert len(view.listing.valid()) == n, [a.problems for a in view.listing.agents if a.problems][:2]
entries = []
for a in view.listing.agents:
    e = {"id": a.id, "fingerprint": a.fingerprint, "parts": a.parts, "approved": a.manifest,
         "level": a.manifest["level"], "at": "2026-12-27T10:00:00Z", "program": "claude",
         "alsoLoads": runtime.also_loads_digest(view.home)}
    if fmt == 2:
        import appsettings
        got = appsettings.change(a.id, json.dumps({"op": "start", "fingerprint": a.fingerprint}).encode(), "page")
        assert got["ok"], got
        e["rules"] = []
    entries.append(e)
shell(entries)
print(view.listing.agents[0].fingerprint)
"""
HOOK = r"""
import sys, runpy, os
sys.path.insert(0, sys.argv.pop(1))
if sys.argv.pop(1) == "2":
    import apprules
    apprules.judge = lambda *a: ""
    from adapters.base import Adapter
    Adapter.RULE_SUPPORT = {k: "enforced" for k in Adapter.RULE_SUPPORT}
import permission_hook as h
sys.modules["permission_hook"] = h
h._init_verdict = lambda: ("", "")
raise SystemExit(h.main())
"""


def world(tmp: Path, code: Path, fmt: int):
    env = {**os.environ, "HOME": str(tmp / "home"), "PYTHONDONTWRITEBYTECODE": "1",
           "XDG_CONFIG_HOME": str(tmp / "config"), "XDG_DATA_HOME": str(tmp / "data"),
           "XDG_RUNTIME_DIR": str(tmp / "run"), "XDG_STATE_HOME": str(tmp / "state"),
           "CLAUDE_CONFIG_DIR": str(tmp / "claude")}
    for d in ("home/Documents", "claude/skills", "run", "config/agentvoice/app-agents"):
        (tmp / d).mkdir(parents=True)
    src = HERE / "tests/fixtures/app-agents" / ("v1" if fmt == 1 else "v2/good") / "file-agent"
    for i in range(N):
        to = tmp / "config/agentvoice/app-agents" / f"agent-{i:02}"
        shutil.copytree(src, to)
        words = " ".join(["zero one two three four five six seven eight nine".split()[int(c)]
                          for c in f"{i:02}"])
        for name in ("manifest.json", "settings.json"):
            if (to / name).exists():
                m = json.loads((to / name).read_text())
                m.update({"id": to.name, "name": f"Agent {i}", "wakePhrase": f"agent {words}",
                          "job": f"Does job number {i} and no other."}
                         if name == "manifest.json" else {"agent": to.name})
                (to / name).write_text(json.dumps(m))
    out = subprocess.run([sys.executable, "-B", "-c", SETUP, str(code / "daemon"), str(fmt), str(N)],
                         env=env, capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
    return env, out.stdout.strip()


def ms(argv, env, stdin="") -> float:
    t = time.perf_counter()
    done = subprocess.run(argv, env=env, input=stdin, capture_output=True, text=True)
    took = (time.perf_counter() - t) * 1000
    assert done.returncode == 0, done.stderr
    if stdin:
        assert '"allow"' in done.stdout, done.stdout
    return took


def main() -> int:
    old, rounds = Path(sys.argv[1]).resolve(), int(sys.argv[2]) if len(sys.argv) > 2 else 15
    with tempfile.TemporaryDirectory() as t:
        got = {}
        sides = {1: old, 2: HERE}
        made = {f: world(Path(t) / str(f), c, f) for f, c in sides.items()}
        for _ in range(rounds):
            for f, code in sides.items():
                env, fp = made[f]
                py = [sys.executable, "-B"]
                got.setdefault(("list", f), []).append(ms(
                    [*py, str(code / "daemon/runtime.py"), "app", "list", "--json"]
                    + (["--page"] if f == 2 else []), env))
                read = json.dumps({"tool_name": "Read", "session_id": "", "tool_input": {
                    "file_path": str(Path(env["HOME"]) / "Documents/a.txt")}})
                got.setdefault(("hook", f), []).append(ms(
                    [*py, "-c", HOOK, str(code / "daemon"), str(f), "claude", "agent-00", "=person",
                     fp], env, read))
        for what, limit in (("list", 2.0), ("hook", 1.5)):
            a, b = (statistics.median(got[what, f]) for f in (1, 2))
            print(f"{what}: before {a:.0f} ms, now {b:.0f} ms, {b / a:.2f} times (limit {limit})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
