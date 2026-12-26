"""The Tools & skills tab laid out as cards (Agents page, Tools lane): the
rules the new layout has to keep that no older test says."""
from __future__ import annotations

import re
from pathlib import Path

from qml_scan import scan

ROOT = Path(__file__).resolve().parent.parent
TAB = ROOT / "pages" / "AgentToolsTab.qml"


def test_the_four_sections_are_cards_two_across_where_there_is_room():
    src = scan(TAB).nocomment
    at = [src.index('objectName: "%s"' % n) for n in ("builtIn", "foundTools", "fromCommunal", "ownSkills")]
    assert at == sorted(at)
    assert src.count("CardGrid {") == 2
    # A width of its own would override the grid's column, and push the
    # second card off the page.
    for name in ("builtIn", "foundTools", "fromCommunal", "ownSkills"):
        head = src[src.index('objectName: "%s"' % name):]
        head = head[:head.index("title:")]
        assert not re.search(r"\bwidth:", head), name


def test_every_agents_switch_is_not_called_on_while_a_change_has_turned_it_off():
    src = scan(TAB).nocomment
    assert re.search(r'found\.modelData\.shared_changed \? "off" : found\.modelData\.shared', src)


def test_a_switch_moved_back_beside_its_name_gets_its_own_width_again():
    """SettingRow leaves a control the row's width when it un-stacks, which
    it does when the window grows."""
    src = scan(TAB).nocomment
    assert src.count("onStackedChanged: page.refit(") == 2


def test_how_to_write_a_skill_is_folded_and_reachable_by_keyboard():
    src = scan(TAB).nocomment
    body = src[src.index('objectName: "howToSkill"'):]
    assert "focusable: true" in body[:500] and "accessibleName:" in body[:500]
    assert "visible: page.howOpen" in body
    assert 'howOpen = false' in src[:src.index('objectName: "toolsTab"')]


def test_a_lifted_skill_card_goes_to_the_scaled_scene_when_there_is_one():
    """Contract section 5 rule 6."""
    src = scan(ROOT / "ui" / "SkillCard.qml").nocomment
    assert src.index('a.objectName === "settingsScene"') < src.index("ghost.parent = top")


def test_the_links_and_the_folder_stay_when_nothing_could_be_read():
    """A catalog that cannot be read must leave the ways on and to retry."""
    src = scan(TAB).nocomment
    for at in [m.start() for m in re.finditer(r"CardGrid \{", src)]:
        head = src[at:src.index("Card {", at + len("CardGrid {"))]
        assert "visible:" not in head
    for name in ("builtIn", "fromCommunal", "ownSkills"):
        head = src[src.index('objectName: "%s"' % name):]
        assert "visible:" not in head[:head.index("title:")], name
