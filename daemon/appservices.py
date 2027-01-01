"""What runs in the daemon for application agents: the file index, the
watches, opening what an agent made (the app agents v2 contract, section 10).

A service is one object, registered as its module is imported:

    appservices.register(service)

with any of these methods, none of them required:

    start(daemon)  poll(now)  locked(on)  changed(agent_id)  stop()
    turn_ended(agent_id, began, how, wrote) -> an activity fact, or None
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
MODULES = ("hold", "appindex", "appwatch", "app_open")
POLL_S = 1.0
NOT_BUILT = "This Agent Voice can't do that yet"

#: Held while modules are imported.
LOADING = threading.RLock()
#: What the module being read has registered so far, None when none is.
_staged: list | None = None
#: Whose modules are being read now, by the thread that holds LOADING.
_reading: set[str] = set()
_services: list = []
_loaded = False
_queue: "queue.SimpleQueue | None" = None
_thread: threading.Thread | None = None


def _say(what: str) -> None:
    print(f"agentvoice: application agent services: {what}", file=sys.stderr, flush=True)


def load_once(module, names) -> bool:
    """Read `names` for `module` (this one, or apptools) the first time it is
    asked. Another thread asking meanwhile waits until all of it is there; the
    thread reading a module goes on with what there was before. After a while
    the wait ends: a module that waits, as it is read, for a thread that wants
    what is being read would wait for ever. False then: what there is is not
    known, which is not the same as nothing."""
    if module._loaded and not _reading:
        return True
    if not LOADING.acquire(timeout=5.0):
        return False
    try:
        if not module._loaded and module.__name__ not in _reading:
            _reading.add(module.__name__)
            try:
                load_modules(names)
                module._loaded = True
            finally:
                _reading.discard(module.__name__)
        return True
    finally:
        LOADING.release()


def load_modules(names, say=_say) -> None:
    """Import each module by name. One that is not there is passed over; one
    that fails to import is said and left out. For apptools too."""
    import apptools
    global _staged
    outer = _staged, apptools._staged       # this may be asked for by a module being read
    for name in names:
        # What it registers is kept to one side until all of it was read, so
        # nobody is handed half of a module, or one that broke.
        _staged, apptools._staged = [], {}
        try:
            importlib.import_module(name)
            _services.extend(s for s in _staged if s not in _services)
            apptools._tools.update(apptools._staged)
        except ModuleNotFoundError as e:
            if e.name != name:
                say(f"{name} left out ({type(e).__name__})")
        except Exception as e:  # noqa: BLE001
            say(f"{name} left out ({type(e).__name__})")
        finally:
            _staged, apptools._staged = outer


def register(service) -> None:
    into = _services if _staged is None else _staged
    if service not in _services and service not in into:
        into.append(service)


def _load() -> None:
    load_once(sys.modules[__name__], MODULES)


def _all() -> list:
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
    q = _queue
    if q is None:
        return
    wrote = list(wrote)

    def finish():
        recorded = appactivity.record(agent_id, title, facts, who, how)
        for service in _all():
            # Another agent's turn opens nothing on the person's screen.
            fact = _call(service, "turn_ended", agent_id, began, how,
                         wrote if who == "you" else [])
            if recorded and isinstance(fact, str) and fact:
                appactivity.add_fact(agent_id, fact)

    q.put(finish)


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
