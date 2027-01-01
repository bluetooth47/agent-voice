"""Every setting has one home.

The settings page was scattered: agent settings in three boxes, the wake word
in four. Splitting it into pages fixes that only while each setting stays on
the page it belongs to, so this holds it: every key the manifest declares is
*changed* on exactly one settings page. A key read elsewhere (the Overview
shows the gate, the roster names the voice) is fine; a second control
for it is the scattering coming back.

The popup's five quick toggles and voice are the deliberate exception, and
live in Panel.qml, not in pages/. First-run setup (Setup.qml, master plan
M28) is the other: a walk through seven keys whose homes are the Listening
and Agents pages, written through the overlay's put() and held below to
exactly those seven. Its permission level was one too until M3
removed it (bug D): permissions are per agent, with one home on the Agents
page. So is the Voice page's
library, whose "Use for" sets an agent's voice: it goes through the overlay's
`assignVoice`, never a page's own put, so the agent's Setup tab stays the voice's
one home and the library is a shortcut to it (held below).
"""
from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PAGES = sorted((ROOT / "pages").glob("*.qml"))


def _declared() -> set[str]:
    manifest = json.loads((ROOT / "manifest.json").read_text())
    return {k["key"] for k in manifest["barWidget"]["schema"]}


def _writers(key: str) -> list[str]:
    # `s.put("key", ...)`, or a page helper that writes one key of a per-agent
    # map, `putMap("key", ...)`.
    pattern = re.compile(r'\b(?:put|putMap)\("' + re.escape(key) + r'"')
    return [p.name for p in PAGES if pattern.search(p.read_text())]


def test_there_are_pages_to_check():
    assert len(PAGES) >= 7, [p.name for p in PAGES]


def test_every_setting_is_changed_on_exactly_one_page():
    wrong = {k: _writers(k) for k in sorted(_declared()) if len(_writers(k)) != 1}
    assert wrong == {}, wrong


def test_a_reset_goes_back_to_the_manifest_default():
    """`reset` links call resetKey, which needs the defaults the manifest
    declares; the overlay reads them from the file rather than relying on the
    shell to pass the manifest in."""
    settings = (ROOT / "Settings.qml").read_text()
    assert 'Qt.resolvedUrl("manifest.json")' in settings
    assert "m.barWidget.defaults" in settings


def test_every_page_is_reachable_from_the_sidebar():
    settings = (ROOT / "Settings.qml").read_text()
    agents = (ROOT / "pages" / "AgentsPage.qml").read_text()
    for p in PAGES:
        if p.stem.endswith("Page"):
            assert f"{p.stem} {{ s: root }}" in settings, f"{p.name} is never shown"
        else:
            # A part of the Agents page: a tab, All, or the chosen agent.
            assert re.search(r"\b" + p.stem + r" \{", agents), f"{p.name} is never shown"


def test_the_voice_librarys_shortcut_goes_through_one_function():
    voice = (ROOT / "pages" / "VoicePage.qml").read_text()
    assert "s.assignVoice(" in voice
    assert not re.search(r'\bput\("(voice|voiceAgents)"', voice)
    settings = (ROOT / "Settings.qml").read_text()
    body = settings[settings.index("function assignVoice("):]
    body = body[:body.index("\n  }")]
    assert 'root.put("voice", v)' in body and "root.chooseVoice(v)" in body


# --- FIELD_HOMES: the keys the test above cannot see ------------------------
#
# The test above reads manifest *schema* keys, which leaves out two kinds of
# setting: the six the manifest gives a default but no schema entry (maps and
# lists Omarchy cannot draw a control for), and every field inside an entry
# of `voiceAgents`, which is one key holding all the extra agents. Those are
# exactly what the redesign moves around most (master plan, M1), so before
# anything moves this says where each one is written.
#
# For a voiceAgents[i] field: (the page that writes it, its main-agent twin
# or None). A field is written through the page's `updateAgent(i, "field",
# ...)`, or through a ui/ piece whose `edited("field", ...)` the page passes
# to updateAgent. None as the page means no control writes it: `id` is
# filled in by the list functions themselves, and `instructions` is the
# pre-folder field, read as a fallback and migrated into the agent's folder
# (Phase 10), never written again.
FIELD_HOMES: dict[str, tuple[str | None, str | None]] = {
    "enabled": ("AgentsPage.qml", None),          # the main agent cannot be switched off
    # G1 item 24: whether the wake engine listens for an extra voice agent's
    # wake phrase; the main agent is always listened for (no main* twin).
    "listen": ("AgentSetupTab.qml", None),
    "label": ("AgentSetupTab.qml", "mainName"),
    "name": ("AgentSetupTab.qml", "phrase"),
    "agent": ("AgentSetupTab.qml", "mainProgram"),
    "model": ("AgentSetupTab.qml", "agentModels"),
    "effort": ("AgentSetupTab.qml", "agentEfforts"),
    "level": ("AgentSetupTab.qml", "permissions"),
    "voice": ("AgentSetupTab.qml", "voice"),
    "speed": ("AgentSetupTab.qml", "voiceSpeed"),
    "narration": ("AgentSetupTab.qml", "narration"),
    "projectDir": ("AgentSetupTab.qml", "projectDir"),
    # Since M10 through the overlay's setAgentTool, called from the Tools &
    # skills tab only (OVERLAY_HOMES below).
    "tools": ("AgentToolsTab.qml", "mainTools"),
    # Phase M11: through the overlay's setAgentSkill, the same way.
    "skillsOff": ("AgentToolsTab.qml", "mainSkillsOff"),
    "notesWrite": ("AgentNotesTab.qml", "mainNotesWrite"),
    "collaboration": ("CrewMapPage.qml", "mainCollaboration"),
    "acceptsWork": ("CrewMapPage.qml", "mainAcceptsWork"),
    # Master plan M20: which saved chats its chat tools may search, on the
    # Crew map's panel for the agent, with the two above.
    "chatSearch": ("CrewMapPage.qml", "mainChatSearch"),
    # Master plan M27: whether it speaks up when background work finishes,
    # on Setup's While it works.
    "speakWhenDone": ("AgentSetupTab.qml", "mainSpeakWhenDone"),
    "endpointUrl": ("AgentSetupTab.qml", "endpointUrl"),
    "endpointModel": ("AgentSetupTab.qml", "endpointModel"),
    "endpointIsAgent": ("AgentSetupTab.qml", "endpointIsAgent"),
    "endpointTimeoutS": ("AgentSetupTab.qml", "endpointTimeoutS"),
    "endpointHistoryTurns": ("AgentSetupTab.qml", "endpointHistoryTurns"),
    # Phase M17: how it is launched, on the Advanced tab; an extra
    # agent's through the overlay's setAgentField (OVERLAY_HOMES below), the
    # main agent's twins put there directly.
    "resume": ("AgentAdvancedTab.qml", "mainResume"),
    "idleTimeoutS": ("AgentAdvancedTab.qml", "mainIdleTimeoutS"),
    # Multi-agent M10: the limit while a step it started is unfinished.
    "workTimeoutS": ("AgentAdvancedTab.qml", "mainWorkTimeoutS"),
    "extraArgs": ("AgentAdvancedTab.qml", "mainExtraArgs"),
    "id": (None, None),
    "instructions": (None, None),
}

# Fields a page sets through a ui/ piece's edited(key, value) signal, which
# the page hands to updateAgent with the key it was given.
VIA_PIECE = {"EndpointEditor": ("endpointUrl", "endpointModel", "endpointIsAgent",
                                "endpointTimeoutS", "endpointHistoryTurns")}

# A field or key written outside a page, and the one named overlay function
# that may do it. The Voice library's "Use for" goes through assignVoice (held
# above); removing, restoring and undoing an agent rewrites the whole list
# through AgentFolders' saveAgents. The popup's voice picker is the
# documented exception (module docstring); its level picker went in M3.
OUTSIDE_WRITERS: dict[tuple[str, str], set[str]] = {
    # Approve on the Application agents page, said to be one; its one caller is
    # held by test_only_an_approve_is_said_to_be_one.
    ("Settings.qml", "function putApproval"): {"appAgentApprovals"},
    ("Settings.qml", "function assignVoice"): {"voice", "voiceAgents", "field:voice"},
    # One field of one agent's entry, for the tab that names the field
    # (_field_writers reads the field at each call).
    ("Settings.qml", "function updateAgent"): {"voiceAgents"},
    # Phase M10: an agent's own tool switches, the one overlay function the
    # Tools & skills tab writes them through.
    ("Settings.qml", "function setAgentTool"): {"mainTools", "voiceAgents", "field:tools"},
    # Phase M11: the skills switched off for an agent.
    ("Settings.qml", "function setAgentSkill"): {"mainSkillsOff", "voiceAgents", "field:skillsOff"},
    # Phase M17: an extra agent's launch fields.
    ("Settings.qml", "function setAgentField"): {"voiceAgents", "field:resume",
                                                 "field:idleTimeoutS", "field:workTimeoutS",
                                                 "field:extraArgs"},
    ("Settings.qml", "function trainVerifier"): {"engine"},
    ("AgentFolders.qml", "function saveAgents"): {"voiceAgents"},
    ("Panel.qml", "*"): {"voice"},
    # Master plan M28: first-run setup. Not a page: each of these keys keeps
    # its one home (Listening, Agents) and setup is a guided shortcut to it.
    ("Setup.qml", "*"): set(),          # filled from SETUP_KEYS below
}

# The keys first-run setup may write, and the only ones: the gate, the wake
# word and the main agent's program and name. Never a permission level, an
# agent folder, another agent, an endpoint or a voice.
SETUP_KEYS = {"adaptiveGate", "micThresholdDb", "engine", "phrase", "owwModel",
              "mainProgram", "mainName"}
OUTSIDE_WRITERS[("Setup.qml", "*")] = SETUP_KEYS
# Walkthrough plan W3: setup finishing names the main agent after its
# program, and sets the phrase to match where that was measured -- two of
# setup's own keys, written only while each is still its default
# (tests/test_default_name.py).
OUTSIDE_WRITERS[("Settings.qml", "function nameMainAgent")] = {"mainName", "phrase"}

DEFAULTS_ONLY = {"agentEfforts", "agentModels", "mainTools", "permissions",
                 "voiceAgents", "wakeAlsoSounds",
                 # Phase M8: two lists, written on the Crew map page.
                 "crewLinks", "crewQuarantine",
                 # Phase M10: the found tools for every agent, a map written
                 # on Communal → Tools.
                 "sharedTools",
                 # Phase M11: the main agent's skills switched off, a list
                 # written on Agents → Tools & skills.
                 "mainSkillsOff",
                 # Phase M15: the agents that take nothing from Communal, a
                 # list written on Communal → Who gets it.
                 "communalOff",
                 # Phase M17: the main agent's extra flags, a list written on
                 # Agents → Advanced.
                 "mainExtraArgs",
                 # Phase M31: which skills are communal beyond the ones every
                 # agent has, a map written on Communal → Skills.
                 "communalSkills",
                 # Application agents (G1 items 2, 8, 24): approved manifests
                 # and their listening and model choices, a list written on
                 # the Application Agents page.
                 "appAgentApprovals",
                 # Places no agent may touch: a list written on Communal →
                 # Rules & defaults.
                 "neverTouch",
                 # Crew map teams (G1 item 21): named agent groups, a list
                 # written on the Crew map page.
                 "crewTeams"}

# A key or an agent field whose one writer is an overlay function, and the
# one page that calls it (phase M10). The page is its home: a call from any
# other page is a second home.
OVERLAY_HOMES: dict[str, tuple[str, str]] = {
    "mainTools": ("setAgentTool", "AgentToolsTab.qml"),
    "field:tools": ("setAgentTool", "AgentToolsTab.qml"),
    "mainSkillsOff": ("setAgentSkill", "AgentToolsTab.qml"),
    "field:skillsOff": ("setAgentSkill", "AgentToolsTab.qml"),
    # Phase M17: an extra agent's launch fields. (The main agent's twins are
    # put by that page directly, so they need no entry here.)
    "field:resume": ("setAgentField", "AgentAdvancedTab.qml"),
    "field:idleTimeoutS": ("setAgentField", "AgentAdvancedTab.qml"),
    "field:workTimeoutS": ("setAgentField", "AgentAdvancedTab.qml"),
    "field:extraArgs": ("setAgentField", "AgentAdvancedTab.qml"),
}


def _overlay_callers(fn: str) -> set[str]:
    """The pages (and ui/ pieces) that call `s.<fn>(`."""
    from qml_scan import overlay_qml, scan
    out = set()
    for path in overlay_qml():
        if path.name == "Settings.qml":
            continue
        src = scan(path)
        for m in re.finditer(r"\b" + re.escape(fn) + r"\(", src.nocomment):
            if src.clean[m.start()] == src.src[m.start()]:
                out.add(("ui/" if path.parent.name == "ui" else "") + path.name)
    return out


def _defaults_only() -> set[str]:
    manifest = json.loads((ROOT / "manifest.json").read_text())["barWidget"]
    return set(manifest["defaults"]) - {k["key"] for k in manifest["schema"]}


def _daemon_fields() -> set[str]:
    """Every voiceAgents[i] field runtime.Config._agents() reads, parsed out
    of the function rather than listed by hand, so a field the daemon
    starts reading needs a home here before the suite passes."""
    import ast
    tree = ast.parse((ROOT / "daemon" / "runtime.py").read_text())
    fn = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "_agents")
    out = set()
    for node in ast.walk(fn):
        if not isinstance(node, ast.Call):
            continue
        # entry.get("x")
        if (isinstance(node.func, ast.Attribute) and node.func.attr == "get"
                and isinstance(node.func.value, ast.Name) and node.func.value.id == "entry"
                and node.args and isinstance(node.args[0], ast.Constant)):
            out.add(node.args[0].value)
        # notes_choice(entry, "notesWrite") and its siblings
        if (len(node.args) >= 2 and isinstance(node.args[0], ast.Name) and node.args[0].id == "entry"
                and isinstance(node.args[1], ast.Constant) and isinstance(node.args[1].value, str)):
            out.add(node.args[1].value)
    return out


def _field_writers() -> dict[str, set[str]]:
    """field -> the files (and, outside pages/, functions) that write it."""
    from qml_scan import overlay_qml, scan
    found: dict[str, set[str]] = {}
    pieces = {}
    for name, fields in VIA_PIECE.items():
        s = scan(ROOT / "ui" / f"{name}.qml")
        emitted = set(re.findall(r'\bedited\("(\w+)"', s.nocomment))
        assert emitted == set(fields), (name, emitted)
        pieces[name] = fields
    for path in overlay_qml():
        s = scan(path)
        # ui/ pieces are scanned too, as their own writers: one that called
        # updateAgent itself would be a second home the page cannot see
        # (Codex review, M1). Their edited() signals are VIA_PIECE above.
        where = ("ui/" if path.parent.name == "ui" else "") + path.name
        for m in re.finditer(r'\bupdateAgent\([^"\n]*?"(\w+)"', s.nocomment):
            if s.clean[m.start()] == s.src[m.start()]:
                found.setdefault(m.group(1), set()).add(where)
        # Outside the Agents page's updateAgent: a copied entry given a field.
        for m in re.finditer(r'\bcopy\.(\w+)\s*=(?!=)', s.clean):
            if m.group(1) == "id":
                continue
            h = s.handler_of(m.start())
            found.setdefault(m.group(1), set()).add(f"{where} {h}")
        # An overlay function that writes one agent field (phase M10).
        for key, (fn, _) in OVERLAY_HOMES.items():
            if key.startswith("field:") and path.name != "Settings.qml" and \
                    re.search(r"\b" + re.escape(fn) + r"\(", s.nocomment):
                found.setdefault(key[6:], set()).add(where)
        # A piece whose edited(key, value) is handed to updateAgent.
        for name, fields in pieces.items():
            for m in re.finditer(r"\b" + name + r"\s*\{", s.clean):
                body = s.clean[m.end():s.closes[m.end() - 1]]
                if re.search(r"onEdited\s*:\s*function\s*\(\s*key\s*,\s*value\s*\)\s*\{[^}]*updateAgent\([^,]+,\s*key\b", body):
                    for f in fields:
                        found.setdefault(f, set()).add(where)
    return found


def test_the_defaults_only_keys_are_the_ones_this_file_knows():
    assert _defaults_only() == DEFAULTS_ONLY


def test_every_daemon_agent_field_has_a_home():
    assert _daemon_fields() == set(FIELD_HOMES), _daemon_fields() ^ set(FIELD_HOMES)


def test_every_agent_field_is_written_on_exactly_one_page():
    writers = _field_writers()
    unknown = set(writers) - set(FIELD_HOMES)
    assert unknown == set(), f"written but given no home in FIELD_HOMES: {unknown}"
    wrong = {}
    for field, (home, _) in FIELD_HOMES.items():
        got = writers.get(field, set())
        pages = {w for w in got if " " not in w}
        outside = {w for w in got if " " in w}
        allowed_outside = {f"{f} {fn}" for (f, fn), keys in OUTSIDE_WRITERS.items()
                           if f"field:{field}" in keys}
        if pages != ({home} if home else set()) or not outside <= allowed_outside:
            wrong[field] = sorted(got)
    assert wrong == {}, wrong


def _key_writers(key: str) -> list[str]:
    """_writers, plus the pages calling the overlay function that is the
    key's one writer (OVERLAY_HOMES)."""
    out = set(_writers(key))
    if key in OVERLAY_HOMES:
        out |= _overlay_callers(OVERLAY_HOMES[key][0])
    return sorted(out)


def test_every_main_twin_and_defaults_only_key_is_written_on_exactly_one_page():
    keys = {twin for _, twin in FIELD_HOMES.values() if twin} | DEFAULTS_ONLY
    wrong = {k: _key_writers(k) for k in sorted(keys) if len(_key_writers(k)) != 1}
    assert wrong == {}, wrong


def test_an_overlay_home_is_called_from_its_page_alone():
    """setAgentTool has one caller page (phase M10): a second page calling
    it is a second home for every agent's tools, which the twin test above
    would also catch -- this names it."""
    for key, (fn, page) in OVERLAY_HOMES.items():
        assert _overlay_callers(fn) == {page}, (key, _overlay_callers(fn))


def test_settings_written_outside_the_pages_go_through_named_functions():
    """Settings.qml, the popup and the helpers are not pages, so the
    one-page tests never read them. A write there is allowed only in the
    functions OUTSIDE_WRITERS names, for the keys it names."""
    from qml_scan import scan
    declared = _declared() | _defaults_only()
    wrong = []
    for name in ("Settings.qml", "Panel.qml", "AgentFolders.qml", "Chats.qml", "Hud.qml",
                 "Setup.qml"):
        path = ROOT / name
        if not path.exists():
            continue
        s = scan(path)
        for m in re.finditer(r'\b(?:put|set|putMap)\("(\w+)"', s.nocomment):
            key = m.group(1)
            if key not in declared or s.clean[m.start()] != s.src[m.start()]:
                continue
            h = s.handler_of(m.start())
            ok = any(f == name and (fn == "*" or fn == h) and key in keys
                     for (f, fn), keys in OUTSIDE_WRITERS.items())
            if not ok:
                wrong.append(f"{name}:{s.lineno(m.start())} {key} in {h or 'nothing'}")
    assert wrong == [], wrong


def test_field_homes_catches_a_second_writer():
    """Mutation, on the table rather than a file: a field claimed by a page
    that does not write it is reported, so the test is not vacuous."""
    writers = _field_writers()
    assert writers["voice"] >= {"AgentSetupTab.qml"}
    assert "ConversationPage.qml" not in writers.get("narration", set())
    assert writers["endpointUrl"] == {"AgentSetupTab.qml"}


def test_the_popup_no_longer_writes_a_permission_level():
    """Bug D (phase M3): the popup's "what Claude Code may do" picker was a
    second, global way to set -- and promote to trusted -- what is now set
    per agent on the Agents page. Read with the comments stripped, so a
    sentence about the old picker does not count as the picker."""
    from qml_scan import scan
    panel = scan(ROOT / "Panel.qml").nocomment
    assert '"permissions"' not in panel
    for gone in ("setMainLevel", "trustPending", "Trust it"):
        assert gone not in panel, gone
    agents = (ROOT / "pages" / "AgentSetupTab.qml").read_text()
    assert re.search(r'\b(?:put|putMap)\("permissions"', agents), "its one home"


# --- first-run setup (master plan M28) ---------------------------------------

def _setup_writes(path: Path) -> dict[str, list[int]]:
    """Every key Setup.qml writes, with the lines, however it is written: a
    put/set/putMap with a literal key, an `omarchy bar set`, or a put whose
    key is not a literal at all (which could be anything)."""
    from qml_scan import scan
    s = scan(path)
    out: dict[str, list[int]] = {}
    for m in re.finditer(r"\b(?:put|set|putMap|resetKey)\(\s*([^,)]*)", s.nocomment):
        if s.clean[m.start()] != s.src[m.start()]:
            continue
        arg = m.group(1).strip()
        lit = re.fullmatch(r'"(\w+)"', arg)
        key = lit.group(1) if lit else f"<not a literal: {arg}>"
        out.setdefault(key, []).append(s.lineno(m.start()))
    for m in re.finditer(r'"omarchy"\s*,\s*"bar"|omarchy bar set', s.nocomment):
        out.setdefault("<omarchy bar>", []).append(s.lineno(m.start()))
    return out


def test_setup_writes_exactly_the_keys_it_is_allowed():
    """The documented exception, held both ways: nothing outside SETUP_KEYS,
    and each of them really written (a key dropped from setup should be
    dropped from the list, so the list keeps saying what setup does)."""
    writes = _setup_writes(ROOT / "Setup.qml")
    assert set(writes) == SETUP_KEYS, {k: v for k, v in writes.items() if k not in SETUP_KEYS}


def test_setup_reaches_nothing_else_that_changes_settings_or_folders():
    """No agent list, folder, tool, skill or launch field, and no process but
    the one read-only `agentvoice about backends`."""
    from qml_scan import scan
    s = scan(ROOT / "Setup.qml")
    for call in ("updateAgent(", "saveAgents(", "folders.", "setAgentTool(", "setAgentSkill(",
                 "setAgentField(", "assignVoice(", "removeEverything(", "resetKey("):
        assert not s.calls(call), call
    commands = re.findall(r"command:\s*(\[[^\]]*\])", s.nocomment)
    assert commands == ['["agentvoice", "about", "backends", "--json"]'], commands


def test_the_setup_exception_catches_a_key_it_may_not_write(tmp_path):
    """Mutation: the same file with one more put, of a voice, and with a put
    whose key is computed, each fails the rule above."""
    src = (ROOT / "Setup.qml").read_text()
    anchor = "  function setPhrase(text) {"
    assert anchor in src
    for extra, bad in (('    s.put("voice", "ryan-medium")\n', "voice"),
                       ('    s.put(text, 1)\n', "<not a literal: text>")):
        mutant = tmp_path / "Setup.qml"
        mutant.write_text(src.replace(anchor, anchor + "\n" + extra, 1))
        assert bad in set(_setup_writes(mutant)) - SETUP_KEYS


def test_setup_is_offered_by_itself_only_when_everything_says_fresh():
    """Risk in the plan: setup overwriting a working agent, or reappearing at
    every login. It is offered by itself only when each of these is known to
    say "fresh", and only for a summons that asked for nothing; dropping any
    one of them fails here."""
    s = (ROOT / "Settings.qml").read_text()
    start = s.index("readonly property bool setupFresh:")
    expr = s[start:s.index("onSetupFreshChanged", start)]
    for term in ("setupMarkerRead", "setupMarker.status === undefined", "store.loaded",
                 "Object.keys(defaults).length > 0", "folders.foldersRead", "serviceKnown",
                 "engineInstalled", "!serviceActive", "!hasAgentFolder", "voiceAgents.length === 0",
                 '!changed("mainName")', '!changed("mainProgram")', '!changed("phrase")',
                 '!changed("engine")', '!changed("owwModel")'):
        assert term in expr, term
    offer = s[s.index("function offerSetup()"):]
    offer = offer[:offer.index("\n  }")]
    assert "!plainOpen || !setupFresh" in offer and "plainOpen = false" in offer
    run = s[s.index("function runSetup("):]
    run = run[:run.index("\n  }")]
    # The marker is written the moment it is shown, so it is not offered again.
    assert 'saveSetup("open"' in run


# --- application agents & teams settings (E0) ---------------------------------

def test_app_agents_and_teams_settings_have_all_three_places():
    import runtime
    manifest = json.loads((ROOT / "manifest.json").read_text())["barWidget"]
    for key, page in (("appAgentApprovals", "ApplicationAgentsPage.qml"),
                      ("crewTeams", "CrewMapPage.qml"),
                      ("neverTouch", "CommunalPage.qml")):
        assert manifest["defaults"][key] == []
        assert runtime.DEFAULTS[key] == []
        assert _key_writers(key) == [page]


def test_voice_agent_listen_field_is_read_and_never_main(cfg_factory):
    import shutil
    import subprocess
    import runtime
    from qml_scan import scan

    # Every edge case runtime.listen_choice and the Agents page predicate must
    # agree on: missing key, True, False, None, 1, "no", [] and {}.
    cases = [
        ("missing", {}),
        ("true", {"listen": True}),
        ("false", {"listen": False}),
        ("null", {"listen": None}),
        ("one", {"listen": 1}),
        ("str", {"listen": "no"}),
        ("list", {"listen": []}),
        ("dict", {"listen": {}}),
    ]
    expected = {
        "missing": True, "true": True, "false": False, "null": False,
        "one": False, "str": False, "list": False, "dict": False,
    }
    for label, entry in cases:
        assert runtime.listen_choice(entry, "listen") is expected[label], label
        cfg = cfg_factory(voiceAgents=[{"name": "sora", **entry}])
        assert cfg.agents()[0]["listen"] is expected[label], label

    assert FIELD_HOMES["listen"] == ("AgentSetupTab.qml", None)

    agents_path = ROOT / "pages" / "AgentSetupTab.qml"
    sc = scan(agents_path)
    src = sc.nocomment

    # The main agent's branch of write() never writes `listen`.
    main_branch = src[src.index("if (a.isMain) {"):src.index("return\n    }")]
    assert '"listen"' not in main_branch

    # Tie `visible: !page.isMain` to the `agent-listen` ToggleRow itself.
    m = re.search(r'objectName:\s*"agent-listen"', src)
    assert m, "no agent-listen control on AgentSetupTab.qml"
    assert sc.element_of(m.start()) == "ToggleRow"
    brace = sc.enclosing(m.start())[0]
    row = src[brace:sc.closes[brace] + 1]
    assert re.search(r"\bvisible\s*:\s*!page\.isMain\b", row), row
    assert re.search(r"\bchecked\s*:\s*page\.listen\b", row), row
    assert re.search(r'\bonToggled\s*:\s*page\.write\(\s*"listen"\s*,\s*!page\.listen\s*\)', row), row

    # Extract AgentContext's `listen` predicate and verify it
    # agrees with runtime.listen_choice on every case (and assert the exact
    # expression so bare runners without node still hold it).
    block = scan(ROOT / "pages" / "AgentContext.qml").nocomment
    pm = re.search(r"readonly property bool listen\s*:\s*([^\n]+)", block)
    assert pm, "no listen property on AgentContext"
    expr = pm.group(1).strip()
    node = shutil.which("node")
    if node:
        script = (
            f"var cases = {json.dumps(cases)};\n"
            "var out = {};\n"
            "for (var i = 0; i < cases.length; i++) {\n"
            "  var isMain = false, entry = cases[i][1];\n"
            f"  out[cases[i][0]] = Boolean({expr});\n"
            "}\n"
            "process.stdout.write(JSON.stringify(out));\n"
        )
        run = subprocess.run([node], input=script, capture_output=True, text=True, timeout=15)
        assert run.returncode == 0, run.stderr
        assert json.loads(run.stdout) == expected
    assert expr == "isMain || (entry.listen === undefined || entry.listen === true)", expr
