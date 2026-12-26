"""The Java extractor's source roots (docs/developer/0.8.0-source-roots.md, S0-c): a file's root is its directory
minus its package's directories, all of them as a suffix or none, and a file that cannot be placed gives no root
and is recorded in the raw ``source_roots.unplaced`` with its reason. Fixtures 1-9b of the page's §5.2, on
constructed ``fx.*`` trees, read off ``extract(root)``; the row is the ``typed_args`` type at the ``run2`` call
site, which the symbol solver can give only when it finds the carrier's source under a root.

The ``MUTATIONS`` rows patch ``Main.java``, compile it against the checked-in jar's classes and swap it into a copy
of the jar, so each named mutant of the page is replayed against the fixture that refuses it."""
import json
import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

from deixon_engine.index.java import JAR, extract

ROOT = Path(__file__).resolve().parents[1]
HERE = Path(__file__).resolve()
MAIN = ROOT / "extractors" / "java" / "src" / "main" / "java" / "dev" / "deixon" / "extract" / "Main.java"
pytestmark = pytest.mark.skipif(shutil.which("java") is None or not JAR.exists(),
                                reason="needs java and the Java extractor jar")

#: the carrier: its void-block call site binds ``run2(Runnable)`` only when the solver finds this source
RELAY = """package {pkg};
import java.util.function.Supplier;
public class Relay {
    public void run2(Runnable update) {
        update.run();
    }
    public void run2(Supplier<Object> update) {
    }
}
"""
#: a duplicate carrier whose only overload a void block cannot bind
RELAY_CALLABLE = """package {pkg};
import java.util.concurrent.Callable;
public class Relay {
    public void run2(Callable<Object> update) {
    }
}
"""
RELAY_RUNNABLE = """package {pkg};
public class Relay {
    public void run2(Runnable update) {
        update.run();
    }
}
"""
DESK = """package {pkg};
{imp}
public class Desk {
    private final Relay relay = new Relay();
    private int n;
    public void go() {
        relay.run2(() -> { n++; });
    }
}
"""
SITE = 7                                   # the ``relay.run2`` line in DESK
PLAIN = "package {pkg};\npublic class {name} {{\n    public int f() {{ return 1; }}\n}}\n"


def desk(pkg: str, relay_pkg: str) -> str:
    imp = "" if pkg == relay_pkg else f"import {relay_pkg}.Relay;"
    return DESK.replace("{pkg}", pkg).replace("{imp}", imp)


def plain(pkg: str, name: str) -> str:
    return PLAIN.format(pkg=pkg, name=name) if pkg else PLAIN.replace("package {pkg};\n", "").format(name=name)


def tree(root: Path, files: dict[str, str]) -> Path:
    for rel, source in files.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(source)
    return root


def two_modules(root: Path, relay_dir: str = "api/src/main/java/fx/alpha/gamma") -> Path:
    """The page's §1 tree: ``Desk`` and ``Ledger`` in ``core``, ``Relay`` and ``Port`` (``fx.alpha.gamma``) in
    ``api``, the latter under ``relay_dir``."""
    return tree(root, {
        "core/src/main/java/fx/alpha/beta/Desk.java": desk("fx.alpha.beta", "fx.alpha.gamma"),
        "core/src/main/java/fx/alpha/beta/Ledger.java": plain("fx.alpha.beta", "Ledger"),
        f"{relay_dir}/Relay.java": RELAY.replace("{pkg}", "fx.alpha.gamma"),
        f"{relay_dir}/Port.java": plain("fx.alpha.gamma", "Port"),
    })


@pytest.fixture(autouse=True)
def _no_cache(monkeypatch):
    monkeypatch.setenv("DX_JAVA_CACHE", "0")


def row(raw: dict, function: str, line: int = SITE) -> list[str]:
    return [t["type"] for t in raw["typed_args"] if t["function"] == function and t["line"] == line]


def unplaced(raw: dict) -> list[tuple[str, str, str]]:
    return [(u["path"], u["package"], u["reason"]) for u in raw["source_roots"]["unplaced"]]


def test_two_modules_each_give_their_root(tmp_path):
    """Fixture 1, the test that fails if the feature is removed: the base loop strips one directory and the row is
    absent."""
    raw = extract(two_modules(tmp_path / "t"))
    assert raw["source_roots"] == {"roots": ["api/src/main/java", "core/src/main/java"], "unplaced": []}
    assert row(raw, "fx.alpha.beta.Desk.go") == ["java.lang.Runnable"]


def test_a_file_off_its_package_path_is_unplaced(tmp_path):
    """Fixture 2: ``fx.alpha.gamma`` files under ``fx/alpha/other`` give no root and are named."""
    raw = extract(two_modules(tmp_path / "t", "api/src/main/java/fx/alpha/other"))
    assert raw["source_roots"]["roots"] == ["core/src/main/java"]
    assert unplaced(raw) == [("api/src/main/java/fx/alpha/other/Port.java", "fx.alpha.gamma", "path-mismatch"),
                             ("api/src/main/java/fx/alpha/other/Relay.java", "fx.alpha.gamma", "path-mismatch")]
    assert row(raw, "fx.alpha.beta.Desk.go") == []


def test_a_partial_suffix_match_strips_nothing(tmp_path):
    """Fixture 2b, rule 3's all-or-none: ``fx.alpha.gamma`` under ``x/alpha/gamma`` matches two segments of three.
    A partial strip (or set membership) roots it at ``api/src/main/java/x``."""
    raw = extract(two_modules(tmp_path / "t", "api/src/main/java/x/alpha/gamma"))
    assert raw["source_roots"]["roots"] == ["core/src/main/java"]
    assert unplaced(raw) == [("api/src/main/java/x/alpha/gamma/Port.java", "fx.alpha.gamma", "path-mismatch"),
                             ("api/src/main/java/x/alpha/gamma/Relay.java", "fx.alpha.gamma", "path-mismatch")]
    assert row(raw, "fx.alpha.beta.Desk.go") == []


def test_a_repeated_segment_is_stripped_as_a_suffix(tmp_path):
    """Fixture 3: ``fx.fx.beta`` under ``fx/fx/beta``. It catches neither mutant (fixtures 2b and 3b do)."""
    raw = extract(tree(tmp_path / "t", {
        "core/src/main/java/fx/fx/beta/Desk.java": desk("fx.fx.beta", "fx.fx.gamma"),
        "api/src/main/java/fx/fx/gamma/Relay.java": RELAY.replace("{pkg}", "fx.fx.gamma")}))
    assert raw["source_roots"] == {"roots": ["api/src/main/java", "core/src/main/java"], "unplaced": []}
    assert row(raw, "fx.fx.beta.Desk.go") == ["java.lang.Runnable"]


def test_a_directory_named_like_a_segment_above_the_package_stays(tmp_path):
    """Fixture 3b: ``fx.beta`` under ``fx/fx/beta`` is rooted at ``api/src/main/java/fx``. Set membership strips the
    extra ``fx`` too and loses the row."""
    raw = extract(tree(tmp_path / "t", {
        "api/src/main/java/fx/fx/beta/Desk.java": desk("fx.beta", "fx.gamma"),
        "api/src/main/java/fx/fx/gamma/Relay.java": RELAY.replace("{pkg}", "fx.gamma")}))
    assert raw["source_roots"] == {"roots": ["api/src/main/java/fx"], "unplaced": []}
    assert row(raw, "fx.beta.Desk.go") == ["java.lang.Runnable"]


def test_a_palindromic_package(tmp_path):
    """Fixture 4: ``fx.alpha.fx``, the shape the old loop already got right."""
    raw = extract(tree(tmp_path / "t", {
        "core/src/main/java/fx/alpha/fx/Desk.java": desk("fx.alpha.fx", "fx.alpha.fx"),
        "api/src/main/java/fx/alpha/fx/Relay.java": RELAY.replace("{pkg}", "fx.alpha.fx")}))
    assert raw["source_roots"] == {"roots": ["api/src/main/java", "core/src/main/java"], "unplaced": []}
    assert row(raw, "fx.alpha.fx.Desk.go") == ["java.lang.Runnable"]


def test_a_tree_that_is_the_source_root_itself_is_its_own_root(tmp_path):
    """Rule 3 at its boundary, ``n == k``: pointed at a source root itself, a package directory directly under it
    strips to the tree, so the root is ``.`` and the cross-file call resolves. Moving the boundary to ``n < k``
    sends every such file to rule 4 (``root-above-tree``) and the whole tree onto the fallback, silently. Pinned at
    one segment and at two."""
    raw = extract(tree(tmp_path / "one", {"fx/Desk.java": desk("fx", "fx"),
                                          "fx/Relay.java": RELAY.replace("{pkg}", "fx")}))
    assert raw["source_roots"] == {"roots": ["."], "unplaced": []}
    assert row(raw, "fx.Desk.go") == ["java.lang.Runnable"]
    raw = extract(tree(tmp_path / "two", {"fx/alpha/Desk.java": desk("fx.alpha", "fx.gamma"),
                                          "fx/gamma/Relay.java": RELAY.replace("{pkg}", "fx.gamma")}))
    assert raw["source_roots"] == {"roots": ["."], "unplaced": []}
    assert row(raw, "fx.alpha.Desk.go") == ["java.lang.Runnable"]


def test_a_default_package_file_is_rooted_at_its_directory(tmp_path):
    """Fixture 5, and the same at the top of the tree, whose root is the tree itself (``.``)."""
    raw = extract(tree(tmp_path / "t", {"core/src/main/java/Boot.java": plain("", "Boot")}))
    assert raw["source_roots"] == {"roots": ["core/src/main/java"], "unplaced": []}
    raw = extract(tree(tmp_path / "top", {"Boot.java": plain("", "Boot")}))
    assert raw["source_roots"] == {"roots": ["."], "unplaced": []}


def test_a_tree_that_is_a_package_directory_gets_no_root_outside_it(tmp_path):
    """Fixture 6, rule 4 and the §4.4 loss: pointed at ``src/main/java/fx`` with files in package ``fx``, the true
    root lies above the tree. The old loop rooted it at ``src/main/java``, outside the tree and the raw cache key,
    and so resolved the row; here it must stay absent."""
    outer = tree(tmp_path / "m", {"src/main/java/fx/Desk.java": desk("fx", "fx"),
                                  "src/main/java/fx/Relay.java": RELAY.replace("{pkg}", "fx")})
    raw = extract(outer / "src" / "main" / "java" / "fx")
    assert raw["source_roots"]["roots"] == []
    assert unplaced(raw) == [("Desk.java", "fx", "root-above-tree"), ("Relay.java", "fx", "root-above-tree")]
    assert row(raw, "fx.Desk.go") == []


def test_a_package_file_at_the_top_of_an_unrelated_tree_is_a_mismatch(tmp_path):
    """Fixture 7, rule 5 for a file directly in the tree: ``package tools`` in a tree not named ``tools``."""
    raw = extract(tree(tmp_path / "t", {"Writer.java": plain("tools", "Writer")}))
    assert raw["source_roots"] == {"roots": [], "unplaced": [
        {"path": "Writer.java", "package": "tools", "reason": "path-mismatch"}]}


def test_an_unclean_parse_gives_no_root(tmp_path):
    """Fixture 8, rule 1: a recovered-but-unclean file and an unparsable one give no root, are named ``unparsable``,
    and their siblings keep theirs. A rule that takes any recovered unit roots the first at its own directory."""
    root = two_modules(tmp_path / "t")
    tree(root, {"core/src/main/java/fx/alpha/beta/Broken.java":
                "package fx.alpha.beta;\npublic class Broken { void f( { } }\n",
                "core/src/main/java/fx/alpha/beta/Junk.java": "@@@ ### not java\n"})
    raw = extract(root)
    assert raw["source_roots"]["roots"] == ["api/src/main/java", "core/src/main/java"]
    assert [(p, r) for p, _, r in unplaced(raw)] == [("core/src/main/java/fx/alpha/beta/Broken.java", "unparsable"),
                                                     ("core/src/main/java/fx/alpha/beta/Junk.java", "unparsable")]
    assert row(raw, "fx.alpha.beta.Desk.go") == ["java.lang.Runnable"]
    assert {f["path"]: bool(f["error"]) for f in raw["files"]}["core/src/main/java/fx/alpha/beta/Broken.java"]


def _duplicates(root: Path, api: str, core: str) -> Path:
    return tree(root, {
        "core/src/main/java/fx/alpha/beta/Desk.java": desk("fx.alpha.beta", "fx.alpha.gamma"),
        "api/src/main/java/fx/alpha/gamma/Relay.java": api.replace("{pkg}", "fx.alpha.gamma"),
        "core/src/main/java/fx/alpha/gamma/Relay.java": core.replace("{pkg}", "fx.alpha.gamma")})


def test_a_duplicate_qualified_name_is_the_first_sorted_roots(tmp_path):
    """Fixture 9, ruling 3 both ways: ``fx.alpha.gamma.Relay`` in both roots; ``api`` sorts first and its copy is
    the one the solver reads. Roots handed over in reverse order fail both halves."""
    raw = extract(_duplicates(tmp_path / "a", RELAY_RUNNABLE, RELAY_CALLABLE))
    assert raw["source_roots"]["roots"] == ["api/src/main/java", "core/src/main/java"]
    assert row(raw, "fx.alpha.beta.Desk.go") == ["java.lang.Runnable"]
    raw = extract(_duplicates(tmp_path / "b", RELAY_CALLABLE, RELAY_RUNNABLE))
    assert row(raw, "fx.alpha.beta.Desk.go") == []


def test_nested_roots_are_handed_over_sorted_not_as_first_seen(tmp_path):
    """Fixture 9b: ``src/main/java/b/q/Relay.java`` (package ``q``) is walked before ``src/main/java/q/Relay.java``,
    so first appearance hands the solver ``src/main/java/b`` first and the row is absent. Sorted, ``src/main/java``
    is first and its ``Relay`` binds."""
    raw = extract(tree(tmp_path / "t", {
        "src/main/java/q/Relay.java": RELAY_RUNNABLE.replace("{pkg}", "q"),
        "src/main/java/b/q/Relay.java": RELAY_CALLABLE.replace("{pkg}", "q"),
        "src/main/java/z/Use.java": desk("z", "q").replace("class Desk", "class Use")}))
    assert raw["source_roots"] == {"roots": ["src/main/java", "src/main/java/b"], "unplaced": []}
    assert row(raw, "z.Use.go") == ["java.lang.Runnable"]


def test_the_raw_document_is_byte_identical_across_runs(tmp_path):
    root = two_modules(tmp_path / "t")
    tree(root, {"api/src/main/java/fx/alpha/other/Stray.java": plain("fx.alpha.gamma", "Stray")})
    assert json.dumps(extract(root), sort_keys=False) == json.dumps(extract(root), sort_keys=False)


def test_every_root_lies_inside_the_tree(tmp_path):
    """Falsifier 5 over every tree above: no root is absolute or climbs out."""
    roots = []
    for i, make in enumerate((two_modules, lambda r: tree(r, {"Boot.java": plain("", "Boot")}),
                              lambda r: tree(r, {"fx/Desk.java": desk("fx", "fx")}))):
        roots += extract(make(tmp_path / str(i)))["source_roots"]["roots"]
    assert roots and all(not r.startswith("/") and ".." not in r.split("/") for r in roots), roots


# ---------------------------------------------------------------- rule 12: mutation rows and replay

_RULE3 = """                    if (d.subList(k - n, k).equals(s)) {
                        sr = dir;
                        for (int i = 0; i < n; i++) sr = sr.getParent();
                    } else {
                        reason = "path-mismatch";
                    }
"""

#: name -> (old, new, test that refuses it); each ``old`` matches ``Main.java`` exactly once
MUTATIONS = {
    "the-old-loop": (
        _RULE3,
        """                    sr = dir;
                    for (String part : s) {
                        if (sr.getFileName() != null && sr.getFileName().toString().equals(part)) sr = sr.getParent();
                    }
""",
        "test_two_modules_each_give_their_root"),
    "set-membership": (
        _RULE3,
        """                    sr = dir;
                    while (sr.getFileName() != null && s.contains(sr.getFileName().toString())
                            && !sr.equals(root)) sr = sr.getParent();
""",
        "test_a_directory_named_like_a_segment_above_the_package_stays"),
    "partial-strip": (
        _RULE3,
        """                    sr = dir;
                    for (int i = n - 1; i >= 0 && sr.getFileName() != null
                            && sr.getFileName().toString().equals(s.get(i)); i--) sr = sr.getParent();
""",
        "test_a_partial_suffix_match_strips_nothing"),
    "suffix-boundary-excludes-the-tree-itself": (
        "                } else if (n <= k) {\n",
        "                } else if (n < k) {\n",
        "test_a_tree_that_is_the_source_root_itself_is_its_own_root"),
    "root-above-tree-taken-as-the-tree": (
        """                    reason = above ? "root-above-tree" : "path-mismatch";
""",
        """                    reason = above ? "root-above-tree" : "path-mismatch";
                    if (k == 0) { sr = dir; reason = null; }
""",
        "test_a_tree_that_is_a_package_directory_gets_no_root_outside_it"),
    "mismatch-at-the-top-taken-as-the-tree": (
        """                    reason = above ? "root-above-tree" : "path-mismatch";
""",
        """                    reason = above ? "root-above-tree" : "path-mismatch";
                    if (k == 0 && !above) { sr = dir; reason = null; }
""",
        "test_a_package_file_at_the_top_of_an_unrelated_tree_is_a_mismatch"),
    "any-recovered-unit-is-clean": (
        "                    clean = r.isSuccessful();\n",
        "                    clean = true;\n",
        "test_an_unclean_parse_gives_no_root"),
    "roots-in-reverse-order": (
        "        for (Path sr : sourceRoots.values()) ts.add(new JavaParserTypeSolver(sr));\n",
        "        for (Path sr : sourceRoots.descendingMap().values()) ts.add(new JavaParserTypeSolver(sr));\n",
        "test_a_duplicate_qualified_name_is_the_first_sorted_roots"),
    "roots-in-first-seen-order": (
        "        for (Path sr : sourceRoots.values()) ts.add(new JavaParserTypeSolver(sr));\n",
        "        for (Path sr : new java.util.LinkedHashSet<>(firstSeen)) ts.add(new JavaParserTypeSolver(sr));\n",
        "test_nested_roots_are_handed_over_sorted_not_as_first_seen"),
}
#: the first-seen mutant also needs the walk to remember the order; a second patch on the same file
EXTRA = {
    "roots-in-first-seen-order": (
        "                sourceRoots.put(rel(root, sr), sr);\n",
        "                sourceRoots.put(rel(root, sr), sr);\n                firstSeen.add(sr);\n",
        "        List<Map<String, Object>> unplaced = new ArrayList<>();\n",
        "        List<Map<String, Object>> unplaced = new ArrayList<>();\n        List<Path> firstSeen = new ArrayList<>();\n"),
}


def test_mutations_are_rows_with_unique_anchors_and_named_tests():
    assert set(MUTATIONS) == {"the-old-loop", "set-membership", "partial-strip",
                              "suffix-boundary-excludes-the-tree-itself", "root-above-tree-taken-as-the-tree",
                              "mismatch-at-the-top-taken-as-the-tree", "any-recovered-unit-is-clean",
                              "roots-in-reverse-order", "roots-in-first-seen-order"}
    text = MAIN.read_text()
    for name, (old, new, test_name) in MUTATIONS.items():
        assert text.count(old) == 1, f"{name}: anchor matches {text.count(old)} times"
        assert new != old, name
        assert callable(globals().get(test_name)), (name, test_name)
    for name, (a, b, c, d) in EXTRA.items():
        assert name in MUTATIONS and text.count(a) == 1 and text.count(c) == 1, name


def _patched(name: str | None) -> str:
    text = MAIN.read_text()
    if name is None:
        return text
    old, new, _ = MUTATIONS[name]
    text = text.replace(old, new, 1)
    if name in EXTRA:
        a, b, c, d = EXTRA[name]
        text = text.replace(a, b, 1).replace(c, d, 1)
    return text


def _mutant_jar(dest: Path, name: str | None) -> Path:
    """The checked-in jar with ``Main`` recompiled from the (patched) source against the jar's own classes."""
    src = dest / "src" / "dev" / "deixon" / "extract"
    src.mkdir(parents=True)
    (src / "Main.java").write_text(_patched(name))
    classes = dest / "classes"
    subprocess.run(["javac", "--release", "17", "-nowarn", "-cp", str(JAR), "-d", str(classes),
                    str(src / "Main.java")], check=True, capture_output=True, text=True, timeout=300)
    jar = dest / "dx-java-extract.jar"
    compiled = {p.relative_to(classes).as_posix(): p.read_bytes() for p in classes.rglob("*.class")}
    with zipfile.ZipFile(JAR) as zin, zipfile.ZipFile(jar, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            if item.filename.startswith("/".join(("dev", "deixon", "extract", "Main"))) and item.filename.endswith(".class"):
                continue
            zout.writestr(item, zin.read(item.filename))
        for rel, data in sorted(compiled.items()):
            zout.writestr(rel, data)
    return jar


def _pytest(test_name: str, jar: Path) -> subprocess.CompletedProcess:
    env = {**os.environ, "DX_JAVA_EXTRACT_JAR": str(jar), "DX_JAVA_CACHE": "0"}
    return subprocess.run([sys.executable, "-m", "pytest", str(HERE), "-k", test_name, "-o", "addopts=",
                           "-p", "no:cacheprovider", "-q", "--no-header"],
                          cwd=ROOT, env=env, capture_output=True, text=True, timeout=900)


def _summary(out: str) -> str:
    return next((ln.strip() for ln in reversed(out.splitlines()) if "passed" in ln or "failed" in ln), "")


def _failing_assert(out: str) -> str:
    return next((ln.strip() for ln in out.splitlines() if ln.startswith("E ")), "")


@pytest.mark.skipif(shutil.which("javac") is None, reason="needs a JDK (javac) to build the mutants")
def test_mutations_replay(tmp_path):
    """Every row makes its named test fail; the unpatched source, rebuilt the same way, passes all of them first."""
    names = " or ".join(row[2] for row in MUTATIONS.values())
    control = _pytest(names, _mutant_jar(tmp_path / "control", None))
    print(f"\n[mutation] control -> {_summary(control.stdout)}")
    assert control.returncode == 0, f"the harness fails the control: {control.stdout[-3000:]}"
    survived = []
    for name, (_, _, test_name) in MUTATIONS.items():
        out = _pytest(test_name, _mutant_jar(tmp_path / name, name))
        text = out.stdout + out.stderr
        print(f"[mutation] {name} -> {test_name}: {_summary(text)} | {_failing_assert(text)}")
        if out.returncode == 0 or "1 failed" not in text:
            survived.append(f"{name}: {test_name} did not fail ({_summary(text) or out.returncode})")
    assert survived == [], survived
