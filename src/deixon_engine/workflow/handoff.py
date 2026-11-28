"""The hand-off package (S2): what the person gives any coding agent.

The refined requirements document, the acceptance scenarios, and a prompt written by the
engine. Specs-R itself is left out on purpose, so the code is written from intent,
independently of the formal model, and the S3 comparison means something. Refused while
the requirements are not done (the TLA+ done-gate's reasons), so a hand-off is never
made of unsettled requirements.
"""

from __future__ import annotations

from pathlib import Path

from ..errors import Refusal
from ..refine.scenarios import export_scenarios, feature_text, scenarios_json
from ..layout import state_path
from .active import record_active


class HandoffRefused(Refusal):
    """The hand-off was refused: the requirements are not done, or an input is missing."""


PROMPT = """# Build brief: {name}

Build to the requirements in `requirements.md`. That file is the only statement of
intent: it is refined, checked and settled, and nothing outside it overrules it.

## What you have

- `requirements.md`: the refined requirements. Do not edit the requirements.
- If a sentence cannot be implemented as written, stop that part of the work; report a sentence you cannot implement as a question, quoting the sentence.
- `scenarios.feature` and `scenarios.json`: {n} acceptance scenarios, one per
  requirement-carrying behaviour, each labelled with its requirement ids. They are your
  oracle for whether the behaviour holds. Run the scenarios as tests in your own loop.

## What you do not have

The formal specs are not provided on purpose: the implementation is checked afterwards
against an independent model of these same requirements. Do not ask for the specs;
work from the requirements and the scenarios.

## Done when

Every scenario passes against your implementation, and every requirement sentence is
either implemented or reported back as a question.
"""


def _need(path: Path, what: str) -> Path:
    if not path.is_file():
        raise HandoffRefused(f"{what} is not a file: {path}")
    return path


def export_handoff(root: str | Path, requirements: str | Path, module: str | Path,
                   cfg: str | Path, out_dir: str | Path | None = None,
                   alloy_model: str | Path | None = None) -> dict:
    """Write the hand-off package and mark specs-R active. ``root`` is the run's root (its
    question and scenario logs say whether the requirements are done); ``requirements``,
    ``module`` and ``cfg`` are files. Default directory: ``.deixon/handoff/<name>/``.
    ``alloy_model`` credits requirements its Alloy asserts show able to fail, and is
    recorded active for S5's Alloy carry decisions."""
    from ..refine.done import tla_reasons
    root = Path(root)
    req = _need(Path(requirements), "requirements")
    mod = _need(Path(module), "specs-R module")
    cf = _need(Path(cfg), "specs-R cfg")
    am = _need(Path(alloy_model), "specs-R Alloy model") if alloy_model is not None else None
    if (reasons := tla_reasons(root, mod, cf, req, am)):
        raise HandoffRefused("specs-R is not done ({}):\n{}".format(
            len(reasons), "\n".join(f"  - {r}" for r in reasons)))
    name = mod.stem
    out = Path(out_dir) if out_dir is not None else state_path(root, "handoff", name)
    out.mkdir(parents=True, exist_ok=True)
    (out / "requirements.md").write_bytes(req.read_bytes())
    sc = export_scenarios(mod, cf)
    (out / "scenarios.feature").write_text(feature_text(name, sc))
    (out / "scenarios.json").write_text(scenarios_json(sc))
    (out / "HANDOFF.md").write_text(PROMPT.format(name=name, n=len(sc)))
    record_active(root, module=str(mod), cfg=str(cf), requirements=str(req),
                  alloy=str(am) if am is not None else None)
    return {"dir": str(out), "requirements": str(out / "requirements.md"),
            "scenarios": [s.id for s in sc],
            "files": ["HANDOFF.md", "requirements.md", "scenarios.feature", "scenarios.json"]}
