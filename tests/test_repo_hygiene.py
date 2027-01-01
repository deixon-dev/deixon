"""The repository hygiene gate (tools/dev/repo_hygiene.py) refuses each kind of junk and leak, and this
repository passes it.

The gate audits a git repository's tracked content and working tree: forbidden tracked junk (finder droppings,
bytecode, virtualenvs, environment files, private-key filenames), large files, broken symlinks, a nested .git
clone or worktree, leak patterns in tracked text (a home path, a machine temp path, the session-state marker,
the owner's username, a PEM private-key block and common token shapes), and malformed tracked JSON/YAML. Each
check is one rule and the rule is what a finding names.

Rule 2: one planted repository per rule shows the gate fires on it, and a clean repository shows it passes.
Rule 12: ``MUTATIONS`` replays each rule over its planted repository after disabling the one line that reports
it, so the list of rules cannot rot into prose -- a dropped check is a green gate, and the replay shows the
line is load-bearing. The allow-list acceptance is a gate of its own: the shipped gate accepts a documented
exception, and disabling the line that reads the exception makes it a finding again.

The fixtures spell each leak literal from parts, exactly as the gate does, so this file -- which the gate scans
when it runs over the real tree -- does not carry the literal it refuses.
"""
from __future__ import annotations

import json
import subprocess
import sys
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
GATE = ROOT / "tools" / "dev" / "repo_hygiene.py"
ALLOW = ROOT / "tools" / "dev" / "repo_hygiene_allow.json"
_MAX = 1_048_576

# The leak literals, spelled from parts so this file does not hold one.
_HOME = "/" + "Users/" + "someone/"
_SCRATCH = "/" + "private/tmp"
_CC = "." + "commandcode"
_UNAME = "ashi" + "tpatel"
_PK = "-----BEGIN " + "RSA PRIVATE KEY-----"
_TOKEN = "ghp_" + "A" * 36


def _load(source: str, name: str) -> types.ModuleType:
    """The gate as a module, from its source: the shipped gate or a one-line mutant of it."""
    module = types.ModuleType(name)
    module.__file__ = str(GATE)
    exec(compile(source, str(GATE), "exec"), module.__dict__)
    return module


def _shipped() -> types.ModuleType:
    return _load(GATE.read_text(), "repo_hygiene")


def _mutant(needle: str, replacement: str) -> types.ModuleType:
    source = GATE.read_text()
    assert source.count(needle) == 1, f"the mutation's line is gone or ambiguous: {needle!r}"
    return _load(source.replace(needle, replacement, 1), "repo_hygiene_mutant")


# ----------------------------------------------------------------------------------------------- the fixtures

def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True)


def make_repo(base: Path) -> Path:
    base.mkdir(parents=True, exist_ok=True)
    repo = base / "repo"
    repo.mkdir()
    _git(repo, "init", "-q")
    _git(repo, "config", "user.email", "t@example.invalid")
    _git(repo, "config", "user.name", "T")
    return repo


def commit(repo: Path) -> None:
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "x")


def _plant(base: Path, name: str, content: str) -> Path:
    repo = make_repo(base)
    (repo / name).write_text(content)
    commit(repo)
    return repo


def junk(base: Path) -> Path:
    return _plant(base, ".DS_Store", "finder droppings")


def large(base: Path) -> Path:
    repo = make_repo(base)
    (repo / "big.bin").write_bytes(b"x" * (_MAX + 1))
    commit(repo)
    return repo


def symlink(base: Path) -> Path:
    repo = make_repo(base)
    (repo / "brokenlink").symlink_to("missing-target")
    commit(repo)
    return repo


def nested_git(base: Path) -> Path:
    repo = make_repo(base)
    (repo / "ok.txt").write_text("hi")
    commit(repo)
    (repo / "sub").mkdir()
    (repo / "sub" / ".git").mkdir()
    return repo


def home(base: Path) -> Path:
    return _plant(base, "leak.txt", "at " + _HOME + "x\n")


def scratch(base: Path) -> Path:
    return _plant(base, "leak.txt", "out " + _SCRATCH + "/x\n")


def commandcode(base: Path) -> Path:
    return _plant(base, "leak.txt", "state " + _CC + "/x\n")


def personal_name(base: Path) -> Path:
    return _plant(base, "leak.txt", "the user is " + _UNAME + "\n")


def private_key(base: Path) -> Path:
    return _plant(base, "leak.txt", _PK + "\n")


def token(base: Path) -> Path:
    return _plant(base, "leak.txt", "tok " + _TOKEN + "\n")


def bad_json(base: Path) -> Path:
    return _plant(base, "bad.json", "{bad json")


def bad_yaml(base: Path) -> Path:
    pytest.importorskip("yaml")
    return _plant(base, "bad.yaml", "a: [unclosed\n")


def clean(base: Path) -> Path:
    return _plant(base, "ok.txt", "nothing to see here\n")


#: One planted repository per rule, and the rule name it must fire under the shipped gate.
FIXTURES: dict[str, str] = {
    "junk": "junk-file",
    "large": "large-file",
    "symlink": "broken-symlink",
    "nested-git": "nested-git",
    "home": "home-path",
    "scratch": "scratch-path",
    "commandcode": "commandcode",
    "personal-name": "personal-name",
    "private-key": "private-key",
    "token": "token",
    "bad-json": "bad-json",
    "bad-yaml": "bad-yaml",
}
_BUILDERS = {
    "junk": junk, "large": large, "symlink": symlink, "nested-git": nested_git, "home": home,
    "scratch": scratch, "commandcode": commandcode, "personal-name": personal_name,
    "private-key": private_key, "token": token, "bad-json": bad_json, "bad-yaml": bad_yaml,
}


def _findings(module, tree: Path) -> list[dict]:
    return module.audit(tree)["findings"]


def test_each_planted_check_fires(tmp_path):
    """One planted repository per rule: the shipped gate names the rule on it, and nothing else."""
    for name, rule in FIXTURES.items():
        tree = _BUILDERS[name](tmp_path / name)
        findings = _findings(_shipped(), tree)
        assert [f["rule"] for f in findings] == [rule], (name, findings)


def test_a_clean_repository_passes(tmp_path):
    assert _findings(_shipped(), clean(tmp_path / "clean")) == []


def test_every_fixture_has_a_builder():
    assert set(FIXTURES) == set(_BUILDERS)


# --------------------------------------------------------------------------------------------------- the rules

def test_the_junk_name_check_covers_each_forbidden_shape(tmp_path):
    repo = make_repo(tmp_path / "junk-shapes")
    (repo / ".env").write_text("x")
    (repo / ".env.production").write_text("x")
    (repo / "id_rsa").write_text("x")
    (repo / "m.class").write_text("x")
    (repo / "__pycache__").mkdir()
    (repo / "__pycache__" / "m.pyc").write_text("x")
    (repo / ".venv" / "bin").mkdir(parents=True)
    (repo / ".venv" / "bin" / "activate").write_text("x")
    (repo / ".env.example").write_text("x")
    commit(repo)
    findings = _findings(_shipped(), repo)
    assert sorted(f["path"] for f in findings) == [
        ".env", ".env.production", ".venv/bin/activate", "__pycache__/m.pyc", "id_rsa", "m.class"], findings
    assert all(f["rule"] == "junk-file" for f in findings)


# ------------------------------------------------------------------------------------------- the allow list

def test_the_allow_list_accepts_its_documented_exceptions(tmp_path):
    """A size exemption by path, and a whole-file leak exemption, leave the named findings unaccepted only."""
    repo = make_repo(tmp_path / "allowed")
    (repo / "big.bin").write_bytes(b"x" * (_MAX + 1))
    (repo / "leak.txt").write_text("at " + _HOME + "x\n")
    commit(repo)
    allow = {
        "max_size_bytes": _MAX,
        "large_files": {"big.bin": "a documented asset"},
        "allow": {"home-path": {"leak.txt": "a planted generic path"}},
    }
    module = _shipped()
    report = module.audit(repo, allow=allow)
    findings = report["findings"]
    assert [f["rule"] for f in findings] == ["large-file", "home-path"], findings
    assert [f for f in findings if not module.accepted(f, allow)] == []


def test_a_line_specific_allowance_accepts_one_line_and_not_the_other(tmp_path):
    repo = make_repo(tmp_path / "line-allow")
    (repo / "leak.txt").write_text("first\nat " + _HOME + "x\n")
    commit(repo)
    allow = {"allow": {"home-path": {"leak.txt:2": "the planted line only"}}}
    module = _shipped()
    findings = [f for f in module.audit(repo, allow=allow)["findings"] if f["rule"] == "home-path"]
    assert len(findings) == 1 and findings[0]["line"] == 2, findings
    # Move the planted path to line 1: the line-specific entry no longer names it, so it is reported.
    (repo / "leak.txt").write_text("at " + _HOME + "x\nsecond\n")
    commit(repo)
    moved = [f for f in module.audit(repo, allow=allow)["findings"] if f["rule"] == "home-path"]
    assert [f["line"] for f in moved] == [1], moved


def test_allow_list_acceptance_is_load_bearing(tmp_path):
    """Disabling the line that reads a whole-file exception makes an allowed finding a finding again."""
    repo = make_repo(tmp_path / "allow-flip")
    (repo / "leak.txt").write_text("at " + _HOME + "x\n")
    commit(repo)
    allow = {"allow": {"home-path": {"leak.txt": "a planted generic path"}}}
    shipped = _shipped()
    assert [f for f in shipped.audit(repo, allow=allow)["findings"] if not shipped.accepted(f, allow)] == []
    mutant = _mutant('if finding["path"] in entries:', "if False:")
    assert [f["rule"] for f in mutant.audit(repo, allow=allow)["findings"]
            if not mutant.accepted(f, allow)] == ["home-path"]


def test_the_allow_list_configures_the_personal_username_policy(tmp_path):
    """The owner's username is the default personal-data token; a configured policy replaces it."""
    repo = _plant(tmp_path / "policy", "leak.txt", "the user is " + _UNAME + "\n")
    module = _shipped()
    assert [f["rule"] for f in module.audit(repo)["findings"]] == ["personal-name"]
    findings = module.audit(repo, allow={"personal_usernames": ["someoneelse"]})["findings"]
    assert findings == []


# --------------------------------------------------------------------------------- the replay (Rule 12)

#: Rule 12's replay: the line that reports each rule, the same line with the report dropped, and the planted
#: repository it is reported on. Each row proves the shipped gate names the rule and that the one line is what
#: names it -- so a dropped check is a green gate, and the list of rules cannot rot into prose.
MUTATIONS = {
    "junk-name-not-read": (
        "reason = _junk_reason(rel)", "reason = None", "junk"),
    "size-not-compared": (
        'if mode != "120000" and size is not None and size > max_size:', "if False:", "large"),
    "symlink-not-checked": (
        'if mode == "120000" and path.is_symlink() and not path.exists():', "if False:", "symlink"),
    "nested-git-not-walked": (
        "findings += _nested_git(top)", "findings += []", "nested-git"),
    "home-path-not-matched": (
        '("home-path", _HOME),', '("home-path", re.compile(r"(?!)")),', "home"),
    "scratch-path-not-matched": (
        '("scratch-path", _SCRATCH),', '("scratch-path", re.compile(r"(?!)")),', "scratch"),
    "commandcode-not-matched": (
        '("commandcode", _COMMANDCODE),', '("commandcode", re.compile(r"(?!)")),', "commandcode"),
    "username-not-matched": (
        "if username in line:", "if False:", "personal-name"),
    "private-key-not-matched": (
        '("private-key", _PRIVATE_KEY),', '("private-key", re.compile(r"(?!)")),', "private-key"),
    "token-not-matched": (
        '("token", _TOKEN),', '("token", re.compile(r"(?!)")),', "token"),
    "json-not-parsed": (
        "err = _json_error(path, rel)", "err = None", "bad-json"),
    "yaml-not-parsed": (
        "err = _yaml_error(path, rel)", "err = None", "bad-yaml"),
}


@pytest.mark.parametrize("name", sorted(MUTATIONS))
def test_each_mutation_flips_the_verdict_it_names(name, tmp_path):
    """The line is load-bearing: the shipped gate names the rule, and with that line gone it does not."""
    needle, replacement, fixture = MUTATIONS[name]
    tree = _BUILDERS[fixture](tmp_path / name)
    rule = FIXTURES[fixture]
    assert [f["rule"] for f in _findings(_shipped(), tree)] == [rule], f"{fixture} is not reported"
    mutant = _mutant(needle, replacement)
    assert rule not in [f["rule"] for f in _findings(mutant, tree)], \
        f"{name}: with {needle!r} disabled, {fixture} still reports {rule}"


# ------------------------------------------------------------------------------------------- the real tree

def _run(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(GATE), *args], capture_output=True, text=True)


def test_the_default_run_over_this_repository_is_clean():
    r = _run("--root", str(ROOT))
    assert r.returncode == 0, r.stdout + r.stderr
    assert "clean" in r.stdout


def test_the_json_report_names_the_accepted_exceptions():
    r = _run("--root", str(ROOT), "--json")
    assert r.returncode == 0, r.stdout + r.stderr
    report = json.loads(r.stdout)
    assert report["unaccepted"] == []
    assert {f["rule"] for f in report["findings"]} == {"large-file", "home-path", "scratch-path",
                                                       "personal-name", "commandcode"}


def test_every_allow_entry_names_a_real_exception():
    """An allow entry that names nothing would be a hiding-place for an issue that does not exist."""
    shipped = _shipped()
    allow = shipped.load_allowlist(ALLOW)
    findings = shipped.audit(ROOT, allow=allow, allow_path=ALLOW)["findings"]
    accepted = [f for f in findings if shipped.accepted(f, allow)]
    for rule, entries in (allow.get("allow") or {}).items():
        for selector in entries:
            path = selector.partition(":")[0]
            assert any(f["rule"] == rule and f["path"] == path for f in accepted), (rule, selector)
    for path in (allow.get("large_files") or {}):
        assert any(f["rule"] == "large-file" and f["path"] == path for f in accepted), path


def test_the_exit_codes(tmp_path):
    assert _run("--root", str(ROOT)).returncode == 0
    assert _run("--root", str(_plant(tmp_path / "dirty", ".DS_Store", "x"))).returncode == 1
    not_a_repo = tmp_path / "not-a-repo"
    not_a_repo.mkdir()
    assert _run("--root", str(not_a_repo)).returncode == 2
    assert _run("--root", str(ROOT), "--allow", str(tmp_path / "missing.json")).returncode == 2
