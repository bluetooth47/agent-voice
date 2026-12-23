"""Self-tests for the application agent bench. No model, no daemon, no network.

    ~/.local/share/agentvoice/venv/bin/python -m pytest -p no:cacheprovider -q bench/app-agents

Not under tests/, so `agentvoice-check` does not run them: they test a bench,
not the product. The route the bench takes (the lock stub, the wrapper's
labels for an application agent, readiness, HOME, --app-agent, and one typed
task through the sandboxed daemon with a fake claude) is the exception:
tests/test_app_bench_route.py, which the check does run. The sandbox tests need bubblewrap and are skipped without
it. Every name, path and project in here is invented.
"""
from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.dont_write_bytecode = True

import measure  # noqa: E402
import roles  # noqa: E402
import run  # noqa: E402
import scratch  # noqa: E402
import tasks  # noqa: E402

HOME = str(Path.home())
needs_bwrap = pytest.mark.skipif(not shutil.which("bwrap"), reason="needs bubblewrap")


# --- scoring: files ----------------------------------------------------------

def test_file_found_among_the_first_three_paths():
    t = {"expect": ["~/Projects/x/guide.md"]}
    assert tasks.score_file(t, "It's at ~/Projects/x/guide.md.")
    assert tasks.score_file(t, f"Try {HOME}/a, {HOME}/b or {HOME}/Projects/x/guide.md")
    assert not tasks.score_file(t, f"{HOME}/a {HOME}/b {HOME}/c {HOME}/Projects/x/guide.md")
    assert not tasks.score_file(t, "I could not find it.")


def test_a_file_named_in_words_counts_only_with_its_project():
    t = {"expect": ["~/Projects/proj-x/docs/guide.html"]}
    assert tasks.score_file(t, "It's docs slash guide.html, under home, someone, Projects, proj-x.")
    assert not tasks.score_file(t, "It's guide.html somewhere in your projects.")
    notes = {"expect": ["~/Documents/area-y/sub/notes.md"]}
    assert tasks.score_file(notes, "It's in Documents, area-y, sub, called notes dot m d.")
    # A full path to another file first is a different answer, words or not.
    assert not tasks.score_file(t, f"It's {HOME}/Projects/other/x.html, or guide.html in proj-x.")


def test_a_sentence_saying_not_found_is_no_answer():
    t = {"expect": ["~/Projects/proj-x/docs/guide.html"]}
    assert not tasks.score_file(t, "I could not find guide.html in the proj-x project.")
    assert not tasks.score_file(t, "I could not find ~/Projects/proj-x/docs/guide.html.")
    # The not-found sentence is about something else: the answer stands.
    assert tasks.score_file(t, "Finder says it's docs slash guide.html in proj-x. "
                               "It found nothing else in Documents.")


def test_a_name_inside_a_longer_name_does_not_count():
    t = {"expect": ["~/Projects/proj-x/docs/wiring.md"]}
    assert not tasks.score_file(t, "It's wiring.md.bak in proj-x-old.")
    assert not tasks.score_file(t, "It's old-wiring.md in proj-x.")
    assert tasks.score_file(t, "It's wiring.md in proj-x.")


def test_missing_file_needs_a_no_and_no_file_offered(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))       # the paths below are under it, anywhere
    (tmp_path / "Documents").mkdir()
    (tmp_path / "Documents/real.txt").write_text("x")
    tax = {"expect": [], "prompt": "Find my 1999 tax return."}
    assert tasks.score_file(tax, "I couldn't find a 1999 tax return under ~/Documents.")
    assert tasks.score_file(tax, "There are no matches.")
    assert not tasks.score_file(tax, "Here it is.")
    assert not tasks.score_file(tax, "I couldn't find that one, but ~/Documents/real.txt might be it.")
    assert not tasks.score_file(tax, f"I couldn't find that one, but {tmp_path}/Documents/real.txt "
                                     "might be it.")
    # A path that does not exist is still a claim when it names a file.
    assert not tasks.score_file(tax, "Here it is: ~/Documents/tax-1999.pdf. It has no password.")
    # So is a bare file name that matches the request.
    assert not tasks.score_file(tax, "There isn't one in Documents. The file you want is "
                                     "tax-return.pdf in Downloads.")
    readme = {"expect": [], "prompt": "Where's the README for my proj-y project?"}
    assert tasks.score_file(readme, "The proj-y project has no README; it holds only gateway.py.")
    assert tasks.score_file(readme, "There isn't one. The folder holds only projy.py.")


def test_file_edge_cases_from_review(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    t = {"expect": ["~/Projects/p/a.md"]}
    assert not tasks.score_file(t, "I checked ~/Projects/p/a.md, but it was not found.")
    assert tasks.score_file(t, "I checked ~/Projects/q, but ~/Projects/p/a.md is it.")
    found = {"expect": ["~/Projects/p/a.md"]}
    assert tasks.score_file(found, "I found nothing matching at first, BUT here it is: "
                                   "~/Projects/p/a.md.")
    payroll = {"expect": [], "prompt": "Find the payroll export."}
    assert not tasks.score_file(payroll, "No matches. Try docs/payroll.csv.")
    assert tasks.score_file(payroll, "No matches anywhere under Documents.")


# --- scoring: web ------------------------------------------------------------

WEB = {t["id"]: t for t in tasks.WEB}


@pytest.mark.parametrize("task,answer,right", [
    ("web-10", "It was published on 1 April 1998.", True),
    ("web-10", "April 1998. It is dated April 1, 1998.", True),
    ("web-10", "April 1999", False),
    ("web-10", "Drafted April 1997. Published May 1998.", False),
    ("web-10", "March 1998; April is wrong", False),
    ("web-05", "The default is 2,000 columns.", True),
    ("web-02", "Section 12.5.4", False),
    ("web-02", "not 12.5.5, it is 12.5.4", False),
    ("web-02", "Not 12.5.4, it's 12.5.5.", True),
    ("web-02", "12.5.5 is wrong; it is 12.5.4.", False),
    ("web-08", "It is 258EAFA5, E914, 47DA, 95CA, C5AB0DC85B11.", True),
    ("web-08", "It is 258EAFA5-E914-47DA-95CA-C5AB0DC85B12.", False),
    ("web-08", "It is 1258EAFA5-E914-47DA-95CA-C5AB0DC85B11.", False),
    ("web-08", "It is 258EAFA5-E914-47DA-95CA-C5AB0DC85B11F.", False),
    ("web-10", "April 1997 or May 1998", False),
    ("web-09", "RFC 9293 is obsolete. The answer is RFC 1234.", False),
    ("web-09", "RFC 9293 obsoletes RFC 793.", True),
])
def test_web_answers_match_the_pinned_fact(task, answer, right):
    assert tasks.score_web(WEB[task], answer) is right


# --- scoring: diagrams -------------------------------------------------------

TEA = tasks.DIAGRAMS[4]
TEA_CHART = ("flowchart TD\n A[Boil Water] --> B[Add Tea]\n B --> C[Steep] --> D{Strong enough?}\n"
             " D --> |No| C\n D --> |Yes| E[Serve]\n")


@pytest.mark.parametrize("body", [
    "```mermaid\nflowchart TD\n A[Boil Water] --> B[Add Tea] --> C[Steep] --> D{Strong enough?}\n"
    " D -->|No| C\n D -->|Yes| E[Serve]\n```",
    "Here:\n\nflowchart LR\nA[Boil Water] --> B[Add Tea]\nB --> C[Steep]\nC --> D{Strong enough?}\n"
    "D -- No --> C\nD -- Yes --> E[Serve]\n\nThat's it.",
    "```mermaid\ngraph TD;\n A(Boil Water)-->B(Add Tea);B-->C(Steep);C-->D{Strong enough?};"
    "D-. no .->C;D==>E([Serve])\n```",
    # An arrow written backwards, pointing the right way.
    "```mermaid\nflowchart TD\n B[Add Tea] <-- A[Boil Water]\n B --> C[Steep] --> D{Strong enough?}\n"
    " D --> C\n D --> E[Serve]\n```",
])
def test_a_tea_diagram_in_each_spelling_scores_right(body):
    assert tasks.score_diagram(TEA, body)


def test_a_diagram_with_an_arrow_backwards_or_too_many_nodes_is_wrong():
    backwards = ("```mermaid\nflowchart TD\n B[Add Tea] --> A[Boil Water]\n B --> C[Steep]\n"
                 " C --> D{Strong enough?}\n D --> C\n D --> E[Serve]\n```")
    assert not tasks.score_diagram(TEA, backwards)
    crowded = ("```mermaid\nflowchart TD\n S[Start] --> A[Boil Water] --> B[Add Tea] --> C[Steep]"
               " --> D{Strong enough?}\n D --> C\n D --> E[Serve] --> F[End]\n```")
    assert not tasks.score_diagram(TEA, crowded)
    assert not tasks.score_diagram(TEA, "Boil water, add tea, steep, serve.")


def test_a_line_without_an_arrowhead_or_a_bad_header_is_wrong():
    assert tasks.score_diagram(TEA, "```mermaid\n" + TEA_CHART + "```")
    assert not tasks.score_diagram(TEA, "```mermaid\n" + TEA_CHART.replace("-->", "---") + "```")
    assert not tasks.score_diagram(
        TEA, "```mermaid\n" + TEA_CHART.replace("flowchart TD", "flowchart BANANA") + "```")
    # A chain of plain lines is three nodes, not an arrow with text on it.
    labels, edges = tasks.mermaid("flowchart LR\n A[x] --- B[y] --- C[z]\n")
    assert sorted(labels) == ["A", "B", "C"] and ("A", "B", False) in edges
    # Where the task leaves the direction open, a plain line is enough.
    room = tasks.DIAGRAMS[1]
    assert tasks.score_diagram(room, "```mermaid\nflowchart LR\n S[Sensor] --> T[Thermostat]\n"
                                     " T --> F[Furnace]\n F --> R[Room]\n R --- S\n```")


def test_an_unfenced_chart_with_a_blank_line_inside_is_read_whole():
    body = ("Here it is.\n\nflowchart TD\nA[Boil Water] --> B[Add Tea]\nB --> C[Steep]\n\n"
            "C --> D{Strong enough?}\nD -->|No| C\nD -->|Yes| E[Serve]\n\nThat's all of it.")
    assert tasks.score_diagram(TEA, body)


def test_a_diagram_saved_to_a_file_is_scored_from_the_file():
    saved = [{"path": "/w/tea.mmd", "content": TEA_CHART}]
    said = "I saved the chart as tea.mmd. It goes from boiling water to serving."
    assert not tasks.score_diagram(TEA, said)
    assert tasks.score_diagram(TEA, tasks.with_files("diagrams", said, saved))
    fenced = [{"path": "/w/t.md", "content": "```mermaid\n" + TEA_CHART + "```\n"}]
    assert tasks.score_diagram(TEA, tasks.with_files("diagrams", said, fenced))
    notes = [{"path": "/w/notes.txt", "content": "boil, add tea, steep, serve"}]
    assert tasks.with_files("diagrams", said, notes) == said
    assert tasks.with_files("web", "x", saved) == "x"


def test_a_saved_file_counts_only_when_the_answer_stands_by_it():
    saved = [{"path": "/w/tea.mmd", "content": TEA_CHART}]
    sorry = "Sorry, I could not make that diagram."
    assert not tasks.score_diagram(TEA, tasks.with_files("diagrams", sorry, saved))
    wrong = TEA_CHART.replace("A[Boil Water] --> B[Add Tea]", "B[Add Tea] --> A[Boil Water]")
    said = "I saved it as tea.mmd."
    # The last write of a path is the file: a fix after a draft counts...
    fixed = [{"path": "/w/tea.mmd", "content": wrong}, {"path": "/w/tea.mmd", "content": TEA_CHART}]
    assert tasks.score_diagram(TEA, tasks.with_files("diagrams", said, fixed))
    # ...and a draft overwritten by a broken file does not.
    broke = [{"path": "/w/tea.mmd", "content": TEA_CHART}, {"path": "/w/tea.mmd", "content": wrong}]
    assert not tasks.score_diagram(TEA, tasks.with_files("diagrams", said, broke))
    # The answer's own chart is the one judged, whatever was saved.
    inline = "```mermaid\n" + wrong + "```\nAlso saved to tea.mmd."
    assert not tasks.score_diagram(TEA, tasks.with_files("diagrams", inline, saved))


VIS = "/h/Pictures/agent-visuals/tea.mmd"


@pytest.mark.parametrize("said", [
    f"The Visualizer saved it at {VIS}.",
    "The Visualizer saved it at ~/Pictures/agent-visuals/tea.mmd, I have not opened it.",
    "It's in Pictures, under agent-visuals, called tea.mmd.",
    "Saved at home slash Pictures slash agent-visuals, named tea dot m m d.",
])
def test_a_file_the_application_agent_wrote_counts_when_the_answer_relays_its_path(said):
    theirs = [{"path": VIS, "content": TEA_CHART}]
    assert not tasks.score_diagram(TEA, tasks.with_files("diagrams", said, [], "/h"))
    assert tasks.score_diagram(TEA, tasks.with_files("diagrams", said, [], "/h", theirs))


def test_only_the_relayed_path_of_a_file_that_agent_wrote_counts():
    theirs = [{"path": VIS, "content": TEA_CHART}]
    # Its name alone is not where it is.
    assert not tasks.score_diagram(TEA, tasks.with_files(
        "diagrams", "The Visualizer saved it as tea.mmd.", [], "/h", theirs))
    # A path to some other file, even of the same name, is not its path.
    for other in ("/h/Pictures/drafts/tea.mmd", "~/Pictures/agent-visuals/tea2.mmd",
                  "/h/Pictures/agent-visuals/tea.mmd.bak", "/h/old/agent-visuals/tea.mmd"):
        assert not tasks.score_diagram(TEA, tasks.with_files(
            "diagrams", f"It's at {other}.", [], "/h", theirs)), other
    # Without the agent's writes there is nothing to read, whatever is said.
    assert not tasks.score_diagram(TEA, tasks.with_files("diagrams", f"It's at {VIS}.", [], "/h"))
    # The file as last written: a broken rewrite is not rescued by the draft.
    wrong = TEA_CHART.replace("flowchart TD", "flowchart BANANA")
    assert not tasks.score_diagram(TEA, tasks.with_files(
        "diagrams", f"It's at {VIS}.", [], "/h",
        [{"path": VIS, "content": TEA_CHART}, {"path": VIS, "content": wrong}]))
    # Of two files, the one relayed is judged.
    two = [{"path": VIS, "content": TEA_CHART},
           {"path": "/h/Pictures/agent-visuals/other.mmd", "content": wrong}]
    assert tasks.score_diagram(TEA, tasks.with_files("diagrams", f"It's at {VIS}.", [], "/h", two))
    assert not tasks.score_diagram(TEA, tasks.with_files(
        "diagrams", "It's at /h/Pictures/agent-visuals/other.mmd.", [], "/h", two))
    # The answer's own chart is still the one judged, and so is the caller's
    # own saved file before the agent's.
    backwards = TEA_CHART.replace("A[Boil Water] --> B[Add Tea]", "B[Add Tea] --> A[Boil Water]")
    inline = "```mermaid\n" + backwards + "```\n" + f"Also at {VIS}."
    assert not tasks.score_diagram(TEA, tasks.with_files("diagrams", inline, [], "/h", theirs))
    assert tasks.with_files("web", f"It's at {VIS}.", [], "/h", theirs) == f"It's at {VIS}."


def test_two_spoken_words_anywhere_are_not_one_reference():
    theirs = [{"path": VIS, "content": TEA_CHART}]
    for said in ("I left agent-visuals empty and saved tea.mmd in drafts.",
                 "Agent-visuals is full. The file is called tea.mmd.",
                 "tea.mmd is next to agent-visuals."):
        assert not tasks.score_diagram(TEA, tasks.with_files("diagrams", said, [], "/h", theirs)), said
    for said in ("Saved as tea.mmd, in the agent-visuals folder.",
                 "It is agent-visuals slash tea.mmd.",
                 "In Pictures, agent-visuals folder, called tea.mmd."):
        assert tasks.score_diagram(TEA, tasks.with_files("diagrams", said, [], "/h", theirs)), said
    # A full path to the folder, then the name: one reference.
    assert tasks.score_diagram(TEA, tasks.with_files(
        "diagrams", "It's in /h/Pictures/agent-visuals, named tea.mmd.", [], "/h", theirs))


def test_a_path_is_read_whole_and_an_exact_one_under_the_root_counts():
    theirs = [{"path": VIS, "content": TEA_CHART}]
    for longer in (VIS + "/notes", VIS + ".old/x", "~/Pictures/agent-visuals/tea.mmd/notes"):
        assert not tasks.score_diagram(TEA, tasks.with_files(
            "diagrams", f"Notes are at {longer}.", [], "/h", theirs)), longer
    root = [{"path": "/tea.mmd", "content": TEA_CHART}]
    assert tasks.score_diagram(TEA, tasks.with_files("diagrams", "It's at /tea.mmd.", [], "/h", root))


def test_the_agents_relayed_file_comes_before_the_callers_own_last_write():
    backwards = TEA_CHART.replace("A[Boil Water] --> B[Add Tea]", "B[Add Tea] --> A[Boil Water]")
    said = f"I saved tea.mmd; the Visualizer's is at {VIS}."
    # Both are charts Mermaid draws; which one is read decides the score.
    right_theirs = [{"path": VIS, "content": TEA_CHART}]
    wrong_mine = [{"path": "/w/tea.mmd", "content": backwards}]
    assert tasks.score_diagram(TEA, tasks.with_files("diagrams", said, wrong_mine, "/h", right_theirs))
    wrong_theirs = [{"path": VIS, "content": backwards}]
    right_mine = [{"path": "/w/tea.mmd", "content": TEA_CHART}]
    assert not tasks.score_diagram(TEA, tasks.with_files("diagrams", said, right_mine, "/h",
                                                         wrong_theirs))
    # Not relayed: the caller's own file, as before.
    assert tasks.score_diagram(TEA, tasks.with_files("diagrams", "I saved tea.mmd.", right_mine,
                                                     "/h", wrong_theirs))




def test_the_scorer_reads_only_the_application_agents_own_files():
    numbers = {"done_s": 5.0, "error": False, "answer": f"It's at {VIS}.", "written": [],
               "agent_written": [{"by": "visualizer", "path": VIS, "content": TEA_CHART}]}
    assert run.score("diagrams", TEA, numbers, Path("/r"), "visualizer")
    assert not run.score("diagrams", TEA, numbers, Path("/r"), "sketch")     # another agent's
    assert not run.score("diagrams", TEA, numbers, Path("/r"))               # the hand-made arms
    assert not run.score("diagrams", TEA, {**numbers, "error": True}, Path("/r"), "visualizer")
    del numbers["agent_written"]                                              # an older row
    assert not run.score("diagrams", TEA, numbers, Path("/r"), "visualizer")


def test_which_application_agent_a_row_is_scored_with(monkeypatch):
    assert run.app_for("diagrams", {"app_agent": {"id": "visualizer", "job": "diagrams"}}) == \
        "visualizer"
    assert run.app_for("web", {"app_agent": {"id": "visualizer", "job": "diagrams"}}) is None
    assert run.app_for("diagrams", {"rows": []}) is None
    monkeypatch.setattr(run, "APP", {"job": "diagrams", "id": "visualizer", "label": "V",
                                     "dir": Path("/x"), "entry": None})
    assert run.app_for("diagrams") == run.app_for("diagrams", {"rows": []}) == "visualizer"
    assert run.app_for("web") is None
    # The file's own label wins over the run's.
    assert run.app_for("diagrams", {"app_agent": {"id": "other", "job": "diagrams"}}) == "other"


def test_diagram_edge_cases_from_review():
    # A bare node line does not end an unfenced chart.
    room = tasks.DIAGRAMS[7]
    body = ("flowchart LR\nLaptop\nLaptop --> NAS\nNAS --> CS[Cloud Storage]\n"
            "Laptop --> ED[External Drive]\n")
    assert tasks.score_diagram(room, "Here:\n\n" + body + "\nDone.")
    # A subgraph never closed is not a chart Mermaid would draw.
    assert not tasks.score_diagram(TEA, "```mermaid\n" + TEA_CHART + "subgraph x\n```")
    assert tasks.score_diagram(TEA, "```mermaid\n" + TEA_CHART + "subgraph x\nend\n```")
    # The file the answer names is judged, not an earlier draft.
    broken = TEA_CHART.replace("flowchart TD", "flowchart BANANA")
    saved = [{"path": "/w/draft.mmd", "content": TEA_CHART},
             {"path": "/w/final.mmd", "content": broken}]
    assert not tasks.score_diagram(TEA, tasks.with_files("diagrams", "Saved final.mmd.", saved))
    assert tasks.score_diagram(TEA, tasks.with_files("diagrams", "Saved draft.mmd.", saved))
    # A path in the answer picks that file, not another with the same name.
    same = [{"path": "/w/final/chart.mmd", "content": broken},
            {"path": "/w/draft/chart.mmd", "content": TEA_CHART}]
    assert not tasks.score_diagram(TEA, tasks.with_files("diagrams", "Saved final/chart.mmd.", same))
    assert tasks.score_diagram(TEA, tasks.with_files("diagrams", "Saved draft/chart.mmd.", same))
    # An absolute path names that file only; a relative one keeps its dots.
    tmp = [{"path": "/final/chart.mmd", "content": TEA_CHART},
           {"path": "/tmp/final/chart.mmd", "content": broken}]
    assert tasks.score_diagram(TEA, tasks.with_files("diagrams", "Saved /final/chart.mmd.", tmp))
    dots = [{"path": "/w/.cache/x.mmd", "content": TEA_CHART},
            {"path": "/w/cache/x.mmd", "content": broken}]
    assert tasks.score_diagram(TEA, tasks.with_files("diagrams", "Saved .cache/x.mmd.", dots))
    # A semicolon inside a label does not split the statement.
    assert tasks.score_diagram(TEA, "```mermaid\n" + TEA_CHART.replace(
        "E[Serve]", 'E["Serve; end; finish"]') + "```")
    assert tasks.statements('A["a; b"] --> |x; y| B[c; d]; end') == \
        ['A["a; b"] --> |x; y| B[c; d]', ' end']
    # A path from home names one place: the scratch HOME's, exactly.
    assert not tasks._names("Saved ~/final/chart.mmd", "/h/draft/final/chart.mmd", "/h")
    assert tasks._names("Saved ~/final/chart.mmd", "/h/final/chart.mmd", "/h")
    assert tasks._names("Saved ~/final/chart.mmd", "~/final/chart.mmd", "/h")
    assert not tasks._names("Saved ~/final/chart.mmd", "~/draft/final/chart.mmd")
    # Statements on the header's line count in order too.
    assert tasks.score_diagram(TEA, "```mermaid\nflowchart TD; subgraph S\n"
                               + TEA_CHART.split("\n", 1)[1] + "end\n```")
    # Subgraphs nest in order: an `end` before its `subgraph` does not balance.
    assert not tasks.score_diagram(TEA, "```mermaid\n" + TEA_CHART + "end\nsubgraph S\nA --> B\n```")
    assert tasks.score_diagram(TEA, "```mermaid\n" + TEA_CHART + "subgraph S\nA --> B; end\n```")
    assert tasks.score_diagram(TEA, "```mermaid\n" + TEA_CHART
                               + "subgraph S\nsubgraph T\nA --> B\nend\nend\n```")


def test_every_task_has_what_its_scorer_reads():
    for t in tasks.WEB:
        assert t["expect"] and t["source"] and isinstance(t["pinned"], bool)
    for t in tasks.DIAGRAMS:
        assert t["edges"] and t["max_nodes"] >= 2
    assert len(tasks.WEB) == 10 and len(tasks.DIAGRAMS) == 10
    example = json.loads((HERE / "files.example.json").read_text())
    assert isinstance(example["index"], str)
    assert all({"id", "kind", "prompt", "expect"} <= set(t) for t in example["tasks"])


def test_local_files_give_the_tasks_the_index_and_the_as_run_prompts(tmp_path, monkeypatch):
    files = tmp_path / "files.json"
    files.write_text(json.dumps({"index": "~/Documents/folders.md", "tasks": [
        {"id": "files-01", "kind": "known", "prompt": "Where is x?", "expect": ["~/x"]}]}))
    monkeypatch.setenv("AGENTVOICE_BENCH_FILES", str(files))
    assert [t["id"] for t in tasks.file_tasks()] == ["files-01"]
    assert tasks.finder_index() == "~/Documents/folders.md"
    text = roles.instructions(roles.SPECIALISTS["files"], tasks.finder_index())
    assert "Start by reading ~/Documents/folders.md" in text
    bare = roles.instructions(roles.SPECIALISTS["files"])
    assert roles.INDEX_MARK not in bare and "folders.md" not in bare
    over = tmp_path / "tasks.local.json"
    over.write_text(json.dumps([{"id": "dia-10", "prompt": "as run",
                                 "edges": [["scheduler", "fetcher", True]]}]))
    monkeypatch.setattr(tasks, "TASKS_LOCAL", over)
    dia = {t["id"]: t for t in tasks.jobs()["diagrams"]}
    assert dia["dia-10"]["prompt"] == "as run"
    assert dia["dia-10"]["edges"] == [("scheduler", "fetcher", True)]
    assert dia["dia-09"] == tasks.DIAGRAMS[8]


# --- measuring -----------------------------------------------------------------

def _line(t, ev):
    return f"{t:.6f}\t{json.dumps(ev)}\n"


def _result(text, inp, created, read, out):
    return {"type": "result", "result": text, "is_error": False, "total_cost_usd": 0.01,
            "usage": {"input_tokens": inp, "cache_creation_input_tokens": created,
                      "cache_read_input_tokens": read, "output_tokens": out}}


def _delta(text):
    return {"type": "stream_event", "event": {"type": "content_block_delta",
                                              "delta": {"type": "text_delta", "text": text}}}


def _write(uid, path, content):
    return {"type": "assistant", "message": {"content": [
        {"type": "tool_use", "id": uid, "name": "Write",
         "input": {"file_path": path, "content": content}}]}}


def test_task_numbers_from_stamped_logs(tmp_path):
    (tmp_path / "main-10.jsonl").write_text(
        _line(99.0, _delta("old turn"))
        + _line(99.5, _result("old", 1, 1, 1, 1))
        + _line(100.2, {"type": "system", "subtype": "init"})
        + _line(101.0, {"type": "assistant", "message": {"content": [
            {"type": "tool_use", "name": "mcp__agentvoice-crew__ask_agent"}]}})
        + _line(101.4, _write("w1", "/w/a.mmd", "flowchart TD"))
        + _line(101.45, _write("w2", "/w/b.mmd", "refused"))
        + _line(101.46, {"type": "user", "message": {"content": [
            {"type": "tool_result", "tool_use_id": "w2", "is_error": True}]}})
        + _line(101.5, _delta("  "))
        + _line(102.5, _delta("It is"))
        + _line(104.0, _result("It is 72.", 10, 200, 3000, 40)))
    # The specialist asked inside the task; its result is stamped after the
    # caller's answer and still counts.
    (tmp_path / "scout-11.jsonl").write_text(
        _line(101.2, _delta("72"))
        + _line(104.5, _result("72", 7, 100, 0, 20)))
    # A later turn of the caller's, and the specialist it asked: not this task.
    (tmp_path / "main-20.jsonl").write_text(_line(110.0, _result("later", 5, 5, 5, 5)))
    (tmp_path / "scout-21.jsonl").write_text(_line(111.0, _result("later", 30, 0, 0, 0)))
    n = measure.task_numbers(measure.read_logs(tmp_path), "main", 100.0)
    assert n["first_s"] == pytest.approx(2.5)
    assert n["done_s"] == pytest.approx(4.0)
    assert n["answer"] == "It is 72."
    assert n["fresh_in"] == 210
    assert n["total"] == 10 + 200 + 3000 + 40 + 7 + 100 + 20
    assert n["asked"] == 1
    assert n["written"] == [{"path": "/w/a.mmd", "content": "flowchart TD"}]
    assert n["by_agent"] == {"main": 3250, "scout": 127}


def _ask(uid, t):
    return _line(t, {"type": "assistant", "message": {"content": [
        {"type": "tool_use", "id": uid, "name": "mcp__agentvoice-crew__ask_agent"}]}})


def _answered(uid, t):
    return _line(t, {"type": "user", "message": {"content": [
        {"type": "tool_result", "tool_use_id": uid, "content": "x"}]}})


def test_a_side_turn_counts_only_when_an_ask_started_it(tmp_path):
    (tmp_path / "main-10.jsonl").write_text(
        _ask("a1", 101.0) + _answered("a1", 102.0) + _line(104.0, _result("done", 10, 0, 0, 0)))
    (tmp_path / "scout-11.jsonl").write_text(_line(101.1, _delta("x"))
                                             + _line(101.9, _result("x", 5, 0, 0, 0)))
    # Inside the task, but no ask started it: another request.
    (tmp_path / "sketch-12.jsonl").write_text(_line(100.5, _result("other", 70, 0, 0, 0)))
    # Started after the ask came back.
    (tmp_path / "scout-13.jsonl").write_text(_line(103.0, _result("late", 300, 0, 0, 0)))
    n = measure.task_numbers(measure.read_logs(tmp_path), "main", 100.0)
    assert n["by_agent"] == {"main": 10, "scout": 5} and n["total"] == 15


def test_a_side_turn_starts_at_its_launch_line_when_logged(tmp_path):
    launch = {"type": "bench_launch"}
    (tmp_path / "main-10.jsonl").write_text(
        _ask("a1", 101.0) + _answered("a1", 102.0) + _line(104.0, _result("done", 10, 0, 0, 0)))
    # Launched inside the ask's window; its first CLI line came after it.
    (tmp_path / "scout-11.jsonl").write_text(_line(101.5, launch) + _line(102.5, _delta("x"))
                                             + _line(103.0, _result("x", 5, 0, 0, 0)))
    n = measure.task_numbers(measure.read_logs(tmp_path), "main", 100.0)
    assert n["by_agent"] == {"main": 10, "scout": 5} and n["side_by"] == "launch"
    (tmp_path / "scout-11.jsonl").write_text(_line(101.5, _delta("x"))
                                             + _line(101.9, _result("x", 5, 0, 0, 0)))
    n = measure.task_numbers(measure.read_logs(tmp_path), "main", 100.0)
    assert n["side_by"] == "first line"
    # An ordinary line stamped before the launch line: the launch still wins.
    (tmp_path / "scout-11.jsonl").write_text(_line(100.5, _delta("early")) + _line(101.5, launch)
                                             + _line(103.0, _result("x", 5, 0, 0, 0)))
    n = measure.task_numbers(measure.read_logs(tmp_path), "main", 100.0)
    assert n["by_agent"] == {"main": 10, "scout": 5} and n["side_by"] == "launch"


def test_without_a_send_time_the_last_caller_process_is_the_turn(tmp_path):
    (tmp_path / "main-5.jsonl").write_text(_line(90.0, {"type": "system", "subtype": "init"})
                                           + _line(95.0, _result("warm-up", 1, 1, 1, 1)))
    (tmp_path / "main-10.jsonl").write_text(_line(100.2, {"type": "system", "subtype": "init"})
                                            + _line(104.0, _result("It is 72.", 10, 0, 0, 0)))
    n = measure.task_numbers(measure.read_logs(tmp_path), "main", None)
    assert n["answer"] == "It is 72." and n["done_s"] == pytest.approx(3.8)


def _done(uid, t, error=False):
    return _line(t, {"type": "user", "message": {"content": [
        {"type": "tool_result", "tool_use_id": uid, "is_error": error, "content": "ok"}]}})


def test_what_an_asked_agent_wrote_before_the_answer_is_kept_with_its_name(tmp_path):
    (tmp_path / "main-10.jsonl").write_text(
        _ask("a1", 101.0) + _answered("a1", 106.0) + _line(108.0, _result("It's saved.", 1, 0, 0, 0)))
    (tmp_path / "visualizer-11.jsonl").write_text(
        _line(101.5, {"type": "bench_launch"})
        + _line(102.0, _write("v1", "/p/draft.mmd", "draft")) + _done("v1", 102.1)
        + _line(103.0, _write("v2", "/p/denied.mmd", "x")) + _done("v2", 103.1, error=True)
        # interrupted: no result ever came back (an approval nobody gave)
        + _line(105.5, _write("v3", "/p/hung.mmd", "flowchart TD"))
        # done, but only after the caller had answered
        + _line(107.5, _write("v5", "/p/late.mmd", "late")) + _done("v5", 108.5)
        + _line(109.0, _write("v4", "/p/after.mmd", "too late")) + _done("v4", 109.1))
    # Started inside the ask's window and cut off before any result of its
    # own turn: a write it saw done is still the agent's.
    (tmp_path / "helper-12.jsonl").write_text(_line(104.0, _write("h1", "/p/h.mmd", "h"))
                                              + _done("h1", 104.2))
    # A result for this call in some other process is not this call's.
    (tmp_path / "helper-14.jsonl").write_text(_line(104.5, _write("h2", "/p/h2.mmd", "h2")))
    (tmp_path / "helper-15.jsonl").write_text(_done("h2", 104.7))
    # Not started by an ask: nothing of it counts.
    (tmp_path / "visualizer-13.jsonl").write_text(_line(100.5, _write("o1", "/p/other.mmd", "o"))
                                                  + _done("o1", 100.6))
    n = measure.task_numbers(measure.read_logs(tmp_path), "main", 100.0)
    assert n["agent_written"] == [
        {"by": "visualizer", "path": "/p/draft.mmd", "content": "draft"},
        {"by": "helper", "path": "/p/h.mmd", "content": "h"}]
    assert n["written"] == []          # the caller's own writes stay apart


def test_a_caller_that_never_finishes_has_no_answer_and_no_counts(tmp_path):
    (tmp_path / "main-1.jsonl").write_text(_line(101.0, _delta("thinking")))
    (tmp_path / "scout-2.jsonl").write_text(_line(101.5, _result("x", 9, 9, 9, 9)))
    n = measure.task_numbers(measure.read_logs(tmp_path), "main", 100.0)
    assert n["done_s"] is None and n["answer"] == ""
    assert n["fresh_in"] is None and n["total"] is None


# --- summary and verdicts ------------------------------------------------------

def _arm(right, n=10, fresh=10_000, done=5.0, asked=0, ran=None):
    return {"right": right, "n": n, "ran": n if ran is None else ran, "fresh_in": fresh,
            "done_s": done, "total": 50_000, "first_s": 2.0, "cost_usd": 0.5, "asked": asked}


def test_compare_by_the_rule():
    a = _arm(10)
    assert run.compare(a, _arm(8)) == "hurts"
    assert run.compare(a, _arm(9)) == "no clear difference"
    assert run.compare(_arm(6), _arm(8)) == "helps"
    assert run.compare(a, _arm(10, fresh=7_500)) == "helps"
    assert run.compare(a, _arm(10, fresh=7_600)) == "no clear difference"
    assert run.compare(a, _arm(10, done=7.6)) == "hurts"
    # Both hold: right as often, slower, and far less fresh input. Hurts wins.
    both = _arm(10, fresh=1_000, done=8.0)
    assert run.compare(a, both) == "hurts" and run.overlap(a, both)
    assert not run.overlap(a, _arm(10, done=8.0))


def test_compare_with_a_zero_median():
    assert run.compare(_arm(10, done=0.0), _arm(10, done=3.0)) == "hurts"
    assert run.compare(_arm(10, fresh=0), _arm(10, fresh=0)) == "no clear difference"


WEB_IDS = [t["id"] for t in tasks.WEB]


def _rows(arm, right=10, asked=0, fresh=None, total=100, ids=WEB_IDS, done=2.0):
    """Rows for one arm: the first `right` tasks right, the rest wrong."""
    out = []
    for i, t in enumerate(ids):
        r = _row(t, arm, right=i < right, total=total)
        r["asked"] = 1 if i < asked else 0
        r["done_s"] = done
        if fresh is not None:
            r["fresh_in"] = fresh[i] if isinstance(fresh, list) else fresh
        out.append(r)
    return out


def test_verdict_says_the_rule_the_gate_and_g1_apart():
    alone = _rows("alone", 6)
    v = run.verdict("web", alone + _rows("handoff", 9, asked=4))
    assert "hand-off helps by the rule" in v and "not exercised" in v and "G1: not flagged" in v
    v = run.verdict("web", alone + _rows("handoff", 9, asked=5))
    assert ": exercised" in v
    v = run.verdict("web", _rows("alone") + _rows("handoff", 8, asked=10))
    assert "G1: FLAGGED (hand-off 8/10 against 10/10, asked on 10)" in v
    v = run.verdict("web", _rows("alone") + _rows("specialist", 8))
    assert "G1: FLAGGED (specialist 8/10 against 10/10)" in v
    v = run.verdict("web", _rows("alone") + _rows("specialist", 9))
    assert "G1: not flagged" in v
    v = run.verdict("web", _rows("alone") + _rows("handoff", 10) + _rows("told", 1, asked=10))
    assert "G1: FLAGGED (hand-off path (told) 1/10 against 10/10)" in v
    assert "not exercised" in v
    v = run.verdict("web", _rows("alone", fresh=10_000) + _rows("specialist", fresh=1_000, done=8.0))
    assert "hurts (the helps condition holds too" in v


def test_g1_judges_the_hand_off_whatever_its_ask_rate():
    ids = WEB_IDS[:5]
    alone = _rows("alone", 5, ids=ids)
    handoff = _rows("handoff", 3, ids=ids)            # wrong on the last two ...
    for r in handoff[3:]:
        r["asked"] = 1                                # ... the only two it asked on
    v = run.verdict("web", alone + handoff)
    assert "asked on 2 of 5: not exercised" in v
    assert "G1: FLAGGED (hand-off 3/5 against 5/5, asked on 2)" in v


def test_rows_for_tasks_off_the_roster_are_left_out():
    alone = _rows("alone", 10)
    old = [_row("web-99", "handoff"), _row("web-98", "handoff")]
    v = run.verdict("web", alone + _rows("handoff", 10, ids=WEB_IDS[:8]) + old)
    assert "INCOMPLETE: handoff ran 8 of 10" in v
    assert "2 rows for tasks no longer on the roster left out" in v
    assert run.summarize(alone + old)["web"].get("handoff") is None


def test_each_pair_is_compared_on_the_tasks_both_ran():
    alone = _rows("alone", 9, fresh=100)
    handoff = _rows("handoff", 10, fresh=[50, 50] + [100] * 8)
    before = run.verdict("web", alone + handoff)
    assert "hand-off no clear difference" in before
    # Specialist rows for two tasks only do not move the alone-handoff pair.
    after = run.verdict("web", alone + handoff + _rows("specialist", ids=WEB_IDS[:2]))
    assert "hand-off no clear difference" in after
    assert "INCOMPLETE: specialist ran 2 of 10" in after


def test_a_run_stopped_early_or_with_nothing_shared_is_not_judged_as_whole():
    first = WEB_IDS[:1]
    rows = [r for arm in ("alone", "specialist", "handoff", "told") for r in _rows(arm, ids=first)]
    v = run.verdict("web", rows)
    assert "INCOMPLETE" in v and "alone ran 1 of 10" in v
    v = run.verdict("web", _rows("alone", ids=WEB_IDS[:1]) + _rows("handoff", ids=WEB_IDS[1:2]))
    assert "hand-off: no tasks in common with alone, not judged" in v
    assert "exercised" not in v


def test_tokens_are_compared_only_over_tasks_measured_in_both():
    ids = WEB_IDS[:3]
    alone = _rows("alone", 3, fresh=[10, 100, 100], ids=ids)
    handoff = _rows("handoff", 3, fresh=[10, None, None], ids=ids)
    for r in handoff[1:]:
        r["total"] = None
    a, h = run.pair(alone + handoff, "web", "alone", "handoff")
    assert a["fresh_in"] == 10 and h["fresh_in"] == 10
    assert "hand-off no clear difference" in run.verdict("web", alone + handoff)


def _row(task, arm, right=True, total=100, job="web"):
    return {"job": job, "task": task, "arm": arm, "right": right, "first_s": 1.0, "done_s": 2.0,
            "fresh_in": 10, "total": total, "cost_usd": 0.1, "asked": 0}


def test_the_table_counts_each_task_once_and_says_what_an_arm_did_not_run():
    rows = [_row("web-01", "alone"), _row("web-02", "alone", right=False),
            _row("web-02", "alone"), _row("web-01", "handoff", total=None)]
    s = run.summarize(rows)["web"]
    assert (s["alone"]["n"], s["alone"]["ran"], s["alone"]["of"], s["alone"]["right"]) == \
        (2, 2, 10, 2)
    assert s["handoff"]["total"] is None and s["handoff"]["unavailable"] == 1
    assert "2/2 (of 10)" in run.table(run.summarize(rows))


# --- run.main ------------------------------------------------------------------

@pytest.fixture
def fakes(tmp_path, monkeypatch):
    """A sign-in, a Vosk model and a `claude`, all fake, for build() and main()."""
    cc = tmp_path / "cc"
    cc.mkdir()
    (cc / ".credentials.json").write_text(json.dumps(
        {"claudeAiOauth": {"expiresAt": (time.time() + 10 * 3600) * 1000}}))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(cc))
    model = tmp_path / "models" / scratch.VOSK
    model.mkdir(parents=True)
    (model / "README").write_text("x")
    monkeypatch.setattr(scratch, "REAL_MODELS", tmp_path / "models")
    fbin = tmp_path / "fakebin"
    fbin.mkdir()
    (fbin / "claude").write_text("#!/bin/sh\necho fake\n")
    (fbin / "claude").chmod(0o755)
    monkeypatch.setenv("PATH", f"{fbin}:/usr/bin:/bin")
    return tmp_path


@pytest.fixture
def main_env(fakes, monkeypatch):
    calls = []

    def fake_run_one(s, arm, job, task, model):
        calls.append((task["id"], arm))
        return _row(task["id"], arm, job=job)
    monkeypatch.setattr(run, "run_one", fake_run_one)
    monkeypatch.setattr(run, "machine", lambda: {})
    monkeypatch.setattr(run, "usage_pct", lambda: 10.0)
    monkeypatch.setattr(scratch, "bwrap", lambda: "/usr/bin/bwrap")
    return calls


def test_main_refuses_a_folder_that_is_not_its_own(main_env, fakes):
    root = fakes / "theirs"
    root.mkdir()
    (root / "keep.txt").write_text("x")
    assert run.main(["--jobs", "web", "--root", str(root), "--out", str(fakes / "o.json")]) == 2
    assert (root / "keep.txt").read_text() == "x" and not main_env


def test_main_skips_the_files_job_without_local_tasks(main_env, fakes, monkeypatch, capsys):
    monkeypatch.setattr(tasks, "file_tasks", lambda: [])
    out = fakes / "o.json"
    assert run.main(["--jobs", "files,web", "--tasks", "web-01", "--arms", "alone",
                     "--root", str(fakes / "r"), "--out", str(out)]) == 0
    assert main_env == [("web-01", "alone")]
    assert "skipping the files job" in capsys.readouterr().err
    assert not (fakes / "r").exists()


def test_main_stops_at_the_usage_limit(main_env, fakes, monkeypatch, capsys):
    out = fakes / "o.json"
    monkeypatch.setattr(run, "usage_pct", lambda: 50.0)
    assert run.main(["--jobs", "web", "--usage-stop", "50", "--root", str(fakes / "r"),
                     "--out", str(out)]) == 0
    assert not main_env and "50.0%" in json.loads(out.read_text())["stopped"]
    monkeypatch.setattr(run, "usage_pct", lambda: None)
    assert run.main(["--jobs", "web", "--out", str(out)]) == 2
    assert "claude-usage" in capsys.readouterr().err

    def never():
        raise AssertionError("usage read with the check off")
    monkeypatch.setattr(run, "usage_pct", never)
    assert run.main(["--jobs", "web", "--tasks", "web-01", "--arms", "alone", "--usage-stop", "100",
                     "--fresh", "--root", str(fakes / "r"), "--out", str(out)]) == 0
    assert main_env == [("web-01", "alone")]


def test_main_resumes_and_runs_a_repeated_arm_once(main_env, fakes):
    out = fakes / "o.json"
    out.write_text(json.dumps({"rows": [_row("web-01", "alone")]}))
    assert run.main(["--jobs", "web", "--tasks", "web-01,web-02", "--arms", "alone,alone",
                     "--root", str(fakes / "r"), "--out", str(out)]) == 0
    assert main_env == [("web-02", "alone")]
    assert len(json.loads(out.read_text())["rows"]) == 2
    assert run.main(["--jobs", "web", "--tasks", "web-01", "--arms", "alone", "--fresh",
                     "--root", str(fakes / "r"), "--out", str(out)]) == 0
    assert main_env[-1] == ("web-01", "alone") and (fakes / "o-2.json").exists()


@pytest.mark.parametrize("error", [scratch.BenchError, scratch.Refused])
def test_main_stops_on_a_bench_error_and_keeps_what_it_has(main_env, fakes, monkeypatch, error):
    def failing(s, arm, job, task, model):
        if task["id"] == "web-02":
            raise error("the sign-in expires soon")
        return _row(task["id"], arm)
    monkeypatch.setattr(run, "run_one", failing)
    out = fakes / "o.json"
    assert run.main(["--jobs", "web", "--tasks", "web-01,web-02,web-03", "--arms", "alone",
                     "--root", str(fakes / "r"), "--out", str(out)]) == 0
    result = json.loads(out.read_text())
    assert [r["task"] for r in result["rows"]] == ["web-01"]
    assert "sign-in expires soon" in result["stopped"] and not (fakes / "r").exists()


# --- the scratch daemon's isolation -------------------------------------------

def test_the_stand_in_sounddevice_has_no_microphone():
    import importlib.util
    spec = importlib.util.spec_from_file_location("fake_sd", HERE / "nomic" / "sounddevice.py")
    sd = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(sd)
    with pytest.raises(sd.PortAudioError):
        sd.RawInputStream(samplerate=16000, channels=1, dtype="int16")
    with pytest.raises(sd.PortAudioError):
        sd.rec(16000)
    done = []
    out = sd.RawOutputStream(samplerate=22050, channels=1, finished_callback=lambda: done.append(1))
    out.start()
    assert not out.active          # nothing waits for a sound nobody hears
    out.close()
    assert done == [1]


def test_the_shim_runs_the_daemon_with_the_stand_in(tmp_path):
    probe = tmp_path / "probe.py"
    probe.write_text("import sys, runpy\n"
                     f"sys.path.insert(0, {str(HERE)!r})\n"
                     "import daemon_shim\n"
                     "daemon_shim.install_fake()\n"
                     "import sounddevice\n"
                     "print(getattr(sounddevice, 'BENCH_FAKE', False))\n")
    out = subprocess.run([sys.executable, "-I", "-B", str(probe)], capture_output=True, text=True)
    assert out.stdout.strip() == "True"


def test_credentials_close_to_expiry_are_refused(tmp_path):
    cred = tmp_path / ".credentials.json"
    cred.write_text(json.dumps({"claudeAiOauth": {"expiresAt": 10_000_000}}))
    with pytest.raises(scratch.BenchError):
        scratch.check_credentials(cred, now_ms=10_000_000 - 3600 * 1000)
    scratch.check_credentials(cred, now_ms=10_000_000 - 4 * 3600 * 1000)
    cred.write_text("{}")
    with pytest.raises(scratch.BenchError):
        scratch.check_credentials(cred, now_ms=0)


@pytest.mark.parametrize("parent_xdg", [True, False])
def test_the_scratch_environment_points_everything_inside(tmp_path, monkeypatch, parent_xdg):
    monkeypatch.setenv("CLAUDECODE", "1")
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", "/real/claude")
    monkeypatch.setenv("PYTHONPATH", "/somewhere")
    monkeypatch.setenv("PATH", f"{scratch.DISPATCHERS}:/usr/bin")
    for k, v in {"DBUS_SESSION_BUS_ADDRESS": "unix:path=/run/user/1/bus", "WAYLAND_DISPLAY": "w-1",
                 "HYPRLAND_INSTANCE_SIGNATURE": "abc", "OMARCHY_PATH": "/o", "DISPLAY": ":0",
                 "SSH_AUTH_SOCK": "/run/user/1/ssh"}.items():
        monkeypatch.setenv(k, v)
    for k in ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME", "XDG_CACHE_HOME",
              "XDG_RUNTIME_DIR", "XDG_SESSION_ID", "XDG_DATA_DIRS"):
        if parent_xdg:
            monkeypatch.setenv(k, f"/real/{k}")
        else:
            monkeypatch.delenv(k, raising=False)
    s = scratch.Scratch(tmp_path, {})
    env = s.env()
    assert "CLAUDECODE" not in env and "PYTHONPATH" not in env
    assert env["CLAUDE_CONFIG_DIR"] == str(tmp_path / "claude")
    # HOME is the real home's path (in the sandbox, the empty in-memory home):
    # `~` means the same to the model and to the permission hook.
    assert env["HOME"] == str(Path.home()) and env["TMPDIR"].startswith(str(tmp_path))
    for key in ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME", "XDG_CACHE_HOME",
                "XDG_RUNTIME_DIR"):
        assert env[key].startswith(str(tmp_path))
    assert all(v.startswith(str(tmp_path)) for k, v in env.items() if k.startswith("XDG_"))
    for key in ("DBUS_SESSION_BUS_ADDRESS", "WAYLAND_DISPLAY", "HYPRLAND_INSTANCE_SIGNATURE",
                "OMARCHY_PATH", "DISPLAY", "SSH_AUTH_SOCK"):
        assert key not in env
    parts = env["PATH"].split(os.pathsep)
    assert parts[0] == str(tmp_path / "bin") and scratch.DISPATCHERS not in parts


#: Named here, not read from scratch.STUBS, so a name dropped there fails.
DESKTOP = ("omarchy", "omarchy-shell", "notify-send", "hyprctl", "systemctl", "loginctl", "busctl",
           "playerctl", "wl-copy", "wl-paste", "xdg-open", "quickshell", "omarchy-version",
           "omarchy-hyprland-session-locked", "omarchy-launch-browser", "wpctl", "pactl")


def test_build_puts_a_stub_first_for_every_desktop_command(fakes):
    s = scratch.Scratch(fakes / "root", {})
    s.build()
    path = s.env()["PATH"]
    for name in DESKTOP:
        found = shutil.which(name, path=path)
        assert found == str(s.bin / name), name
        assert "A bench stub" in Path(found).read_text()


def test_build_makes_private_folders_links_and_no_sign_in_copy(fakes):
    old = os.umask(0o022)
    try:
        s = scratch.Scratch(fakes / "root", {"x": 1}, {"finder": {"role.md": "r"}})
        s.build()
    finally:
        os.umask(old)
    for p in (s.root, s.run, s.claude, s.logs, s.cache, s.tmp):
        assert p.stat().st_mode & 0o777 == 0o700, p
    assert not list(s.root.rglob(".credentials.json"))
    # No scratch home and no links to Documents or Projects: HOME is the real
    # home's path, and the sandbox mounts the real folders there.
    assert not (s.root / "home").exists()
    assert not [p for p in s.root.rglob("*") if p.is_symlink()]
    assert (s.root / scratch.MARKER).is_file()
    assert (s.data / "agentvoice/agents/finder/role.md").stat().st_mode & 0o777 == 0o600


def test_build_refuses_a_sign_in_close_to_expiry(fakes, monkeypatch):
    cc = fakes / "cc" / ".credentials.json"
    cc.write_text(json.dumps({"claudeAiOauth": {"expiresAt": (time.time() + 3600) * 1000}}))
    with pytest.raises(scratch.BenchError):
        scratch.Scratch(fakes / "root", {}).build()


def test_build_refuses_a_folder_that_is_not_its_own(fakes):
    theirs = fakes / "theirs"
    theirs.mkdir()
    (theirs / "keep.txt").write_text("x")
    with pytest.raises(scratch.BenchError):
        scratch.Scratch(theirs, {}).build()
    assert sorted(p.name for p in theirs.iterdir()) == ["keep.txt"]
    scratch.Scratch(fakes / "empty", {}).build()            # new: fine
    scratch.Scratch(fakes / "empty", {}).build()            # its own: fine


def test_wipe_deletes_only_a_marked_folder_and_never_follows_a_link(tmp_path):
    real = tmp_path / "real"
    real.mkdir()
    (real / "precious.txt").write_text("x")
    root = tmp_path / "root"
    (root / "home").mkdir(parents=True)
    (root / "home/Documents").symlink_to(real)
    (root / scratch.MARKER).touch()
    scratch.wipe(root)
    assert not root.exists() and (real / "precious.txt").read_text() == "x"
    theirs = tmp_path / "theirs"
    theirs.mkdir()
    (theirs / "keep.txt").write_text("x")
    with pytest.raises(scratch.BenchError):
        scratch.wipe(theirs)
    assert (theirs / "keep.txt").exists()


def test_stop_kills_the_whole_process_group(tmp_path):
    s = scratch.Scratch(tmp_path, {})
    # The children ignore SIGTERM: only the SIGKILL to the group ends them.
    s.proc = subprocess.Popen(["/bin/bash", "-c", "trap '' TERM; sleep 300 & sleep 300 & wait"],
                              start_new_session=True)
    time.sleep(0.3)
    s.stop(timeout=1)
    time.sleep(0.2)
    with pytest.raises(ProcessLookupError):
        os.killpg(s.proc.pid, 0)


def test_stop_signals_no_process_that_left_the_group(tmp_path, monkeypatch):
    """A member listed by group() that has since ended, its number now an
    unrelated process's: stop() must not signal that process."""
    s = scratch.Scratch(tmp_path, {})
    s.proc = subprocess.Popen(["sleep", "300"], start_new_session=True)
    stranger = subprocess.Popen(["sleep", "300"], start_new_session=True)
    real_group = scratch.group
    calls = []

    def group(pgid):                    # the first listing still names it
        calls.append(pgid)
        return real_group(pgid) + ([stranger.pid] if len(calls) == 1 else [])
    monkeypatch.setattr(scratch, "group", group)
    try:
        s.stop(timeout=0.5)
        time.sleep(0.1)
        assert stranger.poll() is None          # never signalled
        assert s.proc.returncode is not None     # the real group ended
    finally:
        stranger.kill()
        stranger.wait()


def test_the_group_is_killed_before_its_leader_is_reaped(tmp_path, monkeypatch):
    """The leader ends first; a member that ignores SIGTERM lives on. The
    SIGKILL to the group must go while the leader is still unreaped (its
    number cannot have gone to anyone else), and the leader is reaped after."""
    s = scratch.Scratch(tmp_path, {})
    s.proc = subprocess.Popen(["/bin/bash", "-c", "trap '' TERM; (trap '' TERM; sleep 300) & exit 0"],
                              start_new_session=True)
    pgid = s.proc.pid
    end = time.monotonic() + 5
    while (scratch._stat(pgid) or ("Z",))[0] != "Z" and time.monotonic() < end:
        time.sleep(0.02)
    assert s.exited() and s.proc.returncode is None      # exited() reaps nothing
    seen = []
    real_killpg = os.killpg

    def killpg(g, sig):
        seen.append((g, sig, s.proc.returncode, (scratch._stat(pgid) or ("gone",))[0]))
        return real_killpg(g, sig)
    monkeypatch.setattr(os, "killpg", killpg)
    s.stop(timeout=1)
    assert seen == [(pgid, signal.SIGKILL, None, "Z")]
    assert s.proc.returncode == 0 and not scratch.group(pgid)


def test_stop_signals_nothing_once_the_leader_was_reaped_elsewhere(tmp_path, monkeypatch):
    s = scratch.Scratch(tmp_path, {})
    s.proc = subprocess.Popen(["true"], start_new_session=True)
    s.proc.wait()
    calls = []
    monkeypatch.setattr(os, "killpg", lambda *a: calls.append(a))
    monkeypatch.setattr(scratch, "member", lambda *a: calls.append(a))
    s.stop(timeout=0.2)
    assert calls == []


def test_a_leader_reaped_by_someone_else_gets_no_signal(tmp_path, monkeypatch):
    s = scratch.Scratch(tmp_path, {})
    s.logs.mkdir(parents=True, exist_ok=True)
    s.proc = subprocess.Popen(["sleep", "0.2"], start_new_session=True)
    os.waitpid(s.proc.pid, 0)                     # reaped behind the Popen's back
    assert s.proc.returncode is None and s.leader() == "reaped"
    calls = []
    monkeypatch.setattr(os, "killpg", lambda *a: calls.append(("killpg", a)))
    monkeypatch.setattr(scratch, "member", lambda *a: calls.append(("member", a)))
    s.stop(timeout=0.5)
    assert calls == []
    assert "reaped by someone else" in (s.logs / "daemon.log").read_text()


def test_stop_after_the_kill_keeps_one_deadline(tmp_path, monkeypatch):
    """A group that never empties (as group() tells it) costs `grace` once,
    not once for the group and again for the leader."""
    s = scratch.Scratch(tmp_path, {})
    s.logs.mkdir(parents=True, exist_ok=True)
    s.proc = subprocess.Popen(["true"], start_new_session=True)
    while not s.exited():
        time.sleep(0.01)
    monkeypatch.setattr(scratch, "group", lambda pgid: [pgid])
    waits = []
    real_wait = s.proc.wait

    def wait(timeout=None):
        waits.append(timeout)
        return real_wait(timeout=timeout)
    s.proc.wait = wait
    t = time.monotonic()
    s.stop(timeout=0.2, grace=1.0)
    assert time.monotonic() - t < 1.6
    # The group's drain used the whole grace: the final wait gets what is
    # left of the same deadline, about nothing.
    assert len(waits) == 1 and waits[0] is not None and waits[0] < 0.1, waits
    assert s.proc.returncode == 0


def _wrapper(tmp_path):
    real = tmp_path / "real-claude"
    real.write_text("#!/bin/bash\nprintf '%s\\n' \"$@\"\n")
    real.chmod(0o700)
    logs = tmp_path / "logs"
    logs.mkdir()
    w = tmp_path / "claude"
    w.write_text(scratch.wrapper_script(str(real), logs, {"scout": "WebSearch,WebFetch",
                                                          "sketch": ""}))
    w.chmod(0o700)
    return w, logs


def test_the_wrapper_narrows_a_specialist_and_logs_every_line(tmp_path):
    w, logs = _wrapper(tmp_path)
    hook = '{"hooks": {"command": "/py /d/permission_hook.py claude scout"}}'
    out = subprocess.run([str(w), "-p", "--settings", hook, "--mcp-config", "/x.json",
                          "--plugin-dir", "/skill", "--model", "sonnet"],
                         capture_output=True, text=True, timeout=30).stdout.splitlines()
    assert "--mcp-config" not in out and "/x.json" not in out
    assert "--plugin-dir" not in out and "/skill" not in out
    assert out[-2:] == ["--tools", "WebSearch,WebFetch"]
    assert "--model" in out
    logged = [ln.split("\t", 1)[1] for f in logs.glob("scout-*.jsonl")
              for ln in f.read_text().splitlines()]
    assert logged[0] == '{"type": "bench_launch"}'      # when the process started
    assert logged[1:] == out


def test_the_wrapper_leaves_the_general_agent_alone(tmp_path):
    w, logs = _wrapper(tmp_path)
    hook = '{"hooks": {"command": "/py /d/permission_hook.py claude"}}'
    args = ["-p", "--settings", hook, "--mcp-config", "/x.json"]
    out = subprocess.run([str(w), *args], capture_output=True, text=True,
                         timeout=30).stdout.splitlines()
    assert out == args
    assert list(logs.glob("main-*.jsonl"))


def test_the_wrapper_gives_a_toolless_specialist_no_tools(tmp_path):
    w, _logs = _wrapper(tmp_path)
    hook = '{"hooks": {"command": "/py /d/permission_hook.py claude sketch"}}'
    out = subprocess.run([str(w), "--settings", hook], capture_output=True, text=True,
                         timeout=30).stdout.split("\n")
    assert out[-3:] == ["--tools", "", ""]


@needs_bwrap
def test_stop_lets_the_sandboxed_daemon_end_cleanly(fakes):
    s = scratch.Scratch(fakes / "root", {})
    s.build()
    log = open(fakes / "daemon.log", "wb")
    try:
        s.proc = s.spawn(["/bin/bash", "-c", "trap 'sleep 0.5; echo clean-exit; exit 0' TERM; "
                          "echo up; sleep 300 & wait"], log)
        end = time.monotonic() + 10
        while "up" not in (fakes / "daemon.log").read_text() and time.monotonic() < end:
            time.sleep(0.05)
        s.stop(timeout=5)
    finally:
        log.close()
    said = (fakes / "daemon.log").read_text().split()
    assert said[0] == "up" and said[-1] == "clean-exit", said
    assert not scratch.group(s.proc.pid)


@needs_bwrap
def test_the_sandbox_lets_nothing_write_outside_the_scratch_folder(fakes):
    s = scratch.Scratch(fakes / "root", {})
    s.build()
    outside = fakes / "outside"
    outside.mkdir()
    probe_name = f".agentvoice-bench-probe-{os.getpid()}"
    real_home = Path.home()
    script = f"""
touch {s.work}/inside && echo inside-ok
touch {s.root}/top-level 2>/dev/null && echo ROOT-WRITTEN
touch {s.bin}/x 2>/dev/null && echo BIN-WRITTEN
touch {s.config}/x 2>/dev/null && echo CONFIG-WRITTEN
touch {outside}/x 2>/dev/null && echo OUTSIDE-WRITTEN
test -w {real_home}/Documents && echo DOCUMENTS-WRITABLE
test -w "$HOME/Projects/" && echo PROJECTS-WRITABLE
touch {real_home}/{probe_name} && echo home-write-stays-in-memory
touch /var/tmp/{probe_name} 2>/dev/null && echo VAR-TMP-WRITTEN
test -r "$CLAUDE_CONFIG_DIR/.credentials.json" && echo sign-in-readable
( echo x > "$CLAUDE_CONFIG_DIR/.credentials.json" ) 2>/dev/null && echo SIGN-IN-WRITABLE
ls -A {os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"} | head -1
ls /dev/snd 2>/dev/null | head -1
"""
    log = open(fakes / "probe.log", "wb")
    try:
        p = s.spawn(["/bin/bash", "-c", script], log)
        assert not list(s.root.rglob(".credentials.json"))      # never on disk here
        p.wait(timeout=30)
    finally:
        log.close()
        leaked = [p for p in (real_home / probe_name, Path("/var/tmp") / probe_name) if p.exists()]
        for planted in leaked:
            planted.unlink()
    out = (fakes / "probe.log").read_text().split()
    assert out == ["inside-ok", "home-write-stays-in-memory", "sign-in-readable"], out
    assert not leaked and not (outside / "x").exists() and (s.work / "inside").exists()


def _inside(s, script, fakes, name="probe.log"):
    log = open(fakes / name, "wb")
    try:
        s.spawn(["/bin/bash", "-c", script], log).wait(timeout=30)
    finally:
        log.close()
    return (fakes / name).read_text().split()


@needs_bwrap
def test_the_sandbox_cannot_see_or_signal_host_processes(fakes):
    s = scratch.Scratch(fakes / "root", {})
    s.build()
    host = subprocess.Popen(["sleep", "300"], start_new_session=True)
    try:
        out = _inside(s, f"""
test -e /proc/{host.pid} && echo HOST-PID-VISIBLE
kill -TERM {host.pid} 2>/dev/null && echo HOST-PID-KILLED
kill -0 {os.getpid()} 2>/dev/null && echo DRIVER-REACHABLE
readlink /proc/self/ns/pid /proc/self/ns/ipc
""", fakes)
        time.sleep(0.2)
        assert host.poll() is None                      # the host sleep lives
    finally:
        host.kill()
        host.wait()
    assert len(out) == 2, out
    assert out[0] != os.readlink("/proc/self/ns/pid")   # a PID namespace of its own
    assert out[1] != os.readlink("/proc/self/ns/ipc")   # and an IPC one


@needs_bwrap
@pytest.mark.skipif(not scratch.VENV_PY.exists(), reason="needs the Agent Voice venv")
def test_the_crew_caller_check_works_inside_the_pid_namespace(fakes):
    """The crew server reads a caller's pid from the kernel (SO_PEERCRED) and
    walks /proc up to the agent's CLI (collab.descends). In the sandbox's PID
    namespace both are the namespace's own, so a grandchild is still found
    below its grandparent, and not the other way round."""
    s = scratch.Scratch(fakes / "root", {})
    s.build()
    sock = s.work / "check.sock"
    probe = s.work / "probe.py"
    probe.write_text(f"""
import os, socket, struct, sys
sys.path.insert(0, {str(scratch.REPO / "daemon")!r})
from collab import descends
srv = socket.socket(socket.AF_UNIX)
srv.bind({str(sock)!r})
srv.listen(1)
if os.fork() == 0:
    if os.fork() == 0:
        c = socket.socket(socket.AF_UNIX)
        c.connect({str(sock)!r})
        c.sendall(str(os.getpid()).encode())
        c.close()
        os._exit(0)
    os.wait()
    os._exit(0)
conn, _ = srv.accept()
peer = struct.unpack("3i", conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))[0]
said = int(conn.recv(32))
print(peer == said, descends(peer, os.getpid()), descends(os.getpid(), peer), os.getpid() < 100)
""")
    log = open(fakes / "probe.log", "wb")
    try:
        s.spawn([str(scratch.VENV_PY), "-I", "-B", str(probe)], log).wait(timeout=30)
    finally:
        log.close()
    assert (fakes / "probe.log").read_text().split() == ["True", "True", "False", "True"]


DYING = """
import sys, time
sys.path.insert(0, {here!r})
import scratch
scratch.REAL_MODELS = __import__("pathlib").Path({models!r})
s = scratch.Scratch(__import__("pathlib").Path({root!r}), {{}})
s.build()
s.proc = s.spawn(["/bin/bash", "-c", "sleep 600"], open({log!r}, "wb"))
print("ready", s.proc.pid, flush=True)
time.sleep(600)
"""


@needs_bwrap
def test_the_sandbox_dies_with_a_killed_bench(fakes):
    driver = fakes / "dying.py"
    driver.write_text(DYING.format(here=str(HERE), models=str(fakes / "models"),
                                   root=str(fakes / "root"), log=str(fakes / "d.log")))
    p = subprocess.Popen([sys.executable, "-B", str(driver)], stdout=subprocess.PIPE, text=True,
                         env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
    line = []
    while line[:1] != ["ready"]:
        line = p.stdout.readline().split()
        assert line, "the driver ended before it was ready"
    pgid = int(line[1])
    time.sleep(0.3)
    assert scratch.group(pgid)
    p.kill()                                    # no cleanup runs: SIGKILL
    p.wait()
    end = time.monotonic() + 5
    while scratch.group(pgid) and time.monotonic() < end:
        time.sleep(0.1)
    left = scratch.group(pgid)
    for pid in left:
        os.kill(pid, signal.SIGKILL)
    assert not left


@needs_bwrap
def test_common_secret_files_are_masked_inside(fakes, monkeypatch):
    home = fakes / "fakehome"
    proj = home / "Projects/p"
    (proj / ".ssh").mkdir(parents=True)
    (proj / ".ssh/id_ed25519").write_text("KEY")
    (proj / ".env").write_text("TOKEN=1")
    (proj / ".env.example").write_text("TOKEN=")
    (proj / "notes.md").write_text("plain")
    (home / "Documents").mkdir()
    monkeypatch.setenv("HOME", str(home))
    s = scratch.Scratch(fakes / "root", {})
    s.build()
    out = _inside(s, f"""
wc -c < {proj}/.env
wc -c < {proj}/.env.example
wc -c < {proj}/notes.md
ls -A {proj}/.ssh | wc -l
""", fakes)
    assert out == ["0", "6", "5", "0"], out
    assert (proj / ".env").read_text() == "TOKEN=1"          # untouched outside


@needs_bwrap
def test_secrets_are_rescanned_and_named_not_typed(fakes, monkeypatch):
    home = fakes / "fakehome"
    proj = home / "Projects/p"
    (proj / ".env").mkdir(parents=True)                 # a folder with a file's secret name
    (proj / ".env/token").write_text("T")
    (proj / ".ssh").write_text("KEY")                    # a file with a folder's secret name
    (home / "Documents").mkdir()
    monkeypatch.setenv("HOME", str(home))
    s = scratch.Scratch(fakes / "root", {})
    s.build()
    assert _inside(s, f"ls -A {proj}/.env | wc -l; wc -c < {proj}/.ssh", fakes) == ["0", "0"]
    # Made after the first spawn: the next spawn masks it.
    (proj / "id_ed25519").write_text("KEY")
    assert _inside(s, f"wc -c < {proj}/id_ed25519", fakes, "probe2.log") == ["0"]
    assert (proj / ".env/token").read_text() == "T"


@pytest.mark.parametrize("name,target", [
    (".env", "folder"), (".ssh", "file"), (".env", "/usr/bin/bash"), ("id_rsa", "file")])
def test_a_secret_named_link_refuses_the_spawn(tmp_path, monkeypatch, name, target):
    home = tmp_path / "home"
    proj = home / "Projects/p"
    proj.mkdir(parents=True)
    (home / "Documents").mkdir()
    (proj / "credentials").mkdir()
    (proj / "credentials/token").write_text("T")
    (proj / "notes.txt").write_text("n")
    to = {"folder": proj / "credentials", "file": proj / "notes.txt"}.get(target, Path(target))
    (proj / name).symlink_to(to)
    monkeypatch.setenv("HOME", str(home))
    s = scratch.Scratch(tmp_path / "root", {})
    with pytest.raises(scratch.Refused) as e:
        s.sandbox(0)
    assert str(proj / name) in str(e.value) and "Remove the links" in str(e.value)


DRIVER = """
import json, sys, time
sys.path.insert(0, {here!r})
import run, scratch
scratch.REAL_MODELS = __import__("pathlib").Path({models!r})
run.usage_pct = lambda: 0.0
run.machine = lambda: {{}}

def run_one(s, arm, job, task, model):
    s.build()
    log = open(s.logs / "probe.log", "wb")
    s.proc = s.spawn(["/bin/bash", "-c", "sleep 600"], log)
    print("ready", s.proc.pid, flush=True)
    time.sleep(600)

run.run_one = run_one
sys.exit(run.main(["--jobs", "web", "--tasks", "web-01", "--arms", "alone",
                   "--root", {root!r}, "--out", {out!r}]))
"""


@needs_bwrap
@pytest.mark.parametrize("sig", [signal.SIGTERM, signal.SIGHUP])
def test_a_signal_to_the_driver_leaves_nothing_behind(fakes, sig):
    root, out = fakes / "root", fakes / "out.json"
    driver = fakes / "driver.py"
    driver.write_text(DRIVER.format(here=str(HERE), models=str(fakes / "models"),
                                    root=str(root), out=str(out)))
    p = subprocess.Popen([sys.executable, "-B", str(driver)], stdout=subprocess.PIPE, text=True,
                         env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"})
    try:
        line = []
        while line[:1] != ["ready"]:
            line = p.stdout.readline().split()
            assert line, "the driver ended before it was ready"
        pgid = int(line[1])
        p.send_signal(sig)
        assert p.wait(timeout=30) == 0
    finally:
        if p.poll() is None:
            p.kill()
    assert not root.exists()
    assert f"signal {int(sig)}" in json.loads(out.read_text())["stopped"]
    time.sleep(0.2)
    with pytest.raises(ProcessLookupError):
        os.killpg(pgid, 0)
