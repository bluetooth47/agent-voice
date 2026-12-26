"""The Setup tab (Agents page) and its endpoint editor: what the Setup lane
of the Agents page merge added. The preview targets `agents` drives the same
things with clicks."""

from pathlib import Path

from qml_scan import scan

ROOT = Path(__file__).resolve().parent.parent
SETUP = scan(ROOT / "pages" / "AgentSetupTab.qml").nocomment
EDITOR = scan(ROOT / "ui" / "EndpointEditor.qml").nocomment
KEY = (ROOT / "ui" / "EndpointKey.js").read_text()


def test_trust_is_saved_only_from_the_button_in_the_confirm():
    assert SETUP.count('page.write("level", "trusted")') == 1
    assert 'if (v === "trusted") { page.trustPending = true; return }' in SETUP
    # Dropped when the program changes or the tab is left.
    assert "onProgramChanged: { customModel = false; trustPending = false }" in SETUP
    assert "onActiveChanged: if (!active) trustPending = false" in SETUP


def test_the_key_goes_on_stdin_and_never_on_a_command_line():
    assert 'p.command = ["agentvoice", "endpoint", "key", verb, url]' in KEY
    assert 'write(pending + "\\\\n")' in KEY
    assert "console." not in KEY and "console." not in EDITOR
    assert "password: true" in EDITOR


def test_a_key_being_saved_outlives_the_editor():
    """Setup is built again for each agent. A process made from the editor's
    own file stops answering with it, so the key was never written when
    another agent was picked at once: a .pragma library makes it, for the
    overlay to hold."""
    assert KEY.startswith(".pragma library")
    assert "keeper: page.s" in SETUP


def test_the_key_box_is_emptied_by_its_own_id():
    # `parent` inside a Connections is not the box: the key stayed in it.
    assert 'function onKeyClearedChanged() { keyField.text = "" }' in EDITOR


def test_a_key_typed_for_one_host_is_not_saved_for_another():
    changed = EDITOR[EDITOR.index("onUrlChanged: {"):]
    assert "hostOf(url) !== draftHost" in changed[:changed.index("refresh()")]


def test_what_an_endpoint_is_sent_is_said_beside_its_address():
    assert "addressNote:" in SETUP and "page.a.endpointHost" in SETUP
    assert "ed.addressNote" in EDITOR
