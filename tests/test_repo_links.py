"""Every address of the project repository names its real owner, deixon-dev.

A wrong owner sent `gh release download` in the install guides, and file_issue's default repo, to a repository that
does not exist. The scan covers every tracked text file; the planted-fault test shows it fires (Rule 2).
"""
import inspect
import re
import subprocess
from pathlib import Path

from deixon_engine.diagnostics import github as G
from deixon_engine.mcp.server import build_server

ROOT = Path(__file__).resolve().parents[1]
OWNER = "deixon-dev"

# github.com/OWNER/deixon, -R OWNER/deixon, "OWNER/deixon"; a longer name such as deixon-blog is another repository.
_SLUG = re.compile(r'(?:github\.com/|-R\s+|["\'])([A-Za-z0-9_.-]+)/deixon(?![\w-])')


def wrong_owner_slugs(text: str) -> list[str]:
    return [m.group(0) for m in _SLUG.finditer(text) if m.group(1) != OWNER]


def test_the_scan_fires_on_a_wrong_owner():
    planted = 'gh release download v0.2.0 -R someone/deixon\nDEFAULT_REPO = "someone/deixon"\n' \
              "see https://github.com/someone/deixon/issues\n"
    assert len(wrong_owner_slugs(planted)) == 3
    assert wrong_owner_slugs("-R deixon-dev/deixon https://github.com/deixon-dev/deixon.git "
                             '"deixon-dev/deixon" github.com/someone/deixon-blog') == []


def test_no_tracked_file_names_another_owner():
    files = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True,
                           check=True).stdout.split()
    hits = []
    for name in files:
        try:
            text = (ROOT / name).read_text(encoding="utf-8")
        except (UnicodeDecodeError, FileNotFoundError, IsADirectoryError):
            continue
        hits += [f"{name}: {s}" for s in wrong_owner_slugs(text)
                 if name != "tests/test_repo_links.py"]
    assert hits == []


def test_file_issue_defaults_to_the_project_repo():
    assert G.DEFAULT_REPO == f"{OWNER}/deixon"
    fn = build_server(prerequisite_problems=[])._tool_manager._tools["file_issue"].fn
    assert inspect.signature(fn).parameters["repo"].default == G.DEFAULT_REPO
