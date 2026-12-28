"""Writes tests/fixtures/app-agents/v2/hold.json: the report's `hold` as the
real code gives it, for made-up settings the size of a lived-in set-up (five
voice agents who nearly all reach each other, three application agents, nine
tool switches). For the preview and the contract test.

    python3 -B bench/hold/make_cases.py TMP        TMP: an empty folder
"""
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "daemon"), str(ROOT / "tests")]
import app2help as h  # noqa: E402
import pytest  # noqa: E402

import held_report  # noqa: E402
import hold  # noqa: E402
import holdhelp  # noqa: E402
import runtime  # noqa: E402

NAMES = ("theo", "sora", "juno", "kit", "wren")
MORE = {"from": "wren", "to": "main", "allow": ["ask"], "askFirst": False}


def settings() -> dict:
    ids = ("main", *NAMES)
    links = [{"from": a, "to": b, "allow": ["ask", "delegate", "message", "pass"] if a != "wren"
              else ["ask"], "askFirst": a == "kit"} for a in ids for b in ids
             if a != b and (a, b) not in (("wren", "main"), ("kit", "juno"))]
    fp = "on:" + "ab" * 16
    return {
        "voiceAgents": [{"id": n, "name": n, "label": n.title(),
                         "agent": "codex" if n == "juno" else "claude",
                         "level": "ask" if n == "wren" else "trusted",
                         **({"notesWrite": "deny"} if n == "wren" else {})} for n in NAMES],
        "mainName": "Hazel", "permissions": {"claude": "trusted"}, "crewLinks": links,
        "desktopTools": True, "browserTools": True, "projectDir": "~/Projects",
        "mainTools": {"desktop": "on", "browser": "on", "omarchySkill": "on",
                      **{f"mcp:{n}": fp for n in ("blender", "freecad", "notes-archive")},
                      **{f"cli:{n}": fp for n in ("gh", "jq", "ffmpeg")}}}


def main(tmp: Path) -> None:
    out = {}
    with pytest.MonkeyPatch.context() as m:
        w = holdhelp.make(tmp, m)
        for a in ("file-agent", "notes-helper", "watcher"):
            h.put(w, a)
            holdhelp.forge_choices(w, a)
            h.approve(w, a)
        h.write(w, **settings())

        def case(name):
            out[name] = held_report.top(runtime.Config(), True)
        (hold.folder() / "record.json").unlink()
        (w.data / "audit.log").unlink()
        case("first")
        kept = dict(w.values)
        w.values.clear()
        h.write(w)
        for f in ("chats", "app-agents"):
            shutil.rmtree(w.data / f, ignore_errors=True)
        (w.data / "audit.log").unlink(missing_ok=True)
        case("new")
        h.write(w, **kept)
        for a in ("file-agent", "notes-helper", "watcher"):
            holdhelp.forge_choices(w, a)
        assert holdhelp.confirm()["ok"]
        case("none")
        holdhelp.save(w, neverTouch=["~/Documents/private"])
        h.write(w, neverTouch=[], crewLinks=[*settings()["crewLinks"], MORE], voiceAgents=[
            {**e, **({"level": "trusted", "projectDir": "/",
                      "extraArgs": ["--a-long-flag", "with-a-value"]} if e["id"] == "wren" else {})}
            for e in settings()["voiceAgents"]])
        holdhelp.forge_choices(w, "file-agent", lookIn=["~", "/etc"], limit=20)
        case("burst")
        h.write(w, neverTouch=["~/Documents/private"], voiceAgents=settings()["voiceAgents"])
        holdhelp.forge_choices(w, "file-agent")
        case("one")
        # A saved approval that is of other files than the ones there now.
        words = w.root / "watcher" / json.loads((w.root / "watcher" / "manifest.json").read_text())["instructions"]
        was = words.read_text()
        words.write_text(was + "\nOne more line.\n")
        other = holdhelp.entry(w, "watcher")
        words.write_text(was)
        saved = w.values["appAgentApprovals"]
        h.write(w, appAgentApprovals=[other if e["id"] == "watcher" else e for e in saved])
        case("files")
        h.write(w, appAgentApprovals=saved)
        (hold.folder() / "record.json").write_text("{")
        h.write(w, crewLinks=[], mainTools={}, voiceAgents=settings()["voiceAgents"][:2])
        case("lost")
    (ROOT / "tests/fixtures/app-agents/v2/hold.json").write_text(
        json.dumps(out, indent=1, ensure_ascii=False) + "\n")
    for k, v in out.items():
        print(k, v["state"], len(v["changes"]), "rows")


main(Path(sys.argv[1]).resolve())
