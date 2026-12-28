"""The `appparts` target's agents and their approvals: the `appagents` seed's,
from the report PREVIEW_APPS names."""
import runpy
from pathlib import Path

runpy.run_path(str(Path(__file__).with_name("appagents.seed.py")), run_name="__main__")
