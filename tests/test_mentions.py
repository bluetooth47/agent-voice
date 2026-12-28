"""A path after an `@` in a prompt is read by the program itself, with no tool
call for the permission hook to judge (daemon/mentions.py). The recorded turns
are tests/fixtures/mentions/*.json, made by record.py beside them."""
from __future__ import annotations

import json
import re
from pathlib import Path

import chat_names
import collab
import mentions
import pytest
from adapters.claude_code import ClaudeCode

FIX = Path(__file__).parent / "fixtures" / "mentions"
CLAUDE = json.loads((FIX / "claude.json").read_text())
AGY = json.loads((FIX / "agy.json").read_text())
SWITCH = "CLAUDE_CODE_DISABLE_FILE_MENTIONS"
PATHS = ("@/home/x/private.txt", 'see @"/home/x/a b.txt"', "one\n@~/x", "\t@../x", "@./x", "@@/x",
         "(@/x", "sam@example.com @/x", "x@/etc/passwd", "@/x/ and @/y", "\u00a0@/x", "a.@/x")


def bare(text):
    """Every `@` that could start a path: not between two address characters,
    and not walled off on both sides."""
    return re.findall(r"(?<!\u2060)@(?![A-Za-z0-9])|(?<![A-Za-z0-9._+\u2060-])@|@(?=[/~\"])", text)


def test_the_recorded_turns_show_the_hole_and_both_ways_it_is_shut():
    turns = CLAUDE["turns"]
    assert CLAUDE["cli_version"] == ClaudeCode.APP_RECORDED_CLI, "record them again"
    assert CLAUDE["hook_asked"] is False
    for form in ("start", "quoted", "space in it", "relative", "home", "folder", "warm", "resumed"):
        assert turns["nothing"][form] == "read", form
    for way in ("switch", "plain"):
        assert set(turns[way]) == set(turns["nothing"])
        assert {f: v for f, v in turns[way].items() if v != "not read"} == {}, way


def test_antigravity_reads_none_by_itself():
    assert {v for t in AGY["turns"].values() for v in t.values()} == {"not read"}


@pytest.mark.parametrize("text", PATHS)
def test_no_at_is_left_that_starts_a_path(text):
    got = mentions.plain(text)
    assert bare(text) and not bare(got), ascii(got)
    assert got.replace("\u2060", "") == text and mentions.plain(got) == got


def test_an_address_is_left_as_it_is():
    for text in ("write to sam.lee+x@example.com today", "nothing here", ""):
        assert mentions.plain(text) == text
    assert mentions.plain(None) == ""


@pytest.mark.parametrize("text", PATHS)
def test_another_agents_words_reach_no_prompt_with_one(text):
    """Mutation: take mentions.plain out of collab.fenced."""
    for prompt in (
            collab.question_prompt("Theo", "Sora", text, text),
            collab.fresh_task_prompt("Theo", "Sora", text, text, ["Theo"]),
            collab.answer_wrap("Sora", text, False),
            collab.deliveries_text([{"from": "theo", "text": text}],
                                   [{"from": "sora", "text": text, "cap": 4000}]),
            collab.deliveries_text([], [{"from": "sora", "state": "failed", "why": text}])):
        assert "@" in prompt and not bare(prompt), ascii(prompt)


def test_an_agents_name_is_no_way_in_either():
    """Mutation: return `out` as it is from any of the three."""
    name = "Bot @/etc/passwd"
    for prompt in (
            collab.question_prompt(name, name, "q", "c"),
            collab.fresh_task_prompt(name, name, "t", "b", [name, name]),
            collab.deliveries_text([{"from_label": name, "text": "m"}],
                                   [{"label": name, "text": "r", "cap": 4000}, {"label": name, "state": "withheld"},
                                    {"label": name, "state": "failed", "why": "w"}])):
        assert "@" in prompt and not bare(prompt), ascii(prompt)


def test_the_marks_are_told_once_and_only_where_there_are_some():
    """An agent copied them into code, and Python refuses them."""
    code = "@dataclass\nclass P: ..."
    assert mentions.NOTE in collab.fenced(code, 100) and not bare(mentions.NOTE)
    assert mentions.NOTE not in collab.fenced("sam@example.com", 100)
    once = mentions.noted(code)
    assert once.startswith(mentions.NOTE) and mentions.noted(once) == once
    assert mentions.noted("sam@example.com") == "sam@example.com"
    assert mentions.plain("a@\u2060b") == mentions.plain(mentions.plain("a@\u2060b")) == "a\u2060@\u2060b"


def test_an_application_agent_and_a_turn_with_no_tools_start_with_it_off(monkeypatch):
    """Mutation: take mentions.OFF out of ClaudeCode._popen_env."""
    monkeypatch.setenv(SWITCH, "0")             # never left to what is inherited
    app = ClaudeCode(named="file-agent")
    app.caller, app.app_fingerprint = "theo", "a" * 32
    assert app._popen_env()[SWITCH] == "1"
    app.caller = "=person"
    assert app._popen_env()[SWITCH] == "1"
    namer = ClaudeCode()
    namer.no_tools = True
    assert namer._popen_env()[SWITCH] == "1"
    side = ClaudeCode(named="sora")
    side.ephemeral = True               # another agent's question, and no more
    assert side._popen_env()[SWITCH] == "1"
    assert "@/x" in chat_names.prompt({"exchanges": [{"transcript": "@/x", "reply": "y"}]})


def test_what_the_person_types_to_an_ordinary_agent_is_not_changed(monkeypatch):
    voice = ClaudeCode(named="theo")
    assert voice._popen_env() is None           # as before


def test_a_replayed_chat_is_made_plain_and_the_persons_words_are_not():
    import ast
    import inspect

    import wake_listen
    tree = ast.parse(inspect.getsource(wake_listen))
    uses = [ast.unparse(n) for n in ast.walk(tree) if isinstance(n, ast.Assign)
            and "persona.replay +" in ast.unparse(n).replace("(persona.replay) +", "persona.replay +")]
    assert uses == ["prompt = mentions.noted(persona.replay) + text if persona.replay else text"]
