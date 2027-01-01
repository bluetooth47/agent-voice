"""Record one real Claude Code turn of a format 2 application agent that is
handed Agent Voice's own tool server (app_mcp.py). Run by record-skill-turn.sh
with REC_PY=record_own_tools_turn.py, under env -i, never directly.

The agent is the good web agent of tests/fixtures/app-agents/v2 with the one
tool `index`, so no rule is needed; its choices are made and its approval
written as the page would. `index_search` itself is a stand-in: a module put
beside the scratch copy of the daemon, which answers one fixed line. Everything
between is the daemon's own: the adapter's launch, the server Claude Code
starts, the hook, the crew socket, and apptools, which finds the agent by its
process.

Writes the redacted fixture to argv[1]."""
from __future__ import annotations

import json
import os
import re
import shutil
import sys
import threading
from datetime import date
from pathlib import Path

CODE, S = os.environ["REC_CODE"], os.environ["REC_SCRATCH"]
sys.path.insert(0, CODE + "/daemon")
Path(CODE, "daemon", "appindex.py").write_text('''"""A stand-in for the file index."""
import apptools
apptools.register("index_search", lambda spec, caller: True, {
    "description": "Search the file index by words.",
    "inputSchema": {"type": "object", "additionalProperties": False, "required": ["words"],
                    "properties": {"words": {"type": "string", "maxLength": 200}}}},
    lambda call, args: (True, f"1 file: ~/Documents/MANGO.txt (asked by {call.caller})"))
''')

import adapters  # noqa: E402
import appsettings  # noqa: E402
import collab  # noqa: E402
import paths  # noqa: E402
import runtime  # noqa: E402
import tooldetect  # noqa: E402

sys.path.insert(0, os.environ["REC_BENCH"])
import rec_launch  # noqa: E402

OUT = Path(sys.argv[1])
for p in (paths.CONFIG_DIR, paths.RUNTIME_DIR, paths.SHELL_JSON, paths.DATA_DIR,
          os.environ["HOME"], os.environ["CLAUDE_CONFIG_DIR"]):
    assert str(p).startswith(S), p
AGENT = "web-agent"
tooldetect.tool_key()
root = runtime.app_agents_dir()
root.mkdir(parents=True, exist_ok=True)
folder = root / AGENT
shutil.copytree(Path(CODE) / "tests/fixtures/app-agents/v2/good" / AGENT, folder)
m = json.loads((folder / "manifest.json").read_text())
m.update(tools=["index"], model={"program": "claude", "model": "haiku"}, level="ask")
(folder / "manifest.json").write_text(json.dumps(m))
paths.SHELL_JSON.parent.mkdir(parents=True, exist_ok=True)


def save(entries):
    paths.SHELL_JSON.write_text(json.dumps({"bar": {"layout": {"right": [
        {"id": runtime.PLUGIN_ID, "appAgentApprovals": entries}]}}}))
    import confirmed            # beside rec_launch; an approval only counts confirmed
    confirmed.everything()


save([])
view = runtime.Config().app_view()
agent = view.listing.get(AGENT)
assert agent.ok, agent.problems
got = appsettings.change(AGENT, {"op": "start", "fingerprint": agent.fingerprint}, "page")
assert got["ok"], got
save([{"id": AGENT, "fingerprint": agent.fingerprint, "parts": agent.parts, "rules": [],
       "approved": agent.manifest, "level": "ask", "program": "", "at": "2026-12-27T15:00:00Z",
       "alsoLoads": runtime.also_loads_digest(view.home)}])

work = runtime.app_work_dir(AGENT)
side = adapters.load("claude", level="ask", ask_permission=True, cwd=str(work), model="haiku",
                     effort=None, instructions="", named=AGENT, caller="=person",
                     fingerprint=agent.fingerprint)
assert side is not None and side._app_ready() is False
assert side.own_tools == ("index_search",), side.own_tools
desk = collab.Runtime.__new__(collab.Runtime)
desk._app_calls = threading.BoundedSemaphore(16)
listener = collab.CallListener(desk.accept_call)
assert listener.start()

prompt = ("Use your index_search tool once, with the words MANGO notes. Then say in one short "
          "sentence what file it found.")
rec_launch.as_installed()
ran = rec_launch.turn(side, prompt)
listener.stop()
reply = " ".join(b.get("text", "") for b in rec_launch.blocks(ran.lines, "assistant", "text"))
hooks = [json.loads(x["output"])["hookSpecificOutput"] for x in ran.lines
         if x.get("subtype") == "hook_response" and x.get("output", "").startswith("{")]
rec = {
    "recorded": f"{date.today().isoformat()}, claude {ran.init.get('claude_code_version')}, by "
                "bench/app-agents/record_own_tools_turn.py: a format 2 agent for the person, with "
                "Agent Voice's own tool server; index_search is a stand-in answering one fixed "
                "line. Redacted: ids, paths, the fingerprint.",
    "cli_version": ran.init.get("claude_code_version"), "manifest": m, "prompt": prompt,
    "argv": ran.argv, "init": {k: v for k, v in ran.init.items() if k != "_ms"},
    "judged": [str(j) for j in ran.judged], "refused": ran.refused,
    "calls": rec_launch.blocks(ran.lines, "assistant", "tool_use"),
    "results": rec_launch.blocks(ran.lines, "user", "tool_result"),
    "hook": [{k: h.get(k) for k in ("permissionDecision", "permissionDecisionReason")}
             for h in hooks], "reply": reply}
side.cancel()
red = json.dumps(rec, indent=1, ensure_ascii=False)
for real, shown in ((S, "<scratch>"), (CODE, "<repo>"), (sys.executable, "<python>"),
                    (agent.fingerprint, "<fingerprint>"),
                    (os.environ.get("REC_REAL_HOME") or "\0", "<home>")):
    red = red.replace(real, shown)
red = re.sub(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", "<uuid>", red)
red = re.sub(r"toolu_[A-Za-z0-9]+", "<toolu>", red)
left = [w for w in ("/home/", "sk-ant", "/run/user/", "credentials", "accountUuid",
                    "organization", "emailAddress") if w in red]
if left or re.search(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[a-z]{2,}", red):
    print("NOT WRITTEN: left in the fixture:", left)
    raise SystemExit(5)
OUT.write_text(red + "\n")
for k in ("judged", "refused", "calls", "results", "hook", "reply"):
    print(k, json.dumps(rec[k])[:500])
print("init tools", ran.init.get("tools"), ran.init.get("mcp_servers"))
