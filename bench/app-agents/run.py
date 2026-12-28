#!/usr/bin/env python3
"""Does a single-job agent help? Thirty tasks, three arms, one command.

    python3 bench/app-agents/run.py                       # everything
    python3 bench/app-agents/run.py --jobs web --arms alone,handoff
    python3 bench/app-agents/run.py --tasks web-01,dia-03 --keep
    python3 bench/app-agents/run.py --summarize bench/app-agents/results/FILE.json
    python3 bench/app-agents/run.py --rescore ROOT --out bench/app-agents/results/FILE.json

The jobs are the three examples of `03-plan-draft2.md`: finding files, web
questions with checkable answers, and small diagrams (tasks.py, ten each).
The arms, each a typed turn to a second Agent Voice daemon in a scratch
folder, inside a bubblewrap sandbox (scratch.py: the real service,
settings, agents and sign-in cannot be written):

- **alone**: the general agent by itself. A fresh install's main agent:
  Claude Code at Trusted, the Omarchy and Agent Voice skills on, desktop
  tools and browser off, no other agent configured.
- **specialist**: the hand-made specialist by itself (roles.py): its role
  text, only its own built-in tools, `--strict-mcp-config` (every Claude
  turn the daemon starts carries it) and no MCP server at all. The task is
  typed to it directly, as the person would type to it.
- **handoff**: the same general agent with the specialist on the Crew map: a
  link main -> specialist allowing `ask`, and main's collaboration `allow`
  (quiet, no card). The general agent decides for itself whether to ask; the
  `asked` column says whether it did.
- **told** (only with `--arms ...,told`): the hand-off arm with the typed
  text prefixed "Ask <specialist> for this: ", which measures the hand-off
  path itself when the general agent would not have chosen it.

**An application agent in the specialist's place** (`--app-agent DIR`, with
exactly one job): DIR is the agent's manifest folder (for example
tests/fixtures/app-agents/v1/web-agent). The bench installs it in the scratch
manifests folder, runs `agentvoice app check` on it inside the sandbox, and
approves it in the scratch approvals store the way the Application Agents
tab's Approve does (fingerprint, parts, manifest, detected, level asked, and
for Claude Code the card sentence's digest, all from `app list --json`), with
the model from --model as the person's choice. The specialist arm types the
task to it; the hand-off arm draws R1's link (main -> it, allow ask, askFirst
false); `told` names it by its manifest name. A skill its
manifest takes `from: installed` must be findable in the scratch Claude
folder, which holds none: the bench does not copy it (until the daemon
delivers installed skills from the approved bytes), so give such an agent a
manifest folder that carries the skill (`from: own`). It replaces the job's
hand-made specialist (roles.py) in every arm but `alone`. Nothing real is
approved: the store is the scratch folder's shell.json. Behind main, a
diagram file the application agent wrote in the task is scored when main's
answer relays that file's path (the person's decision after FINDINGS §66):
only a file it wrote, never any other path (tasks.with_files).

    python3 bench/app-agents/run.py --jobs web --arms specialist,handoff \\
        --app-agent tests/fixtures/app-agents/v1/web-agent

Each task in each arm starts a new daemon, so every turn starts a new
session, and arms are interleaved task by task. Every agent runs the same
model (--model, default sonnet). Per task it records right or wrong, seconds
to first output, seconds to the answer, fresh input tokens in the caller and
total tokens across agents (measure.py), and writes them, with no answer
text and no path, to results/<date>-<model>.json. Answers and raw logs stay
in the scratch folder, which is deleted at the end unless --keep. The
Claude sign-in is never copied there (scratch.py), so nothing of it can be
left behind; SIGINT, SIGTERM and SIGHUP stop the run cleanly.

A results file that exists is resumed: pairs of task and arm already in it
are not run again (--fresh starts a new file beside it instead).

The file tasks are the person's own and live in the git-ignored
files.local.json (shape: files.example.json); without it the files job is
skipped, with a message, and the other two run.

Before every task it reads Claude's 5-hour usage with `claude-usage` (an
Omarchy tool, ~/.local/bin/claude-usage: the 5-hour figure only, as that
tool rounds it, between tasks, never during one) and stops when it is at or
above --usage-stop percent (50), writing what it has. Without
`claude-usage` it refuses to start, unless --usage-stop 100, which turns the
check off.
"""
from __future__ import annotations

import argparse
import json
import platform
import re
import shutil
import signal
import statistics
import subprocess
import sys
import os
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import measure  # noqa: E402
import roles  # noqa: E402
import scratch  # noqa: E402
import tasks  # noqa: E402

ARMS = ("alone", "specialist", "handoff")
#: Not run by default: the hand-off arm with the person saying who to ask
#: ("Ask Scout: ..."), so the cost of the hand-off path itself is measured
#: even when the general agent would not choose it.
EXTRA_ARMS = ("told",)
JOBS = ("files", "web", "diagrams")
TASK_TIMEOUT_S = 300.0


#: The application agent standing in for the job's specialist, when
#: --app-agent names one: {"job", "id", "label", "dir", "entry"}; `entry` is
#: its approval, filled in by prepare_app_agent.
APP: dict | None = None


def settings_for(arm: str, job: str, root: Path, model: str) -> tuple[dict, dict, tuple]:
    """(shell.json entry, agent folders, agents that must be ready)."""
    base = {"mainProgram": "claude", "agentModels": {"claude": model},
            "permissions": {"claude": "trusted"}, "mainCollaboration": "allow",
            "speakReplies": False, "chimes": False, "saveChats": False,
            "projectDir": str(root / "work"), "desktopTools": False, "browserTools": False,
            "voiceAgents": [], "crewLinks": []}
    if arm == "alone":
        return base, {}, ()
    if APP is not None and APP["job"] == job:
        if APP["entry"] is None:
            raise scratch.BenchError(f"{APP['id']} is not approved in the scratch store yet")
        base["appAgentApprovals"] = [APP["entry"]]
        if arm in ("handoff", "told"):
            base["crewLinks"] = [{"from": "main", "to": APP["id"], "allow": ["ask"],
                                  "askFirst": False}]
        return base, {}, (APP["id"],)
    spec = roles.SPECIALISTS[job]
    base["voiceAgents"] = [roles.voice_agent(spec, model)]
    if arm in ("handoff", "told"):
        base["crewLinks"] = [{"from": "main", "to": spec["id"], "allow": ["ask"],
                              "askFirst": False}]
    return base, {spec["id"]: roles.folder(spec, tasks.finder_index())}, (spec["id"],)


def usage_pct() -> float | None:
    try:
        out = subprocess.run(["claude-usage"], capture_output=True, text=True, timeout=60).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    m = re.search(r"5-hour\)\s*:\s*([0-9.]+)%", out)
    return float(m.group(1)) if m else None


def machine() -> dict:
    cpu = ""
    try:
        for ln in Path("/proc/cpuinfo").read_text().splitlines():
            if ln.startswith("model name"):
                cpu = ln.split(":", 1)[1].strip()
                break
    except OSError:
        pass
    try:
        mem = int(Path("/proc/meminfo").read_text().split()[1]) // (1024 * 1024)
    except (OSError, ValueError, IndexError):
        mem = 0
    try:
        version = subprocess.run([scratch.real_claude(), "--version"], capture_output=True,
                                 text=True, timeout=30).stdout.strip()
    except (OSError, subprocess.SubprocessError, scratch.BenchError):
        version = ""
    commit = subprocess.run(["git", "-C", str(HERE), "rev-parse", "--short", "HEAD"],
                            capture_output=True, text=True).stdout.strip()
    return {"cpu": cpu, "threads": os.cpu_count(), "ram_gb": mem, "kernel": platform.release(),
            "claude": version, "commit": commit}


def score(job: str, task: dict, numbers: dict, root: Path, agent: str | None = None) -> bool:
    """Whether the task was done right. `agent` is the application agent
    standing in the job's specialist place (--app-agent), when there is
    one: a file it wrote in the task counts when the answer relays its path
    (tasks.with_files; FINDINGS §66). No other agent's file ever does."""
    if numbers["done_s"] is None or numbers["error"]:
        return False
    theirs = [w for w in numbers.get("agent_written") or []
              if agent and isinstance(w, dict) and w.get("by") == agent]
    # HOME inside the sandbox is the real home's path, so a path the agent
    # wrote or named is already spelled as the scorer reads it.
    return tasks.SCORERS[job](task, tasks.with_files(job, numbers["answer"], numbers["written"],
                                                    str(Path.home()), theirs))


def app_for(job: str, result: dict | None = None) -> str | None:
    """The id of the application agent in `job`'s specialist place: the one
    a results file names for that job, else (a file from before the label,
    or a run) the one --app-agent names for it; None for the hand-made
    specialists."""
    app = (result or {}).get("app_agent")
    if isinstance(app, dict) and app.get("id"):
        return app["id"] if app.get("job") in (job, None) else None
    return APP["id"] if APP is not None and APP["job"] == job else None


# --- an application agent in the specialist's place ---------------------------

def _json_in(text: str) -> dict:
    """The JSON object in `text` (the CLI may print a line before it)."""
    try:
        return json.JSONDecoder().raw_decode(text[text.index("{"):])[0]
    except ValueError:
        raise scratch.BenchError(f"no JSON in the CLI's answer: {text[-500:]}")


def _id_word():
    """The daemon's own pattern for an agent id (permission_hook._ID_WORD)."""
    daemon = str(scratch.REPO / "daemon")
    if daemon not in sys.path:
        sys.path.append(daemon)
    from permission_hook import _ID_WORD
    return _ID_WORD


def read_manifest(src: Path) -> tuple[str, str]:
    """(id, name) of the manifest folder `src`; BenchError when it has none."""
    try:
        m = json.loads((Path(src) / "manifest.json").read_text())
        ident, name = m["id"], m.get("name") or m["id"]
        if not isinstance(ident, str) or not isinstance(name, str) or not ident:
            raise ValueError("id and name must be text")
        if not _id_word().fullmatch(ident):
            raise ValueError("its id is not a plain id word (a-z, 0-9, -; at most 48): "
                             "it is a folder name here, and nothing is written for it")
    except (OSError, ValueError, KeyError, TypeError) as e:
        raise scratch.BenchError(f"{src} is not an application agent folder: {e}")
    return ident, name


def install_app_agent(s: scratch.Scratch, src: Path) -> Path:
    """Copy the manifest folder `src` (every file and folder in it, links
    refused) into the scratch manifests folder, private as the daemon wants
    it, and return the copy. The destination is checked to be exactly
    <manifests>/<id>, with no link on the way, before anything is deleted
    or written."""
    if Path(src).is_symlink() or os.path.realpath(src) != os.path.abspath(src):
        raise scratch.BenchError(f"{src} leads through a link; the bench installs a real folder")
    ident, _ = read_manifest(src)
    manifests = scratch.confined(s.root, s.config / "agentvoice" / "app-agents")
    dest = scratch.confined(s.root, manifests / ident)
    if dest.parent != manifests or dest.name != ident:
        raise scratch.BenchError(f"{ident} does not name a folder directly in {manifests}")
    for d in (manifests.parent, manifests):
        scratch.confined(s.root, d).mkdir(parents=True, exist_ok=True)
        d.chmod(0o700)
    s.rmtree(dest)
    dest.mkdir(mode=0o700)
    for f in sorted(Path(src).rglob("*")):
        if f.is_symlink():
            raise scratch.BenchError(f"{f} is a link; the bench copies no links")
        target = scratch.confined(s.root, dest / f.relative_to(src))
        if f.is_dir():
            target.mkdir(mode=0o700, exist_ok=True)
        else:
            shutil.copyfile(f, target)
            target.chmod(0o600)
    return dest


def approval_entry(row: dict, model: str) -> dict:
    """What the Application Agents tab's Approve writes (ApplicationAgentsPage
    .approvalEntry, first approval), from one row of `app list --json`. Not
    listened for (`listen` false): the bench types its turns, and a wake
    phrase has nobody to hear it."""
    also = row.get("alsoLoads") or {}
    asked = (row.get("manifest") or {}).get("level", "ask")
    try:
        return {"id": row["id"], "fingerprint": row["fingerprint"], "parts": row["parts"],
                "approved": row["manifest"], "detected": row["detected"], "level": asked,
                "listen": False, "program": "", "model": model, "effort": "",
                "alsoLoads": also.get("digest", "") if isinstance(also, dict) else "",
                "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    except KeyError as e:
        raise scratch.BenchError(f"`app list --json` gave no {e} for {row.get('id')}; the CLI's "
                                 "report has changed")


def _row(s: scratch.Scratch, ident: str, name: str) -> dict:
    code, text = s.cli(["app", "list", "--json"], name)
    if code != 0:
        raise scratch.BenchError(f"agentvoice app list exited {code}: {text[-800:]}")
    rows = [a for a in _json_in(text).get("agents", []) if a.get("id") == ident]
    if not rows:
        raise scratch.BenchError(f"agentvoice app list does not show {ident}")
    return rows[0]


def prepare_app_agent(s: scratch.Scratch, job: str, model: str) -> dict:
    """Check, install and approve `APP` in the scratch folder `s`, and
    return its approval entry (also put in APP["entry"]). Raises BenchError
    when the manifest is refused, or is not approved afterwards."""
    app = APP
    s.settings, s.folders = settings_for("alone", job, s.root, model)[0], {}
    s.build()
    # Installed first, then checked: the check reads the very files the
    # daemon will fingerprint (inside the sandbox a masked file would read
    # empty in the source folder, but not in the copy).
    dest = install_app_agent(s, app["dir"])
    code, text = s.cli(["app", "check", str(dest)], "app-check")
    if code != 0:
        raise scratch.BenchError(f"agentvoice app check refused {app['dir']} (exit {code}):\n"
                                 f"{text[-1500:]}")
    row = _row(s, app["id"], "app-list-before")
    if row.get("state") != "unapproved" or len(row.get("fingerprint") or "") != 32:
        raise scratch.BenchError(f"{app['id']} should wait for approval, but is "
                                 f"{row.get('state')}: {row.get('why')}")
    app["entry"] = approval_entry(row, model)
    s.settings = settings_for("specialist", job, s.root, model)[0]
    s.build()
    after = _row(s, app["id"], "app-list-after")
    also = after.get("alsoLoads")
    if after.get("state") != "approved" or not (after.get("backend") or {}).get("ok"):
        raise scratch.BenchError(f"{app['id']} is not approved in the scratch store: "
                                 f"{after.get('state')}: {after.get('why')} "
                                 f"{(after.get('backend') or {}).get('why', '')}")
    if isinstance(also, dict) and also.get("sentence") and not also.get("accepted"):
        raise scratch.BenchError(f"{app['id']}: the card sentence's digest was not accepted")
    return app["entry"]


def run_one(s: scratch.Scratch, arm: str, job: str, task: dict, model: str) -> dict:
    settings, folders, ready = settings_for(arm, job, s.root, model)
    s.settings, s.folders = settings, folders
    # A clean daemon state for every task: runtime, state, agent folders.
    # (through the root's own helper: a link planted in data/ is refused)
    s.sweep()
    for d in (s.run, s.state, s.data / "agentvoice/agents", s.data / "agentvoice/chats"):
        s.rmtree(d)
    s.build()
    caller = "main" if arm != "specialist" else roles.SPECIALISTS[job]["id"]
    row = {"job": job, "task": task["id"], "kind": task.get("kind", ""), "arm": arm}
    sent = None
    try:
        s.start()
        s.wait_ready(agents=ready)
        time.sleep(1.0)     # the first idle poll builds every agent's prompt
        text = task["prompt"]
        if arm == "told":
            text = f"Ask {roles.SPECIALISTS[job]['label']} for this: {text}"
        sent = s.type(caller, text)
        end = time.monotonic() + TASK_TIMEOUT_S
        numbers = None
        while time.monotonic() < end:
            numbers = measure.task_numbers(s.read_logs(), caller, sent)
            if numbers["done_s"] is not None:
                break
            if s.exited():
                break
            time.sleep(0.5)
        time.sleep(1.0)     # anything still being written by a side turn
        numbers = measure.task_numbers(s.read_logs(), caller, sent)
    except scratch.BenchError as e:
        numbers = {"first_s": None, "done_s": None, "answer": "", "error": True, "fresh_in": None,
                   "total": None, "cost_usd": 0.0, "asked": 0, "tools": [], "written": [], "side_by": None,
                   "by_agent": {}, "bench_error": str(e)[:300]}
    finally:
        gone = s.stop()
    if not gone:
        # Sandbox processes may still be alive and writing: nothing more is
        # done under the root (no sweep, no move, no next task).
        raise scratch.BenchError("the scratch daemon's processes are not confirmed gone after "
                                 "stop(); the run stops here, with nothing moved or deleted")
    if s.unknown_hook_shape():
        numbers["error"] = True
        numbers["bench_error"] = ("a claude process had a hook command of no known shape and was "
                                  "filed as main (scratch.wrapper_script): its numbers are not "
                                  "this arm's")
    s.sweep()
    proof = s.proof()
    # Keep this task's logs apart, for --keep and for the answers file.
    dest = scratch.confined(s.root, s.root / "tasks" / f"{task['id']}-{arm}")
    dest.mkdir(parents=True, exist_ok=True)
    for f in s.logs.iterdir():
        if f.is_file() and not f.is_symlink():
            s.rename(f, dest / f.name)
    row["sent"] = sent        # when the turn was typed: what a rescore measures from
    row.update({"right": score(job, task, numbers, s.root, app_for(job)), **{k: numbers[k] for k in
                ("first_s", "done_s", "fresh_in", "total", "cost_usd", "asked", "error")},
                "tools": sorted(set(numbers["tools"])), "by_agent": numbers["by_agent"],
                "wrote_file": bool(numbers["written"]),
                "side_by": numbers["side_by"],
                "no_microphone": proof["no_microphone"] and proof["fake_sounddevice"]})
    if "bench_error" in numbers:
        row["bench_error"] = numbers["bench_error"]
    s.append(s.root / "answers.jsonl", json.dumps(
        {"task": task["id"], "arm": arm, "answer": numbers["answer"],
         "written": numbers["written"]}) + "\n")
    return row


# --- summary -----------------------------------------------------------------

def _med(xs):
    xs = [x for x in xs if x is not None]
    return statistics.median(xs) if xs else None


def _last(rows: list[dict], job: str) -> dict:
    """{(task, arm): row} for one job, a task measured twice in an arm
    counting once, the last time. Only tasks on the job's roster: a row for
    a task since removed or renamed is left out (stale())."""
    ids = set(roster(job, rows))
    out: dict = {}
    for r in rows:
        if r["job"] == job and r["task"] in ids:
            out[(r["task"], r["arm"])] = r
    return out


def stale(rows: list[dict], job: str) -> int:
    """Rows of `job` for tasks no longer on its roster."""
    ids = set(roster(job, rows))
    return sum(1 for r in rows if r["job"] == job and r["task"] not in ids)


def roster(job: str, rows: list[dict]) -> list[str]:
    """The job's tasks: from tasks.py (the local file for files), or, where
    this machine has none, every task any arm ran."""
    ids = [t["id"] for t in tasks.jobs().get(job, [])]
    return ids or sorted({r["task"] for r in rows if r["job"] == job})


def _stats(rs: list[dict], timed: list[dict], counted: list[dict]) -> dict:
    return {"n": len(rs), "right": sum(bool(r["right"]) for r in rs),
            "first_s": _med([r["first_s"] for r in timed]),
            "done_s": _med([r["done_s"] for r in timed]),
            "fresh_in": _med([r["fresh_in"] for r in counted]),
            "total": _med([r["total"] for r in counted]),
            "cost_usd": round(sum(r["cost_usd"] or 0.0 for r in rs), 3),
            "asked": sum(1 for r in rs if r["asked"])}


def summarize(rows: list[dict]) -> dict:
    """Per job and arm, over every task the arm ran: the table. `ran` is how
    many of the job's `of` tasks it ran. Comparisons are made pair by pair
    (`pair`), never from this."""
    out: dict = {}
    for job in JOBS:
        last = _last(rows, job)
        n_all = len(roster(job, rows))
        for arm in ARMS + EXTRA_ARMS:
            rs = [r for k, r in last.items() if k[1] == arm]
            if not rs:
                continue
            st = _stats(rs, rs, rs)
            st.update({"ran": len(rs), "of": n_all,
                       "unavailable": sum(1 for r in rs if r["total"] is None)})
            out.setdefault(job, {})[arm] = st
    return out


def pair(rows: list[dict], job: str, a: str, b: str) -> tuple[dict, dict] | None:
    """Arms `a` and `b` of one job, each summed over the tasks both ran;
    their times over the tasks both finished, their tokens over the tasks
    measured in both. None when they share no task."""
    last = _last(rows, job)
    shared = sorted({t for t, arm in last if arm == a} & {t for t, arm in last if arm == b})
    if not shared:
        return None
    ra, rb = [last[(t, a)] for t in shared], [last[(t, b)] for t in shared]
    timed = [i for i in range(len(shared))
             if ra[i]["done_s"] is not None and rb[i]["done_s"] is not None]
    counted = [i for i in range(len(shared))
               if ra[i]["total"] is not None and rb[i]["total"] is not None
               and ra[i]["fresh_in"] is not None and rb[i]["fresh_in"] is not None]
    return tuple(_stats(rs, [rs[i] for i in timed], [rs[i] for i in counted]) for rs in (ra, rb))


def _lower(a: dict, h: dict) -> bool:
    return (a["fresh_in"] is not None and h["fresh_in"] is not None and a["fresh_in"] > 0
            and h["fresh_in"] <= 0.75 * a["fresh_in"])


def _slower(a: dict, h: dict) -> bool:
    return (a["done_s"] is not None and h["done_s"] is not None
            and h["done_s"] > 1.5 * a["done_s"])


def _helps(a: dict, h: dict) -> bool:
    return h["right"] >= a["right"] and (h["right"] >= a["right"] + 2 or _lower(a, h))


def _hurts(a: dict, h: dict) -> bool:
    return h["right"] <= a["right"] - 2 or (h["right"] <= a["right"] and _slower(a, h))


def compare(a: dict, h: dict) -> str:
    """One arm against the general agent alone, by the rule fixed before the
    first run: **helps** when it is right at least as often and either is
    right on two more tasks or keeps the caller's median fresh input at
    least 25% lower; **hurts** when it is right on two fewer, or right no
    more often and more than 1.5x the median time to the answer; otherwise
    **no clear difference**. Both can hold at once (as right, slower, and
    lower fresh input): then it is **hurts** -- written down after the
    first run, where it happened, and said in the verdict (`overlap`)."""
    if _hurts(a, h):
        return "hurts"
    if _helps(a, h):
        return "helps"
    return "no clear difference"


def overlap(a: dict, h: dict) -> bool:
    return _hurts(a, h) and _helps(a, h)


#: The hand-off arm counts as exercised when the caller asked on at least
#: this share of its tasks (added after the first run, where it asked on 1
#: of 30; not part of the rule fixed before it).
ASKED_GATE = 0.5
#: The plan's G1 gate, word for word (03-plan-draft2.md).
G1_GATE = "an example whose specialist or hand-off arm loses its own job is flagged at G1"


def loses(a: dict, x: dict) -> bool:
    """"Loses its own job": right on two or more fewer tasks than the
    general agent alone, on the tasks both ran."""
    return x["right"] <= a["right"] - 2


def verdict(job: str, rows: list[dict]) -> str:
    """One line per job. For each arm against the general agent alone, on
    the roster tasks that pair both ran: what the rule fixed before the
    first run says; for the hand-off, how often the caller asked (the gate
    added after it, reported on its own); and the plan's G1 gate, applied
    to the specialist, to the hand-off whatever its ask rate, and to the
    told arm, which is the hand-off path measured."""
    last = _last(rows, job)
    present = [arm for arm in ARMS + EXTRA_ARMS if any(k[1] == arm for k in last)]
    if "alone" not in present:
        return f"{job}: no general-alone numbers"
    parts, flags = [], []

    def facts(a, x):
        return (f"right {x['right']}/{x['n']} against {a['right']}/{a['n']}, caller fresh input "
                f"{_fmt(x['fresh_in'])} against {_fmt(a['fresh_in'])}, answer "
                f"{_fmt(x['done_s'], 's')} against {_fmt(a['done_s'], 's')}")

    def rule(a, x):
        v = compare(a, x)
        if overlap(a, x):
            v += " (the helps condition holds too; by the rule hurts wins)"
        return v
    names = {"specialist": "specialist alone", "handoff": "hand-off", "told": "told to ask"}
    for arm in ("specialist", "handoff", "told"):
        if arm not in present:
            continue
        both = pair(rows, job, "alone", arm)
        if both is None:
            parts.append(f"{names[arm]}: no tasks in common with alone, not judged")
            continue
        a, x = both
        text = f"{names[arm]} {rule(a, x)} by the rule ({facts(a, x)})"
        if arm == "handoff":
            used = x["asked"] >= ASKED_GATE * x["n"]
            text += f", asked on {x['asked']} of {x['n']}: " + (
                "exercised" if used else "not exercised, so the rule's verdict compares the "
                                         "general agent with itself")
            # G1 judges what the arm got right, however rarely it asked:
            # missing exactly the tasks it asked on is still losing its job.
            if loses(a, x):
                flags.append(f"hand-off {x['right']}/{x['n']} against {a['right']}/{a['n']}"
                             f", asked on {x['asked']}")
        elif loses(a, x):
            label = "specialist" if arm == "specialist" else "hand-off path (told)"
            flags.append(f"{label} {x['right']}/{x['n']} against {a['right']}/{a['n']}")
        parts.append(text)
    parts.append("G1: " + (f"FLAGGED ({'; '.join(flags)})" if flags else "not flagged"))
    n_all = len(roster(job, rows))
    short = [f"{arm} ran {sum(1 for k in last if k[1] == arm)} of {n_all}" for arm in present
             if sum(1 for k in last if k[1] == arm) < n_all]
    if short:
        parts.append("INCOMPLETE: " + ", ".join(short) + "; each pair compared on the tasks "
                     "both ran")
    if stale(rows, job):
        parts.append(f"{stale(rows, job)} rows for tasks no longer on the roster left out")
    return f"{job}: " + "; ".join(parts)


def _fmt(x, unit=""):
    if x is None:
        return "-"
    if unit == "s":
        return f"{x:.1f}s"
    return f"{x:,.0f}"


def table(summary: dict) -> str:
    lines = ["| job | arm | right | first output (median) | answer (median) | caller fresh "
             "input (median) | total tokens (median) | cost, all tasks | asked |",
             "|---|---|---|---|---|---|---|---|---|"]
    for job, arms in summary.items():
        for arm, v in arms.items():
            right = f"{v['right']}/{v['n']}"
            if v["ran"] < v["of"]:
                right += f" (of {v['of']})"
            lines.append(f"| {job} | {arm} | {right} | {_fmt(v['first_s'], 's')} | "
                         f"{_fmt(v['done_s'], 's')} | {_fmt(v['fresh_in'])} | {_fmt(v['total'])} | "
                         f"${v['cost_usd']:.2f} | "
                         f"{v['asked'] if arm in ('handoff', 'told') else '-'} |")
    return "\n".join(lines)


def report(result: dict) -> str:
    summary = summarize(result["rows"])
    out = [table(summary), ""]
    out += [verdict(job, result["rows"]) for job in summary]
    return "\n".join(out)


RESCORED = ("right", "fresh_in", "total", "cost_usd", "asked", "by_agent", "wrote_file", "side_by")


def rescore(root: Path, out: Path) -> int:
    """Score and count every kept task again with today's scorers and
    measure.py, from the task's own logs in the kept scratch folder (each
    task ran on a daemon of its own, so everything in its folder is that
    task's), and say what moved. The times stay as recorded: they are
    measured from the moment the task was sent, which the logs do not hold
    (rows since this version keep it as `sent`)."""
    result = json.loads(out.read_text())
    app = result.get("app_agent")
    if isinstance(app, dict) and app.get("id") and not app.get("job"):
        # Made before the job was kept (6949ce5): which specialist's place it
        # stood in is a guess, so it is not guessed.
        if APP is None or APP["id"] != app["id"]:
            print(f"{out} holds rows of application agent {app['id']} without the job it stood "
                  f"in; rescore it with --jobs JOB --app-agent DIR (the same agent)",
                  file=sys.stderr)
            return 2
    elif isinstance(app, dict) and app.get("job") in roles.SPECIALISTS and app.get("id"):
        # Rows of an application agent in a specialist's place: its id is
        # the caller, as it was when they were made.
        saved = dict(roles.SPECIALISTS)
        roles.SPECIALISTS[app["job"]] = {**roles.SPECIALISTS[app["job"]], "id": app["id"]}
        try:
            return _rescore(root, out, result)
        finally:
            roles.SPECIALISTS.clear()
            roles.SPECIALISTS.update(saved)
    return _rescore(root, out, result)


def _rescore(root: Path, out: Path, result: dict) -> int:
    before = report(result)
    every = {t["id"]: (job, t) for job, ts in tasks.jobs().items() for t in ts}
    moved = 0
    for r in result["rows"]:
        folder = root / "tasks" / f"{r['task']}-{r['arm']}"
        if r["task"] not in every or not folder.is_dir():
            continue
        job, task = every[r["task"]]
        caller = roles.SPECIALISTS[job]["id"] if r["arm"] == "specialist" else "main"
        # The send time when the row has it; rows from before it was kept
        # take the caller's last process as the task's turn.
        # Under the kept root through no link (BenchError otherwise): the
        # sandbox wrote these folders, and could have planted one above the
        # task's folder as well as in it.
        scratch.confined(root, folder)
        n = measure.task_numbers(measure.read_logs(folder), caller, r.get("sent"))
        if r["done_s"] is None:
            n["done_s"] = None
            n["fresh_in"] = n["total"] = None
        new = {"right": score(job, task, n, root, app_for(job, result)), "fresh_in": n["fresh_in"],
               "total": n["total"], "cost_usd": n["cost_usd"],
               "asked": n["asked"], "by_agent": n["by_agent"], "wrote_file": bool(n["written"]),
               "side_by": n["side_by"]}
        changed = [f"{k} {r.get(k)} -> {new[k]}" for k in RESCORED
                   if k != "by_agent" and r.get(k) != new[k]]
        if changed:
            moved += 1
            print(f"{r['task']:8} {r['arm']:10} " + "; ".join(changed))
        r.update(new)
    result["rescored"] = time.strftime("%Y-%m-%d")
    out.write_text(json.dumps(result, indent=1) + "\n")
    after = report(result)
    print(f"{moved} rows changed")
    if after != before:
        print("before:\n" + before + "\n\nafter:")
    print(after)
    return 0


# --- main --------------------------------------------------------------------

def _interrupt(signum, _frame):
    raise KeyboardInterrupt(f"signal {signum}")


def fresh_name(out: Path) -> Path:
    """`out`, or the first `<stem>-N.json` beside it that does not exist."""
    if not out.exists():
        return out
    n = 2
    while (cand := out.with_name(f"{out.stem}-{n}{out.suffix}")).exists():
        n += 1
    return cand


def main(argv: list[str] | None = None) -> int:
    global APP
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--jobs", default=",".join(JOBS))
    ap.add_argument("--arms", default=",".join(ARMS))
    ap.add_argument("--tasks", default="", help="only these task ids")
    ap.add_argument("--model", default="sonnet")
    ap.add_argument("--out", type=Path, default=None)
    ap.add_argument("--fresh", action="store_true",
                    help="start a new results file beside an existing one instead of resuming it")
    ap.add_argument("--root", type=Path, default=None,
                    help="the scratch folder: new, empty, or one this bench made "
                         "(default: a new one under /tmp)")
    ap.add_argument("--keep", action="store_true", help="keep the scratch folder's logs and answers")
    ap.add_argument("--usage-stop", type=float, default=50.0,
                    help="stop before a task once Claude's 5-hour usage is at or above this "
                         "percent; 100 turns the check off")
    ap.add_argument("--app-agent", type=Path, default=None, metavar="DIR",
                    help="the manifest folder of an application agent to put in the job's "
                         "specialist place (one job only; see the module doc). A skill it "
                         "takes `from: installed` must be findable in the scratch Claude "
                         "folder, which has none")
    ap.add_argument("--summarize", type=Path, default=None)
    ap.add_argument("--rescore", type=Path, default=None, metavar="ROOT",
                    help="score again from a kept scratch folder's task logs into --out")
    a = ap.parse_args(argv)

    if a.summarize:
        print(report(json.loads(a.summarize.read_text())))
        return 0
    jobs = [j for j in dict.fromkeys(a.jobs.split(",")) if j]
    if a.app_agent is not None:
        if len(jobs) != 1 or jobs[0] not in JOBS:
            print("--app-agent stands in for one job's specialist: name that job with --jobs",
                  file=sys.stderr)
            return 2
        try:
            shown = Path(os.path.abspath(a.app_agent))
            if os.path.realpath(shown) != str(shown):
                raise scratch.BenchError(f"{a.app_agent} leads through a link (to "
                                         f"{os.path.realpath(shown)}); name the real folder")
            a.app_agent = shown
            ident, label = read_manifest(a.app_agent)
        except scratch.BenchError as e:
            print(e, file=sys.stderr)
            return 2
        saved = dict(roles.SPECIALISTS)
        roles.SPECIALISTS[jobs[0]] = {**roles.SPECIALISTS[jobs[0]], "id": ident, "label": label,
                                      "name": label, "tools": ""}
        APP = {"job": jobs[0], "id": ident, "label": label, "dir": a.app_agent,
               "entry": None}
        try:
            return _main(a, jobs)
        finally:
            roles.SPECIALISTS.clear()
            roles.SPECIALISTS.update(saved)
            APP = None
    return _main(a, jobs)


def _main(a, jobs: list[str]) -> int:
    if a.rescore:
        return rescore(a.rescore, a.out or HERE / "results" /
                       f"{time.strftime('%Y-%m-%d')}-{a.model}.json")

    arms = [x for x in dict.fromkeys(a.arms.split(",")) if x]
    bad = [x for x in arms if x not in ARMS + EXTRA_ARMS] + [j for j in jobs if j not in JOBS]
    if bad:
        print(f"unknown job or arm: {', '.join(bad)}", file=sys.stderr)
        return 2
    only = {t for t in a.tasks.split(",") if t}
    every = tasks.jobs()
    if "files" in jobs and not every["files"]:
        print("skipping the files job: no file tasks (put them in "
              "bench/app-agents/files.local.json, shape: files.example.json, or name a file in "
              "AGENTVOICE_BENCH_FILES)", file=sys.stderr)
        jobs.remove("files")
    if not jobs:
        return 2
    checking = a.usage_stop < 100
    if checking and usage_pct() is None:
        print("cannot read Claude's 5-hour usage: `claude-usage` (an Omarchy tool, "
              "~/.local/bin/claude-usage) is missing or said nothing usable; pass --usage-stop 100 "
              "to run without the stop", file=sys.stderr)
        return 2
    if a.root and scratch.foreign(a.root):
        print(f"{a.root} is not empty and is not a bench scratch folder; name a new or empty "
              "one (it is deleted at the end)", file=sys.stderr)
        return 2
    try:
        scratch.bwrap()
    except scratch.BenchError as e:
        print(e, file=sys.stderr)
        return 2
    root = a.root or Path(tempfile.mkdtemp(prefix="agentvoice-appbench-"))
    root.mkdir(parents=True, exist_ok=True)
    (root / scratch.MARKER).touch()
    date = time.strftime("%Y-%m-%d")
    tag = f"-{APP['id']}" if APP else ""
    out = a.out or HERE / "results" / f"{date}-{a.model}{tag}.json"
    if a.fresh:
        out = fresh_name(out)
    result = {"date": date, "model": a.model, "machine": machine(),
              "route": "second daemon (scratch.py) in a bubblewrap sandbox, typed turns",
              "sign_in": "the real file mounted read-only inside the sandbox; never copied to disk",
              "rows": [], "stopped": ""}
    if APP:
        # The label goes in before anything can fail: a results file written
        # from here on, a stopped run included, says whose rows it holds.
        result["app_agent"] = {"id": APP["id"], "job": APP["job"], "dir": str(APP["dir"]),
                               "fingerprint": None}
    if out.exists():
        before = json.loads(out.read_text())
        was = (before.get("app_agent") or {}).get("id")
        if was != (APP["id"] if APP else None):
            print(f"{out} holds rows for {was or 'the hand-made specialists'}, this run is for "
                  f"{APP['id'] if APP else 'the hand-made specialists'}: name another --out, or "
                  "use --fresh", file=sys.stderr)
            return 2
        result["rows"] = before.get("rows", [])
        print(f"resuming {out}: {len(result['rows'])} rows already there, not run again "
              "(--fresh starts a new file)", flush=True)
    done = {(r["task"], r["arm"]) for r in result["rows"]}
    s = scratch.Scratch(root, {}, {}, {spec["id"]: spec["tools"]
                                       for job, spec in roles.SPECIALISTS.items()
                                       if not (APP and APP["job"] == job)})
    print(f"scratch folder: {root}", flush=True)
    old = {sig: signal.signal(sig, _interrupt) for sig in (signal.SIGTERM, signal.SIGHUP)}
    try:
        if APP is not None:
            prepare_app_agent(s, APP["job"], a.model)
            result["app_agent"]["fingerprint"] = APP["entry"]["fingerprint"]
            print(f"application agent {APP['id']} approved in the scratch store "
                  f"({APP['entry']['fingerprint']})", flush=True)
        for job in jobs:
            for task in every[job]:
                if only and task["id"] not in only:
                    continue
                for arm in arms:
                    if (task["id"], arm) in done:
                        continue
                    pct = usage_pct() if checking else None
                    if checking and (pct is None or pct >= a.usage_stop):
                        result["stopped"] = (f"Claude 5-hour usage at {pct}% before "
                                             f"{task['id']} {arm}")
                        print(result["stopped"], flush=True)
                        raise KeyboardInterrupt
                    row = run_one(s, arm, job, task, a.model)
                    result["rows"].append(row)
                    done.add((task["id"], arm))
                    print(f"{task['id']:8} {arm:10} {'right' if row['right'] else 'WRONG':5} "
                          f"first {_fmt(row['first_s'], 's'):>6} answer {_fmt(row['done_s'], 's'):>6} "
                          f"fresh {_fmt(row['fresh_in']):>7} total {_fmt(row['total']):>8} "
                          f"asked {row['asked']}", flush=True)
                    out.parent.mkdir(parents=True, exist_ok=True)
                    out.write_text(json.dumps(result, indent=1) + "\n")
    except (scratch.BenchError, scratch.Refused) as e:
        # A sign-in about to expire, a daemon that would not build, a
        # secret-named link: stop and keep what was measured.
        result["stopped"] = f"bench error: {str(e)[:2000]}"
        print(result["stopped"], file=sys.stderr, flush=True)
    except KeyboardInterrupt as e:
        if str(e).startswith("signal"):
            result["stopped"] = result["stopped"] or f"stopped by {e}"
            print(result["stopped"], flush=True)
    finally:
        # Nothing interrupts the cleanup itself.
        for sig in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
            signal.signal(sig, signal.SIG_IGN)
        try:
            s.stop()
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(json.dumps(result, indent=1) + "\n")
            if a.keep:
                print(f"kept: {root}", flush=True)
            else:
                scratch.wipe(root)
        finally:
            for sig, handler in old.items():
                signal.signal(sig, handler)
            signal.signal(signal.SIGINT, signal.default_int_handler)
    print(report(result))
    print(f"results: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
