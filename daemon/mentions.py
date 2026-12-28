"""A path after an `@` in a prompt, made plain text again.

Claude Code reads `@/a/file` or `@/a/folder/` in the text of a prompt by
itself: the contents go into the turn with no tool call, so the permission
hook is never asked (shown on 2.1.356: tests/fixtures/mentions/). An agent
that asks another writes that text, so it could have any file read past every
guard. Two things stop it:

- a process that never takes the person's own `@` (an application agent, a
  turn with no tools) is started with Claude Code's switch for it, OFF;
- in any other, words that are not the person's go through `plain` first.

What the person says or types is never changed here.
"""
from __future__ import annotations

import re

#: The environment that turns it off in Claude Code. The recorded turns are
#: for ClaudeCode.APP_RECORDED_CLI, and no other version runs an application agent.
OFF = {"CLAUDE_CODE_DISABLE_FILE_MENTIONS": "1"}
#: U+2060, WORD JOINER: not seen and not white space. Before the `@` it is no
#: longer at the start of a word, where it counts; after it, no path follows.
JOINER = "\u2060"
#: Every `@` but one inside an address (`sam@example.com`), which starts no word.
_AT = re.compile(rf"{JOINER}?(?<![A-Za-z0-9._+-])@{JOINER}?|(?<=[A-Za-z0-9._+-])@(?:{JOINER}|(?![A-Za-z0-9]))")
#: Said wherever a mark was put: an agent copied one into code, where Python
#: refuses it (a real turn, in the review of this).
NOTE = ("[Agent Voice put an invisible mark, U+2060, on each side of an at sign in this text, so that "
        "no program reads a file by it. The marks are not part of the text: leave them out of "
        "anything you write, copy or run.]")


def plain(text) -> str:
    """`text` with no `@` a program reads as a file. The same however often."""
    return _AT.sub(f"{JOINER}@{JOINER}", str(text or ""))


def noted(text) -> str:
    """`plain`, with NOTE ahead of it when it holds a mark and no note yet."""
    out = plain(text)
    return f"{NOTE}\n{out}" if JOINER in out and NOTE not in out else out
