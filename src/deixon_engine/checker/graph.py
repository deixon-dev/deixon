"""The reachable state graph of a TLA+ spec, from TLC's ``-dump dot,actionlabels``.

The graph is explored without invariants or properties (so a violation does not cut it
short) and without the deadlock check. Node ids in the dump are fingerprints, which can
differ between runs; everything here orders states by their printed text instead, so
the same spec gives the same paths on every run.
"""

from __future__ import annotations

import re
import tempfile
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path

from .. import rundir
from ..errors import SpecError
from ..tla.cfg import TlcConfig, load_cfg
from ..tla.values import parse_state
from .process import jar, java, run
from .tlc import DETERMINISM, _library

_NODE = re.compile(r'^(-?\d+) \[label="((?:[^"\\]|\\.)*)"(.*)\];?$', re.M)
_EDGE = re.compile(r'^(-?\d+) -> (-?\d+) \[label="((?:[^"\\]|\\.)*)"', re.M)


def _unescape(s: str) -> str:
    return s.replace('\\"', '"').replace("\\n", "\n").replace("\\\\", "\\")


@dataclass(frozen=True)
class Step:
    label: str                 # e.g. "Read(1)"
    before: dict
    after: dict

    @property
    def action(self) -> str:
        return self.label.split("(")[0]


@dataclass
class StateGraph:
    text: dict[str, str]                       # node id -> printed state
    states: dict[str, dict]                    # node id -> parsed state
    initial: list[str]
    edges: dict[str, list[tuple[str, str]]] = field(default_factory=dict)   # src -> [(label, dst)]

    def key(self, node: str) -> str:
        return self.text[node]

    def successors(self, node: str) -> list[tuple[str, str]]:
        """(label, dst), self-loops dropped, ordered by label then target text."""
        return sorted(((l, d) for l, d in self.edges.get(node, []) if d != node),
                      key=lambda e: (e[0], self.text[e[1]]))

    def labels(self) -> set[str]:
        return {l for es in self.edges.values() for l, d in es}

    def bfs_tree(self) -> dict[str, tuple[str, str] | None]:
        """node -> (parent, label) along a shortest path from an initial state (deterministic)."""
        parent: dict[str, tuple[str, str] | None] = {}
        q = deque()
        for n in sorted(self.initial, key=self.key):
            parent[n] = None
            q.append(n)
        while q:
            n = q.popleft()
            for label, d in self.successors(n):
                if d not in parent:
                    parent[d] = (n, label)
                    q.append(d)
        return parent

    def path_to(self, node: str, tree=None) -> list[tuple[str, str, str]]:
        """[(src, label, dst)] from an initial state to ``node``."""
        tree = tree or self.bfs_tree()
        out = []
        while tree[node] is not None:
            src, label = tree[node]
            out.append((src, label, node))
            node = src
        return list(reversed(out))

    def steps(self, path: list[tuple[str, str, str]]) -> list[Step]:
        return [Step(l, self.states[s], self.states[d]) for s, l, d in path]


def state_graph(module: str | Path, cfg: str | Path | TlcConfig, *, library: list | None = None,
                timeout: float = 300, max_dot_bytes: int = 512 * 1024 * 1024) -> StateGraph:
    module = Path(module).resolve()
    conf = cfg if isinstance(cfg, TlcConfig) else load_cfg(cfg)
    # The cfg's symmetry set is kept: without it a spec whose tractability depends on
    # symmetry dumps its full (unsymmetric) graph — 4.5 GB on one agent-written spec
    # which the parse below never finishes.
    # TLC dumps the quotient graph; its states are reachable representatives, so the
    # scenarios and behaviour diffs built from them stay valid.
    bare = TlcConfig(specification=conf.specification, init=conf.init, next=conf.next,
                     constants=dict(conf.constants), symmetry=conf.symmetry)
    with tempfile.TemporaryDirectory(prefix="dxe-graph-") as d:
        dpath = Path(d)
        for f in module.parent.glob("*.tla"):
            (dpath / f.name).write_text(f.read_text())
        (dpath / "graph.cfg").write_text(bare.render())
        cmd = [java(), "-XX:+UseParallelGC", *_library(library), "-cp", str(jar("tla2tools.jar")), "tlc2.TLC",
               *DETERMINISM, "-noGenerateSpecTE", "-deadlock", "-metadir", str(dpath / "meta"),
               "-config", str(dpath / "graph.cfg"), "-dump", "dot,actionlabels", str(dpath / "graph"), module.stem]
        # the ceiling is registered *before* TLC starts (§2.4): the largest single artefact this step may
        # write is the dump, and a run that cannot hold it is refused now, naming both numbers, instead of
        # dying mid-write as a disk failure. A crossing is the graph's own cap (`GraphTooLarge`), never the
        # aggregate quota; with no run bound there is no budget to fit in and nothing to declare.
        if rundir.current() is not None:
            rundir.ceiling("max_dot_bytes", max_dot_bytes)
        result = run(cmd, timeout=timeout, cwd=dpath)
        dot = dpath / "graph.dot"
        if result.timed_out or result.exit_code != 0 or not dot.exists():
            raise SpecError(f"TLC could not enumerate the state graph of {module.stem} "
                            f"(exit {result.exit_code}{', timed out' if result.timed_out else ''})")
        # The timeout above covers only the TLC subprocess: parsing is pure Python and
        # unbounded, and a multi-GB dump (4.5 GB without symmetry, same spec) never
        # finishes it. Refuse fast instead of hanging the caller (snapshot.py records
        # the refusal and the run goes on). The largest legitimate graph seen is
        # ~207 MB, so the default cap leaves 2.5x headroom.
        if dot.stat().st_size > max_dot_bytes:
            raise SpecError(f"state graph of {module.stem} too large to parse "
                            f"({dot.stat().st_size} bytes over {max_dot_bytes})")
        text = dot.read_text()
    nodes, initial = {}, []
    for m in _NODE.finditer(text):
        nodes[m.group(1)] = _unescape(m.group(2))
        if "style = filled" in m.group(3):
            initial.append(m.group(1))
    g = StateGraph(nodes, {n: parse_state(t) for n, t in nodes.items()}, initial)
    for m in _EDGE.finditer(text):
        g.edges.setdefault(m.group(1), []).append((_unescape(m.group(3)), m.group(2)))
    return g
