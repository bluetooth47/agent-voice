"""A stand-in for `sounddevice` that has no microphone and no speaker.

The application agent bench runs a second Agent Voice daemon beside the real
one (scratch.py). That daemon must never open the microphone, and must never
play a sound through the person's speakers. Both go through `sounddevice`, so
the bench puts this module in `sys.modules["sounddevice"]` before the daemon
imports anything (daemon_shim.py), and the real PortAudio is never loaded in
that process at all.

- Every input stream refuses to open. The daemon then runs on silence of its
  own making (`Daemon._microphone`: "no microphone ... typed messages still
  work"), which is the route typed turns take.
- Every output stream accepts what it is given and drops it.
- Anything else that would touch a device raises.
"""
from __future__ import annotations

#: Read by daemon_shim.py at exit, to prove this module was the one in use.
BENCH_FAKE = True


class PortAudioError(Exception):
    pass


class CallbackStop(Exception):
    pass


class CallbackAbort(Exception):
    pass


class _Default:
    device = (None, None)
    samplerate = None
    channels = (1, 1)
    dtype = ("int16", "int16")
    latency = ("low", "low")


default = _Default()


class _NoInput:
    def __init__(self, *_args, **_kwargs):
        raise PortAudioError("bench: no microphone in the application agent bench")


RawInputStream = InputStream = _NoInput


class _Drop:
    """An output stream that plays nothing."""

    def __init__(self, *_args, callback=None, finished_callback=None, **_kwargs):
        self._finished = finished_callback
        self.active = False
        self.stopped = True
        self.closed = False

    def __enter__(self):
        self.start()
        return self

    def __exit__(self, *_exc):
        self.close()
        return False

    def start(self):
        # Played in no time: a caller waiting for `active` to drop (Chimes.
        # settle) is not kept waiting for a sound nobody hears.
        self.active, self.stopped = False, True

    def stop(self, *_args, **_kwargs):
        self.active, self.stopped = False, True

    abort = stop

    def close(self, *_args, **_kwargs):
        self.stop()
        self.closed = True
        if self._finished is not None:
            try:
                self._finished()
            except Exception:       # noqa: BLE001 -- a stand-in never raises from close
                pass

    def write(self, data):
        return False            # never underflowed

    @property
    def write_available(self):
        return 1 << 16


RawOutputStream = OutputStream = _Drop


def query_devices(*_args, **_kwargs):
    return []


def check_input_settings(*_args, **_kwargs):
    raise PortAudioError("bench: no microphone in the application agent bench")


def check_output_settings(*_args, **_kwargs):
    return None


def rec(*_args, **_kwargs):
    raise PortAudioError("bench: no microphone in the application agent bench")


def play(*_args, **_kwargs):
    return None


def wait(*_args, **_kwargs):
    return None


def stop(*_args, **_kwargs):
    return None


def sleep(msec):
    import time
    time.sleep(msec / 1000)
