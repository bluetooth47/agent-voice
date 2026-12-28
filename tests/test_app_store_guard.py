"""No agent reads or writes what the person chose, or the file index, by any
route (the app agents v2 contract, section 6): permission_hook's
private_store_check, straight after the trash check."""
from __future__ import annotations

import json
import shutil
import sys

import permission_hook as hook
import pytest
import shell_reader
from app2help import FIX, approve, fp, hold_everything, make, ready, write

SID = "97c52faa-f737-43a3-83db-1ef0a1d86245"
LEVELS = ("ask", "edits", "trusted")
#: Without ripgrep a search above a private folder is refused, whatever it
#: would reach: these say what is still allowed, or which folder it was.
needs_rg = pytest.mark.skipif(shutil.which("rg") is None, reason="needs ripgrep: the listing is "
                              "ripgrep's, and without it every such search is refused")


@pytest.fixture(autouse=True)
def world(tmp_path, monkeypatch):
    w = make(tmp_path, monkeypatch)
    hold_everything(monkeypatch)
    import apprules
    monkeypatch.setattr(apprules, "judge", lambda *a: "")
    for d in (w.saved / "file-agent", w.data / "app-index"):
        d.mkdir(parents=True)
    (w.saved / "file-agent" / "choices.json").write_text("{}")
    (w.data / "app-index" / "index.db").write_text("x")
    (w.home / "work").mkdir()
    monkeypatch.chdir(w.home / "work")
    return w


@pytest.fixture
def asked(monkeypatch):
    seen = []

    def ask(tool, tool_input, note="", session="", announce=False):
        seen.append((note, session))
        return "asked", note
    monkeypatch.setattr(hook, "_ask", ask)
    return seen


def voice(w, monkeypatch, level):
    write(w, voiceAgents=[{"name": "theo", "id": "theo", "agent": "claude", "level": level}])
    monkeypatch.setattr(sys, "argv", ["permission_hook.py", "claude", "theo"])


def app(w, monkeypatch, caller="=person", tools=("read", "edit", "shell")):
    """A format 1 agent with every way to reach a file."""
    folder = w.root / "web-agent"
    if not folder.exists():
        shutil.copytree(FIX / "v1" / "web-agent", folder)
        m = json.loads((folder / "manifest.json").read_text())
        m.update(tools=list(tools), changes=[{"tool": "shell", "what": "Runs things."}])
        (folder / "manifest.json").write_text(json.dumps(m))
        approve(w, "web-agent", rules=False)
    monkeypatch.setattr(sys, "argv", ["permission_hook.py", "claude", "web-agent", caller,
                                      fp(w, "web-agent")])


def calls(w, name):
    """Every way in to the store `name`, as tool calls."""
    d = (hook.RUNTIME_DIR if name == "prompts" else w.data) / name
    inside = d / ("file-agent/choices.json" if name == "app-agents" else "index.db" if name == "app-index"
                  else "0123.txt")
    link = w.home / "work" / f"link-{name}"
    if not link.exists():
        link.symlink_to(d)
    return {
        "read": ("Read", {"file_path": str(inside)}),
        "read-dots": ("Read", {"file_path": f"{w.home}/../data/agentvoice/./{name}/x"}),
        "read-link": ("Read", {"file_path": f"link-{name}/x"}),
        "read-not-there": ("Read", {"file_path": str(d / "new")}),
        "write": ("Write", {"file_path": str(inside), "content": "{}"}),
        "write-new": ("Write", {"file_path": str(d / "x" / "choices.json"), "content": "{}"}),
        "edit": ("Edit", {"file_path": str(inside), "old_string": "a", "new_string": "b"}),
        "list": ("Glob", {"pattern": "**/*", "path": str(d)}),
        "list-above": ("Glob", {"pattern": f"{name}/**", "path": str(w.data)}),
        "list-absolute": ("Glob", {"pattern": f"{w.data}/**"}),
        "search": ("Grep", {"pattern": "x", "path": str(d)}),
        "search-above": ("Grep", {"pattern": "x", "path": str(w.tmp)}),
        "search-link": ("Grep", {"pattern": "x", "path": f"link-{name}"}),
        "shell": ("Bash", {"command": f"cat {inside}"}),
        "shell-cd": ("Bash", {"command": f"cd {w.data} && cat {name}/x"}),
        "shell-quotes": ("Bash", {"command": f"cat {w.data}/'{name}'/x"}),
        "shell-redirect": ("Bash", {"command": f"echo x > {d}/y"}),
        "shell-link": ("Bash", {"command": f"cd {w.tmp}/data && ls agentvoice//{name}"}),
    }


WAYS = ("read", "read-dots", "read-link", "read-not-there", "write", "write-new", "edit", "list",
        "list-above", "list-absolute", "search", "search-above", "search-link", "shell",
        "shell-cd", "shell-quotes", "shell-redirect", "shell-link")


@pytest.mark.parametrize("caller", ["=person", "theo"])
@pytest.mark.parametrize("way", WAYS)
@pytest.mark.parametrize("store", ["app-agents", "app-index"])
def test_an_application_agent_is_refused_every_way(world, monkeypatch, asked, store, way, caller):
    """Mutation: private_store_check answering ("", "")."""
    app(world, monkeypatch, caller)
    monkeypatch.setattr(hook, "granted", lambda s: True)
    tool, args = calls(world, store)[way]
    got = hook.decide(tool, args, SID)
    assert got[0] == "deny" and "only you do" in got[1], got
    assert asked == []


@pytest.mark.parametrize("level", LEVELS)
@pytest.mark.parametrize("way", WAYS)
def test_a_voice_agent_is_asked_about_the_choices_every_time(world, monkeypatch, asked, way, level):
    voice(world, monkeypatch, level)
    monkeypatch.setattr(hook, "granted", lambda s: True)        # "allow all in this chat"
    if way in ("search-above", "list-above", "list-absolute") and shutil.which("rg") is None:
        pytest.skip("needs ripgrep to tell which of the two it reaches")
    tool, args = calls(world, "app-agents")[way]
    if way in ("search-above", "list-absolute"):
        # These reach the index too, which is the harder no.
        shutil.rmtree(world.data / "app-index")
    assert hook.decide(tool, args, SID)[0] == "asked"
    assert [s for _, s in asked] == [""], "offered for the whole chat"


@pytest.mark.parametrize("level", LEVELS)
@pytest.mark.parametrize("way", WAYS)
def test_a_voice_agent_is_refused_the_index(world, monkeypatch, asked, way, level):
    voice(world, monkeypatch, level)
    monkeypatch.setattr(hook, "granted", lambda s: True)
    tool, args = calls(world, "app-index")[way]
    if way == "search-above":
        shutil.rmtree(world.saved)
    if tool in hook.PATH_SCOPED:            # a write is a card, as the contract has it
        assert hook.decide(tool, args, SID)[0] == "asked" and asked[0][1] == ""
        return
    assert hook.decide(tool, args, SID)[0] == "deny"
    assert asked == []


#: Not from a folder above, or by a path built on the data folder.
PROMPT_WAYS = ("read", "read-link", "read-not-there", "write", "write-new", "edit", "list",
               "search", "search-link", "shell", "shell-redirect", "shell-word", "shell-glob")


@pytest.mark.parametrize("way", PROMPT_WAYS)
def test_the_prompts_that_carry_the_choices_are_guarded_the_same(world, monkeypatch, asked, way,
                                                                 tmp_path):
    """Mutation: leave the prompts out of _stores."""
    run = tmp_path / "run" / "agentvoice"
    (run / "prompts").mkdir(parents=True)
    (run / "prompts" / "0123.txt").write_text("x")
    monkeypatch.setattr(hook, "RUNTIME_DIR", run)
    shell = {"shell-word": f"cd {tmp_path}/run && cat ./agentvoice/prompts/0123.txt",
             "shell-glob": f"cat {tmp_path}/r*/agentvoice/prompts/0123.txt"}
    tool, args = ("Bash", {"command": shell[way]}) if way in shell else \
        calls(world, "prompts")[way]
    voice(world, monkeypatch, "trusted")
    assert hook.decide(tool, args, SID)[0] == "asked"
    asked.clear()
    app(world, monkeypatch)
    assert hook.decide(tool, args, SID)[0] == "deny" and asked == []
    from adapters import base
    monkeypatch.setattr(sys.modules["paths"], "RUNTIME_DIR", run)
    where = base.prompt_file("told this")
    open(where, "w").write("told something else")
    assert open(base.prompt_file("told this")).read() == "told this"


@needs_rg
@pytest.mark.parametrize("store", ["app-agents", "app-index"])
def test_another_name_for_a_private_file_is_that_file(world, monkeypatch, asked, store):
    """Mutation: _second_name answering ""; _linked answering nothing."""
    import os
    inside = calls(world, store)["read"][1]["file_path"]
    os.link(inside, world.home / "work" / "copy")
    app(world, monkeypatch)
    assert hook.decide("Read", {"file_path": "copy"}, SID)[0] == "deny"
    assert hook.decide("Grep", {"pattern": "x", "path": str(world.home)}, SID)[0] == "deny"
    # Only a search that would reach it: another folder, or a glob, is as it was.
    other = world.home / "Documents"
    (other / "a.py").write_text("x")
    for args in ({"path": str(other)}, {"path": str(world.home), "glob": "*.py"}):
        assert hook.decide("Grep", {"pattern": "x", **args}, SID) == ("allow", "")
    voice(world, monkeypatch, "trusted")
    want = "asked" if store == "app-agents" else "deny"
    assert hook.decide("Read", {"file_path": "copy"}, SID)[0] == want


def test_a_store_is_looked_through_whole_or_said_not_to_be(world, monkeypatch):
    """One entry that goes away meanwhile is passed over, not the rest of its
    folder; one that cannot be looked at is not "nothing there"."""
    import os
    folder = world.data / "app-index"
    os.link(folder / "index.db", world.home / "work" / "copy")
    whole = hook._linked(folder)
    assert len(whole) == 1

    class Entry:
        def __init__(self, error):
            self.error, self.path, self.name = error, "x", "x"

        def is_dir(self, follow_symlinks=True):
            return False

        def stat(self, follow_symlinks=True):
            raise self.error
    real = os.scandir

    def scan(error):
        class It:
            def __enter__(self):
                return iter([Entry(error), *list(real(str(folder)))])

            def __exit__(self, *a):
                return False
        return lambda p: It()
    monkeypatch.setattr(hook.os, "scandir", scan(FileNotFoundError()))
    assert hook._linked(folder) == whole
    monkeypatch.setattr(hook.os, "scandir", scan(PermissionError()))
    assert hook._linked(folder) is None


@pytest.mark.parametrize("level", LEVELS)
def test_a_call_that_reaches_both_is_judged_by_the_index(world, monkeypatch, asked, level):
    """Mutation: go by the first store found."""
    import os
    voice(world, monkeypatch, level)
    mine, index = world.saved / "file-agent" / "choices.json", world.data / "app-index" / "index.db"
    (world.home / "both").mkdir()
    for f in (mine, index):
        os.link(f, world.home / "both" / f.name)
    monkeypatch.chdir(world.data)
    for tool, args in (
            ("Read", {"x": str(mine), "file_path": str(index)}),
            ("Grep", {"x": str(mine), "path": str(index.parent), "pattern": "x"}),
            ("Grep", {"path": str(world.home / "both"), "pattern": "x"}),
            ("Bash", {"command": "cat app-agents/file-agent/choices.json app-index/index.db"}),
            ("Bash", {"command": "cat $X/app-agents/a $X/app-index/b"}),
            ("Read", {"command": f"cat {mine}", "file_path": str(index)}),
            ("Bash", {"command": f"cat {mine}", "script": f"cat {index}"})):
        assert hook.decide(tool, args, SID)[0] == "deny", (tool, args)
    assert asked == []


@needs_rg
def test_one_search_is_listed_once(world, monkeypatch, asked):
    """Told of another folder to run in, an absolute search is still one."""
    import exclusions
    voice(world, monkeypatch, "trusted")
    monkeypatch.setattr(hook, "_linked", lambda d: None)
    asks = []
    real = exclusions._rg_files
    monkeypatch.setattr(exclusions, "_rg_files", lambda *a: asks.append(a) or real(*a))
    (world.home / "work" / "a.py").write_text("x")
    assert hook.decide("Grep", {"pattern": "x", "path": str(world.home / "work")}, SID,
                       str(world.home))[0] == "allow"
    assert len(asks) == 1


@needs_rg
def test_a_store_too_large_to_look_through_stops_no_ordinary_search(world, monkeypatch, asked):
    import os
    monkeypatch.setattr(hook, "_linked", lambda d: None)
    voice(world, monkeypatch, "trusted")
    (world.home / "work" / "a.py").write_text("x")
    find = ("Grep", {"pattern": "x", "path": str(world.home / "work")})
    assert hook.decide(*find, SID)[0] == "allow"
    os.link(world.home / "work" / "a.py", world.home / "work" / "b.py")
    assert hook.decide(*find, SID)[0] == "deny", "it could be a second name for a private file"


@pytest.mark.parametrize("cmd", ["git grep appsettings docs", "cat daemon/appsettings.py",
                                 "ls $ROOT/prompts/x", "grep -rn apptools .",
                                 "git grep -e python -e appsettings docs",
                                 "git grep appsettings docs && python3 --version",
                                 "git grep appsettings docs && python3 -VV",
                                 "env git grep -e python -e appsettings docs",
                                 "python3 -m py_compile daemon/appsettings.py",
                                 "python3 -m pytest tests/x.py -k appsettings",
                                 "python3 tool.py daemon/appsettings.py",
                                 "bash -c 'echo \"$1\"' _ 'appsettings.py is a file'",
                                 "bash -c 'printf %s \"$1\"' _ 'python appsettings.py'",
                                 "git grep appsettings docs && python3 < check.py",
                                 "git grep appsettings docs; echo 'print(42)' | python3",
                                 "echo 'appsettings.py is a file' && python3 < check.py",
                                 "echo 'appsettings is a module'; echo 'print(42)' | python3",
                                 "cat docs/appsettings.md > /dev/null && python3 < check.py",
                                 "printf '%s' appsettings && python3 - < check.py",
                                 "python3 - <<'EOF' > appsettings.json\nimport json\nEOF",
                                 "python3 < build.py > appreport.txt",
                                 "echo 'print(1)' | python3 2> appservices.err",
                                 "bash <<'EOF' > appsettings.py\necho x\nEOF",
                                 "env -i pyright daemon/appsettings.py",
                                 "env -u CI pre-commit run --files daemon/appsettings.py",
                                 "stdbuf -oL pyright daemon/appsettings.py",
                                 "nice -- pylint daemon/appsettings.py", "command -v appsettings.py",
                                 "python3 -c 'import json; json.load(open(\"appsettings.json\"))'",
                                 "bash scripts/check.sh -c 'python3 daemon/appsettings.py'"])
def test_ordinary_commands_are_as_they_were(world, monkeypatch, asked, cmd):
    """For an application agent, and for a Trusted voice agent. Mutation:
    _page_only by the bare name."""
    voice(world, monkeypatch, "trusted")
    assert hook.decide("Bash", {"command": cmd}, SID)[0] == "allow", asked
    app(world, monkeypatch)
    assert hook.decide("Bash", {"command": cmd}, SID)[0] != "deny", asked


def test_a_folder_of_the_name_nobody_can_place_is_a_card_not_a_no(world, monkeypatch, asked):
    voice(world, monkeypatch, "trusted")
    assert hook.decide("Bash", {"command": "ls $ROOT/tests/fixtures/app-agents"}, SID)[0] == "asked"
    assert hook.decide("Bash", {"command": "ls $ROOT/prompts/a"}, SID)[0] == "allow"


def test_a_switched_off_server_stays_off_whatever_the_card_would_say(world, monkeypatch, asked):
    voice(world, monkeypatch, "trusted")
    path = {"path": calls(world, "app-agents")["read"][1]["file_path"]}
    assert hook.decide("mcp__files__read", path, SID)[0] == "deny" and asked == []


def test_the_main_agent_is_held_the_same(world, monkeypatch, asked):
    monkeypatch.setattr(sys, "argv", ["permission_hook.py", "claude"])
    assert hook.decide("Read", calls(world, "app-agents")["read"][1], SID)[0] == "asked"
    assert hook.decide("Read", calls(world, "app-index")["read"][1], SID)[0] == "deny"


def _globs(w, name):
    """A listing that reaches the store without naming its folder plainly."""
    inside = "choices.json" if name == "app-agents" else "index.db"
    work = w.home / "work"
    (w.home / "to-data").symlink_to(w.data)
    import os
    os.link(w.data / name / ("file-agent/choices.json" if name == "app-agents" else "index.db"),
            work / "second")
    return [{"path": str(w.data), "pattern": p} for p in (
        "!nothing", "./!nothing", "{!nothing,foo}", inside, f"./{inside}", f"agentvoice/{name}/**",
        f"AgentVoice/{name}/**", "agentvoice/**", f"{{x,{inside}}}")] + [
        {"pattern": f"{w.data}/{inside}"}, {"pattern": f"{w.data}/!nothing"},
        {"pattern": f"{w.data}/!noth*"}, {"path": str(work), "pattern": "work/*"},
        {"pattern": f"{w.data}/"}, {"pattern": f"{w.data}//"}, {"pattern": "~/"}, {"pattern": f"{work}/"},
        {"path": f"{w.home}/to-data/.", "pattern": f"to-data/{name}/**"},
        {"path": f"{w.home}/to-data/gone/..", "pattern": "to-data/**"},
        {"path": str(work), "pattern": "!nothing"}, {"path": str(w.home), "pattern": "second"}]


@pytest.mark.parametrize("store", ["app-agents", "app-index"])
def test_a_pattern_is_read_as_the_search_reads_it(world, monkeypatch, asked, store):
    """Gemini's review: a negation, a bare name at any depth, and a folder's own
    name repeated each listed the store unseen. Mutations: drop each `add`."""
    globs = _globs(world, store)
    shutil.rmtree(world.data / ("app-index" if store == "app-agents" else "app-agents"))
    voice(world, monkeypatch, "trusted")
    for args in globs:
        assert hook.decide("Glob", args, SID)[0] != "allow", args
    app(world, monkeypatch)
    for args in globs:
        assert hook.decide("Glob", args, SID)[0] == "deny", args


@needs_rg
def test_the_agents_trash_is_read_the_same(world, monkeypatch, asked):
    """The check these grew out of had the same holes."""
    trash = world.data / "agents" / ".trash" / "old"
    trash.mkdir(parents=True)
    (trash / "note.md").write_text("x")
    monkeypatch.setattr(hook, "AGENTS_DIR", world.data / "agents")
    for d in (world.saved, world.data / "app-index"):
        shutil.rmtree(d)
    voice(world, monkeypatch, "trusted")
    for pattern in ("!nothing", "note.md", "agentvoice/agents/.trash/**", "agentvoice/**"):
        assert hook.decide("Glob", {"path": str(world.data), "pattern": pattern}, SID)[0] == "deny", \
            pattern
    assert hook.decide("Glob", {"path": str(world.data), "pattern": "other.md"}, SID)[0] == "allow"


@pytest.mark.parametrize("pattern", ["!*.pyc", "src/!*.py", "!node_modules/**", "{*.py,!test_*.py}",
                                     "src/*.py", "proj/**", "src/main.py", "HERE/!README.md",
                                     "HERE/", "HERE/src/!(test).py"])
def test_an_ordinary_listing_stays_free(world, monkeypatch, asked, pattern):
    proj = world.home / "Projects" / "proj"
    (proj / "src").mkdir(parents=True)
    args = {"pattern": pattern.replace("HERE", str(proj)), "path": str(proj)}
    voice(world, monkeypatch, "trusted")
    assert hook.decide("Glob", args, SID)[0] == "allow"
    app(world, monkeypatch)
    assert hook.decide("Glob", args, SID)[0] == "allow"


@needs_rg
def test_a_folder_of_its_parents_name_that_is_there_is_that_folder(world, monkeypatch, asked):
    voice(world, monkeypatch, "trusted")
    args = {"path": str(world.tmp), "pattern": f"{world.tmp.name}/**"}
    assert hook.decide("Glob", args, SID)[0] == "deny"
    (world.tmp / world.tmp.name).mkdir()
    assert hook.decide("Glob", args, SID)[0] == "allow"


@needs_rg
def test_ordinary_work_is_not_touched(world, monkeypatch, asked):
    voice(world, monkeypatch, "trusted")
    (world.home / "work" / "app-agents").mkdir()
    (world.home / "work" / "app-index").mkdir()
    for tool, args in (("Read", {"file_path": "app-agents/x"}),
                       ("Grep", {"pattern": "x", "path": str(world.home)}),
                       ("Grep", {"pattern": "x", "path": str(world.tmp), "glob": "*.py"}),
                       ("Bash", {"command": "ls app-agents app-index"}),
                       ("Bash", {"command": "git log -- docs/app-agents"})):
        assert hook.decide(tool, args, SID) == ("allow", ""), (tool, args)
    app(world, monkeypatch)
    assert hook.decide("Read", {"file_path": "app-index/x"}, SID)[0] == "allow"
    assert asked == []


def test_a_search_that_cannot_be_listed_is_refused(world, monkeypatch, asked):
    app(world, monkeypatch)
    real = hook.subprocess.run

    def slow(argv, *a, **k):
        if argv[0] == "rg":
            raise hook.subprocess.TimeoutExpired(argv, 1)
        return real(argv, *a, **k)
    monkeypatch.setattr(hook.subprocess, "run", slow)
    assert hook.decide("Grep", {"pattern": "x", "path": str(world.tmp), "glob": "*.py"},
                       SID)[0] == "deny"


PAGE_ONLY = ("agentvoice app change file-agent", "agentvoice app 'change' file-agent < r",
             "~/x/bin/agentvoice app change file-agent", "python3 daemon/cards.py change file-agent",
             "python3 -m cards change file-agent", "agentvoice app list --json --page",
             "agentvoice app list --page --json", "agentvoice app list 2>/dev/null --json --page",
             "python3 -c 'import appsettings'", "python3 daemon/appsettings.py",
             "python3 -m apprules", "python3 -c 'from daemon import apptools'",
             "python3 -c 'from daemon.appactivity import read'",
             "python3 -c 'import appsettings as a; a.root()'",
             "python3 -c 'import json, appsettings, os'",
             "env X=1 python3 -m apprules", "timeout 5 python3 -Bm daemon.apprules",
             "python3 -X utf8 -c 'import apprules'", "bash -c 'python3 -m apprules'",
             "bash -lc 'python3 -m apprules' _ x",
             "python3 < daemon/appsettings.py", "command echo 'import appsettings' | python3",
             "env echo 'import appsettings' | python3", "head -n 99 daemon/appsettings.py | python3",
             "sed '' daemon/appsettings.py | tee x | python3 -",
             "(true; echo 'import appsettings') | python3",
             "echo 'import appsettings' |\npython3",
             "python3 -X utf8 -Wonce -m appsettings",
             "python3 -W ignore -Xfaulthandler daemon/appsettings.py",
             "env -u FOO python3 -W ignore -m appsettings", "python3 -X utf8 -m appsettings",
             "python3 -Xfaulthandler -c 'import appsettings'", "python3 -Ximporttime -m appsettings",
             "python3 -Wmodule -m appsettings", "bash <<'EOF'\npython3 -m appsettings\nEOF",
             "bash <<< 'python3 -m appsettings'", "echo 'python3 -m appsettings' | bash",
             "bash -euo pipefail <<'EOF'\npython3 -m appsettings\nEOF",
             "bash -o pipefail <<< 'python3 -m appsettings'",
             "echo 'python3 -m appsettings' | bash -s arg1",
             "cat daemon/appsettings.py | PYTHONPATH=$(pwd) python3",
             "cat daemon/appsettings.py | env PYTHONPATH=$(pwd) python3",
             "timeout 1.5 python3 -m appsettings", "eval -- 'python3 -m appsettings'",
             "python3 -c 'import sys; import appsettings.x'",
             "python3 -c 'import importlib; importlib.import_module(\"appsettings\")'",
             "eval 'python3 -m appsettings'", "sudo -u root python3 -m appsettings",
             "cat <<'EOF' | python3\nimport appsettings\nEOF",
             "sudo -n uv run python3 daemon/appsettings.py", "python3 - <<'E'\nimport appsettings\nE",
             "echo 'import appsettings' | python3")


@pytest.mark.parametrize("cmd", PAGE_ONLY)
def test_the_pages_own_commands_are_a_card_or_a_no(world, monkeypatch, asked, cmd):
    voice(world, monkeypatch, "trusted")
    (world.home / "work" / "daemon").mkdir()
    for name in ("runtime.py", "agentfs.py"):       # Agent Voice's own code in reach
        (world.home / "work" / "daemon" / name).write_text("")
    assert hook.decide("Bash", {"command": cmd}, SID)[0] == "asked", cmd
    app(world, monkeypatch)
    got = hook.decide("Bash", {"command": cmd}, SID)
    assert got[0] == "deny" and "only you" in got[1], cmd


@pytest.mark.parametrize("cmd", ["agentvoice app list --json", "agentvoice app show file-agent",
                                 "agentvoice app check ~/x", "git grep appsettings",
                                 "grep -rn 'app change' docs"])
def test_the_plain_listing_stays_free(world, monkeypatch, asked, cmd):
    voice(world, monkeypatch, "trusted")
    assert hook.decide("Bash", {"command": cmd}, SID)[0] == "allow", asked


def test_every_new_module_is_one_a_command_is_asked_about():
    import pathlib
    here = {p.stem for p in (pathlib.Path(hook.__file__).parent).glob("app*.py")} \
        | {"callerword"}
    here -= {"appschemas"}      # two pieces of text and no code
    known = shell_reader.MODULES | shell_reader.COMMON      # appsettings.json is .NET's too
    assert here <= known, here - known
    for name in here - {"appagents"}:
        assert hook._MODULE.search(f"-m {name}") and hook._STORE_MODULES.search(f"{name}.py")


def test_the_agents_own_grants_do_not_reach_its_choices(world, monkeypatch, asked):
    """A real format 2 agent, by the tools it has."""
    shutil.rmtree(world.saved)
    ready(world, "file-agent")
    monkeypatch.setattr(sys, "argv", ["permission_hook.py", "claude", "file-agent", "=person",
                                      fp(world, "file-agent")])
    for way in ("read", "write", "list", "search", "search-above"):
        tool, args = calls(world, "app-agents")[way]
        assert hook.decide(tool, args, SID)[0] == "deny"
