"""What `agentvoice app list --page` and `app change` answer in a preview that
draws application agents from a file (PREVIEW_APPS) and not from folders: the
contract's own examples in tests/fixtures/app-agents/v2, or a case of
report-failures.json (FILE#CASE), or FILE#twenty, FILE#one, FILE#five (the five
agents as the approved mock-up has them, all well) and FILE#parts (one agent with
every part there is, and a part and a value nobody knows) and FILE#anyway (the five,
Visualizer with the switch that lets other agents ask it; PREVIEW_ANYWAY=shut as
long as that is not available).

    app_stub.py FILE STATE SHELL_JSON list
    app_stub.py FILE STATE SHELL_JSON change ID     (one JSON line on stdin)

A stand-in, not the engine: it saves values, asks a second time when a rule is
loosened, and knows an approval from the scratch shell.json. The
first call copies the file to STATE, and changes land there.
PREVIEW_HOLD=CASE draws the list of what waits from hold.json (or `new`, or `marks`,
one of nearly every kind on the agents of configs/crew3.json; first, lost,
burst, one; `files`, an approval of other files); `confirm` then empties it or, for an undo, hands back a value to
write. PREVIEW_HOLDANSWER: "refused" refuses that as stale; "save-refused",
"off" and "silent" are how a page's own save is answered when it is announced.
PREVIEW_APPCHANGE makes every change answer with that code (stale, locked...),
"silent" with nothing, and "moved" gives the agent other files while its
`start` runs."""
import copy
import json
import os
import sys
import time
from pathlib import Path

TOKEN = "c" * 32


def load(source: str) -> dict:
    path, _, case = source.partition("#")
    doc = json.loads(Path(path).read_text())
    if "cases" in doc:
        return doc["cases"][case]
    if case == "anyway":
        return anyway(doc)
    if case == "five":
        return five(doc)
    if case == "parts":
        return every_part(doc)
    if case == "one":
        doc["agents"] = doc["agents"][:1]
    if case == "twenty":
        first = doc["agents"]
        while len(doc["agents"]) < 20:
            a = copy.deepcopy(first[len(doc["agents"]) % 5])
            n = len(doc["agents"])
            a.update(id=f"helper-{n:02d}", name=f"Helper {n:02d}", wakePhrase=f"helper {chr(80 + n - 5) * 4}")
            doc["agents"].append(a)
    return doc


def five(doc: dict) -> dict:
    """The five agents of the mock-up, approved and running."""
    by = {a["id"]: a for a in doc["agents"]}
    doc["agents"] = [by[i] for i in ("file-agent", "watcher", "visualizer", "web-agent", "notes-helper")]
    given = {"file-agent": {"neverTouch": ["~/Documents/taxes", "~/Projects/old-client"],
                            "lookIn": ["~/Documents", "~/Projects", "~/Pictures"], "answers": 3},
             "web-agent": {"prefer": ["wiki.archlinux.org", "wiki.hypr.land"], "never": ["pinterest.com"]},
             "notes-helper": {"mayChange": ["future-development@0", "desktop-windows@1798300000"]}}
    for a in doc["agents"]:
        a.update(state="approved", why="", changed=[], approved=a["manifest"], approvedFingerprint=a["fingerprint"])
        a["granted"] = a["granted"] or {**by["file-agent"]["granted"], "level": "ask"}
        a["backend"].update(ok=True, focused=False, why="")
        good(a, 3, {**saved(a), **given.get(a["id"], {})})
        a["held"].update(state="enforced", why="", shared="enforced")
    now = int(time.time())
    by["file-agent"]["status"]["index"]["text"] = "48,210 files, last updated 2 minutes ago"
    by["visualizer"]["sources"]["screen"].append({"id": "HDMI-A-1", "label": "Bottom screen"})
    by["notes-helper"]["sources"]["mayChange"] += [
        {"id": "docker-mcp-gateway-plan@0", "label": "docker-mcp-gateway-plan", "note": "changed 3 weeks ago"},
        {"id": "crew-demo@0", "label": "crew-demo", "note": "changed last month"}]
    jobs = by["watcher"]["items"]["watches"]["list"]
    jobs[0]["since"], jobs[1]["since"] = now - 7800, now - 2100
    del jobs[2:]
    return doc


def every_part(doc: dict) -> dict:
    a = next(x for x in doc["agents"] if x["id"] == "file-agent")
    a.update(name="Every part", short="Has one of each")
    picture = os.environ.get("PREVIEW_PICTURE", "")
    page = {"page": 1, "agent": a["id"], "sections": [
        {"title": "Lists", "parts": [
            {"part": "path-list", "key": "neverTouch", "label": "Never touch", "rule": "paths.never", "default": []},
            {"part": "path-list", "key": "lookIn", "label": "Look in", "rule": "paths.only", "default": ["~"]},
            {"part": "text-list", "key": "sites", "label": "Sites", "add": "Add a site", "hint": "example.org", "default": []},
            {"part": "note-list", "key": "notes", "label": "May change", "rule": "notes.write", "default": []},
            {"part": "table", "key": "people", "label": "Who is who", "help": "It looks here first.", "default": [],
             "columns": [{"id": "name", "label": "Name"}, {"id": "mail", "label": "Mail"}]}]},
        {"title": "One of something", "parts": [
            {"part": "switch", "key": "on", "label": "On or off", "help": "One short line about it.", "default": True},
            {"part": "choice", "key": "depth", "label": "How far it looks", "rule": "files.contents", "default": "inside",
             "options": [{"id": "names", "label": "Names only"}, {"id": "inside", "label": "Names, then inside files"}]},
            {"part": "menu", "key": "recent", "label": "How recent", "default": "any", "options": [
                {"id": "any", "label": "Any time"}, {"id": "year", "label": "The past year"}, {"id": "week", "label": "The past week"}]},
            {"part": "menu", "key": "screen", "label": "Open it on", "from": "monitors", "default": "main", "needs": "on"},
            {"part": "slider", "key": "limit", "label": "Files it may open per search", "min": 1, "max": 20, "default": 5,
             "rule": "files.limit"},
            {"part": "number", "key": "most", "label": "Most pages it reads", "min": 1, "max": 500, "unit": "pages", "default": 40},
            {"part": "folder", "key": "saveTo", "label": "Save folder", "help": "The only place it may write.",
             "rule": "paths.write", "default": "~/Pictures/agent-visuals"},
            {"part": "text", "key": "tone", "label": "How it should sound", "hint": "such as short and dry", "default": ""}]},
        {"title": "When", "parts": [
            {"part": "time-range", "key": "quiet", "label": "Quiet from", "default": ["23:00", "07:00"]},
            {"part": "schedule", "key": "days", "label": "Tidy up", "default": {"days": ["mon", "thu"], "at": "09:00"}}]},
        {"title": "To look at", "parts": [
            {"part": "status", "key": "index", "label": "Up to date", "action": "Rebuild", "does": "index.rebuild"},
            {"part": "button", "key": "test", "label": "Check that it reaches you", "action": "Send a test", "does": "notify.test"},
            {"part": "info", "key": "told", "label": "It never sends anything by itself.", "help": "You always see it first."},
            {"part": "picture", "key": "newest", "label": "The newest one", "from": "last-file"},
            {"part": "dial", "key": "dial", "label": "How loud <b>it</b> is"},
            {"part": "choice", "key": "odd", "label": "A value from later", "default": "a",
             "options": [{"id": "a", "label": "One"}, {"id": "b", "label": "Two"}]}]}]}
    rules = [{"key": p["key"], "rule": p["rule"], "label": p["label"], "held": "enforced", "why": ""}
             for s in page["sections"] for p in s["parts"] if "rule" in p]
    a["settings"] = {"file": "settings.json", "page": page, "rules": rules, "warnings": []}
    a["choices"] = {"state": "ok", "why": "", "rev": 1, "misfit": [], "values": {
        **saved(a), "neverTouch": ["~/Documents/taxes"], "sites": ["wiki.archlinux.org"], "notes": ["crew-demo@0", "old-one@4"],
        "people": [["Theo", "theo@example.org"], ["Ana", ""]], "screen": "DP-9", "odd": {"level": 3}}}
    a["sources"] = {"screen": [{"id": "main", "label": "4K screen"}, {"id": "DP-5", "label": "Right screen"}],
                    "notes": [{"id": "crew-demo@0", "label": "crew-demo", "note": "changed last month"}]
                    + [{"id": f"note-{n}@{n}", "label": f"note-{n}", "note": "changed yesterday"} for n in range(1, 12)],
                    "newest": [{"id": picture, "label": Path(picture).name, "note": "2 minutes ago"}] if picture else []}
    a["status"] = {"index": {"label": "Still building", "text": "12,000 of about 49,000 files so far. It can miss files until this is done.",
                             "busy": True, "problem": ""}}
    a["limits"] = ["Here it opens files you point it at. It doesn't look round folders."]
    doc["agents"] = [a]
    return doc


WARNING = """Antigravity can't be held to everything the way Claude Code is. Agent Voice puts it in a closed box where it sees only its own folders and the ones you gave it, and that holds.

What does not hold: it can read your Google sign-in while it runs, and it can send what it reads out through Google. It chooses by itself what it asks you about.

An agent you link to it can make it do these things too."""


def anyway(doc: dict) -> dict:
    """The five agents, Visualizer on Antigravity as the person's own: the
    switch that lets other agents ask it is there, and off. SAMPLE words."""
    doc = five(doc)
    a = next(x for x in doc["agents"] if x["id"] == "visualizer")
    a["backend"].update(focused=True)
    a["held"].update(line="Held to its folders only", brief="It can read your Google sign-in, and what it reads could be sent out through Google.",
                     disclosure=WARNING)
    a["askAnyway"] = {"open": os.environ.get("PREVIEW_ANYWAY") != "shut", "on": False, "digest": "d" * 32, "why": ""}
    return doc


def looser(rule: str, was, now) -> bool:
    if rule == "paths.never":
        return bool(set(was) - set(now))
    if rule in ("paths.only", "notes.write"):
        return bool(set(now) - set(was))
    return {"files.limit": lambda: now > was, "files.contents": lambda: now == "inside" != was,
            "paths.write": lambda: not (now + "/").startswith(was + "/")}[rule]()


def approvals(shell: str) -> dict:
    try:
        doc = json.loads(Path(shell).read_text())
        found = [e for e in doc["bar"]["layout"]["right"] if e.get("id") == "duaneoca.agentvoice"][0]
        return {e["id"]: e for e in found.get("appAgentApprovals", [])}
    except (OSError, ValueError, KeyError, IndexError):
        return {}


def saved(a: dict) -> dict:
    parts = [p for s in a["settings"]["page"]["sections"] if "for" not in s for p in s["parts"]]
    return {p["key"]: p["default"] for p in parts if "default" in p}


def good(a: dict, rev: int, values: dict) -> None:
    a["choices"] = {"state": "ok", "why": "", "rev": rev, "values": values, "misfit": []}
    if a["backend"]["focused"] or not a["backend"]["ok"]:
        return
    for r in a["settings"]["rules"]:
        r.update(held="enforced", why="")
    if a["state"] != "approved":
        return
    a["held"].update(state="enforced", why="")
    a["ready"] = {"ok": True, "why": ""}


def change(doc: dict, agent_id: str, req: dict) -> dict:
    a = next(x for x in doc["agents"] if x["id"] == agent_id)
    forced = os.environ.get("PREVIEW_APPCHANGE", "")
    if forced == "moved":
        a["fingerprint"] = "d" * 32
        return {"ok": True, "rev": 1, "undo": None, "said": ""}
    if forced:
        return {"ok": False, "code": forced, "why": "It changed since this page read it. Look again, then change it."
                if forced == "stale" else f"Refused by the preview ({forced})."}
    if req["fingerprint"] != a["fingerprint"]:
        return {"ok": False, "code": "stale", "why": "It changed since this page read it. Look again, then change it."}
    again = {"fingerprint": a["fingerprint"]}
    op, rev = req["op"], a["choices"]["rev"]

    def loosens(why, rows):
        return {"ok": False, "code": "loosens", "why": why, "confirm": TOKEN, "loosens": rows}
    old = {"ok": False, "code": "stale", "why": "It changed since this page read it. Look again, then change it."}
    if op in ("set", "stop") and "item" in req:
        it = next((i for v in a["items"].values() for i in v["list"] if i["id"] == req["item"]), None)
        if it is None:
            return {"ok": False, "code": "no-item", "why": "That watch has ended."}
        if it["rev"] != req["rev"]:
            return old
    elif op == "set" and req["rev"] != rev:
        return old
    if op == "set" and "item" in req:
        it = next(i for v in a["items"].values() for i in v["list"] if i["id"] == req["item"])
        was = {k: it["values"][k] for k in req["values"]}
        it["values"].update(req["values"])
        it["rev"] += 1
        return {"ok": True, "rev": it["rev"], "said": "Saved.",
                "undo": {"op": "set", **again, "item": it["id"], "rev": it["rev"], "values": was}}
    if op == "set":
        values = a["choices"]["values"]
        was = {k: values.get(k) for k in req["values"]}
        shorter = [{"key": k, "label": r["label"], "was": was[k], "now": req["values"][k]}
                   for k in req["values"] for r in a["settings"]["rules"]
                   if r["key"] == k and looser(r["rule"], was[k], req["values"][k])]
        if shorter and req.get("confirm") != TOKEN:
            return loosens(f"This lets {a['name']} do more than it can now.", shorter)
        good(a, rev + 1, {**values, **req["values"]})
        return {"ok": True, "rev": rev + 1, "said": "Saved.",
                "undo": {"op": "set", **again, "rev": rev + 1, "values": was}}
    if op in ("reset", "start"):
        if op == "reset" and req.get("confirm") != TOKEN:
            return loosens(f"This throws away every choice you made for {a['name']}, its rules included.",
                           [{"key": r["key"], "label": r["label"], "was": None, "now": saved(a)[r["key"]]}
                            for r in a["settings"]["rules"]])
        if op == "start" and a["choices"]["state"] == "old" and req.get("confirm") != TOKEN:
            return loosens(f"This lets {a['name']} do more than it can now.",
                           [{"key": "folderMap", "label": "Keep your folder map current", "was": False, "now": None}])
        if a["settings"]:
            good(a, rev + 1, saved(a))
        return {"ok": True, "rev": rev + 1, "undo": None, "said": "Started again." if op == "reset" else ""}
    if op == "stop":
        for v in a["items"].values():
            v["list"] = [i for i in v["list"] if i["id"] != req["item"]]
        a.setdefault("_stopped", {})[it["id"]] = {**it, "rev": it["rev"] + 1}
        return {"ok": True, "rev": 0, "said": f"Stopped watching {it['label']}.",
                "undo": {"op": "restore", **again, "item": it["id"], "rev": it["rev"] + 1}}
    if op == "restore":
        it = a.get("_stopped", {}).get(req["item"])
        if it is None or it["rev"] != req["rev"]:
            return old
        del a["_stopped"][req["item"]]
        next(iter(a["items"].values()))["list"].append({**it, "rev": it["rev"] + 1})
        return {"ok": True, "rev": it["rev"] + 1, "undo": None, "said": f"Watching {it['label']} again."}
    return {"ok": True, "rev": 0, "undo": None, "said": "Rebuilding the index." if op == "do" else "Done."}


def marks(got: dict) -> dict:
    """One of nearly every kind, on the agents of configs/crew3.json: for the
    marks on the Agents pages and the Crew map."""
    rows = [("level:sora", "Permission level", "Ask first on Claude Code", "Trusted on Claude Code"),
            ("field:sora:projectDir", "Project folder", "none", "/"), ("field:sora:extraArgs", "Extra launch flags", "none", "--verbose"),
            ("field:sora:notesWrite", "Writes notes", "off", "on"), ("field:sora:collaboration", "Hands work on", "asks you first", "without asking"),
            ("field:sora:chatSearch", "Chat search", "its own", "every saved chat"), ("tool:sora:desktop", "Desktop tools", "off", "on"),
            ("link:sora>hazel", "Link to Hazel", "none", "ask"), ("link:main>sora", "Link to Sora", "ask", "ask, give work"),
            ("quarantine:hazel", "Quarantine", "held apart", "let out")]
    out = []
    for item, label, was, now in rows:
        kind, rest = item.split(":", 1)
        who = rest.split(":")[0].split(">")[0]
        out.append({"id": item, "digest": "d" * 32, "who": who, "name": {"main": "Theo"}.get(who, who.title()), "app": False, "stops": False,
                    "confirm": True, "kind": rest.split(":")[1] if kind == "field" else kind, "label": label, "was": was, "now": now,
                    "to": rest.split(">")[1] if kind == "link" else "", "toName": rest.split(">")[1].title() if kind == "link" else ""})
    out.append({"id": "app:visualizer", "digest": "d" * 32, "who": "visualizer", "name": "Visualizer", "app": True, "stops": False,
                "confirm": False, "kind": "app", "label": "Let my agents ask it anyway", "was": "off", "now": "on", "to": "", "toName": ""})
    return {**got, "changes": out}


def files(got: dict) -> dict:
    """One approved for other files than there are now, beside one whose
    ask-anyway switch waits and an ordinary level."""
    row = {"digest": "0" * 64, "app": False, "stops": False, "confirm": True, "to": "", "toName": ""}
    got["changes"] = [
        {**row, "id": "app:file-agent", "kind": "files", "who": "file-agent", "name": "File agent", "label": "Approval", "was": "",
         "now": "It is saved as approved for other files than the ones there now. Approve it again on its card, or put it back.", "app": True, "stops": True, "confirm": False},
        {**row, "id": "app:visualizer", "kind": "app", "who": "visualizer", "name": "Visualizer",
         "label": "Let my agents ask it anyway", "was": "off", "now": "on", "app": True, "confirm": False},
        {**row, "id": "level:sora", "kind": "level", "who": "sora", "name": "Sora", "label": "Permission level", "was": "Ask first", "now": "Trusted"}]
    return got


def waiting(state: str) -> dict:
    """The list of the case, less what was confirmed or undone since."""
    case = os.environ.get("PREVIEW_HOLD") or "none"
    here = Path(__file__).resolve().parents[2] / "tests/fixtures/app-agents/v2/hold.json"
    made = {"marks": marks, "files": files}
    got = made[case](json.loads(here.read_text())["burst"]) if case in made else \
        json.loads(here.read_text())[case]
    gone = Path(state + ".held")
    done = json.loads(gone.read_text()) if gone.exists() else []
    got["changes"] = [r for r in got["changes"] if r["id"] not in done]
    if done and not got["changes"]:
        got.update(state="ok", why="")
    return got


def confirm(state: str, req: dict) -> dict:
    answer = os.environ.get("PREVIEW_HOLDANSWER", "")
    if req["op"] == "about-to":
        if answer == "silent":
            time.sleep(30)
        return {"save-refused": {"ok": False, "code": "locked", "why": "The screen is locked, so nothing was changed."},
                "off": {"ok": False, "code": "off", "why": "Turn Agent Voice on first: it saves these settings."},
                }.get(answer, {"ok": True, "said": ""})
    if os.environ.get("PREVIEW_HOLDANSWER") == "refused":
        return {"ok": False, "code": "stale", "why": "It changed since this page read it. Look again, then confirm it."}
    gone = Path(state + ".held")
    done = json.loads(gone.read_text()) if gone.exists() else []
    gone.write_text(json.dumps(done + [g["id"] for g in req["grants"]]))
    return {"ok": True, "said": "Confirmed."} if req["op"] == "confirm" else \
        {"ok": True, "said": "Undone.", "write": {"mainTools": {}}}


def main() -> int:
    source, state, shell, verb = sys.argv[1:5]
    if verb == "held":
        print(json.dumps(waiting(state)))
        return 0
    if verb == "confirm":
        print(json.dumps(confirm(state, json.loads(sys.stdin.readline()))))
        return 0
    if not Path(state).exists():
        Path(state).write_text(json.dumps(load(source)))
    doc = json.loads(Path(state).read_text())
    if verb == "change":
        time.sleep(float(os.environ.get("PREVIEW_APPCHANGE_DELAY", "0")))
        if os.environ.get("PREVIEW_APPCHANGE") == "silent":
            sys.stdin.readline()
            return 1
        out = change(doc, sys.argv[5], json.loads(sys.stdin.readline()))
        Path(state).write_text(json.dumps(doc))
        print(json.dumps(out))
        return 0 if out["ok"] else 1
    doc["hold"] = waiting(state)
    held = approvals(shell)
    for a in doc["agents"]:
        e = held.get(a["id"])
        if a.get("askAnyway") and e:
            a["askAnyway"]["on"] = (e.get("askAnyway") or {}).get("digest") == a["askAnyway"]["digest"]
        if a["granted"] and e:                   # as the daemon would read the saved entry
            a["granted"].update(level="ask" if a["backend"]["focused"] else e["level"], listen=e.get("listen") is True)
            if e.get("model"):
                a["granted"]["model"] = e["model"]
        if a["state"] in ("unapproved", "changed") and held.get(a["id"], {}).get("fingerprint") == a["fingerprint"]:
            a.update(state="approved", why="", changed=[], approved=a["manifest"], approvedFingerprint=a["fingerprint"])
            a["ready"] = {"ok": a["backend"]["ok"] and a["choices"]["state"] in ("ok", "none"), "why": ""}
        rows = [r for r in doc["hold"]["changes"] if r["id"] == "app:" + a["id"]]
        if rows:
            why = "Waiting for you to confirm a change made outside this page"
            if not any(r["stops"] for r in rows):       # it runs, less what waits
                a["hold"] = {"state": "part", "digest": rows[0]["digest"], "level": "ask", "rules": [], "changes": []}
                continue
            a["hold"] = {"state": "held", "digest": rows[0]["digest"], "level": "ask", "rules": [], "changes": []}
            a.update(why=why, ready={"ok": False, "why": why})
    print(json.dumps(doc))
    return 0


sys.exit(main())
