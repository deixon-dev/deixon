import os
from pathlib import Path

import pytest

# the Java input cache writes into the analysed tree's state folder. It is off for the whole run, module-scoped
# fixtures included, so no committed fixture gains one; tests/test_java_cache.py turns it on per test.
os.environ["DX_JAVA_CACHE"] = "0"
# the same for the Go input cache; tests/test_go_cache.py turns it on per test.
os.environ["DX_GO_CACHE"] = "0"

ROOT = Path(__file__).resolve().parent.parent
FIX = ROOT / "tests" / "fixtures"


@pytest.fixture
def fix() -> Path:
    return FIX


def write_tla(tmp_path: Path, name: str, module: str, cfg: str) -> tuple[Path, Path]:
    m, c = tmp_path / f"{name}.tla", tmp_path / f"{name}.cfg"
    m.write_text(module)
    c.write_text(cfg)
    return m, c


# every @req step on Next says for itself whether it
# uses anything from outside. The step-2 fixtures (tests/fixtures/refine_tagged) tag only their inputs; these are the steps
# they leave, named by hand (not computed by the engine under test).
INPUTS_LOCAL_STEPS = {
    "Pool": ["AcquireTake", "AcquireWait", "Release", "ReleaseInvalid", "Shutdown", "FinishShutdown", "Restart"],
    "Loans": ["Submit", "Resubmit"],
}


def add_local(text: str, steps) -> str:
    """``text`` with ``\\* @local: <step> works only on state held here`` above each named definition: a distinct
    why per step, as the lint wants."""
    import re
    for s in steps:
        text, n = re.subn(rf"^({re.escape(s)}\s*(?:\(|==))", rf"\\* @local: {s} works only on state held here\n\1",
                          text, count=1, flags=re.M)
        assert n == 1, s
    return text


def copy_with_local_steps(src_dir: Path, module: str, dest: Path) -> Path:
    """A copy of an outside-inputs fixture with every step it leaves untagged marked ``@local``."""
    (dest / f"{module}.tla").write_text(add_local((src_dir / f"{module}.tla").read_text(), INPUTS_LOCAL_STEPS[module]))
    for f in (f"{module}.cfg", "requirements.md"):
        (dest / f).write_text((src_dir / f).read_text())
    return dest
