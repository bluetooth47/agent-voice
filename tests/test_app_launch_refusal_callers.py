"""Two callers launching the same application agent each hear their own
launch's refusal (FXB 4).

The daemon keeps the fixed code of a throwaway launch refused for a caller
until collab reads it (`launch_refusal`, G1 item 15 amendment 2b). Keyed by
the agent's id alone, two agents asking the same application agent at once
took each other's: a second launch refused for another reason overwrote the
first's code, and a second launch cleared it on its way in, so the first
caller heard the other's sentence, or none. Keyed by (id, caller word), each
reads its own. On test_app_running's world (scratch manifests, no `claude`).
"""
from __future__ import annotations

import collab
import runtime
from test_app_called import APP, app  # noqa: F401
from test_app_running import d, world  # noqa: F401


def _refusing(monkeypatch, d, codes: dict):
    """The launch check refuses each caller with its own code (any caller
    is one the daemon answers to)."""
    monkeypatch.setattr(d.cfg, "caller_refusal", lambda word, target="": "")

    def check(agent_id, fingerprint, caller, adapter, cfg=None):
        return runtime.AppLaunch("refused here", code=codes[caller])
    monkeypatch.setattr(runtime, "app_launch_check", check)


def _task(d, frm: str) -> collab.Task:
    return collab.Task(id=collab.new_id(), kind="delegate", frm=frm, to=APP, chain=[frm],
                       entry="agent", request="look it up", frm_label=frm,
                       to_label="Web agent", fp=d.app.agent.fingerprint)


def test_interleaved_refusals_each_reach_their_own_caller(app, monkeypatch):
    """Theo's launch is refused (cli-changed), then Sora's (not-accepted),
    and only then does collab read either. Mutation: key `_launch_refused`
    by `p.id` alone again (store and read), and Theo is told Sora's."""
    d = app
    _refusing(monkeypatch, d, {"main": "cli-changed", "sora": "not-accepted"})
    assert d.side_adapter(d.app.persona, caller="main") is None
    assert d.side_adapter(d.app.persona, caller="sora") is None
    assert d.launch_refusal(APP, "main") == "cli-changed"
    assert d.launch_refusal(APP, "sora") == "not-accepted"
    assert d.collab._launch_why(_task(d, "main")) == collab.refusal_sentence("cli-changed")
    assert d.collab._launch_why(_task(d, "sora")) == collab.refusal_sentence("not-accepted")
    # The main agent's word is the same however the task spells it.
    assert d.launch_refusal(APP, "") == "cli-changed"
    assert d.launch_refusal(APP, None) == ""


def test_another_callers_launch_does_not_clear_this_ones_refusal(app, monkeypatch):
    """Theo's launch is refused; Sora's launch begins (and fails before the
    check, with no folder) before collab reads Theo's. Mutation: pop
    `(p.id, word)` made `p.id`-wide at the top of `_app_side_adapter`, and
    Theo hears only "could not start"."""
    d = app
    _refusing(monkeypatch, d, {"main": "cli-changed", "sora": "not-accepted"})
    assert d.side_adapter(d.app.persona, caller="main") is None

    def no_folder(agent_id, fresh=False):
        raise OSError("no room")
    monkeypatch.setattr(runtime, "app_work_dir", no_folder)
    assert d.side_adapter(d.app.persona, caller="sora") is None
    assert d.launch_refusal(APP, "sora") == ""
    assert d.launch_refusal(APP, "main") == "cli-changed"
    assert d.collab._launch_why(_task(d, "main")) == collab.refusal_sentence("cli-changed")


def test_a_launch_that_returns_before_the_check_leaves_no_old_code(app, monkeypatch):
    """FXB round 1: side_adapter returns before _app_side_adapter when the
    agent has no adapter; an earlier refused launch's code for the same
    caller is cleared all the same. Mutation: drop the pop at the top of
    side_adapter, and the caller is told the earlier launch's reason."""
    d = app
    _refusing(monkeypatch, d, {"main": "cli-changed"})
    assert d.side_adapter(d.app.persona, caller="main") is None
    assert d.launch_refusal(APP, "main") == "cli-changed"
    monkeypatch.setattr(d.app.persona, "agent", None)
    assert d.side_adapter(d.app.persona, caller="main") is None
    assert d.launch_refusal(APP, "main") == ""
    assert d.collab._launch_why(_task(d, "main")) == ""


def test_a_maker_never_asked_is_not_answered_with_an_old_code(app, monkeypatch):
    """FXB round 1: collab's _side_for gives an application agent nothing
    from a maker that takes no caller word, without calling it; the daemon's
    code then is an earlier launch's. Mutation: `asked=True` in _fresh_turn,
    and the caller is told the earlier refusal's sentence."""
    from test_app_leftovers import delegate_task
    d = app
    _refusing(monkeypatch, d, {"main": "cli-changed"})
    assert d.side_adapter(d.app.persona, caller="main") is None
    assert d.launch_refusal(APP, "main") == "cli-changed"
    d.side_adapter = lambda p: None                     # an older stand-in: no caller
    reply, state, reason, code = d.collab._fresh_turn(delegate_task(d))
    assert (reply, state) == ("", "failed")
    assert reason == "Web agent could not start.", reason
