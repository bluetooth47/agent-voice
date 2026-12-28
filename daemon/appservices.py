"""What runs in the daemon for application agents: the file index, the
watches, opening what an agent made (the app agents v2 contract, section 10).

A service is one object, registered as its module is imported:

    appservices.register(service)

with any of these methods, none of them required:

    start(daemon)  poll(now)  locked(on)  changed(agent_id)  stop()
    turn_ended(agent_id, began, how, wrote)
    act(does, agent_id, item) -> (ok, said), or None when it is not its to do
    status(agent_id) -> dict

All but `act` and `status` run on one thread of their own, in order, so a slow
one never holds up the microphone. `poll` comes about once a second. `act` runs
on the thread that asked. `status` is run by the CLI, in another process: it
reads files only. What it may hold:

    {"index.rebuild": {"text", "busy", "problem"},          # by `does`
     "items": {watch id: {"state", "tone", "since", "cannot"}}}

One that raises is logged by its kind and counted as a refusal; it never stops
the daemon.
"""
from __future__ import annotations

import importlib
import queue
import sys
import threading
import time

#: Imported by name; one that is not there yet is simply not there.
MODULES = ("appindex", "appwatch", "app_open")
POLL_S = 1.0
NOT_BUILT = "This Agent Voice can't do that yet"

#: Held while modules are imported, so nobody sees half of what one registers.
LOADING = threading.RLock()
_services: list = []
_loaded = False
_queue: "queue.SimpleQueue | None" = None
_thread: threading.Thread | None = None


def _say(what: str) -> None:
    print(f"agentvoice: application agent services: {what}", file=sys.stderr, flush=True)


def load_modules(names, say=_say) -> None:
    """Import each module by name. One that is not there is passed over; one
    that fails to import is said and left out. For apptools too."""
    import apptools
    for name in names:
        kept, tools = list(_services), dict(apptools._tools)
        try:
            importlib.import_module(name)
            continue
        except ModuleNotFoundError as e:
            if e.name != name:
                say(f"{name} left out ({type(e).__name__})")
        except Exception as e:  # noqa: BLE001
            say(f"{name} left out ({type(e).__name__})")
        # Left out is left out whole: nothing it registered before it broke.
        _services[:] = kept
        apptools._tools.clear()
        apptools._tools.update(tools)


def register(service) -> None:
    if service not in _services:
        _services.append(service)


def _load() -> None:
    global _loaded
    with LOADING:
        if not _loaded:
            load_modules(MODULES)
            _loaded = True


def _all() -> list:
    """The services there are, never half of what a module being read adds."""
    with LOADING:
        return list(_services)


def _call(service, name: str, *args):
    """One service's method: its answer, or None when it has none or broke."""
    try:
        fn = getattr(service, name, None)
        return None if fn is None else fn(*args)
    except Exception as e:  # noqa: BLE001 -- see the top of the file
        _say(f"{type(service).__name__}.{name} failed ({type(e).__name__})")
        return None


def start(daemon) -> None:
    """In the daemon, once: every service started, and their thread."""
    global _queue, _thread
    if _thread is not None:
        return
    _load()
    _queue = queue.SimpleQueue()        # its put may come from anywhere, a signal included
    _thread = threading.Thread(target=_run, args=(daemon, _queue), name="app-services",
                               daemon=True)
    _thread.start()


def _run(daemon, q) -> None:
    for s in _all():
        _call(s, "start", daemon)
    due = time.monotonic() + POLL_S
    while True:
        try:
            got = q.get(timeout=max(0.0, due - time.monotonic()))
        except queue.Empty:
            due = time.monotonic() + POLL_S
            for s in _all():
                _call(s, "poll", time.time())
            continue
        if got is None:
            for s in _all():
                _call(s, "stop")
            return
        if callable(got):
            _guarded(got)
            continue
        for s in _all():
            _call(s, *got)


def _post(name: str, *args) -> None:
    if _queue is not None:
        _queue.put((name, *args))


def locked(on: bool) -> None:
    _post("locked", bool(on))


def changed(agent_id) -> None:
    """Its choices, its watches or its approval were changed."""
    _post("changed", agent_id)


def turn_ended(agent_id, began, how, wrote) -> None:
    _post("turn_ended", agent_id, began, how, list(wrote))


def turn_over(agent_id, began, how, wrote, title, facts, who) -> None:
    """A turn ended (appturns): its line for the page, then every service."""
    import appactivity
    if _queue is not None:
        _queue.put(lambda: appactivity.record(agent_id, title, facts, who, how))
        turn_ended(agent_id, began, how, wrote)


def _guarded(fn) -> None:
    try:
        fn()
    except Exception as e:  # noqa: BLE001
        _say(f"a note could not be kept ({type(e).__name__})")


def act(does, agent_id, item) -> tuple[bool, str]:
    """Carry out one `does` now: (done, what to say). Nobody to do it, or one
    that breaks, is a refusal."""
    for s in _all():
        got = _call(s, "act", does, agent_id, item)
        if isinstance(got, tuple) and len(got) == 2 and isinstance(got[1], str):
            return got[0] is True, got[1]
    return False, NOT_BUILT


def status(agent_id) -> dict:
    """Every service's words about this agent, for the page."""
    _load()
    out: dict = {}
    for s in _all():
        got = _call(s, "status", agent_id)
        for k, v in got.items() if isinstance(got, dict) else ():
            if isinstance(v, dict):
                out.setdefault(k, {}).update(v)
    return out


def stop(wait_s: float = 2.0) -> None:
    """The daemon is ending: what is queued, then each service's own stop, on
    their thread, so never beside something it is still doing. Waited for no
    longer than `wait_s`: one that hangs does not keep the daemon up."""
    global _queue, _thread
    thread, q, _thread, _queue = _thread, _queue, None, None
    if thread is None:
        return
    q.put(None)
    thread.join(wait_s)
