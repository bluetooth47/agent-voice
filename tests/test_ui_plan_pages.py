"""The settings pages after the UI plan (the UI plan (planning notes, now only in the git history)).

Listening holds everything about your voice coming in, transcription
included; Voice became "Voice and sounds" and holds everything going out.
Page ids and setting keys are unchanged, so links, search and shell.json
keep working.

Listening was "Microphone and wake phrase" for one commit of the plan. The
name was wider than the sidebar, wrapped to two lines there, and was taken
back at the user's word (2026-12-04): the page is Listening everywhere.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from qml_sources import page

ROOT = Path(__file__).resolve().parent.parent


def _labels() -> dict[str, str]:
    text = (ROOT / "Settings.qml").read_text()
    return dict(re.findall(r'\{ id: "(\w+)",\s+label: "([^"]+)"', text))


def test_the_pages_names_and_ids():
    labels = _labels()
    assert labels["listening"] == "Listening"
    assert labels["voice"] == "Voice and sounds"
    assert 'title: "Listening"' in page("Listening")
    assert 'title: "Voice and sounds"' in page("Voice")


def test_search_sends_transcription_to_the_input_page():
    index = (ROOT / "ui" / "SettingsIndex.js").read_text()
    rows = [json.loads(m) for m in re.findall(r'^(\{.*\}),?$', index, re.M)]
    where = {r["key"]: r["page"] for r in rows if "key" in r}
    assert where["model"] == "listening" and where["livePartials"] == "listening"
    assert where["speakReplies"] == "voice" and where["chimes"] == "voice"


def test_no_visible_text_names_a_page_by_a_name_it_does_not_have():
    """Navigation, titles, search and help move together (the plan): nothing
    drawn, generated or documented still says the name Listening had for one
    commit, or calls Voice and sounds the Voice page."""
    sources = [ROOT / "Setup.qml", ROOT / "Settings.qml", ROOT / "README.md",
               ROOT / "daemon" / "agentvoice_skill.py",
               *sorted((ROOT / "pages").glob("*.qml")), *sorted((ROOT / "ui").glob("*.qml"))]
    for path in sources:
        text = path.read_text()
        for stale in ("Microphone and wake phrase", "on the Voice page"):
            visible = [ln for ln in text.splitlines()
                       if stale in ln and not ln.strip().startswith("//")]
            assert visible == [], f"{path.name}: {visible}"


def test_an_engine_without_a_second_check_says_so_instead_of_greyed_controls():
    """Vosk and openWakeWord decide alone: who votes and when a wake counts
    are not choices there, so a sentence replaces them. sherpa-onnx keeps
    them, and "Both must agree" chosen anywhere keeps the selector so wakes
    held closed can be undone on this page."""
    lp = page("Listening")
    assert "readonly property bool engineHasCheck: s.sherpaLive" in lp
    votes = lp[lp.index('objectName: "secondCheckVotes"'):]
    assert "visible: page.engineHasCheck" in votes[:200]
    note = lp[lp.index('objectName: "noSecondCheck"'):]
    assert "visible: !page.engineHasCheck" in note[:200]
    decision = lp[lp.index('objectName: "set-wakeDecision"'):]
    assert 'visible: page.engineHasCheck || page.decision === "both"' in decision[:200]
    sole = lp[lp.index('objectName: "soleDecider"'):]
    assert 'visible: !page.engineHasCheck && page.decision !== "both"' in sole[:200]
    # Vosk's own bar stays: its grammar's confidence is its decision.
    conf = lp[lp.index('objectName: "set-wakeConfidencePct"'):]
    assert "visible: !page.s.owwLive && !page.s.sherpaLive" in conf[:200]


def test_the_follow_up_says_its_length_and_open_mic_its_action():
    cp = page("Conversation")
    assert 'label: "Brief follow-up after replies"' in cp
    assert '"Listens for " + page.followUpSeconds + " after each reply' in cp
    seconds = cp[cp.index("readonly property string followUpSeconds"):]
    seconds = seconds[:seconds.index("\n  }")]
    assert 'page.num("followUpMs", 7000)' in seconds
    assert 'text: page.openMicOn ? "Turn off open mic" : "Turn on open mic"' in cp


def test_a_long_sidebar_label_wraps_rather_than_running_into_the_page():
    nav = (ROOT / "ui" / "SidebarNav.qml").read_text()
    label = nav[nav.index("id: entryLabel"):]
    label = label[:label.index("\n          }")]
    assert "wrapMode: Text.WordWrap" in label and "width: entryRow.width" in label
    assert "entryLabel.implicitHeight" in nav


# --- tools and skills ----------------------------------------------------------


def test_keep_is_called_accept_file_change_everywhere_it_acknowledges_one():
    for rel in ("ui/FileEditor.qml", "pages/AgentDetailsPage.qml", "pages/CommunalPage.qml"):
        text = (ROOT / rel).read_text()
        assert 'text: "Keep"' not in text, rel
        assert 'text: "Accept file change"' in text, rel
    fe = (ROOT / "ui" / "FileEditor.qml").read_text()
    # The supporting text says what accepting does.
    assert "makes this the version Settings knows, so this notice goes" in fe


def _fix_needles() -> list[str]:
    text = (ROOT / "Settings.qml").read_text()
    fn = text[text.index("function skillFix(problem)"):]
    fn = fn[:fn.index("\n  }\n")]
    return re.findall(r'p\.indexOf\("([^"]+)"\) >= 0', fn)


def test_every_reason_the_skill_validator_gives_has_a_next_step():
    """The step is chosen by the validator's own words, so a reworded reason
    would silently lose its step: this runs the real validator over a broken
    skill of each kind and checks every reason it returns is matched."""
    import agentfs
    cases = {
        "no-desc": "---\nname: no-desc\n---\nbody\n",
        "no-name": "---\ndescription: d\n---\n",
        "no-front": "just text\n",
        "unclosed": "---\nname: unclosed\ndescription: d\n",
        "wrong-name": "---\nname: other\ndescription: d\n---\n",
        "long-desc": "---\nname: long-desc\ndescription: " + "x" * (agentfs.SKILL_DESC_MAX + 1) + "\n---\n",
        "long-file": "---\nname: long-file\ndescription: d\n---\n" + "x" * agentfs.SKILL_MAX,
        "empty": "",
        "Bad_Name": "---\nname: Bad_Name\ndescription: d\n---\n",
        "agentvoice": "---\nname: agentvoice\ndescription: d\n---\n",
        "hooky": "---\nname: hooky\ndescription: d\nhooks: x\n---\n",
    }
    needles = _fix_needles()
    for folder, text in cases.items():
        desc, why = agentfs.parse_skill(folder, text)
        assert why, folder
        assert any(n in why for n in needles), f"{folder}: no next step for {why!r}"
    # The plan's own example, said in its words.
    assert "Add a description: line near the top of SKILL.md" in (ROOT / "Settings.qml").read_text()


def test_each_skill_card_with_a_problem_shows_its_next_step():
    card = (ROOT / "ui" / "SkillCard.qml").read_text()
    assert 'text: card.fix !== "" ? "To fix: " + card.fix : ""' in card
    for rel, want in (("pages/AgentDetailsPage.qml", 2), ("pages/CommunalPage.qml", 2)):
        text = (ROOT / rel).read_text()
        assert text.count("fix: page.s.skillFix(modelData.problem)") == want, rel


# --- the permission prompt -----------------------------------------------------


def _settings() -> str:
    return (ROOT / "Settings.qml").read_text()


def test_the_prompt_leads_with_the_agent_and_the_action():
    s = _settings()
    fn = s[s.index("function permissionTitle()"):]
    fn = fn[:fn.index("\n  }\n")]
    assert 'return "Allow " + who + " to " + what + "?"' in fn
    assert '"Bash": "run this shell command"' in fn
    # Anything unlisted still reads as a verb phrase, MCP tools included.
    assert "root.toolWords(t)" in fn
    title = s[s.index('objectName: "promptTitle"'):]
    title = title[:title.index("font.bold")]
    assert "root.permissionTitle()" in title
    assert "wrapMode: Text.WordWrap" in title and "Text.PlainText" in title
    assert '"Allow this?"' not in s


def test_the_reason_comes_before_the_sentence_and_the_command():
    s = _settings()
    prompt = s[s.index("// --- permission prompt"):]
    reason = prompt.index('objectName: "promptReason"')
    assert reason < prompt.index('" wants to " + root.toolWords') < prompt.index("BorderSurface {")
    block = prompt[reason:reason + 500]
    assert "Text.PlainText" in block and "Style.font.body" in block
