"""The tools Agent Voice itself gives an application agent: which there are,
who is handed one, and the daemon's side of a call (the app agents v2
contract, section 10). app_mcp.py is the server the agent's program starts.

A lane registers its tool from its own module, one line:

    apptools.register("index_search", due, schema, handle)

- `due(spec, caller) -> bool`: whether this agent, started for this caller
  word, has it. On top of what is fixed here (`_floor`): a lane can narrow who
  is given a tool, never widen it.
- `schema`: {"description": text, "inputSchema": {...}}, in the keywords
  appagents' own checker knows. The arguments are held to it before `handle`.
- `handle(call, args) -> (ok, text)`: run in the daemon, on the call's thread.

Who is calling is never read from the call. The kernel says which process is
at the other end of the socket, and the daemon's own launch records
(claude_code.InitMarks) say which agent that process runs, who it was started
for, and that its turn is under way. Everything about its approval and its
choices is then read fresh. What cannot be told is a refusal.
"""
from __future__ import annotations

import callerword

#: The server's name, and so the first part of every tool's.
SERVER = "agentvoice-app"
#: Every tool there will be, and nothing else. Each passes the permission hook
#: with no card, so a name is added here on purpose or not at all.
NAMES = ("index_search", "folder_list", "watch_add", "watch_list", "watch_stop", "ask_app", "settings_propose")
#: Imported by name; they register as they are read.
MODULES = ("appindex", "appwatch", "appasks", "appproposals")
TEXT_MAX = 64 * 1024
#: Lines of files an agent may be shown in one turn by a search.
LINES_A_TURN = 30

_tools: dict[str, tuple] = {}
#: What the module being read has registered so far (appservices.load_modules).
_staged: dict[str, tuple] | None = None
_loaded = False


def register(name, due, schema, handle) -> None:
    """Raises on a name that is not in NAMES, one given twice, or a schema
    this cannot hold arguments to."""
    import appagents
    into = _tools if _staged is None else _staged
    if name not in NAMES or name in _tools or name in into:
        raise ValueError(f"not a tool to register: {str(name)[:40]}")
    if not isinstance(schema, dict) or not isinstance(schema.get("description"), str) \
            or not isinstance(schema.get("inputSchema"), dict) \
            or schema["inputSchema"].get("additionalProperties") is not False \
            or appagents._unknown_keywords(schema["inputSchema"]):
        raise ValueError(f"{name}: its arguments cannot be checked")
    into[name] = (due, schema, handle)


class NotRead(Exception):
    """Which tools there are is not known yet: never taken for none."""


def _load() -> None:
    import sys

    import appservices
    if not appservices.load_once(sys.modules[__name__], MODULES):
        raise NotRead("its tools are still being read")


def _floor(name: str, spec: dict, word: str) -> bool:
    """What has to hold whatever the lane says."""
    who = callerword.parse(word)
    tools = spec.get("appTools")
    if who is None or not isinstance(tools, list) or name not in NAMES:
        return False
    if name in ("index_search", "folder_list"):
        return "index" in tools
    if name.startswith("watch_"):
        return "watch" in tools and isinstance(spec.get("watches"), dict)
    if name == "ask_app":
        # No chains: one that was itself asked by an application agent asks nobody.
        return bool(spec.get("asks")) and not who[1]
    return word == callerword.PERSON and spec.get("page") is not None


def due(spec, word) -> list[str]:
    """The names of the tools this launch is handed; a tool there is doubt
    about is not among them. Raises NotRead when none can be told."""
    if not isinstance(spec, dict) or spec.get("kind") != "app" or spec.get("format") != 2:
        return []           # nothing to import for a version 1 agent
    _load()
    out = []
    for name in NAMES:
        if name not in _tools:
            continue
        try:
            if _floor(name, spec, word) and _tools[name][0](spec, word) is True:
                out.append(name)
        except Exception:  # noqa: BLE001 -- unsure: not handed
            continue
    return out


def listed(spec, word) -> list[dict]:
    """As the server lists them."""
    return [{"name": n, "description": _tools[n][1]["description"],
             "inputSchema": _tools[n][1]["inputSchema"],
             "annotations": {"readOnlyHint": n in ("index_search", "folder_list", "watch_list")}}
            for n in due(spec, word)]


_TURN_OVER = "Not done: the turn that asked is over."


class Call:
    """One call, as the daemon knows it. `agent` who is calling, `caller` the
    word its process was started under, `origin` who is behind an application
    agent that asked ("" when nobody is), `spec` the agent as approved now,
    `rule_sets` every set of rules it is held to here, its own first."""
    __slots__ = ("agent", "caller", "origin", "spec", "rule_sets", "pid", "launch", "_marks",
                 "_turn")

    def __init__(self, agent, caller, origin, spec, rule_sets, pid, launch, marks, turn) -> None:
        self.agent, self.caller, self.origin = agent, caller, origin
        self.spec, self.rule_sets, self.pid, self.launch = spec, rule_sets, pid, launch
        self._marks, self._turn = marks, turn

    @property
    def turn(self) -> int:
        """Which of the launch's turns made this call, whichever runs now."""
        return self._turn

    def live(self) -> bool:
        """Whether the turn that made this call is still the one under way.
        False when it can't be told."""
        try:
            return (self._marks.launch_for(self.pid) is self.launch
                    and self.launch.turn == self._turn)
        except Exception:  # noqa: BLE001
            return False

    @property
    def lines_left(self) -> int:
        """Lines of files this turn may still be shown."""
        return self.launch.lines_left()

    def take_lines(self, n: int) -> int:
        """Use up to `n` of them: how many it may show."""
        return self.launch.take_lines(n)


def answer(tool, args, pid: int, marks=None) -> tuple[bool, str]:
    """The daemon's side of one call from process `pid` (the kernel's word)."""
    try:
        return _answer(tool, args, pid, marks)
    except Exception as e:  # noqa: BLE001
        return False, f"Not done: it could not be checked or carried out ({type(e).__name__})."


#: What only reads, and may name files. Their answer is looked at once more before
#: it goes out: a place put on a list while they were at work is not in it. The
#: others have done something by then, and saying "not done" would be untrue.
READS = ("index_search", "folder_list", "watch_list")


def _held_to(launch) -> tuple[dict | None, list, str]:
    """(the agent as approved now, every set of rules it is held to, why it may
    not go on), all from one reading of the settings."""
    import apprules
    from runtime import Config, app_ready_spec
    cfg = Config()
    why = cfg.caller_refusal(launch.caller, launch.agent)
    spec, not_ready = app_ready_spec(cfg, launch.agent, launch.fingerprint, launch.program)
    if why or spec is None:
        return None, [], why or not_ready
    sets, why = apprules.sets_for(cfg, spec, launch.caller)
    return (None, [], why) if why else (spec, sets, "")


def _answer(tool, args, pid, marks):
    import appagents
    if marks is None:
        from adapters.claude_code import INIT_MARKS as marks
    launch = marks.launch_for(pid)
    turn = getattr(launch, "turn", 0)
    if launch is None:
        return False, "Not done: that did not come from an application agent's running turn."
    who = callerword.parse(launch.caller)
    if who is None:
        return False, "Not done: who this agent is working for can't be told."
    spec, sets, why = _held_to(launch)
    if spec is None:
        return False, f"Not done: {why}."
    if tool not in due(spec, launch.caller):
        return False, "Not done: you were not given that tool."
    if not isinstance(args, dict):
        return False, "Not done: the arguments must be an object."
    _due, schema, handle = _tools[tool]
    wrong = appagents._errors(args, schema["inputSchema"], schema["inputSchema"])
    if wrong:
        return False, f"Not done: {wrong[0]}"
    if marks.launch_for(pid) is not launch or launch.turn != turn:
        return False, _TURN_OVER
    got = handle(Call(launch.agent, launch.caller, who[1], spec, sets, pid, launch, marks, turn),
                 args)
    if not (isinstance(got, tuple) and len(got) == 2 and isinstance(got[1], str)):
        return False, "Not done: it gave no answer."
    if tool in READS:
        _, now, why = _held_to(launch)
        if why:
            return False, f"Not done: {why}."
        if now != sets:
            return False, "Not done: what it may look at changed meanwhile. Ask again."
    if marks.launch_for(pid) is not launch or launch.turn != turn:
        # What it found is for the turn that asked, and that is over.
        return False, _TURN_OVER
    return got[0] is True, got[1][:TEXT_MAX]
