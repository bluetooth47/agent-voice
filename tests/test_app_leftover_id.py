"""A manifest that takes the id of an agent removed before inherits nothing
(FXB 6).

Traced: removing a voice agent (the Agents page, AgentFolders.remove) drops
its settings entry and moves its folder to the trash, and nothing more. Its
Crew map links stay, by design: crew_links reads an id nobody has as an
agent removed, matching nothing, and `crew check` keeps such a link as
saved, so Restore brings the agent back linked. A hand edit of the list
leaves its folder in the agents' folders too. So a manifest that later took
that id would, once approved, have those links count as its own (crew_links
reads a link by id) and the folder as its own (its notes live there).

Pruning on removal would end Restore's links and needs the page; so the
manifest is refused instead, with a fixed sentence saying what to do, until
the leftovers are gone. An application agent's own links and notes folder
(it has an approval entry) are never leftovers. Unsure refuses. On
test_app_running's world (scratch manifests, no `claude`).
"""
from __future__ import annotations

import io
import os

import pytest

import appagents
import crew_links
import runtime
from test_app_running import LINK, approve, put, world, write  # noqa: F401

APP = "web-agent"
VOICE = {"id": APP, "name": "helper", "label": "Helper", "agent": "claude", "enabled": True}


@pytest.fixture
def agents_dir(tmp_path, monkeypatch):
    import paths
    d = tmp_path / "agents"
    d.mkdir()
    monkeypatch.setattr(paths, "AGENTS_DIR", d)
    return d


def listed(agent_id=APP):
    return runtime.Config().app_view().listing.get(agent_id)


def checked(world):
    return runtime._check_manifest(str(world.root / APP), runtime.Config())


def test_a_removed_voice_agents_links_are_not_inherited(world, agents_dir):
    """The whole trace: a voice agent with a link, removed as the page
    removes it (its entry gone, its folder in the trash), and a manifest
    with its id. Mutation: drop the `m["id"] in left_links` refusal in
    appagents._claims, and the manifest is valid, approvable, and once
    approved the main agent reaches it along the removed agent's link."""
    write(world, voiceAgents=[VOICE], crewLinks=[LINK])
    put(world)
    assert "a voice agent's" in " ".join(listed().problems)
    write(world, voiceAgents=[])                    # removed; its link stays
    a = listed()
    assert not a.ok
    assert a.problems == [appagents.LEFTOVER_LINKS.format(id=APP)]
    assert "agentvoice app revoke web-agent" in a.problems[0]
    got = checked(world)
    assert not got["ok"] and got["problems"] == a.problems, "app check says the same"
    apps, held = runtime.Config().app_ids()
    assert APP not in apps
    crew = crew_links.Crew.from_raw([LINK], [], apps=apps, held=held)
    assert not crew.abilities("main", APP), "nothing reaches it along the old link"
    # `app revoke` drops the link (the manifest's folder is its claim), and
    # then it is an ordinary manifest that can be approved.
    out, err = io.StringIO(), io.StringIO()
    setter = (lambda key, value: write(world, **{key: value}) or "")
    assert runtime._revoke(APP, out, err, runtime.Config(), setter) == 0, err.getvalue()
    assert world.values["crewLinks"] == []
    assert listed().ok
    approve(world)
    assert listed().approved


def test_a_link_either_way_is_a_leftover(world, agents_dir):
    put(world)
    write(world, crewLinks=[{"from": APP, "to": "main", "allow": ["ask"], "askFirst": False}])
    assert listed().problems == [appagents.LEFTOVER_LINKS.format(id=APP)]


def test_an_approved_agents_own_links_are_its_own(world, agents_dir):
    """Links survive a re-approval: an id with an approval entry, approved
    now or waiting after an edit, holds its links. Mutation: drop
    `| self._approval_ids()` from `held` in Config._leftover_ids, and its
    own link refuses it."""
    put(world)
    approve(world)
    write(world, crewLinks=[LINK])
    a = listed()
    assert a.ok and a.approved, a.problems
    # Edited: waiting for approval again, its links still its own.
    put_again = world.root / APP / "instructions.md"
    put_again.write_text(put_again.read_text() + "\nOne more line.\n")
    a = listed()
    assert a.ok and not a.approved, a.problems


def test_a_removed_agents_folder_is_not_inherited(world, agents_dir):
    """A hand edit of the list leaves the voice agent's folder (with its
    notes) where an application agent's notes would go. Mutation: drop
    the `m["id"] in left_folders` refusal, and the manifest is valid."""
    (agents_dir / APP / "notes").mkdir(parents=True)
    put(world)
    a = listed()
    assert a.problems == [appagents.LEFTOVER_FOLDER.format(id=APP)]
    assert "Folders with no agent" in a.problems[0]
    assert checked(world)["problems"] == a.problems
    # Its own notes folder, once approved, is its own.
    (agents_dir / APP / "notes").rmdir()
    (agents_dir / APP).rmdir()
    approve(world)
    (agents_dir / APP / "notes").mkdir(parents=True)
    assert listed().approved
    # A voice agent's own folder and a hidden one (the trash) are no one's leftovers.
    write(world, voiceAgents=[{**VOICE, "id": "sora", "name": "sora"}])
    (agents_dir / "sora").mkdir()
    (agents_dir / ".trash").mkdir()
    assert runtime.Config()._leftover_ids({"main", "sora"})["folders"] == []


def test_what_cannot_be_read_refuses_only_the_unapproved(world, agents_dir, monkeypatch):
    """Unsure is a refusal, never an inheritance: links that are not a list,
    or agents' folders that cannot be listed, refuse a manifest with no
    approval entry; an approved one keeps going (crew_links closes the
    links themselves)."""
    put(world)
    write(world, crewLinks={"not": "a list"})
    a = listed()
    assert a.problems == [appagents.LEFTOVER_UNREAD.format(why="the Crew map's links cannot "
                                                                "be read")]
    write(world, crewLinks=[])
    approve(world)
    write(world, crewLinks={"not": "a list"})
    assert listed().approved
    shut = agents_dir / "shut"
    shut.mkdir(mode=0)
    import paths
    monkeypatch.setattr(paths, "AGENTS_DIR", shut)
    try:
        if os.access(shut, os.R_OK):
            pytest.skip("running as a user who reads a mode-0 folder (root)")
        write(world, crewLinks=[])
        left = runtime.Config()._leftover_ids({"main"})
        assert left["why"] == "the agents' folders cannot be listed", left
        assert listed().approved, "an approved one keeps going"
    finally:
        shut.chmod(0o700)


def _setter(world):
    return lambda key, value: write(world, **{key: value}) or ""


def trashed(agents_dir, agent_id=APP):
    """The trash entries of `agent_id` (runtime.trash_app_folder's names)."""
    t = agents_dir / ".trash"
    return sorted(p.name for p in t.iterdir() if p.name.startswith(agent_id + "-")) \
        if t.is_dir() else []


def test_revoked_notes_go_to_the_trash_and_approved_again_starts_fresh(world, agents_dir):
    """G1 (the person, 2026-12-21; it replaces FXB round 1's record): revoke
    drops the approval and moves the agent's own folder (its notes) into
    the trash, whole, so approving it again starts with a fresh folder and
    no leftover refuses it. Mutation: drop the `trash_app_folder(agent_id)`
    call in _revoke_locked, and the re-approval is refused with
    LEFTOVER_FOLDER."""
    put(world)
    approve(world)
    note = agents_dir / APP / "notes" / "plan.md"
    note.parent.mkdir(parents=True)
    note.write_text("kept")
    out, err = io.StringIO(), io.StringIO()
    assert runtime._revoke(APP, out, err, runtime.Config(), _setter(world)) == 0, err.getvalue()
    (name,) = trashed(agents_dir)
    assert f".trash/{name}" in out.getvalue()
    assert not (agents_dir / APP).exists()
    assert (agents_dir / ".trash" / name / "notes" / "plan.md").read_text() == "kept"
    a = listed()
    assert a.ok and not a.approved, a.problems
    approve(world)
    assert listed().approved
    assert not (agents_dir / APP).exists(), "a fresh folder, made when it first needs one"


def test_a_revoke_killed_after_the_approval_went_gives_the_id_to_nobody(world, agents_dir, monkeypatch):
    """Its folder and its notes are still there: the id cannot be approved
    until the revoke is run again, which then finishes."""
    put(world)
    approve(world)
    note = agents_dir / APP / "notes" / "plan.md"
    note.parent.mkdir(parents=True)
    note.write_text("kept")
    with monkeypatch.context() as m:
        m.setattr(runtime, "_unshare", lambda i: (_ for _ in ()).throw(KeyboardInterrupt))
        with pytest.raises(KeyboardInterrupt):
            runtime._revoke(APP, io.StringIO(), io.StringIO(), runtime.Config(), _setter(world))
    a = listed()
    assert not a.ok and not a.approved and "still among" in str(a.problems)
    out, err = io.StringIO(), io.StringIO()
    assert runtime._revoke(APP, out, err, runtime.Config(), _setter(world)) == 0, err.getvalue()
    (name,) = trashed(agents_dir)
    assert name in out.getvalue() and not (agents_dir / APP).exists()
    approve(world)
    assert listed().approved


def test_removed_and_put_back_is_not_refused(world, agents_dir):
    """`app remove` (revoke, then the manifest to the trash) and the same
    manifest put back: its own notes folder is no leftover."""
    put(world)
    approve(world)
    (agents_dir / APP / "notes").mkdir(parents=True)
    out, err = io.StringIO(), io.StringIO()
    assert runtime._remove(APP, out, err, runtime.Config(), _setter(world)) == 0, err.getvalue()
    assert listed() is None
    put(world)
    a = listed()
    assert a.ok, a.problems
    approve(world)
    assert listed().approved


def test_a_folder_made_since_under_the_name_is_a_leftover(world, agents_dir):
    """After a revoke the agent's folder is in the trash; one made under the
    name since (a voice agent's, removed by hand) is someone else's and is
    refused. Mutation: in _leftover_ids leave out folders, and it is
    inherited."""
    put(world)
    approve(world)
    (agents_dir / APP).mkdir()
    out, err = io.StringIO(), io.StringIO()
    assert runtime._revoke(APP, out, err, runtime.Config(), _setter(world)) == 0, err.getvalue()
    assert len(trashed(agents_dir)) == 1
    (agents_dir / APP).mkdir()                # the voice agent's, made since
    assert listed().problems == [appagents.LEFTOVER_FOLDER.format(id=APP)]


def test_a_plain_file_is_no_ones_folder(world, agents_dir):
    """Only folders count (a plain file under the name is nobody's folder,
    and agentfs refuses a link as one). Mutation: drop the is_dir test."""
    put(world)
    (agents_dir / APP).write_text("not a folder")
    assert listed().ok, listed().problems


def test_a_reading_of_ids_alone_lists_no_folders(world, agents_dir, monkeypatch):
    """_app_taken(leftover=False) is for callers that read only "ids".
    Mutation: ignore the flag, and the folders are listed."""
    listed_dirs = []
    real = runtime.os.scandir

    def watched(path):
        listed_dirs.append(str(path))
        return real(path)
    monkeypatch.setattr(runtime.os, "scandir", watched)
    taken = runtime.Config()._app_taken(leftover=False)
    assert "leftover" not in taken and str(agents_dir) not in listed_dirs
    runtime.Config()._app_taken()
    assert str(agents_dir) in listed_dirs


def test_a_folder_adopted_after_a_remove_is_a_leftover_again(world, agents_dir):
    """`app remove` moves the agent's notes folder to the trash; a voice
    agent then made with that id makes a folder of its own and writes in
    it, and is removed by hand. The manifest put back must not inherit
    what the voice agent wrote. Mutation: in _leftover_ids leave out
    folders, and it does."""
    put(world)
    approve(world)
    notes = agents_dir / APP / "notes"
    notes.mkdir(parents=True)
    (notes / "plan.md").write_text("the app agent's")
    out, err = io.StringIO(), io.StringIO()
    assert runtime._remove(APP, out, err, runtime.Config(), _setter(world)) == 0, err.getvalue()
    assert len(trashed(agents_dir)) == 1 and not (agents_dir / APP).exists()
    # The voice agent's turn: a folder of its own, its own note in it.
    write(world, voiceAgents=[VOICE])
    notes.mkdir(parents=True)
    (notes / "voice.md").write_text("the voice agent's")
    write(world, voiceAgents=[])                    # removed by a hand edit
    put(world)
    assert listed().problems == [appagents.LEFTOVER_FOLDER.format(id=APP)]


def test_a_refused_revoke_moves_nothing(world, agents_dir):
    """The folder moves only once the revoke's own writes are done.
    Mutation: call trash_app_folder before the writes (at the snapshot),
    and a revoke whose write fails has moved the notes away."""
    put(world)
    approve(world)
    (agents_dir / APP / "notes").mkdir(parents=True)
    write(world, crewLinks=[LINK])
    out, err = io.StringIO(), io.StringIO()
    assert runtime._revoke(APP, out, err, runtime.Config(), lambda k, v: "no") == 1
    assert listed().approved, "nothing was revoked"
    assert (agents_dir / APP / "notes").is_dir()
    assert trashed(agents_dir) == []
