"""daemon/appagents.py (E1a): manifests listed, read, checked, fingerprinted
and compared with an approval, and the adapter support table.

Every manifest here lives in a scratch manifests folder; HOME is a scratch
folder too, so the edit-path rules judge a home the test made. Nothing reads
or writes the real settings, the real tool key or a real skill folder.
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
import runpy
import shutil
import stat
import unicodedata
from pathlib import Path

import pytest

import appagents

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs" / "app-agents"
EXAMPLES = DOCS.parent.parent / "tests" / "fixtures" / "app-agents" / "v1"
KEY = b"k" * 32
OTHER_KEY = b"q" * 32
AT = "2026-12-19T10:00:00Z"


# --- fixtures -------------------------------------------------------------------

@pytest.fixture(autouse=True)
def _home(tmp_path, monkeypatch):
    home = tmp_path / "home"
    (home / "Documents").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    return home


@pytest.fixture
def home(_home):
    return _home


@pytest.fixture
def root(tmp_path):
    r = tmp_path / "config" / "agentvoice" / "app-agents"
    r.mkdir(parents=True)
    return r


@pytest.fixture
def installed(tmp_path):
    """Where `installed` skills are found, and a finder for them."""
    base = tmp_path / "installed"
    skill = base / "sample-design"
    (skill / "refs").mkdir(parents=True)
    (skill / "SKILL.md").write_text("---\nname: sample-design\ndescription: d\n---\nbody\n")
    (skill / "refs" / "colour.md").write_text("calm\n")
    return base


def _finder(base):
    return lambda name: ((base / name, "") if (base / name).exists()
                         else (None, appagents.NOT_FOUND))


def _load(root, approvals=(), installed=None, **kw):
    kw.setdefault("key", KEY)
    kw.setdefault("claude_home", root.parent.parent / "claude")
    if "find_skill" not in kw:
        kw["find_skill"] = _finder(installed) if installed else _finder(root / "none")
    return appagents.load_all(root, approvals, **kw)


def _example(name: str) -> dict:
    return json.loads((EXAMPLES / name / "manifest.json").read_text())


def _put(root: Path, name: str, manifest=None, files=None, raw: bytes | None = None,
         example: str | None = None) -> Path:
    """An agent folder `name`: an example copied, then `manifest` (a dict,
    or `raw` bytes) and `files` (relative path -> text) written over it."""
    folder = root / name
    if example:
        shutil.copytree(EXAMPLES / example, folder)
    folder.mkdir(exist_ok=True)
    if raw is not None:
        (folder / "manifest.json").write_bytes(raw)
    elif manifest is not None:
        (folder / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False))
    for rel, text in (files or {}).items():
        p = folder / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    return folder


def _web(**changes) -> dict:
    m = _example("web-agent")
    m.update(changes)
    return m


def _entry(agent, at=AT) -> dict:
    """An approval entry as the tab writes it (G1 item 2), for `agent` as read."""
    return {"id": agent.id, "fingerprint": agent.fingerprint, "parts": agent.parts,
            "approved": agent.manifest, "level": agent.manifest["level"], "listen": True,
            "program": "", "model": "", "effort": "", "at": at}


def _own_skill_agent(root, name="helper"):
    m = _web(id=name, name="Helper", wakePhrase="helper agent",
             job="Helps with one small thing and says so plainly.",
             skills=[{"name": "tidy", "from": "own"}])
    return _put(root, name, m, files={
        "instructions.md": "Be brief.\n",
        "skills/tidy/SKILL.md": "---\nname: tidy\ndescription: d\n---\n",
        "skills/tidy/notes/one.md": "one\n"})


# --- the schema -----------------------------------------------------------------

def test_the_schema_held_is_the_frozen_schema():
    """Compared by JSON type as well as value (1 is not true), as the
    module compares."""
    text = (DOCS / "manifest.schema.json").read_text()
    assert appagents._same(appagents._json(text), appagents._json(appagents.SCHEMA_TEXT))
    assert appagents._same(appagents.SCHEMA, appagents._json(text))
    drift = appagents.SCHEMA_TEXT.replace('"uniqueItems": true', '"uniqueItems": 1', 1)
    assert appagents._json(drift) == appagents._json(text)        # == cannot tell
    assert not appagents._same(appagents._json(drift), appagents._json(text))


def test_a_schema_keyword_it_cannot_judge_refuses_every_manifest(monkeypatch):
    bad = appagents.SCHEMA_TEXT.replace('"uniqueItems": true', '"uniqueItemz": true', 1)
    monkeypatch.setattr(appagents, "SCHEMA_TEXT", bad)
    monkeypatch.setattr(appagents, "SCHEMA", appagents._load_schema())
    assert appagents.SCHEMA is None
    assert appagents.schema_errors(_example("web-agent"))
    assert appagents.edit_path_refusal("~/Documents/INDEX.md")


#: The stand-in's own cases (tests/test_app_agent_manifests.py): this module
#: must refuse exactly what docs/app-agents/schema_check.py refuses.
_STANDIN = runpy.run_path(str(ROOT / "tests" / "test_app_agent_manifests.py"))
_CHECK = runpy.run_path(str(DOCS / "schema_check.py"))
_SCHEMA = _CHECK["load_schema"]()


def _standin_case(table, case):
    entry = table[case]
    if isinstance(entry, tuple):
        return entry
    return ("file-agent" if table is _STANDIN["BROKEN"] else "web-agent", entry)


@pytest.mark.parametrize("table,case",
                         [("BROKEN", c) for c in sorted(_STANDIN["BROKEN"])]
                         + [("GOOD", c) for c in sorted(_STANDIN["GOOD"])])
def test_the_schema_check_agrees_with_the_stand_in(table, case):
    t = _STANDIN[table]
    base, breaks = _standin_case(t, case)
    value = _STANDIN["_apply"](_example(base), breaks)
    theirs = _CHECK["errors"](copy.deepcopy(value), _SCHEMA, _SCHEMA)
    mine = appagents.schema_errors(copy.deepcopy(value))
    assert bool(mine) == bool(theirs) == (table == "BROKEN"), (mine, theirs)


# --- valid ----------------------------------------------------------------------

def test_the_three_examples_are_valid_and_fingerprinted(root, installed):
    for name in ("file-agent", "web-agent", "visualizer"):
        _put(root, name, example=name)
    listing = _load(root, installed=installed)
    assert listing.problem == ""
    assert [a.id for a in listing.agents] == ["file-agent", "visualizer", "web-agent"]
    for a in listing.agents:
        assert a.problems == [], (a.id, a.problems)
        assert a.ok and len(a.fingerprint) == 32
        assert set(a.parts) == {"manifest", "instructions", "skills"}
        assert not a.approved and a.why_unapproved == "you have not approved it"
    vis = listing.get("visualizer")
    assert vis.skills[0].folder == str((installed / "sample-design").resolve())
    assert [f[0] for f in vis.skills[0].files] == ["SKILL.md", "refs/colour.md"]


def test_a_missing_folder_is_no_agents_and_no_reason(tmp_path):
    listing = _load(tmp_path / "nowhere" / "agentvoice" / "app-agents")
    assert listing.agents == [] and listing.problem == ""


def test_the_trash_folder_is_not_an_agent_and_a_stray_name_is_refused(root):
    _put(root, "web-agent", example="web-agent")
    (root / ".trash" / "old-1").mkdir(parents=True)
    (root / "Web Agent").mkdir()
    listing = _load(root)
    assert [a.id for a in listing.valid()] == ["web-agent"]
    stray = listing.get("Web Agent")
    assert stray and "not an id" in stray.problems[0]
    assert listing.get(".trash") is None


# --- malformed ------------------------------------------------------------------

_WEB = (EXAMPLES / "web-agent" / "manifest.json").read_bytes()

MALFORMED = {
    "not JSON": (b"{nope", "cannot be read as JSON"),
    "a key given twice": (_WEB.replace(b'"level": "trusted",',
                                       b'"level": "trusted", "level": "ask",'), "given twice"),
    "a key given twice inside model": (_WEB.replace(b'"effort": "low"',
                                                    b'"effort": "low", "effort": "max"'),
                                       "given twice"),
    "NaN": (_WEB.replace(b'"maxChars": 1200', b'"maxChars": NaN'), "not a JSON number"),
    "format 1.0": (_WEB.replace(b'"manifest": 1', b'"manifest": 1.0'), "manifest"),
    "a key no manifest has": (_WEB.replace(b'"notes": "none"', b'"notes": "none", "x": 1'),
                              "a key no manifest has"),
    "larger than 8 KiB": (_WEB.replace(b'"notes": "none"',
                                       b'"$schema": "' + b"a" * 9000 + b'", "notes": "none"'),
                          "larger than 8192 bytes"),
    "not UTF-8": (_WEB.replace(b"Web agent", b"Web \xff agent"), "cannot be read as JSON"),
    "a byte-order mark": (b"\xef\xbb\xbf" + _WEB, "cannot be read as JSON"),
    "nested ten thousand deep": (b"[" * 4000 + b"]" * 4000, "manifest"),
    "a list": (b"[]", "must be an object"),
    "no reply": (json.dumps({k: v for k, v in json.loads(_WEB).items()
                             if k != "reply"}).encode(), "missing reply"),
}


@pytest.mark.parametrize("case", sorted(MALFORMED))
def test_a_malformed_manifest_is_refused_with_a_reason(root, case):
    raw, said = MALFORMED[case]
    _put(root, "web-agent", raw=raw, files={"instructions.md": "x"})
    _put(root, "file-agent", example="file-agent")
    listing = _load(root)
    bad = listing.get("web-agent")
    assert not bad.ok and bad.problems
    assert any(said in p for p in bad.problems), bad.problems
    assert bad.fingerprint == ""
    assert not appagents.is_approved(bad, [{"id": "web-agent", "fingerprint": "0" * 32}])
    # The others still load.
    assert listing.get("file-agent").ok


CHECK_RULES = {
    "folder name not the id": (lambda m: m.update(id="other-agent"), "folder name is not the id"),
    "a skill named twice": (lambda m: m.update(skills=[{"name": "x", "from": "own"},
                                                        {"name": "x", "from": "builtin"}]),
                            "named twice"),
    "an mcp change whose tool is not in tools": (
        lambda m: m.update(changes=[{"tool": "mcp:blender", "what": "Edits scenes."}]),
        "uses a tool it does not have"),
    "an own skill naming a plugin": (lambda m: m.update(skills=[{"name": "p:x", "from": "own"}]),
                                     "names a plugin"),
    "excluded paths with shell": (lambda m: m.update(excludedPaths={}, tools=["read", "shell"]),
                                  "must be one of read, edit, web"),
    "a reply cap over the ceiling": (lambda m: m["reply"].update(maxChars=2001), "maxChars"),
}


@pytest.mark.parametrize("case", sorted(CHECK_RULES))
def test_a_rule_the_schema_cannot_say_is_refused(case):
    change, said = CHECK_RULES[case]
    m = _example("web-agent")
    change(m)
    probs = appagents.manifest_problems(m, "web-agent")
    assert any(said in p for p in probs), probs


def test_a_reply_cap_over_the_ceiling_is_refused_by_the_check_itself(monkeypatch):
    """The schema holds 2000 too; this holds the module's own rule."""
    monkeypatch.setattr(appagents, "REPLY_CEILING", 1000)
    probs = appagents.manifest_problems(_example("web-agent"), "web-agent")
    assert probs == ["the reply cap is over 1000 characters"]


def test_the_ceilings_agree_with_the_code_they_name():
    import agentfs
    import collab
    import runtime
    assert appagents.REPLY_CEILING == collab.REPORT_MAX
    assert appagents.SKILL_FILES_MAX == agentfs.SKILL_FILES_MAX
    assert appagents.SKILL_BYTES_MAX == agentfs.SKILL_BYTES_MAX
    assert appagents._CONTROL.pattern == runtime._CONTROL.pattern
    assert set(runtime.RESERVED_IDS) <= set(appagents.RESERVED_IDS)
    assert appagents.SCHEMA["properties"]["reply"]["properties"]["maxChars"]["maximum"] \
        == appagents.REPLY_CEILING


@pytest.mark.parametrize("name", ["you", "YOU", " you ", "Me", "person", "The  Person",
                                  "main", "Guide", "communal", "Agent Voice"])
def test_a_name_that_reads_as_someone_else_is_refused(name):
    m = _web(name=name)
    probs = appagents.manifest_problems(m, "web-agent")
    assert any("reads as someone else" in p for p in probs), probs


def test_a_name_another_agent_has_is_refused_when_told():
    assert appagents.name_refusal("Theo", ["theo"])
    assert appagents.name_refusal("Theo") == ""


def test_the_instructions_are_held_to_4000_characters_as_read(root):
    _put(root, "web-agent", example="web-agent", files={"instructions.md": "a" * 4000})
    a = _load(root).get("web-agent")
    assert a.ok and len(a.instructions) == 4000
    # Spaces trimmed later still count: the limit is on the file as read.
    _put(root, "web-agent", files={"instructions.md": "a" * 3990 + " " * 11})
    assert "longer than 4000" in _load(root).get("web-agent").problems[0]


def test_instructions_that_are_not_utf8_are_refused(root):
    folder = _put(root, "web-agent", example="web-agent")
    (folder / "instructions.md").write_bytes(b"caf\xe9")
    assert "not UTF-8" in _load(root).get("web-agent").problems[0]


@pytest.mark.parametrize("missing", ["instructions.md", "private-paths"])
def test_a_named_file_that_is_missing_is_refused(root, missing):
    _put(root, "file-agent", example="file-agent")
    (root / "file-agent" / missing).unlink()
    a = _load(root).get("file-agent")
    assert not a.ok and "missing" in a.problems[0]


def test_an_ignore_file_that_takes_a_pattern_away_is_refused(root):
    _put(root, "file-agent", example="file-agent",
         files={"private-paths": "~/Documents/private/\n  !.env\n"})
    a = _load(root).get("file-agent")
    assert not a.ok and "starting with !" in a.problems[0]


# --- edit paths (G1 item 4) -----------------------------------------------------

REFUSED_PATHS = ["~/*", "~/.*", "/*/**", "~/**/*", "~/*/**", "/home/someone/**", "/home/**",
                 "~/./**", "~//**", "~/.bashrc", "~/.local/bin/**", "~/Documents/\\../.ssh/x",
                 "~/bin/**", "~/Projects/x/.git/hooks/pre-commit",
                 "~/Projects/app/[.]git/hooks/pre-commit", "~/Projects/app/?envrc",
                 "~/Documents/model.joblib"]


@pytest.mark.parametrize("pattern", REFUSED_PATHS)
def test_an_edit_path_that_is_too_wide_is_refused(pattern):
    why = appagents.edit_path_refusal(pattern)
    assert why and len(why) > 10
    m = _example("file-agent")
    m["changes"][0]["paths"] = [pattern]
    assert appagents.manifest_problems(m, "file-agent")


@pytest.mark.parametrize("pattern", ["~/Documents/INDEX.md", "~/Pictures/agent-visuals/**",
                                     "~/Documents/*/notes/**/*.md"])
def test_an_edit_path_that_names_its_folder_is_accepted(pattern):
    assert appagents.edit_path_refusal(pattern) == ""


def test_an_edit_path_whose_first_folder_is_a_link_to_a_hidden_one_is_refused(home):
    (home / ".ssh").mkdir()
    (home / "keys").symlink_to(home / ".ssh")
    why = appagents.edit_path_refusal("~/keys/config")
    assert "hidden folder" in why


def test_an_edit_path_through_a_link_out_of_home_is_refused(home, tmp_path):
    (tmp_path / "elsewhere").mkdir()
    (home / "Out").symlink_to(tmp_path / "elsewhere")
    assert "outside your home" in appagents.edit_path_refusal("~/Out/**")


def test_an_edit_path_through_a_link_to_home_is_refused(home):
    (home / "Back").symlink_to(home)
    assert appagents.edit_path_refusal("~/Back/**")


def test_an_edit_path_through_a_link_into_a_guarded_folder_is_refused(home, monkeypatch):
    cfg = home / "config"
    monkeypatch.setenv("XDG_CONFIG_HOME", str(cfg))
    (cfg / "agentvoice").mkdir(parents=True)
    (home / "Docs").symlink_to(cfg / "agentvoice")
    assert "own folders or settings" in appagents.edit_path_refusal("~/Docs/x.md")


def test_an_edit_path_under_a_visible_config_home_reaching_the_orders_is_refused(
        home, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(home / "config"))
    # ~/config itself only sits above the orders: an ancestor is refused too.
    for p in ("~/config/agentvoice/app-agents/x/manifest.json", "~/config/**", "~/config/*",
              "~/config", "~/config/omarchy/shell.json"):
        assert appagents.edit_path_refusal(p), p
    assert appagents.edit_path_refusal("~/config/notes/x.md") == ""


def test_an_edit_path_that_is_only_an_ancestor_of_a_guarded_folder_is_refused(
        home, monkeypatch):
    """A runtime folder moved under home has nothing in RUNS_CODE beneath it,
    so only the ancestor rule refuses ~/run (G1 item 4, rule 2)."""
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(home / "run"))
    assert "own folders or settings" in appagents.edit_path_refusal("~/run")
    assert appagents.edit_path_refusal("~/run/other.txt") == ""


XDG_RUNS_CODE = ["~/config/systemd/user/x.service", "~/config/autostart/**", "~/config/hypr/**",
                 "~/config/environment.d/x.conf", "~/config/fish/**", "~/config/git/**",
                 "~/config/uwsm/**", "~/data/systemd/user/**", "~/data/dbus-1/services/x.service",
                 "~/data/applications/x.desktop"]


@pytest.mark.parametrize("pattern", XDG_RUNS_CODE)
def test_runs_code_follows_xdg(home, monkeypatch, pattern):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(home / "config"))
    monkeypatch.setenv("XDG_DATA_HOME", str(home / "data"))
    why = appagents.edit_path_refusal(pattern)
    assert "RUNS_CODE" in why, why


def test_a_folder_on_path_under_home_runs_code(home, monkeypatch):
    monkeypatch.setenv("PATH", f"/usr/bin:{home}/Projects/tools/bin")
    assert "RUNS_CODE" in appagents.edit_path_refusal("~/Projects/**")
    assert "RUNS_CODE" in appagents.edit_path_refusal("~/Projects/tools/bin/x")
    assert appagents.edit_path_refusal("~/Projects/other/x.md") == ""


def test_a_path_rule_that_cannot_be_judged_refuses(monkeypatch):
    def broken(*a, **k):
        raise OSError("no")
    monkeypatch.setattr(appagents, "_guarded", broken)
    assert "cannot be judged" in appagents.edit_path_refusal("~/Documents/INDEX.md")


# --- duplicates -----------------------------------------------------------------

def test_a_second_manifest_with_a_taken_wake_phrase_is_refused(root):
    _put(root, "web-agent", example="web-agent")
    _put(root, "zz-web", _web(id="zz-web", name="Other", job="Something else entirely, said once."),
         files={"instructions.md": "x"})
    listing = _load(root)
    assert listing.get("web-agent").ok
    later = listing.get("zz-web")
    assert not later.ok and "wake phrase “web agent” is taken by web-agent" in later.problems[0]


def test_the_very_same_job_line_is_refused_however_it_is_spelled(root):
    _put(root, "web-agent", example="web-agent")
    job = _example("web-agent")["job"]
    _put(root, "zz-web", _web(id="zz-web", name="Other", wakePhrase="other agent",
                              job="  " + job.upper().replace(" ", "  ")),
         files={"instructions.md": "x"})
    later = _load(root).get("zz-web")
    assert not later.ok and "the same job as web-agent" in later.problems


def test_an_approved_agent_keeps_its_wake_phrase_against_an_earlier_id(root):
    _put(root, "zz-web", _web(id="zz-web", name="Other", job="Something else entirely, said once."),
         files={"instructions.md": "x"})
    first = _load(root).get("zz-web")
    _put(root, "web-agent", example="web-agent")
    listing = _load(root, [_entry(first)])
    assert listing.get("zz-web").approved
    assert "taken by zz-web" in listing.get("web-agent").problems[0]


def test_an_edited_agent_does_not_take_a_phrase_from_an_approved_one(root):
    _put(root, "aa-web", _web(id="aa-web", name="A", wakePhrase="alpha agent",
                              job="Something else entirely, said once."),
         files={"instructions.md": "x"})
    _put(root, "web-agent", example="web-agent")
    listing = _load(root)
    approvals = [_entry(listing.get("aa-web"), "2026-01-01T00:00:00Z"),
                 _entry(listing.get("web-agent"), "2026-06-01T00:00:00Z")]
    # The older approval is edited to claim the newer one's phrase.
    _put(root, "aa-web", _web(id="aa-web", name="A", job="Something else entirely, said once."))
    listing = _load(root, approvals)
    assert listing.get("web-agent").approved
    assert not listing.get("aa-web").ok


def test_a_phrase_id_or_name_a_voice_agent_has_is_refused_when_told(root):
    _put(root, "web-agent", example="web-agent")
    for taken, said in (({"phrases": ["Web  Agent"]}, "voice agent's"),
                        ({"ids": ["web-agent"]}, "voice agent's"),
                        ({"names": ["web agent"]}, "another agent's")):
        a = _load(root, taken=taken).get("web-agent")
        assert not a.ok and said in a.problems[0], (taken, a.problems)


# --- links and odd files --------------------------------------------------------

def test_a_manifests_folder_that_is_a_link_yields_no_agents_and_a_reason(tmp_path):
    real = tmp_path / "real"
    _put(real, "web-agent", example="web-agent")
    root = tmp_path / "config" / "agentvoice" / "app-agents"
    root.parent.mkdir(parents=True)
    root.symlink_to(real)
    listing = _load(root)
    assert listing.agents == [] and "link" in listing.problem


def test_an_agentvoice_folder_that_is_a_link_yields_no_agents(tmp_path):
    real = tmp_path / "elsewhere"
    _put(real / "app-agents", "web-agent", example="web-agent")
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "agentvoice").symlink_to(real)
    listing = _load(tmp_path / "config" / "agentvoice" / "app-agents")
    assert listing.agents == [] and "link" in listing.problem


def test_an_agent_folder_that_is_a_link_is_refused(root, tmp_path):
    _put(tmp_path / "away", "web-agent", example="web-agent")
    (root / "web-agent").symlink_to(tmp_path / "away" / "web-agent")
    a = _load(root).get("web-agent")
    assert not a.ok and "link" in a.problems[0]


@pytest.mark.parametrize("rel", ["manifest.json", "instructions.md", "notes.txt",
                                 "skills/tidy", "skills/tidy/notes/one.md", "private-paths"])
def test_a_link_anywhere_in_an_agent_folder_is_refused(root, tmp_path, rel):
    if rel == "private-paths":
        folder = _put(root, "file-agent", example="file-agent")
        name = "file-agent"
    else:
        folder = _own_skill_agent(root)
        name = "helper"
    target = tmp_path / "outside"
    if rel == "skills/tidy":
        shutil.copytree(folder / rel, target)
        shutil.rmtree(folder / rel)
    elif (folder / rel).exists():
        shutil.copy(folder / rel, target)
        (folder / rel).unlink()
    else:
        target.write_text("x")
    (folder / rel).symlink_to(target)
    a = _load(root).get(name)
    assert not a.ok and any("link" in p for p in a.problems), a.problems


def test_a_pipe_for_instructions_is_refused_without_waiting(root):
    folder = _put(root, "web-agent", example="web-agent")
    (folder / "instructions.md").unlink()
    os.mkfifo(folder / "instructions.md")
    a = _load(root).get("web-agent")
    assert not a.ok and "not a plain file" in a.problems[0]


def test_an_agent_folder_that_is_a_file_is_refused(root):
    (root / "web-agent").write_text("{}")
    a = _load(root).get("web-agent")
    assert not a.ok and "not a folder" in a.problems[0]


def test_an_installed_skill_is_followed_through_its_top_link_only(root, installed, tmp_path):
    links = tmp_path / "links"
    links.mkdir()
    (links / "sample-design").symlink_to(installed / "sample-design")
    _put(root, "visualizer", example="visualizer")
    a = _load(root, installed=links).get("visualizer")
    assert a.ok, a.problems
    assert a.skills[0].folder == str(installed / "sample-design")
    (installed / "sample-design" / "inner").symlink_to(tmp_path)
    a = _load(root, installed=links).get("visualizer")
    assert not a.ok and "link" in a.problems[0]


def test_an_installed_skill_not_found_or_unknown_folder_is_refused(root, installed):
    _put(root, "visualizer", example="visualizer")
    assert "not found" in _load(root).get("visualizer").problems[0]
    assert not _load(root, claude_home=None).get("visualizer").ok


def test_an_own_skill_with_no_folder_or_no_skill_file_is_refused(root):
    folder = _own_skill_agent(root)
    (folder / "skills" / "tidy" / "SKILL.md").unlink()
    assert "no SKILL.md" in _load(root).get("helper").problems[0]
    shutil.rmtree(folder / "skills")
    assert "no folder skills/tidy/" in _load(root).get("helper").problems[0]


def test_a_skill_past_its_limits_is_refused(root):
    folder = _own_skill_agent(root)
    for i in range(appagents.SKILL_FILES_MAX):
        (folder / "skills" / "tidy" / f"f{i}.md").write_text("x")
    assert "more than 64 files" in _load(root).get("helper").problems[0]


def test_a_skill_past_its_byte_limit_is_refused(root, monkeypatch):
    monkeypatch.setattr(appagents, "SKILL_BYTES_MAX", 50)
    folder = _own_skill_agent(root)
    (folder / "skills" / "tidy" / "big.md").write_text("x" * 40)
    assert "more than 50 bytes" in _load(root).get("helper").problems[0]


# --- unreadable -----------------------------------------------------------------

def test_an_unreadable_folder_yields_no_agents_and_a_reason(root):
    _put(root, "web-agent", example="web-agent")
    approvals = [_entry(_load(root).get("web-agent"))]
    root.chmod(0)
    try:
        if os.access(root, os.R_OK):
            pytest.fail("this test needs a user that file permissions apply to")
        listing = _load(root, approvals)
    finally:
        root.chmod(stat.S_IRWXU)
    assert listing.agents == [] and "cannot be read" in listing.problem


def test_an_unreadable_manifest_refuses_that_agent_only(root):
    _put(root, "web-agent", example="web-agent")
    _put(root, "visualizer", example="visualizer", files={"instructions.md": "x"})
    m = root / "web-agent" / "manifest.json"
    m.chmod(0)
    try:
        listing = _load(root)
    finally:
        m.chmod(stat.S_IRUSR | stat.S_IWUSR)
    assert "cannot be read" in listing.get("web-agent").problems[0]
    assert listing.get("visualizer") is not None


def test_a_listing_that_breaks_yields_no_agents_and_a_reason(root, monkeypatch):
    _put(root, "web-agent", example="web-agent")

    def broken(*a, **k):
        raise RuntimeError("boom")
    monkeypatch.setattr(appagents, "_open_root", broken)
    listing = _load(root)
    assert listing.agents == [] and "cannot be read" in listing.problem


# --- approval and the fingerprint -----------------------------------------------

def test_approval_holds_while_the_fingerprint_matches(root):
    _put(root, "web-agent", example="web-agent")
    a = _load(root).get("web-agent")
    approvals = [_entry(a)]
    again = _load(root, approvals).get("web-agent")
    assert again.approved and again.why_unapproved == ""
    assert appagents.approval_refusal(again, approvals) == ""
    assert appagents.approval_refusal(again, approvals, launched=a.fingerprint) == ""


def test_an_approval_of_another_fingerprint_is_not_approval(root):
    _put(root, "web-agent", example="web-agent")
    a = _load(root).get("web-agent")
    for fp in ("0" * 32, a.fingerprint[:-1] + ("0" if a.fingerprint[-1] != "0" else "1"),
               a.fingerprint.upper(), "", None, 5, a.fingerprint + "0"):
        entry = dict(_entry(a), fingerprint=fp)
        assert not appagents.is_approved(a, [entry]), fp
        assert not _load(root, [entry]).get("web-agent").approved, fp


@pytest.mark.parametrize("what", ["manifest", "instructions", "own skill", "installed skill",
                                  "a file added to a skill", "installed skill moved"])
def test_any_edit_after_approval_makes_it_unapproved(root, installed, tmp_path, what):
    _own_skill_agent(root)
    _put(root, "visualizer", example="visualizer")
    listing = _load(root, installed=installed)
    approvals = [_entry(listing.get("helper")), _entry(listing.get("visualizer"))]
    listing = _load(root, approvals, installed=installed)
    assert listing.get("helper").approved and listing.get("visualizer").approved
    where = installed
    if what == "manifest":
        m = json.loads((root / "helper" / "manifest.json").read_text())
        m["reply"]["maxChars"] = 1100
        (root / "helper" / "manifest.json").write_text(json.dumps(m))
        name, said = "helper", "(manifest)"
    elif what == "instructions":
        (root / "helper" / "instructions.md").write_text("Be brief!\n")
        name, said = "helper", "(instructions)"
    elif what == "own skill":
        (root / "helper" / "skills" / "tidy" / "notes" / "one.md").write_text("two\n")
        name, said = "helper", "(the skill tidy)"
    elif what == "a file added to a skill":
        (root / "helper" / "skills" / "tidy" / "extra.md").write_text("")
        name, said = "helper", "(the skill tidy)"
    elif what == "installed skill":
        (installed / "sample-design" / "refs" / "colour.md").write_text("loud\n")
        name, said = "visualizer", "(the skill sample-design)"
    else:
        where = tmp_path / "moved"
        shutil.copytree(installed, where)
        name, said = "visualizer", "(the skill sample-design)"
    after = _load(root, approvals, installed=where)
    a = after.get(name)
    assert a.ok and not a.approved
    assert a.why_unapproved == "changed since you approved it " + said
    other = "visualizer" if name == "helper" else "helper"
    assert after.get(other).approved


def test_a_changed_claude_settings_folder_makes_it_unapproved(root, tmp_path):
    _put(root, "web-agent", example="web-agent")
    a = _load(root).get("web-agent")
    approvals = [_entry(a)]
    assert not _load(root, approvals, claude_home=tmp_path / "other").get("web-agent").approved
    none = _load(root, approvals, claude_home=None).get("web-agent")
    assert not none.approved and "CLAUDE_CONFIG_DIR" in none.why_unapproved


def test_no_key_is_never_approved(root):
    _put(root, "web-agent", example="web-agent")
    for key in (None, b""):
        a = _load(root, key=key).get("web-agent")
        assert a.ok and a.fingerprint == "" and a.parts == {}
        for entry in ({"id": "web-agent", "fingerprint": ""},
                      {"id": "web-agent", "fingerprint": a.fingerprint, "at": AT},
                      {"id": "web-agent", "fingerprint": "0" * 32}):
            assert not appagents.is_approved(a, [entry])
            assert not _load(root, [entry], key=key).get("web-agent").approved
        assert "key" in a.why_unapproved


def test_another_key_is_not_approval(root):
    _put(root, "web-agent", example="web-agent")
    a = _load(root).get("web-agent")
    assert not _load(root, [_entry(a)], key=OTHER_KEY).get("web-agent").approved


def test_a_started_process_under_old_files_is_not_approved(root):
    _put(root, "web-agent", example="web-agent")
    old = _load(root).get("web-agent")
    (root / "web-agent" / "instructions.md").write_text("new\n")
    new = _load(root).get("web-agent")
    approvals = [_entry(new)]
    assert appagents.approval_refusal(new, approvals) == ""
    for launched in (old.fingerprint, "", "x"):
        assert appagents.approval_refusal(new, approvals, launched=launched)


def test_an_approval_given_twice_or_unreadable_approves_nothing(root):
    _put(root, "web-agent", example="web-agent")
    a = _load(root).get("web-agent")
    assert not appagents.is_approved(a, [_entry(a), _entry(a)])
    assert not appagents.is_approved(a, {"web-agent": _entry(a)})
    assert not appagents.is_approved(a, None)
    assert not appagents.is_approved(None, [_entry(a)])


def test_a_refused_agent_is_never_approved_even_with_its_fingerprint(root):
    _put(root, "web-agent", example="web-agent")
    a = _load(root).get("web-agent")
    entry = _entry(a)
    a.problems.append("refused for a reason")
    assert not appagents.is_approved(a, [entry])


def test_the_fingerprint_is_the_keyed_hmac_of_what_was_read(root):
    _put(root, "web-agent", example="web-agent")
    a = _load(root).get("web-agent")
    raw = (root / "web-agent" / "manifest.json").read_bytes()
    ins = (root / "web-agent" / "instructions.md").read_bytes()
    man = {"size": len(raw), "sha256": hashlib.sha256(raw).hexdigest()}
    insd = {"file": "instructions.md", "size": len(ins), "sha256": hashlib.sha256(ins).hexdigest()}
    import tooldetect
    want = tooldetect.fingerprint({"format": 1, "id": "web-agent", "manifest": man,
                                   "instructions": insd, "skills": [],
                                   "claudeHome": str(root.parent.parent / "claude")}, KEY)
    assert a.fingerprint == want
    assert a.manifest_bytes == raw and a.instructions_bytes == ins


def test_one_read_one_buffer(root, monkeypatch):
    """Each file is read once, and what is handed back is what was hashed,
    even when a file is rewritten right after it was read (G1 item 10)."""
    _own_skill_agent(root)
    first = (root / "helper" / "instructions.md").read_bytes()
    reads: dict[str, int] = {}
    real_read = appagents._read

    def counting(name, dir_fd, limit, shown, too_big=""):
        reads[shown] = reads.get(shown, 0) + 1
        data = real_read(name, dir_fd, limit, shown, too_big)
        if name == "instructions.md":
            (root / "helper" / "instructions.md").write_text("rewritten after the read\n")
        return data
    monkeypatch.setattr(appagents, "_read", counting)
    a = _load(root, keep_buffers_for="helper").get("helper")
    assert a.ok and set(reads.values()) == {1}
    assert a.instructions_bytes == first and a.instructions == first.decode().strip()
    skill = a.skills[0]
    assert set(skill.buffers) == {"SKILL.md", "notes/one.md"}
    for rel, size, sha in skill.files:
        assert len(skill.buffers[rel]) == size and hashlib.sha256(skill.buffers[rel]).hexdigest() == sha
    monkeypatch.setattr(appagents, "_read", real_read)
    # The fingerprint is of the first bytes: put them back and it matches.
    (root / "helper" / "instructions.md").write_bytes(first)
    assert _load(root).get("helper").fingerprint == a.fingerprint
    assert _load(root).get("helper").skills[0].buffers == {}


# --- the ceiling (G1 item 19) ---------------------------------------------------

def _word(i: int) -> str:
    return "".join("abcdefghijklmnopqrstuvwxyz"[(i // 26 ** k) % 26] for k in range(3))


def test_past_the_ceiling_the_rest_are_refused_and_approved_ones_stay(root):
    _put(root, "zz-last", _web(id="zz-last", name="Last", wakePhrase="last agent",
                               job="The last one, approved before the others came."),
         files={"instructions.md": "x"})
    last = _load(root).get("zz-last")
    for i in range(appagents.CEILING):
        _put(root, f"a{i:02d}", _web(id=f"a{i:02d}", name=f"A{i}", wakePhrase=f"{_word(i)} agent",
                                      job=f"Does the job numbered {i} and nothing else."),
             files={"instructions.md": "x"})
    listing = _load(root, [_entry(last)])
    assert listing.get("zz-last").approved
    over = [a for a in listing.agents if a.problems and "already 64" in a.problems[0]]
    assert [a.id for a in over] == ["a63"]
    assert len(listing.valid()) == appagents.CEILING


# --- exclusions -----------------------------------------------------------------

def test_the_tools_the_matcher_can_judge_are_the_schemas():
    dep = appagents.SCHEMA["dependentSchemas"]["excludedPaths"]["properties"]["tools"]
    assert tuple(dep["items"]["enum"]) == appagents.MATCHER_TOOLS


@pytest.mark.parametrize("tool", ["shell", "desktop", "browser", "mcp:blender", "cli:gh"])
def test_excluded_paths_with_a_tool_off_the_list_is_refused(root, tool):
    m = _example("file-agent")
    m["tools"] += ["shell", tool] if tool.startswith("cli:") else [tool]
    _put(root, "file-agent", m, files={"instructions.md": "x", "private-paths": "*.kdbx\n"})
    a = _load(root).get("file-agent")
    assert not a.ok and a.problems


def test_excluded_paths_with_a_tool_off_the_list_is_refused_by_the_check_itself(monkeypatch):
    """The schema holds read, edit, web too; this holds the module's rule."""
    monkeypatch.setattr(appagents, "MATCHER_TOOLS", ("read", "web"))
    probs = appagents.manifest_problems(_example("file-agent"), "file-agent")
    assert probs == ["a tool not allowed with excluded paths: edit (only read, web)"]


# --- the adapter support table (G1 item 11) -------------------------------------

def _adapter(person=None, callers=None, levels=("ask", "edits", "trusted"), table=True):
    t = appagents.empty_table()
    for who, rows in (("person", person), ("callers", callers)):
        for rule in (rows if rows is not None else ()):
            t[who][rule] = appagents.ENFORCED
    attrs = {"levels": levels}
    if table:
        attrs["APP_SUPPORT"] = t
    return type("FakeAdapter", (), attrs)


ALL_PERSON = appagents.RULES["person"]
ALL_CALLERS = appagents.RULES["callers"]


def test_every_row_starts_refused():
    t = appagents.empty_table()
    assert appagents.table_problem(t) == ""
    assert all(v == "refused: not built yet" for row in t.values() for v in row.values())


def test_a_backend_that_enforces_every_rule_serves_both():
    m = _example("file-agent")
    fake = _adapter(ALL_PERSON, ALL_CALLERS)
    assert appagents.backend_refusal(m, fake, "person") == ""
    assert appagents.backend_refusal(m, fake, "callers") == ""


def test_an_unsupported_backend_is_refused_naming_the_rule():
    m = _example("file-agent")
    fake = _adapter([r for r in ALL_PERSON if r != "excludedPaths"], ALL_CALLERS)
    why = appagents.backend_refusal(m, fake, "person", program="codex")
    assert why == "codex cannot enforce excludedPaths for you: not built yet"
    web = _example("web-agent")
    assert appagents.backend_refusal(web, fake, "person") == ""


def test_a_backend_for_the_person_only_refuses_callers_naming_the_rule():
    m = _example("file-agent")
    fake = _adapter(ALL_PERSON, [r for r in ALL_CALLERS if r != "callerLimit"])
    assert appagents.backend_refusal(m, fake, "person") == ""
    assert "callerLimit for other agents" in appagents.backend_refusal(m, fake, "callers")


def test_declared_changes_are_needed_only_when_it_can_change_something():
    fake = _adapter(ALL_PERSON, [r for r in ALL_CALLERS if r != "declaredChanges"])
    assert appagents.backend_refusal(_example("web-agent"), fake, "callers") == ""
    assert "declaredChanges" in appagents.backend_refusal(_example("file-agent"), fake, "callers")
    assert "declaredChanges" in appagents.backend_refusal(_web(notes="write"), fake, "callers")


def test_a_level_the_backend_does_not_list_is_refused():
    fake = _adapter(ALL_PERSON, ALL_CALLERS, levels=("ask", "trusted"))
    why = appagents.backend_refusal(_example("file-agent"), fake, "person")
    assert "level" in why and "edits" in why
    assert appagents.backend_refusal(_example("file-agent"), fake, "person", level="ask") == ""


def test_a_backend_with_no_table_is_refused():
    m = _example("web-agent")
    assert "no support table" in appagents.backend_refusal(m, _adapter(table=False), "person")
    from adapters.openai_compat import OpenAICompatible
    assert "no support table" in appagents.backend_refusal(m, OpenAICompatible, "person")
    assert "no support table" in appagents.backend_refusal(m, OpenAICompatible, "callers")


def test_an_unknown_backend_is_refused():
    m = _example("web-agent")
    assert "not a program Agent Voice knows" in appagents.backend_refusal(m, None, "person")
    assert "not a program" in appagents.program_refusal(m, "endpoint", "person")
    assert "not a program" in appagents.program_refusal(m, "", "person")
    assert appagents.program_refusal(m, "claude", "nobody")


@pytest.mark.parametrize("break_it", [
    lambda t: t.pop("callers"),
    lambda t: t["person"].pop("level"),
    lambda t: t["person"].update(extra="enforced"),
    lambda t: t["person"].update(level="Enforced"),
    lambda t: t["person"].update(level="refused: "),
    lambda t: t["person"].update(level=True),
    lambda t: t.update(person=["level"]),
])
def test_a_malformed_table_refuses(break_it):
    fake = _adapter(ALL_PERSON, ALL_CALLERS)
    break_it(fake.APP_SUPPORT)
    assert appagents.backend_refusal(_example("web-agent"), fake, "person")


# --- fix round 1: the reviewers' cases ------------------------------------------

def test_a_builtin_skill_that_is_installed_is_refused(root, installed):
    """Pinned by name only, an installed skill named builtin would load files
    no fingerprint covers (reviewers, fix 1). One Claude Code has built in
    (SK: a builtin name it does not have is refused before this)."""
    shutil.copytree(installed / "sample-design", installed / "dataviz")
    _put(root, "web-agent", _web(skills=[{"name": "dataviz", "from": "builtin"}]),
         files={"instructions.md": "x"})
    a = _load(root, installed=installed).get("web-agent")
    assert not a.ok and "named builtin but is installed" in a.problems[0]
    ok = _load(root).get("web-agent")          # installed nowhere: pinned by name
    assert ok.ok and ok.skills[0].part() == {"name": "dataviz", "from": "builtin"}


@pytest.mark.parametrize("finder", [None, lambda n: (None, "the skill folders cannot be listed")])
def test_a_builtin_skill_that_cannot_be_looked_for_is_refused(root, finder):
    _put(root, "web-agent", _web(skills=[{"name": "dataviz", "from": "builtin"}]),
         files={"instructions.md": "x"})
    a = _load(root, find_skill=finder).get("web-agent")
    assert not a.ok and "cannot be told" in a.problems[0]


@pytest.mark.parametrize("where", ["instructions.md", "skills/tidy/notes/one.md", "notes.txt"])
def test_a_hard_linked_file_in_an_agent_folder_is_refused(root, home, where):
    """A hard link can bring in a file from anywhere (reviewers, fix 2)."""
    secret = home / "Documents" / "secret.md"
    secret.write_text("password: hunter2\n")
    folder = _own_skill_agent(root)
    if (folder / where).exists():
        (folder / where).unlink()
    os.link(secret, folder / where)
    a = _load(root).get("helper")
    assert not a.ok and "hard-linked" in a.problems[0], a.problems
    assert "hunter2" not in a.instructions


def test_a_hard_linked_file_in_an_installed_skill_is_refused(root, installed, home):
    (home / "x.md").write_text("x")
    os.link(home / "x.md", installed / "sample-design" / "refs" / "x.md")
    _put(root, "visualizer", example="visualizer")
    a = _load(root, installed=installed).get("visualizer")
    assert not a.ok and "hard-linked" in a.problems[0]


@pytest.mark.parametrize("pattern", ["~/Documents/models/*joblib", "~/Documents/models/*.joblib*",
                                     "~/Documents/models/*.job*", "~/Documents/m*.joblib"])
def test_a_glob_that_can_name_a_joblib_file_is_refused(pattern):
    # (*.job* can end in .git too, and that reason may come first.)
    assert "RUNS_CODE" in appagents.edit_path_refusal(pattern)


def test_a_link_to_a_joblib_file_is_refused(home):
    (home / "Documents" / "model.joblib").write_text("")
    (home / "Documents" / "alias").symlink_to(home / "Documents" / "model.joblib")
    assert "RUNS_CODE: .joblib" in appagents.edit_path_refusal("~/Documents/alias")


@pytest.mark.parametrize("pattern", ["~/repos/site.git/hooks/post-receive",
                                     "~/repos/site.git/hooks/*", "~/repos/*.git/config",
                                     "~/repos/*git/config"])
def test_a_bare_repository_runs_code(pattern):
    assert "RUNS_CODE: a folder ending .git" in appagents.edit_path_refusal(pattern)


def test_a_link_into_a_bare_repository_runs_code(home):
    (home / "repos" / "site.git" / "hooks").mkdir(parents=True)
    (home / "Hooks").symlink_to(home / "repos" / "site.git" / "hooks")
    assert "RUNS_CODE" in appagents.edit_path_refusal("~/Hooks/post-receive")


@pytest.mark.parametrize("entry", ["", "Projects/tools/bin", "."])
def test_a_relative_or_empty_path_entry_is_judged_from_the_working_folder(
        home, monkeypatch, entry):
    (home / "Projects" / "tools" / "bin").mkdir(parents=True)
    monkeypatch.chdir(home)
    monkeypatch.setenv("PATH", f"/usr/bin:{entry}")
    target = home / (entry or ".")
    assert target.resolve() in [Path(p).resolve() for p in appagents.runs_code()]
    pattern = "~/Projects/**" if entry.startswith("Projects") else "~/Documents/x.md"
    assert "RUNS_CODE" in appagents.edit_path_refusal(pattern)


def test_the_pure_wildcard_last_segment_is_left_to_the_call():
    """Item 4 accepts ~/Pictures/agent-visuals/**, which can match x.joblib
    and x.git/hooks/...; refusing that is E2b's, on the resolved target."""
    assert appagents.edit_path_refusal("~/Pictures/agent-visuals/**") == ""
    assert appagents.edit_path_refusal("~/Pictures/agent-visuals/*") == ""


def test_an_edited_approval_does_not_hold_a_place_under_the_ceiling(root, monkeypatch):
    """Item 19: approved means approved now. An approval whose manifest was
    edited, or a folder that is not valid, takes no place from one whose
    approval matches (reviewers, fix 4)."""
    for i, n in enumerate(("aa-stale", "bb-bad", "zz-good")):
        _put(root, n, _web(id=n, name=n.upper(), wakePhrase=f"{_word(i)} agent",
                           job=f"Does the job numbered {i} and nothing else."),
             files={"instructions.md": "x"})
    first = _load(root)
    monkeypatch.setattr(appagents, "CEILING", 2)
    approvals = [_entry(first.get("aa-stale"), "2026-01-01T00:00:00Z"),
                 _entry(first.get("zz-good"), "2026-06-01T00:00:00Z")]
    (root / "aa-stale" / "instructions.md").write_text("edited")
    (root / "bb-bad" / "manifest.json").write_text("{")
    listing = _load(root, approvals)
    assert listing.get("zz-good").approved
    assert listing.get("aa-stale").ok and not listing.get("aa-stale").approved
    assert "already 2" in listing.get("bb-bad").problems[0]


def test_a_stale_approval_takes_no_phrase_from_an_earlier_id(root):
    """Below the ceiling, a stale entry earns no priority in the claims."""
    _put(root, "zz-stale", _web(id="zz-stale", name="Z", job="Something else entirely, said once."),
         files={"instructions.md": "x"})
    stale = [_entry(_load(root).get("zz-stale"))]
    (root / "zz-stale" / "instructions.md").write_text("edited")
    _put(root, "web-agent", example="web-agent")
    listing = _load(root, stale)
    assert listing.get("web-agent").ok
    assert "taken by web-agent" in listing.get("zz-stale").problems[0]


def test_a_key_that_cannot_be_read_is_a_reason_not_an_exception(root, monkeypatch):
    _put(root, "web-agent", example="web-agent")

    def broken():
        raise OSError("disk")
    monkeypatch.setattr(appagents.tooldetect, "tool_key", broken)
    listing = appagents.load_all(root, (), claude_home=root, find_skill=_finder(root))
    assert listing.agents == [] and "cannot be read (OSError)" in listing.problem


def test_past_the_listing_limit_the_excess_is_refused_and_approved_ones_stay(root, monkeypatch):
    _put(root, "zz-last", _web(id="zz-last", name="Last", wakePhrase="last agent",
                               job="The last one, approved before the others came."),
         files={"instructions.md": "x"})
    approvals = [_entry(_load(root).get("zz-last"))]
    for i in range(6):
        _put(root, f"a{i}", _web(id=f"a{i}", name=f"A{i}", wakePhrase=f"{_word(i)} agent",
                                 job=f"Does the job numbered {i} and nothing else."),
             files={"instructions.md": "x"})
    monkeypatch.setattr(appagents, "LISTING_MAX", 4)
    listing = _load(root, approvals)
    assert listing.problem == "" and listing.get("zz-last").approved
    assert [a.id for a in listing.valid()] == ["a0", "a1", "a2", "zz-last"]
    assert all("more than 4 entries" in listing.get(f"a{i}").problems[0] for i in (3, 4, 5))


def test_an_ignore_file_that_is_the_instructions_file_is_refused():
    m = _example("file-agent")
    m["excludedPaths"]["ignoreFile"] = "instructions.md"
    assert "the same file" in " ".join(appagents.manifest_problems(m, "file-agent"))


def test_the_same_job_line_in_another_unicode_form_is_the_same(root):
    job = "Tidies my résumé folder and says what it moved."
    for n, word, form in (("aaa", "alpha", "NFC"), ("bbb", "bravo", "NFD")):
        _put(root, n, _web(id=n, name=n, wakePhrase=word,
                           job=unicodedata.normalize(form, job)), files={"instructions.md": "x"})
    listing = _load(root)
    assert [a.id for a in listing.valid()] == ["aaa"]
    assert "the same job as aaa" in listing.get("bbb").problems


@pytest.mark.parametrize("name", ["ＹＯＵ", "Maiń", "Ｍａｉｎ", "Gúide"])
def test_a_name_in_another_unicode_form_reads_as_someone_else(name):
    """Full-width and accented forms fold; letters of another script that
    look alike (a Cyrillic о) are out of scope."""
    assert appagents.name_refusal(name)


@pytest.mark.parametrize("char", ["\U000e0072", "‮", "⁦", "​", "‍", "﻿",
                                  " ", "\u0007", "\r"])
def test_instructions_with_an_invisible_character_are_refused_naming_it(root, char):
    _put(root, "web-agent", example="web-agent",
         files={"instructions.md": f"Be brief.\nAnd {char}kind.\n"})
    a = _load(root).get("web-agent")
    assert not a.ok
    assert a.problems == [f"instructions.md line 2 holds an invisible character "
                          f"U+{ord(char):04X}, which you would not see when approving it"]


def test_instructions_with_tabs_and_crlf_are_accepted(root):
    _put(root, "web-agent", example="web-agent", files={"instructions.md": "a\tb\r\nc\n"})
    a = _load(root).get("web-agent")
    assert a.ok and a.instructions == "a b\nc"


def test_a_file_hard_linked_after_the_folder_was_walked_is_refused_at_the_read(tmp_path):
    """The walk refuses a hard link first; the read refuses one made since."""
    (tmp_path / "outside.md").write_text("secret")
    os.link(tmp_path / "outside.md", tmp_path / "instructions.md")
    fd = os.open(tmp_path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        with pytest.raises(appagents.Refused, match="hard-linked"):
            appagents._read("instructions.md", fd, 4096, "instructions.md")
    finally:
        os.close(fd)


# --- fix round 2 ----------------------------------------------------------------

def _job_pair(root):
    job = "Does one shared job, said in exactly these words."
    _put(root, "aa-web", _web(id="aa-web", name="A", wakePhrase="alpha agent", job=job),
         files={"instructions.md": "x"})
    _put(root, "zz-web", _web(id="zz-web", name="Z", wakePhrase="zulu agent", job=job),
         files={"instructions.md": "x"})


def test_a_cut_short_listing_lets_no_unapproved_agent_stand(root, monkeypatch):
    """The scan stops in the filesystem's order, so the rightful holder of a
    job line may never be seen (reviewers, round 2): zz-web must not stand
    because aa-web, which holds the line, was not listed."""
    _job_pair(root)
    _put(root, "web-agent", example="web-agent")
    approvals = [_entry(_load(root).get("web-agent"))]
    monkeypatch.setattr(appagents, "_scan_names", lambda fd: (["zz-web"], True))
    listing = _load(root, approvals)
    z = listing.get("zz-web")
    assert not z.ok and "too many entries to check them all" in z.problems[0]
    assert listing.get("web-agent").approved            # opened by name, it stands
    assert listing.notes and "the rest are not listed" in listing.notes[0]


def test_the_scan_is_cut_at_the_hard_limit(root, monkeypatch):
    _job_pair(root)
    monkeypatch.setattr(appagents, "LISTING_HARD_MAX", 1)
    listing = _load(root)
    assert listing.valid() == []
    assert all("too many entries" in a.problems[0] for a in listing.agents)
    monkeypatch.setattr(appagents, "LISTING_HARD_MAX", 8)
    assert [a.id for a in _load(root).valid()] == ["aa-web"]


def test_approved_folders_are_read_in_approval_time_order(root, monkeypatch):
    for i, n in enumerate(("aa-web", "zz-web")):
        _put(root, n, _web(id=n, name=n, wakePhrase=f"{_word(i)} agent",
                           job=f"Does the job numbered {i} and nothing else."),
             files={"instructions.md": "x"})
    first = _load(root)
    approvals = [_entry(first.get("aa-web"), "2026-06-01T00:00:00Z"),
                 _entry(first.get("zz-web"), "2026-01-01T00:00:00Z")]
    seen = []
    real = appagents._read_agent

    def recording(root_fd, name, *a, **k):
        seen.append(name)
        return real(root_fd, name, *a, **k)
    monkeypatch.setattr(appagents, "_read_agent", recording)
    _load(root, approvals)
    assert seen == ["zz-web", "aa-web"]


@pytest.mark.parametrize("char", ["͏", "ᅟ", "឴", "᠋", "ㅤ", "️",
                                  "ﾠ", "￰", "\U0001bca0", "\U0001d173", "\U000e0100"])
def test_instructions_with_a_default_ignorable_character_are_refused(root, char):
    _put(root, "web-agent", example="web-agent", files={"instructions.md": f"Be{char} brief.\n"})
    a = _load(root).get("web-agent")
    assert not a.ok and f"U+{ord(char):04X}" in a.problems[0]


@pytest.mark.parametrize("field", ["name", "job", "what"])
def test_a_default_ignorable_character_in_a_shown_text_is_refused(field):
    m = _example("file-agent")
    if field == "what":
        m["changes"][0]["what"] = "Keeps the͏ index current."
    else:
        m[field] = m[field][:4] + "͏" + m[field][4:]
    assert appagents.schema_errors(m) == []           # the schema lets it through
    probs = appagents.manifest_problems(m, "file-agent")
    assert any("invisible character U+034F" in p for p in probs), probs


def test_ignorable_characters_are_taken_out_before_comparing():
    assert appagents.name_refusal("ma​in", ["main"])
    assert appagents.name_refusal("gu͏ide")
    assert appagents._fold("Finds͏ files") == appagents._fold("finds files")
    assert appagents._fold("fileㅤagent") == appagents._fold("fileagent")
