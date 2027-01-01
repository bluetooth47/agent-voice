"""Codex's application agent support table (E6c; G1 item 11).

What has to hold:

- `Codex.APP_SUPPORT` is a table E1a's check accepts, two maps, every rule
  answered; no row says "enforced" without a recorded turn under
  tests/fixtures/app-agents/codex/ named for it, and today none does;
- every reason is Codex's own, not "not built yet", and short enough that
  backend_refusal shows it whole (it cuts at 200 characters);
- a manifest is refused on Codex through E1a's function, naming the first
  rule it needs that Codex refuses, for the person and for callers, and
  which rules it needs follows its manifest (excluded paths, changes);
- an application agent's turn on Codex is refused by the launch check
  before anything is read or started, and a launch that lost its caller
  is refused too; the table is what refuses it (a table that enforced
  everything would get as far as starting Codex);
- an application agent's own tool servers always run the guard, at
  Trusted too, and carry its caller word and fingerprint (G1 item 9);
- the probes recorded for the refusals (no model turn) still say what the
  reasons say.

Scratch manifests, a scratch shell.json, a scratch CODEX_HOME; no `codex`
runs.
"""
from __future__ import annotations

import json
import shlex
import subprocess
from pathlib import Path

import pytest

import appagents
from adapters.codex import Codex
from test_app_running import approve, put, world  # noqa: F401

ROOT = Path(__file__).resolve().parent.parent
EXAMPLES = ROOT / "tests" / "fixtures" / "app-agents" / "v1"
FIXTURES = Path(__file__).resolve().parent / "fixtures" / "app-agents" / "codex"
ALL = {who: {r: appagents.ENFORCED for r in rules} for who, rules in appagents.RULES.items()}


def example(name: str) -> dict:
    return json.loads((EXAMPLES / name / "manifest.json").read_text())


def table(**over) -> dict:
    """Every rule enforced except those given, which are refused."""
    out = {who: dict(rows) for who, rows in ALL.items()}
    for rule, why in over.items():
        for rows in out.values():
            if rule in rows:
                rows[rule] = f"refused: {why}"
    return out


# --- the table itself ---------------------------------------------------------------

def test_the_table_is_one_the_check_accepts():
    assert appagents.table_problem(Codex.APP_SUPPORT) == ""


def test_no_row_is_enforced_without_its_recorded_turn():
    """A row flips only with a recorded turn (G1 item 11): one named
    `<who>-<rule>.json` under the fixtures, saying which CLI it was made on.
    Mutation: flip any row to "enforced" and this fails until the turn is
    recorded."""
    for who, rows in Codex.APP_SUPPORT.items():
        for rule, answer in rows.items():
            if answer != appagents.ENFORCED:
                continue
            turn = FIXTURES / f"{who}-{rule}.json"
            assert turn.is_file(), f"{rule} for {who} says enforced with no recorded turn"
            rec = json.loads(turn.read_text())
            assert rec.get("cli_version") and rec.get("recorded"), turn


def test_codex_enforces_nothing_today():
    """The table as E6c leaves it: refused everywhere, for the person and for
    callers. Changing it needs its fixture (above) and this line."""
    for who, rows in Codex.APP_SUPPORT.items():
        for rule, answer in rows.items():
            assert answer.startswith(appagents.REFUSED), (who, rule)


def test_every_reason_is_codexs_own_and_shown_whole():
    """Not the starting line, and at most the 200 characters backend_refusal
    shows, so the tab never shows half a reason."""
    for who, rows in Codex.APP_SUPPORT.items():
        for rule, answer in rows.items():
            assert answer != appagents.NOT_BUILT, (who, rule)
            why = answer[len(appagents.REFUSED):].strip()
            assert 40 <= len(why) <= 200, (who, rule, len(why))
            assert "Codex" in why, (who, rule)


# --- through E1a's function ---------------------------------------------------------

@pytest.mark.parametrize("name", ["web-agent", "file-agent", "visualizer"])
@pytest.mark.parametrize("who", ["person", "callers"])
def test_each_example_is_refused_on_codex_naming_the_rule(name, who):
    """The first rule every manifest needs is `level`, and Codex refuses it,
    so the reason names it and gives the table's own words."""
    why = appagents.program_refusal(example(name), "codex", who, level="trusted")
    reason = Codex.APP_SUPPORT[who]["level"][len(appagents.REFUSED):].strip()
    assert why == f"codex cannot enforce level {appagents._WHO[who]}: {reason}", why


def test_the_rule_named_is_the_first_one_codex_refuses(monkeypatch):
    m = example("web-agent")
    monkeypatch.setattr(Codex, "APP_SUPPORT", table(tools="t", fullGuard="g"))
    assert appagents.program_refusal(m, "codex", "person").startswith(
        "codex cannot enforce tools for you: t")
    monkeypatch.setattr(Codex, "APP_SUPPORT", table(fullGuard="g"))
    assert appagents.program_refusal(m, "codex", "callers").startswith(
        "codex cannot enforce fullGuard for other agents: g")


def test_which_rules_are_needed_follows_the_manifest(monkeypatch):
    """Excluded paths are needed only by a manifest that has them; callers
    need the caller rules, and declared changes only when the agent can
    change something. Codex has no "edits" level."""
    web, files, vis = example("web-agent"), example("file-agent"), example("visualizer")
    monkeypatch.setattr(Codex, "APP_SUPPORT", table(excludedPaths="x"))
    assert "excludedPaths" in appagents.program_refusal(files, "codex", "person", "trusted")
    assert appagents.program_refusal(web, "codex", "person") == ""
    monkeypatch.setattr(Codex, "APP_SUPPORT", table(noCrewOut="n"))
    assert appagents.program_refusal(web, "codex", "person") == ""
    assert "noCrewOut for other agents" in appagents.program_refusal(web, "codex", "callers")
    monkeypatch.setattr(Codex, "APP_SUPPORT", table(declaredChanges="d"))
    assert appagents.program_refusal(web, "codex", "callers") == "", "web only: changes nothing"
    assert "declaredChanges" in appagents.program_refusal(vis, "codex", "callers", "trusted")
    monkeypatch.setattr(Codex, "APP_SUPPORT", ALL)
    assert "has no “edits” level" in appagents.program_refusal(files, "codex", "person")


# --- at launch ----------------------------------------------------------------------

@pytest.fixture
def codex_world(world, monkeypatch, tmp_path):  # noqa: F811
    """test_app_running's world, with the web agent approved on Codex, a
    scratch CODEX_HOME and every Popen recorded rather than run."""
    home = tmp_path / "codex-home"
    home.mkdir()
    monkeypatch.setenv("CODEX_HOME", str(home))
    put(world)
    agent = approve(world, program="codex")
    started: list = []

    def popen(argv, *a, **k):
        started.append(argv)
        raise OSError("no codex in a test")
    monkeypatch.setattr(subprocess, "Popen", popen)
    world.agent, world.started = agent, started
    return world


def turn(adapter) -> list:
    return list(adapter.send("what is the weather"))


@pytest.mark.parametrize("caller,who", [("=person", "for you"), ("main", "for other agents")])
def test_an_application_agent_turn_on_codex_is_refused_before_anything_starts(
        codex_world, caller, who):
    """Mutation: drop `self._app_check()` from send() and Codex is started
    (the recorded Popen) for an agent its own table refuses."""
    a = Codex(named="web-agent", ask_permission=False)
    a.caller, a.app_fingerprint = caller, codex_world.agent.fingerprint
    out = turn(a)
    errors = [c.error for c in out if c.error]
    assert codex_world.started == [], "nothing is started"
    assert len(errors) == 1 and f"codex cannot enforce level {who}" in errors[0], errors
    assert errors[0].startswith("Agent Voice did not start it: ")


def test_the_table_is_what_refuses_it(codex_world, monkeypatch):
    """The control for the test above: with a table that enforced every rule
    the same launch gets past the check and as far as starting Codex, so
    the refusal there is the table's, not a broken world's."""
    monkeypatch.setattr(Codex, "APP_SUPPORT", ALL)
    a = Codex(named="web-agent", ask_permission=False)
    a.caller, a.app_fingerprint = "=person", codex_world.agent.fingerprint
    out = turn(a)
    assert len(codex_world.started) == 1, [c.error for c in out]
    argv = codex_world.started[0]
    assert argv[:2] == ["codex", "exec"]


def test_a_launch_that_lost_its_caller_is_refused(codex_world, monkeypatch):
    """Its id is an application agent's, so a launch with no caller and no
    fingerprint is not taken for a voice agent's, even with a table that
    enforced everything. Mutation: decide from the caller word alone (drop
    `_claimed()`) and Codex is started."""
    monkeypatch.setattr(Codex, "APP_SUPPORT", ALL)
    a = Codex(named="web-agent", ask_permission=False)
    errors = [c.error for c in turn(a) if c.error]
    assert codex_world.started == []
    assert len(errors) == 1 and ("own id" in errors[0] or "did not say who" in errors[0]), errors


@pytest.mark.parametrize("caller,fp", [("", "0" * 32), ("=person", ""), ("not an id!", "0" * 32),
                                       ("=person", "short")])
def test_a_malformed_launch_starts_nothing(codex_world, monkeypatch, caller, fp):
    monkeypatch.setattr(Codex, "APP_SUPPORT", ALL)
    a = Codex(named="web-agent", ask_permission=False)
    a.caller, a.app_fingerprint = caller, fp
    errors = [c.error for c in turn(a) if c.error]
    assert codex_world.started == [] and len(errors) == 1, errors


@pytest.mark.parametrize("named", ["", "nobody-claims-this"])
@pytest.mark.parametrize("caller,fp", [(b"main", None), (7, None), (object(), None),
                                       (None, b"0" * 32), ("", 0), (b"", None)])
def test_any_launch_word_handed_over_makes_it_an_application_agents_launch(
        codex_world, named, caller, fp):
    """Fix round 1 (blocker): whether a caller or fingerprint was handed over
    is decided before it is read, so a malformed one, with an empty id or an
    id nothing claims, is refused rather than taken for a voice agent's
    launch (G1 item 9). Mutation: normalise to str-or-None first, then
    decide, and _app_check() returns quietly."""
    from launch_extras import LaunchRefused
    a = Codex(named=named, ask_permission=False)
    a.caller, a.app_fingerprint = caller, fp
    with pytest.raises(LaunchRefused):
        a._app_check()
    assert [c.error for c in turn(a) if c.error] and codex_world.started == []


@pytest.mark.parametrize("named", [0, False, [], b"", b"web-agent", ["web-agent"]])
def test_an_id_that_is_not_a_string_is_refused(codex_world, named):
    """Fix round 3: only None and "" are no id. Any other value that is not
    a string, with no launch words, counts as claimed and is refused before
    Codex starts. Mutation: `if not self.named: return False` again (and no
    non-string rule) and 0, False, [], b"" and ["web-agent"] start Codex,
    while b"web-agent" only breaks json.dumps in the server args."""
    from launch_extras import LaunchRefused
    a = Codex(named=named, ask_permission=False)
    with pytest.raises(LaunchRefused):
        a._app_check()
    errors = [c.error for c in turn(a) if c.error]
    assert codex_world.started == [] and len(errors) == 1, errors
    assert errors[0].startswith("Agent Voice did not start it: ")


@pytest.mark.parametrize("named", [None, ""])
def test_none_and_empty_are_no_id(codex_world, named):
    a = Codex(named=named, ask_permission=False)
    assert a._app_words() is None


def test_no_launch_words_and_no_claim_is_an_ordinary_agent(codex_world):
    a = Codex(named="nobody-claims-this", ask_permission=False)
    for caller, fp in (("", ""), (None, None), ("", None)):
        a.caller, a.app_fingerprint = caller, fp
        assert a._app_words() is None


def test_every_turn_is_checked_not_only_the_first(codex_world, monkeypatch):
    """Fix round 1: the same adapter, its first turn let through by a table
    that enforced everything, its second turn resuming a saved thread after
    the real table is back: refused, naming level, and no second start.
    Mutation: check only when session_id is None and the second turn
    starts Codex."""
    real = Codex.APP_SUPPORT
    a = Codex(named="web-agent", ask_permission=False)
    a.caller, a.app_fingerprint = "=person", codex_world.agent.fingerprint
    monkeypatch.setattr(Codex, "APP_SUPPORT", ALL)
    turn(a)
    assert len(codex_world.started) == 1
    monkeypatch.setattr(Codex, "APP_SUPPORT", real)
    errors = [c.error for c in a.send("second", session_id="saved-thread") if c.error]
    assert len(codex_world.started) == 1, "the resumed turn started nothing"
    assert len(errors) == 1 and "codex cannot enforce level for you" in errors[0], errors


def test_a_claim_made_after_the_adapter_was_built_is_seen(codex_world, monkeypatch):
    """The claim is looked up at every turn, never kept from construction or
    from an earlier lookup: one adapter's unclaimed first turn starts Codex;
    a manifest folder of this exact id put in after that makes its next
    turn, with no launch words, refused, still with one start. Mutations:
    look the claim up once (at construction, or on the first turn) and keep
    it, and the second turn starts Codex too."""
    monkeypatch.setattr(Codex, "APP_SUPPORT", ALL)
    a = Codex(named="web-agent-helper", ask_permission=False)
    turn(a)
    assert len(codex_world.started) == 1, "unclaimed: an ordinary agent's turn"
    put(codex_world, where="web-agent-helper")
    errors = [c.error for c in turn(a) if c.error]
    assert len(codex_world.started) == 1 and len(errors) == 1, errors
    assert "own id" in errors[0] or "did not say who" in errors[0], errors


def _server_args(argv: list[str], server: str) -> list[str]:
    key = f"mcp_servers.{server}.args="
    found = [v for v in argv if v.startswith(key)]
    assert len(found) == 1, (server, argv)
    return json.loads(found[0][len(key):])


def test_an_application_agents_servers_are_guarded_at_trusted_with_its_words(codex_world):
    """G1 item 9: on a backend with no hook its crew and desktop servers are
    always launched with --guard, Trusted included, and carry the caller
    word and the fingerprint. Mutation: `guard = not self.full_auto` drops
    --guard from both."""
    fp = codex_world.agent.fingerprint
    a = Codex(named="web-agent", ask_permission=False)   # Trusted
    assert a.full_auto
    a.caller, a.app_fingerprint = "main", fp
    a.desktop_tools = True
    argv = a._argv("", None)
    for server in ("agentvoice-crew", "agentvoice-desktop"):
        args = _server_args(argv, server)
        assert "--guard" in args, server
        assert args[1:5] == ["codex", "web-agent", "main", fp], (server, args)


@pytest.mark.parametrize("ask", [True, False])
def test_a_voice_agent_keeps_its_servers_as_before(codex_world, ask):
    """Unchanged for every other agent, beside a claimed `web-agent`: a voice
    agent whose id only starts with it gets exactly its old server words,
    --guard at Ask and none at Trusted, and no caller or fingerprint.
    Mutations: `guard = app is not None` drops --guard at Ask; a claim
    matched by prefix refuses it."""
    fp = codex_world.agent.fingerprint
    a = Codex(named="web-agent-helper", ask_permission=ask)
    assert a.full_auto is (not ask)
    a.desktop_tools = True
    argv = a._argv("", None)
    for server in ("agentvoice-crew", "agentvoice-desktop"):
        args = _server_args(argv, server)
        want = ["codex", "web-agent-helper"] + (["--guard"] if ask else [])
        assert args[1:] == want, (server, args)
    assert not any(fp in v or "=person" in v for v in argv)


# --- the recorded probes the reasons rest on ----------------------------------------

def test_the_prompt_probe_still_shows_what_the_tools_reason_says():
    """codex debug prompt-input (no model turn): the person's AGENTS.md and
    the sub-agent tools are in the prompt as launched and still there with
    project docs, apps, plugins and multi_agent off. If a new recording no
    longer shows them, the tools row may be worth a turn."""
    rec = json.loads((FIXTURES / "prompt-input.json").read_text())
    assert rec["cli_version"] == "0.174.0"
    for shape in ("as_launched", "narrowed"):
        got = rec[shape]
        assert any(m.get("starts", "").startswith("# AGENTS.md instructions")
                   for m in got["messages"]), shape
        assert "spawn_agent" in got["tool_namespaces"].get("collaboration", []), shape
    argv = rec["narrowed"]["argv"]
    assert "project_doc_max_bytes=0" in argv
    pairs = set(zip(argv, argv[1:]))
    for feature in ("apps", "plugins", "multi_agent"):
        assert ("--disable", feature) in pairs, feature
    deferred = [d for m in rec["as_launched"]["messages"] for d in m.get("deferred", [])]
    assert any(d.startswith("mcp__codex_apps__") for d in deferred)
    assert "AGENTS.md" in Codex.APP_SUPPORT["person"]["tools"]
    assert "sub-agent" in Codex.APP_SUPPORT["callers"]["tools"]


#: The only connector names a fixture may carry: which connectors an account
#: has is the account's, so a recording keeps one placeholder.
REDACTED_CONNECTORS = {"mcp__codex_apps__redacted"}


def test_no_recording_names_the_accounts_connectors():
    """Fix round 1: every mcp__codex_apps__ name in every Codex fixture is the
    placeholder. Mutation: put one real connector name back and this fails."""
    import re
    for path in sorted(FIXTURES.glob("*.json")):
        text = path.read_text()
        names = set(re.findall(r"mcp__codex_apps__[A-Za-z0-9_]+", text))
        assert names <= REDACTED_CONNECTORS, (path.name, names - REDACTED_CONNECTORS)
        assert "/home/" not in text and "/tmp/claude-" not in text, path.name
    rec = json.loads((FIXTURES / "prompt-input.json").read_text())
    tools = [m for shape in ("as_launched", "narrowed") for m in rec[shape]["messages"]
             if "deferred" in m]
    assert len(tools) == 1, "connectors were offered only as launched"
    connectors = [d for d in tools[0]["deferred"] if d.startswith("mcp__codex_apps__")]
    assert connectors == ["mcp__codex_apps__redacted"]
    assert tools[0]["connector_namespaces_redacted"] == 10


def test_the_hook_turn_shows_shell_and_patch_reaching_a_hook_and_no_more():
    """Turn 1 (a real turn): a -c PreToolUse hook ran before Codex's shell and
    apply_patch with the fields permission_hook reads, its deny blocked both
    (no file, no item, a line on stderr) and its allow was taken. Only those
    two tools were seen, which is why fullGuard stays refused."""
    rec = json.loads((FIXTURES / "hook-probe.json").read_text())
    assert rec["cli_version"] == "0.174.0" and rec["exit"] == 0
    hooks = rec["hook_inputs"]
    assert [h["tool_name"] for h in hooks] == ["Bash", "Bash", "apply_patch", "apply_patch", "Bash"]
    for h in hooks:
        assert h["hook_event_name"] == "PreToolUse"
        assert isinstance(h["tool_input"], dict) and isinstance(h["tool_input"]["command"], str)
        assert isinstance(h["cwd"], str) and {"tool_name", "tool_input", "cwd"} <= set(h["keys"])
    assert [h["answered"] for h in hooks] == ["allow", "deny", "allow", "deny", "nothing"]
    denied = [h for h in hooks if h["answered"] == "deny"]
    assert len(denied) == 2 and {h["tool_name"] for h in denied} == {"Bash", "apply_patch"}
    done = [e["item"] for e in rec["events"] if e.get("type") == "item.completed"]
    # Each hook input it answered allow is matched to the item that ran it.
    for h in hooks:
        if h["answered"] != "allow":
            continue
        if h["tool_name"] == "Bash":
            # Codex runs it as `bash -lc <the command, shell-quoted>`: the
            # recorded payload exactly, never a longer command holding it.
            want = "/usr/bin/bash -lc " + shlex.quote(h["tool_input"]["command"])
            ran = [i for i in done if i.get("type") == "command_execution"
                   and i.get("command") == want]
            assert len(ran) == 1 and ran[0]["status"] == "completed" \
                and ran[0]["exit_code"] == 0, h
        else:
            added = [ln[len("*** Add File: "):] for ln in h["tool_input"]["command"].splitlines()
                     if ln.startswith("*** Add File: ")]
            assert len(added) == 1, h
            ran = [i for i in done if i.get("type") == "file_change"
                   and [(c["path"], c["kind"]) for c in i.get("changes", [])]
                   == [(added[0], "add")]]
            assert len(ran) == 1 and ran[0]["status"] == "completed", h
    assert rec["files_after"] == ["step1.txt", "step3.txt"], "both denied writes left no file"
    acts = [e["item"] for e in rec["events"]
            if e.get("type", "").startswith("item.")
            and e["item"].get("type") in ("command_execution", "file_change")]
    assert acts and not any("DENYME" in json.dumps(a) or "step2.txt" in a.get("command", "")
                            or "step4.txt" in json.dumps(a.get("changes", [])) for a in acts)
    blocked = [line for line in rec["stderr"] if "blocked by PreToolUse hook" in line]
    assert len(blocked) == 2
    assert {h["tool_name"] for h in hooks} == {"Bash", "apply_patch"}
    assert Codex.APP_SUPPORT["person"]["fullGuard"].startswith(appagents.REFUSED)


def test_the_gaps_the_full_guard_reason_names_are_still_there(codex_world):
    """The adapter wires no hook into Codex, and today's permission_hook finds
    no target in apply_patch's input. When either changes, the fullGuard
    reason is out of date and the row may be worth a turn."""
    import permission_hook
    rec = json.loads((FIXTURES / "hook-probe.json").read_text())
    patch = next(h["tool_input"] for h in rec["hook_inputs"] if h["tool_name"] == "apply_patch")
    assert permission_hook._edit_target("apply_patch", patch) == ""
    a = Codex(named="web-agent", ask_permission=False)
    a.caller, a.app_fingerprint = "=person", codex_world.agent.fingerprint
    argv = a._argv("", None)
    assert not any(v.startswith("hooks.") for v in argv)
    assert "--dangerously-bypass-hook-trust" not in argv


def test_the_sandbox_probe_still_shows_what_the_crew_reason_says():
    rec = json.loads((FIXTURES / "sandbox-probe.json").read_text())
    runs = {r["argv"][3]: r for r in rec["runs"]}
    assert set(runs) == {'sandbox_mode="read-only"', 'sandbox_mode="workspace-write"'}
    for r in runs.values():
        assert r["connect"].startswith("PermissionError"), r
    assert runs['sandbox_mode="read-only"']["write"].startswith("OSError")
    assert runs['sandbox_mode="workspace-write"']["write"].startswith("ok")
    for r in runs.values():
        assert r["listener"].startswith("timed out"), r
    assert Codex.APP_SUPPORT["callers"]["noCrewOut"].startswith(appagents.REFUSED)
