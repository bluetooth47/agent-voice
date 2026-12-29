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


def the_draft(where: str):
    """The draft as read once (an appagents.AppAgent with the very bytes that
    were checked), when the real check has nothing against it. No link is
    followed, and nothing is read from its folder again."""
    import appagents
    import runtime
    folder = Path(os.path.abspath(Path(where).expanduser()))
    if folder.name == "manifest.json":
        folder = folder.parent
    cfg = runtime.Config()
    got = runtime._check_manifest(str(folder), cfg)
    if not got["ok"]:
        raise Stop("not drawn, the check has to pass first:\n  " + "\n  ".join(got["problems"]))
    home, _ = runtime.resolve_claude_home()
    try:
        root = os.open(folder.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    except OSError as e:
        raise Stop(f"not drawn: its folder cannot be opened ({e.strerror})") from None
    try:
        agent = appagents._read_agent(root, folder.name, folder.parent, key=None, claude_home=home,
                                      find_skill=appagents.installed_finder(home), keep=True, env=None,
                                      taken_names=())
    finally:
        os.close(root)
    if not agent.ok:                    # changed since the check
        raise Stop("not drawn: " + "; ".join(agent.problems))
    if agent.page is None:
        raise Stop("not drawn: it has no settings page. Write a format 2 manifest that names a settings file")
    return agent


def lay_out(agent, to: Path) -> None:
    """The files its manifest names, from the bytes that were checked."""
    m = agent.manifest
    files = {"manifest.json": agent.manifest_bytes, m["instructions"]: agent.instructions_bytes,
             m["settings"]: agent.settings_bytes}
    if m.get("excludedPaths", {}).get("ignoreFile"):
        files[m["excludedPaths"]["ignoreFile"]] = agent.ignore_bytes
    for s in agent.skills:
        if s.source == "own":
            files.update({f"skills/{s.name}/{rel}": data for rel, data in s.buffers.items()})
    for rel, data in files.items():
        (to / rel).parent.mkdir(parents=True, exist_ok=True)
        (to / rel).write_bytes(data)


def row_of(manifest: dict, scratch: Path) -> dict:
    """The whole report, as the real `app list` makes it for this one agent, in
    settings, data and runtime folders of its own."""
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    env.pop("HYPRLAND_INSTANCE_SIGNATURE", None)        # the samples stand for the screens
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


def cannot(kind: str) -> list[dict]:
    """What a watch of this kind can't tell, in the engine's words: the page says
    it in place of the switch. A Claude chat, and a window given every word."""
    import appwatch
    memory: dict = {}
    target = {"program": "claude"} if kind == "session" else {k: ["x"] for k in appwatch.windows.KEYS} \
        if kind == "window" else {}
    appwatch.cannot(appwatch.World(which=lambda _: "there"), {"kind": kind, "target": target}, memory, True)
    return memory["cannot"]


def with_samples(report: dict, now: float) -> dict:
    """What only an agent that runs has: a status, notes, screens, watches, what
    it did last. Each says it is a sample."""
    import appsettings
    import appwatch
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
                 "until": appwatch.UNTIL[kind], "state": ("working", "no change for 8 min")[n - 1],
                 "tone": ("active", "idle")[n - 1], "since": int(now) - 2400 * n, "by": "you",
                 "where": [k for k in ("desktop", "phone") if values[k]], "values": dict(values),
                 "cannot": cannot(kind)}
                for n, kind in enumerate((kinds * 2)[:2], 1)]}}
    a["last"] = [{"at": int(now) - 1500, "title": f"{SAMPLE}: what it answered last stands here.",
                  "facts": [], "for": "you", "how": "done"}]
    return doc


def as_state(doc: dict, state: str) -> dict:
    """The page as the person would see it approved, approved with every switch
    the other way, or waiting for them. In the drawing only: no approval is made."""
    import appreport
    import appsettings
    doc = copy.deepcopy(doc)
    a = doc["agents"][0]
    parts = [p for s in a["settings"]["page"]["sections"] if "for" not in s for p in s["parts"]]
    values = {p["key"]: p["default"] for p in parts if "default" in p}
    if state == "unapproved":
        a["last"], a["items"] = [], {k: {**v, "list": []} for k, v in (a["items"] or {}).items()} or None
        return doc
    if state == "switched":
        values.update({p["key"]: not p["default"] for p in parts if p["part"] == "switch"})
        kept = [p for s in a["settings"]["page"]["sections"] if "for" in s for p in s["parts"] if p["part"] == "switch"]
        for item in (i for v in (a["items"] or {}).values() for i in v["list"]):
            item["values"].update({p["key"]: not p["default"] for p in kept})
            item["where"] = [k for k in ("desktop", "phone") if item["values"][k]]
    a.update(state="approved", why="", changed=[], approved=a["manifest"], approvedFingerprint=a["fingerprint"],
             approvedRules=[{k: r[k] for k in ("key", "rule", "label")} for r in a["settings"]["rules"]])
    a["choices"] = {"state": "ok", "why": "", "rev": 1, "values": values, "misfit": []}
    if a["alsoLoads"]:
        a["alsoLoads"]["accepted"] = True
    # What holds it is worked out as the real page does: no rule is drawn as
    # enforced that would not be, here and now.
    say = appreport.Reporter(None, True)
    choices = appsettings.Choices(**{**a["choices"], "misfit": []})
    rules = say._rules(a["settings"]["page"], "approved", "", choices, a["backend"])
    problem = say._problem(a["backend"]["program"])
    ready = say._ready("approved", "", choices, a["backend"],
                       next((r["why"] for r in rules if r["why"]), "") or problem)
    a["settings"]["rules"], a["ready"] = rules, ready
    a["held"].update(say._held("approved", rules, a["backend"], ready, problem))
    return doc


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
                   for p in s["parts"])
    names = [n for n in PICTURES if (not only or n in only) and (n != "switched" or switches)]
    if not switches and (not only or "switched" in only):
        print("No picture with the switches the other way: the agent itself has none. Those kept for each thing "
              "in its list show once one is clicked: use --show.")
    if not names:
        return 1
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
    them, one out of date, look alike. The process is held by a descriptor
    before it is looked at, so its number cannot pass to another meanwhile."""
    for note in Path(tempfile.gettempdir()).glob(f"agentvoice-draft-{agent_id}.*/window.pid"):
        fd = -1
        try:
            if note.lstat().st_uid != os.getuid():
                continue
            pid = int(note.read_text())
            fd = os.pidfd_open(pid)
            argv = Path(f"/proc/{pid}/cmdline").read_bytes().split(b"\0")
            if str(HERE / "headless.sh").encode() in argv and str(note.parent / "window").encode() in argv:
                signal.pidfd_send_signal(fd, signal.SIGTERM)
        except (OSError, ValueError):
            continue
        finally:
            if fd >= 0:
                os.close(fd)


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
        agent = the_draft(args.folder)
        manifest = agent.manifest
        scratch = Path(tempfile.mkdtemp(prefix=f"agentvoice-draft-{manifest['id']}."))
        lay_out(agent, scratch / "config/agentvoice/app-agents" / manifest["id"])
        import paths
        # What the report keeps as it is made (which Claude Code there is) stays here too.
        paths.RUNTIME_DIR = scratch / "run" / "agentvoice"
        doc = with_samples(row_of(manifest, scratch), time.time())
        return show(scratch, doc) if args.show else pictures(scratch, doc, args.only)
    except Stop as e:
        print("\n".join(plain(x) for x in str(e).split("\n")), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
