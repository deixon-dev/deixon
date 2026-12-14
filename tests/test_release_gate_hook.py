"""The release gate as a `pre-push` hook: a v* tag is pushed only with a receipt every gate passed.

The hook is exercised by real pushes: a throwaway repository, a throwaway bare remote, and `git push` for real, so
the refs the hook reads are the ones git writes and not a string a test made up. The receipt is a real JSON file at
the path the hook was installed with, and its verifier is a fixture-sized stand-in that performs the one check this
file is about -- the digest over the input files -- plus the one the block must hand it: the repository it was told
to read (`--repo`, which is the pushing worktree's root).

`MUTATIONS` is the executable half of the break-verification rule: each row drops exactly one of the block's named
checks via ``pre_push_text(omit=...)`` and the test shows the behaviour that check exists for coming back. Every
refusal is attributed to the check that made it (``refused: ... [commit-compared] ...``), so a sentence only that
check's removal can remove -- a row satisfied by another check's removal is a row that tests nothing, and that was
exactly the defect two rows used to have.

`BLOCK_MUTATIONS` is the same replay for the behaviour that is not a named check: the refs handed back to the rest
of the hook (F1), the arguments that go with them, the `--repo` argument, and the wheel's digest taken from the file
the pusher names.
"""

import hashlib
import json
import os
import shutil
import subprocess
import sys

import pytest

from deixon_engine.guard import hook

ENV = {"PATH": "/usr/bin:/bin", "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
       "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t", "HOME": os.environ.get("HOME", "/tmp")}

WHEEL = "03d4a1b65c1e9dc50c85957a16f4b3b433b0a3a0ac731948ab353162a884ad8e"

# A stand-in for the release process's verifier: the digest over the input files the receipt names, and the
# repository it was given. Deliberately small, and a file of its own so the hook's argv can be asserted.
VERIFIER = '''#!/usr/bin/env python3
"""stand-in verifier: the digest over the receipt's inputs, and that --repo holds the commit it certifies."""
import hashlib, json, os, pathlib, subprocess, sys

args = sys.argv[1:]


def opt(name):
    return args[args.index(name) + 1] if name in args else None


receipt_path = pathlib.Path(args[0])
receipt = json.loads(receipt_path.read_text())
repo, tag = opt("--repo"), opt("--tag-commit")
if repo is None or tag is None:
    print("refused: older-than-inputs: the verifier was given no --repo or no --tag-commit")
    sys.exit(2)
if os.environ.get("DEIXON_PROBE"):
    with open(os.environ["DEIXON_PROBE"], "a") as fh:
        fh.write(repo + " " + tag + "\\n")
if subprocess.run(["git", "-C", repo, "cat-file", "-e", tag + "^{commit}"],
                  capture_output=True).returncode != 0:
    print("refused: older-than-inputs: " + tag + " cannot be read from " + repo)
    sys.exit(2)
inputs = receipt["inputs"]
h = hashlib.sha256()
h.update(b"gap-ledger\\0")
h.update((receipt_path.parent / inputs["ledger"]["path"]).read_bytes())
h.update(b"\\0release-matrix\\0")
h.update((receipt_path.parent / inputs["matrix"]["path"]).read_bytes())
if h.hexdigest() != receipt["digest"]:
    print("refused: digest-mismatch: the ledger and matrix bytes now on disk hash to " + h.hexdigest())
    sys.exit(2)
print("pass: stand-in verifier, digest " + h.hexdigest())
'''


def _git(repo, *args, env=None):
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True,
                          env={**ENV, **(env or {})})


def _repo(tmp) -> str:
    tmp.mkdir(parents=True, exist_ok=True)
    repo = tmp / "product"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    (repo / "README.md").write_text("a product\n")
    _git(repo, "add", "-A")
    assert _git(repo, "commit", "-qm", "first").returncode == 0
    return str(repo)


def _bare(tmp) -> str:
    bare = tmp / "remote.git"
    bare.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-q", "--bare", str(bare)], check=True, capture_output=True, env=ENV)
    return str(bare)


def _digest(ledger: bytes, matrix: bytes) -> str:
    h = hashlib.sha256()
    h.update(b"gap-ledger\0")
    h.update(ledger)
    h.update(b"\0release-matrix\0")
    h.update(matrix)
    return h.hexdigest()


def _evals(tmp, commit: str, *, receipt_commit: str | None = None, receipt_wheel: str = WHEEL,
           receipt_digest: str | None = None) -> str:
    """A throwaway release tree: a verifier, a ledger, a matrix, and a receipt about `commit`.

    The receipt records its inputs as paths relative to itself, which is what the producer writes: a receipt is
    attached to a public release, so it carries no absolute path of the machine that made it.
    """
    evals = tmp / "evals"
    (evals / "release").mkdir(parents=True)
    (evals / "release" / "verify_receipt.py").write_text(VERIFIER)
    (evals / "release" / "gap-ledger.yaml").write_text("# the ledger\nrows: []\n")
    (evals / "release" / "0.7.0-test-matrix.yaml").write_text("# the matrix\nrelease: '0.7.0'\n")
    ledger = (evals / "release" / "gap-ledger.yaml").read_bytes()
    matrix = (evals / "release" / "0.7.0-test-matrix.yaml").read_bytes()
    receipt = {
        "receipt": "deixon release receipt",
        "format": 1,
        "candidate": {"engine_git": receipt_commit or commit, "wheel_sha256": receipt_wheel},
        "gates": [{"name": name, "exit": 0, "summary": "pass: %s" % name}
                  for name in ("adequacy", "matrix", "gap-ledger", "battery")],
        "inputs": {
            "ledger": {"path": "release/gap-ledger.yaml", "sha256": hashlib.sha256(ledger).hexdigest()},
            "matrix": {"path": "release/0.7.0-test-matrix.yaml", "sha256": hashlib.sha256(matrix).hexdigest()},
        },
        "digest": receipt_digest or _digest(ledger, matrix),
        "signature": {"reviewer": "evaluator-9f2c", "role": "reviewer", "independent": True, "date": "2026-12-13"},
        "written_at": "2026-12-13T12:00:00+00:00",
    }
    (evals / "RELEASE-OK.json").write_text(json.dumps(receipt, indent=1))
    return str(evals)


def _install(repo, evals, omit=(), rest="", edit=None):
    """Install the gate with `omit` checks dropped -- what the replay drives over -- and `rest` under it."""
    block = hook.pre_push_text(
        python=sys.executable,
        receipt=str(os.path.join(evals, "RELEASE-OK.json")),
        verifier=str(os.path.join(evals, "release", "verify_receipt.py")),
        receipt_command="run-release-gates",
        rest=rest,
        omit=tuple(omit),
    )
    if edit is not None:
        old, new = edit
        assert old in block, f"the block no longer holds the line this row mutates: {old!r}"
        block = block.replace(old, new, 1)
    path = hook.hook_path(repo, "pre-push")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(hook._compose(rest, block))
    path.chmod(0o755)
    return path


def _tag(repo, name="v0.7.0", annotated=False) -> None:
    args = ["tag", "-a", name, "-m", "release " + name] if annotated else ["tag", name]
    assert _git(repo, *args).returncode == 0


def _push(repo, bare, refspec, env=None, extra=()):
    return subprocess.run(["git", "-C", str(repo), "push", str(bare), refspec, *extra], capture_output=True,
                          text=True, env={**ENV, "DEIXON_RELEASE_WHEEL_SHA256": WHEEL, **(env or {})})


def _refused(result) -> bool:
    return result.returncode != 0 and "refused" in (result.stderr or "")


# --------------------------------------------------------------------------------------- the scenarios
#
# One scenario per behaviour the hook owns: `(tmp, omit)` -> the push's result. The replay needs them as functions
# so a mutation can be measured on exactly the fixture the covering test uses.


def _push_tag_without_receipt(tmp, omit=(), edit=None):
    repo = _repo(tmp)
    evals = _evals(tmp, _git(repo, "rev-parse", "HEAD").stdout.strip())
    os.unlink(os.path.join(evals, "RELEASE-OK.json"))
    _install(repo, evals, omit, edit=edit)
    _tag(repo)
    return _push(repo, _bare(tmp), "refs/tags/v0.7.0")


def _push_tag_without_a_verifier(tmp, omit=(), edit=None):
    repo = _repo(tmp)
    evals = _evals(tmp, _git(repo, "rev-parse", "HEAD").stdout.strip())
    os.unlink(os.path.join(evals, "release", "verify_receipt.py"))
    _install(repo, evals, omit, edit=edit)
    _tag(repo)
    return _push(repo, _bare(tmp), "refs/tags/v0.7.0")


def _push_tag_without_a_wheel_digest(tmp, omit=(), edit=None):
    repo = _repo(tmp)
    evals = _evals(tmp, _git(repo, "rev-parse", "HEAD").stdout.strip())
    _install(repo, evals, omit, edit=edit)
    _tag(repo)
    return _push(repo, _bare(tmp), "refs/tags/v0.7.0", {"DEIXON_RELEASE_WHEEL_SHA256": ""})


def _push_tag_for_another_commit(tmp, omit=(), edit=None):
    repo = _repo(tmp)
    head = _git(repo, "rev-parse", "HEAD").stdout.strip()
    _git(repo, "commit", "-q", "--allow-empty", "-m", "the candidate is the earlier commit")
    evals = _evals(tmp, head, receipt_commit="f" * 40)
    _install(repo, evals, omit, edit=edit)
    _tag(repo)
    return _push(repo, _bare(tmp), "refs/tags/v0.7.0")


def _push_tag_for_another_wheel(tmp, omit=(), edit=None):
    repo = _repo(tmp)
    evals = _evals(tmp, _git(repo, "rev-parse", "HEAD").stdout.strip(), receipt_wheel="a" * 64)
    _install(repo, evals, omit, edit=edit)
    _tag(repo)
    return _push(repo, _bare(tmp), "refs/tags/v0.7.0")


def _push_tag_whose_digest_moved(tmp, omit=(), edit=None):
    repo = _repo(tmp)
    evals = _evals(tmp, _git(repo, "rev-parse", "HEAD").stdout.strip())
    ledger = os.path.join(evals, "release", "gap-ledger.yaml")
    receipt = json.loads(open(os.path.join(evals, "RELEASE-OK.json")).read())
    # the receipt certifies the ledger as it was; the ledger on disk is a byte longer (the digest was taken before)
    receipt["digest"] = _digest(open(ledger, "rb").read(),
                               open(os.path.join(evals, "release", "0.7.0-test-matrix.yaml"), "rb").read())
    open(os.path.join(evals, "RELEASE-OK.json"), "w").write(json.dumps(receipt, indent=1))
    open(ledger, "ab").write(b"\n")
    _install(repo, evals, omit, edit=edit)
    _tag(repo)
    return _push(repo, _bare(tmp), "refs/tags/v0.7.0")


def _push_branch(tmp, omit=(), edit=None):
    repo = _repo(tmp)
    evals = _evals(tmp, _git(repo, "rev-parse", "HEAD").stdout.strip())
    os.unlink(os.path.join(evals, "RELEASE-OK.json"))
    _install(repo, evals, omit, edit=edit)
    return _push(repo, _bare(tmp), "HEAD:refs/heads/main")


def _push_a_corrupt_receipt(tmp, omit=(), edit=None):
    repo = _repo(tmp)
    evals = _evals(tmp, _git(repo, "rev-parse", "HEAD").stdout.strip())
    open(os.path.join(evals, "RELEASE-OK.json"), "w").write("{not json at all")
    _install(repo, evals, omit, edit=edit)
    _tag(repo)
    return _push(repo, _bare(tmp), "refs/tags/v0.7.0")


def _push_a_tag_deletion(tmp, omit=(), edit=None):
    repo = _repo(tmp)
    evals = _evals(tmp, _git(repo, "rev-parse", "HEAD").stdout.strip())
    os.unlink(os.path.join(evals, "RELEASE-OK.json"))
    bare = _bare(tmp)
    _tag(repo)
    assert subprocess.run(["git", "-C", repo, "push", bare, "refs/tags/v0.7.0"], capture_output=True,
                          env=ENV).returncode == 0
    _install(repo, evals, omit, edit=edit)
    return _push(repo, bare, ":refs/tags/v0.7.0")


def _push_a_good_tag(tmp, omit=(), edit=None):
    repo = _repo(tmp)
    evals = _evals(tmp, _git(repo, "rev-parse", "HEAD").stdout.strip())
    _install(repo, evals, omit, edit=edit)
    _tag(repo)
    return _push(repo, _bare(tmp), "refs/tags/v0.7.0")


def _push_an_annotated_tag(tmp, omit=(), edit=None):
    repo = _repo(tmp)
    evals = _evals(tmp, _git(repo, "rev-parse", "HEAD").stdout.strip())
    _install(repo, evals, omit, edit=edit)
    _tag(repo, annotated=True)
    return _push(repo, _bare(tmp), "refs/tags/v0.7.0")


def _push_an_annotated_tag_without_a_receipt(tmp, omit=(), edit=None):
    repo = _repo(tmp)
    evals = _evals(tmp, "0" * 40)
    _install(repo, evals, omit, edit=edit)
    _tag(repo, annotated=True)
    return _push(repo, _bare(tmp), "refs/tags/v0.7.0")


#: The replay for the block's named checks: one row per check. ``says`` is the attribution only that check's
#: refusal carries -- the brackets hold the check's own name -- so the row cannot be satisfied by another removal.
MUTATIONS = {
    "only-tags": {"scenario": _push_branch, "covers": "test_a_branch_push_is_unaffected",
                  "refused": False, "says": None},
    "not-a-deletion": {"scenario": _push_a_tag_deletion, "covers": "test_a_tag_deletion_is_not_held_to_a_receipt",
                       "refused": False, "says": None},
    "receipt-present": {"scenario": _push_tag_without_receipt, "covers": "test_a_tag_without_a_receipt_is_refused",
                        "refused": True, "says": "[receipt-present]"},
    "verifier-reachable": {"scenario": _push_tag_without_a_verifier,
                           "covers": "test_a_tag_is_refused_when_the_verifier_is_not_reachable",
                           "refused": True, "says": "[verifier-reachable]"},
    "wheel-known": {"scenario": _push_tag_without_a_wheel_digest,
                    "covers": "test_a_tag_is_refused_when_no_wheel_digest_is_known",
                    "refused": True, "says": "[wheel-known]"},
    "receipt-readable": {"scenario": _push_a_corrupt_receipt,
                         "covers": "test_a_receipt_that_cannot_be_read_is_refused",
                         "refused": True, "says": "[receipt-readable]"},
    "commit-compared": {"scenario": _push_tag_for_another_commit,
                        "covers": "test_a_receipt_for_another_commit_is_refused",
                        "refused": True, "says": "[commit-compared]"},
    "wheel-compared": {"scenario": _push_tag_for_another_wheel,
                       "covers": "test_a_receipt_for_another_wheel_is_refused",
                       "refused": True, "says": "[wheel-compared]"},
    "receipt-verifies": {"scenario": _push_tag_whose_digest_moved,
                         "covers": "test_a_receipt_whose_digest_no_longer_matches_is_refused",
                         "refused": True, "says": "[receipt-verifies]"},
}

#: The same replay for the block's behaviour that is not a named check. ``edit`` is an exact substitution on the
#: block text, so a block that moved under the row is a failing test rather than a silent no-op; each scenario
#: returns True when the behaviour holds, and the mutated block must turn it False.
BLOCK_MUTATIONS = {
    "refs-handed-back-to-the-rest-of-the-hook": {
        "covers": "test_a_foreign_pre_push_hook_keeps_its_stdin",
        "scenario": lambda tmp, edit=None: _foreign_hook_saw_the_refs(tmp, edit),
        "edit": ("printf '%s\\n' \"$push_lines\" | ", ""),
    },
    "the-hooks-own-arguments": {
        "covers": "test_a_foreign_pre_push_hook_keeps_its_arguments",
        "scenario": lambda tmp, edit=None: _foreign_hook_saw_its_arguments(tmp, edit),
        "edit": ('"$0" "$@"', '"$0"'),
    },
    "the-verifier-is-given-the-pushing-repository": {
        "covers": "test_the_verifier_is_given_the_pushing_repository",
        "scenario": lambda tmp, edit=None: _verifier_got_the_pushing_repo(tmp, edit),
        "edit": ('--repo "$repo_root" ', ""),
    },
    "the-wheel-digest-is-taken-from-the-file": {
        "covers": "test_the_wheel_digest_is_taken_from_the_file_the_pusher_names",
        "scenario": lambda tmp, edit=None: _wheel_file_hashing(tmp, edit),
        "edit": ('wheel_sha=$("$python" -c \'import hashlib,sys; print(hashlib.sha256(open(sys.argv[1],"rb")'
                 '.read()).hexdigest())\' \\\n    "$DEIXON_RELEASE_WHEEL" 2>/dev/null)', "wheel_sha=bogus"),
    },
}

FOREIGN = """#!/bin/sh
# somebody else's pre-push: it reads every ref line exactly once, the way git hands them over
cat > "$DEIXON_FOREIGN_SEEN"
exit "${DEIXON_FOREIGN_STATUS:-0}"
"""

#: A foreign hook that records its arguments as well as its stdin: git calls a hook as
#: `<hook> <remote-name> <remote-location>`, so a replay that drops them hands the hook an empty `$1` and `$2`.
ARGS = """#!/bin/sh
# somebody else's pre-push: what git passed it, and what it reads from stdin
{ printf 'args=%s' "$#"; for arg in "$@"; do printf ' [%s]' "$arg"; done; printf '\\n'; } \\
  > "$DEIXON_FOREIGN_ARGS"
wc -l < /dev/stdin >> "$DEIXON_FOREIGN_ARGS"
"""

#: The repository's own push check, in its own shape: every ref line into one variable, then a loop over the lines.
#: It treats no lines as no errors, so a replay that starves it turns it off without a word.
OWN_SHAPE = """#!/bin/sh
PUSH_LINES=$(cat)
printf '%s\\n' "$PUSH_LINES" | while read -r local_ref local_sha remote_ref remote_sha; do
  [ -n "$remote_ref" ] && printf '%s\\n' "$remote_ref" >> "$DEIXON_FOREIGN_SEEN"
done
exit 0
"""

#: A foreign hook written for bash and using a bash feature (an array literal) that a `/bin/dash` `sh` refuses at
#: parse time: `Syntax error: "(" unexpected`.
BASH_HOOK = """#!{bash}
lines=()
while IFS= read -r line; do lines[${{#lines[@]}}]="$line"; done
refs=("${{lines[@]}}")
printf '%s\\n' "${{#refs[@]}}" > "$DEIXON_FOREIGN_SEEN"
printf '%s\\n' "${{refs[@]}}" >> "$DEIXON_FOREIGN_SEEN"
"""

#: A foreign hook written in another language. The shebang is the machine's own python, so the row measures the rule
#: rather than whether `/usr/bin/env python3` happens to resolve.
PYTHON_HOOK = '''#!{python}
"""somebody else's pre-push, in python: the class the shell block used to break."""
import os
import sys
seen = os.environ.get("DEIXON_FOREIGN_SEEN")
if seen:
    with open(seen, "w") as fh:
        fh.write("%d\\n" % (len(sys.argv) - 1))
'''


def _install_foreign(tmp, body: str) -> tuple[str, str, Path]:
    """A repo and a release tree with `body` as the foreign `pre-push`, the gate installed over it."""
    repo = _repo(tmp)
    evals = _evals(tmp, _git(repo, "rev-parse", "HEAD").stdout.strip())
    path = hook.hook_path(repo, "pre-push")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body)
    path.chmod(0o755)
    return repo, evals, path


def _push_with_foreign_hook(tmp, edit=None, status="0", body=None):
    repo, evals, path = _install_foreign(tmp, body if body is not None else FOREIGN)
    hook.install_pre_push(repo, python=sys.executable, verifier=os.path.join(evals, "release", "verify_receipt.py"),
                          receipt=os.path.join(evals, "RELEASE-OK.json"), receipt_command="run-release-gates")
    if edit is not None:
        text = path.read_text()
        old, new = edit
        assert old in text, f"the installed hook no longer holds the line this row mutates: {old!r}"
        path.write_text(text.replace(old, new, 1))
    _tag(repo)
    return _push(repo, _bare(tmp), "refs/tags/v0.7.0",
                 {"DEIXON_FOREIGN_SEEN": str(tmp / "seen.txt"), "DEIXON_FOREIGN_ARGS": str(tmp / "args.txt"),
                  "DEIXON_FOREIGN_STATUS": status})


def _foreign_hook_saw_the_refs(tmp, edit=None) -> bool:
    result = _push_with_foreign_hook(tmp, edit)
    seen = tmp / "seen.txt"
    if not seen.exists():
        return False
    lines = [line for line in seen.read_text().splitlines() if line.strip()]
    return result.returncode == 0 and len(lines) == 1 and lines[0].split()[2] == "refs/tags/v0.7.0"


def _foreign_hook_saw_its_arguments(tmp, edit=None) -> bool:
    """The hook underneath is called as git calls a hook: its own `$#` and arguments, and the refs on stdin."""
    result = _push_with_foreign_hook(tmp, edit, body=ARGS)
    recorded = tmp / "args.txt"
    if not recorded.exists():
        return False
    argv, _, stdin_lines = recorded.read_text().partition("\n")
    return (result.returncode == 0 and argv.startswith("args=2 [")
            and str(tmp / "remote.git") in argv and stdin_lines.strip() == "1")


def _verifier_got_the_pushing_repo(tmp, edit=None) -> bool:
    """A good tag pushes, and the verifier was told the pushing worktree's root -- not the environment's."""
    repo = _repo(tmp)
    other = _repo(tmp / "elsewhere")
    evals = _evals(tmp, _git(repo, "rev-parse", "HEAD").stdout.strip())
    _install(repo, evals, edit=edit)
    probe = tmp / "probe.txt"
    _tag(repo)
    result = _push(repo, _bare(tmp), "refs/tags/v0.7.0",
                   {"DEIXON_PROBE": str(probe), "DEIXON_TOOL_REPO": other})
    seen = probe.read_text().split() if probe.exists() else []
    return result.returncode == 0 and seen and os.path.realpath(seen[0]) == os.path.realpath(repo)


def _wheel_file_hashing(tmp, edit=None) -> bool:
    """`DEIXON_RELEASE_WHEEL` is hashed: the file whose bytes are the receipt's wheel pushes, and only that file."""
    repo = _repo(tmp)
    evals = _evals(tmp, _git(repo, "rev-parse", "HEAD").stdout.strip())
    _install(repo, evals, edit=edit)
    _tag(repo)
    right = tmp / "right.whl"
    right.write_bytes(b"the wheel this receipt certifies")
    _wash(repo, evals, right)               # not needed for the digest, just for a stable fixture
    receipt = json.loads(open(os.path.join(evals, "RELEASE-OK.json")).read())
    receipt["candidate"]["wheel_sha256"] = hashlib.sha256(right.read_bytes()).hexdigest()
    open(os.path.join(evals, "RELEASE-OK.json"), "w").write(json.dumps(receipt, indent=1))
    result = _push(repo, _bare(tmp), "refs/tags/v0.7.0",
                   {"DEIXON_RELEASE_WHEEL_SHA256": "", "DEIXON_RELEASE_WHEEL": str(right)})
    return result.returncode == 0


def _wash(repo, evals, wheel) -> None:
    """Nothing: keeps the fixture readable where a step of its own would be noise."""


def _output(result) -> str:
    return (result.stdout or "") + (result.stderr or "")


# --------------------------------------------------------------------------------------- the tests


def test_install_pre_push_writes_its_own_block_and_is_idempotent(tmp_path):
    repo = _repo(tmp_path)
    evals = _evals(tmp_path, _git(repo, "rev-parse", "HEAD").stdout.strip())
    verifier = os.path.join(evals, "release", "verify_receipt.py")
    path = hook.install_pre_push(repo, python=sys.executable, verifier=verifier)
    text = path.read_text()
    assert text.startswith("#!/bin/sh\n") and text.count(hook.PRE_PUSH_MARKER) == 1
    assert text.rstrip().endswith(hook.PRE_PUSH_END) and os.access(path, os.X_OK)
    assert hook.install_pre_push(repo, python=sys.executable, verifier=verifier).read_text() == text


def test_install_pre_push_refuses_when_no_verifier_is_configured(tmp_path, monkeypatch):
    """No path is guessed: the install names the program that checks the receipt, or it does not happen."""
    repo = _repo(tmp_path)
    monkeypatch.delenv("DEIXON_VERIFIER", raising=False)
    with pytest.raises(hook.HookRefused, match="--verifier"):
        hook.install_pre_push(repo, python=sys.executable)
    assert not hook.hook_path(repo, "pre-push").exists()


def test_a_foreign_pre_push_hook_keeps_its_bytes_and_strip_guard_leaves_them(tmp_path):
    repo = _repo(tmp_path)
    evals = _evals(tmp_path, _git(repo, "rev-parse", "HEAD").stdout.strip())
    path = hook.hook_path(repo, "pre-push")
    path.parent.mkdir(parents=True, exist_ok=True)
    foreign = "#!/bin/sh\n# somebody else's pre-push\nexit 0\n"
    path.write_text(foreign)
    hook.install_pre_push(repo, python=sys.executable, evals=evals,
                          verifier=os.path.join(evals, "release", "verify_receipt.py"))
    installed = path.read_text()
    assert foreign.splitlines()[1] in installed and hook.PRE_PUSH_MARKER in installed
    assert hook.strip_guard(installed) == foreign
    assert hook.uninstall_pre_push(repo) is True
    assert path.read_text() == foreign


def test_a_foreign_pre_push_hook_keeps_its_stdin(tmp_path):
    """F1: the block reads the refs once and hands the same lines back, so the hook under it still sees them.

    A `pre-push` that reads `cat` and reports what it got is the shape of the repository's own push check, which
    treats no lines as no errors: starving it turns the check off without a word.
    """
    result = _push_with_foreign_hook(tmp_path)
    seen = (tmp_path / "seen.txt").read_text().splitlines()
    assert result.returncode == 0, _output(result)
    assert len(seen) == 1 and seen[0].split()[2] == "refs/tags/v0.7.0", seen


def test_a_foreign_pre_push_hook_still_decides_the_push(tmp_path):
    """And its exit status is the push's: the rest of the hook is not run for show."""
    result = _push_with_foreign_hook(tmp_path / "refusing", status="7")
    assert result.returncode != 0 and "refused" not in _output(result), _output(result)
    assert (tmp_path / "refusing" / "seen.txt").exists()


def test_a_foreign_pre_push_hook_keeps_its_arguments(tmp_path):
    """The replay hands the hook the arguments git gave it -- `$#`, the remote's name and its location.

    git calls `pre-push <remote-name> <remote-location>`; a replay that ran the hook's body with `sh -c "$rest"`
    and nothing else handed it an empty `$1`, `$2` and a `$#` of 0, so every hook that reads its arguments saw a
    push it did not recognise.
    """
    assert _foreign_hook_saw_its_arguments(tmp_path) is True
    recorded = (tmp_path / "args.txt").read_text().splitlines()[0]
    assert recorded.startswith("args=2 ") and str(tmp_path / "remote.git") in recorded, recorded


def test_the_repositorys_own_push_check_shape_still_sees_its_refs(tmp_path):
    """The shape the repository's own hook has -- `PUSH_LINES=$(cat)` then a loop over the lines -- and both lines.

    This is the shape F1 was about: it treats no lines as no errors, so an install that starved it turned the
    check off silently. A tag and a branch pushed in one command are two ref lines, and it must see both.
    """
    repo, evals, path = _install_foreign(tmp_path, OWN_SHAPE)
    hook.install_pre_push(repo, python=sys.executable, evals=evals,
                          verifier=os.path.join(evals, "release", "verify_receipt.py"))
    _tag(repo)
    seen = tmp_path / "seen.txt"
    result = _push(repo, _bare(tmp_path), "refs/tags/v0.7.0", {"DEIXON_FOREIGN_SEEN": str(seen)})
    assert result.returncode == 0, _output(result)
    assert seen.read_text().splitlines() == ["refs/tags/v0.7.0"], seen.read_text()
    both = tmp_path / "both.txt"
    result = _push(repo, _bare(tmp_path / "second"), "refs/tags/v0.7.0", {"DEIXON_FOREIGN_SEEN": str(both)},
                   extra=("refs/heads/main",))
    assert result.returncode == 0, _output(result)
    assert both.read_text().splitlines() == ["refs/tags/v0.7.0", "refs/heads/main"], both.read_text()


def test_a_hook_written_in_another_language_is_refused_at_install(tmp_path):
    """A `#!` line that is not a POSIX shell is refused before anything is written, and says which it is.

    Composing the block under `#!/usr/bin/env python3` is a `SyntaxError` at its first line on every push: not a
    tag refused, every push stopped, and the hook that was already there broken. So the install fails closed and
    the foreign hook is left exactly as it was -- which is what the push below measures: it still runs, and it
    still works.
    """
    shebang = "#!" + sys.executable
    repo, evals, path = _install_foreign(tmp_path, PYTHON_HOOK.format(python=sys.executable, args=""))
    before = path.read_text()
    with pytest.raises(hook.HookRefused) as refused:
        hook.install_pre_push(repo, python=sys.executable, evals=evals,
                              verifier=os.path.join(evals, "release", "verify_receipt.py"))
    message = str(refused.value)
    assert "pre-push" in message and shebang in message, message
    assert "POSIX shell" in message and "Nothing was written" in message, message
    assert path.read_text() == before and hook.PRE_PUSH_MARKER not in before
    seen = tmp_path / "seen.txt"
    _tag(repo)
    result = _push(repo, _bare(tmp_path), "refs/tags/v0.7.0", {"DEIXON_FOREIGN_SEEN": str(seen)})
    assert result.returncode == 0, _output(result)
    assert seen.exists(), "the foreign hook stopped running, which is the failure the refusal exists to avoid"


def test_a_bash_hook_is_replayed_by_bash(tmp_path):
    """A `#!/bin/bash` hook using arrays runs under bash, not under whatever `/bin/sh` this machine has.

    On a machine whose `/bin/sh` is dash, `refs=("${lines[@]}")` is `Syntax error: "(" unexpected`, so the hook
    under the gate would fail every push. The replay therefore runs the rest under the interpreter its own shebang
    names -- the reason a shebang is read at all.
    """
    bash = shutil.which("bash")
    if bash is None:
        pytest.skip("no bash on this machine: the row would measure the fixture, not the replay")
    repo, evals, path = _install_foreign(tmp_path, BASH_HOOK.format(bash=bash))
    hook.install_pre_push(repo, python=sys.executable, evals=evals,
                          verifier=os.path.join(evals, "release", "verify_receipt.py"))
    assert ' -c "$rest"' in path.read_text() and bash.split("/")[-1] in path.read_text()
    _tag(repo)
    seen = tmp_path / "seen.txt"
    result = _push(repo, _bare(tmp_path), "refs/tags/v0.7.0", {"DEIXON_FOREIGN_SEEN": str(seen)})
    assert result.returncode == 0, _output(result)
    lines = seen.read_text().splitlines()
    assert lines[0] == "1" and lines[1].split()[2] == "refs/tags/v0.7.0", lines


def test_shebang_shell_reads_the_interpreter_a_hook_asks_for():
    """The three spellings a shell hook uses, and the two that are not a shell at all."""
    assert hook.shebang_shell("#!/bin/sh\n") == "/bin/sh"
    assert hook.shebang_shell("#!/bin/bash -eu\n") == "/bin/bash"
    assert hook.shebang_shell("#!/usr/bin/env bash\n") == "bash"
    assert hook.shebang_shell("#!/usr/bin/env -S bash -eu\n") == "bash"
    assert hook.shebang_shell("#!/usr/bin/env python3\n") is None
    assert hook.shebang_shell("#!/usr/bin/perl\n") is None
    assert hook.shebang_shell("PUSH_LINES=$(cat)\n") is None


def test_a_release_gate_cannot_be_installed_over_a_hook_holding_its_heredoc_marker(tmp_path):
    repo = _repo(tmp_path)
    evals = _evals(tmp_path, _git(repo, "rev-parse", "HEAD").stdout.strip())
    path = hook.hook_path(repo, "pre-push")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/sh\necho " + hook.REST_HEREDOC + "\n")
    with pytest.raises(hook.HookRefused, match="heredoc marker"):
        hook.install_pre_push(repo, python=sys.executable, evals=evals,
                              verifier=os.path.join(evals, "release", "verify_receipt.py"))


def test_the_block_refuses_a_foreign_hook_holding_one_of_its_heredoc_markers():
    """Each refusing function is exercised on its own, not only through the installer (Rule 2)."""
    with pytest.raises(hook.HookRefused, match="heredoc marker"):
        hook.pre_push_text(python=sys.executable, receipt="/r/RELEASE-OK.json", verifier="/r/verify.py",
                           rest="echo " + hook.LINES_HEREDOC + "\n")


def test_the_defaults_refuse_when_no_verifier_is_configured(tmp_path, monkeypatch):
    monkeypatch.delenv("DEIXON_VERIFIER", raising=False)
    with pytest.raises(hook.HookRefused, match="--verifier"):
        hook.release_gate_defaults(str(tmp_path), None, None, None)


def test_uninstall_removes_the_file_only_when_nothing_else_is_left(tmp_path):
    repo = _repo(tmp_path)
    evals = _evals(tmp_path, _git(repo, "rev-parse", "HEAD").stdout.strip())
    path = hook.install_pre_push(repo, python=sys.executable, evals=evals,
                                 verifier=os.path.join(evals, "release", "verify_receipt.py"))
    assert hook.uninstall_pre_push(repo) is True and not path.exists()
    assert hook.uninstall_pre_push(repo) is False


def test_a_marker_without_its_end_marker_is_left_alone(tmp_path):
    repo = _repo(tmp_path)
    path = hook.hook_path(repo, "pre-push")
    path.parent.mkdir(parents=True, exist_ok=True)
    damaged = "#!/bin/sh\n" + hook.PRE_PUSH_MARKER + ": a hand-edited copy\n"
    path.write_text(damaged)
    with pytest.raises(hook.HookRefused, match="no `.*` under it"):
        hook.strip_guard(path.read_text())


def test_a_good_tag_is_pushed(tmp_path):
    assert _refused(_push_a_good_tag(tmp_path)) is False


def test_an_annotated_tag_is_checked_by_the_commit_it_points_at(tmp_path):
    """An annotated tag is a tag object; the receipt certifies a commit, so the hook peels first."""
    result = _push_an_annotated_tag(tmp_path)
    assert result.returncode == 0, _output(result)
    assert _refused(_push_an_annotated_tag_without_a_receipt(tmp_path / "unreceipted"))


def test_a_tag_without_a_receipt_is_refused(tmp_path):
    result = _push_tag_without_receipt(tmp_path)
    assert _refused(result), result.stderr
    assert "no release receipt at" in result.stderr and "RELEASE-OK.json" in result.stderr
    # one message, and it names the receipt's path and the command the release process documents -- not a
    # private path this reader does not have
    assert "run-release-gates" in result.stderr
    assert "a branch push is unaffected" in result.stderr
    assert "evaluation repository" not in result.stderr and "governance" not in result.stderr


def test_the_block_bakes_in_no_private_path():
    """The block is public text: the receipt's path and the command come from the install, never from a default."""
    block = hook.pre_push_text(python=sys.executable, receipt="/r/RELEASE-OK.json", verifier="/r/verify_receipt.py")
    assert "deixon-evals" not in block and "~/" + "projects" not in block
    assert "decisions" + "/" not in block and "governance " + "main" not in block
    assert "/r/RELEASE-OK.json" in block and "/r/verify_receipt.py" in block


def test_a_tag_is_refused_when_the_verifier_is_not_reachable(tmp_path):
    result = _push_tag_without_a_verifier(tmp_path)
    assert _refused(result) and "no verifier at" in result.stderr


def test_a_tag_is_refused_when_no_wheel_digest_is_known(tmp_path):
    result = _push_tag_without_a_wheel_digest(tmp_path)
    assert _refused(result) and "no wheel digest is known" in result.stderr


def test_a_receipt_for_another_commit_is_refused(tmp_path):
    result = _push_tag_for_another_commit(tmp_path)
    assert _refused(result) and "certifies commit" in result.stderr


def test_a_receipt_for_another_wheel_is_refused(tmp_path):
    result = _push_tag_for_another_wheel(tmp_path)
    assert _refused(result) and "certifies wheel" in result.stderr


def test_a_receipt_whose_digest_no_longer_matches_is_refused(tmp_path):
    result = _push_tag_whose_digest_moved(tmp_path)
    assert _refused(result) and "does not verify" in result.stderr
    assert "digest-mismatch" in _output(result), _output(result)


def test_a_branch_push_is_unaffected(tmp_path):
    result = _push_branch(tmp_path)
    assert result.returncode == 0 and "refused" not in _output(result), _output(result)


def test_a_tag_deletion_is_not_held_to_a_receipt(tmp_path):
    result = _push_a_tag_deletion(tmp_path)
    assert result.returncode == 0 and "refused" not in _output(result), _output(result)


def test_a_receipt_that_cannot_be_read_is_refused(tmp_path):
    result = _push_a_corrupt_receipt(tmp_path)
    assert _refused(result) and "cannot be read" in _output(result)


def test_the_verifier_is_given_the_pushing_repository(tmp_path):
    """The receipt is judged against the tree being released, not against whatever the environment names."""
    assert _verifier_got_the_pushing_repo(tmp_path) is True


def test_the_wheel_digest_is_taken_from_the_file_the_pusher_names(tmp_path):
    """`DEIXON_RELEASE_WHEEL` is hashed, and the receipt must certify those bytes."""
    assert _wheel_file_hashing(tmp_path) is True
    repo = _repo(tmp_path / "other")
    evals = _evals(tmp_path / "other", _git(repo, "rev-parse", "HEAD").stdout.strip())
    _install(repo, evals)
    _tag(repo)
    wrong = tmp_path / "other" / "wrong.whl"
    wrong.write_bytes(b"not the wheel the receipt certifies")
    result = _push(repo, _bare(tmp_path / "other"), "refs/tags/v0.7.0",
                   {"DEIXON_RELEASE_WHEEL_SHA256": "", "DEIXON_RELEASE_WHEEL": str(wrong)})
    assert _refused(result) and "certifies wheel" in result.stderr


@pytest.mark.parametrize("name", sorted(MUTATIONS))
def test_every_mutation_bites(name, tmp_path):
    """The check is dropped and the difference is observed -- a different refusal, or none at all.

    Dropping a check does not always let the tag through: another check downstream refuses instead, which is the
    hook working as a set of independent refusals. What a mutation must change is what the pusher is told, so the
    row is measured on the attribution only its own refusal carries, and on the refusal itself for the two checks
    that are the only thing between a branch (or a tag deletion) and the receipt.
    """
    row = MUTATIONS[name]
    present = row["scenario"](tmp_path / "present", omit=())
    mutated = row["scenario"](tmp_path / "mutated", omit=(name,))

    if row["refused"]:
        assert _refused(present), f"{name}: {row['covers']} does not hold on the unmutated hook"
        assert row["says"] in _output(present), f"{name}: the refusal does not say {row['says']!r}"
        assert row["says"] not in _output(mutated), (
            f"{name}: dropping the {name} check still produced {row['says']!r}, so the difference is not observed"
        )
        if _refused(mutated):
            assert _output(mutated).strip() != _output(present).strip(), f"{name}: the refusal did not change"
    else:
        assert not _refused(present), f"{name}: {row['covers']} does not hold on the unmutated hook"
        assert _refused(mutated), f"{name}: dropping the {name} check did not refuse the push it exists to allow"


@pytest.mark.parametrize("name", sorted(BLOCK_MUTATIONS))
def test_every_block_mutation_bites(name, tmp_path):
    """The behaviour that is not a named check, mutated in the block's own text, and observed."""
    row = BLOCK_MUTATIONS[name]
    assert row["scenario"](tmp_path / "present") is True, f"{name}: {row['covers']} does not hold unmutated"
    assert row["scenario"](tmp_path / "mutated", row["edit"]) is False, (
        f"{name}: with the mutation in place the behaviour still held, so {row['covers']} does not test it"
    )
