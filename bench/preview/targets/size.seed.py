"""The window size and text size a size.qml run starts from: written to the
scratch state folder, so the overlay reads them the way it reads a real one."""
import json
import os
from pathlib import Path

try:
    want = json.loads(os.environ.get("PREVIEW_ARG") or "{}")
except ValueError:
    want = {}
state = Path(os.environ["PREVIEW_DATA"]).parent.parent / "xdgstate" / "agentvoice"
state.mkdir(parents=True, exist_ok=True)
if "raw" in want:
    (state / "window.json").write_text(str(want["raw"]))
elif want.get("text") or want.get("width"):
    out = {"version": 1, "text": want.get("text", 100)}
    if want.get("width"):
        out.update(width=want["width"], height=want["height"])
    (state / "window.json").write_text(json.dumps(out) + "\n")
