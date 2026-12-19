"""Model lists a CLI prints when asked, kept in a file and refreshed behind.

Antigravity (`agy models`) and Gemini (`gemini --list-models`) can say which
models this account may use, but each asks a server and takes seconds, and
the settings ask for every program's list each time the daemon publishes.
So the answer is written to a small file, read from there, and refreshed on
a thread when it is missing or old. The first publish after an install shows
no list; the next one does.

A refresh that fails, times out or prints nothing usable leaves the last
good file alone: an eligibility error from the server is not a reason to
forget the models that worked an hour ago.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from typing import Callable

#: A model id as these CLIs print them: gemini-helium-high, gemini-2.5-pro.
#: Anything else on a line is not a model, and nothing else is offered.
MODEL_ID = re.compile(r"^[a-z0-9][a-z0-9.\-]{0,63}$")
LABEL_MAX = 80


def cache_dir() -> Path:
    base = os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache")
    return Path(base) / "agentvoice"


def _clean_label(text: str) -> str:
    text = " ".join(str(text).split())
    text = "".join(ch for ch in text if ch.isprintable())
    return text[:LABEL_MAX]


def parse_agy(text: str) -> list[dict]:
    """`agy models`: one model per line, id and label separated by a tab.
    The "Fetching available models..." line and any error have no tab."""
    out = []
    for line in str(text).splitlines():
        if "\t" not in line:
            continue
        ident, _, label = line.partition("\t")
        ident = ident.strip()
        if MODEL_ID.fullmatch(ident):
            out.append({"value": ident, "label": _clean_label(label) or ident})
    return out


_GEMINI_HEAD = re.compile(r"^([a-z0-9][a-z0-9.\-]{0,63}) \((.*)\)$")


def parse_gemini(text: str) -> list[dict]:
    """`gemini --list-models`: a model is an unindented `id (label)` line,
    followed by indented details. Everything else is skipped."""
    out = []
    for line in str(text).splitlines():
        if not line or line[0].isspace():
            continue
        m = _GEMINI_HEAD.match(line.strip())
        if m and MODEL_ID.fullmatch(m.group(1)):
            label = _clean_label(m.group(2))
            ident = m.group(1)
            out.append({"value": ident,
                        "label": ident if label in ("", ident) else f"{ident} — {label}"})
    return out


class ListedModels:
    """One program's list: `get()` never blocks and never raises."""

    def __init__(self, name: str, argv: list[str],
                 parse: Callable[[str], list[dict]],
                 max_age_s: float = 6 * 3600, timeout_s: float = 45):
        self.name = name
        self.argv = list(argv)
        self.parse = parse
        self.max_age_s = max_age_s
        self.timeout_s = timeout_s
        self._lock = threading.Lock()
        self._refreshing = False
        self._memo: tuple[tuple[str, int], list[dict]] | None = None

    def path(self) -> Path:
        return cache_dir() / f"models-{self.name}.json"

    def get(self) -> list[dict]:
        path = self.path()
        try:
            st = path.stat()
        except OSError:
            self.refresh_soon()
            return []
        if time.time() - st.st_mtime > self.max_age_s:
            self.refresh_soon()
        key = (str(path), st.st_mtime_ns)
        if self._memo is not None and self._memo[0] == key:
            return self._memo[1]
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            models = [m for m in data.get("models", [])
                      if isinstance(m, dict) and MODEL_ID.fullmatch(str(m.get("value", "")))]
            models = [{"value": str(m["value"]), "label": _clean_label(m.get("label") or m["value"])}
                      for m in models]
        except (OSError, ValueError, AttributeError):
            return []
        self._memo = (key, models)
        return models

    def refresh_soon(self) -> None:
        """Start a refresh on a thread unless one is already running."""
        with self._lock:
            if self._refreshing:
                return
            self._refreshing = True
        self._spawn()

    def _spawn(self) -> None:
        threading.Thread(target=self._refresh, name=f"models-{self.name}",
                         daemon=True).start()

    def _run(self) -> str:
        # A scratch folder, so the CLI reads no project's settings and its
        # trust check has nothing to say; no stdin, so it cannot wait on one.
        done = subprocess.run(self.argv, cwd=tempfile.gettempdir(),
                              stdin=subprocess.DEVNULL, capture_output=True,
                              text=True, timeout=self.timeout_s)
        return done.stdout or ""

    def _refresh(self) -> None:
        try:
            models = self.parse(self._run())
            if models:
                self._write(models)
        except Exception:               # noqa: BLE001 -- the old list stays
            pass
        finally:
            with self._lock:
                self._refreshing = False

    def _write(self, models: list[dict]) -> None:
        path = self.path()
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"models": models}), encoding="utf-8")
        os.replace(tmp, path)
