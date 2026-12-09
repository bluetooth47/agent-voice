"""The single-agent state file, against a recording made before M1.

Multi-agent M1 added `cards` and `floor` and promised that with extra
agents off every old field is what it was. A test that compares the code
with itself (cards stubbed out) cannot see a change in the code both halves
share -- `_compose`, its locked branch, the extra recomposes M1 added -- so
this one compares with what the daemon actually wrote before M1: one fixed
single-agent script on the frame loop's fake clock (wake, capture, a tool,
a two-sentence reply, open mic on and off, a lock with a speaking publish
carrying timings and a window, the unlock), recorded at 618afdf into
`tests/fixtures/readout/before-m1-single.json` and replayed here.

Allowed to differ, and nothing else:

- `cards` and `floor`, which did not exist, and `talk_over` (M6), which
  did not either: whether talking over a reply works now, never words;
- a locked payload's `ms`, `audio_s`, `latency_ms` and `window`: M1 made the
  locked payload an allow-list (hud_cards.strip_for_lock), and those were
  the turn's timings and window riding along behind the lock screen;
- noise that is not the code's: `service` (the process's memory) and
  `limit_hits.date` (today's real date, read when the daemon is built).

Repeated writes are collapsed after that, since a payload that differed
only in an allowed field is a write the new code rightly does not make.
M3, M12 and M6 all change wake_listen.py; a difference here that is meant
is re-recorded (below) and said in the commit, not loosened.

To record again, from a checkout of the commit that is the "before":
    AGENTVOICE_RECORD_BEFORE=/path/out.json python -m pytest -p no:cacheprovider \\
        tests/test_before_m1.py
"""
from __future__ import annotations

import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RECORDING = ROOT / "tests" / "fixtures" / "readout" / "before-m1-single.json"

#: Fields of a locked payload M1 deliberately stopped writing.
LOCKED_DROPPED = ("ms", "audio_s", "latency_ms", "window")


class ToolAgent:
    """Starts a tool, then answers in two sentences."""

    name, remembers, levels = "claude", True, ("ask", "edits", "trusted")

    def send(self, text, session_id=None):
        from adapters.base import Chunk
        yield Chunk(tool="Read")
        yield Chunk(text="Two things today. ", session_id="s-1")
        yield Chunk(text="The review is at two. ")

    def posture(self, level):
        return level

    def cancel(self):
        pass

    def prepare(self, *a, **k):
        pass


def _run(d, monkeypatch) -> list:
    import frame_loop
    d.agent = ToolAgent()
    d._main.agent = d.agent
    clock = frame_loop.Clock()
    clock.now = 1796731200.0               # 2026-12-08 12:00 UTC, fixed
    pipe = frame_loop.Pipe(feed_wake=frame_loop.wake_on(4))
    items = [frame_loop.QUIET] * 3 + [frame_loop.LOUD] * 4 + [frame_loop.QUIET] * 8
    items += [frame_loop.QUIET] * 20
    items += [lambda: d.start_open_mic(d._main, say=False)]
    items += [frame_loop.QUIET] * 4
    items += [lambda: d.end_open_mic("turned off")]
    items += [frame_loop.QUIET] * 4
    items += [lambda: setattr(d, "locked", True), lambda: d._publish()]
    items += [lambda: d.state.publish("speaking", transcript="locked words", reply="x",
                                      ms=12, audio_s=1.0, latency_ms=5, window="followup")]
    items += [lambda: setattr(d, "locked", False), lambda: d._publish()]
    items += [frame_loop.QUIET] * 4
    payloads, _ = frame_loop.drive(d, monkeypatch, items, pipe=pipe, clock=clock)
    return json.loads(json.dumps(payloads, default=str))


def _normal(payloads) -> list:
    out = []
    for t, p in payloads:
        p = {k: v for k, v in p.items()
             if k not in ("cards", "floor", "talk_over", "service")}
        if isinstance(p.get("limit_hits"), dict):
            p["limit_hits"] = {k: v for k, v in p["limit_hits"].items() if k != "date"}
        if p.get("state") == "locked":
            p = {k: v for k, v in p.items() if k not in LOCKED_DROPPED}
        if out and out[-1][1] == p:
            continue
        out.append([round(float(t), 3), p])
    return out


def test_one_agent_writes_what_it_wrote_before_m1(daemon, monkeypatch):
    payloads = _run(daemon, monkeypatch)
    record = os.environ.get("AGENTVOICE_RECORD_BEFORE")
    if record:
        Path(record).write_text(json.dumps(payloads, indent=0) + "\n")
        return
    before = _normal(json.loads(RECORDING.read_text()))
    now = _normal(payloads)
    assert [p["state"] for _, p in now] == [p["state"] for _, p in before]
    for (t_new, new), (t_old, old) in zip(now, before):
        assert t_new == t_old, (new["state"], t_new, t_old)
        changed = sorted(k for k in set(new) | set(old) if new.get(k) != old.get(k))
        assert new == old, (new["state"], changed)
    # And the new fields are there on every unlocked payload, one card at most.
    for _, p in payloads:
        if p["state"] != "locked":
            assert "cards" in p and "floor" in p
            assert len(p["cards"]) <= 1
            # M6: no headset known and bargeIn off, the default.
            assert p["talk_over"] == {"available": False, "why": "unknown"}
        else:
            assert "cards" not in p and "floor" not in p and "talk_over" not in p


def test_the_recording_shows_what_it_is_meant_to():
    """The script reached every step: a guard against re-recording a run
    that stopped early."""
    states = [p["state"] for _, p in json.loads(RECORDING.read_text())]
    for state in ("capture", "transcribing", "thinking", "speaking", "followup", "locked"):
        assert state in states, state
    payloads = [p for _, p in json.loads(RECORDING.read_text())]
    assert any(p.get("open_mic") for p in payloads), "open mic never on"
    assert any(p["state"] == "locked" and "ms" in p for p in payloads), \
        "no locked payload carrying the timings M1 drops"
