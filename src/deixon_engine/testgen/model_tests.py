"""Model-derived tests: the spec's own behaviours, run against the code through an adapter.

The tests come from the spec's reachable state graph (``checker.graph``):

- **positive tests** cover every transition at least once: each is the shortest path to a
  state followed by one of its outgoing steps; paths that are prefixes of other tests are
  dropped. After every step, what the code observes must equal the model's state.
- **negative tests**: in a reachable state, a step the spec does not allow there must be
  refused by the code, and leave what it observes unchanged. Candidate steps combine the
  argument values each action is seen with, so steps the spec never allows anywhere are
  tried too.

The adapter is a Python file the agent writes beside the spec. It binds the model to the
code and nothing else:

    setup(initial: dict) -> sut              build the system in the model's initial state
    apply(sut, action: str, args: tuple, before: dict) -> bool
                                             perform one step; True if the code performed it,
                                             False if the code refused it
    observe(sut) -> dict                     the spec variables the code can show, as Python
                                             values (tuples, frozensets, dicts) — only these
                                             keys are compared

Ordering is deterministic, so the same spec and code give the same report. A test that
fails is a divergence between model and code: either the code is wrong, or the model is
stale; the report says which step diverged and how.
"""

from __future__ import annotations

import hashlib
import importlib.util
import sys
from dataclasses import dataclass, field
from pathlib import Path

from ..checker.graph import StateGraph, state_graph
from ..refine.scenarios import Scenario, format_value, parse_label
from ..tla.text import load_module


@dataclass
class TestResult:
    id: str
    kind: str                       # positive | negative | scenario
    steps: list[str]
    passed: bool
    divergence: str = ""


@dataclass
class ModelTestReport:
    positive: int
    negative: int
    scenarios: int
    results: list[TestResult] = field(default_factory=list)

    @property
    def failures(self) -> list[TestResult]:
        return [r for r in self.results if not r.passed]


def _load(path: Path, root: Path | None):
    if root is not None and str(root) not in sys.path:
        sys.path.insert(0, str(root))
    name = f"_sfe_adapter_{hashlib.sha256(str(path).encode()).hexdigest()[:8]}"
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def positive_paths(g: StateGraph) -> list[list[tuple[str, str, str]]]:
    tree = g.bfs_tree()
    order = sorted(tree, key=lambda n: (len(g.path_to(n, tree)), g.key(n)))
    paths = []
    for n in order:
        for label, d in g.successors(n):
            paths.append(g.path_to(n, tree) + [(n, label, d)])
    keys = [tuple((g.key(s), l) for s, l, _ in p) for p in paths]
    keep = [p for p, k in zip(paths, keys) if not any(o != k and o[:len(k)] == k for o in keys)]
    return keep


def candidate_labels(g: StateGraph) -> list[str]:
    """Every step to try: per action, the product of the values seen at each argument position.

    Labels the graph shows are not enough: a step the spec never allows anywhere (the
    director approving a small expense) appears in no edge, yet the code must refuse it.
    """
    import itertools
    seen: dict[str, list[set]] = {}
    for label in g.labels():
        action, args = parse_label(label)
        slots = seen.setdefault(action, [set() for _ in args])
        if len(slots) != len(args):
            continue
        for i, a in enumerate(args):
            slots[i].add(format_value(a))
    out = set()
    for action, slots in seen.items():
        if not slots:
            out.add(action)
            continue
        for combo in itertools.product(*[sorted(s) for s in slots]):
            out.add(f"{action}({','.join(combo)})")
    return sorted(out)


def negative_cases(g: StateGraph, *, limit: int | None = None) -> list[tuple[str, list, str]]:
    """(state, path to it, a candidate step the spec does not allow in that state)."""
    tree = g.bfs_tree()
    labels = [l for l in candidate_labels(g) if l.split("(")[0] != "Done"]
    order = sorted(tree, key=lambda n: (len(g.path_to(n, tree)), g.key(n)))
    out = []
    for n in order:
        enabled = {l for l, _ in g.edges.get(n, [])}
        for label in labels:
            if label not in enabled:
                out.append((n, g.path_to(n, tree), label))
    return out[:limit] if limit else out


def _compare(expected: dict, observed: dict) -> str:
    for k in sorted(observed):
        if k not in expected:
            return f"adapter observes {k}, which is not a spec variable"
        if observed[k] != expected[k]:
            return f"{k}: model {format_value(expected[k])}, code {format_value(observed[k])}"
    return ""


def _run(adapter, steps: list[tuple[dict, str, dict]], initial: dict, negative: str | None = None) -> tuple[bool, str]:
    try:
        sut = adapter.setup(initial)
        diff = _compare(initial, adapter.observe(sut))
        if diff:
            return False, f"initial state: {diff}"
        for i, (before, label, after) in enumerate(steps, start=1):
            action, args = parse_label(label)
            if not adapter.apply(sut, action, args, before):
                return False, f"step {i} {label}: the code refused a step the spec allows"
            diff = _compare(after, adapter.observe(sut))
            if diff:
                return False, f"after step {i} {label}: {diff}"
        if negative is not None:
            state = steps[-1][2] if steps else initial
            action, args = parse_label(negative)
            if adapter.apply(sut, action, args, state):
                return False, f"{negative}: the code performed a step the spec forbids in this state"
            diff = _compare(state, adapter.observe(sut))
            if diff:
                return False, f"{negative} was refused but changed state: {diff}"
        return True, ""
    except Exception as exc:  # the code under test raised: a divergence, reported, never swallowed silently
        return False, f"raised {type(exc).__name__}: {exc}"


def refuse_lean_tree(root: str | Path | None = None) -> None:
    """Refuse model-derived tests on a Lean tree, before any adapter is loaded.

    The adapter is a Python file imported into this process with the project root on ``sys.path``, so on
    a Lean tree it could drive ``lake``/``lean``. There is no Lean adapter and deixon reads Lean
    statically (``2026-12-06-lean-static-only``), so this refuses. The refusal is a plain function, not a
    literal raise inside the MCP tool's closure, so a negative test drives it with ``pytest.raises``
    (GOVERNANCE Rule 2); the tool still returns it as its ``{"refused": ...}`` payload.
    """
    from ..errors import Refusal
    from ..index.lean import is_lean_tree
    if is_lean_tree(root if root is not None else Path.cwd()):
        raise Refusal("model-derived tests need an adapter that imports the project's code: on a Lean "
                      "tree that would run it, and deixon reads Lean statically (no Lean adapter "
                      "exists). Read the tree with the Lean tools instead.")


def run_model_tests(module: str | Path, cfg: str | Path, adapter: str | Path, *, root: str | Path | None = None,
                    library: list | None = None, scenarios: list[Scenario] | None = None,
                    negative_limit: int | None = 200, graph: StateGraph | None = None,
                    timeout: float = 300) -> ModelTestReport:
    g = graph or state_graph(module, cfg, library=library, timeout=timeout)
    a = _load(Path(adapter).resolve(), Path(root).resolve() if root else None)
    results: list[TestResult] = []
    ghosts = load_module(module).ghosts()
    for n in g.states:
        g.states[n] = {k: v for k, v in g.states[n].items() if k not in ghosts}
    for i, s in enumerate(scenarios or [], start=1):
        # replay the scenario's labels from its initial state, through the graph
        node = next(n for n in sorted(g.initial, key=g.key) if g.states[n] == s.given)
        steps = []
        for label in s.when:
            nxt = next(d for l, d in g.successors(node) if l == label)
            steps.append((g.states[node], label, g.states[nxt]))
            node = nxt
        ok, why = _run(a, steps, s.given)
        results.append(TestResult(s.id, "scenario", s.when, ok, why))
    pos = positive_paths(g)
    for i, p in enumerate(pos, start=1):
        steps = [(g.states[s], l, g.states[d]) for s, l, d in p]
        ok, why = _run(a, steps, g.states[p[0][0]])
        results.append(TestResult(f"P{i}", "positive", [l for _, l, _ in p], ok, why))
    neg = negative_cases(g, limit=negative_limit)
    for i, (node, p, label) in enumerate(neg, start=1):
        steps = [(g.states[s], l, g.states[d]) for s, l, d in p]
        init = g.states[p[0][0]] if p else g.states[node]
        ok, why = _run(a, steps, init, negative=label)
        results.append(TestResult(f"N{i}", "negative", [l for _, l, _ in p] + [f"refuse {label}"], ok, why))
    return ModelTestReport(len(pos), len(neg), len(scenarios or []), results)
