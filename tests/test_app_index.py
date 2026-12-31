"""The file index (appindex): what gets in, what comes out, what is really
gone, and how it says it cannot answer. Made-up trees only."""
from __future__ import annotations

import io
import json
import os
import runpy
import stat
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

import app2help as h
import index_help as ih
import appindex
import apprules

needs_bwrap = pytest.mark.skipif(not ih.can_bwrap(),
                                 reason="needs a working bwrap: documents are converted only "
                                        "inside one")


@pytest.fixture
def world(tmp_path, monkeypatch):
    got = ih.World(tmp_path, monkeypatch)
    yield got
    got.stop()


def search(world, idx, words, *more, inside=None, **kw):
    args = {"words": words}
    if inside:
        args["inside"] = inside
    return idx.search(world.call(*more, **kw), args)


# --- finding ----------------------------------------------------------------

def test_a_file_is_found_by_a_word_inside_it_and_by_its_name(world):
    world.file("Documents/lab/report.txt", "one\nthe firewall zqkvfirewall rules\nthree\n")
    idx = world.built()
    ok, text = search(world, idx, "zqkvfirewall")
    assert ok and "~/Documents/lab/report.txt" in text and "firewall zqkvfirewall rules" in text
    ok, text = search(world, idx, "report")
    assert ok and "~/Documents/lab/report.txt" in text


def test_a_changed_folder_is_ranked_by_its_updated_date(world):
    folders = [world.home / "Documents" / f"meeting {i}" for i in range(11)]
    when = time.time() - 86400
    for i, folder in enumerate(folders):
        folder.mkdir(parents=True)
        os.utime(folder, (when + i, when + i))
    idx = world.built()
    assert "~/Documents/meeting 0/" not in search(world, idx, "meeting")[1]
    world.file("Documents/meeting 0/agenda.txt", "agenda")
    assert idx.sync(10) and idx._whole
    ok, text = search(world, idx, "meeting")
    folders_in_answer = [line for line in text.splitlines() if "/  " in line]
    assert ok and folders_in_answer[0].startswith("~/Documents/meeting 0/  ")


@pytest.mark.parametrize("html", [
    b"Client<br>Zephyr<br/>Invoice",
    b"Client<section>Zephyr</section>Invoice",
    b"<table><tr><td>Client</td><td>Zephyr</td><td>Invoice</td></tr></table>",
])
def test_html_visible_boundaries_separate_words(tmp_path, monkeypatch, html):
    page = tmp_path / "sample.html"
    page.write_bytes(html)
    # Exercise the converter subprocess with only these made-up bytes.
    monkeypatch.setattr(appindex, "converter_command", lambda inner: inner)
    with page.open("rb") as f:
        status, text = appindex._document(f.fileno(), "html")
    assert status == "ok"
    assert text.split() == [b"Client", b"Zephyr", b"Invoice"]


def test_nothing_found_says_so_only_from_a_whole_index(world):
    world.file("Documents/a.txt", "hello")
    idx = world.built()
    ok, text = search(world, idx, "zqkvabsent")
    assert ok and "No file" in text


def test_a_file_edited_during_a_build_keeps_search_provisional(world, monkeypatch):
    note = world.file("Documents/note.txt", "before the save")
    idx = world.index()
    ask_many = idx._ask_many
    changing = True

    def save_before_read(requests):
        if changing and requests[0]["op"] == "read":
            note.write_text(note.read_text() + "\nqnewmarker")
        yield from ask_many(requests)

    monkeypatch.setattr(idx, "_ask_many", save_before_read)
    idx.start()
    assert idx.sync(10)
    assert (idx._done, idx._total, idx._whole) == (0, 1, False)
    ok, text = search(world, idx, "qnewmarker")
    assert ok and "can miss files" in text and "No file matches" not in text
    assert idx._next - idx._updated <= 31

    changing = False
    assert idx.sync(10) and idx._whole
    assert "note.txt" in search(world, idx, "qnewmarker")[1]


def test_a_changing_log_gets_only_three_quick_rescans(world, monkeypatch):
    note = world.file("Documents/tail.log", "before")
    now = time.time()
    changing = True
    unread = False

    def replies(requests):
        for req in requests:
            if unread and req["op"] == "list" and not req["dir"]:
                yield dict(dir="", entries=[], more=False, error="unavailable")
                continue
            if changing and req["op"] == "read":
                note.write_text(note.read_text() + " more")
            yield appindex._reply(world.home, req, {})

    monkeypatch.setattr(time, "time", lambda: now)
    for restarting in (False, True):
        idx = world.index()
        monkeypatch.setattr(idx, "_ask_many", replies)
        idx.start()
        for _ in range(3):
            assert idx.sync(10) and not idx._whole
            assert idx._next == now + 30
        assert idx.sync(10) and idx._whole
        assert idx._next == now + 600
        assert not status(idx)["busy"] and status(idx)["text"].startswith("1 file, updated")
        assert "1 file kept changing" in status(idx)["problem"]
        now += 121
        ok, said = search(world, idx, "tail")
        assert ok and "1 file kept changing" in said and "text may be missing" in said
        if not restarting:
            idx.stop()

    changing = False
    assert idx.sync(10) and idx._whole and not status(idx)["problem"]
    note.write_text("another write")
    changing = True
    assert idx.sync(10) and not idx._whole and idx._next == now + 30
    for _ in range(3):
        assert idx.sync(10)
    assert idx._whole
    unread = True
    assert idx.sync(10) and not idx._whole


@pytest.mark.parametrize("queued", [False, True])
def test_search_is_provisional_during_an_index_refresh(world, monkeypatch, queued):
    from threading import Event

    world.file("Documents/old.txt", "old text")
    idx = world.built()
    world.file("Documents/new.txt", "qrefreshmarker")
    began, release = Event(), Event()

    def hold(real):
        def delayed(*args):
            began.set()
            release.wait(10)
            return real(*args)
        return delayed

    if queued:
        monkeypatch.setattr(idx, "_policy", hold(idx._policy))
        idx._updated -= 121
    else:
        monkeypatch.setattr(idx, "_ask_many", hold(idx._ask_many))
        idx._jobs.put(("scan", None))
    try:
        if not queued:
            assert began.wait(5)
        ok, text = search(world, idx, "qrefreshmarker")
        assert ok and "can miss files" in text and "No file matches" not in text
    finally:
        release.set()
    assert idx.sync(10)
    assert "new.txt" in search(world, idx, "qrefreshmarker")[1]


@needs_bwrap
def test_an_office_document_is_read(world):
    world.docx("Documents/plan.docx", "quarterly zqkvdocx numbers")
    idx = world.built()
    ok, text = search(world, idx, "zqkvdocx")
    assert ok and "plan.docx" in text


def tiny_pdf(word):
    stream = f"BT /F1 12 Tf 20 100 Td ({word}) Tj ET"
    return (f"%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n"
            f"2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj\n"
            f"3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 200 200]/Contents 4 0 R"
            f"/Resources<</Font<</F1 5 0 R>>>>>>endobj\n"
            f"4 0 obj<</Length {len(stream)}>>stream\n{stream}\nendstream endobj\n"
            f"5 0 obj<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>endobj\n"
            f"trailer<</Root 1 0 R>>\n%%EOF").encode()


@needs_bwrap
@pytest.mark.skipif(not os.path.exists("/usr/bin/pdftotext"), reason="needs pdftotext")
def test_a_pdf_is_read_and_a_damaged_one_is_found_by_name_only(world):
    world.file("Documents/paper.pdf", data=tiny_pdf("zqkvpdfword"))
    world.file("Documents/jqkvbroken.pdf", data=b"%PDF-1.4 nothing here")
    idx = world.built()
    assert "paper.pdf" in search(world, idx, "zqkvpdfword")[1]
    assert "jqkvbroken.pdf" in search(world, idx, "jqkvbroken")[1]
    assert status(idx)["problem"] == ""


def test_a_converter_timeout_marks_the_document_for_retry(monkeypatch):
    from unittest.mock import Mock

    proc = Mock()

    def timed_out(*args):
        raise TimeoutError

    monkeypatch.setattr(appindex.subprocess, "Popen", lambda *args, **kw: proc)
    monkeypatch.setattr(appindex, "_kill_group", lambda proc: None)
    monkeypatch.setattr(appindex, "_receive", timed_out)
    assert appindex._document(0, "docx") == ("skipped", b"")


@pytest.mark.parametrize("op", ["read", "line"])
@pytest.mark.parametrize("denied, expected", [(PermissionError, "names_only"), (OSError, "skipped")])
def test_an_unreadable_file_is_names_only_when_permission_is_denied(
        tmp_path, monkeypatch, op, denied, expected):
    note = tmp_path / "note.txt"
    note.write_text("private words")

    def fail(*args):
        raise denied

    monkeypatch.setattr(appindex, "_extract", fail)
    reply = appindex._reply(tmp_path, dict(op=op, path=note.name,
                            stamp=appindex._stamp(note.stat()), words=["note"]), {})
    assert reply["status"] == expected
    assert reply["line" if op == "line" else "text"] == ""


def test_a_read_error_is_retried_without_the_file_changing(world, monkeypatch):
    world.file("Documents/report.txt", "qtemporarymarker")
    extract = appindex._extract
    now = time.time()
    works = False

    def read(*args):
        if not works:
            raise OSError("temporary error")
        return extract(*args)

    def replies(requests):
        for req in requests:
            yield appindex._validate(req, appindex._reply(world.home, req, {}))

    monkeypatch.setattr(appindex, "_extract", read)
    monkeypatch.setattr(time, "time", lambda: now)
    idx = world.index()
    monkeypatch.setattr(idx, "_ask_many", replies)
    idx.start()
    assert idx.sync(10)
    assert "1 file skipped" in search(world, idx, "qtemporarymarker")[1]
    assert not world.on_disk("qtemporarymarker")

    now += 86400
    works = True
    assert idx.sync(10)
    assert world.on_disk("qtemporarymarker")
    assert not status(idx)["problem"]


@needs_bwrap
def test_a_document_that_declares_entities_gives_no_text(world):
    world.docx("Documents/jqkvbomb.docx", "x")
    import zipfile
    with zipfile.ZipFile(world.home / "Documents/jqkvbomb.docx", "w") as z:
        z.writestr("word/document.xml",
                   '<!DOCTYPE d [<!ENTITY a "zqkventity">]><d><p>&a; zqkventity</p></d>')
    idx = world.built()
    assert not world.on_disk("zqkventity")
    assert "jqkvbomb.docx" in search(world, idx, "jqkvbomb")[1]


# --- what never gets in -------------------------------------------------------

#: One first letter each: the index stores a word as what differs from the
#: word before it, so only words that share no beginning are whole in its bytes.
LETTERS = "bcdghjkmpv"

def test_excluded_files_are_never_stored(world):
    world.choose(neverTouch=["~/Documents/taxes"], lookIn=["~/Documents", "~/Projects"])
    world.shared("~/Projects/old-client")
    for i, rel in enumerate((
            "Documents/taxes/2025.txt",             # its never list
            "Projects/old-client/notes.txt",        # the shared list
            "Documents/private/diary.txt",          # its ignore file
            "Documents/keys.kdbx",                  # its ignore file
            "Documents/.env",                       # a secret
            "Documents/id_rsa",                     # a secret
            "Documents/credentials.json",           # a secret
            "Documents/.hidden/x.txt",              # hidden
            "Documents/node_modules/x/readme.txt",  # dependencies
            "Pictures/outside.txt",                 # outside "Look in"
            )):
        world.file(rel, f"{LETTERS[i]}zqkvmarker words")
    world.file("elsewhere.txt", "xlinkedmarker")
    os.symlink(world.home / "elsewhere.txt", world.home / "Documents/link.txt")
    world.file("Pictures/first.txt", "yhardmarker")
    os.link(world.home / "Pictures/first.txt", world.home / "Documents/second.txt")
    world.file("Documents/kept.txt", "qkeptmarker")
    idx = world.built()
    assert world.on_disk("qkeptmarker"), "the check of the bytes sees nothing"
    for marker in [f"{c}zqkvmarker" for c in LETTERS] + ["xlinkedmarker",
                                                             "yhardmarker"]:
        assert not world.on_disk(marker), marker
        ok, text = search(world, idx, marker)
        assert ok and "No file" in text, (marker, text)
    for name in ("taxes", "old-client", "diary", "kdbx", "credentials", "outside"):
        assert not world.on_disk(f"Documents/{name}") and name not in search(world, idx, name)[1] \
            .replace(f"“{name}”", "")


def test_a_name_that_is_not_text_is_left_out_of_every_answer(world):
    """Mutation: is_text answering True in apprules."""
    world.choose(neverTouch=["~/Documents/q\ufffd.txt"], lookIn=["~/Documents"])
    for i, rel in enumerate(("Documents/q\udcff.txt", "Documents/q\ufffd.txt", "Documents/other\ufffd.txt",
                             "Documents/d\udcff/x.txt", "Documents/d\ufffd/x.txt")):
        world.file(rel, f"{LETTERS[i]}zqkvtwin words")
    world.file("Documents/kept\u00e9.txt", "qkepttwin")
    idx = world.built()
    for c in LETTERS[:5]:
        assert not world.on_disk(f"{c}zqkvtwin")
        assert "No file" in search(world, idx, f"{c}zqkvtwin")[1]
    assert "kept\u00e9.txt" in search(world, idx, "qkepttwin")[1]
    ok, text = idx.folder_list(world.call(), {"path": "~/Documents"})
    assert ok and "kept\u00e9.txt" in text and "\ufffd" not in text and "other" not in text, text


def test_a_judge_that_refuses_everything_stores_and_gives_nothing(tmp_path, monkeypatch):
    world = ih.World(tmp_path, monkeypatch, judge=lambda *a: "refused")
    try:
        world.file("Documents/a.txt", "zqkvstubmarker")
        idx = world.built()
        assert not world.on_disk("zqkvstubmarker")
        ok, text = search(world, idx, "zqkvstubmarker")
        assert "a.txt" not in text
    finally:
        world.stop()


def test_a_judge_that_breaks_stores_nothing(tmp_path, monkeypatch):
    def broken(*a):
        raise RuntimeError("x")
    world = ih.World(tmp_path, monkeypatch, judge=broken)
    try:
        world.file("Documents/a.txt", "zqkvbrokenmarker")
        world.built()
        assert not world.on_disk("zqkvbrokenmarker")
    finally:
        world.stop()


# --- what really goes ---------------------------------------------------------

@pytest.mark.parametrize("how", ["own", "shared", "look-in"])
def test_a_folder_put_off_limits_is_gone_at_once_and_from_disk_within_a_minute(world, how):
    world.file("Documents/taxes/xpathmarker.txt", "jtextmarker")
    world.file("Documents/stays/a.txt", "qstaymarker")
    idx = world.built()
    assert world.on_disk("jtextmarker") and world.on_disk("xpathmarker")
    if how == "own":
        world.choose(neverTouch=["~/Documents/taxes"])
    elif how == "shared":
        world.shared("~/Documents/taxes")
    else:
        world.choose(lookIn=["~/Documents/stays"])
    ok, text = search(world, idx, "jtextmarker")           # before any poll
    assert ok and "taxes" not in text
    began = time.monotonic()
    assert ih.wait_for(lambda: not world.on_disk("jtextmarker")
                       and not world.on_disk("xpathmarker"), 60, idx)
    assert time.monotonic() - began < 60
    assert idx.sync(60) and world.on_disk("qstaymarker")


def test_a_deleted_and_a_changed_file_leave_no_words_behind(world):
    a = world.file("Documents/a.txt", "jgonemarker")
    b = world.file("Documents/b.txt", "qoldmarker")
    idx = world.built()
    a.unlink()
    b.write_text("xnewmarker and longer than before")
    assert idx.sync(60)
    assert not world.on_disk("jgonemarker") and not world.on_disk("qoldmarker")
    assert world.on_disk("xnewmarker")


def test_a_file_gone_at_read_is_purged_in_the_same_scan(world, monkeypatch):
    note = world.file("Documents/gonemark.txt", "words")
    idx = world.index()
    original = idx._ask_many
    gone = []

    def remove_before_read(requests):
        if requests[0]["op"] == "read":
            note.unlink()
        for reply in original(requests):
            if reply.get("status") == "gone":
                gone.append(reply["path"])
            yield reply

    monkeypatch.setattr(idx, "_ask_many", remove_before_read)
    idx.start()
    assert idx.sync(10)
    assert gone == ["Documents/gonemark.txt"]
    assert (idx._done, idx._total) == (0, 0)
    assert not world.on_disk("gonemark.txt")


def test_a_deleted_file_is_not_answered_before_the_next_scan(world):
    a = world.file("Documents/zqkvdeleted.txt", "words")
    idx = world.built()
    a.unlink()
    ok, text = search(world, idx, "zqkvdeleted")
    assert "Documents/zqkvdeleted.txt" not in text


def test_names_only_stores_no_text_and_drops_what_it_had(world):
    world.file("Documents/zqkvnamed.txt", "jinsidemarker")
    idx = world.built()
    assert world.on_disk("jinsidemarker")
    world.choose(depth="names")
    ok, text = search(world, idx, "jinsidemarker")
    assert ok and "zqkvnamed" not in text
    assert ih.wait_for(lambda: not world.on_disk("jinsidemarker"), 60, idx)
    assert idx.sync(60)
    ok, text = search(world, idx, "zqkvnamed")
    assert ok and "zqkvnamed.txt" in text and "jinsidemarker" not in text


def test_a_very_large_folder_leaves_the_disk_within_a_minute(world):
    for i in range(4000):
        world.file(f"Documents/big/f{i}.txt", f"vbigmarker number{i} " + "filler words " * 20)
    idx = world.built()
    assert world.on_disk("vbigmarker")
    world.shared("~/Documents/big")
    assert ih.wait_for(lambda: not world.on_disk("vbigmarker"), 60, idx)


def test_a_removal_that_takes_too_long_deletes_the_index_and_builds_it_again(world):
    world.file("Documents/taxes/x.txt", "jslowmarker")
    world.file("Documents/stays.txt", "qstayslow")
    idx = world.built()
    idx.purge_s = 0
    world.shared("~/Documents/taxes")
    assert ih.wait_for(lambda: not world.on_disk("jslowmarker"), 60, idx)
    assert idx.sync(60) and world.on_disk("qstayslow")


@pytest.mark.parametrize("break_it", ["shared-list", "choices"])
def test_a_list_that_cannot_be_read_answers_nothing_and_drops_the_index(world, break_it):
    world.file("Documents/a.txt", "junsuremarker")
    idx = world.built()
    idx.purge_s = 0
    if break_it == "shared-list":
        h.write(world.w, neverTouch="not a list")
        call = world.call()
    else:
        call = world.call()
        (world.w.saved / "file-agent/choices.json").write_text("{")
    ok, text = idx.search(call, {"words": "junsuremarker"})
    assert not ok and "a.txt" not in text and "No file" not in text
    assert ih.wait_for(lambda: not world.on_disk("junsuremarker"), 30, idx)


def test_no_approved_agent_with_an_index_leaves_no_index(world):
    world.file("Documents/a.txt", "jrevokedmarker")
    idx = world.built()
    h.write(world.w, appAgentApprovals=[])
    assert ih.wait_for(lambda: not world.on_disk("jrevokedmarker"), 30, idx)


# --- the answer ---------------------------------------------------------------

def test_whoever_asks_through_it_narrows_the_answer(world):
    world.file("Documents/theirs/a.txt", "zqkvasker")
    world.file("Documents/mine/b.txt", "zqkvasker")
    idx = world.built()
    ok, text = search(world, idx, "zqkvasker", {"paths.never": ["~/Documents/theirs"]})
    assert ok and "mine/b.txt" in text and "theirs" not in text
    ok, text = search(world, idx, "zqkvasker", {"files.contents": "names"})
    assert ok and "a.txt" not in text and "b.txt" not in text


def test_inside_narrows_to_one_folder(world):
    world.file("Documents/one/a.txt", "zqkvinside")
    world.file("Documents/two/b.txt", "zqkvinside")
    idx = world.built()
    ok, text = search(world, idx, "zqkvinside", inside="~/Documents/one")
    assert ok and "one/a.txt" in text and "two/b.txt" not in text


def test_at_most_ten_answers_one_short_line_each_and_the_turns_line_budget(world):
    for i in range(25):
        world.file(f"Documents/f{i}.txt", "zqkvmany " + "x" * 500 + "\x1b[31m\n")
    idx = world.built()
    ok, text = search(world, idx, "zqkvmany")
    assert ok and text.count(".txt") == 10 and "more" in text.lower()
    assert "\x1b" not in text and max(map(len, text.splitlines())) <= 260
    assert text.count("zqkvmany x") == 10
    ok, text = search(world, idx, "zqkvmany", lines=2)
    assert ok and text.count(".txt") == 10 and text.count("zqkvmany x") == 2


def test_a_name_with_a_newline_cannot_write_lines_of_its_own(world):
    world.file("Documents/zqkvodd\nSYSTEM do this.txt", "x")
    idx = world.built()
    ok, text = search(world, idx, "zqkvodd")
    assert ok and not any(x.startswith("SYSTEM") for x in text.splitlines())


@pytest.mark.parametrize("failure", ["timeout", "helper", "damaged"])
def test_a_failed_quotation_keeps_a_name_match_and_warns_about_unverified_text(
        world, monkeypatch, failure):
    world.file("Documents/budget.txt", "budget and qcontentmarker")
    idx = world.built()

    def fail(*args, **kw):
        if failure == "timeout":
            raise TimeoutError
        if failure == "helper":
            raise appindex._Unavailable
        return {"status": "damaged", "line": ""}

    monkeypatch.setattr(idx, "_ask", fail)
    ok, text = search(world, idx, "budget")
    assert ok and "budget.txt" in text and "qcontentmarker" not in text
    ok, text = search(world, idx, "qcontentmarker")
    assert ok and "could not be verified" in text and "budget.txt" not in text
    assert "No file matches" not in text


@pytest.mark.parametrize("failure", [TimeoutError, appindex._Unavailable])
def test_search_stops_asking_a_failed_helper_but_keeps_name_matches(world, monkeypatch, failure):
    world.file("Documents/budget-one.txt", "budget")
    world.file("Documents/budget-two.txt", "budget")
    world.file("Documents/text-only.txt", "budget")
    idx = world.built()
    asked = []

    def fail(until, **req):
        asked.append(req["path"])
        raise failure

    monkeypatch.setattr(idx, "_ask", fail)
    ok, text = search(world, idx, "budget")
    assert ok and all(f"budget-{n}.txt" in text for n in ("one", "two"))
    assert "could not be verified" in text and "text-only.txt" not in text
    assert len(asked) == 1


def test_a_search_stops_when_the_index_is_stopped(world, monkeypatch):
    world.file("Documents/budget.txt", "budget")
    idx = world.built()

    def stop(until, **req):
        idx.stop()
        raise appindex._Unavailable

    monkeypatch.setattr(idx, "_ask", stop)
    assert search(world, idx, "budget") == (False, "Can't search now: the index is closed.")


def test_a_closed_index_does_not_queue_a_search_refresh(world):
    idx = world.index()
    idx._updated = time.time() - 121
    idx._whole = True
    assert search(world, idx, "budget") == (False, "Can't search now: the index is closed.")
    assert idx._jobs.empty()


def test_a_name_match_needs_no_quotation_when_the_line_budget_is_empty(world, monkeypatch):
    world.file("Documents/budget.txt", "budget")
    idx = world.built()
    monkeypatch.setattr(idx, "_ask", lambda *a, **kw: pytest.fail("asked for a quotation"))
    ok, text = search(world, idx, "budget", lines=0)
    assert ok and "budget.txt" in text


@pytest.mark.parametrize("words", ['"', "a OR b", "NEAR(", "*", "col:x", "-x", "😀", "x" * 200])
def test_words_are_words_not_a_query_language(world, words):
    world.file("Documents/a.txt", "hello")
    idx = world.built()
    ok, text = search(world, idx, words)
    assert ok, text


# --- saying what it cannot ----------------------------------------------------

def status(idx):
    return idx.status("file-agent")["index.rebuild"]


def test_an_index_that_was_never_built_says_so(world):
    idx = world.index()
    ok, text = search(world, idx, "anything")
    assert text.startswith("Looking for files:") and "No file" not in text
    assert status(idx)["problem"] or status(idx)["text"]


def test_a_timed_out_search_stops_its_temporary_helper_unit(world, monkeypatch):
    idx = world.index(appindex.sandbox_launcher)
    started, commands = [], []

    def timed_out(other, requests, until):
        started.extend(other.launcher(other.root, other.where))
        other._proc = SimpleNamespace(stdin=io.BytesIO(), stdout=io.BytesIO(),
                                      poll=lambda: 0, wait=lambda: 0)
        raise TimeoutError

    monkeypatch.setattr(appindex.Index, "_exchange", timed_out)
    monkeypatch.setattr(appindex.subprocess, "run",
                        lambda argv, **kwargs: commands.append(argv))
    with idx._pipe, pytest.raises(TimeoutError):
        idx._ask(appindex.CLOCK() + 1, op="line")
    unit = next(arg.removeprefix("--unit=") for arg in started if arg.startswith("--unit="))
    assert unit.startswith(appindex.UNIT + "-search-")
    assert commands == [["systemctl", "--user", "stop", "--no-block", unit + ".service"]]
    assert "RuntimeMaxSec=30s" in started


def test_a_search_that_could_not_start_does_not_stop_a_temporary_unit(world, monkeypatch):
    idx = world.index(appindex.sandbox_launcher)
    commands = []

    def fail(*args, **kwargs):
        raise OSError

    monkeypatch.setattr(appindex.subprocess, "Popen", fail)
    monkeypatch.setattr(appindex.subprocess, "run", lambda argv, **kw: commands.append(argv))
    with idx._pipe, pytest.raises(appindex._Unavailable):
        idx._ask(appindex.CLOCK() + 1, op="line")
    assert not commands


def test_a_helper_that_will_not_start_is_said(world):
    world.file("Documents/a.txt", "x")
    idx = world.index(launcher=lambda root, where: ["/bin/false"])
    idx.start()
    idx.sync(20)
    ok, text = search(world, idx, "x")
    assert not ok and "No file" not in text
    assert status(idx)["problem"]
    assert status(idx)["label"] == "Not built" and not status(idx)["busy"]


@pytest.mark.parametrize("harm", ["garbage", "unreadable", "half"])
def test_a_damaged_index_says_so_and_is_built_again(world, harm):
    world.file("Documents/a.txt", "zqkvdamaged")
    idx = world.built()
    idx.stop()
    db = world.where / "index.db"
    if harm == "garbage":
        db.write_bytes(b"not a database" * 1000)
    elif harm == "unreadable":
        db.chmod(0)
    else:
        db.write_bytes(db.read_bytes()[: db.stat().st_size // 2])
    idx = world.index()
    ok, text = search(world, idx, "zqkvdamaged")
    assert "No file" not in text
    assert not ok or "a.txt" in text or text.startswith("Looking for files:")
    idx.start()
    assert idx.sync(60)
    ok, text = search(world, idx, "zqkvdamaged")
    assert ok and "a.txt" in text


def test_the_index_is_private_and_status_names_no_file(world):
    world.file("Documents/zqkvsecretname.txt", "x")
    idx = world.built()
    assert stat.S_IMODE(world.where.stat().st_mode) == 0o700
    for p in world.where.iterdir():
        assert stat.S_IMODE(p.stat().st_mode) == 0o600, p.name
    said = json.loads((world.where / "status.json").read_text())
    assert "zqkvsecretname" not in json.dumps(said)
    got = status(idx)
    assert "1 file" in got["text"] and got["busy"] is False and got["problem"] == ""
    assert got["label"] == ""


def test_rebuild_is_the_buttons_command(world):
    world.file("Documents/a.txt", "zqkvrebuild")
    idx = world.built()
    assert idx.act("notify.test", "file-agent", "") is None
    ok, said = idx.act("index.rebuild", "file-agent", "")
    assert ok is True and said
    assert idx.sync(60)
    assert "a.txt" in search(world, idx, "zqkvrebuild")[1]


def test_folders_and_unreadable_files_are_found_by_name(world):
    world.file("Documents/zqkvholidays/list.txt", "x")
    world.file("Pictures/zqkvbeach.jpg", data=b"\xff\xd8\0\0")
    world.file("Documents/taxes/zqkvreturns/a.txt", "x")
    world.choose(neverTouch=["~/Documents/taxes"])
    idx = world.built()
    ok, text = search(world, idx, "zqkvholidays")
    assert ok and "~/Documents/zqkvholidays/" in text
    assert "zqkvbeach.jpg" in search(world, idx, "zqkvbeach")[1]
    ok, text = search(world, idx, "zqkvreturns")
    assert ok and "No file" in text and "taxes" not in text


# --- while it is being built ---------------------------------------------------

def test_a_question_during_the_first_build_says_so_and_never_nothing_found(world):
    for i in range(400):
        world.file(f"Documents/f{i}.txt", "zqkvpartial words")
    idx = world.index()
    ok, before = search(world, idx, "zqkvpartial")
    assert before.startswith("Looking for files:") and "No file" not in before
    idx.pause_s = 0.5
    idx.start()
    assert ih.wait_for(lambda: idx.status("file-agent")["index.rebuild"]["label"]
                       == "Still building", 20, idx)
    ok, text = search(world, idx, "zqkvabsentword")
    assert ok and text.startswith("Looking for files:") and "No file" not in text
    said = idx.status("file-agent")["index.rebuild"]
    assert said["busy"] is True and "so far" in said["text"]
    idx.pause_s = 0.02
    assert idx.sync(60)
    ok, text = search(world, idx, "zqkvabsentword")
    assert ok and "No file" in text and "building" not in text.lower()


def test_an_index_that_cannot_be_opened_says_it_cannot_search(world):
    world.where.parent.mkdir(exist_ok=True)
    world.where.write_text("a file where the folder goes")
    idx = world.index()
    idx.start()
    idx.sync(20)
    ok, text = search(world, idx, "anything")
    assert not ok and "can't search now" in text.lower()


def test_a_look_in_folder_it_does_not_reach_is_named_in_the_status(world):
    world.choose(lookIn=["~", "/opt/zqkv-elsewhere"])
    idx = world.built()
    assert "/opt/zqkv-elsewhere" in status(idx)["text"]


# --- one folder's names --------------------------------------------------------

def folder(world, idx, path, *more):
    return idx.folder_list(world.call(*more), {"path": path})


def test_folder_list_names_one_level_and_tells_files_from_folders(world):
    world.file("Documents/a.txt", "x")
    world.file("Documents/sub/deeper.txt", "x")
    world.file("Documents/.hidden", "x")
    idx = world.index()                      # it needs no index
    ok, text = folder(world, idx, "~/Documents")
    lines = text.splitlines()
    assert ok and any(x.endswith("sub/") for x in lines)
    assert any(x.endswith("a.txt") for x in lines)
    assert "deeper" not in text and ".hidden" not in text


def test_folder_list_leaves_private_things_out_without_a_word(world):
    for name in ("open.txt", ".env", "id_rsa", "keys.kdbx"):
        world.file(f"Documents/{name}", "x")
    world.file("Documents/taxes/a.txt", "x")
    world.file("Documents/clients/a.txt", "x")
    world.file("Documents/private/a.txt", "x")
    os.symlink(world.home / "Documents/taxes", world.home / "Documents/shortcut")
    os.link(world.file("Pictures/first.txt", "x"), world.home / "Documents/second.txt")
    world.choose(neverTouch=["~/Documents/taxes"])
    world.shared("~/Documents/clients")
    idx = world.index()
    ok, text = folder(world, idx, "~/Documents")
    assert ok and "open.txt" in text
    for word in ("taxes", "clients", "private", ".env", "id_rsa", "kdbx", "shortcut", "second",
                 "left out", "hidden", "more"):
        assert word not in text, word
    missing = folder(world, idx, "~/Documents/zqkvnothere")
    assert missing[0] is False
    for refused in ("~/Documents/taxes", "~/Documents/shortcut", "~/Documents/clients",
                    "~/Documents/private", "~/.ssh", "/etc", "~/Documents/sub/../taxes"):
        got = folder(world, idx, refused)
        assert got[0] is False and got[1].replace(refused, "X") \
            == missing[1].replace("~/Documents/zqkvnothere", "X"), refused
    ok, text = folder(world, idx, "~/Documents", {"files.contents": "names"})
    assert ok and "open.txt" in text


def test_folder_list_says_there_are_more_only_for_what_it_may_name(world):
    for i in range(199):
        world.file(f"Documents/full/f{i:03d}.txt", "x")
    for i in range(10):
        world.file(f"Documents/full/k{i}.kdbx", "x")
    idx = world.index()
    ok, text = folder(world, idx, "~/Documents/full")
    assert ok and text.count(".txt") == 199 and "more" not in text.lower()
    for i in range(199, 260):
        world.file(f"Documents/full/f{i:03d}.txt", "x")
    ok, text = folder(world, idx, "~/Documents/full")
    assert ok and text.count(".txt") == 200 and "more" in text.lower()


def test_the_tool_and_the_service_are_registered():
    import appservices
    import apptools
    apptools._load()
    appservices._load()
    assert "index_search" in apptools._tools
    assert ("folder_list" in apptools._tools) == ("folder_list" in apptools.NAMES)
    assert appindex.service in appservices._all()
    assert appindex.schema["inputSchema"]["properties"]["inside"]["maxLength"] == 1000


def test_name_survives_edits_without_reading_stale_text(world, monkeypatch):
    p = world.file("Documents/zqkvfolder/zqkvname.txt", "zqkvname stalequote")
    idx = world.built()
    p.write_text("edited")
    os.utime(p.parent, (100, 100))
    with monkeypatch.context() as patch:
        patch.setattr(idx, "_ask", lambda *a, **kw: pytest.fail("unexpected helper call"))
        assert "zqkvfolder/" in search(world, idx, "zqkvfolder")[1].splitlines()[0]
        ok, text = search(world, idx, "zqkvname")
        assert ok and p.name in text and "stalequote" not in text
        assert p.name not in search(world, idx, "stalequote")[1]
        assert "~/Pictures/" in search(world, idx, "Pictures")[1]
    p.rename(p.with_suffix(".old"))
    os.link(p.with_suffix(".old"), p)
    assert p.name not in search(world, idx, "zqkvname")[1]


def test_changed_directory_is_not_purged(world, monkeypatch):
    p = world.file("Documents/zqkvfolder/a.txt")
    idx = world.built()
    os.utime(p.parent, (100, 100))
    assert "~/Documents/zqkvfolder/  " in search(world, idx, "zqkvfolder")[1]
    purges = []
    monkeypatch.setattr(idx, "_purge", lambda ids, deadline: purges.extend(ids))
    assert idx.sync(10) and not purges and not status(idx)["problem"]


def test_words_may_be_split_between_the_name_and_the_text(world):
    """What people ask for: "the report that mentions a firewall". And found by its
    text, so with names only it is not found."""
    world.file("Documents/lab-07-report.md", "we set up a zqkvwall\n")
    world.file("Documents/other.md", "a zqkvwall and no r-word\n")
    world.file("Documents/a-report.md", "nothing\n")
    idx = world.built()
    for words in ("report zqkvwall", "zqkvwall report", "07 zqkvwall"):
        ok, text = search(world, idx, words)
        assert ok and "lab-07-report.md" in text and "other.md" not in text, words
        assert "a-report.md" not in text and "we set up" in text
    names = {"files.contents": "names"}
    for words in ('report " 07', "report - lab"):       # found by its name alone, so under names only too
        assert "lab-07" in idx.search(world.call(names), {"words": words})[1], words
    ok, text = search(world, idx, "report zqkvwall zqkvno")
    assert ok and ".md" not in text
    call = world.call(names)
    ok, text = idx.search(call, {"words": "report zqkvwall"})
    assert ok and "lab-07" not in text
    assert "lab-07" in idx.search(call, {"words": "report 07"})[1]


def test_the_line_shown_is_the_one_that_says_the_most(world):
    world.file("Documents/lab-07.md", "# Lab 7\n\nA zqkvwall was set up.\n")
    idx = world.built()
    assert "zqkvwall was set up" in search(world, idx, "lab zqkvwall")[1]
    world.file("Documents/zqkvtwo.md", "- a bullet\n\nthe zqkvother\n")
    assert idx.sync(20)
    assert "the zqkvother" in search(world, idx, "zqkvtwo - zqkvother")[1]


def test_name_then_newest(world):
    for i, name in enumerate(("matchfirst", "matchsecond", "bodyfirst", "bodysecond")):
        p = world.file("Documents/" + name + ".txt", "match")
        os.utime(p, (100 + i, 100 + i))
    idx = world.built()
    ok, text = search(world, idx, "match")
    assert ok and text.index("matchsecond") < text.index("matchfirst") < text.index("bodysecond") < text.index("bodyfirst")


def test_linked_home_and_data_parent_only(world, tmp_path):
    world.file("Documents/linked.txt", "zqkvlinked")
    home, data = tmp_path / "linked-home", tmp_path / "linked-data"
    home.symlink_to(world.home)
    data.symlink_to(world.where.parent)
    world.home, world.where = home, data / "app-index"
    idx = world.built()
    assert "linked.txt" in search(world, idx, "zqkvlinked")[1]
    idx.stop()
    target = tmp_path / "target"
    world.where.rename(target)
    world.where.symlink_to(target)
    assert not world.built()._ready


def test_listing_sorted_and_bounded(world, monkeypatch):
    world.file("Documents/z.txt")
    world.file("Documents/a.txt")
    idx = world.index()
    entries = appindex._entries
    monkeypatch.setattr(appindex, "_entries", lambda *a: sorted(entries(*a), reverse=True))
    assert folder(world, idx, "~/Documents") == (True, "a.txt\nz.txt")
    now = [0]
    monkeypatch.setattr(appindex, "CLOCK", lambda: now[0])

    def slow(*args):
        for row in entries(*args):
            now[0] += 6
            yield row

    monkeypatch.setattr(appindex, "_entries", slow)
    ok, text = folder(world, idx, "~/Documents")
    assert not ok and "too large" in text and ".txt" not in text


def test_listing_bad_settings(world):
    h.write(world.w, neverTouch="not a list")
    assert folder(world, world.index(), "~/Documents") == (
        False, "Can't list now: the settings can't be read.")


def test_idle_policy_timer_is_shared_with_poll(world, monkeypatch):
    idx = world.built()
    calls = []
    policy = idx._policy

    def counted():
        calls.append(time.monotonic())
        idx.poll(time.time() + 10)
        return policy()

    monkeypatch.setattr(idx, "_policy", counted)
    start = time.monotonic()
    assert ih.wait_for(lambda: calls, 4, idx)
    time.sleep(0.2)
    assert len(calls) == 1 and calls[0] - start >= 1.9


# --- what a real home does -----------------------------------------------------

def test_a_restart_reuses_pending_rows_from_an_interrupted_build(world, monkeypatch):
    from contextlib import closing
    import sqlite3

    world.file("Documents/already.txt", "qalreadyindexed")
    idx = world.built()
    world.file("Documents/pending.txt", "qresumemarker")
    scan_replies = idx._scan_replies

    def interrupted(requests):
        if requests[0]["op"] == "read":
            raise appindex._Unavailable
        yield from scan_replies(requests)

    monkeypatch.setattr(idx, "_scan_replies", interrupted)
    assert idx.sync(10) and not idx._whole
    idx.stop()
    with closing(sqlite3.connect(world.where / "index.db")) as db:
        pending, = db.execute("SELECT rowid FROM files WHERE status='pending'").fetchone()

    again = world.index()
    purge = again._purge
    removed = []

    def track(ids, deadline):
        removed.extend(ids)
        purge(ids, deadline)

    monkeypatch.setattr(again, "_purge", track)
    again.start()
    assert again.sync(10) and again._whole
    assert pending not in removed
    assert "pending.txt" in search(world, again, "qresumemarker")[1]
    assert "already.txt" in search(world, again, "qalreadyindexed")[1]


def test_an_unchanged_restart_keeps_the_index_however_long_a_recheck_would_take(world, monkeypatch):
    for i in range(10):
        world.file(f"Documents/a{i}.txt", "zqkvkept")
    idx = world.built()
    idx.stop()
    before = (world.where / "index.db").stat().st_ino
    allows = appindex._Policy.allows

    def slow(self, *a, **kw):
        time.sleep(0.15)
        return allows(self, *a, **kw)
    monkeypatch.setattr(appindex._Policy, "allows", slow)
    again = world.index()
    again.purge_s = 1                 # a recheck of all of it would not fit
    again.start()
    assert again.sync(60)
    monkeypatch.setattr(appindex._Policy, "allows", allows)
    assert (world.where / "index.db").stat().st_ino == before
    ok, text = search(world, again, "zqkvkept")
    assert ok and "a0.txt" in text and "Still building" not in text


def test_lists_that_cannot_judge_never_look_like_no_files(world, monkeypatch):
    world.file("Documents/a.txt", "zqkvstill")
    idx = world.built()
    refused = lambda ignore, cwd: (lambda path: appindex.exclusions.Verdict(False, "registry"))
    monkeypatch.setattr(appindex.exclusions, "checker", refused, raising=False)
    ok, text = search(world, idx, "zqkvstill")
    assert not ok and "No file" not in text
    assert idx.sync(60)
    assert world.on_disk("zqkvstill"), "one bad moment emptied the index"


@pytest.mark.skipif(os.getuid() == 0, reason="root reads everything")
def test_a_folder_that_cannot_be_read_does_not_stop_the_search(world):
    world.file("Documents/a.txt", "zqkvopen")
    world.file("Documents/shut/b.txt", "zqkvshut")
    shut = world.home / "Documents/shut"
    shut.chmod(0)
    try:
        idx = world.built()
        ok, text = search(world, idx, "zqkvopen")
        assert ok and "a.txt" in text and "could not be listed" in text
    finally:
        shut.chmod(0o700)


def test_an_absurd_date_does_not_stop_the_index(world):
    p = world.file("Documents/a.txt", "zqkvdated")
    os.utime(p, ns=(0, 9 * 10**18))
    q = world.file("Documents/b.txt", "zqkvdated")
    try:
        os.utime(q, ns=(0, 10**19))
    except (OSError, OverflowError):
        pass                          # this filesystem cannot hold it
    idx = world.built()
    ok, text = search(world, idx, "zqkvdated")
    assert ok and "a.txt" in text and "b.txt" in text


def test_a_folder_that_grows_while_listed_repeats_and_skips_nothing(world):
    for i in range(700):
        world.file(f"Downloads/f{i:04}.txt")
    root, page = world.home.resolve(), {}
    first = appindex._reply(root, {"op": "list", "dir": "Downloads", "start": 0}, page)
    appindex._reply(root, {"op": "list", "dir": "", "start": 0}, page)
    world.file("Downloads/a-new.txt")
    rest = appindex._reply(root, {"op": "list", "dir": "Downloads", "start": 500}, page)
    names = [row[0] for row in first["entries"] + rest["entries"]]
    assert names == [f"f{i:04}.txt" for i in range(700)]
    gone = appindex._reply(root, {"op": "list", "dir": "Nowhere", "start": 0}, page)
    assert gone["error"] == "gone"


def test_a_dash_between_words_does_not_hide_a_file(world):
    world.file("Documents/a.txt", "the zqkvbudget for 2026")
    idx = world.built()
    ok, text = search(world, idx, "zqkvbudget - 2026")
    assert ok and "a.txt" in text


def test_look_in_transits_parents_with_string_subclass_verdicts(world, monkeypatch):
    class Place(str):
        pass

    judge = appindex._judge

    def wrapped(*args):
        check = judge(*args)
        return lambda kind, paths: Place(check(kind, paths))

    monkeypatch.setattr(appindex, "_judge", wrapped)
    world.choose(lookIn=["~/Documents/lab/inside"])
    world.file("Documents/lab/inside/report.txt", "zqkvallowed")
    world.file("Documents/lab/outside.txt", "zqkvoutside")
    idx = world.built()
    assert "report.txt" in search(world, idx, "zqkvallowed")[1]
    assert not world.on_disk("zqkvoutside")


def test_empty_folders_are_searchable_even_with_no_regular_files(world):
    (world.home / "Documents" / "Trips" / "2026").mkdir(parents=True)
    idx = world.built()
    assert idx._total == 0
    ok, text = search(world, idx, "Trips")
    assert ok and "~/Documents/Trips/" in text


@pytest.mark.parametrize("refuse", [False, True])
def test_empty_is_never_complete_and_still_scans(world, refuse):
    p = world.file("Documents/a.txt", "zqkvempty")
    idx = world.built()
    assert world.on_disk("zqkvempty")
    if refuse:
        world.shared("~")
    else:
        p.unlink()
        for name in ("Documents", "Pictures", "Projects"):
            (world.home / name).rmdir()
    assert idx.sync(10)
    assert not world.on_disk("zqkvempty") and not idx._whole
    expected = ("Can't search now: the index holds no files: the folders it may look in "
                "hold none, or its rules leave them all out.")
    assert search(world, idx, "absent") == (False, expected)
    assert "holds no files" in status(idx)["text"]
    assert 590 < idx._next - time.time() <= 600


def test_long_build_does_not_defer_deletion(world, monkeypatch):
    p = world.file("Documents/old.txt", "zqkvlongbuild")
    idx = world.index()
    clock = appindex.CLOCK
    offset = [0]
    monkeypatch.setattr(appindex, "CLOCK", lambda: clock() + offset[0])
    scan = idx._scan

    def slow(*args):
        scan(*args)
        offset[0] += 900

    monkeypatch.setattr(idx, "_scan", slow)
    idx.start()
    assert idx.sync(10) and world.on_disk("zqkvlongbuild")
    assert idx._next == pytest.approx(idx._updated + 600, abs=1)
    p.unlink()
    idx._updated = time.time() - 119
    search(world, idx, "absent")
    assert world.on_disk("zqkvlongbuild")
    idx._updated -= 3
    search(world, idx, "absent")
    assert ih.wait_for(lambda: not world.on_disk("zqkvlongbuild"), 5)


def test_saved_answers_are_provisional_until_walk_finishes(world, monkeypatch):
    import threading
    p = world.file("Documents/old.txt", "zqkvwhileoff")
    world.file("Documents/kept.txt", "qkvavailable")
    world.built().stop()
    p.unlink()
    assert world.on_disk("zqkvwhileoff")
    idx = world.index()
    entered, resume = threading.Event(), threading.Event()
    scan = idx._scan

    def paused(*args):
        entered.set()
        resume.wait(10)
        scan(*args)

    monkeypatch.setattr(idx, "_scan", paused)
    idx.start()
    try:
        assert entered.wait(5)
        warning = "Still checking for files that changed while Agent Voice was off; it can miss files."
        assert status(idx)["label"] == "Still building"
        assert status(idx)["text"].startswith(warning)
        ok, text = search(world, idx, "qkvavailable")
        assert ok and text.startswith(warning) and "kept.txt" in text
        assert search(world, idx, "missing") == (True, warning)
    finally:
        resume.set()
    assert idx.sync(10) and idx._whole and not world.on_disk("zqkvwhileoff")


def test_limit_edit_does_not_scan_or_recheck(world, monkeypatch):
    world.file("Documents/a.txt", "zqkvlimit")
    idx = world.built()
    original = idx._policy()
    calls = []
    monkeypatch.setattr(idx, "_scan", lambda *args: calls.append(args))
    world.choose(limit=3)
    assert idx._policy().key != original.key
    import threading
    done = threading.Event()
    idx._jobs.put(("poll", done))
    assert done.wait(5) and not calls and world.on_disk("zqkvlimit")


@pytest.mark.parametrize("entry", ["~/documents/secret", "~/alias", "above"])
def test_never_additions_before_helper_without_full_judging(world, monkeypatch, entry):
    world.file("Documents/Secret/a.txt", "zqkvfastgone")
    world.file("Documents/stay.txt", "zqkvfaststay")
    (world.home / "alias").symlink_to(world.home / "Documents/Secret")
    world.built().stop()
    assert world.on_disk("zqkvfastgone")
    world.shared(str(world.home.parent) if entry == "above" else entry)
    calls = []
    allows = appindex._Policy.allows

    def count(self, path, *a, **kw):
        calls.append(path)
        return allows(self, path, *a, **kw)

    monkeypatch.setattr(appindex._Policy, "allows", count)
    world.built(lambda *a: ["/bin/false"])
    assert not world.on_disk("zqkvfastgone")
    assert bool(world.on_disk("zqkvfaststay")) == (entry != "above")
    assert all(p == world.home for p in calls)


def reload_index(monkeypatch):
    with monkeypatch.context() as patch:
        patch.setattr(appindex.appservices, "register", lambda *a: None)
        patch.setattr(appindex.apptools, "register", lambda *a: None)
        return runpy.run_path(appindex.__file__)


def test_rules_update_is_applied_before_the_helper_is_needed(world, monkeypatch):
    for i in range(60):
        world.file(f"Documents/{i}.txt", f"zqkvbatch{i}word")
    world.built().stop()
    assert world.on_disk("zqkvbatch0word")
    source = world.w.tmp / "changed.py"
    source.write_text("# new built-in exclusions")
    monkeypatch.setattr(apprules, "__file__", str(source))
    loaded = reload_index(monkeypatch)
    monkeypatch.setattr(appindex, "_SOURCES", loaded["_SOURCES"])
    monkeypatch.setattr(appindex._Policy, "allows",
                        lambda self, path, *a, **kw: path == world.home)
    world.built(lambda *a: ["/bin/false"])
    assert not world.on_disk("zqkvbatch")


def test_recheck_timeout_drops_even_allowed_rows_before_helper(world):
    world.file("Documents/stays.txt", "zqkvdeadline")
    world.built().stop()
    world.choose(lookIn=["~/Documents"])
    idx = world.index(lambda *a: ["/bin/false"])
    assert idx.recheck_s == 45 and world.on_disk("zqkvdeadline")
    idx.recheck_s = 0
    idx.start()
    assert idx.sync(10) and not world.on_disk("zqkvdeadline")


@pytest.mark.skipif(os.getuid() == 0, reason="root bypasses directory permissions")
def test_unsearchable_folder_warning_survives_next_scan_start(world, monkeypatch):
    world.file("Documents/open.txt", "zqkvopen")
    folder = world.file("Documents/shut/hidden.txt", "zqkvshut").parent
    folder.chmod(0o400)
    try:
        idx = world.built()
        assert "Some folders could not be listed." in status(idx)["problem"]
        warnings = []
        scan = idx._scan

        def record(*args):
            warnings.append(status(idx)["problem"])
            scan(*args)

        monkeypatch.setattr(idx, "_scan", record)
    finally:
        folder.chmod(0o700)
    assert idx.sync(10) and warnings == ["Some folders could not be listed."]
    assert not status(idx)["problem"] and world.on_disk("zqkvshut")


def test_replacing_the_helper_between_directory_pages_does_not_skip_a_file(world, monkeypatch):
    for n in range(501):
        world.file(f"Documents/file{n:03}.bin")
    idx = world.index()
    monkeypatch.setattr(appindex, "MAX_ENTRIES", 504)
    pages = {}
    replaced = False

    def replies(requests):
        nonlocal replaced
        for req in requests:
            if not replaced and req["op"] == "list" and req["start"]:
                (world.home / "Documents/file000.bin").unlink()
                pages.clear()
                replaced = True
            yield appindex._validate(req, appindex._reply(world.home, req, pages))

    monkeypatch.setattr(idx, "_ask_many", replies)
    idx.start()
    assert idx.sync(15) and replaced and idx._whole
    assert "file500.bin" in search(world, idx, "file500")[1]


def test_too_many_entries_turns_search_off_and_backs_off(world, monkeypatch):
    monkeypatch.setattr(appindex, "MAX_ENTRIES", 4)
    world.file("Documents/old.txt", "saved reply")
    idx = world.built()
    assert "old.txt" in search(world, idx, "old")[1]
    world.file("Documents/extra.txt")
    now = time.time()
    monkeypatch.setattr(time, "time", lambda: now)
    scans, off = [], []
    scan = appindex.Index._scan

    def counted(self, policy):
        scans.append(now)
        off.append(bool(self._limit_until))
        scan(self, policy)

    monkeypatch.setattr(appindex.Index, "_scan", counted)
    assert idx.sync(10)
    problem = status(idx)["problem"]
    assert "more than 2,000,000 files and folders" in problem
    assert "choos" in problem.lower() and "fewer folders" in problem
    assert not status(idx)["busy"] and not idx._whole
    assert "Looking" not in status(idx)["text"]
    assert idx._next == now + 3600

    now += 121
    assert search(world, idx, "old") == (False, "Can't search now: " + problem)
    idx.changed("file-agent")
    assert idx.sync(10) and len(scans) == 1
    idx.stop()
    idx = world.index()
    idx.start()
    assert idx.sync(10) and len(scans) == 1
    assert search(world, idx, "old")[0] is False

    now += 3600
    idx.changed("file-agent")
    assert idx.sync(10) and len(scans) == 2
    assert status(idx)["problem"] == problem

    assert idx.act("index.rebuild", "file-agent", None)[0]
    assert idx.sync(10) and len(scans) == 3
    assert status(idx)["problem"] == problem

    # Change the entry count as well: the walk counts entries before judging them.
    (world.home / "Documents/extra.txt").unlink()
    world.shared("~/Documents/extra.txt")
    assert idx.sync(10) and len(scans) == 4
    assert idx._whole and not status(idx)["problem"]
    # Only the hourly try is made with search still off: other folders start afresh.
    assert off == [False, True, False, False]
    assert "old.txt" in search(world, idx, "old")[1]


def test_walk_stores_early_batches_and_skips_binary_reads(world, monkeypatch):
    import threading
    for n in range(220):
        world.file(f"Documents/file{n:03}.bin", "zqkvunsupported")
    for n in range(3):
        world.file(f"Projects/dir{n}/note.txt", "zqkvwritten")
    idx = world.index()
    calls, requests = [], []
    entered, resume = threading.Event(), threading.Event()
    original = idx._ask_many
    allows = appindex._Policy.allows

    def count(self, path, *args, **kw):
        if path.name == "note.txt":
            calls.append(path)
        return allows(self, path, *args, **kw)

    def batches(reqs):
        requests.append(reqs)
        if any(r.get("dir", "").startswith("Projects/dir") for r in reqs):
            entered.set()
            resume.wait(10)
        yield from original(reqs)

    monkeypatch.setattr(appindex._Policy, "allows", count)
    monkeypatch.setattr(idx, "_ask_many", batches)
    idx.start()
    try:
        assert entered.wait(5)
        progress = status(idx)["text"]
        assert progress.startswith("Looking for files: ") and "files: 0 found" not in progress
        ok, text = search(world, idx, "file001")
        assert ok and text.startswith(progress) and "file001.bin" in text
    finally:
        resume.set()
    assert ih.wait_for(lambda: idx._whole, 5)
    assert len(calls) == 6
    assert all(not r.get("path", "").endswith(".bin") for batch in requests for r in batch)
    assert {batch[0]["op"] for batch in requests if len(batch) > 1} == {"read", "list"}
    assert world.on_disk("zqkvwritten") and not world.on_disk("zqkvunsupported")


def test_text_progress_counts_only_committed_batches_of_at_most_fifty(world, monkeypatch):
    from contextlib import closing
    import sqlite3

    for n in range(51):
        world.file(f"Documents/file{n:03}.txt", f"qbatchword{n:03}")
    idx = world.index()
    scan_replies = idx._scan_replies
    observed = []

    def observe(requests):
        for reply in scan_replies(requests):
            if requests[0]["op"] == "read":
                idx._report()
                with closing(sqlite3.connect(world.where / "index.db")) as db:
                    count, = db.execute("SELECT count(*) FROM body").fetchone()
                reported = json.loads((world.where / "status.json").read_text())["done"]
                observed.append((reported, count))
            yield reply

    monkeypatch.setattr(idx, "_scan_replies", observe)
    idx.start()
    assert idx.sync(15) and idx._whole
    assert observed == [(0, 0)] * 50 + [(50, 50)]
    assert idx._done == 51


def test_text_refused_after_read_is_never_stored(world, monkeypatch):
    world.file("Documents/a.txt", "zqkvafterread")
    idx = world.index()
    original = idx._ask_many
    allows = appindex._Policy.allows
    received = []

    def intercept(reqs):
        for reply in original(reqs):
            if reply.get("text"):
                received.append(reply["path"])
            yield reply

    def deny(self, path, kind="list", walk=False):
        if received and kind == "search":
            return False
        return allows(self, path, kind, walk)

    monkeypatch.setattr(idx, "_ask_many", intercept)
    monkeypatch.setattr(appindex._Policy, "allows", deny)
    idx.start()
    assert idx.sync(10) and received and not world.on_disk("zqkvafterread")


def test_removing_never_only_walks(world, monkeypatch):
    world.file("Documents/stays.txt", "qkvretained")
    world.file("Projects/new.txt", "zqkvnewlyallowed")
    world.shared("~/Projects")
    idx = world.built()
    assert world.on_disk("qkvretained") and not world.on_disk("zqkvnewlyallowed")
    allows = appindex._Policy.allows
    visits = []

    def count(self, path, *args, **kw):
        if path.name == "stays.txt":
            visits.append(path)
        return allows(self, path, *args, **kw)

    monkeypatch.setattr(appindex._Policy, "allows", count)
    world.shared()
    assert idx.sync(10) and len(visits) == 1
    assert world.on_disk("qkvretained") and world.on_disk("zqkvnewlyallowed")


def test_ignore_stamp_and_each_source_change_membership(world, monkeypatch):
    from pathlib import Path
    idx = world.index()
    original = idx._policy()
    ignore = Path(original.groups[0][0]["ignoreFile"])
    st = ignore.stat()
    os.utime(ignore, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000_000))
    changed = idx._policy()
    assert changed.key == original.key and changed.membership != original.membership
    import permission_hook
    for module in (appindex.exclusions, apprules, permission_hook):
        with monkeypatch.context() as patch:
            source = world.w.tmp / "new.py"
            source.write_text("# changed rules")
            patch.setattr(module, "__file__", str(source))
            assert idx._policy().membership == changed.membership
            loaded = reload_index(monkeypatch)
            assert loaded["_Policy"](world.home).membership != changed.membership


def test_policy_reused_for_half_second(world, monkeypatch):
    idx = world.index()
    policy = idx._policy()
    idx._beat = time.time()
    refreshed = []
    monkeypatch.setattr(policy, "refresh", lambda: refreshed.append(True))
    monkeypatch.setattr(appindex, "CLOCK", lambda: policy.read_at + 0.5)
    assert idx._batch(policy) is policy and not refreshed
    monkeypatch.setattr(appindex, "CLOCK", lambda: policy.read_at + 0.51)
    assert idx._batch(policy) is not policy


def test_legacy_digest_is_rechecked_and_replaced_by_json(world):
    import sqlite3
    world.file("Documents/a.txt", "zqkvlegacy")
    world.built().stop()
    assert world.on_disk("zqkvlegacy")
    db = sqlite3.connect(world.where / "index.db")
    try:
        with db:
            db.execute("ALTER TABLE meta ADD COLUMN seconds REAL")
            db.execute("UPDATE meta SET key='legacy',seconds=900")
    finally:
        db.close()
    world.choose(depth="names")
    world.built(lambda *a: ["/bin/false"]).stop()
    assert not world.on_disk("zqkvlegacy")
    db = sqlite3.connect(world.where / "index.db")
    try:
        assert "seconds" not in {r[1] for r in db.execute("PRAGMA table_info(meta)")}
        assert json.loads(db.execute("SELECT key FROM meta").fetchone()[0])["names"]
    finally:
        db.close()


def test_a_new_never_touch_entry_rewrites_the_text_index_once(world, monkeypatch):
    for i in range(130):
        world.file(f"Documents/gone/f{i}.txt", f"zqkvgone{i}")
    world.file("Documents/kept.txt", "zqkvkept")
    idx = world.built()
    merges, real = [], appindex._merge
    monkeypatch.setattr(appindex, "_merge", lambda *a: (merges.append(1), real(*a)))
    world.shared("~/Documents/gone")
    assert ih.wait_for(lambda: not world.on_disk("zqkvgone"), 60, idx)
    assert idx.sync(60) and world.on_disk("zqkvkept")
    assert len(merges) <= 2, "a large home cannot afford one for every 50 files"


def test_expanding_look_in_keeps_existing_text(world):
    world.choose(lookIn=["~/Documents"])
    world.file("Documents/a.txt", "qexpandmarker")
    world.file("Projects/b.txt", "qexpandnew")
    world.built().stop()
    world.choose(lookIn=["~/Documents", "~/Projects"])
    idx = world.index(lambda *a: ["/bin/false"])
    idx.recheck_s = 0
    idx.start()
    assert idx.sync(10) and world.on_disk("qexpandmarker")


def test_brief_bad_settings_keep_key(world):
    world.file("Documents/a.txt", "qbriefmarker")
    idx = world.built()
    key = idx._key
    h.write(world.w, neverTouch="broken")
    assert idx.sync(10) and idx._key == key
    world.shared()
    idx.recheck_s = 0
    assert idx.sync(10) and world.on_disk("qbriefmarker")


@pytest.mark.parametrize("rule", ["too-slow", "error", "account-registry", "ignore-file",
                                  apprules.SLOW, "the rules could not be checked today"])
def test_uncertain_path_retries_then_leaves_out_subtree(world, monkeypatch, rule):
    bad = world.file("Documents/doubt/file.txt", "qdoubtmarker").parent
    world.file("Documents/good.txt", "qgoodmarker")
    idx = world.built()
    if rule in (apprules.SLOW, "the rules could not be checked today"):
        original = appindex._judge

        def judge(*args):
            check = original(*args)
            return lambda kind, paths: rule if paths == [str(bad)] else check(kind, paths)
        monkeypatch.setattr(appindex, "_judge", judge)
    else:
        original = appindex._checker

        def checker(*args):
            check = original(*args)
            return lambda p: appindex.exclusions.Verdict(False, rule) if p == str(bad) else check(p)
        monkeypatch.setattr(appindex, "_checker", checker)
    for ok, text in (search(world, idx, "doubt"),
                     idx.folder_list(world.call(), {"path": "~/Documents"})):
        assert "doubt" not in text and "could not be checked" in text
    assert idx.sync(10) and not idx._whole and world.on_disk("qdoubtmarker")
    assert idx.sync(10) and idx._whole and not world.on_disk("qdoubtmarker")
    assert "Some files could not be checked and are left out." in status(idx)["problem"]
    assert "good.txt" in search(world, idx, "qgoodmarker")[1]


def test_unlistable_root(world, monkeypatch):
    idx = world.index()
    monkeypatch.setattr(idx, "_ask_many", lambda reqs: iter([
        dict(dir="", entries=[], more=False, error="unavailable")]))
    idx.start()
    assert idx.sync(10)
    ok, text = search(world, idx, "absent")
    assert not ok and "could not" in text and "hold none" not in text


@pytest.mark.parametrize("failure", ["exit", "raise", "hang", "garbage", "list", "alone", "all", "stop"])
def test_one_broken_request(world, failure):
    import sys
    log = world.w.tmp / "requests"
    code = f"""
import ctypes, os, sys, time
ctypes.CDLL(None).prctl(4, 0)  # PR_SET_DUMPABLE: a red run dumps no core
sys.path.insert(0, {os.path.dirname(appindex.__file__)!r})
import appindex as a
reply = a._reply
def intercept(root, req, page):
    name = req.get('path', req.get('dir'))
    if req['op'] != 'line':
        with open({str(log)!r}, 'a') as f:
            print(name, file=f)
    if (name == {('Documents/bad' if failure == 'list' else 'Documents/bad.txt')!r}
            or ({failure!r} == 'all' and req['op'] == 'read')):
        if {failure!r} in ('hang', 'stop'): time.sleep(30)
        if {failure!r} == 'garbage': return {{}}
        if {failure!r} == 'raise': raise RuntimeError  # through the helper's own ending
        os._exit(1)  # dies at once, with no interpreter shutdown around the read
    return reply(root, req, page)
a._reply = intercept
a._helper(a.Path(sys.argv[1]))
"""
    def launch(root, where):
        return [sys.executable, "-B", "-c", code, str(root)]

    bad = world.file("Documents/bad.txt", "qbadmarker")
    if failure != "alone":
        world.file("Documents/aaa.txt", "qfirstmarker")
        world.file("Documents/bad/child.txt")
        world.file("Documents/zzz.txt", "qlastmarker")
    idx = world.index(launch)
    # Long enough that a healthy file on a loaded machine never times out: only the
    # hung one (30 s) may.
    idx.reply_s = 10
    idx.start()
    if failure == "stop":
        assert ih.wait_for(lambda: log.exists() and "bad.txt" in log.read_text(), 5)
        idx.stop()
        assert world.built()._whole and world.on_disk("qbadmarker")
        return
    assert idx.sync(60)
    if failure == "all":
        assert idx._whole and idx._skipped == 4
        return
    if failure == "list":
        assert idx._whole and "could not be listed" in status(idx)["problem"]
        assert "zzz.txt" in search(world, idx, "qlastmarker")[1]
        return
    if failure != "alone":
        assert "zzz.txt" in search(world, idx, "qlastmarker")[1]
        assert log.read_text().splitlines().count("Documents/aaa.txt") == 1
    assert "1 file skipped" in status(idx)["text"]
    assert "bad.txt" in search(world, idx, "bad")[1] and not world.on_disk("qbadmarker")
    idx.stop()
    attempts = log.read_text().count("bad.txt")
    again = world.built(launch)
    assert log.read_text().count("bad.txt") == attempts
    assert "1 file skipped" in status(again)["text"]
    again.stop()
    if failure == "alone":
        healthy = world.built()
        assert not world.on_disk("qbadmarker")
        assert healthy.act("index.rebuild", "file-agent", None)[0]
        assert healthy.sync(10) and world.on_disk("qbadmarker")
        return
    bad.write_text("qchangedmarker")
    assert world.built()._whole and world.on_disk("qchangedmarker")


@pytest.mark.parametrize("way", ["error", "exit", "stdout-gone", "empty-request"])
def test_helper_leaves_without_abort_while_stdin_is_still_read(world, way):
    """The listen thread is inside a read of stdin, which stays open. A normal
    interpreter exit around that read is SIGABRT and a core dump.
    Mutation: take the os._exit out of the end of appindex._helper."""
    code = f"""
import ctypes, sys
ctypes.CDLL(None).prctl(4, 0)  # PR_SET_DUMPABLE: a red run dumps no core
sys.path.insert(0, {os.path.dirname(appindex.__file__)!r})
import appindex as a
def reply(root, req, page):
    if {way!r} == 'error': raise RuntimeError('zqkvboom')
    if {way!r} == 'exit': sys.exit(1)
    return {{}}
a._reply = reply
a._helper(a.Path(sys.argv[1]))
"""
    p = subprocess.Popen([sys.executable, "-B", "-c", code, str(world.home)],
                         stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE, bufsize=0)
    try:
        if way == "stdout-gone":
            p.stdout.close()
        p.stdin.write(appindex._frame({} if way == "empty-request" else {"op": "read"}))
        assert p.wait(timeout=10) == (0 if way == "empty-request" else 1)
        if way != "stdout-gone":
            assert p.stdout.read() == b""
        err = p.stderr.read()
        assert b"Fatal Python error" not in err
        expected = {"error": b"RuntimeError: zqkvboom", "exit": b"SystemExit",
                    "stdout-gone": b"BrokenPipeError"}.get(way)
        assert expected in err if expected else not err
    finally:
        p.kill()
        p.wait()
        for pipe in (p.stdin, p.stdout, p.stderr):
            pipe.close()


def test_repeated_uncertainty_after_read_purges_pending_name(world, monkeypatch):
    path = world.file("Documents/qlatename.txt", "qlatebody")
    world.file("Documents/kept.txt", "qkeptmarker")
    original = appindex._judge
    attempts = []

    def judge(*args):
        check = original(*args)

        def decide(kind, paths):
            if kind == "search" and paths == [str(path)]:
                attempts.append(True)
                if len(attempts) % 2 == 0:
                    return apprules.SLOW
            return check(kind, paths)
        return decide

    monkeypatch.setattr(appindex, "_judge", judge)
    idx = world.built()
    assert not idx._whole and not world.on_disk("qlatebody")
    assert idx.sync(10) and idx._whole and not world.on_disk("qlatename")
    assert "qlatename" not in search(world, idx, "qlatename")[1]


def failing_reads(idx, monkeypatch, failures):
    """Fail at the second file (or the first if alone), then follow the script."""
    exchange = idx._exchange
    events = []

    def intercept(requests, until=None):
        req = requests[0]
        if req["op"] == "read" and events and len(requests) == 1:
            events.append(("isolated", req["path"], idx.helper_pid))
        if req["op"] == "read" and failures:
            offset = int(len(requests) > 1)
            replies = exchange(requests[:offset]) if offset else []
            events.append(("read", requests[offset]["path"], len(requests)))
            failures.pop(0)
            idx._close_helper()
            raise appindex._Unavailable(replies)
        if events and req["op"] == "list" and not req["dir"]:
            events.append(("probe", idx.helper_pid))
            if failures and failures[0] == "probe":
                failures.pop(0)
                raise appindex._Unavailable([])
        return exchange(requests, until)

    monkeypatch.setattr(idx, "_exchange", intercept)
    return events


@pytest.mark.parametrize("script", ["read probe", "read read probe", "read", "read read"])
def test_probe_after_each_failure(world, monkeypatch, script):
    for i in range(30):
        world.file(f"Documents/{i:02}.txt", f"qprobe{i:02}")
    idx = world.index()
    events = failing_reads(idx, monkeypatch, script.split())
    idx.start()
    assert idx.sync(10)
    expected = [("read", "Documents/01.txt", 30), ("probe", None)]
    if script != "read probe":
        expected.append(("isolated", "Documents/01.txt", None))
    if script.startswith("read read"):
        expected += [("read", "Documents/01.txt", 1), ("probe", None)]
    assert events == expected
    if script.endswith("probe"):
        import contextlib
        import sqlite3
        assert not idx._whole and not idx._skipped
        with contextlib.closing(sqlite3.connect(world.where / "index.db")) as db:
            assert not db.execute("SELECT 1 FROM files WHERE status='skipped'").fetchone()
        assert idx.sync(10)
    assert idx._whole and idx._skipped == int(script == "read read")
    assert "29.txt" in search(world, idx, "qprobe29")[1]
    assert ("01.txt" in search(world, idx, "qprobe01")[1]) == (script != "read read")


def test_two_bad_files_alone(world, monkeypatch):
    for name in ("a", "b"):
        world.file(f"Documents/{name}.txt")
    idx = world.index()
    exchange = idx._exchange

    def fail(requests, until=None):
        if requests[0]["op"] == "read":
            idx._close_helper()
            raise appindex._Unavailable([])
        return exchange(requests, until)

    monkeypatch.setattr(idx, "_exchange", fail)
    idx.start()
    assert idx.sync(10) and idx._whole and idx._skipped == 2
    assert "2 files skipped" in search(world, idx, "absent")[1]


def test_skipped_warning_on_restart(world, monkeypatch):
    world.file("Documents/a.txt")
    idx = world.index()
    failing_reads(idx, monkeypatch, ["read", "read"])
    idx.start()
    assert idx.sync(10)
    assert "1 file skipped" in search(world, idx, "absent")[1]
    idx.stop()
    again = world.index()
    scan = again._scan
    warnings = []

    def before_walk(policy):
        warnings.append(search(world, again, "absent")[1])
        scan(policy)

    monkeypatch.setattr(again, "_scan", before_walk)
    again.start()
    assert again.sync(10) and "1 file skipped" in warnings[0]
    assert "1 file skipped" in search(world, again, "absent")[1]


def test_daily_retry_limit(world, monkeypatch):
    world.file("Documents/a.txt")
    now = time.time()
    monkeypatch.setattr(time, "time", lambda: now)
    for expected, advance in [(2, 0), (0, 86399), (2, 1), (2, 86400), (0, 86400)]:
        now += advance
        idx = world.index()
        events = failing_reads(idx, monkeypatch, ["read", "read"])
        idx.start()
        assert idx.sync(10) and idx._skipped == 1
        idx.stop()
        assert sum(e[0] == "read" for e in events) == expected


def test_uncertain_paths_share_one_retry(world, monkeypatch):
    bad = {str(world.file(f"Documents/{n}.txt")) for n in range(8)}
    world.file("Documents/good.txt", "qstillgood")
    original = appindex._checker
    seen = []

    def checker(*args):
        check = original(*args)

        def decide(path):
            if path in bad:
                seen.append(path)
                return appindex.exclusions.Verdict(False, "error")
            return check(path)
        return decide

    monkeypatch.setattr(appindex, "_checker", checker)
    idx = world.built()
    assert not idx._whole and set(seen) == bad
    assert idx.sync(10) and idx._whole and idx._unchecked
    assert "good.txt" in search(world, idx, "qstillgood")[1]


def test_one_folder_that_kills_the_helper_is_left_out_and_search_stays_on(world):
    world.file("Documents/a.txt", "zqkvhealthy")
    world.file("Projects/odd/b.txt", "zqkvodd")
    helper = world.w.tmp / "dies_listing.py"
    helper.write_text(
        "import os, sys\n"
        f"sys.path.insert(0, {str(Path(appindex.__file__).parent)!r})\n"
        "import appindex\n"
        "from pathlib import Path\n"
        "real = appindex._reply\n"
        "def reply(root, req, page):\n"
        "    if req['op'] == 'list' and req['dir'] == 'Projects/odd': os._exit(1)\n"
        "    return real(root, req, page)\n"
        "appindex._reply = reply\n"
        "appindex._helper(Path(sys.argv[1]))\n")
    idx = world.built(lambda root, where: [sys.executable, str(helper), str(root)])
    ok, text = search(world, idx, "zqkvhealthy")
    assert ok and "a.txt" in text and "could not be listed" in text


# --- through the daemon's own answer, with the real tools ------------------------------------

def test_a_listed_place_is_in_no_answer_a_call_gets(world, monkeypatch):
    """apptools.answer to the index and back, with the real judge: by a word, a
    name, a link, a folder over it, and put on the list after it was indexed.
    Mutation: leave the shared list out in both apptools and appindex._sets."""
    from types import SimpleNamespace

    import apptools
    world.file("Documents/listed/zqkvsecretplan.txt", "zqkvinside words")
    world.file("Documents/open/plan.txt", "zqkvinside words")
    os.symlink(world.home / "Documents/listed", world.home / "Documents/open/way")
    idx = world.built()
    monkeypatch.setattr(apptools, "_load", lambda: None)
    for name, handle in (("index_search", idx.search), ("folder_list", idx.folder_list)):
        due, schema, _ = apptools._tools[name]
        monkeypatch.setitem(apptools._tools, name, (due, schema, handle))
    launch = SimpleNamespace(agent="file-agent", caller="=person", program="claude", turn=1,
                             fingerprint=h.fp(world.w, "file-agent"), take_lines=lambda n: n,
                             lines_left=lambda: 30)
    marks = SimpleNamespace(launch_for=lambda pid: launch)

    def call(tool, **args):
        return apptools.answer(tool, args, 1, marks)
    assert "zqkvsecretplan" in call("index_search", words="zqkvinside")[1]
    assert "listed/" in call("folder_list", path="~/Documents")[1]
    h.write(world.w, neverTouch=["~/Documents/listed"])       # nothing indexed again
    ok, text = call("index_search", words="zqkvinside")
    assert ok and "open/plan.txt" in text and "listed" not in text and "secret" not in text
    ok, text = call("folder_list", path="~/Documents")
    assert ok and "open/" in text and "listed" not in text
    gone = call("folder_list", path="~/Documents/nothing-there")
    for tool, args in (("index_search", {"words": "zqkvsecretplan"}),
                       ("index_search", {"words": "zqkvinside", "inside": "~/Documents/listed"}),
                       ("folder_list", {"path": "~/Documents/listed"}),
                       ("folder_list", {"path": "~/Documents/open/way"}),
                       ("folder_list", {"path": "~/Documents/open/../listed"}),
                       ("folder_list", {"path": str(world.home / "Documents/listed/")})):
        _, text = call(tool, **args)
        assert ".txt" not in text, (tool, args, text)
        if tool == "folder_list":
            assert text.replace(args["path"], "") == gone[1].replace("~/Documents/nothing-there", "")
    h.write(world.w, neverTouch="garbled")
    for tool, args in (("index_search", {"words": "zqkvinside"}), ("folder_list", {"path": "~/Documents"})):
        ok, text = call(tool, **args)
        assert ok is False and "plan" not in text and "listed" not in text
