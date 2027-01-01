"""Shared fixtures.

daemon/paths.py resolves its locations from the environment at import time,
so the XDG variables are redirected here -- before conftest imports anything
from the package -- and every test then runs against a scratch directory
instead of the developer's real one. A test that writes to
~/.local/share/agentvoice would be a bug in the test, not a feature.
"""
from __future__ import annotations

import atexit
import os
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# G3 (round 1): each test run gets a temp folder of its own, and a run that
# leaves anything behind fails (pytest_sessionfinish below). Tests that made
# temp folders and never removed them ran /tmp out of inodes (1,048,576) and
# failed random tests with ENOSPC (2026-12-21).
#
# - The process that runs the session (one process, or xdist's controller)
#   makes `agentvoice-run-XXXXXXXX` in the temp folder it was given (TMPDIR,
#   else /tmp) and points TMPDIR and tempfile.tempdir at it, so workers,
#   every child process and every bare tempfile/mktemp of a test land there.
#   It must be empty when the run ends; it is then removed.
# - Directly in /tmp (and the temp folder given), only names this project
#   makes count: other programs of the account make entries there at any
#   time (a shell's mktemp, a Rust tool's `.tmpXXXXXX`), and the listing
#   cannot tell whose an entry is. A new entry with one of _OURS fails the
#   run, but pytest's own `pytest-of-<this user>` and a configured
#   --basetemp. Another run of this suite at the same moment can trip it;
#   the check lock keeps runs apart.
# - Not seen: a leak inside a folder that was already in /tmp (it is not
#   new, and nothing walks other programs' folders).
#
#: Where short paths are made: Unix sockets (at most 107 bytes), and the
#: sandbox below, whose runtime folder holds the daemon's sockets. /tmp
#: itself, never the run's private folder, whose path may be long.
#: AGENTVOICE_TEST_SHORT_ROOT sets another (tests/test_tmp_leak_check.py's
#: inner runs: each its own, so runs side by side never see each other's).
SHORT_ROOT = os.environ.get("AGENTVOICE_TEST_SHORT_ROOT") or (
    "/tmp" if os.access("/tmp", os.W_OK | os.X_OK) else tempfile.gettempdir())
_WORKER = bool(os.environ.get("PYTEST_XDIST_WORKER"))
#: The temp folder this run was given, before it pointed TMPDIR at its own.
_GIVEN_TMP = (os.environ.get("AGENTVOICE_TEST_TMPROOT") if _WORKER else None) or \
    tempfile.gettempdir()
_WATCHED = tuple(dict.fromkeys((SHORT_ROOT, _GIVEN_TMP)))
#: The names this project's tests, bench scripts and daemon give temp
#: entries (mkdtemp prefixes, mktemp templates), and pytest's: each exactly
#: as made (G3 round 2: a bare "av" caught other programs' avahi-*).
_OURS = ("av-", "avi-", "avb-", "agentvoice-", ".agentvoice-", "narration-", "guide-",
         "pytest-of-", "record-claude.", "record-tools.", "record-skill.",
         "record-crew-out.", "record-rule.", "probe-messaging.")
#: Another run's private temp folder (G3 round 2): a run started beside this
#: one makes one directly in the same folder; its own is checked as itself.
_OTHER_RUNS = "agentvoice-run-"


def _listing(d: str) -> set[str] | None:
    try:
        return set(os.listdir(d))
    except OSError:
        return None


#: What was directly in each watched folder before this run (the controller
#: only; None for a folder that could not be listed, which fails the run).
_TMP_BEFORE = None if _WORKER else {d: _listing(d) for d in _WATCHED}

if _WORKER:
    _PRIVATE = Path(os.environ["AGENTVOICE_TEST_TMPDIR"])
else:
    _PRIVATE = Path(tempfile.mkdtemp(prefix="agentvoice-run-", dir=_GIVEN_TMP))
    os.environ["AGENTVOICE_TEST_TMPDIR"] = str(_PRIVATE)
    os.environ["AGENTVOICE_TEST_TMPROOT"] = _GIVEN_TMP
    # pytest's tmp_path root stays where it was (it keeps and prunes it
    # itself), not in the private folder.
    os.environ.setdefault("PYTEST_DEBUG_TEMPROOT", _GIVEN_TMP)
os.environ["TMPDIR"] = str(_PRIVATE)
tempfile.tempdir = str(_PRIVATE)
# Node 26 can leave a `node-compile-cache` folder in TMPDIR after a test runs
# it, which the end-of-run check counts as left behind (2026-12-22).
os.environ["NODE_DISABLE_COMPILE_CACHE"] = "1"

_SANDBOX = Path(tempfile.mkdtemp(prefix="agentvoice-tests-", dir=SHORT_ROOT))
# Removed when this process ends. Without it every run left one per xdist
# worker behind, about 226MB each with the shared fixtures, and 670 of them
# filled /tmp's per-user quota until the suite failed on "Disk quota
# exceeded" (2026-12-06). And at the session's end too (G3,
# pytest_sessionfinish): a worker's goes before it tells the controller it
# is done, and the controller's before it compares, so a sandbox left is a
# leak that is named.
atexit.register(shutil.rmtree, _SANDBOX, ignore_errors=True)


def _onnxruntime_in_the_sandbox() -> None:
    """onnxruntime's native code writes a session file, `$TMPDIR/.ses`, when
    it is imported, once per process. Imported here first, with TMPDIR
    pointed at this process's sandbox (removed with it), so the run's
    private temp folder stays strictly empty without exempting any name
    (G3 round 2). No onnxruntime: nothing to do."""
    saved = os.environ.get("TMPDIR")
    os.environ["TMPDIR"] = str(_SANDBOX)
    try:
        import onnxruntime  # noqa: F401
    except Exception:  # noqa: BLE001 -- not installed, or broken: its tests say so
        pass
    finally:
        if saved is None:
            os.environ.pop("TMPDIR", None)
        else:
            os.environ["TMPDIR"] = saved


_onnxruntime_in_the_sandbox()

# A version manager's shim (mise) keeps the list of config files the person
# trusted under XDG_STATE_HOME. Redirected below, that list vanishes while the
# shim still finds ~/.config/mise from the working directory -- so `node` and
# `python3` refuse to start and every test that runs one fails. Keep mise
# reading the person's own trust list; nothing of agentvoice's lives there.
os.environ.setdefault("MISE_STATE_DIR", str(
    Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state") / "mise"))

for var in ("XDG_DATA_HOME", "XDG_CONFIG_HOME", "XDG_RUNTIME_DIR", "XDG_STATE_HOME"):
    d = _SANDBOX / var.lower()
    d.mkdir(parents=True, exist_ok=True)
    os.environ[var] = str(d)

sys.path.insert(0, str(ROOT / "daemon"))

# paths.SHELL_JSON is computed at import time, so redirecting the XDG
# variables above only works for modules imported after it -- runtime has
# already captured the value. Rebound here, because without it the suite
# reads the developer's own settings: the permission tests then pass or fail
# according to whatever level happens to be set on the machine, which is how
# a `decide()` that answered "allow" to `rm -rf /` got a green run.
import runtime  # noqa: E402

runtime.SHELL_JSON = _SANDBOX / "shell.json"

import pytest  # noqa: E402


#: What pytest_sessionfinish found left, said by pytest_terminal_summary:
#: last, beside the counts, so the check's `tail -20` of a failed run shows
#: it.
_LEFT: list[str] = []


def _pytest_user_root() -> str:
    from _pytest.tmpdir import get_user
    return f"pytest-of-{get_user() or 'unknown'}"


def _what_was_left(config) -> list[str]:
    """Every leftover of this run, one line each: the controller's own
    sandbox, anything in the private temp folder (which is removed either
    way), a project-named entry new directly in a watched folder, and any
    folder that could not be listed or removed."""
    out: list[str] = []
    shutil.rmtree(_SANDBOX, ignore_errors=True)
    if os.path.lexists(_SANDBOX):
        out.append(f"  {_SANDBOX} (this run's own sandbox, which could not be removed)")
    try:
        left = sorted(os.listdir(_PRIVATE))
    except OSError as e:
        out.append(f"  {_PRIVATE}: this run's temp folder could not be listed ({e.strerror})")
    else:
        out += [f"  {_PRIVATE / n}" for n in left]
        shutil.rmtree(_PRIVATE, ignore_errors=True)
        if os.path.lexists(_PRIVATE):
            out.append(f"  {_PRIVATE} (this run's temp folder, which could not be removed)")
    basetemp = config.option.basetemp
    basetemp = os.path.abspath(basetemp) if basetemp else None
    mine = _pytest_user_root()
    for d, before in (_TMP_BEFORE or {}).items():
        now = _listing(d)
        if before is None or now is None:
            out.append(f"  {d}: could not be listed {'at the start' if before is None else 'now'}")
            continue
        for name in sorted(now - before):
            path = os.path.join(d, name)
            if (name.startswith(_OURS) and not name.startswith(_OTHER_RUNS)
                    and name != mine and path != basetemp and path != str(_PRIVATE)):
                out.append(f"  {path}")
    return out


@pytest.hookimpl(trylast=True)
def pytest_sessionfinish(session, exitstatus):
    """G3: the run fails when it left anything behind (above, by
    _GIVEN_TMP). A worker removes its own sandbox and compares nothing: the
    controller compares after every worker has finished. A run that failed
    already keeps its own exit status."""
    if _WORKER:
        shutil.rmtree(_SANDBOX, ignore_errors=True)     # a worker's: gone first
        return
    left = _what_was_left(session.config)
    if not left:
        return
    _LEFT[:] = [f"FAILED: this test run left {len(left)} thing{'' if len(left) == 1 else 's'} "
                f"behind (use tmp_path, or remove what a test makes):"] + left[:10] + (
                [f"  ... and {len(left) - 10} more"] if len(left) > 10 else [])
    if session.config.pluginmanager.get_plugin("terminalreporter") is None:
        for line in _LEFT:
            print(line, file=sys.stderr)
    if session.exitstatus == 0:
        session.exitstatus = pytest.ExitCode.TESTS_FAILED


@pytest.hookimpl(trylast=True)
def pytest_terminal_summary(terminalreporter):
    for line in _LEFT:
        terminalreporter.write_line(line, red=True)


@pytest.fixture(autouse=True)
def _no_app_open_processes(monkeypatch):
    """App saves exercise the opening service without touching the desktop."""
    import app_open
    monkeypatch.setattr(app_open, "Popen", lambda *a, **k: None)
    monkeypatch.setattr(app_open, "_run", lambda *a, **k: "[]")
    monkeypatch.setattr(app_open, "_dispatch", lambda *a, **k: None)


@pytest.fixture(autouse=True)
def _no_services_left_running(_no_app_open_processes):
    """`Daemon.run` starts the application agents' services and only
    wake_listen.main stops them, so a test that drives run() would leave their
    threads going: the real watch engine, on the real clock, polling every later
    test's watches (nine red in one full run, 2026-12-28)."""
    yield
    services = sys.modules.get("appservices")
    if services is not None:
        services.stop()


@pytest.fixture(autouse=True)
def _no_runner_argv(monkeypatch):
    """sys.argv is who the permission hook, the crew server and the desktop
    server guard: program, agent id, and for an application agent a caller
    word and a fingerprint (E2a). Run in one process (no xdist, as on the
    bare runner), pytest's own argv has five words, which read as a
    malformed application agent's -- denied every tool -- so every test that
    calls the hook without saying who it is would be judged by how pytest
    was started. Each test starts as the main agent's hook instead; a test
    that wants another sets its own."""
    monkeypatch.setattr(sys, "argv", [sys.argv[0] if sys.argv else "pytest"])


#: The permission hook's real init check (HPC), kept before any test stands
#: in for it.
import permission_hook as _hook  # noqa: E402
_REAL_INIT_VERDICT = _hook._init_verdict


@pytest.fixture(autouse=True)
def _app_init_checked(monkeypatch):
    """HPC: an application agent's hook denies every tool until the daemon
    that launched its CLI says the turn's init was checked and passed --
    a question put over a socket to the hook's launcher, which a hook run
    inside the test process has none of (and with no launch token it is a
    denial). Every test that calls the hook in-process as an application
    agent is about what comes after that yes, so the yes is stood in for
    here; the tests of the check itself (test_hpc_init_*) take it away with
    `real_init_check`. A hook run as its own process is never stood in for."""
    monkeypatch.setattr(_hook, "_init_verdict", lambda: ("", ""))


@pytest.fixture(autouse=True)
def _no_hook_run_yet(monkeypatch):
    """The hook is one process per tool call, and main() notes when it began:
    what is asked must be answered, and the checks after a card done, inside
    Claude Code's 60 s. A test that runs main() here left that time behind,
    so in a long run any later test on the same worker was a hook that began
    minutes ago: no time to ask, "it takes too long to check", a denial. It
    failed tests of an allow, and passed tests of a denial for the wrong
    reason, by which tests its worker had run and how long before. Each test
    starts with no hook run begun; one about the time sets its own."""
    monkeypatch.setattr(_hook, "_HOOK_STARTED", None)
    monkeypatch.setattr(_hook, "_places_until", None)


@pytest.fixture(autouse=True)
def _own_init_marks(monkeypatch):
    """HPC: each test gets init marks of its own, closed after it. The
    daemon's are one module-global InitMarks, and the first real
    ClaudeCode.send() for an application agent binds its socket at
    RUNTIME_DIR/app-init/init.sock and serves it for as long as the process
    lives -- in a test run, the rest of that xdist worker. So a later test
    that needs nobody there (test_hpc_init_hook's no-socket denial) failed
    or passed by which tests its worker ran first. A fresh InitMarks binds
    nothing until start(), so a test that never launches costs nothing."""
    from adapters import claude_code as cc
    mine = cc.InitMarks()
    monkeypatch.setattr(cc, "INIT_MARKS", mine)
    yield mine
    mine.close()


@pytest.fixture
def searches_judged(monkeypatch):
    """The checks of a Glob or a Grep that stood before both tools were refused
    by name to every agent (permission_hook.SEARCH_REFUSED), as if neither
    were: they are kept behind it, for a tool that is ever let back in."""
    from adapters.claude_code import ClaudeCode
    monkeypatch.setattr(_hook, "SEARCH_REFUSED", frozenset())
    monkeypatch.setattr(ClaudeCode, "APP_BUILTINS", {
        **ClaudeCode.APP_BUILTINS, "read": ("Read", "Glob", "Grep", "NotebookRead")})


@pytest.fixture
def real_init_check(monkeypatch):
    """The hook's own init check, not _app_init_checked's stand-in."""
    monkeypatch.setattr(_hook, "_init_verdict", _REAL_INIT_VERDICT)


@pytest.fixture(autouse=True)
def _no_sound_server(monkeypatch):
    """Where the sound is going is a fact about the machine running the
    suite, so no test asks it. Barge-in on a headset is on by default, and
    without this every refresh() a test drives would spawn the developer's
    own pactl -- passing or failing by whether their headphones were on.
    test_headset keeps a reference to the real function for its own cases."""
    import headset
    monkeypatch.setattr(headset, "default_output", lambda: None)


@pytest.fixture(autouse=True)
def _no_recorder_probe(monkeypatch):
    """Whether another program is recording is a fact about the machine
    running the suite too. A command found inside a sentence asks before it
    fires (phase M4, `Daemon.recording_elsewhere`), and without this every
    such test would run the developer's pw-dump -- passing or failing by
    whether they were dictating. test_commands keeps the real methods."""
    import wake_listen
    monkeypatch.setattr(wake_listen.Daemon, "recording_elsewhere",
                        lambda self: False)
    # And whether the screen is locked: asked afresh before a command fires,
    # it would otherwise ask the compositor of whoever runs the suite.
    monkeypatch.setattr(wake_listen.Daemon, "locked_now",
                        lambda self: self.locked)


@pytest.fixture(autouse=True)
def _no_real_cli_settings(monkeypatch, tmp_path_factory):
    """Which MCP servers and CLIs are on a machine is a fact about the
    machine too (phase M10, tooldetect.py). Without this a catalog, a Codex
    argv or a delivery would read the developer's own ~/.claude.json,
    ~/.codex/config.toml and PATH, and pass or fail by what they have
    installed -- on a runner, nothing. A test that wants something there
    sets these itself (a test's own setenv wins), or passes roots and a
    PATH to tooldetect directly."""
    base = tmp_path_factory.mktemp("cli-settings")
    (base / "claude").mkdir()
    (base / "codex").mkdir()
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(base / "claude"))
    monkeypatch.setenv("CODEX_HOME", str(base / "codex"))
    import tooldetect
    monkeypatch.setattr(tooldetect, "default_path", lambda: "")
    tooldetect._MEMO.clear()
    # Phase M11: the skills the CLIs find by themselves come from the same
    # two homes, and from ~/.agents/skills, which is pointed here as well.
    (base / "agents-skills").mkdir()
    import skillscan
    monkeypatch.setattr(skillscan, "agents_dir", lambda r: base / "agents-skills")


@pytest.fixture(autouse=True)
def _no_model_list_refresh(monkeypatch, tmp_path_factory):
    """Antigravity's and Gemini's model lists come from running the CLI
    (listed_models.py), which asks Google's server. Without this, any test
    that publishes the daemon's state would start `agy models` on the
    developer's machine and read their cached list. Nothing is run and the
    cache is empty; a test that wants either sets its own."""
    from adapters import listed_models
    # The module's own folder, not XDG_CACHE_HOME: mise keeps its cache there,
    # and an empty one made every `node` the page tests run take 30 s.
    cache = tmp_path_factory.mktemp("cache")
    monkeypatch.setattr(listed_models, "cache_dir", lambda: cache)
    monkeypatch.setattr(listed_models.ListedModels, "_spawn", lambda self: None)


@pytest.fixture(autouse=True)
def _no_box_tried(monkeypatch):
    """Whether typing is safe asks whether Antigravity's closed box works here,
    and has one made to find out: a real unit of the developer's systemd."""
    import agy_sandbox
    monkeypatch.setattr(agy_sandbox, "try_soon", lambda *a, **k: None)


@pytest.fixture(autouse=True)
def _confirmed_as_saved(request, monkeypatch):
    """Hold and show (hold.py): what the person did not confirm on a page does
    not count, so a test that writes a level, a link or an approval into its
    settings would have none. Here everything saved is as if they had. Whether
    it holds is what the modules that say HOLD_IS_REAL are for
    (tests/test_hold.py and its neighbours); in a process a test starts, it is
    always real."""
    if getattr(request.module, "HOLD_IS_REAL", False):
        return
    import hold

    def judge(agent_id, entry, now):
        if not isinstance(entry, dict) or entry.get("id") != agent_id:
            return hold.Judged(why="you have not approved it")
        level = entry.get("level")
        return hold.Judged(True, "", level if level in hold.LEVELS else "ask",
                           entry.get("askAnyway") is not None)

    monkeypatch.setattr(hold, "counting", lambda values: dict(values))
    monkeypatch.setattr(hold, "judge", judge)
    monkeypatch.setattr(hold, "unconfirmed", lambda *a: [])
    monkeypatch.setattr(hold, "waits", lambda agent_id: False)


@pytest.fixture(autouse=True)
def _no_desktop_notifications(monkeypatch):
    """Notifications are the person's desktop, not the suite's (master plan
    M27). Without this every collaboration test whose delegation finished
    with report_back ran the real notify-send -- four popups on the desktop
    per suite run until it was noticed in the notification history -- and
    asked the real shell whether notifications were silenced. Nothing is run
    now, as on a machine with neither; a test that wants to watch the
    command passes its own `run`."""
    import announce

    def nothing(argv, **kw):
        raise FileNotFoundError(argv[0])
    monkeypatch.setattr(announce, "_run", nothing)


@pytest.fixture(autouse=True)
def guide_file(monkeypatch, tmp_path):
    """What the Guide lights is published in $XDG_RUNTIME_DIR/agentvoice/
    guide.json, which the live overlay watches (walkthrough plan W4). A
    suite that wrote there would light controls on the desktop of whoever
    runs it: every Pointer writes into the test's own folder instead."""
    import guide_points
    path = tmp_path / "guide.json"
    monkeypatch.setattr(guide_points, "state_path", lambda: path)
    return path


@pytest.fixture(autouse=True)
def tour_summons(monkeypatch):
    """"show me around" opens the real overlay through omarchy-shell
    (walkthrough plan W3). A suite that said it would open the tour on the
    desktop of whoever runs it: the summonses are kept here instead."""
    import wake_listen
    seen = []
    monkeypatch.setattr(wake_listen, "summon_tour", lambda: seen.append("tour"))
    return seen


@pytest.fixture(autouse=True)
def card_desk(monkeypatch):
    """A fresh in-process desk for approval cards (phase M7), as the daemon
    installs one: `permission_hook.ask_card` posts to it instead of a socket.
    Nothing is summoned -- the ids it would have summoned are kept in
    `summoned` -- and the screen is unlocked. tests/cardhelp.py answers its
    cards the way the overlay does."""
    import cards
    desk = cards.Desk(summon=None, is_locked=lambda: False)
    desk.summoned = []
    desk.summon = desk.summoned.append
    monkeypatch.setattr(cards, "LOCAL_DESK", desk)
    return desk


@pytest.fixture
def short_tmp():
    """A short folder directly in /tmp (SHORT_ROOT), removed after the
    test: a Unix socket's path is at most 107 bytes, which a tmp_path folder
    or the run's private temp folder can pass.
    Never a bare tempfile.mkdtemp in a test (G3: they were never removed,
    and ran /tmp out of inodes)."""
    d = short_dir()
    try:
        yield d
    finally:
        shutil.rmtree(d, ignore_errors=True)


def short_dir() -> Path:
    """A new folder directly in SHORT_ROOT (/tmp), whatever TMPDIR is: the
    run's private temp folder can be long (G3 round 1). The caller removes
    it."""
    return Path(tempfile.mkdtemp(prefix="av-", dir=SHORT_ROOT))


@pytest.fixture
def sandbox() -> Path:
    """The scratch root the XDG variables point into."""
    return _SANDBOX


@pytest.fixture
def cfg_factory():
    """Build a Config without touching shell.json or any file on disk.

    Config reads two files and merges them over the defaults. Tests care
    about the merged result, not the reading, so this bypasses the IO and
    hands back an object with the same interface.
    """
    from runtime import DEFAULTS, Config

    def make(**overrides):
        c = Config.__new__(Config)
        c._values = dict(DEFAULTS)
        c._values.update(overrides)
        c._stamps = ()
        c.source = "test"
        return c

    return make


# --- a Daemon with its moving parts replaced --------------------------------
# Lived in test_lock.py until a second suite needed the same thing. Kept here
# rather than imported across test modules, which pytest tolerates and nobody
# can follow.

class FakeSpeaker:
    """Stands in for Piper, including the part that matters for a lock.

    `say()` consults `watch` between audio chunks, the way the real one does
    between the buffers it writes to PortAudio -- so a test can lock the
    session partway through a sentence and see where the audio stopped. The
    first version of this recorded the text and ignored `watch` entirely,
    which is why a reviewer found the gap rather than the suite: with the
    watch never called, a watch that was never passed looked the same.

    `chunks` is how many pieces a sentence is delivered in, and `played`
    counts the ones that actually went out.
    """

    chunks = 10

    def __init__(self):
        self.said = []
        self.cancelled = 0
        self.played = 0
        self.stopped_early = False

    def say(self, text, watch=None):
        # Reports how the line ended as runtime.Speaker does (multi-agent
        # M12): a speaker that reports nothing counts as unheard.
        self.said.append(text)
        self.last_outcome = "nothing"
        self.last_played_share = 0.0
        for i in range(self.chunks):
            if watch is not None and watch():
                self.stopped_early = True
                self.last_outcome = "stopped" if i else "nothing"
                return
            self.played += 1
            # Multi-agent M6: how far through the line it got, as
            # runtime.Speaker reports it (`played_share`).
            self.last_played_share = (i + 1) / self.chunks
        self.last_outcome = "completed"

    def cancel(self):
        self.cancelled += 1


class FakeAgent:
    def __init__(self):
        self.cancelled = 0

    def send(self, text, session_id=None):
        return iter(())

    def cancel(self):
        self.cancelled += 1


@pytest.fixture
def daemon(cfg_factory):
    """Signals are process-global, and Daemon installs two in its constructor,
    so they are put back afterwards or a later test inherits them."""
    import signal

    from runtime import StateFile
    from wake_listen import Daemon

    saved = (signal.getsignal(signal.SIGUSR1), signal.getsignal(signal.SIGUSR2))
    d = Daemon(cfg_factory(echoTailMs=0), pipe=None, state=StateFile(),
               speaker=FakeSpeaker(), agent=FakeAgent())
    # "The settings on disk", for code that reads them fresh rather than
    # through d.cfg (collaboration calls; the flag catch-up before a turn,
    # M2): in a test they are the test's own settings, not the sandbox's.
    d.fresh_config = lambda: d.cfg
    # And the copy the crew sweep watches on every poll (phase M8).
    d.watched_config = lambda: d.cfg
    yield d
    signal.signal(signal.SIGUSR1, saved[0])
    signal.signal(signal.SIGUSR2, saved[1])
