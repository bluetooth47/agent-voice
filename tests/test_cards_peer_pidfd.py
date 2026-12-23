"""The card clients pin the listener they trust with a pidfd (G1, the
person's follow-up of 2026-12-21).

`cards.ask` (the hook's and the servers' card) believes a listener only when
it is the asker's own ancestor, and `cards._request` (the overlay's show,
answer and talk) only one of this account's. Both read who listens from
the kernel's peer credentials, which name the process that called listen()
even after it exited -- and its pid is then free to come round as somebody
else, an ancestor of the asker's included. So, as the init gate does
(permission_hook._ask_once), the listener is pinned by a pidfd
(SO_PEERPIDFD): one that has gone is not believed, whoever has its pid now.

Where the kernel gives no pidfd (before Linux 6.5) today's behaviour is
kept for voice agents' cards, the pid alone; an application agent's tools
are refused there before any card (permission_hook.NO_PIDFD).

The listener that has gone is real here: it binds and listens, hands the
socket to a child of its own and exits, and the child answers "allow" to
every card. The asker is told that the gone listener's pid is its ancestor
(the namespace test that makes the pid come round for real is the init
gate's scratch suite, adv-hpc/test_adv_pidreuse.py).
"""
from __future__ import annotations

import os
import subprocess
import sys

import pytest

import cards

_POPEN = subprocess.Popen

LISTENER = r"""
import json, os, socket, sys
s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
s.bind(sys.argv[1])
s.listen(8)
gone = sys.argv[2] == "gone"
child = os.fork() if gone else 0
if child == 0:
    if gone:
        os.setsid()
    print(os.getpid(), flush=True)
    sys.stdout.close()
    while True:
        c, _ = s.accept()
        try:
            c.settimeout(2)
            buf = b""
            while b"\n" not in buf:
                chunk = c.recv(65536)
                if not chunk:
                    break
                buf += chunk
            c.sendall(json.dumps({"answer": {"allow": True}, "ok": True,
                                  "text": "yes"}).encode() + b"\n")
        except OSError:
            pass
        finally:
            c.close()
"""


@pytest.fixture
def listener(tmp_path):
    """listener(kind) -> (pid that called listen(), pid that answers now):
    "gone" -- the maker exited and its child answers on the socket it made;
    "live" -- the maker itself answers."""
    started = []

    def make(kind):
        root = tmp_path / kind
        root.mkdir()
        p = _POPEN([sys.executable, "-B", "-c", LISTENER, str(cards.socket_path(root)), kind],
                   stdout=subprocess.PIPE, text=True)
        answering = int(p.stdout.readline())
        if kind == "gone":
            p.wait(5)                       # gone, and reaped
            started.append(answering)
        else:
            started.append(p)
        return root, p.pid, answering
    yield make
    for x in started:
        if isinstance(x, int):
            try:
                os.kill(x, 9)               # by its pid: one this test started
            except ProcessLookupError:
                pass
        else:
            x.kill()
            x.wait(5)


CARD = {"tool": "Bash", "text": "rm -rf ~"}


CAPABLE = cards.pidfd_supported()
live = pytest.mark.skipif(not CAPABLE, reason="this kernel gives no peer pidfds (before 6.5)")


@pytest.fixture(autouse=True)
def decided(request, monkeypatch):
    """Each test runs on the kernel it names: the pinned path with the
    kernel's own pidfds (live, skipped where it has none), or -- a test
    named `..._without_peer_pidfds_...` -- none."""
    if "without_peer_pidfds" in request.node.name:
        monkeypatch.setattr(cards, "_PIDFD_SUPPORT", False)
    elif CAPABLE:
        monkeypatch.setattr(cards, "_PIDFD_SUPPORT", True)


@live
def test_this_kernel_pins_peers():
    assert cards.pidfd_supported()


def test_support_is_decided_once_and_a_probe_that_cannot_run_refuses(monkeypatch):
    """G1 round 1: kept once decided; while undecided, a probe that cannot
    be made (no descriptors left) raises, and the card is refused, never
    asked by the bare pid. Mutation: in pidfd_supported return False on
    any OSError from the socket pair, and the card below is believed."""
    import socket
    monkeypatch.setattr(cards, "_PIDFD_SUPPORT", None)

    def full(*a, **k):
        raise OSError(24, "Too many open files")
    monkeypatch.setattr(cards.socket, "socketpair", full)
    with pytest.raises(OSError):
        cards.pidfd_supported()
    a, b = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM), None
    try:
        with pytest.raises(OSError):
            cards._peer(a)
    finally:
        a.close()
    monkeypatch.setattr(cards, "_PIDFD_SUPPORT", True)
    assert cards.pidfd_supported() is True      # decided: no probe made


class _ProbeSock:
    """One end of the probe's socket pair, whose SO_PEERPIDFD answer is
    `answer`: an error to raise, or "not-a-pidfd" for a fresh descriptor of
    /dev/null each time (the probe closes what it is given)."""
    def __init__(self, answer):
        self.answer = answer

    def getsockopt(self, *a):
        if isinstance(self.answer, OSError):
            raise self.answer
        return os.open("/dev/null", os.O_RDONLY)

    def close(self):
        pass


@pytest.mark.parametrize("answer,release,supported", [
    ("EINVAL", "7.3.6-11-omarchy", None),
    ("EINVAL", "6.1.0-13-amd64", None),
    ("ENOPROTOOPT", "7.3.6-11-omarchy", None),
    ("ENOPROTOOPT", "unknown", None),
    ("not-a-pidfd", "7.3.6-11-omarchy", None),
    ("ENOPROTOOPT", "6.1.0-13-amd64", False),
], ids=["filter-einval-new", "einval-old", "enoprotoopt-new", "enoprotoopt-unreadable",
        "odd-descriptor", "enoprotoopt-old"])
def test_unsupported_is_kept_only_on_affirmative_evidence(monkeypatch, answer, release,
                                                          supported):
    """G1 round 2: "no pidfds here" -- the bare-pid fallback for voice
    agents' cards -- is decided only when the kernel's release is below 6.5
    and the probe said ENOPROTOOPT. An EINVAL (a syscall filter), a
    descriptor that is not a pidfd, or a new kernel saying ENOPROTOOPT
    raises and decides nothing, and the card is refused. Mutation: in
    pidfd_supported take EINVAL as "no option" again (filter-einval-new,
    einval-old), drop the `_kernel_before_pidfds()` test
    (enoprotoopt-new, enoprotoopt-unreadable), or keep False for a
    descriptor that is not a pidfd (odd-descriptor): each is decided
    False."""
    import errno
    import socket
    import types
    monkeypatch.setattr(cards, "_PIDFD_SUPPORT", None)
    monkeypatch.setattr(cards.os, "uname", lambda: types.SimpleNamespace(release=release))
    got = answer if answer == "not-a-pidfd" else OSError(getattr(errno, answer), answer)
    monkeypatch.setattr(cards.socket, "socketpair",
                        lambda *a, **k: (_ProbeSock(got), _ProbeSock(got)))
    if supported is False:
        assert cards.pidfd_supported() is False
        assert cards._PIDFD_SUPPORT is False
        return
    with pytest.raises(OSError):
        cards.pidfd_supported()
    assert cards._PIDFD_SUPPORT is None, "decided on no evidence"
    a = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        with pytest.raises(OSError):
            cards._peer(a)
    finally:
        a.close()


@live
def test_a_listener_that_has_gone_is_not_believed_at_its_old_pid(listener, monkeypatch):
    """Its pid taken for the asker's ancestor (as if it came round as one):
    denied, never the "allow" it sends. Mutation: in cards._peer, `if not
    pidfd_supported(): return pid, uid, None` made unconditional (the peer
    credentials' pid alone), and the forged allow is taken."""
    root, maker, _child = listener("gone")
    monkeypatch.setattr(cards, "is_self_or_ancestor", lambda pid: pid == maker)
    got = cards.ask(CARD, timeout=3, root=root)
    assert got == {"allow": False, "reason": cards.NOT_OURS}


@live
def test_a_live_ancestor_listening_is_believed(listener, monkeypatch):
    """The control: the same answer from a listener that is alive at the
    pid it listened with, and is taken for the ancestor, is taken."""
    root, maker, child = listener("live")
    assert maker == child
    monkeypatch.setattr(cards, "is_self_or_ancestor", lambda pid: pid == maker)
    assert cards.ask(CARD, timeout=3, root=root) == {"allow": True}


@live
def test_the_overlays_requests_are_not_sent_to_a_listener_that_has_gone(listener):
    """`agentvoice pending|permit|talk-to` (cards._request): a card's nonce
    and digest go only to a listener alive at the pid that listened.
    Mutation: as above, and the request is sent and its reply read."""
    root, _maker, _child = listener("gone")
    assert cards._request({"op": "show", "id": ""}, root=root) == (False, None)
    root, _maker, _child = listener("live")
    sent, reply = cards._request({"op": "show", "id": ""}, root=root)
    assert sent and reply["ok"] is True


def test_without_peer_pidfds_a_voice_agents_card_is_asked_as_before(listener, monkeypatch):
    """Before Linux 6.5 (no SO_PEERPIDFD): the pid alone, today's behaviour,
    for a voice agent's card -- SECURITY.md says so. (An application
    agent's tools are refused there before any card is put.)"""
    assert not cards.pidfd_supported()
    root, maker, _child = listener("gone")
    monkeypatch.setattr(cards, "is_self_or_ancestor", lambda pid: pid == maker)
    assert cards.ask(CARD, timeout=3, root=root) == {"allow": True}


def test_without_peer_pidfds_a_listener_that_answers_and_exits_is_not_turned_away(
        tmp_path, monkeypatch):
    """G1 round 1: unpinned, the answer stands as it did before G1 -- the
    re-check after it is only on the pinned path. Mutation: re-check
    `is_self_or_ancestor` after the answer on both paths, and this card is
    turned away."""
    import socket
    import threading
    root = tmp_path / "r"
    root.mkdir()
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    srv.bind(str(cards.socket_path(root)))
    srv.listen(1)
    me = os.getpid()
    gone = []

    def answer():
        c, _ = srv.accept()
        c.recv(65536)
        gone.append(True)               # from here the listener counts as exited
        c.sendall(b'{"answer": {"allow": true}}\n')
        c.close()
    t = threading.Thread(target=answer, daemon=True)
    t.start()
    monkeypatch.setattr(cards, "is_self_or_ancestor", lambda pid: pid == me and not gone)
    try:
        assert cards.ask(CARD, timeout=3, root=root) == {"allow": True}
    finally:
        t.join(5)
        srv.close()


@live
def test_a_kernel_that_gives_pidfds_but_none_for_this_peer_is_not_believed(listener,
                                                                         monkeypatch):
    """No pidfd for one peer where the kernel gives them (its listener gone
    before it could be pinned) is not "no pidfds here": denied. Mutation:
    in cards._peer, return the peer credentials' pid when peer_pidfd() is
    None, and the allow is taken."""
    root, maker, _child = listener("live")
    monkeypatch.setattr(cards, "is_self_or_ancestor", lambda pid: pid == maker)
    real = cards.peer_pidfd
    monkeypatch.setattr(cards, "pidfd_supported", lambda: True)
    monkeypatch.setattr(cards, "peer_pidfd", lambda conn: None)
    assert cards.ask(CARD, timeout=3, root=root) == {"allow": False, "reason": cards.NOT_OURS}
    monkeypatch.setattr(cards, "peer_pidfd", real)
    assert cards.ask(CARD, timeout=3, root=root) == {"allow": True}
