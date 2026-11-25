"""A task started and dropped (``discarded-task``). The basic cases are in test_patterns.py; these are the
project that defines its own ``create_task`` (an untyped receiver may be it), the proposal the finding makes, and
the catalogue signal."""

from pathlib import Path

from deixon_engine.catalogue import for_signal
from deixon_engine.index.patterns import bug_patterns
from deixon_engine.index.python import build_index
from deixon_engine.survey.slices import propose_slices
from test_patterns import FIX, SRC, load_mutant

OWN = Path(__file__).resolve().parent / "fixtures" / "patterns" / "owntask"
OWN_RULE = ('if c.func.attr in own_names and self.e.resolve_call(c, fn).status == "unresolved":',
            'if False:')


def _dropped(found):
    return sorted(p.function for p in found if p.kind == "discarded-task")


def test_an_untyped_receiver_is_not_reported_where_the_project_defines_create_task():
    assert _dropped(bug_patterns(build_index(OWN))) == ["own.conn.Reader.bad_module_call"]


def test_mutant_without_the_own_name_rule_reports_the_untyped_receiver():
    source = SRC.read_text()
    assert source.count(OWN_RULE[0]) == 1
    mutant = load_mutant(source.replace(*OWN_RULE))
    assert _dropped(mutant.bug_patterns(build_index(OWN))) == ["own.conn.Reader.bad_module_call",
                                                               "own.conn.Reader.good_untyped_receiver"]


def test_the_finding_is_a_pattern_proposal_reaching_the_task_body(tmp_path):
    res = propose_slices(build_index(FIX), root=str(FIX), history_root=None)
    [p] = [p for p in res if "pat.tasks.Conn.bad_nested_cancel" in p.functions]
    assert p.track == "pattern" and "ordering" in p.properties
    assert "pat.tasks.Conn.bad_nested_cancel.cancel" in p.functions
    assert any(s.kind == "pattern" and "discarded-task" in s.source for s in p.signals)


def test_the_catalogue_maps_the_signal_to_async_ordering():
    assert for_signal("pattern:discarded-task") == ["async-ordering"]
