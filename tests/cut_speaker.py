"""A real `runtime.Speaker`, with no model, no numpy and no sound card,
whose lines can be cut half-way (multi-agent M12).

Required speech -- a pass's or a delegation's disclosure -- is judged heard
by what the speaker reports about its own playback (`last_outcome`), so the
tests that hold that rule drive the real `Speaker.say()` loop rather than a
fake that claims an outcome. Only the two things a test machine cannot be
relied on to have are replaced: the PortAudio stream (`sounddevice`, put in
`sys.modules` for the test) and Piper's render, which is the one place
`say()` reaches numpy. A sentence arrives as one chunk, as Piper's does, and
`say()` slices it itself.

`cut_at` is a fraction of each line: when that share of the line's slices
has been written, `cancel()` is called -- a cut that touches no daemon flag,
which is the case the old inference got wrong. None plays every line out.
"""
from __future__ import annotations

import sys
import threading
import types

import runtime

RATE = 22050


class Stream:
    """What sounddevice.OutputStream gives back, as far as say() uses it."""

    def __init__(self, owner):
        self.owner = owner
        self.writes: list[int] = []
        self.aborted = 0

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def write(self, pcm):
        self.writes.append(len(pcm))
        self.owner._wrote()

    def abort(self):
        self.aborted += 1


class CutSpeaker(runtime.Speaker):
    def _render(self, job) -> None:
        # Piper's chunking, without numpy: one sentence, one chunk.
        pcm = memoryview(b"\x00\x01" * int(self.seconds * RATE)).cast("h")
        with self._ahead():
            job.chunks.append(pcm)
            job.done = True
            self._cond.notify_all()

    def say(self, text, watch=None):
        self.line_writes = 0
        self.lines += 1
        return super().say(text, watch)

    def _wrote(self) -> None:
        self.line_writes += 1
        if self.cut_at is not None and self.line_writes == max(1, int(self.cut_at * self.slices)):
            self.cut += 1           # the lines cut so far
            self.cancel()

    @property
    def slices(self) -> int:
        """How many writes one whole line takes."""
        per = max(1, int(RATE * runtime.SLICE_MS / 1000))
        return -(-int(self.seconds * RATE) // per)


def cut_speaker(monkeypatch, cut_at: float | None = 0.5, seconds: float = 1.0,
                name: str = "fake") -> CutSpeaker:
    stream_holder: list[Stream] = []
    fake_sd = types.ModuleType("sounddevice")

    def output_stream(**kw):
        stream = Stream(sp)
        stream_holder.append(stream)
        return stream
    fake_sd.OutputStream = output_stream
    monkeypatch.setitem(sys.modules, "sounddevice", fake_sd)

    sp = CutSpeaker.__new__(CutSpeaker)
    sp._voice = types.SimpleNamespace(config=types.SimpleNamespace(sample_rate=RATE))
    sp._rate = RATE
    sp._stop = threading.Event()
    sp.name = sp.requested = name
    sp.seconds, sp.cut_at = seconds, cut_at
    sp.lines = sp.cut = sp.line_writes = 0
    sp.streams = stream_holder
    return sp
