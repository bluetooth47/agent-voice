"""The Advanced tab and the All view (agents page merge, Advanced lane)."""
from __future__ import annotations

import json
import shutil

import pytest

import launch_extras
from qml_scan import ROOT, scan
from test_agents_page import function_source, run_js

FOLDERS = ROOT / "AgentFolders.qml"
ADVANCED = ROOT / "pages" / "AgentAdvancedTab.qml"
ALL = ROOT / "pages" / "AgentsAllView.qml"

needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")


def moved(agents, frm, to, busy=False, max_agents=8):
    """Run AgentFolders.move and return (what it returned, the lists it saved,
    what it said)."""
    script = f"""
var AGENTS = {json.dumps(agents)};
var saved = [];
var s = {{ voiceAgents: AGENTS, maxAgents: {max_agents},
          agentId: function(a) {{ return String(a.id || a.name || "") }} }};
var af = {{ busy: {json.dumps(busy)}, queue: [], note: "" }};
function entries(skip) {{ return AGENTS.map(function(a) {{ return Object.assign({{}}, a) }}) }}
function saveAgents(list) {{ saved.push(list) }}
{function_source(FOLDERS, "move")}
var out = move({frm}, {to});
console.log(JSON.stringify([out, saved, af.note]))
"""
    return run_js(script)


def agent(i, **more):
    return {"id": i, "name": i, **more}


@needs_node
def test_a_move_changes_the_order_and_nothing_else():
    agents = [agent("a", level="trusted", futureField={"kept": [1]}), agent("b"), agent("c")]
    ok, saved, note = moved(agents, 0, 2)
    assert ok and note == ""
    assert saved == [[agents[1], agents[2], agents[0]]]
    ok, saved, _ = moved(agents, 2, 0)
    assert saved == [[agents[2], agents[0], agents[1]]]


@needs_node
@pytest.mark.parametrize("frm,to", [(0, 0), (0, -1), (2, 3), (-1, 0), (3, 0)])
def test_a_move_to_nowhere_saves_nothing(frm, to):
    ok, saved, _ = moved([agent("a"), agent("b"), agent("c")], frm, to)
    assert ok is False and saved == []


@needs_node
def test_a_move_waits_for_a_folder_operation():
    ok, saved, note = moved([agent("a"), agent("b")], 0, 1, busy=True)
    assert ok is False and saved == []
    assert note.startswith("Not moved: ") and "still being saved" in note


@needs_node
@pytest.mark.parametrize("agents,word", [
    ([agent("a"), {"id": "a", "name": "other"}], "the id a"),
    ([agent("a"), {"id": "b", "name": " A "}], "wake phrase"),
    ([agent("a"), agent("b"), agent("c")], "more than 2"),
])
def test_a_move_that_would_change_which_entry_is_used_is_refused_and_says_why(agents, word):
    ok, saved, note = moved(agents, 0, 1, max_agents=2 if "more" in word else 8)
    assert ok is False and saved == []
    assert note.startswith("Not moved: ") and word in note


def test_the_order_is_changed_only_from_the_all_view_through_the_folders():
    callers = [p.name for p in sorted((ROOT / "pages").glob("*.qml"))
               if "s.folders.move(" in scan(p).nocomment]
    assert callers == ["AgentsAllView.qml"]
    view = scan(ALL).nocomment
    # Reachable without a pointer, and named.
    assert "Keys.onUpPressed: page.move(row.at, row.at - 1)" in view
    assert "Keys.onDownPressed: page.move(row.at, row.at + 1)" in view
    assert 'Accessible.name: "Move " + who.label' in view
    assert "preventStealing: true" in view


def test_the_advanced_tab_is_five_cards():
    src = scan(ADVANCED).nocomment
    titles = [t for t in ("How it starts", "Conversation", "MCP servers", "Activity", "This agent")
              if f'title: "{t}"' in src]
    assert len(titles) == 5
    order = [src.index(f'title: "{t}"') for t in titles]
    assert order == sorted(order)


@pytest.mark.parametrize("path", [ADVANCED, ALL])
def test_every_text_is_plain(path):
    """Agent names, flags, variable names and daemon words are drawn here."""
    src = scan(path).nocomment
    assert src.count("Text {") == src.count("textFormat: Text.PlainText")


def test_what_it_is_sent_has_the_whole_width():
    """PromptPreview's header lines neither wrap nor elide: half a card cut
    them off, Show button and all."""
    s = scan(ADVANCED)
    at = s.clean.index("CardGrid {")
    end = s.closes[s.clean.index("{", at)]
    assert "PromptPreview {" not in s.clean[at:end]


def test_every_danger_button_fits_the_card_it_is_in():
    """Its question holds a name; without a width it could run off a narrow card."""
    for path in (ADVANCED, ALL):
        s = scan(path)
        for at in [i for i in range(len(s.clean)) if s.clean.startswith("DangerButton {", i)]:
            brace = s.clean.index("{", at)
            assert "maxWidth:" in s.src[at:s.closes[brace]], f"{path.name}:{s.lineno(at)}"


# --- an environment name written by hand that a launch refuses --------------------------

SECRET = "PREVIEW-SECRET-0042"


@pytest.fixture
def hand_written_env():
    path = launch_extras.env_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"version": 1, "agents": {"main": {
        "LD_PRELOAD": SECRET, "OPENAI_API_KEY": SECRET, "OTHER_KEY": SECRET + "\x00"}}}))
    path.chmod(0o600)
    yield path
    path.unlink(missing_ok=True)


def test_a_refused_name_is_reported_with_why_and_never_a_value(hand_written_env, capsys):
    assert launch_extras.env_cli("main", "list", None, False, True) == 0
    out = capsys.readouterr().out
    got = json.loads(out)
    assert got["names"] == ["LD_PRELOAD", "OPENAI_API_KEY", "OTHER_KEY"]
    assert set(got["refused"]) == {"LD_PRELOAD", "OTHER_KEY"}
    assert got["refused"]["LD_PRELOAD"].startswith("LD_PRELOAD is never set for an agent: ")
    assert got["refused"]["OTHER_KEY"] == "OTHER_KEY has a value that cannot be passed"
    assert launch_extras.env_cli("main", "list", None, False, False) == 0
    text = capsys.readouterr()
    assert "refused: LD_PRELOAD" in text.err
    assert SECRET not in out + text.out + text.err


@pytest.mark.parametrize("program", ["claude", "codex"])
def test_the_launch_still_refuses_it(hand_written_env, program):
    env, problem = launch_extras.env_for("main")
    assert problem == ""
    with pytest.raises(launch_extras.LaunchRefused) as e:
        launch_extras.popen_env(program, env)
    assert "LD_PRELOAD is never set" in str(e.value) and SECRET not in str(e.value)


def test_removing_the_refused_ones_clears_the_report_and_the_launch(hand_written_env):
    for name in ("LD_PRELOAD", "OTHER_KEY"):
        assert launch_extras.unset_env("main", name)
    assert launch_extras.env_refused("main") == {}
    env, _ = launch_extras.env_for("main")
    assert launch_extras.popen_env("claude", env)["OPENAI_API_KEY"] == SECRET


def test_the_tab_draws_the_refusal():
    src = scan(ADVANCED).nocomment
    assert "page.envRefused = d.refused || ({})" in src
    assert '"   · refused: " + envItem.why' in src


def test_an_armed_remove_has_the_variables_row_to_itself():
    """The question can take the whole row; the name and reason, wrapped into
    what was left, drew over it or made the row jump."""
    src = scan(ADVANCED).nocomment
    assert "visible: !envRemove.armed" in src
    assert "height: envRemove.armed ? envRemove.height : " in src
