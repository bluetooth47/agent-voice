#!/usr/bin/env python3
"""The Guide's point-at tools: an MCP server on stdio (walkthrough plan W4).

Handed only to the Guide (W5), the way desktop_mcp.py and crew_mcp.py are
handed to an agent: an adapter flag adds it, and its name is in
tooldetect.RESERVED, so a server found on the machine cannot pose as it.

argv is `tour_mcp.py <program> [<agent id>]`, the convention the other two
share.

Six tools, none of which changes anything:

- `targets()` -- the catalogue (guide_points.catalogue): every id, the
  surface and page it is on, and its label. Answered here.
- `show(target, note)` -- light one target and put a short note beside it.
- `clear()` -- take the light away.
- `offer(key, value, why)` -- put a proposed value for one preference on
  screen. Nothing changes unless the person clicks Apply.
- `covered(stop)` -- tick a stop of the tour's route for the summary (W5).
- `guide_search(words)` -- short passages from Agent Voice's own guides
  (guide_search.py: a fixed list of files, words only). Answered here. It is
  the Guide's only search: Claude Code's Glob and Grep are refused to it.

`show`, `clear`, `offer` and `covered` are checked here (an id from the catalogue, an
offerable key, a value its schema allows) and then sent over the daemon's
socket `$RUNDIR/crew/calls.sock`, where the kernel names the calling
process. The daemon judges them again -- only the Guide's own running
turn, never over a permission card or a locked screen, one show a second --
and draws them (guide_points.Pointer). Nothing goes in argv, and this
server writes nothing anywhere.
"""
from __future__ import annotations

import json
import secrets
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import desktop_mcp  # noqa: E402  -- the protocol helpers and the stdio loop
from desktop_mcp import PROTOCOLS, ToolError, _error, _result, _tool  # noqa: E402
import guide_points  # noqa: E402
import guide_search  # noqa: E402

SERVER = "agentvoice-tour"
VERSION = "0.1"
#: How long a call waits for the daemon.
WAIT_S = 10.0

_TARGET = {"type": "string", "maxLength": 80,
           "description": "A target id from targets(), like setting:openMicIdleMin or stop:mute"}

TOOLS = [
    _tool("targets", "Everything you can point at: each target's id, whether it is on the bar, "
          "its popup, the readout or the settings, the settings page it is on, and its label.",
          read_only=True),
    _tool("show", "Light one control on the person's screen and put a short note beside it, "
          "so they can see what you are talking about. Opens the settings on the right page "
          "when it needs to. One thing at a time, at most once a second. Never changes "
          "anything: the person clicks.",
          {"target": _TARGET,
           "note": {"type": "string", "maxLength": 400,
                    "description": "One or two short sentences shown beside it, plain text "
                                   f"(cut at {guide_points.NOTE_MAX} characters)"}},
          ["target"], read_only=True),
    _tool("clear", "Take the light away.", read_only=True),
    _tool("offer", "Propose a new value for one preference (a voice, speaking speed, the wake "
          "phrase, how long open mic stays open, where the readout sits, and the like) on a "
          "card beside its control. Nothing changes unless the person clicks Apply. Permission "
          "levels, tools, skills, crew links and project folders can never be offered: point "
          "at those and say where to click.",
          {"key": {"type": "string", "maxLength": 40, "description": "The setting's key"},
           "value": {"description": "The proposed value: true/false, a number, or words"},
           "why": {"type": "string", "maxLength": 400,
                   "description": "One line on why, shown on the card"}},
          ["key", "value"], read_only=True),
    _tool("covered", "Say you have covered one stop of the tour's route, so the summary at the "
          "end can tick it. Call it once you have talked a stop through.",
          {"stop": {"type": "string", "maxLength": 40,
                    "description": "The stop's id from the route, like bar-icon or open-mic"}},
          ["stop"], read_only=True),
    _tool("guide_search", "Look something up in Agent Voice's own guides: how it is used, its "
          "agents, permissions, privacy, what each setting does, making an application agent, "
          "fixing problems. Gives back a few short passages, each with its file and heading.",
          {"words": {"type": "string", "maxLength": guide_search.TEXT_MAX,
                     "description": "Two to six plain words from the question, like: "
                                    "saved chats privacy"}},
          ["words"], read_only=True),
]
NAMES = frozenset(t["name"] for t in TOOLS)
#: Sent to the daemon; `targets` and `guide_search` are answered here. Equal
#: to guide_points.TOOLS by a test, as NAMES is to permission_hook.TOUR_TOOLS.
DAEMON_TOOLS = frozenset(guide_points.TOOLS)


def named() -> str:
    """This agent's id from argv, "" for none."""
    return sys.argv[2] if len(sys.argv) > 2 else ""


def _checked(name: str, args) -> dict:
    """The arguments, checked here first so a bad call costs no trip."""
    if name not in NAMES:
        raise ToolError(f"No tool called {name}.")
    if not isinstance(args, dict):
        raise ToolError("The arguments must be an object.")
    allowed = set(next(t for t in TOOLS if t["name"] == name)["inputSchema"]["properties"])
    extra = set(args) - allowed
    if extra:
        raise ToolError(f"{name} takes no {', '.join(sorted(extra))}.")
    if name == "show":
        target = args.get("target")
        if not isinstance(target, str) or target not in guide_points.catalogue():
            raise ToolError(f"There is no target “{str(target)[:80]}”. Call targets() for the "
                            f"list; nothing was lit.")
        note = args.get("note", "")
        if not isinstance(note, str):
            raise ToolError("The note must be text.")
        return {"target": target, "note": guide_points.clean_note(note)}
    if name == "offer":
        value, why = guide_points.check_offer(args.get("key"), args.get("value"))
        if why:
            raise ToolError(why)
        reason = args.get("why", "")
        if not isinstance(reason, str):
            raise ToolError("why must be text.")
        return {"key": args["key"], "value": value, "why": guide_points.clean_note(reason)}
    if name == "covered":
        stop = args.get("stop")
        if not isinstance(stop, str) or stop not in {st["id"] for st in guide_points.steps()}:
            raise ToolError(f"There is no stop “{str(stop)[:40]}” on the route.")
        return {"stop": stop}
    if name == "guide_search":
        return {"words": args.get("words")}
    return {}


def call(name: str, args) -> str:
    """Run one tool and return its text. Raises ToolError."""
    args = _checked(name, args)
    if name == "targets":
        return json.dumps(guide_points.listing(), ensure_ascii=False)
    if name == "guide_search":
        return guide_search.search(args["words"])
    import collab
    got = collab.send_call({"id": secrets.token_hex(12), "tool": name, "from": named(),
                            "args": args}, WAIT_S)
    if got is None:
        raise ToolError("Agent Voice did not answer (is it running?), so nothing was shown.")
    if not got["ok"]:
        raise ToolError(got["text"])
    return got["text"]


def handle(message: dict) -> dict | None:
    """One JSON-RPC message in, one response out (None for a notification)."""
    if not isinstance(message, dict):
        return _error(None, -32600, "invalid request")
    mid = message.get("id")
    method = message.get("method")
    if mid is None:
        return None
    if method == "initialize":
        params = message.get("params") or {}
        asked = params.get("protocolVersion") if isinstance(params, dict) else None
        return _result(mid, {
            "protocolVersion": asked if asked in PROTOCOLS else PROTOCOLS[0],
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": SERVER, "version": VERSION},
            "instructions": "Point at Agent Voice's own controls on the person's screen while "
                            "you explain them. You can light a control and offer a value for a "
                            "preference; you cannot change anything. The person clicks.",
        })
    if method == "ping":
        return _result(mid, {})
    if method == "tools/list":
        return _result(mid, {"tools": TOOLS})
    if method == "tools/call":
        params = message.get("params") or {}
        name = params.get("name") if isinstance(params, dict) else None
        args = (params.get("arguments") or {}) if isinstance(params, dict) else {}
        try:
            out = call(str(name), args)
        except ToolError as e:
            return _result(mid, {"content": [{"type": "text", "text": str(e)}], "isError": True})
        except Exception as e:          # noqa: BLE001 -- reported, not raised
            return _result(mid, {"content": [{"type": "text", "text": f"{type(e).__name__}: {e}"}],
                                 "isError": True})
        return _result(mid, {"content": [{"type": "text", "text": str(out)}]})
    return _error(mid, -32601, f"no method {method}")


def servers(program: str, agent: str = "") -> dict:
    """This server's entry under `mcpServers`, for the Guide."""
    args = [str(Path(__file__).resolve()), program] + ([agent] if agent else [])
    return {SERVER: {"type": "stdio", "command": sys.executable, "args": args}}


#: What Codex strips from an MCP server's environment and this one needs:
#: the runtime directory, for the daemon's socket.
CODEX_ENV = ("XDG_RUNTIME_DIR",)


def codex_config(program: str, agent: str = "") -> list[str]:
    """The `-c` options that start this server inside one `codex exec`.
    Nothing it does needs a question, so Codex's approval is "approve"."""
    args = [str(Path(__file__).resolve()), program] + ([agent] if agent else [])
    key = f"mcp_servers.{SERVER}"
    return ["-c", f"{key}.command={json.dumps(sys.executable, ensure_ascii=False)}",
            "-c", f"{key}.args={json.dumps(args, ensure_ascii=False)}",
            "-c", f"{key}.env_vars={json.dumps(list(CODEX_ENV))}",
            "-c", f'{key}.default_tools_approval_mode="approve"',
            "-c", f"{key}.tool_timeout_sec={int(WAIT_S) + 5}"]


if __name__ == "__main__":
    desktop_mcp.serve(handler=handle)
