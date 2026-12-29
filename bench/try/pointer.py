"""A made-up mouse for a headless try-out: speaks wlr-virtual-pointer to the
sway in the folder it is given, and to nothing else.

    pointer.py FOLDER WxH click X Y | move X Y | wheel X Y STEPS
"""

import os
import socket
import struct
import sys
import time


class Wire:
    def __init__(self, path):
        self.sock = socket.socket(socket.AF_UNIX)
        self.sock.connect(path)
        self.last, self.globals, self.buf = 1, {}, b""

    def new(self):
        self.last += 1
        return self.last

    def send(self, obj, op, body=b""):
        self.sock.sendall(struct.pack("<IHH", obj, op, 8 + len(body)) + body)

    def sync(self):
        done = self.new()
        self.send(1, 0, struct.pack("<I", done))
        while True:
            while len(self.buf) < 8 or len(self.buf) < struct.unpack_from("<H", self.buf, 6)[0]:
                got = self.sock.recv(65536)
                if not got:
                    raise SystemExit("pointer: sway hung up")
                self.buf += got
            obj, op, size = struct.unpack_from("<IHH", self.buf)
            body, self.buf = self.buf[8:size], self.buf[size:]
            if obj == 1 and op == 0:
                raise SystemExit(f"pointer: refused {body[12:]!r}")
            if obj == 2 and op == 0:
                name, n = struct.unpack_from("<II", body)
                self.globals[body[8:8 + n - 1].decode()] = name
            if obj == done:
                return

    def bind(self, what, version):
        got = self.new()
        raw = what.encode() + b"\0"
        self.send(2, 0, struct.pack("<II", self.globals[what], len(raw)) + raw
                  + b"\0" * (-len(raw) % 4) + struct.pack("<II", version, got))
        return got


def main():
    folder, size, what, *nums = sys.argv[1:]
    w, h = map(int, size.split("x"))
    x, y, *more = map(int, nums)
    display = next(n for n in sorted(os.listdir(f"{folder}/sway"))
                   if n.startswith("wayland-") and not n.endswith(".lock"))
    wire = Wire(f"{folder}/sway/{display}")
    wire.send(1, 1, struct.pack("<I", wire.new()))
    wire.sync()
    manager = wire.bind("zwlr_virtual_pointer_manager_v1", 1)
    pointer = wire.new()
    wire.send(manager, 0, struct.pack("<II", 0, pointer))
    wire.sync()

    def now():
        return int(time.monotonic() * 1000) & 0xFFFFFFFF

    def frame():
        wire.send(pointer, 4)
        wire.sync()
        time.sleep(0.05)

    for dx in (3, 0):               # a first small move, then the place itself
        wire.send(pointer, 1, struct.pack("<5I", now(), max(0, x - dx), y, w, h))
        frame()
    if what == "click":
        for state in (1, 0):
            wire.send(pointer, 2, struct.pack("<3I", now(), 0x110, state))
            frame()
    elif what == "wheel":
        steps = more[0]
        for _ in range(abs(steps)):
            way = 1 if steps > 0 else -1
            wire.send(pointer, 5, struct.pack("<I", 0))
            wire.send(pointer, 7, struct.pack("<IIii", now(), 0, way * 15 * 256, way))
            frame()
    time.sleep(0.3)                 # the pointer goes with this program


if __name__ == "__main__":
    main()
