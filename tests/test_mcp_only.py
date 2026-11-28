"""GOVERNANCE Rule 11, as tests: engine tools are served over MCP only.

Two scans fail CI on regression: the shipped package grows no shell entry
point outside the allowlist (the server, the driver key tooling, and the
three git-invoked hook entry points), and skills plus the user manual never
mention the removed CLIs again.
"""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "deixon_engine"

#: modules allowed a ``__main__`` guard or an argument parser: the server itself,
#: the host-side driver key tooling (the private key never enters the workspace),
#: and hook plumbing git invokes (which reaches the engine through headless MCP calls).
ENTRY_ALLOWLIST = {
    "driver/__main__.py",
    "guard/hook.py",
    "workflow/hook.py",
    "survey/gate.py",
}

_GUARD = re.compile(r"""^\s*if __name__ == ['"]__main__['"]\s*:""", re.MULTILINE)
_PARSER = re.compile(r"argparse\.ArgumentParser\(")

#: files whose CLI/terminal flows are rewritten by the migration's last unit; the lint
#: exempts them until then (not an allowlist: Unit 4 deletes this set with the rewrites).
PENDING_REWRITE = {
    "src/deixon_engine/skills/first-look.md",
    "docs/user-manual/bot-teams.md",
    "docs/user-manual/use-cases.md",
}

_DEAD = re.compile(r"mcp\.cli\b|mcp/cli\b|tty_prompt\b|cli-tty\b"
                   r"|-m deixon_engine\.survey\.(miner|hunt)\b"
                   r"|-m deixon_engine\.guard\.jit\b|jit\.py (approve|run|review)\b"
                   r"|refine\.frozen <root>|--print-hook\b")


def test_no_shell_entry_point_outside_the_allowlist():
    offenders = []
    for path in sorted(SRC.rglob("*.py")):
        rel = path.relative_to(SRC).as_posix()
        if rel == "mcp/__main__.py":
            continue                      # the server entry itself, by definition
        try:
            text = path.read_text()
        except OSError:
            continue
        if _GUARD.search(text) or _PARSER.search(text):
            if rel not in ENTRY_ALLOWLIST:
                offenders.append(rel)
    assert offenders == [], f"new shell entry points outside Rule 11's allowlist: {offenders}"


def test_skills_and_user_manual_never_mention_the_removed_clis():
    roots = [SRC / "skills", ROOT / "docs" / "user-manual"]
    offenders = []
    pending = []
    for top in roots:
        for path in sorted(top.rglob("*.md")):
            rel = path.relative_to(ROOT).as_posix()
            for n, line in enumerate(path.read_text().splitlines(), 1):
                if _DEAD.search(line):
                    (pending if rel in PENDING_REWRITE else offenders).append(f"{rel}:{n}")
    assert pending, "Unit 4 landed: delete PENDING_REWRITE, it must be empty by now"
    assert offenders == [], f"removed-CLI mentions outside the pending rewrites: {offenders}"
