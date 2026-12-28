"""Who reads a note (the Agents page build; PLAN contract, section 3).

A note is read by one agent (its folder), by every agent (communal/notes) or
by the ids on its own list (communal/shared-notes). Each way in is tried by a
reader and by an agent that is not one, and over a record that is missing,
damaged or unreadable. Agents go through the tools they have: crew_mcp.call,
as the server runs it, and the permission hook. Crashes are real ones: a
forked child that dies at the step named.
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import subprocess
import sys
import types
from pathlib import Path

import pytest

import agentfs
import audit
import crew_mcp
import notemoves
import notes
import paths
import permission_hook as hook
import rename_ids
import runtime
import transfer
from desktop_mcp import ToolError


#: What is behind the refusal of both tools by name.
pytestmark = pytest.mark.usefixtures("searches_judged")

ROOT = Path(__file__).resolve().parent.parent
ME = notes.PERSON
P = "mcp__agentvoice-crew__"
AGENTS = ("theo", "hazel", "sora")
SECRET = "the canary words"


def combine(target, into, names):
    """notemoves.combine, shown every note as it is now."""
    folder = notemoves._combine_folder(target, into, names) if len(names) > 1 else target
    meta = notes._load_meta(notes.notes_dir(folder)) or {}
    es = [meta.get(n) for n in names]
    return notemoves.combine(target, into, names, revs=[e["rev"] if e else 0 for e in es],
                             was=[notemoves._readers_in(folder, e) if e else [] for e in es])


def write_settings(**values):
    entry = {"id": runtime.PLUGIN_ID,
             "voiceAgents": [{"name": n, "id": n, "label": n.title(), "agent": "claude",
                              "level": "ask"} for n in AGENTS], **values}
    path = runtime.SHELL_JSON
    path.write_text(json.dumps({"bar": {"layout": {"right": [entry]}}}))
    st = path.stat()
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000))


@pytest.fixture(autouse=True)
def data(tmp_path, monkeypatch):
    d = tmp_path / "data"
    for mod in (paths, hook):
        monkeypatch.setattr(mod, "AGENTS_DIR", d / "agents")
        monkeypatch.setattr(mod, "COMMUNAL_DIR", d / "communal")
        monkeypatch.setattr(mod, "DATA_DIR", d)
    monkeypatch.setattr(runtime, "SHELL_JSON", tmp_path / "shell.json")
    write_settings()
    for t in ("main", *AGENTS):
        (d / "agents" / t).mkdir(parents=True)
    return d


def shared_dir() -> Path:
    return paths.COMMUNAL_DIR / "shared-notes"


def record() -> dict:
    return json.loads((shared_dir() / ".meta.json").read_text())["notes"]


def share(name="plan", readers=("theo",), text=SECRET, **kw):
    return notes.write("communal", name, text, reader=ME, readers=sorted(readers), **kw)


def readers_of(name="plan", home="communal"):
    return notes.read_note(home, name, reader=ME)["readers"]


def change(home, name, how, *ids, **kw):
    kw.setdefault("confirmed", True)
    return notes.set_readers(home, name, how, list(ids), actor=ME, **kw)


@pytest.fixture
def as_agent(monkeypatch):
    """Call a notes tool as an agent does, through crew_mcp.call."""
    def call(who, tool, **args):
        monkeypatch.setattr(sys, "argv", ["crew_mcp.py", "claude"] + ([who] if who != "main" else []))
        args.setdefault("scope", "communal")
        return crew_mcp.call(tool, args)
    return call


def hook_as(monkeypatch, who, tool, level="ask", **args):
    monkeypatch.setattr(sys, "argv", ["permission_hook.py", "claude", who])
    monkeypatch.setattr(hook, "_settings", lambda *a: (level, None))
    asked = []
    monkeypatch.setattr(hook, "_ask", lambda *a, **k: asked.append(k.get("note", "")) or ("asked", ""))
    args.setdefault("scope", "communal")
    got = hook.decide(P + tool, args)
    return got, asked


# --- the ways in, for a reader and for one that is not ------------------------------------

def test_a_reader_lists_reads_writes_and_appends(as_agent):
    share()
    assert "- plan (Plan)" in as_agent("theo", "notes_list")
    assert SECRET in as_agent("theo", "notes_read", name="plan")
    assert "rev 2" in as_agent("theo", "notes_append", name="plan", text="more")
    assert "rev 3" in as_agent("theo", "notes_write", name="plan", text="new", base=2)
    assert readers_of() == ["theo"] and record()["plan"]["author"] == "theo"


def test_to_any_other_agent_it_is_not_there(as_agent):
    share()
    notes.set_locked("communal", "plan", True, reader=ME)
    for who in ("sora", "hazel", "main"):
        listed = as_agent(who, "notes_list")
        assert "plan" not in listed and listed.startswith("0 of at most 200")
        with pytest.raises(ToolError) as real:
            as_agent(who, "notes_read", name="plan")
        with pytest.raises(ToolError) as none:
            as_agent(who, "notes_read", name="nope")
        assert str(real.value).replace("plan", "nope") == str(none.value)
        for tool, args in (("notes_append", {}), ("notes_write", {}), ("notes_write", {"base": 1})):
            with pytest.raises(ToolError) as e:
                as_agent(who, tool, name="plan", text="x", **args)
            # That the name is taken, and not its lock, rev, author or size.
            assert str(e.value) == "Not done: that name is taken; use another"
    assert readers_of() == ["theo"]
    refused = [json.loads(x) for x in audit.log_path().read_text().splitlines()
               if "note_refused" in x]
    assert {x["reason"] for x in refused} == {"not-reader"}


def test_an_every_agent_note_is_as_it_was(as_agent):
    as_agent("sora", "notes_write", name="rules", text="be kind")
    assert readers_of("rules") == "all" and not shared_dir().exists()
    for who in ("main", "theo", "hazel"):
        assert "be kind" in as_agent(who, "notes_read", name="rules")


def test_an_agent_never_reads_another_agents_own_note(as_agent):
    notes.write("theo", "diary", SECRET, reader=ME)
    assert SECRET in as_agent("theo", "notes_read", scope="mine", name="diary")
    for scope in ("mine", "communal"):
        with pytest.raises(ToolError, match="no note called diary"):
            as_agent("sora", "notes_read", scope=scope, name="diary")
    for call in (lambda: notes.read_note("theo", "diary", reader="sora"),
                 lambda: notes.list_notes("theo", reader="sora"),
                 lambda: notes.append("theo", "diary", "x", reader="sora", author="sora",
                                      allowed=lambda: True)):
        with pytest.raises(notes.NotesError):
            call()


def test_search_matches_and_counts_only_what_the_reader_reads(monkeypatch):
    share()
    notes.write("theo", "canary-care", "seed", reader=ME)
    notes.write("communal", "zoo", "a canary there", reader=ME)
    at = lambda who: [(h["home"], h["name"], h["in"]) for h in notes.search("CANARY", reader=who)["hits"]]
    assert at("theo") == [("theo", "canary-care", "name"), ("communal", "plan", "text"),
                          ("communal", "zoo", "text")]
    assert at("sora") == [("communal", "zoo", "text")]
    assert at(ME) == at("theo")
    monkeypatch.setattr(notes, "SEARCH_MAX", 1)
    assert notes.search("canary", reader="sora")["more"] is False
    assert notes.search("canary", reader=ME)["more"] is True


def test_the_prompts_index_names_only_what_the_agent_reads():
    share()
    notes.write("communal", "rules", "x", reader=ME)
    notes.write("theo", "diary", "x", reader=ME)
    assert notes.index_for("theo") == {"communal": ["plan", "rules"], "own": ["diary"]}
    assert notes.index_for("sora") == {"communal": ["rules"], "own": []}
    change("communal", "plan", "remove", "theo")
    assert notes.index_for("theo")["communal"] == ["rules"]
    with agentfs._locked():
        assert notes.index_for("theo") is None          # busy: the caller keeps what it had


def test_the_poll_keeps_the_index_it_had_while_the_notes_are_busy():
    src = (ROOT / "daemon" / "wake_listen.py").read_text()
    i = src.index("index = notes_store.index_for(fid)")
    assert "if index is None" in src[i:i + 120] and '.get("notes")' in src[i:i + 260]


@pytest.mark.parametrize("fn, args", [
    ("history", ("communal", "plan")), ("version_text", ("communal", "plan", "x")),
    ("restore", ("communal", "plan", "x")), ("set_locked", ("communal", "plan", False))])
def test_history_versions_restore_and_locks_are_the_persons_only(fn, args):
    share()
    with pytest.raises(notes.NotesError, match="only the person"):
        getattr(notes, fn)(*args, reader="theo")            # a reader of the note, too
    with pytest.raises(TypeError):
        getattr(notes, fn)(*args)
    names = {t["name"] for t in crew_mcp.TOOLS}
    assert names == {"notes_list", "notes_read", "notes_write", "notes_append"}


def test_forgetting_who_asks_is_an_error_everywhere():
    for call in (lambda: notes.list_notes("communal"), lambda: notes.read_note("communal", "x"),
                 lambda: notes.search("x"), lambda: notes.write("communal", "x", "y"),
                 lambda: notes.append("communal", "x", "y"), lambda: notes.is_locked("communal", "x"),
                 lambda: notes.write_refusal("communal", "x"),
                 lambda: notes.set_readers("communal", "x", "all")):
        with pytest.raises(TypeError):
            call()


@pytest.mark.parametrize("actor", ["you", "theo", "main", "PERSON", None, True])
def test_only_the_person_changes_readers(actor):
    share()
    with pytest.raises(notes.NotesError, match="only the person"):
        notes.set_readers("communal", "plan", "add", ["sora"], actor=actor, confirmed=True)
    with pytest.raises(notes.NotesError):
        notes.write("communal", "mine", "x", reader="theo", author="theo", allowed=lambda: True,
                    readers=["theo"])
    assert readers_of() == ["theo"]


def test_an_agent_cannot_write_as_the_person_or_as_another():
    share()
    for kw in ({"reader": ME, "author": "sora", "allowed": lambda: True},
               {"reader": "theo", "author": "sora", "allowed": lambda: True},
               {"reader": "sora", "author": "sora"}, {"reader": "you", "author": "you"}):
        with pytest.raises(notes.NotesError):
            notes.append("communal", "plan", "x", **kw)
    assert notes.read_note("communal", "plan", reader=ME)["rev"] == 1


@pytest.mark.parametrize("who", ["you", "communal"])
def test_an_agent_called_you_or_communal_is_never_the_person(who, as_agent):
    share(readers=["theo"])
    notes.write("communal", "rules", "x", reader=ME)
    for tool, args in (("notes_list", {}), ("notes_read", {"name": "rules"}),
                       ("notes_append", {"name": "rules", "text": "x"})):
        for scope in ("mine", "communal"):
            with pytest.raises(ToolError, match="no notes"):
                as_agent(who, tool, scope=scope, **args)
    assert notes.index_for(who) == {"communal": [], "own": []}
    assert not notes.may_read("communal", "rules", who)


# --- the hook ------------------------------------------------------------------------------

@pytest.mark.parametrize("tool", ["notes_write", "notes_append"])
@pytest.mark.parametrize("level", ["ask", "edits", "trusted"])
def test_a_non_reader_is_refused_with_no_card_and_a_reader_is_asked(tool, level, monkeypatch):
    share()
    notes.set_locked("communal", "plan", True, reader=ME)
    (got, why), asked = hook_as(monkeypatch, "sora", tool, level, name="plan", text="x")
    assert got == "deny" and asked == [] and "taken" in why and "lock" not in why
    (got, why), asked = hook_as(monkeypatch, "theo", tool, level, name="plan", text="x")
    assert got == "deny" and "locked by the person" in why
    notes.set_locked("communal", "plan", False, reader=ME)
    (got, _), asked = hook_as(monkeypatch, "theo", tool, level, name="plan", text="x")
    assert got == ("asked" if level == "ask" else "allow") and len(asked) == (level == "ask")


def test_the_hook_refuses_when_it_cannot_tell(monkeypatch):
    share()
    monkeypatch.setattr(notes, "HOOK_WAIT_S", 0.05)
    with agentfs._locked():
        (got, why), asked = hook_as(monkeypatch, "theo", "notes_append", name="plan", text="x")
    assert got == "deny" and asked == [] and "busy" in why
    monkeypatch.setattr(notes, "write_refusal", lambda *a, **k: 1 / 0)
    (got, _), asked = hook_as(monkeypatch, "theo", "notes_append", name="plan", text="x")
    assert got == "deny" and asked == []


@pytest.mark.parametrize("tool, field", [("Read", "file_path"), ("Grep", "path"), ("Glob", "path")])
def test_the_file_tools_do_not_open_a_shared_note_unasked(tool, field, monkeypatch):
    share()
    notes.write("communal", "rules", "x", reader=ME)
    monkeypatch.setattr(sys, "argv", ["permission_hook.py", "claude", "sora"])
    monkeypatch.setattr(hook, "_settings", lambda *a: ("edits", None))
    monkeypatch.setattr(hook, "_ask", lambda *a, **k: ("asked", k.get("note", "")))
    path = shared_dir() / "plan.md" if tool == "Read" else shared_dir()
    assert hook.decide(tool, {field: str(path), "pattern": "x"})[0] == "asked"
    assert hook._foreign(str(shared_dir() / "plan.md"))
    assert not hook._foreign(str(paths.COMMUNAL_DIR / "notes" / "rules.md"))
    assert hook.orders_write("Write", {"file_path": str(shared_dir() / "plan.md"), "content": "x"})
    assert hook.orders_write("Bash", {"command": f"cat {shared_dir()}/plan.md"})


@pytest.mark.parametrize("cmd", [
    "agentvoice notes lanes --json", "agentvoice notes history", "agentvoice notes search",
    "agentvoice notes readers communal plan add sora", "agentvoice notes --json readers a b all",
    "agentvoice agents notes communal list --json", "agentvoice agents notes theo show garden",
    "agentvoice agents notes --json theo history garden", "agentvoice agents -- notes theo list",
    "agentvoice agents preview hazel", "agentvoice agents prompt hazel --json",
    "agentvoice agents prompt --json hazel", "python3 daemon/agentfs.py notes hazel show x",
    "python3 -m agentfs preview hazel", "python3 daemon/notemoves.py lanes",
    "python3 -m notemoves lanes", "python3 -um daemon.notemoves search",
    "python3 daemon/crew_mcp.py claude hazel", "cd daemon; python3 -m crew_mcp claude hazel",
    "\"$PY\" 'daemon/crew_mcp.py' claude hazel", "$(command -v agentvoice) notes lanes",
    "python3 -c 'import notes; print(notes.list_notes(\"communal\", reader=notes.PERSON))'",
    "python3 -c 'from daemon.notes import PERSON'", "python3 -c 'import sys, notemoves'",
    "python3 -c 'import json as j, notes'"])
@pytest.mark.parametrize("level", ["ask", "edits", "trusted"])
def test_the_notes_commands_are_asked_at_every_level(cmd, level, monkeypatch):
    monkeypatch.setattr(hook, "_settings", lambda *a: (level, None))
    monkeypatch.setattr(hook, "granted", lambda *a: True)
    monkeypatch.setattr(hook, "_ask", lambda *a, **k: ("asked", k.get("session")))
    assert hook.decide("Bash", {"command": cmd}, "s" * 36) == ("asked", "")


@pytest.mark.parametrize("cmd", [
    "cat notes.txt", "git commit -m 'take notes'", "python3 -m pytest tests/test_notemoves.py",
    "agentvoice agents catalog sora", "agentvoice agents show sora", "python3 -c 'import notesapp'",
    "echo a prompt for agents", "npm run preview"])
def test_other_commands_are_not_taken_for_them(cmd):
    assert hook.orders_write("Bash", {"command": cmd}) == "", cmd


# --- a record missing, damaged, unreadable --------------------------------------------------

BROKEN = {
    "not json": lambda f: f.write_text("{nope"),
    "a list": lambda f: f.write_text("[]"),
    "no readers": lambda f: edit(f, lambda e: e.pop("readers")),
    "readers a word": lambda f: edit(f, lambda e: e.update(readers="theo")),
    "readers all": lambda f: edit(f, lambda e: e.update(readers="all")),
    "unsorted": lambda f: edit(f, lambda e: e.update(readers=["theo", "sora"])),
    "twice": lambda f: edit(f, lambda e: e.update(readers=["theo", "theo"])),
    "not an id": lambda f: edit(f, lambda e: e.update(readers=["../theo"])),
    "the person": lambda f: edit(f, lambda e: e.update(readers=["theo", "you"])),
    "too many": lambda f: edit(f, lambda e: e.update(readers=sorted({"theo"} | {f"a{i}" for i in range(33)}))),
    "a true stamp": lambda f: edit(f, lambda e: e.update(readers_at=True)),
    "another key": lambda f: edit(f, lambda e: e.update(more=1)),
    "a link": lambda f: (f.rename(f.with_name("real")), f.symlink_to("real")),
    "a folder": lambda f: (f.unlink(), f.mkdir()),
    "a pipe": lambda f: (f.unlink(), os.mkfifo(f)),
    "unreadable": lambda f: f.chmod(0),
    "too large": lambda f: f.write_text(f.read_text() + " " * agentfs.READ_CAP),
    "a duplicate key": lambda f: f.write_text(f.read_text().replace(
        '"readers": [', '"readers": [], "readers": [')),
}


def edit(f, fn):
    v = json.loads(f.read_text())
    fn(v["notes"]["plan"])
    f.write_text(json.dumps(v))


def closed(as_agent, *names):
    """No agent gets anything of these notes, by any way in."""
    for who in ("theo", "sora", "main"):
        assert not set(names) & set(notes.index_for(who)["communal"])
        assert notes.search("canary", reader=who)["hits"] == []
        for name in names:
            assert not notes.may_read("communal", name, who)
            assert f"- {name} " not in as_agent(who, "notes_list")
            with pytest.raises(ToolError, match="no note called"):
                as_agent(who, "notes_read", name=name)
            with pytest.raises(ToolError, match="taken"):
                as_agent(who, "notes_append", name=name, text="x")


@pytest.mark.parametrize("how", BROKEN)
def test_a_damaged_or_unreadable_record_is_nobody_but_the_person(how, as_agent):
    share()
    share("other", ["sora"])
    notes.write("communal", "rules", "be kind", reader=ME)
    if how == "unreadable" and os.geteuid() == 0:
        pytest.skip("root reads everything")
    f = shared_dir() / ".meta.json"
    BROKEN[how](f)
    was = f.lstat()
    closed(as_agent, "plan", "other")
    assert "be kind" in as_agent("sora", "notes_read", name="rules")
    got = {n["name"]: n for n in notes.list_notes("communal", reader=ME)["notes"]}
    assert got["plan"]["readers"] is None and got["plan"]["locked"] is True
    assert got["rules"]["readers"] == "all" and got["rules"]["locked"] is False
    assert notes.read_note("communal", "plan", reader=ME)["text"] == SECRET
    with pytest.raises(notes.NotesError) as e:
        change("communal", "plan", "add", "sora")
    assert e.value.code == "unreadable-record"
    assert (f.lstat().st_mtime_ns, f.lstat().st_ino) == (was.st_mtime_ns, was.st_ino)
    lane = notemoves.lanes(runtime.Config())["lanes"][-1]
    assert lane["locked_all"] is True and "shared notes" in lane["problem"]


@pytest.mark.parametrize("how", ["no record", "no entry"])
def test_a_missing_record_or_entry_is_nobody_until_the_person_chooses(how, as_agent):
    share()
    f = shared_dir() / ".meta.json"
    if how == "no record":
        f.unlink()
    else:
        f.write_text(json.dumps({"version": 1, "notes": {}}))
    assert notes.index_for("theo")["communal"] == []         # before anything reads the folder
    closed(as_agent, "plan")
    assert record()["plan"]["readers"] == [] and record()["plan"]["tainted"] is True
    with pytest.raises(notes.NotesError, match="web pages"):
        change("communal", "plan", "add", "theo", confirmed=False)
    change("communal", "plan", "add", "theo")
    assert SECRET in as_agent("theo", "notes_read", name="plan")


def test_a_broken_record_in_the_old_folders_means_what_it_did(as_agent):
    notes.write("communal", "rules", "x", reader=ME)
    (paths.COMMUNAL_DIR / "notes" / ".meta.json").write_text("nope")
    assert "x" in as_agent("sora", "notes_read", name="rules")
    n = notes.list_notes("communal", reader=ME)["notes"][0]
    assert n["readers"] == "all" and n["locked"] is True


def test_one_name_in_both_folders_is_nobodys(as_agent):
    share()
    d = paths.COMMUNAL_DIR / "notes"
    d.mkdir(exist_ok=True)
    (d / "plan.md").write_text(SECRET)
    closed(as_agent, "plan")
    rows = [n for n in notes.list_notes("communal", reader=ME)["notes"]]
    assert [r["readers"] for r in rows] == [None, None]
    assert {r["path"] for r in rows} == {str(d / "plan.md"), str(shared_dir() / "plan.md")}
    assert all("two communal notes" in r["problem"] for r in rows)
    for call in (lambda: change("communal", "plan", "all"),
                 lambda: notes.write("communal", "plan", "x", 1, reader=ME),
                 lambda: notemoves.move("communal", "plan", "sora")):
        with pytest.raises(notes.NotesError, match="two communal notes"):
            call()
    (d / "plan.md").unlink()
    assert SECRET in as_agent("theo", "notes_read", name="plan")


def test_a_link_or_a_pipe_in_the_other_folder_closes_the_name_too(as_agent):
    share()
    d = paths.COMMUNAL_DIR / "notes"
    d.mkdir(exist_ok=True)
    (d / "plan.md").symlink_to("nowhere")
    closed(as_agent, "plan")


def test_a_file_put_over_a_gone_note_does_not_take_its_readers(as_agent):
    share()
    (shared_dir() / "plan.md").unlink()
    notes.list_notes("communal", reader=ME)
    assert record()["plan"]["hash"] == "" and record()["plan"]["readers"] == ["theo"]
    (shared_dir() / "plan.md").write_text(SECRET)
    assert notes.index_for("theo")["communal"] == []
    closed(as_agent, "plan")
    # A live note edited by hand keeps them, as it keeps its lock.
    change("communal", "plan", "set", "sora")
    (shared_dir() / "plan.md").write_text("by hand")
    assert "by hand" in as_agent("sora", "notes_read", name="plan")


def test_a_reader_with_no_folder_reads_nothing_shared(as_agent):
    share(readers=["main", "theo"])
    (paths.AGENTS_DIR / "theo").rmdir()
    assert not notes.may_read("communal", "plan", "theo")
    assert notes.index_for("theo")["communal"] == []
    with pytest.raises(ToolError, match="no note called"):
        as_agent("theo", "notes_read", name="plan")
    (paths.AGENTS_DIR / "main").rmdir()
    assert notes.may_read("communal", "plan", "main")


# --- making notes ----------------------------------------------------------------------------

def test_an_agent_makes_an_every_agent_note_and_never_over_a_taken_name(as_agent):
    share()
    with pytest.raises(ToolError, match="taken"):
        as_agent("sora", "notes_write", name="plan", text="x")
    as_agent("sora", "notes_write", name="open", text="x")
    assert readers_of("open") == "all"


def test_a_note_an_agent_had_that_was_shared_is_not_started_again(as_agent, monkeypatch):
    as_agent("theo", "notes_write", scope="mine", name="projects", text="a")
    change("theo", "projects", "add", "sora")
    for tool in ("notes_write", "notes_append"):
        with pytest.raises(ToolError, match="projects is shared now: use scope communal"):
            as_agent("theo", tool, scope="mine", name="projects", text="b")
        (got, why), asked = hook_as(monkeypatch, "theo", tool, scope="mine", name="projects", text="b")
        assert got == "deny" and "shared now" in why and asked == []
    change("communal", "projects", "all")
    with pytest.raises(ToolError, match="shared now"):
        as_agent("theo", "notes_append", scope="mine", name="projects", text="b")
    # One that no longer reads it learns nothing, and may start its own.
    change("communal", "projects", "set", "sora")
    assert "Added" in as_agent("theo", "notes_append", scope="mine", name="projects", text="b")
    # And an agent with a note of the same name as one shared keeps its own.
    notes.write("sora", "todo", "own", reader=ME)
    notes.write("communal", "todo", "all", reader=ME)
    assert "own" in as_agent("sora", "notes_read", scope="mine", name="todo")
    assert "Added" in as_agent("hazel", "notes_append", scope="mine", name="todo", text="b")


def test_deny_quarantine_and_lock_still_hold_for_a_reader(as_agent):
    share()
    write_settings(crewQuarantine=["theo"])
    assert SECRET in as_agent("theo", "notes_read", name="plan")
    with pytest.raises(ToolError, match="quarantined"):
        as_agent("theo", "notes_append", name="plan", text="x")
    write_settings(voiceAgents=[{"name": "theo", "id": "theo", "agent": "claude", "notesWrite": "deny"}])
    with pytest.raises(ToolError, match="aren't allowed"):
        as_agent("theo", "notes_append", name="plan", text="x")
    write_settings()
    notes.set_locked("communal", "plan", True, reader=ME)
    with pytest.raises(ToolError, match="locked by the person"):
        as_agent("theo", "notes_append", name="plan", text="x")


def test_revs_go_on_across_the_two_folders(as_agent):
    as_agent("sora", "notes_write", name="n", text="1")
    as_agent("sora", "notes_append", name="n", text="2")            # rev 2
    change("communal", "n", "set", "theo")
    (shared_dir() / "n.md").unlink()
    notes.list_notes("communal", reader=ME)
    top = max(record()["n"]["rev"], json.loads(
        (paths.COMMUNAL_DIR / "notes/.meta.json").read_text())["notes"]["n"]["rev"])
    as_agent("sora", "notes_write", name="n", text="again")
    assert notes.read_note("communal", "n", reader=ME)["rev"] == top + 1


def test_two_hundred_is_for_both_folders_together(monkeypatch, as_agent):
    monkeypatch.setattr(notes, "FOLDER_MAX", 2)
    share("a")
    notes.write("communal", "b", "x", reader=ME)
    for readers in (["theo"], "all"):
        with pytest.raises(notes.NotesError) as e:
            notes.write("communal", "c", "x", reader=ME, readers=readers)
        assert e.value.code == "too-many"
    with pytest.raises(ToolError, match="already holds 2"):
        as_agent("sora", "notes_write", name="c", text="x")
    change("communal", "a", "all")                                 # no more of them


# --- changing who reads -----------------------------------------------------------------------

@pytest.mark.parametrize("how, ids, want", [
    ("add", ["sora"], ["sora", "theo"]), ("set", ["sora"], ["sora"]), ("remove", ["theo"], []),
    ("none", [], []), ("all", [], "all"), ("each", [], ["hazel", "main", "sora", "theo"])])
def test_every_change_from_an_agents_own_note(how, ids, want):
    notes.write("theo", "n", "x", reader=ME)
    notes.append("theo", "n", "y", reader=ME)
    got = change("theo", "n", how, *ids)
    assert (got["home"], got["was"], got["readers"], got["action"]) == \
        ("communal", ["theo"], want, "readers")
    assert readers_of("n") == want
    assert len(notes.history("communal", "n", reader=ME)) == 1      # its versions go with it
    assert not (paths.AGENTS_DIR / "theo/notes/n.md").exists()
    back = notemoves.undo(got["op"])
    assert (back["home"], back["readers"]) == ("theo", ["theo"])
    n = notes.read_note("theo", "n", reader=ME)
    assert n["text"] == "x\ny" and len(notes.history("theo", "n", reader=ME)) == 1


def test_no_change_is_no_operation():
    notes.write("theo", "n", "x", reader=ME)
    got = change("theo", "n", "set", "theo")
    assert (got["op"], got["home"], got["readers"]) == ("", "theo", ["theo"])
    assert notemoves.history() == []


def test_taking_one_agent_off_every_agent_leaves_the_others_and_no_newcomer(as_agent):
    write_settings(voiceAgents=[
        {"name": "theo", "id": "theo", "agent": "claude"},
        {"name": "hazel", "id": "hazel", "agent": "gemini", "enabled": False},
        {"name": "sora", "id": "sora", "agent": "claude"},
        {"name": "folderless", "id": "folderless", "agent": "claude"}])
    notes.write("communal", "rules", "x", reader=ME)
    got = change("communal", "rules", "remove", "sora", confirmed=False)
    assert got["readers"] == ["hazel", "main", "theo"] and got["left_out"] == ["folderless"]
    agentfs.create("newcomer")
    for who in ("sora", "newcomer"):
        with pytest.raises(ToolError, match="no note called"):
            as_agent(who, "notes_read", name="rules")
    assert notemoves.undo(got["op"])["readers"] == "all"


def test_an_approved_application_agent_with_notes_is_one_of_every_agent(monkeypatch):
    apps = [{"id": "filer", "label": "Filer", "agent": "claude", "kind": "app", "notes": "read"},
            {"id": "deaf", "label": "Deaf", "agent": "claude", "kind": "app", "notes": "none"}]
    monkeypatch.setattr(runtime.Config, "app_agents", lambda self: apps)
    real = runtime.Config.agent_by_id
    monkeypatch.setattr(runtime.Config, "agent_by_id", lambda self, i: next(
        (a for a in apps if a["id"] == i), None) or real(self, i))
    notes.write("communal", "rules", "x", reader=ME)
    assert change("communal", "rules", "each")["readers"] == ["filer", "hazel", "main", "sora", "theo"]
    assert notes.may_read("communal", "rules", "filer")
    monkeypatch.setattr(runtime.Config, "agent_by_id", real)       # approved no more
    assert not notes.may_read("communal", "rules", "filer")


@pytest.mark.parametrize("ids, code", [(["nobody"], "unknown-agent"), (["folderless"], "no-folder"),
                                       (["you"], "bad-readers"), (["communal"], "bad-readers"),
                                       ([], "bad-readers"), ("theo", "bad-readers")])
def test_only_agents_there_are_now_can_be_added(ids, code):
    write_settings(voiceAgents=[{"name": "theo", "id": "theo", "agent": "claude"},
                                {"name": "folderless", "id": "folderless", "agent": "claude"}])
    share()
    with pytest.raises(notes.NotesError) as e:
        notes.set_readers("communal", "plan", "add", ids, actor=ME, confirmed=True)
    assert e.value.code == code and readers_of() == ["theo"]


def test_settings_that_cannot_be_read_add_nobody():
    share()
    runtime.SHELL_JSON.write_text("{broken")
    with pytest.raises(notes.NotesError, match="settings cannot be read"):
        change("communal", "plan", "add", "sora")
    change("communal", "plan", "none")              # taking away needs no settings
    assert readers_of() == []


@pytest.mark.parametrize("setup, how, ids, why", [
    ({}, "all", [], ["every-agent"]),
    ({"tainted": True}, "add", ["sora"], ["web-text"]),
    ({"tainted": True}, "all", [], ["every-agent", "web-text"]),
    ({"quarantine": ["theo"]}, "add", ["sora"], ["quarantined"]),
    ({"quarantine": "junk"}, "add", ["sora"], ["quarantine-unreadable"]),
    ({}, "add", ["sora"], None), ({"tainted": True}, "none", [], None),
    ({"quarantine": ["theo"], "tainted": True}, "remove", ["theo"], None),
])
def test_what_is_asked_about(setup, how, ids, why):
    notes.write("theo", "n", "x", reader=ME, tainted=setup.get("tainted", False))
    if "quarantine" in setup:
        write_settings(crewQuarantine=setup["quarantine"])
    if why is None:
        change("theo", "n", how, *ids, confirmed=False)
        return
    with pytest.raises(notes.NotesError) as e:
        change("theo", "n", how, *ids, confirmed=False)
    assert e.value.code == "needs-confirm" and e.value.extra["why"] == why
    assert notes.read_note("theo", "n", reader=ME)["readers"] == ["theo"]
    change("theo", "n", how, *ids)


def test_a_change_is_for_the_note_that_was_shown():
    share()
    for kw in ({"was": ["sora"]}, {"was": "all"}, {"rev": 9}):
        with pytest.raises(notes.NotesError) as e:
            change("communal", "plan", "add", "sora", **kw)
        assert e.value.code == "changed" and e.value.extra == {"readers": ["theo"], "rev": 1}
    assert change("communal", "plan", "add", "sora", was=["theo"], rev=1)["readers"] == ["sora", "theo"]


def test_taint_and_lock_stay_with_the_text_through_every_change():
    notes.write("theo", "n", "x", reader=ME, tainted=True)
    notes.set_locked("theo", "n", True, reader=ME)
    home = "theo"
    for how, ids in (("add", ["sora"]), ("all", []), ("each", []), ("none", []), ("set", ["theo"])):
        change(home, "n", how, *ids)
        home = "communal"
        n = notes.read_note("communal", "n", reader=ME)
        assert n["tainted"] is True and n["locked"] is True and n["author"] == "you"


def test_a_name_in_the_way_is_said():
    notes.write("theo", "n", "x", reader=ME)
    for readers in (["sora"], "all"):
        notes.write("communal", "n", "other", reader=ME, readers=readers)
        with pytest.raises(notes.NotesError) as e:
            change("theo", "n", "add", "sora")
        assert e.value.code == "name-taken" and "n" in str(e.value)
        for f in (paths.COMMUNAL_DIR / "notes/n.md", shared_dir() / "n.md"):
            f.unlink(missing_ok=True)
        notes.list_notes("communal", reader=ME)


# --- move, copy, combine, undo -----------------------------------------------------------------

def test_a_move_or_copy_has_its_destinations_readers(as_agent):
    share()
    got = notemoves.copy("communal", "plan", "sora")
    assert got["from"] == "communal" and got["readers"] == ["sora"] and readers_of() == ["theo"]
    got = notemoves.move("communal", "plan", "hazel")
    assert notes.read_note("hazel", "plan", reader=ME)["readers"] == ["hazel"]
    with pytest.raises(ToolError):
        as_agent("theo", "notes_read", name="plan")
    assert record()["plan"]["readers"] == [] and record()["plan"]["hash"] == ""
    # Undone, it is read by who read it: the text is the same.
    assert notemoves.undo(got["op"])["readers"] == ["theo"]
    assert SECRET in as_agent("theo", "notes_read", name="plan")
    with pytest.raises(notes.NotesError, match="every agent"):
        notemoves.move("sora", "plan", "communal")
    with pytest.raises(notes.NotesError) as e:              # its name is taken there
        notemoves.move("sora", "plan", "communal", confirmed=True)
    assert e.value.code == "name-taken"
    with pytest.raises(notes.NotesError) as e:
        notemoves.move("sora", "plan", "hazel", rev=99)
    assert e.value.code == "changed"


def test_an_undone_move_does_not_show_what_was_written_since(as_agent):
    share()
    op = notemoves.move("communal", "plan", "hazel")["op"]
    as_agent("hazel", "notes_append", scope="mine", name="plan", text="private")
    with pytest.raises(notes.NotesError) as e:
        notemoves.undo(op)
    assert e.value.code == "changed"


def test_undo_of_taking_away_is_refused_once_the_text_moved_on(as_agent):
    share(readers=["sora", "theo"])
    op = change("communal", "plan", "remove", "sora")["op"]
    as_agent("theo", "notes_append", name="plan", text="about sora")
    with pytest.raises(notes.NotesError) as e:
        notemoves.undo(op)
    assert e.value.code == "changed" and readers_of() == ["theo"]
    # One that only takes away again is not tied to the text.
    op = change("communal", "plan", "add", "hazel")["op"]
    as_agent("theo", "notes_append", name="plan", text="more")
    assert notemoves.undo(op)["readers"] == ["theo"]


def test_undo_is_refused_when_the_readers_changed_since():
    share()
    op = change("communal", "plan", "add", "sora")["op"]
    change("communal", "plan", "add", "hazel")
    with pytest.raises(notes.NotesError, match="changed since"):
        notemoves.undo(op)
    op = change("communal", "plan", "all")["op"]
    change("communal", "plan", "set", "theo")
    with pytest.raises(notes.NotesError, match="changed since"):
        notemoves.undo(op)
    assert readers_of() == ["theo"]


def test_combine_needs_exactly_the_same_readers(as_agent):
    share("a", ["sora", "theo"], "first")
    share("b", ["sora", "theo"], "second")
    share("c", ["theo"])
    notes.write("communal", "d", "x", reader=ME)
    for other in ("c", "d"):
        for names in (["a", other], [other, "a"]):
            with pytest.raises(notes.NotesError) as e:
                combine("communal", names[0], names)
            assert e.value.code == "different-readers"
    with pytest.raises(notes.NotesError) as e:
        combine("communal", "d", ["a", "b"])
    assert e.value.code == "name-taken"
    got = combine("communal", "both", ["a", "b"])
    assert got["readers"] == ["sora", "theo"] and "second" in as_agent("sora", "notes_read", name="both")
    with pytest.raises(ToolError):
        as_agent("hazel", "notes_read", name="both")
    # Each one combined away comes back to who read it.
    gone = {g["name"]: g for g in notes.list_notes("communal", reader=ME)["gone"]}
    assert gone["b"]["readers"] == ["sora", "theo"]
    assert notes.restore("communal", "b", gone["b"]["latest"], reader=ME)["readers"] == ["sora", "theo"]


# --- earlier notes ------------------------------------------------------------------------------

def gone_twice():
    """`n` gone from both folders, each with a version of its own."""
    share("n", ["theo"], "listed one")
    notes.append("communal", "n", "listed two", reader=ME)
    (shared_dir() / "n.md").unlink()
    notes.write("communal", "n", "open one", reader=ME)
    notes.append("communal", "n", "open two", reader=ME)
    (paths.COMMUNAL_DIR / "notes/n.md").unlink()
    rows = notes.list_notes("communal", reader=ME)["gone"]
    return {json.dumps(g["readers"]): g for g in rows}


def test_a_version_comes_back_to_who_read_it():
    rows = gone_twice()
    assert set(rows) == {'"all"', '["theo"]'}
    listed, opened = rows['["theo"]'], rows['"all"']
    assert notes.version_text("communal", "n", listed["latest"], reader=ME) == "listed one"
    assert len(notes.history("communal", "n", reader=ME)) == 2
    with pytest.raises(notes.NotesError) as e:
        notes.restore("communal", "n", listed["latest"], reader=ME, was="all")
    assert e.value.code == "changed" and e.value.extra["readers"] == ["theo"]
    assert notes.restore("communal", "n", listed["latest"], reader=ME, was=["theo"])["readers"] == ["theo"]
    with pytest.raises(notes.NotesError) as e:              # the other's, while this one lives
        notes.restore("communal", "n", opened["latest"], notes.read_note(
            "communal", "n", reader=ME)["rev"], reader=ME)
    assert e.value.code == "name-taken"
    assert [v["version"] for v in notes.history("communal", "n", reader=ME)] == [listed["latest"]]


def test_a_version_whose_tombstone_was_pruned_comes_back_to_nobody():
    share("n", ["theo"])
    notes.append("communal", "n", "x", reader=ME)
    (shared_dir() / "n.md").unlink()
    v = notes.list_notes("communal", reader=ME)["gone"][0]["latest"]
    (shared_dir() / ".meta.json").write_text(json.dumps({"version": 1, "notes": {}}))
    assert notes.restore("communal", "n", v, reader=ME)["readers"] == []


def test_a_save_is_for_the_readers_that_were_shown():
    share()
    change("communal", "plan", "add", "sora")
    with pytest.raises(notes.NotesError) as e:
        notes.write("communal", "plan", "private", 1, reader=ME, was=["theo"])
    assert e.value.code == "changed" and e.value.extra["readers"] == ["sora", "theo"]
    assert notes.write("communal", "plan", "ok", 1, reader=ME, was=["sora", "theo"])["rev"] == 2
    with pytest.raises(notes.NotesError, match="notes readers"):
        notes.write("communal", "plan", "x", 2, reader=ME, readers="all")


# --- an agent goes, or its id is used again -----------------------------------------------------

def entry_of(agent):
    """Its settings entry, as write_settings puts it there."""
    return json.dumps({"name": agent, "id": agent, "label": agent.title(), "agent": "claude",
                       "level": "ask"})


ENTRY = entry_of("theo")


def test_a_removed_agent_leaves_every_list_and_a_new_one_with_its_id_gets_nothing(as_agent):
    share(readers=["sora", "theo"])
    share("old", ["theo"])
    (shared_dir() / "old.md").unlink()
    notes.list_notes("communal", reader=ME)
    agentfs.trash("theo", ENTRY)
    assert all("theo" not in e["readers"] for e in record().values())
    agentfs.create("theo")
    with pytest.raises(ToolError, match="no note called"):
        as_agent("theo", "notes_read", name="plan")
    assert SECRET in as_agent("sora", "notes_read", name="plan")


@pytest.mark.parametrize("make", [
    lambda: agentfs.create("ghost"),
    lambda: agentfs.duplicate_folder("sora", "ghost"),
    lambda: agentfs.migrate(runtime.Config()),
    lambda: agentfs.write("ghost", "role.md", "x"),
    lambda: notes.folder("ghost"),
    lambda: notes.write("ghost", "n", "x", reader=ME),
    lambda: agentfs.main(["skills-folder", "ghost"]),
], ids=["create", "duplicate", "migrate", "write", "notes folder", "note", "skills folder"])
def test_every_way_a_folder_is_made_clears_the_id_first(make, as_agent):
    """An id left on a list by a crash, or a hand edit, with no folder."""
    share()
    write_settings(voiceAgents=[{"name": "ghost", "id": "ghost", "agent": "claude"}])
    v = json.loads((shared_dir() / ".meta.json").read_text())
    v["notes"]["plan"]["readers"] = ["ghost", "theo"]
    (shared_dir() / ".meta.json").write_text(json.dumps(v))
    assert not notes.may_read("communal", "plan", "ghost")
    make()
    assert (paths.AGENTS_DIR / "ghost").is_dir()
    assert readers_of() == ["theo"]
    with pytest.raises(ToolError, match="no note called"):
        as_agent("ghost", "notes_read", name="plan")


def test_restore_gives_the_places_back_unless_the_note_changed(as_agent):
    for n in ("same", "written", "reshared"):
        share(n, ["sora", "theo"])
    name = agentfs.trash("theo", ENTRY)
    as_agent("sora", "notes_append", name="written", text="about theo")
    change("communal", "reshared", "add", "hazel")
    assert SECRET not in (paths.AGENTS_DIR / ".trash" / f"{name}.readers.json").read_text()
    agentfs.restore(name)
    assert readers_of("same") == ["sora", "theo"]
    assert readers_of("written") == ["sora"] and readers_of("reshared") == ["hazel", "sora"]
    assert not list((paths.AGENTS_DIR / ".trash").glob("*.json"))


@pytest.mark.parametrize("sidecar", ["{", "[1, null, {}]", '[{"name": []}]', '[{"name": "plan"}]', None])
def test_a_restore_with_no_good_list_gives_nothing_back(sidecar):
    share()
    name = agentfs.trash("theo", ENTRY)
    f = paths.AGENTS_DIR / ".trash" / f"{name}.readers.json"
    f.unlink() if sidecar is None else f.write_text(sidecar)
    said: list = []
    agentfs.restore(name, said)
    assert readers_of() == []
    if sidecar and "plan" not in sidecar:      # damaged: said, and kept
        assert "cannot be read" in said[0] and f.exists()


def test_a_damaged_record_is_put_back_when_the_agent_stays(monkeypatch):
    share()
    f = shared_dir() / ".meta.json"
    f.write_text("{damaged")
    with monkeypatch.context() as m:
        fails(m, lambda a, b: ".trash" in b)
        with pytest.raises(OSError):
            agentfs.trash("theo", ENTRY)
    assert f.read_text() == "{damaged"
    runtime.SHELL_JSON.write_text("{broken")
    with pytest.raises(agentfs.AgentFsError, match="whether it is the same agent"):
        agentfs.create("cad")
    assert f.read_text() == "{damaged"


def test_a_damaged_list_of_voice_agents_makes_nobody_an_application_agent():
    share()
    hand("plan", "ghost", "theo")
    write_settings(appAgentApprovals=[{"id": "ghost", "at": 1}], voiceAgents={"ghost": 1})
    agentfs.create("ghost")
    assert "ghost" not in record()["plan"]["readers"]


def test_only_what_can_be_undone_holds_an_id():
    share("a", ["theo"])
    op = change("communal", "a", "add", "sora")["op"]
    assert "sora" in transfer.named_ids()
    notemoves.undo(op)
    assert "sora" not in transfer.named_ids()


def test_an_undo_that_is_lost_is_said(monkeypatch):
    share()
    change("communal", "plan", "add", "sora")
    change("communal", "plan", "remove", "sora")
    real = agentfs._atomic_write
    with monkeypatch.context() as m:
        fails(m, lambda a, b: a.endswith("agents/sora"))
        m.setattr(transfer, "put_back", lambda journal: [p for p, _ in journal])
        with pytest.raises(agentfs.AgentFsError, match="no longer be undone"):
            agentfs.trash("sora", entry_of("sora"))


@pytest.mark.parametrize("rg", [True, False])
def test_a_search_over_the_shared_notes_asks_whatever_its_filters(monkeypatch, tmp_path, rg):
    """And a search of the communal folder is as before while there is none."""
    if not rg:
        monkeypatch.setattr(hook.subprocess, "run", lambda *a, **k: (_ for _ in ()).throw(
            FileNotFoundError("rg")))
    notes.write("communal", "all", "for everyone", reader=ME)
    where = lambda p, **k: hook._search_would_read({"pattern": "x", "path": str(p), **k})
    assert where(paths.COMMUNAL_DIR) == []
    share()
    for p in (paths.COMMUNAL_DIR, shared_dir()):
        for k in ({}, {"glob": "*.none,*.md"}, {"glob": "*.none *.md"}, {"glob": "none"}):
            assert where(p, **k), (p, k)
    assert where(paths.COMMUNAL_DIR / "notes") == []


@pytest.mark.parametrize("cmd", [
    "agentvoice agents skills-folder ghost", "python3 daemon/agentfs.py skills-folder ghost",
    "agentvoice agents 2>&1 skills-folder ghost", "agentvoice agents ensure-communal",
    "agentvoice notes lanes", "agentvoice 2>&1 notes search", "python3 daemon/crew_mcp.py claude theo",
    "python3 -c 'from daemon import (notes)'", "python3 -c 'import sys , notes, agentfs'",
    "python3 -m notemoves lanes", "agentvoice agents preview theo",
    # Silent for a while in a merge with dev's shell reader.
    "ln -s ~/x/daemon/notemoves.py /tmp/z.py; python3 /tmp/z.py move a n b",
    "ln -s ~/x/daemon/crew_mcp.py /tmp/z.py; python3 /tmp/z.py claude hazel",
    "shopt -s expand_aliases\nalias z='cd daemon && python3 notemoves.py'\nz readers communal n all",
    "agentvoice notes -- lanes", "agentvoice notes -- history", "python3 daemon/notemoves.py -- lanes",
    "bash -c 'agentvoice 2>/dev/null agents notes hazel show n'",
    "eval 'agentvoice 2>/dev/null agents notes hazel show n'",
    "ln -s ~/x/daemon/agentfs.py /tmp/z.py; python3 /tmp/z.py ensure-communal"])
def test_no_shell_command_reads_or_changes_who_reads_as_the_person(cmd):
    assert hook.orders_write("Bash", {"command": cmd})


def test_undo_that_takes_a_note_from_others_is_not_held_up_by_who_is_gone(monkeypatch):
    with_ghost()
    share("list", ["ghost", "theo"])
    every = change("communal", "list", "all", confirmed=True)["op"]
    notes.write("ghost", "own", "x", reader=ME)
    op = change("ghost", "own", "add", "theo", confirmed=True)["op"]
    write_settings()
    got = notemoves.undo(every)
    assert readers_of("list") == ["theo"] and got["left_out"] == ["ghost"]
    assert notemoves.undo(op) and readers_of("own", "ghost") == ["ghost"]


def test_a_quarantined_agents_text_asks_in_two_steps_as_in_one():
    notes.write("theo", "n", "x", reader="theo", author="theo", allowed=lambda: True)
    write_settings(crewQuarantine=["theo"])
    change("theo", "n", "none", confirmed=False)
    for how in (("add", "sora"), ("all",)):
        with pytest.raises(notes.NotesError) as e:
            change("communal", "n", *how, confirmed=False)
        assert e.value.code == "needs-confirm" and "quarantined" in e.value.extra["why"]
    assert change("communal", "n", "add", "sora", confirmed=True)


@pytest.mark.parametrize("how", ["none", "each"])
def test_a_list_chosen_again_is_a_choice(how):
    """The agent that read it is in the trash, so the list was so already."""
    share(readers=["hazel", "main", "sora", "theo"])
    if how == "none":
        change("communal", "plan", "set", "theo")
    name = agentfs.trash("theo", ENTRY)
    write_settings(voiceAgents=[{"name": n, "id": n, "agent": "claude"} for n in ("sora", "hazel")])
    got = change("communal", "plan", how)
    assert got["op"] == ""
    said: list = []
    agentfs.restore(name, said)
    assert "theo" not in readers_of() and "plan" in said[0]


def by(agent, name, text, base=None):
    notes.write("communal", name, text, base, reader=agent, author=agent, allowed=lambda: True)


def raw_reads_in(m, agent, *words):
    """The files holding any of these words that its own file tools, below
    Trusted, open with no card."""
    m.setattr(sys, "argv", ["permission_hook.py", "claude", "" if agent == "main" else agent])
    return [str(p) for p in paths.DATA_DIR.rglob("*.md")
           if any(w in p.read_text() for w in words) and not hook._foreign(str(p))]


@pytest.mark.parametrize("combined", [True, False])
def test_a_note_made_again_never_brings_its_earlier_text_to_a_new_reader(combined, monkeypatch):
    """hazel's words, from before the note was deleted and made again for theo."""
    share("p", ["hazel"], text="mine")
    by("hazel", "p", "HAZELS WORDS", 1)
    notes.write("communal", "p", "mine again", 2, reader=ME)
    (shared_dir() / "p.md").unlink()
    notes.list_notes("communal", reader=ME)
    share("p", ["theo"], text="for theo")
    note = "p"
    if combined:
        share("k", ["theo"], text="k")
        combine("communal", "k", ["k", "p"])
        assert not any("HAZELS" in p.read_text() for p in (shared_dir() / ".history/k").iterdir())
        assert record()["k"]["writers"] == ["hazel"]
        note = "k"
    notemoves.move("communal", note, "theo", confirmed=True)
    with monkeypatch.context() as m:
        assert raw_reads_in(m, "theo", "HAZELS WORDS") == []
        assert raw_reads_in(m, "theo", "for theo")


def test_a_passage_taken_out_does_not_come_with_a_copy(monkeypatch):
    share("p", ["theo"], text="keep CLEANED")
    notes.write("communal", "p", "keep", 1, reader=ME)
    share("k", ["theo"], text="k")
    combine("communal", "k", ["k", "p"])
    notemoves.copy("communal", "k", "sora", confirmed=True)
    notes.write("theo", "q", "CLEANED too", reader=ME)
    notes.write("theo", "q", "keep", 1, reader=ME)
    notemoves.copy("theo", "q", "sora", confirmed=True)
    with monkeypatch.context() as m:
        assert raw_reads_in(m, "sora", "CLEANED") == [] and raw_reads_in(m, "sora", "keep")
        assert hook._search_would_read({"pattern": "x", "path": str(paths.AGENTS_DIR / "sora/notes")})


def test_a_combine_keeps_every_version_the_person_has():
    share("k", ["theo"], text="0")
    for rev in range(1, notes.HISTORY_KEEP + 1):
        notes.write("communal", "k", f"mine {rev}", rev, reader=ME)
    for n in "abc":
        share(n, ["hazel", "sora", "theo"], text=n)
        for rev, who in enumerate(("theo", "sora", "hazel"), 1):
            by(who, n, who, rev)
        change("communal", n, "set", "theo")
    old = notes.history("communal", "k", reader=ME)
    combine("communal", "k", ["k", *"abc"])
    now = notes.history("communal", "k", reader=ME)
    assert now[1:] == old and {v["who"] for v in now} == {"you"}
    assert record()["k"]["writers"] == ["hazel", "sora", "theo", notes.UNSURE]


def test_who_wrote_a_combined_note_goes_with_it():
    """Through a save, a move, a copy, a later combine and a new list; a
    record that lost it asks, and one that is damaged closes."""
    share("a", ["theo"], text="a")
    by("theo", "a", "theo's", 1)
    share("b", ["theo"], text="b")
    combine("communal", "a", ["a", "b"])
    rev = record()["a"]["rev"]
    notes.write("communal", "a", "rewritten", rev, reader=ME)
    change("communal", "a", "set", "sora", "theo")
    share("c", ["sora", "theo"], text="c")
    combine("communal", "c", ["c", "a"])
    assert record()["c"]["writers"] == ["theo"]
    notemoves.move("communal", "c", "hazel", confirmed=True)
    notemoves.copy("hazel", "c", "main", confirmed=True)
    meta = lambda t: json.loads((notes.notes_dir(t) / ".meta.json").read_text())
    assert meta("hazel")["notes"]["c"]["writers"] == meta("main")["notes"]["c"]["writers"] == ["theo"]
    write_settings(crewQuarantine=["theo"])
    ask = lambda: change("main", "c", "add", "sora", confirmed=False)
    with pytest.raises(notes.NotesError) as e:
        ask()
    assert e.value.extra["why"] == ["quarantined"]
    f, whole = notes.notes_dir("main") / ".meta.json", meta("main")
    del whole["notes"]["c"]["writers"]
    f.write_text(json.dumps(whole))
    with pytest.raises(notes.NotesError) as e:
        ask()
    assert e.value.extra["why"] == ["quarantined"]
    for bad in ("theo", [1], ["../x"], ["theo", "theo"], None):
        whole["notes"]["c"]["writers"] = bad
        f.write_text(json.dumps(whole))
        with pytest.raises(notes.NotesError) as e:
            ask()
        assert e.value.code == "unreadable-record"


def test_undo_of_a_reset_with_no_folder_there_leaves_nothing_in_the_trash():
    first = agentfs.reset_folder("theo", ENTRY)["trash"]
    import shutil
    shutil.rmtree(paths.AGENTS_DIR / "theo")
    agentfs.undo_reset(first)
    assert agentfs.trash_list() == [] and (paths.AGENTS_DIR / "theo").is_dir()


@pytest.mark.parametrize("how", ["appended", "combined", "combined after", "versions gone", "unlisted"])
def test_a_quarantined_agents_text_asks_whoever_wrote_last(how, monkeypatch):
    share("plan", ["sora", "theo"], text="mine")
    if how != "versions gone":
        by("theo", "plan", "theo's words", 1)
        by("sora", "plan", "sora's words", 2)
    note = "plan"
    if how.startswith("combined"):
        share("other", ["sora", "theo"], text="mine too")
        note = "new" if how == "combined after" else "other"
        combine("communal", note, ["other", "plan"])
    if how == "versions gone":
        monkeypatch.setattr(notes, "HISTORY_KEEP", 3)
        for rev in range(1, 5):
            notes.write("communal", "plan", f"mine {rev}", rev, reader=ME)
    if how == "unlisted":
        monkeypatch.setattr(notes, "_version_names", lambda *a: (_ for _ in ()).throw(
            notes.NotesError("cannot be read")))
    assert change("communal", note, "add", "main", confirmed=False)["op"]      # nobody is quarantined
    write_settings(crewQuarantine=["theo"])
    with pytest.raises(notes.NotesError) as e:
        change("communal", note, "add", "hazel", confirmed=False)
    assert e.value.extra["why"] == ["quarantined"]
    write_settings(crewQuarantine=["main"])
    if how in ("appended", "combined", "combined after"):
        assert change("communal", note, "add", "hazel", confirmed=False)["op"]


def test_a_record_that_stays_aside_is_named(monkeypatch):
    share()
    (shared_dir() / ".meta.json").write_text("{damaged")
    with monkeypatch.context() as m:
        fails(m, lambda a, b: ".trash" in b, lambda a, b: ".meta.json.bad-" in a)
        with pytest.raises(agentfs.AgentFsError) as e:
            agentfs.trash("theo", ENTRY)
    (bad,) = shared_dir().glob(".meta.json.bad-*")
    assert str(bad) in str(e.value) and bad.read_text() == "{damaged"


def test_the_settings_are_read_once_for_a_list(monkeypatch):
    for i in range(12):
        share(f"n{i}")
    asked = []
    real = notes._standing
    monkeypatch.setattr(notes, "_standing", lambda i: asked.append(i) or real(i))
    assert len(notes.list_notes("communal", reader="theo")["notes"]) == 12
    assert asked == ["theo"]


def test_a_record_that_cannot_even_be_opened_does_not_hold_an_agent(monkeypatch):
    share()
    f = shared_dir() / ".meta.json"
    f.chmod(0)
    try:
        name = agentfs.trash("theo", ENTRY)
        agentfs.restore(name)
    finally:
        for p in shared_dir().glob(".meta.json*"):
            p.chmod(0o600)


def test_a_note_saved_while_it_was_hidden_leaves_neither_text_unnamed(monkeypatch):
    notes.write("theo", "n", "first", reader=ME)
    d = notes.notes_dir("theo")
    real = transfer._rename

    def rename(a, src, b, dst):
        real(a, src, b, dst)
        if src == "n.md":
            (d / "n.md").write_text("saved by an editor")
            (d / dst).write_text("and changed")
    monkeypatch.setattr(transfer, "_rename", rename)
    with pytest.raises(notes.NotesError, match="its text is kept in") as e:
        notemoves.move("theo", "n", "sora", confirmed=True)
    assert (d / "n.md").read_text() == "saved by an editor"
    assert Path(str(e.value).split("kept in ")[1]).read_text() == "and changed"


def test_reset_leaves_an_agent_on_no_list_and_its_undo_puts_it_back():
    share(readers=["sora", "theo"])
    share("later", ["sora"])
    done = agentfs.reset_folder("theo", ENTRY)
    assert readers_of() == ["sora"]
    change("communal", "later", "add", "theo")              # shared with the new one
    agentfs.undo_reset(done["trash"])
    assert readers_of() == ["sora", "theo"] and readers_of("later") == ["sora"]


def test_a_duplicate_is_on_no_list():
    share()
    agentfs.duplicate_folder("theo", "theo-copy")
    assert readers_of() == ["theo"]


def test_an_unreadable_record_is_set_aside_when_an_agent_goes(as_agent):
    share()
    good = (shared_dir() / ".meta.json").read_text()
    (shared_dir() / ".meta.json").write_text(good + "x")
    agentfs.trash("theo", ENTRY)
    assert len(list(shared_dir().glob(".meta.json.bad-*"))) == 1
    agentfs.create("theo")
    closed(as_agent, "plan")


@pytest.mark.parametrize("broken", ["list", "journal"])
def test_a_removal_stops_when_the_id_cannot_be_taken_off(broken, monkeypatch):
    share()
    change("communal", "plan", "add", "sora")
    real = agentfs._atomic_write

    def full(path, data_, exclusive=False):
        if (path.parent == shared_dir()) if broken == "list" else ".transfers" in str(path.parent):
            raise OSError(28, "No space left on device")
        return real(path, data_, exclusive)
    monkeypatch.setattr(agentfs, "_atomic_write", full)
    for go in (lambda: agentfs.trash("theo", ENTRY), lambda: agentfs.reset_folder("theo", ENTRY)):
        with pytest.raises(agentfs.AgentFsError, match="nothing was changed"):
            go()
    assert (paths.AGENTS_DIR / "theo").is_dir() and agentfs.trash_list() == []


def test_a_removal_that_fails_later_gives_the_places_back(monkeypatch):
    share()
    real = os.rename
    monkeypatch.setattr(agentfs.os, "rename", lambda a, b, **k: (_ for _ in ()).throw(OSError(5, "io"))
                        if str(a).endswith("agents/theo") else real(a, b, **k))
    with pytest.raises(OSError):
        agentfs.trash("theo", ENTRY)
    assert readers_of() == ["theo"]


def test_no_undo_puts_a_note_or_a_place_on_a_new_agent_with_an_old_id():
    """Contract 7.3: the undo of a move out of a removed agent's folder put
    the note into the folder of the new agent with that id."""
    notes.write("theo", "diary", SECRET, reader=ME)
    moved = notemoves.move("theo", "diary", "sora")["op"]
    share("a", ["theo"])
    taken = change("communal", "a", "remove", "theo")["op"]
    notes.write("theo", "b", "x", reader=ME)
    shared = change("theo", "b", "all")["op"]
    agentfs.trash("theo", ENTRY)
    agentfs.create("theo")
    for op in (moved, taken, shared):
        with pytest.raises(agentfs.AgentFsError, match="removed since"):
            notemoves.undo(op)
    assert notes.list_notes("theo", reader=ME)["notes"] == []
    assert not any(h["undoable"] for h in notemoves.history())


# --- application agents: revoke and approval -----------------------------------------------------

def revoke(agent_id, setter=None, **values):
    write_settings(**values)

    def save(key, value):
        write_settings(**{**values, key: value})
        return ""
    out, err = io.StringIO(), io.StringIO()
    code = runtime._revoke_locked(agent_id, out, err, runtime.Config(), setter or save,
                                  lambda w: (print(w, file=err), 1)[1])
    return code, out.getvalue(), err.getvalue()


def hand(name, *ids):
    v = json.loads((shared_dir() / ".meta.json").read_text())
    v["notes"][name]["readers"] = sorted(ids)
    (shared_dir() / ".meta.json").write_text(json.dumps(v))


def test_a_revoke_takes_the_id_off_every_list_even_with_nothing_else_to_revoke(monkeypatch):
    share()
    hand("plan", "filer", "theo")
    monkeypatch.setattr(runtime, "_manifest_state", lambda i: "present")
    code, out, _ = revoke("filer")
    assert code == 0 and "nothing to revoke" in out and readers_of() == ["theo"]


def test_a_revoke_that_cannot_unshare_still_revokes_says_so_and_exits_1(monkeypatch):
    share()
    hand("plan", "filer", "theo")
    monkeypatch.setattr(notes, "forget_agent", lambda i: (_ for _ in ()).throw(notes.NotesError("full")))
    monkeypatch.setattr(runtime, "_still_there", lambda i: "")
    gone = []
    code, out, err = revoke("filer", lambda k, v: gone.append((k, v)) and "" or "",
                            appAgentApprovals=[{"id": "filer"}])
    assert code == 1 and gone == [("appAgentApprovals", [])]
    assert "revoked filer" in out and "still on the lists" in err


def test_an_id_on_a_list_is_a_leftover_no_application_agent_may_take():
    import appagents
    share()
    hand("plan", "filer", "theo")
    left = runtime.Config()._leftover_ids({"main", *AGENTS})
    assert left["notes"] == ["filer"] and left["why"] == "" and left["links"] == []
    assert runtime.Config()._leftover_ids({"main", *AGENTS, "filer"})["notes"] == []

    def problems(leftover):
        a = types.SimpleNamespace(ok=True, problems=[], manifest={
            "id": "filer", "wakePhrase": "filer", "job": "files", "displayName": "Filer"})
        try:
            appagents._claims(["filer"], {"filer": a}, [], {"leftover": leftover})
        except Exception:                       # noqa: BLE001 -- past the leftovers
            pass
        return a.problems
    assert problems(left) == [appagents.LEFTOVER_NOTES.format(id="filer")]
    assert "Communal page's Notes tab" in appagents.LEFTOVER_NOTES
    assert problems({**left, "notes": [], "links": ["filer"], "folders": ["filer"]}) == [
        appagents.LEFTOVER_LINKS.format(id="filer"), appagents.LEFTOVER_FOLDER.format(id="filer")]
    (shared_dir() / ".meta.json").write_text("{")
    assert "cannot be read" in runtime.Config()._leftover_ids({"main"})["why"]
    # The person's way out, for an id no agent has now.
    (shared_dir() / ".meta.json").unlink()
    notes.list_notes("communal", reader=ME)
    hand("plan", "filer")
    assert change("communal", "plan", "remove", "filer")["readers"] == []


# --- renaming an id --------------------------------------------------------------------------------

def test_a_note_named_like_the_id_keeps_its_entry():
    """Contract 7.2: the record's key was renamed, and with it went the
    note's lock and taint."""
    v = {"version": 1, "notes": {"theo": {"author": "theo", "locked": True}}}
    assert rename_ids.swap(v, {"theo": "ted"}) == {
        "version": 1, "notes": {"theo": {"author": "ted", "locked": True}}}


def run_rename(*pairs, monkeypatch):
    monkeypatch.setattr(rename_ids, "service_running", lambda: False)
    saved = {}
    monkeypatch.setattr(rename_ids, "save_setting", lambda k, v: saved.__setitem__(k, v))
    monkeypatch.setattr(rename_ids.apply, "__defaults__", (rename_ids.save_setting, None))
    return rename_ids.main([*pairs, "--apply"])


def test_a_renamed_id_takes_its_places_and_not_a_stale_ones(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.setattr(paths, "CONFIG_DIR", tmp_path / "config")
    share(readers=["sora", "theo"])
    share("stale", ["sora"])
    op = change("communal", "plan", "add", "hazel")["op"]
    hand("stale", "alba", "sora")
    assert run_rename("theo=alba", monkeypatch=monkeypatch) == 0
    assert record()["plan"]["readers"] == ["alba", "hazel", "sora"]
    assert record()["stale"]["readers"] == ["sora"]
    rec = transfer._finished(op)
    assert rec is not None and rec["was"] == ["alba", "sora"]


def test_a_rename_waits_for_a_change_that_cannot_be_settled(monkeypatch, capsys):
    share()
    crash(die_when(transfer, "_rename", lambda fa, a, fb, b: b.endswith("-gone.md"), "after"),
          lambda: change("communal", "plan", "all"))
    (shared_dir() / "plan.md").write_text("in the way")
    assert run_rename("theo=alba", monkeypatch=monkeypatch) == 1
    assert "did not finish" in capsys.readouterr().err
    assert (paths.AGENTS_DIR / "theo").is_dir()


# --- crashes ------------------------------------------------------------------------------------

REACHED = 77


def crash(at, fn, reached=True):
    """Run `fn` in a child that dies where `at` says; it must get there."""
    pid = os.fork()
    if pid == 0:                                    # pragma: no cover - the child
        code = 1
        try:
            at()
            fn()
            code = 0
        finally:
            os._exit(code)
    got = os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1])
    assert got == (REACHED if reached else 0)


def die_when(obj, attr, test, timing="before"):
    real = getattr(obj, attr)

    def wrapper(*a, **k):
        if timing == "before" and test(*a, **k):
            os._exit(REACHED)
        out = real(*a, **k)
        if timing == "after" and test(*a, **k):
            os._exit(REACHED)
        return out
    return lambda: setattr(obj, attr, wrapper)


STEPS = {
    "recorded": die_when(transfer, "_save", lambda rec: True, "after"),
    "staged": die_when(agentfs, "_write_beneath", lambda *a: True, "after"),
    "entered": die_when(notes, "_save_meta", lambda d, m: True, "after"),
    "hidden": die_when(transfer, "_rename", lambda fa, a, fb, b: b.endswith("-gone.md"), "after"),
    "published": die_when(transfer, "_rename", lambda fa, a, fb, b: a.endswith(".md")
                          and a.startswith(".t-") and "-gone" not in a, "after"),
    "finishing": die_when(notemoves, "_finish", lambda rec: True),
}


@pytest.mark.parametrize("step", STEPS)
@pytest.mark.parametrize("start, how, ids", [
    ("theo", "add", ["sora"]), ("theo", "all", []), ("all", "remove", ["sora"]),
    (["sora", "theo"], "all", []), (["sora", "theo"], "remove", ["sora"]),
    (["theo"], "add", ["sora"])])
def test_a_change_cut_short_is_settled_and_never_shows_more_than_either(step, start, how, ids, as_agent):
    if start == "theo":
        home, before = "theo", {"theo"}
        notes.write("theo", "plan", SECRET, reader=ME, tainted=True)
    else:
        home, before = "communal", {"main", *AGENTS} if start == "all" else set(start)
        notes.write("communal", "plan", SECRET, reader=ME, readers=start, tainted=True)
    # From one list to another only the entry changes: no file is moved.
    relist = isinstance(start, list) and how != "all"
    crash(STEPS[step], lambda: change(home, "plan", how, *ids),
          reached=not (relist and step in ("staged", "hidden", "published")))
    after = {"main", *AGENTS} if how == "all" else (before | set(ids) if how == "add"
                                                    else before - set(ids))

    def sees(who):
        return any(h["name"] == "plan" for h in notes.search("canary", reader=who)["hits"])
    # Before anything settles it, the index names it to nobody that would not
    # read it either way; and a read settles it one way or the other.
    unsettled = {w for w in ("main", *AGENTS) if "plan" in sum(notes.index_for(w).values(), [])}
    assert unsettled <= before | after
    seen = {w for w in ("main", *AGENTS) if sees(w)}
    assert seen in (before, after)
    assert transfer.pending() is False
    where = [h for h in ("theo", "communal") if any(
        n["name"] == "plan" for n in notes.list_notes(h, reader=ME)["notes"])]
    assert len(where) == 1
    n = notes.read_note(where[0], "plan", reader=ME)
    assert n["text"] == SECRET and n["tainted"] is True
    assert not [p for p in paths.DATA_DIR.rglob(".t-*")]


@pytest.mark.parametrize("what", ["create", "restore", "combine"])
def test_new_text_never_lands_under_an_old_notes_readers(what, as_agent):
    """The entry goes first: a crash between it and the text leaves a note
    with no text, never new text the old list reads."""
    if what == "combine":
        share("a", ["theo"], "one")
        share("b", ["theo"], "two")
        crash(die_when(agentfs, "_atomic_write", lambda p, d, **k: p.name == "a.md"),
              lambda: combine("communal", "a", ["a", "b"]))
        assert "one" in as_agent("theo", "notes_read", name="a")
        assert record()["a"]["rev"] == 1 and "two" in as_agent("theo", "notes_read", name="b")
        return
    share("n", ["theo"])
    notes.append("communal", "n", "x", reader=ME)
    (shared_dir() / "n.md").unlink()
    v = notes.list_notes("communal", reader=ME)["gone"][0]["latest"]
    seen = []
    real = agentfs._atomic_write

    def watch(p, d, exclusive=False):
        if p.name == "n.md":
            seen.append(record()["n"]["readers"])
        return real(p, d, exclusive)
    agentfs._atomic_write = watch
    try:
        if what == "create":
            share("n", ["sora"], "for sora only")
        else:
            notes.restore("communal", "n", v, reader=ME)
    finally:
        agentfs._atomic_write = real
    assert seen == [[]]         # nor an old version with new ones: read by nobody until it is there
    assert readers_of("n") == (["sora"] if what == "create" else ["theo"])
    (shared_dir() / "n.md").unlink()
    crash(die_when(agentfs, "_atomic_write", lambda p, d, **k: p.name == "n.md"),
          lambda: share("n", ["hazel"], "for hazel only"))
    notes.list_notes("communal", reader=ME)
    assert record()["n"]["hash"] == "" and not (shared_dir() / "n.md").exists()


def test_a_change_that_cannot_be_settled_hides_the_note_until_it_can(as_agent):
    share(readers=["sora", "theo"])
    crash(STEPS["hidden"], lambda: change("communal", "plan", "all"))
    (shared_dir() / "plan.md").write_text("in the way " + SECRET)
    assert transfer.recover()[0]["done"] == "stuck"
    assert transfer.recover() == []                         # said once
    closed(as_agent, "plan")
    assert notemoves.history()[0]["state"] == "stuck"
    with pytest.raises(notes.NotesError, match="unfinished change"):
        change("communal", "plan", "none")
    with pytest.raises(notes.NotesError, match="unfinished change"):
        notes.write("communal", "plan", "x", 1, reader=ME)
    (shared_dir() / "plan.md").unlink()                     # out of the way
    assert SECRET in as_agent("theo", "notes_read", name="plan")
    assert not transfer.pending()


def test_an_agent_that_goes_mid_change_is_not_brought_back_by_recovery():
    share(readers=["sora", "theo"])
    crash(STEPS["hidden"], lambda: change("communal", "plan", "all"))
    (shared_dir() / "plan.md").write_text("in the way")
    transfer.recover()
    agentfs.trash("theo", ENTRY)
    (shared_dir() / "plan.md").unlink()
    assert readers_of() == ["sora"]


def test_changes_that_touch_a_list_are_journaled_where_an_older_build_never_looks():
    share()
    change("communal", "plan", "add", "sora")
    change("communal", "plan", "all")
    d = paths.AGENTS_DIR
    assert not (d / ".transfers").exists() and len(list((d / ".transfers-shared").iterdir())) == 2
    notes.write("theo", "n", "x", reader=ME)
    change("theo", "n", "all")
    old = [json.loads(f.read_text()) for f in (d / ".transfers").iterdir()]
    assert [r["action"] for r in old] == ["move"]
    assert ".transfers-shared" not in agentfs.targets()
    assert hook.orders_write("Write", {"file_path": str(d / ".transfers-shared/x.open.json"),
                                       "content": "{}"})


def test_nothing_is_written_that_could_not_be_read_back(monkeypatch):
    long = [f"{'a' * 40}-{i:02d}" for i in range(32)]
    write_settings(voiceAgents=[{"name": "theo", "id": "theo", "agent": "claude"}])
    share("a", ["theo"], "x")
    v = json.loads((shared_dir() / ".meta.json").read_text())
    v["notes"]["a"]["readers"] = long
    names = [f"{'n' * 44}-{i:02d}" for i in range(18)]
    v["notes"] |= {n: {**v["notes"]["a"], "hash": notes._hash(b"x")} for n in names}
    for n in names:
        (shared_dir() / f"{n}.md").write_text("x")
    (shared_dir() / ".meta.json").write_text(json.dumps(v))
    before = (shared_dir() / ".meta.json").read_text()
    with pytest.raises(agentfs.AgentFsError, match="too much"):
        combine("communal", "a", ["a", *names])
    assert (shared_dir() / ".meta.json").read_text() == before and not transfer.pending()
    monkeypatch.setattr(agentfs, "READ_CAP", len(before) + 10)
    with pytest.raises(notes.NotesError) as e:
        share("another", ["theo"])
    assert e.value.code == "too-many" and not (shared_dir() / "another.md").exists()


def test_recovery_never_takes_readers_from_the_journal():
    share("a", ["theo"], "one")
    share("b", ["theo"], "two")
    crash(die_when(notemoves, "_finish", lambda rec: True),
          lambda: combine("communal", "a", ["a", "b"]))
    (shared_dir() / ".meta.json").unlink()
    assert "two" in notes.read_note("communal", "a", reader=ME)["text"]
    assert record()["a"]["readers"] == [] and record()["a"]["tainted"] is True
    assert not notes.may_read("communal", "a", "theo")


def test_a_journal_that_cannot_be_read_now_is_not_undone_later():
    share(readers=["theo"])
    op = change("communal", "plan", "remove", "theo")["op"]
    d = paths.AGENTS_DIR / ".transfers-shared"
    good = (d / f"{op}.json").read_text()
    (d / f"{op}.json").write_text("{")
    agentfs.trash("theo", ENTRY)
    agentfs.create("theo")
    assert (d / f"{op}.json.bad").exists() and not (d / f"{op}.json").exists()
    with pytest.raises(agentfs.AgentFsError):
        notemoves.undo(op)
    if os.geteuid() != 0:
        (d / f"{op}.json").write_text(good)
        d.chmod(0)
        try:
            with pytest.raises(agentfs.AgentFsError, match="nothing was changed"):
                agentfs.trash("theo", ENTRY)
        finally:
            d.chmod(0o700)
        assert (paths.AGENTS_DIR / "theo").is_dir()


def test_who_a_new_note_is_for_is_checked_inside_the_lock(monkeypatch):
    real, held = notemoves.check_new, []

    def look(*a, **k):
        with pytest.raises(notes.NotesError, match="busy"), notes._locked_within(0):
            pass
        held.append(1)
        return real(*a, **k)
    monkeypatch.setattr(notemoves, "check_new", look)
    share()
    assert held == [1]
    with pytest.raises(notes.NotesError) as e:
        share("other", ["nobody"])
    assert e.value.code == "unknown-agent"


@pytest.mark.parametrize("home", ["theo", "communal"])
def test_clean_text_that_did_not_land_leaves_the_web_mark(home):
    notes.write(home, "n", "from a page", reader=ME, tainted=True)
    crash(die_when(agentfs, "_atomic_write", lambda p, d, **k: p.name == "n.md"),
          lambda: notes.write(home, "n", "mine", 1, reader=ME))
    n = notes.read_note(home, "n", reader=ME)
    assert n["text"] == "from a page" and n["tainted"] is True
    assert notes.read_note(home, "n", reader=ME)["rev"] == n["rev"]
    notes.write(home, "n", "mine", n["rev"], reader=ME)
    assert notes.read_note(home, "n", reader=ME)["tainted"] is False


def test_a_saved_version_that_cannot_be_copied_stops_the_move():
    notes.write("theo", "n", "old", reader=ME)
    notes.append("theo", "n", "new", reader=ME)
    v = next((paths.AGENTS_DIR / "theo/notes/.history/n").iterdir())
    v.rename(v.with_name("kept"))
    v.symlink_to("kept")
    v2 = v.with_name(v.name.replace(v.name[:3], "999", 1))
    v2.write_bytes(b"x" * (agentfs.READ_CAP + 1))           # far larger than a note
    with pytest.raises(notes.NotesError, match="saved version"):
        change("theo", "n", "add", "sora")
    assert v2.exists() and notes.read_note("theo", "n", reader=ME)["readers"] == ["theo"]
    assert not transfer.pending()


@pytest.mark.parametrize("start", ["theo", "communal"])
def test_text_saved_after_the_question_is_not_shared_with_it(start, monkeypatch):
    if start == "theo":
        notes.write("theo", "plan", "shown", reader=ME)
        f = paths.AGENTS_DIR / "theo/notes/plan.md"
    else:
        share(text="shown")
        f = shared_dir() / "plan.md"
    real = notemoves._to_readers
    monkeypatch.setattr(notemoves, "_to_readers",
                        lambda *a, **k: (f.write_text("private"), real(*a, **k))[1])
    with pytest.raises(notes.NotesError) as e:
        change(start, "plan", "add", "sora", rev=1)
    assert e.value.code == "changed"
    assert notes.read_note(start, "plan", reader=ME)["readers"] == ["theo"]


def test_a_combine_of_twenty_into_a_new_note_is_finished_after_a_crash():
    names = [f"n{i}" for i in range(20)]
    for n in names:
        share(n, ["theo"], n)
    crash(die_when(notemoves, "_finish", lambda rec: True),
          lambda: combine("communal", "all-of-it", names))
    got = [n["name"] for n in notes.list_notes("communal", reader=ME)["notes"]]
    assert got == ["all-of-it"] and not transfer.pending()
    assert not list((paths.AGENTS_DIR / ".transfers-shared").glob("*.bad"))


def test_undo_sees_a_change_there_and_back():
    share()
    first = change("communal", "plan", "all")["op"]
    second = change("communal", "plan", "set", "theo")["op"]
    change("communal", "plan", "all")
    for op, now in ((first, "all"), (second, "all")):
        with pytest.raises(notes.NotesError, match="changed since") as e:
            notemoves.undo(op)
        assert e.value.code == "changed" and e.value.extra["readers"] == now


def test_undo_does_not_go_by_the_clock(monkeypatch):
    share()
    first = change("communal", "plan", "all")["op"]
    now = transfer.time.time_ns()
    monkeypatch.setattr(transfer.time, "time_ns", lambda: now - 10**15)
    change("communal", "plan", "set", "theo")
    change("communal", "plan", "all")
    with pytest.raises(notes.NotesError, match="changed since"):
        notemoves.undo(first)


def test_undo_of_every_agent_stands_after_a_combine():
    share()
    op = change("communal", "plan", "all")["op"]
    notes.write("communal", "more", "x", reader=ME)
    combine("communal", "plan", ["plan", "more"])
    assert notemoves.undo(op)["readers"] == ["theo"]


def test_a_combine_recovered_over_an_older_record_brings_back_nobody():
    share("into", ["sora"])
    (shared_dir() / "into.md").unlink()
    share("a", ["theo"], "one")
    share("b", ["theo"], "two")
    backup = (shared_dir() / ".meta.json").read_text()
    crash(die_when(notemoves, "_finish", lambda rec: True),
          lambda: combine("communal", "into", ["a", "b"]))
    (shared_dir() / ".meta.json").write_text(backup)
    assert readers_of("into") == []


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads everything")
def test_versions_that_cannot_be_listed_are_not_lost():
    notes.write("theo", "n", "one", reader=ME)
    notes.append("theo", "n", "two", reader=ME)
    h = paths.AGENTS_DIR / "theo/notes/.history/n"
    h.chmod(0)
    try:
        with pytest.raises(notes.NotesError, match="saved versions"):
            change("theo", "n", "add", "sora")
    finally:
        h.chmod(0o700)
    # One kept between the crash and the recovery goes along, too.
    crash(STEPS["finishing"], lambda: change("theo", "n", "add", "sora"))
    (h / "9999999999999999999-you.md").write_text("late")
    transfer.recover()
    assert len(notes.history("communal", "n", reader=ME)) == 2


def test_text_saved_while_a_list_is_changed_is_not_shown(monkeypatch):
    share()
    real = transfer._save
    monkeypatch.setattr(transfer, "_save", lambda rec: (
        real(rec), (shared_dir() / "plan.md").write_text("private")))
    with pytest.raises(notes.NotesError) as e:
        change("communal", "plan", "add", "sora")
    assert e.value.code == "changed" and readers_of() == ["theo"] and not transfer.pending()


def test_an_agent_is_not_restored_under_an_application_agents_id():
    share()
    name = agentfs.trash("theo", ENTRY)
    # An approval, holding now or lapsed; and settings that cannot be read.
    write_settings(appAgentApprovals=[{"id": "theo"}])
    good = runtime.SHELL_JSON.read_text()
    for text in (good, "{broken"):
        runtime.SHELL_JSON.write_text(text)
        with pytest.raises(agentfs.AgentFsError, match="application agent"):
            agentfs.restore(name)
    assert readers_of() == [] and not (paths.AGENTS_DIR / "theo").exists()
    write_settings()
    agentfs.restore(name)
    assert readers_of() == ["theo"]


def test_a_reset_is_not_undone_under_an_application_agents_id():
    share()
    name = agentfs.reset_folder("theo", ENTRY)["trash"]
    agentfs.trash("theo", ENTRY)
    write_settings(appAgentApprovals=[{"id": "theo"}])
    with pytest.raises(agentfs.AgentFsError, match="application agent"):
        agentfs.undo_reset(name)
    assert readers_of() == [] and not (paths.AGENTS_DIR / "theo").exists()


def test_an_application_agents_own_folder_comes_back_under_the_same_approval():
    agentfs.create("cad")
    share()
    hand("plan", "cad", "theo")
    write_settings(appAgentApprovals=[{"id": "cad", "at": 1}])
    orphan = json.dumps({"id": "cad", "orphan": True, "approval": "made up"})
    name = agentfs.trash("cad", orphan)
    write_settings(appAgentApprovals=[{"id": "cad", "at": 1, "model": "opus", "listen": False}])
    assert agentfs.restore(name) == {"id": "cad", "orphan": True}
    assert readers_of() == ["cad", "theo"]
    name = agentfs.trash("cad", orphan)
    write_settings(appAgentApprovals=[{"id": "cad", "at": 2}])      # another agent's
    with pytest.raises(agentfs.AgentFsError, match="application agent"):
        agentfs.restore(name)


def test_an_application_agents_shares_since_are_kept_with_its_folder():
    """Shared with it while its folder was in the trash, or before it had one:
    the same approval, so the same agent."""
    agentfs.create("cad")
    share("before", ["theo"])
    share("since", ["theo"])
    hand("before", "cad", "theo")
    write_settings(appAgentApprovals=[{"id": "cad", "at": 1, "fingerprint": "f"}])
    name = agentfs.trash("cad", json.dumps({"id": "cad", "orphan": True}))
    hand("since", "cad", "theo")
    agentfs.restore(name)
    assert readers_of("before") == readers_of("since") == ["cad", "theo"]
    for made in (lambda: agentfs.create("ghost"), lambda: notes.folder("ghost")):
        write_settings(appAgentApprovals=[{"id": "ghost", "at": 1}])
        hand("since", "ghost", "theo")
        made()
        assert readers_of("since") == ["ghost", "theo"]
        agentfs.trash("ghost", "{}")


def test_an_approval_a_voice_agent_shares_its_id_with_keeps_no_shares():
    share()
    hand("plan", "ghost", "theo")
    write_settings(appAgentApprovals=[{"id": "ghost", "at": 1}],
                   voiceAgents=[{"name": "ghost", "id": "ghost", "agent": "claude"}])
    agentfs.create("ghost")
    assert readers_of() == ["theo"]


def test_no_folder_is_made_for_a_reader_nobody_can_name_now():
    share()
    hand("plan", "ghost", "theo")
    runtime.SHELL_JSON.write_text("{broken")
    with pytest.raises(agentfs.AgentFsError, match="cannot be told"):
        agentfs.create("ghost")
    assert readers_of() == ["ghost", "theo"] and not (paths.AGENTS_DIR / "ghost").exists()
    agentfs.create("nobody")                        # on no list: as ever


def test_undo_of_a_reset_keeps_what_was_done_since_in_the_trash():
    old = {"name": "theo", "id": "theo", "label": "Theo", "agent": "claude"}
    new = {**old, "label": "Changed since", "level": "edits"}
    share("before", ["theo"])
    share("since", ["sora"])
    write_settings(voiceAgents=[old])
    first = agentfs.reset_folder("theo", json.dumps(old))["trash"]
    write_settings(voiceAgents=[new])
    change("communal", "since", "add", "theo")
    notes.write("theo", "todo", "made since", reader=ME)
    assert agentfs.undo_reset(first) == old
    assert readers_of("before") == ["theo"] and readers_of("since") == ["sora"]
    write_settings(voiceAgents=[old])
    (kept,) = agentfs.trash_list()
    assert kept["label"] == "Changed since" and kept["orphan"] is False
    # Undone in its turn, as the page does it: all of it is back.
    assert agentfs.undo_reset(kept["name"]) == new
    assert readers_of("since") == ["sora", "theo"] and readers_of("before") == []
    assert notes.read_note("theo", "todo", reader=ME)["text"] == "made since"


@pytest.mark.parametrize("nth", range(1, 12))
def test_a_reset_that_fails_anywhere_leaves_the_agent_whole(nth, monkeypatch):
    """A disk that is full from the nth write on (and stays full)."""
    share()
    agentfs.write("theo", "role.md", "careful")
    real, seen = agentfs._atomic_write, []

    def full(path, data_, exclusive=False):
        seen.append(path)
        if len(seen) >= nth:
            raise OSError(28, "No space left on device")
        return real(path, data_, exclusive)
    with monkeypatch.context() as m:
        m.setattr(agentfs, "_atomic_write", full)
        try:
            agentfs.reset_folder("theo", ENTRY)
        except (OSError, agentfs.AgentFsError) as e:
            assert len(seen) >= nth
            # Taken off, and the full disk keeps it off: said, by name.
            assert readers_of() == ["theo"] or "could not be shared with it again: plan" in str(e)
        else:
            assert len(seen) < nth
            return
    assert agentfs.read_file("theo", "role.md")["text"] == "careful"
    assert agentfs.trash_list() == []
    assert not [p for p in paths.AGENTS_DIR.iterdir() if p.name.startswith(".new-")]


def test_a_reset_that_cannot_be_put_back_says_where_it_is(monkeypatch):
    real = os.rename

    def stuck(a, b, **k):
        if ".new-" in str(a) or (".trash" in str(a) and str(b).endswith("agents/theo")):
            raise OSError(5, "Input/output error")
        return real(a, b, **k)
    agentfs.write("theo", "role.md", "careful")
    with monkeypatch.context() as m:
        m.setattr(agentfs.os, "rename", stuck)
        with pytest.raises(agentfs.AgentFsError, match="could not be put back") as e:
            agentfs.reset_folder("theo", ENTRY)
    (kept,) = agentfs.trash_list()
    assert kept["name"] in str(e.value) and not kept["problem"]
    agentfs.restore(kept["name"])
    assert agentfs.read_file("theo", "role.md")["text"] == "careful"


def test_a_new_folder_is_whole_or_not_there(monkeypatch):
    real, seen = agentfs._atomic_write, []

    def full(path, data_, exclusive=False):
        seen.append(path)
        if len(seen) == 4:
            raise OSError(28, "No space left on device")
        return real(path, data_, exclusive)
    with monkeypatch.context() as m:
        m.setattr(agentfs, "_atomic_write", full)
        with pytest.raises(OSError):
            agentfs.create("ghost")
    assert sorted(p.name for p in paths.AGENTS_DIR.iterdir()) == ["hazel", "main", "sora", "theo"]
    assert agentfs.create("ghost") == list(agentfs.AGENT_FILES)
    assert len(agentfs.history("ghost", "role.md")) == 1


def test_a_restore_that_cannot_give_the_notes_back_changes_nothing(monkeypatch):
    share()
    name = agentfs.trash("theo", ENTRY)
    with monkeypatch.context() as m:
        m.setattr(notes, "_save_meta", lambda *a: (_ for _ in ()).throw(OSError(30, "read-only")))
        with pytest.raises(agentfs.AgentFsError, match="could not be given back"):
            agentfs.restore(name)
    assert not (paths.AGENTS_DIR / "theo").exists() and agentfs.trash_list()[0]["name"] == name
    agentfs.restore(name)
    assert readers_of() == ["theo"]


def test_a_removal_that_fails_leaves_undo_as_it_was(monkeypatch):
    notes.write("theo", "n", "x", reader=ME)
    op = notemoves.move("theo", "n", "sora")["op"]
    share()
    for obj, attr, bad in ((agentfs.os, "rename", lambda a, b: str(a).endswith("agents/theo")),
                           (notes, "_save_meta", lambda d, m: True)):
        real = getattr(obj, attr)
        with monkeypatch.context() as m:
            m.setattr(obj, attr, lambda *a, real=real, bad=bad: (_ for _ in ()).throw(OSError(5, "io"))
                      if bad(*a) else real(*a))
            with pytest.raises((OSError, agentfs.AgentFsError)):
                agentfs.trash("theo", ENTRY)
        assert notemoves.history()[0]["undoable"] is True and readers_of() == ["theo"]
    assert notemoves.undo(op)["to"] == "theo"


def test_an_edit_by_hand_just_before_a_removal_does_not_lose_the_place():
    share()
    (shared_dir() / "plan.md").write_text("edited by hand")
    agentfs.restore(agentfs.trash("theo", ENTRY))
    assert readers_of() == ["theo"]


def test_a_late_save_does_not_bring_back_a_removed_agents_folder():
    notes.write("theo", "n", "x", reader=ME)
    notes.append("theo", "n", "y", reader=ME)
    v = notes.history("theo", "n", reader=ME)[0]["version"]
    name = agentfs.trash("theo", ENTRY)
    for late in (lambda: notes.write("theo", "n", "late", 2, reader=ME),
                 lambda: notes.restore("theo", "n", v, 2, reader=ME)):
        with pytest.raises(notes.NotesError, match="no folder now"):
            late()
    assert not (paths.AGENTS_DIR / "theo").exists()
    agentfs.restore(name)


@pytest.mark.parametrize("when", ["before the rename", "after it"])
def test_what_an_editor_saves_during_a_move_is_not_lost(when, monkeypatch):
    notes.write("theo", "plan", "shown", reader=ME)
    d = paths.AGENTS_DIR / "theo/notes"
    real = transfer._rename

    def rename(fa, a, fb, b):
        if when == "before the rename" and b.endswith("-gone.md"):
            (d / "plan.md").write_text("private")
        real(fa, a, fb, b)
        if when == "after it" and a.startswith(".t-") and "-gone" not in a:
            next(d.glob(".t-*-gone.md")).write_text("private")      # through its open file
    monkeypatch.setattr(transfer, "_rename", rename)
    if when == "after it":
        change("theo", "plan", "add", "sora")
        (v,) = notes.history("communal", "plan", reader=ME)
        assert notes.version_text("communal", "plan", v["version"], reader=ME) == "private"
        assert notes.read_note("communal", "plan", reader="sora")["text"] == "shown"
        return
    with pytest.raises(notes.NotesError) as e:
        change("theo", "plan", "add", "sora")
    assert e.value.code == "changed"
    assert notes.read_note("theo", "plan", reader=ME)["text"] == "private"
    assert notes.list_notes("communal", reader=ME)["notes"] == []


def with_ghost():
    """`ghost` among the voice agents, until ghost_gone()."""
    (paths.AGENTS_DIR / "ghost").mkdir()
    write_settings(voiceAgents=[{"name": n, "id": n, "agent": "claude"} for n in (*AGENTS, "ghost")])


def ghost_gone():
    """Off the settings and its folder deleted, by hand: nothing was tidied."""
    write_settings()
    (paths.AGENTS_DIR / "ghost").rmdir()


def fails(monkeypatch, *when):
    """os.rename, failing for each (a, b) one of `when` says so for."""
    real = os.rename
    monkeypatch.setattr(agentfs.os, "rename", lambda a, b, **k: (_ for _ in ()).throw(
        OSError(5, "Input/output error")) if any(w(str(a), str(b)) for w in when) else real(a, b, **k))


def test_an_undo_a_revoke_took_away_never_comes_back(monkeypatch):
    """The review's first: revoked, and the lists could not be saved. The
    record of the last change to them would have given the note to whoever
    is approved under the id next."""
    share()
    with_ghost()
    change("communal", "plan", "add", "ghost")
    op = change("communal", "plan", "remove", "ghost")["op"]
    hand("plan", "ghost", "theo")
    ghost_gone()
    with monkeypatch.context() as m:
        m.setattr(notes, "_save_meta", lambda *a: (_ for _ in ()).throw(OSError(5, "io")))
        assert runtime._unshare("ghost")
    with pytest.raises(agentfs.AgentFsError):
        notemoves.undo(op)
    assert "ghost" in runtime.Config()._leftover_ids({"main"})["notes"]


def test_an_id_an_undo_would_give_a_note_to_cannot_be_approved():
    """Off every list, with the Undo that puts it back still there."""
    with_ghost()
    share("plan", ["theo", "ghost"])
    op = change("communal", "plan", "remove", "ghost")["op"]
    ghost_gone()
    left = lambda: runtime.Config()._leftover_ids({"main", "theo", "sora", "hazel"})
    assert left()["notes"] == ["ghost"] and not left()["why"]
    assert runtime._unshare("ghost") == ""
    assert left()["notes"] == []
    with pytest.raises(agentfs.AgentFsError):
        notemoves.undo(op)
    (transfer.journal_dir(name=transfer.JOURNAL_SHARED) / "1234567890123456789-deadbeef.json"
     ).write_text("{broken")
    assert left()["why"]


def test_a_note_that_cannot_be_read_is_not_given_back(monkeypatch):
    """The review's second: changed while the agent was in the trash, and
    unreadable at the moment it came back."""
    share()
    name = agentfs.trash("theo", ENTRY)
    (shared_dir() / "plan.md").write_text("not what was shared")
    real = notes._read_note_bytes
    with monkeypatch.context() as m:
        m.setattr(notes, "_read_note_bytes", lambda p: (_ for _ in ()).throw(
            notes.NotesError("unreadable")) if p.name == "plan.md" else real(p))
        with pytest.raises(agentfs.AgentFsError, match="cannot be read"):
            agentfs.restore(name)
        assert record()["plan"]["readers"] == [] and agentfs.trash_list()[0]["name"] == name
    agentfs.restore(name)
    assert readers_of() == []


def test_a_record_that_cannot_be_read_gives_nothing_back_and_loses_nothing(monkeypatch):
    share()
    hand("plan", "ghost", "theo")
    write_settings(appAgentApprovals=[{"id": "ghost", "at": 1}])
    agentfs.create("ghost")
    name = agentfs.trash("ghost", "{}")
    real = notes._load_meta
    with monkeypatch.context() as m:
        m.setattr(notes, "_load_meta", lambda d: None if d == shared_dir() else real(d))
        with pytest.raises(agentfs.AgentFsError):
            agentfs.restore(name)
    agentfs.restore(name)
    assert readers_of() == ["ghost", "theo"]


@pytest.mark.parametrize("breaks", [False, True])
def test_a_new_agent_with_no_folder_never_gets_an_earlier_ones_notes(breaks, monkeypatch):
    """The review's third: its id is on a list from before, and a reset of it
    fails and is put back, or works and is undone."""
    share()
    hand("plan", "ghost", "theo")
    new = {"name": "ghost", "id": "ghost", "agent": "claude"}
    write_settings(voiceAgents=[new])
    if breaks:
        with monkeypatch.context() as m:
            fails(m, lambda a, b: ".new-" in a)
            with pytest.raises(OSError):
                agentfs.reset_folder("ghost", json.dumps(new))
        assert not (paths.AGENTS_DIR / "ghost").exists() and agentfs.trash_list() == []
        agentfs.create("ghost")
    else:
        agentfs.undo_reset(agentfs.reset_folder("ghost", json.dumps(new))["trash"])
    assert readers_of() == ["theo"]
    with pytest.raises(notes.NotesError):
        notes.read_note("communal", "plan", reader="ghost")


def test_what_fails_leaves_every_record_as_it_was(monkeypatch):
    """Byte for byte: a list given back with a new stamp could not be undone."""
    share()
    op = change("communal", "plan", "add", "sora")["op"]
    kept = {p: p.read_bytes() for p in paths.AGENTS_DIR.parent.rglob("*") if p.is_file()}
    same = lambda: {p: p.read_bytes() for p in paths.AGENTS_DIR.parent.rglob("*") if p.is_file()} == kept
    with monkeypatch.context() as m:
        fails(m, lambda a, b: a.endswith("agents/sora"))
        with pytest.raises(OSError):
            agentfs.trash("sora", entry_of("sora"))
    assert same()
    with monkeypatch.context() as m:
        fails(m, lambda a, b: ".new-" in a)
        with pytest.raises(OSError):
            agentfs.reset_folder("sora", entry_of("sora"))
    assert same()
    assert notemoves.undo(op) and readers_of() == ["theo"]


def test_an_undo_of_a_reset_that_fails_leaves_the_new_one_as_it_was(monkeypatch):
    first = agentfs.reset_folder("theo", ENTRY)["trash"]
    share()
    op = change("communal", "plan", "add", "sora")["op"]
    with monkeypatch.context() as m:
        fails(m, lambda a, b: a.endswith(first))
        with pytest.raises(OSError):
            agentfs.undo_reset(first)
    assert [t["name"] for t in agentfs.trash_list()] == [first]
    assert readers_of() == ["sora", "theo"] and notemoves.undo(op)


def test_undo_of_a_reset_takes_the_settings_the_window_holds(monkeypatch, capsys):
    """A change made a moment ago may not be in the settings file yet."""
    old = {"name": "theo", "id": "theo", "agent": "claude"}
    write_settings(voiceAgents=[old])
    first = agentfs.reset_folder("theo", json.dumps(old))["trash"]
    now = json.dumps({**old, "label": "Not saved yet"})
    monkeypatch.setattr(sys, "stdin", io.StringIO(now.replace("theo", "sora") + "\n"))
    assert agentfs.main(["unreset", first, "--line"]) == 1
    assert "another agent's" in capsys.readouterr().err
    monkeypatch.setattr(sys, "stdin", io.StringIO(now + "\n"))
    assert agentfs.main(["unreset", first, "--line"]) == 0
    assert [t["label"] for t in agentfs.trash_list()] == ["Not saved yet"]


@pytest.mark.parametrize("back", [("theo", "sora"), ("sora", "theo")])
def test_two_agents_removed_and_restored_both_read_it_again(back):
    share(readers=["sora", "theo"])
    kept = {i: agentfs.trash(i, entry_of(i)) for i in ("theo", "sora")}
    assert record()["plan"]["readers"] == []
    said: list = []
    for i in back:
        agentfs.restore(kept[i], said)
    assert readers_of() == ["sora", "theo"] and said == []


def test_a_note_not_given_back_is_named(cli):
    """Changed by the person since: the agent does not read it, and they are told."""
    share()
    share("other")
    share("gone")
    name = agentfs.trash("theo", ENTRY)
    change("communal", "plan", "add", "sora")
    notes.write("communal", "other", "written since", 1, reader=ME)
    (shared_dir() / "gone.md").unlink()
    code, out, err = cli("agents", "restore", name)
    assert code == 0 and out["id"] == "theo"
    assert "does not read these notes again" in err and "plan" in err and "other" in err
    assert "gone" not in err
    assert readers_of() == ["sora"] and readers_of("other") == []


def test_undo_of_a_reset_goes_by_what_the_person_chose_since():
    """Shared before and again since the reset: it reads it. Shared only with
    the fresh one: that stays with it, in the trash. Taken away since: gone."""
    share("both")
    share("away")
    share("new", ["sora"])
    first = agentfs.reset_folder("theo", ENTRY)["trash"]
    change("communal", "both", "add", "theo")
    change("communal", "new", "add", "theo")
    change("communal", "away", "add", "theo")
    change("communal", "away", "remove", "theo")
    said: list = []
    agentfs.undo_reset(first, said=said)
    assert readers_of("both") == ["theo"] and readers_of("new") == ["sora"]
    assert readers_of("away") == [] and len(said) == 1 and "away" in said[0]
    assert "both" not in said[0].split(": ", 1)[1]


def test_an_agent_that_goes_opens_no_undo(monkeypatch):
    """Its change of the lists is not stamped, so no earlier Undo may match it."""
    share(readers=["sora", "theo"])
    op = change("communal", "plan", "remove", "theo")["op"]
    agentfs.trash("sora", entry_of("sora"))
    with pytest.raises((notes.NotesError, agentfs.AgentFsError)):
        notemoves.undo(op)
    assert record()["plan"]["readers"] == []


def approve(monkeypatch, **spec):
    """An application agent `cad` the settings name; `spec` as approved now, or lapsed."""
    write_settings(appAgentApprovals=[{"id": "cad", "at": 1}])
    monkeypatch.setattr(runtime.Config, "_app_spec", lambda self, i, *a: (
        {"id": "cad", "label": "Cad", "kind": "app", "agent": "claude", **spec}
        if i == "cad" and spec else None))


def test_an_application_agent_reads_only_while_its_approval_holds(monkeypatch):
    """Its folder is still there when the approval lapses, or no longer asks for notes."""
    agentfs.create("cad")
    share()
    hand("plan", "cad", "theo")
    notes.write("communal", "all", "for everyone", reader=ME)
    notes.write("cad", "own", "its own", reader=ME)
    reads = lambda: [n for h, n in (("communal", "plan"), ("communal", "all"), ("cad", "own"))
                     if notes.may_read(h, n, "cad")]
    approve(monkeypatch, notes="read")
    assert reads() == ["plan", "all", "own"]
    lists = lambda: notes.list_notes("communal", reader="cad")["notes"]
    assert lists()
    for spec in ({}, {"notes": "none"}):
        approve(monkeypatch, **spec)
        assert reads() == [] and not lists()
        assert notes.write_refusal("cad", "new", reader="cad")
    assert notes.may_read("communal", "plan", "theo")
    runtime.SHELL_JSON.write_text("{broken")
    assert notes.may_read("theo", "x", "theo") is False and not notes.may_read("communal", "plan", "theo")
    assert notes.may_read("communal", "all", "theo")


def test_who_there_is_is_read_after_the_wait_for_the_lock(monkeypatch):
    """A revoke or a quarantine that held the lock counts."""
    share()
    real = agentfs._locked

    @contextlib.contextmanager
    def waited(*a, **k):
        with real(*a, **k) as got:
            write_settings(voiceAgents=[{"name": "theo", "id": "theo", "agent": "claude"}],
                           crewQuarantine=["theo"])
            yield got
    notes.write("theo", "mine", "x", reader=ME)
    with monkeypatch.context() as m:
        m.setattr(agentfs, "_locked", waited)
        with pytest.raises(notes.NotesError, match="no agent"):
            change("communal", "plan", "add", "sora")
        with pytest.raises(notes.NotesError) as e:
            notemoves.move("theo", "mine", "sora")
    assert e.value.code == "needs-confirm"
    assert readers_of() == ["theo"]


def test_undo_puts_nobody_back_who_could_not_be_put_there():
    share(readers=["sora", "theo"])
    op = change("communal", "plan", "remove", "sora")["op"]
    every = change("communal", "plan", "all", confirmed=True)["op"]
    write_settings(voiceAgents=[{"name": "theo", "id": "theo", "agent": "claude"}])
    assert notemoves.undo(every) and readers_of() == ["theo"]
    op2 = change("communal", "plan", "none")["op"]
    assert notemoves.undo(op2) and readers_of() == ["theo"]
    with pytest.raises((notes.NotesError, agentfs.AgentFsError)):
        notemoves.undo(op)
    assert readers_of() == ["theo"]


def test_undo_of_the_last_change_checks_the_agent_too():
    share(readers=["sora", "theo"])
    op = change("communal", "plan", "remove", "sora")["op"]
    write_settings(voiceAgents=[{"name": "theo", "id": "theo", "agent": "claude"}])
    with pytest.raises(notes.NotesError, match="no agent"):
        notemoves.undo(op)
    assert readers_of() == ["theo"]


def test_old_versions_never_get_the_readers_of_a_text_not_there_yet(monkeypatch):
    """Killed between the record and the text, over a note that was deleted:
    its earlier versions were not for the new readers."""
    share("plan", ["sora"])
    notes.write("communal", "plan", "second", 1, reader=ME)
    (shared_dir() / "plan.md").unlink()
    notes.list_notes("communal", reader=ME)
    real = agentfs._atomic_write

    def killed(path, *a, **k):
        if Path(path).name == "plan.md":
            raise KeyboardInterrupt
        return real(path, *a, **k)
    with monkeypatch.context() as m:
        m.setattr(agentfs, "_atomic_write", killed)
        m.setattr(notes, "_save_meta", lambda d, meta, _s=notes._save_meta, _n=[]: (
            _n.append(1), _s(d, meta) if len(_n) == 1 else None)[1])
        with pytest.raises(KeyboardInterrupt):
            notes.write("communal", "plan", "for theo", None, reader=ME, readers=["theo"])
    assert "theo" not in record()["plan"]["readers"]
    share("fresh", ["theo"])
    assert readers_of("fresh") == ["theo"]


def test_a_trash_entry_is_not_restored_onto_another_agent():
    share()
    name = agentfs.trash("theo", ENTRY)
    write_settings(voiceAgents=[{"name": "theo", "id": "theo", "agent": "codex"}])
    with pytest.raises(agentfs.AgentFsError, match="there is an agent"):
        agentfs.restore(name)
    write_settings(voiceAgents=[json.loads(ENTRY)])     # its own, not saved away yet
    agentfs.restore(name)
    assert readers_of() == ["theo"]


def test_a_revoked_agents_trash_entry_is_no_voice_agents():
    """Its approval is gone, or the list of them is damaged."""
    agentfs.create("cad")
    write_settings(appAgentApprovals=[{"id": "cad", "at": 1}])
    name = agentfs.trash("cad", json.dumps({"id": "cad", "orphan": True}))
    for approvals in ([], "damaged", {"cad": 1}):
        write_settings(appAgentApprovals=approvals)
        with pytest.raises(agentfs.AgentFsError, match="application agent"):
            agentfs.restore(name)
    for approvals, says in (([], "stay whole in"), ([{"id": "cad", "at": 2}], "stay whole in")):
        write_settings(appAgentApprovals=approvals)
        with pytest.raises(agentfs.AgentFsError, match=says):
            agentfs.restore(name)
    write_settings(appAgentApprovals=[{"id": "cad", "at": 1}])
    agentfs.restore(name)


def test_a_restore_stuck_half_way_says_what_is_where(monkeypatch):
    share()
    name = agentfs.trash("theo", ENTRY)
    with monkeypatch.context() as m:
        m.setattr(notes, "_save_meta", lambda *a: (_ for _ in ()).throw(OSError(30, "read-only")))
        fails(m, lambda a, b: a.endswith("agents/theo"))
        with pytest.raises(agentfs.AgentFsError, match="folder is back") as e:
            agentfs.restore(name)
    assert name in str(e.value) and readers_of() == []


def test_the_program_says_a_refusal_and_never_a_traceback(tmp_path):
    import subprocess
    d = tmp_path / "x/agentvoice"
    (d / "agents").mkdir(parents=True)
    (d / "communal").mkdir()
    (tmp_path / "moved").mkdir()
    os.symlink(tmp_path / "moved", d / "communal/shared-notes")
    (tmp_path / "c/omarchy").mkdir(parents=True)
    (tmp_path / "c/omarchy/shell.json").write_text("{broken")
    env = {**os.environ, "HOME": str(tmp_path), "XDG_DATA_HOME": str(tmp_path / "x"),
           "XDG_CONFIG_HOME": str(tmp_path / "c"), "PYTHONDONTWRITEBYTECODE": "1"}
    r = subprocess.run([sys.executable, str(ROOT / "daemon/agentfs.py"), "create", "ghost"],
                       env=env, capture_output=True, text=True)
    assert r.returncode == 1 and "Traceback" not in r.stderr and r.stderr.strip()


def test_combine_takes_only_what_was_shown(cli):
    """What an agent writes while the confirm is up is not combined: it was
    not in what the person read, and the kept note may be locked."""
    share("a", ["theo"], text="one")
    share("b", ["theo"], text="two")
    notes.set_locked("communal", "a", True, reader=ME)
    go = lambda revs, was: notemoves.combine("communal", "a", ["a", "b"], revs=revs, was=was)
    notes.write("communal", "b", "from a web page", 1, reader="theo", author="theo", tainted=True,
                allowed=lambda: True)
    with pytest.raises(notes.NotesError, match="b is not as it was shown: its text") as e:
        go([1, 1], [["theo"], ["theo"]])
    assert e.value.code == "changed"
    for n in "ab":
        change("communal", n, "add", "sora")
    with pytest.raises(notes.NotesError, match="who reads it") as e:
        go([1, 2], [["theo"], ["theo"]])
    assert e.value.code == "changed" and notemoves.history()[0]["action"] == "readers"
    assert notes.read_note("communal", "a", reader=ME)["text"] == "one"
    for revs, was in (([], []), ([1], [["theo"]]), ([1, 2], []), (None, None)):
        with pytest.raises(notes.NotesError, match="say the rev"):
            go(revs, was)
    for n in "ab":
        change("communal", n, "remove", "sora")
    code, out, err = cli("notes", "combine", "communal", "a", "a", "b", "--json")
    assert code == 1 and out["error"]["code"] == "bad-readers"
    code, out, err = cli("notes", "combine", "communal", "a", "a", "b", "--rev", "1", "--rev", "1",
                         "--was", "theo", "--was", "theo", "--json")
    assert out["error"]["code"] == "changed" and "b is not" in out["error"]["message"]
    code, out, err = cli("notes", "combine", "communal", "a", "a", "b", "--rev", "1", "--rev", "2",
                         "--was", "theo", "--was", "theo", "--json")
    assert code == 0, out
    assert record()["a"]["locked"] and record()["a"]["tainted"]


def test_undo_of_a_move_whose_readers_changed_since_says_changed():
    notes.write("theo", "plan", "x", reader=ME)
    op = notemoves.move("theo", "plan", "communal", confirmed=True)["op"]
    change("communal", "plan", "set", "sora")
    with pytest.raises(notes.NotesError) as e:
        notemoves.undo(op)
    assert e.value.code == "changed" and e.value.extra["readers"] == ["sora"] == readers_of()


def test_why_a_change_is_stuck_always_fits_its_record():
    assert len(json.dumps(transfer._short(OSError("é\U0001f600" * 300)))) <= 500


@pytest.mark.parametrize("old", ["readers", "rev", "author", "notes", "version", "move", "note", "done"])
def test_renaming_an_agent_called_like_a_field_keeps_every_record_good(old):
    e = {"rev": 1, "author": old, "at": 1.0, "hash": "0" * 64, "tainted": False, "locked": True,
         "readers": sorted([old, "sora"]), "readers_at": 5}
    got = rename_ids.swap({"version": 1, "notes": {old: e}}, {old: "alba"})
    assert got == {"version": 1, "notes": {old: {**e, "author": "alba", "readers": ["alba", "sora"]}}}
    rec = {"op": "1", "kind": "note", "action": "move", "state": "done", "name": old, "from": old,
           "to": "sora", "entry": e}
    got = rename_ids.swap(rec, {old: "alba"})
    assert {**got, "entry": 0} == {**rec, "from": "alba", "entry": 0}


def test_a_note_called_notes_keeps_a_good_record_through_a_rename():
    v = {"version": 1, "notes": {"notes": {"author": "theo", "readers": ["sora", "theo"]}}}
    assert rename_ids.swap(v, {"theo": "alba"})["notes"]["notes"] == {
        "author": "alba", "readers": ["alba", "sora"]}


@pytest.mark.parametrize("name", ["../shared-notes/plan", "../../agents/theo/notes/diary",
                                  "../../../communal/shared-notes/plan", "", None, 5])
def test_a_name_that_is_a_path_is_answered_as_no_note(name):
    share()
    notes.write("theo", "diary", "x", reader=ME)
    for home in ("communal", "sora"):
        assert not notes.may_read(home, name, "sora")
        assert notes.write_refusal(home, name, reader="sora") == ""
        assert notes.is_locked(home, name, reader="sora") is False


def test_an_agent_that_may_not_write_learns_nothing_of_any_note(as_agent):
    share()

    def said(tool="notes_append", text="x"):
        out = []
        for name in ("plan", "nope"):
            with pytest.raises(ToolError) as e:
                as_agent("sora", tool, name=name, text=text)
            out.append(str(e.value))
        return out
    for text, words in (("", "nothing to append"), ("a\x00b", "NUL")):
        got = said(text=text)
        assert got[0] == got[1] and words in got[0]
    write_settings(crewQuarantine=["sora"])
    got = said()
    assert got[0] == got[1] and "quarantined" in got[0]
    write_settings(voiceAgents=[{"name": "sora", "id": "sora", "agent": "claude", "notesWrite": "deny"}])
    got = said()
    assert got[0] == got[1] and "aren't allowed" in got[0]
    for name in ("plan", "nope"):                   # and in the store
        with pytest.raises(notes.NotesError, match="aren't allowed"):
            notes.append("communal", name, "x", reader="sora", author="sora", allowed=lambda: False)


def test_the_server_asks_nobody_about_a_write_by_a_non_reader(as_agent, monkeypatch):
    share()
    asked = []
    monkeypatch.setattr(crew_mcp, "guarded", lambda *a: asked.append(a))
    for tool in ("notes_append", "notes_write"):
        with pytest.raises(ToolError, match="taken"):
            as_agent("sora", tool, name="plan", text="x")
    assert asked == []
    as_agent("theo", "notes_append", name="plan", text="x")
    assert len(asked) == 1


def test_the_hook_tells_a_quarantined_agent_the_same_of_any_note(monkeypatch):
    share()
    write_settings(crewQuarantine=["sora"])
    said = {hook_as(monkeypatch, "sora", "notes_append", "trusted", name=n, text="x")[0]
            for n in ("plan", "nope")}
    assert len(said) == 1 and "quarantined" in str(said) and "deny" in str(said)


def test_text_too_long_is_said_before_any_note_is_looked_at():
    share()
    for name in ("plan", "nope"):
        for fn in (notes.write, notes.append):
            with pytest.raises(notes.NotesError, match="at most"):
                fn("communal", name, "x" * (notes.NOTE_MAX + 1), reader="sora", author="sora",
                   allowed=lambda: True)


def test_a_lock_kept_by_a_gone_note_is_not_told_apart():
    for n in ("plan", "nope"):
        notes.write("communal", n, "x", reader=ME)
        notes.set_locked("communal", n, True, reader=ME)
        (paths.COMMUNAL_DIR / f"notes/{n}.md").unlink()
    share()
    assert notes.is_locked("communal", "plan", reader="sora") \
        == notes.is_locked("communal", "nope", reader="sora")


def test_undo_sees_a_move_to_an_agent_and_back():
    share()
    op = change("communal", "plan", "all")["op"]
    notemoves.move("communal", "plan", "hazel")
    notemoves.move("hazel", "plan", "communal", confirmed=True)
    with pytest.raises(notes.NotesError, match="changed since"):
        notemoves.undo(op)


@pytest.mark.parametrize("at", ["recorded", "finishing"])
def test_a_stuck_combine_of_a_removed_agent_touches_no_new_one(at):
    for n in ("a", "b"):
        notes.write("theo", n, "same", reader=ME)
    crash(STEPS[at], lambda: combine("theo", "both", ["a", "b"]))
    (paths.AGENTS_DIR / "theo/notes/.meta.json").write_text("{")
    transfer.recover()
    assert transfer.pending()
    agentfs.trash("theo", ENTRY)
    agentfs.create("theo")
    transfer.recover()
    assert not transfer.pending()
    notes.write("theo", "a", "same", reader=ME)
    assert notes.read_note("theo", "a", reader=ME)["text"] == "same"


def test_a_lock_is_not_told_apart_over_a_broken_record():
    share()
    (paths.COMMUNAL_DIR / "notes").mkdir(exist_ok=True)
    for text in (None, "{"):
        if text:
            (paths.COMMUNAL_DIR / "notes/.meta.json").write_text(text)
        assert notes.is_locked("communal", "plan", reader="sora") \
            == notes.is_locked("communal", "nope", reader="sora") == bool(text)


def test_a_write_to_another_agents_home_makes_nothing():
    for home in ("theo", "ghost"):
        with pytest.raises(notes.NotesError, match="you have no notes there"):
            notes.write(home, "x", "y", reader="sora", author="sora", allowed=lambda: True)
        assert not (paths.AGENTS_DIR / home / "notes").exists()


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads everything")
def test_a_shared_folder_that_cannot_be_opened_names_nothing():
    share()
    d = paths.COMMUNAL_DIR / "notes"
    d.mkdir(exist_ok=True)
    (d / "plan.md").write_text("x")
    for mode in (0, 0o400):
        shared_dir().chmod(mode)
        try:
            assert "plan" not in notes.index_for("sora")["communal"]
            try:
                assert not notes.may_read("communal", "plan", "sora")
            except (OSError, agentfs.AgentFsError):
                pass
        finally:
            shared_dir().chmod(0o700)


@pytest.mark.parametrize("gone", ["from", "to"])
def test_a_stuck_move_gives_and_takes_nothing_from_a_new_agent_with_the_id(gone):
    frm, to = ("theo", "hazel") if gone == "from" else ("hazel", "theo")
    notes.write(frm, "plan", "old " + SECRET, reader=ME)
    notes.append(frm, "plan", "more", reader=ME)
    crash(die_when(notemoves, "_finish", lambda rec: True), lambda: notemoves.move(frm, "plan", to))
    meta = paths.AGENTS_DIR / frm / "notes/.meta.json"
    good = meta.read_text()
    meta.write_text("{")
    assert transfer.recover()[0]["done"] == "stuck"
    agentfs.trash("theo", ENTRY)
    agentfs.create("theo")
    if gone == "from":
        notes.write("theo", "plan", "mine", reader=ME)
        notes.append("theo", "plan", "mine too", reader=ME)
    else:
        meta.write_text(good)
    transfer.recover()
    assert not transfer.pending()
    if gone == "from":
        assert len(notes.history("theo", "plan", reader=ME)) == 1       # its own, still
        assert "more" in notes.read_note("hazel", "plan", reader=ME)["text"]
    else:
        assert not (paths.AGENTS_DIR / "theo/notes").exists()
        assert [g["name"] for g in notes.list_notes("hazel", reader=ME)["gone"]] == ["plan"]


# --- the CLI and its JSON --------------------------------------------------------------------------

@pytest.fixture
def cli(monkeypatch, capsys):
    def run(*args, stdin=None):
        if stdin is not None:
            monkeypatch.setattr(sys, "stdin", types.SimpleNamespace(
                buffer=io.BytesIO(stdin.encode()), read=lambda *a: stdin))
        fn = notemoves.main if args[0] == "notes" else agentfs.main
        code = fn(list(args[1:]))
        got = capsys.readouterr()
        return code, json.loads(got.out) if got.out.strip() else None, got.err
    return run


def test_readers_and_undo_print_what_the_contract_says(cli):
    notes.write("main", "projects", "x", reader=ME)
    code, got, _ = cli("notes", "readers", "main", "projects", "add", "hazel", "--was", "main",
                       "--rev", "1", "--json")
    assert code == 0 and set(got) == {"op", "kind", "action", "name", "from", "home", "was",
                                      "readers", "rev", "left_out"}
    assert (got["kind"], got["action"], got["from"], got["home"]) == ("note", "readers", "main", "communal")
    assert got["was"] == ["main"] and got["readers"] == ["hazel", "main"] and got["left_out"] == []
    code, back, _ = cli("notes", "undo", got["op"], "--json")
    assert code == 0 and back["undo_of"] == got["op"] and back["home"] == "main"
    assert back["readers"] == ["main"] and back["was"] == ["hazel", "main"]
    code, got, _ = cli("notes", "readers", "main", "projects", "set", "main", "--json")
    assert code == 0 and got["op"] == "" and got["home"] == "main"


def test_errors_are_on_stdout_as_json_and_on_stderr_as_a_line(cli):
    notes.write("main", "projects", "x", reader=ME)
    code, got, err = cli("notes", "readers", "main", "projects", "all", "--json")
    assert code == 4 and got["error"]["code"] == "needs-confirm"
    assert got["error"]["why"] == ["every-agent"] and got["error"]["message"]
    assert err.startswith("agentvoice notes: ") and err.count("\n") == 1
    code, got, _ = cli("notes", "readers", "main", "projects", "all", "--was", "@all", "--json")
    assert code == 3 and got["error"]["code"] == "changed" and got["error"]["readers"] == ["main"]
    for args, want in ((("main", "nope", "all"), "not-found"), (("main", "Bad Name", "all"), "bad-name"),
                       (("main", "projects", "add", "nobody"), "unknown-agent"),
                       (("main", "projects", "set", "@all"), "bad-readers"),
                       (("main", "projects", "add", "a,,b"), "bad-readers"),
                       (("@shared", "projects", "none"), "bad-name")):
        code, got, _ = cli("notes", "readers", *args, "--json")
        assert (code, got["error"]["code"]) == (1, want), args


def test_search_takes_its_words_on_stdin(cli):
    share("projects", ["theo"], "Ideas\nThe garden plan: beds measured")
    code, got, _ = cli("notes", "search", "--line", "--json", stdin='"garden"\n')
    assert code == 0 and got == {"hits": [{"home": "communal", "name": "projects", "in": "text",
                                           "line": "The garden plan: beds measured"}], "more": False}
    assert cli("notes", "search", "--line", "--json", stdin="garden\n")[0] == 1


def test_lanes_carry_readers_and_the_grids_columns(cli):
    write_settings(crewQuarantine=["hazel"], voiceAgents=[
        {"name": "hazel", "id": "hazel", "label": "Hazel", "agent": "claude", "enabled": False},
        {"name": "sora", "id": "sora-9x", "label": "Sora", "agent": "gemini"}])
    share("projects", ["hazel"])
    notes.write("communal", "shopping", "x", reader=ME)
    notes.write("main", "todo", "x", reader=ME)
    _, got, _ = cli("notes", "lanes", "--json")
    lane = {l["id"]: l for l in got["lanes"]}
    assert {n["name"]: n["readers"] for n in lane["communal"]["notes"]} == {
        "projects": ["hazel"], "shopping": "all"}
    assert lane["main"]["notes"][0]["readers"] == ["main"]
    assert [a["id"] for a in got["agents"]] == ["main", "hazel", "sora-9x"]
    assert got["agents"][1] == {"id": "hazel", "label": "Hazel", "kind": "voice", "folder": True,
                                "quarantined": True, "why_not": ""}
    assert got["agents"][2]["why_not"] == "Gemini has no notes tools"
    assert got["agents"][2]["folder"] is False and got["quarantine_readable"] is True


def test_one_notes_commands_carry_readers(cli):
    code, got, _ = cli("agents", "notes", "communal", "write", "shopping", "--readers", "@none",
                       "--line", "--json", stdin='"Coffee\\nPaper"\n')
    assert code == 0 and got == {"name": "shopping", "rev": 1, "chars": 12, "created": True, "readers": []}
    code, got, _ = cli("agents", "notes", "communal", "write", "open", "--line", "--json", stdin='"x"\n')
    assert code == 0 and got["readers"] == "all"
    code, got, err = cli("agents", "notes", "communal", "write", "shopping", "--base", "1", "--was",
                         "theo", "--line", "--json", stdin='"x"\n')
    assert code == 3 and got["error"]["code"] == "changed" and got["error"]["readers"] == []
    code, got, err = cli("agents", "notes", "communal", "write", "shopping", "--base", "9", "--line",
                         "--json", stdin='"x"\n')
    assert code == 3 and "current rev 1" in err and err.startswith("conflict: ")
    code, got, _ = cli("agents", "notes", "communal", "write", "n", "--readers", "nobody", "--line",
                       "--json", stdin='"x"\n')
    assert code == 1 and got["error"]["code"] == "unknown-agent"
    _, got, _ = cli("agents", "notes", "communal", "list", "--json")
    assert got["shared_folder"] == str(shared_dir()) and {n["name"] for n in got["notes"]} == {
        "shopping", "open"}
    _, got, _ = cli("agents", "notes", "communal", "show", "shopping", "--json")
    assert got["readers"] == []


def test_a_new_note_defaults_to_every_agent_and_mode_is_private():
    share()
    f = shared_dir() / "plan.md"
    assert f.stat().st_mode & 0o777 == 0o600 and shared_dir().stat().st_mode & 0o777 == 0o700


# --- existing notes --------------------------------------------------------------------------------

def test_notes_from_before_are_read_and_left_as_they_are(as_agent):
    """A tree as an older build left it: reading it all, by every way in,
    changes no byte and makes no folder."""
    for home in ("theo", "communal"):
        notes.write(home, "n", "x", reader=ME)
        notes.append(home, "n", "y", reader=ME)
    assert not shared_dir().exists()

    def tree():
        return {str(p.relative_to(paths.DATA_DIR)): (p.read_bytes(), p.stat().st_mtime_ns)
                for p in paths.DATA_DIR.rglob("*") if p.is_file() and p.name != ".agentfs.lock"}
    before = tree()
    for who in ("main", *AGENTS):
        as_agent(who, "notes_list")
        as_agent(who, "notes_read", name="n")
        notes.index_for(who)
    notemoves.lanes(runtime.Config())
    notes.search("x", reader=ME)
    notes.history("communal", "n", reader=ME)
    assert tree() == before and not shared_dir().exists()


def test_the_scripts_run_as_programs(tmp_path):
    """agentfs.py and notemoves.py as `__main__`, where agentfs is imported
    twice: the errors of one are not the other's."""
    env = {**os.environ, "XDG_DATA_HOME": str(tmp_path / "x"), "XDG_CONFIG_HOME": str(tmp_path / "c"),
           "PYTHONDONTWRITEBYTECODE": "1", "HOME": str(tmp_path)}

    def run(script, *args, text=""):
        got = subprocess.run([sys.executable, str(ROOT / "daemon" / script), *args], env=env,
                             input=text, capture_output=True, text=True, timeout=60)
        assert "Traceback" not in got.stderr, got.stderr
        return got
    assert run("agentfs.py", "create", "theo").returncode == 0
    assert run("agentfs.py", "notes", "communal", "write", "n", "--readers", "@none", "--line",
               text='"x"\n').returncode == 0
    for script, args, text in (
            ("agentfs.py", ("notes", "communal", "write", "z", "--line", "--json"), "nope\n"),
            ("agentfs.py", ("notes", "communal", "version", "n", "--json"), ""),
            ("notemoves.py", ("readers", "communal", "nope", "none", "--json"), ""),
            ("notemoves.py", ("search", "--line", "--json"), "nope\n")):
        got = run(script, *args, text=text)
        err = json.loads(got.stdout)["error"]
        assert got.returncode == 1 and err["message"] and err["code"], (args, got.stderr)
        assert got.stderr.count("\n") == 1 and got.stderr.startswith("agentvoice ")
    d = tmp_path / "x/agentvoice/communal/shared-notes"
    d.chmod(0o500)
    if os.geteuid() != 0:
        (d / ".meta.json").write_text("{")
        got = run("agentfs.py", "trash", "theo", text="{}")
        assert got.returncode == 1 and "nothing was changed" in got.stderr
    d.chmod(0o700)
