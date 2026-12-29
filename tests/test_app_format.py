"""Format 2: a folder is read, checked and fingerprinted (the app agents v2
contract, sections 2 and 3), and format 1 as before."""
from __future__ import annotations

import json
import shutil

import appagents
import appschemas
import appsettings
import pytest
import runtime
from app2help import FIX, GOOD, V2, agent_now, approve, ask, changed, make, put, write

BAD = json.loads((V2 / "bad.json").read_text())["cases"]
WARN = json.loads((V2 / "warn.json").read_text())["cases"]
AGENTS = sorted(p.name for p in GOOD.iterdir())
DOCS = FIX.parent.parent.parent / "docs" / "app-agents"


@pytest.fixture(autouse=True)
def world(tmp_path, monkeypatch):
    return make(tmp_path, monkeypatch)


def test_the_held_schemas_are_the_frozen_ones():
    assert appschemas.MANIFEST_2 == (DOCS / "manifest-2.schema.json").read_text().rstrip("\n")
    assert appschemas.SETTINGS == (DOCS / "settings.schema.json").read_text().rstrip("\n")
    assert appagents._schema_2("MANIFEST_2") and appagents._schema_2("SETTINGS")


@pytest.mark.parametrize("agent", AGENTS)
def test_a_good_folder_is_accepted_with_nothing_to_say(world, agent):
    put(world, agent)
    got = agent_now(world, agent)
    assert got.ok, got.problems
    assert got.warnings == [] and got.format == 2 and got.fingerprint
    assert got.page == json.loads((GOOD / agent / "settings.json").read_text())


#: What each refusal has to name, so the person or the agent that wrote the
#: file finds the place.
PLACES = {
    "read-beside-shell": "beside read",
    "unknown-field": "sections[0].parts[0]", "command-in-part": "sections[2].parts[0].does",
    "unknown-rule": "sections[0].parts[0].rule", "rule-on-wrong-part": "sections[1].parts[1].rule",
    "markup-in-label": "sections[0].title", "invisible-character": "sections[0].title",
    "too-many-sections": "sections", "wrong-agent": "agent", "key-twice": "limit",
    "option-twice": "depth", "default-not-an-option": "depth", "default-out-of-range": "limit",
    "default-off-step": "stuckAfter", "needs-nothing": "stuckAfter", "needs-not-a-switch": "screen",
    "needs-on-a-rule": "saveTo", "for-nothing": "jobs", "rule-inside-for": "limit",
    "rule-twice": "files.limit", "contents-options": "depth", "limit-from-zero": "limit",
    "unknown-part-with-rule": "neverTouch", "write-outside-changes": "saveTo",
    "rule-beside-shell": "tools", "write-rule-beside-shell": "shell",
    "notes-rule-without-write": "notes", "index-action-without-tool": "index",
    "asks-itself": "asks", "asks-switch-without-asks": "asks.allow",
    "watch-without-watches": "watches", "pictures-without-window": "window",
    "settings-is-the-manifest": "manifest.json", "v2-field-in-v1": "about",
    "needs-chain": "open", "quotes-in-say": "say", "phone-text-default": "phoneText",
    "ticked-note-default": "sections[0].parts[0].default", "unknown-watch-key": "often",
}


@pytest.mark.parametrize("name", sorted(BAD))
def test_a_bad_folder_is_refused_and_the_reason_names_the_place(world, name):
    case = BAD[name]
    folder = put(world, case["agent"])
    (folder / case["file"]).write_text(json.dumps(changed(case)))
    got = agent_now(world, case["agent"])
    assert not got.ok and got.fingerprint == "" and got.problems, name
    assert PLACES[name] in " ".join(got.problems), got.problems
    # Refused is refused everywhere: nothing about it can be saved.
    assert appsettings.change(case["agent"], json.dumps(
        {"op": "start", "fingerprint": "a" * 32}).encode(), "page")["code"] == "not-approved"
    assert not (world.saved / case["agent"]).exists()


def test_every_bad_case_has_a_place():
    assert set(PLACES) == set(BAD)


def test_a_part_this_version_lacks_is_a_warning_and_nothing_of_it_is_passed_on(world):
    def page(s):
        s["sections"][1]["parts"][2] = {"part": "dial", "key": "dial", "label": "A dial",
                                        "default": "<b>", "script": "rm -rf ~", "help": 7}
    put(world, "web-agent", page=page)
    got = agent_now(world, "web-agent")
    assert got.ok and "dial" in got.warnings[0]
    assert got.page["sections"][1]["parts"][2] == {"part": "dial", "key": "dial",
                                                   "label": "A dial"}
    assert ask(world, "web-agent", "start")["ok"]
    a = agent_now(world, "web-agent")
    read = appsettings.read("web-agent", a.page, a.parts["settings"])
    assert "dial" not in read.values and "dial" not in appsettings.told(a.page, read)


def test_an_unknown_part_provides_nothing_a_known_one_needs(world):
    """Mutation: _does_needs reading the raw parts."""
    def page(s):
        s["sections"][1]["parts"][1] = {"part": "dial", "key": "open", "label": "A dial",
                                        "does": "files.open"}
        s["sections"][1]["parts"][2].pop("needs")
    put(world, "visualizer", page=page)
    assert "files.open" in agent_now(world, "visualizer").problems[0]


@pytest.mark.parametrize("name", sorted(WARN))
def test_the_warning_cases(world, name):
    folder = put(world, WARN[name]["agent"])
    (folder / WARN[name]["file"]).write_text(json.dumps(changed(WARN[name])))
    got = agent_now(world, WARN[name]["agent"])
    assert got.ok and got.warnings


@pytest.mark.parametrize("raw,said", [
    (b'{"page": 1, "page": 1, "agent": "web-agent", "sections": []}', "given twice"),
    (b"\xff\xfe", "JSON"), (b"[]", "object"), (b"", "JSON"), (b"[" * 100_000, "JSON"),
    (b'{"page": NaN}', "NaN")])
def test_a_settings_file_that_is_not_plain_json_is_refused(world, raw, said):
    folder = put(world, "web-agent")
    (folder / "settings.json").write_bytes(raw)
    got = agent_now(world, "web-agent")
    assert not got.ok and said in got.problems[0] or "larger than" in got.problems[0]


def test_a_settings_file_at_the_limit_is_read_and_one_byte_over_is_not(world):
    folder = put(world, "web-agent")
    text = (folder / "settings.json").read_text()
    full = text + " " * (appagents.SETTINGS_BYTES_MAX - len(text.encode()))
    (folder / "settings.json").write_text(full)
    assert agent_now(world, "web-agent").ok
    (folder / "settings.json").write_text(full + " ")
    assert "larger than" in agent_now(world, "web-agent").problems[0]


@pytest.mark.parametrize("path,ok", [
    ("~", True), ("~/a", True), ("/srv/a b", True), ("~/a*", True), ("~/a/", False),
    ("~/a//b", False), ("~/../x", False), ("/a/./b", False), ("a", False), ("~x/a", False),
    ("~/a\u200bb", False), ("", False), (7, False)])
def test_what_is_a_plain_path(world, path, ok):
    part = {"part": "path-list", "key": "x", "label": "x"}
    assert (appsettings.misfit(part, [path]) == "") is ok


@pytest.mark.parametrize("folder,ok", [
    ("~/Pictures/a", True), ("~/Pictures/a/b", True), ("~/Pictures", False), ("~", False),
    ("~/Documents", False), ("~/Pictures/.hidden", False), ("~/Pictures/a*", False),
    ("/etc", False), ("~/Pictures/../Documents", False)])
def test_a_save_folder_is_strictly_inside_the_declared_changes(world, folder, ok):
    put(world, "visualizer", page=lambda s: s["sections"][1]["parts"][0].update(default=folder))
    assert agent_now(world, "visualizer").ok is ok


def test_a_save_folder_that_leads_out_through_a_link_is_refused(world):
    (world.home / "Pictures" / "out").symlink_to(world.home / "Documents")
    put(world, "visualizer",
        page=lambda s: s["sections"][1]["parts"][0].update(default="~/Pictures/out"))
    assert not agent_now(world, "visualizer").ok


# --- fingerprints --------------------------------------------------------------------------

def _recorded(root, agent, installed=None):
    """The fingerprint this machine-independent reading gives, with the fixed
    key and a fixed settings folder."""
    got = appagents.load_all(root, (), key=b"k" * 32, claude_home="/fixed/claude",
                             find_skill=lambda n: (None, appagents.NOT_FOUND)).get(agent)
    assert got.ok, got.problems
    return got


#: Made from tests/fixtures/app-agents/v1 by the code before format 2 (dev
#: fc5aa50). One that moves lapses an approval the person gave.
V1_WAS = json.loads((FIX / "v1-fingerprints.json").read_text())


@pytest.mark.parametrize("agent", sorted(V1_WAS))
def test_a_format_1_fingerprint_is_what_it_always_was(world, agent):
    shutil.copytree(FIX / "v1" / agent, world.root / agent)
    got = _recorded(world.root, agent)
    assert got.fingerprint == V1_WAS[agent]["fingerprint"] and got.parts == V1_WAS[agent]["parts"]


def test_format_2_covers_its_settings_and_ignore_files(world):
    folder = put(world, "file-agent")
    one = _recorded(world.root, "file-agent")
    assert set(one.parts) == {"manifest", "instructions", "skills", "settings", "ignore"}
    (folder / "private-paths").write_text("*.kdbx\n*.new\n")
    two = _recorded(world.root, "file-agent")
    assert two.fingerprint != one.fingerprint and two.parts["ignore"] != one.parts["ignore"]
    text = (folder / "settings.json").read_text()
    (folder / "settings.json").write_text(text.replace('"max": 20', '"max": 21'))
    three = _recorded(world.root, "file-agent")
    assert three.fingerprint != two.fingerprint
    assert three.parts["settings"] != two.parts["settings"]
    put(world, "web-agent", settings=None)
    assert _recorded(world.root, "web-agent").parts["settings"] == ""


def test_changed_names_the_settings_and_the_ignore_file(world):
    folder = put(world, "file-agent")
    ask(world, "file-agent", "start")
    approve(world, "file-agent")
    (folder / "private-paths").write_text("*.other\n")
    text = (folder / "settings.json").read_text()
    (folder / "settings.json").write_text(text.replace('"max": 20', '"max": 21'))
    row = next(a for a in runtime.Config().app_report()["agents"] if a["id"] == "file-agent")
    assert row["state"] == "changed" and row["changed"] == ["settings", "ignore"]
    assert "settings, ignore" in row["why"]


def test_the_check_warns_about_a_file_nothing_names_and_an_ask_that_is_not_there(world):
    folder = put(world, "notes-helper")
    (folder / "old.json").write_text("{}")
    got = runtime._check_manifest(str(folder), runtime.Config())
    assert got["ok"] and any("old.json" in w for w in got["warnings"])
    assert any("file-agent, which is not installed" in w for w in got["warnings"])
    put(world, "file-agent")
    got = runtime._check_manifest(str(folder), runtime.Config())
    assert not any("not installed" in w for w in got["warnings"])


def test_a_format_1_agent_reads_no_settings(world, monkeypatch):
    shutil.copytree(FIX / "v1" / "web-agent", world.root / "web-agent")
    monkeypatch.setattr(appsettings, "load_page", lambda *a: pytest.fail("read"))
    got = agent_now(world, "web-agent")
    assert got.ok and got.page is None and got.format == 1 and set(got.parts) == {
        "manifest", "instructions", "skills"}
    write(world)
