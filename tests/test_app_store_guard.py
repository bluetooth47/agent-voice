"""No agent reads or writes what the person chose, or the file index, by any
route (the app agents v2 contract, section 6): permission_hook's
private_store_check, straight after the trash check."""
from __future__ import annotations

import json
import os
import shutil
import sys

import permission_hook as hook
import pytest
import shell_reader
from app2help import FIX, approve, fp, hold_everything, make, ready, write


#: What is behind the refusal of both tools by name.
pytestmark = pytest.mark.usefixtures("searches_judged")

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


#: What agents list every day, from a project: never a question.
EVERY_DAY = ["*", "**", "**/*", "*.py", "**/*.py", "src/*.py", "src/**/*.py", "src/**", "src/main.py",
             "main.py", "proj/**", "./src/*.py", "src/", "../proj/*.md", "**/*.{ts,tsx}", "{src,tests}/**/*.py",
             "**/test_*.py", "**/*test*", "*.{js,jsx,ts,tsx,json,md}", "src/[a-m]*.py", "v[0-9].txt",
             "file?.txt", ".github/**/*.yml", "**/.env*", "**/package.json", "docs/**/README.md",
             "!*.pyc", "!node_modules/**", "HERE/*.py", "HERE/**/*.md", "HERE/src/main.py", "HERE/",
             "HERE", "HERE/{src,docs}/**", "a (copy)/*.txt", "with space/*.py", "caf\u00e9/*.md",
             "app/[id]/page.tsx", "**/node_modules/**/index.js", "a,b/*.txt"]


@pytest.mark.parametrize("where", ["path", "cwd"])
@pytest.mark.parametrize("pattern", EVERY_DAY)
def test_an_ordinary_listing_stays_free(world, monkeypatch, asked, pattern, where):
    proj = world.home / "Projects" / "proj"
    (proj / "src").mkdir(parents=True)
    args = {"pattern": pattern.replace("HERE", str(proj))}
    if where == "path":
        args["path"] = str(proj)
    else:
        monkeypatch.chdir(proj)
    voice(world, monkeypatch, "trusted")
    assert hook.decide("Glob", args, SID, str(proj)) == ("allow", "")
    app(world, monkeypatch)
    assert hook.decide("Glob", args, SID, str(proj))[0] == "allow"
    assert asked == []


@pytest.mark.parametrize("args", [
    {"pattern": "Projects/**/*.py"}, {"pattern": "Documents/*.md"}, {"pattern": "*/README.md"},
    {"pattern": "~/Projects/**/*.py"}, {"pattern": "~/Downloads/*"}, {"pattern": "**/*.qml"}])
def test_an_ordinary_listing_from_home_stays_free(world, monkeypatch, asked, args):
    voice(world, monkeypatch, "trusted")
    (world.home / "Projects").mkdir(exist_ok=True)
    assert hook.decide("Glob", {**args, "path": str(world.home)}, SID) == ("allow", "")


@pytest.mark.parametrize("pattern", [
    "src/!*.py", "{*.py,!test_*.py}", "HERE/!README.md", "HERE/src/!(test).py", "x@(y/*", "x+(y/*",
    "a\\\\b/*", "\\[draft\\]*.svg", "{{a,b},c}/*", "{a,b", "a}/*", "[!a]*.py", "[^a]*", "*[{]*", "[a",
    "a]", "*/../*", "src/**.py", "[ab]{**/a,b}", "a//b/*", "a/./b*", "{/etc,src}/*", "{~/x,src}/*", " *.py", "*.py\u200b", "a\nb",
    "HERE/!{a/b}", "~/!{a/b}", "~/!{a}/b", "~/{!a,b}", "{" + ",".join("ab" * 40) + "}", "a/" * 70 + "*"])
def test_a_form_that_is_not_read_is_refused_with_the_reason(world, monkeypatch, asked, pattern):
    """Whatever it might list, and wherever: guessing at these is how five
    reviews got past. Mutation: drop any one raise in glob_reach.parse."""
    proj = world.home / "Projects" / "proj"
    (proj / "src").mkdir(parents=True)
    args = {"pattern": pattern.replace("HERE", str(proj)), "path": str(proj)}
    for who in (lambda: voice(world, monkeypatch, "trusted"), lambda: app(world, monkeypatch)):
        who()
        d, why = hook.decide("Glob", args, SID)
        assert d == "deny" and "cannot be told" in why, (d, why)
    assert asked == []


def test_a_check_out_of_time_is_a_refusal(world, monkeypatch, asked):
    """Mutation: drop the raise in _in_time, or _start_clock from decide()."""
    voice(world, monkeypatch, "trusted")
    call = ("Glob", {"pattern": "*.py", "path": str(world.home / "work")}, SID)
    assert hook.decide(*call)[0] == "allow"
    monkeypatch.setattr(hook, "PLACES_BUDGET_S", 0.0)
    d, why = hook.decide(*call)
    assert d == "deny" and "too long to check" in why
    # And after a card, by when the hook began.
    monkeypatch.setattr(hook, "PLACES_BUDGET_S", 10.0)
    app(world, monkeypatch)
    hook.decide(*call)
    # A test that ran the hook's main() in this process leaves its start behind.
    monkeypatch.setattr(hook, "_HOOK_STARTED", None)
    assert hook._no_longer(*call[:2]) == ""
    monkeypatch.setattr(hook, "_HOOK_STARTED", hook.time.monotonic() - hook.PLACES_LATEST_S)
    assert "too long to check" in hook._no_longer(*call[:2])


def test_a_folder_is_looked_for_every_way_it_may_be_opened(tmp_path):
    """Past a link two dots are two places, and an accent may be composed on
    the way. Mutation: drop any of the three from places()."""
    import glob_reach
    assert glob_reach.places("/a/l/../cafe\u0301") == [
        "/a/l/../cafe\u0301", "/a/cafe\u0301", "/a/caf\u00e9"]


def test_the_most_a_listing_can_ask_for_is_answered_in_time(world, monkeypatch, asked):
    """Every bound at once, really run: 64 patterns of 60 folders that are all
    there, over a store with thousands of files, from two folders to run in."""
    import time
    deep = world.home / "work"
    os.makedirs(deep / ("a/" * 60))
    (world.home / "l").symlink_to(deep)
    for n in range(6000):
        (world.data / "app-index" / f"{n}").write_text("")
    voice(world, monkeypatch, "trusted")
    monkeypatch.setattr(hook, "PLACES_BUDGET_S", 3.0)
    for path in (deep, f"{world.home}/l/a/..", world.home):
        for end in ("{" + ",".join(f"q{n}" for n in range(64)) + "}", "**/**/**/q*z", "*?" * 400 + "zz", "*0" * 400 + "z"):
            began = time.monotonic()
            hook.decide("Glob", {"path": str(path), "pattern": ("" if end[0] == "*" else "a/" * 60) + end}, SID, str(world.home))
            assert time.monotonic() - began < 8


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


def test_a_store_that_cannot_be_looked_through_counts_as_reached(world, monkeypatch, asked):
    """And no program is asked: one missing, killed or wrong changes nothing."""
    import glob_reach
    app(world, monkeypatch)
    call = ("Glob", {"pattern": "**/*.qqq", "path": str(world.data)}, SID)
    assert hook.decide(*call)[0] == "allow"
    monkeypatch.setattr(glob_reach, "ENTRIES_MAX", 0)
    assert hook.decide(*call)[0] == "deny"


@pytest.mark.parametrize("tool,args", [
    ("Glob", {"pattern": "copy.md"}), ("Glob", {"pattern": "*"}), ("Grep", {"pattern": "x"}),
    ("Read", {"file_path": "copy.md"}), ("Grep", {"pattern": "x", "path": "copy.md"})])
def test_another_name_for_a_file_in_the_trash_is_refused(world, monkeypatch, asked, tool, args):
    """Mutation: drop either check of a second name in trash_check."""
    note = world.data / "agents" / ".trash" / "old" / "note.md"
    note.parent.mkdir(parents=True)
    note.write_text("x")
    monkeypatch.setattr(hook, "AGENTS_DIR", world.data / "agents")
    monkeypatch.chdir(world.home / "work")
    os.link(note, "copy.md")
    voice(world, monkeypatch, "trusted")
    d, why = hook.decide(tool, args, SID)
    assert d == "deny" and "another name" in why, (d, why)
    assert hook.decide("Glob", {"pattern": "*.py"}, SID)[0] == "allow"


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
    daemon = pathlib.Path(hook.__file__).parent
    here = {p.stem for shape in ("app*.py", "held_*.py", "agy_*.py") for p in daemon.glob(shape)} \
        | {"callerword"}
    here -= {"appschemas"}      # two pieces of text and no code
    known = shell_reader.MODULES | shell_reader.COMMON      # appsettings.json is .NET's too
    assert here <= known, here - known
    for name in here - {"appagents"}:
        assert hook._MODULE.search(f"-m {name}") and hook._STORE_MODULES.search(f"{name}.py")
    # `hold` is a word of anybody's: only where Agent Voice's code is in reach.
    assert "hold" in shell_reader.COMMON and not hook._STORE_MODULES.search("hold.py")


def test_the_agents_own_grants_do_not_reach_its_choices(world, monkeypatch, asked):
    """A real format 2 agent, by the tools it has."""
    shutil.rmtree(world.saved)
    ready(world, "file-agent")
    monkeypatch.setattr(sys, "argv", ["permission_hook.py", "claude", "file-agent", "=person",
                                      fp(world, "file-agent")])
    for way in ("read", "write", "list", "search", "search-above"):
        tool, args = calls(world, "app-agents")[way]
        assert hook.decide(tool, args, SID)[0] == "deny"
