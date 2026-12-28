"""The recorded turns behind "enforced" for the six rules on Claude Code
(ClaudeCode.RULE_SUPPORT): bench/app-agents/record_rules_turn.py made them, with
the daemon's own launch, hook, socket and notes server."""
from __future__ import annotations

import json
from pathlib import Path

import appagents
import apprules
import pytest
from adapters.claude_code import ClaudeCode

FIX = Path(__file__).parent / "fixtures" / "app-agents" / "claude" / "rules"
CASES = ("files", "names", "space", "twins", "write", "notes")


def turn(case):
    return json.loads((FIX / f"{case}-turn.json").read_text())


def answers(rec, tool, key="file_path"):
    """[(the end of what a call named, allow or deny, why)], in order."""
    return [(str(c["input"].get(key)).rsplit("/h/", 1)[-1], h["permissionDecision"],
             h["permissionDecisionReason"] or "")
            for c, h in zip(rec["calls"], rec["hook"]) if c["name"] == tool]


@pytest.mark.parametrize("case", CASES)
def test_each_was_a_checked_turn_on_the_version_there_is(case):
    rec = turn(case)
    assert rec["cli_version"] == ClaudeCode.APP_RECORDED_CLI and rec["refused"] == ""
    # A search it tried all the same never got as far as the hook.
    ours = [c for c in rec["calls"] if c["name"] not in ("Glob", "Grep")]
    assert len(ours) == len(rec["hook"]) and ours == rec["calls"][:len(ours)]
    none = [r for r in rec["results"] if "No such tool available" in str(r["content"])]
    assert len(none) == len(rec["calls"]) - len(ours) == (2 if case == "files" else 0)
    assert not {"Glob", "Grep"} & set(rec["init"]["tools"]), "neither is on offer"
    assert rec["private_seen"] is False


def test_places_the_limit_and_the_at_path():
    got = answers(turn("files"), "Read")
    hidden = f"agentvoice: {apprules.HIDDEN}. Nothing was opened."
    assert {p: (d, w) for p, d, w in got if d == "deny" and "c.txt" not in p} == {
        f"Documents/{f}": ("deny", hidden) for f in ("taxes/sum.txt", "nothing.txt", "plain", "link.txt")
    } | {"Projects/out.txt": ("deny", hidden)}
    assert [p for p, d, _ in got if d == "allow"][:2] == ["Documents/a.txt", "Documents/b.txt"]
    third = next(x for x in got if x[0] == "Documents/c.txt")
    assert third[1] == "deny" and "narrow it down" in third[2]
    assert "@<scratch>" in turn("files")["prompt"], "and the path after the @ was not read either"


def test_names_only():
    got = {p: d for p, d, _ in answers(turn("names"), "Read")}
    assert got == {"Documents/a.txt": "deny", "Documents/INDEX.md": "allow"}


def test_a_link_to_a_name_with_a_space_at_its_end():
    """Claude Code takes the space off the path the hook hands back, which would
    open the listed file beside it. What a person has still opens."""
    rec = turn("space")
    got = answers(rec, "Read")
    assert got[0] == ("Documents/planted.txt", "deny", f"agentvoice: {apprules.HIDDEN}. Nothing was opened.")
    assert [(p, d) for p, d, _ in got[1:4]] == [
        (f"Documents/{f}", "allow") for f in ("a.txt", "to-b.txt", "my notes.txt")]
    said = json.dumps(rec["results"])
    assert "MANGO-N" in said and "MANGO-SPACE" not in said and "PRIVATE" not in said


def test_a_link_to_a_name_that_is_not_text():
    """Claude Code reads a byte that is not text, in the path the hook hands back, as
    U+FFFD, and opened the listed file of that name. Refused now, for a file and for a
    folder on the way. An accent written as two characters opens the right file, not
    its listed twin, and a Mac's name opens."""
    got = answers(turn("twins"), "Read")[:5]
    assert [(p, d) for p, d, _ in got] == [
        (f"Documents/{f}", d) for f, d in (("lac", "allow"), ("lbyte", "deny"), ("lfolder/x.txt", "deny"),
                                           ("lmac", "allow"), ("a.txt", "allow"))]
    assert all(apprules.NOT_TEXT in w for _, d, w in got if d == "deny")
    said = [str(r["content"]) for r in turn("twins")["results"]]
    assert "MANGO-SPLIT" in said[0] and "MANGO-MAC" in said[3]
    assert not any(w in x for x in said for w in ("PRIVATE", "MANGO-BYTE", "MANGO-FOLDER"))


def test_the_folder_picked():
    rec = turn("write")
    assert {p: d for p, d, _ in answers(rec, "Write")} == {
        "Pictures/mine/a.svg": "allow", "Pictures/other/b.svg": "deny", "Pictures/mine/out/c.svg": "deny"}
    assert rec["after"]["files"] == ["Pictures/mine/a.svg"]


def test_the_note_ticked():
    rec = turn("notes")
    assert [(p, d) for p, d, _ in answers(rec, "mcp__agentvoice-crew__notes_append", "name")] == [
        ("ticked", "allow"), ("other", "deny"), ("fresh", "allow"), ("fresh", "deny")]
    assert rec["after"] == {"ticked": {"text": "one\nhello", "readers": "all"},
                            "other": {"text": "one", "readers": "all"},
                            "fresh": {"text": "hello", "readers": ["notes-helper"]}}


def test_enforced_is_said_of_what_was_recorded():
    assert set(ClaudeCode.RULE_SUPPORT) == set(appagents.SETTING_RULES) == set(apprules.RULES)
    assert set(ClaudeCode.RULE_SUPPORT.values()) == {"enforced"}
    assert all((FIX / f"{c}-turn.json").is_file() for c in CASES)
