"""The watch engine (the app agents v2 contract, section 12, "watch"): the
scout's table of what each kind can and can't tell, a restart, a lock, each
kind, and a phone message with nothing in it but "Something needs you"."""
from __future__ import annotations

import json
import os
import re
import sqlite3
import subprocess
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from types import SimpleNamespace

import pytest

import appactivity
import appsettings
import apptools
import appwatch
from app2help import approve, ask, put, ready, write
from appwatchhelp import (SID, THREAD, add, api_error, assistant, cannot, claude, cleanup,
                          codex, codex_lock, end, engine, event, items, look, record, registry, rollout,
                          here, setup, sleeper, start_of, status, transcript, turn_over, user,
                          values, window)


@pytest.fixture(autouse=True)
def steady(monkeypatch):
    """What the whole suite does to this file and a run of it alone doesn't.
    Real time: a file check gets 5 s on a thread of its own, and a machine busy
    with every other test can use them up, which pauses the watch. Memory the
    modules keep from test to test. And, since the engine swallows what goes
    wrong in a look, say it: pytest prints this only for a test that failed."""
    import appwatch_local
    import appwatch_sessions
    bounded = appwatch_local.bounded
    monkeypatch.setattr(appwatch_local, "bounded",
                        lambda key, fn, seconds=5: bounded(key, fn, 60 if seconds == 5 else seconds))
    appwatch_local._hung.clear()
    appwatch_sessions.tail.cache_clear()
    appwatch_sessions._whole.clear()

    def said(where, real):
        def call(*args, **kw):
            try:
                return real(*args, **kw)
            except Exception:
                print(f"in {where}:", traceback.format_exc())
                raise
        return call

    monkeypatch.setattr(appwatch, "judge", said("judge", appwatch.judge))
    for name in ("observe", "deliver"):
        monkeypatch.setattr(appwatch.Engine, name, said(name, getattr(appwatch.Engine, name)))


@pytest.fixture
def w(tmp_path, monkeypatch):
    world = setup(tmp_path, monkeypatch)
    yield world
    print("phone:", world.run.sent("notify-phone"))
    print("watches:", appwatch.status("watcher"))
    print("memory:", world.engine.memory)
    cleanup(world)


def told(w):
    return w.run.sent("notify-phone")


def what(w, item):
    """Phone messages that say what happened, so a test can read the event."""
    values(w, item, phoneText="what")


def finish(w, p, **more):
    record(assistant(), turn_over())
    registry(w, p, "idle", **more)


def link(frm, to="watcher", allow=("ask",)):
    return {"from": frm, "to": to, "allow": list(allow)}


@pytest.fixture
def linked(w):
    ready(w, "notes-helper", asks=["watcher"])
    write(w, crewLinks=[link("theo"), link("theo", "notes-helper"), link("hazel")],
          voiceAgents=[{"name": i, "id": i, "agent": "claude", "level": "trusted",
                        "collaboration": "allow"} for i in ("theo", "hazel")])
    return w


# --- the phone and the desktop -------------------------------------------------------------

def test_a_phone_message_says_only_that_something_happened(w):
    p = claude(w, title="Secret client plan")
    item = add(w, "session", SID)
    finish(w, p)
    look(w), look(w)
    assert told(w) == ["Something needs you"]
    assert w.run.of("notify-phone")[0][0] == ["notify-phone"]
    desktop = w.run.sent("notify-send")
    assert len(desktop) == 1 and desktop[0].startswith("Agent Voice")
    for argv, _ in w.run.calls:
        assert not any("Secret" in a for a in argv), argv
    assert item not in items(), "its end was reported"
    look(w), look(w)
    assert len(told(w)) == 1


def test_it_says_what_happened_only_when_the_person_chose_that(w):
    p = claude(w, title="Fix <b> the\nbuild")
    item = add(w, "session", SID)
    what(w, item)
    finish(w, p)
    look(w), look(w)
    assert told(w) == ["Fix b the build: finished its turn"]
    assert w.run.of("notify-phone")[0][0] == ["notify-phone"], "the text goes on stdin"
    assert [e["for"] for e in appactivity.read("watcher")] == ["you"]


def test_with_no_phone_command_the_page_says_so_and_the_desktop_still_hears(w):
    w.run.missing.add("notify-phone")
    p = claude(w)
    item = add(w, "session", SID)
    look(w)
    assert "phone" in cannot(item)
    finish(w, p)
    look(w), look(w)
    assert len(w.run.sent("notify-send")) == 1 and item not in items()


def test_a_message_that_did_not_go_is_tried_again_and_the_watch_stays(w):
    w.run.failing.add("notify-phone")
    p = claude(w)
    item = add(w, "session", SID)
    finish(w, p)
    look(w), look(w)
    assert item in items() and "phone" in status(item)["state"]
    w.run.failing.clear()
    look(w, 700)
    assert item not in items()
    assert len(w.run.sent("notify-send")) == 1, "the desktop is not told twice"


def test_quiet_hours_keep_watching_and_tell_at_their_end(w):
    p = claude(w)
    item = add(w, "session", SID)

    def at(s):
        return time.strftime("%H:%M", time.localtime(w.clock.t + s))
    end_time = at(1800)
    values(w, item, quietOn=True, quiet=[at(-600), at(1800)])
    finish(w, p)
    look(w), look(w)
    assert told(w) == [] and w.run.sent("notify-send") == [] and item in items()
    assert status(item)["state"] == f"finished its turn; will tell you at {end_time}"
    w.engine = engine(w)                            # a restart keeps what is waiting
    look(w, 3600)
    assert told(w) == ["Something needs you"] and item not in items()


def test_a_switch_that_is_off_tells_nothing_and_does_not_drop_the_watch(w):
    p = claude(w)
    item = add(w, "session", SID)
    values(w, item, finished=False)
    finish(w, p)
    look(w), look(w), look(w)
    assert told(w) == [] and w.run.sent("notify-send") == []
    assert item in items() and "finished its turn" in status(item)["state"]


def test_the_test_button_reaches_where_the_watch_reports(w):
    item = add(w, "program", str(sleeper(w).pid))
    ok, said = w.engine.act("notify.test", "watcher", item)
    assert ok, said
    assert len(w.run.of("notify-phone")) == 1 and len(w.run.of("notify-send")) == 1


# --- a Claude session ----------------------------------------------------------------------

@pytest.mark.parametrize("error,phrase", [("rate_limit", "stopped: usage limit"),
                                          ("server_error", "stopped: hit an error")])
def test_a_limit_or_an_error_is_never_finished(w, error, phrase):
    p = claude(w)
    item = add(w, "session", SID)
    what(w, item)
    record(api_error(error))
    registry(w, p, "idle")
    look(w), look(w)
    assert told(w) == [f"Fix the build: {phrase}"]


@pytest.mark.parametrize("tail,phrase", [
    ([user("[Request interrupted by user]")], "was stopped before it finished"),
    ([assistant("tool_use"), user("x")], "stopped; can't tell how"),
    ([assistant()], "stopped; can't tell how"),
])
def test_an_unclear_ending_is_stopped(w, tail, phrase):
    p = claude(w)
    item = add(w, "session", SID)
    what(w, item)
    record(*tail)
    registry(w, p, "idle")
    look(w), look(w)
    assert told(w) == [f"Fix the build: {phrase}"]


def test_busy_or_a_command_still_running_says_nothing(w):
    p = claude(w)
    add(w, "session", SID)
    record(assistant(), turn_over())
    registry(w, p, "shell")
    look(w), look(w)
    registry(w, p, "a-status-nobody-knows")
    look(w), look(w)
    assert told(w) == []


@pytest.mark.parametrize("waiting,phrase", [("permission prompt", "needs your permission"),
                                            ("input needed", "is asking you something"),
                                            ("something new", "is asking you something")])
def test_waiting_for_the_person_is_told_once(w, waiting, phrase):
    p = claude(w)
    item = add(w, "session", SID)
    what(w, item)
    registry(w, p, "waiting", waiting)
    look(w), look(w)
    assert told(w) == [f"Fix the build: {phrase}"]
    assert item in items(), "it has not ended"
    registry(w, p, "busy")
    look(w)
    registry(w, p, "waiting", waiting)
    look(w)
    assert len(told(w)) == 2


def test_already_finished_when_the_watch_began_is_said_as_that(w):
    p = claude(w)
    finish(w, p)
    item = add(w, "session", SID)
    what(w, item)
    look(w), look(w)
    assert told(w) == ["Fix the build: had already finished its turn before this watch began"]


def test_a_process_that_died_at_work_ended_without_finishing(w):
    p = claude(w)
    item = add(w, "session", SID)
    what(w, item)
    end(p)
    look(w), look(w)
    assert told(w) == ["Fix the build: ended without finishing"]


def test_a_reused_process_id_is_not_the_same_session(w):
    p = claude(w)
    item = add(w, "session", SID)
    what(w, item)
    registry(w, p, "busy", procStart="1")
    look(w), look(w)
    assert told(w) == ["Fix the build: ended without finishing"]


def test_a_session_with_nothing_written_is_stuck_once(w):
    claude(w)
    item = add(w, "session", SID)
    what(w, item)
    look(w), look(w, 400)
    assert told(w) == []
    look(w, 400), look(w, 400)
    assert len(told(w)) == 1 and "has written nothing for" in told(w)[0]


def test_an_unreadable_record_is_cannot_tell_and_never_finished(w):
    p = claude(w)
    add(w, "session", SID)
    transcript().write_bytes(b"\xff\xfe not json\n")
    registry(w, p, "idle")
    look(w), look(w), look(w)
    assert not any("finished its turn" in (m or "") for m in told(w))


def test_a_desktop_session_is_watched_by_its_own_id(w):
    p = sleeper(w)
    registry(w, p, "busy", hostSessionId="local_abc")
    record(user())
    d = w.home / ".config" / "Claude" / "claude-code-sessions" / "a" / "b"
    d.mkdir(parents=True)
    (d / "local_abc.json").write_text(json.dumps(
        {"sessionId": "local_abc", "cliSessionId": SID, "title": "Agents page build", "cwd": here()}))
    item = add(w, "session", "Agents page")
    assert items()[item]["target"]["id"] == "local_abc"
    assert items()[item]["label"] == "Agents page build"
    what(w, item)
    finish(w, p, hostSessionId="local_abc")
    look(w), look(w)
    assert told(w) == ["Agents page build: finished its turn"]


def test_several_that_match_are_named_and_none_is_picked(w):
    claude(w, title="Build one")
    p = sleeper(w)
    other = SID.replace("1", "3")
    registry(w, p, "busy", sid=other)
    record({"type": "custom-title", "customTitle": "Build two"}, user(), sid=other)
    ok, text = w.engine.add("watcher", {"kind": "session", "which": "Build"}, "=person")
    assert not ok and "Build one" in text and "Build two" in text
    assert appsettings.items("watcher").items == []


# --- a Codex session -------------------------------------------------------------------------

def test_codex_cannot_say_it_needs_an_answer_and_says_why(w):
    codex(w)
    held = codex_lock()
    item = add(w, "session", THREAD)
    look(w)
    got = {c["key"]: c["why"] for c in status(item)["cannot"]}
    assert "Codex" in got["answer"] and "\n" not in got["answer"]
    held.close()


@pytest.mark.parametrize("kind,more,phrase", [
    ("task_complete", {}, "finished its turn"),
    ("task_complete", {"error": {"codex_error_info": "usage_limit_exceeded"}},
     "stopped: usage limit"),
    ("task_complete", {"error": {"codex_error_info": "other"}}, "stopped: hit an error"),
    ("turn_aborted", {}, "was stopped before it finished"),
])
def test_how_a_codex_turn_ended(w, kind, more, phrase):
    codex(w)
    held = codex_lock()
    item = add(w, "session", THREAD)
    what(w, item)
    look(w)
    event(kind, turn_id="t1", **more)
    held.close()
    look(w), look(w)
    assert told(w) == [f"Fix the login page: {phrase}"]


@pytest.mark.parametrize("watched,kind,turn,result", [
    ("t1", "task_complete", None, appwatch.sessions.DONE),
    ("", "task_started", "t2", appwatch.sessions.LOST),
    ("", "task_started", None, appwatch.sessions.LOST),
    (None, "task_complete", None, None),
    (None, "task_started", "t2", "busy"),
])
def test_codex_progress_with_a_missing_turn_id(w, watched, kind, turn, result):
    codex(w)
    path = rollout()
    path.write_bytes(b"")
    cursor = [*appwatch.local.signature(path)[:2], 0, watched]
    event(kind, **({"turn_id": turn} if turn else {}))
    got, _ = appwatch.sessions.codex_progress(path, appwatch.local.signature(path), cursor)
    assert got == result


@pytest.mark.parametrize("extra", [0, 400])
def test_codex_progress_skips_large_records_after_the_newline(w, monkeypatch, extra):
    codex(w)
    sessions, path = appwatch.sessions, rollout()
    monkeypatch.setattr(sessions, "TAIL_MAX", 256)
    path.write_bytes(b"x" * (255 + extra))
    mark = appwatch.local.signature(path)
    cursor = [*mark[:2], 0, "t1"]
    assert sessions.codex_progress(path, mark, cursor) == ("busy", cursor)
    with path.open("ab") as out:
        out.write(b"\n")
    event("task_complete", turn_id="t1")
    mark = appwatch.local.signature(path)
    assert sessions.codex_progress(path, mark, cursor) == (sessions.DONE, [*mark[:3], None])


def test_codex_tail_cannot_start_in_an_unfinished_large_record(w, monkeypatch):
    codex(w)
    sessions, path = appwatch.sessions, rollout()
    monkeypatch.setattr(sessions, "TAIL_MAX", 65536)
    path.write_bytes(b"x" * 65537)
    with pytest.raises(ValueError):
        sessions.tail(path, tuple(appwatch.local.signature(path)), True, progress=True)


@pytest.mark.parametrize("restart", [False, True])
def test_a_codex_watch_reports_its_turn_before_a_later_turn(w, restart):
    codex(w)
    item = add(w, "session", THREAD)
    what(w, item)
    event("task_complete", turn_id="t1", error={"codex_error_info": "usage_limit_exceeded"})
    event("task_started", turn_id="t2")
    event("task_complete", turn_id="t2")
    if restart:
        w.engine = engine(w)
    look(w)
    assert told(w) == ["Fix the login page: stopped: usage limit"]


def test_a_codex_watch_follows_the_next_turn_after_a_disabled_ending(w):
    codex(w)
    item = add(w, "session", THREAD)
    what(w, item)
    values(w, item, error=False)
    event("task_complete", turn_id="t1", error={"codex_error_info": "usage_limit_exceeded"})
    event("task_started", turn_id="t2")
    look(w)
    assert status(item)["state"] == "stopped: usage limit"
    assert told(w) == []
    event("task_complete", turn_id="t2")
    look(w)
    assert told(w) == ["Fix the login page: finished its turn"]


def test_a_codex_turn_nobody_holds_the_lock_of_ended_without_finishing(w):
    codex(w)
    held = codex_lock()
    item = add(w, "session", THREAD)
    what(w, item)
    look(w), look(w)
    assert told(w) == []
    held.close()
    look(w), look(w), look(w)
    assert told(w) == ["Fix the login page: ended without finishing"]


# --- a program ---------------------------------------------------------------------------------

@pytest.mark.parametrize("exit_status,phrase", [(0, "ended without an error"), (7 << 8, "failed"),
                                                (9, "was killed"),
                                                (None, "ended; can't tell how")])
def test_how_a_program_ended(w, exit_status, phrase):
    p = sleeper(w)
    item = add(w, "program", str(p.pid))
    what(w, item)
    look(w)
    w.exits[:] = [exit_status]
    end(p)
    look(w)
    assert told(w) == [f"sleep: {phrase}"]


def test_a_program_cannot_ask_for_an_answer(w):
    item = add(w, "program", str(sleeper(w).pid))
    look(w)
    assert "answer" in cannot(item) and "finished" not in cannot(item)


def test_the_real_exit_status_reader_never_guesses(w):
    p = sleeper(w)
    fd = os.pidfd_open(p.pid)
    try:
        assert appwatch.World().exit_status(fd) is None, "it has not ended"
        end(p)
        assert appwatch.World().exit_status(fd) in (None, 9)
    finally:
        os.close(fd)


def test_another_process_with_the_same_id_is_not_the_program_watched(w):
    p = sleeper(w)
    boot = open("/proc/sys/kernel/random/boot_id").read().strip()
    item, why = appsettings.add_item("watcher", "program",
                                     {"pid": p.pid, "start": "1", "boot": boot,
                                      "title": "make"}, "=person")
    assert item, why
    what(w, item["id"])
    look(w), look(w)
    assert told(w) == ["make: ended while I wasn't watching; can't tell how"]
    assert p.poll() is None


def test_a_restarted_computer_is_said(w):
    item, why = appsettings.add_item("watcher", "program",
                                     {"pid": os.getpid(), "start": start_of(os.getpid()),
                                      "boot": "another-boot", "title": "make"}, "=person")
    assert item, why
    what(w, item["id"])
    look(w)
    assert told(w) == ["make: stopped: the computer restarted"]


def unit(active, result="success", invocation="aaa", load="loaded", status_="0"):
    return {"LoadState": load, "ActiveState": active, "Result": result,
            "ExecMainStatus": status_, "InvocationID": invocation}


@pytest.mark.parametrize("after,phrase", [
    (unit("inactive"), "ended without an error"),
    (unit("failed", "exit-code", status_="1"), "failed"),
    (unit("failed", "signal", status_="9"), "was killed"),
    (unit("inactive", load="not-found", invocation=""), "ended; can't tell how"),
    (unit("active", invocation="bbb"), "ended; can't tell how"),
])
def test_how_a_service_ended(w, after, phrase):
    w.run.units["backup.service"] = unit("active")
    item = add(w, "program", "backup.service")
    what(w, item)
    look(w)
    assert told(w) == []
    w.run.units["backup.service"] = after
    look(w), look(w)
    assert told(w) == [f"backup.service: {phrase}"]


def test_a_service_that_never_was_cannot_be_watched(w):
    ok, _ = w.engine.add("watcher", {"kind": "program", "which": "nothing.service"}, "=person")
    assert not ok


def test_systemctl_that_cannot_answer_says_nothing(w):
    w.run.units["backup.service"] = unit("active")
    add(w, "program", "backup.service")
    w.run.failing.add("systemctl")
    look(w), look(w)
    assert told(w) == []


# --- a file ---------------------------------------------------------------------------------------

def test_a_download_renamed_into_place_has_arrived(w):
    d = w.home / "Downloads"
    d.mkdir()
    (d / "a.zip.part").write_bytes(b"x" * 10)
    item = add(w, "file", str(d / "a.zip"))
    what(w, item)
    values(w, item, stuck=False)
    look(w), look(w, 700)
    assert told(w) == []
    (d / "a.zip.part").rename(d / "a.zip")
    look(w), look(w, 90)
    assert told(w) == ["a.zip: arrived"]


def test_a_placeholder_beside_a_part_file_is_not_a_finished_download(w):
    d = w.home / "Downloads"
    d.mkdir()
    (d / "a.zip").write_bytes(b"")
    (d / "a.zip.part").write_bytes(b"x")
    item = add(w, "file", str(d / "a.zip"))
    values(w, item, stuck=False)
    look(w, 90), look(w, 900), look(w, 900)
    assert told(w) == []


def test_removing_the_partial_download_does_not_finish_a_file_still_being_written(w):
    dest, part = w.home / "out.zip", w.home / "out.zip.part"
    part.write_bytes(b"download")
    with dest.open("wb") as writer:
        item = add(w, "file", str(dest))
        what(w, item)
        writer.write(b"still copying")
        writer.flush()
        part.unlink()
        look(w), look(w, 90)
        assert told(w) == [] and item in items()
    look(w)
    assert told(w) == ["out.zip: stopped changing"]


def test_a_file_that_stops_changing_is_never_called_complete(w):
    f = w.home / "out.log"
    with f.open("w") as writer:
        writer.write("a")
        writer.flush()
        item = add(w, "file", str(f))
        what(w, item)
        look(w), look(w, 90)
        assert told(w) == [], "somebody still has it open"
        writer.write("b")
    look(w), look(w, 90), look(w, 90)
    assert told(w) == ["out.log: stopped changing"]


def test_a_file_held_open_and_unchanged_is_stuck(w):
    f = w.home / "out.log"
    with f.open("w") as writer:
        writer.write("a")
        writer.flush()
        item = add(w, "file", str(f))
        what(w, item)
        look(w), look(w, 700), look(w, 700)
    assert len(told(w)) == 1 and "has not changed for" in told(w)[0]


def test_a_deleted_file_is_gone_and_a_file_cannot_ask_or_fail(w):
    f = w.home / "out.log"
    f.write_text("a")
    with f.open("a"):
        item = add(w, "file", str(f))
        what(w, item)
        look(w)
        assert {"answer", "error"} <= cannot(item)
        f.unlink()
        look(w), look(w)
    assert told(w) == ["out.log: is gone"]


def test_a_file_on_the_shared_list_is_not_watched(w):
    (w.home / "private").mkdir()
    f = w.home / "private" / "keys"
    f.write_text("a")
    write(w, neverTouch=["~/private"])
    ok, why = w.engine.add("watcher", {"kind": "file", "which": str(f)}, "=person")
    assert not ok and why


@pytest.mark.parametrize("suffix", [".part", ".crdownload", ".partial"])
def test_file_watch_only_stats_allowed_download_names(w, monkeypatch, suffix):
    path = w.home / "download"
    item = add(w, "file", str(path))
    names = []
    real = appwatch.local.signature

    def signature(name):
        names.append(name)
        return real(name)

    monkeypatch.setattr(appwatch.local, "signature", signature)
    write(w, neverTouch=["~/download" + suffix])
    look(w)
    assert status(item)["state"] == "watching"
    allowed = set(appwatch.local.download_paths(str(path))) - {str(path) + suffix}
    assert set(names) == allowed
    names.clear()
    add(w, "file", str(path))
    assert set(names) == allowed
    names.clear()
    write(w, neverTouch=[])
    look(w)
    assert str(path) + suffix in names


def test_a_refused_download_link_does_not_pause_the_watch(w):
    put(w, "watcher", excludedPaths={"ignoreFile": "private-paths"})
    (w.root / "watcher/private-paths").write_text("private/\n")
    approve(w, "watcher")
    path = w.home / "download"
    item = add(w, "file", str(path))
    private = w.home / "private"
    private.mkdir()
    (private / "download").touch()
    path.with_suffix(".part").symlink_to(private / "download")
    look(w)
    assert status(item)["state"] == "watching"


def test_an_excluded_download_name_is_never_looked_at(w, monkeypatch):
    put(w, "watcher", excludedPaths={"ignoreFile": "private-paths"})
    (w.root / "watcher/private-paths").write_text("*.part\n")
    approve(w, "watcher")
    names, real = [], appwatch.local.signature
    monkeypatch.setattr(appwatch.local, "signature", lambda p: names.append(p) or real(p))
    path = w.home / "download"
    item = add(w, "file", str(path))
    look(w)
    assert status(item)["state"] == "watching"
    assert str(path) in names and str(path) + ".crdownload" in names
    assert str(path) + ".part" not in names


def test_a_download_name_in_an_unsure_store_pauses_the_watch(w, monkeypatch):
    import permission_hook
    path = w.home / "download"
    item = add(w, "file", str(path))
    real = permission_hook.private_store_check
    monkeypatch.setattr(permission_hook, "private_store_check", lambda tool, args: (
        ("?", "can't tell") if args["file_path"].endswith(".part") else real(tool, args)))
    look(w)
    assert status(item)["state"] == "paused: can't check the file rules"


def test_a_download_name_that_cannot_be_checked_pauses_the_watch(w, monkeypatch):
    import exclusions

    put(w, "watcher", excludedPaths={"ignoreFile": "private-paths"})
    (w.root / "watcher/private-paths").write_text("private/\n")
    approve(w, "watcher")
    path = w.home / "download"
    item = add(w, "file", str(path))
    real = exclusions.judge_path

    def judge(name, *args):
        if name == str(path) + ".part":
            return exclusions.Verdict(False, rule="too-slow")
        return real(name, *args)

    monkeypatch.setattr(exclusions, "judge_path", judge)
    look(w)
    assert status(item)["state"].startswith("paused")


def test_a_file_watch_rejects_a_path_with_trailing_space(w):
    path = w.home / "download"
    path.write_text("a file")
    ok, _ = w.engine.add("watcher", {"kind": "file", "which": str(path) + " "}, "=person")
    assert not ok and not items()


def test_a_file_watch_checks_the_approved_ignore_bytes(w):
    import runtime

    put(w, "watcher", excludedPaths={"ignoreFile": "private-paths"})
    ignore = w.root / "watcher/private-paths"
    ignore.write_text("private/\n")
    approve(w, "watcher")
    cfg = runtime.Config()
    spec = cfg.agent_by_id("watcher")
    assert spec["ignoreSha"]
    ignore.write_text("elsewhere/\n")
    with pytest.raises(appwatch.Pause, match="excluded"):
        appwatch.local.path_allowed(cfg, spec, str(w.home / "download"), "=person")


def test_a_file_listed_afterwards_pauses_and_says_why(w):
    (w.home / "work").mkdir()
    f = w.home / "work" / "a"
    f.write_text("a")
    item = add(w, "file", str(f))
    link = w.home / "innocent"
    link.symlink_to(f)
    linked = add(w, "file", str(link))
    write(w, neverTouch=["~/work"])
    f.write_text("changed")
    look(w), look(w, 900)
    assert told(w) == ["Something needs you"] * 2
    for one in (item, linked):
        assert status(one)["state"].startswith("paused") and status(one)["tone"] == "problem"
    write(w, neverTouch="not a list")
    look(w)
    assert status(item)["state"].startswith("paused")


def test_agent_voices_own_private_files_are_not_watched(w):
    ok, _ = w.engine.add("watcher", {"kind": "file",
                                     "which": str(w.saved / "watcher" / "watches.json")}, "=person")
    assert not ok


# --- a window ----------------------------------------------------------------------------------

def test_words_that_appear_in_a_window_are_told_and_old_ones_are_not(w):
    w.run.clients = [window("build")]
    w.run.text = "$ make\nold words: done already"
    item = add(w, "window", "build", says_finished=["BUILD SUCCESSFUL"],
               says_answer=["done already"])
    what(w, item)
    look(w)
    assert told(w) == []
    w.run.picture, w.run.text = b"png-two", "BUILD SUCCESSFUL in 3s"
    look(w), look(w)
    assert told(w) == ["build: the window now shows words you asked about"]
    assert any(a[:3] == ["grim", "-T", "1800000a"] for a, _ in w.run.calls)
    assert len(w.run.of("grim")) >= 3, "the first picture of a hidden window is stale"


def test_the_same_picture_is_not_read_again(w):
    w.run.clients = [window("build")]
    add(w, "window", "build", says_finished=["never"])
    look(w)
    n = len(w.run.of("tesseract"))
    look(w), look(w)
    assert len(w.run.of("tesseract")) == n


def test_a_window_cannot_say_it_finished_on_its_own(w):
    w.run.clients = [window("build")]
    item = add(w, "window", "build")
    look(w)
    assert {"finished", "answer", "error"} <= cannot(item)


def test_an_unchanged_long_window_title_does_not_finish_a_watch(w):
    title = "Editor " + "z" * 85
    w.run.clients = [window(title + " Done")]
    item = add(w, "window", "Editor", says_finished=["Done"])
    look(w)
    assert item in items() and not told(w)
    w.run.clients = [window(title)]
    look(w)
    w.run.clients = [window(title + " Done")]
    look(w)
    assert item not in items() and len(told(w)) == 1


def test_a_disabled_window_error_does_not_hide_an_enabled_question(w):
    w.run.clients = [window("build")]
    item = add(w, "window", "build", says_error=["Failed"], says_answer=["Continue?"])
    values(w, item, error=False)
    w.run.clients = [window("build Failed. Continue?")]
    look(w), look(w)
    assert w.run.sent("notify-send") == [appwatch.FIXED["answer"]]
    assert item in items()


def test_different_window_questions_are_reported_on_consecutive_looks(w):
    w.run.clients = [window("build")]
    add(w, "window", "build", says_answer=["confirm", "continue"])
    w.run.clients = [window("build confirm")]
    look(w)
    w.run.clients = [window("build continue")]
    look(w), look(w)
    assert w.run.sent("notify-send") == [appwatch.FIXED["answer"]] * 2


def test_no_picture_is_ever_taken_without_the_permission(w):
    put(w, "watcher", watches={"kinds": ["window"], "pictures": False})
    approve(w, "watcher")
    w.run.clients = [window("build")]
    item = add(w, "window", "build", says_finished=["SUCCESS"])
    look(w), look(w, 900)
    assert w.run.of("grim") == [] and w.run.of("tesseract") == []
    assert "stuck" in cannot(item)
    what(w, item)
    w.run.clients = [window("build: SUCCESS")]
    look(w)
    assert told(w) == ["build: the window now shows words you asked about"]


def test_a_window_that_closed(w):
    w.run.clients = [window("build")]
    item = add(w, "window", "build")
    what(w, item)
    look(w)
    w.run.clients = []
    look(w), look(w)
    assert told(w) == ["build: the window closed"]


def test_hyprland_not_answering_is_not_a_closed_window(w):
    w.run.clients = [window("build")]
    add(w, "window", "build")
    w.run.failing.add("hyprctl")
    look(w), look(w)
    assert told(w) == []


def test_a_window_that_has_not_changed_is_stuck(w):
    w.run.clients = [window("build")]
    item = add(w, "window", "build")
    what(w, item)
    look(w), look(w, 700), look(w, 700)
    assert len(told(w)) == 1 and "has not changed for" in told(w)[0]


def test_undo_stop_keeps_a_window_question_already_reported(w):
    w.run.clients = [window("build"), window("other", address="0xdef", stable="1800000b")]
    item = add(w, "window", "build", says_answer=["continue?"])
    add(w, "window", "other")
    w.run.clients[0]["title"] = "build continue?"
    look(w)
    assert w.run.sent("notify-send") == [appwatch.FIXED["answer"]]
    stopped = ask(w, "watcher", "stop", item=item, rev=items()[item]["rev"])
    assert stopped["ok"], stopped
    look(w)
    w.engine = engine(w)
    restored = appsettings.change("watcher", json.dumps(stopped["undo"]).encode(), "page")
    assert restored["ok"], restored
    look(w)
    assert w.run.sent("notify-send") == [appwatch.FIXED["answer"]]


def test_undo_an_ending_looks_at_the_window_afresh(w):
    w.run.clients = [window("build")]
    item = add(w, "window", "build", says_finished=["done"], says_error=["failed"])
    w.run.clients = [window("build done")]
    look(w)
    assert item not in items()
    assert w.run.sent("notify-send") == [appwatch.FIXED["finished"]]
    stopped, = appsettings.items("watcher").stopped
    restored = ask(w, "watcher", "restore", item=item, rev=stopped["item"]["rev"])
    assert restored["ok"], restored
    w.run.clients = [window("build failed")]
    look(w)
    assert w.run.sent("notify-send") == [appwatch.FIXED["finished"], appwatch.FIXED["error"]]


@pytest.mark.parametrize("key", ["answer", "stuck"])
def test_a_nonterminal_notice_records_activity_once_despite_a_retry(w, key):
    w.run.clients = [window("build")]
    item = add(w, "window", "build", says_answer=["continue?"])
    look(w)
    w.run.failing.add("notify-phone")
    if key == "answer":
        w.run.clients[0]["title"] = "build continue?"
    look(w, 700)
    assert w.run.sent("notify-send") == [appwatch.FIXED[key]]
    activity = appactivity.read("watcher")
    assert len(activity) == 1 and activity[0]["title"].startswith("build: ")
    assert items()[item]
    w.run.failing.remove("notify-phone")
    look(w)
    assert appactivity.read("watcher") == activity
    assert len(told(w)) == 2


@pytest.mark.parametrize("key", ["answer", "stuck"])
def test_editing_a_watch_during_send_keeps_its_activity(w, monkeypatch, key):
    w.run.clients = [window("build")]
    item = add(w, "window", "build", says_answer=["continue?"])
    look(w)
    if key == "answer":
        w.run.clients = [window("build continue?")]
    real = appwatch.send

    def send(*args):
        values(w, item, phone=False)
        return real(*args)

    monkeypatch.setattr(appwatch, "send", send)
    look(w, 700)
    assert w.run.sent("notify-send") == [appwatch.FIXED[key]]
    assert len(appactivity.read("watcher")) == 1


def test_writing_a_chats_new_places_does_not_recreate_a_removed_agent(w, monkeypatch):
    claude(w)
    item = add(w, "session", SID)
    real = appwatch.sessions.where

    def where(target, seen, evidence):
        real(target, seen, evidence)
        seen.folders.add(str(w.home / "new-place"))
        assert appsettings.trash("watcher") == ""

    monkeypatch.setattr(appwatch.sessions, "where", where)
    look(w)
    assert w.engine.memory["watcher"]["items"][item]["state"] == appwatch.UNKNOWN
    assert not (w.saved / "watcher").exists()


def test_poll_does_not_recreate_the_saved_folder_of_a_removed_agent(w, monkeypatch):
    w.run.clients = [window("build")]
    add(w, "window", "build")

    def remove_during_observation(*args):
        assert appsettings.trash("watcher") == ""

    monkeypatch.setattr(w.engine, "observe", remove_during_observation)
    look(w)
    assert not (w.saved / "watcher").exists()


@pytest.mark.parametrize("terminal", [False, True])
def test_recording_a_watch_notice_does_not_recreate_a_removed_agent(w, monkeypatch, terminal):
    if terminal:
        path = w.home / "download"
        path.with_suffix(".part").write_text("downloading")
        add(w, "file", str(path))
    else:
        w.run.clients = [window("build")]
        add(w, "window", "build", says_answer=["continue?"])
    look(w)
    record = appactivity.record
    recorded = []

    def remove_before_record(*args, **kw):
        assert appsettings.trash("watcher") == ""
        recorded.append(record(*args, **kw))
        return recorded[-1]

    monkeypatch.setattr(appactivity, "record", remove_before_record)
    if terminal:
        path.with_suffix(".part").rename(path)
    else:
        w.run.clients[0]["title"] = "build continue?"
    look(w)
    assert recorded == [False]
    assert not (w.saved / "watcher").exists()


@pytest.mark.parametrize("answered", [True, False])
def test_a_quiet_window_question_stays_pending_only_while_visible(w, answered):
    w.run.clients = [window("build already visible")]
    item = add(w, "window", "build", says_answer=["continue?", "already visible"])
    look(w)
    # Only the new words can keep the notice pending.
    start = time.strftime("%H:%M", time.localtime(w.clock.t - 600))
    end_time = time.strftime("%H:%M", time.localtime(w.clock.t + 1800))
    values(w, item, quietOn=True, quiet=[start, end_time], stuck=False)
    w.run.clients = [window("build already visible continue?")]
    look(w)
    assert "will tell you" in status(item)["state"]
    if answered:
        w.run.clients = [window("build already visible")]
        w.run.picture = b"after answering"
    look(w, 3600)
    assert w.run.sent("notify-send") == ([] if answered else [appwatch.FIXED["answer"]])


@pytest.mark.parametrize("legacy", [False, True])
def test_a_disabled_window_event_leaves_a_visible_question_waiting(w, legacy):
    w.run.clients = [window("build")]
    item = add(w, "window", "build", says_answer=["continue?"], says_error=["failed"])
    start = time.strftime("%H:%M", time.localtime(w.clock.t - 600))
    end_time = time.strftime("%H:%M", time.localtime(w.clock.t + 1800))
    values(w, item, quietOn=True, quiet=[start, end_time], error=False)
    w.run.clients = [window("build continue?")]
    look(w)
    pending = w.engine.memory["watcher"]["items"][item]["pending"]
    if legacy:
        del pending["words"]
    w.run.clients = [window("build continue? failed")]
    look(w, 3600)
    assert w.run.sent("notify-send") == [appwatch.FIXED["answer"]]


# --- the lock ------------------------------------------------------------------------------------

def looks_at_windows(w):
    return len(w.run.of("grim")) + len(w.run.of("hyprctl")) + len(w.run.of("tesseract"))


@pytest.mark.parametrize("how", ["asked", "told"])
def test_locked_windows_pause_and_the_rest_carry_on(w, how):
    w.run.clients = [window("build")]
    watched = add(w, "window", "build", says_finished=["SUCCESS"])
    p = claude(w)
    add(w, "session", SID)
    look(w)
    if how == "asked":
        w.lock[0] = True
    else:
        w.engine.set_locked(True)
    before = looks_at_windows(w)
    w.run.picture, w.run.text = b"png-two", "SUCCESS"
    w.run.clients = [window("build SUCCESS")]
    finish(w, p)
    look(w), look(w), look(w, 900)
    assert looks_at_windows(w) == before
    assert told(w) == ["Something needs you"], "the session carried on"
    assert "locked" in status(watched)["state"]
    w.lock[0] = False
    w.engine.set_locked(False)
    look(w)
    assert len(told(w)) == 2


def test_a_lock_that_cannot_be_told_keeps_the_last_answer(w):
    w.run.clients = [window("build")]
    add(w, "window", "build")
    look(w)
    w.lock[0] = True
    look(w)
    w.lock[0] = None
    n = len(w.run.of("hyprctl"))
    look(w)
    assert len(w.run.of("hyprctl")) == n


# --- judged every time, and after a restart ------------------------------------------------------

@pytest.mark.parametrize("undo", ["revoked", "edited", "kind", "choices"])
def test_a_watch_that_may_not_go_on_pauses_and_says_why(w, undo):
    p = claude(w)
    item = add(w, "session", SID)
    if undo == "revoked":
        write(w, appAgentApprovals=[])
    elif undo == "edited":
        (w.root / "watcher" / "instructions.md").write_text("something else")
    elif undo == "kind":
        put(w, "watcher", watches={"kinds": ["file"], "pictures": False})
        approve(w, "watcher")
    else:
        (w.saved / "watcher" / "choices.json").write_text("{}")
    finish(w, p)
    look(w), look(w)
    assert told(w) == ([] if undo == "revoked" else ["Something needs you"])
    assert item in items()
    assert status(item)["state"].startswith("paused") and status(item)["tone"] == "problem"


def test_an_unreadable_list_is_said_once_and_never_replaced(w):
    add(w, "program", str(sleeper(w).pid))
    f = w.saved / "watcher" / "watches.json"
    f.write_text("{broken")
    look(w), look(w), look(w)
    assert f.read_text() == "{broken"
    assert appsettings.items("watcher").state == "unreadable"
    assert len(w.run.sent("notify-send")) == 1 and told(w) == []
    ok, why = w.engine.add("watcher", {"kind": "program", "which": str(os.getpid())}, "=person")
    assert not ok and "can't be read" in why


def test_a_restart_tells_what_happened_meanwhile_once(w):
    p = claude(w)
    add(w, "session", SID)
    q = sleeper(w)
    program = add(w, "program", str(q.pid))
    what(w, program)
    look(w)
    finish(w, p)
    end(q)
    w.engine = engine(w)
    look(w), look(w)
    assert sorted(told(w)) == ["Something needs you",
                               "sleep: ended while I wasn't watching; can't tell how"]
    w.engine = engine(w)
    look(w), look(w)
    assert len(told(w)) == 2


def test_a_stopped_watch_reports_nothing(w):
    p = sleeper(w)
    item = add(w, "program", str(p.pid))
    ok, _ = w.engine.stop("watcher", item, None)
    assert ok
    end(p)
    look(w), look(w)
    assert told(w) == []


@pytest.mark.parametrize("pause", [False, True])
def test_a_watch_stopped_during_verification_sends_no_notice(w, monkeypatch, pause):
    p = claude(w)
    item = add(w, "session", SID)

    def stop(*args, **kwargs):
        assert w.engine.stop("watcher", item, None)[0]
        if pause:
            raise appwatch.Pause("can't check that target now")

    if pause:
        monkeypatch.setattr(appwatch, "judge", stop)
        look(w)
    else:
        monkeypatch.setattr(appwatch.sessions, "verify", stop)
        finish(w, p)
        look(w), look(w)
    assert item not in items()
    assert not w.run.of("notify-send") and not w.run.of("notify-phone")


def test_an_agent_stops_only_what_it_asked_for(w):
    item = add(w, "program", str(sleeper(w).pid), by="=person")
    ok, _ = w.engine.stop("watcher", item, "theo")
    assert not ok and item in items()


CHAIN = "notes-helper+theo"


@pytest.mark.parametrize("change,why", [
    ("origin link", "no longer links"),
    ("target link", "no link"),
    ("collaboration", "Collaboration is off"),
    ("approval", "not approved"),
    ("asker quarantine", "notes-helper is quarantined"),
    ("origin quarantine", "theo is quarantined"),
    ("target quarantine", "watcher is quarantined"),
    ("crew", "crew settings can't be read"),
    ("settings", "Agent Voice's settings can't be read"),
])
def test_a_chain_watch_pauses_with_pending_news_and_resumes(linked, monkeypatch, change, why):
    w = linked
    item = add(w, "file", "~/report.txt", by=CHAIN)
    values(w, item, phoneText="what", desktop=False)
    observe = []
    monkeypatch.setattr(w.engine, "observe",
                        lambda *a: observe.append(1) or ("finished", "arrived"))
    w.run.failing.add("notify-phone")
    look(w)
    assert len(observe) == 1 and "pending" in w.engine.memory["watcher"]["items"][item]

    before = dict(w.values)
    if change == "origin link":
        write(w, crewLinks=[link("theo"), link("hazel")])
    elif change == "target link":
        write(w, crewLinks=[link("theo", allow=("delegate",)), link("theo", "notes-helper")])
    elif change == "collaboration":
        write(w, voiceAgents=[dict(a, collaboration="off") for a in before["voiceAgents"]])
    elif change == "approval":
        write(w, appAgentApprovals=[a for a in before["appAgentApprovals"] if a["id"] != "notes-helper"])
    elif change.endswith(" quarantine"):
        who = {"asker": "notes-helper", "origin": "theo", "target": "watcher"}[change.split()[0]]
        write(w, crewQuarantine=[who])
    elif change == "crew":
        write(w, crewLinks="broken")
    else:
        w.shell.write_text("broken")
    w.run.calls.clear()
    w.run.failing.clear()
    look(w)
    assert status(item)["state"].startswith("paused") and why in status(item)["state"]
    assert item in items() and len(observe) == 1
    assert [s for s in told(w) if "report.txt" in s] == []

    w.values.clear()
    write(w, **before)
    if change == "approval":
        approve(w, "notes-helper")
    look(w)
    assert "report.txt: arrived" in told(w) and item not in items()


@pytest.mark.parametrize("kind", ["program", "window", "session", "file"])
def test_delivery_checks_the_caller_after_the_look(linked, monkeypatch, kind):
    w = linked
    w.run.units["build.service"] = unit("active")
    w.run.clients = [window("build")]
    claude(w)
    item = add(w, kind, {"program": "build.service", "window": "build",
                         "session": SID, "file": "~/report.txt"}[kind], by=CHAIN)
    values(w, item, phoneText="what")
    verified = []
    for module, name in ((appwatch.sessions, "verify"), (appwatch.windows, "locate")):
        monkeypatch.setattr(module, name, lambda *a: verified.append(1))

    def observe(*args):
        write(w, crewLinks=[])
        return "finished", "ended"

    monkeypatch.setattr(w.engine, "observe", observe)
    look(w)
    assert status(item)["state"].startswith("paused: The Crew map no longer links theo")
    assert item in items()
    assert not verified
    assert w.run.sent("notify-send") == [appwatch.PAUSED]
    assert told(w) == ["Something needs you"]


def test_delivery_checks_the_caller_again_after_verifying_the_session(linked, monkeypatch):
    w = linked
    p = claude(w)
    item = add(w, "session", SID, by=CHAIN)
    what(w, item)
    real = appwatch.sessions.verify

    def verify(*args):
        real(*args)
        write(w, crewLinks=[])

    monkeypatch.setattr(appwatch.sessions, "verify", verify)
    finish(w, p)
    look(w), look(w)
    assert "no longer links theo" in status(item)["state"]
    assert w.run.sent("notify-send") == [appwatch.PAUSED]
    assert told(w) == ["Something needs you"]


def test_add_and_test_button_check_the_current_caller(linked, monkeypatch):
    w = linked
    args = {"kind": "file", "which": "~/report.txt"}
    item = add(w, "file", args["which"], by=CHAIN)
    real, resolved = appwatch.resolve, []

    def resolve(*args):
        resolved.append(1)
        target = real(*args)
        write(w, crewLinks=[])
        return target

    monkeypatch.setattr(appwatch, "resolve", resolve)
    assert not w.engine.add("watcher", args, CHAIN)[0] and resolved == [1]
    assert not w.engine.add("watcher", args, CHAIN)[0] and resolved == [1]
    assert not w.engine.act("notify.test", "watcher", item)[0]
    assert not told(w) and not w.run.of("notify-send")


@pytest.mark.parametrize("found", [True, False])
def test_a_session_choice_cannot_go_back_after_the_link_goes(linked, monkeypatch, found):
    w = linked
    claude(w)
    real, resolved = appwatch.resolve, []

    def resolve(*args):
        resolved.append(1)
        target = real(*args)
        write(w, crewLinks=[])
        if not found:
            raise appwatch.Pause("Several match. Fix the build.")
        return target

    monkeypatch.setattr(appwatch, "resolve", resolve)
    ok, reply = w.engine.add("watcher", {"kind": "session", "which": SID}, CHAIN)
    assert not ok and "Fix the build" not in reply and not items()
    assert resolved == [1]


def test_a_session_keeps_where_it_was_while_its_caller_had_no_link(linked):
    w = linked
    p = claude(w)
    item = add(w, "session", SID, by=CHAIN)
    folder = w.home / "Documents"
    registry(w, p, cwd=str(folder))
    links = w.values["crewLinks"]
    write(w, crewLinks=[])
    w.engine = engine(w)
    look(w)
    assert items()[item]["caller"] == CHAIN
    assert "no longer links theo" in status(item)["state"]
    leaves(w, p)
    write(w, crewLinks=links, neverTouch=["~/Documents"])
    look(w)
    assert status(item)["state"] == "paused: " + appwatch.SHUT


def test_list_and_stop_use_the_whole_caller(linked, monkeypatch):
    w = linked
    monkeypatch.setattr(appwatch.service, "engine", w.engine)

    def tool(name, word, **args):
        return apptools._tools[name][2](SimpleNamespace(agent="watcher", caller=word), args)

    words = ("=person", "theo", "hazel", CHAIN, "notes-helper+=person")
    watches = {}
    for k, word in enumerate(words):
        ok, reply = tool("watch_add", word, kind="file", which=f"~/file-{k}")
        assert ok, reply
        item = appsettings.items("watcher").items[-1]
        assert item["caller"] == word
        watches[word] = item["id"]
    assert tool("watch_stop", None, id=watches["=person"]) == (False, "there is no such watch")
    for word in words:
        ok, reply = tool("watch_list", word)
        assert ok
        assert {line.split()[0] for line in reply.splitlines()} == (
            set(watches.values()) if word == "=person" else {watches[word]})
    for word in words[1:]:
        for other in words:
            if other != word:
                assert tool("watch_stop", word, id=watches[other]) == (
                    False, "there is no such watch")
    for word in words[1:-1]:
        assert tool("watch_stop", word, id=watches[word]) == (True, "Stopped.")
        assert tool("watch_list", word) == (True, "No watches.")
    assert tool("watch_stop", "=person", id=watches[words[-1]]) == (True, "Stopped.")
    assert tool("watch_stop", "=person", id=watches["=person"]) == (True, "Stopped.")


def test_the_main_agents_watch_needs_its_link(linked):
    w = linked
    args = {"kind": "file", "which": "~/report.txt"}
    assert not w.engine.add("watcher", args, "main")[0]
    links = w.values["crewLinks"]
    write(w, crewLinks=[*links, link("main")])
    item = add(w, "file", args["which"], by="main")
    assert items()[item]["caller"] == items()[item]["by"] == "main"
    assert item in w.engine.listing("watcher", "main")[1]
    look(w)
    assert status(item)["state"] == "watching"
    write(w, crewLinks=links)
    look(w)
    assert status(item)["state"] == "paused: The Crew map has no link from main to watcher for a watch."


def test_old_watches_only_run_when_the_caller_is_certain(linked):
    w = linked
    mine = add(w, "file", "~/mine")
    theirs = add(w, "file", "~/theirs", by="theo")
    appsettings._save_items("watcher", [{k: v for k, v in i.items() if k != "caller"}
                                       for i in items().values()], [])
    w.engine = engine(w)
    look(w)
    assert status(mine)["state"] == "watching"
    assert "before Agent Voice kept who it was for. Stop it and ask again." in status(theirs)["state"]
    ok, reply = w.engine.listing("watcher")
    assert ok and f"{mine} mine file" in reply and f"{theirs} - file" in reply
    assert w.engine.listing("watcher", "theo") == (True, "No watches.")
    assert w.engine.stop("watcher", theirs, "theo") == (False, "there is no such watch")
    assert w.engine.stop("watcher", theirs, None) == (True, "Stopped.")


@pytest.mark.parametrize("agent", ["watcher", "notes-helper"])
@pytest.mark.parametrize("rule", ["never", "excluded"])
def test_both_agents_file_rules_hold_for_a_chain(linked, agent, rule):
    w = linked
    item = add(w, "file", "~/private/report.txt", by=CHAIN)
    if rule == "never":
        part = {"part": "path-list", "key": "neverTouch", "label": "Never touch",
                "rule": "paths.never", "default": []}
        put(w, agent, page=lambda p: p["sections"][0]["parts"].append(part))
        assert ask(w, agent, "start")["ok"]
        approve(w, agent)
        rev = appwatch.runtime.Config().agent_by_id(agent)["settings"]["rev"]
        assert ask(w, agent, "set", rev=rev, values={"neverTouch": ["~/private"]})["ok"]
        why = "the file rules do not allow"
    else:
        put(w, agent, excludedPaths={"ignoreFile": "private-paths"})
        (w.root / agent / "private-paths").write_text("private/\n")
        approve(w, agent)
        why = "this file is excluded"
    look(w)
    assert why in status(item)["state"]
    assert w.engine.listing("watcher", CHAIN)[1] == f"{item} - file paused"


def test_a_file_list_checks_now_and_stops_at_one_hang(w, monkeypatch):
    ids = [add(w, "file", f"~/out/file-{n}") for n in range(3)]
    assert "file-0" in w.engine.listing("watcher")[1]
    write(w, neverTouch=["~/out"])
    assert all(f"{i} - file" in w.engine.listing("watcher")[1] for i in ids)
    waits = []

    def hangs(key, fn):
        waits.append(key)
        raise TimeoutError

    monkeypatch.setattr(appwatch.local, "bounded", hangs)
    reply = w.engine.listing("watcher")[1]
    assert all(f"{i} - file" in reply for i in ids)
    assert len(waits) == 1


def test_one_callers_hung_file_check_does_not_hold_up_another(linked, monkeypatch):
    w = linked
    first = add(w, "file", "~/out", by=CHAIN)
    second = add(w, "file", "~/out", by="notes-helper+=person")
    release = Event()
    bounded, allowed = appwatch.local.bounded, appwatch.local.path_allowed

    def waits(cfg, spec, path, word, **kw):
        if word == CHAIN:
            release.wait(10)
        return allowed(cfg, spec, path, word, **kw)

    monkeypatch.setattr(appwatch.local, "path_allowed", waits)
    monkeypatch.setattr(appwatch.local, "bounded", lambda key, fn: bounded(key, fn, 0.3))
    try:
        assert w.engine.listing("watcher", CHAIN)[1] == f"{first} - file unknown"
        assert w.engine.listing("watcher", "notes-helper+=person")[1] == f"{second} out file unknown"
    finally:
        release.set()
        for thread in list(appwatch.local._hung.values()):
            thread.join(2)


@pytest.mark.parametrize("word", ["theo", "main"])
def test_a_direct_caller_needs_its_own_right_now(linked, monkeypatch, word):
    w = linked
    write(w, crewLinks=[link(word, allow=("delegate",))], mainCollaboration="allow")
    cfg = appwatch.runtime.Config
    refusal = appwatch.crew_links.watch_refusal
    assert refusal(word, "watcher", cfg()) == ""
    write(w, crewLinks=[link(word, allow=("message",))])
    assert "no link" in refusal(word, "watcher", cfg())
    write(w, crewLinks=[link(word)], crewQuarantine=[word])
    assert "quarantined" in refusal(word, "watcher", cfg())
    write(w, crewQuarantine=[], mainCollaboration="off",
          voiceAgents=[dict(a, collaboration="off") for a in w.values["voiceAgents"]])
    assert "Collaboration is off" in refusal(word, "watcher", cfg())
    write(w, mainCollaboration="allow",
          voiceAgents=[dict(a, collaboration="allow") for a in w.values["voiceAgents"]])
    with monkeypatch.context() as m:
        m.setattr(cfg, "caller_refusal", lambda self, word: "No caller.")
        assert refusal(word, "watcher", cfg()) == "No caller."
    monkeypatch.setattr(appwatch.crew_links, "anyway", lambda *a: (True, "", "Its switch is off."))
    assert refusal(word, "watcher", cfg()) == "Its switch is off."


def test_the_watch_right_refuses_uncertain_callers_and_reads(w, monkeypatch):
    cfg = appwatch.runtime.Config()
    refusal = appwatch.crew_links.watch_refusal
    for word in (None, "theo+", {}):
        assert refusal(word, "watcher", cfg)
    monkeypatch.setattr(cfg, "crew", lambda: 1 / 0)
    assert refusal("theo", "watcher", cfg) == "Who may use this watch can't be checked."
    assert refusal("=person", "watcher", cfg) == ""


def test_one_look_breaking_does_not_stop_the_others(w):
    w.run.clients = [window("build")]
    add(w, "window", "build")
    p = claude(w)
    add(w, "session", SID)

    def boom(argv, **kw):
        if argv[0] == "hyprctl":
            raise RuntimeError("boom")
        return w.run(argv, **kw)
    w.engine.world.run = boom
    finish(w, p)
    look(w), look(w)
    assert told(w) == ["Something needs you"]


def test_status_after_the_daemon_stopped_does_not_claim_to_be_watching(w):
    claude(w)
    item = add(w, "session", SID)
    w.clock.t -= 3600
    w.engine.poll()
    assert "working" not in appwatch.status("watcher")["items"][item].get("state", "")


# --- the tools ------------------------------------------------------------------------------------

def test_the_three_tools_are_registered(w):
    apptools._load()
    assert {"watch_add", "watch_list", "watch_stop"} <= set(apptools._tools)
    assert set(apptools.due(__import__("runtime").Config().agent_by_id("watcher"), "=person")) \
        >= {"watch_add", "watch_list", "watch_stop"}


def test_lock_during_capture_discards_picture(w):
    w.run.clients = [window("build")]
    item = add(w, "window", "build", says_answer=["approve"])
    look(w)
    before = len(w.run.of("tesseract"))

    def lock_after_grim(argv, **kw):
        result = w.run(argv, **kw)
        if argv[0] == "grim":
            w.engine.set_locked(True)
        return result

    w.engine.world.run = lock_after_grim
    w.run.picture, w.run.text = b"new", "approve"
    look(w)
    assert "locked" in status(item)["state"]
    assert len(w.run.of("tesseract")) == before and not told(w)


def test_window_identity_after_compositor_restart(w, monkeypatch):
    w.run.clients = [window("build")]
    item = add(w, "window", "build")
    look(w)
    monkeypatch.setenv("HYPRLAND_INSTANCE_SIGNATURE", "another")
    w.run.clients = []
    look(w)
    assert "paused" in status(item)["state"] and told(w) == ["Something needs you"]
    w.run.clients = [window("build", stable="ab32")]
    look(w)
    assert status(item)["tone"] == "active"
    w.run.clients = []
    look(w)
    assert len(told(w)) == 2


def test_middle_link_on_never_touch_is_enough(w):
    private = w.home / "private"
    private.mkdir()
    (private / "link").symlink_to(w.home / "ok")
    public = w.home / "public"
    public.symlink_to(private / "link")
    write(w, neverTouch=["~/private"])
    ok, _ = w.engine.add("watcher", {"kind": "file", "which": str(public)}, "=person")
    assert not ok


def test_pending_file_rechecked_before_each_send(w):
    path = w.home / "log"
    path.write_text("a")
    item = add(w, "file", str(path))
    what(w, item)
    look(w)

    def deny_after_desktop(argv, **kw):
        result = w.run(argv, **kw)
        if argv[0] == "notify-send":
            write(w, neverTouch=["~/log"])
        return result

    w.engine.world.run = deny_after_desktop
    look(w, 90)
    assert told(w) == ["Something needs you"] and status(item)["state"].startswith("paused")
    write(w, neverTouch=[])
    look(w)
    assert len(told(w)) == 2 and item not in items()


def test_sidechain_cannot_finish_the_main_turn(w):
    p = claude(w)
    item = add(w, "session", SID)
    what(w, item)
    record(dict(assistant(), isSidechain=True), dict(turn_over(), isSidechain=True))
    registry(w, p, "idle")
    look(w), look(w)
    assert told(w) == ["Fix the build: stopped; can't tell how"]


def test_retry_survives_restart_and_never_repeats_desktop(w):
    p = sleeper(w)
    item = add(w, "program", str(p.pid))
    w.run.failing.add("notify-phone")
    end(p)
    look(w)
    assert item in items()
    w.engine = engine(w)
    w.run.failing.clear()
    look(w, 700)
    assert len(w.run.of("notify-send")) == 1 and item not in items()


def test_window_word_that_appears_before_the_first_poll(w):
    w.run.clients = [window("build")]
    add(w, "window", "build", says_finished=["done"])
    w.run.picture, w.run.text = b"second picture", "done"
    look(w)
    assert told(w) == ["Something needs you"]


def test_the_ten_second_hold_restarts_after_a_busy_status(w):
    p = claude(w)
    item = add(w, "session", SID)
    what(w, item)
    record(assistant(), turn_over())
    registry(w, p, "idle")
    look(w)
    registry(w, p, "busy")
    look(w)
    registry(w, p, "idle")
    look(w)
    assert not told(w)
    look(w)
    assert told(w) == ["Fix the build: finished its turn"]


def test_an_old_pending_answer_cannot_report_a_silenced_end(w):
    p = claude(w)
    item = add(w, "session", SID)
    values(w, item, finished=False)
    w.run.failing.add("notify-phone")
    registry(w, p, "waiting", "permission prompt")
    look(w)
    finish(w, p)
    w.run.failing.clear()
    look(w), look(w)
    assert len(told(w)) == 1 and item in items()
    assert "finished" in status(item)["state"]


@pytest.mark.parametrize("retry", [False, True])
def test_an_early_delivery_checks_whether_the_session_still_needs_an_answer(w, retry):
    p = claude(w)
    item = add(w, "session", SID)
    w.clock.t -= w.clock.t % 60
    if retry:
        values(w, item, every="5m")
        w.run.failing.add("notify-phone")
    else:
        start = time.strftime("%H:%M", time.localtime(w.clock.t - 600))
        end_time = time.strftime("%H:%M", time.localtime(w.clock.t + 60))
        values(w, item, every="5m", quietOn=True, quiet=[start, end_time])
    registry(w, p, "waiting", "permission prompt")
    look(w, 1)
    before = w.run.of("notify-phone")
    registry(w, p, "busy")
    w.run.failing.clear()
    look(w, 59)
    assert w.run.of("notify-phone") == before
    assert status(item)["state"] == "watching"


def test_a_non_due_watch_does_no_work(w, monkeypatch):
    import runtime
    claude(w)
    add(w, "session", SID)
    look(w)
    monkeypatch.setattr(runtime, "Config", lambda: pytest.fail("no settings due"))
    monkeypatch.setattr(appsettings, "items", lambda *a: pytest.fail("unchanged list"))
    look(w, 1)


def test_corrupt_memory_cannot_supply_a_message(w):
    claude(w)
    item = add(w, "session", SID)
    look(w)
    state_file = w.saved / "watcher" / "watch-state.json"
    state_file.write_text('{"items":{')
    assert appwatch.status("watcher") == {"items": {}}
    w.engine = engine(w)
    look(w)
    assert not told(w) and item in items()


def test_two_settling_files_share_one_process_walk(w, monkeypatch):
    import appwatch_local
    calls = []
    scan = appwatch_local.open_files

    def counted():
        calls.append(True)
        return scan()

    monkeypatch.setattr(appwatch_local, "open_files", counted)
    for name in ("one", "two"):
        path = w.home / name
        path.write_text("a")
        add(w, "file", str(path))
    look(w)
    assert not calls
    look(w, 90)
    assert len(calls) == 1 and len(told(w)) == 2


def test_codex_lock_on_a_different_btrfs_device(w, monkeypatch):
    sessions = appwatch.sessions
    folder = sessions.codex_home() / "thread-writer-locks"
    folder.mkdir(parents=True)
    path = folder / (THREAD + ".lock")
    path.touch()
    stat = path.stat()
    minor = os.minor(stat.st_dev) + 1
    monkeypatch.setattr(sessions, "read", lambda *args:
                        f"1: FLOCK ADVISORY WRITE 42 00:{minor:x}:{stat.st_ino}\n".encode())
    assert sessions.held(THREAD)


def test_idle_can_precede_duration_and_a_prompt_can_precede_busy(w):
    p = claude(w)
    item = add(w, "session", SID)
    what(w, item)
    record(assistant())
    registry(w, p, "idle")
    look(w)
    assert not told(w)
    record(turn_over())
    look(w)
    record(user())
    look(w)
    registry(w, p, "busy")
    look(w)
    assert not told(w)
    finish(w, p)
    look(w), look(w)
    assert told(w) == ["Fix the build: finished its turn"]


def test_even_an_error_needs_ten_seconds_with_the_same_status_timestamp(w):
    p = claude(w)
    add(w, "session", SID)
    record(api_error())
    registry(w, p, "idle")
    look(w)
    registry(w, p, "idle")
    look(w)
    w.engine = engine(w)
    look(w, 9)
    assert not told(w)
    w.engine = engine(w)
    look(w, 1)
    assert told(w) == ["Something needs you"]


def test_shell_is_still_watching(w):
    p = claude(w)
    item = add(w, "session", SID)
    finish(w, p)
    registry(w, p, "shell")
    look(w), look(w, 900)
    assert not told(w) and status(item)["state"] == "watching"


def test_terminal_name_without_custom_title(w):
    registry(w, sleeper(w), name="Build docs")
    record(user())
    item = add(w, "session", SID)
    assert items()[item]["label"] == "Build docs"


@pytest.mark.parametrize("done", [True, False])
def test_terminal_moves_to_another_session(w, done):
    p = claude(w)
    item = add(w, "session", SID)
    what(w, item)
    if done:
        record(assistant(), turn_over())
    registry(w, p, sid=THREAD)
    look(w)
    assert not told(w)
    w.engine = engine(w)
    look(w)
    phrase = "finished its turn" if done else "ended without finishing"
    assert told(w) == [f"Fix the build: {phrase}"]


def test_desktop_turn_changes_during_retry(w):
    p = sleeper(w)
    registry(w, p, hostSessionId="local_test")
    record(user())
    path = appwatch.sessions.desktops() / "a/b/local_test.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps(dict(sessionId="local_test", cliSessionId=SID, cwd=here())))
    item = add(w, "session", "local_test")
    w.run.failing.add("notify-phone")
    finish(w, p, hostSessionId="local_test")
    look(w), look(w)
    assert item in items() and len(told(w)) == 1
    record(user(), sid=THREAD)
    path.write_text(json.dumps(dict(sessionId="local_test", cliSessionId=THREAD, cwd=here())))
    w.run.failing.clear()
    look(w)
    assert item not in items() and len(told(w)) == 2


def test_window_retry_pauses_for_changed_identity_but_delivers_after_close(w):
    w.run.clients = [window("build")]
    item = add(w, "window", "build", says_finished=["done"])
    what(w, item)
    w.run.failing.add("notify-phone")
    w.run.clients = [window("build done")]
    look(w)
    w.run.failing.clear()
    w.run.clients = [window("other", cls="other")]
    look(w)
    assert status(item)["state"].startswith("paused") and told(w)[1:] == ["Something needs you"]
    w.run.clients = []
    w.engine = engine(w)
    look(w)
    said = "build: the window now shows words you asked about"
    assert told(w) == [said, "Something needs you", said]
    assert item not in items()


def test_never_seen_file_cannot_stall(w):
    item = add(w, "file", "~/missing")
    look(w), look(w, 900)
    assert not told(w) and status(item)["state"] == "watching"


def test_partial_download_disappears_twice(w):
    part = w.home / "out.part"
    part.touch()
    item = add(w, "file", str(w.home / "out"))
    what(w, item)
    part.unlink()
    look(w)
    assert not told(w)
    w.engine = engine(w)
    look(w)
    assert told(w) == ["out: is gone"]


def test_file_check_has_a_fresh_deadline_each_poll(w, monkeypatch):
    import permission_hook
    item = add(w, "file", "~/out")
    monkeypatch.setattr(permission_hook, "_places_until", 0)
    look(w)
    assert status(item)["state"] == "watching"


def test_add_reports_watch_and_each_limitation(w):
    ok, reply = w.engine.add("watcher", dict(kind="file", which="~/out"), "=person")
    assert ok
    item, = items().values()
    first, *lines = reply.splitlines()
    assert all(item[k] in first for k in ("label", "id", "until"))
    look(w)
    reasons = status(item["id"])["cannot"]
    assert "is set" in lines.pop(0), "a limit alone read as a refusal in a real turn"
    assert len(lines) == len(reasons) >= 2
    for reason in reasons:
        assert any(reason["key"] in line and reason["why"] in line for line in lines)


def test_watch_tool_arguments_explain_target_selection(w):
    for name in ("watch_add", "watch_stop"):
        props = apptools._tools[name][1]["inputSchema"]["properties"]
        assert all(p.get("description") for p in props.values())
    which = apptools._tools["watch_add"][1]["inputSchema"]["properties"]["which"]
    assert all(k in which["description"].lower() for k in (*appwatch.UNTIL, "empty", "list"))


def test_program_choices_newest_pid_first(w, monkeypatch):
    local = appwatch.local
    monkeypatch.setattr(local.Path, "iterdir", lambda path: iter(map(local.Path, ["9", "100", "21"])))
    monkeypatch.setattr(local, "process", lambda pid: ("1", "worker", 0))
    assert [t["pid"] for t in local.programs(w.engine.world, "")] == [100, 21, 9]


def test_program_long_name_matches_linux_comm(w):
    name = "long-running-worker"
    target = dict(pid=42, title=name[:15])
    assert appwatch.choose("program", name, [target]) == target


def test_terminal_moves_on_while_finished_message_waits(w):
    p = claude(w)
    item = add(w, "session", SID)
    finish(w, p)
    w.run.failing.add("notify-phone")
    look(w), look(w)
    assert item in items() and len(told(w)) == 1
    registry(w, p, sid=THREAD)
    w.run.failing.clear()
    w.engine = engine(w)
    look(w)
    assert item not in items() and len(told(w)) == 2


def test_empty_program_listing_stops_after_ten_choices():
    def choices():
        for pid in range(20, 10, -1):
            yield dict(pid=pid, title="worker")
        pytest.fail("read past the last displayed choice")

    with pytest.raises(appwatch.Pause) as result:
        appwatch.choose("program", "", choices())
    assert str(result.value).splitlines()[1:] == [f"{pid} worker" for pid in range(20, 10, -1)]


# --- what the review found --------------------------------------------------------------------

def test_a_desktop_turn_is_finished_without_a_turn_duration_record(w):
    """Claude Desktop writes none: 1,188 end_turns here and not one."""
    p = claude(w)
    item = add(w, "session", SID)
    what(w, item)
    record({**assistant(), "entrypoint": "claude-desktop"})
    registry(w, p, "idle")
    look(w), look(w)
    assert told(w) == ["Fix the build: finished its turn"]


def test_a_session_resumed_under_another_process_has_not_ended(w):
    p = claude(w)
    add(w, "session", SID)
    look(w)
    end(p)
    registry(w, sleeper(w), "busy")
    look(w), look(w), look(w)
    assert told(w) == []


def test_a_second_question_before_the_next_look_is_told(w):
    p = claude(w)
    item = add(w, "session", SID)
    what(w, item)
    registry(w, p, "waiting", "permission prompt")
    look(w), look(w)
    registry(w, p, "waiting", "permission prompt")   # answered, and another came
    look(w), look(w)
    assert told(w) == ["Fix the build: needs your permission"] * 2


def test_a_line_cut_short_by_a_crash_is_never_called_an_end(w):
    """What it would have said isn't known, so the chat isn't watched while it stands."""
    p = claude(w)
    item = add(w, "session", SID)
    what(w, item)
    record(assistant("tool_use"))
    with transcript().open("a") as f:
        f.write('{"type": "user", "mess')
    end(p)
    look(w), look(w)
    assert told(w) == [] and status(item)["state"] == appwatch.UNKNOWN


def test_a_codex_turn_longer_than_the_part_read_is_still_a_turn(w):
    codex(w)
    held = codex_lock()
    item = add(w, "session", THREAD)
    what(w, item)
    look(w)
    with rollout().open("a") as f:
        line = json.dumps({"type": "response_item", "payload": {"text": "x" * 65536}}) + "\n"
        f.write(line * 72)
    look(w), look(w)
    held.close()
    look(w), look(w), look(w)
    assert told(w) == ["Fix the login page: ended without finishing"]


def test_a_watch_that_cannot_tell_for_long_says_so_once(w):
    p = claude(w)
    add(w, "session", SID)
    look(w)
    transcript().unlink()
    registry(w, p, "idle")
    look(w)
    assert w.run.sent("notify-send") == []
    for _ in range(30):
        look(w)
    assert w.run.sent("notify-send") == [appwatch.LOST] and told(w) == ["Something needs you"]


def full_disk(monkeypatch):
    def broken(*args):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(appwatch, "save", broken)


def test_a_memory_that_cannot_be_saved_still_reports_once(w, monkeypatch):
    p = claude(w)
    add(w, "session", SID)
    full_disk(monkeypatch)
    registry(w, p, "waiting", "input needed")
    look(w)
    for _ in range(40):
        look(w, 1)
    assert told(w) == ["Something needs you"] and len(w.run.sent("notify-send")) == 1


def test_a_memory_that_cannot_be_saved_does_not_flood_pause_notes(w, monkeypatch):
    claude(w)
    add(w, "session", SID)
    full_disk(monkeypatch)
    (w.saved / "watcher" / "choices.json").write_text("{}")
    for _ in range(40):
        look(w, 1)
    assert w.run.sent("notify-send") == [appwatch.PAUSED]


def test_a_pause_note_that_was_not_shown_is_tried_again(w):
    claude(w)
    add(w, "session", SID)
    w.run.failing.add("notify-send")
    (w.saved / "watcher" / "choices.json").write_text("{}")
    look(w)
    w.run.failing.clear()
    look(w), look(w)
    assert len(w.run.sent("notify-send")) == 2


def test_a_switched_off_ending_does_not_end_what_else_was_asked(w):
    p = claude(w)
    item = add(w, "session", SID)
    what(w, item)
    values(w, item, finished=False)
    finish(w, p)
    look(w), look(w)
    record(user())
    registry(w, p, "waiting", "permission prompt")
    look(w), look(w)
    assert told(w) == ["Fix the build: needs your permission"]


def test_a_slow_phone_notice_does_not_block_adding_a_watch(w):
    w.run.clients = [window("build")]
    add(w, "window", "build", says_finished=["done"])
    w.run.clients = [window("build done")]
    sending, release = Event(), Event()
    p = sleeper(w)

    def run(argv, **kw):
        if argv[0] == "notify-phone":
            sending.set()
            release.wait(10)
        return w.run(argv, **kw)

    w.engine.world.run = run
    with ThreadPoolExecutor(max_workers=2) as pool:
        poll = pool.submit(look, w)
        try:
            assert sending.wait(5)
            added = pool.submit(w.engine.add, "watcher",
                                {"kind": "program", "which": str(p.pid)}, "=person")
            ok, reply = added.result(timeout=3)
            assert ok, reply
        finally:
            release.set()
        poll.result()
    item = next(i["id"] for i in items().values() if i["kind"] == "program")
    assert item in w.engine.handles.live


def test_a_watch_that_takes_too_long_to_resolve_is_never_saved(w, monkeypatch):
    resolve = appwatch.resolve

    def slow(*args):
        target = resolve(*args)
        w.clock.t += 41
        return target

    monkeypatch.setattr(appwatch, "resolve", slow)
    ok, reply = w.engine.add("watcher", {"kind": "file", "which": "~/out"}, "=person")
    assert not ok and "too long" in reply
    assert not items()


def test_switching_off_a_queued_ending_allows_the_next_error(w):
    w.run.clients = [window("build")]
    item = add(w, "window", "build", says_finished=["done"], says_error=["failed"])
    start = time.strftime("%H:%M", time.localtime(w.clock.t - 600))
    end_time = time.strftime("%H:%M", time.localtime(w.clock.t + 1800))
    values(w, item, quietOn=True, quiet=[start, end_time])
    w.run.clients = [window("build done")]
    look(w)
    assert "will tell you" in status(item)["state"]

    values(w, item, finished=False)
    look(w)
    w.run.clients = [window("build failed")]
    look(w, 3600)
    assert w.run.sent("notify-send") == [appwatch.FIXED["error"]]
    assert item not in items()


def test_a_program_not_yet_collected_is_not_reported_without_its_status(w):
    p = sleeper(w)
    item = add(w, "program", str(p.pid))
    what(w, item)
    look(w)
    p.kill()
    os.waitid(os.P_PID, p.pid, os.WEXITED | os.WNOWAIT)     # ended, a zombie
    look(w)
    assert told(w) == []
    p.wait()
    w.exits[:] = [9]
    look(w)
    assert told(w) == ["sleep: was killed"]


def test_a_slash_command_after_a_turn_does_not_unfinish_it(w):
    p = claude(w)
    item = add(w, "session", SID)
    what(w, item)
    record(assistant(), turn_over(), user("<command-name>/cost</command-name>"),
           user("<local-command-stdout></local-command-stdout>"))
    registry(w, p, "idle")
    look(w), look(w)
    assert told(w) == ["Fix the build: finished its turn"]


def test_a_codex_lock_never_seen_is_not_a_lost_writer(w):
    codex(w)
    add(w, "session", THREAD)
    look(w), look(w), look(w)
    assert told(w) == []


def test_window_titles_nobody_asked_about_are_not_handed_to_the_model(w):
    w.run.clients = [window("Bank statement", cls="browser")]
    for which in ("", "build"):
        ok, text = w.engine.add("watcher", {"kind": "window", "which": which}, "=person")
        assert not ok and "browser" not in text and "Bank" not in text


def test_a_file_system_that_hangs_stops_one_look_only():
    import threading

    import appwatch_local
    release = threading.Event()
    with pytest.raises(TimeoutError):
        appwatch_local.bounded("k", release.wait, 0.05)
    with pytest.raises(TimeoutError):
        appwatch_local.bounded("k", lambda: 1, 0.05)
    assert appwatch_local.bounded("other", lambda: 2) == 2
    release.set()


# --- what the second look found -----------------------------------------------------------

@pytest.mark.parametrize("tail", [
    [{**user("Stop hook feedback: keep going"), "isMeta": True}],
    [user("<command-name>/build</command-name>"), {**user("do the build"), "isMeta": True}],
])
def test_a_death_after_a_turn_that_may_have_begun_is_never_finished(w, tail):
    p = claude(w)
    item = add(w, "session", SID)
    what(w, item)
    record(assistant(), turn_over())
    record(*tail)
    look(w)
    end(p)
    look(w), look(w)
    assert told(w) == ["Fix the build: ended without finishing"]


def test_a_closed_idle_session_with_something_after_its_end_cannot_say_how(w):
    p = claude(w, status="idle")
    record(assistant(), turn_over(), user("<command-name>/cost</command-name>"))
    item = add(w, "session", SID)
    what(w, item)
    end(p)
    look(w), look(w)
    assert told(w) == ["Fix the build: had already stopped; can't tell how"]


def test_an_error_after_switched_off_done_words_is_still_told(w):
    w.run.clients = [window("build")]
    item = add(w, "window", "build", says_finished=["DONE"], says_error=["FAILED"])
    what(w, item)
    values(w, item, finished=False)
    look(w)
    w.run.picture, w.run.text = b"two", "DONE"
    look(w)
    w.run.picture, w.run.text = b"three", "DONE FAILED"
    look(w), look(w)
    assert told(w) == ["build: the window now shows words you asked about"]


def test_a_writer_that_knows_the_file_by_another_path_is_seen(w, monkeypatch):
    import appwatch_local as local
    # The check of the rules has 5 s on a thread of its own; a loaded machine
    # can use them up, and the watch then pauses, which is not what this is about.
    monkeypatch.setattr(local, "bounded", lambda key, fn, seconds=5: fn())
    f = w.home / "out.bin"
    f.write_text("x")
    os.link(f, w.home / "other-name")
    item = add(w, "file", str(f))
    what(w, item)
    with (w.home / "other-name").open("a"):
        assert local.writing(local.open_files(), local.signature(str(f)))
        look(w), look(w, 90), look(w)
        assert told(w) == [], status(item)
    look(w)
    assert told(w) == ["out.bin: was already there and is not changing"], status(item)


def test_a_session_closed_for_good_is_not_looked_at_again(w, monkeypatch):
    p = claude(w)
    item = add(w, "session", SID)
    values(w, item, finished=False)
    finish(w, p)
    look(w), look(w)
    end(p)
    look(w), look(w)
    looks = []
    monkeypatch.setattr(w.engine, "observe", lambda *a: looks.append(a))
    look(w), look(w)
    assert looks == [] and told(w) == []


def test_word_of_a_pause_waits_for_quiet_hours_to_end(w):
    claude(w)
    item = add(w, "session", SID)

    def at(s):
        return time.strftime("%H:%M", time.localtime(w.clock.t + s))
    values(w, item, quietOn=True, quiet=[at(-600), at(1800)])
    (w.saved / "watcher" / "choices.json").write_text("{}")
    look(w), look(w)
    assert told(w) == [] and w.run.sent("notify-send") == []


@pytest.mark.parametrize("seen", ["busy", "idle"])
def test_a_local_command_before_closing_leaves_the_turn_finished(w, seen):
    p = claude(w)
    item = add(w, "session", SID)
    what(w, item)
    record(assistant(), turn_over(),
           {**user("<local-command-caveat>Caveat</local-command-caveat>"), "isMeta": True},
           user("<command-name>/model</command-name>"),
           user("<local-command-stdout>Set model</local-command-stdout>"))
    if seen == "idle":
        registry(w, p, "idle")
        w.run.failing.add("notify-phone")
    end(p)
    look(w), look(w)
    w.run.failing.clear()
    look(w, 700)
    assert told(w)[-1] == "Fix the build: finished its turn"


def test_the_shared_list_is_the_one_every_agent_is_held_to(w, monkeypatch):
    """What `never_touch` says counts, an entry kept after it left shell.json included."""
    import runtime
    (w.home / "kept").write_text("a")
    item = add(w, "file", "~/kept")
    what(w, item)
    monkeypatch.setattr(runtime.Config, "never_touch", lambda self: (["~/kept"], ""))
    look(w), look(w, 90)
    assert status(item)["state"].startswith("paused") and told(w) == ["Something needs you"]
    monkeypatch.setattr(runtime.Config, "never_touch", lambda self: ([], "it can't be read"))
    look(w)
    assert "can't be used" in status(item)["state"]


# --- a chat is judged by its folder --------------------------------------------------------

def shut_chat(w, how, folder, title="Divorce letter"):
    """A chat known to be in `folder` by one of the places that say so."""
    if how == "codex":
        codex(w, title)
        db = sqlite3.connect(appwatch.sessions.codex_home() / "state_5.sqlite")
        db.execute("update threads set cwd=?", (folder,))
        db.commit(), db.close()
        return THREAD
    if how == "codex-began":
        codex(w, title)
        was = rollout().read_text()
        rollout().write_text(json.dumps({"type": "session_meta", "payload": {"cwd": folder}}) + "\n" + was)
        return THREAD
    p = sleeper(w)
    began = folder if how == "began" else here()
    record({"type": "custom-title", "customTitle": title}, {**user(), "cwd": began}, user())
    if how in ("desktop", "desktop-origin"):
        path = appwatch.sessions.desktops() / "a/b/local_test.json"
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps({"sessionId": "local_test", "cliSessionId": SID, "title": title, "cwd": here(),
                                    "cwd" if how == "desktop" else "originCwd": folder}))
        registry(w, p, hostSessionId="local_test")
        return "local_test"
    registry(w, p, cwd=folder if how == "now" else here())
    return SID


PLACES = ("began", "now", "desktop", "desktop-origin", "codex", "codex-began")


@pytest.mark.parametrize("how", PLACES)
def test_a_chat_in_a_folder_it_may_not_look_in_is_not_there(w, how):
    """Listed by no name and watched by none, in the very words for one that
    isn't there. Mutation: any one of the places not asked."""
    nobody = {which: w.engine.add("watcher", {"kind": "session", "which": which}, "=person")
              for which in ("", "divorce", SID, THREAD, "local_test")}
    write(w, neverTouch=["~/Documents/private"])
    (w.home / "Documents/private/deep").mkdir(parents=True)
    shut_chat(w, how, str(w.home / "Documents/private/deep"))
    for which, answer in nobody.items():
        assert w.engine.add("watcher", {"kind": "session", "which": which}, "=person") == answer
    assert not items()
    write(w, neverTouch=[])
    assert "Divorce" in w.engine.add("watcher", {"kind": "session"}, "=person")[1], "or this shows nothing"


def test_every_rule_for_a_watched_file_counts_for_a_chat(w, tmp_path):
    """Its private list, its askers' rules and a link are judged by the one
    function; a folder that is no name, or none at all, is not known."""
    from app2help import approve, put
    put(w, "watcher", excludedPaths={"ignoreFile": "private-paths"})
    (w.root / "watcher/private-paths").write_text("private/\n")
    approve(w, "watcher")
    (w.home / "Documents/private").mkdir()
    (w.home / "Projects/plain").symlink_to(w.home / "Documents/private")
    p = claude(w)
    ok = lambda: w.engine.add("watcher", {"kind": "session", "which": SID}, "=person")[0]  # noqa: E731
    for folder in (w.home / "Documents/private", w.home / "Projects/plain", w.home / ".ssh", w.data / "agents/x"):
        registry(w, p, cwd=str(folder))
        assert not ok(), folder
    write(w, neverTouch=[])
    for odd in ("Projects", 7, ["/tmp"], "~/Projects", None, ""):
        registry(w, p, cwd=odd)
        assert not ok(), odd
    registry(w, p, cwd=str(w.home / "Projects"))
    assert not ok(), "it was seen where it may not be looked at"
    (w.saved / "watcher" / appwatch.PLACES_KEPT).unlink()
    assert ok(), "or this shows nothing"


def test_a_chat_of_no_known_folder_is_not_there(w):
    p = sleeper(w)
    registry(w, p, cwd=None)
    record({"type": "custom-title", "customTitle": "Divorce letter"}, {"type": "user", "message": {"content": "x"}})
    ok, text = w.engine.add("watcher", {"kind": "session"}, "=person")
    assert not ok and "Divorce" not in text


def test_a_running_watch_pauses_when_its_chat_moves_or_the_rule_comes(w):
    p = claude(w)
    item = add(w, "session", SID)
    look(w)
    assert "Fix the build" in w.engine.listing("watcher")[1]
    write(w, neverTouch=["~/Documents"])
    registry(w, p, cwd=str(w.home / "Documents/letters"))
    look(w)
    assert status(item)["state"] == "paused: " + appwatch.SHUT
    ok, text = w.engine.listing("watcher")
    assert ok and item in text and "paused" in text, "it can still be stopped"
    assert "Fix the build" not in text and "folder" not in text, "why is for the page"
    registry(w, p)
    look(w)
    assert status(item)["state"].startswith("paused"), "it was there"
    write(w, neverTouch=[])
    look(w)
    assert status(item)["state"] == "watching"


def test_and_nothing_is_told_of_it(w):
    """The end came, the phone failed, and then the rule: judged before each notice."""
    p = claude(w)
    item = add(w, "session", SID)
    w.run.failing.update({"notify-phone", "notify-send"})
    finish(w, p)
    look(w), look(w)
    w.run.failing.clear()
    before = len(told(w))
    write(w, neverTouch=["~/Projects"])
    look(w), look(w)
    assert item in items() and status(item)["state"] == "paused: " + appwatch.SHUT
    assert told(w)[before:] == ["Something needs you"], "that it paused, once, and not what the chat did"


def test_a_record_that_cannot_be_read_just_now_is_no_verdict(w, monkeypatch):
    claude(w)
    item = add(w, "session", SID)

    def busy(*a):
        raise OSError("busy")
    monkeypatch.setattr(appwatch.sessions, "where", busy)
    look(w)
    assert status(item)["state"] == appwatch.UNKNOWN and w.run.sent("notify-send") == []
    assert "Fix the build" not in w.engine.add("watcher", {"kind": "session"}, "=person")[1]
    assert not w.engine.add("watcher", {"kind": "session", "which": SID}, "=person")[0]


def test_only_a_title_that_was_asked_for_goes_back(w):
    w.run.clients = [window("Diary of May", address="0x1", stable="1", cls="editor"),
                     window("Bank statement", address="0x2", stable="2", cls="editor"),
                     window("Build one", address="0x3", stable="3"), window("Build two", address="0x4", stable="4")]
    add_ = lambda which: w.engine.add("watcher", {"kind": "window", "which": which}, "=person")  # noqa: E731
    for which in ("", "nothing like it", "editor", "a", "ma"):
        ok, text = add_(which)
        assert not any(t in text for t in ("Diary", "Bank", "Build")), (which, text)
    ok, text = add_("build")
    assert not ok and "3 a window of foot" in text and "4 a window of foot" in text and "Build" not in text
    assert "Watching Build one" in add_("build o")[1]


def moved(w, how, folder):
    """The running chat of `claude(w)` is, or was, in `folder` by its records alone."""
    if how == "a later record":
        record({**user(), "cwd": folder}, user())
    elif how == "its process":
        w.procs[-1].kill(), w.procs[-1].wait()
        p = subprocess.Popen(["sleep", "300"], cwd=folder)
        w.procs.append(p)
        registry(w, p)


@pytest.mark.parametrize("how", ["a later record", "its process"])
def test_a_chat_that_ever_moved_there_is_not_there(w, how):
    shut = w.home / "Documents/private"
    shut.mkdir()
    claude(w, title="Divorce letter")
    write(w, neverTouch=["~/Documents/private"])
    listed = lambda: w.engine.add("watcher", {"kind": "session"}, "=person")[1]  # noqa: E731
    assert "Divorce" in listed()
    moved(w, how, str(shut))
    assert "Divorce" not in listed()


def test_where_its_process_was_is_not_forgotten_when_that_ends(w):
    """The project folder itself was moved: only the process said so."""
    shut = w.home / "Documents/private"
    shut.mkdir()
    claude(w, title="Divorce letter")
    item = add(w, "session", SID)
    moved(w, "its process", str(shut))
    write(w, neverTouch=["~/Documents/private"])
    look(w)
    assert status(item)["state"] == "paused: " + appwatch.SHUT
    before = len(told(w))
    record(assistant(), turn_over())
    w.procs[-1].kill(), w.procs[-1].wait()
    look(w), look(w)
    assert "Divorce" not in w.engine.listing("watcher")[1] and len(told(w)) == before


def test_the_list_holds_a_chat_to_the_rules_of_whoever_asked_for_it(linked, monkeypatch):
    """Two watches of one chat: the one an agent asked for, whose rules shut the folder."""
    w = linked
    claude(w)
    mine = add(w, "session", SID, by="notes-helper+=person")
    theirs = add(w, "session", SID, by=CHAIN)
    real = appwatch.local.path_allowed

    def allowed(cfg, spec, path, word):
        if word == CHAIN:
            raise appwatch.Pause("the file rules do not allow this watch: x")
        return real(cfg, spec, path, word)
    monkeypatch.setattr(appwatch.local, "path_allowed", allowed)
    lines = {line.split()[0]: line for line in w.engine.listing("watcher")[1].splitlines()}
    assert "Fix the build" in lines[mine] and "Fix the build" not in lines[theirs]


def test_a_folder_named_inside_what_was_said_is_not_the_chats(w):
    claude(w)
    record({**user(), "toolUseResult": {"cwd": str(w.home / "Documents")}}, user('"cwd":"/etc"'))
    write(w, neverTouch=["~/Documents", "/etc"])
    assert w.engine.add("watcher", {"kind": "session", "which": SID}, "=person")[0]


def test_codex_says_where_each_turn_was(w):
    codex(w, "Divorce letter")
    with rollout().open("a") as f:
        f.write(json.dumps({"type": "turn_context", "payload": {"cwd": str(w.home / "Documents")}}) + "\n")
    write(w, neverTouch=["~/Documents"])
    assert "Divorce" not in w.engine.add("watcher", {"kind": "session"}, "=person")[1]


def test_a_record_is_read_on_from_where_it_was_read_to(w, monkeypatch):
    """Whole each time: grown, written over at the same length, or longer with
    another beginning. Only what is new is read as text."""
    f, sessions = transcript(), appwatch.sessions

    def named():
        seen = sessions.Seen({"id": SID})
        sessions.places_in(f, seen)
        return seen.folders
    line = '{"type":"user","cwd":"%s"}\n'
    f.write_text('{"type":"summary"}\n' + line % "/a")
    assert named() == {"/a"}
    parsed, real = [], json.loads
    monkeypatch.setattr(json, "loads", lambda text, **k: parsed.append(text) or real(text, **k))
    assert named() == {"/a"} and parsed == []
    with f.open("a") as out:
        out.write(line % "/a/\u00e9 b")
    assert named() == {"/a", "/a/\u00e9 b"} and len(parsed) == 1
    f.write_text(f.read_text().replace("/a", "/z"))
    assert named() == {"/z", "/z/\u00e9 b"}, "written over at the same length"
    f.write_text(f.read_text().replace("/z", "/q") + line % "/b" * 3)
    assert named() == {"/q", "/q/\u00e9 b", "/b"}, "another beginning, and longer"


def test_a_chat_whose_record_names_no_folder_yet_is_not_there(w):
    """Whatever the registry says: where it began isn't known."""
    p = sleeper(w)
    registry(w, p)
    record({"type": "custom-title", "customTitle": "Divorce letter"}, {"type": "user", "message": {"content": "x"}})
    assert "Divorce" not in w.engine.add("watcher", {"kind": "session"}, "=person")[1]
    transcript().unlink()
    record({"type": "custom-title", "customTitle": "Divorce letter"}, user())
    assert "Divorce" in w.engine.add("watcher", {"kind": "session"}, "=person")[1], "and is once it does"


def test_a_desktop_chats_earlier_sessions_count(w):
    shut_chat(w, "desktop", here())
    path = appwatch.sessions.desktops() / "a/b/local_test.json"
    d = json.loads(path.read_text())
    record({**user(), "cwd": str(w.home / "Documents")}, sid=THREAD)
    assert "Divorce" in w.engine.add("watcher", {"kind": "session"}, "=person")[1]
    write(w, neverTouch=["~/Documents"])
    for ids in ({"priorCliSessionIds": [THREAD]}, {"cliSessionId": THREAD, "priorCliSessionIds": [SID]}):
        path.write_text(json.dumps({**d, **ids}))
        for which in ("", "local_test", SID, THREAD):
            assert "Divorce" not in w.engine.add("watcher", {"kind": "session", "which": which}, "=person")[1], (ids, which)


def test_the_list_judges_now_and_not_by_the_last_look(w, monkeypatch):
    claude(w, title="Divorce letter")
    item = add(w, "session", SID)
    listing = lambda: w.engine.listing("watcher")[1]  # noqa: E731
    assert "Divorce" in listing()
    look(w)
    write(w, neverTouch=["~/Projects"])
    assert "Divorce" not in listing() and item in listing(), "before the next look"
    look(w)
    assert "Divorce" not in listing()
    (w.saved / "watcher" / "watch-state.json").unlink()
    assert "Divorce" not in listing()
    write(w, neverTouch=[])
    assert "Divorce" in listing()
    monkeypatch.setattr(appwatch.sessions, "where", lambda *a: 1 / 0)
    assert "Divorce" not in listing(), "nor when it can't be told"


def test_a_rule_that_comes_between_two_notices_stops_the_second(w):
    """Judged before each: the poll's own check has passed by then."""
    p = claude(w)
    item = add(w, "session", SID)
    finish(w, p)
    look(w)
    run = w.run

    def after_the_first(argv, **kw):
        if argv[0] == "notify-send":
            write(w, neverTouch=["~/Projects"])
        return run(argv, **kw)
    w.engine.world.run = after_the_first
    look(w)
    assert item in items() and status(item)["state"] == "paused: " + appwatch.SHUT
    assert run.sent("notify-phone") == ["Something needs you"] and len(run.sent("notify-send")) == 2, "the pause, not the end"
    assert run.sent("notify-send")[0] != appwatch.PAUSED == run.sent("notify-send")[1]


def test_a_rule_check_that_fails_is_no_verdict(w, monkeypatch):
    claude(w)
    item = add(w, "session", SID)

    def late(*a):
        raise TimeoutError
    monkeypatch.setattr(appwatch.local, "path_allowed", late)
    look(w)
    assert status(item)["state"] == "can't tell right now" and not w.run.sent("notify-send")
    assert "Fix the build" not in w.engine.add("watcher", {"kind": "session"}, "=person")[1]


def test_a_chat_shut_in_the_very_moment_is_not_there(w, monkeypatch):
    nobody = w.engine.add("watcher", {"kind": "session", "which": SID}, "=person")
    claude(w)
    real = appwatch.resolve

    def resolve(*a):
        t = real(*a)
        write(w, neverTouch=["~/Projects"])
        return t
    monkeypatch.setattr(appwatch, "resolve", resolve)
    assert w.engine.add("watcher", {"kind": "session", "which": SID}, "=person") == nobody


def test_and_when_each_time_it_is_shut_it_is_only_not_checked(w, monkeypatch):
    claude(w)
    real = appwatch.resolve

    def resolve(*a):
        write(w, neverTouch=[])
        t = real(*a)
        write(w, neverTouch=["~/Projects"])
        return t
    monkeypatch.setattr(appwatch, "resolve", resolve)
    ok, text = w.engine.add("watcher", {"kind": "session", "which": SID}, "=person")
    assert not ok and "folder" not in text


def test_a_list_that_cannot_be_read_is_not_called_a_shut_folder(w):
    claude(w)
    item = add(w, "session", SID)
    write(w, neverTouch="not a list")
    look(w)
    state = status(item)["state"]
    assert state.startswith("paused: ") and appwatch.SHUT not in state


def test_the_registry_is_read_once_for_a_list(w, monkeypatch):
    claude(w)
    for _ in range(3):
        add(w, "session", SID)
    read, real = [], appwatch.sessions.there
    monkeypatch.setattr(appwatch.sessions, "there", lambda f: read.append(str(f)) or real(f))
    assert w.engine.listing("watcher")[1].count("Fix the build") == 3
    assert len([f for f in read if f.endswith("/sessions")]) == 1


def test_an_empty_ask_reads_no_further_than_it_shows():
    def many():
        for i in range(11):
            if i == 10:
                pytest.fail("read on")
            yield dict(id=str(i), title=f"chat {i}")
    with pytest.raises(appwatch.Pause) as e:
        appwatch.choose("session", "", many())
    assert "9 chat 9" in str(e.value)


def test_the_rest_is_not_judged_when_one_fits():
    asked = []
    many = [dict(id=str(i), title=f"chat {i}") for i in range(5000)]
    may = lambda t: asked.append(t["id"]) or False  # noqa: E731
    assert appwatch.choose("session", "4999", iter(many), lambda t: asked.append(t["id"]) or True)["id"] == "4999"
    assert asked == ["4999"]
    asked.clear()
    with pytest.raises(appwatch.Pause):
        appwatch.choose("session", "", iter(many), may)
    assert len(asked) == appwatch.ASKED_OF


# --- anything not read whole is not there (the third look) -----------------------------------

@pytest.fixture
def private(w):
    """A chat at work in ~/Projects, watched, its phone telling all, and a shut folder."""
    w.shut = str(w.home / "Documents/private")
    os.makedirs(w.shut)
    w.chat = claude(w, title="Divorce letter")
    w.item = add(w, "session", SID)
    values(w, w.item, phoneText="what")
    write(w, neverTouch=["~/Documents/private"])
    yield w
    for d in (appwatch.sessions.claude_home() / "projects").glob("*"):
        if d.exists():
            d.chmod(0o700)


def ends(w):
    record(assistant(), turn_over())
    if w.chat.poll() is None:
        registry(w, w.chat, "idle")


def nothing_of_it(w, watched=True):
    look(w), look(w), look(w)
    assert not any("Divorce" in (m or "") for m in told(w)), told(w)
    assert "Divorce" not in w.engine.listing("watcher")[1]
    for which in ("", "divorce", SID):
        assert "Divorce" not in w.engine.add("watcher", {"kind": "session", "which": which}, "=person")[1], which
    if watched:
        assert w.item in items() and status(w.item)["state"] in (appwatch.UNKNOWN, "paused: " + appwatch.SHUT)


def test_what_these_start_from_is_told(private):
    ends(private)
    look(private), look(private)
    assert "Divorce letter: finished its turn" in told(private), "or none of them shows anything"


def other(name="q"):
    f = appwatch.sessions.claude_home() / "projects" / name / f"{SID}.jsonl"
    f.parent.mkdir(parents=True, exist_ok=True)
    return f


def torn(w, text):
    ends(w)
    with transcript().open("a") as f:
        f.write(text)


SHUT_LINE = '{"type": "user", "cwd": "%s", "message": {"content": "x"}}'
UNREAD = {
    "a project folder that can't be opened": lambda w: (
        other().write_text(SHUT_LINE % w.shut + "\n"), other().parent.chmod(0), ends(w)),
    "a project folder that can't be opened, with nothing known in it": lambda w: (
        other(), other().parent.chmod(0), ends(w)),
    "two records of one id": lambda w: (other().write_text(json.dumps(user()) + "\n"), ends(w)),
    "a last line without its newline": lambda w: torn(w, SHUT_LINE % w.shut),
    "a last line half written": lambda w: torn(w, '{"type": "user", "cw'),
    "a line in the middle half written": lambda w: torn(w, '{"type": "user", "cw\n' + json.dumps(turn_over()) + "\n"),
    "a folder said twice in a line": lambda w: torn(w, '{"type":"user","cwd":"%s","cwd":"%s"}\n' % (w.shut, here())),
    "a type said twice in a line": lambda w: torn(w, '{"type":"user","type":"system"}\n'),
    "a key written another way": lambda w: torn(w, '{"type":"user","\\u0063wd":"%s"}\n' % w.shut),
    "a folder that is a list": lambda w: torn(w, '{"type":"user","cwd":["%s"]}\n' % w.shut),
    "a message that says no folder": lambda w: torn(w, '{"type":"user","message":{"content":"x"}}\n'),
    "a record that is a pipe": lambda w: (other().parent.mkdir(exist_ok=True), os.mkfifo(other()), ends(w)),
    "a helper's record": lambda w: (helper(w, SHUT_LINE % w.shut + "\n"), ends(w)),
    "a helper's record half written": lambda w: (helper(w, '{"type": "us'), ends(w)),
    "an empty helper's record": lambda w: (helper(w, ""), ends(w)),
    "a registry file half written": lambda w: (ends(w), registered("77", '{"pid": 77, "sess')),
    "a registry file that can't be opened": lambda w: (ends(w), registered("77", "{}").chmod(0)),
    "a Desktop record half written": lambda w: (ends(w), desk("local_x", '{"sessionId": "local_x", "cliSess')),
    "a Desktop record whose earlier ids are text": lambda w: (ends(w), desk("local_x", json.dumps(
        {"sessionId": "local_x", "cliSessionId": THREAD, "priorCliSessionIds": SID, "cwd": here()}))),
    "two Desktop records of one id": lambda w: (ends(w), *(desk(f"local_{n}", json.dumps(
        {"sessionId": f"local_{n}", "cliSessionId": SID, "cwd": here()})) for n in "xy")),
    "an earlier session whose record is gone": lambda w: (ends(w), desk("local_x", json.dumps(
        {"sessionId": "local_x", "cliSessionId": SID, "priorCliSessionIds": [THREAD], "cwd": here()}))),
    "a Desktop id with no Desktop record": lambda w: (ends(w), registry(w, w.chat, "idle", hostSessionId="local_gone")),
}


def test_a_half_written_record_keeps_its_previously_read_folders(tmp_path):
    file = tmp_path / "record.jsonl"
    folder = str(tmp_path / "work")
    file.write_text(json.dumps({"type": "user", "cwd": folder}) + "\n")
    sessions = appwatch.sessions
    assert sessions.places_in(file, sessions.Seen({"id": SID}))
    with file.open("a") as f:
        f.write('{"type":')
    seen = sessions.Seen({"id": SID})
    with pytest.raises(sessions.Unknown):
        sessions.places_in(file, seen)
    assert seen.folders == {folder}


def test_a_dangling_codex_wal_prevents_reading_thread_state(w):
    codex(w)
    wal = appwatch.sessions.codex_home() / "state_5.sqlite-wal"
    wal.symlink_to(wal.parent / "missing")
    with pytest.raises(OSError):
        list(appwatch.sessions.threads(THREAD))


def helper(w, text):
    f = transcript().with_suffix("") / "subagents/deep/agent-1.jsonl"
    f.parent.mkdir(parents=True)
    f.write_text(text)


def registered(name, text):
    f = appwatch.sessions.claude_home() / "sessions" / f"{name}.json"
    f.write_text(text)
    return f


def desk(name, text):
    f = appwatch.sessions.desktops() / "a/b" / f"{name}.json"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(text)


@pytest.mark.parametrize("how", UNREAD)
def test_a_chat_not_everything_of_which_was_read_is_not_there(private, how):
    UNREAD[how](private)
    nothing_of_it(private)


def test_a_read_that_never_comes_back_holds_up_one_thing_only(private, monkeypatch):
    """The registry hangs: one wait for a list or an ask, not one for each chat."""
    import threading
    w, release, asked = private, threading.Event(), []
    for _ in range(4):
        w.engine.stop("watcher", w.item, None)
        write(w, neverTouch=[])
        w.item = add(w, "session", SID)
    write(w, neverTouch=[])
    more = [add(w, "session", SID) for _ in range(3)]
    monkeypatch.setattr(appwatch.sessions, "there", lambda f: asked.append(1) or release.wait(30) and [])
    real = appwatch.local.bounded
    monkeypatch.setattr(appwatch.local, "bounded", lambda key, fn, seconds=5: real(key, fn, min(seconds, 0.3)))
    began = time.monotonic()
    text = w.engine.listing("watcher")[1]
    assert "Divorce" not in text and all(i in text for i in more) and time.monotonic() - began < 2
    assert len(asked) == 1
    w.engine.add("watcher", {"kind": "session"}, "=person"), w.engine.listing("watcher")
    assert len(asked) == 1, "nor is another begun while that one hangs"
    release.set()


def seen_there(w, more=lambda w: None):
    """Its process is in the shut folder for one look, and ends."""
    w.chat.kill(), w.chat.wait()
    (appwatch.sessions.claude_home() / "sessions" / f"{w.chat.pid}.json").unlink()
    moved(w, "its process", w.shut)
    p = w.procs[-1]
    more(w)
    look(w), w.engine.add("watcher", {"kind": "session"}, "=person")
    p.kill(), p.wait()
    (appwatch.sessions.claude_home() / "sessions" / f"{p.pid}.json").unlink()
    w.chat = sleeper(w)
    registry(w, w.chat)


@pytest.mark.parametrize("again", ["the same daemon", "after a restart"])
def test_once_seen_there_it_stays_shut(private, again):
    w = private
    seen_there(w)
    if again == "after a restart":
        w.engine = engine(w)
        appwatch.sessions._whole.clear()
    ends(w)
    nothing_of_it(w)
    write(w, neverTouch=[])
    assert "Divorce" in w.engine.add("watcher", {"kind": "session"}, "=person")[1], "until the person opens the folder"


@pytest.mark.parametrize("again", ["the same daemon", "after a restart"])
def test_also_when_the_look_that_saw_it_could_not_tell_the_rest(w, again):
    """Never watched: an empty ask saw its process there while its record named no folder."""
    w.shut = str(w.home / "Documents/private")
    os.makedirs(w.shut)
    write(w, neverTouch=["~/Documents/private"])
    w.chat = subprocess.Popen(["sleep", "300"], cwd=w.shut)
    w.procs.append(w.chat)
    registry(w, w.chat)
    record({"type": "custom-title", "customTitle": "Divorce letter"})
    assert "Divorce" not in w.engine.add("watcher", {"kind": "session"}, "=person")[1]
    w.chat.kill(), w.chat.wait()
    (appwatch.sessions.claude_home() / "sessions" / f"{w.chat.pid}.json").unlink()
    if again == "after a restart":
        w.engine = engine(w)
    w.chat = sleeper(w)
    registry(w, w.chat)
    record(user())
    ends(w)
    nothing_of_it(w, watched=False)


def test_under_another_name_it_is_the_same_chat(private):
    """Seen there as a terminal's, then Desktop's own."""
    w = private
    seen_there(w)
    desk("local_x", json.dumps({"sessionId": "local_x", "cliSessionId": SID, "title": "Divorce letter", "cwd": here()}))
    registry(w, w.chat, hostSessionId="local_x")
    ends(w)
    registry(w, w.chat, "idle", hostSessionId="local_x")
    nothing_of_it(w)
    assert "Divorce" not in w.engine.add("watcher", {"kind": "session", "which": "local_x"}, "=person")[1]


def test_a_watched_chats_places_are_kept_for_a_rule_that_comes_later(private):
    """It was in a folder nobody had shut; what said so is gone, the daemon too; then the rule."""
    w = private
    write(w, neverTouch=[])
    seen_there(w)
    w.engine = engine(w)
    look(w)
    assert status(w.item)["state"] == "watching"
    write(w, neverTouch=["~/Documents/private"])
    ends(w)
    nothing_of_it(w)


@pytest.mark.parametrize("bad", ["{", '{"chats": {}, "seal": "%s"}' % ("0" * 32), "mode"])
def test_notes_of_places_that_cannot_be_read_leave_no_chat_to_watch(private, bad):
    w = private
    look(w)
    f = w.saved / "watcher" / appwatch.PLACES_KEPT
    assert f.stat().st_mode & 0o777 == 0o600
    if bad == "mode":
        f.chmod(0o644)
    else:
        f.write_text(bad)
    ends(w)
    nothing_of_it(w)


def test_notes_that_cannot_be_written_leave_none_either(private, monkeypatch):
    w = private
    (w.saved / "watcher" / appwatch.PLACES_KEPT).unlink(missing_ok=True)
    monkeypatch.setattr(appsettings, "BYTES_MAX", 10)
    ends(w)
    look(w), look(w)
    assert not any("Divorce" in (m or "") for m in told(w))


def test_a_shut_folder_that_was_deleted_is_still_where_it_is(private):
    w = private
    w.chat.kill(), w.chat.wait()
    (appwatch.sessions.claude_home() / "sessions" / f"{w.chat.pid}.json").unlink()
    moved(w, "its process", w.shut)
    os.rmdir(w.shut)
    w.chat = w.procs[-1]
    ends(w)
    nothing_of_it(w)


def test_a_codex_helpers_folder_counts(w):
    codex(w, "Divorce letter")
    db = sqlite3.connect(appwatch.sessions.codex_home() / "state_5.sqlite")
    db.execute("create table thread_spawn_edges(parent_thread_id text, child_thread_id text, status text)")
    db.execute("insert into thread_spawn_edges values(?,?,'open')", (THREAD, "child"))
    db.commit()
    listed = lambda: w.engine.add("watcher", {"kind": "session", "which": THREAD}, "=person")[1]  # noqa: E731
    assert "Divorce" not in listed(), "a helper that isn't there"
    path = rollout().with_name("child.jsonl")
    path.write_text(json.dumps({"type": "session_meta", "payload": {"cwd": str(w.home / "Documents")}}) + "\n")
    db.execute("insert into threads(id, rollout_path, title, cwd) values('child', ?, 'x', ?)", (str(path), here()))
    db.commit()
    write(w, neverTouch=["~/Documents"])
    assert "Divorce" not in listed()
    write(w, neverTouch=[])
    assert "Divorce" in listed()


# --- the last look's four, and a full list (2026-12-29) --------------------------------------

def leaves(w, p):
    """The process that was there ends; the chat goes on in ~/Projects."""
    p.kill(), p.wait()
    (appwatch.sessions.claude_home() / "sessions" / f"{p.pid}.json").unlink()
    w.chat = sleeper(w)
    registry(w, w.chat)


def goes_there(w):
    w.chat.kill(), w.chat.wait()
    (appwatch.sessions.claude_home() / "sessions" / f"{w.chat.pid}.json").unlink()
    moved(w, "its process", w.shut)
    return w.procs[-1]


def unwatched(w):
    w.engine.stop("watcher", w.item, None)
    (w.saved / "watcher" / appwatch.PLACES_KEPT).unlink()


WATCHED = pytest.mark.parametrize("watched", [True, False], ids=["watched", "only listed"])


@pytest.mark.parametrize("torn_one", ["registry", "desktop"])
@WATCHED
def test_what_a_look_saw_is_kept_though_another_file_was_torn(private, torn_one, watched):
    """The look saw its process in the shut folder, and somebody else's file half written."""
    w = private
    if not watched:
        unwatched(w)
    p = goes_there(w)
    if torn_one == "registry":
        bad = registered("77", '{"pid": 77, "sess')
    else:
        # Only Desktop's own good record says so, for a while.
        leaves(w, p)
        p = w.chat
        desk("local_y", json.dumps({"sessionId": "local_y", "cliSessionId": SID, "cwd": w.shut}))
        desk("local_x", '{"sessionId": "local_x", "cliSess')
        bad = appwatch.sessions.desktops() / "a/b/local_x.json"
    look(w), w.engine.add("watcher", {"kind": "session"}, "=person")
    bad.unlink()
    bad.with_name("local_y.json").unlink(missing_ok=True)
    leaves(w, p)
    ends(w)
    nothing_of_it(w, watched=watched)


@pytest.mark.parametrize("how,watched", [("never touch", True), ("never touch", False), ("its own choices", True)])
def test_what_a_look_saw_is_kept_though_the_rules_could_not_be_read(private, how, watched):
    w = private
    if not watched:
        unwatched(w)
    p = goes_there(w)
    choices = w.saved / "watcher" / "choices.json"
    was = choices.read_bytes()
    if how == "never touch":
        write(w, neverTouch="not a list")
    else:
        choices.write_text("{")
    look(w), w.engine.add("watcher", {"kind": "session"}, "=person")
    if watched:
        assert status(w.item)["state"].startswith("paused: ")
    write(w, neverTouch=["~/Documents/private"])
    choices.write_bytes(was)
    leaves(w, p)
    ends(w)
    nothing_of_it(w, watched=watched)


@pytest.mark.parametrize("then", ["removed", "led elsewhere"])
@WATCHED
def test_a_folder_reached_by_a_link_is_kept_as_where_it_led(private, then, watched):
    w = private
    link = w.home / "Projects/plain"
    link.symlink_to(w.shut)
    if not watched:
        unwatched(w)
    record({**user(), "cwd": str(link)})
    look(w), w.engine.add("watcher", {"kind": "session"}, "=person")
    link.unlink()
    if then == "led elsewhere":
        link.symlink_to(w.home / "Pictures")
    ends(w)
    nothing_of_it(w, watched=watched)


def away(link):
    """A link to a drive that isn't there now."""
    link.parent.mkdir(parents=True, exist_ok=True)
    link.symlink_to("/nowhere/drive/x")


DRIVE = {
    "a project folder": lambda w: away(appwatch.sessions.claude_home() / "projects/q"),
    "a second record": lambda w: away(other()),
    "the helpers' folder": lambda w: away(transcript().with_suffix("")),
    "a folder among the helpers": lambda w: away(transcript().with_suffix("") / "subagents/deep"),
    "a helper's record": lambda w: away(transcript().with_suffix("") / "subagents/agent-1.jsonl"),
    "a registry file": lambda w: away(appwatch.sessions.claude_home() / "sessions/77.json"),
    "Desktop's records": lambda w: away(appwatch.sessions.desktops()),
    "a folder of Desktop's": lambda w: away(appwatch.sessions.desktops() / "a"),
    "all of Desktop's": lambda w: away(appwatch.sessions.desktops().parent),
}


@pytest.mark.parametrize("what_is_away", DRIVE)
def test_a_record_behind_a_link_to_a_drive_that_is_not_there(private, what_is_away):
    DRIVE[what_is_away](private)
    ends(private)
    nothing_of_it(private)


def filled(w):
    """The list of places with as many chats as go in, those there already kept."""
    raw = appsettings._read_saved("watcher", appwatch.PLACES_KEPT)
    chats = json.loads(raw)["chats"] if raw else {}
    each = ["/home/somebody/Projects/some-project-or-other"]
    n = (appsettings.BYTES_MAX - 2000 - len(json.dumps(chats))) // (len(json.dumps(each)) + 42)
    chats |= {f"{i:08x}-1111-4111-8111-111111111111": each for i in range(n)}
    seal = appsettings._seal([appwatch.PLACES_KEPT, "watcher", chats], appsettings._key())
    with appsettings._locked():
        appsettings._write_saved("watcher", appwatch.PLACES_KEPT, {"chats": chats, "seal": seal})
    return n


def test_a_full_list_of_places_says_why_no_new_chat_is_watched(w):
    """The same words for a chat that may be, one that may not and one that isn't there."""
    shut = str(w.home / "Documents/private")
    os.makedirs(shut)
    write(w, neverTouch=["~/Documents/private"])
    claude(w)
    p = sleeper(w)
    registry(w, p, sid=THREAD, cwd=shut)
    record({"type": "custom-title", "customTitle": "Divorce letter"}, user(), sid=THREAD)
    assert filled(w) > 1500
    said = {which: w.engine.add("watcher", {"kind": "session", "which": which}, "=person")
            for which in ("", SID, "Fix the build", THREAD, "divorce", "nothing like it")}
    assert set(said.values()) == {(False, appwatch.FULL)}, said
    assert "is full" in appwatch.FULL and "Remov" in appwatch.FULL and not items()
    assert w.engine.add("watcher", {"kind": "program", "which": str(p.pid)}, "=person")[0], "only chats"


def test_a_chat_already_in_a_full_list_is_watched_on(w):
    p = claude(w)
    item = add(w, "session", SID)
    filled(w)
    assert w.engine.add("watcher", {"kind": "session", "which": SID}, "=person")[0]
    finish(w, p)
    look(w), look(w)
    assert item not in items() and told(w)


def test_removing_the_agent_empties_the_list(w):
    """What the refusal tells the person to do."""
    filled(w)
    assert appsettings.trash("watcher") == ""
    assert appsettings._read_saved("watcher", appwatch.PLACES_KEPT) is None


# --- a chat goes by its name or by when it began, never by what was said in it ----------------

MARK = "zq7 marigold ledger"
FIRST = f"please {MARK} and tell nobody"
DATED = r"%s chat from \d{1,2} (Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)( \d{4})?, \d\d:\d\d"   # the year, once it is not this one


def began_at(w, at="2026-12-28T21:40:00+00:00", sid=SID):
    f = transcript(sid)
    rows = [json.loads(line) for line in f.read_text().splitlines()]
    f.write_text("".join(json.dumps({**r, "timestamp": at}) + "\n" for r in rows))


def claude_called(w, how):
    """A Claude chat whose first message is FIRST, and whose title may be that too."""
    p = sleeper(w)
    record({**user(FIRST)}, assistant("tool_use"))
    if how == "Desktop's title is it, cut":
        desk("local_x", json.dumps({"sessionId": "local_x", "cliSessionId": SID, "title": FIRST[:20] + "…", "cwd": here()}))
        registry(w, p, hostSessionId="local_x")
    else:
        registry(w, p, **({"name": FIRST} if how == "its name is it" else {}))
        if how == "its title is it":
            record({"type": "custom-title", "customTitle": FIRST.upper() + "!"})
    began_at(w)


def codex_called(w, how):
    name = {"no name": None, "the name is it": FIRST, "the name is part of it": MARK, "it is part of the name": FIRST + " (2)"}
    codex(w, name.get(how), first=FIRST)
    if how == "the first message isn't known":
        db = sqlite3.connect(appwatch.sessions.codex_home() / "state_5.sqlite")
        db.execute("update threads set name=?, first_user_message=null", (FIRST,))
        db.commit(), db.close()


CALLED = [("Codex", how) for how in ("no name", "the name is it", "the name is part of it", "it is part of the name",
                                     "the first message isn't known")] + \
         [("Claude", how) for how in ("no title", "its name is it", "its title is it", "Desktop's title is it, cut")]


@pytest.mark.parametrize("program,how", CALLED, ids=lambda v: v)
def test_what_was_said_first_goes_nowhere(w, monkeypatch, capfd, program, how):
    """The list, a search for it, the answers to the person and to an agent, the stored watch, the
    page, both notices with everything switched on, the activity, the output and every file."""
    import io
    import runtime

    write(w, crewLinks=[link("theo")])

    def page():
        out = io.StringIO()
        assert runtime.cli_app(["list", "--json", "--page"], None, out, io.StringIO()) == 0
        return out.getvalue()
    (codex_called if program == "Codex" else claude_called)(w, how)
    add_ = lambda which, by="=person": w.engine.add("watcher", {"kind": "session", "which": which}, by)  # noqa: E731
    everything = [add_(which) for which in ("", MARK, FIRST, FIRST[:20], "marigold")]
    assert all(not ok for ok, _ in everything) and not items(), "nor can it be found by it"
    listed = everything[0][1].splitlines()[-1]
    assert re.search(DATED % program, listed), listed
    sid = {"Codex": THREAD, "Claude": SID}[program]
    everything += [add_(sid), add_(sid, "theo")]
    for item in items():
        values(w, item, phoneText="what")
    look(w)
    everything += [w.engine.listing("watcher"), appwatch.status("watcher"), appsettings.items("watcher").items,
                   page()]
    if program == "Codex":
        event("task_complete", turn_id="t1")
    else:
        record(assistant(), turn_over())
        registry(w, w.procs[-1], "idle", **({"hostSessionId": "local_x"} if "Desktop" in how else {}))
    look(w), look(w), look(w)
    assert re.search(DATED % program + ": finished its turn", " ".join(filter(None, told(w)))), told(w)
    everything += [w.run.calls, w.engine.listing("watcher"), page(), *capfd.readouterr()]
    for f in [*w.data.rglob("*"), *w.root.rglob("*"), w.shell]:
        if f.is_file():
            everything.append(f.read_bytes().decode(errors="replace"))
    spoken = [str(x) for x in everything]
    assert sum("chat from" in x for x in spoken) > 6, "or it was looked for in the wrong places"
    for x in spoken:
        assert "marigold" not in x.casefold() and FIRST[:20] not in x, x[:300]


def test_a_given_name_stays(w):
    codex(w, "Fix the login page", first=FIRST)
    p = claude(w, title="Fix the build")
    assert p
    text = w.engine.add("watcher", {"kind": "session"}, "=person")[1]
    assert "Fix the login page" in text and "Fix the build" in text and "chat from" not in text
    assert w.engine.add("watcher", {"kind": "session", "which": "login"}, "=person")[0]


def test_two_of_the_same_minute_are_told_apart_by_their_ids(w):
    codex(w, None, first=FIRST)
    db = sqlite3.connect(appwatch.sessions.codex_home() / "state_5.sqlite")
    for n in ("33333333-3333-3333-3333-333333333abc", "44444444-4444-4444-4444-444444444abc"):
        db.execute("insert into threads select ?, rollout_path, title, name, cwd, originator, source, updated_at_ms, archived, "
                   "first_user_message, created_at from threads where id=?", (n, THREAD))
    db.commit(), db.close()
    names = appwatch.sessions.codex_names()
    assert len(set(names.values())) == 3 and all("chat from" in n and "id" in n for n in names.values()), names
    text = w.engine.add("watcher", {"kind": "session"}, "=person")[1]
    assert all(n in text for n in names.values()) and "marigold" not in text


def test_a_chat_of_another_year_says_which_and_one_of_no_date_goes_by_its_id():
    named = appwatch.sessions.dated
    assert re.fullmatch(r"Codex chat from \d+ \w{3} 2020, \d\d:\d\d", named("Codex", 1600000000, SID))
    for at in (None, "x", 1e30):
        assert named("Codex", at, SID) == "Codex chat, id ends 1111"


def test_the_list_others_may_use_is_as_it_was(w):
    """Codex's own titles, unchanged: only what Watcher calls a chat differs."""
    codex(w, None, first=FIRST)
    assert list(appwatch.sessions.threads()) == [(THREAD, rollout(), FIRST, FIRST)] == list(appwatch.sessions.threads(THREAD))
    codex_home = appwatch.sessions.codex_home() / "state_5.sqlite"
    db = sqlite3.connect(codex_home)
    db.execute("update threads set name='Given'")
    db.commit(), db.close()
    assert list(appwatch.sessions.threads()) == [(THREAD, rollout(), "Given", FIRST)]


def test_a_phone_only_ending_stays_pending_if_the_command_is_missing(w):
    w.run.missing.add("notify-phone")
    p = claude(w)
    item = add(w, "session", SID)
    values(w, item, desktop=False)
    finish(w, p)
    look(w), look(w)
    assert item in items() and "couldn't reach your phone" in status(item)["state"]
    assert told(w) == [] and appactivity.read("watcher") == []
    w.run.missing.clear()
    look(w, 700)
    assert item not in items() and told(w) == ["Something needs you"]
