"""Confirm everything in a bench's own made-up settings.

Since hold.py ("hold and show"), an approval, a level or a link that was not
confirmed on Agent Voice's pages does not count, so a bench that writes its
settings by hand would measure agents that don't start. This does what the
page's one button does, for scratch folders only: with paths under the
account's own ~/.config or ~/.local it stops.

    import confirmed; confirmed.everything()          # this process's paths
    python3 bench/app-agents/confirmed.py             # the environment's
"""
import os
import pwd
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "daemon"))


def everything() -> None:
    import held_report
    import hold
    import paths
    import runtime
    home = Path(pwd.getpwuid(os.getuid()).pw_dir).resolve()
    for p in (paths.DATA_DIR, runtime.SHELL_JSON):
        p = Path(p).resolve()
        if p.is_relative_to(home / ".local") or p.is_relative_to(home / ".config"):
            raise SystemExit(f"confirmed.py: {p} is not a scratch folder")
    rows = held_report.top(runtime.Config(), True)["changes"]
    if rows:
        got = hold.request({"op": "confirm", "grants": [
            {"id": i, "digest": d} for i, d in {r["id"]: r["digest"] for r in rows}.items()]}, "page")
        if not got["ok"]:
            raise SystemExit(f"confirmed.py: {got['why']}")


if __name__ == "__main__":
    everything()
