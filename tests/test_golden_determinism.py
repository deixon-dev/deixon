"""The golden slice set a store records is the one its recorded input derives, and nothing else moves it.

The guard compares slice identity, so a set that moved while the code stood still would report phantom changes
on every run. Three things could move it without the code: the order a run happens in, the derivation cache,
and the hash seed. Each is measured here on one tree: two approvals, a warm cache and a cold one, a store
written beside the code the way this repository writes one, and two processes under different seeds must all
record the same slice ids and the same code hashes.

The store also records what the derivation was given -- ``derivation: {input, engine, interpreter, language}``
-- where ``input`` is a digest of the **exported archive's members**, not a git tree id: a symlink's target, an
attribute, ``export-subst`` and a line-ending rule all move the archive while leaving the tree id equal. The
producer's fields come from the cache entry that served the set, never from the process that read it. A set
that moved under an equal record is refused for a language whose record is complete for that language's
derivation inputs (Python), with the person's yes as the only escape, bound to a digest of the moved ids and
their content; a language whose record is not complete (Java, Go, Node, and any language added later) is written
with a loud line instead. A store approved before the key existed is "not checked", which the run's report says.

"The set moved" has three kinds -- an id added, an id removed, and an id whose **content** changed while its id
stood -- and the last one is a move: an equal record with other content is refused on the same terms, while the
same ids under a record naming **another interpreter** are never compared at all, because the interpreter is one
of the record's four fields. An archive that cannot be read is an unnamed input with its reason, never a name
taken from the part that arrived.

``MUTATIONS`` at the end replays a break of each of those gates through the same fixtures, so a claim that a
test cannot fail is itself tested.
"""

import importlib.metadata
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import textwrap
from pathlib import Path
from types import SimpleNamespace

import pytest

from deixon_engine.facts.contract import LANGUAGES
from deixon_engine.guard import canonical, jit

REPO = Path(__file__).resolve().parents[1]

# two slices with two writers each: the code hashes carry a sorted writer list, so an order that leaks into
# the canonical form shows up in the recorded hashes, not only in the ids
CODE = textwrap.dedent("""\
import threading


class Counter:
    def __init__(self):
        self.val = 0
        self.seen = 0
        self._t = threading.Thread(target=self.incr)
        self._u = threading.Thread(target=self.incr)

    def start(self):
        self._t.start()
        self._u.start()

    def incr(self):
        v = self.val
        self.seen = v
        self.val = v + 1

    def reset(self):
        self.val = 0
        self.seen = 0


class Book:
    def __init__(self):
        self.credits = 0
        self._lock = threading.Lock()
        self._w = threading.Thread(target=self.add)

    def start(self):
        self._w.start()

    def add(self):
        with self._lock:
            self.credits = self.credits + 1

    def clear(self):
        self.credits = 0
""")

# a package the proposer models no slice of at all: the documented hole, pinned by T14
PLAIN = "def add(a, b):\n    return a + b\n"

# a spec the store holds as an accepted property, so an approval exercises the verdict cache
SPEC = textwrap.dedent("""\
    ------------------------------- MODULE Spec -------------------------------
    EXTENDS Naturals

    VARIABLES val

    \\* @code Counter.val
    Init == val = 0
    Next == val' = val
    Spec == Init /\\ [][Next]_val
    TypeOK == val \\in 0..1
    =============================================================================
""")

CFG = "INIT Init\nNEXT Next\nINVARIANT TypeOK\n"

# an active specs-R: no obligations, so the workflow receipt is written and its place in the order observable
SPECS_R = textwrap.dedent("""\
    ------------------------------- MODULE Specs -------------------------------
    EXTENDS Naturals
    VARIABLES x
    Init == x = 0
    Next == x' = x
    Spec == Init /\\ [][Next]_x
    TypeOK == x \\in 0..1
    =============================================================================
""")
SPECS_R_CFG = "INIT Init\nNEXT Next\n"

# the same, with one @req obligation and no carrier: the carry gate must refuse before anything expensive
SPECS_R_REQ = SPECS_R.replace("TypeOK == x", "\\* @req R1\nTypeOK == x")
SPECS_R_REQ_CFG = "INIT Init\nNEXT Next\nINVARIANT TypeOK\n"


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True)


def _commit(repo: Path, message: str, *paths: str) -> None:
    _git(repo, "add", *paths)
    _git(repo, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", message)


def _repo(tmp_path: Path, code: str = CODE, spec: bool = False) -> Path:
    """One tree: a package with the code above, and the ``.deixon/`` state folder an approval writes into."""
    repo = Path(tmp_path)
    (repo / "pkg").mkdir(parents=True)
    (repo / "pkg" / "__init__.py").write_text("")
    (repo / "pkg" / "c.py").write_text(code)
    (repo / ".deixon").mkdir()
    if spec:
        (repo / "pkg" / ".deixon").mkdir()
        (repo / "pkg" / ".deixon" / "Spec.tla").write_text(SPEC)
        (repo / "pkg" / ".deixon" / "Spec.cfg").write_text(CFG)
    _git(repo, "init", "-q")
    _commit(repo, "one", "-A")
    return repo


def _tree(tmp_path: Path, name: str, files: dict[str, str], links: dict[str, str] | None = None,
          gitattributes: str | None = None, info_attributes: str | None = None,
          config: dict[str, str] | None = None) -> Path:
    """A throwaway repository for the naming tests: whole files, symlinks, a root ``.gitattributes``,
    ``.git/info/attributes``, and repo config."""
    repo = Path(tmp_path) / name
    repo.mkdir(parents=True)
    for path, text in files.items():
        p = repo / path
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    if gitattributes is not None:
        (repo / ".gitattributes").write_text(gitattributes)
    _git(repo, "init", "-q")
    for key, value in (config or {}).items():
        _git(repo, "config", key, value)
    for path, target in (links or {}).items():
        p = repo / path
        p.parent.mkdir(parents=True, exist_ok=True)
        os.symlink(target, p)
    _commit(repo, "one", "-A")
    if info_attributes is not None:
        gdir = jit._git(str(repo), "rev-parse", "--absolute-git-dir").strip()
        (Path(gdir) / "info").mkdir(parents=True, exist_ok=True)
        (Path(gdir) / "info" / "attributes").write_text(info_attributes)
    return repo


def _input(repo: Path, ref: str = "HEAD", pkg: str = "pkg") -> dict:
    return jit._input_name(str(repo), ref, pkg)


def _name(repo: Path, ref: str = "HEAD", pkg: str = "pkg") -> str:
    return _input(repo, ref, pkg)["input"]


def _tree_id(repo: Path) -> str | None:
    return jit._pkg_tree(str(repo), "HEAD", "pkg")


def _refused(fn, /, **kw) -> tuple[bool, str]:
    """(did it refuse, its message), so the reversion below can show a gate that stopped refusing."""
    try:
        fn(**kw)
    except ValueError as exc:
        return True, str(exc)
    return False, ""


def _moving(mp, prefix: str = "pkg.c.Tally.total") -> None:
    """Install the shape of a derivation that is not a function of its input: on this run every slice key gains
    a state prefix, so the set moves while the archive view, the engine and the interpreter stand still."""
    real = jit.canonical_proposals
    mp.setattr(jit, "canonical_proposals",
               lambda props, bodies, **kw: {(prefix,) + k: v for k, v in real(props, bodies, **kw).items()})


def _cache_dir(repo: Path) -> Path:
    return jit._cache_dir(str(repo))


def _verdict_dir(repo: Path) -> Path:
    gdir = jit._git(str(repo), "rev-parse", "--absolute-git-dir")
    return Path(gdir.strip()) / "deixon-guard" / "verdicts"


def _entries(directory: Path) -> list[str]:
    return sorted(p.name for p in directory.glob("*.json")) if directory.is_dir() else []


def _approved_path(repo: Path) -> Path:
    from deixon_engine.workflow.active import approved_path
    return approved_path(repo / "pkg")


def _active_specs_r(repo: Path, req: bool = False) -> None:
    """An active specs-R under the package: with ``req`` it holds one uncarried obligation, without it no
    obligation at all (so the workflow receipt is written and its position in the order observable)."""
    from deixon_engine.workflow.active import record_active
    sd = repo / "pkg" / ".deixon"
    sd.mkdir(parents=True, exist_ok=True)
    (sd / "Specs.tla").write_text(SPECS_R_REQ if req else SPECS_R)
    (sd / "Specs.cfg").write_text(SPECS_R_REQ_CFG if req else SPECS_R_CFG)
    record_active(repo / "pkg", module=sd / "Specs.tla", cfg=sd / "Specs.cfg",
                  requirements=sd / "requirements.md")


def _one_more_loaded_file(recorded: list[str]) -> str:
    """A real engine file the entry's recorded set lacks: the "one more import" a second process can carry, and
    the difference D2 says a cache hit's record must not be able to see. Named rather than imported, so the
    fixture shows the same thing whatever the test process has loaded already."""
    for f in sorted(jit.ENGINE.rglob("*.py")):
        rel = f.relative_to(jit.ENGINE).as_posix()
        if rel not in recorded and not set(Path(rel).parts) & set(jit._NOT_ENGINE):
            return rel
    raise AssertionError("every engine file is in the recorded set: the fixture cannot show the difference")


def _entry(repo: Path, name: dict | None = None) -> Path:
    """The derivation-cache entry this repo's one package is filed under."""
    name = name or _input(repo)
    stem = jit._cache_stem(name, jit._interpreter_key())
    [entry] = _cache_dir(repo).glob(f"{stem}-*.json")
    return Path(entry)


def _park_moved_set(repo: Path, monkeypatch) -> Path:
    """Replace the serving entry's content with a moved set under its own valid name and its own producer: the
    case a ``run`` leaves behind, which the next approval discovers."""
    entry = _entry(repo)
    data = json.loads(entry.read_text())
    with monkeypatch.context() as m:
        _moving(m)
        props, canon, _ = jit._derive(str(repo), "HEAD", "pkg", repo / ".parked", cache=False)
    moved = json.loads(json.dumps({"proposals": props, "canonical": [[list(k), v] for k, v in canon.items()]}))
    jit._store(_cache_dir(repo), jit._cache_stem(_input(repo), jit._interpreter_key()), moved, jit.CACHE_KEEP,
               {"interpreter": data["interpreter"], "language": data["language"]})
    return entry


def _rewrite_entry(repo: Path, **fields) -> Path:
    """Rewrite the entry's recorded producer fields under their own valid name: a process that produced this
    set on another runtime (what the store's record must read instead of this process)."""
    entry = _entry(repo)
    data = json.loads(entry.read_text())
    data.update(fields)
    entry.write_text(json.dumps(data))
    return entry


# --------------------------------------------------------------------------- the shipped path, twice

def test_two_approvals_of_one_tree_record_the_same_slice_ids(tmp_path):
    """The shipped path, twice: the second approval reuses the first one's derivation, so this is what an
    approval after an approval must record even before any cache is considered."""
    repo = _repo(tmp_path)
    a = jit.approve(str(repo), "HEAD", "pkg", repo / ".deixon" / "a.json")
    b = jit.approve(str(repo), "HEAD", "pkg", repo / ".deixon" / "b.json")
    assert a["slices"] and b["slices"], "the fixture yields no slice"
    assert sorted(a["slices"]) == sorted(b["slices"]), (
        "two approvals of one tree recorded different slice ids: "
        f"only in the first {sorted(set(a['slices']) - set(b['slices']))}, "
        f"only in the second {sorted(set(b['slices']) - set(a['slices']))}")
    assert a["slices"] == b["slices"], "the same ids came back with different code hashes"
    assert a.get("derivation") and a["derivation"] == b.get("derivation"), (
        "the store does not record the derivation input its slices came from")
    assert sorted(a["derivation"]) == ["engine", "engine_git", "input", "interpreter", "language",
                                              "wheel_sha256"], a["derivation"]
    assert a["derivation"]["input"], "the package could not be named, so the check would never fire"
    assert a["version"] == 1, "version stays 1: the presence of the key is what tells a reader it exists"


def test_a_cached_and_a_cold_derivation_record_the_same_slice_ids(tmp_path):
    """The derivation itself, not the cache that short-circuits it: a set derived from scratch must be the set
    the cache holds. Nothing the first approval wrote beside the code may reach the second derivation."""
    repo = _repo(tmp_path)
    warm = jit.approve(str(repo), "HEAD", "pkg", repo / ".deixon" / "warm.json")
    cached = jit.approve(str(repo), "HEAD", "pkg", repo / ".deixon" / "cached.json")     # served from the cache
    cold = jit.approve(str(repo), "HEAD", "pkg", repo / ".deixon" / "cold.json", cache=False)
    assert warm["slices"] and cached["slices"] == warm["slices"] and cold["slices"] == warm["slices"], (
        "a cached derivation and a fresh one disagree: "
        f"cached {sorted(set(cached['slices']) ^ set(warm['slices']))}, "
        f"fresh {sorted(set(cold['slices']) ^ set(warm['slices']))}")
    assert cached["derivation"] == warm["derivation"] == cold["derivation"], (
        "the same input under the same engine and interpreter recorded two different records")


def test_the_store_and_its_history_beside_the_code_do_not_move_the_set(tmp_path):
    """The layout this repository approves in: ``.deixon/golden.json`` committed beside the code, its
    ``.history/`` and a one-shot marker left behind by the run. Committing the store moves the tree, not the
    package, so the set must not move with it."""
    repo = _repo(tmp_path)
    store = repo / ".deixon" / "golden.json"
    first = jit.approve(str(repo), "HEAD", "pkg", store)
    (repo / ".deixon" / "stateless.json").write_text('{"at": 0, "reason": "one-shot"}')
    _commit(repo, "approve", ".deixon/golden.json")
    second = jit.approve(str(repo), "HEAD", "pkg", store)
    assert (first.get("derivation") or {}).get("input") == (second.get("derivation") or {}).get("input"), (
        "the archive view moved, or an approval records no derivation input")
    assert second["slices"] == first["slices"], (
        "a store written by the first approval moved the next approval's set: "
        f"{sorted(set(second['slices']) ^ set(first['slices']))}")


def test_one_tree_keeps_its_set_when_the_store_is_rewritten_beside_it(tmp_path):
    repo = _repo(tmp_path)
    store = repo / ".deixon" / "golden.json"
    first = jit.approve(str(repo), "HEAD", "pkg", store)
    history = json.loads((repo / ".deixon" / "golden.json.history" / "1.json").read_text())
    assert history["slices"] == first["slices"], "the history entry is not the approval's set"
    assert history["derivation"] == first["derivation"], "the history entry is not the approval's record"
    assert (repo / ".deixon" / "golden.json.history" / "LATEST").read_text().strip() == "1"
    second = jit.approve(str(repo), "HEAD", "pkg", store)
    assert second["slices"] == first["slices"]


def test_a_changed_tree_gets_its_own_set_and_not_the_previous_one(tmp_path):
    repo = _repo(tmp_path)
    first = jit.approve(str(repo), "HEAD", "pkg", repo / ".deixon" / "one.json")
    (repo / "pkg" / "c.py").write_text(CODE + textwrap.dedent("""\


class Tally:
    def __init__(self):
        self.total = 0
        self._lock = threading.Lock()
        self._t = threading.Thread(target=self.add)
        self._u = threading.Thread(target=self.add)

    def start(self):
        self._t.start()
        self._u.start()

    def add(self):
        total = self.total
        with self._lock:
            self.total = total + 1

    def clear(self):
        self.total = 0
"""))
    _commit(repo, "two", "-A")
    second = jit.approve(str(repo), "HEAD", "pkg", repo / ".deixon" / "two.json")
    assert set(second["slices"]) != set(first["slices"]), "the new tree was served the old tree's set"
    assert second["derivation"]["input"] != first["derivation"]["input"]
    assert "c.Tally.total" in second["slices"]


def test_an_approval_refuses_a_set_that_moved_with_its_input_unchanged(tmp_path, monkeypatch):
    """The refusal is what turns a phantom set into a message: the store's own record says the input did not
    move, so a set that moved is a defect in the derivation and is not written."""
    repo = _repo(tmp_path)
    store = repo / ".deixon" / "golden.json"
    first = jit.approve(str(repo), "HEAD", "pkg", store)
    before = store.read_text()
    with monkeypatch.context() as m:
        _moving(m)
        refused, message = _refused(jit.approve, repo=str(repo), ref="HEAD", pkg="pkg", store=store, cache=False)
    assert refused, "the approval wrote a store whose slice set moved with its input unchanged"
    assert "has the input this store records" in message, message             # D4: a dilemma, not a verdict
    assert "input " in message and "engine " in message and "interpreter " in message, message
    assert "c.Counter.val" in message, message
    assert "Either the derivation is not a function of that input, or it reads something" in message, message
    assert "your answer binds these" in message, message                       # D3: the way out is the person's yes
    assert store.read_text() == before, "the refused approval rewrote the store"
    assert set(first["slices"]) == set(json.loads(before)["slices"])


# --------------------------------------------------------------------------- another process, another seed

RUN = textwrap.dedent("""\
    import json, sys, warnings
    warnings.filterwarnings("ignore")
    sys.path.insert(0, sys.argv[1])
    from pathlib import Path
    from deixon_engine.guard import jit
    if sys.argv[2]:
        exec(sys.argv[2], {"jit": jit})
    d = jit.approve(sys.argv[3], "HEAD", "pkg", Path(sys.argv[4]), cache=False)   # the derivation, not the cache
    print(json.dumps({"slices": d["slices"], "derivation": d.get("derivation")}))
    """)

# what the second process execs before approving: empty in the test, a break in the replay below
SEED_BREAK = ""


def _approved_in_a_process(repo: Path, out: Path, seed: int, patch: str = "") -> dict:
    env = {**os.environ, "PYTHONHASHSEED": str(seed), "PYTHONPATH": str(REPO / "src")}
    run = subprocess.run([sys.executable, "-B", "-c", RUN, str(REPO / "src"), patch, str(repo), str(out)],
                         capture_output=True, text=True, env=env, timeout=600)
    assert run.returncode == 0, run.stderr[-2000:]
    return json.loads(run.stdout)


def test_a_second_process_under_another_hash_seed_records_the_same_slice_ids(tmp_path):
    repo = _repo(tmp_path)
    a = _approved_in_a_process(repo, repo / ".deixon" / "s0.json", 0, SEED_BREAK)
    b = _approved_in_a_process(repo, repo / ".deixon" / "s1.json", 1234567, SEED_BREAK)
    assert a["slices"] and sorted(a["slices"]) == sorted(b["slices"]), (
        "two processes under different hash seeds recorded different slice ids: "
        f"only under seed 0 {sorted(set(a['slices']) - set(b['slices']))}, "
        f"only under seed 1234567 {sorted(set(b['slices']) - set(a['slices']))}")
    assert a["slices"] == b["slices"], "the same ids came back with different code hashes"
    assert a["derivation"] == b["derivation"], "two processes recorded one input as two different names"


# --------------------------------------------------------------------------- another process, the cache

DERIVE_IN_A_PROCESS = textwrap.dedent("""\
    import json, sys, warnings
    warnings.filterwarnings("ignore")
    sys.path.insert(0, sys.argv[1])
    from pathlib import Path
    from deixon_engine.guard import jit
    if sys.argv[3]:
        exec(sys.argv[3], {"jit": jit, "json": json, "sys": sys})
    calls = []
    real = jit._propose
    def _probe(root):
        calls.append(root)
        return real(root)
    jit._propose = _probe
    _, canon, engine = jit._derive(sys.argv[2], "HEAD", "pkg", Path(sys.argv[4]), cache=True)
    print(json.dumps({"derived": len(calls), "engine": engine, "slices": len(canon),
                      "shim_loaded": "dxshim" in sys.modules}))
    """)

# what the cache-hit probe execs after importing the engine: a break for the replay, empty in the test
CACHE_BREAK = ""

VERDICT_IN_A_PROCESS = textwrap.dedent("""\
    import json, sys, warnings
    warnings.filterwarnings("ignore")
    sys.path.insert(0, sys.argv[1])
    from pathlib import Path
    from deixon_engine.guard import jit
    if sys.argv[4]:
        exec(sys.argv[4], {"jit": jit, "json": json, "sys": sys})
    p = jit._verdict_path(sys.argv[2], "Spec.tla", "Spec.cfg", "tla", "0123456789abcdef")
    if sys.argv[3] == "write":
        jit._derive(sys.argv[2], "HEAD", "pkg", Path(sys.argv[5]), cache=False)   # the shim import a derivation makes
        jit._store_verdict(p, "Spec.tla", "Spec.cfg", "tla", "holds")
    print(json.dumps({"verdict": jit._cached_verdict(p), "shim_loaded": "dxshim" in sys.modules,
                      "shims": jit._loaded_shim_files()}))
    """)

# what the verdict-cache processes exec after importing the engine: empty in the test, a break for the replay
VERDICT_BREAK = ""


def _in_a_process(script: str, repo: Path, *args: str) -> dict:
    run = subprocess.run([sys.executable, "-B", "-c", script, str(REPO / "src"), str(repo), *args],
                          capture_output=True, text=True, env={**os.environ, "PYTHONPATH": str(REPO / "src")},
                          timeout=600)
    assert run.returncode == 0, run.stderr[-2000:]
    return json.loads(run.stdout.splitlines()[-1])


def test_a_fresh_process_hits_the_derivation_cache(tmp_path):
    """The hook runs one process per commit, so a cache that only hits in-process is no cache: every commit
    would derive its revision again. A lookup hashes the shim files the entry recorded, and a process that has
    not derived yet has not imported ``dxshim`` (``index/concurrency`` imports it at the first derivation), so
    resolving the shim directory must not need the import either -- otherwise every entry is rejected cold."""
    repo = _repo(tmp_path)
    first = _in_a_process(DERIVE_IN_A_PROCESS, repo, CACHE_BREAK, str(tmp_path / "one"))
    second = _in_a_process(DERIVE_IN_A_PROCESS, repo, CACHE_BREAK, str(tmp_path / "two"))
    third = _in_a_process(DERIVE_IN_A_PROCESS, repo, CACHE_BREAK, str(tmp_path / "three"))
    assert first["derived"] == 1 and first["slices"], first
    assert [second["derived"], third["derived"]] == [0, 0], (
        "a fresh process did not hit the derivation cache: the entry was rejected, so the hook derives twice "
        f"per commit ({first}, {second}, {third})")
    assert second["engine"] == first["engine"] == third["engine"], (
        "the same set was filed under different engines across processes")
    assert [second["shim_loaded"], third["shim_loaded"]] == [False, False], (
        "serving a cache entry imported dxshim: a lookup must not pay for the import it does not need")


def test_a_fresh_process_hits_the_verdict_cache(tmp_path):
    """The verdict cache shares ``_lookup`` with the derivation cache, so it had the same cold-process hole: a
    verdict stored by one process was unreadable by the next, and every commit re-ran its properties.

    The writer is the process a hook is: it **derives** before it stores, and ``index/concurrency`` imports
    ``dxshim`` on the first derivation, so the entry records the shim files and the lookup has something to
    re-hash. A writer that never derives records ``shim_files: []``, the reader then hashes nothing, and this
    test would pass on a ``_shim_root`` that cannot find the directory cold at all -- which is how it was
    measured green on the parent (row 32 replays it)."""
    repo = _repo(tmp_path)
    first = _in_a_process(VERDICT_IN_A_PROCESS, repo, "write", VERDICT_BREAK, str(tmp_path / "derive"))
    second = _in_a_process(VERDICT_IN_A_PROCESS, repo, "read", VERDICT_BREAK, str(tmp_path / "unused"))
    assert first["verdict"] == "holds", first
    assert first["shim_loaded"] and first["shims"], (
        "the writer recorded no dxshim file, so the cold reader hashes nothing and this test shows nothing: "
        f"{first}")
    assert second["verdict"] == "holds", (
        f"a verdict stored by one process was {second['verdict']!r} in the next: the verdict cache never hits")
    assert second["shim_loaded"] is False, "reading a verdict imported dxshim"


# --------------------------------------------------------------------------- T9: a store with no record

def test_an_old_store_is_written_and_the_run_prints_the_caveat(tmp_path, monkeypatch, tools):
    """A store approved before this engine recorded an input cannot be checked, and "not checked" must not read
    as "checked": the moved set is written, the run prints the one caveat line that says why, and the approval's
    response echoes the record it made."""
    repo = _repo(tmp_path)
    store = repo / ".deixon" / "golden.json"
    jit.approve(str(repo), "HEAD", "pkg", store)
    old = json.loads(store.read_text())
    old.pop("derivation")                          # a store from before the key existed
    store.write_text(json.dumps(old, indent=1) + "\n")

    code, report, stats = jit.run(str(repo), "HEAD", "HEAD", "pkg", store)
    assert "the store records no derivation input" in report, report
    assert stats["derivation"] is None, stats

    with monkeypatch.context() as m:
        _moving(m)
        refused, message = _refused(jit.approve, repo=str(repo), ref="HEAD", pkg="pkg", store=store, cache=False)
    assert not refused, ("a store that records no derivation input was refused as if it had been checked: "
                         + message)
    assert json.loads(store.read_text())["derivation"]["input"], "the approval wrote no derivation input"

    store.unlink()                                  # a first approval through the tool: the echo
    out = _approve_tool(tools, repo, store, None)
    assert out.get("refused") is None and out["derivation"]["input"], out


# --------------------------------------------------------------------------- T10: the interpreter is an axis

def test_the_interpreter_is_in_the_record_and_the_cache_stem(tmp_path, monkeypatch):
    """A different interpreter is a different input, and the engine itself counts it: the verdict cache keys on
    it. A set that moved across interpreters is legitimate, so it is written, not refused -- and one entry may
    not serve both, or the record would name a producer that did not produce the set."""
    repo = _repo(tmp_path)
    store = repo / ".deixon" / "golden.json"
    first = jit.approve(str(repo), "HEAD", "pkg", store, cache=False)
    both = jit.approve(str(repo), "HEAD", "pkg", repo / ".deixon" / "both.json")     # one entry, one interpreter
    assert len(_entries(_cache_dir(repo))) == 1, _entries(_cache_dir(repo))

    with monkeypatch.context() as m:
        m.setattr(jit, "_interpreter_key", lambda: "cpython-9.9")    # the second Python
        _moving(m)
        refused, message = _refused(jit.approve, repo=str(repo), ref="HEAD", pkg="pkg", store=store, cache=False)
        assert not refused, ("a store approved under another interpreter was refused a legitimate set: " + message)
        jit.approve(str(repo), "HEAD", "pkg", repo / ".deixon" / "other.json")       # its own entry
    assert len(_entries(_cache_dir(repo))) == 2, (
        f"one cache entry served two interpreters: {_entries(_cache_dir(repo))}")
    now = json.loads(store.read_text())
    assert now["derivation"]["interpreter"] == "cpython-9.9", "the new record did not replace the old"
    assert set(now["slices"]) != set(first["slices"]), "the moved set was not written"
    assert both["derivation"]["interpreter"] == first["derivation"]["interpreter"] != "cpython-9.9"


def _interpreter_pair() -> tuple[list[str], str]:
    """The two CPythons this test can drive, each able to import the project's third-party set, and why not when
    there are fewer. ``DEIXON_SECOND_PYTHON`` (and ``DEIXON_FIRST_PYTHON``) name one explicitly -- a venv for
    the second interpreter is a legitimate installation; otherwise the first distinct interpreters that can run
    the engine are used."""
    candidates = [os.environ.get(var) for var in ("DEIXON_FIRST_PYTHON", "DEIXON_SECOND_PYTHON")]
    candidates += [sys.executable] + [shutil.which(name) for name in
                                      ("python3.12", "python3.13", "python3.11", "python3.14", "python3")]
    candidates += ["/opt/homebrew/bin/python3.12", "/opt/homebrew/bin/python3.13"]
    pair: list[str] = []
    seen: dict[str, str] = {}
    why: list[str] = []
    for py in candidates:
        if not py or not Path(py).is_file() or py in pair:
            continue
        probe = subprocess.run([py, "-B", "-c",
                                "import sys, yaml, cryptography, tree_sitter; print(sys.version.split()[0])"],
                               capture_output=True, text=True,
                               env={**os.environ, "PYTHONPATH": str(REPO / "src")}, timeout=120)
        if probe.returncode != 0:
            tail = (probe.stderr.strip().splitlines() or ["no output"])[-1]
            why.append(f"{py}: {tail[:120]}")
            continue
        version = probe.stdout.strip()
        minor = ".".join(version.split(".")[:2])
        if minor in seen:
            continue
        seen[minor] = py
        pair.append(py)
        if len(pair) == 2:
            return pair, ""
    if len(pair) == 1:
        return pair, f"only one CPython ({pair[0]}) has the project's dependencies; tried: {'; '.join(why)}"
    return pair, f"no CPython with the project's dependencies: {'; '.join(why) or 'none found'}"


TWO_PYTHONS, WHY_NOT = _interpreter_pair()


@pytest.mark.xfail(strict=True, condition=len(TWO_PYTHONS) < 2,
                   reason=f"a second CPython with the project's dependencies is missing: {WHY_NOT}")
def test_two_interpreters_are_a_different_input_and_not_a_moved_set(tmp_path):
    """T10(b), the real instrument. Derive one fixture under two installed CPythons. A set derived by one
    interpreter, compared with the other's under the other's record, is not refused: ``RECORD_FIELDS`` holds the
    interpreter and ``_moved_slices`` stops at an unequal record. Under an **equal** record a code hash that
    differs for an id that stood is a ``changed`` slice, and a moved set (F2: the design's §2.3/T13 kind).

    The store below is built in the shape ``approve`` writes, ``{"slices": …, "derivation": …}``: built as a bare
    slices map it would show nothing, because ``_moved_slices`` reads ``old["slices"]`` and
    ``old["derivation"]["input"]`` and returns ``[]`` at its first guard -- a fixture that cannot observe the
    comparison it is here to make (a break replay, row 31, keeps that from coming back).

    With only one CPython this is a strict xfail naming the missing prerequisite, never a skip: the suite is
    then green while the condition is unmet, and the only control for the condition itself is running this on
    two interpreters and keeping the output."""
    if len(TWO_PYTHONS) < 2:
        raise AssertionError(f"a second CPython with the project's dependencies is missing: {WHY_NOT}")
    repo = _repo(tmp_path)
    script = textwrap.dedent("""\
        import json, sys, warnings
        warnings.filterwarnings("ignore")
        sys.path.insert(0, sys.argv[1])
        from pathlib import Path
        from deixon_engine.guard import jit
        _, canon, _ = jit._derive(sys.argv[2], "HEAD", "pkg", Path(sys.argv[3]), cache=False)
        print(json.dumps({"ids": sorted("|".join(k) for k in canon),
                          "hashes": {"|".join(k): jit.code_hash(v) for k, v in canon.items()},
                          "interpreter": jit._interpreter_key(), "version": sys.version.split()[0]}))
        """)
    out = {}
    for py in TWO_PYTHONS:
        run = subprocess.run([py, "-B", "-c", script, str(REPO / "src"), str(repo), str(tmp_path / Path(py).name[-8:])],
                             capture_output=True, text=True, env={**os.environ, "PYTHONPATH": str(REPO / "src")},
                             timeout=600)
        assert run.returncode == 0, f"{py} cannot run the engine here: {run.stderr[-2000:]}"
        out[py] = json.loads(run.stdout.splitlines()[-1])
    a, b = TWO_PYTHONS
    assert out[a]["version"] != out[b]["version"], out
    assert out[a]["ids"] and out[b]["ids"], out
    name = _input(repo)
    record_a = {"input": name["input"], "engine": "0" * 16,
                "interpreter": out[a]["interpreter"], "language": "python"}
    record_b = {**record_a, "interpreter": out[b]["interpreter"]}
    old = {"slices": {k: {"code_hash": h, "approved": True} for k, h in out[a]["hashes"].items()},
           "derivation": record_a}                     # the shape approve writes: both keys, or nothing compares
    canon_b = {tuple(k.split("|")): h for k, h in out[b]["hashes"].items()}
    with pytest.MonkeyPatch.context() as m:
        m.setattr(jit, "code_hash", lambda v: v)             # the probe has the hashes, not the canonical values
        elsewhere = jit._moved_slices(old, canon_b, record_b)
        same_record = jit._moved_slices(old, canon_b, record_a)
    assert elsewhere == [], ("a set derived by another interpreter was a moved set: the record names the "
                             f"interpreter and the comparison must stop there ({elsewhere})")
    assert jit._cache_stem(name, out[a]["interpreter"]) != jit._cache_stem(name, out[b]["interpreter"]), (
        "one cache stem for two interpreters")
    if out[a]["ids"] == out[b]["ids"]:
        assert same_record, (
            "the ids came back equal and only the code hashes differ, so every id is a changed slice: an equal "
            "record with other content is a moved set, and this reported none")
        assert {m["id"] for m in same_record} == set(out[a]["ids"]), (
            f"the moved set under an equal record is not every id as 'changed': {same_record}")
        assert {m["kind"] for m in same_record} == {"changed"}, (
            f"a hash-only difference was reported as something other than 'changed': {same_record}")
    else:
        assert same_record and {m["kind"] for m in same_record} <= {"added", "removed", "changed"}, same_record


# --------------------------------------------------------------------------- the two records that are not one input

def _same_ids_other_content(mp) -> None:
    """The shape of a derivation that is not a function of its input, on the one axis the ids do not carry: every
    slice id stands and every code hash moves -- a body recompiled under another optimisation, a changed probe
    list, anything the canonical form hashes and the id does not."""
    real = jit.canonical_proposals
    mp.setattr(jit, "canonical_proposals",
               lambda props, bodies, **kw: {k: {**v, "recompiled": True}
                                            for k, v in real(props, bodies, **kw).items()})


def test_a_hash_only_change_under_an_equal_record_is_a_moved_set(tmp_path, monkeypatch):
    """The `changed` kind, both sides, on one fixture. (a) **Equal records and other content**: the store and this
    run hold one slice and it is not the same slice, so the set moved and the approval refuses it -- writing it
    would make every later run report changes that did not happen. (b) **Different interpreters**: the same pair
    is never compared, because ``RECORD_FIELDS`` holds the interpreter and ``_moved_slices`` stops at the first
    unequal field, so a derivation that is interpreter-dependent by design is never refused a legitimate set.

    (a) is the case a rule that made "the ids are the identity" also drop the hash comparison lost: the review
    measured the whole suite green with it (row 31 replays it). (b) is why that rule was proposed, and the record
    equality is what meets it."""
    repo = _repo(tmp_path)
    store = repo / ".deixon" / "golden.json"
    first = jit.approve(str(repo), "HEAD", "pkg", store, cache=False)
    assert first["slices"], "the fixture models no slice, so the hash-only case cannot be shown"
    before = store.read_text()

    with monkeypatch.context() as m:                   # the precondition, said out loud: one input, other content
        _same_ids_other_content(m)
        derived = jit._derive_traced(str(repo), "HEAD", "pkg", tmp_path / "probe", cache=False)
        record = jit.derivation_record(derived.name, derived.produced)
        was = json.loads(before)
        assert record == was["derivation"], (
            "the two approvals do not name one input, so this fixture cannot show the hash-only case: "
            f"{record} vs {was['derivation']}")
        now = {"|".join(k): jit.code_hash(v) for k, v in derived.canonical.items()}
        assert set(now) == set(first["slices"]), f"a slice id moved: {sorted(set(now) ^ set(first['slices']))}"
        assert all(now[k] != was["slices"][k]["code_hash"] for k in now), "no code hash moved: nothing to show"

    with monkeypatch.context() as m:
        _same_ids_other_content(m)
        refused, message = _refused(jit.approve, repo=str(repo), ref="HEAD", pkg="pkg", store=store, cache=False)
    assert refused, ("a change to a slice's content under the record of its own input was written as the new "
                     "baseline, so the next run reports it as the tree's: " + message)
    assert "slice ids came back different" in message, message
    assert store.read_text() == before, "the refused approval rewrote the store"

    # (b) the same pair, under a record that names another interpreter: not compared, so written, not refused
    with monkeypatch.context() as m:
        _same_ids_other_content(m)
        m.setattr(jit, "_interpreter_key", lambda: "cpython-9.9")
        written = jit.approve(str(repo), "HEAD", "pkg", store, cache=False)
    assert written["derivation"]["interpreter"] == "cpython-9.9", written["derivation"]
    assert written["slices"] != first["slices"], "the fixture's second set did not move a code hash"
    assert set(written["slices"]) == set(first["slices"]), "the fixture's second set moved a slice id"
    assert not written.get("accepted_moved"), "a set under another interpreter's record asked the person"


# --------------------------------------------------------------------------- T11: whose fields are recorded

def test_a_cache_hit_records_the_producers_fields(tmp_path, monkeypatch):
    """The second approval is served from the first one's cache entry, in a process whose loaded set is larger
    than the entry's. The store must name the entry's recorded fields -- the engine, interpreter and language
    that produced the slices -- not this process's. Then the entry is rewritten to another producer, and the
    record follows it: a language whose record is not complete is written with a loud line, not refused."""
    repo = _repo(tmp_path)
    first = jit.approve(str(repo), "HEAD", "pkg", repo / ".deixon" / "first.json")      # cold: writes the entry
    entry = _entry(repo)
    recorded = json.loads(entry.read_text())["engine_files"]
    assert entry.name.endswith(f"-{jit._engine_digest(recorded)}.json"), entry.name
    assert first["derivation"]["engine"] == jit._engine_digest(recorded), (
        "a cold derivation did not record the engine it ran")

    larger = sorted(set(recorded) | {_one_more_loaded_file(recorded)})   # the second process's import history
    assert larger != recorded, "no engine file was added: the fixture shows nothing"

    with monkeypatch.context() as m:
        m.setattr(jit, "_loaded_engine_files", lambda: list(larger))
        second = jit.approve(str(repo), "HEAD", "pkg", repo / ".deixon" / "second.json")   # served from the entry
        assert second["slices"] == first["slices"], "the cache hit did not give the entry's slices"
        assert second["derivation"]["engine"] == jit._engine_digest(recorded), (
            "the cache hit recorded this process's loaded engine files, not the engine that produced the slices")
        assert second["derivation"]["engine"] != jit._engine_digest(jit._loaded_engine_files()), second["derivation"]

    # the entry's own producer, rewritten: the record follows the entry, and "go" is written, not refused
    _rewrite_entry(repo, language="go", interpreter="cpython-0.0")
    third = jit.approve(str(repo), "HEAD", "pkg", repo / ".deixon" / "third.json")
    assert third["derivation"]["language"] == "go", third["derivation"]
    assert third["derivation"]["interpreter"] == "cpython-0.0", third["derivation"]
    _park_moved_set(repo, monkeypatch)
    fourth = jit.approve(str(repo), "HEAD", "pkg", repo / ".deixon" / "third.json")
    assert fourth["moved_noted"], "a moved set under an incomplete record was written without a line"
    assert fourth["moved_noted"][0]["language"] == "go", fourth["moved_noted"]
    assert not fourth.get("accepted_moved"), "a language outside the refusing class asked the person"


# --------------------------------------------------------------------------- T12: the refusal writes nothing

def _snapshot(repo: Path, store: Path, reg: Path | None) -> dict:
    """Every store this change could touch, as bytes or listings: the store, its history, the registry tree and
    the approval log, the verdict cache and the workflow receipt."""
    return {
        "store": store.read_bytes() if store.exists() else None,
        "history": sorted(p.name for p in (store.parent / (store.name + ".history")).glob("*"))
        if (store.parent / (store.name + ".history")).is_dir() else [],
        "registry": sorted(str(p.relative_to(reg)) for p in reg.rglob("*") if p.is_file()) if reg else [],
        "approvals": (reg / "approvals.jsonl").read_bytes() if reg and (reg / "approvals.jsonl").exists() else None,
        "verdicts": _entries(_verdict_dir(repo)),
        "receipt": _approved_path(repo).read_bytes() if _approved_path(repo).exists() else None,
    }


def _wired(tmp_path: Path, monkeypatch) -> tuple[Path, Path, Path]:
    """A repo with a registry configured, an accepted property and an active specs-R with a receipt already on
    disk: every store a refusal could touch exists before the refusal."""
    from deixon_engine.registry.folder import create_registry
    repo = _repo(tmp_path, spec=True)
    _git(repo, "config", "user.email", "t@t")
    reg = create_registry(tmp_path / "reg")
    (repo / ".deixon" / "policy.yaml").write_text(f"registry: {reg.root}\n")
    store = repo / ".deixon" / "golden.json"
    _active_specs_r(repo)
    jit.approve(str(repo), "HEAD", "pkg", store, cache=False)      # the receipt and a first set
    data = json.loads(store.read_text())
    data["properties"] = [{"id": "Spec.tla", "spec": "Spec.tla", "cfg": "Spec.cfg", "lang": "tla",
                           "verdict_at_approve": "holds"}]          # what golden_review accepted
    store.write_text(json.dumps(data, indent=1) + "\n")
    assert _approved_path(repo).exists(), "the fixture has no receipt for a refusal to leave alone"
    monkeypatch.setattr(jit, "property_verdict", lambda root, pkg, s, c: "holds")   # the checker, not this test
    return repo, store, reg.root


def test_a_refusal_leaves_nothing_written_and_a_fixed_cause_approves(tmp_path, monkeypatch):
    """The refusal must undo what it wrote and write nothing else: the derivation it stored (fresh) or was
    served (hit) and the verdicts it would have checked. Otherwise the person fixes the cause and is refused
    again by the cache entry holding the defect, or the receipt left behind says an approval happened."""
    repo, store, reg = _wired(tmp_path, monkeypatch)
    before = _snapshot(repo, store, reg)
    calls = []
    monkeypatch.setattr(jit, "property_verdict", lambda *a: calls.append(a) or "holds")

    with monkeypatch.context() as m:                 # the fresh variant: an empty cache, the derivation stores one
        _moving(m)
        refused, message = _refused(jit.approve, repo=str(repo), ref="HEAD", pkg="pkg", store=store)
    assert refused, "the approval wrote a store whose slice set moved with its input unchanged"
    assert _entries(_cache_dir(repo)) == [], (
        f"the refused approval left its derivation cached: {_entries(_cache_dir(repo))}")
    assert calls == [], "the refused approval ran the property checkers before the check"
    assert "the cached derivation that served this set was discarded" in message, message
    assert "the approval receipt" in message, message
    assert _snapshot(repo, store, reg) == before, {
        k: (v, before[k]) for k, v in _snapshot(repo, store, reg).items() if v != before[k]}

    fixed, message = _refused(jit.approve, repo=str(repo), ref="HEAD", pkg="pkg", store=store)
    assert not fixed, ("a fixed cause still refuses: the refused approval left its own derivation cached, so "
                       "the cache serves the moved set again -- " + message)
    assert _entries(_verdict_dir(repo)), "the approved property's verdict was not kept"


def test_a_refusal_on_a_warm_hit_discards_the_entry_that_served_it(tmp_path, monkeypatch):
    """The phantom-from-`run` case: the entry holds a moved set under its own valid name. The approval is served
    it, refuses, and must discard **that** entry -- not "the entry this call stored" -- so the retry derives."""
    repo, store, reg = _wired(tmp_path, monkeypatch)
    first = json.loads(store.read_text())
    with monkeypatch.context() as m:                 # park a moved set in the entry, under its own valid name
        _moving(m)
        props, canon, _ = jit._derive(str(repo), "HEAD", "pkg", tmp_path / "parked", cache=False)
    moved = json.loads(json.dumps({"proposals": props, "canonical": [[list(k), v] for k, v in canon.items()]}))
    jit._store(_cache_dir(repo), jit._cache_stem(_input(repo), jit._interpreter_key()), moved, jit.CACHE_KEEP,
               {"interpreter": jit._interpreter_key(), "language": "python"})
    assert len(_entries(_cache_dir(repo))) == 1, _entries(_cache_dir(repo))
    before = _snapshot(repo, store, reg)

    refused, message = _refused(jit.approve, repo=str(repo), ref="HEAD", pkg="pkg", store=store)
    assert refused, "the approval wrote the moved set a `run` had cached: " + message
    assert _entries(_cache_dir(repo)) == [], (
        f"the refused approval kept the entry that served the moved set: {_entries(_cache_dir(repo))}")
    assert _snapshot(repo, store, reg) == before

    again = jit.approve(str(repo), "HEAD", "pkg", store)        # no manual cache deletion
    assert again["slices"] == first["slices"], "the retry did not derive the set afresh"
    assert _entries(_cache_dir(repo)), "the retry stored no derivation"


def test_a_refusal_removes_every_entry_under_the_stem(tmp_path, monkeypatch):
    """``_lookup`` accepts any entry whose own recorded files re-hash to its name, so a second entry under the
    same ``<input>-<interpreter>`` stem with another engine digest (another loaded set, another producer) would
    serve the retry the refused set. The refusal removes the stem, not only the file it was served."""
    repo, store, reg = _wired(tmp_path, monkeypatch)
    stem = jit._cache_stem(_input(repo), jit._interpreter_key())
    with monkeypatch.context() as m:
        _moving(m)
        props, canon, _ = jit._derive(str(repo), "HEAD", "pkg", tmp_path / "parked", cache=False)
    moved = json.loads(json.dumps({"proposals": props, "canonical": [[list(k), v] for k, v in canon.items()]}))
    loaded = jit._loaded_engine_files()
    data = json.loads(store.read_text())
    data["derivation"]["engine"] = "0" * 16                     # the serving entry's digest, patched below
    store.write_text(json.dumps(data, indent=1) + "\n")
    first = data
    _cache_dir(repo).mkdir(parents=True, exist_ok=True)
    with monkeypatch.context() as m:
        m.setattr(jit, "_engine_digest", lambda files, shims=None: "0" * 16 if files == loaded else "1" * 16)
        for extra in ([_one_more_loaded_file(loaded)], []):    # the served entry is written last: it is picked
            files = loaded + extra
            (jit._cache_dir(repo) / f"{stem}-{jit._engine_digest(files)}.json").write_text(json.dumps(
                {**moved, "engine_files": files, "shim_files": jit._loaded_shim_files(),
                 "interpreter": jit._interpreter_key(), "language": "python"}))
        assert len(_entries(_cache_dir(repo))) == 2, _entries(_cache_dir(repo))
        refused, message = _refused(jit.approve, repo=str(repo), ref="HEAD", pkg="pkg", store=store)
    assert refused, message
    assert _entries(_cache_dir(repo)) == [], (
        "a second entry under the stem can serve the refused set again: "
        f"{_entries(_cache_dir(repo))}")
    again = jit.approve(str(repo), "HEAD", "pkg", store)
    assert again["slices"] == first["slices"], "the retry after removing the stem did not derive the good set"


def test_a_yes_that_no_longer_covers_the_set_also_discards_the_entry(tmp_path, monkeypatch):
    """The ``MovedSetChanged`` path is a refusal too: the fresh derivation it just stored must go, or the
    person's next yes is answered from the set that changed between the question and their answer."""
    repo = _repo(tmp_path)
    store = repo / ".deixon" / "golden.json"
    jit.approve(str(repo), "HEAD", "pkg", store)               # a baseline; the cache is on
    for entry in _cache_dir(repo).glob("*.json"):
        entry.unlink()                                         # the moved set must be derived, not served
    with monkeypatch.context() as m:
        _moving(m, "pkg.c.Tally.total")
        with pytest.raises(jit.MovedSetRefused) as asked:
            jit.approve(str(repo), "HEAD", "pkg", store)
    fp = asked.value.fp
    with monkeypatch.context() as m:
        _moving(m, "pkg.c.Other.total")                         # the set is not the one the yes covers
        refused, message = _refused(jit.approve, repo=str(repo), ref="HEAD", pkg="pkg", store=store,
                                    moved_set_decided_by={"action": "accept", "request_id": "p", "moved_fp": fp})
    assert refused and "changed since you were asked about it" in message, message
    assert _entries(_cache_dir(repo)) == [], (
        "the MovedSetChanged refusal left the derivation it had just stored: "
        f"{_entries(_cache_dir(repo))}")


def test_the_carry_gate_refuses_before_the_derivation(tmp_path, monkeypatch):
    """The carry gate's refusals are cheap, so they run first: an uncarried @req property refuses before a
    derivation is attempted, let alone a solver run."""
    repo = _repo(tmp_path, spec=True)
    _active_specs_r(repo, req=True)
    seen = []

    def _propose(root):
        seen.append(root)
        raise AssertionError("the derivation ran although the carry gate should have refused")
    monkeypatch.setattr(jit, "_propose", _propose)
    refused, message = _refused(jit.approve, repo=str(repo), ref="HEAD", pkg="pkg",
                                store=repo / ".deixon" / "golden.json")
    assert refused and "uncarried" in message, message
    assert seen == []


# --------------------------------------------------------------------------- T13: the escape, end to end

def test_the_escape_is_bound_to_the_moved_ids_digest(tmp_path, monkeypatch):
    """The refusal is escapable only by the person's yes, and the yes covers exactly the ids it was shown: a
    re-derivation yielding a different moved set is refused again without asking."""
    repo = _repo(tmp_path)
    store = repo / ".deixon" / "golden.json"
    first = jit.approve(str(repo), "HEAD", "pkg", store, cache=False)

    # (i) a typed refusal carrying the record, the ids and the fingerprint
    with monkeypatch.context() as m:
        _moving(m)
        with pytest.raises(jit.MovedSetRefused) as raised:
            jit.approve(str(repo), "HEAD", "pkg", store, cache=False)
    refusal = raised.value
    assert refusal.moved and refusal.fp == jit.moved_fp(refusal.derivation, refusal.moved), refusal.fp
    assert refusal.derivation["input"] == first["derivation"]["input"]
    assert {m["kind"] for m in refusal.moved} <= {"added", "removed", "changed"}, refusal.moved
    fp = refusal.fp
    # (iv) a dict that is not the person's yes, or is not bound to these ids, writes nothing
    before = store.read_text()
    with monkeypatch.context() as m:
        _moving(m)
        for not_a_yes in ({"client": "an-agent"}, {"action": "accept", "request_id": "r"},
                          {"action": "decline", "request_id": "r", "moved_fp": fp}):
            refused, _ = _refused(jit.approve, repo=str(repo), ref="HEAD", pkg="pkg", store=store,
                                  cache=False, moved_set_decided_by=not_a_yes)
            assert refused, f"{not_a_yes} was taken as the person's yes"
    assert store.read_text() == before

    # (iii) a yes for a set that is no longer the one derived: refused again, and the store is unchanged
    with monkeypatch.context() as m:
        _moving(m, "pkg.c.Other.total")
        with pytest.raises(jit.MovedSetRefused) as changed:
            jit.approve(str(repo), "HEAD", "pkg", store, cache=False,
                        moved_set_decided_by={"action": "accept", "request_id": "p", "moved_fp": fp})
    assert changed.value.fp != fp, "a yes for one moved set was spent on another"
    assert store.read_text() == before

    # (ii) the yes for exactly these ids: written, with the record of who accepted and what it bound
    yes = {"action": "accept", "request_id": "p", "client": "test"}
    with monkeypatch.context() as m:
        _moving(m)
        data = jit.approve(str(repo), "HEAD", "pkg", store, cache=False,
                           moved_set_decided_by={**yes, "moved_fp": fp})
    [accepted] = data["accepted_moved"]
    assert accepted["derivation"] == data["derivation"] == json.loads(before)["derivation"]
    assert accepted["moved_fp"] == fp and [m["id"] for m in accepted["moved"]], accepted
    assert accepted["decided_by"]["client"] == "test" and accepted["at"]
    assert set(data["slices"]) != set(first["slices"]), "the accepted set was not written"

    # (v) the accepted set is the baseline; a second escape keeps the first acceptance and appends
    with monkeypatch.context() as m:
        _moving(m, "pkg.c.Other.total")
        with pytest.raises(jit.MovedSetRefused) as second:
            jit.approve(str(repo), "HEAD", "pkg", store, cache=False)
        twice = jit.approve(str(repo), "HEAD", "pkg", store, cache=False,
                            moved_set_decided_by={**yes, "moved_fp": second.value.fp})
    assert len(twice["accepted_moved"]) == 2, "the second acceptance erased the first"
    assert twice["accepted_moved"][0]["moved_fp"] == fp, "the first acceptance was rewritten"

    # (vi) every later run says so
    _, report, stats = jit.run(str(repo), "HEAD", "HEAD", "pkg", store)
    assert "ACCEPTED OVER A MOVED SET" in report and "approved by test" in report, report
    assert stats["accepted_moved"] == 2, stats


def test_the_escape_binds_the_moved_ids_code_hashes(tmp_path, monkeypatch):
    """A yes covers the ids **and the content it was shown**. Two re-derivations that move the same ids to
    different code hashes are two different changes, so the second is refused without asking again: otherwise a
    yes given for one moved set is spent on another that happens to share its ids."""
    repo = _repo(tmp_path)
    store = repo / ".deixon" / "golden.json"
    first = jit.approve(str(repo), "HEAD", "pkg", store, cache=False)
    with monkeypatch.context() as m:
        _moving(m, "pkg.c.Tally.total")
        with pytest.raises(jit.MovedSetRefused) as asked:
            jit.approve(str(repo), "HEAD", "pkg", store, cache=False)
    fp = asked.value.fp
    before = store.read_text()
    with monkeypatch.context() as m:
        _moving(m, "pkg.c.Tally.total")                        # the same ids as the question
        m.setattr(jit, "code_hash", lambda v: "c" * 16)        # with different content
        refused, message = _refused(jit.approve, repo=str(repo), ref="HEAD", pkg="pkg", store=store, cache=False,
                                    moved_set_decided_by={"action": "accept", "request_id": "p", "moved_fp": fp})
    assert refused, "a yes for one moved set was spent on the same ids with other content"
    assert "changed since you were asked about it" in message, message
    assert store.read_text() == before, "a yes for one moved set was spent on the same ids with other content"
    assert first["slices"]


# --------------------------------------------------------------------------- each kind carries its content

def test_every_moved_id_carries_the_code_hash_of_its_own_side(tmp_path):
    """The person's yes binds the ids **and each one's content** (``moved_fp``), so an entry without a hash is a
    yes the person cannot have been shown the content of. Each of the three kinds carries the hash of the set it
    is about: an id **added** and an id **changed** the hash this run brought, an id **removed** the hash the
    store held -- there is no other side to it. Row 35 replays the removed half; row 25 replays the whole."""
    repo = _repo(tmp_path)
    record = {"input": _name(repo), "engine": "0" * 16, "interpreter": jit._interpreter_key(), "language": "python"}
    same, gone, new = ("pkg.c.Counter", "val"), ("pkg.c.Book", "credits"), ("pkg.c.New", "n")
    canon = {same: {"writers": {}, "functions": [], "kinds": []}, new: {"writers": {}, "functions": [], "kinds": []}}
    old = {"slices": {"|".join(same): {"code_hash": jit.code_hash(canon[same]), "approved": True},
                      "|".join(gone): {"code_hash": "f" * 16, "approved": True}},
           "derivation": record}

    moved = {m["id"]: m for m in jit._moved_slices(old, canon, record)}
    assert moved["|".join(gone)] == {"id": "|".join(gone), "kind": "removed", "code_hash": "f" * 16}, (
        f"a removed id does not carry the hash the store held: {moved.get('|'.join(gone))}")
    assert moved["|".join(new)] == {"id": "|".join(new), "kind": "added", "code_hash": jit.code_hash(canon[new])}, (
        f"an added id does not carry the hash this run brought: {moved.get('|'.join(new))}")
    assert "|".join(same) not in moved, "an id whose content did not move was reported as moved"

    one = {"slices": {"|".join(same): {"code_hash": jit.code_hash(canon[same]), "approved": True}},
           "derivation": record}
    other = {same: {"writers": {}, "functions": [], "kinds": ["recompiled"]}}
    [changed] = jit._moved_slices(one, other, record)
    assert changed == {"id": "|".join(same), "kind": "changed", "code_hash": jit.code_hash(other[same])}, (
        f"a changed id does not carry the hash this run brought: {changed}")


# --------------------------------------------------------------------------- T14: empty sets

def test_a_recorded_empty_set_refuses_a_later_nonempty_one(tmp_path, monkeypatch):
    """A store that carries a derivation was written by ``approve``, so an empty set there is a recorded outcome:
    a later non-empty set under an equal record is a move, and refusing it is right."""
    repo = _repo(tmp_path)
    store = repo / ".deixon" / "golden.json"
    first = jit.approve(str(repo), "HEAD", "pkg", store, cache=False)
    data = json.loads(store.read_text())
    data["slices"] = {}                                # a first approval that came back empty by failure
    store.write_text(json.dumps(data, indent=1) + "\n")
    assert first["slices"], "the fixture models no slice, so the partial-derivation case cannot be shown"

    refused, message = _refused(jit.approve, repo=str(repo), ref="HEAD", pkg="pkg", store=store, cache=False)
    assert refused, ("a recorded empty set was treated as absent, so the moved set was written: " + message)
    assert "slice ids came back different" in message, message


def test_a_package_with_no_slices_records_its_input_and_an_equal_reapproval_writes(tmp_path):
    """A package the proposer models no slice of (a Lean tree takes the same path: no proposer arm) can never
    trip the refusal: the same empty set twice is not a move, and nothing is noted. It still records its
    input, so a later non-empty set under the same record is a move (the other half, T14's first test)."""
    repo = _repo(tmp_path, code=PLAIN)
    store = repo / ".deixon" / "golden.json"
    first = jit.approve(str(repo), "HEAD", "pkg", store, cache=False)
    assert first["slices"] == {}, "the fixture models a slice, so it cannot show the hole"
    assert first["derivation"]["input"], "a package with no slices recorded no input"
    again = jit.approve(str(repo), "HEAD", "pkg", store, cache=False)
    assert again["slices"] == {}, "the equal re-approval wrote another set"
    assert "accepted_moved" not in again and "moved_noted" not in again, (
        "an equal empty re-approval was recorded as a moved set")


# --------------------------------------------------------------------------- T15: the whole record

def test_a_moved_engine_is_written_not_refused_and_its_record_replaced(tmp_path, monkeypatch):
    """The equality is the whole record. An engine change is legitimate and may change the set: the new set is
    written and the new record replaces the old. Comparing the input alone would refuse it as a defect."""
    repo = _repo(tmp_path)
    store = repo / ".deixon" / "golden.json"
    first = jit.approve(str(repo), "HEAD", "pkg", store, cache=False)
    old = json.loads(store.read_text())
    old["derivation"]["engine"] = "0000000000000000"                   # an engine edit since that approval
    store.write_text(json.dumps(old, indent=1) + "\n")

    with monkeypatch.context() as m:
        _moving(m)
        refused, message = _refused(jit.approve, repo=str(repo), ref="HEAD", pkg="pkg", store=store, cache=False)
    assert not refused, ("an engine change was refused as a defect, which is the bug this pins: " + message)
    now = json.loads(store.read_text())
    assert now["derivation"]["engine"] == first["derivation"]["engine"], "the old record was not replaced"
    assert "accepted_moved" not in now, "an engine change was recorded as a person's exception"
    assert set(now["slices"]) != set(first["slices"]), "the new set was not written"


# --------------------------------------------------------------------------- T16: the name is complete

def test_the_name_is_complete_over_the_measured_mechanisms(tmp_path):
    """Every mechanism here moves the exported archive while leaving ``<pkg>``'s tree id equal. A name taken
    from the tree id would call two different inputs the same; the archive view's digest calls them different.
    Case (7) is the other direction: a target the export drops contributes nothing, so its change moves nothing.
    Case (9): ``pkg="."`` has no tree id at all and still has a name."""
    # (2) a committed root .gitattributes with export-ignore
    repo = _tree(tmp_path, "attrs", {"pkg/c.py": CODE, "pkg/a.py": "A = 1\n"})
    was_id, was = _tree_id(repo), _name(repo)
    (repo / ".gitattributes").write_text("pkg/a.py export-ignore\n")
    _commit(repo, "attrs", "-A")
    assert _tree_id(repo) == was_id, "the fixture moved the package's tree"
    assert _name(repo) != was, "a committed export-ignore moved the archive and not the name"

    # (3) .git/info/attributes, never committed
    repo = _tree(tmp_path, "info", {"pkg/c.py": CODE, "pkg/a.py": "A = 1\n"})
    was = _name(repo)
    gdir = Path(jit._git(str(repo), "rev-parse", "--absolute-git-dir").strip())
    (gdir / "info").mkdir(parents=True, exist_ok=True)
    (gdir / "info" / "attributes").write_text("pkg/a.py export-ignore\n")
    assert _name(repo) != was, "info/attributes moved the archive and not the name"

    # (4) export-subst: the exported bytes carry the commit id
    repo = _tree(tmp_path, "subst", {"pkg/c.py": CODE, "pkg/sub.txt": "$Format:%H$\n"})
    was_id, was = _tree_id(repo), _name(repo)
    (repo / ".gitattributes").write_text("pkg/sub.txt export-subst\n")
    _commit(repo, "subst", "-A")
    assert _tree_id(repo) == was_id and _name(repo) != was, "export-subst moved the archive and not the name"

    # (5) core.autocrlf, and (6) a committed eol rule: the same trees, other bytes
    repo = _tree(tmp_path, "crlf", {"pkg/c.py": CODE})
    was = _name(repo)
    _git(repo, "config", "core.autocrlf", "true")
    assert _name(repo) != was, "core.autocrlf moved the archive and not the name"
    repo = _tree(tmp_path, "eol", {"pkg/c.py": CODE})
    was = _name(repo)
    gdir = Path(jit._git(str(repo), "rev-parse", "--absolute-git-dir").strip())
    (gdir / "info").mkdir(parents=True, exist_ok=True)
    (gdir / "info" / "attributes").write_text("pkg/* text eol=crlf\n")
    assert _name(repo) != was, "an eol rule moved the archive and not the name"

    # (1) a symlink out of the package, only its target changed
    repo = _tree(tmp_path, "link", {"pkg/c.py": CODE, "common/c.py": "A = 1\n"},
                 links={"pkg/link.py": "../common/c.py"})
    was_id, was = _tree_id(repo), _name(repo)
    (repo / "common" / "c.py").write_text("A = 2\n")
    _commit(repo, "target", "-A")
    assert _tree_id(repo) == was_id, "the fixture moved the package's tree: it cannot show the defect"
    assert _name(repo) != was, "a change to a symlink's target moved nothing: the name is the tree id again"

    # (7) an export-ignored ancestor: the link dangles in the export, so its target contributes nothing
    repo = _tree(tmp_path, "dangling_ancestor", {"pkg/c.py": CODE, "common/c.py": "A = 1\n"},
                 links={"pkg/link.py": "../common/c.py"}, info_attributes="common export-ignore\n")
    was_id, was = _tree_id(repo), _name(repo)
    assert was, "the package could not be named at all"
    (repo / "common" / "c.py").write_text("A = 2\n")
    _commit(repo, "target", "-A")
    assert _tree_id(repo) == was_id and _name(repo) == was, (
        "a target the export drops moved the name: the closure is not read from the same whole-ref archive "
        "the extraction reads")

    # (8) a directory link, a chain, a dangling link, and a link out of the export root
    repo = _tree(tmp_path, "dir_link", {"pkg/c.py": CODE, "common/x.py": "A = 1\n"},
                 links={"pkg/d": "../common"})
    was = _name(repo)
    (repo / "common" / "x.py").write_text("A = 2\n")
    _commit(repo, "x", "-A")
    assert _name(repo) != was, "a directory link's subtree is not part of the name"
    repo = _tree(tmp_path, "chain", {"pkg/c.py": CODE, "common/c.py": "A = 1\n"},
                 links={"pkg/l1": "../common/l2", "common/l2": "c.py"})
    was = _name(repo)
    (repo / "common" / "c.py").write_text("A = 2\n")
    _commit(repo, "chain", "-A")
    assert _name(repo) != was, "a chain of two links is not followed"
    repo = _tree(tmp_path, "dangling", {"pkg/c.py": CODE},
                 links={"pkg/dl": "../common/missing.py", "pkg/out": "../../../etc/passwd"})
    was = _name(repo)
    assert was, "a dangling link or one leaving the export made the package unnameable"
    (repo / "pkg" / "c.py").write_text(CODE + "# edited\n")
    _commit(repo, "edit", "-A")
    assert _name(repo) != was, "an edit to the package moved nothing"

    # (9) pkg=".", which rev-parse cannot name
    repo = _tree(tmp_path, "dot", {"pkg/c.py": CODE, "setup.py": "x = 1\n"})
    whole = _input(repo, pkg=".")
    assert whole["input"] and not whole["why_unnamed"], whole
    assert jit._pkg_tree(str(repo), "HEAD", ".") is None, "the fixture is nameable by rev-parse after all"


def test_a_symlink_target_change_is_derived_and_not_refused(tmp_path):
    """The E1 reproduction end to end: the engine's own cache key was the tree id, so a package holding a
    symlink out of it was served the previous set. With the archive view as the name the second approval
    derives, and its set is the cold one -- not the first's."""
    repo = _tree(tmp_path, "e2e", {"pkg/__init__.py": "", "common/c.py": CODE},
                 links={"pkg/c.py": "../common/c.py"})
    (repo / ".deixon").mkdir()
    (repo / ".deixon" / "policy.yaml").write_text("")
    _commit(repo, "state", "-A")
    store = repo / ".deixon" / "golden.json"
    first = jit.approve(str(repo), "HEAD", "pkg", store)
    (repo / "common" / "c.py").write_text(CODE + textwrap.dedent("""\


class Tally:
    def __init__(self):
        self.total = 0
        self._lock = threading.Lock()
        self._t = threading.Thread(target=self.add)

    def start(self):
        self._t.start()

    def add(self):
        total = self.total
        with self._lock:
            self.total = total + 1

    def clear(self):
        self.total = 0
"""))
    _commit(repo, "target", "-A")
    second = jit.approve(str(repo), "HEAD", "pkg", store)
    cold = jit.approve(str(repo), "HEAD", "pkg", repo / ".deixon" / "cold.json", cache=False)
    assert second["slices"] == cold["slices"], "the second approval was served a set the cold derivation did not give"
    assert set(second["slices"]) != set(first["slices"]), (
        "the changed link target moved nothing: the derivation was served the old set")
    assert "c.Tally.total" in second["slices"]


def test_a_path_argument_spelled_differently_still_names_the_package(tmp_path):
    """``pkg="./pkg"`` is a pathspec git normalises; the archived members are ``pkg/...``. Taking the prefix
    from the raw argument puts every member outside the package, so the view is built from the closure alone and
    an edit inside the package moves nothing -- the stale cache this change exists to close, in the other
    spelling of one package."""
    repo = _tree(tmp_path, "dotslash", {"pkg/c.py": CODE, "common/c.py": "A = 1\n"},
                 links={"pkg/link.py": "../common/c.py"})
    was = _name(repo, pkg="./pkg")
    (repo / "pkg" / "m.py").write_text("M = 1\n")
    _commit(repo, "inside", "-A")
    assert _name(repo, pkg="./pkg") != was, (
        "an edit inside the package moved nothing when the pathspec was spelled './pkg': the prefix is the "
        "argument and the package's own members are outside it")
    assert _name(repo, pkg="./pkg") == _name(repo, pkg="pkg"), "two spellings of one package got two names"


def test_a_link_through_a_symlinked_directory_names_its_target(tmp_path):
    """A link ``pkg/c.py -> ../dl/c.py`` with ``dl -> common`` reaches ``common/c.py`` when the export is
    extracted, so the derivation reads it although ``dl/c.py`` is not a member. The lexical resolution called
    that target dangling: a change to it moved the derivation and not the name."""
    repo = _tree(tmp_path, "via_dir", {"pkg/__init__.py": "", "common/c.py": "A = 1\n"},
                 links={"pkg/c.py": "../dl/c.py", "dl": "common"})
    named = _input(repo)
    (repo / "common" / "c.py").write_text("A = 2\n")
    _commit(repo, "target", "-A")
    assert _name(repo) != named["input"], (
        "a change to the target of a link through a directory symlink moved the derivation and not the name")
    assert _input(repo)["closure"] == ["common/c.py"], named


def test_a_wholly_export_ignored_package_is_unnamed_and_approves(tmp_path):
    """``git archive`` exits 0 with an empty tar for a package that exists but is wholly export-ignored. That is
    the "no name" case (``input: null``, a reason), not a tar error: ``approve``, ``run`` and ``_derive`` must
    record it and derive nothing, rather than crash before the guard that names the absence."""
    repo = _tree(tmp_path, "ignored", {"pkg/c.py": CODE, "common/c.py": "A = 1\n"},
                 info_attributes="pkg export-ignore\n")
    (repo / ".deixon").mkdir()
    crashed = None
    try:
        named = _input(repo)
    except Exception as exc:                                    # a tar error is the defect, not a fixture detail
        crashed = exc
    assert crashed is None, f"the namer crashed on a wholly export-ignored package: {crashed!r}"
    assert named["input"] is None and "empty" in (named["why_unnamed"] or ""), named
    store = repo / ".deixon" / "golden.json"
    data = jit.approve(str(repo), "HEAD", "pkg", store)
    assert data["slices"] == {}, data["slices"]
    assert data["derivation"]["input"] is None and data["derivation"].get("why_unnamed"), data["derivation"]
    props, canon, engine = jit._derive(str(repo), "HEAD", "pkg", tmp_path / "derive")
    assert props == [] and canon == {} and engine, "a wholly ignored package derived something"
    code, report, stats = jit.run(str(repo), "HEAD", "HEAD", "pkg", store)
    assert code == 0 and "nothing under pkg changed" not in report, report
    assert stats["derivation"]["input"] is None, stats


def test_a_failed_read_is_unnamed_and_a_broken_archive_raises(tmp_path):
    """The three ways an archive read can end, kept apart. A package whose members are all export-ignored is a
    tar with **no member**: unnamed, with a reason, no error. An archive that cannot be parsed is not that, and
    must not read as it -- a truncated one read as "empty" gives the namer a name built from part of the bytes,
    which is a name that does not move when the rest of them do. And a read that fails outright (``git archive``
    returning nothing) leaves the input unnamed with its reason rather than named from what came back: with an
    outward link, the empty closure used to make the link read as dangling, so a change to its target moved the
    derivation and not its name."""
    repo = _tree(tmp_path, "reads", {"pkg/__init__.py": "", "pkg/x.py": "A = 1\n", "common/c.py": "A = 1\n",
                                     "ignored/x.py": "A = 1\n"},
                 links={"pkg/c.py": "../common/c.py"}, info_attributes="ignored export-ignore\n")
    real = jit._archive

    # (a) the archive of the package parses, the whole ref's does not arrive: the input is unnamed, not named
    def _whole_fails(r, ref, *pathspec):
        return real(r, ref, *pathspec) if pathspec else None
    with pytest.MonkeyPatch.context() as m:
        m.setattr(jit, "_archive", _whole_fails)
        named = jit._input_name(str(repo), "HEAD", "pkg")
    assert named["input"] is None, (
        "a failed whole-ref read left the input named, and an outward link then read as dangling: the name "
        f"cannot move with its target ({named})")
    assert "found nothing" in (named["why_unnamed"] or ""), named
    assert named["closure"] == [], named

    # (b) an archive that cannot be parsed: unnamed with the reason, and ``_members`` raises rather than emptying
    def _garbled(r, ref, *pathspec):
        return b"not a tar archive" * 100
    with pytest.MonkeyPatch.context() as m:
        m.setattr(jit, "_archive", _garbled)
        broken = jit._input_name(str(repo), "HEAD", "pkg")
    assert broken["input"] is None and "not readable" in (broken["why_unnamed"] or ""), (
        f"an archive that cannot be parsed was named from part of itself: {broken}")
    with pytest.raises(jit.tarfile.ReadError):
        jit._members(b"not a tar archive" * 100)

    # (c) a tar with no member is still the unnamed case, and no error: git writes one for a package whose
    #     members are all export-ignored, and its bytes do not open in tarfile
    empty = real(str(repo), "HEAD", "ignored")
    assert empty is not None, "git refused the pathspec outright, so the empty case cannot be shown"
    assert jit._members(empty) == [], "an archive with no member is an error again"
    assert jit._members(b"") == []


def test_a_symlink_repointed_at_another_target_is_a_different_name(tmp_path):
    """The member digest of a symlink is its **target text**, not the bytes it reaches. Two dangling links at
    one path reaching two missing files differ in everything the derivation is given, so the name must move
    even though there is no file content to compare."""
    repo = _tree(tmp_path, "repoint", {"pkg/c.py": CODE}, links={"pkg/l.py": "../common/a.py"})
    was = _name(repo)
    (repo / "pkg" / "l.py").unlink()
    os.symlink("../common/b.py", repo / "pkg" / "l.py")
    _commit(repo, "repoint", "-A")
    assert _name(repo) != was, (
        "a symlink's target text was left out of the member digest: repointing it moved nothing")


# --------------------------------------------------------------------------- T17: where the digest ends

DXSHIM = textwrap.dedent("""\
    import json, sys, warnings
    warnings.filterwarnings("ignore")
    sys.path.insert(0, sys.argv[1])
    from pathlib import Path
    from deixon_engine.guard import jit
    with __import__("tempfile").TemporaryDirectory() as d:
        jit._canonical_at(sys.argv[2], "HEAD", "pkg", Path(d))
    print(json.dumps({"shims": jit._loaded_shim_files(), "loaded": jit._loaded_engine_files(),
                      "files": [getattr(m, "__file__", None) for m in list(sys.modules.values())]}))
""")


def test_the_derivation_runs_the_shim_so_the_digest_must_hold_it(tmp_path):
    """(a) ``index/concurrency`` imports ``dxshim`` on every Python derivation and the engine's own files do not
    include it: an edited GIL rule would move a slice with an equal digest. The probe proves the derivation
    runs it; the rule is then shown to cover it, in the process, by importing it the way the derivation does."""
    repo = _repo(tmp_path)
    run = subprocess.run([sys.executable, "-B", "-c", DXSHIM, str(REPO / "src"), str(repo)],
                         capture_output=True, text=True, env={**os.environ, "PYTHONPATH": str(REPO / "src")},
                         timeout=600)
    assert run.returncode == 0, run.stderr[-2000:]
    out = json.loads(run.stdout.splitlines()[-1])
    assert out["shims"], "the fixture's derivation imported no dxshim module: the rule cannot be shown"
    assert "dxshim/gil.py" in out["shims"], out["shims"]

    from deixon_engine.index.concurrency import _gil
    _gil()                                            # the same import the derivation makes
    loaded, shims = jit._loaded_engine_files(), jit._loaded_shim_files()
    assert set(out["shims"]) <= set(shims), (
        f"the engine digest does not cover the dxshim modules the derivation ran: {shims} vs {out['shims']}")
    was, real = jit._engine_digest(loaded), jit._shim_bytes
    with pytest.MonkeyPatch.context() as m:
        m.setattr(jit, "_shim_bytes", lambda rel: b"# edited\n" if rel == shims[0] else real(rel))
        assert jit._engine_digest(loaded) != was, (
            "editing a loaded dxshim file left the engine digest alone")


def test_the_shim_root_is_found_in_an_installed_wheel(tmp_path, monkeypatch):
    """The second arm of ``_shim_root``: a wheel installs ``dxshim`` beside ``deixon_engine``, not under a
    checkout's ``shims/python``, and a process that has not derived has not imported it either. The directory
    must then come from the import system (``find_spec``), or every cache entry is rejected cold in exactly the
    install most people have -- the same defect the checkout arm fixes, on the layout a package index installs."""
    site = tmp_path / "site"
    site.mkdir(parents=True, exist_ok=True)
    shutil.copytree(REPO / "shims" / "python" / "dxshim", site / "dxshim")
    monkeypatch.setattr(jit, "ENGINE", site / "deixon_engine")     # no ../shims/python/dxshim above it
    for name in [n for n in sys.modules if n == "dxshim" or n.startswith("dxshim.")]:
        monkeypatch.delitem(sys.modules, name, raising=False)      # the module a cold process has not imported
    monkeypatch.syspath_prepend(str(site))                        # dxshim importable, as an installed one is
    assert (site / "shims" / "python" / "dxshim").is_dir() is False, "the fixture keeps the checkout arm alive"
    found = jit._shim_root()
    assert found == (site / "dxshim").resolve(), (
        f"the shim root of an installed wheel is {found!r}, not the installed dxshim: a cold lookup cannot hash "
        "the shim files an entry recorded, so no entry is ever hit")
    assert jit._shim_bytes("dxshim/gil.py"), "the root the wheel arm found names no dxshim file"


def test_the_digest_holds_the_go_sources_and_the_yaml_parser(tmp_path):
    """(b) and (c): the Go extractor is built from ``tools/`` (which ``_data_files`` excludes), and the YAML
    parser's version is what parses ``meta_patterns.yaml`` on every derivation."""
    repo = _repo(tmp_path)
    jit._derive(str(repo), "HEAD", "pkg", tmp_path / "a")
    loaded = jit._loaded_engine_files()
    assert "index/go.py" in loaded, "the fixture does not load index/go.py: the Go rule cannot be shown"
    was = jit._engine_digest(loaded)
    real = jit._go_bytes
    with pytest.MonkeyPatch.context() as m:
        m.setattr(jit, "_go_bytes", lambda rel: b"// edited\n" if rel.endswith(".go") else real(rel))
        assert jit._engine_digest(loaded) != was, "editing a Go extractor source left the engine digest alone"

    jit._yaml_version.cache_clear()
    try:
        with pytest.MonkeyPatch.context() as m:
            m.setattr(importlib.metadata, "version", lambda name: "0.0.1")
            jit._yaml_version.cache_clear()
            assert jit._engine_digest(loaded) != was, "the YAML parser's version is not in the digest"
    finally:
        jit._yaml_version.cache_clear()
    assert jit._engine_digest(loaded) == was


ALLOWED_THIRD_PARTY = {"yaml": "hashed", "tree_sitter": "pinned", "tree_sitter_javascript": "pinned",
                       "tree_sitter_typescript": "pinned", "cryptography": "not an input",
                       "_cffi_backend": "not an input", "dxshim": "hashed"}

AUDIT = textwrap.dedent("""\
    import json, os, site, sys, warnings
    warnings.filterwarnings("ignore")
    sys.path.insert(0, sys.argv[1])
    before = set(sys.modules)                        # before ANY engine import: module-level imports count too
    from pathlib import Path
    from deixon_engine.guard import jit
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        jit._canonical_at(sys.argv[2], "HEAD", "pkg", Path(d))
    out = {}
    for name, m in list(sys.modules.items()):
        f = getattr(m, "__file__", None)
        if f and name not in before:                 # loaded by the engine or the derivation, not by the interpreter
            out[name] = str(Path(f).resolve())
    print(json.dumps({"modules": out, "engine": str(jit.ENGINE), "shims": str(jit._shim_root() or ""),
                      "stdlib": sys.base_prefix, "prefixes": site.getsitepackages() + [site.getusersitepackages()]}))
""")


def test_every_module_a_derivation_loads_is_engine_stdlib_shim_or_allow_listed(tmp_path):
    """(d) the import audit: a third-party package loaded outside the allow-list is an input the digest does not
    name, so it fails here and forces a decision rather than being found by a wrong refusal years later. The
    baseline is taken before the engine is imported, so a **module-level** import in an engine file is audited
    too -- a set taken after ``from deixon_engine.guard import jit`` excludes everything the engine imports."""
    repo = _repo(tmp_path)
    run = subprocess.run([sys.executable, "-B", "-c", AUDIT, str(REPO / "src"), str(repo)],
                         capture_output=True, text=True, env={**os.environ, "PYTHONPATH": str(REPO / "src")},
                         cwd=tmp_path, timeout=600)
    assert run.returncode == 0, run.stderr[-2000:]
    out = json.loads(run.stdout.splitlines()[-1])
    engine, shims = Path(out["engine"]), Path(out["shims"])
    stray, audited = [], 0
    for name, path in sorted(out["modules"].items()):
        p = Path(path)
        if engine in p.parents or (shims and shims in p.parents):
            audited += 1
            continue
        if out["stdlib"] in str(p) and not any(p.is_relative_to(Path(x)) for x in out["prefixes"] if x):
            continue                              # the standard library
        top = name.split(".")[0]
        if top in ALLOWED_THIRD_PARTY:
            audited += 1
            continue
        if any(p.is_relative_to(Path(x)) for x in out["prefixes"] if x):
            stray.append(f"{name} ({path}): not on the allow-list, so not an input this digest names")
    assert audited > 0, "no engine, shim or allow-listed module was audited: the check would pass vacuously"
    assert stray == [], stray


# --------------------------------------------------------------------------- T18: what the derivation reads

READS = textwrap.dedent("""\
    import json, os, sys, tempfile, warnings
    warnings.filterwarnings("ignore")
    sys.path.insert(0, sys.argv[1])
    from pathlib import Path
    from deixon_engine.guard import jit
    root = sys.argv[2]
    seen, on = set(), {"on": False}
    def audit(event, args):
        if not on["on"] or event not in ("open", "os.listdir", "os.scandir", "os.stat"):
            return
        p = args[0]
        if isinstance(p, bytes):
            p = p.decode(errors="replace")
        if isinstance(p, str):
            seen.add(os.path.abspath(p))
    sys.addaudithook(audit)
    with tempfile.TemporaryDirectory() as d:
        dst = Path(d)
        jit._export(root, "HEAD", dst)
        on["on"] = True
        if sys.argv[3]:
            exec(sys.argv[3], {"root": dst})
        jit._propose(dst / "pkg")
        on["on"] = False
        print(json.dumps({"export": str(dst), "seen": sorted(seen)}))
""")


def _reads(tmp_path: Path, repo: Path, patch: str = "") -> dict:
    run = subprocess.run([sys.executable, "-B", "-c", READS, str(REPO / "src"), str(repo), patch],
                         capture_output=True, text=True, env={**os.environ, "PYTHONPATH": str(REPO / "src")},
                         cwd=tmp_path, timeout=600)
    assert run.returncode == 0, run.stderr[-2000:]
    return json.loads(run.stdout.splitlines()[-1])


def test_the_derivation_reads_only_under_the_package_and_the_closure(tmp_path):
    """The input-side instrument: "the archive view is everything the derivation was given" is checked, not
    asserted. Every path the derivation reads, lists or stats inside the export lies under ``<export>/<pkg>``
    or under a path the record's ``closure`` holds."""
    repo = _tree(tmp_path, "reads", {"pkg/__init__.py": "", "pkg/c.py": CODE, "common/c.py": "A = 1\n",
                                     "setup.py": "x = 1\n"},
                 links={"pkg/link.py": "../common/c.py"})
    out = _reads(tmp_path, repo, _READ_PATCH)
    export = Path(out["export"])
    inside = [Path(p) for p in out["seen"] if p == str(export) or p.startswith(str(export) + os.sep)]
    assert inside, "the audit saw no read inside the export: the check would pass vacuously"
    closure = jit._input_name(str(repo), "HEAD", "pkg")["closure"]
    assert closure == ["common/c.py"], closure
    stray = sorted(str(p.relative_to(export)) for p in inside
                   if not p.is_relative_to(export / "pkg") and str(p.relative_to(export)) not in closure)
    assert stray == [], f"the derivation read outside <pkg> and the closure: {stray}"


# --------------------------------------------------------------------------- T19: the receipt is written last

def test_the_receipt_is_written_last(tmp_path, monkeypatch):
    """``archive_specs_r`` reads ``approved.json`` as "golden approval recorded", so a refusal at any later step
    must leave it alone and a success must write it after the store."""
    import deixon_engine.workflow.active as active
    repo = _repo(tmp_path, spec=True)
    _active_specs_r(repo)
    store = repo / ".deixon" / "golden.json"
    first = jit.approve(str(repo), "HEAD", "pkg", store, cache=False)
    data = json.loads(store.read_text())
    data["properties"] = [{"id": "Spec.tla", "spec": "Spec.tla", "cfg": "Spec.cfg", "lang": "tla",
                           "verdict_at_approve": "holds"}]
    store.write_text(json.dumps(data, indent=1) + "\n")
    receipt = _approved_path(repo).read_bytes()
    monkeypatch.setattr(jit, "property_verdict", lambda *a: "holds")

    # a refusal at "gone": the property's files are missing at ref
    (repo / "pkg" / ".deixon" / "Spec.tla").unlink()
    (repo / "pkg" / ".deixon" / "Spec.cfg").unlink()
    _commit(repo, "gone", "-A")
    refused, message = _refused(jit.approve, repo=str(repo), ref="HEAD", pkg="pkg", store=store)
    assert refused and "whose files are missing" in message, message
    assert _approved_path(repo).read_bytes() == receipt, "a refusal at 'gone' rewrote the approval receipt"

    # a refusal at "check_limits"
    (repo / "pkg" / ".deixon" / "Spec.tla").write_text(SPEC)
    (repo / "pkg" / ".deixon" / "Spec.cfg").write_text(CFG)
    _commit(repo, "back", "-A")
    refused, message = _refused(jit.approve, repo=str(repo), ref="HEAD", pkg="pkg", store=store, temporal_limit=0)
    assert refused and "limit is 0" in message, message
    assert _approved_path(repo).read_bytes() == receipt, "a refusal at 'check_limits' rewrote the receipt"

    # a success writes it after the store
    order: list[str] = []
    real_write, real_history = active.write_approved, jit.snapshot_file_history
    monkeypatch.setattr(active, "write_approved", lambda root, rec: order.append("receipt") or real_write(root, rec))
    monkeypatch.setattr(jit, "snapshot_file_history",
                        lambda s, d: order.append("history") or real_history(s, d))
    jit.approve(str(repo), "HEAD", "pkg", store)
    assert order == ["history", "receipt"], f"the receipt was not written last: {order}"
    assert _approved_path(repo).read_bytes() != receipt, "the success wrote no receipt"
    assert first["slices"] and json.loads(store.read_text())["derivation"]["input"]


# --------------------------------------------------------------------------- T20: the carried keys

def test_every_carried_key_survives_an_approval(tmp_path):
    """``approve`` rebuilds the store from named keys; one it forgets is a decision erased. The accumulating
    ones keep their old entries and append."""
    repo = _repo(tmp_path)
    store = repo / ".deixon" / "golden.json"
    jit.approve(str(repo), "HEAD", "pkg", store)
    data = json.loads(store.read_text())
    seeded = {"dropped": [{"spec": "Old.tla", "cfg": "Old.cfg", "lang": "tla", "at_ref": "HEAD",
                           "decided_by": {"client": "test"}}],
              "kept_by_person": ["Old.tla:Old.cfg:tla"],
              "accepted_moved": [{"at": "then", "derivation": data["derivation"], "moved": [], "moved_fp": "x",
                                  "decided_by": {"client": "test"}}],
              "moved_noted": [{"at": "then", "derivation": data["derivation"], "moved": [], "moved_fp": "y",
                               "language": "go"}]}
    data.update(seeded)
    store.write_text(json.dumps(data, indent=1) + "\n")

    now = jit.approve(str(repo), "HEAD", "pkg", store)
    for key in ("dropped", "kept_by_person", "accepted_moved", "moved_noted"):   # named here, not read from
        assert key in now, f"the approval dropped the carried key {key!r}"      # the list under test
    for key in ("dropped", "accepted_moved", "moved_noted"):
        assert now[key][:len(seeded[key])] == seeded[key], f"the old entries of {key!r} were not kept"
    assert now["kept_by_person"] == seeded["kept_by_person"]


# --------------------------------------------------------------------------- T21: the language line

def _as_language(repo: Path, language: str) -> None:
    """Make the cache entry that serves the approval name another producer, so the next approval records that
    language (the entry is what a record reads, T11)."""
    _rewrite_entry(repo, language=language)


def test_the_language_line(tmp_path, monkeypatch, tools):
    """One class per language: the refusing one refuses, the loud ones write and say so on every run -- and
    every language the contract knows is in exactly one class."""
    for language in LANGUAGES:
        assert jit.moved_class(language) in ("refuses", "loud"), language
    assert jit.REFUSES_ON_MOVED and set(jit.REFUSES_ON_MOVED) <= set(LANGUAGES), (
        "no language refuses, so the class test says nothing")
    assert jit.moved_class("cobol") == "loud", "a language added later must be loud by default"

    for language in ("java", "go", "node"):
        assert jit.moved_class(language) == "loud", (
            f"{language} is not in the loud class: a moved set there would be refused on a record that does "
            "not name its runtime")
        repo = _repo(tmp_path / ("loud-" + language))
        store = repo / ".deixon" / "golden.json"
        first = jit.approve(str(repo), "HEAD", "pkg", store)               # cold: writes the entry
        _as_language(repo, language)                  # the entry names another producer, as a hit would read
        base = jit.approve(str(repo), "HEAD", "pkg", store)                # a changed record: nothing moved
        assert base["derivation"]["language"] == language, base["derivation"]
        _park_moved_set(repo, monkeypatch)
        out = _approve_tool(tools, repo, store, None)         # nobody to ask: a loud language asks nobody
        assert out.get("refused") is None, (
            f"the {language} moved set was refused although the record does not name its runtime: {out}")
        [noted] = out["moved_noted"]
        assert noted["language"] == language and noted["moved"], noted
        assert set(json.loads(store.read_text())["slices"]) != set(first["slices"]), (
            f"the {language} moved set was not written")
        assert not out.get("accepted_moved"), "a loud language recorded a person's exception"
        _, report, stats = jit.run(str(repo), "HEAD", "HEAD", "pkg", store)
        assert "NOTED A MOVED SET" in report and stats["moved_noted"] == 1, report


def test_approve_asks_the_language_class_not_the_constant(tmp_path, monkeypatch, tools):
    """``moved_class`` is the one home of the language rule (D3). If ``approve`` consults the constant directly,
    a second home exists and the test of the function the gate does not call proves nothing: overriding the
    class must change what the gate does."""
    repo = _repo(tmp_path)
    store = repo / ".deixon" / "golden.json"
    jit.approve(str(repo), "HEAD", "pkg", store)               # cold: writes the entry
    _as_language(repo, "python")
    jit.approve(str(repo), "HEAD", "pkg", store)               # the record names python, and nothing moved
    _park_moved_set(repo, monkeypatch)
    with monkeypatch.context() as m:
        m.setattr(jit, "moved_class", lambda language: "loud")  # the one home says this language is loud
        out = _approve_tool(tools, repo, store, None)
    assert out.get("refused") is None, (
        "approve tested REFUSES_ON_MOVED directly, so the language's class was overridden and it refused "
        f"anyway: {out}")
    assert out["moved_noted"][0]["language"] == "python", out


# --------------------------------------------------------------------------- the escape, through the tool

def _ctx(answer="yes", action="accept"):
    shown: list[str] = []

    async def elicit(text, schema):
        shown.append(text)
        return SimpleNamespace(action=action, data=SimpleNamespace(answer=answer))
    return SimpleNamespace(
        shown=shown,
        session=SimpleNamespace(client_capabilities=SimpleNamespace(elicitation=object()), can_send_request=True,
                                client_params=SimpleNamespace(client_info=SimpleNamespace(name="scripted",
                                                                                          version="0"))),
        request_id="scripted-1", elicit=elicit)


@pytest.fixture(scope="module")
def tools():
    from deixon_engine.mcp.server import build_server
    return build_server(prerequisite_problems=[])._tool_manager._tools


def _approve_tool(tools, repo, store, ctx):
    import asyncio
    from deixon_engine.refine.begin import note_stateless
    note_stateless(str(repo), "the golden determinism tests run outside a run")
    return asyncio.run(tools["golden_approve"].fn(repo=str(repo), pkg="pkg", store=str(store), ctx=ctx))


def test_golden_approve_asks_the_person_before_storing_a_moved_set(tmp_path, monkeypatch, tools):
    """The escape's elicitation path: refused when nobody can be asked, kept when the person says no, and
    written -- with their record bound to the fingerprint, in the store and echoed in the response -- when they
    say yes. The response returns the whole moved list even when it refuses, so the transcript holds it."""
    repo = _repo(tmp_path)
    store = repo / ".deixon" / "golden.json"
    baseline = _approve_tool(tools, repo, store, None)     # the same path as the retry, so the same imports
    assert baseline.get("refused") is None, baseline
    first = json.loads(store.read_text())
    before = store.read_text()
    for entry in _cache_dir(repo).glob("*.json"):
        entry.unlink()                                     # the moved set must be derived, not served
    with monkeypatch.context() as m:
        _moving(m)
        out = _approve_tool(tools, repo, store, None)                  # a client that cannot ask anybody
        assert out.get("refused") == "MovedSetNeedsThePerson", out
        assert out["moved"] and out["moved_fp"], out                   # the whole list, in the transcript
        assert store.read_text() == before

        no = _ctx("no")
        out = _approve_tool(tools, repo, store, no)
        assert out.get("refused") == "MovedSetNeedsThePerson" and "said no" in out["reason"], out
        assert store.read_text() == before

        yes = _ctx("yes")
        out = _approve_tool(tools, repo, store, yes)
        assert out.get("refused") is None, out
        assert out["derivation"] == first["derivation"], out
        assert out["accepted_moved"][0]["decided_by"]["client"] == "scripted", out
        assert len(out["accepted_moved"][0]["moved_fp"]) == 64, out["accepted_moved"][0]
        assert first["derivation"]["engine"] in yes.shown[0], yes.shown[0]   # the fields, on the form
        assert "covers all" in yes.shown[0], yes.shown[0]                    # what the yes binds
        assert len(yes.shown[0]) <= 280, f"the form is too long to show: {len(yes.shown[0])}"
    assert json.loads(store.read_text())["accepted_moved"][0]["decided_by"]["client"] == "scripted"


# --------------------------------------------------------------------------- the three slice-compare fixes

def test_a_literal_or_attribute_rename_moves_the_slice_hash_and_the_delta_names_the_function():
    """Strict identity sits beside the shape id: a literal change or a non-guarded
    attribute rename leaves the shape id alone, moves the entry's code_hash, and
    the delta says which function changed; an operator change is a shape change."""
    import ast
    def body(src):
        return ast.parse(src).body[0].body[0]
    props = [{"state": ["pkg.m.C.val"], "functions": ["pkg.m.C.f"],
              "writers": {"pkg.m.C.val": ["pkg.m.C.f"]}, "track": "scored"}]
    key = ("pkg.m.C.val",)
    base = canonical.canonical_proposals(props, {"pkg.m.C.f": body(
        "class C:\n    def f(self):\n        self.val = self.aux + 1\n")})
    lit = canonical.canonical_proposals(props, {"pkg.m.C.f": body(
        "class C:\n    def f(self):\n        self.val = self.aux + 2\n")})
    attr = canonical.canonical_proposals(props, {"pkg.m.C.f": body(
        "class C:\n    def f(self):\n        self.val = self.other + 1\n")})
    shape = canonical.canonical_proposals(props, {"pkg.m.C.f": body(
        "class C:\n    def f(self):\n        self.val = self.aux * 1\n")})
    entry = base[key]
    assert entry["functions"] and entry["strict_functions"], (
        "the canonical entry did not record both the shape id and the strict id")
    assert entry["strict_by_shape"][entry["functions"][0]] == entry["strict_functions"], entry
    for other, label in ((lit, "literal"), (attr, "attribute rename")):
        assert other[key]["functions"] == entry["functions"], f"{label} changed the shape id"
        assert other[key]["strict_functions"] != entry["strict_functions"], (
            f"{label} changed no strict id")
        assert jit.code_hash(other[key]) != jit.code_hash(entry), f"{label} change moved no slice hash"
    detail = canonical.canonical_diff(base, lit)["changed_details"]["|".join(key)]
    assert detail == "shape unchanged, literal/identifier changed in function pkg.m.C.f", detail
    detail = canonical.canonical_diff(base, attr)["changed_details"]["|".join(key)]
    assert detail == "shape unchanged, literal/identifier changed in function pkg.m.C.f", detail
    assert shape[key]["functions"] != entry["functions"], "the operator change did not change the shape id"
    detail = canonical.canonical_diff(base, shape)["changed_details"]["|".join(key)]
    assert "shape changed" in detail, detail


def test_a_python_local_rename_keeps_both_ids_while_an_attribute_rename_moves_the_strict_id():
    """Python strict identity keeps literals and every attribute name, but locals, arguments and
    keyword names are still alpha-renamed: a local rename leaves the shape and strict ids equal,
    while an attribute rename moves the strict id and leaves the shape id alone."""
    import ast

    def body(src):
        return ast.parse(src).body[0].body[0]

    keep = {"val"}
    base = body("class C:\n    def f(self, n):\n        t = self.val + n\n        self.seen = canon(t, mode=n)\n")
    local = body("class C:\n    def f(self, m):\n        q = self.val + m\n        self.seen = canon(q, kind=m)\n")
    attr = body("class C:\n    def f(self, n):\n        t = self.val + n\n        self.other = canon(t, mode=n)\n")
    assert canonical.canon_id(base, keep_attrs=keep) == canonical.canon_id(local, keep_attrs=keep), (
        "a Python local/argument/keyword rename moved the shape id")
    assert canonical.strict_id(base, keep_attrs=keep) == canonical.strict_id(local, keep_attrs=keep), (
        "a Python local/argument/keyword rename moved the strict id")
    assert canonical.canon_id(base, keep_attrs=keep) == canonical.canon_id(attr, keep_attrs=keep), (
        "an attribute rename moved the shape id")
    assert canonical.strict_id(base, keep_attrs=keep) != canonical.strict_id(attr, keep_attrs=keep), (
        "an attribute rename moved no strict id")


def test_extract_method_plumbing_keeps_strict_identity_absorbed_but_a_change_still_moves_it():
    """Extract-method with parameter plumbing is absorbed by both shape and strict identity;
    a literal or attribute change inside the extracted code, in the plumbing statement,
    or in the call-site argument still moves the strict identity (shape stays absorbed)."""
    import ast

    def fn(src):
        return ast.parse(src).body[0]

    parent = {"m.run": fn(
        "def run(self):\n    a = self.x\n    self.y = a\n    b = a + 1\n    self.z = b\n    return b\n")}
    after = {"m.run": fn(
        "def run(self):\n    b = self._part(self.x)\n    self.z = b\n    return b\n"),
             "m._part": fn(
        "def _part(self, v):\n    a = v\n    self.y = a\n    b = a + 1\n    return b\n")}
    staged = dict(after)
    staged["m._part"] = fn(
        "def _part(self, v):\n    a = v\n    self.y = a\n    b = a + 2\n    return b\n")
    renamed = dict(after)
    renamed["m._part"] = fn(
        "def _part(self, v):\n    a = v\n    self.other = a\n    b = a + 1\n    return b\n")
    plumbed_lit = dict(after)
    plumbed_lit["m._part"] = fn(
        "def _part(self, v):\n    a = v + 1\n    self.y = a\n    b = a + 1\n    return b\n")
    plumbed_attr = dict(after)
    plumbed_attr["m._part"] = fn(
        "def _part(self, v):\n    a = self.w\n    self.y = a\n    b = a + 1\n    return b\n")
    call_arg = dict(after)
    call_arg["m.run"] = fn(
        "def run(self):\n    b = self._part(self.w)\n    self.z = b\n    return b\n")
    p = [{"state": ["S.x"], "functions": ["m.run"], "writers": {"S.x": ["m.run"]}, "kind": "race"}]
    f = [{"state": ["S.x"], "functions": ["m.run", "m._part"],
          "writers": {"S.x": ["m.run"]}, "kind": "race"}]
    key = ("S.x",)
    base = canonical.canonical_proposals(p, parent)
    clean = canonical.canonical_proposals(f, after, parent)
    d = canonical.canonical_diff(base, clean)
    assert d["new"] == 0 and d["vanished"] == 0 and d["changed"] == 0 and d["fyi"] == 0, (
        f"extract-method plumbing reported drift: {d}")
    assert canonical.entry_identity(clean[key]) == canonical.entry_identity(base[key]), clean[key]
    assert clean[key]["functions"] == base[key]["functions"], clean[key]
    for label, bodies in (("literal", staged), ("attribute", renamed),
                          ("call-site argument", call_arg),
                          ("callee plumbing literal", plumbed_lit),
                          ("callee plumbing attribute", plumbed_attr)):
        changed = canonical.canonical_diff(base, canonical.canonical_proposals(f, bodies, parent))
        assert changed["changed"] == 1, (
            f"a {label} change inside extracted code was absorbed: {changed}")
        detail = changed["changed_details"]["S.x"]
        assert "literal/identifier changed" in detail, detail


def test_token_extract_plumbing_strict_absorption_with_parent_bodies():
    """Java token bodies through ``_strict_absorbed`` with ``parent_bodies``: clean
    parameter plumbing absorbs by both ids, while a changed callee plumbing
    statement or call-site argument moves the strict id (shape stays absorbed)."""
    from deixon_engine.guard import java_canonical as jc

    def jb(name, body):
        return jc.JavaBody(name, tuple(jc.tokens(body)))

    parent = {"m.run": jb("m.run",
        "a = this.x; this.y = a; b = a + 1; this.z = b; return b;")}
    after = {
        "m.run": jb("m.run", "b = this._part(this.x); this.z = b; return b;"),
        "m._part": jb("m._part", "a = v; this.y = a; b = a + 1; return b;"),
    }
    cases = {
        "callee plumbing literal": {
            **after, "m._part": jb("m._part", "a = v + 1; this.y = a; b = a + 1; return b;")},
        "callee plumbing attribute": {
            **after, "m._part": jb("m._part", "a = this.w; this.y = a; b = a + 1; return b;")},
        "call-site argument": {
            **after, "m.run": jb("m.run", "b = this._part(this.w); this.z = b; return b;")},
        "literal": {
            **after, "m._part": jb("m._part", "a = v; this.y = a; b = a + 2; return b;")},
        "attribute": {
            **after, "m._part": jb("m._part", "a = v; this.other = a; b = a + 1; return b;")},
    }
    p = [{"state": ["S.x"], "functions": ["m.run"], "writers": {"S.x": ["m.run"]}, "kind": "race"}]
    f = [{"state": ["S.x"], "functions": ["m.run", "m._part"],
          "writers": {"S.x": ["m.run"]}, "kind": "race"}]
    base = canonical.canonical_proposals(p, parent)
    clean = canonical.canonical_proposals(f, after, parent)
    d = canonical.canonical_diff(base, clean)
    assert d["new"] == 0 and d["vanished"] == 0 and d["changed"] == 0 and d["fyi"] == 0, (
        f"token extract-method plumbing reported drift: {d}")
    assert clean[("S.x",)]["functions"] == base[("S.x",)]["functions"], clean[("S.x",)]
    for label, bodies in cases.items():
        changed = canonical.canonical_diff(base, canonical.canonical_proposals(f, bodies, parent))
        assert changed["changed"] == 1, (
            f"token {label} change inside extracted code was absorbed: {changed}")
        assert "literal/identifier changed" in changed["changed_details"]["S.x"], changed


        detail = changed["changed_details"]["S.x"]
        assert "literal/identifier changed" in detail, detail


def test_structural_and_sequential_tracks_enter_the_canonical_set(tmp_path):
    """The guard derives slices from every track, not only scored + pattern."""
    root = tmp_path / "tree"
    (root / "pkg").mkdir(parents=True)
    (root / "pkg" / "__init__.py").write_text("")
    shutil.copytree(REPO / "tests" / "fixtures" / "python" / "structural" / "shapes", root / "pkg" / "shapes")
    shutil.copytree(REPO / "tests" / "fixtures" / "python" / "inittrack" / "lc", root / "pkg" / "lc")
    props, _, idx = jit._propose(root)
    tracks = {p.get("track") for p in props}
    assert {"structural", "sequential"} <= tracks, (
        f"the structural/sequential tracks were dropped before the canonical form: {sorted(tracks)}")
    bodies = canonical.function_bodies(root, idx)
    full = canonical.canonical_proposals(props, bodies)
    old = canonical.canonical_proposals(
        [p for p in props if p.get("track") in ("scored", "pattern")], bodies)
    grown = set(full) - set(old)
    for track in ("structural", "sequential"):
        states = {tuple(sorted(p.get("state") or ())) for p in props if p.get("track") == track}
        # a track enters the canonical set by adding a key or by adding its kind to a shared
        # key's kinds axis (kinds accumulate across tracks per key): since the W2-06 gate, the
        # scored proposals cover every sequential state, so sequential enters via kinds.
        entered = {k for k in states
                   if track in full.get(k, {}).get("kinds", ())
                   and track not in old.get(k, {}).get("kinds", ())}
        assert entered, f"the {track} track entered no canonical entry (grown {sorted(grown)})"


def test_kinds_come_from_the_proposal_track_and_the_delta_names_an_added_kind():
    """`track` is the proposal field that names the kind; the canonical kinds axis
    and the delta read it, so a kind appears as 'kind added: ...'."""
    key = ("pkg.m.C.x",)
    old = canonical.canonical_proposals(
        [{"state": ["pkg.m.C.x"], "functions": [], "writers": {}}], {})
    new = canonical.canonical_proposals(
        [{"state": ["pkg.m.C.x"], "functions": [], "writers": {}, "track": "race"}], {})
    assert new[key]["kinds"] == ["race"], (
        f"canonical_proposals did not read the proposal's track as its kind: {new[key]['kinds']}")
    cd = canonical.canonical_diff(old, new)
    assert cd["changed"] == 1 and cd["changed_details"]["|".join(key)] == "kind added: race", cd


# --------------------------------------------------------------------------- the breaks, replayed

# a canonical form that keeps whatever order a set iteration gave: the writer lists and the state tuple stop
# being sorted, so ids and code hashes follow the hash seed
UNSORTED_IN_SET_ORDER = textwrap.dedent("""\
    _real = jit.canonical_proposals
    def _loose(props, bodies, **kw):
        return {tuple(set(k)): {"writers": {s: list(set(w)) for s, w in v["writers"].items()},
                                "functions": list(set(v["functions"])),
                                "kinds": list(v["kinds"])}
                for k, v in _real(props, bodies, **kw).items()}
    jit.canonical_proposals = _loose
    """)


def _reads_a_state_directory(marker: Path):
    """A derivation that folds in a file an earlier run wrote beside the code: the cause this report looked for."""
    real = jit._propose

    def _propose(root):
        props, secs, idx = real(root)
        if marker.exists() and props:
            props = props + [{**props[0], "state": [props[0]["state"][0] + ".from_state_dir"]}]
        return props, secs, idx
    return _propose


def _name_is_the_tree_id():
    """T16's break: the name is the package's git tree id again, so a link's target, an attribute, an eol rule
    and export-subst move the archive and not the name."""
    def _input_name(repo, ref, pkg):
        return {"input": jit._pkg_tree(repo, ref, pkg), "why_unnamed": None, "closure": []}
    return _input_name


def _cache_keyed_by_the_package():
    """T16/N5's break: a cache key that names the package instead of the input, so one tree is served another
    tree's entry."""
    def _input_name(repo, ref, pkg):
        return {"input": pkg, "why_unnamed": None, "closure": []}
    return _input_name


def _closure_dropped():
    """T16(1)'s break: the package's own archive only, so a symlink's target is not part of the name -- the
    defect the tree id had. (A closure read from separate limited archives cannot be told apart on git 2.39.5:
    a limited archive drops an export-ignored target exactly as the whole-ref view does.)"""
    def _input_name(repo, ref, pkg):
        pathspec = pkg.rstrip("/") or "."
        blob = jit._archive(repo, ref, pathspec)
        members = jit._members(blob) if blob else []
        return {"input": jit._view(members) if members else None, "why_unnamed": None, "closure": []}
    return _input_name


def _absence_is_a_match():
    """D6's break: a store with slices and no derivation (one approved before the key existed) is treated as if
    it recorded the current input, so the unchecked class becomes a wrong refusal."""
    real = jit._moved_slices

    def _moved(old, canon, record):
        if old.get("slices") and not old.get("derivation"):
            return real({**old, "derivation": record}, canon, record)
        return real(old, canon, record)
    return _moved


def _interpreter_dropped():
    """D8's break: the interpreter is left out of the equality, so a second Python is refused as a defect."""
    return lambda: ("input", "engine", "language")


def _cache_stem_without_the_interpreter():
    """D8's other break: one entry serves both interpreters, so the record names a producer that did not produce
    the set."""
    return lambda name, interpreter: name.get("input")


def _records_the_loaded_set():
    """D2's break, the built behaviour: a cache hit records this process's loaded files rather than the entry's
    own, so the store names an engine that did not produce the slices."""
    real = jit._producer
    return lambda entry_name, entry: {**real(entry_name, entry),
                                      "engine": jit._engine_digest(jit._loaded_engine_files())}


def _input_only():
    """T15's break: only the input is compared, so an engine change is refused as a defect."""
    return lambda: ("input",)


def _any_dict_is_the_persons_yes():
    """D3's break: any dict passes for the person's accepting record."""
    return lambda decided_by: isinstance(decided_by, dict)


def _no_undo():
    """D5's break: the refusal keeps the derivation it cached, so a fixed cause is refused again."""
    return lambda entry: False


def _drop_the_shims():
    """T17's break: the dxshim modules outside the digest again."""
    return lambda: []


def _receipt_before_the_check():
    """T19's break: the receipt written where it used to be, before the derivation and the check."""
    from deixon_engine.workflow import carry
    from deixon_engine.workflow.active import write_approved
    real = carry.carry_check                    # captured before the patch lands

    def _check(pkgroot, findings_root, kept):
        rec = real(pkgroot, findings_root, kept)
        return write_approved(Path(pkgroot), rec) if rec is not None else None
    return _check


def _drop_a_carried_key():
    """T20's break: one carried key left out of the rebuild."""
    return ("dropped", "kept_by_person")


def _nobody_is_asked():
    """The tool's break: the escape is taken without the person, by a fabricated accepting record."""
    async def _yes(repo, store, pkg, refusal, ctx):
        return {"action": "accept", "request_id": "nobody", "client": "scripted"}, None
    return _yes


def _prefix_is_the_raw_argument():
    """M1's break: the prefix is the pathspec as written, so ``./pkg`` puts the package's own members outside."""
    return lambda pathspec: pathspec


def _a_target_through_a_directory_link_is_dangling():
    """M2's break: the target must itself be a member, so a path through a symlinked directory dangles."""
    return lambda path, kinds: path if path in kinds else None


def _an_empty_archive_is_not_recognised():
    """M3's break, as the fix moves it: a tar with no member is not told from one that cannot be read, so a
    wholly export-ignored package is unnamed for the wrong reason ("not readable") instead of "empty". The
    crash M3 fixed is gone from this path -- ``_input_name`` turns a read error into a reason -- so what a test
    can still observe is the reason, and the reader of a store must be able to trust it."""
    return lambda blob: False


def _link_target_out_of_the_member_digest():
    """L4's break: a symlink contributes no digest, so repointing it at equal bytes moves nothing."""
    real = jit._members

    def _members(blob):
        return [(p, k, "" if k == "symlink" else d, l) for p, k, d, l in real(blob)]
    return _members


def _the_changed_kind_dropped():
    """F2's break, which is the comparison the last commit shipped: an id that stands is not a moved id, so a
    hash-only difference under an **equal** record is written silently, and the next run reports it as the
    tree's. The interpreter stop is left in place: it is the record equality, not this loop."""
    def _moved(old, canon, record):
        was, prev = old.get("slices") or {}, old.get("derivation") or {}
        if not record or not record.get("input") or not prev.get("input"):
            return []
        if any(prev.get(f) != record.get(f) for f in jit.RECORD_FIELDS):
            return []
        now = {"|".join(k): jit.code_hash(v) for k, v in canon.items()}
        out = []
        for k in sorted(set(was) | set(now)):
            if k not in now:
                out.append({"id": k, "kind": "removed", "code_hash": (was.get(k) or {}).get("code_hash")})
            elif k not in was:
                out.append({"id": k, "kind": "added", "code_hash": now[k]})
        return out
    return _moved


def _a_removed_id_loses_its_hash():
    """F6's break: a removed id carries no content, so the yes the person gives is not bound to the hash the
    store held for it."""
    real = jit._moved_slices

    def _moved(old, canon, record):
        return [{k: v for k, v in m.items() if not (k == "code_hash" and m["kind"] == "removed")}
                for m in real(old, canon, record)]
    return _moved


def _any_read_error_is_empty():
    """F5's break: every ``tarfile.ReadError`` reads as an empty archive again, so a truncated or corrupt one
    gives the namer part of its bytes as a full name -- a name that cannot move."""
    real = jit._members

    def _members(blob):
        try:
            return real(blob)
        except jit.tarfile.ReadError:
            return []
    return _members


def _no_find_spec_arm():
    """F4's break: the shim root comes from ``sys.modules`` or the checkout only, so a cold lookup in an
    installed wheel finds no directory and rejects every entry."""
    return lambda name, *a, **k: None


def _the_escape_ignores_the_code_hashes():
    """L1's break: the moved list carries ids and kinds only, so a yes is spent on another content."""
    real = jit._moved_slices

    def _moved(old, canon, record):
        return [{k: v for k, v in m.items() if k != "code_hash"} for m in real(old, canon, record)]
    return _moved


def _unlink_only_the_served_entry():
    """L3's break: only the file served is removed, so another entry under the stem serves the refused set."""
    def _forget(entry):
        if entry is None:
            return False
        p = Path(entry)
        if not p.is_file():
            return False
        p.unlink()
        return True
    return _forget


# the cache-hit probe's breaks, exec'd inside the fresh process after the engine is imported
SHIM_LOOKUP_BREAK = textwrap.dedent("""\
    _real_lookup = jit._lookup
    def _lookup(directory, stem):
        for f in sorted(directory.glob(f"{stem}-*.json"), key=lambda f: f.stat().st_mtime, reverse=True):
            try:
                d = json.loads(f.read_text())
                files = d["engine_files"]
            except (OSError, ValueError, KeyError, TypeError):
                continue
            if isinstance(files, list) and f.name == f"{stem}-{jit._engine_digest(files)}.json":
                f.touch()
                return f, d
        return None
    jit._lookup = _lookup
    """)

SHIM_ROOT_BREAK = textwrap.dedent("""\
    _real_root = jit._shim_root
    jit._shim_root = lambda: _real_root() if "dxshim" in sys.modules else None
    """)


def _strict_erased():
    """The strict identity folded back into the shape id: literals and attribute names vanish again."""
    return lambda node, keep_attrs=None: canonical.canon_id(node, keep_attrs=keep_attrs)


def _only_scored_and_pattern_tracks():
    """The guard proposer ignoring the structural and sequential tracks again."""
    from deixon_engine.survey.slices import scored_of
    return lambda d: scored_of(d) + (d.get("pattern_proposals") or [])


def _kinds_read_only_the_old_kind_field():
    """The kinds axis reading p.get('kind') only, which proposals never carry."""
    return lambda p: [p["kind"]] if p.get("kind") else []


def _strict_absorption_dropped():
    """Strict identity computed per after-function without extract-method absorption again."""
    return lambda name, node, bodies, cache, keep, known, target, same_name, own_strict: own_strict


def _strict_absorption_blinds_to_content():
    """Absorbed functions inherit the parent strict id even when their content changed."""
    return lambda name, node, bodies, cache, keep, known, target, same_name, own_strict: cache.qid(target, keep)


def _strict_absorption_tolerates_threshold():
    """The previous threshold-based strict absorption: masks a moved call-site argument."""
    from collections import Counter

    def absorb(name, node, bodies, cache, keep, known, target, same_name, own_strict):
        keep_set = set(keep)
        strict_mine = canonical.statement_multiset(node, keep_set, shape=False)
        if same_name:
            expanded = strict_mine + Counter()
            for callee in canonical._callees(node, known):
                if callee in bodies and callee != name:
                    expanded += canonical.statement_multiset(bodies[callee], keep_set, shape=False)
            before = cache.sms(target, keep)
            kept = sum((before & expanded).values()) / max(sum(before.values()), 1)
        else:
            before = cache.sms(target, keep)
            kept = sum((strict_mine & before).values()) / max(sum(strict_mine.values()), 1)
        return cache.qid(target, keep) if kept >= canonical.MERGE_THRESHOLD else own_strict

    return absorb


def test_the_mutations_are_caught_by_the_tests_above(tmp_path, monkeypatch, tools):
    """Rule 12's replay: each break of a gate is driven through the fixture its guard uses, and the guard's own
    assertion must fail with the break applied. Every ``match`` below is an assertion of the driven test itself,
    never a sentence of the product's prose: a reworded message must not silently unhook the replay."""
    import deixon_engine.mcp.server as server

    # 1. the hash seed: the canonical form stops sorting, so two processes disagree on the recorded hashes
    with monkeypatch.context() as m:
        m.setattr(sys.modules[__name__], "SEED_BREAK", UNSORTED_IN_SET_ORDER)
        with pytest.raises(AssertionError, match="the same ids came back with different code hashes"):
            test_a_second_process_under_another_hash_seed_records_the_same_slice_ids(tmp_path / "seed")

    # 2. a mutable state directory: the cold derivation comes back with a slice the warm one did not have
    state_repo = tmp_path / "state"
    with monkeypatch.context() as m:
        m.setattr(jit, "_propose", _reads_a_state_directory(state_repo / ".deixon" / "warm.json"))
        with pytest.raises(AssertionError, match="a cached derivation and a fresh one disagree"):
            test_a_cached_and_a_cold_derivation_record_the_same_slice_ids(state_repo)

    # 3. a cache keyed by the package: the new tree is served the old tree's set
    with monkeypatch.context() as m:
        m.setattr(jit, "_input_name", _cache_keyed_by_the_package())
        with pytest.raises(AssertionError, match="the new tree was served the old tree's set"):
            test_a_changed_tree_gets_its_own_set_and_not_the_previous_one(tmp_path / "cache")

    # 4. the refusal removed: the moved set is written again, which is the reversion of this change
    with monkeypatch.context() as m:
        m.setattr(jit, "_moved_slices", lambda old, canon, record: [])
        with pytest.raises(AssertionError, match="the approval wrote a store whose slice set moved"):
            test_an_approval_refuses_a_set_that_moved_with_its_input_unchanged(tmp_path / "guard", m)

    # 5. the escape: any dict passes for the person's yes, so an agent can replace the baseline
    with monkeypatch.context() as m:
        m.setattr(jit, "_person_accepted", _any_dict_is_the_persons_yes())
        with pytest.raises(AssertionError, match="was taken as the person's yes"):
            test_the_escape_is_bound_to_the_moved_ids_digest(tmp_path / "escape", m)

    # 6. the undo: the refused derivation stays cached, so the fixed cause is refused again
    with monkeypatch.context() as m:
        m.setattr(jit, "_forget_entry", _no_undo())
        with pytest.raises(AssertionError, match="the refused approval left its derivation cached"):
            test_a_refusal_leaves_nothing_written_and_a_fixed_cause_approves(tmp_path / "undo", m)

    # 7. absence treated as a match: a store approved before the key existed is refused a set it cannot check
    with monkeypatch.context() as m:
        m.setattr(jit, "_moved_slices", _absence_is_a_match())
        with pytest.raises(AssertionError, match="records no derivation input was refused"):
            test_an_old_store_is_written_and_the_run_prints_the_caveat(tmp_path / "old", m, tools)

    # 8. the interpreter left out of the equality: a second Python is refused a legitimate set
    with monkeypatch.context() as m:
        m.setattr(jit, "RECORD_FIELDS", _interpreter_dropped()())
        with pytest.raises(AssertionError, match="another interpreter was refused"):
            test_the_interpreter_is_in_the_record_and_the_cache_stem(tmp_path / "interp", m)

    # 9. the interpreter left out of the cache stem: one entry serves both interpreters
    with monkeypatch.context() as m:
        m.setattr(jit, "_cache_stem", _cache_stem_without_the_interpreter())
        with pytest.raises(AssertionError, match="one cache entry served two interpreters"):
            test_the_interpreter_is_in_the_record_and_the_cache_stem(tmp_path / "stem", m)

    # 10. a cache hit records this process's loaded files: the store names an engine that made nothing
    with monkeypatch.context() as m:
        m.setattr(jit, "_producer", _records_the_loaded_set())
        with pytest.raises(AssertionError, match="recorded this process's loaded engine files"):
            test_a_cache_hit_records_the_producers_fields(tmp_path / "hit", m)

    # 11. only the input compared: an engine change is refused as a defect
    with monkeypatch.context() as m:
        m.setattr(jit, "RECORD_FIELDS", _input_only()())
        with pytest.raises(AssertionError, match="an engine change was refused as a defect"):
            test_a_moved_engine_is_written_not_refused_and_its_record_replaced(tmp_path / "engine", m)

    # 12. the name is the tree id again: a link's target, an attribute, an eol rule and export-subst vanish
    with monkeypatch.context() as m:
        m.setattr(jit, "_input_name", _name_is_the_tree_id())
        with pytest.raises(AssertionError, match="a committed export-ignore moved the archive and not the name"):
            test_the_name_is_complete_over_the_measured_mechanisms(tmp_path / "treeid")

    # 13. the closure from a limited archive: a target the whole-ref export drops moves the name
    with monkeypatch.context() as m:
        m.setattr(jit, "_input_name", _closure_dropped())
        with pytest.raises(AssertionError, match="a change to a symlink's target moved nothing"):
            test_the_name_is_complete_over_the_measured_mechanisms(tmp_path / "limited")

    # 14. the shims outside the digest: an edited dxshim file leaves the engine digest alone
    with monkeypatch.context() as m:
        m.setattr(jit, "_loaded_shim_files", _drop_the_shims())
        with pytest.raises(AssertionError, match="does not cover the dxshim modules"):
            test_the_derivation_runs_the_shim_so_the_digest_must_hold_it(tmp_path / "shims")

    # 15. the derivation reads outside <pkg> and the closure: the input-side instrument fires
    with monkeypatch.context() as m:
        m.setattr(sys.modules[__name__], "_READ_PATCH",
                  'open(str(root / "setup.py")).read()\n')
        with pytest.raises(AssertionError, match="the derivation read outside <pkg> and the closure"):
            test_the_derivation_reads_only_under_the_package_and_the_closure(tmp_path / "reads")

    # 16. the receipt before the check: a later refusal leaves one behind
    with monkeypatch.context() as m:
        import deixon_engine.workflow.carry as carry
        m.setattr(carry, "carry_check", _receipt_before_the_check())
        with pytest.raises(AssertionError, match="rewrote the approval receipt"):
            test_the_receipt_is_written_last(tmp_path / "receipt", m)

    # 17. one carried key left out of the rebuild: a decision the store held is erased
    with monkeypatch.context() as m:
        m.setattr(jit, "_CARRIED", _drop_a_carried_key())
        with pytest.raises(AssertionError, match="dropped the carried key"):
            test_every_carried_key_survives_an_approval(tmp_path / "carried")

    # 18. everything classified as complete: a Java moved set is refused
    with monkeypatch.context() as m:
        m.setattr(jit, "REFUSES_ON_MOVED", frozenset(LANGUAGES))
        with pytest.raises(AssertionError, match="a moved set there would be refused"):
            test_the_language_line(tmp_path / "languages", m, tools)

    # 19. nothing classified: the Python moved set is written
    with monkeypatch.context() as m:
        m.setattr(jit, "REFUSES_ON_MOVED", frozenset())
        with pytest.raises(AssertionError, match="no language refuses"):
            test_the_language_line(tmp_path / "none", m, tools)

    # 20. the tool takes the escape with nobody asked: a fabricated record replaces the baseline
    with monkeypatch.context() as m:
        m.setattr(server, "_moved_set_yes", _nobody_is_asked())
        with pytest.raises(AssertionError, match="MovedSetNeedsThePerson"):
            test_golden_approve_asks_the_person_before_storing_a_moved_set(tmp_path / "tool", m, tools)


    # 21. M1: the prefix is the raw pathspec, so './pkg' puts the package's members outside its own name
    with monkeypatch.context() as m:
        m.setattr(jit, "_prefix", _prefix_is_the_raw_argument())
        with pytest.raises(AssertionError, match="an edit inside the package moved nothing"):
            test_a_path_argument_spelled_differently_still_names_the_package(tmp_path / "dotslash")

    # 22. M2: a target reached through a symlinked directory is called dangling
    with monkeypatch.context() as m:
        m.setattr(jit, "_through_links", _a_target_through_a_directory_link_is_dangling())
        with pytest.raises(AssertionError, match="through a directory symlink moved the derivation and not the name"):
            test_a_link_through_a_symlinked_directory_names_its_target(tmp_path / "via-dir")

    # 23. M3: an archive with no member is not recognised as one, so a wholly export-ignored package is unnamed
    #     for the wrong reason and its reader cannot tell "nothing there" from "could not read it"
    with monkeypatch.context() as m:
        m.setattr(jit, "_carries_no_member", _an_empty_archive_is_not_recognised())
        with pytest.raises(AssertionError, match="not readable"):
            test_a_wholly_export_ignored_package_is_unnamed_and_approves(tmp_path / "ignored")

    # 24. M4: the audit's baseline is taken after the engine import, so yaml is never audited
    with monkeypatch.context() as m:
        m.setattr(sys.modules[__name__], "ALLOWED_THIRD_PARTY",
                  {k: v for k, v in ALLOWED_THIRD_PARTY.items() if k != "yaml"})
        with pytest.raises(AssertionError, match="not on the allow-list"):
            test_every_module_a_derivation_loads_is_engine_stdlib_shim_or_allow_listed(tmp_path / "audit")

    # 25. L1: the moved list carries no code hashes, so a yes is spent on the same ids with other content
    with monkeypatch.context() as m:
        m.setattr(jit, "_moved_slices", _the_escape_ignores_the_code_hashes())
        with pytest.raises(AssertionError, match="a yes for one moved set was spent"):
            test_the_escape_binds_the_moved_ids_code_hashes(tmp_path / "hashes", m)

    # 26. L3: only the served entry is removed, so another entry under the stem serves the refused set again
    with monkeypatch.context() as m:
        m.setattr(jit, "_forget_entry", _unlink_only_the_served_entry())
        with pytest.raises(AssertionError, match="a second entry under the stem can serve"):
            test_a_refusal_removes_every_entry_under_the_stem(tmp_path / "all-entries", m)

    # 27. L4: the MovedSetChanged path keeps the derivation it just stored
    with monkeypatch.context() as m:
        m.setattr(jit, "_discard_when_the_set_changed", lambda entry: False)
        with pytest.raises(AssertionError, match="the MovedSetChanged refusal left the derivation"):
            test_a_yes_that_no_longer_covers_the_set_also_discards_the_entry(tmp_path / "changed", m)

    # 28. L4: a symlink's target text is not in the member digest
    with monkeypatch.context() as m:
        m.setattr(jit, "_members", _link_target_out_of_the_member_digest())
        with pytest.raises(AssertionError, match="a symlink's target text was left out"):
            test_a_symlink_repointed_at_another_target_is_a_different_name(tmp_path / "repoint")

    # 29. L4: a cache hit ignores the entry's own shim list (B1's neighbour, in a fresh process)
    with monkeypatch.context() as m:
        m.setattr(sys.modules[__name__], "CACHE_BREAK", SHIM_LOOKUP_BREAK)
        with pytest.raises(AssertionError, match="a fresh process did not hit the derivation cache"):
            test_a_fresh_process_hits_the_derivation_cache(tmp_path / "shimlookup")

    # 30. B1: a cold lookup cannot find the shim root without importing dxshim
    with monkeypatch.context() as m:
        m.setattr(sys.modules[__name__], "CACHE_BREAK", SHIM_ROOT_BREAK)
        with pytest.raises(AssertionError, match="a fresh process did not hit the derivation cache"):
            test_a_fresh_process_hits_the_derivation_cache(tmp_path / "shimroot")

    # 31. F2: the `changed` kind dropped again (the comparison the last commit shipped), so a hash-only change
    #     under an equal record is written silently -- and B2's half stays: the record, not this loop, stops a
    #     second interpreter. T10(b) fails on the same break, on a machine with two CPythons.
    with monkeypatch.context() as m:
        m.setattr(jit, "_moved_slices", _the_changed_kind_dropped())
        with pytest.raises(AssertionError, match="was written as the new baseline"):
            test_a_hash_only_change_under_an_equal_record_is_a_moved_set(tmp_path / "hashonly", m)

    # 32. B1 on the verdict cache: the shim root cannot be found cold, so the stored verdict never matches
    with monkeypatch.context() as m:
        m.setattr(sys.modules[__name__], "VERDICT_BREAK", SHIM_ROOT_BREAK)
        with pytest.raises(AssertionError, match="the verdict cache never hits"):
            test_a_fresh_process_hits_the_verdict_cache(tmp_path / "verdict")

    # 33. F4: the installed-wheel arm removed, so a wheel install's cold lookup finds no directory to hash
    with monkeypatch.context() as m:
        m.setattr(importlib.util, "find_spec", _no_find_spec_arm())
        with pytest.raises(AssertionError, match="the shim root of an installed wheel"):
            test_the_shim_root_is_found_in_an_installed_wheel(tmp_path / "wheel", m)

    # 34. F5: every tar error reads as an empty archive, so a broken one is named from part of its bytes
    with monkeypatch.context() as m:
        m.setattr(jit, "_members", _any_read_error_is_empty())
        with pytest.raises(AssertionError, match="an archive that cannot be parsed was named from part of itself"):
            test_a_failed_read_is_unnamed_and_a_broken_archive_raises(tmp_path / "broken")

    # 35. F6: a removed id loses its code hash, so the yes is not bound to the content the store held
    with monkeypatch.context() as m:
        m.setattr(jit, "_moved_slices", _a_removed_id_loses_its_hash())
        with pytest.raises(AssertionError, match="a removed id does not carry the hash the store held"):
            test_every_moved_id_carries_the_code_hash_of_its_own_side(tmp_path / "removed-hash")

    # 36. strict identity erased again: a literal change no longer moves the strict id or the slice hash
    with monkeypatch.context() as m:
        m.setattr(canonical, "strict_id", _strict_erased())
        with pytest.raises(AssertionError, match="literal changed no strict id"):
            test_a_literal_or_attribute_rename_moves_the_slice_hash_and_the_delta_names_the_function()

    # 37. structural/sequential tracks dropped again: the derived canonical set stops growing
    with monkeypatch.context() as m:
        m.setattr(jit, "_guard_proposals", _only_scored_and_pattern_tracks())
        with pytest.raises(AssertionError, match="the structural/sequential tracks were dropped"):
            test_structural_and_sequential_tracks_enter_the_canonical_set(tmp_path / "tracks")

    # 38. kinds axis reads the absent `kind` field again: no kind added in the delta
    with monkeypatch.context() as m:
        m.setattr(canonical, "_proposal_kinds", _kinds_read_only_the_old_kind_field())
        with pytest.raises(AssertionError, match="did not read the proposal's track as its kind"):
            test_kinds_come_from_the_proposal_track_and_the_delta_names_an_added_kind()

    # 39. attribute sensitivity erased from the strict id: the attribute arm of the Python
    #     local-rename pin fails while its local arm still holds
    with monkeypatch.context() as m:
        m.setattr(canonical, "strict_id", _strict_erased())
        with pytest.raises(AssertionError, match="an attribute rename moved no strict id"):
            test_a_python_local_rename_keeps_both_ids_while_an_attribute_rename_moves_the_strict_id()

    # 40. strict absorption dropped again: extract-method with parameter plumbing reports drift
    with monkeypatch.context() as m:
        m.setattr(canonical, "_strict_absorbed", _strict_absorption_dropped())
        with pytest.raises(AssertionError, match="extract-method plumbing reported drift"):
            test_extract_method_plumbing_keeps_strict_identity_absorbed_but_a_change_still_moves_it()

    # 41. strict absorption blinds to content: a literal change inside extracted code is swallowed
    with monkeypatch.context() as m:
        m.setattr(canonical, "_strict_absorbed", _strict_absorption_blinds_to_content())
        with pytest.raises(AssertionError, match="a literal change inside extracted code was absorbed"):
            test_extract_method_plumbing_keeps_strict_identity_absorbed_but_a_change_still_moves_it()

    # 42. strict absorption tolerant again: a moved call-site argument is swallowed
    with monkeypatch.context() as m:
        m.setattr(canonical, "_strict_absorbed", _strict_absorption_tolerates_threshold())
        with pytest.raises(AssertionError, match="a call-site argument change inside extracted code was absorbed"):
            test_extract_method_plumbing_keeps_strict_identity_absorbed_but_a_change_still_moves_it()


# what the reads-audit probe execs before proposing: empty in the test, a read outside <pkg> in the replay
_READ_PATCH = ""
