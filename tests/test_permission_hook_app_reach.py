"""What a called application agent never reaches, and the notes and skills
its hook judges for it (NCO fix round 1, from the adversarial and Codex
reviews of 65a7729).

- **Out of reach** (reach_refusal): a session another agent asked for reads,
  searches and changes nothing in the saved chats, another agent's folder or
  the crew folders (crew, typed, try, the command file), at every level,
  Trusted through Trusted included, with no excludedPaths and whatever its
  manifest declares. Refused, never asked, with one audit line. A search
  rooted at or above one of them is refused whatever its filters. Its own
  folder, and every place else, read as before; the person's own sessions
  are not touched by it.
- **The crew note** (_caller_shell_note, CREW_WORDS, _crew_dirs): a declared
  shell for a caller puts up a card every time (G1 item 4); the card says
  the command could pass work between agents whenever it names Agent Voice
  or its runtime folder at all, and for each spelling the reviews found.
- **Skills** (skill_refusal): an application agent loads only the skills its
  manifest names (and its own, `agentvoice:<its id>`), for the person and
  every caller, at every level.

The agent is the recorded one (tests/fixtures/app-agents/claude/
crew-out-refused.json: the example web agent with notes and a shell), here
also given `read` or `edit` or a skill as a test needs, called by the
Trusted main agent. No `claude` runs.
"""
from __future__ import annotations

import json

import pytest

import audit
import permission_hook as hook
from test_app_support_claude_crew_out import REC, probe
from test_app_support_claude_turns import no_card, run_hook, world  # noqa: F401


#: What is behind the refusal of both tools by name.
pytestmark = pytest.mark.usefixtures("searches_judged")

CREW_NOTE = ("this command could pass work between agents as if you had, "
             "stepping round the Crew map")
SHELL = {"tool": "shell", "what": "Runs commands."}
EDIT = {"tool": "edit", "paths": ["~/Documents/**"], "what": "Writes files in Documents."}


def words(w, caller="main"):
    return ["claude", "web-agent", caller, w.fp]


def answer(got) -> tuple[str, str]:
    out = got["hookSpecificOutput"]
    return out["permissionDecision"], out.get("permissionDecisionReason", "")


def audit_lines() -> list[dict]:
    try:
        return [json.loads(x) for x in audit.log_path().read_text().splitlines()]
    except OSError:
        return []


def reader(w, **changed):
    """The recorded agent with `read` and `edit` too (one declared folder),
    Trusted, called by the Trusted main agent, no excludedPaths."""
    probe(w, tools=["web", "shell", "read", "edit"],
          changes=[*REC["manifest_changed"]["changes"], EDIT], **changed)
    assert "excludedPaths" not in json.loads(
        (w.root / "web-agent" / "manifest.json").read_text())


# --- 1. out of reach -----------------------------------------------------------------

PLACES = {
    "a saved chat": lambda: hook.DATA_DIR / "chats" / "0123456789abcdef.json",
    "the crew origin": lambda: hook.RUNTIME_DIR / "crew" / "origin" / "theo.json",
    "a crew inbox": lambda: hook.RUNTIME_DIR / "crew" / "inbox" / "theo.jsonl",
    "the call socket": lambda: hook.RUNTIME_DIR / "crew" / "calls.sock",
    "the typed folder": lambda: hook.RUNTIME_DIR / "typed" / "1.msg",
    "the try folder": lambda: hook.RUNTIME_DIR / "try" / "1.req",
    "the command file": lambda: hook.RUNTIME_DIR / "command",
    "another agent's notes": lambda: hook.AGENTS_DIR / "theo" / "notes" / "x.md",
    "a note only some agents read": lambda: hook.COMMUNAL_DIR / "shared-notes" / "x.md",
    "another agent's skill copy": lambda: hook.DATA_DIR / "agent-plugins" / "theo-" / "x",
}


def calls_on(path) -> list[tuple[str, dict]]:
    p = str(path)
    return [("Read", {"file_path": p}), ("NotebookRead", {"notebook_path": p}),
            ("Grep", {"pattern": "x", "path": p}), ("Glob", {"pattern": "*", "path": p}),
            ("Glob", {"pattern": p}), ("Write", {"file_path": p, "content": "x"}),
            ("Edit", {"file_path": p, "old_string": "a", "new_string": "b"}),
            ("WebFetch", {"url": "file://" + p, "prompt": "x"})]


@pytest.mark.parametrize("place", sorted(PLACES))
def test_a_trusted_called_agent_reaches_none_of_them_by_any_tool(world, monkeypatch, capsys,
                                                                 no_card, place):
    """Refused, not asked, at Trusted through Trusted, whatever the tool,
    with one audit line each. Mutation: in decide(), the `if why:` under
    `why = reach_refusal(tool_name, tool_input, gate, cwd)` made `if False:`
    and the reads are allowed (the writes go on to `not declared`)."""
    reader(world)
    for tool, inp in calls_on(PLACES[place]()):
        before = len(audit_lines())
        decision, reason = answer(run_hook(monkeypatch, capsys, world, words(world), tool, inp))
        assert decision == "deny" and reason.startswith("agentvoice: out of reach: main asked "
                                                        "for this, and "), (tool, reason)
        assert reason.endswith("Nothing was run.")
        new = audit_lines()[before:]
        assert [(x["tool"], x["decision"], x["how"], x["caller"]) for x in new] == [
            (tool, "deny", "refused", "main")], (tool, new)


@pytest.mark.parametrize("root", ["data", "runtime", "agents", "runtime parent",
                                  "communal"])
def test_a_search_rooted_above_them_is_refused_whatever_its_filters(world, monkeypatch, capsys,
                                                                   no_card, root):
    """A search whose folder holds the saved chats, the agents' folders or
    the crew folders, by `path` or by an absolute Glob pattern's fixed
    part, a glob filter or not. Mutation: make _holds_reach return "" and
    this fails."""
    reader(world)
    base = {"data": hook.DATA_DIR, "runtime": hook.RUNTIME_DIR, "agents": hook.AGENTS_DIR,
            "communal": hook.COMMUNAL_DIR,
            "runtime parent": hook.RUNTIME_DIR.parent}[root]
    for tool, inp in (("Grep", {"pattern": "x", "path": str(base)}),
                      ("Grep", {"pattern": "x", "path": str(base), "glob": "*.md"}),
                      ("Glob", {"pattern": "**/*.json", "path": str(base)}),
                      ("Glob", {"pattern": str(base) + "/**/*"}),
                      ("Glob", {"pattern": "agentvoice/cr*/*",
                                "path": str(hook.RUNTIME_DIR.parent)})):
        decision, reason = answer(run_hook(monkeypatch, capsys, world, words(world), tool, inp))
        # Or refused a step earlier, once an agent has been started: the runtime
        # folder also holds the prompts (permission_hook.private_store_check).
        assert decision == "deny" and "search" in reason and (
            "out of reach" in reason or "what your agents are told" in reason), (tool, inp)


def test_a_relative_path_is_judged_in_the_folder_the_tool_runs_in(world, monkeypatch, capsys,
                                                                 no_card):
    """`inbox/theo.jsonl` read in the crew folder (the hook's input `cwd`).
    Mutation: drop `folders.append(cwd)` in reach_refusal and this fails."""
    reader(world)
    payload = {"tool_name": "Read", "tool_input": {"file_path": "inbox/theo.jsonl"},
               "session_id": "", "cwd": str(hook.RUNTIME_DIR / "crew")}
    import io
    import sys
    monkeypatch.setattr(sys, "argv", ["permission_hook.py", *words(world)])
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(payload)))
    hook.main()
    decision, reason = answer(json.loads(capsys.readouterr().out))
    assert decision == "deny" and "out of reach" in reason and "crew" in reason


def test_a_link_to_them_is_judged_where_it_ends(world, monkeypatch, capsys, no_card):
    reader(world)
    (hook.RUNTIME_DIR / "crew" / "inbox").mkdir(parents=True, exist_ok=True)
    link = world.home / "Documents" / "box"
    link.symlink_to(hook.RUNTIME_DIR / "crew" / "inbox")
    for tool, inp in (("Read", {"file_path": str(link / "theo.jsonl")}),
                      ("Grep", {"pattern": "x", "path": str(link)}),
                      ("Write", {"file_path": str(link / "theo.jsonl"), "content": "x"})):
        decision, reason = answer(run_hook(monkeypatch, capsys, world, words(world), tool, inp))
        assert decision == "deny" and "out of reach" in reason, tool


def test_a_file_url_is_judged_as_its_path(world, monkeypatch, capsys, no_card):
    """Mutation: drop the `file:` branch in reach_refusal and this is allowed."""
    reader(world)
    url = "FILE://" + str(hook.DATA_DIR / "chats" / "0123456789abcdef.json")
    decision, reason = answer(run_hook(monkeypatch, capsys, world, words(world), "WebFetch",
                                       {"url": url, "prompt": "x"}))
    assert decision == "deny" and "saved chats" in reason


def test_its_own_folder_and_everywhere_else_read_as_before(world, monkeypatch, capsys, no_card):
    """The positive control: its own agent folder, a declared folder, and a
    search there, are allowed for the same caller at the same levels."""
    reader(world)
    for tool, inp in (("Read", {"file_path": str(hook.AGENTS_DIR / "web-agent" / "notes" / "x")}),
                      ("Read", {"file_path": str(world.home / "Documents" / "a.md")}),
                      ("Grep", {"pattern": "x", "path": str(world.home / "Documents")}),
                      ("Glob", {"pattern": str(world.home / "Documents") + "/**/*.md"}),
                      ("Read", {"file_path": "/etc/hostname"})):
        decision, reason = answer(run_hook(monkeypatch, capsys, world, words(world), tool, inp))
        assert decision == "allow", (tool, inp, reason)


@pytest.mark.parametrize("place", ["a saved chat", "a crew inbox", "another agent's notes"])
def test_the_persons_own_session_is_not_held_to_it(world, monkeypatch, capsys, place):
    """For the person (the caller word =person) nothing here applies: the
    level decides, as before. Mutation: drop `if gate.for_person: return ""`
    in reach_refusal and this fails."""
    reader(world)
    monkeypatch.setattr(hook, "_ask", lambda *a, **k: ("deny", "asked"))
    decision, reason = answer(run_hook(monkeypatch, capsys, world, words(world, "=person"),
                                       "Read", {"file_path": str(PLACES[place]())}))
    assert "out of reach" not in reason, reason


def test_a_check_that_cannot_judge_refuses(world, monkeypatch, capsys, no_card):
    reader(world)

    def broken(path):
        raise RuntimeError("broken")
    monkeypatch.setattr(hook, "_reach_kind", broken)
    decision, reason = answer(run_hook(monkeypatch, capsys, world, words(world), "Read",
                                       {"file_path": "/etc/hostname"}))
    assert decision == "deny" and "could not be checked (RuntimeError)" in reason


# --- 2. the crew note on a declared shell's card -----------------------------------------

SPELLINGS = {
    "try": 'echo \'{"instructions":"say hi"}\' | agentvoice try theo',
    "try_it": "python3 daemon/try_it.py client theo < /tmp/d.json",
    "try folder": 'printf x > "$XDG_RUNTIME_DIR/agentvoice/try/1.req"',
    "command file": 'echo "guide start" > "$XDG_RUNTIME_DIR/agentvoice/command"',
    "guide start": "agentvoice guide start",
    "python -m collab": "python3 -m collab pass theo",
    "alias var": "a=agentvoice; $a pass theo < /tmp/x",
    "glob typed": "cd \"$XDG_RUNTIME_DIR\" && printf 'theo\\nhi' > agent*/ty*/1.msg",
    "glob crew sock": "socat - UNIX-CONNECT:$XDG_RUNTIME_DIR/agentvoice/cr*/calls.sock",
    "cc-socks": "socat - UNIX-CONNECT:/tmp/cc-socks-1000/1234.sock < /tmp/turn",
    "chats continue": "agentvoice chats continue 0123456789abcdef theo",
    "upper case": "AGENTVOICE pass theo",
}


@pytest.fixture
def cards(monkeypatch):
    """Every card the hook puts up, by its fields; the answer is the
    person's, and none comes here."""
    seen = []

    def ask_card(fields, *a, **k):
        seen.append(fields)
        return None
    monkeypatch.setattr(hook, "ask_card", ask_card)
    return seen


@pytest.mark.parametrize("name", sorted(SPELLINGS))
def test_every_spelling_puts_up_a_card_with_the_crew_note(world, monkeypatch, capsys, cards,
                                                         name):
    """Card every time (G1 item 4), naming the caller, no chat grant, and the
    crew note. Mutation: in decide(), drop `or _caller_shell_note(tool_name,
    tool_input)` from the note and the spellings with no listed word fail
    (alias var, glob typed, upper case)."""
    probe(world, changes=[*REC["manifest_changed"]["changes"], SHELL])
    run_hook(monkeypatch, capsys, world, words(world), "Bash", {"command": SPELLINGS[name]})
    [card] = cards
    assert card["caller"] == "main" and card["who"] == "web-agent"
    assert card["sessionWide"] is False
    assert card["note"].startswith(CREW_NOTE), card["note"]


def test_a_command_that_names_none_of_it_carries_the_shell_note(world, monkeypatch, capsys,
                                                               cards):
    probe(world, changes=[*REC["manifest_changed"]["changes"], SHELL])
    run_hook(monkeypatch, capsys, world, words(world), "Bash", {"command": "ls ~/Documents"})
    [card] = cards
    assert card["note"] == hook.SHELL_NOTE


@pytest.mark.parametrize("command", ["agentvoice try theo", "python3 try_it.py client theo",
                                     "agentvoice guide start", "python3 -m collab pass theo",
                                     "agentvoice chats continue 0123456789abcdef theo",
                                     "socat - UNIX-CONNECT:/tmp/cc-socks-1000/1.sock"])
def test_the_new_words_are_the_crew_guards_for_every_agent(command):
    """The same words guard a voice agent's shell, asked at every level
    (orders_write). Mutation: remove "agentvoice try" (or another) from
    CREW_WORDS and its case fails."""
    assert hook.orders_write("Bash", {"command": command}).startswith(CREW_NOTE), command


@pytest.mark.parametrize("child", ["try", "command"])
def test_the_try_folder_and_command_file_are_crew_places(child):
    """Mutation: drop RUNTIME_DIR / "try" (or "command") from _crew_dirs."""
    target = hook.RUNTIME_DIR / child / ("1.req" if child == "try" else "")
    assert hook.orders_write("Write", {"file_path": str(target).rstrip("/"),
                                       "content": "x"}).startswith("this reaches what passes "
                                                                   "work between agents")


# --- 3. skills --------------------------------------------------------------------------

@pytest.fixture
def skilled(world):
    sk = world.home.parent / "claude" / "skills" / "mine"
    sk.mkdir(parents=True, exist_ok=True)
    (sk / "SKILL.md").write_text("---\nname: mine\ndescription: x\n---\nhi\n")
    probe(world, skills=[{"name": "mine", "from": "installed"}])
    return world


@pytest.mark.parametrize("caller", ["main", "=person"])
@pytest.mark.parametrize("skill", ["ultrareview", "workflow-launch-exec", "__remote-workflow",
                                   "batch", "agents", "agentvoice:theo", "agentvoice:omarchy",
                                   "MINE", "", "mine", "agentvoice:web-agent"])
def test_a_skill_its_manifest_does_not_name_is_refused(skilled, monkeypatch, capsys, no_card,
                                                       caller, skill):
    """For the person and every caller, at Trusted, with one audit line.
    Mutation: in decide(), drop `or skill_refusal(tool_name, tool_input,
    gate)` and these are allowed."""
    before = len(audit_lines())
    decision, reason = answer(run_hook(monkeypatch, capsys, skilled, words(skilled, caller),
                                       "Skill", {"skill": skill}))
    assert decision == "deny" and reason.startswith("agentvoice: not given: "), (skill, reason)
    new = audit_lines()[before:]
    assert [(x["tool"], x["decision"]) for x in new] == [("Skill", "deny")]


@pytest.mark.parametrize("skill", ["agentvoice:mine"])
def test_its_own_skills_load(skilled, monkeypatch, capsys, no_card, skill):
    """The manifest's installed skill as its plugin folder packages it (SK):
    its bare name would be some other skill of that name, and nothing is
    its own under its id that its manifest does not name."""
    decision, reason = answer(run_hook(monkeypatch, capsys, skilled, words(skilled), "Skill",
                                       {"skill": skill}))
    assert decision == "allow", (skill, reason)


def test_a_skill_call_that_names_nothing_readable_is_refused(skilled, monkeypatch, capsys,
                                                             no_card):
    for inp in ({}, {"skill": 7}, {"skill": None}):
        decision, _ = answer(run_hook(monkeypatch, capsys, skilled, words(skilled), "Skill", inp))
        assert decision == "deny", inp


def test_a_search_with_no_path_starts_in_the_folder_the_tool_runs_in(world, monkeypatch, capsys,
                                                                     no_card):
    """Grep and Glob with no `path`, run in the crew folder or above the
    saved chats (the hook's input `cwd`). Mutation: in reach_refusal, pass
    `os.getcwd()` to _search_base instead of `folder or os.getcwd()` and
    this fails."""
    import io
    import sys
    reader(world)
    for tool, inp, here in (("Grep", {"pattern": "x"}, hook.RUNTIME_DIR / "crew"),
                            ("Glob", {"pattern": "*.jsonl"}, hook.RUNTIME_DIR / "crew"),
                            ("Glob", {"pattern": "chats/*.json"}, hook.DATA_DIR),
                            ("Grep", {"pattern": "x", "path": "chats"}, hook.DATA_DIR)):
        payload = {"tool_name": tool, "tool_input": inp, "session_id": "", "cwd": str(here)}
        monkeypatch.setattr(sys, "argv", ["permission_hook.py", *words(world)])
        monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(payload)))
        hook.main()
        decision, reason = answer(json.loads(capsys.readouterr().out))
        assert decision == "deny" and "out of reach" in reason, (tool, inp, here)


# --- 4. NCO fix round 2: no pattern escapes, no argument skipped ------------------------

def chats_from(folder) -> str:
    """The saved chats, spelled relative to `folder` (with `..`)."""
    import os
    return os.path.relpath(hook.DATA_DIR / "chats", folder)


def escaping(w) -> dict:
    docs = w.home / "Documents"
    chats = hook.DATA_DIR / "chats"
    return {
        ".. from a declared folder": ("Glob", {"path": str(docs),
                                               "pattern": chats_from(docs) + "/*.json"}),
        ".. from a neutral folder": ("Glob", {"path": "/etc",
                                              "pattern": chats_from("/etc") + "/*.json"}),
        ".. with no path": ("Glob", {"pattern": chats_from(w.work) + "/*.json"}),
        "absolute, ignoring path": ("Glob", {"path": str(docs), "pattern": str(chats) + "/*"}),
        "starting with ~": ("Glob", {"pattern": "~/" + chats_from(w.home) + "/*.json"}),
        "**/ then crew, above the data folder": (
            "Glob", {"path": str(hook.RUNTIME_DIR.parent), "pattern": "**/crew/**"}),
        "**/ then chats, above the data folder": (
            "Glob", {"path": str(hook.DATA_DIR.parent), "pattern": "**/chats/*.json"}),
        "a narrow pattern under a root above them": (
            "Glob", {"path": str(hook.DATA_DIR), "pattern": "notes/*.md"}),
        "an absolute brace alternative": (
            "Glob", {"path": str(docs), "pattern": "{*.md," + str(chats) + "/*}"}),
        "a nested brace alternative": (
            "Glob", {"path": str(docs), "pattern": "{a,{b," + str(chats) + "}}/*"}),
        ".. after a wildcard": ("Glob", {"path": str(docs),
                                         "pattern": "*/../" + chats_from(docs) + "/*"}),
        "**/.. climbing": ("Glob", {"path": str(docs), "pattern": "**/../../x/*"}),
        ".? after a wildcard": ("Glob", {"path": str(docs), "pattern": "*/.?/x/*"}),
        "Grep glob, absolute": ("Grep", {"pattern": "x", "path": str(docs),
                                         "glob": str(chats) + "/*.json"}),
        "Grep glob, ..": ("Grep", {"pattern": "x", "path": str(docs),
                                   "glob": chats_from(docs) + "/*.json"}),
        "Grep glob, ~": ("Grep", {"pattern": "x", "path": str(docs),
                                  "glob": "~/" + chats_from(w.home) + "/*"}),
    }


ESCAPES = [".. from a declared folder", ".. from a neutral folder", ".. with no path",
           "absolute, ignoring path", "starting with ~", "**/ then crew, above the data folder",
           "**/ then chats, above the data folder", "a narrow pattern under a root above them",
           "an absolute brace alternative", "a nested brace alternative", ".. after a wildcard",
           "**/.. climbing", ".? after a wildcard", "Grep glob, absolute", "Grep glob, ..",
           "Grep glob, ~"]


def run_in(monkeypatch, capsys, w, tool, inp, cwd, caller="main"):
    import io
    import sys
    payload = {"tool_name": tool, "tool_input": inp, "session_id": "", "cwd": str(cwd)}
    monkeypatch.setattr(sys, "argv", ["permission_hook.py", *words(w, caller)])
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(payload)))
    hook.main()
    return answer(json.loads(capsys.readouterr().out))


@pytest.mark.parametrize("case", ESCAPES)
def test_no_search_pattern_escapes_the_judging(world, monkeypatch, capsys, no_card, case):
    """The given root and every folder its pattern stands for are judged,
    `..` and `~` resolved first, braces expanded, a climb after a wildcard
    refused. Mutations, each in _search_roots / _glob_bases: `roots = [root]`
    made `roots = []` (the narrow pattern under a root above them is
    allowed); `roots.extend(_glob_bases(root, pattern))` dropped (the `..`,
    absolute, `~`, brace and Grep-glob cases are allowed); the climb's
    `raise _Unjudged(...)` made `pass` (the climbing cases are allowed);
    _braces returning `[pattern]` (the brace cases are allowed)."""
    reader(world)
    tool, inp = escaping(world)[case]
    decision, reason = run_in(monkeypatch, capsys, world, tool, inp, world.work)
    assert decision == "deny" and "out of reach" in reason, (case, reason)


@pytest.mark.parametrize("tool,inp", [
    ("Glob", {"pattern": "**/*.md", "path": "~/Documents"}),
    ("Glob", {"pattern": "../Documents/*.md", "path": "~/Documents"}),
    ("Glob", {"pattern": "{a,b}/*.md", "path": "~/Documents"}),
    ("Glob", {"pattern": "~/Documents/**/*.md"}),
    ("Grep", {"pattern": "x", "path": "~/Documents", "glob": "*.{md,txt}"})])
def test_a_pattern_that_stays_where_it_may_still_searches(world, monkeypatch, capsys, no_card,
                                                          tool, inp):
    reader(world)
    decision, reason = run_in(monkeypatch, capsys, world, tool, inp, world.work)
    assert decision == "allow", (inp, reason)


def other(w) -> str:
    return str(hook.DATA_DIR / "chats" / "0123456789abcdef.json")


#: For each tool APP_BUILTINS gives (read and edit), every argument that
#: names a file or folder, each the only one naming a saved chat.
def per_argument(w) -> list[tuple[str, str, dict]]:
    chat, docs = other(w), str(w.home / "Documents")
    note = docs + "/a.md"
    chats = str(hook.DATA_DIR / "chats")
    return [
        ("Read", "file_path", {"file_path": chat}),
        ("Write", "file_path", {"file_path": chat, "content": "x"}),
        ("Edit", "file_path", {"file_path": chat, "old_string": "a", "new_string": "b"}),
        ("MultiEdit", "file_path", {"file_path": chat,
                                    "edits": [{"old_string": "a", "new_string": "b"}]}),
        ("MultiEdit", "edits", {"file_path": note, "edits": [
            {"old_string": "a", "new_string": "b"},
            {"file_path": chat, "old_string": "a", "new_string": "b"}]}),
        ("NotebookRead", "notebook_path", {"notebook_path": chat}),
        ("NotebookEdit", "notebook_path", {"notebook_path": chat, "new_source": "x"}),
        ("Glob", "path", {"pattern": "*", "path": chats}),
        ("Glob", "pattern", {"pattern": chats + "/*"}),
        ("Grep", "path", {"pattern": "x", "path": chats}),
        ("Grep", "glob", {"pattern": "x", "path": docs, "glob": chats + "/*"}),
        ("Read", "any other", {"file_path": note, "notebook_path": chat}),
        ("Grep", "any other", {"pattern": "x", "path": docs, "paths": [chat]}),
    ]


@pytest.mark.parametrize("n", range(13))
def test_every_argument_that_names_a_place_is_checked(world, monkeypatch, capsys, no_card, n):
    """Mutations: drop the list branch of _places' walk (MultiEdit's edits
    and Grep's `paths` are allowed); `roots.extend(...)` dropped (Grep's
    glob is allowed); the walk limited to PLACE_ARGS's keys (`any other`
    is allowed)."""
    reader(world)
    tool, arg, inp = per_argument(world)[n]
    decision, reason = run_in(monkeypatch, capsys, world, tool, inp, world.work)
    assert decision == "deny" and "out of reach" in reason, (tool, arg, reason)


def test_the_table_covers_every_argument_of_every_tool_it_knows(world):
    """Each tool APP_BUILTINS gives for reading and editing is in PLACE_ARGS,
    and each of its place arguments has a case above."""
    from adapters.claude_code import ClaudeCode
    known = {*ClaudeCode.APP_BUILTINS["read"], *ClaudeCode.APP_BUILTINS["edit"]}
    assert set(hook.PLACE_ARGS) == known
    covered = {(t, a) for t, a, _ in per_argument(world)}
    assert {(t, a) for t, args in hook.PLACE_ARGS.items() for a in args} <= covered


def test_what_a_tool_writes_or_searches_for_is_not_a_place(world, monkeypatch, capsys, no_card):
    """Free text naming a saved chat is not a reach. Mutation: drop `key not
    in texts` in _places' walk and these are refused."""
    reader(world)
    chat, note = other(world), str(world.home / "Documents" / "a.md")
    for tool, inp in (("Write", {"file_path": note, "content": chat}),
                      ("Edit", {"file_path": note, "old_string": chat, "new_string": chat}),
                      ("Grep", {"pattern": chat, "path": str(world.home / "Documents")})):
        decision, reason = run_in(monkeypatch, capsys, world, tool, inp, world.work)
        assert decision == "allow", (tool, reason)


@pytest.mark.parametrize("bad", [["/etc/hostname"], {"p": "/etc/hostname"}, 7, None, True],
                         ids=["list", "dict", "number", "null", "bool"])
def test_a_place_argument_that_is_not_text_refuses(world, monkeypatch, capsys, no_card, bad):
    """Present but not text: refused, never skipped. Mutation: drop the
    `for key in named:` check in _places and these are not refused as out
    of reach."""
    reader(world)
    for tool, args in hook.PLACE_ARGS.items():
        for arg in args:
            inp = {"file_path": "/etc/hostname"} if "file_path" not in args else {}
            inp = {"pattern": "*"} if tool in hook.SEARCHES else inp
            inp[arg] = bad
            decision, reason = run_in(monkeypatch, capsys, world, tool, inp, world.work)
            assert decision == "deny" and "out of reach" in reason and "not text" in reason, (
                tool, arg, reason)


def test_a_tool_it_does_not_know_is_judged_by_every_text_argument(world, monkeypatch, capsys,
                                                                 no_card):
    """WebFetch, the crew's notes tools and Bash are not in PLACE_ARGS: any
    text argument at any depth that resolves to a saved chat refuses.
    Mutation: in _places, return before the walk for a tool not in
    PLACE_ARGS and these are allowed (or put up a card)."""
    reader(world)
    chat = other(world)
    rel = chats_from(world.work) + "/0123456789abcdef.json"
    for tool, inp in (("WebFetch", {"url": "https://example.com/", "prompt": chat}),
                      ("WebFetch", {"url": "https://example.com/", "prompt": "x",
                                    "more": {"a": [rel]}}),
                      (hook.CREW_PREFIX + "notes_read", {"name": chat}),
                      (hook.CREW_PREFIX + "notes_write", {"name": "x.md", "content": "x",
                                                          "also": rel}),
                      ("Bash", {"command": "ls", "description": chat})):
        decision, reason = run_in(monkeypatch, capsys, world, tool, inp, world.work)
        assert decision == "deny" and "out of reach" in reason, (tool, inp, reason)


def plugin_copy(owner: str):
    return hook.DATA_DIR / "agent-plugins" / f"{owner}-0123456789abcdef0123"


def test_another_agents_skill_copy_is_out_of_reach_on_its_own(world, monkeypatch, capsys,
                                                              no_card):
    """Read, Write and Glob of theo's copy under agent-plugins, with _foreign
    made to answer no: still refused, as another agent's skills. Mutation:
    drop `if _plugin_copy_not_mine(r):` and its return in _reach_kind and
    these are allowed (or refused as something else)."""
    reader(world)
    copy = plugin_copy("theo")
    (copy / "skills" / "x").mkdir(parents=True)
    (copy / "skills" / "x" / "SKILL.md").write_text("x")
    monkeypatch.setattr(hook, "_foreign", lambda path: False)
    skill = str(copy / "skills" / "x" / "SKILL.md")
    for tool, inp in (("Read", {"file_path": skill}),
                      ("Write", {"file_path": skill, "content": "x"}),
                      ("Glob", {"pattern": "**/*", "path": str(copy)}),
                      ("Glob", {"pattern": str(copy) + "/**/SKILL.md"})):
        decision, reason = run_in(monkeypatch, capsys, world, tool, inp, world.work)
        assert decision == "deny" and "out of reach" in reason, (tool, reason)
        assert "another agent's skills" in reason or "search" in reason, (tool, reason)


def test_its_own_skill_copy_still_reads(world, monkeypatch, capsys, no_card):
    reader(world)
    copy = plugin_copy("web-agent")
    (copy / "skills").mkdir(parents=True)
    for tool, inp in (("Read", {"file_path": str(copy / "skills" / "SKILL.md")}),
                      ("Glob", {"pattern": "**/*", "path": str(copy)})):
        decision, reason = run_in(monkeypatch, capsys, world, tool, inp, world.work)
        assert decision == "allow", (tool, reason)


MARKER = "zz-Marker-Q7-ultrareview"


@pytest.mark.parametrize("caller", ["main", "=person"])
def test_the_skill_refusal_quotes_nothing_the_call_sent(skilled, monkeypatch, capsys, no_card,
                                                        caller):
    """A fixed sentence, and an audit line of fixed fields only. Mutation:
    put `{name[:80]}` back in skill_refusal's reason and this fails."""
    before = len(audit_lines())
    raw_before = audit.log_path().read_text() if audit.log_path().exists() else ""
    decision, reason = answer(run_hook(monkeypatch, capsys, skilled, words(skilled, caller),
                                       "Skill", {"skill": MARKER, "args": MARKER}))
    assert decision == "deny"
    assert reason == ("agentvoice: not given: its manifest does not name the skill this call "
                      "asks for. An application agent uses only the tools its approved "
                      "manifest gives it. Nothing was run.")
    [line] = audit_lines()[before:]
    assert set(line) <= {"at", "kind", "from", "to", "caller", "tool", "decision", "how",
                         "level"}
    assert line["tool"] == "Skill" and line["decision"] == "deny"
    assert MARKER.casefold() not in audit.log_path().read_text()[len(raw_before):].casefold()
