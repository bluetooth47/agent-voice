"""Synthetic notes for the `notemoves` preview target (who reads each note),
written through notes.py itself so each has its record entry and history:
Sora has garden (three revs), seeds, compost and recipes (marked as holding
text from web pages); Theo has packing; Hazel, quarantined in
configs/transfer3.json, has birds; Communal has house-rules. The target
shares some of them through the CLI. Every word is made up."""
import os
import sys
from pathlib import Path

base = Path(os.environ["PREVIEW_DATA"])
os.environ["XDG_DATA_HOME"] = str(base.parent)
sys.path.insert(0, sys.argv[1])

import notes  # noqa: E402
import paths  # noqa: E402

for t in ("main", "sora", "hazel"):
    paths.private_dir(paths.AGENTS_DIR / t)


def own(t, name, text, **kw):
    notes.write(t, name, text, reader=notes.PERSON, author="you", **kw)


own("sora", "garden", "# Garden plans\nBeans by the fence.")
own("sora", "seeds", "Seeds to order\nRunner beans, basil.")
own("sora", "compost", "Turn the heap weekly.")
own("sora", "recipes", "Recipes found online\nLentil soup.", tainted=True)
own("main", "packing", "Theo's packing list: passport.")
own("hazel", "birds", "Morning count\nTwo wrens.")
own("communal", "house-rules", "# House rules\nQuiet after ten.")
