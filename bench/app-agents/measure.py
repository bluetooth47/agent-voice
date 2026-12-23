"""Read one task's numbers out of the stamped stream-json logs.

Every `claude` process the scratch daemon starts writes
`logs/<agent>-<pid>.jsonl` through stamp.py: one line per stream-json line,
`<unix time>\\t<json>`. For a task sent at `sent` to `caller`:

- **first output**: the first line after `sent`, from a caller process, that
  carries text the model wrote (a `text_delta`, or an assistant message with
  text when partial messages are missing). Seconds from `sent`. This is the
  first thing that could be spoken; the daemon's 0.2 s typed-folder poll is
  inside it, the same for every arm.
- **done**: the first `result` after `sent` from a caller process; its
  `result` field is the answer that is scored. When there is none (the
  caller never finished), the token counts are None -- unavailable, left
  out of the medians -- rather than zero.
- **fresh input tokens in the caller**: over the caller's results in the
  task, `input_tokens + cache_creation_input_tokens` -- what the caller's
  context took in that was not read back from the cache. This is the number
  a colleague is meant to keep small.
- **total tokens**: over the caller's turn and every side turn one of its
  asks started, input + cache creation + cache reads + output. The logs
  carry no id linking a side turn to the ask (the crew's task id stays in
  the daemon), so a side process is the ask's when it **starts** between the
  caller's `ask_agent` call and the ask's result coming back (or the
  caller's answer, when no result came); it is then counted whole, even a
  `result` stamped after the caller's answer. The daemon starts a fresh CLI
  for every side turn. A process no ask started -- another request, a later
  turn -- is not counted. A process "starts" at its `bench_launch` line,
  which stamp.py writes as it is launched, or, in logs from before that
  line existed, at its first line. Either way this is an estimate: two
  requests overlapping in time could swap side turns. `side_by` says which
  (None when no side turn was counted).
- **asked**: how many times the caller called `ask_agent`.
- **written**: what the caller put in files with the Write tool, in order,
  leaving out writes the tool reported as failed. A voice agent asked for a
  diagram often saves it to a file and says so rather than read code aloud;
  the diagram scorer reads those files too.
- **agent_written**: what an agent one of the caller's asks started put in
  files with the Write tool, in order, each with the agent it came from
  (`by`): only a call whose own process reported it done (a tool result,
  not an error) before the caller's answer. A process counts when it
  starts inside an ask's window, as for the tokens, whether or not it got
  as far as a result (why a window is enough: the comment in
  task_numbers). Behind main, an application agent
  saves the diagram and main relays where (FINDINGS §66); the diagram
  scorer reads such a file only when the answer gives its path
  (tasks.with_files).

A `result`'s `usage` is the CLI's total for that turn, across all the model
calls in it (checked against its own `iterations` list by the self-test).
"""
from __future__ import annotations

import json
import os
from pathlib import Path

import scratch

USAGE_KEYS = ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens",
              "output_tokens")


def read_logs(folder: Path, root: Path | None = None) -> list[tuple[str, str, float, dict]]:
    """Every parsed line in `folder`, as (agent, process, time, event), in
    time order. One file is one process: `<agent>-<pid>.jsonl`.

    The logs were written inside the sandbox, which can plant a link, a FIFO
    or a device under a log's name, so every file is opened as the rest of
    the bench opens one (scratch.open_regular): confined to `root` (the
    scratch folder; `folder` itself when not given), never through a link,
    never blocking, a regular file or BenchError. `folder` may not be a link
    either."""
    folder = Path(folder)
    root = folder if root is None else Path(root)
    if folder.is_symlink():
        raise scratch.BenchError(f"{folder} is a link, and the bench reads through none")
    scratch.confined(root, folder)
    out = []
    for path in sorted(folder.glob("*-*.jsonl")):
        who = path.name.rsplit("-", 1)[0]
        fd = scratch.open_regular(root, path, os.O_RDONLY)
        with os.fdopen(fd, "r", errors="replace") as f:
            text = f.read()
        for raw in text.splitlines():
            stamp, _, body = raw.partition("\t")
            try:
                t, ev = float(stamp), json.loads(body)
            except ValueError:
                continue
            if isinstance(ev, dict):
                out.append((who, path.stem, t, ev))
    out.sort(key=lambda x: x[2])
    return out


def _has_text(ev: dict) -> bool:
    if ev.get("type") == "stream_event":
        inner = ev.get("event") or {}
        delta = inner.get("delta") or {}
        return (inner.get("type") == "content_block_delta" and delta.get("type") == "text_delta"
                and bool((delta.get("text") or "").strip()))
    if ev.get("type") == "assistant":
        content = (ev.get("message") or {}).get("content") or []
        return any(isinstance(c, dict) and c.get("type") == "text" and (c.get("text") or "").strip()
                   for c in content)
    return False


def _writes(ev: dict) -> list[dict]:
    """What a Write tool call in this event put in a file: {"id", "path", "content"}."""
    if ev.get("type") != "assistant":
        return []
    out = []
    for c in (ev.get("message") or {}).get("content") or []:
        if isinstance(c, dict) and c.get("type") == "tool_use" and c.get("name") == "Write":
            inp = c.get("input") or {}
            if isinstance(inp.get("content"), str):
                out.append({"id": c.get("id") or "", "path": str(inp.get("file_path") or ""),
                            "content": inp["content"]})
    return out


def _failed_tools(ev: dict) -> set[str]:
    """The tool calls this event reports as failed (a tool_result with is_error)."""
    if ev.get("type") != "user":
        return set()
    content = (ev.get("message") or {}).get("content") or []
    if not isinstance(content, list):
        return set()
    return {c.get("tool_use_id") or "" for c in content
            if isinstance(c, dict) and c.get("type") == "tool_result" and c.get("is_error")}


def _tool_uses(ev: dict) -> list[str]:
    if ev.get("type") != "assistant":
        return []
    content = (ev.get("message") or {}).get("content") or []
    return [c.get("name", "") for c in content if isinstance(c, dict) and c.get("type") == "tool_use"]


def usage_total(usage: dict) -> int:
    return sum(int(usage.get(k) or 0) for k in USAGE_KEYS)


def _asks(ev: dict) -> list[str]:
    """The ids of the `ask_agent` calls in this event."""
    if ev.get("type") != "assistant":
        return []
    content = (ev.get("message") or {}).get("content") or []
    return [c.get("id") or "" for c in content if isinstance(c, dict)
            and c.get("type") == "tool_use" and str(c.get("name", "")).endswith("ask_agent")]


def _results_for(ev: dict) -> set[str]:
    """The tool calls this event returns a result for."""
    if ev.get("type") != "user":
        return set()
    content = (ev.get("message") or {}).get("content") or []
    if not isinstance(content, list):
        return set()
    return {c.get("tool_use_id") or "" for c in content
            if isinstance(c, dict) and c.get("type") == "tool_result"}


def last_caller_start(events: list[tuple[str, str, float, dict]], caller: str) -> float:
    """When the caller's last process started: the task's turn, for logs
    with no recorded send time (each task ran on a daemon of its own, which
    got one typed turn; an earlier caller process is not the task's)."""
    starts = {}
    for who, proc, t, _ev in events:
        if who == caller:
            starts.setdefault(proc, t)
    return max(starts.values()) if starts else 0.0


def task_numbers(events: list[tuple[str, str, float, dict]], caller: str,
                 sent: float | None) -> dict:
    """The numbers for one task (see the module docstring). `done_s` is None,
    and so are `fresh_in` and `total`, when the caller never finished.
    `sent` None means not recorded: then the caller's last process is the
    turn (last_caller_start)."""
    if sent is None:
        sent = last_caller_start(events, caller)
    first = done = None
    answer, error = "", False
    fresh = 0
    cost = 0.0
    asked = 0
    tools: list[str] = []
    written: list[dict] = []
    failed: set[str] = set()
    windows: dict[str, list] = {}        # ask id -> [called, answered]
    started: dict[str, float] = {}
    launched: set[str] = set()
    for _who, proc, t, ev in events:
        if ev.get("type") == "bench_launch":
            if proc not in launched:            # the launch line wins over any other
                started[proc] = t
            launched.add(proc)
        elif proc not in launched:
            started.setdefault(proc, t)
    # The caller's turn first: up to its first result after `sent`.
    for who, proc, t, ev in events:
        if t < sent or who != caller:
            continue
        if first is None and _has_text(ev):
            first = t - sent
        names = _tool_uses(ev)
        tools += names
        written += _writes(ev)
        failed |= _failed_tools(ev)
        asked += sum(1 for n in names if n.endswith("ask_agent"))
        for aid in _asks(ev):
            windows[aid] = [t, None]
        for aid in _results_for(ev):
            if aid in windows and windows[aid][1] is None:
                windows[aid][1] = t
        if ev.get("type") == "result":
            usage = ev.get("usage") or {}
            fresh = int(usage.get("input_tokens") or 0) + \
                int(usage.get("cache_creation_input_tokens") or 0)
            done = t
            answer = ev.get("result") or ""
            error = bool(ev.get("is_error"))
            cost += float(ev.get("total_cost_usd") or 0.0)
            by_agent = {who: usage_total(usage)}
            caller_proc = proc
            break
    if done is None:
        by_agent = {}
        caller_proc = None
    # Then every side process one of its asks started, all its results.
    total = sum(by_agent.values())
    side: set[str] = set()
    for who, proc, t, ev in events:
        if proc == caller_proc or who == caller or ev.get("type") != "result":
            continue
        if not any(w[0] <= started[proc] <= (w[1] if w[1] is not None else
                                              done if done is not None else float("inf"))
                   for w in windows.values()):
            continue
        side.add(proc)
        cost += float(ev.get("total_cost_usd") or 0.0)
        if done is None:
            continue
        n = usage_total(ev.get("usage") or {})
        total += n
        by_agent[who] = by_agent.get(who, 0) + n
    written = [{"path": w["path"], "content": w["content"]} for w in written
               if not (w["id"] and w["id"] in failed)]
    # What the asked agents wrote: every process an ask started (by its
    # start, result or not), up to the caller's answer. A start inside the
    # ask's window is enough to tie a process to this task's ask, because
    # of the route, not the logs (which carry no crew task id): run.run_one
    # starts a fresh daemon for every task, types one turn into it, and
    # does not go on until stop() confirms every process of that daemon
    # gone (a BenchError stops the run otherwise); the tasks run one after
    # another; and each task's logs are moved into a folder of its own,
    # the only one task_numbers is given. So no process of another task is
    # in these logs at all, and inside the task only the caller's asks
    # start an agent (the hand-off link allows `ask` alone).
    asked_procs = {proc for who, proc, _t, _ev in events
                   if who != caller and proc != caller_proc and proc in started
                   and any(w[0] <= started[proc] <= (w[1] if w[1] is not None else
                                                     done if done is not None else float("inf"))
                           for w in windows.values())}
    # A Write counts only once its own process reported it done: a tool
    # result for that call, not an error, before the caller's answer. A
    # call with no result (the log ends, an approval never came) wrote
    # nothing anyone can show.
    theirs: list[tuple[str, dict]] = []
    landed: dict[str, set[str]] = {}
    for who, proc, t, ev in events:
        if proc not in asked_procs or (done is not None and t > done):
            continue
        theirs += [(proc, {**w, "by": who}) for w in _writes(ev)]
        content = (ev.get("message") or {}).get("content") if ev.get("type") == "user" else None
        for c in content if isinstance(content, list) else []:
            if isinstance(c, dict) and c.get("type") == "tool_result" and not c.get("is_error") \
                    and c.get("tool_use_id"):
                landed.setdefault(proc, set()).add(c["tool_use_id"])
    agent_written = [{"by": w["by"], "path": w["path"], "content": w["content"]}
                     for proc, w in theirs if w["id"] and w["id"] in landed.get(proc, set())]
    return {"first_s": first, "done_s": None if done is None else done - sent,
            "answer": answer, "error": error,
            "fresh_in": fresh if done is not None else None,
            "total": total if done is not None else None,
            "cost_usd": round(cost, 5), "asked": asked,
            "tools": tools, "written": written, "agent_written": agent_written,
            "by_agent": by_agent,
            # How the side turns were tied to the asks: an estimate either
            # way, there being no request id in the logs.
            "side_by": None if not side else "launch" if side <= launched else "first line"}
