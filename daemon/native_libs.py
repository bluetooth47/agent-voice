"""Loading Vosk without letting it answer for the system's C++ library.

libvosk.so carries its own, older copy of libstdc++ and exports it, and the
vosk package opens it with cffi into the process's *global* symbol scope. The
system libstdc++ that sherpa-onnx links against is not in that scope (Python
opens extension modules locally), so when one of its functions calls another
of its own through the PLT, the dynamic linker looks in the global scope first
and finds Vosk's copy.

std::random_device is where that bit. Every Supertonic sentence makes one:
the system library's old-ABI _M_init forwards to the new-ABI _M_init, which
resolved to libvosk's, and libvosk's lays the object out the way an older
libstdc++ did. The system _M_getval then read fields that were never set: a
garbage file descriptor (EBADF, or EAGAIN when the number happened to be a
non-blocking socket), a garbage function pointer (a core dump), or a read that
blocked. Found as Juno's "agent error: unknown" followed by "random_device
could not be read" on the apology; reproduced by importing vosk before a
Supertonic voice, gone with the line below (FINDINGS §60).

The cure is to put the system libstdc++ into the global scope before libvosk
arrives, so it is found first and answers for itself. Vosk's own calls then
reach the system library too, which is the one libstdc++ guarantees backward
compatibility for.
"""

from __future__ import annotations

import ctypes
import ctypes.util

_PROMOTED = False


def promote_libstdcxx() -> bool:
    """Put the system libstdc++ into the global symbol scope. True if it is.

    Idempotent. A machine without one to find is left alone: nothing then
    links against it for Vosk's copy to shadow.
    """
    global _PROMOTED
    if _PROMOTED:
        return True
    name = ctypes.util.find_library("stdc++") or "libstdc++.so.6"
    try:
        ctypes.CDLL(name, mode=ctypes.RTLD_GLOBAL)
    except OSError:
        return False
    _PROMOTED = True
    return True


def import_vosk():
    """The vosk module, imported only after the system libstdc++ is global.

    The one way the daemon imports vosk: importing it anywhere else first
    would put libvosk's copy ahead again (test_native_libs.py holds it).
    """
    promote_libstdcxx()
    import vosk
    return vosk
