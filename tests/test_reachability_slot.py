"""P3: the reachability slot in from-code reports is never silently omitted.

Fixture (dd task-5 Q3): a deprecated compatibility class used only under one
build flag — ``tests/fixtures/java/compat``.  The class lives in
``src/legacy/java`` and is compiled only under the ``-Plegacy`` profile (pom.xml),
so it is not reachable from a supported configuration.  Both renderers must print
the determinable line when the impact record carries one, and ``not checked`` when
it does not — never silently omit, never guess.
"""

from pathlib import Path

from deixon_engine import impact as I
from deixon_engine.diagnostics import github as G
from deixon_engine.findings import contract as C
from deixon_engine.findings import report as Rep
from deixon_engine.findings import store as S

KIND = "wait-without-predicate-loop"
UNIT_PATH = "compat/src/legacy/java/compat/LegacyBridge.java"
FUNCTION = "LegacyBridge.callAppenders"

REACHABLE_LINE = (
    "not reachable from a supported configuration: LegacyBridge is compiled only "
    "under the -Plegacy profile (pom.xml), not in the default build"
)


def _impact(reachability: str) -> dict:
    not_established = I.not_established_topics()
    counter_case = ""
    if not reachability:
        not_established += ["reachability: not established", "counter-case: not established"]
    else:
        counter_case = "the default build does not include the class, so the path is not compiled in"
    return I.impact(
        consequence="a logging thread reads a null appender chain and throws NPE",
        triggers=[{"condition": "removeAllAppenders runs while callAppenders is between "
                                "the null check and the use", "plausibility": "unlikely"}],
        reachability=reachability,
        counter_case=counter_case,
        not_established=not_established,
    )


def _record(impact: dict) -> dict:
    unit = {"path": UNIT_PATH, "function": FUNCTION, "text_digest": "t1"}
    return C.mint_record(mode="code", kind=KIND, unit=unit, basis="read",
                         locator=C.no_locator("read"), impact=impact)


def _report(record: dict) -> Rep.Report:
    currents = [S.current_from(record)]
    comparison = S.compare({}, currents)
    head = Rep.MappingHead(units={C.unit_key(record): ()})
    return Rep.build("r1", currents, comparison, diff=Rep.Diff(), head=head)


def test_the_fixture_is_a_deprecated_class_gated_by_one_build_flag(fix):
    root = Path(fix) / "java" / "compat"
    src = (root / "src" / "legacy" / "java" / "compat" / "LegacyBridge.java").read_text()
    pom = (root / "pom.xml").read_text()
    assert "@Deprecated" in src
    assert "src/legacy/java" in pom and "<id>legacy</id>" in pom


def test_the_q3_shape_prints_the_reachable_line():
    text = _report(_record(_impact(REACHABLE_LINE))).render()
    assert f"reachability: {REACHABLE_LINE}" in text


def test_the_github_body_prints_the_reachable_line():
    lines = "\n".join(G._impact_lines({"impact": _impact(REACHABLE_LINE)}))
    assert f"- reachability: {REACHABLE_LINE}" in lines


def test_an_undetermined_reachability_says_not_checked():
    text = _report(_record(_impact(""))).render()
    assert "reachability: not checked" in text


def test_the_github_body_says_not_checked_when_undetermined():
    lines = "\n".join(G._impact_lines({"impact": _impact("")}))
    assert "- reachability: not checked" in lines
