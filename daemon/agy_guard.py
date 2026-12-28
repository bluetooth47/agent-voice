"""What runs *inside* an application agent's closed box on Antigravity
(agy_sandbox.py makes the box). Standard library only: the box holds this
file and nothing else of Agent Voice.

Two jobs, one file:

- `hook POLICY`: agy's `PreToolUse` hook, a list of allowed tools. **It is the
  second wall, never the first.** agy goes ahead with a tool when its hook
  crashes, is slow, talks nonsense or is missing (recorded on 1.6.2), so
  `closed.sh`, written beside this file, answers "deny" for all of those; and
  when agy never loads its hooks at all, nothing here runs. What holds then is
  the box.
- `inner POLICY SOCKET -- agy acp`: the first program in the box. It starts
  the box's only way out (127.0.0.1 -> the relay's socket), makes the guard
  answer a call it must refuse and one it must allow, and starts agy only when
  both answers are right.
"""
import json
import os
import socket
import subprocess
import sys
import threading

ALLOW = '{"decision": "allow"}'
REFUSED = "Not one of the tools this agent was approved for."
#: Exit codes of `inner`, read by agy_sandbox: which part failed.
NO_GUARD, NO_WAY_OUT = 97, 96
#: What it says on stderr once agy may start.
UP = "agentvoice-box: up"
PORT = 3128
PROBE = "agentvoice_probe"


def say(allowed: bool) -> None:
    print(ALLOW if allowed else json.dumps({"decision": "deny", "reason": REFUSED}))
    sys.stdout.flush()


def hook(policy: str) -> None:
    """One tool call on stdin, one answer on stdout. Every failure denies."""
    ok = False
    try:
        with open(policy, encoding="utf-8") as f:
            tools = json.load(f)["tools"]
        said = json.load(sys.stdin)
        call = said.get("toolCall")
        name = call.get("name") if isinstance(call, dict) else said.get("toolName")
        ok = isinstance(tools, list) and isinstance(name, str) and name in tools
    except BaseException:       # noqa: BLE001 -- what cannot be judged is refused
        ok = False
    say(ok)


def asks(command: str, tool: str) -> bool:
    """Whether the hook, run as agy runs it, allows `tool`."""
    done = subprocess.run(["/bin/sh", "-c", command], input=json.dumps(
        {"toolCall": {"name": tool, "args": {}}}).encode(), capture_output=True, timeout=9)
    return done.returncode == 0 and done.stdout.decode().strip() == ALLOW


def guard_works(policy: str, hooks: str) -> bool:
    """The guard refuses a tool nobody has and allows one it should, run by
    the very command agy will find in its hooks file."""
    with open(hooks, encoding="utf-8") as f:
        command = json.load(f)["agentvoice"]["PreToolUse"][0]["hooks"][0]["command"]
    with open(policy, encoding="utf-8") as f:
        tools = json.load(f)["tools"]
    return not asks(command, PROBE) and (not tools or asks(command, tools[0]))


def pipe(a, b) -> None:
    try:
        while True:
            got = a.recv(65536)
            if not got:
                break
            b.sendall(got)
    except OSError:
        pass
    for s in (a, b):
        try:
            s.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass


def way_out(listener, path: str) -> None:
    while True:
        c = listener.accept()[0]
        try:
            u = socket.socket(socket.AF_UNIX)
            u.connect(path)
        except OSError:
            c.close()
            continue
        for ends in ((c, u), (u, c)):
            threading.Thread(target=pipe, args=ends, daemon=True).start()


def inner(policy: str, sock: str, hooks: str, argv: list) -> int:
    try:
        listener = socket.create_server(("127.0.0.1", PORT))
        threading.Thread(target=way_out, args=(listener, sock), daemon=True).start()
    except OSError:
        return NO_WAY_OUT
    try:
        if not guard_works(policy, hooks):
            return NO_GUARD
    except Exception:           # noqa: BLE001 -- a guard that cannot be tried does not work
        return NO_GUARD
    print(UP, file=sys.stderr, flush=True)
    return subprocess.call(argv)


if __name__ == "__main__":
    if sys.argv[1:2] == ["hook"]:
        hook(sys.argv[2])
    elif sys.argv[1:2] == ["inner"]:
        code = inner(sys.argv[2], sys.argv[3], sys.argv[4], sys.argv[6:])
        os._exit(code if 0 <= code < 256 else 1)
