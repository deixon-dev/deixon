"""The CI workflow's safety properties: pinned actions, a read-only token outside the publishing jobs, a release
path that publishes nothing untested, and a tier that actually runs the guards on the published tree.

Six things it holds:
  * `release` runs only for a v* tag, after `full`, through PyPI trusted publishing, with no stored secret.
  * `full` has the time and the runner-sized workers to finish on a small runner, so a tag's run is not cancelled
    at its own timeout and skipped past `release`.
  * `publish` is the manual, token-free way out when `full` cannot complete: reachable only by naming a tag on an
    explicit dispatch input, it repeats the release gate (check out that tag, build the wheel, smoke it in a fresh
    venv, hold the tag against the package version) before it publishes anything, and it is the only thing a
    publish dispatch runs.
  * `fast` is the one tier a change is caught in: it runs for every push to `main`, every `v*` tag and every pull
    request (`ci.yml`: `on.push.branches: [main]`, `on.push.tags: ["v*"]`, and `on.pull_request` with no filter),
    while `full` is weekly, tagged or by hand and its weekly run is skipped while the repository is private. So the
    guard over the published tree's prose is named there, and every file `fast` names exists.
  * those triggers are read and not assumed about: `trigger_filter_problems` reads `on:` and reports a deleted
    `push` or `pull_request`, a `push` whose branches do not cover `main`, a `push` whose `tags` do not cover every
    `v*` tag (a branch filter drops tag pushes, so the two are one claim; and the filter is measured against a
    family of tags rather than one sample, because `v1.*` matches the one tag a single sample would have used and
    drops every v2 tag), a `push` narrowed by `paths` or written as a value where a set of filters belongs, and a
    `pull_request` carrying any filter at all. The job's `if` is downstream of these: a filter under `on:` drops
    the run before the condition is read, so a `fast` whose `if` names both events still runs in no gate. The two
    shorthands GitHub takes for the events themselves, `on: push` and `on: [push, pull_request]`, are read as the
    mapping the filters hang off rather than raising.
  * the name is held to being a gate. Being on the step is not running in it: a tail after `||` or `;` on the
    guard's own command that does not exit nonzero -- `|| true`, `|| :`, `|| /bin/true`, `|| echo ...` and
    `|| sleep 0` are one class, not five spellings wanting five rules -- succeeds whatever it ran, while `|| exit 1`
    keeps the failure and is not a fault; a `;` before the guard's command (`cd .; python -m pytest ...`) is a
    command that runs first, not a tail on the guard, and replaces nothing; and a `||` or `&&` inside the guard's own
    command (`test -f .cache/warm || python -m pytest ... tests/test_no_private_paths_in_prose.py`) makes the guard
    one branch of a condition, so the step can finish without running it -- the two are told apart by where the
    guard's own command begins, at the last `;` before its path. A step that pipes into another command loses the
    status the same way, a `-k` expression with `not <word>` drops the file, and an `--ignore` of the file or of
    the directory above it makes pytest collect nothing from it -- each leaves the job's list unchanged and the
    step green. The trigger is parsed, not searched, so an `if` that names both events and admits neither
    is reported rather than read as "it runs on both"; so is one this cannot parse (`github.event_name ==`, an
    unclosed parenthesis, a token past the end of the expression), which is reported rather than admitted.

Each check is a function over the parsed workflow; the planted-fault tests show each one fires (Rule 2).
Rule 12: `MUTATIONS` replays the tier's rules over planted workflows -- the break tail and three further spellings
of it, the piped status, the conditional guard under both operators, the `-k` exclusion, the `--ignore` of the
file and of its directory, the inverted, the truncated and the trailing-token trigger, the tag family, and every
report of the `on:` and `if` family -- each row disabling one line and showing the report it carries goes away,
so the lines those reports rest on are executable rather than prose and each replay drives the same helper the
planted faults do. That is the whole claim: it is not one row per planted shape, and what the table does not
drive is held by its plant alone -- `fast` running no pytest, a named file that is gone, no step naming the
guard, no `fast` job at all, the `|| :` spelling and the unclosed parenthesis among them. `ALLOWANCES` is the
other direction: the shapes the pin must not report (`|| exit 1`, a `cd` before the guard's command, a `||`
inside that command, an `--ignore` of another tree, `on:` shorthand), with the line that decides each.
"""
import fnmatch
import re
import shlex
import types
from pathlib import Path

import pytest
import yaml

WORKFLOW = Path(__file__).resolve().parents[1] / ".github" / "workflows" / "ci.yml"
_PINNED = re.compile(r"^[\w.-]+/[\w./-]+@[0-9a-f]{40}$")
_TEST_FILE = re.compile(r"tests/[\w./-]+\.py")
# The only jobs allowed a writable token: they create the GitHub release and request the PyPI identity token.
PUBLISHING_JOBS = ("release", "publish")
PUBLISH_ACTION = "pypa/gh-action-pypi-publish@"
# The guard that no prose the published tree carries cites a private path. It sits in `fast` and nowhere else:
# a guard in `full` runs weekly, on a tag or by hand, its weekly run skipped while the repository is private,
# while `fast` runs for every push to main, every v* tag and every pull request.
FAST_TIER_GUARD = "tests/test_no_private_paths_in_prose.py"
#: The events `fast` must admit. A push reaches it through `on.push` (the branches and tags ci.yml names) and every
#: pull request through an unfiltered `on.pull_request`; a tier that admits neither is the tier a change is caught
#: in nowhere.
TRIGGERS = ("push", "pull_request")
#: The problem a `fast` job that is not shown to admit both events is reported as: a condition admitting neither,
#: and one this cannot read, are both a tier nobody showed a change reaches.
TRIGGER_PROBLEM = "fast is not shown to run for both a push and a pull request"
#: The problems `on:` is reported as. These are upstream of the job's `if`: GitHub decides which events reach the
#: workflow before any job condition is read, so a filter here drops the run and the `if` never gets a say.
NO_PUSH = "ci.yml has no push trigger"
NO_PULL_REQUEST = "ci.yml has no pull_request trigger"
PULL_REQUEST_FILTERED = "ci.yml's pull_request carries a filter, so a pull request can miss the tier"
PUSH_BRANCH = "ci.yml's push names no branch covering main"
PUSH_BRANCH_IGNORED = "ci.yml's push excludes main"
PUSH_NO_V_TAG = "ci.yml's push names no tag filter covering every v* tag"
PUSH_NO_BRANCH = "ci.yml's push names tags and no branch, so a push to main does not reach the tier"
PUSH_PATHS = "ci.yml's push filters by path, so a change it does not name reaches no tier"
PUSH_NOT_FILTERS = "ci.yml's push is a value where a set of filters belongs, so what it admits is not read"
#: A guard step or its job with ``continue-on-error: true``: a failed guard is reported and the workflow still passes.
CONTINUE_ON_ERROR = "fast's guard step or job sets continue-on-error, so a failed guard still passes the job"
#: The step that makes a missing toolchain fail the job instead of silently skipping its tests.
SKIP_WOULD_BE_A_LIE = "a skip would be a lie"
TOOLCHAIN_PRESENCE_MISSING = "full has no toolchain presence assertion step: a skipped test would pass"
#: The toolchains the full job must prove present, each by a step named "<toolchain> toolchain is present
#: (a skip would be a lie)" running the commands that show it is on PATH and not silently skipped.
TOOLCHAIN_COMMANDS = {
    "Lean": ("lean --version", "lake --version"),
    "Go": ("go version",),
    "Java": ("java -version", "javac -version"),
}
#: The runtime preconditions whose tests skip when they are absent, each asserted by a full-job step named
#: "<label> (a skip would be a lie)" running the commands that show the precondition holds. Sixteen
#: non-toolchain skip markers exist: DX_SKIP_STDIO (7), POSIX/fcntl (4), GIL/CPython (3), CPython-only (1)
#: and Python < 3.14 (1). The first four groups skip inside the full job, so that job asserts each
#: precondition; the fifth is the PEP758 tests, which the full job's Python 3.12 skips, so a 3.14 job runs
#: them instead. The CPython-only skip (``sys.implementation.name``) and the GIL/CPython skips are one
#: assertion step, since both need CPython and the GIL/opcode-events half is a superset of the CPython half.
RUNTIME_PRESENCE = {
    "Python is CPython 3.12 with the GIL and opcode events": (
        "sys.implementation.name == 'cpython'",
        "sys.version_info[:2] == (3, 12)",
        "_is_gil_enabled",
    ),
    "POSIX and fcntl are present": (
        "os.name == 'posix'",
        "import fcntl",
    ),
    "DX_SKIP_STDIO is never set": (
        "${DX_SKIP_STDIO+x}",
    ),
}
#: The PEP758 tests that Python 3.12 skips (``needs_pep758`` is ``skipif(sys.version_info[:2] < (3, 14))``);
#: the py314 job must run them, and its presence step must assert the interpreter is 3.14+.
PEP758_TEST = "tests/test_py2_parse.py"
PY314_ASSERT = "sys.version_info[:2] >= (3, 14)"
#: A shell command that reaches the network, reported when it appears in `fast` outside the two pinned, shipped
#: fetches: the package install and the solver-jar mirror (whose bytes the engine checks against jars.yaml).
_NETWORK_COMMAND = re.compile(
    r"(?<![\w-])(?:curl|wget|gh\s+release\s+download|pip\s+download|pip3\s+download|"
    r"pip\s+install|pip3\s+install|python\s+-m\s+pip\s+install|git\s+(?:clone|fetch|pull)|"
    r"npm\s+install|go\s+(?:get|mod\s+download))\b")
FAST_NETWORK_ALLOWED = {
    "Install": "python -m pip install -e . pytest pytest-xdist setuptools wheel",
    "Solver jars from the project mirror": (
        'gh release download solvers-v1 -R "$GITHUB_REPOSITORY" -p tla2tools.jar '
        '-D "$HOME/.cache/deixon/tools" --skip-existing'),
}
#: The branch and the tags every claim about `fast`'s triggers is about, spelled once and matched as git would.
MAIN = "main"
#: The tags a `tags` filter must admit for "every `v*` tag" to be true, matched as git matches a glob: the current
#: major, the first, a two-digit major, a pre-release and a tag that is no version at all. One sample is not a
#: measurement of the family -- `v1.*` matches the one tag a single sample would have used and drops every v2 tag,
#: which is the same claim false one major later.
V_TAGS = ("v1.2.3", "v0.1.0", "v2.0.0", "v10.4.5", "v1.2.3-rc.1", "vnext")
#: The shell tail that makes a step succeed whatever it ran, after `||` or `;`: the guard's own failure would
#: arrive as exit status 0, and nothing in the job's list would say so. Read inside the guard's own command, from
#: the guard's path to the end of its line: a `run:` step is `bash -e`, so a failing command on a later line still
#: fails the step and only a tail on this command, or a pipe in it, replaces the status.
_TAIL = re.compile(r"(?:\|\||;)\s*([^\n]*)$", re.MULTILINE)
#: The one tail that keeps a failing guard failing: one that exits nonzero. `|| exit 1`, `|| false` and
#: `|| { echo ...; exit 1; }` are the same allowance; `|| exit 0` is the fault `|| true` is. Read as a search,
#: so a tail that re-raises inside a group still counts.
_RE_RAISES = re.compile(r"\b(?:false|exit)\b(?!\s+0\b)")
#: The pipeline that hides the same status: on Linux a `run:` step is `bash -e`, without `pipefail`, so a pipe's
#: status is the last command's and the guard's failure is swallowed exactly as a `|| true` swallows it.
_PIPED = re.compile(r"(?<!\|)\|(?!\|)[^\n|]+")
#: A `-k` expression's negation, the one spelling pytest offers: `not <word>`.
_NEGATED = re.compile(r"not\s+([^\s()]+)")
#: One token of a job's `if`: parentheses, the operators GitHub expressions use, a quoted string, an identifier,
#: or any one other character.
_IF_TOKEN = re.compile(r"\(|\)|&&|\|\||!=|==|!|'(?:[^']*)'|\"[^\"]*\"|[A-Za-z_][\w.-]*|\S")


def _load() -> dict:
    return yaml.safe_load(WORKFLOW.read_text())


def _triggers(wf: dict) -> dict:
    """The workflow's `on:` as a mapping, in every form GitHub takes for it.

    YAML 1.1 reads the bare key `on` as the boolean True. `on: push` names one event and
    `on: [push, pull_request]` a list of them; neither is a mapping of filters, and reading one as the mapping
    raises rather than answering about the tree, so both arrive here as the mapping they abbreviate.
    """
    events = wf["on"] if "on" in wf else wf.get(True)
    if isinstance(events, str):
        return {events: None}
    if isinstance(events, (list, tuple)):
        return {str(event): None for event in events}
    return events or {}


def _as_list(value) -> list:
    """One filter's value as a list: GitHub takes a name, a list of names or a `!`-prefixed exclusion alike."""
    if value is None:
        return []
    return list(value) if isinstance(value, (list, tuple)) else [value]


def _covers(patterns, ref: str) -> bool:
    """Whether a filter's patterns match one ref: globs as GitHub matches them, with `!` excluding again.

    Order is the verdict, as it is for GitHub: a pattern replaces what the ones before it decided, so
    `['**', '!main']` covers every branch but `main`.
    """
    covered = False
    for pattern in _as_list(patterns):
        pattern = str(pattern)
        if pattern.startswith("!"):
            if fnmatch.fnmatchcase(ref, pattern[1:]):
                covered = False
        elif fnmatch.fnmatchcase(ref, pattern):
            covered = True
    return covered


def _push_problems(push) -> list[str]:
    """Why a `push` trigger does not admit what the docstring says: a push to `main` and every `v*` tag.

    A trigger with no filters admits every branch and every tag. Otherwise each claim is a filter and its
    neighbour: `branches` must match `main` and must not be joined by a `branches-ignore` that names it, a branch
    filter is matched against tag names too and so drops tag pushes unless `tags` names them as well, a `tags`
    filter must admit every tag in `V_TAGS` and not one sample of it, a `tags` filter on its own drops every branch
    push, and a `paths` filter narrows both to the files it names. A `push` written as a value rather than a
    mapping of filters (`push: main`) is not one of these shapes and is reported, since nothing about what it
    admits can be read.
    """
    if push is None or push == {}:
        return []                       # `push:` with no filters: every branch and every tag
    if not isinstance(push, dict):
        return [PUSH_NOT_FILTERS]
    problems = []
    if "paths" in push or "paths-ignore" in push:
        problems.append(PUSH_PATHS)
    branches, ignored = push.get("branches"), push.get("branches-ignore")
    tags = push.get("tags")
    if branches is not None:
        if not _covers(branches, MAIN):
            problems.append(PUSH_BRANCH)
    elif ignored is not None and _covers(ignored, MAIN):
        problems.append(PUSH_BRANCH_IGNORED)
    branch_filter = branches is not None or ignored is not None
    tags_cover = tags is not None and all(_covers(tags, tag) for tag in V_TAGS)
    if (tags is None and branch_filter) or (tags is not None and not tags_cover):
        problems.append(PUSH_NO_V_TAG)
    elif tags_cover and not branch_filter:
        problems.append(PUSH_NO_BRANCH)
    return problems


def trigger_filter_problems(wf: dict) -> list[str]:
    """The `on:` facts the tier's docstring states: a push to `main`, every `v*` tag, and every pull request.

    The job's `if` is not the whole of "fast runs": which events reach the workflow at all is decided here, one
    step earlier, so a filter that excludes the change or the event is reported whether or not the `if` would
    have admitted it. `on.pull_request` must be present and carry no filter at all -- a `branches`, `types` or
    `paths` key there excludes pull requests the docstring counts -- and `on.push` must be present and keep both
    of its claims, which `_push_problems` reads.
    """
    events = _triggers(wf)
    problems = []
    if "push" not in events:
        problems.append(NO_PUSH)
    else:
        problems += _push_problems(events["push"])
    if "pull_request" not in events:
        problems.append(NO_PULL_REQUEST)
    elif events["pull_request"] not in (None, {}):
        problems.append(PULL_REQUEST_FILTERED)
    return problems


def unpinned_actions(wf: dict) -> list[str]:
    return [s["uses"] for job in wf["jobs"].values() for s in job.get("steps", [])
            if "uses" in s and not _PINNED.match(s["uses"])]


def write_permissions_outside_publishing(wf: dict) -> list[str]:
    bad = [f"workflow: {k}={v}" for k, v in (wf.get("permissions") or {}).items() if v != "read"]
    if wf.get("permissions") in (None, "write-all"):
        bad.append("workflow: permissions not limited")
    for name, job in wf["jobs"].items():
        if name not in PUBLISHING_JOBS:
            bad += [f"{name}: {k}={v}" for k, v in (job.get("permissions") or {}).items() if v != "read"]
    return bad


def release_gate_problems(wf: dict) -> list[str]:
    job = wf["jobs"].get("release")
    if job is None:
        return ["no release job"]
    problems = []
    if job.get("needs") != "full":
        problems.append("release does not wait for full")
    if job.get("if") != "startsWith(github.ref, 'refs/tags/v')":
        problems.append("release is not limited to v* tags")
    perms = job.get("permissions") or {}
    if set(perms) != {"contents", "id-token"}:
        problems.append(f"release permissions {sorted(perms)}")
    if "password" in str(job) or "secrets." in str(job):
        problems.append("release uses a stored secret")
    full_steps = " ".join(str(s.get("run", "")) for s in wf["jobs"]["full"]["steps"])
    if 'test "$GITHUB_REF_NAME" = "v$v"' not in full_steps:
        problems.append("full does not check the tag against the package version")
    return problems


def full_budget_problems(wf: dict) -> list[str]:
    """A tag's `full` run has one job: finish, so `release` is reached. A 120-minute limit stopped the last tag at
    its own timeout, before `release` could run; and a worker count not tied to the runner's cores makes a small
    runner slower rather than faster."""
    job = wf["jobs"]["full"]
    problems = []
    timeout = job.get("timeout-minutes") or 0
    if timeout < 300:
        problems.append(f"full timeout {timeout} minutes")
    suites = [str(s.get("run", "")) for s in job.get("steps", []) if "pytest" in str(s.get("run", ""))]
    if not suites:
        problems.append("full runs no pytest")
        return problems
    # `-n auto` sizes the workers to the cores in front of it. A fixed count (4, say) or `-n0` does not, and both
    # look like "some worker count" to a looser check.
    if not any(re.search(r"(?:^|\s)-n\s*=?\s*auto\b", s) for s in suites):
        problems.append("full does not size its workers to the runner")
    if not any("--durations" in s for s in suites):
        problems.append("full no longer reports durations")
    return problems


#: The timeout-minutes floor each CI job is asserted against as a number. ``full`` is also reported by
#: ``full_budget_problems``; all four tiers are held here so a lowered fast, release or publish limit is caught
#: by the same assertion as a lowered full one.
TIER_TIMEOUTS = {"fast": 20, "full": 300, "release": 15, "publish": 30}


def tier_timeout_problems(wf: dict) -> list[str]:
    """Every job whose ``timeout-minutes`` is below its floor: fast 20, full 300, release 15, publish 30."""
    problems = []
    for name, needed in TIER_TIMEOUTS.items():
        job = wf["jobs"].get(name)
        if job is None:
            problems.append(f"no {name} job")
            continue
        timeout = job.get("timeout-minutes") or 0
        if timeout < needed:
            problems.append(f"{name} timeout {timeout} minutes")
    return problems


class _Unreadable(Exception):
    """An `if` this does not parse, or one that ends before its expression does: reported, not waved through."""


def _and(left: bool | None, right: bool | None) -> bool | None:
    """Three-valued and: a False settles it, an unknown does not."""
    if left is False or right is False:
        return False
    return True if (left is True and right is True) else None


def _or(left: bool | None, right: bool | None) -> bool | None:
    """Three-valued or: a True settles it, an unknown does not."""
    if left is True or right is True:
        return True
    return False if (left is False and right is False) else None


def admits(condition: str, event_name: str) -> bool | None:
    """Whether a job's `if` runs for one trigger event: True, False, or None when the condition is not read.

    Parsed and not searched, because an `if` that names both events can still admit neither:
    ``github.event_name != 'push' && github.event_name != 'pull_request'`` is true for no event at all, and
    ``!(github.event_name == 'push' || ...)`` for none either, so a test that looked for the two words would pass
    a tier that runs in no gate. Three-valued, because only ``github.event_name`` is modelled here: another
    context (a repository's visibility, a dispatch input) reads as unknown, which settles a condition when the
    other side already does and otherwise is reported as unread rather than assumed either way. A call this does
    not model (``startsWith(github.ref, 'refs/tags/v')``) is skipped whole, its arguments included, so a clause
    added beside the two comparisons does not stop the rest from being read.
    """
    tokens = [m.group(0) for m in _IF_TOKEN.finditer(condition)]
    pos = 0

    def peek():
        return tokens[pos] if pos < len(tokens) else None

    def value():
        nonlocal pos
        word = peek()
        if word is None:
            raise _Unreadable("the condition ends where a value belongs")
        pos += 1
        if word == "(":
            inner = disjunction()
            if peek() != ")":
                raise _Unreadable("unbalanced parentheses")
            pos += 1
            return inner
        if word == "!":
            inner = value()
            return None if inner is None else not inner
        if word[0] in "'\"":
            return word[1:-1]
        if word == "github.event_name":
            return event_name
        if peek() == "(":               # a call this does not model: skipped whole, so the rest still parses
            depth = 1
            while depth and pos < len(tokens):
                depth += {"(": 1, ")": -1}.get(tokens[pos], 0)
                pos += 1
        return None                     # a context this does not model: unknown, never a crash

    def comparison():
        nonlocal pos
        left = value()
        operator = peek()
        if operator not in ("==", "!="):
            return left
        pos += 1
        right = value()
        if left is None or right is None or not isinstance(left, str) or not isinstance(right, str):
            return None
        return (left == right) if operator == "==" else (left != right)

    def conjunction():
        nonlocal pos
        result = comparison()
        while peek() == "&&":
            pos += 1
            result = _and(result, comparison())
        return result

    def disjunction():
        nonlocal pos
        result = conjunction()
        while peek() == "||":
            pos += 1
            result = _or(result, conjunction())
        return result

    try:
        result = disjunction()
    except _Unreadable:
        return None
    return result if pos == len(tokens) and isinstance(result, bool) else None


def _words(run: str) -> list[str]:
    """One step's command as a shell would split it, so a quoted `-k 'not x'` arrives as the one word pytest sees."""
    try:
        return shlex.split(run)
    except ValueError:                  # an unbalanced quote: split plainly rather than fail on the tree
        return run.split()


def _keyword_expressions(words: list[str]) -> list[str]:
    """Every `-k` expression one pytest command carries, in the `-k X`, `-kX` and `--keyword=X` spellings."""
    found = []
    for i, word in enumerate(words):
        if word in ("-k", "--keyword") and i + 1 < len(words):
            found.append(words[i + 1])
        elif word.startswith("--keyword="):
            found.append(word.partition("=")[2])
        elif word.startswith("-k") and len(word) > 2:
            found.append(word[2:])
    return found


def _ignore_patterns(words: list[str]) -> list[str]:
    """Every `--ignore`/`--ignore-glob` value one pytest command carries."""
    found = []
    for i, word in enumerate(words):
        for name in ("--ignore", "--ignore-glob"):
            if word == name and i + 1 < len(words):
                found.append(words[i + 1])
            elif word.startswith(name + "="):
                found.append(word.partition("=")[2])
    return found


def _ignored(patterns: list[str], target: str) -> bool:
    """Whether an `--ignore` names the guard or a directory above it, which collects no file below either.

    Compared as given: `--ignore=tests` and `--ignore=tests/` are the guard's directory, the guard's own path is
    the file, and a glob is matched against that path. An `--ignore` of a tree the guard is not in
    (`--ignore=build`) leaves it collected, and is not a fault.
    """
    for pattern in patterns:
        path = pattern.strip().rstrip("/")
        if path.startswith("./"):
            path = path[2:]
        if path in ("", ".") or target == path or target.startswith(path + "/") \
                or fnmatch.fnmatch(target, path):
            return True
    return False


def _keyword_deselects(expressions: list[str], target: str) -> bool:
    """Whether a `-k` expression drops the guard: a `not <word>` whose word names the file.

    `-k 'not no_private_paths'` is the shape; the word is compared with the file's path, so
    `-k 'not test_no_private_paths_in_prose.py'` and `-k 'not *_private_paths_*'` are the same exclusion.
    Parentheses are flattened first, so `-k 'not (no_private_paths or other)'` is read as one too.
    """
    for expression in expressions:
        for word in _NEGATED.findall(expression.replace("(", " ").replace(")", " ")):
            cleaned = re.sub(r"[*?\[\]'\"]", "", word)
            if len(cleaned) > 3 and cleaned in target:
                return True
    return False


def _guard_step(wf: dict) -> dict:
    """The one `fast` step that names the guard."""
    return next(s for s in wf["jobs"]["fast"]["steps"] if FAST_TIER_GUARD in str(s.get("run", "")))


def _continues_on_error(entry: dict) -> bool:
    """Whether a step or job sets ``continue-on-error`` true: its failure does not fail the workflow."""
    value = entry.get("continue-on-error")
    return value is True or str(value).strip().lower() == "true"


def _guard_commands(run: str) -> list[str]:
    """The commands of one `run:` script that name the guard, one per line.

    A `run:` step is `bash -e`: a failing command on any line fails the step, so the guard's status is replaced
    only by a tail on the guard's own command, or by a pipe in it -- not by a command on a later line.
    """
    return [line for line in run.splitlines() if FAST_TIER_GUARD in line]


#: A `||` or `&&` inside the guard's own command and before the guard's path: the guard is the right-hand side of
#: a condition, so another command decides whether it runs. `test -f .cache/warm || python -m pytest ...
#: tests/test_no_private_paths_in_prose.py` is the shape -- the cache is warm, the guard never runs, the step is
#: green -- and `test -f .cache/warm && python -m pytest ...` is the same claim with the other operator: the guard
#: runs only when the condition says so, and a condition that fails is not a command `bash -e` stops the step on
#: (errexit is ignored for every command of an AND-OR list but the last), so a later line can leave it green too.
_CONDITION = re.compile(r"(?<!\|)\|\|(?!\|)|&&")


def _own_command(line: str) -> str:
    """The guard's own command: the line from the last `;` before the guard's path onward.

    The rule, exactly: the command that runs the guard begins after the last `;` before its path, or at the start
    of the line when there is none. A command that runs first is not a tail on the guard and replaces nothing --
    `cd .; python -m pytest ...` is how a step sets its directory -- while a `||` or `&&` inside the guard's own
    command makes the guard its right-hand side, which is a fault: cut at the guard's path alone,
    `test -f .cache/warm || python -m pytest ... tests/test_no_private_paths_in_prose.py` reads as an ordinary
    command, so the step was green whether or not the guard ran.
    """
    path = line.index(FAST_TIER_GUARD)
    return line[line.rfind(";", 0, path) + 1:]


def _condition_before(before: str) -> str | None:
    """The condition the guard's own command is the right-hand side of, spelled `<left> <operator>`, or None.

    The last operator in `before`, since that is the one the guard's path follows: in
    `a || b && python -m pytest ... tests/test_no_private_paths_in_prose.py` the guard is behind `b &&`.
    """
    operators = list(_CONDITION.finditer(before))
    if not operators:
        return None
    last = operators[-1]
    return f"{before[:last.start()].strip()} {last.group(0)}"


def _guard_step_problems(suites: list[str]) -> list[str]:
    """Why the `fast` steps that name the guard would not run it: one problem per step that names it and drops it.

    The file on the step is not the gate. A step whose guard command ends in a `||` or `;` tail that does not
    exit nonzero succeeds whatever it ran, and so does one piped into another command, since the shell GitHub
    runs a `run:` step in has no `pipefail`; a `-k` expression with `not <word>` drops the file; an `--ignore` of
    the file or of the directory above it collects nothing from it. Each leaves the job's list unchanged, so none
    of them is visible in the names the list holds. The tail is read on the guard's own command and not on what
    runs before it: `cd .; python -m pytest ...` sets a directory first and hides nothing. Nor is a command that
    runs first the same thing as a condition around the guard: a `||` or `&&` inside the guard's own command
    (`test -f .cache/warm || python -m pytest ...`) leaves the step able to finish without running the guard at
    all, and is reported.
    """
    naming = [run for run in suites if FAST_TIER_GUARD in _words(run)]
    if not naming:
        return [f"fast does not run {FAST_TIER_GUARD}"]
    problems = []
    for run in naming:
        for line in _guard_commands(run):
            words = _words(line)
            before, _, after = _own_command(line).partition(FAST_TIER_GUARD)
            condition = _condition_before(before)
            tail = _TAIL.search(after)
            pipe = _PIPED.search(line)
            if condition:
                problems.append(f"fast's guard step makes the guard conditional (`{condition}`), so the step can "
                                f"finish without running it")
            elif tail and not _RE_RAISES.search(tail.group(1)):
                problems.append(f"fast's guard step ends in `{tail.group(0).strip()}`, so it passes whatever it ran")
            elif pipe:
                problems.append(f"fast's guard step pipes the guard's status away (`{pipe.group(0).strip()}`)")
            elif _keyword_deselects(_keyword_expressions(words), FAST_TIER_GUARD):
                problems.append(f"fast's `-k` expression drops {FAST_TIER_GUARD}")
            elif _ignored(_ignore_patterns(words), FAST_TIER_GUARD):
                problems.append(f"fast's `--ignore` names {FAST_TIER_GUARD} or its directory")
    return problems


#: The fast tier's landing-time lockstep backstop: a blocking step that runs the trailer script over the push
#: range, after the capability-map report and before Fast tests.
LOCKSTEP_STEP = "Claim/Evidence lockstep trailers (blocking)"
LOCKSTEP_SCRIPT = "tools/dev/check_lockstep_trailers.py"
CAPABILITY_MAP_STEP = "Capability map impact report (non-failing)"
LOCKSTEP_MISSING = "fast has no lockstep trailer backstop step"
LOCKSTEP_NOT_RUN = "fast's lockstep backstop does not run tools/dev/check_lockstep_trailers.py"
LOCKSTEP_ORDER_AFTER = "fast's lockstep backstop is not after the capability-map report"
LOCKSTEP_ORDER_BEFORE = "fast's lockstep backstop is not before Fast tests"


def lockstep_backstop_problems(wf: dict) -> list[str]:
    """The fast tier must run the lockstep trailer script, after the capability-map report and before Fast tests.

    The step is a blocking landing check (claim-existence + `none — reason` only; the matrix-mapped half is the
    evals-side gate), so its presence, its order and the script it invokes are each read here.
    """
    job = wf["jobs"].get("fast")
    if job is None:
        return ["no fast job"]
    steps = job.get("steps", [])
    names = [str(s.get("name", "")) for s in steps]
    if LOCKSTEP_STEP not in names:
        return [LOCKSTEP_MISSING]
    lock = names.index(LOCKSTEP_STEP)
    cap = next((i for i, n in enumerate(names) if n == CAPABILITY_MAP_STEP), None)
    fast = next((i for i, n in enumerate(names) if n == "Fast tests"), None)
    problems = []
    if cap is not None and lock <= cap:
        problems.append(LOCKSTEP_ORDER_AFTER)
    if fast is not None and lock >= fast:
        problems.append(LOCKSTEP_ORDER_BEFORE)
    if LOCKSTEP_SCRIPT not in str(steps[lock].get("run", "")):
        problems.append(LOCKSTEP_NOT_RUN)
    if not (WORKFLOW.parents[2] / LOCKSTEP_SCRIPT).is_file():
        problems.append(f"fast names {LOCKSTEP_SCRIPT}, which does not exist")
    return problems


#: The fast tier's authorship backstop: a blocking step that runs the authorship script over the push range.
AUTHORS_STEP = "Authorship (blocking)"
AUTHORS_SCRIPT = "tools/dev/check_authorship.py"
AUTHORS_MISSING = "fast has no authorship backstop step"
AUTHORS_NOT_RUN = "fast's authorship backstop does not run tools/dev/check_authorship.py"
AUTHORS_NO_RANGE = "fast's authorship backstop does not run over the push range"
AUTHORS_CONTINUES = "fast's authorship backstop sets continue-on-error, so a failed guard still passes the job"
AUTHORS_CONDITIONAL = "fast's authorship backstop is conditional, so a push can miss it"


def authorship_backstop_problems(wf: dict) -> list[str]:
    """The fast tier must run the authorship script over the push range, unconditionally and blocking.

    The step is a landing check (no agent-pattern author or committer in the pushed before..HEAD, or the pull
    request's base..HEAD), so its presence, the script and range it runs, and its blocking force are each read
    here: a ``continue-on-error`` or a condition lets a violation through green.
    """
    job = wf["jobs"].get("fast")
    if job is None:
        return ["no fast job"]
    steps = job.get("steps", [])
    names = [str(s.get("name", "")) for s in steps]
    if AUTHORS_STEP not in names:
        return [AUTHORS_MISSING]
    step = steps[names.index(AUTHORS_STEP)]
    problems = []
    if step.get("if") is not None:
        problems.append(AUTHORS_CONDITIONAL)
    if _continues_on_error(step):
        problems.append(AUTHORS_CONTINUES)
    run = str(step.get("run", ""))
    if AUTHORS_SCRIPT not in run:
        problems.append(AUTHORS_NOT_RUN)
    elif "--since" not in run or "--until" not in run:
        problems.append(AUTHORS_NO_RANGE)
    if not (WORKFLOW.parents[2] / AUTHORS_SCRIPT).is_file():
        problems.append(f"fast names {AUTHORS_SCRIPT}, which does not exist")
    return problems


def fast_tier_problems(wf: dict) -> list[str]:
    """`fast` is the only tier a push to main, a v* tag or a pull request reaches, so a guard placed anywhere else
    runs in no gate: the weekly `full` run is skipped while the repository is private. Running in that tier is
    two questions and both are read here -- the workflow's `on:` must admit the events (a filter there drops the
    run before any job condition is read) and the job's `if` must admit them too. The list it runs is also a
    claim about the tree -- a named file that is gone would pass in silence -- and a step that names the guard
    has to be one whose failure the job sees."""
    job = wf["jobs"].get("fast")
    if job is None:
        return ["no fast job"]
    problems = trigger_filter_problems(wf)
    trigger = str(job.get("if", ""))
    if not all(admits(trigger, event) is True for event in TRIGGERS):
        problems.append(TRIGGER_PROBLEM)
    suites = [str(s.get("run", "")) for s in job.get("steps", []) if "pytest" in str(s.get("run", ""))]
    if not suites:
        return problems + ["fast runs no pytest"]
    named = " ".join(suites)
    problems += [f"fast names {f}, which does not exist"
                 for f in sorted(set(_TEST_FILE.findall(named))) if not (WORKFLOW.parents[2] / f).is_file()]
    problems += _guard_step_problems(suites)
    guard_steps = [s for s in job.get("steps", []) if FAST_TIER_GUARD in str(s.get("run", ""))]
    if _continues_on_error(job) or any(_continues_on_error(s) for s in guard_steps):
        problems.append(CONTINUE_ON_ERROR)
    problems += lockstep_backstop_problems(wf)
    problems += authorship_backstop_problems(wf)
    return problems


def toolchain_presence_problems(wf: dict) -> list[str]:
    """The full job proves each toolchain it skips on is present, so a skipped test cannot be counted as a pass.

    Each shipped step named "<toolchain> toolchain is present (a skip would be a lie)" runs the commands that
    prove the toolchain is on PATH; each must be present, unconditional, not ``continue-on-error`` and must run
    its commands (``TOOLCHAIN_COMMANDS``)."""
    job = wf["jobs"].get("full")
    if job is None:
        return ["no full job"]
    presence = [s for s in job.get("steps", []) if SKIP_WOULD_BE_A_LIE in str(s.get("name", ""))]
    problems = []
    if not presence:
        problems.append(TOOLCHAIN_PRESENCE_MISSING)
        return problems
    for toolchain, commands in TOOLCHAIN_COMMANDS.items():
        step = next((s for s in presence if str(s.get("name", "")).startswith(toolchain)), None)
        if step is None:
            problems.append(f"full has no {toolchain} toolchain presence assertion step: a skipped test would pass")
            continue
        if step.get("if") is not None:
            problems.append(f"full's {toolchain} toolchain presence step is conditional, so a skipped assertion passes")
        if _continues_on_error(step):
            problems.append(f"full's {toolchain} toolchain presence step sets continue-on-error, so a skipped assertion passes")
        run = str(step.get("run", ""))
        problems += [f"full's {toolchain} toolchain presence step does not run `{cmd}`"
                     for cmd in commands if cmd not in run]
    return problems


def runtime_presence_problems(wf: dict) -> list[str]:
    """The full job proves each runtime precondition its tests skip on, and a 3.14 job runs the PEP758 tests.

    Sixteen non-toolchain skip markers exist: DX_SKIP_STDIO (7), POSIX/fcntl (4), GIL/CPython (3),
    CPython-only (1) and Python < 3.14 (1). The first four groups skip inside the full job, so that job
    asserts each precondition with a step named "<label> (a skip would be a lie)" running the commands in
    ``RUNTIME_PRESENCE``; each must be present, unconditional, not ``continue-on-error`` and must run its
    commands. The fifth is the PEP758 tests, which the full job's Python 3.12 skips, so a separate ``py314``
    job must assert Python 3.14 and run them."""
    job = wf["jobs"].get("full")
    if job is None:
        return ["no full job"]
    presence = [s for s in job.get("steps", []) if SKIP_WOULD_BE_A_LIE in str(s.get("name", ""))]
    problems = []
    for label, commands in RUNTIME_PRESENCE.items():
        step = next((s for s in presence if str(s.get("name", "")).startswith(label)), None)
        if step is None:
            problems.append(f"full has no {label!r} presence assertion step: a skipped test would pass")
            continue
        if step.get("if") is not None:
            problems.append(f"full's {label!r} presence step is conditional, so a skipped assertion passes")
        if _continues_on_error(step):
            problems.append(f"full's {label!r} presence step sets continue-on-error, so a skipped assertion passes")
        run = str(step.get("run", ""))
        problems += [f"full's {label!r} presence step does not run `{cmd}`"
                     for cmd in commands if cmd not in run]
    py314 = wf["jobs"].get("py314")
    if py314 is None:
        problems.append("no py314 job runs the PEP758 tests that Python 3.12 skips")
        return problems
    presence = [s for s in py314.get("steps", []) if SKIP_WOULD_BE_A_LIE in str(s.get("name", ""))]
    if not presence:
        problems.append("py314 has no Python 3.14 presence assertion step: a skipped test would pass")
    else:
        run = str(presence[0].get("run", ""))
        if PY314_ASSERT not in run:
            problems.append("py314's presence step does not assert Python 3.14")
    if PEP758_TEST not in " ".join(str(s.get("run", "")) for s in py314.get("steps", [])):
        problems.append(f"py314 does not run {PEP758_TEST}, so the PEP758 tests skip on 3.12 and never run")
    return problems


def fast_network_problems(wf: dict) -> list[str]:
    """The fast tier's only network calls are its two pinned setup fetches; another download is reported.

    The shipped exceptions are the package install and the solver-jar mirror in the step named for it; any
    other command in the tier that reaches the network is a download added to the fast tier."""
    job = wf["jobs"].get("fast")
    if job is None:
        return ["no fast job"]
    problems = []
    for step in job.get("steps", []):
        expected = FAST_NETWORK_ALLOWED.get(str(step.get("name", "")))
        for line in str(step.get("run", "")).splitlines():
            if not _NETWORK_COMMAND.search(line):
                continue
            if expected is not None and " ".join(line.split()) == " ".join(expected.split()):
                continue
            problems.append(f"fast makes a network call it does not pin: `{line.strip()}`")
    return problems


def publish_path_problems(wf: dict) -> list[str]:
    """The manual publish path: no stored secret, an explicit dispatch input, and the release gate repeated."""
    job = wf["jobs"].get("publish")
    if job is None:
        return ["no publish job"]
    problems = []
    dispatch = _triggers(wf).get("workflow_dispatch") or {}
    inputs = (dispatch.get("inputs") or {}) if isinstance(dispatch, dict) else {}
    if "publish_tag" not in inputs:
        problems.append("no publish_tag dispatch input")
    if job.get("if") != "github.event_name == 'workflow_dispatch' && inputs.publish_tag != ''":
        problems.append("publish is not limited to an explicit dispatch input")
    if job.get("needs"):
        problems.append(f"publish waits for {job['needs']}: it is the way out when full cannot finish")
    if "password" in str(job) or "secrets." in str(job):
        problems.append("publish uses a stored secret")
    perms = job.get("permissions") or {}
    if set(perms) != {"contents", "id-token"}:
        problems.append(f"publish permissions {sorted(perms)}")
    if (job.get("environment") or {}).get("name") != "pypi":
        problems.append("publish does not run under the pypi environment")
    # One dispatch names one tag, and one job publishes it: `full` must not also run for a publish dispatch, or a
    # dispatch made on a tag's ref would reach `release` as well.
    if "inputs.publish_tag" not in str(wf["jobs"]["full"].get("if", "")):
        problems.append("full also runs on a publish dispatch")
    steps = job.get("steps", [])
    if not any((s.get("with") or {}).get("ref") == "${{ inputs.publish_tag }}" for s in steps):
        problems.append("publish does not check out the tag it was given")
    publishers = [s for s in steps if str(s.get("uses", "")).startswith(PUBLISH_ACTION)]
    if not publishers:
        problems.append("publish does not use the PyPI publisher action")
    elif not (publishers[0].get("with") or {}).get("skip-existing"):
        problems.append("publish does not skip a version already on PyPI")
    runs = " ".join(str(s.get("run", "")) for s in steps)
    if "python -m build --wheel" not in runs:
        problems.append("publish does not build the wheel from that tag")
    if "pip install dist/*.whl" not in runs:
        problems.append("publish does not smoke the wheel in a fresh venv")
    if 'test "$PUBLISH_TAG" = "v$v"' not in runs:
        problems.append("publish does not check the tag against the package version")
    # The release must already exist, because it is where the receipt came from; the wheel is added to it. A
    # publisher that creates the release instead publishes whatever the pusher's tag says with no receipt in hand.
    if "gh release upload" not in runs:
        problems.append("publish does not add the wheel to the release it verified")
    if "gh release create" in runs:
        problems.append("publish creates the GitHub release instead of publishing the one carrying the receipt")
    return problems


def test_actions_are_pinned_to_commits():
    assert unpinned_actions(_load()) == []


def test_only_the_publishing_jobs_can_write():
    assert write_permissions_outside_publishing(_load()) == []


def test_release_runs_only_for_a_tested_tag():
    assert release_gate_problems(_load()) == []


def test_full_has_time_to_finish_on_a_small_runner():
    assert full_budget_problems(_load()) == []


def test_each_tier_asserts_its_timeout_as_a_number():
    assert tier_timeout_problems(_load()) == []


def test_publish_is_token_free_and_limited_to_a_named_tag():
    assert publish_path_problems(_load()) == []


def test_the_public_tree_guard_runs_in_the_tier_every_push_runs():
    """The blocking case: a guard named in no tier runs in no gate."""
    assert fast_tier_problems(_load()) == []


def test_the_workflow_admits_every_event_the_tier_claims():
    """The second blocking case: `fast`'s `if` is downstream of `on:`, and nothing read `on:`.

    The docstring above says `fast` runs for every push to `main`, every `v*` tag and every pull request, citing
    `on.push.branches`, `on.push.tags` and an unfiltered `on.pull_request`. Those are three claims about a part of
    the workflow no check read, so deleting or filtering any of them left this pin green while the guard ran in
    no pull request, or in no push.
    """
    assert trigger_filter_problems(_load()) == []


def test_the_full_suite_asserts_the_toolchain_it_skips_on():
    """A skip is not a pass: the full job proves the Lean toolchain is present before running the suite."""
    assert toolchain_presence_problems(_load()) == []


def test_the_full_suite_asserts_the_runtime_preconditions_it_skips_on():
    """A skip is not a pass: the full job proves each runtime precondition, and a 3.14 job runs PEP758."""
    assert runtime_presence_problems(_load()) == []


def test_the_fast_tier_is_network_free_outside_its_pinned_fetches():
    """The fast tier's only network calls are its two pinned setup fetches."""
    assert fast_network_problems(_load()) == []


def test_the_lockstep_backstop_runs_in_the_fast_tier():
    """The lockstep trailer script is a blocking fast-tier step, after the capability-map report and before tests."""
    assert lockstep_backstop_problems(_load()) == []


def test_fast_has_authorship_step():
    """The authorship script is a blocking, unconditional fast-tier step over the push range."""
    assert authorship_backstop_problems(_load()) == []


def test_the_authorship_backstop_checks_fire_on_planted_faults():
    wf = _load()
    steps = wf["jobs"]["fast"]["steps"]
    steps[:] = [s for s in steps if str(s.get("name", "")) != AUTHORS_STEP]
    assert authorship_backstop_problems(wf) == [AUTHORS_MISSING]

    wf = _load()
    step = next(s for s in wf["jobs"]["fast"]["steps"] if str(s.get("name", "")) == AUTHORS_STEP)
    step["run"] = "echo no guard here"
    assert authorship_backstop_problems(wf) == [AUTHORS_NOT_RUN]

    wf = _load()
    step = next(s for s in wf["jobs"]["fast"]["steps"] if str(s.get("name", "")) == AUTHORS_STEP)
    step["run"] = f"python3 {AUTHORS_SCRIPT}"
    assert authorship_backstop_problems(wf) == [AUTHORS_NO_RANGE]

    wf = _load()
    step = next(s for s in wf["jobs"]["fast"]["steps"] if str(s.get("name", "")) == AUTHORS_STEP)
    step["continue-on-error"] = True
    assert authorship_backstop_problems(wf) == [AUTHORS_CONTINUES]

    wf = _load()
    step = next(s for s in wf["jobs"]["fast"]["steps"] if str(s.get("name", "")) == AUTHORS_STEP)
    step["if"] = "github.event_name == 'push'"
    assert authorship_backstop_problems(wf) == [AUTHORS_CONDITIONAL]


def test_the_skip_and_network_checks_fire_on_planted_faults():
    assert toolchain_presence_problems(_presence_step_removed()) == [TOOLCHAIN_PRESENCE_MISSING]
    assert toolchain_presence_problems(_toolchain_presence_step_removed("Go")) == [
        "full has no Go toolchain presence assertion step: a skipped test would pass"]
    assert toolchain_presence_problems(_toolchain_presence_step_removed("Java")) == [
        "full has no Java toolchain presence assertion step: a skipped test would pass"]
    assert fast_network_problems(_fast_download_added()) != []


def test_the_runtime_precondition_checks_fire_on_planted_faults():
    assert runtime_presence_problems(_runtime_presence_step_removed("DX_SKIP_STDIO is never set")) == [
        "full has no 'DX_SKIP_STDIO is never set' presence assertion step: a skipped test would pass"]
    assert runtime_presence_problems(_runtime_presence_step_removed("POSIX and fcntl are present")) == [
        "full has no 'POSIX and fcntl are present' presence assertion step: a skipped test would pass"]
    assert runtime_presence_problems(_runtime_presence_step_removed(
        "Python is CPython 3.12 with the GIL and opcode events")) == [
        "full has no 'Python is CPython 3.12 with the GIL and opcode events' presence assertion step: "
        "a skipped test would pass"]
    assert runtime_presence_problems(_py314_job_removed()) == [
        "no py314 job runs the PEP758 tests that Python 3.12 skips"]


def test_the_checks_fire_on_planted_faults():
    wf = _load()
    wf["jobs"]["fast"]["steps"].append({"uses": "actions/checkout@v7"})
    assert unpinned_actions(wf) == ["actions/checkout@v7"]

    wf = _load()
    wf["jobs"]["fast"]["permissions"] = {"contents": "write"}
    wf["permissions"] = {"contents": "write"}
    assert len(write_permissions_outside_publishing(wf)) == 2

    wf = _load()
    wf["jobs"]["release"]["needs"] = "fast"
    wf["jobs"]["release"]["if"] = "always()"
    wf["jobs"]["release"]["permissions"]["packages"] = "write"
    wf["jobs"]["release"]["steps"].append({"with": {"password": "${{ secrets.PYPI_TOKEN }}"}})
    wf["jobs"]["full"]["steps"] = [s for s in wf["jobs"]["full"]["steps"]
                                   if "GITHUB_REF_NAME" not in str(s.get("run", ""))]
    assert len(release_gate_problems(wf)) == 5


def test_the_full_budget_checks_fire_on_planted_faults():
    # The old 120-minute limit, which cancelled the last tag's run.
    wf = _load()
    wf["jobs"]["full"]["timeout-minutes"] = 120
    assert full_budget_problems(wf) == ["full timeout 120 minutes"]

    # The old fixed worker count, and no durations reported.
    wf = _load()
    for step in wf["jobs"]["full"]["steps"]:
        if "pytest" in str(step.get("run", "")):
            step["run"] = "python -m pytest -q -p no:cacheprovider -rfE"
    assert full_budget_problems(wf) == ["full does not size its workers to the runner",
                                        "full no longer reports durations"]

    # A fixed count is not sizing to the runner either: the file's own addopts ask for 4.
    wf = _load()
    for step in wf["jobs"]["full"]["steps"]:
        if "pytest" in str(step.get("run", "")):
            step["run"] = str(step["run"]).replace("-n auto", "-n 4")
    assert full_budget_problems(wf) == ["full does not size its workers to the runner"]

    # Nor is running it serially.
    wf = _load()
    for step in wf["jobs"]["full"]["steps"]:
        if "pytest" in str(step.get("run", "")):
            step["run"] = str(step["run"]).replace("-n auto", "-n0")
    assert full_budget_problems(wf) == ["full does not size its workers to the runner"]

    wf = _load()
    wf["jobs"]["full"]["steps"] = [s for s in wf["jobs"]["full"]["steps"]
                                   if "pytest" not in str(s.get("run", ""))]
    assert full_budget_problems(wf) == ["full runs no pytest"]


def test_the_tier_timeout_checks_fire_on_planted_faults():
    for name, minutes in (("fast", 19), ("full", 299), ("release", 14), ("publish", 29)):
        wf = _load()
        wf["jobs"][name]["timeout-minutes"] = minutes
        assert tier_timeout_problems(wf) == [f"{name} timeout {minutes} minutes"]


def _veiled(tail: str) -> dict:
    """The shipped workflow with `tail` appended to the guard's own command: what a future edit looks like.

    The step's `run:` is YAML's folded scalar and arrives with a trailing newline, so the tail is appended after
    `rstrip`: it belongs on the command that runs the guard, which is the only place a tail can replace its
    status.
    """
    wf = _load()
    step = _guard_step(wf)
    step["run"] = f"{step['run'].rstrip()} {tail}"
    return wf


def _guarded_by(condition: str) -> dict:
    """The shipped workflow with a different `if` on `fast`: the same list of tests, a tier that runs elsewhere."""
    wf = _load()
    wf["jobs"]["fast"]["if"] = condition
    return wf


def _on_edited(edit) -> dict:
    """The shipped workflow with `edit` applied to its parsed `on:` mapping."""
    wf = _load()
    edit(_triggers(wf))
    return wf


def _event_deleted(event: str) -> dict:
    """The shipped workflow with one event removed from `on:`: the job's `if` is never reached for it."""
    def edit(events: dict) -> None:
        events.pop(event)
    return _on_edited(edit)


def _push_edited(filters: dict) -> dict:
    """The shipped workflow with `on.push` replaced by `filters`: what a narrowed push trigger looks like."""
    def edit(events: dict) -> None:
        events["push"] = filters
    return _on_edited(edit)


def _pull_request_edited(filters: dict) -> dict:
    """The shipped workflow with a filter on `on.pull_request`: the unfiltered trigger, narrowed."""
    def edit(events: dict) -> None:
        events["pull_request"] = filters
    return _on_edited(edit)


def _prefixed(prefix: str) -> dict:
    """The shipped workflow with `prefix` put before the guard's own command: a command that runs first.

    The step's `run:` is YAML's folded scalar, so this is one line: `cd .; python -m pytest ...` is the shape a
    step uses to set its directory, and the `cd` runs before the guard rather than after it.
    """
    wf = _load()
    step = _guard_step(wf)
    step["run"] = f"{prefix}{step['run'].lstrip()}"
    return wf


def _conditioned(operator: str) -> dict:
    """The shipped workflow with the guard made one branch of a condition: `cond <operator> <guard>`.

    The condition is a plain command that can succeed (`test -f .cache/warm`), which is what makes the `||` shape
    green without the guard: the left side runs, nothing fails, and the guard never runs.
    """
    return _prefixed(f"{PLANT_CONDITION} {operator} ")


def _on_shorthand(events) -> dict:
    """The shipped workflow with `on:` written as GitHub's shorthand: one event named, or a list of them.

    YAML reads the `on` key as the boolean True, so the mapping is replaced under that key: the same triggers a
    file may spell as `on: push` or `on: [push, pull_request]` instead of as a mapping with filters.
    """
    wf = _load()
    wf[True] = events
    return wf


def _guard_with_continue_on_error() -> dict:
    """The shipped workflow with ``continue-on-error: true`` set on the guard's step."""
    wf = _load()
    _guard_step(wf)["continue-on-error"] = True
    return wf


def _timeouts_lowered() -> dict:
    """The shipped workflow with the fast, release and publish timeout-minutes lowered by one."""
    wf = _load()
    for name in ("fast", "release", "publish"):
        wf["jobs"][name]["timeout-minutes"] -= 1
    return wf


def _presence_step_removed() -> dict:
    """The shipped workflow with the "a skip would be a lie" presence assertion step removed."""
    wf = _load()
    wf["jobs"]["full"]["steps"] = [s for s in wf["jobs"]["full"]["steps"]
                                   if SKIP_WOULD_BE_A_LIE not in str(s.get("name", ""))]
    return wf


def _toolchain_presence_step_removed(toolchain: str) -> dict:
    """The shipped workflow with one toolchain's "a skip would be a lie" presence step removed."""
    wf = _load()
    wf["jobs"]["full"]["steps"] = [s for s in wf["jobs"]["full"]["steps"]
                                   if not (SKIP_WOULD_BE_A_LIE in str(s.get("name", ""))
                                           and str(s.get("name", "")).startswith(toolchain))]
    return wf


def _runtime_presence_step_removed(label: str | None = None) -> dict:
    """The shipped workflow with one runtime "a skip would be a lie" step removed, or all when label is None."""
    wf = _load()
    wf["jobs"]["full"]["steps"] = [s for s in wf["jobs"]["full"]["steps"]
                                   if not (SKIP_WOULD_BE_A_LIE in str(s.get("name", ""))
                                           and (label is None or str(s.get("name", "")).startswith(label)))]
    return wf


def _py314_job_removed() -> dict:
    """The shipped workflow with the 3.14 PEP758 job removed."""
    wf = _load()
    del wf["jobs"]["py314"]
    return wf


def _fast_download_added() -> dict:
    """The shipped workflow with an unpinned download added to the fast tier."""
    wf = _load()
    wf["jobs"]["fast"]["steps"].append(
        {"name": "Fetch an unpinned archive", "run": "curl -fsSL https://example.com/tool.bin -o tool.bin"})
    return wf


def _lockstep_step_removed() -> dict:
    """The shipped workflow with the lockstep backstop step removed."""
    wf = _load()
    wf["jobs"]["fast"]["steps"] = [s for s in wf["jobs"]["fast"]["steps"]
                                   if str(s.get("name", "")) != LOCKSTEP_STEP]
    return wf


def _lockstep_script_neutered() -> dict:
    """The shipped workflow with the lockstep step's script replaced by a no-op, so the gate never runs."""
    wf = _load()
    for s in wf["jobs"]["fast"]["steps"]:
        if str(s.get("name", "")) == LOCKSTEP_STEP:
            s["run"] = "python3 -c 'pass'"
    return wf


def _lockstep_before_capability_map() -> dict:
    """The shipped workflow with the lockstep step moved before the capability-map report."""
    wf = _load()
    steps = wf["jobs"]["fast"]["steps"]
    lock = next(i for i, s in enumerate(steps) if str(s.get("name", "")) == LOCKSTEP_STEP)
    step = steps.pop(lock)
    cap = next(i for i, s in enumerate(steps) if str(s.get("name", "")) == CAPABILITY_MAP_STEP)
    steps.insert(cap, step)
    return wf


def _lockstep_after_fast_tests() -> dict:
    """The shipped workflow with the lockstep step moved after Fast tests."""
    wf = _load()
    steps = wf["jobs"]["fast"]["steps"]
    lock = next(i for i, s in enumerate(steps) if str(s.get("name", "")) == LOCKSTEP_STEP)
    step = steps.pop(lock)
    fast = next(i for i, s in enumerate(steps) if str(s.get("name", "")) == "Fast tests")
    steps.insert(fast + 1, step)
    return wf


#: One spelling per planted shape, written once. The planted family and `REPLAY` build their cases from these,
#: so a plant and the row that replays it cannot drift into covering two different faults while both pass.
PLANT_TAILS = ("|| true", "|| :", "|| echo guard-ran", "|| /bin/true", "|| sleep 0")
PLANT_PIPE = "| tee fast-tests.log"
PLANT_KEYWORD = "-k 'not no_private_paths'"
PLANT_IGNORES = (FAST_TIER_GUARD, FAST_TIER_GUARD.split("/")[0], FAST_TIER_GUARD.split("/")[0] + "/")
PLANT_INVERTED = "github.event_name != 'push' && github.event_name != 'pull_request'"
PLANT_INVERTED_NOT = "!(github.event_name == 'push' || github.event_name == 'pull_request')"
#: A tag filter that names `v*` as a family without covering it: `v1.*` matches the one tag a single sample would
#: have used, and drops every v2 tag -- the claim true of one sample and false of the family a year later.
PLANT_TAG_FILTER = "v1.*"
#: A `push` written as a value where a set of filters belongs: nothing about what it admits can be read.
PLANT_PUSH_VALUE = "main"
#: A command that runs before the guard's: not a tail on the guard, so it hides nothing and is not a fault.
PLANT_LEADING = "cd .; "
#: The condition the guard is put behind, and the two operators a shell puts it behind: `test -f .cache/warm ||`
#: leaves the step green whenever the cache is warm and the guard never ran, and `test -f .cache/warm &&` is the
#: same claim from the other side -- the guard runs only when the condition decides it does. Both are reported,
#: because neither makes the guard the command the step runs: a failed condition is not a failure `bash -e` stops
#: the step on when the line is not the step's last, and the pin cannot see whether it is.
PLANT_CONDITION = "test -f .cache/warm"
PLANT_OPERATORS = ("||", "&&")
#: Three `if`s this cannot parse, which must be reported rather than admitted: one that ends where a value
#: belongs, one that never closes its parenthesis, and one that carries text past the end of its expression (a
#: comment folded into a block scalar, whose words are tokens to this and a syntax error to GitHub).
PLANT_TRUNCATED = "github.event_name =="
PLANT_UNCLOSED = "(github.event_name == 'push' || github.event_name == 'pull_request'"
PLANT_TRAILING = "github.event_name == 'push' || github.event_name == 'pull_request' # every push"


def _planted_fast_tier_faults():
    """One workflow per fault: the guard in no tier at all, a tier that is not the one a push reaches, a list that
    names a file the tree no longer holds, a tier that runs no tests, and the shapes in which a green step hides a
    guard it does not run -- a step that succeeds whatever it ran, by a tail or by a pipe, a guard behind a
    condition (`||` or `&&`), a `-k` that drops the file, an `--ignore` of the file or of its directory, an `if`
    that names both events and admits neither, an `if` this cannot parse, and an `on:` that does not admit the
    events at all."""
    wf = _load()
    del wf["jobs"]["fast"]
    yield wf, "no fast job"

    # The blocking case as it stood: the file in the tree and named in no job's test list.
    wf = _load()
    for step in wf["jobs"]["fast"]["steps"]:
        if "pytest" in str(step.get("run", "")):
            step["run"] = str(step["run"]).replace(FAST_TIER_GUARD, "tests/test_rules.py")
    yield wf, f"fast does not run {FAST_TIER_GUARD}"

    # Weekly only: the guard is in a tier a push never reaches.
    yield _guarded_by("github.event_name == 'schedule'"), TRIGGER_PROBLEM

    # A file renamed without the list: the tier would still be green with the guard gone.
    wf = _load()
    for step in wf["jobs"]["fast"]["steps"]:
        if "pytest" in str(step.get("run", "")):
            step["run"] = str(step["run"]) + " tests/test_no_private_paths.py"
    yield wf, "fast names tests/test_no_private_paths.py, which does not exist"

    wf = _load()
    wf["jobs"]["fast"]["steps"] = [s for s in wf["jobs"]["fast"]["steps"]
                                   if "pytest" not in str(s.get("run", ""))]
    yield wf, "fast runs no pytest"

    # The guard's step passing whatever it ran: the file named, the job green, the gate gone. One class -- a tail
    # that does not exit nonzero -- so the five spellings are five plants of one rule, not five rules.
    for tail in PLANT_TAILS:
        yield _veiled(tail), f"fast's guard step ends in `{tail}`, so it passes whatever it ran"
    yield _veiled(PLANT_PIPE), f"fast's guard step pipes the guard's status away (`{PLANT_PIPE}`)"

    # The guard on the right-hand side of a condition: what the step's status is, then, is the condition's, so the
    # step can finish without running the guard at all. One rule for both operators -- the guard is not the command
    # the step runs -- so the two spellings are two plants of it, not two rules.
    for operator in PLANT_OPERATORS:
        yield _conditioned(operator), (f"fast's guard step makes the guard conditional "
                                       f"(`{PLANT_CONDITION} {operator}`), so the step can finish without running it")

    # pytest's own two ways of collecting nothing from a named file: a keyword expression that negates it, and an
    # `--ignore` naming it or the directory above it.
    yield _veiled(PLANT_KEYWORD), f"fast's `-k` expression drops {FAST_TIER_GUARD}"
    for pattern in PLANT_IGNORES:
        yield _veiled(f"--ignore={pattern}"), f"fast's `--ignore` names {FAST_TIER_GUARD} or its directory"

    # Both events named and neither admitted: what a test that looked for the words would read as "both".
    for condition in (PLANT_INVERTED, PLANT_INVERTED_NOT):
        yield _guarded_by(condition), TRIGGER_PROBLEM

    # An `if` this cannot parse. Reported, because the alternative is admitting a trigger nobody read: with the
    # unparseable branch returning True instead, `github.event_name ==` was read as "runs on both".
    for condition in (PLANT_TRUNCATED, PLANT_UNCLOSED, PLANT_TRAILING):
        yield _guarded_by(condition), TRIGGER_PROBLEM

    # The workflow's `on:` is upstream of the job's `if`: a filter there drops the run before any condition is
    # read, so a `fast` whose `if` admits both events can still run in no pull request and in no push.
    yield _event_deleted("push"), NO_PUSH
    yield _event_deleted("pull_request"), NO_PULL_REQUEST
    yield _pull_request_edited({"branches": [MAIN]}), PULL_REQUEST_FILTERED
    yield _pull_request_edited({"types": ["opened"]}), PULL_REQUEST_FILTERED
    yield _push_edited({"branches": ["release"], "tags": ["v*"]}), PUSH_BRANCH
    yield _push_edited({"branches": ["**", f"!{MAIN}"], "tags": ["v*"]}), PUSH_BRANCH
    yield _push_edited({"branches-ignore": [MAIN], "tags": ["v*"]}), PUSH_BRANCH_IGNORED
    yield _push_edited({"branches": [MAIN]}), PUSH_NO_V_TAG
    yield _push_edited({"branches": [MAIN], "tags": [PLANT_TAG_FILTER]}), PUSH_NO_V_TAG
    yield _push_edited({"tags": ["v*"]}), PUSH_NO_BRANCH
    yield _push_edited({"branches": [MAIN], "tags": ["v*"], "paths": ["src/**"]}), PUSH_PATHS
    yield _push_edited(PLANT_PUSH_VALUE), PUSH_NOT_FILTERS
    # The same events in GitHub's shorthand: `on: push` names one event and drops every pull request, and
    # `on: pull_request` drops every push. Neither is a mapping, and both are read rather than raised on.
    yield _on_shorthand("push"), NO_PULL_REQUEST
    yield _on_shorthand(["pull_request"]), NO_PUSH

    # A guard step set `continue-on-error: true`: the guard runs, fails, and the job stays green.
    yield _guard_with_continue_on_error(), CONTINUE_ON_ERROR

    # The lockstep backstop: a step deleted, its script neutered, or the step moved out of its ordered slot.
    yield _lockstep_step_removed(), LOCKSTEP_MISSING
    yield _lockstep_script_neutered(), LOCKSTEP_NOT_RUN
    yield _lockstep_before_capability_map(), LOCKSTEP_ORDER_AFTER
    yield _lockstep_after_fast_tests(), LOCKSTEP_ORDER_BEFORE


def test_a_tail_that_re_raises_is_not_a_fault():
    """`|| exit 1` keeps a failing guard failing, in each spelling a `run:` step uses for it.

    The whole tails class is "a tail that does not exit nonzero": these are the same shape with the failure
    re-raised, so a pin that reported them would be a false alarm on a gate that holds.
    """
    for tail in ("|| exit 1", "|| false", "|| { echo the guard failed; exit 1; }"):
        assert fast_tier_problems(_veiled(tail)) == [], f"`{tail}` keeps the status and must not be reported"


def test_the_fast_tier_checks_fire_on_planted_faults():
    for wf, expected in _planted_fast_tier_faults():
        assert fast_tier_problems(wf) == [expected]


def _planted_publish_faults():
    """One workflow per fault, each breaking exactly the property its expected message names."""
    wf = _load()
    del wf["jobs"]["publish"]
    yield wf, "no publish job"

    # No dispatch input at all: the job is unreachable.
    wf = _load()
    del _triggers(wf)["workflow_dispatch"]["inputs"]["publish_tag"]
    yield wf, "no publish_tag dispatch input"

    # Reachable by a tag push or an ordinary dispatch, not only by naming a tag.
    wf = _load()
    wf["jobs"]["publish"]["if"] = "always()"
    yield wf, "publish is not limited to an explicit dispatch input"

    # Waiting for `full` is what leaves a tag stuck in the first place.
    wf = _load()
    wf["jobs"]["publish"]["needs"] = "full"
    yield wf, "publish waits for full: it is the way out when full cannot finish"

    # A stored token is exactly what this path exists to remove.
    wf = _load()
    wf["jobs"]["publish"]["steps"].append({"with": {"password": "${{ secrets.PYPI_TOKEN }}"}})
    yield wf, "publish uses a stored secret"

    wf = _load()
    wf["jobs"]["publish"]["permissions"]["packages"] = "write"
    yield wf, "publish permissions ['contents', 'id-token', 'packages']"

    wf = _load()
    wf["jobs"]["publish"]["environment"]["name"] = "release"
    yield wf, "publish does not run under the pypi environment"

    # A dispatch on a tag's ref would run `full` and then `release` as well as `publish`.
    wf = _load()
    wf["jobs"]["full"]["if"] = "github.event_name == 'workflow_dispatch' || startsWith(github.ref, 'refs/tags/v')"
    yield wf, "full also runs on a publish dispatch"

    wf = _load()
    for step in wf["jobs"]["publish"]["steps"]:
        (step.get("with") or {}).pop("ref", None)
    yield wf, "publish does not check out the tag it was given"

    wf = _load()
    wf["jobs"]["publish"]["steps"] = [s for s in wf["jobs"]["publish"]["steps"]
                                      if not str(s.get("uses", "")).startswith(PUBLISH_ACTION)]
    yield wf, "publish does not use the PyPI publisher action"

    wf = _load()
    for step in wf["jobs"]["publish"]["steps"]:
        (step.get("with") or {}).pop("skip-existing", None)
    yield wf, "publish does not skip a version already on PyPI"

    wf = _load()
    wf["jobs"]["publish"]["steps"] = [s for s in wf["jobs"]["publish"]["steps"]
                                      if "python -m build --wheel" not in str(s.get("run", ""))]
    yield wf, "publish does not build the wheel from that tag"

    wf = _load()
    wf["jobs"]["publish"]["steps"] = [s for s in wf["jobs"]["publish"]["steps"]
                                      if "pip install dist/*.whl" not in str(s.get("run", ""))]
    yield wf, "publish does not smoke the wheel in a fresh venv"

    wf = _load()
    wf["jobs"]["publish"]["steps"] = [s for s in wf["jobs"]["publish"]["steps"]
                                      if '"v$v"' not in str(s.get("run", ""))]
    yield wf, "publish does not check the tag against the package version"

    wf = _load()
    for step in wf["jobs"]["publish"]["steps"]:
        if "gh release upload" in str(step.get("run", "")):
            step["run"] = "echo nothing to do"
    yield wf, "publish does not add the wheel to the release it verified"


def test_the_publish_path_checks_fire_on_planted_faults():
    for wf, expected in _planted_publish_faults():
        assert publish_path_problems(wf) == [expected]


# ---------------------------------------------------------------------------------------- the replay (Rule 12)

def _trap(*parts: str) -> str:
    """A line of this file, spelled from parts.

    Written out in full the needle would appear twice -- once in the line it disables and once in ``MUTATIONS``
    below -- and the replay would then replace the table entry instead of the line, proving nothing about the pin.
    """
    return "".join(parts)


#: The planted workflows the replay drives. Each is built from the shipped workflow by the same helper, from the
#: same literals, that the planted-fault family uses, so a row cannot drift from the case it claims to cover.
REPLAY = {
    "veiled-with-true": lambda: _veiled(PLANT_TAILS[0]),
    "veiled-with-echo": lambda: _veiled(PLANT_TAILS[2]),
    "veiled-with-absolute-true": lambda: _veiled(PLANT_TAILS[3]),
    "veiled-with-sleep": lambda: _veiled(PLANT_TAILS[4]),
    "piped-through-tee": lambda: _veiled(PLANT_PIPE),
    "guarded-by-or": lambda: _conditioned(PLANT_OPERATORS[0]),
    "guarded-by-and": lambda: _conditioned(PLANT_OPERATORS[1]),
    "keyworded-out": lambda: _veiled(PLANT_KEYWORD),
    "ignored-file": lambda: _veiled(f"--ignore={PLANT_IGNORES[0]}"),
    "ignored-directory": lambda: _veiled(f"--ignore={PLANT_IGNORES[1]}"),
    "inverted-trigger": lambda: _guarded_by(PLANT_INVERTED),
    "truncated-trigger": lambda: _guarded_by(PLANT_TRUNCATED),
    "trailing-token-trigger": lambda: _guarded_by(PLANT_TRAILING),
    "push-deleted": lambda: _event_deleted("push"),
    "pull-request-deleted": lambda: _event_deleted("pull_request"),
    "pull-request-filtered": lambda: _pull_request_edited({"branches": [MAIN]}),
    "push-drops-main": lambda: _push_edited({"branches": ["release"], "tags": ["v*"]}),
    "push-main-ignored": lambda: _push_edited({"branches-ignore": [MAIN], "tags": ["v*"]}),
    "push-tags-dropped": lambda: _push_edited({"branches": [MAIN]}),
    "push-v1-tags-only": lambda: _push_edited({"branches": [MAIN], "tags": [PLANT_TAG_FILTER]}),
    "push-tags-only": lambda: _push_edited({"tags": ["v*"]}),
    "push-paths": lambda: _push_edited({"branches": [MAIN], "tags": ["v*"], "paths": ["src/**"]}),
    "push-not-filters": lambda: _push_edited(PLANT_PUSH_VALUE),
    "continue-on-error-on-the-guard": lambda: _guard_with_continue_on_error(),
    "tier-timeouts-lowered": lambda: _timeouts_lowered(),
    "presence-step-removed": lambda: _presence_step_removed(),
    "go-presence-step-removed": lambda: _toolchain_presence_step_removed("Go"),
    "java-presence-step-removed": lambda: _toolchain_presence_step_removed("Java"),
    "dx-skip-stdio-step-removed": lambda: _runtime_presence_step_removed("DX_SKIP_STDIO is never set"),
    "posix-fcntl-step-removed": lambda: _runtime_presence_step_removed("POSIX and fcntl are present"),
    "cpython-gil-step-removed": lambda: _runtime_presence_step_removed(
        "Python is CPython 3.12 with the GIL and opcode events"),
    "py314-job-removed": lambda: _py314_job_removed(),
    "fast-download-added": lambda: _fast_download_added(),
    "lockstep-step-deleted": lambda: _lockstep_step_removed(),
    "lockstep-script-neutered": lambda: _lockstep_script_neutered(),
}

#: Rule 12's replay: (the line that reports the fault, the same line with the report dropped, the planted workflow
#: it is reported on). Each row proves both halves -- that the shipped pin reports the shape, and that this one
#: line is what reports it, so the list of shapes cannot rot into prose.
MUTATIONS = {
    # a step ending in `|| true` succeeds whatever it ran: not read as one, the shape passes.
    "exit-status-tail": (
        _trap("tail = _TAIL", ".search(after)"),
        "tail = None",
        "veiled-with-true",
    ),
    # the same class, three spellings of it that the old rule did not hold: `|| echo ...` exits 0, `|| /bin/true`
    # is a path to the same builtin, and `|| sleep 0` ran a command whose status is 0.
    "echo-status-tail": (
        _trap("tail = _TAIL", ".search(after)"),
        "tail = None",
        "veiled-with-echo",
    ),
    "absolute-true-status-tail": (
        _trap("tail = _TAIL", ".search(after)"),
        "tail = None",
        "veiled-with-absolute-true",
    ),
    "sleep-status-tail": (
        _trap("tail = _TAIL", ".search(after)"),
        "tail = None",
        "veiled-with-sleep",
    ),
    # the same swallowed status in a pipeline: not read as one, `| tee` keeps a failing guard green.
    "piped-status": (
        _trap("pipe = _PIPED", ".search(line)"),
        "pipe = None",
        "piped-through-tee",
    ),
    # the guard on the right-hand side of a condition: read from the guard's path alone, the condition in front of
    # it is not seen, and a step that passes whenever the condition holds runs no guard at all.
    "guard-behind-or-not-read": (
        _trap("condition = _condition_before(", "before)"),
        "condition = None",
        "guarded-by-or",
    ),
    # the same line under `&&`: the guard runs only when the condition decides it does, so a step can finish
    # without it and nothing else in the pin says so.
    "guard-behind-and-not-read": (
        _trap("condition = _condition_before(", "before)"),
        "condition = None",
        "guarded-by-and",
    ),
    # a `-k 'not <word>'` that drops the guard: accepted as an ordinary keyword expression, the shape passes.
    "keyword-deselects-the-guard": (
        _trap("_keyword_deselects(_keyword_expressions(words), ", "FAST_TIER_GUARD)"),
        "False",
        "keyworded-out",
    ),
    # an `--ignore` naming the guard: accepted as an ordinary pytest option, the shape passes.
    "ignore-names-the-guard": (
        _trap("_ignored(_ignore_patterns(words), ", "FAST_TIER_GUARD)"),
        "False",
        "ignored-file",
    ),
    # the directory branch of the same check: `--ignore=tests` is the guard's directory, not a tree beside it.
    "ignore-names-a-directory": (
        _trap("target.startswith(", 'path + "/")'),
        "False",
        "ignored-directory",
    ),
    # the rule this replaces: with the two words searched for instead of the `if` parsed, a condition that admits
    # neither event passes as one that admits both.
    "trigger-not-parsed": (
        _trap("admits(trigger, event) is True ", "for event in TRIGGERS"),
        "event in trigger for event in TRIGGERS",
        "inverted-trigger",
    ),
    # an `if` this cannot parse: with the unreadable branch answering True instead of None, `github.event_name ==`
    # is admitted -- read as a tier that runs on both events -- where the shipped pin reports it.
    "unreadable-condition-admitted": (
        _trap("except _Unreadable:", "\n        return None"),
        "except _Unreadable:\n        return True",
        "truncated-trigger",
    ),
    # text past the end of the expression: without the end-of-input check, the prefix before the comment parses
    # and is admitted for every event, so a condition nobody can read passes as one that runs on both.
    "expression-end-not-checked": (
        _trap("return result if pos == len(tokens)", " and isinstance(result, bool) else None"),
        "return result if isinstance(result, bool) else None",
        "trailing-token-trigger",
    ),
    # `on:` is read and not assumed: one row per report line of this family, since with it dropped the event it
    # names reaches `fast` unchecked. A pull request deleted or filtered, and a push deleted, narrowed by branch,
    # by tag or by path, or written as a value, are the same hole. The job's own `if`, read after them, is the
    # last report of the family.
    "trigger-problem-not-read": (
        _trap("problems.append(", "TRIGGER_PROBLEM)"), "pass", "inverted-trigger"),
    "push-trigger-not-read": (_trap("problems.append(", "NO_PUSH)"), "pass", "push-deleted"),
    "pull-request-trigger-not-read": (
        _trap("problems.append(", "NO_PULL_REQUEST)"), "pass", "pull-request-deleted"),
    "pull-request-filter-not-read": (
        _trap("problems.append(", "PULL_REQUEST_FILTERED)"), "pass", "pull-request-filtered"),
    "push-branch-not-read": (_trap("problems.append(", "PUSH_BRANCH)"), "pass", "push-drops-main"),
    # the `branches-ignore` branch of the same claim: `branches-ignore: [main]` excludes the branch the docstring
    # names, and no `branches` is there to match it, so the line above does not answer for it.
    "push-ignored-branch-not-read": (
        _trap("problems.append(", "PUSH_BRANCH_IGNORED)"), "pass", "push-main-ignored"),
    "push-v-tag-not-read": (_trap("problems.append(", "PUSH_NO_V_TAG)"), "pass", "push-tags-dropped"),
    # the tag filter measured on one tag instead of the family: `v1.*` matches it and drops every v2 tag, so the
    # claim is true of the one sample and false of the tags the docstring says reach the tier.
    "tag-family-not-measured": (
        _trap("all(_covers(tags, tag) ", "for tag in V_TAGS)"),
        "_covers(tags, V_TAGS[0])",
        "push-v1-tags-only",
    ),
    # a `tags`-only push admits no branch: with its report dropped, a push to `main` reaches no tier.
    "push-no-branch-not-read": (
        _trap("problems.append(", "PUSH_NO_BRANCH)"), "pass", "push-tags-only"),
    "push-paths-not-read": (_trap("problems.append(", "PUSH_PATHS)"), "pass", "push-paths"),
    # a `push` written as a value: with it admitted as "no filters", nothing about what it admits is read.
    "push-value-not-read": (
        _trap("return [PUSH_NOT", "_FILTERS]"), "return []", "push-not-filters"),
    # a step or its job marked `continue-on-error: true`: the guard fails and the job stays green; the row drops
    # the reading, so the planted shape passes and the bypass is not reported.
    "continue-on-error-on-the-leak-gate": (
        _trap("    return value is True or str(value).strip().lower() ", '== "true"\n'),
        "    return False\n",
        "continue-on-error-on-the-guard",
    ),
    # fast, release and publish timeouts asserted as numbers: lowering each must redden the check; the row drops
    # the comparison, so the lowered workflow passes and the numbers are not a gate.
    "fast-release-publish-timeouts-unasserted": (
        _trap("        if timeout < needed", ":\n"),
        "        if False:   # mutation: a lowered tier timeout is not reported\n",
        "tier-timeouts-lowered",
    ),
    # a skipped test counted as a pass: the "a skip would be a lie" presence assertion gone leaves the full job
    # unable to prove the toolchain it skips on; dropping the report lets that workflow pass.
    "skip-marker-counted-as-a-pass": (
        _trap("        problems.append(", "TOOLCHAIN_PRESENCE_MISSING)\n"),
        "        pass  # mutation: a missing presence assertion is counted as a pass\n",
        "presence-step-removed",
    ),
    # the same class for the Go and Java toolchains the full job also skips on: with the per-toolchain report
    # dropped, a workflow missing only that toolchain's presence step passes as if it were there.
    "go-toolchain-presence-unasserted": (
        _trap("            problems.append(",
              'f"full has no {toolchain} toolchain presence assertion step: a skipped test would pass")\n'),
        "            pass  # mutation: a missing Go presence assertion is not reported\n",
        "go-presence-step-removed",
    ),
    "java-toolchain-presence-unasserted": (
        _trap("            problems.append(",
              'f"full has no {toolchain} toolchain presence assertion step: a skipped test would pass")\n'),
        "            pass  # mutation: a missing Java presence assertion is not reported\n",
        "java-presence-step-removed",
    ),
    # a network call added to the fast tier: dropping the report lets an unpinned download into the tier.
    "network-call-added-to-the-fast-tier": (
        _trap("            problems.append(",
              'f"fast makes a network call it does not pin: `{line.strip()}`")\n'),
        "            pass  # mutation: a download added to the fast tier is not reported\n",
        "fast-download-added",
    ),
    # a skipped test counted as a pass: each runtime precondition's presence assertion gone leaves the full job
    # unable to prove the precondition its tests skip on; dropping the report lets that workflow pass.
    "dx-skip-stdio-presence-unasserted": (
        _trap("            problems.append(",
              'f"full has no {label!r} presence assertion step: a skipped test would pass")\n'),
        "            pass  # mutation: a missing DX_SKIP_STDIO presence assertion is not reported\n",
        "dx-skip-stdio-step-removed",
    ),
    "posix-fcntl-presence-unasserted": (
        _trap("            problems.append(",
              'f"full has no {label!r} presence assertion step: a skipped test would pass")\n'),
        "            pass  # mutation: a missing POSIX/fcntl presence assertion is not reported\n",
        "posix-fcntl-step-removed",
    ),
    "cpython-gil-presence-unasserted": (
        _trap("            problems.append(",
              'f"full has no {label!r} presence assertion step: a skipped test would pass")\n'),
        "            pass  # mutation: a missing CPython/GIL presence assertion is not reported\n",
        "cpython-gil-step-removed",
    ),
    # the PEP758 tests skip on 3.12; without the 3.14 job they never run.
    "pep758-job-unasserted": (
        _trap("        problems.append(", '"no py314 job runs the PEP758 tests that Python 3.12 skips")\n'),
        "        pass  # mutation: a missing py314 job is not reported\n",
        "py314-job-removed",
    ),
    # a landing backstop step deleted leaves the tier green with no trailer gate; dropping the report lets the
    # planted workflow pass.
    "lockstep-step-deleted": (
        _trap("return [LOCKSTEP_", "MISSING]"),
        "return []  # mutation: a missing lockstep backstop is not reported\n",
        "lockstep-step-deleted",
    ),
    # the script neutered (the step runs a no-op instead) is the same hole; the row drops the report that reads it.
    "lockstep-script-neutered": (
        _trap("problems.append(", "LOCKSTEP_NOT_RUN)"),
        "pass  # mutation: a neutered lockstep script is not reported\n",
        "lockstep-script-neutered",
    ),
}

#: The other direction: the shapes the pin must not report, and the line that decides each. A pin that reported
#: these would be a false alarm on a gate that holds, so the allowance is as load-bearing as the report.
ALLOWANCES = {
    # `|| exit 1` re-raises the guard's failure: the tail does not hide the status, and must not be reported.
    "tail-that-re-raises": (
        _trap("_RE_RAISES.search(tail", ".group(1))"),
        "False",
        lambda: _veiled("|| exit 1"),
    ),
    # an `--ignore` of a tree the guard is not in (`build`) leaves it collected: not a fault either.
    "ignore-of-another-tree": (
        _trap("or fnmatch.fnmatch(", "target, path)"),
        "or True",
        lambda: _veiled("--ignore=build"),
    ),
    # a `cd X;` before the guard's command is a command that runs first, not a tail on the guard: it cannot
    # replace the guard's status, so reporting it would be a false alarm on the shape a step sets its directory
    # with. The guard's own command begins at the last `;` before its path, and that is where the tail is read
    # from; read from the start of the line instead, a leading `cd` is reported as a tail. A condition in front of
    # the guard is not this shape and is not an allowance: `cd X && python -m pytest ...` puts the guard behind a
    # condition like `||` does, so it is reported as one, and `;` is the spelling this holds.
    "leading-command-before-the-guard": (
        _trap("_TAIL.search(", "after)"),
        "_TAIL.search(line)",
        lambda: _prefixed(PLANT_LEADING),
    ),
    # a `||` inside the command that runs first is that command's condition, not the guard's: a step may run a
    # setup command that is allowed to fail and then the guard, whose status is then the step's. Read from the
    # start of the line instead of from the last `;`, the `||` before the guard's path would be read as the
    # guard's own condition, and a step that holds the gate would be reported.
    "condition-in-the-command-that-runs-first": (
        _trap('return line[line.rfind(";", 0, path)', " + 1:]"),
        "return line",
        lambda: _prefixed(f"{PLANT_CONDITION} || true; "),
    ),
    # `on: [push, pull_request]` is a valid spelling of the shipped triggers, not a mapping of filters: read as
    # the mapping it abbreviates, so the pin holds it instead of raising on it.
    "on-shorthand": (
        _trap("return {str(event): None ", "for event in events}"),
        "return {}",
        lambda: _on_shorthand(["push", "pull_request"]),
    ),
}


def _mutant(needle: str, replacement: str) -> types.ModuleType:
    """This pin with one line disabled, importable enough to run its checks."""
    source = Path(__file__).read_text()
    assert source.count(needle) == 1, f"the mutation's line is gone or ambiguous: {needle!r}"
    module = types.ModuleType("ci_workflow_mutant")
    module.__file__ = str(Path(__file__).resolve())
    exec(compile(source.replace(needle, replacement, 1), module.__file__, "exec"), module.__dict__)
    return module


#: Rows whose check is not ``fast_tier_problems``. The timeout row drives ``tier_timeout_problems``, the skip row
#: ``toolchain_presence_problems`` and the network row ``fast_network_problems``; every other row drives the fast
#: tier's own check.
ROW_CHECKS = {
    "fast-release-publish-timeouts-unasserted": "tier_timeout_problems",
    "skip-marker-counted-as-a-pass": "toolchain_presence_problems",
    "go-toolchain-presence-unasserted": "toolchain_presence_problems",
    "java-toolchain-presence-unasserted": "toolchain_presence_problems",
    "dx-skip-stdio-presence-unasserted": "runtime_presence_problems",
    "posix-fcntl-presence-unasserted": "runtime_presence_problems",
    "cpython-gil-presence-unasserted": "runtime_presence_problems",
    "pep758-job-unasserted": "runtime_presence_problems",
    "network-call-added-to-the-fast-tier": "fast_network_problems",
}


@pytest.mark.parametrize("name", sorted(MUTATIONS))
def test_each_mutation_flips_the_verdict_it_names(name):
    """The line is load-bearing: the shipped pin reports the planted workflow, and with that line gone it passes."""
    needle, replacement, fixture = MUTATIONS[name]
    wf = REPLAY[fixture]()
    check_name = ROW_CHECKS.get(name, "fast_tier_problems")
    check = globals()[check_name]
    assert check(wf) != [], f"{fixture} is not reported as the fault it is"
    mutant = _mutant(needle, replacement)
    mutant_check = getattr(mutant, check_name)
    assert mutant_check(wf) == [], \
        f"{name}: with {needle!r} disabled, {fixture} passes, so the mutation is not the trap"


@pytest.mark.parametrize("name", sorted(ALLOWANCES))
def test_each_allowance_flips_the_verdict_it_names(name):
    """An allowance is a gate too: the shipped pin passes the shape, and with the line gone it reports it."""
    needle, replacement, fixture = ALLOWANCES[name]
    wf = fixture()
    assert fast_tier_problems(wf) == [], f"{name}: the shipped pin reports a shape it must pass"
    mutant = _mutant(needle, replacement)
    assert mutant.fast_tier_problems(wf) != [], \
        f"{name}: with {needle!r} disabled the shape still passes, so nothing holds the allowance"


def test_every_replayed_shape_has_one_mutation_row():
    """`REPLAY` and `MUTATIONS` are kept in step -- and that is the whole claim.

    A fixture no row drives is a shape nobody watched fail, and a row naming a fixture `REPLAY` does not hold
    would fail in the row test with a `KeyError` instead of saying so here. What this does not claim is that
    every *planted* shape has a row: the family carries more shapes than the table drives -- an unclosed
    parenthesis, the `|| :` spelling, a `pull_request` filtered by `types`, a `push` narrowed by `branches: ['**',
    '!main']` and `fast` running no pytest among them -- so those are held by their plant, and by nothing that
    shows the line load-bearing. The last assert keeps that sentence true as either side grows.
    """
    driven = [row[2] for row in MUTATIONS.values()]
    unnamed = sorted(set(driven) - set(REPLAY))
    assert unnamed == [], f"rows driving no shape in REPLAY: {unnamed}"
    undriven = sorted(set(REPLAY) - set(driven))
    assert undriven == [], f"shapes with no replay row: {undriven}"
    planted = sum(1 for _ in _planted_fast_tier_faults())
    assert len(MUTATIONS) < planted, "the family holds more shapes than the table drives, or it does not"

