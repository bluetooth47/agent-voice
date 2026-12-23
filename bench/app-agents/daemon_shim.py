#!/usr/bin/env python3
"""Run the Agent Voice daemon with no microphone and no speaker.

    python daemon_shim.py [wake_listen.py's own arguments]

Puts nomic/sounddevice.py in `sys.modules["sounddevice"]` and then runs
`daemon/wake_listen.py` as `__main__`, in this process. The real
`sounddevice` (PortAudio) is never imported here, so no input or output
device can be opened by this daemon whatever its settings say. Children it
starts (the CLI, the hook, the crew server) are ordinary processes: nothing
of this shim reaches them, because it sets no environment variable.

At exit it prints one line saying which `sounddevice` the daemon ran with,
so the log of every bench run carries the proof.
"""
from __future__ import annotations

import importlib.util
import runpy
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
DAEMON = REPO / "daemon" / "wake_listen.py"


def install_fake() -> object:
    spec = importlib.util.spec_from_file_location("sounddevice", HERE / "nomic" / "sounddevice.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    sys.modules["sounddevice"] = module
    return module


def main() -> int:
    if "sounddevice" in sys.modules:
        print("bench: sounddevice was imported before the shim; refusing", file=sys.stderr)
        return 2
    install_fake()
    sys.argv = [str(DAEMON), *sys.argv[1:]]
    sys.path.insert(0, str(DAEMON.parent))
    code = 0
    try:
        runpy.run_path(str(DAEMON), run_name="__main__")
    except SystemExit as e:
        code = e.code if isinstance(e.code, int) else (0 if e.code is None else 1)
    finally:
        used = sys.modules.get("sounddevice")
        fake = bool(getattr(used, "BENCH_FAKE", False))
        print(f"bench: daemon ran with the stand-in sounddevice: {'yes' if fake else 'NO'}",
              flush=True)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
