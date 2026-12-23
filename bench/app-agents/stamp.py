#!/usr/bin/env python3
"""Copy stdin to stdout line by line, and to a log with the time each arrived.

    some-cli | python3 -I stamp.py LOG

The bench's `claude` wrapper (scratch.py) runs the real CLI with its stdout
through this, so the daemon reads exactly what the CLI wrote, and the bench
can say afterwards when each stream-json line reached the daemon. A log line
is `<unix time, 6 decimals>\\t<the line as written>`. The first line is the
bench's own, `{"type": "bench_launch"}`, written as this starts (with the
CLI, in the same pipeline): when the process was launched, which the CLI's
first line can come well after. The log is 0600: it holds whatever the
model said.
"""
from __future__ import annotations

import os
import sys
import time


LAUNCH = b'{"type": "bench_launch"}\n'


def main() -> int:
    if len(sys.argv) != 2:
        print("usage: stamp.py LOG", file=sys.stderr)
        return 2
    fd = os.open(sys.argv[1], os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    out = sys.stdout.buffer
    with os.fdopen(fd, "ab", buffering=0) as log:
        log.write(b"%.6f\t" % time.time() + LAUNCH)
        for line in iter(sys.stdin.buffer.readline, b""):
            try:
                out.write(line)
                out.flush()
            except BrokenPipeError:
                # The daemon stopped reading: keep logging what the CLI says.
                out = open(os.devnull, "wb")
            log.write(b"%.6f\t" % time.time() + line)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
