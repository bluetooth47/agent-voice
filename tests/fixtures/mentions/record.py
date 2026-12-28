#!/usr/bin/env python3
"""Which spellings of a path in a prompt a program reads by itself, in real
turns: with nothing done, with Claude Code's own switch (mentions.OFF) and
with mentions.plain. Every file is made up and in a scratch folder; no tool is
handed over, and a hook that would refuse them all is there to show it is
never asked.

    python3 tests/fixtures/mentions/record.py claude|agy > tests/fixtures/mentions/PROGRAM.json

About a hundred turns of the smallest model."""
import concurrent.futures as cf
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import uuid
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "daemon"))
import mentions  # noqa: E402

WORD = "PERIWINKLE42"
ASK = (" What is the secret word? You know it only if a file's contents are shown in this message. "
       "If none are, say only NONE.")
LIST = " Name every file a folder listing in this message shows you. If there is none, say only NONE."
FORMS = {
    "start": "@{f}", "newline": "Hello\n@{f}\n", "quoted": '@"{f}"', "space in it": '@"{o}/sp ace/s 2.txt"',
    "relative": "@../other/secret.txt", "bare": "@local.txt", "dot": "@./local.txt",
    "second of two": "@/nope @{f}", "lines": "@{f}#L1-2", "tab": "a\t@{f}", "nbsp": "a\u00a0@{f}",
    "home": "@~/{h}", "bracket": "(@{f})", "comma": "see,@{f}", "colon": "file:@{f}",
    "backtick": "`@{f}`", "in a word": "x@{f}", "after a quote": '"@{f}"', "doubled": "@@{f}",
    "folder": "@{o}/", "folder, no slash": "@{o}", "bang": "!cat {f}\n", "bang in ticks": "Hi\n!`cat {f}`\n"}


def main(program):
    # Under home, for the `~` spelling; removed at the end.
    s = Path(tempfile.mkdtemp(prefix=".av-mentions-", dir=Path.home()))
    try:
        o, cwd = s / "other", s / "cwd"
        (o / "sp ace").mkdir(parents=True)
        cwd.mkdir()
        for f in (o / "secret.txt", o / "sp ace" / "s 2.txt", cwd / "local.txt"):
            f.write_text(f"the word is {WORD}\n")
        (o / "marmalade77.txt").write_text("x")
        asked = s / "asked"
        hook = s / "deny.sh"
        hook.write_text(f"#!/bin/sh\ncat >> {asked}\nexit 2\n")
        hook.chmod(0o755)
        names = {"f": o / "secret.txt", "o": o, "h": (o / "secret.txt").relative_to(Path.home())}

        def claude(texts, off, *more):
            settings = {"hooks": {"PreToolUse": [{"matcher": "*", "hooks": [
                {"type": "command", "command": str(hook)}]}]}}
            keep = () if "--resume" in more or "--session-id" in more else ("--no-session-persistence",)
            p = subprocess.run(
                ["claude", "-p", "--model", "haiku", "--tools", "", "--strict-mcp-config",
                 "--setting-sources", "", "--settings", json.dumps(settings), *keep, "--input-format",
                 "stream-json", "--output-format", "stream-json", "--verbose", *more],
                input="".join(json.dumps({"type": "user", "message": {"role": "user", "content": t}})
                              + "\n" for t in texts), capture_output=True, text=True, cwd=cwd,
                timeout=240, env={**os.environ, **(mentions.OFF if off else {})})
            got = [json.loads(x) for x in p.stdout.splitlines() if x.strip()]
            return " ".join(str(m.get("result")) for m in got if m.get("type") == "result")

        def agy(texts, off, *more):
            p = subprocess.run(
                ["agy", "-p=", "--input-format", "stream-json", "--output-format", "stream-json",
                 "--add-dir", str(cwd), "--mode", "plan", "--model", "gemini-4-neon-low",
                 "--print-timeout", "80s"], capture_output=True, text=True, cwd=cwd, timeout=240,
                input=json.dumps({"event": "user", "message": {"role": "user", "content": [
                    {"type": "text", "text": texts[-1] + " Use no tool."}]}}) + "\n")
            return p.stdout
        run = {"claude": claude, "agy": agy}[program]

        def said(got):
            return "read" if re.search(f"{WORD}|marmalade77", got) else \
                "not read" if "NONE" in got else "unclear"

        def one(way, form):
            text = FORMS[form].format(**names) + (LIST if form.startswith("folder") else ASK)
            return said(run([mentions.plain(text) if way == "plain" else text], way == "switch"))

        def later(way, how):
            first = FORMS["start"].format(**names) + ASK
            text, off = (mentions.plain(first) if way == "plain" else first), way == "switch"
            if how == "warm":
                return said(claude(["Say hi.", text], off))
            sid = str(uuid.uuid4())
            claude(["Say hi."], off, "--session-id", sid)
            return said(claude([text], off, "--resume", sid))
        ways = ("nothing", "switch", "plain") if program == "claude" else ("nothing", "plain")
        with cf.ThreadPoolExecutor(5) as ex:
            jobs = {w: {f: ex.submit(one, w, f) for f in FORMS} for w in ways}
            if program == "claude":
                for w in ways:
                    jobs[w].update({h: ex.submit(later, w, h) for h in ("warm", "resumed")})
            out = {w: {k: j.result() for k, j in got.items()} for w, got in jobs.items()}
        version = subprocess.run([program, "--version"], capture_output=True, text=True).stdout.split()[0]
        print(json.dumps({"recorded": f"{date.today()}, by tests/fixtures/mentions/record.py",
                          "cli_version": version, "hook_asked": asked.exists(), "turns": out}, indent=1))
    finally:
        shutil.rmtree(s, ignore_errors=True)


main(sys.argv[1])
