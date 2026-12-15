"""Docs version pins and counts track the code.

Release pins name one tag everywhere (bump LATEST_TAG with the release);
tool counts equal the live server. Both drifted silently before.

So did the prose beside the pin: a file whose command said v0.7.0 said in the
next sentence that the published wheel was 0.6.0. The walkthrough carried a pin
of its own outside this list, so no test could see it. Both are guarded here:
PINNED_FILES holds every file with a pin (the walkthrough was the one missing),
and the prose that names the current release is read as a claim, not as history.
"""
import re
from pathlib import Path

import pytest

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
#: shapes say "this is the release you are installing now", and each must name
#: LATEST_TAG. A historical mention says what a version once was, and rewriting it
#: would be worse than a stale pin, so it is deliberately out of reach here.
CURRENT_RELEASE = (
    re.compile(r"(?<![\d.])(\d+\.\d+\.\d+) release wheel"),
    re.compile(r"published (\d+\.\d+\.\d+) artifact"),
    re.compile(r"(?<![\d.])(\d+\.\d+\.\d+) is the release"),
)

#: The other half of the same sentence: the package index trails the release by one,
#: "it carries 0.6.0 while 0.7.0 is the release" / "(0.6.0 while 0.7.0 is the release)".
#: The pair must stay a pair — a test cannot ask the index without the network, but it
#: can refuse a sentence whose two versions agree, which is the sentence going stale.
INDEX_LAG = re.compile(r"(?<![\d.])(\d+\.\d+\.\d+) while (\d+\.\d+\.\d+) is the release")


def _blocks(text):
    """(line number of its first line, its text) per markdown block, wrapping joined.

    The prose here is hard-wrapped at about 120 columns, so a phrase can straddle two
    lines ("… the 0.6.0 release\\nwheel …"). A line-by-line scan misses exactly that
    (a reviewer's finding on the first version of this test, 2026-12-11: a mutation
    wrapping the phrase still passed); joining a block's lines before matching closes it.
    """
    blocks, start, buf = [], 1, []
    for line_no, line in enumerate(text.splitlines(), 1):
        if line.strip():
            if not buf:
                start = line_no
            buf.append(line.strip())
        elif buf:
            blocks.append((start, " ".join(buf)))
            buf = []
    if buf:
        blocks.append((start, " ".join(buf)))
    return blocks


def test_release_pins_match_latest_tag():
    for name in PINNED_FILES:
        pins = re.findall(r"gh release download (v[\d.]+)", (ROOT / name).read_text(encoding="utf-8"))
        assert pins, f"{name} names no release pin"
        assert set(pins) == {LATEST_TAG}, f"{name}: {pins} != [{LATEST_TAG}]"


def test_prose_names_the_current_release():
    """Every sentence that calls a version *the* release names LATEST_TAG, not the one before it."""
    latest = LATEST_TAG.lstrip("v")
    hits, lags = [], []
    for path in [ROOT / "README.md", *sorted((ROOT / "docs").rglob("*.md"))]:
        name = str(path.relative_to(ROOT))
        for line_no, block in _blocks(path.read_text(encoding="utf-8")):
            for pattern in CURRENT_RELEASE:
                hits += [(name, line_no, v) for v in pattern.findall(block)]
            lags += [(name, line_no, *m) for m in INDEX_LAG.findall(block)]
    assert hits, "no prose names the current release: the three install sites were not found"
    for name, line_no, version in hits:
        assert version == latest, f"{name}:{line_no} calls {version} the current release, not {latest}"
    assert lags, "no prose says the package index carries an older release than the one being shipped"
    for name, line_no, index_version, release_version in lags:
        assert release_version == latest, f"{name}:{line_no} names {release_version} as the release, not {latest}"
        assert index_version != latest, f"{name}:{line_no} says the index already carries {index_version}"


def test_tool_count_matches_server():
    live = len(build_server(prerequisite_problems=[])._tool_manager._tools)
    hits = []
    for path in [ROOT / "README.md", *sorted((ROOT / "docs").rglob("*.md"))]:
        for m in re.finditer(r"\b(\d+) tools\b", path.read_text(encoding="utf-8")):
            hits.append((str(path.relative_to(ROOT)), int(m.group(1))))
    assert hits, "no tool-count mention found"
    for name, n in hits:
        assert n == live, f"{name} says {n} tools, server has {live}"


# ---------------------------------------------------------------- the solver jar pin and its replay

JARS = ROOT / "src" / "deixon_engine" / "tools" / "jars.yaml"
WORKFLOW = ROOT / ".github" / "workflows" / "ci.yml"


def _jar_pin_problems(jars_path, workflow_path) -> list[str]:
    import yaml

    jars = yaml.safe_load(Path(jars_path).read_text())
    problems = []
    for name, entry in sorted((jars or {}).items()):
        if not isinstance(entry, dict):
            problems.append(f"{name}: not a mapping")
            continue
        version = str(entry.get("version") or "")
        url = str(entry.get("url") or "")
        m = re.search(r"/v(\d+\.\d+\.\d+)/", url)
        if not m:
            problems.append(f"{name}: url names no version: {url}")
        elif m.group(1) not in version:
            problems.append(f"{name}: version {version!r} does not match url {url}")
        sha = str(entry.get("sha256") or "")
        if len(sha) != 64 or any(c not in "0123456789abcdef" for c in sha):
            problems.append(f"{name}: sha256 is not 64 hex characters")
    wf = yaml.safe_load(Path(workflow_path).read_text())
    cache_steps = 0
    for job_name, job in sorted((wf.get("jobs") or {}).items()):
        for step in (job or {}).get("steps") or []:
            if str(step.get("uses") or "").startswith("actions/cache"):
                with_ = step.get("with") or {}
                if str(with_.get("path") or "") == "~/.cache/deixon/tools":
                    cache_steps += 1
                    key = str(with_.get("key") or "")
                    if "hashFiles('src/deixon_engine/tools/jars.yaml')" not in key:
                        problems.append(f"{job_name}: solver jar cache key {key!r} does not hash jars.yaml")
    if cache_steps == 0:
        problems.append("the workflow has no solver jar cache step")
    return problems


def test_jar_version_pin_agrees_with_its_url_and_ci_cache_key():
    problems = _jar_pin_problems(JARS, WORKFLOW)
    assert problems == [], problems[0]


MUTATIONS = {
    "jar-version-moved-under-the-ci-cache-key": {
        "rel": "src/deixon_engine/tools/jars.yaml",
        "old": "  version: TLC v1.8.0\n",
        "new": "  version: TLC v1.8.1\n",
        "test": "test_jar_version_pin_agrees_with_its_url_and_ci_cache_key",
    },
}


def _assert_jar_pin_holds(jars_path):
    problems = _jar_pin_problems(jars_path, WORKFLOW)
    assert problems == [], problems[0]


def test_mutations_are_rows_with_unique_anchors_and_named_tests():
    assert set(MUTATIONS) == {"jar-version-moved-under-the-ci-cache-key"}
    assert len(MUTATIONS) == 1
    for name, row in MUTATIONS.items():
        text = (ROOT / row["rel"]).read_text()
        assert text.count(row["old"]) == 1, f"{name}: anchor matches {text.count(row['old'])} times"
        assert row["new"] != row["old"], name
        assert callable(globals().get(row["test"])), (name, row["test"])


def test_mutation_row_bites(tmp_path):
    for name, row in MUTATIONS.items():
        _assert_jar_pin_holds(JARS)
        text = (ROOT / row["rel"]).read_text()
        assert text.count(row["old"]) == 1
        mutant = tmp_path / name / "jars.yaml"
        mutant.parent.mkdir(parents=True, exist_ok=True)
        mutant.write_text(text.replace(row["old"], row["new"], 1))
        with pytest.raises(AssertionError):
            _assert_jar_pin_holds(mutant)
