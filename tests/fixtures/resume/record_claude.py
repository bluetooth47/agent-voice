"""Record the Claude Code resume fixture (claude-level-and-model.json):
three real turns, each on a new ClaudeCode object as TestResumeAcrossARebuild
builds it, through the adapter's own send(). Run by record-claude.sh under
env -i, never directly.

Every raw line the turn read is kept as the adapter's _parse saw it, then
reduced to the fields the adapter reads: the init's session id and model,
the echo, the stream's text, and the result. The argv is the adapter's own
(_argv), with the hook's JSON replaced by its matcher, as the test compares
it."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

CODE = os.environ["REC_CODE"]
S = os.environ["REC_SCRATCH"]
sys.path.insert(0, CODE + "/daemon")

import adapters.claude_code as cc  # noqa: E402
from adapters.claude_code import ClaudeCode  # noqa: E402

OUT = Path(sys.argv[1])
PROJ = Path(S) / "proj"
C = Path(os.environ["CLAUDE_CONFIG_DIR"])
assert str(C).startswith(S) and str(Path.home()).startswith(S)
MARKER = "PELICAN-6914"
ASK = f"Remember this marker for later: {MARKER}. Reply with exactly: OK"
RECALL = "What was the marker I asked you to remember? Reply with the marker only."

seen: list[str] = []
real_parse = cc._parse


def parse(raw):
    seen.append(raw)
    return real_parse(raw)


cc._parse = parse


def matcherless(argv):
    out = list(argv)
    if "--settings" in out:
        i = out.index("--settings") + 1
        matcher = json.loads(out[i])["hooks"]["PreToolUse"][0]["matcher"]
        out[i] = f"<hook settings, matcher={matcher}>"
    return out


def reduced(msg: dict) -> dict | None:
    kind = msg.get("type")
    if kind == "system" and msg.get("subtype") == "init":
        return {k: msg.get(k) for k in ("type", "subtype", "session_id", "model")}
    if kind == "user" and msg.get("isReplay"):
        m = msg.get("message") or {}
        return {"type": "user", "isReplay": True, "parent_tool_use_id": msg.get("parent_tool_use_id"),
                "message": {"role": m.get("role"), "content": m.get("content")}}
    if kind == "stream_event":
        ev = msg.get("event") or {}
        out = {"type": ev.get("type")}
        block = ev.get("content_block")
        if isinstance(block, dict):
            out["content_block"] = {"type": block.get("type")}
        delta = ev.get("delta")
        if isinstance(delta, dict) and "type" in delta and ev.get("type") == "content_block_delta":
            out["delta"] = {"type": delta["type"]}
            if delta["type"] == "text_delta":
                out["delta"]["text"] = delta.get("text", "")
        return {"type": "stream_event", "event": out}
    if kind == "result":
        return {k: msg.get(k) for k in ("type", "subtype", "is_error", "session_id", "result",
                                        "num_turns")}
    return None


turns = []
sid = None
for level, model, prompt in (("ask", "haiku", ASK), ("trusted", "sonnet", RECALL),
                             ("ask", "haiku", RECALL)):
    agent = ClaudeCode(model=model, cwd=str(PROJ), ask_permission=level != "trusted")
    agent.crew_tools = False
    agent.spoken = False
    resumed = sid
    argv = agent._argv("", resumed)
    del seen[:]
    chunks = list(agent.send(prompt, resumed))
    agent.cancel()
    errors = [c.error for c in chunks if c.error]
    assert not errors, errors
    lines = [r for r in (reduced(json.loads(raw)) for raw in seen if raw.strip()) if r]
    result = next(x for x in lines if x["type"] == "result")
    sid = sid or result["session_id"]
    reply = "".join(c.text for c in chunks if c.text).strip()
    turns.append({"level": level, "model": model, "resumed": resumed,
                  "argv": matcherless(argv), "lines": lines, "reply": reply})
    print(level, model, "resumed" if resumed else "new", "->", result["session_id"], repr(reply))

version = None
try:
    import subprocess
    version = subprocess.run(["claude", "--version"], capture_output=True, text=True,
                             timeout=30).stdout.split()[0]
except Exception:  # noqa: BLE001
    pass
fx = {
    "recorded": (f"2026-12-21, G3 (again: Trusted's hook matcher now holds the reads, every shell "
                 f"tool and Monitor|KillShell|KillBash), bin: Claude Code {version}"),
    "how": ("three real turns, each on a new adapter object as reconcile_agent builds one, "
            "through the adapter's own send(); crew/desktop MCP servers off; reduced to the "
            "fields the adapter reads (tests/test_adapters.py replays them); recorded by "
            "tests/fixtures/resume/record-claude.sh"),
    "marker": MARKER,
    "turns": turns,
}
text = json.dumps(fx, indent=1, ensure_ascii=False)
for bad in (S, "/home/", "credentials", "sk-ant"):
    assert bad not in text, bad
OUT.write_text(text + "\n")
print("written", OUT)
