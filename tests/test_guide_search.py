"""The Guide's own search (guide_search.py): a fixed list of Agent Voice's own
files, words only, everything capped, and always an answer in a sentence."""
from __future__ import annotations

import json
import os
import shutil
import sys
import threading
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "daemon"))

import guide  # noqa: E402
import guide_points  # noqa: E402
import guide_search  # noqa: E402
import tour_mcp  # noqa: E402

SENTENCES = {guide_search.NOTHING, guide_search.NO_WORDS, guide_search.FAILED}
#: The product's own limit, for the test of it.
TIME_S = guide_search.TIME_S


@pytest.fixture(autouse=True)
def _no_clock(monkeypatch):
    """What a search finds does not depend on how busy the machine is. The
    limit itself is tested with a clock of its own (test_the_time_is_capped)."""
    monkeypatch.setattr(guide_search, "TIME_S", float("inf"))


@pytest.fixture
def root(tmp_path):
    """A checkout with a README and a guide of one's own words."""
    base = tmp_path / "checkout"
    (base / "docs" / "app-agents").mkdir(parents=True)
    (base / "README.md").write_text(
        "# Top\n\n## Pears\n\nA pear tree grows quite slowly in clay.\n")
    (base / "docs/app-agents/running.md").write_text(
        "# Recipe\n\n## Plums\n\nA plum tart wants an oven first.\n")
    return base


# --- what it reads ------------------------------------------------------------------

def test_the_files_are_the_decided_ones_and_ours():
    """Adding one is a change to this line. Never anything of the person's."""
    assert guide_search.GUIDE_FILES == ("README.md", "docs/app-agents/running.md", "manifest.json")
    for name in guide_search.GUIDE_FILES:
        assert guide_search._read(ROOT, name), name


def test_it_opens_the_listed_files_and_nothing_else(monkeypatch):
    """Path.read_text is patched for the whole process, so a thread an earlier
    test left running would be counted too: those already here are not. One
    the search started would be."""
    seen = []
    real = Path.read_text
    others = set(threading.enumerate()) - {threading.current_thread()}

    def read_text(self, *a, **k):
        if threading.current_thread() not in others:
            seen.append(self)
        return real(self, *a, **k)
    monkeypatch.setattr(Path, "read_text", read_text)
    got = guide_search.search("mute microphone call")
    assert "README.md" in got, got
    ours = {ROOT / n for n in guide_search.GUIDE_FILES}
    # The settings are matched to what the Guide may light (guide_points).
    assert ours <= set(seen) <= ours | {guide_points.STEPS_JS, guide_points.INDEX_JS}


@pytest.mark.parametrize("words", [
    "/etc/passwd", "../../../etc/passwd root", "~/.config/omarchy/shell.json", "secret.txt",
    "*.txt", "#", "**/*", "zebra.*", "(z|q)ebra", "[z]ebra", "file:///secret.txt zebra",
])
def test_a_path_a_glob_or_a_pattern_is_only_words(root, words):
    """The secret beside the listed files is never reached, however it is
    asked for."""
    (root / "secret.txt").write_text("## Secret\n\nThe zebra password root is hunter two.\n")
    got = guide_search.search(words, root)
    assert "hunter" not in got and got in SENTENCES


def test_a_listed_file_that_is_a_link_is_left_out(root, tmp_path):
    outside = tmp_path / "outside.md"
    outside.write_text("## Mine\n\nThe zebra password is hunter two.\n")
    (root / "README.md").unlink()
    (root / "README.md").symlink_to(outside)
    assert guide_search.search("zebra password", root) == guide_search.NOTHING
    # The others are still searched.
    assert "oven" in guide_search.search("plum tart", root)


def test_a_file_reached_through_a_linked_folder_is_left_out(root, tmp_path):
    shutil.move(root / "docs", tmp_path / "elsewhere")
    (root / "docs").symlink_to(tmp_path / "elsewhere")
    assert guide_search.search("plum tart", root) == guide_search.NOTHING


def test_a_missing_unreadable_or_odd_file_is_left_out(root):
    readme = root / "README.md"
    readme.unlink()
    assert "oven" in guide_search.search("plum tart", root)
    readme.write_bytes(b"\xff\xfe plum \x00\x80")
    assert "oven" in guide_search.search("plum tart", root)
    readme.unlink()
    os.mkfifo(readme)                   # reading it would never come back
    assert "oven" in guide_search.search("plum tart", root)
    (root / "manifest.json").write_text("{not json")
    assert "oven" in guide_search.search("plum tart", root)


def test_a_file_too_large_is_left_out(root, monkeypatch):
    monkeypatch.setattr(guide_search, "FILE_MAX", 20)
    assert guide_search.search("pear tree", root) == guide_search.NOTHING


# --- the caps ---------------------------------------------------------------------------

def test_the_words_the_passages_and_the_text_are_capped(root):
    many = " ".join(f"word{n}" for n in range(500))
    assert len(guide_search.asked_for(many)) == guide_search.WORDS_MAX
    # Past the characters it looks at, a word is not seen at all.
    assert guide_search.asked_for(" " * guide_search.TEXT_MAX + "pear") == []
    (root / "README.md").write_text(
        "## Pears\n\n" + "\n\n".join("pear " * 400 for _ in range(50)))
    got = guide_search.search("pear", root)
    assert 1 <= got.count("README.md, ") <= guide_search.RESULTS_MAX
    assert len(got) <= guide_search.TOTAL_MAX
    assert max(len(x) for x in got.split("\n")) <= guide_search.PASSAGE_MAX


def test_no_more_than_the_results_allowed(root):
    (root / "README.md").write_text(
        "## Pears\n\n" + "\n\n".join(f"A pear is number {n} here." for n in range(50)))
    assert guide_search.search("pear", root).count("README.md, ") == guide_search.RESULTS_MAX


def test_the_time_is_capped(root, monkeypatch):
    monkeypatch.setattr(guide_search, "TIME_S", TIME_S)
    ticks = iter(range(0, 10_000, 5))
    assert guide_search.search("pear tree", root, clock=lambda: next(ticks)) == guide_search.FAILED


# --- it answers in a sentence -----------------------------------------------------------

@pytest.mark.parametrize("words", [None, 7, ["pear"], {"a": 1}, "", "   ", "?!", "how do I",
                                   "\x00\x1b", "\ud800"])
def test_no_usable_words_is_a_sentence(words):
    assert guide_search.search(words) == guide_search.NO_WORDS


def test_any_failure_is_a_sentence_with_nothing_of_the_error(monkeypatch):
    def boom(root):
        raise RuntimeError("/home/somebody/private")
    monkeypatch.setattr(guide_search, "passages", boom)
    assert guide_search.search("pear") == guide_search.FAILED
    r = tour_mcp.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {
        "name": "guide_search", "arguments": {"words": "pear"}}})
    assert r["result"] == {"content": [{"type": "text", "text": guide_search.FAILED}]}


def test_the_tool_takes_words_and_nothing_else():
    spec = next(t for t in tour_mcp.TOOLS if t["name"] == "guide_search")["inputSchema"]
    assert list(spec["properties"]) == ["words"] and spec["required"] == ["words"]
    for extra in ("path", "glob", "pattern", "file"):
        with pytest.raises(tour_mcp.ToolError):
            tour_mcp.call("guide_search", {"words": "mute", extra: "x"})
    assert tour_mcp.call("guide_search", {}) == guide_search.NO_WORDS


def test_it_is_answered_here_with_no_call_to_the_daemon(monkeypatch):
    import collab
    monkeypatch.setattr(collab, "send_call", lambda *a: pytest.fail("it called the daemon"))
    assert "Mute" in tour_mcp.call("guide_search", {"words": "mute microphone call"})


# --- it finds the answers ---------------------------------------------------------------

#: The words the Guide itself chose in real turns on Claude Haiku, 2026-12-27
#: (bench/record_guide_turn.py claude --ask), and what its answer rested on.
ASKED = [
    ("uninstall remove leftover files", "Remove Agent Voice"),
    ("uninstall remove leftover files", "a trained verifier"),
    ("log what I say privacy", "Nothing you said goes to the system log"),
    ("interrupt speakers talking over reply", "setting:bargeIn"),
    ("make application agent", "give one of your agents the skill"),
    ("memory use idle resources", "About 600MB of memory"),
]


@pytest.mark.parametrize("words, fact", ASKED)
def test_the_words_the_guide_chose_find_the_answer(words, fact):
    assert fact in guide_search.search(words)


def test_what_the_guides_do_not_say_finds_nothing():
    assert guide_search.search("languages spanish speech recognition") == guide_search.NOTHING


def test_a_setting_is_offered_only_when_the_guide_can_light_it(root, monkeypatch):
    schema = [{"key": k, "label": k, "description": f"The zebra setting called {k}."}
              for k in ("voice", "madeUpKey")]
    (root / "manifest.json").write_text(json.dumps({"barWidget": {"schema": schema}}))
    got = guide_search.search("zebra", root)
    assert "setting:voice" in got and "madeUpKey" not in got


def test_two_commands_are_not_run_together(root):
    (root / "README.md").write_text("## Pears\n\n```bash\npick the pear\neat the pear now\n```\n")
    assert "pick the pear\neat the pear now" in guide_search.search("pear", root)


def test_the_guide_is_told_to_use_it():
    text = guide.instructions("Claude", "hey claude", "Claude Code")
    assert "call guide_search" in text and "never guess" in text
    assert "Glob" not in text and "Grep" not in text


# --- the installed copy ------------------------------------------------------------------

def test_an_install_carries_every_file_it_searches(tmp_path):
    """The installed daemon runs from a copy of a few folders, not the
    checkout: a guide left behind there would be a search that finds
    nothing. The installer's own copy step, run for real."""
    from test_uninstall import _install_tree, _run_section
    from test_voice_samples import _plugin
    app = _install_tree(tmp_path)
    plugin = _plugin(tmp_path, with_samples=False)
    for name in guide_search.GUIDE_FILES:
        (plugin / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / name, plugin / name)
    done = _run_section(plugin, app)
    assert done.returncode == 0, done.stderr
    for name in guide_search.GUIDE_FILES:
        assert (app / name).read_bytes() == (ROOT / name).read_bytes(), name
        assert guide_search._read(app, name), name
