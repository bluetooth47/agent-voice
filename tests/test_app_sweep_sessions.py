"""A throwaway application agent session's records go with the rest of its
work, only the sessions Agent Voice recorded itself, and the sweep runs one
at a time (G1, the person's follow-ups of 2026-12-21, and round 1).

What has to hold:

- when a throwaway working folder is removed, what Claude Code kept of the
  sessions Agent Voice gave it goes too: for each id it chose for a launch
  (G3: `--session-id`, handed in by the adapter, and in its record), that
  session's transcript, file checkpoints, todo list and debug log, each by
  its exact name -- never an id read from disk (a name planted in its
  `projects/` entry is nobody's session of its), never by a pattern over a
  store, never through a link, and never a whole `projects/` entry, which
  goes only once it is empty (project_key is lossy: another folder's
  sessions can share the name);
- the record is written before the launch (its settings folder and the
  session id chosen for it, G3), signed with the fingerprint key, kept in
  the data folder; the start-up sweep removes what a signed record names,
  in a settings folder Agent Voice knows, even with no transcript and no
  throwaway folder left; an unsigned or changed record names nothing, and
  one that cannot be read for now is kept (G3);
- a second sweep while one runs returns at once, deletes nothing and says
  so on stderr.

A scratch runtime and data folder, a fixed key, fake Claude Code stores;
nothing runs.
"""
from __future__ import annotations

import json
import threading
import time

import pytest

import runtime

A = "0b8e6c1a-1111-2222-3333-444455556666"
B = "7f3d2e10-aaaa-bbbb-cccc-ddddeeeeffff"
C = "c0ffee00-1234-4567-89ab-cdef01234567"
D = "d00dfeed-0000-4000-8000-000000000001"
KEY = b"k" * 32


@pytest.fixture
def scratch(tmp_path, monkeypatch):
    import paths
    run = tmp_path / "run" / "agentvoice"
    run.mkdir(parents=True, mode=0o700)
    monkeypatch.setattr(paths, "RUNTIME_DIR", run)
    monkeypatch.setattr(runtime, "RUNTIME_DIR", run)
    monkeypatch.setattr(runtime, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(runtime, "_fingerprint_key", lambda: KEY)
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    claude = tmp_path / "claude"
    claude.mkdir()
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(claude))
    monkeypatch.delenv("OMARCHY_AGENT_CLAUDE_HOME", raising=False)
    return tmp_path


def put(path, text="x"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


def files_of(home, key, sid):
    return [put(home / "projects" / key / f"{sid}.jsonl"),
            put(home / "projects" / key / sid / "subagents" / "agent-1.jsonl"),
            put(home / "file-history" / sid / "abc@v1"),
            put(home / "todos" / f"{sid}-agent-{sid}.json"),
            put(home / "session-env" / sid / "starter"),
            put(home / "debug" / f"{sid}.txt")]


def others(home, key):
    """Another session's files beside them in every store, and what only a
    pattern would tie to this session."""
    return [put(home / "projects" / "-home-x-elsewhere" / f"{B}.jsonl"),
            put(home / "projects" / (key + "-x") / f"{A}.jsonl"),
            put(home / "file-history" / B / "abc@v1"),
            put(home / "session-env" / B / "starter"),
            put(home / "todos" / f"{B}-agent-{B}.json"),
            put(home / "debug" / f"{B}.txt"),
            put(home / "todos" / f"{A}-agent-{C}.json"),
            put(home / "history.jsonl", "every session's prompts")]


def test_a_recorded_sessions_files_go_and_no_other_sessions_do(scratch):
    """Mutation: in session_files make the checkpoints `home /
    "file-history"` (the whole store), and another session's go too."""
    folder = runtime.app_work_dir("web-agent", fresh=True)
    home = scratch / "claude"
    key = runtime.project_key(folder)
    mine, theirs = files_of(home, key, A), others(home, key)
    gone = runtime.remove_app_work(folder, home, sessions=(A,))
    assert not folder.exists()
    for path in mine:
        assert not path.exists(), path
    assert not (home / "projects" / key).exists(), "empty once its own files went"
    for path in theirs:
        assert path.exists(), path
    assert str(home / "file-history" / A) in gone


def test_an_id_planted_in_its_entry_is_not_swept(scratch):
    """G1 round 1: a `<uuid>.jsonl` name in the throwaway's entry (anything
    with a shell can make one) is not a session of its: the other
    session's checkpoints, todo list and debug log stay, and so does the
    planted name, and the entry that holds it. Mutation: in
    _remove_sessions add the ids named in the entry (`os.listdir`), and the
    victim's files go."""
    folder = runtime.app_work_dir("web-agent", fresh=True)
    home = scratch / "claude"
    key = runtime.project_key(folder)
    mine = files_of(home, key, A)
    victim = [put(home / "file-history" / B / "v1"), put(home / "debug" / f"{B}.txt"),
              put(home / "todos" / f"{B}-agent-{B}.json")]
    planted = put(home / "projects" / key / f"{B}.jsonl", "{}")
    runtime.remove_app_work(folder, home, sessions=(A,))
    assert all(not p.exists() for p in mine)
    for path in victim + [planted]:
        assert path.exists(), path


def test_a_key_shared_with_another_folder_keeps_that_folders_sessions(scratch):
    """G1 round 1: project_key is lossy (`_` and `-` are both `-`), so the
    entry can hold another folder's sessions: they stay, and so does the
    entry. Mutation: in _remove_sessions remove the entry as a tree
    (_remove_owned) instead of _rmdir_owned, and the person's transcript
    goes."""
    folder = runtime.app_work_dir("web-agent", fresh=True)
    home = scratch / "claude"
    key = runtime.project_key(folder)
    twin = str(folder).replace("app-agents", "app_agents")
    assert runtime.project_key(twin) == key
    theirs = put(home / "projects" / key / f"{B}.jsonl", "the person's own transcript")
    mine = files_of(home, key, A)
    runtime.remove_app_work(folder, home, sessions=(A,))
    assert all(not p.exists() for p in mine)
    assert theirs.read_text() == "the person's own transcript"


def test_nothing_is_followed_through_a_link(scratch):
    """A session's checkpoint folder that is a link: the link may go, what it
    points at stays. Mutation: in _remove_owned drop `os.O_NOFOLLOW`, or
    follow the last part, and the target is emptied."""
    folder = runtime.app_work_dir("web-agent", fresh=True)
    home = scratch / "claude"
    elsewhere = put(scratch / "elsewhere" / "keep.txt")
    (home / "file-history").mkdir()
    (home / "file-history" / A).symlink_to(elsewhere.parent)
    (home / "debug").mkdir()
    (home / "debug" / f"{A}.txt").symlink_to(elsewhere)
    runtime.remove_app_work(folder, home, sessions=(A,))
    assert elsewhere.read_text() == "x"


def test_without_a_settings_folder_only_the_folder_goes(scratch):
    folder = runtime.app_work_dir("web-agent", fresh=True)
    home = scratch / "claude"
    mine = files_of(home, runtime.project_key(folder), A)
    runtime.remove_app_work(folder, None, sessions=(A,))
    assert not folder.exists()
    assert all(p.exists() for p in mine)


def test_a_crashed_throwaway_with_no_transcript_is_swept_from_its_record(scratch):
    """The crash path, round 1: no transcript (a throwaway keeps none), no
    `projects/` entry, the daemon gone before it let go -- and, after a
    reboot, not even the throwaway folder. Its record names its settings
    folder and session: the sweep removes that session's files and the
    record, and nothing of another session's. Mutation: drop the
    `gone += _sweep_records()` line in _sweep_app_work_locked, and they
    stay."""
    folder = runtime.app_work_dir("web-agent", fresh=True)
    home = scratch / "claude"
    assert runtime.record_app_session(folder, home) == ""
    assert runtime.record_app_session(folder, home, D) == ""
    mine = [put(home / "file-history" / D / "abc@v1"), put(home / "debug" / f"{D}.txt"),
            put(home / "todos" / f"{D}-agent-{D}.json")]
    theirs = others(home, runtime.project_key(folder))
    import shutil
    shutil.rmtree(folder)                       # a reboot emptied the runtime folder
    gone = runtime.sweep_app_work()
    for path in mine:
        assert not path.exists(), (path, gone)
    for path in theirs:
        assert path.exists(), path
    assert runtime.read_app_sessions(folder) is None
    assert list(runtime.app_sessions_dir().iterdir()) == []


@pytest.mark.parametrize("how", ["unsigned", "changed", "another-home", "a-link"])
def test_a_record_that_is_not_agent_voices_own_names_nothing(scratch, how):
    """An agent can write in the data folder, but not sign: a record with
    no valid signature, or changed after signing, names nothing to delete;
    nor does a signed one for a settings folder Agent Voice does not know,
    nor one reached through a link. Mutation: in read_app_sessions skip the
    hmac comparison, and the forged record's victim goes."""
    folder = runtime.app_work_dir("web-agent", fresh=True)
    home = scratch / "claude"
    victim = put(home / "file-history" / B / "v1")
    rec = runtime.app_sessions_dir() / f"{folder.name}.json"
    if how == "another-home":
        other = scratch / "other-claude"
        victim = put(other / "file-history" / B / "v1")
        assert runtime.record_app_session(folder, other, B) == ""
    else:
        assert runtime.record_app_session(folder, home, A) == ""
        body = json.loads(rec.read_text())
        if how == "unsigned":
            body = {**body, "sessions": [B], "mac": "0" * 64}
            rec.write_text(json.dumps(body))
        elif how == "changed":
            body["sessions"] = [A, B]
            rec.write_text(json.dumps(body))
        else:
            assert runtime.record_app_session(folder, home, B) == ""
            real = scratch / "real.json"
            rec.rename(real)
            rec.symlink_to(real)
    runtime.sweep_app_work()
    assert victim.exists()


def test_the_adapter_sweeps_only_the_sessions_it_chose(scratch, monkeypatch):
    """G3: the sessions a throwaway's letting go removes are the ids Agent
    Voice chose for its launches (_assign_app_session), never one an init
    names: an init naming D -- passed by every other check -- records
    nothing and adds nothing, so D's files stay, and the chosen session's
    go, with the record. Mutation: hand remove_app_work no sessions in
    _let_go_of_scratch (the chosen session's files stay). (G1 round 2's
    `_note_app_session` put back writes nothing here, its guard seeing an
    id held already: tests/test_app_launch.py
    test_nothing_the_output_says_reaches_a_recording_call spies on its
    entry, G3 round 2.)"""
    from adapters.claude_code import ClaudeCode
    folder = runtime.app_work_dir("web-agent", fresh=True)
    home = scratch / "claude"
    a = ClaudeCode(named="web-agent", ask_permission=False, cwd=str(folder))
    a.app_scratch, a.app_home = folder, home
    sid = a._assign_app_session()
    # G3 round 1: what the init leads to is watched, not assumed: any call
    # to record a session from here on is caught (the key is there, so one
    # would be written).
    recorded = []
    real_record = runtime.record_app_session
    monkeypatch.setattr(runtime, "record_app_session",
                        lambda *args, **kw: recorded.append(args) or real_record(*args, **kw))
    real = ClaudeCode._init_judged
    monkeypatch.setattr(ClaudeCode, "_init_judged",
                        lambda self, msg, session=None:
                        "" if msg.get("session_id") == D else real(self, msg, session))
    assert a._init_refusal({"type": "system", "subtype": "init", "session_id": D}) == ""
    assert recorded == [] and runtime.read_app_sessions(folder) is None
    assert a._app_sids == {sid}
    mine = [put(home / "file-history" / sid / "abc@v1"), put(home / "debug" / f"{sid}.txt")]
    theirs = [put(home / "file-history" / D / "v1"), put(home / "debug" / f"{D}.txt")]
    a._let_go_of_scratch()
    assert all(not p.exists() for p in mine)
    assert all(p.exists() for p in theirs)
    assert not folder.exists() and a._app_sids == set() and a._app_session is None


def test_the_sweep_runs_once_at_a_time(scratch, monkeypatch, capsys):
    """Two runs at once: the second returns at once, deleting nothing, and
    says so; the first finishes its work. Mutation: in sweep_app_work drop
    the `fcntl.flock(...)` call (or its LOCK_NB, and the second waits
    instead of returning), and the second also sweeps."""
    first_in = threading.Event()
    let_go = threading.Event()
    real = runtime._sweep_app_work_locked
    calls = []

    def slow():
        calls.append(threading.current_thread().name)
        if threading.current_thread().name == "first":
            first_in.set()
            let_go.wait(10)
        return real()
    monkeypatch.setattr(runtime, "_sweep_app_work_locked", slow)
    folder = runtime.app_work_dir("web-agent", fresh=True)
    got = {}
    first = threading.Thread(target=lambda: got.update(first=runtime.sweep_app_work()),
                             name="first")
    first.start()
    try:
        assert first_in.wait(10)
        t0 = time.monotonic()
        second = runtime.sweep_app_work()
        took = time.monotonic() - t0
    finally:
        let_go.set()
        first.join(10)
    assert second == [] and took < 2.0
    assert calls == ["first"], "the second never swept"
    assert "another run already; this one did nothing" in capsys.readouterr().err
    assert str(folder) in got["first"] and not folder.exists()
    again = runtime.app_work_dir("web-agent", fresh=True)
    assert str(again) in runtime.sweep_app_work()


def test_a_lock_file_that_cannot_be_opened_sweeps_nothing_and_says_so(scratch, capsys):
    folder = runtime.app_work_dir("web-agent", fresh=True)
    runtime._sweep_lock_path().symlink_to(scratch / "nowhere")
    assert runtime.sweep_app_work() == []
    assert folder.exists()
    assert "its lock file cannot be opened" in capsys.readouterr().err


# --- G1 round 2: the record's file, and keeping it until its work is done ---------

def test_a_hard_link_at_the_old_temp_name_is_never_truncated(scratch):
    """G1 round 2: the record was written through a predictable temp name
    (`.<folder>.<pid>.tmp`) opened with O_TRUNC, so a hard link planted
    there emptied the file it links to. Now the name is random: the planted
    link and the file it links to stay as they were. Mutation: put back the
    pid name (with O_TRUNC, no O_EXCL), and the victim is emptied."""
    import os
    folder = runtime.app_work_dir("web-agent", fresh=True)
    home = scratch / "claude"
    victim = put(scratch / "victim.txt", "precious")
    d = runtime.app_sessions_dir()
    d.mkdir(parents=True, mode=0o700)
    os.link(victim, d / f".{folder.name}.{os.getpid()}.tmp")
    assert runtime.record_app_session(folder, home, D) == ""
    assert victim.read_text() == "precious"
    assert runtime.read_app_sessions(folder) == (str(home), [D])


def test_a_name_planted_at_the_random_temp_name_is_never_written(scratch, monkeypatch):
    """G1 round 2: even a planted name that matches the random one is never
    opened (O_EXCL): the record is not written, says so, and the linked file
    stays. Mutation: drop `os.O_EXCL` from the temp file's open, and the
    victim is overwritten."""
    import os
    folder = runtime.app_work_dir("web-agent", fresh=True)
    import secrets
    monkeypatch.setattr(secrets, "token_hex", lambda n: "feedfacefeedface")
    home = scratch / "claude"
    victim = put(scratch / "victim.txt", "precious")
    d = runtime.app_sessions_dir()
    d.mkdir(parents=True, mode=0o700)
    os.link(victim, d / f".{folder.name}.feedfacefeedface.tmp")
    why = runtime.record_app_session(folder, home, D)
    assert "could not be written" in why
    assert victim.read_text() == "precious"
    assert runtime.read_app_sessions(folder) is None


def test_a_fifo_at_a_records_name_does_not_hold_the_sweep(scratch):
    """G1 round 2: a FIFO at a record's name held the start-up sweep at
    open for as long as nobody wrote to it. Now it is opened without
    waiting and, not being a regular file, never read: the sweep finishes.
    Mutation: drop `os.O_NONBLOCK` from read_app_sessions's open, and the
    sweep blocks (the test then opens the FIFO's other end to let it go)."""
    import os
    folder = runtime.app_work_dir("web-agent", fresh=True)
    d = runtime.app_sessions_dir()
    d.mkdir(parents=True, mode=0o700)
    fifo = d / f"{folder.name}.json"
    os.mkfifo(fifo, 0o600)
    got = {}
    t = threading.Thread(target=lambda: got.update(gone=runtime.sweep_app_work()), daemon=True)
    t.start()
    t.join(5)
    held = t.is_alive()
    if held:
        fd = os.open(fifo, os.O_WRONLY | os.O_NONBLOCK)
        os.close(fd)
        t.join(5)
    assert not held, "the sweep waited at the FIFO"
    assert str(folder) in got["gone"]
    assert runtime.read_app_sessions(folder) is None


def test_a_removal_that_fails_for_now_keeps_the_record_for_the_next_sweep(scratch, monkeypatch):
    """G1 round 2: a session file that cannot be removed for now keeps the
    signed record, so the next start-up sweep tries again and then removes
    it and the record. The first pass is refused EACCES at the unlink (G3:
    injected, not a read-only folder, which root's CAP_DAC_OVERRIDE ignores).
    Mutation: in remove_app_work call forget_app_sessions unconditionally
    (drop the `_left_behind` test), and the record goes with the file still
    there, and the next sweep removes nothing."""
    import errno
    import os
    folder = runtime.app_work_dir("web-agent", fresh=True)
    home = scratch / "claude"
    assert runtime.record_app_session(folder, home, D) == ""
    stuck = put(home / "file-history" / D / "abc@v1")
    real_unlink = os.unlink
    refused = []

    def unlink(path, *a, **kw):
        if os.path.basename(os.fsdecode(path)) == "abc@v1":
            refused.append(path)
            raise PermissionError(errno.EACCES, "refused for now", path)
        return real_unlink(path, *a, **kw)
    monkeypatch.setattr(os, "unlink", unlink)
    runtime.remove_app_work(folder, home, sessions=(D,))
    monkeypatch.setattr(os, "unlink", real_unlink)
    assert refused, "the first pass never tried the file"
    assert stuck.exists()
    assert runtime.read_app_sessions(folder) == (str(home), [D])
    runtime.sweep_app_work()
    assert not stuck.exists() and not stuck.parent.exists()
    assert runtime.read_app_sessions(folder) is None


def test_a_settings_folder_unknown_for_now_deletes_nothing_and_keeps_the_record(
        scratch, monkeypatch):
    """G1 round 2: a record whose settings folder Agent Voice does not know
    at this start (its variable unset now) deletes nothing and is kept; a
    later start that knows it removes the session's files and the record.
    Mutation: in _sweep_records put back the `else:` that forgets the record
    of an unknown home, and the later start removes nothing."""
    folder = runtime.app_work_dir("web-agent", fresh=True)
    other = scratch / "other-claude"
    assert runtime.record_app_session(folder, other, D) == ""
    victim = put(other / "file-history" / D / "v1")
    runtime.sweep_app_work()
    assert victim.exists()
    assert runtime.read_app_sessions(folder) == (str(other), [D])
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(other))
    runtime.sweep_app_work()
    assert not victim.exists()
    assert runtime.read_app_sessions(folder) is None


# --- G3: a record that cannot be read for now is not the same as none ---------------

def _refuse_the_record(monkeypatch, folder, err):
    """os.open refuses the record's own name with `err` (through the record
    folder's descriptor), and nothing else."""
    import os
    real_open = os.open
    name = f"{folder.name}.json"

    def opener(path, flags, *a, dir_fd=None, **kw):
        if dir_fd is not None and os.fsdecode(path) == name:
            raise OSError(err, os.strerror(err), path)
        return real_open(path, flags, *a, dir_fd=dir_fd, **kw)
    monkeypatch.setattr(os, "open", opener)
    return real_open


@pytest.mark.parametrize("err", ["EMFILE", "ENFILE", "ENOMEM", "EIO", "EINTR", "EAGAIN"])
def test_a_record_unreadable_for_now_is_kept_and_its_sessions_swept_later(
        scratch, monkeypatch, err):
    """G3 item 2: a valid record that cannot be read for a passing reason
    (out of descriptors or memory, an I/O error, an interrupted or would-
    block read: G3 round 1's list, _PASSING) was read as no record, and the
    removal then unlinked it: a session only it named (D) was never swept.
    Now the read says RECORD_UNREADABLE, the handed-in session (A) still
    goes, the record stays, and the next sweep that can read it removes D
    and then the record. Mutation: in remove_app_work drop
    `not any(got is k for k in _KEPT) and` (the record is unlinked and D
    stays for good), or make read_app_sessions return None for an OSError
    (the same)."""
    import errno
    import os
    folder = runtime.app_work_dir("web-agent", fresh=True)
    home = scratch / "claude"
    assert runtime.record_app_session(folder, home, A) == ""
    assert runtime.record_app_session(folder, home, D) == ""
    key = runtime.project_key(folder)
    handed, only_recorded = files_of(home, key, A), files_of(home, key, D)
    real_open = _refuse_the_record(monkeypatch, folder, getattr(errno, err))
    assert runtime.read_app_sessions(folder) is runtime.RECORD_UNREADABLE
    runtime.remove_app_work(folder, home, sessions=(A,))
    monkeypatch.setattr(os, "open", real_open)
    assert all(not p.exists() for p in handed)
    assert all(p.exists() for p in only_recorded)
    assert runtime.read_app_sessions(folder) == (str(home), sorted([A, D]))
    runtime.sweep_app_work()
    assert all(not p.exists() for p in only_recorded)
    assert runtime.read_app_sessions(folder) is None


def test_no_record_and_not_ours_are_still_none(scratch):
    """The other answers stay as they were: no record folder, no record,
    and a link at the record's name are None, never RECORD_UNREADABLE (a
    link is nobody's to keep). Mutation: return RECORD_UNREADABLE for every
    OSError in read_app_sessions, and these are kept as if unreadable."""
    folder = runtime.app_work_dir("web-agent", fresh=True)
    assert runtime.read_app_sessions(folder) is None                 # no folder yet
    runtime.app_sessions_dir().mkdir(parents=True, mode=0o700)
    assert runtime.read_app_sessions(folder) is None                 # no record
    (runtime.app_sessions_dir() / f"{folder.name}.json").symlink_to(scratch / "x.json")
    assert runtime.read_app_sessions(folder) is None                 # a link


def test_adding_to_a_record_unreadable_for_now_never_writes_over_it(scratch, monkeypatch):
    """G3 item 2: adding an id to a record that cannot be read for now would
    have written a new one holding only that id, losing the rest: now it is
    not written, and says why. Mutation: in record_app_session drop the
    RECORD_UNREADABLE return, and D is lost from the record."""
    import errno
    import os
    folder = runtime.app_work_dir("web-agent", fresh=True)
    home = scratch / "claude"
    assert runtime.record_app_session(folder, home, D) == ""
    real_open = _refuse_the_record(monkeypatch, folder, errno.EMFILE)
    why = runtime.record_app_session(folder, home, A)
    monkeypatch.setattr(os, "open", real_open)
    assert "could not be read" in why
    assert runtime.read_app_sessions(folder) == (str(home), [D])


def test_a_key_unreadable_for_now_keeps_the_record(scratch, monkeypatch):
    """G3 item 2: with the fingerprint key not to be had now, whether the
    record is Agent Voice's cannot be told: RECORD_UNREADABLE, so neither a
    removal nor the sweep unlinks it, and once the key is back the sweep
    removes its session. Mutation: answer None again when there is no key
    in read_app_sessions, and the removal unlinks the record."""
    folder = runtime.app_work_dir("web-agent", fresh=True)
    home = scratch / "claude"
    assert runtime.record_app_session(folder, home, D) == ""
    only_recorded = files_of(home, runtime.project_key(folder), D)
    monkeypatch.setattr(runtime, "_fingerprint_key", lambda: None)
    assert runtime.read_app_sessions(folder) is runtime.RECORD_UNREADABLE
    runtime.remove_app_work(folder, home)
    runtime.sweep_app_work()
    assert all(p.exists() for p in only_recorded)
    monkeypatch.setattr(runtime, "_fingerprint_key", lambda: KEY)
    runtime.sweep_app_work()
    assert all(not p.exists() for p in only_recorded)
    assert runtime.read_app_sessions(folder) is None


# --- G3 round 1: what is and is not "unreadable for now" -----------------------------

def _bind_socket_at(monkeypatch, path):
    """A Unix socket bound at `path` (relative bind, from its folder: the
    sandbox path can pass 107 bytes)."""
    import os
    import socket
    monkeypatch.chdir(path.parent)
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        s.bind(path.name)
    finally:
        s.close()
    monkeypatch.chdir(os.path.dirname(path.parent))


@pytest.mark.parametrize("err", ["ENOENT", "ELOOP", "ENXIO", "ENODEV"])
def test_an_error_that_says_it_is_gone_or_not_a_file_is_no_record(scratch, monkeypatch, err):
    """Only an open error that says the record is not there (ENOENT) or not
    a file (a link's ELOOP, a socket's ENXIO, a device's ENODEV) is no
    record of Agent Voice's (None), which is replaced and unlinked.
    Mutation: answer RECORD_UNREADABLE for every OSError in
    _read_app_record, and these are kept."""
    import errno
    folder = runtime.app_work_dir("web-agent", fresh=True)
    assert runtime.record_app_session(folder, scratch / "claude", D) == ""
    _refuse_the_record(monkeypatch, folder, getattr(errno, err))
    assert runtime.read_app_sessions(folder) is None


@pytest.mark.parametrize("err", ["EINVAL", "EOPNOTSUPP", "EROFS", "EBADF", "ESTALE"])
def test_any_other_read_error_keeps_the_record(scratch, monkeypatch, err):
    """G3 round 2: an error that does not say the record is gone (round 1
    made these None, so an append wrote a new record over a valid one and
    a removal unlinked it) keeps it: the append is refused, the removal
    leaves it, and a later sweep that can read it removes its session.
    Mutation: answer None again for an errno outside _GONE, EPERM and
    EACCES in _read_app_record, and D is lost."""
    import errno
    import os
    folder = runtime.app_work_dir("web-agent", fresh=True)
    home = scratch / "claude"
    assert runtime.record_app_session(folder, home, D) == ""
    left = files_of(home, runtime.project_key(folder), D)
    real_open = _refuse_the_record(monkeypatch, folder, getattr(errno, err))
    assert runtime.read_app_sessions(folder) is runtime.RECORD_UNREADABLE
    assert "could not be read" in runtime.record_app_session(folder, home, A)
    runtime.remove_app_work(folder, home, sessions=(A,))
    monkeypatch.setattr(os, "open", real_open)
    assert runtime.read_app_sessions(folder) == (str(home), [D])
    runtime.sweep_app_work()
    assert all(not p.exists() for p in left)


def test_a_socket_at_the_records_name_is_replaced_and_cleared(scratch, monkeypatch):
    """A socket at the record's name (opening it is ENXIO) is no record, as
    a FIFO is not: a record is written over it, and a removal clears it.
    Mutation: put ENXIO among the errors that pass and the socket blocks
    every record of that throwaway for good."""
    import os
    import stat
    folder = runtime.app_work_dir("web-agent", fresh=True)
    d = runtime.app_sessions_dir()
    d.mkdir(parents=True, mode=0o700)
    path = d / f"{folder.name}.json"
    _bind_socket_at(monkeypatch, path)
    assert stat.S_ISSOCK(os.lstat(path).st_mode)
    assert runtime.read_app_sessions(folder) is None
    assert runtime.record_app_session(folder, scratch / "claude", D) == ""
    assert runtime.read_app_sessions(folder) == (str(scratch / "claude"), [D])
    os.unlink(path)
    _bind_socket_at(monkeypatch, path)
    runtime.remove_app_work(folder, scratch / "claude", sessions=(A,))
    assert not os.path.lexists(path)


def test_a_record_folder_made_0000_is_repaired_before_it_is_read(scratch):
    """The record folder is Agent Voice's own: made 0000 (a chmod, a stray
    umask), it is given back 0700 before a record is read or written, as
    at 1ed4707, and the sweep then removes what its records name.
    Mutation: drop the `_private_real_dir(d)` call from _read_record (the
    read gives None), or the chmod before _sweep_records lists the folder
    (nothing is swept)."""
    import os
    import stat
    home = scratch / "claude"
    old = runtime.app_work_dir("web-agent", fresh=True)
    assert runtime.record_app_session(old, home, D) == ""
    left = files_of(home, runtime.project_key(old), D)
    d = runtime.app_sessions_dir()
    os.chmod(d, 0)
    try:
        new = runtime.app_work_dir("web-agent", fresh=True)
        why = runtime.record_app_session(new, home, A)
        mode = stat.S_IMODE(os.lstat(d).st_mode)
    finally:
        os.chmod(d, 0o700)
    assert why == "" and mode == 0o700
    os.chmod(d, 0)
    try:
        got = runtime.read_app_sessions(old)            # the read repairs it itself
    finally:
        os.chmod(d, 0o700)
    assert got == (str(home), [D])
    os.chmod(d, 0)
    try:
        runtime.sweep_app_work()        # and the sweep, before it lists the folder
    finally:
        os.chmod(d, 0o700)
    assert all(not p.exists() for p in left)


def test_an_own_record_made_0000_is_repaired_and_swept(scratch):
    """A record file of this account's in its own 0700 folder, made 0000,
    is not unreadable for now: it is given back 0600 (through no link) and
    read, so its sessions are swept. Mutation: drop the
    `_give_back_read(...)` retry in _read_record and it is read as no
    record (its sessions stay)."""
    import os
    home = scratch / "claude"
    folder = runtime.app_work_dir("web-agent", fresh=True)
    assert runtime.record_app_session(folder, home, D) == ""
    left = files_of(home, runtime.project_key(folder), D)
    rec = runtime.app_sessions_dir() / f"{folder.name}.json"
    os.chmod(rec, 0)
    assert runtime.read_app_sessions(folder) == (str(home), [D])
    os.chmod(rec, 0)
    runtime.sweep_app_work()
    assert all(not p.exists() for p in left)
    assert not rec.exists()


def test_a_read_the_system_refuses_keeps_the_record(scratch, monkeypatch):
    """EPERM on reading the record (a security module, a syscall filter) is
    not a passing error, yet nothing says the record is not Agent Voice's:
    RECORD_REFUSED names nothing, a removal never unlinks it, adding to it
    is refused, and a later sweep that can read it removes its session.
    Mutation: answer None for EPERM in read_app_sessions, and the removal
    unlinks the valid record (D stays for good)."""
    import errno
    import os
    home = scratch / "claude"
    folder = runtime.app_work_dir("web-agent", fresh=True)
    assert runtime.record_app_session(folder, home, D) == ""
    left = files_of(home, runtime.project_key(folder), D)
    real_open = _refuse_the_record(monkeypatch, folder, errno.EPERM)
    assert runtime.read_app_sessions(folder) is runtime.RECORD_REFUSED
    runtime.remove_app_work(folder, home, sessions=(A,))
    assert runtime.record_app_session(folder, home, A) != ""
    runtime.sweep_app_work()
    monkeypatch.setattr(os, "open", real_open)
    assert all(p.exists() for p in left)
    assert runtime.read_app_sessions(folder) == (str(home), [D])
    runtime.sweep_app_work()
    assert all(not p.exists() for p in left)


# --- G3 round 1: a malformed MAC, and the sweep past it --------------------------------

@pytest.mark.parametrize("mac", ["\u00e9" * 64, "x", "A" * 64, "0" * 63])
def test_a_malformed_mac_is_no_record_and_raises_nothing(scratch, mac):
    """A "mac" that is not 64 lowercase hex digits is no record, checked
    before compare_digest, which raised TypeError on a non-ASCII one and
    stopped the sweep. Mutation: drop `_MAC.fullmatch(mac)` from
    read_app_sessions and the non-ASCII one raises."""
    import json
    folder = runtime.app_work_dir("web-agent", fresh=True)
    home = scratch / "claude"
    assert runtime.record_app_session(folder, home, D) == ""
    rec = runtime.app_sessions_dir() / f"{folder.name}.json"
    body = json.loads(rec.read_text())
    rec.write_text(json.dumps({**body, "mac": mac}))
    assert runtime.read_app_sessions(folder) is None


def test_a_valid_record_after_one_whose_read_fails_is_still_swept(scratch, monkeypatch):
    """One record whose read raises anything never stops the sweep of the
    records after it. Mutation: drop the try around _read_app_record in
    _sweep_records and the second record's session stays."""
    import json
    home = scratch / "claude"
    # swept in name order: exactly two folders, the earlier one is `bad`
    bad, good = sorted((runtime.app_work_dir("web-agent", fresh=True),
                        runtime.app_work_dir("web-agent", fresh=True)), key=lambda f: f.name)
    assert runtime.record_app_session(bad, home, A) == ""
    assert runtime.record_app_session(good, home, D) == ""
    rec = runtime.app_sessions_dir() / f"{bad.name}.json"
    rec.write_text(json.dumps({**json.loads(rec.read_text()), "mac": "\u00e9" * 64}))
    left = files_of(home, runtime.project_key(good), D)
    real = runtime._read_app_record

    def read(folder):
        if folder.name == bad.name:
            raise TypeError("a read that fails")
        return real(folder)
    monkeypatch.setattr(runtime, "_read_app_record", read)
    runtime.sweep_app_work()
    assert all(not p.exists() for p in left)


# --- G3 round 1: a G1 record's ids are its child's, never deleted ----------------------

def _g1_record(folder, home, ids):
    """A valid record as G1 wrote it: signed "app-sessions/1", no "v"."""
    import json
    import os
    d = runtime.app_sessions_dir()
    d.mkdir(parents=True, exist_ok=True, mode=0o700)
    home = os.path.normpath(str(home))
    body = {"folder": str(folder), "home": home, "sessions": sorted(ids),
            "mac": runtime._record_mac(KEY, str(folder), home, sorted(ids), "app-sessions/1")}
    path = d / f"{folder.name}.json"
    path.write_text(json.dumps(body))
    os.chmod(path, 0o600)
    return path


@pytest.mark.parametrize("how", ["sweep", "removal", "added-to"])
def test_a_g1_records_ids_are_never_deleted(scratch, how):
    """A valid G1 record holds ids its child said (the first init that
    passed), so they are never deleted: its settings folder is believed,
    its ids are not. The sweep and a removal delete none of them (an
    existing debug log of one stays) and drop the record; adding to it
    writes a record of the new kind holding only the new id. Mutation: in
    read_app_sessions return a G1 record's ids (drop the
    `version != _RECORD_VERSION` answer) and D's debug log is deleted."""
    import shutil
    home = scratch / "claude"
    folder = runtime.app_work_dir("web-agent", fresh=True)
    path = _g1_record(folder, home, [D])
    log = put(home / "debug" / f"{D}.txt")
    assert runtime.read_app_sessions(folder) == (str(home), [])
    if how == "sweep":
        shutil.rmtree(folder)
        runtime.sweep_app_work()
        assert not path.exists()
    elif how == "removal":
        runtime.remove_app_work(folder, home)
        assert not path.exists()
    else:
        assert runtime.record_app_session(folder, home, A) == ""
        assert runtime.read_app_sessions(folder) == (str(home), [A])
        assert '"v": "app-sessions/2"' in path.read_text()
        runtime.remove_app_work(folder, home)
    assert log.exists()


def test_a_record_of_the_new_kind_is_signed_with_its_version(scratch):
    """The version is inside what is signed: a record of the new kind with
    its "v" taken away (read as G1's) is not believed. Mutation: leave the
    version out of _record_mac's body and it reads as G1's."""
    import json
    folder = runtime.app_work_dir("web-agent", fresh=True)
    assert runtime.record_app_session(folder, scratch / "claude", D) == ""
    rec = runtime.app_sessions_dir() / f"{folder.name}.json"
    body = json.loads(rec.read_text())
    del body["v"]
    rec.write_text(json.dumps(body))
    assert runtime.read_app_sessions(folder) is None


# --- G3 round 1: a record for another settings folder is never discarded ---------------

def test_a_removal_for_another_settings_folder_keeps_the_record(scratch):
    """remove_app_work(F, H2) with F's valid record naming H1: nothing of
    H1's is deleted and the record stays, for the sweep that removes H1's
    session. Mutation: drop `and not other_home` from remove_app_work's
    forgetting, and the record is unlinked (D in H1 stays for good)."""
    h1, h2 = scratch / "claude", scratch / "claude-2"
    folder = runtime.app_work_dir("web-agent", fresh=True)
    assert runtime.record_app_session(folder, h1, D) == ""
    left = files_of(h1, runtime.project_key(folder), D)
    runtime.remove_app_work(folder, h2)
    assert all(p.exists() for p in left)
    assert runtime.read_app_sessions(folder) == (str(h1), [D])
    runtime.sweep_app_work()
    assert all(not p.exists() for p in left)


def test_adding_a_session_for_another_settings_folder_is_refused(scratch):
    """record_app_session(F, H2, B) with F's valid record naming H1 would
    have written a record of H2 and B alone, losing H1's D: refused, the
    record unchanged. Mutation: drop the other-settings-folder refusal in
    record_app_session."""
    h1, h2 = scratch / "claude", scratch / "claude-2"
    folder = runtime.app_work_dir("web-agent", fresh=True)
    assert runtime.record_app_session(folder, h1, D) == ""
    assert "another settings folder" in runtime.record_app_session(folder, h2, B)
    assert runtime.read_app_sessions(folder) == (str(h1), [D])


# --- G3 round 2: a record is replaced only once it is known gone -------------------------

def _lasting_eacces(monkeypatch, folder, repair_err=None):
    """Reading the record's name is refused EACCES every time, after any
    repair (a security module, an ACL the chmod does not lift); with
    `repair_err`, the repair's own open (O_PATH) fails with it instead."""
    import errno
    import os
    real_open = os.open
    name = f"{folder.name}.json"
    seen = []

    def opener(path, flags, *a, dir_fd=None, **kw):
        if dir_fd is not None and os.fsdecode(path) == name:
            if flags & os.O_PATH:
                seen.append("repair")
                if repair_err is not None:
                    raise OSError(repair_err, os.strerror(repair_err), path)
                return real_open(path, flags, *a, dir_fd=dir_fd, **kw)
            seen.append("read")
            raise PermissionError(errno.EACCES, "refused", path)
        return real_open(path, flags, *a, dir_fd=dir_fd, **kw)
    monkeypatch.setattr(os, "open", opener)
    return real_open, seen


def test_an_append_to_a_record_whose_read_stays_refused_after_its_repair_is_refused(
        scratch, monkeypatch):
    """G3 round 2: a read still refused EACCES after the record was given
    back 0600 read as no record, so adding [B] wrote a record of [B] alone
    over a valid [A]. Now it is RECORD_REFUSED and the append is refused.
    Mutation: in _read_record, `return None` when the retried open is
    refused again (catch PermissionError around it), and A is lost."""
    import os
    folder = runtime.app_work_dir("web-agent", fresh=True)
    home = scratch / "claude"
    assert runtime.record_app_session(folder, home, A) == ""
    real_open, seen = _lasting_eacces(monkeypatch, folder)
    assert runtime.read_app_sessions(folder) is runtime.RECORD_REFUSED
    assert seen == ["read", "repair", "read"]
    assert "could not be read" in runtime.record_app_session(folder, home, B)
    monkeypatch.setattr(os, "open", real_open)
    assert runtime.read_app_sessions(folder) == (str(home), [A])


def test_a_removal_keeps_a_record_whose_read_stays_refused_after_its_repair(
        scratch, monkeypatch):
    """G3 round 2: the same lasting EACCES at a removal kept nothing: the
    record went, and the session only it named (D) was never swept. Now
    the handed-in session goes, the record stays, and the sweep that can
    read it removes D. Mutation: as above (the retried open's EACCES read
    as None), and the removal unlinks the record."""
    import os
    folder = runtime.app_work_dir("web-agent", fresh=True)
    home = scratch / "claude"
    assert runtime.record_app_session(folder, home, D) == ""
    key = runtime.project_key(folder)
    handed, only_recorded = files_of(home, key, A), files_of(home, key, D)
    real_open, _ = _lasting_eacces(monkeypatch, folder)
    runtime.remove_app_work(folder, home, sessions=(A,))
    runtime.sweep_app_work()
    monkeypatch.setattr(os, "open", real_open)
    assert all(not p.exists() for p in handed)
    assert all(p.exists() for p in only_recorded)
    assert runtime.read_app_sessions(folder) == (str(home), [D])
    runtime.sweep_app_work()
    assert all(not p.exists() for p in only_recorded)
    assert runtime.read_app_sessions(folder) is None


@pytest.mark.parametrize("err", ["EMFILE", "ENFILE", "ENOMEM", "EACCES", "EINVAL"])
def test_a_repair_that_fails_keeps_the_record(scratch, monkeypatch, err):
    """G3 round 2: the repair's own error (out of descriptors at its open,
    ...) was swallowed and the refused read then read as no record. Now it
    is kept: an append is refused and a removal leaves it. Mutation: in
    _give_back_read, `return False` for any error of its open again, and
    the append writes over [D]."""
    import errno
    import os
    folder = runtime.app_work_dir("web-agent", fresh=True)
    home = scratch / "claude"
    assert runtime.record_app_session(folder, home, D) == ""
    real_open, seen = _lasting_eacces(monkeypatch, folder, getattr(errno, err))
    assert runtime.read_app_sessions(folder) in runtime._KEPT
    assert "repair" in seen
    assert "could not be read" in runtime.record_app_session(folder, home, A)
    runtime.remove_app_work(folder, home, sessions=(A,))
    monkeypatch.setattr(os, "open", real_open)
    assert runtime.read_app_sessions(folder) == (str(home), [D])


def test_a_record_known_gone_at_the_repair_is_no_record(scratch, monkeypatch):
    """Gone by the time it is repaired (ENOENT at the repair's open) is no
    record, and is replaced: only what says so makes a record replaceable,
    and this does."""
    import errno
    import os
    folder = runtime.app_work_dir("web-agent", fresh=True)
    home = scratch / "claude"
    assert runtime.record_app_session(folder, home, D) == ""
    real_open, _ = _lasting_eacces(monkeypatch, folder, errno.ENOENT)
    assert runtime.read_app_sessions(folder) is None
    monkeypatch.setattr(os, "open", real_open)


# --- G3 round 2: the 0000 repairs change only what they checked ------------------------

def test_a_hard_linked_record_made_0000_is_not_repaired(scratch):
    """G3 round 2: a record name hard-linked to another file of this
    account's (made 0000 to be repaired) had that file made 0600 before
    anything checked it: it is now refused before any change (st_nlink >
    1), kept (RECORD_REFUSED: it may still be the valid record, linked
    elsewhere), and the other file keeps its mode. Mutation: drop the
    `st.st_nlink != 1` refusal in _give_back_read, and the other file is
    made 0600."""
    import os
    import stat
    if os.geteuid() == 0:
        pytest.skip("root reads a 0000 file without a repair")
    folder = runtime.app_work_dir("web-agent", fresh=True)
    home = scratch / "claude"
    assert runtime.record_app_session(folder, home, D) == ""
    rec = runtime.app_sessions_dir() / f"{folder.name}.json"
    other = scratch / "not-a-record"
    other.write_text("someone else's")
    os.chmod(other, 0)
    rec.unlink()
    os.link(other, rec)
    try:
        assert runtime.read_app_sessions(folder) is runtime.RECORD_REFUSED
        assert stat.S_IMODE(os.stat(other).st_mode) == 0
        assert "could not be read" in runtime.record_app_session(folder, home, A)
        runtime.remove_app_work(folder, home, sessions=(A,))
        runtime.sweep_app_work()
        assert stat.S_IMODE(os.stat(other).st_mode) == 0
        assert rec.exists()
    finally:
        os.chmod(other, 0o600)


def _swap_on_lstat(monkeypatch, target, decoy):
    """The first lstat of `target` answers for the real folder, then swaps
    it (renamed aside) for a link to `decoy` before anything acts on it:
    the check-then-change race, made certain."""
    import os
    real_lstat = os.lstat
    done = []

    def lstat(path, *a, **kw):
        st = real_lstat(path, *a, **kw)
        if not done and os.fspath(path) == os.fspath(target):
            done.append(1)
            os.rename(target, f"{target}.aside")
            os.symlink(decoy, target)
        return st
    monkeypatch.setattr(os, "lstat", lstat)
    return done


@pytest.mark.parametrize("by", ["read", "sweep"])
def test_the_record_folder_is_repaired_through_a_checked_descriptor(scratch, monkeypatch, by):
    """G3 round 2: the record folder's 0000 repair checked the name with
    lstat and then changed the mode by name, so a folder swapped for a link
    in between had the link's target made 0700. Now the change goes
    through a descriptor opened with O_DIRECTORY|O_NOFOLLOW and checked
    against the lstat: the decoy keeps its mode. Mutation: in
    _own_folder_0700 `os.chmod(path, 0o700)` instead of through the
    descriptor's /proc entry, and the decoy is made 0700."""
    import os
    import stat
    folder = runtime.app_work_dir("web-agent", fresh=True)
    assert runtime.record_app_session(folder, scratch / "claude", D) == ""
    d = runtime.app_sessions_dir()
    decoy = scratch / "decoy"
    decoy.mkdir(mode=0o500)
    os.chmod(decoy, 0o500)
    os.chmod(d, 0)
    done = _swap_on_lstat(monkeypatch, d, decoy)
    try:
        if by == "read":
            runtime.read_app_sessions(folder)
        else:
            runtime.sweep_app_work()
        assert done, "the folder was never checked"
        assert stat.S_IMODE(os.stat(decoy).st_mode) == 0o500
    finally:
        os.chmod(decoy, 0o700)
        if os.path.isdir(f"{d}.aside"):
            os.chmod(f"{d}.aside", 0o700)


def test_a_record_folder_that_is_a_link_is_never_repaired(scratch):
    """A record folder that is a link to a folder of this account's is
    not Agent Voice's: nothing is read through it and its target keeps its
    mode."""
    import os
    import stat
    folder = runtime.app_work_dir("web-agent", fresh=True)
    decoy = scratch / "decoy"
    decoy.mkdir()
    os.chmod(decoy, 0o500)
    d = runtime.app_sessions_dir()
    d.parent.mkdir(parents=True, exist_ok=True)
    d.symlink_to(decoy)
    try:
        assert runtime.read_app_sessions(folder) is None
        runtime.sweep_app_work()
        assert "could not be written" in runtime.record_app_session(folder, scratch / "claude", D)
        assert stat.S_IMODE(os.stat(decoy).st_mode) == 0o500
    finally:
        os.chmod(decoy, 0o700)


# --- G3 round 2: the sweep leaves a record while a process it notes runs ---------------

def test_a_record_noting_a_live_process_is_kept_and_swept_once_it_is_gone(scratch):
    """G3 round 2: a start-up sweep forgot a record whose process cancel()
    had found alive, and removed its files while that process could still
    write them. Each process a throwaway starts is noted in its signed
    record (pid and start time, /proc/<pid>/stat field 22); the sweep
    leaves the throwaway folder, its sessions and the record while one
    lives, and sweeps them at the first start after. Mutation: drop the
    `_process_lives` check in _sweep_records, and the files go while the
    process runs."""
    import subprocess
    import sys
    home = scratch / "claude"
    folder = runtime.app_work_dir("web-agent", fresh=True)
    left = files_of(home, runtime.project_key(folder), D)
    proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    try:
        start = runtime.process_start(proc.pid)
        assert isinstance(start, int)
        assert runtime.record_app_session(folder, home, D) == ""
        assert runtime.record_app_session(folder, home, D, process=(proc.pid, start)) == ""
        assert runtime._read_app_record(folder)[2] == [(proc.pid, start)]
        runtime.sweep_app_work()
        assert all(p.exists() for p in left)
        assert folder.exists()
        assert runtime.read_app_sessions(folder) == (str(home), [D])
    finally:
        proc.kill()
        proc.wait()
    runtime.sweep_app_work()
    assert all(not p.exists() for p in left)
    assert not folder.exists()
    assert runtime.read_app_sessions(folder) is None


def test_a_pid_now_another_processs_does_not_hold_the_record(scratch):
    """The same pid with another start time is a later process: the record
    is swept. Mutation: compare the pid alone in _process_lives, and the
    record is held by whatever process has the pid now."""
    import os
    home = scratch / "claude"
    folder = runtime.app_work_dir("web-agent", fresh=True)
    left = files_of(home, runtime.project_key(folder), D)
    me = os.getpid()
    assert runtime.record_app_session(
        folder, home, D, process=(me, runtime.process_start(me) + 1)) == ""
    runtime.sweep_app_work()
    assert all(not p.exists() for p in left)
    assert runtime.read_app_sessions(folder) is None


def test_the_noted_processes_are_signed(scratch):
    """A process added to the record by hand (to hold it for good) makes
    it no record: the processes are inside the MAC. Mutation: leave procs
    out of _record_mac's body and the planted process holds the record."""
    import json
    import os
    home = scratch / "claude"
    folder = runtime.app_work_dir("web-agent", fresh=True)
    assert runtime.record_app_session(folder, home, D) == ""
    rec = runtime.app_sessions_dir() / f"{folder.name}.json"
    body = json.loads(rec.read_text())
    me = os.getpid()
    rec.write_text(json.dumps({**body, "procs": [[me, runtime.process_start(me)]]}))
    assert runtime.read_app_sessions(folder) is None
    assert runtime.process_start(2 ** 22 + 11) is None
    assert "not a process" in runtime.record_app_session(folder, home, D, process=(1, 5))
