"""Gemini's application agent support table (E6g; G1 items 9, 11).

Every row is refused, each with its own reason, because no recorded turn
shows Gemini enforcing any of them: the adapter hands Gemini no guard of
Agent Voice's, and the guard (permission_hook.py) reads only Claude Code's
hook format. These tests hold that, show the person sees each reason through
E1a's check (appagents.program_refusal), and show the adapter itself starts
no process for an application agent while the table refuses a rule.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

import appagents
from adapters import gemini as gemini_mod
from adapters.gemini import Gemini
from test_app_running import approve, put, world  # noqa: F401

ROOT = Path(__file__).resolve().parent.parent
EXAMPLES = ROOT / "tests" / "fixtures" / "app-agents" / "v1"
#: Where a recorded turn for a row would live: <who>-<rule>.json.
FIXTURES = Path(__file__).resolve().parent / "fixtures" / "app-agents" / "gemini"
FP = "0123456789abcdef0123456789abcdef"
SIDE = {"person": "for you", "callers": "for other agents"}
ROWS = [(who, rule) for who, rules in appagents.RULES.items() for rule in rules]


def _example(name: str) -> dict:
    return json.loads((EXAMPLES / name / "manifest.json").read_text())


def _reason(who: str, rule: str) -> str:
    return Gemini.APP_SUPPORT[who][rule][len(appagents.REFUSED):].strip()


def _needs_everything() -> dict:
    """A manifest that needs every rule, for the person and for callers: it
    can change something (edit) and it has excluded paths."""
    m = _example("file-agent")
    m["model"] = {"program": "gemini"}
    m["level"] = "ask"
    assert m.get("excludedPaths") and "edit" in m["tools"]
    for who in appagents.RULES:
        assert appagents.needed_rules(m, who) == list(appagents.RULES[who])
    return m


# --- the table ------------------------------------------------------------------

def test_the_table_is_well_formed():
    assert appagents.table_problem(Gemini.APP_SUPPORT) == ""


def test_no_row_is_enforced_without_a_recorded_turn():
    """A row says "enforced" only where a recorded turn shows it (G1 item 11),
    replayed from a fixture beside this file. None is recorded for Gemini."""
    enforced = [(w, r) for w, r in ROWS if Gemini.APP_SUPPORT[w][r] == appagents.ENFORCED]
    for who, rule in enforced:
        assert (FIXTURES / f"{who}-{rule}.json").is_file(), (
            f"{rule} {SIDE[who]} says enforced with no recorded turn")
    assert enforced == []


def test_the_cli_refusing_the_sign_in_is_recorded_as_not_a_turn():
    """The error that makes every row unrecordable is kept, marked as not a
    turn, so nothing reads it as one (no row flips on it)."""
    got = json.loads((FIXTURES / "cli-refuses-account.json").read_text())
    assert got["turn"] is False
    assert "no longer supported for Gemini Code Assist for individuals" in got["error"]


@pytest.mark.parametrize("who,rule", ROWS)
def test_every_reason_says_no_turn_can_be_recorded(who, rule):
    assert Gemini.APP_SUPPORT[who][rule].endswith(gemini_mod.NO_TURN)
    assert "Code Assist for individuals" in gemini_mod.NO_TURN


@pytest.mark.parametrize("who,rule", ROWS)
def test_every_reason_is_its_own_and_is_shown_whole(who, rule):
    """Not the placeholder every row starts with, and short enough that
    backend_refusal, which shows at most 200 characters, never cuts it."""
    answer = Gemini.APP_SUPPORT[who][rule]
    assert answer != appagents.NOT_BUILT
    assert answer.startswith(appagents.REFUSED)
    assert 0 < len(_reason(who, rule)) <= 200


#: A phrase only each rule's reason may hold, chosen from what the rule is
#: about, not copied from the table (fix round 1): two rows given the same
#: text fail.
SAYS = {
    "level": "approval modes",
    "tools": "tool list",
    "fullGuard": "permission hook",
    "excludedPaths": "links",
    "callerLimit": "caller word",
    "declaredChanges": "declared changes",
    "noCrewOut": "crew server",
}


@pytest.mark.parametrize("who,rule", ROWS)
def test_each_reason_says_its_own_rule_and_no_other(who, rule):
    assert set(SAYS) == set(appagents.RULES["callers"])
    reason = _reason(who, rule)
    assert SAYS[rule] in reason
    for other, phrase in SAYS.items():
        if other != rule:
            assert phrase not in reason, (rule, other)


# --- a manifest on Gemini is refused, naming the rule (E1a's check) --------------

@pytest.mark.parametrize("example", ["file-agent", "web-agent", "visualizer"])
@pytest.mark.parametrize("who", ["person", "callers"])
def test_each_example_is_refused_on_gemini_naming_the_rule(example, who):
    m = _example(example)
    why = appagents.program_refusal(m, "gemini", who, level="ask")
    first = appagents.needed_rules(m, who)[0]
    assert why == f"gemini cannot enforce {first} {SIDE[who]}: {_reason(who, first)}"


@pytest.mark.parametrize("who,rule", ROWS)
def test_each_refused_row_is_named_when_it_is_the_one_missing(monkeypatch, who, rule):
    """With every other row enforced, a manifest needing everything is
    refused for exactly this rule, with Gemini's own reason: what the person
    reads on the tab for each row."""
    table = copy.deepcopy(Gemini.APP_SUPPORT)
    reason = _reason(who, rule)
    for w, r in ROWS:
        table[w][r] = appagents.ENFORCED
    table[who][rule] = appagents.REFUSED + reason
    monkeypatch.setattr(Gemini, "APP_SUPPORT", table)
    m = _needs_everything()
    assert appagents.program_refusal(m, "gemini", who, level="ask") == (
        f"gemini cannot enforce {rule} {SIDE[who]}: {reason}")
    # The two maps are separate (G1 item 11): the other side, whole, serves.
    other = "callers" if who == "person" else "person"
    assert appagents.program_refusal(m, "gemini", other, level="ask") == ""


def test_gemini_has_no_edits_level_even_with_every_row_enforced(monkeypatch):
    table = copy.deepcopy(Gemini.APP_SUPPORT)
    for w, r in ROWS:
        table[w][r] = appagents.ENFORCED
    monkeypatch.setattr(Gemini, "APP_SUPPORT", table)
    m = _needs_everything()
    assert appagents.program_refusal(m, "gemini", "person", level="ask") == ""
    why = appagents.program_refusal(m, "gemini", "person", level="edits")
    assert why.startswith("gemini cannot enforce level for you") and "edits" in why


# --- the adapter starts nothing for an application agent ------------------------

@pytest.fixture
def no_popen(monkeypatch):
    """subprocess.Popen in the adapter, recording each call and starting
    nothing (an OSError, which send() reports as "could not start")."""
    calls = []

    def popen(argv, **kw):
        calls.append(argv)
        raise OSError("no process in this test")

    monkeypatch.setattr(gemini_mod.subprocess, "Popen", popen)
    return calls


def _send(tmp_path, caller, fingerprint, named=""):
    g = Gemini(cwd=str(tmp_path), named=named)
    g.caller, g.app_fingerprint = caller, fingerprint
    return list(g.send("hello"))


@pytest.mark.parametrize("caller,fingerprint,who", [
    ("=person", FP, "person"),
    ("main", FP, "callers"),
    ("theo", FP, "callers"),
    ("", FP, "callers"),          # a fingerprint with no caller is still one
    ("=person", "", "person"),    # a caller with no fingerprint is still one
    (None, "", "callers"),        # not a string: not read as "no caller"
])
def test_send_starts_no_process_for_an_application_agent(tmp_path, no_popen, caller,
                                                         fingerprint, who):
    chunks = _send(tmp_path, caller, fingerprint)
    assert no_popen == []
    assert len(chunks) == 1 and not chunks[0].text and not chunks[0].done
    first = appagents.RULES[who][0]
    assert chunks[0].error == (f"Agent Voice did not start it: gemini cannot enforce "
                               f"{first} {SIDE[who]}: {_reason(who, first)}")


def test_send_still_starts_a_voice_agent(tmp_path, no_popen):
    """A plain Gemini, its markers never touched, is a voice agent and runs
    as before (fix round 1: a default that turned into an application agent
    would refuse every voice turn)."""
    g = Gemini(cwd=str(tmp_path))
    chunks = list(g.send("hello"))
    assert len(no_popen) == 1 and no_popen[0][:2] == ["gemini", "-p"]
    assert [c.error for c in chunks] == ["could not start gemini: no process in this test"]


def test_a_resumed_turn_of_an_application_agent_starts_nothing(tmp_path, no_popen):
    """A session id does not take a turn past the refusal."""
    g = Gemini(cwd=str(tmp_path))
    g.caller = "main"
    chunks = list(g.send("hello", session_id="saved"))
    assert no_popen == []
    assert len(chunks) == 1 and chunks[0].error.startswith("Agent Voice did not start it: ")


def test_the_chat_naming_side_turn_still_starts(tmp_path, no_popen, monkeypatch):
    """The daemon's other way into send(): chat_names.make_side builds a
    throwaway Gemini through adapters.load (named "", no caller, no
    fingerprint) and wake_listen._name_one sends on it. That turn runs as
    before. The thread that calls it is wake_listen's, not tested here."""
    import adapters
    import chat_names
    monkeypatch.setattr(Gemini, "available", lambda self: True)
    side = chat_names.make_side(adapters.load, Gemini(cwd=str(tmp_path)), None)
    assert isinstance(side, Gemini)
    chunks = list(side.send("name this chat", None))
    assert len(no_popen) == 1
    assert [c.error for c in chunks] == ["could not start gemini: no process in this test"]


# --- fix round 1: a launch that lost both words, and markers that raise ----------

ALL = {who: {rule: appagents.ENFORCED for rule in rules}
       for who, rules in appagents.RULES.items()}


@pytest.fixture
def gemini_world(world, no_popen):  # noqa: F811
    """test_app_running's world with the web agent approved on Gemini, and
    every Popen recorded rather than run (no_popen comes after world's)."""
    put(world)
    world.agent = approve(world, program="gemini")
    world.started = no_popen
    return world


def test_a_launch_that_lost_both_words_is_refused(gemini_world, tmp_path):
    """G1 item 9: an id an application agent claims is one, whatever the
    words say. Mutation: drop `_claimed()` and Gemini is started."""
    g = Gemini(cwd=str(tmp_path), named="web-agent")
    assert g.caller == "" and g.app_fingerprint == ""
    chunks = list(g.send("hello"))
    assert gemini_world.started == []
    assert len(chunks) == 1 and chunks[0].error.startswith("Agent Voice did not start it: ")


def test_a_claimed_id_with_no_words_is_refused_even_by_a_whole_table(gemini_world, tmp_path,
                                                                    monkeypatch):
    """The table decides for a well-formed launch; a launch with no caller or
    no fingerprint is malformed and starts nothing whatever the table says."""
    monkeypatch.setattr(Gemini, "APP_SUPPORT", ALL)
    for caller, fp in (("", ""), ("=person", ""), ("", gemini_world.agent.fingerprint),
                       ("not an id!", gemini_world.agent.fingerprint), ("main", "short")):
        g = Gemini(cwd=str(tmp_path), named="web-agent")
        g.caller, g.app_fingerprint = caller, fp
        chunks = list(g.send("hello"))
        assert gemini_world.started == [], (caller, fp)
        assert len(chunks) == 1 and chunks[0].error, (caller, fp)


def test_a_whole_table_lets_a_well_formed_launch_start(gemini_world, tmp_path, monkeypatch):
    """The control: with every rule enforced the same agent, given both
    words, gets as far as starting Gemini, so the refusals above are the
    check's, not a broken world's (the manager: the table decides)."""
    monkeypatch.setattr(Gemini, "APP_SUPPORT", ALL)
    g = Gemini(cwd=str(tmp_path), named="web-agent")
    g.caller, g.app_fingerprint = "=person", gemini_world.agent.fingerprint
    chunks = list(g.send("hello"))
    assert len(gemini_world.started) == 1, [c.error for c in chunks]


def test_a_voice_agent_whose_id_is_not_claimed_runs(gemini_world, tmp_path):
    g = Gemini(cwd=str(tmp_path), named="otto")
    chunks = list(g.send("hello"))
    assert len(gemini_world.started) == 1
    assert [c.error for c in chunks] == ["could not start gemini: no process in this test"]


def test_a_lookup_that_fails_refuses(gemini_world, tmp_path, monkeypatch):
    import runtime

    def broken(self, agent_id):
        raise OSError("cannot look")

    monkeypatch.setattr(runtime.Config, "app_claimed", broken)
    g = Gemini(cwd=str(tmp_path), named="otto")
    chunks = list(g.send("hello"))
    assert gemini_world.started == []
    assert len(chunks) == 1 and chunks[0].error.startswith("Agent Voice did not start it: ")


@pytest.mark.parametrize("named", [None, 7])
def test_a_named_id_that_is_not_a_string_refuses(tmp_path, no_popen, named):
    g = Gemini(cwd=str(tmp_path))
    g.named = named
    chunks = list(g.send("hello"))
    assert no_popen == [] and len(chunks) == 1 and chunks[0].error


class _Raising(Gemini):
    @property
    def app_fingerprint(self):
        raise RuntimeError("marker cannot be read")

    @app_fingerprint.setter
    def app_fingerprint(self, value):
        pass


def test_a_marker_that_raises_refuses_with_one_error(tmp_path, no_popen):
    """Every read of a marker is inside the check, so one that raises is a
    refusal, not an exception out of send()."""
    g = _Raising(cwd=str(tmp_path))
    g.caller = "main"
    chunks = list(g.send("hello"))
    assert no_popen == []
    assert len(chunks) == 1 and chunks[0].error == (
        "Agent Voice did not start it: whether gemini may run an application agent could not "
        "be checked (RuntimeError)")


def test_send_asks_for_every_rule_not_only_the_first(tmp_path, no_popen, monkeypatch):
    """The adapter never sees the manifest, so one refused row of its side
    refuses, even one only some manifests need (excludedPaths)."""
    table = copy.deepcopy(Gemini.APP_SUPPORT)
    for w, r in ROWS:
        table[w][r] = appagents.ENFORCED
    table["person"]["excludedPaths"] = "refused: still not built"
    monkeypatch.setattr(Gemini, "APP_SUPPORT", table)
    chunks = _send(tmp_path, "=person", FP)
    assert no_popen == []
    assert chunks[0].error == ("Agent Voice did not start it: gemini cannot enforce "
                               "excludedPaths for you: still not built")
    # The other side's table is whole, so a caller's launch would go on to
    # start (and here meet the fake Popen).
    _send(tmp_path, "main", FP, named="web-agent")
    assert len(no_popen) == 1


def test_a_malformed_table_refuses_at_send(tmp_path, no_popen, monkeypatch):
    monkeypatch.setattr(Gemini, "APP_SUPPORT", {"person": {}})
    chunks = _send(tmp_path, "=person", FP)
    assert no_popen == [] and "support table" in chunks[0].error


def test_a_check_that_breaks_refuses_at_send(tmp_path, no_popen, monkeypatch):
    def broken(_table):
        raise RuntimeError("boom")

    monkeypatch.setattr(appagents, "table_problem", broken)
    chunks = _send(tmp_path, "main", FP)
    assert no_popen == []
    assert chunks[0].error == ("Agent Voice did not start it: whether gemini may run an "
                               "application agent could not be checked (RuntimeError)")
