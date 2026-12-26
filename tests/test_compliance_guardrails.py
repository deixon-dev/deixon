"""Compliance guardrails: licence, notices, shipped notices, and public wording.

Each check states the invariant it holds and fails when that invariant breaks:

* ``LICENSE`` is byte-for-byte the canonical Apache License 2.0 text (pinned sha256 below,
  so a title or clause change fails even though the appendix still says "Version 2.0"), and
  ``pyproject.toml`` declares the same.
* ``NOTICE`` exists, names third-party software, and names every tracked jar under
  ``src/deixon_engine/tools/``; every library shaded into such a jar is mentioned in ``NOTICE``
  (read from each ``META-INF/maven/<group>/<artifact>/pom.properties`` in the jar -- groupId and
  artifactId parsed from that file -- plus the class packages for the libraries
  that ship no Maven row). A jar added without a notice row, a shaded library dropped from
  ``NOTICE``, or a library still declared in ``NOTICE`` but no longer in the jar, fails.
* The wheel and the sdist both ship ``LICENSE`` and ``NOTICE`` (built the supported way, as in
  ``tests/test_packaging.py``); dropping them from the packaging fails.
* No hype or judgemental label, and no funding/valuation amount, appears in ``README.md`` or
  ``docs/**``. The lists are kept to wording verified absent from the tree when written; the
  planted-fault test shows each entry fires (Rule 2).

Rule 12: ``MUTATIONS`` disables one line of this file per guard and shows the check then passes
the planted fault it exists to refuse -- each line is load-bearing. The packaging guard's break
is shown in a copy stripped of its licence files (``test_wheel_guard_reddens_...``).
"""

from __future__ import annotations

import hashlib
import re
import shutil
import subprocess
import sys
import tarfile
import types
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _build_copy(root: Path, dst: Path) -> Path:
    """A copy of ``root`` to build in. setuptools writes ``build/`` and ``src/*.egg-info`` into the tree it builds, so
    two builds of one tree at once collide (pytest-xdist runs test_packaging.py beside this file); each
    build gets its own. Only the build exhaust, caches and ``.git`` stay behind."""
    def ignore(where: str, names: list[str]) -> set[str]:
        skip = {n for n in names if n == "__pycache__" or n.endswith(".egg-info")}
        if Path(where) == root:
            skip |= {".git", "build", "dist", ".venv", "venv", ".pytest_cache"} & set(names)
        return skip
    shutil.copytree(root, dst, ignore=ignore, symlinks=True)
    return dst

#: sha256 of the canonical Apache License 2.0 text as shipped in ``LICENSE`` (11358 bytes).
#: Any byte change -- title "Version 2.0" -> "1.1", a dropped clause -- fails against this pin;
#: update it only after verifying the replacement is byte-for-byte the canonical text.
_APACHE_2_0_SHA256 = "cfc7749b96f63bd31c3c42b5c471bf756814053e847c10f3eb003417bc523d30"

#: Wording no public page may carry: hype and judgemental labels, case-insensitive substrings.
#: Verified 0 hits in README.md and docs/** when written; the planted test below shows each fires.
BANNED_WORDS = (
    "moonshot",
    "worth watching",
    "worth noting",
    "revolutionary",
    "game-changer",
    "game changer",
    "best-in-class",
    "world-class",
    "10x faster",
)

#: Funding and valuation amounts are not public wording. Each pattern has 0 hits in README.md and
#: docs/** today: "raised $...", a dollar amount with a million/billion scale word, and a funding
#: or valuation word followed shortly by a dollar amount on the same line. Alloy's ``State$0``
#: atoms are not amounts: they carry no scale word and no funding word.
FUNDING_PATTERNS = (
    re.compile(r"(?i)\braised\s*\$"),
    re.compile(r"\$[0-9][0-9.,]*\s*(?:M|B|million|billion)\b"),
    re.compile(r"(?i)\b(?:valuation|funding)\b[^.\n]{0,40}\$"),
)

#: Libraries ``NOTICE`` declares shaded into the bundled jar, and the class package each one
#: contributes to that jar. A rebuild must update this row with ``NOTICE``: a row whose classes
#: are absent from the jar, or whose name is absent from ``NOTICE``, fails below.
SHADED_LIBRARIES = {
    "JavaParser": "com/github/javaparser/",
    "Javassist": "javassist/",
    "Guava": "com/google/common/",
    "JSpecify": "org/jspecify/",
    "Error Prone": "com/google/errorprone/",
    "J2ObjC": "com/google/j2objc/",
    "checker-qual": "org/checkerframework/",
}

#: A Maven artifact id ``NOTICE`` spells in other words; every other id must appear as written.
_ARTIFACT_NOTICE_NAMES = {
    "error_prone_annotations": "Error Prone",
    "j2objc-annotations": "J2ObjC",
}


def _tracked(pattern: str) -> list[str]:
    return subprocess.run(["git", "ls-files", pattern], cwd=ROOT, capture_output=True,
                          text=True, check=True).stdout.split()


def _notice_text() -> str:
    return (ROOT / "NOTICE").read_text(encoding="utf-8")


def _license_problems(text: str, declared: str) -> list[str]:
    """Why ``text`` is not the Apache-2.0 licence ``declared`` claims, if it is not.

    Text identity is the pinned sha256 of the canonical Apache-2.0 text, not substrings: the
    appendix of a mutated copy still contains "Version 2.0", so a substring check passed a
    copy whose title was changed to 1.1.
    """
    problems = []
    if hashlib.sha256(text.encode("utf-8")).hexdigest() != _APACHE_2_0_SHA256:
        problems.append("LICENSE is not the canonical Apache-2.0 text (sha256 mismatch "
                        f"against pinned {_APACHE_2_0_SHA256}); a title or clause change fails here")
    if declared != "Apache-2.0":
        problems.append(f"pyproject declares {declared!r}, not Apache-2.0")
    return problems


def _jar_maven_libraries(jar: Path) -> set[tuple[str, str]]:
    """(groupId, artifactId) for every ``META-INF/maven/<group>/<artifact>/pom.properties``
    the jar carries, parsed from that file's own ``groupId=``/``artifactId=`` lines (the path
    segments are the fallback if a line is absent). The real entries have five segments, so a
    len-4 directory-entry filter read only the empty segment and returned ``{''}``."""
    out = set()
    prefix = ("META-INF", "maven")
    with zipfile.ZipFile(jar) as zf:
        for name in zf.namelist():
            parts = name.split("/")
            if len(parts) != 5 or tuple(parts[:2]) != prefix or parts[4] != "pom.properties":
                continue
            props = {}
            for line in zf.read(name).decode("utf-8", "replace").splitlines():
                if "=" in line and not line.lstrip().startswith("#"):
                    key, _, value = line.partition("=")
                    props[key.strip()] = value.strip()
            out.add((props.get("groupId") or parts[2], props.get("artifactId") or parts[3]))
    return out


def _jar_artifact_ids(jar: Path) -> set[str]:
    """The Maven artifact ids a jar declares for itself and its shaded libraries."""
    return {artifact for _group, artifact in _jar_maven_libraries(jar)}


def _jar_entry_names(jar: Path) -> list[str]:
    with zipfile.ZipFile(jar) as zf:
        return zf.namelist()


def missing_jar_notices(notice: str, jar_names: list[str]) -> list[str]:
    """Tracked jars ``NOTICE`` does not name."""
    return [jar for jar in jar_names if Path(jar).name not in notice]


def missing_library_notices(notice: str, artifacts: set[str]) -> list[str]:
    """Shaded artifact ids ``NOTICE`` does not mention (our own module excluded)."""
    low = notice.lower()
    out = []
    for artifact in sorted(artifacts):
        if artifact == "dx-java-extract":
            continue
        named = _ARTIFACT_NOTICE_NAMES.get(artifact, artifact)
        if named.lower() not in low:
            out.append(artifact)
    return out


def wording_violations(path: str, text: str) -> list[str]:
    """Banned public wording in one page's text: the hype words and the funding patterns."""
    out = []
    for n, line in enumerate(text.splitlines(), 1):
        low = line.lower()
        for word in BANNED_WORDS:
            if word in low:
                out.append(f"{path}:{n}: banned wording {word!r}")
        for pattern in FUNDING_PATTERNS:
            m = pattern.search(line)
            if m:
                out.append(f"{path}:{n}: funding/valuation amount {m.group(0)!r}")
    return out


def test_license_is_apache_2_0_and_pyproject_agrees():
    import tomllib
    declared = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["license"]
    problems = _license_problems((ROOT / "LICENSE").read_text(encoding="utf-8"), declared)
    assert problems == [], problems


def test_license_check_bites_on_title_and_clause_mutations_in_a_copy():
    """Break row for the digest pin: unchanged passes; title 2.0->1.1 fails (the appendix
    still contains "Version 2.0", which the old substring check was fooled by); dropping a
    clause line fails."""
    real = (ROOT / "LICENSE").read_text(encoding="utf-8")
    assert _license_problems(real, "Apache-2.0") == []
    titled = real.replace("Version 2.0, January 2004", "Version 1.1, January 2004", 1)
    assert titled != real and "Version 2.0" in titled  # the poison the substring check drank
    assert _license_problems(titled, "Apache-2.0") != []
    clause_gone = "\n".join(line for line in real.splitlines()
                              if "shall mean the terms and conditions" not in line)
    assert clause_gone != real
    assert _license_problems(clause_gone, "Apache-2.0") != []


def test_notice_names_third_party_software_and_every_tracked_jar():
    notice = _notice_text()
    assert "third parties" in notice.lower()
    jars = _tracked("src/deixon_engine/tools/*.jar")
    assert jars, "the bundled extractor jar is tracked; a scan finding none guards nothing"
    assert missing_jar_notices(notice, jars) == [], missing_jar_notices(notice, jars)


def test_notice_mentions_every_library_shaded_into_a_tracked_jar():
    notice = _notice_text()
    jars = _tracked("src/deixon_engine/tools/*.jar")
    assert jars
    missing = []
    for jar in jars:
        missing += missing_library_notices(notice, _jar_artifact_ids(ROOT / jar))
    assert missing == [], f"shaded into a tracked jar but not named in NOTICE: {missing}"


def test_shaded_library_guard_bites_on_new_maven_entry_and_dropped_notice_row(tmp_path):
    """Break row for the pom.properties parser: the shipped jar's failureaccess and
    listenablefuture rows are invisible to a len-4 path filter, so dropping them from a
    NOTICE copy must now fail; and a copy jar carrying a new
    ``META-INF/maven/org.example/newlib/pom.properties`` must fail against the real NOTICE
    while naming it -- the parser reading the real entries, not ``{''}``."""
    notice = _notice_text()
    jars = _tracked("src/deixon_engine/tools/*.jar")
    real_jar = ROOT / jars[0]
    artifacts = _jar_artifact_ids(real_jar)
    assert "" not in artifacts and "dx-java-extract" in artifacts
    assert {"failureaccess", "listenablefuture"} <= artifacts, sorted(artifacts)
    assert _jar_maven_libraries(real_jar) >= {("com.google.guava", "failureaccess"),
                                              ("com.google.guava", "listenablefuture")}
    assert missing_library_notices(notice, artifacts) == []
    dropped = notice.replace("failureaccess", "").replace("listenablefuture", "")
    assert dropped != notice
    missing = missing_library_notices(dropped, artifacts)
    assert "failureaccess" in missing and "listenablefuture" in missing, missing
    probe = tmp_path / "probe.jar"
    shutil.copyfile(real_jar, probe)
    with zipfile.ZipFile(probe, "a") as zf:
        zf.writestr("META-INF/maven/org.example/newlib/pom.properties",
                    "groupId=org.example\nartifactId=newlib\nversion=1\n")
    assert "newlib" in _jar_artifact_ids(probe)
    assert missing_library_notices(notice, _jar_artifact_ids(probe)) == ["newlib"]


def test_every_declared_shaded_library_is_in_the_jar_and_named_in_notice():
    """The declared set, both directions: each row's classes are in a tracked jar, and its name
    is in ``NOTICE``. A rebuild that drops or adds a library without updating both fails here."""
    notice = _notice_text()
    jars = _tracked("src/deixon_engine/tools/*.jar")
    assert jars
    entries = [name for jar in jars for name in _jar_entry_names(ROOT / jar)]
    for library, package in SHADED_LIBRARIES.items():
        assert library in notice, f"{library} is declared shaded but not named in NOTICE"
        assert any(name.startswith(package) for name in entries), \
            f"{library} is named in NOTICE but no {package} classes are in a tracked jar"


def _wheel_path(dest: Path) -> Path:
    dest.mkdir(parents=True, exist_ok=True)
    r = subprocess.run([sys.executable, "-m", "pip", "wheel", ".", "--no-deps",
                        "--no-build-isolation", "-w", str(dest), "-q"],
                       cwd=_build_copy(ROOT, dest / "tree"), capture_output=True, text=True, timeout=300)
    assert r.returncode == 0, r.stderr[-2000:]
    wheels = sorted(dest.glob("*.whl"))
    assert len(wheels) == 1, wheels
    return wheels[0]


def _sdist_names(dest: Path) -> set[str]:
    dest.mkdir(parents=True, exist_ok=True)
    r = subprocess.run([sys.executable, "-c",
                        "from setuptools import build_meta; print(build_meta.build_sdist(str(__import__('sys').argv[1])))",
                        str(dest)],
                       cwd=_build_copy(ROOT, dest / "tree"), capture_output=True, text=True, timeout=300)
    assert r.returncode == 0, r.stderr[-2000:]
    sdists = sorted(dest.glob("*.tar.gz"))
    assert len(sdists) == 1, sdists
    with tarfile.open(sdists[0]) as tf:
        return {name.split("/", 1)[-1] for name in tf.getnames()}


def test_wheel_and_sdist_ship_license_and_notice(tmp_path):
    """Removing LICENSE or NOTICE from the packaging reddens this: both names must ship."""
    with zipfile.ZipFile(_wheel_path(tmp_path / "wheel")) as zf:
        wheel = set(zf.namelist())
    for name in ("LICENSE", "NOTICE"):
        assert any(n.endswith(f"licenses/{name}") for n in wheel), \
            f"the wheel does not ship {name} under dist-info/licenses"
    sdist = _sdist_names(tmp_path / "sdist")
    for name in ("LICENSE", "NOTICE"):
        assert name in sdist, f"the sdist does not ship {name}"


def test_no_banned_wording_in_readme_or_docs():
    found = []
    for page in [ROOT / "README.md", *sorted((ROOT / "docs").rglob("*.md"))]:
        found += wording_violations(page.relative_to(ROOT).as_posix(),
                                    page.read_text(encoding="utf-8"))
    assert found == [], "\n".join(found[:60])


def test_each_wording_rule_fires_on_a_planted_line_and_spares_ordinary_prose():
    for word in BANNED_WORDS:
        assert wording_violations("x.md", f"a {word} claim"), word
    for planted in ("it raised $5M in a seed round",
                    "sold at a $2 billion valuation",
                    "closed a $20M round"):
        assert wording_violations("x.md", planted), planted
    for fine in ("State$0 < State$1", "runs 3 replicas", "the best guess is recorded"):
        assert wording_violations("x.md", fine) == [], fine


# ---------------------------------------------------------------- rule 12: mutation rows and replay

def _trap(*parts: str) -> str:
    """A line of this file spelled from parts, so the needle it disables appears exactly once."""
    return "".join(parts)


#: (the line that refuses the fault, the same line with the refusal dropped, the planted input,
#: the shipped helper that must report it). Each row proves both halves: the shipped helper
#: reports the planted fault, and with that line gone the fault passes.
MUTATIONS = {
    "license-digest-not-read": (
        _trap('if hashlib.sha256(text.encode("utf-8")).hexdigest() != ', "_APACHE_2_0_SHA256:"),
        "if False:",
        "Apache License\nVersion 1.1, January 2004\n",
        "_license_problems",
    ),
    "jar-name-not-read": (
        _trap("if Path(jar).name not in ", "notice]"),
        "if False]",
        "deixon\nthird parties\n",
        "missing_jar_notices",
    ),
    "shaded-library-not-read": (
        _trap("if named.lower() not in ", "low:"),
        "if False:",
        "deixon\nthird parties\n",
        "missing_library_notices",
    ),
    "banned-word-not-read": (
        _trap("if word in ", "low:"),
        "if False:",
        "A moonshot claim.\n",
        "wording_violations",
    ),
}

_JAR = "dx-java-extract.jar"


def _mutant(needle: str, replacement: str) -> types.ModuleType:
    """This file with one line disabled, importable enough to run its helpers."""
    source = Path(__file__).read_text()
    assert source.count(needle) == 1, f"the mutation's line is gone or ambiguous: {needle!r}"
    module = types.ModuleType("compliance_mutant")
    module.__file__ = str(Path(__file__).resolve())
    exec(compile(source.replace(needle, replacement, 1), module.__file__, "exec"), module.__dict__)
    return module


def test_mutations_are_rows_with_unique_anchors_and_named_helpers():
    assert set(MUTATIONS) == {"license-digest-not-read", "jar-name-not-read",
                               "shaded-library-not-read", "banned-word-not-read"}
    for name, (needle, replacement, _planted, helper) in MUTATIONS.items():
        assert needle != replacement, name
        assert callable(globals().get(helper)), (name, helper)


@pytest.mark.parametrize("name", sorted(MUTATIONS))
def test_each_mutation_flips_the_verdict_it_names(name):
    needle, replacement, planted, helper_name = MUTATIONS[name]
    shipped = globals()[helper_name]
    mutant = getattr(_mutant(needle, replacement), helper_name)
    if name == "license-digest-not-read":
        assert shipped(planted, "Apache-2.0") != []
        assert mutant(planted, "Apache-2.0") == []
    elif name == "jar-name-not-read":
        assert shipped(planted, [f"src/deixon_engine/tools/{_JAR}"]) == [f"src/deixon_engine/tools/{_JAR}"]
        assert mutant(planted, [f"src/deixon_engine/tools/{_JAR}"]) == []
    elif name == "shaded-library-not-read":
        assert shipped(planted, {"guava"}) == ["guava"]
        assert mutant(planted, {"guava"}) == []
    elif name == "banned-word-not-read":
        assert shipped("x.md", planted) != []
        assert mutant("x.md", planted) == []


def test_wheel_guard_reddens_when_a_license_file_is_removed(tmp_path):
    """The packaging half of Rule 2, shown in a copy: the assertion the wheel test makes, over a
    wheel stripped of its licence files, fails for each name it requires."""
    stripped = tmp_path / "stripped.whl"
    with zipfile.ZipFile(_wheel_path(tmp_path / "built")) as zin, \
            zipfile.ZipFile(stripped, "w") as zout:
        for item in zin.infolist():
            if item.filename.endswith(("licenses/LICENSE", "licenses/NOTICE")):
                continue
            zout.writestr(item, zin.read(item.filename))
    with zipfile.ZipFile(stripped) as zf:
        names = set(zf.namelist())
    for name in ("LICENSE", "NOTICE"):
        with pytest.raises(AssertionError):
            assert any(n.endswith(f"licenses/{name}") for n in names), name
