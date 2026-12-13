"""The structural model of the joined slice, and its real Alloy check (design §5).

The model encodes the blend's located sites as an **ordered path of steps**: each step is one consume the reader
located, its ``inForce`` guards are the conditions the reader found enclosing it, and the entry is the declared
entry point the anchored heading resolved to. Every fact cites its **instruction anchor** and its ``@code``
source, printed as tags and as comments, so a reader can trace the model back to the quote and the line.

The assertion is the obligation as an invariant over the encoded path: *no step consumes a subject without a
guard in force*. The counterexample, when there is one, names the step that consumes and the guard set it lacks;
the model is **capped at model-level** and confirms nothing about the code beyond the sites it was written from.

Three things are printed with every run, because the design refuses a verdict without them:

* the **scope** each check ran at, and that a clean run only bounds the encoded paths;
* the **witness** run: the model must be able to reach a consuming step at all, or the assertion would be
  vacuous and its failure meaningless;
* the **control** model, built from the subjects the same run found ENFORCED: the assertion must hold there, or
  the encoding — not the code — is what the finding reflects, and the row is refused.

No instruction is claimed to be correct, complete, obeyed or high-quality, and no CWE, severity or exploit is
named: the model says only that, inside these bounds, the located path keeps or breaks the quoted obligation.
"""

from __future__ import annotations

from dataclasses import dataclass

_NAME = str.maketrans({"-": "_", ".": "_", "/": "_", " ": "_"})  # kept for the step comments' stability


def _atom(prefix: str, text: str, used: dict[str, str]) -> str:
    base = "".join(ch if ch.isalnum() or ch == "_" else "_" for ch in text)
    if not base or not (base[0].isalpha() or base[0] == "_"):
        base = f"_{base}"
    name = f"{prefix}_{base}"
    if name in used and used[name] != text:
        i = 2
        while f"{name}_{i}" in used:
            i += 1
        name = f"{name}_{i}"
    used[name] = text
    return name


@dataclass(frozen=True)
class ModelResult:
    assert_name: str
    verdict: str                     # HOLDS | COUNTEREXAMPLE | REFUSED | UNAVAILABLE
    witness: str                     # SAT | UNSAT | UNKNOWN
    counterexample: list[str]
    control: dict
    scope: str
    note: str
    text: str = ""

    def to_dict(self) -> dict:
        return {"assert": self.assert_name, "verdict": self.verdict, "witness": self.witness,
                "counterexample": list(self.counterexample), "control": dict(self.control),
                "scope": self.scope, "cap": "model-level", "note": self.note}


def emit_model(rows, *, include_subjects: set[str] | None = None) -> str:
    """One Alloy model of the joined rows' located steps, with each fact's anchor and ``@code`` citation.

    A step is one located consume, as the join read it: ``inForce`` is non-empty when the row's own reading found a
    guard on the path for that subject, and ``none`` when it did not. The step's comment prints the site, so the
    counterexample names a line a reader can open."""
    steps: list[tuple[str, str, str, list[str], object]] = []
    seen: set[tuple[str, int, str]] = set()
    subjects: dict[str, str] = {}
    guards: dict[str, str] = {}
    entries: dict[str, str] = {}
    for row in rows:
        entry_atom = _atom("E", row.entry_file or "no_file", entries)
        for reading in row.readings:
            if include_subjects is not None and reading.subject not in include_subjects:
                continue
            if not reading.consumes:
                continue
            subject_atom = _atom("Sub", reading.subject, subjects)
            guarded = {f"{c.file}:{c.line}" for c in reading.guarded}
            for site in reading.consumes:
                key = (site.file, site.line, reading.subject)
                if key in seen:
                    continue
                seen.add(key)
                step_atom = f"S{len(steps) + 1}"
                if f"{site.file}:{site.line}" in guarded:
                    label = f"{reading.subject} guarded on the path"
                elif reading.verdict == "ENFORCED" and reading.raises:
                    # the reading found the enforcing action elsewhere (the code invokes the value): the step is
                    # covered by it, and the atom says where, so a reader can check the citation
                    label = f"{reading.subject} enforced at {reading.raises[0].file}:{reading.raises[0].line}"
                else:
                    label = ""
                atoms = [_atom("G", label, guards)] if label else []
                steps.append((step_atom, entry_atom, subject_atom, atoms, site))
    if not steps:
        raise ValueError("no located step to model")
    lines = ["module blend_obligation", "open util/ordering[Step]", "",
             "-- the anchored obligations, and the code each row was joined to"]
    lines += [f"-- @req {row.anchor.id} {row.anchor.quote} ({row.anchor.file}:{row.anchor.line})" for row in rows]
    lines += sorted({f"-- @code {row.entry_file}:{row.entry_line} (entry {row.entry_name})"
                     for row in rows if row.entry_file})
    lines += [""]
    lines += ["abstract sig Subject {}"]
    lines += [f"one sig {atom} extends Subject {{}}  -- {text}" for atom, text in subjects.items()]
    lines += ["", "abstract sig Guard {}"]
    lines += [f"one sig {atom} extends Guard {{}}  -- {text}" for atom, text in guards.items()] or ["-- no guard found"]
    lines += ["", "abstract sig Entry {}"]
    lines += [f"one sig {atom} extends Entry {{}}  -- {text}" for atom, text in entries.items()]
    lines += ["", "abstract sig Step {", "  entry: one Entry,", "  subject: one Subject,", "  inForce: set Guard",
              "}"]
    lines += [f"one sig {step} extends Step {{}}  -- {site.file}:{site.line}  {site.text}"
              for step, _, _, _, site in steps]
    lines += ["", "fact Located {"]
    lines += [f"  {step}.entry = {entry}" for step, entry, _, _, _ in steps]
    lines += [f"  {step}.subject = {subject}" for step, _, subject, _, _ in steps]
    lines += [f"  {step}.inForce = {' + '.join(atoms) if atoms else 'none'}"
              for step, _, _, atoms, _ in steps]
    lines += ["}", "fact PathOrder { first = " + steps[0][0] +
              "".join(f" next[{a}] = {b_tag}" for (a, _, _, _, _), (b_tag, _, _, _, _) in zip(steps, steps[1:]))
              + " }", "",
              "-- the obligation, as an invariant over the encoded path",
              "assert ObligationKept { all s: Step | some s.inForce }",
              "run UncheckedStep { some s: Step | no s.inForce } for 6",
              "run WitnessStep { some s: Step | some s.subject } for 6",
              "check ObligationKept for 6"]
    return "\n".join(lines) + "\n"


def check(rows, *, timeout: float = 300.0) -> ModelResult | None:
    """Run the finding model and its control. ``None`` when no row produced a located step at all."""
    steps = [reading for row in rows for reading in row.readings if reading.consumes]
    if not steps:
        return None
    scope = f"{len(steps)} located consume site(s), {len(rows)} anchored row(s), scope 6"
    try:
        text = emit_model(rows)
        finding = _run(text, timeout=timeout)
        enforced_only = {s for row in rows for s in [r.subject for r in row.readings if r.verdict == "ENFORCED"]}
        control = _run(emit_model(rows, include_subjects=enforced_only), timeout=timeout) if enforced_only else None
    except Exception as exc:                     # no Alloy/JVM, or a model Alloy will not parse
        return ModelResult("ObligationKept", "UNAVAILABLE", "UNKNOWN", [], {"verdict": "NOT-RUN"}, scope,
                           f"the checker did not run: {exc}")
    control_rec = ({"verdict": control["check"], "scope": control["scope"]} if control else
                   {"verdict": "NOT-RUN", "why": "this run found no enforced row to control against"})
    if control is not None and control["check"] == "COUNTEREXAMPLE":
        return ModelResult("ObligationKept", "REFUSED", finding["witness"], finding["counterexample"],
                           control_rec, scope,
                           "the control model (the ENFORCED subjects only) also has a counterexample: the encoding, "
                           "not the code, is what fails, so no row from this model is admissible", text=text)
    if finding["witness"] != "SAT":
        return ModelResult("ObligationKept", "REFUSED", finding["witness"], [], control_rec, scope,
                           "the witness run has no instance: the assertion would be vacuous, so its verdict says "
                           "nothing", text=text)
    note = ("the model bounds the encoded path only: it does not decide whether a guard is adequate, and it says "
            "nothing about whether a model obeys an instruction")
    verdict = "COUNTEREXAMPLE" if finding["check"] == "COUNTEREXAMPLE" else "HOLDS"
    return ModelResult("ObligationKept", verdict, finding["witness"], finding["counterexample"], control_rec,
                       scope, note, text=text)


def _run(text: str, *, timeout: float) -> dict:
    from ..checker.alloy import command_errors, render_instance, run_alloy_text
    run = run_alloy_text(text, timeout=timeout, name="blend_obligation")
    if run.timed_out:
        raise TimeoutError("Alloy timed out on the slice's model")
    errors = command_errors(run)
    if errors:
        raise ValueError(f"Alloy could not analyse {errors[0][0]}: {errors[0][1]}")
    witness = next((c for c in run.commands if c.label.endswith("WitnessStep")), None)
    check = next((c for c in run.commands if c.check), None)
    if check is None or witness is None:
        raise ValueError("the model ran without its witness or its check command")
    lines = []
    if check.sat:
        lines = render_instance(check.instance)
    return {"witness": "SAT" if witness.sat else "UNSAT" if witness.sat is False else "UNKNOWN",
            "check": "COUNTEREXAMPLE" if check.sat else "HOLDS" if check.sat is False else "UNKNOWN",
            "counterexample": lines, "scope": f"scope 6, {len(run.commands)} command(s)"}
