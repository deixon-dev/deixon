"""Docs version pins and counts track the code.

Release pins name one tag everywhere (bump LATEST_TAG with the release);
tool counts equal the live server. Both drifted silently before.

So did the prose beside the pin: a file whose command said v0.7.0 said in the
next sentence that the published wheel was 0.6.0. The walkthrough carried a pin
of its own outside this list, so no test could see it. Both are guarded here:
PINNED_FILES holds every file with a pin (the walkthrough was the one missing),
and the prose that names the current release is read as a claim, not as history.
"""
import importlib.util
import itertools
import re
import sys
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


def _emitted_pattern_kinds():
    import ast

    from deixon_engine.facts.go_patterns import KINDS as GO_KINDS
    from deixon_engine.facts.java_patterns import JAVA_KINDS
    from deixon_engine.facts.node_patterns import KINDS as ND_KINDS
    from deixon_engine.index.patterns import KINDS as PY_KINDS
    from deixon_engine.index.patterns import PROPERTY as PY_PROPERTY

    def literals(rel):  # AST Pattern("kind", ...) literals in one module
        tree = ast.parse((ROOT / rel).read_text(encoding="utf-8"))
        return {n.args[0].value for n in ast.walk(tree)
                if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
                and n.func.id == "Pattern" and n.args
                and isinstance(n.args[0], ast.Constant) and isinstance(n.args[0].value, str)}

    java = literals("src/deixon_engine/facts/java_patterns.py")
    assert java == set(JAVA_KINDS) | {"lock-order-cycle"}, \
        f"Java emitted kinds moved: emitted-not-tuple {sorted(java - set(JAVA_KINDS))}, tuple-not-emitted {sorted(set(JAVA_KINDS) - java)}"
    assert literals("src/deixon_engine/facts/go_patterns.py") == set(GO_KINDS)
    assert literals("src/deixon_engine/facts/node_patterns.py") == set(ND_KINDS)
    assert set(PY_PROPERTY) == set(PY_KINDS)
    return {"Python": set(PY_KINDS), "Java": java, "Go": set(GO_KINDS),
            "Node": set(ND_KINDS), "Lean": set()}


_PATTERN_COUNT_PATTERNS = (
    (r"(\d+) pattern kinds and 1 worked example for Go, (\d+) pattern kinds and 1 for Node",
     ("Go", "Node")),
    (r"Python \([^,\n]*?; (\d+) pattern kinds\), Java \([^,\n]*?; (\d+)\), Go \((\d+)\), Node\.js \([^,\n]*?; (\d+)\)",
     ("Python", "Java", "Go", "Node")),
    (r"fewer detector kinds \((\d+) and (\d+)\)",
     ("Go", "Node")),
    (r"Python (\d+), Java (\d+), Go (\d+), Node\.js (\d+), Lean 0 detector kinds",
     ("Python", "Java", "Go", "Node")),
    (r"Python (\d+) kinds, Java (\d+) \([^)]*\), Go (\d+) \([^)]*\),? and Node\.js (\d+) dispatcher kinds",
     ("Python", "Java", "Go", "Node")),
)


def _pattern_count_problems(texts):
    """Pattern-count problems in {relative path: text}; empty when every stated count matches."""
    expected = {lang: len(kinds) for lang, kinds in _emitted_pattern_kinds().items()}
    problems = []
    hits_per_pattern = [0] * len(_PATTERN_COUNT_PATTERNS)
    for name, text in texts.items():
        for line_no, block in _blocks(text):
            for idx, (pattern, langs) in enumerate(_PATTERN_COUNT_PATTERNS):
                for m in re.finditer(pattern, block):
                    hits_per_pattern[idx] += 1
                    for lang, stated in zip(langs, m.groups()):
                        if int(stated) != expected[lang]:
                            problems.append(
                                f"{name}:{line_no} says {lang} {stated} pattern kinds, "
                                f"registry emits {expected[lang]}")
            for m in re.finditer(r"(\d+) detector kinds", block):
                stated = int(m.group(1))
                allowed = {0, expected["Go"], expected["Node"]}
                if stated not in allowed:
                    problems.append(
                        f"{name}:{line_no} says {stated} detector kinds, "
                        f"not in {{0, Go={expected['Go']}, Node={expected['Node']}}}")
    for idx, hits in enumerate(hits_per_pattern):
        if not hits:
            problems.append(f"pattern-count pattern {idx + 1} was not found in any scanned file")
    return problems


def _pattern_count_texts():
    paths = [ROOT / "README.md", *sorted((ROOT / "docs").rglob("*.md"))]
    return {str(p.relative_to(ROOT)): p.read_text(encoding="utf-8") for p in paths}


def test_pattern_kind_counts_match_the_registries():
    problems = _pattern_count_problems(_pattern_count_texts())
    assert problems == [], problems[0] if problems else ""


def test_guard_budget_default_matches_the_manual():
    from deixon_engine.guard.hook import DEFAULT_BUDGET

    hits = []
    for path in sorted((ROOT / "docs").rglob("*.md")):
        name = str(path.relative_to(ROOT))
        for line_no, block in _blocks(path.read_text(encoding="utf-8")):
            hits += [(name, line_no, int(v)) for v in
                     re.findall(r"--budget`, (\d+) s unless you set", block)]
    assert hits, "the guard-budget default sentence was not found in docs/**/*.md"
    for name, line_no, stated in hits:
        assert stated == DEFAULT_BUDGET, \
            f"{name}:{line_no} says the guard budget default is {stated} s, engine ships {DEFAULT_BUDGET} s"


def _probe_pattern_counts(row, source_text, workspace):
    texts = _pattern_count_texts()
    texts[row["rel"]] = source_text
    problems = _pattern_count_problems(texts)
    assert problems == [], problems[0]



# ---------------------------------------------------------------- tool schema defaults and the release version

TOOL_DEFAULTS = {
    ('alloy_check', 'mode'): 'requirements',
    ('alloy_check', 'profile'): 'none',
    ('begin_run', 'fresh'): False,
    ('collect_issue_bundle', 'note'): '',
    ('concurrency_facts', 'detail'): False,
    ('file_issue', 'body_extra'): '',
    ('file_issue', 'repo'): 'deixon-dev/deixon',
    ('file_issue', 'title'): '',
    ('generate_alloy_skeleton', 'write'): False,
    ('generate_skeleton', 'write'): False,
    ('golden_approve', 'ref'): 'HEAD',
    ('golden_approve', 'sign'): False,
    ('golden_review', 'ref'): 'HEAD',
    ('golden_run', 'gate'): False,
    ('golden_run', 'head'): 'HEAD',
    ('hunt_symptoms', 'top'): 10,
    ('judge_setup', 'action'): 'status',
    ('lazy_check', 'budget'): 3,
    ('mine_history', 'top_idioms'): 25,
    ('nfr_questions', 'language'): 'python',
    ('nfr_questions', 'profile'): 'default',
    ('nfr_questions', 'service'): 'system',
    ('option_checklist', 'limit'): 40,
    ('property_fails_on_golden', 'kind'): 'bugfix',
    ('propose_deployment_model', 'questions'): True,
    ('propose_slices', 'limit'): 20,
    ('propose_slices', 'view'): 'evidence',
    ('read_sdd_source', 'proposals'): False,
    ('report_finding', 'catalogue'): '',
    ('report_finding', 'direction'): 'none',
    ('report_finding', 'profile'): 'none',
    ('report_finding', 'property'): '',
    ('report_finding', 'round'): 'r1',
    ('report_finding', 'status'): '',
    ('report_finding', 'subject'): '',
    ('report_finding', 'title'): '',
    ('review_commits', 'subdir'): '',
    ('run_fresh_readers', 'formalize_variant'): 'carried-only',
    ('run_fresh_readers', 'readers'): 2,
    ('tla_check', 'profile'): 'none',
    ('tutorial_spec', 'side_by_side'): False,
    ('verify_external_finding', 'source'): 'external observation',
    ('verify_fix', 'merged'): False,
    ('verify_fix', 'on_main'): False,
    ('verify_issue_repro', 'raw_cfg'): '',
    ('verify_issue_repro', 'raw_spec'): '',
    ('verify_issue_repro', 'reason'): '',
    ('verify_issue_repro', 'redacted_cfg'): '',
    ('verify_issue_repro', 'redacted_spec'): '',
    ('verify_issue_repro', 'timeout'): 120,
}


def _tool_default_problems(server_module) -> list[str]:
    """Every non-null schema default matches its pinned literal, and no default appears without a pin."""
    live = {}
    for tool_name, tool in sorted(server_module.build_server(prerequisite_problems=[])._tool_manager._tools.items()):
        for param, schema in sorted((tool.parameters.get("properties") or {}).items()):
            if "default" in schema and schema["default"] is not None:
                live[(tool_name, param)] = schema["default"]
    problems = []
    added = sorted(set(live) - set(TOOL_DEFAULTS))
    gone = sorted(set(TOOL_DEFAULTS) - set(live))
    if added:
        problems.append(f"schema defaults with no pinned literal: {added}")
    if gone:
        problems.append(f"pinned defaults no longer in the schema: {gone}")
    for key in sorted(set(live) & set(TOOL_DEFAULTS)):
        pin, got = TOOL_DEFAULTS[key], live[key]
        if type(got) is not type(pin) or got != pin:
            problems.append(f"{key[0]}.{key[1]} default moved from {pin!r} to {got!r}")
    return problems


def test_tool_schema_defaults_match_pinned_literals():
    from deixon_engine.mcp import server as server_module
    problems = _tool_default_problems(server_module)
    assert problems == [], problems[0]


PYPROJECT = ROOT / "pyproject.toml"


def _version_tag_problems(pyproject_path) -> list[str]:
    import tomllib

    data = tomllib.loads(Path(pyproject_path).read_text(encoding="utf-8"))
    version = str((data.get("project") or {}).get("version") or "")
    if not version:
        return ["pyproject.toml names no project version"]
    if f"v{version}" != LATEST_TAG:
        return [f"pyproject version {version!r} does not match the release tag {LATEST_TAG}"]
    return []


def test_pyproject_version_matches_latest_tag():
    problems = _version_tag_problems(PYPROJECT)
    assert problems == [], problems[0]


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


def _assert_jar_pin_holds(jars_path):
    problems = _jar_pin_problems(jars_path, WORKFLOW)
    assert problems == [], problems[0]


_SERIAL = itertools.count()


def _load_mutant_server(source_text, workspace):
    unique = f"deixon_engine.mcp._docs_pins_mutant_{next(_SERIAL)}"
    folder = Path(workspace) / "modules"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{unique.rpartition('.')[2]}.py"
    path.write_text(source_text, encoding="utf-8")
    spec = importlib.util.spec_from_file_location(unique, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[unique] = module
    try:
        spec.loader.exec_module(module)
    except BaseException:
        sys.modules.pop(unique, None)
        raise
    finally:
        path.unlink(missing_ok=True)
    return module


def _probe_jar_pin(row, source_text, workspace):
    mutant = Path(workspace) / "jars.yaml"
    mutant.write_text(source_text, encoding="utf-8")
    _assert_jar_pin_holds(mutant)


def _probe_tool_defaults(row, source_text, workspace):
    module = _load_mutant_server(source_text, workspace)
    try:
        problems = _tool_default_problems(module)
        assert problems == [], problems[0]
    finally:
        sys.modules.pop(module.__name__, None)


def _probe_version_tag(row, source_text, workspace):
    mutant = Path(workspace) / "pyproject.toml"
    mutant.write_text(source_text, encoding="utf-8")
    problems = _version_tag_problems(mutant)
    assert problems == [], problems[0]


MUTATIONS = {
    "jar-version-moved-under-the-ci-cache-key": {
        "rel": "src/deixon_engine/tools/jars.yaml",
        "old": "  version: TLC v1.8.0\n",
        "new": "  version: TLC v1.8.1\n",
        "test": "test_jar_version_pin_agrees_with_its_url_and_ci_cache_key",
        "probe": _probe_jar_pin,
    },
    "a-tool-default-moved": {
        "rel": "src/deixon_engine/mcp/server.py",
        "old": "    def lazy_check(base_root: str, head_root: str, budget: StrictInt = 3, proposal: str | None = None) -> dict:\n",
        "new": "    def lazy_check(base_root: str, head_root: str, budget: StrictInt = 4, proposal: str | None = None) -> dict:   # mutation: a tool schema default moved\n",
        "test": "test_tool_schema_defaults_match_pinned_literals",
        "probe": _probe_tool_defaults,
    },
    "version-bumped-without-a-tag": {
        "rel": "pyproject.toml",
        "old": 'version = "0.7.0"\n',
        "new": 'version = "0.7.1"\n',
        "test": "test_pyproject_version_matches_latest_tag",
        "probe": _probe_version_tag,
    },
    "a-pattern-kind-count-moved": {
        "rel": "README.md",
        "old": "Java (17+; 9)",
        "new": "Java (17+; 8)",
        "test": "test_pattern_kind_counts_match_the_registries",
        "probe": _probe_pattern_counts,
    },
}


def test_mutations_are_rows_with_unique_anchors_and_named_tests():
    assert set(MUTATIONS) == {
        "jar-version-moved-under-the-ci-cache-key",
        "a-tool-default-moved",
        "version-bumped-without-a-tag",
        "a-pattern-kind-count-moved",
    }
    assert len(MUTATIONS) == 4
    for name, row in MUTATIONS.items():
        text = (ROOT / row["rel"]).read_text()
        assert text.count(row["old"]) == 1, f"{name}: anchor matches {text.count(row['old'])} times"
        assert row["new"] != row["old"], name
        assert callable(globals().get(row["test"])), (name, row["test"])
        assert callable(row["probe"]), name


def test_mutation_row_bites(tmp_path):
    for name, row in MUTATIONS.items():
        text = (ROOT / row["rel"]).read_text()
        assert text.count(row["old"]) == 1
        healthy = tmp_path / name / "healthy"
        healthy.mkdir(parents=True, exist_ok=True)
        row["probe"](row, text, healthy)
        mutant = tmp_path / name / "mutant"
        mutant.mkdir(parents=True, exist_ok=True)
        patched = text.replace(row["old"], row["new"], 1)
        assert patched != text
        with pytest.raises(AssertionError):
            row["probe"](row, patched, mutant)
