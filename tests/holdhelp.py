"""For the tests of hold and show: a page that announces, writes and confirms,
and an agent that writes straight into the files, key and all."""
from __future__ import annotations

import json
import os

import app2help as h

import appreport
import appsettings
import held_report
import hold
import runtime
import tooldetect
from adapters.claude_code import ClaudeCode

LINK = {"from": "theo", "to": "main", "allow": ["ask", "delegate"], "askFirst": True}


def make(tmp_path, monkeypatch):
    h.hold_everything(monkeypatch)
    # A row's "ready" asks which Claude Code is here: never the machine's, which a
    # CI runner lacks and whose "no answer" a whole worker would keep for a minute.
    monkeypatch.setattr(appreport, "claude_version", lambda: ClaudeCode.APP_RECORDED_CLI)
    monkeypatch.setattr(hold, "_arriving", {})
    monkeypatch.setattr(hold, "_said_yes", {})
    w = h.make(tmp_path, monkeypatch)
    h.write(w, voiceAgents=[{"name": "theo", "id": "theo", "agent": "claude", "level": "ask"}],
            permissions={"claude": "ask"})
    assert confirm()["ok"]          # theo and the main agent are known, with nothing granted
    assert waiting() == []
    return w


def page(op, **fields):
    return hold.request(json.dumps({"op": op, **fields}).encode(), "page")


def save(w, approve=(), **values):
    """A change made on a page: announced, then written. `approve`: the
    application agents whose Approve was pressed for it."""
    for key, now in values.items():
        more = {"approve": list(approve)} if approve else {}
        got = page("about-to", key=key, was=w.values.get(key), now=now, **more)
        assert got["ok"], got
        h.write(w, **{key: now})


def waiting():
    return held_report.top(runtime.Config(), True)["changes"]


def ids():
    return {r["id"] for r in waiting()}


def _grants(only):
    got = {r["id"]: r["digest"] for r in waiting() if not only or r["id"] in only}
    return [{"id": i, "digest": d} for i, d in got.items()]


def confirm(*only):
    return page("confirm", grants=_grants(only))


def undo(*only):
    return page("undo", grants=_grants(only))


def entry(w, agent, **over):
    before = list(w.values.get("appAgentApprovals", []))
    h.approve(w, agent, **over)
    got = next(e for e in w.values["appAgentApprovals"] if e["id"] == agent)
    h.write(w, appAgentApprovals=before)
    return got


def approve(w, agent, **over):
    """Approve on the page: start, about-to, the write."""
    if not (w.root / agent).exists():
        h.put(w, agent)
    got = h.ask(w, agent, "start", confirm=True)
    assert got["ok"], got
    e = entry(w, agent, **over)
    save(w, approve=[agent], appAgentApprovals=[x for x in w.values.get("appAgentApprovals", [])
                                                if x["id"] != agent] + [e])
    return e


def launch(w, agent):
    return runtime.app_launch_check(agent, h.fp(w, agent), "=person",
                                    ClaudeCode.__new__(ClaudeCode))


def spec(agent):
    return runtime.Config().agent_by_id(agent)


def row(agent):
    return next(a for a in runtime.Config().app_report(True)["agents"] if a["id"] == agent)


def forge_choices(w, agent, key=h.KEY, **values):
    """As scout-key's forge_choices: a sealed file with whatever is wanted."""
    a = h.agent_now(w, agent)
    parts = appsettings.settable(a.page)
    d = {"version": 1, "agent": agent, "rev": 99, "at": "2026-12-27T00:00:00Z",
         "page": a.parts["settings"], "keys": {k: appsettings._was(p) for k, p in parts.items()},
         "values": {**{k: p["default"] for k, p in parts.items()}, **values}}
    d["seal"] = tooldetect.fingerprint(appsettings._choices_parts(d), key)
    f = w.saved / agent
    f.mkdir(parents=True, exist_ok=True)
    (f / "choices.json").write_text(json.dumps(d))
    os.chmod(f / "choices.json", 0o600)


def confirm_in(env):
    """For a test that starts a process with folders of its own: there nothing
    counts until it is confirmed, the main agent's usual settings included."""
    import subprocess
    import sys
    subprocess.run([sys.executable, "-B", "-c", "import sys; sys.path[:0] = sys.argv[1:]; "
                    "import holdhelp; assert holdhelp.confirm()['ok']",
                    str(h.ROOT / "daemon"), str(h.ROOT / "tests")], env=env, check=True, timeout=60)


def full(w):
    save(w, voiceAgents=[{"name": "theo", "id": "theo", "agent": "claude", "level": "trusted",
                          "tools": {"desktop": "on", "browser": "off"}, "skillsOff": ["x"],
                          "notesWrite": "deny"}],
         crewLinks=[LINK], crewQuarantine=["theo"], mainTools={"browser": "off"})
    assert waiting() == []


def theo(w, **over):
    e = {**w.values["voiceAgents"][0], **over}
    return [{k: v for k, v in e.items() if v is not None}]
