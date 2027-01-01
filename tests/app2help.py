"""A scratch world for the tests of format 2 application agents: a home, a
settings file, a manifests folder and a data folder of their own, the good
folders of tests/fixtures/app-agents/v2, and a fixed key."""
from __future__ import annotations

import copy
import json
import shutil
import types
from pathlib import Path

import appagents
import paths
import permission_hook as hook
import runtime
import tooldetect

ROOT = Path(__file__).resolve().parent.parent
FIX = ROOT / "tests" / "fixtures" / "app-agents"
V2 = FIX / "v2"
GOOD = V2 / "good"
KEY = b"k" * 32
RULES = ("paths.never", "paths.only", "paths.write", "files.contents", "files.limit", "notes.write")


def make(tmp_path, monkeypatch):
    home = tmp_path / "home"
    for sub in ("Documents", "Pictures", "Projects"):
        (home / sub).mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))
    claude = tmp_path / "claude"
    (claude / "skills").mkdir(parents=True)
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(claude))
    root = tmp_path / "config" / "agentvoice" / "app-agents"
    root.mkdir(parents=True)
    data = tmp_path / "data" / "agentvoice"
    data.mkdir(parents=True)
    monkeypatch.setattr(paths, "DATA_DIR", data)
    monkeypatch.setattr(hook, "DATA_DIR", data)
    monkeypatch.setattr(paths, "APP_AGENTS_DIR", data / "app-agents")
    monkeypatch.setattr(paths, "APP_INDEX_DIR", data / "app-index")
    monkeypatch.setattr(runtime, "app_agents_dir", lambda: root)
    monkeypatch.setattr(appagents, "manifests_dir", lambda: root)
    monkeypatch.setattr(runtime, "_fingerprint_key", lambda: KEY)
    monkeypatch.setattr(tooldetect, "tool_key", lambda: KEY)
    shell = tmp_path / "shell.json"
    monkeypatch.setattr(runtime, "SHELL_JSON", shell)
    monkeypatch.setattr(hook, "GRANTS", tmp_path / "grants")
    w = types.SimpleNamespace(home=home, root=root, shell=shell, tmp=tmp_path, values={},
                              data=data, saved=data / "app-agents")
    write(w, voiceAgents=[{"name": "theo", "id": "theo", "agent": "claude", "level": "trusted"}],
          permissions={"claude": "trusted"})
    return w


def write(w, **values):
    w.values.update(values)
    w.shell.write_text(json.dumps({"bar": {"layout": {"right": [
        {"id": runtime.PLUGIN_ID, **w.values}]}}}))


def put(w, agent, page=None, **changes):
    """A good folder, its manifest changed by `changes` (None deletes a
    field) and its settings file by `page` (a function)."""
    folder = w.root / agent
    if not folder.exists():
        shutil.copytree(GOOD / agent, folder)
    m = json.loads((folder / "manifest.json").read_text())
    for k, v in changes.items():
        m.pop(k, None) if v is None else m.__setitem__(k, v)
    (folder / "manifest.json").write_text(json.dumps(m))
    if page is not None:
        s = json.loads((folder / "settings.json").read_text())
        page(s)
        (folder / "settings.json").write_text(json.dumps(s))
    return folder


def agent_now(w, agent):
    got = runtime.Config().app_view().listing.get(agent)
    assert got is not None, agent
    return got


def fp(w, agent):
    return agent_now(w, agent).fingerprint


def approve(w, agent, rules=True, **over):
    """What the page writes on Approve."""
    import appreport
    a = agent_now(w, agent)
    assert a.ok, a.problems
    import appsettings
    entry = {"id": a.id, "fingerprint": a.fingerprint, "parts": a.parts, "approved": a.manifest,
             "level": a.manifest["level"], "listen": True, "program": "claude", "model": "",
             "effort": "", "at": "2026-12-27T10:00:00Z",
             "alsoLoads": runtime.also_loads_digest(runtime.Config().app_view().home)}
    if rules:
        entry["rules"] = [{"key": p["key"], "rule": r, "label": p["label"]}
                          for r, p in appsettings.rule_parts(a.page).items()]
    entry.update(over)
    assert appreport
    write(w, appAgentApprovals=[e for e in w.values.get("appAgentApprovals", [])
                                if e["id"] != agent] + [entry])
    return a.fingerprint


def ask(w, agent, op, actor="page", confirm=False, **fields):
    """One request, at the fingerprint there is now; `confirm` answers a
    `loosens` with itself."""
    import appsettings
    req = {"op": op, "fingerprint": fp(w, agent), **fields}
    got = appsettings.change(agent, json.dumps(req).encode(), actor)
    if confirm and got.get("code") == "loosens":
        got = appsettings.change(agent, json.dumps({**req, "confirm": got["confirm"]}).encode(),
                                 actor)
    return got


def ready(w, agent, **changes):
    """A good agent, its choices made and its approval written."""
    put(w, agent, **changes)
    got = ask(w, agent, "start")
    assert got["ok"], got
    return approve(w, agent)


def choices(w, agent):
    import appsettings
    a = agent_now(w, agent)
    return appsettings.read(agent, a.page, a.parts.get("settings", ""))


def raw(w, agent, name="choices.json"):
    return json.loads((w.saved / agent / name).read_text())


def hold_everything(monkeypatch):
    """As the rules box will have it: Claude Code holds all six."""
    from adapters.claude_code import ClaudeCode
    monkeypatch.setattr(ClaudeCode, "RULE_SUPPORT", {r: "enforced" for r in RULES})


#: What FIX has where the adapter's own words go.
BOX_SAID = "(Antigravity's adapter's own words: what its closed box does not hold it to.)"


def agy_box(monkeypatch, problem=lambda: "", said=lambda: BOX_SAID, box=True):
    """Antigravity as its box has it: the three path rules held. With `box`
    False, as it was before: none."""
    from adapters.antigravity import Antigravity
    no = "refused: Antigravity cannot hold {} yet"
    monkeypatch.setattr(Antigravity, "RULE_SUPPORT", {
        r: "enforced" if box and r.startswith("paths.") else no.format(r) for r in RULES})
    monkeypatch.setattr(Antigravity, "app_problem", staticmethod(problem), raising=False)
    monkeypatch.setattr(Antigravity, "app_disclosure", staticmethod(said), raising=False)
    monkeypatch.setattr(Antigravity, "app_line", staticmethod(lambda: "Held to its folders only"),
                        raising=False)
    monkeypatch.setattr(Antigravity, "app_brief",
                        staticmethod(lambda: "(Antigravity's adapter's own short line.)"), raising=False)


def changed(case):
    """A case of bad.json or warn.json: the good file with one change."""
    value = json.loads((GOOD / case["agent"] / case["file"]).read_text())
    at = value = copy.deepcopy(value)
    for step in case["at"][:-1]:
        at = at[step]
    if case["value"] is None:
        del at[case["at"][-1]]
    else:
        at[case["at"][-1]] = case["value"]
    return value
