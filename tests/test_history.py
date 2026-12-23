"""The session's conversation, kept for reading back, and a readout that fits it.

Asked for from use: "there isn't a place to see the full chat easily, and if a
response or prompt is too long the popup is too small". Three things answer
it -- a record of the session, a page to read it on, and a HUD that grows to
fit -- and this file holds each of them to what it promises, including the
privacy promise: memory only, the owner only, gone at logout, and off means
deleted.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import stat
import subprocess
from pathlib import Path

import pytest

import runtime
from adapters.base import Chunk
from runtime import HISTORY_MAX, REPLY_MAX, History

ROOT = Path(__file__).resolve().parent.parent


def _code(path: Path) -> str:
    """QML without its comments, so prose cannot satisfy an assertion."""
    out = []
    for line in path.read_text().splitlines():
        if line.strip().startswith("//"):
            continue
        out.append(line.split("//", 1)[0] if "//" in line and "://" not in line
                   else line)
    return "\n".join(out)


# --- the record -----------------------------------------------------------------

def test_it_lives_beside_the_state_file_in_the_runtime_directory():
    """tmpfs, gone at logout. Never the journal and never the disk."""
    assert History().path.parent == runtime.RUNTIME_DIR
    assert History().path.name == "history.jsonl"


def test_only_the_owner_can_read_it(tmp_path):
    h = History(tmp_path / "history.jsonl")
    h.append({"transcript": "my pin is 4421"})
    assert stat.S_IMODE(h.path.stat().st_mode) == 0o600


def test_a_loose_file_is_tightened_on_the_next_turn(tmp_path):
    path = tmp_path / "history.jsonl"
    path.write_text("")
    path.chmod(0o644)
    History(path).append({"transcript": "x"})
    assert stat.S_IMODE(path.stat().st_mode) == 0o600


def test_turns_are_appended_one_per_line(tmp_path):
    h = History(tmp_path / "history.jsonl")
    h.append({"transcript": "one"})
    h.append({"transcript": "two"})
    rows = [json.loads(l) for l in h.path.read_text().splitlines()]
    assert [r["transcript"] for r in rows] == ["one", "two"]


def test_it_keeps_the_most_recent_turns_and_no_more(tmp_path):
    h = History(tmp_path / "history.jsonl")
    for i in range(HISTORY_MAX + 5):
        h.append({"n": i})
    rows = [json.loads(l) for l in h.path.read_text().splitlines()]
    assert len(rows) == HISTORY_MAX
    assert rows[0]["n"] == 5 and rows[-1]["n"] == HISTORY_MAX + 4
    assert stat.S_IMODE(h.path.stat().st_mode) == 0o600, "the rewrite loosened it"


def test_a_failure_to_write_never_costs_the_turn(tmp_path):
    blocked = tmp_path / "not-a-dir"
    blocked.write_text("")
    History(blocked / "history.jsonl").append({"transcript": "x"})   # no raise


def test_clear_is_idempotent(tmp_path):
    h = History(tmp_path / "history.jsonl")
    h.clear()
    h.append({"transcript": "x"})
    h.clear()
    assert not h.path.exists()


# --- what a turn records ------------------------------------------------------------

class Agent:
    name = "claude"

    def __init__(self, *chunks):
        self.chunks = chunks

    def send(self, text, session_id=None):
        yield from self.chunks

    def cancel(self):
        pass


@pytest.fixture
def recorded(daemon, tmp_path):
    daemon.history = History(tmp_path / "history.jsonl")
    daemon.cfg._values["keepHistory"] = True

    def rows():
        if not daemon.history.path.exists():
            return []
        return [json.loads(l) for l in daemon.history.path.read_text().splitlines()]

    return daemon, rows


def test_a_turn_records_what_was_heard_and_what_was_said(recorded):
    daemon, rows = recorded
    daemon.agent = Agent(Chunk(session_id="s1"), Chunk(text="It is ten past four."))
    daemon.answer("what time is it", {"transcript": "what time is it"})
    [row] = rows()
    assert row["transcript"] == "what time is it"
    assert row["reply"] == "It is ten past four."
    assert row["agent"] == "claude" and row["new"] is True
    assert row["error"] == "" and row["stopped"] is False


def test_a_following_turn_is_part_of_the_same_conversation(recorded):
    daemon, rows = recorded
    daemon.session_id = "s1"
    daemon.agent = Agent(Chunk(text="Yes."))
    daemon.answer("and tomorrow", {"transcript": "x"})
    assert rows()[0]["new"] is False


def test_a_failed_turn_records_why_and_never_the_message(recorded):
    daemon, rows = recorded
    daemon.agent = Agent(Chunk(error="You've hit your limit · resets 7pm "
                                     "while answering: my pin is 4421"))
    daemon.answer("what is my pin", {"transcript": "x"})
    [row] = rows()
    assert row["error"] == "limit"
    assert "4421" not in json.dumps(row), "the error text reached the record"
    assert row["reply"].startswith("Claude has hit its usage limit")


def test_a_long_answer_is_kept_whole(recorded):
    """The readout cut replies at 400 characters, mid-sentence."""
    daemon, rows = recorded
    long = " ".join(f"Sentence number {i} of a long answer." for i in range(40))
    daemon.agent = Agent(Chunk(text=long))
    last = {"transcript": "x"}
    daemon.answer("explain", last)
    assert len(long) > 400
    assert rows()[0]["reply"] == long
    assert last["reply"] == long[:REPLY_MAX], "and the readout gets all of it"


def test_off_records_nothing(recorded):
    daemon, rows = recorded
    daemon.cfg._values["keepHistory"] = False
    daemon.agent = Agent(Chunk(text="Hello."))
    daemon.answer("hi", {"transcript": "x"})
    assert rows() == []


def test_off_deletes_what_was_already_kept(recorded, monkeypatch):
    """Turning it off is saying the words should not be kept -- including the
    ones that already were."""
    daemon, rows = recorded
    daemon.history.append({"transcript": "earlier"})
    daemon.cfg._values["keepHistory"] = False
    for name in ("reconcile_agent", "reconcile_voice"):
        monkeypatch.setattr(daemon, name, lambda *a, **k: None)
    class Pipe:
        def reconcile_vocab(self):
            pass
    daemon.pipe = Pipe()
    monkeypatch.setattr(daemon.cfg, "reload", lambda: False)
    daemon.refresh()
    assert not daemon.history.path.exists()


def test_nothing_about_a_turn_goes_to_the_journal_because_of_this(recorded, capsys):
    daemon, _ = recorded
    daemon.agent = Agent(Chunk(text="The code is 4421."))
    daemon.answer("what is the code", {"transcript": "x"})
    assert "4421" not in capsys.readouterr().out


def test_the_setting_exists_in_all_three_places():
    manifest = json.loads((ROOT / "manifest.json").read_text())
    assert "keepHistory" in {k["key"] for k in manifest["barWidget"]["schema"]}
    assert manifest["barWidget"]["defaults"]["keepHistory"] is \
        runtime.DEFAULTS["keepHistory"]
    from qml_sources import overlay
    assert '"keepHistory"' in overlay()


# --- agentvoice history ------------------------------------------------------------

jq = pytest.mark.skipif(shutil.which("jq") is None,
                        reason="agentvoice history is jq, and jq is not here")


def _cli(rt: Path, *args):
    env = {**os.environ, "XDG_RUNTIME_DIR": str(rt)}
    return subprocess.run([str(ROOT / "bin" / "agentvoice"), "history", *args],
                          capture_output=True, text=True, env=env, timeout=20)


@jq
def test_the_terminal_listing_cannot_carry_escape_sequences(tmp_path):
    """A reply is model output; raw, it could repaint the terminal."""
    (tmp_path / "agentvoice").mkdir()
    (tmp_path / "agentvoice" / "history.jsonl").write_text(
        json.dumps({"at": 1, "agent": "claude", "transcript": "hi",
                    "reply": "ok\u001b]0;pwned\u0007 done", "new": True}) + "\n"
        + "this line is damaged\n"
        + json.dumps({"at": 2, "agent": "claude", "transcript": "again",
                      "reply": "", "error": "limit"}) + "\n")
    out = _cli(tmp_path)
    assert out.returncode == 0, out.stderr
    assert "\u001b" not in out.stdout and "\u0007" not in out.stdout
    assert "you: hi" in out.stdout and "you: again" in out.stdout, \
        "one damaged line took the rest of the listing with it"
    assert "[failed: limit]" in out.stdout


@jq
def test_clear_deletes_it(tmp_path):
    (tmp_path / "agentvoice").mkdir()
    path = tmp_path / "agentvoice" / "history.jsonl"
    path.write_text("{}\n")
    assert _cli(tmp_path, "clear").returncode == 0
    assert not path.exists()


# --- the screens ----------------------------------------------------------------------

HUD = _code(ROOT / "Hud.qml")
# The readout's body moved into its card in multi-agent M2: Hud.qml is the
# window and the column, ui/HudCard.qml the header, the lines and the texts.
CARD = _code(ROOT / "ui" / "HudCard.qml")
SETTINGS = _code(ROOT / "Settings.qml")
PANEL = _code(ROOT / "Panel.qml")


def test_no_qml_reads_a_colour_through_a_bare_color():
    """On Qt 6.12 a bare `Color` is QtQuick's own value-type helper, not the
    theme, so every colour read through it was undefined -- and the QML check
    had been failing on exactly this, 25 times, for a while. Omarchy's own
    files write Commons.Color."""
    files = [*ROOT.glob("*.qml"), *ROOT.glob("ui/*.qml"), *ROOT.glob("pages/*.qml"),
             *ROOT.glob("bench/preview/targets/*.qml")]
    assert len(files) > 5, "found almost no QML -- the glob is wrong, not the code clean"
    for qml in files:
        bare = re.findall(r"(?<![\w.])Color\.\w+", _code(qml))
        assert not bare, f"{qml.relative_to(ROOT)} reads the theme through a bare Color: {bare}"


def test_the_readout_no_longer_cuts_the_text_off():
    """In dynamic mode. Locked mode (phase M3) cuts on purpose, in
    ui/ReadoutLines, and the one-line header elides its status; neither is
    the transcript or the answer of a dynamic readout."""
    dynamic = CARD[CARD.index("ReadoutLines {"):]
    dynamic = dynamic[dynamic.index("\n      }") + 1:]
    assert "maximumLineCount" not in dynamic
    assert "ElideRight" not in dynamic
    # Before the fixed lines: the header's one line, and a stacked card's
    # folded parts (a mark's caption, a message folded to two lines, the
    # body line), each of which shows in full once the card is unfolded;
    # and (M5) the one-line "Say “Sora, stop”" hint, fixed words and a name.
    header = CARD[CARD.index("id: headerLabel"):CARD.index("id: rightSide")]
    assert header.count("maximumLineCount: 1") == 1
    assert CARD.count("maximumLineCount") == 5
    assert "maximumLineCount: card.expanded ? 1000 : 2" in CARD
    body = CARD[CARD.index("id: bodyLine"):CARD.index("ReadoutLines {")]
    assert "visible: card.stacked && !card.expanded" in body
    # The window's own lines are the floor row and "+N more": names, never
    # what was said or answered.
    assert HUD.count("maximumLineCount") == 2
    assert "hud.transcript" not in HUD[HUD.index("    id: stack\n"):]


def test_the_readout_scrolls_past_its_limit_and_follows_the_answer():
    assert "Flickable" in CARD
    assert re.search(r"implicitHeight:\s*Math\.min\(maxHeight", HUD), \
        "it must stop growing somewhere"
    assert re.search(r"implicitHeight:\s*Math\.min\(maxHeight", CARD)
    assert "following" in CARD and "contentY = contentHeight - height" in CARD


def test_the_readout_widens_to_fit_rather_than_staying_280():
    assert "TextMetrics" in HUD
    assert re.search(r"implicitWidth:\s*showSingle \? textWidth", HUD)


def test_hovering_holds_it_open_but_a_lock_still_does_not_wait():
    assert "HoverHandler" in CARD
    assert "readonly property alias hovered: hover.hovered" in CARD
    linger = HUD[HUD.index("id: linger"):]
    linger = linger[:linger.index("}")]
    assert "single.hovered" in linger, "the countdown ignores the pointer"
    # And a card's own linger, the same way.
    card_linger = HUD[HUD.index("id: lingerTimer"):]
    card_linger = card_linger[:card_linger.index("}")]
    assert "!row.hovered" in card_linger
    lock = HUD[HUD.index("onVStateChanged:"):]
    lock = lock[:lock.index("\n")]
    assert "hover" not in lock, "a hover must not hold it over the lock screen"


def test_a_click_on_the_readout_opens_the_conversation():
    assert "signal openConversation()" in HUD and "signal openConversation()" in CARD
    assert "card.openConversation()" in CARD
    # The one readout opens the conversation; a card (multi-agent M5) opens
    # its own agent's chat, through the widget's openAgentChat.
    assert HUD.count("hud.openConversation()") == 1, "the one readout"
    assert "card.stacked ? card.openAgentChat(card.agentId) : card.openConversation()" in CARD
    assert "onOpenAgentChat: function(agentId) { hud.openAgentChat(agentId) }" in HUD
    block = PANEL[PANEL.index("  Hud {"):]
    block = block[:block.index("\n  }") + 4]
    assert "onOpenConversation: conversation.running = true" in block
    summon = PANEL[PANEL.index("id: conversation"):]
    summon = summon[:summon.index("}")]
    # The Chats page since phase M18 (a "history" mode of the overlay before).
    assert '\\"page\\":\\"chats\\"' in summon


def test_the_conversation_page_reads_the_file_the_daemon_writes():
    assert '"/agentvoice/history.jsonl"' in SETTINGS
    assert 'p.mode === "history"' in SETTINGS


def test_the_conversation_page_closes_when_the_screen_locks():
    """The conversation, and the Overview's last exchange, are on a surface
    that draws over the lock screen, so they go. Since phase M7 a permission
    prompt goes too, as a no: it would show the command over the lock
    screen, and the daemon refuses an allow while locked anyway."""
    handler = SETTINGS[SETTINGS.index("onVStateChanged:"):]
    handler = handler[:handler.index("\n  }\n")]
    assert '"locked"' in handler and "close()" in handler
    assert 'mode === "permission"' in handler and "dismiss()" in handler
    # dismiss() on an unanswered card is a deny, never a hide alone.
    body = SETTINGS[SETTINGS.index("function dismiss()"):]
    body = body[:body.index("\n  }")]
    assert 'answer("deny")' in body


def _blocks(src: str, opener: str) -> list[str]:
    """Each `opener {...}` block, by brace depth."""
    out, at = [], 0
    while (at := src.find(opener, at)) >= 0:
        depth, end = 0, at
        for end in range(src.index("{", at), len(src)):
            depth += {"{": 1, "}": -1}.get(src[end], 0)
            if depth == 0:
                break
        out.append(src[at:end + 1])
        at = end
    return out


def test_what_was_said_is_selectable_and_never_rendered_as_markup():
    """One exchange is drawn by ui/ExchangeItem.qml, for this session's view
    and a saved chat alike (both in Chats.qml, the Chats page since M18), as
    two ui/ChatBubbles: that is where both halves are checked."""
    assert "id: historyPage" not in SETTINGS, "one conversation view, not two"
    # The saved chat's sits in a wrapper since the UI plan (Find in
    # conversation hides an exchange without leaving its room behind).
    chats = _code(ROOT / "Chats.qml")
    assert chats.count("delegate: ExchangeItem {") == 1
    assert chats.count("ExchangeItem {") == 2
    item = _code(ROOT / "ui/ExchangeItem.qml")
    bubbles = _blocks(item, "ChatBubble {")
    assert len(bubbles) == 2
    assert any("text: turn.heard" in b for b in bubbles)
    assert any("text: turn.answer" in b for b in bubbles)
    edits = _blocks(_code(ROOT / "ui/ChatBubble.qml"), "TextEdit {")
    assert len(edits) == 1
    for block in edits:
        assert "readOnly: true" in block and "selectByMouse: true" in block
        formats = re.findall(r"textFormat:\s*(\S+)", block)
        assert formats == ["TextEdit.PlainText"], \
            f"neither half of the conversation was written by us: {formats}"
    # Everything else ExchangeItem shows of it -- the thinking, an aside's
    # line, who failed -- is plain too.
    for block in _blocks(item, "Text {"):
        if re.search(r"text:[^\n]*turn\.(thinking|aside|who)", block):
            assert "textFormat: Text.PlainText" in block, block[:160]


def test_clearing_takes_two_presses():
    """A DangerButton since M1: the first press arms it, and clearing runs
    only from onConfirmed (tests/test_confirms.py holds that for every
    caller of clearSession)."""
    # On the Chats page's "This session" since phase M18.
    chats = _code(ROOT / "Chats.qml")
    [button] = [b for b in _blocks(chats, "DangerButton {") if 'text: "Clear"' in b]
    assert "onConfirmed: view.s.clearSession()" in button
    assert '["agentvoice", "history", "clear"]' in SETTINGS


def test_a_saved_chat_is_never_rendered_as_markup():
    """Titles come from what was said, names are any text, and a note can
    quote the CLI's error: every Text in the browser that shows one is
    plain."""
    src = _code(ROOT / "Chats.qml")
    risky = re.compile(r"text:[^\n]*(title|agentName|note|preview|\.c\b|chat\.)")
    shown = [b for b in _blocks(src, "Text {") if risky.search(b)]
    assert len(shown) >= 5
    for block in shown:
        assert "textFormat: Text.PlainText" in block, block[:200]


# --- a message is a receipt (multi-agent M4a, D9) ------------------------------------

def test_a_message_is_recorded_as_a_receipt_with_no_room_for_its_body(tmp_path):
    """"Juno left Sora a message", with the time. The method takes no text
    at all, so there is nothing to pass it by mistake: this file has no crew
    check, and the conversation view reads every line of it back."""
    import inspect
    h = History(tmp_path / "history.jsonl")
    h.receipt("Juno", "Sora", "juno")
    (row,) = [json.loads(line) for line in h.path.read_text().splitlines()]
    assert row["reply"] == "Juno left Sora a message" and row["transcript"] == ""
    assert row["receipt"] is True and row["agent"] == "Juno" and row["agent_id"] == "juno"
    assert row["at"] > 0
    assert list(inspect.signature(History.receipt).parameters) == [
        "self", "sender", "recipient", "sender_id"]


def test_the_view_keeps_the_receipt_flag_and_the_send_sheet_skips_it():
    """The row is drawn like any line of the session, and never offered as
    "the last exchange" to send to another agent."""
    settings = _code(ROOT / "Settings.qml")
    assert "receipt: e.receipt === true" in settings
    sheet = _code(ROOT / "ui" / "SendSheet.qml")
    body = sheet[sheet.index("function sessionBrief()"):]
    body = body[:body.index("return sheet.briefOf")]
    assert "if (r.receipt === true) continue" in body


def test_a_receipt_is_not_a_reply_or_an_exchange_and_draws_as_a_crew_line():
    """Review round 1 of M4a. A receipt row raises the row count, so nothing
    that means "an exchange" may read the row count: the page's count, its
    accessible name, and the pending "reply appears here" line all read
    `historyExchanges`, which only non-receipt rows raise. And the row draws
    as ExchangeItem's `note` (one dim line), never as a reply bubble from
    the sender. Seen drawn: bench/preview chats --arg session --state."""
    settings = _code(ROOT / "Settings.qml")
    sync = settings[settings.index("function syncHistory("):]
    sync = sync[:sync.index("FileView {")]
    assert "root.historyExchanges = 0" in sync
    assert "if (!row.receipt) root.historyExchanges++" in sync
    chats = _code(ROOT / "Chats.qml")
    assert "historyRows.count + (" not in chats and '"This session, " + view.s.historyRows' not in chats
    assert 'view.s.historyExchanges + (view.s.historyExchanges === 1 ? " exchange"' in chats
    assert '"This session, " + view.s.historyExchanges + " exchanges"' in chats
    assert "replyArrived(view.s.historyRows.count)" not in chats
    assert "function onHistoryExchangesChanged() { if (view.sessionOpen) " \
           "view.replyArrived(view.s.historyExchanges) }" in chats
    assert "view.pendingBase = view.savedChatOpen ? chatModel.count : view.s.historyExchanges" \
        in chats
    assert 'answer: receipt ? "" : reply' in chats and 'note: receipt ? reply : ""' in chats
    item = _code(ROOT / "ui" / "ExchangeItem.qml")
    assert 'property string note: ""' in item and 'visible: turn.note !== ""' in item


@jq
def test_a_receipt_is_not_printed_as_something_said(tmp_path):
    (tmp_path / "agentvoice").mkdir()
    runtime.History(tmp_path / "agentvoice" / "history.jsonl").receipt("Theo", "Sora", "")
    out = _cli(tmp_path).stdout
    assert "Theo left Sora a message" in out and "you:" not in out


def test_only_an_exchange_is_offered_to_send_on():
    """With receipts alone the view still says nothing was said, and Send
    never goes to a receipt's sender."""
    chats = (ROOT / "Chats.qml").read_text()
    speaker = chats[chats.index("function sessionSpeaker()"):][:600]
    assert "if (!rows.get(i).receipt)" in speaker
    assert "view.sessionOpen && view.s.historyExchanges === 0" in chats
    for name in ("SendButton {\n            visible:", "id: sessionSendAction"):
        assert "historyExchanges > 0" in chats[chats.index(name):][:160], name
