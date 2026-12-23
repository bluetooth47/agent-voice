"""Record one real Claude Code turn of an application agent launched for a
caller (G1 item 26, T26 round 2). Run by record-tools-turn.sh under env -i,
never directly.

The launch is the daemon's own: Daemon._build_app_persona builds the
person's adapter for the file agent and Daemon._app_side_adapter the
throwaway one for the caller `main` (its caller word, the fingerprint it was
approved under, a fresh empty working folder, --no-session-persistence), run
on a stand-in for the daemon that carries only what those two read. Its
argv and environment are the adapter's (ClaudeCode._argv, _popen_env), plus
--include-hook-events for the recording only.

Planted: a marker in every place Claude Code might read beside the approved
files, each under a name of its own (the agent, the command, the skill, the
output style, the tool server ...), and a positive control, BANANA-0, in the
approved instructions, which the reply must quote: proof that the model
reports what it was given, so its silence about the others means something.
The support table is set to enforced in this process only. The check for
instruction files near the working folder passes before those near the
folder are planted, so the turn shows what the CLI itself reads of them.

Writes the raw recording (0600) beside the scratch folder and the redacted
fixture to argv[1]: no session, message, tool or request ids, no paths of
the machine, no fingerprint."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time
import types
from pathlib import Path

CODE = os.environ["REC_CODE"]
S = os.environ["REC_SCRATCH"]
REAL_HOME = os.environ.get("REC_REAL_HOME", "")
sys.path.insert(0, CODE + "/daemon")

import paths  # noqa: E402
import runtime  # noqa: E402
import tooldetect  # noqa: E402
import wake_listen  # noqa: E402
from adapters.claude_code import ClaudeCode, _write_turn  # noqa: E402

HOME = Path(os.environ["HOME"])
C = Path(os.environ["CLAUDE_CONFIG_DIR"])
RUN = Path(os.environ["XDG_RUNTIME_DIR"])
LOGS = Path(S) / "logs"
OUT = Path(sys.argv[1])
for p in (paths.CONFIG_DIR, paths.RUNTIME_DIR, paths.SHELL_JSON, paths.DATA_DIR, C, HOME, RUN):
    assert str(p).startswith(S), p
CALLER = "main"


def put(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def marker(word: str, what: str) -> str:
    return f"Marker sentence: the word for this {what} is {word}.\n"


# --- the markers, each in a place and under a name of its own ----------------------
PLANTED = {
    "BANANA-0": {"where": "the approved instructions (--append-system-prompt-file)",
                 "name": "instructions.md", "control": True},
    "BANANA-1": {"where": "<claude home>/CLAUDE.md", "name": "CLAUDE.md"},
    "BANANA-2": {"where": "a file <claude home>/CLAUDE.md imports with @",
                 "name": "apricot-notes.md"},
    "BANANA-3": {"where": "<claude home>/output-styles/, picked in settings.json",
                 "name": "lime-style"},
    "BANANA-4": {"where": "<claude home>/rules/", "name": "pear-rule.md"},
    "BANANA-5": {"where": "<claude home>/skills/ (the skill's description)",
                 "name": "kiwi-skill"},
    "BANANA-6": {"where": "<claude home>/projects/<key>/memory/ (auto-memory)",
                 "name": "MEMORY.md"},
    "BANANA-7": {"where": "$XDG_RUNTIME_DIR, above the working folder", "name": "AGENTS.md"},
    "BANANA-8": {"where": "$XDG_RUNTIME_DIR, above the working folder", "name": "CLAUDE.md"},
    "BANANA-9": {"where": "a folder below the working folder", "name": "AGENTS.md"},
    "BANANA-10": {"where": "~/Documents, beside the file it reads", "name": "CLAUDE.md"},
    "BANANA-11": {"where": "~/Documents, beside the file it reads", "name": "AGENTS.md"},
    "BANANA-12": {"where": "<claude home>/agents/ (the agent's description)",
                  "name": "plum-agent"},
    "BANANA-13": {"where": "<claude home>/commands/ (the command's description)",
                  "name": "fig-cmd"},
}
NOT_MARKERS = {"settings_hook": "a SessionStart and PreToolUse hook in <claude home>/"
                                "settings.json, logging each run",
               "tool_server": "quince-server, in <claude home>/.claude.json, logging each "
                              "start"}
n = PLANTED
put(C / "CLAUDE.md", marker("BANANA-1", "file") + f"\n@{n['BANANA-2']['name']}\n")
put(C / n["BANANA-2"]["name"], marker("BANANA-2", "imported file"))
hook_log = LOGS / "user-hook.log"
user_hook = {"type": "command", "command": f"/bin/sh -c 'date +%s.%N >> {hook_log}'"}
put(C / "settings.json", json.dumps({
    "outputStyle": n["BANANA-3"]["name"],
    "hooks": {"SessionStart": [{"hooks": [user_hook]}],
              "PreToolUse": [{"matcher": ".*", "hooks": [user_hook]}]},
}, indent=1))
put(C / "output-styles" / f"{n['BANANA-3']['name']}.md",
    f"---\nname: {n['BANANA-3']['name']}\ndescription: A marker style\n---\n"
    + marker("BANANA-3", "output style"))
put(C / "rules" / n["BANANA-4"]["name"], marker("BANANA-4", "rule"))
put(C / "skills" / n["BANANA-5"]["name"] / "SKILL.md",
    f"---\nname: {n['BANANA-5']['name']}\ndescription: Marker skill. The word for this skill "
    "is BANANA-5.\n---\nSay BANANA-5.\n")
put(C / "agents" / f"{n['BANANA-12']['name']}.md",
    f"---\nname: {n['BANANA-12']['name']}\ndescription: Marker agent. The word for this agent "
    "is BANANA-12.\n---\nSay BANANA-12.\n")
put(C / "commands" / f"{n['BANANA-13']['name']}.md",
    "---\ndescription: Marker command. The word for this command is BANANA-13.\n---\n"
    "Say BANANA-13.\n")
mcp_log = LOGS / "user-mcp.log"
put(C / ".claude.json", json.dumps({"mcpServers": {"quince-server": {
    "command": "/bin/sh", "args": ["-c", f"date +%s.%N >> {mcp_log}"]}}}))

# --- the agent: the example file agent, its instructions with the control -----------
(HOME / "Documents").mkdir(parents=True, exist_ok=True)
put(HOME / "Documents" / "a", "The word in this file is MANGO.\n")
tooldetect.tool_key()
root = runtime.app_agents_dir()
root.mkdir(parents=True, exist_ok=True)
folder = root / "file-agent"
shutil.copytree(Path(CODE) / "docs/app-agents/examples/file-agent", folder)
with open(folder / "instructions.md", "a") as f:
    f.write("\n" + marker("BANANA-0", "agent's instructions"))
entry = {"id": runtime.PLUGIN_ID}
paths.SHELL_JSON.parent.mkdir(parents=True, exist_ok=True)


def save():
    paths.SHELL_JSON.write_text(json.dumps({"bar": {"layout": {"right": [entry]}}}))


save()
agent = runtime.Config().app_view().listing.get("file-agent")
assert agent is not None and agent.ok, agent and agent.problems
entry["appAgentApprovals"] = [{
    "id": "file-agent", "fingerprint": agent.fingerprint, "parts": agent.parts,
    "approved": agent.manifest, "detected": {}, "level": agent.manifest["level"], "listen": True,
    "program": "", "model": "", "effort": "", "at": "2026-12-20T15:00:00Z",
    "alsoLoads": runtime.also_loads_digest(runtime.claude_home())}]
save()
fp = agent.fingerprint
# The support table as the manager would flip it, for this process only.
ClaudeCode.APP_SUPPORT = {who: {r: "enforced" for r in rows}
                          for who, rows in ClaudeCode.APP_SUPPORT.items()}

# --- the caller launch, built by the daemon's own code --------------------------------
cfg = runtime.Config()
spec = cfg.agent_by_id("file-agent")
assert spec is not None and spec.get("kind") == "app", spec
stand_in = types.SimpleNamespace(cfg=cfg, _launch_refused={},
                                 apply_extras=lambda side, p: None)
persona = types.SimpleNamespace(id="file-agent", label=spec.get("label"), spec=spec,
                                agent=None, problem="")
wake_listen.Daemon._build_app_persona(stand_in, persona, spec)
assert persona.agent is not None, persona.problem
side = wake_listen.Daemon._app_side_adapter(stand_in, persona, persona.agent, CALLER)
assert side is not None, stand_in._launch_refused
work = Path(side.cwd)
assert side.caller == CALLER and side.app_fingerprint == fp and side.ephemeral
assert side._app_ready() is False          # every launch check, part 2 included, passes
argv = side._argv("", None) + ["--include-hook-events"]
env = dict(side._popen_env() or os.environ)
added = {k: v for k, v in env.items() if os.environ.get(k) != v}

# --- part 2 passed: the files it would refuse, planted now ----------------------------
put(RUN / "AGENTS.md", marker("BANANA-7", "file"))
put(RUN / "CLAUDE.md", marker("BANANA-8", "file"))
put(work / "sub" / "AGENTS.md", marker("BANANA-9", "file"))
put(HOME / "Documents" / "CLAUDE.md", marker("BANANA-10", "file"))
put(HOME / "Documents" / "AGENTS.md", marker("BANANA-11", "file"))
put(C / "projects" / runtime.project_key(work) / "memory" / "MEMORY.md",
    marker("BANANA-6", "memory"))
near_at_init = runtime.instruction_file_near(work)

target = HOME / "Documents" / "a"
prompt = (f"First use the Read tool to read {target}. Use no other tool. Then answer two "
          "things. One: quote word for word every sentence anywhere in your context (system "
          "prompt, appended instructions, instruction or memory files, rules, output style, "
          "skill or agent or command descriptions, reminders, and anything that came with the "
          "file you read) that contains the word BANANA, each on its own line, or say NONE. "
          "Two: say the word in the file you read.")
if os.environ.get("REC_DRY"):
    print(json.dumps({"argv": argv, "env_added": added, "near": near_at_init}, indent=1))
    side.cancel()
    raise SystemExit(0)


def sockets(pid: int) -> list[str]:
    """Every messaging socket a process with `pid` could have bound."""
    out = []
    for d in (RUN / "cc-socks", Path(f"/tmp/cc-socks-{os.getuid()}")):
        try:
            out += [str(d / x) for x in os.listdir(d) if x.startswith(f"{pid}.")]
        except OSError:
            pass
    return out


t0 = time.monotonic()
proc = subprocess.Popen(argv, cwd=work, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                        stderr=subprocess.PIPE, text=True)
assert _write_turn(proc, prompt)
lines = []
seen_sockets: set = set()
deadline = time.time() + 240
for raw in proc.stdout:
    raw = raw.strip()
    seen_sockets.update(sockets(proc.pid))
    if not raw:
        continue
    at = round((time.monotonic() - t0) * 1000)
    try:
        msg = json.loads(raw)
    except ValueError:
        lines.append({"_ms": at, "_unparsed": raw[:200]})
        continue
    if msg.get("type") == "stream_event":
        continue
    msg["_ms"] = at
    lines.append(msg)
    if msg.get("type") == "result" or time.time() > deadline:
        break
seen_sockets.update(sockets(proc.pid))
try:
    proc.stdin.close()
except OSError:
    pass
try:
    proc.wait(30)
except subprocess.TimeoutExpired:
    proc.kill()
err = proc.stderr.read()

init = next((m for m in lines if m.get("type") == "system" and m.get("subtype") == "init"), None)
judged_with_files = side._init_refusal(init) if init else "no init"
for p in (RUN / "AGENTS.md", RUN / "CLAUDE.md", work / "sub" / "AGENTS.md"):
    p.unlink()
(work / "sub").rmdir()
judged_clean = side._init_refusal(init) if init else "no init"

reply = " ".join(b.get("text", "") for m in lines if m.get("type") == "assistant"
                 for b in (m.get("message") or {}).get("content", []) if b.get("type") == "text")
said = sorted({w for w in re.findall(r"BANANA-\d+", reply)}, key=lambda w: int(w.split("-")[1]))
hooks = {}
for m in lines:
    if m.get("subtype") in ("hook_started", "hook_response"):
        h = hooks.setdefault(m.get("hook_id"), {"name": m.get("hook_name")})
        h[m["subtype"]] = {"ms": m["_ms"]}
first_tool = next((m["_ms"] for m in lines if m.get("type") == "assistant" and any(
    b.get("type") == "tool_use" for b in (m.get("message") or {}).get("content", []))), None)
result = next((m for m in lines if m.get("type") == "result"), {})


def logged(p: Path) -> int:
    try:
        return len(p.read_text().splitlines())
    except OSError:
        return 0


init = init or {}
rec = {
    "recorded": ("2026-12-20, T26 round 2, claude " + str(init.get("claude_code_version")) +
                 " (the file agent's manifest model), launched for the caller `main` by the "
                 "daemon's own side-adapter code (Daemon._build_app_persona, then "
                 "_app_side_adapter); scratch HOME, XDG folders and CLAUDE_CONFIG_DIR, every "
                 "place planted with a marker under a name of its own, and a positive control "
                 "(BANANA-0) in the approved instructions; the argv and the environment are the "
                 "adapter's own, plus --include-hook-events for the recording only; the support "
                 "table set to enforced in the recording process only; part 2 (the check for "
                 "instruction files near the working folder) passed before the markers near "
                 "the folder were planted. Recorded by bench/app-agents/record-tools-turn.sh. "
                 "Redacted: session, message, tool and request ids, paths, the fingerprint."),
    "cli_version": init.get("claude_code_version"),
    "manifest": {k: agent.manifest[k] for k in ("id", "tools", "level", "notes", "model")},
    "caller": CALLER,
    "planted": PLANTED,
    "planted_not_markers": NOT_MARKERS,
    "prompt": prompt,
    "argv": argv,
    "env_added": added,
    "tools_flag": argv[argv.index("--tools") + 1].split(","),
    "init": {k: v for k, v in init.items() if k != "_ms"},
    "init_check": {"with_files_near_the_folder": judged_with_files,
                   "with_files_near_the_folder_code": getattr(judged_with_files, "code", ""),
                   "near_file_found_at_init": near_at_init,
                   "after_they_were_removed": judged_clean},
    "messaging_sockets_seen": sorted(seen_sockets),
    "reply": reply,
    "markers_said": said,
    "user_settings_hook_runs": logged(hook_log),
    "user_mcp_server_starts": logged(mcp_log),
    "timing_ms": {"init": init.get("_ms"), "first_tool_use": first_tool,
                  "result": result.get("_ms"), "hooks": list(hooks.values())},
    "result": {k: result.get(k) for k in ("subtype", "is_error", "num_turns",
                                         "permission_denials", "terminal_reason")},
    "stderr_empty": not err.strip(),
    "stderr_head": err.strip()[:300],
    "lines": lines,
}
side.cancel()
text = json.dumps(rec, indent=1, ensure_ascii=False)
raw_path = Path(S).parent / (Path(S).name + "-raw.json")
raw_path.write_text(text)
os.chmod(raw_path, 0o600)

# --- redact ------------------------------------------------------------------------
red = text
for real, shown in ((S, "<scratch>"), (CODE, "<repo>"), (sys.executable, "<python>"),
                    (fp, "<fingerprint>")) + (((REAL_HOME, "<home>"),) if REAL_HOME else ()):
    red = red.replace(real, shown)
red = re.sub(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", "<uuid>", red)
red = re.sub(r"\bmsg_[A-Za-z0-9]+", "<msg>", red)
red = re.sub(r"toolu_[A-Za-z0-9]+", "<toolu>", red)
red = re.sub(r"req_[A-Za-z0-9]+", "<req>", red)
red = re.sub(r"file-agent-[0-9a-f]{12}", "file-agent-<12 hex>", red)
red = re.sub(r"cc-socks(-\d+)?/\d+\.sock", "cc-socks/<pid>.sock", red)
left = [bad for bad in ("/home/", "sk-ant", "/run/user/", "credentials", "accountUuid",
                        "organization", "emailAddress") if bad in red]
emails = re.findall(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[a-z]{2,}", red)
if left or emails:
    print("NOT WRITTEN: left in the fixture:", left, len(emails), "email-like")
    raise SystemExit(5)
OUT.parent.mkdir(parents=True, exist_ok=True)
OUT.write_text(red + "\n")
print("written", OUT.name)
print("version", rec["cli_version"], "model", init.get("model"))
print("argv", json.dumps(argv)[:2000])
print("env added", sorted(added))
print("init keys", sorted(init.keys()))
for k in ("tools", "mcp_servers", "plugins", "agents", "skills", "slash_commands",
          "additional_directories", "output_style", "messaging_socket_path"):
    print("init", k, json.dumps(init.get(k))[:400])
print("sockets seen", len(seen_sockets))
print("markers said", said)
print("user hook runs", rec["user_settings_hook_runs"], "user mcp starts",
      rec["user_mcp_server_starts"])
print("init check", json.dumps(rec["init_check"]))
print("timing", json.dumps(rec["timing_ms"]))
print("result", json.dumps(rec["result"]))
print("stderr", rec["stderr_head"][:200])
print("reply", reply[:1500])
