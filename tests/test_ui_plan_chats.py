"""Chats after the UI plan: a place to talk to agents, not only to read.

The behaviour is driven in the preview (bench/preview/targets/chats.qml:
ready, resumefail, sent, sendfail, menu, add, find, new, rail); these hold
the parts of the contract a refactor could quietly undo.
"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CHATS = (ROOT / "Chats.qml").read_text()


def _fn(text: str, name: str) -> str:
    body = text[text.index(f"function {name}("):]
    return body[:body.index("\n  }\n")]


def test_a_message_goes_into_the_chat_on_screen_with_its_words_on_stdin():
    send = _fn(CHATS, "send")
    assert '["agentvoice", "type", view.to, "--line", "--chat", view.chat.id]' in send
    # A new chat: that agent starts afresh, then the message starts it.
    assert '["agentvoice", "chats", "new", view.to]' in send
    # The words are written in onStarted, never put in a command.
    assert "view.pendingText" not in "".join(re.findall(r"command[^\n]*", CHATS))
    assert 'onStarted: { launched = true; if (pending !== "") { write(pending); pending = "" } }' in CHATS


def test_one_message_at_a_time_and_a_failure_keeps_the_draft():
    send = _fn(CHATS, "send")
    assert "sender.running" in send.split("\n")[2], "a second Send while one runs does nothing"
    button = CHATS[CHATS.index('objectName: "sendMessage"'):]
    assert 'enabled: view.sendBlocked === "" && view.sendState !== "sending"' in button[:600]
    assert "setDraft" not in _fn(CHATS, "sendFailed")
    assert 'composerField.setDraft("")' in _fn(CHATS, "sent")
    assert "press Send to try again" in _fn(CHATS, "sendFailed")


def test_a_draft_belongs_to_its_chat():
    opener = _fn(CHATS, "open")
    assert "kept[view.selected] = composerField.draft()" in opener
    assert 'composerField.setDraft(String(view.drafts[id] || ""))' in opener


def test_continue_says_ready_only_when_the_daemon_has_it():
    """Ready is read from the index the daemon writes, never assumed from
    the command having been sent; a refusal or a timeout is a failure with
    a way to try again."""
    watch = CHATS[CHATS.index("id: resumeWatch"):]
    watch = watch[:watch.index("\n  }\n")]
    assert "view.currentOf(view.resumeFor) === view.chat.id" in watch
    assert 'view.resumeState = "ready"' in watch and "composerField.focusDraft()" in watch
    assert "view.resumeFailed(" in watch
    assert '"Resuming…"' in CHATS and '"Try again"' in CHATS


def test_the_recipient_is_in_sight_and_only_someone_who_may_carry_it_on():
    assert 'label: "To"' in CHATS and "options: view.recipients" in CHATS
    rec = CHATS[CHATS.index("readonly property var recipients"):]
    rec = rec[:rec.index("\n  }\n")]
    assert "[view.ownerId].concat(view.continueAgents)" in rec


def test_share_and_handoff_moved_into_add_agent_with_their_rules():
    assert 'value: "Share with…"' not in CHATS
    assert 'value: "Stop sharing with…"' not in CHATS
    panel = CHATS[CHATS.index('objectName: "addAgentPanel"'):]
    panel = panel[:panel.index("// The chat actions")]
    assert 'view.run("share", [view.chat.id, modelData.value])' in panel
    assert "model: view.shareOptions" in panel
    assert 'view.run("unshare", [view.chat.id, modelData.value])' in panel
    assert "view.s.openSendSheet(view.lastSpeaker(), view.chat.id)" in panel


def test_one_menu_for_what_is_done_to_the_chat_with_delete_confirmed():
    menu = CHATS[CHATS.index('objectName: "chatActionsMenu"'):]
    menu = menu[:menu.index("// Adding someone") if "// Adding someone" in menu[:1] else len(menu)]
    for label in ('text: "Rename"', '"Pin to the top"', 'text: "Export as Markdown"'):
        assert label in menu, label
    delete = menu[menu.index("DangerButton {"):]
    assert 'question: "Really delete this chat?"' in delete
    assert 'onConfirmed: {\n            view.menuOpen = false\n            view.run("delete"' in delete


def test_the_two_searches_are_named_apart():
    assert '"Search all chats (agent:Theo after:7d)"' in CHATS
    assert 'placeholderText: "Find in this conversation"' in CHATS


def test_the_sidebar_folds_to_a_rail_and_comes_back():
    s = (ROOT / "Settings.qml").read_text()
    toggle = s[s.index('objectName: "sidebarToggle"'):]
    toggle = toggle[:toggle.index("onClicked")]
    assert '"» Expand sidebar"' in toggle and "accessibleName" in toggle
    assert "compact: root.navCompact" in s
    # Ctrl+F reaches a search box that is only in the full sidebar.
    ctrl_f = s[s.index("if (e.key === Qt.Key_F) {"):]
    assert ctrl_f.index("root.navCompact = false") < ctrl_f.index("settingsSearch.focusField()")
    # Folded, what went wrong is still reachable.
    assert 'objectName: "railProblem"' in s
