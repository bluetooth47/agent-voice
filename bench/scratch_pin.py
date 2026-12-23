"""The recorder scripts' scratch folder: made by them, and the only thing they
remove (G3 round 2).

    scratch_pin.py make PARENT PREFIX     -> prints "DEV INO PATH"
    scratch_pin.py forget DEV INO PATH SUB/PATH/NAME
    scratch_pin.py remove DEV INO PATH

`make` resolves PARENT (realpath), refuses anything that is not /tmp or a
folder of yours inside it, and makes a new folder there with mkdtemp. Its
device and inode are printed with it, and every later step is handed them
back: `forget` and `remove` open PATH with O_DIRECTORY|O_NOFOLLOW and act
only if the folder they opened is still that one. `forget` walks SUB/PATH a
folder at a time relative to that descriptor, never following a link, and
unlinks NAME there; `remove` empties the folder through its descriptor
(shutil.rmtree with dir_fd, which does not follow links either) and then
removes the folder itself if the name still names it. So a scratch folder or
a folder inside it swapped for a link to somewhere else, a parent given as
`/tmp/`, or `/tmp/x/../../somewhere` removes nothing outside what `make`
made.

Run with -I -B; it reads nothing from the environment.
"""

import os
import shutil
import stat
import sys
import tempfile

_DIR = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC


def _say(msg):
    print(f"scratch_pin: {msg}", file=sys.stderr)


def make(parent, prefix):
    real = os.path.realpath(parent)
    if real != "/tmp" and not real.startswith("/tmp/"):
        _say(f"the parent folder must be /tmp or inside it (it resolves to {real})")
        return 2
    if "\n" in real or "/" in prefix or not prefix:
        _say("refusing an odd parent or prefix")
        return 2
    try:
        st = os.stat(real, follow_symlinks=False)
    except OSError as e:
        _say(f"the parent folder is not there: {real} ({e.strerror})")
        return 2
    if not stat.S_ISDIR(st.st_mode) or (real != "/tmp" and st.st_uid != os.getuid()):
        _say(f"the parent folder must be /tmp or a folder of yours: {real}")
        return 2
    made = tempfile.mkdtemp(prefix=prefix, dir=real)
    fd = os.open(made, _DIR)
    try:
        mine = os.fstat(fd)
        os.fchmod(fd, 0o700)
    finally:
        os.close(fd)
    print(mine.st_dev, mine.st_ino, made)
    return 0


def _pinned(dev, ino, path):
    """A descriptor on PATH if it is still the folder `make` made, else None."""
    try:
        fd = os.open(path, _DIR)
    except OSError as e:
        _say(f"{path} is not a folder it can open without following a link ({e.strerror})")
        return None
    st = os.fstat(fd)
    if (st.st_dev, st.st_ino) != (dev, ino) or st.st_uid != os.getuid():
        os.close(fd)
        _say(f"{path} is no longer the folder this script made; leaving it alone")
        return None
    return fd


def forget(dev, ino, path, sub):
    parts = [p for p in sub.split("/") if p]
    if not parts or any(p in (".", "..") for p in parts):
        _say(f"refusing the path {sub!r}")
        return 2
    fd = _pinned(dev, ino, path)
    if fd is None:
        return 3
    try:
        for part in parts[:-1]:
            try:
                nxt = os.open(part, _DIR, dir_fd=fd)
            except FileNotFoundError:
                return 0
            except OSError as e:
                _say(f"{part} in the scratch folder is not a plain folder ({e.strerror}); "
                     "not following it")
                return 3
            os.close(fd)
            fd = nxt
        try:
            os.unlink(parts[-1], dir_fd=fd)
        except FileNotFoundError:
            pass
        return 0
    finally:
        os.close(fd)


def remove(dev, ino, path):
    fd = _pinned(dev, ino, path)
    if fd is None:
        return 3
    try:
        for name in os.listdir(fd):
            try:
                st = os.stat(name, dir_fd=fd, follow_symlinks=False)
            except FileNotFoundError:
                continue
            if stat.S_ISDIR(st.st_mode):
                shutil.rmtree(name, dir_fd=fd)
            else:
                os.unlink(name, dir_fd=fd)
    finally:
        os.close(fd)
    parent, name = os.path.split(path.rstrip("/"))
    try:
        pfd = os.open(parent or "/", os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    except OSError:
        return 3
    try:
        st = os.stat(name, dir_fd=pfd, follow_symlinks=False)
        if (st.st_dev, st.st_ino) != (dev, ino):
            _say(f"{path} was swapped while it was emptied; leaving the name alone")
            return 3
        os.rmdir(name, dir_fd=pfd)
    except FileNotFoundError:
        pass
    finally:
        os.close(pfd)
    return 0


def main(argv):
    try:
        if argv[:1] == ["make"] and len(argv) == 3:
            return make(argv[1], argv[2])
        if argv[:1] == ["forget"] and len(argv) == 5:
            return forget(int(argv[1]), int(argv[2]), argv[3], argv[4])
        if argv[:1] == ["remove"] and len(argv) == 4:
            return remove(int(argv[1]), int(argv[2]), argv[3])
    except ValueError:
        pass
    _say("usage: make PARENT PREFIX | forget DEV INO PATH SUB | remove DEV INO PATH")
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
