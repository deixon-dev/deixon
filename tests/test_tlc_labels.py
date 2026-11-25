"""TLC trace labels: a step taken through an instantiated module's operator names that operator."""
from deixon_engine.checker.tlc import _parse_trace


def test_a_step_through_an_instance_is_the_operators_name_with_its_arguments():
    states, _ = _parse_trace([
        "State 1: <Initial predicate>",
        "/\\ x = 0",
        'State 2: <C!CRead("a") line 12, col 3 to line 14, col 20 of module Counting>',
        "/\\ x = 1",
        'State 3: <Outer!C!CWrite("a", 2) line 9, col 1 to line 9, col 30 of module Counting>',
        "/\\ x = 2",
        "State 4: <Tick line 5, col 1 to line 5, col 9 of module Counting>",
        "/\\ x = 3",
    ])
    assert [(s.action, s.args) for s in states] == [("Init", ()), ("CRead", ("a",)), ("CWrite", ("a", "2")),
                                                     ("Tick", ())]
