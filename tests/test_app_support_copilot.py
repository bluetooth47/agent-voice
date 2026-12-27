"""E6p: the application agent support table for Copilot (the `copilot`
template in adapters/cli_agent.py), and how a table on the shared CliAgent
applies per template (G1 item 11).

Copilot is not signed in where this was built, so no turn could run and
every row is refused with its reason. A row may say "enforced" only beside a
recorded turn in tests/fixtures/app-agents/<template>/<who>-<rule>.json;
the one fixture there today is help text (help-1.0.121.json), which is a
claim and flips nothing.

Every refusal is checked through E1a's functions (appagents.backend_refusal
with the instance the launch check is handed, program_refusal with the name
the tab and the roster use). Pure: no process, no CLI, no settings."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

import appagents
from adapters import cli_agent
from adapters.cli_agent import APP_TABLES, COPILOT_APP_SUPPORT, CliAgent, shared_table

ROOT = Path(__file__).resolve().parent.parent
EXAMPLES = ROOT / "tests" / "fixtures" / "app-agents" / "v1"
FIXTURES = ROOT / "tests" / "fixtures" / "app-agents"
ROWS = [(who, rule) for who, rules in appagents.RULES.items() for rule in rules]


def _example(name: str) -> dict:
    return json.loads((EXAMPLES / name / "manifest.json").read_text())


def _all_enforced() -> dict:
    return {who: {rule: appagents.ENFORCED for rule in rules}
            for who, rules in appagents.RULES.items()}


# --- the table -------------------------------------------------------------------

def test_the_rules_are_appagents_rules():
    """cli_agent holds its own copy of the rule names (an adapter imports
    nothing of the daemon's); this holds the two equal."""
    assert cli_agent._RULES == appagents.RULES


def test_the_copilot_table_is_well_formed():
    assert appagents.table_problem(COPILOT_APP_SUPPORT) == ""
    assert APP_TABLES == {"copilot": COPILOT_APP_SUPPORT}


@pytest.mark.parametrize("who,rule", ROWS)
def test_every_copilot_row_is_refused_with_its_own_reason(who, rule):
    """No turn could run, so nothing is enforced; and each reason is the
    real one, not the starting "not built yet", short enough that
    backend_refusal never cuts it (it keeps 200 characters), and says no
    turn was recorded. Mutation: set any row to "enforced" and its case
    fails."""
    answer = COPILOT_APP_SUPPORT[who][rule]
    assert answer.startswith(appagents.REFUSED), answer
    reason = answer[len(appagents.REFUSED):]
    assert answer != appagents.NOT_BUILT
    # With the longest template name shared_table could put in front.
    prefix = max(len(t) for t in cli_agent.TEMPLATES) + 2
    assert len(reason) + prefix <= 180, (rule, len(reason))
    assert reason.endswith(cli_agent._NO_TURN)
    assert not any(c in reason for c in "<>`") and reason.isprintable(), reason


@pytest.mark.parametrize("who", ["person", "callers"])
def test_each_rule_has_its_own_reason(who):
    """No two rules share a reason, so the person can tell them apart."""
    reasons = list(COPILOT_APP_SUPPORT[who].values())
    assert len(set(reasons)) == len(reasons)


def test_no_copilot_row_is_enforced_and_no_turn_is_recorded():
    """Copilot has no recorded turn, so no row may say "enforced", and its
    fixture folder holds help text only. This is deliberately the whole bar
    today: a later node that records a Copilot turn must replace it with a
    test that replays the turn (the tool request, the decision Agent Voice's
    guard gave it, and an assertion over the replayed record) for each row it
    flips; a fixture's own fields saying "turn" are not enough. Mutation:
    set any row to "enforced", or add any non-help file to the folder."""
    enforced = [f"{who}.{rule}" for who, row in COPILOT_APP_SUPPORT.items()
                for rule, v in row.items() if v == appagents.ENFORCED]
    assert enforced == []
    files = sorted(p.name for p in (FIXTURES / "copilot").iterdir())
    assert files == ["help-1.0.121.json"]
    assert set(APP_TABLES) == {"copilot"}, "a new template's table needs its own test"


def test_the_copilot_help_fixture_is_not_a_turn_and_backs_the_reasons():
    """What the reasons lean on is read off `copilot --help`, and says so.
    Each fact names rows that exist, and every row the reasons rest on CLI
    facts for has one."""
    rec = json.loads((FIXTURES / "copilot" / "help-1.0.121.json").read_text())
    assert rec["kind"] == "help" and rec["reachedModel"] is False
    assert rec["version"] in cli_agent.__doc__ + open(cli_agent.__file__).read()
    named = {r for fact in rec["facts"].values() for r in fact["rows"]}
    assert named <= set(appagents.RULES["callers"])
    assert {"level", "tools", "fullGuard", "excludedPaths", "callerLimit",
            "declaredChanges"} <= named


# --- refused through E1a's functions ---------------------------------------------

@pytest.mark.parametrize("example", ["web-agent", "file-agent", "visualizer"])
@pytest.mark.parametrize("who", ["person", "callers"])
def test_each_example_is_refused_on_copilot_naming_the_rule(example, who):
    """Both ways a manifest is checked: by the instance (the launch check's
    way, runtime.app_launch_check) and by program name (the tab's, the
    roster's). The first rule every manifest needs is `level`, so that is
    the one named, with Copilot's reason. Mutation: give the instance or
    the class an all-enforced table and the web agent (Trusted, a level
    Copilot lists) launches."""
    m = _example(example)
    want = (f"copilot cannot enforce level {appagents._WHO[who]}: "
            + COPILOT_APP_SUPPORT[who]["level"][len(appagents.REFUSED):])
    assert appagents.backend_refusal(m, CliAgent("copilot"), who, program="copilot") == want
    assert appagents.program_refusal(m, "copilot", who) == want


@pytest.mark.parametrize("who,rule", ROWS)
def test_each_refused_row_is_what_the_person_is_told(who, rule, monkeypatch):
    """With every other row enforced, each Copilot row on its own still
    refuses the file agent (which needs every rule), naming the rule and
    giving its reason whole. So no row's refusal is hidden behind another's.
    Mutation: set the row to "enforced" and the file agent gets as far as
    the level (refused for its "edits", which names no rule of this row)."""
    table = _all_enforced()
    table[who][rule] = COPILOT_APP_SUPPORT[who][rule]
    m = _example("file-agent")
    assert rule in appagents.needed_rules(m, who)
    inst = CliAgent("copilot")
    monkeypatch.setattr(inst, "APP_SUPPORT", table)
    monkeypatch.setattr(CliAgent, "APP_SUPPORT", table)
    want = (f"copilot cannot enforce {rule} {appagents._WHO[who]}: "
            + COPILOT_APP_SUPPORT[who][rule][len(appagents.REFUSED):])
    assert appagents.backend_refusal(m, inst, who, program="copilot") == want
    assert appagents.program_refusal(m, "copilot", who) == want


# --- one table per template ------------------------------------------------------

def test_an_instance_reads_its_own_templates_table():
    assert CliAgent("copilot").APP_SUPPORT is COPILOT_APP_SUPPORT


def test_a_template_with_no_table_is_refused_whole(monkeypatch):
    """A template added to TEMPLATES with no entry in APP_TABLES has no
    table: the launch check, handed its instance, refuses every manifest on
    it as having none, whatever Copilot's table says. Mutation: drop
    `self.APP_SUPPORT = APP_TABLES.get(agent)` from __init__ and the
    instance borrows the class's table, so the refusal names a rule (and
    with Copilot all enforced, it launches)."""
    monkeypatch.setitem(cli_agent.TEMPLATES, "newcli", ("newcli --yes", False))
    monkeypatch.setitem(APP_TABLES, "copilot", _all_enforced())
    monkeypatch.setattr(CliAgent, "APP_SUPPORT", shared_table(cli_agent.TEMPLATES, APP_TABLES))
    adapter = CliAgent("newcli")
    assert adapter.APP_SUPPORT is None
    for who in ("person", "callers"):
        why = appagents.backend_refusal(_example("web-agent"), adapter, who, program="newcli")
        assert why == "newcli has no support table, so it cannot run an application agent"
    # By name, the class's table refuses for the new template's sake too.
    why = appagents.program_refusal(_example("web-agent"), "copilot", "person")
    assert why.startswith("copilot cannot enforce level for you: newcli has no support table")


def test_the_class_table_is_the_shared_one():
    """What the checks by program name read (the class) is the weakest of
    every template's table; with Copilot the only template it is Copilot's
    own, word for word, so the tab shows Copilot's reasons."""
    assert CliAgent.APP_SUPPORT == shared_table(cli_agent.TEMPLATES, APP_TABLES)
    assert CliAgent.APP_SUPPORT == COPILOT_APP_SUPPORT


def test_shared_table_enforces_a_row_only_when_every_template_does():
    """Mutation: let the first template's answer win (`answer = mine;
    break` on "enforced") and b's refusal is lost in the first case."""
    full = _all_enforced()
    half = _all_enforced()
    half["person"]["tools"] = "refused: b has no tool list"
    t = shared_table({"a": 0, "b": 0}, {"a": full, "b": half})
    assert appagents.table_problem(t) == ""
    assert t["person"]["tools"] == "refused: b: b has no tool list"
    assert t["callers"]["tools"] == appagents.ENFORCED
    assert t["person"]["level"] == appagents.ENFORCED
    # Every template enforces it: enforced; one template alone: its words.
    assert shared_table({"a": 0}, {"a": full}) == full
    assert shared_table({"b": 0}, {"b": half}) == half


@pytest.mark.parametrize("tables", [
    {"a": None},
    {},
    {"a": {"person": {}}},
    {"a": {"person": {"level": "Enforced"}}},
    {"a": {"person": {"level": "refused: "}}},
    {"a": {"person": {"level": True}}},
    {"a": "enforced"},
])
def test_shared_table_refuses_what_is_not_an_answer(tables):
    """A template with no table, a missing row, or an answer of any other
    shape refuses that row in the shared table, even beside a template that
    enforces everything."""
    tables = dict(tables, z=_all_enforced())
    t = shared_table({"a": 0, "z": 0}, tables)
    assert appagents.table_problem(t) == ""
    assert t["person"]["level"].startswith("refused: a")


def test_shared_table_with_no_template_refuses_every_row():
    t = shared_table({}, {"copilot": _all_enforced()})
    assert appagents.table_problem(t) == ""
    assert all(v.startswith(appagents.REFUSED) for row in t.values() for v in row.values())


# --- fix round 1: a malformed table is no table (G1 item 11) ---------------------

def test_a_malformed_template_table_refuses_every_row_in_the_shared_table(monkeypatch):
    """Codex's case: an all-enforced table with callers.callerLimit missing
    is malformed, and a malformed table refuses whole, the person's rows
    included. Mutation: check each cell on its own (as cf0e8ec did) and the
    person's enforced rows survive the merge, so the web agent launches."""
    table = _all_enforced()
    del table["callers"]["callerLimit"]
    merged = shared_table(cli_agent.TEMPLATES, {"copilot": table})
    assert appagents.table_problem(merged) == ""
    assert all(v == "refused: copilot has no support table"
               for row in merged.values() for v in row.values())
    monkeypatch.setattr(CliAgent, "APP_SUPPORT", merged)
    assert appagents.program_refusal(_example("web-agent"), "copilot", "person")


@pytest.mark.parametrize("break_it", [
    lambda t: t["callers"].pop("callerLimit"),
    lambda t: t.pop("callers"),
    lambda t: t["person"].update(extra="enforced"),
    lambda t: t["callers"].update(noCrewOut="refused: "),
    lambda t: t["callers"].update(noCrewOut="Enforced"),
    lambda t: t.update(person=["level"]),
    lambda t: t.update(other={}),
])
def test_a_malformed_template_table_is_none_on_the_instance(break_it, monkeypatch):
    """The instance the launch check is handed gets no table from a
    malformed one, so it is refused whole as having none; and the local
    check agrees with appagents.table_problem on every shape."""
    table = _all_enforced()
    break_it(table)
    assert appagents.table_problem(table)
    assert cli_agent._table_ok(table) is False
    monkeypatch.setitem(APP_TABLES, "copilot", table)
    adapter = CliAgent("copilot")
    assert adapter.APP_SUPPORT is None
    why = appagents.backend_refusal(_example("web-agent"), adapter, "person", program="copilot")
    assert why == "copilot has no support table, so it cannot run an application agent"


def test_the_local_check_takes_what_appagents_takes():
    assert cli_agent._table_ok(_all_enforced()) is True
    assert cli_agent._table_ok(COPILOT_APP_SUPPORT) is True
    assert cli_agent._table_ok(None) is False

