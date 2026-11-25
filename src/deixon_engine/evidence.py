"""How deixon may gather evidence, and how strong a finding's evidence is.

The person chooses, at setup, what deixon may do beyond reading code:

    static         read code, ask questions (always allowed; the default)
    run_local      replay counterexamples on the code, with stand-ins for external services
    run_test_env   replay against real services in a test environment the person names
    observations   read logs or traces the person supplies (nothing is executed)

Every finding states the strongest evidence it reached, from weakest to strongest:

    model-level                       a counterexample in the model only
    statically confirmed              each step checked against the code without running it
    reproduced on the code            replayed on the real code (stand-ins for services)
    reproduced against real services  replayed in the named test environment
    observed in the system            seen in the logs or traces the person supplied

A mode makes some levels reachable; the policy says which level a finding must reach to be
reported as a bug, and that level must be reachable under the chosen modes.
"""

from __future__ import annotations

LEVELS = ("model-level", "statically confirmed", "reproduced on the code", "reproduced against real services",
          "observed in the system")
MODES = ("static", "run_local", "run_test_env", "observations")
RUNS_CODE = ("run_local", "run_test_env")

_REACHES = {"static": ("model-level", "statically confirmed"),
            "run_local": ("reproduced on the code",),
            "run_test_env": ("reproduced against real services",),
            "observations": ("observed in the system",)}


def rank(level: str) -> int:
    return LEVELS.index(level)


def reachable(modes) -> tuple[str, ...]:
    """The evidence levels a finding can reach under these modes, weakest first."""
    got = {lv for m in set(modes) | {"static"} for lv in _REACHES[m]}
    return tuple(lv for lv in LEVELS if lv in got)


def default_bug_level(modes) -> str:
    """Without a stated requirement, a bug needs the strongest code-level evidence the modes allow:
    reproduction on the code when running is allowed, static confirmation otherwise."""
    modes = set(modes)
    if "run_local" in modes or "run_test_env" in modes:
        return "reproduced on the code" if "run_local" in modes else "reproduced against real services"
    return "statically confirmed"
