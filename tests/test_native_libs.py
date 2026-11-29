"""Vosk is imported only after the system libstdc++ is in the global scope.

libvosk.so exports its own older libstdc++, and loaded first it answered for
the system library's std::random_device, which crashed or broke every
Supertonic sentence (native_libs.py has the whole story). These hold the
order without loading either library: the real thing needs both wheels and a
120MB model, and was reproduced by hand (FINDINGS §60).
"""
from __future__ import annotations

import ast
import builtins
import ctypes
import sys
import types
from pathlib import Path

import native_libs

DAEMON = Path(__file__).resolve().parent.parent / "daemon"


def _imports_vosk(tree: ast.AST) -> list[int]:
    lines = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            if any(a.name.split(".")[0] == "vosk" for a in node.names):
                lines.append(node.lineno)
        elif isinstance(node, ast.ImportFrom):
            if (node.module or "").split(".")[0] == "vosk":
                lines.append(node.lineno)
    return lines


def test_only_native_libs_imports_vosk():
    offenders = []
    for path in sorted(DAEMON.rglob("*.py")):
        if path.name == "native_libs.py":
            continue
        for line in _imports_vosk(ast.parse(path.read_text(), str(path))):
            offenders.append(f"{path.relative_to(DAEMON)}:{line}")
    assert offenders == [], (
        "import vosk through native_libs.import_vosk(), or libvosk's own "
        f"libstdc++ shadows the system one: {offenders}")


def test_libstdcxx_goes_global_before_vosk_is_imported(monkeypatch):
    order = []

    def fake_cdll(name, mode=0):
        order.append(("cdll", name, mode))
        return object()

    monkeypatch.setattr(native_libs, "_PROMOTED", False)
    monkeypatch.setattr(native_libs.ctypes, "CDLL", fake_cdll)
    monkeypatch.delitem(sys.modules, "vosk", raising=False)
    stub = types.ModuleType("vosk")
    real_import = builtins.__import__

    def fake_import(name, *a, **k):
        if name == "vosk":
            order.append(("import", name))
            return stub
        return real_import(name, *a, **k)

    monkeypatch.setattr("builtins.__import__", fake_import)
    assert native_libs.import_vosk() is stub
    kinds = [o[0] for o in order]
    assert kinds[0] == "cdll" and "import" in kinds
    assert order[0][2] & ctypes.RTLD_GLOBAL
    assert "stdc++" in order[0][1]


def test_promotion_happens_once(monkeypatch):
    calls = []
    monkeypatch.setattr(native_libs, "_PROMOTED", False)
    monkeypatch.setattr(native_libs.ctypes, "CDLL",
                        lambda name, mode=0: calls.append(name) or object())
    assert native_libs.promote_libstdcxx()
    assert native_libs.promote_libstdcxx()
    assert len(calls) == 1


def test_a_missing_libstdcxx_is_not_an_error(monkeypatch):
    def refuse(name, mode=0):
        raise OSError("no such library")

    monkeypatch.setattr(native_libs, "_PROMOTED", False)
    monkeypatch.setattr(native_libs.ctypes, "CDLL", refuse)
    assert native_libs.promote_libstdcxx() is False
    assert native_libs._PROMOTED is False
