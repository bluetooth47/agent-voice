"""The real frame loop (`Daemon.run`) over a microphone that delivers a frame
every 200 ms in real time, while the index is built, searched and purged in the
same process: the loop is never more than one frame late."""
from __future__ import annotations

import os
import struct
import sys
import threading
import time

import index_help as ih

FRAME_S = 0.2
SAMPLES = 3200


class Done(Exception):
    pass


def test_the_frame_loop_keeps_up_while_the_index_works(tmp_path, monkeypatch, daemon):
    import wake_listen
    # The worker drives the index itself. Starting the global service too would
    # give the same database two writers and outlive the made-up home.
    monkeypatch.setattr(wake_listen.appservices, "start", lambda daemon: None)

    world = ih.World(tmp_path, monkeypatch)
    # A bigger number for a timing run by hand.
    many = int(os.environ.get("AGENTVOICE_INDEX_BENCH_FILES", "1500"))
    for i in range(many):
        world.file(f"Documents/d{i % 30}/f{i}.txt",
                   f"zqkvload word{i} " + "the quick brown fox jumps " * 400)
    delivered: dict[int, float] = {}
    late: list[float] = []
    stop = threading.Event()
    state = {"phase": "", "error": None}

    class Stream:
        def __init__(self, **kw):
            self.cb = kw["callback"]

        def __enter__(self):
            def feed():
                n, due = 0, time.monotonic()
                while not stop.is_set():
                    n += 1
                    frame = struct.pack("<h", 0) * (SAMPLES - 2) + struct.pack("<I", n)
                    delivered[n] = time.monotonic()
                    self.cb(frame, SAMPLES, None, None)
                    due += FRAME_S
                    time.sleep(max(0.0, due - time.monotonic()))
            threading.Thread(target=feed, daemon=True).start()
            return self

        def __exit__(self, *exc):
            return False

    class Pipe:
        phrase = "hey claude"
        lead_in_ms, trailing_ms = 5000, 0
        max_utterance_ms, min_utterance_ms = 10_000, 100
        threshold_db = 0.0
        detection_threshold = 0.9
        conversation = False
        follow_up_ms = 3000
        floor_db = None
        heard_phrase = "hey claude"
        names = ("hey claude",)

        def learn_room(self, level):
            return False

        def feed_wake(self, pcm, level):
            n = struct.unpack("<I", bytes(pcm[-4:]))[0]
            late.append(time.monotonic() - delivered[n])
            if state["phase"] == "done":
                raise Done()
            return False

        def apply(self, cfg):
            pass

        def reconcile_vocab(self):
            pass

    def work():
        try:
            idx = world.index()
            state["phase"] = "build"
            idx.start()
            assert idx.sync(900)
            state["phase"] = "search"
            for _ in range(20):
                ok, text = idx.search(world.call(), {"words": "zqkvload"})
                assert ok and ".txt" in text, text
            state["phase"] = "purge"
            world.shared(*[f"~/Documents/d{i}" for i in range(20)])
            assert idx.sync(900)
        except BaseException as e:  # noqa: BLE001
            state["error"] = e
        finally:
            state["phase"] = "done"

    fake_sd = type(sys)("sounddevice")
    fake_sd.RawInputStream = lambda **kw: Stream(**kw)
    monkeypatch.setitem(sys.modules, "sounddevice", fake_sd)
    daemon.pipe = Pipe()
    daemon.enabled, daemon.locked, daemon.yielded = True, False, False
    daemon.agent.name = "stub"
    daemon.speaker.name = "stub"
    daemon.agent.posture = lambda level: f"{level} here"
    for name in ("refresh", "reconcile_lock", "reconcile_yield"):
        monkeypatch.setattr(daemon, name, lambda *a, **k: None)
    monkeypatch.setattr(wake_listen, "frame_db", lambda pcm: -99.0)
    worker = threading.Thread(target=work, daemon=True)
    worker.start()
    try:
        daemon.run(device=None)
    except Done:
        pass
    finally:
        stop.set()
        worker.join(30)
        world.stop()
    if state["error"]:
        raise state["error"]
    assert len(late) > 3
    print(f"worst {max(late) * 1000:.1f} ms over {len(late)} frames")
    assert max(late) < FRAME_S, f"worst {max(late) * 1000:.0f} ms over {len(late)} frames"
