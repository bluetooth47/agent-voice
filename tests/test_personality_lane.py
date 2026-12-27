"""The Personality tab keeps what was typed (Agents page, stage 2).

An editor belongs to one agent for good, and text its file is not known to
hold is kept outside the page. The behaviour was driven by hand in the
headless preview; what is held here is the structure it rests on.
"""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TAB = (ROOT / "pages" / "AgentPersonalityTab.qml").read_text()
DRAFT = (ROOT / "ui" / "PersonalityDraft.qml").read_text()
STORE = (ROOT / "ui" / "PersonalityDrafts.js").read_text()

FILES = ("role", "personality", "instructions")


def test_an_editor_never_moves_to_another_agent():
    targets = re.findall(r"^\s*target: (\w+)\.agent$", TAB, re.M)
    assert sorted(set(targets)) == ["instructionsOf", "personalityOf", "roleOf"]
    assert "target: page.folderTarget" not in TAB
    # The list they are built from only grows: clearing it, or swapping the
    # model, would destroy editors with text in them.
    assert "kept.append(" in TAB
    assert not re.search(r"kept\.(remove|clear|set|insert|move)\(", TAB)


def test_a_box_out_of_sight_is_off():
    # A hidden box would keep the keyboard focus.
    assert TAB.count("enabled: chosen && page.active") == len(FILES)


def test_each_box_has_a_draft_as_its_keeper_and_a_history():
    for f in FILES:
        assert f"keeper: {f}Draft" in TAB
        assert f"enabled: !{f}Draft.pending" in TAB
        assert f"onRestored: {f}Box.reload()" in TAB
    assert TAB.count("PersonalityDraft {") == TAB.count("FileHistory {") == len(FILES)


def test_drafts_outlive_the_page_and_are_not_written_to_disk():
    assert STORE.startswith(".pragma library")
    assert "Process" not in DRAFT and '"agentvoice"' not in DRAFT


def test_a_refused_or_partial_file_is_never_written_behind_the_persons_back():
    keep = DRAFT[DRAFT.index("function keep("):DRAFT.index("function track(")]
    assert "var untried = ed !== null && !ed.holding && !ed.partial" in keep
    assert "ed.sentChars(text) <= ed.limit" in keep
    assert "ed.sentChars(t) <= ed.limit" in DRAFT
    for signal in ("onNoteChanged", "onConflictStampChanged"):
        assert f"function {signal}() {{ guard.track() }}" in DRAFT
    assert "if (untried && Drafts.alive())" in keep
    assert "!ed.partial && ed.conflictStamp === \"\" && ed.note === \"\"" in DRAFT
    assert "d !== null && d.untried" in DRAFT


def test_the_keeper_writes_only_through_the_folders_and_reads_first():
    keeper = (ROOT / "ui" / "PersonalityKeeper.qml").read_text()
    assert '"write"' not in keeper
    assert keeper.index('"show"') < keeper.index("folders.keep(j.target")


def test_hidden_editors_do_not_follow_the_folders():
    assert TAB.count("when: roleOf.chosen") == 2
    assert not re.search(r"watch: \w+Agent\.watch", TAB)


def test_discarding_is_confirmed():
    for discard in ("guard.editor.showTheirs()", "onConfirmed: {\n        Drafts.drop("):
        at = DRAFT.index(discard)
        assert "onConfirmed:" in DRAFT[at - 40:at + 20]


def test_all_text_is_plain():
    assert DRAFT.count("Text {") == DRAFT.count("textFormat: Text.PlainText")


def test_a_discarded_draft_is_not_written_and_a_dead_keeper_is_replaced():
    keeper = (ROOT / "ui" / "PersonalityKeeper.qml").read_text()
    assert "j.base !== \"\" && wanted(j)" in keeper
    assert "Component.onDestruction: Drafts.forget(keeper)" in keeper
    assert "if (!alive() && folders)" in STORE


def test_a_restored_conflict_still_protects_what_is_on_disk():
    restore = DRAFT[DRAFT.index("function restore("):DRAFT.index("function nameBox(")]
    assert restore.index("ed.conflictStamp = ed.stamp") < restore.index("ed.stamp = base")
