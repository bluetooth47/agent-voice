"""What `agentvoice app list --page` and `app change` answer in a preview that
draws application agents from a file (PREVIEW_APPS) and not from folders: the
contract's own examples in tests/fixtures/app-agents/v2, or a case of
report-failures.json (FILE#CASE), or FILE#twenty and FILE#one.

    app_stub.py FILE STATE SHELL_JSON list
    app_stub.py FILE STATE SHELL_JSON change ID     (one JSON line on stdin)

A stand-in, not the engine: it saves values, asks a second time when a rule's
list gets shorter, and knows an approval from the scratch shell.json. The
first call copies the file to STATE, and changes land there.
PREVIEW_HOLD=CASE draws the list of what waits from hold.json (first, lost,
burst, one); `confirm` then empties it or, for an undo, hands back a value to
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
                   if r["key"] == k and r["rule"] == "paths.never" and set(was[k]) - set(req["values"][k])]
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


def waiting(state: str) -> dict:
    """The list of the case, less what was confirmed or undone since."""
    case = os.environ.get("PREVIEW_HOLD") or "none"
    here = Path(__file__).resolve().parents[2] / "tests/fixtures/app-agents/v2/hold.json"
    got = json.loads(here.read_text())[case]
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
            a["hold"] = {"state": "held", "digest": rows[0]["digest"], "level": "ask", "rules": [], "changes": []}
            a.update(why=why, ready={"ok": False, "why": why})
    print(json.dumps(doc))
    return 0


sys.exit(main())
