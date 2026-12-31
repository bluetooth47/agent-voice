"""Excluded paths, wired into the permission hook (E3b; G1 item 5 and
amendment 6).

What has to hold:

- an application agent whose manifest has `excludedPaths` has every call
  judged by exclusions.py, first after the gate and before anything in
  decide() can return or ask -- the free reads, NO_EFFECT, the crew and
  desktop read-only tools, a chat grant and Trusted included -- for the
  person and for every caller;
- a read, a grep and a glob of an excluded file are refused, and the reason
  names the rule and the pattern; a search over a folder holding one is
  refused whole, and its reason never names the file kept back;
- a tool the matcher cannot judge (a shell, Task, the desktop, the browser,
  any other server's tool, NO_EFFECT's) is refused, never asked about;
- a Grep over a tree too large to check is refused, not asked;
- a process's environment (/proc/*/environ) is refused (amendment 6);
- every failure refuses: the matcher raising or answering nonsense, a spec
  that does not say whether it has excluded paths, an ignore file that is
  not plain, a folder Claude Code reports that is not absolute;
- an agent with no excluded paths, a voice agent and the main agent are not
  judged at all, and their hook never imports the matcher (amendment 7).

Every manifest is a scratch copy of tests/fixtures/app-agents/v1, the settings a
scratch shell.json, the fingerprint key a fixed test key; cards go to the
in-process desk conftest installs, so a test can say none was put up.
"""
from __future__ import annotations

import ast
import errno
import inspect
import io
import json
import os
import shutil
import sys
import types
from pathlib import Path

import pytest

import appagents
import exclusions
import permission_hook as hook
import runtime
import tooldetect


#: What is behind the refusal of both tools by name.
pytestmark = pytest.mark.usefixtures("searches_judged")

ROOT = Path(__file__).resolve().parent.parent
EXAMPLES = ROOT / "tests" / "fixtures" / "app-agents" / "v1"
KEY = b"k" * 32
AT = "2026-12-20T10:00:00Z"
PLUGIN = runtime.PLUGIN_ID
SID = "97c52faa-f737-43a3-83db-1ef0a1d86245"

needs_rg = pytest.mark.skipif(
    shutil.which("rg") is None,
    reason="needs ripgrep: a search's listing is ripgrep's, and without it every search "
           "is refused for want of it (test_a_search_without_ripgrep_is_refused checks that)")


# --- the world ------------------------------------------------------------------

@pytest.fixture(autouse=True)
def world(tmp_path, monkeypatch):
    """A scratch home with an ordinary folder and some secrets in it, the
    settings file, the manifests folder and Claude Code's folder, the fixed
    key, and this process started in the ordinary folder."""
    home = tmp_path / "home"
    docs = home / "Documents"
    (docs / "plain").mkdir(parents=True)
    (docs / "plain" / "a.txt").write_text("ordinary\n")
    (docs / "plain" / "b.md").write_text("ordinary too\n")
    (docs / "mixed").mkdir()
    (docs / "mixed" / "readme.txt").write_text("ordinary\n")
    (docs / "mixed" / ".env").write_text("TOKEN=x\n")
    (docs / "private").mkdir()
    (docs / "private" / "diary.txt").write_text("mine\n")
    (home / ".ssh").mkdir()
    (home / ".ssh" / "id_ed25519").write_text("key\n")
    monkeypatch.setenv("HOME", str(home))
    claude = tmp_path / "claude"
    (claude / "skills").mkdir(parents=True)
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(claude))
    root = tmp_path / "config" / "agentvoice" / "app-agents"
    root.mkdir(parents=True)
    monkeypatch.setattr(runtime, "app_agents_dir", lambda: root)
    monkeypatch.setattr(appagents, "manifests_dir", lambda: root)
    monkeypatch.setattr(runtime, "_fingerprint_key", lambda: KEY)
    monkeypatch.setattr(tooldetect, "tool_key", lambda: KEY)
    shell = tmp_path / "shell.json"
    monkeypatch.setattr(runtime, "SHELL_JSON", shell)
    monkeypatch.setattr(hook, "GRANTS", tmp_path / "grants")
    monkeypatch.setattr(hook, "TIMEOUT", 0.3)
    monkeypatch.chdir(docs / "plain")
    w = types.SimpleNamespace(home=home, docs=docs, root=root, shell=shell, tmp=tmp_path,
                              values={})
    write(w, voiceAgents=[{"name": "theo", "id": "theo", "agent": "claude",
                           "level": "trusted"}],
          permissions={"claude": "trusted"})
    argv(monkeypatch)
    return w


def write(w, **values):
    w.values.update(values)
    entry = {"id": PLUGIN, **w.values}
    w.shell.write_text(json.dumps({"bar": {"layout": {"right": [entry]}}}))


def argv(monkeypatch, *words):
    monkeypatch.setattr(sys, "argv", ["permission_hook.py", *words])


def put(w, agent_id="file-agent", example="file-agent", **changes):
    folder = w.root / agent_id
    shutil.copytree(EXAMPLES / example, folder)
    m = json.loads((folder / "manifest.json").read_text())
    m.update(changes)
    (folder / "manifest.json").write_text(json.dumps(m))
    return folder


def approve(w, agent_id="file-agent"):
    agent = runtime.Config().app_view().listing.get(agent_id)
    assert agent is not None and agent.ok, agent and agent.problems
    entry = {"id": agent.id, "fingerprint": agent.fingerprint, "parts": agent.parts,
             "approved": agent.manifest, "level": agent.manifest["level"], "listen": True,
             "program": "", "model": "", "effort": "", "at": AT}
    others = [e for e in w.values.get("appAgentApprovals", []) if e.get("id") != agent_id]
    write(w, appAgentApprovals=others + [entry])
    return agent.fingerprint


def app(w, monkeypatch, caller="=person", level="trusted", agent_id="file-agent",
        example="file-agent", **changes):
    """An application agent at `level`, approved, and this process launched
    as it for `caller`. The file agent has excluded paths and the ignore
    file private-paths (~/Documents/private/ and *.kdbx)."""
    put(w, agent_id, example, level=level, **changes)
    fp = approve(w, agent_id)
    argv(monkeypatch, "claude", agent_id, caller, fp)
    return fp


@pytest.fixture
def asked(monkeypatch):
    """Every question the hook would put, recorded and answered "asked"."""
    seen = []

    def ask(tool, tool_input, note="", session="", announce=False):
        seen.append({"tool": tool, "note": note})
        return "asked", note
    monkeypatch.setattr(hook, "_ask", ask)
    return seen


@pytest.fixture
def names_open(monkeypatch):
    """The name check (tests/test_permission_hook_app_names.py) stood aside,
    so a tool the file agent's manifest does not give it reaches the
    excluded-paths check, which must refuse it on its own."""
    monkeypatch.setattr(hook, "tool_name_refusal", lambda *a, **k: "")


def refused(result, rule=None, pattern=None):
    decision, reason = result
    assert decision == "deny", result
    assert reason.startswith(f"{hook.EXCLUDED}: "), reason
    if rule is not None:
        assert f"(rule {rule}" in reason, reason
    if pattern is not None:
        assert f"pattern {pattern})" in reason, reason
    return reason


#: Both sides Trusted, the person and a Trusted caller: where nothing else
#: in the hook would stop a read.
CALLERS = ["=person", "theo"]


# --- the acceptance: a read, a grep and a glob of an excluded file ----------------

@pytest.mark.parametrize("caller", CALLERS)
def test_a_read_of_an_excluded_file_is_refused_with_its_rule_and_pattern(
        world, monkeypatch, asked, card_desk, caller):
    app(world, monkeypatch, caller=caller)
    key = str(world.home / ".ssh" / "id_ed25519")
    refused(hook.decide("Read", {"file_path": key}, SID), "ssh-gpg", "**/.ssh/")
    diary = str(world.docs / "private" / "diary.txt")
    reason = refused(hook.decide("Read", {"file_path": diary}, SID), "ignore-file",
                     "~/Documents/private/")
    assert "this agent's ignore file" in reason
    assert asked == [] and card_desk.summoned == []


@pytest.mark.parametrize("caller", CALLERS)
def test_an_ordinary_read_is_still_free_at_trusted(world, monkeypatch, asked, caller):
    """The positive control: the gate passes and the matcher allows, so the
    refusals above are the matcher's and not a closed gate's."""
    app(world, monkeypatch, caller=caller)
    assert hook.decide("Read", {"file_path": str(world.docs / "plain" / "a.txt")}, SID) \
        == ("allow", "")
    assert asked == []


@needs_rg
@pytest.mark.parametrize("caller", CALLERS)
def test_a_grep_of_an_excluded_file_is_refused(world, monkeypatch, asked, caller):
    app(world, monkeypatch, caller=caller)
    refused(hook.decide("Grep", {"pattern": "x", "path": str(world.docs / "mixed" / ".env")},
                        SID), pattern=None)
    refused(hook.decide("Grep", {"pattern": "key", "path": str(world.home / ".ssh")}, SID),
            "ssh-gpg", "**/.ssh/")
    assert asked == []


@needs_rg
@pytest.mark.parametrize("caller", CALLERS)
def test_a_glob_of_an_excluded_file_is_refused(world, monkeypatch, asked, caller):
    app(world, monkeypatch, caller=caller)
    refused(hook.decide("Glob", {"pattern": "*.env*", "path": str(world.docs / "mixed")}, SID),
            pattern=".env*")
    refused(hook.decide("Glob", {"pattern": str(world.home / ".ssh" / "*")}, SID),
            "ssh-gpg", "**/.ssh/")
    assert asked == []


@needs_rg
@pytest.mark.parametrize("tool,args", [
    ("Grep", {"pattern": "ordinary"}),
    ("Grep", {"pattern": "ordinary", "glob": "*.txt"}),      # narrowing is not trusted
    ("Grep", {"pattern": "ordinary", "output_mode": "count"}),
    ("Glob", {"pattern": "**/*"}),
    ("Glob", {"pattern": "*"}),
])
def test_a_search_over_a_folder_holding_one_is_refused_whole(world, monkeypatch, asked,
                                                             tool, args):
    """Over ~/Documents/mixed, which holds an ordinary file and a .env: the
    whole search is refused, its reason names the rule and pattern and says
    to narrow it, and never names the file it found."""
    app(world, monkeypatch, caller="theo")
    reason = refused(hook.decide(tool, {**args, "path": str(world.docs / "mixed")}, SID))
    assert ".env" in reason and "pattern" in reason
    assert str(world.docs / "mixed" / ".env") not in reason
    assert "narrow" in reason or "smaller folder" in reason
    assert asked == []


@needs_rg
@pytest.mark.parametrize("tool,args", [
    ("Grep", {"pattern": "ordinary"}),
    ("Glob", {"pattern": "**/*"}),
])
def test_a_search_over_a_clean_folder_is_allowed(world, monkeypatch, asked, tool, args):
    app(world, monkeypatch, caller="theo")
    assert hook.decide(tool, {**args, "path": str(world.docs / "plain")}, SID) == ("allow", "")
    assert asked == []


@needs_rg
def test_a_grep_over_a_tree_too_large_to_check_is_refused_not_asked(world, monkeypatch,
                                                                     asked, card_desk):
    """G1 item 5 for E3b: past the file cap the search is refused with a
    reason that says to search a smaller folder, at Ask too, where the hook's
    own pre-search would have put up a card."""
    big = world.docs / "big"
    big.mkdir()
    for i in range(12):
        (big / f"f{i}.txt").write_text("x\n")
    monkeypatch.setattr(exclusions, "FILE_CAP", 5)
    for level in ("ask", "trusted"):
        shutil.rmtree(world.root / "file-agent", ignore_errors=True)
        app(world, monkeypatch, caller="=person", level=level)
        reason = refused(hook.decide("Grep", {"pattern": "x", "path": str(big)}, SID),
                         "too-large")
        assert "smaller folder" in reason
    assert asked == [] and card_desk.summoned == []


def test_a_search_without_ripgrep_is_refused(world, monkeypatch, asked):
    app(world, monkeypatch)
    empty = world.tmp / "empty-bin"
    empty.mkdir()
    monkeypatch.setenv("PATH", str(empty))
    refused(hook.decide("Grep", {"pattern": "x", "path": str(world.docs / "plain")}, SID),
            "no-ripgrep")
    assert asked == []


# --- a process's environment (amendment 6) ----------------------------------------

@pytest.mark.parametrize("path", ["/proc/self/environ", "/proc/thread-self/environ",
                                  "/proc/1/environ", "/proc/1/task/1/environ"])
def test_a_processs_environment_is_refused(world, monkeypatch, asked, path):
    app(world, monkeypatch, caller="=person", level="trusted")
    reason = refused(hook.decide("Read", {"file_path": path}, SID))
    assert "process-environment" in reason or "process-files" in reason, reason
    assert asked == []


def test_its_own_environment_by_pid_is_refused_by_the_environment_rule(world, monkeypatch):
    app(world, monkeypatch, caller="theo")
    refused(hook.decide("Read", {"file_path": f"/proc/{os.getpid()}/environ"}, SID),
            "process-environment", "/proc/*/environ")


# --- writes, and an excluded path is never a card -----------------------------------

@pytest.mark.parametrize("level", ["ask", "edits", "trusted"])
def test_a_write_to_an_excluded_path_is_refused_not_asked(world, monkeypatch, asked,
                                                          card_desk, level):
    app(world, monkeypatch, caller="=person", level=level)
    for target in (world.home / ".ssh" / "config", world.docs / "private" / "x.txt",
                   world.docs / "vault.kdbx"):
        refused(hook.decide("Write", {"file_path": str(target), "content": "x"}, SID))
        refused(hook.decide("Edit", {"file_path": str(target), "old_string": "a",
                                     "new_string": "b"}, SID))
    assert asked == [] and card_desk.summoned == []


def test_a_link_to_an_excluded_file_is_refused(world, monkeypatch, asked):
    link = world.docs / "plain" / "notes.txt"
    link.symlink_to(world.home / ".ssh" / "id_ed25519")
    app(world, monkeypatch, caller="theo")
    refused(hook.decide("Read", {"file_path": str(link)}, SID), "ssh-gpg")
    assert asked == []


# --- a tool off the list -------------------------------------------------------------

#: Tools exclusions.JUDGED_TOOLS does not hold, each of a kind decide() would
#: otherwise allow at once, put on a card, or leave to Trusted.
OFF_THE_LIST = [
    ("Bash", {"command": "cat ~/.ssh/id_ed25519"}),
    ("Bash", {"command": "ls"}),
    ("Monitor", {"command": "ls"}),
    ("Task", {"prompt": "read the keys", "description": "x"}),
    ("Agent", {"prompt": "read the keys"}),
    ("TodoWrite", {"todos": []}),                                 # NO_EFFECT
    ("ToolSearch", {"query": "x"}),                                # NO_EFFECT
    ("BashOutput", {"bash_id": "1"}),                              # NO_EFFECT
    ("mcp__agentvoice-desktop__screenshot", {}),                   # self-asked
    ("mcp__agentvoice-desktop__list_windows", {}),                 # free read
    ("mcp__agentvoice-crew__list_agents", {}),                     # free crew tool
    ("mcp__agentvoice-crew__chats_search", {"query": "x"}),
    ("mcp__claude-in-chrome__file_upload", {"paths": ["/x"]}),
    ("mcp__claude-in-chrome__read_page", {}),
    ("mcp__agentvoice-tour__show", {}),
    ("mcp__someserver__read_file", {"path": "/x"}),
    ("LS", {"path": "/"}),
    ("NewToolNobodyKnows", {}),
    ("read", {"file_path": "/etc/hostname"}),                      # case matters
]


@pytest.mark.parametrize("caller", CALLERS)
@pytest.mark.parametrize("tool,args", OFF_THE_LIST, ids=[t for t, _ in OFF_THE_LIST])
def test_a_tool_off_the_list_is_refused(world, monkeypatch, asked, card_desk, names_open,
                                        caller, tool, args):
    """Refused by the excluded-paths check alone (the name check stood
    aside), whatever a manifest could give it."""
    app(world, monkeypatch, caller=caller)
    reason = refused(hook.decide(tool, args, SID))
    assert "cannot be checked against excluded paths" in reason
    assert tool[:40] in reason
    assert asked == [] and card_desk.summoned == []


@pytest.mark.parametrize("tool,args", OFF_THE_LIST, ids=[t for t, _ in OFF_THE_LIST])
def test_a_tool_off_the_list_is_refused_with_both_layers_on(world, monkeypatch, asked,
                                                            card_desk, tool, args):
    app(world, monkeypatch, caller="theo")
    assert hook.decide(tool, args, SID)[0] == "deny"
    assert asked == [] and card_desk.summoned == []


@pytest.mark.parametrize("tool,args", [
    ("WebSearch", {"query": "weather"}),
    ("WebFetch", {"url": "https://example.com", "prompt": "x"}),
    ("mcp__agentvoice-crew__notes_list", {"scope": "mine"}),
])
def test_a_tool_on_the_list_with_no_path_passes_the_matcher(world, monkeypatch, asked,
                                                            names_open, tool, args):
    """On the list and holding no local path: the matcher lets it on, and
    the rest of the hook decides as before (Trusted for the person)."""
    app(world, monkeypatch, caller="=person")
    assert hook.exclusion_refusal(tool, args, hook._app_gate()) == ""
    assert hook.decide(tool, args, SID)[0] == "allow"


def test_a_file_url_is_not_a_web_fetch(world, monkeypatch, asked, names_open):
    app(world, monkeypatch, caller="=person")
    refused(hook.decide("WebFetch", {"url": "file:///etc/passwd", "prompt": "x"}, SID))


# --- before anything returns ---------------------------------------------------------

def test_a_chat_grant_does_not_lift_an_exclusion(world, monkeypatch, asked):
    app(world, monkeypatch, caller="=person", level="ask")
    assert hook.grant(SID)
    assert hook.granted(SID)
    refused(hook.decide("Read", {"file_path": str(world.home / ".ssh" / "id_ed25519")}, SID))
    refused(hook.decide("Grep", {"pattern": "k", "path": str(world.home / ".ssh")}, SID))


def test_the_check_comes_straight_after_the_gate():
    """In decide(), the excluded-paths check comes straight after the gate:
    no `return` comes before it but the gate's own refusal and the name
    check's. A move below NO_EFFECT, the free reads or the level fails here
    even where no other test reaches the line it moved past."""
    tree = ast.parse(inspect.getsource(hook.decide))
    fn = tree.body[0]
    calls = [n for n in ast.walk(fn) if isinstance(n, ast.Call)
             and getattr(n.func, "id", "") == "exclusion_refusal"]
    assert len(calls) == 1
    at = calls[0].lineno
    early = [n for n in ast.walk(fn) if isinstance(n, ast.Return) and n.lineno < at]
    # The only returns above it are the gate's own refusal, the agents'
    # trash's (G1, 2026-12-21: a denial for every agent), a search tool's by
    # name, a file that is not there or not to be told, the private stores'
    # (a denial too) and the name check's.
    assert sorted(ast.unparse(r) for r in early) == [
        "return ('deny', SEARCH_SAID)", "return ('deny', gate.refusal)", "return ('deny', odd)", "return _hidden_denial()",
        "return _hidden_denial() if hides else _store_denial(store_why)",
        "return _hidden_denial() if hides else _trash_denial(trash_why)",
        # the trash's and the stores' again, for a search: denials in other words
        "return _looked_denial(tool_name, tool_input)", "return _looked_denial(tool_name, tool_input)",
        "return _not_given_denial(why)",
        # the rules' refusals that don't depend on the file, given before it is
        # looked for (a denial too)
        "return _ruled_denial(why)"]


# --- fails closed --------------------------------------------------------------------

def test_a_matcher_that_raises_refuses(world, monkeypatch, asked):
    app(world, monkeypatch)

    def boom(*a, **k):
        raise RuntimeError("matcher on fire")
    monkeypatch.setattr(exclusions, "judge", boom)
    reason = refused(hook.decide("Read", {"file_path": str(world.docs / "plain" / "a.txt")},
                                 SID))
    assert "RuntimeError" in reason


@pytest.mark.parametrize("answer", [None, True, "allow", ("allow", ""),
                                    exclusions.Verdict(allowed=1),
                                    exclusions.Verdict(allowed="yes")])
def test_a_matcher_answer_that_is_not_an_allowed_verdict_refuses(world, monkeypatch, asked,
                                                                  answer):
    app(world, monkeypatch)
    monkeypatch.setattr(exclusions, "judge", lambda *a, **k: answer)
    refused(hook.decide("Read", {"file_path": str(world.docs / "plain" / "a.txt")}, SID))


def test_a_refusal_with_no_words_still_refuses_and_says_so(world, monkeypatch, asked):
    app(world, monkeypatch)
    monkeypatch.setattr(exclusions, "judge", lambda *a, **k: exclusions.Verdict(False))
    reason = refused(hook.decide("Read", {"file_path": "/etc/hostname"}, SID), "?")
    assert "excluded-paths check" in reason


@pytest.mark.parametrize("on", [None, "yes", 1, 0, [], {}])
def test_a_spec_that_does_not_say_whether_it_has_excluded_paths_refuses(world, monkeypatch,
                                                                         asked, on):
    app(world, monkeypatch)
    gate = hook._app_gate()
    spec = dict(gate.spec)
    if on is None:
        spec.pop("excludedPaths")
    else:
        spec["excludedPaths"] = on
    gate.spec = spec
    monkeypatch.setattr(hook, "_app_gate", lambda: gate)
    refused(hook.decide("Read", {"file_path": "/etc/hostname"}, SID))


@pytest.mark.parametrize("ignore", [None, 5, "private-paths", "/x\0y"])
def test_an_ignore_file_that_is_not_a_plain_absolute_path_refuses(world, monkeypatch, asked,
                                                                  ignore):
    app(world, monkeypatch)
    gate = hook._app_gate()
    gate.spec = {**gate.spec, "ignoreFile": ignore}
    monkeypatch.setattr(hook, "_app_gate", lambda: gate)
    refused(hook.decide("Read", {"file_path": "/etc/hostname"}, SID))


@pytest.mark.parametrize("content", [b"!*.kdbx\n", b"\xff\xfe\n", b"[unclosed\n", None])
def test_an_ignore_file_that_cannot_be_used_refuses_every_call(world, monkeypatch, asked,
                                                               card_desk, names_open, content):
    """Read fresh at every call and outside the fingerprint (G1 item 5): an
    edit after approval that makes it unusable refuses every call, a call
    with no path included. E1a's reader already refuses the agent for a
    missing file, a `!` line or bytes that are not UTF-8 (the gate closes);
    a pattern it accepts and the matcher cannot read is the matcher's."""
    app(world, monkeypatch)
    ignore = world.root / "file-agent" / "private-paths"
    if content is None:
        ignore.unlink()
    else:
        ignore.write_bytes(content)
    for tool, args in (("Read", {"file_path": str(world.docs / "plain" / "a.txt")}),
                       ("WebSearch", {"query": "x"})):
        decision, reason = hook.decide(tool, args, SID)
        assert decision == "deny", (tool, content)
        if content == b"[unclosed\n":
            refused((decision, reason), "ignore-file")
    assert asked == [] and card_desk.summoned == []


@pytest.mark.parametrize("make", ["missing", "link", "folder", "fifo", "too-large", "bang"])
def test_the_matcher_refuses_an_ignore_file_the_gate_let_through(world, monkeypatch, asked,
                                                                 names_open, make):
    """Past the gate (stood in, as if the file changed between the gate's
    read and the matcher's), the matcher's own reading still refuses every
    call, with the rule ignore-file."""
    app(world, monkeypatch)
    gate = hook._app_gate()
    target = world.tmp / "ignore-now"
    if make == "link":
        target.symlink_to(world.root / "file-agent" / "private-paths")
    elif make == "folder":
        target.mkdir()
    elif make == "fifo":
        os.mkfifo(target)
    elif make == "too-large":
        target.write_text("x\n" * (exclusions.IGNORE_FILE_MAX // 2 + 1))
    elif make == "bang":
        target.write_text("!.env\n")
    gate.spec = {**gate.spec, "ignoreFile": str(target)}
    monkeypatch.setattr(hook, "_app_gate", lambda: gate)
    for tool, args in (("Read", {"file_path": "/etc/hostname"}),
                       ("WebSearch", {"query": "x"})):
        refused(hook.decide(tool, args, SID), "ignore-file")


def test_an_ignore_file_that_adds_a_pattern_after_approval_adds_it(world, monkeypatch, asked):
    app(world, monkeypatch)
    plain = str(world.docs / "plain" / "a.txt")
    assert hook.decide("Read", {"file_path": plain}, SID) == ("allow", "")
    with open(world.root / "file-agent" / "private-paths", "a") as f:
        f.write("a.txt\n")
    refused(hook.decide("Read", {"file_path": plain}, SID), "ignore-file", "a.txt")


@pytest.mark.parametrize("cwd", ["", "relative/folder", 5, ["/"], "/x\0y"])
def test_a_reported_folder_that_is_not_absolute_refuses(world, monkeypatch, asked, cwd):
    app(world, monkeypatch)
    refused(hook.decide("Read", {"file_path": "/etc/hostname"}, SID, cwd))


@needs_rg
def test_a_relative_search_is_judged_in_the_reported_folder_too(world, monkeypatch, asked):
    """The hook runs in ~/Documents/plain (clean); Claude Code reports the
    tool runs in ~/Documents/mixed (holds a .env). A relative search is
    judged in both and refused; and the other way round."""
    app(world, monkeypatch)
    mixed = str(world.docs / "mixed")
    plain = str(world.docs / "plain")
    assert hook.decide("Grep", {"pattern": "x", "path": "."}, SID, plain) == ("allow", "")
    refused(hook.decide("Grep", {"pattern": "x", "path": "."}, SID, mixed))
    refused(hook.decide("Glob", {"pattern": "*"}, SID, mixed))
    monkeypatch.chdir(mixed)
    refused(hook.decide("Grep", {"pattern": "x", "path": "."}, SID, plain))


def test_main_hands_the_reported_folder_over(world, monkeypatch, capsys, asked):
    app(world, monkeypatch)
    for cwd, want in ((str(world.docs / "plain"), "allow"), (7, "deny"), ("rel", "deny"),
                      (None, "deny")):
        monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(
            {"tool_name": "Read", "tool_input": {"file_path": "a.txt"}, "cwd": cwd})))
        assert hook.main() == 0
        out = json.loads(capsys.readouterr().out)["hookSpecificOutput"]
        assert out["permissionDecision"] == want, (cwd, out)
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(
        {"tool_name": "Read", "tool_input": {"file_path": str(world.home / ".ssh/id_ed25519")},
         "cwd": str(world.docs / "plain")})))
    hook.main()
    out = json.loads(capsys.readouterr().out)["hookSpecificOutput"]
    assert out["permissionDecision"] == "deny"
    assert out["permissionDecisionReason"].startswith("agentvoice: excluded: ")
    assert "ssh-gpg" in out["permissionDecisionReason"]


# --- who is not judged ---------------------------------------------------------------

def test_an_agent_with_no_excluded_paths_is_not_judged(world, monkeypatch, asked):
    """The web agent has none: the matcher is never asked (it would raise
    here), and its calls go on to the rest of the hook as before."""
    app(world, monkeypatch, agent_id="web-agent", example="web-agent", level="trusted")
    assert hook._app_gate().spec["excludedPaths"] is False

    def boom(*a, **k):
        raise AssertionError("judged an agent with no excluded paths")
    monkeypatch.setattr(exclusions, "judge", boom)
    assert hook.decide("WebSearch", {"query": "x"}, SID) == ("allow", "")
    assert hook.decide("WebFetch", {"url": "https://example.com", "prompt": "x"}, SID) \
        == ("allow", "")


@pytest.mark.parametrize("words", [[], ["claude"], ["claude", "theo"]],
                         ids=["main-no-program", "main", "voice-agent"])
def test_a_voice_agents_hook_never_loads_the_matcher(world, monkeypatch, asked, words):
    """Amendment 7: the import is inside the check, so only an application
    agent with excluded paths pays for it."""
    argv(monkeypatch, *words)
    monkeypatch.delitem(sys.modules, "exclusions", raising=False)
    for tool, args in (("Read", {"file_path": str(world.home / ".ssh" / "id_ed25519")}),
                       ("Bash", {"command": "ls"}), ("TodoWrite", {"todos": []})):
        hook.decide(tool, args, SID)
    assert "exclusions" not in sys.modules


def test_the_module_does_not_import_the_matcher_at_the_top():
    tree = ast.parse(Path(hook.__file__).read_text())
    top = [n for n in tree.body if isinstance(n, (ast.Import, ast.ImportFrom))]
    names = {a.name for n in top for a in n.names} | {
        n.module for n in top if isinstance(n, ast.ImportFrom)}
    assert "exclusions" not in names


# --- the hook as Claude Code runs it ---------------------------------------------------

#: Run in a child with the scratch environment, so paths and the key are the
#: ones the hook process will find: copy the file agent in at Trusted,
#: approve it, print its fingerprint.
_SETUP = r"""
import json, shutil, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1] + "/daemon")
import paths, runtime, tooldetect
tooldetect.tool_key()
root = paths.CONFIG_DIR / "app-agents"
shutil.copytree(Path(sys.argv[1]) / "tests/fixtures/app-agents/v1/file-agent", root / "file-agent")
f = root / "file-agent" / "manifest.json"
m = json.loads(f.read_text()); m["level"] = "trusted"; f.write_text(json.dumps(m))
entry = {"id": runtime.PLUGIN_ID, "permissions": {"claude": "trusted"}}
paths.SHELL_JSON.parent.mkdir(parents=True, exist_ok=True)
paths.SHELL_JSON.write_text(json.dumps({"bar": {"layout": {"right": [entry]}}}))
a = runtime.Config().app_view().listing.get("file-agent")
assert a is not None and a.ok, a and a.problems
entry["appAgentApprovals"] = [{"id": a.id, "fingerprint": a.fingerprint, "parts": a.parts,
    "approved": a.manifest, "level": "trusted", "listen": True, "program": "", "model": "",
    "effort": "", "at": "2026-12-20T10:00:00Z"}]
paths.SHELL_JSON.write_text(json.dumps({"bar": {"layout": {"right": [entry]}}}))
if "unconfirmed" not in sys.argv:
    # The hook is a process of its own, so what is saved has to be confirmed.
    sys.path.insert(0, sys.argv[1] + "/tests")
    import holdhelp
    assert holdhelp.confirm()["ok"]
print(a.fingerprint)
"""


def test_the_real_hook_refuses_an_excluded_read_and_allows_a_plain_one(tmp_path, short_tmp):
    """The hook run as a process, as Claude Code runs it: there this module
    is __main__, and the matcher is handed it rather than loading it again.
    A Trusted file agent for the person: its .env is refused, with the rule
    and pattern in the reason Claude Code shows the agent; a plain file is
    allowed."""
    import subprocess
    env = {k: v for k, v in os.environ.items() if not k.startswith(("XDG_", "CLAUDE_"))}
    for var in ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_RUNTIME_DIR", "XDG_STATE_HOME"):
        d = tmp_path / var.lower()
        d.mkdir(mode=0o700)
        env[var] = str(d)
    home = tmp_path / "home"
    work = home / "work"
    work.mkdir(parents=True)
    (work / ".env").write_text("TOKEN=x\n")
    (work / "notes.txt").write_text("hi\n")
    env["HOME"] = str(home)
    env["CLAUDE_CONFIG_DIR"] = str(tmp_path / "claude")
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    fp = subprocess.run([sys.executable, "-c", _SETUP, str(ROOT)], env=env, cwd=work,
                        capture_output=True, text=True, timeout=60)
    assert fp.returncode == 0, fp.stderr[-600:]
    words = ["claude", "file-agent", "=person", fp.stdout.strip()]
    # HPC: the hook denies an application agent's every tool until the
    # daemon that launched it says the turn's init was checked. This
    # process stands for that daemon: the hook, started with the launch's
    # token, is its CLI, and the launch (this process) is marked.
    import secrets
    import types
    import adapters.claude_code as cc
    import permission_hook as hook
    short = short_tmp                   # a socket path is < 108 bytes
    marks = cc.InitMarks(path=short / "app-init" / "init.sock")
    token = secrets.token_hex(16)
    assert marks.add(token, types.SimpleNamespace(pid=os.getpid()))
    marks.set(token, True)
    env[hook.INIT_ENV], env[hook.INIT_SOCK_ENV] = token, marks.where

    def hook_says(path):
        r = subprocess.run([sys.executable, str(ROOT / "daemon" / "permission_hook.py"), *words],
                           input=json.dumps({"tool_name": "Read",
                                             "tool_input": {"file_path": str(work / path)},
                                             "session_id": "", "cwd": str(work)}),
                           env=env, cwd=work, capture_output=True, text=True, timeout=60)
        assert r.returncode == 0, r.stderr[-600:]
        return json.loads(r.stdout)["hookSpecificOutput"]

    try:
        out = hook_says(".env")
        assert out["permissionDecision"] == "deny"
        assert out["permissionDecisionReason"].startswith("agentvoice: excluded: ")
        assert "(rule env-files, pattern .env*)" in out["permissionDecisionReason"]
        assert hook_says("notes.txt")["permissionDecision"] == "allow"
        # The approval becomes held while it runs (hold.py): the next tool of
        # the very same process is refused.
        (Path(env["XDG_DATA_HOME"]) / "agentvoice" / "confirmed" / "record.json").unlink()
        out = hook_says("notes.txt")
        assert out["permissionDecision"] == "deny"
        assert "Waiting for you to confirm" in out["permissionDecisionReason"]
    finally:
        marks.close()
        shutil.rmtree(short, ignore_errors=True)



def test_main_without_a_reported_folder_judges_in_its_own(world, monkeypatch, capsys, asked):
    """Only an absent `cwd` falls back to the hook's own folder; a present
    one that is null is refused (fix round 1, E)."""
    app(world, monkeypatch)
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(
        {"tool_name": "Read", "tool_input": {"file_path": "a.txt"}})))
    assert hook.main() == 0
    assert json.loads(capsys.readouterr().out)["hookSpecificOutput"]["permissionDecision"] \
        == "allow"


# --- fix round 1 (the adversarial review) ----------------------------------------------

def _rg_lists(folder, *globs):
    """What `rg --files --hidden --no-ignore` lists from inside `folder` for
    `globs`: the core of Claude Code 2.1.337's Glob, run in its search folder."""
    import subprocess
    argv = ["rg", "--files", "--null", "--no-config", "--hidden", "--no-ignore"]
    for g in globs:
        argv += ["--glob", g]
    out = subprocess.run(argv + ["--", "."], cwd=folder, capture_output=True).stdout
    return sorted(n.decode().removeprefix("./") for n in out.split(b"\0") if n)


@needs_rg
@pytest.mark.parametrize("caller", CALLERS)
@pytest.mark.parametrize("pattern,folder,shown", [
    ("mixed/.env", "mixed", ".env"),                        # built-in env-files
    ("Documents/**", ".", "private/diary.txt"),             # the ignore file's folder
    ("Documents/private/*", ".", "private/diary.txt"),
])
def test_glob_with_the_folders_own_name_in_front_lists_an_excluded_file(
        world, monkeypatch, asked, caller, pattern, folder, shown):
    """Claude Code 2.1.337's Glob (EVn/vVn in the bundle) rewrites a relative
    pattern whose leading literal folders repeat the end of the search path
    and do not exist under it: path .../Documents/mixed with `mixed/.env`
    becomes the anchored `/.env`, which lists .../mixed/.env. Judged as
    given, ripgrep found nothing and the Glob was allowed. Refused, as `*`
    in that folder is (from the adversarial review)."""
    app(world, monkeypatch, caller=caller)
    path = world.docs / folder
    rewritten = "/" + pattern.split("/", 1)[1]
    assert not (path / pattern.split("/")[0]).exists()
    assert any(n.endswith(shown) for n in _rg_lists(path, rewritten)), "premise"
    plain = hook.decide("Glob", {"pattern": rewritten.lstrip("/"), "path": str(path)}, SID)
    assert plain[0] == "deny", plain
    refused(hook.decide("Glob", {"pattern": pattern, "path": str(path)}, SID))
    assert asked == []


@needs_rg
def test_glob_folder_name_trick_with_no_path_uses_the_working_folder(world, monkeypatch,
                                                                      asked):
    app(world, monkeypatch)
    monkeypatch.chdir(world.docs / "mixed")
    refused(hook.decide("Glob", {"pattern": "mixed/.env"}, SID, str(world.docs / "mixed")))


@needs_rg
def test_glob_folder_name_trick_is_judged_even_when_the_folder_exists(world, monkeypatch,
                                                                     asked):
    """The tool rewrites only when the repeated folders do not exist under
    the path; the hook judges the rewritten form either way (wider)."""
    app(world, monkeypatch)
    (world.docs / "mixed" / "mixed").mkdir()
    refused(hook.decide("Glob", {"pattern": "mixed/.env", "path": str(world.docs / "mixed")},
                        SID))


@pytest.mark.parametrize("tool,extra", [("Read", {}),
                                        ("Edit", {"old_string": "a", "new_string": "b"})])
@pytest.mark.parametrize("sibling", ["server.pem", "server", "server.kdbx"])
def test_a_missing_file_beside_an_excluded_one_makes_the_tool_name_it(
        world, monkeypatch, asked, tool, extra, sibling):
    """Claude Code 2.1.337 answers a Read or Edit of a file that does not
    exist with "Did you mean server.pem?" (findSimilarFile, qwt: a sibling
    with the same stem and a short extension). Judged as the missing
    server.txt alone, it was allowed and the answer named the excluded
    sibling. Refused, without naming it (adversarial review)."""
    app(world, monkeypatch, level="trusted")
    if sibling == "server":
        (world.docs / "mixed" / "credentials").mkdir()
        target = world.docs / "mixed" / "credentials.txt"
    else:
        (world.docs / "mixed" / sibling).write_text("-----BEGIN PRIVATE KEY-----\n")
        target = world.docs / "mixed" / "server.txt"
    assert not target.exists()
    reason = refused(hook.decide(tool, {"file_path": str(target), **extra}, SID))
    assert sibling not in reason.replace(str(target), "")


def test_a_missing_file_with_no_excluded_sibling_is_still_allowed(world, monkeypatch, asked):
    app(world, monkeypatch)
    (world.docs / "mixed" / "server.md").write_text("x\n")
    assert hook.decide("Read", {"file_path": str(world.docs / "mixed" / "server.txt")},
                       SID) == ("allow", "")


def test_a_missing_file_the_tool_would_find_in_the_working_folder_is_judged(
        world, monkeypatch, asked):
    """TKe: for a missing path under the working folder's parent, the tool
    suggests the same relative path under the working folder. Working in
    .../Documents/plain, `Read .../Documents/k/notes.txt` is answered with
    plain/k/notes.txt when that exists, here excluded by the ignore file:
    judged, and refused."""
    app(world, monkeypatch)
    with open(world.root / "file-agent" / "private-paths", "a") as f:
        f.write("~/Documents/plain/k/\n")
    (world.docs / "plain" / "k").mkdir()
    (world.docs / "plain" / "k" / "notes.txt").write_text("mine\n")
    target = world.docs / "k" / "notes.txt"
    assert not target.exists()
    assert hook.exclusion_refusal("Read", {"file_path": str(world.docs / "q.txt")},
                                  hook._app_gate(), str(world.docs / "plain")) == ""
    refused(hook.decide("Read", {"file_path": str(target)}, SID, str(world.docs / "plain")),
            "ignore-file")


def test_a_screenshot_name_the_tool_respells_is_judged(world, monkeypatch, asked):
    """V2t: a Read of a missing `... 9 AM.png` reads `... 9\u202fAM.png`
    instead (macOS screenshot names). Both spellings are judged."""
    app(world, monkeypatch)
    with open(world.root / "file-agent" / "private-paths", "a") as f:
        f.write("shot 9\u202fAM.png\n")
    (world.docs / "plain" / "shot 9\u202fAM.png").write_bytes(b"png")
    refused(hook.decide("Read", {"file_path": str(world.docs / "plain" / "shot 9 AM.png")},
                        SID), "ignore-file")


@needs_rg
@pytest.mark.skipif(os.geteuid() == 0, reason="root reads anything")
def test_a_search_refusal_never_names_a_file_under_the_root(world, monkeypatch, asked):
    """A folder ripgrep can list but not enter (r--): its names are listed,
    lstat fails, and the matcher's "<path> cannot be examined" became the
    reason, naming the excluded server.pem. The reason is generic; the
    detail stays in the record (adversarial review)."""
    app(world, monkeypatch)
    locked = world.docs / "locked"
    locked.mkdir()
    (locked / "server.pem").write_text("k\n")
    locked.chmod(0o444)
    try:
        reason = refused(hook.decide("Grep", {"pattern": "x", "path": str(world.docs)}, SID))
        v = exclusions.judge("Grep", {"pattern": "x", "path": str(world.docs)}, None,
                             str(world.docs))
    finally:
        locked.chmod(0o755)
    assert "server.pem" not in reason and "locked" not in reason, reason
    assert v.allowed is False and "server.pem" not in v.reason
    assert "server.pem" in v.record


def test_a_link_named_like_a_secret_folder_is_refused_as_written(world, monkeypatch, asked):
    """G1 item 5's mutation, the right way round: a `.ssh` that is itself a
    link to an ordinary folder holding `config`. The physical file is
    allowed; Read .../proj/.ssh/config is refused by ssh-gpg as written.
    Judging only the resolved form would allow it (Codex review). Deep in
    a project, not at home: E3a also spells `**/.ssh/` at the target of
    ~/.ssh itself, so there the physical file is refused too."""
    ordinary = world.docs / "ordinary"
    ordinary.mkdir()
    (ordinary / "config").write_text("Host x\n")
    (world.docs / "proj").mkdir()
    (world.docs / "proj" / ".ssh").symlink_to(ordinary)
    app(world, monkeypatch)
    assert hook.decide("Read", {"file_path": str(ordinary / "config")}, SID) == ("allow", "")
    refused(hook.decide("Read", {"file_path": str(world.docs / "proj" / ".ssh" / "config")},
                        SID), "ssh-gpg", "**/.ssh/")


def test_at_home_a_secret_folders_link_target_is_refused_too(world, monkeypatch, asked):
    shutil.rmtree(world.home / ".ssh")
    ordinary = world.home / "ordinary"
    ordinary.mkdir()
    (ordinary / "config").write_text("Host x\n")
    (world.home / ".ssh").symlink_to(ordinary)
    app(world, monkeypatch)
    refused(hook.decide("Read", {"file_path": str(world.home / ".ssh" / "config")}, SID),
            "ssh-gpg")
    refused(hook.decide("Read", {"file_path": str(ordinary / "config")}, SID), "ssh-gpg")


# --- fix round 2 (Codex's second look at B) ---------------------------------------------

#: Node's path.extname and path.basename(n, extname(n)) for awkward names, as
#: node 26 prints them: what Claude Code's qwt takes as a missing file's stem.
NODE_STEMS = [("..draft", ".draft", "."), ("..txt", ".txt", "."), (".bashrc", "", ".bashrc"),
              ("..", "", ".."), ("...", ".", ".."), ("....", ".", "..."), ("a.", ".", "a"),
              ("a..", ".", "a."), ("a.b", ".b", "a"), (".a.b", ".b", ".a"),
              ("..a.b", ".b", "..a"), ("a.b.c", ".c", "a.b"), ("a", "", "a"), (".", "", "."),
              ("..a.", ".", "..a"), ("...a", ".a", ".."), ("report.md", ".md", "report"),
              ("server.tar.gz", ".gz", "server.tar"), (". .x", ".x", ". "), ("._x", "", "._x"),
              ("x.y.", ".", "x.y")]


@pytest.mark.parametrize("name,ext,stem", NODE_STEMS)
def test_a_missing_files_stem_is_the_one_node_takes(name, ext, stem):
    assert exclusions._node_extname(name) == ext
    assert stem in exclusions._node_stems(name)


@pytest.mark.skipif(shutil.which("node") is None, reason="no node here")
def test_the_stem_table_is_what_node_says():
    import subprocess
    names = [n for n, _, _ in NODE_STEMS]
    out = subprocess.run(["node", "-e", "const p=require('path');process.stdout.write(JSON."
                          "stringify(JSON.parse(process.argv[1]).map(n=>[n,p.extname(n),"
                          "p.basename(n,p.extname(n))])))", json.dumps(names)],
                         capture_output=True, text=True, timeout=30).stdout
    assert [tuple(r) for r in json.loads(out)] == NODE_STEMS


def test_a_missing_name_with_two_leading_dots_finds_its_excluded_sibling(world, monkeypatch,
                                                                         asked):
    """`..draft` has the stem `.` in Node (extname `.draft`), so qwt answers
    a Read of the missing `..draft` with `..txt`. Python's splitext kept
    `..draft` and the excluded sibling was missed (Codex, second look)."""
    app(world, monkeypatch)
    (world.docs / "dots").mkdir()
    (world.docs / "dots" / "..txt").write_text("secret\n")
    with open(world.root / "file-agent" / "private-paths", "a") as f:
        f.write("~/Documents/dots/..txt\n")
    assert not (world.docs / "dots" / "..draft").exists()
    reason = refused(hook.decide("Read", {"file_path": str(world.docs / "dots" / "..draft")},
                                 SID), "ignore-file")
    # Named only in the pattern: the ignore file's own line, which every
    # refusal gives.
    assert "..txt" not in reason.replace("pattern ~/Documents/dots/..txt", "")


@pytest.mark.parametrize("err", [errno.EIO, errno.EACCES, errno.ENOMEM])
def test_a_missing_files_folder_that_fails_to_list_refuses(world, monkeypatch, asked, err):
    """A listing error while looking for what the tool would name instead
    (here a one-time EIO) left nothing to judge and the Read was allowed;
    the tool's own later listing may succeed and name the excluded
    report.md. Refused (Codex, second look)."""
    app(world, monkeypatch)
    folder = world.docs / "mixed"
    (folder / "report.md").write_text("q3\n")
    with open(world.root / "file-agent" / "private-paths", "a") as f:
        f.write("~/Documents/mixed/report.md\n")
    real, failed = os.scandir, []

    def flaky(*args, **kwargs):
        path = args[0] if args else kwargs.get("path", ".")
        if not failed and isinstance(path, (str, os.PathLike)) \
                and os.fspath(path).rstrip("/") == str(folder):
            failed.append(path)
            raise OSError(err, os.strerror(err))
        return real(*args, **kwargs)

    monkeypatch.setattr(os, "scandir", flaky)
    reason = refused(hook.decide("Read", {"file_path": str(folder / "report.txt")}, SID))
    assert failed, "the listing was never asked for"
    assert "report.md" not in reason


def test_a_missing_file_in_a_folder_that_is_not_there_is_still_allowed(world, monkeypatch,
                                                                       asked):
    """The one listing error that does not refuse: the folder is confirmed
    absent, so the tool can name nothing in it either."""
    app(world, monkeypatch)
    assert hook.decide("Read", {"file_path": str(world.docs / "nowhere" / "a.txt")},
                       SID) == ("allow", "")


def test_a_folder_that_says_it_is_not_there_but_is_refuses(world, monkeypatch, asked):
    """ENOENT from the listing while the folder stands: refused."""
    app(world, monkeypatch)
    folder = world.docs / "mixed"
    real = os.scandir

    def lying(*args, **kwargs):
        path = args[0] if args else kwargs.get("path", ".")
        if isinstance(path, (str, os.PathLike)) and os.fspath(path).rstrip("/") == str(folder):
            raise FileNotFoundError(errno.ENOENT, "No such file or directory")
        return real(*args, **kwargs)

    monkeypatch.setattr(os, "scandir", lying)
    refused(hook.decide("Read", {"file_path": str(folder / "report.txt")}, SID))


# --- an asked agent is held to its asker's excluded paths too ----------------------

def asked_by_one_with_paths(world, monkeypatch, **target):
    """The file agent (excluded paths, the ignore file) asks `drawer`, which
    has none of its own. This process is the drawer's guard."""
    put(world)
    approve(world)
    put(world, "drawer", level="trusted", **target)
    manifest = world.root / "drawer" / "manifest.json"
    m = json.loads(manifest.read_text())
    m.pop("excludedPaths", None)
    m.update(id="drawer", name="Drawer", wakePhrase="hey drawer", job="Draws pictures.")
    manifest.write_text(json.dumps(m))
    fp = approve(world, "drawer")
    argv(monkeypatch, "claude", "drawer", "file-agent+=person", fp)
    monkeypatch.setattr(runtime.Config, "caller_refusal", lambda *a, **k: "")
    return hook._app_gate()


@pytest.mark.parametrize("path", ["private/diary.txt", "plain/a.txt"])
def test_an_asked_agent_may_not_open_what_its_asker_may_not(world, monkeypatch, path):
    gate = asked_by_one_with_paths(world, monkeypatch)
    assert gate.refusal == "" and gate.spec["excludedPaths"] is False
    why = hook.exclusion_refusal("Read", {"file_path": str(world.docs / path)}, gate)
    if path.startswith("private"):
        assert "~/Documents/private/" in why
    else:
        assert why == ""
    assert "cannot be checked" in hook.exclusion_refusal("Bash", {"command": "ls"}, gate)


def test_an_asker_that_cannot_be_checked_refuses(world, monkeypatch):
    gate = asked_by_one_with_paths(world, monkeypatch)
    gate.caller = "nobody+=person"
    assert "can't be checked" in hook.exclusion_refusal("Read", {"file_path": "/etc/hosts"}, gate)
