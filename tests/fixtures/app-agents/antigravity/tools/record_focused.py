"""Record one real focused turn on Antigravity (one of the two in this folder).

    ~/.local/share/agentvoice/venv/bin/python \\
        tests/fixtures/app-agents/antigravity/tools/record_focused.py web-agent|visualizer OUT_DIR

Runs the shipped example through the adapter itself, approved in scratch
config, data and Claude folders, on the person's own agy sign-in. The desk is
a stand-in that allows one thing: a file edit inside ~/Pictures/agent-visuals,
the visualizer's declared folder. Anything else is denied. The raw stream goes
to OUT_DIR, 0600, unredacted: `redact()` below makes the copy that is kept,
and it is read by a person before it is committed. The picture it wrote stays
where it is; remove it by hand.
"""
import json
import os
import re
import shutil
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[5]
PROMPTS = {
    "web-agent": "When did Python 3.14.0 come out?",
    "visualizer": "Draw a small SVG picture of a blue circle on a white background. "
                  "Name it blue-circle.",
}
UUID = re.compile(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}")


def redact(lines, home, scratch):
    """The stream with what is the person's taken out: session ids, the home
    folder, the scratch folder, the names of their own skills and commands,
    account facts, the thinking, and what pages and files said."""
    out = []
    for line in lines:
        try:
            m = json.loads(line)
        except ValueError:
            continue
        r = m.get("result")
        if isinstance(r, dict):
            for key in ("models", "modes", "configOptions", "authMethods", "_meta"):
                r.pop(key, None)
        u = (m.get("params") or {}).get("update")
        if isinstance(u, dict):
            kind = u.get("sessionUpdate")
            if kind not in ("tool_call", "tool_call_update", "agent_message_chunk"):
                continue
        for call in (u, (m.get("params") or {}).get("toolCall")):
            if isinstance(call, dict) and "toolCallId" in call:
                for key in ("rawOutput", "content", "args", "_meta"):
                    call.pop(key, None)
                raw = call.get("rawInput")
                if isinstance(raw, dict):
                    for k, v in raw.items():
                        if isinstance(v, str) and len(v) > 400:
                            raw[k] = v[:400] + "…"
        text = json.dumps(m, ensure_ascii=False)
        text = text.replace(str(scratch), "/scratch").replace(str(home), "/person")
        text = text.replace(str(home).lstrip("/"), "person")
        out.append(UUID.sub("redacted-id", text) + "\n")
    return out


def main(name, out):
    out = Path(out).resolve()
    out.mkdir(parents=True, exist_ok=True, mode=0o700)
    home = Path.home()
    for var, sub in (("XDG_CONFIG_HOME", "config"), ("XDG_DATA_HOME", "data"),
                     ("XDG_STATE_HOME", "state"), ("CLAUDE_CONFIG_DIR", "claude")):
        (out / sub).mkdir(exist_ok=True)
        os.environ[var] = str(out / sub)
    skill = out / "claude" / "skills" / "sample-design"
    skill.mkdir(parents=True, exist_ok=True)
    (skill / "SKILL.md").write_text("---\nname: sample-design\ndescription: How a picture is laid "
                                    "out.\n---\nUse plenty of white space and one accent colour.\n")
    sys.path.insert(0, str(REPO / "daemon"))
    import adapters
    import appagents
    import cards
    import focused
    import runtime
    import tooldetect
    runtime._fingerprint_key = tooldetect.tool_key = lambda: b"r" * 32
    folder = appagents.manifests_dir() / name
    assert str(folder).startswith(str(out)), folder
    if not folder.exists():
        shutil.copytree(REPO / "docs" / "app-agents" / "examples" / name, folder)
    shell = runtime.SHELL_JSON
    assert str(shell).startswith(str(out)), shell
    shell.parent.mkdir(parents=True, exist_ok=True)

    def settings(entries):
        shell.write_text(json.dumps({"bar": {"layout": {"right": [
            {"id": runtime.PLUGIN_ID, "saveChats": True, "appAgentApprovals": entries}]}}}))
    settings([])
    agent = runtime.Config().app_view().listing.get(name)
    assert agent.ok, agent.problems
    settings([{"id": name, "fingerprint": agent.fingerprint, "parts": agent.parts,
               "approved": agent.manifest, "level": agent.manifest["level"], "listen": True,
               "program": "agy", "model": "", "effort": "", "at": "2026-12-22T00:00:00Z",
               "alsoLoads": ""}])
    spec = runtime.Config().agent_by_id(name)
    allowed = home / "Pictures" / "agent-visuals"
    asked = []

    class Desk:
        def post(self, fields, timeout=None, on_posted=None, stop=None):
            raw = fields.get("input") or {}
            path = next((raw[k] for k in focused._PATHS if isinstance(raw.get(k), str)), "")
            real = Path(os.path.realpath(path)) if path else None
            yes = (fields["tool"] in ("write_file", "edit_file", "write_to_file",
                                      "replace_file_content")
                   and real is not None and allowed in real.parents)
            asked.append({"tool": fields["tool"], "allowed": yes})
            print("CARD", fields["tool"], fields["summary"][:200], "->", yes)
            return {"allow": yes}

    cards.LOCAL_DESK = Desk()
    import adapters.antigravity as ag
    lines, real = [], ag._parse

    def parse(line):
        lines.append(line)
        return real(line)
    ag._parse = parse
    work = runtime.app_work_dir(name)
    a = adapters.load("agy", level=spec["level"], cwd=str(work), instructions=spec["instructions"],
                      named=name, caller="=person", fingerprint=spec["fingerprint"])
    a.app_changes = tuple(spec["changes"])
    for c in a.send(PROMPTS[name]):
        if c.error or c.tool or c.text:
            print("ERROR" if c.error else "TOOL" if c.tool else "SAY", c.error or c.tool or c.text)
    raw = out / "raw.ndjson"
    raw.write_text("".join(lines))
    raw.chmod(0o600)
    (out / f"{name}-turn.ndjson").write_text("".join(redact(lines, home, out)))
    (out / f"{name}-turn.json").write_text(json.dumps(
        {"argv": ["agy", "acp"], "level": spec["level"], "prompt": PROMPTS[name], "asked": asked},
        indent=1) + "\n")
    print("DID", json.dumps(focused.read(name), indent=1, ensure_ascii=False))


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
