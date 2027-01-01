"""Chats after the UI plan: a place to talk to agents, not only to read.

The behaviour is driven in the preview (bench/preview/targets/chats.qml:
ready, resumefail, sent, sendfail, menu, add, find, new, rail, saving,
reveal, turnon); these hold the parts of the contract a refactor could
quietly undo.

The last part is the room the chat gets (2026-12-04): the page's title, its
intro line and the Saving and privacy card stood over the list and the
chat, and six rows of header over every open chat, which left about three
messages in sight. Nothing was removed to fix it; each thing has one place
that takes no room until it is used.
"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CHATS = (ROOT / "Chats.qml").read_text()
PAGE = (ROOT / "pages" / "ChatsPage.qml").read_text()


def _fn(text: str, name: str) -> str:
    body = text[text.index(f"function {name}("):]
    return body[:body.index("\n  }\n")]


def test_a_message_goes_into_the_chat_on_screen_with_its_words_on_stdin():
    send = _fn(CHATS, "send")
    # Every send carries an id, so a refusal restores only its own draft.
    assert 'var command = ["agentvoice", "type", view.to, "--line", "--id", id]' in send
    assert 'sender.queue([command.concat(["--chat", view.chat.id])])' in send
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
    assert '"Search chats"' in CHATS
    assert 'placeholderText: "Find in this conversation"' in CHATS
    # The filters the list's search understands are said under the pointer:
    # the placeholder that named them never had room to show them.
    box = CHATS[CHATS.index("id: searchBox"):]
    assert "agent:Theo, after:7d" in box[:600]
    field = (ROOT / "ui" / "SearchField.qml").read_text()
    assert "Tip { tipText: search.tooltip" in field and "Accessible.description: search.tooltip" in field


# --- room for the chat ------------------------------------------------------------

def test_nothing_stands_over_the_list_and_the_chat():
    """The browser is the page: no title block, no card above it."""
    assert "PageHeader {" not in PAGE and "Card {" not in PAGE
    body = PAGE[PAGE.index("\nColumn {\n  id: page"):]
    drawn = [ln for ln in body.splitlines() if ln.startswith("  ") and not ln.startswith("   ")
             and ln.rstrip().endswith("{") and ln.strip()[0].isupper()]
    # Two commands and a connection draw nothing; the rows are the pane's.
    assert drawn == ["  Process {", "  Connections {", "  Process {", "  Column {", "  Chats {"], drawn
    rows = PAGE[PAGE.index("  Column {\n    id: saving"):PAGE.index("  Chats {")]
    assert "visible: false" in rows[:120], "the page does not draw the rows itself"
    # The list's heading is the page's title there.
    head = CHATS[CHATS.index("// New chat beside the list it adds to"):CHATS.index('objectName: "newChat"')]
    assert ': "Chats"' in head and "Style.font.title" in head


def test_saving_and_privacy_is_one_line_under_the_list_and_opens_in_the_chats_place():
    for key in ("saveChats", "chatRetention", "chatSummaries", "keepHistory"):
        assert f'objectName: "set-{key}"' in PAGE, key
    assert 'objectName: "deleteAllChats"' in PAGE and "onConfirmed: page.deleteAllChats()" in PAGE
    assert "settingsPane: saving" in PAGE and "settingsLabel: page.savingStatus" in PAGE
    assert '"Saving on · " + page.retentionText' in PAGE and '"Saving off · nothing is kept"' in PAGE
    door = CHATS[CHATS.index('objectName: "savingDoor"'):]
    door = door[:door.index("\n  }\n")]
    assert 'visible: side.visible && view.settingsLabel !== ""' in door, "only where a page has settings"
    assert "text: view.settingsLabel" in door and "selected: view.settingsOpen" in door
    assert 'accessibleName: "Saving and privacy. " + view.settingsLabel' in door
    # The chat gives way to it, and comes back.
    assert "&& !view.settingsOpen" in CHATS[CHATS.index("    id: main\n"):][:200]
    assert "view.settingsOpen = false" in _fn(CHATS, "open"), "picking a chat closes it"
    assert "savingDoor.forceActiveFocus()" in _fn(CHATS, "closeSettings")
    pane = CHATS[CHATS.index('objectName: "savingPane"'):CHATS.index("// --- the open chat")]
    assert "Keys.onEscapePressed: view.closeSettings()" in pane
    assert pane.count("onClicked: view.closeSettings()") == 1


def test_settings_search_can_open_the_pane_on_its_way_to_a_setting():
    """Settings.qml's revealStep unfolds whatever has `expanded === false`
    and a flip() between a result's control and the page. The pane speaks
    that, and is as tall as its rows so the page can scroll to one."""
    pane = CHATS[CHATS.index('objectName: "savingPane"'):CHATS.index("// --- the open chat")]
    assert "readonly property bool expanded: view.settingsOpen" in pane
    assert "function flip() { view.settingsOpen = !view.settingsOpen }" in pane
    assert "Flickable" not in pane
    assert "height: Math.max(Style.space(420), settingsNeeded," in PAGE
    step = (ROOT / "Settings.qml").read_text()
    step = step[step.index("function revealStep()"):step.index("flashItem = shown")]
    assert 'a.expanded === false && typeof a.flip === "function"' in step
    index = (ROOT / "ui" / "SettingsIndex.js").read_text()
    for anchor in ("set-saveChats", "set-chatRetention", "set-chatSummaries", "set-keepHistory", "deleteAllChats"):
        assert f'"page": "chats", "anchor": "{anchor}"' in index, anchor


def test_a_setting_is_written_by_the_page_not_by_the_list():
    """Turn on saving is drawn in the list, which three pages show; the
    write is the Chats page's (tests/test_settings_pages.py's rule)."""
    assert "signal saveChatsWanted()" in CHATS
    button = CHATS[CHATS.index('objectName: "turnOnSaving"'):]
    button = button[:button.index("\n    }\n")]
    assert "onClicked: view.saveChatsWanted()" in button
    assert 'view.settingsLabel !== ""' in button and "!view.s.saveChats" in button
    assert 'onSaveChatsWanted: page.s.put("saveChats", true)' in PAGE
    assert 'put("saveChats"' not in CHATS


def test_an_open_chats_header_is_two_rows():
    head = CHATS[CHATS.index("      id: chatHead"):CHATS.index("// Adding someone, and what it does")]
    # The title on one line, with Find and the chat's menu as its buttons.
    title = head[head.index("id: titleText"):head.index("id: renameField")]
    assert "elide: Text.ElideRight" in title and "wrapMode" not in title
    assert "Tip { tipText: view.openTitle" in title, "a title cut short is whole under the pointer"
    for name, said in (("findToggle", 'tooltipText: "Find in this conversation"'),
                       ("chatActions", 'tooltipText: "Chat actions: rename, pin, export, find, pass, add an agent or delete"')):
        button = head[head.index(f'objectName: "{name}"'):]
        assert said in button[:400], name          # an icon alone still says what it is
    # Continue, who is in it and Add agent share the next row.
    row = head[head.index('objectName: "chatMembers"'):head.index("id: findBox")]
    assert row.index('objectName: "continueChat"') < row.index("model: view.members") < row.index('objectName: "addAgent"')
    assert 'Accessible.name: "Agents in this conversation"' in row
    # Find's box and Continue's outcome take a row only while there is one.
    find = head[head.index("id: findBox"):]
    assert "visible: view.findOpen" in find[:120]
    status = head[head.index('objectName: "resumeStatus"'):]
    assert 'visible: text !== ""' in status[:80]
    assert "view.findOpen = false" in _fn(CHATS, "open")


def test_the_summary_and_the_facts_head_the_conversation():
    """They scroll with it instead of standing over it."""
    thread = CHATS[CHATS.index("      id: chatList"):CHATS.index("// --- the composer")]
    header = thread[thread.index("header: Column {"):thread.index("delegate: Item {")]
    assert "text: view.openSummary" in header
    for fact in ('" · started "', "view.turnsOf(", '" · named by "', '" · in use now"', "went on in a terminal"):
        assert fact in header, fact
    head = CHATS[CHATS.index("      id: chatHead"):CHATS.index("// Adding someone, and what it does")]
    assert "view.openSummary" not in head and '" · started "' not in head


def test_whose_chats_are_listed_is_a_menu_beside_the_search_box():
    side = CHATS[CHATS.index("    id: side\n"):CHATS.index("// Saving and privacy: its state in one line")]
    picker = side[side.index('objectName: "chatFilter"'):]
    picker = picker[:picker.index("\n      }\n")]
    assert 'visible: view.scope === "all"' in picker
    assert '{ value: "all", label: "All chats" }' in picker and "view.filterChips.map" in picker
    assert "onCommitted: function(v) { view.agentFilter = v }" in picker
    assert "filters: view.filterChips" not in CHATS, "no rows of chips under the box"


def test_this_session_keeps_its_actions_beside_its_title():
    session = CHATS[CHATS.index("      id: sessionHead"):CHATS.index("// A new chat, before its first message")]
    assert 'question: "Clear this session\'s conversation?"' in session
    assert "onConfirmed: view.s.clearSession()" in session
    assert "view.s.openSendSheet(view.sessionSpeaker(), view.currentOf(view.sessionSpeaker()))" in session
    assert '"In memory only, gone at logout. Saved chats are kept separately."' in session
    assert "sessionFooter" not in CHATS


def test_both_conversations_keep_their_end_in_sight_when_their_room_changes():
    """Seen live on the first deploy of the roomier page: the overlay opens on
    This session, settles shorter, and the last two exchanges were under the
    composer. The saved chat's list already re-pinned on a height change."""
    for name in ("sessionList", "chatList"):
        body = CHATS[CHATS.index(f"      id: {name}\n"):]
        body = body[:body.index("delegate:")]
        assert f"onHeightChanged: if (following) Qt.callLater({name}.positionViewAtEnd)" in body, name
        assert f"onCountChanged: if (following) Qt.callLater({name}.positionViewAtEnd)" in body, name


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


def test_every_chat_action_is_in_its_menu():
    """The ⋯ menu holds everything that can be done to a saved chat -- what
    it held from M18 on (rename, pin, export, delete) and, since, the
    buttons over the thread too (find, pass, add an agent) -- and This
    session has a menu of its own (send, a new chat, saving and privacy,
    clear). More ways in, never fewer."""
    menu = CHATS[CHATS.index('objectName: "chatActionsMenu"'):]
    menu = menu[:menu.index("id: deleteButton") + 400]
    for said in ('text: "Rename"', 'view.chat.pinned === true ? "Unpin" : "Pin to the top"',
                 'text: "Export as Markdown"', 'text: "Find in this conversation"',
                 'text: "Pass to another agent…"', 'text: "Add an agent to this chat"',
                 'text: "Delete chat"'):
        assert said in menu, said
    session = CHATS[CHATS.index('objectName: "sessionActionsMenu"'):CHATS.index('objectName: "chatActionsMenu"')]
    for said in ('text: "Send to another agent…"', 'text: "Start a new chat"',
                 'text: "Saving and privacy…"', 'text: "Clear this session"'):
        assert said in session, said
    assert "onConfirmed: {" in session and "view.s.clearSession()" in session
    head = CHATS[CHATS.index("      id: sessionHead"):]
    head = head[:head.index('objectName: "sessionActions"') + 600]
    assert 'accessibleName: "Session actions"' in head and "view.sessionMenuOpen = !view.sessionMenuOpen" in head
    assert "view.sessionMenuOpen = false" in _fn(CHATS, "open")
