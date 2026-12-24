"""F17a: a corrupt ``workflow/active.json`` is named by the done-gate, never passed silently.

The marker is corrupt when the file exists but ``load_active`` cannot read a specs-R from it
(bad JSON, or a JSON value without ``module``/``cfg``). The check-in hook keeps its quiet
skip (exit 0); ``workflow_done`` refuses naming the file, on every entry including E3.
"""

from __future__ import annotations

import pytest

from deixon_engine.refine.begin import record_entry
from deixon_engine.workflow import active
from deixon_engine.workflow.resolution import WorkflowRefused, workflow_done


def _corrupt(root, text="{not json"):
    p = active.path(root)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)
    return p


def test_e3_entry_with_corrupt_marker_is_refused_not_done(tmp_path):
    record_entry(tmp_path, "check in a change", "E3", "review-diff")
    _corrupt(tmp_path)
    with pytest.raises(WorkflowRefused, match="active.json"):
        out = workflow_done(tmp_path)
        print("workflow_done on corrupt active.json returned:", out)
