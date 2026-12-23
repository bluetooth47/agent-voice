#!/usr/bin/env python3
"""Multi-agent M1: payload bytes and state-file writes a second with four
agents busy (bench/FINDINGS.md section 62).

Drives the real Daemon._compose and StateFile of the checkout named on the
command line (default: this one) through a scripted 74-second timeline on a
simulated clock: each of four agents starts thinking two seconds after the
last, says a progress line every four seconds while it waits, then speaks
eight sentences two seconds apart, one agent at a time; optionally with the
run loop's level meter publishing at its real rule. Writes are counted
after StateFile's own deduplication. Run it against the commit before M1
and after, and compare:

    python3 -I bench/card_payload.py /path/to/checkout-before
    python3 -I bench/card_payload.py

Writes only into a scratch runtime folder; reads nothing real.
"""
import json
import atexit
import os
import random
import shutil
import statistics
import sys
import tempfile
import threading
import time
from pathlib import Path

os.environ["XDG_RUNTIME_DIR"] = tempfile.mkdtemp(prefix="agentvoice-card-bench-")
# Removed at exit (G3: a scratch folder left in /tmp by every run).
atexit.register(shutil.rmtree, os.environ["XDG_RUNTIME_DIR"], ignore_errors=True)
os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
sys.dont_write_bytecode = True
ROOT = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "daemon"))

import wake_listen  # noqa: E402
from crew import Persona, View  # noqa: E402
from runtime import DEFAULTS, Config, StateFile  # noqa: E402


def config():
    c = Config.__new__(Config)
    c._values = {**DEFAULTS, "echoTailMs": 0}
    c._stamps, c.source = (), "bench"
    return c


class Agent:
    name, remembers, levels = "claude", True, ("ask", "edits", "trusted")

    def posture(self, level):
        return level

    def send(self, *a, **k):
        return iter(())

    def cancel(self):
        pass


def run(level_meter: bool, scale: int) -> dict:
    d = wake_listen.Daemon(config(), pipe=None, state=StateFile(), speaker=None, agent=Agent())
    d.fresh_config = d.watched_config = lambda: d.cfg
    d.enabled, d.locked, d.yielded = True, False, False
    d._main.name, d._main.label = "theo", "Theo"
    for n in ("sora", "hazel", "juno"):
        d.crew[n] = Persona(n, {"name": n, "id": n, "label": n.title()})
    agents = [d._main, *d.crew.values()]
    gate = threading.Event()
    for p in agents:
        p.thread = threading.Thread(target=gate.wait, daemon=True)
        p.thread.start()
    sizes = []
    real = d.state._write

    def write(state, extra):
        before = d.state._last
        real(state, extra)
        if d.state._last is not before:
            sizes.append(len(json.dumps(d.state._last)))
    d.state._write = write
    events = []
    for i, p in enumerate(agents):
        ask = f"Agent {i}, please look into the build failure from this morning. " * scale
        events.append((i * 2.0, p, "thinking", {"transcript": ask.strip(), "reply": ""}))
        start = 10 + i * 16
        for k in range(int(start - i * 2) // 4):
            events.append((i * 2.0 + 4 * (k + 1), p, "thinking",
                           {"reply": f"Reading the logs, step {k}. " * scale}))
        reply = ""
        for k in range(8):
            reply = (reply + " " + f"Sentence {k} from agent {i}, about as long as a spoken one "
                     "runs. " * scale).strip()
            events.append((start + 2 * k, p, "speaking", {"reply": reply}))
        events.append((start + 16, p, "thinking", {"reply": reply}))
    end = 10 + 4 * 16
    if level_meter:
        rnd, level = random.Random(7), -50.0
        for f in range(end * 10):
            level = max(-70.0, min(-20.0, level + rnd.choice((-3, -1, 0, 1, 3))))
            events.append((f / 10, None, "level", level))
    events.sort(key=lambda e: e[0])
    shown, t0 = 99.0, time.perf_counter()
    for _, p, kind, data in events:
        if kind == "level":
            if abs(data - shown) > 1.5:
                shown = data
                d._publish(level_db=data)
        else:
            View(p, d._recompose).publish(kind, **{**(p.last or {}), **data})
    took = time.perf_counter() - t0
    gate.set()
    return {"writes": len(sizes), "secs": end, "p50": statistics.median(sizes),
            "max": max(sizes), "us": took / len(events) * 1e6}


print(f"checkout: {ROOT}")
for meter in (False, True):
    for scale in (1, 3):
        r = run(meter, scale)
        print(f"  meter {'on ' if meter else 'off'} words x{scale}: {r['writes']} writes in "
              f"{r['secs']} s = {r['writes'] / r['secs']:.1f}/s, bytes p50 {r['p50']:.0f} "
              f"max {r['max']}, {r['us']:.0f} us a publish call")
