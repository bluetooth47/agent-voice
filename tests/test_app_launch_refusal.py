"""G1 item 15 amendment 2b (added to ET by the manager): the daemon says why
a throwaway launch of an application agent for a caller was refused, so
collab can tell the caller. `launch_refusal(id)` is app_launch_check's fixed
code for the last refused launch (never its words: HPB item 6; collab says the
fixed sentence for the code), "" when there was none, and "" again
once a later launch gets past the check; side_adapter still returns None on
a refusal. On test_app_running's world (scratch manifests, no `claude`)."""
from __future__ import annotations

import runtime
from adapters.claude_code import ClaudeCode
from test_app_called import APP, app  # noqa: F401
from test_app_running import SUPPORTED, d, world  # noqa: F401


def test_the_last_refused_launch_says_why_until_one_succeeds(app, monkeypatch):
    """Mutation: drop the `_launch_refused[(p.id, word)] = ...` line and the reason is
    lost; drop the `.pop((p.id, word), None)` and a stale refusal outlives a launch."""
    d = app
    assert d.launch_refusal(APP, "main") == ""
    monkeypatch.setattr(ClaudeCode, "APP_SUPPORT", {
        "person": SUPPORTED["person"],
        "callers": dict(SUPPORTED["callers"], noCrewOut="refused: not recorded")})
    assert d.side_adapter(d.app.persona, caller="main") is None
    code = d.launch_refusal(APP, "main")
    check = runtime.app_launch_check(APP, d.app.agent.fingerprint, "main", ClaudeCode)
    assert check.why and code == check.code, (code, check.code)
    assert check.why not in code
    assert d.launch_refusal("someone-else", "main") == ""
    monkeypatch.setattr(ClaudeCode, "APP_SUPPORT", SUPPORTED)
    side = d.side_adapter(d.app.persona, caller="main")
    try:
        assert side is not None
        assert d.launch_refusal(APP, "main") == ""
    finally:
        side.cancel()
