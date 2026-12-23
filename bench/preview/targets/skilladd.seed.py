"""skilladd starts from the same folders as skills."""
import runpy
from pathlib import Path

runpy.run_path(str(Path(__file__).with_name("skills.seed.py")), run_name="__main__")
