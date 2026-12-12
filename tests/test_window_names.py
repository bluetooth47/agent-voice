"""Multi-agent M7b: the agents' names inside an open window.

Inside an open-mic or follow-up window the wake engine is not fed, so a name
moves a sentence only when `crew.route()` finds it at the start of Whisper's
transcript, and Whisper wrote "Soar", "Azul" and "Fido" for names it had not
been told (bench/FINDINGS.md §63). Since M7b a window's capture is
transcribed with the configured agents' names leading the prompt, ahead of
the vocabulary; a wake word's capture keeps the prompt it had. A name still
measured to fail with that is flagged on its agent's card.

Nothing here needs numpy, a model or a microphone: Whisper is a function
that records the prompt it was handed, and the frame loop is
tests/frame_loop.py's scripted one.
"""
from __future__ import annotations

import ast
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "daemon"))
sys.path.insert(0, str(ROOT / "tests"))

from test_mic_floor import crew, crew_pipe, utterance  # noqa: E402,F401 -- fixtures

VOCAB = "Hyprland, Omarchy, Quickshell."
LOUD = b"\x00\x40" * 3200
QUIET = b"\x00\x00" * 3200


# --- the prompt, in the real Pipeline ------------------------------------------

@pytest.fixture
def pipe():
    """A real `wake_listen.Pipeline` holding only what a capture's
    transcription touches. Whisper records each prompt; building a model
    fails the test, because nothing here may rebuild one."""
    import wake_listen
    p = object.__new__(wake_listen.Pipeline)
    p._vocab = VOCAB
    p._pool = ThreadPoolExecutor(max_workers=1)
    p.prompts = []

    def whisper(pcm, prompt):
        p.prompts.append(prompt)
        return f"piece {len(p.prompts)}"
    p._whisper_text = whisper

    def no_model(size):
        raise AssertionError("the transcription model was rebuilt")
    p._load_whisper = no_model
    yield p
    p._pool.shutdown(wait=True)


def two_pieces(utt):
    """Four seconds of speech, a pause, two more: two pieces, the second
    transcribed with the first as its context. Returns the transcript."""
    for _ in range(20):
        utt.add(LOUD, True)
    utt.add(QUIET, False)
    utt.add(QUIET, False)               # the pause: piece one goes to Whisper
    for _ in range(10):
        utt.add(LOUD, True)             # kept: it was long enough to stand alone
    text, _ = utt.finish()
    return text


def test_a_windows_prompt_starts_with_the_names(pipe):
    """Every piece of a window's capture, the second one with the transcript
    so far after the vocabulary, starts with the names as the wake word's
    second check writes them (FINDINGS §24). The mutation: drop `names`
    from transcribe_piece's prompt, and both pieces lose them."""
    text = two_pieces(pipe.new_utterance(names=["theo", "sora", "hazel"]))
    assert text == "piece 1 piece 2"
    assert pipe.prompts == ["Theo, Sora, Hazel. " + VOCAB,
                            "Theo, Sora, Hazel. " + VOCAB + " piece 1"]


def test_a_wake_capture_prompt_is_unchanged(pipe):
    """No names: the vocabulary and the transcript so far, exactly as every
    capture had it before M7b."""
    two_pieces(pipe.new_utterance())
    assert pipe.prompts == [VOCAB, VOCAB + " piece 1"]


def test_no_vocabulary_still_leads_with_the_names(pipe):
    pipe._vocab = None
    utt = pipe.new_utterance(names=["theo", "juno"])
    for _ in range(5):
        utt.add(LOUD, True)
    utt.finish()
    assert pipe.prompts == ["Theo, Juno."]


def test_the_second_check_writes_names_the_same_way():
    """One spelling of the names for both prompts: the window's and the
    wake word's second check's."""
    import wake_listen
    assert wake_listen.names_prompt(["hey theo", "sora", ""]) == "Hey Theo, Sora."
    assert wake_listen.names_prompt([]) == ""
    src = (ROOT / "daemon" / "wake_listen.py").read_text()
    body = src[src.index("    def _whisper_names"):]
    body = body[:body.index("\n    def ", 10)]
    assert "names_prompt(names)" in body


# --- which captures get them -----------------------------------------------------

def test_every_capture_the_loop_opens_says_what_kind_it_is():
    """The names reach a window because each capture the run loop opens goes
    through `Daemon.new_capture_utterance(kind)`. A capture made straight
    from the pipeline would be a window with no names in it, silently."""
    import wake_listen
    tree = ast.parse((ROOT / "daemon" / "wake_listen.py").read_text())
    direct = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.FunctionDef) or node.name == "new_capture_utterance":
            continue
        for call in ast.walk(node):
            if (isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute)
                    and call.func.attr == "new_utterance"
                    and isinstance(call.func.value, ast.Attribute)
                    and call.func.value.attr == "pipe"):
                direct.append((node.name, call.lineno))
    assert not direct, direct
    assert wake_listen.Daemon.WINDOW_KINDS == {"open", "followup"}


def test_one_agent_alone_gets_no_names(daemon):
    """Nobody to tell apart: a single agent's window prompt is unchanged."""
    daemon._main.name = "theo"
    assert daemon.window_names() == []


def test_one_agent_and_the_guide_get_no_names(daemon):
    """The first-install tour: one agent, and the Guide in `self.crew`. The
    Guide is not an agent to tell apart, so the window prompt is unchanged
    and nothing is flagged. The mutation: `if not self.crew` in place of
    counting agents that are not the Guide, which gave ["theo"]."""
    from crew import Persona
    daemon._main.name = "juno"
    g = daemon.crew["guide"] = Persona("guide", {"id": "guide", "label": "Guide"})
    g.guide = True
    assert daemon.window_names() == []
    assert "name_problems" not in daemon.crew_fields()


def test_the_guide_is_not_a_name(crew):
    """The Guide's id is in no setting, so it is not told to Whisper."""
    from crew import Persona
    g = crew.crew["guide"] = Persona("guide", {"id": "guide", "label": "Guide"})
    g.guide = True
    assert crew.window_names() == ["theo", "sora", "hazel"]


def test_an_open_mic_window_has_the_names_and_a_name_in_it_moves_the_sentence(
        crew, monkeypatch):
    """Theo holds the open mic; "Hazel, check the docs" said into his window
    is Hazel's, once, and the floor is hers. The window's capture had the
    three names in front of its prompt. Mutation: pass no names for a window
    in new_capture_utterance, and the first assertion fails."""
    import frame_loop
    d = crew
    pipe = crew_pipe("Hazel, check the docs")
    items = [lambda: d.start_open_mic(d._main, say=False)]
    items += [frame_loop.QUIET] * 2 + utterance() + [frame_loop.stop()]
    frame_loop.drive(d, monkeypatch, items, pipe=pipe)
    assert pipe.utterances[0].names == ("theo", "sora", "hazel")
    assert d.sent == [("Hazel", "check the docs")], d.sent
    assert d.open_mic is d.crew["hazel"]


def test_a_follow_up_window_has_the_names_and_a_wake_capture_does_not(crew, monkeypatch):
    """Open mic off. The wake word opens a capture (no names: a wake word's
    prompt is unchanged); "Sora." in it opens her window, a follow-up, which
    has them; "Hazel, check the docs" said there goes to Hazel and nobody
    else."""
    import frame_loop
    d = crew
    pipe = crew_pipe("Sora.", "Hazel, check the docs",
                     feed_wake=frame_loop.wake_on(3), heard="theo")
    items = [frame_loop.QUIET] * 2 + utterance() + [frame_loop.QUIET] * 2 + utterance()
    items += [frame_loop.stop()]
    frame_loop.drive(d, monkeypatch, items, pipe=pipe)
    assert [u.names for u in pipe.utterances[:2]] == [(), ("theo", "sora", "hazel")]
    assert d.sent == [("Hazel", "check the docs")], d.sent


# --- a bare name inside a window moves nothing -------------------------------------

NOTICE = "heard Sora — say what it's for"


@pytest.mark.parametrize("window", ["open", "followup"])
def test_a_bare_name_inside_a_window_moves_nothing(crew, monkeypatch, capsys, window):
    """The person's decision of 2026-12-11 on the sound-alike cost: inside
    an open-mic or follow-up window, "Sora." alone ("Sorta." as Whisper
    writes it, told the names) moves no floor, opens no window and sends
    nothing. M6's notice says so, and a lock takes it off the screen. The
    journal has only the fixed "(only a name ...)" line. Mutation: remove
    the WINDOW_KINDS branch in _bare_name, and the floor moves to Sora (open
    mic) or her window opens (follow-up)."""
    import frame_loop
    d = crew
    pipe = crew_pipe("Sora.", "and the docs")
    if window == "open":
        first = [lambda: d.start_open_mic(d._main, say=False)]
    else:
        first = [lambda: d.invite(d.crew["hazel"])]     # Continue: a follow-up
    opened = []
    items = first + [frame_loop.QUIET] * 2
    items += [lambda: opened.append(d._capture_for)] + utterance()
    items += [frame_loop.QUIET] * 8
    items += [lambda: setattr(d, "locked", True), lambda: d._publish()]
    items += [frame_loop.stop()]
    payloads, _ = frame_loop.drive(d, monkeypatch, items, pipe=pipe)
    holder = d._main if window == "open" else d.crew["hazel"]
    assert opened == [holder]
    assert d.sent == [], d.sent
    assert d.open_mic is (d._main if window == "open" else None)
    # No window of Sora's ever opened, and the floor never named her.
    assert all(p.get("who") != "sora" for _, p in payloads if p["state"] == "followup")
    assert all((p.get("floor") or {}).get("id") != "sora" for _, p in payloads)
    assert len(pipe.utterances) == 1 + (window == "open"), "a window of hers opened"
    notes = [p.get("notice") for _, p in payloads if p["state"] != "locked"]
    assert NOTICE in notes, notes
    locked = [p for _, p in payloads if p["state"] == "locked"]
    assert locked and all(NOTICE not in json_dump(p) for p in locked)
    out = capsys.readouterr().out
    assert "(only a name — nothing to send)" in out and "say what it" not in out


def json_dump(p) -> str:
    import json
    return json.dumps(p, ensure_ascii=False)


def test_a_bare_name_in_a_window_with_no_names_keeps_m3s_rule(daemon, monkeypatch, capsys):
    """One agent and the Guide's tour: the Guide holds the open mic, and no
    names were in its window's prompt (`_window_agents` is empty), so the
    sound-alike reason for the M7b rule does not apply and a bare "Theo."
    is handled as M3 made it -- handed to `address_floor(main,
    "bare-name")` (which the Guide's open mic keeps, W5), no notice. The
    mutation: drop `and self._window_agents()` from _bare_name's branch,
    and the name is answered with the notice instead."""
    import frame_loop
    from crew import Persona
    d = daemon
    d._main.name, d._main.label = "theo", "Theo"
    d.agent.posture = lambda level: f"{level} here"
    g = d.crew["guide"] = Persona("guide", {"id": "guide", "label": "Guide"})
    g.guide, g.agent = True, d.agent
    d.sent, addressed = [], []
    monkeypatch.setattr(d, "dispatch", lambda p, text, *a, **k: d.sent.append((p.label, text)))
    real = d.address_floor
    monkeypatch.setattr(d, "address_floor",
                        lambda p, how, expect=None: (addressed.append((p, how)),
                                                     real(p, how, expect))[1])
    pipe = frame_loop.Pipe("Theo.")
    pipe.names, pipe.conversation = (), False
    items = [lambda: d.start_open_mic(g, say=False)]
    items += [frame_loop.QUIET] * 2 + [frame_loop.LOUD] * 4 + [frame_loop.QUIET] * 6
    items += [frame_loop.stop()]
    payloads, _ = frame_loop.drive(d, monkeypatch, items, pipe=pipe)
    assert pipe.utterances[0].names == ()
    assert (d._main, "bare-name") in addressed, addressed
    assert d.sent == []
    assert "heard Theo — say what it's for" not in [p.get("notice") for _, p in payloads]
    assert "(only a name — listening for Theo)" in capsys.readouterr().out


def test_a_bare_name_as_the_wake_word_still_listens_for_that_agent(crew, monkeypatch, capsys):
    """Outside a window nothing changed: the wake word opens a capture, and
    "Sora." in it opens her window (open mic off), so what is said next is
    hers. No notice."""
    import frame_loop
    d = crew
    pipe = crew_pipe("Sora.", "check the build", feed_wake=frame_loop.wake_on(3),
                     heard="theo")
    items = [frame_loop.QUIET] * 2 + utterance() + [frame_loop.QUIET] * 2 + utterance()
    items += [frame_loop.stop()]
    payloads, _ = frame_loop.drive(d, monkeypatch, items, pipe=pipe)
    assert d.sent == [("Sora", "check the build")], d.sent
    assert "listening for Sora" in capsys.readouterr().out
    assert NOTICE not in [p.get("notice") for _, p in payloads]


# --- reconciled, never constructed once -------------------------------------------

@pytest.fixture
def recon(daemon, monkeypatch, pipe):
    """The daemon with a real Pipeline (above) and agents built from the
    settings by `reconcile_crew`, as the poll builds them."""
    import wake_listen
    from test_crew import SlowAgent, Voice

    def load(program, **kw):
        a = SlowAgent()
        a.name = program
        return a
    monkeypatch.setattr(wake_listen, "load_adapter", load)
    monkeypatch.setattr(wake_listen, "takes_effort", lambda a: True)
    monkeypatch.setattr(wake_listen, "takes_model", lambda a: True)
    pipe.phrase, pipe.names, pipe.unheard = "theo", ["sora", "hazel", "nova"], {}
    daemon.pipe = pipe
    daemon.make_speaker = lambda voice: Voice(voice, [])
    daemon.agent = SlowAgent()
    return daemon


def window_prompt(d) -> str:
    """The prompt of the next open-mic window's first piece."""
    utt = d.new_capture_utterance("open")
    for _ in range(5):
        utt.add(LOUD, True)
    utt.finish()
    return d.pipe.prompts[-1]


def test_a_rename_an_addition_and_a_removal_reach_the_next_window(recon):
    """The names are read when a window opens, from the agents as the
    settings last named them: renaming Sora to Nova, adding Hazel and then
    removing Nova each show in the very next window's prompt, and the model
    is never rebuilt (the fixture's `_load_whisper` fails the test if it
    is). A wake capture in between still has none."""
    cfg = recon.cfg._values
    cfg["voiceAgents"] = [{"name": "sora", "id": "a1"}]
    recon.reconcile_crew()
    assert window_prompt(recon) == "Theo, Sora. " + VOCAB
    cfg["voiceAgents"] = [{"name": "nova", "id": "a1"}]
    recon.reconcile_crew()
    assert window_prompt(recon) == "Theo, Nova. " + VOCAB
    cfg["voiceAgents"] = [{"name": "nova", "id": "a1"}, {"name": "hazel", "id": "a2"}]
    recon.reconcile_crew()
    assert window_prompt(recon) == "Theo, Nova, Hazel. " + VOCAB
    utt = recon.new_capture_utterance("wake")
    utt.add(LOUD, True)
    utt.finish()
    assert recon.pipe.prompts[-1] == VOCAB
    cfg["voiceAgents"] = [{"name": "hazel", "id": "a2"}]
    recon.reconcile_crew()
    assert window_prompt(recon) == "Theo, Hazel. " + VOCAB


# --- a name measured to fail is flagged --------------------------------------------

def test_the_flag_is_for_names_measured_to_fail():
    import crew as crew_mod
    assert crew_mod.window_name_problem("juno") == crew_mod.WINDOW_MISHEARD_PROBLEM
    assert crew_mod.window_name_problem(" Juno ") == crew_mod.WINDOW_MISHEARD_PROBLEM
    for passed in ("theo", "sora", "hazel", "sage", "nova", ""):
        assert crew_mod.window_name_problem(passed) == ""
    # Fixed words, which say what happens and what to do.
    assert crew_mod.WINDOW_MISHEARD_PROBLEM == (
        "Its name is often misheard inside an open window, so what follows "
        "goes to whoever has the floor. Say it as a wake word with no window open, "
        "or pick another name.")


def test_settings_are_told_which_agent_has_a_flagged_name(recon):
    """Juno is flagged, Hazel is not, and Juno's `problem` -- which means
    it cannot be reached, and keeps it out of the send sheet -- is left
    alone: she answers her wake word and anything typed to her."""
    import crew as crew_mod
    recon.pipe.names = ["juno", "hazel"]
    recon.cfg._values["voiceAgents"] = [{"name": "juno", "id": "j1"},
                                        {"name": "hazel", "id": "h1"}]
    recon.reconcile_crew()
    fields = recon.crew_fields()
    assert fields["name_problems"] == {"j1": crew_mod.WINDOW_MISHEARD_PROBLEM}
    assert {c["id"]: c["problem"] for c in fields["crew"]} == {"j1": "", "h1": ""}


def test_the_main_agent_is_flagged_too_but_only_with_another_agent(recon):
    import crew as crew_mod
    recon.pipe.phrase, recon.pipe.names = "juno", ["hazel"]
    recon.cfg._values["voiceAgents"] = []
    recon.reconcile_crew()
    assert "name_problems" not in recon.crew_fields(), "alone, nobody else gets its words"
    recon.cfg._values["voiceAgents"] = [{"name": "hazel", "id": "h1"}]
    recon.reconcile_crew()
    assert recon.crew_fields()["name_problems"] == {"main": crew_mod.WINDOW_MISHEARD_PROBLEM}


def test_an_agent_the_wake_engine_cannot_hear_is_not_called_misheard(recon):
    """Juno configured, but not built: the wake engine cannot hear her
    (`unheard`, as openWakeWord leaves every extra agent), so her name is in
    no window's prompt and her card already says why she cannot be reached.
    A second line calling her misheard in a window would be wrong. The
    mutation: judging configured specs instead of the agents built."""
    recon.pipe.names = ["hazel"]
    recon.pipe.unheard = {"juno": "the openWakeWord engine hears only its own phrase"}
    recon.cfg._values["voiceAgents"] = [{"name": "juno", "id": "j1"},
                                        {"name": "hazel", "id": "h1"}]
    recon.reconcile_crew()
    assert recon.window_names() == ["theo", "hazel"]
    fields = recon.crew_fields()
    assert fields["name_problems"] == {}
    assert {c["id"]: c["problem"] for c in fields["crew"]}["j1"].startswith("the openWakeWord")


def test_a_locked_payload_with_a_flagged_name_is_allowed(recon):
    """The locked payload's allow-list (test_hud_contract.LOCKED_KEYS) with
    Juno built: `name_problems` is a sticky field and rides behind the lock
    -- fixed words, nothing anybody said -- so the allow-list must name it.
    Driven through the daemon's own publish, so taking it off the list
    fails here."""
    import json
    from test_hud_contract import LOCKED_KEYS
    recon.pipe.names = ["juno", "hazel"]
    recon.cfg._values["voiceAgents"] = [{"name": "juno", "id": "j1"},
                                        {"name": "hazel", "id": "h1"}]
    recon.reconcile_crew()
    recon.publish_agent()
    recon.locked = True
    recon._publish()
    payload = json.loads(json.dumps(recon.state._last, default=str))
    assert payload["state"] == "locked"
    assert "j1" in payload["name_problems"]
    assert not set(payload) - LOCKED_KEYS, sorted(set(payload) - LOCKED_KEYS)


def test_the_agents_page_draws_it_where_a_wake_phrase_problem_is_drawn():
    """The card's `problem` line (ui/HeaderStrip's urgent line) carries it,
    after the wake phrase's own problem, for an extra agent and for the
    main one; the Overview's problem list names the agent. What it looks
    like is checked in the preview (bench/preview), not here."""
    page = (ROOT / "pages" / "AgentsPage.qml").read_text()
    block = page[page.index("    problem: !on ? \"\""):page.index("    warning: on && !endpoint")]
    assert block.index("A wake phrase is one to three plain words") < block.index(
        "s.nameProblem(agentId)")
    assert 's.nameProblem("main")' in block
    settings = (ROOT / "Settings.qml").read_text()
    assert "root.vNameProblems = (d.name_problems" in settings
    problems = settings[settings.index("readonly property var problems:"):]
    problems = problems[:problems.index("\n  }\n")]
    assert "nameProblem(id)" in problems and 'page: "agents", agent: id' in problems
