"""The requirements done-gates as reusable reason lists.

``tla_reasons`` is the TLA+ side's gate (the same pieces ``refine_done`` reports: behaviour
findings, falsifiability per requirement id, open questions, unaccepted scenarios, NFR,
fresh readers, removed requirements, stale grounded context). The workflow hand-off refuses while it lists reasons,
so a hand-off is never made of unsettled requirements. A test pins this equal to what the
``refine_done`` tool reports on the same inputs, so the two cannot drift apart.
"""

from __future__ import annotations

from pathlib import Path


def tla_reasons(root: str | Path, module: str | Path, cfg: str | Path,
                requirements: str | Path, alloy_model: str | Path | None = None) -> list[str]:
    from ..falsify import alloy_falsified_reqs
    from .behaviour import analyse_tla, requirements_done
    from .ledger import check as removals
    from .nfr import done_reasons
    from .questions import QuestionLog
    from .readings import done_reasons as readers_owed
    from .requirements import load_requirements
    from .scenarios import ScenarioLog, export_scenarios
    reqs = load_requirements(requirements)
    r = analyse_tla(module, cfg, reqs, root=root)
    pending = ScenarioLog(root).unaccepted(export_scenarios(module, cfg))
    alloy = alloy_falsified_reqs(alloy_model) if alloy_model is not None else frozenset()
    _, reasons = requirements_done(reqs, r, open_questions=len(QuestionLog(root).open()),
                                   unaccepted_scenarios=len(pending), alloy_falsifiable=alloy)
    from ..integrations.lean import lean_anchor_reasons
    from ..workflow.grounding import stale_context
    return reasons + done_reasons(root) + readers_owed(root, requirements) + \
        removals(root, requirements, reqs) + lean_anchor_reasons(root, reqs) + \
        stale_context(root, requirements, module)
