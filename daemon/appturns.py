"""A turn of an application agent, noted as it goes by (the app agents v2
contract, sections 6 and 10): what it did, for its page, and which files it
wrote, for the services. The one place both are told, whoever the turn was for
and whichever program ran it.

It reads the stream and changes nothing in it."""
from __future__ import annotations

import time

WRITERS = {"Write": "file_path", "Edit": "file_path", "MultiEdit": "file_path",
           "NotebookEdit": "notebook_path"}
READERS = {"Read": "file_path", "NotebookRead": "notebook_path"}
SEARCHES = ("Glob", "Grep", "mcp__agentvoice-app__index_search",
            "mcp__agentvoice-app__folder_list")
KEPT = 4096         # characters of the reply its title is made from


def _count(n: int, one: str, many: str) -> list[str]:
    return [f"{one if n == 1 else many.format(n)}"] if n else []


def watched(agent, stream, cfg):
    """`stream`, a turn's chunks, passed on as they come; once it ends, or is
    let go, the turn is noted. Any other agent's stream is handed back as it
    is."""
    if not getattr(agent, "app_fingerprint", ""):
        return stream
    return _watched(agent, stream, cfg)


def _watched(agent, stream, cfg):
    began = time.time()
    text, error, refused, finished = "", False, False, False
    calls: dict[str, tuple[str, str]] = {}
    wrote, read, searched = [], set(), 0
    before = ""         # what it said before its last tool: "I'll look for it"
    try:
        for chunk in stream:
            if chunk.text and len(text) < KEPT:
                text += chunk.text
            if chunk.activity:
                before, text = text if text.strip() else before, ""
                name, given = chunk.activity.get("name"), chunk.activity.get("input") or {}
                path = given.get(WRITERS.get(name) or READERS.get(name) or "")
                calls[chunk.activity.get("id")] = (name, path if isinstance(path, str) else "")
            if chunk.tool_done and not chunk.tool_failed:
                name, path = calls.pop(chunk.tool_done, ("", ""))
                if name in WRITERS and path:
                    wrote.append(path)
                elif name in READERS and path:
                    read.add(path)
                elif name in SEARCHES:
                    searched += 1
            if chunk.error:
                error = True
                refused = refused or bool(getattr(chunk.error, "code", ""))
            finished = finished or bool(chunk.done)
            yield chunk
    finally:
        close = getattr(stream, "close", None)
        try:
            if callable(close):
                close()
        finally:
            how = ("refused" if refused else "failed" if error else
                   "done" if finished else "stopped")
            _note(agent, cfg, began, how, wrote, text if text.strip() else before,
                  _count(searched, "searched once", "searched {} times")
                  + _count(len(read), "opened 1 file", "opened {} files")
                  + _count(len(set(wrote)), "changed 1 file", "changed {} files"))


def _note(agent, cfg, began, how, wrote, text, facts) -> None:
    try:
        import appactivity
        import appservices
        import callerword
        who = callerword.parse(getattr(agent, "caller", ""))
        if who is None:
            return
        title = {"stopped": "Stopped", "failed": "It could not finish",
                 "refused": "Agent Voice stopped it"}.get(how) \
            or appactivity.title_of(text, cfg.get_bool("saveChats"))
        appservices.turn_over(agent.named, began, how, wrote, title, facts,
                              "you" if who[0] == callerword.PERSON else who[0])
    except Exception:  # noqa: BLE001 -- a note never costs a turn
        pass
