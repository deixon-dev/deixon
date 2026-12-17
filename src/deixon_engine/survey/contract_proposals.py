"""Contract proposals: stated claims as candidate golden properties, falsified before they are offered.

A contract in code -- a thread-safety docstring claim, a stated precondition, a
``@GuardedBy``-style annotation -- is a claim to test, not a fact. This module is
the bridge the golden store needs beside those hints: it lists the claims it can
read, takes candidate pre/post- and guard-contract properties the agent authored
against them, and lets the checker try to falsify each one. Only a candidate that
both held under TLC and can fail (a mutant refuted it) is offerable, and offerable
is all it is: the person's ``golden_review`` accept is still the only way into the
store, through the existing accepted-only intake in ``guard/jit.py``. A falsified
candidate is dropped here -- a finding about the proposal, never a filed finding --
and nothing in this module writes a store, a slice, or any state record.
"""

from __future__ import annotations

import tempfile
from pathlib import Path

from ..errors import Refusal
from ..layout import state_dir

#: the kinds of stated claim ``discover_contract_claims`` can read, by source
CLAIM_KINDS = ("docstring-claim", "precondition", "contract")


def _claim(target: str, kind: str, quote: str) -> dict:
    return {"target": target, "function": target, "kind": kind, "quote": quote}


def discover_contract_claims(root: str | Path, pkg: str) -> list[dict]:
    """Every stated contract claim readable at ``<root>/<pkg>``: Python docstring
    thread-safety claims and preconditions, Java Javadoc preconditions, and the
    normalized stated contracts (``@GuardedBy`` and kin) the facts carry.

    A claim here is quoted, never believed: the list is what an agent may propose
    properties against, and carries no verdict.
    """
    pkg_root = Path(root) / pkg
    if not pkg_root.is_dir():
        raise Refusal(f"package {pkg!r} is not a directory under the root: contracts are read from <root>/<pkg>")
    from ..index.python import build_index

    index = build_index(pkg_root)
    out: list[dict] = []
    seen: set[tuple[str, str, str]] = set()

    def add(target: str, kind: str, quote: str) -> None:
        key = (target, kind, quote)
        if target and quote and key not in seen:
            seen.add(key)
            out.append(_claim(target, kind, quote))

    if getattr(index, "language", "python") == "java":
        from ..review.preconditions import call_facts

        _, pre = call_facts(pkg_root, index)          # Java Javadoc preconditions
        for target in sorted(pre):
            add(target, "precondition", pre[target].get("precondition", ""))
        return out
    from ..index.concurrency import concurrency_facts
    from ..review.preconditions import python_preconditions
    from .slices import contract_text

    facts = concurrency_facts(index)
    derived = getattr(facts, "_derived", None) or {}
    doc_claims = dict(derived.get("docstring_claims") or {})
    eng = getattr(facts, "_engine", None)
    if eng is not None and not doc_claims:      # live facts carry the engine, not _derived (facts/contract.derive)
        import ast as _ast

        from ..index.patterns import claims_thread_safety

        for q, fn in sorted(eng.e.fns.items()):
            if not isinstance(fn.node, _ast.Lambda):
                c = claims_thread_safety(_ast.get_docstring(fn.node) or "")
                if c:
                    doc_claims[q] = c
    for target in sorted(doc_claims):
        add(target, "docstring-claim", str(doc_claims[target]))
    for target, entry in sorted(python_preconditions(index).items()):
        add(target, "precondition", str(entry.get("precondition", "")))
    for c in derived.get("contracts") or []:
        if isinstance(c, dict) and c.get("target"):
            add(str(c["target"]), "contract", contract_text(c))
    return out


def _guards(mod, cfg, obligation: str) -> list[str]:
    from ..falsify import type_invariants

    return [g for g in type_invariants(mod, cfg) if g != obligation]


def _isolated(mod, cfg, obligation: str):
    from ..tla.cfg import TlcConfig

    guards = _guards(mod, cfg, obligation)
    return TlcConfig(specification=cfg.specification, init=cfg.init, next=cfg.next,
                     constants=dict(cfg.constants), symmetry=cfg.symmetry,
                     invariants=[obligation] + guards if obligation in cfg.invariants else guards,
                     properties=[] if obligation in cfg.invariants else [obligation])


def _claim_text(spec: Path, cfg: Path, name: str) -> str:
    from ..guard.jit import property_claims

    for c in property_claims(spec, cfg):
        if c["name"] == name:
            return c["claim"]
    return ""


def evaluate_candidate(root: str | Path, pkg: str, candidate: dict, *,
                       timeout: float = 60, budget: int = 40) -> dict:
    """Check one agent-authored candidate property against the checker.

    ``candidate`` names ``spec``/``cfg`` in ``<pkg>/.deixon/``, the obligation
    ``name`` it checks, an English ``claim`` (the comment above the definition is
    what counts), and the stated ``contract`` it was proposed from. The result is
    one of ``offerable`` (held in this bounded TLC run and a mutant refuted it, so
    it can fail), ``falsified`` (the checker violated it), ``unrefuted`` (it held
    but no mutant could make it fail, so accepting it would guard nothing),
    ``missing-claim`` (no English claim comment, which ``golden_review`` refuses
    to accept), or ``unchecked`` (the run ended another way). Nothing is written.
    """
    from ..checker.tlc import run_tlc
    from ..falsify import falsify_tla
    from ..tla.cfg import load_cfg
    from ..tla.text import load_module

    spec_name, cfg_name, name = candidate.get("spec"), candidate.get("cfg"), candidate.get("name")
    if not spec_name or not cfg_name or not name:
        raise Refusal("a contract candidate needs spec, cfg and name: the property in the package state folder it checks")
    sd = state_dir(Path(root) / pkg)
    spec, cfg_path = sd / spec_name, sd / cfg_name
    if not spec.is_file() or not cfg_path.is_file():
        raise Refusal(f"candidate property {spec_name}:{cfg_name} is not in {sd.as_posix()}: "
                      "author the spec and cfg there, then propose it")
    cfg = load_cfg(cfg_path)
    if name not in cfg.declared():
        raise Refusal(f"{cfg_name} declares no obligation {name!r}: a candidate can only be checked "
                      f"against what its cfg declares ({', '.join(cfg.declared()) or 'nothing'})")
    result = {"spec": spec_name, "cfg": cfg_name, "lang": candidate.get("lang", "tla"), "name": name,
              "claim": candidate.get("claim", ""), "contract": candidate.get("contract", ""),
              "contract_source": candidate.get("contract_source") or candidate.get("source", ""),
              "function": candidate.get("function", ""), "status": "unchecked",
              "checker": None, "falsified_by": None, "scope": f"{spec_name} checked by {cfg_name} (bounded TLC run)"}
    claim_text = _claim_text(spec, cfg_path, name)
    result["claim_text"] = claim_text
    if not claim_text:
        result["status"] = "missing-claim"
        result["reason"] = (f"no English claim comment above the definition of {name}: golden_review "
                            "refuses to accept a property without one, so it is not offered")
        return result
    mod = load_module(spec)
    iso = _isolated(mod, cfg, name)
    with tempfile.TemporaryDirectory(prefix="contract-proposal-") as tmp:
        iso_path = Path(tmp) / cfg_name
        iso_path.write_text(iso.render())
        run = run_tlc(spec, iso_path, timeout=timeout, deadlock=False)
    result["checker"] = {"outcome": run.outcome, "violated": run.violated}
    holds = run.outcome == "clean"
    if not holds and run.outcome in ("invariant", "property") and \
            (run.violated == name or (not run.violated and name in iso.properties)):
        result["status"] = "falsified"
        result["reason"] = (f"the checker violated {name} (outcome {run.outcome}): the contract as "
                            "proposed does not hold, so it is dropped, not offered, and not filed")
        return result
    if not holds:
        result["reason"] = f"the bounded run ended {run.outcome} (violated {run.violated}), not clean and not " \
                           f"a violation of {name}: nothing is offered from an unchecked candidate"
        return result
    refutation = next((r for r in falsify_tla(mod, iso, timeout=timeout, budget=budget)
                       if r.obligation == name), None)
    can_fail = bool(refutation and refutation.refuted)
    result["falsified_by"] = refutation.by if refutation else None
    result["mutants_tried"] = len(refutation.tried) if refutation else 0
    if can_fail:
        result["status"] = "offerable"
        result["reason"] = (f"{name} held in this bounded run and a mutant refuted it ({refutation.by}), "
                            "so it can fail: offer it to the person through golden_review")
    else:
        result["status"] = "unrefuted"
        result["reason"] = (f"{name} held, but no mutant refuted it in {budget} tries: it is not shown "
                            "able to fail, so it is not offered -- a property that cannot fail guards nothing")
    return result


def propose_contracts(root: str | Path, pkg: str, proposals: list[dict] | None = None, *,
                      timeout: float = 60, budget: int = 40) -> dict:
    """List the stated claims at ``<pkg>`` and check each authored candidate against the checker.

    ``proposals`` are the agent's candidates (see :func:`evaluate_candidate`).
    Only offerable survivors come back under ``offerable`` -- shaped for
    ``golden_review(properties=[...])`` -- with falsified, unrefuted and
    claim-less candidates listed under ``candidates`` with their reasons. Refuses
    when there is nothing to propose and no claim to propose against. Writes
    nothing: no store entry, no state record; joining the golden store is
    ``golden_review``'s accept and ``golden_approve``'s snapshot, unchanged.
    """
    claims = discover_contract_claims(root, pkg)
    evaluated = [evaluate_candidate(root, pkg, c, timeout=timeout, budget=budget)
                 for c in proposals or []]
    offerable = [r for r in evaluated if r["status"] == "offerable"]
    if not evaluated and not claims:
        raise Refusal(f"no stated contract claims at {pkg!r} and no candidate properties were proposed: "
                      "author a candidate property in the package state folder with an English claim comment "
                      "(from a docstring claim, a stated precondition, or a stated contract) and propose it")
    return {"pkg": pkg, "claims": claims, "candidates": evaluated, "offerable": offerable,
            "golden_review_properties": sorted({f"{r['spec']}:{r['cfg']}" for r in offerable}),
            "note": "offerable means held in a bounded checker run and shown able to fail; "
                    "golden_review presents it and the person decides -- nothing joins the golden store here"}
