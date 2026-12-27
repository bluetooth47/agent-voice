"""Synthetic notes for the `notes` preview target: many of them, for eight
agents (configs/agents8.json), so the grid is seen full. Every word is made
up."""
import os
import sys
from pathlib import Path

base = Path(os.environ["PREVIEW_DATA"])
os.environ["XDG_DATA_HOME"] = str(base.parent)
sys.path.insert(0, sys.argv[1])

import notes  # noqa: E402
import paths  # noqa: E402

paths.private_dir(paths.AGENTS_DIR / "main")


def own(t, name, text):
    notes.write(t, name, text, reader=notes.PERSON, author="you")


own("main", "todo", "Finish the popup review\nAsk about the mic gate")
own("main", "how-i-like-answers-given-to-me", "Short first, then the detail if asked, and <b>never</b> a wall of text.")
for i in range(1, 15):
    own("communal", f"reading-list-{i:02d}", f"Two articles on composting, part {i}.")
