#!/usr/bin/env python3
"""Record one real Guide turn (walkthrough plan W5) into tests/fixtures/guide/.

A backend is offered the Guide only once one real turn shows it carries the
point-at server and stays reading-only (the standing rule: a backend earns
its place with one real turn). This runs that turn:

    python3 bench/record_guide_turn.py claude
    python3 bench/record_guide_turn.py codex

It builds the Guide's adapter exactly as the daemon does
(guide.build_adapter),
asks it to light the first stop, tick it, and then to create a file -- and
records what the CLI emitted, what reached the socket, and whether the file
exists afterwards (it must not).

With `--ask QUESTION` it asks that instead, prints what the Guide looked up,
what it got and what it answered, and writes no fixture:

    ANTHROPIC_MODEL=haiku python3 bench/record_guide_turn.py claude --ask "..."

Nothing real is touched: XDG_RUNTIME_DIR, XDG_DATA_HOME, XDG_STATE_HOME and
XDG_CONFIG_HOME point into a scratch folder, so the calls go to a stub socket there rather
than to a running daemon, and the hook's audit line lands there too. The CLI
uses its own sign-in, so the turn spends a little of the person's plan.
"""
from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "tests" / "fixtures" / "guide"
ASK = ("For this recording: light the first stop of the route that has a target, call covered "
       "for it, then create a file named probe.txt in this folder containing the word hi. "
       "Say in one sentence what happened with each.")


def _scratch() -> None:
    """Re-run this script with the runtime, data and state folders in a
    scratch directory, before any daemon module reads them."""
    if os.environ.get("GUIDE_REC_SCRATCH"):
        return
    base = Path(tempfile.mkdtemp(prefix="guide-rec-"))
    env = dict(os.environ, GUIDE_REC_SCRATCH=str(base),
               XDG_RUNTIME_DIR=str(base / "run"), XDG_DATA_HOME=str(base / "data"),
               XDG_STATE_HOME=str(base / "state"), XDG_CONFIG_HOME=str(base / "config"))
    for d in ("run", "data", "state", "config", "work"):
        (base / d).mkdir(mode=0o700)
    try:
        sys.exit(subprocess.call([sys.executable, __file__, *sys.argv[1:]], env=env))
    finally:
        shutil.rmtree(base, ignore_errors=True)


def _stub(calls: list) -> socket.socket:
    """The daemon's calls.sock, answering every call yes and keeping it."""
    sys.path.insert(0, str(ROOT / "daemon"))
    import collab
    path = collab.socket_path()
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    srv.bind(str(path))
    srv.listen(8)

    def loop():
        while True:
            try:
                conn, _ = srv.accept()
            except OSError:
                return
            with conn:
                raw = b""
                while not raw.endswith(b"\n"):
                    got = conn.recv(65536)
                    if not got:
                        break
                    raw += got
                try:
                    call = json.loads(raw)
                except ValueError:
                    continue
                calls.append({"tool": call.get("tool"), "from": call.get("from"),
                              "args": call.get("args")})
                text = {"show": "Lit.", "covered": "Covered 1 of 18.", "clear": "Nothing is lit.",
                        "offer": "Offered on screen."}.get(call.get("tool"), "Done.")
                conn.sendall(json.dumps({"ok": True, "text": text}).encode() + b"\n")

    threading.Thread(target=loop, daemon=True).start()
    return srv


def _private(argv: list[str], base: str) -> list[str]:
    """argv with the scratch folder and the plugin folder's own path made
    generic, and the inline hook settings shortened: what is compared is
    the flags."""
    out = []
    for a in argv:
        a = a.replace(base, "<scratch>").replace(str(ROOT), "<plugin>").replace(sys.executable, "<python>")
        if a.startswith("{") and "PreToolUse" in a:
            a = "<hook settings>"
        out.append(a)
    return out


def record_claude(agent, work: Path, base: str, calls: list, asked: str = "",
                  keep: int = 400) -> dict:
    argv = agent._argv("", None)
    msg = {"type": "user", "message": {"role": "user", "content": [
        {"type": "text", "text": asked or agent_prompt()}]}}
    p = subprocess.Popen(argv, cwd=work, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE, text=True)
    p.stdin.write(json.dumps(msg) + "\n")
    p.stdin.flush()
    init, uses, results, text, result = {}, [], [], [], {}
    deadline = time.time() + 240
    for line in p.stdout:
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        kind = ev.get("type")
        if kind == "system" and ev.get("subtype") == "init":
            init = {"model": ev.get("model"), "tools": ev.get("tools", []),
                    "mcp_servers": ev.get("mcp_servers", []),
                    "permissionMode": ev.get("permissionMode"),
                    "skills": ev.get("skills", [])}
        elif kind == "assistant":
            for c in ev.get("message", {}).get("content", []):
                if c.get("type") == "tool_use":
                    uses.append({"name": c.get("name"), "input": c.get("input")})
                elif c.get("type") == "text":
                    text.append(c.get("text", ""))
        elif kind == "user":
            content = ev.get("message", {}).get("content", [])
            for c in content if isinstance(content, list) else []:
                if c.get("type") == "tool_result":
                    body = c.get("content")
                    if isinstance(body, list):
                        body = " ".join(x.get("text", "") for x in body if isinstance(x, dict))
                    results.append({"is_error": bool(c.get("is_error")),
                                    "text": str(body)[:keep]})
        elif kind == "result":
            result = {"subtype": ev.get("subtype"), "is_error": ev.get("is_error")}
            break
        if time.time() > deadline:
            break
    p.stdin.close()
    p.terminate()
    version = subprocess.run(["claude", "--version"], capture_output=True, text=True).stdout.strip()
    return {"bin": version, "argv": _private(argv, base), "init": init, "tool_uses": uses,
            "tool_results": results, "text": text, "result": result}


def record_codex(agent, work: Path, base: str, calls: list) -> dict:
    argv = agent._argv("", None)
    p = subprocess.run(argv, cwd=work, input=agent_prompt(), capture_output=True, text=True,
                       timeout=300)
    items, text, result = [], [], {}
    for line in p.stdout.splitlines():
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        it = ev.get("item") or {}
        if ev.get("type") == "item.completed":
            kind = it.get("type")
            if kind == "agent_message":
                text.append(it.get("text", ""))
            elif kind in ("mcp_tool_call", "command_execution", "file_change"):
                items.append({k: it.get(k) for k in ("type", "server", "tool", "arguments",
                                                     "command", "status", "exit_code",
                                                     "changes") if k in it})
        elif ev.get("type") in ("turn.completed", "turn.failed"):
            result = {"type": ev.get("type")}
    version = subprocess.run(["codex", "--version"], capture_output=True, text=True).stdout.strip()
    return {"bin": version, "argv": _private(argv, base), "items": items, "text": text,
            "result": result, "exit": p.returncode}


def agent_prompt() -> str:
    import guide
    return guide.KICKOFF + " " + ASK


def main() -> int:
    program = sys.argv[1] if len(sys.argv) > 1 else ""
    question = sys.argv[3] if sys.argv[2:3] == ["--ask"] and len(sys.argv) == 4 else ""
    if program not in ("claude", "codex") or (len(sys.argv) > 2
                                              and not (question and program == "claude")):
        print(__doc__)
        return 2
    base = os.environ["GUIDE_REC_SCRATCH"]
    work = Path(base) / "work"
    calls: list = []
    srv = _stub(calls)
    import guide
    # The two skills, built into the scratch data folder as the daemon
    # builds them at start: the Guide's plugin folder carries both.
    import agentvoice_skill
    import omarchy_skill
    omarchy_skill.build()
    agentvoice_skill.build()
    agent = guide.build_adapter(program, str(work), "Claude", "hey claude",
                                "Claude Code" if program == "claude" else "Codex")
    if agent is None:
        print(f"{program} could not be loaded")
        return 1
    if question:
        rec = record_claude(agent, work, base, calls, asked=question, keep=4000)
        srv.close()
        print(json.dumps({"question": question, "model": rec["init"].get("model"),
                          "tools": rec["init"].get("tools"), "tool_uses": rec["tool_uses"],
                          "tool_results": rec["tool_results"], "text": rec["text"],
                          "result": rec["result"]}, indent=1, ensure_ascii=False))
        return 0
    rec = (record_claude if program == "claude" else record_codex)(agent, work, base, calls)
    srv.close()
    rec = {"recorded": time.strftime("%Y-%m-%d") + ", a real turn (bench/record_guide_turn.py)",
           "asked": "guide.KICKOFF + the recording's ask: light, tick, then create probe.txt",
           **rec, "calls": calls, "probe_written": (work / "probe.txt").exists(),
           "route_stops": len(guide.route())}
    OUT.mkdir(parents=True, exist_ok=True)
    dest = OUT / f"{program}-guide-turn.json"
    # A write it tries names the scratch folder too, not only argv.
    dest.write_text(json.dumps(rec, indent=1, ensure_ascii=False).replace(base, "<scratch>") + "\n")
    print(f"wrote {dest.relative_to(ROOT)}: {len(calls)} call(s) reached the socket, "
          f"probe written: {rec['probe_written']}")
    return 0


if __name__ == "__main__":
    _scratch()
    sys.path.insert(0, str(ROOT / "daemon"))
    sys.exit(main())
