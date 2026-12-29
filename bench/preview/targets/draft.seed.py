"""The `draft` target's one agent (bench/preview/draft.py): the `appagents` seed's
way with a saved report, PREVIEW_APPS."""
import runpy
from pathlib import Path

runpy.run_path(str(Path(__file__).with_name("appagents.seed.py")), run_name="__main__")
