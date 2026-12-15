"""The seven artefact families' bytes do not depend on PYTHONHASHSEED.

Each test builds its own fixture, runs the shipped producer in separate Python interpreters
under different hash seeds, and compares the bytes each interpreter leaves: findings, Inputs,
skeletons, canonical hashes, the golden store, spec bytes and run dirs.  A differing seed must
change none of them.

Rule 12, executable: ``MUTATIONS`` patches one anchor in a copy of the engine -- the anchor is
asserted to match the shipped source exactly once -- and runs the one named test in a
subprocess.  The mutation makes a set's iteration order reach the Inputs artefact, so the
byte comparison must redden; ``test_mutations_replay`` drives it and runs an unpatched copy
as its control.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path

import deixon_engine

ROOT = Path(__file__).resolve().parents[1]
HERE = Path(__file__).resolve()
ENGINE_PARENT = Path(os.path.abspath(deixon_engine.__file__)).parent.parent
SEEDS = (0, 1, 2, 3)

FINDINGS_SOURCE = '''import threading


class Sluice:
    def __init__(self):
        self._lock = threading.Lock()
        self.level = 0

    def drain(self):
        with self._lock:
            reading = self.level
            self.level = reading - 1
'''

INPUTS_MODULE = '''from __future__ import absolute_import


class Vessel:
    def __init__(self):
        self.tally = 0

    def add(self, n):
        self.tally = self.tally + n

    def clear(self):
        self.tally = 0
'''

GOLDEN_SOURCE = '''import threading


class Tallyboard:
    def __init__(self):
        self.heading = 0
        self.shadow = 0
        self._left = threading.Thread(target=self.bump)
        self._right = threading.Thread(target=self.bump)

    def start(self):
        self._left.start()
        self._right.start()

    def bump(self):
        cur = self.heading
        self.shadow = cur
        self.heading = cur + 1

    def reset(self):
        self.heading = 0
        self.shadow = 0
'''

QUARRY_SOURCE = '''import threading


class Quarry:
    def __init__(self):
        self._lock = threading.Lock()
        self.load = 0
        self._runner = threading.Thread(target=self._dig)

    def start(self):
        self._runner.start()

    def move(self, n):
        with self._lock:
            self.load = self.load + n

    def clear(self):
        with self._lock:
            self.load = 0

    def _dig(self):
        with self._lock:
            self.load = self.load - 1
'''


def _child_env(seed: int) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONHASHSEED", "PYTHONPATH")}
    env["PYTHONHASHSEED"] = str(seed)
    env["PYTHONPATH"] = os.pathsep.join([str(ENGINE_PARENT), str(ROOT / "shims" / "python")])
    return env


def _run_script(script: str, args: list[object], seed: int) -> subprocess.CompletedProcess:
    proc = subprocess.run(
        [sys.executable, "-B", "-c", script, *[str(a) for a in args]],
        capture_output=True, text=True, env=_child_env(seed), timeout=600)
    assert proc.returncode == 0, (
        f"the child under PYTHONHASHSEED={seed} failed ({proc.returncode}):\n"
        f"STDOUT:\n{proc.stdout[-2000:]}\nSTDERR:\n{proc.stderr[-4000:]}")
    return proc


def _collect(out: Path) -> dict[str, bytes]:
    return {p.relative_to(out).as_posix(): p.read_bytes()
            for p in sorted(out.rglob("*")) if p.is_file()}


def _artefacts_across_seeds(tmp_path: Path, name: str, script: str, *,
                            extra_args: tuple[object, ...] = (),
                            min_files: int = 1) -> dict[str, bytes]:
    first: dict[str, bytes] | None = None
    for seed in SEEDS:
        out = tmp_path / f"{name}-{seed}" / "out"
        out.mkdir(parents=True)
        _run_script(script, [out, *extra_args], seed)
        files = _collect(out)
        assert len(files) >= min_files, f"{name} under seed {seed} wrote only {sorted(files)}"
        if first is None:
            first = files
            continue
        assert set(files) == set(first), (
            f"PYTHONHASHSEED={seed} changed the {name} artefact set: {sorted(files)} vs {sorted(first)}")
        for rel in sorted(first):
            assert files[rel] == first[rel], (
                f"PYTHONHASHSEED={seed} changed the {name} artefact {rel}: "
                f"seed {SEEDS[0]} wrote {len(first[rel])} bytes, this seed wrote {len(files[rel])} bytes")
    assert first is not None and any(first.values()), f"{name}: the fixture produced no artefact bytes"
    return first


# -- findings ------------------------------------------------------------------------------------

def test_findings_artefact_is_byte_identical_across_hash_seeds(tmp_path):
    fixture = tmp_path / "findings-pit"
    (fixture / "orchard").mkdir(parents=True)
    (fixture / "orchard" / "sluice.py").write_text(FINDINGS_SOURCE)
    script = textwrap.dedent(r'''
        import json, sys
        from pathlib import Path
        from deixon_engine.findings import contract as C
        from deixon_engine.findings.store import Sighting, Store

        out = Path(sys.argv[1])
        root = Path(sys.argv[2])
        rel = "orchard/sluice.py"
        source = (root / rel).read_text()
        enc = C.encode(source, "Sluice.drain")
        ordinals = [2, 3]
        locator = C.sites_locator(rel, ordinals, C.span_digest(enc, ordinals), enc.probes)
        unit = {"path": rel, "function": "Sluice.drain", "text_digest": C.text_digest(source, "Sluice.drain")}
        record = C.mint_record(
            mode="code", kind="db-read-modify-write", unit=unit, basis="confirmed", locator=locator,
            witness={"artifact": "runs/r1/witness.json", "digest": "a" * 64, "scope": {"profile": "default"}},
            confirm_ref={"checker": "confirm", "scope": "Sluice.drain", "tree": "head"})
        store = Store(out / "findings-store")
        store.write(
            record,
            Sighting(round="r1", shape=record["shape"], text_digest=unit["text_digest"], locator=locator),
            sources={rel: source})
        req_unit = {"req": "REQ-7", "text_digest": C.requirements_text_digest("level >= 0")}
        req_record = C.mint_record(
            mode="requirements", kind="reading-differs", unit=req_unit, basis="read",
            locator=C.no_locator("read"))
        store.write(
            req_record,
            Sighting(round="r1", shape=req_record["shape"], text_digest=req_unit["text_digest"],
                     locator=req_record["locator"]))
        store.record_round({"round": "r1",
                            "records": sorted([record["fingerprint"], req_record["fingerprint"]])})
        export = store.export_round("r1", sources={rel: source})
        assert len(export["records"]) == 2, export
        (out / "findings.json").write_text(json.dumps(export, indent=1, sort_keys=True) + "\n")
    ''')
    files = _artefacts_across_seeds(tmp_path, "findings", script, extra_args=(fixture,), min_files=4)
    assert "findings.json" in files and files["findings.json"].strip()


# -- Inputs --------------------------------------------------------------------------------------

def test_inputs_artefact_is_byte_identical_across_hash_seeds(tmp_path):
    fixture = tmp_path / "inputs-pit"
    (fixture / "pkg").mkdir(parents=True)
    (fixture / "pkg" / "__init__.py").write_text("")
    for i in range(6):
        (fixture / "pkg" / f"m{i}.py").write_text(INPUTS_MODULE)
    script = textwrap.dedent(r'''
        import sys
        from pathlib import Path
        from deixon_engine.facts.contract import dumps, from_python
        from deixon_engine.index.python import build_index

        out = Path(sys.argv[1])
        root = Path(sys.argv[2])
        index = build_index(root)
        assert len(index.absolute_import) == 6, sorted(index.absolute_import)
        inputs = from_python(index)
        inputs.facts.seconds = 0.0  # the one measured wall-time field, not derived from the tree or the seed
        text = dumps(inputs)
        assert '"__set"' in text, "the fixture did not exercise a set in the Inputs encoding"
        (out / "inputs.json").write_bytes(text.encode("utf-8"))
    ''')
    files = _artefacts_across_seeds(tmp_path, "inputs", script, extra_args=(fixture,), min_files=1)
    assert b'"__set"' in files["inputs.json"]


# -- skeletons -----------------------------------------------------------------------------------

def test_skeleton_artefact_is_byte_identical_across_hash_seeds(tmp_path):
    fixture = tmp_path / "skeleton-pit"
    (fixture / "pkg").mkdir(parents=True)
    (fixture / "pkg" / "__init__.py").write_text("")
    (fixture / "pkg" / "quarry.py").write_text(QUARRY_SOURCE)
    script = textwrap.dedent(r'''
        import sys
        from pathlib import Path
        from deixon_engine.index.python import build_index
        from deixon_engine.skeleton.tla import generate

        out = Path(sys.argv[1])
        root = Path(sys.argv[2])
        index = build_index(root)
        sk = generate(index, ("pkg",), functions=["pkg.quarry.Quarry.move", "pkg.quarry.Quarry.clear"],
                       module="QuarrySlice")
        assert sk.slice is not None and "pkg.quarry.Quarry.load" in sk.text
        (out / "skeleton.tla").write_bytes(sk.text.encode("utf-8"))
    ''')
    files = _artefacts_across_seeds(tmp_path, "skeleton", script, extra_args=(fixture,), min_files=1)
    assert b"MODULE QuarrySlice" in files["skeleton.tla"]


# -- canonical hashes ----------------------------------------------------------------------------

def test_canonical_hashes_artefact_is_byte_identical_across_hash_seeds(tmp_path):
    fixture = tmp_path / "hashes-pit"
    (fixture / "pkg").mkdir(parents=True)
    (fixture / "pkg" / "__init__.py").write_text("")
    (fixture / "pkg" / "vessel.py").write_text(INPUTS_MODULE.replace("from __future__ import absolute_import\n\n", ""))
    script = textwrap.dedent(r'''
        import json, sys
        from pathlib import Path
        from deixon_engine.guard import jit
        from deixon_engine.guard.canonical import canonical_proposals, function_bodies
        from deixon_engine.index.python import build_index

        out = Path(sys.argv[1])
        root = Path(sys.argv[2])
        index = build_index(root)
        bodies = function_bodies(root, index)
        props = [{
            "state": ["pkg.vessel.Vessel.tally"],
            "functions": ["pkg.vessel.Vessel.add", "pkg.vessel.Vessel.clear"],
            "writers": {"pkg.vessel.Vessel.tally": ["pkg.vessel.Vessel.add", "pkg.vessel.Vessel.clear"]},
            "track": "scored",
        }]
        canon = canonical_proposals(props, bodies)
        assert canon, "the fixture yielded no canonical entry"
        hashes = {}
        for key, entry in sorted(canon.items()):
            slot = "|".join(key)
            hashes[slot] = {"code_hash": jit.code_hash(entry), "entry": entry}
        assert all(len(v["code_hash"]) == 16 for v in hashes.values()), hashes
        (out / "canonical-hashes.json").write_text(json.dumps(hashes, indent=1, sort_keys=True) + "\n")
    ''')
    files = _artefacts_across_seeds(tmp_path, "hashes", script, extra_args=(fixture,), min_files=1)
    parsed = json.loads(files["canonical-hashes.json"])
    assert parsed and all(len(v["code_hash"]) == 16 for v in parsed.values())


# -- golden store --------------------------------------------------------------------------------

def _git_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "golden-pit"
    (repo / "pkg").mkdir(parents=True)
    (repo / "pkg" / "__init__.py").write_text("")
    (repo / "pkg" / "tallyboard.py").write_text(GOLDEN_SOURCE)
    for args in (("init", "-q"), ("add", "-A"),
                 ("-c", "user.name=fixture", "-c", "user.email=fixture@example.com", "commit", "-qm", "base")):
        subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True)
    return repo


def test_golden_store_artefact_is_byte_identical_across_hash_seeds(tmp_path):
    repo = _git_repo(tmp_path)
    script = textwrap.dedent(r'''
        import os, sys
        from pathlib import Path
        os.environ.pop("DEIXON_REGISTRY", None)
        from deixon_engine.guard import jit

        out = Path(sys.argv[1])
        repo = sys.argv[2]
        store = out / "golden.json"
        data = jit.approve(repo, "HEAD", "pkg", store, cache=False)
        assert data["slices"], "the fixture yielded no slices"
        assert (data.get("derivation") or {}).get("input"), data.get("derivation")
        assert store.is_file()
    ''')
    files = _artefacts_across_seeds(tmp_path, "golden", script, extra_args=(repo,), min_files=2)
    store = json.loads(files["golden.json"])
    assert store["slices"] and store["derivation"]["input"]


# -- spec bytes ----------------------------------------------------------------------------------

def _quarry_tree(tmp_path: Path, name: str) -> Path:
    root = tmp_path / name
    (root / "pkg").mkdir(parents=True)
    (root / "pkg" / "__init__.py").write_text("")
    (root / "pkg" / "quarry.py").write_text(QUARRY_SOURCE)
    return root


def test_spec_bytes_artefact_is_byte_identical_across_hash_seeds(tmp_path):
    fixture = _quarry_tree(tmp_path, "spec-pit")
    script = textwrap.dedent(r'''
        import json, sys
        from pathlib import Path
        from deixon_engine.index.python import build_index
        from deixon_engine.skeleton.tla import generate, merge, record_mapping

        out = Path(sys.argv[1])
        root = Path(sys.argv[2])
        index = build_index(root)
        sk = generate(index, ("pkg",), functions=["pkg.quarry.Quarry.move", "pkg.quarry.Quarry.clear"],
                       module="QuarrySlice")
        agent_def = "\n\\* @origin agent\n\\* @code pkg.quarry.Quarry.move\nQuiesce == load = 0\n"
        existing = sk.text.replace("\n====\n", agent_def + "\n====\n")
        assert existing != sk.text
        merged = merge(existing, sk.text, index)
        assert "Quiesce" in merged.text and "Quiesce" in merged.kept
        mapping = record_mapping(merged.text, index)
        assert mapping.get("Quiesce"), mapping
        (out / "spec.tla").write_bytes(merged.text.encode("utf-8"))
        (out / "mapping.json").write_text(json.dumps(mapping, indent=1, sort_keys=True))
    ''')
    files = _artefacts_across_seeds(tmp_path, "specbytes", script, extra_args=(fixture,), min_files=2)
    assert b"Quiesce" in files["spec.tla"] and b"pkg.quarry.Quarry.move" in files["mapping.json"]


# -- run dirs ------------------------------------------------------------------------------------

def test_run_dir_artefact_is_byte_identical_across_hash_seeds(tmp_path):
    work = tmp_path / "run-work"
    script = textwrap.dedent(r'''
        import json, os, shutil, sys
        from pathlib import Path

        out = Path(sys.argv[1])
        work = Path(sys.argv[2])
        shutil.rmtree(work, ignore_errors=True)
        (work / "home").mkdir(parents=True)
        (work / "pool").mkdir(parents=True)
        os.environ["DX_HOME"] = str(work / "home")
        os.environ["DEIXON_RUN_POOL"] = str(work / "pool")
        os.environ.pop("DX_KEEP_ARTIFACTS", None)
        from deixon_engine import rundir

        rundir.os.getpid = lambda: 4242
        rundir.time.time = lambda: 1700000000.0
        rundir.time.monotonic = lambda: 1000.0
        rundir.os.urandom = lambda n: b"\x00" * n
        rundir._process_start = lambda pid: "fixture-start"
        rundir._statvfs = lambda path: os.statvfs_result(
            (1 << 20, 1 << 20, 10**9, 200000, 200000, 0, 0, 0, 0, 255))
        run = rundir.open(kind="fixture")
        (run.path / "notes.txt").write_bytes(b"run scratch bytes\n")
        index_bytes = rundir._index_path(run.run).read_bytes()
        closed = run.close(keep=True)
        kept = Path(closed["run_dir"])
        assert closed["run_dir_kept"] is True and kept.is_dir(), closed
        record = json.loads((kept / "run.json").read_text())
        assert record["pid"] == 4242 and record["start"] == "fixture-start", record
        assert record["kind"] == "fixture", record
        assert (kept / "notes.txt").read_bytes() == b"run scratch bytes\n"
        out.mkdir(parents=True, exist_ok=True)
        (out / "run.json").write_bytes((kept / "run.json").read_bytes())
        (out / "index.json").write_bytes(index_bytes)
        (out / "notes.txt").write_bytes((kept / "notes.txt").read_bytes())
        (out / "listing.txt").write_text("\n".join(sorted(p.name for p in kept.iterdir())) + "\n")
    ''')
    files = _artefacts_across_seeds(tmp_path, "rundir", script, extra_args=(work,), min_files=4)
    record = json.loads(files["run.json"])
    assert record["pid"] == 4242 and record["start"] == "fixture-start"


# -- rule 12: the mutation row and its replay ----------------------------------------------------

MUTATIONS = {
    "hash-seed-reaches-an-artefact": (
        "facts/contract.py",
        "        items = sorted((_enc(x) for x in v), key=lambda x: json.dumps(x, sort_keys=True))\n",
        "        items = list(_enc(x) for x in v)\n",
        "test_inputs_artefact_is_byte_identical_across_hash_seeds",
    ),
}


def test_mutations_are_one_row_with_a_unique_anchor():
    assert set(MUTATIONS) == {"hash-seed-reaches-an-artefact"}
    for name, (rel, old, new, test_name) in MUTATIONS.items():
        text = (ROOT / "src" / "deixon_engine" / rel).read_text()
        assert text.count(old) == 1, f"{name}: anchor matches {text.count(old)} times in {rel}"
        assert new != old, name
        assert callable(globals().get(test_name)), (name, test_name)


def _link(src: Path, dst: Path, rel: str, patches: dict) -> None:
    """Mirror ``src`` at ``dst`` with symlinks, except the patched file(s), which are real patched copies."""
    if rel in patches:
        old, new = patches[rel]
        text = src.read_text()
        assert text.count(old) == 1, f"stale mutation anchor in {rel}: matches {text.count(old)} times: {old!r}"
        dst.write_text(text.replace(old, new, 1))
    elif src.is_dir():
        dst.mkdir()
        for child in sorted(src.iterdir()):
            if child.name == "__pycache__":
                continue
            _link(child, dst / child.name, f"{rel}/{child.name}" if rel else child.name, patches)
    else:
        dst.symlink_to(src)


def _mutant(dest: Path, patches: dict) -> Path:
    """A whole engine under ``dest``, symlinked to the worktree's with only ``patches`` differing."""
    dest.mkdir(parents=True, exist_ok=True)
    _link(ROOT / "src" / "deixon_engine", dest / "deixon_engine", "", patches)
    return dest


def _pytest(test_name: str, mutant: Path, path: Path = HERE) -> subprocess.CompletedProcess:
    """One test of ``path``, in a subprocess importing the engine from ``mutant`` and never from the worktree."""
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    env["PYTHONPATH"] = str(mutant)
    where = subprocess.run([sys.executable, "-c", "import deixon_engine; print(deixon_engine.__file__)"],
                           cwd=ROOT, env=env, capture_output=True, text=True)
    assert str(mutant) in where.stdout, f"the subprocess imported {where.stdout.strip()}, not the mutant"
    return subprocess.run(
        [sys.executable, "-m", "pytest", str(path), "-k", test_name, "-o", "addopts=", "-o", "pythonpath=",
         "-p", "no:cacheprovider", "-q", "--no-header"],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=900)


def _summary(out: str) -> str:
    return next((ln.strip() for ln in reversed(out.splitlines()) if "passed" in ln or "failed" in ln), "")


def _failing_assert(out: str) -> str:
    lines = out.splitlines()
    for i, line in enumerate(lines):
        if line.startswith("E "):
            for j in range(i - 1, max(-1, i - 4), -1):
                if lines[j].lstrip().startswith(">"):
                    return lines[j].strip() + " | " + line.strip()
            return line.strip()
    return ""


def test_mutations_replay(tmp_path):
    """The row makes the seed reach the Inputs artefact and fails its test; an unpatched copy passes."""
    survived = []
    for name, (rel, old, new, test_name) in MUTATIONS.items():
        result = _pytest(test_name, _mutant(tmp_path / name, {rel: (old, new)}))
        out = result.stdout + result.stderr
        print(f"\n[mutation] {name} -> {test_name}: {_summary(out)}")
        print(f"[mutation] {name} failing assert: {_failing_assert(out)}")
        if result.returncode == 0 or "1 failed" not in out:
            survived.append(f"{name}: {test_name} did not fail ({_summary(out) or result.returncode})")
    control = _pytest("test_inputs_artefact_is_byte_identical_across_hash_seeds",
                      _mutant(tmp_path / "control", {}))
    print(f"\n[mutation] control -> test_inputs_artefact_is_byte_identical_across_hash_seeds: "
          f"{_summary(control.stdout)}")
    assert control.returncode == 0, (
        f"the harness fails the control without any mutation: {_summary(control.stdout)}\n"
        f"{control.stdout[-3000:]}\n{control.stderr[-2000:]}")
    assert survived == [], survived
