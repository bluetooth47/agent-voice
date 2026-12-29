"""Stands in for the sound library: there is no microphone and no speaker.
The daemon says so and runs on typed messages, as on a machine without one."""


def _none(*_a, **_k):
    raise OSError("the try-out has no sound devices")


RawInputStream = RawOutputStream = InputStream = OutputStream = _none


class CallbackStop(Exception):
    pass


def query_devices(*_a, **_k):
    return []
