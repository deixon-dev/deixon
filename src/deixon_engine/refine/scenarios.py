"""Acceptance scenarios exported from a TLA+ spec.

One scenario per requirement-carrying action: the shortest behaviour from an initial state
that ends with that action, written as given/when/then and labelled with the requirement
IDs of the action (and of the other actions on the way). Deterministic: the same spec
gives the same scenarios, in the same order, with the same IDs.

A person accepts each scenario by elicitation (``ScenarioLog``); deixon is not done
while a scenario shown is unaccepted.
"""

from __future__ import annotations

import hashlib
import json
import time
from dataclasses import asdict, dataclass
from pathlib import Path

from ..checker.graph import StateGraph, state_graph
from ..errors import Refusal
from ..tla.text import TlaModule, load_module
from ..layout import state_path
from ..tla.values import parse_value


def format_value(v) -> str:
    """Python value -> TLC's notation (sets sorted, so the text is deterministic)."""
    if isinstance(v, bool):
        return "TRUE" if v else "FALSE"
    if isinstance(v, int):
        return str(v)
    if isinstance(v, str):
        return '"' + v.replace("\\", "\\\\").replace('"', '\\"') + '"'
    if isinstance(v, tuple):
        return "<<" + ", ".join(format_value(x) for x in v) + ">>"
    if isinstance(v, frozenset):
        return "{" + ", ".join(sorted(format_value(x) for x in v)) + "}"
    if isinstance(v, dict):
        if all(isinstance(k, str) and k.isidentifier() for k in v):
            return "[" + ", ".join(f"{k} |-> {format_value(x)}" for k, x in v.items()) + "]"
        return "(" + " @@ ".join(f"{format_value(k)} :> {format_value(x)}" for k, x in
                                 sorted(v.items(), key=lambda kv: format_value(kv[0]))) + ")"
    return str(v)


def plain_value(v) -> str:
    """A value in plain words for a person: strings bare, the empty set "none", sets joined with
    "and", booleans yes/no, records as ``key value`` pairs, tuples comma-joined. Deterministic, like
    ``format_value``."""
    if isinstance(v, bool):
        return "yes" if v else "no"
    if isinstance(v, (int, str)):
        return str(v)
    if isinstance(v, frozenset):
        return " and ".join(sorted(plain_value(x) for x in v)) if v else "none"
    if isinstance(v, tuple):
        return ", ".join(plain_value(x) for x in v) if v else "none"
    if isinstance(v, dict):
        items = v.items() if all(isinstance(k, str) for k in v) else sorted(v.items(), key=lambda kv: format_value(kv[0]))
        return ", ".join(f"{plain_value(k)} {plain_value(x)}" for k, x in items) if v else "none"
    return str(v)


def plain_step(label: str) -> str:
    """``Reject("e2","d")`` -> ``Reject e2 by d``."""
    name, args = parse_label(label)
    return name + (" " + " by ".join(plain_value(a) for a in args) if args else "")


def parse_label(label: str) -> tuple[str, tuple]:
    """``Approve("e1", 2)`` -> ("Approve", ("e1", 2))."""
    name, _, rest = label.partition("(")
    if not rest:
        return name, ()
    v = parse_value("<<" + rest[:-1] + ">>")
    return name, v


@dataclass
class Scenario:
    id: str
    action: str
    requirement_ids: list[str]
    given: dict
    when: list[str]
    then: dict

    def digest(self) -> str:
        return hashlib.sha256(json.dumps(self.text(), sort_keys=True).encode()).hexdigest()[:12]

    def plain(self) -> str:
        """The scenario as a person reads it: the same states and steps as ``text()``, in four lines of
        plain words with no spec notation. Derived mechanically, so it cannot drift from the model."""
        state = lambda d: "; ".join(f"{k}: {plain_value(v)}" for k, v in sorted(d.items()))   # noqa: E731
        return "\n".join([f"{self.id} {self.action} ({', '.join(self.requirement_ids)})",
                          f"Start: {state(self.given)}",
                          "Steps: " + ", then ".join(plain_step(w) for w in self.when),
                          "Result: " + (state(self.then) or "nothing the spec observes changes")])

    def text(self) -> str:
        lines = [f"  {' '.join('@' + r for r in self.requirement_ids)}",
                 f"  Scenario: {self.id} {self.action} ({', '.join(self.requirement_ids)})"]
        given = sorted(self.given.items())
        lines.append(f"    Given {given[0][0]} = {format_value(given[0][1])}")
        lines += [f"      And {k} = {format_value(v)}" for k, v in given[1:]]
        lines.append(f"    When {self.when[0]}")
        lines += [f"      And {w}" for w in self.when[1:]]
        then = sorted(self.then.items())
        if then:
            lines.append(f"    Then {then[0][0]} = {format_value(then[0][1])}")
            lines += [f"      And {k} = {format_value(v)}" for k, v in then[1:]]
        else:
            lines.append("    Then nothing the spec observes has changed")
        return "\n".join(lines)


def export_scenarios(module: str | Path, cfg: str | Path, *, library: list | None = None,
                     graph: StateGraph | None = None, timeout: float = 300) -> list[Scenario]:
    mod: TlaModule = load_module(module)
    tagged = {n: d.tags.req for n, d in mod.definitions.items() if d.tags.req}
    g = graph or state_graph(module, cfg, library=library, timeout=timeout)
    tree = g.bfs_tree()
    order = sorted(tree, key=lambda n: (len(g.path_to(n, tree)), g.key(n)))
    out: list[Scenario] = []
    for name in sorted(tagged):
        hit = None
        for n in order:
            for label, d in g.successors(n):
                if label.split("(")[0] == name:
                    hit = (n, label, d)
                    break
            if hit:
                break
        if hit is None:
            continue           # the action never fires: the dead-action lint and behaviour analysis report it
        path = g.path_to(hit[0], tree) + [hit]
        ghosts = mod.ghosts()
        init = {k: v for k, v in g.states[path[0][0]].items() if k not in ghosts}
        final = {k: v for k, v in g.states[hit[2]].items() if k not in ghosts}
        reqs = list(tagged[name])
        for _, label, _ in path[:-1]:
            for r in tagged.get(label.split("(")[0], []):
                if r not in reqs:
                    reqs.append(r)
        out.append(Scenario(f"S{len(out) + 1}", name, reqs, init, [label for _, label, _ in path],
                            {k: v for k, v in final.items() if init.get(k) != v}))
    return out


def feature_text(module_name: str, scenarios: list[Scenario]) -> str:
    head = [f"# Generated by deixon_engine from {module_name}.tla: one scenario per requirement-carrying action,",
            "# the shortest behaviour that ends with it. Values are in TLA+ notation.",
            f"Feature: {module_name}", ""]
    return "\n".join(head + [s.text() + "\n" for s in scenarios])


class ScenarioLog:
    """``.deixon/scenarios.jsonl``: which scenario texts a person accepted, by elicitation, through the
    headless answers file, which names accepted scenario digests, or through a
    verified driver envelope (bot teams)."""

    def __init__(self, root: str | Path):
        self.root = Path(root)
        self.path = state_path(root, "scenarios.jsonl")

    def _events(self) -> list[dict]:
        """The acceptances that count: in pinned driver mode, only those a signed envelope backs."""
        evs = [json.loads(l) for l in self.path.read_text().splitlines() if l.strip()] if self.path.exists() else []
        from ..driver.backing import pinned, scenario_backed
        if pinned() is not None:
            evs = [e for e in evs if scenario_backed(self.root, e)]
        return evs

    def accept(self, scenario: Scenario, *, via: str, elicitation: dict | None, shown: str | None = None,
               quote: str | None = None) -> dict:
        from ..driver.backing import pinned
        if pinned() is not None and via != "driver-envelope":
            raise Refusal("pinned driver mode accepts scenarios only through the signed driver envelope")
        if via == "elicitation":
            if not elicitation or elicitation.get("action") != "accept":
                raise Refusal("a scenario is accepted only by the person, through MCP elicitation or the "
                              "headless answers file")
        elif via == "answers-file":
            if not elicitation or elicitation.get("action") != "accept" or not elicitation.get("file"):
                raise Refusal("an answers-file scenario acceptance names the file it came from")
        elif via == "driver-envelope":
            if not elicitation or elicitation.get("action") != "accept" or not elicitation.get("file") or \
                    not elicitation.get("key_id"):
                raise Refusal("a driver-envelope scenario acceptance names its file and key")
        else:
            raise Refusal("a scenario is accepted only by the person, through MCP elicitation or the "
                          "headless answers file")
        rec = {"id": scenario.id, "digest": scenario.digest(), "at": time.time(), **elicitation}
        if shown is not None:
            rec["shown"] = shown              # what the person read when accepting
        if quote is not None:
            rec["quote"] = quote              # the person's quoted words, transcribed (answers-file only)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a") as f:
            f.write(json.dumps(rec, sort_keys=True) + "\n")
        return rec

    def unaccepted(self, scenarios: list[Scenario]) -> list[Scenario]:
        """Scenarios whose current text no person has accepted (a changed scenario needs accepting again)."""
        accepted = {e["digest"] for e in self._events()}
        return [s for s in scenarios if s.digest() not in accepted]


def transcription_reasons(root: str | Path, scenarios: list[Scenario]) -> list[str]:
    """``transcription-unquoted``, one per current scenario whose answers-file acceptance names no
    quoted words: the transcribing agent owes the person's words in ``scenarios.accepted`` as
    ``{digest, quote}``. A digest transcribed before quotes existed (a bare string entry) draws the
    reason until the quote is filed and ``accept_scenarios`` re-run — the reason IS the migration
    path, so bare entries need no grandfathering. Scoped to the current export: a stale acceptance
    of changed text never holds done. Envelope and elicitation acceptances owe no quote."""
    filed: dict[str, list[dict]] = {}
    for e in ScenarioLog(root)._events():
        if e.get("via") == "answers-file":
            filed.setdefault(e["digest"], []).append(e)
    reasons = []
    for s in sorted(scenarios, key=lambda s: s.id):
        evs = filed.get(s.digest())
        if evs is not None and not any(e.get("quote") for e in evs):
            reasons.append(f"transcription-unquoted: {s.id}: the answers-file acceptance names no quoted "
                           f"words: transcribe the person's approval as {{digest, quote}} in "
                           f"scenarios.accepted and re-run accept_scenarios")
    return reasons


def scenarios_json(scenarios: list[Scenario]) -> str:
    return json.dumps([{**asdict(s), "given": {k: format_value(v) for k, v in s.given.items()},
                        "then": {k: format_value(v) for k, v in s.then.items()}, "digest": s.digest()}
                       for s in scenarios], indent=1)


def check_scenario_text(text: str) -> None:
    """Refuse to show a scenario the person could not read: spec syntax on any line, or a
    form over ``FORM_LIMIT`` characters."""
    from .questions import QuestionRefused, check_form, spec_syntax
    for line in text.splitlines():
        mark = spec_syntax(line)
        if mark:
            raise QuestionRefused(f"the scenario would show spec syntax ({mark!r} in {line.strip()[:80]!r})")
    try:
        check_form(text, "scenario")
    except QuestionRefused as exc:
        raise QuestionRefused(f"{exc}. A shorter behaviour (fewer steps or variables in the model) is "
                              "needed") from None
