"""The answers file as it stood when the run began.

An answers file the agent writes could clear every unaccepted scenario and every owed NFR assumption.
So the design is to:
- **freeze NFR:** an NFR assumption counts as answered from the answers file only when the file is byte for byte
  the one ``begin_run`` found when the run began (the person's file, written before the run);
- **audit scenarios:** scenario acceptance through the file keeps working (for clients
  without elicitation), but ``refine_done`` lists every acceptance that came from the file and flags those from a
  file that changed after the run began, and the skill must show that list to the person.

``begin_run`` records the file's sha256 (or that there was none) in ``.deixon/answers-frozen.json`` once, at the
first start of a run. A later ``begin_run``, ``fresh`` included, does not record it again, so the agent cannot
re-freeze a file it has written.

The code mode reads the
file only when it counts (``file_counts``), through ``deploy.answers.load_answers_file``. The freeze is ``begin_run``'s
or the person's own command (``python -m deixon_engine.refine.frozen <root>``, which a harness calls
when it places the file). A read of the file before any freeze records a non-counting entry (``first_read``), so a
later ``begin_run`` cannot freeze a file the agent wrote first. ``why_not`` says why a present file is not read.
"""

from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path

from ..layout import state_path


def _store(root: str | Path) -> Path:
    return state_path(root, "answers-frozen.json")


def file_sha(root: str | Path) -> str | None:
    from ..deploy.answers import answers_path
    p = answers_path(root)
    return hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else None


def record(root: str | Path) -> dict | None:
    p = _store(root)
    return json.loads(p.read_text()) if p.exists() else None


#: the record a read before any freeze leaves; the file never counts under it
FIRST_READ = "first-read"


def freeze(root: str | Path, source: str = "begin_run") -> dict:
    """Record the answers file's hash at the run's first start; an existing record is kept, never replaced.
    ``source``: ``begin_run``, or ``person`` for the freeze command."""
    rec = record(root)
    if rec is not None:
        return rec
    rec = {"sha256": file_sha(root), "at": time.time(), "source": source}
    p = _store(root)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(rec, indent=1, sort_keys=True) + "\n")
    return rec


def first_read(root: str | Path) -> None:
    """A read of a present file before any freeze records a non-counting entry, kept like any other."""
    if record(root) is None and file_sha(root) is not None:
        freeze(root, source=FIRST_READ)


def file_counts(root: str | Path) -> bool:
    """Whether the answers file may answer (NFR assumptions; every code-mode answer): it is the file the
    run began with, frozen by ``begin_run`` or the person."""
    rec = record(root)
    return (rec is not None and rec.get("source") != FIRST_READ and rec.get("sha256") is not None
            and file_sha(root) == rec["sha256"])


def why_not(root: str | Path) -> str | None:
    """Why a present answers file is not read, or None: no file, or it counts."""
    if file_sha(root) is None or file_counts(root):
        return None
    rec = record(root)
    if rec is None:
        return ("not frozen when the run began: call begin_run before any other tool, or the person runs "
                "python -m deixon_engine.refine.frozen <root> when placing the file")
    if rec.get("source") == FIRST_READ:
        return ("deixon read it before any freeze (no begin_run, no freeze command), so it is not the file the "
                "run began with")
    if rec.get("sha256") is None:
        return "written after the run began with no answers file"
    return "changed since the run began (its bytes differ from those frozen)"


def late(root: str | Path, provenance: dict | None) -> bool | None:
    """Whether an answer from the file came from bytes other than those the run began with; None when no run start
    was recorded."""
    rec = record(root)
    if rec is None:
        return None
    return (provenance or {}).get("sha256") != rec.get("sha256") or rec.get("sha256") is None


def main(argv: list[str]) -> int:
    """The person's freeze command: record the answers file as the one this run begins with."""
    if len(argv) != 1:
        print("usage: python -m deixon_engine.refine.frozen <project-root>")
        return 2
    rec = freeze(argv[0], source="person")
    print(json.dumps(rec, sort_keys=True))
    return 0


if __name__ == "__main__":
    import sys
    sys.exit(main(sys.argv[1:]))
