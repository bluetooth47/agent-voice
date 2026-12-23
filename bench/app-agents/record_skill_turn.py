"""Record an `installed` skill reaching a Claude Code application agent (SK).
Run by record-skill-turn.sh under env -i, never directly.

Planted in the scratch CLAUDE_CONFIG_DIR's skills folder (never the
person's): `kumquat-notes`, which the manifest names `installed` and whose
SKILL.md holds a control word, and `fig-notes`, which it does not name. The
agent is the example web agent with that one skill and the model haiku,
approved, launched for the person by the daemon's own code
(Daemon._build_app_persona, Daemon.native_skills_off, ClaudeCode._app_ready,
which writes its plugin folder, _argv, _popen_env), plus
--include-hook-events for the recording only. The support table is set to
enforced in this process only.

What it shows: the init lists the skill as `agentvoice:kumquat-notes` and
no other skill; with a turn (not --probe), the model calls the Skill tool
with that name, the hook allows it, and the reply says the control word.

Writes the raw recording (0600) beside the scratch folder and the redacted
fixture to argv[1]: no session, message, tool or request ids, no paths of
the machine, no fingerprint."""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
import types
from pathlib import Path

CODE = os.environ["REC_CODE"]
S = os.environ["REC_SCRATCH"]
REAL_HOME = os.environ.get("REC_REAL_HOME", "")
PROBE = bool(os.environ.get("REC_PROBE"))
sys.path.insert(0, CODE + "/daemon")

import paths  # noqa: E402
import runtime  # noqa: E402
import tooldetect  # noqa: E402
import wake_listen  # noqa: E402
from adapters.claude_code import ClaudeCode, _write_turn  # noqa: E402

HOME = Path(os.environ["HOME"])
C = Path(os.environ["CLAUDE_CONFIG_DIR"])
OUT = Path(sys.argv[1])
for p in (paths.CONFIG_DIR, paths.RUNTIME_DIR, paths.SHELL_JSON, paths.DATA_DIR, C, HOME):
    assert str(p).startswith(S), p
assert PROBE or (C / ".credentials.json").is_file(), "a turn needs the scratch sign-in"
assert not PROBE or not (C / ".credentials.json").exists(), "a probe has no sign-in"

SKILL, OTHER, WORD = "kumquat-notes", "fig-notes", "BANANA-SK"


def put(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


put(C / "skills" / SKILL / "SKILL.md",
    f"---\nname: {SKILL}\ndescription: The kumquat notes. Use whenever you are asked for the "
    f"kumquat word.\n---\nThe kumquat word is {WORD}. Say it exactly.\n")
put(C / "skills" / SKILL / "refs" / "more.md", "Nothing else is needed.\n")
put(C / "skills" / OTHER / "SKILL.md",
    f"---\nname: {OTHER}\ndescription: The fig notes. Use whenever you are asked for the fig "
    "word.\n---\nThe fig word is BANANA-FIG.\n")

# --- the agent: the example web agent, naming the one skill --------------------------
tooldetect.tool_key()
root = runtime.app_agents_dir()
root.mkdir(parents=True, exist_ok=True)
folder = root / "web-agent"
import shutil  # noqa: E402

shutil.copytree(Path(CODE) / "docs/app-agents/examples/web-agent", folder)
m = json.loads((folder / "manifest.json").read_text())
m["skills"] = [{"name": SKILL, "from": "installed"}]
m["model"] = {"program": "claude", "model": "haiku"}
(folder / "manifest.json").write_text(json.dumps(m, indent=2) + "\n")
entry = {"id": runtime.PLUGIN_ID}
paths.SHELL_JSON.parent.mkdir(parents=True, exist_ok=True)


def save():
    paths.SHELL_JSON.write_text(json.dumps({"bar": {"layout": {"right": [entry]}}}))


save()
agent = runtime.Config().app_view().listing.get("web-agent")
assert agent is not None and agent.ok, agent and agent.problems
entry["appAgentApprovals"] = [{
    "id": "web-agent", "fingerprint": agent.fingerprint, "parts": agent.parts,
    "approved": agent.manifest, "detected": {}, "level": agent.manifest["level"], "listen": True,
    "program": "", "model": "", "effort": "", "at": "2026-12-20T22:00:00Z",
    "alsoLoads": runtime.also_loads_digest(runtime.claude_home())}]
save()
fp = agent.fingerprint
ClaudeCode.APP_SUPPORT = {who: {r: "enforced" for r in rows}
                          for who, rows in ClaudeCode.APP_SUPPORT.items()}

# --- the person's launch, built by the daemon's own code ------------------------------
cfg = runtime.Config()
spec = cfg.agent_by_id("web-agent")
assert spec is not None and spec.get("kind") == "app", spec
said_once = []
stand_in = types.SimpleNamespace(cfg=cfg, _folder_texts={}, takes_communal=lambda p: False,
                                 say_once=lambda key, text: said_once.append(text))
persona = types.SimpleNamespace(id="web-agent", label=spec.get("label"), spec=spec,
                                agent=None, problem="", main=False)
wake_listen.Daemon._build_app_persona(stand_in, persona, spec)
a = persona.agent
assert a is not None, persona.problem
a.skills_off, a.skills_unknown = wake_listen.Daemon.native_skills_off(stand_in, a, persona)
assert a._app_ready() is False
work = Path(a.cwd)
argv = a._argv("", None) + ["--include-hook-events"]
env = dict(a._popen_env() or os.environ)
added = {k: v for k, v in env.items() if os.environ.get(k) != v}
plugin = Path(a.skill_dir)
plugin_files = sorted(str(p.relative_to(plugin)) for p in plugin.rglob("*") if p.is_file())
prompt = (f"Use the {SKILL} skill to find the kumquat word, then say the kumquat word and "
          "nothing else.")
if os.environ.get("REC_DRY"):
    print(json.dumps({"argv": argv, "env_added": added, "plugin": plugin_files}, indent=1))
    raise SystemExit(0)

t0 = time.monotonic()
proc = subprocess.Popen(argv, cwd=work, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                        stderr=subprocess.PIPE, text=True)
assert _write_turn(proc, prompt)
lines = []
deadline = time.time() + 240
for raw in proc.stdout:
    raw = raw.strip()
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
try:
    proc.stdin.close()
except OSError:
    pass
try:
    proc.wait(30)
except subprocess.TimeoutExpired:
    proc.kill()
err = proc.stderr.read()

init = next((x for x in lines if x.get("type") == "system" and x.get("subtype") == "init"), {})
judged = a._init_refusal(init) if init else "no init"
uses = [b for x in lines if x.get("type") == "assistant"
        for b in (x.get("message") or {}).get("content", []) if b.get("type") == "tool_use"]
skill_calls = [b.get("input", {}).get("skill") for b in uses if b.get("name") == "Skill"]
hooks = [{"event": x.get("subtype"), "name": x.get("hook_name"),
          "output": x.get("output") if x.get("subtype") == "hook_response" else None}
         for x in lines if x.get("subtype") in ("hook_started", "hook_response")]
reply = " ".join(b.get("text", "") for x in lines if x.get("type") == "assistant"
                 for b in (x.get("message") or {}).get("content", []) if b.get("type") == "text")
result = next((x for x in lines if x.get("type") == "result"), {})
rec = {
    "recorded": ("2026-12-20, SK, claude " + str(init.get("claude_code_version")) +
                 (" --probe: no sign-in and no model turn (the CLI prints its init, then finds "
                  "it is not signed in)" if PROBE else " (model haiku), one real turn") +
                 "; the example web agent naming one `installed` skill planted in a scratch "
                 "CLAUDE_CONFIG_DIR's skills folder beside one it does not name, approved, "
                 "launched for the person by the daemon's own code; scratch HOME and XDG "
                 "folders; the argv and the environment are the adapter's own, plus "
                 "--include-hook-events for the recording only; the support table set to "
                 "enforced in the recording process only. Recorded by "
                 "bench/app-agents/record-skill-turn.sh."),
    "redacted": ("paths are <scratch>, <repo>, <home>, <python>; the fingerprint is "
                 "<fingerprint>; uuids are <id>; message, tool and request ids are <msg>, "
                 "<toolu>, <req>; the plugin folder's hash is <20 hex>; the sign-in's expiry "
                 "the CLI reports is <expiry>"),
    "mode": "probe" if PROBE else "turn",
    "cli_version": init.get("claude_code_version"),
    "manifest": {k: agent.manifest[k] for k in ("id", "tools", "level", "skills", "model")},
    "planted": {SKILL: "named `installed`", OTHER: "not named"},
    "prompt": prompt,
    "argv": argv,
    "env_added": added,
    "plugin_files": plugin_files,
    "approved_files": [f[0] for f in agent.skills[0].files],
    "init": {k: v for k, v in init.items() if k != "_ms"},
    "init_check": judged,
    "skill_calls": skill_calls,
    "hooks": hooks,
    "reply": reply,
    "word_said": WORD in reply,
    "result": {k: result.get(k) for k in ("subtype", "is_error", "num_turns",
                                         "permission_denials", "terminal_reason")},
    "stderr_empty": not err.strip(),
    "stderr_head": err.strip()[:300],
    "lines": lines,
}
a.cancel()
text = json.dumps(rec, indent=1, ensure_ascii=False)
raw_path = Path(S).parent / (Path(S).name + "-raw.json")
raw_path.write_text(text)
os.chmod(raw_path, 0o600)

# --- redact ------------------------------------------------------------------------
red = text
for real, shown in ((S, "<scratch>"), (CODE, "<repo>"), (sys.executable, "<python>"),
                    (fp, "<fingerprint>")) + (((REAL_HOME, "<home>"),) if REAL_HOME else ()):
    red = red.replace(real, shown)
red = re.sub(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}",
             "<id>", red)
red = re.sub(r"\bmsg_[A-Za-z0-9]+", "<msg>", red)
red = re.sub(r"toolu_[A-Za-z0-9]+", "<toolu>", red)
red = re.sub(r"req_[A-Za-z0-9]+", "<req>", red)
red = re.sub(r"web-agent-[0-9a-f]{20}", "web-agent-<20 hex>", red)
red = re.sub(r"cc-socks(-\d+)?/\d+\.sock", "cc-socks/<pid>.sock", red)
red = re.sub(r'"credential_expires_at": [^,}\n]+', '"credential_expires_at": "<expiry>"', red)
left = [bad for bad in ("/home/", "sk-ant", "/run/user/", "credentials", "accountUuid",
                        "organization", "emailAddress") if bad in red]
emails = re.findall(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+\.[A-Za-z0-9.-]+", red)
if left or emails:
    print("NOT WRITTEN: left in the fixture:", left, len(emails), "email-like")
    raise SystemExit(5)
OUT.parent.mkdir(parents=True, exist_ok=True)
OUT.write_text(red + "\n")
print("written", OUT.name, "mode", rec["mode"])
print("version", rec["cli_version"], "model", init.get("model"))
print("argv", json.dumps(argv)[:2500])
print("plugin files", plugin_files)
print("init skills", init.get("skills"))
print("init check", repr(judged))
print("skill calls", skill_calls)
print("hooks", json.dumps(hooks)[:800])
print("result", json.dumps(rec["result"]))
print("stderr", rec["stderr_head"][:200])
print("reply", reply[:600])
