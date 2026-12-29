"""Draw a draft of an application agent: its card and its settings page, by the
code that draws the real ones, with made-up content.

    agentvoice app draw FOLDER           pictures to look at, their paths printed
    agentvoice app draw FOLDER --show    a window to click in; closing it ends it

FOLDER is any folder holding the agent's files, named for its id. Nothing is
approved, saved or run: everything lands in a new scratch folder, named in what
is printed, and what is clicked in the window changes only the copy there.

The page is the preview's (preview.sh), given the row `agentvoice app list`
says of the draft in a scratch settings folder, with sample content put in where
only an agent that runs has any: every such line says it is a sample.
"""
from __future__ import annotations

import argparse
import copy
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
sys.path.insert(0, str(REPO / "daemon"))

SAMPLE = "Sample"
#: name: (screen, what is drawn, how many screenfuls at most)
PICTURES = {"page": ("1180x1000", "approved", 6), "narrow": ("600x1000", "approved", 8),
            "switched": ("1180x1000", "switched", 6), "approval": ("1180x1000", "unapproved", 4)}
SAYS = {"page": "its page, once approved", "narrow": "the same in a narrow window",
        "switched": "the same with every switch the other way",
        "approval": "what the person is asked to approve"}
WINDOW = "1240x1000"


class Stop(Exception):
    """Why nothing was drawn, in a sentence."""


def the_draft(where: str) -> tuple[Path, dict]:
    """The draft's folder and manifest, once the real check has nothing against it."""
    import runtime
    folder = Path(os.path.abspath(Path(where).expanduser()))
    if folder.name == "manifest.json":
        folder = folder.parent
    got = runtime._check_manifest(str(folder), runtime.Config())
    if not got["ok"]:
        raise Stop("not drawn, the check has to pass first:\n  " + "\n  ".join(got["problems"]))
    manifest = json.loads((folder / "manifest.json").read_bytes())
    if manifest["manifest"] != 2 or "settings" not in manifest:
        raise Stop("not drawn: it has no settings page. Write a format 2 manifest that names a settings file")
    return folder, manifest


def copy_named(folder: Path, manifest: dict, to: Path) -> None:
    """The files the manifest names, and nothing else that is in the folder.
    A link is copied as one, and refused where the copy is read."""
    to.mkdir(parents=True)
    names = ["manifest.json", manifest["instructions"], manifest["settings"],
             manifest.get("excludedPaths", {}).get("ignoreFile")]
    for name in filter(None, names):
        shutil.copy2(folder / name, to / name, follow_symlinks=False)
    for s in manifest.get("skills", []):
        if s["from"] == "own":
            shutil.copytree(folder / "skills" / s["name"], to / "skills" / s["name"], symlinks=True)


def row_of(manifest: dict, scratch: Path) -> dict:
    """The whole report, as the real `app list` makes it for this one agent, in
    settings, data and runtime folders of its own."""
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    for var, name in (("XDG_CONFIG_HOME", "config"), ("XDG_DATA_HOME", "data"),
                      ("XDG_STATE_HOME", "state"), ("XDG_RUNTIME_DIR", "run")):
        (scratch / name).mkdir(mode=0o700, exist_ok=True)
        env[var] = str(scratch / name)
    done = subprocess.run([sys.executable, str(REPO / "daemon/runtime.py"), "app", "list", "--json", "--page"],
                          env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=60)
    try:
        report = json.loads(done.stdout)
        row = next(a for a in report["agents"] if a["id"] == manifest["id"])
    except (ValueError, KeyError, StopIteration):
        raise Stop(f"not drawn: its page could not be made ({done.stderr.strip()[-200:]})") from None
    if row["state"] == "refused":
        raise Stop(f"not drawn: {row['why']}")
    report["agents"] = [row]
    return report


def with_samples(report: dict, now: float) -> dict:
    """What only an agent that runs has: a status, notes, screens, watches, what
    it did last. Each says it is a sample."""
    import appsettings
    doc = copy.deepcopy(report)
    a = doc["agents"][0]
    page = a["settings"]["page"]
    every = [(p, "for" in s) for s in page["sections"] for p in s["parts"]]
    for p, _ in every:
        if p["part"] == "status":
            a["status"][p["key"]] = {"label": "", "text": f"{SAMPLE}: 12,480 files, last updated 2 minutes ago",
                                     "busy": False, "problem": ""}
        elif p["part"] == "note-list":
            a["sources"][p["key"]] = [{"id": f"sample-note-{n}@0", "label": f"sample-note-{n}",
                                       "note": f"changed {n} weeks ago"} for n in (2, 3, 4)]
        elif p.get("from") == "monitors":
            a["sources"][p["key"]] = [{"id": "main", "label": "Main screen"},
                                      {"id": "SAMPLE-2", "label": f"{SAMPLE}: a second screen"}]
        elif p.get("from") == "note-places":
            a["sources"][p["key"]] = [{"id": "communal", "label": "Communal"},
                                      {"id": "main", "label": f"{SAMPLE}: your main agent’s notes"}]
        elif p["part"] == "job-list":
            page_ = appsettings.Page(page)
            values = appsettings._item_defaults(page_)
            kinds = (a["manifest"].get("watches") or {}).get("kinds") or ["file"]
            a["items"] = {p["key"]: {"state": "ok", "why": "", "list": [
                {"id": f"w{n}a2b3c4d", "rev": 1, "label": f"{SAMPLE}: a {kind}", "kind": kind,
                 "until": "Until it finishes", "state": ("working", "no change for 8 min")[n - 1],
                 "tone": ("active", "idle")[n - 1], "since": int(now) - 2400 * n, "by": "you",
                 "where": ["desktop"], "values": dict(values), "cannot": []}
                for n, kind in enumerate((kinds * 2)[:2], 1)]}}
    a["last"] = [{"at": int(now) - 1500, "title": f"{SAMPLE}: what it answered last stands here.",
                  "facts": [], "for": "you", "how": "done"}]
    return doc


def as_state(doc: dict, state: str) -> dict:
    """The page as the person would see it approved, approved with every switch
    the other way, or waiting for them. In the drawing only: no approval is made."""
    doc = copy.deepcopy(doc)
    a = doc["agents"][0]
    parts = [p for s in a["settings"]["page"]["sections"] if "for" not in s for p in s["parts"]]
    values = {p["key"]: p["default"] for p in parts if "default" in p}
    if state == "unapproved":
        a["last"], a["items"] = [], {k: {**v, "list": []} for k, v in (a["items"] or {}).items()} or None
        return doc
    if state == "switched":
        values.update({p["key"]: not p["default"] for p in parts if p["part"] == "switch"})
    a.update(state="approved", why="", changed=[], approved=a["manifest"], approvedFingerprint=a["fingerprint"],
             approvedRules=[{k: r[k] for k in ("key", "rule", "label")} for r in a["settings"]["rules"]])
    a["choices"] = {"state": "ok", "why": "", "rev": 1, "values": values, "misfit": []}
    if a["alsoLoads"]:
        a["alsoLoads"]["accepted"] = True
    support = _support(a)
    for r in a["settings"]["rules"]:
        r.update(held="enforced" if not support[r["rule"]] else "refused", why=support[r["rule"]])
    broken = next((why for why in support.values() if why), "") or ("" if a["backend"]["ok"] else a["backend"]["why"])
    a["ready"] = {"ok": not broken, "why": broken}
    if broken:
        a["held"].update(state="refused", why=broken)
    elif not a["backend"]["focused"]:
        a["held"].update(state="enforced", why="", shared="enforced")
    return doc


def _support(a: dict) -> dict[str, str]:
    """{rule: "" or why the program it suggests can't hold it}."""
    import appagents
    out = {}
    for r in a["settings"]["rules"]:
        said = appagents.rule_answer(a["granted"]["program"], r["rule"])
        out[r["rule"]] = "" if said == appagents.ENFORCED else said[len(appagents.REFUSED):]
    return out


def preview(scratch: Path, name: str, agent_id: str, size: str, extra: list[str], env: dict) -> list[str]:
    width, height = size.split("x")
    return ["bash", str(HERE / "headless.sh"), "--config", str(HERE / "configs/crew3.json"),
            "--state", str(HERE / "states/apps3.json"), "--scratch-data", "--out", str(scratch / name),
            *extra, "draft"], {
        **os.environ, **env, "TMPDIR": str(scratch), "HEADLESS_SCREEN": size, "PREVIEW_AGENT": agent_id,
        "PREVIEW_APPS": str(scratch / f"{name}.json"), "PREVIEW_HOLD": "none", "PYTHONDONTWRITEBYTECODE": "1",
        "PREVIEW_WINDOW": json.dumps({"version": 1, "width": int(width) - 40, "height": int(height) - 80, "text": 100})}


def screens(log: Path) -> int:
    """How many screenfuls the page said it has."""
    try:
        found = re.search(r"DRAFT SCREENS (\d+)", log.read_text(errors="replace"))
    except OSError:
        found = None
    return int(found[1]) if found else 99


def picture(scratch: Path, doc: dict, name: str) -> tuple[list[Path], str]:
    """One of PICTURES: its files from top to bottom, and why there are none."""
    size, state, shots = PICTURES[name]
    (scratch / f"{name}.json").write_text(json.dumps(as_state(doc, state)))
    cmd, env = preview(scratch, name, doc["agents"][0]["id"], size, ["--wait", "6", "--shots", str(shots)], {})
    done = subprocess.run(cmd, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True)
    got, last, most = [], b"", screens(scratch / f"{name}.log")
    for n in range(1, shots + 1):
        shot = scratch / f"{name}-{n}.png"
        data = shot.read_bytes() if shot.is_file() else b""
        if data and data != last and len(got) < most:       # past the end of the page nothing moves
            got.append(shot.rename(scratch / f"{name}-{len(got) + 1}.png"))
        elif data:
            shot.unlink()
        last = data or last
    return ([], (done.stderr or done.stdout).strip()[-300:]) if done.returncode else (got, "" if got else "no picture")


def pictures(scratch: Path, doc: dict, only) -> int:
    switches = any(p["part"] == "switch" for s in doc["agents"][0]["settings"]["page"]["sections"]
                   if "for" not in s for p in s["parts"])
    names = [n for n in PICTURES if (not only or n in only) and (n != "switched" or switches)]
    with ThreadPoolExecutor(3) as pool:
        made = list(pool.map(lambda n: picture(scratch, doc, n), names))
    for name, (got, why) in zip(names, made):
        if got:
            print("\n".join([f"{SAYS[name]}, from top to bottom:", *(f"  {shot}" for shot in got)]))
        else:
            print(f"{SAYS[name]}: not drawn ({why})", file=sys.stderr)
    print("Sample lines are made up. Nothing was approved, saved or run.")
    return 0 if all(got for got, _ in made) else 1


def close_earlier(agent_id: str) -> None:
    """End the windows this command opened for the same draft before: two of
    them, one out of date, look alike."""
    for note in Path(tempfile.gettempdir()).glob(f"agentvoice-draft-{agent_id}.*/window.pid"):
        try:
            if note.stat().st_uid != os.getuid():
                continue
            pid = int(note.read_text())
            if str(note.parent / "window").encode() in Path(f"/proc/{pid}/cmdline").read_bytes().split(b"\0"):
                os.kill(pid, signal.SIGTERM)
        except (OSError, ValueError):
            continue


def show(scratch: Path, doc: dict) -> int:
    """The window, left open when this returns."""
    if not os.environ.get("WAYLAND_DISPLAY"):
        raise Stop("no window: there is no desktop to open it on")
    a = doc["agents"][0]
    close_earlier(a["id"])
    (scratch / "window.json").write_text(json.dumps(as_state(doc, "approved")))
    cmd, env = preview(scratch, "window", a["id"], WINDOW, ["--wait", "4", "--keep"], {"HEADLESS_WINDOW": "1"})
    with open(scratch / "window-out.log", "wb") as log:
        proc = subprocess.Popen(cmd, env=env, stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True)
    (scratch / "window.pid").write_text(str(proc.pid))
    until = time.monotonic() + 20
    while time.monotonic() < until and proc.poll() is None:
        if (scratch / "window.png").is_file():      # its first picture: the page is up
            print(f"A window is open with the page of {a['name']} in it. Close the window to end it.")
            print("Sample lines are made up, and what is clicked there is saved nowhere. Nothing was approved.")
            return 0
        time.sleep(0.2)
    if proc.poll() is None:
        proc.terminate()
    raise Stop("the window did not open:\n" + (scratch / "window-out.log").read_text(errors="replace")[-600:])


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="agentvoice app draw", description="Draw a draft agent's page. Approves nothing.")
    ap.add_argument("folder", help="the draft's folder, named for its id")
    ap.add_argument("--show", action="store_true", help="open it in a window to click in, instead of pictures")
    ap.add_argument("--only", action="append", choices=list(PICTURES), help="only this picture (may be repeated)")
    args = ap.parse_args(argv)
    from speech_text import safe_for_terminal as plain
    try:
        missing = [t for t in ("sway", "swaymsg", "grim", "qs", "jq") if not shutil.which(t)]
        if missing:
            raise Stop(f"not drawn: {', '.join(missing)} is not installed")
        folder, manifest = the_draft(args.folder)
        scratch = Path(tempfile.mkdtemp(prefix=f"agentvoice-draft-{manifest['id']}."))
        copy_named(folder, manifest, scratch / "config/agentvoice/app-agents" / manifest["id"])
        doc = with_samples(row_of(manifest, scratch), time.time())
        return show(scratch, doc) if args.show else pictures(scratch, doc, args.only)
    except Stop as e:
        print("\n".join(plain(x) for x in str(e).split("\n")), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
