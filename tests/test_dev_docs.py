"""The instructions for whoever works on this code: short where every agent
reads them, reachable from there, and in step with the files they describe.
"""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GUIDES = ROOT / "docs" / "dev"
SKILL = "agentvoice-dev"
COPIES = [ROOT / d / "skills" / SKILL / "SKILL.md" for d in (".agents", ".claude")]
PAGES = [ROOT / "AGENTS.md", ROOT / "CLAUDE.md", ROOT / "CONTRIBUTING.md", *COPIES,
         *sorted(GUIDES.glob("*.md"))]


def test_what_every_agent_loads_stays_short():
    """It was 665 lines, read in full for a one-line fix. A rule that doesn't
    fit here belongs in a guide, not in a higher limit."""
    assert len((ROOT / "AGENTS.md").read_text().splitlines()) <= 90
    assert len((ROOT / "CLAUDE.md").read_text().splitlines()) <= 15
    assert len(COPIES[0].read_text().splitlines()) <= 150


def test_claude_code_loads_the_same_page_as_everyone():
    """Its import is a line that is only @PATH."""
    assert "@AGENTS.md" in (ROOT / "CLAUDE.md").read_text().splitlines()


def test_the_two_copies_of_the_skill_are_one_text():
    """Codex reads .agents/, Claude Code .claude/, and `omarchy plugin add`
    refuses a symlink."""
    assert COPIES[0].read_bytes() == COPIES[1].read_bytes()
    head = COPIES[0].read_text().split("---")[1]
    assert f"\nname: {SKILL}\n" in head
    described = re.search(r"^description: (.+)$", head, re.M)
    assert described and len(described.group(1)) <= 1024


def test_every_guide_is_listed_where_every_agent_looks():
    listed = (ROOT / "AGENTS.md").read_text()
    guides = sorted(p.name for p in GUIDES.glob("*.md"))
    assert guides
    assert [g for g in guides if f"(docs/dev/{g})" not in listed] == []


def test_every_link_and_named_path_is_there():
    """Links from the page's own folder; a path in backticks from the top of
    the repository, for the folders this repository has (`ui/Card` is the
    component in ui/Card.qml)."""
    gone = []
    for page in PAGES:
        text = page.read_text()
        for link in re.findall(r"\]\(([^)#]+)(?:#[^)]*)?\)", text):
            if "://" not in link and not (page.parent / link).exists():
                gone.append(f"{page.relative_to(ROOT)}: {link}")
        for path in re.findall(
                r"`\.?/?((?:docs|daemon|pages|ui|tests|bench|bin)/[\w./-]+)[^`]*`", text):
            if not (ROOT / path).exists() and not (ROOT / f"{path}.qml").exists():
                gone.append(f"{page.relative_to(ROOT)}: {path}")
    assert gone == []


def test_codebase_names_every_daemon_module():
    """Twenty-seven were missing when this was written: a whole round of work
    that the layout never mentioned."""
    text = (ROOT / "docs" / "CODEBASE.md").read_text()
    files = subprocess.run(["git", "-C", str(ROOT), "ls-files", "daemon/*.py"],
                           capture_output=True, text=True, check=True).stdout.split()
    assert files
    missing = [f for f in files if not f.endswith("__init__.py")
               and not re.search(rf"(?<![\w]){re.escape(Path(f).name)}", text)]
    assert missing == []
