"""The public tree carries no trace of private records or of how the tool was evaluated.

Each rule is a pattern for wording that only private material produces: citations of records and decisions, the
vocabulary of evaluation runs, run and finding numbers, and work codes. Every tracked text file is scanned; the
planted-fault test shows each rule fires (Rule 2). ALLOWED lists the few lines where a rule's word is the product's
own vocabulary.
"""
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SELF = "tests/test_public_wording.py"

RULES = {
    "record citation": re.compile(
        r"(?i)\binternal (?:evaluation )?records?\b|\bowner (?:decision|ruling)s?\b"
        r"|\bpre-?registration\b|\bprereg(?:'d|s)?\b"),
    "evaluation wording": re.compile(
        r"(?i)\bevaluated projects?\b|\bclean-?room\b|\bevaluation runs?\b|\bearlier rounds? of\b|\badjudicat\w*"
        r"|\brecall@\d|\brecall (?:set|bench|pilot)s?\b|\bblind(?:ed)? (?:tester|session|judging)s?\b"
        r"|\bfriction logs?\b|\bpkt-[a-h]\b|\b[Pp]ersona\b|\bpersona-\w+"),
    "tester": re.compile(r"\btesters?\b"),
    # an evaluation run's number: "run 24", "run-29", "runs 25-43", "clean-room run 5" (not "runs 3 replicas")
    "run number": re.compile(r"(?i)\bruns? \d{2}\b(?![.\d])|\bruns?-\d{1,2}\b|\b(?:clean-?room|evaluation) runs? \d"),
    "private path": re.compile(r"\.\./benchmarks\b"),
    # a citation of the private records repository: a dated decision path, or the phrase for where it lives. The
    # word on its own is the product's own (AGENTS.md), so the rule is the citation, not the vocabulary.
    "private record path": re.compile(
        r"(?i)decisions/\d{4}-\d{2}-\d{2}-|\bgovernance\s+[`'\"]?main\b|\bgovernance decisions?\b"),
    "finding number": re.compile(r"\bR(?:[2-9]\d|\d{3})[a-d]?\b"),
    "work code": re.compile(
        r"\b(?:RC|FC|BC|BT|FR|MR|MU|RH|SM|NRUN|GRUN|EX|TX|DM|NP|CM|AF|CT|GD|IN|OW|SP|WD|SL|PC|FG|CW|ORM|RG|EH|GU"
        r"|RL|RF|IM|IP|PB|BW|RM|SK|XT|DL|PU|SG|WT|CJ|GC|VC|PT|JO|HP|ST|EG|FX)\d+[a-z]?\b"),
}

#: (path, rule): a word the product itself uses there.
ALLOWED = {
    ("src/deixon_engine/integrations/egm.py", "evaluation wording"),  # EGM's own section names include "persona"
}

_BINARY = re.compile(r"\.(?:jar|png|gif|ico|gz|tgz|zip|pdf)$")


def violations(path: str, text: str) -> list[str]:
    out = []
    for n, line in enumerate(text.splitlines(), 1):
        for name, rule in RULES.items():
            if (path, name) in ALLOWED:
                continue
            m = rule.search(line)
            if m:
                out.append(f"{path}:{n}: {name}: {m.group(0)!r}")
    return out


def test_no_tracked_file_carries_private_wording():
    files = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True).stdout.split()
    found = []
    for f in files:
        if f == SELF or _BINARY.search(f):
            continue
        try:
            text = (ROOT / f).read_text(encoding="utf-8")
        except (UnicodeDecodeError, FileNotFoundError):
            continue
        found += violations(f, text)
    assert found == [], "\n".join(found[:60])


def test_each_rule_fires_on_a_planted_line_and_spares_product_wording():
    planted = {
        "record citation": "see the internal record for why",
        "evaluation wording": "found in an evaluated project",
        "tester": "two testers missed it",
        "run number": "seen in run 24",
        "run number ": "seen in run-2",
        "finding number": "fixed for R108",
        "private path": "python3 run.py ../benchmarks/work/x",
        "private record path": "see decisions/2026-12-13-x.md, and governance main, for why",
        "work code": "the FC1 step",
    }
    for name, line in planted.items():
        hits = violations("x.py", line)
        assert any(f": {name.strip()}:" in h for h in hits), (name, hits)
    for fine in ("@req R10", "R1. The input", "a Tester sig", "run2 = x", "runs 3 replicas", "we run 3.12", "failed on runs 1-2", "wire/packet.py",
                 "F1 is not asked", "the E3 review", "round-trip", "around a loop"):
        assert violations("x.py", fine) == [], fine
    assert violations("src/deixon_engine/integrations/egm.py", '"persona")') == []
