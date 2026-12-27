"""agentvoice agents rename-ids (bug backlog): an agent's new id takes
everything kept under the old one, or nothing changes at all."""
from __future__ import annotations

import json
import os

import pytest

import agentfs
import paths
import permission_hook as hook
import rename_ids as r

OLD, NEW = "jarvis-ajc", "hazel"


@pytest.fixture
def home(tmp_path, monkeypatch):
    d = tmp_path / "data"
    monkeypatch.setattr(paths, "DATA_DIR", d)
    monkeypatch.setattr(paths, "AGENTS_DIR", d / "agents")
    monkeypatch.setattr(paths, "COMMUNAL_DIR", d / "communal")
    monkeypatch.setattr(paths, "CONFIG_DIR", tmp_path / "config")
    monkeypatch.setattr(paths, "RUNTIME_DIR", tmp_path / "run")
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))

    def put(path, value):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(value if isinstance(value, str) else json.dumps(value))
        path.chmod(0o600)
    put(d / "agents" / OLD / "role.md", "Answers questions.")
    put(d / "agents" / OLD / "notes" / ".meta.json", {"notes": {"a": {"author": OLD}}})
    put(d / "communal" / "notes" / ".meta.json", {"notes": {"b": {"author": OLD}}})
    put(d / "chats" / "aa.json", {
        "agent_id": OLD, "owner": OLD, "title": OLD, "participants": ["main", OLD],
        "shared_with": [OLD], "sessions": {OLD: {"id": "s1"}, "main": {"id": "s2"}},
        "exchanges": [{"agent_id": OLD, "heard": OLD, "reply": f"I am {OLD}"}]})
    put(d / "chats" / "bb.json", {"agent_id": "main"})
    put(d / "stats" / "2026-12-22.json", {"turns": {OLD: 3}})
    put(d / "audit.log", json.dumps({"from": OLD}) + "\n")
    put(tmp_path / "config" / "agent-env.json", {"version": 1, "agents": {OLD: {"A": "b"}}})
    put(tmp_path / "state" / "agentvoice" / "crew-layout.json", {"spots": {OLD: [1, 2]}})
    return d


def settings():
    return {"voiceAgents": [{"id": "sora", "name": "sora"},
                            {"id": OLD, "name": "hazel", "label": OLD, "skillsOff": ["x"]}],
            "crewLinks": [{"from": "sora", "to": OLD, "ask": True}],
            "crewQuarantine": [OLD], "communalOff": [OLD], "phrase": "hey computer"}


def tree(d):
    return {str(p.relative_to(d)): p.read_bytes() for p in d.rglob("*")
            if p.is_file() and "backups" not in p.parts}


def test_everything_kept_under_the_old_id_moves(home, tmp_path):
    s, saved = settings(), {}
    kept = r.apply(r.plan({OLD: NEW}, s), s, save=saved.__setitem__)
    assert saved["voiceAgents"][1] == {"id": NEW, "name": "hazel", "label": OLD, "skillsOff": ["x"]}
    assert saved["crewLinks"] == [{"from": "sora", "to": NEW, "ask": True}]
    assert saved["crewQuarantine"] == saved["communalOff"] == [NEW]
    assert set(saved) == {"voiceAgents", "crewLinks", "crewQuarantine", "communalOff"}
    chat = json.loads((home / "chats" / "aa.json").read_text())
    assert chat["agent_id"] == chat["owner"] == NEW and chat["participants"] == ["main", NEW]
    assert chat["sessions"] == {NEW: {"id": "s1"}, "main": {"id": "s2"}}
    # What somebody said is not an id, whatever the words are.
    assert chat["title"] == OLD and chat["exchanges"] == [
        {"agent_id": NEW, "heard": OLD, "reply": f"I am {OLD}"}]
    assert not (home / "agents" / OLD).exists()
    assert (home / "agents" / NEW / "role.md").read_text() == "Answers questions."
    for path in (home / "agents" / NEW / "notes" / ".meta.json", home / "communal" / "notes" / ".meta.json",
                 home / "stats" / "2026-12-22.json", tmp_path / "config" / "agent-env.json",
                 tmp_path / "state" / "agentvoice" / "crew-layout.json"):
        assert OLD not in path.read_text() and NEW in path.read_text(), path
        assert path.stat().st_mode & 0o777 == 0o600
    # The audit log says what happened, under the name it happened under.
    assert OLD in (home / "audit.log").read_text()
    assert kept.stat().st_mode & 0o777 == 0o700


def test_the_way_back_is_the_same_command_reversed(home):
    s, saved = settings(), {}
    before = {k: json.loads(v) for k, v in tree(home).items() if k.endswith(".json")}
    r.apply(r.plan({OLD: NEW}, s), s, save=saved.__setitem__)
    back = {}
    now = {**s, **saved}
    r.apply(r.plan({NEW: OLD}, now), now, save=back.__setitem__, backup_root=home / "backups" / "2")
    assert {**now, **back} == s
    assert {k: json.loads(v) for k, v in tree(home).items() if k.endswith(".json")} == before


@pytest.mark.parametrize("fail_at", [1, 2, 3, 4])
def test_a_failure_part_way_puts_everything_back(home, fail_at):
    s, saved, calls = settings(), {}, []
    before = tree(home)

    def save(key, value):
        calls.append(key)
        if len(calls) == fail_at:
            raise r.RenameError("omarchy said no")
        saved[key] = value
    with pytest.raises(r.RenameError, match="nothing was changed"):
        r.apply(r.plan({OLD: NEW}, s), s, save=save)
    assert tree(home) == before
    assert all(saved[k] == s[k] for k in saved)


@pytest.mark.parametrize("pairs, why", [
    (["jarvis-ajc"], "not OLD=NEW"), (["a=../b"], "not OLD=NEW"), (["a=main"], "kept for"),
    (["guide=a"], "kept for"), (["a=communal"], "kept for"), (["a=c", "b=c"], "twice"),
    (["a=b", "b=c"], "in one go")])
def test_a_bad_pair_is_refused(pairs, why):
    with pytest.raises(r.RenameError, match=why):
        r.parse(pairs)


def test_what_makes_it_unsafe_is_refused_before_anything_changes(home):
    before = tree(home)
    for ids, taken, why in (({"ghost": NEW}, (), "no agent"), ({OLD: "sora"}, (), "taken"),
                            ({OLD: NEW}, (NEW,), "taken")):
        with pytest.raises(r.RenameError, match=why):
            r.plan(ids, settings(), taken=taken)
    (home / "agents" / NEW).mkdir()
    with pytest.raises(r.RenameError, match="taken"):
        r.plan({OLD: NEW}, settings())
    (home / "agents" / NEW).rmdir()
    inbox = paths.RUNTIME_DIR / "crew" / "inbox" / f"{OLD}.jsonl"
    inbox.parent.mkdir(parents=True)
    inbox.write_text("{}\n")
    with pytest.raises(r.RenameError, match="message waiting"):
        r.plan({OLD: NEW}, settings())
    inbox.unlink()
    (home / "chats" / "cc.json").write_text(f"{OLD} not json")
    with pytest.raises(r.RenameError, match="not JSON"):
        r.plan({OLD: NEW}, settings())
    (home / "chats" / "cc.json").unlink()
    assert tree(home) == before


def shared(home, **notes):
    path = home / "communal" / "shared-notes" / ".meta.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"version": 1, "notes": {
        n: {"readers": ids, "readers_at": 1} for n, ids in notes.items()}}))
    return lambda: {n: e["readers"] for n, e in json.loads(path.read_text())["notes"].items()}


def test_killed_part_way_no_id_is_left_on_a_list(home, monkeypatch):
    """At every write, rename and setting: whoever has either id next must
    not find it on a note's list, unless the settings give it to this agent."""
    lists = shared(home, plan=[OLD, "sora"])
    s, seen, saved = settings(), [], {}
    real_write, real_rename = r._write, os.rename

    def look():
        now = lists()["plan"]
        mine = {a["id"] for a in saved.get("voiceAgents", s["voiceAgents"])}
        folder = {i for i in (OLD, NEW) if (home / "agents" / i).is_dir()}
        seen.append(now)
        assert set(now) - {"sora"} <= mine & folder

    def write(path, data):
        real_write(path, data)
        look()
    monkeypatch.setattr(r, "_write", write)
    monkeypatch.setattr(r.os, "rename", lambda a, b: (real_rename(a, b), look()))
    r.apply(r.plan({OLD: NEW}, s), s, save=lambda k, v: (saved.__setitem__(k, v), look()))
    assert ["sora"] in seen and sorted(lists()["plan"]) == sorted([NEW, "sora"])


def test_a_failure_at_the_last_write_never_lists_the_old_id_early(home, monkeypatch):
    lists = shared(home, plan=[OLD, "sora"])
    before = tree(home)
    s, saved, real, seen = settings(), {}, r._write, []

    def write(path, data):
        if path.parent.name == "shared-notes" and NEW.encode() in data:
            raise OSError(28, "No space left")
        real(path, data)
        if path.parent.name == "shared-notes" and OLD.encode() in data:
            seen.append((home / "agents" / OLD).is_dir() and
                        any(a["id"] == OLD for a in saved["voiceAgents"]))
    monkeypatch.setattr(r, "_write", write)
    with pytest.raises(r.RenameError, match="nothing was changed"):
        r.apply(r.plan({OLD: NEW}, s), s, save=saved.__setitem__)
    assert seen == [True] and tree(home) == before and lists()["plan"] == [OLD, "sora"]


def test_a_new_id_that_wrote_some_of_a_note_before_leaves_the_record_whole(home):
    """Named twice, it would read as damaged and close every note there."""
    import notes
    path = home / "communal" / "shared-notes" / ".meta.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"version": 1, "notes": {"k": {
        "rev": 1, "author": "you", "at": 1, "hash": "0" * 16, "tainted": False, "locked": False,
        "readers": [OLD], "readers_at": 1, "writers": [NEW, OLD, "?"]}}}))
    assert notes._load_meta(path.parent)
    s = settings()
    r.apply(r.plan({OLD: NEW}, s), s, save=lambda k, v: None)
    e = notes._load_meta(path.parent)["k"]
    assert e["readers"] == [NEW] and sorted(e["writers"]) == ["?", NEW]


def test_a_record_too_large_to_read_back_is_refused(home, monkeypatch):
    shared(home, plan=[OLD])
    monkeypatch.setattr(r.agentfs, "READ_CAP", max(
        len(p.read_bytes()) for p in home.rglob("*.json")) + 5)
    with pytest.raises(r.RenameError, match="too large"):
        r.plan({OLD: "a" * 48}, settings())


def test_an_id_an_application_agent_claims_is_taken_approved_now_or_not(monkeypatch):
    class Cfg:
        def app_ids(self): return frozenset(), frozenset()
        def app_claimed(self, i): return i == "lapsed"
    monkeypatch.setattr(r.agentfs, "_approval", lambda i: None if i == "unsure" else "")
    assert r._taken({"a": "lapsed", "b": "unsure", "c": "free"}, Cfg()) == {"lapsed", "unsure"}


def test_an_application_agents_approval_is_never_rewritten(home):
    with pytest.raises(r.RenameError, match="approval"):
        r.plan({OLD: NEW}, {**settings(), "appAgentApprovals": [{"id": OLD}]})


def test_a_rename_gives_no_link_nobody_drew(home):
    """It writes crewLinks, so: the same links, abilities and all, with the
    one id changed, and nothing added."""
    s = settings()
    new = r.plan({OLD: NEW}, s)["settings"]["crewLinks"]
    assert r.swap(new, {NEW: OLD}) == s["crewLinks"]


def test_it_does_not_run_beside_the_daemon(home, monkeypatch, capsys):
    monkeypatch.setattr(r, "service_running", lambda: True)
    before = tree(home)
    assert r.main([f"{OLD}={NEW}", "--apply"]) == 1
    assert "stop Agent Voice first" in capsys.readouterr().err
    assert tree(home) == before


@pytest.mark.parametrize("said, running", [("active", True), ("activating", True), ("deactivating", True),
                                           ("inactive", False), ("failed", False), ("", True)])
def test_anything_but_a_clear_no_counts_as_running(said, running, monkeypatch):
    monkeypatch.setattr(r.subprocess, "run",
                        lambda *a, **k: type("Done", (), {"stdout": said + "\n"})())
    assert r.service_running() is running


def test_an_agent_is_asked_about_it():
    for cmd in ("agentvoice agents rename-ids a=b --apply", "python3 daemon/rename_ids.py a=b --apply"):
        assert hook.orders_write("Bash", {"command": cmd}), cmd
