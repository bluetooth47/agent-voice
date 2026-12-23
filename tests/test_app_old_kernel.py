"""On Linux before 6.5 no application agent is started, and the person is
told why (G1, the person's follow-up of 2026-12-21).

An application agent's hook believes that a turn's init was checked only
from a listener pinned by a pidfd (SO_PEERPIDFD, Linux 6.5); without one
every tool it tries is refused (permission_hook.NO_PIDFD). Starting it
anyway gave a turn that could do nothing and said little. So:

- the launch check refuses the launch itself, with its own audit code
  (`old-kernel`), for the person and for another agent asking;
- the person hears a sentence that says the kernel is too old and that
  application agents need Linux 6.5 or newer (failure.py), an agent asking
  is told the same in fixed words (collab.py), and the Application Agents
  tab's card says the same;
- the recipe's troubleshooting table has the row.

The missing constant is faked the ways the init gate's tests fake it: no
SO_PEERPIDFD in the socket module on an architecture with no known number,
and a number the kernel does not know.
"""
from __future__ import annotations

import socket
from pathlib import Path

import pytest

import audit
import collab
import failure
import permission_hook as hook
import runtime
from test_app_launch import adapter, approve, put, turn, world  # noqa: F401

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(params=["no-constant", "unknown-to-the-kernel"])
def old_kernel(request, monkeypatch):
    if request.param == "no-constant":
        monkeypatch.delattr(socket, "SO_PEERPIDFD", raising=False)
        import platform
        monkeypatch.setattr(platform, "machine", lambda: "mips")
    else:
        monkeypatch.setattr(hook, "_pidfd_opt", lambda: 0x7FFE)
    assert not hook.pidfd_supported()
    return request.param


@pytest.mark.skipif(not hook.pidfd_supported(), reason="this kernel is before Linux 6.5")
def test_this_kernel_runs_them():
    assert runtime.kernel_refusal() == ""


def test_a_kernel_that_pins_peers_runs_them(monkeypatch):
    """The supported path, on any kernel (G1 round 1: deterministic)."""
    monkeypatch.setattr(hook, "pidfd_supported", lambda: True)
    assert runtime.kernel_refusal() == ""
    monkeypatch.setattr(hook, "pidfd_supported", lambda: False)
    assert runtime.kernel_refusal() == runtime.OLD_KERNEL


@pytest.mark.parametrize("caller", [runtime.PERSON_CALLER, "theo"])
def test_the_launch_check_refuses_with_its_own_code(world, old_kernel, caller):
    """Approved and supported, but not started: the kernel's reason and
    code. Mutation: drop the `kernel_refusal()` test in _app_launch_check,
    and the person's launch goes ahead (a callers' is refused, for an
    unknown caller, with another code)."""
    put(world)
    agent = approve(world)
    got = runtime.app_launch_check(agent.id, agent.fingerprint, caller, adapter(world, agent))
    assert got.why == runtime.OLD_KERNEL and got.code == "old-kernel"
    assert "6.5" in got.why


def test_the_person_hears_why_and_which_version(world, old_kernel):
    """The person's own turn: nothing starts, the error is the launch's
    sentence, and what is said names the agent, the kernel and 6.5 --
    never the general "it would not run as you approved it". Mutation: drop
    the old_kernel kind in failure._KINDS, and the general sentence is
    said."""
    put(world)
    agent = approve(world)
    error = turn(adapter(world, agent))
    assert world.started == []
    assert runtime.OLD_KERNEL in error
    kind = failure.classify(error)
    assert kind == "old_kernel"
    said = failure.spoken(kind, "claude", error, label="Web agent", app=True, audited=True)
    assert said == ("Agent Voice did not start Web agent: this computer's Linux kernel is too "
                    "old. Application agents need Linux 6.5 or newer.")


def test_an_agent_asking_is_told_the_same_in_fixed_words():
    assert "old-kernel" in audit.APP_REFUSALS
    assert set(collab.REFUSAL_SAID) == set(audit.APP_REFUSALS)
    said = collab.refusal_sentence("old-kernel")
    assert "too old" in said and "Linux 6.5 or newer" in said


def test_only_our_own_sentence_is_the_kernels():
    """A CLI's text that mentions an old kernel is not ours."""
    assert failure.classify("kernel too old: need 6.5") != "old_kernel"
    assert failure.classify("AppRefused: Agent Voice did not start it: "
                            + runtime.OLD_KERNEL + ".") == "old_kernel"


def test_the_tabs_card_says_the_same(world, old_kernel):
    """The backend line on the card reads `why` (ApplicationAgentsPage's
    "Cannot run on ..."). Mutation: drop the kernel in _backend, and it
    says it can run."""
    put(world)
    approve(world)
    (a,) = runtime.Config().app_report()["agents"]
    assert a["backend"]["ok"] is False and a["backend"]["why"] == runtime.OLD_KERNEL


def test_the_recipe_has_the_troubleshooting_row():
    text = (ROOT / "docs" / "app-agents" / "recipe.md").read_text()
    assert "Linux 6.5" in text and "old-kernel" in text
