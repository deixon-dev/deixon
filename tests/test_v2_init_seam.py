"""The init-track rules run over a fact-provider seam, never over AST.

``_init_rule_candidates`` takes a provider (method names + lines, the
initializer's name, transitive/direct writes, readers, zero-defaults,
dividers, comparisons) and returns R1/R2/R3 candidates. This synthetic
provider proves the rules never touch the AST -- and stands as the
conformance target any future Java/Go provider must meet. The init-track
tests pin the Python AST provider behind the same seam, unchanged.
"""

from deixon_engine.index.patterns import _init_rule_candidates


class _Syn:
    """Hand-built facts (no AST): a variant entry pair (R1), a zero divisor (R2),
    a change-suppressing cache (R3), and a non-variant pair (load/store) with the
    same write asymmetry that must NOT fire (the variant-name test)."""

    methods = {"__init__": 1, "connect": 5, "connect_file": 10, "get": 15, "divm": 20,
               "setm": 25, "cachem": 30, "load": 35, "store": 40}
    initializer = "__init__"
    _dw = {"__init__": {"a", "b", "c", "z", "f"}, "connect": {"a", "b", "c"},
           "connect_file": {"a", "b"}, "get": set(), "divm": set(), "setm": {"z"},
           "cachem": {"f"}, "load": {"a", "b", "c"}, "store": {"a", "b"}}
    _r = {"get": {"a", "b", "c", "z", "f"}}
    zero = {"z"}
    divs = {"z": {"divm"}}
    cmp = {"cachem": {"f"}}

    def writes(self, m):
        return set(self._dw.get(m, ()))

    def direct_writes(self, m):
        return set(self._dw.get(m, ()))

    def readers(self, f, besides=()):
        return sorted(m for m in self._r if f in self._r[m] and m not in besides)


def test_rules_fire_over_a_synthetic_provider():
    got = _init_rule_candidates(_Syn(), "pkg.C", "pkg/c.py")
    # the global R2/R3/R1 order is init_candidates' (pinned by the init-track tests); here, the set fires
    assert sorted((x["rule"], tuple(x["fields"])) for x in got) == \
        [("R1", ("c",)), ("R2", ("z",)), ("R3", ("f",))]
    by_rule = {x["rule"]: x for x in got}
    assert by_rule["R1"]["functions"] == ["pkg.C.connect", "pkg.C.connect_file"]
    assert by_rule["R1"]["line"] == 10 and by_rule["R2"]["line"] == 20 and by_rule["R3"]["line"] == 30
    assert by_rule["R2"]["state"] == ["pkg.C.z"] and by_rule["R1"]["readers"] == ["pkg.C.get"]
    assert "__init__ sets z to 0" in by_rule["R2"]["evidence"]
    assert "connect_file" in by_rule["R1"]["evidence"] and "cachem compares f" in by_rule["R3"]["evidence"]
