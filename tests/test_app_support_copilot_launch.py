"""E6p fix round 1: the Copilot support table as the daemon reads it,
through runtime itself. The launch check (runtime.app_launch_check) is
handed the adapter instance and must read that template's own table; the
tab (`agentvoice app list --json`, Config.app_report) answers by program
name and reads the class's (adapters/cli_agent.py, "application agents").
On test_app_launch's world: scratch manifests and settings, no CLI run."""
from __future__ import annotations

import appagents
import runtime
from adapters.cli_agent import APP_TABLES, CliAgent
from test_app_launch import approve, put, world  # noqa: F401


def _all_enforced() -> dict:
    return {who: {rule: appagents.ENFORCED for rule in rules}
            for who, rules in appagents.RULES.items()}


def _copilot_world(world, monkeypatch, instance, klass):
    """The web agent approved to run on copilot, with `instance` as the
    copilot template's own table and `klass` as the class's."""
    monkeypatch.setitem(APP_TABLES, "copilot", instance)
    monkeypatch.setattr(CliAgent, "APP_SUPPORT", klass)
    put(world)
    return approve(world, program="copilot")


def test_the_launch_check_reads_the_instances_table(world, monkeypatch):
    """runtime.app_launch_check, handed a CliAgent for copilot, refuses on the
    instance's refused row though the class's table enforces everything;
    and with the instance's table enforcing everything it lets the launch
    go, so the refusal is the table's. Mutation: hand backend_refusal
    `type(adapter)` in runtime._app_launch_check and the first launch goes
    ahead on the class's table."""
    refused = _all_enforced()
    refused["person"]["tools"] = "refused: the instance's own answer"
    agent = _copilot_world(world, monkeypatch, refused, _all_enforced())
    check = runtime.app_launch_check("web-agent", agent.fingerprint, runtime.PERSON_CALLER,
                                     CliAgent("copilot"))
    assert check.why == "copilot cannot enforce tools for you: the instance's own answer"
    monkeypatch.setitem(APP_TABLES, "copilot", _all_enforced())
    check = runtime.app_launch_check("web-agent", agent.fingerprint, runtime.PERSON_CALLER,
                                     CliAgent("copilot"))
    assert check.why == ""


def test_the_tab_reads_the_class_table(world, monkeypatch):
    """`agentvoice app list --json` (Config.app_report, what the tab draws)
    answers by program name, so it shows the class's table, whatever the
    instance's says."""
    klass = _all_enforced()
    klass["callers"]["noCrewOut"] = "refused: the class's own answer"
    _copilot_world(world, monkeypatch, _all_enforced(), klass)
    [row] = runtime.Config().app_report()["agents"]
    b = row["backend"]
    assert b["program"] == "copilot" and b["ok"] is False
    assert b["person"] == klass["person"] and b["callers"] == klass["callers"]
    assert b["why"] == "copilot cannot enforce noCrewOut for other agents: the class's own answer"
