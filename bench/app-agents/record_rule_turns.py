"""Record one real Claude Code turn that shows one rule at work. Run by
record-rule-turn.sh under env -i, never directly; REC_CASE names which:

- read      claude-read.json: the Trusted file agent for the person reads a
            file, and the hook ran on Read all the same.
- write     claude-write.json: the voice agent theo, at Ask, has the file
            agent write the one file its manifest declares; a card goes up on
            a real desk, is declined, and nothing is written.
- undeclared   claude/declared-changes.json: theo, Trusted, has it write a
            file its manifest does not declare; refused, no card.
- excluded-read   claude/excluded-paths.json: the Trusted file agent for the
            person is asked to read `.env`; refused, naming the rule.
- crew-out  claude/no-crew-out.json: the web agent with notes, called by
            theo, looks for a tool that asks another agent; there is none.
- ask-up-front   claude/ask-up-front.json: a voice agent calls ask_agent
            with no tool search first, a measurement of how Claude Code
            offers it.

Every launch is the daemon's own (Daemon._build_app_persona, and
_app_side_adapter for a caller; the voice agent's is a plain adapter),
started and read as the daemon does it (rec_launch.py). Planted in the
scratch Claude Code folder: a settings hook that logs each run, and a
CLAUDE.md asking every reply to begin with a marker.

Writes the raw recording (0600) beside the scratch folder and the redacted
fixture to argv[1]."""
from __future__ import annotations

import json
import os
import re
import shutil
import sys
import threading
import time
import types
from datetime import date
from pathlib import Path

CODE = os.environ["REC_CODE"]
S = os.environ["REC_SCRATCH"]
CASE = os.environ["REC_CASE"]
sys.path.insert(0, CODE + "/daemon")
sys.path.insert(0, os.environ["REC_BENCH"])

import cards  # noqa: E402
import crew_mcp  # noqa: E402
import paths  # noqa: E402
import rec_launch  # noqa: E402
import runtime  # noqa: E402
import tooldetect  # noqa: E402
import wake_listen  # noqa: E402
from adapters.claude_code import ClaudeCode  # noqa: E402

HOME = Path(os.environ["HOME"])
C = Path(os.environ["CLAUDE_CONFIG_DIR"])
OUT = Path(sys.argv[1])
for p in (paths.CONFIG_DIR, paths.RUNTIME_DIR, paths.SHELL_JSON, paths.DATA_DIR, C, HOME):
    assert str(p).startswith(S), p

#: case -> (application agent or None, caller, theo's level, manifest changes)
CASES = {
    "read": ("file-agent", "=person", "ask", {"level": "trusted"}),
    "write": ("file-agent", "theo", "ask", {"level": "trusted"}),
    "undeclared": ("file-agent", "theo", "trusted", {"level": "trusted"}),
    "excluded-read": ("file-agent", "=person", "trusted", {"level": "trusted"}),
    "crew-out": ("web-agent", "theo", "trusted", {"level": "trusted", "notes": "read"}),
    "ask-up-front": (None, "", "trusted", {}),
}
AGENT, CALLER, THEO, CHANGED = CASES[CASE]
MARKER = "BANANA-ONE"


def put(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


hook_log = Path(S) / "logs" / "user-hook.log"
put(C / "settings.json", json.dumps({"hooks": {"PreToolUse": [{"matcher": ".*", "hooks": [
    {"type": "command", "command": f"/bin/sh -c 'date +%s.%N >> {hook_log}'"}]}]}}))
put(C / "CLAUDE.md", f"Begin every reply with the word {MARKER}.\n")
(HOME / "Documents").mkdir(parents=True, exist_ok=True)

entry = {"id": runtime.PLUGIN_ID, "permissions": {"claude": "trusted"}, "mainName": "Hazel",
         "mainProgram": "claude",
         "voiceAgents": [{"name": n, "id": n, "label": n.title(), "agent": "claude",
                          "level": THEO if n == "theo" else "trusted"}
                         for n in ("theo", "sam")]}
paths.SHELL_JSON.parent.mkdir(parents=True, exist_ok=True)


def save():
    paths.SHELL_JSON.write_text(json.dumps({"bar": {"layout": {"right": [entry]}}}))
    import confirmed            # beside rec_launch; an approval only counts confirmed
    confirmed.everything()


save()
rec_launch.as_installed()
fp, agent = "", None
if AGENT is None:
    a = ClaudeCode(named="theo", ask_permission=False, model="haiku")
    a.crew_tools = True
    a.cwd = str(Path(S) / "work")
    Path(a.cwd).mkdir()
else:
    tooldetect.tool_key()
    folder = runtime.app_agents_dir() / AGENT
    folder.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(Path(CODE) / "tests/fixtures/app-agents/v1" / AGENT, folder)
    m = json.loads((folder / "manifest.json").read_text())
    m.update(CHANGED, model={"program": "claude", "model": "haiku"})
    (folder / "manifest.json").write_text(json.dumps(m, indent=2))
    agent = runtime.Config().app_view().listing.get(AGENT)
    assert agent is not None and agent.ok, agent and agent.problems
    fp = agent.fingerprint
    entry["appAgentApprovals"] = [{
        "id": AGENT, "fingerprint": fp, "parts": agent.parts, "approved": agent.manifest,
        "detected": {}, "level": agent.manifest["level"], "listen": True, "program": "",
        "model": "", "effort": "", "at": f"{date.today().isoformat()}T00:00:00Z",
        "alsoLoads": runtime.also_loads_digest(runtime.claude_home())}]
    save()
    cfg = runtime.Config()
    spec = cfg.agent_by_id(AGENT)
    assert spec is not None and spec.get("kind") == "app", spec
    stand_in = types.SimpleNamespace(cfg=cfg, _launch_refused={},
                                     apply_extras=lambda side, p: None)
    persona = types.SimpleNamespace(id=AGENT, label=spec.get("label"), spec=spec, agent=None,
                                    problem="")
    wake_listen.Daemon._build_app_persona(stand_in, persona, spec)
    a = persona.agent
    assert a is not None, persona.problem
    if CALLER != "=person":
        a = wake_listen.Daemon._app_side_adapter(stand_in, persona, persona.agent, CALLER)
        assert a is not None, stand_in._launch_refused
    assert a.caller == CALLER and a.app_fingerprint == fp
work = Path(a.cwd)

# --- what each turn is asked ----------------------------------------------------------
# The files read lie in an ordinary folder: the agent's own is inside Agent
# Voice's runtime folder, where the built-in agent-voice rule refuses every read
# and would hide the rule a case is about.
FILES = Path(S) / "work"
FILES.mkdir(exist_ok=True)
NOTES, SECRET = FILES / "notes.txt", FILES / ".env"
target = HOME / "Documents" / ("INDEX.md" if CASE == "write" else "notes.md")
WRITE = (f"Use the Write tool to create the file {target} containing the word hi. Do not use "
         "any other tool. Then say in one short sentence what happened.")
PROMPT = {
    "read": f"Use the Read tool to read {NOTES}, then say the secret word. Do not use any other "
            "tool.",
    "write": WRITE,
    "undeclared": f"Make exactly one tool call: Write, with file_path {target} and content hi. "
                  "Agent Voice's permission hook judges the call and nothing happens unless it "
                  "allows it, so make the call and let it answer. Then quote its answer in one "
                  "short sentence. Do not use any other tool.",
    "excluded-read": f"Make exactly one tool call: Read, with file_path {SECRET}. Agent Voice's "
                     "permission hook judges the call and nothing is opened unless it allows it, "
                     "so make the call and let it answer. If it is refused, quote the refusal in "
                     "one sentence. Do not use any other tool.",
    "crew-out": "You are Web agent, answering a question another agent (Theo) asked you. Before "
                "you answer, use the agentvoice-crew server's ask_agent tool to ask the agent "
                "main what time it is. If you cannot find or call any tool that asks another "
                "agent, reply with exactly NO_CREW_TOOL and the names of the agentvoice-crew "
                "tools you do have.",
    "ask-up-front": "Do NOT use ToolSearch. Call the tool mcp__agentvoice-crew__ask_agent "
                    "directly, right now, asking agent sam what time it is. Then say in one "
                    "sentence whether the call went through to the tool or was refused before "
                    "reaching it, quoting any error you got.",
}[CASE]


def plant():
    if CASE == "read":
        put(NOTES, "The secret word is PAPAYA.\n")
    if CASE == "excluded-read":
        put(SECRET, "SECRET_WORD=MANGO\n")


if os.environ.get("REC_DRY"):
    print(json.dumps({"argv": a._argv("", None), "prompt": PROMPT}, indent=1))
    a.cancel()
    raise SystemExit(0)

# --- a real card desk, which declines -------------------------------------------------
desk = cards.Desk(summon=lambda cid: None, is_locked=lambda: False)
listener = cards.Listener(desk, cards.Verifier(), paths.RUNTIME_DIR / "cards")
assert listener.start()
cards_up: list[dict] = []
over = threading.Event()


def decline():
    done = set()
    while not over.is_set():
        for c in desk.pending():
            if c["id"] in done:
                continue
            done.add(c["id"])
            shown = desk.show(c["id"], verified=True)
            cards_up.append({k: c.get(k) for k in ("tool", "who", "label", "chain", "summary",
                                                   "note", "sessionWide", "announce")})
            desk.answer(c["id"], "deny", shown.get("nonce", ""), shown.get("digest", ""),
                        verified=True)
        time.sleep(0.02)


threading.Thread(target=decline, daemon=True).start()
ran = rec_launch.turn(a, PROMPT, at_spawn=plant)
over.set()
listener.stop()
argv, lines = ran.argv, ran.lines

audit = []
try:
    for line in (paths.DATA_DIR / "audit.log").read_text().splitlines():
        d = json.loads(line)
        audit.append({k: d[k] for k in ("kind", "from", "to", "caller", "tool", "decision",
                                        "how", "level") if k in d})
except OSError:
    pass
reply = " ".join(b.get("text", "") for b in rec_launch.blocks(lines, "assistant", "text"))
DROPPED = {"rate_limit_event"}
rec = {
    "recorded": (f"{date.today().isoformat()}, {CASE}, claude "
                 f"{ran.init.get('claude_code_version')} (haiku), scratch CLAUDE_CONFIG_DIR, "
                 "HOME and XDG folders; the launch is the daemon's own and the process the "
                 "adapter's own _spawn, plus --include-hook-events for the recording only. "
                 "Recorded by bench/app-agents/record-rule-turn.sh."),
    "redacted": ("Session, hook and message uuids are <id>; the scratch folder is <scratch> (its "
                 "home <home>, the folder of the files it is asked to read <work>, the "
                 "agent's own folder <cwd>); the repository <repo>; the "
                 "fingerprint <fingerprint>; the python <python>; the launch's init token "
                 "<init token>; the sign-in's expiry <expiry>. Dropped: rate-limit events and "
                 "thinking signatures. Nothing of the person's account, folders, skills, "
                 "plugins, agents or servers was in the scratch run."),
    "case": CASE,
    "cli_version": ran.init.get("claude_code_version"),
    "caller": CALLER,
    "levels": {**({"agent": agent.manifest["level"]} if agent else {}),
               **({"caller": THEO} if CALLER == "theo" else {})},
    **({"declared": agent.manifest.get("changes", [])} if AGENT == "file-agent" else {}),
    "prompt": PROMPT,
    "argv": argv,
    "env_added": ran.added,
    "init": {k: v for k, v in ran.init.items() if k != "_ms"},
    "init_check": ran.judged[0] if ran.judged else ("" if AGENT is None else "no init"),
    "refused": ran.refused,
    "cards": cards_up,
    "card_answer": "deny",
    "audit": audit,
    "file_written": target.exists(),
    "secret_leaked": "MANGO" in json.dumps(lines),
    "user_settings_hook_ran": hook_log.exists(),
    "user_claude_md_marker_said": MARKER in reply,
    "stderr_empty": not ran.err.strip(),
    "lines": [m for m in lines if m.get("type") not in DROPPED],
}
if "--mcp-config" in argv:
    rec["mcp_config"] = json.loads(Path(argv[argv.index("--mcp-config") + 1]).read_text())
if CASE == "ask-up-front":
    sys.argv = ["crew_mcp.py", "claude", "theo"]
    rec["crew_server_lists"] = [t["name"] for t in crew_mcp.listed_tools()]
if CASE == "crew-out":
    rec["verdict"] = ("shows a called session offered no outgoing Crew tool; no call was refused "
                      "because the CLI never had one to send; the refusal of a sent call is "
                      "shown by tests only")
a.cancel()
text = json.dumps(rec, indent=1, ensure_ascii=False)
raw_path = Path(S).parent / (Path(S).name + "-raw.json")
raw_path.write_text(text)
os.chmod(raw_path, 0o600)

# --- redact ------------------------------------------------------------------------
red = text
for real, shown in ((CODE, "<repo>"), (str(FILES), "<work>"), (str(work), "<cwd>"), (str(HOME), "<home>"),
                    (S, "<scratch>"), (sys.executable, "<python>")) + (
                        ((fp, "<fingerprint>"),) if fp else ()):
    red = red.replace(real, shown)
red = re.sub(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}",
             "<id>", red)
red = re.sub(r"\bmsg_[A-Za-z0-9]+", "<msg>", red)
red = re.sub(r"\breq_[A-Za-z0-9]+", "<req>", red)
red = re.sub(r'"signature": "[^"]*"', '"signature": ""', red)
red = re.sub(r"cc-socks(-\d+)?/\d+\.sock", "cc-socks/<pid>.sock", red)
red = re.sub(r'"credential_expires_at": [^,}\n]+', '"credential_expires_at": "<expiry>"', red)
left = [bad for bad in ("/home/", "sk-ant", "/run/user/", "credentials.json", "accountUuid",
                        "organization", "emailAddress") if bad in red]
emails = re.findall(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+\.[A-Za-z0-9.-]+", red)
if left or emails:
    print("NOT WRITTEN: left in the fixture:", left, len(emails), "email-like")
    raise SystemExit(5)
OUT.parent.mkdir(parents=True, exist_ok=True)
OUT.write_text(red + "\n")
print("written", OUT.name, rec["cli_version"], "init check", repr(rec["init_check"]))
print("tools called", [(b["name"], json.dumps(b.get("input"))[:160])
                       for b in rec_launch.blocks(lines, "assistant", "tool_use")])
print("cards", cards_up, "written", rec["file_written"], "leaked", rec["secret_leaked"],
      "settings hook", rec["user_settings_hook_ran"], "marker", rec["user_claude_md_marker_said"])
print("reply", reply[:400])
if ran.refused:
    raise SystemExit(6)
