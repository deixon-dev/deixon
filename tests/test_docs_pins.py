"""Docs version pins and counts track the code.

Release pins name one tag everywhere (bump LATEST_TAG with the release);
tool counts equal the live server. Both drifted silently before.

So did the prose beside the pin: a file whose command said v0.7.0 said in the
next sentence that the published wheel was 0.6.0. The walkthrough carried a pin
of its own outside this list, so no test could see it. Both are guarded here:
PINNED_FILES held every file with a pin (the walkthrough was the one missing),
and the prose that names the current release is read as a claim, not as history.
"""
import re
from pathlib import Path

from deixon_engine.mcp.server import build_server

ROOT = Path(__file__).resolve().parents[1]
LATEST_TAG = "v0.7.0"
PINNED_FILES = (
    "README.md",
    "docs/user-manual/getting-started.md",
    "docs/user-manual/java-first-user-walkthrough.md",
)

#: Prose that names *the current release*, as opposed to history ("the parts that
#: grew in 0.6.0", "pre-0.6.0", "the 0.6.0 wheel", "shipped in 0.6.0"). Only these
#: three shapes say "this is the release you are installing now", and each must
#: name LATEST_TAG. A historical mention says what a version once was, and rewriting
#: it would be worse than a stale pin, so it is deliberately out of reach here.
CURRENT_RELEASE = (
    re.compile(r"(?<![\d.])(\d+\.\d+\.\d+) release wheel"),
    re.compile(r"published (\d+\.\d+\.\d+) artifact"),
    re.compile(r"(?<![\d.])(\d+\.\d+\.\d+) is the release"),
)


def test_release_pins_match_latest_tag():
    for name in PINNED_FILES:
        pins = re.findall(r"gh release download (v[\d.]+)", (ROOT / name).read_text(encoding="utf-8"))
        assert pins, f"{name} names no release pin"
        assert set(pins) == {LATEST_TAG}, f"{name}: {pins} != [{LATEST_TAG}]"


def test_prose_names_the_current_release():
    """Every sentence that calls a version *the* release names LATEST_TAG, not the one before it."""
    latest = LATEST_TAG.lstrip("v")
    hits = []
    for path in [ROOT / "README.md", *sorted((ROOT / "docs").rglob("*.md"))]:
        text = path.read_text(encoding="utf-8")
        for line_no, line in enumerate(text.splitlines(), 1):
            for pattern in CURRENT_RELEASE:
                hits += [(str(path.relative_to(ROOT)), line_no, v) for v in pattern.findall(line)]
    assert hits, "no prose names the current release: the three install sites were not found"
    for name, line_no, version in hits:
        assert version == latest, f"{name}:{line_no} calls {version} the current release, not {latest}"


def test_tool_count_matches_server():
    live = len(build_server(prerequisite_problems=[])._tool_manager._tools)
    hits = []
    for path in [ROOT / "README.md", *sorted((ROOT / "docs").rglob("*.md"))]:
        for m in re.finditer(r"\b(\d+) tools\b", path.read_text(encoding="utf-8")):
            hits.append((str(path.relative_to(ROOT)), int(m.group(1))))
    assert hits, "no tool-count mention found"
    for name, n in hits:
        assert n == live, f"{name} says {n} tools, server has {live}"
