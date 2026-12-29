"""The box's only way out: a proxy on a socket file that connects to Claude's
own address and to nothing else. The box has no network of its own, so neither
this machine's ports nor the house's network nor any other site is there."""

import os
import select
import socket
import threading

HOSTS = {("api.anthropic.com", 443)}
IDLE_S = 900


def _head(conn):
    raw = b""
    while b"\r\n\r\n" not in raw and len(raw) < 8192:
        got = conn.recv(1024)
        if not got:
            break
        raw += got
    return raw


def wanted(raw):
    """(host, port) of a CONNECT to an allowed address, else None."""
    words = raw.split(b"\r\n", 1)[0].split(b" ")
    if len(words) != 3 or words[0] != b"CONNECT" or not raw.endswith(b"\r\n\r\n"):
        return None
    host, _, port = words[1].decode("latin-1").rpartition(":")
    return next((h for h in HOSTS if (host.lower(), port) == (h[0], str(h[1]))), None)


def _serve(conn):
    with conn:
        conn.settimeout(30)
        where = wanted(_head(conn))
        if where is None:
            conn.sendall(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\n\r\n")
            return
        with socket.create_connection(where, timeout=30) as out:
            conn.sendall(b"HTTP/1.1 200 Connection established\r\n\r\n")
            other = {conn: out, out: conn}
            while True:
                ready, _, _ = select.select([conn, out], [], [], IDLE_S)
                if not ready:
                    return
                for side in ready:
                    data = side.recv(65536)
                    if not data:
                        return
                    other[side].sendall(data)


def _one(conn):
    try:
        _serve(conn)
    except (OSError, ValueError):
        pass


def open_at(path):
    """Listen at `path`, on threads that end with this process."""
    sock = socket.socket(socket.AF_UNIX)
    sock.bind(path)
    os.chmod(path, 0o600)
    sock.listen(32)

    def loop():
        while True:
            conn, _ = sock.accept()
            threading.Thread(target=_one, args=(conn,), daemon=True).start()
    threading.Thread(target=loop, daemon=True).start()
