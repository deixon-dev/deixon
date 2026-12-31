"""The prose-pin map stays complete: total classification, live keys, tripwire.

`tests/prose-pins.yaml` maps shipped prose (fnmatch globs) to the tests
pinning it; the push gate adds those tests to M2 on prose pushes. This
meta-test (fast tier) keeps the map self-maintaining and fail-closed:

1. every ``tests/test_*.py`` is in the fast tier, named in the map, or in the
   map's ``prose_free`` list -- total classification, no detection needed;
2. every map key matches >=1 file and every named test exists;
3. tripwire: a ``prose_free`` test whose diff (vs base) newly gains a
   prose-looking ``.md`` read fails with "reclassify me" -- diff-based, so the
   grandfathered tmp-only mentioners do not all fail at once.

The tripwire heuristic flags an added ``.md`` line only when it also names a
shipped-prose location (``ROOT``, ``__file__``, ``parents``, ``SKILLS``,
``skills``, ``docs/``, ``specs/``) and smells neither of tmp fixtures nor of
committed fixture data (no ``tmp``/``fixture`` in the line) nor of a ``#``
comment: a tmp-only test keeps landing green, while a repo-root-anchored read
is flagged for review. A miss degrades to today's status quo for one test
rather than reopening the gate hole. Base is ``HEAD~1`` for committed changes
plus ``HEAD`` for the working tree; ``DEIXON_PROSE_BASE`` overrides the
committed base.
"""

import ast
import fnmatch
import os
import re
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
MAP_PATH = ROOT / "tests" / "prose-pins.yaml"
CI_PATH = ROOT / ".github" / "workflows" / "ci.yml"
RESERVED = frozenset({"prose_free"})


def fast_tier_from_ci(text):
    """The fast-tier test files, parsed the way the gate parses them."""
    m = re.search(r"- name: Fast tests(.*?)(?=\n  \w+:|\Z)", text, re.S)
    return set(re.findall(r"tests/test_\w+\.py", m.group(1))) if m else set()


def load_map(path):
    """(mapping, prose_free): the prose globs and the classification list."""
    data = yaml.safe_load(Path(path).read_text())
    if not isinstance(data, dict):
        raise AssertionError(f"{path}: not a mapping")
    mapping = {}
    for key, values in data.items():
        if key in RESERVED:
            continue
        assert isinstance(key, str) and isinstance(values, list) and all(
            isinstance(v, str) for v in values
        ), f"{path}: bad entry for {key!r}"
        mapping[key] = list(values)
    free = data.get("prose_free", [])
    assert isinstance(free, list) and all(isinstance(v, str) for v in free), (
        f"{path}: prose_free must be a list of test files"
    )
    return mapping, list(free)


def mapped_files(mapping):
    """The test files named in the map, ``::node`` stripped."""
    return {v.partition("::")[0] for values in mapping.values() for v in values}


def unclassified(all_tests, fast, mapped, free):
    """Test files in none of the three buckets."""
    return set(all_tests) - set(fast) - set(mapped) - set(free)


def unmatched_keys(mapping, files):
    """Map keys matching no file."""
    return [k for k in mapping if not any(fnmatch.fnmatchcase(f, k) for f in files)]


def collected_names(source):
    """The node names a file collects: module-level defs plus Class::method."""
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return set()
    names = set()
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            names.add(node.name)
        elif isinstance(node, ast.ClassDef):
            names.update(
                f"{node.name}::{sub.name}"
                for sub in node.body
                if isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef))
            )
    return names


def stale_values(mapping, have, read):
    """Mapped values whose file is gone or whose node is not collected."""
    stale = []
    for key, values in mapping.items():
        for v in values:
            f, _, node = v.partition("::")
            if f not in have:
                stale.append(f"{v} is gone (key {key!r})")
            elif node and node.split("[", 1)[0] not in collected_names(read(f)):
                stale.append(f"{v} is not collected (key {key!r})")
    return stale


#: Location words marking an added ``.md`` line as a shipped-prose read.
PROSE_SIGNALS = ("ROOT", "__file__", "parents", "SKILLS", "skills", "docs/", "specs/")


def looks_like_prose_read(line):
    """A new ``.md`` line worth flagging: a prose location, not tmp/fixtures."""
    if ".md" not in line or not any(s in line for s in PROSE_SIGNALS):
        return False
    low = line.lower()
    if "tmp" in low or "fixture" in low:
        return False
    return not line.strip().startswith("#")


def added_lines(diff_text):
    """The added content lines of a unified diff."""
    return [
        line[1:]
        for line in diff_text.splitlines()
        if line.startswith("+") and not line.startswith("+++")
    ]


def tripwire_offenders(diffs_by_file):
    """Files with a newly added prose-looking ``.md`` line: file -> lines."""
    out = {}
    for f, diff in diffs_by_file.items():
        hits = [ln for ln in added_lines(diff) if looks_like_prose_read(ln)]
        if hits:
            out[f] = hits
    return out


def _git(*args):
    p = subprocess.run(
        ["git", "-C", str(ROOT), *args],
        capture_output=True,
        text=True,
        errors="replace",
    )
    return p


def tripwire_base():
    """The committed base for the tripwire: override, ``HEAD~1``, or none."""
    override = os.environ.get("DEIXON_PROSE_BASE", "").strip()
    if override:
        return override
    p = _git("rev-parse", "--verify", "-q", "HEAD~1")
    return "HEAD~1" if p.returncode == 0 else None


def diff_for(paths, base, committed):
    """The unified diff (no context) for ``paths``: committed range or worktree."""
    if not paths:
        return ""
    if committed:
        p = _git("diff", "--unified=0", f"{base}..HEAD", "--", *paths)
    else:
        p = _git("diff", "--unified=0", "HEAD", "--", *paths)
    return p.stdout if p.returncode == 0 else ""


def repo_files():
    """Every tracked file, falling back to the working tree."""
    p = _git("ls-files")
    if p.returncode == 0 and p.stdout.strip():
        return p.stdout.split()
    return [str(p.relative_to(ROOT)) for p in ROOT.rglob("*") if p.is_file()]


# Live tests: the real map, the real fast tier, the real tree.


def test_every_test_file_is_classified():
    mapping, free = load_map(MAP_PATH)
    fast = fast_tier_from_ci(CI_PATH.read_text())
    all_tests = sorted(str(p.relative_to(ROOT)) for p in (ROOT / "tests").glob("test_*.py"))
    missing = sorted(unclassified(all_tests, fast, mapped_files(mapping), free))
    assert not missing, f"unclassified tests (fast tier, map, or prose_free): {missing}"
    stray_free = sorted(set(free) - set(all_tests))
    assert not stray_free, f"prose_free names files that are gone: {stray_free}"
    overlap = sorted(set(free) & (set(fast) | mapped_files(mapping)))
    assert not overlap, f"prose_free overlaps the fast tier or map: {overlap}"


def test_every_map_key_matches_and_every_named_test_exists():
    mapping, _ = load_map(MAP_PATH)
    files = repo_files()
    unmatched = unmatched_keys(mapping, files)
    assert not unmatched, f"map keys matching no file: {unmatched}"
    have = set(files)
    stale = stale_values(mapping, have, lambda f: (ROOT / f).read_text(errors="replace"))
    assert not stale, f"stale prose-pin map: {stale}"


def split_diff_by_file(diff_text):
    """A combined unified diff -> {file: its diff chunk}, by ``+++ b/`` headers."""
    chunks, current = {}, None
    for line in diff_text.splitlines(keepends=True):
        if line.startswith("+++ b/"):
            current = line[len("+++ b/"):].rstrip("\n")
            chunks.setdefault(current, [])
        if current is not None:
            chunks[current].append(line)
    return {f: "".join(c) for f, c in chunks.items()}


def test_prose_free_gains_are_reclassified():
    _, free = load_map(MAP_PATH)
    base = tripwire_base()
    combined = ""
    if base:
        combined += diff_for(free, base, committed=True)
    combined += diff_for(free, None, committed=False)
    offenders = tripwire_offenders(split_diff_by_file(combined))
    assert not offenders, (
        "reclassify me: prose_free test(s) newly reading prose -- move to the map "
        f"or drop the read: {offenders}"
    )


# Fixtures: the helpers fail the way the live tests rely on.


def test_fixture_total_classification_finds_the_unclassified_file():
    assert unclassified(["tests/test_a.py"], set(), set(), []) == {"tests/test_a.py"}
    assert not unclassified(["tests/test_a.py"], {"tests/test_a.py"}, set(), [])
    assert not unclassified(["tests/test_a.py"], set(), {"tests/test_a.py"}, [])
    assert not unclassified(["tests/test_a.py"], set(), set(), ["tests/test_a.py"])


def test_fixture_a_key_matching_no_file_is_unmatched():
    assert unmatched_keys({"docs/**": []}, ["src/x.py"]) == ["docs/**"]
    assert not unmatched_keys({"docs/**": []}, ["docs/x.md"])


def test_fixture_a_map_naming_a_gone_or_dropped_test_is_stale():
    assert stale_values({"k": ["tests/gone.py"]}, set(), lambda f: "") == [
        "tests/gone.py is gone (key 'k')"
    ]
    assert stale_values(
        {"k": ["tests/t.py::test_old"]}, {"tests/t.py"}, lambda f: "def test_new():\n    pass\n"
    ) == ["tests/t.py::test_old is not collected (key 'k')"]
    assert not stale_values(
        {"k": ["tests/t.py::test_new"]}, {"tests/t.py"}, lambda f: "def test_new():\n    pass\n"
    )


def test_fixture_tripwire_flags_repo_reads_not_tmp_fixtures():
    repo = '+    skill = (ROOT / "src" / "deixon_engine" / "skills" / "x.md").read_text()\n'
    assert tripwire_offenders({"f": repo}) == {"f": [repo[1:].rstrip("\n")]}
    via_helper = '+    text = (SKILLS / f"{name}.md").read_text(encoding="utf-8")\n'
    assert "f" in tripwire_offenders({"f": via_helper})
    tmp = '+    p = tmp_path / "x.md"\n'
    assert not tripwire_offenders({"f": tmp})
    constructed = '+    _write(repo, "README.md", "child\\n")\n'
    assert not tripwire_offenders({"f": constructed})
    fixture = '+    p = ROOT / "tests" / "fixtures" / "x.md"\n'
    assert not tripwire_offenders({"f": fixture})
    comment = "+# see docs/guide.md for the wording\n"
    assert not tripwire_offenders({"f": comment})
    plain = '+    assert got == "x.md"\n'
    assert not tripwire_offenders({"f": plain})
