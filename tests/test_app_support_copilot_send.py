"""E6p fix round 2: the second lock on Copilot. Whatever the daemon decided,
CliAgent.send() starts no process for an application agent's turn: one
handed a caller word or an approval fingerprint (anything but None or ""),
or named with an id an application agent claims, asked fresh on every turn.
It yields one error naming the backend and a refused rule from the
instance's own table, and Popen is never reached.

On test_app_launch's world: scratch manifests and settings, and a Popen
that records each start and raises, so a test sees whether one was tried
and no CLI ever runs."""
from __future__ import annotations

import pytest

import adapters
import runtime
from adapters.cli_agent import COPILOT_APP_SUPPORT, CliAgent
from test_app_launch import put, world  # noqa: F401

FP = "0123456789abcdef0123456789abcdef"
HEAD = "Agent Voice did not start it: copilot cannot run an application agent"
#: Values a guard word may take that are not "no word" (None or "").
ODD = ["=person", "main", FP, 0, False, b"", b"x", [], 1.5, "x"]


@pytest.fixture(autouse=True)
def installed(monkeypatch):
    """adapters.load returns None for a CLI that is not installed; the bare
    runner has no copilot."""
    monkeypatch.setattr(CliAgent, "available", lambda self: True)


def _turn(adapter, session_id=None) -> list:
    return list(adapter.send("hello", session_id))


def _refused(world, adapter, session_id=None) -> str:
    chunks = _turn(adapter, session_id)
    assert world.started == [], "Popen was reached"
    assert len(chunks) == 1 and chunks[0].error and not chunks[0].text, chunks
    return chunks[0].error


@pytest.mark.parametrize("caller", [runtime.PERSON_CALLER, "main"])
@pytest.mark.parametrize("session", [None, "saved-session-1234"])
def test_words_through_load_start_nothing(world, caller, session):
    """A launch adapters.load hands both words (the daemon's way), fresh or
    resuming, refuses with the backend and the first rule this caller's side
    of the table refuses. Mutation: drop the app_refusal() call from send()
    and Popen is reached."""
    a = adapters.load("copilot", named="web-agent", caller=caller, fingerprint=FP)
    assert a is not None and a.caller == caller and a.app_fingerprint == FP
    who = "person" if caller == runtime.PERSON_CALLER else "callers"
    side = "for you" if who == "person" else "for other agents"
    reason = COPILOT_APP_SUPPORT[who]["level"][len("refused: "):]
    assert _refused(world, a, session) == f"{HEAD}: it cannot enforce level {side} ({reason})"


@pytest.mark.parametrize("which", ["caller", "app_fingerprint"])
@pytest.mark.parametrize("value", ODD, ids=repr)
def test_any_word_handed_over_starts_nothing(world, which, value):
    """Any value but None or "" on either word counts as handed over,
    falsey ones and non-strings included. Mutation: test the words with
    plain truthiness (`caller or fingerprint`) and 0, False, b"" and []
    start a process."""
    a = CliAgent("copilot")
    setattr(a, which, value)
    assert _refused(world, a).startswith(HEAD)


def test_a_claimed_id_with_no_words_starts_nothing(world):
    """A launch that lost both words but whose id an application agent
    claims (a manifest folder of that name) is one. Mutation: drop
    `or self._claimed()` and it starts."""
    put(world)
    a = CliAgent("copilot", named="web-agent")
    assert a.caller == "" and a.app_fingerprint == ""
    assert _refused(world, a).startswith(HEAD + ": it cannot enforce level for other agents")


def test_an_id_claimed_after_the_adapter_was_built_starts_nothing(world):
    """The live case: a copilot voice agent starts, then an application agent
    claims its id, and its next turn starts nothing. Looked up on every
    send, never cached. Mutation: work out `_claimed()` once in __init__
    and the second turn starts."""
    a = CliAgent("copilot", named="web-agent")
    _turn(a)
    assert len(world.started) == 1, "the voice agent's first turn starts"
    world.started.clear()
    put(world)
    assert _refused(world, a).startswith(HEAD)


@pytest.mark.parametrize("named", [0, False, [], b"", b"web-agent", ["web-agent"], 1.5],
                         ids=repr)
def test_an_id_that_is_not_a_string_starts_nothing(world, named):
    """Only None and "" are no id; any other non-string counts as claimed,
    falsey or not. Mutation: `if not named: return False` and 0, False, []
    and b"" start a process."""
    assert _refused(world, CliAgent("copilot", named=named)).startswith(HEAD)


def test_a_claimed_lookup_that_raises_starts_nothing(world, monkeypatch):
    """Mutation: catch the lookup's error inside _claimed and answer False,
    and the turn starts."""
    def boom(self, agent_id):
        raise OSError("cannot look")
    monkeypatch.setattr(runtime.Config, "app_claimed", boom)
    why = _refused(world, CliAgent("copilot", named="helper"))
    assert why == f"{HEAD} (whether this is one could not be checked: OSError)"


def test_a_word_that_cannot_be_compared_starts_nothing(world):
    class Odd:
        def __eq__(self, other):
            raise ValueError("no")
        __hash__ = object.__hash__
    a = CliAgent("copilot")
    a.caller = Odd()
    assert _refused(world, a).startswith(HEAD)


def test_a_template_with_no_table_says_so(world, monkeypatch):
    a = CliAgent("copilot")
    a.APP_SUPPORT = None
    a.caller = runtime.PERSON_CALLER
    assert _refused(world, a) == f"{HEAD}: it has no support table"


@pytest.mark.parametrize("named", ["", None, "helper"])
def test_a_plain_copilot_voice_agent_still_starts(world, named):
    """Control: no words and an unclaimed id (or none) reach Popen, through
    load and built directly."""
    for a in (adapters.load("copilot", named=named or ""), CliAgent("copilot", named=named)):
        world.started.clear()
        chunks = _turn(a)
        assert len(world.started) == 1, chunks
        assert world.started[0][0][0] == "copilot"


def test_load_hands_copilot_its_id(world):
    """adapters.load gives a CLI template its id like any adapter that takes
    one. Mutation: put back `kwargs.pop("named", None)` in load's CLI-template
    branch and the id is lost."""
    a = adapters.load("copilot", named="web-agent")
    assert a is not None and a.named == "web-agent"


def test_the_live_case_through_load(world):
    """A copilot voice agent loaded the daemon's way with an unclaimed id
    starts on its first send; once an application agent claims that exact id
    (a manifest folder of that name), its next send, with no words, starts
    nothing. Mutation: put back the loader's `kwargs.pop("named", None)` and
    the second turn starts."""
    a = adapters.load("copilot", named="web-agent")
    assert a.caller == "" and a.app_fingerprint == ""
    _turn(a)
    assert len(world.started) == 1, "the voice agent's first turn starts"
    world.started.clear()
    put(world)
    assert (world.root / "web-agent").is_dir()
    assert _refused(world, a).startswith(HEAD)


class _Pipe:
    def __init__(self, lines=()):
        self.lines, self.written = list(lines), []

    def write(self, text):
        self.written.append(text)

    def close(self):
        pass

    def __iter__(self):
        return iter(self.lines)

    def read(self, *a):
        return ""

    def readline(self, *a):
        return ""


def test_the_id_goes_nowhere_but_the_claim_lookup(world, monkeypatch):
    """CliAgent's id is for _claimed() only: not in the argv, not in what is
    fed on stdin, and no environment is handed (the child inherits the
    daemon's, which has no such word)."""
    seen = {}

    class Proc:
        def __init__(self, argv, **kw):
            seen["argv"], seen["kw"], seen["proc"] = list(argv), kw, self
            self.stdin, self.stdout, self.stderr = _Pipe(), _Pipe(["hi\n"]), _Pipe()
            self.returncode = 0

        def wait(self, *a, **k):
            return 0

        def poll(self):
            return 0
    import subprocess
    monkeypatch.setattr(subprocess, "Popen", Proc)
    marker = "zq-marker-id"
    a = adapters.load("copilot", named=marker)
    assert a.named == marker
    chunks = _turn(a)
    assert any(c.text for c in chunks), chunks
    assert all(marker not in part for part in seen["argv"])
    assert "env" not in seen["kw"]
    fed = "".join(seen["proc"].stdin.written)
    assert "hello" in fed and marker not in fed
