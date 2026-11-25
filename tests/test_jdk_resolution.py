"""Portable JDK resolution: ``java()`` finds a *working* JDK with no setup.

Regression: it returned the first ``java`` on PATH unvalidated, so a default macOS
shell got the Apple stub and every checking tool went unavailable until the operator
hand-set PATH. Resolution now searches explicit
env vars, well-known install locations, then every PATH match, validating each by
executing ``-version``; ``javac`` comes from the same home.

All tests are hermetic: fake JDK trees under tmp_path, real install roots and
environment neutralised. No real JVM is needed or touched.
"""

import os
import stat
import sys

import pytest

from deixon_engine import prereqs
from deixon_engine.checker import process
from deixon_engine.errors import BackendUnavailable

pytestmark = pytest.mark.skipif(os.name != "posix", reason="fake JDKs are POSIX shell scripts")

JAVA_17 = 'openjdk version "17.0.9" 2023-10-17\nOpenJDK Runtime Environment\n'
JAVA_21 = 'openjdk version "21.0.1" 2023-10-17\nOpenJDK Runtime Environment\n'
JAVA_8 = 'openjdk version "1.8.0_382"\nOpenJDK Runtime Environment\n'


def _script(path, *, version=None, exit_code=0, stderr=None):
    """An executable fake ``java``: prints ``version`` (or ``stderr``) to stderr."""
    path.parent.mkdir(parents=True, exist_ok=True)
    body = stderr if stderr is not None else (version or "")
    path.write_text(f"#!/bin/sh\nprintf '%s' {body!r} >&2\nexit {exit_code}\n")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return path


def _jdk(root, *, version=JAVA_17, with_javac=True):
    """A fake JDK home with ``bin/java`` (and ``bin/javac`` unless asked otherwise)."""
    java = _script(root / "bin" / "java", version=version)
    if with_javac:
        _script(root / "bin" / "javac", version=version)
    return root, java


@pytest.fixture
def isolated(monkeypatch):
    """Neutralise the real machine: no env vars, no install roots, empty PATH."""
    monkeypatch.delenv("DEIXON_JAVA", raising=False)
    monkeypatch.delenv("JAVA_HOME", raising=False)
    monkeypatch.setattr(process, "_install_roots", lambda: [])
    monkeypatch.setattr(process, "_VALIDATED", {})
    monkeypatch.setenv("PATH", "")
    return monkeypatch


def _count_version_runs(monkeypatch):
    calls = []
    real = process.run

    def run(cmd, **kw):
        if cmd[-1:] == ["-version"]:
            calls.append(cmd[0])
        return real(cmd, **kw)

    monkeypatch.setattr(process, "run", run)
    return calls


def test_a_resolved_jdk_is_executed_once_per_process(isolated, tmp_path):
    _, java = _jdk(tmp_path / "jdk-17")
    isolated.setenv("JAVA_HOME", str(tmp_path / "jdk-17"))
    calls = _count_version_runs(isolated)
    assert process.java() == str(java) and process.java() == str(java) and process.javac()
    assert process.resolve_jdk() == tmp_path / "jdk-17"
    assert calls == [str(java)]                          # validated once, not once per call


def test_an_edited_binary_is_validated_again(isolated, tmp_path):
    _, java = _jdk(tmp_path / "jdk-17")
    isolated.setenv("JAVA_HOME", str(tmp_path / "jdk-17"))
    calls = _count_version_runs(isolated)
    assert process.java() == str(java)
    _script(java, stderr="broken", exit_code=1)          # same path, new contents (size and mtime change)
    os.utime(java, ns=(java.stat().st_atime_ns, java.stat().st_mtime_ns + 10**9))
    with pytest.raises(BackendUnavailable):
        process.java()
    assert calls == [str(java), str(java)]


def test_deixon_java_home_wins(isolated, tmp_path):
    _, path_java = _jdk(tmp_path / "jdk-21", version=JAVA_21)
    path_dir = tmp_path / "pathbin"
    _script(path_dir / "java", version=JAVA_17)
    isolated.setenv("DEIXON_JAVA", str(tmp_path / "jdk-21"))
    isolated.setenv("PATH", str(path_dir))
    assert process.java() == str(path_java)


def test_deixon_java_accepts_the_binary_itself(isolated, tmp_path):
    _, java = _jdk(tmp_path / "jdk", version=JAVA_17)
    isolated.setenv("DEIXON_JAVA", str(java))
    assert process.java() == str(java)


def test_java_home_dir_and_binary_forms(isolated, tmp_path):
    home, java = _jdk(tmp_path / "jdk", version=JAVA_17)
    isolated.setenv("JAVA_HOME", str(home))
    assert process.java() == str(java)
    isolated.setenv("JAVA_HOME", str(java))
    assert process.java() == str(java)


def test_deixon_java_beats_java_home(isolated, tmp_path):
    _, first = _jdk(tmp_path / "first", version=JAVA_21)
    _jdk(tmp_path / "second", version=JAVA_17)
    isolated.setenv("DEIXON_JAVA", str(tmp_path / "first"))
    isolated.setenv("JAVA_HOME", str(tmp_path / "second"))
    assert process.java() == str(first)


def test_skips_stub_and_broken_entries_on_path(isolated, tmp_path):
    stub = tmp_path / "stub"
    _script(stub / "java", exit_code=1, stderr="No Java runtime present, requesting install.\n")
    garbage = tmp_path / "garbage"
    _script(garbage / "java", exit_code=0, stderr="not a version line\n")
    dead = tmp_path / "dead"
    (dead / "java").parent.mkdir(parents=True, exist_ok=True)
    (dead / "java").write_text("#!/bin/sh\nexit 0\n")  # not executable
    good = tmp_path / "good"
    _, want = _jdk(good, version=JAVA_17)
    isolated.setenv("PATH", os.pathsep.join(str(d) for d in (stub, garbage, dead, good / "bin")))
    assert process.java() == str(want)


def test_install_roots_prefer_the_newest(isolated, tmp_path):
    jvms = tmp_path / "jvms"
    _jdk(jvms / "jdk-17", version=JAVA_17)
    _, want = _jdk(jvms / "jdk-21", version=JAVA_21)
    isolated.setattr(process, "_install_roots", lambda: [str(jvms / "*")])
    assert process.java() == str(want)


def test_old_java_resolves_but_prereqs_flag_the_floor(isolated, tmp_path):
    home, java = _jdk(tmp_path / "jdk8", version=JAVA_8)
    isolated.setenv("JAVA_HOME", str(home))
    assert process.java() == str(java)  # resolution only needs a working binary
    problems = prereqs.check_prerequisites(python_version=(3, 12))
    assert problems == ["Java 17 or later is required; found Java 8"]


def test_resolve_binary_itself_refuses_when_nothing_works(isolated):
    with pytest.raises(BackendUnavailable):
        process._resolve_binary()


def test_no_jdk_refuses_actionably(isolated):
    with pytest.raises(BackendUnavailable) as exc:
        process.java()
    message = str(exc.value)
    assert "$DEIXON_JAVA" in message and "$JAVA_HOME" in message
    assert "no verdict is possible" in message


def test_no_jdk_lists_what_was_tried(isolated, tmp_path):
    stub = tmp_path / "stub"
    _script(stub / "java", exit_code=1, stderr="No Java runtime present.\n")
    isolated.setenv("PATH", str(stub))
    with pytest.raises(BackendUnavailable) as exc:
        process.java()
    assert str(stub / "java") in str(exc.value)


def test_javac_comes_from_the_same_home(isolated, tmp_path):
    home, _ = _jdk(tmp_path / "jdk", version=JAVA_17, with_javac=True)
    isolated.setenv("JAVA_HOME", str(home))
    assert process.javac() == str(home / "bin" / "javac")


def test_javac_missing_says_jre_not_enough(isolated, tmp_path):
    home, _ = _jdk(tmp_path / "jre", version=JAVA_17, with_javac=False)
    isolated.setenv("JAVA_HOME", str(home))
    with pytest.raises(BackendUnavailable) as exc:
        process.javac()
    assert "JRE" in str(exc.value)


def test_prereqs_healthy_with_a_fake_jdk(isolated, tmp_path):
    home, _ = _jdk(tmp_path / "jdk", version=JAVA_21)
    isolated.setenv("JAVA_HOME", str(home))
    assert prereqs.check_prerequisites(python_version=(3, 12)) == []


def test_java_major_parser_moved_without_changing():
    assert process.java_major is prereqs.java_major
    assert prereqs.java_major(JAVA_17) == 17
    assert prereqs.java_major(JAVA_8) == 8
    assert prereqs.java_major("no version here") is None


def test_bogus_env_values_are_ignored_not_fatal(isolated, tmp_path):
    _, want = _jdk(tmp_path / "jdk", version=JAVA_17)
    isolated.setenv("DEIXON_JAVA", str(tmp_path / "does-not-exist"))
    isolated.setenv("JAVA_HOME", "")
    isolated.setenv("PATH", str(tmp_path / "jdk" / "bin"))
    assert process.java() == str(want)
