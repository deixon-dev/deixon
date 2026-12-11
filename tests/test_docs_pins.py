"""Docs version pins and counts track the code.

Release pins name one tag everywhere (bump LATEST_TAG with the release);
tool counts equal the live server. Both drifted silently before.
"""
import re
from pathlib import Path

from deixon_engine.mcp.server import build_server

ROOT = Path(__file__).resolve().parents[1]
LATEST_TAG = "v0.7.0"
PINNED_FILES = ("README.md", "docs/user-manual/getting-started.md")


def test_release_pins_match_latest_tag():
    for name in PINNED_FILES:
        pins = re.findall(r"gh release download (v[\d.]+)", (ROOT / name).read_text(encoding="utf-8"))
        assert pins, f"{name} names no release pin"
        assert set(pins) == {LATEST_TAG}, f"{name}: {pins} != [{LATEST_TAG}]"


def test_tool_count_matches_server():
    live = len(build_server(prerequisite_problems=[])._tool_manager._tools)
    hits = []
    for path in [ROOT / "README.md", *sorted((ROOT / "docs").rglob("*.md"))]:
        for m in re.finditer(r"\b(\d+) tools\b", path.read_text(encoding="utf-8")):
            hits.append((str(path.relative_to(ROOT)), int(m.group(1))))
    assert hits, "no tool-count mention found"
    for name, n in hits:
        assert n == live, f"{name} says {n} tools, server has {live}"
