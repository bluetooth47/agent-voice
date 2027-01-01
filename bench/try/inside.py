"""What runs in the box (see try.py): this branch's daemon, the Omarchy shell
as installed, and what systemd would do for the daemon. Ends with the shell."""

import json
import os
import re
import signal
import subprocess
import sys
import time
from pathlib import Path

BOX = Path("/run/try-box")
RUN = Path(os.environ["XDG_RUNTIME_DIR"]) / "agentvoice"
VOICE = Path.home() / ".local/share/agentvoice"
PAGE = '{"page": "appagents"}'
#: The two that run on Antigravity, whose Google sign-in is never brought in.
ON_GOOGLE = {"visualizer": "Visualizer", "web-agent": "Web agent"}
CANT = ("It runs on Antigravity. This window brings in no Google sign-in and cannot make "
        "its closed box.")


def daemon():
    """As the unit starts it, with lib/ standing in for the sound and speech
    libraries: there is no microphone, no wake word and no voice."""
    RUN.mkdir(mode=0o700, exist_ok=True)
    with open(BOX / "daemon.log", "ab") as log:
        return subprocess.Popen(
            [str(VOICE / "venv/bin/python"), "-u", str(VOICE / "app/daemon/wake_listen.py"),
             "--no-speak"],
            env=os.environ | {"PYTHONPATH": "/opt/try/lib"}, stdin=subprocess.DEVNULL,
            stdout=log, stderr=log)


def notes():
    """The made-up shared notes, written as the person's own would be."""
    for note in sorted(Path("/opt/try/notes").glob("*.md")):
        subprocess.run(["agentvoice", "agents", "notes", "communal", "write", note.stem],
                       input=note.read_text(), text=True, stdout=subprocess.DEVNULL, check=True)


def cannot_answer(history, done):
    """Say in the window why one of them did not answer, once for each of its
    turns that failed. Returns how much of the history has been read."""
    try:
        with open(history, "rb") as f:
            f.seek(done)
            lines = f.read().split(b"\n")[:-1]
    except OSError:
        return done
    for line in lines:
        done += len(line) + 1
        try:
            entry = json.loads(line)
            name = ON_GOOGLE[entry["agent_id"]] if entry["error"] else ""
        except (ValueError, KeyError, TypeError):
            continue
        if name:
            subprocess.run(["notify-send", "-a", "Try-out", "-t", "20000",
                            f"{name} can't answer in this window", CANT])
    return done


def not_sent(log, done):
    """A typed line Agent Voice refused: it says so beside the microphone, which
    this window hasn't got, so the window says it. Returns how much is read."""
    try:
        with open(log, "rb") as f:
            f.seek(done)
            lines = f.read().split(b"\n")[:-1]
    except OSError:
        return done
    for line in lines:
        done += len(line) + 1
        said = re.sub(r"\x1b\[[0-9;]*m", "", line.decode(errors="replace")).strip()
        got = re.match(r"typed message for “(.+?)” not sent: (.+)", said)
        if got:
            subprocess.run(["notify-send", "-a", "Try-out", "-t", "20000",
                            f"Not sent to {got[1]}", got[2]])
    return done


def end(proc):
    if proc is not None and proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(10)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()


def shell(*args):
    return subprocess.run(["omarchy-shell", "shell", *args], stdout=subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL).returncode == 0


def main():
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    # The box has no network. This is the one way out of it (way_out.py).
    subprocess.Popen(["socat", "TCP-LISTEN:3128,bind=127.0.0.1,fork,reuseaddr",
                      "UNIX-CONNECT:/run/try-host/way-out"], stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    # A session bus of the box's own, so a notice shows in this window.
    bus = Path(os.environ["XDG_RUNTIME_DIR"]) / "bus"
    subprocess.Popen(["dbus-daemon", "--config-file=/opt/try/bus.conf", "--nofork", "--nopidfile",
                      f"--address=unix:path={bus}"], stdin=subprocess.DEVNULL)
    until = time.monotonic() + 5
    while not bus.exists() and time.monotonic() < until:
        time.sleep(0.02)
    os.environ["DBUS_SESSION_BUS_ADDRESS"] = f"unix:path={bus}"
    notes()
    service = daemon()
    with open(BOX / "shell.log", "wb") as log:
        desk = subprocess.Popen(["quickshell", "-n", "-p", "/usr/share/omarchy/shell"],
                                stdin=subprocess.DEVNULL, stdout=log, stderr=log)
    (BOX / "phone.log").touch()
    try:
        size = json.loads((Path.home() / ".local/state/agentvoice/window.json").read_text())["text"]
    except (OSError, ValueError, KeyError):
        size = 100
    with open(BOX / "play.log", "wb") as log:       # things to watch, and the pretend phone
        subprocess.Popen(["quickshell", "-n", "-p", "/opt/try/play"], stdin=subprocess.DEVNULL,
                         env=os.environ | {"TRY_TEXT": str(size)},
                         stdout=log, stderr=log)
    opened, done, told, read = False, set(), 0, 0
    asked = BOX / "service"
    while desk.poll() is None:
        if not opened and (RUN / "pid").exists() and shell("ping"):
            time.sleep(1.5)             # the shell answers before its plugins are read
            opened = shell("summon", "duaneoca.agentvoice", PAGE)
            if opened:
                (BOX / "ready").touch()
        for typed in sorted(Path("/run/try-host").glob("typed-*")):     # try.py ask
            if typed.name not in done:
                done.add(typed.name)
                agent, _, text = typed.read_text().partition(" ")
                subprocess.run(["agentvoice", "type", agent], input=text, text=True)
        told = cannot_answer(RUN / "history.jsonl", told)
        read = not_sent(BOX / "daemon.log", read)
        # The on/off switch: what bin/systemctl was asked to do.
        try:
            want = asked.read_text().strip()
            asked.unlink()
        except FileNotFoundError:
            want = ""
        if want in ("stop", "restart"):
            end(service)
        if want in ("start", "restart") and service.poll() is not None:
            service = daemon()
        time.sleep(0.2)
    end(service)


if __name__ == "__main__":
    main()
