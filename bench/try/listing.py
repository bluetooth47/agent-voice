#!/usr/bin/python3 -IB
"""What a try-out must leave as it was, one line a file: when it changed, its
size, its mode, a hash of what is in it, its path. Only reads. Run it before
and after, into two files, and compare them with diff.

    bench/try/listing.py > before.txt
"""

import hashlib
import os
import stat
from pathlib import Path

HOME = Path.home()
PLACES = [HOME / p for p in (
    ".config/omarchy", ".config/agentvoice", ".local/share/agentvoice",
    ".local/state/agentvoice", ".local/share/agentvoice-plugin",
    ".config/systemd/user/agentvoice.service", ".claude/.credentials.json", ".claude/settings.json")]
PLACES += [Path(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}") / "agentvoice"]


def line(path):
    try:
        st = path.lstat()
        if stat.S_ISLNK(st.st_mode):
            what = "-> " + os.readlink(path)
        elif stat.S_ISREG(st.st_mode):
            with open(path, "rb") as f:
                what = hashlib.file_digest(f, "sha256").hexdigest()
        else:
            what = "folder" if stat.S_ISDIR(st.st_mode) else "other"
    except OSError as e:
        return f"{type(e).__name__} {path}"
    return f"{st.st_mtime_ns} {st.st_size} {stat.S_IMODE(st.st_mode):04o} {what} {path}"


for place in PLACES:
    print(line(place))
    for top, dirs, files in os.walk(place):
        dirs.sort()
        for name in sorted(dirs + files):
            print(line(Path(top, name)))
