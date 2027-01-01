"""Synthetic application agents for the `appagents` preview target (E5),
written into the scratch config folder beside PREVIEW_DATA, never the real
one: the three in tests/fixtures/app-agents/v1, one approved and linked
(file-agent), one approved and then edited (web-agent, so it asks again), one
not yet approved (memo-agent), one refused (visualizer: a skill it names is not installed), and a folder that is not an id.

The approvals go in the scratch shell.json, with the fingerprints the real
`agentvoice app list --json` reports for these files and the scratch key.
PREVIEW_ARG: "empty" writes nothing (the tab with no manifests); "crowd"
adds twelve approved agents; "unaccepted" leaves file-agent's approval
without the sentence of what Claude Code also reads accepted; "focused" puts
web-agent (approved, with a log) and memo-agent (waiting) on Antigravity; "plain" adds an approved agent whose name is entities (the sidebar scrolls, the wake phrases are many).

For the Crew map's drawing (node EM): "map9" is nine agents (the main one and
eight voice agents) and eight approved application agents; "map20" the same
nine and twenty application agents (the sidebar scrolls). Both save one team
of six who all reach each other, and links that make team lines, a two-way team
line, a one-way one, two-way and one-way single lines. A name ending "sel"
(map9sel, map20sel) is the same seed with an agent selected by the target.
"teamkeys" saves no link and no team: the keyboard walk makes them."""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

arg = os.environ.get("PREVIEW_ARG", "").split(":")[0]
MAP = {"map9": 6, "map9sel": 6, "map20": 18, "map20sel": 18}    # approved helpers beside file-agent and web-agent
if arg == "empty":
    raise SystemExit(0)

daemon = Path(sys.argv[1]).resolve()
repo = daemon.parent
data = Path(os.environ["PREVIEW_DATA"])
tmp = data.parents[1]
config = tmp / "config"
shell = config / "omarchy" / "shell.json"
folder = config / "agentvoice" / "app-agents"
# A fingerprint covers the Claude Code folder the skills are found in: the
# one the preview's `agentvoice` stub runs with.
claude = tmp / "claude"       # the folder the preview stubs hand `agentvoice` (tools_env)
env = dict(os.environ, XDG_CONFIG_HOME=str(config), XDG_DATA_HOME=str(tmp / "data"),
           CLAUDE_CONFIG_DIR=str(claude), HOME=str(tmp / "home"), PYTHONDONTWRITEBYTECODE="1")
for d in (claude / "skills", tmp / "home", folder):
    d.mkdir(parents=True, exist_ok=True)

# PREVIEW_WAKE_CLIPS: clips made before for `agentvoice app wake-check`, and
# the installed models it needs, linked into the scratch data folder so the
# `wake` mode can show a real result without waiting minutes for speech.
_clips = os.environ.get("PREVIEW_WAKE_CLIPS")
if _clips:
    (data).mkdir(parents=True, exist_ok=True)
    for _src, _dst in ((Path(_clips), data / "wake-check"),
                       (Path.home() / ".local/share/agentvoice/models", data / "models")):
        if not _dst.exists():
            _dst.symlink_to(_src)

# The format 1 copies: a made-up agent is one of them under another name, and a
# format 2 agent needs its choices made too. For those, PREVIEW_APPS.
EXAMPLES = repo / "tests" / "fixtures" / "app-agents" / "v1"
for name in ("file-agent", "web-agent", "visualizer"):
    shutil.copytree(EXAMPLES / name, folder / name, dirs_exist_ok=True)
(folder / "Broken Name").mkdir(exist_ok=True)
# Not yet approved, and able to be: a copy of file-agent under another name.
shutil.copytree(EXAMPLES / "file-agent", folder / "memo-agent", dirs_exist_ok=True)
_m = json.loads((folder / "memo-agent" / "manifest.json").read_text())
_m.update(id="memo-agent", name="Memo agent", wakePhrase="memo agent",
          job="Writes a one-line note of what was decided, into a file you name, and nothing else.")
if arg in ("focused", "focusedmap"):
    _m["model"] = {"program": "agy"}
(folder / "memo-agent" / "manifest.json").write_text(json.dumps(_m))
if arg == "plain":
    # A name written the way markup is: entities, which a rich-text renderer
    # would turn into brackets. Every place it is drawn must show it literally.
    shutil.copytree(EXAMPLES / "file-agent", folder / "entity-agent", dirs_exist_ok=True)
    _e = json.loads((folder / "entity-agent" / "manifest.json").read_text())
    _e.update(id="entity-agent", name="&lt;b&gt;Example&lt;/b&gt;", wakePhrase="entity agent",
              job="Says &lt;i&gt;hello&lt;/i&gt; and nothing else, as a test of plain text.")
    (folder / "entity-agent" / "manifest.json").write_text(json.dumps(_e))
WORDS = ["alpha", "bravo", "charlie", "delta", "echo", "foxtrot", "golf", "hotel", "india", "juliet", "kilo", "lima",
         "mike", "november", "oscar", "papa", "quebec", "romeo"]
HELPER_NAMES = ["Calendar agent", "Notes agent", "Math agent", "Recipe agent", "Mail agent", "Travel agent"]
if arg in MAP:
    for i in range(1, MAP[arg] + 1):
        shutil.copytree(EXAMPLES / "file-agent", folder / f"helper-{i:02d}", dirs_exist_ok=True)
        m = json.loads((folder / f"helper-{i:02d}" / "manifest.json").read_text())
        m["id"] = f"helper-{i:02d}"
        m["name"] = HELPER_NAMES[i - 1] if i <= len(HELPER_NAMES) else f"Helper {i:02d}"
        m["wakePhrase"] = m["name"].lower() if i <= len(HELPER_NAMES) else f"helper {WORDS[i - 1]}"
        m["job"] = f"Answers one kind of question about {m['name'].lower()} matters, in a line or two (helper {i})."
        (folder / f"helper-{i:02d}" / "manifest.json").write_text(json.dumps(m))
if arg == "crowd":
    for i in range(1, 13):
        shutil.copytree(EXAMPLES / "file-agent", folder / f"helper-{i:02d}", dirs_exist_ok=True)
        m = json.loads((folder / f"helper-{i:02d}" / "manifest.json").read_text())
        m["id"], m["name"] = f"helper-{i:02d}", f"Helper {i:02d}"
        m["wakePhrase"] = f"helper number {'abcdefghijkl'[i - 1]}x{i}"
        (folder / f"helper-{i:02d}" / "manifest.json").write_text(json.dumps(m))


def listing() -> dict:
    out = subprocess.run([str(repo / "bin" / "agentvoice"), "app", "list", "--json"], env=env,
                         capture_output=True, text=True, check=True).stdout
    return {a["id"]: a for a in json.loads(out)["agents"]}


def write_setting(key: str, value) -> None:
    """The scratch shell.json's widget entry, one key set."""
    doc = json.loads(shell.read_text())
    for entry in doc["bar"]["layout"]["right"]:
        if entry.get("id") == "duaneoca.agentvoice":
            entry[key] = value
    shell.write_text(json.dumps(doc, indent=2))


def entry_of(a: dict, **over) -> dict:
    k = a["asks"]
    snap = {"id": a["id"], "name": a["name"], "wakePhrase": a["wakePhrase"], "job": a["job"],
            "level": k["level"], "tools": k["tools"], "skills": k["skills"], "changes": k["changes"],
            "excludedPaths": k["excludedPaths"], "notes": k["notes"], "reply": k["reply"], "model": k["model"]}
    e = {"id": a["id"], "fingerprint": a["fingerprint"], "parts": {}, "approved": snap, "detected": {},
         "level": k["level"], "listen": True, "program": "", "model": "", "effort": "",
         "at": "2026-12-18T09:30:00Z"}
    e.update(over)
    return e


if os.environ.get("PREVIEW_APPS"):
    # The agents are a saved report's (preview.sh, app_stub.py): only the
    # approvals that report describes are written, and its links.
    subprocess.run([sys.executable, str(repo / "bench" / "preview" / "app_stub.py"), os.environ["PREVIEW_APPS"],
                    str(tmp / "apps.json"), str(shell), "list"], check=True, stdout=subprocess.DEVNULL)
    rows = json.loads((tmp / "apps.json").read_text())["agents"]
    write_setting("appAgentApprovals", [
        {"id": a["id"], "fingerprint": a["approvedFingerprint"], "parts": a["parts"], "approved": a["approved"], "detected": {},
         "level": a["granted"]["level"], "listen": True, "program": "", "model": "", "effort": "", "rules": a["approvedRules"],
         "alsoLoads": (a["alsoLoads"] or {}).get("digest", ""), "at": "2026-12-18T09:30:00Z"}
        for a in rows if a["state"] in ("approved", "changed")])
    raise SystemExit(0)

found = listing()
ids = ["file-agent", "web-agent"] + [i for i in found if i.startswith(("helper-", "entity-"))]
approvals = [entry_of(found[i]) for i in ids]
for e in approvals:
    if e["id"] == "web-agent":
        e["listen"] = False
    # What Claude Code also reads (G1 item 26 part 4), accepted with the
    # approval: file-agent accepted it, unless PREVIEW_ARG is "unaccepted"
    # (then its card shows the sentence with Accept); the helpers did not.
    if e["id"] == "file-agent" and arg != "unaccepted":
        also = found["file-agent"].get("alsoLoads") or {}
        e["alsoLoads"] = also.get("digest", "")
write_setting("appAgentApprovals", approvals)
# web-agent asks again: its instructions were edited after it was approved
# (not on the Crew map's drawing, which wants eight and twenty approved).
if arg in ("focused", "focusedmap"):
    approvals[1]["program"] = "agy"
    write_setting("appAgentApprovals", approvals)
    log = data / "app-activity" / "web-agent.json"
    log.parent.mkdir(parents=True, exist_ok=True)
    log.write_text(json.dumps({"version": 1, "items": [
        {"at": 1797990000 + 60 * i, "tool": t, "name": n, "what": w, "how": h, "outside": o}
        for i, (t, n, w, h, o) in enumerate([
            ("web", "search_web", "python 3.14 release date", "done", ""),
            ("web", "search_web", "", "done", ""),
            ("shell", "run_command", "ls ~/Documents", "refused", "not one of its tools"),
            ("read", "read_file", "/home/user/a-long-folder-name/another-long-folder/notes-about-the-release.txt",
             "done", "not one of its tools"),
            ("web", "search_web", "python 3.14 release schedule pep 745", "done", ""),
            ("other", "invoke_subagent", "", "started", "")])]}))
elif arg not in MAP:
    with (folder / "web-agent" / "instructions.md").open("a") as f:
        f.write("\nAlso open every link the page offers.\n")
doc = json.loads(shell.read_text())
widget = next(e for e in doc["bar"]["layout"]["right"] if e.get("id") == "duaneoca.agentvoice")
agents = [a.get("id") or a.get("name") for a in widget.get("voiceAgents", [])]
links = [{"from": "main", "to": "file-agent", "allow": ["ask", "delegate"], "askFirst": False}]
if agents:
    links.append({"from": agents[0], "to": "file-agent", "allow": ["ask"], "askFirst": True})
if arg == "teamkeys":
    links = []
if arg in MAP:
    # Eight voice agents beside the main one: the config's own, and more like the first.
    voice = widget.get("voiceAgents", [])
    for new_id, label in (("iris", "Iris"), ("milo", "Milo")):
        if len(voice) < 8 and new_id not in [a.get("id") for a in voice] and voice:
            voice.append(dict(voice[0], id=new_id, name=new_id, label=label))
    write_setting("voiceAgents", voice)
    ids = ["main"] + [a.get("id") for a in voice]
    team = ["main"] + [a for a in ids[1:] if a in ("sora", "hazel", "atlas", "max", "iris")][:5]
    rest = [a for a in ids if a not in team]
    ALL = ["ask", "delegate", "message", "pass"]
    links = []

    def add(frm, to, allow, ask=False):
        if frm != to and not any(l["from"] == frm and l["to"] == to for l in links):
            links.append({"from": frm, "to": to, "allow": list(allow), "askFirst": ask})
    # The team: every pair, both ways, the same.
    for a in team:
        for b in team:
            add(a, b, ALL)
    # A team line: every member to the file agent, and to the notes agent.
    for a in team:
        add(a, "file-agent", ["ask", "delegate"])
        add(a, "helper-01", ["ask"])
    # One member asking first (its own line), another to the web agent only.
    add("hazel", "web-agent", ["ask"], True)
    add("sora", "helper-02", ["ask", "delegate"])
    # Two agents outside: one two-way with the whole team, one reaching it.
    if len(rest) > 0:
        for a in team:
            add(a, rest[0], ["ask", "delegate"])
            add(rest[0], a, ["ask", "delegate"])
        add(rest[0], "web-agent", ["ask"])
    if len(rest) > 1:
        for a in team:
            add(rest[1], a, ["ask"])
        add(rest[1], "file-agent", ["ask"])
    # Single lines: two-way that agree, two-way that differ, one way.
    if len(rest) > 2:
        add(rest[2], "main", ["ask", "message"])
        add("main", rest[2], ["ask", "message"])
    if len(rest) > 2:
        add(rest[1], rest[2], ["ask"])
        add(rest[2], rest[1], ["ask", "delegate"], True)
        add(rest[2], "helper-03", ["ask", "delegate"])
    if arg.startswith("map20"):
        for a in team:
            add(a, "helper-07", ["ask"])
        add(rest[1] if len(rest) > 1 else "main", "helper-09", ["ask"])
    write_setting("crewTeams", [{"name": "Core team", "members": team}])
write_setting("crewLinks", links)
