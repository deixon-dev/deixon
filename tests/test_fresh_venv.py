"""The fresh-venv smoke: the built wheel, installed into a fresh venv, calls every capability entry point.

Three ledger rows name this file, one fixture family:

* rank 21 / C11.2 (the oracle) -- a fresh venv with the built wheel, one call per capability entry point,
  the reply coming from the installed wheel only, and a replay row that drops a data file from the wheel;
* rank 60 / C11.4 (anti-vacuity) -- the smoke calls the capability, against the wheel, and a replay row
  that makes the smoke import from the source tree instead of the wheel;
* rank 61 / C11.6 (minimum evidence) -- the same per-entry-point smoke and the same data-file row as
  rank 21, in this one file.

The wheel is built from the tree's own ``pyproject.toml``/``src``/``shims`` into a private symlink
mirror (never the working tree directly), installed with ``pip install --no-deps --no-index`` into a
fresh venv, and driven through the shipped ``deixon_engine.mcp.headless.call_tool``, which launches
``python -m deixon_engine.mcp``.  The representative capability tools are the ones the instrument
enumerates under C11.6: ``first_look_report``, ``propose_slices``, ``module_check``,
``confirm_counterexample``, ``confirm_alloy_instance``, ``review_diff``, ``golden_run``,
``analyse_requirements``, ``prerequisites``, ``read_skill``, ``collect_issue_bundle``, ``tla_check``
and ``alloy_check``.  Every fixture below is constructed here with its own names.

Two things prove the reply is the wheel's and not the source tree's:

* the child asserts ``deixon_engine``, ``dxshim`` and the headless client itself resolve inside the
  venv's site-packages, and no source directory is on its path; and
* a decoy source tree beside the venv carries a sentinel ``skills/start.md``; ``read_skill("start")``
  must return the wheel's bytes, never the sentinel.

Rule 12, executable: each ``MUTATIONS`` row patches one anchor (asserted to match once) in a copy of the
shipped tree -- ``pyproject.toml`` for the dropped data file, ``mcp/headless.py`` for the source-tree
smoke -- and runs the named test in a subprocess.  ``test_mutations_replay`` drives every row and runs
an unpatched control first.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import zipfile
from dataclasses import dataclass
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
HERE = Path(__file__).resolve()
#: The tree the wheel is built from; a mutation replay points this at a patched mirror.
TREE = Path(os.environ.get("DX_FRESH_VENV_TREE", str(ROOT))).resolve()

#: The decoy source tree's skill text: if any call serves this, the smoke reached the source tree.
SOURCE_SENTINEL = "SOURCE-TREE-SENTINEL: this skill text exists only in the decoy source tree.\n"

#: The capability entry points C11.6 enumerates, one tool each.
CAPABILITY_TOOLS = {
    "C1a/C1b.first_look_report": "first_look_report",
    "C1a/C1b.propose_slices": "propose_slices",
    "C1a/C1b.module_check": "module_check",
    "C1a/C1b.confirm_counterexample": "confirm_counterexample",
    "C1a/C1b.confirm_alloy_instance": "confirm_alloy_instance",
    "C2.review_diff": "review_diff",
    "C2.golden_run": "golden_run",
    "C3.analyse_requirements": "analyse_requirements",
    "C7.prerequisites": "prerequisites",
    "C12.read_skill": "read_skill",
    "C14.collect_issue_bundle": "collect_issue_bundle",
    "C13.tla_check": "tla_check",
    "C13.alloy_check": "alloy_check",
}


# ------------------------------------------------------------------------------------ fixture texts

LEDGER_SOURCE = '''\
import threading


class Ledger:
    def __init__(self):
        self.total = 0
        self._lock = threading.Lock()

    def add(self, amount):
        old = self.total
        self.total = old + amount

    def clear(self):
        self.total = 0
'''

VAULT_TLA = r'''---------------------------- MODULE Vault ----------------------------
\* Constructed control: every lint accepts it.
EXTENDS Naturals

\* @bound MaxUnits held
CONSTANT MaxUnits

VARIABLES held, closed
vars == <<held, closed>>

Init == held = 0 /\ closed = FALSE

\* @code VaultService.hold
Hold == /\ held < MaxUnits
        /\ held' = held + 1
        /\ UNCHANGED closed

\* End: every unit is held and the run is closed.
\* @saturation
Done == closed /\ UNCHANGED vars

Next == Hold \/ (closed = FALSE /\ closed' = TRUE /\ UNCHANGED held) \/ Done

Spec == Init /\ [][Next]_vars /\ WF_vars(Hold)

TypeOK == /\ held \in 0..MaxUnits
          /\ closed \in BOOLEAN

\* @req R1
Conserved == held \in 0..MaxUnits

\* @req R2
EventuallyClosed == []<>(closed)
=============================================================================
'''

VAULT_CFG = '''\
SPECIFICATION Spec
CONSTANT MaxUnits = 2
INVARIANT TypeOK
INVARIANT Conserved
PROPERTY EventuallyClosed
'''

VAULT_ALLS = '''\
module vault_shipping
-- Constructed control: every lint accepts it.
sig Parcel {}
sig Released in Parcel {}
sig Dispatch { parcel: one Parcel }

-- @code DispatchService.release
fact OnlyReleasedDispatched { Dispatch.parcel in Released }

-- @req R1
assert UnreleasedNeverDispatched { all p: Parcel - Released | no parcel.p }

run Witness { some Dispatch } for 3
check UnreleasedNeverDispatched for 3
'''

VAULT_REQS = "R1. A parcel is dispatched only after it is released.\n"

MODULE_CHECK_SOURCE = '''\
import threading


class VaultService:
    def __init__(self):
        self.held = 0

    def hold(self):
        old = self.held
        self.held = old + 1
        return self.held
'''

MODULE_CHECK_TLA = r'''---------------------------- MODULE VaultSpec ----------------------------
\* vault.service.VaultService used under a caller-held lock: each hold is one atomic step.
EXTENDS Naturals, FiniteSets

VARIABLES held, pc

Threads == {"a", "b"}

vars == <<held, pc>>

TypeOK == /\ held \in 0..2
          /\ pc \in [Threads -> {"idle", "done"}]

Init == /\ held = 0
        /\ pc = [t \in Threads |-> "idle"]

\* @code VaultService.hold
Hold(t) == /\ pc[t] = "idle"
           /\ held' = held + 1
           /\ pc' = [pc EXCEPT ![t] = "done"]

\* @saturation
Done == /\ \A t \in Threads : pc[t] = "done"
        /\ UNCHANGED vars

Next == \/ \E t \in Threads : Hold(t)
        \/ Done

Spec == Init /\ [][Next]_vars
=============================================================================
'''

CONFIRM_SOURCE = '''\
import threading


def note(value):
    return value


class LedgerService:
    def __init__(self):
        self.val = 0
        self._worker = threading.Thread(target=self._run)

    def start(self):
        self._worker.start()

    def _run(self):
        self.incr()

    def incr(self):
        v = self.val
        note(v)
        self.val = v + 1
'''

CONFIRM_TLA = r'''---------------------------- MODULE Ledger ----------------------------
\* ledgerapp.ops.LedgerService.incr run by two threads: read self.val into v, then write v + 1.
EXTENDS Naturals

VARIABLES
    \* @code LedgerService.val
    val,
    \* @code LedgerService.incr.v
    tmp,
    \* per-thread program counter
    pc

Threads == {"a", "b"}
vars == <<val, tmp, pc>>

TypeOK == /\ val \in 0..2
          /\ tmp \in [Threads -> 0..2]
          /\ pc \in [Threads -> {"read", "write", "done"}]

Init == /\ val = 0
        /\ tmp = [t \in Threads |-> 0]
        /\ pc = [t \in Threads |-> "read"]

\* @code LedgerService.incr
\* @at ledgerapp/ops.py: v = self.val within LedgerService.incr
Read(t) == /\ pc[t] = "read"
           /\ tmp' = [tmp EXCEPT ![t] = val]
           /\ pc' = [pc EXCEPT ![t] = "write"]
           /\ UNCHANGED val

\* @code LedgerService.incr
Write(t) == /\ pc[t] = "write"
            /\ val' = tmp[t] + 1
            /\ pc' = [pc EXCEPT ![t] = "done"]
            /\ UNCHANGED tmp

\* @saturation
Done == /\ \A t \in Threads : pc[t] = "done"
        /\ UNCHANGED vars

Next == \/ \E t \in Threads : Read(t) \/ Write(t)
        \/ Done

Spec == Init /\ [][Next]_vars

\* Every finished call is counted.
NoLostUpdate == (\A t \in Threads : pc[t] = "done") => val = 2
=============================================================================
'''

BOX_SOURCE = '''\
class Box:
    def __init__(self):
        self.items = []
        self.size = 0

    def add(self, x):
        self.items.append(x)

    def fill(self, x):
        self.add(x)
'''

BOX_ALLS = '''\
module BoxStruct
open util/ordering[State]
sig Item {}
sig State { items: set Item, size: Int }
pred init[s: State] { no s.items and s.size = 0 }
-- @code box.Box.add
pred Op_add[s, s2: State] {
  some e: Item - s.items | s2.items = s.items + e
  s2.size = s.size
}
-- @code box.Box.add
fact Trace {
  init[first]
  all s: State - last | Op_add[s, s.next]
}
run Witness { some s: State | some s.items } for 3 State, 3 Item, 4 Int
assert SizeMatches { all s: State | #(s.items) = s.size }
check SizeMatches for 3 State, 3 Item, 4 Int
'''

GOLDEN_SOURCE = '''\
import threading


class Counter:
    def __init__(self):
        self.val = 0
        self._t = threading.Thread(target=self.incr)
        self._u = threading.Thread(target=self.incr)

    def start(self):
        self._t.start()
        self._u.start()

    def incr(self):
        v = self.val
        self.val = v + 1
'''


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    return path


def _git(repo: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-C", str(repo), *args], check=True, capture_output=True, text=True,
        env={**os.environ, "GIT_AUTHOR_NAME": "fixture", "GIT_AUTHOR_EMAIL": "fixture@example.invalid",
             "GIT_COMMITTER_NAME": "fixture", "GIT_COMMITTER_EMAIL": "fixture@example.invalid"})


def _fixtures(base: Path) -> dict:
    """Every constructed fixture the smoke calls need, with its own names and paths."""
    base.mkdir(parents=True, exist_ok=True)
    out: dict = {}

    app = base / "ledger_app"
    _write(app / "ledger" / "__init__.py", "")
    _write(app / "ledger" / "store.py", LEDGER_SOURCE)
    out["app"] = app

    issue = base / "issue_tree"
    note = _write(issue / "note.txt", "constructed fresh-venv smoke failure\n")
    out["issue"], out["issue_note"] = issue, note

    tla = base / "tla_fixture"
    _write(tla / "Vault.tla", VAULT_TLA)
    _write(tla / "Vault.cfg", VAULT_CFG)
    out["tla_module"], out["tla_cfg"] = tla / "Vault.tla", tla / "Vault.cfg"

    als = base / "alloy_fixture"
    _write(als / "vault.als", VAULT_ALLS)
    _write(als / "req.md", VAULT_REQS)
    out["als_model"], out["als_reqs"] = als / "vault.als", als / "req.md"

    mod = base / "vault_app"
    _write(mod / "vault" / "__init__.py", "")
    _write(mod / "vault" / "service.py", MODULE_CHECK_SOURCE)
    mod_tla = _write(mod / "vault" / ".deixon" / "VaultSpec.tla", MODULE_CHECK_TLA)
    mod_cfg = _write(mod / "vault" / ".deixon" / "VaultSpec.cfg",
                     "SPECIFICATION Spec\nINVARIANT TypeOK\n")
    out["module_root"], out["module_tla"], out["module_cfg"] = mod, mod_tla, mod_cfg

    confirm = base / "confirm_app"
    pkg = confirm / "ledgerapp"
    _write(pkg / "__init__.py", "")
    _write(pkg / "ops.py", CONFIRM_SOURCE)
    conf_tla = _write(pkg / ".deixon" / "Ledger.tla", CONFIRM_TLA)
    conf_cfg = _write(pkg / ".deixon" / "Ledger.cfg",
                      "SPECIFICATION Spec\nINVARIANT TypeOK\nINVARIANT NoLostUpdate\n")
    _write(pkg / ".deixon" / "Ledger.points.json", json.dumps(
        {"write": {"file": "ledgerapp/ops.py", "fragment": "self.val = v + 1",
                   "within": "LedgerService.incr"}}))
    out["confirm_root"], out["confirm_tla"], out["confirm_cfg"] = confirm, conf_tla, conf_cfg

    box = base / "box_app"
    _write(box / "box" / "__init__.py", "")
    _write(box / "box" / "box.py", BOX_SOURCE)
    box_als = _write(box / "box" / ".deixon" / "BoxStruct.als", BOX_ALLS)
    out["box_root"], out["box_als"] = box, box_als

    rev_base, rev_head = base / "rev_base", base / "rev_head"
    for root in (rev_base, rev_head):
        _write(root / "pkg" / "__init__.py", "")
        _write(root / "pkg" / "counter.py", "def bump(x):\n    return x + 1\n")
    _write(rev_head / "pkg" / "counter.py",
           "def bump(x):\n    return x + 2\n\ndef extra():\n    return 0\n")
    out["review_base"], out["review_head"] = rev_base, rev_head

    repo = base / "golden_repo"
    _write(repo / "ledger" / "__init__.py", "")
    _write(repo / "ledger" / "counter.py", GOLDEN_SOURCE)
    _git(repo, "init", "-q")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "one")
    out["golden_repo"], out["golden_store"] = repo, base / "golden_store.json"
    return out


def _calls(fx: dict) -> list[dict]:
    """The capability calls, the setup call they need, and the stateless notes for gated roots."""
    return [
        # Setup: each gated tool below is called on a tree with a recorded stateless bypass.
        *[{"name": f"setup.note_stateless.{key}", "setup": True, "tool": "note_stateless",
           "args": {"root": str(root), "reason": "fresh-venv smoke fixture"}}
          for key, root in (("app", fx["app"]), ("issue", fx["issue"]), ("module", fx["module_root"]),
                            ("confirm", fx["confirm_root"]), ("box", fx["box_root"]),
                            ("review", fx["review_base"]), ("golden", fx["golden_repo"]))],
        {"name": "C12.read_skill", "tool": "read_skill", "args": {"name": "start"}},
        {"name": "C7.prerequisites", "tool": "prerequisites", "args": {}},
        {"name": "C1a/C1b.first_look_report", "tool": "first_look_report",
         "args": {"root": str(fx["app"])}},
        {"name": "C1a/C1b.propose_slices", "tool": "propose_slices",
         "args": {"root": str(fx["app"]), "limit": 1}},
        {"name": "C13.tla_check", "tool": "tla_check",
         "args": {"module": str(fx["tla_module"]), "cfg": str(fx["tla_cfg"])}},
        {"name": "C13.alloy_check", "tool": "alloy_check",
         "args": {"model": str(fx["als_model"]), "mode": "requirements"}},
        {"name": "C3.analyse_requirements", "tool": "analyse_requirements",
         "args": {"model": str(fx["als_model"]), "requirements": str(fx["als_reqs"])}},
        {"name": "C1a/C1b.module_check", "tool": "module_check",
         "args": {"root": str(fx["module_root"]), "bundle": "vault",
                  "module": str(fx["module_tla"]), "cfg": str(fx["module_cfg"])}},
        {"name": "C1a/C1b.confirm_counterexample", "tool": "confirm_counterexample",
         "args": {"root": str(fx["confirm_root"]), "bundle": "ledgerapp",
                  "module": str(fx["confirm_tla"]), "cfg": str(fx["confirm_cfg"])}},
        {"name": "C1a/C1b.confirm_alloy_instance", "tool": "confirm_alloy_instance",
         "args": {"root": str(fx["box_root"]), "model": str(fx["box_als"]),
                  "check": "SizeMatches"}},
        {"name": "C2.review_diff", "tool": "review_diff",
         "args": {"base_root": str(fx["review_base"]), "head_root": str(fx["review_head"]),
                  "service": "pkg"}},
        {"name": "setup.golden_approve", "setup": True, "tool": "golden_approve",
         "args": {"repo": str(fx["golden_repo"]), "pkg": "ledger",
                  "store": str(fx["golden_store"])}},
        {"name": "C2.golden_run", "tool": "golden_run",
         "args": {"repo": str(fx["golden_repo"]), "pkg": "ledger",
                  "store": str(fx["golden_store"]), "base": "HEAD", "head": "HEAD"}},
        {"name": "C14.collect_issue_bundle", "tool": "collect_issue_bundle",
         "args": {"root": str(fx["issue"]), "tool": "tla_check",
                  "error": "constructed fresh-venv smoke failure",
                  "extra_files": [str(fx["issue_note"])], "note": "fresh-venv smoke"}},
    ]


# ------------------------------------------------------------------------------------ tree mirroring

def _mirror_tree(src: Path, dst: Path, prefix: str, patch_content: dict[str, str]) -> None:
    """Mirror ``src`` at ``dst``: symlinks everywhere, real files for ``patch_content`` keys."""
    if src.is_dir():
        dst.mkdir(parents=True, exist_ok=True)
        for child in sorted(src.iterdir()):
            if child.name == "__pycache__":
                continue
            rel = f"{prefix}/{child.name}" if prefix else child.name
            target = dst / child.name
            if rel in patch_content:
                target.write_text(patch_content[rel])
            elif any(p.startswith(rel + "/") for p in patch_content):
                _mirror_tree(child, target, rel, patch_content)
            else:
                os.symlink(child, target)
    else:
        os.symlink(src, dst)


def _shadow_repo(dst: Path, patches: dict[str, tuple[str, str]] | None = None,
                 base: Path | None = None) -> Path:
    """A buildable shadow of ``base`` with the textual patches applied, keyed repo-relative."""
    base = base or TREE
    patches = patches or {}
    patched: dict[str, str] = {}
    for rel, (old, new) in patches.items():
        text = (base / rel).read_text(encoding="utf-8")
        assert text.count(old) == 1, f"{rel}: anchor matches {text.count(old)} times: {old!r}"
        patched[rel] = text.replace(old, new, 1)
    dst.mkdir(parents=True, exist_ok=True)
    for name in ("README.md", "LICENSE", "NOTICE"):
        if (base / name).exists():
            os.symlink(base / name, dst / name)
    if "pyproject.toml" in patched:
        (dst / "pyproject.toml").write_text(patched["pyproject.toml"], encoding="utf-8")
    else:
        os.symlink(base / "pyproject.toml", dst / "pyproject.toml")
    for top in ("src", "shims"):
        _mirror_tree(base / top, dst / top, top, patched)
    return dst


def _decoy_source(base: Path, decoy: Path) -> Path:
    """A source tree whose one skill file is the sentinel: serving it proves the smoke used source.

    ``mcp/skills.py`` is copied rather than symlinked because it resolves ``Path(__file__)`` before
    choosing ``SKILLS_DIR``; a symlink would resolve back into the real tree and hide the sentinel.
    """
    root = decoy / "source-tree"
    skills_py = (base / "src" / "deixon_engine" / "mcp" / "skills.py").read_text(encoding="utf-8")
    _mirror_tree(base / "src", root / "src", "",
                 {"deixon_engine/skills/start.md": SOURCE_SENTINEL,
                  "deixon_engine/mcp/skills.py": skills_py})
    return root


# ------------------------------------------------------------------------------------ wheel and venv

@dataclass
class Installed:
    venv: Path
    python: Path
    wheel: Path
    site_packages: Path
    wheel_src: Path
    start_text: str


def _build_wheel(tree: Path, out: Path) -> Path:
    out.mkdir(parents=True, exist_ok=True)
    r = subprocess.run(
        [sys.executable, "-m", "pip", "wheel", str(tree), "--no-deps", "--no-build-isolation",
         "-q", "-w", str(out)],
        capture_output=True, text=True, timeout=300)
    assert r.returncode == 0, f"wheel build failed:\n{r.stdout[-2000:]}\n{r.stderr[-2000:]}"
    wheels = sorted(out.glob("*.whl"))
    assert len(wheels) == 1, wheels
    return wheels[0]


def _site_packages(venv: Path) -> Path:
    python = venv / "bin" / "python"
    r = subprocess.run([str(python), "-c", "import sysconfig; print(sysconfig.get_paths()['purelib'])"],
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr[-1000:]
    return Path(r.stdout.strip()).resolve()


@pytest.fixture(scope="module")
def installed(tmp_path_factory) -> Installed:
    """The built wheel, installed once into a fresh venv for this file's run."""
    tmp = tmp_path_factory.mktemp("fresh-venv")
    wheel_src = _shadow_repo(tmp / "wheel-src")
    start_text = (TREE / "src" / "deixon_engine" / "skills" / "start.md").read_text(encoding="utf-8")
    wheel = _build_wheel(wheel_src, tmp / "dist")
    venv = tmp / "venv"
    r = subprocess.run([sys.executable, "-m", "venv", "--system-site-packages", str(venv)],
                       capture_output=True, text=True, timeout=180)
    assert r.returncode == 0, f"venv creation failed:\n{r.stderr[-2000:]}"
    python = venv / "bin" / "python"
    r = subprocess.run(
        [str(python), "-m", "pip", "install", "--no-deps", "--no-index", "--force-reinstall",
         "--disable-pip-version-check", "-q", str(wheel)],
        capture_output=True, text=True, timeout=300)
    assert r.returncode == 0, f"wheel install failed:\n{r.stdout[-2000:]}\n{r.stderr[-2000:]}"
    return Installed(venv=venv, python=python, wheel=wheel, site_packages=_site_packages(venv),
                     wheel_src=wheel_src, start_text=start_text)


def _host_tools_dir() -> str:
    if os.environ.get("DX_TOOLS_DIR"):
        return os.environ["DX_TOOLS_DIR"]
    base = Path(os.environ.get("XDG_CACHE_HOME") or (Path.home() / ".cache"))
    return str(base / "deixon" / "tools")


def _smoke_env(tmp: Path) -> dict[str, str]:
    """A child environment that keeps the wheel's runtime hermetic and its solver cache reachable.

    The run pool is this test's own and its admission floor is lowered for the subprocess: the
    packaging/entry-point call is the subject, not the host volume's free space (the same reason
    ``tests/conftest.py``'s ``admitting_pool`` settles the admission in-process).
    """
    env = {k: v for k, v in os.environ.items()
           if k not in ("PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV", "PYTHONSTARTUP", "PYTEST_ADDOPTS")}
    env.update({
        "DEIXON_HOME": str(tmp / "dx-home"),
        "DEIXON_RUN_POOL": str(tmp / "dx-pool"),
        "DX_TOOLS_DIR": _host_tools_dir(),
        "DX_POOL_WAIT": "0",
        "DX_POOL_SLOTS": "1",
        "DX_RUN_TMP_MB": "1",
        "DX_RUN_TMP_TICK": "1",
        "DX_TMP_RATE_MBPS": "1",
        "DX_KEPT_MB": "2",
        "DX_HOST_RESERVE_MB": "1",
        "DX_TMP_POOL_GB": "10",
        "DX_MEM_LIMIT_MB": "0",
        "DX_JAVA_CACHE": "0",
        "DX_GO_CACHE": "0",
    })
    return env


SMOKE_SCRIPT = r'''
import json, sys
from pathlib import Path

spec = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
site = Path(sys.argv[2]).resolve()
import deixon_engine, dxshim
from deixon_engine.mcp import headless
from deixon_engine.mcp.headless import call_tool

for mod in (deixon_engine, dxshim, headless):
    where = Path(mod.__file__).resolve()
    if not where.is_relative_to(site):
        raise SystemExit(f"{mod.__name__} was imported from {where}, outside the fresh venv {site}")
for entry in sys.path:
    if entry and Path(entry).resolve() == Path(spec["source_root"]).resolve():
        raise SystemExit(f"the source tree is on sys.path: {entry}")

results = {}
for row in spec["calls"]:
    try:
        results[row["name"]] = call_tool(row["tool"], row["args"], timeout=180)
    except Exception as exc:
        results[row["name"]] = {"error": f"{type(exc).__name__}: {exc}"}
Path(spec["out"]).write_text(json.dumps(results, default=str), encoding="utf-8")
'''


def _smoke(installed: Installed, tmp: Path, calls: list[dict]) -> tuple[subprocess.CompletedProcess, dict]:
    decoy = _decoy_source(TREE, tmp / "decoy")
    script = tmp / "smoke.py"
    script.write_text(SMOKE_SCRIPT, encoding="utf-8")
    plan_path = tmp / "plan.json"
    out_path = tmp / "results.json"
    plan_path.write_text(json.dumps({
        "calls": calls, "source_root": str(ROOT / "src"), "out": str(out_path),
    }), encoding="utf-8")
    proc = subprocess.run(
        [str(installed.python), str(script), str(plan_path), str(installed.site_packages)],
        cwd=str(decoy), env=_smoke_env(tmp), capture_output=True, text=True, timeout=600)
    results = json.loads(out_path.read_text(encoding="utf-8")) if out_path.is_file() else {}
    return proc, results


def _wheel_import(installed: Installed, tmp: Path) -> dict:
    decoy = _decoy_source(TREE, tmp / "import-decoy")
    script = _write(tmp / "imports.py", r'''
import importlib, json, sys
from pathlib import Path
site = Path(sys.argv[1]).resolve()
out = {}
for name in ("deixon_engine", "dxshim", "deixon_engine.mcp.headless"):
    mod = importlib.import_module(name)
    out[name] = str(Path(mod.__file__).resolve())
out["version"] = importlib.import_module("deixon_engine").__version__
out["site"] = str(site)
out["sys_path"] = list(sys.path)
sys.stdout.write(json.dumps(out))
''')
    proc = subprocess.run([str(installed.python), str(script), str(installed.site_packages)],
                          cwd=str(decoy), env=_smoke_env(tmp), capture_output=True, text=True, timeout=120)
    assert proc.returncode == 0, f"fresh-venv import failed:\n{proc.stderr[-2000:]}"
    return json.loads(proc.stdout)


# ------------------------------------------------------------------------------------- the tests

def test_wheel_installs_into_a_fresh_venv_and_imports_only_from_it(tmp_path, installed):
    """The wheel's packages and launch client are imported from the venv, never the tree beside it."""
    got = _wheel_import(installed, tmp_path)
    site = Path(got["site"]).resolve()
    for name in ("deixon_engine", "dxshim", "deixon_engine.mcp.headless"):
        where = Path(got[name]).resolve()
        assert where.is_relative_to(site), f"{name} imported from {where}, not the fresh venv {site}"
        assert not where.is_relative_to(TREE / "src"), f"{name} imported from the source tree: {where}"
    assert got["version"] == "0.7.0"
    assert all(not Path(p).resolve() == (TREE / "src").resolve() for p in got["sys_path"] if p)
    with zipfile.ZipFile(installed.wheel) as zf:
        names = set(zf.namelist())
    assert "deixon_engine/skills/start.md" in names
    assert "deixon_engine/catalogue/bundles.yaml" in names
    assert "dxshim/__init__.py" in names


def test_fresh_venv_smoke_calls_each_capability_entry_point(tmp_path, installed):
    """Rank 21/C11.2 and 60/C11.4: every capability entry point replies from the installed wheel."""
    fixtures = _fixtures(tmp_path / "fixtures")
    calls = _calls(fixtures)
    assert {row["name"] for row in calls if not row.get("setup")} == set(CAPABILITY_TOOLS)
    proc, results = _smoke(installed, tmp_path, calls)
    assert proc.returncode == 0, f"fresh-venv smoke failed:\n{proc.stdout[-2000:]}\n{proc.stderr[-4000:]}"
    assert SOURCE_SENTINEL not in json.dumps(results), "a call served the decoy source tree's bytes"

    for row in calls:
        name = row["name"]
        assert name in results, f"{name}: no result from the fresh venv"
        got = results[name]
        assert "error" not in got, f"{name}: {got}"

    # each capability entry point answered with its own reply shape, from the wheel
    assert results["C7.prerequisites"]["ok"] in (True, False)
    assert isinstance(results["C7.prerequisites"]["problems"], list)

    skill = results["C12.read_skill"]
    assert skill["name"] == "start"
    assert skill["text"] == installed.start_text
    assert skill["sha256"] == hashlib.sha256(installed.start_text.encode()).hexdigest()

    look = results["C1a/C1b.first_look_report"]
    assert "sections" in look and "4_coverage_map" in look["sections"]
    assert look["sections"]["4_coverage_summary"]["files"] == 2

    proposals = results["C1a/C1b.propose_slices"]
    assert "saved" in proposals and "scored_proposals" in proposals

    mod = results["C1a/C1b.module_check"]
    assert mod.get("tool") == "tlc" and mod.get("outcome") == "clean", mod

    confirmed = results["C1a/C1b.confirm_counterexample"]
    assert confirmed["confirmation"]["verdict"] == "confirmed"
    assert confirmed["confirmation"]["violated"] == "NoLostUpdate"

    alloy_confirmed = results["C1a/C1b.confirm_alloy_instance"]
    assert alloy_confirmed["confirmation"]["verdict"] == "confirmed"
    assert alloy_confirmed["confirmation"]["violated"] == "SizeMatches"

    review = results["C2.review_diff"]
    assert "pkg.counter.extra" in review["touched"]["symbols"]

    golden = results["C2.golden_run"]
    assert golden["exit"] == 0 and golden["stats"]["rederived"] is False

    reqs = results["C3.analyse_requirements"]
    assert "R1" in reqs["coverage"] and "findings" in reqs and "falsified" in reqs

    tlc = results["C13.tla_check"]
    assert tlc.get("tool") == "tlc" and tlc.get("violated") == "EventuallyClosed", tlc

    alloy = results["C13.alloy_check"]
    assert alloy.get("tool") == "alloy" and alloy.get("outcome") == "clean", alloy
    assert "UnreleasedNeverDispatched" in alloy.get("falsified", {})

    bundle = results["C14.collect_issue_bundle"]
    assert bundle["files"] == ["note.txt"]
    assert Path(bundle["bundle"]).is_dir()

    # setup rows did not refuse either
    assert "refused" not in results["setup.golden_approve"], results["setup.golden_approve"]
    for key, got in results.items():
        if key.startswith("setup.note_stateless."):
            assert got.get("stateless") is True, (key, got)


def test_fresh_venv_reads_packaged_data_files_from_the_wheel(tmp_path, installed):
    """Rank 21/C11.2 and 61/C11.6: a data file dropped from the wheel breaks the served skill."""
    calls = [{"name": "C12.read_skill", "tool": "read_skill", "args": {"name": "start"}}]
    proc, results = _smoke(installed, tmp_path, calls)
    assert proc.returncode == 0, f"fresh-venv skill read failed:\n{proc.stderr[-2000:]}"
    got = results.get("C12.read_skill", {})
    assert SOURCE_SENTINEL not in json.dumps(got), "read_skill served the decoy source tree"
    assert got.get("name") == "start", f"the wheel did not ship the skill data file: {got}"
    assert got.get("text") == installed.start_text
    assert got.get("sha256") == hashlib.sha256(installed.start_text.encode()).hexdigest()

    with zipfile.ZipFile(installed.wheel) as zf:
        names = set(zf.namelist())
    assert "deixon_engine/skills/start.md" in names
    assert "deixon_engine/catalogue/bundles.yaml" in names


# ------------------------------------------------------------------- rule 12: mutation rows and replay

#: Each row: (file relative to the repo root, exact old text, replacement, named test that must fail).
#: The first drops the skills data glob from the wheel's package data; the second makes the shipped
#: headless smoke client put the current tree's ``src`` on the spawned server's path, so the smoke
#: imports from the source tree instead of the installed wheel.
MUTATIONS = {
    "data-file-dropped-from-the-wheel": (
        "pyproject.toml",
        '"skills/*.md", ',
        "",
        "test_fresh_venv_reads_packaged_data_files_from_the_wheel",
    ),
    "smoke-imported-from-the-source-tree": (
        "src/deixon_engine/mcp/headless.py",
        "    src = Path(__file__).resolve().parents[2]\n",
        '    src = Path.cwd() / "src"  # mutation: the smoke imports from the source tree\n',
        "test_fresh_venv_smoke_calls_each_capability_entry_point",
    ),
}


def test_mutations_are_rows_with_unique_anchors_and_named_tests():
    """Both audit rows are present, and each anchor matches the shipped tree exactly once."""
    assert set(MUTATIONS) == {
        "data-file-dropped-from-the-wheel",
        "smoke-imported-from-the-source-tree",
    }
    not_found = []
    for name, (rel, old, new, test_name) in MUTATIONS.items():
        text = (ROOT / rel).read_text(encoding="utf-8")
        if text.count(old) != 1:
            not_found.append(f"{name}: anchor matches {text.count(old)} times in {rel}")
        else:
            assert new != old, name
            assert callable(globals().get(test_name)), (name, test_name)
    assert not_found == [], not_found


def _run_named(test_name: str, mutant: Path | None) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    if mutant is not None:
        env["DX_FRESH_VENV_TREE"] = str(mutant)
    else:
        env.pop("DX_FRESH_VENV_TREE", None)
    return subprocess.run(
        [sys.executable, "-m", "pytest", str(HERE), "-k", test_name, "-o", "addopts=",
         "-o", "pythonpath=", "-p", "no:cacheprovider", "-q", "--no-header"],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=900)


def _summary(out: str) -> str:
    return next((ln.strip() for ln in reversed(out.splitlines()) if "passed" in ln or "failed" in ln), "")


def _failing_assert(out: str) -> str:
    lines = out.splitlines()
    for i, line in enumerate(lines):
        if line.startswith("E ") and i and lines[i - 1].lstrip().startswith(">"):
            return lines[i - 1].strip() + " | " + line.strip()
    return next((ln.strip() for ln in lines if ln.startswith("E ")), "")


def test_mutations_replay(tmp_path):
    """Every row fails the test it names; an unpatched mirror passes the control first."""
    survived = []
    for name, (rel, old, new, test_name) in MUTATIONS.items():
        mutant = _shadow_repo(tmp_path / f"mutant-{name}", {rel: (old, new)})
        result = _run_named(test_name, mutant)
        out = result.stdout + result.stderr
        print(f"\n[mutation] {name} -> {test_name}: {_summary(out)}")
        print(f"[mutation] {name} failing assert: {_failing_assert(out)}")
        if result.returncode == 0 or "1 failed" not in out:
            survived.append(f"{name}: {test_name} did not fail ({_summary(out) or result.returncode})")
    control_names = " or ".join(row[3] for row in MUTATIONS.values())
    control = _run_named(control_names, None)
    print(f"\n[mutation] control -> {control_names}: {_summary(control.stdout)}")
    assert control.returncode == 0, (
        f"the harness fails the control without any mutation: {_summary(control.stdout)}\n"
        f"{control.stdout[-3000:]}\n{control.stderr[-2000:]}")
    assert survived == [], survived
